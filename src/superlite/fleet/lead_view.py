"""A plan lead's view of its own run, for `sl status` and fleet (W3.9, from status): plan, task states and one progress line.

`lead_plan(w)` is the run's plan, else the spawn plan when it has tasks, else the newest taskgraph plan written in the
lead's worktree since the spawn, else the spawn plan; `lead_progress(wid, w)` is one compact line (`full=True` prints
every id); `task_title_lines(wid, w)` one `N/M <title> (Tn, state)` line per task. status re-exports every name.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any


def clean_state(sd: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """(pool data, fleet data) with only well-formed entries: a corrupt or oddly shaped file never raises."""
    from superlite.core.stores import fleet as fleet_store
    from superlite.orchestrator import pool
    try:
        pool_data = pool.load(sd / "pool.json")
    except SystemExit:  # corrupt pool.json: status still answers
        pool_data = {}
    agents = pool_data.get("agents")
    pool_data = {"agents": [a for a in agents if isinstance(a, dict)] if isinstance(agents, list) else []}
    fleet = dict(fleet_store.load(sd))
    workers = fleet.get("workers")
    fleet["workers"] = {k: w for k, w in workers.items() if isinstance(w, dict)} if isinstance(workers, dict) else {}
    return pool_data, fleet


def running_map(sd: Path, pool_data: dict[str, Any], fleet: dict[str, Any]) -> dict[str, list[str]]:
    """{task id: [agent ids]} for busy pool agents and busy fleet workers."""
    from superlite.orchestrator import pool
    run = {}
    for ag in pool_data.get("agents", []):
        if ag.get("busy"):
            for t in pool.currents(ag):
                run.setdefault(t, []).append(str(ag.get("id")))
    for wid, w in (fleet.get("workers") or {}).items():
        if w.get("state") == "busy" and w.get("task"):
            for t in str(w["task"]).split(","):
                if t.strip():
                    run.setdefault(t.strip(), []).append(wid)
    return run


def task_states(sd: Path, ids: list[str], pool_data: dict[str, Any], fleet: dict[str, Any]) -> dict[str, str]:
    """{task id: "checkpointed" | "running (W1, ...)" | "held (reason)" | "open"} in the order of ids."""
    from superlite.core.stores import ledger as ledger_store
    from superlite.plan import next_tasks
    ledger = sd / "progress.md"
    done = ledger_store.committed_tasks(ledger)
    held = next_tasks.held_tasks(ledger)
    run = running_map(sd, pool_data, fleet)
    out = {}
    for t in ids:
        if t in done:
            out[t] = "checkpointed"
        elif t in run:
            out[t] = f"running ({', '.join(dict.fromkeys(run[t]))})"
        elif t in held:
            out[t] = f"held ({held[t]})"
        else:
            out[t] = "open"
    return out


def compact_ids(ids: list[str], keep: int) -> str:
    """The first keep ids, then `+N more`."""
    more = [f"+{len(ids) - keep} more"] if len(ids) > keep else []
    return ", ".join(ids[:keep] + more)


def _short_reason(reason: str) -> str:
    """The reason, cut to whole words within 40 characters plus `...`."""
    if len(reason) <= 40:
        return reason or "no reason"
    cut = reason[:41].rfind(" ")
    return reason[:cut if cut > 0 else 40].rstrip() + "..."


def held_summary(held: dict[str, str], keep: int = 3) -> str:
    """`<reason> <count>, ... (ids)` of {task id: reason} in plan order: at most keep reasons and keep ids."""
    counts = {}
    for reason in held.values():
        counts[reason] = counts.get(reason, 0) + 1
    ranked = sorted(counts.items(), key=lambda x: -x[1])  # stable: ties keep first-task order
    parts = [f"{_short_reason(r)} {n}" for r, n in ranked[:keep]]
    rest = len(ranked) - keep
    if rest > 0:
        parts.append(f"+{rest} more reason{'s' if rest > 1 else ''}")
    return f"{', '.join(parts)} ({compact_ids(list(held), keep)})"


def tasks_line(sd: Path, ids: list[str], pool_data: dict[str, Any], fleet: dict[str, Any], full: bool = True) -> str:
    states = task_states(sd, ids, pool_data, fleet)
    groups = {"checkpointed": [], "running": [], "held": [], "open": []}
    for t in ids:
        kind, sep, detail = states[t].partition(" ")
        groups[kind].append(t + sep + detail)
    text = {k: ", ".join(v) for k, v in groups.items()}
    if not full:
        for k in ("checkpointed", "open"):
            text[k] = compact_ids(groups[k], 5)
        held = {t: states[t][len("held ("):-1] for t in ids if states[t].startswith("held (")}
        if held:
            text["held"] = held_summary(held)
    parts = [f"{k} {len(v)}: {text[k]}" for k, v in groups.items() if v]
    return "tasks: " + ("; ".join(parts) if parts else "none")


def _has_tasks(plan: Path) -> bool:
    from superlite.core import plan as core_plan
    try:
        return bool(core_plan.Plan.load(str(plan)).tasks)
    except Exception:  # an unreadable plan has none
        return False


def _written_plan(wt: Path, since: int) -> Path | None:
    """The newest plan with a `%% taskgraph` line under wt's plan folders, modified at or after since (ms)."""
    found = []
    for folder in ("docs/plans", "docs/superpowers/plans"):
        for f in (wt / folder).glob("*.md"):
            if f.name.endswith((".progress.md", ".build-report.md", ".review.md")):
                continue
            try:
                mtime = f.stat().st_mtime
                if mtime * 1000 >= since and any(x.strip() == "%% taskgraph" for x in f.read_text(encoding="utf-8").splitlines()):
                    found.append((mtime, f))
            except (OSError, UnicodeDecodeError):
                continue
    return max(found)[1] if found else None


