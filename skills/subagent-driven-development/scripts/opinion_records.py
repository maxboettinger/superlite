#!/usr/bin/env python3
"""Records of T3 opinion members: one JSON file per call in <sd>/opinions/threads, changed under one lock."""

from __future__ import annotations

import contextlib
import json
import os
import time
from typing import TYPE_CHECKING, Any

import jsonfile  # its lock works on Windows too
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core import proc as core_proc

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

OPEN = ("starting", "submitted", "pending")


@contextlib.contextmanager
def locked(sd: Path, *, folder: Path | None = None) -> Generator[None]:
    """Hold <folder>/lock (folder defaults to <sd>/opinions). Not reentrant: claim, update and move take it themselves, so call none of them inside."""
    d = base(sd, folder)
    d.mkdir(parents=True, exist_ok=True)
    with jsonfile.locked(d / "lock"):
        yield


def base(sd: Path, folder: Path | None = None) -> Path:  # the space's state folder: `folder`, else <sd>/opinions
    return folder if folder is not None else sd / "opinions"


def path(sd: Path, nonce: str, *, folder: Path | None = None) -> Path:
    return base(sd, folder) / "threads" / f"{nonce}.json"


def load(sd: Path, nonce: str, *, folder: Path | None = None) -> dict[str, Any] | None:
    try:
        data: dict[str, Any] = json.loads(path(sd, nonce, folder=folder).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    return data


def _save(sd: Path, rec: dict[str, Any], *, folder: Path | None = None) -> None:  # temp file then replace; the caller holds the lock
    p = path(sd, rec["nonce"], folder=folder)
    jsonfile.write_atomic(p, json.dumps(rec))  # creates the folder


def open_records(sd: Path, *, folder: Path | None = None) -> list[dict[str, Any]]:
    found = (load(sd, p.stem, folder=folder) for p in (base(sd, folder) / "threads").glob("*.json"))
    return sorted((x for x in found if x and x.get("state") in OPEN), key=lambda x: x.get("created", 0))


def claim(sd: Path, member: str, stage: str, fields: dict[str, Any], *, folder: Path | None = None) -> dict[str, Any] | None:
    """A new `starting` record for `member`, or None while that member has an open one."""
    with locked(sd, folder=folder):
        if any(x["member"] == member for x in open_records(sd, folder=folder)):
            return None
        rec = {"nonce": core_proc.new_nonce(), "member": member, "stage": stage, "state": "starting",
               "opinion_pid": os.getpid(), "thread": None, "created": time.time(), **fields}
        _save(sd, rec, folder=folder)
    return rec


def update(sd: Path, nonce: str, *, folder: Path | None = None, **fields: Any) -> dict[str, Any]:  # noqa: ANN401 - any JSON value goes into the record
    with locked(sd, folder=folder):
        rec = load(sd, nonce, folder=folder)
        if rec is None:
            raise FileNotFoundError(str(path(sd, nonce, folder=folder)))
        rec.update(fields)
        _save(sd, rec, folder=folder)
    return rec


def move(sd: Path, nonce: str, expect: str, *, folder: Path | None = None, **fields: Any) -> bool:  # noqa: ANN401 - any JSON value goes into the record
    """Compare and set: write `fields` only while the record's state is `expect`, in one hold of the lock; False otherwise."""
    with locked(sd, folder=folder):
        rec = load(sd, nonce, folder=folder)
        if rec is None or rec.get("state") != expect:  # another writer was faster
            return False
        _save(sd, {**rec, **fields}, folder=folder)
    return True


def pid_alive(pid: object) -> bool:
    """True when the process may run. Windows has no probe here (signal 0 is CTRL_C_EVENT there): unknown counts as alive, as in worktree.py."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:  # 0 and negatives name process groups
        return False
    if os.name == "nt":  # every caller keeps the record or round open on True
        return True
    try:
        os.kill(pid, 0)  # signal 0 only checks
    except PermissionError:  # another user's process: alive
        return True
    except (OSError, OverflowError):
        return False
    return True
