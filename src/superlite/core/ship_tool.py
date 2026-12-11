"""The configured ship tool's command name (#1648): env SUPERLITE_SHIP_TOOL, else "ship_tool" in <home>/machine.json.

Library: name (the valid name, or None when unset or invalid), valid, missing (the one-line "not configured" message). Stdlib only."""
from __future__ import annotations

import os
import re
import sys

from superlite.core import jsonfile, state


_WARNED: set[tuple[str, str]] = set()  # the invalid values already warned of, per config file


def valid(text: str) -> bool:  # a bare command name: no path separator, no space
    return re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", text) is not None


def name() -> str | None:  # env first (an empty value means unset), then machine.json
    env = os.environ.get("SUPERLITE_SHIP_TOOL")
    if env is not None:
        return env if valid(env) else None
    text = jsonfile.read_object(state.home() / "machine.json").get("ship_tool")
    if not isinstance(text, str):
        return None
    if not valid(text):
        key = (str(state.home()), text)
        if key not in _WARNED:  # warn once per process (#1648)
            _WARNED.add(key)
            print(f"superlite: ignoring ship_tool {text}: not a command name", file=sys.stderr)
        return None
    return text


def missing(what: str) -> str:
    return f'no ship tool configured for {what}: set "ship_tool" in {state.home()}/machine.json or SUPERLITE_SHIP_TOOL (docs/config.md)'
