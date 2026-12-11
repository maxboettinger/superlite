#!/usr/bin/env python3
"""Machine-wide ship lock: one lead ships at a time per repository (phase 3).

Lock file `<superlite home>/locks/ship-<repo slug>.lock` = {batch, lead, agent, repo, time} (ms, mode 0600). Every
operation holds an flock on `<lock>.guard`. A lock is stale when its agent is known and not live, or when it is older
than 2 hours. An unreadable, broken or symlinked lock is read as holder `?` (never followed, never released).
Waiters: `<lock>.queue` (JSON list of {batch, lead, agent, time, seen}) serves them first come first served (#588):
a free lock goes to the queue head only; a waiter whose agent Herdr no longer lists and that is unseen for 2 minutes, or any waiter unseen for 10 minutes, is dropped; a broken
queue file reads empty; `release` also drops the batch's entry.
Library: lock_path, acquire, release, holder, waiters. Stdlib only.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import sys
from pathlib import Path
from collections.abc import Collection, Generator, Mapping
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jsonfile  # noqa: E402

STALE_MS = 2 * 3600 * 1000
QUEUE_STALE_MS = 600000  # a waiter unseen this long leaves the queue
LIVE_GRACE_MS = 120000  # a waiter unseen this long and missing from the Herdr agent list leaves the queue


def lock_path(repo: str, home: str | Path | None = None) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", repo.lower()).strip("-")
    if not slug:
        raise ValueError(f"no usable repo name in {repo!r}")
    if home is None:
        import state
        home = state.home()
    return Path(home) / "locks" / f"ship-{slug}.lock"


@contextlib.contextmanager
def _guard(p: Path) -> Generator[None]:
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(str(p) + ".guard", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)  # blocking
        yield
    finally:
        os.close(fd)  # releases the flock


def _read(p: Path) -> dict[str, Any] | None:
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        return None
    unknown = {"batch": "?", "lead": "?", "agent": "?", "repo": "?", "time": int(st.st_mtime * 1000)}
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "r") as f:
            obj = json.load(f)
    except (OSError, ValueError):  # symlink, unreadable or broken
        return unknown
    return obj if isinstance(obj, dict) and obj.get("batch") and isinstance(obj.get("time"), int) else unknown


def _stale(h: dict[str, Any], live: Collection[str] | None, now_ms: int) -> bool:
    agent = h.get("agent")
    if agent not in (None, "?") and live is not None:  # Herdr readable: only a gone agent makes it stale
        return agent not in live
    age: int = now_ms - h["time"]
    return age > STALE_MS


def _write(p: Path, obj: object) -> None:
    jsonfile.write_atomic(p, json.dumps(obj), mode=0o600, mkdir=False)


def _qpath(p: Path) -> Path:
    return Path(str(p) + ".queue")


def _qread(p: Path) -> list[dict[str, Any]]:
    try:
        fd = os.open(_qpath(p), os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "r") as f:
            obj = json.load(f)
    except (OSError, ValueError):  # absent, symlinked or broken
        return []
    return obj if isinstance(obj, list) and all(isinstance(e, dict) for e in obj) else []


def _prune(q: list[dict[str, Any]], holder_batch: str | None, live: Collection[str] | None, now_ms: int) -> list[dict[str, Any]]:
    keep = []
    for e in q:
        agent = e.get("agent")
        seen = e.get("seen")
        if agent not in (None, "?") and live is not None and agent not in live and (not isinstance(seen, int) or now_ms - seen > LIVE_GRACE_MS):
            continue  # its agent is gone and it stopped polling
        if not isinstance(seen, int) or now_ms - seen > QUEUE_STALE_MS or e.get("batch") == holder_batch:
            continue
        keep.append(dict(e))  # a copy, so a refreshed seen differs from old and is written
    return keep


def acquire(p: str | Path, owner: Mapping[str, Any], live: Collection[str] | None, now_ms: int) -> dict[str, Any]:
    """Take the lock in request order; {"acquired", "holder" (previous or blocking one), "took_over", "place" (1-based wait, 0 when acquired), "queued", "first" (queue head or None)}."""
    p = Path(p)
    with _guard(p):
        h = _read(p)
        old = _qread(p)
        me = owner["batch"]
        live_holder = h is not None and not _stale(h, live, now_ms)
        q = _prune(old, h["batch"] if live_holder else None, live, now_ms)
        if h is not None and h["batch"] == me:
            rest = [e for e in q if e.get("batch") != me]
            if rest != old:
                _write(_qpath(p), rest)
            return {"acquired": True, "holder": None, "took_over": False, "place": 0, "queued": len(rest), "first": None}  # re-entry, nothing else written
        others = [e for e in q if e.get("batch") != me]
        if live_holder or (q and q[0].get("batch") != me):
            mine = next((e for e in q if e.get("batch") == me), None)
            if mine is None:
                q.append({**{k: owner.get(k) for k in ("batch", "lead", "agent")}, "time": now_ms, "seen": now_ms})
            else:
                mine["seen"] = now_ms
            if q != old:
                _write(_qpath(p), q)
            place = next(i for i, e in enumerate(q) if e.get("batch") == me) + 1
            return {"acquired": False, "holder": h if live_holder else None, "took_over": False, "place": place, "queued": len(q), "first": q[0]}
        _write(p, {**{k: owner.get(k) for k in ("batch", "lead", "agent", "repo")}, "time": now_ms})
        if others != old:
            _write(_qpath(p), others)
        return {"acquired": True, "holder": h, "took_over": h is not None, "place": 0, "queued": len(others), "first": None}


def release(p: str | Path, batch: str) -> bool:
    p = Path(p)
    with _guard(p):
        old = _qread(p)
        rest = [e for e in old if e.get("batch") != batch]
        if rest != old:
            _write(_qpath(p), rest)
        h = _read(p)
        if h is None or h["batch"] == "?" or h["batch"] != batch:
            return False
        os.unlink(p)
        return True


def holder(p: str | Path) -> dict[str, Any] | None:
    p = Path(p)
    if not p.parent.exists():
        return None
    with _guard(p):
        return _read(p)


def waiters(p: str | Path, now_ms: int) -> list[dict[str, Any]]:
    """The queue as it reads now, pruned but not written: [] when the lock folder is missing."""
    p = Path(p)
    if not p.parent.exists():
        return []
    with _guard(p):
        h = _read(p)
        live_holder = h is not None and not _stale(h, None, now_ms)
        return _prune(_qread(p), h["batch"] if live_holder else None, None, now_ms)
