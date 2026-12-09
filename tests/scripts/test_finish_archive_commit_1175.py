"""#1175: finish commits the archives it writes, names the stamp rerun and warns about other uncommitted work."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import finish  # noqa: E402


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_AUTOCOMMIT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(finish, "drop_trees", lambda sd: None)
    monkeypatch.setattr(finish, "log_auto", lambda *a, **k: 0)
    monkeypatch.setattr(finish, "ci_line", lambda sd: None)


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false"),
                       ("core.hooksPath", ".git/hooks")):
        git(root, "config", key, value)
    (root / ".git" / "info").mkdir(exist_ok=True)
    (root / ".git" / "info" / "exclude").write_text(".superlite/\n", encoding="utf-8")
    (root / "README.md").write_text("r\n", encoding="utf-8")
    git(root, "add", "README.md")
    git(root, "commit", "-q", "-m", "init")
    sd = root / ".superlite"
    sd.mkdir()
    (sd / "progress.md").write_text("- Ruling: x\n", encoding="utf-8")
    (sd / "plan.md").write_text("# plan\n", encoding="utf-8")
    (root / "docs" / "plans").mkdir(parents=True)  # a .superlite plan is archived only into an existing plans folder (#1560)
    monkeypatch.chdir(root)
    return root


def plan_subject():
    return f"Archive run {time.strftime('%Y-%m-%d')}-plan: plan, build report and ledger"


def run(root, capsys, *extra, plan=".superlite/plan.md"):
    sd = root / ".superlite"
    code = finish.main(["--ledger", str(sd / "progress.md"), "--log", str(sd / "incidents.jsonl"),
                        "--plan", str(root / plan), *extra])
    got = capsys.readouterr()
    return code, got.out + got.err


def head(root):
    return git(root, "rev-parse", "HEAD")


def committed(root):
    return sorted(git(root, "show", "--name-only", "--format=", "HEAD").splitlines())


def line(out, prefix):
    found = [ln for ln in out.splitlines() if ln.startswith(prefix)]
    assert len(found) <= 1, found
    return found[0] if found else None


def archived_files(out):
    return line(out, "archived: ").removeprefix("archived: ").split(" (")[0].split(", ")


def hook(root, body):
    p = root / ".git" / "hooks" / "pre-commit"
    p.parent.mkdir(exist_ok=True)
    p.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    p.chmod(0o755)


def test_archives_committed_and_tree_clean(repo, capsys):
    before = head(repo)
    code, out = run(repo, capsys)
    assert code == 0
    assert git(repo, "rev-list", "--count", f"{before}..HEAD") == "1"
    files = archived_files(out)
    assert len(files) == 2 and all(f.startswith("docs/plans/") for f in files)
    assert committed(repo) == sorted(files)
    assert line(out, "archived: ") == (f"archived: {', '.join(files)} (committed {head(repo)[:10]}: "
                                       "they outlive the worktree)")
    assert git(repo, "status", "--porcelain") == ""
    assert line(out, "WARNING: uncommitted") is None
    assert git(repo, "log", "-1", "--format=%B") == plan_subject()


def test_rerun_unchanged(repo, capsys):
    run(repo, capsys)
    first = head(repo)
    code, out = run(repo, capsys)
    assert code == 0
    assert line(out, "archived: ") == (f"archived: {', '.join(archived_files(out))} (already committed: no change)")
    assert head(repo) == first


def test_checkpoint_mode_commits_nothing(repo, capsys):
    (repo / ".superlite" / "checkpoints.json").write_text(json.dumps(
        {"run": "r1", "entries": [{"task": "T1", "title": "t", "files": ["a.py"]}]}), encoding="utf-8")
    (repo / "a.py").write_text("a\n", encoding="utf-8")
    before = head(repo)
    code, out = run(repo, capsys)
    assert code == 0
    assert line(out, "archived: ") == (f"archived: {', '.join(archived_files(out))} (not committed: this run's tasks "
                                       "are checkpoints; run sl autocommit apply, then sl finish again)")
    assert head(repo) == before
    assert git(repo, "diff", "--cached", "--name-only") == ""
    assert line(out, "WARNING: uncommitted") is None
    assert line(out, "stamp:") == (
        f"stamp: none (no ship gate: {repo.resolve()}/.maxapp sets no test_paths and no smoke_plan with ui_paths)")


def test_plan_in_docs_plans_commits_plan_and_report(repo, capsys):
    plans = repo / "docs" / "plans"
    plans.mkdir(parents=True, exist_ok=True)
    names = ("a.md", "a.build-report.md", "a.build-report.json")
    for name in names:
        (plans / name).write_text(name + "\n", encoding="utf-8")
    code, out = run(repo, capsys, plan="docs/plans/a.md")
    assert code == 0
    want = sorted(["docs/plans/a.progress.md", *(f"docs/plans/{n}" for n in names)])
    assert sorted(archived_files(out)) == want
    assert len(archived_files(out)) == len(want)
    assert committed(repo) == want
    assert git(repo, "status", "--porcelain") == ""
    assert git(repo, "log", "-1", "--format=%s") == "Archive run a: plan, build report and ledger"


def test_hook_refusal_is_reported(repo, capsys):
    hook(repo, "echo checking\necho nope\nexit 1\n")
    before = head(repo)
    code, out = run(repo, capsys)
    assert code == 0
    assert line(out, "archived: ") == (f"archived: {', '.join(archived_files(out))} (not committed: nope; "
                                       "commit them with the branch before the full run)")
    assert head(repo) == before
    assert line(out, "WARNING: uncommitted") is None
    assert line(out, "stamp:") == NONE_GATE.format(root=repo.resolve())


def test_other_work_not_swept_in(repo, capsys):
    (repo / "src").mkdir()
    (repo / "src" / "x.py").write_text("x\n", encoding="utf-8")
    git(repo, "add", "src/x.py")
    (repo / ".build").mkdir()
    (repo / ".build" / "junk").write_text("j\n", encoding="utf-8")
    code, out = run(repo, capsys)
    assert code == 0
    assert "src/x.py" not in committed(repo)
    assert git(repo, "diff", "--cached", "--name-only") == "src/x.py"
    assert line(out, "WARNING: uncommitted") == (
        "WARNING: uncommitted changes outside the archives: 1 file(s) (src/x.py); commit them before the full run: "
        "a dirty tree gets no test stamp (#1175)")


def test_warning_lists_five_then_counts_the_rest(repo, capsys):
    (repo / "README.md").write_text("changed\n", encoding="utf-8")
    for i in range(6):
        (repo / f"f{i}.txt").write_text("x\n", encoding="utf-8")
    _, out = run(repo, capsys)
    assert line(out, "WARNING: uncommitted").startswith(
        "WARNING: uncommitted changes outside the archives: 7 file(s) "
        "(README.md, f0.txt, f1.txt, f2.txt, f3.txt (+2 more)); ")


NONE_GATE = "stamp: none (no ship gate: {root}/.maxapp sets no test_paths and no smoke_plan with ui_paths)"


def stamp(root, sha, cmds):
    parent = git(root, "rev-parse", f"{sha}^")
    return (f"stamp: the archive commit {sha[:10]} changed only docs (*.md or docs/; ci_docs_only is on): maxapp ship "
            f"accepts the green {cmds} stamp of its parent {parent[:10]}, or of an earlier first-parent commit with "
            f"only docs changed since; with no such stamp run {cmds} in {root.resolve()} now and commit nothing "
            "after it (#1175, #1588)")


def old_stamp(root, sha, cmds):
    return (f"stamp: the archive commit {sha[:10]} is newer than every full run; maxapp ship needs a stamp for HEAD's "
            f"exact tree: run {cmds} in {root.resolve()} now and commit nothing after it (#1175)")


def test_stamp_line_only_with_gates(repo, capsys):
    _, out = run(repo, capsys)
    assert "(committed " in out and line(out, "stamp:") == NONE_GATE.format(root=repo.resolve())
    cases = (("test_paths=Sources\n", "maxapp test"),
             ("test_paths=Sources\nsmoke_plan=x\nui_paths=UI\n", "maxapp test and maxapp smoke"),
             ("smoke_plan=x\nui_paths=UI\n", "maxapp smoke"),
             ("smoke_plan=x\ntest_paths=\n", None))
    for i, (text, cmds) in enumerate(cases):
        (repo / ".maxapp").write_text(text, encoding="utf-8")
        (repo / ".superlite" / "progress.md").write_text(f"- Ruling: case {i}\n", encoding="utf-8")
        _, out = run(repo, capsys)
        assert "(committed " in out
        assert line(out, "stamp:") == (NONE_GATE.format(root=repo.resolve()) if cmds is None
                                       else stamp(repo, head(repo), cmds))
    (repo / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    _, out = run(repo, capsys)
    assert "(already committed: no change)" in out
    assert line(out, "stamp:") == (
        f"stamp: no archive commit; maxapp ship needs a stamp for HEAD's exact tree: run maxapp test in {repo.resolve()} "
        "unless they already ran green on it, and commit nothing after it (#1246)")


def test_stamp_line_keeps_old_text_with_ci_docs_only_no(repo, capsys):
    (repo / ".maxapp").write_text("test_paths=Sources\nci_docs_only=no\n", encoding="utf-8")
    _, out = run(repo, capsys)
    assert line(out, "stamp:") == old_stamp(repo, head(repo), "maxapp test")


def test_trailers_end_the_message(repo, capsys):
    code, _ = run(repo, capsys, "--trailer", "Claude-Session: https://x", "--trailer", "Reviewed-by: y")
    assert code == 0
    assert git(repo, "log", "-1", "--format=%B").splitlines() == [
        plan_subject(), "", "Claude-Session: https://x", "Reviewed-by: y"]


def test_bad_trailer_exits_2_before_writing(repo, capsys):
    before = head(repo)
    code, out = run(repo, capsys, "--trailer", "bad")
    assert code == 2
    assert out.startswith("finish: --trailer") and "'bad'" in out
    assert "apply:" not in out
    assert not any((repo / "docs" / "plans").iterdir())
    assert head(repo) == before


def test_commit_archives_states(repo):
    plans = repo / "docs" / "plans"
    plans.mkdir(parents=True, exist_ok=True)
    (plans / "a.md").write_text("a\n", encoding="utf-8")
    args = (repo, ["docs/plans/a.md"], "Archive run a: plan, build report and ledger", [])
    assert finish.commit_archives(*args) == ("committed", head(repo))
    assert finish.commit_archives(*args) == ("unchanged", "")
    (plans / "a.md").write_text("b\n", encoding="utf-8")
    hook(repo, "echo nope\nexit 1\n")
    assert finish.commit_archives(*args) == ("failed", "nope")


def test_ignored_path_is_the_reason_not_the_hint(repo, capsys, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)  # a global advice.addIgnoredFile=false would hide the hints
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    (repo / ".gitignore").write_text("docs/plans/\n", encoding="utf-8")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "ignore")
    before = head(repo)
    code, out = run(repo, capsys)
    assert code == 0
    assert line(out, "archived: ") == (f"archived: {', '.join(archived_files(out))} (not committed: docs/plans; "
                                       "commit them with the branch before the full run)")
    assert head(repo) == before


def test_commit_archives_cuts_a_long_reason(repo):
    (repo / "a.md").write_text("a\n", encoding="utf-8")
    hook(repo, f"echo {'n' * 300}\nexit 1\n")
    assert finish.commit_archives(repo, ["a.md"], "s", []) == ("failed", "n" * 200)


def test_commit_archives_without_git(repo, monkeypatch, tmp_path):
    (repo / "a.md").write_text("a\n", encoding="utf-8")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    state, reason = finish.commit_archives(repo, ["a.md"], "s", [])
    assert state == "failed" and "git" in reason


def test_no_plans_folder_archives_nothing(repo, capsys):
    (repo / "docs" / "plans").rmdir()
    (repo / "docs").rmdir()
    before = head(repo)
    code, out = run(repo, capsys)
    assert code == 0
    assert line(out, "archived: ").startswith("archived: none (no plans folder in the checkout")
    assert head(repo) == before and not (repo / "docs").exists()
