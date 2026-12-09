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

# Complexity notation:
# n = tasks in the plan, e = dependency edges, L = plan text size, R = ready tasks returned (<= cap)
# a = agents in the pool, F = files known per agent, o = Owns paths of one task, c = ledger lines
from __future__ import annotations  # O(1)
import argparse  # O(1)
import datetime  # O(1)
import json  # O(1)
import re  # O(1)
import sys  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Callable, Container, Iterable, Mapping, Sequence  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import assign as asg  # noqa: E402 | O(1)
import commit_task as ct  # noqa: E402 | O(1)
import routing  # noqa: E402 | O(1)
import next_tasks as nt  # noqa: E402 | O(1)
import pool as poolmod  # noqa: E402 | O(1)
import state  # noqa: E402 | O(1)
import trees  # noqa: E402 | O(1)
try:  # fleet mode is off when the module is absent | O(1)
    import fleet_state  # noqa: E402 | O(1)
except ImportError:  # O(1)
    fleet_state = None  # O(1)


def prime_k(sl_dir: str | Path, tier: str) -> float:  # O(1)
    return asg.prime_k(sl_dir, tier)  # O(1)


def predictor_prefix_k() -> float:  # O(file)
    """The predictor's fixed context prefix in k tokens (`context.prefix`); 0.0 when it cannot be read."""
    try:  # O(1)
        import predict  # noqa: E402 | O(1)
        return float(predict.load_coef()["context"]["prefix"]) / 1000  # O(file)
    except Exception:  # noqa: BLE001 | O(1)
        return 0.0  # O(1)


def skip_t0(ledger: str | Path, plan: str | Path | None = None, tid: str = "T0") -> bool:  # O(c)
    if plan is not None:  # O(1)
        import plan_tools  # noqa: E402 | O(1) lazy
        if plan_tools.wave0_off(plan):  # `**Wave0:** none` header | O(C)
            return True  # O(1)
    p = Path(ledger)  # O(1)
    if not p.is_file():  # O(1)
        return False  # O(1)
    pat = re.compile(rf"^(?:- )?Ruling: skip {re.escape(tid)}\b(?!\w)")  # whole id: T1 never matches T10 | O(1)
    return any(pat.match(ln) for ln in p.read_text(encoding="utf-8", errors="replace").splitlines())  # O(c)


def fleet_running(sl_dir: str | Path, committed: Iterable[str] = ()) -> list[str]:  # O(w)
    """Tasks of the busy or blocked implementer workers fleet.json lists (fleet on), minus the committed ones (#595)."""
    if fleet_state is None:  # O(1)
        return []  # O(1)
    data = fleet_state.load(sl_dir)  # O(w)
    if not data.get("on"):  # O(1)
        return []  # O(1)
    out: list[str] = []  # O(1)
    done, here = set(committed), str(Path(sl_dir).resolve())  # O(c)
    workers: dict[str, Any] = data.get("workers") or {}  # O(1)
    for w in workers.values():  # O(w) iterations
        if w.get("state_dir") and str(Path(w["state_dir"]).resolve()) != here:  # moved in from another run: its ids are not ours | O(1)
            continue  # O(1)
        if w.get("role", "implementer") != "implementer" or w.get("state") not in ("busy", "blocked"):  # O(1)
            continue  # O(1)
        for t in str(w.get("task") or "").split(","):  # O(tasks)
            t = t.strip()  # O(1)
            if t and t not in done and t not in out:  # O(out)
                out.append(t)  # O(1)
    return out  # O(w)


def running_from_pool(pool: dict[str, Any], committed: Iterable[str] = ()) -> list[str]:  # O(a)
    done = set(committed)  # O(c)
    return [t for ag in pool.get("agents", []) for t in poolmod.currents(ag) if t not in done]  # O(a + tasks)


