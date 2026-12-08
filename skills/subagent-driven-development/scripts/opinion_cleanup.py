#!/usr/bin/env python3
"""Close open opinion records: dead callers, and T3 threads that stopped, whose checkout, branch and snapshot ref go away."""

# Complexity notation:
# o = open records, r = rows of a thread list, f = files in the checkout, w = waiting passes
from __future__ import annotations  # O(1)

import time  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

import opinion_git  # O(1)
import opinion_records  # O(1)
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


def _move(sd: Path, rec: dict[str, Any], **fields: Any) -> bool:  # noqa: ANN401 - record values | O(1)
    """Change the record only while it still has rec's state: a launcher or a second cleanup may be faster."""
    return opinion_records.move(sd, rec["nonce"], rec["state"], **fields)  # O(1)


def _drop_ref(rec: dict[str, Any]) -> list[str]:  # O(git)
    try:  # O(1)
        opinion_git.delete_ref(Path(rec["root"]), rec.get("ref") or opinion_git.OPINION_REF + rec["nonce"])  # O(git)
    except (opinion_git.SnapshotError, ValueError) as e:  # O(1)
        return [f"opinion: {rec['member']} snapshot ref kept: {e}"]  # O(1)
    return []  # O(1)


def _close(sd: Path, rec: dict[str, Any]) -> tuple[bool, list[str]]:  # a record that never got a thread | O(git)
    if not _move(sd, rec, state="failed"):  # closed before the ref goes: a late launcher then exits | O(1)
        return False, []  # O(1)
    return True, _drop_ref(rec)  # O(git)


def _finish(sd: Path, rec: dict[str, Any], lines: list[str], found: bool) -> tuple[bool, list[str]]:  # a record with a thread | O(f)
    thread = rec["thread"]  # O(1)
    view = t3_client.thread_show(thread, 0).get("thread") or {}  # O(1)
    status = view.get("status")  # O(1)
    if status not in TERMINAL:  # O(1)
        stop = [stop_line(thread)] if found else []  # the lead did not know this id yet | O(1)
        return False, [*lines, *stop, f"opinion: {rec['member']} thread {thread} is {status}"]  # O(1)
    root = Path(rec["root"])  # O(1)
    if rec["stage"] == "review" and not rec.get("guarded"):  # only the review stage freezes the tree; a retry does not judge it again | O(1)
        lines += opinion_git.guard(root, sd, rec)  # O(f)
    removed = opinion_git.drop_thread_checkout(root, view.get("worktreePath"), view.get("branch"), protect=[root])  # O(f)
    kept_ref = _drop_ref(rec)  # O(git)
    lines += [*removed, *kept_ref]  # O(1)
    if kept_ref or any(x.startswith("opinion: could not ") for x in removed):  # a failed removal, not a refused one: retry | O(1)
        _move(sd, rec, guarded=True)  # the thread stopped and the guard ran: only the removal is left | O(1)
        return False, lines  # O(1)
    _move(sd, rec, state="done")  # O(1)
    return True, lines  # O(1)


def clean_one(sd: Path, rec: dict[str, Any]) -> tuple[bool, list[str]]:  # (record closed, lines to print) | O(r + f)
    now = opinion_records.load(sd, rec["nonce"])  # rec may be stale | O(1)
    if now is None or now.get("state") not in opinion_records.OPEN:  # O(1)
        return True, []  # O(1)
    if now["state"] == "starting":  # O(1)
        return (False, []) if opinion_records.pid_alive(now.get("opinion_pid")) else _close(sd, now)  # O(git)
    if now["state"] == "submitted" and opinion_records.pid_alive(now.get("client_pid")):  # O(1)
        return False, []  # O(1)
    found = False  # O(1)
    try:  # O(1)
        if now["state"] == "submitted" or not now.get("thread"):  # O(1)
            row = find_thread(now["project"], now["nonce"])  # O(r)
            if row is None:  # O(1)
                if now["state"] == "submitted":  # the client is dead and T3 has no thread | O(1)
                    return _close(sd, now)  # O(git)
                if time.time() - now.get("created", 0) > STALE_S and not opinion_records.pid_alive(now.get("client_pid")):  # O(1)
                    return _close(sd, now)  # O(git)
                return False, [pending_line(now["member"], now["nonce"])]  # O(1)
            if not _move(sd, now, state="pending", thread=row["threadId"]):  # O(1)
                return False, []  # O(1)
            now, found = {**now, "state": "pending", "thread": row["threadId"]}, True  # O(1)
        return _finish(sd, now, [], found)  # O(f)
    except (t3_client.T3Error, opinion_git.SnapshotError) as e:  # the record stays open for the next cleanup | O(1)
        stop = [stop_line(now["thread"])] if found else []  # O(1)
        return False, [*stop, f"opinion: {now['member']} cleanup failed: {e}"]  # O(1)


def cleanup(sd: Path, wait: bool = False, only: Collection[str] | None = None, limit_s: float = 120.0) -> tuple[int, list[str]]:  # O(w * o * (r + f))
    """(exit code, lines): one pass, or with `wait` a pass every 2 s until every record closed; 3 when one stays open past limit_s."""
    def records() -> list[dict[str, Any]]:  # O(o)
        return [x for x in opinion_records.open_records(sd) if only is None or x["nonce"] in only]  # O(o)

    lines: dict[str, None] = {}  # an ordered set: each line once | O(1)
    deadline = time.monotonic() + limit_s  # O(1)
    while True:  # O(w) iterations
        for rec in records():  # O(o) iterations
            lines.update(dict.fromkeys(clean_one(sd, rec)[1]))  # O(r + f)
        left = records()  # O(o)
        if not wait or not left or time.monotonic() >= deadline:  # O(1)
            break  # O(1)
        time.sleep(max(0.0, min(POLL_S, deadline - time.monotonic())))  # O(1)
    if not wait or not left:  # O(1)
        return 0, list(lines)  # O(1)
    return 3, [*lines, *(f"still running: {x['member']} {x.get('thread') or x['nonce']}" for x in left)]  # O(o)
