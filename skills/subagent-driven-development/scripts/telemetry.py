"""Moved to superlite.core.telemetry; see _moved.py. Registers the two commands that are still flat scripts."""
import argparse
import importlib

import _moved
from superlite.core.telemetry import *  # noqa: F403 | the names a type checker sees
from superlite.core.telemetry import SUBCOMMANDS, _build, _home, _rotate  # noqa: F401 | private names other callers still read


def _flat(a: argparse.Namespace) -> int:  # imported when the command runs: both modules import this one
    module = "telemetry_agents" if a.cmd == "agent-stop" else "telemetry_export"
    return int(importlib.import_module(module).main(a) or 0)


SUBCOMMANDS.update({"agent-stop": _flat, "export": _flat})
_moved.alias(__name__, "superlite.core.telemetry")
