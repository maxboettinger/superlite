#!/usr/bin/env python3
"""Worker registry for T3 workers: what a T3 thread needs to become a superlite worker.

T3 passes no environment and no flags to a thread, so a launcher reads them from here.
Layout: `<SUPERLITE_HOME>/harness/workers/<nonce>/` holds `env` and `argv` (NUL-separated), `meta` (JSON), `thread`
(the bound thread id, created no-clobber) and `retired`; `by-thread/<key>` holds the nonce of a bound thread.
Library: root(), new_nonce(), title(), nonce_from_title(), strip_argv(), write(), bind(), thread_of(),
retire(), retired(), entries(). Stdlib only.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jsonfile  # noqa: E402
import state  # noqa: E402
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core.proc import new_nonce  # noqa: E402,F401 | moved there (W2.0); flat callers keep these names

TITLE_RE = re.compile(r"^sl-[^ ]+ [a-z-]+ [0-9a-f]{16}$")
STRIPPED_FLAGS = ("--model", "--effort", "--settings", "--plugin-dir", "--append-system-prompt")  # T3 drops these, each with its value
ARGV_FLAGS = frozenset({"--agent", "--permission-mode", "--allowedTools", "--disallowedTools", "--strict-mcp-config",  # a unit test compares them with fleet and fleet_roles; the bash launcher copies them
                        "--no-chrome", "--disable-slash-commands", "--mcp-config", "--add-dir"})
ENV_KEYS = frozenset({"SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_AGENT", "SUPERLITE_STATE_DIR", "SUPERLITE_FINAL_REVIEW",  # same
                      "CLAUDE_CODE_PLUGIN_CACHE_DIR", "GH_CONFIG_DIR", "SUPERLITE_FLEET_ROOT_SESSION", "SUPERLITE_FLEET_ROLE",
                      "CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION", "CLAUDE_CODE_PROMPT_CACHE_TTL", "SUPERLITE_FLEET_MCP_NOTE"})
_ONE_VALUE = frozenset({"--agent", "--permission-mode", "--mcp-config", "--add-dir"})  # flags that take exactly one value; the tool lists run to the next `--` word


def root() -> Path:
    return state.home() / "harness" / "workers"


def title(name: str, role: str, nonce: str) -> str:
    return f"{name} {role} {nonce}"


def nonce_from_title(title: str) -> str | None:
    return title.rsplit(" ", 1)[1] if TITLE_RE.match(title) else None


def strip_argv(argv: Sequence[str]) -> list[str]:  # a copy of argv without the flags T3 drops and their values
    out: list[str] = []
    skip = False
    for a in argv:
        if skip:  # the value of a stripped flag
            skip = False
        elif a in STRIPPED_FLAGS:
            skip = True
        else:
            out.append(a)
    return out


def _check_argv(argv: Sequence[str]) -> None:  # raise ValueError for a flag outside ARGV_FLAGS; a flag's value is no flag
    value = False
    for a in argv:
        if value:
            value = False
        elif a.startswith("--"):
            if a not in ARGV_FLAGS:
                raise ValueError(f"argv flag {a} is not allowed in a worker record")
            value = a in _ONE_VALUE


def _atomic(path: Path, data: bytes) -> None:  # temp file in the same folder, then replace
    jsonfile.write_atomic(path, data, mode=0o600, mkdir=False)


def write(nonce: str, env: Mapping[str, str], argv: Sequence[str], meta: Mapping[str, Any]) -> Path:
    items = {k: v for k, v in env.items() if k != "CLAUDE_CONFIG_DIR"}
    for k in items:
        if k not in ENV_KEYS:
            raise ValueError(f"env key {k} is not allowed in a worker record")
    _check_argv(argv)
    d = root() / nonce
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    _atomic(d / "env", b"".join(f"{k}={v}".encode() + b"\0" for k, v in items.items()))
    _atomic(d / "argv", b"".join(a.encode() + b"\0" for a in argv))
    _atomic(d / "meta", json.dumps(dict(meta), sort_keys=True).encode())
    return d


def _read(path: Path) -> str | None:  # the stripped text of a file, None when missing or empty
    try:
        return path.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def thread_of(nonce: str) -> str | None:
    return _read(root() / nonce / "thread")


def bind(nonce: str, thread_id: str) -> bool:  # bind NONCE to THREAD_ID unless another thread holds it; whether the entry names THREAD_ID
    f = root() / nonce / "thread"
    tmp = f.with_name(f".thread.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:  # a complete file is linked into place, so no reader sees an empty one
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            h.write(thread_id)
        os.link(tmp, f)  # fails when the name exists, which is the no-clobber check
    except FileExistsError:
        held = thread_of(nonce)
        if held is None:  # an empty file from a crashed older writer binds nothing
            os.replace(tmp, f)
        elif held != thread_id:
            return False
    finally:
        tmp.unlink(missing_ok=True)
    (root() / "by-thread").mkdir(mode=0o700, parents=True, exist_ok=True)
    _atomic(root() / "by-thread" / state.harness_key(thread_id), nonce.encode())
    return True


def retire(nonce: str) -> None:
    _atomic(root() / nonce / "retired", b"")


def retired(nonce: str) -> bool:
    return (root() / nonce / "retired").exists()


def entries() -> list[dict[str, Any]]:  # every worker record with its thread, retired flag and meta
    out: list[dict[str, Any]] = []
    base = root()
    if not base.is_dir():
        return out
    for d in sorted(base.iterdir()):
        if d.name == "by-thread" or not d.is_dir():
            continue
        try:
            meta = json.loads((d / "meta").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        out.append({"nonce": d.name, "thread": thread_of(d.name), "retired": retired(d.name), "meta": meta})
    return out
