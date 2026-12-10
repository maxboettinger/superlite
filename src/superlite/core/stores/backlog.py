"""backlog.json: its path, empty value, reader and batch lookup (W2.0, from backlog_state, which re-exports them).

`update` stays in backlog_state: it emits telemetry, which is not in core yet.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

def path(root: str | Path) -> Path:
    return Path(root) / ".superlite" / "backlog.json"


def default() -> dict[str, Any]:
    return {"version": 1, "repo": "", "approved_ship": None, "titles": {}, "outside": [], "admitted": [],
            "skipped": [], "batches": []}


def load(p: str | Path) -> dict[str, Any]:
    try:
        d = json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default()
    return d if isinstance(d, dict) else default()


def batch(data: dict[str, Any], bid: str) -> dict[str, Any]:
    for b in data.get("batches", []):
        if b.get("id") == bid:
            return b
    raise KeyError(f"unknown batch {bid}")
