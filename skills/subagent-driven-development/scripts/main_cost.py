#!/usr/bin/env python3
"""Main's cost per plan round (#680): notes main's sessions in backlog.json, writes one main row per round.

A main row sums main's session transcripts since the previous main row's window end; a session whose transcript is gone is listed as unmeasured.
Recording never raises: note_session and record_main return None on any error."""
from __future__ import annotations

import time
from pathlib import Path
from collections.abc import Mapping
from typing import Any

import backlog_state
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.metrics.main_cost import *  # noqa: E402,F403 | the L1 part moved there (W2-B); flat callers keep these names
from superlite.metrics.main_cost import _env, _session_id  # noqa: E402,F401 | private names note_session reads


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
