"""Moved to superlite.core.telemetry; see _moved.py. superlite.cli.wire_telemetry() registers the agent-stop and export commands."""
import _moved
from superlite.cli import wire_telemetry
from superlite.core.telemetry import *  # noqa: F403 | the names a type checker sees
from superlite.core.telemetry import SUBCOMMANDS, _build, _home, _rotate  # noqa: F401 | private names other callers still read

wire_telemetry()
_moved.alias(__name__, "superlite.core.telemetry")
