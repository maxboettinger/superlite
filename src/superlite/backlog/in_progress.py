#!/usr/bin/env python3
"""Which backlog issues another session already builds (#813): Jira status in the In Progress category, a worktree, or a local or origin branch that names the issue."""
from __future__ import annotations
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from superlite.backlog import base as bk

LIVE_ENV = "SUPERLITE_IN_PROGRESS_LIVE"
GIT_TIMEOUT = 30
PART_MAX = 80
STATUS_MAX = 40
ERR_MAX = 120
KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-[1-9][0-9]*$")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def _names_key(key: str, name: str) -> bool:
    return re.search(r"(?<![A-Za-z0-9])" + re.escape(key) + r"(?![0-9])", name, re.I) is not None


def _names_number(num: int, name: str) -> bool:
    last = name.rstrip("/").rsplit("/", 1)[-1]
    return re.match(r"(?:(?:issues?|gh)[-_]?)?" + str(num) + r"(?:$|[-_])", last, re.I) is not None


def _named(ref: object, name: str) -> bool:
    if isinstance(ref, int) and not isinstance(ref, bool):
        return _names_number(ref, name)
    return isinstance(ref, str) and _names_key(ref, name)


def match(ref: object, names: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The names that name the issue `ref` (a number or a Jira key), in input order; a worktree hit hides the hit of its own branch."""
    found: list[Any] = []
    for n in names:
        if n.get("kind") == "worktree":
            if _named(ref, os.path.basename(n["name"].rstrip("/"))) or _named(ref, n.get("branch") or ""):
                found.append(n)
        elif _named(ref, n["name"]):
            found.append(n)
    hidden = {n["branch"] for n in found if n.get("kind") == "worktree" and n.get("branch")}
    return [n for n in found if not (n.get("kind") == "branch" and n["name"] in hidden)]


def _git(root: Path, args: list[str], what: str) -> tuple[str, str | None]:
    try:
        r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=GIT_TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return "", f"{what} failed: {e}"[:len(what) + 9 + ERR_MAX]
    if r.returncode:
        return "", f"{what} failed: {(r.stderr or '').strip()[:ERR_MAX]}"
    return r.stdout, None


def git_names(root: Path) -> tuple[list[dict[str, Any]], str | None]:
    """(worktrees other than the main checkout, then local and origin branches; error text or None). Never raises."""
    out, err = _git(root, ["worktree", "list", "--porcelain"], "git worktree list")
    if err:
        return [], err
    me = os.path.realpath(root)
    names: list[Any] = []
    for block in out.split("\n\n"):
        path, branch = None, ""
        for line in block.splitlines():
            if line.startswith("worktree "):
                path = os.path.realpath(line[9:])
            elif line.startswith("branch refs/heads/"):
                branch = line[len("branch refs/heads/"):]
        if path and path != me:
            names.append({"kind": "worktree", "name": path, "branch": branch})
    out, err = _git(root, ["for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin"], "git for-each-ref")
    seen: set[Any] = set()
    for ref in out.splitlines():
        name = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref[len("refs/remotes/origin/"):] if ref.startswith("refs/remotes/origin/") else ""
        if name and name != "HEAD" and name not in seen:
            seen.add(name)
            names.append({"kind": "branch", "name": name})
    return names, err


def jira_in_progress(keys: list[str]) -> tuple[dict[str, str], str | None]:
    """({key: status name} for keys whose status category is In Progress, from one search; error text or None)."""
    if not keys:
        return {}, None
    jql = "key in (" + ", ".join(keys) + ') AND statusCategory = "In Progress"'
    try:
        res = bk._acli(["jira", "workitem", "search", "--jql", jql, "--fields", "key,status", "--paginate", "--json"])
    except RuntimeError as e:
        return {}, str(e)
    if not isinstance(res, list):
        return {}, "acli search gave no issue list"
    found: dict[str, str] = {}
    for it in res:
        if not isinstance(it, dict) or it.get("key") not in keys:
            continue
        raw_fields = it.get("fields")
        f = raw_fields if isinstance(raw_fields, dict) else {}
        raw_status = f.get("status")
        st = raw_status if isinstance(raw_status, dict) else {}
        found[it["key"]] = str(st.get("name") or "In Progress")[:STATUS_MAX]
    return found, None


def _clean(text: str) -> str:
    return " ".join(CTRL_RE.sub(" ", str(text)).split())[:PART_MAX]


def _part(h: dict[str, Any]) -> str:
    if h.get("kind") == "status":
        return "Jira status " + _clean(h["name"])
    if h.get("kind") == "worktree":
        return "worktree " + _clean(os.path.basename(h["name"].rstrip("/")))
    return "branch " + _clean(h["name"])


def label(hits: list[dict[str, Any]]) -> str:
    """A one-line, control-free description of the hits: the first two, then how many more."""
    out = "; ".join(_part(h) for h in hits[:2])
    return out + (f" (+{len(hits) - 2} more)" if len(hits) > 2 else "")


def hits(items: list[dict[str, Any]], jira: bool, root: Path) -> tuple[dict[Any, list[dict[str, Any]]], list[str]]:
    """({number: [hit, ...]} for the items another session builds, [report lines for reads that failed]). Reads nothing when the gate is off or there are no items."""
    if os.environ.get(LIVE_ENV) == "0" or not items:
        return {}, []
    lines: list[Any] = []
    keys = [i["number"] for i in items if isinstance(i.get("number"), str) and KEY_RE.fullmatch(i["number"])]
    status: dict[Any, Any] = {}
    if jira and keys:
        status, err = jira_in_progress(keys)
        if err:
            lines.append(f"in progress: Jira status not read ({err[:ERR_MAX]}); worktrees and branches still checked")
    names, err = git_names(root)
    if err:
        lines.append(f"in progress: worktrees and branches not read ({err[:ERR_MAX]})")
    found: dict[Any, Any] = {}
    for i in items:
        ref = i["number"]
        hit = ([{"kind": "status", "name": status[ref]}] if ref in status else []) + match(ref, names)
        if hit:
            found[ref] = hit
    return found, lines
