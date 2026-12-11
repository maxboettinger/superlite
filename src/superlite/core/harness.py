"""The plugin root, its version, the harness and the project name telemetry and feedback record (W2.0, from feedback).

L0: stdlib and superlite.core only; feedback re-exports. PLUGIN_ROOT is the checkout root, three folders up as in
scripts/feedback.py.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = PLUGIN_ROOT / "skills" / "subagent-driven-development" / "scripts"  # the folder of the `sl` launcher
ENTRY = PLUGIN_ROOT / "hooks" / "_entry.py"  # `python ENTRY <tool> [args...]` runs one packaged command (superlite.cli)
HARNESS_ENV = [("CLAUDECODE", "claude-code")]


def version() -> str:
    try:
        ver: str = json.loads((PLUGIN_ROOT / "package.json").read_text(encoding="utf-8"))["version"]
        return ver
    except (OSError, ValueError, KeyError):
        return "unknown"


def harness() -> str:
    if os.environ.get("SUPERLITE_HARNESS"):
        return os.environ["SUPERLITE_HARNESS"]
    from superlite.core import state  # lazy: keeps the import cost off every feedback command
    profile = state.harness_profile()
    if profile.startswith("t3"):
        return profile
    return next((name for var, name in HARNESS_ENV if os.environ.get(var)), "unknown")


def project(start: str | Path | None = None) -> str:
    """The repository's folder name (a linked worktree's main repository), else the working folder's name."""
    cwd = Path(start or os.getcwd()).resolve()
    for d in (cwd, *cwd.parents):
        git = d / ".git"
        if git.is_dir():
            return d.name
        if git.is_file():
            m = re.match(r"gitdir:\s*(.+)", git.read_text(encoding="utf-8", errors="replace").strip())
            gd: Path | None = (d / m.group(1)).resolve() if m else None  # relative with worktree.useRelativePaths
            return gd.parents[2].name if gd and gd.parent.name == "worktrees" else d.name
    return cwd.name
