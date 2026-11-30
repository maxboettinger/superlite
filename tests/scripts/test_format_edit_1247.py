"""#1247: `sl format_edit` records the dirty set before the format step and restores what the formatter changed outside the run's files."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import commit_task  # noqa: E402
import format_edit  # noqa: E402

PLAN = "# Plan\n\n### T3 seed\n**Owns:** src/owned.py\n**Tests:** fast\n"
NO_RECORD = "format_edit: no baseline recorded; run sl format_edit start before the format command\n"


def _git(r, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-C", str(r), *args], check=True, capture_output=True, env=env)


def _w(r, rel, text):
    p = r / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    r = tmp_path / "repo"
    r.mkdir()
    for cmd in (["init", "-q", "-b", "main"], ["config", "user.email", "a@b.c"], ["config", "user.name", "n"]):
        _git(r, *cmd)
    _w(r, "src/owned.py", "a = 1\n")
    _w(r, "src/other.py", "b = 1\n")
    _w(r, "src/run.py", "r = 1\n")
    _w(r, "src/both.py", "c = 1\n")
    _w(r, "notes/pre.txt", "p\n")
    _w(r, "plan.md", PLAN)
    _git(r, "add", ".")
    _git(r, "commit", "-qm", "init")
    _git(r, "checkout", "-q", "-b", "topic")
    _w(r, "src/run.py", "r = 2\n")
    _git(r, "commit", "-qam", "run")
    (r / ".superlite").mkdir()
    monkeypatch.chdir(r)
    return r


def _rec(r):
    return json.loads((r / ".superlite" / "format-edits.json").read_text(encoding="utf-8"))


def test_restore_sorts_format_edits(repo, capsys):
    _w(repo, "notes/pre.txt", "p dirty\n")
    _w(repo, "src/both.py", "c = 2\n")
    assert format_edit.main(["start", "--plan", "plan.md"]) == 0
    assert capsys.readouterr().out == "format_edit: recorded 2 dirty files\n"
    rec = _rec(repo)
    assert sorted(rec["dirty"]) == ["notes/pre.txt", "src/both.py"]
    assert isinstance(rec["started"], (int, float))
    _w(repo, "src/owned.py", "a=1\n")
    _w(repo, "src/run.py", "r=2\n")
    _w(repo, "src/other.py", "b=1\n")
    _w(repo, "src/both.py", "c = 3\n")
    _w(repo, "src/new.py", "n\n")
    assert format_edit.main(["restore", "--plan", "plan.md"]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "left src/both.py: dirty before the format step",
        "removed src/new.py",
        "restored src/other.py",
        "kept src/owned.py (T3)",
        "kept src/run.py (run file)",
        "next: commit_task T3 --plan plan.md",
        "format_edit: restored 1, removed 1, kept 2, left 1",
    ]
    assert (repo / "src/other.py").read_text() == "b = 1\n"
    assert not (repo / "src/new.py").exists()
    assert (repo / "src/both.py").read_text() == "c = 3\n"
    assert (repo / "src/owned.py").read_text() == "a=1\n"
    assert (repo / "src/run.py").read_text() == "r=2\n"
    assert (repo / "notes/pre.txt").read_text() == "p dirty\n"
    assert not (repo / ".superlite/format-edits.json").exists()


def test_run_file_dirty_before_start_is_kept(repo, capsys):
    _w(repo, "src/run.py", "r = 5\n")
    assert format_edit.main(["start"]) == 0
    _w(repo, "src/run.py", "r=6\n")
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 0
    assert "kept src/run.py (run file)" in capsys.readouterr().out


def test_restore_without_record_is_an_error(repo, capsys):
    assert format_edit.main(["restore"]) == 2
    assert capsys.readouterr().err == NO_RECORD


def test_start_replaces_an_earlier_record(repo, capsys):
    assert format_edit.main(["start"]) == 0
    _w(repo, "src/other.py", "b = 2\n")
    assert format_edit.main(["start"]) == 0
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "format_edit: restored 0, removed 0, kept 0, left 0"
    assert (repo / "src/other.py").read_text() == "b = 2\n"


def test_deleted_tracked_file_comes_back(repo, capsys):
    assert format_edit.main(["start"]) == 0
    (repo / "src/other.py").unlink()
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 0
    assert "restored src/other.py" in capsys.readouterr().out
    assert (repo / "src/other.py").read_text() == "b = 1\n"


def test_superlite_files_never_touched(repo, capsys):
    assert format_edit.main(["start"]) == 0
    _w(repo, ".superlite/notes.md", "x\n")
    _w(repo, ".superlite/stable.json", "{}")
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 0
    out = capsys.readouterr().out
    assert ".superlite" not in out
    assert (repo / ".superlite/notes.md").exists() and (repo / ".superlite/stable.json").exists()


def test_start_record_has_no_superlite_key(repo):
    _w(repo, ".superlite/notes.md", "x\n")
    _w(repo, "src/other.py", "b = 2\n")
    assert format_edit.main(["start"]) == 0
    assert list(_rec(repo)["dirty"]) == ["src/other.py"]


def test_plan_from_stable_json(repo, capsys):
    plan = str(repo / "plan.md")
    _w(repo, ".superlite/stable.json", json.dumps({"plan": plan}))
    assert format_edit.main(["start"]) == 0
    _w(repo, "src/owned.py", "a=1\n")
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 0
    out = capsys.readouterr().out
    assert "kept src/owned.py (T3)" in out
    assert f"next: commit_task T3 --plan {plan}" in out


def test_claimed_file_is_a_run_file(repo, capsys):
    _w(repo, ".superlite/progress.md", f"- Ruling: T3 also commits {commit_task.ledger_name('src/other.py')} - format\n")
    assert format_edit.main(["start", "--plan", "plan.md"]) == 0
    _w(repo, "src/other.py", "b=1\n")
    capsys.readouterr()
    assert format_edit.main(["restore", "--plan", "plan.md"]) == 0
    assert "kept src/other.py (T3)" in capsys.readouterr().out
    assert (repo / "src/other.py").read_text() == "b=1\n"


def test_path_with_space(repo, capsys):
    _git(repo, "checkout", "-q", "main")
    _w(repo, "src/my file.py", "x = 1\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "space")
    _git(repo, "checkout", "-q", "topic")
    _git(repo, "merge", "-q", "--no-edit", "main")
    assert format_edit.main(["start"]) == 0
    _w(repo, "src/my file.py", "x=1\n")
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 0
    assert "restored src/my file.py" in capsys.readouterr().out
    assert (repo / "src/my file.py").read_text() == "x = 1\n"


def test_checkout_failure_keeps_record(repo, capsys, monkeypatch):
    real = format_edit._git

    def fake(root, *args):
        if args and args[0] == "checkout":
            return subprocess.CompletedProcess(args, 1, "", "boom\n")
        return real(root, *args)

    monkeypatch.setattr(format_edit, "_git", fake)
    assert format_edit.main(["start"]) == 0
    _w(repo, "src/other.py", "b=1\n")
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 2
    assert capsys.readouterr().err.startswith("format_edit: cannot restore src/other.py: boom")
    assert (repo / ".superlite/format-edits.json").exists()


def test_usage(repo, capsys):
    for argv in ([], ["status"]):
        assert format_edit.main(argv) == 2
        assert "usage: sl format_edit start [--plan P] | restore [--plan P]" in capsys.readouterr().err


def _fail_git(monkeypatch, sub):
    real = format_edit._git

    def fake(root, *args):
        if sub in args:
            return subprocess.CompletedProcess(args, 128, "", "boom\n")
        return real(root, *args)

    monkeypatch.setattr(format_edit, "_git", fake)


def test_failing_status_at_start_records_nothing(repo, capsys, monkeypatch):
    _w(repo, "src/other.py", "b = 2\n")
    _fail_git(monkeypatch, "status")
    assert format_edit.main(["start"]) == 2
    assert capsys.readouterr().err == "format_edit: git status failed: boom\n"
    assert not (repo / ".superlite/format-edits.json").exists()


@pytest.mark.parametrize("sub", ["status", "diff"])
def test_failing_git_read_at_restore_changes_nothing(repo, capsys, monkeypatch, sub):
    assert format_edit.main(["start"]) == 0
    _w(repo, "src/run.py", "r=2\n")
    _fail_git(monkeypatch, sub)
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 2
    assert capsys.readouterr().err == f"format_edit: git {sub} failed: boom\n"
    assert (repo / "src/run.py").read_text() == "r=2\n"
    assert (repo / ".superlite/format-edits.json").exists()


def test_restore_takes_a_bracket_path_literally(repo, capsys):
    _git(repo, "checkout", "-q", "main")
    _w(repo, "app/[id].py", "x = 1\n")
    _w(repo, "app/i.py", "y = 1\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "routes")
    _git(repo, "checkout", "-q", "topic")
    _git(repo, "merge", "-q", "--no-edit", "main")
    _w(repo, "plan.md", PLAN.replace("src/owned.py", "app/i.py"))
    _git(repo, "commit", "-qm", "plan", "plan.md")
    assert format_edit.main(["start", "--plan", "plan.md"]) == 0
    _w(repo, "app/[id].py", "x=1\n")
    _w(repo, "app/i.py", "y=1\n")
    capsys.readouterr()
    assert format_edit.main(["restore", "--plan", "plan.md"]) == 0
    assert (repo / "app/[id].py").read_text() == "x = 1\n"
    assert (repo / "app/i.py").read_text() == "y=1\n"


def test_earlier_edit_that_left_the_dirty_set_is_left(repo, capsys):
    _w(repo, "src/other.py", "b = 2\n")
    _w(repo, "scratch.txt", "mine\n")
    assert format_edit.main(["start"]) == 0
    _w(repo, "src/other.py", "b = 1\n")
    (repo / "scratch.txt").unlink()
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "left scratch.txt: dirty before the format step",
        "left src/other.py: dirty before the format step",
        "format_edit: restored 0, removed 0, kept 0, left 2",
    ]


def test_unremovable_new_entry_is_an_error(repo, capsys):
    assert format_edit.main(["start"]) == 0
    (repo / "vendor").mkdir()
    _git(repo / "vendor", "init", "-q")
    _w(repo, "vendor/a.txt", "a\n")
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 2
    assert capsys.readouterr().err.startswith("format_edit: cannot remove vendor/: ")
    assert (repo / "vendor/a.txt").exists()
    assert (repo / ".superlite/format-edits.json").exists()


def test_next_line_names_the_plan_that_was_read(repo, capsys):
    plan = str(repo / "plan.md")
    _w(repo, ".superlite/stable.json", json.dumps({"plan": plan}))
    assert format_edit.main(["start"]) == 0
    _w(repo, "src/owned.py", "a=1\n")
    capsys.readouterr()
    assert format_edit.main(["restore", "--plan", "missing.md"]) == 0
    assert f"next: commit_task T3 --plan {plan}" in capsys.readouterr().out.splitlines()


def test_claimed_file_with_parenthesis_in_its_name_is_kept(repo, capsys):
    _w(repo, ".superlite/progress.md", f"- Ruling: T3 also commits {commit_task.ledger_name('src/a (copy).py')} - format\n")
    assert format_edit.main(["start", "--plan", "plan.md"]) == 0
    _w(repo, "src/a (copy).py", "n\n")
    capsys.readouterr()
    assert format_edit.main(["restore", "--plan", "plan.md"]) == 0
    assert "kept src/a (copy).py (T3)" in capsys.readouterr().out
    assert (repo / "src/a (copy).py").exists()
