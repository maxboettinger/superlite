"""Moved to superlite.core.accounts; see _moved.py."""
import _moved
from superlite.core.accounts import *  # noqa: F403 | the names a type checker sees
from superlite.core.accounts import _pct, _remember, _skip, _store  # noqa: F401 | private names other callers still read

_moved.alias(__name__, "superlite.core.accounts")
