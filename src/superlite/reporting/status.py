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
from __future__ import annotations
import importlib
from collections.abc import Callable
from typing import Any
import argparse
import json
import os
import time
import sys
from pathlib import Path

from superlite.core.jsonfile import read_json  # noqa: E402
from superlite.fleet.lead_view import (  # noqa: E402, F401 | moved to fleet's lead view (W3.9); status re-exports them
    _has_tasks, _live_lead, _short_reason, _written_plan, clean_state, compact_ids, held_summary, lead_plan, lead_progress,
    running_map, task_states, task_title_lines, tasks_line)


def owner_text(sd: Path) -> str:
    from superlite.core import state
    own = state.owner(sd)
    if own is None:
        return "none"
    return "this session" if own == state.session_id() else f"session {own}"


def busy_ids(sd: Path) -> list[str]:
    """Ids of busy pool agents (file order), then busy fleet workers; duplicates dropped; bad files give none."""
    pool_data, fleet = clean_state(Path(sd))
    ids = [str(a.get("id")) for a in pool_data["agents"] if a.get("busy")]
    ids += [str(k) for k, w in fleet["workers"].items() if w.get("state") == "busy"]
    return list(dict.fromkeys(ids))


def _active_batches(p: Path) -> list[dict[str, Any]]:
    """The running or needs_decision batches (dicts) of the backlog.json at p; missing or corrupt: none."""
    from superlite.backlog import state as backlog_state
    batches = backlog_state.load(p).get("batches")
    return [b for b in batches if isinstance(b, dict) and b.get("state") in backlog_state.ACTIVE] \
        if isinstance(batches, list) else []


def active(sd: Path) -> dict[str, Any]:
    """The run report of state folder sd (keys: active, kind, state_dir, markers, batch, worktrees,
    checkpoint_files, edited_after_checkpoint)."""
    from superlite.gitops import autocommit
    from superlite.backlog import state as backlog_state
    from superlite.core import state
    sd = Path(sd)
    root = state.git_root(sd) or state._abs(sd).parent
    own_file = _active_batches(sd / "backlog.json")
    markers = state.run_markers(sd)
    from superlite.orchestrator import pool
    try:  # a corrupt pool.json is no live run marker
        pool.load(sd / "pool.json")
    except SystemExit:
        markers = [m for m in markers if m != "pool.json"]
    markers += ["backlog.json"] if own_file else []
    lead = None
    try:
        main = backlog_state.main_root(root)
        if main != root.resolve():
            for b in _active_batches(backlog_state.path(main)):
                wt = b.get("worktree")
                if wt and Path(str(wt)).resolve() == root.resolve():
                    lead = b
                    break
    except (RuntimeError, OSError):
        pass
    first = {"path": str(root), "batch": lead.get("id") if lead else None, "state": lead.get("state") if lead else None,
             "busy": busy_ids(sd)}
    trees = [first]
    for b in own_file:
        wt = str(b.get("worktree") or "")
        trees.append({"path": wt, "batch": b.get("id"), "state": b.get("state"),
                      "busy": busy_ids(Path(wt) / ".superlite") if wt else []})
    kind = "lead" if lead else "backlog main" if own_file else "plan run" if markers or first["busy"] else None
    held = autocommit.held_files(root)
    return {"active": kind is not None, "kind": kind, "state_dir": str(state._abs(sd)), "markers": markers,
            "batch": lead.get("id") if lead else None, "worktrees": trees, "checkpoint_files": held["covered"],
            "edited_after_checkpoint": held["edited"]}


def _count_lines(label: str, files: list[str]) -> str:
    more = f" (+{len(files) - 10} more)" if len(files) > 10 else ""
    return f"{label}: {len(files)}: {', '.join(files[:10])}{more}"


def active_lines(report: dict[str, Any]) -> list[str]:
    """The text lines of an `active` report."""
    out: list[str]
    if not report["active"]:
        out = [f"run active: none in {report['state_dir']}"]
    else:
        head = f"run active: {report['kind']}" + (f" {report['batch']}" if report["kind"] == "lead" else "")
        head += f" in {report['state_dir']}"
        if report["markers"]:
            head += "; markers: " + ", ".join(report["markers"])
        out = [head]
        for i, w in enumerate(report["worktrees"]):
            label = "this checkout" if i == 0 else f"{w['batch']} {w['state']}"
            busy = "busy " + ", ".join(w["busy"]) if w["busy"] else "no busy workers"
            out.append(f"worktree {w['path']} ({label}): {busy}")
    if report["checkpoint_files"]:
        out.append(_count_lines("checkpoint files", report["checkpoint_files"]))
    if report["edited_after_checkpoint"]:
        out.append(_count_lines("edited after checkpoint", report["edited_after_checkpoint"]))
    return out


