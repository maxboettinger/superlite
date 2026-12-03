#!/usr/bin/env python3
"""End-of-build report: actual metrics next to the projected ones.

    report.py --plan PLAN.md [--dir <state folder>] [--full | --json]
    report.py --list [--plans docs/plans] [--root DIR]  |  --show NAME [--full] [--root DIR]

--list and --show also read the runs archived in `<main checkout>/.superlite/runs/<id>/` (run_archive): --list names them after the
stored reports, --show finds one by run id or plan name when the plans folder holds no such report. --root picks the project.

Actual: metrics.task_records / coordinator_record (agent transcripts), the ledger's last full test run (finish.test_result, a newer run named beside it; test-summary.json when the ledger holds none), incidents.jsonl.
Projected: `.superlite/projection.json`, saved by `plan_tools lint --stable` (a fixed forecast); without it the
projection is recomputed from the plan as it is now, and the report says so. Projected wall-clock is the
critical path of the task graph under the predictor's estimates (plan_tools.schedule_report: parse_taskgraph +
effective_times, unlimited-lane CPM build minutes); the closing test tail is not counted, as actual wall-clock
runs from the first agent launch to the last finished task or fix. Anything with no projection prints `n/a`.
Prints a short summary (default) or the full text (--full); always writes the full report and json next to the plan (`<plan>.build-report.md`/`.json`, one pair per build; not `<plan>.report.md`, which may belong to a plan task) and a copy of the latest in <dir>. Stdlib only.
"""
# Complexity notation:
#   M = metrics lines, B = bytes of agent transcripts, n = tasks, e = dependency edges, I = incident lines
from __future__ import annotations  # O(1)
import argparse  # O(1)
import hashlib  # O(1)
import json  # O(1)
import random  # O(1)
import io  # O(1)
import sys  # O(1)
from datetime import datetime  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)
from typing import TYPE_CHECKING  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Sequence  # O(1)

HERE = Path(__file__).resolve().parent  # O(1)
if str(HERE) not in sys.path:  # O(1)
    sys.path.insert(0, str(HERE))  # O(1)

import metrics  # noqa: E402  | O(1)
import plan_tools as pt  # noqa: E402  | O(1)
import predict  # noqa: E402  | O(1)
import run_archive  # noqa: E402  | O(1)
import scoreboard  # noqa: E402  | O(1)
from budget import COORDINATOR_TARGET_USD  # noqa: E402  | O(1)

PROJECTION = "projection.json"  # O(1)
TOP_MISSES = 5  # O(1)


def _sha(path: str | Path) -> str:  # O(file)
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]  # O(file)


def build_projection(plan_path: str | Path | None) -> dict[str, Any]:  # O(n*(n + e) + n*M)
    """The forecast: per-task minutes and cost, run totals, wall-clock (CPM build minutes) and the critical path."""
    plan = pt.Plan.load(str(plan_path))  # O(L)
    rep = pt.schedule_report(plan, pt.build_parser().parse_args(["schedule", "--plan", "x"]))  # O(n*(n + e))
    pred = predict.predict_plan(plan, predict.load_models(), predict.load_coef())  # O(n*M)
    times = rep["times"]  # O(1)
    tasks = {t: {"pred_min": round(times[t], 3), "model": (pred["tasks"].get(t) or {}).get("model"),  # O(n)
                 "cost_usd": ((pred["tasks"].get(t) or {}).get("cost") or {}).get("total")} for t in times}
    return {"v": 1, "saved": datetime.now().isoformat(timespec="seconds"), "plan_sha": _sha(str(plan_path)),  # O(1)
            "wall_min": round(rep["build_min"], 3), "critical_path": list(rep["critical_path"]),
            "critical_path_min": round(rep["critical_path_min"], 3), "peak_width": rep["peak_width"],
            "sum_task_min": round(sum(times.values()), 3), "cost_usd": pred["totals"]["cost_usd"]["total"],
            "agents": len(times), "tasks": tasks}


def save_projection(plan_path: str | Path, sl_dir: str | Path, force: bool = False) -> Path | None:  # O(n*(n + e)) once, O(1) after
    """Write `.superlite/projection.json` once (the first successful stable lint); later calls keep the forecast."""
    out = Path(sl_dir) / PROJECTION  # O(1)
    if out.is_file() and not force:  # O(1)
        return None  # O(1)
    out.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    out.write_text(json.dumps(build_projection(plan_path), indent=1), encoding="utf-8")  # O(n)
    return out  # O(1)


def load_projection(plan_path: str | Path | None, sl_dir: str | Path) -> tuple[dict[str, Any] | None, str]:  # O(file) saved; O(n*(n + e)) recomputed
    """(projection, note). The saved forecast first; else recomputed from the plan now, with a note."""
    p = Path(sl_dir) / PROJECTION  # O(1)
    try:  # O(1)
        saved = json.loads(p.read_text(encoding="utf-8"))  # O(file)
        note = "projection: fixed forecast saved at lint " + str(saved.get("saved", ""))  # O(1)
        if plan_path and Path(plan_path).is_file() and saved.get("plan_sha") not in (None, _sha(plan_path)):  # O(file)
            note += " (plan edited since)"  # O(1)
        return saved, note  # O(1)
    except (OSError, ValueError):  # O(1)
        pass  # O(1)
    try:  # O(1)
        return build_projection(plan_path), "projection: no saved forecast, recomputed from the plan as it is now"  # O(n*(n + e))
    except Exception as e:  # noqa: BLE001 | O(1)
        return None, f"projection: n/a ({e})"  # O(1)


def delta(proj: float | None, act: float | None) -> dict[str, Any]:  # O(1)
    """Absolute and percent difference actual - projected; None where the projection is missing or zero."""
    if proj is None or act is None:  # O(1)
        return {"abs": None, "pct": None}  # O(1)
    d = act - proj  # O(1)
    return {"abs": round(d, 4), "pct": round(100.0 * d / proj, 1) if proj else None}  # O(1)


