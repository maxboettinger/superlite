"""Moved to superlite.core.jsonfile; see _moved.py."""
import _moved
from superlite.core.jsonfile import *  # noqa: F403 | the names a type checker sees
from superlite.core.jsonfile import _lock, _unlock  # noqa: F401 | private names incident.py still re-exports

_moved.alias(__name__, "superlite.core.jsonfile")
