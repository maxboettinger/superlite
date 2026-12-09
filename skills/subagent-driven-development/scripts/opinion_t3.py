#!/usr/bin/env python3
"""One opinion member as a run of the `member-call` T3 workflow: lookups for the call, then a keyed start and a poll."""

# Complexity notation:
# i = provider instances, e = registry entries, m = brief length, w = polls
from __future__ import annotations  # O(1)

import json  # O(1)
import os  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import opinion_cleanup  # noqa: E402 | O(1)
import opinion_git  # noqa: E402 | O(1)
import opinion_records  # noqa: E402 | O(1)
import opinion_run  # noqa: E402 | O(1)
import t3_accounts  # noqa: E402 | O(1)
import t3_client  # noqa: E402 | O(1)

POLL_S = 3.0  # O(1)
GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")  # git exports these to hooks: the child must pick the repository by -C | O(1)
AMBIGUOUS = frozenset({"missing", "timeout", "signal", "parse"})  # a start error after which a run may exist | O(1)
NO_PROJECT = "No project is registered at "  # T3 pauses a run at once when its project folder is unknown | O(1)


def codex_instance(settings: Path | None = None) -> str | None:  # the first enabled codex instance in T3's settings | O(i)
    try:  # O(1)
        data = json.loads((settings or t3_accounts.settings_path()).read_text(encoding="utf-8"))  # O(i)
        rows = data["providerInstances"].items()  # O(1)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):  # O(1)
        return None  # O(1)
    return next((str(k) for k, v in rows if isinstance(v, dict) and v.get("driver") == "codex" and v.get("enabled") is not False), None)  # O(i)


def repo_folder(root: Path) -> str | None:  # the folder of the main checkout of root's repository, which T3 must know as a project | O(git)
    try:  # O(1)
        p = subprocess.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True,  # O(git)
                           encoding="utf-8", env={k: v for k, v in os.environ.items() if k not in GIT_VARS}, timeout=30)  # O(1)
    except (OSError, subprocess.TimeoutExpired):  # O(1)
        return None  # O(1)
    common = p.stdout.strip()  # O(1)
    return str(Path(common).parent) if p.returncode == 0 and common else None  # O(1)


def _result(status: str, why: str = "", thread: str | None = None, output: object = None,  # O(1)
            worktree: str | None = None, lines: list[str] | None = None) -> dict[str, Any]:  # O(1)
    return {"status": status, "output": output, "why": why, "thread": thread, "worktree": worktree, "lines": lines or []}  # O(1)


def _move(sd: Path, nonce: str, *, folder: Path | None = None, **fields: Any) -> None:  # noqa: ANN401 - record values | O(1)
    """Change a record only while it is open: a concurrent cleanup may have closed it, and it must stay closed."""
    with opinion_records.locked(sd, folder=folder):  # O(1)
        now = opinion_records.load(sd, nonce, folder=folder)  # O(1)
        if now is not None and now.get("state") in opinion_records.OPEN:  # O(1)
            opinion_records._save(sd, {**now, **fields}, folder=folder)  # update() takes the lock itself and cannot be used inside it | O(1)


def _stop(rec: dict[str, Any], thread: str | None) -> list[str]:  # O(1)
    return [opinion_cleanup.stop_line(thread) if thread else opinion_cleanup.pending_line(rec["member"], rec["nonce"])]  # O(1)


def _cancel(rec: dict[str, Any], run_id: str, thread: str | None) -> list[str]:  # the lines the lead must see when the cancel fails | O(1)
    try:  # O(1)
        t3_client.workflow_cancel(run_id)  # O(1)
    except t3_client.T3Error:  # O(1)
        return _stop(rec, thread)  # O(1)
    return []  # O(1)


def _refused(sd: Path, rec: dict[str, Any], why: str, folder: Path | None = None, prefix: str = opinion_git.OPINION_REF) -> dict[str, Any]:  # T3 answered the start with an error: no run exists | O(1)
    _move(sd, rec["nonce"], folder=folder, state="failed")  # closed before the ref goes | O(1)
    lines = []  # O(1)
    try:  # O(1)
        opinion_git.delete_ref(Path(rec["root"]), rec.get("ref") or prefix + rec["nonce"], prefix)  # O(1)
    except (opinion_git.SnapshotError, ValueError) as e:  # O(1)
        lines = [f"opinion: {rec['member']} snapshot ref kept: {e}"]  # O(1)
    return _result("fallback", why, lines=lines)  # O(1)


