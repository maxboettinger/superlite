#!/usr/bin/env python3
"""One opinion member as a run of max-core's `member-call` T3 workflow: the payload, the keyed start and a view of a run."""

# Complexity notation:
# m = brief length, n = steps of a run
from __future__ import annotations  # O(1)

import math  # O(1)
import os  # O(1)
import sys  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import t3_client  # noqa: E402 | O(1)

WORKFLOW = "member-call"  # O(1)
TERMINAL = frozenset({"completed", "failed", "cancelled"})  # `paused` is not terminal here: the caller treats it as failed and cancels | O(1)


def _minutes(seconds: float) -> str:  # whole minutes, rounded up | O(1)
    n = max(1, math.ceil(seconds / 60))  # O(1)
    return f"{n} minute" if n == 1 else f"{n} minutes"  # O(1)


def payload(rec: dict[str, Any], brief: str, schema: str, instance: str, model: str, timeout_s: float,
            caller: str = "sl opinion") -> dict[str, Any]:  # O(m)
    return {"project": rec["project"], "baseRef": rec["sha"], "instance": instance, "model": model,  # O(m)
            "options": [{"id": "reasoningEffort", "value": "high"}],  # O(1)
            "title": " ".join(x for x in (caller, rec["stage"], rec["member"], rec["nonce"]) if x), "brief": brief, "schema": schema,  # O(m)
            "caller": os.environ.get("T3CODE_THREAD_ID") or "", "timeout": _minutes(timeout_s)}  # O(1)


def start(rec: dict[str, Any]) -> str:  # the run id; a repeat with the stored key and input returns the same run | O(m)
    answer = t3_client.workflow_start(WORKFLOW, rec["key"], rec["input"])  # O(m)
    run = answer.get("run") if isinstance(answer, dict) else None  # O(1)
    run_id = run.get("runId") if isinstance(run, dict) else None  # O(1)
    if not isinstance(run_id, str) or not run_id:  # O(1)
        raise t3_client.T3Error("parse", f"workflow start answered without a run id: {str(answer)[:200]}")  # O(1)
    return run_id  # O(1)


def _dict(value: object, what: str) -> dict[str, Any]:  # an absent field is empty, a field of another type is a parse error | O(1)
    if value is None:  # O(1)
        return {}  # O(1)
    if not isinstance(value, dict):  # O(1)
        raise t3_client.T3Error("parse", f"workflow show: {what} is not an object: {str(value)[:200]}")  # O(1)
    return value  # O(1)


def view(show: dict[str, Any]) -> dict[str, Any]:  # status, thread id, answer and detail of a `workflow show` answer | O(n)
    run = _dict(show.get("run"), "run")  # O(1)
    result = _dict(run.get("result"), "result")  # O(1)
    thread = _dict(result.get("thread"), "result.thread").get("threadId")  # O(1)
    steps = show.get("steps")  # O(1)
    if steps is not None and not isinstance(steps, list):  # O(1)
        raise t3_client.T3Error("parse", f"workflow show: steps is not a list: {str(steps)[:200]}")  # O(1)
    rows = [_dict(s, "step") for s in steps or []]  # O(n)
    if not thread:  # O(1)
        thread = next((s["threadId"] for s in reversed(rows) if s.get("threadId")), None)  # O(n)
    return {"status": run.get("status"), "thread": thread, "output": result.get("value"), "detail": run.get("detail") or ""}  # O(1)