def fleet_line(fleet: dict[str, Any]) -> str:
    if not fleet.get("on"):
        return "fleet: off"
    live: list[str] = []
    stopped: list[str] = []
    for wid, w in (fleet.get("workers") or {}).items():
        if w.get("state") == "stopped":
            stopped.append(wid)
            continue
        agent = str(w.get("agent") or "?").replace("superlite:", "", 1)
        task = f" {w['task']}" if w.get("task") else ""
        live.append(f"{wid} {agent} {w.get('state')}{task}")
    line = "fleet: on; " + (", ".join(live) if live else "no workers")
    return line + (f"; stopped: {', '.join(stopped)}" if stopped else "")


def budget_line(sd: Path, plan: str | Path | None) -> str:
    from superlite.orchestrator import budget
    if plan is None:
        return "budget: no plan"
    if not (sd / "metrics.jsonl").is_file():
        return "budget: no metrics yet"
    try:
        return budget.line(budget.compute(str(plan), str(sd)))
    except Exception as e:
        return f"budget: unavailable ({type(e).__name__}: {e})"


def pid_alive(pid: int) -> bool:
    if pid <= 0:  # a group or broadcast target, not a process
        return False
    try:
        os.kill(pid, 0)  # signal syscall
    except PermissionError:  # alive, not ours
        return True
    except (OSError, ValueError, OverflowError):
        return False
    return True


