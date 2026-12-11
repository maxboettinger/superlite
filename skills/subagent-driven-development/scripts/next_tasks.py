"""Moved to superlite.plan.next_tasks; see _moved.py."""
import _moved
from superlite.plan.next_tasks import *  # noqa: F403 | the names a type checker sees
from superlite.plan.next_tasks import _field, _GRAPHS  # noqa: F401 | private names other flat scripts still read

_moved.alias(__name__, "superlite.plan.next_tasks")
