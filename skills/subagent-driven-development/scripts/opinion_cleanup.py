#!/usr/bin/env python3
"""Close open opinion records: dead callers, and T3 workflow runs and threads that stopped, whose checkout, branch and snapshot ref go away."""

# Complexity notation:
# o = open records, r = rows of a thread list, f = files in the checkout, w = waiting passes (a run is one show, so r is 1 there)
from __future__ import annotations  # O(1)

import time  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

import opinion_git  # O(1)
import opinion_records  # O(1)
import opinion_run  # O(1)
import t3_client  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Collection  # O(1)

TERMINAL = frozenset({"completed", "failed", "cancelled", "interrupted", "rolled_back"})  # T3's TERMINAL_RUN_STATUSES | O(1)
POLL_S = 2.0  # O(1)
STALE_S = 900.0 + 300.0  # one member's timeout (opinion.TIMEOUT_S) plus a grace: T3 lists no later thread | O(1)


def stop_line(thread: str) -> str:  # O(1)
    return f"t3-stop: call t3_thread_interrupt threadId={thread} stop=true"  # O(1)


def pending_line(member: str, nonce: str) -> str:  # O(1)
    return f"t3-stop: pending {member} nonce {nonce}"  # O(1)


def find_thread(project: str, nonce: str) -> dict[str, Any] | None:  # the thread whose title holds the nonce | O(r)
    return next((x for x in t3_client.thread_list(project) if nonce in str(x.get("title") or "")), None)  # O(r)


def _move(sd: Path, rec: dict[str, Any], folder: Path | None = None, **fields: Any) -> bool:  # noqa: ANN401 - record values | O(1)
    """Change the record only while it still has rec's state: a launcher or a second cleanup may be faster."""
    return opinion_records.move(sd, rec["nonce"], rec["state"], folder=folder, **fields)  # O(1)


def _drop_ref(rec: dict[str, Any]) -> list[str]:  # O(git)
    try:  # O(1)
        prefix = rec.get("prefix") or opinion_git.OPINION_REF  # a member_call space stores its own | O(1)
        opinion_git.delete_ref(Path(rec["root"]), rec.get("ref") or prefix + rec["nonce"], prefix)  # O(git)
    except (opinion_git.SnapshotError, ValueError) as e:  # O(1)
        return [f"opinion: {rec['member']} snapshot ref kept: {e}"]  # O(1)
    return []  # O(1)


def _close(sd: Path, rec: dict[str, Any], folder: Path | None = None) -> tuple[bool, list[str]]:  # a record that never got a thread | O(git)
    if not _move(sd, rec, folder, state="failed"):  # closed before the ref goes: a late launcher then exits | O(1)
        return False, []  # O(1)
    return True, _drop_ref(rec)  # O(git)


def _finish(sd: Path, rec: dict[str, Any], lines: list[str], found: bool, folder: Path | None = None) -> tuple[bool, list[str]]:  # a record with a thread | O(f)
    thread = rec["thread"]  # O(1)
    view = t3_client.thread_show(thread, 0).get("thread") or {}  # O(1)
    status = view.get("status")  # O(1)
    if status not in TERMINAL:  # O(1)
        stop = [stop_line(thread)] if found else []  # the lead did not know this id yet | O(1)
        return False, [*lines, *stop, f"opinion: {rec['member']} thread {thread} is {status}"]  # O(1)
    return _remove(sd, rec, view, lines, folder)  # O(f)


def _remove(sd: Path, rec: dict[str, Any], view: dict[str, Any], lines: list[str], folder: Path | None = None) -> tuple[bool, list[str]]:  # the thread (or run) stopped | O(f)
    root = Path(rec["root"])  # O(1)
    if rec["stage"] == "review" and not rec.get("guarded"):  # only the review stage freezes the tree; a retry does not judge it again | O(1)
        lines += opinion_git.guard(root, sd, rec, folder=folder) if folder is not None else opinion_git.guard(root, sd, rec)  # O(f)
    removed = opinion_git.drop_thread_checkout(root, view.get("worktreePath"), view.get("branch"), protect=[root])  # O(f)
    kept_ref = _drop_ref(rec)  # O(git)
    lines += [*removed, *kept_ref]  # O(1)
    if kept_ref or any(x.startswith("opinion: could not ") for x in removed):  # a failed removal, not a refused one: retry | O(1)
        _move(sd, rec, folder, guarded=True)  # the thread stopped and the guard ran: only the removal is left | O(1)
        return False, lines  # O(1)
    if _move(sd, rec, folder, state="done") and rec.get("thread"):  # the thread is terminal and this pass closed the record: the lead settles it, a second cleanup prints none (#1565) | O(1)
        lines.append(t3_client.settle_line(rec["thread"]))  # O(1)
    return True, lines  # O(1)


def _cancel(rec: dict[str, Any], thread: str | None) -> tuple[bool, list[str]]:  # a run nobody waits for: stop it, keep the record | O(1)
    try:  # O(1)
        status = opinion_run.view(t3_client.workflow_cancel(rec["run_id"])).get("status") or "cancelled"  # O(1)
    except t3_client.T3Error:  # the run may still run: the lead must stop its thread | O(1)
        return False, [stop_line(thread) if thread else pending_line(rec["member"], rec["nonce"])]  # O(1)
    return False, [f"opinion: {rec['member']} run {rec['run_id']} is {status}"]  # the next pass sees it terminal | O(1)