def stable_cp(plan: str, graph: dict[str, list[str]] | None = None, times: dict[str, float] | None = None) -> set[str]:  # O(stable.json + n*(n + e))
    """Critical-path task ids: stable.json's `critical_path` when it has one, else simulated from the plan."""
    try:  # O(1)
        import plan_tools as pt  # O(1) lazy
        saved = json.loads((pt.stable_root(plan) / ".superlite" / "stable.json").read_text(encoding="utf-8")).get("critical_path")  # O(file)
        if saved:  # O(1)
            return set(saved)  # O(cp)
        if graph and times:  # our stable.json carries no path: compute it | O(n*(n + e))
            return set(pt.simulate(times, graph, 1000)["critical_path"])  # O(n*(n + e))
    except Exception:  # noqa: BLE001 | no path known: no task is held alone for it | O(1)
        pass  # O(1)
    return set()  # O(1)


def predicted_minutes(plan: str | Path, graph: dict[str, list[str]], info: Mapping[str, dict[str, Any]]) -> dict[str, float]:  # O(n * predict)
    """Per-task minutes: predictor when features exist, else stated Est. time, else default."""
    try:  # O(1)
        import plan_tools as pt  # O(1) lazy
        args = argparse.Namespace(models=None, coef=None, stated=False)  # O(1)
        times, _ = pt.effective_times(pt.Plan.load(str(plan)), graph, args)  # O(n * predict)
        return {t: float(times.get(t) or info.get(t, {}).get("est_time") or nt.DEFAULT_TIME) for t in graph}  # O(n)
    except Exception:  # noqa: BLE001 | fall back to heading times | O(1)
        return {t: (info[t]["est_time"] if t in info and info[t]["est_time"] is not None  # O(n)
                    else nt.DEFAULT_TIME) for t in graph}


def busy_left_tenths(pool: dict[str, Any], times: Mapping[str, float], committed: Iterable[str] = ()) -> list[int]:  # O(a * tasks)
    """Remaining minutes (tenths) for each busy implementer, from its unfinished current tasks."""
    import split as sp  # O(1)
    done = set(committed)  # O(c)
    out = []  # O(1)
    for ag in pool.get("agents", []):  # O(a)
        cur = [t for t in poolmod.currents(ag) if t not in done]  # O(tasks)
        if cur:  # O(1)
            out.append(sp.tenths(sum(times.get(t, nt.DEFAULT_TIME) for t in cur)))  # O(tasks)
    return out  # O(a)


def make_batches(ready: list[str], tier: Callable[[str], str], info: Mapping[str, dict[str, Any]], times: Mapping[str, float], max_ctx: Callable[[str], float], cp: Iterable[str] = (), busy_left: Iterable[int] = (), solo_mode: bool = False) -> list[list[str]]:  # O(tiers * packing)
    """[[task ids]] from split.choose per tier. `--batch 1` (solo_mode) returns one task per batch."""
    import split as sp  # O(1)
    if solo_mode or not ready:  # O(1)
        return [[t] for t in ready]  # O(R)
    cp = set(cp)  # O(|cp|)
    by_tier, ext = {}, [t for t in ready if info.get(t, {}).get("repo")]  # external tasks never batch | O(R)
    ready = [t for t in ready if t not in ext]  # O(R)
    for t in ready:  # O(R)
        by_tier.setdefault(tier(t), []).append(t)  # O(1)
    batches = [[t] for t in ext]  # O(R)
    for tr, ids in by_tier.items():  # O(tiers)
        ms = [sp.tenths(times.get(t, nt.DEFAULT_TIME)) for t in ids]  # O(R)
        ctx = [int(info.get(t, {}).get("est_context") or asg.DEFAULT_CONTEXT_K) for t in ids]  # O(R)
        ix = {i for i, t in enumerate(ids) if t in cp}  # O(R)
        r = sp.choose(ms, tuple(busy_left), ctx, float(max_ctx(tr)), ix)  # O(packing)
        if r is None:  # O(1)
            batches.extend([[t] for t in ids])  # O(R)
            continue  # O(1)
        for group in r[3]:  # O(A)
            batches.append([ids[i] for i in group])  # O(|group|)
    order = {t: k for k, t in enumerate(ready + ext)}  # O(R)
    batches.sort(key=lambda g: (-sum(times.get(t, nt.DEFAULT_TIME) for t in g), order[g[0]]))  # longest first | O(R log R)
    return batches  # O(R)


