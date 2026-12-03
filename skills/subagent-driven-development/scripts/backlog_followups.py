"""sl backlog followups (#1411): one issue draft per open follow-up of the round, private text refused (#1388 lint),
printed by default; --file files each clean draft through gh and marks it filed. backlog imports this module lazily."""
# Complexity notation: i = owed items, b = batches, w = width of a text, n = private names
from __future__ import annotations  # O(1)
import argparse  # O(1)
import os  # O(1)
import re  # O(1)
import subprocess  # O(1)
import sys  # O(1)
from typing import Any  # O(1)

import backlog  # O(1)
import backlog_state as bs  # O(1)
import feedback_privacy as fp  # O(1)

OTHER_RE = re.compile(r"(?i)^\s*other repository\s+([^:\s][^:]*?)\s*:")  # O(1) the prefix leads write
ISSUE_RE = re.compile(r"/issues/(\d+)")  # O(1)


def title_of(text: str, limit: int = 80) -> str:
    """The first sentence without its period, cut at a word with `...` when longer than limit."""
    title: str = re.split(r"(?<=[.!?])\s", " ".join(text.split()), maxsplit=1)[0].rstrip(".")  # O(w)
    if len(title) <= limit:  # O(1)
        return title  # O(1)
    cut = title[:limit - 2]  # one over the room for "...", so a word ending exactly there stays | O(limit)
    short: str = cut[:cut.rfind(" ") if " " in cut else limit - 3].rstrip() + "..."  # O(limit)
    return short  # O(1)


def other_repository(text: str) -> str | None:
    m = OTHER_RE.match(text)  # O(w)
    name: str | None = m.group(1) if m else None  # O(1)
    return name  # O(1)


def other_slug(text: str, repo: str) -> str:
    """text with a bare other-repository name prefixed by repo's owner (#1386); for printed lines only."""
    m, (owner, slash, _) = OTHER_RE.match(text), repo.partition("/")  # O(w)
    if not m or not slash or not re.fullmatch(r"[\w.-]+", m.group(1)) or text.startswith("//", m.end()):  # O(w) a URL or phrase stays
        return text  # O(1)
    return f"{text[:m.start(1)]}{owner}/{text[m.start(1):]}"  # O(w)