def peak_concurrency(rows: list[dict[str, Any]]) -> int:  # O(n log n)
    ev: list[tuple[float, int]] = []  # O(1)
    for r in rows:  # O(n)
        if r["start_s"] is not None and r["done_s"] is not None:  # O(1)
            ev += [(r["start_s"], 1), (r["done_s"], -1)]  # O(1)
    cur = peak = 0  # O(1)
    for _, d in sorted(ev, key=lambda x: (x[0], x[1])):  # ends sort before starts at a tie | O(n log n)
        cur += d  # O(1)
        peak = max(peak, cur)  # O(1)
    return peak  # O(1)


def _read_json(p: str | Path) -> dict[str, Any] | None:  # O(file)
    try:  # O(1)
        return json.loads(Path(p).read_text(encoding="utf-8"))  # O(file)
    except (OSError, ValueError):  # O(1)
        return None  # O(1)


def collect(plan_path: str | Path | None, sl_dir: str | Path) -> dict[str, Any]:  # O(M + B + n*(n + e))
    sl = Path(sl_dir)  # O(1)
    rows = metrics.task_records(sl, plan_path)  # O(M + B)
    agents = metrics.agent_records(sl)  # O(M + B)
    co = metrics.coordinator_record(sl, agents=agents)  # O(B) the run alone; co["session"] the whole session
    proj, note = load_projection(plan_path, sl)  # O(n*(n + e))
    ptasks = (proj or {}).get("tasks") or {}  # O(1)
    mins = lambda r: (r["duration_s"] or 0) / 60.0  # noqa: E731 | O(1)
    done = [r["done_s"] for r in rows if r["done_s"] is not None]  # O(n)
    wall = round(max(done) / 60.0, 3) if done else None  # t0 is the first agent launch | O(n)
    agents_usd = sum(r["cost_usd"] for r in rows)  # O(n)
    rework_usd = sum(r["rework_cost"] or 0 for r in rows)  # O(n)
    coord_usd = co["cost_usd"] if co else None  # O(1)
    mix: dict[str, dict[str, Any]] = {}  # O(1)
    for r in rows:  # O(n)
        m = mix.setdefault(r["model"] or "unknown", {"tasks": 0, "cost_usd": 0.0})  # O(1)
        m["tasks"] += 1  # O(1)
        m["cost_usd"] += r["cost_usd"] + (r["rework_cost"] or 0)  # O(1)
    import finish  # O(1)
    tests, newer, _ = finish.test_result(sl / "progress.md")  # O(R*w)
    tests_from = "progress.md" if tests is not None else None  # O(1)
    if tests is None:  # O(1)
        tests = _read_json(sl / "test-summary.json")  # O(file)
        tests_from = "test-summary.json" if tests is not None else None  # O(1)
    incidents = finish.open_incidents(sl / "incidents.jsonl", finish.load_run_summaries(sl))  # O(I*S*F) same filter as the packet
    ftp = [r["first_time_pass"] for r in rows if r["first_time_pass"] is not None]  # O(n)
    per: list[dict[str, Any]] = []  # O(n)
    for r in rows:  # O(n)
        p = (ptasks.get(r["task"]) or {}).get("pred_min")  # O(1)
        pc = (ptasks.get(r["task"]) or {}).get("cost_usd")  # O(1)
        usd = r["cost_usd"] + (r["rework_cost"] or 0)  # O(1)
        per.append({"task": r["task"], "model": r["model"], "pred_min": p, "actual_min": round(mins(r), 3),
                    "delta": delta(p, mins(r)), "cost_usd": round(usd, 6), "pred_cost": pc, "cost_delta": delta(pc, usd),
                    "first_time_pass": r["first_time_pass"]})  # O(1)
    per.sort(key=lambda x: (x["delta"]["abs"] is None, -abs(x["delta"]["abs"] or 0.0), x["task"]))  # biggest misses first | O(n log n)
    covered = [r for r in rows if (ptasks.get(r["task"]) or {}).get("pred_min") is not None]  # only forecast tasks compare (#1383) | O(n)
    k, n = len(covered), len(rows)  # O(1)
    full = k == n  # O(1)
    if 0 < k < n:  # O(1)
        note += f"; partial forecast: {k} of {n} tasks (only those compared; wall-clock and agents not compared)"  # O(1)
    sel = covered or rows  # O(1)
    costs = [ptasks[r["task"]].get("cost_usd") for r in covered]  # O(n)
    pmin = round(sum(ptasks[r["task"]]["pred_min"] for r in covered), 3) if covered else None  # O(n)
    if covered and None not in costs:  # O(n)
        pcost = round(sum(costs), 6)  # O(n)
    else:  # O(1)
        pcost = (proj or {}).get("cost_usd") if full else None  # O(1)
    return {
        "projection_note": note,
        "coverage": {"covered": k, "tasks": n},
        "headline": {
            "wall_min": {"projected": (proj or {}).get("wall_min") if full else None, "actual": wall},
            "cost_usd_agents": {"projected": pcost, "actual": round(sum(r["cost_usd"] + (r["rework_cost"] or 0) for r in sel), 6)},  # O(n)
            "task_min": {"projected": pmin, "actual": round(sum(mins(r) for r in sel), 3)},  # O(n)
            "agents": {"projected": (proj or {}).get("agents") if full else None, "actual": len(agents)},
        },
        "cost_split": {"agents_usd": round(agents_usd, 6), "rework_usd": round(rework_usd, 6), "coordinator_usd": coord_usd,
                       "coordinator_session_usd": co["session"]["cost_usd"] if co else None,
                       "coordinator": {**{k: co[k] for k in ("turns", "context_median", "context_peak")},
                                       **{k: co.get(k, 0) for k in ("compactions", "pre_tokens")}} if co else None,
                       "total_usd": round(agents_usd + rework_usd + (coord_usd or 0.0), 6)},
        "concurrency": {"peak": peak_concurrency(rows), "projected_peak": (proj or {}).get("peak_width")},
        "critical_path": {"actual": [r["task"] for r in rows if r.get("on_critical_path")],
                          "projected": (proj or {}).get("critical_path"), "projected_min": (proj or {}).get("critical_path_min")},
        "model_mix": mix, "coordinator_cost_by_model": (co or {}).get("cost_by_model"),
        "quality": {"tests": tests, "tests_newer": newer, "tests_from": tests_from, "first_time_pass": sum(1 for x in ftp if x), "first_time_n": len(ftp),
                    "rework_dispatches": sum(r["rework_dispatches"] for r in rows), "open_incidents": len(incidents)},
        "tasks": per,
    }  # O(1)