def external_hints(lines: Iterable[tuple[str, str]], info: Mapping[str, dict[str, Any]]) -> list[str]:  # O(R)
    """One stderr hint per external-repository task among the dispatch lines (tasks is "Tn" or "Tn,Tm")."""
    return [f"external={t} root={info[t]['repo']['root']}: the worker edits its tree (plan_tools external {t}); after DONE run "  # O(R)
            f"plan_tools external {t} --commit, the printed ship: line, then --done, not commit_task"  # O(1)
            for tasks, _ in lines for t in tasks.split(",") if (info.get(t) or {}).get("repo")]  # O(R)


def is_idle(ag: dict[str, Any]) -> bool:  # O(1)
    return not (ag.get("busy") or ag.get("status") == "busy" or ag.get("current"))  # O(1)


def resolve_poll(decision: str, pool: dict[str, Any]) -> str:  # O(a)
    """Fleet mode: 'poll A,B' becomes 'agent=<lowest context_k>' (ties: first listed); other decisions pass through."""
    if not decision.startswith("poll "):  # O(1)
        return decision  # O(1)
    ids = decision[5:].split(",")  # O(a)
    ctx = {ag["id"]: float(ag.get("context_k", 0)) for ag in pool.get("agents", [])}  # O(a)
    best = min(range(len(ids)), key=lambda i: (ctx.get(ids[i], 0), i))  # O(a)
    return "agent=" + ids[best]  # O(1)


