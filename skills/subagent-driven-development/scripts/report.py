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
from __future__ import annotations
import argparse
import hashlib
import json
import random
import io
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import metrics  # noqa: E402
import plan_tools as pt  # noqa: E402
import predict  # noqa: E402
import run_archive  # noqa: E402
import scoreboard  # noqa: E402
from budget import COORDINATOR_TARGET_USD  # noqa: E402

PROJECTION = "projection.json"
TOP_MISSES = 5


def _sha(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def build_projection(plan_path: str | Path | None) -> dict[str, Any]:
    """The forecast: per-task minutes and cost, run totals, wall-clock (CPM build minutes) and the critical path."""
    plan = pt.Plan.load(str(plan_path))
    rep = pt.schedule_report(plan, pt.build_parser().parse_args(["schedule", "--plan", "x"]))
    pred = predict.predict_plan(plan, predict.load_models(), predict.load_coef())
    times = rep["times"]
    tasks = {t: {"pred_min": round(times[t], 3), "model": (pred["tasks"].get(t) or {}).get("model"),
                 "cost_usd": ((pred["tasks"].get(t) or {}).get("cost") or {}).get("total")} for t in times}
    return {"v": 1, "saved": datetime.now().isoformat(timespec="seconds"), "plan_sha": _sha(str(plan_path)),
            "wall_min": round(rep["build_min"], 3), "critical_path": list(rep["critical_path"]),
            "critical_path_min": round(rep["critical_path_min"], 3), "peak_width": rep["peak_width"],
            "sum_task_min": round(sum(times.values()), 3), "cost_usd": pred["totals"]["cost_usd"]["total"],
            "agents": len(times), "tasks": tasks}


def save_projection(plan_path: str | Path, sl_dir: str | Path, force: bool = False) -> Path | None:
    """Write `.superlite/projection.json` once (the first successful stable lint); later calls keep the forecast."""
    out = Path(sl_dir) / PROJECTION
    if out.is_file() and not force:
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(build_projection(plan_path), indent=1), encoding="utf-8")
    return out


def load_projection(plan_path: str | Path | None, sl_dir: str | Path) -> tuple[dict[str, Any] | None, str]:
    """(projection, note). The saved forecast first; else recomputed from the plan now, with a note."""
    p = Path(sl_dir) / PROJECTION
    try:
        saved = json.loads(p.read_text(encoding="utf-8"))
        note = "projection: fixed forecast saved at lint " + str(saved.get("saved", ""))
        if plan_path and Path(plan_path).is_file() and saved.get("plan_sha") not in (None, _sha(plan_path)):
            note += " (plan edited since)"
        return saved, note
    except (OSError, ValueError):
        pass
    try:
        return build_projection(plan_path), "projection: no saved forecast, recomputed from the plan as it is now"
    except Exception as e:  # noqa: BLE001
        return None, f"projection: n/a ({e})"


def delta(proj: float | None, act: float | None) -> dict[str, Any]:
    """Absolute and percent difference actual - projected; None where the projection is missing or zero."""
    if proj is None or act is None:
        return {"abs": None, "pct": None}
    d = act - proj
    return {"abs": round(d, 4), "pct": round(100.0 * d / proj, 1) if proj else None}


def peak_concurrency(rows: list[dict[str, Any]]) -> int:
    ev: list[tuple[float, int]] = []
    for r in rows:
        if r["start_s"] is not None and r["done_s"] is not None:
            ev += [(r["start_s"], 1), (r["done_s"], -1)]
    cur = peak = 0
    for _, d in sorted(ev, key=lambda x: (x[0], x[1])):  # ends sort before starts at a tie
        cur += d
        peak = max(peak, cur)
    return peak


