"""Turn kinds and wake-ups of a backlog batch's lead (and main) transcript (#680).

    lead_kind(blocks)  -> wait|ship|dispatch|test|sl|edit|read|skill|other|text
    main_kind(blocks)  -> the `backlog <word>` verb, else other|text
    waits(path)        -> {"wakeups": {report, busy, timeout, test_wait, lock, prompt}, "blocked_wait_s": float}

Offline, stdlib only; one pass over the transcript.
"""
from __future__ import annotations
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from superlite.core import jsonfile, state

LEAD_ORDER = ("wait", "ship", "dispatch", "test", "sl", "edit", "read", "skill", "other")
MAIN_VERBS = ("plan", "decide", "start", "wait", "answer", "tell", "status", "ship", "skip", "unskip", "park", "reset", "notes")
FLEET_WAIT = re.compile(r"fleet\s+wait\b|fleet_io\.py\s+wait\b|fleet\s+spawn\b.*--wait\b")
TEST_WAIT = re.compile(r"run_tests\b.*--wait\b")
LOCK_WAIT = re.compile(r"backlog\s+ship\s+\S+\s+lock\b.*--wait\b")
DISPATCH = re.compile(r"fleet\s+(spawn|send|run)\b")
TEST = re.compile(r"run_tests\b")
SL = re.compile(r"(^|[\s/])sl\s|\$SL\s|\$\{SL\}\s|\"\$SL\"\s")
READ_CMD = re.compile(r"^\s*(cat|sed|head|tail|grep|rg|ls|find|wc|git|gh|jq|diff)\b")
SEGMENT = re.compile(r"&&|\|\||;|\||\n")
ASSIGN = re.compile(r"^\s*[A-Za-z_]\w*=\S*\s*")
SKIP_SEG = re.compile(r"^\s*(cd\b|export\s+[A-Za-z_]\w*=)")
MAIN_CMD = re.compile(r"\bbacklog\s+(" + "|".join(MAIN_VERBS) + r")\b")
SHIP_TOOL = r"[A-Za-z0-9][A-Za-z0-9._-]*"  # a bare command name: no path separator, no space
EMPTY = {"report": 0, "busy": 0, "timeout": 0, "test_wait": 0, "lock": 0, "prompt": 0}


_WARNED: set[tuple[str, str]] = set()  # the invalid ship_tool values already warned of, per config file


def ship_tool() -> str | None:  # the configured ship tool's command name, read as scripts/ship_tool.py name() reads it (#1648)
    env = os.environ.get("SUPERLITE_SHIP_TOOL")
    if env is not None:  # an empty value means unset
        return env if re.fullmatch(SHIP_TOOL, env) else None
    text = jsonfile.read_object(state.home() / "machine.json").get("ship_tool")
    if not isinstance(text, str):
        return None
    if not re.fullmatch(SHIP_TOOL, text):
        key = (str(state.home()), text)
        if key not in _WARNED:  # warn once per process
            _WARNED.add(key)
            print(f"superlite: ignoring ship_tool {text}: not a command name", file=sys.stderr)
        return None
    return text


def ship_rx() -> re.Pattern[str]:  # backlog ship, or the configured ship tool's ship
    tool = ship_tool()
    return re.compile(r"backlog\s+ship\b" + (rf"|\b{re.escape(tool)}\s+ship\b" if tool else ""))


def _uses(blocks: list[Any] | None) -> list[dict[str, Any]]:
    return [b for b in blocks or [] if isinstance(b, dict) and b.get("type") == "tool_use"]


def _cmd(b: dict[str, Any]) -> str:
    inp = b.get("input")
    c = inp.get("command") if isinstance(inp, dict) else None
    return c if isinstance(c, str) else ""


def _wait_kind(cmd: str) -> str | None:
    if LOCK_WAIT.search(cmd):
        return "lock"
    if TEST_WAIT.search(cmd):
        return "test_wait"
    if FLEET_WAIT.search(cmd):
        return "fleet"
    return None


