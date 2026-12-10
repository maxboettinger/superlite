"""autocommit apply: a file the final tree no longer holds never lands; --final-tree commits each task from the final tree (#1623)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import SCRIPTS  # noqa: E402
from helpers.gitops import make_repo, git, run  # noqa: E402
from test_autocommit_squash import cp as cp_py, subjects  # noqa: E402

sys.path.insert(0, str(SCRIPTS))
import autocommit  # noqa: E402
from autocommit import FixMark  # noqa: E402

NOTE = "apply: secret.txt in an earlier checkpoint but not in the final tree: each task committed from the final tree"


def cp(repo, monkeypatch, tid, files, **contents):
    """cp_py with `.txt` and bare names too: `q_txt` writes q.txt, `a__b` writes a/b."""
    monkeypatch.chdir(repo)
    for key, text in contents.items():
        rel = key.replace("__", "/").replace("_txt", ".txt")
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    return cp_py(repo, monkeypatch, tid, files)


def drop(repo, monkeypatch):
    cp(repo, monkeypatch, "T1", ["secret.txt"], secret_txt="private\n")
    (repo / "secret.txt").unlink()
    cp(repo, monkeypatch, "T2", ["secret.txt", "twin.txt"], twin_txt="pseudo\n")


def private_then_pseudo(repo, monkeypatch):
    cp(repo, monkeypatch, "T1", ["q.txt"], q_txt="private\n")
    cp(repo, monkeypatch, "T2", ["q.txt"], q_txt="pseudo\n")


def history(repo, base):
    return git(repo, "log", "-p", f"{base}..HEAD")


def fx(repo, monkeypatch, files, ids, **contents):
    monkeypatch.chdir(repo)
    for rel, text in contents.items():
        (repo / rel.replace("_py", ".py")).write_text(text)
    return autocommit.record("T1", "parser", files, "plan.md", fix=FixMark(tuple(ids), f"{files[0][0]} breaks"))


def test_dropped_file_never_lands(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    drop(repo, monkeypatch)
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "log", "--format=%H", f"{base}..HEAD", "--", "secret.txt") == ""
    assert git(repo, "show", "HEAD:twin.txt") == "pseudo"
    assert NOTE in r.stdout


def test_dropped_files_function(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    drop(repo, monkeypatch)
    entries = autocommit.load_state()["entries"]
    start = git(repo, "rev-parse", "HEAD")
    assert autocommit.dropped_files(start, entries, entries[-1]["sha"]) == ["secret.txt"]


def test_tracked_file_private_then_deleted(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    (repo / "q.txt").write_text("public\n")
    git(repo, "add", "q.txt")
    git(repo, "commit", "-q", "-m", "q")
    base = git(repo, "rev-parse", "HEAD")
    cp(repo, monkeypatch, "T1", ["q.txt"], q_txt="private\n")
    (repo / "q.txt").unlink()
    cp(repo, monkeypatch, "T2", ["q.txt", "twin.txt"], twin_txt="x\n")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "private" not in history(repo, base)
    assert "apply: q.txt in an earlier checkpoint" in r.stdout


def test_base_file_deleted_is_not_dropped(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    (repo / "q.txt").write_text("public\n")
    git(repo, "add", "q.txt")
    git(repo, "commit", "-q", "-m", "q")
    (repo / "q.txt").unlink()
    cp(repo, monkeypatch, "T1", ["q.txt"])
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "not in the final tree" not in r.stdout


def test_file_replaced_by_folder(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    cp(repo, monkeypatch, "T1", ["a"], a="file\n")
    (repo / "a").unlink()
    cp(repo, monkeypatch, "T2", ["a", "a/b"], a__b="b\n")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", "HEAD:a/b") == "b"
    for sha in git(repo, "log", "--format=%H", f"{base}..HEAD").split():
        assert "100644 blob" not in git(repo, "ls-tree", sha, "--", "a")


def test_final_tree_flag_hides_intermediate_content(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    private_then_pseudo(repo, monkeypatch)
    r = run("autocommit", "apply", "--final-tree", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "private" not in history(repo, base)
    assert "--final-tree: each task committed from the final tree" in r.stdout


def test_plain_apply_keeps_per_task_content(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    private_then_pseudo(repo, monkeypatch)
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", "HEAD~1:q.txt") == "private"


def test_final_tree_keeps_fix_groups(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    fx(repo, monkeypatch, ["a.py", "b.py"], ["F-T1-1"], a_py="a\n", b_py="1\n")
    fx(repo, monkeypatch, ["b.py"], ["F-T1-2"], b_py="2\n")
    r = run("autocommit", "apply", "--final-tree", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert subjects(repo, base) == ["T1: fix: a breaks"]
    assert git(repo, "show", "HEAD:b.py") == "2"
    assert git(repo, "show", "HEAD:a.py") == "a"
    assert "apply: skipped T1: fix: b breaks (no change left)" in r.stdout


def test_same_fix_id_twice_one_commit(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    fx(repo, monkeypatch, ["a.py"], ["F-T1-1"], a_py="1\n")
    fx(repo, monkeypatch, ["a.py", "b.py"], ["F-T1-1"], a_py="2\n", b_py="b\n")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert subjects(repo, base) == ["T1: fix: a breaks"]
    assert git(repo, "show", "HEAD:a.py") == "2" and git(repo, "show", "HEAD:b.py") == "b"


def test_no_squash_warns_on_dropped_file(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    drop(repo, monkeypatch)
    r = run("autocommit", "apply", "--no-squash", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert ("apply: warning: --no-squash commits secret.txt, which the final tree no longer holds; "
            "apply without --no-squash keeps them out of every commit") in r.stderr
    assert len(subjects(repo, base)) == 2


def test_final_tree_with_no_squash_refused(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    private_then_pseudo(repo, monkeypatch)
    head, state = git(repo, "rev-parse", "HEAD"), (repo / ".superlite/checkpoints.json").read_text()
    r = run("autocommit", "apply", "--final-tree", "--no-squash", cwd=repo)
    assert r.returncode == 2
    assert "apply: --final-tree and --no-squash cannot be combined" in r.stderr
    assert git(repo, "rev-parse", "HEAD") == head
    assert (repo / ".superlite/checkpoints.json").read_text() == state


def test_trailers_rejects_final_tree(tmp_path):
    repo = make_repo(tmp_path)
    r = run("autocommit", "trailers", "--final-tree", cwd=repo)
    assert r.returncode == 2
    assert "trailers: unknown option --final-tree" in r.stderr
