"""Hint that a session's context grew past the point where automatic compaction should already have run.

    compact_due.context_tokens(transcript_path) -> int | None
    compact_due.is_due(sl_dir, tokens, sid=None, threshold=500000) -> bool
    compact_due.nudge_line(tokens) -> str
    compact_due.mark(sl_dir, sid=None) -> None

With an auto-compact window set (`/superlite:setup` offers 400,000 tokens) Claude Code compacts by itself and the context never
reaches the threshold. A main-conversation request above it means no such window is active, so the agent is asked once
per session to tell the user how to set one. The size is the input side of the last main-conversation request in the
transcript (input, cache read and cache write tokens), read from the file's last 256 KB only. The markers it leaves
(`compact-hint.<sid>`, and the nudge stamps `last-compact*`) are removed by hooks/session-start when a later session
starts (startup or /clear), for sessions that no longer exist.

CLI (hooks/compact-nudge): compact_due.py <sl_dir>, the hook's JSON on stdin (session_id, transcript_path). Prints the
hint and exits 0 when due, else exits 1. Stdlib only.
"""
from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

__all__ = ["context_tokens", "is_due", "nudge_line", "mark"]

_THRESHOLD = 500_000
_TAIL_BYTES = 262_144
_INPUT_FIELDS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def context_tokens(transcript_path: str) -> int | None:
    """Input-side tokens of the last main-conversation request in the transcript's tail, or None when none is found."""
    if not transcript_path:
        return None
    try:
        with open(os.path.expanduser(transcript_path), "rb") as f:
            size = f.seek(0, os.SEEK_END)
            start = max(0, size - _TAIL_BYTES)
            f.seek(start)
            data = f.read()
    except OSError:
        return None
    lines = data.split(b"\n")
    if start > 0:  # the first line of a tail is cut somewhere in the middle
        lines = lines[1:]
    for raw in reversed(lines):
        if b'"usage"' not in raw:
            continue
        try:
            e = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("isSidechain"):  # a subagent's request is not this context
            continue
        msg = e.get("message")
        usage = msg.get("usage") if isinstance(msg, dict) else None
        if not isinstance(usage, dict):
            continue
        vals = [usage.get(k) for k in _INPUT_FIELDS]
        if not any(isinstance(v, int) and not isinstance(v, bool) for v in vals):
            continue
        total: int = sum(v for v in vals if isinstance(v, int) and not isinstance(v, bool))
        return total
    return None


def _marker_name(sid: str | None) -> str:
    safe = "".join(c for c in (sid or "") if c.isalnum() or c in "-_")
    return "compact-hint." + safe if safe else "compact-hint"


def is_due(sl_dir: str, tokens: int | None, sid: str | None = None, threshold: int = _THRESHOLD) -> bool:
    """True when the context is above the threshold and this session was not told yet."""
    if tokens is None or tokens <= threshold:
        return False
    return not (Path(sl_dir) / _marker_name(sid)).exists()


def mark(sl_dir: str, sid: str | None = None) -> None:
    """Remember that this session was told, so the hint shows once per session."""
    try:
        (Path(sl_dir) / _marker_name(sid)).write_text("", encoding="utf-8")
    except OSError:
        pass


def nudge_line(tokens: int) -> str:
    """Host-neutral line asking the agent to tell the user how to turn on automatic compaction."""
    return (
        f"Session context is at about {tokens // 1000}k tokens and no auto-compact window is active below that, so "
        "this session compacts only near the model's limit. Tell the user once, in one line: run `/autocompact 400k` "
        "(or `/superlite:setup`, which offers the same as a setting) and superlite sessions compact and continue by "
        "themselves. Then continue the current work."
    )


def main(argv: Sequence[str] | None = None) -> int:  # CLI for hooks
    argv = sys.argv[1:] if argv is None else argv
    sl = argv[0] if argv else ""
    if not sl:
        return 1
    try:
        inp = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        inp = {}
    if not isinstance(inp, dict):
        inp = {}
    raw_sid, raw_path = inp.get("session_id"), inp.get("transcript_path")
    sid = raw_sid if isinstance(raw_sid, str) else None
    path = raw_path if isinstance(raw_path, str) else ""
    if (Path(sl) / _marker_name(sid)).exists():  # told already: do not read the transcript
        return 1
    tokens = context_tokens(path)
    if tokens is not None and is_due(sl, tokens, sid):
        print(nudge_line(tokens), flush=True)
        mark(sl, sid)
        return 0
    return 1  # not due


if __name__ == "__main__":
    sys.exit(main())
