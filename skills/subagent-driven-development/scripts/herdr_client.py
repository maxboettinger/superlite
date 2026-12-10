"""Moved to superlite.backends.herdr; see _moved.py."""
import _moved
from superlite.backends.herdr import *  # noqa: F403 | the names a type checker sees
from superlite.backends.herdr import _pick  # noqa: F401 | private names other callers still read

_moved.alias(__name__, "superlite.backends.herdr")
