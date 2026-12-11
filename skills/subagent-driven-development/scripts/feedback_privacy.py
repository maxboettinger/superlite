#!/usr/bin/env python3
"""Privacy check for feedback drafts (#1388): names text a public issue must not hold, and files a draft only when clean.

Private text: home paths, secrets, e-mail addresses, and the names known as private (project and host names of this
machine's inbox and of the `feedback-hosts` inboxes, the `feedback-hosts` names with their short form before the first
dot, and this machine's name; the repository's own owner and name excluded). A host that cannot be read is named.
`feedback-allow` in `$SUPERLITE_HOME` (one text per line, `#` comments) and `--allow TEXT` drop false hits.
`cmd_check` and `cmd_file` back `sl feedback check` and `sl feedback file`; feedback.py imports this module lazily.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import socket
from typing import Iterable, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feedback  # home, local_entries, hosts, remote_read, _repo

MIN_NAME = 3  # a shorter name is no hit: too many false ones
# (kind, pattern); the order is the tie order of two hits at one position (copies of feedback.SCRUB entries 1-5 and 7)
PATTERNS = [("home path", re.compile(r"[A-Za-z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/)[^\\/\s]+")),
            ("home path", re.compile(r"/(?:Users|home)/[^/\s]+|/root\b")),
            ("secret", re.compile(r"\b(?:gh[pousr]_|github_pat_|glpat-|sk-|xox[abpr]-)[A-Za-z0-9_-]{10,}")),
            ("secret", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
            ("secret", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]+){0,2}")),
            ("e-mail", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"))]
RANK = {"home path": 0, "secret": 1, "e-mail": 2, "host": 3, "project": 4}


def private_hits(text: str, names: Sequence[str] = (), hosts: Sequence[str] = (), allow: Sequence[str] = ()) -> list[tuple[int, str, str]]:
    """[(line, kind, text as found)] sorted by line then position; one span once (first kind); short names and allowed texts dropped."""
    skip = {a.lower() for a in allow}
    pats = list(PATTERNS)
    for kind, group in (("host", hosts), ("project", names)):
        for nm in group:
            if len(nm) >= MIN_NAME and nm.lower() not in skip:
                pats.append((kind, re.compile(r"(?<![A-Za-z0-9])" + re.escape(nm) + r"(?![A-Za-z0-9])", re.I)))
    out = []
    for ln, line in enumerate(text.splitlines(), 1):
        found = sorted(((m.start(), RANK[k], -m.end(), k, m.group(0)) for k, rx in pats for m in rx.finditer(line)))  # longer first
        end = 0
        for start, _, neg_stop, kind, hit in found:
            if start >= end and hit.lower() not in skip:
                out.append((ln, kind, hit))
                end = -neg_stop
    return out


NOT_READ: list[str] = []  # the feedback-hosts lines the last private_names call could not read


def private_names(repo: str | None, hosts: bool = True) -> tuple[list[str], list[str]]:
    """(project names, host names) known as private, from this machine and the feedback-hosts inboxes, sorted
    case-insensitively; the repo's owner and name dropped. Hosts that cannot be read are left in NOT_READ."""
    own = {p.lower() for p in (repo or "").split("/") if p}
    entries = feedback.local_entries()
    listed = feedback.hosts(None)
    NOT_READ.clear()
    for host in listed if hosts else []:  # hosts=False keeps the listed names but reads no remote inbox
        got = feedback.remote_read(host)
        if got is None:
            NOT_READ.append(host)
        else:
            entries += got
    projects = {str(e["project"]) for e in entries if e.get("project") and str(e["project"]).lower() not in own}
    names = {str(e["host"]) for e in entries if e.get("host")}
    full = {h.rsplit("@", 1)[-1] for h in listed}
    short = {h.split(".")[0] for h in full}
    names |= full | {s for s in short if not s.isdigit()}  # an IP address has no short name
    names.add(socket.gethostname().split(".")[0])
    key = str.lower
    return sorted(projects, key=key), sorted((h for h in names if h), key=key)


