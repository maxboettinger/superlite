#!/usr/bin/env python3
"""Agent stop telemetry (#933): `sl telemetry agent-stop` turns one subagent transcript into an `agent_stop` line and, for a
reviewer, a `review` line. Only counts and labels leave the transcript; no text of it is copied.

    telemetry_agents.agent_stop(transcript, agent_type, sd=None, agent_id=None) -> dict | None   (fields of the line)
    telemetry_agents.main(a) -> 0   (a: Namespace with transcript, agent_type, agent_id, cwd, sd; never raises)
"""
from __future__ import annotations

import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
import argparse
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from superlite.metrics import usage as mx  # noqa: E402

TASK = re.compile(r"^\s*([A-Z]{1,3}\d+[A-Za-z]?)\b")  # a plan task id at the start of an Agent description
REVIEWERS = {"package-reviewer": "package", "final-reviewer": "final"}


def role_of(agent_type: str | None) -> str | None:  # `superlite:implementer` -> implementer
    return (agent_type or "").rsplit(":", 1)[-1] or None


def _task(sd: str | Path | None, agent_id: str | None) -> str | None:  # the task id of this agent's launch row in metrics.jsonl
    if not sd or not agent_id:
        return None
    for r in mx.read_jsonl(Path(sd) / "metrics.jsonl"):
        if r.get("ev") == "launch" and r.get("agent_id") == agent_id:
            m = TASK.match(r.get("desc") or "")
            return str(m.group(1)) if m else None
    return None


def _scan(transcript: str | Path) -> dict[str, Any] | None:  # facts of one transcript, or None when it holds no assistant turn
    rows = mx.read_jsonl(transcript)
    stamps = [t for t in (mx._ts(e) for e in rows) if t is not None]
    calls, text = 0, ""
    seen: set[Any] = set()
    models: dict[str, int] = {}
    for e in rows:
        if e.get("type") != "assistant":
            continue
        msg = e.get("message") or {}
        if msg.get("model"):
            models[msg["model"]] = models.get(msg["model"], 0) + 1
        parts: list[str] = []
        for b in msg.get("content") or []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use" and b.get("id") not in seen:  # a streamed snapshot repeats its blocks
                seen.add(b.get("id"))
                calls += 1
            elif b.get("type") == "text" and isinstance(b.get("text"), str):
                parts.append(b["text"])
        if parts:
            text = "\n".join(parts)  # the last assistant text wins
    if not models:
        return None
    return {"calls": calls, "text": text, "model": max(models, key=lambda m: (models[m], m)),
            "duration": round(max(stamps) - min(stamps), 1) if stamps else None}


def agent_stop(transcript: str | Path, agent_type: str | None, sd: str | Path | None = None, agent_id: str | None = None) -> dict[str, Any] | None:  # the `agent_stop` fields, None for an unreadable transcript
    import fleet_report  # noqa: E402
    facts = _scan(transcript)
    if facts is None:
        return None
    u = mx.session_usage(transcript, sidechain=True)
    t = u["tokens"]
    status = fleet_report.parse(facts["text"])["status"]
    return {"task": _task(sd, agent_id), "role": role_of(agent_type), "model": facts["model"], "effort": None,
            "account": None, "machine": None, "duration_s": facts["duration"],
            "tokens": {"in": t["input"], "out": t["output"], "cache_read": t["cache_read"], "cache_write": t["cache_write"]},
            "cost_usd": u["cost_usd"], "tool_calls": facts["calls"], "status": None if status == "UNKNOWN" else status}


def _review(transcript: str | Path, role: str | None, sd: str | Path | None, fields: dict[str, Any], cwd: str | None) -> None:  # one `review` line for a reviewer stop
    import fleet_report  # noqa: E402
    from superlite.core import telemetry  # noqa: E402
    kind = REVIEWERS.get(role)
    facts = _scan(transcript) if kind else None
    if not facts:
        return
    rep = fleet_report.parse(facts["text"])
    run = telemetry.run_id(Path(sd) if sd else None)
    if run is None:  # no run: the FR<n> label digits, else None; never a count over unrelated null-run lines
        m = re.search(r"FR(\d+)", fields.get("task") or "")
        rnd = int(m.group(1)) if m else None
    else:
        rnd = 1 + telemetry.count("review", run, review_kind=kind)
    telemetry.emit("review", sd=sd, cwd=cwd, review_kind=kind, verdict=fields["status"], findings=len(rep["findings"]), round=rnd)


def main(a: argparse.Namespace) -> int:  # emit the lines of one agent stop; never raises, always 0
    try:
        from superlite.core import telemetry  # noqa: E402
        sd = a.sd or None
        fields = agent_stop(Path(a.transcript), a.agent_type, sd, getattr(a, "agent_id", None))
        if fields is None:
            return 0
        telemetry.emit("agent_stop", sd=sd, cwd=getattr(a, "cwd", None), **fields)
        _review(Path(a.transcript), fields["role"], sd, fields, getattr(a, "cwd", None))
    except BaseException:  # noqa: BLE001 | a telemetry failure never reaches the hook
        pass
    return 0
