#!/usr/bin/env python3
"""`sl run`: questions about the run itself, for third-party hooks (#671).

    run.py active [--plan P] [--session SID] [--json]

active: is a run active in P's state folder (a plan, a project folder or a `.superlite` folder; default: resolved as the
hooks do)? --session SID resolves the folder through that session's binding (a hook passes its input's `session_id`).
With --session and --plan both, it checks the session's bound folder and P's folder, and --json adds "checked" (both).
Prints text lines, or with --json one document (active, kind, state_dir, markers, batch, worktrees, checkpoint_files,
edited_after_checkpoint). Exit 0 while a run is active, 1 when none, 2 on usage errors. Stdlib only.
"""
from __future__ import annotations

import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def cmd_active(a: argparse.Namespace) -> int:
    from superlite.core import state
    import status
    if a.session is not None:
        if not state._SID.match(a.session):
            print(f"run: bad session id: {a.session}", file=sys.stderr)
            return 2
        os.environ["SUPERLITE_SESSION_ID"] = a.session
    sds = [state.resolve(a.plan, strict=False)]
    if a.plan is not None and a.session is not None:  # both: the session's binding is read on its own, not via $SUPERLITE_STATE_DIR
        b = state.bound(a.session)
        sds = [sds[0]] if b is None else [b, sds[0]]  # an unbound session adds no folder
    reports = [status.active(sd) for sd in dict.fromkeys(sds)]
    report = next((r for r in reports if r["active"]), reports[0])
    if a.session is not None and a.plan is not None:
        report = {**report, "checked": [str(sd) for sd in dict.fromkeys(sds)]}
    if a.json:
        print(json.dumps(report))
    else:
        for ln in status.active_lines(report):
            print(ln)
    return 0 if report["active"] else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sl run")
    sub = ap.add_subparsers(dest="cmd", metavar="active")
    act = sub.add_parser("active", help="exit 0 while a run is active, 1 when none")
    act.add_argument("--plan", default=None)
    act.add_argument("--session", default=None)
    act.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd != "active":
        ap.print_usage(sys.stderr)
        print("run: expected a subcommand: active", file=sys.stderr)
        return 2
    return cmd_active(a)


if __name__ == "__main__":
    sys.exit(main())
