"""Shared JSON object reader, atomic file writer and lock-file helper. Stdlib only."""
from __future__ import annotations
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, IO
import json
import os
import time
import uuid

if TYPE_CHECKING:
    from collections.abc import Generator

if os.name == "nt":
    import msvcrt

    def _lock(f: IO[Any]) -> None:
        f.seek(0)
        while True:  # per attempt: retries until the lock is free (contention wait)
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
                return
            except OSError:
                time.sleep(0.01)  # 10 ms sleep per retry

    def _unlock(f: IO[Any]) -> None:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(f: IO[Any]) -> None:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)

    def _unlock(f: IO[Any]) -> None:
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def read_object(path: str | Path, *, errors: str = "strict") -> dict[str, Any]:
    """The JSON object in path; {} when the file is missing, unreadable, not JSON or not an object."""
    try:
        data = json.loads((path if isinstance(path, Path) else Path(path)).read_text(encoding="utf-8", errors=errors))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def read_json(path: str | Path, default: object = None, *, errors: str = "strict") -> object:
    """The JSON value in path, of any type; default when the file is missing, unreadable or not JSON."""
    try:
        return json.loads((path if isinstance(path, Path) else Path(path)).read_text(encoding="utf-8", errors=errors))
    except (OSError, ValueError, RecursionError):
        return default


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    """The JSON objects of a JSON Lines file, in order; a line that is not a JSON object is skipped, a missing or unreadable file gives []."""
    try:
        lines = (path if isinstance(path, Path) else Path(path)).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def write_atomic(path: str | Path, data: str | bytes, *, mode: int = 0o666, mkdir: bool = True) -> None:
    """Replace path with data through a temp file in the same folder; the temp file goes on any failure."""
    target = path if isinstance(path, Path) else Path(path)
    if mkdir:
        target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(tmp, flags, mode)
    try:
        if isinstance(data, str):
            try:
                tfp = os.fdopen(fd, "w", encoding="utf-8")  # text keeps the platform newline handling
            except BaseException:
                os.close(fd)  # fdopen did not take the descriptor
                raise
            with tfp:
                tfp.write(data)
        else:
            try:
                bfp = os.fdopen(fd, "wb")
            except BaseException:
                os.close(fd)  # fdopen did not take the descriptor
                raise
            with bfp:
                bfp.write(data)
        os.replace(tmp, target)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


@contextmanager
def locked(path: str | Path, *, best_effort: bool = False) -> Generator[None]:
    """Hold an exclusive lock on the file at path (created when missing) for the block.

    best_effort runs the block unlocked when the file cannot be opened or locked."""
    f: IO[str] | None = None
    try:
        f = open(path, "a")
        _lock(f)
    except BaseException as e:  # closes the handle on an interrupt too
        if f is not None:
            f.close()
        if not (best_effort and isinstance(e, OSError)):
            raise
        f = None
    if f is None:  # outside the handler, so the block's errors carry no lock error
        yield
        return
    with f:
        try:
            yield
        finally:
            _unlock(f)
