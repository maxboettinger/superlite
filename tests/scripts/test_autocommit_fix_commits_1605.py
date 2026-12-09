"""autocommit: fix marks, fix subjects and fix groups (#1605)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_autocommit import SCRIPTS, make_repo, write, git, run  # noqa: E402
from test_autocommit_squash import cp, subjects  # noqa: E402

sys.path.insert(0, str(SCRIPTS))
import autocommit  # noqa: E402
from autocommit import FixMark  # noqa: E402

PLAN = """# Plan

**Commit:** {type}({scope}): {ticket} {title}

## Tasks

### T12 history
**Type:** feat
**Scope:** history
**Ticket:** PIX-2654
**Owns:** a.py
"""


def fx(repo, monkeypatch, tid, files, ids, summary=None, **contents):
    monkeypatch.chdir(repo)
    for rel, text in contents.items():
        write(repo, rel.replace("_py", ".py"), text)
    summary = summary if summary is not None else f"{files[0][0]} breaks"
    return autocommit.record(tid, "parser", files, "plan.md", fix=FixMark(tuple(ids), summary))


def test_fix_subject_examples(tmp_path):
    long = "History flips on every live change; every reader re-renders"
    assert autocommit.fix_subject("T12", FixMark(("F-T12-4",), long), None) == "T12: fix: History flips on every live change"
    assert autocommit.fix_subject("T12", FixMark(("F-T12-4", "F-T12-5"), "Cache grows."), None) == "T12: fix: Cache grows (+1 more)"
    assert autocommit.fix_subject("T12", FixMark(("F-T12-4", "F-T12-5"), ""), None) == "T12: fix: F-T12-4, F-T12-5"
    plan = tmp_path / "plan.md"
    plan.write_text(PLAN)
    got = autocommit.fix_subject("T12", FixMark(("F-T12-4",), "History flips on every live change"), plan)
    assert got == "fix(history): PIX-2654 History flips on every live change"
    words = " ".join(["word"] * 25)  # 124 characters, no clause break
    cut = autocommit.fix_subject("T1", FixMark(("F-1",), words), None)[len("T1: fix: "):]
    assert len(cut) <= 72 and cut == " ".join(["word"] * 14)


def test_entry_fix():
    assert autocommit.entry_fix({"task": "T1", "fix": {"ids": ["F-T1-1"], "summary": "a breaks"}}) == FixMark(("F-T1-1",), "a breaks")
    assert autocommit.entry_fix({"task": "T1"}) is None


def test_record_stores_fix_mark(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    fx(repo, monkeypatch, "T1", ["a.py"], ["F-T1-1"], a_py="1\n")
    e = autocommit.load_state()["entries"][-1]
    assert e["fix"] == {"ids": ["F-T1-1"], "summary": "a breaks"}
    assert e["title"] == "T1: fix: a breaks"


def test_fix_after_task_checkpoint_folds_into_task_commit(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    cp(repo, monkeypatch, "T1", ["a.py"], a_py="1\n")
    fx(repo, monkeypatch, "T1", ["a.py"], ["F-T1-1"], a_py="2\n")
    assert run("autocommit", "apply", cwd=repo).returncode == 0
    assert subjects(repo, base) == ["T1: parser"]


def test_fix_only_task_folds_follow_up_checkpoint(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    fx(repo, monkeypatch, "T1", ["a.py"], ["F-T1-1"], a_py="1\n")
    cp(repo, monkeypatch, "T1", ["b.py"], b_py="b\n")
    assert run("autocommit", "apply", cwd=repo).returncode == 0
    assert subjects(repo, base) == ["T1: fix: a breaks"]
    assert sorted(git(repo, "show", "--name-only", "--format=", "HEAD").split()) == ["a.py", "b.py"]


def test_two_findings_two_commits(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    fx(repo, monkeypatch, "T1", ["a.py"], ["F-T1-1"], a_py="1\n")
    fx(repo, monkeypatch, "T1", ["b.py"], ["F-T1-2"], b_py="b\n")
    assert run("autocommit", "apply", cwd=repo).returncode == 0
    assert subjects(repo, base) == ["T1: fix: b breaks", "T1: fix: a breaks"]


def test_fix_group_around_other_task(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    fx(repo, monkeypatch, "T1", ["a.py"], ["F-T1-1"], a_py="1\n")
    cp(repo, monkeypatch, "T2", ["c.py"], c_py="c\n")
    cp(repo, monkeypatch, "T1", ["a.py"], a_py="2\n")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert subjects(repo, base) == ["T2: lexer", "T1: fix: a breaks"]


def test_no_squash_keeps_fix_subject(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    fx(repo, monkeypatch, "T1", ["a.py"], ["F-T1-1"], a_py="1\n")
    cp(repo, monkeypatch, "T1", ["b.py"], b_py="b\n")
    assert run("autocommit", "apply", "--no-squash", cwd=repo).returncode == 0
    assert subjects(repo, base) == ["T1: parser", "T1: fix: a breaks"]


def test_entry_subjects_rebuilds_fix_subject(tmp_path):
    plan = tmp_path / "plan.md"
    plan.write_text(PLAN)
    entries = [{"task": "T12", "title": "x", "fix": {"ids": ["F-T12-4"], "summary": "History flips"}},
               {"task": "T12", "title": "y"}]
    got = autocommit.entry_subjects(entries, plan)
    assert got == ["fix(history): PIX-2654 History flips", "feat(history): PIX-2654 history"]
