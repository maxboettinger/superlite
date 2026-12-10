#!/usr/bin/env python3
"""Decide whether Graphify should be used for this repo. Prints one JSON object.
--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # sibling modules
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core.git import git  # noqa: E402
from superlite.gitops.worktree import add_exclude  # noqa: E402


def tracked_stats(root: str) -> tuple[int, int]:
    out = subprocess.run(  # output + process spawn
        ["git", "-C", root, "ls-files", "-z"],
        capture_output=True, check=True,
    ).stdout.decode("utf-8", "replace")
    files = [f for f in out.split("\0") if f]
    loc = 0
    for f in files:
        try:
            with open(os.path.join(root, f), "rb") as fh:
                loc += sum(1 for _ in fh)  # per iteration: reads and counts every line
        except OSError:
            pass
    return len(files), loc


def decide(root: str, min_files: int, min_loc: int) -> dict[str, Any]:
    try:
        n_files, loc = tracked_stats(root)
    except (subprocess.CalledProcessError, OSError):
        n_files, loc = 0, 0
    installed = shutil.which("graphify") is not None
    allowed_env = "graphify" in [
        p.strip() for p in os.environ.get("SUPERLITE_ALLOW_INSTALL", "").split(",")
    ]
    res: dict[str, Any] = {"use": False, "reason": "", "installed": installed,
           "needs_install": False, "allowed": allowed_env}
    if n_files < min_files and loc < min_loc:
        res["reason"] = "small repo"
    elif installed:
        res.update(use=True, reason="graphify installed")
    else:
        res["needs_install"] = True
        if allowed_env:
            res.update(use=True, reason="install allowed")
        else:
            res["reason"] = "graphify missing, install not allowed"
    return res


def exclude_output(root: str) -> bool:
    """Keep graphify-out/ out of git: one line in the common dir's info/exclude. -> True when it is ignored after."""
    probe = "graphify-out/graph.json"  # a dir pattern matches a path below it
    try:
        add_exclude(root, "graphify-out", probe)
        return git(root, "check-ignore", "-q", probe)[0] == 0
    except OSError:
        return False


def main() -> int:
    ap = argparse.ArgumentParser(epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--plan")  # accepted and ignored (#1312)
    ap.add_argument("--root", default=".")
    ap.add_argument("--min-files", type=int, default=50)
    ap.add_argument("--min-loc", type=int, default=10000)
    a = ap.parse_args()
    res = decide(a.root, a.min_files, a.min_loc)
    res["excluded"] = exclude_output(a.root) if res["use"] else False
    print(json.dumps(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
