"""Flat event view of a stream-json run and the loader for a task's checks.py and setup.py. Stdlib only."""
# Complexity notation:
#   n = lines of the stream, b = content blocks of the stream
from __future__ import annotations  # O(1)
from dataclasses import dataclass  # O(1)
from pathlib import Path  # O(1)
from types import ModuleType  # O(1)
from typing import Any  # O(1)
import importlib.util  # O(1)
import os  # O(1)
import json  # O(1)


@dataclass(frozen=True)  # O(1)
class Event:  # O(1)
    i: int  # O(1)
    kind: str  # O(1) "tool" or "text"
    name: str  # O(1) tool name, "" for text
    input: dict[str, Any]  # O(1)
    text: str  # O(1)
    turn: int  # O(1) 1-based assistant message number


def events(text: str) -> list[Event]:  # O(n + b)
    """Tool calls and text blocks of the root's assistant messages, in order; a new message id starts a new turn."""
    out: list[Event] = []  # O(1)
    turn, last = 0, None  # O(1)
    for raw in text.splitlines():  # O(n)
        try:  # O(1)
            row = json.loads(raw)  # O(len(line))
        except ValueError:  # O(1)
            continue  # O(1)
        if not isinstance(row, dict) or row.get("type") != "assistant" or row.get("parent_tool_use_id") is not None:  # O(1)
            continue  # O(1)
        msg = row.get("message")  # O(1)
        if not isinstance(msg, dict):  # O(1)
            continue  # O(1)
        mid = msg.get("id")  # O(1)
        if mid is None or mid != last:  # O(1)
            turn += 1  # O(1)
        last = mid  # O(1)
        blocks = msg.get("content")  # O(1)
        for b in blocks if isinstance(blocks, list) else []:  # O(blocks of the line)
            if not isinstance(b, dict):  # O(1)
                continue  # O(1)
            if b.get("type") == "tool_use":  # O(1)
                inp = b.get("input")  # O(1)
                out.append(Event(len(out), "tool", str(b.get("name", "")), inp if isinstance(inp, dict) else {}, "", turn))  # O(1)
            elif b.get("type") == "text":  # O(1)
                out.append(Event(len(out), "text", "", {}, str(b.get("text", "")), turn))  # O(1)
    return out  # O(1)


def first_index(evs: list[Event], kind: str, names: set[str]) -> int | None:  # O(len(evs))
    """Index of the first event of this kind whose name is in names, or None."""
    for e in evs:  # O(len(evs))
        if e.kind == kind and e.name in names:  # O(1)
            return e.i  # O(1)
    return None  # O(1)


def rel_path(workspace: Path, path: str) -> str:  # O(len(path))
    """The path relative to the workspace when it lies under it (resolved forms compared), else the path unchanged; forward slashes."""
    flat = path.replace("\\", "/")  # O(len(path))
    if not path or not os.path.isabs(path):  # O(1)
        return flat  # O(1)
    for base, target in ((workspace, Path(path)), (workspace.resolve(), Path(path).resolve())):  # O(1)
        try:  # O(1)
            return target.relative_to(base).as_posix()  # O(len(path))
        except ValueError:  # O(1)
            continue  # O(1)
    return flat  # O(1)


def load_module(path: Path) -> ModuleType:  # O(file size)
    """Load a task file by path as `bench_task_<task id>_<stem>`; nothing enters sys.modules."""
    name = f"bench_task_{path.parent.name}_{path.stem}"  # O(1)
    spec = importlib.util.spec_from_file_location(name, path)  # O(1)
    if spec is None or spec.loader is None:  # O(1)
        raise ImportError(f"cannot load {path}")  # O(1)
    mod = importlib.util.module_from_spec(spec)  # O(1)
    spec.loader.exec_module(mod)  # O(file size)
    return mod  # O(1)