def _num(v: float | None, fmt: str) -> str:  # O(1)
    return "n/a" if v is None else format(v, fmt)  # O(1)


def _delta(d: dict[str, Any], unit: str = "", fmt: str = "+.1f") -> str:  # O(1)
    if d["abs"] is None:  # O(1)
        return "n/a"  # O(1)
    return f"{format(d['abs'], fmt)}{unit} ({format(d['pct'], '+.0f') + '%' if d['pct'] is not None else 'n/a'})"  # O(1)


def _partial(c: dict[str, Any]) -> tuple[int, int] | None:  # (k, n) when the forecast covers only some tasks; old saved reports lack coverage | O(1)
    cov = c.get("coverage") or {}  # O(1)
    k, n = cov.get("covered", 0), cov.get("tasks", 0)  # O(1)
    part: tuple[int, int] = (k, n)  # O(1)
    return part if 0 < k < n else None  # O(1)


def _cost_miss(c: dict[str, Any]) -> dict[str, Any] | None:  # the task with the largest cost difference | O(n)
    rows = [t for t in c["tasks"] if (t.get("cost_delta") or {}).get("abs") is not None]  # O(n)
    return max(rows, key=lambda t: abs(t["cost_delta"]["abs"])) if rows else None  # O(n)


def _usd_diff(v: float) -> str:  # O(1)
    return f"{'-' if v < 0 else '+'}${abs(v):.2f}"  # O(1)


def takeaway(c: dict[str, Any]) -> str:  # O(n)
    h = c["headline"]  # O(1)
    parts: list[str] = []  # O(1)
    part = _partial(c)  # O(1)
    if part:  # O(1)
        parts.append(f"partial forecast {part[0]} of {part[1]}")  # O(1)
    w = delta(h["wall_min"]["projected"], h["wall_min"]["actual"])["pct"]  # O(1)
    k = delta(h["cost_usd_agents"]["projected"], h["cost_usd_agents"]["actual"])["pct"]  # O(1)
    if w is not None:  # O(1)
        parts.append(f"ran {abs(w):.0f}% {'faster' if w < 0 else 'slower'} than projected" if round(w) else "ran on projection")  # O(1)
    if k is not None:  # O(1)
        parts.append(f"cost {abs(k):.0f}% {'under' if k < 0 else 'over'}" if round(k) else "cost on projection")  # O(1)
    miss = next((t for t in c["tasks"] if t["delta"]["abs"] is not None), None)  # O(n)
    if miss:  # O(1)
        parts.append(f"biggest miss {miss['task']}")  # O(1)
    cm = _cost_miss(c)  # O(n)
    if cm:  # O(1)
        parts.append(f"biggest cost miss {cm['task']} ({_usd_diff(cm['cost_delta']['abs'])})")  # O(1)
    return "; ".join(parts) if parts else "no projection to compare against"  # O(1)


