#!/usr/bin/env python3
"""Arrival-order queue of the runs waiting for a toolchain's full-suite lock (B153, #655).

`<lock>.queue` holds a JSON list of waiters `{"id", "pid", "root", "task", "time", "seen"}`, oldest first,
changed under an flock on `<lock>.guard`; every write goes through a temp file and `os.replace`.
`join` adds a waiter (once per id), drops the dead ones (pid gone, or unseen for `STALE` s) and returns its place;
`leave` removes it. A queue file that is missing or not a JSON list reads empty.
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import time
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # no Path at import: a test imports this with os.name = "nt"
import jsonfile  # noqa: E402

try:
    import fcntl
except ImportError:
    fcntl = None

STALE = 600.0  # seconds a waiter may go unseen before its place is dropped


def pid_alive(pid: object) -> bool:  # True when a process with this pid exists; PermissionError counts alive
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, OverflowError, ValueError):
        return False
    return True


def queue_path(lock: str | Path) -> Path:  # the queue file next to a lock file
    return Path(str(lock) + ".queue")


def read(lock: str | Path) -> list[dict[str, Any]]:  # the queue entries, [] when the file is missing or broken
    if queue_path(lock).is_symlink():
        return []
    try:
        data = json.loads(queue_path(lock).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in data if isinstance(e, dict) and isinstance(e.get("id"), str)] if isinstance(data, list) else []


def write(lock: str | Path, entries: list[dict[str, Any]]) -> None:  # replace the queue file through a temp file
    path = queue_path(lock)
    jsonfile.write_atomic(path, json.dumps(entries), mode=0o600, mkdir=False)


@contextlib.contextmanager
def guarded(lock: str | Path) -> Generator[None, None, None]:  # hold the flock on `<lock>.guard`
    Path(lock).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(str(lock) + ".guard", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def seen_ok(entry: dict[str, Any], now: float) -> bool:  # True when the entry was seen within STALE seconds
    seen = entry.get("seen", entry.get("time"))
    return isinstance(seen, (int, float)) and not isinstance(seen, bool) and now - seen <= STALE


def snapshot(entries: list[dict[str, Any]], entry_id: str) -> dict[str, Any]:  # place, queued and first entry for an id
    ids = [e["id"] for e in entries]
    return {"place": ids.index(entry_id) + 1 if entry_id in ids else len(ids) + 1, "queued": len(ids), "first": entries[0] if entries else None}


def join(lock: str | Path, entry: dict[str, Any], alive: Callable[[object], bool] = pid_alive, now: float | None = None) -> dict[str, Any]:  # add or refresh a waiter; returns {"place", "queued", "first"}
    now = time.time() if now is None else now
    with guarded(lock):
        old = read(lock)
        kept = [e for e in old if e["id"] != entry["id"] and seen_ok(e, now) and alive(e.get("pid"))]
        mine = next((e for e in old if e["id"] == entry["id"]), None)
        if mine is not None:  # a refresh keeps the arrival place
            slot = [e["id"] for e in old].index(entry["id"])
            before = len([e for e in old[:slot] if e["id"] != entry["id"] and seen_ok(e, now) and alive(e.get("pid"))])
            kept.insert(before, dict(entry, time=mine.get("time", entry.get("time"))))
        else:
            kept.append(dict(entry))
        if kept != old:
            write(lock, kept)
        return snapshot(kept, entry["id"])


def leave(lock: str | Path, entry_id: str) -> None:  # remove a waiter; an unknown id changes nothing
    with guarded(lock):
        old = read(lock)
        kept = [e for e in old if e["id"] != entry_id]
        if len(kept) != len(old):
            write(lock, kept)
