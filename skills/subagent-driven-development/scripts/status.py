#!/usr/bin/env python3
"""`sl status`: the run state in one screen.

    status.py [--plan P]

P is a plan file or a run folder (default: the current run folder). Lines, in order: run folder and owner;
orchestrator mode; plan and its task count (a backlog main without a plan: one `backlog: ...` line, and no budget or after-a-crash line); tasks (checkpointed, running, held, open); fleet workers;
budget; last test run; the commits after the last final review when there are any (#1384); one `full run waiting: ...` line per waiting full run; and `after a crash: sl orchestrator resume ...` while a pool agent or fleet worker is
busy. Exit 0. Stdlib only.

Library for `sl run active` (#671): `busy_ids(sd)` lists the busy pool agent and fleet worker ids of a state folder;
`active(sd)` builds the run report (kind plan run, backlog main or lead; markers; worktrees of running batches with
their busy ids; the files hidden checkpoints hold); `active_lines(report)` prints it as text lines.

Library for leads (#906, #1384): `lead_plan(w)` is the run's plan, else the spawn plan when it has tasks, else the newest
taskgraph plan written in the lead's worktree since the spawn, else the spawn plan; `lead_progress(wid, w)` is one line;
`lead_progress` is compact (held tasks counted per reason, few ids; #1453) and `full=True` prints every id;
`task_title_lines(wid, w)` one `N/M <title> (Tn, state)` line per task; `task_states(sd, ids, pool, fleet)` the states.
`lead_lines(sd, fleet)` (#1425): one `lead Wn <state>: last status ...; report ...; worktree ...; plan ...` line per plan lead, last in `sl status`;
without a plan or backlog, a main running plan leads prints no `plan: none found`, budget or after-a-crash line.
"""
# Complexity notation:
# t = tasks in the plan, a = pool agents, w = fleet workers, L = ledger lines
from __future__ import annotations  # O(1)
from collections.abc import Callable  # O(1)
from typing import Any  # O(1)
import argparse  # O(1)
import json  # O(1)
import os  # O(1)
import time  # O(1)
import sys  # O(1)
from pathlib import Path  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)


def owner_text(sd: Path) -> str:  # O(1)
    import state  # O(1)
    own = state.owner(sd)  # O(1)
    if own is None:  # O(1)
        return "none"  # O(1)
    return "this session" if own == state.session_id() else f"session {own}"  # O(1)


def clean_state(sd: Path) -> tuple[dict[str, Any], dict[str, Any]]:  # O(a + w)
    """(pool data, fleet data) with only well-formed entries: a corrupt or oddly shaped file never raises."""
    import fleet_state  # O(1)
    import pool  # O(1)
    try:  # O(1)
        pool_data = pool.load(sd / "pool.json")  # O(pool bytes)
    except SystemExit:  # corrupt pool.json: status still answers | O(1)
        pool_data = {}  # O(1)
    agents = pool_data.get("agents")  # O(1)
    pool_data = {"agents": [a for a in agents if isinstance(a, dict)] if isinstance(agents, list) else []}  # O(a)
    fleet = dict(fleet_state.load(sd))  # O(w)
    workers = fleet.get("workers")  # O(1)
    fleet["workers"] = {k: w for k, w in workers.items() if isinstance(w, dict)} if isinstance(workers, dict) else {}  # O(w)
    return pool_data, fleet  # O(1)


def busy_ids(sd: Path) -> list[str]:  # O(a + w)
    """Ids of busy pool agents (file order), then busy fleet workers; duplicates dropped; bad files give none."""
    pool_data, fleet = clean_state(Path(sd))  # O(a + w)
    ids = [str(a.get("id")) for a in pool_data["agents"] if a.get("busy")]  # O(a)
    ids += [str(k) for k, w in fleet["workers"].items() if w.get("state") == "busy"]  # O(w)
    return list(dict.fromkeys(ids))  # O(a + w)


def _active_batches(p: Path) -> list[dict[str, Any]]:  # O(b)
    """The running or needs_decision batches (dicts) of the backlog.json at p; missing or corrupt: none."""
    import backlog_state  # O(1)
    batches = backlog_state.load(p).get("batches")  # O(size)
    return [b for b in batches if isinstance(b, dict) and b.get("state") in backlog_state.ACTIVE] \
        if isinstance(batches, list) else []  # O(b)


