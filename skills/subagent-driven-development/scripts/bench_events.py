"""Flat event view of a stream-json run and the loader for a task's checks.py and setup.py. Stdlib only."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any
import importlib.util
import os
import json


@dataclass(frozen=True)
class Event:
    i: int
    kind: str  # "tool" or "text"
    name: str  # tool name, "" for text
    input: dict[str, Any]
    text: str
    turn: int  # 1-based assistant message number


def events(text: str) -> list[Event]:
    """Tool calls and text blocks of the root's assistant messages, in order; a new message id starts a new turn."""
    out: list[Event] = []
    turn, last = 0, None
    for raw in text.splitlines():
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("type") != "assistant" or row.get("parent_tool_use_id") is not None:
            continue
        msg = row.get("message")
        if not isinstance(msg, dict):
            continue
        mid = msg.get("id")
        if mid is None or mid != last:
            turn += 1
        last = mid
        blocks = msg.get("content")
        for b in blocks if isinstance(blocks, list) else []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                inp = b.get("input")
                out.append(Event(len(out), "tool", str(b.get("name", "")), inp if isinstance(inp, dict) else {}, "", turn))
            elif b.get("type") == "text":
                out.append(Event(len(out), "text", "", {}, str(b.get("text", "")), turn))
    return out


def first_index(evs: list[Event], kind: str, names: set[str]) -> int | None:
    """Index of the first event of this kind whose name is in names, or None."""
    for e in evs:
        if e.kind == kind and e.name in names:
            return e.i
    return None


def rel_path(workspace: Path, path: str) -> str:
    """The path relative to the workspace when it lies under it (resolved forms compared), else the path unchanged; forward slashes."""
    flat = path.replace("\\", "/")
    if not path or not os.path.isabs(path):
        return flat
    for base, target in ((workspace, Path(path)), (workspace.resolve(), Path(path).resolve())):
        try:
            return target.relative_to(base).as_posix()
        except ValueError:
            continue
    return flat


def load_module(path: Path) -> ModuleType:
    """Load a task file by path as `bench_task_<task id>_<stem>`; nothing enters sys.modules."""
    name = f"bench_task_{path.parent.name}_{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
