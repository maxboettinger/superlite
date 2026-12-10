"""Moved to superlite.gitops.ship_lock; see _moved.py."""
import _moved
from superlite.gitops.ship_lock import *  # noqa: F403 | the names a type checker sees
from superlite.gitops.ship_lock import _write  # noqa: F401 | private names other flat scripts and tests read

_moved.alias(__name__, "superlite.gitops.ship_lock")
