"""Whether a linked worktree's workers render previews in the main checkout, and the MCP servers test-cmd.json names (W2.0, from fleet_mcp).

fleet_mcp re-exports every name. Stdlib plus testcmd and state.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from superlite.testing import testcmd


BAD_MCP = 'test-cmd.json "mcp" must be a list of server names; ignored'


def _names(project: Path, quiet: bool = False) -> list[str]:  # server names from test-cmd.json "mcp", else the stack default
    cfg, _, _ = testcmd.config_source(project)
    if isinstance(cfg, dict) and "mcp" in cfg:
        v = cfg["mcp"]
        if isinstance(v, list) and all(isinstance(x, str) for x in v):
            out: list[str] = []
            for x in (s.strip() for s in v):
                if x and x not in out:
                    out.append(x)
            return out
        if not quiet:
            print(BAD_MCP, file=sys.stderr)
    if sys.platform != "darwin":
        return []
    swift = isinstance(cfg, dict) and cfg.get("language") == "swift"
    try:
        xc = any(q.name.endswith((".xcodeproj", ".xcworkspace")) for q in project.iterdir())
    except OSError:
        xc = False
    return ["xcode"] if swift or xc else []


def _main_key(project: Path) -> Path | None:  # the main checkout's path when project is a linked worktree, else None
    try:
        out = subprocess.run(["git", "-C", str(project), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                             capture_output=True, text=True, timeout=10)
        common = Path(out.stdout.strip())
        if out.returncode != 0 or not out.stdout.strip() or common.name != ".git":
            return None
        main = common.parent.resolve()
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return None if main == project else main


def worktree_previews(project: str | Path) -> Path | None:  # the main checkout when project is a linked worktree whose workers get xcode, else None
    try:
        from superlite.core import state
        p = Path(project)
        if not state.linked_worktree(p) or "xcode" not in _names(p, quiet=True):
            return None
        return _main_key(p)
    except Exception:  # any failure means no preview rule
        return None