def render(c: dict[str, Any]) -> str:  # O(n)
    h, cs, q = c["headline"], c["cost_split"], c["quality"]  # O(1)
    out = ["# superlite build report", "", c["projection_note"], "",  # O(1)
           f"{'':24}{'Projected':>10}{'Actual':>10}  Delta"]  # O(1)
    for label, key, fmt, unit in (("wall-clock (min)", "wall_min", ".1f", ""), ("agent cost (USD, +rework)", "cost_usd_agents", ".2f", ""),
                                  ("task-minutes", "task_min", ".1f", ""), ("agents", "agents", "d", "")):  # O(1)
        v = h[key]  # O(1)
        out.append(f"{label:24}{_num(v['projected'], fmt):>10}{_num(v['actual'], fmt):>10}  "
                   + _delta(delta(v["projected"], v["actual"]), unit, "+.2f" if key == "cost_usd_agents" else "+.1f" if fmt != "d" else "+d"))  # O(1)
    co, sess = cs.get("coordinator"), cs.get("coordinator_session_usd")  # absent in reports written before the run split (#112) | O(1)
    co_txt = (f" ({co['turns']} turns, context median {co['context_median'] / 1000:.1f}k, peak {co['context_peak'] / 1000:.1f}k{compactions_text(co)}"
              + (f"; session ${sess:.2f})" if sess is not None else ")")) if co else ""  # O(1)
    per_task = (f", coordinator per task ${cs['coordinator_usd'] / len(c['tasks']):.2f} (target ${COORDINATOR_TARGET_USD:.2f})"
                if cs["coordinator_usd"] is not None and c["tasks"] else "")  # #112: omitted without tasks or a coordinator | O(1)
    out.append(f"cost split: agents ${cs['agents_usd']:.2f}, rework ${cs['rework_usd']:.2f}, coordinator "
               f"{'n/a' if cs['coordinator_usd'] is None else '$%.2f' % cs['coordinator_usd']}{co_txt}{per_task}, total ${cs['total_usd']:.2f}")  # O(1)
    cp = c["critical_path"]  # O(1)
    out.append(f"concurrency: peak {c['concurrency']['peak']} at once (projected {_num(c['concurrency']['projected_peak'], 'd')}); "
               f"critical path actual {' '.join(cp['actual']) or 'n/a'}; projected {' > '.join(cp['projected'] or []) or 'n/a'}"
               + (f" ({cp['projected_min']:.1f} min)" if cp["projected_min"] is not None else ""))  # O(1)
    out.append("model mix: " + (", ".join(f"{m} {v['tasks']} tasks ${v['cost_usd']:.2f}" for m, v in sorted(c["model_mix"].items())) or "n/a")
               + "".join(f", coordinator {m} ${v:.2f}" for m, v in (c["coordinator_cost_by_model"] or {}).items()))  # O(1)
    tline = _tests_text(q, "tests n/a (no test-summary.json)")  # O(1)
    out.append(f"quality: {tline}; first-time pass "
               + (f"{q['first_time_pass']}/{q['first_time_n']} ({100 * q['first_time_pass'] // q['first_time_n']}%)" if q["first_time_n"] else "n/a")
               + f"; rework dispatches {q['rework_dispatches']}; open incidents {q['open_incidents']}")  # O(1)
    out += ["", f"{'task':6}{'model':8}{'pred':>7}{'actual':>8}  {'delta':14}{'cost':>8}"]  # O(1)
    for r in c["tasks"][:TOP_MISSES]:  # O(1)
        out.append(f"{r['task']:6}{(r['model'] or '?'):8}{_num(r['pred_min'], '.1f'):>7}{r['actual_min']:>8.1f}  "
                   f"{_delta(r['delta']):14}{'$%.3f' % r['cost_usd']:>8}" + ("  first-time miss" if r["first_time_pass"] is False else ""))  # O(1)
    if len(c["tasks"]) > TOP_MISSES:  # O(1)
        out.append(f"(+{len(c['tasks']) - TOP_MISSES} smaller misses; `sl report --json` lists all)")  # O(1)
    out += ["", "takeaway: " + takeaway(c)]  # O(1)
    return "\n".join(out) + "\n"  # O(n)


def _tests_text(q: dict[str, Any], none: str) -> str:  # O(1) the tests phrase of render and summary; old saved reports lack tests_newer and tests_from
    t = q["tests"]  # O(1)
    if not isinstance(t, dict):  # O(1)
        return none  # O(1)
    s = f"tests {t.get('passed', '?')} passed, {t.get('failed', '?')} failed"  # O(1)
    n = q.get("tests_newer")  # O(1)
    if n:  # O(1)
        return s + f" (last full run; newer {n.get('mode', '?')} run: {n.get('passed', '?')} passed, {n.get('failed', '?')} failed)"  # O(1)
    if q.get("tests_from") == "progress.md" and t.get("mode") != "full":  # O(1)
        return s + f" ({t.get('mode', '?')} run; no full run)"  # O(1)
    return s  # O(1)


def summary(c: dict[str, Any], path: str) -> str:  # O(n)
    """At most 10 lines: headline, tests and first-time pass, the biggest miss, the takeaway and the path of the full report."""
    h, q = c["headline"], c["quality"]  # O(1)
    out = ["build report (projected -> actual)"]  # O(1)
    for label, key, fmt, d in (("wall-clock min", "wall_min", ".1f", "+.1f"), ("agent cost USD", "cost_usd_agents", ".2f", "+.2f"),
                               ("agents", "agents", "d", "+d")):  # O(1)
        v = h[key]  # O(1)
        out.append(f"  {label:15}{_num(v['projected'], fmt):>7} -> {_num(v['actual'], fmt):>7}  {_delta(delta(v['projected'], v['actual']), '', d)}")  # O(1)
    out.append("  " + _tests_text(q, "tests n/a"))  # O(1)
    out[-1] += ("; first-time pass " + (f"{q['first_time_pass']}/{q['first_time_n']}" if q["first_time_n"] else "n/a")
                + f"; rework {q['rework_dispatches']}; open incidents {q['open_incidents']}")  # O(1)
    miss = next((r for r in c["tasks"] if r["delta"]["abs"] is not None), None)  # O(n)
    if miss:  # O(1)
        out.append(f"  biggest miss {miss['task']}: predicted {_num(miss['pred_min'], '.1f')} actual {miss['actual_min']:.1f} min {_delta(miss['delta'])}")  # O(1)
    cm = _cost_miss(c)  # O(n)
    if cm:  # O(1)
        pct = cm["cost_delta"]["pct"]  # O(1)
        out.append(f"  biggest cost miss {cm['task']}: predicted ${cm['pred_cost']:.2f} actual ${cm['cost_usd']:.2f} "
                   f"({_usd_diff(cm['cost_delta']['abs'])}, {'n/a' if pct is None else format(pct, '+.0f') + '%'})")  # O(1)
    part = _partial(c)  # O(1)
    if part:  # O(1)
        out.append(f"  partial forecast: {part[0]} of {part[1]} tasks; wall-clock and agents not compared")  # O(1)
    out += ["  takeaway: " + takeaway(c), f"Full report: {path}"]  # O(1)
    return "\n".join(out) + "\n"  # O(1)


def stored_paths(plan_path: str | Path) -> tuple[Path, Path]:  # O(1)
    """`<plan dir>/<plan basename>.build-report.md` and `.build-report.json`: one pair per build, next to the archived plan.
    Not `<plan>.report.md`: a plan task may own that name."""
    p = Path(plan_path)  # O(1)
    return p.with_name(p.stem + ".build-report.md"), p.with_name(p.stem + ".build-report.json")  # O(1)


def legacy_paths(plan_path: str | Path) -> tuple[Path, Path]:  # O(1)
    """The pair older builds wrote: `<plan basename>.report.md` and `.report.json`."""
    p = Path(plan_path)  # O(1)
    return p.with_name(p.stem + ".report.md"), p.with_name(p.stem + ".report.json")  # O(1)


