"""Moved to superlite.opinion.records; see _moved.py."""
import _moved
from superlite.opinion.records import *  # noqa: F403 | the names a type checker sees
from superlite.opinion.records import _save  # noqa: F401 | private names other callers still read

_moved.alias(__name__, "superlite.opinion.records")
