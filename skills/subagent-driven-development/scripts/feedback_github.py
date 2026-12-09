#!/usr/bin/env python3
"""File one feedback entry on GitHub (#1646): comment on the open issue that matches it, else open a new issue.

Order: privacy check (title and body against this machine's project and host names and `feedback-allow`; a hit holds
the entry unless the repository is PRIVATE or INTERNAL), then `gh issue list`, then `gh issue comment` or `gh issue
create`. A gh failure leaves the entry pending. `SUPERLITE_FEEDBACK_FILING=off` makes no gh call at all.
"""
# Complexity notation:
#   w = width of the text, n = names (projects and hosts), t = open issues, l = lines
from __future__ import annotations  # O(1)

import os  # O(1)
import re  # O(1)
import subprocess  # O(1)
import sys  # O(1)
from dataclasses import dataclass  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)

TITLE_MAX = 80  # O(1)


@dataclass(frozen=True)
class Filing:  # O(1)
    status: str  # commented | filed | held | pending
    url: str = ""
    why: str = ""


def issue_title(text: str, prefix: str = "") -> str:  # O(w)
    """The first sentence of the first line, cut at a word to 80 characters with the prefix."""
    first = (text.strip().splitlines() or [""])[0]  # O(w)
    sentence: str = re.split(r"(?<=[.!?])\s", first, maxsplit=1)[0].rstrip(".!? ")  # O(w)
    lead = f"{prefix}: " if prefix else ""  # O(1)
    room = TITLE_MAX - len(lead)  # O(1)
    if len(sentence) > room:  # O(1)
        cut = sentence[:room + 1]  # O(1)
        sentence = (cut.rsplit(" ", 1)[0] if " " in cut else cut[:room]).rstrip()  # O(w)
    return lead + sentence  # O(1)


def issue_body(entry: dict[str, Any]) -> str:  # O(w)
    """The text, a `Kind: K · version V · harness H` line, and `Feedback ids: <id>` last."""
    meta = f"Kind: {entry.get('kind', '')} · version {entry.get('version', '')} · harness {entry.get('harness', '')}"  # O(1)
    return f"{str(entry.get('text', '')).strip()}\n\n{meta}\n\nFeedback ids: {entry.get('id', '')}\n"  # O(w)


def local_names(repo: str) -> list[str]:  # O(e*w + n log n)
    """Project and host names of this machine's inbox (no ssh); the repo's own owner and name excluded."""
    import feedback_privacy  # lazy: it imports feedback | O(1)
    projects, hosts = feedback_privacy.private_names(repo, hosts=False)  # O(e*w + n log n)
    return projects + hosts  # O(n)


def _gh(args: list[str], stdin: str = "", timeout: int = 60) -> tuple[bool, str]:  # O(w) + spawn
    """(ok, stdout or the last stderr line)."""
    try:  # O(1)
        r = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True, encoding="utf-8",  # O(w) + spawn
                           errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:  # O(1)
        return False, str(e)  # O(1)
    if r.returncode == 0:  # O(1)
        return True, r.stdout  # O(1)
    return False, (r.stderr.strip().splitlines() or [f"gh exit {r.returncode}"])[-1]  # O(len stderr)


def _list(repo: str, state: str, extra: list[str], limit: str = "300", fields: str = "number,title,url,body,comments") -> tuple[list[dict[str, Any]] | None, str]:  # O(t*w) + spawn
    """(issues with body and comments, "") or (None, why) from one `gh issue list` call."""
    import json  # O(1)
    ok, out = _gh(["issue", "list", "--repo", repo, "--state", state, "--json", fields,  # O(1) + spawn
                   "--limit", limit, *extra], timeout=30)
    if not ok:  # O(1)
        return None, out  # O(1)
    try:  # O(1)
        issues = json.loads(out or "[]")  # O(t*w)
    except ValueError:  # O(1)
        return None, "gh issue list gave no JSON"  # O(1)
    return (issues, "") if isinstance(issues, list) else (None, "gh issue list gave no JSON")  # O(1)


def _comment_bodies(repo: str, number: object) -> tuple[list[str] | None, str]:  # O(w) + spawn
    """(every comment body of issue `number`, "") from `gh api --paginate`, or (None, why)."""
    import json  # O(1)
    ok, out = _gh(["api", "--paginate", f"repos/{repo}/issues/{number}/comments", "--jq", ".[].body | @json"], timeout=60)  # every page, bodies only | O(w) + spawn
    if not ok:  # O(1)
        return None, out  # O(1)
    try:  # O(1)
        return [str(json.loads(ln)) for ln in out.splitlines() if ln.strip()], ""  # O(w)
    except ValueError:  # O(1)
        return None, "gh api gave no JSON"  # O(1)


