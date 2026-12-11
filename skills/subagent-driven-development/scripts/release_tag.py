"""Patch tag at ship: version level and annotated tag (T2)."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

VER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def _run(cmd: list[str], cwd: str | Path | None = None, timeout: float | None = None) -> tuple[int, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    try:
        r = subprocess.run(cmd, cwd=None if cwd is None else str(cwd), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def level(cur: str, new: str) -> str:
    """Return patch, minor, major, none (equal) or invalid for a version step."""
    a, b = VER.match(str(cur)), VER.match(str(new))
    if not a or not b:
        return "invalid"
    x, y = tuple(map(int, a.groups())), tuple(map(int, b.groups()))
    if x == y:
        return "none"
    if y < x:
        return "invalid"
    return "major" if y[0] > x[0] else "minor" if y[1] > x[1] else "patch"


def _last(out: str) -> str:
    lines = [ln for ln in out.strip().splitlines() if ln.strip()]
    return lines[-1].strip() if lines else "no output"


def tag(root: Path, version: str, sha: str, push: bool = True) -> str:
    """Create and optionally push the annotated tag v<version>; returns one status line, never raises."""
    t = f"v{version}"
    try:
        if push:
            rc, out = _run(["git", "fetch", "origin"], cwd=root)
            if rc != 0:
                return f"tag {t} failed: {_last(out)}"
        rc, out = _run(["git", "tag", "-a", t, "-m", f"Version {version}", sha], cwd=root)
        if rc != 0:
            if _run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{t}"], cwd=root)[0] == 0:
                return f"tag {t} exists"
            return f"tag {t} failed: {_last(out)}"
        if not push:
            return f"tag {t} created"
        rc, out = _run(["git", "push", "origin", f"refs/tags/{t}"], cwd=root)
        return f"tag {t} pushed" if rc == 0 else f"tag {t} failed: {_last(out)}"
    except Exception as e:  # never raises: the merge has already happened
        return f"tag {t} failed: {e}"