def _clean_run(sd: Path, rec: dict[str, Any], folder: Path | None = None) -> tuple[bool, list[str]]:  # a submitted or pending record of a workflow run | O(f)
    now = rec  # O(1)
    if not now.get("run_id"):  # the start may have gone out without its answer: the stored key and input return the same run | O(1)
        if opinion_records.pid_alive(now.get("opinion_pid")):  # the caller is still starting it | O(1)
            return False, []  # O(1)
        try:  # O(1)
            now = {**now, "run_id": opinion_run.start(now)}  # O(1)
        except t3_client.T3Error as e:  # O(1)
            if e.code != "exit":  # unknown whether a run exists: the record stays open | O(1)
                raise  # O(1)
            return _close(sd, now, folder)  # the CLI answered with an error: no run exists | O(git)
    if now["state"] == "submitted":  # O(1)
        if not _move(sd, now, folder, state="pending", run_id=now["run_id"]):  # O(1)
            return False, []  # O(1)
        now = {**now, "state": "pending"}  # O(1)
    seen = opinion_run.view(t3_client.workflow_show(now["run_id"]))  # O(1)
    thread = seen["thread"] or now.get("thread")  # a terminal view may omit the thread the record already stored | O(1)
    if thread and thread != now.get("thread") and _move(sd, now, folder, thread=thread):  # O(1)
        now = {**now, "thread": thread}  # O(1)
    if seen["status"] in opinion_run.TERMINAL:  # O(1)
        view = (t3_client.thread_show(thread, 0).get("thread") or {}) if thread else {}  # O(1)
        if thread and view.get("status") not in TERMINAL:  # T3 marks the run cancelled before the agent stops: the checkout stays | O(1)
            return False, [f"opinion: {now['member']} thread {thread} is {view.get('status')}"]  # O(1)
        return _remove(sd, now, view, [], folder)  # O(f)
    if seen["status"] != "paused" and opinion_records.pid_alive(now.get("opinion_pid")):  # O(1)
        return False, [f"opinion: {now['member']} run {now['run_id']} is {seen['status']}"]  # O(1)
    return _cancel(now, thread)  # a paused run counts as failed | O(1)


def clean_one(sd: Path, rec: dict[str, Any], folder: Path | None = None) -> tuple[bool, list[str]]:  # (record closed, lines to print) | O(r + f)
    now = opinion_records.load(sd, rec["nonce"], folder=folder)  # rec may be stale | O(1)
    if now is None or now.get("state") not in opinion_records.OPEN:  # O(1)
        return True, []  # O(1)
    if now["state"] == "starting":  # O(1)
        return (False, []) if opinion_records.pid_alive(now.get("opinion_pid")) else _close(sd, now, folder)  # O(git)
    if now.get("input") is not None:  # a record of a workflow run; the client_pid and thread-list paths below are for old thread records | O(1)
        try:  # O(1)
            return _clean_run(sd, now, folder)  # O(f)
        except (t3_client.T3Error, opinion_git.SnapshotError) as e:  # the record stays open for the next cleanup | O(1)
            return False, [f"opinion: {now['member']} cleanup failed: {e}"]  # O(1)
    if now["state"] == "submitted" and opinion_records.pid_alive(now.get("client_pid")):  # O(1)
        return False, []  # O(1)
    found = False  # O(1)
    try:  # O(1)
        if now["state"] == "submitted" or not now.get("thread"):  # O(1)
            row = find_thread(now["project"], now["nonce"])  # O(r)
            if row is None:  # O(1)
                if now["state"] == "submitted":  # the client is dead and T3 has no thread | O(1)
                    return _close(sd, now, folder)  # O(git)
                if time.time() - now.get("created", 0) > STALE_S and not opinion_records.pid_alive(now.get("client_pid")):  # O(1)
                    return _close(sd, now, folder)  # O(git)
                return False, [pending_line(now["member"], now["nonce"])]  # O(1)
            if not _move(sd, now, folder, state="pending", thread=row["threadId"]):  # O(1)
                return False, []  # O(1)
            now, found = {**now, "state": "pending", "thread": row["threadId"]}, True  # O(1)
        return _finish(sd, now, [], found, folder)  # O(f)
    except (t3_client.T3Error, opinion_git.SnapshotError) as e:  # the record stays open for the next cleanup | O(1)
        stop = [stop_line(now["thread"])] if found else []  # O(1)
        return False, [*stop, f"opinion: {now['member']} cleanup failed: {e}"]  # O(1)


def cleanup(sd: Path, wait: bool = False, only: Collection[str] | None = None, limit_s: float = 120.0, *,
            folder: Path | None = None) -> tuple[int, list[str]]:  # O(w * o * (r + f))
    """(exit code, lines): one pass, or with `wait` a pass every 2 s until every record closed; 3 when one stays open past limit_s."""
    def records() -> list[dict[str, Any]]:  # O(o)
        return [x for x in opinion_records.open_records(sd, folder=folder) if only is None or x["nonce"] in only]  # O(o)

    lines: dict[str, None] = {}  # an ordered set: each line once | O(1)
    deadline = time.monotonic() + limit_s  # O(1)
    while True:  # O(w) iterations
        for rec in records():  # O(o) iterations
            lines.update(dict.fromkeys(clean_one(sd, rec, folder)[1]))  # O(r + f)
        left = records()  # O(o)
        if not wait or not left or time.monotonic() >= deadline:  # O(1)
            break  # O(1)
        time.sleep(max(0.0, min(POLL_S, deadline - time.monotonic())))  # O(1)
    if not wait or not left:  # O(1)
        return 0, list(lines)  # O(1)
    return 3, [*lines, *(f"still running: {x['member']} {x.get('thread') or x['nonce']}" for x in left)]  # O(o)
