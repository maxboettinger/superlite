#!/usr/bin/env python3
"""suite_stamp: reads the green-test stamp a `maxapp test` run leaves in the git common dir (`maxapp/test/<tree id>.<platform>`, lines tree=, platform=, commit=, tests=; counts only when tree= and platform= match and tests is an integer above 0; for maxapp test --ios a stamp holding only= (a run narrowed to named suites) counts as none; superlite reads it and never writes it), finds the commit whose tree a stamp covers (green_base: HEAD first, else the first stamped first-parent ancestor when every path changed since is not code), tells for the ship sync whether the tree changed in code or only in not-code paths (sync_change), and matches paths against the not_code globs; plain maxapp test follows the .maxapp test_full at the git top: an iOS part there needs the iOS stamp too (whole for iOS, only= holding the same suites for iOS=<list>), and a malformed test_full counts as none; maxapp_test tells any `maxapp test` command, whatever options follow (#1281) (#627, #639, #718, #720)."""
from __future__ import annotations

import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ship_tool  # noqa: E402


def maxapp_platforms(command: str) -> "list[str] | None":
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    tool = ship_tool.name()
    if tool is None or not words or Path(words[0]).name != tool or words[1:2] != ["test"]:
        return None
    if words[2:] == []:
        return ["macOS"]
    if words[2:] == ["--ios"]:
        return ["macOS", "iOS"]
    return None


def maxapp_test(command: str) -> bool:
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    tool = ship_tool.name()
    return tool is not None and len(words) >= 2 and Path(words[0]).name == tool and words[1] == "test"


def _glob_re(g: str) -> "re.Pattern[str]":
    out = ""
    i = 0
    while i < len(g):
        if g.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif g.startswith("**", i):
            out += ".*"
            i += 2
        elif g[i] == "*":
            out += "[^/]*"
            i += 1
        elif g[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(g[i])
            i += 1
    return re.compile(out)


def is_not_code(path: str, globs: "list[str]") -> bool:
    return any(_glob_re(g).fullmatch(path) for g in globs)


def _git(root: str | Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)
    return r.stdout


def _changed(root: str | Path, base: str) -> "list[str]":
    tracked = _git(root, "diff", "--name-only", "--no-renames", "-z", base).split("\0")
    other = _git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
    paths = sorted({p for p in tracked + other if p and not p.startswith(".build/")})
    return paths


def test_full_ios(root: str | Path) -> "frozenset[str] | None":
    top = Path(_git(root, "rev-parse", "--show-toplevel").strip())
    tool = ship_tool.name()
    if tool is None:
        return None
    f = top / f".{tool}"
    if not f.is_file():
        return None
    kv: "dict[str, str]" = {}
    for line in f.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.rstrip(), value.lstrip()
        if value[:1] in ('"', "'") or key in kv:
            raise ValueError(f".{tool}: invalid line for {key}")
        kv[key] = value
    words = kv.get("test_full", "").split()
    if not words:
        return None
    seen: "set[str]" = set()
    ios: "frozenset[str] | None" = None
    for w in words:
        part = "iOS" if w == "iOS" or w.startswith("iOS=") else w
        if part not in ("macOS", "iOS", "lint") or part in seen:
            raise ValueError(f"test_full: invalid word {w}")
        seen.add(part)
        if w == "iOS":
            ios = frozenset()
        elif part == "iOS":
            lst = w[4:]
            if not lst or lst.startswith(",") or lst.endswith(",") or ",," in lst:
                raise ValueError(f"test_full: invalid iOS list {w}")
            ios = frozenset(lst.split(","))
    if "macOS" not in seen:
        raise ValueError("test_full: macOS missing")
    return ios


def _read_stamp(f: Path, tree: str, platform: str, whole: bool = False, suites: "frozenset[str] | None" = None) -> "int | None":
    try:
        text = f.read_text()
    except OSError:
        return None
    kv = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    if kv.get("tree") != tree or kv.get("platform") != platform:
        return None
    if whole and "only" in kv:  # a suite-narrowed stamp covers part of the suite (#718)
        return None
    if suites and ("only" not in kv or frozenset(x for x in kv["only"].split(",") if x) != suites):  # narrowed run: same suites (#720)
        return None
    try:
        n = int(kv.get("tests", ""))
    except ValueError:
        return None
    return n if n > 0 else None


def green_base(root: str | Path, command: str, not_code: "list[str]", depth: int = 50) -> "dict[str, Any] | None":
    platforms = maxapp_platforms(command)
    if platforms is None:
        return None
    mac_whole = ios_whole = "iOS" in platforms  # maxapp test --ios runs the whole iOS suite
    suites = None
    try:
        if platforms == ["macOS"]:  # a plain run follows the .maxapp test_full (#720)
            ios = test_full_ios(root)
            if ios is not None:
                platforms = ["macOS", "iOS"]
                ios_whole = not ios
                suites = ios or None
        common = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
        commits = _git(root, "rev-list", "--first-parent", f"--max-count={depth}", "HEAD").split()
        for c in commits:
            tree = _git(root, "rev-parse", f"{c}^{{tree}}").strip()
            files = [common / str(ship_tool.name()) / "test" / f"{tree}.{p}" for p in platforms]
            if not any(f.exists() for f in files):  # not stamped: try the next ancestor
                continue
            counts = [_read_stamp(f, tree, p, ios_whole if p == "iOS" else mac_whole, suites if p == "iOS" else None) for f, p in zip(files, platforms)]
            known = [n for n in counts if n is not None]
            if len(known) != len(counts):  # a missing count: the first stamped commit is the base
                return None
            changed = _changed(root, c)
            if not all(is_not_code(p, not_code) for p in changed):
                return None
            return {"commit": c, "tree": tree, "tests": sum(known), "platforms": platforms,
                    "stamps": [str(f) for f in files], "changed": changed}
    except (subprocess.CalledProcessError, OSError, ValueError):
        return None
    return None


def sync_change(root: str | Path, before: str, after: str, not_code: "list[str]") -> "tuple[str, list[str]]":
    try:
        if _git(root, "rev-parse", f"{before}^{{tree}}") == _git(root, "rev-parse", f"{after}^{{tree}}"):
            return "unchanged", []
        paths = sorted(p for p in _git(root, "diff", "--name-only", "--no-renames", "-z", before, after).split("\0") if p)
    except (subprocess.CalledProcessError, OSError):
        return "code", []
    return ("not_code" if all(is_not_code(p, not_code) for p in paths) else "code"), paths
