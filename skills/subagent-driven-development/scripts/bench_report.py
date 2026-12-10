"""Capability benchmark monitoring view: per task and plugin version, the outcome rate and metric medians of the last N trials. Stdlib only."""
# Complexity notation:
#   t = trials in the ledger, n = nodes of one trial
from __future__ import annotations  # O(1)
from pathlib import Path  # O(1)
from statistics import median  # O(1)
from typing import Any  # O(1)
import json  # O(1)

from bench_record import TrialRecord  # O(1)
from bench_rollup import Totals, format_total, rollup  # O(1)

_MEDIANS = ("score", "weighted_tokens", "work_s", "agents", "depth", "handoffs", "crashes")  # O(1)
_FIVE = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output")  # O(1)
_WEIGHTS = Path(__file__).resolve().parents[3] / "bench" / "capabilities" / "weights.json"  # O(1) the script's own checkout


def _load_weights() -> dict[str, Any]:  # O(file size)
    try:  # O(1)
        data = json.loads(_WEIGHTS.read_text(encoding="utf-8"))  # O(file size)
    except (OSError, ValueError):  # O(1)
        return {}  # O(1)
    return data if isinstance(data, dict) else {}  # O(1)


def _read(home: Path) -> list[TrialRecord]:  # O(t)
    """Trial records of the ledger in file order; a line that does not parse is skipped."""
    try:  # O(1)
        lines = (home / "bench" / "trials.jsonl").read_text(encoding="utf-8").splitlines()  # O(file size)
    except OSError:  # O(1)
        return []  # O(1)
    out: list[TrialRecord] = []  # O(1)
    for line in lines:  # O(t)
        try:  # O(1)
            out.append(TrialRecord.from_json(line))  # O(n)
        except (ValueError, KeyError, TypeError):  # O(1)
            continue  # O(1)
    return out  # O(1)


def _med(values: list[float | None]) -> float | None:  # O(k log k)
    known = [v for v in values if v is not None]  # O(k)
    return round(float(median(known)), 2) if known else None  # O(k log k)


def _total_tokens(t: Totals) -> int | None:  # O(1)
    known = [getattr(t.usage, k) for k in _FIVE if getattr(t.usage, k) is not None]  # O(1)
    return sum(known) if known else None  # O(1)


def _cell(trials: list[TrialRecord], weights: dict[str, Any]) -> dict[str, Any]:  # O(trials * n)
    valid = [r for r in trials if r.status != "invalid"]  # O(trials)
    totals = [rollup(r.nodes, weights, r.session) for r in valid]  # O(trials * n)
    wins = sum(1 for r in valid if r.status == "success")  # O(trials)
    metrics: dict[str, list[float | None]] = {  # O(trials)
        "score": [r.score for r in valid], "weighted_tokens": [t.weighted_tokens for t in totals],  # O(trials)
        "work_s": [t.work_s for t in totals], "agents": [t.agents for t in totals], "depth": [t.depth for t in totals],  # O(trials)
        "handoffs": [t.handoffs for t in totals], "crashes": [t.crashes for t in totals]}  # O(trials)
    sums = [(_total_tokens(t), t.unknown_nodes) for t in totals]  # O(trials)
    known = [s for s, _ in sums if s is not None]  # O(trials)
    unknown = max((u for _, u in sums), default=0)  # O(trials)
    return {"trials": len(trials), "invalid_trials": len(trials) - len(valid),  # O(1)
            "success_rate": round(wins / len(valid), 2) if valid else None,  # O(1)
            "median": {k: _med(metrics[k]) for k in _MEDIANS},  # O(trials log trials)
            "total_tokens": format_total(int(median(known)), unknown) if known else None,  # O(trials log trials)
            "collect_s": [r.collect_s for r in trials]}  # O(trials)


def report(home: Path, last: int) -> dict[str, dict[str, dict[str, Any]]]:  # O(t * n)
    """Task id to plugin version to the cell of its last `last` trials in ledger order. Invalid trials stay out of every rate and median."""
    weights = _load_weights()  # O(file size)
    by_task: dict[str, list[TrialRecord]] = {}  # O(1)
    for r in _read(home):  # O(t)
        by_task.setdefault(r.task, []).append(r)  # O(1)
    out: dict[str, dict[str, dict[str, Any]]] = {}  # O(1)
    for task, recs in by_task.items():  # O(tasks)
        by_version: dict[str, list[TrialRecord]] = {}  # O(1)
        for r in recs[-last:] if last > 0 else recs:  # O(last)
            by_version.setdefault(str(r.stamp.get("plugin", "unknown")), []).append(r)  # O(1)
        out[task] = {v: _cell(rs, weights) for v, rs in by_version.items()}  # O(last * n)
    return out  # O(1)
