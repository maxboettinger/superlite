"""Moved to superlite.feedback.cli; see _moved.py. Registers the two modules that are still flat scripts."""
import functools
import importlib

import _moved
from superlite.feedback.cli import *  # noqa: F403 | the names a type checker sees
from superlite.feedback.cli import LOADERS, _repo  # noqa: F401 | private names other callers still read

LOADERS.update({n: functools.partial(importlib.import_module, n) for n in ("feedback_target", "feedback_brief")})
_moved.alias(__name__, "superlite.feedback.cli")
