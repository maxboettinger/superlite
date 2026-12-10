"""commit_task warns on a file that lost most of its lines; fresh_report returns the report itself (#1379)."""
import json
import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from helpers import SCRIPTS  # noqa: E402
from helpers.run_scripts import git, make_repo, write  # noqa: E402

sys.path.insert(0, str(SCRIPTS))
import commit_task  # noqa: E402

PLAN = """# Plan

### T1 · one · Complexity 2 · Est. context 20k

**Owns:** `a.py`, `blob.bin`
"""

TEXT = "T1: a.py lost 550 of 600 lines (92%); check that a write did not truncate it (#1379)"


def lines(n):
    return "".join(f"X{i} = {i}\n" for i in range(n))


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = make_repo(tmp_path)
    write(r, "p.md", PLAN)
    write(r, "a.py", lines(600))
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "plan")
    monkeypatch.chdir(r)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: None)
    (r / ".superlite").mkdir(exist_ok=True)
    return r


def go():
    return commit_task.main(["T1", "--plan", "p.md"])


def logged(repo):
    log = repo / ".superlite" / "incidents.jsonl"
    rows = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return [e for e in map(json.loads, rows) if "#1379" in e["context"]]


def test_shrunk_file_warns_and_logs_incident(repo, capsys):
    write(repo, "a.py", lines(50))
    assert go() == 0
    assert TEXT in capsys.readouterr().err.splitlines()
    [e] = logged(repo)
    assert (e["file"], e["line"], e["kind"], e["context"]) == ("a.py", 0, "unsure", TEXT)
    assert str(e.get("resolution") or "open") == "open"


@pytest.mark.parametrize("old,new,warns", [(100, 30, True), (100, 31, False), (600, 400, False),
                                          (99, 0, False), (600, None, False), (100, 0, True)])
def test_shrunk_thresholds(repo, old, new, warns):
    write(repo, "a.py", lines(old))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", "old")
    if new is None:
        os.remove(repo / "a.py")
    else:
        write(repo, "a.py", lines(new))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "new")
    sha = git(repo, "rev-parse", "HEAD")
    assert commit_task.shrunk(sha, ["a.py"]) == ([("a.py", old, new)] if warns else [])


def test_shrunk_binary_gives_none(repo):
    (repo / "blob.bin").write_bytes(b"\0\n" * 200)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "old")
    (repo / "blob.bin").write_bytes(b"\0\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "new")
    assert commit_task.shrunk(git(repo, "rev-parse", "HEAD"), ["blob.bin"]) == []


def test_shrunk_reused_checkpoint_silent(repo, capsys):
    write(repo, "a.py", lines(50))
    assert go() == 0
    capsys.readouterr()
    assert go() == 0
    assert "#1379" not in capsys.readouterr().err
    assert len(logged(repo)) == 1


def test_fresh_report(tmp_path):
    p = tmp_path / "fleet" / "reports" / "W1.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"label": "T1", "files": ["./a.py"]}), encoding="utf-8")
    os.utime(p, (1000, 1000))
    assert commit_task.fresh_report(tmp_path, "T1", None)["files"] == ["./a.py"]
    assert commit_task.fresh_report(tmp_path, "T1", 1000) is None
    assert commit_task.fresh_report(tmp_path, "T2", None) is None
    assert commit_task.fresh_report_files(tmp_path, "T1", None) == ["a.py"]


CUE_PLAN = """# Plan

### T1 · one · Complexity 2 · Est. context 20k

**Owns:** `c.py`

### T2 · two · Complexity 2 · Est. context 20k

**Owns:** `a.py`

### T3 · three · Complexity 2 · Est. context 20k

**Owns:** `b.py`
"""


@pytest.fixture
def cue(repo):
    write(repo, "p.md", CUE_PLAN)
    write(repo, "b.py", "B = 0\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "cue")
    return repo


def report(repo, name, label, role, files, when):
    write(repo, f".superlite/fleet/reports/{name}.json", json.dumps({"label": label, "role": role, "files": files}))
    os.utime(repo / ".superlite" / "fleet" / "reports" / f"{name}.json", (when, when))


def run_t2(repo, capsys, own):
    """T2's own report lists `own`, a newer package-reviewer report lists b.py; b.py dirty."""
    write(repo, "a.py", lines(601))
    write(repo, "b.py", "B = 2\n")
    now = 4_000_000_000
    report(repo, "W1", "T2", "implementer", own, now)
    report(repo, "W2", "review-T1,T2,T3", "package-reviewer", ["b.py"], now + 10)
    capsys.readouterr()
    assert commit_task.main(["T2", "--plan", "p.md"]) == 1
    cap = capsys.readouterr()
    assert "T2 FAILED: edits b.py owned by T3" in cap.out
    return [ln for ln in cap.err.splitlines() if ln.startswith("next:")], cap.out + cap.err


def test_unlisted_foreign_edit_cue_leaves_it_to_owner(cue, capsys):
    write(cue, "b.py", "B = 1\n")
    assert commit_task.main(["T3", "--plan", "p.md"]) == 0
    nexts, text = run_t2(cue, capsys, ["a.py"])
    assert nexts == ["next: b.py is not in T2's report; leave it to its owner: commit_task T3 --plan p.md, then commit_task T2 --plan p.md"]
    assert "--also" not in text


def test_unlisted_running_owner_cue(cue, capsys):
    write(cue, ".superlite/pool.json", json.dumps({"agents": [{"id": "A1", "busy": True, "current": "T3"}]}))
    nexts, text = run_t2(cue, capsys, ["a.py"])
    assert nexts == ["next: b.py is not in T2's report; leave it to its owner: once T3 is done: commit_task T3 T2 --plan p.md"]
    assert "--also" not in text


def test_unlisted_edit_of_owner_that_never_ran_keeps_also_cue(cue, capsys):
    write(cue, ".superlite/pool.json", json.dumps({"agents": []}))
    write(cue, ".superlite/stable.json", json.dumps({"plan": "p.md", "baseline_dirty": []}))
    nexts, _ = run_t2(cue, capsys, ["a.py"])
    assert nexts == ["next: commit_task T2 --also b.py --ruling TEXT --plan p.md"]


def test_listed_foreign_edit_keeps_also_cue(cue, capsys):
    nexts, _ = run_t2(cue, capsys, ["a.py", "b.py"])
    assert nexts == ["next: commit_task T2 --also b.py --ruling TEXT --plan p.md"]


def test_no_report_keeps_also_cue(cue, capsys):
    write(cue, "a.py", lines(601))
    write(cue, "b.py", "B = 2\n")
    write(cue, ".superlite/pool.json", json.dumps({"agents": []}))
    write(cue, ".superlite/stable.json", json.dumps({"plan": "p.md", "baseline_dirty": []}))
    assert commit_task.main(["T2", "--plan", "p.md"]) == 1
    assert "next: commit_task T2 --also b.py --ruling TEXT --plan p.md" in capsys.readouterr().err.splitlines()
