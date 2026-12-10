#!/usr/bin/env python3
"""The Output path of an in-process researcher, read from its own transcript (#1538).

The PreToolUse hook gets transcript_path, session_id and agent_id. The subagent's transcript
holds its prompt as the first user line; only that prompt can name the `Output:` path. A brief
file the prompt names grants nothing.
"""
from __future__ import annotations

import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path, PurePath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _fleet_labels  # noqa: E402

ID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")
TRANSCRIPT_MAX = 1024 * 1024  # bytes read from a transcript


def _prompt(path: Path) -> str | None:
    """The text of the first `type: user` line of the transcript, None when missing or unreadable."""
    try:
        with path.open("rb") as fh:
            data = fh.read(TRANSCRIPT_MAX)
    except OSError:
        return None
    for raw in data.decode("utf-8", "replace").splitlines():
        try:
            obj = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(obj, dict) or obj.get("type") != "user":
            continue
        msg = obj.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(str(b["text"]) for b in content if isinstance(b, dict) and isinstance(b.get("text"), str))
        return None
    return None


def _valid(tok: str | None, cls: type[PurePath] = Path) -> PurePath | None:
    """The path when absolute and with no `..` part and no `.git` part, by the path semantics of `cls`."""
    if not tok:
        return None
    path = cls(tok)
    if not path.is_absolute():
        return None
    parts = [p.casefold() for p in path.parts]
    if ".." in parts or ".git" in parts:
        return None
    return path


def _output_token(prompt: str) -> str | None:
    """The one Output path of the prompt: None without an Output line, with a bad one, or with two that differ."""
    toks: set[str] = set()
    for line in prompt.splitlines():
        m = _fleet_labels.OUTPUT_LABEL.match(line)
        if not m:
            continue
        tok, bad = _fleet_labels.output_line(line)
        if tok is None or bad is not None:
            return None
        rest = m.group(1).strip()
        if rest[:1] not in ("`", '"', "'"):  # an unquoted path is the whole trimmed rest of the line
            tok = rest
        toks.add(tok)
    return toks.pop() if len(toks) == 1 else None


def inproc_output(payload: Mapping[str, object]) -> Path | None:
    """The researcher's Output path from its own transcript, None when anything is missing or unsafe."""
    sid, aid, tp = payload.get("session_id"), payload.get("agent_id"), payload.get("transcript_path")
    if not (isinstance(sid, str) and isinstance(aid, str) and isinstance(tp, str) and tp):
        return None
    if not (ID_RE.fullmatch(sid) and ID_RE.fullmatch(aid)):
        return None
    own = Path(tp)
    path = own if own.name == f"agent-{aid}.jsonl" else own.parent / sid / "subagents" / f"agent-{aid}.jsonl"
    prompt = _prompt(path)
    if prompt is None:
        return None
    valid = _valid(_output_token(prompt))
    return Path(valid) if valid is not None else None
