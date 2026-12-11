"""sl opinion: runs, records, results, git, codex and cleanup."""
import contextlib
import json
import os
import pytest
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

import _codexfake
import _t3fake
from helpers import SCRIPTS

from unit.reporting_support import git, GIT_VARS, Run, run

from superlite.backends import t3 as t3_client
from superlite.fleet import opinion_cleanup, opinion_run, opinion_t3
from superlite.opinion import (
    codex as opinion_codex, git as opinion_git, records as opinion_records, results as opinion_results,
)
from superlite.workflow import findings


# --- opinion_cleanup ------------------------------------------------------------------------------------------------
# opinion_cleanup: open opinion records, the thread lookup and the cleanup of T3 checkouts.

SETTLE = "t3-settle: call t3_thread_organize action=settle threadId=thr-1"
SETTLE2 = SETTLE.replace("thr-1", "thr-2")


def dead_pid():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait(timeout=30)
    return child.pid


def test_terminal_statuses():
    assert opinion_cleanup.TERMINAL == {"completed", "failed", "cancelled", "interrupted", "rolled_back"}


def test_lines_and_find_thread(run):
    assert opinion_cleanup.stop_line("thr-2") == "t3-stop: call t3_thread_interrupt threadId=thr-2 stop=true"
    assert opinion_cleanup.pending_line("sol", "0123456789abcdef") == "t3-stop: pending sol nonce 0123456789abcdef"
    rec = run.record()
    t = run.start(rec, wait=False)
    row = opinion_cleanup.find_thread(run.project, rec["nonce"])
    assert (row["threadId"], row["status"], row["branch"]) == (t["threadId"], "running", "t3/fake-1")
    assert opinion_cleanup.find_thread(run.project, "0123456789abcdef") is None


def test_completed_thread_cleaned(run):
    rec, t = run.pending()
    assert Path(t["worktreePath"]).is_dir() and run.has_ref(rec)
    assert opinion_cleanup.cleanup(run.sd) == (0, [SETTLE])
    assert not Path(t["worktreePath"]).exists()
    assert git(run.root, "branch", "--list", "t3/fake-1") == ""
    assert not run.has_ref(rec)
    assert run.state(rec) == "done"


@pytest.mark.parametrize("status", ["failed", "cancelled", "rolled_back"])
def test_failed_cancelled_rolled_back_threads_cleaned(run, status):
    run.monkeypatch.setenv("FAKE_T3_WAIT" if status == "failed" else "FAKE_T3_END_STATUS", "fail" if status == "failed" else status)
    rec, t = run.pending()
    assert run.world.state()["threads"][t["threadId"]]["status"] == status
    assert opinion_cleanup.cleanup(run.sd) == (0, [SETTLE])
    assert run.state(rec) == "done"


def test_queued_thread_keeps_record(run):
    rec, t = run.pending()
    run.world.set_thread(t["threadId"], status="queued")
    assert opinion_cleanup.cleanup(run.sd) == (0, ["opinion: sol thread thr-1 is queued"])
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, ["opinion: sol thread thr-1 is queued"])
    assert run.state(rec) == "pending" and run.has_ref(rec) and Path(t["worktreePath"]).is_dir()


def test_dead_starting_record_closed(run):
    rec = run.record(opinion_pid=dead_pid())
    assert opinion_cleanup.cleanup(run.sd) == (0, [])
    assert run.state(rec) == "failed" and not run.has_ref(rec)


def test_live_starting_record_kept(run):
    rec = run.record()
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, [])
    assert run.state(rec) == "starting" and run.has_ref(rec)


def test_launcher_winning_the_race_is_not_overwritten(run):
    rec = run.record(opinion_pid=dead_pid())

    def launcher_runs_first(pid):
        opinion_records.update(run.sd, rec["nonce"], state="submitted", client_pid=os.getpid())
        return False

    run.monkeypatch.setattr(opinion_records, "pid_alive", launcher_runs_first)
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, [])
    assert run.state(rec) == "submitted" and run.has_ref(rec)


def test_submitted_kept_while_client_lives(run):
    rec = run.record(state="submitted", client_pid=os.getpid())
    assert opinion_cleanup.cleanup(run.sd) == (0, [])
    assert opinion_records.load(run.sd, rec["nonce"]) == rec and run.has_ref(rec)


def test_submitted_closed_when_client_dead_and_no_thread(run):
    rec = run.record(state="submitted", client_pid=dead_pid())
    assert opinion_cleanup.cleanup(run.sd) == (0, [])
    assert run.state(rec) == "failed" and not run.has_ref(rec)


def test_submitted_listed_thread_turns_pending(run):
    rec = run.record(state="submitted", client_pid=dead_pid())
    t = run.start(rec, wait=False)
    code, lines = opinion_cleanup.cleanup(run.sd)
    assert code == 0 and opinion_cleanup.stop_line(t["threadId"]) in lines
    got = opinion_records.load(run.sd, rec["nonce"])
    assert (got["state"], got["thread"]) == ("pending", t["threadId"])


def test_wait_exits_3_while_running(run):
    rec, t = run.pending(wait=False)
    code, lines = opinion_cleanup.cleanup(run.sd, wait=True, limit_s=1)
    assert code == 3
    assert lines == ["opinion: sol thread thr-1 is running", "still running: sol thr-1"]
    assert run.state(rec) == "pending"


def test_wait_names_the_nonce_without_a_thread(run):
    rec = run.record(state="submitted", client_pid=os.getpid())
    assert opinion_cleanup.cleanup(run.sd, wait=True, limit_s=0) == (3, [f"still running: sol {rec['nonce']}"])


def test_thread_less_pending_record_closes_once_stale(run):
    """The client hung and was killed, `run` moved the record to pending, and T3 never lists a thread."""
    rec = run.record(state="pending", client_pid=dead_pid())
    assert opinion_cleanup.cleanup(run.sd) == (0, [opinion_cleanup.pending_line("sol", rec["nonce"])])
    assert run.state(rec) == "pending" and run.has_ref(rec)  # T3 may still list it
    opinion_records.update(run.sd, rec["nonce"], created=rec["created"] - 3600, client_pid=os.getpid())
    opinion_cleanup.cleanup(run.sd)
    assert run.state(rec) == "pending"  # the client still runs
    opinion_records.update(run.sd, rec["nonce"], client_pid=dead_pid())
    assert opinion_cleanup.cleanup(run.sd, wait=True, limit_s=0) == (0, [])
    assert run.state(rec) == "failed" and not run.has_ref(rec)


def test_only_limits_to_given_nonces(run):
    a = run.record("sol", state="submitted", client_pid=dead_pid())
    b = run.record("astra", state="submitted", client_pid=dead_pid())
    assert opinion_cleanup.cleanup(run.sd, only={a["nonce"]}) == (0, [])
    assert (run.state(a), run.state(b)) == ("failed", "submitted")
    assert run.has_ref(b)


def test_guard_only_for_review_stage(run):
    line = "opinion: sol changed the checkout: a.txt"
    calls = []
    run.monkeypatch.setattr(opinion_git, "guard", lambda root, sd, rec: calls.append(rec["stage"]) or [line])
    run.pending()
    assert opinion_cleanup.cleanup(run.sd) == (0, [line, SETTLE])
    run.pending(stage="plan", member="astra")
    assert opinion_cleanup.cleanup(run.sd) == (0, [SETTLE2])
    assert calls == ["review"]


def test_worktree_outside_t3_worktrees_kept(run, tmp_path):
    rec, t = run.pending()
    outside = tmp_path / "outside"
    outside.mkdir()
    run.world.set_thread(t["threadId"], worktreePath=str(outside), branch=None)
    code, lines = opinion_cleanup.cleanup(run.sd)
    assert code == 0 and outside.is_dir()
    assert len(lines) == 2 and lines[0].startswith(f"opinion: kept worktree {outside} ")
    assert run.state(rec) == "done"


@pytest.mark.parametrize("step", ["worktree", "ref"])
def test_failed_removal_keeps_record_for_a_second_cleanup(run, step):
    calls = []
    run.monkeypatch.setattr(opinion_git, "guard", lambda root, sd, rec: calls.append(rec["nonce"]) or [])
    rec, t = run.pending()
    real = opinion_git.delete_ref
    if step == "worktree":
        git(run.root, "worktree", "lock", t["worktreePath"])  # `worktree remove --force` refuses a locked one
    else:
        def boom(*_a):
            raise opinion_git.SnapshotError("ref is locked")
        run.monkeypatch.setattr(opinion_git, "delete_ref", boom)
    code, lines = opinion_cleanup.cleanup(run.sd)
    needle = "could not remove worktree" if step == "worktree" else "snapshot ref kept: ref is locked"
    assert code == 0 and any(needle in x for x in lines), lines
    assert run.state(rec) == "pending"
    if step == "worktree":
        git(run.root, "worktree", "unlock", t["worktreePath"])
    else:
        run.monkeypatch.setattr(opinion_git, "delete_ref", real)
    assert opinion_cleanup.cleanup(run.sd) == (0, [SETTLE])
    assert run.state(rec) == "done" and not run.has_ref(rec) and not Path(t["worktreePath"]).exists()
    assert git(run.root, "branch", "--list", "t3/*") == ""
    assert calls == [rec["nonce"]]  # the retry does not judge a checkout the lead may have edited since