def plan_dispatch(plan: str, pool: dict[str, Any], committed: list[str], running: list[str], cap: int, tiers: dict[str, str] | None = None, cfg: dict[str, Any] | None = None, lane_virtual: int = 0, sl_dir: str | Path | None = None, batch: int | None = None, held: Container[str] | None = None) -> tuple[list[tuple[str, str]], dict[str, str]]:  # O(L + n + e + packing + R*a*(F + o))
    """[(tasks, decision)] and {agent id: evict reason}; tasks is "Tn" or a batch "Tn,Tm"; `batch=1` forces one
    task per agent, else split.choose packs them. Decision is 'agent=ID tier=T', 'poll IDS tier=T' or
    'fresh tier=T agent=TYPE'. A task only goes to an idle agent of its own tier; the lane tier (haiku) reuses
    an idle eligible lane agent (lowest context, then fewest tasks) with no poll, else starts a fresh one."""
    cfg = cfg or routing.load_cfg()  # O(file)
    graph = nt.taskgraph(plan)  # O(L + n + e), memoized
    info = nt.parse_plan(plan)  # O(L)
    if tiers is None:  # O(1)
        try:  # O(1)
            tiers = routing.read_tiers(plan, cfg)  # O(stable.json) or a computation
        except Exception:  # no tiers: everything is default-tier | O(1)
            tiers = {}  # O(1)
    default = cfg.get("default_tier", "sonnet")  # O(1)
    tier = lambda t: tiers.get(t, default)  # noqa: E731 | O(1)
    times = predicted_minutes(plan, graph, info)  # O(n * predict)
    ready_ids = nt.ready_tasks(graph, times, committed, running, cap,  # O(n*(n + e) + R log R) draft closure
                           nt.taskgraph_full(plan).get("status", {}),  # O(1) memoized
                           nt.stable_filter(plan, committed),  # only stable tasks when .superlite/stable.json exists; T0 committed opens the stub owners
                           held=held)  # held tasks are never offered
    cp = stable_cp(plan, graph, times) if (cfg.get("batch") or {}).get("critical_path_solo", True) else set()  # O(file)
    groups = make_batches(ready_ids, tier, info, times,  # O(packing)
                          lambda tr: float(routing.tier_limits(cfg, tr)["max_context_k"]),
                          cp, busy_left_tenths(pool, times, committed), batch == 1)
    members = {",".join(g): g for g in groups}  # batch key -> its tasks | O(R)
    ready = list(members)  # O(R) batches, longest first
    tier_of_task = tier  # O(1)
    tier = lambda u: tier_of_task(members[u][0] if u in members else u)  # noqa: E731 | a batch has one tier | O(1)
    lane = cfg.get("lane") or {}  # O(1)
    lane_tier = lane.get("tier")  # O(1)
    agents = pool.get("agents", [])  # O(a)
    fleet = bool(fleet_state and sl_dir is not None and fleet_state.is_on(Path(sl_dir)))  # fleet mode never polls | O(1)
    fleet_busy = set(fleet_state.workers(Path(sl_dir), "busy")) if fleet else set()  # #553: a worker fleet.json marks busy, such as one answering a send --text, is never idle; pool.json stays as it is | O(w)
    idle = [ag for ag in agents if is_idle(ag) and ag.get("id") not in fleet_busy]  # O(a)
    prefix_k = predictor_prefix_k()  # O(file)
    eligible = {}  # task -> {agent id: score} over eligible idle agents of the task's own tier | O(1)
    eligible_somewhere = set()  # O(1)
    reasons: dict[str, str] = {}  # O(1)
    for t in ready:  # O(R) iterations
        ms = members[t]  # O(1)
        deps = sorted({d for m in ms for d in graph.get(m, [])})  # O(d)
        owns = [o for m in ms for o in info.get(m, {}).get("owns", [])]  # O(o)
        est_context = sum(info.get(m, {}).get("est_context") or asg.DEFAULT_CONTEXT_K for m in ms)  # O(batch)
        reuse_prefix = prefix_k * sum(1 for m in ms if info.get(m, {}).get("est_context"))  # members on the 20k default carry no predictor prefix | O(batch)
        limits = routing.tier_limits(cfg, tier(t))  # O(1)
        eligible[t] = {}  # O(1)
        for ag in idle:  # O(a) iterations
            if routing.agent_tier(ag, cfg) != tier(t):  # strict: never across tiers | O(1)
                continue  # O(1)
            pk = prime_k(sl_dir, tier(t)) if sl_dir else 0.0  # O(1)
            why = asg.eligibility(ag, est_context, limits, pk, reuse_prefix)  # O(1)
            if why:  # O(1)
                if why.startswith("context over"):  # the numbers behind the reason | O(1)
                    why += f" ({asg.context_note(ag, est_context, pk, reuse_prefix)})"  # O(1)
                reasons.setdefault(ag["id"], why)  # O(1)
                continue  # O(1)
            eligible_somewhere.add(ag["id"])  # O(1)
            eligible[t][ag["id"]] = asg.score(ag, t, deps, owns, info)  # O(F + o*F)

    def rank(t: str) -> int:  # resolve signal first: clear winners, then polls with signal, then none | O(a log a)
        d, top = asg.decide(eligible[t]), max(eligible[t].values(), default=0)  # O(a log a)
        return 0 if d.startswith("agent=") else (1 if top > 0 else 2)  # O(1)

    order = {t: i for i, t in enumerate(ready)}  # O(R)
    taken = set()  # agents on an earlier resolved line (agent= or poll) | O(1)
    decided: dict[str, str] = {}  # O(1)
    in_lane = [t for t in ready if lane_tier and tier(t) == lane_tier]  # O(R)
    ctx = {ag["id"]: float(ag.get("context_k", 0)) for ag in agents}  # lowest context first | O(a)
    ntasks = {ag["id"]: len(ag.get("tasks", [])) for ag in agents}  # then fewest tasks done | O(a)
    for t in sorted((x for x in ready if x not in in_lane), key=lambda x: (rank(x), order[x])):  # O(R log R + R*a log a)
        scores = {k: v for k, v in eligible[t].items() if k not in taken}  # O(a)
        decision = asg.decide(scores)  # O(a log a)
        if decision.startswith("agent="):  # O(1)
            taken.add(decision.split("=", 1)[1])  # O(1)
        elif decision == "poll":  # polled agents are reserved too: a poll winner has one task | O(1)
            decision = "poll " + ",".join(scores)  # O(a)
            if fleet:  # the lowest-context polled agent wins, the others stay free | O(a)
                decision = resolve_poll(decision, pool)  # O(a)
                taken.add(decision.split("=", 1)[1])  # O(1)
            else:  # O(1)
                taken.update(scores)  # O(a)
        decided[t] = decision  # O(1)
    for t in in_lane:  # the lane: reuse an idle eligible member, no poll; fresh only when none is left | O(R*a)
        free = sorted((k for k in eligible[t] if k not in taken), key=lambda k: (ctx.get(k, 0), ntasks.get(k, 0), k))  # O(a log a)
        if free:  # O(1)
            decided[t] = "agent=" + free[0]  # O(1)
            taken.add(free[0])  # O(1)
        else:  # nothing waits: a fresh lane agent starts this round | O(1)
            decided[t] = "fresh"  # O(1)
    out: list[tuple[str, str]] = []  # O(1)
    for t in ready:  # O(R) lines stay longest first
        if t not in decided:  # waits for a lane agent | O(1)
            continue  # O(1)
        d = decided[t]  # O(1)
        d += f" tier={tier(t)}" + (f" agent={routing.tier_agent(cfg, tier(t))}" if d == "fresh" else "")  # O(1)
        out.append((t, d))  # O(1)
    evict = {k: v for k, v in reasons.items() if k not in eligible_somewhere}  # O(a)
    return out, evict  # O(1)


