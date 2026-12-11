"""Green full-run suite times per commit, and the comparison of a run with its base run (#1509).

    suite_time.default_path() -> Path               `$SUPERLITE_HOME/suite-times.jsonl` (machine-wide)
    suite_time.load(path) -> list[dict]              the file's object rows; a missing file or a bad line gives nothing
    suite_time.record(path, row) -> bool             append one row (True when appended); past KEEP + SLACK lines keep the newest KEEP; never raises
    suite_time.base_row(rows, ancestors, repo, command, host, trees=None) -> dict | None
                                                     the newest row of the first ancestor commit that has a matching row, or, with trees (commit -> tree), whose tree a row holds (#1554)
    suite_time.carry(path, frm, frm_tree, to_commit, to_tree, repo, host) -> list[dict]
                                                     copy the newest row per command of frm to a commit with the same tested content; never raises
    suite_time.compare(seconds, base, limit=LIMIT) -> (stderr line, warning, summary fields)

A run warns only when its time is strictly above the base time times (1 + LIMIT); a base of 0 seconds is no base.
Stdlib only.
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Mapping

sys.path.insert(0, str(Path(__file__).resolve().parent))

import jsonfile  # noqa: E402
import state  # noqa: E402

LIMIT = 0.10  # a run more than 10 percent slower than its base warns
KEEP = 500  # rows kept after a trim
SLACK = 100  # rows past KEEP before the file is rewritten, so most runs only append
NAME = "suite-times.jsonl"


def default_path() -> Path:
    return state.home() / NAME


def load(path: Path) -> list[dict[str, Any]]:
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    rows = []
    for line in lines:
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict):
            rows.append(data)
    return rows


def record(path: Path, row: dict[str, Any]) -> bool:
    p = Path(path)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except OSError:  # a record is best effort: the run's verdict never depends on it
        return False
    try:  # the row is in: a failed trim does not undo it
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        if len(lines) <= KEEP + SLACK:
            return True
        jsonfile.write_atomic(p, "".join(f"{x}\n" for x in lines[-KEEP:]), mode=0o600, mkdir=False)
    except OSError:
        return True
    return True


def base_row(rows: list[dict[str, Any]], ancestors: list[str], repo: str, command: str, host: str,
             trees: Mapping[str, str] | None = None) -> dict[str, Any] | None:
    newest: dict[str, dict[str, Any]] = {}  # commit -> its last matching row in file order
    by_tree: dict[str, dict[str, Any]] = {}  # tree -> its last matching row in file order
    for r in rows:
        if r.get("repo") == repo and r.get("command") == command and r.get("host") == host:
            newest[str(r.get("commit"))] = r
            if r.get("tree"):
                by_tree[str(r["tree"])] = r
    for commit in ancestors:
        if commit in newest:
            return newest[commit]
        tree = (trees or {}).get(commit)
        if tree and tree in by_tree:  # a squash or bump commit holding a tested tree
            hit = by_tree[tree]
            return {**hit, "commit": commit, "via": hit.get("commit")}  # a copy: the file's row stays as it is
    return None


def carry(path: Path, frm: str, frm_tree: str, to_commit: str, to_tree: str, repo: str, host: str) -> list[dict[str, Any]]:
    """Copy the newest row of each command at commit frm or tree frm_tree to the commit to_commit (#1554); [] on none or an error."""
    try:  # never raises
        newest: dict[str, dict[str, Any]] = {}  # command -> its last matching row in file order
        for r in load(path):
            if r.get("repo") == repo and r.get("host") == host and (r.get("commit") == frm or (frm_tree and r.get("tree") == frm_tree)):
                newest[str(r.get("command"))] = r
        out = []
        for r in newest.values():
            row = {**r, "commit": to_commit, "tree": to_tree, "from": frm, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
            if not record(path, row):
                return []
            out.append(row)
        return out
    except (OSError, ValueError, TypeError):
        return []


def compare(seconds: float, base: dict[str, Any] | None, limit: float = LIMIT) -> tuple[str, str, dict[str, Any]]:
    try:  # the row comes from a shared file: its seconds may be anything
        then = float(base.get("seconds") or 0) if base else 0.0
    except (TypeError, ValueError, OverflowError):
        then = 0.0
    change = (seconds - then) / then * 100 if 0 < then < math.inf else math.nan  # NaN fails both bounds
    if base is None or not math.isfinite(change):  # no base, or one with no usable time (a tiny one overflows)
        return (f"run_tests: suite time {seconds:.1f} s, no base run recorded at or before the base commit", "",
                {"seconds": seconds, "base_seconds": None, "base_commit": None, "percent": None})
    commit = str(base.get("commit") or "")
    short = commit[:7]
    percent = round(change)
    line = f"run_tests: suite time {seconds:.1f} s vs base {then:.1f} s at {short} ({percent:+d}%)"
    warning = ""
    if seconds > then * (1 + limit):  # strictly above the limit
        warning = (f"suite time {seconds:.1f} s is {percent}% above the base run's {then:.1f} s at {short} "
                   f"(limit {round(limit * 100)}%); look for a test that rebuilds an expensive object per test (#1509)")
    return line, warning, {"seconds": seconds, "base_seconds": then, "base_commit": commit, "percent": percent}
