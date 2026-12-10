"""Moved to superlite.feedback.cli; see _moved.py."""
import _moved
from superlite.feedback.cli import *  # noqa: F403 | the names a type checker sees
from superlite.feedback.cli import _repo  # noqa: F401 | a private name other callers still read

_moved.alias(__name__, "superlite.feedback.cli")
