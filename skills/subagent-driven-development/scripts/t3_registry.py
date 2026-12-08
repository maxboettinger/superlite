#!/usr/bin/env python3
"""Worker registry for T3 workers: what a T3 thread needs to become a superlite worker.

T3 passes no environment and no flags to a thread, so a launcher reads them from here.
Layout: `<SUPERLITE_HOME>/harness/workers/<nonce>/` holds `env` and `argv` (NUL-separated), `meta` (JSON), `thread`
(the bound thread id, created no-clobber) and `retired`; `by-thread/<key>` holds the nonce of a bound thread.
Library: root(), new_nonce(), title(), nonce_from_title(), strip_argv(), write(), bind(), thread_of(), nonce_of(),
retire(), retired(), entries(). Stdlib only.
"""
# Complexity notation:
# n = items in an env or argv; e = entries in the registry; l = length of a value
from __future__ import annotations  # O(1)

import json  # O(1)
import os  # O(1)
import re  # O(1)
import secrets  # O(1)
import sys  # O(1)
from collections.abc import Mapping, Sequence  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import state  # noqa: E402 | O(1)

TITLE_RE = re.compile(r"^sl-[^ ]+ [a-z-]+ [0-9a-f]{16}$")  # O(1)
STRIPPED_FLAGS = ("--model", "--effort", "--settings", "--plugin-dir", "--append-system-prompt")  # O(1) T3 drops these, each with its value
ARGV_FLAGS = frozenset({"--agent", "--permission-mode", "--allowedTools", "--disallowedTools", "--strict-mcp-config",  # O(1) a unit test compares them with fleet and fleet_roles; the bash launcher copies them
                        "--no-chrome", "--disable-slash-commands", "--mcp-config", "--add-dir"})
ENV_KEYS = frozenset({"SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_AGENT", "SUPERLITE_STATE_DIR", "SUPERLITE_FINAL_REVIEW",  # O(1) same
                      "CLAUDE_CODE_PLUGIN_CACHE_DIR", "GH_CONFIG_DIR", "SUPERLITE_FLEET_ROOT_SESSION", "SUPERLITE_FLEET_ROLE",
                      "CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION", "CLAUDE_CODE_PROMPT_CACHE_TTL", "SUPERLITE_FLEET_MCP_NOTE"})
_ONE_VALUE = frozenset({"--agent", "--permission-mode", "--mcp-config", "--add-dir"})  # O(1) flags that take exactly one value; the tool lists run to the next `--` word


def root() -> Path:  # O(1)
    return state.home() / "harness" / "workers"  # O(1)


def new_nonce() -> str:  # O(1)
    return secrets.token_hex(8)  # O(1)


def title(name: str, role: str, nonce: str) -> str:  # O(l)
    return f"{name} {role} {nonce}"  # O(l)


def nonce_from_title(title: str) -> str | None:  # O(l)
    return title.rsplit(" ", 1)[1] if TITLE_RE.match(title) else None  # O(l)


def strip_argv(argv: Sequence[str]) -> list[str]:  # a copy of argv without the flags T3 drops and their values | O(n)
    out: list[str] = []  # O(1)
    skip = False  # O(1)
    for a in argv:  # O(n)
        if skip:  # the value of a stripped flag | O(1)
            skip = False  # O(1)
        elif a in STRIPPED_FLAGS:  # O(1)
            skip = True  # O(1)
        else:  # O(1)
            out.append(a)  # O(1)
    return out  # O(1)


def _check_argv(argv: Sequence[str]) -> None:  # raise ValueError for a flag outside ARGV_FLAGS; a flag's value is no flag | O(n)
    value = False  # O(1)
    for a in argv:  # O(n)
        if value:  # O(1)
            value = False  # O(1)
        elif a.startswith("--"):  # O(1)
            if a not in ARGV_FLAGS:  # O(1)
                raise ValueError(f"argv flag {a} is not allowed in a worker record")  # O(l)
            value = a in _ONE_VALUE  # O(1)


