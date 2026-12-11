"""Commit: commit_task checkpoints, autocommit apply, task commits, owns checks and commit gates."""
from __future__ import annotations

import json
import os
import pytest
import re
import shlex
import shutil
import subprocess
import sys
import time
import types

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import TypeVar
from _fixtures import FIXTURES
from helpers import PLAN_TOOLS, PREDICT, ROOT, SCRIPTS, gitops, make_plan, pt, run as run_pt
from helpers.fleet import BRIEF, built, claim as claim_remote_apply_symlink_1211, collect_change, done, entries as remote_entries, env
from helpers.fleet import fixed, fixer, frc, git as cgit, saved_dir
from helpers.gitops import ENV as ENV_commit_claim_note_419, HERE as HERE_autocommit, PLAN_FIX as PLAN_FIX_autocommit, caller_git
from helpers.gitops import git as git_commit_claim_note_419, make_repo as make_repo_commit_claim_note_419
from helpers.gitops import run as run_commit_claim_note_419, write as write_commit_claim_note_419
from helpers.run_scripts import ENV, FIX, HERE as HERE_run_scripts, OVERRIDES, PLAN_FIX, _env, git, make_repo, plan_args, ready, run, write
from helpers.runner import OUT
from helpers.workflow import HERE as HERE_spawn_free, PLAN as PLAN_commit_never_silent, SPAWN_FREE_ENV as ENV_spawn_free
from helpers.workflow import commit as commit_commit_never_silent, log_text, setup as setup_commit_never_silent
from helpers.workflow import spawn_free_git as git_spawn_free, spawn_free_run as run_spawn_free, spawn_free_write as write_spawn_free
from helpers.workflow import wave0_plan as plan_commit_t0_stubs
from superlite import cli
from superlite.core import proc as _pyrun, state
from superlite.fleet import io, io as fleet_io, state as fleet_state, wire as _fleet_wire
from superlite.gitops import autocommit, trees
from superlite.orchestrator import corrections
from superlite.plan import next_tasks as nt
from superlite.workflow import commit_task, dispatch, findings, finish, format_edit, hints as workflow_hints, plan_tools
from superlite.workflow import remote_apply as ra, render_edit, run_tests as rt, task as task_task_also_edit_745
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]

cli.wire()
HOST_VARS = ("CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR", "CLAUDE_PROJECT_DIR", "CLAUDE_ENV_FILE",
             "SUPERLITE_PROJECT_DIR", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_FORK_SUBAGENT", "SUPERLITE_FLEET_WORKER",
             "SUPERLITE_FLEET_AGENT", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "T3CODE_THREAD_ID", "T3CODE_CLI_PATH",
             "SUPERLITE_DISK_FLOOR_MIN_GB")
OFF = ("SUPERLITE_DISK_FLOOR_GB", "SUPERLITE_DISK_WARN_GB", "SUPERLITE_DISK_REMEASURE_S", "SUPERLITE_FORECAST_LIVE", "SUPERLITE_MACHINE_LIMIT",
       "SUPERLITE_MACHINE_FLOOR", "SUPERLITE_MCP_CHECK", "SUPERLITE_LEAD_CAP_LIVE", "SUPERLITE_IN_PROGRESS_LIVE", "SUPERLITE_AUTH_STATUS_LIVE")

@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """The tests/scripts isolation: a test home, no host session, no live machine probes."""
    for var in OFF:
        monkeypatch.setenv(var, "0")
    for var, sub in (("SUPERLITE_HOME", "_sl_home"), ("SUPERLITE_USER_TEST_CMD", "_user_test_cmd.json"),
                     ("SUPERLITE_DERIVED_DATA_HOME", "_derived_data"), ("SUPERLITE_SCRATCH_HOME", "_scratch")):
        monkeypatch.setenv(var, str(tmp_path / sub))
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "1")
    for var in HOST_VARS:
        monkeypatch.delenv(var, raising=False)

TESTS_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"  # the folder the merged tests came from: fixtures and scripts beside them


_T = TypeVar("_T")


def _marks(marks: pytest.MarkDecorator | list[pytest.MarkDecorator]) -> Callable[[_T], _T]:
    """Apply one merged source file's module-level pytestmark to each of its tests."""
    def apply(obj: _T) -> _T:
        for mark in marks if isinstance(marks, list) else [marks]:
            obj = mark(obj)
        return obj
    return apply


# ---- test_commit_also
# commit_task --also FILE --ruling TEXT, and the ticket key in commit messages.
HERE = TESTS_SCRIPTS

OFF_commit_also = {**ENV, "SUPERLITE_AUTOCOMMIT": "0"}

RULING = "protocol change breaks the double"

def commit(repo, *args, env=ENV):
    return run("commit_task", *args, "--plan", "plan.md", cwd=repo, env=env)

def files_of(repo, rev="HEAD"):
    return sorted(git(repo, "show", "--name-only", "--format=", rev).split())

def ledger(repo):
    p = repo / ".superlite" / "progress.md"
    return p.read_text(encoding="utf-8") if p.exists() else ""

def with_ticket(repo, key="PIX-1277"):
    p = repo / "plan.md"
    p.write_text(p.read_text(encoding="utf-8").replace("# Fixture plan\n", f"# Fixture plan\n\n**Ticket:** {key}\n", 1),
                 encoding="utf-8")

def test_also_commits_other_tasks_file(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "src/b.py", "B = 1\n")  # owned by T2
    r = commit(repo, "T1", "--also", "src/b.py", "--ruling", RULING)
    assert r.returncode == 0, r.stdout + r.stderr
    assert files_of(repo) == ["src/a.py", "src/b.py"]

def test_also_commits_unowned_file(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "Tests/Doubles/Fake.txt", "fake\n")
    r = commit(repo, "T1", "--also", "Tests/Doubles/Fake.txt", "--ruling", RULING)
    assert r.returncode == 0, r.stdout + r.stderr
    assert files_of(repo) == ["Tests/Doubles/Fake.txt", "src/a.py"]

def test_also_unchanged_file_noted_and_ignored(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    r = commit(repo, "T1", "--also", "README.md", "--ruling", RULING)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "README.md" in r.stderr and "unchanged" in r.stderr
    assert files_of(repo) == ["src/a.py"]
    assert "Ruling" not in ledger(repo)

def test_also_needs_ruling(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "src/b.py", "B = 1\n")
    write(repo, "x.txt", "x\n")
    r = commit(repo, "T1", "T2", "--also", "x.txt", "--ruling", RULING)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "rev-list", "--count", "HEAD") == "3"
    r = commit(repo, "T1", "--also", "x.txt")
    assert r.returncode == 2 and "--ruling" in r.stderr

def test_ruling_line_written(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "x.txt", "x\n")
    r = commit(repo, "T1", "--also", "x.txt", "--ruling", RULING, "--ledger", "led.md")
    assert r.returncode == 0, r.stdout + r.stderr
    text = (repo / "led.md").read_text(encoding="utf-8")
    assert f"- Ruling: T1 also commits x.txt - {RULING}" in text

def test_checkpoint_message_has_ticket(tmp_path):
    repo = make_repo(tmp_path)
    with_ticket(repo)
    write(repo, "src/a.py", "A = 1\n")
    r = commit(repo, "T1", env=OFF_commit_also)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "log", "-1", "--format=%s", r.stdout.strip()) == "PIX-1277 T1: parser"
    st = json.loads((repo / ".superlite" / "checkpoints.json").read_text(encoding="utf-8"))
    assert st["entries"][-1]["title"] == "PIX-1277 T1: parser"

def test_real_commit_message_has_ticket(tmp_path):
    repo = make_repo(tmp_path)
    with_ticket(repo)
    write(repo, "src/a.py", "A = 1\n")
    r = commit(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "log", "-1", "--format=%s") == "PIX-1277 T1: parser"

def test_message_and_ticket_unit(tmp_path):
    p = tmp_path / "p.md"
    p.write_text("# P\n\n**Ticket:** PIX-9\n\n## 1\n", encoding="utf-8")
    assert autocommit.ticket(str(p)) == "PIX-9"
    assert autocommit.subject("T2", "tag counts", str(p)) == "PIX-9 T2: tag counts"
    p.write_text("# P\n", encoding="utf-8")
    assert autocommit.ticket(str(p)) is None
    assert autocommit.subject("T2", "tag counts", str(p)) == "T2: tag counts"
    assert autocommit.subject("T2", "tag counts", None) == "T2: tag counts"
    assert autocommit.ticket(str(tmp_path / "missing.md")) is None

def test_also_dot_slash_path_normalised(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "Tests/Fake.txt", "fake\n")
    r = commit(repo, "T1", "--also", "./Tests/Fake.txt", "--ruling", RULING)
    assert r.returncode == 0, r.stdout + r.stderr
    assert files_of(repo) == ["Tests/Fake.txt", "src/a.py"]

def test_ticket_header_and_task_block(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text("# P\n\n## Section\n\n### T1 x\n**Ticket:** BODY-1\n", encoding="utf-8")
    assert autocommit.ticket(str(p)) is None
    assert autocommit.subject("T1", "x", str(p)) == "BODY-1 T1: x"

def test_also_directory_with_untracked_files(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "fixtures/noise/one.txt", "1\n")
    write(repo, "fixtures/noise/sub/two.txt", "2\n")
    r = commit(repo, "T1", "--also", "fixtures/noise", "--ruling", RULING, "--ledger", "led.md")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "unchanged" not in r.stderr
    assert files_of(repo) == ["fixtures/noise/one.txt", "fixtures/noise/sub/two.txt", "src/a.py"]

def test_also_directory_trailing_slash(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "fixtures/noise/one.txt", "1\n")
    r = commit(repo, "T1", "--also", "fixtures/noise/", "--ruling", RULING, "--ledger", "led.md")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "fixtures/noise/one.txt" in files_of(repo)
    assert "also commits fixtures/noise/ - " in (repo / "led.md").read_text(encoding="utf-8")


# ---- test_commit_scope_batch
# commit_task: recorded --also files stay accepted, deleted files, docs.md of an owned folder.
CP = {**ENV, "SUPERLITE_AUTOCOMMIT": "0"}  # checkpoint mode

RULING_commit_scope_batch = "needed"

DOCS_PLAN = """# Docs plan

## 9. Implementation plan

### T1 · one · Complexity 3 · Est. context 20k · Est. time 1 min

**Owns:** `src/pkg/a.py`
**Produces:** none

### T2 · two · Complexity 3 · Est. context 20k · Est. time 1 min

**Owns:** `src/pkg/docs.md`
**Produces:** none
"""

def commit_commit_scope_batch(repo, *args, env=CP):
    return run("commit_task", *args, "--plan", "plan.md", cwd=repo, env=env)

def entries(repo):
    return json.loads((repo / ".superlite" / "checkpoints.json").read_text(encoding="utf-8"))["entries"]

def setup(tmp_path, *extra):
    repo = make_repo(tmp_path)
    for rel in extra:
        write(repo, rel, "base\n")
    if extra:
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "more")
    return repo

def recorded(tmp_path):
    repo = setup(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "x.md", "x\n")
    r = commit_commit_scope_batch(repo, "T1", "--also", "x.md", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    write(repo, "src/b.py", "B = 1\n")
    return repo

def test_also_file_stays_accepted(tmp_path):
    repo = recorded(tmp_path)
    r = commit_commit_scope_batch(repo, "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "out-of-scope" not in r.stdout
    assert entries(repo)[-1]["files"] == ["src/b.py"]

def test_also_file_changed_again_commits_with_owner(tmp_path):
    repo = recorded(tmp_path)
    write(repo, "x.md", "changed again\n")
    r = commit_commit_scope_batch(repo, "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "x.md" not in entries(repo)[-1]["files"]
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "x.md" in entries(repo)[-1]["files"]

def test_also_deleted_file_accepted(tmp_path):
    repo = setup(tmp_path, "x.md")
    write(repo, "src/a.py", "A = 1\n")
    (repo / "x.md").unlink()
    r = commit_commit_scope_batch(repo, "T1", "--also", "x.md", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    write(repo, "src/b.py", "B = 1\n")
    r = commit_commit_scope_batch(repo, "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "out-of-scope" not in r.stdout

def test_deleted_file_not_recorded_blocks(tmp_path):
    repo = setup(tmp_path, "x.md")
    write(repo, "src/b.py", "B = 1\n")
    (repo / "x.md").unlink()
    r = commit_commit_scope_batch(repo, "T2")
    assert r.returncode == 1
    assert "out-of-scope x.md" in r.stdout

def test_also_several_files_one_flag(tmp_path):
    repo = setup(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "x.md", "x\n")
    write(repo, "y.md", "y\n")
    r = commit_commit_scope_batch(repo, "T1", "--also", "x.md", "y.md", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    led = (repo / ".superlite" / "progress.md").read_text(encoding="utf-8")
    assert led.count("Ruling: T1 also commits") == 2

def test_also_repeated_flag_still_works(tmp_path):
    repo = setup(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "x.md", "x\n")
    write(repo, "y.md", "y\n")
    r = commit_commit_scope_batch(repo, "T1", "--also", "x.md", "--also", "y.md", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    assert {"x.md", "y.md"} <= set(entries(repo)[-1]["files"])

def docs_repo(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "plan.md").write_text(DOCS_PLAN, encoding="utf-8")
    write(repo, "src/pkg/a.py", "A = 1\n")
    return repo

def test_folder_docs_md_joins_task(tmp_path):
    repo = docs_repo(tmp_path)
    for p in ("docs.md", "src/docs.md"):
        write(repo, p, "d\n")
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert {"docs.md", "src/docs.md"} <= set(entries(repo)[-1]["files"])

def test_folder_docs_md_three_files_unowned(tmp_path):
    repo = docs_repo(tmp_path)
    (repo / "plan.md").write_text(DOCS_PLAN.replace("`src/pkg/docs.md`", "`src/pkg/other.py`").replace("`src/pkg/a.py`", "`src/pkg/a.py`"), encoding="utf-8")
    for p in ("docs.md", "src/docs.md", "src/pkg/docs.md"):
        write(repo, p, "d\n")
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert {"docs.md", "src/docs.md", "src/pkg/docs.md"} <= set(entries(repo)[-1]["files"])

def test_also_flag_before_task_id(tmp_path):
    repo = setup(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "x.md", "x\n")
    r = commit_commit_scope_batch(repo, "--also", "x.md", "T1", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "x.md" in entries(repo)[-1]["files"]

def test_also_directory_entry_recorded(tmp_path):
    repo = setup(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "fx/one.txt", "1\n")
    write(repo, "fx/two.txt", "2\n")
    r = commit_commit_scope_batch(repo, "T1", "--also", "fx/", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    write(repo, "src/b.py", "B = 1\n")
    r = commit_commit_scope_batch(repo, "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "out-of-scope" not in r.stdout

def test_tracked_tests_docs_md_joins_its_folder_owner(tmp_path):
    repo = setup(tmp_path, "tests/docs.md")
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "tests/docs.md", "changed\n")
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "left uncommitted (a test outside T1's Owns;" not in r.stderr
    assert "tests/docs.md" in entries(repo)[-1]["files"]

def test_unowned_docs_folder_md_never_joins(tmp_path):
    repo = setup(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "docs/docs.md", "d\n")
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "docs/docs.md" not in entries(repo)[-1]["files"]

def test_docs_md_joins_with_glob_owns(tmp_path):
    repo = make_repo(tmp_path)
    txt = (repo / "plan.md").read_text(encoding="utf-8")
    (repo / "plan.md").write_text(txt.replace("`src/a.py`", "`src/pkg/**/*.py`", 1), encoding="utf-8")
    write(repo, "src/pkg/a.py", "A = 1\n")
    write(repo, "src/pkg/docs.md", "d\n")
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "src/pkg/docs.md" in entries(repo)[-1]["files"]

def test_other_folder_docs_md_blocks(tmp_path):
    repo = docs_repo(tmp_path)
    write(repo, "lib/docs.md", "d\n")
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode == 1
    assert "out-of-scope lib/docs.md" in r.stdout

def test_docs_md_owned_by_other_left_alone(tmp_path):
    repo = docs_repo(tmp_path)
    write(repo, "src/pkg/docs.md", "d\n")
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "src/pkg/docs.md" not in entries(repo)[-1]["files"]

def test_blocked_incident_resolved_by_later_commit(tmp_path):
    from superlite.workflow import finish
    repo = setup(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "stray.py", "S = 1\n")
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode == 1
    log = repo / ".superlite" / "incidents.jsonl"
    assert [e["file"] for e in finish.open_incidents(log)] == ["stray.py"]
    r = commit_commit_scope_batch(repo, "T1", "--also", "stray.py", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    assert finish.open_incidents(log) == []

def test_commit_mode_unchanged(tmp_path):
    repo = setup(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "stray.txt", "S\n")
    r = commit_commit_scope_batch(repo, "T1", env=ENV)
    assert r.returncode == 1
    assert "out-of-scope stray.txt" in r.stdout

def kinds(log):
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()]

def test_resolved_entry_only_for_blocked_no_duplicate(tmp_path):
    repo = setup(tmp_path)
    log = repo / ".superlite" / "incidents.jsonl"
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "stray.py", "S = 1\n")
    assert commit_commit_scope_batch(repo, "T1").returncode == 1
    r = commit_commit_scope_batch(repo, "T1", "--also", "stray.py", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    n = len([e for e in kinds(log) if e.get("file") == "stray.py"])
    write(repo, "src/b.py", "B = 1\n")
    assert commit_commit_scope_batch(repo, "T2").returncode == 0
    assert len([e for e in kinds(log) if e.get("file") == "stray.py"]) == n
    assert not [e for e in kinds(log) if e.get("file") == "src/b.py"]

def test_failed_commit_writes_no_resolved_entry(tmp_path):
    repo = setup(tmp_path)
    log = repo / ".superlite" / "incidents.jsonl"
    write(repo, "src/a.py", "def broken(:\n")
    write(repo, "stray.py", "S = 1\n")
    assert commit_commit_scope_batch(repo, "T1").returncode == 1
    r = commit_commit_scope_batch(repo, "T1", "--also", "stray.py", "--ruling", RULING_commit_scope_batch)
    assert r.returncode != 0
    assert [e for e in kinds(log) if e.get("resolution") == "resolved"] == []

def test_unhashable_existing_path_counts_as_changed(tmp_path, monkeypatch):
    from superlite.workflow import commit_task
    monkeypatch.chdir(tmp_path)
    (tmp_path / "u.md").write_text("u\n", encoding="utf-8")

    class R:
        stdout = ""

    monkeypatch.setattr(commit_task, "git", lambda *a, **k: R())  # ls-tree and hash-object both empty
    assert commit_task.changed_vs_parent(["u.md"]) == ["u.md"]

def test_also_counts_for_every_task_in_the_call(tmp_path):
    repo = setup(tmp_path)
    write(repo, "stray.txt", "s\n")  # blocks T1
    write(repo, "x.md", "x\n")
    write(repo, "src/b.py", "B = 1\n")
    r = commit_commit_scope_batch(repo, "T1", "T2", "--also", "x.md", "--ruling", RULING_commit_scope_batch)
    assert "out-of-scope x.md" not in r.stdout, r.stdout + r.stderr
    assert "T1 FAILED" in r.stdout
    assert "x.md" not in r.stdout.split("hint:")[-1]

def test_claimed_file_left_uncommitted(tmp_path):
    repo = setup(tmp_path)
    r = commit_commit_scope_batch(repo, "T5", "--claim", "x.md", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "T5 claimed x.md" in r.stdout
    assert "Ruling: T5 also commits x.md - needed" in (repo / ".superlite" / "progress.md").read_text(encoding="utf-8")
    write(repo, "x.md", "x\n")
    write(repo, "src/main.py", "M = 1\n")
    r = commit_commit_scope_batch(repo, "T6")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "left uncommitted (claimed by T5; commit_task T5 commits it once T5 is done): x.md" in r.stderr
    assert entries(repo)[-1]["files"] == ["src/main.py"]

def test_claim_without_ruling_exits_2(tmp_path):
    repo = setup(tmp_path)
    r = commit_commit_scope_batch(repo, "T5", "--claim", "x.md")
    assert r.returncode == 2
    assert "--ruling" in r.stderr

def test_claim_accepts_task_id_after_files(tmp_path):
    repo = setup(tmp_path)
    r = commit_commit_scope_batch(repo, "--claim", "x.md", "T5", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "T5 claimed x.md" in r.stdout

def test_claim_with_also_exits_2(tmp_path):
    repo = setup(tmp_path)
    r = commit_commit_scope_batch(repo, "T5", "--claim", "x.md", "--also", "y.md", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 2
    assert "cannot be combined" in r.stderr


# ---- test_commit_also_owned
# commit_task: --also files stay owned by their task; several tasks; also_owned parsing.
def test_also_file_changed_again_commits_with_owner__commit_also_owned(tmp_path):
    repo = recorded(tmp_path)
    write(repo, "x.md", "again\n")
    assert commit_commit_scope_batch(repo, "T2").returncode == 0
    assert "x.md" not in entries(repo)[-1]["files"]
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "x.md" in entries(repo)[-1]["files"]

def test_also_owned_by_other_task_not_out_of_scope(tmp_path):
    repo = recorded(tmp_path)
    write(repo, "x.md", "again\n")
    r = commit_commit_scope_batch(repo, "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "out-of-scope" not in r.stdout

def test_also_multi_task_goes_to_first(tmp_path):
    repo = setup(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "src/b.py", "B = 1\n")
    write(repo, "x.md", "x\n")
    r = commit_commit_scope_batch(repo, "T1", "T2", "--also", "x.md", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Ruling: T1 also commits x.md" in (repo / ".superlite" / "progress.md").read_text(encoding="utf-8")
    t1 = [e for e in entries(repo) if e["task"] == "T1"][-1]
    assert "x.md" in t1["files"]

def test_also_owned_parses_ledger(tmp_path):
    led = tmp_path / "progress.md"
    led.write_text("- Ruling: T1 also commits x.md - needed\n- Ruling: T2 also commits lib/ - shared\n- other\n", encoding="utf-8")
    assert commit_task.also_owned(str(led)) == {"x.md": "T1", "lib/": "T2"}
    assert commit_task.also_owned(str(tmp_path / "missing.md")) == {}

def test_also_dir_entry_keeps_prefix(tmp_path):
    repo = setup(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "lib/a.py", "1\n")
    assert commit_commit_scope_batch(repo, "T1", "--also", "lib/", "--ruling", RULING_commit_scope_batch).returncode == 0
    write(repo, "lib/b.py", "2\n")
    write(repo, "src/b.py", "B = 1\n")
    assert commit_commit_scope_batch(repo, "T2").returncode == 0
    assert "lib/b.py" not in entries(repo)[-1]["files"]
    assert commit_commit_scope_batch(repo, "T1").returncode == 0
    assert "lib/b.py" in entries(repo)[-1]["files"]

def test_ruling_for_unknown_task_ignored(tmp_path):
    repo = setup(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    led = repo / ".superlite" / "progress.md"
    led.parent.mkdir(exist_ok=True)
    led.write_text("- Ruling: T99 also commits src/a.py - x\n", encoding="utf-8")
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr

def test_also_owned_accepts_bold_and_dash_in_ruling(tmp_path):
    led = tmp_path / "progress.md"
    led.write_text("- **Ruling:** T1 also commits a.md - x\n**Ruling:** T2 also commits b/ - why - more\n", encoding="utf-8")
    assert commit_task.also_owned(str(led)) == {"a.md": "T1", "b/": "T2"}


# ---- test_commit_also_touches_596
# #596: commit_task takes **Also-touches:** files and owned symlinks' targets; --claim names its next step; `### T1: Title` titles.
PLAN = """# Plan

### T1: enum payload · Complexity 2 · Est. context 20k

**Owns:** `src/a.py`, `src/link.py`
**Also-touches:** `src/b.py`

### T2 · user of the enum · Complexity 2 · Est. context 20k

**Owns:** `src/b.py`

### T3 — dashed · Complexity 1 · Est. context 20k

**Owns:** `src/c.py`
"""

def repo_with(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", PLAN)
    write(repo, "src/a.py", "A = 0\n")
    write(repo, "src/b.py", "B = 0\n")
    write(repo, "lib/real.py", "R = 0\n")
    try:
        os.symlink("../lib/real.py", repo / "src" / "link.py")
    except OSError:
        pytest.skip("no symlinks here")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "plan")
    return repo

def owns_after(repo, monkeypatch):
    monkeypatch.chdir(repo)
    info = nt.parse_plan(str(repo / "plan.md"))
    commit_task.add_also_owns(info, str(repo / ".superlite" / "progress.md"))
    return info

def test_add_also_owns_adds_plan_field_and_link_targets(tmp_path, monkeypatch):
    info = owns_after(repo_with(tmp_path), monkeypatch)
    assert info["T1"]["owns"] == ["src/a.py", "src/link.py", "src/b.py", "lib/real.py"]
    assert info["T2"]["owns"] == ["src/b.py"]

def test_link_outside_the_repo_adds_nothing(tmp_path, monkeypatch):
    repo = repo_with(tmp_path)
    (tmp_path / "outside.py").write_text("O = 0\n", encoding="utf-8")
    os.remove(repo / "src" / "link.py")
    os.symlink(str(tmp_path / "outside.py"), repo / "src" / "link.py")
    assert owns_after(repo, monkeypatch)["T1"]["owns"] == ["src/a.py", "src/link.py", "src/b.py"]

def test_also_touches_file_commits_with_its_task(tmp_path):
    repo = repo_with(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "src/b.py", "B = 1\n")
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted(entries(repo)[-1]["files"]) == ["src/a.py", "src/b.py"]
    assert git(repo, "log", "-1", "--format=%s", r.stdout.strip().splitlines()[-1]) == "T1: enum payload"

def test_owned_symlink_target_commits_with_its_task(tmp_path):
    repo = repo_with(tmp_path)
    (repo / "src" / "link.py").write_text("R = 1\n", encoding="utf-8")
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert entries(repo)[-1]["files"] == ["lib/real.py"]
    assert "outside every Owns" not in r.stderr and "out-of-scope" not in r.stdout

def test_claim_names_its_next_step(tmp_path):
    repo = repo_with(tmp_path)
    r = commit_commit_scope_batch(repo, "T2", "--claim", "src/a.py", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines()[-2:] == [
        "T2 claimed src/a.py", "next: commit_task T2 --plan plan.md (a claim commits nothing; it records the ruling)"]

def test_claim_with_several_tasks_names_also(tmp_path):
    repo = repo_with(tmp_path)
    r = commit_commit_scope_batch(repo, "T1", "T2", "--claim", "x.md", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 2
    assert ("error: --claim takes one task and commits nothing; to commit x.md with T1 and commit T2 in one call: "
            "commit_task T1 T2 --also x.md --ruling TEXT") in r.stderr

def test_heading_separators_leave_the_title(tmp_path):
    info = nt.parse_plan(str(repo_with(tmp_path) / "plan.md"))
    assert [info[t]["title"] for t in ("T1", "T2", "T3")] == ["enum payload", "user of the enum", "dashed"]

def test_link_target_in_a_dot_dot_prefixed_folder_is_owned(tmp_path, monkeypatch):
    repo = repo_with(tmp_path)
    write(repo, "..hid/real.py", "H = 0\n")
    os.remove(repo / "src" / "link.py")
    os.symlink("../..hid/real.py", repo / "src" / "link.py")
    assert owns_after(repo, monkeypatch)["T1"]["owns"] == ["src/a.py", "src/link.py", "src/b.py", "..hid/real.py"]


# ---- test_commit_baseline
# commit_task: an out-of-scope file is labelled by the stable.json baseline_dirty list; a file not in a recorded baseline is left uncommitted (#179).
def setup_commit_baseline(tmp_path, stable, dirty):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    for f in dirty:
        write(repo, f, "x\n")
    sl = repo / ".superlite"
    sl.mkdir(exist_ok=True)
    if stable is not None:
        (sl / "stable.json").write_text(stable if isinstance(stable, str) else json.dumps(stable), encoding="utf-8")
    return repo

def commit_commit_baseline(repo):
    return run("commit_task", "T1", "--plan", "plan.md", cwd=repo, env=ENV)

def test_baseline_file_labelled_dirty_before(tmp_path):
    repo = setup_commit_baseline(tmp_path, {"baseline_dirty": ["notes.txt"]}, ["notes.txt"])
    r = commit_commit_baseline(repo)
    assert r.returncode == 1
    assert "out-of-scope notes.txt (dirty before the run)" in r.stdout
    assert "dirty before the run" in (repo / ".superlite" / "incidents.jsonl").read_text(encoding="utf-8")

def test_new_foreign_file_left_uncommitted_during_run(tmp_path):  # #179: no longer a block, was "(changed during the run, not by a task)"
    repo = setup_commit_baseline(tmp_path, {"baseline_dirty": ["notes.txt"]}, ["other.py"])
    r = commit_commit_baseline(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "left uncommitted (outside every Owns): other.py" in r.stderr
    assert "out-of-scope" not in r.stdout

def test_no_baseline_key_keeps_plain_line(tmp_path):
    repo = setup_commit_baseline(tmp_path, {"other": 1}, ["other.py"])
    r = commit_commit_baseline(repo)
    assert r.returncode == 1
    assert "out-of-scope other.py\n" in r.stdout

@pytest.mark.parametrize("stable", [None, "{"])
def test_missing_or_broken_stable_json_keeps_plain_line(tmp_path, stable):
    repo = setup_commit_baseline(tmp_path, stable, ["other.py"])
    r = commit_commit_baseline(repo)
    assert r.returncode == 1
    assert "out-of-scope other.py\n" in r.stdout
    assert "Traceback" not in r.stderr

def test_empty_baseline_list_leaves_foreign_file_uncommitted_during_run(tmp_path):  # #179: as above
    repo = setup_commit_baseline(tmp_path, {"baseline_dirty": []}, ["other.py"])
    r = commit_commit_baseline(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "left uncommitted (outside every Owns): other.py" in r.stderr
    assert "out-of-scope" not in r.stdout


# ---- test_commit_claim_note_419
# #419 a claimed file prints no line when its claimer is in the call or the file is in a checkpoint; else the line says what to do.
PLAN_commit_claim_note_419 = """# Plan
**Goal:** x.

```mermaid
%% taskgraph
flowchart LR
  T1
  T2
  T3
  T4
```

### T1 a · Complexity 2 · Est. context 20k
**Owns:** src/a.py

### T2 b · Complexity 2 · Est. context 20k
**Owns:** src/b.py

### T3 c · Complexity 2 · Est. context 20k
**Owns:** src/c.py

### T4 d · Complexity 2 · Est. context 20k
**Owns:** src/d.py
"""

X = "notes/x.md"

def setup_commit_claim_note_419(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write_commit_claim_note_419(repo, "plan.md", PLAN_commit_claim_note_419)
    git_commit_claim_note_419(repo, "add", "-A")
    git_commit_claim_note_419(repo, "commit", "-q", "-m", "plan")
    return repo

def ck(repo, *args):
    return run_commit_claim_note_419("commit_task", *args, "--plan", "plan.md", cwd=repo, env=ENV_commit_claim_note_419)

def shas(r):
    return dict(ln.split()[:2] for ln in r.stdout.strip().splitlines())

def last_files(repo):
    return json.loads((repo / ".superlite" / "checkpoints.json").read_text(encoding="utf-8"))["entries"][-1]["files"]

def test_claimer_earlier_in_call_prints_nothing(tmp_path):
    repo = setup_commit_claim_note_419(tmp_path)
    write_commit_claim_note_419(repo, X, "x\n")
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    r = ck(repo, "T1", "T2", "--also", X, "--ruling", "needed")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "claimed by" not in r.stderr
    assert git_commit_claim_note_419(repo, "show", f"{shas(r)['T1']}:{X}") == "x"

def test_claimer_later_in_call_prints_nothing(tmp_path):
    repo = setup_commit_claim_note_419(tmp_path)
    assert ck(repo, "T4", "--claim", X, "--ruling", "needed").returncode == 0
    write_commit_claim_note_419(repo, X, "x\n")
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(repo, "src/d.py", "D = 1\n")
    r = ck(repo, "T1", "T4")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "claimed by" not in r.stderr
    assert git_commit_claim_note_419(repo, "show", f"{shas(r)['T4']}:{X}") == "x"

def test_file_in_claimers_checkpoint_prints_nothing(tmp_path):
    repo = setup_commit_claim_note_419(tmp_path)
    write_commit_claim_note_419(repo, X, "x\n")
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    assert ck(repo, "T1", "--also", X, "--ruling", "needed").returncode == 0
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    r = ck(repo, "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "claimed by" not in r.stderr
    assert last_files(repo) == ["src/b.py"]

def test_claimer_recheckpoint_in_call_prints_nothing(tmp_path):
    repo = setup_commit_claim_note_419(tmp_path)
    write_commit_claim_note_419(repo, X, "x\n")
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    assert ck(repo, "T1", "--also", X, "--ruling", "needed").returncode == 0
    write_commit_claim_note_419(repo, X, "x2\n")
    write_commit_claim_note_419(repo, "src/a.py", "A = 2\n")
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    r = ck(repo, "T1", "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "claimed by" not in r.stderr
    assert git_commit_claim_note_419(repo, "show", f"{shas(r)['T1']}:{X}") == "x2"

def test_changed_after_claimers_checkpoint_says_run(tmp_path):
    repo = setup_commit_claim_note_419(tmp_path)
    write_commit_claim_note_419(repo, X, "x\n")
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    assert ck(repo, "T1", "--also", X, "--ruling", "needed").returncode == 0
    write_commit_claim_note_419(repo, X, "x2\n")
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    r = ck(repo, "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"left uncommitted (claimed by T1, changed after its checkpoint; run commit_task T1): {X}" in r.stderr
    assert r.stderr.count("claimed by") == 1
    assert last_files(repo) == ["src/b.py"]

def test_uncommitted_claimer_says_once_done(tmp_path):
    repo = setup_commit_claim_note_419(tmp_path)
    assert ck(repo, "T4", "--claim", X, "--ruling", "needed").returncode == 0
    write_commit_claim_note_419(repo, X, "x\n")
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    r = ck(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"left uncommitted (claimed by T4; commit_task T4 commits it once T4 is done): {X}" in r.stderr
    assert last_files(repo) == ["src/a.py"]

def test_running_claimer_says_once_done(tmp_path):
    repo = setup_commit_claim_note_419(tmp_path)
    write_commit_claim_note_419(repo, X, "x\n")
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    assert ck(repo, "T1", "--also", X, "--ruling", "needed").returncode == 0
    (repo / ".superlite" / "pool.json").write_text(json.dumps({"agents": [{"busy": True, "current": "T1"}]}), encoding="utf-8")
    write_commit_claim_note_419(repo, X, "x2\n")
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    r = ck(repo, "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"left uncommitted (claimed by T1; commit_task T1 commits it once T1 is done): {X}" in r.stderr
    assert "changed after" not in r.stderr

def test_directory_claim_names_the_file(tmp_path):
    repo = setup_commit_claim_note_419(tmp_path)
    assert ck(repo, "T4", "--claim", "notes/", "--ruling", "needed").returncode == 0
    write_commit_claim_note_419(repo, "notes/y.md", "y\n")
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    r = ck(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "left uncommitted (claimed by T4; commit_task T4 commits it once T4 is done): notes/y.md" in r.stderr
    assert last_files(repo) == ["src/a.py"]


# ---- test_commit_foreign_edit_907
# #907: commit_task Tn fails when Tn edited a file another task owns.
PLAN_commit_foreign_edit_907 = """# P

## 9. Implementation plan

### T1 · one · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/a.py`

### T2 · two · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/map.py`

### T3 · three · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/c.py`
"""

@pytest.fixture
def run_commit_foreign_edit_907(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write(repo, "docs/plans/p.md", PLAN_commit_foreign_edit_907)
    for f in ("a", "map", "c"):
        write(repo, f"src/{f}.py", "X = 0\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "plan")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: None)
    sd = repo / ".superlite"
    sd.mkdir(exist_ok=True)
    return repo, sd, str(repo / "docs/plans/p.md")

def report(sd, label, files):
    p = sd / "fleet" / "reports" / f"{label}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"label": label, "role": "implementer", "files": files}), encoding="utf-8")
    return p

def pool(sd, busy):
    agents = [{"id": f"W{i}", "busy": True, "current": t} for i, t in enumerate(busy, 1)]
    (sd / "pool.json").write_text(json.dumps({"agents": agents}), encoding="utf-8")

def stable(sd, plan, dirty):
    (sd / "stable.json").write_text(json.dumps({"plan": plan, "baseline_dirty": dirty}), encoding="utf-8")

def entries_commit_foreign_edit_907(sd):
    return json.loads((sd / "checkpoints.json").read_text(encoding="utf-8"))["entries"]

def files(sd):
    return entries_commit_foreign_edit_907(sd)[-1]["files"]

def edit(repo, *names, n=1):
    for f in names:
        write(repo, f"src/{f}.py", f"X = {n}\n")

def go(args, p):
    return commit_task.main(args + ["--plan", p])

def test_report_names_foreign_file_fails(run_commit_foreign_edit_907, capsys):
    repo, sd, p = run_commit_foreign_edit_907
    edit(repo, "a", "map")
    report(sd, "T1", ["src/a.py", "src/map.py"])
    assert go(["T1"], p) == 1
    cap = capsys.readouterr()
    assert "T1 FAILED: edits src/map.py owned by T2" in cap.out
    assert f"next: commit_task T1 --also src/map.py --ruling TEXT --plan {p}" in cap.err
    assert not (sd / "checkpoints.json").exists()

def test_also_ruling_commits_it(run_commit_foreign_edit_907):
    repo, sd, p = run_commit_foreign_edit_907
    edit(repo, "a", "map")
    report(sd, "T1", ["src/a.py", "src/map.py"])
    assert go(["T1"], p) == 1
    assert go(["T1", "--also", "src/map.py", "--ruling", "needs the mapper"], p) == 0
    assert sorted(files(sd)) == ["src/a.py", "src/map.py"]
    assert "Ruling: T1 also commits src/map.py - needs the mapper" in (sd / "progress.md").read_text(encoding="utf-8")

def test_claim_then_commit(run_commit_foreign_edit_907):
    repo, sd, p = run_commit_foreign_edit_907
    edit(repo, "a", "map")
    report(sd, "T1", ["src/a.py", "src/map.py"])
    assert go(["T1", "--claim", "src/map.py", "--ruling", "x"], p) == 0
    assert go(["T1"], p) == 0
    assert "src/map.py" in files(sd)

def test_owner_in_call_commits_it(run_commit_foreign_edit_907, capsys):
    repo, sd, p = run_commit_foreign_edit_907
    edit(repo, "a", "map")
    report(sd, "T1", ["src/a.py", "src/map.py"])
    assert go(["T1", "T2"], p) == 0
    assert "FAILED" not in capsys.readouterr().out
    es = entries_commit_foreign_edit_907(sd)
    assert "src/map.py" in es[-1]["files"]
    assert "src/map.py" not in es[-2]["files"]

def test_owner_checkpointed_first(run_commit_foreign_edit_907):
    repo, sd, p = run_commit_foreign_edit_907
    edit(repo, "a", "map")
    assert go(["T2"], p) == 0
    report(sd, "T1", ["src/a.py", "src/map.py"])
    assert go(["T1"], p) == 0
    assert files(sd) == ["src/a.py"]

def test_two_files_reason_and_hint(run_commit_foreign_edit_907, capsys):
    repo, sd, p = run_commit_foreign_edit_907
    edit(repo, "a", "map", "c")
    report(sd, "T1", ["src/a.py", "src/map.py", "src/c.py"])
    assert go(["T1"], p) == 1
    cap = capsys.readouterr()
    assert "T1 FAILED: edits src/c.py owned by T3; edits src/map.py owned by T2" in cap.out
    assert f"next: commit_task T1 --also src/c.py src/map.py --ruling TEXT --plan {p}" in cap.err

def test_running_owner_hint(run_commit_foreign_edit_907, capsys):
    repo, sd, p = run_commit_foreign_edit_907
    pool(sd, ["T2"])
    edit(repo, "a", "map")
    report(sd, "T1", ["src/a.py", "src/map.py"])
    assert go(["T1"], p) == 1
    cap = capsys.readouterr()
    assert "T1 FAILED: edits src/map.py owned by T2" in cap.out
    assert (f"next: once T2 is done: commit_task T2 T1 --plan {p}, or "
            f"commit_task T1 --also src/map.py --ruling TEXT --plan {p}") in cap.err

def test_running_owner_without_report_silent(run_commit_foreign_edit_907, capsys):
    repo, sd, p = run_commit_foreign_edit_907
    pool(sd, ["T2"])
    edit(repo, "a", "map")
    report(sd, "T1", ["src/a.py"])
    assert go(["T1"], p) == 0
    cap = capsys.readouterr()
    assert files(sd) == ["src/a.py"]
    assert "edits" not in cap.out and "edits" not in cap.err

def test_foreign_only_change_fails_edits(run_commit_foreign_edit_907, capsys):
    repo, sd, p = run_commit_foreign_edit_907
    edit(repo, "map")
    report(sd, "T1", ["src/map.py"])
    assert go(["T1"], p) == 1
    out = capsys.readouterr().out
    assert "T1 FAILED: edits src/map.py owned by T2" in out
    assert "nothing to commit" not in out

def test_owned_note_dropped_on_failure(run_commit_foreign_edit_907, capsys):
    repo, sd, p = run_commit_foreign_edit_907
    edit(repo, "map")
    assert go(["T2"], p) == 0
    edit(repo, "map", n=2)
    edit(repo, "a")
    report(sd, "T1", ["src/a.py", "src/map.py"])
    capsys.readouterr()
    assert go(["T1"], p) == 1
    cap = capsys.readouterr()
    assert "T1 FAILED: edits src/map.py owned by T2" in cap.out
    assert "left uncommitted (owned by T2" not in cap.err

def test_stale_report_ignored(run_commit_foreign_edit_907, capsys):
    repo, sd, p = run_commit_foreign_edit_907
    edit(repo, "a")
    report(sd, "T1", ["src/a.py"])
    assert go(["T1"], p) == 0
    ct = int(subprocess.run(["git", "show", "-s", "--format=%ct", entries_commit_foreign_edit_907(sd)[-1]["sha"]],
                            capture_output=True, text=True, check=True).stdout.strip())
    rp = report(sd, "T1", ["src/a.py", "src/map.py"])
    os.utime(rp, (ct - 100, ct - 100))
    edit(repo, "a", "map", n=2)
    capsys.readouterr()
    assert go(["T1"], p) == 0
    assert files(sd) == ["src/a.py"]
    assert "edits" not in capsys.readouterr().out

def fallback_setup(run):
    repo, sd, p = run
    pool(sd, [])
    stable(sd, p, [])
    edit(repo, "a", "map")
    return repo, sd, p

def test_fallback_fails_single_task(run_commit_foreign_edit_907, capsys):
    repo, sd, p = fallback_setup(run_commit_foreign_edit_907)
    assert go(["T1"], p) == 1
    assert "T1 FAILED: edits src/map.py owned by T2" in capsys.readouterr().out

@pytest.mark.parametrize("case", ["no-pool", "other-running", "dirty-before", "no-baseline",
                                  "busy-editor", "two-task-call", "owner-committed"])
def test_fallback_off_cases(run_commit_foreign_edit_907, capsys, case):
    repo, sd, p = fallback_setup(run_commit_foreign_edit_907)
    args = ["T1"]
    if case == "no-pool":
        (sd / "pool.json").unlink()
    elif case == "other-running":
        pool(sd, ["T3"])
    elif case == "dirty-before":
        stable(sd, p, ["src/map.py"])
    elif case == "no-baseline":
        (sd / "stable.json").unlink()
    elif case == "busy-editor":
        (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {
            "W3": {"state": "busy", "role": "implementer", "task": "T3"}}}), encoding="utf-8")
    elif case == "two-task-call":
        edit(repo, "c")
        args = ["T1", "T3"]
    elif case == "owner-committed":
        assert go(["T1", "T2"], p) == 0
        edit(repo, "a", "map", n=2)
    capsys.readouterr()
    assert go(args, p) == 0
    cap = capsys.readouterr()
    assert "src/map.py" not in files(sd)
    assert "edits" not in cap.out
    if case == "owner-committed":
        assert "left uncommitted (owned by T2, changed after its checkpoint; run commit_task T2): src/map.py" in cap.err

def test_helpers(tmp_path):
    sd = tmp_path / "sd"
    rp = sd / "fleet" / "reports" / "T1.json"
    rp.parent.mkdir(parents=True)
    rp.write_text(json.dumps({"label": "T1", "files": ["src/map.py"]}), encoding="utf-8")
    os.utime(rp, (200, 200))
    assert commit_task.fresh_report_files(sd, "T1", 100) == ["src/map.py"]
    assert commit_task.fresh_report_files(sd, "T1", 300) == []
    assert commit_task.fresh_report_files(sd, "T1", None) == ["src/map.py"]
    assert commit_task.fresh_report_files(sd, "T9", None) == []
    led = tmp_path / "progress.md"
    led.write_text("- commit T1 abc1234\n- commit T2 def5678\n- commit T1 0123abc\n", encoding="utf-8")
    assert commit_task.last_checkpoint(str(led), "T1") == "0123abc"
    assert commit_task.last_checkpoint(str(led), "T3") is None
    assert commit_task.last_checkpoint(str(tmp_path / "none.md"), "T1") is None
    ok = tmp_path / "ok.json"
    ok.write_text('{"agents": []}', encoding="utf-8")
    lst = tmp_path / "l.json"
    lst.write_text("[1]", encoding="utf-8")
    bad = tmp_path / "b.json"
    bad.write_text("nope", encoding="utf-8")
    assert commit_task.pool_readable(str(ok)) is True
    assert commit_task.pool_readable(str(tmp_path / "missing.json")) is False
    assert commit_task.pool_readable(str(lst)) is False
    assert commit_task.pool_readable(str(bad)) is False


# ---- test_commit_pix_v2
# commit_task: hyphenated import roots, docs never block, one hint line, UTF-8-safe ledger.
HY = "config/skills/reviewing-periods/scripts"

HEAD = "# P\n\n## 9. Implementation plan\n\n"

def task(n, owns, produces=""):
    out = f"### T{n} · t{n} · Complexity 2 · Est. context 10k · Est. time 1 min\n\n"
    out += "**Owns:** " + ", ".join(f"`{o}`" for o in owns) + "\n"
    if produces:
        out += f"**Produces:** {produces}\n"
    return out + "\n"

def repo_with_commit_pix_v2(tmp_path, *tasks):
    repo = make_repo(tmp_path)
    (repo / "plan.md").write_text(HEAD + "".join(tasks), encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "plan")
    return repo

def commit_commit_pix_v2(repo, *args):
    return run("commit_task", *args, "--plan", "plan.md", cwd=repo, env=ENV)

def hyphen_repo(tmp_path):
    files = [f"{HY}/review/__init__.py", f"{HY}/review/shell.py", f"{HY}/review/model.py"]
    repo = repo_with_commit_pix_v2(tmp_path, task(1, files, "review.shell.run_json(argv: list[str]) -> dict"))
    write(repo, files[0], "")
    write(repo, files[2], "class X:\n    pass\n")
    write(repo, files[1], "from review.model import X\n\n\ndef run_json(argv):\n    return X\n")
    return repo

def test_hyphen_package_imports(tmp_path):
    repo = hyphen_repo(tmp_path)
    write(repo, ".superlite/test-cmd.json", json.dumps({"test": "pytest", "pythonpath": [HY]}))
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip() == git(repo, "rev-parse", "HEAD")
    assert "ModuleNotFoundError" not in r.stdout

def test_hyphen_package_derived_from_plan(tmp_path):
    repo = hyphen_repo(tmp_path)
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ModuleNotFoundError" not in r.stdout

def test_plain_src_import_unchanged(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["src/a.py", "src/b.py"]))
    write(repo, "src/b.py", "B = 1\n")
    write(repo, "src/a.py", "from b import B\n")
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr

def test_import_errors_roots_param(tmp_path, monkeypatch):
    write(tmp_path, "d-x/pkg/__init__.py", "")
    write(tmp_path, "d-x/pkg/m.py", "from pkg import nothing_here\n")
    monkeypatch.chdir(tmp_path)
    bad = commit_task.import_errors(["d-x/pkg/m.py"], ["d-x"])
    assert len(bad) == 1 and "ImportError" in bad[0][2]
    assert commit_task.import_errors([]) == []

def test_untracked_docs_not_blocking(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["src/a.py"]))
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "docs/spec.md", "s\n")
    write(repo, "docs/research/x.md", "x\n")
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "out-of-scope" not in r.stdout and "hint:" not in r.stdout
    assert git(repo, "show", "--name-only", "--format=", "HEAD") == "src/a.py"
    st = git(repo, "status", "--porcelain", "--untracked-files=all")
    assert "?? docs/spec.md" in st and "?? docs/research/x.md" in st

def test_owned_doc_still_committed(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["docs/guide.md"]))
    write(repo, "docs/guide.md", "g\n")
    write(repo, "docs/other.md", "o\n")
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", "--name-only", "--format=", "HEAD") == "docs/guide.md"

def test_hint_once_for_two_tasks(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["src/a.py"]), task(2, ["src/b.py"]))
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "src/b.py", "B = 1\n")
    write(repo, "src/stray.py", "S = 1\n")
    r = commit_commit_pix_v2(repo, "T1", "T2")
    lines = r.stdout.splitlines()
    assert lines.count("out-of-scope src/stray.py") == 2, r.stdout
    hint = "hint: commit or exclude these files, they are outside every Owns: src/stray.py"
    assert lines.count(hint) == 1, r.stdout
    assert sum(ln.startswith("hint:") for ln in lines) == 1

def test_ledger_with_ff_byte(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["src/a.py"]))
    write(repo, "src/a.py", "A = 1\n")
    led = repo / ".superlite" / "progress.md"
    led.parent.mkdir(exist_ok=True)
    led.write_bytes(b"# Progress ledger\n\n- Ruling: bad \xff byte\n")
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert b"- commit T1 " in led.read_bytes()

def test_ruling_with_surrogate_written_utf8(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["src/a.py"]), task(2, ["src/b.py"]))
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "src/b.py", "B = 1\n")
    r = commit_commit_pix_v2(repo, "T1", "--also", "src/b.py", "--ruling", "why \udcff here")
    assert r.returncode == 0, r.stdout + r.stderr
    text = (repo / ".superlite" / "progress.md").read_bytes().decode("utf-8")
    assert "why \ufffd here" in text


# ---- test_commit_import_gate_471
# commit_task import gate: files no import can name are skipped, optional dependencies warn (#471).
OPT = '[project.optional-dependencies]\nnotebooks = ["marimo_absent_xyz>=0.9"]\n'

NEW_PY = pytest.mark.skipif(sys.version_info < (3, 11), reason="needs tomllib")

def test_dashed_folder_file_is_skipped(tmp_path):
    write(tmp_path, "agents/macos-import/fake_api.py", "import sys\nsys.exit(3)\n")
    notes = []
    assert commit_task.import_errors(["agents/macos-import/fake_api.py"], [], root=tmp_path, notes=notes) == []
    assert notes == [("skip", "agents/macos-import/fake_api.py", 0, "no module name")]

def test_non_identifier_stem_is_skipped(tmp_path):
    a = "docs/plans/2026-11-10-x.dash-120-migration.py"
    b = "notebooks/01_frame.py"
    write(tmp_path, a, 'raise RuntimeError("ran")\n')
    write(tmp_path, b, "import marimo_absent_xyz\n")
    notes = []
    assert commit_task.import_errors([a, b], [], root=tmp_path, notes=notes) == []
    assert notes == [("skip", a, 0, "no module name"), ("skip", b, 0, "no module name")]

def test_identifier_namespace_file_still_checked(tmp_path):
    write(tmp_path, "notebooks/frame.py", "import module_that_does_not_exist_xyz\n")
    notes = []
    errs = commit_task.import_errors(["notebooks/frame.py"], [], root=tmp_path, notes=notes)
    assert len(errs) == 1 and errs[0][:2] == ("notebooks/frame.py", 1)
    assert errs[0][2].startswith("ModuleNotFoundError")
    assert notes == []

@NEW_PY
def test_optional_dependency_is_a_warning(tmp_path):
    write(tmp_path, "pyproject.toml", OPT)
    write(tmp_path, "notebooks/frame.py", "import marimo_absent_xyz\n")
    notes = []
    assert commit_task.import_errors(["notebooks/frame.py"], [], root=tmp_path, notes=notes) == []
    assert notes == [("warn", "notebooks/frame.py", 1, "ModuleNotFoundError: No module named 'marimo_absent_xyz'")]

@NEW_PY
def test_main_dependency_is_an_environment_gap(tmp_path):
    """#1068 reverses #471's block: a declared main dependency missing from the environment is a gap, not a code error."""
    write(tmp_path, "pyproject.toml", '[project]\ndependencies = ["marimo_absent_xyz"]\n' + OPT)
    write(tmp_path, "notebooks/frame.py", "import marimo_absent_xyz\n")
    notes = []
    assert commit_task.import_errors(["notebooks/frame.py"], [], root=tmp_path, notes=notes) == []
    assert [n[:3] for n in notes] == [("env", "notebooks/frame.py", 1)]

@NEW_PY
def test_optional_deps_poetry_groups(tmp_path):
    write(tmp_path, "pyproject.toml", '[tool.poetry.dependencies]\npython = "^3.11"\nrequests = "^2"\n'
          '[tool.poetry.group.nb.dependencies]\nmarimo = "*"\nrequests = "*"\n')
    assert commit_task.optional_deps(tmp_path) == {"marimo"}

@NEW_PY
def test_optional_deps_names(tmp_path):
    write(tmp_path, "pyproject.toml", '[project]\ndependencies = ["requests>=2"]\n'
          '[project.optional-dependencies]\nnotebooks = ["marimo>=0.9", "Plotly.Express"]\n'
          '[dependency-groups]\ndev = ["pytest", {include-group = "notebooks"}]\n'
          '[tool.uv]\ndev-dependencies = ["ruff"]\n')
    assert commit_task.optional_deps(tmp_path) == {"marimo", "plotly_express", "pytest", "ruff"}
    write(tmp_path, "pyproject.toml", "[project\n")
    assert commit_task.optional_deps(tmp_path) == set()
    (tmp_path / "pyproject.toml").unlink()
    assert commit_task.optional_deps(tmp_path) == set()

@NEW_PY
def test_commit_prints_skip_and_warning(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["tools-x/gen.py", "notebooks/frame.py"]))
    write(repo, "pyproject.toml", OPT)
    from helpers.run_scripts import git
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "pyproject")
    write(repo, "tools-x/gen.py", "X = 1\n")
    write(repo, "notebooks/frame.py", "import marimo_absent_xyz\n")
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    skip = "import check skipped (no module name): tools-x/gen.py"
    warn = ("import warning notebooks/frame.py:1 ModuleNotFoundError: No module named 'marimo_absent_xyz' "
            "(optional dependency not installed; not blocking)")
    assert r.stderr.count(skip) == 1
    assert r.stderr.count(warn) == 1


# ---- test_commit_import_packages
# commit_task import check: a file inside a package imports by its dotted name from the package base.
REPO = HERE.parent.parent

def test_real_probe_pack_imports():
    pack = REPO / "skills/subagent-driven-development/probes/pack"
    files = sorted(p.relative_to(REPO).as_posix() for p in pack.glob("*.py"))
    assert files
    assert commit_task.import_errors(files, [], root=REPO) == []

def test_package_under_dashed_folder(tmp_path):
    write(tmp_path, "d-x/probes/pack/__init__.py", "")
    write(tmp_path, "d-x/probes/pack/_common.py", "P = 1\n")
    write(tmp_path, "d-x/probes/pack/file.py", "from pack._common import P\n")
    assert commit_task.import_errors(["d-x/probes/pack/file.py"], [], root=tmp_path) == []

def test_relative_import_in_package(tmp_path):
    write(tmp_path, "d-x/lib/pkg/__init__.py", "")
    write(tmp_path, "d-x/lib/pkg/a.py", "X = 1\n")
    write(tmp_path, "d-x/lib/pkg/b.py", "from .a import X\n")
    assert commit_task.import_errors(["d-x/lib/pkg/b.py"], [], root=tmp_path) == []

def test_nested_package_base(tmp_path):
    write(tmp_path, "d-x/top/pkg/__init__.py", "")
    write(tmp_path, "d-x/top/pkg/sub/__init__.py", "")
    write(tmp_path, "d-x/top/pkg/sub/n.py", "N = 2\n")
    write(tmp_path, "d-x/top/pkg/sub/m.py", "from pkg.sub.n import N\n")
    assert commit_task.import_errors(["d-x/top/pkg/sub/m.py"], [], root=tmp_path) == []

def test_package_init_itself(tmp_path):
    write(tmp_path, "d-x/probes/pack/_common.py", "P = 1\n")
    write(tmp_path, "d-x/probes/pack/__init__.py", "from pack._common import P\n")
    assert commit_task.import_errors(["d-x/probes/pack/__init__.py"], [], root=tmp_path) == []

def test_broken_import_in_package_still_reported(tmp_path):
    write(tmp_path, "d-x/probes/pack/__init__.py", "")
    write(tmp_path, "d-x/probes/pack/_common.py", "P = 1\n")
    write(tmp_path, "d-x/probes/pack/bad.py", "from pack._common import Missing\n")
    errs = commit_task.import_errors(["d-x/probes/pack/bad.py"], [], root=tmp_path)
    assert len(errs) == 1
    assert errs[0][0] == "d-x/probes/pack/bad.py"
    assert errs[0][1] == 1
    assert errs[0][2].startswith("ImportError")

def test_plain_dashed_file_unchanged(tmp_path):
    write(tmp_path, "d-x/tool.py", "import helper\n")
    write(tmp_path, "d-x/helper.py", "H = 1\n")
    assert commit_task.import_errors(["d-x/tool.py"], [], root=tmp_path) == []

def test_dashed_package_name_falls_back(tmp_path):
    write(tmp_path, "d-x/my-pkg/__init__.py", "")
    write(tmp_path, "d-x/my-pkg/m.py", "import os\n")
    assert commit_task.import_errors(["d-x/my-pkg/m.py"], [], root=tmp_path) == []

def test_walk_stops_at_root(tmp_path):
    write(tmp_path, "__init__.py", "")
    write(tmp_path, "d-x/__init__.py", "")
    write(tmp_path, "d-x/m.py", "M = 1\n")
    assert commit_task.import_errors(["d-x/m.py"], [], root=tmp_path) == []

def test_commit_task_commits_probe_like_package(tmp_path):
    files = ["d-x/probes/pack/__init__.py", "d-x/probes/pack/_common.py", "d-x/probes/pack/file.py"]
    repo = repo_with_commit_pix_v2(tmp_path, task(1, files))
    write(repo, files[0], "")
    write(repo, files[1], "P = 1\n")
    write(repo, files[2], "from pack._common import P\n")
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "No module named" not in r.stdout

def test_same_package_name_in_two_dashed_folders(tmp_path):
    for d in ("d-a", "d-b"):
        write(tmp_path, f"{d}/pack/__init__.py", "")
        write(tmp_path, f"{d}/pack/_common.py", "P = 1\n")
    write(tmp_path, "d-a/pack/file.py", "from pack._common import P\n")
    write(tmp_path, "d-b/pack/file.py", "from pack._common import P\nfrom pack import only_b\n")
    write(tmp_path, "d-b/pack/only_b.py", "B = 1\n")
    errs = commit_task.import_errors(["d-a/pack/file.py", "d-b/pack/file.py"], [], root=tmp_path)
    assert errs == []
    write(tmp_path, "d-b/pack/file.py", "from pack._common import Nope\n")
    errs = commit_task.import_errors(["d-a/pack/file.py", "d-b/pack/file.py"], [], root=tmp_path)
    assert [(e[0], e[1]) for e in errs] == [("d-b/pack/file.py", 1)]

def test_dashed_package_name_sees_base_siblings(tmp_path):
    write(tmp_path, "d-x/helper.py", "H = 1\n")
    write(tmp_path, "d-x/my-pkg/__init__.py", "")
    write(tmp_path, "d-x/my-pkg/m.py", "import helper\n")
    assert commit_task.import_errors(["d-x/my-pkg/m.py"], [], root=tmp_path) == []


# ---- test_commit_never_silent
# #179: a task that is not checkpointed always prints `Tn FAILED: <reason>` and exits non-zero; an unrelated dirty file
# outside every Owns no longer blocks another task's checkpoint (it is listed, never staged). #178: the log and ledger
# defaults follow `--plan`, not the session's binding.
SID = "never-silent-1"

def test_unowned_dirty_file_does_not_block(tmp_path):
    repo = setup_commit_never_silent(tmp_path, baseline=[])
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "notes/x.txt", "mine\n")
    r = commit_commit_never_silent(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    lines = r.stdout.strip().splitlines()
    assert "left uncommitted (outside every Owns): notes/x.txt" in r.stderr
    assert not any("out-of-scope" in ln or "FAILED" in ln for ln in lines)
    sha = lines[-1]  # one task: the SHA stays the last line
    assert sha == git(repo, "rev-parse", "HEAD")
    assert git(repo, "show", "--name-only", "--format=", sha).split() == ["src/a.py"]
    assert "notes/x.txt" in git(repo, "status", "--porcelain", "--untracked-files=all")  # still in the tree, never staged
    assert "notes/x.txt" in log_text(repo)  # one workaround incident for the dropped file

def test_unowned_dirty_file_listed_once_for_several_tasks(tmp_path):
    repo = setup_commit_never_silent(tmp_path, baseline=[])
    write(repo, "plan.md", PLAN_commit_never_silent + "\n### T6 lexer · Complexity 2 · Est. context 20k\n**Owns:** src/b.py\n")
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "src/b.py", "B = 1\n")
    write(repo, "notes/x.txt", "mine\n")
    r = run("commit_task", "T5", "T6", "--plan", "plan.md", cwd=repo, env=ENV)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stderr.splitlines().count("left uncommitted (outside every Owns): notes/x.txt") == 1
    assert sum(ln.startswith(("T5 ", "T6 ")) and "FAILED" not in ln for ln in r.stdout.splitlines()) == 2

def test_dirty_before_the_run_keeps_blocking(tmp_path):
    repo = setup_commit_never_silent(tmp_path, baseline=["notes/x.txt"])
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "notes/x.txt", "mine\n")
    r = commit_commit_never_silent(repo)
    assert r.returncode == 1
    assert "out-of-scope notes/x.txt (dirty before the run)" in r.stdout
    assert "T5 FAILED: out-of-scope notes/x.txt" in r.stdout
    assert "left uncommitted (outside every Owns)" not in r.stdout

def test_unknown_baseline_keeps_blocking(tmp_path):
    repo = setup_commit_never_silent(tmp_path, baseline=None)  # no stable.json: nobody knows the file is unrelated
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "notes/x.txt", "mine\n")
    r = commit_commit_never_silent(repo)
    assert r.returncode == 1
    assert "out-of-scope notes/x.txt" in r.stdout and "T5 FAILED: out-of-scope notes/x.txt" in r.stdout

def test_single_task_failure_prints_failed(tmp_path):
    repo = setup_commit_never_silent(tmp_path, baseline=[])
    write(repo, "src/a.py", "def broken(:\n")
    r = commit_commit_never_silent(repo)
    assert r.returncode == 1
    failed = [ln for ln in r.stdout.splitlines() if ln.startswith("T5 FAILED: ")]
    assert len(failed) == 1 and "src/a.py:1" in failed[0] and "SyntaxError" in failed[0], r.stdout
    assert git(repo, "rev-list", "--count", "HEAD") == "2"  # nothing committed

def test_nothing_to_commit_prints_failed(tmp_path):
    repo = setup_commit_never_silent(tmp_path, baseline=[])
    r = commit_commit_never_silent(repo)
    assert r.returncode == 1
    assert "T5 FAILED: nothing to commit" in r.stdout.splitlines()

def test_several_tasks_name_the_reason_per_task(tmp_path):
    repo = setup_commit_never_silent(tmp_path, baseline=[])
    write(repo, "src/a.py", "A = 1\n")
    r = run("commit_task", "T5", "T9", "--plan", "plan.md", cwd=repo, env=ENV)
    assert r.returncode != 0
    assert any(ln.startswith("T5 ") and "FAILED" not in ln for ln in r.stdout.splitlines()), r.stdout
    assert "T9 FAILED: unknown task" in r.stdout.splitlines()

def test_defaults_follow_plan(tmp_path, monkeypatch):
    """The session is bound to run A's folder; `commit_task T5 --plan B` writes B's ledger and log (#178)."""
    a = tmp_path / "runA" / ".superlite"
    a.mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    state.bind(a)
    env = {**ENV, "SUPERLITE_HOME": os.environ["SUPERLITE_HOME"], "CLAUDE_CODE_SESSION_ID": SID}
    repo = setup_commit_never_silent(tmp_path, baseline=[], name="runB")  # B holds a run marker (stable.json)
    write(repo, "src/a.py", "A = 1\n")
    r = commit_commit_never_silent(repo, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "- commit T5 " in (repo / ".superlite" / "progress.md").read_text(encoding="utf-8")
    write(repo, "src/a.py", "def broken(:\n")
    r = commit_commit_never_silent(repo, env=env)
    assert r.returncode == 1
    assert "SyntaxError" in log_text(repo)
    assert not (a / "progress.md").exists() and not (a / "incidents.jsonl").exists()  # the bound run A stays untouched


# ---- test_commit_notes_397_400
# #397 a file another committed task owns, changed after its checkpoint, is noted; #400 call-wide notes print once.
PLAN_commit_notes_397_400 = """# Plan
**Goal:** x.

```mermaid
%% taskgraph
flowchart LR
  T1
  T2
  T3
  T4
```

### T1 a · Complexity 2 · Est. context 20k
**Owns:** src/a.py

### T2 b · Complexity 2 · Est. context 20k
**Owns:** src/b.py, tests/test_b.py

### T3 c · Complexity 2 · Est. context 20k
**Owns:** src/c.py

### T4 d · Complexity 2 · Est. context 20k
**Owns:** src/d.py
"""

NOTE = "left uncommitted (owned by T2, changed after its checkpoint; run commit_task T2): "

def setup_commit_notes_397_400(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write_commit_claim_note_419(repo, "plan.md", PLAN_commit_notes_397_400)
    git_commit_claim_note_419(repo, "add", "-A")
    git_commit_claim_note_419(repo, "commit", "-q", "-m", "plan")
    return repo

def pool_commit_notes_397_400(repo, agents):
    p = repo / ".superlite" / "pool.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"agents": agents}), encoding="utf-8")

def test_reviewer_edit_to_committed_task_file_noted(tmp_path):
    repo = setup_commit_notes_397_400(tmp_path)
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    write_commit_claim_note_419(repo, "tests/test_b.py", "def test_b():\n    assert 1\n")
    assert ck(repo, "T2").returncode == 0
    write_commit_claim_note_419(repo, "tests/test_b.py", "def test_b():\n    assert 2\n")
    write_commit_claim_note_419(repo, "src/c.py", "C = 1\n")
    r = ck(repo, "T3")
    assert r.returncode == 0, r.stdout + r.stderr
    sha = r.stdout.strip()
    assert re.fullmatch(r"[0-9a-f]{40}", sha)
    assert NOTE + "tests/test_b.py" in r.stderr
    assert "assert 1" in git_commit_claim_note_419(repo, "show", f"{sha}:tests/test_b.py")
    r2 = ck(repo, "T2")
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert "assert 2" in git_commit_claim_note_419(repo, "show", f"{r2.stdout.strip()}:tests/test_b.py")

def test_running_owner_silent(tmp_path):
    repo = setup_commit_notes_397_400(tmp_path)
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    assert ck(repo, "T2").returncode == 0
    pool_commit_notes_397_400(repo, [{"busy": True, "current": "T2"}])
    write_commit_claim_note_419(repo, "src/b.py", "B = 2\n")
    write_commit_claim_note_419(repo, "src/c.py", "C = 1\n")
    r = ck(repo, "T3")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "owned by" not in r.stderr

def test_uncommitted_owner_silent(tmp_path):
    repo = setup_commit_notes_397_400(tmp_path)
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    write_commit_claim_note_419(repo, "src/c.py", "C = 1\n")
    r = ck(repo, "T3")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "owned by" not in r.stderr

def test_unchanged_since_checkpoint_silent(tmp_path):
    repo = setup_commit_notes_397_400(tmp_path)
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    assert ck(repo, "T2").returncode == 0
    write_commit_claim_note_419(repo, "src/c.py", "C = 1\n")
    r = ck(repo, "T3")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "owned by" not in r.stderr

def test_owner_in_same_call_silent(tmp_path):
    repo = setup_commit_notes_397_400(tmp_path)
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    assert ck(repo, "T2").returncode == 0
    write_commit_claim_note_419(repo, "src/b.py", "B = 2\n")
    write_commit_claim_note_419(repo, "src/c.py", "C = 1\n")
    r = ck(repo, "T3", "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "owned by" not in r.stderr
    lines = r.stdout.strip().splitlines()
    assert lines[0].startswith("T3 ") and lines[1].startswith("T2 ")
    assert git_commit_claim_note_419(repo, "show", f"{lines[1].split()[1]}:src/b.py") == "B = 2"

def test_owned_note_once_per_call(tmp_path):
    repo = setup_commit_notes_397_400(tmp_path)
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    assert ck(repo, "T2").returncode == 0
    write_commit_claim_note_419(repo, "src/b.py", "B = 2\n")
    write_commit_claim_note_419(repo, "src/c.py", "C = 1\n")
    write_commit_claim_note_419(repo, "src/d.py", "D = 1\n")
    r = ck(repo, "T3", "T4")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stderr.count(NOTE + "src/b.py") == 1

def test_claimed_line_once_per_call(tmp_path):
    repo = setup_commit_notes_397_400(tmp_path)
    assert ck(repo, "T4", "--claim", "notes/x.md", "--ruling", "needed").returncode == 0
    write_commit_claim_note_419(repo, "notes/x.md", "x\n")
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    write_commit_claim_note_419(repo, "src/c.py", "C = 1\n")
    r = ck(repo, "T1", "T2", "T3")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stderr.count("left uncommitted (claimed by T4; commit_task T4 commits it once T4 is done): notes/x.md") == 1

def test_note_once_in_process(capsys):
    ns = types.SimpleNamespace()
    assert commit_task.note_once(ns, "x") is True
    assert capsys.readouterr().err == "x\n"
    assert commit_task.note_once(ns, "x") is False
    assert capsys.readouterr().err == ""

def test_committed_owners_examples():
    info = {
        "T1": {"owns": ["src/shared.py"]},
        "T2": {"owns": ["src/b.py", "src/shared.py"]},
        "T3": {"owns": ["src/c.py"]},
    }
    assert commit_task.committed_owners("src/b.py", info, ["T3"], {"T2"}, []) == ["T2"]
    assert commit_task.committed_owners("src/shared.py", info, ["T3"], {"T1", "T2"}, ["T2"]) == []
    assert commit_task.committed_owners("src/shared.py", info, ["T3"], {"T1", "T2"}, []) == ["T1", "T2"]
    assert commit_task.committed_owners("src/b.py", info, ["T3", "T2"], {"T2"}, []) == []
    assert commit_task.committed_owners("src/b.py", info, ["T3"], set(), []) == []


# ---- test_commit_owns_1505
# commit_task keeps to Owns (#1505): a tracked, modified test no task owns stays out of the checkpoint, with a note.
SHARED = "tests/test_shared.py"

OLD = "def test_s():\n    assert True\n"

NEW = "def test_s():\n    assert 1 == 1\n"

ENV_OFF = {**ENV, "SUPERLITE_AUTOCOMMIT": "0"}

def note(tid, f):
    return f"left uncommitted (a test outside {tid}'s Owns; if {tid} changed it: commit_task {tid} --also {shlex.quote(f)} --ruling TEXT): {f}"

def repo_with_shared(tmp_path, extra_plan=""):
    repo = make_repo(tmp_path)
    if extra_plan:
        plan = (repo / "plan.md").read_text(encoding="utf-8") + extra_plan
        (repo / "plan.md").write_text(plan, encoding="utf-8")
    write(repo, SHARED, OLD)
    write(repo, "tests/test_second.py", OLD)
    write(repo, "docs/page.md", "old\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "shared")
    return repo

def commit_commit_owns_1505(repo, *args, tid="T1"):
    return run("commit_task", tid, "--plan", "plan.md", *args, cwd=repo, env=ENV_OFF)

def incidents(repo):
    p = repo / ".superlite" / "incidents.jsonl"
    return p.read_text(encoding="utf-8") if p.exists() else ""

def test_unowned_test_left_uncommitted(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, SHARED, NEW)
    r = commit_commit_owns_1505(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    sha = r.stdout.strip()
    assert git(repo, "show", f"{sha}:src/a.py") == "X = 1"
    assert git(repo, "show", f"{sha}:{SHARED}") == OLD.strip()
    assert note("T1", SHARED) in r.stderr
    assert "shared-test" not in r.stdout + r.stderr
    assert "shared test adjusted" not in incidents(repo)
    assert SHARED in git(repo, "status", "--porcelain")

def test_docs_task_leaves_fixer_tests(tmp_path):
    plan = "\n### I4 · docs · Complexity 1 · Est. context 5k · Est. time 1 min\n\n**Owns:** `docs/page.md`\n"
    repo = repo_with_shared(tmp_path, plan)
    sd = repo / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {
        "W1": {"state": "busy", "role": "implementer", "task": "I4", "sent": 1},
        "W2": {"state": "busy", "role": "fixer", "task": "fix-F-1"}}}), encoding="utf-8")
    write(repo, ".superlite/briefs/fix-F-1.md", f"- F-1 {SHARED}:1 - x\n- F-2 tests/test_second.py:1 - y\n")
    write(repo, "docs/page.md", "new\n")
    write(repo, SHARED, NEW)
    write(repo, "tests/test_second.py", NEW)
    r = run("commit_task", "I4", "--plan", "plan.md", cwd=repo, env={**ENV_OFF, "SUPERLITE_FLEET_WORKER": "W1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", "--name-only", "--format=", "HEAD").splitlines() == ["docs/page.md"] or \
        git(repo, "show", "--name-only", "--format=", r.stdout.strip()).splitlines() == ["docs/page.md"]
    assert r.stderr.count(note("I4", SHARED)) == 1
    assert r.stderr.count(note("I4", "tests/test_second.py")) == 1

def test_docs_md_under_tests_joins_owner(tmp_path):
    plan = "\n### I4 · x · Complexity 1 · Est. context 5k · Est. time 1 min\n\n**Owns:** `tests/test_x.py`\n"
    repo = repo_with_shared(tmp_path, plan)
    write(repo, "tests/docs.md", "old\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "docs")
    write(repo, "tests/test_x.py", OLD)
    write(repo, "tests/docs.md", "new\n")
    r = commit_commit_owns_1505(repo, tid="I4")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", f"{r.stdout.strip()}:tests/docs.md") == "new"
    assert "tests/docs.md" not in r.stderr

def test_also_commits_unowned_test(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, SHARED, NEW)
    r = commit_commit_owns_1505(repo, "--also", SHARED, "--ruling", "T1 updates the pin")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", f"{r.stdout.strip()}:{SHARED}") == NEW.strip()
    assert "left uncommitted (a test outside" not in r.stderr

def test_claim_commits_unowned_test(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, SHARED, NEW)
    r = commit_commit_owns_1505(repo, "--claim", SHARED, "--ruling", "R")
    assert r.returncode == 0, r.stdout + r.stderr
    r = commit_commit_owns_1505(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", f"{r.stdout.strip()}:{SHARED}") == NEW.strip()

def test_only_unowned_test_changed_fails_nothing_to_commit(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, SHARED, NEW)
    r = commit_commit_owns_1505(repo)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "T1 FAILED: nothing to commit" in r.stdout
    assert note("T1", SHARED) in r.stderr

def test_note_once_per_call(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, "src/b.py", "B = 1\n")
    write(repo, SHARED, NEW)
    r = run("commit_task", "T1", "T2", "--plan", "plan.md", cwd=repo, env=ENV_OFF)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stderr.count(f": {SHARED}") == 1
    assert "left uncommitted (a test outside" in r.stderr

ENV_ON = {**ENV, "SUPERLITE_AUTOCOMMIT": "1"}

def real_commit(repo, *args):
    return run("commit_task", "T1", "--plan", "plan.md", *args, cwd=repo, env=ENV_ON)

def head_files(repo):
    return git(repo, "show", "--name-status", "--no-renames", "--format=", "HEAD").splitlines()

def staged(repo):
    return git(repo, "diff", "--cached", "--name-only").splitlines()

def test_autocommit_keeps_staged_unowned_test_out(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, SHARED, NEW)
    git(repo, "add", SHARED)
    r = real_commit(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert head_files(repo) == ["A\tsrc/a.py"]
    assert staged(repo) == [SHARED]

def test_autocommit_commits_git_rm_deletion_beside_staged_file(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    git(repo, "add", "src/a.py")
    git(repo, "commit", "-q", "-m", "a")
    git(repo, "rm", "-q", "src/a.py")
    write(repo, SHARED, NEW)
    git(repo, "add", SHARED)
    r = real_commit(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert head_files(repo) == ["D\tsrc/a.py"]
    assert staged(repo) == [SHARED]

def test_autocommit_nothing_of_its_own_commits_no_staged_file(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    git(repo, "add", "src/a.py")
    git(repo, "commit", "-q", "-m", "a")
    write(repo, "src/a.py", "X = 2\n")
    git(repo, "add", "src/a.py")
    write(repo, "src/a.py", "X = 1\n")  # back to HEAD: T1 has nothing left to commit
    write(repo, SHARED, NEW)
    git(repo, "add", SHARED)
    head = git(repo, "rev-parse", "HEAD")
    entry = git(repo, "ls-files", "-s", "src/a.py")
    r = real_commit(repo)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "T1 FAILED: nothing to commit" in r.stdout
    assert git(repo, "rev-parse", "HEAD") == head
    assert staged(repo) == ["src/a.py", SHARED]
    assert git(repo, "ls-files", "-s", "src/a.py") == entry

def test_autocommit_reads_paths_literally(tmp_path):
    repo = repo_with_shared(tmp_path)
    glob_name, twin = "tests/test_[s].py", "tests/test_s.py"  # as a glob the first matches the second
    write(repo, glob_name, OLD)
    write(repo, twin, OLD)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "twins")
    write(repo, glob_name, NEW)
    write(repo, twin, NEW)
    write(repo, SHARED, NEW)
    git(repo, "add", SHARED)
    r = real_commit(repo, "--also", glob_name, "--ruling", "R")
    assert r.returncode == 0, r.stdout + r.stderr
    assert head_files(repo) == [f"M\t{glob_name}"]
    assert staged(repo) == [SHARED]

# commit_task in a child process that stages SHARED, as another worker would, right after the staged-path scan
RACE = """
import subprocess, sys
sys.path.insert(0, sys.argv[1])
from superlite.cli import wire_hooks
wire_hooks()
from superlite.workflow import commit_task
real = commit_task.git
def git(*args, **kw):
    r = real(*args, **kw)
    if "--cached" in args:
        subprocess.run(["git", "add", sys.argv[2]], check=True)
    return r
commit_task.git = git
sys.exit(commit_task.main(["T1", "--plan", "plan.md"]))
"""

@pytest.mark.parametrize("state", ["ordinary", "merge", "cherry-pick"])
def test_autocommit_keeps_test_staged_after_the_scan_out(tmp_path, state):
    repo = repo_with_shared(tmp_path)
    if state != "ordinary":
        main = git(repo, "branch", "--show-current")
        git(repo, "checkout", "-q", "-b", "side")
        write(repo, "src/a.py", "X = 1\n")
        git(repo, "add", "src/a.py")
        git(repo, "commit", "-q", "-m", "side")
        git(repo, "checkout", "-q", main)
        if state == "merge":
            git(repo, "merge", "-q", "--no-ff", "--no-commit", "side")
        else:  # only a stopped (conflicted) cherry-pick leaves CHERRY_PICK_HEAD
            write(repo, "src/a.py", "X = 2\n")
            git(repo, "add", "src/a.py")
            git(repo, "commit", "-q", "-m", "ours")
            subprocess.run(["git", "cherry-pick", "side"], cwd=repo, capture_output=True)
            git(repo, "rev-parse", "--verify", "CHERRY_PICK_HEAD")
            write(repo, "src/a.py", "X = 1\n")
            git(repo, "add", "src/a.py")
    else:
        write(repo, "src/a.py", "X = 1\n")
    write(repo, SHARED, NEW)
    r = subprocess.run([sys.executable, "-c", RACE, str(ROOT / "src"), SHARED], cwd=repo, env=_env(ENV_ON),
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", f"HEAD:{SHARED}") == OLD.strip()
    assert git(repo, "show", "HEAD:src/a.py") == "X = 1"
    assert len(git(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()) == (3 if state == "merge" else 2)
    assert staged(repo) == [SHARED]

def test_autocommit_refuses_a_merge_with_a_staged_unowned_test(tmp_path):
    repo = repo_with_shared(tmp_path)
    main = git(repo, "branch", "--show-current")
    git(repo, "checkout", "-q", "-b", "side")
    write(repo, "src/a.py", "X = 1\n")
    git(repo, "add", "src/a.py")
    git(repo, "commit", "-q", "-m", "side")
    git(repo, "checkout", "-q", main)
    git(repo, "merge", "-q", "--no-ff", "--no-commit", "side")
    write(repo, SHARED, NEW)
    git(repo, "add", SHARED)
    head = git(repo, "rev-parse", "HEAD")
    r = real_commit(repo)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"index holds files outside this commit: {SHARED}" in r.stdout
    assert git(repo, "rev-parse", "HEAD") == head
    assert staged(repo) == ["src/a.py", SHARED]


# ---- test_commit_plan_folder
# commit_task ignores the plan's own folder (sibling spec, review) but still commits owned paths there.
PLAN_commit_plan_folder = "docs/plans/p.md"

def repo_with_plan(tmp_path, extra=""):
    repo = make_repo(tmp_path)
    (repo / "docs" / "plans").mkdir(parents=True)
    text = (PLAN_FIX / "plan.md").read_text(encoding="utf-8").replace("`docs/`", "`doc/`") + extra  # T4 must not own docs/
    (repo / PLAN_commit_plan_folder).write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "plan")
    return repo

def commit_commit_plan_folder(repo, task="T1", plan=PLAN_commit_plan_folder):
    return run("commit_task", task, "--plan", plan, cwd=repo, env=ENV)

def test_untracked_sibling_spec_does_not_block(tmp_path):
    repo = repo_with_plan(tmp_path)
    write(repo, "docs/plans/p.spec.md", "spec\n")
    write(repo, "src/a.py", "X = 1\n")
    r = commit_commit_plan_folder(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "out-of-scope" not in r.stdout
    assert r.stdout.strip() == git(repo, "rev-parse", "HEAD")
    assert git(repo, "show", "--name-only", "--format=", "HEAD") == "src/a.py"
    assert "docs/plans/p.spec.md" in git(repo, "status", "--porcelain")

def test_modified_plan_itself_does_not_block(tmp_path):
    repo = repo_with_plan(tmp_path)
    (repo / PLAN_commit_plan_folder).write_text((repo / PLAN_commit_plan_folder).read_text(encoding="utf-8") + "\nedit\n")
    write(repo, "src/a.py", "X = 1\n")
    r = commit_commit_plan_folder(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "out-of-scope" not in r.stdout
    assert git(repo, "show", "--name-only", "--format=", "HEAD") == "src/a.py"

def test_owned_path_in_plan_folder_is_committed(tmp_path):
    extra = ("\n### T7 · notes · Complexity 1 · Est. context 5k · Est. time 1 min\n\n"
             "**Owns:** `docs/plans/notes.md`\n")
    repo = repo_with_plan(tmp_path, extra)
    write(repo, "docs/plans/notes.md", "notes\n")
    write(repo, "docs/plans/p.spec.md", "spec\n")
    r = commit_commit_plan_folder(repo, "T7")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", "--name-only", "--format=", "HEAD") == "docs/plans/notes.md"

def test_root_plan_keeps_blocking_unowned_files(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, "other.txt", "oops\n")
    r = commit_commit_plan_folder(repo, plan="plan.md")
    assert r.returncode == 1
    assert "out-of-scope other.txt" in r.stdout

def test_plan_folder_values(tmp_path, monkeypatch):
    repo = repo_with_plan(tmp_path)
    monkeypatch.chdir(repo)
    assert commit_task.plan_folder("docs/plans/2026-10-26-x.md") == "docs/plans/"
    assert commit_task.plan_folder("plan.md") == ""
    assert commit_task.plan_folder("/tmp/elsewhere/plan.md") == ""

def test_changed_files_skip_prefix(tmp_path, monkeypatch):
    repo = repo_with_plan(tmp_path)
    write(repo, "docs/plans/x.spec.md", "s\n")
    write(repo, "src/a.py", "X\n")
    monkeypatch.chdir(repo)
    assert commit_task.changed_files("docs/plans/") == ["src/a.py"]
    assert commit_task.changed_files("") == ["docs/plans/x.spec.md", "src/a.py"]

def test_plan_folder_abs_subdir_backslash_root(tmp_path, monkeypatch):
    repo = repo_with_plan(tmp_path)
    (repo / "sub").mkdir()
    monkeypatch.chdir(repo)
    assert commit_task.plan_folder(str(repo / PLAN_commit_plan_folder)) == "docs/plans/"
    assert commit_task.plan_folder("docs\\plans\\p.md") == "docs/plans/"
    monkeypatch.chdir(repo / "sub")
    assert commit_task.plan_folder("../docs/plans/p.md") == "docs/plans/"
    assert commit_task.plan_folder(str(repo / "plan.md")) == ""


# ---- test_commit_plan_root_365
# commit_task --plan P works in the checkout holding P (#365).
def pair(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    wt = tmp_path / "wt"
    git_commit_claim_note_419(repo, "worktree", "add", "-q", str(wt), "-b", "feat")
    (wt / ".superlite").mkdir()
    write_commit_claim_note_419(wt, ".superlite/stable.json", "{}")
    write_commit_claim_note_419(wt, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(wt, "tests/test_a.py", "def test_a():\n    assert 1\n")
    return repo, wt, str(wt / "plan.md")

def first(tmp_path):
    repo, wt, plan = pair(tmp_path)
    r = run_commit_claim_note_419("commit_task", "T1", "--plan", plan, cwd=repo)
    return repo, wt, plan, r

def test_absolute_plan_from_main_checkout(tmp_path):
    repo, wt, plan, r = first(tmp_path)
    assert r.returncode == 0, r.stderr
    sha = r.stdout.strip()
    assert re.fullmatch(r"[0-9a-f]{40}", sha)
    assert git_commit_claim_note_419(wt, "show", sha + ":src/a.py") == "A = 1"
    cps = json.loads((wt / ".superlite/checkpoints.json").read_text())
    assert "T1" in json.dumps(cps)
    assert not (repo / ".superlite/checkpoints.json").exists()
    assert any(ln.startswith("- commit T1 ") for ln in (wt / ".superlite/progress.md").read_text().splitlines())
    assert git_commit_claim_note_419(repo, "status", "--porcelain") == ""

def test_apply_from_main_checkout(tmp_path):
    repo, wt, plan, r = first(tmp_path)
    assert r.returncode == 0, r.stderr
    head = git_commit_claim_note_419(repo, "rev-parse", "HEAD")
    r = run_commit_claim_note_419("autocommit", "apply", "--plan", plan, cwd=repo)
    assert r.returncode == 0, r.stderr
    assert git_commit_claim_note_419(wt, "show", "feat:src/a.py") == "A = 1"
    assert git_commit_claim_note_419(repo, "rev-parse", "HEAD") == head

def test_plan_from_a_subdirectory(tmp_path):
    repo, wt, plan = pair(tmp_path)
    r = run_commit_claim_note_419("commit_task", "T1", "--plan", "../plan.md", cwd=wt / "src")
    assert r.returncode == 0, r.stderr
    sha = r.stdout.strip()
    assert re.fullmatch(r"[0-9a-f]{40}", sha)
    assert git_commit_claim_note_419(wt, "show", sha + ":src/a.py") == "A = 1"
    assert not (wt / "src/.superlite").exists()

def test_relative_ledger_keeps_callers_cwd(tmp_path):
    repo, wt, plan = pair(tmp_path)
    r = run_commit_claim_note_419("commit_task", "T1", "--plan", plan, "--ledger", "notes/ledger.md", cwd=repo)
    assert r.returncode == 0, r.stderr
    assert "- commit T1 " in (repo / "notes/ledger.md").read_text()
    assert not (wt / "notes").exists()

def test_absolute_also_into_plan_checkout(tmp_path):
    repo, wt, plan = pair(tmp_path)
    write_commit_claim_note_419(wt, "src/c.py", "C = 1\n")
    r = run_commit_claim_note_419("commit_task", "T1", "--plan", plan, "--also", str(wt / "src/c.py"), "--ruling", "test", cwd=repo)
    assert r.returncode == 0, r.stderr
    sha = r.stdout.strip().split()[-1]
    assert "src/c.py" in git_commit_claim_note_419(wt, "ls-tree", "-r", "--name-only", sha)

def test_plan_outside_any_checkout_keeps_cwd(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    (tmp_path / "outside").mkdir()
    shutil.copy(repo / "plan.md", tmp_path / "outside" / "plan.md")
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(repo, "tests/test_a.py", "def test_a():\n    assert 1\n")
    r = run_commit_claim_note_419("commit_task", "T1", "--plan", str(tmp_path / "outside" / "plan.md"), cwd=repo)
    assert r.returncode == 0, r.stderr
    sha = r.stdout.strip()
    assert git_commit_claim_note_419(repo, "show", sha + ":src/a.py") == "A = 1"


# ---- test_autocommit (helpers only)
def checkpoint(repo, *tasks):
    return run_commit_claim_note_419("commit_task", *tasks, "--plan", "plan.md", cwd=repo)

def two_tasks(repo):
    write_commit_claim_note_419(repo, "src/a.py", "def parse(t):\n    return t.split()\n")
    write_commit_claim_note_419(repo, "tests/test_a.py", "def test_p():\n    assert 1\n")
    r = checkpoint(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    write_commit_claim_note_419(repo, "src/b.py", "def lex(t):\n    return list(t)\n")
    r2 = checkpoint(repo, "T2")
    assert r2.returncode == 0, r2.stdout + r2.stderr
    return r.stdout.strip(), r2.stdout.strip()


# ---- test_commit_probe_files_417
# commit_task passes --plan to the background probe_run and names the generated probe files (#417).
SRC = "def parse(t):\n    return t.split()\n"

TEST = "def test_p():\n    assert 1\n"

DEEP = "tests/regression/test_probe_deep_1.py"

ADAPTER = "tests/regression/_probe_adapter.py"

def test_launch_passes_plan(tmp_path, monkeypatch):
    from superlite.workflow import commit_task
    seen = []
    probe = tmp_path / "probe_run.py"
    probe.write_text("")
    plan = tmp_path / "plan.md"
    plan.write_text("## Review Focus\n\n- pkg: deep\n", encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_PROBE_RUN", str(probe))
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: seen.append(cmd))
    assert commit_task.launch_probes("abc1234", str(plan))
    assert seen[-1][-6:] == ["--commit", "abc1234", "--categories", "deep", "--plan", str(plan)]
    commit_task.launch_probes("abc1234", str(tmp_path / "missing.md"))
    assert "--plan" not in seen[-1]
    commit_task.launch_probes("abc1234")
    assert "--plan" not in seen[-1]

def test_probe_files_line(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write_commit_claim_note_419(repo, "src/a.py", SRC)
    write_commit_claim_note_419(repo, "tests/test_a.py", TEST)
    write_commit_claim_note_419(repo, DEEP, TEST)
    write_commit_claim_note_419(repo, ADAPTER, "X = 1\n")
    r = checkpoint(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    sha, line = r.stdout.splitlines()
    assert len(sha) == 40
    assert line == (f"T1: probe files committed: {ADAPTER} {DEEP} (a background probe_run wrote them; "
                    "only if ruled no defect: sl probe_run --dismiss test_probe_deep_1 --plan plan.md; "
                    "a test for a fixed defect stays)")
    assert "false positive" not in r.stdout

def test_no_line_without_probe_files(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write_commit_claim_note_419(repo, "src/a.py", SRC)
    write_commit_claim_note_419(repo, "tests/test_a.py", TEST)
    r = checkpoint(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout == r.stdout.strip().splitlines()[0] + "\n" and len(r.stdout.strip()) == 40

def test_adapter_only_line(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write_commit_claim_note_419(repo, "src/a.py", SRC)
    write_commit_claim_note_419(repo, "tests/test_a.py", TEST)
    write_commit_claim_note_419(repo, ADAPTER, "X = 1\n")
    r = checkpoint(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines()[1] == f"T1: probe files committed: {ADAPTER} (a background probe_run wrote them)"

def test_unchanged_recheckpoint_no_line(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write_commit_claim_note_419(repo, "src/a.py", SRC)
    write_commit_claim_note_419(repo, "tests/test_a.py", TEST)
    write_commit_claim_note_419(repo, DEEP, TEST)
    assert checkpoint(repo, "T1").returncode == 0
    r = checkpoint(repo, "T1")
    assert r.returncode == 0
    assert "no change since" in r.stdout and "probe files" not in r.stdout

def test_no_false_positive_wording_left():
    src = (SCRIPTS / "../../../src/superlite/workflow/commit_task.py").read_text(encoding="utf-8")
    assert "a false positive: sl probe_run" not in src
    assert "only if ruled no defect: sl probe_run --dismiss ID --plan P; a test for a fixed defect stays" in src


# ---- test_commit_recheckpoint
# commit_task: a re-run with no change since the task's checkpoint says so (#294).
def setup_commit_recheckpoint(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write_commit_claim_note_419(repo, "src/a.py", "def parse(t):\n    return t.split()\n")
    write_commit_claim_note_419(repo, "tests/test_a.py", "def test_p():\n    assert 1\n")
    return repo

def msg(tid, sha):
    return f"{tid}: no change since its last checkpoint {sha}"

def test_recheckpoint_without_change_prints_message(tmp_path):
    repo = setup_commit_recheckpoint(tmp_path)
    s1 = checkpoint(repo, "T1").stdout.strip()
    r = checkpoint(repo, "T1")
    assert r.returncode == 0, r.stderr
    assert r.stdout == msg("T1", s1) + "\n"
    st = json.loads((repo / ".superlite/checkpoints.json").read_text())
    assert [e["task"] for e in st["entries"]] == ["T1"]
    lines = [ln for ln in (repo / ".superlite/progress.md").read_text().splitlines() if ln.startswith("- commit T1 ")]
    assert len(lines) == 1

def test_recheckpoint_after_another_task_names_its_own_sha(tmp_path):
    repo = setup_commit_recheckpoint(tmp_path)
    s1 = checkpoint(repo, "T1").stdout.strip()
    write_commit_claim_note_419(repo, "src/b.py", "def lex(t):\n    return list(t)\n")
    assert checkpoint(repo, "T2").returncode == 0
    r = checkpoint(repo, "T1")
    assert r.stdout == msg("T1", s1) + "\n"

def test_several_tasks_mix_lines(tmp_path):
    repo = setup_commit_recheckpoint(tmp_path)
    s1 = checkpoint(repo, "T1").stdout.strip()
    write_commit_claim_note_419(repo, "src/b.py", "def lex(t):\n    return list(t)\n")
    r = checkpoint(repo, "T1", "T2")
    assert r.returncode == 0, r.stderr
    l1, l2 = r.stdout.splitlines()
    assert l1 == msg("T1", s1)
    m = re.fullmatch(r"T2 ([0-9a-f]{40})", l2)
    assert m
    assert git_commit_claim_note_419(repo, "rev-parse", m.group(1) + "^") == s1

def test_recheckpoint_with_change_prints_bare_sha(tmp_path):
    repo = setup_commit_recheckpoint(tmp_path)
    s1 = checkpoint(repo, "T1").stdout.strip()
    write_commit_claim_note_419(repo, "src/a.py", "def parse(t):\n    return t\n")
    out = checkpoint(repo, "T1").stdout.strip()
    assert re.fullmatch(r"[0-9a-f]{40}", out) and out != s1

def test_reuse_writes_ledger_line_when_missing(tmp_path):
    repo = setup_commit_recheckpoint(tmp_path)
    s1 = checkpoint(repo, "T1").stdout.strip()
    led = repo / ".superlite/progress.md"
    led.write_text("".join(ln + "\n" for ln in led.read_text().splitlines() if not ln.startswith("- commit T1")))
    r = checkpoint(repo, "T1")
    assert r.stdout == msg("T1", s1) + "\n"
    lines = [ln for ln in led.read_text().splitlines() if ln.startswith(f"- commit T1 {s1[:10]}")]
    assert len(lines) == 1

def inproc(repo, monkeypatch):
    from superlite.workflow import commit_task
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    for k in ("SUPERLITE_SL", "SL_TEST_PYTHON", "SUPERLITE_PROBE_RUN"):
        monkeypatch.setenv(k, ENV_commit_claim_note_419[k])
    return commit_task

def test_reuse_launches_no_probe_or_seam_check(tmp_path, monkeypatch, capsys):
    repo = setup_commit_recheckpoint(tmp_path)
    ct = inproc(repo, monkeypatch)
    probes, seams = [], []
    monkeypatch.setattr(ct, "launch_probes", lambda *a, **k: probes.append(a))
    monkeypatch.setattr(ct, "launch_seam_checks", lambda *a, **k: seams.append(a))
    assert ct.main(["T1", "--plan", "plan.md"]) == 0
    s1 = capsys.readouterr().out.strip()
    assert len(probes) == 1
    n_seams = len(seams)
    assert ct.main(["T1", "--plan", "plan.md"]) == 0
    assert len(probes) == 1 and len(seams) == n_seams
    assert capsys.readouterr().out == msg("T1", s1) + "\n"

def test_reuse_releases_the_agent(tmp_path):
    repo = setup_commit_recheckpoint(tmp_path)
    checkpoint(repo, "T1")
    pool = repo / ".superlite/pool.json"
    pool.write_text(json.dumps({"agents": [{"id": "a1", "tasks": [], "busy": True, "current": "T1"}]}))
    assert checkpoint(repo, "T1").returncode == 0
    a1 = json.loads(pool.read_text())["agents"][0]
    assert a1["busy"] is False and not a1.get("current") and "T1" in a1["tasks"]

def test_dispatch_after_reuse_still_prints_next(tmp_path):
    repo = setup_commit_recheckpoint(tmp_path)
    checkpoint(repo, "T1")
    r = run_commit_claim_note_419("commit_task", "T1", "--plan", "plan.md", "--dispatch", cwd=repo)
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert lines[0].startswith("T1: no change since its last checkpoint ")
    assert "next:" in lines

def test_commit_one_without_unchanged_attribute(tmp_path, monkeypatch, capsys):
    repo = setup_commit_recheckpoint(tmp_path)
    ct = inproc(repo, monkeypatch)
    monkeypatch.setattr(ct, "launch_probes", lambda *a, **k: None)
    monkeypatch.setattr(ct, "launch_seam_checks", lambda *a, **k: None)
    assert ct.main(["T1", "--plan", "plan.md"]) == 0
    s1 = capsys.readouterr().out.strip()
    assert re.fullmatch(r"[0-9a-f]{40}", s1)
    assert ct.main(["T1", "--plan", "plan.md"]) == 0
    assert capsys.readouterr().out == msg("T1", s1) + "\n"


# ---- test_run_scripts (helpers only)
# ---------------------------------------------------------------- commit_task
def commit_run_scripts(repo, task="T1", *extra, env=None):
    return run("commit_task", task, "--plan", "plan.md", *extra, cwd=repo, env=env)


# ---- test_commit_red_run_606
# #606: commit_task names a task whose report shows no red run.
PLAN_commit_red_run_606 = """# Plan

### T1 · config · Complexity 2 · Est. context 20k

**Owns:** `src/a.py`, `tests/test_a.py`
"""

NOTE_commit_red_run_606 = "T1: no red run (its report names no red run); its review must prove each new test can fail"

def repo_with_commit_red_run_606(base, red=None):
    base.mkdir()
    repo = make_repo(base)
    write(repo, "plan.md", PLAN_commit_red_run_606)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "plan")
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "tests/test_a.py", "def test_a():\n    assert True\n")
    if red is not None:
        write(repo, ".superlite/fleet/reports/T1.json",
              json.dumps({"status": "DONE", "label": "T1", "role": "implementer", "red": red}))
    return repo

def test_commit_names_a_missing_red_run(tmp_path):
    r = commit_run_scripts(repo_with_commit_red_run_606(tmp_path / "gap", red=""), "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert NOTE_commit_red_run_606 in r.stderr.splitlines()

def test_commit_with_a_red_run_or_no_report_is_quiet(tmp_path):
    for name, red in (("red", "tests (fast): 0 passed, 1 failed"), ("none", None)):
        r = commit_run_scripts(repo_with_commit_red_run_606(tmp_path / name, red=red), "T1")
        assert r.returncode == 0, r.stdout + r.stderr
        assert "no red run" not in r.stderr

def test_red_note_values(tmp_path):
    sd = tmp_path / ".superlite"
    assert commit_task.red_note(str(sd), "T1", ["src/a.py"]) is None
    d = sd / "fleet" / "reports"
    d.mkdir(parents=True)
    (d / "T1.json").write_text(json.dumps({"label": "T1", "role": "implementer", "red": "none - no test"}), encoding="utf-8")
    assert commit_task.red_note(str(sd), "T1", ["src/a.py"]) is None
    assert commit_task.red_note(str(sd), "T1", ["tests/test_a.py"]) == (
        "T1: no red run (its report says `none - no test`, but it owns test files (tests/test_a.py)); "
        "its review must prove each new test can fail")

def test_red_note_survives_a_failing_lookup(tmp_path, monkeypatch):
    from superlite.workflow import hints as fleet_io
    sd = tmp_path / ".superlite"
    (sd / "fleet" / "reports").mkdir(parents=True)

    def boom(*a):
        raise RuntimeError("boom")

    monkeypatch.setattr(fleet_io, "red_gap", boom)
    assert commit_task.red_note(str(sd), "T1", ["tests/test_a.py"]) is None


# ---- test_commit_restored_363
# commit_task: a file restored to its HEAD content is checkpointed again (#363).
def base(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write_commit_claim_note_419(repo, "src/a.py", "A = 0\n")
    write_commit_claim_note_419(repo, "src/b.py", "B = 0\n")
    write_commit_claim_note_419(repo, "tests/test_a.py", "def test_a():\n    assert 1\n")
    git_commit_claim_note_419(repo, "add", "-A")
    git_commit_claim_note_419(repo, "commit", "-q", "-m", "base2")
    return repo

def ck_commit_restored_363(repo, *tids):
    return run_commit_claim_note_419("commit_task", *tids, "--plan", "plan.md", cwd=repo)

def restored_case(tmp_path):
    repo = base(tmp_path)
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(repo, "tests/test_a.py", "def test_a():\n    assert 2\n")
    s1 = ck_commit_restored_363(repo, "T1").stdout.strip()
    git_commit_claim_note_419(repo, "checkout", "HEAD", "--", "src/a.py")
    return repo, s1

def test_restored_file_is_checkpointed(tmp_path):
    repo, s1 = restored_case(tmp_path)
    r = ck_commit_restored_363(repo, "T1")
    assert r.returncode == 0, r.stderr
    s2 = r.stdout.strip()
    assert re.fullmatch(r"[0-9a-f]{40}", s2) and s2 != s1
    assert "restored src/a.py (back to its HEAD content)" in r.stderr
    assert git_commit_claim_note_419(repo, "show", f"{s2}:src/a.py") == "A = 0"
    assert "assert 2" in git_commit_claim_note_419(repo, "show", f"{s2}:tests/test_a.py")
    assert git_commit_claim_note_419(repo, "rev-parse", f"{s2}^") == s1

def test_only_restored_file(tmp_path):
    repo = base(tmp_path)
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    assert ck_commit_restored_363(repo, "T1").returncode == 0
    git_commit_claim_note_419(repo, "checkout", "HEAD", "--", "src/a.py")
    r = ck_commit_restored_363(repo, "T1")
    assert r.returncode == 0, r.stderr
    assert "nothing to commit" not in r.stdout + r.stderr
    assert git_commit_claim_note_419(repo, "show", f"{r.stdout.strip()}:src/a.py") == "A = 0"

def test_apply_after_restore(tmp_path):
    repo, _ = restored_case(tmp_path)
    assert ck_commit_restored_363(repo, "T1").returncode == 0
    r = run_commit_claim_note_419("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stderr + r.stdout
    assert git_commit_claim_note_419(repo, "show", "HEAD:src/a.py") == "A = 0"
    assert "assert 2" in git_commit_claim_note_419(repo, "show", "HEAD:tests/test_a.py")
    assert git_commit_claim_note_419(repo, "status", "--porcelain") == ""

def test_rerun_after_restore_says_no_change(tmp_path):
    repo, _ = restored_case(tmp_path)
    s2 = ck_commit_restored_363(repo, "T1").stdout.strip()
    r = ck_commit_restored_363(repo, "T1")
    assert r.stdout == f"T1: no change since its last checkpoint {s2}\n"
    assert "restored" not in r.stderr

def test_other_tasks_restored_file_untouched(tmp_path):
    repo = base(tmp_path)
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    ck_commit_restored_363(repo, "T1")
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    ck_commit_restored_363(repo, "T2")
    git_commit_claim_note_419(repo, "checkout", "HEAD", "--", "src/b.py")
    write_commit_claim_note_419(repo, "src/a.py", "A = 2\n")
    r = ck_commit_restored_363(repo, "T1")
    s3 = r.stdout.strip()
    assert git_commit_claim_note_419(repo, "show", f"{s3}:src/b.py") == "B = 1"
    assert "restored src/b.py" not in r.stderr

def test_reverted_owned_in_process(tmp_path, monkeypatch):
    repo = base(tmp_path)
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    assert ck_commit_restored_363(repo, "T1").returncode == 0
    git_commit_claim_note_419(repo, "checkout", "HEAD", "--", "src/a.py")
    from superlite.workflow import commit_task
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    assert commit_task.reverted_owned(["src/a.py"], set(), "plan.md") == ["src/a.py"]
    assert commit_task.reverted_owned(["src/a.py"], {"src/a.py"}, "plan.md") == []
    assert commit_task.reverted_owned(["src/b.py"], set(), "plan.md") == []
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "1")
    assert commit_task.reverted_owned(["src/a.py"], set(), "plan.md") == []

def test_docstring_matches_behaviour():
    text = (SCRIPTS / "../../../src/superlite/workflow/commit_task.py").read_text()
    assert "restored F (back to its HEAD content)" in text.split('"""')[1]


# ---- test_commit_reviewer_hold_1097
# #1097: commit_task holds a changed file in a busy package-reviewer's `Files in scope:` until the reviewer is done.
PLAN_commit_reviewer_hold_1097 = """# P

## 9. Implementation plan

### T1 · one · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/a.py`, `src/b.py`

### T2 · two · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/c.py`, `lib/`
"""

SHARED_commit_reviewer_hold_1097 = "tests/registry/test_x.py"

NOTE_commit_reviewer_hold_1097 = "left uncommitted (in the review scope of busy W7 (review-T1,T2); commit_task T1 again once it is done): "

@pytest.fixture
def run_commit_reviewer_hold_1097(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write(repo, "docs/plans/p.md", PLAN_commit_reviewer_hold_1097)
    for f in ("src/a.py", "src/b.py", "src/c.py", "lib/d.py"):
        write(repo, f, "X = 0\n")
    write(repo, SHARED_commit_reviewer_hold_1097, "def test_x():\n    assert 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "plan")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: None)
    sd = repo / ".superlite"
    sd.mkdir(exist_ok=True)
    return repo, sd, str(repo / "docs/plans/p.md")

def add_worker(sd, wid, rec):
    p = sd / "fleet.json"
    data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"on": True, "workers": {}}
    data["workers"][wid] = rec
    p.write_text(json.dumps(data), encoding="utf-8")

def reviewer(sd, scope, label="review-T1,T2", wid="W7", state="busy", stored=True):
    """A package-reviewer as fleet.for_review records it; its brief file name has commas as dashes."""
    brief = sd / "briefs" / (label.replace(",", "-") + ".md")
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text(f"# Review: {label}\n\nCommits:\n- commit T1 abc1234\n"
                     + (f"Files in scope: {scope}\n" if scope is not None else "") + "\nIncident hotspots: none\n",
                     encoding="utf-8")
    add_worker(sd, wid, {"state": state, "role": "package-reviewer", "task": label,
                         **({"brief": str(brief)} if stored else {})})

def checkpoint_files(sd):
    return json.loads((sd / "checkpoints.json").read_text(encoding="utf-8"))["entries"][-1]["files"]

def test_review_scope_parses_the_line():
    assert commit_task.review_scope("# R\nFiles in scope: src/a.py, `lib/`, src/c.py\n") == ["src/a.py", "lib/", "src/c.py"]
    assert commit_task.review_scope("# R\nno scope here\n") is None
    assert commit_task.review_scope("Files in scope: \n") == []

def test_in_review_scope_matches_entries_or_names():
    t = "Files in scope: src/a.py, lib/\n"
    assert commit_task.in_review_scope("lib/d.py", t)
    assert commit_task.in_review_scope("src/a.py", t)
    assert not commit_task.in_review_scope("src/b.py", t + "Hotspots: src/b.py\n")
    assert commit_task.in_review_scope("src/b.py", "# hand-written brief naming src/b.py\n")
    assert not commit_task.in_review_scope("src/b.py", "Files in scope: \nsrc/b.py\n")

def test_busy_briefs_reads_stored_path_comma_label_and_roles(run_commit_reviewer_hold_1097):
    repo, sd, plan = run_commit_reviewer_hold_1097
    reviewer(sd, "src/a.py", stored=False)
    custom = sd / "briefs" / "custom.md"
    custom.write_text("Files in scope: src/b.py\n", encoding="utf-8")
    add_worker(sd, "W8", {"state": "busy", "role": "package-reviewer", "task": "review-x", "brief": str(custom)})
    (sd / "briefs" / "fix-F-1.md").write_text("- F-1 src/a.py:1\n", encoding="utf-8")
    add_worker(sd, "W3", {"state": "busy", "role": "fixer", "task": "fix-F-1"})
    got = commit_task.busy_briefs(str(sd), None, roles=("package-reviewer",))
    assert sorted(got) == ["W7", "W8"]
    assert got["W7"][0] == "review-T1,T2" and "Files in scope: src/a.py" in got["W7"][1]
    assert got["W8"] == ("review-x", "Files in scope: src/b.py\n")
    assert sorted(commit_task.busy_briefs(str(sd), None)) == ["W3", "W7", "W8"]

def test_scope_file_held_rest_commits(run_commit_reviewer_hold_1097, capsys):
    repo, sd, plan = run_commit_reviewer_hold_1097
    reviewer(sd, "src/a.py, src/c.py")
    write(repo, "src/a.py", "X = 1\n")
    write(repo, "src/b.py", "X = 2\n")
    assert commit_task.main(["T1", "--plan", plan]) == 0
    assert NOTE_commit_reviewer_hold_1097 + "src/a.py" in capsys.readouterr().err
    assert checkpoint_files(sd) == ["src/b.py"]

def test_only_scope_files_fail(run_commit_reviewer_hold_1097, capsys):
    repo, sd, plan = run_commit_reviewer_hold_1097
    reviewer(sd, "src/a.py, src/c.py")
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", plan]) == 1
    assert "T1 FAILED: nothing to commit; held for busy W7: src/a.py" in capsys.readouterr().out

def test_directory_scope_entry_holds_file_under_it(run_commit_reviewer_hold_1097, capsys):
    repo, sd, plan = run_commit_reviewer_hold_1097
    reviewer(sd, "src/c.py, lib/", label="review-T2")
    write(repo, "lib/d.py", "X = 1\n")
    write(repo, "src/c.py", "X = 1\n")
    assert commit_task.main(["T2", "--plan", plan]) == 1
    assert "T2 FAILED: nothing to commit; held for busy W7: lib/d.py, src/c.py" in capsys.readouterr().out

def test_multi_task_label_found_without_stored_path(run_commit_reviewer_hold_1097, capsys):
    repo, sd, plan = run_commit_reviewer_hold_1097
    reviewer(sd, "src/a.py", stored=False)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, "src/b.py", "X = 2\n")
    assert commit_task.main(["T1", "--plan", plan]) == 0
    assert NOTE_commit_reviewer_hold_1097 + "src/a.py" in capsys.readouterr().err
    assert checkpoint_files(sd) == ["src/b.py"]

def test_file_equal_to_checkpoint_not_held(run_commit_reviewer_hold_1097, capsys):
    repo, sd, plan = run_commit_reviewer_hold_1097
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", plan]) == 0
    reviewer(sd, "src/a.py")
    write(repo, "src/b.py", "X = 2\n")
    capsys.readouterr()
    assert commit_task.main(["T1", "--plan", plan]) == 0
    assert "review scope" not in capsys.readouterr().err
    assert "src/b.py" in checkpoint_files(sd)

@pytest.mark.parametrize("state, me", [("idle", None), ("stopped", None), ("busy", "W7")])
def test_idle_reviewer_or_the_caller_holds_nothing(run_commit_reviewer_hold_1097, monkeypatch, capsys, state, me):
    repo, sd, plan = run_commit_reviewer_hold_1097
    reviewer(sd, "src/a.py", state=state)
    if me:
        monkeypatch.setenv("SUPERLITE_FLEET_WORKER", me)
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", plan]) == 0
    assert "review scope" not in capsys.readouterr().err
    assert checkpoint_files(sd) == ["src/a.py"]

def test_fixer_scope_line_does_not_hold_a_source_file(run_commit_reviewer_hold_1097, capsys):
    repo, sd, plan = run_commit_reviewer_hold_1097
    (sd / "briefs").mkdir(exist_ok=True)
    (sd / "briefs" / "fix-F-1.md").write_text("Files in scope: src/a.py\n", encoding="utf-8")
    add_worker(sd, "W3", {"state": "busy", "role": "fixer", "task": "fix-F-1"})
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", plan]) == 0
    assert checkpoint_files(sd) == ["src/a.py"]

def test_also_file_in_scope_is_held(run_commit_reviewer_hold_1097, capsys):
    repo, sd, plan = run_commit_reviewer_hold_1097
    reviewer(sd, "src/c.py")
    write(repo, "src/a.py", "X = 1\n")
    write(repo, "src/c.py", "X = 1\n")
    assert commit_task.main(["T1", "--also", "src/c.py", "--ruling", "r", "--plan", plan]) == 0
    assert NOTE_commit_reviewer_hold_1097 + "src/c.py" in capsys.readouterr().err
    assert checkpoint_files(sd) == ["src/a.py"]

def test_two_reviewers_named(run_commit_reviewer_hold_1097, capsys):
    repo, sd, plan = run_commit_reviewer_hold_1097
    reviewer(sd, "src/a.py", label="review-T1", wid="W7")
    reviewer(sd, "src/a.py", label="review-pkg", wid="W8")
    write(repo, "src/a.py", "X = 1\n")
    write(repo, "src/b.py", "X = 2\n")
    assert commit_task.main(["T1", "--plan", plan]) == 0
    assert ("left uncommitted (in the review scope of busy W7 (review-T1), W8 (review-pkg); "
            "commit_task T1 again once they are done): src/a.py") in capsys.readouterr().err
    assert checkpoint_files(sd) == ["src/b.py"]

def test_also_test_under_scope_dir_held(run_commit_reviewer_hold_1097, capsys):
    repo, sd, plan = run_commit_reviewer_hold_1097
    reviewer(sd, "src/a.py, tests/")
    write(repo, SHARED_commit_reviewer_hold_1097, "def test_x():\n    assert 2\n")
    write(repo, "src/b.py", "X = 2\n")
    assert commit_task.main(["T1", "--plan", plan, "--also", SHARED_commit_reviewer_hold_1097, "--ruling", "T1 updates it"]) == 0
    err = capsys.readouterr().err
    assert NOTE_commit_reviewer_hold_1097 + SHARED_commit_reviewer_hold_1097 in err
    assert "a test outside" not in err
    assert checkpoint_files(sd) == ["src/b.py"]

def test_read_only_roles_hold_nothing(run_commit_reviewer_hold_1097, capsys):
    """A busy research worker and final reviewer read files, never edit them: their briefs hold no test the task commits."""
    repo, sd, plan = run_commit_reviewer_hold_1097
    for wid, role, label, name in (("W5", "research", "R1", "research-r1.md"), ("W6", "final-reviewer", "FR1", "review-packet.md")):
        brief = sd / name
        brief.write_text(f"# {label}\n\nChanged files:\n- {SHARED_commit_reviewer_hold_1097}\n", encoding="utf-8")
        add_worker(sd, wid, {"state": "busy", "role": role, "task": label, "brief": str(brief)})
    assert commit_task.busy_briefs(str(sd), None) == {}
    write(repo, SHARED_commit_reviewer_hold_1097, "def test_x():\n    assert 2\n")
    assert commit_task.main(["T1", "--plan", plan, "--also", SHARED_commit_reviewer_hold_1097, "--ruling", "T1 updates it"]) == 0
    err = capsys.readouterr().err
    assert "left uncommitted" not in err
    assert checkpoint_files(sd) == [SHARED_commit_reviewer_hold_1097]


# ---- test_commit_running_scope
# commit_task: an unowned file while another task runs is left uncommitted, not a block.
def commit_commit_running_scope(repo, *args):
    return run("commit_task", *args, "--plan", "plan.md", cwd=repo, env=ENV)

def pool_commit_running_scope(repo, agents):
    p = repo / ".superlite" / "pool.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"agents": agents}), encoding="utf-8")
    return p

def test_others_running(tmp_path):
    p = pool_commit_running_scope(tmp_path, [{"busy": True, "current": "T1"}, {"busy": False}])
    assert commit_task.others_running(str(p), ["T5"]) == ["T1"]
    assert commit_task.others_running(str(p), ["T1"]) == []

def test_commit_releases_batch_member(tmp_path):
    p = pool_commit_running_scope(tmp_path, [{"id": "a", "busy": True, "current": "T1,T2", "tasks": []}])
    commit_task.release_agents(str(p), ["T1"])
    ag = json.loads(p.read_text(encoding="utf-8"))["agents"][0]
    assert ag["current"] == "T2" and ag["busy"] is True and ag["tasks"] == ["T1"]
    commit_task.release_agents(str(p), ["T2"])
    ag = json.loads(p.read_text(encoding="utf-8"))["agents"][0]
    assert "current" not in ag and ag["busy"] is False and ag["tasks"] == ["T1", "T2"]

def test_commit_running_scope_batch(tmp_path):
    p = pool_commit_running_scope(tmp_path, [{"busy": True, "current": "T1,T2"}])
    assert commit_task.others_running(str(p), ["T9"]) == ["T1", "T2"]
    assert commit_task.others_running(str(p), ["T1"]) == ["T2"]

def test_missing_pool_means_none_running(tmp_path):
    assert commit_task.others_running(str(tmp_path / "nope.json"), ["T5"]) == []
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    assert commit_task.others_running(str(bad), ["T5"]) == []

def test_unowned_file_warns_while_other_task_runs(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "stray/new.txt", "x\n")
    pool_commit_running_scope(repo, [{"busy": True, "current": "T2"}])
    r = commit_commit_running_scope(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "left uncommitted (another task is running: T2): stray/new.txt" in r.stderr
    assert "out-of-scope" not in r.stdout
    log = repo / ".superlite" / "incidents.jsonl"
    assert not log.exists() or "stray/new.txt" not in log.read_text(encoding="utf-8")
    assert "stray/new.txt" in git(repo, "status", "--porcelain", "--untracked-files=all")

def test_unowned_file_blocks_when_none_running(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "stray/new.txt", "x\n")
    pool_commit_running_scope(repo, [{"busy": False}])
    r = commit_commit_running_scope(repo, "T1")
    assert r.returncode == 1
    assert "out-of-scope stray/new.txt" in r.stdout

def test_own_files_still_committed(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "stray/new.txt", "x\n")
    pool_commit_running_scope(repo, [{"busy": True, "current": "T2"}])
    r = commit_commit_running_scope(repo, "T1")
    sha = r.stdout.strip().splitlines()[-1]
    assert sorted(git(repo, "show", "--name-only", "--format=", sha).split()) == ["src/a.py"]

def test_own_busy_agent_does_not_count_as_other_running(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "stray/new.txt", "x\n")
    pool_commit_running_scope(repo, [{"busy": True, "current": "T1"}])
    r = commit_commit_running_scope(repo, "T1")
    assert r.returncode == 1
    assert "out-of-scope stray/new.txt" in r.stdout
    assert "left uncommitted" not in r.stderr


# ---- test_commit_shared_hold_399
# #399: a file this task owns that a running sibling also owns, changed since the newest checkpoint, is held out.
PLAN_commit_shared_hold_399 = """# Plan
**Goal:** x.

```mermaid
%% taskgraph
flowchart LR
  T1
  T2
```

### T1 a · Complexity 2 · Est. context 20k
**Owns:** src/a.py, src/shared.py

### T2 b · Complexity 2 · Est. context 20k
**Owns:** src/b.py, src/shared.py
"""

HOLD = "left uncommitted (shared with running T2; commit_task T1 again once it is done): src/shared.py"

def setup_commit_shared_hold_399(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write_commit_claim_note_419(repo, "plan.md", PLAN_commit_shared_hold_399)
    git_commit_claim_note_419(repo, "add", "-A")
    git_commit_claim_note_419(repo, "commit", "-q", "-m", "plan")
    return repo

def ck_commit_shared_hold_399(repo, *args, env=None):
    return run_commit_claim_note_419("commit_task", *args, "--plan", "plan.md", cwd=repo, env=env or ENV_commit_claim_note_419)

def pool_commit_shared_hold_399(repo, agents):
    p = repo / ".superlite" / "pool.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"agents": agents}), encoding="utf-8")

def entries_commit_shared_hold_399(repo):
    f = repo / ".superlite" / "checkpoints.json"
    return json.loads(f.read_text(encoding="utf-8"))["entries"] if f.is_file() else []

def first_case(repo):
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(repo, "src/shared.py", "S = 1\n")
    s1 = ck_commit_shared_hold_399(repo, "T1").stdout.strip()
    pool_commit_shared_hold_399(repo, [{"busy": True, "current": "T2"}])
    write_commit_claim_note_419(repo, "src/shared.py", "S = 1\nT2 = 1\n")
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    write_commit_claim_note_419(repo, "src/a.py", "A = 2\n")
    return s1, ck_commit_shared_hold_399(repo, "T1")

def test_fixer_checkpoint_leaves_running_siblings_shared_file(tmp_path):
    repo = setup_commit_shared_hold_399(tmp_path)
    s1, r = first_case(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    s2 = r.stdout.strip()
    assert re.fullmatch(r"[0-9a-f]{40}", s2) and s2 != s1
    assert HOLD in r.stderr
    assert git_commit_claim_note_419(repo, "show", f"{s2}:src/shared.py") == "S = 1"
    assert git_commit_claim_note_419(repo, "show", f"{s2}:src/a.py") == "A = 2"
    assert "src/b.py" not in git_commit_claim_note_419(repo, "ls-tree", "-r", "--name-only", s2)

def test_all_held_fails_with_reason(tmp_path):
    repo = setup_commit_shared_hold_399(tmp_path)
    pool_commit_shared_hold_399(repo, [{"busy": True, "current": "T2"}])
    write_commit_claim_note_419(repo, "src/shared.py", "S = 2\n")
    r = ck_commit_shared_hold_399(repo, "T1")
    assert r.returncode == 1
    assert "T1 FAILED: nothing to commit; held for running T2: src/shared.py" in r.stdout
    assert HOLD in r.stderr
    assert entries_commit_shared_hold_399(repo) == []

def test_held_after_own_checkpoint_fails(tmp_path):
    repo = setup_commit_shared_hold_399(tmp_path)
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    assert ck_commit_shared_hold_399(repo, "T1").returncode == 0
    pool_commit_shared_hold_399(repo, [{"busy": True, "current": "T2"}])
    write_commit_claim_note_419(repo, "src/shared.py", "S = 2\n")
    n = len(entries_commit_shared_hold_399(repo))
    r = ck_commit_shared_hold_399(repo, "T1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "T1 FAILED: nothing to commit; held for running T2: src/shared.py" in r.stdout
    assert "no change since" not in r.stdout
    assert len(entries_commit_shared_hold_399(repo)) == n

def test_claimed_file_not_held_for_running_owner(tmp_path):
    repo = setup_commit_shared_hold_399(tmp_path)
    pool_commit_shared_hold_399(repo, [{"busy": True, "current": "T2"}])
    write_commit_claim_note_419(repo, "src/shared.py", "S = 1\n")
    assert ck_commit_shared_hold_399(repo, "T1", "--claim", "src/shared.py", "--ruling", "R").returncode == 0
    r = ck_commit_shared_hold_399(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "shared with running" not in r.stderr
    assert "src/shared.py" in entries_commit_shared_hold_399(repo)[-1]["files"]
    n = len(entries_commit_shared_hold_399(repo))
    write_commit_claim_note_419(repo, "src/shared.py", "S = 3\n")
    r = ck_commit_shared_hold_399(repo, "T1")
    assert r.returncode == 0 and "shared with running" not in r.stderr
    assert len(entries_commit_shared_hold_399(repo)) == n + 1

def test_claimed_by_earlier_also_not_held(tmp_path):
    repo = setup_commit_shared_hold_399(tmp_path)
    pool_commit_shared_hold_399(repo, [{"busy": True, "current": "T2"}])
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(repo, "src/shared.py", "S = 1\n")
    assert ck_commit_shared_hold_399(repo, "T1", "--also", "src/shared.py", "--ruling", "R").returncode == 0
    write_commit_claim_note_419(repo, "src/shared.py", "S = 2\n")
    r = ck_commit_shared_hold_399(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "shared with running" not in r.stderr
    assert "src/shared.py" in entries_commit_shared_hold_399(repo)[-1]["files"]
    assert len(entries_commit_shared_hold_399(repo)) == 2

def test_unchanged_shared_file_not_held(tmp_path):
    repo = setup_commit_shared_hold_399(tmp_path)
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(repo, "src/shared.py", "S = 1\n")
    assert ck_commit_shared_hold_399(repo, "T1").returncode == 0
    pool_commit_shared_hold_399(repo, [{"busy": True, "current": "T2"}])
    write_commit_claim_note_419(repo, "src/a.py", "A = 2\n")
    r = ck_commit_shared_hold_399(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "shared with running" not in r.stderr

def test_no_running_sibling_commits_shared(tmp_path):
    repo = setup_commit_shared_hold_399(tmp_path)
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(repo, "src/shared.py", "S = 1\n")
    r = ck_commit_shared_hold_399(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git_commit_claim_note_419(repo, "show", f"{r.stdout.strip()}:src/shared.py") == "S = 1"
    assert "shared with running" not in r.stderr

def test_sibling_in_same_call_not_held(tmp_path):
    repo = setup_commit_shared_hold_399(tmp_path)
    pool_commit_shared_hold_399(repo, [{"busy": True, "current": "T1,T2"}])
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(repo, "src/shared.py", "S = 1\n")
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    r = ck_commit_shared_hold_399(repo, "T1", "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "shared with running" not in r.stderr
    t1 = r.stdout.strip().splitlines()[0].split()[1]
    assert git_commit_claim_note_419(repo, "show", f"{t1}:src/shared.py") == "S = 1"

def test_also_file_never_held(tmp_path):
    repo = setup_commit_shared_hold_399(tmp_path)
    pool_commit_shared_hold_399(repo, [{"busy": True, "current": "T2"}])
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(repo, "src/shared.py", "S = 1\n")
    r = ck_commit_shared_hold_399(repo, "T1", "--also", "src/shared.py", "--ruling", "fixer owns the fix")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git_commit_claim_note_419(repo, "show", f"{r.stdout.strip()}:src/shared.py") == "S = 1"
    assert "shared with running" not in r.stderr

def test_sibling_commit_takes_held_file(tmp_path):
    repo = setup_commit_shared_hold_399(tmp_path)
    first_case(repo)
    pool_commit_shared_hold_399(repo, [{"busy": False}])
    r = ck_commit_shared_hold_399(repo, "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git_commit_claim_note_419(repo, "show", f"{r.stdout.strip()}:src/shared.py") == "S = 1\nT2 = 1"
    assert "src/shared.py" in entries_commit_shared_hold_399(repo)[-1]["files"]

def test_hold_with_autocommit_on(tmp_path):
    repo = setup_commit_shared_hold_399(tmp_path)
    env = {**ENV_commit_claim_note_419, "SUPERLITE_AUTOCOMMIT": "1"}
    pool_commit_shared_hold_399(repo, [{"busy": True, "current": "T2"}])
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(repo, "src/shared.py", "S = 1\n")
    r = ck_commit_shared_hold_399(repo, "T1", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert HOLD in r.stderr
    assert git_commit_claim_note_419(repo, "show", "--name-only", "--format=", "HEAD") == "src/a.py"
    assert "src/shared.py" in git_commit_claim_note_419(repo, "status", "--porcelain")

def test_stray_file_with_batch_mate_running(tmp_path):
    repo = setup_commit_shared_hold_399(tmp_path)
    pool_commit_shared_hold_399(repo, [{"busy": True, "current": "T1,T2"}])
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(repo, "src/b.py", "B = 1\n")
    write_commit_claim_note_419(repo, "stray/new.txt", "x\n")
    r = ck_commit_shared_hold_399(repo, "T1", "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "left uncommitted (another task is running: T2): stray/new.txt" in r.stderr
    assert "out-of-scope" not in r.stdout

def test_running_shared_examples():
    info = {"T1": {"owns": ["src/a.py", "src/shared.py"]}, "T2": {"owns": ["src/b.py", "src/shared.py"]}}
    assert commit_task.running_shared(["src/a.py", "src/shared.py"], info, ["T2"]) == {"src/shared.py": ["T2"]}
    assert commit_task.running_shared(["src/shared.py"], info, ["T9", "review P1"]) == {}
    assert commit_task.running_shared(["src/a.py"], info, []) == {}

def test_hold_in_repo_without_commits(tmp_path):
    repo = tmp_path / "bare"
    repo.mkdir()
    git_commit_claim_note_419(repo, "init", "-q")
    git_commit_claim_note_419(repo, "config", "user.name", "Test")
    git_commit_claim_note_419(repo, "config", "user.email", "test@example.com")
    git_commit_claim_note_419(repo, "config", "commit.gpgsign", "false")
    write_commit_claim_note_419(repo, "plan.md", PLAN_commit_shared_hold_399)
    write_commit_claim_note_419(repo, "src/a.py", "A = 1\n")
    write_commit_claim_note_419(repo, "src/shared.py", "S = 1\n")
    pool_commit_shared_hold_399(repo, [{"busy": True, "current": "T2"}])
    r = ck_commit_shared_hold_399(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert HOLD in r.stderr
    assert git_commit_claim_note_419(repo, "show", f"{r.stdout.strip()}:src/a.py") == "A = 1"

def test_docstring_describes_hold():
    doc = commit_task.__doc__
    assert "shared with running" in doc
    assert "are left uncommitted" in doc


# ---- test_commit_shared_test
# commit_task: a tracked, modified test under tests/ that no task owns stays out of the checkpoint unless --also or --claim names it (#1505).
SRC_ENV_OFF = {**ENV, "SUPERLITE_AUTOCOMMIT": "0"}

def repo_with_shared_commit_shared_test(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, SHARED, "def test_s():\n    assert True\n")
    write(repo, "src/other.py", "Y = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "shared")
    return repo

def commit_commit_shared_test(repo, env=ENV):
    return run("commit_task", "T1", "--plan", "plan.md", cwd=repo, env=env)

def incidents_commit_shared_test(repo):
    p = repo / ".superlite" / "incidents.jsonl"
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] if p.exists() else []

def test_new_unowned_test_still_blocks(tmp_path):
    repo = repo_with_shared_commit_shared_test(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, "tests/test_new.py", "def test_n():\n    pass\n")
    r = commit_commit_shared_test(repo)
    assert r.returncode == 1
    assert "out-of-scope tests/test_new.py" in r.stdout

def test_deleted_shared_test_still_blocks(tmp_path):
    repo = repo_with_shared_commit_shared_test(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    os.remove(repo / SHARED)
    r = commit_commit_shared_test(repo)
    assert r.returncode == 1
    assert f"out-of-scope {SHARED}" in r.stdout

def test_unowned_source_still_blocks(tmp_path):
    repo = repo_with_shared_commit_shared_test(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, "src/other.py", "Y = 2\n")
    r = commit_commit_shared_test(repo)
    assert r.returncode == 1
    assert "out-of-scope src/other.py" in r.stdout

def test_shared_test_cases():
    st = commit_task.shared_test
    assert st("tests/scripts/test_a.py", " M") is True
    assert st("tests/scripts/test_a.py", "M ") is True
    assert st("tests/scripts/test_a.py", "MM") is True
    assert st("tests/x.py", "??") is False
    assert st("tests/x.py", "A ") is False
    assert st("tests/x.py", " D") is False
    assert st("src/a.py", " M") is False
    assert st("pkg/tests/t.py", " M") is True

def test_changed_entries(tmp_path, monkeypatch):
    repo = repo_with_shared_commit_shared_test(tmp_path)
    write(repo, SHARED, "x\n")
    write(repo, "src/new.py", "N\n")
    monkeypatch.chdir(repo)
    assert commit_task.changed_entries() == [("src/new.py", "??"), (SHARED, " M")]
    assert commit_task.changed_files() == ["src/new.py", SHARED]

def test_t0_leaves_unowned_test(tmp_path):
    repo = repo_with_shared_commit_shared_test(tmp_path)
    plan = (repo / "plan.md").read_text(encoding="utf-8")
    plan += "\n### T0 · setup · Complexity 1 · Est. context 5k · Est. time 1 min\n\n**Owns:** `cfg/x.txt`\n"
    (repo / "plan.md").write_text(plan, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "plan")
    write(repo, "cfg/x.txt", "1\n")
    write(repo, SHARED, "def test_s():\n    assert 2 == 2\n")
    r = run("commit_task", "T0", "--plan", "plan.md", cwd=repo, env=ENV)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", "--name-only", "--format=", r.stdout.strip()).splitlines() == ["cfg/x.txt"]
    assert f"left uncommitted (a test outside T0's Owns;" in r.stderr

def test_changed_entries_path_with_space(tmp_path, monkeypatch):
    repo = repo_with_shared_commit_shared_test(tmp_path)
    write(repo, "tests/my test.py", "x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "sp")
    write(repo, "tests/my test.py", "y\n")
    monkeypatch.chdir(repo)
    assert commit_task.changed_entries() == [("tests/my test.py", " M")]

def _t(repo, tid):
    return run("commit_task", tid, "--plan", "plan.md", cwd=repo, env=SRC_ENV_OFF)

def test_checkpointed_shared_test_not_retaken(tmp_path):
    repo = repo_with_shared_commit_shared_test(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, SHARED, "def test_s():\n    assert 1 == 1\n")
    r1 = run("commit_task", "T1", "--also", SHARED, "--ruling", "R", "--plan", "plan.md", cwd=repo, env=SRC_ENV_OFF)
    assert r1.returncode == 0, r1.stdout + r1.stderr
    write(repo, "src/b.py", "B = 1\n")
    r2 = _t(repo, "T2")
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert "left uncommitted (a test outside" not in r2.stderr
    state = json.loads((repo / ".superlite" / "checkpoints.json").read_text(encoding="utf-8"))
    assert SHARED not in state["entries"][-1]["files"]

def test_ruled_test_changed_again_stays_with_its_claimer(tmp_path):
    repo = repo_with_shared_commit_shared_test(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, SHARED, "def test_s():\n    assert 1 == 1\n")
    assert run("commit_task", "T1", "--also", SHARED, "--ruling", "R", "--plan", "plan.md", cwd=repo, env=SRC_ENV_OFF).returncode == 0
    write(repo, "src/b.py", "B = 1\n")
    write(repo, SHARED, "def test_s():\n    assert 2 == 2\n")
    r2 = _t(repo, "T2")
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert "left uncommitted (claimed by T1, changed after its checkpoint; run commit_task T1)" in r2.stderr
    state = json.loads((repo / ".superlite" / "checkpoints.json").read_text(encoding="utf-8"))
    assert SHARED not in state["entries"][-1]["files"]

def test_claimed_test_not_swept_as_shared(tmp_path):
    repo = repo_with_shared_commit_shared_test(tmp_path)
    r = run("commit_task", "T3", "--claim", SHARED, "--ruling", "T3 needs it", "--plan", "plan.md",
            cwd=repo, env=SRC_ENV_OFF)
    assert r.returncode == 0, r.stdout + r.stderr
    write(repo, "src/b.py", "B = 1\n")
    write(repo, SHARED, "def test_s():\n    assert 1 == 1\n")
    r = run("commit_task", "T2", "--plan", "plan.md", cwd=repo, env=SRC_ENV_OFF)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "shared-test" not in r.stderr
    assert f"left uncommitted (claimed by T3; commit_task T3 commits it once T3 is done): {SHARED}" in r.stderr
    state = json.loads((repo / ".superlite" / "checkpoints.json").read_text(encoding="utf-8"))
    assert state["entries"][-1]["files"] == ["src/b.py"]


# ---- test_commit_subject_911
# Commit subjects: per-task tickets, subject templates, apply rebuilding subjects (#911).
def plan(tmp_path, head, *blocks):
    p = tmp_path / "plan.md"
    p.write_text(f"# P\n\n{head}\n\n## Tasks\n\n" + "\n".join(blocks), encoding="utf-8")
    return str(p)

def test_default_subject_unchanged(tmp_path):
    p = plan(tmp_path, "**Ticket:** PIX-9", "### T2 tag counts\n**Owns:** `a`\n")
    assert autocommit.subject("T2", "tag counts", p) == "PIX-9 T2: tag counts"
    q = plan(tmp_path, "", "### T2 tag counts\n**Owns:** `a`\n")
    assert autocommit.subject("T2", "tag counts", q) == "T2: tag counts"
    assert autocommit.subject("T2", "tag counts", None) == "T2: tag counts"

def test_missing_plan_default(tmp_path, capsys):
    assert autocommit.subject("T2", "tag counts", str(tmp_path / "none.md")) == "T2: tag counts"
    assert capsys.readouterr().err == ""

def test_task_ticket_wins(tmp_path):
    p = plan(tmp_path, "**Ticket:** PIX-9", "### T1 parser\n**Ticket:** PIX-11\n**Owns:** `a`\n",
             "### T2 cli\n**Owns:** `b`\n")
    assert autocommit.subject("T1", "parser", p) == "PIX-11 T1: parser"
    assert autocommit.subject("T2", "cli", p) == "PIX-9 T2: cli"
    assert autocommit.ticket(p) == "PIX-9"

def test_fenced_ticket_ignored(tmp_path):
    p = plan(tmp_path, "", "### T1 parser\n**Owns:** `a`\n```\n**Ticket:** FENCE-1\n```\n")
    assert autocommit.subject("T1", "parser", p) == "T1: parser"

HEAD_TPL = "**Commit:** `{type}({scope}): {ticket} {title}`"

def test_header_template(tmp_path):
    p = plan(tmp_path, HEAD_TPL, "### T1 parser\n**Type:** feat\n**Scope:** parser\n**Ticket:** PIX-11\n**Owns:** `a`\n")
    assert autocommit.subject("T1", "parser", p) == "feat(parser): PIX-11 parser"

def test_template_missing_scope_drops_parens(tmp_path):
    p = plan(tmp_path, HEAD_TPL, "### T1 parser\n**Type:** fix\n**Ticket:** PIX-12\n**Owns:** `a`\n")
    assert autocommit.subject("T1", "parser", p) == "fix: PIX-12 parser"
    q = plan(tmp_path, HEAD_TPL, "### T1 parser\n**Type:** feat\n**Scope:** a\n**Owns:** `a`\n")
    assert autocommit.subject("T1", "parser", q) == "feat(a): parser"

def test_header_field_fallback(tmp_path):
    head = HEAD_TPL + "\n**Type:** feat\n**Scope:** core"
    p = plan(tmp_path, head, "### T1 parser\n**Ticket:** PIX-1\n**Owns:** `a`\n")
    assert autocommit.subject("T1", "parser", p) == "feat(core): PIX-1 parser"
    q = plan(tmp_path, head, "### T1 parser\n**Type:** fix\n**Ticket:** PIX-1\n**Owns:** `a`\n")
    assert autocommit.subject("T1", "parser", q) == "fix(core): PIX-1 parser"

def test_names_case_insensitive(tmp_path):
    p = plan(tmp_path, "**Commit:** `{Type}: {TITLE}`", "### T1 parser\n**type:** docs\n**Owns:** `a`\n")
    assert autocommit.subject("T1", "parser", p) == "docs: parser"

def test_empty_render_falls_back(tmp_path):
    p = plan(tmp_path, "**Commit:** `{type}`", "### T1 parser\n**Owns:** `a`\n")
    assert autocommit.subject("T1", "parser", p) == "T1: parser"

def test_testcmd_template(tmp_path, capsys):
    cfg = tmp_path / ".superlite"
    cfg.mkdir()
    (cfg / "test-cmd.json").write_text(json.dumps({"test": "pytest", "commit_subject": "{ticket}: {title}"}))
    p = plan(tmp_path, "**Ticket:** PIX-9", "### T1 parser\n**Owns:** `a`\n")
    assert autocommit.subject("T1", "parser", p, root=str(tmp_path)) == "PIX-9: parser"
    p2 = tmp_path / "plan2.md"
    p2.write_text("# P\n\n**Ticket:** PIX-9\n**Commit:** {tid} {title}\n\n## Tasks\n\n### T1 parser\n**Owns:** `a`\n", encoding="utf-8")
    assert autocommit.subject("T1", "parser", str(p2), root=str(tmp_path)) == "T1 parser"
    (cfg / "test-cmd.json").write_text(json.dumps({"test": "pytest", "commit_subject": 5}))
    assert autocommit.subject("T1", "parser", p, root=str(tmp_path)) == "PIX-9 T1: parser"
    (cfg / "test-cmd.json").write_text("{not json")
    assert autocommit.subject("T1", "parser", p, root=str(tmp_path)) == "PIX-9 T1: parser"
    assert capsys.readouterr().err == ""

def test_template_fields():
    assert autocommit.template_fields("{type}({scope}): {ticket} {title} {Type}") == ["type", "scope", "ticket", "title"]

def test_field_values(tmp_path):
    p = plan(tmp_path, "**Ticket:** PIX-9", "### T1 parser\n**Scope:** core\n**Owns:** `a`\n",
             "### T2 cli\n**Owns:** `b`\n")
    assert autocommit.field_values(p, ["ticket", "scope"]) == (
        {"ticket": "PIX-9"}, {"T1": {"title": "parser", "scope": "core"}, "T2": {"title": "cli"}})
    assert autocommit.field_values(None, ["ticket"]) == ({}, {})

def test_entry_subjects_keeps_unknown(tmp_path):
    p = plan(tmp_path, "**Ticket:** PIX-9", "### T1 parser\n**Owns:** `a`\n")
    entries = [{"task": "T1", "title": "T1: old", "files": []}, {"task": "T0", "title": "T0: skeleton", "files": []}]
    assert autocommit.entry_subjects(entries, p) == ["PIX-9 T1: parser", "T0: skeleton"]
    entries.append({"title": "x", "files": []})
    assert autocommit.entry_subjects(entries, p) == ["PIX-9 T1: parser", "T0: skeleton", "x"]
    assert autocommit.entry_subjects(entries, None) == ["T1: old", "T0: skeleton", "x"]

def add_ticket(repo, key):
    p = repo / "plan.md"
    p.write_text(p.read_text(encoding="utf-8").replace("### T1 · parser · Complexity 3 · Est. context 20k · Est. time 1 min\n",
                                                        f"### T1 · parser · Complexity 3 · Est. context 20k · Est. time 1 min\n**Ticket:** {key}\n", 1),
                 encoding="utf-8")

def test_commit_task_uses_task_ticket(tmp_path):
    repo = make_repo(tmp_path)
    add_ticket(repo, "PIX-5")
    write(repo, "src/a.py", "A = 1\n")
    r = commit(repo, "T1", env=OFF_commit_also)
    assert r.returncode == 0, r.stdout + r.stderr
    sha = r.stdout.strip()
    assert git(repo, "log", "-1", "--format=%s", sha) == "PIX-5 T1: parser"
    st = json.loads((repo / ".superlite" / "checkpoints.json").read_text(encoding="utf-8"))
    assert st["entries"][0]["title"] == "PIX-5 T1: parser"

def test_commit_task_autocommit_uses_task_ticket(tmp_path):
    repo = make_repo(tmp_path)
    add_ticket(repo, "PIX-5")
    write(repo, "src/a.py", "A = 1\n")
    r = commit(repo, "T1", env=ENV)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "log", "-1", "--format=%s") == "PIX-5 T1: parser"

def test_apply_rebuilds_subjects(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    r = commit(repo, "T1", env=OFF_commit_also)
    assert r.returncode == 0, r.stdout + r.stderr
    add_ticket(repo, "PIX-7")
    r = run("autocommit", "apply", "--plan", "plan.md", cwd=repo, env=OFF_commit_also)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "log", "-1", "--format=%s") == "PIX-7 T1: parser"
    assert "- PIX-7 T1: parser" in r.stdout

def test_empty_header_key_does_not_shadow_later(tmp_path):
    p = plan(tmp_path, "**Ticket:**\n**Ticket:** PIX-3", "### T1 parser\n**Owns:** `a`\n")
    assert autocommit.ticket(p) == "PIX-3"
    assert autocommit.subject("T1", "parser", p) == "PIX-3 T1: parser"

def test_apply_skipped_line_uses_rebuilt_subject(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.chdir(repo)
    write(repo, "README.md", "v1\n")
    autocommit.checkpoint("T1", "parser", ["README.md"], "plan.md")
    write(repo, "README.md", "base\n")
    autocommit.checkpoint("T1", "parser", ["README.md"], "plan.md")
    add_ticket(repo, "PIX-8")
    r = run("autocommit", "apply", cwd=repo, env=OFF_commit_also)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "apply: skipped PIX-8 T1: parser (no change left)" in r.stdout

def test_title_text_kept_verbatim(tmp_path):
    q = plan(tmp_path, "", "### T1 Add `parse()` helper\n**Owns:** `a`\n")
    assert autocommit.subject("T1", "Add `parse()` helper", q) == "T1: Add `parse()` helper"
    p = plan(tmp_path, "**Ticket:** PIX-9", "### T1 Add `parse()` helper\n**Owns:** `a`\n")
    assert autocommit.subject("T1", "Add `parse()` helper", p) == "PIX-9 T1: Add `parse()` helper"
    assert autocommit.subject("T1", "Add  two  spaces", p) == "PIX-9 T1: Add  two  spaces"
    r = plan(tmp_path, HEAD_TPL, "### T1 parser\n**Type:** fix\n**Ticket:** PIX-12\n**Owns:** `a`\n")
    assert autocommit.subject("T1", "parser", r) == "fix: PIX-12 parser"


# ---- test_commit_subject_task_1380
# A task's own **Commit:** template wins over the header's, in commit_task, apply and lint (#1380).
def plan_commit_subject_task_1380(tmp_path, head, c1="", c2=""):
    p = tmp_path / "plan.md"
    p.write_text(f"# P\n\n{head}\n\n## Tasks\n\n### T1 base\n{c1}**Owns:** `a`\n\n### T2 speed\n{c2}**Owns:** `b`\n", encoding="utf-8")
    return str(p)

def test_task_commit_wins(tmp_path):
    p = plan_commit_subject_task_1380(tmp_path, "**Ticket:** K-1\n**Commit:** fix(x): {ticket} {title}", c2="**Commit:** perf(x): {ticket} {title}\n")
    assert autocommit.subject("T2", "speed", p) == "perf(x): K-1 speed"
    assert autocommit.subject("T1", "base", p) == "fix(x): K-1 base"

def test_task_commit_without_header(tmp_path):
    p = plan_commit_subject_task_1380(tmp_path, "", c1="**Commit:** chore: {title}\n")
    assert autocommit.subject("T1", "base", p) == "chore: base"
    assert autocommit.subject("T2", "speed", p) == "T2: speed"

def test_apply_uses_task_commit(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/b.py", "B = 1\n")
    r = commit(repo, "T2", env=OFF_commit_also)
    assert r.returncode == 0, r.stdout + r.stderr
    p = repo / "plan.md"
    txt = p.read_text(encoding="utf-8").replace("# Fixture plan\n", "# Fixture plan\n\n**Ticket:** K-1\n**Commit:** fix(x): {ticket} {title}\n", 1)
    txt = txt.replace("### T2 · lexer · Complexity 3 · Est. context 20k · Est. time 3 min\n",
                      "### T2 · lexer · Complexity 3 · Est. context 20k · Est. time 3 min\n**Commit:** perf(x): {ticket} {title}\n", 1)
    p.write_text(txt, encoding="utf-8")
    r = run("autocommit", "apply", "--plan", "plan.md", cwd=repo, env=OFF_commit_also)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "log", "-1", "--format=%s") == "perf(x): K-1 lexer"

def test_lint_commit_per_task(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1"}, {"id": "T2"}])
    txt = p.read_text(encoding="utf-8")
    txt = txt.replace("**Goal:** test.", "**Goal:** test.\n**Commit:** {title}", 1)
    txt = txt.replace("### T2 task t2 · Complexity 3 (O-1) · Est. context 40k\n",
                      "### T2 task t2 · Complexity 3 (O-1) · Est. context 40k\n**Commit:** {type}: {title}\n", 1)
    p.write_text(txt, encoding="utf-8")
    out = run_pt("plan_tools", "lint", "--plan", p).out
    lines = [ln for ln in out.splitlines() if ln.startswith("WARNING: COMMIT:")]
    assert len(lines) == 1 and "T2" in lines[0] and "type" in lines[0] and "T1" not in lines[0]


# ---- test_plan_tools (helpers only)
CONFIG = ROOT / "skills" / "subagent-driven-development" / "config"


# ---- test_stable_split (helpers only)
DISPATCH = "dispatch"


# ---- test_wave0 (helpers only)
COMMIT = "commit_task"

TS = [{"tid": "T1", "title": "slug", "owns": "src/slug.ts, src/slug.test.ts", "produces": "slug.slugify(text: string) -> string"},
      {"tid": "T2", "title": "feed", "owns": "src/feed.ts, src/feed.test.ts", "produces": "feed.build(items: string[]) -> string",
       "extra": "**Consumes:** slug.slugify(text: string) -> string\n"}]


# ---- test_commit_t0_stubs
# commit_task: T0 commits the stub files recorded in wave0.json while their owner has not committed (#198).
W0 = {"id": "T0", "synthetic": True, "title": "Wave 0 skeleton", "owns": ["package.json"], "stubs": ["src/slug.ts"], "wait": ["T1"]}

def setup_commit_t0_stubs(tmp_path, w0=W0, ledger="", pool=None):
    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)
    git("init", "-q")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    p = plan_commit_t0_stubs(tmp_path, "**Tech stack:** TypeScript", "x", TS)
    sl = tmp_path / ".superlite"
    (sl / "briefs").mkdir(parents=True, exist_ok=True)
    (sl / "briefs" / "wave0.json").write_text(json.dumps(w0), encoding="utf-8")
    if ledger:
        (sl / "progress.md").write_text(ledger, encoding="utf-8")
    if pool is not None:
        (sl / "pool.json").write_text(json.dumps(pool), encoding="utf-8")
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "slug.ts").write_text("export {}\n", encoding="utf-8")
    (tmp_path / "src" / "feed.ts").write_text("// T2\n", encoding="utf-8")
    return p

def committed(tmp_path, p, tid="T0"):
    cp = run_pt(COMMIT, tid, "--plan", p, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    return sorted(subprocess.run(["git", "show", "--name-only", "--format=", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.split())

def test_t0_commits_stub_of_uncommitted_owner(tmp_path):
    assert committed(tmp_path, setup_commit_t0_stubs(tmp_path)) == ["package.json", "src/slug.ts"]

def test_t0_commits_stub_while_owner_busy(tmp_path):
    p = setup_commit_t0_stubs(tmp_path, pool={"agents": [{"id": "a1", "busy": True, "current": "T1", "tasks": []}]})
    assert committed(tmp_path, p) == ["package.json", "src/slug.ts"]

def test_t0_leaves_stub_of_committed_owner(tmp_path):
    p = setup_commit_t0_stubs(tmp_path, ledger="- commit T1 abcdef1234 slug\n")
    assert committed(tmp_path, p) == ["package.json"]

def test_wave0_json_without_stubs_keeps_old_rule(tmp_path):
    p = setup_commit_t0_stubs(tmp_path, w0={k: v for k, v in W0.items() if k != "stubs"})
    assert committed(tmp_path, p) == ["package.json"]

def test_other_task_ignores_stub_record(tmp_path):
    p = setup_commit_t0_stubs(tmp_path)
    assert committed(tmp_path, p, "T2") == ["src/feed.ts"]

def test_t0_recommit_leaves_stub_of_building_owner(tmp_path):
    p = setup_commit_t0_stubs(tmp_path, ledger="- commit T0 abcdef1234 skeleton\n")
    assert committed(tmp_path, p) == ["package.json"]


# ---- test_commit_task_1379
# commit_task warns on a file that lost most of its lines; fresh_report returns the report itself (#1379).
PLAN_commit_task_1379 = """# Plan

### T1 · one · Complexity 2 · Est. context 20k

**Owns:** `a.py`, `blob.bin`
"""

TEXT = "T1: a.py lost 550 of 600 lines (92%); check that a write did not truncate it (#1379)"

def lines(n):
    return "".join(f"X{i} = {i}\n" for i in range(n))

@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = make_repo(tmp_path)
    write(r, "p.md", PLAN_commit_task_1379)
    write(r, "a.py", lines(600))
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "plan")
    monkeypatch.chdir(r)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: None)
    (r / ".superlite").mkdir(exist_ok=True)
    return r

def go_commit_task_1379():
    return commit_task.main(["T1", "--plan", "p.md"])

def logged(repo):
    log = repo / ".superlite" / "incidents.jsonl"
    rows = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return [e for e in map(json.loads, rows) if "#1379" in e["context"]]

def test_shrunk_file_warns_and_logs_incident(repo, capsys):
    write(repo, "a.py", lines(50))
    assert go_commit_task_1379() == 0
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
    assert go_commit_task_1379() == 0
    capsys.readouterr()
    assert go_commit_task_1379() == 0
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

def report_commit_task_1379(repo, name, label, role, files, when):
    write(repo, f".superlite/fleet/reports/{name}.json", json.dumps({"label": label, "role": role, "files": files}))
    os.utime(repo / ".superlite" / "fleet" / "reports" / f"{name}.json", (when, when))

def run_t2(repo, capsys, own):
    """T2's own report lists `own`, a newer package-reviewer report lists b.py; b.py dirty."""
    write(repo, "a.py", lines(601))
    write(repo, "b.py", "B = 2\n")
    now = 4_000_000_000
    report_commit_task_1379(repo, "W1", "T2", "implementer", own, now)
    report_commit_task_1379(repo, "W2", "review-T1,T2,T3", "package-reviewer", ["b.py"], now + 10)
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


# ---- test_commit_task_b94
# commit_task: run-folder --plan (#456), review lines with --dispatch (#455).
PLAN_commit_task_b94 = """# P

## 9. Implementation plan

### T1 · one · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/a.py`

### T4 · four · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/a.py`
"""

SHARED_commit_task_b94 = "tests/registry/test_x.py"

@pytest.fixture
def run_commit_task_b94(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write(repo, "docs/plans/p.md", PLAN_commit_task_b94)
    write(repo, SHARED_commit_task_b94, "def test_x():\n    assert 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "plan")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: None)
    sd = repo / ".superlite"
    sd.mkdir(exist_ok=True)
    return repo, sd, str(repo / "docs/plans/p.md")

def test_folder_plan_resolves_and_passes_plan_to_probe_run(run_commit_task_b94, monkeypatch, tmp_path):
    repo, sd, plan = run_commit_task_b94
    (sd / "stable.json").write_text(json.dumps({"plan": plan}), encoding="utf-8")
    probe = tmp_path / "probe_run.py"
    probe.write_text("")
    monkeypatch.setenv("SUPERLITE_PROBE_RUN", str(probe))
    seen = []
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: seen.append(cmd))
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", str(sd)]) == 0
    cmd = next(c for c in seen if "--commit" in c)
    assert cmd[-2:] == ["--plan", plan]

def test_folder_plan_without_plan_file_exits_2(run_commit_task_b94, capsys):
    repo, sd, plan = run_commit_task_b94
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", str(sd)]) == 2
    assert "is a run folder with no plan file (stable.json, pool.json or plan.md name none); pass the plan file" in capsys.readouterr().err
    assert not (sd / "checkpoints.json").exists()

def hints(monkeypatch, value):
    from superlite.workflow import hints as fleet_io
    monkeypatch.setattr(fleet_io, "review_hints", value if callable(value) else lambda sd, plan: value)
    monkeypatch.setattr(workflow_hints, "review_hints", value if callable(value) else lambda sd, plan: value)

def test_dispatch_prints_review_line_for_committed_task(run_commit_task_b94, monkeypatch, capsys):
    from superlite.workflow import dispatch
    repo, sd, plan = run_commit_task_b94
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}), encoding="utf-8")
    hints(monkeypatch, [("T1", ["seam T1-T2"]), ("T3", ["Complexity 6"])])
    monkeypatch.setattr(dispatch, "run", lambda *a, **k: ())
    monkeypatch.setattr(dispatch, "render", lambda *a, **k: None)
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", plan, "--dispatch"]) == 0
    out = capsys.readouterr().out
    lines = [ln for ln in out.splitlines() if ln.startswith("review:")]
    assert lines == [f"review: T1 (seam T1-T2); run {commit_task.nt.SCRIPTS / 'sl'} fleet spawn --for-review T1 --plan {plan}"]

def test_no_review_line_without_dispatch_or_fleet_off(run_commit_task_b94, monkeypatch, capsys):
    from superlite.workflow import dispatch
    repo, sd, plan = run_commit_task_b94
    monkeypatch.setattr(dispatch, "run", lambda *a, **k: ())
    monkeypatch.setattr(dispatch, "render", lambda *a, **k: None)
    hints(monkeypatch, [("T1", ["seam T1-T2"])])
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}), encoding="utf-8")
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", plan]) == 0
    assert "review:" not in capsys.readouterr().out
    (sd / "fleet.json").write_text(json.dumps({"on": False, "workers": {}}), encoding="utf-8")
    write(repo, "src/a.py", "X = 2\n")
    assert commit_task.main(["T1", "--plan", plan, "--dispatch"]) == 0
    assert "review:" not in capsys.readouterr().out
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}), encoding="utf-8")

    def boom(sd, plan):
        raise OSError("x")
    hints(monkeypatch, boom)
    write(repo, "src/a.py", "X = 3\n")
    assert commit_task.main(["T1", "--plan", plan, "--dispatch"]) == 0
    cap = capsys.readouterr()
    assert "review:" not in cap.out and "warning: no review hints (x)" in cap.err

def test_commit_without_plan_uses_stable_plan(run_commit_task_b94, monkeypatch):
    repo, sd, plan = run_commit_task_b94
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(sd))
    (sd / "stable.json").write_text(json.dumps({"plan": "docs/plans/p.md"}), encoding="utf-8")
    assert not (sd / "plan.md").exists()
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1"]) == 0
    assert checkpoint_files(sd) == ["src/a.py"]


# ---- test_spawn_free (helpers only)
PLAN_spawn_free = FIXTURES / "run_plan" / "plan.md"

# ------------------------------------------------------------- multi-task commit_task
def make_repo_spawn_free(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git_spawn_free(repo, "init", "-q")
    git_spawn_free(repo, "config", "user.name", "Test")
    git_spawn_free(repo, "config", "user.email", "test@example.com")
    git_spawn_free(repo, "config", "commit.gpgsign", "false")
    shutil.copy(PLAN_spawn_free, repo / "plan.md")
    (repo / "README.md").write_text("base\n")
    git_spawn_free(repo, "add", "-A")
    git_spawn_free(repo, "commit", "-q", "-m", "base")
    return repo


# ---- test_commit_task_batch
# commit_task --dispatch keeps the run's batch setting (#128): the --batch flag, else the plan's experiment claim.
#
# In-process: `dispatch.run` and `dispatch.render` are replaced by recorders, so the tests see exactly the arguments
# commit_task passes; one end-to-end test runs the real dispatch with a claim of batch 1.
def claim(repo, plan_path, batch):
    f = repo / ".superlite" / "experiment.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps({"id": "128-batch", "plan": str(Path(plan_path).resolve()), "prime": "full", "batch": batch}),
                 encoding="utf-8")

class Calls(list):
    repo: Path

@pytest.fixture
def seen(tmp_path, monkeypatch):
    """A repo with T1's file written, cwd there, the real tools quiet; -> kwargs of each `dispatch.run` call."""
    repo = make_repo_spawn_free(tmp_path)
    write_spawn_free(repo, "src/a.py", "def parse(text):\n    return text.split()\n")
    monkeypatch.chdir(repo)
    for k in ("SUPERLITE_AUTOCOMMIT", "SUPERLITE_PROBE_RUN", "SUPERLITE_BASH"):
        monkeypatch.setenv(k, ENV_spawn_free[k])
    calls = Calls()

    def fake_run(*args, **kw):
        calls.append(kw)
        return ()

    monkeypatch.setattr(dispatch, "run", fake_run)
    monkeypatch.setattr(dispatch, "render", lambda *a, **k: None)
    calls.repo = repo
    return calls

def go_commit_task_batch(*extra):
    return commit_task.main(["T1", "--plan", "plan.md", "--dispatch", *extra])

def test_batch_flag_reaches_dispatch(seen):
    assert go_commit_task_batch("--batch", "1") == 0
    assert [c.get("batch") for c in seen] == [1]

def test_no_flag_no_claim_is_none(seen):
    assert go_commit_task_batch() == 0
    assert [c.get("batch") for c in seen] == [None]

def test_flag_beats_claim(seen):
    claim(seen.repo, seen.repo / "plan.md", 1)
    assert go_commit_task_batch("--batch", "2") == 0
    assert [c.get("batch") for c in seen] == [2]

def test_claim_for_other_plan_is_ignored(seen):
    claim(seen.repo, seen.repo / "other-plan.md", 1)
    assert go_commit_task_batch() == 0
    assert [c.get("batch") for c in seen] == [None]

def test_claim_for_this_plan_reaches_dispatch(seen):
    claim(seen.repo, seen.repo / "plan.md", 1)
    assert go_commit_task_batch() == 0
    assert [c.get("batch") for c in seen] == [1]

def test_dispatch_uses_experiment_batch(tmp_path):
    """Real tools: with a claim of batch 1 no `next:` line is a batch (`Tn,Tm`); without it the control run batches."""
    def next_lines(sub, with_claim):
        repo = make_repo_spawn_free(tmp_path / sub)
        write_spawn_free(repo, "src/a.py", "def parse(text):\n    return text.split()\n")
        write_spawn_free(repo, "src/b.py", "def lex(text):\n    return list(text)\n")
        if with_claim:
            claim(repo, repo / "plan.md", 1)
        r = run_spawn_free("commit_task", "T1", "T2", "--plan", "plan.md", "--dispatch", cwd=repo)
        assert r.returncode == 0, r.stdout + r.stderr
        out = r.stdout.splitlines()
        return [ln.split()[0] for ln in out[out.index("next:") + 1:] if ln.strip()]

    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    solo = next_lines("a", True)
    assert solo and all("," not in t for t in solo), solo
    assert sorted(solo) == ["T3", "T4", "T5"]
    assert any("," in t for t in next_lines("b", False))  # control: the same run without the claim batches

OWNED_PLAN = """# P

## 9. Implementation plan

### T2 · two · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/f.py`

### T3 · three · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/c.py`

### T4 · four · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/f.py`
"""

OWNED_NOTE = "left uncommitted (owned by T2, changed after its checkpoint; run commit_task T2): src/f.py"

def owned_repo(tmp_path, monkeypatch):
    repo = make_repo_spawn_free(tmp_path)
    write_spawn_free(repo, "owned.md", OWNED_PLAN)
    git_spawn_free(repo, "add", "-A")
    git_spawn_free(repo, "commit", "-q", "-m", "plan")
    monkeypatch.chdir(repo)
    for k in ("SUPERLITE_AUTOCOMMIT", "SUPERLITE_PROBE_RUN", "SUPERLITE_BASH"):
        monkeypatch.setenv(k, ENV_spawn_free[k])
    write_spawn_free(repo, "src/f.py", "F = 1\n")
    assert commit_task.main(["T2", "--plan", "owned.md"]) == 0
    write_spawn_free(repo, "src/f.py", "F = 2\n")
    write_spawn_free(repo, "src/c.py", "C = 1\n")
    return repo

def test_owned_note_skipped_when_later_call_task_commits(tmp_path, monkeypatch, capsys):
    repo = owned_repo(tmp_path, monkeypatch)
    capsys.readouterr()
    assert commit_task.main(["T3", "T4", "--plan", "owned.md"]) == 0
    cap = capsys.readouterr()
    assert "owned by" not in cap.err
    sha = cap.out.splitlines()[-1].split()[1]
    assert git_spawn_free(repo, "show", f"{sha}:src/f.py") == "F = 2"

def test_owned_note_kept_when_nobody_commits_it(tmp_path, monkeypatch, capsys):
    owned_repo(tmp_path, monkeypatch)
    capsys.readouterr()
    assert commit_task.main(["T3", "--plan", "owned.md"]) == 0
    assert capsys.readouterr().err.count(OWNED_NOTE) == 1


# ---- test_autocommit_hooks_709 (helpers only)
def hooks(repo, tmp_path, **scripts):
    """Write each hook (`pre_commit` -> pre-commit) into tmp_path/hooks and point core.hooksPath at it."""
    d = tmp_path / "hooks"
    d.mkdir(exist_ok=True)
    for name, body in scripts.items():
        p = d / name.replace("_", "-")
        p.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
        p.chmod(0o755)
    git_commit_claim_note_419(repo, "config", "core.hooksPath", str(d))
    return d


# ---- test_commit_task_checkpoint_unstage_1606_1625
# commit_task names its checkpoint on stderr (#1606) and a failed autocommit-on task leaves the index as it was (#1625).
NOTE_commit_task_checkpoint_unstage_1606_1625 = "checkpoint, not on the branch"

def commit_commit_task_checkpoint_unstage_1606_1625(repo, *tids, env=ENV_commit_claim_note_419):
    return run_commit_claim_note_419("commit_task", *tids, "--plan", "plan.md", cwd=repo, env=env)

def test_checkpoint_note_one_task(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    head = git_commit_claim_note_419(repo, "rev-parse", "HEAD")
    write(repo, "src/a.py", "A = 1\n")
    r = commit_commit_task_checkpoint_unstage_1606_1625(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    sha = r.stdout.strip()
    assert r.stdout == sha + "\n" and len(sha) >= 40
    notes = [ln for ln in r.stderr.splitlines() if NOTE_commit_task_checkpoint_unstage_1606_1625 in ln]
    assert notes == [f"T1: {NOTE_commit_task_checkpoint_unstage_1606_1625}: sl autocommit apply --plan plan.md"]
    assert git_commit_claim_note_419(repo, "rev-parse", "HEAD") == head

def test_checkpoint_note_once_per_call(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "src/b.py", "B = 1\n")
    r = commit_commit_task_checkpoint_unstage_1606_1625(repo, "T1", "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    lines = r.stdout.splitlines()
    assert [ln.split()[0] for ln in lines] == ["T1", "T2"] and all(len(ln.split()) == 2 for ln in lines)
    assert r.stderr.count(NOTE_commit_task_checkpoint_unstage_1606_1625) == 1
    assert f"T1 T2: {NOTE_commit_task_checkpoint_unstage_1606_1625}: sl autocommit apply --plan plan.md" in r.stderr.splitlines()

def test_checkpoint_note_on_reuse(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    sha = commit_commit_task_checkpoint_unstage_1606_1625(repo, "T1").stdout.strip()
    r = commit_commit_task_checkpoint_unstage_1606_1625(repo, "T1")
    assert r.stdout == f"T1: no change since its last checkpoint {sha}\n"
    assert f"T1: {NOTE_commit_task_checkpoint_unstage_1606_1625}: sl autocommit apply --plan plan.md" in r.stderr.splitlines()

def test_no_checkpoint_note_with_autocommit_on(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    r = commit_commit_task_checkpoint_unstage_1606_1625(repo, "T1", env=ENV_ON)
    assert r.returncode == 0, r.stdout + r.stderr
    assert NOTE_commit_task_checkpoint_unstage_1606_1625 not in r.stderr

def test_failed_hook_unstages_task_files(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    hooks(repo, tmp_path, pre_commit="exit 1")
    write(repo, "src/a.py", "A = 1\n")
    r = commit_commit_task_checkpoint_unstage_1606_1625(repo, "T1", env=ENV_ON)
    assert r.returncode == 1
    assert r.stdout.startswith("T1 FAILED: git commit failed")
    assert git_commit_claim_note_419(repo, "diff", "--cached", "--name-only") == ""
    assert (repo / "src/a.py").read_text(encoding="utf-8") == "A = 1\n"

def test_failed_hook_keeps_earlier_staged(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write(repo, "src/a.py", "A = 0\n")
    git_commit_claim_note_419(repo, "add", "-A")
    git_commit_claim_note_419(repo, "commit", "-q", "-m", "a")
    write(repo, "src/a.py", "A = 1\n")
    git_commit_claim_note_419(repo, "add", "src/a.py")
    entry = git_commit_claim_note_419(repo, "ls-files", "-s", "src/a.py")
    write(repo, "src/a.py", "A = 2\n")
    write(repo, "src/c.py", "C = 1\n")
    git_commit_claim_note_419(repo, "add", "src/c.py")
    hooks(repo, tmp_path, pre_commit="exit 1")
    r = commit_commit_task_checkpoint_unstage_1606_1625(repo, "T1", env=ENV_ON)
    assert r.returncode == 1, r.stdout + r.stderr
    assert git_commit_claim_note_419(repo, "ls-files", "-s", "src/a.py") == entry
    assert "src/c.py" in git_commit_claim_note_419(repo, "diff", "--cached", "--name-only").splitlines()
    assert (repo / "src/a.py").read_text(encoding="utf-8") == "A = 2\n"

def test_commit_after_failed_hook_takes_only_its_files(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    d = hooks(repo, tmp_path, pre_commit="exit 1")
    write(repo, "src/a.py", "A = 1\n")
    assert commit_commit_task_checkpoint_unstage_1606_1625(repo, "T1", env=ENV_ON).returncode == 1
    (d / "pre-commit").unlink()
    write(repo, "src/b.py", "B = 1\n")
    r = commit_commit_task_checkpoint_unstage_1606_1625(repo, "T2", env=ENV_ON)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git_commit_claim_note_419(repo, "show", "--name-only", "--format=", "HEAD").splitlines() == ["src/b.py"]
    assert "src/a.py" not in git_commit_claim_note_419(repo, "diff", "--cached", "--name-only")

def test_failed_add_of_new_files_dies_clean(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write(repo, "docs/a.txt", "A\n")
    (repo / "docs/a.txt").chmod(0)
    try:
        r = commit_commit_task_checkpoint_unstage_1606_1625(repo, "T4", env=ENV_ON)
    finally:
        (repo / "docs/a.txt").chmod(0o644)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Traceback" not in r.stderr and "IndexError" not in r.stderr, r.stderr[-900:]
    assert git_commit_claim_note_419(repo, "diff", "--cached", "--name-only") == ""


# ---- test_run_tests_plan_fallback (helpers only)
RUN_TESTS = "run_tests"

def git_run_tests_plan_fallback(tmp_path, *args):
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                   check=True, capture_output=True)

def setup_run_tests_plan_fallback(tmp_path):
    """Git repo, .superlite ignored, swift test command, plan in docs/plans/p.md owning src/a.c."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.c").write_text("a", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = make_plan(tmp_path / "docs" / "plans", [{"id": "T1", "owns": "src/a.c"}], name="p.md")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    cmd = f'{sys.executable} -c "print(\'{OUT}\')"'
    (sl / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd}), encoding="utf-8")
    git_run_tests_plan_fallback(tmp_path, "init", "-q")
    git_run_tests_plan_fallback(tmp_path, "add", "-A")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "init")
    return plan

def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


# ---- test_run_tests_paths_claims (helpers only)
def go_run_tests_paths_claims(cwd, *args):
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")

def two_tasks_run_tests_paths_claims(tmp_path):
    setup_run_tests_plan_fallback(tmp_path)
    (tmp_path / "src" / "b.txt").write_text("base", encoding="utf-8")
    git_run_tests_plan_fallback(tmp_path, "add", "-A")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "b")
    return make_plan(tmp_path / "docs" / "plans", [{"id": "T1", "owns": "src/a.txt"}, {"id": "T2", "owns": "src/b.txt"}], name="p.md")


# ---- test_commit_task_claims_1212_1214
# commit_task claims: a running task's claim waits (#1212), a spaced path is claimable (#1214), autocommit commits carry the stored trailers (#1218).
PLAN_commit_task_claims_1212_1214 = """# Plan

### T1 · one · Complexity 2 · Est. context 20k

**Owns:** `src/a.py`

### T2 · two · Complexity 2 · Est. context 20k

**Owns:** `src/b.py`
"""

SPACED = "a b/c.swift"

BUSY_NEXT = "next: commit_task T1 --plan plan.md once T1 reports DONE (a claim commits nothing; T1 is still running)"

IDLE_NEXT = "next: commit_task T1 --plan plan.md (a claim commits nothing; it records the ruling)"

def repo_with_commit_task_claims_1212_1214(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", PLAN_commit_task_claims_1212_1214)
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
    repo = repo_with_commit_task_claims_1212_1214(tmp_path)
    r = commit_commit_scope_batch(repo, "T1", "--claim", SPACED, "--ruling", "why")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "T1 claimed a b/c.swift" in r.stdout.splitlines()
    assert "- Ruling: T1 also commits `a b/c.swift` - why" in ledger_lines(repo)

def test_claimed_spaced_file_is_committed(tmp_path):
    repo = repo_with_commit_task_claims_1212_1214(tmp_path)
    assert commit_commit_scope_batch(repo, "T1", "--claim", SPACED, "--ruling", "why").returncode == 0
    write(repo, SPACED, "let c = 1\n")
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert SPACED in entries(repo)[-1]["files"]

def test_also_spaced_path_backticked(tmp_path):
    repo = repo_with_commit_task_claims_1212_1214(tmp_path)
    write(repo, SPACED, "let c = 1\n")
    r = commit_commit_scope_batch(repo, "T1", "--also", SPACED, "--ruling", "why")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "- Ruling: T1 also commits `a b/c.swift` - why" in ledger_lines(repo)

def test_also_hint_quotes_a_spaced_path(tmp_path):
    repo = repo_with_commit_task_claims_1212_1214(tmp_path)
    write(repo, "plan.md", PLAN_commit_task_claims_1212_1214.replace("`src/b.py`", "`src/b.py`, `a b/c.swift`"))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "owned")
    write(repo, "src/a.py", "A = 1\n")
    write(repo, SPACED, "let c = 1\n")
    write(repo, ".superlite/fleet/reports/W1.json", json.dumps({"label": "T1", "files": [SPACED]}))  # T1 reports T2's file
    r = commit_commit_scope_batch(repo, "T1")
    assert r.returncode != 0, r.stdout + r.stderr
    assert "commit_task T1 --also 'a b/c.swift' --ruling TEXT --plan plan.md" in r.stdout + r.stderr

def test_claim_two_tasks_hint_quotes_a_spaced_path(tmp_path):
    repo = repo_with_commit_task_claims_1212_1214(tmp_path)
    r = commit_commit_scope_batch(repo, "T1", "T2", "--claim", SPACED, "--ruling", "why")
    assert r.returncode != 0, r.stdout + r.stderr
    assert "commit_task T1 T2 --also 'a b/c.swift' --ruling TEXT" in r.stdout + r.stderr

def test_run_tests_also_spaced_backticked(tmp_path):
    plan = two_tasks_run_tests_paths_claims(tmp_path)
    (tmp_path / "a b.txt").write_text("s", encoding="utf-8")
    cp = go_run_tests_paths_claims(tmp_path, "--full", "--task", "T1", "--also", "a b.txt", "--ruling", "why", "--plan", str(plan))
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "- Ruling: T1 also commits `a b.txt` - why" in ledger_lines(tmp_path)

def test_claim_busy_task_waits(tmp_path):
    repo = repo_with_commit_task_claims_1212_1214(tmp_path)
    write_pool(repo, "T1")
    r = commit_commit_scope_batch(repo, "T1", "--claim", "src/b.py", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines()[-1] == BUSY_NEXT

def test_claim_busy_fleet_task_waits(tmp_path):
    repo = repo_with_commit_task_claims_1212_1214(tmp_path)
    write_fleet(repo / ".superlite", "implementer", "T1")
    r = commit_commit_scope_batch(repo, "T1", "--claim", "src/b.py", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines()[-1] == BUSY_NEXT

def test_claim_idle_task_keeps_line(tmp_path):
    repo = repo_with_commit_task_claims_1212_1214(tmp_path)
    write_pool(repo, "T2")
    r = commit_commit_scope_batch(repo, "T1", "--claim", "src/b.py", "--ruling", RULING_commit_scope_batch)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines()[-1] == IDLE_NEXT

@pytest.mark.parametrize("stored", [["Claude-Session: https://x/1"], []])
def test_autocommit_on_commit_carries_stored_trailers(tmp_path, stored):
    repo = repo_with_commit_task_claims_1212_1214(tmp_path)
    autocommit.set_trailers(stored, repo)
    write(repo, "src/a.py", "A = 1\n")
    r = commit_commit_scope_batch(repo, "T1", env=ENV)  # ENV: SUPERLITE_AUTOCOMMIT=1
    assert r.returncode == 0, r.stdout + r.stderr
    message = git(repo, "log", "-1", "--format=%B")  # git() strips the trailing newline
    assert message == "T1: one" + ("\n\nClaude-Session: https://x/1" if stored else "")


# ---- test_commit_task_config_roots_1387
# #1387: two skills with the same module name each import under their own pytest.ini folder.
def skill(repo, name, var, ini=True):
    base = f"config/skills/{name}"
    if ini:
        write(repo, f"{base}/pytest.ini", "[pytest]\n")
    write(repo, f"{base}/util.py", f"{var} = 1\n")
    write(repo, f"{base}/helper.py", f"from util import {var}\n")
    write(repo, f"{base}/tests/test_x.py", f"from helper import {var}\n")

def test_two_skills_same_module_name(tmp_path):
    owns = [f"config/skills/{n}/{f}" for n in "ab" for f in ("pytest.ini", "util.py", "helper.py", "tests/test_x.py")]
    repo = repo_with_commit_pix_v2(tmp_path, task(1, owns))
    skill(repo, "a", "A")
    skill(repo, "b", "B")
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr

def test_no_config_still_hints(tmp_path):
    owns = [f"config/skills/c/{f}" for f in ("util.py", "helper.py", "tests/test_x.py")]
    repo = repo_with_commit_pix_v2(tmp_path, task(1, owns))
    skill(repo, "c", "C", ini=False)
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode != 0
    assert "pythonpath" in r.stdout

def test_same_roots_import_a_module_once(tmp_path):
    files = ("pytest.ini", "models.py", "uses.py")
    repo = repo_with_commit_pix_v2(tmp_path, task(1, [f"config/skills/a/{f}" for f in files]))
    write(repo, "config/skills/a/pytest.ini", "[pytest]\n")
    write(repo, "config/skills/a/models.py",
          "import sys\nassert not hasattr(sys, '_reg_1387'), 'registered twice'\nsys._reg_1387 = 1\n")
    write(repo, "config/skills/a/uses.py", "import models\n")
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr

def test_package_tests_folder_with_conftest_keeps_relative_import(tmp_path):
    files = ("__init__.py", "conftest.py", "helpers.py", "fakes.py")
    repo = repo_with_commit_pix_v2(tmp_path, task(1, [f"config/skills/a/tests/{f}" for f in files]))
    for f in ("__init__.py", "conftest.py"):
        write(repo, f"config/skills/a/tests/{f}", "")
    write(repo, "config/skills/a/tests/helpers.py", "x = 1\n")
    write(repo, "config/skills/a/tests/fakes.py", "from .helpers import x\n")
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr


# ---- test_commit_task_fix_1605
# commit_task --fix: a fixer's checkpoint carries its finding ids and a fix subject (#1605).
@pytest.fixture
def checkpoint_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")  # the default mode: hidden checkpoints, the tree and HEAD left alone
    monkeypatch.setenv("SUPERLITE_PROBE_RUN", str(tmp_path / "no_probe.py"))

PROBLEM = "a breaks on empty input"

def ledger_commit_task_fix_1605(repo, *rows):
    write(repo, ".superlite/findings.jsonl", "".join(json.dumps(r) + "\n" for r in rows))

def row(fid="F-T1-1", problem=PROBLEM, state="routed"):
    return {"id": fid, "problem": problem, "state": state}

def fix_repo(tmp_path, rows=True):
    repo = repo_with_commit_task_claims_1212_1214(tmp_path)
    if rows:
        ledger_commit_task_fix_1605(repo, row())
    write(repo, "src/a.py", "A = 1\n")
    return repo

@pytest.mark.usefixtures("checkpoint_mode")
def test_fix_mark_examples(tmp_path):
    sd = tmp_path / "sd"
    sd.mkdir()
    assert commit_task.fix_mark(sd, ["F-T1-1", "F-T1-2"]) == autocommit.FixMark(("F-T1-1", "F-T1-2"), "")
    (sd / "findings.jsonl").write_text(json.dumps(row(problem="old")) + "\n" + json.dumps(row()) + "\n")
    assert commit_task.fix_mark(sd, ["F-T1-1"]) == autocommit.FixMark(("F-T1-1",), PROBLEM)

@pytest.mark.usefixtures("checkpoint_mode")
def test_fix_checkpoint_carries_mark_and_subject(tmp_path):
    repo = fix_repo(tmp_path)
    r = commit_commit_scope_batch(repo, "T1", "--fix", "F-T1-1")
    assert r.returncode == 0, r.stdout + r.stderr
    e = entries(repo)[-1]
    assert e["fix"] == {"ids": ["F-T1-1"], "summary": PROBLEM}
    assert e["title"] == f"T1: fix: {PROBLEM}"

@pytest.mark.usefixtures("checkpoint_mode")
def test_fix_without_ledger_row_uses_ids(tmp_path):
    repo = fix_repo(tmp_path, rows=False)
    assert commit_commit_scope_batch(repo, "T1", "--fix", "F-T1-1").returncode == 0
    assert entries(repo)[-1]["title"] == "T1: fix: F-T1-1"

@pytest.mark.usefixtures("checkpoint_mode")
@pytest.mark.parametrize("args", [("--fix", "F-T1-1,F-T1-2"), ("--fix", "F-T1-1", "--fix", "F-T1-2")])
def test_fix_forms_agree(tmp_path, args):
    repo = fix_repo(tmp_path)
    assert commit_commit_scope_batch(repo, "T1", *args).returncode == 0
    assert entries(repo)[-1]["fix"]["ids"] == ["F-T1-1", "F-T1-2"]

@pytest.mark.usefixtures("checkpoint_mode")
def test_fix_accepts_coordinator_id(tmp_path):
    repo = fix_repo(tmp_path)
    assert commit_commit_scope_batch(repo, "T1", "--fix", "F-C-1").returncode == 0
    assert entries(repo)[-1]["fix"]["ids"] == ["F-C-1"]

@pytest.mark.usefixtures("checkpoint_mode")
def test_fix_refuses_two_tasks(tmp_path):
    repo = fix_repo(tmp_path)
    write(repo, "src/b.py", "B = 1\n")
    r = commit_commit_scope_batch(repo, "T1", "T2", "--fix", "F-T1-1")
    assert r.returncode == 2, r.stdout + r.stderr
    assert not (repo / ".superlite" / "checkpoints.json").exists()

@pytest.mark.usefixtures("checkpoint_mode")
def test_fix_refuses_bad_id(tmp_path):
    repo = fix_repo(tmp_path)
    r = commit_commit_scope_batch(repo, "T1", "--fix", "T1")
    assert r.returncode == 2 and "F-T3-1" in r.stderr

@pytest.mark.usefixtures("checkpoint_mode")
@pytest.mark.parametrize("bad", ["F-typo-1", "F-t1-1", "F-T1-x", "F-1-1", "F-TTTT1-1"])
def test_fix_refuses_malformed_task_part(tmp_path, bad):
    repo = fix_repo(tmp_path)
    r = commit_commit_scope_batch(repo, "T1", "--fix", bad)
    assert r.returncode == 2 and "F-T3-1" in r.stderr, r.stdout + r.stderr
    assert not (repo / ".superlite" / "checkpoints.json").exists()

@pytest.mark.usefixtures("checkpoint_mode")
@pytest.mark.parametrize("fid", ["F-T1-1", "F-C-12", "F-AB3-2", "F-ABC10-1", "F-T4b-3"])
def test_fix_accepts_task_id_forms(fid):
    assert commit_task.fix_ids([fid]) == [fid]

@pytest.mark.usefixtures("checkpoint_mode")
def test_fix_and_claim_refused(tmp_path):
    repo = fix_repo(tmp_path)
    r = commit_commit_scope_batch(repo, "T1", "--fix", "F-T1-1", "--claim", "x.py", "--ruling", "r")
    assert r.returncode == 2, r.stdout + r.stderr

@pytest.mark.usefixtures("checkpoint_mode")
def test_fix_autocommit_on_subject(tmp_path):
    repo = fix_repo(tmp_path)
    r = commit_commit_scope_batch(repo, "T1", "--fix", "F-T1-1", env=ENV)  # ENV: SUPERLITE_AUTOCOMMIT=1
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "log", "-1", "--format=%s") == f"T1: fix: {PROBLEM}"

@pytest.mark.usefixtures("checkpoint_mode")
def test_routed_brief_commit_line_runs(tmp_path):
    repo = repo_with_commit_task_claims_1212_1214(tmp_path)
    sd = repo / ".superlite"
    write(repo, "src/a.py", "TOTAL = sum([1, 2, 3, 4])\n")
    rp = sd / "fleet" / "reports" / "FR1.json"
    rp.parent.mkdir(parents=True, exist_ok=True)
    item = {"file": "src/a.py", "line": 1, "problem": PROBLEM, "fix": "guard it", "tier": 1, "quote": "TOTAL = sum([1, 2, 3, 4])"}
    rp.write_text(json.dumps({"id": "W4", "label": "FR1", "status": "CHANGES_REQUESTED", "findings": [item], "valid": True}))
    lines = findings.route(sd, repo / "plan.md", [str(rp)], "/sl/sl")
    assert lines, lines
    brief = next((sd / "briefs").glob("fix-F-T1-1.md")).read_text()
    cmd = next(ln for ln in brief.splitlines() if ln.startswith("Commit: `"))[len("Commit: `"):-1]
    argv = shlex.split(cmd.replace("/sl/sl", str(SCRIPTS / "sl"), 1))
    import subprocess
    r = subprocess.run(argv, cwd=repo, capture_output=True, text=True, env={**ENV, "SUPERLITE_AUTOCOMMIT": "0"})
    assert r.returncode == 0, r.stdout + r.stderr
    e = entries(repo)[-1]
    assert e["fix"]["ids"] == ["F-T1-1"] and e["fix"]["summary"] == PROBLEM

@pytest.mark.usefixtures("checkpoint_mode")
def test_remote_recheckpoint_passes_fix(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": "A = 2\n"})
    fixer(env, start, snap, BRIEF + "Commit: `sl commit_task T1 --fix F-T1-1 --plan .superlite`\n")
    out = frc.collect(env.sd, "W2", done())
    assert out["concerns"] == []
    assert remote_entries(env)[-1]["fix"]["ids"] == ["F-T1-1"]

@pytest.mark.usefixtures("checkpoint_mode")
def test_remote_recheckpoint_without_fix_has_no_mark(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": "A = 2\n"})
    fixer(env, start, snap)
    frc.collect(env.sd, "W2", done())
    assert "fix" not in remote_entries(env)[-1]

@pytest.mark.usefixtures("checkpoint_mode")
def test_remote_recheckpoint_reads_fix_only_from_commit_line(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": "A = 2\n"})
    brief = BRIEF.replace("fix it", "do not run `sl commit_task T1 --fix F-T1-8 --plan x` here")
    fixer(env, start, snap, brief + "Commit: `sl commit_task T1 --fix F-T1-9 --plan .superlite`\n")
    out = frc.collect(env.sd, "W2", done())
    assert out["concerns"] == []
    assert remote_entries(env)[-1]["fix"]["ids"] == ["F-T1-9"]


# ---- test_commit_task_import_839
# #839: the import check skips __main__.py and reports a blocking import as a timeout, not a crash.
CLI = "import argparse\n\n\ndef main():\n    argparse.ArgumentParser().parse_args()\n    return 0\n"

MAIN = "import sys\n\nfrom tool.cli import main\n\nsys.exit(main())\n"

BLOCK = "import time\n\n_ = time.sleep(60)\n"

FAST = {"SUPERLITE_IMPORT_TIMEOUT": "2"}

TIMEOUT = 'TimeoutExpired: import did not finish in 2 s (top-level code that blocks: move it under if __name__ == "__main__":)'

def test_main_files_are_no_modules():
    assert not commit_task.is_module("tool/__main__.py")
    assert not commit_task.is_module("src/pkg/__main__.py")
    assert not commit_task.is_module("__main__.py")
    assert commit_task.is_module("tool/cli.py")
    assert commit_task.is_module("tool/main.py")

def test_package_with_unguarded_main_commits(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["tool/__init__.py", "tool/cli.py", "tool/__main__.py"]))
    write(repo, "tool/__init__.py", "")
    write(repo, "tool/cli.py", CLI)
    write(repo, "tool/__main__.py", MAIN)
    r = commit_run_scripts(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stderr.count("import check skipped (__main__ runs the program): tool/__main__.py") == 1
    assert "SystemExit" not in r.stdout + r.stderr

def test_main_with_a_syntax_error_still_blocks(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["tool/__init__.py", "tool/__main__.py"]))
    write(repo, "tool/__init__.py", "")
    write(repo, "tool/__main__.py", "def main(:\n")
    r = commit_run_scripts(repo, "T1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "syntax tool/__main__.py:1" in r.stdout

def test_import_timeout_reads_the_env(monkeypatch):
    monkeypatch.delenv("SUPERLITE_IMPORT_TIMEOUT", raising=False)
    assert commit_task.import_timeout() == 120
    for bad in ("", "abc", "0", "-5"):
        monkeypatch.setenv("SUPERLITE_IMPORT_TIMEOUT", bad)
        assert commit_task.import_timeout() == 120
    monkeypatch.setenv("SUPERLITE_IMPORT_TIMEOUT", "2.5")
    assert commit_task.import_timeout() == 2.5

def test_blocking_import_names_the_file_that_blocked(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_IMPORT_TIMEOUT", "3")
    write(tmp_path, "ok.py", "X = 1\n")
    write(tmp_path, "slow.py", BLOCK)
    write(tmp_path, "later.py", "Y = 2\n")
    errs = commit_task.import_errors(["ok.py", "slow.py", "later.py"], [], root=tmp_path)
    assert errs == [("slow.py", 0, TIMEOUT.replace("in 2 s", "in 3 s"))]

def test_blocking_import_fails_like_an_import_error(tmp_path):
    (tmp_path / "slow").mkdir()
    (tmp_path / "broken").mkdir()
    slow = repo_with_commit_pix_v2(tmp_path / "slow", task(1, ["tools/slow.py"]))
    write(slow, "tools/slow.py", BLOCK)
    broken = repo_with_commit_pix_v2(tmp_path / "broken", task(1, ["tools/bad.py"]))
    write(broken, "tools/bad.py", "import module_that_does_not_exist_xyz\n")
    want = commit_run_scripts(broken, "T1").returncode
    r = commit_run_scripts(slow, "T1", env=FAST)
    assert want == 1
    assert r.returncode == want, r.stdout + r.stderr
    assert f"import tools/slow.py:0 {TIMEOUT}" in r.stdout
    assert "T1 FAILED: import tools/slow.py:0 TimeoutExpired" in r.stdout
    assert "Traceback" not in r.stderr

def test_fixture_main_prints_only_the_fixture_note(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["tests/fixtures/__main__.py"]))
    write(repo, "tests/fixtures/__main__.py", MAIN)
    r = commit_run_scripts(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "import check skipped (fixture): tests/fixtures/__main__.py" in r.stderr
    assert "__main__ runs the program" not in r.stderr

def test_import_timeout_rejects_inf_and_nan_and_the_marker_has_one_source(monkeypatch):
    for bad in ("inf", "nan", "1e999"):
        monkeypatch.setenv("SUPERLITE_IMPORT_TIMEOUT", bad)
        assert commit_task.import_timeout() == commit_task.IMPORT_TIMEOUT == 120
    assert commit_task.IMPORT_MARK == "@import-check "
    assert commit_task.IMPORT_MARK in commit_task.IMPORT_DRIVER
    assert "@IMPORT_MARK@" not in commit_task.IMPORT_DRIVER


# ---- test_commit_task_import_env_1068
# #1068: commit_task's import check: a missing declared dependency is an environment gap, a uv environment
# that never starts the check is one too, and a standalone script's top-level code never runs.
GAP = "; environment gap, not blocking)"

SKIP = "script: top-level code runs the program"

@pytest.fixture
def _no_virtual_env(monkeypatch):
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)

def uv_cmd(root):
    return ["/opt/bin/uv", "run", "--frozen", "--project", str(root), "python"]

@pytest.mark.usefixtures("_no_virtual_env")
@NEW_PY
@pytest.mark.parametrize("pyproject,module", [
    ('[project]\ndependencies = ["fastapi_absent_xyz>=0.100"]\n', "fastapi_absent_xyz"),
    ('[project]\ndependencies = ["Pydantic-Settings-Absent-Xyz[dotenv]>=2"]\n', "pydantic_settings_absent_xyz"),
    ('[tool.poetry.dependencies]\npython = "^3.11"\ntyper_absent_xyz = "^0.9"\n', "typer_absent_xyz"),
])
def test_missing_declared_dependency_is_an_environment_gap(tmp_path, pyproject, module):
    write(tmp_path, "pyproject.toml", pyproject)
    write(tmp_path, "app/api.py", f"import os\nimport {module}\n")
    notes = []
    assert commit_task.import_errors(["app/api.py"], [], root=tmp_path, notes=notes) == []
    assert len(notes) == 1
    kind, f, line, msg = notes[0]
    assert (kind, f, line) == ("env", "app/api.py", 2)
    assert msg.startswith(f"ModuleNotFoundError: No module named '{module}' (declared dependency not installed under ")
    assert msg.endswith(GAP)

@pytest.mark.usefixtures("_no_virtual_env")
@NEW_PY
def test_undeclared_missing_module_still_blocks(tmp_path):
    write(tmp_path, "pyproject.toml", '[project]\ndependencies = ["fastapi_absent_xyz"]\n')
    write(tmp_path, "app/api.py", "import fastapi_absent_xyz_typo\n")
    notes = []
    errs = commit_task.import_errors(["app/api.py"], [], root=tmp_path, notes=notes)
    assert errs == [("app/api.py", 1, "ModuleNotFoundError: No module named 'fastapi_absent_xyz_typo'")]
    assert notes == []

@pytest.mark.usefixtures("_no_virtual_env")
@NEW_PY
def test_missing_submodule_of_a_declared_package_still_blocks(tmp_path):
    write(tmp_path, "pyproject.toml", '[project]\ndependencies = ["libx"]\n')
    write(tmp_path, "libx/__init__.py", "")
    write(tmp_path, "app/api.py", "import libx.nothere\n")
    notes = []
    errs = commit_task.import_errors(["app/api.py"], [], root=tmp_path, notes=notes)
    assert len(errs) == 1 and errs[0][:2] == ("app/api.py", 1)
    assert errs[0][2].startswith("ModuleNotFoundError: No module named 'libx.nothere'")
    assert notes == []

SCRIPT_SRC = {
    "argv": "import sys\nN = int(sys.argv[1])\n",
    "from_argv": "from sys import argv\nN = argv[1]\n",
    "argparse": "import argparse\nparser = argparse.ArgumentParser()\nargs = parser.parse_args()\n",
    "known_args": "import argparse\nargs, rest = argparse.ArgumentParser().parse_known_args()\n",
    "sys_exit": "import sys\ndef main():\n    return 0\nsys.exit(main())\n",
    "exit_builtin": "print('hi')\nexit(0)\n",
    "raise": "def main():\n    return 0\nraise SystemExit(main())\n",
    "nested": "import sys\ntry:\n    if len(sys.argv) > 1:\n        pass\nexcept Exception:\n    pass\n",
    "class_body": "import sys\nclass Cfg:\n    ARGS = sys.argv[1:]\n",
    "else_of_main_guard": "import sys\nif __name__ == '__main__':\n    pass\nelse:\n    sys.exit(2)\n",
}

MODULE_SRC = {
    "guarded": "import sys\ndef main():\n    return sys.argv[1:]\nif __name__ == '__main__':\n    sys.exit(main())\n",
    "reversed_guard": "import sys\nif '__main__' == __name__:\n    N = int(sys.argv[1])\n",
    "function": "import argparse\ndef cli(argv=None):\n    return argparse.ArgumentParser().parse_args(argv)\n",
    "async_function": "import sys\nasync def run():\n    sys.exit(1)\n",
    "method": "import sys\nclass C:\n    def run(self):\n        sys.exit(1)\n",
    "lambda": "import sys\nARGS = lambda: sys.argv\n",
    "other_attr": "import os\nHOME = os.environ.get('HOME')\n",
}

@pytest.mark.usefixtures("_no_virtual_env")
@pytest.mark.parametrize("name", sorted(SCRIPT_SRC))
def test_runs_on_import_finds_script_top_level_code(tmp_path, name):
    write(tmp_path, "scripts/s.py", SCRIPT_SRC[name])
    assert commit_task.runs_on_import(tmp_path / "scripts" / "s.py") is True

@pytest.mark.usefixtures("_no_virtual_env")
@pytest.mark.parametrize("name", sorted(MODULE_SRC))
def test_runs_on_import_leaves_guarded_code_alone(tmp_path, name):
    write(tmp_path, "scripts/m.py", MODULE_SRC[name])
    assert commit_task.runs_on_import(tmp_path / "scripts" / "m.py") is False

@pytest.mark.usefixtures("_no_virtual_env")
def test_runs_on_import_is_false_for_unparsable_or_missing_files(tmp_path):
    write(tmp_path, "bad.py", "def (:\n")
    assert commit_task.runs_on_import(tmp_path / "bad.py") is False
    assert commit_task.runs_on_import(tmp_path / "gone.py") is False

@pytest.mark.usefixtures("_no_virtual_env")
def test_script_is_never_imported(tmp_path):
    write(tmp_path, "scripts/bump.py", 'from pathlib import Path\nPath(__file__).with_name("ran.txt").write_text("x")\n'
          "import sys\nN = int(sys.argv[1])\n")
    write(tmp_path, "scripts/helper.py", "import sys\ndef args():\n    return sys.argv[1:]\n")
    notes = []
    assert commit_task.import_errors(["scripts/bump.py", "scripts/helper.py"], [], root=tmp_path, notes=notes) == []
    assert notes == [("skip", "scripts/bump.py", 0, SKIP)]
    assert not (tmp_path / "scripts" / "ran.txt").exists()

@pytest.mark.usefixtures("_no_virtual_env")
def test_unnamed_script_keeps_the_no_module_name_note(tmp_path):
    write(tmp_path, "tools-x/run.py", "import sys\nsys.exit(int(sys.argv[1]))\n")
    notes = []
    assert commit_task.import_errors(["tools-x/run.py"], [], root=tmp_path, notes=notes) == []
    assert notes == [("skip", "tools-x/run.py", 0, "no module name")]

@pytest.mark.usefixtures("_no_virtual_env")
def test_script_inside_a_package_is_skipped(tmp_path):
    write(tmp_path, "tools-x/pkg/__init__.py", "")
    write(tmp_path, "tools-x/pkg/cli.py", "import sys\nN = int(sys.argv[1])\n")
    notes = []
    assert commit_task.import_errors(["tools-x/pkg/cli.py"], [], root=tmp_path, notes=notes) == []
    assert notes == [("skip", "tools-x/pkg/cli.py", 0, SKIP)]

@pytest.mark.usefixtures("_no_virtual_env")
def test_uv_command_runs_the_check(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(_pyrun, "project_env", lambda root: (uv_cmd(root), ""))

    def fake_run(cmd, *a, **k):
        seen["cmd"], seen["env"] = cmd, k.get("env") or {}
        return subprocess.CompletedProcess(cmd, 0, "@import-check app/a.py\n[]\n", "")
    monkeypatch.setattr(commit_task.subprocess, "run", fake_run)
    assert commit_task.import_errors(["app/a.py"], ["src"], root=tmp_path) == []
    assert seen["cmd"][:9] == [*uv_cmd(tmp_path), "-I", "-c", commit_task.IMPORT_DRIVER]
    assert seen["cmd"][9:] == [str(tmp_path), json.dumps(["src"]), "app/a.py"]
    assert json.loads(seen["env"]["SUPERLITE_IMPORT_SCRIPTS"]) == []

@pytest.mark.usefixtures("_no_virtual_env")
def test_uv_environment_that_never_starts_is_a_gap(tmp_path, monkeypatch):
    monkeypatch.setattr(_pyrun, "project_env", lambda root: (uv_cmd(root), ""))

    def slow(cmd, *a, **k):
        raise subprocess.TimeoutExpired(cmd, k.get("timeout"), output="", stderr="Resolved 40 packages")
    monkeypatch.setattr(commit_task.subprocess, "run", slow)
    monkeypatch.setenv("SUPERLITE_IMPORT_TIMEOUT", "7")
    notes = []
    assert commit_task.import_errors(["app/a.py", "app/b.py"], [], root=tmp_path, notes=notes) == []
    assert [n[:3] for n in notes] == [("env", "app/a.py", 0), ("env", "app/b.py", 0)]
    assert notes[0][3] == (f"import check not run under {' '.join(uv_cmd(tmp_path))}: "
                           "the environment did not start in 7 s (environment gap, not blocking)")

@pytest.mark.usefixtures("_no_virtual_env")
def test_uv_environment_that_fails_to_build_is_a_gap(tmp_path, monkeypatch):
    monkeypatch.setattr(_pyrun, "project_env", lambda root: (uv_cmd(root), ""))
    monkeypatch.setattr(commit_task.subprocess, "run", lambda cmd, *a, **k: subprocess.CompletedProcess(
        cmd, 2, "", "error: Failed to fetch: `https://pypi.org/simple/fastapi/`\n"))
    notes = []
    assert commit_task.import_errors(["app/a.py"], [], root=tmp_path, notes=notes) == []
    assert notes == [("env", "app/a.py", 0, f"import check not run under {' '.join(uv_cmd(tmp_path))}: "
                      "error: Failed to fetch: `https://pypi.org/simple/fastapi/` (environment gap, not blocking)")]

@pytest.mark.usefixtures("_no_virtual_env")
def test_uv_check_that_started_and_blocked_still_names_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(_pyrun, "project_env", lambda root: (uv_cmd(root), ""))

    def slow(cmd, *a, **k):
        raise subprocess.TimeoutExpired(cmd, 7, output="@import-check app/a.py\n@import-check app/b.py\n", stderr="")
    monkeypatch.setattr(commit_task.subprocess, "run", slow)
    monkeypatch.setenv("SUPERLITE_IMPORT_TIMEOUT", "7")
    notes = []
    errs = commit_task.import_errors(["app/a.py", "app/b.py"], [], root=tmp_path, notes=notes)
    assert [e[:2] for e in errs] == [("app/b.py", 0)]
    assert errs[0][2].startswith("TimeoutExpired: import did not finish in 7 s")
    assert notes == []

@pytest.mark.usefixtures("_no_virtual_env")
def test_interpreter_crash_without_uv_still_blocks(tmp_path, monkeypatch):
    monkeypatch.setattr(_pyrun, "project_env", lambda root: (["/x/venv/bin/python"], ""))
    monkeypatch.setattr(commit_task.subprocess, "run", lambda cmd, *a, **k: subprocess.CompletedProcess(cmd, 1, "", "boom"))
    notes = []
    errs = commit_task.import_errors(["app/a.py"], [], root=tmp_path, notes=notes)
    assert errs == [("app/a.py", 0, "import check crashed under /x/venv/bin/python: boom")]
    assert notes == []

@pytest.mark.usefixtures("_no_virtual_env")
@NEW_PY
def test_commit_goes_through_an_environment_gap_and_skips_a_script(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["app/api.py", "scripts/bump.py"]))
    write(repo, "pyproject.toml", '[project]\ndependencies = ["fastapi_absent_xyz"]\n')
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "pyproject")
    write(repo, "app/api.py", "import fastapi_absent_xyz\n")
    write(repo, "scripts/bump.py", "import sys\nN = int(sys.argv[1])\n")
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stderr.count(f"import check skipped ({SKIP}): scripts/bump.py") == 1
    head = ("import warning app/api.py:1 ModuleNotFoundError: No module named 'fastapi_absent_xyz' "
            "(declared dependency not installed under ")
    warn = [ln for ln in r.stderr.splitlines() if ln.startswith(head)]
    assert len(warn) == 1 and warn[0].endswith(GAP)
    log = repo / ".superlite" / "incidents.jsonl"
    assert "fastapi_absent_xyz" not in (log.read_text(encoding="utf-8") if log.exists() else "")

WHERE_LIB = "packages/lib/src"

FAKE_UV = r'''
import os
import sys

args = sys.argv[1:]
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "uv-args.txt"), "w") as f:
    f.write("\n".join(args))
i = args.index("python")
os.execv(sys.executable, [sys.executable, *args[i + 1:]])
'''

def editable_main(tmp_path):
    """A main checkout whose real .venv holds an editable-install .pth naming main's packages/lib/src, and a worktree nested in it."""
    main = tmp_path.resolve() / "main"
    write(main, f"{WHERE_LIB}/where1140/__init__.py", "WHERE = 'main'\n")
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(main / ".venv")], check=True, capture_output=True)
    site = next((main / ".venv" / "lib").glob("python3*/site-packages"))
    (site / "where1140.pth").write_text(str(main / WHERE_LIB) + "\n")
    gitdir = main / ".git" / "worktrees" / "wt"
    gitdir.mkdir(parents=True)
    (gitdir / "commondir").write_text("../..\n")
    wt = main / ".claude" / "worktrees" / "wt"
    wt.mkdir(parents=True)
    (wt / ".git").write_text(f"gitdir: {gitdir}\n")
    write(wt, f"{WHERE_LIB}/where1140/__init__.py", "WHERE = 'tree'\n")
    write(wt, f"{WHERE_LIB}/where1140/only_tree.py", "from where1140 import WHERE\n\nassert WHERE == 'tree', WHERE\n")
    return main, wt

def fake_uv(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "fake_uv.py").write_text(FAKE_UV)
    uv = bindir / "uv"
    uv.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{bindir / "fake_uv.py"}" "$@"\n')
    uv.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    return bindir / "uv-args.txt"

@pytest.mark.usefixtures("_no_virtual_env")
@pytest.mark.skipif(os.name == "nt", reason="posix sh script and venv layout")
def test_import_check_in_a_nested_worktree_imports_the_worktree_code(tmp_path, monkeypatch):
    main, wt = editable_main(tmp_path)
    write(wt, "uv.lock", "")
    write(wt, "pyproject.toml", "[project]\nname = 'where1140'\n")
    args = fake_uv(tmp_path, monkeypatch)
    notes = []
    errs = commit_task.import_errors([f"{WHERE_LIB}/where1140/only_tree.py"], [WHERE_LIB], root=wt, notes=notes)
    assert errs == []
    assert notes == [("venv", "", 0, f"{main / '.venv'} is the main checkout's environment, outside {wt}; "
                      f"running the import check in {wt}'s own environment: uv run --frozen --project {wt} (#1140)")]
    assert args.read_text().splitlines()[:5] == ["run", "--frozen", "--project", str(wt), "python"]

@pytest.mark.usefixtures("_no_virtual_env")
@pytest.mark.skipif(os.name == "nt", reason="posix venv layout")
def test_import_check_without_uv_lock_names_the_main_env(tmp_path, monkeypatch):
    main, wt = editable_main(tmp_path)
    notes = []
    errs = commit_task.import_errors([f"{WHERE_LIB}/where1140/only_tree.py"], [WHERE_LIB], root=wt, notes=notes)
    assert [e[:2] for e in errs] == [(f"{WHERE_LIB}/where1140/only_tree.py", 0)]
    assert notes[0] == ("venv", "", 0, f"{main / '.venv'} is the main checkout's environment, outside {wt}, and {wt} has no uv.lock "
                        f"for an environment of its own; the import check may import that folder's package, not {wt}'s (#1140)")

@pytest.mark.usefixtures("_no_virtual_env")
@pytest.mark.skipif(os.name == "nt", reason="posix symlink")
def test_commit_in_a_linked_worktree_prints_the_venv_note(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["app/a.py"]))
    py = repo / ".venv" / "bin" / "python"
    py.parent.mkdir(parents=True)
    py.symlink_to(sys.executable)
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", str(wt))
    write(wt, "app/a.py", "X = 1\n")
    r = commit_commit_pix_v2(wt, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    head = f"import check: {repo.resolve() / '.venv'} is the main checkout's environment, outside {wt.resolve()}, and {wt.resolve()} has no uv.lock"
    assert sum(ln.startswith(head) for ln in r.stderr.splitlines()) == 1, r.stderr


# ---- test_commit_task_pythonpath_712
# #712: the import check names the pythonpath fix and skips fixture scripts.
FIX_commit_task_pythonpath_712 = 'add "pythonpath": ["tools"] to .superlite/test-cmd.json'

ERR = "ModuleNotFoundError: No module named 'pkg'"

def pkg(root):
    write(root, "tools/pkg/__init__.py", "")
    write(root, "tools/pkg/b.py", "Y = 1\n")
    write(root, "tools/pkg/a.py", "from pkg import b\nX = b.Y\n")

def test_import_error_names_the_fix(tmp_path):
    pkg(tmp_path)
    assert commit_task.import_errors(["tools/pkg/a.py"], [], root=tmp_path) == [("tools/pkg/a.py", 1, f"{ERR}; {FIX_commit_task_pythonpath_712}")]

def test_configured_root_imports(tmp_path):
    pkg(tmp_path)
    assert commit_task.import_errors(["tools/pkg/a.py"], ["tools"], root=tmp_path) == []

def test_module_nowhere_in_the_repo_has_no_fix(tmp_path):
    write(tmp_path, "tools/x.py", "import module_that_does_not_exist_xyz\n")
    assert commit_task.import_errors(["tools/x.py"], [], root=tmp_path) == [
        ("tools/x.py", 1, "ModuleNotFoundError: No module named 'module_that_does_not_exist_xyz'")]

def test_fixture_files_are_no_modules():
    assert commit_task.is_fixture("tests/fixtures/opens_a_file.py")
    assert not commit_task.is_module("tests/fixtures/opens_a_file.py")
    assert not commit_task.is_module("fixtures/x.py")
    assert not commit_task.is_fixture("tools/fixtures_util.py")
    assert commit_task.is_module("tools/fixtures_util.py")
    assert commit_task.is_module("tools/pkg/a.py")

def test_import_and_failed_lines_name_the_fix(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["tools/pkg/__init__.py", "tools/pkg/a.py", "tools/pkg/b.py"]))
    pkg(repo)
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode != 0
    assert f"import tools/pkg/a.py:1 {ERR}; {FIX_commit_task_pythonpath_712}" in r.stdout
    assert FIX_commit_task_pythonpath_712 in r.stdout.split("T1 FAILED: ", 1)[1]

def test_fixture_script_does_not_block(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["tests/fixtures/opens_a_file.py", "tools/ok.py"]))
    write(repo, "tests/fixtures/opens_a_file.py", "open('data/missing.txt').read()\n")
    write(repo, "tools/ok.py", "X = 1\n")
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stderr.count("import check skipped (fixture): tests/fixtures/opens_a_file.py") == 1


# ---- test_commit_task_render_edits
# commit_task refuses while render-check edits are applied (B118 follow-up).
PLAN_commit_task_render_edits = """# P

## 9. Implementation plan

### T1 · one · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/a.py`
"""

@pytest.fixture
def run_commit_task_render_edits(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write(repo, "docs/plans/p.md", PLAN_commit_task_render_edits)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "plan")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: None)
    (repo / ".superlite").mkdir(exist_ok=True)
    write(repo, "src/a.py", "X = 1\n")
    return repo, str(repo / "docs/plans/p.md")

def record(repo, files):
    (repo / ".superlite" / "render-edits.json").write_text(json.dumps({"files": files}), encoding="utf-8")

def test_commit_task_refuses_applied_render_edit(run_commit_task_render_edits, capsys):
    repo, plan = run_commit_task_render_edits
    record(repo, {"app/View.swift": {"t": 1}})
    before = git(repo, "for-each-ref")
    assert commit_task.main(["T1", "--plan", plan]) == 2
    got = capsys.readouterr()
    assert "BLOCKED: render edits still applied: app/View.swift; run sl render_edit restore first" in got.out + got.err
    ledger = repo / ".superlite" / "progress.md"
    assert not ledger.exists() or "commit" not in ledger.read_text(encoding="utf-8")
    assert git(repo, "for-each-ref") == before

def test_commit_task_runs_without_render_edits(run_commit_task_render_edits):
    repo, plan = run_commit_task_render_edits
    record(repo, {})
    assert commit_task.main(["T1", "--plan", plan]) == 0

def test_claim_still_runs_with_render_edits(run_commit_task_render_edits):
    repo, plan = run_commit_task_render_edits
    record(repo, {"app/View.swift": {"t": 1}})
    assert commit_task.main(["T1", "--plan", plan, "--claim", "src/z.py", "--ruling", "R"]) == 0
    assert "R" in (repo / ".superlite" / "progress.md").read_text(encoding="utf-8")


# ---- test_commit_task_restore_1625
# commit_task puts the index back only where its own add changed it (#1625), and quotes the plan in its checkpoint note (#1606).
def commit_commit_task_restore_1625(repo, *tids, env=ENV_ON, plan="plan.md"):
    return run_commit_claim_note_419("commit_task", *tids, "--plan", plan, cwd=repo, env=env)

def commit_hooked(repo, tmp_path, body="exit 1"):
    hooks(repo, tmp_path, pre_commit=body)
    return commit_commit_task_restore_1625(repo, "T1")

def track(repo, rel, text):
    write(repo, rel, text)
    git_commit_claim_note_419(repo, "add", rel)
    git_commit_claim_note_419(repo, "commit", "-q", "-m", "t " + rel)

def test_failed_hook_keeps_a_staged_t2_file(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write(repo, "src/b.py", "B = 1\n")
    git_commit_claim_note_419(repo, "add", "src/b.py")
    entry = git_commit_claim_note_419(repo, "ls-files", "-s", "src/b.py")
    write(repo, "src/a.py", "A = 1\n")
    r = commit_hooked(repo, tmp_path)
    assert r.returncode == 1, r.stdout + r.stderr
    assert r.stdout.startswith("T1 FAILED: git commit failed")
    assert git_commit_claim_note_419(repo, "ls-files", "-s", "src/b.py") == entry
    assert "src/a.py" not in git_commit_claim_note_419(repo, "diff", "--cached", "--name-only").splitlines()

def test_nothing_to_commit_restores_a_staged_edit(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    track(repo, "src/a.py", "A = 1\n")
    write(repo, "src/a.py", "A = 2\n")
    git_commit_claim_note_419(repo, "add", "src/a.py")
    entry = git_commit_claim_note_419(repo, "ls-files", "-s", "src/a.py")
    write(repo, "src/a.py", "A = 1\n")
    r = commit_commit_task_restore_1625(repo, "T1")
    assert "T1 FAILED: nothing to commit" in r.stdout, r.stdout + r.stderr
    assert git_commit_claim_note_419(repo, "ls-files", "-s", "src/a.py") == entry

def test_merge_refusal_restores_the_task_entry(tmp_path):
    repo = repo_with_shared(tmp_path)
    main = git_commit_claim_note_419(repo, "branch", "--show-current")
    git_commit_claim_note_419(repo, "checkout", "-q", "-b", "side")
    write(repo, "src/a.py", "X = 1\n")
    git_commit_claim_note_419(repo, "add", "src/a.py")
    git_commit_claim_note_419(repo, "commit", "-q", "-m", "side")
    git_commit_claim_note_419(repo, "checkout", "-q", main)
    git_commit_claim_note_419(repo, "merge", "-q", "--no-ff", "--no-commit", "side")
    write(repo, "tests/test_shared.py", "def test_s():\n    assert 1 == 1\n")
    git_commit_claim_note_419(repo, "add", "tests/test_shared.py")
    entry = git_commit_claim_note_419(repo, "ls-files", "-s", "src/a.py")
    write(repo, "src/a.py", "X = 2\n")
    r = commit_commit_task_restore_1625(repo, "T1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "a merge or cherry-pick is in progress" in r.stdout
    assert git_commit_claim_note_419(repo, "ls-files", "-s", "src/a.py") == entry

def test_deletion_only_task_keeps_the_index(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    track(repo, "src/a.py", "A = 1\n")
    git_commit_claim_note_419(repo, "rm", "-q", "src/a.py")
    write(repo, "src/c.py", "C = 1\n")
    git_commit_claim_note_419(repo, "add", "src/c.py")
    r = commit_hooked(repo, tmp_path)
    assert r.returncode == 1, r.stdout + r.stderr
    status = git_commit_claim_note_419(repo, "diff", "--cached", "--name-status").splitlines()
    assert "D\tsrc/a.py" in status and "A\tsrc/c.py" in status

def test_intent_to_add_survives_a_rejected_commit(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    git_commit_claim_note_419(repo, "add", "-N", "src/a.py")
    r = commit_hooked(repo, tmp_path)
    assert r.returncode == 1, r.stdout + r.stderr
    assert git_commit_claim_note_419(repo, "diff", "--name-only", "--", "src/a.py") == "src/a.py"  # still intent-to-add: the worktree differs from the index
    assert git_commit_claim_note_419(repo, "diff", "--cached", "--name-only") == ""

@pytest.fixture
def in_repo(tmp_path, monkeypatch):
    repo = make_repo_commit_claim_note_419(tmp_path)
    monkeypatch.chdir(repo)
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    from superlite.workflow import commit_task
    return repo, commit_task

def test_restore_skips_a_path_changed_since_the_add(in_repo):
    repo, ct = in_repo
    write(repo, "src/a.py", "A = 1\n")
    before = ct.index_entries(["src/a.py"])
    git_commit_claim_note_419(repo, "add", "src/a.py")
    after = ct.index_entries(["src/a.py"])
    write(repo, "src/a.py", "A = 2\n")
    git_commit_claim_note_419(repo, "add", "src/a.py")
    entry = git_commit_claim_note_419(repo, "ls-files", "-s", "src/a.py")
    assert ct.restore_index(["src/a.py"], before, after, set()) is None
    assert git_commit_claim_note_419(repo, "ls-files", "-s", "src/a.py") == entry

def test_restore_failure_is_reported(in_repo):
    repo, ct = in_repo
    write(repo, "src/a.py", "A = 1\n")
    before = ct.index_entries(["src/a.py"])
    git_commit_claim_note_419(repo, "add", "src/a.py")
    after = ct.index_entries(["src/a.py"])
    lock = repo / ".git" / "index.lock"
    lock.write_text("", encoding="utf-8")
    try:
        text = ct.restore_index(["src/a.py"], before, after, set())
    finally:
        lock.unlink()
    assert text and "index.lock" in text

def test_restore_failure_through_the_cli(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    # a git wrapper on PATH fails only the restore's `update-index --index-info`, so no timing decides the outcome
    real = shutil.which("git")
    bin_dir = tmp_path / "wrapbin"
    bin_dir.mkdir()
    wrapper = bin_dir / "git"
    wrapper.write_text(f'#!/bin/sh\nfor a in "$@"; do\n  if [ "$a" = "--index-info" ]; then echo "fatal: Unable to create index.lock: File exists." >&2; exit 128; fi\ndone\nexec "{real}" "$@"\n', encoding="utf-8")
    wrapper.chmod(0o755)
    hooks(repo, tmp_path, pre_commit="exit 1")
    r = commit_commit_task_restore_1625(repo, "T1", env={**ENV_ON, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "T1: the index was not put back (" in r.stderr

def test_die_after_add_restores(in_repo, monkeypatch):
    repo, ct = in_repo
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "1")
    write(repo, "src/a.py", "A = 1\n")
    monkeypatch.setattr(ct.autocommit, "subject", lambda *a, **k: (_ for _ in ()).throw(SystemExit(1)))
    a = ct.argparse.Namespace(plan="plan.md", task=["T1"], failed={}, roots=None, probe_files={}, log=".superlite/incidents.jsonl", ledger=".superlite/progress.md", sd=None, allow_other_tasks=False, also=[], ruling=None)
    info = {"T1": {"owns": ["src/a.py"], "title": "t"}}
    with pytest.raises(SystemExit):
        ct.commit_one(a, "T1", info, ["src/a.py"])
    assert git_commit_claim_note_419(repo, "diff", "--cached", "--name-only") == ""

def test_empty_blob_id_is_computed_once(in_repo, monkeypatch):
    repo, ct = in_repo
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "1")
    files = ["src/a.py", "src/b.py", "src/c.py"]
    for f in files:
        track(repo, f, "X = 1\n")
        write(repo, f, "X = 2\n")
    calls = []
    real = ct.empty_blob
    monkeypatch.setattr(ct, "empty_blob", lambda: calls.append(1) or real())
    monkeypatch.setattr(ct.autocommit, "subject", lambda *a, **k: (_ for _ in ()).throw(SystemExit(1)))
    a = ct.argparse.Namespace(plan="plan.md", task=["T1"], failed={}, roots=None, probe_files={}, log=".superlite/incidents.jsonl", ledger=".superlite/progress.md", sd=None, allow_other_tasks=False, also=[], ruling=None)
    with pytest.raises(SystemExit):
        ct.commit_one(a, "T1", {"T1": {"owns": files, "title": "t"}}, files)
    assert len(calls) <= 1

def test_note_quotes_a_spaced_plan(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    (repo / "my plan").mkdir()
    shutil.copy(repo / "plan.md", repo / "my plan" / "plan.md")
    git_commit_claim_note_419(repo, "add", "-A")
    git_commit_claim_note_419(repo, "commit", "-q", "-m", "spaced plan")
    write(repo, "src/a.py", "A = 1\n")
    plan = str(repo / "my plan" / "plan.md")
    r = commit_commit_task_restore_1625(repo, "T1", env=ENV_commit_claim_note_419, plan=plan)
    assert r.returncode == 0, r.stdout + r.stderr
    first = [ln for ln in r.stderr.splitlines() if "checkpoint, not on the branch" in ln]
    assert first and first[0].endswith(f"sl autocommit apply --plan '{plan}'")

def test_note_names_the_resolved_plan(tmp_path):
    repo = make_repo_commit_claim_note_419(tmp_path)
    (repo / ".superlite").mkdir(exist_ok=True)
    shutil.copy(repo / "plan.md", repo / ".superlite" / "plan.md")
    git_commit_claim_note_419(repo, "add", "-A")
    git_commit_claim_note_419(repo, "commit", "-q", "-m", "plan")
    write(repo, "src/a.py", "A = 1\n")
    r = run_commit_claim_note_419("commit_task", "T1", cwd=repo, env={**ENV_commit_claim_note_419, "SUPERLITE_STATE_DIR": str(repo / ".superlite")})
    assert r.returncode == 0, r.stdout + r.stderr
    lines = [ln for ln in r.stderr.splitlines() if "checkpoint, not on the branch" in ln]
    assert lines, r.stderr
    named = lines[0].split("--plan ", 1)[1].strip("'")
    assert os.path.realpath(named) == os.path.realpath(repo / ".superlite" / "plan.md")


# ---- test_commit_task_starts_work_1457
# #1457: commit_task's import check compiles, never imports, a file whose module-level code starts work.
W = "top-level code starts work: "

G = ' outside if __name__ == "__main__"'

def exp(marker):  # a script that writes marker (an absolute path) when it runs
    return ("import subprocess, sys\nsubprocess.run([sys.executable, \"-c\", "
            + repr(f"open({str(marker)!r}, 'w').write('x')") + "])\n")

EXP_WHY = "compiled only: top-level code starts work: subprocess.run at line 2"

FLAGS = [
    ('import subprocess\nsubprocess.run(["true"])\n', W + "subprocess.run at line 2"),
    ('from subprocess import Popen as P\nx = P(["true"])\n', W + "subprocess.Popen at line 2"),
    ('import os\nos.system("true")\n', W + "os.system at line 2"),
    ("from concurrent.futures import ThreadPoolExecutor\nwith ThreadPoolExecutor(2) as ex:\n    pass\n",
     W + "concurrent.futures.ThreadPoolExecutor at line 2"),
    ("import concurrent.futures as cf\nPOOL = cf.ProcessPoolExecutor()\n",
     W + "concurrent.futures.ProcessPoolExecutor at line 2"),
    ("import threading\nthreading.Thread(target=print).start()\n", W + "threading.Thread at line 2"),
    ("import multiprocessing as mp\np = mp.Pool(2)\n", W + "multiprocessing.Pool at line 2"),
    ("import asyncio\nasync def main():\n    pass\nasyncio.run(main())\n", W + "asyncio.run at line 4"),
    ('import subprocess\nif True:\n    OUT = subprocess.check_output(["true"])\n', W + "subprocess.check_output at line 3"),
    ('import subprocess\nclass C:\n    v = subprocess.run(["true"])\n', W + "subprocess.run at line 3"),
    ('import subprocess\nif __name__ == "__main__":\n    pass\nelse:\n    subprocess.call(["true"])\n',
     W + "subprocess.call at line 5"),
    ('from pathlib import Path\nOUT = Path("r")\nOUT.mkdir(exist_ok=True)\nfrom concurrent.futures import ThreadPoolExecutor\n'
     "with ThreadPoolExecutor(4) as ex:\n    list(ex.map(str, [1]))\n",
     W + "concurrent.futures.ThreadPoolExecutor at line 5"),
    ("def main():\n    pass\nmain()\n", "top-level call main at line 3" + G),
    ('print("hi")\n', "top-level call print at line 1" + G),
    ('import sys\nsys.path.insert(0, ".")\nfrom pathlib import Path\nout = Path("r")\nout.mkdir(exist_ok=True)\n',
     "top-level call out.mkdir at line 5" + G),
    ("import time\ntime.sleep(60)\n", "top-level call time.sleep at line 2" + G),
    ("for n in range(2):\n    print(n)\n", "top-level call print at line 2" + G),
    # decorators and default values run at import
    ("import subprocess\ndef f(rev=subprocess.check_output(['true'])):\n    pass\n",
     W + "subprocess.check_output at line 2"),
    ("import subprocess\ndef deco(x):\n    return lambda f: f\n@deco(subprocess.run(['true']))\ndef g():\n    pass\n",
     W + "subprocess.run at line 4"),
    ("import subprocess\nh = lambda x=subprocess.call(['true']): x\n", W + "subprocess.call at line 2"),
    ("import subprocess\ndef k(*, v=subprocess.getoutput('true')):\n    pass\n", W + "subprocess.getoutput at line 2"),
    # a pool or process built through a context
    ("import multiprocessing\nPOOL = multiprocessing.get_context('spawn').Pool(4)\n",
     W + "multiprocessing.get_context().Pool at line 2"),
    ("import multiprocessing as mp\nmp.get_context().Process(target=print).start()\n",
     W + "multiprocessing.get_context().Process at line 2"),
    # a context held in a name
    ("import multiprocessing\nCTX = multiprocessing.get_context('spawn')\nwith CTX.Pool(4) as p:\n    pass\n",
     W + "multiprocessing.get_context().Pool at line 3"),
    ("import multiprocessing as mp\nctx = mp.get_context()\nPOOL = ctx.Pool(2)\n",
     W + "multiprocessing.get_context().Pool at line 3"),
    # an import in a def body binds nothing at module level
    ("import subprocess as sp\nOUT = sp.check_output(['true'])\ndef f():\n    import json as sp\n",
     W + "subprocess.check_output at line 2"),
]

NONE = [
    "def f():\n    from subprocess import run\nX = run()\n",
    'import subprocess\ndef f():\n    subprocess.run(["true"])\n',
    'import subprocess\nif __name__ == "__main__":\n    subprocess.run(["true"])\n    main()\n',
    "import threading\n_LOCK = threading.Lock()\n",
    "import multiprocessing\nCTX = multiprocessing.get_context('spawn')\n",
    'import sys, os, logging, warnings\nsys.path.insert(0, "x")\nos.environ.setdefault("A", "1")\nlogging.basicConfig()\n'
    'warnings.filterwarnings("ignore")\n',
    'PROBES = []\nPROBES.append(dict(a=1))\n__all__ = []\n__all__.extend(["x"])\n',
    '"""doc"""\nimport re\nPAT = re.compile("x")\n',
    'import subprocess\nrunner = lambda: subprocess.run(["true"])\n',
    'import subprocess\n@staticmethod\ndef f(x=1):\n    subprocess.run(["true"])\n',
    "def (:\n",
    "import logging\nlogging.getLogger(__name__).addHandler(logging.NullHandler())\n",
    "import logging\nlog = logging.getLogger(__name__)\nlog.setLevel(logging.INFO)\n",
]

@pytest.mark.parametrize("src,why", FLAGS)
def test_starts_work_flags(tmp_path, src, why):
    p = tmp_path / "m.py"
    p.write_text(src)
    assert commit_task.starts_work(p) == why

@pytest.mark.parametrize("src", NONE)
def test_starts_work_leaves_modules_alone(tmp_path, src):
    p = tmp_path / "m.py"
    p.write_text(src)
    assert commit_task.starts_work(p) is None

def test_starts_work_missing_path(tmp_path):
    assert commit_task.starts_work(tmp_path / "nope.py") is None

def test_superlite_modules_keep_the_import_check():
    for p in [REPO / "src/superlite/workflow/commit_task.py", REPO / "src/superlite/orchestrator/predict.py",  # moved there (W3.9)
            REPO / "src/superlite/testing/pyroots.py", REPO / "src/superlite/core/proc.py",
            REPO / "skills/subagent-driven-development/probes/pack/deep.py"]:
        assert commit_task.starts_work(p) is None, p
    for rel in ("skills/subagent-driven-development/scripts/commit_task.py", "bench/experiments/common.py"):
        assert commit_task.imports_work(rel, REPO) is None, rel

def test_experiment_scripts_are_compiled_only(tmp_path):
    # the bench/experiments shapes at the time of the incident, as fixtures: the live scripts change
    head = ("import sys, tempfile\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).parent))\n"
            "from common import run_claude\n")
    write(tmp_path, "bench/experiments/e4.py",
               "import json, sys\nfrom concurrent.futures import ThreadPoolExecutor\nfrom pathlib import Path\n"
               "sys.path.insert(0, str(Path(__file__).parent))\nfrom common import run_claude\n"
               "OUT = Path(__file__).parent / 'results'\ndef review(m):\n return run_claude(m)\n"
               "with ThreadPoolExecutor(max_workers=4) as ex:\n recs = list(ex.map(review, ['a']))\n")
    write(tmp_path, "bench/experiments/e2.py",
               head + "out = Path(__file__).parent / 'results'\nout.mkdir(exist_ok=True)\n"
               "r = run_claude('p', cwd=Path(tempfile.mkdtemp()))\nprint(r)\n")
    write(tmp_path, "bench/experiments/common.py",
                   "import subprocess\ndef run_claude(p, **kw):\n return subprocess.run(['claude', '-p', p])\n")
    why4 = W + "concurrent.futures.ThreadPoolExecutor at line 9"
    why2 = "top-level call out.mkdir at line 6" + G
    d = tmp_path / "bench/experiments"
    assert commit_task.starts_work(d / "e4.py") == why4
    assert commit_task.starts_work(d / "e2.py") == why2
    assert commit_task.starts_work(d / "common.py") is None
    batch = ["bench/experiments/e4.py", "bench/experiments/e2.py", "bench/experiments/common.py"]
    assert checked(tmp_path, batch) == (
        [], [("skip", batch[0], 0, f"compiled only: {why4}"), ("skip", batch[1], 0, f"compiled only: {why2}")])

def test_import_errors_notes_compiled_only(tmp_path, monkeypatch):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    marker = tmp_path / "marker.txt"
    write(tmp_path, "exp.py", exp(marker))
    write(tmp_path, "helper.py", "def f():\n    return 1\n")
    notes = []
    assert commit_task.import_errors(["exp.py", "helper.py"], [], root=tmp_path, notes=notes) == []
    assert notes == [("skip", "exp.py", 0, EXP_WHY)]
    assert not marker.exists()
    assert not (cwd / "MARKER").exists()

def test_all_work_files_start_no_process(tmp_path, monkeypatch):
    write(tmp_path, "exp.py", exp(tmp_path / "marker.txt"))

    def boom(*a, **k):
        raise AssertionError("started a process")
    monkeypatch.setattr(commit_task.subprocess, "run", boom)
    monkeypatch.setattr(commit_task._pyrun, "project_env", boom)
    notes = []
    assert commit_task.import_errors(["exp.py"], [], root=tmp_path, notes=notes) == []
    assert notes == [("skip", "exp.py", 0, EXP_WHY)]

def test_broken_import_still_fails_beside_a_work_file(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "exp.py", exp(marker))
    write(tmp_path, "app/mod.py", "import does_not_exist_1457\n")
    notes = []
    errs = commit_task.import_errors(["exp.py", "app/mod.py"], [], root=tmp_path, notes=notes)
    assert errs == [("app/mod.py", 1, "ModuleNotFoundError: No module named 'does_not_exist_1457'")]
    assert ("skip", "exp.py", 0, EXP_WHY) in notes
    assert not marker.exists()

def test_argv_script_keeps_its_1068_note(tmp_path):
    write(tmp_path, "scripts/s.py", 'import subprocess, sys\nN = int(sys.argv[1])\nsubprocess.run(["true"])\n')
    notes = []
    commit_task.import_errors(["scripts/s.py"], [], root=tmp_path, notes=notes)
    assert notes == [("skip", "scripts/s.py", 0, "script: top-level code runs the program")]

def test_marker_script_never_runs_in_commit(tmp_path):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, ["bench/exp.py"]))
    marker = tmp_path / "marker.txt"
    write(repo, "bench/exp.py", exp(marker))
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"import check skipped ({EXP_WHY}): bench/exp.py" in r.stderr
    assert not marker.exists()
    assert not list(Path(repo).rglob("MARKER"))

def test_docs_row_names_compiled_only():
    rows = [ln for ln in (REPO / "docs/tools.md").read_text().splitlines()
            if ln.startswith("| `commit_task` import check, work starters (#1457) |")]
    assert len(rows) == 1
    for s in ("compiled only", "starts_work", "subprocess", "concurrent.futures", 'if __name__ == "__main__"', "sys.path"):
        assert s in rows[0], s

WORK_AT = "top-level code starts work: subprocess.run at line 2"

def via(path):  # the compiled-only reason of a file whose import would run the marker script at `path`
    return f"compiled only: imports {path} ({WORK_AT})"

def checked(root, batch):  # (errors, notes) of one import check
    notes = []
    return commit_task.import_errors(batch, [], root=root, notes=notes), notes

def test_package_init_that_starts_work_keeps_its_module_out(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "pkg/__init__.py", exp(marker))
    write(tmp_path, "pkg/mod.py", "X = 1\n")
    assert checked(tmp_path, ["pkg/mod.py"]) == ([], [("skip", "pkg/mod.py", 0, via("pkg/__init__.py"))])
    assert not marker.exists()
    assert checked(tmp_path, ["pkg/__init__.py", "pkg/mod.py"]) == (
        [], [("skip", "pkg/__init__.py", 0, EXP_WHY), ("skip", "pkg/mod.py", 0, via("pkg/__init__.py"))])
    assert not marker.exists()

def test_module_importing_a_work_file_is_compiled_only(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "exp.py", exp(marker))
    write(tmp_path, "report.py", "import exp\nX = 1\n")
    assert checked(tmp_path, ["report.py"]) == ([], [("skip", "report.py", 0, via("exp.py"))])
    assert not marker.exists()
    assert checked(tmp_path, ["exp.py", "report.py"]) == (
        [], [("skip", "exp.py", 0, EXP_WHY), ("skip", "report.py", 0, via("exp.py"))])
    assert not marker.exists()

def test_import_closure_is_transitive(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "a.py", "import b\n")
    write(tmp_path, "b.py", "from c import f\n")
    write(tmp_path, "c.py", exp(marker) + "def f():\n    pass\n")
    assert checked(tmp_path, ["a.py"]) == ([], [("skip", "a.py", 0, via("c.py"))])
    assert not marker.exists()

def test_relative_import_of_a_work_file(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "pkg/__init__.py", "")
    write(tmp_path, "pkg/a.py", "from . import exp\n")
    write(tmp_path, "pkg/exp.py", exp(marker))
    assert checked(tmp_path, ["pkg/a.py"]) == ([], [("skip", "pkg/a.py", 0, via("pkg/exp.py"))])
    assert not marker.exists()

def test_imports_that_do_not_run_at_import_are_ignored(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "exp.py", exp(marker))
    write(tmp_path, "report.py", "def f():\n    import exp\n")
    write(tmp_path, "report2.py", 'if __name__ == "__main__":\n    import exp\n')
    assert checked(tmp_path, ["report.py", "report2.py"]) == ([], [])
    assert not marker.exists()

def test_import_cycle_ends(tmp_path):
    write(tmp_path, "a.py", "import b\n")
    write(tmp_path, "b.py", "import a\n")
    assert commit_task.imports_work("a.py", tmp_path) is None

def test_stdlib_names_resolve_to_nothing(tmp_path):
    write(tmp_path, "m.py", "import json, subprocess, os.path\n")
    assert commit_task.imports_work("m.py", tmp_path) is None

def test_package_logging_setup_keeps_the_check(tmp_path):
    write(tmp_path, "pkg/__init__.py", "import logging\nlogging.getLogger(__name__).addHandler(logging.NullHandler())\n")
    write(tmp_path, "pkg/mod.py", "import does_not_exist_1457\n")
    errs, notes = checked(tmp_path, ["pkg/mod.py"])
    assert errs == [("pkg/mod.py", 1, "ModuleNotFoundError: No module named 'does_not_exist_1457'")]
    assert not [n for n in notes if n[0] == "skip"]

@pytest.mark.parametrize("head,guard", [
    ("from typing import TYPE_CHECKING", "TYPE_CHECKING"),
    ("import typing", "typing.TYPE_CHECKING"),
    ("import typing as t", "t.TYPE_CHECKING"),
])
def test_type_checking_imports_are_ignored(tmp_path, head, guard):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "exp.py", exp(marker))
    write(tmp_path, "m.py", f"{head}\nif {guard}:\n    import exp\n")
    assert checked(tmp_path, ["m.py"]) == ([], [])
    assert not marker.exists()
    # the body never runs at import, the else branch does
    write(tmp_path, "n.py", f'{head}\nimport subprocess\nif {guard}:\n    subprocess.run(["true"])\nelse:\n    import exp\n')
    assert commit_task.starts_work(tmp_path / "n.py") is None
    assert commit_task.imports_work("n.py", tmp_path) == f"imports exp.py ({WORK_AT})"

def test_deep_elif_chain_is_read(tmp_path):
    branches = "".join(f"elif x == {n}:\n    pass\n" for n in range(1, 3000))
    chain = "x = 1\nif x == 0:\n    pass\n" + branches
    write(tmp_path, "gen.py", chain)
    write(tmp_path, "m.py", "import gen\n")
    assert commit_task.starts_work(tmp_path / "gen.py") is None
    assert commit_task.imports_work("m.py", tmp_path) is None
    work = "import subprocess\n" + chain.removesuffix("    pass\n") + '    subprocess.run(["true"])\n'
    write(tmp_path, "gen.py", work)
    why = f"{W}subprocess.run at line {len(work.splitlines())}"
    assert commit_task.starts_work(tmp_path / "gen.py") == why
    assert commit_task.imports_work("m.py", tmp_path) == f"imports gen.py ({why})"

def test_regular_package_beats_a_plain_folder(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "app/notes.txt", "data\n")
    write(tmp_path, "src/app/__init__.py", exp(marker))
    write(tmp_path, "m.py", "import app\n")
    assert checked(tmp_path, ["m.py"]) == ([], [("skip", "m.py", 0, via("src/app/__init__.py"))])
    assert not marker.exists()

def test_sibling_module_does_not_hide_a_root_work_file(tmp_path):  # `import exp` in pkg/a.py runs the root exp.py
    marker = tmp_path / "marker.txt"
    write(tmp_path, "pkg/__init__.py", "")
    write(tmp_path, "pkg/exp.py", "X = 1\n")
    write(tmp_path, "exp.py", exp(marker))
    write(tmp_path, "pkg/a.py", "import exp\n")
    assert checked(tmp_path, ["pkg/a.py"]) == ([], [("skip", "pkg/a.py", 0, via("exp.py"))])
    assert not marker.exists()

@pytest.mark.parametrize("root_app", ["app/notes.txt", "app/__init__.py"])  # a plain folder, a harmless package
def test_config_root_work_file_is_found(tmp_path, root_app):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "backend/pytest.ini", "[pytest]\npythonpath = src\n")
    write(tmp_path, "backend/src/app/__init__.py", exp(marker))
    write(tmp_path, root_app, "")
    write(tmp_path, "backend/m.py", "import app\n")
    assert checked(tmp_path, ["backend/m.py"]) == (
        [], [("skip", "backend/m.py", 0, via("backend/src/app/__init__.py"))])
    assert not marker.exists()

@pytest.mark.parametrize("error", [RecursionError, MemoryError])
def test_unparsable_depth_is_like_a_syntax_error(tmp_path, monkeypatch, error):
    write(tmp_path, "m.py", "import os\n")

    def too_deep(*a, **k):
        raise error()
    monkeypatch.setattr(commit_task, "ast", SimpleNamespace(parse=too_deep))  # not ast itself: pytest parses with it
    assert commit_task.starts_work(tmp_path / "m.py") is None
    assert commit_task.imports_work("m.py", tmp_path) is None

def test_deep_callee_still_gets_a_reason(tmp_path):  # the reason's source text is built recursively
    write(tmp_path, "gen.py", '("a"' + ' + "a"' * 3000 + ").strip()\n")
    assert commit_task.starts_work(tmp_path / "gen.py") == "top-level call strip at line 1" + G

def test_deep_touched_file_does_not_crash_runs_on_import(tmp_path):
    branches = "".join(f"elif x == {n}:\n    pass\n" for n in range(1, 3000))
    chain = "x = 1\nif x == 0:\n    pass\n" + branches
    work = "import subprocess\n" + chain.removesuffix("    pass\n") + '    subprocess.run(["true"])\n'
    write(tmp_path, "gen.py", work)
    assert commit_task.runs_on_import(tmp_path / "gen.py") is False
    why = f"compiled only: {W}subprocess.run at line {len(work.splitlines())}"
    assert checked(tmp_path, ["gen.py"]) == ([], [("skip", "gen.py", 0, why)])

def test_closure_ignores_unguarded_setup_calls(tmp_path):  # a top-level call in an imported file starts no work
    write(tmp_path, "config.py", "def load_env():\n    pass\nload_env()\n")
    write(tmp_path, "mod.py", "import config\nimport does_not_exist_1457\n")
    broken = [("mod.py", 2, "ModuleNotFoundError: No module named 'does_not_exist_1457'")]
    errs, notes = checked(tmp_path, ["mod.py"])
    assert errs == broken
    assert not [n for n in notes if n[0] == "skip"]
    errs, notes = checked(tmp_path, ["config.py", "mod.py"])
    assert errs == broken
    assert [n for n in notes if n[0] == "skip"] == [
        ("skip", "config.py", 0, "compiled only: top-level call load_env at line 3" + G)]

def test_closure_walks_through_a_rule_2_file(tmp_path):
    marker = tmp_path / "marker.txt"
    write(tmp_path, "a.py", "import b\n")
    write(tmp_path, "b.py", 'print("x")\nimport c\n')
    write(tmp_path, "c.py", exp(marker))
    assert checked(tmp_path, ["a.py"]) == ([], [("skip", "a.py", 0, via("c.py"))])
    assert not marker.exists()

def test_package_init_with_a_setup_call_keeps_the_check(tmp_path):
    write(tmp_path, "pkg/__init__.py", "def setup():\n    pass\nsetup()\n")
    write(tmp_path, "pkg/mod.py", "X = 1\n")
    assert checked(tmp_path, ["pkg/mod.py"]) == ([], [])


# ---- test_commit_task_stub_1174
# commit_task import check: another task's planned NotImplementedError stub is a note, not a block (#1174).
ROOT_commit_task_stub_1174 = HERE.parent.parent

MSG = "NotImplementedError: T5: register_read is not implemented"

NOTE_commit_task_stub_1174 = f"{MSG} (import reaches T5's stub, not blocking)"

WARN = f"import warning pkg/errors.py:2 {NOTE_commit_task_stub_1174}"

def stub_tree(tmp_path, message):
    write(tmp_path, "pkg/__init__.py", "")
    write(tmp_path, "pkg/reader.py", f"def register_read():\n    raise NotImplementedError({message})\n")
    write(tmp_path, "pkg/errors.py", "from pkg.reader import register_read\n_ = register_read()\n")

def run_check(tmp_path, message, stubs):
    stub_tree(tmp_path, message)
    notes = []
    errs = commit_task.import_errors(["pkg/errors.py"], [], root=tmp_path, notes=notes, stubs=stubs)
    return errs, notes

def test_other_task_stub_is_a_note(tmp_path):
    errs, notes = run_check(tmp_path, '"T5: register_read is not implemented"', {"T5"})
    assert errs == []
    assert notes == [("stub", "pkg/errors.py", 2, NOTE_commit_task_stub_1174)]

def test_bare_id_stub_is_a_note(tmp_path):
    errs, notes = run_check(tmp_path, '"T5"', {"T5"})
    assert errs == []
    assert notes == [("stub", "pkg/errors.py", 2, "NotImplementedError: T5 (import reaches T5's stub, not blocking)")]

def test_id_not_in_stubs_blocks(tmp_path):
    errs, notes = run_check(tmp_path, '"T5: register_read is not implemented"', {"T6"})
    assert errs == [("pkg/errors.py", 2, MSG)]
    assert notes == []

def test_no_id_blocks(tmp_path):
    for arg, text in (('"not yet"', "NotImplementedError: not yet"), ("", "NotImplementedError: ")):
        errs, notes = run_check(tmp_path, arg, {"T5"})
        assert errs == [("pkg/errors.py", 2, text)]
        assert notes == []

def test_id_prefix_must_be_whole(tmp_path):
    for arg, text in (('"T55: x"', "NotImplementedError: T55: x"), ('"T5b"', "NotImplementedError: T5b")):
        errs, notes = run_check(tmp_path, arg, {"T5"})
        assert errs == [("pkg/errors.py", 2, text)]
        assert notes == []

def test_without_stubs_unchanged(tmp_path):
    errs, notes = run_check(tmp_path, '"T5: register_read is not implemented"', None)
    assert errs == [("pkg/errors.py", 2, MSG)]
    assert notes == []

def stub_repo(tmp_path, t1_owns, t5_owns):
    repo = repo_with_commit_pix_v2(tmp_path, task(1, t1_owns), task(5, t5_owns))
    write(repo, "pkg/__init__.py", "")
    write(repo, "pkg/reader.py", 'def register_read():\n    raise NotImplementedError("T5: register_read is not implemented")\n')
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    return repo

def test_commit_other_pending_stub_commits(tmp_path):
    repo = stub_repo(tmp_path, ["pkg/errors.py"], ["pkg/reader.py"])
    write(repo, "pkg/errors.py", "from pkg.reader import register_read\n_ = register_read()\n")
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(r.stdout.strip()) == 40  # the commit sha
    assert r.stderr.count(WARN) == 1, r.stderr

def test_commit_committed_stub_blocks(tmp_path):
    repo = stub_repo(tmp_path, ["pkg/errors.py"], ["pkg/reader.py"])
    write(repo, "pkg/errors.py", "from pkg.reader import register_read\n_ = register_read()\n")
    led = repo / ".superlite" / "progress.md"
    led.parent.mkdir(exist_ok=True)
    led.write_text("# Progress ledger\n\n- commit T5 abcdef1234 t5\n", encoding="utf-8")
    r = commit_commit_pix_v2(repo, "T1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"import pkg/errors.py:2 {MSG}" in r.stdout
    assert "T1 FAILED" in r.stdout + r.stderr
    assert "stub, not blocking" not in r.stderr

def test_commit_own_stub_blocks(tmp_path):
    repo = stub_repo(tmp_path, ["pkg/errors.py"], ["pkg/reader.py", "pkg/user.py"])
    write(repo, "pkg/user.py", "from pkg.reader import register_read\n_ = register_read()\n")
    r = commit_commit_pix_v2(repo, "T5")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "T5 FAILED" in r.stdout + r.stderr
    assert "stub, not blocking" not in r.stderr

def test_docs_tools_names_stub_note():
    rows = [ln for ln in (ROOT_commit_task_stub_1174 / "docs/tools.md").read_text(encoding="utf-8").splitlines()
            if ln.startswith("| `commit_task` import check (#1068)")]
    assert len(rows) == 1 and "(import reaches Tn's stub, not blocking)" in rows[0]


# ---- test_commit_task_tree_614
# #614: commit_task drops the test tree of every task it checkpointed, unless a run uses it.
PLAN_commit_task_tree_614 = """# P

## 9. Implementation plan

### T1 · one · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/a.py`

### T2 · two · Complexity 2 · Est. context 10k · Est. time 1 min

**Owns:** `src/b.py`
"""

@pytest.fixture
def run_commit_task_tree_614(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write(repo, "docs/plans/p.md", PLAN_commit_task_tree_614)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "plan")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: None)
    (repo / ".superlite").mkdir(exist_ok=True)
    return repo, str(repo / "docs/plans/p.md")

def tree(repo, key):
    return repo / ".superlite" / "trees" / key

def test_checkpoint_drops_the_tree(run_commit_task_tree_614, capsys):
    repo, plan = run_commit_task_tree_614
    trees.prepare(repo, "T1", [])
    assert tree(repo, "T1").is_dir()
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", plan]) == 0
    assert not tree(repo, "T1").exists()
    assert "commit_task: removed test tree(s) nothing needs: T1" in capsys.readouterr().err

def test_busy_tree_stays(run_commit_task_tree_614, capsys):
    repo, plan = run_commit_task_tree_614
    trees.prepare(repo, "T1", [])
    write(repo, "src/a.py", "X = 1\n")
    with trees.busy(repo, "T1"):
        assert commit_task.main(["T1", "--plan", plan]) == 0
    assert tree(repo, "T1").is_dir()
    assert "removed test tree" not in capsys.readouterr().err

def test_failed_task_keeps_its_tree(run_commit_task_tree_614, capsys):
    repo, plan = run_commit_task_tree_614
    trees.prepare(repo, "T2", [])
    # T2 has no change: nothing to checkpoint, so it fails and its tree stays
    assert commit_task.main(["T2", "--plan", plan]) != 0
    assert tree(repo, "T2").is_dir()
    assert "removed test tree" not in capsys.readouterr().err

def test_stdout_unchanged(run_commit_task_tree_614, capsys):
    repo, plan = run_commit_task_tree_614
    trees.prepare(repo, "T1", [])
    write(repo, "src/a.py", "X = 1\n")
    assert commit_task.main(["T1", "--plan", plan]) == 0
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1 and len(out.strip()) >= 7 and " " not in out.strip()


# ---- test_finish_archive_commit_1175 (helpers only)
@pytest.fixture
def quiet(monkeypatch):
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_AUTOCOMMIT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(finish, "drop_trees", lambda sd: None)
    monkeypatch.setattr(finish, "log_auto", lambda *a, **k: 0)
    monkeypatch.setattr(finish, "ci_line", lambda sd: None)

def git_finish_archive_commit_1175(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()

@pytest.fixture
def repo_finish_archive_commit_1175(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    git_finish_archive_commit_1175(root, "init", "-q")
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false"),
                       ("core.hooksPath", ".git/hooks")):
        git_finish_archive_commit_1175(root, "config", key, value)
    (root / ".git" / "info").mkdir(exist_ok=True)
    (root / ".git" / "info" / "exclude").write_text(".superlite/\n", encoding="utf-8")
    (root / "README.md").write_text("r\n", encoding="utf-8")
    git_finish_archive_commit_1175(root, "add", "README.md")
    git_finish_archive_commit_1175(root, "commit", "-q", "-m", "init")
    sd = root / ".superlite"
    sd.mkdir()
    (sd / "progress.md").write_text("- Ruling: x\n", encoding="utf-8")
    (sd / "plan.md").write_text("# plan\n", encoding="utf-8")
    (root / "docs" / "plans").mkdir(parents=True)  # a .superlite plan is archived only into an existing plans folder (#1560)
    monkeypatch.chdir(root)
    return root

def plan_subject():
    return f"Archive run {time.strftime('%Y-%m-%d')}-plan: plan, build report and ledger"

def run_finish_archive_commit_1175(root, capsys, *extra, plan=".superlite/plan.md"):
    sd = root / ".superlite"
    code = finish.main(["--ledger", str(sd / "progress.md"), "--log", str(sd / "incidents.jsonl"),
                        "--plan", str(root / plan), *extra])
    got = capsys.readouterr()
    return code, got.out + got.err


# ---- test_commit_trailers_claims_1218
# #1218: the run's attribution trailers are stored once and end `autocommit apply` and the finish archive commit.
SESSION, AUTHOR = "Claude-Session: https://x/1", "Co-Authored-By: A <a@b.c>"

@pytest.fixture
def child_env(monkeypatch):
    hidden = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
    monkeypatch.setattr(gitops, "ENV", {k: v for k, v in gitops.ENV.items() if k not in hidden})

def sl(root, *args):
    return run_commit_claim_note_419("autocommit", *args, cwd=root)

def store(root, *lines):
    r = sl(root, "trailers", *(x for line in lines for x in ("--trailer", line)))
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout

def config_path(root):
    return root / ".superlite" / "autocommit.json"

def config(root):
    return json.loads(config_path(root).read_text(encoding="utf-8"))

def write_config(root, text):
    config_path(root).parent.mkdir(parents=True, exist_ok=True)
    config_path(root).write_text(text, encoding="utf-8")

def message(root, rev):
    """The commit's message, byte for byte."""
    raw = subprocess.run(["git", "cat-file", "commit", rev], cwd=root, env=gitops.ENV, capture_output=True,
                         text=True, encoding="utf-8", check=True).stdout
    return raw.split("\n\n", 1)[1]

@pytest.mark.usefixtures("child_env", "quiet")
def test_store_and_read(tmp_path):
    root = make_repo_commit_claim_note_419(tmp_path)
    assert store(root, SESSION, AUTHOR) == f"trailers stored: {SESSION}; {AUTHOR}\n"
    assert config(root) == {"autocommit": False, "trailers": [SESSION, AUTHOR]}
    shown = f"trailers: {SESSION}; {AUTHOR}"
    r = sl(root, "trailers")
    assert (r.returncode, r.stdout) == (0, shown + "\n")
    status = sl(root, "status").stdout.splitlines()
    assert status[0].startswith("autocommit: ") and status[1] == shown

@pytest.mark.usefixtures("child_env", "quiet")
def test_store_replaces_the_list(tmp_path):
    root = make_repo_commit_claim_note_419(tmp_path)
    store(root, "A: 1")
    store(root, "B:2")
    assert config(root) == {"autocommit": False, "trailers": ["B: 2"]}

@pytest.mark.usefixtures("child_env", "quiet")
def test_on_off_keep_trailers(tmp_path):
    root = make_repo_commit_claim_note_419(tmp_path)
    store(root, "A: 1")
    assert sl(root, "on").returncode == 0
    assert config(root) == {"autocommit": True, "trailers": ["A: 1"]}
    store(root, "A: 1")
    assert config(root) == {"autocommit": True, "trailers": ["A: 1"]}
    assert sl(root, "off").returncode == 0
    assert config(root) == {"autocommit": False, "trailers": ["A: 1"]}

@pytest.mark.usefixtures("child_env", "quiet")
def test_clear(tmp_path):
    root = make_repo_commit_claim_note_419(tmp_path)
    store(root, "A: 1")
    r = sl(root, "trailers", "--clear")
    assert (r.returncode, r.stdout) == (0, "trailers cleared\n")
    assert config(root) == {"autocommit": False}
    assert "trailers: none" in sl(root, "status").stdout.splitlines()
    before = config_path(root).read_bytes()
    r = sl(root, "trailers", "--clear", "--trailer", "A: 1")
    assert r.returncode == 2 and r.stderr.startswith("trailers: --clear takes no --trailer\n")
    assert config_path(root).read_bytes() == before

@pytest.mark.usefixtures("child_env", "quiet")
@pytest.mark.parametrize("args, error", [
    (("--trailer", "no colon"), "trailers: --trailer takes one line"),
    (("--trailer", "B: 2", "--trailer", "no colon"), "trailers: --trailer takes one line"),
    (("--trailer",), "trailers: --trailer needs a value"),
    (("--no-squash",), "trailers: unknown option --no-squash"),
    (("--no-squash", "--trailer", "B: 2"), "trailers: unknown option --no-squash"),
    (("--nope",), "trailers: unknown option --nope"),
])
def test_bad_trailer_leaves_file(tmp_path, args, error):
    root = make_repo_commit_claim_note_419(tmp_path)
    r = sl(root, "trailers", *args)
    assert r.returncode == 2 and error in r.stderr, r.stderr
    assert "apply:" not in r.stderr and "usage:" in r.stderr
    assert not config_path(root).exists()
    store(root, "A: 1")
    before = config_path(root).read_bytes()
    assert sl(root, "trailers", *args).returncode == 2
    assert config_path(root).read_bytes() == before

@pytest.mark.usefixtures("child_env", "quiet")
def test_usage_names_trailers(tmp_path):
    r = sl(make_repo_commit_claim_note_419(tmp_path), "nope")
    assert r.returncode == 2 and "trailers [--trailer" in r.stderr

@pytest.mark.usefixtures("child_env", "quiet")
def test_stored_trailers_drop_nul_item(tmp_path):
    write_config(tmp_path, json.dumps({"trailers": ["A: 1\u0000x", "B: 2"]}))
    assert autocommit.stored_trailers(tmp_path) == ["B: 2"]

@pytest.mark.usefixtures("child_env", "quiet")
def test_with_stored_merges(tmp_path):
    assert autocommit.with_stored(["C: 3"], tmp_path) == ["C: 3"]
    autocommit.set_trailers(["A: 1", "B: 2"], tmp_path)
    assert config(tmp_path) == {"autocommit": False, "trailers": ["A: 1", "B: 2"]}
    assert autocommit.with_stored(["B: 2", "C: 3", "C: 3"], tmp_path) == ["A: 1", "B: 2", "C: 3", "C: 3"]

@pytest.mark.usefixtures("child_env", "quiet")
def test_stored_trailers_corrupt(tmp_path):
    assert autocommit.stored_trailers(tmp_path) == []
    for text in ("{", "[]", "{\"autocommit\": true}", "{\"trailers\": \"A: 1\"}"):
        write_config(tmp_path, text)
        assert autocommit.stored_trailers(tmp_path) == [], text
    write_config(tmp_path, json.dumps({"autocommit": False, "trailers": [SESSION]}))
    assert autocommit.stored_trailers(str(tmp_path)) == [SESSION]
    write_config(tmp_path, json.dumps({"trailers": [" A:1 ", 3, None, "no colon", "B: 2\nC: 3"]}))
    assert autocommit.stored_trailers(tmp_path) == ["A: 1"]

@pytest.mark.usefixtures("child_env", "quiet")
@pytest.mark.parametrize("opening", ["[", "{\"a\":"])
def test_too_deeply_nested_config_reads_as_corrupt(tmp_path, monkeypatch, opening):
    write_config(tmp_path, opening * 100_000)
    assert autocommit.stored_trailers(tmp_path) == []
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SUPERLITE_AUTOCOMMIT", raising=False)
    assert autocommit.is_on() is False

def apply_two_tasks(tmp_path, *args):
    root = make_repo_commit_claim_note_419(tmp_path)
    two_tasks(root)
    store(root, "A: 1")
    base = git_commit_claim_note_419(root, "rev-parse", "HEAD")
    r = run_commit_claim_note_419("autocommit", "apply", *args, cwd=root)
    assert r.returncode == 0, r.stdout + r.stderr
    made = git_commit_claim_note_419(root, "rev-list", f"{base}..HEAD").split()
    assert len(made) == 2
    return [message(root, sha) for sha in made]

@pytest.mark.usefixtures("child_env", "quiet")
def test_apply_uses_stored(tmp_path):
    for text in apply_two_tasks(tmp_path):
        assert text.endswith("\n\nA: 1\n"), text

@pytest.mark.usefixtures("child_env", "quiet")
def test_apply_dedups_stored_and_given(tmp_path):
    for text in apply_two_tasks(tmp_path, "--trailer", "A: 1", "--trailer", "B: 2"):
        assert text.split("\n")[1:] == ["", "A: 1", "B: 2", ""], text

@pytest.mark.usefixtures("child_env", "quiet")
def test_finish_archive_commit_uses_stored(repo_finish_archive_commit_1175, capsys):  # noqa: F811
    autocommit.set_trailers(["A: 1"], repo_finish_archive_commit_1175)
    code, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys, "--trailer", "A: 1")
    assert code == 0, out
    assert message(repo_finish_archive_commit_1175, "HEAD") == plan_subject() + "\n\nA: 1\n"

@pytest.mark.usefixtures("child_env", "quiet")
def test_finish_in_app_folder_uses_checkout_trailers(repo_finish_archive_commit_1175, capsys):  # noqa: F811
    """A monorepo app's run folder: `autocommit trailers --plan` stores at the checkout's top, finish reads there."""
    app = repo_finish_archive_commit_1175 / "app"
    (app / ".superlite").mkdir(parents=True)
    (app / "docs" / "plans").mkdir(parents=True)  # the app folder is the archive root (#1560)
    for name in ("progress.md", "plan.md"):
        (repo_finish_archive_commit_1175 / ".superlite" / name).rename(app / ".superlite" / name)
    r = sl(repo_finish_archive_commit_1175, "trailers", "--plan", str(app / ".superlite" / "plan.md"), "--trailer", "A: 1")
    assert r.returncode == 0, r.stdout + r.stderr
    code, out = run_finish_archive_commit_1175(app, capsys)
    assert code == 0, out
    assert message(repo_finish_archive_commit_1175, "HEAD") == plan_subject() + "\n\nA: 1\n"


# ---- test_format_edit_1247
# #1247: `sl format_edit` records the dirty set before the format step and restores what the formatter changed outside the run's files.
PLAN_format_edit_1247 = "# Plan\n\n### T3 seed\n**Owns:** src/owned.py\n**Tests:** fast\n"

NO_RECORD = "format_edit: no baseline recorded; run sl format_edit start before the format command\n"

def _git(r, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-C", str(r), *args], check=True, capture_output=True, env=env)

def _w(r, rel, text):
    p = r / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")

@pytest.fixture
def repo_format_edit_1247(tmp_path, monkeypatch):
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
    _w(r, "plan.md", PLAN_format_edit_1247)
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

def test_restore_sorts_format_edits(repo_format_edit_1247, capsys):
    _w(repo_format_edit_1247, "notes/pre.txt", "p dirty\n")
    _w(repo_format_edit_1247, "src/both.py", "c = 2\n")
    assert format_edit.main(["start", "--plan", "plan.md"]) == 0
    assert capsys.readouterr().out == "format_edit: recorded 2 dirty files\n"
    rec = _rec(repo_format_edit_1247)
    assert sorted(rec["dirty"]) == ["notes/pre.txt", "src/both.py"]
    assert isinstance(rec["started"], (int, float))
    _w(repo_format_edit_1247, "src/owned.py", "a=1\n")
    _w(repo_format_edit_1247, "src/run.py", "r=2\n")
    _w(repo_format_edit_1247, "src/other.py", "b=1\n")
    _w(repo_format_edit_1247, "src/both.py", "c = 3\n")
    _w(repo_format_edit_1247, "src/new.py", "n\n")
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
    assert (repo_format_edit_1247 / "src/other.py").read_text() == "b = 1\n"
    assert not (repo_format_edit_1247 / "src/new.py").exists()
    assert (repo_format_edit_1247 / "src/both.py").read_text() == "c = 3\n"
    assert (repo_format_edit_1247 / "src/owned.py").read_text() == "a=1\n"
    assert (repo_format_edit_1247 / "src/run.py").read_text() == "r=2\n"
    assert (repo_format_edit_1247 / "notes/pre.txt").read_text() == "p dirty\n"
    assert not (repo_format_edit_1247 / ".superlite/format-edits.json").exists()

def test_run_file_dirty_before_start_is_kept(repo_format_edit_1247, capsys):
    _w(repo_format_edit_1247, "src/run.py", "r = 5\n")
    assert format_edit.main(["start"]) == 0
    _w(repo_format_edit_1247, "src/run.py", "r=6\n")
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 0
    assert "kept src/run.py (run file)" in capsys.readouterr().out

def test_restore_without_record_is_an_error(repo_format_edit_1247, capsys):
    assert format_edit.main(["restore"]) == 2
    assert capsys.readouterr().err == NO_RECORD

def test_start_replaces_an_earlier_record(repo_format_edit_1247, capsys):
    assert format_edit.main(["start"]) == 0
    _w(repo_format_edit_1247, "src/other.py", "b = 2\n")
    assert format_edit.main(["start"]) == 0
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "format_edit: restored 0, removed 0, kept 0, left 0"
    assert (repo_format_edit_1247 / "src/other.py").read_text() == "b = 2\n"

def test_deleted_tracked_file_comes_back(repo_format_edit_1247, capsys):
    assert format_edit.main(["start"]) == 0
    (repo_format_edit_1247 / "src/other.py").unlink()
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 0
    assert "restored src/other.py" in capsys.readouterr().out
    assert (repo_format_edit_1247 / "src/other.py").read_text() == "b = 1\n"

def test_superlite_files_never_touched(repo_format_edit_1247, capsys):
    assert format_edit.main(["start"]) == 0
    _w(repo_format_edit_1247, ".superlite/notes.md", "x\n")
    _w(repo_format_edit_1247, ".superlite/stable.json", "{}")
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 0
    out = capsys.readouterr().out
    assert ".superlite" not in out
    assert (repo_format_edit_1247 / ".superlite/notes.md").exists() and (repo_format_edit_1247 / ".superlite/stable.json").exists()

def test_start_record_has_no_superlite_key(repo_format_edit_1247):
    _w(repo_format_edit_1247, ".superlite/notes.md", "x\n")
    _w(repo_format_edit_1247, "src/other.py", "b = 2\n")
    assert format_edit.main(["start"]) == 0
    assert list(_rec(repo_format_edit_1247)["dirty"]) == ["src/other.py"]

def test_plan_from_stable_json(repo_format_edit_1247, capsys):
    plan = str(repo_format_edit_1247 / "plan.md")
    _w(repo_format_edit_1247, ".superlite/stable.json", json.dumps({"plan": plan}))
    assert format_edit.main(["start"]) == 0
    _w(repo_format_edit_1247, "src/owned.py", "a=1\n")
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 0
    out = capsys.readouterr().out
    assert "kept src/owned.py (T3)" in out
    assert f"next: commit_task T3 --plan {plan}" in out

def test_claimed_file_is_a_run_file(repo_format_edit_1247, capsys):
    _w(repo_format_edit_1247, ".superlite/progress.md", f"- Ruling: T3 also commits {commit_task.ledger_name('src/other.py')} - format\n")
    assert format_edit.main(["start", "--plan", "plan.md"]) == 0
    _w(repo_format_edit_1247, "src/other.py", "b=1\n")
    capsys.readouterr()
    assert format_edit.main(["restore", "--plan", "plan.md"]) == 0
    assert "kept src/other.py (T3)" in capsys.readouterr().out
    assert (repo_format_edit_1247 / "src/other.py").read_text() == "b=1\n"

def test_path_with_space(repo_format_edit_1247, capsys):
    _git(repo_format_edit_1247, "checkout", "-q", "main")
    _w(repo_format_edit_1247, "src/my file.py", "x = 1\n")
    _git(repo_format_edit_1247, "add", ".")
    _git(repo_format_edit_1247, "commit", "-qm", "space")
    _git(repo_format_edit_1247, "checkout", "-q", "topic")
    _git(repo_format_edit_1247, "merge", "-q", "--no-edit", "main")
    assert format_edit.main(["start"]) == 0
    _w(repo_format_edit_1247, "src/my file.py", "x=1\n")
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 0
    assert "restored src/my file.py" in capsys.readouterr().out
    assert (repo_format_edit_1247 / "src/my file.py").read_text() == "x = 1\n"

def test_checkout_failure_keeps_record(repo_format_edit_1247, capsys, monkeypatch):
    real = format_edit._git

    def fake(root, *args):
        if args and args[0] == "checkout":
            return subprocess.CompletedProcess(args, 1, "", "boom\n")
        return real(root, *args)

    monkeypatch.setattr(format_edit, "_git", fake)
    assert format_edit.main(["start"]) == 0
    _w(repo_format_edit_1247, "src/other.py", "b=1\n")
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 2
    assert capsys.readouterr().err.startswith("format_edit: cannot restore src/other.py: boom")
    assert (repo_format_edit_1247 / ".superlite/format-edits.json").exists()

def test_usage(repo_format_edit_1247, capsys):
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

def test_failing_status_at_start_records_nothing(repo_format_edit_1247, capsys, monkeypatch):
    _w(repo_format_edit_1247, "src/other.py", "b = 2\n")
    _fail_git(monkeypatch, "status")
    assert format_edit.main(["start"]) == 2
    assert capsys.readouterr().err == "format_edit: git status failed: boom\n"
    assert not (repo_format_edit_1247 / ".superlite/format-edits.json").exists()

@pytest.mark.parametrize("sub", ["status", "diff"])
def test_failing_git_read_at_restore_changes_nothing(repo_format_edit_1247, capsys, monkeypatch, sub):
    assert format_edit.main(["start"]) == 0
    _w(repo_format_edit_1247, "src/run.py", "r=2\n")
    _fail_git(monkeypatch, sub)
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 2
    assert capsys.readouterr().err == f"format_edit: git {sub} failed: boom\n"
    assert (repo_format_edit_1247 / "src/run.py").read_text() == "r=2\n"
    assert (repo_format_edit_1247 / ".superlite/format-edits.json").exists()

def test_restore_takes_a_bracket_path_literally(repo_format_edit_1247, capsys):
    _git(repo_format_edit_1247, "checkout", "-q", "main")
    _w(repo_format_edit_1247, "app/[id].py", "x = 1\n")
    _w(repo_format_edit_1247, "app/i.py", "y = 1\n")
    _git(repo_format_edit_1247, "add", ".")
    _git(repo_format_edit_1247, "commit", "-qm", "routes")
    _git(repo_format_edit_1247, "checkout", "-q", "topic")
    _git(repo_format_edit_1247, "merge", "-q", "--no-edit", "main")
    _w(repo_format_edit_1247, "plan.md", PLAN_format_edit_1247.replace("src/owned.py", "app/i.py"))
    _git(repo_format_edit_1247, "commit", "-qm", "plan", "plan.md")
    assert format_edit.main(["start", "--plan", "plan.md"]) == 0
    _w(repo_format_edit_1247, "app/[id].py", "x=1\n")
    _w(repo_format_edit_1247, "app/i.py", "y=1\n")
    capsys.readouterr()
    assert format_edit.main(["restore", "--plan", "plan.md"]) == 0
    assert (repo_format_edit_1247 / "app/[id].py").read_text() == "x = 1\n"
    assert (repo_format_edit_1247 / "app/i.py").read_text() == "y=1\n"

def test_earlier_edit_that_left_the_dirty_set_is_left(repo_format_edit_1247, capsys):
    _w(repo_format_edit_1247, "src/other.py", "b = 2\n")
    _w(repo_format_edit_1247, "scratch.txt", "mine\n")
    assert format_edit.main(["start"]) == 0
    _w(repo_format_edit_1247, "src/other.py", "b = 1\n")
    (repo_format_edit_1247 / "scratch.txt").unlink()
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "left scratch.txt: dirty before the format step",
        "left src/other.py: dirty before the format step",
        "format_edit: restored 0, removed 0, kept 0, left 2",
    ]

def test_unremovable_new_entry_is_an_error(repo_format_edit_1247, capsys):
    assert format_edit.main(["start"]) == 0
    (repo_format_edit_1247 / "vendor").mkdir()
    _git(repo_format_edit_1247 / "vendor", "init", "-q")
    _w(repo_format_edit_1247, "vendor/a.txt", "a\n")
    capsys.readouterr()
    assert format_edit.main(["restore"]) == 2
    assert capsys.readouterr().err.startswith("format_edit: cannot remove vendor/: ")
    assert (repo_format_edit_1247 / "vendor/a.txt").exists()
    assert (repo_format_edit_1247 / ".superlite/format-edits.json").exists()

def test_next_line_names_the_plan_that_was_read(repo_format_edit_1247, capsys):
    plan = str(repo_format_edit_1247 / "plan.md")
    _w(repo_format_edit_1247, ".superlite/stable.json", json.dumps({"plan": plan}))
    assert format_edit.main(["start"]) == 0
    _w(repo_format_edit_1247, "src/owned.py", "a=1\n")
    capsys.readouterr()
    assert format_edit.main(["restore", "--plan", "missing.md"]) == 0
    assert f"next: commit_task T3 --plan {plan}" in capsys.readouterr().out.splitlines()

def test_claimed_file_with_parenthesis_in_its_name_is_kept(repo_format_edit_1247, capsys):
    _w(repo_format_edit_1247, ".superlite/progress.md", f"- Ruling: T3 also commits {commit_task.ledger_name('src/a (copy).py')} - format\n")
    assert format_edit.main(["start", "--plan", "plan.md"]) == 0
    _w(repo_format_edit_1247, "src/a (copy).py", "n\n")
    capsys.readouterr()
    assert format_edit.main(["restore", "--plan", "plan.md"]) == 0
    assert "kept src/a (copy).py (T3)" in capsys.readouterr().out
    assert (repo_format_edit_1247 / "src/a (copy).py").exists()


# ---- test_mutate_1178
# sl mutate: a package-reviewer's throwaway tree, made and removed with one command each (#1178).
SCRIPTS_mutate_1178 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")

REL = ".superlite/mutate/rev-T1"

def env_mutate_1178():
    return {k: v for k, v in os.environ.items() if k not in GIT_VARS}

def git_mutate_1178(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], env=env_mutate_1178(), capture_output=True, text=True, check=True).stdout.strip()

def sl_mutate(cwd, *args):
    return subprocess.run([sys.executable, str(ENTRY), "mutate", *args], cwd=cwd, env=env_mutate_1178(),
                          capture_output=True, text=True, encoding="utf-8", timeout=60)

def worktrees(x):
    return [Path(ln[len("worktree "):]).resolve() for ln in git_mutate_1178(x, "worktree", "list", "--porcelain").splitlines()
            if ln.startswith("worktree ")]

@pytest.fixture
def repo_mutate_1178(tmp_path, monkeypatch):
    for var in GIT_VARS:
        monkeypatch.delenv(var, raising=False)
    x = (tmp_path / "X").resolve()
    (x / "src").mkdir(parents=True)
    git_mutate_1178(x, "init", "-q")
    git_mutate_1178(x, "config", "user.name", "t")
    git_mutate_1178(x, "config", "user.email", "t@example.invalid")
    shas = []
    for n in (1, 2):
        (x / "src" / "a.py").write_text(f"x = {n}\n", encoding="utf-8")
        git_mutate_1178(x, "add", "src/a.py")
        git_mutate_1178(x, "commit", "-q", "-m", f"c{n}")
        shas.append(git_mutate_1178(x, "rev-parse", "HEAD"))
    return x, shas

@pytest.fixture
def started(repo_mutate_1178):
    x, shas = repo_mutate_1178
    cp = sl_mutate(x, "start", shas[0], "--name", "rev-T1")
    assert cp.returncode == 0, cp.stderr
    return x, x / REL

def test_tree_of(tmp_path):
    from superlite.workflow import mutate
    p = (tmp_path / "p").resolve()
    tree = p / ".superlite" / "mutate" / "rev-T1"
    nested = tree / ".superlite" / "trees" / "worker-W3"
    for d in (p / ".git", p / "src", tree / "src", nested):
        d.mkdir(parents=True)
    (tree / ".git").write_text("gitdir: x\n", encoding="utf-8")
    (nested / ".git").write_text("gitdir: y\n", encoding="utf-8")
    assert mutate.tree_of(tree / "src") == (p, tree)
    assert mutate.tree_of(str(tree)) == (p, tree)
    assert mutate.tree_of(p / "src") is None
    assert mutate.tree_of(nested) is None

def test_start_makes_tree_at_sha_with_copies(repo_mutate_1178):
    x, shas = repo_mutate_1178
    (x / "tests").mkdir()
    (x / "tests" / "test_new.py").write_text("def test_new():\n    pass\n", encoding="utf-8")
    cp = sl_mutate(x, "start", shas[0], "--name", "rev-T1", "--copy", "tests/test_new.py")
    assert cp.returncode == 0, cp.stderr
    tree = x / REL
    assert (tree / "src" / "a.py").read_text(encoding="utf-8") == "x = 1\n"
    assert (tree / "tests" / "test_new.py").read_text(encoding="utf-8") == "def test_new():\n    pass\n"
    lines = cp.stdout.splitlines()
    sl = SCRIPTS_mutate_1178 / "sl"
    assert f"mutate: tree {REL} at {shas[0][:12]}, copied 1 path(s)" in lines
    assert f"tree: {tree}" in lines
    assert any(ln.startswith(f"run: cd {tree} && ") and ln.endswith(" run_tests --fast PATHS --background") for ln in lines)
    assert f"end: {sl} mutate end rev-T1" in lines
    assert "replaced" not in cp.stdout
    assert git_mutate_1178(x, "status", "--porcelain", "--untracked-files=all") == "?? tests/test_new.py"

def test_start_copies_directory_and_absolute_path(repo_mutate_1178):
    x, shas = repo_mutate_1178
    (x / "extra" / "deep").mkdir(parents=True)
    (x / "extra" / "deep" / "f.txt").write_text("f\n", encoding="utf-8")
    (x / "one.txt").write_text("one\n", encoding="utf-8")
    cp = sl_mutate(x / "src", "start", shas[0], "--name", "rev-T1", "--copy", "src", "--copy", "extra",
                   "--copy", str(x / "one.txt"))
    assert cp.returncode == 0, cp.stderr
    assert "copied 3 path(s)" in cp.stdout
    tree = x / REL
    assert (tree / "src" / "a.py").read_text(encoding="utf-8") == "x = 2\n"  # the working file over the commit's
    assert (tree / "extra" / "deep" / "f.txt").read_text(encoding="utf-8") == "f\n"
    assert (tree / "one.txt").read_text(encoding="utf-8") == "one\n"

def test_start_copies_project_test_cmd(repo_mutate_1178):
    x, shas = repo_mutate_1178
    (x / ".superlite").mkdir()
    (x / ".superlite" / "test-cmd.json").write_bytes(b'{"language": "python"}')
    (x / ".superlite" / "test-cmd.seeded").write_text("seed\n", encoding="utf-8")
    assert sl_mutate(x, "start", shas[0], "--name", "rev-T1").returncode == 0
    state = x / REL / ".superlite"
    assert (state / "test-cmd.json").read_bytes() == b'{"language": "python"}'
    assert not (state / "test-cmd.seeded").exists()

@pytest.mark.parametrize("args, message", [
    (("HEAD", "--name", "a/b"), "mutate: NAME must be 1 to 64 of [A-Za-z0-9_-], got a/b"),
    (("deadbeef", "--name", "rev-T1"), "mutate: unknown commit deadbeef"),
    (("HEAD", "--name", "rev-T1", "--copy", "nope.py"), "mutate: --copy nope.py: not found"),
    (("HEAD", "--name", "rev-T1", "--copy", "../outside.txt"), "mutate: --copy ../outside.txt: outside the project"),
    (("HEAD", "--name", "rev-T1", "--copy", ".superlite/note"), "mutate: --copy .superlite/note: under .superlite/"),
    (("HEAD", "--name", "rev-T1", "--copy", "."), "mutate: --copy .: the whole project"),
    (("HEAD", "--name", "rev-T1", "--copy", ".git"), "mutate: --copy .git: the git folder"),
])
def test_start_refuses_bad_input_before_any_tree(repo_mutate_1178, args, message):
    x, _ = repo_mutate_1178
    (x.parent / "outside.txt").write_text("o\n", encoding="utf-8")
    (x / ".superlite").mkdir()
    (x / ".superlite" / "note").write_text("n\n", encoding="utf-8")
    cp = sl_mutate(x, "start", *args)
    assert cp.returncode == 2, cp.stderr
    assert cp.stderr.strip() == message
    assert not (x / ".superlite" / "mutate").exists()

@pytest.mark.parametrize("args", [("start", "HEAD", "--name", "rev-T1"), ("end", "rev-T1")])
def test_outside_git_exits_2(tmp_path, args):
    cp = sl_mutate(tmp_path, *args)
    assert cp.returncode == 2, cp.stderr
    assert cp.stderr.strip() == "mutate: not in a git checkout"

def test_end_refuses_bad_name(started):
    x, tree = started
    cp = sl_mutate(x, "end", "..")
    assert cp.returncode == 2, cp.stderr
    assert cp.stderr.strip() == "mutate: NAME must be 1 to 64 of [A-Za-z0-9_-], got .."
    assert tree.is_dir()

def test_start_replaces_existing_tree(started):
    x, tree = started
    cp = sl_mutate(tree, "start", git_mutate_1178(x, "rev-parse", "HEAD"), "--name", "rev-T1")
    assert cp.returncode == 0, cp.stderr
    assert f"mutate: replaced the old tree {REL}" in cp.stdout.splitlines()
    assert (tree / "src" / "a.py").read_text(encoding="utf-8") == "x = 2\n"
    assert worktrees(x).count(tree) == 1

def test_end_removes_tree_with_build_output(started):
    x, tree = started
    (tree / ".build" / "index").mkdir(parents=True)
    (tree / ".build" / "index" / "x.o").write_text("o", encoding="utf-8")
    cp = sl_mutate(x, "end", "rev-T1")
    assert cp.returncode == 0, cp.stderr
    assert cp.stdout.strip() == f"mutate: removed {REL}"
    assert not tree.exists()
    assert not (x / ".superlite" / "mutate").exists()
    assert worktrees(x) == [x]

def test_end_removes_nested_worktree(started):
    x, tree = started
    git_mutate_1178(tree, "worktree", "add", "-q", "--detach", str(tree / ".superlite" / "trees" / "worker-W3"), "HEAD")
    cp = sl_mutate(x, "end", "rev-T1")
    assert cp.returncode == 0, cp.stderr
    assert worktrees(x) == [x]
    assert not tree.exists()

def test_end_from_inside_tree(started):
    x, tree = started
    cp = sl_mutate(tree / "src", "end", "rev-T1")
    assert cp.returncode == 0, cp.stderr
    assert not tree.exists()

def test_end_missing_tree(repo_mutate_1178):
    x, _ = repo_mutate_1178
    cp = sl_mutate(x, "end", "never")
    assert cp.returncode == 0, cp.stderr
    assert cp.stdout.strip() == "mutate: no tree .superlite/mutate/never"

def block_worktree_remove(monkeypatch, mutate):
    """git leaves the tree in place, so end has to remove the folder itself."""
    real = mutate._git

    def fake(root, *args):
        if args[:2] == ("worktree", "remove"):
            raise RuntimeError("fatal: blocked")
        return real(root, *args)

    monkeypatch.setattr(mutate, "_git", fake)
    monkeypatch.setattr(mutate.time, "sleep", lambda s: None)

def test_end_retries_rmtree(started, monkeypatch):
    from superlite.workflow import mutate
    x, tree = started
    block_worktree_remove(monkeypatch, mutate)
    real, calls = shutil.rmtree, []

    def flaky(path, **kw):
        calls.append(path)
        if len(calls) == 1:
            raise OSError(66, "Directory not empty")
        real(path, **kw)

    monkeypatch.setattr(mutate.shutil, "rmtree", flaky)
    assert mutate.end(x, "rev-T1") is True
    assert len(calls) == 2
    assert not tree.exists()
    assert worktrees(x) == [x]

def test_end_removes_folder_refilled_while_removed(started, monkeypatch):
    from superlite.workflow import mutate
    x, tree = started
    block_worktree_remove(monkeypatch, mutate)
    real, calls = shutil.rmtree, []

    def refill(path, **kw):
        calls.append(path)
        real(path, **kw)
        if len(calls) == 1:
            (tree / ".build").mkdir(parents=True)

    monkeypatch.setattr(mutate.shutil, "rmtree", refill)
    assert mutate.end(x, "rev-T1") is True
    assert len(calls) == 2
    assert not tree.exists()

@pytest.mark.skipif(os.name == "nt", reason="POSIX folder permissions")
def test_end_removes_read_only_folder(started, monkeypatch):
    from superlite.workflow import mutate
    x, tree = started
    block_worktree_remove(monkeypatch, mutate)
    ro = tree / ".build" / "ro"
    ro.mkdir(parents=True)
    (ro / "x.o").write_text("o", encoding="utf-8")
    ro.chmod(0o555)
    try:
        assert mutate.end(x, "rev-T1") is True
        assert not tree.exists()
    finally:
        if ro.exists():
            ro.chmod(0o755)

def test_end_reports_leftover(started, monkeypatch, capsys):
    from superlite.workflow import mutate
    x, tree = started
    block_worktree_remove(monkeypatch, mutate)
    calls = []

    def stuck(path, **kw):
        calls.append(path)
        raise OSError(66, "Directory not empty")

    monkeypatch.setattr(mutate.shutil, "rmtree", stuck)
    monkeypatch.chdir(x)
    assert mutate.main(["end", "rev-T1"]) == 1
    assert capsys.readouterr().err.startswith(f"mutate: {REL} not removed: ")
    assert len(calls) == 5
    assert tree.is_dir()


# ---- test_remote_apply
def git_remote_apply(cwd, *a):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, env=env,
                          capture_output=True, text=True, check=True).stdout.strip()

def put(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)

@pytest.fixture
def repo_remote_apply(tmp_path):
    r = tmp_path / "repo"; r.mkdir()
    git_remote_apply(r, "init", "-q")
    for f in ("src/a.py", "src/b.py", "src/c.py", "docs/n.md", "a.py", "c.py"):
        put(r, f, "base\n")
    git_remote_apply(r, "add", "-A"); git_remote_apply(r, "commit", "-qm", "base")
    return r

def show(r, ref, path):
    return git_remote_apply(r, "show", f"{ref}:{path}")

def test_start_commit_keeps_index(repo_remote_apply):
    base = git_remote_apply(repo_remote_apply, "rev-parse", "HEAD")
    put(repo_remote_apply, "a.py", "edited\n"); put(repo_remote_apply, "new.py", "n\n"); git_remote_apply(repo_remote_apply, "add", "new.py")
    before = git_remote_apply(repo_remote_apply, "status", "--porcelain")
    (repo_remote_apply / "c.py").unlink()
    before = git_remote_apply(repo_remote_apply, "status", "--porcelain")
    sha = ra.start_commit(str(repo_remote_apply), base, ["a.py", "c.py", "new.py"], {".superlite/prime.md": b"x"}, "refs/superlite/remote/p/W2/start")
    assert git_remote_apply(repo_remote_apply, "status", "--porcelain") == before
    assert git_remote_apply(repo_remote_apply, "rev-parse", "HEAD") == base
    assert git_remote_apply(repo_remote_apply, "rev-parse", "refs/superlite/remote/p/W2/start") == sha
    assert git_remote_apply(repo_remote_apply, "rev-parse", sha + "^") == base
    assert show(repo_remote_apply, sha, "a.py") == "edited"
    assert show(repo_remote_apply, sha, ".superlite/prime.md") == "x"
    assert git_remote_apply(repo_remote_apply, "ls-tree", "--name-only", sha, "c.py") == ""
    assert show(repo_remote_apply, sha, "new.py") == "n"

def test_snapshot_excludes_superlite(repo_remote_apply):
    put(repo_remote_apply, "a.py", "edited\n"); put(repo_remote_apply, "b.py", "new\n"); (repo_remote_apply / "c.py").unlink()
    put(repo_remote_apply, ".superlite/x", "no\n")
    before = git_remote_apply(repo_remote_apply, "status", "--porcelain")
    sha = ra.snapshot(str(repo_remote_apply), "refs/superlite/remote/p/W2/stop")
    assert git_remote_apply(repo_remote_apply, "status", "--porcelain") == before
    assert git_remote_apply(repo_remote_apply, "rev-parse", sha + "^") == git_remote_apply(repo_remote_apply, "rev-parse", "HEAD")
    assert show(repo_remote_apply, sha, "a.py") == "edited" and show(repo_remote_apply, sha, "b.py") == "new"
    names = git_remote_apply(repo_remote_apply, "ls-tree", "-r", "--name-only", sha).split("\n")
    assert "c.py" not in names and not any(n.startswith(".superlite") for n in names)
    assert git_remote_apply(repo_remote_apply, "rev-parse", "refs/superlite/remote/p/W2/stop") == sha

def _ignore(repo, *lines):
    ex = repo / git_remote_apply(repo, "rev-parse", "--git-path", "info/exclude")
    ex.parent.mkdir(parents=True, exist_ok=True)
    with open(ex, "a") as f:
        f.write("".join(line + "\n" for line in lines))

def _paths(repo, sha):
    return git_remote_apply(repo, "ls-tree", "-r", "--name-only", sha).splitlines()

def test_snapshot_superlite_ignored(repo_remote_apply):
    _ignore(repo_remote_apply, ".superlite/", "*.log")
    put(repo_remote_apply, ".superlite/x", "no\n"); put(repo_remote_apply, "build.log", "log\n")
    put(repo_remote_apply, "a.py", "edited\n"); put(repo_remote_apply, "b.py", "new\n"); (repo_remote_apply / "c.py").unlink()
    before = git_remote_apply(repo_remote_apply, "status", "--porcelain")
    ref = "refs/superlite/remote/p/W4/stop"
    sha = ra.snapshot(str(repo_remote_apply), ref)
    assert len(sha) == 40 and sha == git_remote_apply(repo_remote_apply, "rev-parse", ref)
    assert git_remote_apply(repo_remote_apply, "rev-parse", sha + "^") == git_remote_apply(repo_remote_apply, "rev-parse", "HEAD")
    assert show(repo_remote_apply, sha, "a.py") == "edited" and show(repo_remote_apply, sha, "b.py") == "new"
    names = _paths(repo_remote_apply, sha)
    assert not any(n.startswith(".superlite") for n in names)
    assert "build.log" not in names and "c.py" not in names
    assert git_remote_apply(repo_remote_apply, "status", "--porcelain") == before

def test_snapshot_ignored_superlite_keeps_tracked_head(repo_remote_apply):
    put(repo_remote_apply, ".superlite/t", "head\n")
    git_remote_apply(repo_remote_apply, "add", "-f", ".superlite/t"); git_remote_apply(repo_remote_apply, "commit", "-qm", "t")
    _ignore(repo_remote_apply, ".superlite/")
    put(repo_remote_apply, ".superlite/t", "edited\n"); put(repo_remote_apply, ".superlite/u", "new\n")
    put(repo_remote_apply, "a.py", "edited\n")
    sha = ra.snapshot(str(repo_remote_apply), "refs/superlite/remote/p/W4/stop")
    assert show(repo_remote_apply, sha, ".superlite/t") == "head"
    assert ".superlite/u" not in _paths(repo_remote_apply, sha)
    assert show(repo_remote_apply, sha, "a.py") == "edited"

def test_snapshot_from_subfolder_takes_whole_tree(repo_remote_apply):
    put(repo_remote_apply, ".superlite/x", "no\n")
    put(repo_remote_apply, "a.py", "edited\n"); put(repo_remote_apply, "src/b.py", "edited\n")
    sha = ra.snapshot(str(repo_remote_apply / "src"), "refs/superlite/remote/p/W4/stop")
    assert show(repo_remote_apply, sha, "a.py") == "edited" and show(repo_remote_apply, sha, "src/b.py") == "edited"
    assert not any(n.startswith(".superlite") for n in _paths(repo_remote_apply, sha))

def test_main_snapshot_superlite_ignored(repo_remote_apply, capsys, monkeypatch):
    _ignore(repo_remote_apply, ".superlite/")
    put(repo_remote_apply, ".superlite/collect-W4-1.out.tmp", "exit\n")
    put(repo_remote_apply, "a.py", "edited\n")
    monkeypatch.chdir(repo_remote_apply)
    assert ra.main(["snapshot", "--ref", "refs/superlite/remote/p/W4/stop"]) == 0
    cap = capsys.readouterr()
    sha = cap.out.strip()
    assert len(sha) == 40 and show(repo_remote_apply, sha, "a.py") == "edited"
    assert cap.err == ""

def _stop(repo):
    start = git_remote_apply(repo, "rev-parse", "HEAD")
    put(repo, "src/a.py", "stop-a\n"); put(repo, "src/b.py", "stop-b\n"); put(repo, "docs/n.md", "stop-n\n")
    put(repo, ".superlite/z", "z\n")
    (repo / "src/c.py").unlink()
    stop = ra.snapshot(str(repo), "refs/x/stop")
    git_remote_apply(repo, "reset", "-q", "--hard", start)
    return start, stop

def test_apply_allowed_and_skipped(repo_remote_apply):
    start, stop = _stop(repo_remote_apply)
    r = ra.apply(str(repo_remote_apply), start, stop, ["src/*.py"])
    assert r == {"applied": ["src/a.py", "src/b.py", "src/c.py"], "skipped": ["docs/n.md"], "conflicts": []}
    assert (repo_remote_apply / "src/a.py").read_text() == "stop-a\n"
    assert not (repo_remote_apply / "src/c.py").exists()
    assert (repo_remote_apply / "docs/n.md").read_text() == "base\n"

def test_apply_none_allows_all_but_superlite(repo_remote_apply):
    start, stop = _stop(repo_remote_apply)
    r = ra.apply(str(repo_remote_apply), start, stop, None)
    assert "docs/n.md" in r["applied"] and r["conflicts"] == [] and r["skipped"] == []
    assert (repo_remote_apply / "docs/n.md").read_text() == "stop-n\n"

def test_apply_conflict_writes_nothing(repo_remote_apply):
    start, stop = _stop(repo_remote_apply)
    put(repo_remote_apply, "src/b.py", "local-edit\n")
    r = ra.apply(str(repo_remote_apply), start, stop, ["src/*.py"])
    assert r["conflicts"] == ["src/b.py"] and r["applied"] == []
    assert (repo_remote_apply / "src/a.py").read_text() == "base\n"
    assert (repo_remote_apply / "src/b.py").read_text() == "local-edit\n"
    assert (repo_remote_apply / "src/c.py").read_text() == "base\n"

def test_apply_local_equal_to_stop_is_applied(repo_remote_apply):
    start, stop = _stop(repo_remote_apply)
    put(repo_remote_apply, "src/a.py", "stop-a\n")
    r = ra.apply(str(repo_remote_apply), start, stop, ["src/a.py"])
    assert r["applied"] == ["src/a.py"] and r["conflicts"] == []

def test_main_snapshot(repo_remote_apply, capsys, monkeypatch):
    monkeypatch.chdir(repo_remote_apply)
    put(repo_remote_apply, "a.py", "e\n")
    assert ra.main(["snapshot", "--ref", "refs/x/s"]) == 0
    assert capsys.readouterr().out.strip() == git_remote_apply(repo_remote_apply, "rev-parse", "refs/x/s")

def test_main_failure(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert ra.main(["snapshot", "--ref", "refs/x/s"]) == 1
    assert len(capsys.readouterr().err.strip().splitlines()) == 1

def test_symlink_survives_start_commit_and_apply(repo_remote_apply):
    os.symlink("a.py", repo_remote_apply / "ln")
    git_remote_apply(repo_remote_apply, "add", "ln"); git_remote_apply(repo_remote_apply, "commit", "-qm", "ln")
    base = git_remote_apply(repo_remote_apply, "rev-parse", "HEAD")
    sha = ra.start_commit(str(repo_remote_apply), base, ["ln"], {}, "refs/x/start")
    assert git_remote_apply(repo_remote_apply, "ls-tree", sha, "ln").split()[0] == "120000"
    os.unlink(repo_remote_apply / "ln"); os.symlink("c.py", repo_remote_apply / "ln")
    stop = ra.snapshot(str(repo_remote_apply), "refs/x/stop")
    git_remote_apply(repo_remote_apply, "reset", "-q", "--hard", base)
    assert os.readlink(repo_remote_apply / "ln") == "a.py"
    r = ra.apply(str(repo_remote_apply), sha, stop, None)
    assert r["conflicts"] == [] and r["applied"] == ["ln"]
    assert (repo_remote_apply / "ln").is_symlink() and os.readlink(repo_remote_apply / "ln") == "c.py"

def test_executable_stays_executable(repo_remote_apply):
    start = git_remote_apply(repo_remote_apply, "rev-parse", "HEAD")
    put(repo_remote_apply, "run.sh", "#!/bin/sh\n"); os.chmod(repo_remote_apply / "run.sh", 0o755)
    stop = ra.snapshot(str(repo_remote_apply), "refs/x/stop")
    git_remote_apply(repo_remote_apply, "reset", "-q", "--hard", start); (repo_remote_apply / "run.sh").unlink()
    r = ra.apply(str(repo_remote_apply), start, stop, None)
    assert r["applied"] == ["run.sh"] and os.access(repo_remote_apply / "run.sh", os.X_OK)

def test_mode_only_change_is_applied(repo_remote_apply):
    start = git_remote_apply(repo_remote_apply, "rev-parse", "HEAD")
    os.chmod(repo_remote_apply / "a.py", 0o755)
    stop = ra.snapshot(str(repo_remote_apply), "refs/x/stop")
    git_remote_apply(repo_remote_apply, "reset", "-q", "--hard", start); os.chmod(repo_remote_apply / "a.py", 0o644)
    r = ra.apply(str(repo_remote_apply), start, stop, None)
    assert r["applied"] == ["a.py"] and r["conflicts"] == [] and os.access(repo_remote_apply / "a.py", os.X_OK)

def test_local_mode_changed_since_start_is_conflict(repo_remote_apply):
    start = git_remote_apply(repo_remote_apply, "rev-parse", "HEAD")
    put(repo_remote_apply, "a.py", "new\n"); os.chmod(repo_remote_apply / "a.py", 0o755)
    stop = ra.snapshot(str(repo_remote_apply), "refs/x/stop")
    git_remote_apply(repo_remote_apply, "reset", "-q", "--hard", start)
    put(repo_remote_apply, "a.py", "base\n"); os.chmod(repo_remote_apply / "a.py", 0o755)
    r = ra.apply(str(repo_remote_apply), start, stop, None)
    assert r["conflicts"] == ["a.py"] and r["applied"] == []
    assert (repo_remote_apply / "a.py").read_text() == "base\n"


# ---- test_remote_apply_symlink_1211
@pytest.fixture
def repo_remote_apply_symlink_1211(tmp_path):
    r = tmp_path / "repo"; r.mkdir()
    git_remote_apply(r, "init", "-q")
    for f in ("a.py", "c.py", "tool", "pkg/x.py", "pkg/sub/y.py"):
        put(r, f, "base\n")
    git_remote_apply(r, "add", "-A"); git_remote_apply(r, "commit", "-qm", "base")
    return r

def _pkg_becomes_file(repo):
    start = git_remote_apply(repo, "rev-parse", "HEAD")
    put(repo, "a.py", "stop-a\n")
    shutil.rmtree(repo / "pkg"); put(repo, "pkg", "now a file\n")
    stop = ra.snapshot(str(repo), "refs/x/stop")
    (repo / "pkg").unlink(); git_remote_apply(repo, "reset", "-q", "--hard", start)
    return start, stop

def test_file_becomes_symlink_after_another_write(repo_remote_apply_symlink_1211):
    start = git_remote_apply(repo_remote_apply_symlink_1211, "rev-parse", "HEAD")
    put(repo_remote_apply_symlink_1211, "a.py", "stop-a\n")
    (repo_remote_apply_symlink_1211 / "c.py").unlink(); os.symlink("a.py", repo_remote_apply_symlink_1211 / "c.py")
    stop = ra.snapshot(str(repo_remote_apply_symlink_1211), "refs/x/stop")
    (repo_remote_apply_symlink_1211 / "c.py").unlink(); git_remote_apply(repo_remote_apply_symlink_1211, "reset", "-q", "--hard", start)
    assert (repo_remote_apply_symlink_1211 / "c.py").is_file() and not (repo_remote_apply_symlink_1211 / "c.py").is_symlink()
    r = ra.apply(str(repo_remote_apply_symlink_1211), start, stop, None)
    assert r == {"applied": ["a.py", "c.py"], "skipped": [], "conflicts": []}
    assert (repo_remote_apply_symlink_1211 / "a.py").read_text() == "stop-a\n"
    assert (repo_remote_apply_symlink_1211 / "c.py").is_symlink() and os.readlink(repo_remote_apply_symlink_1211 / "c.py") == "a.py"

def test_folder_becomes_file(repo_remote_apply_symlink_1211):
    start, stop = _pkg_becomes_file(repo_remote_apply_symlink_1211)
    r = ra.apply(str(repo_remote_apply_symlink_1211), start, stop, None)
    assert r == {"applied": ["a.py", "pkg", "pkg/sub/y.py", "pkg/x.py"], "skipped": [], "conflicts": []}
    assert (repo_remote_apply_symlink_1211 / "pkg").is_file() and (repo_remote_apply_symlink_1211 / "pkg").read_text() == "now a file\n"
    assert (repo_remote_apply_symlink_1211 / "a.py").read_text() == "stop-a\n"

def test_folder_holding_an_untracked_file_is_conflict(repo_remote_apply_symlink_1211):
    start, stop = _pkg_becomes_file(repo_remote_apply_symlink_1211)
    put(repo_remote_apply_symlink_1211, "pkg/local.txt", "mine\n")
    r = ra.apply(str(repo_remote_apply_symlink_1211), start, stop, None)
    assert r == {"applied": [], "skipped": [], "conflicts": ["pkg"]}
    assert (repo_remote_apply_symlink_1211 / "a.py").read_text() == "base\n"
    assert (repo_remote_apply_symlink_1211 / "pkg/x.py").read_text() == "base\n" and (repo_remote_apply_symlink_1211 / "pkg/local.txt").read_text() == "mine\n"

def test_untracked_file_where_a_folder_goes_is_conflict(repo_remote_apply_symlink_1211):
    start = git_remote_apply(repo_remote_apply_symlink_1211, "rev-parse", "HEAD")
    put(repo_remote_apply_symlink_1211, "a.py", "stop-a\n"); put(repo_remote_apply_symlink_1211, "lib/m.py", "m\n")
    stop = ra.snapshot(str(repo_remote_apply_symlink_1211), "refs/x/stop")
    git_remote_apply(repo_remote_apply_symlink_1211, "reset", "-q", "--hard", start); shutil.rmtree(repo_remote_apply_symlink_1211 / "lib")
    put(repo_remote_apply_symlink_1211, "lib", "local file\n")
    r = ra.apply(str(repo_remote_apply_symlink_1211), start, stop, None)
    assert r == {"applied": [], "skipped": [], "conflicts": ["lib/m.py"]}
    assert (repo_remote_apply_symlink_1211 / "a.py").read_text() == "base\n" and (repo_remote_apply_symlink_1211 / "lib").read_text() == "local file\n"

def test_tracked_file_becomes_folder(repo_remote_apply_symlink_1211):
    start = git_remote_apply(repo_remote_apply_symlink_1211, "rev-parse", "HEAD")
    (repo_remote_apply_symlink_1211 / "tool").unlink(); put(repo_remote_apply_symlink_1211, "tool/run.py", "run\n")
    stop = ra.snapshot(str(repo_remote_apply_symlink_1211), "refs/x/stop")
    shutil.rmtree(repo_remote_apply_symlink_1211 / "tool"); git_remote_apply(repo_remote_apply_symlink_1211, "reset", "-q", "--hard", start)
    r = ra.apply(str(repo_remote_apply_symlink_1211), start, stop, None)
    assert r == {"applied": ["tool", "tool/run.py"], "skipped": [], "conflicts": []}
    assert (repo_remote_apply_symlink_1211 / "tool/run.py").read_text() == "run\n"

def test_dangling_symlink_where_a_folder_goes_is_conflict(repo_remote_apply_symlink_1211):
    start = git_remote_apply(repo_remote_apply_symlink_1211, "rev-parse", "HEAD")
    put(repo_remote_apply_symlink_1211, "a.py", "stop-a\n"); put(repo_remote_apply_symlink_1211, "lib/m.py", "m\n")
    stop = ra.snapshot(str(repo_remote_apply_symlink_1211), "refs/x/stop")
    git_remote_apply(repo_remote_apply_symlink_1211, "reset", "-q", "--hard", start); shutil.rmtree(repo_remote_apply_symlink_1211 / "lib")
    os.symlink("nowhere", repo_remote_apply_symlink_1211 / "lib")
    r = ra.apply(str(repo_remote_apply_symlink_1211), start, stop, None)
    assert r == {"applied": [], "skipped": [], "conflicts": ["lib/m.py"]}
    assert (repo_remote_apply_symlink_1211 / "a.py").read_text() == "base\n" and os.readlink(repo_remote_apply_symlink_1211 / "lib") == "nowhere"

@pytest.mark.parametrize("copied", ["lib\n", "changed\n"])
def test_symlinked_folder_becomes_real_folder(repo_remote_apply_symlink_1211, copied):
    put(repo_remote_apply_symlink_1211, "lib/m.py", "lib\n"); os.symlink("lib", repo_remote_apply_symlink_1211 / "vendor")
    git_remote_apply(repo_remote_apply_symlink_1211, "add", "-A"); git_remote_apply(repo_remote_apply_symlink_1211, "commit", "-qm", "link")
    start = git_remote_apply(repo_remote_apply_symlink_1211, "rev-parse", "HEAD")
    (repo_remote_apply_symlink_1211 / "vendor").unlink(); put(repo_remote_apply_symlink_1211, "vendor/m.py", copied)
    stop = ra.snapshot(str(repo_remote_apply_symlink_1211), "refs/x/stop")
    shutil.rmtree(repo_remote_apply_symlink_1211 / "vendor"); git_remote_apply(repo_remote_apply_symlink_1211, "reset", "-q", "--hard", start)
    r = ra.apply(str(repo_remote_apply_symlink_1211), start, stop, None)
    assert r == {"applied": ["vendor", "vendor/m.py"], "skipped": [], "conflicts": []}
    assert not (repo_remote_apply_symlink_1211 / "vendor").is_symlink() and (repo_remote_apply_symlink_1211 / "vendor/m.py").read_text() == copied
    assert (repo_remote_apply_symlink_1211 / "lib/m.py").read_text() == "lib\n"

def test_second_apply_of_folder_becomes_symlink_keeps_the_target(repo_remote_apply_symlink_1211):
    start = git_remote_apply(repo_remote_apply_symlink_1211, "rev-parse", "HEAD")
    os.rename(repo_remote_apply_symlink_1211 / "pkg", repo_remote_apply_symlink_1211 / "moved"); os.symlink("moved", repo_remote_apply_symlink_1211 / "pkg")
    stop = ra.snapshot(str(repo_remote_apply_symlink_1211), "refs/x/stop")
    (repo_remote_apply_symlink_1211 / "pkg").unlink(); shutil.rmtree(repo_remote_apply_symlink_1211 / "moved"); git_remote_apply(repo_remote_apply_symlink_1211, "reset", "-q", "--hard", start)
    first = ra.apply(str(repo_remote_apply_symlink_1211), start, stop, None)
    assert first["conflicts"] == [] and os.readlink(repo_remote_apply_symlink_1211 / "pkg") == "moved"
    assert ra.apply(str(repo_remote_apply_symlink_1211), start, stop, None) == first
    assert (repo_remote_apply_symlink_1211 / "moved/x.py").read_text() == "base\n" and (repo_remote_apply_symlink_1211 / "moved/sub/y.py").read_text() == "base\n"

def test_new_file_under_a_symlinked_folder_whose_deletion_is_skipped_is_conflict(repo_remote_apply_symlink_1211):
    put(repo_remote_apply_symlink_1211, "lib/m.py", "lib\n"); os.symlink("lib", repo_remote_apply_symlink_1211 / "vendor")
    git_remote_apply(repo_remote_apply_symlink_1211, "add", "-A"); git_remote_apply(repo_remote_apply_symlink_1211, "commit", "-qm", "link")
    start = git_remote_apply(repo_remote_apply_symlink_1211, "rev-parse", "HEAD")
    (repo_remote_apply_symlink_1211 / "vendor").unlink(); put(repo_remote_apply_symlink_1211, "vendor/n.py", "new\n")
    stop = ra.snapshot(str(repo_remote_apply_symlink_1211), "refs/x/stop")
    shutil.rmtree(repo_remote_apply_symlink_1211 / "vendor"); git_remote_apply(repo_remote_apply_symlink_1211, "reset", "-q", "--hard", start)
    r = ra.apply(str(repo_remote_apply_symlink_1211), start, stop, ["vendor/n.py"])
    assert r == {"applied": [], "skipped": ["vendor"], "conflicts": ["vendor/n.py"]}
    assert not (repo_remote_apply_symlink_1211 / "lib/n.py").exists() and os.readlink(repo_remote_apply_symlink_1211 / "vendor") == "lib"

def test_folder_becomes_file_behind_a_symlinked_parent_is_conflict(repo_remote_apply_symlink_1211):
    put(repo_remote_apply_symlink_1211, "a/b/f", "f\n")
    git_remote_apply(repo_remote_apply_symlink_1211, "add", "-A"); git_remote_apply(repo_remote_apply_symlink_1211, "commit", "-qm", "nested")
    start = git_remote_apply(repo_remote_apply_symlink_1211, "rev-parse", "HEAD")
    put(repo_remote_apply_symlink_1211, "a.py", "stop-a\n")
    shutil.rmtree(repo_remote_apply_symlink_1211 / "a/b"); put(repo_remote_apply_symlink_1211, "a/b", "now a file\n")
    stop = ra.snapshot(str(repo_remote_apply_symlink_1211), "refs/x/stop")
    (repo_remote_apply_symlink_1211 / "a/b").unlink(); git_remote_apply(repo_remote_apply_symlink_1211, "reset", "-q", "--hard", start)
    os.rename(repo_remote_apply_symlink_1211 / "a", repo_remote_apply_symlink_1211 / "real"); os.symlink("real", repo_remote_apply_symlink_1211 / "a")
    r = ra.apply(str(repo_remote_apply_symlink_1211), start, stop, None)
    assert r == {"applied": [], "skipped": [], "conflicts": ["a/b"]}
    assert (repo_remote_apply_symlink_1211 / "a.py").read_text() == "base\n" and os.readlink(repo_remote_apply_symlink_1211 / "a") == "real"
    assert (repo_remote_apply_symlink_1211 / "real/b/f").read_text() == "f\n"

def test_new_file_under_a_deleted_symlink_behind_a_local_symlinked_parent_is_conflict(repo_remote_apply_symlink_1211):
    ext = repo_remote_apply_symlink_1211.parent / "ext"; ext.mkdir()
    os.symlink(str(ext), repo_remote_apply_symlink_1211 / "a_l_tmp"); os.makedirs(repo_remote_apply_symlink_1211 / "a"); os.rename(repo_remote_apply_symlink_1211 / "a_l_tmp", repo_remote_apply_symlink_1211 / "a/l")
    git_remote_apply(repo_remote_apply_symlink_1211, "add", "-A"); git_remote_apply(repo_remote_apply_symlink_1211, "commit", "-qm", "link")
    start = git_remote_apply(repo_remote_apply_symlink_1211, "rev-parse", "HEAD")
    (repo_remote_apply_symlink_1211 / "a/l").unlink(); put(repo_remote_apply_symlink_1211, "a/l/x", "new\n")
    stop = ra.snapshot(str(repo_remote_apply_symlink_1211), "refs/x/stop")
    shutil.rmtree(repo_remote_apply_symlink_1211 / "a/l"); git_remote_apply(repo_remote_apply_symlink_1211, "reset", "-q", "--hard", start)
    os.rename(repo_remote_apply_symlink_1211 / "a", repo_remote_apply_symlink_1211 / "real"); os.symlink("real", repo_remote_apply_symlink_1211 / "a")
    r = ra.apply(str(repo_remote_apply_symlink_1211), start, stop, None)
    assert r["applied"] == [] and r["conflicts"] == ["a/l/x"]
    assert not (ext / "x").exists() and os.readlink(repo_remote_apply_symlink_1211 / "real/l") == str(ext)

def _edit(*steps):
    def go(host):
        for s in steps:
            s(host)
        cgit(host, "add", "-A")
    return go

def _w_remote_apply_symlink_1211(rel, text):
    def go(host):
        (host / rel).parent.mkdir(parents=True, exist_ok=True)
        (host / rel).write_text(text)
    return go

def _vendor_start(env):
    (env.proj / "lib").mkdir()
    (env.proj / "lib/m.py").write_text("lib\n")
    os.symlink("lib", env.proj / "vendor")
    cgit(env.proj, "add", "-A"); cgit(env.proj, "commit", "-qm", "link")
    env.start = cgit(env.proj, "rev-parse", "HEAD")

def _relink(env, name):
    os.rename(env.proj / name, env.proj / "real"); os.symlink("real", env.proj / name)

def test_grant_dangling_symlink_where_a_folder_goes_is_conflict(env, capsys):
    collect_change(env, _edit(_w_remote_apply_symlink_1211("aaa.txt", "a\n"), _w_remote_apply_symlink_1211("lib/m.py", "m\n")))
    os.symlink("nowhere", env.proj / "lib")
    claim_remote_apply_symlink_1211(env, "aaa.txt", "lib/m.py")
    assert fleet_io.recollect(env.sd, "W2") == 3
    assert not (env.proj / "aaa.txt").exists() and os.readlink(env.proj / "lib") == "nowhere"
    assert "conflict: lib/m.py" in capsys.readouterr().out

def test_grant_symlinked_folder_at_a_parent_is_conflict(env, capsys):
    collect_change(env, _edit(_w_remote_apply_symlink_1211("aaa.txt", "a\n"), _w_remote_apply_symlink_1211("new/f.txt", "f\n")))
    (env.proj / "real").mkdir(); os.symlink("real", env.proj / "new")
    claim_remote_apply_symlink_1211(env, "aaa.txt", "new/f.txt")
    assert fleet_io.recollect(env.sd, "W2") == 3
    assert not (env.proj / "aaa.txt").exists() and not (env.proj / "real/f.txt").exists()
    assert "conflict: new/f.txt" in capsys.readouterr().out

def test_grant_edit_behind_a_symlinked_parent_is_conflict(env):
    collect_change(env, _edit(_w_remote_apply_symlink_1211("docs/n.md", "changed\n")))
    _relink(env, "docs")
    claim_remote_apply_symlink_1211(env, "docs/n.md")
    assert fleet_io.recollect(env.sd, "W2") == 3
    assert (env.proj / "real/n.md").read_text() == "n\n" and saved_dir(env).exists()

def test_grant_deletion_behind_a_symlinked_parent_deletes_nothing(env):
    collect_change(env, _edit(lambda h: (h / "docs/n.md").unlink()))
    _relink(env, "docs")
    claim_remote_apply_symlink_1211(env, "docs/n.md")
    assert fleet_io.recollect(env.sd, "W2") == 0
    assert (env.proj / "real/n.md").read_text() == "n\n" and not saved_dir(env).exists()

@pytest.mark.parametrize("copied", ["lib\n", "changed\n"])
def test_grant_symlinked_folder_becomes_real_folder(env, copied):
    _vendor_start(env)
    collect_change(env, _edit(lambda h: (h / "vendor").unlink(), _w_remote_apply_symlink_1211("vendor/m.py", copied)))
    claim_remote_apply_symlink_1211(env, "vendor", "vendor/m.py")
    assert fleet_io.recollect(env.sd, "W2") == 0
    assert not (env.proj / "vendor").is_symlink() and (env.proj / "vendor").is_dir()
    assert (env.proj / "vendor/m.py").read_text() == copied
    assert (env.proj / "lib/m.py").read_text() == "lib\n"

def test_grant_new_file_under_a_symlink_whose_deletion_is_unclaimed_is_conflict(env):
    _vendor_start(env)
    collect_change(env, _edit(lambda h: (h / "vendor").unlink(), _w_remote_apply_symlink_1211("vendor/n.py", "new\n")))
    claim_remote_apply_symlink_1211(env, "vendor/n.py")
    assert fleet_io.recollect(env.sd, "W2") == 3
    assert not (env.proj / "lib/n.py").exists() and os.readlink(env.proj / "vendor") == "lib"

def test_grant_folder_becomes_file_behind_a_symlinked_parent_is_conflict(env):
    (env.proj / "a/b").mkdir(parents=True); (env.proj / "a/b/f").write_text("f\n")
    cgit(env.proj, "add", "-A"); cgit(env.proj, "commit", "-qm", "nested")
    env.start = cgit(env.proj, "rev-parse", "HEAD")
    collect_change(env, _edit(lambda h: shutil.rmtree(h / "a/b"), _w_remote_apply_symlink_1211("a/b", "now a file\n")))
    _relink(env, "a")
    claim_remote_apply_symlink_1211(env, "a/b", "a/b/f")
    assert fleet_io.recollect(env.sd, "W2") == 3
    assert (env.proj / "real/b/f").read_text() == "f\n" and os.readlink(env.proj / "a") == "real"

def test_grant_new_file_under_a_deleted_symlink_behind_a_symlinked_parent_is_conflict(env):
    ext = env.proj.parent / "ext"; ext.mkdir()
    (env.proj / "a").mkdir(); os.symlink(str(ext), env.proj / "a/l")
    cgit(env.proj, "add", "-A"); cgit(env.proj, "commit", "-qm", "link")
    env.start = cgit(env.proj, "rev-parse", "HEAD")
    collect_change(env, _edit(lambda h: (h / "a/l").unlink(), _w_remote_apply_symlink_1211("a/l/x", "new\n")))
    _relink(env, "a")
    claim_remote_apply_symlink_1211(env, "a/l", "a/l/x")
    assert fleet_io.recollect(env.sd, "W2") == 3
    assert not (ext / "x").exists() and os.readlink(env.proj / "real/l") == str(ext)

# equal bytes behind a link that stays are not "already there": the link's later deletion would take them away
def test_grant_equal_content_behind_a_kept_symlink_keeps_the_saved_file(env, capsys):
    _vendor_start(env)
    collect_change(env, _edit(lambda h: (h / "vendor").unlink(), _w_remote_apply_symlink_1211("vendor/m.py", "lib\n")))
    claim_remote_apply_symlink_1211(env, "vendor/m.py")
    assert fleet_io.recollect(env.sd, "W2") == 3
    assert "conflict: vendor/m.py" in capsys.readouterr().out
    claim_remote_apply_symlink_1211(env, "vendor", "vendor/m.py")
    assert fleet_io.recollect(env.sd, "W2") == 0
    assert not (env.proj / "vendor").is_symlink() and (env.proj / "vendor/m.py").read_text() == "lib\n"

def test_apply_equal_content_behind_a_skipped_symlink_deletion_is_conflict(repo_remote_apply_symlink_1211):
    os.symlink("pkg", repo_remote_apply_symlink_1211 / "vendor")
    git_remote_apply(repo_remote_apply_symlink_1211, "add", "-A"); git_remote_apply(repo_remote_apply_symlink_1211, "commit", "-qm", "link")
    start = git_remote_apply(repo_remote_apply_symlink_1211, "rev-parse", "HEAD")
    (repo_remote_apply_symlink_1211 / "vendor").unlink(); put(repo_remote_apply_symlink_1211, "vendor/x.py", "base\n")
    stop = ra.snapshot(str(repo_remote_apply_symlink_1211), "refs/x/stop")
    shutil.rmtree(repo_remote_apply_symlink_1211 / "vendor"); git_remote_apply(repo_remote_apply_symlink_1211, "reset", "-q", "--hard", start)
    r = ra.apply(str(repo_remote_apply_symlink_1211), start, stop, ["vendor/x.py"])
    assert r["applied"] == [] and r["conflicts"] == ["vendor/x.py"]
    assert os.readlink(repo_remote_apply_symlink_1211 / "vendor") == "pkg"


# ---- test_remote_node_modules_1419
# #1419: a run through `maxapp remote` ships no node_modules link in its tree.
pytestmark_remote_node_modules_1419 = pytest.mark.skipif(os.name == "nt", reason="posix symlinks and sh scripts")

OK = "Tests  1 passed (1)"

REMOTE = "maxapp remote --timeout 40 'bun test'"

REMOTE_FILE = "maxapp remote --timeout 40 --kind file 'bun test {files}'"

LINKS = ("node_modules", "web/node_modules")

def clean_env(tmp_path):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("SUPERLITE_FLEET_") and k not in ("SUPERLITE_STATE_DIR", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(PATH=f"{tmp_path / 'bin'}{os.pathsep}{env['PATH']}", FAKE_LOG=str(tmp_path / "shipped.log"), PYTHONIOENCODING="utf-8")
    return env

def fake_bin(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in (("maxapp", 'git ls-files -co --exclude-standard >> "$FAKE_LOG"\n'), ("npx", "")):
        exe = bindir / name
        exe.write_text(f"#!/bin/sh\n{body}echo '{OK}'\n", encoding="utf-8")
        exe.chmod(0o755)

def set_command(root, test, test_file):
    data = {"language": "typescript", "test": test, "test_file": test_file, "isolate": True, "lock": False}
    (root / ".superlite/test-cmd.json").write_text(json.dumps(data), encoding="utf-8")

def project(x, tmp_path, test=REMOTE, test_file=REMOTE_FILE, deps=False):
    fake_bin(tmp_path)
    (x / "src").mkdir(parents=True, exist_ok=True)
    (x / "src/a.test.ts").write_text("// t\n", encoding="utf-8")
    (x / "web").mkdir()
    pkg = {"devDependencies": {"vitest": "1"}} if deps else {}
    (x / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
    (x / "web/package.json").write_text("{}", encoding="utf-8")
    (x / ".gitignore").write_text(".superlite/\nnode_modules/\n", encoding="utf-8")
    (x / "docs").mkdir()
    make_plan(x / "docs", [{"id": "T1", "owns": "src/a.test.ts"}], name="p.md")
    (x / ".superlite").mkdir()
    set_command(x, test, test_file)

def install(x):
    for d in LINKS:
        (x / d).mkdir(parents=True)
        (x / d / "marker.txt").write_text(d, encoding="utf-8")

def mutation(tmp_path, **kw):
    x = tmp_path / "x"
    x.mkdir()
    git_run_tests_plan_fallback(x, "init", "-q")
    project(x, tmp_path, **kw)
    git_run_tests_plan_fallback(x, "add", "-A")
    git_run_tests_plan_fallback(x, "commit", "-q", "-m", "init")
    install(x)
    tree = x / ".superlite/mutate/rev-T1"
    git_run_tests_plan_fallback(x, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
    return x, tree

def run_remote_node_modules_1419(tmp_path, cwd, *args, x=None):
    plan = str((x or cwd) / "docs/p.md")
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, "--plan", plan, *args], capture_output=True, text=True,
                          cwd=cwd, env=clean_env(tmp_path), timeout=120)

def shipped(tmp_path):
    return (tmp_path / "shipped.log").read_text(encoding="utf-8").splitlines()

def assert_no_links(tmp_path, tree):
    assert shipped(tmp_path), "the fake maxapp did not run"
    assert not [ln for ln in shipped(tmp_path) if ln in LINKS]
    for d in LINKS:
        assert not (tree / d).is_symlink()
    untracked = subprocess.run(["git", "-C", str(tree), "ls-files", "-o", "--exclude-standard"], capture_output=True, text=True, check=True,
                               env=clean_env(tmp_path)).stdout
    assert "node_modules" not in untracked

def assert_root_kept(x):
    for d in LINKS:
        assert (x / d).is_dir() and not (x / d).is_symlink()
        assert (x / d / "marker.txt").read_text(encoding="utf-8") == d

def link_by_hand(x, tree):
    rt.link_node_modules(x, tree, {"setup": "", "command": "bun test"})
    for d in LINKS:
        assert (tree / d).is_symlink()

@_marks(pytestmark_remote_node_modules_1419)
def test_mutation_tree_remote_run_ships_no_link(tmp_path):
    x, tree = mutation(tmp_path)
    cp = run_remote_node_modules_1419(tmp_path, tree, "--full", x=x)
    assert cp.returncode == 0, cp.stderr
    assert_no_links(tmp_path, tree)

@_marks(pytestmark_remote_node_modules_1419)
def test_mutation_tree_remote_run_removes_earlier_links(tmp_path):
    x, tree = mutation(tmp_path)
    link_by_hand(x, tree)
    cp = run_remote_node_modules_1419(tmp_path, tree, "--full", x=x)
    assert cp.returncode == 0, cp.stderr
    assert_no_links(tmp_path, tree)
    assert_root_kept(x)
    assert "run_tests: removed 2 node_modules link(s) in rev-T1: maxapp remote would ship them (#1419)" in cp.stderr.splitlines()

def task_run(tmp_path, x):
    return run_remote_node_modules_1419(tmp_path, x, "--fast", "src/a.test.ts", "--task", "T1")

@_marks(pytestmark_remote_node_modules_1419)
def test_task_tree_remote_run_ships_no_link(tmp_path):
    x, _ = mutation(tmp_path)
    cp = task_run(tmp_path, x)
    assert cp.returncode == 0, cp.stderr
    assert_no_links(tmp_path, x / ".superlite/trees/T1")

@_marks(pytestmark_remote_node_modules_1419)
def test_task_tree_remote_run_removes_earlier_links(tmp_path):
    x, _ = mutation(tmp_path, test_file="npx vitest run {files}")
    tree = x / ".superlite/trees/T1"
    cp = task_run(tmp_path, x)
    assert cp.returncode == 0, cp.stderr
    for d in LINKS:
        assert (tree / d).is_symlink()
    set_command(x, REMOTE, REMOTE_FILE)
    cp = task_run(tmp_path, x)
    assert cp.returncode == 0, cp.stderr
    assert_no_links(tmp_path, tree)
    assert_root_kept(x)

@_marks(pytestmark_remote_node_modules_1419)
def test_fast_local_run_links_and_full_remote_run_unlinks(tmp_path):
    x, tree = mutation(tmp_path, test_file="npx vitest run {files}")
    for args, linked in ((("--fast", "src/a.test.ts"), True), (("--full",), False), (("--fast", "src/a.test.ts"), True)):
        cp = run_remote_node_modules_1419(tmp_path, tree, *args, x=x)
        assert cp.returncode == 0, cp.stderr
        assert [(tree / d).is_symlink() for d in LINKS] == [linked, linked], args

@_marks(pytestmark_remote_node_modules_1419)
def test_unlink_keeps_real_folder_and_other_link(tmp_path):
    x, tree = mutation(tmp_path)
    (tree / "node_modules").mkdir()
    (tree / "node_modules/own.txt").write_text("own", encoding="utf-8")
    other = tmp_path / "elsewhere"
    other.mkdir()
    os.symlink(str(other), tree / "web/node_modules")
    assert rt.unlink_node_modules(x, tree) is False
    assert (tree / "node_modules/own.txt").is_file()
    assert (tree / "web/node_modules").is_symlink()

@_marks(pytestmark_remote_node_modules_1419)
def test_unlink_removes_dangling_link(tmp_path):
    x, tree = mutation(tmp_path)
    link_by_hand(x, tree)
    shutil.rmtree(x / "node_modules")
    assert rt.unlink_node_modules(x, tree) is True
    assert not (tree / "node_modules").is_symlink()

@_marks(pytestmark_remote_node_modules_1419)
def test_unlink_removes_link_of_a_folder_without_package_json(tmp_path):
    x, tree = mutation(tmp_path)
    link_by_hand(x, tree)
    (tree / "web/package.json").unlink()
    assert rt.unlink_node_modules(x, tree) is True
    assert not (tree / "web/node_modules").is_symlink()
    assert_root_kept(x)

@_marks(pytestmark_remote_node_modules_1419)
def test_background_fast_local_run_passes_the_install_guard(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    git_run_tests_plan_fallback(main, "init", "-q")
    git_run_tests_plan_fallback(main, "commit", "-q", "--allow-empty", "-m", "root")
    x = tmp_path / "project"
    git_run_tests_plan_fallback(main, "worktree", "add", "-q", "--detach", str(x), "HEAD")
    project(x, tmp_path, test_file="npx vitest run {files}", deps=True)
    git_run_tests_plan_fallback(x, "add", "-A")
    git_run_tests_plan_fallback(x, "commit", "-q", "-m", "init")
    install(x)
    tree = x / ".superlite/mutate/rev-T1"
    git_run_tests_plan_fallback(x, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
    cp = run_remote_node_modules_1419(tmp_path, tree, "--fast", "src/a.test.ts", "--background", x=x)
    assert "node_modules missing" not in cp.stderr
    assert cp.returncode == 0, cp.stderr
    summary = next(ln for ln in cp.stdout.splitlines() if ln.startswith("summary: "))[len("summary: "):]
    waited = run_remote_node_modules_1419(tmp_path, tree, "--wait", summary, x=x)
    assert waited.returncode == 0, waited.stderr


# ---- test_render_edit_547
# #547: `sl render_edit` records a lead's throwaway render-check edits so the guard allows them until `restore`.
PLAN_render_edit_547 = "# Plan\n\n### T3 seed\n**Owns:** Demo/Owned.swift\n**Tests:** fast\n"

def repo_render_edit_547(tmp_path, monkeypatch):
    r = tmp_path / "repo"
    (r / "Demo").mkdir(parents=True)
    for cmd in (["init", "-q"], ["config", "user.email", "a@b.c"], ["config", "user.name", "n"]):
        subprocess.run(["git", "-C", str(r), *cmd], check=True)
    (r / "Demo" / "Seed.swift").write_text("let a = 1\n", encoding="utf-8")
    (r / "Demo" / "Owned.swift").write_text("let o = 1\n", encoding="utf-8")
    (r / "plan.md").write_text(PLAN_render_edit_547, encoding="utf-8")
    subprocess.run(["git", "-C", str(r), "add", "."], check=True)
    subprocess.run(["git", "-C", str(r), "commit", "-qm", "init"], check=True)
    (r / ".superlite").mkdir()
    monkeypatch.chdir(r)
    return r

def test_start_records_and_restore_reverts(tmp_path, monkeypatch, capsys):
    r = repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/Seed.swift"]) == 0
    f = r / ".superlite" / "render-edits.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    assert data["files"] == {"Demo/Seed.swift": {"existed": True}}
    assert isinstance(data["started"], (int, float))
    assert f.read_text(encoding="utf-8") == json.dumps(data, indent=1, sort_keys=True)
    assert render_edit.applied(r / ".superlite") == ["Demo/Seed.swift"]
    (r / "Demo" / "Seed.swift").write_text("let a = 99\n", encoding="utf-8")
    capsys.readouterr()
    assert render_edit.main(["restore"]) == 0
    assert "restored Demo/Seed.swift" in capsys.readouterr().out
    assert (r / "Demo" / "Seed.swift").read_text(encoding="utf-8") == "let a = 1\n"
    assert render_edit.applied(r / ".superlite") == []

def test_new_file_is_deleted_on_restore(tmp_path, monkeypatch, capsys):
    r = repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/New.swift"]) == 0
    assert json.loads((r / ".superlite" / "render-edits.json").read_text(encoding="utf-8"))["files"] == {
        "Demo/New.swift": {"existed": False}}
    (r / "Demo" / "New.swift").write_text("x\n", encoding="utf-8")
    assert render_edit.main(["restore", "Demo/New.swift"]) == 0
    assert not (r / "Demo" / "New.swift").exists()
    assert render_edit.applied(r / ".superlite") == []

def test_refuses_dirty_file(tmp_path, monkeypatch, capsys):
    r = repo_render_edit_547(tmp_path, monkeypatch)
    (r / "Demo" / "Seed.swift").write_text("dirty\n", encoding="utf-8")
    assert render_edit.main(["start", "Demo/Seed.swift"]) == 2
    assert "has uncommitted changes" in capsys.readouterr().err
    assert render_edit.applied(r / ".superlite") == []

def test_refuses_task_owned_file(tmp_path, monkeypatch, capsys):
    r = repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/Owned.swift", "--plan", str(r / "plan.md")]) == 2
    assert "owned by T3" in capsys.readouterr().err
    (r / ".superlite" / "stable.json").write_text(json.dumps({"plan": str(r / "plan.md")}), encoding="utf-8")
    assert render_edit.main(["start", "Demo/Owned.swift"]) == 2
    assert "owned by T3" in capsys.readouterr().err

def test_refuses_outside_root_and_protected(tmp_path, monkeypatch, capsys):
    r = repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main(["start", "../x"]) == 2
    assert "outside" in capsys.readouterr().err
    assert render_edit.main(["start", ".superlite/orchestrator.json"]) == 2
    assert "protected" in capsys.readouterr().err
    assert render_edit.applied(r / ".superlite") == []

def test_status_exit_1_when_applied(tmp_path, monkeypatch, capsys):
    r = repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main(["status"]) == 0
    render_edit.main(["start", "Demo/Seed.swift"])
    capsys.readouterr()
    assert render_edit.main(["status"]) == 1
    assert "Demo/Seed.swift" in capsys.readouterr().out

def test_no_args_prints_usage(tmp_path, monkeypatch, capsys):
    repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main([]) == 2
    assert "usage" in capsys.readouterr().err.lower()

def test_failed_restore_keeps_progress_and_restart_resets_started(tmp_path, monkeypatch, capsys):
    r = repo_render_edit_547(tmp_path, monkeypatch)
    f = r / ".superlite" / "render-edits.json"
    f.write_text(json.dumps({"files": {"Demo/Seed.swift": {"existed": True}, "Demo/Zzz.swift": {"existed": True}},
                             "started": 1}), encoding="utf-8")
    (r / "Demo" / "Seed.swift").write_text("x\n", encoding="utf-8")
    assert render_edit.main(["restore"]) == 2
    assert render_edit.applied(r / ".superlite") == ["Demo/Zzz.swift"]
    f.write_text(json.dumps({"files": {}, "started": 1}), encoding="utf-8")
    assert render_edit.main(["start", "Demo/Seed.swift"]) == 0
    assert json.loads(f.read_text(encoding="utf-8"))["started"] > 1

def test_folder_and_glob_owns_refuse_inner_file_f_t7_1(tmp_path, monkeypatch, capsys):
    r = repo_render_edit_547(tmp_path, monkeypatch)
    (r / "plan2.md").write_text("# Plan\n\n### T3 seed\n**Owns:** Demo/\n**Tests:** fast\n", encoding="utf-8")
    assert render_edit.main(["start", "Demo/Seed.swift", "--plan", str(r / "plan2.md")]) == 2
    assert "owned by T3" in capsys.readouterr().err
    (r / "plan3.md").write_text("# Plan\n\n### T4 seed\n**Owns:** Demo/*.swift\n**Tests:** fast\n", encoding="utf-8")
    assert render_edit.main(["start", "Demo/Seed.swift", "--plan", str(r / "plan3.md")]) == 2
    assert "owned by T4" in capsys.readouterr().err

def test_record_goes_to_bound_run_folder_f_t7_2(tmp_path, monkeypatch, capsys):
    r = repo_render_edit_547(tmp_path, monkeypatch)
    run = tmp_path / "bound"
    run.mkdir()
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(run))
    assert render_edit.main(["start", "Demo/Seed.swift"]) == 0
    assert (run / "render-edits.json").exists()
    assert not (r / ".superlite" / "render-edits.json").exists()
    assert render_edit.main(["restore"]) == 0
    assert render_edit.applied(run) == []

def test_refuses_symlink_and_hard_link(tmp_path, monkeypatch, capsys):
    import os
    r = repo_render_edit_547(tmp_path, monkeypatch)
    os.symlink(r / "Demo" / "Seed.swift", r / "Demo" / "Sym.swift")
    assert render_edit.main(["start", "Demo/Sym.swift"]) == 2
    assert "is a link" in capsys.readouterr().err
    os.link(r / "Demo" / "Seed.swift", r / "Demo" / "Hard.swift")
    assert render_edit.main(["start", "Demo/Seed.swift"]) == 2
    assert "is a link" in capsys.readouterr().err


# ---- test_render_edit_verify_1507
# #1507: `sl render_edit verify` names each recorded throwaway a `maxapp remote` run would leave behind.
def _exclude(r, *lines):
    p = r / ".git" / "info" / "exclude"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(x + "\n" for x in lines), encoding="utf-8")

def _env_render_edit_verify_1507(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)

def test_verify_nothing_recorded(tmp_path, monkeypatch, capsys):
    _env_render_edit_verify_1507(monkeypatch)
    repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "nothing recorded\n"

def test_verify_new_file_sent(tmp_path, monkeypatch, capsys):
    _env_render_edit_verify_1507(monkeypatch)
    r = repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/driver.mjs"]) == 0
    (r / "Demo" / "driver.mjs").write_text("x\n", encoding="utf-8")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/driver.mjs\n"

def test_verify_names_ignore_rule(tmp_path, monkeypatch, capsys):
    _env_render_edit_verify_1507(monkeypatch)
    r = repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/driver.mjs"]) == 0
    (r / "Demo" / "driver.mjs").write_text("x\n", encoding="utf-8")
    _exclude(r, "# local", "driver.mjs")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 1
    assert capsys.readouterr().out == "not sent Demo/driver.mjs: ignored by .git/info/exclude:2:driver.mjs\n"

def test_verify_tracked_file_sent_despite_exclude(tmp_path, monkeypatch, capsys):
    _env_render_edit_verify_1507(monkeypatch)
    r = repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/Seed.swift"]) == 0
    (r / "Demo" / "Seed.swift").write_text("let a = 2\n", encoding="utf-8")
    _exclude(r, "Seed.swift")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/Seed.swift\n"

def test_verify_absent_and_mixed(tmp_path, monkeypatch, capsys):
    _env_render_edit_verify_1507(monkeypatch)
    r = repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/a.mjs", "Demo/b.mjs", "Demo/c.mjs"]) == 0
    (r / "Demo" / "a.mjs").write_text("a\n", encoding="utf-8")
    (r / "Demo" / "b.mjs").write_text("b\n", encoding="utf-8")
    (r / ".gitignore").write_text("b.mjs\n", encoding="utf-8")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 1
    assert capsys.readouterr().out == (
        "sent Demo/a.mjs\n"
        "not sent Demo/b.mjs: ignored by .gitignore:1:b.mjs\n"
        "absent Demo/c.mjs\n")

def test_verify_glob_name_literal(tmp_path, monkeypatch, capsys):
    _env_render_edit_verify_1507(monkeypatch)
    r = repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/a[b].mjs"]) == 0
    (r / "Demo" / "a[b].mjs").write_text("x\n", encoding="utf-8")
    (r / "Demo" / "ab.mjs").write_text("y\n", encoding="utf-8")
    _exclude(r, "Demo/ab.mjs")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/a[b].mjs\n"

def test_verify_plan_flag_reads_that_run(tmp_path, monkeypatch, capsys):
    _env_render_edit_verify_1507(monkeypatch)
    r = repo_render_edit_547(tmp_path, monkeypatch)
    run = tmp_path / "bound"
    run.mkdir()
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(run))
    assert render_edit.main(["start", "Demo/ok.mjs"]) == 0  # the default folder: a sent file
    (r / ".superlite" / "stable.json").write_text("{}", encoding="utf-8")  # the plan's run folder
    monkeypatch.delenv("SUPERLITE_STATE_DIR")
    assert render_edit.main(["start", "Demo/driver.mjs", "--plan", str(r / "plan.md")]) == 0
    (r / "Demo" / "ok.mjs").write_text("x\n", encoding="utf-8")
    (r / "Demo" / "driver.mjs").write_text("x\n", encoding="utf-8")
    _exclude(r, "driver.mjs")
    capsys.readouterr()
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(run))
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/ok.mjs\n"
    assert render_edit.main(["verify", "--plan", str(r / "plan.md")]) == 1
    assert capsys.readouterr().out.startswith("not sent Demo/driver.mjs: ignored by ")

def test_verify_linked_worktree_common_exclude(tmp_path, monkeypatch, capsys):
    _env_render_edit_verify_1507(monkeypatch)
    r = repo_render_edit_547(tmp_path, monkeypatch)
    wt = tmp_path / "wt"
    subprocess.run(["git", "-C", str(r), "worktree", "add", "-q", "--detach", str(wt)], check=True)
    (wt / ".superlite").mkdir()
    monkeypatch.chdir(wt)
    assert render_edit.main(["start", "Demo/driver.mjs"]) == 0
    (wt / "Demo" / "driver.mjs").write_text("x\n", encoding="utf-8")
    _exclude(r, "driver.mjs")  # the common .git/info/exclude
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("not sent Demo/driver.mjs: ignored by ")
    assert "info/exclude:1:driver.mjs" in out

def test_verify_unreadable_record_fails(tmp_path, monkeypatch, capsys):
    _env_render_edit_verify_1507(monkeypatch)
    r = repo_render_edit_547(tmp_path, monkeypatch)
    (r / ".superlite" / "render-edits.json").write_text('{"files": {"Demo/a.mj', encoding="utf-8")
    assert render_edit.main(["verify"]) == 2
    err = capsys.readouterr().err
    assert "cannot read" in err and "render-edits.json" in err
    (r / ".superlite" / "render-edits.json").write_text('{"files": {}}', encoding="utf-8")
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "nothing recorded\n"

def test_verify_nested_repository_sent(tmp_path, monkeypatch, capsys):
    _env_render_edit_verify_1507(monkeypatch)
    r = repo_render_edit_547(tmp_path, monkeypatch)
    sub = r / "Demo" / "sub"
    sub.mkdir()
    subprocess.run(["git", "-C", str(sub), "init", "-q"], check=True)
    assert render_edit.main(["start", "Demo/sub/x.mjs"]) == 0
    (sub / "x.mjs").write_text("x\n", encoding="utf-8")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/sub/x.mjs\n"
    _exclude(r, "Demo/sub/")
    assert render_edit.main(["verify"]) == 1
    assert capsys.readouterr().out.startswith("not sent Demo/sub/x.mjs: ignored by ")

def test_verify_carriage_return_name(tmp_path, monkeypatch, capsys):
    _env_render_edit_verify_1507(monkeypatch)
    r = repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/c\rr.mjs"]) == 0
    (r / "Demo" / "c\rr.mjs").write_text("x\n", encoding="utf-8")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/c\rr.mjs\n"

def test_verify_outside_git(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert render_edit.main(["verify"]) == 2
    assert "not inside a git repository" in capsys.readouterr().err

def test_usage_names_verify(tmp_path, monkeypatch, capsys):
    repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main(["bogus"]) == 2
    assert "verify" in capsys.readouterr().err

def test_verify_nested_repository_sent_despite_exclude_line(tmp_path, monkeypatch, capsys):
    _env_render_edit_verify_1507(monkeypatch)
    r = repo_render_edit_547(tmp_path, monkeypatch)
    sub = r / "Demo" / "sub"
    sub.mkdir()
    subprocess.run(["git", "-C", str(sub), "init", "-q"], check=True)
    assert render_edit.main(["start", "Demo/sub/x.mjs"]) == 0
    (sub / "x.mjs").write_text("x\n", encoding="utf-8")
    _exclude(r, "Demo/sub/x.mjs")
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 0
    assert capsys.readouterr().out == "sent Demo/sub/x.mjs\n"

def test_verify_ancestor_lookup_failure_exit_2(tmp_path, monkeypatch, capsys):
    _env_render_edit_verify_1507(monkeypatch)
    r = repo_render_edit_547(tmp_path, monkeypatch)
    assert render_edit.main(["start", "Demo/driver.mjs"]) == 0
    (r / "Demo" / "driver.mjs").write_text("x\n", encoding="utf-8")
    _exclude(r, "driver.mjs")
    real = render_edit._gitb

    def fake(root, *args, **kw):
        if "--cached" not in args and "ls-files" in args:
            return subprocess.CompletedProcess(args, 128, b"", b"fatal: x")
        return real(root, *args, **kw)

    monkeypatch.setattr(render_edit, "_gitb", fake)
    capsys.readouterr()
    assert render_edit.main(["verify"]) == 2
    assert "git ls-files failed" in capsys.readouterr().err

def test_verify_rejects_bad_arguments(tmp_path, monkeypatch, capsys):
    _env_render_edit_verify_1507(monkeypatch)
    repo_render_edit_547(tmp_path, monkeypatch)
    for bad in (["verify", "--plan"], ["verify", "--plna", "x"], ["verify", "extra"]):
        assert render_edit.main(bad) == 2
        assert render_edit.USAGE in capsys.readouterr().err


# ---- test_task_also_edit_745
# #745: a task's Also-touches files are named as editable in `sl task` and in the fleet task message, never under `Do not touch`.
LINE = task_task_also_edit_745.also_line(["src/b.py"])

def block(tid, owns, also=""):
    extra = f"**Also-touches:** {also}\n" if also else ""
    return f"### {tid} · task {tid} · Complexity 2 · Est. context 20k\n\n**Owns:** {owns}\n{extra}**Tests:** fast\n\n"

def write_task_also_edit_745(tmp_path, t3_also="", body_extra=""):
    plan = tmp_path / "plan.md"
    plan.write_text(
        "# Plan\n\n" + block("T1", "`src/a.py`, `tests/test_a.py`", "`src/b.py`") + block("T2", "`src/b.py`, `tests/test_b.py`")
        + block("T3", "`src/c.py`", t3_also) + body_extra,
        encoding="utf-8",
    )
    return str(plan)

def test_message_lists_also_touches(tmp_path):
    plan = write_task_also_edit_745(tmp_path)
    lines = fleet_io.task_message(plan, ["T1"], "/sl/sl", "/sl", tier="haiku").splitlines()
    i = lines.index("Owns: src/a.py, tests/test_a.py")
    assert lines[i + 1] == LINE
    assert lines[i + 2] == "Do not touch: tests/test_b.py, src/c.py"

def test_haiku_message_and_sl_task(tmp_path, capsys):
    plan = write_task_also_edit_745(tmp_path)
    msg = fleet_io.task_message(plan, ["T1"], "/sl/sl", "/sl", tier="haiku")
    assert msg.splitlines().count(LINE) == 2
    out = task_task_also_edit_745.render(plan_tools.Plan.load(plan), "T1").splitlines()
    assert out[out.index(LINE) - 1] == ""
    assert out[out.index(LINE) - 2] == "**Tests:** fast"
    task_task_also_edit_745.main(["T1", "--plan", plan])
    assert LINE in capsys.readouterr().out.splitlines()

def test_plain_task_unchanged(tmp_path):
    plan = write_task_also_edit_745(tmp_path)
    msg = fleet_io.task_message(plan, ["T2"], "/sl/sl", "/sl", tier="haiku")
    assert not [ln for ln in msg.splitlines() if ln.startswith("Also edit:")]
    assert "Do not touch: src/a.py, tests/test_a.py, src/c.py" in msg.splitlines()
    assert not [ln for ln in task_task_also_edit_745.render(plan_tools.Plan.load(plan), "T2").splitlines() if ln.startswith("Also edit:")]

def test_batch_unions_also_touches(tmp_path):
    plan = write_task_also_edit_745(tmp_path, t3_also="src/b.py, src/a.py")
    lines = fleet_io.task_message(plan, ["T1", "T3"], "/sl/sl", "/sl").splitlines()
    assert "Owns: src/a.py, tests/test_a.py, src/c.py" in lines
    assert lines.count(LINE) == 1
    assert "Do not touch: any other file (1 files belong to other tasks; the prime's task list names their owners)" in lines

def test_also_touches_parse(tmp_path):
    plan = write_task_also_edit_745(tmp_path, t3_also="src/{b,d}.py")
    pl = plan_tools.Plan.load(plan)
    assert task_task_also_edit_745.also_touches(pl.by_id["T3"]) == ["src/b.py", "src/d.py"]
    plan2 = write_task_also_edit_745(tmp_path, t3_also="src/b.py, src/c.py, src/b.py")
    assert task_task_also_edit_745.also_touches(plan_tools.Plan.load(plan2).by_id["T3"]) == ["src/b.py"]
    fenced = write_task_also_edit_745(tmp_path, body_extra="```\n**Also-touches:** src/x.py\n```\n")
    t = plan_tools.Plan.load(fenced).by_id["T3"]
    assert task_task_also_edit_745.also_touches(t) == []

def test_module_docstring_names_also_touches():
    assert "also_touches" in task_task_also_edit_745.__doc__ and "Also edit:" in task_task_also_edit_745.__doc__


# ---- test_task_message_claims_1156
# A ledger `Ruling: Tn also commits F - why` line puts F on Tn's message as `Also edit (claimed):`, never under `Do not touch` (#1156).
CLAIMED = "Also edit (claimed): a.py (ruled to this task in the run's ledger by commit_task --claim or --also; commit_task commits them with this task)"

def ledger_task_message_claims_1156(tmp_path, *lines):
    p = tmp_path / "progress.md"
    p.write_text("".join(f"- Ruling: {ln}\n" for ln in lines), encoding="utf-8")
    return p

def plan_of(tmp_path, t7=None):
    return make_plan(tmp_path, [{"id": "T5", "owns": "a.py"}, {"id": "T7", "owns": "b.py", **(t7 or {})}])

def test_claimed_files_reads_ruling_lines(tmp_path):
    lg = ledger_task_message_claims_1156(tmp_path, "T7 also commits Sources/FakeStore.swift - T7 adds members")
    assert io.claimed_files(lg, ["T7"]) == ["Sources/FakeStore.swift"]
    assert io.claimed_files(lg, ["T5"]) == []
    assert io.claimed_files(tmp_path / "missing.md", ["T7"]) == []
    lg = ledger_task_message_claims_1156(tmp_path, "T7 also commits a.py - x", "T7 also commits dir/ - y", "T7 also commits a.py - x", "T5 also commits c.py - z")
    assert io.claimed_files(lg, ["T7"]) == ["a.py", "dir/"]
    assert io.claimed_files(lg, ["T5", "T7"]) == ["a.py", "dir/", "c.py"] or set(io.claimed_files(lg, ["T5", "T7"])) == {"a.py", "dir/", "c.py"}

def test_claimed_file_goes_on_its_own_also_edit_line(tmp_path):
    plan = plan_of(tmp_path); lg = ledger_task_message_claims_1156(tmp_path, "T7 also commits a.py - x")
    for tier in ("sonnet", "haiku"):
        m = io.task_message(plan, ["T7"], "/sl/sl", "/sl", tier, ledger=lg).split("\n")
        i = next(k for k, ln in enumerate(m) if ln.startswith("Owns:"))
        assert m[i + 1] == CLAIMED
        if tier == "haiku":
            assert "a.py" not in next(ln for ln in m if ln.startswith("Do not touch:"))
    plan = plan_of(tmp_path, {"features": "x"})
    text = plan.read_text().replace("**Owns:** b.py\n", "**Owns:** b.py\n**Also-touches:** d.py\n")
    plan.write_text(text)
    m = io.task_message(plan, ["T7"], "/sl/sl", "/sl", ledger=lg).split("\n")
    i = next(k for k, ln in enumerate(m) if ln.startswith("Also edit:"))
    assert "d.py" in m[i] and m[i + 1] == CLAIMED

def test_no_claim_keeps_message_byte_identical(tmp_path):
    plan = plan_of(tmp_path); lg = ledger_task_message_claims_1156(tmp_path, "T5 also commits a.py - x")
    a = io.task_message(plan, ["T7"], "/sl/sl", "/sl")
    assert a == io.task_message(plan, ["T7"], "/sl/sl", "/sl", ledger=None) == io.task_message(plan, ["T7"], "/sl/sl", "/sl", ledger=lg)

def test_claim_already_in_also_touches_is_not_repeated(tmp_path):
    plan = plan_of(tmp_path)
    plan.write_text(plan.read_text().replace("**Owns:** b.py\n", "**Owns:** b.py\n**Also-touches:** a.py\n"))
    lg = ledger_task_message_claims_1156(tmp_path, "T7 also commits a.py - x")
    m = io.task_message(plan, ["T7"], "/sl/sl", "/sl", "haiku", ledger=lg)
    assert "Also edit: a.py" in m and "Also edit (claimed)" not in m

def test_also_touches_of_independent_owner_is_editable(tmp_path):
    plan = plan_of(tmp_path)
    plan.write_text(plan.read_text().replace("**Owns:** b.py\n", "**Owns:** b.py\n**Also-touches:** a.py\n"))
    m = io.task_message(plan, ["T7"], "/sl/sl", "/sl", "haiku")
    assert "Also edit: a.py" in m
    assert "a.py" not in next(ln for ln in m.split("\n") if ln.startswith("Do not touch:"))

def test_send_passes_run_ledger(tmp_path, monkeypatch):
    sd = tmp_path / "sd"; sd.mkdir()
    (sd / "fleet.json").write_text(json.dumps({"on": True, "label": "l", "workspace_id": "w", "root_pane": "w:p1", "accounts": ["c"], "next": 2,
        "workers": {"W1": {"name": "n", "pane_id": "w:p1", "account": "c", "agent": "superlite:implementer", "tier": "sonnet", "state": "ready", "task": None, "started": 1}}}))
    seen = {}
    monkeypatch.setattr(_fleet_wire, "task_message", lambda *a, **k: seen.update(k) or "msg")
    monkeypatch.setattr(_fleet_wire, "_prompt", lambda *a, **k: None)
    monkeypatch.setattr(_fleet_wire, "_busy", lambda *a, **k: None)
    monkeypatch.setattr(_fleet_wire, "pane_label", lambda *a, **k: None)
    monkeypatch.setattr(io, "_tel_dispatch", lambda *a, **k: None)
    io.send(sd, tmp_path / "p.md", "W1", ["T7"], "/sl/sl", "/sl")
    assert seen["ledger"] == Path(sd) / "progress.md"


# ---- test_external_repo_cmd (helpers only)
CHECK = '''import os, sys
fleet = sorted(k for k in os.environ if k.startswith("SUPERLITE_FLEET_"))
print("fleet:", fleet)
print("cwd:", os.getcwd())
sys.exit(int(os.environ.get("CHECK_EXIT", "0")) or (3 if fleet else 0))
'''

PY = shlex.quote(sys.executable)

def git_external_repo_cmd(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *map(str, args)], capture_output=True, text=True,
                          check=True).stdout.strip()

def shared_repo(tmp_path):
    root = tmp_path / "shared"
    root.mkdir()
    git_external_repo_cmd(root, "init", "-q")
    git_external_repo_cmd(root, "config", "user.email", "t@example.com")
    git_external_repo_cmd(root, "config", "user.name", "T")
    (root / "src").mkdir()
    (root / "src" / "helper.py").write_text("X = 1\n", encoding="utf-8")
    (root / "check.py").write_text(CHECK, encoding="utf-8")
    git_external_repo_cmd(root, "add", "-A")
    git_external_repo_cmd(root, "commit", "-q", "-m", "init")
    return root

def plan_file(tmp_path, root, test=f"{PY} check.py", ship="maxapp ship -C {tree}"):
    plans = tmp_path / "proj" / "docs" / "plans"
    plans.mkdir(parents=True, exist_ok=True)
    p = plans / "2026-11-09-shared-fix.md"
    p.write_text(
        "# Plan\n**Goal:** test.\n**Wave0:** none\n\n```mermaid\nflowchart LR\n  T1[a]\n  T2[b]\n  %% taskgraph\n"
        "  T1 --> T2\n```\n\n"
        f"### T1 shared helper · Est. time 2 min\n**Owns:** src/helper.py, tests/test_helper.py\n**Repo:** {root}\n"
        f"**Repo test:** `{test}`\n**Repo ship:** `{ship}`\n\n"
        "### T2 local · Est. time 2 min\n**Owns:** src/app.py\n\n", encoding="utf-8")
    return p

def ext(p, tid, *args, **env):
    e = {**os.environ, "PYTHONIOENCODING": "utf-8", **env}
    return subprocess.run([sys.executable, str(ENTRY), PLAN_TOOLS, "external", tid, "--plan", str(p), *map(str, args)],
                          capture_output=True, text=True, env=e, timeout=120)

def tree_of(cp):
    return Path(cp.stdout.splitlines()[1][len("tree: "):])


# ---- test_trailers_other_commits_1218
# #1218: `sl corrections` commits and external-repository task commits end with the run's stored trailers.
TRAILERS = ["Claude-Session: https://x/1", "Co-Authored-By: A <a@b.c>"]

@pytest.fixture
def clean_git_env(monkeypatch):
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)

def message_trailers_other_commits_1218(repo, rev="HEAD"):
    """The commit's message, byte for byte."""
    raw = subprocess.run(["git", "-C", str(repo), "cat-file", "commit", rev], capture_output=True,
                         text=True, encoding="utf-8", check=True).stdout
    return raw.split("\n\n", 1)[1]

@pytest.mark.usefixtures("clean_git_env")
def test_corrections_commit_ends_with_stored_trailers(tmp_path):
    root = shared_repo(tmp_path)
    assert corrections.add(root, "Use uv")[0] == 0
    assert message_trailers_other_commits_1218(root) == "corrections: Use uv\n"
    autocommit.set_trailers(TRAILERS, root)
    assert corrections.add(root, "German UI strings")[0] == 0
    assert message_trailers_other_commits_1218(root) == "corrections: German UI strings\n\n" + "\n".join(TRAILERS) + "\n"

def external_commit(tmp_path, stored):
    shared = shared_repo(tmp_path)
    plan = plan_file(tmp_path, shared)
    proj = tmp_path / "proj"
    git_external_repo_cmd(proj, "init", "-q")
    if stored:
        autocommit.set_trailers(stored, proj)
    autocommit.set_trailers(["Wrong: external checkout"], shared)  # not the run's checkout
    prepared = ext(plan, "T1")
    assert prepared.returncode == 0, prepared.stderr
    tree = tree_of(prepared)
    (tree / "src" / "helper.py").write_text("X = 2\n", encoding="utf-8")
    cp = ext(plan, "T1", "--commit")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    return message_trailers_other_commits_1218(tree)

@pytest.mark.usefixtures("clean_git_env")
def test_external_commit_ends_with_the_runs_trailers(tmp_path):
    assert external_commit(tmp_path, TRAILERS) == "shared helper (T1)\n\n" + "\n".join(TRAILERS) + "\n"

@pytest.mark.usefixtures("clean_git_env")
def test_external_commit_without_stored_trailers(tmp_path):
    assert external_commit(tmp_path, []) == "shared helper (T1)\n"


# ---- test_worker_format_own_files_568
# #568, #1477: worker agent files format only when the project names a format command, only their own lines, never the whole tree.
ROOT_worker_format_own_files_568 = Path(__file__).resolve().parents[2]

AGENTS = ROOT_worker_format_own_files_568 / "agents"

FORMAT = ("- Formatting: only when the project names a format command (its AGENTS.md, CLAUDE.md or scripts), and then only the lines "
          "you changed: pass it only the paths of the files you changed, never run it over the whole tree, and leave a file unformatted "
          "when it would reformat lines you did not touch (preview with its check or diff mode); a format command that takes no paths is "
          "the coordinator's, once at the final-review gate. A project that names no format command: run no formatter at all, not even "
          "one you pick yourself (B416: a fixer ran a formatter over a whole 3,006-line file outside its fix).")

OLD_worker_format_own_files_568 = "- Format only the files you changed"

EDIT = "- Edit only the files you own."

FIX_worker_format_own_files_568 = "- Fix only the listed findings. No refactors. Touch no file outside the findings, except the test file for the regression test."

SCOPE = "- Out of scope: change only the files in scope"

ANCHORS = {
    "implementer.md": EDIT,
    "implementer-haiku.md": EDIT,
    "fixer-sonnet.md": FIX_worker_format_own_files_568,
    "fixer-sonnet-high.md": FIX_worker_format_own_files_568,
    "fixer-opus.md": FIX_worker_format_own_files_568,
    "package-reviewer.md": SCOPE,
}

def test_every_worker_formats_only_its_own_files():
    for name, anchor in ANCHORS.items():
        lines = (AGENTS / name).read_text(encoding="utf-8").split("\n")
        assert lines.count(FORMAT) == 1, name
        at = lines.index(FORMAT)
        assert lines[at - 1].startswith(anchor), name

def test_no_worker_keeps_the_old_line():
    for name in ANCHORS:
        text = (AGENTS / name).read_text(encoding="utf-8")
        assert not any(ln.startswith(OLD_worker_format_own_files_568) for ln in text.split("\n")), name
        assert "formats once at freeze" not in text, name

def test_format_rule_is_conditional():
    for s in ("only when the project names a format command", "only the lines you changed",
              "pass it only the paths of the files you changed", "never run it over the whole tree",
              "a format command that takes no paths is the coordinator's, once at the final-review gate",
              "A project that names no format command: run no formatter at all", "not even one you pick yourself", "B416"):
        assert s in FORMAT, s

def test_format_line_matches_the_fixer_brief_rule():
    for s in ("only when the project names a format command (its AGENTS.md, CLAUDE.md or scripts)",
              "never run it over the whole tree",
              "(preview with its check or diff mode); a format command that takes no paths is the coordinator's, once at the "
              "final-review gate. A project that names no format command: run no formatter at all, not even one you pick yourself "
              "(B416: a fixer ran a formatter over a whole 3,006-line file outside its fix)."):
        assert s in FORMAT, s
        assert s in findings.FORMAT_RULE, s
