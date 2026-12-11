#!/usr/bin/env python3
"""Re-launch every worker and lead of a run after a Herdr server restart (#577).

    fleet_restore.py [--plan P]

Per worker: the pane that holds its session (Herdr agent list) or its recorded pane gives the place; a fresh pane is split
off it with the recorded env, the old pane is closed, the recorded agent starts with `--resume <session>`. A busy worker
whose turn the restart cut gets a continue prompt that ends with its report contract (fleet_io.report_contract: a lead's phase,
the final reviewer's REVIEW, a batch implementer's WORK_BATCH, else WORK). Leads' own fleets come first. Prints one line per worker, then the waits
to re-arm and the test runs that ended meanwhile. Exit 3 when a line says BLOCKED, else 0.
"""

from __future__ import annotations
import importlib
from superlite.core.harness import SCRIPTS
import argparse
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from superlite.fleet import panes  # noqa: E402
from superlite.fleet import wire  # noqa: E402
from superlite.fleet import io as fio  # noqa: E402
from superlite.fleet import state as fs  # noqa: E402
from superlite.core import accounts as ac  # noqa: E402
from superlite.backends import herdr as herdr_client  # noqa: E402
from superlite.core import state  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from types import ModuleType

T = TypeVar("T")

SL = str(SCRIPTS / "sl")
CONTINUE = ("Herdr restarted and ended your last turn; sl fleet restore resumed this session with its fleet env. Continue the work of your last message "
            "where it stopped (check what is already done first; a wait or test run you started died with the restart: run it again in the foreground), "
            "then end with the report it asks for.")
LEAD_CONTINUE = ("Herdr restarted and ended your last turn; sl fleet restore resumed this session and your fleet with their fleet env. "
                 "Your waits died with the restart: re-arm them in the foreground first:")
LEAD_TAIL = "Then continue your brief where you stopped."
WAIT = "540s"  # the unit is explicit: a bare 1000 to 59999 is refused by fleet wait (#1584)
SL_CMD = "sl fleet restore"
NOT_RELAUNCHED = ("Not relaunched (ready when Herdr restarted): {ids}. A fleet send to one exits 2 and names its fleet spawn line; "
                  "spawn a fresh worker when a task needs one.")


def _pause(s: float) -> None:  # tests swap it
    panes._pause(s)


def _client() -> ModuleType:
    return herdr_client


def _test_lines(sd: str | Path) -> list[str]:  # the test run lines of SD; none when they cannot be read
    try:
        from superlite.fleet import rearm as fleet_rearm  # noqa: E402 | lazy
        return list(fleet_rearm.test_run_lines(Path(sd)))
    except Exception:  # noqa: BLE001
        return []


def _layer_alive(sd: str | Path, wid: str, w: dict[str, Any]) -> bool | None:  # True live shell, False gone, None unknown
    try:
        from superlite.fleet import layer as fleet_layer  # noqa: E402 | lazy
        return fleet_layer.alive(Path(sd), wid, w)
    except Exception:  # noqa: BLE001
        return None


def _layer_done(sd: str | Path, wid: str, w: dict[str, Any]) -> bool:  # True when the layer wrote its exit file
    try:
        from superlite.fleet import layer as fleet_layer  # noqa: E402 | lazy
        return fleet_layer.result(Path(sd), wid, w) is not None
    except Exception:  # noqa: BLE001
        return False


def _try(fn: Callable[..., T] | None, *args: object) -> T | None:  # fn(*args), or None when it is missing or raises
    if fn is None:
        return None
    try:
        return fn(*args)
    except Exception:  # noqa: BLE001
        return None


def _msg(e: BaseException) -> str:
    text: str = getattr(e, "message", "") or getattr(e, "code", "") or str(e)
    return text


def _update(sd: str | Path, wid: str, **kw: object) -> None:  # one lock-held record change; a None value removes the key
    with fs.locked(sd):
        data = fs.load(sd)
        rec = data["workers"].get(wid)
        if rec is None:
            return
        for k, v in kw.items():
            if v is None and k in ("dead", "was"):
                rec.pop(k, None)
            else:
                rec[k] = v
        fs.save(sd, data)


