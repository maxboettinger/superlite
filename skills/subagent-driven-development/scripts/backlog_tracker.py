#!/usr/bin/env python3
"""Batched tracker reads for backlog: which issues are still open (one GraphQL call per 100 numbers, one Jira search), and Jira issues read by key."""
from __future__ import annotations
import json
import re
import subprocess
from pathlib import Path
from typing import Any

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")  # O(1)
CHUNK = 100  # O(1)


def _num(i: object) -> bool:
    return isinstance(i, int) and not isinstance(i, bool) and i > 0  # O(1)


def _gh_closed(repo: str, nums: list[int], root: Path, failed: list[str] | None = None) -> set[int]:
    """Numbers GitHub reports CLOSED or MERGED; a failed or unreadable call reports none and, with `failed`, adds one reason text."""
    why: list[Any] = []  # O(1)
    owner, name = repo.split("/")  # O(1)
    closed: set[int] = set()  # O(1)
    for k in range(0, len(nums), CHUNK):  # O(n / 100 * network)
        part = nums[k:k + CHUNK]  # O(100)
        body = " ".join(f"i{n}:issue(number:{n}){{state}}" for n in part)  # O(100)
        q = f'query{{repository(owner:"{owner}",name:"{name}"){{{body}}}}}'  # O(100)
        try:  # O(1)
            r = subprocess.run(["gh", "api", "graphql", "-f", "query=" + q], capture_output=True, text=True, timeout=60, cwd=root)  # O(network)
        except subprocess.TimeoutExpired:  # O(1)
            why.append("gh timed out")  # O(1)
            continue  # O(1)
        except OSError as e:  # O(1)
            why.append(f"gh not run: {e.strerror or e.__class__.__name__}")  # O(1)
            continue  # O(1)
        try:  # O(1)
            repo_d = json.loads(r.stdout)["data"]["repository"]  # O(size)
        except (ValueError, KeyError, TypeError):  # O(1)
            why.append(f"gh exit {r.returncode}" if r.returncode else "unreadable reply")  # O(1)
            continue  # O(1)
        if not isinstance(repo_d, dict):  # O(1)
            why.append(f"gh exit {r.returncode}" if r.returncode else "unreadable reply")  # O(1)
            continue  # O(1)
        for n in part:  # O(100)
            a = repo_d.get(f"i{n}")  # O(1)
            if isinstance(a, dict) and a.get("state") in ("CLOSED", "MERGED"):  # O(1)
                closed.add(n)  # O(1)
    if why and failed is not None:  # O(1)
        failed.append(f"GitHub issue states not read ({why[0]})")  # O(1)
    return closed  # O(n)


def _jira_done(keys: list[str], failed: list[str] | None = None) -> set[str]:
    """Keys whose status category is done, from one search; a failed search reports none and, with `failed`, adds one reason text."""
    import backlog  # O(1)
    jql = "key in (" + ", ".join(keys) + ") AND statusCategory = Done"  # O(keys)
    try:  # O(1)
        res = backlog._acli(["jira", "workitem", "search", "--jql", jql, "--fields", "key", "--paginate", "--json"])  # O(network)
    except RuntimeError as e:  # O(1)
        if failed is not None:  # O(1)
            failed.append(f"Jira issue states not read ({str(e)[:80]})")  # O(1)
        return set()  # O(1)
    if not isinstance(res, list):  # O(1)
        if failed is not None:  # O(1)
            failed.append("Jira issue states not read (acli returned no list)")  # O(1)
        return set()  # O(1)
    return {it["key"] for it in res if isinstance(it, dict) and it.get("key") in keys}  # O(res)


def open_now(repo: str, issues: list[Any], root: Path, failed: list[str] | None = None) -> list[Any]:
    """The issues still open, in input order. Anything unreadable, malformed or unknown stays in the list; with `failed`, each failed read adds one reason text."""
    import backlog  # O(1)
    nums = [i for i in issues if _num(i)]  # O(n)
    keys = [i for i in issues if isinstance(i, str) and backlog.KEY_RE.fullmatch(i)]  # O(n)
    ok = isinstance(repo, str) and REPO_RE.fullmatch(repo) is not None  # O(1)
    if nums and not ok and failed is not None:  # O(1)
        failed.append("GitHub issue states not read (no owner/repo for this backlog)")  # O(1)
    closed = _gh_closed(repo, nums, root, failed) if nums and ok else set()  # O(n * network)
    done = _jira_done(keys, failed) if keys else set()  # O(network)
    return [i for i in issues if not ((_num(i) and i in closed) or (isinstance(i, str) and i in done))]  # O(n)


def jira_by_key(keys: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """(issues read, keys not read) for Jira keys, each through `acli jira workitem view`; a failed or mismatching view leaves the key unread."""
    import backlog  # O(1)
    found: list[Any] = []  # O(1)
    unread: list[Any] = []  # O(1)
    for k in keys:  # O(keys * network)
        item = None  # O(1)
        if isinstance(k, str) and backlog.KEY_RE.fullmatch(k):  # O(1)
            try:  # O(1)
                res = backlog._acli(["jira", "workitem", "view", k, "--fields", "key,summary,description", "--json"])  # O(network)
            except RuntimeError:  # O(1)
                res = None  # O(1)
            for c in res if isinstance(res, list) else [res]:  # O(res)
                if isinstance(c, dict) and (c.get("key") == k or ("key" not in c and isinstance(c.get("fields"), dict))):  # O(1)
                    item = c  # O(1)
                    break  # O(1)
        if item is None:  # O(1)
            unread.append(k)  # O(1)
            continue  # O(1)
        f = item.get("fields") if isinstance(item.get("fields"), dict) else {}  # O(1)
        found.append({"number": k, "title": str(f.get("summary") or ""), "body": backlog._body(backlog.adf_text(f.get("description")))})  # O(body)
    return found, unread  # O(keys)
