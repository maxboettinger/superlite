#!/usr/bin/env python3
"""File one feedback entry on GitHub (#1646): comment on the open issue that matches it, else open a new issue.

Order: privacy check (title and body against this machine's project and host names and `feedback-allow`; a hit holds
the entry unless the repository is PRIVATE or INTERNAL), then `gh issue list`, then `gh issue comment` or `gh issue
create`. A gh failure leaves the entry pending. `SUPERLITE_FEEDBACK_FILING=off` makes no gh call at all.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

TITLE_MAX = 80


@dataclass(frozen=True)
class Filing:
    status: str  # commented | filed | held | pending
    url: str = ""
    why: str = ""


def issue_title(text: str, prefix: str = "") -> str:
    """The first sentence of the first line, cut at a word to 80 characters with the prefix."""
    first = (text.strip().splitlines() or [""])[0]
    sentence: str = re.split(r"(?<=[.!?])\s", first, maxsplit=1)[0].rstrip(".!? ")
    lead = f"{prefix}: " if prefix else ""
    room = TITLE_MAX - len(lead)
    if len(sentence) > room:
        cut = sentence[:room + 1]
        sentence = (cut.rsplit(" ", 1)[0] if " " in cut else cut[:room]).rstrip()
    return lead + sentence


def issue_body(entry: dict[str, Any]) -> str:
    """The text, a `Kind: K · version V · harness H` line, and `Feedback ids: <id>` last."""
    meta = f"Kind: {entry.get('kind', '')} · version {entry.get('version', '')} · harness {entry.get('harness', '')}"
    return f"{str(entry.get('text', '')).strip()}\n\n{meta}\n\nFeedback ids: {entry.get('id', '')}\n"


def local_names(repo: str) -> list[str]:
    """Project and host names of this machine's inbox (no ssh); the repo's own owner and name excluded."""
    import feedback_privacy  # lazy: it imports feedback
    projects, hosts = feedback_privacy.private_names(repo, hosts=False)
    return projects + hosts


def _gh(args: list[str], stdin: str = "", timeout: int = 60) -> tuple[bool, str]:
    """(ok, stdout or the last stderr line)."""
    try:
        r = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    if r.returncode == 0:
        return True, r.stdout
    return False, (r.stderr.strip().splitlines() or [f"gh exit {r.returncode}"])[-1]


def _list(repo: str, state: str, extra: list[str], limit: str = "300", fields: str = "number,title,url,body,comments") -> tuple[list[dict[str, Any]] | None, str]:
    """(issues with body and comments, "") or (None, why) from one `gh issue list` call."""
    import json
    ok, out = _gh(["issue", "list", "--repo", repo, "--state", state, "--json", fields,
                   "--limit", limit, *extra], timeout=30)
    if not ok:
        return None, out
    try:
        issues = json.loads(out or "[]")
    except ValueError:
        return None, "gh issue list gave no JSON"
    return (issues, "") if isinstance(issues, list) else (None, "gh issue list gave no JSON")


def _comment_bodies(repo: str, number: object) -> tuple[list[str] | None, str]:
    """(every comment body of issue `number`, "") from `gh api --paginate`, or (None, why)."""
    import json
    ok, out = _gh(["api", "--paginate", f"repos/{repo}/issues/{number}/comments", "--jq", ".[].body | @json"], timeout=60)  # every page, bodies only
    if not ok:
        return None, out
    try:
        return [str(json.loads(ln)) for ln in out.splitlines() if ln.strip()], ""
    except ValueError:
        return None, "gh api gave no JSON"


def file_entry(entry: dict[str, Any], repo: str, prefix: str = "", retry: bool = False) -> Filing:
    """`retry=True` also looks for the entry id in issues closed within 30 days (a lost response after an earlier post).
    Before a comment goes to issue N, the filing state records `posting` N for the entry (the caller holds the filing lock); a later run
    that finds it reads issue N's comments in full for the entry id before anything is posted (found: commented; a failed read: pending)."""
    import datetime
    import feedback  # lazy
    import feedback_privacy  # lazy
    if os.environ.get("SUPERLITE_FEEDBACK_FILING", "").strip().lower() == "off":
        return Filing("pending", why="filing off (SUPERLITE_FEEDBACK_FILING=off)")
    entry = {**entry, "text": feedback.ENV_SECRET.sub(r"\1<secret>", str(entry.get("text", "")))}  # secret variables never leave
    title, body = issue_title(entry["text"], prefix), issue_body(entry)
    names = local_names(repo)
    lines, refused, vis = feedback_privacy.gate(repo, title, body, names, (), feedback_privacy.allowed(None))
    if refused and not vis:  # gh could not tell: a private target may still file once it can, so held (final) is wrong
        return Filing("pending", why=f"visibility of {repo} unknown")
    if refused:
        return Filing("held", why=f"{len(lines)} private hits for public or unknown-visibility {repo}; nothing filed")
    posting = feedback.posting_issue(str(entry.get("id", "")))  # an earlier run began a comment on this issue; its result is unknown
    if posting is not None:  # that comment may have landed with its response lost
        bodies, why = _comment_bodies(repo, posting)
        if bodies is None:
            return Filing("pending", why=why)
        if str(entry.get("id", "")) and any(f"Feedback ids: {entry.get('id', '')}" in b for b in bodies):
            return Filing("commented", f"https://github.com/{repo}/issues/{posting}")
    issues, why = _list(repo, "open", [], fields="number,title,url,body,comments" if retry else "number,title,url")  # the id is on GitHub only after a retry
    if issues is None:
        return Filing("pending", why=why)
    seen = list(issues)
    if retry:
        since = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
        closed, why = _list(repo, "closed", ["--search", f"closed:>={since}"])
        if closed is None:
            return Filing("pending", why=why)
        seen += closed
        found, why = _list(repo, "all", ["--search", str(entry.get("id", ""))], "20")  # any age or state
        if found is None:
            return Filing("pending", why=why)
        eid0 = str(entry.get("id", ""))
        if eid0 and not any(eid0 in feedback.filed([{"id": eid0}], [i]) for i in seen + found):  # the list caps comments at 100
            import json
            for iss in found:
                ok, out = _gh(["api", "--paginate", f"repos/{repo}/issues/{iss.get('number')}/comments", "--jq", ".[].body | @json"], timeout=60)  # every page, bodies only
                if not ok:  # a failed page keeps the entry pending, nothing written
                    return Filing("pending", why=out)
                try:
                    iss["comments"] = [{"body": json.loads(ln)} for ln in out.splitlines() if ln.strip()]
                except ValueError:
                    return Filing("pending", why="gh api gave no JSON")
        seen += found
    eid = str(entry.get("id", ""))
    if eid:
        for iss in seen:
            if eid in feedback.filed([{"id": eid}], [iss]):
                return Filing("filed", str(iss.get("url", "")), why="already on GitHub")
    lead = f"{prefix}: " if prefix else ""  # the prefix is one word every issue of this target shares
    bare = [{**i, "title": str(i.get("title", ""))[len(lead):] if lead and str(i.get("title", "")).startswith(lead) else i.get("title", "")} for i in issues]
    hit = feedback.match_issue(feedback.tokens(issue_title(entry["text"])), bare)
    if not hit:
        full = feedback.tokens(entry["text"])
        hit = next((issues[k] for k, i in enumerate(bare) if len(feedback.tokens(str(i.get("title", "")))) >= 3 and feedback.tokens(str(i.get("title", ""))) <= full), None)  # a fallback needs a 3-word title fully inside the text
    if hit:
        feedback.record_posting(str(entry.get("id", "")), repo, prefix, int(hit["number"]))  # the filing state names the issue before the post
        ok, out = _gh(["issue", "comment", str(hit["number"]), "--repo", repo, "--body-file", "-"], body)
        return Filing("commented", str(hit.get("url", ""))) if ok else Filing("pending", why=out)
    ok, out = _gh(["issue", "create", "--repo", repo, "--title", title, "--body-file", "-"], body)
    if not ok:
        return Filing("pending", why=out)
    return Filing("filed", (out.strip().splitlines() or [""])[-1])
