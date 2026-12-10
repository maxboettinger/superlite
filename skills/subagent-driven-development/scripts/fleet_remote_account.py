#!/usr/bin/env python3
"""Account mirroring for remote fleet workers: the account a local spawn would pick, mapped to the host.

`login_screen(text)` is true for Claude Code's sign-in screen. `pick` moved to fleet_remote_worker (W3-B): it needs the
account choice, which sits above this module.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import accounts as ac  # noqa: E402

LOGIN_MARKS = ("Select login method:", "Please run /login", "Invalid API key", "Not logged in", "Login reached its time limit", "Login expired · ")  # screens that mean the account is signed out on the host
SIGNED_OUT = re.compile(r"account (\S+) is not signed in on ")  # the one reason phrase of a remote sign-in failure


AUTH_ERRORS = ("Login reached its time limit", "Not logged in", "Invalid API key", "Login expired")  # the texts a turn that ended on an expired login starts with (#1093, #1182)


def signed_out_stop(rec: dict[str, Any] | None) -> bool:  # True when a stop record's last line is one sign-in error line, not a report quoting one (#1093)
    last: str = ((rec or {}).get("last") or "").strip()
    return "\n" not in last and last.startswith(AUTH_ERRORS) and "/login" in last


def signed_out_account(why: str | None) -> str | None:  # the account name a sign-in failure reason names, else None
    m = SIGNED_OUT.search(why or "")
    account: str | None = m.group(1) if m else None
    return account


def login_screen(text: str) -> bool:
    return ac.sign_in_screen(text) or any(m in (text or "") for m in LOGIN_MARKS)