def _argv(launch: Mapping[str, Any], sid: str) -> list[str]:  # the recorded argv without an earlier --resume pair, plus --resume SID
    argv, i = list(launch.get("argv") or []), 0
    out: list[str] = []
    while i < len(argv):
        if argv[i] == "--resume":
            i += 2
            continue
        out.append(argv[i])
        i += 1
    return out + ["--resume", sid]


def _new_pane(c: ModuleType, sd: Path, old: str | None, launch: Mapping[str, Any]) -> str:  # a fresh pane: split off OLD, else a tab of the workspace, else a new workspace
    cwd, env = launch.get("cwd") or str(sd.parent), launch.get("env") or {}
    if old:
        try:
            split: str = c.split_pane(old, "down", cwd, env)
            return split
        except Exception:  # noqa: BLE001
            pass
    data = fs.load(sd)
    ws = data.get("workspace_id")
    if ws:
        try:
            tab: str = c.create_tab(ws, cwd, env)[1]
            return tab
        except Exception:  # noqa: BLE001
            pass
    new_ws, root = c.create_workspace(data.get("label") or "sl:fleet", cwd, env)
    pane: str = root
    with fs.locked(sd):
        data = fs.load(sd)
        data.update({"workspace_id": new_ws, "root_pane": pane})
        fs.save(sd, data)
    return pane


def _start(c: ModuleType, name: str, pane: str, argv: list[str]) -> str:  # start the agent, one retry after a pause on a pane that is no shell yet; a trust dialog is accepted; returns the last screen
    for attempt in (0, 1):
        try:
            c.start_agent(name, pane, argv)
            break
        except Exception as e:  # noqa: BLE001
            if panes.no_shell(_msg(e)) and attempt == 0:
                _pause(panes.SHELL_PAUSE_S)
                continue
            screen = _try(c.read_screen, name, panes.SCREEN_ROWS) or ""
            if getattr(e, "code", "") == "agent_not_ready" and panes.TRUST in screen:
                c.send_keys(name, ["Down", "Enter"])
                c.wait_state(name, ["idle"], 60000)
                break
            raise
    screen: str = _try(c.read_screen, name, panes.SCREEN_ROWS) or ""
    if panes._trust_open(screen):
        c.send_keys(name, ["Down", "Enter"])
        c.wait_state(name, ["idle"], 60000)
    return screen


def _signed_out(sd: str | Path, wid: str, w: Mapping[str, Any], who: str, dead: bool, c: ModuleType, pane: str) -> tuple[str, bool]:  # (line, True) for a relaunch on the sign-in screen: the new pane is closed
    _try(c.close_pane, pane)
    account, cdir = w.get("account") or "", (w.get("launch") or {}).get("env", {}).get("CLAUDE_CONFIG_DIR")
    if not w.get("machine"):  # a remote account is a host account; fleet.json's list is this machine's
        panes.mark_signed_out(sd, account)
    if not dead:  # a dead worker keeps its record, so a rerun tries it again
        _update(sd, wid, state="blocked")
    var = f"CLAUDE_CONFIG_DIR={cdir} " if cdir else ""
    return f"BLOCKED: {who} not restored (account {account} signed out: Claude Code sign-in screen; sign in once ({var}claude, then /login), then rerun {SL_CMD})", True


def _find(c: ModuleType, name: str, w: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str | None]:  # (the live agent dict or None, its session or None)
    agents = [a for a in (_try(getattr(c, "all_agents", None)) or []) if isinstance(a, dict)]
    mine = next((a for a in agents if a.get("name") == name), None)
    if mine is None and w.get("session"):
        mine = next((a for a in agents if herdr_client.session_of(a) == w["session"]), None)
    sid = herdr_client.session_of(mine) if mine else None
    return mine, sid or _try(getattr(c, "agent_session", None), name) or w.get("session")


def _drift(pane_id: str, argv: Sequence[str]) -> list[str] | None:  # the recorded flags the pane's live claude lacks; None when it cannot be told
    try:
        fleet_waits = importlib.import_module("superlite.fleet.waits")  # noqa: PLC0415
        return fleet_waits.launch_drift(pane_id, argv)
    except Exception:  # noqa: BLE001
        return None