def active(sd: Path) -> dict[str, Any]:  # O(a + w + b + files)
    """The run report of state folder sd (keys: active, kind, state_dir, markers, batch, worktrees,
    checkpoint_files, edited_after_checkpoint)."""
    import autocommit  # O(1)
    import backlog_state  # O(1)
    import state  # O(1)
    sd = Path(sd)  # O(1)
    root = state.git_root(sd) or state._abs(sd).parent  # O(d)
    own_file = _active_batches(sd / "backlog.json")  # O(b)
    markers = state.run_markers(sd)  # O(1)
    import pool  # O(1)
    try:  # a corrupt pool.json is no live run marker | O(1)
        pool.load(sd / "pool.json")  # O(pool bytes)
    except SystemExit:  # O(1)
        markers = [m for m in markers if m != "pool.json"]  # O(1)
    markers += ["backlog.json"] if own_file else []  # O(1)
    lead = None  # O(1)
    try:  # O(1)
        main = backlog_state.main_root(root)  # O(1)
        if main != root.resolve():  # O(1)
            for b in _active_batches(backlog_state.path(main)):  # O(b) iterations
                wt = b.get("worktree")  # O(1)
                if wt and Path(str(wt)).resolve() == root.resolve():  # O(1)
                    lead = b  # O(1)
                    break  # O(1)
    except (RuntimeError, OSError):  # O(1)
        pass  # O(1)
    first = {"path": str(root), "batch": lead.get("id") if lead else None, "state": lead.get("state") if lead else None,
             "busy": busy_ids(sd)}  # O(a + w)
    trees = [first]  # O(1)
    for b in own_file:  # O(b) iterations
        wt = str(b.get("worktree") or "")  # O(1)
        trees.append({"path": wt, "batch": b.get("id"), "state": b.get("state"),
                      "busy": busy_ids(Path(wt) / ".superlite") if wt else []})  # O(a + w)
    kind = "lead" if lead else "backlog main" if own_file else "plan run" if markers or first["busy"] else None  # O(1)
    held = autocommit.held_files(root)  # O(files)
    return {"active": kind is not None, "kind": kind, "state_dir": str(state._abs(sd)), "markers": markers,
            "batch": lead.get("id") if lead else None, "worktrees": trees, "checkpoint_files": held["covered"],
            "edited_after_checkpoint": held["edited"]}  # O(1)


def _count_lines(label: str, files: list[str]) -> str:  # O(n)
    more = f" (+{len(files) - 10} more)" if len(files) > 10 else ""  # O(1)
    return f"{label}: {len(files)}: {', '.join(files[:10])}{more}"  # O(1)


def active_lines(report: dict[str, Any]) -> list[str]:  # O(worktrees + files)
    """The text lines of an `active` report."""
    out: list[str]  # O(1)
    if not report["active"]:  # O(1)
        out = [f"run active: none in {report['state_dir']}"]  # O(1)
    else:  # O(1)
        head = f"run active: {report['kind']}" + (f" {report['batch']}" if report["kind"] == "lead" else "")  # O(1)
        head += f" in {report['state_dir']}"  # O(1)
        if report["markers"]:  # O(1)
            head += "; markers: " + ", ".join(report["markers"])  # O(m)
        out = [head]  # O(1)
        for i, w in enumerate(report["worktrees"]):  # O(worktrees) iterations
            label = "this checkout" if i == 0 else f"{w['batch']} {w['state']}"  # O(1)
            busy = "busy " + ", ".join(w["busy"]) if w["busy"] else "no busy workers"  # O(b)
            out.append(f"worktree {w['path']} ({label}): {busy}")  # O(1)
    if report["checkpoint_files"]:  # O(1)
        out.append(_count_lines("checkpoint files", report["checkpoint_files"]))  # O(n)
    if report["edited_after_checkpoint"]:  # O(1)
        out.append(_count_lines("edited after checkpoint", report["edited_after_checkpoint"]))  # O(n)
    return out  # O(1)


