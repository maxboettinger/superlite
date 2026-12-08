"""opinion_git: snapshot commits through a temporary index, the checkout guard and the guarded removal of T3 checkouts."""
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import opinion_git  # noqa: E402

IDENT = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main"]


def _env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return env


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *IDENT, *args], cwd=cwd, capture_output=True, text=True, check=True, env=_env()).stdout.strip()


@pytest.fixture(autouse=True)
def _clean_git_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))


def make_repo(root: Path, files: dict[str, str] | None = None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q")
    for name, text in (files or {"a.txt": "one\n"}).items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    return root


def tree_files(root: Path, tree: str) -> list[str]:
    return git(root, "ls-tree", "-r", "--name-only", tree).splitlines()


def test_snapshot_keeps_dirty_and_untracked_skips_state(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    (root / "a.txt").write_text("two\n")
    (root / "b c.txt").write_text("untracked\n")
    sd = root / ".superlite"
    sd.mkdir()
    (sd / "x.json").write_text("{}")
    git(root, "add", "a.txt")
    (root / "a.txt").write_text("two\n")
    staged_before = git(root, "diff", "--cached", "--name-only")
    index_before = (root / ".git" / "index").read_bytes()
    head = git(root, "rev-parse", "HEAD")
    snap = opinion_git.snapshot(root, sd, "0123456789abcdef")
    assert snap["ref"] == "refs/superlite/opinion/0123456789abcdef"
    assert snap["head"] == head
    assert len(snap["sha"]) == 40 and len(snap["tree"]) == 40
    files = tree_files(root, snap["tree"])
    assert "a.txt" in files and "b c.txt" in files
    assert not any(f.startswith(".superlite") for f in files)
    assert git(root, "show", f"{snap['tree']}:a.txt") == "two"
    assert git(root, "diff", "--cached", "--name-only") == staged_before
    assert (root / ".git" / "index").read_bytes() == index_before
    assert git(root, "rev-parse", snap["ref"]) == snap["sha"]
    assert git(root, "rev-parse", f"{snap['sha']}^") == head
    assert git(root, "rev-parse", f"{snap['sha']}^{{tree}}") == snap["tree"]
    assert git(root, "status", "--porcelain", "--", "b c.txt").startswith("??")


def test_monorepo_state_folder_left_out(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r", {"app/src.py": "x = 1\n"})
    sd = root / "app" / ".superlite"
    sd.mkdir()
    (sd / "state.json").write_text("{}")
    assert opinion_git.state_excludes(root, sd) == [":(exclude)app/.superlite"]
    snap = opinion_git.snapshot(root, sd, "n1")
    files = tree_files(root, snap["tree"])
    assert "app/src.py" in files
    assert not any(f.startswith("app/.superlite") for f in files)


def test_state_excludes_example_without_git(tmp_path: Path) -> None:
    assert opinion_git.state_excludes(Path("/r"), Path("/r/app/.superlite")) == [":(exclude)app/.superlite"]


def test_state_folder_outside_repo_has_no_exclude(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    assert opinion_git.state_excludes(root, tmp_path / "other" / ".superlite") == []


@pytest.mark.parametrize("where", ["info-exclude", "gitignore"])
def test_ignored_state_folder_snapshot_and_guard_work(tmp_path: Path, where: str) -> None:
    root = make_repo(tmp_path / "r")
    if where == "info-exclude":
        (root / ".git" / "info").mkdir(parents=True, exist_ok=True)
        (root / ".git" / "info" / "exclude").write_text(".superlite/\n")
    else:
        (root / ".gitignore").write_text(".superlite/\n")
    sd = root / ".superlite"
    sd.mkdir()
    (sd / "x.json").write_text("{}")
    (root / "a.txt").write_text("two\n")
    assert opinion_git.state_excludes(root, sd) == []
    rec = _rec(root, sd)
    files = tree_files(root, rec["tree"])
    assert "a.txt" in files
    assert not any(f.startswith(".superlite") for f in files)
    assert opinion_git.guard(root, sd, rec) == []
    (root / "a.txt").write_text("three\n")
    assert opinion_git.guard(root, sd, rec) == ["opinion: sol changed the checkout: a.txt"]


@pytest.mark.parametrize("ignored", [False, True])
def test_committed_state_folder_left_out_of_snapshot(tmp_path: Path, ignored: bool) -> None:
    root = make_repo(tmp_path / "r", {"a.txt": "one\n", ".superlite/old.json": "{}"})
    if ignored:
        (root / ".gitignore").write_text(".superlite/\n")
    sd = root / ".superlite"
    (sd / "new.json").write_text("{}")
    snap = opinion_git.snapshot(root, sd, "c1")
    files = tree_files(root, snap["tree"])
    assert "a.txt" in files
    assert not any(f.startswith(".superlite") for f in files)
    assert ".superlite/old.json" in git(root, "ls-files").splitlines()


def test_two_snapshots_use_separate_indexes(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    (root / "new.txt").write_text("n\n")
    sd = root / ".superlite"
    results: dict[str, dict[str, str]] = {}
    errors: list[BaseException] = []

    def run(nonce: str) -> None:
        try:
            results[nonce] = opinion_git.snapshot(root, sd, nonce)
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=run, args=(n,)) for n in ("aaaa", "bbbb")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert set(results) == {"aaaa", "bbbb"}
    assert results["aaaa"]["tree"] == results["bbbb"]["tree"]
    assert list((sd / "opinions").glob("index-*")) == []


def test_snapshot_outside_repo_raises(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "f.txt").write_text("x")
    sd = plain / ".superlite"
    with pytest.raises(opinion_git.SnapshotError):
        opinion_git.snapshot(plain, sd, "dead")
    assert not (plain / ".git").exists()
    assert list(sd.glob("opinions/index-*")) == []


def _rec(root: Path, sd: Path, nonce: str = "g1", run: str = "r1") -> dict:
    snap = opinion_git.snapshot(root, sd, nonce)
    return {"nonce": nonce, "member": "sol", "head": snap["head"], "tree": snap["tree"], "run": run,
            "checkpoints": opinion_git.checkpoint_refs(root, run)}


def test_guard_clean_then_changed_dirty_file(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    (root / "a.txt").write_text("two\n")
    sd = root / ".superlite"
    rec = _rec(root, sd)
    assert opinion_git.guard(root, sd, rec) == []
    (sd / "noise.json").write_text("{}")
    assert opinion_git.guard(root, sd, rec) == []
    (root / "a.txt").write_text("three\n")
    assert opinion_git.guard(root, sd, rec) == ["opinion: sol changed the checkout: a.txt"]
    assert list((sd / "opinions").glob("index-*")) == []


def test_guard_lists_paths_sorted_with_spaces(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r", {"z.txt": "z\n", "a b.txt": "a\n"})
    sd = root / ".superlite"
    rec = _rec(root, sd)
    (root / "z.txt").write_text("zz\n")
    (root / "a b.txt").write_text("aa\n")
    assert opinion_git.guard(root, sd, rec) == ["opinion: sol changed the checkout: a b.txt, z.txt"]


def test_guard_head_moved(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    sd = root / ".superlite"
    rec = _rec(root, sd)
    (root / "c.txt").write_text("c\n")
    git(root, "add", "c.txt")
    git(root, "commit", "-q", "-m", "later")
    assert opinion_git.guard(root, sd, rec) == ["checkout unverified: sol"]


def test_guard_ignores_other_runs_and_opinion_refs(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    sd = root / ".superlite"
    head = git(root, "rev-parse", "HEAD")
    rec = _rec(root, sd)
    git(root, "update-ref", "refs/superlite/other/T1", head)
    git(root, "update-ref", "refs/superlite/opinion/x", head)
    assert opinion_git.guard(root, sd, rec) == []


def test_guard_reports_changed_checkpoint(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    sd = root / ".superlite"
    head = git(root, "rev-parse", "HEAD")
    git(root, "update-ref", "refs/superlite/r1/T1", head)
    rec = _rec(root, sd)
    assert rec["checkpoints"] == {"refs/superlite/r1/T1": head}
    other = git(root, "commit-tree", f"{head}^{{tree}}", "-p", head, "-m", "moved")
    git(root, "update-ref", "refs/superlite/r1/T1", other)
    assert opinion_git.guard(root, sd, rec) == ["opinion: sol changed the checkout: refs/superlite/r1/T1"]


def test_checkpoint_refs_only_this_run(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    head = git(root, "rev-parse", "HEAD")
    git(root, "update-ref", "refs/superlite/r1/T1", head)
    git(root, "update-ref", "refs/superlite/r10/T1", head)
    assert opinion_git.checkpoint_refs(root, "r1") == {"refs/superlite/r1/T1": head}


def test_t3_worktrees_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert opinion_git.t3_worktrees() == tmp_path / "t3home" / "worktrees"
    monkeypatch.delenv("T3CODE_HOME")
    assert opinion_git.t3_worktrees() == Path.home() / ".t3" / "worktrees"


def test_drop_keeps_outside_and_non_t3(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    wt = tmp_path / "elsewhere" / "wt"
    git(root, "worktree", "add", "-q", "-b", "feature", str(wt))
    lines = opinion_git.drop_thread_checkout(root, str(wt), "feature")
    assert len(lines) == 2
    assert lines[0].startswith(f"opinion: kept worktree {wt} (not under ")
    assert lines[1] == "opinion: kept branch feature (not a t3/ branch)"
    assert wt.is_dir()
    assert git(root, "rev-parse", "--verify", "refs/heads/feature")


def test_drop_keeps_both_when_one_guard_fails(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    wt = tmp_path / "t3home" / "worktrees" / "r" / "in"
    git(root, "worktree", "add", "-q", "-b", "feature", str(wt))
    (wt / "dirty.txt").write_text("d")
    lines = opinion_git.drop_thread_checkout(root, str(wt), "feature")
    assert lines == [f"opinion: kept worktree {wt} (its branch feature is kept)",
                     "opinion: kept branch feature (not a t3/ branch)"]
    assert (wt / "dirty.txt").read_text() == "d"
    assert git(root, "rev-parse", "--verify", "refs/heads/feature")
    out = tmp_path / "elsewhere" / "wt"
    git(root, "worktree", "add", "-q", "-b", "t3/y", str(out))
    lines = opinion_git.drop_thread_checkout(root, str(out), "t3/y")
    assert len(lines) == 2
    assert lines[0].startswith(f"opinion: kept worktree {out} (not under ")
    assert lines[1] == f"opinion: kept branch t3/y (its worktree {out} is kept)"
    assert out.is_dir()
    assert git(root, "rev-parse", "--verify", "refs/heads/t3/y")


def test_drop_removes_t3_worktree_and_branch(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    wt = tmp_path / "t3home" / "worktrees" / "r" / "t3 x"
    git(root, "worktree", "add", "-q", "-b", "t3/x", str(wt))
    (wt / "dirty.txt").write_text("d")
    assert opinion_git.drop_thread_checkout(root, str(wt), "t3/x") == []
    assert not wt.exists()
    assert git(root, "branch", "--list", "t3/x") == ""


def test_drop_keeps_protected_root(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    wt = tmp_path / "t3home" / "worktrees" / "r" / "t3-run"
    git(root, "worktree", "add", "-q", "-b", "t3/run", str(wt))
    lines = opinion_git.drop_thread_checkout(root, str(wt), None, protect=(wt,))
    assert len(lines) == 1 and lines[0].startswith(f"opinion: kept worktree {wt}")
    assert wt.is_dir()
    lines = opinion_git.drop_thread_checkout(root, str(wt), None, protect=(wt / "sub" / "app",))
    assert len(lines) == 1 and wt.is_dir()


def test_drop_refuses_t3_worktrees_folder_itself(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    base = tmp_path / "t3home" / "worktrees"
    base.mkdir(parents=True)
    lines = opinion_git.drop_thread_checkout(root, str(base), None)
    assert len(lines) == 1 and lines[0].startswith("opinion: kept worktree")
    assert base.is_dir()


def test_delete_ref_refuses_foreign_ref(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    with pytest.raises(ValueError):
        opinion_git.delete_ref(root, "refs/heads/main")
    with pytest.raises(ValueError):
        opinion_git.delete_ref(root, "refs/superlite/opinion/")
    assert git(root, "rev-parse", "--verify", "refs/heads/main")
    opinion_git.delete_ref(root, "refs/superlite/opinion/missing")
    snap = opinion_git.snapshot(root, root / ".superlite", "gone")
    opinion_git.delete_ref(root, snap["ref"])
    assert git(root, "for-each-ref", "refs/superlite/opinion/") == ""