def draft(item: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """{"id", "title", "body"} of one follow-up; the footer names the batch, PR and version."""
    pr, version = str(b.get("pr") or "").lstrip("#"), b.get("version")  # O(1)
    ship = ", ".join(p for p in (f"PR #{pr}" if pr else "", f"version {version}" if version else "") if p)  # O(1)
    foot = f"Follow-up from superlite batch {item['batch']}" + (f" ({ship})" if ship else "") + f", owed item {item['id']}."  # O(1)
    return {"id": item["id"], "title": title_of(item["text"]), "body": f"{item['text']}\n\n{foot}"}  # O(w)


def create_issue(repo: str, title: str, body: str) -> str:
    """The last line `gh issue create` prints (the issue URL), or RuntimeError."""
    cmd = ["gh", "issue", "create", "--repo", repo, "--title", title, "--body-file", "-"]  # O(1)
    try:  # O(1)
        r = subprocess.run(cmd, input=body, capture_output=True, text=True, encoding="utf-8", errors="replace",  # O(w) + spawn
                           timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:  # O(1)
        raise RuntimeError(f"gh issue create failed: {e}") from e  # O(1)
    if r.returncode:  # O(1)
        err = (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1]  # O(len stderr)
        raise RuntimeError(f"gh issue create failed: {err}")  # O(1)
    return (r.stdout.strip().splitlines() or [""])[-1].strip()  # O(len stdout)


def cmd_followups(a: argparse.Namespace) -> int:
    """Exit 1 when an issue failed to file or be marked, else 2 when a draft was refused, else 0."""
    path = bs.path(backlog._root())  # O(1)
    data = bs.load(path)  # O(size)
    repo = data.get("repo") or ""  # O(1)
    if a.file:  # O(1)
        no = ("sl backlog followups --file runs only in the main session" if os.environ.get("SUPERLITE_FLEET_WORKER")  # O(1)
              else "followups --file files GitHub issues; this backlog reads Jira: file each draft there, then sl backlog owed --filed ID=KEY"  # O(1)
              if (data.get("source") or {}).get("tracker") == "jira"  # O(1)
              else "" if repo else "no repository in backlog.json; run sl backlog plan first")  # O(1)
        if no:  # O(1)
            print(f"refused: {no}")  # O(1)
            return 2  # O(1)
    items = [i for i in backlog.owed_items(data) if i["kind"] == "follow-up" and not i["filed"] and "dropped" not in i]  # O(i)
    if not items:  # O(1)
        print("followups: none open in this round")  # O(1)
        return 0  # O(1)
    names, hosts = fp.private_names(repo or None)  # read once for all drafts | spawns
    for host in fp.NOT_READ:  # O(hosts)
        print(f"followups: warning: inbox of {host} not read, its names were not checked", file=sys.stderr)  # O(1)
    allow = fp.allowed(a.allow)  # O(n)
    done = refused = left = failed = 0  # O(1)
    for item in items:  # O(i)
        iid, other = item["id"], other_repository(item["text"])  # O(w)
        if other:  # O(1)
            owned = other_slug(item["text"], repo) != item["text"]  # O(w) on the full text: a URL shows after the colon
            named = f"{repo.partition('/')[0]}/{other}" if owned else other  # O(w)
            print(f"{iid} left out: other repository {named}; the user files it there, then sl backlog owed --drop {iid} --reason TEXT")  # O(1)
            left += 1  # O(1)
            continue  # O(1)
        hits = fp.private_hits(item["text"], names, hosts, allow)  # O(w*n)
        if hits:  # O(1)
            found = ", ".join(f'{kind} "{text}"' for _, kind, text in hits)  # O(hits)
            print(f"{iid} refused: {found}; file it by hand without them, then sl backlog owed --filed {iid}=KEY, "  # O(1)
                  "or pass --allow TEXT for a false hit")
            refused += 1  # O(1)
            continue  # O(1)
        d = draft(item, bs.batch(data, item["batch"]))  # O(b + w)
        if not a.file:  # O(1)
            print(f"--- {iid} draft\ntitle: {d['title']}\nbody:\n{d['body']}")  # O(w)
            done += 1  # O(1)
            continue  # O(1)
        try:  # O(1)
            url = create_issue(repo, d["title"], d["body"])  # O(w) + spawn
        except RuntimeError as e:  # O(1)
            print(f"{iid} not filed: {e}")  # O(1)
            failed += 1  # O(1)
            continue  # O(1)
        m = ISSUE_RE.search(url)  # O(len)
        if not m:  # O(1)
            print(f"{iid} filed: {url}; not marked (no issue number in gh's output)")  # O(1)
            failed += 1  # O(1)
            continue  # O(1)
        msg = {}  # O(1)
        mark = f"{iid}=#{m.group(1)}"  # O(1)
        try:  # O(1)
            bs.update(path, lambda cur: msg.update(text=backlog._mark_filed(bs, cur, [mark])))  # marked at once: a later failure keeps it | O(size)
        except (ValueError, OSError, TimeoutError) as e:  # O(1)
            print(f"{iid} filed: {url}; not marked: {e}")  # O(1)
            failed += 1  # O(1)
            continue  # O(1)
        print(f"{msg['text']} ({url})")  # O(1)
        done += 1  # O(1)
    if a.file:  # O(1)
        print(f"followups: {done} filed, {refused} refused, {left} left out, {failed} failed")  # O(1)
    else:  # O(1)
        print(f"followups: {done} drafted, {refused} refused, {left} left out; nothing filed "  # O(1)
              "(sl backlog followups --file files the clean drafts and marks each filed)")
    return 1 if failed else 2 if refused else 0  # O(1)
