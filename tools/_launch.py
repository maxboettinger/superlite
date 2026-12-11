"""Run one repository tool by name: `python3 tools/_launch.py <tool> [args...]`, as `sl <tool>` does for bench, golden and release.

The tools import each other as `tools.<area>.<module>`, so the checkout root has to be importable; this file puts it
on sys.path in place of its own folder and runs the tool as the main module."""
import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    found = sorted(HERE.glob(f"*/{name}.py")) if name.isidentifier() and not name.startswith("_") else []
    if not found:
        sys.exit(f"tools: no tool named {name!r}")
    sys.path[0] = str(HERE.parent)
    del sys.argv[1]
    runpy.run_module(f"tools.{found[0].parent.name}.{name}", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
