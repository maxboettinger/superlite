"""Moved to superlite.guard.files; see _moved.py."""
import _moved
from superlite.guard.files import *  # noqa: F403 | the names a type checker sees
from superlite.guard.files import _SPEC, _parse  # noqa: F401 | private names guard_judge.py still reads

_moved.alias(__name__, "superlite.guard.files")
