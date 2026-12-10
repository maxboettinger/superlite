#!/usr/bin/env python3
"""Deterministic tier routing (D36): a task's tier comes from its plan features and config/routing.json.

    routing.py --plan P [--config config/routing.json] [--json]
    routing.py miss --task Tn --plan P [--reason R]
    routing.py retry --task Tn --plan P [--reason R]

Prints `Tn tier` per task (approved tasks only). The same plan and config always give the same tiers.
Library: load_cfg, compute_tiers (used by `plan_tools lint --stable`), read_tiers (stable.json, else
computed), tier_agent, tier_limits, agent_tier (a pool agent's tier), retried_tasks. `retry` moves one failed task
to the opus tier once (exit 0); a second retry, a haiku task or a task already on opus exits 2. Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Sequence

if TYPE_CHECKING:
    from superlite.core.plan import Plan, Task

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package

CONFIG = Path(__file__).resolve().parent.parent / "config" / "routing.json"
FALLBACK = {"default_tier": "sonnet",  # built-in copy for a missing file
            "tiers": {"sonnet": {"agent": "superlite:implementer", "prime": "slim", "max_tasks": 20, "max_context_k": 80,
                                 "max_idle_min": 50}},
            "rules": [{"tier": "sonnet", "when": {}}], "lane": {}}


def load_cfg(path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path) if path else CONFIG
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return dict(FALLBACK)


def task_features(task: Task, focus: dict[str, set[str]], cp: set[str], times: dict[str, Any]) -> dict[str, Any]:
    import _plan_tools_orchestrator as pto  # lazy
    from superlite.metrics import history
    f = task.explicit_features
    parts = {seg.lower() for o in task.owns for seg in re.split(r"[/.]", o)}
    cats = {c for pkg, cases in focus.items() if pkg in parts for c in cases}
    kind = f.get("kind", "design")
    tests = "fast" if f.get("tests") == "build" else f.get("tests")  # build-only routes like fast
    return {"task": task.id, "band": history.band_of(kind, f.get("loc"), tests), "kind": kind, "loc": f.get("loc"), "components": f.get("components"), "tests": tests,
            "focus": cats, "time": times.get(task.id), "critical_path": task.id in cp, "model": f.get("model"),
            "mechanical": kind == "mechanical" and not pto.not_mechanical_reasons(task, focus)}


def matches(when: dict[str, Any], ft: dict[str, Any]) -> bool:
    for k, v in when.items():
        if k in ("kind", "tests", "mechanical", "critical_path"):
            if ft.get(k) != v:
                return False
        elif k in ("loc_lte", "components_lte", "time_lte"):
            have = ft.get(k[:-4])
            if have is None or have > v:
                return False
        elif k == "focus_any":
            if not (ft["focus"] & set(v)):
                return False
        elif k == "focus_none":
            if ft["focus"] & set(v):
                return False
        else:  # an unknown key never matches: the safe side
            return False
    return True


NEVER_ON_CRITICAL_PATH = frozenset({"haiku"})  # fixed rule (user ruling), not configurable


def gate_bar(stats: dict[str, Any] | None, gate: dict[str, Any], default: str, band: str | None) -> float:
    fixed: float = gate.get("min_first_time_pass", 0.8)
    if gate.get("baseline") == "default_tier":  # the default tier's measured rate on the same band is the bar
        b = ((stats or {}).get("bands_by_tier") or {}).get(f"{default}|{band}") or {}
        if b.get("n", 0) >= gate.get("min_n", 8) and b.get("ftp_rate") is not None:
            rate: float = b["ftp_rate"]
            return rate
    return fixed


def pick_tier(ft: dict[str, Any], cfg: dict[str, Any], stats: dict[str, Any] | None = None, gated: list[Any] | None = None) -> str:
    default: str = cfg.get("default_tier", "sonnet")
    if ft.get("model") == "opus" and ft.get("kind") != "mechanical" and "opus" in cfg.get("tiers", {}):  # planned Opus: past the rules and the stats gate
        return "opus"
    tier = _first_rule(ft, cfg)
    if ft.get("critical_path") and tier in NEVER_ON_CRITICAL_PATH:
        return default
    gate = cfg.get("stats_gate") or {}  # measured history: a band with enough samples and a low pass rate stays on the default tier
    if stats and gate and tier != default:
        s = (stats.get("bands_by_tier") or {}).get(f"{tier}|{ft.get('band')}") or {}
        if s.get("n", 0) >= gate.get("min_n", 8) and s.get("ftp_rate") is not None and s["ftp_rate"] < gate_bar(stats, gate, default, ft.get("band")):
            if gated is not None:
                gated.append(ft.get("task"))
            return default
    return tier


def _first_rule(ft: dict[str, Any], cfg: dict[str, Any]) -> str:
    for rule in cfg.get("rules", []):
        if rule.get("if_config") and not cfg.get(rule["if_config"]):
            continue
        ev = rule.get("evidence") or {}
        floor = rule.get("min_first_time_pass")  # a band measured below its minimum stays on the default tier
        if floor is not None and ev.get("rate") is not None and float(ev["rate"]) < float(floor):
            continue
        if matches(rule.get("when", {}), ft):
            chosen: str = rule["tier"]
            return chosen
    fallback: str = cfg.get("default_tier", "sonnet")
    return fallback


def tier_note(ft: dict[str, Any], tier: str, planned: str | None, gated: bool) -> str | None:
    """Why a task runs on a tier other than its planned `**Model:**`; None when they agree."""
    if not planned or tier == planned:
        return None
    if gated:
        return "history gate"
    if ft.get("critical_path"):
        return "critical path"
    if not ft.get("mechanical"):
        return "not mechanical"
    return "routing rules"


def compute_tiers(plan: Plan, cp: Sequence[str] | set[str], times: dict[str, Any], cfg: dict[str, Any] | None = None, stats: dict[str, Any] | None = None, gated: list[Any] | None = None) -> dict[str, str]:
    """{task id: tier} for every approved task. cp = critical-path ids, times = predicted minutes, stats = history
    stats (bands_by_tier), gated = list that receives the tasks kept off a tier by the stats gate."""
    from superlite.core import plan as pt
    cfg = cfg or load_cfg()
    focus = pt.review_focus_cases(plan)
    cp = set(cp)
    return {t.id: pick_tier(task_features(t, focus, cp, times), cfg, stats, gated)
            for t in plan.tasks if t.status != "draft"}


def tiers_for_plan(plan_path: str, cfg: dict[str, Any] | None = None) -> dict[str, str]:
    import _orchestrator_schedule as osched
    from superlite.core import plan as pt
    plan = pt.Plan.load(plan_path)
    rep = osched.schedule_report(plan, osched.schedule_defaults(plan_path))
    from superlite.metrics import history
    return compute_tiers(plan, rep["critical_path"], rep["times"], cfg, history.project_stats(pt.stable_root(plan_path) / ".superlite"))


KIND_MISS = re.compile(r"kind-miss\s+([A-Z]{1,3}\d+[A-Za-z]?)")
OPUS_RETRY = re.compile(r"opus-retry\s+([A-Z]{1,3}\d+[A-Za-z]?)")


def _incident_tasks(plan_path: str, pattern: re.Pattern[str]) -> set[str]:
    from superlite.core import plan as pt
    f = pt.stable_root(plan_path) / ".superlite" / "incidents.jsonl"
    out: set[str] = set()
    if f.is_file():
        for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():
            m = pattern.search(ln)
            if m:
                out.add(m.group(1))
    return out


def missed_tasks(plan_path: str) -> set[str]:
    """Tasks with a `kind-miss Tn` incident: they never go to the haiku tier again."""
    return _incident_tasks(plan_path, KIND_MISS)


def retried_tasks(plan_path: str) -> set[str]:
    """Tasks with an `opus-retry Tn` incident: they run on the opus tier, and get no second retry."""
    return _incident_tasks(plan_path, OPUS_RETRY)


def read_tiers(plan_path: str, cfg: dict[str, Any] | None = None) -> dict[str, str]:  # stable.json or a computation, minus kind-miss tasks, plus opus retries
    tiers = dict(_read_tiers(plan_path, cfg))
    conf = cfg or load_cfg()
    default = conf.get("default_tier", "sonnet")
    for t in missed_tasks(plan_path):
        if t in tiers:
            tiers[t] = default  # first-time pass is the gate: no second go on Haiku
    if "opus" in conf.get("tiers", {}):
        for t in retried_tasks(plan_path):
            if t in tiers:
                tiers[t] = "opus"
    return tiers


def _read_tiers(plan_path: str, cfg: dict[str, Any] | None = None) -> dict[str, str]:  # or a computation
    from superlite.core import plan as pt
    f = pt.stable_root(plan_path) / ".superlite" / "stable.json"
    try:
        t: dict[str, str] | None = json.loads(f.read_text(encoding="utf-8")).get("tiers")
    except (OSError, ValueError):
        t = None
    return t if t else tiers_for_plan(plan_path, cfg)  # or computation


def tier_agent(cfg: dict[str, Any], tier: str) -> str:
    agent: str = (cfg.get("tiers", {}).get(tier) or cfg["tiers"][cfg.get("default_tier", "sonnet")])["agent"]
    return agent


def tier_limits(cfg: dict[str, Any], tier: str) -> dict[str, Any]:
    t = cfg.get("tiers", {}).get(tier) or {}
    return {"max_tasks": t.get("max_tasks", 3), "max_context_k": t.get("max_context_k", 80),
            "max_idle_min": t.get("max_idle_min", 50)}


def agent_tier(agent: dict[str, Any], cfg: dict[str, Any]) -> str:
    """A pool agent's tier: its `tier`, else the tier whose agent type it names, else the default tier."""
    if agent.get("tier"):
        named: str = agent["tier"]
        return named
    kind = str(agent.get("agent") or agent.get("type") or agent.get("model") or "")
    for name, t in cfg.get("tiers", {}).items():
        if kind and (kind == t.get("agent") or kind == name):
            found: str = name
            return found
    default: str = cfg.get("default_tier", "sonnet")
    return default


