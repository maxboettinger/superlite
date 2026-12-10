#!/usr/bin/env python3
"""Thin wrapper over the herdr CLI: JSON in and out, errors as HerdrError."""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import subprocess
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Mapping, Sequence


class HerdrError(Exception):
    delivery: str  # set by the sender after construction, read with getattr and a default
    retried: str  # set by the sender after construction, read with getattr and a default

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


_MACHINE: contextvars.ContextVar[str | None] = contextvars.ContextVar("herdr_machine", default=None)  # the saved Herdr machine every routed call runs on


@contextlib.contextmanager
def on(machine: str | None) -> Generator[None]:
    """Route every Herdr call inside the block to the saved machine `machine` (`--machine`); None routes locally."""
    token = _MACHINE.set(machine or None)
    try:
        yield
    finally:
        _MACHINE.reset(token)


def _run(args: Sequence[str], timeout_ms: float, env: Mapping[str, str] | None, routed: bool = True) -> str:
    machine = _MACHINE.get() if routed else None
    if machine:
        args = ["--machine", machine] + list(args)
    exe = os.environ.get("SUPERLITE_HERDR_BIN") or "herdr"
    full = dict(os.environ)
    full.update(env or {})
    try:
        p = subprocess.run([exe] + list(args), capture_output=True, text=True, timeout=timeout_ms / 1000 + 5, env=full)
    except FileNotFoundError as e:
        raise HerdrError("missing", str(e))
    except subprocess.TimeoutExpired:
        raise HerdrError("timeout", f"herdr {' '.join(args[:2])} timed out")
    if p.returncode != 0:
        for text in (p.stderr, p.stdout):  # herdr 0.9.5 writes its error JSON to stderr
            try:
                body = json.loads(text)
            except ValueError:
                continue
            err = body.get("error") if isinstance(body, dict) else None
            if isinstance(err, dict):
                raise HerdrError(str(err.get("code") or "error"), str(err.get("message", "")))
        raise HerdrError("exit", (p.stderr or p.stdout or "").strip())
    return p.stdout