def share_lines(lines: Sequence[tuple[str, str]], info: dict[str, dict[str, Any]], committed: Iterable[str], held: Container[str] = ()) -> list[str]:  # O(R * n * (n^2 * f^2)) | stderr `shares=` lines: an offered task sharing a path with a committed one, naming every uncommitted, not ledger-held member of that one's share group (#1608)
    done = set(committed)  # O(c)
    out: list[str] = []  # O(1)
    for tasks, _ in lines:  # O(R)
        for t in nt.csv(tasks):  # O(batch)
            if t not in info:  # O(1)
                continue  # O(1)
            mine = nt.task_paths(info, t)  # O(len body)
            for c in info:  # plan order | O(n)
                if c == t or c not in done:  # O(1)
                    continue  # O(1)
                shared = nt.shared_paths(mine, nt.task_paths(info, c))  # O(f^2)
                if not shared:  # O(1)
                    continue  # O(1)
                members = [m for m in nt.share_group(info, c) if m not in done and m not in held] or [t]  # a held sharer is exempt from the order (#1373) | O(n^2 * f^2)
                many = len(members) > 1  # O(1)
                ln = (f"shares={t} {c} {', '.join(shared)}: review {c} together with {', '.join(members) if many else t} once {', '.join(members) if many else t} "  # O(f)
                      f"{'commit, not while they run' if many else 'commits, not while ' + t + ' runs'}; "  # O(1)
                      f'a review of {c} already running: sl hold {t} --reason "{c} under review" first')  # O(1)
                if ln not in out:  # O(R)
                    out.append(ln)  # O(1)
    return out  # O(R)


def render(lines: Iterable[tuple[str, str]], evict: Mapping[str, str]) -> None:  # O(R + a)
    for aid, why in evict.items():  # O(a) iterations
        print(f"evict={aid} {why}", file=sys.stderr)  # O(1)
    for t, decision in lines:  # O(R) iterations
        print(f"{t} {decision}")  # O(1)


def tree_root(sd: str | Path) -> Path | None:  # the checkout a run folder `<root>/.superlite` belongs to, else None | O(1)
    sd = Path(sd).resolve()  # O(1)
    return sd.parent if sd.name == ".superlite" else None  # O(1)


