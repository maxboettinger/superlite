#!/usr/bin/env python3
"""Pure intake helpers for the backlog plan step: shipped issues, files an issue names, blocked-reason check (the `Pinned:` brief line is backlog_brief.pinned_line, #622)."""
from __future__ import annotations
import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import backlog_checks as bc
import backlog_in_progress as bip

TRAIL_RE = re.compile(r"\s*\(#(\d+)\)\s*$")
GH_RE = re.compile(r"(?<![\w#&])#([1-9][0-9]*)(?![\w])")
JIRA_RE = re.compile(r"(?<![A-Za-z0-9_-])([A-Z][A-Z0-9_]*-[1-9][0-9]*)(?![A-Za-z0-9_-])")
FILE_RE = re.compile(r"[A-Za-z0-9_.][A-Za-z0-9_./-]*")
BLOCK_RE = re.compile(r"\b(needs?|needed|blocked|blocks|waits?|waiting|after|depends?|dependency|requires?|required|first|until|prerequisite|missing)\b", re.I)
VER_RE = re.compile(r"(?<![\w.])(\d+\.\d+(?:\.\d+)?)(?![\w])")
COMMIT_RE = re.compile(r"\b[0-9a-fA-F]{7,40}\b")
REF_RE = re.compile(r"#\d+|\b[A-Z][A-Z0-9_]*-[1-9][0-9]*\b|\bB\d+\b")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
COMMENTS_MAX = 3
COMMENT_LIMIT = 2000
CHUNK = 50
TRUSTED = ("OWNER", "MEMBER", "COLLABORATOR")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _clean(s: object) -> str:
    return " ".join(CTRL_RE.sub(" ", str(s)).split())


def _ref(n: object) -> str:
    return f"#{n}" if isinstance(n, int) else _clean(n)


def _plain(n: object) -> str:
    return str(n) if isinstance(n, int) else _clean(n)


def merged_refs(lines: list[str], jira: bool) -> dict[Any, str]:
    """{issue: "PR #N" | "commit <sha>"} from `<sha>\\t<subject>` lines; the first subject naming an issue wins."""
    out: dict[Any, Any] = {}
    for line in lines:
        sha, tab, subj = line.partition("\t")
        if not tab or subj.startswith("Merge pull request #"):
            continue
        m = TRAIL_RE.search(subj)
        what = f"PR #{m.group(1)}" if m else f"commit {sha.strip()}"
        body = subj[:m.start()] if m else subj
        refs: list[Any] = [int(x) for x in GH_RE.findall(body)]
        if jira:
            refs += JIRA_RE.findall(body)
        for r in refs:
            out.setdefault(r, what)
    return out


