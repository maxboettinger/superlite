#!/usr/bin/env python3
"""Decide whether a pushed commit is only a version bump, so CI can skip the suite.

Writes `suite=false` to $GITHUB_OUTPUT (stdout when unset) only when the push is on a branch other than the default branch and HEAD
changes nothing but the declared version fields of the files listed in `.version-bump.json`. Every other case, and any git or JSON
error, writes `suite=true`.
"""
import json
import os
import subprocess
import sys
from typing import Any

ALLOWLIST = ".version-bump.json"


def git(*args: str) -> str:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True, timeout=60, env=env).stdout


def pop_field(doc: Any, path: str) -> Any:  # noqa: ANN401 - decoded JSON
    """Remove the dotted `path` (list indices are digits) from `doc` and return the removed value."""
    parts = path.split(".")
    node = doc
    for part in parts[:-1]:
        node = node[int(part)] if isinstance(node, list) else node[part]
    last = parts[-1]
    if isinstance(node, list):
        value = node[int(last)]
        node[int(last)] = None
    else:
        value = node.pop(last)
    return value


def version_only() -> bool:
    if os.environ.get("GITHUB_EVENT_NAME") != "push":
        return False
    ref = os.environ.get("GITHUB_REF_NAME", "")
    if not ref or ref == os.environ.get("CI_DEFAULT_BRANCH", ""):
        return False
    commits = git("rev-list", "--parents", "-n", "1", "HEAD").split()
    if len(commits) != 2:
        return False
    parent = commits[1]
    tokens = git("diff", "--raw", "--no-renames", "-z", parent, "HEAD").split("\0")
    changed: list[str] = []
    for i in range(0, len(tokens) - 1, 2):
        meta = tokens[i].lstrip(":").split()
        old_mode, new_mode, status = meta[0], meta[1], meta[4]
        if status != "M" or old_mode != new_mode:
            return False
        changed.append(tokens[i + 1])
    if not changed or ALLOWLIST in changed:
        return False
    fields = {f["path"]: f["field"] for f in json.loads(git("show", f"HEAD:{ALLOWLIST}"))["files"]}
    for path in changed:
        if path not in fields:
            return False
        before = json.loads(git("show", f"{parent}:{path}"))
        after = json.loads(git("show", f"HEAD:{path}"))
        old_value = pop_field(before, fields[path])
        new_value = pop_field(after, fields[path])
        if old_value == new_value or before != after:
            return False
    return True


def main() -> int:
    try:
        skip = version_only()
    except Exception:  # noqa: BLE001 - any git or JSON problem means the suite runs
        skip = False
    line = f"suite={'false' if skip else 'true'}\n"
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(line)
    else:
        sys.stdout.write(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