def write_report(plan_path: str | Path, sl_dir: str | Path) -> tuple[dict[str, Any], Path]:  # O(M + B + n*(n + e))
    """Collect and write the full report and its json next to the plan, plus a copy of the latest as `<dir>/report.md`
    and `report.json`; return (data, per-plan report.md path)."""
    c = collect(plan_path, sl_dir)  # O(M + B + n*(n + e))
    md, js = stored_paths(plan_path)  # O(1)
    text, data = render(c).encode("utf-8"), json.dumps(c, indent=1).encode("utf-8")  # O(n)
    for m, j in ((md, js), (Path(sl_dir) / "report.md", Path(sl_dir) / "report.json")):  # O(1) iterations
        m.parent.mkdir(parents=True, exist_ok=True)  # O(1)
        m.write_bytes(text)  # O(n)
        j.write_bytes(data)  # O(n)
    return c, md  # O(1)


def list_reports(plans_dir: str | Path, archive: str | Path | None = None) -> str:  # O(R log R)
    """Stored reports under plans_dir, newest first: plan name, date, wall-clock and cost deltas."""
    seen: dict[str, Path] = {}  # name -> json, the new name wins | O(1)
    for pat, suf in (("*.build-report.json", ".build-report.json"), ("*.report.json", ".report.json")):  # O(1) iterations
        for f in Path(plans_dir).glob(pat):  # O(R)
            seen.setdefault(f.name[:-len(suf)], f)  # O(1)
    found = sorted(seen.items(), key=lambda kv: -kv[1].stat().st_mtime)  # O(R log R)
    out = []  # O(1)
    for name, f in found:  # O(R)
        c = _read_json(f) or {}  # O(file)
        h = c.get("headline") or {}  # O(1)
        w, k = (h.get(x) or {} for x in ("wall_min", "cost_usd_agents"))  # O(1)
        out.append(f"{name}  {datetime.fromtimestamp(f.stat().st_mtime):%Y-%m-%d}  "
                   f"time {_delta(delta(w.get('projected'), w.get('actual')), '', '+.1f')}  "
                   f"cost {_delta(delta(k.get('projected'), k.get('actual')), '', '+.2f')}")  # O(1)
    out = out or [f"no stored reports in {plans_dir}"]  # O(1)
    arch = run_archive.runs(Path(archive)) if archive else []  # O(R)
    if arch:  # O(1)
        out.append(f"archived runs in {archive}:")  # O(1)
    for r in arch:  # O(R)
        js = r["dir"] / "build-report.json"  # O(1)
        c = _read_json(js) if js.is_file() else None  # O(file)
        stem = Path(str(r["plan"])).stem if r.get("plan") else "-"  # O(1)
        head = f"  {r['id']}  {stem}  {r.get('batch') or '-'}  "  # O(1)
        if c is None:  # O(1)
            out.append(head + "no build report")  # O(1)
            continue  # O(1)
        h = c.get("headline") or {}  # O(1)
        w, k = (h.get(x) or {} for x in ("wall_min", "cost_usd_agents"))  # O(1)
        out.append(head + f"time {_delta(delta(w.get('projected'), w.get('actual')), '', '+.1f')}  "
                   f"cost {_delta(delta(k.get('projected'), k.get('actual')), '', '+.2f')}")  # O(1)
    return "\n".join(out) + "\n"  # O(R)


def show_report(name: str, plans_dir: str | Path, full: bool = False, archive: str | Path | None = None) -> str:  # O(file)
    """A stored build's summary (or its full file); NAME is a plan name or basename, with or without extension."""
    stem = Path(name).name
    for suf in (".md", ".json", ".build-report", ".report"):  # O(1)
        stem = stem[:-len(suf)] if stem.endswith(suf) else stem  # O(1)
    for paths in (stored_paths, legacy_paths):  # the new pair first | O(1) iterations
        md, js = paths(Path(plans_dir) / (stem + ".md"))  # O(1)
        if md.is_file() and js.is_file():  # O(1)
            break  # O(1)
    if (not md.is_file() or not js.is_file()) and archive:  # O(1)
        rs = run_archive.runs(Path(archive))  # O(R)
        hit = next((r for r in rs if r["id"] == Path(name).name), None) or next(
            (r for r in rs if r.get("plan") and Path(str(r["plan"])).stem == stem
             and (r["dir"] / "build-report.json").is_file()), None)  # O(R)
        if hit:  # O(1)
            md, js = hit["dir"] / "build-report.md", hit["dir"] / "build-report.json"  # O(1)
            if not md.is_file() or not js.is_file():  # O(1)
                names = ", ".join(sorted(p.name for p in hit["dir"].iterdir()))  # O(F log F)
                return f"report: archived run {hit['id']} has no build report; files in {hit['dir']}: {names}\n"  # O(F)
    if not md.is_file() or not js.is_file():  # O(1)
        return f"report: no stored report for {stem} in {plans_dir}" + chr(10)  # O(1)
    data: Any = _read_json(js)  # O(file)
    text: str = md.read_bytes().decode("utf-8") if full else summary(data, md.as_posix())  # O(file)
    return text  # O(file)


def report_text(plan_path: str | Path, sl_dir: str | Path) -> str:  # O(M + B + n*(n + e))
    """The summary block (what finish prints); the full report is saved next to it."""
    c, md = write_report(plan_path, sl_dir)  # O(M + B + n*(n + e))
    return summary(c, md.as_posix())  # O(n)


