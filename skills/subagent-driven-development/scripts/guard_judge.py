"""Moved to superlite.guard.judge; see _moved.py. The hook runs it as `hooks/_entry.py guard_judge`."""
import importlib
import os
import sys

_HERE = os.path.dirname(os.path.realpath(__file__))
if _HERE not in sys.path:  # `python -I guard_judge.py` keeps this folder off sys.path, and _moved lies here
    sys.path.insert(0, _HERE)

import _moved  # noqa: E402
from superlite.guard import judge as _judge  # noqa: E402
from superlite.guard.judge import *  # noqa: E402, F403 | the names a type checker sees

_judge.flat_module = importlib.import_module  # the flat plan_tools and next_tasks, read lazily (see hooks/_entry.py)
_moved.alias(__name__, "superlite.guard.judge")