def log_fresh(sd: str | Path, lines: Iterable[tuple[str, str]], now: str | None = None) -> list[str]:  # ids of the primed (fresh) lines, appended to sd/dispatch-log.jsonl; never raises | O(R)
    ids = [t for tasks, d in lines if d.startswith("fresh") for t in tasks.split(",")]  # O(R)
    if ids:  # O(1)
        try:  # fail open: the log is bookkeeping | O(1)
            stamp = now or datetime.datetime.now().isoformat(timespec="seconds")  # O(1)
            with open(Path(sd) / "dispatch-log.jsonl", "a", encoding="utf-8", newline="\n") as f:  # O(1)
                f.write(json.dumps({"time": stamp, "fresh": ids}) + "\n")  # O(ids)
        except OSError:  # O(1)
            pass  # O(1)
    return ids  # O(1)


def disk_check(sd: str | Path) -> str:  # "ok" | "warn" | "refuse"; sweeps orphaned DerivedData first, prints the gate line to stderr | O(folders + files)
    """Free space of the run's checkout (else the run folder) against the floor and warn level (#574)."""
    try:  # best effort: a sweep never blocks dispatch | O(1)
        trees.sweep_derived_data()  # O(folders + files)
    except Exception:  # noqa: BLE001 | O(1)
        pass  # O(1)
    level, line = trees.disk_gate(tree_root(sd) or sd)  # O(1)
    if level == "refuse":  # O(1)
        print(f"dispatch: BLOCKED: {line}", file=sys.stderr)  # O(1)
    elif level == "warn":  # O(1)
        print(f"dispatch: {line}", file=sys.stderr)  # O(1)
    return level  # O(1)


def reap_trees(sd: str | Path, done: Iterable[str], busy: Iterable[str]) -> list[str]:  # drop the trees of committed tasks and stopped workers that nothing runs in | O(T) + drops
    root = tree_root(sd)  # O(1)
    if root is None:  # a pool outside a .superlite folder: no tree work | O(1)
        return []  # O(1)
    dropped = trees.reap(root, set(done), trees.stopped_workers(sd), keep=set(busy))  # O(T)
    if dropped:  # O(1)
        print(f"dispatch: removed {len(dropped)} tree(s) nothing needs: {', '.join(dropped)}", file=sys.stderr)  # O(1)
    return dropped  # O(1)