def test_list_failure_keeps_record(run):
    rec = run.record(state="submitted", client_pid=dead_pid())
    run.monkeypatch.setenv("FAKE_T3_FAIL", "thread list")
    code, lines = opinion_cleanup.cleanup(run.sd)
    assert code == 0 and len(lines) == 1 and "fake t3 failure: thread list" in lines[0]
    assert opinion_records.load(run.sd, rec["nonce"]) == rec and run.has_ref(rec)


def test_records_move_is_compare_and_set(run):
    rec = run.record()
    assert opinion_records.move(run.sd, rec["nonce"], "submitted", state="failed") is False
    assert run.state(rec) == "starting"
    assert opinion_records.move(run.sd, rec["nonce"], "starting", state="pending", thread="thr-9") is True
    got = opinion_records.load(run.sd, rec["nonce"])
    assert (got["state"], got["thread"], got["sha"]) == ("pending", "thr-9", rec["sha"])
    assert opinion_records.move(run.sd, "0123456789abcdef", "starting", state="failed") is False


def run_record(run, end="completed", state="pending", member="sol", stage="review", **fields):
    """A run record: the stored key and input, the run started through the fake, then `state` with its run id (none for `submitted`)."""
    run.monkeypatch.setenv("FAKE_T3_WF_END", end)
    rec = run.record(member, stage)
    payload = opinion_run.payload(rec, "brief", "{}", "codex", "gpt-6.2-sol", 900)
    rec = opinion_records.update(run.sd, rec["nonce"], key=rec["nonce"], input=payload)
    run_id = opinion_run.start(rec)
    extra = {"run_id": run_id} if state != "submitted" else {}
    return opinion_records.update(run.sd, rec["nonce"], state=state, **extra, **fields)


def cancels(run):
    return [c for c in run.world.calls() if c[:2] == ["workflow", "cancel"]]


def shown(run, status, steps=()):
    show = {"run": {"runId": "wf-1", "status": status, "result": None, "detail": None}, "steps": list(steps)}
    run.monkeypatch.setattr(t3_client, "workflow_show", lambda _run: show)


def test_completed_run_record_cleaned(run):
    rec = run_record(run)
    thread = run.world.state()["threads"]["thr-1"]
    assert Path(thread["worktreePath"]).is_dir() and run.has_ref(rec)
    assert opinion_cleanup.clean_one(run.sd, rec) == (True, [SETTLE])
    assert not Path(thread["worktreePath"]).exists()
    assert git(run.root, "branch", "--list", "t3/*") == ""
    assert not run.has_ref(rec)
    assert run.state(rec) == "done"


def test_submitted_run_record_without_run_id_repeats_start(run):
    rec = run_record(run, "hang", state="submitted", opinion_pid=dead_pid())
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, ["opinion: sol run wf-1 is cancelled"])
    got = opinion_records.load(run.sd, rec["nonce"])
    assert (got["state"], got["run_id"], got["thread"]) == ("pending", "wf-1", "thr-1")
    assert list(run.world.state()["threads"]) == ["thr-1"]  # the repeated start made no second run
    assert opinion_cleanup.cleanup(run.sd) == (0, [SETTLE])
    assert run.state(rec) == "done" and not run.has_ref(rec)


def test_submitted_run_record_kept_while_caller_starts_it(run):
    rec = run_record(run, "hang", state="submitted")
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, [])
    assert opinion_records.load(run.sd, rec["nonce"]) == rec and not cancels(run)


def test_recovery_start_refused_closes_record(run):
    rec = run_record(run, "hang", state="submitted", opinion_pid=dead_pid())
    run.monkeypatch.setenv("FAKE_T3_WF_ERROR", "No workflow named member-call is registered.")
    assert opinion_cleanup.clean_one(run.sd, rec) == (True, [])
    assert run.state(rec) == "failed" and not run.has_ref(rec)


@pytest.mark.parametrize("err", ["timeout", "signal"])
def test_recovery_start_timeout_keeps_record(run, err):
    rec = run_record(run, "hang", state="submitted", opinion_pid=dead_pid())

    def timeout(_rec):
        raise t3_client.T3Error(err, "T3 did not answer")

    run.monkeypatch.setattr(opinion_run, "start", timeout)
    code, lines = opinion_cleanup.clean_one(run.sd, rec)
    assert not code and lines == [f"opinion: sol cleanup failed: {err}: T3 did not answer"]
    assert opinion_records.load(run.sd, rec["nonce"]) == rec and run.has_ref(rec)


def test_run_record_running_caller_alive_kept(run):
    rec = run_record(run, "hang")
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, ["opinion: sol run wf-1 is running"])
    assert not cancels(run) and run.state(rec) == "pending" and run.has_ref(rec)


def test_run_record_running_caller_dead_cancelled(run):
    rec = run_record(run, "hang", opinion_pid=dead_pid())
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, ["opinion: sol run wf-1 is cancelled"])
    assert len(cancels(run)) == 1 and run.state(rec) == "pending" and run.has_ref(rec)
    assert run.world.state()["threads"]["thr-1"]["status"] == "interrupted"
    assert opinion_cleanup.clean_one(run.sd, rec) == (True, [SETTLE])
    assert run.state(rec) == "done"


def test_paused_run_cancelled(run):
    rec = run_record(run, "paused")
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, ["opinion: sol run wf-1 is cancelled"])
    assert len(cancels(run)) == 1 and run.state(rec) == "pending"


def test_terminal_run_with_running_thread_keeps_record(run):
    rec = run_record(run)
    thread = run.world.state()["threads"]["thr-1"]
    run.world.set_thread("thr-1", status="running")  # T3 marks the run cancelled before the agent stops
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, ["opinion: sol thread thr-1 is running"])
    assert Path(thread["worktreePath"]).is_dir() and run.has_ref(rec) and run.state(rec) == "pending"
    run.world.set_thread("thr-1", status="interrupted")
    assert opinion_cleanup.clean_one(run.sd, rec) == (True, [SETTLE])
    assert not Path(thread["worktreePath"]).exists() and not run.has_ref(rec) and run.state(rec) == "done"


def test_terminal_view_without_thread_uses_the_stored_thread(run):
    rec = run_record(run, thread="thr-1")
    thread = run.world.state()["threads"]["thr-1"]
    shown(run, "completed")  # the terminal view omits the thread the record already stored
    run.world.set_thread("thr-1", status="running")
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, ["opinion: sol thread thr-1 is running"])
    assert Path(thread["worktreePath"]).is_dir() and run.has_ref(rec) and run.state(rec) == "pending"
    run.world.set_thread("thr-1", status="interrupted")
    assert opinion_cleanup.clean_one(run.sd, rec) == (True, [SETTLE])
    assert not Path(thread["worktreePath"]).exists() and not run.has_ref(rec) and run.state(rec) == "done"


def test_malformed_show_keeps_record(run):
    rec = run_record(run)
    run.monkeypatch.setattr(t3_client, "workflow_show", lambda _run: {"run": "x"})
    ok, lines = opinion_cleanup.clean_one(run.sd, rec)
    assert not ok and len(lines) == 1 and lines[0].startswith("opinion: sol cleanup failed: parse: ")
    assert run.state(rec) == "pending" and run.has_ref(rec)


def test_failed_run_without_thread_drops_ref(run):
    rec = run_record(run, "failed")
    shown(run, "failed")
    assert opinion_cleanup.clean_one(run.sd, rec) == (True, [])
    assert run.state(rec) == "done" and not run.has_ref(rec)


def test_guard_runs_for_review_run_record(run):
    line = "opinion: sol changed the checkout: a.txt"
    calls = []
    run.monkeypatch.setattr(opinion_git, "guard", lambda root, sd, rec: calls.append(rec["stage"]) or [line])
    assert opinion_cleanup.clean_one(run.sd, run_record(run)) == (True, [line, SETTLE])
    assert opinion_cleanup.clean_one(run.sd, run_record(run, stage="plan", member="astra")) == (True, [SETTLE2])
    assert calls == ["review"]


def test_cancel_failure_prints_stop_line(run):
    rec = run_record(run, "hang", opinion_pid=dead_pid())
    run.monkeypatch.setenv("FAKE_T3_FAIL", "workflow cancel")
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, [opinion_cleanup.stop_line("thr-1")])
    assert run.state(rec) == "pending" and run.has_ref(rec)


def test_cancel_failure_without_thread_prints_pending_line(run):
    rec = run_record(run, "hang", opinion_pid=dead_pid())
    shown(run, "running")
    run.monkeypatch.setenv("FAKE_T3_FAIL", "workflow cancel")
    assert opinion_cleanup.clean_one(run.sd, rec) == (False, [opinion_cleanup.pending_line("sol", rec["nonce"])])
    assert run.state(rec) == "pending"


def test_show_failure_keeps_record(run):
    rec = run_record(run)
    run.monkeypatch.setenv("FAKE_T3_FAIL", "workflow show")
    ok, lines = opinion_cleanup.clean_one(run.sd, rec)
    assert not ok and len(lines) == 1 and lines[0].startswith("opinion: sol cleanup failed: ") and "fake t3 failure: workflow show" in lines[0]
    assert run.state(rec) == "pending" and run.has_ref(rec)


