#!/usr/bin/env python3
"""Shared store of green test-layer hashes, the run lock and the last green file manifest."""
from __future__ import annotations  # O(1)
import json  # O(1)
import os  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import contextlib  # O(1)
import shlex  # O(1)
from collections.abc import Generator  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)

SCRIPTS = str(Path(__file__).resolve().parent.parent / "skills" / "subagent-driven-development" / "scripts")  # O(1)
if SCRIPTS not in sys.path:  # O(1)
    sys.path.append(SCRIPTS)  # appended, so it never shadows a module of scripts/ | O(1)
import jsonfile  # noqa: E402  # O(1)

KEEP = 200  # O(1)  newest green hashes kept per layer
STILL_ACTIVE = 259  # O(1)  Windows GetExitCodeProcess value of a live process


def store_path(root: Path) -> Path:  # O(1)
    try:  # O(1)
        r = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=root, capture_output=True, text=True)  # O(1)
    except OSError:  # O(1)
        return Path(root) / ".superlite" / "test-layers.json"  # O(1)
    if r.returncode != 0 or not r.stdout.strip():  # O(1)
        return Path(root) / ".superlite" / "test-layers.json"  # O(1)
    return (Path(root) / r.stdout.strip()).resolve() / "superlite" / "test-layers.json"  # O(1)


def read_json(path: Path) -> dict[str, Any]:  # O(size)
    return jsonfile.read_object(path)  # O(size)


def write_json(path: Path, data: dict[str, Any], sort_keys: bool = True) -> None:  # O(size)
    jsonfile.write_atomic(path, json.dumps(data, indent=1, sort_keys=sort_keys), mode=0o600)  # O(size)


def layer_entry(store: Path, layer: str) -> dict[str, Any]:  # O(1)
    layers = read_json(store).get("layers")  # O(size)
    entry = layers.get(layer) if isinstance(layers, dict) else None  # O(1)
    return entry if isinstance(entry, dict) else {}  # O(1)


def _checkout_files(entry: dict[str, Any], checkout: str | None) -> dict[str, Any] | None:  # O(1)
    if checkout is None:  # O(1)
        files = entry.get("files")  # O(1)
    else:  # O(1)
        checkouts = entry.get("checkouts")  # O(1)
        files = checkouts.get(checkout) if isinstance(checkouts, dict) else None  # O(1)
    return files if isinstance(files, dict) else None  # O(1)


def manifest_of(entry: dict[str, Any], checkout: str | None = None) -> dict[str, Any]:  # O(1)
    files = _checkout_files(entry, checkout)  # O(1)
    return {} if files is None else files  # O(1)


def is_green(store: Path, layer: str, digest: str) -> bool:  # O(1)
    green = layer_entry(store, layer).get("green")  # O(size)
    return isinstance(green, list) and digest in green  # O(KEEP)


@contextlib.contextmanager  # O(1)
def _lock(store: Path) -> Generator[None]:  # O(1)  exclusive sidecar lock around a read-modify-write; unlocked when unavailable
    path = Path(store).with_name("test-layers.lock")  # O(1)
    with contextlib.suppress(OSError):  # O(1)
        path.parent.mkdir(parents=True, exist_ok=True)  # O(depth)
    with jsonfile.locked(path, best_effort=True):  # O(wait)
        yield  # O(1)


def stamp_of(store: Path, layer: str, digest: str) -> dict[str, Any] | None:  # O(1)
    stamps = layer_entry(store, layer).get("stamps")  # O(size)
    rec = stamps.get(digest) if isinstance(stamps, dict) else None  # O(1)
    return rec if isinstance(rec, dict) else None  # O(1)


def record_green(store: Path, layer: str, digest: str, files: dict[str, str], checkout: str | None = None, stamp: dict[str, Any] | None = None) -> None:  # O(1)
    with _lock(store):  # O(wait)
        data = read_json(store)  # O(size)
        raw_layers = data.get("layers")  # O(1)
        layers = raw_layers if isinstance(raw_layers, dict) else {}  # O(1)
        raw_entry = layers.get(layer)  # O(1)
        entry = raw_entry if isinstance(raw_entry, dict) else {}  # O(1)
        raw_green = entry.get("green")  # O(1)
        old = raw_green if isinstance(raw_green, list) else []  # O(1)
        green = [d for d in old if d != digest] + [digest]  # O(KEEP)
        raw_checkouts = entry.get("checkouts")  # O(1)
        old_checkouts = raw_checkouts if isinstance(raw_checkouts, dict) else {}  # O(1)
        checkouts = {k: v for k, v in old_checkouts.items() if isinstance(v, dict) and os.path.isdir(k)}  # O(checkouts)
        new = {"green": green[-KEEP:]}  # O(1)
        raw_stamps = entry.get("stamps")  # O(1)
        old_stamps = raw_stamps if isinstance(raw_stamps, dict) else {}  # O(1)
        stamps = {d: v for d, v in old_stamps.items() if d in new["green"] and d != digest and isinstance(v, dict)}  # O(KEEP)
        if stamp is not None:  # O(1)
            stamps[digest] = stamp  # O(1)
        if stamps:  # O(1)
            new["stamps"] = stamps  # O(1)
        if checkout is None:  # O(1)
            new["files"] = dict(files)  # O(files)
        else:  # O(1)
            checkouts[checkout] = dict(files)  # O(files)
        if checkouts:  # O(1)
            new["checkouts"] = checkouts  # O(1)
        layers[layer] = new  # O(1)
        write_json(store, {"version": 1, "layers": layers})  # O(size)


