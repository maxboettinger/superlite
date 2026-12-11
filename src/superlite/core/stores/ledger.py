"""The progress ledger's commit lines: append and read (W2.0, from commit_task, which re-exports them)."""
from __future__ import annotations

import re
from pathlib import Path

COMMIT_LINE = re.compile(r"^\s*[-*+]?\s*commit\s+([A-Z]{1,3}\d+[A-Za-z]?)\s+[0-9a-f]{7,40}")
SURROGATE = re.compile("[\ud800-\udfff]")  # lone surrogates from argv cannot be written as UTF-8


def append_ledger(ledger: str | Path, line: str) -> None:
    p = Path(ledger)
    p.parent.mkdir(parents=True, exist_ok=True)
    line = SURROGATE.sub("\ufffd", line)
    new = not p.exists() or p.stat().st_size == 0
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        if new:
            f.write("# Progress ledger\n\n")
        f.write(line + "\n")


def committed_tasks(ledger: str | Path) -> set[str]:
    p = Path(ledger)
    if not p.exists():
        return set()
    out: set[str] = set()
    for ln in p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").split("\n"):
        m = COMMIT_LINE.match(ln)
        if m:
            out.add(m.group(1))
    return out