def not_own(hits: list[dict[str, Any]], batches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The hits that no batch of this backlog owns: its branch or worktree is not one of the batches'."""
    own_br = {b["branch"] for b in batches if isinstance(b.get("branch"), str) and b["branch"]}
    own_wt = {os.path.realpath(b["worktree"]) for b in batches if isinstance(b.get("worktree"), str) and b["worktree"]}
    return [h for h in hits if not (
        (h.get("kind") == "branch" and h.get("name") in own_br)
        or (h.get("kind") == "worktree" and (os.path.realpath(h.get("name", "")) in own_wt or h.get("branch") in own_br)))]


def split_shipped(trusted: list[dict[str, Any]], batches: list[dict[str, Any]], merged: dict[Any, str], pin: list[Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """(kept, dropped, lines): trusted issues that are not shipped or are pinned (#1298), the shipped and merged-subject ones dropped, and one line per decision."""
    shipped: dict[Any, Any] = {}
    for b in batches:
        if b.get("state") == "shipped":
            for n in b.get("issues") or []:
                shipped.setdefault(n, b)
    kept, dropped, lines = [], [], []
    for raw in trusted:
        busy = not_own(raw.get("busy") or [], batches)
        it = {k: v for k, v in raw.items() if k != "busy"}
        n = it["number"]
        r, p = _ref(n), _plain(n)
        gone = not it.get("reopened") and (n in shipped or n in merged) and n not in pin
        if busy and not gone:
            lab = _clean(bip.label(busy))
            if n not in pin:
                dropped.append({"number": n, "title": _clean(it.get("title", "")), "reason": f"not planned (in progress: {lab})"})
                lines.append(f"in progress: {r} ({lab}): not planned, another session builds it; sl backlog plan --issues {p} --add plans it anyway")
                continue
            lines.append(f"in progress?: {r} ({lab}): planned anyway (pinned); sl backlog skip {p} drops it")
        if it.get("reopened") and (n in shipped or n in merged):
            kept.append(it)
            if n in shipped:
                b = shipped[n]
                pr = f" (PR #{_clean(b['pr'])})" if b.get("pr") else ""
                lines.append(f"reopened: {r} was shipped in {_clean(b.get('id'))}{pr}: planned again")
            else:
                lines.append(f"reopened: {r} named by merged {merged[n]}: planned again")
        elif it.get("reopened"):
            kept.append(it)
        elif n in shipped and n in pin:
            b = shipped[n]
            pr = f" (PR #{_clean(b['pr'])})" if b.get("pr") else ""
            kept.append(it)
            lines.append(f"already shipped?: {r} in {_clean(b.get('id'))}{pr}: planned anyway (pinned); sl backlog skip {p} drops it")
        elif n in shipped:
            b = shipped[n]
            pr = f" (PR #{_clean(b['pr'])})" if b.get("pr") else ""
            lines.append(f"already shipped: {r} in {_clean(b.get('id'))}{pr}: not planned again")
        elif n in merged and n in pin:
            kept.append(it)
            lines.append(f"already shipped?: {r} named by merged {merged[n]}: planned anyway (pinned); sl backlog skip {p} drops it")
        elif n in merged:
            dropped.append({"number": n, "title": _clean(it.get("title", "")), "reason": f"not planned (shipped: {merged[n]})"})
            lines.append(f"already shipped: {r} named by merged {merged[n]}: not planned; close it, or sl backlog skip {p} keeps it out")
        else:
            kept.append(it)
    return kept, dropped, lines


def _cut(body: object) -> str:
    b = str(body or "")
    return b[:COMMENT_LIMIT] + "\n[truncated]" if len(b) > COMMENT_LIMIT else b


def _gh_chunk(owner: str, name: str, nums: list[int], public: bool) -> dict[int, tuple[list[dict[str, Any]], bool]]:
    import backlog
    aliases = "".join(f"i{n}:issue(number:{n}){{stateReason comments(last:10){{nodes{{authorAssociation author{{login}} body}}}}}}" for n in nums)
    q = f'query{{repository(owner:"{owner}",name:"{name}"){{{aliases}}}}}'
    res = backlog._gh(["api", "graphql", "-f", "query=" + q])
    repo = ((res if isinstance(res, dict) else {}).get("data") or {}).get("repository") or {}
    out = {}
    for n in nums:
        node = repo.get(f"i{n}") or {}
        nodes = ((node.get("comments") or {}).get("nodes")) or []
        keep = [c for c in nodes if c and (not public or c.get("authorAssociation") in TRUSTED)]
        cs = [{"author": (c.get("author") or {}).get("login") or "ghost", "body": _cut(c.get("body"))} for c in keep[-COMMENTS_MAX:]]
        out[n] = (cs, node.get("stateReason") == "REOPENED")
    return out


def with_comments(trusted: list[dict[str, Any]], repo: str, public: bool, jira: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    """(items, lines): `_with_comments` plus `busy` (the hits of an issue another session builds, #813) on each such issue; the hits lines follow the comment lines."""
    out, lines = _with_comments(trusted, repo, public, jira)
    if not out:
        return out, lines
    import backlog
    root = Path(".")
    if os.environ.get(bip.LIVE_ENV) != "0":
        try:
            root = backlog._root()
        except RuntimeError:
            return out, lines + ["in progress: worktrees and branches not read (not in a git repository)"]
    found, more = bip.hits(out, jira, root)
    return [{**it, "busy": found[it["number"]]} if it["number"] in found else it for it in out], lines + more


def _with_comments(trusted: list[dict[str, Any]], repo: str, public: bool, jira: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    """(items, lines): each trusted issue plus its latest comments (oldest first) and reopened=True when GitHub reports a reopen; lines name every read that failed."""
    if not trusted:
        return [], []
    import backlog
    lines: list[str] = []
    if jira:
        out = []
        for it in trusted:
            key = it["number"]
            try:
                res = backlog._acli(["jira", "workitem", "comment", "list", "--key", str(key), "--json", "--limit", str(COMMENTS_MAX), "--order", "-created"])
                cs = []
                for c in reversed((res if isinstance(res, dict) else {}).get("comments") or []):
                    body = c.get("body")
                    body = backlog.adf_text(body) if isinstance(body, dict) else body
                    a = c.get("author")
                    a = (a.get("displayName") or a.get("name")) if isinstance(a, dict) else a
                    cs.append({"author": _clean(a or "ghost"), "body": _cut(body)})
                out.append({**it, "comments": cs[-COMMENTS_MAX:]})
            except RuntimeError as e:
                out.append({**it, "comments": []})
                lines.append(f"comments: not read for {_clean(key)} ({_clean(e)[:120]})")
        return out, lines
    if not REPO_RE.match(repo or ""):
        return [{**it, "comments": []} for it in trusted], [f"comments: not read (bad repo name {_clean(repo)}); triage sees the issue bodies only"]
    owner, name = repo.split("/", 1)
    got: dict[Any, Any] = {}
    for i in range(0, len(trusted), CHUNK):
        part = trusted[i:i + CHUNK]
        try:
            got.update(_gh_chunk(owner, name, [it["number"] for it in part], public))
        except RuntimeError as e:
            lines.append(f"comments: not read ({_clean(e)[:120]}); triage sees the issue bodies only")
    out = []
    for it in trusted:
        cs, reopened = got.get(it["number"], ([], False))
        out.append({**it, "comments": cs, **({"reopened": True} if reopened else {})})
    return out, lines


def named_files(body: str, tracked: list[str]) -> list[str]:
    """Tracked files an issue body names by path or unique basename; sorted, unique."""
    by_base: dict[Any, Any] = defaultdict(list)
    for t in tracked:
        by_base[t.rsplit("/", 1)[-1]].append(t)
    tset, out = set(tracked), set()
    for tok in FILE_RE.findall(body):
        if tok.startswith("./"):
            tok = tok[2:]
        tok = tok.rstrip(".,/")
        if not tok or ("." not in tok and "/" not in tok):
            continue
        if tok in tset:
            out.add(tok)
            continue
        cands = [t for t in by_base.get(tok.rsplit("/", 1)[-1], []) if t.endswith("/" + tok)]
        if len(cands) == 1:
            out.add(cands[0])
    return sorted(out)


def _vt(v: str) -> tuple[int, ...]:
    m = re.match(r"\d+(?:\.\d+){0,2}", str(v).lstrip("vV"))
    p = [int(x) for x in m.group(0).split(".")] if m else []
    return tuple(p + [0] * (3 - len(p)))


def blocked_lines(prop: dict[str, Any], pin: list[Any], version: str | None) -> list[str]:
    """One check line per pinned issue left out as blocked without naming a missing thing, or naming a version already reached."""
    reasons = bc.left_out_reasons(prop, set(pin))
    version = _clean(version) if version else None
    if version and not re.match(r"[vV]?\d", version):
        version = None
    out = []
    for n in pin:
        r = reasons.get(n)
        if r is None or not BLOCK_RE.search(r):
            continue
        vers = VER_RE.findall(r)
        other = [c for c in COMMIT_RE.findall(r) if re.search(r"\d", c) and re.search(r"[a-fA-F]", c)] + REF_RE.findall(r)
        ref, p = _ref(n), _plain(n)
        tail = f"sl backlog plan --issues {p} --add plans it again"
        if not vers and not other:
            out.append(f'check: {ref} left out as "{r}" without naming the missing commit or version; {tail}')
        elif version and any(_vt(v) <= _vt(version) for v in vers):
            out.append(f'check: {ref} left out as "{r}" but the repository is at {version}; {tail}')
    return out
