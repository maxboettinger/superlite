#!/usr/bin/env python3
"""Pick the failing eval cases whose with-plugin runs disagree, so evals.sh reruns each once."""
from __future__ import annotations
import json
import re
import sys
from typing import Any

SAFE = re.compile(r"[A-Za-z0-9._-]+")


def retry_cases(result: dict[str, Any]) -> tuple[list[str], str]:
    if result.get("partial"):
        return [], "partial run"
    threshold = (result.get("suite") or {}).get("threshold", 1.0)
    failing = []
    for c in result.get("cases") or []:
        score = (c.get("aggregates") or {}).get("score")
        if score is None or score < threshold:
            failing.append(c)
    if not failing:
        return [], "no failing case"
    names = []
    for c in failing:
        name = str(c.get("name", ""))
        runs = [bool(r.get("passed")) for r in (c.get("arms") or {}).get("with") or []]
        scored = (c.get("aggregates") or {}).get("score") is not None
        if not (scored and True in runs and False in runs):
            return [], f"{name} failed every run"
        if not SAFE.fullmatch(name):
            return [], f"unsafe case name: {name}"
        names.append(name)
    return names, ""


def main(argv: list[str]) -> int:
    try:
        with open(argv[0], encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, IndexError):
        print("evals_retry: cannot read result JSON", file=sys.stderr)
        return 2
    names, reason = retry_cases(data if isinstance(data, dict) else {})
    if not names:
        print(reason, file=sys.stderr)
        return 1
    print("\n".join(names))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
