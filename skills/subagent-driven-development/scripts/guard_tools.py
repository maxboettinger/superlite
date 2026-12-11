"""Moved to superlite.guard.tools; see _moved.py."""
import _moved
from superlite.guard.tools import *  # noqa: F403 | the names a type checker sees
from superlite.guard.tools import _RUNS_TEXT, _TARS, _mask  # noqa: F401 | private names guard_judge.py still reads

_moved.alias(__name__, "superlite.guard.tools")
