#!/usr/bin/env python3
"""One opinion member as a run of max-core's `member-call` T3 workflow: the payload, the keyed start and a view of a run."""

from __future__ import annotations

import math
import os
import sys
from pathlib import Path
from typing import Any

from superlite.backends import t3 as t3_client  # noqa: E402

WORKFLOW = "member-call"
TERMINAL = frozenset({"completed", "failed", "cancelled"})  # `paused` is not terminal here: the caller treats it as failed and cancels
NO_RUN = frozenset({"exit", "e2big"})  # start errors after which no run exists: T3 answered with an error, or the input never reached it


def _minutes(seconds: float) -> str:  # whole minutes, rounded up
    n = max(1, math.ceil(seconds / 60))
    return f"{n} minute" if n == 1 else f"{n} minutes"


def payload(rec: dict[str, Any], brief: str, schema: str, instance: str, model: str, timeout_s: float,
            caller: str = "sl opinion") -> dict[str, Any]:
    return {"project": rec["project"], "baseRef": rec["sha"], "instance": instance, "model": model,
            "options": [{"id": "reasoningEffort", "value": "high"}],
            "title": " ".join(x for x in (caller, rec["stage"], rec["member"], rec["nonce"]) if x), "brief": brief, "schema": schema,
            "caller": os.environ.get("T3CODE_THREAD_ID") or "", "timeout": _minutes(timeout_s)}


def start(rec: dict[str, Any]) -> str:  # the run id; a repeat with the stored key and input returns the same run
    answer = t3_client.workflow_start(WORKFLOW, rec["key"], rec["input"])
    run = answer.get("run") if isinstance(answer, dict) else None
    run_id = run.get("runId") if isinstance(run, dict) else None
    if not isinstance(run_id, str) or not run_id:
        raise t3_client.T3Error("parse", f"workflow start answered without a run id: {str(answer)[:200]}")
    return run_id


def _dict(value: object, what: str) -> dict[str, Any]:  # an absent field is empty, a field of another type is a parse error
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise t3_client.T3Error("parse", f"workflow show: {what} is not an object: {str(value)[:200]}")
    return value


def view(show: dict[str, Any]) -> dict[str, Any]:  # status, thread id, answer and detail of a `workflow show` answer
    run = _dict(show.get("run"), "run")
    result = _dict(run.get("result"), "result")
    thread = _dict(result.get("thread"), "result.thread").get("threadId")
    steps = show.get("steps")
    if steps is not None and not isinstance(steps, list):
        raise t3_client.T3Error("parse", f"workflow show: steps is not a list: {str(steps)[:200]}")
    rows = [_dict(s, "step") for s in steps or []]
    if not thread:
        thread = next((s["threadId"] for s in reversed(rows) if s.get("threadId")), None)
    return {"status": run.get("status"), "thread": thread, "output": result.get("value"), "detail": run.get("detail") or ""}
