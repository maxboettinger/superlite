"""The feedback inbox's files, hosts and filing state, and what matches an entry to an issue.

The lowest file of the package (store < privacy < github < cli): stdlib and superlite.core only; cli re-exports.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterable, Sequence

from superlite.core import jsonfile
from superlite.core.harness import PLUGIN_ROOT
from superlite.core.state import home  # $SUPERLITE_HOME


SCRUB = [(re.compile(r"[A-Za-z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/)[^\\/\s]+"), "~"),
         (re.compile(r"/(?:Users|home)/[^/\s]+|/root\b"), "~"),
         (re.compile(r"\b(?:gh[pousr]_|github_pat_|glpat-|sk-|xox[abpr]-)[A-Za-z0-9_-]{10,}"), "<secret>"),
         (re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"), "<secret>"),
         (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]+){0,2}"), "<secret>"),
         (re.compile(r"(?i)\b(bearer|token|password|api[_-]?key)([\s:=]+)\S{8,}"), r"\1\2<secret>"),
         (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@"), r"\1<secret>@"),
         (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "<email>")]
ENV_SECRET = re.compile(r"""\b([A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY)[A-Z0-9_]*=)(?!\$)(?:"[^"]*"|'[^']*'|[^\s;|&]+)""")
STOP = {"the", "and", "for", "with", "this", "that", "from", "when", "again", "its", "was", "are", "not", "but",
        "into", "then", "than", "after", "before", "has", "had", "have", "does", "did", "should"}


def read_lines(text: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for ln in text.splitlines():
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if isinstance(e, dict) and all(isinstance(e.get(k), str) and e[k] for k in ("id", "text")):
            out.append(e)
    return out


def local_entries() -> list[dict[str, Any]]:
    f = home() / "feedback.jsonl"
    return read_lines(f.read_text(encoding="utf-8", errors="replace")) if f.is_file() else []


def hosts(given: Iterable[str] | None) -> list[str]:
    if given:
        return list(given)
    f = home() / "feedback-hosts"
    if not f.is_file():
        return []
    lines = (ln.split("#", 1)[0].strip() for ln in f.read_text(encoding="utf-8").splitlines())
    return [ln for ln in lines if ln]


SECTION = "@@sl-feedback "  # a marker line of the one-call remote read: no JSON line starts with it
READ_ERROR = "@@sl-feedback-error "  # a marker line: the file after it exists but `cat` failed
REMOTE_FILES = ("feedback.jsonl", "feedback-triaged.json", "feedback-filing.json")


def remote_fetch(host: str, need: Sequence[str] = REMOTE_FILES[:1]) -> dict[str, str] | None:
    """The inbox and both state files of `host` in one ssh call, {file name: text}; a missing file is "". None (with one
    stderr line naming the host) when the host cannot be read, or when a file of `need` exists and cannot be read.
    Output without a marker line is the inbox alone (a legacy host)."""
    raw = os.environ.get("SUPERLITE_SSH") or "ssh -o BatchMode=yes -o ConnectTimeout=5"
    ssh = [raw] if os.path.isfile(raw) else shlex.split(raw, posix=os.name != "nt")  # a file path may hold spaces
    script = ("for f in " + " ".join(REMOTE_FILES) + f"; do echo '{SECTION}'$f; "
              f"if [ -e .superlite/$f ]; then cat .superlite/$f 2>/dev/null || echo '{READ_ERROR}'$f; fi; echo; done; true")
    try:
        r = subprocess.run(ssh + [host, script], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        print(f"feedback: host {host} unreachable ({e}), skipped", file=sys.stderr)
        return None
    if r.returncode != 0:
        print(f"feedback: host {host} unreachable (exit {r.returncode}), skipped", file=sys.stderr)
        return None
    parts: dict[str, list[str]] = {REMOTE_FILES[0]: []}  # lines before a marker are the inbox
    cur = REMOTE_FILES[0]
    broken: list[str] = []  # files that exist and could not be read
    for ln in r.stdout.splitlines():
        if ln.startswith(READ_ERROR):
            broken.append(ln[len(READ_ERROR):].strip())
        elif ln.startswith(SECTION):
            cur = ln[len(SECTION):].strip()
            parts.setdefault(cur, [])
        else:
            parts[cur].append(ln)
    for name in need:
        if name in broken:
            print(f"feedback: host {host} file {name} unreadable, skipped", file=sys.stderr)
            return None
    return {k: "\n".join(v) for k, v in parts.items()}


def remote_read(host: str) -> list[dict[str, Any]] | None:
    """The entries of `host`'s inbox, or None (with one stderr line) when the host cannot be read."""
    got = remote_fetch(host)
    return None if got is None else read_lines(got.get(REMOTE_FILES[0], ""))


def tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9_]+", text.lower()) if len(t) >= 3 and t not in STOP}


def match_issue(tk: set[str], issues: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The open issue whose title shares at least two words and 60 % of the shorter word set, best first."""
    best, score = None, 0.0
    for iss in issues:
        it = tokens(str(iss.get("title", "")))
        common = len(tk & it)
        s = common / min(len(tk), len(it)) if common >= 2 else 0.0
        if s >= 0.6 and s > score:
            best, score = iss, s
    return best


def filed(entries: list[dict[str, Any]], issues: list[dict[str, Any]]) -> dict[str, Any]:
    """{entry id: issue number} for every entry whose id appears in an issue's body or a comment's body."""
    out = {}
    for iss in issues:
        comments = iss.get("comments")
        cs: list[Any] = comments if isinstance(comments, list) else []
        blob = "\n".join(str(x) for x in [iss.get("body")] + [c.get("body") for c in cs if isinstance(c, dict)] if x)
        toks = set(re.findall(r"[0-9A-Za-z]+", blob))  # whole alphanumeric tokens: no match inside a longer string
        for e in entries:
            if e["id"] not in out and e["id"] in toks:
                out[e["id"]] = iss.get("number")
    return out


def origin_repo(folder: str | Path) -> str | None:
    """OWNER/NAME of the GitHub origin of `folder` (a checkout of superlite first, then the working folder)."""
    try:
        url = subprocess.run(["git", "-C", str(folder), "remote", "get-url", "origin"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?\s*$", url)
    found: str | None = m.group(1) if m else None
    return found


def _repo(a: argparse.Namespace) -> str | None:  # up to two git processes, once per run
    """OWNER/NAME for gh: --repo, else the origin of superlite's checkout, else of the working folder (kept on `a`)."""
    if not a.repo:
        a.repo = origin_repo(PLUGIN_ROOT) or origin_repo(Path.cwd())
    repo: str | None = a.repo
    return repo


def filing_map() -> dict[str, dict[str, Any]]:
    return {k: v for k, v in jsonfile.read_object(home() / "feedback-filing.json").items() if isinstance(v, dict)}


def _write_json(f: Path, data: object) -> None:
    jsonfile.write_atomic(f, json.dumps(data) + "\n")


def posting_issue(eid: str) -> int | None:
    """The issue a comment post for entry `eid` began on with its result unknown (filing state `posting`), else None."""
    state = filing_map().get(eid, {})
    issue = state.get("issue")
    return issue if state.get("status") == "posting" and isinstance(issue, int) else None


def record_posting(eid: str, repo: str, prefix: str, issue: int) -> None:  # the caller holds the filing lock
    side = filing_map()
    side[eid] = {"status": "posting", "issue": issue, "url": "", "why": "", "repo": repo, "target": prefix or "superlite"}
    _write_json(home() / "feedback-filing.json", side)