def _stem(sd: str | Path, wid: str) -> str | None:  # the transcript stem of the newest stop record of WID, else None
    e = wire.latest_stop(sd, wid, 0)
    return Path(e["transcript"]).stem if e and e.get("transcript") else None


def _one(sd: Path, c: ModuleType, wid: str, w: dict[str, Any], rearm_of_lead: list[str], prefix: str) -> tuple[str, bool]:  # (line, blocked) for one worker
    who, name, dead = f"{prefix}{wid}", fs.name_of(sd, wid, w), w.get("state") == "stopped"
    launch = w.get("launch")
    if not launch:
        return f"BLOCKED: {who} not restored (no launch record; spawned before restore existed); start a fresh one: {panes.respawn_hint(sd, wid)}", True
    was = w.get("was") if dead else w.get("state")
    task: Any = w.get("last_task") if dead else w.get("task")
    if dead and was == "busy" and task:  # another worker took a task over
        ids = {t.strip() for t in str(task).split(",") if t.strip()}  # a joined label T3,T4 holds several ids
        for k, v in fs.load(sd)["workers"].items():
            if k == wid:
                continue
            theirs = {t.strip() for t in str(v.get("task") or "").split(",")} if v.get("state") == "busy" else set()
            if not (v.get("state") == "stopped" and v.get("dead")) or int(v.get("sent") or 0) > int(w.get("sent") or 0):  # a dead worker's last_task counts only when it is newer
                theirs |= {t.strip() for t in str(v.get("last_task") or "").split(",")}
            if ids & theirs:
                return f"{who} skipped (its task {task} went to {k})", False
        done = fio.ledger_commits(sd / "progress.md")
        if any(t in done for t in ids):  # a task is committed already
            return f"{who} skipped (its task {task} went to ledger)", False
    agent, sid = _find(c, name, w)
    gap = ""
    argv0 = launch.get("argv") if isinstance(launch, dict) else None
    miss = _drift(agent["pane_id"], argv0) if agent and agent.get("pane_id") and argv0 else None  # Herdr resumed the pane bare: relaunch it (#1587)
    if miss:
        gap = f" (Herdr resumed it without its launch argv: missing {', '.join(miss)})"
    elif agent and agent.get("agent_status") == "working":
        pane_now = agent.get("pane_id")
        if dead:  # the agent lives: the record comes back
            _update(sd, wid, state=was, task=task if was == "busy" else None, pane_id=pane_now, session=sid, dead=None, was=None)
            if (w.get("role") or "implementer") == "implementer":
                panes._register_pool(sd, wid, w.get("tier"), w.get("account"), current=task if was == "busy" else None)
            return f"{who} skipped (its agent is working in pane {pane_now}; record back to {was})", False
        return f"{who} skipped (its agent is working in pane {pane_now})", False
    if not sid:
        sid = _stem(sd, wid)
    if not sid:
        return f"BLOCKED: {who} not restored (no session id)", True
    old = agent.get("pane_id") if agent else None
    if not old and w.get("pane_id"):
        exists = getattr(c, "pane_exists", None)
        old = w["pane_id"] if exists is None or _try(exists, w["pane_id"]) else None
        if old and any(isinstance(a, dict) and a.get("pane_id") == old and herdr_client.session_of(a) != sid for a in (_try(getattr(c, "all_agents", None)) or [])):  # the id now holds another session's pane
            old = None
    if old and old == os.environ.get("HERDR_PANE_ID"):
        return f"BLOCKED: {who} not restored (its pane is this session's pane)", True
    try:
        pane = _new_pane(c, sd, old, launch)
    except Exception as e:  # noqa: BLE001
        return f"BLOCKED: {who} not restored (no pane: {_msg(e)})", True
    if old and old != pane:
        _try(c.close_pane, old)
    try:
        screen = _start(c, name, pane, _argv(launch, sid))
    except Exception as e:  # noqa: BLE001
        if ac.sign_in_screen(_try(c.read_screen, name, panes.SCREEN_ROWS) or ""):
            return _signed_out(sd, wid, w, who, dead, c, pane)
        _try(c.close_pane, pane)
        if not dead:  # a dead worker keeps its record, so a rerun tries it again
            _update(sd, wid, state="blocked")
        return f"BLOCKED: {who} not restored (startup: {_msg(e)})", True
    if ac.sign_in_screen(screen):  # the account is signed out (#880)
        return _signed_out(sd, wid, w, who, dead, c, pane)
    role = w.get("role") or "implementer"
    sent = int(w.get("sent") or 0)
    _update(sd, wid, pane_id=pane, session=sid)
    if dead:
        _update(sd, wid, state=was, task=task if was == "busy" else None, dead=None, was=None)
        if role == "implementer":  # back into the pool
            panes._register_pool(sd, wid, w.get("tier"), w.get("account"), current=task if was == "busy" else None)
    line = f"{who} restored pane={pane} session={sid[:8]} {was}{gap}"
    if was != "busy":
        return line, False
    if wire.latest_stop(sd, wid, sent):  # the turn ended with a report before the restart
        return line + ", reported", False
    if role == "lead":
        text = "\n".join([LEAD_CONTINUE] + rearm_of_lead + [LEAD_TAIL]) + "\n\n" + fio.report_contract(w)
    else:
        text = CONTINUE + "\n\n" + fio.report_contract({**w, "task": task})  # REVIEW, WORK_BATCH for a batch label (a dead worker's last_task), else WORK
    try:
        c.prompt(name, text, ["working"], 15000)
    except Exception as e:  # noqa: BLE001
        return f"{line}, continue not sent ({_msg(e)}); send it: {SL} fleet send {wid} --text \"continue\" --plan {sd}", False
    wire._busy(sd, wid, task, wire.now_ms(), w.get("brief"))
    return line + ", continued", False


