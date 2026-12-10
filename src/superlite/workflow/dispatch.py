#!/usr/bin/env python3
"""Ready tasks and who runs each, in one call: next_tasks + assign for every ready task.

    dispatch.py --plan P [--pool .superlite/pool.json] [--ledger .superlite/progress.md]
                [--committed T1,T2] [--running T3] [--cap 10] [--batch N]

stdout, one line per batch of ready tasks (one agent, one message), longest predicted first, within the cap:
    Tn agent=<id>        clear winner (D11 scoring, margin >= 3); that agent is now taken
    Tn,Tm poll <id>,<id> tie or no signal: relevance-poll these idle agents
    Tn fresh             no eligible idle agent: start a primed implementer
    T0 wave0             synthesized Wave 0 skeleton still pending (`sl wave0`): its own agent, first line;
                         a ledger line `- Ruling: skip T0` silences it
    Tn wave0             the same line for a plan task that is the Wave 0 (wave0.json names it); `- Ruling: skip Tn` silences it
Tasks that busy fleet workers hold (fleet.json on, role implementer, state busy or blocked) count as running (#595),
so a task a worker is on is never offered again; an explicit `--running` replaces that.
In fleet mode a worker fleet.json marks busy is not idle: no agent= line offers it, and pool.json is not written (#553).
Disk (#574): below SUPERLITE_DISK_FLOOR_GB (20) free, exit 3 with stderr `dispatch: BLOCKED: disk: ...` and no stdout;
below SUPERLITE_DISK_WARN_GB (50), stderr `dispatch: disk: WARNING: ...` and dispatch goes on. Each round first sweeps orphaned
Xcode DerivedData, then drops the trees of committed tasks and stopped workers that are not busy
(stderr `dispatch: removed N tree(s) nothing needs: ...`) and the tree of an evicted worker. Only when the pool sits in
`<root>/.superlite/`; `run(..., gate=False)` skips the disk check.
A task with a ledger `- Hold Tn: reason` (and no later `- Release Tn`) is never offered; stderr `held=Tn reason`.
Fleet on: a task sharing a path with a task under a running package review is held (`held=Tn shares P with Tm under package review (Wk)`) until the review's fixes are committed (#1608).
Fleet off: stderr `shares=Tn Tm P: ...` names each offered task that shares a path with a committed one, so the review of Tm waits for Tn to commit (#1608).
A stable.json `fix` task whose only reasons are `depends on unstable X` is offered once every such X is committed.
stderr `unstable=Tn reason; rerun sl plan_tools lint --stable` names each ready task stable.json still holds back.
`--committed` and `--running` take ids separated by commas or spaces; stderr `warning: --committed: T7 is not a task of the plan` per unknown id.
`--committed T0` also opens the stable-split stub owners, as a `- commit T0` ledger line does.
stderr: `evict=<id> <reason>; removed from pool` for each idle agent eligible for none of the ready tasks; each is also removed
from pool.json (`pool.remove`), so no later round offers it and the next run does not evict it again.

Batching: `split.choose` picks how many new implementers and which ready tasks each holds (one tier per
batch, a stable.json `critical_path` task alone, summed context within the tier's max_context_k).
`--batch 1` turns batching off: one task per line.

Defaults when a flag is omitted: `--pool` and `--ledger` live in the run folder of `--plan` once that plan's
`.superlite` holds a run marker (stable.json, prime.md or pool.json; so a coordinator bound to run A still dispatches
run B's plan from B's pool and ledger), else in the folder `state.resolve()` names. Committed tasks come from the ledger's `- commit Tn <sha>`
lines; running tasks are the pool agents' `current` tasks (`Tn` or a batch `Tn,Tm`) not yet committed (busy or not:
a FAILED or BLOCKED task keeps its `current` until commit_task commits it). An agent with
a `current` gets no new task, and no agent appears on two lines of one call (`agent=` or
`poll`). The pool is synced first (`pool.sync`: real context_k, idle_min, busy from the stop
records, baseline_k from the READY reply). The plan is parsed once, in this process. Stdlib only.
"""

from __future__ import annotations
import argparse
import datetime
import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Container, Iterable, Mapping, Sequence

