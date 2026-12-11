#!/usr/bin/env python3
"""Start of every packaged superlite command, for hooks and `sl`:

    python -I -X utf8 hooks/_entry.py <tool> [args...]
    python -I -X utf8 hooks/_entry.py hook <Event> | --only <check>    (hooks/dispatch)
    python hooks/_entry.py <tool> [args...]    (sl: a packaged command, else the probe script of that name)

Isolated mode (-I) keeps PYTHONPATH, the user site folder and the working directory off sys.path, so nothing outside
this plugin can shadow a module. The one path this file adds first is <root>/src, found from its own location.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


if __name__ == "__main__":
    if sys.argv[1:2] == ["hook"]:  # the hook checks are a layer of their own, beside cli
        from superlite.hooks.dispatch import main
        sys.exit(main(sys.argv[2:]))
    from superlite.cli import COMMANDS, MODULES, main
    tool = sys.argv[1] if len(sys.argv) > 1 else ""
    probe = ROOT / "skills/subagent-driven-development/probes" / f"{tool}.py"
    if tool.isidentifier() and not tool.startswith("_") and tool not in COMMANDS and tool not in MODULES and probe.is_file():
        import runpy  # a probe script sl found: run it as `python <script>` would
        sys.argv = [str(probe), *sys.argv[2:]]
        sys.path.insert(0, str(probe.parent))
        runpy.run_path(str(probe), run_name="__main__")
        sys.exit(0)
    sys.exit(main(sys.argv[1:]))