def run(plan: str, pool_path: str | Path, ledger: str | Path, committed: str | None = None, running: str | None = None, cap: int = 10, batch: int | None = None, gate: bool = True) -> tuple[list[tuple[str, str]], dict[str, str]]:  # O(c + L + n + e + R*a*(F + o))
    """Library entry for commit_task --dispatch; flags left as None take their defaults. `gate` checks the disk
    first: below the floor it returns ([], {}) after the stderr BLOCKED line (main exits 3 before calling with gate=False)."""
    if gate and disk_check(Path(pool_path).parent) == "refuse":  # O(folders + files)
        return [], {}  # O(1)
    pool = poolmod.load(pool_path)  # O(pool bytes)
    if Path(pool_path).exists():  # real context_k, idle_min, busy from the stop records; saved only when a value changed | O(a*m + a*T)
        before = json.dumps(pool, sort_keys=True)  # O(pool bytes)
        poolmod.sync(pool, Path(pool_path).parent)  # O(a*m + a*T)
        if json.dumps(pool, sort_keys=True) != before:  # O(pool bytes)
            poolmod.save(pool_path, pool)  # O(pool bytes) atomic
    graph = nt.taskgraph(plan)  # O(L + n + e), memoized
    for flag, value in (("committed", committed), ("running", running)):  # O(1)
        if value is not None:  # only a flag that was given is checked | O(ids)
            nt.warn_unknown(flag, nt.task_ids(value), graph)  # O(ids)
    done = nt.task_ids(committed) if committed is not None else sorted(ct.committed_tasks(ledger))  # O(c)
    busy = nt.task_ids(running) if running is not None else running_from_pool(pool, done)  # O(a)
    if running is None:  # the fleet's busy workers run tasks too (#595) | O(w)
        busy = busy + [t for t in fleet_running(Path(pool_path).parent, done) if t not in busy]  # O(w * busy)
    import wave0  # noqa: E402 | O(1) lazy
    ledger_held = {t: r for t, r in nt.held_tasks(ledger).items() if t not in done}  # a committed task is no longer held | O(c)
    held = {**nt.review_held(plan, Path(pool_path).parent, done, busy, ledger=ledger), **ledger_held}  # a sharer of a task under package review waits; a ledger hold wins (#1608) | O(L + w * n * f^2)
    info = wave0.pending_info(plan) or {}  # O(1) file read
    wid = info["id"] if isinstance(info.get("id"), str) else None  # O(1)
    w0 = bool(wid) and wid not in done and wid not in busy and wid not in held and not skip_t0(ledger, plan, wid)  # Wave 0 still pending | O(c)
    busy_p = busy + [wid] if w0 and not info.get("synthetic") else busy  # a plan task that is the Wave 0 is not offered twice | O(busy)
    lines, evict = plan_dispatch(plan, pool, done, busy_p, cap, lane_virtual=1 if w0 else 0, sl_dir=Path(pool_path).parent, batch=batch, held=held)  # see plan_dispatch
    for t, r in held.items():  # O(h)
        print(f"held={t} {r}", file=sys.stderr)  # O(1)
    for hint in external_hints(lines, nt.parse_plan(plan)):  # O(R)
        print(hint, file=sys.stderr)  # O(1)
    nt.print_unstable(nt.stable_blocked(plan, graph, done, busy_p, nt.taskgraph_full(plan).get("status", {}), held))  # O(n + e + S)
    gone = drop_evicted(pool_path, evict)  # an evicted agent is never offered by a later round | O(pool bytes)
    evict = {k: (v + "; removed from pool" if k in gone else v) for k, v in evict.items()}  # the evict line says it left the pool (#1564) | O(len evict)
    sd = Path(pool_path).parent  # O(1)
    for aid in gone:  # an evicted worker's tree is not needed any more | O(len gone)
        root = tree_root(sd)  # O(1)
        if root is not None and not trees.is_busy(root, f"worker-{aid}"):  # O(1)
            trees.drop(root, f"worker-{aid}")  # O(tree size)
    reap_trees(sd, done, set(busy) | {f"worker-{ag['id']}" for ag in pool.get("agents", []) if not is_idle(ag)})  # O(T)
    if w0 and wid is not None:  # first line, a haiku lane agent | O(R)
        cfg = routing.load_cfg()  # O(file)
        lt = (cfg.get("lane") or {}).get("tier", "haiku")  # O(1)
        first: tuple[str, str] = (str(wid), f"wave0 tier={lt} agent={routing.tier_agent(cfg, lt)}")  # O(1)
        lines = [first] + lines  # O(R)
    if fleet_state is None or not fleet_state.is_on(Path(pool_path).parent):  # no review record to read: name the order, also for a plan task that is the Wave 0 (#1608) | O(1)
        for ln in share_lines(lines, nt.parse_plan(plan), done, ledger_held):  # O(R * n * f^2)
            print(ln, file=sys.stderr)  # O(1)
    if tree_root(sd) is not None:  # only a pool in <root>/.superlite/ keeps the log (#804) | O(R)
        log_fresh(sd, lines)  # O(R)
    return lines, evict  # O(R)


def drop_evicted(pool_path: str | Path, evict: Mapping[str, str]) -> list[str]:  # O(pool bytes + a*len(evict))
    """Remove every evicted agent that is still idle from pool.json; one atomic save, only when something was removed."""
    if not evict or not Path(pool_path).exists():  # O(1)
        return []  # O(1)
    data = poolmod.load(pool_path)  # fresh read: narrows the window to a concurrent pool edit | O(pool bytes)
    gone: list[str] = [ag["id"] for ag in data.get("agents") or [] if ag.get("id") in evict and is_idle(ag)]  # one made busy since the plan stays | O(a)
    if [poolmod.remove(data, aid) for aid in gone].count(True):  # O(a*len(gone))
        poolmod.save(pool_path, data)  # O(pool bytes) atomic
    return gone  # O(1)


