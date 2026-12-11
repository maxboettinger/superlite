#!/usr/bin/env python3
"""One opinion member as a run of the `member-call` T3 workflow: lookups for the call, then a keyed start and a poll."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from superlite.fleet import opinion_cleanup  # noqa: E402
from superlite.opinion import git as opinion_git  # noqa: E402
from superlite.opinion import records as opinion_records  # noqa: E402
from superlite.fleet import opinion_run  # noqa: E402
from superlite.fleet import t3_accounts  # noqa: E402
from superlite.backends import t3 as t3_client  # noqa: E402

POLL_S = 3.0
GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")  # git exports these to hooks: the child must pick the repository by -C
AMBIGUOUS = frozenset({"missing", "timeout", "signal", "parse"})  # a start error after which a run may exist
NO_PROJECT = "No project is registered at "  # T3 pauses a run at once when its project folder is unknown


def codex_instance(settings: Path | None = None) -> str | None:  # the first enabled codex instance in T3's settings
    try:
        data = json.loads((settings or t3_accounts.settings_path()).read_text(encoding="utf-8"))
        rows = data["providerInstances"].items()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return next((str(k) for k, v in rows if isinstance(v, dict) and v.get("driver") == "codex" and v.get("enabled") is not False), None)


def repo_folder(root: Path) -> str | None:  # the folder of the main checkout of root's repository, which T3 must know as a project
    try:
        p = subprocess.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True,
                           encoding="utf-8", env={k: v for k, v in os.environ.items() if k not in GIT_VARS}, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    common = p.stdout.strip()
    return str(Path(common).parent) if p.returncode == 0 and common else None


def _result(status: str, why: str = "", thread: str | None = None, output: object = None,
            worktree: str | None = None, lines: list[str] | None = None) -> dict[str, Any]:
    return {"status": status, "output": output, "why": why, "thread": thread, "worktree": worktree, "lines": lines or []}


def _move(sd: Path, nonce: str, *, folder: Path | None = None, **fields: Any) -> None:  # noqa: ANN401 - record values
    """Change a record only while it is open: a concurrent cleanup may have closed it, and it must stay closed."""
    with opinion_records.locked(sd, folder=folder):
        now = opinion_records.load(sd, nonce, folder=folder)
        if now is not None and now.get("state") in opinion_records.OPEN:
            opinion_records._save(sd, {**now, **fields}, folder=folder)  # update() takes the lock itself and cannot be used inside it


def _stop(rec: dict[str, Any], thread: str | None) -> list[str]:
    return [opinion_cleanup.stop_line(thread) if thread else opinion_cleanup.pending_line(rec["member"], rec["nonce"])]


def _cancel(rec: dict[str, Any], run_id: str, thread: str | None) -> list[str]:  # the lines the lead must see when the cancel fails
    try:
        t3_client.workflow_cancel(run_id)
    except t3_client.T3Error:
        return _stop(rec, thread)
    return []


def _refused(sd: Path, rec: dict[str, Any], why: str, folder: Path | None = None, prefix: str = opinion_git.OPINION_REF) -> dict[str, Any]:  # T3 answered the start with an error: no run exists
    _move(sd, rec["nonce"], folder=folder, state="failed")  # closed before the ref goes
    lines = []
    try:
        opinion_git.delete_ref(Path(rec["root"]), rec.get("ref") or prefix + rec["nonce"], prefix)
    except (opinion_git.SnapshotError, ValueError) as e:
        lines = [f"opinion: {rec['member']} snapshot ref kept: {e}"]
    return _result("fallback", why, lines=lines)


def _why(status: str, detail: str) -> str:
    return f"run {status}: {detail}" if detail else f"run {status}"


def _ok(thread: str | None, output: object) -> dict[str, Any]:
    worktree = None
    if thread:
        try:
            worktree = (t3_client.thread_show(thread, 0).get("thread") or {}).get("worktreePath")
        except t3_client.T3Error:
            worktree = None
    return _result("ok", "", thread, output, worktree)


def _poll(sd: Path, rec: dict[str, Any], run_id: str, deadline: float, timeout: float, folder: Path | None = None,
          prefix: str = opinion_git.OPINION_REF) -> dict[str, Any]:
    thread: str | None = None
    while True:
        left = deadline - time.monotonic()  # no show starts after the deadline
        if left <= 0:
            return _result("skipped", f"timed out after {int(timeout)} s", thread, lines=_cancel(rec, run_id, thread))
        try:
            seen = opinion_run.view(t3_client.workflow_show(run_id))
        except t3_client.T3Error:  # a failed look is retried until the deadline
            seen = {"status": None, "thread": None, "output": None, "detail": ""}
        if seen["thread"] and seen["thread"] != thread:
            thread = seen["thread"]
            _move(sd, rec["nonce"], folder=folder, thread=thread)
        status, detail = seen["status"], seen["detail"]
        if status == "completed":
            return _ok(thread, seen["output"])
        if status == "paused" and not thread and str(detail).startswith(NO_PROJECT):  # no step thread exists: the project folder is unknown to T3
            lines = _cancel(rec, run_id, None)
            return _refused(sd, rec, str(detail), folder, prefix) if not lines else _result("skipped", _why("paused", str(detail)), lines=lines)
        if status == "paused":  # counts as failed: stop what is left of it
            return _result("skipped", _why("paused", str(detail)), thread, lines=_cancel(rec, run_id, thread))
        if status in opinion_run.TERMINAL:  # failed or cancelled
            return _result("skipped", _why(str(status), str(detail)), thread)
        time.sleep(min(POLL_S, max(0.0, deadline - time.monotonic())))


def ask(sd: Path, rec: dict[str, Any], brief: str, schema_text: str, instance: str, model: str, timeout: float = 900.0, *,
        folder: Path | None = None, prefix: str = opinion_git.OPINION_REF, caller: str = "sl opinion") -> dict[str, Any]:
    """Run one member for a `starting` record: status ok, skipped or fallback, plus the lines the lead must see."""
    deadline = time.monotonic() + timeout  # the limit covers the start too
    nonce = rec["nonce"]
    payload = opinion_run.payload(rec, brief, schema_text, instance, model, timeout, caller)
    if not opinion_records.move(sd, nonce, "starting", folder=folder, state="submitted", key=nonce, input=payload):
        return _result("skipped", "record closed before launch")
    rec = {**rec, "state": "submitted", "key": nonce, "input": payload}
    run_id = ""
    for attempt in (1, 2):  # an ambiguous error is repeated once: the stored key and input return the same run
        try:
            run_id = opinion_run.start(rec)
            break
        except t3_client.T3Error as e:
            if e.code in opinion_run.NO_RUN:  # no run exists: the caller falls back
                return _refused(sd, rec, e.message, folder, prefix)
            if attempt == 1 and e.code in AMBIGUOUS and time.monotonic() < deadline:
                continue
            lines = [] if e.code == "missing" else _stop(rec, None)  # a run may exist: the lead's `cleanup --wait` repeats the keyed start and cancels it; no t3 binary means no run
            return _result("skipped", e.message, lines=lines)  # unknown whether a run exists: record and ref stay for cleanup
    _move(sd, nonce, folder=folder, state="pending", run_id=run_id)
    return _poll(sd, rec, run_id, deadline, timeout, folder, prefix)
