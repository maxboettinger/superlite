#!/usr/bin/env python3
"""Batched tracker reads for backlog: which issues are still open (one GraphQL call per 100 numbers, one Jira search), and Jira issues read by key."""
from __future__ import annotations
import json
import re
import subprocess
from pathlib import Path
from typing import Any

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
CHUNK = 100


def _num(i: object) -> bool:
    return isinstance(i, int) and not isinstance(i, bool) and i > 0


def _gh_closed(repo: str, nums: list[int], root: Path, failed: list[str] | None = None) -> set[int]:
    """Numbers GitHub reports CLOSED or MERGED; a failed or unreadable call reports none and, with `failed`, adds one reason text."""
    why: list[Any] = []
    owner, name = repo.split("/")
    closed: set[int] = set()
    for k in range(0, len(nums), CHUNK):
        part = nums[k:k + CHUNK]
        body = " ".join(f"i{n}:issue(number:{n}){{state}}" for n in part)
        q = f'query{{repository(owner:"{owner}",name:"{name}"){{{body}}}}}'
        try:
            r = subprocess.run(["gh", "api", "graphql", "-f", "query=" + q], capture_output=True, text=True, timeout=60, cwd=root)
        except subprocess.TimeoutExpired:
            why.append("gh timed out")
            continue
        except OSError as e:
            why.append(f"gh not run: {e.strerror or e.__class__.__name__}")
            continue
        try:
            repo_d = json.loads(r.stdout)["data"]["repository"]
        except (ValueError, KeyError, TypeError):
            why.append(f"gh exit {r.returncode}" if r.returncode else "unreadable reply")
            continue
        if not isinstance(repo_d, dict):
            why.append(f"gh exit {r.returncode}" if r.returncode else "unreadable reply")
            continue
        for n in part:
            a = repo_d.get(f"i{n}")
            if isinstance(a, dict) and a.get("state") in ("CLOSED", "MERGED"):
                closed.add(n)
    if why and failed is not None:
        failed.append(f"GitHub issue states not read ({why[0]})")
    return closed


def _jira_done(keys: list[str], failed: list[str] | None = None) -> set[str]:
    """Keys whose status category is done, from one search; a failed search reports none and, with `failed`, adds one reason text."""
    import backlog
    jql = "key in (" + ", ".join(keys) + ") AND statusCategory = Done"
    try:
        res = backlog._acli(["jira", "workitem", "search", "--jql", jql, "--fields", "key", "--paginate", "--json"])
    except RuntimeError as e:
        if failed is not None:
            failed.append(f"Jira issue states not read ({str(e)[:80]})")
        return set()
    if not isinstance(res, list):
        if failed is not None:
            failed.append("Jira issue states not read (acli returned no list)")
        return set()
    return {it["key"] for it in res if isinstance(it, dict) and it.get("key") in keys}


def open_now(repo: str, issues: list[Any], root: Path, failed: list[str] | None = None) -> list[Any]:
    """The issues still open, in input order. Anything unreadable, malformed or unknown stays in the list; with `failed`, each failed read adds one reason text."""
    import backlog
    nums = [i for i in issues if _num(i)]
    keys = [i for i in issues if isinstance(i, str) and backlog.KEY_RE.fullmatch(i)]
    ok = isinstance(repo, str) and REPO_RE.fullmatch(repo) is not None
    if nums and not ok and failed is not None:
        failed.append("GitHub issue states not read (no owner/repo for this backlog)")
    closed = _gh_closed(repo, nums, root, failed) if nums and ok else set()
    done = _jira_done(keys, failed) if keys else set()
    return [i for i in issues if not ((_num(i) and i in closed) or (isinstance(i, str) and i in done))]


def jira_by_key(keys: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """(issues read, keys not read) for Jira keys, each through `acli jira workitem view`; a failed or mismatching view leaves the key unread."""
    import backlog
    found: list[Any] = []
    unread: list[Any] = []
    for k in keys:
        item = None
        if isinstance(k, str) and backlog.KEY_RE.fullmatch(k):
            try:
                res = backlog._acli(["jira", "workitem", "view", k, "--fields", "key,summary,description", "--json"])
            except RuntimeError:
                res = None
            for c in res if isinstance(res, list) else [res]:
                if isinstance(c, dict) and (c.get("key") == k or ("key" not in c and isinstance(c.get("fields"), dict))):
                    item = c
                    break
        if item is None:
            unread.append(k)
            continue
        f = item.get("fields") if isinstance(item.get("fields"), dict) else {}
        found.append({"number": k, "title": str(f.get("summary") or ""), "body": backlog._body(backlog.adf_text(f.get("description")))})
    return found, unread
