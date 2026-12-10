"""Moved to superlite.core.machine_load; see _moved.py."""
import _moved
from superlite.core.machine_load import *  # noqa: F403 | the names a type checker sees
from superlite.core.machine_load import _darwin, _linux, _named, _ps, _roots, _sums  # noqa: F401 | private names other callers still read

_moved.alias(__name__, "superlite.core.machine_load")
