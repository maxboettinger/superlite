#!/usr/bin/env python3
"""Scoreboard: rolling cost and quality board over the shipped batch rows (free: reads batch-costs.jsonl only).

    scoreboard.py [--root R] [--window N] [--json]

Prints one line per metric (`name now base change`), then flags and outliers; exits 1 when a flag is set.
A row whose worker cost was not measured has no total_usd (lead metrics still count); the header names the count (#1216).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package

MEDIANS = ("lead_usd", "total_usd", "lead_turns")  # rise above RISE flags
MEANS = ("points", "first_pass")
RISE = 0.30
POINTS_UP = 2.0
PASS_DOWN = 0.10
COST_X = 3  # a total above COST_X times the baseline median is an outlier
BAD_LETTERS = ("D", "E", "F")


def _num(v: object) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def workers_unmeasured(row: dict[str, Any]) -> bool:
    """True when the row's worker cost was not measured, so it stays out of totals and means (#1216, #1233)."""
    raw_workers = row.get("workers_total")
    workers = raw_workers if isinstance(raw_workers, dict) else {}
    return (_num(workers.get("unmeasured")) or 0) > 0 or ((_num(workers.get("n")) or 0) > 0 and not _num(workers.get("cost_usd")))


def metrics(row: dict[str, Any]) -> dict[str, Any]:
    lead = row["lead"]  # KeyError = malformed row
    raw_grade = row.get("grade")
    grade = raw_grade if isinstance(raw_grade, dict) else {}
    lead_usd = float(lead["cost_usd"])
    raw_workers = row.get("workers_total")
    workers = raw_workers if isinstance(raw_workers, dict) else {}
    tasks = _num(grade.get("tasks"))
    first = _num(grade.get("first_time_pass"))
    wcost = _num(workers.get("cost_usd"))
    return {"lead_usd": lead_usd, "total_usd": None if workers_unmeasured(row) else lead_usd + (wcost or 0.0),
            "lead_turns": _num(lead.get("turns")), "points": _num(grade.get("points")),
            "first_pass": first / tasks if tasks and first is not None else None}


def shipped(rows: list[Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    last: dict[Any, dict[str, Any]] = {}
    for i, r in enumerate(rows):
        if isinstance(r, dict) and r.get("row") == "batch" and r.get("batch") is not None:
            last.pop(r["batch"], None)  # a later row moves the batch to its own place
            last[r["batch"]] = r
    out: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for r in last.values():
        if r.get("end") != "shipped":
            continue
        try:
            out.append((r, metrics(r)))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _vals(items: list[tuple[dict[str, Any], dict[str, Any]]], name: str) -> list[Any]:
    return [m[name] for _, m in items if m.get(name) is not None]


def _fmt(name: str, v: float) -> str:
    return f"{v:.2f}" if name in ("lead_usd", "total_usd", "first_pass") else (f"{v:.0f}" if name == "lead_turns" else f"{v:.1f}")


def board(rows: list[Any], window: int = 15) -> dict[str, Any]:
    items = shipped(rows)
    now, base = (items[-window:], items[:-window]) if window > 0 else ([], items)
    out: dict[str, Any] = {"enough": len(now) >= window > 0 and len(base) >= window, "window": window, "now": len(now), "baseline": len(base),
           "metrics": {}, "flags": [], "outliers": []}
    for r, m in now:
        if str(r.get("grade", {}).get("letter") if isinstance(r.get("grade"), dict) else "") in BAD_LETTERS:
            out["outliers"].append(f"{r['batch']} grade {r['grade']['letter']}")
    tot = _vals(base, "total_usd")
    med = statistics.median(tot) if tot else 0
    for r, m in now:
        if med > 0 and m["total_usd"] is not None and m["total_usd"] > COST_X * med:
            out["outliers"].append(f"{r['batch']} cost {m['total_usd']:.2f} ({COST_X}x median {med:.2f})")
    if not out["enough"]:
        return out
    for name in MEDIANS + MEANS:
        a, b = _vals(base, name), _vals(now, name)
        if not a or not b:
            continue
        f = statistics.median if name in MEDIANS else statistics.fmean
        x, y = f(a), f(b)
        out["metrics"][name] = {"base": x, "now": y}
        if name in MEDIANS:
            if x > 0 and round((y - x) / x, 6) > RISE:
                out["flags"].append(f"{name} +{round((y - x) / x * 100):d}% ({_fmt(name, x)} -> {_fmt(name, y)})")
        elif name == "points" and round(y - x, 6) >= POINTS_UP:
            out["flags"].append(f"points +{y - x:.1f} ({_fmt(name, x)} -> {_fmt(name, y)})")
        elif name == "first_pass" and round(x - y, 6) >= PASS_DOWN:
            out["flags"].append(f"first_pass {y - x:+.2f} ({_fmt(name, x)} -> {_fmt(name, y)})")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="scoreboard.py", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346)
    ap.add_argument("--root")
    ap.add_argument("--window", type=int, default=15)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    import batch_cost
    if a.root:
        root = Path(a.root)
    else:
        from superlite.core import git as core_git
        try:
            root = core_git.main_root(Path.cwd())
        except RuntimeError as e:
            print(f"scoreboard: {e}", file=sys.stderr)
            return 2
    rows = batch_cost.read_rows(root)
    b = board(rows, a.window)
    if a.json:
        print(json.dumps(b))
        return 1 if b["flags"] else 0
    if not shipped(rows):
        print("scoreboard: no batch rows")
        return 0
    u = sum(1 for _, m in shipped(rows) if m["total_usd"] is None)
    print(f"scoreboard: {b['now']} now, {b['baseline']} baseline, window {b['window']}" + (f", {u} unmeasured" if u else "") + ("" if b["enough"] else " (not enough rows)"))
    for name, v in b["metrics"].items():
        ch = (v["now"] - v["base"]) / v["base"] * 100 if v["base"] and name in MEDIANS else v["now"] - v["base"]
        print(f"{name} {_fmt(name, v['now'])} {_fmt(name, v['base'])} " + (f"{ch:+.0f}%" if name in MEDIANS else f"{ch:+.2f}"))
    for f in b["flags"]:
        print(f"FLAG {f}")
    for o in b["outliers"]:
        print(f"OUTLIER {o}")
    return 1 if b["flags"] else 0


if __name__ == "__main__":
    sys.exit(main())
