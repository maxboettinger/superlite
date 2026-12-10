"""Moved to superlite.testing.testcmd; see _moved.py."""
import _moved
from superlite.testing.testcmd import *  # noqa: F403 | the names a type checker sees
from superlite.testing.testcmd import _main_checkout_root, _segments  # noqa: F401 | private names other flat scripts still read

_moved.alias(__name__, "superlite.testing.testcmd")
