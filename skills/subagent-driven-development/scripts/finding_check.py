#!/usr/bin/env python3
"""Finding check: verify the line a reviewer finding quotes, fingerprint it, and keep a per-run ledger.

Library: normalize(s), fingerprint(file, quote, problem=""), verify(root, finding, window=10) -> {state, line, reason},
LEDGER, load(sd), append(sd, row), next_round(rows), prior(rows, fp). Stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from collections.abc import Mapping, Sequence
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core.stores.incidents import append as _locked_append  # locked append with fsync

LEDGER = "findings.jsonl"
MAX_BYTES = 2 * 1024 * 1024
MIN_QUOTE = 6  # normalized characters; shorter quotes prove nothing
_WS = re.compile(r"\s+")


def normalize(s: object) -> str:
    """Collapse whitespace runs to one space; strip surrounding whitespace and backticks."""
    s = s if isinstance(s, str) else ("" if s is None or isinstance(s, (list, dict)) else str(s))
    return _WS.sub(" ", s).strip().strip("`").strip()


def fingerprint(file: object, quote: object, problem: object = "") -> str:
    """Ten hex characters over the file and the normalized quote (the problem text when the quote is empty)."""
    q = normalize(quote)
    file = file if isinstance(file, str) else ""
    key = file + "\n" + q if q else file + "\n?" + normalize(problem)
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]


def _int(v: str | float | None) -> int:
    if v is None:
        return 0
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def verify(root: str | Path, finding: Mapping[str, Any], window: int = 10) -> dict[str, Any]:
    """State verified (quote within `window` lines of the claimed line), moved (elsewhere) or unverified."""
    line = _int(finding.get("line"))

    def res(state: str, at: int, reason: str) -> dict[str, Any]:
        return {"state": state, "line": at, "reason": reason}

    q = normalize(finding.get("quote"))
    if not q:
        return res("unverified", line, "no quote")
    if len(q) < MIN_QUOTE:
        return res("unverified", line, "quote too short")
    try:
        base = Path(root).resolve()
        target = (base / str(finding.get("file") or "")).resolve()
        target.relative_to(base)
    except (ValueError, OSError):
        return res("unverified", line, "outside root")
    try:
        if not target.is_file():
            return res("unverified", line, "file not found")
        if target.stat().st_size > MAX_BYTES:
            return res("unverified", line, "file too large")
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return res("unverified", line, "file not found")
    hits = [i for i, t in enumerate(text.splitlines(), 1) if q in normalize(t)]
    if not hits:
        return res("unverified", line, "quote not in file")
    best = min(hits, key=lambda i: (abs(i - line), i))
    if abs(best - line) <= window:
        return res("verified", best, "")
    return res("moved", best, "quote found at line %d" % best)


def load(sd: str | Path) -> list[dict[str, Any]]:
    """Ledger rows of a run folder; a missing file or an unparsable line is skipped."""
    rows = []
    try:
        lines = (Path(sd) / LEDGER).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return rows
    for ln in lines:
        try:
            row = json.loads(ln)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def append(sd: str | Path, row: dict[str, Any]) -> None:  # locked append
    _locked_append(Path(sd) / LEDGER, [row])


def next_round(rows: Sequence[Mapping[str, Any]]) -> int:
    return max([_int(r.get("round")) for r in rows] + [0]) + 1


def prior(rows: Sequence[dict[str, Any]], fp: str) -> dict[str, Any] | None:
    """The newest routed or dismissed row with this fingerprint, else None."""
    for r in reversed(rows):
        if r.get("fp") == fp and r.get("state") in ("routed", "dismissed"):
            return r
    return None
