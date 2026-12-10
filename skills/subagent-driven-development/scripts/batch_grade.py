"""Moved to superlite.metrics.grade; see _moved.py."""
import _moved
from superlite.metrics.grade import *  # noqa: F403 | the names a type checker sees
from superlite.metrics.grade import _readable  # noqa: F401 | private names other flat scripts and tests read

_moved.alias(__name__, "superlite.metrics.grade")