def running_map(sd: Path, pool_data: dict[str, Any], fleet: dict[str, Any]) -> dict[str, list[str]]:  # O(a + w)
    """{task id: [agent ids]} for busy pool agents and busy fleet workers."""
    import pool  # O(1)
    run = {}  # O(1)
    for ag in pool_data.get("agents", []):  # O(a) iterations
        if ag.get("busy"):  # O(1)
            for t in pool.currents(ag):  # O(len current)
                run.setdefault(t, []).append(str(ag.get("id")))  # O(1)
    for wid, w in (fleet.get("workers") or {}).items():  # O(w) iterations
        if w.get("state") == "busy" and w.get("task"):  # O(1)
            for t in str(w["task"]).split(","):  # O(len)
                if t.strip():  # O(1)
                    run.setdefault(t.strip(), []).append(wid)  # O(1)
    return run  # O(1)


def task_states(sd: Path, ids: list[str], pool_data: dict[str, Any], fleet: dict[str, Any]) -> dict[str, str]:  # O(t + L + a + w)
    """{task id: "checkpointed" | "running (W1, ...)" | "held (reason)" | "open"} in the order of ids."""
    import commit_task  # O(1)
    import next_tasks  # O(1)
    ledger = sd / "progress.md"  # O(1)
    done = commit_task.committed_tasks(ledger)  # O(L)
    held = next_tasks.held_tasks(ledger)  # O(L)
    run = running_map(sd, pool_data, fleet)  # O(a + w)
    out = {}  # O(1)
    for t in ids:  # O(t) iterations
        if t in done:  # O(1)
            out[t] = "checkpointed"  # O(1)
        elif t in run:  # O(1)
            out[t] = f"running ({', '.join(dict.fromkeys(run[t]))})"  # O(agents)
        elif t in held:  # O(1)
            out[t] = f"held ({held[t]})"  # O(1)
        else:  # O(1)
            out[t] = "open"  # O(1)
    return out  # O(1)


def compact_ids(ids: list[str], keep: int) -> str:  # O(keep)
    """The first keep ids, then `+N more`."""
    more = [f"+{len(ids) - keep} more"] if len(ids) > keep else []  # O(1)
    return ", ".join(ids[:keep] + more)  # O(keep)


def _short_reason(reason: str) -> str:  # O(len)
    """The reason, cut to whole words within 40 characters plus `...`."""
    if len(reason) <= 40:  # O(1)
        return reason or "no reason"  # O(1)
    cut = reason[:41].rfind(" ")  # O(1)
    return reason[:cut if cut > 0 else 40].rstrip() + "..."  # O(1)


def held_summary(held: dict[str, str], keep: int = 3) -> str:  # O(h log h)
    """`<reason> <count>, ... (ids)` of {task id: reason} in plan order: at most keep reasons and keep ids."""
    counts = {}  # O(1)
    for reason in held.values():  # O(h) iterations
        counts[reason] = counts.get(reason, 0) + 1  # O(1)
    ranked = sorted(counts.items(), key=lambda x: -x[1])  # stable: ties keep first-task order | O(h log h)
    parts = [f"{_short_reason(r)} {n}" for r, n in ranked[:keep]]  # O(keep)
    rest = len(ranked) - keep  # O(1)
    if rest > 0:  # O(1)
        parts.append(f"+{rest} more reason{'s' if rest > 1 else ''}")  # O(1)
    return f"{', '.join(parts)} ({compact_ids(list(held), keep)})"  # O(h)


def tasks_line(sd: Path, ids: list[str], pool_data: dict[str, Any], fleet: dict[str, Any], full: bool = True) -> str:  # O(t + L + a + w)
    states = task_states(sd, ids, pool_data, fleet)  # O(t + L + a + w)
    groups = {"checkpointed": [], "running": [], "held": [], "open": []}  # O(1)
    for t in ids:  # O(t) iterations
        kind, sep, detail = states[t].partition(" ")  # O(len)
        groups[kind].append(t + sep + detail)  # O(len)
    text = {k: ", ".join(v) for k, v in groups.items()}  # O(t)
    if not full:  # O(1)
        for k in ("checkpointed", "open"):  # O(1) iterations
            text[k] = compact_ids(groups[k], 5)  # O(1)
        held = {t: states[t][len("held ("):-1] for t in ids if states[t].startswith("held (")}  # O(t)
        if held:  # O(1)
            text["held"] = held_summary(held)  # O(h log h)
    parts = [f"{k} {len(v)}: {text[k]}" for k, v in groups.items() if v]  # O(t)
    return "tasks: " + ("; ".join(parts) if parts else "none")  # O(t)