def _why(status: str, detail: str) -> str:  # O(1)
    return f"run {status}: {detail}" if detail else f"run {status}"  # O(1)


def _ok(thread: str | None, output: object) -> dict[str, Any]:  # O(1)
    worktree = None  # O(1)
    if thread:  # O(1)
        try:  # O(1)
            worktree = (t3_client.thread_show(thread, 0).get("thread") or {}).get("worktreePath")  # O(1)
        except t3_client.T3Error:  # O(1)
            worktree = None  # O(1)
    return _result("ok", "", thread, output, worktree)  # O(1)


def _poll(sd: Path, rec: dict[str, Any], run_id: str, deadline: float, timeout: float, folder: Path | None = None,
          prefix: str = opinion_git.OPINION_REF) -> dict[str, Any]:  # O(w)
    thread: str | None = None  # O(1)
    while True:  # O(w) iterations
        left = deadline - time.monotonic()  # no show starts after the deadline | O(1)
        if left <= 0:  # O(1)
            return _result("skipped", f"timed out after {int(timeout)} s", thread, lines=_cancel(rec, run_id, thread))  # O(1)
        try:  # O(1)
            seen = opinion_run.view(t3_client.workflow_show(run_id))  # O(1)
        except t3_client.T3Error:  # a failed look is retried until the deadline | O(1)
            seen = {"status": None, "thread": None, "output": None, "detail": ""}  # O(1)
        if seen["thread"] and seen["thread"] != thread:  # O(1)
            thread = seen["thread"]  # O(1)
            _move(sd, rec["nonce"], folder=folder, thread=thread)  # O(1)
        status, detail = seen["status"], seen["detail"]  # O(1)
        if status == "completed":  # O(1)
            return _ok(thread, seen["output"])  # O(1)
        if status == "paused" and not thread and str(detail).startswith(NO_PROJECT):  # no step thread exists: the project folder is unknown to T3 | O(1)
            lines = _cancel(rec, run_id, None)  # O(1)
            return _refused(sd, rec, str(detail), folder, prefix) if not lines else _result("skipped", _why("paused", str(detail)), lines=lines)  # O(1)
        if status == "paused":  # counts as failed: stop what is left of it | O(1)
            return _result("skipped", _why("paused", str(detail)), thread, lines=_cancel(rec, run_id, thread))  # O(1)
        if status in opinion_run.TERMINAL:  # failed or cancelled | O(1)
            return _result("skipped", _why(str(status), str(detail)), thread)  # O(1)
        time.sleep(min(POLL_S, max(0.0, deadline - time.monotonic())))  # O(1)


def ask(sd: Path, rec: dict[str, Any], brief: str, schema_text: str, instance: str, model: str, timeout: float = 900.0, *,  # O(m + w)
        folder: Path | None = None, prefix: str = opinion_git.OPINION_REF, caller: str = "sl opinion") -> dict[str, Any]:
    """Run one member for a `starting` record: status ok, skipped or fallback, plus the lines the lead must see."""
    deadline = time.monotonic() + timeout  # the limit covers the start too | O(1)
    nonce = rec["nonce"]  # O(1)
    payload = opinion_run.payload(rec, brief, schema_text, instance, model, timeout, caller)  # O(m)
    if not opinion_records.move(sd, nonce, "starting", folder=folder, state="submitted", key=nonce, input=payload):  # O(m)
        return _result("skipped", "record closed before launch")  # O(1)
    rec = {**rec, "state": "submitted", "key": nonce, "input": payload}  # O(m)
    run_id = ""  # O(1)
    for attempt in (1, 2):  # an ambiguous error is repeated once: the stored key and input return the same run | O(1)
        try:  # O(1)
            run_id = opinion_run.start(rec)  # O(m)
            break  # O(1)
        except t3_client.T3Error as e:  # O(1)
            if e.code == "exit":  # T3 answered: no run exists | O(1)
                return _refused(sd, rec, e.message, folder, prefix)  # O(1)
            if attempt == 1 and e.code in AMBIGUOUS and time.monotonic() < deadline:  # O(1)
                continue  # O(1)
            lines = [] if e.code == "missing" else _stop(rec, None)  # a run may exist: the lead's `cleanup --wait` repeats the keyed start and cancels it; no t3 binary means no run | O(1)
            return _result("skipped", e.message, lines=lines)  # unknown whether a run exists: record and ref stay for cleanup | O(1)
    _move(sd, nonce, folder=folder, state="pending", run_id=run_id)  # O(1)
    return _poll(sd, rec, run_id, deadline, timeout, folder, prefix)  # O(w)
