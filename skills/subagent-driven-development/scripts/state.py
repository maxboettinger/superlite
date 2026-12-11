"""Moved to superlite.core.state; see _moved.py."""
import _moved
from superlite.core.state import *  # noqa: F403 | the names a type checker sees
from superlite.core.state import _SID, _abs, _binding  # noqa: F401 | private names other flat scripts still read

_moved.alias(__name__, "superlite.core.state")