def fleet_line(fleet: dict[str, Any]) -> str:  # O(w)
    if not fleet.get("on"):  # O(1)
        return "fleet: off"  # O(1)
    live: list[str] = []  # O(1)
    stopped: list[str] = []  # O(1)
    for wid, w in (fleet.get("workers") or {}).items():  # O(w) iterations
        if w.get("state") == "stopped":  # O(1)
            stopped.append(wid)  # O(1)
            continue  # O(1)
        agent = str(w.get("agent") or "?").replace("superlite:", "", 1)  # O(1)
        task = f" {w['task']}" if w.get("task") else ""  # O(1)
        live.append(f"{wid} {agent} {w.get('state')}{task}")  # O(1)
    line = "fleet: on; " + (", ".join(live) if live else "no workers")  # O(w)
    return line + (f"; stopped: {', '.join(stopped)}" if stopped else "")  # O(w)


def budget_line(sd: Path, plan: str | Path | None) -> str:  # O(budget)
    import budget  # O(1)
    if plan is None:  # O(1)
        return "budget: no plan"  # O(1)
    if not (sd / "metrics.jsonl").is_file():  # O(1)
        return "budget: no metrics yet"  # O(1)
    try:  # O(1)
        return budget.line(budget.compute(str(plan), str(sd)))  # O(budget)
    except Exception as e:  # O(1)
        return f"budget: unavailable ({type(e).__name__}: {e})"  # O(1)


def pid_alive(pid: int) -> bool:  # O(1)
    if pid <= 0:  # a group or broadcast target, not a process | O(1)
        return False  # O(1)
    try:  # O(1)
        os.kill(pid, 0)  # O(1) signal syscall
    except PermissionError:  # alive, not ours | O(1)
        return True  # O(1)
    except (OSError, ValueError, OverflowError):  # O(1)
        return False  # O(1)
    return True  # O(1)


