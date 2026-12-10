#!/usr/bin/env python3
"""Hold a task that waits for a human step, release it, or list the held tasks.

    hold.py Tn [Tm ...] --reason TEXT | --release Tn [Tm ...] | (no ids: list)  [--plan P] [--ledger L]

Appends `- Hold Tn: reason` / `- Release Tn` to the run ledger (`progress.md`); next_tasks.held_tasks reads them
and the dispatch skips held tasks. Ledger defaults to the run folder of `--plan`, else the session's run.
Errors: `hold: <reason>` on stderr, exit 2. Stdlib only.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core.stores import ledger as ledger_store  # noqa: E402
import next_tasks  # noqa: E402
from superlite.core import plan as core_plan  # noqa: E402
import state  # noqa: E402

TASK_ID = re.compile(r"^[A-Z]{1,3}\d+[A-Za-z]?$")


def _fail(msg: str) -> int:
    print(f"hold: {msg}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="hold.py", description=__doc__)
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--reason")
    ap.add_argument("--release", nargs="+", metavar="Tn")
    ap.add_argument("--plan")
    ap.add_argument("--ledger")
    a = ap.parse_args(argv)
    if a.ledger:
        ledger = Path(a.ledger)
    else:
        ledger = (state.for_plan(a.plan) if a.plan else state.resolve()) / "progress.md"
    held = next_tasks.held_tasks(ledger)
    done = ledger_store.committed_tasks(ledger)
    if not a.ids and not a.release:
        shown = [(t, r) for t, r in held.items() if t not in done]
        for t, r in shown:
            print(f"held {t}: {r}")
        if not shown:
            print("held: none")
        return 0
    if a.release and (a.ids or a.reason is not None):
        return _fail("--release takes its ids and no --reason")
    ids = a.release or a.ids
    for t in ids:
        if not TASK_ID.match(t):
            return _fail(f"bad task id {t!r}")
    lines = []
    if a.release:
        for t in ids:
            if t not in held:
                return _fail(f"{t} is not held")
            lines.append(f"- Release {t}")
        out = [f"released {t}" for t in ids]
    else:
        reason = " ".join((a.reason or "").split())
        if not reason:
            return _fail("--reason is required")
        if a.plan:
            known = core_plan.Plan.load(a.plan).by_id
            for t in ids:
                if t not in known:
                    return _fail(f"{t} is not in the plan (tasks: {' '.join(known)})")
        for t in ids:
            if t in done:
                return _fail(f"{t} is already committed")
            lines.append(f"- Hold {t}: {reason}")
        out = [f"held {t}: {reason}" for t in ids]
    ledger.parent.mkdir(parents=True, exist_ok=True)
    prev = ledger.read_text(encoding="utf-8", errors="replace") if ledger.exists() else ""
    lead = "\n" if prev and not prev.endswith("\n") else ""
    with ledger.open("a", encoding="utf-8", newline="\n") as f:
        f.write(lead + "\n".join(lines) + "\n")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