from superlite.workflow import assign as asg  # noqa: E402
from superlite.core.stores import ledger as ledger_store  # noqa: E402
from superlite.orchestrator import routing  # noqa: E402
from superlite.plan import next_tasks as nt  # noqa: E402
from superlite.orchestrator import pool as poolmod  # noqa: E402
from superlite.core import state  # noqa: E402
from superlite.gitops import trees  # noqa: E402
from superlite.core.stores import fleet as fleet_state  # noqa: E402
from superlite.orchestrator import schedule as osched  # noqa: E402
from superlite.orchestrator import plan_ops as pto  # noqa: E402
from superlite.core import plan as core_plan  # noqa: E402
from superlite.plan import graph as plan_graph  # noqa: E402


def prime_k(sl_dir: str | Path, tier: str) -> float:
    return asg.prime_k(sl_dir, tier)


def predictor_prefix_k() -> float:
    """The predictor's fixed context prefix in k tokens (`context.prefix`); 0.0 when it cannot be read."""
    try:
        from superlite.orchestrator import predict  # noqa: E402
        return float(predict.load_coef()["context"]["prefix"]) / 1000
    except Exception:  # noqa: BLE001
        return 0.0


def skip_t0(ledger: str | Path, plan: str | Path | None = None, tid: str = "T0") -> bool:
    if plan is not None:
        if pto.wave0_off(plan):  # `**Wave0:** none` header
            return True
    p = Path(ledger)
    if not p.is_file():
        return False
    pat = re.compile(rf"^(?:- )?Ruling: skip {re.escape(tid)}\b(?!\w)")  # whole id: T1 never matches T10
    return any(pat.match(ln) for ln in p.read_text(encoding="utf-8", errors="replace").splitlines())


def fleet_running(sl_dir: str | Path, committed: Iterable[str] = ()) -> list[str]:
    """Tasks of the busy or blocked implementer workers fleet.json lists (fleet on), minus the committed ones (#595)."""
    if fleet_state is None:
        return []
    data = fleet_state.load(sl_dir)
    if not data.get("on"):
        return []
    out: list[str] = []
    done, here = set(committed), str(Path(sl_dir).resolve())
    workers: dict[str, Any] = data.get("workers") or {}
    for w in workers.values():
        if w.get("state_dir") and str(Path(w["state_dir"]).resolve()) != here:  # moved in from another run: its ids are not ours
            continue
        if w.get("role", "implementer") != "implementer" or w.get("state") not in ("busy", "blocked"):
            continue
        for t in str(w.get("task") or "").split(","):
            t = t.strip()
            if t and t not in done and t not in out:
                out.append(t)
    return out


def running_from_pool(pool: dict[str, Any], committed: Iterable[str] = ()) -> list[str]:
    done = set(committed)
    return [t for ag in pool.get("agents", []) for t in poolmod.currents(ag) if t not in done]


def stable_cp(plan: str, graph: dict[str, list[str]] | None = None, times: dict[str, float] | None = None) -> set[str]:
    """Critical-path task ids: stable.json's `critical_path` when it has one, else simulated from the plan."""
    try:
        saved = json.loads((core_plan.stable_root(plan) / ".superlite" / "stable.json").read_text(encoding="utf-8")).get("critical_path")
        if saved:
            return set(saved)
        if graph and times:  # our stable.json carries no path: compute it
            return set(plan_graph.simulate(times, graph, 1000)["critical_path"])
    except Exception:  # noqa: BLE001 | no path known: no task is held alone for it
        pass
    return set()


def predicted_minutes(plan: str | Path, graph: dict[str, list[str]], info: Mapping[str, dict[str, Any]]) -> dict[str, float]:
    """Per-task minutes: predictor when features exist, else stated Est. time, else default."""
    try:
        args = argparse.Namespace(models=None, coef=None, stated=False)
        times, _ = osched.effective_times(core_plan.Plan.load(str(plan)), graph, args)
        return {t: float(times.get(t) or info.get(t, {}).get("est_time") or nt.DEFAULT_TIME) for t in graph}
    except Exception:  # noqa: BLE001 | fall back to heading times
        return {t: (info[t]["est_time"] if t in info and info[t]["est_time"] is not None
                    else nt.DEFAULT_TIME) for t in graph}