def _targets(w: Mapping[str, Any]) -> bool:  # whether restore handles worker record W
    if w.get("role") == "layer":
        return False
    live: bool = w.get("state") in ("ready", "busy") or (w.get("state") == "stopped" and bool(w.get("dead")) and w.get("was") in ("ready", "busy"))
    return live


def _run(sd: str | Path, c: ModuleType, prefix: str) -> tuple[list[str], list[str], bool]:  # (lines, re-arm lines, blocked) of one fleet
    sd, blocked = Path(sd), False
    lines: list[str] = []
    data = fs.load(sd)
    leads = {k: v for k, v in sorted(data["workers"].items()) if v.get("role") == "lead" and _targets(v)}
    lead_rearm = {}
    left: list[str] = []
    for wid, w in leads.items():  # each lead's own fleet first
        lsd = w.get("lead_sd")
        if lsd and fs.is_on(lsd):
            sub, rearm, b = _run(lsd, c, f"{prefix}{wid} ")
            lines += sub
            blocked = blocked or b
            lead_rearm[wid] = rearm
    for wid, w in sorted(data["workers"].items()):
        if w.get("role") == "layer":
            if w.get("state") == "busy" and not _layer_done(sd, wid, w) and _layer_alive(sd, wid, w) is False:
                _update(sd, wid, state="stopped", task=None)
                lines.append(f"{prefix}{wid} layer-{w.get('layer')} died with the restart; rerun: {SL} fleet run --layer {w.get('layer')} --plan {sd}")
        elif _targets(w) and prefix and (w.get("was") if w.get("state") == "stopped" else w.get("state")) == "ready":  # a lead's ready worker stays to the lead (#1620)
            if not fio.of_run(sd, w):  # another run's record: not this restore's to touch
                continue
            if w.get("machine"):  # a remote worker's pane is on its own host: local Herdr cannot tell whether it lives
                continue
            agent, sid = _find(c, fs.name_of(sd, wid, w), w)
            pane = agent.get("pane_id") if agent else None
            argv0 = (w.get("launch") or {}).get("argv")
            drift = _drift(pane, argv0 or []) if pane else None
            if pane and not drift:  # the agent lives, its argv whole or not told: the lead keeps it
                if w.get("state") == "stopped":  # a dead record of a live agent comes back, as _one does
                    _update(sd, wid, state="ready", task=None, pane_id=pane, session=sid, dead=None, was=None)
                    if (w.get("role") or "implementer") == "implementer":
                        panes._register_pool(sd, wid, w.get("tier"), w.get("account"), current=None)
                else:  # the live pane is the record's pane, so fleet stop closes the right one
                    _update(sd, wid, pane_id=pane, session=sid)
                lines.append(f"{prefix}{wid} kept (ready; its agent is live in pane {pane})")
                continue
            if pane:  # a bare-resumed pane would hold the session: close it
                try:
                    c.close_pane(pane)
                except Exception as e:  # noqa: BLE001
                    if _try(getattr(c, "pane_exists", None), pane) is not False:  # still open or unknown: the record stays for a rerun
                        lines.append(f"BLOCKED: {prefix}{wid} not restored (pane {pane} not closed: {_msg(e)}); rerun {SL_CMD}")
                        blocked = True
                        continue
            if w.get("state") == "ready":
                panes.mark_dead(sd, wid)
            left.append(wid)
            lines.append(f"{prefix}{wid} left to its lead (ready when Herdr restarted; not relaunched)")
        elif _targets(w):
            line, b = _one(sd, c, wid, w, lead_rearm.get(wid, []), prefix)
            lines.append(line)
            blocked = blocked or b
    rearm = []
    busy = {k: v for k, v in sorted(fs.load(sd)["workers"].items()) if v.get("state") == "busy" and fio.of_run(sd, v)}  # this run's own: explicit IDs skip fleet wait's run filter
    ids = [k for k, v in busy.items() if v.get("role") != "lead"]  # a lead's wait is its own: a main holding only leads has no wave to wait for
    if ids:
        who = " ".join(ids) + " " if len(ids) < len(busy) else ""  # a busy lead beside them: name the workers, so the wave does not wait on the lead
        rearm.append(f"re-arm: {SL} fleet wait {who}--wave --timeout {WAIT} --plan {sd}" if who else f"re-arm: {SL} fleet wait --wave --timeout {WAIT} --plan {sd}")
    if leads:
        rearm.append(f"re-arm: {SL} backlog run")
    if left:  # the lead's prompt names them after its re-arm lines
        rearm = rearm + _test_lines(sd) + [NOT_RELAUNCHED.format(ids=", ".join(left))]
        return lines, rearm, blocked
    return lines, rearm + _test_lines(sd), blocked


