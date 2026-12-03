#!/usr/bin/env python3
"""Scoreboard: rolling cost and quality board over the shipped batch rows (free: reads batch-costs.jsonl only).

    scoreboard.py [--root R] [--window N] [--json]

Prints one line per metric (`name now base change`), then flags and outliers; exits 1 when a flag is set.
A row whose worker cost was not measured has no total_usd (lead metrics still count); the header names the count (#1216).
"""
# Complexity notation: r = rows
from __future__ import annotations  # O(1)

import argparse  # O(1)
import json  # O(1)
import statistics  # O(1)
import sys  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)

MEDIANS = ("lead_usd", "total_usd", "lead_turns")  # O(1) rise above RISE flags
MEANS = ("points", "first_pass")  # O(1)
RISE = 0.30  # O(1)
POINTS_UP = 2.0  # O(1)
PASS_DOWN = 0.10  # O(1)
COST_X = 3  # O(1) a total above COST_X times the baseline median is an outlier
BAD_LETTERS = ("D", "E", "F")  # O(1)


def _num(v: object) -> float | None:  # O(1)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None  # O(1)


def workers_unmeasured(row: dict[str, Any]) -> bool:  # O(1)
    """True when the row's worker cost was not measured, so it stays out of totals and means (#1216, #1233)."""
    raw_workers = row.get("workers_total")  # O(1)
    workers = raw_workers if isinstance(raw_workers, dict) else {}  # O(1)
    return (_num(workers.get("unmeasured")) or 0) > 0 or ((_num(workers.get("n")) or 0) > 0 and not _num(workers.get("cost_usd")))  # O(1)


def metrics(row: dict[str, Any]) -> dict[str, Any]:  # O(1)
    lead = row["lead"]  # O(1) KeyError = malformed row
    raw_grade = row.get("grade")  # O(1)
    grade = raw_grade if isinstance(raw_grade, dict) else {}  # O(1)
    lead_usd = float(lead["cost_usd"])  # O(1)
    raw_workers = row.get("workers_total")  # O(1)
    workers = raw_workers if isinstance(raw_workers, dict) else {}  # O(1)
    tasks = _num(grade.get("tasks"))  # O(1)
    first = _num(grade.get("first_time_pass"))  # O(1)
    wcost = _num(workers.get("cost_usd"))  # O(1)
    return {"lead_usd": lead_usd, "total_usd": None if workers_unmeasured(row) else lead_usd + (wcost or 0.0),
            "lead_turns": _num(lead.get("turns")), "points": _num(grade.get("points")),
            "first_pass": first / tasks if tasks and first is not None else None}  # O(1)