def busy_left_tenths(pool: dict[str, Any], times: Mapping[str, float], committed: Iterable[str] = ()) -> list[int]:
    """Remaining minutes (tenths) for each busy implementer, from its unfinished current tasks."""
    from superlite.plan import split as sp
    done = set(committed)
    out = []
    for ag in pool.get("agents", []):
        cur = [t for t in poolmod.currents(ag) if t not in done]
        if cur:
            out.append(sp.tenths(sum(times.get(t, nt.DEFAULT_TIME) for t in cur)))
    return out


def make_batches(ready: list[str], tier: Callable[[str], str], info: Mapping[str, dict[str, Any]], times: Mapping[str, float], max_ctx: Callable[[str], float], cp: Iterable[str] = (), busy_left: Iterable[int] = (), solo_mode: bool = False) -> list[list[str]]:
    """[[task ids]] from split.choose per tier. `--batch 1` (solo_mode) returns one task per batch."""
    from superlite.plan import split as sp
    if solo_mode or not ready:
        return [[t] for t in ready]
    cp = set(cp)
    by_tier, ext = {}, [t for t in ready if info.get(t, {}).get("repo")]  # external tasks never batch
    ready = [t for t in ready if t not in ext]
    for t in ready:
        by_tier.setdefault(tier(t), []).append(t)
    batches = [[t] for t in ext]
    for tr, ids in by_tier.items():
        ms = [sp.tenths(times.get(t, nt.DEFAULT_TIME)) for t in ids]
        ctx = [int(info.get(t, {}).get("est_context") or asg.DEFAULT_CONTEXT_K) for t in ids]
        ix = {i for i, t in enumerate(ids) if t in cp}
        r = sp.choose(ms, tuple(busy_left), ctx, float(max_ctx(tr)), ix)
        if r is None:
            batches.extend([[t] for t in ids])
            continue
        for group in r[3]:
            batches.append([ids[i] for i in group])
    order = {t: k for k, t in enumerate(ready + ext)}
    batches.sort(key=lambda g: (-sum(times.get(t, nt.DEFAULT_TIME) for t in g), order[g[0]]))  # longest first
    return batches


def external_hints(lines: Iterable[tuple[str, str]], info: Mapping[str, dict[str, Any]]) -> list[str]:
    """One stderr hint per external-repository task among the dispatch lines (tasks is "Tn" or "Tn,Tm")."""
    return [f"external={t} root={info[t]['repo']['root']}: the worker edits its tree (plan_tools external {t}); after DONE run "
            f"plan_tools external {t} --commit, the printed ship: line, then --done, not commit_task"
            for tasks, _ in lines for t in tasks.split(",") if (info.get(t) or {}).get("repo")]


def is_idle(ag: dict[str, Any]) -> bool:
    return not (ag.get("busy") or ag.get("status") == "busy" or ag.get("current"))


def resolve_poll(decision: str, pool: dict[str, Any]) -> str:
    """Fleet mode: 'poll A,B' becomes 'agent=<lowest context_k>' (ties: first listed); other decisions pass through."""
    if not decision.startswith("poll "):
        return decision
    ids = decision[5:].split(",")
    ctx = {ag["id"]: float(ag.get("context_k", 0)) for ag in pool.get("agents", [])}
    best = min(range(len(ids)), key=lambda i: (ctx.get(ids[i], 0), i))
    return "agent=" + ids[best]


