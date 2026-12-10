#!/usr/bin/env python3
"""Continue a stopped one-turn worker in its own session with a follow-up text (#808).

    sl fleet resume WID --text TEXT [--plan P]    (sl fleet_resume runs the same tool)

`fleet wait` stops a one-turn worker (fixer, reviewer, research) once its status is final. This relaunches its agent with
`--resume <session>` in a fresh pane (the helpers of `fleet_restore`), then sends TEXT as `fleet send --text` does (the report
contract appended). The worker stays one-turn, so the next `fleet wait` report stops it again. Local one-turn workers only:
a pool implementer, a lead, a layer and a remote worker start fresh. Refusals print one `error:` line on stderr, exit 2, and
touch nothing; a relaunch that fails prints `BLOCKED: ...`, exit 3, and leaves the record stopped.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from superlite.fleet import io as fleet_io  # noqa: E402
from superlite.fleet.io import _refuse  # noqa: E402 | one refusal line, exit 2
from superlite.fleet import state as fs  # noqa: E402
from superlite.core import state  # noqa: E402

CMD = fleet_io.RESUME_CMD  # the spelling every hint prints


def _blocked(msg: str) -> int:
    print(f"BLOCKED: {msg}")
    return 3


def _msg(e: BaseException) -> object:
    return getattr(e, "message", "") or getattr(e, "code", "") or str(e)


def resume(sd: str | Path, wid: str, text: str) -> int:  # 0 resumed, 2 refused (nothing touched), 3 blocked (record stays stopped)
    from superlite.core import accounts  # noqa: E402 | lazy
    from superlite.fleet import panes  # noqa: E402 | lazy
    from superlite.fleet import restore as fleet_restore  # noqa: E402 | lazy
    sd = Path(sd)
    if not (text or "").strip():
        return _refuse("resume needs a non-empty --text")
    w = fs.load(sd)["workers"].get(wid)
    if w is None:
        return _refuse(f"unknown worker {wid}")
    hint = panes.respawn_hint(sd, wid)
    role = w.get("role") or "implementer"
    if w.get("state") != "stopped":
        return _refuse(f'{wid} is {w.get("state")}, not stopped; answer it with: sl fleet send {wid} --text "..." --plan {sd}')
    if not w.get("one_turn") or role in ("lead", "layer"):
        return _refuse(f"{wid} ({role}) is no one-turn worker; start a fresh one: {hint}")
    if w.get("machine"):
        return _refuse(f"{wid} ran on {w['machine']}; resume continues local workers only; start a fresh one: {hint}")
    launch = w.get("launch")
    if not launch:
        return _refuse(f"{wid} has no launch record; start a fresh one: {hint}")
    sid = w.get("session") or fleet_restore._stem(sd, wid)
    if not sid:
        return _blocked(f"{wid} not resumed (no session id); start a fresh one: {hint}")
    c, name = fleet_io.hc, fs.name_of(sd, wid, w)  # looked up at call time: tests swap it
    try:
        pane = fleet_restore._new_pane(c, sd, None, launch)
    except Exception as e:  # noqa: BLE001
        return _blocked(f"{wid} not resumed (no pane: {_msg(e)})")
    err = None
    try:
        screen = fleet_restore._start(c, name, pane, fleet_restore._argv(launch, sid))
    except Exception as e:  # noqa: BLE001
        err, screen = e, fleet_restore._try(c.read_screen, name, panes.SCREEN_ROWS) or ""
    if accounts.sign_in_screen(screen):
        panes.mark_signed_out(sd, w.get("account") or "")
        fleet_restore._try(c.close_pane, pane)
        return _blocked(f"{wid} not resumed (account {w.get('account')} signed out: Claude Code sign-in screen); start a fresh one: {hint}")
    if err is not None:
        fleet_restore._try(c.close_pane, pane)
        return _blocked(f"{wid} not resumed (startup: {_msg(err)})")
    with fs.locked(sd):
        data = fs.load(sd)
        rec = data["workers"].get(wid)
        if rec is not None:
            rec.update({"state": "ready", "pane_id": pane, "session": sid})
            rec.pop("dead", None)
            rec.pop("was", None)
            fs.save(sd, data)
    print(f"{wid} resumed pane={pane} session={sid[:8]} ({role}, last task {w.get('last_task') or w.get('task') or 'none'})")
    try:
        fleet_io.send_text(sd, wid, text)
    except c.HerdrError as e:
        return _blocked(f'{wid} resumed, text not sent ({_msg(e)}); send it: sl fleet send {wid} --text "..." --plan {sd}')
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="sl fleet resume")
    p.add_argument("wid")
    p.add_argument("--text", default="")
    p.add_argument("--plan")
    a = p.parse_args(sys.argv[1:] if argv is None else list(argv))
    return resume(Path(state.resolve(a.plan)).resolve(), a.wid, a.text)


if __name__ == "__main__":
    sys.exit(main())