def miss(argv: Sequence[str]) -> int:
    """`routing.py miss --task Tn --plan P [--reason R]`: log the kind-miss incident, print the fix routing."""
    ap = argparse.ArgumentParser(prog="routing.py miss")
    ap.add_argument("--task", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--reason", default="NEEDS_CONTEXT, BLOCKED or red")
    a = ap.parse_args(argv)
    import next_tasks as nt
    from superlite.core import plan as pt
    log = pt.stable_root(a.plan) / ".superlite" / "incidents.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    nt.add_incidents(str(log), [("-", 0, f"kind-miss {a.task}: {a.reason}", "assumption", "coordinator", "")])
    d = load_cfg().get("default_tier", "sonnet")
    print(f"{a.task} kind-miss -> fixer-sonnet note=.superlite/fixes/F-{a.task}-1.md tier={d} (never retried on haiku)")
    return 0


def retry(argv: Sequence[str]) -> int:
    """`routing.py retry --task Tn --plan P [--reason R]`: one Opus attempt for a task that failed on sonnet; exit 2 refuses."""
    ap = argparse.ArgumentParser(prog="routing.py retry")
    ap.add_argument("--task", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--reason", default="BLOCKED or red after DONE")
    a = ap.parse_args(argv)
    cfg = load_cfg()
    if "opus" not in cfg.get("tiers", {}):
        print("routing.py retry: the routing config has no opus tier", file=sys.stderr)
        return 2
    if a.task in retried_tasks(a.plan):  # one retry per task
        print(f"{a.task} already had its Opus retry; send it to a fixer (fixing.md)", file=sys.stderr)
        return 2
    tier = read_tiers(a.plan, cfg).get(a.task)
    if tier is None:
        print(f"routing.py retry: {a.task} is not an approved task of {a.plan}", file=sys.stderr)
        return 2
    if tier == "haiku":
        print(f"{a.task} runs on haiku; use routing miss", file=sys.stderr)
        return 2
    if tier == "opus":
        print(f"{a.task} already runs on opus; send it to a fixer (fixing.md)", file=sys.stderr)
        return 2
    import next_tasks as nt
    from superlite.core import plan as pt
    log = pt.stable_root(a.plan) / ".superlite" / "incidents.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    nt.add_incidents(str(log), [("-", 0, f"opus-retry {a.task}: {a.reason}", "assumption", "coordinator", "")])
    print(f"{a.task} retry -> tier=opus agent={tier_agent(cfg, 'opus')} (one Opus attempt; a second failure goes to a fixer)")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "miss":
        return miss(argv[1:])
    if argv and argv[0] == "retry":
        return retry(argv[1:])
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--plan", required=True)
    ap.add_argument("--config")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    tiers = tiers_for_plan(a.plan, load_cfg(a.config))
    if a.json:
        print(json.dumps(tiers, indent=1))
    else:
        for t, tier in tiers.items():
            print(f"{t} {tier}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
