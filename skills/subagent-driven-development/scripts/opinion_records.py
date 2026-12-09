#!/usr/bin/env python3
"""Records of T3 opinion members: one JSON file per call in <sd>/opinions/threads, changed under one lock."""

# Complexity notation:
# r = record files, s = bytes of one record
from __future__ import annotations  # O(1)

import contextlib  # O(1)
import json  # O(1)
import os  # O(1)
import time  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

import jsonfile  # its lock works on Windows too | O(1)
import t3_registry  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Generator  # O(1)
    from pathlib import Path  # O(1)

OPEN = ("starting", "submitted", "pending")  # O(1)


@contextlib.contextmanager  # O(1)
def locked(sd: Path, *, folder: Path | None = None) -> Generator[None]:  # O(1) plus wait for the lock
    """Hold <folder>/lock (folder defaults to <sd>/opinions). Not reentrant: claim, update and move take it themselves, so call none of them inside."""
    d = base(sd, folder)  # O(1)
    d.mkdir(parents=True, exist_ok=True)  # O(1)
    with jsonfile.locked(d / "lock"):  # O(1) blocks until free
        yield  # O(1)


def base(sd: Path, folder: Path | None = None) -> Path:  # the space's state folder: `folder`, else <sd>/opinions | O(1)
    return folder if folder is not None else sd / "opinions"  # O(1)


def path(sd: Path, nonce: str, *, folder: Path | None = None) -> Path:  # O(1)
    return base(sd, folder) / "threads" / f"{nonce}.json"  # O(1)


def load(sd: Path, nonce: str, *, folder: Path | None = None) -> dict[str, Any] | None:  # O(s)
    try:  # O(1)
        data: dict[str, Any] = json.loads(path(sd, nonce, folder=folder).read_text(encoding="utf-8"))  # O(s)
    except FileNotFoundError:  # O(1)
        return None  # O(1)
    return data  # O(1)


def _save(sd: Path, rec: dict[str, Any], *, folder: Path | None = None) -> None:  # temp file then replace; the caller holds the lock | O(s)
    p = path(sd, rec["nonce"], folder=folder)  # O(1)
    jsonfile.write_atomic(p, json.dumps(rec))  # creates the folder | O(s)


def open_records(sd: Path, *, folder: Path | None = None) -> list[dict[str, Any]]:  # O(r * s + r log r)
    found = (load(sd, p.stem, folder=folder) for p in (base(sd, folder) / "threads").glob("*.json"))  # O(r * s)
    return sorted((x for x in found if x and x.get("state") in OPEN), key=lambda x: x.get("created", 0))  # O(r log r)


def claim(sd: Path, member: str, stage: str, fields: dict[str, Any], *, folder: Path | None = None) -> dict[str, Any] | None:  # O(r * s)
    """A new `starting` record for `member`, or None while that member has an open one."""
    with locked(sd, folder=folder):  # O(1)
        if any(x["member"] == member for x in open_records(sd, folder=folder)):  # O(r * s)
            return None  # O(1)
        rec = {"nonce": t3_registry.new_nonce(), "member": member, "stage": stage, "state": "starting",  # O(1)
               "opinion_pid": os.getpid(), "thread": None, "created": time.time(), **fields}  # O(s)
        _save(sd, rec, folder=folder)  # O(s)
    return rec  # O(1)


def update(sd: Path, nonce: str, *, folder: Path | None = None, **fields: Any) -> dict[str, Any]:  # noqa: ANN401 - any JSON value goes into the record | O(s)
    with locked(sd, folder=folder):  # O(1)
        rec = load(sd, nonce, folder=folder)  # O(s)
        if rec is None:  # O(1)
            raise FileNotFoundError(str(path(sd, nonce, folder=folder)))  # O(1)
        rec.update(fields)  # O(s)
        _save(sd, rec, folder=folder)  # O(s)
    return rec  # O(1)


def move(sd: Path, nonce: str, expect: str, *, folder: Path | None = None, **fields: Any) -> bool:  # noqa: ANN401 - any JSON value goes into the record | O(s)
    """Compare and set: write `fields` only while the record's state is `expect`, in one hold of the lock; False otherwise."""
    with locked(sd, folder=folder):  # O(1)
        rec = load(sd, nonce, folder=folder)  # O(s)
        if rec is None or rec.get("state") != expect:  # another writer was faster | O(1)
            return False  # O(1)
        _save(sd, {**rec, **fields}, folder=folder)  # O(s)
    return True  # O(1)


def pid_alive(pid: object) -> bool:  # O(1)
    """True when the process may run. Windows has no probe here (signal 0 is CTRL_C_EVENT there): unknown counts as alive, as in worktree.py."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:  # 0 and negatives name process groups | O(1)
        return False  # O(1)
    if os.name == "nt":  # every caller keeps the record or round open on True | O(1)
        return True  # O(1)
    try:  # O(1)
        os.kill(pid, 0)  # signal 0 only checks | O(1)
    except PermissionError:  # another user's process: alive | O(1)
        return True  # O(1)
    except (OSError, OverflowError):  # O(1)
        return False  # O(1)
    return True  # O(1)
