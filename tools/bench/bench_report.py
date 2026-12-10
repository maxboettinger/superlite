"""Capability benchmark monitoring view: per task and plugin version, the outcome rate and metric medians of the last N trials. Stdlib only."""
from __future__ import annotations
from pathlib import Path
from statistics import median
from typing import Any
import json

from tools import ROOT
from tools.bench.bench_record import TrialRecord
from tools.bench.bench_rollup import Totals, format_total, rollup

_MEDIANS = ("score", "weighted_tokens", "work_s", "agents", "depth", "handoffs", "crashes")
_FIVE = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output")
_WEIGHTS = ROOT / "bench" / "capabilities" / "weights.json"  # the script's own checkout


def _load_weights() -> dict[str, Any]:
    try:
        data = json.loads(_WEIGHTS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _read(home: Path) -> list[TrialRecord]:
    """Trial records of the ledger in file order; a line that does not parse is skipped."""
    try:
        lines = (home / "bench" / "trials.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out: list[TrialRecord] = []
    for line in lines:
        try:
            out.append(TrialRecord.from_json(line))
        except (ValueError, KeyError, TypeError):
            continue
    return out


def _med(values: list[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return round(float(median(known)), 2) if known else None


def _total_tokens(t: Totals) -> int | None:
    known = [getattr(t.usage, k) for k in _FIVE if getattr(t.usage, k) is not None]
    return sum(known) if known else None


def _cell(trials: list[TrialRecord], weights: dict[str, Any]) -> dict[str, Any]:
    valid = [r for r in trials if r.status != "invalid"]
    totals = [rollup(r.nodes, weights, r.session) for r in valid]
    wins = sum(1 for r in valid if r.status == "success")
    metrics: dict[str, list[float | None]] = {
        "score": [r.score for r in valid], "weighted_tokens": [t.weighted_tokens for t in totals],
        "work_s": [t.work_s for t in totals], "agents": [t.agents for t in totals], "depth": [t.depth for t in totals],
        "handoffs": [t.handoffs for t in totals], "crashes": [t.crashes for t in totals]}
    sums = [(_total_tokens(t), t.unknown_nodes) for t in totals]
    known = [s for s, _ in sums if s is not None]
    unknown = max((u for _, u in sums), default=0)
    return {"trials": len(trials), "invalid_trials": len(trials) - len(valid),
            "success_rate": round(wins / len(valid), 2) if valid else None,
            "median": {k: _med(metrics[k]) for k in _MEDIANS},
            "total_tokens": format_total(int(median(known)), unknown) if known else None,
            "collect_s": [r.collect_s for r in trials]}


def report(home: Path, last: int) -> dict[str, dict[str, dict[str, Any]]]:
    """Task id to plugin version to the cell of its last `last` trials in ledger order. Invalid trials stay out of every rate and median."""
    weights = _load_weights()
    by_task: dict[str, list[TrialRecord]] = {}
    for r in _read(home):
        by_task.setdefault(r.task, []).append(r)
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for task, recs in by_task.items():
        by_version: dict[str, list[TrialRecord]] = {}
        for r in recs[-last:] if last > 0 else recs:
            by_version.setdefault(str(r.stamp.get("plugin", "unknown")), []).append(r)
        out[task] = {v: _cell(rs, weights) for v, rs in by_version.items()}
    return out