def _atomic(path: Path, data: bytes) -> None:  # temp file in the same folder, then replace | O(l)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")  # O(1)
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)  # O(1)
    try:  # O(1)
        with os.fdopen(fd, "wb") as f:  # O(1)
            f.write(data)  # O(l)
        os.replace(tmp, path)  # O(1)
    except BaseException:  # O(1)
        Path(tmp).unlink(missing_ok=True)  # O(1)
        raise  # O(1)


def write(nonce: str, env: Mapping[str, str], argv: Sequence[str], meta: Mapping[str, Any]) -> Path:  # O(n * l)
    items = {k: v for k, v in env.items() if k != "CLAUDE_CONFIG_DIR"}  # O(n)
    for k in items:  # O(n)
        if k not in ENV_KEYS:  # O(1)
            raise ValueError(f"env key {k} is not allowed in a worker record")  # O(l)
    _check_argv(argv)  # O(n)
    d = root() / nonce  # O(1)
    d.mkdir(mode=0o700, parents=True, exist_ok=True)  # O(1)
    _atomic(d / "env", b"".join(f"{k}={v}".encode() + b"\0" for k, v in items.items()))  # O(n * l)
    _atomic(d / "argv", b"".join(a.encode() + b"\0" for a in argv))  # O(n * l)
    _atomic(d / "meta", json.dumps(dict(meta), sort_keys=True).encode())  # O(l)
    return d  # O(1)


def _read(path: Path) -> str | None:  # the stripped text of a file, None when missing or empty | O(l)
    try:  # O(1)
        return path.read_text(encoding="utf-8").strip() or None  # O(l)
    except OSError:  # O(1)
        return None  # O(1)


def thread_of(nonce: str) -> str | None:  # O(l)
    return _read(root() / nonce / "thread")  # O(l)


def nonce_of(thread_id: str) -> str | None:  # O(l)
    return _read(root() / "by-thread" / state.harness_key(thread_id))  # O(l)


def bind(nonce: str, thread_id: str) -> bool:  # bind NONCE to THREAD_ID unless another thread holds it; whether the entry names THREAD_ID | O(l)
    f = root() / nonce / "thread"  # O(1)
    tmp = f.with_name(f".thread.{secrets.token_hex(4)}.tmp")  # O(1)
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)  # O(1)
    try:  # a complete file is linked into place, so no reader sees an empty one | O(1)
        with os.fdopen(fd, "w", encoding="utf-8") as h:  # O(1)
            h.write(thread_id)  # O(l)
        os.link(tmp, f)  # O(1) fails when the name exists, which is the no-clobber check
    except FileExistsError:  # O(1)
        held = thread_of(nonce)  # O(l)
        if held is None:  # an empty file from a crashed older writer binds nothing | O(1)
            os.replace(tmp, f)  # O(1)
        elif held != thread_id:  # O(1)
            return False  # O(1)
    finally:  # O(1)
        tmp.unlink(missing_ok=True)  # O(1)
    (root() / "by-thread").mkdir(mode=0o700, parents=True, exist_ok=True)  # O(1)
    _atomic(root() / "by-thread" / state.harness_key(thread_id), nonce.encode())  # O(l)
    return True  # O(1)


def retire(nonce: str) -> None:  # O(1)
    _atomic(root() / nonce / "retired", b"")  # O(1)


def retired(nonce: str) -> bool:  # O(1)
    return (root() / nonce / "retired").exists()  # O(1)


def entries() -> list[dict[str, Any]]:  # every worker record with its thread, retired flag and meta | O(e * l)
    out: list[dict[str, Any]] = []  # O(1)
    base = root()  # O(1)
    if not base.is_dir():  # O(1)
        return out  # O(1)
    for d in sorted(base.iterdir()):  # O(e)
        if d.name == "by-thread" or not d.is_dir():  # O(1)
            continue  # O(1)
        try:  # O(1)
            meta = json.loads((d / "meta").read_text(encoding="utf-8"))  # O(l)
        except (OSError, ValueError):  # O(1)
            meta = {}  # O(1)
        out.append({"nonce": d.name, "thread": thread_of(d.name), "retired": retired(d.name), "meta": meta})  # O(l)
    return out  # O(e)
