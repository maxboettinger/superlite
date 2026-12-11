#!/usr/bin/env python3
"""Readiness wait for a freshly started T3 worker thread: idle, a READY line in the start run, and a registry binding.

`wait_ready(address, thread, run, nonce)` returns (verdict, detail): ready, unbound, no_ready, signed_out, blocked or timeout.
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path
from typing import Any

from superlite.backends import t3 as t3_client  # noqa: E402
from superlite.backends import t3_registry  # noqa: E402

SPAWN_WAIT_S = 90
POLL_S = 2
_SIGNED_OUT = re.compile(r"(?i)\b(?:sign|log)(?:ged)?[ -]?in\b|/login|\bo?auth\b|unauthori[sz]ed")  # whole words: "logging", "design interface" and "author" are not a sign-in
_sleep = time.sleep
_now = time.monotonic


def _assistant(shown: dict[str, Any]) -> list[dict[str, Any]]:  # the assistant messages of a `thread show`
    return [m for m in shown.get("messages") or [] if isinstance(m, dict) and m.get("role") == "assistant"]


def _failed(thread: str, status: str) -> tuple[str, str]:  # a failed thread: signed out, or blocked with its error
    try:
        shown = t3_client.thread_show(thread, 3)
    except t3_client.T3Error:
        return "blocked", status
    error = str(shown.get("error") or "")
    last = str(_assistant(shown)[-1].get("text") or "") if _assistant(shown) else ""
    if _SIGNED_OUT.search(error) or (not error and _SIGNED_OUT.search(last)):
        return "signed_out", error or last.strip()
    return "blocked", f"failed: {error}" if error else status


def _verdict(thread: str, run: str | None, nonce: str) -> tuple[str, str] | None:  # the verdict of an idle thread, None when `show` fails
    try:
        shown = t3_client.thread_show(thread, 3)
    except t3_client.T3Error:
        return None
    status = str((shown.get("thread") or {}).get("status") or "idle")
    ready = any(
        (run is None or m.get("runId") == run) and any(x.strip() == "READY" for x in str(m.get("text") or "").splitlines())
        for m in _assistant(shown)
    )
    if not ready:
        return "no_ready", status
    return ("ready" if t3_registry.thread_of(nonce) == thread else "unbound"), status


def wait_ready(address: str, thread: str, run: str | None, nonce: str) -> tuple[str, str]:  # poll until THREAD is idle or blocked, at most SPAWN_WAIT_S
    deadline = _now() + SPAWN_WAIT_S
    last = "unknown"
    while True:
        verdict: tuple[str, str] | None = None
        try:
            rows = t3_client.thread_list(address)
        except t3_client.T3Error:
            last = "unknown"
        else:
            row = next((x for x in rows if x.get("threadId") == thread), None)
            if row is None:
                last = "missing"
            else:
                from superlite.fleet import wire  # noqa: PLC0415
                last = str(row.get("status") or "unknown")
                state = wire.map_status(row)
                if state == "idle":
                    verdict = _verdict(thread, run, nonce)
                elif state == "blocked":
                    verdict = _failed(thread, last) if last == "failed" else ("blocked", last)
        if verdict is not None:
            return verdict
        if _now() >= deadline:
            return "timeout", last
        _sleep(POLL_S)
