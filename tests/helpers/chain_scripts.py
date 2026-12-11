"""Shared helpers: the chain-id script runner."""

from pathlib import Path
import os
import subprocess
import sys

from helpers import SCRIPTS, TESTS_SCRIPTS
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


# --- from test_0_3_1_scripts.py -------------------------------------------------------------------------------

HERE = TESTS_SCRIPTS


def _env():
    """The env at call time: the per-test SUPERLITE_HOME and friends, with this module's overrides."""
    return {**{k: v for k, v in os.environ.items() if k != "SUPERLITE_SL"}, "PYTHONIOENCODING": "utf-8"}


def run(script, *args, cwd=None, timeout=240):
    return subprocess.run([sys.executable, str(ENTRY), script, *map(str, args)],
                          capture_output=True, text=True, cwd=cwd, env=_env(), encoding="utf-8",
                          timeout=timeout)