def _read_json(p: str | Path) -> dict[str, Any] | None:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def collect(plan_path: str | Path | None, sl_dir: str | Path) -> dict[str, Any]:
    sl = Path(sl_dir)
    rows = metrics.task_records(sl, plan_path)
    agents = metrics.agent_records(sl)
    co = metrics.coordinator_record(sl, agents=agents)  # the run alone; co["session"] the whole session
    proj, note = load_projection(plan_path, sl)
    ptasks = (proj or {}).get("tasks") or {}
    mins = lambda r: (r["duration_s"] or 0) / 60.0  # noqa: E731
    done = [r["done_s"] for r in rows if r["done_s"] is not None]
    wall = round(max(done) / 60.0, 3) if done else None  # t0 is the first agent launch
    agents_usd = sum(r["cost_usd"] for r in rows)
    rework_usd = sum(r["rework_cost"] or 0 for r in rows)
    coord_usd = co["cost_usd"] if co else None
    mix: dict[str, dict[str, Any]] = {}
    for r in rows:
        m = mix.setdefault(r["model"] or "unknown", {"tasks": 0, "cost_usd": 0.0})
        m["tasks"] += 1
        m["cost_usd"] += r["cost_usd"] + (r["rework_cost"] or 0)
    import finish
    tests, newer, _ = finish.test_result(sl / "progress.md")
    tests_from = "progress.md" if tests is not None else None
    if tests is None:
        tests = _read_json(sl / "test-summary.json")
        tests_from = "test-summary.json" if tests is not None else None
    incidents = finish.open_incidents(sl / "incidents.jsonl", finish.load_run_summaries(sl))  # same filter as the packet
    ftp = [r["first_time_pass"] for r in rows if r["first_time_pass"] is not None]
    per: list[dict[str, Any]] = []
    for r in rows:
        p = (ptasks.get(r["task"]) or {}).get("pred_min")
        pc = (ptasks.get(r["task"]) or {}).get("cost_usd")
        usd = r["cost_usd"] + (r["rework_cost"] or 0)
        per.append({"task": r["task"], "model": r["model"], "pred_min": p, "actual_min": round(mins(r), 3),
                    "delta": delta(p, mins(r)), "cost_usd": round(usd, 6), "pred_cost": pc, "cost_delta": delta(pc, usd),
                    "first_time_pass": r["first_time_pass"]})
    per.sort(key=lambda x: (x["delta"]["abs"] is None, -abs(x["delta"]["abs"] or 0.0), x["task"]))  # biggest misses first
    covered = [r for r in rows if (ptasks.get(r["task"]) or {}).get("pred_min") is not None]  # only forecast tasks compare (#1383)
    k, n = len(covered), len(rows)
    full = k == n
    if 0 < k < n:
        note += f"; partial forecast: {k} of {n} tasks (only those compared; wall-clock and agents not compared)"
    sel = covered or rows
    costs = [ptasks[r["task"]].get("cost_usd") for r in covered]
    pmin = round(sum(ptasks[r["task"]]["pred_min"] for r in covered), 3) if covered else None
    if covered and None not in costs:
        pcost = round(sum(costs), 6)
    else:
        pcost = (proj or {}).get("cost_usd") if full else None
    return {
        "projection_note": note,
        "coverage": {"covered": k, "tasks": n},
        "headline": {
            "wall_min": {"projected": (proj or {}).get("wall_min") if full else None, "actual": wall},
            "cost_usd_agents": {"projected": pcost, "actual": round(sum(r["cost_usd"] + (r["rework_cost"] or 0) for r in sel), 6)},
            "task_min": {"projected": pmin, "actual": round(sum(mins(r) for r in sel), 3)},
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
    }


def _num(v: float | None, fmt: str) -> str:
    return "n/a" if v is None else format(v, fmt)


def _delta(d: dict[str, Any], unit: str = "", fmt: str = "+.1f") -> str:
    if d["abs"] is None:
        return "n/a"
    return f"{format(d['abs'], fmt)}{unit} ({format(d['pct'], '+.0f') + '%' if d['pct'] is not None else 'n/a'})"


def _partial(c: dict[str, Any]) -> tuple[int, int] | None:  # (k, n) when the forecast covers only some tasks; old saved reports lack coverage
    cov = c.get("coverage") or {}
    k, n = cov.get("covered", 0), cov.get("tasks", 0)
    part: tuple[int, int] = (k, n)
    return part if 0 < k < n else None


def _cost_miss(c: dict[str, Any]) -> dict[str, Any] | None:  # the task with the largest cost difference
    rows = [t for t in c["tasks"] if (t.get("cost_delta") or {}).get("abs") is not None]
    return max(rows, key=lambda t: abs(t["cost_delta"]["abs"])) if rows else None


def _usd_diff(v: float) -> str:
    return f"{'-' if v < 0 else '+'}${abs(v):.2f}"


def takeaway(c: dict[str, Any]) -> str:
    h = c["headline"]
    parts: list[str] = []
    part = _partial(c)
    if part:
        parts.append(f"partial forecast {part[0]} of {part[1]}")
    w = delta(h["wall_min"]["projected"], h["wall_min"]["actual"])["pct"]
    k = delta(h["cost_usd_agents"]["projected"], h["cost_usd_agents"]["actual"])["pct"]
    if w is not None:
        parts.append(f"ran {abs(w):.0f}% {'faster' if w < 0 else 'slower'} than projected" if round(w) else "ran on projection")
    if k is not None:
        parts.append(f"cost {abs(k):.0f}% {'under' if k < 0 else 'over'}" if round(k) else "cost on projection")
    miss = next((t for t in c["tasks"] if t["delta"]["abs"] is not None), None)
    if miss:
        parts.append(f"biggest miss {miss['task']}")
    cm = _cost_miss(c)
    if cm:
        parts.append(f"biggest cost miss {cm['task']} ({_usd_diff(cm['cost_delta']['abs'])})")
    return "; ".join(parts) if parts else "no projection to compare against"


def render(c: dict[str, Any]) -> str:
    h, cs, q = c["headline"], c["cost_split"], c["quality"]
    out = ["# superlite build report", "", c["projection_note"], "",
           f"{'':24}{'Projected':>10}{'Actual':>10}  Delta"]
    for label, key, fmt, unit in (("wall-clock (min)", "wall_min", ".1f", ""), ("agent cost (USD, +rework)", "cost_usd_agents", ".2f", ""),
                                  ("task-minutes", "task_min", ".1f", ""), ("agents", "agents", "d", "")):
        v = h[key]
        out.append(f"{label:24}{_num(v['projected'], fmt):>10}{_num(v['actual'], fmt):>10}  "
                   + _delta(delta(v["projected"], v["actual"]), unit, "+.2f" if key == "cost_usd_agents" else "+.1f" if fmt != "d" else "+d"))
    co, sess = cs.get("coordinator"), cs.get("coordinator_session_usd")  # absent in reports written before the run split (#112)
    co_txt = (f" ({co['turns']} turns, context median {co['context_median'] / 1000:.1f}k, peak {co['context_peak'] / 1000:.1f}k{compactions_text(co)}"
              + (f"; session ${sess:.2f})" if sess is not None else ")")) if co else ""
    per_task = (f", coordinator per task ${cs['coordinator_usd'] / len(c['tasks']):.2f} (target ${COORDINATOR_TARGET_USD:.2f})"
                if cs["coordinator_usd"] is not None and c["tasks"] else "")  # #112: omitted without tasks or a coordinator
    out.append(f"cost split: agents ${cs['agents_usd']:.2f}, rework ${cs['rework_usd']:.2f}, coordinator "
               f"{'n/a' if cs['coordinator_usd'] is None else '$%.2f' % cs['coordinator_usd']}{co_txt}{per_task}, total ${cs['total_usd']:.2f}")
    cp = c["critical_path"]
    out.append(f"concurrency: peak {c['concurrency']['peak']} at once (projected {_num(c['concurrency']['projected_peak'], 'd')}); "
               f"critical path actual {' '.join(cp['actual']) or 'n/a'}; projected {' > '.join(cp['projected'] or []) or 'n/a'}"
               + (f" ({cp['projected_min']:.1f} min)" if cp["projected_min"] is not None else ""))
    out.append("model mix: " + (", ".join(f"{m} {v['tasks']} tasks ${v['cost_usd']:.2f}" for m, v in sorted(c["model_mix"].items())) or "n/a")
               + "".join(f", coordinator {m} ${v:.2f}" for m, v in (c["coordinator_cost_by_model"] or {}).items()))
    tline = _tests_text(q, "tests n/a (no test-summary.json)")
    out.append(f"quality: {tline}; first-time pass "
               + (f"{q['first_time_pass']}/{q['first_time_n']} ({100 * q['first_time_pass'] // q['first_time_n']}%)" if q["first_time_n"] else "n/a")
               + f"; rework dispatches {q['rework_dispatches']}; open incidents {q['open_incidents']}")
    out += ["", f"{'task':6}{'model':8}{'pred':>7}{'actual':>8}  {'delta':14}{'cost':>8}"]
    for r in c["tasks"][:TOP_MISSES]:
        out.append(f"{r['task']:6}{(r['model'] or '?'):8}{_num(r['pred_min'], '.1f'):>7}{r['actual_min']:>8.1f}  "
                   f"{_delta(r['delta']):14}{'$%.3f' % r['cost_usd']:>8}" + ("  first-time miss" if r["first_time_pass"] is False else ""))
    if len(c["tasks"]) > TOP_MISSES:
        out.append(f"(+{len(c['tasks']) - TOP_MISSES} smaller misses; `sl report --json` lists all)")
    out += ["", "takeaway: " + takeaway(c)]
    return "\n".join(out) + "\n"


def _tests_text(q: dict[str, Any], none: str) -> str:  # the tests phrase of render and summary; old saved reports lack tests_newer and tests_from
    t = q["tests"]
    if not isinstance(t, dict):
        return none
    s = f"tests {t.get('passed', '?')} passed, {t.get('failed', '?')} failed"
    n = q.get("tests_newer")
    if n:
        return s + f" (last full run; newer {n.get('mode', '?')} run: {n.get('passed', '?')} passed, {n.get('failed', '?')} failed)"
    if q.get("tests_from") == "progress.md" and t.get("mode") != "full":
        return s + f" ({t.get('mode', '?')} run; no full run)"
    return s


def summary(c: dict[str, Any], path: str) -> str:
    """At most 10 lines: headline, tests and first-time pass, the biggest miss, the takeaway and the path of the full report."""
    h, q = c["headline"], c["quality"]
    out = ["build report (projected -> actual)"]
    for label, key, fmt, d in (("wall-clock min", "wall_min", ".1f", "+.1f"), ("agent cost USD", "cost_usd_agents", ".2f", "+.2f"),
                               ("agents", "agents", "d", "+d")):
        v = h[key]
        out.append(f"  {label:15}{_num(v['projected'], fmt):>7} -> {_num(v['actual'], fmt):>7}  {_delta(delta(v['projected'], v['actual']), '', d)}")
    out.append("  " + _tests_text(q, "tests n/a"))
    out[-1] += ("; first-time pass " + (f"{q['first_time_pass']}/{q['first_time_n']}" if q["first_time_n"] else "n/a")
                + f"; rework {q['rework_dispatches']}; open incidents {q['open_incidents']}")
    miss = next((r for r in c["tasks"] if r["delta"]["abs"] is not None), None)
    if miss:
        out.append(f"  biggest miss {miss['task']}: predicted {_num(miss['pred_min'], '.1f')} actual {miss['actual_min']:.1f} min {_delta(miss['delta'])}")
    cm = _cost_miss(c)
    if cm:
        pct = cm["cost_delta"]["pct"]
        out.append(f"  biggest cost miss {cm['task']}: predicted ${cm['pred_cost']:.2f} actual ${cm['cost_usd']:.2f} "
                   f"({_usd_diff(cm['cost_delta']['abs'])}, {'n/a' if pct is None else format(pct, '+.0f') + '%'})")
    part = _partial(c)
    if part:
        out.append(f"  partial forecast: {part[0]} of {part[1]} tasks; wall-clock and agents not compared")
    out += ["  takeaway: " + takeaway(c), f"Full report: {path}"]
    return "\n".join(out) + "\n"


def stored_paths(plan_path: str | Path) -> tuple[Path, Path]:
    """`<plan dir>/<plan basename>.build-report.md` and `.build-report.json`: one pair per build, next to the archived plan.
    Not `<plan>.report.md`: a plan task may own that name."""
    p = Path(plan_path)
    return p.with_name(p.stem + ".build-report.md"), p.with_name(p.stem + ".build-report.json")


def legacy_paths(plan_path: str | Path) -> tuple[Path, Path]:
    """The pair older builds wrote: `<plan basename>.report.md` and `.report.json`."""
    p = Path(plan_path)
    return p.with_name(p.stem + ".report.md"), p.with_name(p.stem + ".report.json")


def write_report(plan_path: str | Path, sl_dir: str | Path) -> tuple[dict[str, Any], Path]:
    """Collect and write the full report and its json next to the plan, plus a copy of the latest as `<dir>/report.md`
    and `report.json`; return (data, per-plan report.md path)."""
    c = collect(plan_path, sl_dir)
    md, js = stored_paths(plan_path)
    text, data = render(c).encode("utf-8"), json.dumps(c, indent=1).encode("utf-8")
    for m, j in ((md, js), (Path(sl_dir) / "report.md", Path(sl_dir) / "report.json")):
        m.parent.mkdir(parents=True, exist_ok=True)
        m.write_bytes(text)
        j.write_bytes(data)
    return c, md


def list_reports(plans_dir: str | Path, archive: str | Path | None = None) -> str:
    """Stored reports under plans_dir, newest first: plan name, date, wall-clock and cost deltas."""
    seen: dict[str, Path] = {}  # name -> json, the new name wins
    for pat, suf in (("*.build-report.json", ".build-report.json"), ("*.report.json", ".report.json")):
        for f in Path(plans_dir).glob(pat):
            seen.setdefault(f.name[:-len(suf)], f)
    found = sorted(seen.items(), key=lambda kv: -kv[1].stat().st_mtime)
    out = []
    for name, f in found:
        c = _read_json(f) or {}
        h = c.get("headline") or {}
        w, k = (h.get(x) or {} for x in ("wall_min", "cost_usd_agents"))
        out.append(f"{name}  {datetime.fromtimestamp(f.stat().st_mtime):%Y-%m-%d}  "
                   f"time {_delta(delta(w.get('projected'), w.get('actual')), '', '+.1f')}  "
                   f"cost {_delta(delta(k.get('projected'), k.get('actual')), '', '+.2f')}")
    out = out or [f"no stored reports in {plans_dir}"]
    arch = run_archive.runs(Path(archive)) if archive else []
    if arch:
        out.append(f"archived runs in {archive}:")
    for r in arch:
        js = r["dir"] / "build-report.json"
        c = _read_json(js) if js.is_file() else None
        stem = Path(str(r["plan"])).stem if r.get("plan") else "-"
        head = f"  {r['id']}  {stem}  {r.get('batch') or '-'}  "
        if c is None:
            out.append(head + "no build report")
            continue
        h = c.get("headline") or {}
        w, k = (h.get(x) or {} for x in ("wall_min", "cost_usd_agents"))
        out.append(head + f"time {_delta(delta(w.get('projected'), w.get('actual')), '', '+.1f')}  "
                   f"cost {_delta(delta(k.get('projected'), k.get('actual')), '', '+.2f')}")
    return "\n".join(out) + "\n"


def show_report(name: str, plans_dir: str | Path, full: bool = False, archive: str | Path | None = None) -> str:
    """A stored build's summary (or its full file); NAME is a plan name or basename, with or without extension."""
    stem = Path(name).name
    for suf in (".md", ".json", ".build-report", ".report"):
        stem = stem[:-len(suf)] if stem.endswith(suf) else stem
    for paths in (stored_paths, legacy_paths):  # the new pair first
        md, js = paths(Path(plans_dir) / (stem + ".md"))
        if md.is_file() and js.is_file():
            break
    if (not md.is_file() or not js.is_file()) and archive:
        rs = run_archive.runs(Path(archive))
        hit = next((r for r in rs if r["id"] == Path(name).name), None) or next(
            (r for r in rs if r.get("plan") and Path(str(r["plan"])).stem == stem
             and (r["dir"] / "build-report.json").is_file()), None)
        if hit:
            md, js = hit["dir"] / "build-report.md", hit["dir"] / "build-report.json"
            if not md.is_file() or not js.is_file():
                names = ", ".join(sorted(p.name for p in hit["dir"].iterdir()))
                return f"report: archived run {hit['id']} has no build report; files in {hit['dir']}: {names}\n"
    if not md.is_file() or not js.is_file():
        return f"report: no stored report for {stem} in {plans_dir}" + chr(10)
    data: Any = _read_json(js)
    text: str = md.read_bytes().decode("utf-8") if full else summary(data, md.as_posix())
    return text


def report_text(plan_path: str | Path, sl_dir: str | Path) -> str:
    """The summary block (what finish prints); the full report is saved next to it."""
    c, md = write_report(plan_path, sl_dir)
    return summary(c, md.as_posix())


def _latest(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    last, order = {}, []
    for r in rows:
        if r.get("row") != "batch":
            continue
        b = r.get("batch")
        if b not in last:
            order.append(b)
        last[b] = r
    return [last[b] for b in order]


def batches_json(rows: list[dict[str, Any]]) -> dict[str, Any]:
    bs = _latest(rows)
    ms = [r for r in rows if r.get("row") == "main"]
    lead = sum((r.get("lead") or {}).get("cost_usd", 0) or 0 for r in bs)
    measured = [r for r in bs if not scoreboard.workers_unmeasured(r)]
    wk = sum((r.get("workers_total") or {}).get("cost_usd", 0) or 0 for r in measured)
    lead_m = sum((r.get("lead") or {}).get("cost_usd", 0) or 0 for r in measured)
    main = sum(r.get("cost_usd", 0) or 0 for r in ms)
    share = round(lead_m / (lead_m + wk), 4) if lead_m + wk else 0.0
    return {"batches": bs, "main": ms, "total": {"batches": len(bs), "lead_usd": round(lead, 6), "workers_usd": round(wk, 6),
                                                 "lead_share": share, "main_usd": round(main, 6), "rounds": len(ms),
                                                 "unmeasured": len(bs) - len(measured)}}


def _kinds(kinds: dict[str, Any] | None, top: int = 4) -> str:
    ks = sorted((kinds or {}).items(), key=lambda kv: -((kv[1] or {}).get("cost_usd", 0) or 0))[:top]
    return ", ".join(f"{k} ${(v or {}).get('cost_usd', 0) or 0:.2f}" for k, v in ks)


def compactions_text(d: dict[str, Any]) -> str:  # ", N compaction(s), largest X.Xk tokens" (#844), empty without a compaction
    n = (d or {}).get("compactions")
    if not n:
        return ""
    return f", {n} compaction{'' if n == 1 else 's'}, largest {(d.get('pre_tokens') or 0) / 1000:.1f}k tokens"


def batches_text(rows: list[dict[str, Any]]) -> str:
    j = batches_json(rows)
    if not j["batches"] and not j["main"]:
        return "report: no batch rows\n"
    out = []
    for r in j["batches"]:
        ld, g, wt = r.get("lead") or {}, r.get("grade") or {}, r.get("workers_total") or {}
        ws = ", ".join(f"{k} {(v or {}).get('n', 0)} ${(v or {}).get('cost_usd', 0) or 0:.2f}"
                       for k, v in (r.get("workers") or {}).items())
        line = (f"{r.get('batch')} {r.get('end') or '?'} grade {g.get('letter') or '?'} ({g.get('points', 0)}) | "
                f"lead ${ld.get('cost_usd', 0) or 0:.2f} {ld.get('turns', 0) or 0} turns{compactions_text(ld)}, "
                f"wall {(ld.get('wall_s', 0) or 0) / 60:.1f} min, waits {(ld.get('blocked_wait_s', 0) or 0) / 60:.1f} min | "
                + ("workers unmeasured" if scoreboard.workers_unmeasured(r) else f"workers ${wt.get('cost_usd', 0) or 0:.2f}")
                + (f" ({ws})" if ws else ""))
        k = _kinds(ld.get("kinds"))
        tail = (f" | config {r['config']}" if r.get("config") else "") + (
            f" | experiment {r['experiment']} arm {r.get('arm') or '?'}" if r.get("experiment") else "")
        ls = r.get("leads") or []
        if len(ls) >= 2:
            line += " | leads: " + ", ".join(f"{x.get('phase')} {x.get('model')} ${x.get('cost_usd', 0) or 0:.2f} "
                                             f"{(x.get('wall_s', 0) or 0) / 60:.1f} min" for x in ls)
        out.append(line + (f" | lead by kind: {k}" if k else "") + tail)
    t = j["total"]
    out.append(f"total: {t['batches']} batches, lead ${t['lead_usd']:.2f} ({t['lead_share'] * 100:.0f}% of lead + workers), "
               f"workers ${t['workers_usd']:.2f}" + (f", {t['unmeasured']} unmeasured" if t["unmeasured"] else "")
               + f"; main ${t['main_usd']:.2f} over {t['rounds']} rounds")
    for r in j["main"]:
        k = _kinds(r.get("kinds"))
        out.append(f"main {','.join(map(str, r.get('round') or []))}: ${r.get('cost_usd', 0) or 0:.2f}, "
                   f"{r.get('turns', 0) or 0} turns{compactions_text(r)}" + (f" ({k})" if k else ""))
    return "\n".join(out) + "\n"


TOKENS = ("input", "cache_read", "cache_write", "output", "thinking")


def quality_of(row: dict[str, Any]) -> float | None:
    """Quality 0..100 of a batch row: its `quality` key, else 100 - 10 x grade points (an assumption), else None."""
    q = row.get("quality")
    if isinstance(q, (int, float)) and not isinstance(q, bool):
        return float(q)
    p = (row.get("grade") or {}).get("points")
    if isinstance(p, (int, float)) and not isinstance(p, bool):
        return float(min(100.0, max(0.0, 100.0 - 10.0 * p)))
    return None


def _mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def bootstrap_diff(a: Sequence[float], b: Sequence[float], seed: int | str, n: int = 2000) -> tuple[float, float, float]:
    """(mean(b) - mean(a), lo, hi): a 95% percentile interval from n resamples of both lists."""
    if not a or not b:
        return (0.0, 0.0, 0.0)
    rng = random.Random(seed)
    ds = sorted(_mean(rng.choices(b, k=len(b))) - _mean(rng.choices(a, k=len(a))) for _ in range(n))
    return (_mean(b) - _mean(a), ds[int(0.025 * n)], ds[max(0, int(0.975 * n) - 1)])


def _row_cost(r: dict[str, Any]) -> float | None:  # None: unmeasured worker cost
    if scoreboard.workers_unmeasured(r):
        return None
    return float((r.get("lead") or {}).get("cost_usd", 0) or 0) + float((r.get("workers_total") or {}).get("cost_usd", 0) or 0)


def _row_tokens(r: dict[str, Any]) -> dict[str, Any]:
    lt, wt = (r.get("lead") or {}).get("tokens") or {}, (r.get("workers_total") or {}).get("tokens") or {}
    return {k: (lt.get(k, 0) or 0) + (wt.get(k, 0) or 0) for k in TOKENS}


def _arm_stats(rs: list[dict[str, Any]]) -> dict[str, Any]:
    qs = [q for q in (quality_of(r) for r in rs) if q is not None]
    letters = {}
    for r in rs:
        lt = (r.get("grade") or {}).get("letter")
        if lt:
            letters[lt] = letters.get(lt, 0) + 1
    costs = _arm_values(rs, "cost_usd")
    toks = [_row_tokens(r) for r in rs if not scoreboard.workers_unmeasured(r)]
    return {"n": len(rs), "cost_usd": _mean(costs) if costs else None, "n_cost": len(costs),
            "tokens": {k: _mean([t[k] for t in toks]) for k in TOKENS},
            "wall_min": _mean([float((r.get("lead") or {}).get("wall_s", 0) or 0) / 60 for r in rs]),
            "quality": _mean(qs) if qs else None, "n_quality": len(qs), "letters": letters}


def _arm_values(rs: list[dict[str, Any]], metric: str) -> list[float]:
    if metric == "cost_usd":
        return [c for c in (_row_cost(r) for r in rs) if c is not None]
    if metric == "wall_min":
        return [float((r.get("lead") or {}).get("wall_s", 0) or 0) / 60 for r in rs]
    return [q for q in (quality_of(r) for r in rs) if q is not None]


def experiment_report(rows: list[dict[str, Any]], exp: dict[str, Any]) -> dict[str, Any]:
    """Per-arm means, bootstrap differences against the first arm and a verdict for one experiment."""
    arms, configs = list(exp["arms"]), exp.get("configs") or {}
    margin, need = float(exp.get("margin", 10.0)), int(exp.get("min_per_arm", 5))
    groups, excluded = {a: [] for a in arms}, []
    newest = {}
    for r in rows:
        if r.get("row") in ("batch", "replay"):
            newest[(r.get("batch"), r.get("arm"))] = r
    for r in newest.values():
        arm, cfg = r.get("arm"), r.get("config") or ""
        if r.get("experiment") != exp["id"] or arm not in groups or r.get("end") == "skipped":
            continue
        if cfg and not (cfg == arm or cfg.startswith(f"{arm}-") or cfg == configs.get(arm)):
            excluded.append({"batch": r.get("batch"), "arm": arm, "config": cfg})
            continue
        groups[arm].append(r)
    base = arms[0]
    stats = {a: _arm_stats(groups[a]) for a in arms}
    seed = int(hashlib.sha256(str(exp["id"]).encode()).hexdigest()[:8], 16)
    enough = all(stats[a]["n"] >= need for a in arms)
    diffs, verdicts = {}, []
    for a in arms[1:]:
        diffs[a] = {}
        for m in ("cost_usd", "wall_min", "quality"):
            x, y = _arm_values(groups[base], m), _arm_values(groups[a], m)
            if x and y:
                d, lo, hi = bootstrap_diff(x, y, seed)
                diffs[a][m] = {"diff": d, "lo": lo, "hi": hi}
            else:
                diffs[a][m] = None
    if not enough:
        counts = ", ".join(f"{a} {stats[a]['n']} of {need}" for a in arms)
        verdict = f"not enough data: {counts} batches; no winner yet"
    else:
        for a in arms[1:]:
            q, c = diffs[a]["quality"], diffs[a]["cost_usd"]
            if q is not None and not q["lo"] > -margin:
                verdicts.append(f"keep {base}: {a} quality may be worse by more than {margin:g} points")
            elif q is None:
                verdicts.append(f"no winner: {a} or {base} has no quality data")
            elif c is None:
                verdicts.append(f"no winner: {a} or {base} has no cost data")
            elif c["hi"] < 0:
                verdicts.append(f"{a}: cheaper by ${-c['diff']:.2f} per batch at no clear quality loss")
            elif c["lo"] > 0:
                verdicts.append(f"keep {base}: {a} costs ${c['diff']:.2f} more per batch")
            else:
                verdicts.append(f"no winner: {a} has no clear cost difference to {base}")
        verdict = "; ".join(verdicts)
    return {"experiment": exp["id"], "baseline": base, "enough": enough, "verdict": verdict,
            "arms": stats, "diffs": diffs, "excluded": excluded}


def _ci(d: dict[str, Any] | None, fmt: str) -> str:
    return "n/a" if d is None else f"{d['diff']:{fmt}} [{d['lo']:{fmt}}, {d['hi']:{fmt}}]"


def experiment_text(rep: dict[str, Any]) -> str:
    out = [f"experiment {rep['experiment']} (baseline {rep['baseline']})"]
    for a, s in rep["arms"].items():
        q = f"{s['quality']:.1f}" if s["quality"] is not None else "n/a"
        ls = " ".join(f"{k}{v}" for k, v in sorted(s["letters"].items())) or "none"
        cost = "cost n/a" if s["cost_usd"] is None else f"${s['cost_usd']:.2f} per batch"
        k = s["n"] - s["n_cost"]
        cost += f" ({k} unmeasured)" if k > 0 else ""
        out.append(f"{a}: {s['n']} batches, {cost}, {s['wall_min']:.1f} min, quality {q}, grades {ls}")
    for a, d in rep["diffs"].items():
        out.append(f"{a} vs {rep['baseline']}: cost {_ci(d['cost_usd'], '+.2f')} $, wall {_ci(d['wall_min'], '+.1f')} min, "
                   f"quality {_ci(d['quality'], '+.1f')}")
        q = d["quality"]
        if q is not None and abs(q["diff"]) < 3:
            out.append(f"{a}: quality differs by under 3 points: noise")
    if rep["excluded"]:
        out.append("excluded (config does not match the arm): " + ", ".join(
            f"{e['batch']} ({e['arm']}, {e['config']})" for e in rep["excluded"]))
    out.append("quality = 100 - 10 x grade points (assumption)")
    out.append(f"verdict: {rep['verdict']}")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--plan", help="the plan of the build to report on")
    ap.add_argument("--dir", default=None, help="the .superlite folder itself (default: the state folder)")
    ap.add_argument("--full", action="store_true", help="print the full report instead of the summary")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--list", action="store_true", help="list the stored reports, newest first")
    ap.add_argument("--show", metavar="NAME", help="print a stored build's summary (with --full: its file)")
    ap.add_argument("--plans", default=None,
                    help="where the plans and their stored reports are (default: docs/superpowers/plans when it exists, else docs/plans)")
    ap.add_argument("--batches", action="store_true", help="print the batch cost and quality rows")
    ap.add_argument("--root", help="the project root holding .superlite/batch-costs.jsonl and .superlite/runs (default: the main checkout)")
    a = ap.parse_args(argv)
    import state
    a.dir = a.dir or str(state.default_dir())
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.batches:
        import backlog_state
        import batch_cost
        rows = batch_cost.read_rows(a.root or backlog_state.main_root(state.default_root().resolve()))
        sys.stdout.write(json.dumps(batches_json(rows), indent=1) + "\n" if a.json else batches_text(rows))
        return 0
    if a.list or a.show:
        a.plans = a.plans or str(run_archive.plans_dir(state.default_root()))
        archive = run_archive.archive_dir(Path(a.root or state.default_root().resolve()) / ".superlite")
        sys.stdout.write(list_reports(a.plans, archive) if a.list else show_report(a.show, a.plans, a.full, archive))
        return 0
    if not a.plan:
        ap.error("--plan is required (or --list / --show NAME)")
    if not (Path(a.dir) / "metrics.jsonl").is_file():
        print(f"report: no metrics.jsonl in {a.dir} (--dir is the .superlite folder itself)", file=sys.stderr)
        return 2
    c, md = write_report(a.plan, a.dir)
    sys.stdout.write(json.dumps(c, indent=1) + "\n" if a.json else render(c) if a.full else summary(c, md.as_posix()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
