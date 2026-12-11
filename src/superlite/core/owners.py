"""Who owns a run folder: the live other session and the pool prune refusal (W2.0, from orchestrator).

L0: stdlib and superlite.core only; orchestrator re-exports, so pool no longer imports orchestrator for these.
"""
from __future__ import annotations

import os
from pathlib import Path

from superlite.core import state

def alive_owner(sd: Path) -> tuple[str, int] | None:  # (session, pid) of the other session that owns sd, is bound to it and whose Claude process answers, else None (#1047)
    """Unknown is never alive: no pid recorded, Windows, an unusable pid or any probe error give None."""
    other = state.live_owner(sd)
    if not other or os.name == "nt":
        return None
    try:
        lines = state._binding(other).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    pid_text = lines[1].strip() if len(lines) > 1 else ""
    if not pid_text.isascii() or not pid_text.isdigit() or int(pid_text) <= 0:
        return None
    pid = int(pid_text)
    mine = os.environ.get("CLAUDE_PID", "")
    if mine.isascii() and mine.isdigit() and int(mine) == pid:  # a /clear handoff in the same Claude process
        return None
    try:
        os.kill(pid, 0)
    except PermissionError:  # the process exists
        return other, pid
    except (OSError, ValueError, OverflowError):
        return None
    return other, pid


def not_pruned_line(sd: Path, other: str) -> str:  # the pool prune refusal line for owner `other` (#1047)
    live = alive_owner(sd)
    if live and live[0] == other:
        return f"pool: not pruned: {sd} belongs to session {other}, still running (pid {live[1]}); prune in that session, or once it has ended: sl orchestrator takeover --plan {sd}"
    return f"pool: not pruned: {sd} belongs to session {other}; take the run over first: sl orchestrator takeover --plan {sd}"