def call(args: Sequence[str], timeout_ms: int = 30000, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    out = _run(args, timeout_ms, env)
    try:
        payload = json.loads(out)
    except ValueError:
        raise HerdrError("parse", out[:200])
    if not isinstance(payload, dict):
        raise HerdrError("parse", out[:200])
    if payload.get("error"):
        err = payload["error"]
        if not isinstance(err, dict):
            raise HerdrError("error", str(err))
        raise HerdrError(str(err.get("code") or "error"), str(err.get("message", "")))
    result: dict[str, Any] = payload.get("result", {})
    return result


def read_text(args: Sequence[str], timeout_ms: int = 30000, env: Mapping[str, str] | None = None, routed: bool = True) -> str:
    return _run(args, timeout_ms, env, routed)


def _rows(args: list[str], timeout_ms: int) -> list[dict[str, Any]]:  # a bare JSON array, never routed to a machine
    try:
        rows = json.loads(read_text(args, timeout_ms, routed=False))
    except ValueError:
        raise HerdrError("parse", " ".join(args))
    if not isinstance(rows, list):
        raise HerdrError("parse", " ".join(args))
    return [x for x in rows if isinstance(x, dict)]


def machines() -> list[dict[str, Any]]:
    """The saved Herdr machines (id, label, target, session, enabled, selected)."""
    return _rows(["machine", "list", "--json"], 10000)


def machine_status(label: str, timeout_ms: int = 10000) -> str:
    """`reachable`, `unreachable: <error>` or `unknown machine <label>`."""
    for row in _rows(["machine", "status", label, "--json"], timeout_ms):
        if row.get("label") == label:
            st = str(row.get("status") or "unknown")
            return f"{st}: {row['error']}" if row.get("error") else st
    return f"unknown machine {label}"


def _pick(r: object, *path: str | int) -> object:
    try:
        node: Any = r  # parsed JSON
        for k in path:
            node = node[k]
        return node
    except (KeyError, TypeError, IndexError):
        raise HerdrError("parse", "expected result." + ".".join(str(k) for k in path))


def _env_flags(env_vars: Mapping[str, str | None]) -> list[str]:
    out: list[str] = []
    for k, v in env_vars.items():
        if v != "" and v is not None:
            out += ["--env", f"{k}={v}"]
    return out


def create_workspace(label: str, cwd: str, env_vars: Mapping[str, str | None]) -> tuple[str, str]:
    r = call(["workspace", "create", "--label", label, "--cwd", cwd] + _env_flags(env_vars) + ["--no-focus"])
    _pick(r, "workspace", "workspace_id"), _pick(r, "root_pane", "pane_id")  # validate
    ids: tuple[str, str] = (r["workspace"]["workspace_id"], r["root_pane"]["pane_id"])
    return ids


def create_tab(workspace_id: str, cwd: str, env_vars: Mapping[str, str | None]) -> tuple[str, str]:
    r = call(["tab", "create", "--workspace", workspace_id, "--cwd", cwd] + _env_flags(env_vars) + ["--no-focus"])
    _pick(r, "tab", "tab_id"), _pick(r, "root_pane", "pane_id")  # validate
    ids: tuple[str, str] = (r["tab"]["tab_id"], r["root_pane"]["pane_id"])
    return ids


def pane_layout(pane_id: str) -> list[dict[str, Any]]:
    """Panes of the tab holding `pane_id`, as [{"pane_id", "rows", "cols"}] (herdr's `rect` height and width)."""
    panes = _pick(call(["pane", "layout", "--pane", pane_id]), "layout", "panes")
    if not isinstance(panes, list):
        raise HerdrError("parse", "expected result.layout.panes to be a list")
    out = [{"pane_id": _pick(x, "pane_id"), "rows": _pick(x, "rect", "height"), "cols": _pick(x, "rect", "width")} for x in panes]
    if not all(isinstance(x["rows"], int) and isinstance(x["cols"], int) for x in out):  # a null size would crash the placement with a TypeError
        raise HerdrError("parse", "expected integer pane sizes in result.layout.panes")
    return out


def split_pane(pane_id: str, direction: str, cwd: str, env_vars: Mapping[str, str | None]) -> str:
    r = call(["pane", "split", pane_id, "--direction", direction, "--cwd", cwd] + _env_flags(env_vars) + ["--no-focus"])
    _pick(r, "pane", "pane_id")  # validate
    pane: str = r["pane"]["pane_id"]
    return pane


def _status(r: object) -> str:  # result.agent.agent_status; HerdrError("parse") when missing
    return str(_pick(r, "agent", "agent_status"))


def start_agent(name: str, pane_id: str, argv: Sequence[str], timeout_ms: int = 90000) -> str:
    r = call(["agent", "start", name, "--kind", "claude", "--pane", pane_id, "--timeout", str(timeout_ms), "--"] + list(argv), timeout_ms)
    return _status(r)


def agent_state(name: str) -> str:
    r = call(["agent", "get", name])
    return _status(r)


def agents() -> list[dict[str, Any]]:
    """Every named agent herdr lists (name, agent_status, pane_id, cwd); an agent nobody named has no `name` and is dropped."""
    r = call(["agent", "list"])
    _pick(r, "agents")  # validate
    return [x for x in r["agents"] if isinstance(x, dict) and x.get("name")]


def session_of(agent: object) -> str | None:
    """The agent's session id (`agent_session.value`), or None."""
    sess = agent.get("agent_session") if isinstance(agent, dict) else None
    val = sess.get("value") if isinstance(sess, dict) else None
    return val if isinstance(val, str) and val else None


def agent_session(name: str) -> str | None:
    return session_of(_pick(call(["agent", "get", name]), "agent"))


def all_agents() -> list[dict[str, Any]]:
    """Every agent herdr lists, named or not; non-dict rows are dropped."""
    r = call(["agent", "list"])
    _pick(r, "agents")  # validate
    return [x for x in r["agents"] if isinstance(x, dict)]


def pane_exists(pane_id: str) -> bool:
    try:
        call(["pane", "get", pane_id])
    except HerdrError as e:
        if e.code in ("missing", "timeout"):  # herdr itself is not reachable: say nothing about the pane
            raise
        return False
    return True


def agent_states() -> dict[str, str]:
    rows = agents()
    for x in rows:
        _pick(x, "agent_status")  # validate
    return {x["name"]: x["agent_status"] for x in rows}


def read_screen(name: str, lines: int = 40, source: str = "visible") -> str:
    return read_text(["agent", "read", name, "--source", source, "--lines", str(lines)])


def _untils(until: Iterable[str]) -> list[str]:
    out: list[str] = []
    for u in until:
        out += ["--until", u]
    return out


def prompt(name: str, text: str, until: Iterable[str], timeout_ms: int) -> str:
    r = call(["agent", "prompt", name, text, "--wait"] + _untils(until) + ["--timeout", str(timeout_ms)], timeout_ms)
    return _status(r)


def send_keys(name: str, keys: Iterable[str]) -> None:
    call(["agent", "send-keys", name] + list(keys))


def wait_state(name: str, until: Iterable[str], timeout_ms: int) -> str:
    r = call(["agent", "wait", name] + _untils(until) + ["--timeout", str(timeout_ms)], timeout_ms)
    return _status(r)


def exit_agent(name: str, slash: bool = False) -> None:  # #930: a lean agent (--disable-slash-commands) answers /exit with "Unknown command", so slash=False sends nothing (the caller's pane close ends it); slash=True (a lead) sends /exit plain (a bare --timeout needs --wait in herdr 0.9.5), then waits for the agent to go
    if not slash:
        return
    call(["agent", "prompt", name, "/exit"])  # only a failed prompt raises
    try:
        wait_state(name, ["unknown"], 10000)
    except HerdrError:  # the agent already gone, or never reported unknown: the caller closes the pane next
        pass


def run_in_pane(pane_id: str, command: str) -> str:  # types `command` into the pane's shell and runs it; raw stdout, the reply shape is not pinned
    return read_text(["pane", "run", pane_id, command])


def close_pane(pane_id: str) -> None:
    call(["pane", "close", pane_id])


def close_workspace(workspace_id: str) -> None:
    call(["workspace", "close", workspace_id])
