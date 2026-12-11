"""Moved to superlite.workflow.pt_review; see _moved.py. probe_run loads this file by path, without this folder on sys.path."""
import os
import sys

_HERE = os.path.dirname(os.path.realpath(__file__))
if _HERE not in sys.path:  # a load by path keeps this folder off sys.path, and _moved lies here
    sys.path.insert(0, _HERE)

import _moved  # noqa: E402
from superlite.workflow.pt_review import *  # noqa: E402, F403 | the names a type checker sees

if __name__ == "__main__":  # UTF-8 output whatever the console's encoding
    import io
    for stream in (sys.stdout, sys.stderr):
        try:
            if isinstance(stream, io.TextIOWrapper):
                stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

_moved.alias(__name__, "superlite.workflow.pt_review")