def plan_dispatch(plan: str, pool: dict[str, Any], committed: list[str], running: list[str], cap: int, tiers: dict[str, str] | None = None, cfg: dict[str, Any] | None = None, lane_virtual: int = 0, sl_dir: str | Path | None = None, batch: int | None = None, held: Container[str] | None = None) -> tuple[list[tuple[str, str]], dict[str, str]]:
    """[(tasks, decision)] and {agent id: evict reason}; tasks is "Tn" or a batch "Tn,Tm"; `batch=1` forces one
    task per agent, else split.choose packs them. Decision is 'agent=ID tier=T', 'poll IDS tier=T' or
    'fresh tier=T agent=TYPE'. A task only goes to an idle agent of its own tier; the lane tier (haiku) reuses
    an idle eligible lane agent (lowest context, then fewest tasks) with no poll, else starts a fresh one."""
    cfg = cfg or routing.load_cfg()
    graph = nt.taskgraph(plan)
    info = nt.parse_plan(plan)
    if tiers is None:
        try:
            tiers = routing.read_tiers(plan, cfg)  # or a computation
        except Exception:  # no tiers: everything is default-tier
            tiers = {}
    default = cfg.get("default_tier", "sonnet")
    tier = lambda t: tiers.get(t, default)  # noqa: E731
    times = predicted_minutes(plan, graph, info)
    ready_ids = nt.ready_tasks(graph, times, committed, running, cap,  # draft closure
                           nt.taskgraph_full(plan).get("status", {}),
                           nt.stable_filter(plan, committed),  # only stable tasks when .superlite/stable.json exists; T0 committed opens the stub owners
                           held=held)  # held tasks are never offered
    cp = stable_cp(plan, graph, times) if (cfg.get("batch") or {}).get("critical_path_solo", True) else set()
    groups = make_batches(ready_ids, tier, info, times,
                          lambda tr: float(routing.tier_limits(cfg, tr)["max_context_k"]),
                          cp, busy_left_tenths(pool, times, committed), batch == 1)
    members = {",".join(g): g for g in groups}  # batch key -> its tasks
    ready = list(members)  # batches, longest first
    tier_of_task = tier
    tier = lambda u: tier_of_task(members[u][0] if u in members else u)  # noqa: E731 | a batch has one tier
    lane = cfg.get("lane") or {}
    lane_tier = lane.get("tier")
    agents = pool.get("agents", [])
    fleet = bool(fleet_state and sl_dir is not None and fleet_state.is_on(Path(sl_dir)))  # fleet mode never polls
    fleet_busy = set(fleet_state.workers(Path(sl_dir), "busy")) if fleet else set()  # #553: a worker fleet.json marks busy, such as one answering a send --text, is never idle; pool.json stays as it is
    idle = [ag for ag in agents if is_idle(ag) and ag.get("id") not in fleet_busy]
    prefix_k = predictor_prefix_k()
    eligible = {}  # task -> {agent id: score} over eligible idle agents of the task's own tier
    eligible_somewhere = set()
    reasons: dict[str, str] = {}
    for t in ready:
        ms = members[t]
        deps = sorted({d for m in ms for d in graph.get(m, [])})
        owns = [o for m in ms for o in info.get(m, {}).get("owns", [])]
        est_context = sum(info.get(m, {}).get("est_context") or asg.DEFAULT_CONTEXT_K for m in ms)
        reuse_prefix = prefix_k * sum(1 for m in ms if info.get(m, {}).get("est_context"))  # members on the 20k default carry no predictor prefix
        limits = routing.tier_limits(cfg, tier(t))
        eligible[t] = {}
        for ag in idle:
            if routing.agent_tier(ag, cfg) != tier(t):  # strict: never across tiers
                continue
            pk = prime_k(sl_dir, tier(t)) if sl_dir else 0.0
            why = asg.eligibility(ag, est_context, limits, pk, reuse_prefix)
            if why:
                if why.startswith("context over"):  # the numbers behind the reason
                    why += f" ({asg.context_note(ag, est_context, pk, reuse_prefix)})"
                reasons.setdefault(ag["id"], why)
                continue
            eligible_somewhere.add(ag["id"])
            eligible[t][ag["id"]] = asg.score(ag, t, deps, owns, info)

    def rank(t: str) -> int:  # resolve signal first: clear winners, then polls with signal, then none
        d, top = asg.decide(eligible[t]), max(eligible[t].values(), default=0)
        return 0 if d.startswith("agent=") else (1 if top > 0 else 2)

    order = {t: i for i, t in enumerate(ready)}
    taken = set()  # agents on an earlier resolved line (agent= or poll)
    decided: dict[str, str] = {}
    in_lane = [t for t in ready if lane_tier and tier(t) == lane_tier]
    ctx = {ag["id"]: float(ag.get("context_k", 0)) for ag in agents}  # lowest context first
    ntasks = {ag["id"]: len(ag.get("tasks", [])) for ag in agents}  # then fewest tasks done
    for t in sorted((x for x in ready if x not in in_lane), key=lambda x: (rank(x), order[x])):
        scores = {k: v for k, v in eligible[t].items() if k not in taken}
        decision = asg.decide(scores)
        if decision.startswith("agent="):
            taken.add(decision.split("=", 1)[1])
        elif decision == "poll":  # polled agents are reserved too: a poll winner has one task
            decision = "poll " + ",".join(scores)
            if fleet:  # the lowest-context polled agent wins, the others stay free
                decision = resolve_poll(decision, pool)
                taken.add(decision.split("=", 1)[1])
            else:
                taken.update(scores)
        decided[t] = decision
    for t in in_lane:  # the lane: reuse an idle eligible member, no poll; fresh only when none is left
        free = sorted((k for k in eligible[t] if k not in taken), key=lambda k: (ctx.get(k, 0), ntasks.get(k, 0), k))
        if free:
            decided[t] = "agent=" + free[0]
            taken.add(free[0])
        else:  # nothing waits: a fresh lane agent starts this round
            decided[t] = "fresh"
    out: list[tuple[str, str]] = []
    for t in ready:  # lines stay longest first
        if t not in decided:  # waits for a lane agent
            continue
        d = decided[t]
        d += f" tier={tier(t)}" + (f" agent={routing.tier_agent(cfg, tier(t))}" if d == "fresh" else "")
        out.append((t, d))
    evict = {k: v for k, v in reasons.items() if k not in eligible_somewhere}
    return out, evict


