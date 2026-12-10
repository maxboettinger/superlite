#!/usr/bin/env python3
"""Backlog undo (B126): `unskip_issue` takes an issue off the skipped list; `reset_batch` stops a batch's lead, drops its
worktree and branch and sets the batch back to planned (or parks it, keeping the work, when git refuses). Stdlib only."""
from __future__ import annotations
import os
import time
from pathlib import Path
from typing import Any
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package

POLL_S = 1
STOP_WAIT_S = 10
CLEARED = ("reprompted", "question_reprompted", "gone_seen", "gone_workers", "open_issues", "followups", "undone",
           "cleaned", "parked_by", "parked_at", "after", "jira_failed", "filed", "undone_done", "unverified_done", "dropped")
START = "sl backlog start {b} starts a fresh lead in a fresh worktree"


def _sleep(s: float) -> None:
    time.sleep(s)


def _ref(n: int | str) -> str:
    return f"#{n}" if isinstance(n, int) else str(n)


def unskip_issue(data: dict[str, Any], n: int | str) -> str:
    sk = data.get("skipped", [])
    if n not in sk:
        raise ValueError(f"{_ref(n)} is not skipped")
    sk.remove(n)
    return (f"unskipped {_ref(n)}: the next sl backlog plan triages it again; "
            f"sl backlog plan --issues {n} --add plans it now")


def _last(msg: object) -> str:
    ls = [x for x in str(msg).splitlines() if x.strip()]
    return ls[-1].strip()[:120] if ls else ""


def _refusal(b: dict[str, Any] | None, bid: str) -> str:
    if os.environ.get("SUPERLITE_FLEET_WORKER"):
        return "refused: sl backlog reset runs only in the main session"
    if b is None:
        return f"refused: unknown batch {bid}"
    if b.get("state") == "shipped":
        return f"refused: {bid} is shipped"
    if b.get("merged") and b.get("pr"):
        return f"refused: {bid} merged PR #{b['pr']}; sl backlog wait records it as shipped"
    if b.get("state") == "planned" and not (b.get("lead") or b.get("worktree") or b.get("agent")):
        return f"refused: {bid} is planned; nothing to reset"
    return ""


def _stop_lead(root: Path, b: dict[str, Any]) -> str | None:  # None when stopped, else the BLOCKED line
    import fleet
    from superlite.core.stores import fleet as fleet_store
    bid, lead, agent = b["id"], b.get("lead"), b.get("agent")
    sd = Path(root) / ".superlite"
    pane = None
    if lead:
        try:
            pane = (fleet_store.workers(sd).get(lead) or {}).get("pane_id")
        except Exception:  # noqa: BLE001
            pane = None
        try:
            fleet.stop(sd, [lead])
        except (Exception, SystemExit):  # noqa: BLE001
            pass
    wsd = Path(b["worktree"]) / ".superlite" if b.get("worktree") else None
    if wsd is not None and wsd.is_dir() and Path(b["worktree"]).resolve() != Path(root).resolve():
        try:
            fleet.stop(wsd, all_=True)
        except (Exception, SystemExit):  # noqa: BLE001
            pass
    if not agent:
        return None
    try:
        live = agent in fleet.hc.agent_states()
        if live:
            for call, arg in ((lambda a: fleet.hc.exit_agent(a, slash=True), agent), (fleet.hc.close_pane, pane)):
                try:
                    if arg:
                        call(arg)
                except fleet.hc.HerdrError:
                    pass
            for _ in range(STOP_WAIT_S // POLL_S):
                _sleep(POLL_S)
                live = agent in fleet.hc.agent_states()
                if not live:
                    break
    except fleet.hc.HerdrError as e:
        return f"BLOCKED: Herdr not reachable ({e}); {bid} keeps its state"
    if live:
        return f"BLOCKED: {bid} lead {lead} still runs after stop; close its Herdr pane, then rerun sl backlog reset {bid}"
    return None


def _git(root: Path, b: dict[str, Any], discard: bool, lines: list[str]) -> list[str]:  # what was kept
    import backlog_run
    bid, wt, br = b["id"], b.get("worktree"), b.get("branch")
    kept: list[str] = []
    wt_gone = True
    if wt:
        if Path(wt).resolve() == Path(root).resolve():
            lines.append(f"{bid} worktree {wt} kept: it is the main checkout")
            kept.append("worktree")
            wt_gone = False
        elif Path(wt).is_dir():
            fail = backlog_run.project_cleanup(Path(root), Path(wt), br or "", bid)
            if fail:
                lines.append(fail)
            rc, msg = backlog_run._run(["git", "worktree", "remove", *(["--force"] if discard else []), str(wt)], root)
            if rc:
                lines.append(f"{bid} worktree {wt} kept: {_last(msg)}")
                kept.append("worktree")
                wt_gone = False
            else:
                lines.append(f"{bid} worktree {wt} removed")
        else:
            backlog_run._run(["git", "worktree", "prune"], root)
            lines.append(f"{bid} worktree {wt} removed")
    if br and wt_gone:
        rc, _ = backlog_run._run(["git", "branch", "-D" if discard else "-d", br], root)
        if rc:
            lines.append(f"{bid} branch {br} kept (not merged)")
            kept.append("branch")
        else:
            lines.append(f"{bid} branch {br} deleted")
    return kept


def reset_batch(root: Path, bid: str, discard: bool = False) -> tuple[int, list[str]]:
    import backlog_state as bs
    import ship_lock
    root = Path(root)
    p = bs.path(root)
    data = bs.load(p)
    b = next((x for x in data.get("batches", []) if x.get("id") == bid), None)
    why = _refusal(b, bid)
    if why or b is None:  # _refusal names an unknown batch, so b is set past here
        return 2, [why]
    lines = []
    block = _stop_lead(root, b)
    if block:
        return 3, [block]
    if b.get("lead"):
        lines.append(f"{bid} lead {b['lead']} stopped")
    try:
        ship_lock.release(ship_lock.lock_path(data.get("repo", "")), bid)
    except Exception:  # noqa: BLE001
        pass
    kept = _git(root, b, discard, lines)
    if kept:
        what = " and ".join(kept)
        reason = f"reset kept its {what}; sl backlog reset {bid} --discard drops it, sl backlog start {bid} resumes it"

        def park(d: dict[str, Any]) -> None:
            x = bs.batch(d, bid)
            x.update({"state": "parked", "reason": reason, "lead": None, "agent": None, "since": 0,
                      "reprompted": False, "question_reprompted": False})
        bs.update(p, park)
        lines.append(f"BLOCKED: {bid} parked: {reason}")
        return 3, lines

    def clear(d: dict[str, Any]) -> None:
        x = bs.batch(d, bid)
        for k in CLEARED:
            x.pop(k, None)
        x.update({"state": "planned", "lead": None, "agent": None, "worktree": None, "branch": None, "pr": None,
                  "version": None, "since": 0, "ship_runs": 0, "questions": 0, "merged": False, "reason": ""})
    bs.update(p, clear)
    lines.append(f"{bid} reset: planned; {START.format(b=bid)}")
    return 0, lines
