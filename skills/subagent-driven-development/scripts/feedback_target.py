#!/usr/bin/env python3
"""Named feedback targets (#1646): which GitHub repo a `sl feedback add --target T` entry goes to.

File `<home>/feedback-targets.json`: `{"targets": {NAME: {"repo": "OWNER/NAME", "commands": [...], "paths": [...]}}}`.

Library: `load_targets(home)`, `parse_targets(text)`, `resolve(key, targets, default_repo)`. Stdlib only.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class TargetError(ValueError):
    """A target file or key that cannot be used."""


@dataclass(frozen=True)
class Target:
    name: str
    repo: str
    commands: tuple[str, ...] = ()
    paths: tuple[str, ...] = ()


def _strings(value: object, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise TargetError(f"{what} must be a list of strings")
    return tuple(str(v) for v in value)


def parse_targets(text: str) -> dict[str, Target]:
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as e:
        raise TargetError(f"not valid JSON: {e}") from e
    raw = data.get("targets") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        raise TargetError('expected {"targets": {...}}')
    out: dict[str, Target] = {}
    for name, body in raw.items():
        if not NAME_RE.match(name):
            raise TargetError(f"bad target name {name!r}")
        repo = body.get("repo") if isinstance(body, dict) else None
        if not isinstance(repo, str) or not REPO_RE.match(repo):
            raise TargetError(f"target {name}: repo must be OWNER/NAME")
        out[name] = Target(name, repo, _strings(body.get("commands", []), f"target {name}: commands"),
                           _strings(body.get("paths", []), f"target {name}: paths"))
    return out


def read_targets(home: Path) -> dict[str, Target]:
    """The targets of `<home>/feedback-targets.json`: {} when the file is absent; TargetError naming the file when it cannot be read or parsed."""
    path = Path(home) / "feedback-targets.json"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise TargetError(f"{path}: {e}") from e
    try:
        return parse_targets(text)
    except TargetError as e:
        raise TargetError(f"{path}: {e}") from e


def load_targets(home: Path) -> dict[str, Target]:
    try:
        return read_targets(home)
    except TargetError as e:
        print(f"feedback: ignoring {e}", file=sys.stderr)
        return {}


def is_path_key(key: str) -> bool:
    """True when a target key is a path (it holds a `/` or starts with `~` or `.`); `resolve` matches it against the target path globs."""
    return "/" in key or key.startswith(("~", "."))


def resolve(key: str | None, targets: dict[str, Target], default_repo: str | None) -> Target:
    key = "superlite" if key is None else key
    if key == "superlite" and "superlite" not in targets:
        if not default_repo:
            raise TargetError("no default repo for superlite feedback; pass --repo or configure a target")
        return Target("superlite", default_repo)
    if key in targets:
        return targets[key]
    for name in sorted(targets):
        if key in targets[name].commands:
            return targets[name]
    if is_path_key(key):
        probe = os.path.expanduser(key)
        for name in sorted(targets):
            if any(fnmatch.fnmatch(probe, os.path.expanduser(g)) for g in targets[name].paths):
                return targets[name]
    known = ", ".join(sorted(targets)) or "none"
    raise TargetError(f"unknown feedback target {key}; known: {known}")
