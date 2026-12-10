"""The predicted schedule of a plan: per-task minutes, the simulated ready queue and the Gantt block (W2.0, from plan_tools).

schedule_defaults(plan_path) gives the `plan_tools schedule` defaults without building plan_tools' parser, which names
every subcommand. plan_tools re-exports every name; this module does not import plan_tools (W3.0): simulate comes
from superlite.plan.graph, the predictor loads on first use.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import _moved  # noqa: F401 | puts src/ on sys.path for the superlite package
from superlite.core.plan import Plan, PlanError, Task, find_taskgraph_blocks, nkey, parse_taskgraph
from superlite.plan.graph import simulate

SCRIPT_DIR = Path(__file__).resolve().parent


def _predict() -> ModuleType:
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    import predict  # noqa: WPS433 | lazy: the predictor loads on first use (cached after first)
    return predict


EXTRA_PARTS = (("slow_min", "slow tests"), ("suite", "existing tests"), ("review", "review rounds"))  # #1121: extra_min's parts, in NOTE order


def extra_parts(p: dict[str, Any]) -> list[str]:
    """The names of the parts of a prediction's extra_min that are present (slow tests, existing tests, review rounds)."""
    return [name for key, name in EXTRA_PARTS if p.get(key)]


def draft_ids(plan: Plan) -> set[str]:
    return {t.id for t in plan.tasks if t.status == "draft"}


def summary_line(rep: dict[str, Any]) -> str:
    path = " → ".join(rep["critical_path"]) or "-"
    line = (f"critical path: {path} ({rep['critical_path_min']:.1f} min) · peak width {rep['peak_width']} · "
            f"predicted build {rep['build_min']:.1f} min · predicted total ≈ {rep['total_min']:.1f} min")
    if rep["target_min"] is not None:
        line += " (target ✓)" if rep["target_met"] else f" (target ✗ {rep['target_min']:.1f})"
    return line


def gantt_block(plan: Plan, rep: dict[str, Any]) -> list[str]:
    lines = ["```mermaid", "%% schedule", "gantt", "  title Predicted schedule (mm:ss)",
             "  dateFormat X", "  axisFormat %M:%S"]
    by_lane: dict[int, list[str]] = {}
    for t in sorted(rep["start"], key=lambda x: (rep["lane"][x], rep["start"][x], nkey(x))):
        by_lane.setdefault(rep["lane"][t], []).append(t)
    for ln in sorted(by_lane):
        lines.append(f"  section lane {ln}")
        for t in by_lane[ln]:
            task = plan.by_id.get(t)
            title = re.sub(r"[:;#,\[\]{}]", " ", task.title if task else "")
            label = re.sub(r"\s+", " ", f"{t} {title}").strip()[:40].rstrip()
            s = int(round(rep["start"][t] * 60))
            d = max(1, int(round(rep["times"][t] * 60)))
            lines.append(f"  {label} :{t.lower()}, {s}, {d}s")
    lines.append("```")
    return lines


DEFAULT_CAP = 10


def schedule_defaults(plan_path: str | Path) -> argparse.Namespace:
    """The arguments `plan_tools schedule --plan PLAN_PATH` parses to, without its parser (and without `func`)."""
    return argparse.Namespace(cmd="schedule", plan=str(plan_path), cap=DEFAULT_CAP, target_min=None, tail_min=None, insert=False,
                              json=False, models=None, coef=None, stated=False)


def effective_times(plan: Plan, graph: dict[str, list[str]], args: argparse.Namespace, extra: dict[str, Any] | None = None, parts: dict[str, Any] | None = None) -> tuple[dict[str, float], dict[str, str]]:
    """Per-task minutes. Features present: the predictor's value wins. A stated `Est. time` is used only
    for a task with no features, or for every task with --stated. Given `extra`, it gets each predicted task's
    suite, review and slow-test minutes (the `extra_min` key, #787, #1121), which SIZE leaves out. Given `parts`,
    it gets each task's names of those parts present (extra_parts)."""
    predict = _predict()
    models = predict.load_models(getattr(args, "models", None))
    coef = predict.load_coef(getattr(args, "coef", None))
    force_stated = bool(getattr(args, "stated", False))
    times: dict[str, float] = {}
    source: dict[str, str] = {}
    for tid in graph:
        task = plan.by_id.get(tid) or Task(id=tid, synthetic=True)
        stated = task.stated_time if (force_stated or not task.has_features) else None
        if stated is not None:
            times[tid], source[tid] = float(stated), "stated"
        else:
            p = predict.predict_task(task, models, coef, plan=plan)
            times[tid], source[tid] = p["est_time_min"], p["source"]
            if extra is not None:
                extra[tid] = p.get("extra_min", 0.0)
            if parts is not None:
                parts[tid] = extra_parts(p)
    return times, source


def schedule_report(plan: Plan, args: argparse.Namespace) -> dict[str, Any]:
    graph = parse_taskgraph(plan)
    drafts = draft_ids(plan)  # draft tasks are not scheduled
    graph = {t: [d for d in deps if d not in drafts] for t, deps in graph.items() if t not in drafts}
    times, source = effective_times(plan, graph, args)
    cap = args.cap
    sim = simulate(times, graph, cap)
    predict = _predict()
    coef = predict.load_coef(getattr(args, "coef", None))
    tail = args.tail_min if getattr(args, "tail_min", None) is not None else float(coef.get("schedule", {}).get("tail_min", 3.5))
    target = args.target_min if getattr(args, "target_min", None) is not None else plan.header_target()
    fr = predict.final_review(coef)
    total = sim["build_min"] + tail + fr["min"]
    sim.update({  # dict update
        "graph": graph, "times": times, "source": source, "tail_min": tail,
        "final_review_min": fr["min"],
        "total_min": total, "target_min": target,
        "target_met": None if target is None else total <= target + 1e-9,
        "cap": cap,
    })
    return sim


def insert_schedule(plan: Plan, rep: dict[str, Any]) -> None:
    new = gantt_block(plan, rep) + ["", summary_line(rep)]
    old = None
    for b in plan.mermaid_blocks():
        if any(re.match(r"^\s*%%\s*schedule\b", ln) for ln in b.content):
            old = b
            break
    if old is not None:
        s, e = old.start, old.end + 1
        k = e
        while k < len(plan.lines) and not plan.lines[k].strip():
            k += 1
        if k < len(plan.lines) and plan.lines[k].startswith("critical path:"):
            e = k + 1
        plan.lines[s:e] = new  # slice assign
    else:
        blocks = find_taskgraph_blocks(plan)
        if not blocks:
            raise PlanError("no '%% taskgraph' block found in plan")
        at = blocks[-1][0].end + 1
        plan.lines[at:at] = [""] + new  # list insert
    if plan.path is None:
        return
    plan.path.write_bytes(plan.to_text().encode("utf-8"))  # encode + file write I/O
