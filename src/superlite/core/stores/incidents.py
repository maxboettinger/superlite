"""The incident log: entry validation and the locked append (W2.0, from incident, which re-exports them)."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from superlite.core.jsonfile import _lock, _unlock

KINDS = ("test-failure", "exception", "workaround", "spec-ambiguity",
         "assumption", "flaky", "perf", "unsure", "verified")
CONFIDENCE = ("low", "medium", "high")
MAX_CONTEXT = 200


def _clean(s: str | None) -> str | None:
    return s.encode("utf-8", "surrogateescape").decode("utf-8", "replace") if isinstance(s, str) else s


def make_entry(file: str, line: int, context: str, agent: str | None = None, kind: str | None = None, resolution: str | None = None, confidence: str | None = None) -> dict[str, Any]:
    """One validated log entry; ValueError on bad input."""
    file, context = _clean(file) or "", _clean(context) or ""
    agent, resolution = _clean(agent), _clean(resolution)
    if line < 0:
        raise ValueError("line must be >= 0")
    if kind is not None and kind not in KINDS:
        raise ValueError(f"kind must be one of: {', '.join(KINDS)}")
    if confidence is not None and confidence not in CONFIDENCE:
        raise ValueError(f"confidence must be one of: {', '.join(CONFIDENCE)}")
    if not file or not context:
        raise ValueError("file and context are required")
    ctx = context
    if len(ctx) > MAX_CONTEXT:
        ctx = ctx[:MAX_CONTEXT - 1] + "…"
    entry = {"file": file, "line": int(line), "context": ctx}
    for key, val in (("agent", agent), ("kind", kind), ("resolution", resolution),
                     ("confidence", confidence)):
        if val is not None:
            entry[key] = val
    now = time.time()
    entry["time"] = time.strftime("%H:%M:%S", time.localtime(now))
    entry["epoch"] = now  # comparable with a test run's start, across midnight too (#101)
    return entry


def append(log: str | Path, entries: list[dict[str, Any]]) -> None:  # one open, lock and fsync for the whole batch
    """Append entries (dicts from make_entry) under one lock: one open and one fsync."""
    if not entries:
        return
    data = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries).encode("utf-8")
    path = Path(log)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "ab+") as f:
        _lock(f)
        try:
            f.seek(0, os.SEEK_END)
            f.write(data)  # append
            f.flush()
            os.fsync(f.fileno())
        finally:
            _unlock(f)