def changed_files(store: Path, layer: str, files: dict[str, str], checkout: str | None = None) -> list[str]:  # O(1)
    last = manifest_of(layer_entry(store, layer), checkout)  # O(size)
    return sorted(p for p in set(files) | set(last) if files.get(p) != last.get(p))  # O(n log n)


def has_manifest(store: Path, layer: str, checkout: str | None = None) -> bool:  # O(1)
    return _checkout_files(layer_entry(store, layer), checkout) is not None  # O(size)


def lock_path(store: Path) -> Path:  # O(1)
    return Path(store).with_name("running.json")  # O(1)


def _records(lock: dict[str, Any], layer: str) -> dict[str, dict[str, Any]]:  # pid text to run record, oldest first | O(runs)
    held = lock.get(layer)  # O(1)
    if not isinstance(held, dict):  # O(1)
        return {}  # O(1)
    if "pid" in held:  # a flat record written before runs were keyed by pid | O(1)
        return {str(held["pid"]): held}  # O(1)
    return {k: v for k, v in held.items() if isinstance(v, dict)}  # O(runs)


def runs(store: Path, layer: str) -> list[dict[str, Any]]:  # O(size)
    return list(_records(read_json(lock_path(store)), layer).values())  # O(size)


def start_run(store: Path, layer: str, digest: str, pid: int, wait: str | None = None) -> None:  # O(size)
    with _lock(store):  # O(wait)
        lock = read_json(lock_path(store))  # O(size)
        records = {k: v for k, v in _records(lock, layer).items() if k != str(pid) and (_live(v) or resumable(v, True))}  # O(runs)
        records[str(pid)] = {"pid": pid, "digest": digest, **({"wait": wait} if wait else {})}  # O(1)
        lock[layer] = records  # O(1)
        write_json(lock_path(store), lock, sort_keys=False)  # insertion order is the run order | O(size)


def pending(store: Path, layer: str, digest: str | None = None) -> dict[str, Any]:  # the newest record, of these digests when given | O(size)
    found = [r for r in runs(store, layer) if digest is None or r.get("digest") == digest]  # O(runs)
    return found[-1] if found else {}  # O(1)


def end_run(store: Path, layer: str, pid: int | None = None) -> None:  # O(size)
    with _lock(store):  # O(wait)
        lock = read_json(lock_path(store))  # O(size)
        records = _records(lock, layer)  # O(runs)
        if records.pop(str(os.getpid() if pid is None else pid), None) is None:  # O(1)
            return  # O(1)
        if records:  # O(1)
            lock[layer] = records  # O(1)
        else:  # O(1)
            del lock[layer]  # O(1)
        write_json(lock_path(store), lock, sort_keys=False)  # O(size)


def pid_alive(pid: int) -> bool:  # O(1)
    try:  # O(1)
        return _pid_alive(pid)  # O(1)
    except Exception:  # O(1)  huge pid (OverflowError), ctypes.windll or ArgumentError: unknown means not alive
        return False  # O(1)


def _pid_alive(pid: int) -> bool:  # O(1)
    if os.name == "nt":  # O(1)  os.kill(pid, 0) would terminate the process on Windows
        import ctypes  # O(1)
        kernel32 = ctypes.windll.kernel32  # O(1)
        handle = kernel32.OpenProcess(0x1000, False, pid)  # O(1)  PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:  # O(1)
            return False  # O(1)
        code = ctypes.c_ulong()  # O(1)
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))  # O(1)
        kernel32.CloseHandle(handle)  # O(1)
        return bool(ok) and code.value == STILL_ACTIVE  # O(1)
    try:  # O(1)
        os.kill(pid, 0)  # O(1)
    except ProcessLookupError:  # O(1)
        return False  # O(1)
    except PermissionError:  # O(1)
        return True  # O(1)
    except OSError:  # O(1)
        return False  # O(1)
    return True  # O(1)


def _live(record: dict[str, Any]) -> bool:  # O(1)
    pid = record.get("pid")  # O(1)
    return isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 and pid_alive(pid)  # O(1)


def resumable(rec: dict[str, Any], unchecked: bool = False) -> bool:  # a str wait command, and a live pid or an existing summary file; a summary that cannot be checked gives `unchecked` | O(1)
    wait = rec.get("wait")  # O(1)
    if not isinstance(wait, str):  # O(1)
        return False  # O(1)
    try:  # O(1)
        summary = Path(shlex.split(wait)[-1])  # O(1)
    except (ValueError, IndexError):  # O(1)
        return False  # O(1)
    if _live(rec):  # O(1)
        return True  # O(1)
    try:  # O(1)
        return summary.exists()  # O(1)
    except OSError:  # O(1)  Python 3.10 to 3.13 raise PermissionError and other stat errors
        return unchecked  # O(1)


def running(store: Path, layer: str, digest: str) -> bool:  # O(size)
    return any(r.get("digest") == digest and _live(r) for r in runs(store, layer))  # O(runs)