def test_wait_exits_3_names_run(run):
    rec = run_record(run, "hang")
    code, lines = opinion_cleanup.cleanup(run.sd, wait=True, limit_s=1)
    assert code == 3
    assert lines == ["opinion: sol run wf-1 is running", "still running: sol thr-1"]
    assert run.state(rec) == "pending"


def test_wait_names_the_nonce_without_a_thread_on_a_run(run):
    rec = run_record(run, "hang")
    shown(run, "running")
    assert opinion_cleanup.cleanup(run.sd, wait=True, limit_s=0) == (3, ["opinion: sol run wf-1 is running", f"still running: sol {rec['nonce']}"])


def test_failed_removal_keeps_run_record_for_a_second_cleanup(run):
    calls = []
    run.monkeypatch.setattr(opinion_git, "guard", lambda root, sd, rec: calls.append(rec["nonce"]) or [])
    rec = run_record(run)
    real = opinion_git.delete_ref

    def boom(*_a):
        raise opinion_git.SnapshotError("ref is locked")

    run.monkeypatch.setattr(opinion_git, "delete_ref", boom)
    ok, lines = opinion_cleanup.clean_one(run.sd, rec)
    assert not ok and any("snapshot ref kept: ref is locked" in x for x in lines)
    assert run.state(rec) == "pending"
    run.monkeypatch.setattr(opinion_git, "delete_ref", real)
    assert opinion_cleanup.clean_one(run.sd, rec) == (True, [SETTLE])
    assert run.state(rec) == "done" and calls == [rec["nonce"]]


# --- opinion_codex --------------------------------------------------------------------------------------------------
# `opinion_codex`: the `codex exec` transport for a second opinion.

APPROVE = {"verdict": "APPROVE", "findings": []}


@pytest.fixture
def codex(tmp_path: Path, monkeypatch: Any) -> _codexfake.CodexWorld:
    return _codexfake.install(tmp_path, monkeypatch)


@pytest.fixture
def spawned(monkeypatch: Any) -> list[int]:
    pids: list[int] = []
    real = subprocess.Popen

    class Spy(real):  # type: ignore[type-arg]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            pids.append(self.pid)

    monkeypatch.setattr(subprocess, "Popen", Spy)
    return pids


def ask(tmp_path: Path, brief: str = "brief", timeout: float = 30.0) -> tuple[object | None, str]:
    return opinion_codex.ask("gpt-6.2-sol", brief, tmp_path / "schema.json", tmp_path / "out.json", tmp_path, timeout)


def gone(check: Any) -> bool:
    for _ in range(100):
        try:
            check()
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def test_argv_exact(monkeypatch: Any) -> None:
    monkeypatch.delenv("SUPERLITE_CODEX_BIN", raising=False)
    got = opinion_codex.argv("gpt-6.2-sol", Path("/s/schema-review.json"), Path("/s/out-sol.json"), Path("/r"))
    assert got == ["codex", "exec", "-m", "gpt-6.2-sol", "-c", "model_reasoning_effort=high", "-s", "read-only", "--ephemeral",
                   "--skip-git-repo-check", "--output-schema", "/s/schema-review.json", "-o", "/s/out-sol.json", "-C", "/r", "-"]
    monkeypatch.setenv("SUPERLITE_CODEX_BIN", "/opt/codex")
    assert opinion_codex.binary() == "/opt/codex"
    assert opinion_codex.argv("m", Path("/s"), Path("/o"), Path("/r"))[0] == "/opt/codex"


def test_ask_returns_output_and_sends_brief_on_stdin(tmp_path: Path, codex: _codexfake.CodexWorld) -> None:
    assert ask(tmp_path, "review this: ü") == (APPROVE, "")
    call = codex.calls()[0]
    assert call["stdin"] == "review this: ü"
    assert call["argv"] == opinion_codex.argv("gpt-6.2-sol", tmp_path / "schema.json", tmp_path / "out.json", tmp_path)[1:]


def test_ask_missing_binary(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any) -> None:
    monkeypatch.setenv("SUPERLITE_CODEX_BIN", str(tmp_path / "none"))
    assert ask(tmp_path) == (None, "codex not found")


def test_ask_exit_gives_first_stderr_line(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_CODEX_EXIT", "1")
    monkeypatch.setenv("FAKE_CODEX_STDERR", "error: not logged in\nsecond line")
    assert ask(tmp_path) == (None, "error: not logged in")


def test_ask_exit_skips_the_real_codex_banner(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any) -> None:
    # stderr shape of codex-cli 0.174.0 for a rejected model
    monkeypatch.setenv("FAKE_CODEX_EXIT", "1")
    monkeypatch.setenv("FAKE_CODEX_STDERR", "WARNING: This thread is configured to ask a human for approval.\n"
                       "OpenAI Codex v0.174.0\n--------\nworkdir: /r\nmodel: m\n--------\nuser\nbrief\n\n"
                       "warning: Model metadata for `m` not found.\n"
                       "ERROR: The 'm' model is not supported when using Codex with a ChatGPT account.\n")
    assert ask(tmp_path) == (None, "ERROR: The 'm' model is not supported when using Codex with a ChatGPT account.")


def test_ask_exit_without_stderr(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_CODEX_EXIT", "3")
    monkeypatch.setenv("FAKE_CODEX_STDERR", "")
    assert ask(tmp_path) == (None, "codex exited 3")


def test_ask_timeout_kills_process(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any, spawned: list[int]) -> None:
    monkeypatch.setenv("FAKE_CODEX_HANG", "1")
    assert ask(tmp_path, timeout=1) == (None, "timed out after 1 s")
    assert len(spawned) == 1
    assert gone(lambda: os.killpg(spawned[0], 0))


def test_ask_timeout_kills_the_whole_group(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any) -> None:
    child = tmp_path / "child.pid"
    fake = tmp_path / "codex-with-child"
    fake.write_text(f"#!/bin/sh\nsleep 60 &\necho $! > '{child}'\nwait\n")
    fake.chmod(0o755)
    monkeypatch.setenv("SUPERLITE_CODEX_BIN", str(fake))
    assert ask(tmp_path, timeout=2) == (None, "timed out after 2 s")
    pid = int(child.read_text())
    assert gone(lambda: os.kill(pid, 0))


def test_ask_timeout_on_windows_uses_taskkill(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any,
                                              spawned: list[int]) -> None:
    log = tmp_path / "taskkill.log"
    fake = tmp_path / "bin" / "taskkill"
    fake.parent.mkdir()
    fake.write_text(f"#!/bin/sh\necho \"$@\" > '{log}'\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_CODEX_HANG", "1")
    try:
        with monkeypatch.context() as windows:  # os.name is back before pytest formats a failure
            windows.setattr(os, "name", "nt")
            windows.delattr(os, "killpg")
            got = ask(tmp_path, timeout=1)
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(spawned[0], signal.SIGKILL)  # a failed run must not leave the fake hanging
    assert got == (None, "timed out after 1 s")
    assert log.read_text() == f"/T /F /PID {spawned[0]}\n"


def test_ask_malformed_output(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_CODEX_OUTPUT", "not json")
    assert ask(tmp_path) == (None, "malformed output: not json")


def test_ask_ignores_a_stale_output_file(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any) -> None:
    (tmp_path / "out.json").write_text('{"verdict":"APPROVE","findings":[]}')
    silent = tmp_path / "silent"
    silent.write_text("#!/bin/sh\ncat >/dev/null\n")
    silent.chmod(0o755)
    monkeypatch.setenv("SUPERLITE_CODEX_BIN", str(silent))
    got, why = ask(tmp_path)
    assert got is None
    assert why.startswith("malformed output: ")


# --- opinion_git ----------------------------------------------------------------------------------------------------
# opinion_git: snapshot commits through a temporary index, the checkout guard and the guarded removal of T3 checkouts.

IDENT = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main"]


def _env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return env


def git_git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *IDENT, *args], cwd=cwd, capture_output=True, text=True, check=True, env=_env()).stdout.strip()


@pytest.fixture
def _clean_git_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))