def waiting_line(d: dict[str, Any], now: float) -> str:  # O(1)
    mins = max(0, int((now - float(d.get("since") or 0)) // 60))  # O(1)
    if d.get("admission"):  # O(1)
        return f"full run waiting: {mins} min for the admission command {d['admission']}"  # O(1)
    stem = Path(str(d.get("lock") or "")).stem  # O(1)
    tool = stem[len("full-suite-"):] if stem.startswith("full-suite-") and len(stem) > 11 else "python"  # O(1)
    out = f"full run waiting: {mins} min for the {tool} full-suite lock"  # O(1)
    if d.get("place") and d.get("queued"):  # O(1)
        out += f", queue place {d['place']} of {d['queued']}"  # O(1)
    h = d.get("holder")  # O(1)
    if isinstance(h, dict) and h.get("pid"):  # O(1)
        out += f" (held by pid {h['pid']}" + (f" in {h['root']}" if h.get("root") else "") + ")"  # O(1)
    return out  # O(1)


def waiting_lines(sd: Path, now: float | None = None, alive: Callable[[int], bool] | None = None) -> list[str]:  # O(n) notes
    """One line per waiting full run: the `.lockwait` notes of sd whose waiting pid is alive."""
    now = time.time() if now is None else now  # O(1)
    alive = alive or pid_alive  # O(1)
    out = []  # O(1)
    for f in sorted(Path(sd).glob("test-summary*.lockwait")):  # O(n log n)
        try:  # O(1)
            d = json.loads(f.read_text(encoding="utf-8"))  # O(file)
            if not isinstance(d, dict) or not d.get("pid") or not alive(int(d["pid"])):  # O(1)
                continue  # O(1)
            out.append(waiting_line(d, now))  # O(1)
        except (OSError, ValueError, TypeError, AttributeError):  # O(1)
            continue  # O(1)
    return out  # O(n)


def _has_tasks(plan: Path) -> bool:  # O(plan)
    import plan_tools  # O(1)
    try:  # O(1)
        return bool(plan_tools.Plan.load(str(plan)).tasks)  # O(plan)
    except Exception:  # an unreadable plan has none | O(1)
        return False  # O(1)


def _written_plan(wt: Path, since: int) -> Path | None:  # O(plan bytes)
    """The newest plan with a `%% taskgraph` line under wt's plan folders, modified at or after since (ms)."""
    found = []  # O(1)
    for folder in ("docs/plans", "docs/superpowers/plans"):  # O(1) iterations
        for f in (wt / folder).glob("*.md"):  # O(files)
            if f.name.endswith((".progress.md", ".build-report.md", ".review.md")):  # O(1)
                continue  # O(1)
            try:  # O(1)
                mtime = f.stat().st_mtime  # O(1)
                if mtime * 1000 >= since and any(x.strip() == "%% taskgraph" for x in f.read_text(encoding="utf-8").splitlines()):  # O(file)
                    found.append((mtime, f))  # O(1)
            except (OSError, UnicodeDecodeError):  # O(1)
                continue  # O(1)
    return max(found)[1] if found else None  # O(files)


def lead_plan(w: dict[str, Any]) -> Path | None:  # O(plan bytes)
    """The plan a lead builds: its run's, else the spawn plan with tasks, else one it wrote since the spawn, else the spawn plan."""
    import plan_tools  # O(1)
    lsd = Path(w.get("lead_sd") or "")  # O(1)
    run = plan_tools.run_plan(lsd)  # O(1)
    if run is not None:  # O(1)
        return run  # O(1)
    spawn = Path(str(w["plan"])) if w.get("plan") else None  # O(1)
    if spawn is not None and not spawn.is_file():  # O(1)
        spawn = None  # O(1)
    if spawn is not None and _has_tasks(spawn):  # O(plan)
        return spawn  # O(1)
    since = w.get("spawned")  # O(1)
    written = _written_plan(Path(w.get("worktree") or lsd.parent), since) if isinstance(since, int) else None  # O(plan bytes)
    return written or spawn  # O(1)


def _live_lead(w: dict[str, Any]) -> Path | None:  # O(1) the lead's run folder; None for any other worker
    if w.get("role") != "lead" or w.get("state") not in ("ready", "busy"):  # O(1)
        return None  # O(1)
    lsd = Path(w.get("lead_sd") or "")  # O(1)
    return lsd if lsd.is_dir() else None  # O(1)


def task_title_lines(wid: str, w: dict[str, Any]) -> list[str]:  # O(t + L + a + w)
    """`  N/M <title> (Tn, state)` per task of a live lead's plan; [] for any other worker or without a readable plan."""
    lsd = _live_lead(w)  # O(1)
    if lsd is None:  # O(1)
        return []  # O(1)
    try:  # O(1)
        import plan_tools  # O(1)
        plan = lead_plan(w)  # O(plan bytes)
        if plan is None:  # O(1)
            return []  # O(1)
        tasks = plan_tools.Plan.load(str(plan)).tasks  # O(plan)
        states = task_states(lsd, [t.id for t in tasks], *clean_state(lsd))  # O(t + L + a + w)
        return [f"  {i}/{len(tasks)} {t.title} ({t.id}, {states[t.id]})" for i, t in enumerate(tasks, 1)]  # O(t)
    except Exception:  # no line rather than a traceback | O(1)
        return []  # O(1)


def lead_progress(wid: str, w: dict[str, Any], full: bool = False) -> str | None:  # O(t + L + a + w)
    """One progress line for a live lead worker (#906), read from the lead's own run folder; None for any other worker."""
    lsd = _live_lead(w)  # O(1)
    if lsd is None:  # O(1)
        return None  # O(1)
    wt = w.get("worktree") or lsd.parent  # O(1)
    head = f"lead {wid} {wt}: "  # O(1)
    try:  # O(1)
        import plan_tools  # O(1)
        parts = []  # O(1)
        plan = lead_plan(w)  # O(plan bytes)
        pool_data, fleet = clean_state(lsd)  # O(a + w)
        if plan is None:  # O(1)
            parts.append("plan: none yet")  # O(1)
        else:  # O(1)
            try:  # O(1)
                ids = [t.id for t in plan_tools.Plan.load(str(plan)).tasks]  # O(plan)
            except Exception:  # an unreadable plan is part of the line, never an error | O(1)
                parts.append(f"plan {plan} (unreadable)")  # O(1)
            else:  # O(1)
                parts.append(f"plan {plan} ({len(ids)} tasks)")  # O(1)
                parts.append(tasks_line(lsd, ids, pool_data, fleet, full=full))  # O(t + L + a + w)
        parts.append(f"workers busy {sum(1 for x in fleet['workers'].values() if x.get('state') == 'busy')}")  # O(w)
        import review_gap  # O(1)
        rnd = review_gap.round_of(lsd)  # O(file)
        if rnd is not None:  # O(1)
            parts.append(f"final review round {rnd}")  # O(1)
        q = lsd / "question.json"  # O(1)
        is_open = q.is_file() and q.stat().st_mtime * 1000 >= int(w.get("sent") or 0)  # O(1)
        parts.append(f"question: open {q}" if is_open else "question: none")  # O(1)
        review = review_gap.line(lsd)  # spawns
        if review:  # O(1)
            parts.append(review)  # O(1)
        return head + "; ".join(parts)  # O(parts)
    except Exception as e:  # O(1)
        return f"{head}progress unreadable ({type(e).__name__})"  # O(1)


def last_report(sd: Path, wid: str, w: dict[str, Any]) -> tuple[str, Path | None]:  # O(report)
    """(status, path) of the worker's last collected report json; ("none", None) without one of its own (id of another worker, broken json, no string status)."""
    import fleet_io  # O(1)
    label = str(w.get("last_task") or w.get("task") or wid).split(",")[0]  # O(len)
    p = fleet_io.report_dir(sd, w) / f"{label}.json"  # O(1)
    try:  # O(1)
        d = json.loads(p.read_text(encoding="utf-8"))  # O(file)
    except (OSError, ValueError):  # O(1)
        return "none", None  # O(1)
    if not isinstance(d, dict) or d.get("id") != wid or not isinstance(d.get("status"), str):  # O(1)
        return "none", None  # O(1)
    status: str = d["status"]  # O(1)
    return status, p  # O(1)


def _plan_text(w: dict[str, Any], live: bool) -> str:  # O(plan bytes)
    """The plan of a lead as shown: relative to its worktree when inside, ` (gone)` when missing, `none found` for no file."""
    lsd = Path(str(w["lead_sd"])) if w.get("lead_sd") else None  # O(1)
    spawn = Path(str(w["plan"])) if w.get("plan") else None  # O(1)
    plan = spawn if not live and spawn is not None and spawn.is_file() and _has_tasks(spawn) else None  # O(plan)
    if plan is None and lsd is not None and lsd.is_dir():  # O(1)
        plan = lead_plan(w)  # O(plan bytes)
    plan = plan or spawn  # O(1)
    if plan is None or plan.is_dir():  # O(1)
        return "none found"  # O(1)
    text = str(plan)  # O(1)
    base = w.get("worktree") or (lsd.parent if lsd is not None else None)  # O(1)
    try:  # O(1)
        if base:  # O(1)
            text = str(plan.resolve().relative_to(Path(str(base)).resolve()))  # O(len)
    except ValueError:  # O(1)
        pass  # O(1)
    return text if plan.exists() else text + " (gone)"  # O(1)


def lead_line(sd: Path, wid: str, w: dict[str, Any]) -> str:  # O(plan bytes)
    """`lead Wn <state>: last status <status>; report <json>; worktree <path>; plan <path>` of one plan lead; never raises (#1425)."""
    try:  # O(1)
        import fleet  # O(1)
        state = "dead" if w.get("state") == "stopped" and w.get("dead") else str(w.get("state"))  # O(1)
        word, rep = last_report(sd, wid, w)  # O(report)
        if fleet._is_dropped(w):  # O(1)
            word += " (its last turn was not collected)"  # O(1)
        plan = _plan_text(w, w.get("state") != "stopped")  # O(plan bytes)
        lsd = Path(str(w["lead_sd"])) if w.get("lead_sd") else None  # O(1)
        tree = w.get("worktree") or (str(lsd.parent) if lsd is not None else "none")  # O(1)
        return f"lead {wid} {state}: last status {word}; report {rep or 'none'}; worktree {tree}; plan {plan}"  # O(len)
    except Exception as e:  # O(1)
        return f"lead {wid} {w.get('state')}: unreadable ({type(e).__name__})"  # O(1)


def lead_lines(sd: Path, fleet: dict[str, Any]) -> list[str]:  # O(w log w + plan bytes)
    """One line per plan lead (role lead with a spawn plan): those neither stopped nor blocked first (file order), then the newest spawned (#1425)."""
    ws = [(k, w) for k, w in (fleet.get("workers") or {}).items() if isinstance(w, dict) and w.get("role") == "lead" and w.get("plan")]  # O(w)
    live = [x for x in ws if x[1].get("state") not in ("stopped", "blocked")]  # O(w)
    live_keys = {k for k, _ in live}  # O(w)
    rest = [x for x in ws if x[0] not in live_keys]  # O(w)
    rest.sort(key=lambda x: x[1]["spawned"] if isinstance(x[1].get("spawned"), int) else 0, reverse=True)  # O(w log w)
    return [lead_line(Path(sd), k, w) for k, w in live + rest]  # O(w * plan bytes)


def backlog_line(sd: Path) -> str:  # O(batches^2 * files)
    """One line for a backlog main's `<sd>/backlog.json` (#1367); an unreadable file names the exception class."""
    import backlog_state  # O(1)
    try:  # O(1)
        p = Path(sd) / "backlog.json"  # O(1)
        json.loads(p.read_text(encoding="utf-8"))  # load() hides a broken file behind its default | O(size)
        head = backlog_state.status_lines(backlog_state.load(p))[0]  # O(batches^2 * files)
        return f"backlog: {head.split(': ', 1)[1]}; next: sl backlog status --plan {sd}"  # O(len)
    except (Exception, SystemExit) as e:  # O(1)
        return f"backlog: unreadable ({type(e).__name__})"  # O(1)


def overview(sd: Path, plan: str | Path | None) -> list[str]:  # O(t + L + a + w)
    import orchestrator  # O(1)
    import plan_tools  # O(1)
    sd = Path(sd)  # O(1)
    pool_data, fleet = clean_state(sd)  # O(a + w)
    out = [f"run: {sd}; owner: {owner_text(sd)}", orchestrator.summary_line(sd)]  # O(file)
    backlog = plan is None and (sd / "backlog.json").is_file()  # a backlog main has no plan of its own (#1367) | O(1)
    leads = lead_lines(sd, fleet)  # O(w log w + plan bytes)
    only_leads = plan is None and not backlog and bool(leads)  # a main that only runs plan leads has no plan or budget (#1425) | O(1)
    if backlog:  # O(1)
        out.append(backlog_line(sd))  # O(batches^2 * files)
    elif plan is None:  # O(1)
        if not only_leads:  # O(1)
            out.append("plan: none found (pass --plan <plan.md>)")  # O(1)
    else:  # O(1)
        try:  # O(1)
            tasks = plan_tools.Plan.load(str(plan)).tasks  # O(plan)
        except Exception as e:  # O(1)
            tasks = None  # O(1)
            out.append(f"plan: {plan} unreadable: {e}")  # O(1)
        if tasks is not None:  # O(1)
            out.append(f"plan: {plan}: {len(tasks)} tasks")  # O(1)
            out.append(tasks_line(sd, [t.id for t in tasks], pool_data, fleet))  # O(t + L + a + w)
    out.append(fleet_line(fleet))  # O(w)
    if not backlog and not only_leads:  # O(1)
        out.append(budget_line(sd, plan))  # O(budget)
    out.append(orchestrator.test_run_line(sd))  # O(file)
    import review_gap  # O(1)
    review = review_gap.line(sd)  # spawns
    if review:  # O(1)
        out.append(review)  # O(1)
    out += waiting_lines(sd)  # O(n log n) notes
    busy = any(a.get("busy") for a in pool_data.get("agents", [])) or any(
        w.get("state") == "busy" for w in (fleet.get("workers") or {}).values())  # O(a + w)
    if busy and not backlog and not only_leads:  # O(1)
        out.append(f"after a crash: sl orchestrator resume --plan {sd}")  # O(1)
    out += leads  # O(w)
    return out  # O(1)


def main(argv: list[str] | None = None) -> int:  # O(overview)
    import orchestrator  # O(1)
    ap = argparse.ArgumentParser(prog="status.py")  # O(1)
    ap.add_argument("--plan", default=None)  # O(1)
    a = ap.parse_args(argv)  # O(len argv)
    sd = orchestrator.sl_dir(a.plan)  # O(d)
    for ln in overview(sd, orchestrator.plan_file(sd, a.plan)):  # O(lines)
        print(ln)  # O(1)
    return 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
