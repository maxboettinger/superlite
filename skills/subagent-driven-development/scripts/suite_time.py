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
# Complexity notation: n = rows in the file, a = ancestor commits
from __future__ import annotations  # O(1)

import json  # O(1)
import math  # O(1)
import os  # O(1)
import sys  # O(1)
import tempfile  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from typing import Any, Mapping  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)

import state  # noqa: E402  # O(1)

LIMIT = 0.10  # a run more than 10 percent slower than its base warns | O(1)
KEEP = 500  # rows kept after a trim | O(1)
SLACK = 100  # rows past KEEP before the file is rewritten, so most runs only append | O(1)
NAME = "suite-times.jsonl"  # O(1)


def default_path() -> Path:  # O(1)
    return state.home() / NAME  # O(1)


def load(path: Path) -> list[dict[str, Any]]:  # O(n)
    try:  # O(1)
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()  # O(n)
    except OSError:  # O(1)
        return []  # O(1)
    rows = []  # O(1)
    for line in lines:  # O(n) iterations
        try:  # O(1)
            data = json.loads(line)  # O(line)
        except ValueError:  # O(1)
            continue  # O(1)
        if isinstance(data, dict):  # O(1)
            rows.append(data)  # O(1)
    return rows  # O(1)


def record(path: Path, row: dict[str, Any]) -> bool:  # O(n)
    p = Path(path)  # O(1)
    try:  # O(1)
        p.parent.mkdir(parents=True, exist_ok=True)  # O(d)
        with p.open("a", encoding="utf-8") as fh:  # O(1)
            fh.write(json.dumps(row) + "\n")  # O(row)
    except OSError:  # a record is best effort: the run's verdict never depends on it | O(1)
        return False  # O(1)
    try:  # the row is in: a failed trim does not undo it | O(1)
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()  # O(n)
        if len(lines) <= KEEP + SLACK:  # O(1)
            return True  # O(1)
        fd, tmp = tempfile.mkstemp(prefix=f".{p.name}.", dir=str(p.parent))  # same folder, so os.replace is atomic | O(1)
        try:  # O(1)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:  # O(1)
                fh.write("".join(f"{x}\n" for x in lines[-KEEP:]))  # O(KEEP)
            os.replace(tmp, p)  # O(1)
        except OSError:  # O(1)
            Path(tmp).unlink(missing_ok=True)  # O(1)
            raise  # O(1)
    except OSError:  # O(1)
        return True  # O(1)
    return True  # O(1)


def base_row(rows: list[dict[str, Any]], ancestors: list[str], repo: str, command: str, host: str,  # O(n + a)
             trees: Mapping[str, str] | None = None) -> dict[str, Any] | None:  # O(1)
    newest: dict[str, dict[str, Any]] = {}  # commit -> its last matching row in file order | O(1)
    by_tree: dict[str, dict[str, Any]] = {}  # tree -> its last matching row in file order | O(1)
    for r in rows:  # O(n) iterations
        if r.get("repo") == repo and r.get("command") == command and r.get("host") == host:  # O(1)
            newest[str(r.get("commit"))] = r  # O(1)
            if r.get("tree"):  # O(1)
                by_tree[str(r["tree"])] = r  # O(1)
    for commit in ancestors:  # O(a) iterations
        if commit in newest:  # O(1)
            return newest[commit]  # O(1)
        tree = (trees or {}).get(commit)  # O(1)
        if tree and tree in by_tree:  # a squash or bump commit holding a tested tree | O(1)
            hit = by_tree[tree]  # O(1)
            return {**hit, "commit": commit, "via": hit.get("commit")}  # a copy: the file's row stays as it is | O(row)
    return None  # O(1)


def carry(path: Path, frm: str, frm_tree: str, to_commit: str, to_tree: str, repo: str, host: str) -> list[dict[str, Any]]:  # O(n)
    """Copy the newest row of each command at commit frm or tree frm_tree to the commit to_commit (#1554); [] on none or an error."""
    try:  # never raises | O(1)
        newest: dict[str, dict[str, Any]] = {}  # command -> its last matching row in file order | O(1)
        for r in load(path):  # O(n) iterations
            if r.get("repo") == repo and r.get("host") == host and (r.get("commit") == frm or (frm_tree and r.get("tree") == frm_tree)):  # O(1)
                newest[str(r.get("command"))] = r  # O(1)
        out = []  # O(1)
        for r in newest.values():  # O(c) iterations
            row = {**r, "commit": to_commit, "tree": to_tree, "from": frm, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}  # O(row)
            if not record(path, row):  # O(n)
                return []  # O(1)
            out.append(row)  # O(1)
        return out  # O(c)
    except (OSError, ValueError, TypeError):  # O(1)
        return []  # O(1)


def compare(seconds: float, base: dict[str, Any] | None, limit: float = LIMIT) -> tuple[str, str, dict[str, Any]]:  # O(1)
    try:  # the row comes from a shared file: its seconds may be anything | O(1)
        then = float(base.get("seconds") or 0) if base else 0.0  # O(1)
    except (TypeError, ValueError, OverflowError):  # O(1)
        then = 0.0  # O(1)
    change = (seconds - then) / then * 100 if 0 < then < math.inf else math.nan  # NaN fails both bounds | O(1)
    if base is None or not math.isfinite(change):  # no base, or one with no usable time (a tiny one overflows) | O(1)
        return (f"run_tests: suite time {seconds:.1f} s, no base run recorded at or before the base commit", "",  # O(1)
                {"seconds": seconds, "base_seconds": None, "base_commit": None, "percent": None})  # O(1)
    commit = str(base.get("commit") or "")  # O(1)
    short = commit[:7]  # O(1)
    percent = round(change)  # O(1)
    line = f"run_tests: suite time {seconds:.1f} s vs base {then:.1f} s at {short} ({percent:+d}%)"  # O(1)
    warning = ""  # O(1)
    if seconds > then * (1 + limit):  # strictly above the limit | O(1)
        warning = (f"suite time {seconds:.1f} s is {percent}% above the base run's {then:.1f} s at {short} "  # O(1)
                   f"(limit {round(limit * 100)}%); look for a test that rebuilds an expensive object per test (#1509)")  # O(1)
    return line, warning, {"seconds": seconds, "base_seconds": then, "base_commit": commit, "percent": percent}  # O(1)
