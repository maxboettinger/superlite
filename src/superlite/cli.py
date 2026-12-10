"""Layer 3: one entry for every packaged command, `superlite.cli.main([tool, *args])`.

hooks/_entry.py starts it. COMMANDS names the module whose `main(argv) -> int` runs a tool; a module is imported only
when its tool runs. Exit codes: the tool's own, 2 for a missing or unknown tool name.
"""
from __future__ import annotations

import importlib
import sys
from collections.abc import Sequence

COMMANDS = {
    "guard_judge": "superlite.guard.judge",
    "state": "superlite.core.state",
}


def main(argv: Sequence[str]) -> int:
    if not argv or argv[0] not in COMMANDS:
        what = f"unknown tool '{argv[0]}'" if argv else "no tool named"
        print(f"superlite: {what}; packaged tools: {' '.join(sorted(COMMANDS))}", file=sys.stderr)
        return 2
    tool, *args = argv
    sys.argv = [tool, *args]  # argparse names the tool, not the entry file, in usage lines
    return int(importlib.import_module(COMMANDS[tool]).main(args) or 0)
