#!/usr/bin/env python3
"""Named feedback targets (#1646): which GitHub repo a `sl feedback add --target T` entry goes to.

File `<home>/feedback-targets.json`: `{"targets": {NAME: {"repo": "OWNER/NAME", "commands": [...], "paths": [...]}}}`.

Library: `load_targets(home)`, `parse_targets(text)`, `resolve(key, targets, default_repo)`. Stdlib only.
"""
# Complexity notation:
#   t = targets, c = commands and path globs of one target
from __future__ import annotations  # O(1)

import fnmatch  # O(1)
import json  # O(1)
import os  # O(1)
import re  # O(1)
import sys  # O(1)
from dataclasses import dataclass  # O(1)
from pathlib import Path  # O(1)

NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")  # O(1)
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")  # O(1)


class TargetError(ValueError):  # O(1)
    """A target file or key that cannot be used."""


@dataclass(frozen=True)  # O(1)
class Target:  # O(1)
    name: str  # O(1)
    repo: str  # O(1)
    commands: tuple[str, ...] = ()  # O(1)
    paths: tuple[str, ...] = ()  # O(1)


def _strings(value: object, what: str) -> tuple[str, ...]:  # O(1)
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):  # O(c)
        raise TargetError(f"{what} must be a list of strings")  # O(1)
    return tuple(str(v) for v in value)  # O(c)


def parse_targets(text: str) -> dict[str, Target]:  # O(t*c)
    try:  # O(1)
        data = json.loads(text)  # O(n)
    except (ValueError, RecursionError) as e:  # O(1)
        raise TargetError(f"not valid JSON: {e}") from e  # O(1)
    raw = data.get("targets") if isinstance(data, dict) else None  # O(1)
    if not isinstance(raw, dict):  # O(1)
        raise TargetError('expected {"targets": {...}}')  # O(1)
    out: dict[str, Target] = {}  # O(1)
    for name, body in raw.items():  # O(t)
        if not NAME_RE.match(name):  # O(1)
            raise TargetError(f"bad target name {name!r}")  # O(1)
        repo = body.get("repo") if isinstance(body, dict) else None  # O(1)
        if not isinstance(repo, str) or not REPO_RE.match(repo):  # O(1)
            raise TargetError(f"target {name}: repo must be OWNER/NAME")  # O(1)
        out[name] = Target(name, repo, _strings(body.get("commands", []), f"target {name}: commands"),
                           _strings(body.get("paths", []), f"target {name}: paths"))  # O(c)
    return out  # O(1)


def read_targets(home: Path) -> dict[str, Target]:  # O(t*c)
    """The targets of `<home>/feedback-targets.json`: {} when the file is absent; TargetError naming the file when it cannot be read or parsed."""
    path = Path(home) / "feedback-targets.json"  # O(1)
    try:  # O(1)
        text = path.read_text(encoding="utf-8")  # O(n)
    except FileNotFoundError:  # O(1)
        return {}  # O(1)
    except (OSError, ValueError) as e:  # O(1)
        raise TargetError(f"{path}: {e}") from e  # O(1)
    try:  # O(1)
        return parse_targets(text)  # O(t*c)
    except TargetError as e:  # O(1)
        raise TargetError(f"{path}: {e}") from e  # O(1)


def load_targets(home: Path) -> dict[str, Target]:  # O(t*c)
    try:  # O(1)
        return read_targets(home)  # O(t*c)
    except TargetError as e:  # O(1)
        print(f"feedback: ignoring {e}", file=sys.stderr)  # O(1)
        return {}  # O(1)


def is_path_key(key: str) -> bool:  # O(len key)
    """True when a target key is a path (it holds a `/` or starts with `~` or `.`); `resolve` matches it against the target path globs."""
    return "/" in key or key.startswith(("~", "."))  # O(len key)


def resolve(key: str | None, targets: dict[str, Target], default_repo: str | None) -> Target:  # O(t*c)
    key = "superlite" if key is None else key  # O(1)
    if key == "superlite" and "superlite" not in targets:  # O(1)
        if not default_repo:  # O(1)
            raise TargetError("no default repo for superlite feedback; pass --repo or configure a target")  # O(1)
        return Target("superlite", default_repo)  # O(1)
    if key in targets:  # O(1)
        return targets[key]  # O(1)
    for name in sorted(targets):  # O(t)
        if key in targets[name].commands:  # O(c)
            return targets[name]  # O(1)
    if is_path_key(key):  # O(len key)
        probe = os.path.expanduser(key)  # O(1)
        for name in sorted(targets):  # O(t)
            if any(fnmatch.fnmatch(probe, os.path.expanduser(g)) for g in targets[name].paths):  # O(c)
                return targets[name]  # O(1)
    known = ", ".join(sorted(targets)) or "none"  # O(t)
    raise TargetError(f"unknown feedback target {key}; known: {known}")  # O(1)
