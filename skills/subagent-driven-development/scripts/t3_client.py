#!/usr/bin/env python3
"""Thin wrapper over the T3 Code `t3` CLI: JSON in and out, errors as T3Error (a HerdrError, so callers catch one type)."""

# Complexity notation:
# n = argument count, m = message length, r = rows listed, output = bytes the CLI prints
from __future__ import annotations  # O(1)

import json  # O(1)
import os  # O(1)
import re  # O(1)
import subprocess  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

import herdr_client  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Sequence  # O(1)


class T3Error(herdr_client.HerdrError):  # code is missing, timeout, signal, exit or parse | O(1)
    pass  # O(1)


def settle_line(thread: str) -> str:  # the one text of the t3-settle line the coordinator model acts on (#1565) | O(1)
    return f"t3-settle: call t3_thread_organize action=settle threadId={thread}"  # O(1)


def binary() -> str:  # SUPERLITE_T3_BIN, then T3CODE_CLI_PATH, then t3 | O(1)
    return os.environ.get("SUPERLITE_T3_BIN") or os.environ.get("T3CODE_CLI_PATH") or "t3"  # O(1)


def _run(args: Sequence[str], stdin: str | None = None) -> str:  # O(n + m + output)
    try:  # O(1)
        p = subprocess.run([binary(), *args], input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=30)  # O(n + m + output)
    except OSError as e:  # O(1)
        raise T3Error("missing", str(e))  # O(1)
    except subprocess.TimeoutExpired:  # O(1)
        raise T3Error("timeout", f"t3 {' '.join(args[:2])} timed out")  # O(1)
    if p.returncode < 0:  # killed by a signal: the backend may have accepted the call | O(1)
        raise T3Error("signal", f"t3 {' '.join(args[:2])} was killed by signal {-p.returncode}")  # O(1)
    if p.returncode >= 128:  # 1-127 mean the CLI answered; 128+ is a signal exit seen through a shell, so a run may exist | O(1)
        raise T3Error("signal", f"t3 {' '.join(args[:2])} exited {p.returncode}")  # O(1)
    if p.returncode != 0:  # O(1)
        for text in (p.stderr, p.stdout):  # O(1)
            line = next((x.strip() for x in text.splitlines() if x.strip()), "")  # O(output)
            if line:  # O(1)
                raise T3Error("exit", line)  # O(1)
        raise T3Error("exit", f"t3 {' '.join(args[:2])} exited {p.returncode}")  # O(1)
    return p.stdout  # O(1)


def _json(args: Sequence[str], stdin: str | None = None) -> object:  # O(n + m + output)
    out = _run(args, stdin)  # O(n + m + output)
    try:  # O(1)
        return json.loads(out)  # O(output)
    except ValueError:  # O(1)
        raise T3Error("parse", out[:200])  # O(1)


def _obj(args: Sequence[str], stdin: str | None = None) -> dict[str, Any]:  # O(n + m + output)
    payload = _json(args, stdin)  # O(n + m + output)
    if not isinstance(payload, dict):  # O(1)
        raise T3Error("parse", str(payload)[:200])  # O(1)
    return payload  # O(1)


def thread_start(project: str, message: str, title: str, provider: str, model: str, effort: str | None = None) -> dict[str, Any]:  # O(m + output)
    args = ["thread", "start", project, "-", "--title", title, "--provider", provider, "--model", model]  # O(1)
    if effort:  # O(1)
        args += ["--option", f"effort={effort}"]  # O(1)
    return _obj([*args, "--json"], message)  # O(m + output)


def thread_send(thread: str, message: str) -> dict[str, Any]:  # O(m + output)
    return _obj(["thread", "send", thread, "-", "--json"], message)  # O(m + output)


def thread_show(thread: str, messages: int = 3) -> dict[str, Any]:  # O(output)
    return _obj(["thread", "show", thread, "--messages", str(messages), "--json"])  # O(output)


def thread_list(project: str) -> list[dict[str, Any]]:  # O(r)
    rows = _json(["thread", "list", "--project", project, "--json"])  # O(r)
    if not isinstance(rows, list):  # O(1)
        raise T3Error("parse", str(rows)[:200])  # O(1)
    return [x for x in rows if isinstance(x, dict)]  # O(r)


def workflow_start(workflow: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:  # O(m + output)
    return _obj(["workflow", "start", workflow, "--key", key, "--input", json.dumps(payload), "--json"])  # O(m + output)


def workflow_show(run: str) -> dict[str, Any]:  # O(output)
    return _obj(["workflow", "show", run, "--json"])  # O(output)


def workflow_cancel(run: str) -> dict[str, Any]:  # O(output)
    return _obj(["workflow", "cancel", run, "--json"])  # O(output)


def project_add(path: str, title: str) -> tuple[str | None, str]:  # (project id or None, added | unarchived | exists) | O(output)
    try:  # O(1)
        out = _run(["project", "add", path, "--title", title])  # O(output)
    except T3Error as e:  # O(1)
        if e.code == "exit" and ("ProjectAlreadyExists" in e.message or "already exists" in e.message):  # O(len message)
            return None, "exists"  # O(1)
        raise  # O(1)
    m = re.search(r"(Added|Unarchived) project (\S+) ", out)  # O(output)
    if not m:  # O(1)
        raise T3Error("parse", out[:200])  # O(1)
    pid: str = m.group(2)  # O(1)
    return pid, str(m.group(1)).lower()  # O(1)


def project_remove(project: str, force: bool = True) -> None:  # O(output)
    _run(["project", "remove", project, *(["--force"] if force else [])])  # O(output)
