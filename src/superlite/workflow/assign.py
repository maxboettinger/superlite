#!/usr/bin/env python3
"""Pick the idle agent for a task from the task graph and each agent's history.

    assign.py --task Tn --pool .superlite/pool.json [--plan P]

stdout is one word: `agent=<id>` (the clear winner; on a tie or no signal the
eligible idle agent with the least context_k, then the first in pool order), or
`fresh` (no eligible idle agent). Ineligible agents are listed on stderr as
`evict=<id> <reason>`.

pool.json: {"plan": "path (optional)", "agents": [{"id": "a1",
  "tasks": ["T1"], "files": ["src/x.py"], "context_k": 30, "idle_min": 5,
  "busy": false}]}

Scoring (D11): +5 if the agent built a task this one depends on, +3 per owned
or read file this task touches, +1 for the same package (directory). A winner
needs a margin of at least 3. Eligible: context_k minus baseline_k (the READY
context, or the first context plus the prime; else the prime's size) + Est. context <= 80, fewer than 3 tasks done,
idle <= 50 min. Busy agents are never candidates.
"""

from __future__ import annotations

import argparse
import json
import posixpath
import sys
from pathlib import Path
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from superlite.plan import next_tasks as nt  # noqa: E402
from superlite.core import state  # noqa: E402
from superlite.core.config import DEFAULT_CONTEXT_K  # noqa: E402,F401 | moved there (W2.0); flat callers keep these names

MAX_CONTEXT_K = 80.0
MAX_TASKS = 3
MAX_IDLE_MIN = 50.0
MARGIN = 3


def package(path: str) -> str:
    return posixpath.dirname(path.replace("\\", "/"))


def _base_k(agent: Mapping[str, Any], prime_k: float) -> float:  # what the worker held at READY; a missing value falls back to the prime's size
    base = agent.get("baseline_k")
    return prime_k if base is None else float(base)


def eligibility(agent: Mapping[str, Any], est_context: float, limits: Mapping[str, Any] | None = None, prime_k: float = 0.0, reuse_prefix_k: float = 0.0) -> str | None:
    """None when eligible, else a short reason. `limits` (config/routing.json, per tier) overrides the defaults.
    `reuse_prefix_k`: the predictor's fixed prefix a running worker already holds in its baseline (#901)."""
    lim = limits or {}
    max_ctx = float(lim.get("max_context_k", MAX_CONTEXT_K))
    max_tasks = int(lim.get("max_tasks", MAX_TASKS))
    max_idle = float(lim.get("max_idle_min", MAX_IDLE_MIN))
    held = max(0.0, float(agent.get("context_k", 0)) - _base_k(agent, prime_k))  # only what the worker added since READY counts
    if held + max(0.0, est_context - reuse_prefix_k) > max_ctx:
        return f"context over {max_ctx:g}k"
    if len(agent.get("tasks", [])) >= max_tasks:
        return f"{max_tasks} tasks done"
    if float(agent.get("idle_min", 0)) > max_idle:
        return f"idle over {max_idle:g} min"
    return None


def context_note(agent: Mapping[str, Any], est_context: float, prime_k: float = 0.0, reuse_prefix_k: float = 0.0) -> str:
    """The numbers behind a `context over` reason: held, at READY, next (whole k)."""
    held = f"{round(float(agent.get('context_k', 0))):g}k"
    base = agent.get("baseline_k")
    ready = f"{round(float(base)):g}k" if base is not None else f"unknown (prime {round(prime_k):g}k used)"
    return f"held {held}, at READY {ready}, next {round(max(0.0, est_context - reuse_prefix_k)):g}k"


def prime_k(sl_dir: str | Path, tier: str) -> float:
    """k tokens of the prime file (bytes / 4000); `prime-haiku.md` for haiku; 0.0 when missing."""
    f = Path(sl_dir) / ("prime-haiku.md" if tier == "haiku" else "prime.md")
    return f.stat().st_size / 4000 if f.is_file() else 0.0


def score(agent: Mapping[str, Any], task_id: str, deps: Iterable[str], owns: Sequence[str], info: Mapping[str, Mapping[str, Any]]) -> int:
    s = 0
    built = set(agent.get("tasks", []))
    if built & set(deps):
        s += 5
    files = {f.replace("\\", "/") for f in agent.get("files", [])}
    for t in built:
        files.update(info.get(t, {}).get("owns", []))
    s += 3 * sum(1 for o in owns if any(nt.owns_match(f, [o]) for f in files))  # nested any() over owns x files
    pkgs = {package(f) for f in files if package(f)}
    if any(package(o) in pkgs for o in owns if package(o)):
        s += 1
    return s


def clear_winner(scores: Mapping[str, int]) -> str | None:
    """The agent whose score leads by at least MARGIN, else None (a tie or no signal)."""
    ranked = sorted(scores.values(), reverse=True)
    top = ranked[0] if ranked else 0
    second = ranked[1] if len(ranked) > 1 else 0
    if top > 0 and top - second >= MARGIN:
        return [k for k, v in scores.items() if v == top][0]
    return None


def decide(scores: Mapping[str, int], context_k: Mapping[str, float] | None = None) -> str:
    """scores: {id: score} of eligible agents -> 'agent=<id>' | 'fresh'. A tie or no signal goes to the least
    context_k (ties: the first in `scores` order), so no relevance poll costs a turn (#1949)."""
    if not scores:
        return "fresh"
    winner = clear_winner(scores)
    if winner is None:
        ctx = context_k or {}
        ids = list(scores)
        winner = ids[min(range(len(ids)), key=lambda i: (float(ctx.get(ids[i], 0)), i))]
    return f"agent={winner}"


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--task", required=True)
    ap.add_argument("--pool", default=state.pool_path())  # the session's run, else ./.superlite
    ap.add_argument("--plan")
    a = ap.parse_args(argv)
    pool_path = Path(a.pool)
    pool = json.loads(pool_path.read_text(encoding="utf-8")) if pool_path.exists() \
        else {"agents": []}
    from superlite.core import plan as core_plan
    try:
        plan = str(core_plan.resolve_plan(a.plan)) if a.plan else str(core_plan.run_plan(pool_path.parent) or nt.DEFAULT_PLAN)
    except core_plan.PlanError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    graph = nt.taskgraph(plan)
    info = nt.parse_plan(plan)
    if a.task not in graph and a.task not in info:
        nt.die(f"unknown task {a.task}")
    task = info.get(a.task, {})
    deps = graph.get(a.task, [])
    owns = task.get("owns", [])
    est_context = task.get("est_context") or DEFAULT_CONTEXT_K
    pk = prime_k(pool_path.parent, "sonnet")
    scores = {}
    for agent in pool.get("agents", []):
        if agent.get("busy") or agent.get("status") == "busy":
            continue
        why = eligibility(agent, est_context, None, pk)
        if why:
            print(f"evict={agent['id']} {why}", file=sys.stderr)
            continue
        scores[agent["id"]] = score(agent, a.task, deps, owns, info)
    print(decide(scores, {ag["id"]: float(ag.get("context_k", 0)) for ag in pool.get("agents", [])}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