def _owner_line(sd: Path, c: ModuleType) -> str:  # which session runs the re-arm lines: fleet.json's owner_session and the Herdr pane that holds it
    owner = fs.load(sd).get("owner_session")
    if not owner:
        return "re-arm by: the coordinator (fleet.json names no owner_session)"
    agent = next((a for a in (_try(getattr(c, "all_agents", None)) or []) if isinstance(a, dict) and herdr_client.session_of(a) == owner), None)
    pane = agent.get("pane_id") if agent else None
    line = f"re-arm by: session {str(owner)[:8]} in pane {pane}" if pane else f"re-arm by: session {str(owner)[:8]} (no live Herdr pane holds it)"
    sid = state.session_id()
    return f"{line}; this session is {sid[:8]}" if sid and sid != owner else line


def restore(sd: str | Path, client: ModuleType | None = None, prefix: str = "") -> tuple[list[str], bool]:  # (the lines to print, whether one says BLOCKED)
    sd = Path(sd)
    client = client or _client()
    lines, rearm, blocked = _run(sd, client, prefix)
    out = lines + rearm
    if not prefix:  # one owner line right before the first re-arm line
        first = next((i for i, x in enumerate(out) if x.startswith("re-arm:")), None)
        if first is not None:
            out.insert(first, _owner_line(sd, client))
    if not out and not prefix:
        out = [f"fleet restore: nothing to restore in {sd}"]
    return out, blocked


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="fleet_restore.py")
    p.add_argument("--plan")
    a = p.parse_args(sys.argv[1:] if argv is None else list(argv))
    sd = Path(state.resolve(a.plan)).resolve()
    if not fs.is_on(sd):
        print(f"BLOCKED: fleet is off in {sd}; nothing to restore")
        return 3
    lines, blocked = restore(sd, _client())
    for x in lines:
        print(x)
    return 3 if blocked else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