def _latest(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:  # O(n)
    last, order = {}, []  # O(1)
    for r in rows:  # O(n)
        if r.get("row") != "batch":  # O(1)
            continue  # O(1)
        b = r.get("batch")  # O(1)
        if b not in last:  # O(1)
            order.append(b)  # O(1)
        last[b] = r  # O(1)
    return [last[b] for b in order]  # O(n)


def batches_json(rows: list[dict[str, Any]]) -> dict[str, Any]:  # O(n)
    bs = _latest(rows)  # O(n)
    ms = [r for r in rows if r.get("row") == "main"]  # O(n)
    lead = sum((r.get("lead") or {}).get("cost_usd", 0) or 0 for r in bs)  # O(n)
    measured = [r for r in bs if not scoreboard.workers_unmeasured(r)]  # O(n)
    wk = sum((r.get("workers_total") or {}).get("cost_usd", 0) or 0 for r in measured)  # O(n)
    lead_m = sum((r.get("lead") or {}).get("cost_usd", 0) or 0 for r in measured)  # O(n)
    main = sum(r.get("cost_usd", 0) or 0 for r in ms)  # O(n)
    share = round(lead_m / (lead_m + wk), 4) if lead_m + wk else 0.0  # O(1)
    return {"batches": bs, "main": ms, "total": {"batches": len(bs), "lead_usd": round(lead, 6), "workers_usd": round(wk, 6),
                                                 "lead_share": share, "main_usd": round(main, 6), "rounds": len(ms),
                                                 "unmeasured": len(bs) - len(measured)}}  # O(1)


def _kinds(kinds: dict[str, Any] | None, top: int = 4) -> str:  # O(k log k)
    ks = sorted((kinds or {}).items(), key=lambda kv: -((kv[1] or {}).get("cost_usd", 0) or 0))[:top]  # O(k log k)
    return ", ".join(f"{k} ${(v or {}).get('cost_usd', 0) or 0:.2f}" for k, v in ks)  # O(1)


def compactions_text(d: dict[str, Any]) -> str:  # ", N compaction(s), largest X.Xk tokens" (#844), empty without a compaction | O(1)
    n = (d or {}).get("compactions")  # O(1)
    if not n:  # O(1)
        return ""  # O(1)
    return f", {n} compaction{'' if n == 1 else 's'}, largest {(d.get('pre_tokens') or 0) / 1000:.1f}k tokens"  # O(1)


def batches_text(rows: list[dict[str, Any]]) -> str:  # O(n log n)
    j = batches_json(rows)  # O(n)
    if not j["batches"] and not j["main"]:  # O(1)
        return "report: no batch rows\n"  # O(1)
    out = []  # O(1)
    for r in j["batches"]:  # O(n)
        ld, g, wt = r.get("lead") or {}, r.get("grade") or {}, r.get("workers_total") or {}  # O(1)
        ws = ", ".join(f"{k} {(v or {}).get('n', 0)} ${(v or {}).get('cost_usd', 0) or 0:.2f}"
                       for k, v in (r.get("workers") or {}).items())  # O(w)
        line = (f"{r.get('batch')} {r.get('end') or '?'} grade {g.get('letter') or '?'} ({g.get('points', 0)}) | "
                f"lead ${ld.get('cost_usd', 0) or 0:.2f} {ld.get('turns', 0) or 0} turns{compactions_text(ld)}, "
                f"wall {(ld.get('wall_s', 0) or 0) / 60:.1f} min, waits {(ld.get('blocked_wait_s', 0) or 0) / 60:.1f} min | "
                + ("workers unmeasured" if scoreboard.workers_unmeasured(r) else f"workers ${wt.get('cost_usd', 0) or 0:.2f}")
                + (f" ({ws})" if ws else ""))  # O(1)
        k = _kinds(ld.get("kinds"))  # O(k log k)
        tail = (f" | config {r['config']}" if r.get("config") else "") + (
            f" | experiment {r['experiment']} arm {r.get('arm') or '?'}" if r.get("experiment") else "")  # O(1)
        ls = r.get("leads") or []  # O(1)
        if len(ls) >= 2:  # O(1)
            line += " | leads: " + ", ".join(f"{x.get('phase')} {x.get('model')} ${x.get('cost_usd', 0) or 0:.2f} "
                                             f"{(x.get('wall_s', 0) or 0) / 60:.1f} min" for x in ls)  # O(l)
        out.append(line + (f" | lead by kind: {k}" if k else "") + tail)  # O(1)
    t = j["total"]  # O(1)
    out.append(f"total: {t['batches']} batches, lead ${t['lead_usd']:.2f} ({t['lead_share'] * 100:.0f}% of lead + workers), "
               f"workers ${t['workers_usd']:.2f}" + (f", {t['unmeasured']} unmeasured" if t["unmeasured"] else "")
               + f"; main ${t['main_usd']:.2f} over {t['rounds']} rounds")  # O(1)
    for r in j["main"]:  # O(n)
        k = _kinds(r.get("kinds"))  # O(k log k)
        out.append(f"main {','.join(map(str, r.get('round') or []))}: ${r.get('cost_usd', 0) or 0:.2f}, "
                   f"{r.get('turns', 0) or 0} turns{compactions_text(r)}" + (f" ({k})" if k else ""))  # O(1)
    return "\n".join(out) + "\n"  # O(n)


TOKENS = ("input", "cache_read", "cache_write", "output", "thinking")  # O(1)


def quality_of(row: dict[str, Any]) -> float | None:  # O(1)
    """Quality 0..100 of a batch row: its `quality` key, else 100 - 10 x grade points (an assumption), else None."""
    q = row.get("quality")  # O(1)
    if isinstance(q, (int, float)) and not isinstance(q, bool):  # O(1)
        return float(q)  # O(1)
    p = (row.get("grade") or {}).get("points")  # O(1)
    if isinstance(p, (int, float)) and not isinstance(p, bool):  # O(1)
        return float(min(100.0, max(0.0, 100.0 - 10.0 * p)))  # O(1)
    return None  # O(1)


def _mean(xs: Sequence[float]) -> float:  # O(n)
    return sum(xs) / len(xs) if xs else 0.0  # O(n)


def bootstrap_diff(a: Sequence[float], b: Sequence[float], seed: int | str, n: int = 2000) -> tuple[float, float, float]:  # O(n * (len(a) + len(b)))
    """(mean(b) - mean(a), lo, hi): a 95% percentile interval from n resamples of both lists."""
    if not a or not b:  # O(1)
        return (0.0, 0.0, 0.0)  # O(1)
    rng = random.Random(seed)  # O(1)
    ds = sorted(_mean(rng.choices(b, k=len(b))) - _mean(rng.choices(a, k=len(a))) for _ in range(n))  # O(n * (len(a) + len(b)))
    return (_mean(b) - _mean(a), ds[int(0.025 * n)], ds[max(0, int(0.975 * n) - 1)])  # O(1)


def _row_cost(r: dict[str, Any]) -> float | None:  # O(1) None: unmeasured worker cost
    if scoreboard.workers_unmeasured(r):  # O(1)
        return None  # O(1)
    return float((r.get("lead") or {}).get("cost_usd", 0) or 0) + float((r.get("workers_total") or {}).get("cost_usd", 0) or 0)  # O(1)


def _row_tokens(r: dict[str, Any]) -> dict[str, Any]:  # O(1)
    lt, wt = (r.get("lead") or {}).get("tokens") or {}, (r.get("workers_total") or {}).get("tokens") or {}  # O(1)
    return {k: (lt.get(k, 0) or 0) + (wt.get(k, 0) or 0) for k in TOKENS}  # O(1)


def _arm_stats(rs: list[dict[str, Any]]) -> dict[str, Any]:  # O(n)
    qs = [q for q in (quality_of(r) for r in rs) if q is not None]  # O(n)
    letters = {}  # O(1)
    for r in rs:  # O(n)
        lt = (r.get("grade") or {}).get("letter")  # O(1)
        if lt:  # O(1)
            letters[lt] = letters.get(lt, 0) + 1  # O(1)
    costs = _arm_values(rs, "cost_usd")  # O(n)
    toks = [_row_tokens(r) for r in rs if not scoreboard.workers_unmeasured(r)]  # O(n)
    return {"n": len(rs), "cost_usd": _mean(costs) if costs else None, "n_cost": len(costs),
            "tokens": {k: _mean([t[k] for t in toks]) for k in TOKENS},
            "wall_min": _mean([float((r.get("lead") or {}).get("wall_s", 0) or 0) / 60 for r in rs]),
            "quality": _mean(qs) if qs else None, "n_quality": len(qs), "letters": letters}  # O(n)


def _arm_values(rs: list[dict[str, Any]], metric: str) -> list[float]:  # O(n)
    if metric == "cost_usd":  # O(1)
        return [c for c in (_row_cost(r) for r in rs) if c is not None]  # O(n)
    if metric == "wall_min":  # O(1)
        return [float((r.get("lead") or {}).get("wall_s", 0) or 0) / 60 for r in rs]  # O(n)
    return [q for q in (quality_of(r) for r in rs) if q is not None]  # O(n)


def experiment_report(rows: list[dict[str, Any]], exp: dict[str, Any]) -> dict[str, Any]:  # O(arms * 3 * 2000 * n)
    """Per-arm means, bootstrap differences against the first arm and a verdict for one experiment."""
    arms, configs = list(exp["arms"]), exp.get("configs") or {}  # O(1)
    margin, need = float(exp.get("margin", 10.0)), int(exp.get("min_per_arm", 5))  # O(1)
    groups, excluded = {a: [] for a in arms}, []  # O(1)
    newest = {}  # O(1)
    for r in rows:  # O(n)
        if r.get("row") in ("batch", "replay"):  # O(1)
            newest[(r.get("batch"), r.get("arm"))] = r  # O(1)
    for r in newest.values():  # O(n)
        arm, cfg = r.get("arm"), r.get("config") or ""  # O(1)
        if r.get("experiment") != exp["id"] or arm not in groups or r.get("end") == "skipped":  # O(1)
            continue  # O(1)
        if cfg and not (cfg == arm or cfg.startswith(f"{arm}-") or cfg == configs.get(arm)):  # O(1)
            excluded.append({"batch": r.get("batch"), "arm": arm, "config": cfg})  # O(1)
            continue  # O(1)
        groups[arm].append(r)  # O(1)
    base = arms[0]  # O(1)
    stats = {a: _arm_stats(groups[a]) for a in arms}  # O(n)
    seed = int(hashlib.sha256(str(exp["id"]).encode()).hexdigest()[:8], 16)  # O(1)
    enough = all(stats[a]["n"] >= need for a in arms)  # O(arms)
    diffs, verdicts = {}, []  # O(1)
    for a in arms[1:]:  # O(arms)
        diffs[a] = {}  # O(1)
        for m in ("cost_usd", "wall_min", "quality"):  # O(1)
            x, y = _arm_values(groups[base], m), _arm_values(groups[a], m)  # O(n)
            if x and y:  # O(1)
                d, lo, hi = bootstrap_diff(x, y, seed)  # O(2000 * n)
                diffs[a][m] = {"diff": d, "lo": lo, "hi": hi}  # O(1)
            else:  # O(1)
                diffs[a][m] = None  # O(1)
    if not enough:  # O(1)
        counts = ", ".join(f"{a} {stats[a]['n']} of {need}" for a in arms)  # O(arms)
        verdict = f"not enough data: {counts} batches; no winner yet"  # O(1)
    else:  # O(1)
        for a in arms[1:]:  # O(arms)
            q, c = diffs[a]["quality"], diffs[a]["cost_usd"]  # O(1)
            if q is not None and not q["lo"] > -margin:  # O(1)
                verdicts.append(f"keep {base}: {a} quality may be worse by more than {margin:g} points")  # O(1)
            elif q is None:  # O(1)
                verdicts.append(f"no winner: {a} or {base} has no quality data")  # O(1)
            elif c is None:  # O(1)
                verdicts.append(f"no winner: {a} or {base} has no cost data")  # O(1)
            elif c["hi"] < 0:  # O(1)
                verdicts.append(f"{a}: cheaper by ${-c['diff']:.2f} per batch at no clear quality loss")  # O(1)
            elif c["lo"] > 0:  # O(1)
                verdicts.append(f"keep {base}: {a} costs ${c['diff']:.2f} more per batch")  # O(1)
            else:  # O(1)
                verdicts.append(f"no winner: {a} has no clear cost difference to {base}")  # O(1)
        verdict = "; ".join(verdicts)  # O(arms)
    return {"experiment": exp["id"], "baseline": base, "enough": enough, "verdict": verdict,
            "arms": stats, "diffs": diffs, "excluded": excluded}  # O(1)


def _ci(d: dict[str, Any] | None, fmt: str) -> str:  # O(1)
    return "n/a" if d is None else f"{d['diff']:{fmt}} [{d['lo']:{fmt}}, {d['hi']:{fmt}}]"  # O(1)


def experiment_text(rep: dict[str, Any]) -> str:  # O(arms)
    out = [f"experiment {rep['experiment']} (baseline {rep['baseline']})"]  # O(1)
    for a, s in rep["arms"].items():  # O(arms)
        q = f"{s['quality']:.1f}" if s["quality"] is not None else "n/a"  # O(1)
        ls = " ".join(f"{k}{v}" for k, v in sorted(s["letters"].items())) or "none"  # O(1)
        cost = "cost n/a" if s["cost_usd"] is None else f"${s['cost_usd']:.2f} per batch"  # O(1)
        k = s["n"] - s["n_cost"]  # O(1)
        cost += f" ({k} unmeasured)" if k > 0 else ""  # O(1)
        out.append(f"{a}: {s['n']} batches, {cost}, {s['wall_min']:.1f} min, quality {q}, grades {ls}")  # O(1)
    for a, d in rep["diffs"].items():  # O(arms)
        out.append(f"{a} vs {rep['baseline']}: cost {_ci(d['cost_usd'], '+.2f')} $, wall {_ci(d['wall_min'], '+.1f')} min, "
                   f"quality {_ci(d['quality'], '+.1f')}")  # O(1)
        q = d["quality"]  # O(1)
        if q is not None and abs(q["diff"]) < 3:  # O(1)
            out.append(f"{a}: quality differs by under 3 points: noise")  # O(1)
    if rep["excluded"]:  # O(1)
        out.append("excluded (config does not match the arm): " + ", ".join(
            f"{e['batch']} ({e['arm']}, {e['config']})" for e in rep["excluded"]))  # O(e)
    out.append("quality = 100 - 10 x grade points (assumption)")  # O(1)
    out.append(f"verdict: {rep['verdict']}")  # O(1)
    return "\n".join(out) + "\n"  # O(arms)


def main(argv: list[str] | None = None) -> int:  # O(M + B + n*(n + e))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])  # O(1)
    ap.add_argument("--plan", help="the plan of the build to report on")  # O(1)
    ap.add_argument("--dir", default=None, help="the .superlite folder itself (default: the state folder)")  # O(1)
    ap.add_argument("--full", action="store_true", help="print the full report instead of the summary")  # O(1)
    ap.add_argument("--json", action="store_true")  # O(1)
    ap.add_argument("--list", action="store_true", help="list the stored reports, newest first")  # O(1)
    ap.add_argument("--show", metavar="NAME", help="print a stored build's summary (with --full: its file)")  # O(1)
    ap.add_argument("--plans", default=None,
                    help="where the plans and their stored reports are (default: docs/superpowers/plans when it exists, else docs/plans)")  # O(1)
    ap.add_argument("--batches", action="store_true", help="print the batch cost and quality rows")  # O(1)
    ap.add_argument("--root", help="the project root holding .superlite/batch-costs.jsonl and .superlite/runs (default: the main checkout)")  # O(1)
    a = ap.parse_args(argv)  # O(1)
    import state  # O(1)
    a.dir = a.dir or str(state.default_dir())  # O(d)
    if isinstance(sys.stdout, io.TextIOWrapper):  # O(1)
        sys.stdout.reconfigure(encoding="utf-8")  # O(1)
    if a.batches:  # O(1)
        import backlog_state  # O(1)
        import batch_cost  # O(1)
        rows = batch_cost.read_rows(a.root or backlog_state.main_root(state.default_root().resolve()))  # O(file)
        sys.stdout.write(json.dumps(batches_json(rows), indent=1) + "\n" if a.json else batches_text(rows))  # O(n)
        return 0  # O(1)
    if a.list or a.show:  # O(1)
        a.plans = a.plans or str(run_archive.plans_dir(state.default_root()))  # O(d)
        archive = run_archive.archive_dir(Path(a.root or state.default_root().resolve()) / ".superlite")  # O(1)
        sys.stdout.write(list_reports(a.plans, archive) if a.list else show_report(a.show, a.plans, a.full, archive))  # O(file)
        return 0  # O(1)
    if not a.plan:  # O(1)
        ap.error("--plan is required (or --list / --show NAME)")  # O(1)
    if not (Path(a.dir) / "metrics.jsonl").is_file():  # O(1)
        print(f"report: no metrics.jsonl in {a.dir} (--dir is the .superlite folder itself)", file=sys.stderr)  # O(1)
        return 2  # O(1)
    c, md = write_report(a.plan, a.dir)  # O(M + B)
    sys.stdout.write(json.dumps(c, indent=1) + "\n" if a.json else render(c) if a.full else summary(c, md.as_posix()))  # O(n)
    return 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