def main(argv: Sequence[str] | None = None) -> int:  # O(c + L + n + e + R*a*(F + o))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])  # O(1)
    ap.add_argument("--plan")  # O(1)
    ap.add_argument("--pool", help="default: pool.json of the run folder")  # O(1)
    ap.add_argument("--ledger", help="default: progress.md of the run folder")  # O(1)
    ap.add_argument("--committed", help="default: the ledger's commit lines")  # O(1)
    ap.add_argument("--running", help="default: `current` of each busy pool agent")  # O(1)
    ap.add_argument("--cap", type=int, default=10)  # O(1)
    ap.add_argument("--batch", type=int, help="1 = one task per agent (batching off)")  # O(1)
    a = ap.parse_args(argv)  # O(1)
    sd = state.for_plan(a.plan) if a.plan else state.resolve()  # the run folder: --plan's own once started (#178), else the session's | O(d)
    a.pool = a.pool or str(sd / "pool.json")  # defaults follow the parsed --plan, not the session's binding | O(1)
    a.ledger = a.ledger or str(sd / "progress.md")  # O(1)
    import plan_tools as pt  # O(1)
    try:  # O(1)
        plan = str(pt.resolve_plan(a.plan)) if a.plan else str(pt.run_plan(Path(a.pool).parent) or nt.DEFAULT_PLAN)  # the pool's run folder, as assign does | O(d)
    except pt.PlanError as e:  # O(1)
        print(f"error: {e}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    import orchestrator  # O(1)
    blocked = orchestrator.require(plan, "dispatch")  # human mode waits for approval | O(file)
    if blocked:  # O(1)
        return blocked  # O(1)
    batch = a.batch  # O(1)
    if batch is None:  # the run claimed an experiment (`sl experiment`, #53): its batch | O(f)
        import experiment  # O(1)
        batch = (experiment.for_plan(plan, Path(a.pool).parent) or {}).get("batch")  # O(f)
    if disk_check(Path(a.pool).parent) == "refuse":  # nearly full disk: no dispatch, nothing on stdout (#574) | O(folders + files)
        return 3  # O(1)
    try:  # a paused budget (spend above the cap) stops new work; the gate fails open (BG) | O(compute)
        import budget  # O(1)
        paused = budget.gate(plan, str(Path(a.pool).parent))  # O(compute)
    except Exception:  # noqa: BLE001 | O(1)
        paused = None  # O(1)
    if paused:  # nothing on stdout | O(1)
        print(f"dispatch: BLOCKED: {paused}", file=sys.stderr)  # O(1)
        return 3  # O(1)
    lines, evict = run(plan, a.pool, a.ledger, a.committed, a.running, a.cap, batch, gate=False)  # see run
    render(lines, evict)  # O(R + a)
    known = nt.parse_plan(plan)  # O(L)
    offered = [t for tasks, _ in lines for t in tasks.split(",") if t in known]  # a synthesized T0 is no plan task | O(R)
    run_sd = pt.stable_root(plan) / ".superlite"  # the folder lint --stable reads | O(d)
    if offered and (run_sd / "stable.json").is_file():  # no lint baseline: nothing to compare, write nothing | O(1)
        pt.record_sent(run_sd, plan, offered)  # the blocks as offered, for lint --stable (#1315) | O(L)
    try:  # the budget line when it changed (needs .superlite/metrics.jsonl) | O(compute)
        import budget  # O(1)
        budget.maybe_print(plan, str(Path(a.pool).parent))  # O(compute)
    except Exception:  # noqa: BLE001 | O(1)
        pass  # O(1)
    return 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
