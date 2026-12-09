#!/usr/bin/env python3
"""The configured ship tool's command name (#1648): env SUPERLITE_SHIP_TOOL, else "ship_tool" in <home>/machine.json.

Library: name (the valid name, or None when unset or invalid), valid, missing (the one-line "not configured" message). Stdlib only."""
import json
import os
import re
import sys

import state


_WARNED: set[tuple[str, str]] = set()  # the invalid values already warned of, per config file | O(1)


def valid(text: str) -> bool:  # a bare command name: no path separator, no space | O(n)
    return re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", text) is not None  # O(n)


def name() -> str | None:  # env first (an empty value means unset), then machine.json | O(1)
    env = os.environ.get("SUPERLITE_SHIP_TOOL")  # O(1)
    if env is not None:  # O(1)
        return env if valid(env) else None  # O(1)
    try:  # O(1)
        data = json.loads((state.home() / "machine.json").read_text(encoding="utf-8"))  # O(1)
    except (OSError, ValueError):  # O(1)
        return None  # O(1)
    text = data.get("ship_tool") if isinstance(data, dict) else None  # O(1)
    if not isinstance(text, str):  # O(1)
        return None  # O(1)
    if not valid(text):  # O(1)
        key = (str(state.home()), text)  # O(1)
        if key not in _WARNED:  # warn once per process (#1648) | O(1)
            _WARNED.add(key)  # O(1)
            print(f"superlite: ignoring ship_tool {text}: not a command name", file=sys.stderr)  # O(1)
        return None  # O(1)
    return text  # O(1)


def missing(what: str) -> str:  # O(1)
    return f'no ship tool configured for {what}: set "ship_tool" in {state.home()}/machine.json or SUPERLITE_SHIP_TOOL (docs/config.md)'  # O(1)
