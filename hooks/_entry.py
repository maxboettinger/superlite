#!/usr/bin/env python3
"""Start of every packaged superlite command, for hooks and `sl`:

    python -I -X utf8 hooks/_entry.py <tool> [args...]

Isolated mode (-I) keeps PYTHONPATH, the user site folder and the working directory off sys.path, so nothing outside
this plugin can shadow a module. The one path this file adds first is <root>/src, found from its own location.

guard_judge reads an inline build's plan with the flat plan_tools and next_tasks until the plan domain is packaged: its
loader appends the flat scripts folder last, so nothing there shadows the package or the standard library, and only
when a plan is read.
"""
import importlib
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = str(ROOT / "skills" / "subagent-driven-development" / "scripts")
sys.path.insert(0, str(ROOT / "src"))

from superlite.cli import main  # noqa: E402


def flat_module(name: str) -> ModuleType:  # a flat script's module, its folder appended to sys.path last
    if SCRIPTS not in sys.path:
        sys.path.append(SCRIPTS)
    return importlib.import_module(name)


if __name__ == "__main__":
    if sys.argv[1:2] == ["guard_judge"]:
        from superlite.guard import judge
        judge.flat_module = flat_module
    sys.exit(main(sys.argv[1:]))