def share_lines(lines: Sequence[tuple[str, str]], info: dict[str, dict[str, Any]], committed: Iterable[str], held: Container[str] = ()) -> list[str]:  # stderr `shares=` lines: an offered task sharing a path with a committed one, naming every uncommitted, not ledger-held member of that one's share group (#1608)
    done = set(committed)
    out: list[str] = []
    for tasks, _ in lines:
        for t in nt.csv(tasks):
            if t not in info:
                continue
            mine = nt.task_paths(info, t)
            for c in info:  # plan order
                if c == t or c not in done:
                    continue
                shared = nt.shared_paths(mine, nt.task_paths(info, c))
                if not shared:
                    continue
                members = [m for m in nt.share_group(info, c) if m not in done and m not in held] or [t]  # a held sharer is exempt from the order (#1373)
                many = len(members) > 1
                ln = (f"shares={t} {c} {', '.join(shared)}: review {c} together with {', '.join(members) if many else t} once {', '.join(members) if many else t} "
                      f"{'commit, not while they run' if many else 'commits, not while ' + t + ' runs'}; "
                      f'a review of {c} already running: sl hold {t} --reason "{c} under review" first')
                if ln not in out:
                    out.append(ln)
    return out


def render(lines: Iterable[tuple[str, str]], evict: Mapping[str, str]) -> None:
    for aid, why in evict.items():
        print(f"evict={aid} {why}", file=sys.stderr)
    for t, decision in lines:
        print(f"{t} {decision}")


def tree_root(sd: str | Path) -> Path | None:  # the checkout a run folder `<root>/.superlite` belongs to, else None
    sd = Path(sd).resolve()
    return sd.parent if sd.name == ".superlite" else None


