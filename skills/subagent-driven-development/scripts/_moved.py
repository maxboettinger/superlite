"""Flat names for modules that moved into the superlite package (<root>/src/superlite).

A moved module leaves three lines behind, for example in state.py:

    import _moved
    from superlite.core.state import *  # noqa: F403 | the names a type checker sees
    _moved.alias(__name__, "superlite.core.state")

`import state` then gives the packaged module itself, so both names share one module object and a patch on one is seen
through the other; `python state.py ...` runs its main(). A flat file goes when its last flat importer has moved.
"""
from __future__ import annotations

import importlib
import os
import sys

SRC = os.path.normpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..", "src"))  # os.path: no Path is built at import
if SRC not in sys.path:
    sys.path.insert(0, SRC)


def alias(name: str, target: str) -> None:
    module = importlib.import_module(target)
    if name == "__main__":
        sys.exit(module.main())
    sys.modules[name] = module
