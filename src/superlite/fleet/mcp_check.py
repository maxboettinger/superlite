#!/usr/bin/env python3
"""Check one MCP server before a fleet worker gets it (#576).

`xcode` (or a `mcpbridge` command) needs the macOS desktop session; a stdio server must answer an MCP `initialize` and `tools/list`
handshake. Results are cached per run for 10 minutes. Library: check, probe. Stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from collections.abc import Iterable
from typing import Any

from superlite.testing import gui_session
from superlite.core import jsonfile

CHECK_TIMEOUT_S = 15.0  # seconds one handshake may take
CHECK_TTL_S = 600  # seconds a cached result holds
CACHE = "mcp-check.json"  # under <sd>/fleet/
PROTOCOL = "2025-06-18"


def _read_lines(stream: Iterable[str], q: queue.Queue[str | None]) -> None:  # reader thread: stdout lines into the queue, None at EOF
    try:
        for line in stream:
            q.put(line)
    except (OSError, ValueError):
        pass
    q.put(None)


def _send(proc: subprocess.Popen[str], obj: dict[str, Any]) -> bool:  # one JSON line to the server, False when its stdin is closed
    try:
        assert proc.stdin is not None  # started with stdin=PIPE
        proc.stdin.write(json.dumps(obj) + "\n")
        proc.stdin.flush()
        return True
    except (OSError, ValueError):
        return False


def _reply(proc: subprocess.Popen[str], q: queue.Queue[str | None], want: int, deadline: float) -> tuple[str, dict[str, Any] | None]:  # ("ok"|"eof"|"timeout", the id reply)
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            return "timeout", None
        try:
            line = q.get(timeout=left)
        except queue.Empty:
            return "timeout", None
        if line is None:
            return "eof", None
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if isinstance(msg, dict) and msg.get("id") == want and ("result" in msg or "error" in msg):
            return "ok", msg


def _signal(proc: subprocess.Popen[str], sig: int) -> None:  # signal the whole process group (POSIX), else only the child
    try:
        if hasattr(os, "killpg"):
            os.killpg(proc.pid, sig)
        elif sig == signal.SIGTERM:
            proc.terminate()
        else:
            proc.kill()
    except OSError:
        pass


def _stop(proc: subprocess.Popen[str]) -> None:  # SIGTERM the group, wait 2 s, SIGKILL it; stdout is left to the daemon reader
    _signal(proc, signal.SIGTERM)
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    _signal(proc, getattr(signal, "SIGKILL", signal.SIGTERM))  # a wrapper that exited may leave a grandchild
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    try:
        assert proc.stdin is not None  # started with stdin=PIPE
        proc.stdin.close()
    except (OSError, ValueError):
        pass


def _err(msg: dict[str, Any]) -> str:  # the message of an error reply
    e = msg.get("error")
    return str(e.get("message", e)) if isinstance(e, dict) else str(e)


def probe(definition: dict[str, Any], cwd: str | Path | None = None, timeout: float = CHECK_TIMEOUT_S) -> str | None:  # None when the server answers tools/list, else why not
    env = {**os.environ, **{str(k): str(v) for k, v in (definition.get("env") or {}).items()}}
    cmd = str(definition.get("command", ""))
    path = shutil.which(cmd, path=env.get("PATH")) if cmd else None
    if not path:
        return f"command {cmd} not found"
    args = [str(a) for a in definition.get("args") or []]
    try:
        proc = subprocess.Popen([path, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                cwd=cwd, env=env, text=True, start_new_session=os.name != "nt")
    except OSError as e:
        return f"could not start {cmd}: {e.strerror or e}"
    try:
        q: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=_read_lines, args=(proc.stdout, q), daemon=True).start()
        deadline = time.monotonic() + timeout
        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "superlite-fleet", "version": "1"}}}
        _send(proc, init)
        for want, method in ((1, "initialize"), (2, "tools/list")):
            if want == 2:
                _send(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})
                _send(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            state, msg = _reply(proc, q, want, deadline)
            if state == "timeout":
                return f"did not answer tools/list in {timeout:g} s"
            if state == "eof":
                try:
                    code = proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    code = "?"
                return f"exited before answering tools/list (exit {code})"
            if msg is not None and "error" in msg:
                return f"{method} error: {_err(msg)}"
        return None
    finally:
        _stop(proc)


def _gui_reason(name: str, definition: dict[str, Any]) -> str | None:  # the xcode server needs the desktop session
    args = [str(a) for a in definition.get("args") or []]
    if not (name == "xcode" or "mcpbridge" in args) or sys.platform != "darwin":
        return None
    kind = gui_session.session_kind()
    if kind in (None, "Aqua"):
        return None
    return f"no macOS GUI session (launchctl managername: {kind}, not Aqua)"


def _load(path: Path) -> dict[str, Any]:  # the cache, {} when missing or not a JSON object
    return jsonfile.read_object(path)


def _store(path: Path, data: dict[str, Any]) -> None:  # atomic write, an OSError is ignored
    try:
        jsonfile.write_atomic(path, json.dumps(data))
    except OSError:
        pass


def check(name: str, definition: dict[str, Any], sd: str | Path | None = None, cwd: str | Path | None = None) -> str | None:  # None when the server is usable, else one reason
    if os.environ.get("SUPERLITE_MCP_CHECK") == "0":
        return None
    why = _gui_reason(name, definition)
    if why:
        return why
    if definition.get("url") or definition.get("type") in ("http", "sse"):
        return None
    key = name + ":" + hashlib.sha1(json.dumps(definition, sort_keys=True).encode()).hexdigest()[:12]
    path = Path(sd) / "fleet" / CACHE if sd else None
    cache = _load(path) if path else {}
    hit = cache.get(key)
    if isinstance(hit, dict) and isinstance(hit.get("at"), (int, float)) and 0 <= time.time() - hit["at"] < CHECK_TTL_S:
        cached: str | None = hit.get("why")
        return cached
    why = probe(definition, cwd)
    if path:
        cache[key] = {"why": why, "at": time.time()}
        _store(path, cache)
    return why
