#!/usr/bin/env python3
"""Account mirroring for remote fleet workers: the account a local spawn would pick, mapped to the host.

`pick(sd, label, model, env, remote_home, local_home)` runs `fleet.choose_account` with the pair's signed-out accounts as `avoid` (a ready remote worker counts like a local one) and returns
`("<account>@<label>", <config dir on the host or None for the default dir>)`; `login_screen(text)` is true for Claude Code's sign-in screen.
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


def pick(sd: str | Path, label: str, model: str, env: dict[str, str], remote_home: str, local_home: str | Path | None = None) -> tuple[str, str | None]:
    import fleet  # noqa: PLC0415 | fleet imports this module's callers
    import fleet_placement  # noqa: PLC0415
    account, cdir, _ = fleet.choose_account(sd, model, env, avoid=fleet_placement.signed_out_pairs(sd, label))
    name = f"{account}@{label}"
    if ac.is_default_dir(cdir, env):  # the host's own default dir: leave CLAUDE_CONFIG_DIR unset
        return name, None
    local = str(local_home if local_home is not None else Path.home()).rstrip("/")
    if not cdir.startswith(local + "/"):
        print(f"BLOCKED: fleet spawn: machine {label}: account {account} folder {cdir} is outside {local}")
        raise SystemExit(3)
    return name, remote_home.rstrip("/") + cdir[len(local):]


def login_screen(text: str) -> bool:
    return ac.sign_in_screen(text) or any(m in (text or "") for m in LOGIN_MARKS)
