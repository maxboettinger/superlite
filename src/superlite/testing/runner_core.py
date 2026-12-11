"""What the test runner, the finish report and the predictor share (W2-A, from run_tests and finish): the ledger `tests`
line, the full-suite lock file and its holder, the project root and the xcodebuild command words. L1: stdlib and
superlite.core only; run_tests and finish re-export every name."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from superlite.core import jsonfile, state

TESTS = re.compile(r"^\s*[-*+]?\s*tests\s+(\w+)\s+passed=(\d+)\s+failed=(\d+)"
                   r"\s+skipped=(\d+)\s+seconds=([\d.]+)(\s+recorded)?")

XCODEBUILD = re.compile(r"(?<![\w.-])xcodebuild(?=\s|$)")  # the xcodebuild word; a path before it is fine

SEGMENT_END = re.compile(r"[|;&\n]")  # a command segment ends at a pipe, semicolon, ampersand or newline


def full_lock_path(toolchain: str) -> Path:  # read at call time, so SUPERLITE_HOME moves it; one lock file per toolchain (#550)
    return state.home() / "locks" / f"full-suite-{toolchain}.lock"


def lock_holder(path: str | Path) -> dict[str, Any] | None:  # the holder record in the lock file, None when missing, empty, half-written or not a record
    info = jsonfile.read_json(path)
    return info if isinstance(info, dict) and isinstance(info.get("pid"), int) and not isinstance(info.get("pid"), bool) else None


def project_root(start: str | Path) -> Path | None:
    """Nearest ancestor-or-self of start holding a `.superlite/` directory, else None.

    The walk stops at the first directory holding `.git` (file or directory): a nested
    worktree without its own `.superlite/` does not adopt the enclosing checkout's."""
    p = Path(start).resolve()
    for d in (p, *p.parents):
        if (d / ".superlite").is_dir():
            return d
        if (d / ".git").exists():  # git toplevel reached without .superlite
            return None
    return None
