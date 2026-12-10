"""commit_task claims: a running task's claim waits (#1212), a spaced path is claimable (#1214), autocommit commits carry the stored trailers (#1218)."""
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_commit_scope_batch import RULING, commit, entries  # noqa: E402
from helpers import SCRIPTS  # noqa: E402
from helpers.run_scripts import ENV, git, make_repo, write  # noqa: E402
from test_run_tests_paths_claims import go, two_tasks  # noqa: E402

sys.path.insert(0, str(SCRIPTS))
import autocommit  # noqa: E402
import commit_task  # noqa: E402
import fleet_io  # noqa: E402
import fleet_state  # noqa: E402

PLAN = """# Plan

### T1 · one · Complexity 2 · Est. context 20k

**Owns:** `src/a.py`

### T2 · two · Complexity 2 · Est. context 20k

**Owns:** `src/b.py`
"""

SPACED = "a b/c.swift"
BUSY_NEXT = "next: commit_task T1 --plan plan.md once T1 reports DONE (a claim commits nothing; T1 is still running)"
IDLE_NEXT = "next: commit_task T1 --plan plan.md (a claim commits nothing; it records the ruling)"


def repo_with(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", PLAN)
    write(repo, "src/a.py", "A = 0\n")
    write(repo, "src/b.py", "B = 0\n")
    write(repo, SPACED, "let c = 0\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "plan")
    return repo


def ledger_lines(repo):
    return (repo / ".superlite" / "progress.md").read_text(encoding="utf-8").splitlines()


def write_pool(repo, current, busy=True):
    write(repo, ".superlite/pool.json", json.dumps({"agents": [{"id": "A1", "busy": busy, "current": current}]}))


def write_fleet(sd, role, task, state="busy"):
    sd.mkdir(parents=True, exist_ok=True)
    fleet_state.save(sd, {**fleet_state.default(), "workers": {"W1": {"state": state, "role": role, "task": task}}})


def test_ledger_name():
    assert commit_task.ledger_name(SPACED) == "`a b/c.swift`"
    assert commit_task.ledger_name("src/x.py") == "src/x.py"
    assert commit_task.ledger_name("my dir/") == "`my dir/`"


def test_task_running_from_the_pool(tmp_path):
    sd = tmp_path / ".superlite"
    write(tmp_path, ".superlite/pool.json", json.dumps({"agents": [{"id": "A1", "busy": True, "current": "T1,T3"}]}))
    pool = str(sd / "pool.json")
    assert commit_task.task_running(sd, pool, "T3") is True
    assert commit_task.task_running(sd, pool, "T2") is False


@pytest.mark.parametrize("role,task,state,running", [
    ("implementer", "T1", "busy", True),
    ("", "T2,T1", "busy", True),
    ("fixer", "review-T1", "busy", True),
    ("research", "T1", "busy", False),
    ("implementer", "T10", "busy", False),
    ("implementer", "T1", "idle", False),
])
def test_task_running_from_the_fleet(tmp_path, role, task, state, running):
    sd = tmp_path / ".superlite"
    write_fleet(sd, role, task, state)
    assert commit_task.task_running(sd, str(sd / "pool.json"), "T1") is running


def test_task_running_unreadable_files_count_as_not_running(tmp_path):
    sd = tmp_path / ".superlite"
    write(tmp_path, ".superlite/pool.json", "{")
    write(tmp_path, ".superlite/fleet.json", "{")
    assert commit_task.task_running(sd, str(sd / "pool.json"), "T1") is False
    write(tmp_path, ".superlite/fleet.json", '{"workers": {"W1": 3}}')
    assert commit_task.task_running(sd, str(sd / "pool.json"), "T1") is False


def test_also_owned_reads_both_forms(tmp_path):
    ledger = tmp_path / "progress.md"
    ledger.write_text("- Ruling: T2 also commits `a b/c.swift` - why\n- Ruling: T1 also commits src/x.py - why\n", encoding="utf-8")
    assert commit_task.also_owned(str(ledger)) == {"a b/c.swift": "T2", "src/x.py": "T1"}
    assert fleet_io.claimed_files(str(ledger), {"T2"}) == ["a b/c.swift"]


def test_claim_spaced_path_backticked(tmp_path):
    repo = repo_with(tmp_path)
    r = commit(repo, "T1", "--claim", SPACED, "--ruling", "why")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "T1 claimed a b/c.swift" in r.stdout.splitlines()
    assert "- Ruling: T1 also commits `a b/c.swift` - why" in ledger_lines(repo)


def test_claimed_spaced_file_is_committed(tmp_path):
    repo = repo_with(tmp_path)
    assert commit(repo, "T1", "--claim", SPACED, "--ruling", "why").returncode == 0
    write(repo, SPACED, "let c = 1\n")
    r = commit(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert SPACED in entries(repo)[-1]["files"]


def test_also_spaced_path_backticked(tmp_path):
    repo = repo_with(tmp_path)
    write(repo, SPACED, "let c = 1\n")
    r = commit(repo, "T1", "--also", SPACED, "--ruling", "why")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "- Ruling: T1 also commits `a b/c.swift` - why" in ledger_lines(repo)


def test_also_hint_quotes_a_spaced_path(tmp_path):
    repo = repo_with(tmp_path)
    write(repo, "plan.md", PLAN.replace("`src/b.py`", "`src/b.py`, `a b/c.swift`"))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "owned")
    write(repo, "src/a.py", "A = 1\n")
    write(repo, SPACED, "let c = 1\n")
    write(repo, ".superlite/fleet/reports/W1.json", json.dumps({"label": "T1", "files": [SPACED]}))  # T1 reports T2's file
    r = commit(repo, "T1")
    assert r.returncode != 0, r.stdout + r.stderr
    assert "commit_task T1 --also 'a b/c.swift' --ruling TEXT --plan plan.md" in r.stdout + r.stderr


def test_claim_two_tasks_hint_quotes_a_spaced_path(tmp_path):
    repo = repo_with(tmp_path)
    r = commit(repo, "T1", "T2", "--claim", SPACED, "--ruling", "why")
    assert r.returncode != 0, r.stdout + r.stderr
    assert "commit_task T1 T2 --also 'a b/c.swift' --ruling TEXT" in r.stdout + r.stderr


def test_run_tests_also_spaced_backticked(tmp_path):
    plan = two_tasks(tmp_path)
    (tmp_path / "a b.txt").write_text("s", encoding="utf-8")
    cp = go(tmp_path, "--full", "--task", "T1", "--also", "a b.txt", "--ruling", "why", "--plan", str(plan))
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "- Ruling: T1 also commits `a b.txt` - why" in ledger_lines(tmp_path)


def test_claim_busy_task_waits(tmp_path):
    repo = repo_with(tmp_path)
    write_pool(repo, "T1")
    r = commit(repo, "T1", "--claim", "src/b.py", "--ruling", RULING)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines()[-1] == BUSY_NEXT


def test_claim_busy_fleet_task_waits(tmp_path):
    repo = repo_with(tmp_path)
    write_fleet(repo / ".superlite", "implementer", "T1")
    r = commit(repo, "T1", "--claim", "src/b.py", "--ruling", RULING)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines()[-1] == BUSY_NEXT


def test_claim_idle_task_keeps_line(tmp_path):
    repo = repo_with(tmp_path)
    write_pool(repo, "T2")
    r = commit(repo, "T1", "--claim", "src/b.py", "--ruling", RULING)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines()[-1] == IDLE_NEXT


@pytest.mark.parametrize("stored", [["Claude-Session: https://x/1"], []])
def test_autocommit_on_commit_carries_stored_trailers(tmp_path, stored):
    repo = repo_with(tmp_path)
    autocommit.set_trailers(stored, repo)
    write(repo, "src/a.py", "A = 1\n")
    r = commit(repo, "T1", env=ENV)  # ENV: SUPERLITE_AUTOCOMMIT=1
    assert r.returncode == 0, r.stdout + r.stderr
    message = git(repo, "log", "-1", "--format=%B")  # git() strips the trailing newline
    assert message == "T1: one" + ("\n\nClaude-Session: https://x/1" if stored else "")
