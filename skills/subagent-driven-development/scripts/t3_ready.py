#!/usr/bin/env python3
"""Readiness wait for a freshly started T3 worker thread: idle, a READY line in the start run, and a registry binding.

`wait_ready(address, thread, run, nonce)` returns (verdict, detail): ready, unbound, no_ready, signed_out, blocked or timeout.
"""

# Complexity notation:
# k = polls (at most SPAWN_WAIT_S / POLL_S + 1), r = rows listed, output = bytes the t3 CLI prints
from __future__ import annotations  # O(1)

import re  # O(1)
import sys  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import t3_client  # noqa: E402 | O(1)
import t3_registry  # noqa: E402 | O(1)

SPAWN_WAIT_S = 90  # O(1)
POLL_S = 2  # O(1)
_SIGNED_OUT = re.compile(r"(?i)\b(?:sign|log)(?:ged)?[ -]?in\b|/login|\bo?auth\b|unauthori[sz]ed")  # O(1) whole words: "logging", "design interface" and "author" are not a sign-in
_sleep = time.sleep  # O(1)
_now = time.monotonic  # O(1)


def _assistant(shown: dict[str, Any]) -> list[dict[str, Any]]:  # the assistant messages of a `thread show` | O(m)
    return [m for m in shown.get("messages") or [] if isinstance(m, dict) and m.get("role") == "assistant"]  # O(m)


def _failed(thread: str, status: str) -> tuple[str, str]:  # a failed thread: signed out, or blocked with its error | O(output)
    try:  # O(1)
        shown = t3_client.thread_show(thread, 3)  # O(output)
    except t3_client.T3Error:  # O(1)
        return "blocked", status  # O(1)
    error = str(shown.get("error") or "")  # O(1)
    last = str(_assistant(shown)[-1].get("text") or "") if _assistant(shown) else ""  # O(m)
    if _SIGNED_OUT.search(error) or (not error and _SIGNED_OUT.search(last)):  # O(m)
        return "signed_out", error or last.strip()  # O(1)
    return "blocked", f"failed: {error}" if error else status  # O(1)


def _verdict(thread: str, run: str | None, nonce: str) -> tuple[str, str] | None:  # the verdict of an idle thread, None when `show` fails | O(output)
    try:  # O(1)
        shown = t3_client.thread_show(thread, 3)  # O(output)
    except t3_client.T3Error:  # O(1)
        return None  # O(1)
    status = str((shown.get("thread") or {}).get("status") or "idle")  # O(1)
    ready = any(  # O(m)
        (run is None or m.get("runId") == run) and any(x.strip() == "READY" for x in str(m.get("text") or "").splitlines())  # O(m)
        for m in _assistant(shown)  # O(m)
    )
    if not ready:  # O(1)
        return "no_ready", status  # O(1)
    return ("ready" if t3_registry.thread_of(nonce) == thread else "unbound"), status  # O(1)


def wait_ready(address: str, thread: str, run: str | None, nonce: str) -> tuple[str, str]:  # poll until THREAD is idle or blocked, at most SPAWN_WAIT_S | O(k * (r + output))
    deadline = _now() + SPAWN_WAIT_S  # O(1)
    last = "unknown"  # O(1)
    while True:  # O(k)
        verdict: tuple[str, str] | None = None  # O(1)
        try:  # O(1)
            rows = t3_client.thread_list(address)  # O(r)
        except t3_client.T3Error:  # O(1)
            last = "unknown"  # O(1)
        else:  # O(1)
            row = next((x for x in rows if x.get("threadId") == thread), None)  # O(r)
            if row is None:  # O(1)
                last = "missing"  # O(1)
            else:  # O(1)
                import fleet_t3  # noqa: PLC0415 | O(1)
                last = str(row.get("status") or "unknown")  # O(1)
                state = fleet_t3.map_status(row)  # O(1)
                if state == "idle":  # O(1)
                    verdict = _verdict(thread, run, nonce)  # O(output)
                elif state == "blocked":  # O(1)
                    verdict = _failed(thread, last) if last == "failed" else ("blocked", last)  # O(output)
        if verdict is not None:  # O(1)
            return verdict  # O(1)
        if _now() >= deadline:  # O(1)
            return "timeout", last  # O(1)
        _sleep(POLL_S)  # O(1)