def lead_plan(w: dict[str, Any]) -> Path | None:
    """The plan a lead builds: its run's, else the spawn plan with tasks, else one it wrote since the spawn, else the spawn plan."""
    from superlite.core import plan as core_plan
    lsd = Path(w.get("lead_sd") or "")
    run = core_plan.run_plan(lsd)
    if run is not None:
        return run
    spawn = Path(str(w["plan"])) if w.get("plan") else None
    if spawn is not None and not spawn.is_file():
        spawn = None
    if spawn is not None and _has_tasks(spawn):
        return spawn
    since = w.get("spawned")
    written = _written_plan(Path(w.get("worktree") or lsd.parent), since) if isinstance(since, int) else None
    return written or spawn


def _live_lead(w: dict[str, Any]) -> Path | None:  # the lead's run folder; None for any other worker
    if w.get("role") != "lead" or w.get("state") not in ("ready", "busy"):
        return None
    lsd = Path(w.get("lead_sd") or "")
    return lsd if lsd.is_dir() else None


def task_title_lines(wid: str, w: dict[str, Any]) -> list[str]:
    """`  N/M <title> (Tn, state)` per task of a live lead's plan; [] for any other worker or without a readable plan."""
    lsd = _live_lead(w)
    if lsd is None:
        return []
    try:
        from superlite.core import plan as core_plan
        plan = lead_plan(w)
        if plan is None:
            return []
        tasks = core_plan.Plan.load(str(plan)).tasks
        states = task_states(lsd, [t.id for t in tasks], *clean_state(lsd))
        return [f"  {i}/{len(tasks)} {t.title} ({t.id}, {states[t.id]})" for i, t in enumerate(tasks, 1)]
    except Exception:  # no line rather than a traceback
        return []


def lead_progress(wid: str, w: dict[str, Any], full: bool = False) -> str | None:
    """One progress line for a live lead worker (#906), read from the lead's own run folder; None for any other worker."""
    lsd = _live_lead(w)
    if lsd is None:
        return None
    wt = w.get("worktree") or lsd.parent
    head = f"lead {wid} {wt}: "
    try:
        from superlite.core import plan as core_plan
        parts = []
        plan = lead_plan(w)
        pool_data, fleet = clean_state(lsd)
        if plan is None:
            parts.append("plan: none yet")
        else:
            try:
                ids = [t.id for t in core_plan.Plan.load(str(plan)).tasks]
            except Exception:  # an unreadable plan is part of the line, never an error
                parts.append(f"plan {plan} (unreadable)")
            else:
                parts.append(f"plan {plan} ({len(ids)} tasks)")
                parts.append(tasks_line(lsd, ids, pool_data, fleet, full=full))
        parts.append(f"workers busy {sum(1 for x in fleet['workers'].values() if x.get('state') == 'busy')}")
        from superlite.plan import review_gap
        rnd = review_gap.round_of(lsd)
        if rnd is not None:
            parts.append(f"final review round {rnd}")
        q = lsd / "question.json"
        is_open = q.is_file() and q.stat().st_mtime * 1000 >= int(w.get("sent") or 0)
        parts.append(f"question: open {q}" if is_open else "question: none")
        review = review_gap.line(lsd)  # spawns
        if review:
            parts.append(review)
        return head + "; ".join(parts)
    except Exception as e:
        return f"{head}progress unreadable ({type(e).__name__})"