def _is_read(cmd: str) -> bool:
    for seg in SEGMENT.split(cmd):
        if SKIP_SEG.match(seg):
            continue
        while ASSIGN.match(seg):
            seg = ASSIGN.sub("", seg, count=1)
        if not seg.strip():
            continue
        return bool(READ_CMD.match(seg))
    return False


def _one_kind(b: dict[str, Any], ship: re.Pattern[str]) -> str:
    name = b.get("name")
    if name in ("Agent", "Task"):
        return "dispatch"
    if name in ("Write", "Edit", "NotebookEdit"):
        return "edit"
    if name in ("Read", "Grep", "Glob"):
        return "read"
    if name == "Skill":
        return "skill"
    if name != "Bash":
        return "other"
    cmd = _cmd(b)
    if _wait_kind(cmd):
        return "wait"
    for kind, rx in (("ship", ship), ("dispatch", DISPATCH), ("test", TEST)):
        if rx.search(cmd):
            return kind
    if SL.search(cmd):
        return "sl"
    return "read" if _is_read(cmd) else "other"


def lead_kind(blocks: list[Any]) -> str:
    uses = _uses(blocks)
    if not uses:
        return "text"
    ship = ship_rx()  # once per call, not per tool-use block
    kinds = {_one_kind(b, ship) for b in uses}
    return next(k for k in LEAD_ORDER if k in kinds)


def main_kind(blocks: list[Any]) -> str:
    uses = _uses(blocks)
    if not uses:
        return "text"
    for b in uses:
        m = MAIN_CMD.search(_cmd(b)) if b.get("name") == "Bash" else None
        if m:
            verb: str = m.group(1)
            return verb
    return "other"


def _ts(e: dict[str, Any]) -> float | None:
    s = e.get("timestamp")
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if isinstance(s, str) else None
    except ValueError:
        return None


def _content(e: dict[str, Any]) -> list[dict[str, Any]]:
    m = e.get("message")
    c = m.get("content") if isinstance(m, dict) else None
    if isinstance(c, str):
        return [{"type": "text", "text": c}]
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


def _result_text(b: dict[str, Any]) -> str:
    c = b.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        joined: str = "\n".join(x.get("text", "") for x in c if isinstance(x, dict) and isinstance(x.get("text"), str))
        return joined
    return ""


def _fleet_result(text: str) -> str:
    lines = [ln.lstrip() for ln in text.splitlines()]
    if any(ln.startswith("TIMEOUT") for ln in lines):
        return "timeout"
    if any(ln.startswith("BUSY") for ln in lines):
        return "busy"
    return "report"


def waits(path: str | Path) -> dict[str, Any]:
    out = {"wakeups": dict(EMPTY), "blocked_wait_s": 0.0}
    uses: dict[Any, Any] = {}
    seen_results: set[Any] = set()
    first_prompt = True
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except Exception:
        return out
    wk = out["wakeups"]
    blocked = 0.0
    for ln in lines:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        t = _ts(e)
        blocks = _content(e)
        if e.get("type") == "assistant":
            for b in _uses(blocks):
                wk_kind = _wait_kind(_cmd(b)) if b.get("name") == "Bash" else None
                if wk_kind and b.get("id") not in uses:
                    uses[b.get("id")] = (wk_kind, t)
        elif e.get("type") == "user":
            texts = [b.get("text", "") for b in blocks if b.get("type") == "text" and isinstance(b.get("text"), str)]
            for b in blocks:
                uid = b.get("tool_use_id")
                if b.get("type") != "tool_result" or uid not in uses or uid in seen_results:
                    continue
                seen_results.add(uid)
                kind, t0 = uses[uid]
                if kind == "fleet":
                    kind = _fleet_result(_result_text(b))
                wk[kind] += 1
                if t is not None and t0 is not None:
                    blocked += max(0.0, t - t0)
            if e.get("isMeta") or not any(x.strip() and not x.lstrip().startswith("<") for x in texts):
                continue
            if first_prompt:
                first_prompt = False
            else:
                wk["prompt"] += 1
    out["blocked_wait_s"] = round(blocked, 1)
    return out
