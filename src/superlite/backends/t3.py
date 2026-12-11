"""Thin wrapper over the T3 Code `t3` CLI: JSON in and out, errors as T3Error (a HerdrError, so callers catch one type)."""

from __future__ import annotations

import errno
import json
import os
import re
import subprocess
from typing import TYPE_CHECKING, Any

from superlite.backends import herdr as herdr_client

if TYPE_CHECKING:
    from collections.abc import Sequence


class T3Error(herdr_client.HerdrError):  # code is missing, e2big, timeout, signal, exit or parse
    pass


def settle_line(thread: str) -> str:  # the one text of the t3-settle line the coordinator model acts on (#1565)
    return f"t3-settle: call t3_thread_organize action=settle threadId={thread}"


def binary() -> str:  # SUPERLITE_T3_BIN, then T3CODE_CLI_PATH, then t3
    return os.environ.get("SUPERLITE_T3_BIN") or os.environ.get("T3CODE_CLI_PATH") or "t3"


def _run(args: Sequence[str], stdin: str | None = None) -> str:
    try:
        p = subprocess.run([binary(), *args], input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=30)
    except OSError as e:
        if e.errno == errno.E2BIG:  # the kernel refused the exec: t3 never ran (#1934)
            raise T3Error("e2big", f"t3 {' '.join(args[:2])}: argument list over the OS limit (E2BIG)")
        raise T3Error("missing", str(e))
    except subprocess.TimeoutExpired:
        raise T3Error("timeout", f"t3 {' '.join(args[:2])} timed out")
    if p.returncode < 0:  # killed by a signal: the backend may have accepted the call
        raise T3Error("signal", f"t3 {' '.join(args[:2])} was killed by signal {-p.returncode}")
    if p.returncode >= 128:  # 1-127 mean the CLI answered; 128+ is a signal exit seen through a shell, so a run may exist
        raise T3Error("signal", f"t3 {' '.join(args[:2])} exited {p.returncode}")
    if p.returncode != 0:
        for text in (p.stderr, p.stdout):
            line = next((x.strip() for x in text.splitlines() if x.strip()), "")
            if line:
                raise T3Error("exit", line)
        raise T3Error("exit", f"t3 {' '.join(args[:2])} exited {p.returncode}")
    return p.stdout


def _json(args: Sequence[str], stdin: str | None = None) -> object:
    out = _run(args, stdin)
    try:
        return json.loads(out)
    except ValueError:
        raise T3Error("parse", out[:200])


def _obj(args: Sequence[str], stdin: str | None = None) -> dict[str, Any]:
    payload = _json(args, stdin)
    if not isinstance(payload, dict):
        raise T3Error("parse", str(payload)[:200])
    return payload


def thread_start(project: str, message: str, title: str, provider: str, model: str, effort: str | None = None) -> dict[str, Any]:
    args = ["thread", "start", project, "-", "--title", title, "--provider", provider, "--model", model]
    if effort:
        args += ["--option", f"effort={effort}"]
    return _obj([*args, "--json"], message)


def thread_send(thread: str, message: str) -> dict[str, Any]:
    return _obj(["thread", "send", thread, "-", "--json"], message)


def thread_show(thread: str, messages: int = 3) -> dict[str, Any]:
    return _obj(["thread", "show", thread, "--messages", str(messages), "--json"])


def thread_list(project: str) -> list[dict[str, Any]]:
    rows = _json(["thread", "list", "--project", project, "--json"])
    if not isinstance(rows, list):
        raise T3Error("parse", str(rows)[:200])
    return [x for x in rows if isinstance(x, dict)]


def workflow_start(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
    return _obj(["workflow", "start", workflow, "--key", key, "--input", json.dumps(payload), "--json"])


def workflow_show(run: str) -> dict[str, Any]:
    return _obj(["workflow", "show", run, "--json"])


def workflow_cancel(run: str) -> dict[str, Any]:
    return _obj(["workflow", "cancel", run, "--json"])


def project_add(path: str, title: str) -> tuple[str | None, str]:  # (project id or None, added | unarchived | exists)
    try:
        out = _run(["project", "add", path, "--title", title])
    except T3Error as e:
        if e.code == "exit" and ("ProjectAlreadyExists" in e.message or "already exists" in e.message):
            return None, "exists"
        raise
    m = re.search(r"(Added|Unarchived) project (\S+) ", out)
    if not m:
        raise T3Error("parse", out[:200])
    pid: str = m.group(2)
    return pid, str(m.group(1)).lower()


def project_remove(project: str, force: bool = True) -> None:
    _run(["project", "remove", project, *(["--force"] if force else [])])
