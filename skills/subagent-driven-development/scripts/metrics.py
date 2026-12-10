"""Moved to superlite.metrics.usage; see _moved.py."""
import _moved
from superlite.metrics.usage import *  # noqa: F403 | the names a type checker sees
from superlite.metrics.usage import _ts  # noqa: F401 | a private name other flat scripts read

_moved.alias(__name__, "superlite.metrics.usage")
