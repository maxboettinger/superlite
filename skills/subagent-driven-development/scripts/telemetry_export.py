"""Moved to superlite.reporting.telemetry_export; see _moved.py."""
import _moved
from superlite.reporting.telemetry_export import *  # noqa: F403 | the names a type checker sees

_moved.alias(__name__, "superlite.reporting.telemetry_export", entry="cli")  # main(a) takes parsed args from `telemetry export`
