#!/usr/bin/env python3
"""Name the background test runs of a state folder after a Herdr restart (#577).

    fleet_rearm.test_run_lines(sd) -> ["test run ended|running|died: <summary> ..."]
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_tests  # noqa: E402

SL = str(Path(__file__).resolve().parent / "sl")  # absolute path of the sl launcher
RECENT_S = 12 * 3600  # runs older than this are left out


def _mtime(p: Path) -> float | None:  # file mtime or None
    try:
        return p.stat().st_mtime
    except OSError:
        return None


def _summaries(sd: str | Path) -> list[str]:  # distinct summary paths named by the test-summary*.latest pointers
    out: set[str] = set()
    for ptr in Path(sd).glob("test-summary*.latest"):
        try:
            name = json.loads(ptr.read_text(encoding="utf-8")).get("summary")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(name, str) and name:
            out.add(name)
    return sorted(out)


def test_run_lines(sd: str | Path, now_s: float | None = None) -> list[str]:  # one line per recent background run, sorted by summary path
    now = time.time() if now_s is None else now_s
    lines: list[str] = []
    for name in _summaries(sd):
        p = Path(name)
        stamp = _mtime(p)
        if stamp is not None:  # summary written: ended
            if now - stamp > RECENT_S:
                continue
            try:
                lines.append(f"test run ended: {name} {run_tests.summary_line(json.loads(p.read_text(encoding='utf-8')))}")
            except (OSError, ValueError, KeyError, AttributeError):
                continue
            continue
        stamp = _mtime(p.with_suffix(".pid"))
        if stamp is None or now - stamp > RECENT_S:
            continue
        if run_tests.pid_alive(p):
            lines.append(f"test run running: {name}; re-arm: {SL} run_tests --wait {name}")
        else:
            lines.append(f"test run died: {name} (no summary, pid gone)")
    return lines
