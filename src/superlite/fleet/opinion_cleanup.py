#!/usr/bin/env python3
"""Close open opinion records: dead callers, and T3 workflow runs and threads that stopped, whose checkout, branch and snapshot ref go away."""

from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from superlite.opinion import git as opinion_git
from superlite.opinion import records as opinion_records
from superlite.fleet import opinion_run
from superlite.backends import t3 as t3_client

if TYPE_CHECKING:
    from collections.abc import Collection

TERMINAL = frozenset({"completed", "failed", "cancelled", "interrupted", "rolled_back"})  # T3's TERMINAL_RUN_STATUSES
POLL_S = 2.0
STALE_S = 900.0 + 300.0  # one member's timeout (opinion.TIMEOUT_S) plus a grace: T3 lists no later thread


def stop_line(thread: str) -> str:
    return f"t3-stop: call t3_thread_interrupt threadId={thread} stop=true"


def pending_line(member: str, nonce: str) -> str:
    return f"t3-stop: pending {member} nonce {nonce}"


def find_thread(project: str, nonce: str) -> dict[str, Any] | None:  # the thread whose title holds the nonce
    return next((x for x in t3_client.thread_list(project) if nonce in str(x.get("title") or "")), None)


def _move(sd: Path, rec: dict[str, Any], folder: Path | None = None, **fields: Any) -> bool:  # noqa: ANN401 - record values
    """Change the record only while it still has rec's state: a launcher or a second cleanup may be faster."""
    return opinion_records.move(sd, rec["nonce"], rec["state"], folder=folder, **fields)


def _drop_ref(rec: dict[str, Any]) -> list[str]:
    try:
        prefix = rec.get("prefix") or opinion_git.OPINION_REF  # a member_call space stores its own
        opinion_git.delete_ref(Path(rec["root"]), rec.get("ref") or prefix + rec["nonce"], prefix)
    except (opinion_git.SnapshotError, ValueError) as e:
        return [f"opinion: {rec['member']} snapshot ref kept: {e}"]
    return []


def _close(sd: Path, rec: dict[str, Any], folder: Path | None = None) -> tuple[bool, list[str]]:  # a record that never got a thread
    if not _move(sd, rec, folder, state="failed"):  # closed before the ref goes: a late launcher then exits
        return False, []
    return True, _drop_ref(rec)


def _finish(sd: Path, rec: dict[str, Any], lines: list[str], found: bool, folder: Path | None = None) -> tuple[bool, list[str]]:  # a record with a thread
    thread = rec["thread"]
    view = t3_client.thread_show(thread, 0).get("thread") or {}
    status = view.get("status")
    if status not in TERMINAL:
        stop = [stop_line(thread)] if found else []  # the lead did not know this id yet
        return False, [*lines, *stop, f"opinion: {rec['member']} thread {thread} is {status}"]
    return _remove(sd, rec, view, lines, folder)


def _remove(sd: Path, rec: dict[str, Any], view: dict[str, Any], lines: list[str], folder: Path | None = None) -> tuple[bool, list[str]]:  # the thread (or run) stopped
    root = Path(rec["root"])
    if rec["stage"] == "review" and not rec.get("guarded"):  # only the review stage freezes the tree; a retry does not judge it again
        lines += opinion_git.guard(root, sd, rec, folder=folder) if folder is not None else opinion_git.guard(root, sd, rec)
    removed = opinion_git.drop_thread_checkout(root, view.get("worktreePath"), view.get("branch"), protect=[root])
    kept_ref = _drop_ref(rec)
    lines += [*removed, *kept_ref]
    if kept_ref or any(x.startswith("opinion: could not ") for x in removed):  # a failed removal, not a refused one: retry
        _move(sd, rec, folder, guarded=True)  # the thread stopped and the guard ran: only the removal is left
        return False, lines
    if _move(sd, rec, folder, state="done") and rec.get("thread"):  # the thread is terminal and this pass closed the record: the lead settles it, a second cleanup prints none (#1565)
        lines.append(t3_client.settle_line(rec["thread"]))
    return True, lines


def _cancel(rec: dict[str, Any], thread: str | None) -> tuple[bool, list[str]]:  # a run nobody waits for: stop it, keep the record
    try:
        status = opinion_run.view(t3_client.workflow_cancel(rec["run_id"])).get("status") or "cancelled"
    except t3_client.T3Error:  # the run may still run: the lead must stop its thread
        return False, [stop_line(thread) if thread else pending_line(rec["member"], rec["nonce"])]
    return False, [f"opinion: {rec['member']} run {rec['run_id']} is {status}"]  # the next pass sees it terminal


