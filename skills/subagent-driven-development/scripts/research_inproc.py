#!/usr/bin/env python3
"""The Output path of an in-process researcher, read from its own transcript (#1538).

The PreToolUse hook gets transcript_path, session_id and agent_id. The subagent's transcript
holds its prompt as the first user line; only that prompt can name the `Output:` path. A brief
file the prompt names grants nothing.
"""
from __future__ import annotations  # O(1)

import json  # O(1)
import re  # O(1)
import sys  # O(1)
from collections.abc import Mapping  # O(1)
from pathlib import Path  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import fleet_roles  # noqa: E402 | O(1)

ID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")  # O(1)
TRANSCRIPT_MAX = 1024 * 1024  # O(1) bytes read from a transcript


def _prompt(path: Path) -> str | None:  # O(1) bounded by TRANSCRIPT_MAX
    """The text of the first `type: user` line of the transcript, None when missing or unreadable."""
    try:
        with path.open("rb") as fh:  # O(1)
            data = fh.read(TRANSCRIPT_MAX)  # O(1)
    except OSError:  # O(1)
        return None  # O(1)
    for raw in data.decode("utf-8", "replace").splitlines():  # O(lines)
        try:
            obj = json.loads(raw)  # O(line)
        except ValueError:  # O(1)
            continue  # O(1)
        if not isinstance(obj, dict) or obj.get("type") != "user":  # O(1)
            continue  # O(1)
        msg = obj.get("message")  # O(1)
        content = msg.get("content") if isinstance(msg, dict) else None  # O(1)
        if isinstance(content, str):  # O(1)
            return content  # O(1)
        if isinstance(content, list):  # O(1)
            return "\n".join(b["text"] for b in content if isinstance(b, dict) and isinstance(b.get("text"), str))  # O(blocks)
        return None  # O(1)
    return None  # O(1)


def _valid(tok: str | None) -> Path | None:  # O(1)
    """The path when absolute with no `..` part and no `.git` part."""
    if not tok or not tok.startswith("/"):  # O(1)
        return None  # O(1)
    parts = tok.split("/")  # O(1)
    if ".." in parts or ".git" in parts:  # O(1)
        return None  # O(1)
    return Path(tok)  # O(1)


def _output_token(prompt: str) -> str | None:  # O(prompt)
    """The one Output path of the prompt: None without an Output line, with a bad one, or with two that differ."""
    toks: set[str] = set()  # O(1)
    for line in prompt.splitlines():  # O(lines)
        m = fleet_roles.OUTPUT_LABEL.match(line)  # O(line)
        if not m:  # O(1)
            continue  # O(1)
        tok, bad = fleet_roles.output_line(line)  # O(line)
        if tok is None or bad is not None:  # O(1)
            return None  # O(1)
        rest = m.group(1).strip()  # O(1)
        if rest.startswith("/") and "`" not in rest and '"' not in rest and "'" not in rest:  # O(1) unquoted path may hold spaces
            words: list[str] = []  # O(1) the path ends at the first word whose last segment has an extension
            for word in rest.split():  # O(line)
                words.append(word)  # O(1)
                if re.search(r"\w\.\w", word.rsplit("/", 1)[-1]):  # O(1)
                    break  # O(1)
            tok = " ".join(words).rstrip(".,;:")  # O(1)
        toks.add(tok)  # O(1)
    return toks.pop() if len(toks) == 1 else None  # O(1)


def inproc_output(payload: Mapping[str, object]) -> Path | None:  # O(prompt)
    """The researcher's Output path from its own transcript, None when anything is missing or unsafe."""
    sid, aid, tp = payload.get("session_id"), payload.get("agent_id"), payload.get("transcript_path")  # O(1)
    if not (isinstance(sid, str) and isinstance(aid, str) and isinstance(tp, str) and tp):  # O(1)
        return None  # O(1)
    if not (ID_RE.fullmatch(sid) and ID_RE.fullmatch(aid)):  # O(1)
        return None  # O(1)
    own = Path(tp)  # O(1)
    path = own if own.name == f"agent-{aid}.jsonl" else own.parent / sid / "subagents" / f"agent-{aid}.jsonl"  # O(1)
    prompt = _prompt(path)  # O(TRANSCRIPT_MAX)
    if prompt is None:  # O(1)
        return None  # O(1)
    return _valid(_output_token(prompt))  # O(prompt)
