"""Moved to superlite.gitops.trees; see _moved.py."""
import _moved
from superlite.gitops.trees import *  # noqa: F403 | the names a type checker sees
from superlite.gitops.trees import _MOVED, _orphaned_derived_data, _slug, _WARNED  # noqa: F401 | private names other flat scripts and tests read

_moved.alias(__name__, "superlite.gitops.trees")
