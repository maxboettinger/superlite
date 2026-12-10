"""Shared JSON object reader, atomic file writer and lock-file helper. Stdlib only."""
# Complexity notation:
#   k = bytes of the file
from __future__ import annotations  # O(1)
from contextlib import contextmanager  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any, IO  # O(1)
import json  # O(1)
import os  # O(1)
import time  # O(1)
import uuid  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Generator  # O(1)

if os.name == "nt":  # O(1)
    import msvcrt  # O(1)

    def _lock(f: IO[Any]) -> None:  # O(1) per attempt
        f.seek(0)  # O(1)
        while True:  # O(1) per attempt: retries until the lock is free (contention wait)
            try:  # O(1)
                msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)  # O(1)
                return  # O(1)
            except OSError:  # O(1)
                time.sleep(0.01)  # O(1) 10 ms sleep per retry

    def _unlock(f: IO[Any]) -> None:  # O(1)
        f.seek(0)  # O(1)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)  # O(1)
else:  # O(1)
    import fcntl  # O(1)

    def _lock(f: IO[Any]) -> None:  # O(1)
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)  # O(1) + blocks until the lock is free

    def _unlock(f: IO[Any]) -> None:  # O(1)
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)  # O(1)


def read_object(path: str | Path, *, errors: str = "strict") -> dict[str, Any]:  # O(k)
    """The JSON object in path; {} when the file is missing, unreadable, not JSON or not an object."""
    try:  # O(1)
        data = json.loads((path if isinstance(path, Path) else Path(path)).read_text(encoding="utf-8", errors=errors))  # O(k)
    except (OSError, ValueError, RecursionError):  # O(1)
        return {}  # O(1)
    return data if isinstance(data, dict) else {}  # O(1)


def write_atomic(path: str | Path, data: str | bytes, *, mode: int = 0o666, mkdir: bool = True) -> None:  # O(k)
    """Replace path with data through a temp file in the same folder; the temp file goes on any failure."""
    target = path if isinstance(path, Path) else Path(path)  # O(1)
    if mkdir:  # O(1)
        target.parent.mkdir(parents=True, exist_ok=True)  # O(depth)
    tmp = target.parent / f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"  # O(1)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)  # O(1)
    fd = os.open(tmp, flags, mode)  # O(1)
    try:  # O(1)
        if isinstance(data, str):  # O(1)
            try:  # O(1)
                tfp = os.fdopen(fd, "w", encoding="utf-8")  # text keeps the platform newline handling | O(1)
            except BaseException:  # O(1)
                os.close(fd)  # fdopen did not take the descriptor | O(1)
                raise  # O(1)
            with tfp:  # O(1)
                tfp.write(data)  # O(k)
        else:  # O(1)
            try:  # O(1)
                bfp = os.fdopen(fd, "wb")  # O(1)
            except BaseException:  # O(1)
                os.close(fd)  # fdopen did not take the descriptor | O(1)
                raise  # O(1)
            with bfp:  # O(1)
                bfp.write(data)  # O(k)
        os.replace(tmp, target)  # O(1)
    except BaseException:  # O(1)
        try:  # O(1)
            tmp.unlink()  # O(1)
        except OSError:  # O(1)
            pass  # O(1)
        raise  # O(1)


@contextmanager  # O(1)
def locked(path: str | Path, *, best_effort: bool = False) -> Generator[None]:  # O(1) + blocks until the lock is free
    """Hold an exclusive lock on the file at path (created when missing) for the block.

    best_effort runs the block unlocked when the file cannot be opened or locked."""
    f: IO[str] | None = None  # O(1)
    try:  # O(1)
        f = open(path, "a")  # O(1)
        _lock(f)  # O(1)
    except BaseException as e:  # closes the handle on an interrupt too | O(1)
        if f is not None:  # O(1)
            f.close()  # O(1)
        if not (best_effort and isinstance(e, OSError)):  # O(1)
            raise  # O(1)
        f = None  # O(1)
    if f is None:  # outside the handler, so the block's errors carry no lock error | O(1)
        yield  # O(1)
        return  # O(1)
    with f:  # O(1)
        try:  # O(1)
            yield  # O(1)
        finally:  # O(1)
            _unlock(f)  # O(1)