def _clean_run(sd: Path, rec: dict[str, Any], folder: Path | None = None) -> tuple[bool, list[str]]:  # a submitted or pending record of a workflow run
    now = rec
    if not now.get("run_id"):  # the start may have gone out without its answer: the stored key and input return the same run
        if opinion_records.pid_alive(now.get("opinion_pid")):  # the caller is still starting it
            return False, []
        try:
            now = {**now, "run_id": opinion_run.start(now)}
        except t3_client.T3Error as e:
            if e.code not in opinion_run.NO_RUN:  # unknown whether a run exists: the record stays open
                raise
            return _close(sd, now, folder)  # no run exists: the CLI answered with an error, or the input is over the OS limit
    if now["state"] == "submitted":
        if not _move(sd, now, folder, state="pending", run_id=now["run_id"]):
            return False, []
        now = {**now, "state": "pending"}
    seen = opinion_run.view(t3_client.workflow_show(now["run_id"]))
    thread = seen["thread"] or now.get("thread")  # a terminal view may omit the thread the record already stored
    if thread and thread != now.get("thread") and _move(sd, now, folder, thread=thread):
        now = {**now, "thread": thread}
    if seen["status"] in opinion_run.TERMINAL:
        view = (t3_client.thread_show(thread, 0).get("thread") or {}) if thread else {}
        if thread and view.get("status") not in TERMINAL:  # T3 marks the run cancelled before the agent stops: the checkout stays
            return False, [f"opinion: {now['member']} thread {thread} is {view.get('status')}"]
        return _remove(sd, now, view, [], folder)
    if seen["status"] != "paused" and opinion_records.pid_alive(now.get("opinion_pid")):
        return False, [f"opinion: {now['member']} run {now['run_id']} is {seen['status']}"]
    return _cancel(now, thread)  # a paused run counts as failed


def clean_one(sd: Path, rec: dict[str, Any], folder: Path | None = None) -> tuple[bool, list[str]]:  # (record closed, lines to print)
    now = opinion_records.load(sd, rec["nonce"], folder=folder)  # rec may be stale
    if now is None or now.get("state") not in opinion_records.OPEN:
        return True, []
    if now["state"] == "starting":
        return (False, []) if opinion_records.pid_alive(now.get("opinion_pid")) else _close(sd, now, folder)
    if now.get("input") is not None:  # a record of a workflow run; the client_pid and thread-list paths below are for old thread records
        try:
            return _clean_run(sd, now, folder)
        except (t3_client.T3Error, opinion_git.SnapshotError) as e:  # the record stays open for the next cleanup
            return False, [f"opinion: {now['member']} cleanup failed: {e}"]
    if now["state"] == "submitted" and opinion_records.pid_alive(now.get("client_pid")):
        return False, []
    found = False
    try:
        if now["state"] == "submitted" or not now.get("thread"):
            row = find_thread(now["project"], now["nonce"])
            if row is None:
                if now["state"] == "submitted":  # the client is dead and T3 has no thread
                    return _close(sd, now, folder)
                if time.time() - now.get("created", 0) > STALE_S and not opinion_records.pid_alive(now.get("client_pid")):
                    return _close(sd, now, folder)
                return False, [pending_line(now["member"], now["nonce"])]
            if not _move(sd, now, folder, state="pending", thread=row["threadId"]):
                return False, []
            now, found = {**now, "state": "pending", "thread": row["threadId"]}, True
        return _finish(sd, now, [], found, folder)
    except (t3_client.T3Error, opinion_git.SnapshotError) as e:  # the record stays open for the next cleanup
        stop = [stop_line(now["thread"])] if found else []
        return False, [*stop, f"opinion: {now['member']} cleanup failed: {e}"]


def cleanup(sd: Path, wait: bool = False, only: Collection[str] | None = None, limit_s: float = 120.0, *,
            folder: Path | None = None) -> tuple[int, list[str]]:
    """(exit code, lines): one pass, or with `wait` a pass every 2 s until every record closed; 3 when one stays open past limit_s."""
    def records() -> list[dict[str, Any]]:
        return [x for x in opinion_records.open_records(sd, folder=folder) if only is None or x["nonce"] in only]

    lines: dict[str, None] = {}  # an ordered set: each line once
    deadline = time.monotonic() + limit_s
    while True:
        for rec in records():
            lines.update(dict.fromkeys(clean_one(sd, rec, folder)[1]))
        left = records()
        if not wait or not left or time.monotonic() >= deadline:
            break
        time.sleep(max(0.0, min(POLL_S, deadline - time.monotonic())))
    if not wait or not left:
        return 0, list(lines)
    return 3, [*lines, *(f"still running: {x['member']} {x.get('thread') or x['nonce']}" for x in left)]
