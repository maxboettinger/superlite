#!/usr/bin/env python3
"""macOS GUI session check for xcodebuild tests (#561).

A macOS `xcodebuild test` needs the desktop login session (testmanagerd). Without it the run fails before any test, which is an
environment fault, not a red test. Library: needs_gui, session_kind, preflight, runner_unreachable, unreachable_reason, spawn_warning (#798). Stdlib only.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from pathlib import PurePosixPath
from typing import Any

from superlite.testing import testcmd

TIMEOUT = 5  # seconds launchctl may take
FALLBACK = ("fallback: swift test for package targets, else an iOS Simulator destination "
            "(--destination 'platform=iOS Simulator,name=<device>'), else run it from the logged-in desktop session")
UNREACHABLE = re.compile(r"testmanagerd|Failed to establish communication with the test runner|never finished bootstrapping|Test runner never began executing tests")
EXECUTED = re.compile(r"Executed [1-9]\d* tests?|^\s*Test [Cc]ase '|^\W*[◇✔✘] Test ", re.MULTILINE)
GUI_PLATFORMS = ("macOS", "macCatalyst")


def _segment_needs_gui(seg: str) -> bool:  # one command segment runs a macOS xcodebuild test
    try:
        words = shlex.split(seg)
    except ValueError:
        return False
    idx = next((i for i, w in enumerate(words) if PurePosixPath(w).name == "xcodebuild"), -1)
    if idx < 0 or any(not (w in ("env", "xcrun") or re.match(r"[A-Za-z_]\w*=", w)) for w in words[:idx]):
        return False
    rest = words[idx + 1:]
    if "test" not in rest and "test-without-building" not in rest:
        return False
    dests = [rest[i + 1] for i, w in enumerate(rest[:-1]) if w == "-destination"]
    return not dests or any(testcmd.destination_platform(d) in GUI_PLATFORMS for d in dests)


def needs_gui(command: str) -> bool:  # the command runs an xcodebuild test on macOS or Mac Catalyst
    return any(_segment_needs_gui(seg) for seg in testcmd._segments(command)[::2])


def session_kind(launchctl: str | None = None) -> str | None:  # `launchctl managername` first line, None when unknown
    path = launchctl or shutil.which("launchctl")
    if not path:
        return None
    try:
        r = subprocess.run([path, "managername"], capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = r.stdout.strip().splitlines() if r.returncode == 0 else []
    return lines[0].strip() if lines else None


def preflight(commands: list[str]) -> str | None:  # ENV-ERROR text when a macOS xcodebuild test would run outside the desktop session
    if os.environ.get("SUPERLITE_GUI_CHECK") == "0" or not any(needs_gui(c) for c in commands):
        return None
    kind = session_kind()
    if kind is None or kind == "Aqua":
        return None
    return (f"ENV-ERROR: no macOS GUI session (launchctl managername: {kind}, not Aqua): xcodebuild test on macOS needs the "
            f"desktop login session (testmanagerd), so nothing ran; {FALLBACK}; SUPERLITE_GUI_CHECK=0 skips this check")


def spawn_warning(cfg: dict[str, Any] | None) -> str | None:  # one-line warning when a worker spawned now lands outside Aqua and the project drives a Mac app
    if os.environ.get("SUPERLITE_GUI_CHECK") == "0" or not isinstance(cfg, dict):
        return None
    cmds = [cfg[k] for k in ("test", "test_file") if isinstance(cfg.get(k), str)]
    launch = cfg.get("launch")
    entries = [launch.get(p) for p in GUI_PLATFORMS] if isinstance(launch, dict) else []
    mac_launch = any(isinstance(e, dict) and e.get("worker") is not False for e in entries)
    if not (mac_launch or any(needs_gui(c) for c in cmds)):
        return None
    kind = session_kind()
    if kind is None or kind == "Aqua":
        return None
    return (f"launchd session {kind}, not Aqua: a worker spawned now cannot launch or drive a Mac app window or run a macOS xcodebuild test; "
            f"{FALLBACK}; SUPERLITE_GUI_CHECK=0 skips this check")


def runner_unreachable(text: str) -> bool:  # xcodebuild could not reach its test runner and no test executed
    return bool(UNREACHABLE.search(text)) and not EXECUTED.search(text)


def unreachable_reason(kind: str | None) -> str:  # ENV-ERROR text for a run whose test runner was unreachable
    return ("ENV-ERROR: xcodebuild could not reach its test runner (testmanagerd) and ran no test: an environment fault, "
            f"not a test failure; session: {kind or 'unknown'}; {FALLBACK}")
