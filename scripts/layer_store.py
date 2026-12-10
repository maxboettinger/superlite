#!/usr/bin/env python3
"""Shared store of green test-layer hashes, the run lock and the last green file manifest."""
from __future__ import annotations
import json
import os
import subprocess
import sys
import contextlib
import shlex
from collections.abc import Generator
from pathlib import Path
from typing import Any

SCRIPTS = str(Path(__file__).resolve().parent.parent / "skills" / "subagent-driven-development" / "scripts")
if SCRIPTS not in sys.path:
    sys.path.append(SCRIPTS)  # appended, so it never shadows a module of scripts/
import jsonfile  # noqa: E402

KEEP = 200  # newest green hashes kept per layer
STILL_ACTIVE = 259  # Windows GetExitCodeProcess value of a live process


def store_path(root: Path) -> Path:
    try:
        r = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=root, capture_output=True, text=True)
    except OSError:
        return Path(root) / ".superlite" / "test-layers.json"
    if r.returncode != 0 or not r.stdout.strip():
        return Path(root) / ".superlite" / "test-layers.json"
    return (Path(root) / r.stdout.strip()).resolve() / "superlite" / "test-layers.json"


def read_json(path: Path) -> dict[str, Any]:
    return jsonfile.read_object(path)


def write_json(path: Path, data: dict[str, Any], sort_keys: bool = True) -> None:
    jsonfile.write_atomic(path, json.dumps(data, indent=1, sort_keys=sort_keys), mode=0o600)


def layer_entry(store: Path, layer: str) -> dict[str, Any]:
    layers = read_json(store).get("layers")
    entry = layers.get(layer) if isinstance(layers, dict) else None
    return entry if isinstance(entry, dict) else {}


def _checkout_files(entry: dict[str, Any], checkout: str | None) -> dict[str, Any] | None:
    if checkout is None:
        files = entry.get("files")
    else:
        checkouts = entry.get("checkouts")
        files = checkouts.get(checkout) if isinstance(checkouts, dict) else None
    return files if isinstance(files, dict) else None


def manifest_of(entry: dict[str, Any], checkout: str | None = None) -> dict[str, Any]:
    files = _checkout_files(entry, checkout)
    return {} if files is None else files


def is_green(store: Path, layer: str, digest: str) -> bool:
    green = layer_entry(store, layer).get("green")
    return isinstance(green, list) and digest in green


@contextlib.contextmanager
def _lock(store: Path) -> Generator[None]:  # exclusive sidecar lock around a read-modify-write; unlocked when unavailable
    path = Path(store).with_name("test-layers.lock")
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
    with jsonfile.locked(path, best_effort=True):
        yield


def stamp_of(store: Path, layer: str, digest: str) -> dict[str, Any] | None:
    stamps = layer_entry(store, layer).get("stamps")
    rec = stamps.get(digest) if isinstance(stamps, dict) else None
    return rec if isinstance(rec, dict) else None


def record_green(store: Path, layer: str, digest: str, files: dict[str, str], checkout: str | None = None, stamp: dict[str, Any] | None = None) -> None:
    with _lock(store):
        data = read_json(store)
        raw_layers = data.get("layers")
        layers = raw_layers if isinstance(raw_layers, dict) else {}
        raw_entry = layers.get(layer)
        entry = raw_entry if isinstance(raw_entry, dict) else {}
        raw_green = entry.get("green")
        old = raw_green if isinstance(raw_green, list) else []
        green = [d for d in old if d != digest] + [digest]
        raw_checkouts = entry.get("checkouts")
        old_checkouts = raw_checkouts if isinstance(raw_checkouts, dict) else {}
        checkouts = {k: v for k, v in old_checkouts.items() if isinstance(v, dict) and os.path.isdir(k)}
        new = {"green": green[-KEEP:]}
        raw_stamps = entry.get("stamps")
        old_stamps = raw_stamps if isinstance(raw_stamps, dict) else {}
        stamps = {d: v for d, v in old_stamps.items() if d in new["green"] and d != digest and isinstance(v, dict)}
        if stamp is not None:
            stamps[digest] = stamp
        if stamps:
            new["stamps"] = stamps
        if checkout is None:
            new["files"] = dict(files)
        else:
            checkouts[checkout] = dict(files)
        if checkouts:
            new["checkouts"] = checkouts
        layers[layer] = new
        write_json(store, {"version": 1, "layers": layers})


def changed_files(store: Path, layer: str, files: dict[str, str], checkout: str | None = None) -> list[str]:
    last = manifest_of(layer_entry(store, layer), checkout)
    return sorted(p for p in set(files) | set(last) if files.get(p) != last.get(p))


def has_manifest(store: Path, layer: str, checkout: str | None = None) -> bool:
    return _checkout_files(layer_entry(store, layer), checkout) is not None


def lock_path(store: Path) -> Path:
    return Path(store).with_name("running.json")


def _records(lock: dict[str, Any], layer: str) -> dict[str, dict[str, Any]]:  # pid text to run record, oldest first
    held = lock.get(layer)
    if not isinstance(held, dict):
        return {}
    if "pid" in held:  # a flat record written before runs were keyed by pid
        return {str(held["pid"]): held}
    return {k: v for k, v in held.items() if isinstance(v, dict)}


def runs(store: Path, layer: str) -> list[dict[str, Any]]:
    return list(_records(read_json(lock_path(store)), layer).values())


def start_run(store: Path, layer: str, digest: str, pid: int, wait: str | None = None) -> None:
    with _lock(store):
        lock = read_json(lock_path(store))
        records = {k: v for k, v in _records(lock, layer).items() if k != str(pid) and (_live(v) or resumable(v, True))}
        records[str(pid)] = {"pid": pid, "digest": digest, **({"wait": wait} if wait else {})}
        lock[layer] = records
        write_json(lock_path(store), lock, sort_keys=False)  # insertion order is the run order


def pending(store: Path, layer: str, digest: str | None = None) -> dict[str, Any]:  # the newest record, of these digests when given
    found = [r for r in runs(store, layer) if digest is None or r.get("digest") == digest]
    return found[-1] if found else {}


def end_run(store: Path, layer: str, pid: int | None = None) -> None:
    with _lock(store):
        lock = read_json(lock_path(store))
        records = _records(lock, layer)
        if records.pop(str(os.getpid() if pid is None else pid), None) is None:
            return
        if records:
            lock[layer] = records
        else:
            del lock[layer]
        write_json(lock_path(store), lock, sort_keys=False)


def pid_alive(pid: int) -> bool:
    try:
        return _pid_alive(pid)
    except Exception:  # huge pid (OverflowError), ctypes.windll or ArgumentError: unknown means not alive
        return False


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":  # os.kill(pid, 0) would terminate the process on Windows
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return bool(ok) and code.value == STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _live(record: dict[str, Any]) -> bool:
    pid = record.get("pid")
    return isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 and pid_alive(pid)


def resumable(rec: dict[str, Any], unchecked: bool = False) -> bool:  # a str wait command, and a live pid or an existing summary file; a summary that cannot be checked gives `unchecked`
    wait = rec.get("wait")
    if not isinstance(wait, str):
        return False
    try:
        summary = Path(shlex.split(wait)[-1])
    except (ValueError, IndexError):
        return False
    if _live(rec):
        return True
    try:
        return summary.exists()
    except OSError:  # Python 3.10 to 3.13 raise PermissionError and other stat errors
        return unchecked


def running(store: Path, layer: str, digest: str) -> bool:
    return any(r.get("digest") == digest and _live(r) for r in runs(store, layer))
