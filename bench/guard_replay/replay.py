"""Run the PreToolUse hooks of hooks/hooks.json on one fixture in a scratch repository (#1533, D6)."""

from __future__ import annotations

import functools
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(1, str(Path(__file__).resolve().parents[2] / "src"))  # superlite.hooks.dispatch: the checks of an event

from guard_replay.corpus import ROOT, Fixture, HookRun, Outcome, Refusal  # noqa: E402

_HOOK_NAME = re.compile(r"hooks/([^/\"'\s]+)")


def matching_hooks(root: Path, tool: str) -> list[tuple[str, str]]:
    """(name, command) of every PreToolUse hook whose matcher fits the tool, in file order."""
    data = json.loads((root / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    found: list[tuple[str, str]] = []
    index = 0  # counts every command hook, so a name does not depend on the tool
    for entry in data.get("hooks", {}).get("PreToolUse", []):
        matcher = entry.get("matcher")
        # Claude Code matches every tool for an omitted, "" or "*" matcher
        fits = matcher in (None, "", "*") or re.fullmatch(matcher, tool) is not None
        for hook in entry.get("hooks", []):
            command = hook.get("command", "")
            if not command:
                continue
            for name, one, ok in _checks(command, tool, fits):
                if ok:
                    found.append((name or f"hook{index}", one))
                index += 1
    return found


def _checks(command: str, tool: str, fits: bool) -> list[tuple[str | None, str, bool]]:
    """(name, command, fits) per check: `hooks/dispatch" PreToolUse` runs each check of the event alone (`--only`), under
    the check's own matcher, so a refusal names its check; any other command is one hook named by its script."""
    if 'hooks/dispatch" PreToolUse' not in command:
        m = _HOOK_NAME.search(command)
        return [(m.group(1) if m else None, command, fits)]
    from superlite.hooks.dispatch import CHECKS, EVENTS
    out = []
    for name, override in EVENTS["PreToolUse"]:
        matcher = CHECKS[name].matcher if override is None else override
        ok = fits and (not matcher or re.fullmatch(matcher, tool) is not None)
        out.append((name, command.replace('hooks/dispatch" PreToolUse', f'hooks/dispatch" --only {name}'), ok))
    return out


def _payload(fx: Fixture, cwd: Path) -> bytes:
    payload: dict[str, object] = {
        "session_id": "guard-replay",
        "cwd": str(cwd),
        "hook_event_name": "PreToolUse",
        "tool_name": fx.tool,
        "tool_input": {"command": fx.command},
    }
    if fx.agent_type is not None:
        payload["agent_type"] = fx.agent_type
    if fx.agent_id is not None:
        payload["agent_id"] = fx.agent_id
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _denies(stdout: bytes) -> bool:
    try:
        data = json.loads(stdout.decode("utf-8", "replace"))
    except ValueError:
        return False
    if not isinstance(data, dict):
        return False
    spec = data.get("hookSpecificOutput")
    if isinstance(spec, dict) and spec.get("permissionDecision") == "deny":
        return True
    return bool(data.get("decision") == "block")


def _refusals(events: Path) -> tuple[Refusal, ...]:
    if not events.exists():
        return ()
    found: list[Refusal] = []
    for line in events.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("kind") == "gate" and row.get("decision") in ("block", "deny"):
            found.append(Refusal(row.get("hook"), row.get("rule"), row.get("target")))
    return tuple(found)


def replay(fx: Fixture, root: Path = ROOT, timeout: float = 30.0) -> Outcome:
    root = root.resolve()  # the hooks run in the scratch repository, not in the caller's folder
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        repo, home, bin_dir = base / "repo", base / "home", base / "bin"
        sl_home = repo / ".sl-home"
        for d in (repo, home, bin_dir, sl_home):
            d.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True, capture_output=True, env=_git_env(home))
        shim = bin_dir / "ps"
        shim.write_text("#!/bin/sh\nexit 0\n")
        shim.chmod(0o755)
        env = {
            "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
            "HOME": str(home),
            "SUPERLITE_HOME": str(sl_home),
            "SUPERLITE_STATE_DIR": str(repo / ".superlite"),
            "CLAUDE_PLUGIN_ROOT": str(root),
            "SUPERLITE_PYTHON": sys.executable,
        }
        if fx.role is not None:
            env["SUPERLITE_FLEET_ROLE"] = fx.role
        if fx.worker is not None:
            env["SUPERLITE_FLEET_WORKER"] = fx.worker
        payload = _payload(fx, repo)
        runs = [
            _run(name, command, payload, repo, env, timeout, hook=True)
            for name, command in matching_hooks(root, fx.tool)
        ]
        if fx.agent_type == "superlite:researcher" and fx.tool == "Bash":
            # hooks/researcher-bash exits 0 when its helper fails, so a helper crash would read as an allow.
            sl = root / "skills" / "subagent-driven-development" / "scripts" / "sl"
            helper = f"bash {shlex.quote(str(sl))} fleet_roles research-bash"
            runs.append(_run("researcher-bash helper", helper, payload, repo, env, timeout, hook=False))
        return Outcome(tuple(runs), _refusals(sl_home / "events.jsonl"))


def _run(name: str, command: str, payload: bytes, cwd: Path, env: dict[str, str], timeout: float, hook: bool) -> HookRun:
    """One command on the payload; a helper (hook False) never counts as a refusal."""
    start = time.monotonic()
    crash: str | None = None
    code = -1
    refused = False
    try:
        proc = subprocess.run(command, shell=True, input=payload, cwd=cwd, env=env, capture_output=True, timeout=timeout)
        code = proc.returncode
        refused = hook and (code == 2 or (code == 0 and _denies(proc.stdout)))
        traceback = b"Traceback (most recent call last):" in proc.stderr
        # A hook names its traceback first; the helper names its exit code first.
        if traceback and (hook or code in (0, 2)):
            crash = f"{name}: traceback"
        elif code not in (0, 2):
            crash = f"{name}: exit {code}"
    except subprocess.TimeoutExpired:
        crash = f"{name}: timeout"
    return HookRun(name, code, (time.monotonic() - start) * 1000, refused, crash)


def _git_env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env["HOME"] = str(home)
    return env


def make_runner(root: Path = ROOT, timeout: float = 30.0) -> Callable[[Fixture], Outcome]:
    return functools.partial(replay, root=root, timeout=timeout)
