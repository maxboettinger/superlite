"""sl backlog followups (#1411): one issue draft per open follow-up of the round, private text refused (#1388 lint),
printed by default; --file files each clean draft through gh and marks it filed. backlog imports this module lazily."""
from __future__ import annotations
import argparse
import os
import re
import subprocess
import sys
from typing import Any

import backlog
import backlog_state as bs
import feedback_privacy as fp

OTHER_RE = re.compile(r"(?i)^\s*other repository\s+([^:\s][^:]*?)\s*:")  # the prefix leads write
ISSUE_RE = re.compile(r"/issues/(\d+)")


def title_of(text: str, limit: int = 80) -> str:
    """The first sentence without its period, cut at a word with `...` when longer than limit."""
    title: str = re.split(r"(?<=[.!?])\s", " ".join(text.split()), maxsplit=1)[0].rstrip(".")
    if len(title) <= limit:
        return title
    cut = title[:limit - 2]  # one over the room for "...", so a word ending exactly there stays
    short: str = cut[:cut.rfind(" ") if " " in cut else limit - 3].rstrip() + "..."
    return short


def other_repository(text: str) -> str | None:
    m = OTHER_RE.match(text)
    name: str | None = m.group(1) if m else None
    return name


def other_slug(text: str, repo: str) -> str:
    """text with a bare other-repository name prefixed by repo's owner (#1386); for printed lines only."""
    m, (owner, slash, _) = OTHER_RE.match(text), repo.partition("/")
    if not m or not slash or not re.fullmatch(r"[\w.-]+", m.group(1)) or text.startswith("//", m.end()):  # a URL or phrase stays
        return text
    return f"{text[:m.start(1)]}{owner}/{text[m.start(1):]}"


def draft(item: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """{"id", "title", "body"} of one follow-up; the footer names the batch, PR and version."""
    pr, version = str(b.get("pr") or "").lstrip("#"), b.get("version")
    ship = ", ".join(p for p in (f"PR #{pr}" if pr else "", f"version {version}" if version else "") if p)
    foot = f"Follow-up from superlite batch {item['batch']}" + (f" ({ship})" if ship else "") + f", owed item {item['id']}."
    return {"id": item["id"], "title": title_of(item["text"]), "body": f"{item['text']}\n\n{foot}"}


def create_issue(repo: str, title: str, body: str) -> str:
    """The last line `gh issue create` prints (the issue URL), or RuntimeError."""
    cmd = ["gh", "issue", "create", "--repo", repo, "--title", title, "--body-file", "-"]
    try:
        r = subprocess.run(cmd, input=body, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"gh issue create failed: {e}") from e
    if r.returncode:
        err = (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1]
        raise RuntimeError(f"gh issue create failed: {err}")
    return (r.stdout.strip().splitlines() or [""])[-1].strip()


def cmd_followups(a: argparse.Namespace) -> int:
    """Exit 1 when an issue failed to file or be marked, else 2 when a draft was refused, else 0."""
    path = bs.path(backlog._root())
    data = bs.load(path)
    repo = data.get("repo") or ""
    if a.file:
        no = ("sl backlog followups --file runs only in the main session" if os.environ.get("SUPERLITE_FLEET_WORKER")
              else "followups --file files GitHub issues; this backlog reads Jira: file each draft there, then sl backlog owed --filed ID=KEY"
              if (data.get("source") or {}).get("tracker") == "jira"
              else "" if repo else "no repository in backlog.json; run sl backlog plan first")
        if no:
            print(f"refused: {no}")
            return 2
    items = [i for i in backlog.owed_items(data) if i["kind"] == "follow-up" and not i["filed"] and "dropped" not in i]
    if not items:
        print("followups: none open in this round")
        return 0
    names, hosts = fp.private_names(repo or None)  # read once for all drafts | spawns
    for host in fp.NOT_READ:
        print(f"followups: warning: inbox of {host} not read, its names were not checked", file=sys.stderr)
    allow = fp.allowed(a.allow)
    done = refused = left = failed = 0
    for item in items:
        iid, other = item["id"], other_repository(item["text"])
        if other:
            owned = other_slug(item["text"], repo) != item["text"]  # on the full text: a URL shows after the colon
            named = f"{repo.partition('/')[0]}/{other}" if owned else other
            print(f"{iid} left out: other repository {named}; the user files it there, then sl backlog owed --drop {iid} --reason TEXT")
            left += 1
            continue
        hits = fp.private_hits(item["text"], names, hosts, allow)
        if hits:
            found = ", ".join(f'{kind} "{text}"' for _, kind, text in hits)
            print(f"{iid} refused: {found}; file it by hand without them, then sl backlog owed --filed {iid}=KEY, "
                  "or pass --allow TEXT for a false hit")
            refused += 1
            continue
        d = draft(item, bs.batch(data, item["batch"]))
        if not a.file:
            print(f"--- {iid} draft\ntitle: {d['title']}\nbody:\n{d['body']}")
            done += 1
            continue
        try:
            url = create_issue(repo, d["title"], d["body"])
        except RuntimeError as e:
            print(f"{iid} not filed: {e}")
            failed += 1
            continue
        m = ISSUE_RE.search(url)
        if not m:
            print(f"{iid} filed: {url}; not marked (no issue number in gh's output)")
            failed += 1
            continue
        msg = {}
        mark = f"{iid}=#{m.group(1)}"
        try:
            bs.update(path, lambda cur: msg.update(text=backlog._mark_filed(bs, cur, [mark])))  # marked at once: a later failure keeps it
        except (ValueError, OSError, TimeoutError) as e:
            print(f"{iid} filed: {url}; not marked: {e}")
            failed += 1
            continue
        print(f"{msg['text']} ({url})")
        done += 1
    if a.file:
        print(f"followups: {done} filed, {refused} refused, {left} left out, {failed} failed")
    else:
        print(f"followups: {done} drafted, {refused} refused, {left} left out; nothing filed "
              "(sl backlog followups --file files the clean drafts and marks each filed)")
    return 1 if failed else 2 if refused else 0