def file_entry(entry: dict[str, Any], repo: str, prefix: str = "", retry: bool = False) -> Filing:  # O(w*n + t*w) + gh processes
    """`retry=True` also looks for the entry id in issues closed within 30 days (a lost response after an earlier post).
    Before a comment goes to issue N, the filing state records `posting` N for the entry (the caller holds the filing lock); a later run
    that finds it reads issue N's comments in full for the entry id before anything is posted (found: commented; a failed read: pending)."""
    import datetime  # O(1)
    import feedback  # lazy | O(1)
    import feedback_privacy  # lazy | O(1)
    if os.environ.get("SUPERLITE_FEEDBACK_FILING", "").strip().lower() == "off":  # O(1)
        return Filing("pending", why="filing off (SUPERLITE_FEEDBACK_FILING=off)")  # O(1)
    entry = {**entry, "text": feedback.ENV_SECRET.sub(r"\1<secret>", str(entry.get("text", "")))}  # secret variables never leave | O(w)
    title, body = issue_title(entry["text"], prefix), issue_body(entry)  # O(w)
    names = local_names(repo)  # O(e*w)
    lines, refused, vis = feedback_privacy.gate(repo, title, body, names, (), feedback_privacy.allowed(None))  # O(w*n) + spawn
    if refused and not vis:  # gh could not tell: a private target may still file once it can, so held (final) is wrong | O(1)
        return Filing("pending", why=f"visibility of {repo} unknown")  # O(1)
    if refused:  # O(1)
        return Filing("held", why=f"{len(lines)} private hits for public or unknown-visibility {repo}; nothing filed")  # O(1)
    posting = feedback.posting_issue(str(entry.get("id", "")))  # an earlier run began a comment on this issue; its result is unknown | O(x)
    if posting is not None:  # that comment may have landed with its response lost | O(1)
        bodies, why = _comment_bodies(repo, posting)  # O(w) + spawn
        if bodies is None:  # O(1)
            return Filing("pending", why=why)  # O(1)
        if str(entry.get("id", "")) and any(f"Feedback ids: {entry.get('id', '')}" in b for b in bodies):  # O(w)
            return Filing("commented", f"https://github.com/{repo}/issues/{posting}")  # O(1)
    issues, why = _list(repo, "open", [], fields="number,title,url,body,comments" if retry else "number,title,url")  # the id is on GitHub only after a retry | O(t*w) + spawn
    if issues is None:  # O(1)
        return Filing("pending", why=why)  # O(1)
    seen = list(issues)  # O(t)
    if retry:  # O(1)
        since = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()  # O(1)
        closed, why = _list(repo, "closed", ["--search", f"closed:>={since}"])  # O(t*w) + spawn
        if closed is None:  # O(1)
            return Filing("pending", why=why)  # O(1)
        seen += closed  # O(t)
        found, why = _list(repo, "all", ["--search", str(entry.get("id", ""))], "20")  # any age or state | O(t*w) + spawn
        if found is None:  # O(1)
            return Filing("pending", why=why)  # O(1)
        eid0 = str(entry.get("id", ""))  # O(1)
        if eid0 and not any(eid0 in feedback.filed([{"id": eid0}], [i]) for i in seen + found):  # the list caps comments at 100 | O(t*w)
            import json  # O(1)
            for iss in found:  # O(t) iterations
                ok, out = _gh(["api", "--paginate", f"repos/{repo}/issues/{iss.get('number')}/comments", "--jq", ".[].body | @json"], timeout=60)  # every page, bodies only | O(w) + spawn
                if not ok:  # a failed page keeps the entry pending, nothing written | O(1)
                    return Filing("pending", why=out)  # O(1)
                try:  # O(1)
                    iss["comments"] = [{"body": json.loads(ln)} for ln in out.splitlines() if ln.strip()]  # O(w)
                except ValueError:  # O(1)
                    return Filing("pending", why="gh api gave no JSON")  # O(1)
        seen += found  # O(t)
    eid = str(entry.get("id", ""))  # O(1)
    if eid:  # O(1)
        for iss in seen:  # O(t) iterations
            if eid in feedback.filed([{"id": eid}], [iss]):  # O(w)
                return Filing("filed", str(iss.get("url", "")), why="already on GitHub")  # O(1)
    lead = f"{prefix}: " if prefix else ""  # the prefix is one word every issue of this target shares | O(1)
    bare = [{**i, "title": str(i.get("title", ""))[len(lead):] if lead and str(i.get("title", "")).startswith(lead) else i.get("title", "")} for i in issues]  # O(t)
    hit = feedback.match_issue(feedback.tokens(issue_title(entry["text"])), bare)  # O(t*w)
    if not hit:  # O(1)
        full = feedback.tokens(entry["text"])  # O(w)
        hit = next((issues[k] for k, i in enumerate(bare) if len(feedback.tokens(str(i.get("title", "")))) >= 3 and feedback.tokens(str(i.get("title", ""))) <= full), None)  # a fallback needs a 3-word title fully inside the text | O(t*w)
    if hit:  # O(1)
        feedback.record_posting(str(entry.get("id", "")), repo, prefix, int(hit["number"]))  # the filing state names the issue before the post | O(x)
        ok, out = _gh(["issue", "comment", str(hit["number"]), "--repo", repo, "--body-file", "-"], body)  # O(w) + spawn
        return Filing("commented", str(hit.get("url", ""))) if ok else Filing("pending", why=out)  # O(1)
    ok, out = _gh(["issue", "create", "--repo", repo, "--title", title, "--body-file", "-"], body)  # O(w) + spawn
    if not ok:  # O(1)
        return Filing("pending", why=out)  # O(1)
    return Filing("filed", (out.strip().splitlines() or [""])[-1])  # O(1)