def waiting_line(d: dict[str, Any], now: float) -> str:
    mins = max(0, int((now - float(d.get("since") or 0)) // 60))
    if d.get("admission"):
        return f"full run waiting: {mins} min for the admission command {d['admission']}"
    stem = Path(str(d.get("lock") or "")).stem
    tool = stem[len("full-suite-"):] if stem.startswith("full-suite-") and len(stem) > 11 else "python"
    out = f"full run waiting: {mins} min for the {tool} full-suite lock"
    if d.get("place") and d.get("queued"):
        out += f", queue place {d['place']} of {d['queued']}"
    h = d.get("holder")
    if isinstance(h, dict) and h.get("pid"):
        out += f" (held by pid {h['pid']}" + (f" in {h['root']}" if h.get("root") else "") + ")"
    return out


def waiting_lines(sd: Path, now: float | None = None, alive: Callable[[int], bool] | None = None) -> list[str]:  # notes
    """One line per waiting full run: the `.lockwait` notes of sd whose waiting pid is alive."""
    now = time.time() if now is None else now
    alive = alive or pid_alive
    out = []
    for f in sorted(Path(sd).glob("test-summary*.lockwait")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if not isinstance(d, dict) or not d.get("pid") or not alive(int(d["pid"])):
                continue
            out.append(waiting_line(d, now))
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return out


def last_report(sd: Path, wid: str, w: dict[str, Any]) -> tuple[str, Path | None]:
    """(status, path) of the worker's last collected report json; ("none", None) without one of its own (id of another worker, broken json, no string status)."""
    fleet_io = importlib.import_module("superlite.fleet.io")
    label = str(w.get("last_task") or w.get("task") or wid).split(",")[0]
    p = fleet_io.report_dir(sd, w) / f"{label}.json"
    d = read_json(p)
    if not isinstance(d, dict) or d.get("id") != wid or not isinstance(d.get("status"), str):
        return "none", None
    status: str = d["status"]
    return status, p


def _plan_text(w: dict[str, Any], live: bool) -> str:
    """The plan of a lead as shown: relative to its worktree when inside, ` (gone)` when missing, `none found` for no file."""
    lsd = Path(str(w["lead_sd"])) if w.get("lead_sd") else None
    spawn = Path(str(w["plan"])) if w.get("plan") else None
    plan = spawn if not live and spawn is not None and spawn.is_file() and _has_tasks(spawn) else None
    if plan is None and lsd is not None and lsd.is_dir():
        plan = lead_plan(w)
    plan = plan or spawn
    if plan is None or plan.is_dir():
        return "none found"
    text = str(plan)
    base = w.get("worktree") or (lsd.parent if lsd is not None else None)
    try:
        if base:
            text = str(plan.resolve().relative_to(Path(str(base)).resolve()))
    except ValueError:
        pass
    return text if plan.exists() else text + " (gone)"


def lead_line(sd: Path, wid: str, w: dict[str, Any]) -> str:
    """`lead Wn <state>: last status <status>; report <json>; worktree <path>; plan <path>` of one plan lead; never raises (#1425)."""
    try:
        fleet = importlib.import_module("superlite.fleet.cli")
        state = "dead" if w.get("state") == "stopped" and w.get("dead") else str(w.get("state"))
        word, rep = last_report(sd, wid, w)
        if fleet._is_dropped(w):
            word += " (its last turn was not collected)"
        plan = _plan_text(w, w.get("state") != "stopped")
        lsd = Path(str(w["lead_sd"])) if w.get("lead_sd") else None
        tree = w.get("worktree") or (str(lsd.parent) if lsd is not None else "none")
        return f"lead {wid} {state}: last status {word}; report {rep or 'none'}; worktree {tree}; plan {plan}"
    except Exception as e:
        return f"lead {wid} {w.get('state')}: unreadable ({type(e).__name__})"


def lead_lines(sd: Path, fleet: dict[str, Any]) -> list[str]:
    """One line per plan lead (role lead with a spawn plan): those neither stopped nor blocked first (file order), then the newest spawned (#1425)."""
    ws = [(k, w) for k, w in (fleet.get("workers") or {}).items() if isinstance(w, dict) and w.get("role") == "lead" and w.get("plan")]
    live = [x for x in ws if x[1].get("state") not in ("stopped", "blocked")]
    live_keys = {k for k, _ in live}
    rest = [x for x in ws if x[0] not in live_keys]
    rest.sort(key=lambda x: x[1]["spawned"] if isinstance(x[1].get("spawned"), int) else 0, reverse=True)
    return [lead_line(Path(sd), k, w) for k, w in live + rest]


def backlog_line(sd: Path) -> str:
    """One line for a backlog main's `<sd>/backlog.json` (#1367); an unreadable file names the exception class."""
    from superlite.backlog import state as backlog_state
    try:
        p = Path(sd) / "backlog.json"
        json.loads(p.read_text(encoding="utf-8"))  # load() hides a broken file behind its default
        head = backlog_state.status_lines(backlog_state.load(p))[0]
        return f"backlog: {head.split(': ', 1)[1]}; next: sl backlog status --plan {sd}"
    except (Exception, SystemExit) as e:
        return f"backlog: unreadable ({type(e).__name__})"


def overview(sd: Path, plan: str | Path | None) -> list[str]:
    from superlite.orchestrator import orchestrator
    from superlite.core import plan as core_plan
    sd = Path(sd)
    pool_data, fleet = clean_state(sd)
    out = [f"run: {sd}; owner: {owner_text(sd)}", orchestrator.summary_line(sd)]
    backlog = plan is None and (sd / "backlog.json").is_file()  # a backlog main has no plan of its own (#1367)
    leads = lead_lines(sd, fleet)
    only_leads = plan is None and not backlog and bool(leads)  # a main that only runs plan leads has no plan or budget (#1425)
    if backlog:
        out.append(backlog_line(sd))
    elif plan is None:
        if not only_leads:
            out.append("plan: none found (pass --plan <plan.md>)")
    else:
        try:
            tasks = core_plan.Plan.load(str(plan)).tasks
        except Exception as e:
            tasks = None
            out.append(f"plan: {plan} unreadable: {e}")
        if tasks is not None:
            out.append(f"plan: {plan}: {len(tasks)} tasks")
            out.append(tasks_line(sd, [t.id for t in tasks], pool_data, fleet))
    out.append(fleet_line(fleet))
    if not backlog and not only_leads:
        out.append(budget_line(sd, plan))
    out.append(orchestrator.test_run_line(sd))
    from superlite.plan import review_gap
    review = review_gap.line(sd)  # spawns
    if review:
        out.append(review)
    out += waiting_lines(sd)  # notes
    busy = any(a.get("busy") for a in pool_data.get("agents", [])) or any(
        w.get("state") == "busy" for w in (fleet.get("workers") or {}).values())
    if busy and not backlog and not only_leads:
        out.append(f"after a crash: sl orchestrator resume --plan {sd}")
    out += leads
    return out


def main(argv: list[str] | None = None) -> int:
    from superlite.orchestrator import orchestrator
    ap = argparse.ArgumentParser(prog="status.py")
    ap.add_argument("--plan", default=None)
    a = ap.parse_args(argv)
    sd = orchestrator.sl_dir(a.plan)
    for ln in overview(sd, orchestrator.plan_file(sd, a.plan)):
        print(ln)
    return 0


if __name__ == "__main__":
    sys.exit(main())
