"""backlog.json: its path, empty value, reader, locked update and batch lookup (W2.0 and W3.0, from backlog_state,
which re-exports them). `update` emits one telemetry batch line per changed batch state.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from superlite.core import jsonfile

if TYPE_CHECKING:
    from collections.abc import Callable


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


_T = TypeVar("_T")


def update(p: str | Path, fn: Callable[[dict[str, Any]], _T]) -> _T:
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    with jsonfile.locked(p.with_name(p.name + ".lock")):
        d = load(p)
        before = {b.get("id"): b.get("state") for b in d.get("batches", []) if isinstance(b, dict)}
        res = fn(d)
        jsonfile.write_atomic(p, json.dumps(d, indent=2))
        _telemetry(p, d, before)
        return res


def _telemetry(p: Path, d: dict[str, Any], before: dict[str, Any]) -> None:  # one batch line per changed state; never raises
    try:
        from superlite.core import telemetry
        root = p.parent.parent
        for b in d.get("batches", []):
            if not isinstance(b, dict):
                continue
            bid, state = b.get("id"), b.get("state")
            if state == before.get(bid) or not state:
                continue
            leads = [x for x in b.get("leads") or [] if isinstance(x, dict)]
            model = leads[-1].get("model") if leads else None
            reason = None  # park and no-change reasons are agent prose: they stay in backlog.json
            telemetry.emit("batch", cwd=str(root), batch=bid, state=state, lead_model=model,
                           pr=b.get("pr"), reason=reason)
            end = ("done" if b.get("no_change") else "shipped") if state == "shipped" else "parked" if state == "parked" else None
            if end:
                telemetry.finish_deferred(telemetry.batch_key(root, bid), end, reason)
    except BaseException:
        pass
