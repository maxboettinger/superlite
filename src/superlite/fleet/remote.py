#!/usr/bin/env python3
"""Remote fleet workers: the configured `remote_tree` command (push, read, drop, fetch) and the mirror of a remote worker's stop records.

`<home>/machine.json` `{"remote_tree": ["<cmd>", ...]}` names the command; `push --host H --name N [--base REV] [--file PATH]... --timeout S`
prints the remote tree's path, `read --host H PATH --offset N --timeout S` prints bytes, `fetch --host H --name N --ref R --timeout S` fetches the host tree's ref into the local repository and prints its sha, `drop --host H --name N --timeout S` removes the tree
(exit 0 ok, 1 failed, 2 usage, 3 unreachable). Every call gets `timeout_s + 10` s; a failure is a `RemoteError`, never a dead worker.
`sync(sd, wid)` copies the worker's new stop lines of the remote `metrics.jsonl` and the transcripts they name into `<sd>/remote/<wid>/`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from superlite.fleet import state as fs  # noqa: E402
from superlite.backends import herdr as hc  # noqa: E402
from superlite.core import jsonfile  # noqa: E402
from superlite.core import state  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable


class RemoteError(Exception):
    """A remote tree call failed; the message names the machine and the last stderr line."""


def tree_argv() -> list[str] | None:
    v = jsonfile.read_object(state.home() / "machine.json").get("remote_tree")
    return list(v) if isinstance(v, list) and v and all(isinstance(x, str) for x in v) else None


def target(label: str) -> str:
    if not any(m.get("label") == label and m.get("enabled") for m in hc.machines()):
        raise RemoteError(f"no enabled Herdr machine {label} (herdr machine list)")
    return label


def check(label: str) -> str:
    try:
        st = hc.machine_status(label, 10000)
    except hc.HerdrError as e:
        return f"herdr machine status failed: {getattr(e, 'message', '') or getattr(e, 'code', e)}"
    return "" if st == "reachable" else st


def _run(label: str, verb: str, args: list[str], cwd: str | Path | None, timeout_s: int) -> bytes:
    argv = tree_argv()
    if argv is None:
        raise RemoteError(f"no remote_tree command in {state.home() / 'machine.json'}")
    limit = timeout_s + 10
    try:
        p = subprocess.run([*argv, verb, "--host", label, *args, "--timeout", str(timeout_s)], cwd=cwd, capture_output=True, timeout=limit)
    except subprocess.TimeoutExpired:
        raise RemoteError(f"{label}: remote_tree {verb} timed out after {limit} s") from None
    except OSError as e:
        raise RemoteError(f"{label}: remote_tree {verb}: {e}") from None
    err = p.stderr.decode("utf-8", "replace").strip().splitlines()
    last = err[-1] if err else f"exit {p.returncode}"
    if p.returncode == 3:
        raise RemoteError(f"{label} unreachable: {last}")
    if p.returncode != 0:
        if verb in ("push", "fetch") or p.returncode == 2:
            raise RemoteError(f"{label}: remote_tree {verb}: {last}")
        raise _Failed(last)
    return p.stdout


class _Failed(Exception):  # exit 1 of read or drop: the caller decides
    pass


def push(label: str, root: str | Path, name: str, base: str | None, files: list[str], timeout_s: int = 120) -> str:
    args = ["--name", name, *(["--base", base] if base else []), *[x for f in files for x in ("--file", f)]]
    return _run(label, "push", args, root, timeout_s).decode("utf-8", "replace").strip()


def fetch(label: str, root: str | Path, name: str, ref: str, timeout_s: int = 120) -> str:
    """Bring the host tree's `ref` into the repository at `root` (as refs/maxapp/<label>/<name>/<ref without refs/>); the printed sha."""
    out = _run(label, "fetch", ["--name", name, "--ref", ref], root, timeout_s)
    return out.decode("utf-8", "replace").strip()


def tree_path(label: str, root: str | Path, name: str, base: str, timeout_s: int = 120) -> str:
    """The path the host gives the tree `name`: push it at `base`, read the printed path, drop it again (a failed drop is a RemoteError). A tree of that name already on the host is a RemoteError and stays untouched."""
    if any(t.get("name") == name for t in trees(label, root)):
        raise RemoteError(f"tree {name} exists on {label}; sl fleet collect or drop it first")
    path = push(label, root, name, base, [], timeout_s)
    drop(label, root, name, timeout_s)
    return path


