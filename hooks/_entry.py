#!/usr/bin/env python3
"""Start of every packaged superlite command, for hooks and `sl`:

    python -I -X utf8 hooks/_entry.py <tool> [args...]

Isolated mode (-I) keeps PYTHONPATH, the user site folder and the working directory off sys.path, so nothing outside
this plugin can shadow a module. The one path this file adds first is <root>/src, found from its own location.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from superlite.cli import main  # noqa: E402


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