def make_repo(root: Path, files: dict[str, str] | None = None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git_git(root, "init", "-q")
    for name, text in (files or {"a.txt": "one\n"}).items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    git_git(root, "add", "-A")
    git_git(root, "commit", "-q", "-m", "init")
    return root


def tree_files(root: Path, tree: str) -> list[str]:
    return git_git(root, "ls-tree", "-r", "--name-only", tree).splitlines()


@pytest.mark.usefixtures("_clean_git_env")
def test_snapshot_keeps_dirty_and_untracked_skips_state(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    (root / "a.txt").write_text("two\n")
    (root / "b c.txt").write_text("untracked\n")
    sd = root / ".superlite"
    sd.mkdir()
    (sd / "x.json").write_text("{}")
    git_git(root, "add", "a.txt")
    (root / "a.txt").write_text("two\n")
    staged_before = git_git(root, "diff", "--cached", "--name-only")
    index_before = (root / ".git" / "index").read_bytes()
    head = git_git(root, "rev-parse", "HEAD")
    snap = opinion_git.snapshot(root, sd, "0123456789abcdef")
    assert snap["ref"] == "refs/superlite/opinion/0123456789abcdef"
    assert snap["head"] == head
    assert len(snap["sha"]) == 40 and len(snap["tree"]) == 40
    files = tree_files(root, snap["tree"])
    assert "a.txt" in files and "b c.txt" in files
    assert not any(f.startswith(".superlite") for f in files)
    assert git_git(root, "show", f"{snap['tree']}:a.txt") == "two"
    assert git_git(root, "diff", "--cached", "--name-only") == staged_before
    assert (root / ".git" / "index").read_bytes() == index_before
    assert git_git(root, "rev-parse", snap["ref"]) == snap["sha"]
    assert git_git(root, "rev-parse", f"{snap['sha']}^") == head
    assert git_git(root, "rev-parse", f"{snap['sha']}^{{tree}}") == snap["tree"]
    assert git_git(root, "status", "--porcelain", "--", "b c.txt").startswith("??")


@pytest.mark.usefixtures("_clean_git_env")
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


@pytest.mark.usefixtures("_clean_git_env")
def test_state_excludes_example_without_git(tmp_path: Path) -> None:
    assert opinion_git.state_excludes(Path("/r"), Path("/r/app/.superlite")) == [":(exclude)app/.superlite"]


@pytest.mark.usefixtures("_clean_git_env")
def test_state_folder_outside_repo_has_no_exclude(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    assert opinion_git.state_excludes(root, tmp_path / "other" / ".superlite") == []


@pytest.mark.usefixtures("_clean_git_env")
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


@pytest.mark.usefixtures("_clean_git_env")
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
    assert ".superlite/old.json" in git_git(root, "ls-files").splitlines()


@pytest.mark.usefixtures("_clean_git_env")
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


@pytest.mark.usefixtures("_clean_git_env")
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


@pytest.mark.usefixtures("_clean_git_env")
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


@pytest.mark.usefixtures("_clean_git_env")
def test_guard_lists_paths_sorted_with_spaces(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r", {"z.txt": "z\n", "a b.txt": "a\n"})
    sd = root / ".superlite"
    rec = _rec(root, sd)
    (root / "z.txt").write_text("zz\n")
    (root / "a b.txt").write_text("aa\n")
    assert opinion_git.guard(root, sd, rec) == ["opinion: sol changed the checkout: a b.txt, z.txt"]


@pytest.mark.usefixtures("_clean_git_env")
def test_guard_head_moved(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    sd = root / ".superlite"
    rec = _rec(root, sd)
    (root / "c.txt").write_text("c\n")
    git_git(root, "add", "c.txt")
    git_git(root, "commit", "-q", "-m", "later")
    assert opinion_git.guard(root, sd, rec) == ["checkout unverified: sol"]


@pytest.mark.usefixtures("_clean_git_env")
def test_guard_ignores_other_runs_and_opinion_refs(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    sd = root / ".superlite"
    head = git_git(root, "rev-parse", "HEAD")
    rec = _rec(root, sd)
    git_git(root, "update-ref", "refs/superlite/other/T1", head)
    git_git(root, "update-ref", "refs/superlite/opinion/x", head)
    assert opinion_git.guard(root, sd, rec) == []


@pytest.mark.usefixtures("_clean_git_env")
def test_guard_reports_changed_checkpoint(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    sd = root / ".superlite"
    head = git_git(root, "rev-parse", "HEAD")
    git_git(root, "update-ref", "refs/superlite/r1/T1", head)
    rec = _rec(root, sd)
    assert rec["checkpoints"] == {"refs/superlite/r1/T1": head}
    other = git_git(root, "commit-tree", f"{head}^{{tree}}", "-p", head, "-m", "moved")
    git_git(root, "update-ref", "refs/superlite/r1/T1", other)
    assert opinion_git.guard(root, sd, rec) == ["opinion: sol changed the checkout: refs/superlite/r1/T1"]


@pytest.mark.usefixtures("_clean_git_env")
def test_checkpoint_refs_only_this_run(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    head = git_git(root, "rev-parse", "HEAD")
    git_git(root, "update-ref", "refs/superlite/r1/T1", head)
    git_git(root, "update-ref", "refs/superlite/r10/T1", head)
    assert opinion_git.checkpoint_refs(root, "r1") == {"refs/superlite/r1/T1": head}


@pytest.mark.usefixtures("_clean_git_env")
def test_t3_worktrees_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert opinion_git.t3_worktrees() == tmp_path / "t3home" / "worktrees"
    monkeypatch.delenv("T3CODE_HOME")
    assert opinion_git.t3_worktrees() == Path.home() / ".t3" / "worktrees"


@pytest.mark.usefixtures("_clean_git_env")
def test_drop_keeps_outside_and_non_t3(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    wt = tmp_path / "elsewhere" / "wt"
    git_git(root, "worktree", "add", "-q", "-b", "feature", str(wt))
    lines = opinion_git.drop_thread_checkout(root, str(wt), "feature")
    assert len(lines) == 2
    assert lines[0].startswith(f"opinion: kept worktree {wt} (not under ")
    assert lines[1] == "opinion: kept branch feature (not a t3/ branch)"
    assert wt.is_dir()
    assert git_git(root, "rev-parse", "--verify", "refs/heads/feature")


@pytest.mark.usefixtures("_clean_git_env")
def test_drop_keeps_both_when_one_guard_fails(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    wt = tmp_path / "t3home" / "worktrees" / "r" / "in"
    git_git(root, "worktree", "add", "-q", "-b", "feature", str(wt))
    (wt / "dirty.txt").write_text("d")
    lines = opinion_git.drop_thread_checkout(root, str(wt), "feature")
    assert lines == [f"opinion: kept worktree {wt} (its branch feature is kept)",
                     "opinion: kept branch feature (not a t3/ branch)"]
    assert (wt / "dirty.txt").read_text() == "d"
    assert git_git(root, "rev-parse", "--verify", "refs/heads/feature")
    out = tmp_path / "elsewhere" / "wt"
    git_git(root, "worktree", "add", "-q", "-b", "t3/y", str(out))
    lines = opinion_git.drop_thread_checkout(root, str(out), "t3/y")
    assert len(lines) == 2
    assert lines[0].startswith(f"opinion: kept worktree {out} (not under ")
    assert lines[1] == f"opinion: kept branch t3/y (its worktree {out} is kept)"
    assert out.is_dir()
    assert git_git(root, "rev-parse", "--verify", "refs/heads/t3/y")


@pytest.mark.usefixtures("_clean_git_env")
def test_drop_removes_t3_worktree_and_branch(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    wt = tmp_path / "t3home" / "worktrees" / "r" / "t3 x"
    git_git(root, "worktree", "add", "-q", "-b", "t3/x", str(wt))
    (wt / "dirty.txt").write_text("d")
    assert opinion_git.drop_thread_checkout(root, str(wt), "t3/x") == []
    assert not wt.exists()
    assert git_git(root, "branch", "--list", "t3/x") == ""


@pytest.mark.usefixtures("_clean_git_env")
def test_drop_keeps_protected_root(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    wt = tmp_path / "t3home" / "worktrees" / "r" / "t3-run"
    git_git(root, "worktree", "add", "-q", "-b", "t3/run", str(wt))
    lines = opinion_git.drop_thread_checkout(root, str(wt), None, protect=(wt,))
    assert len(lines) == 1 and lines[0].startswith(f"opinion: kept worktree {wt}")
    assert wt.is_dir()
    lines = opinion_git.drop_thread_checkout(root, str(wt), None, protect=(wt / "sub" / "app",))
    assert len(lines) == 1 and wt.is_dir()


@pytest.mark.usefixtures("_clean_git_env")
def test_drop_refuses_t3_worktrees_folder_itself(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    base = tmp_path / "t3home" / "worktrees"
    base.mkdir(parents=True)
    lines = opinion_git.drop_thread_checkout(root, str(base), None)
    assert len(lines) == 1 and lines[0].startswith("opinion: kept worktree")
    assert base.is_dir()


@pytest.mark.usefixtures("_clean_git_env")
def test_delete_ref_refuses_foreign_ref(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "r")
    with pytest.raises(ValueError):
        opinion_git.delete_ref(root, "refs/heads/main")
    with pytest.raises(ValueError):
        opinion_git.delete_ref(root, "refs/superlite/opinion/")
    assert git_git(root, "rev-parse", "--verify", "refs/heads/main")
    opinion_git.delete_ref(root, "refs/superlite/opinion/missing")
    snap = opinion_git.snapshot(root, root / ".superlite", "gone")
    opinion_git.delete_ref(root, snap["ref"])
    assert git_git(root, "for-each-ref", "refs/superlite/opinion/") == ""


# --- opinion_records ------------------------------------------------------------------------------------------------

def test_claim_writes_starting_record(tmp_path):
    rec = opinion_records.claim(tmp_path, "sol", "review", {"root": "/r/ü", "project": "p1"})
    p = opinion_records.path(tmp_path, rec["nonce"])
    assert p == tmp_path / "opinions" / "threads" / f"{rec['nonce']}.json"
    assert json.loads(p.read_text(encoding="utf-8")) == rec == opinion_records.load(tmp_path, rec["nonce"])
    assert len(rec["nonce"]) == 16 and isinstance(rec["created"], float)
    assert (rec["member"], rec["stage"], rec["state"], rec["opinion_pid"]) == ("sol", "review", "starting", os.getpid())
    assert (rec["thread"], rec["root"], rec["project"]) == (None, "/r/ü", "p1")
    assert "client_pid" not in rec


def test_second_claim_skipped_while_open(tmp_path):
    rec = opinion_records.claim(tmp_path, "sol", "review", {})
    for state in ("starting", "submitted", "pending"):
        opinion_records.update(tmp_path, rec["nonce"], state=state)
        assert opinion_records.claim(tmp_path, "sol", "plan", {}) is None
    assert opinion_records.claim(tmp_path, "astra", "review", {})["member"] == "astra"


def test_claim_again_after_done(tmp_path):
    for state in ("done", "failed"):
        rec = opinion_records.claim(tmp_path, "sol", "review", {})
        opinion_records.update(tmp_path, rec["nonce"], state=state)
    assert opinion_records.claim(tmp_path, "sol", "review", {}) is not None


def test_concurrent_claims_give_one_record(tmp_path):
    got = []
    threads = [threading.Thread(target=lambda: got.append(opinion_records.claim(tmp_path, "sol", "review", {}))) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(got) == 20 and len([r for r in got if r]) == 1


def test_open_records_and_missing(tmp_path):
    assert opinion_records.open_records(tmp_path) == []
    assert opinion_records.load(tmp_path, "0123456789abcdef") is None
    a = opinion_records.claim(tmp_path, "astra", "plan", {})
    s = opinion_records.claim(tmp_path, "sol", "plan", {})
    opinion_records.update(tmp_path, a["nonce"], state="done")
    opinion_records.update(tmp_path, s["nonce"], state="pending", thread="thr-1")
    assert [(r["nonce"], r["state"], r["thread"]) for r in opinion_records.open_records(tmp_path)] == [(s["nonce"], "pending", "thr-1")]


def test_records_have_no_launcher():
    assert not hasattr(opinion_records, "launch")


def test_update_under_lock_from_threads(tmp_path):
    nonce = opinion_records.claim(tmp_path, "sol", "review", {})["nonce"]
    threads = [threading.Thread(target=opinion_records.update, args=(tmp_path, nonce), kwargs={f"f{i}": i}) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    rec = opinion_records.load(tmp_path, nonce)
    assert [rec.get(f"f{i}") for i in range(20)] == list(range(20))


WINDOWS_CLI = """
import argparse, json, os, pathlib, subprocess, sys, time, types
calls = []
sys.modules["fcntl"] = None  # `import fcntl` raises ImportError, as on Windows
sys.modules["msvcrt"] = types.SimpleNamespace(LK_LOCK=1, LK_UNLCK=0, locking=lambda fd, mode, n: calls.append(mode))
os.name = "nt"  # only while the lock module loads: pathlib cannot build paths under it here
from superlite import cli
cli.wire_hooks()
from superlite.orchestrator import incident
os.name = "posix"
from superlite.fleet import opinion
code = opinion.main(sys.argv[1:])
print("locks:", calls.count(1), calls.count(0))
sys.exit(code)
"""


def test_opinion_cli_runs_codex_without_fcntl(tmp_path):
    plan = tmp_path / "plan.md"
    plan.write_text("# Plan\n", encoding="utf-8")
    dropped = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_STATE_DIR")
    env = {k: v for k, v in os.environ.items() if k not in dropped}
    env.update(PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"), SUPERLITE_HARNESS="claude-code", SUPERLITE_CODEX_BIN=str(_codexfake.FAKE),
               FAKE_CODEX_OUTPUT='{"verdict": "APPROVE", "findings": []}')
    r = subprocess.run([sys.executable, "-c", WINDOWS_CLI, "run", "--stage", "plan", "--plan", str(plan),
                        "--input", str(plan), "--member", "sol"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "opinion: sol APPROVE findings=0" in r.stdout
    taken, released = map(int, r.stdout.rsplit("locks: ", 1)[1].split())
    assert taken == released > 0


def test_pid_alive():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait(timeout=30)
    assert opinion_records.pid_alive(os.getpid()) is True
    assert opinion_records.pid_alive(child.pid) is False
    for bad in (None, "x", 0, -1, True):
        assert opinion_records.pid_alive(bad) is False


class _WindowsOs:
    # "nt" for opinion_records only: pathlib reads the global os.name (#1773)
    name = "nt"

    def __getattr__(self, attr):
        return getattr(os, attr)


def test_pid_alive_on_windows_never_signals(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(opinion_records.os, "kill", lambda pid, sig: sent.append((pid, sig)))  # on nt, signal 0 is CTRL_C_EVENT
    monkeypatch.setattr(opinion_records, "os", _WindowsOs())
    assert opinion_records.pid_alive(4242) is True  # no probe: unknown counts as alive, so no caller closes a live record
    for bad in (None, "x", 0, -1, True):
        assert opinion_records.pid_alive(bad) is False
    from superlite.fleet import opinion_cleanup
    rec = opinion_records.claim(tmp_path, "sol", "review", {"root": str(tmp_path), "project": "p1"})
    assert opinion_cleanup.clean_one(tmp_path, rec) == (False, [])  # a starting record with an unknown launcher stays open
    assert sent == []


# --- opinion_results ------------------------------------------------------------------------------------------------

AGENT = SCRIPTS.parents[2] / "agents" / "final-reviewer.md"


def finding(n=1, **kw):
    return {"file": "a.py", "line": n, "quote": f"x = {n}", "problem": f"p{n}", "fix": "f", **(kw or {"severity": "should"})}


def ok(*items, verdict="CHANGES"):
    return {"status": "ok", "why": "", "verdict": verdict, "findings": list(items)}


SKIPPED = {"status": "skipped", "why": "timed out after 900 s", "verdict": "", "findings": []}


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def test_schema_caps():
    plan, review = opinion_results.schema("plan"), opinion_results.schema("review")
    for s in (plan, review):
        item = s["properties"]["findings"]["items"]
        assert s["additionalProperties"] is False and item["additionalProperties"] is False
        assert sorted(s["required"]) == sorted(s["properties"]) == ["findings", "verdict"]
        assert sorted(item["required"]) == sorted(item["properties"])
        assert s["properties"]["findings"]["maxItems"] == 8
        for name in ("file", "quote", "problem", "fix"):
            assert item["properties"][name]["maxLength"] == 400
    assert plan["properties"]["verdict"]["enum"] == ["APPROVE", "CHANGES"]
    assert plan["properties"]["findings"]["items"]["properties"]["severity"]["enum"] == ["blocker", "should", "nit"]
    assert review["properties"]["verdict"]["enum"] == ["APPROVED", "CHANGES_REQUESTED"]
    tier = review["properties"]["findings"]["items"]["properties"]["tier"]
    assert (tier["type"], tier["minimum"], tier["maximum"]) == ("integer", 1, 3)


def test_write_schema(tmp_path):
    p = opinion_results.write_schema(tmp_path, "review")
    assert p.parent == tmp_path / "opinions" and load(p) == opinion_results.schema("review")


def test_check_output_accepts_example():
    obj = {"verdict": "CHANGES", "findings": [{"file": "a.py", "line": 3, "quote": "x = 1", "problem": "p", "fix": "f", "severity": "should"}]}
    assert opinion_results.check_output("plan", obj) == obj


def test_check_output_rejects():
    with pytest.raises(ValueError) as e:
        opinion_results.check_output("plan", {"verdict": "CHANGES", "findings": [finding(i) for i in range(9)]})
    assert str(e.value) == "malformed output: 9 findings, at most 8"
    with pytest.raises(ValueError) as e:
        opinion_results.check_output("plan", {"verdict": "CHANGES", "findings": [{**finding(), "problem": "x" * 401}]})
    assert str(e.value) == "malformed output: findings[0].problem over 400 characters"
    bad = [{"findings": []}, {"verdict": "CHANGES", "findings": [{**finding(), "line": "3"}]}, [1], "text",
           {"verdict": "APPROVED", "findings": []}, {"verdict": "CHANGES", "findings": ["x"]},
           {"verdict": "CHANGES", "findings": [{**finding(), "severity": ["nit"]}]}]
    for obj in bad:
        with pytest.raises(ValueError, match="^malformed output:"):
            opinion_results.check_output("plan", obj)
    with pytest.raises(ValueError, match="^malformed output:"):
        opinion_results.check_output("review", {"verdict": "APPROVED", "findings": [finding(tier=4)]})


def test_brief_plan_and_review(tmp_path):
    copy = tmp_path / ".superlite" / "opinions" / "plan-1.md"
    plan = opinion_results.brief("plan", tmp_path, [copy])
    for text in (str(copy), "Read-only", "relative to", str(tmp_path), "smaller alternative", "no test"):
        assert text in plan
    packet, diff = tmp_path / "review-packet.md", tmp_path / "review-full.diff"
    review = opinion_results.brief("review", tmp_path, [packet, diff])
    for text in (str(packet), str(diff), "FAST PATH", opinion_results.TIER_RULES, "relative to"):
        assert text in review


def test_tier_rules_match_final_reviewer():
    agent = AGENT.read_text(encoding="utf-8")
    lines = opinion_results.TIER_RULES.splitlines()
    assert len(lines) == 3
    assert all(line in agent for line in lines)


def test_rel_file():
    wt = "/h/.t3/worktrees/r/t3-1"
    assert opinion_results.rel_file(f"{wt}/src/a.py", Path("/r"), wt) == "src/a.py"
    assert opinion_results.rel_file("/r/src/a.py", Path("/r"), None) == "src/a.py"
    assert opinion_results.rel_file("src/a.py", Path("/r"), wt) == "src/a.py"
    assert opinion_results.rel_file("/r2/a.py", Path("/r"), None) == "/r2/a.py"


def test_rel_file_strips_t3_worktree_when_thread_show_failed(tmp_path, monkeypatch):
    # F-T10-1: a failed thread show leaves worktree None; the T3 worktree path must still not reach the report
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    wt = f"{tmp_path}/t3home/worktrees/proj/t3-abc"
    assert opinion_results.rel_file(f"{wt}/src/a.py", Path("/r"), None) == "src/a.py"
    assert opinion_results.rel_file(f"{tmp_path}/t3home/worktrees/proj/a.py", Path("/r"), None) == f"{tmp_path}/t3home/worktrees/proj/a.py"


def test_next_run_counts_copies_and_results(tmp_path):
    assert opinion_results.next_run(tmp_path, "plan") == 1
    d = tmp_path / "opinions"
    d.mkdir()
    for name in ("plan-1.json", "plan-2.md", "review-7.json", "schema-plan.json"):
        (d / name).write_text("{}")
    assert opinion_results.next_run(tmp_path, "plan") == 3


def test_ids_stable_across_runs_and_rejects(tmp_path):
    one = opinion_results.write_results(tmp_path, "plan", 1, tmp_path / "plan-1.md",
                                        {"astra": ok(finding(1), finding(2), finding(3)), "sol": SKIPPED})
    two = opinion_results.write_results(tmp_path, "plan", 2, tmp_path / "plan-2.md", {"astra": ok(finding(1))})
    assert one == tmp_path / "opinions" / "plan-1.json"
    data = load(one)
    assert (data["stage"], data["input"]) == ("plan", str(tmp_path / "plan-1.md"))
    assert data["members"]["astra"]["findings"][0]["id"] == "plan-1-astra-1"
    assert data["members"]["astra"]["rejected"] == data["members"]["sol"]["rejected"] == []
    assert load(two)["members"]["astra"]["findings"][0]["id"] == "plan-2-astra-1"
    assert opinion_results.reject(tmp_path, "plan-1-astra-1", "no") == one
    opinion_results.reject(tmp_path, "plan-1-astra-2", "nein, falsch: ü")
    astra = load(one)["members"]["astra"]
    assert [(f["id"], f["why"]) for f in astra["rejected"]] == [("plan-1-astra-1", "no"), ("plan-1-astra-2", "nein, falsch: ü")]
    assert [f["id"] for f in astra["findings"]] == ["plan-1-astra-3"]


def test_reject_unknown_and_twice(tmp_path):
    opinion_results.write_results(tmp_path, "plan", 1, tmp_path / "p.md", {"astra": ok(finding(1))})
    for fid in ("plan-1-astra-9", "plan-5-astra-1", "plan-1-sol-1", "junk", "../x-1-astra-1"):
        with pytest.raises(KeyError):
            opinion_results.reject(tmp_path, fid, "why")
    opinion_results.reject(tmp_path, "plan-1-astra-1", "why")
    with pytest.raises(ValueError):
        opinion_results.reject(tmp_path, "plan-1-astra-1", "again")


def test_fr_report_shape_and_reject_rewrite(tmp_path):
    items = [finding(1, tier=1), {**finding(2, tier=2), "file": "dir/ü.py", "quote": "s = \"é\""}]
    opinion_results.write_results(tmp_path, "review", 2, tmp_path / "packet.md", {"sol": ok(*items, verdict="CHANGES_REQUESTED")})
    fr = opinion_results.write_fr(tmp_path, 2, 2)
    assert fr == tmp_path / "opinions" / "FR2-sol.json"
    assert load(fr) == {"label": "FR2-sol", "findings": items}
    opinion_results.reject(tmp_path, "review-2-sol-1", "wrong")
    assert load(fr) == {"label": "FR2-sol", "findings": items[1:]}
    got = findings.collect([str(fr)], tmp_path)
    assert [(f["file"], f["quote"], f["tier"]) for f in got] == [("dir/ü.py", "s = \"é\"", 2)]


def test_fr_round_differs_from_run_number(tmp_path):
    opinion_results.write_results(tmp_path, "review", 1, tmp_path / "p.md", {"sol": ok(finding(1, tier=1), finding(2, tier=1))})
    fr = opinion_results.write_fr(tmp_path, 3, 1)
    assert fr.name == "FR3-sol.json"
    opinion_results.reject(tmp_path, "review-1-sol-2", "wrong")
    assert load(fr) == {"label": "FR3-sol", "findings": [finding(1, tier=1)]}


def test_fr_reads_the_calling_run_not_the_latest(tmp_path):
    for n in (1, 2):
        opinion_results.write_results(tmp_path, "review", n, tmp_path / "p.md", {"sol": ok(finding(n, tier=1))})
    fr = opinion_results.write_fr(tmp_path, 1, 1)
    assert load(fr) == {"label": "FR1-sol", "findings": [finding(1, tier=1)]}
    assert load(tmp_path / "opinions" / "review-1.json")["round"] == 1
    assert "round" not in load(tmp_path / "opinions" / "review-2.json")


def test_fr_none_when_sol_skipped(tmp_path):
    assert opinion_results.write_fr(tmp_path, 1, 1) is None
    opinion_results.write_results(tmp_path, "review", 1, tmp_path / "p.md", {"sol": SKIPPED})
    assert opinion_results.write_fr(tmp_path, 1, 1) is None
    assert not (tmp_path / "opinions" / "FR1-sol.json").exists()


def test_write_results_refuses_overwrite(tmp_path):
    p = opinion_results.write_results(tmp_path, "plan", 1, tmp_path / "p.md", {"astra": ok(finding(1))})
    before = p.read_bytes()
    with pytest.raises(FileExistsError):
        opinion_results.write_results(tmp_path, "plan", 1, tmp_path / "p.md", {"astra": SKIPPED})
    assert p.read_bytes() == before


def test_brief_without_root_points_at_the_working_directory(tmp_path):
    copy = tmp_path / "state" / "plan-1.md"
    t3 = opinion_results.brief("plan", None, [copy])
    assert "Repository root: your current working directory." in t3 and "relative to the root" in t3
    assert "None" not in t3.split("\n\n")[1]
    assert str(copy) in t3
    codex = opinion_results.brief("plan", tmp_path, [copy])
    assert f"Repository root: {tmp_path}." in codex and "current working directory" not in codex


# --- opinion_run ----------------------------------------------------------------------------------------------------

REC = {"project": "p1", "sha": "abc", "stage": "review", "member": "sol", "nonce": "n1"}
KEYS = ["project", "baseRef", "instance", "model", "options", "title", "brief", "schema", "caller", "timeout"]


def make(timeout=900, **rec):
    return opinion_run.payload({**REC, **rec}, "B", "{}", "codex", "gpt-6.2-sol", timeout)


def test_payload(monkeypatch):
    monkeypatch.setenv("T3CODE_THREAD_ID", "t9")
    got = make()
    assert got == {"project": "p1", "baseRef": "abc", "instance": "codex", "model": "gpt-6.2-sol",
                   "options": [{"id": "reasoningEffort", "value": "high"}], "title": "sl opinion review sol n1",
                   "brief": "B", "schema": "{}", "caller": "t9", "timeout": "15 minutes"}
    assert sorted(got) == sorted(KEYS)


def test_payload_without_caller(monkeypatch):
    monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)
    assert make()["caller"] == ""


def test_timeout_minutes_round_up():
    assert make(900)["timeout"] == "15 minutes"
    assert make(61)["timeout"] == "2 minutes"
    assert make(60)["timeout"] == "1 minute"


def test_start_repeats_with_stored_key_and_input(monkeypatch):
    calls = []

    def fake(workflow, key, payload):
        calls.append((workflow, key, payload))
        return {"run": {"runId": "wf-1", "status": "running", "result": None, "detail": None}, "steps": []}

    monkeypatch.setattr(opinion_run.t3_client, "workflow_start", fake)
    rec = {"key": "n1", "input": {"a": 1}}
    assert opinion_run.start(rec) == "wf-1"
    assert opinion_run.start(rec) == "wf-1"
    assert calls == [("member-call", "n1", {"a": 1})] * 2


@pytest.mark.parametrize("answer", [{}, {"run": {}}, {"run": None}, {"run": {"runId": ""}}, []])
def test_start_missing_run_id(monkeypatch, answer):
    monkeypatch.setattr(opinion_run.t3_client, "workflow_start", lambda *a: answer)
    with pytest.raises(t3_client.T3Error) as e:
        opinion_run.start({"key": "n1", "input": {}})
    assert e.value.code == "parse"


def test_view_completed():
    show = {"run": {"runId": "wf-1", "status": "completed", "result": {"value": {"verdict": "OK"}, "thread": {"threadId": "thr-1"}}, "detail": None}, "steps": []}
    assert opinion_run.view(show) == {"status": "completed", "thread": "thr-1", "output": {"verdict": "OK"}, "detail": ""}


def test_view_thread_from_steps_when_no_result():
    show = {"run": {"runId": "wf-2", "status": "paused", "result": None, "detail": "gave up"},
            "steps": [{"name": "member", "status": "failed", "threadId": "thr-2"}]}
    assert opinion_run.view(show) == {"status": "paused", "thread": "thr-2", "output": None, "detail": "gave up"}


def test_view_no_thread():
    show = {"run": {"runId": "wf-3", "status": "running", "result": None, "detail": None}, "steps": []}
    assert opinion_run.view(show)["thread"] is None


def test_terminal():
    assert opinion_run.TERMINAL == frozenset({"completed", "failed", "cancelled"})
    assert opinion_run.WORKFLOW == "member-call"


@pytest.mark.parametrize("show", [
    {"run": []},
    {"run": "x"},
    {"run": {"result": []}},
    {"run": {"result": "x"}},
    {"run": {"result": {"thread": "thr-1"}}},
    {"run": {"result": {"thread": []}}},
    {"run": {}, "steps": {"a": 1}},
    {"run": {}, "steps": ["x"]},
    {"run": {}, "steps": [[]]},
])
def test_view_malformed_shape_is_a_parse_error(show):
    with pytest.raises(t3_client.T3Error) as e:
        opinion_run.view(show)
    assert e.value.code == "parse"


# --- opinion_t3 -----------------------------------------------------------------------------------------------------
# `opinion_t3`: one member through a T3 Codex thread.

SCRIPTS_OPINION_T3 = Path(__file__).parents[2] / "skills" / "subagent-driven-development" / "scripts"
APPROVED = {"verdict": "APPROVED", "findings": []}


class World:
    def __init__(self, t3: _t3fake.T3World, root: Path, project: str) -> None:
        self.t3, self.root, self.project, self.sd = t3, root, project, root / ".superlite"
        self.schema = self.sd / "opinions" / "schema-review.json"
        self.schema.parent.mkdir(parents=True)
        self.schema.write_text('{"type": "object"}', encoding="utf-8")

    def git(self, *args: str) -> str:
        base = ["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        return subprocess.run([*base, *args], capture_output=True, text=True, timeout=30, check=True).stdout.strip()

    def claim(self, member: str = "sol") -> dict[str, Any]:
        rec = opinion_records.claim(self.sd, member, "review", {"root": str(self.root), "project": self.project,
                                                                "sha": self.git("rev-parse", "HEAD")})
        assert rec is not None
        ref = f"refs/superlite/opinion/{rec['nonce']}"
        self.git("update-ref", ref, rec["sha"])
        return opinion_records.update(self.sd, rec["nonce"], ref=ref)

    def ask(self, rec: dict[str, Any], timeout: float = 30.0) -> dict[str, Any]:
        return opinion_t3.ask(self.sd, rec, "brief", self.schema.read_text(encoding="utf-8"), "codex", f"gpt-6.2-{rec['member']}", timeout)

    def record(self, rec: dict[str, Any]) -> dict[str, Any]:
        got = opinion_records.load(self.sd, rec["nonce"])
        assert got is not None
        return got

    def has_ref(self, rec: dict[str, Any]) -> bool:
        return self.git("for-each-ref", rec["ref"]) != ""

    def starts(self) -> list[list[str]]:
        return [c for c in self.t3.calls() if c[:2] == ["workflow", "start"]]


@pytest.fixture
def world(tmp_path: Path, monkeypatch: Any) -> World:
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "T3CODE_THREAD_ID", "SUPERLITE_T3_SETTINGS"):
        monkeypatch.delenv(name, raising=False)
    t3 = _t3fake.install(tmp_path, monkeypatch)
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    root = tmp_path / "r"
    root.mkdir()
    w = World(t3, root, t3.add_project(str(root)))
    w.git("init", "-q")
    w.git("commit", "-q", "--allow-empty", "-m", "one")
    return w


def until(check: Any) -> None:
    deadline = time.monotonic() + 20
    while not check():
        assert time.monotonic() < deadline, "condition never became true"
        time.sleep(0.05)


def test_codex_instance(tmp_path: Path, monkeypatch: Any) -> None:
    f = tmp_path / "settings.json"
    rows = {"claude": {"driver": "claudeAgent"}, "codex": {"driver": "codex", "enabled": True}}
    f.write_text(json.dumps({"providerInstances": rows}))
    assert opinion_t3.codex_instance(f) == "codex"
    monkeypatch.setenv("SUPERLITE_T3_SETTINGS", str(f))
    assert opinion_t3.codex_instance() == "codex"
    f.write_text(json.dumps({"providerInstances": {"codex": {"driver": "codex", "enabled": False}}}))
    assert opinion_t3.codex_instance(f) is None
    assert opinion_t3.codex_instance(tmp_path / "none.json") is None
    f.write_text("[]")
    assert opinion_t3.codex_instance(f) is None


def test_repo_folder(world: World, tmp_path: Path) -> None:
    assert opinion_t3.repo_folder(world.root) == str(world.root)
    (world.root / "sub").mkdir()
    assert opinion_t3.repo_folder(world.root / "sub") == str(world.root)
    linked = tmp_path / "linked"
    world.git("worktree", "add", "-q", "-b", "side", str(linked))
    assert opinion_t3.repo_folder(linked) == str(world.root)
    assert opinion_t3.repo_folder(tmp_path / "t3home") is None


def test_unregistered_folder_falls_back(world: World, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    rec = world.claim()
    rec = opinion_records.update(world.sd, rec["nonce"], project=str(other))
    got = world.ask(rec)
    assert got == {"status": "fallback", "output": None, "why": f"No project is registered at {other}.", "thread": None,
                   "worktree": None, "lines": []}
    assert ["workflow", "cancel", "wf-1", "--json"] in world.t3.calls()
    assert world.record(rec)["state"] == "failed"
    assert not world.has_ref(rec)
    assert world.t3.state()["threads"] == {}


def test_unregistered_folder_with_failed_cancel_stays_open(world: World, tmp_path: Path, monkeypatch: Any) -> None:
    def boom(run: str) -> dict[str, Any]:
        raise t3_client.T3Error("exit", "cancel refused")

    monkeypatch.setattr(t3_client, "workflow_cancel", boom)
    rec = opinion_records.update(world.sd, world.claim()["nonce"], project=str(tmp_path / "other"))
    got = world.ask(rec)
    assert (got["status"], got["lines"]) == ("skipped", [opinion_cleanup.pending_line("sol", rec["nonce"])])
    assert world.record(rec)["state"] == "pending"
    assert world.has_ref(rec)


def test_ask_ok(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_OUTPUT", json.dumps(APPROVED))
    rec = world.claim()
    got = world.ask(rec)
    worktree = world.t3.state()["threads"]["thr-1"]["worktreePath"]
    assert worktree
    assert got == {"status": "ok", "output": APPROVED, "why": "", "thread": "thr-1", "worktree": worktree, "lines": []}
    saved = world.record(rec)
    assert (saved["state"], saved["thread"], saved["run_id"]) == ("pending", "thr-1", "wf-1")
    [call] = world.starts()
    assert call[:6] == ["workflow", "start", "member-call", "--key", rec["nonce"], "--input"]
    payload = json.loads(call[6])
    assert (payload["baseRef"], payload["title"], payload["brief"]) == (rec["sha"], f"sl opinion review sol {rec['nonce']}", "brief")
    assert world.t3.state()["threads"]["thr-1"]["messages"][0]["text"] == "brief"


def test_record_holds_key_and_input_before_start(world: World, monkeypatch: Any) -> None:
    seen: list[dict[str, Any]] = []
    real = t3_client.workflow_start

    def spy(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        seen.append(world.record(rec))
        return real(workflow, key, payload)

    monkeypatch.setattr(t3_client, "workflow_start", spy)
    rec = world.claim()
    world.ask(rec)
    [before] = seen
    assert (before["state"], before["key"], "run_id" in before) == ("submitted", rec["nonce"], False)
    assert "client_pid" not in before
    assert before["input"] == json.loads(world.starts()[0][6])
    assert sorted(before["input"]) == sorted(["project", "baseRef", "instance", "model", "options", "title", "brief", "schema", "caller", "timeout"])


def test_ask_polls_until_terminal(world: World, monkeypatch: Any) -> None:
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.05)
    shows = {"n": 0}
    real = t3_client.workflow_show

    def slow(run: str) -> dict[str, Any]:
        shows["n"] += 1
        got = real(run)
        if shows["n"] < 3:
            got["run"]["status"] = "running"
            got["run"]["result"] = None
        return got

    monkeypatch.setattr(t3_client, "workflow_show", slow)
    got = world.ask(world.claim())
    assert (got["status"], got["thread"], shows["n"]) == ("ok", "thr-1", 3)


def test_ask_never_reopens_a_record_closed_meanwhile(world: World, monkeypatch: Any) -> None:
    rec = world.claim()
    real = t3_client.workflow_start

    def close_then_start(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        opinion_records.update(world.sd, rec["nonce"], state="done")
        return real(workflow, key, payload)

    monkeypatch.setattr(t3_client, "workflow_start", close_then_start)
    world.ask(rec)
    assert world.record(rec)["state"] == "done"


def test_fallback_on_refused_start(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_ERROR", "No workflow named member-call is registered.")
    rec = world.claim()
    assert world.has_ref(rec)
    got = world.ask(rec)
    assert got == {"status": "fallback", "output": None, "why": "No workflow named member-call is registered.", "thread": None,
                   "worktree": None, "lines": []}
    assert world.record(rec)["state"] == "failed"
    assert not world.has_ref(rec)


@pytest.mark.parametrize("code", ["missing", "timeout", "parse", "signal"])
def test_ambiguous_start_is_repeated_once(world: World, monkeypatch: Any, code: str) -> None:
    real = t3_client.workflow_start
    seen: list[tuple[str, dict[str, Any]]] = []

    def flaky(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        seen.append((key, payload))
        answer = real(workflow, key, payload)  # the start reaches T3 every time
        if len(seen) == 1:
            raise t3_client.T3Error(code, "no answer")  # but its reply is lost the first time
        return answer

    monkeypatch.setattr(t3_client, "workflow_start", flaky)
    rec = world.claim()
    got = world.ask(rec)
    assert (got["status"], got["thread"]) == ("ok", "thr-1")
    assert len(seen) == 2 and seen[0] == seen[1] and seen[0][0] == rec["nonce"]
    assert world.record(rec)["run_id"] == "wf-1"
    assert len(world.t3.state()["threads"]) == 1  # the repeat returned the first run, no second one


@pytest.mark.parametrize("code", ["missing", "timeout", "signal", "parse"])
def test_second_ambiguous_start_keeps_submitted(world: World, monkeypatch: Any, code: str) -> None:
    calls = {"n": 0}

    def silent(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        calls["n"] += 1
        raise t3_client.T3Error(code, "t3 workflow start timed out")

    monkeypatch.setattr(t3_client, "workflow_start", silent)
    rec = world.claim()
    got = world.ask(rec)
    pending = [] if code == "missing" else [f"t3-stop: pending {rec['member']} nonce {rec['nonce']}"]  # a run may exist: the lead runs cleanup --wait
    assert (got["status"], got["why"], got["lines"], calls["n"]) == ("skipped", "t3 workflow start timed out", pending, 2)
    assert world.record(rec)["state"] == "submitted"
    assert world.has_ref(rec)


def test_start_exit_137_is_ambiguous(world: World, monkeypatch: Any) -> None:
    real_run = t3_client.subprocess.run
    calls = {"n": 0}

    def run(cmd: Any, *a: Any, **k: Any) -> Any:
        if list(cmd[1:3]) == ["workflow", "start"]:
            calls["n"] += 1
            return subprocess.CompletedProcess(cmd, 137, "", "")
        return real_run(cmd, *a, **k)

    monkeypatch.setattr(t3_client.subprocess, "run", run)
    rec = world.claim()
    got = world.ask(rec)
    assert got["status"] == "skipped" and calls["n"] == 2
    assert got["lines"] == [f"t3-stop: pending {rec['member']} nonce {rec['nonce']}"]
    assert world.record(rec)["state"] == "submitted"
    assert world.has_ref(rec)


def test_refused_start_is_not_repeated(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_ERROR", "No workflow named member-call is registered.")
    world.ask(world.claim())
    assert len(world.starts()) == 1


def test_deadline_counts_from_before_the_start(world: World, monkeypatch: Any) -> None:
    real = t3_client.workflow_start
    shows: list[str] = []

    def slow(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        time.sleep(1.2)
        return real(workflow, key, payload)

    monkeypatch.setattr(t3_client, "workflow_start", slow)
    monkeypatch.setattr(t3_client, "workflow_show", lambda run: shows.append(run) or {})
    rec = world.claim()
    got = world.ask(rec, timeout=1)
    assert (got["status"], got["why"]) == ("skipped", "timed out after 1 s")
    assert shows == []
    assert ["workflow", "cancel", "wf-1", "--json"] in world.t3.calls()


def test_show_started_before_the_deadline_still_counts(world: World, monkeypatch: Any) -> None:
    real = t3_client.workflow_show

    def late(run: str) -> dict[str, Any]:
        time.sleep(1.2)
        return real(run)

    monkeypatch.setattr(t3_client, "workflow_show", late)
    got = world.ask(world.claim(), timeout=1)
    assert (got["status"], got["thread"]) == ("ok", "thr-1")


def test_unreachable_start_keeps_submitted(world: World, monkeypatch: Any, tmp_path: Path) -> None:
    monkeypatch.setenv("SUPERLITE_T3_BIN", str(tmp_path / "missing-t3"))
    rec = world.claim()
    got = world.ask(rec)
    assert (got["status"], got["lines"], got["thread"]) == ("skipped", [], None)
    assert world.record(rec)["state"] == "submitted"
    assert world.has_ref(rec)


def test_timeout_cancels_run(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_END", "hang")
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.1)
    rec = world.claim()
    got = world.ask(rec, timeout=1)
    assert (got["status"], got["why"], got["lines"]) == ("skipped", "timed out after 1 s", [])
    assert ["workflow", "cancel", "wf-1", "--json"] in world.t3.calls()
    assert world.record(rec)["state"] == "pending"
    assert world.has_ref(rec)


def test_cancel_failure_prints_stop_line_opinion_t3(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_END", "hang")
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.1)

    def boom(run: str) -> dict[str, Any]:
        raise t3_client.T3Error("exit", "cancel refused")

    monkeypatch.setattr(t3_client, "workflow_cancel", boom)
    rec = world.claim()
    got = world.ask(rec, timeout=1)
    assert (got["status"], got["thread"], got["lines"]) == ("skipped", "thr-1", [opinion_cleanup.stop_line("thr-1")])
    assert world.record(rec)["state"] in opinion_records.OPEN


def test_cancel_failure_without_thread_prints_pending_line_opinion_t3(world: World, monkeypatch: Any) -> None:
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.1)
    monkeypatch.setattr(t3_client, "workflow_show", lambda run: {"run": {"runId": run, "status": "running", "result": None, "detail": None}, "steps": []})

    def boom(run: str) -> dict[str, Any]:
        raise t3_client.T3Error("exit", "cancel refused")

    monkeypatch.setattr(t3_client, "workflow_cancel", boom)
    rec = world.claim()
    got = world.ask(rec, timeout=1)
    assert (got["status"], got["thread"], got["lines"]) == ("skipped", None, [opinion_cleanup.pending_line("sol", rec["nonce"])])


def test_paused_run_cancelled_and_skipped(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_END", "paused")
    rec = world.claim()
    got = world.ask(rec)
    assert (got["status"], got["why"], got["thread"], got["lines"]) == ("skipped", "run paused: member failed", "thr-1", [])
    assert ["workflow", "cancel", "wf-1", "--json"] in world.t3.calls()
    assert world.record(rec)["state"] == "pending"


def test_failed_run_skipped(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_END", "failed")
    rec = world.claim()
    got = world.ask(rec)
    assert (got["status"], got["why"], got["thread"], got["lines"]) == ("skipped", "run failed: member failed", "thr-1", [])
    saved = world.record(rec)
    assert (saved["state"], saved["thread"]) == ("pending", "thr-1")
    assert world.has_ref(rec)
    assert not any(c[:2] == ["workflow", "cancel"] for c in world.t3.calls())


def test_cancelled_run_skipped(world: World, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_T3_WF_END", "hang")
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.05)
    real = t3_client.workflow_show

    def cancelled(run: str) -> dict[str, Any]:
        t3_client.workflow_cancel(run)
        return real(run)

    monkeypatch.setattr(t3_client, "workflow_show", cancelled)
    got = world.ask(world.claim())
    assert (got["status"], got["why"]) == ("skipped", "run cancelled")


def test_closed_record_not_started(world: World) -> None:
    rec = world.claim()
    opinion_records.update(world.sd, rec["nonce"], state="failed")
    got = world.ask(rec)
    assert (got["status"], got["why"]) == ("skipped", "record closed before launch")
    assert world.starts() == []


def test_two_members_in_parallel(world: World) -> None:
    recs = [world.claim("astra"), world.claim("sol")]
    got: dict[str, dict[str, Any]] = {}
    threads = [threading.Thread(target=lambda r=r: got.__setitem__(r["member"], world.ask(r))) for r in recs]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert {m: g["status"] for m, g in got.items()} == {"astra": "ok", "sol": "ok"}
    assert len({g["thread"] for g in got.values()}) == 2
    assert len({world.record(r)["run_id"] for r in recs}) == 2


def test_show_error_while_polling_is_retried(world: World, monkeypatch: Any) -> None:
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.05)
    real = t3_client.workflow_show
    shows = {"n": 0}

    def flaky(run: str) -> dict[str, Any]:
        shows["n"] += 1
        if shows["n"] < 3:
            raise t3_client.T3Error("timeout", "t3 workflow show timed out")
        return real(run)

    monkeypatch.setattr(t3_client, "workflow_show", flaky)
    got = world.ask(world.claim())
    assert (got["status"], got["thread"], shows["n"]) == ("ok", "thr-1", 3)


def test_show_always_failing_times_out_and_cancels(world: World, monkeypatch: Any) -> None:
    monkeypatch.setattr(opinion_t3, "POLL_S", 0.1)

    def boom(run: str) -> dict[str, Any]:
        raise t3_client.T3Error("exit", "show refused")

    monkeypatch.setattr(t3_client, "workflow_show", boom)
    rec = world.claim()
    got = world.ask(rec, timeout=1)
    assert (got["status"], got["why"], got["lines"]) == ("skipped", "timed out after 1 s", [])
    assert ["workflow", "cancel", "wf-1", "--json"] in world.t3.calls()