def host_home(label: str, timeout_s: int = 20) -> str:
    """The home folder of the host `label`, read over ssh (`$SUPERLITE_SSH` replaces the ssh command)."""
    row = next((m for m in hc.machines() if m.get("label") == label), {})
    cmd = shlex.split(os.environ.get("SUPERLITE_SSH") or "ssh")
    try:
        p = subprocess.run([*cmd, "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", str(row.get("target") or label), 'printf %s "$HOME"'], capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        raise RemoteError(f"{label}: cannot read the host home: timed out after {timeout_s} s") from None
    except OSError as e:
        raise RemoteError(f"{label}: cannot read the host home: {e}") from None
    out = p.stdout.strip()
    if p.returncode != 0 or not out:
        err = p.stderr.strip().splitlines()
        raise RemoteError(f"{label}: cannot read the host home: {err[-1] if err else f'exit {p.returncode}'}")
    return out


def read(label: str, path: str, offset: int = 0, timeout_s: int = 30) -> bytes:
    try:
        return _run(label, "read", [path, "--offset", str(offset)], None, timeout_s)
    except _Failed as e:
        if "no such file" in str(e):
            return b""
        raise RemoteError(f"{label}: remote_tree read: {e}") from None


def drop(label: str, root: str | Path, name: str, timeout_s: int = 60) -> bool:
    try:
        _run(label, "drop", ["--name", name], root, timeout_s)
    except _Failed as e:
        if "not found" in str(e):
            return False
        raise RemoteError(f"{label}: remote_tree drop: {e}") from None
    return True


def trees(label: str, root: str | Path, timeout_s: int = 30) -> list[dict[str, Any]]:
    """The host's trees of the store of `root`: [{name, base, path}]."""
    try:
        out = _run(label, "list", ["--json"], root, timeout_s)
    except _Failed as e:
        raise RemoteError(f"{label}: remote_tree list: {e}") from None
    try:
        found = json.loads(out.decode("utf-8", "replace"))["trees"]
    except (ValueError, KeyError, TypeError):
        raise RemoteError(f"{label}: remote_tree list printed no trees") from None
    return [t for t in found if isinstance(t, dict)] if isinstance(found, list) else []


def tree_name(sd: str | Path, wid: str) -> str:  # a new name per call: a reset W counter never reuses one; a spawn computes it once and the worker record keeps it
    project = Path(sd).resolve().parent
    return re.sub(r"[^A-Za-z0-9._-]+", "-", project.name).strip("-") + "-" + hashlib.sha256(str(Path(sd).resolve()).encode()).hexdigest()[:6] + "/" + wid + "-" + secrets.token_hex(3)


def plugin(label: str, superlite_root: str, timeout_s: int = 120) -> str:
    try:
        sha = subprocess.run(["git", "-C", superlite_root, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30).stdout.strip()
    except subprocess.TimeoutExpired:
        raise RemoteError(f"git rev-parse HEAD in {superlite_root} timed out after 30 s") from None
    except OSError as e:
        raise RemoteError(f"git rev-parse HEAD in {superlite_root}: {e}") from None
    if not sha:
        raise RemoteError(f"{superlite_root} has no git HEAD")
    return push(label, superlite_root, f"plugin/{sha[:12]}", sha, [], timeout_s)


def mapper(pairs: Iterable[tuple[str, str]]) -> Callable[[str], str]:
    pairs = sorted(pairs, key=lambda p: -len(p[0]))
    table = dict(pairs)
    if not table:
        return lambda text: text
    rx = re.compile(r"(?<![A-Za-z0-9_.\-/])(?:" + "|".join(re.escape(a) for a, _ in pairs) + r")(?![A-Za-z0-9_\-]|\.[A-Za-z0-9_])")
    return lambda text: rx.sub(lambda m: table[m.group(0)], text)


def sync(sd: str | Path, wid: str) -> int:
    """Mirror the worker's new stop lines and transcripts; the number of lines mirrored, -1 when the host is unreachable."""
    sd = Path(sd)
    out = sd / "remote" / wid
    n = 0
    with fs.locked(sd):  # the lock covers only the record, never a remote call
        live = ((fs.load(sd).get("workers") or {}).get(wid) or {}).get("remote")
        if not live:
            return 0
        rec = {**live, "tr": dict(live.get("tr") or {})}  # a private copy the remote reads advance
    start = rec.get("offset", 0)
    lines, chunks = [], []  # stop entries and (local file, new transcript bytes) to write once the lock is taken again
    try:
        new = read(rec["label"], rec["sd"].rstrip("/") + "/metrics.jsonl", start)
        end = new.rfind(b"\n") + 1
        for raw in new[:end].splitlines(keepends=True):
            try:
                e = json.loads(raw)
            except ValueError:
                e = None
            if isinstance(e, dict) and e.get("ev") == "stop" and e.get("agent_id") == wid:
                if e.get("transcript"):
                    e["transcript"] = _mirror(rec, e["transcript"], out, chunks)
                lines.append(e)
                n += 1
            rec["offset"] = rec.get("offset", 0) + len(raw)
    except RemoteError:
        n = -1
    with fs.locked(sd):
        data = fs.load(sd)
        live = ((data.get("workers") or {}).get(wid) or {}).get("remote")
        if not live:
            return 0
        if live.get("offset", 0) != start:  # a concurrent sync already appended these lines; offsets only move forward
            return -1 if n < 0 else 0
        if rec["offset"] != start:
            out.mkdir(parents=True, exist_ok=True)
            for local, chunk in chunks:
                with open(local, "ab") as fh:
                    fh.write(chunk)
            with open(out / "metrics.jsonl", "a", encoding="utf-8") as fh:
                fh.write("".join(json.dumps(e) + "\n" for e in lines))
            live["offset"], live["tr"] = rec["offset"], rec["tr"]
            fs.save(sd, data)
    return n


def _mirror(rec: dict[str, Any], remote_path: str, out: Path, chunks: list[tuple[Path, bytes]]) -> str:
    local = out / Path(remote_path).name
    tr = rec["tr"]
    chunk = read(rec["label"], remote_path, tr.get(remote_path, 0))
    if chunk:
        chunks.append((local, chunk))
        tr[remote_path] = tr.get(remote_path, 0) + len(chunk)
    return str(local)