def log_fresh(sd: str | Path, lines: Iterable[tuple[str, str]], now: str | None = None) -> list[str]:  # ids of the primed (fresh) lines, appended to sd/dispatch-log.jsonl; never raises
    ids = [t for tasks, d in lines if d.startswith("fresh") for t in tasks.split(",")]
    if ids:
        try:  # fail open: the log is bookkeeping
            stamp = now or datetime.datetime.now().isoformat(timespec="seconds")
            with open(Path(sd) / "dispatch-log.jsonl", "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps({"time": stamp, "fresh": ids}) + "\n")
        except OSError:
            pass
    return ids


def disk_check(sd: str | Path) -> str:  # "ok" | "warn" | "refuse"; sweeps orphaned DerivedData first, prints the gate line to stderr
    """Free space of the run's checkout (else the run folder) against the floor and warn level (#574)."""
    try:  # best effort: a sweep never blocks dispatch
        trees.sweep_derived_data()
    except Exception:  # noqa: BLE001
        pass
    level, line = trees.disk_gate(tree_root(sd) or sd)
    if level == "refuse":
        print(f"dispatch: BLOCKED: {line}", file=sys.stderr)
    elif level == "warn":
        print(f"dispatch: {line}", file=sys.stderr)
    return level


def reap_trees(sd: str | Path, done: Iterable[str], busy: Iterable[str]) -> list[str]:  # drop the trees of committed tasks and stopped workers that nothing runs in
    root = tree_root(sd)
    if root is None:  # a pool outside a .superlite folder: no tree work
        return []
    dropped = trees.reap(root, set(done), trees.stopped_workers(sd), keep=set(busy))
    if dropped:
        print(f"dispatch: removed {len(dropped)} tree(s) nothing needs: {', '.join(dropped)}", file=sys.stderr)
    return dropped


def run(plan: str, pool_path: str | Path, ledger: str | Path, committed: str | None = None, running: str | None = None, cap: int = 10, batch: int | None = None, gate: bool = True) -> tuple[list[tuple[str, str]], dict[str, str]]:
    """Library entry for commit_task --dispatch; flags left as None take their defaults. `gate` checks the disk
    first: below the floor it returns ([], {}) after the stderr BLOCKED line (main exits 3 before calling with gate=False)."""
    if gate and disk_check(Path(pool_path).parent) == "refuse":
        return [], {}
    pool = poolmod.load(pool_path)
    if Path(pool_path).exists():  # real context_k, idle_min, busy from the stop records; saved only when a value changed
        before = json.dumps(pool, sort_keys=True)
        poolmod.sync(pool, Path(pool_path).parent)
        if json.dumps(pool, sort_keys=True) != before:
            poolmod.save(pool_path, pool)
    graph = nt.taskgraph(plan)
    for flag, value in (("committed", committed), ("running", running)):
        if value is not None:  # only a flag that was given is checked
            nt.warn_unknown(flag, nt.task_ids(value), graph)
    done = nt.task_ids(committed) if committed is not None else sorted(ledger_store.committed_tasks(ledger))
    busy = nt.task_ids(running) if running is not None else running_from_pool(pool, done)
    if running is None:  # the fleet's busy workers run tasks too (#595)
        busy = busy + [t for t in fleet_running(Path(pool_path).parent, done) if t not in busy]
    from superlite.orchestrator import wave0  # noqa: E402 | lazy
    ledger_held = {t: r for t, r in nt.held_tasks(ledger).items() if t not in done}  # a committed task is no longer held
    held = {**nt.review_held(plan, Path(pool_path).parent, done, busy, ledger=ledger), **ledger_held}  # a sharer of a task under package review waits; a ledger hold wins (#1608)
    info = wave0.pending_info(plan) or {}
    wid = info["id"] if isinstance(info.get("id"), str) else None
    w0 = bool(wid) and wid not in done and wid not in busy and wid not in held and not skip_t0(ledger, plan, wid)  # Wave 0 still pending
    busy_p = busy + [wid] if w0 and not info.get("synthetic") else busy  # a plan task that is the Wave 0 is not offered twice
    lines, evict = plan_dispatch(plan, pool, done, busy_p, cap, lane_virtual=1 if w0 else 0, sl_dir=Path(pool_path).parent, batch=batch, held=held)  # see plan_dispatch
    for t, r in held.items():
        print(f"held={t} {r}", file=sys.stderr)
    for hint in external_hints(lines, nt.parse_plan(plan)):
        print(hint, file=sys.stderr)
    nt.print_unstable(nt.stable_blocked(plan, graph, done, busy_p, nt.taskgraph_full(plan).get("status", {}), held))
    gone = drop_evicted(pool_path, evict)  # an evicted agent is never offered by a later round
    evict = {k: (v + "; removed from pool" if k in gone else v) for k, v in evict.items()}  # the evict line says it left the pool (#1564)
    sd = Path(pool_path).parent
    for aid in gone:  # an evicted worker's tree is not needed any more
        root = tree_root(sd)
        if root is not None and not trees.is_busy(root, f"worker-{aid}"):
            trees.drop(root, f"worker-{aid}")
    reap_trees(sd, done, set(busy) | {f"worker-{ag['id']}" for ag in pool.get("agents", []) if not is_idle(ag)})
    if w0 and wid is not None:  # first line, a haiku lane agent
        cfg = routing.load_cfg()
        lt = (cfg.get("lane") or {}).get("tier", "haiku")
        first: tuple[str, str] = (str(wid), f"wave0 tier={lt} agent={routing.tier_agent(cfg, lt)}")
        lines = [first] + lines
    if fleet_state is None or not fleet_state.is_on(Path(pool_path).parent):  # no review record to read: name the order, also for a plan task that is the Wave 0 (#1608)
        for ln in share_lines(lines, nt.parse_plan(plan), done, ledger_held):
            print(ln, file=sys.stderr)
    if tree_root(sd) is not None:  # only a pool in <root>/.superlite/ keeps the log (#804)
        log_fresh(sd, lines)
    return lines, evict


def drop_evicted(pool_path: str | Path, evict: Mapping[str, str]) -> list[str]:
    """Remove every evicted agent that is still idle from pool.json; one atomic save, only when something was removed."""
    if not evict or not Path(pool_path).exists():
        return []
    data = poolmod.load(pool_path)  # fresh read: narrows the window to a concurrent pool edit
    gone: list[str] = [ag["id"] for ag in data.get("agents") or [] if ag.get("id") in evict and is_idle(ag)]  # one made busy since the plan stays
    if [poolmod.remove(data, aid) for aid in gone].count(True):
        poolmod.save(pool_path, data)
    return gone


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--plan")
    ap.add_argument("--pool", help="default: pool.json of the run folder")
    ap.add_argument("--ledger", help="default: progress.md of the run folder")
    ap.add_argument("--committed", help="default: the ledger's commit lines")
    ap.add_argument("--running", help="default: `current` of each busy pool agent")
    ap.add_argument("--cap", type=int, default=10)
    ap.add_argument("--batch", type=int, help="1 = one task per agent (batching off)")
    a = ap.parse_args(argv)
    sd = state.for_plan(a.plan) if a.plan else state.resolve()  # the run folder: --plan's own once started (#178), else the session's
    a.pool = a.pool or str(sd / "pool.json")  # defaults follow the parsed --plan, not the session's binding
    a.ledger = a.ledger or str(sd / "progress.md")
    try:
        plan = str(core_plan.resolve_plan(a.plan)) if a.plan else str(core_plan.run_plan(Path(a.pool).parent) or nt.DEFAULT_PLAN)  # the pool's run folder, as assign does
    except core_plan.PlanError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    from superlite.orchestrator import orchestrator
    blocked = orchestrator.require(plan, "dispatch")  # human mode waits for approval
    if blocked:
        return blocked
    batch = a.batch
    if batch is None:  # the run claimed an experiment (`sl experiment`, #53): its batch
        from superlite.metrics import experiment
        batch = (experiment.for_plan(plan, Path(a.pool).parent) or {}).get("batch")
    if disk_check(Path(a.pool).parent) == "refuse":  # nearly full disk: no dispatch, nothing on stdout (#574)
        return 3
    try:  # a paused budget (spend above the cap) stops new work; the gate fails open (BG)
        from superlite.orchestrator import budget
        paused = budget.gate(plan, str(Path(a.pool).parent))
    except Exception:  # noqa: BLE001
        paused = None
    if paused:  # nothing on stdout
        print(f"dispatch: BLOCKED: {paused}", file=sys.stderr)
        return 3
    lines, evict = run(plan, a.pool, a.ledger, a.committed, a.running, a.cap, batch, gate=False)  # see run
    render(lines, evict)
    known = nt.parse_plan(plan)
    offered = [t for tasks, _ in lines for t in tasks.split(",") if t in known]  # a synthesized T0 is no plan task
    run_sd = core_plan.stable_root(plan) / ".superlite"  # the folder lint --stable reads
    if offered and (run_sd / "stable.json").is_file():  # no lint baseline: nothing to compare, write nothing
        pto.record_sent(run_sd, plan, offered)  # the blocks as offered, for lint --stable (#1315)
    try:  # the budget line when it changed (needs .superlite/metrics.jsonl)
        from superlite.orchestrator import budget
        budget.maybe_print(plan, str(Path(a.pool).parent))
    except Exception:  # noqa: BLE001
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
