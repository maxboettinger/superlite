"""Moved to superlite.gitops.run_archive; see _moved.py."""
import _moved
from superlite.gitops.run_archive import *  # noqa: F403 | the names a type checker sees
from superlite.gitops.run_archive import _slug_topic, _trim  # noqa: F401 | private names other flat scripts and tests read

_moved.alias(__name__, "superlite.gitops.run_archive")
