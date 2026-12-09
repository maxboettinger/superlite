#!/usr/bin/env python3
"""Account mirroring for remote fleet workers: the account a local spawn would pick, mapped to the host.

`pick(sd, label, model, env, remote_home, local_home)` runs `fleet.choose_account` with the pair's signed-out accounts as `avoid` (a ready remote worker counts like a local one) and returns
`("<account>@<label>", <config dir on the host or None for the default dir>)`; `login_screen(text)` is true for Claude Code's sign-in screen.
"""
# Complexity notation:
# l = length of a text, a = accounts, w = workers
from __future__ import annotations  # O(1)

import re  # O(1)
import sys  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import accounts as ac  # noqa: E402 | O(1)

LOGIN_MARKS = ("Select login method:", "Please run /login", "Invalid API key", "Not logged in", "Login reached its time limit", "Login expired · ")  # O(1) screens that mean the account is signed out on the host
SIGNED_OUT = re.compile(r"account (\S+) is not signed in on ")  # O(1) the one reason phrase of a remote sign-in failure


AUTH_ERRORS = ("Login reached its time limit", "Not logged in", "Invalid API key", "Login expired")  # O(1) the texts a turn that ended on an expired login starts with (#1093, #1182)


def signed_out_stop(rec: dict[str, Any] | None) -> bool:  # True when a stop record's last line is one sign-in error line, not a report quoting one (#1093) | O(l)
    last: str = ((rec or {}).get("last") or "").strip()  # O(l)
    return "\n" not in last and last.startswith(AUTH_ERRORS) and "/login" in last  # O(l)


def signed_out_account(why: str | None) -> str | None:  # O(l): the account name a sign-in failure reason names, else None
    m = SIGNED_OUT.search(why or "")  # O(l)
    account: str | None = m.group(1) if m else None  # O(1)
    return account  # O(1)


def pick(sd: str | Path, label: str, model: str, env: dict[str, str], remote_home: str, local_home: str | Path | None = None) -> tuple[str, str | None]:  # O(a * e + w) plus herdr and usage calls
    import fleet  # noqa: PLC0415 | O(1) fleet imports this module's callers
    import fleet_placement  # noqa: PLC0415 | O(1)
    account, cdir, _ = fleet.choose_account(sd, model, env, avoid=fleet_placement.signed_out_pairs(sd, label))  # O(a * e + w)
    name = f"{account}@{label}"  # O(1)
    if ac.is_default_dir(cdir, env):  # the host's own default dir: leave CLAUDE_CONFIG_DIR unset | O(1)
        return name, None  # O(1)
    local = str(local_home if local_home is not None else Path.home()).rstrip("/")  # O(1)
    if not cdir.startswith(local + "/"):  # O(l)
        print(f"BLOCKED: fleet spawn: machine {label}: account {account} folder {cdir} is outside {local}")  # O(1)
        raise SystemExit(3)  # O(1)
    return name, remote_home.rstrip("/") + cdir[len(local):]  # O(l)


def login_screen(text: str) -> bool:  # O(l)
    return ac.sign_in_screen(text) or any(m in (text or "") for m in LOGIN_MARKS)  # O(l)