def allowed(given: Iterable[str] | None) -> list[str]:
    """--allow texts plus the lines of `feedback-allow`."""
    out: list[str] = list(given or [])
    f = feedback.home() / "feedback-allow"
    if f.is_file():
        for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():
            ln = ln.split("#", 1)[0].strip()
            if ln:
                out.append(ln)
    return out


def _read(path: str) -> str:
    text: str = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    return text


def cmd_check(a: argparse.Namespace) -> int:
    if not a.repo:
        feedback._repo(a)  # sets a.repo
    bad, total, failed = 0, 0, False
    names, hosts = private_names(a.repo)  # read once for all files
    allow = allowed(a.allow)
    for path in a.files:
        try:
            text = _read(path)
        except (OSError, ValueError) as e:
            print(f"feedback check: cannot read {path} ({e})", file=sys.stderr)
            failed = True
            continue
        for ln, kind, hit in private_hits(text, names, hosts, allow):
            print(f'{path}:{ln}: {kind} "{hit}"')
            bad += 1
        total += 1
    if bad:
        print(f"feedback check: {bad} private hits; remove them or pass --allow TEXT")
        return 2
    if failed:
        return 2
    unread = f"; not read: {', '.join(NOT_READ)} (their names were not checked)" if NOT_READ else ""
    print(f"feedback check: clean ({total} files){unread}")
    return 0


def visibility(repo: str) -> str:
    """PUBLIC, PRIVATE or INTERNAL of a GitHub repository, '' when gh cannot tell."""
    cmd = ["gh", "repo", "view", repo, "--json", "visibility", "--jq", ".visibility"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip().upper() if r.returncode == 0 else ""


def gate(repo: str, title: str, body: str, names: Sequence[str], hosts: Sequence[str], allow: Sequence[str]) -> tuple[list[str], bool, str]:
    """(hit lines, refused, visibility) for a title and body bound for `repo`: refused when there are hits and the
    repository is not PRIVATE or INTERNAL. The one copy of the public-repository guard."""
    lines = [f'title: {k} "{t}"' for _, k, t in private_hits(title, names, hosts, allow)]
    lines += [f'line {n}: {k} "{t}"' for n, k, t in private_hits(body, names, hosts, allow)]
    vis = visibility(repo) if lines else ""
    return lines, bool(lines) and vis not in ("PRIVATE", "INTERNAL"), vis


def cmd_file(a: argparse.Namespace) -> int:
    if not a.repo:
        feedback._repo(a)  # sets a.repo
    if not a.repo:
        print("feedback file: no GitHub repository (pass --repo)", file=sys.stderr)
        return 2
    try:
        body = _read(a.body_file)
    except (OSError, ValueError) as e:
        print(f"feedback file: cannot read {a.body_file} ({e})", file=sys.stderr)
        return 2
    names, hosts = private_names(a.repo)  # read once for title and body
    for host in NOT_READ:
        print(f"feedback file: warning: inbox of {host} not read, its names were not checked", file=sys.stderr)
    lines, refused, vis = gate(a.repo, a.title, body, names, hosts, allowed(a.allow))
    if lines and not vis:
        print(f"feedback file: visibility of {a.repo} unknown, treated as public", file=sys.stderr)
    if refused:
        print(f"feedback file: refused, {len(lines)} private hits for public {a.repo}:", file=sys.stderr)
        for ln in lines:
            print(ln, file=sys.stderr)
        print("nothing filed; remove them, or pass --allow TEXT for a false hit", file=sys.stderr)
        return 2
    for ln in lines:
        print(f"feedback file: warning: {ln}", file=sys.stderr)
    cmd = ["gh", "issue", "create", "--repo", a.repo, "--title", a.title, "--body-file", "-"]
    try:
        r = subprocess.run(cmd, input=body, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=60)
        if r.returncode == 0:
            print(r.stdout.strip())
            return 0
        err = (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1]
    except (OSError, subprocess.TimeoutExpired) as e:
        err = str(e)
    print(f"feedback file: gh issue create failed for {a.repo} ({err})", file=sys.stderr)
    return 1