def shipped(rows: list[Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:  # O(r)
    last: dict[Any, dict[str, Any]] = {}  # O(1)
    for i, r in enumerate(rows):  # O(r)
        if isinstance(r, dict) and r.get("row") == "batch" and r.get("batch") is not None:  # O(1)
            last.pop(r["batch"], None)  # O(1) a later row moves the batch to its own place
            last[r["batch"]] = r  # O(1)
    out: list[tuple[dict[str, Any], dict[str, Any]]] = []  # O(1)
    for r in last.values():  # O(r)
        if r.get("end") != "shipped":  # O(1)
            continue  # O(1)
        try:  # O(1)
            out.append((r, metrics(r)))  # O(1)
        except (KeyError, TypeError, ValueError):  # O(1)
            continue  # O(1)
    return out  # O(r)


def _vals(items: list[tuple[dict[str, Any], dict[str, Any]]], name: str) -> list[Any]:  # O(r)
    return [m[name] for _, m in items if m.get(name) is not None]  # O(r)


def _fmt(name: str, v: float) -> str:  # O(1)
    return f"{v:.2f}" if name in ("lead_usd", "total_usd", "first_pass") else (f"{v:.0f}" if name == "lead_turns" else f"{v:.1f}")  # O(1)


def board(rows: list[Any], window: int = 15) -> dict[str, Any]:  # O(r)
    items = shipped(rows)  # O(r)
    now, base = (items[-window:], items[:-window]) if window > 0 else ([], items)  # O(r)
    out: dict[str, Any] = {"enough": len(now) >= window > 0 and len(base) >= window, "window": window, "now": len(now), "baseline": len(base),
           "metrics": {}, "flags": [], "outliers": []}  # O(1)
    for r, m in now:  # O(w)
        if str(r.get("grade", {}).get("letter") if isinstance(r.get("grade"), dict) else "") in BAD_LETTERS:  # O(1)
            out["outliers"].append(f"{r['batch']} grade {r['grade']['letter']}")  # O(1)
    tot = _vals(base, "total_usd")  # O(r)
    med = statistics.median(tot) if tot else 0  # O(r log r)
    for r, m in now:  # O(w)
        if med > 0 and m["total_usd"] is not None and m["total_usd"] > COST_X * med:  # O(1)
            out["outliers"].append(f"{r['batch']} cost {m['total_usd']:.2f} ({COST_X}x median {med:.2f})")  # O(1)
    if not out["enough"]:  # O(1)
        return out  # O(1)
    for name in MEDIANS + MEANS:  # O(1)
        a, b = _vals(base, name), _vals(now, name)  # O(r)
        if not a or not b:  # O(1)
            continue  # O(1)
        f = statistics.median if name in MEDIANS else statistics.fmean  # O(1)
        x, y = f(a), f(b)  # O(r)
        out["metrics"][name] = {"base": x, "now": y}  # O(1)
        if name in MEDIANS:  # O(1)
            if x > 0 and round((y - x) / x, 6) > RISE:  # O(1)
                out["flags"].append(f"{name} +{round((y - x) / x * 100):d}% ({_fmt(name, x)} -> {_fmt(name, y)})")  # O(1)
        elif name == "points" and round(y - x, 6) >= POINTS_UP:  # O(1)
            out["flags"].append(f"points +{y - x:.1f} ({_fmt(name, x)} -> {_fmt(name, y)})")  # O(1)
        elif name == "first_pass" and round(x - y, 6) >= PASS_DOWN:  # O(1)
            out["flags"].append(f"first_pass {y - x:+.2f} ({_fmt(name, x)} -> {_fmt(name, y)})")  # O(1)
    return out  # O(1)


def main(argv: list[str] | None = None) -> int:  # O(r)
    ap = argparse.ArgumentParser(prog="scoreboard.py", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")  # O(1)
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346) | O(1)
    ap.add_argument("--root")  # O(1)
    ap.add_argument("--window", type=int, default=15)  # O(1)
    ap.add_argument("--json", action="store_true")  # O(1)
    a = ap.parse_args(argv)  # O(1)
    import batch_cost  # O(1)
    if a.root:  # O(1)
        root = Path(a.root)  # O(1)
    else:  # O(1)
        import backlog_state  # O(1)
        try:  # O(1)
            root = backlog_state.main_root(Path.cwd())  # O(1)
        except RuntimeError as e:  # O(1)
            print(f"scoreboard: {e}", file=sys.stderr)  # O(1)
            return 2  # O(1)
    rows = batch_cost.read_rows(root)  # O(r)
    b = board(rows, a.window)  # O(r)
    if a.json:  # O(1)
        print(json.dumps(b))  # O(1)
        return 1 if b["flags"] else 0  # O(1)
    if not shipped(rows):  # O(r)
        print("scoreboard: no batch rows")  # O(1)
        return 0  # O(1)
    u = sum(1 for _, m in shipped(rows) if m["total_usd"] is None)  # O(r)
    print(f"scoreboard: {b['now']} now, {b['baseline']} baseline, window {b['window']}" + (f", {u} unmeasured" if u else "") + ("" if b["enough"] else " (not enough rows)"))  # O(1)
    for name, v in b["metrics"].items():  # O(1)
        ch = (v["now"] - v["base"]) / v["base"] * 100 if v["base"] and name in MEDIANS else v["now"] - v["base"]  # O(1)
        print(f"{name} {_fmt(name, v['now'])} {_fmt(name, v['base'])} " + (f"{ch:+.0f}%" if name in MEDIANS else f"{ch:+.2f}"))  # O(1)
    for f in b["flags"]:  # O(1)
        print(f"FLAG {f}")  # O(1)
    for o in b["outliers"]:  # O(w)
        print(f"OUTLIER {o}")  # O(w)
    return 1 if b["flags"] else 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
