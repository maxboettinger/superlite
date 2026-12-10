#!/usr/bin/env python3
"""Main's cost per plan round (#680): notes main's sessions in backlog.json, writes one main row per round.

A main row sums main's session transcripts since the previous main row's window end; a session whose transcript is gone is listed as unmeasured.
Recording never raises: note_session and record_main return None on any error."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Mapping, Sequence
from typing import Any

import backlog_state
import batch_cost
import batch_waits
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core.stores import fleet as fleet_store
import metrics

TOKEN_KEYS = ("input", "cache_read", "cache_write", "output", "thinking")


def _env(env: Mapping[str, str] | None) -> Mapping[str, str]:  # the environment mapping to read
    return os.environ if env is None else env


def _session_id(env: Mapping[str, str]) -> str:  # main's session id, empty for a fleet worker or none
    if env.get("SUPERLITE_FLEET_WORKER"):
        return ""
    return env.get("SUPERLITE_SESSION_ID") or env.get("CLAUDE_CODE_SESSION_ID") or ""


def main_transcript(root: str | Path, session: str, env: Mapping[str, str] | None = None) -> Path | None:  # the transcript of a main session, None when no candidate exists
    env = _env(env)
    cfg = env.get("CLAUDE_CONFIG_DIR")
    bases = ([Path(cfg)] if cfg else []) + [Path.home() / ".claude"]
    r = Path(root)
    paths = [str(r)]
    try:
        res = str(r.resolve())
    except OSError:
        res = str(r)
    if res not in paths:
        paths.append(res)
    for base in bases:
        for p in paths:
            cand = base / "projects" / fleet_store.project_dir(p) / f"{session}.jsonl"
            if cand.is_file():
                return cand
    return None


def note_session(root: str | Path, env: Mapping[str, str] | None = None) -> str | None:  # add main's session id to backlog.json main_sessions once
    try:
        sid = _session_id(_env(env))
        if not sid:
            return None

        def add(d: dict[str, Any]) -> None:
            lst = d.setdefault("main_sessions", [])
            if not any(isinstance(s, dict) and s.get("id") == sid for s in lst):
                lst.append({"id": sid, "t": time.time()})

        backlog_state.update(backlog_state.path(Path(root)), add)
        return sid
    except Exception:
        return None


def _last_until(rows: Sequence[dict[str, Any]], sid: str) -> float | None:  # the window end of the last main row naming a session
    for row in reversed(rows):
        if row.get("row") == "main" and sid in (row.get("sessions") or []):
            w = (row.get("windows") or {}).get(sid)
            end: float | None = w[1] if isinstance(w, list) and len(w) == 2 else None
            return end
    return None


def main_row(root: str | Path, data: dict[str, Any], now: float | None = None, env: Mapping[str, str] | None = None) -> dict[str, Any]:  # the main row for the sessions in data
    now = time.time() if now is None else now
    rows = batch_cost.read_rows(root)
    ids = []
    for s in data.get("main_sessions") or []:
        if isinstance(s, dict) and s.get("id") and s["id"] not in ids:
            ids.append(s["id"])
    tokens = dict.fromkeys(TOKEN_KEYS, 0)
    kinds, windows, unmeasured = {}, {}, []
    turns, cost, wall = 0, 0.0, 0.0
    comps, pre = 0, 0
    for sid in ids:
        path = main_transcript(root, sid, env)
        if path is None:
            unmeasured.append(sid)
            continue
        since = _last_until(rows, sid)
        u = metrics.session_usage(path, since, now, kind=batch_waits.main_kind)
        windows[sid] = [since, now]
        turns += u["turns"]
        cost += u["cost_usd"]
        wall += u["wall_s"] or 0.0
        comps += u.get("compactions", 0)
        pre = max(pre, u.get("pre_tokens", 0))
        for k in TOKEN_KEYS:
            tokens[k] += u["tokens"].get(k, 0)
        for k, v in (u.get("kinds") or {}).items():
            cur = kinds.setdefault(k, {"turns": 0, "cost_usd": 0.0})
            cur["turns"] += v["turns"]
            cur["cost_usd"] = round(cur["cost_usd"] + v["cost_usd"], 6)
    stamp = datetime.fromtimestamp(time.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"v": 1, "row": "main", "t": stamp, "round": data.get("round"), "sessions": ids, "unmeasured": unmeasured,
            "windows": windows, "turns": turns, "compactions": comps, "pre_tokens": pre, "tokens": tokens, "cost_usd": round(cost, 6), "wall_s": round(wall, 3),
            "kinds": kinds}


def record_main(root: str | Path, env: Mapping[str, str] | None = None) -> dict[str, Any] | None:  # append the main row once per plan round
    try:
        p = backlog_state.path(Path(root))
        if not p.is_file():
            return None
        data = backlog_state.load(p)
        mains = [r for r in batch_cost.read_rows(root) if r.get("row") == "main"]
        if mains and mains[-1].get("round") == data.get("round"):
            return None
        row = main_row(root, data, env=env)
        cp = batch_cost.costs_path(root)
        cp.parent.mkdir(parents=True, exist_ok=True)
        with open(cp, "a") as f:
            f.write(json.dumps(row) + "\n")
        return row
    except Exception:
        return None
