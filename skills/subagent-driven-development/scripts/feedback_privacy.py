#!/usr/bin/env python3
"""Privacy check for feedback drafts (#1388): names text a public issue must not hold, and files a draft only when clean.

Private text: home paths, secrets, e-mail addresses, and the names known as private (project and host names of this
machine's inbox and of the `feedback-hosts` inboxes, the `feedback-hosts` names with their short form before the first
dot, and this machine's name; the repository's own owner and name excluded). A host that cannot be read is named.
`feedback-allow` in `$SUPERLITE_HOME` (one text per line, `#` comments) and `--allow TEXT` drop false hits.
`cmd_check` and `cmd_file` back `sl feedback check` and `sl feedback file`; feedback.py imports this module lazily.
"""
# Complexity notation:
#   w = width of the text, l = lines, n = names (projects and hosts), e = inbox entries, h = feedback-hosts lines
from __future__ import annotations  # O(1)

import argparse  # O(1)
import re  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import socket  # O(1)
from typing import Iterable, Sequence  # O(1)
from pathlib import Path  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import feedback  # home, local_entries, hosts, remote_read, _repo | O(1)

MIN_NAME = 3  # a shorter name is no hit: too many false ones | O(1)
# (kind, pattern); the order is the tie order of two hits at one position (copies of feedback.SCRUB entries 1-5 and 7)
PATTERNS = [("home path", re.compile(r"[A-Za-z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/)[^\\/\s]+")),  # O(1)
            ("home path", re.compile(r"/(?:Users|home)/[^/\s]+|/root\b")),
            ("secret", re.compile(r"\b(?:gh[pousr]_|github_pat_|glpat-|sk-|xox[abpr]-)[A-Za-z0-9_-]{10,}")),
            ("secret", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
            ("secret", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]+){0,2}")),
            ("e-mail", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"))]
RANK = {"home path": 0, "secret": 1, "e-mail": 2, "host": 3, "project": 4}  # O(1)


def private_hits(text: str, names: Sequence[str] = (), hosts: Sequence[str] = (), allow: Sequence[str] = ()) -> list[tuple[int, str, str]]:  # O(l*(w*n))
    """[(line, kind, text as found)] sorted by line then position; one span once (first kind); short names and allowed texts dropped."""
    skip = {a.lower() for a in allow}  # O(a)
    pats = list(PATTERNS)  # O(1)
    for kind, group in (("host", hosts), ("project", names)):  # O(1) iterations (2)
        for nm in group:  # O(n) iterations
            if len(nm) >= MIN_NAME and nm.lower() not in skip:  # O(1)
                pats.append((kind, re.compile(r"(?<![A-Za-z0-9])" + re.escape(nm) + r"(?![A-Za-z0-9])", re.I)))  # O(w)
    out = []  # O(1)
    for ln, line in enumerate(text.splitlines(), 1):  # O(l) iterations
        found = sorted(((m.start(), RANK[k], -m.end(), k, m.group(0)) for k, rx in pats for m in rx.finditer(line)))  # longer first | O(n*w)
        end = 0  # O(1)
        for start, _, neg_stop, kind, hit in found:  # O(hits) iterations
            if start >= end and hit.lower() not in skip:  # O(1)
                out.append((ln, kind, hit))  # O(1)
                end = -neg_stop  # O(1)
    return out  # O(1)


NOT_READ: list[str] = []  # the feedback-hosts lines the last private_names call could not read | O(1)


def private_names(repo: str | None, hosts: bool = True) -> tuple[list[str], list[str]]:  # O(e*w + n log n) + h ssh processes
    """(project names, host names) known as private, from this machine and the feedback-hosts inboxes, sorted
    case-insensitively; the repo's owner and name dropped. Hosts that cannot be read are left in NOT_READ."""
    own = {p.lower() for p in (repo or "").split("/") if p}  # O(1)
    entries = feedback.local_entries()  # O(e*w)
    listed = feedback.hosts(None)  # O(h)
    NOT_READ.clear()  # O(h)
    for host in listed if hosts else []:  # hosts=False keeps the listed names but reads no remote inbox | O(h) iterations
        got = feedback.remote_read(host)  # O(e*w) + spawn (network)
        if got is None:  # O(1)
            NOT_READ.append(host)  # O(1)
        else:  # O(1)
            entries += got  # O(e)
    projects = {str(e["project"]) for e in entries if e.get("project") and str(e["project"]).lower() not in own}  # O(e)
    names = {str(e["host"]) for e in entries if e.get("host")}  # O(e)
    full = {h.rsplit("@", 1)[-1] for h in listed}  # O(h)
    short = {h.split(".")[0] for h in full}  # O(h)
    names |= full | {s for s in short if not s.isdigit()}  # an IP address has no short name | O(h)
    names.add(socket.gethostname().split(".")[0])  # O(1)
    key = str.lower  # O(1)
    return sorted(projects, key=key), sorted((h for h in names if h), key=key)  # O(n log n)


def allowed(given: Iterable[str] | None) -> list[str]:  # O(a)
    """--allow texts plus the lines of `feedback-allow`."""
    out: list[str] = list(given or [])  # O(a)
    f = feedback.home() / "feedback-allow"  # O(1)
    if f.is_file():  # O(1)
        for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():  # O(a) iterations
            ln = ln.split("#", 1)[0].strip()  # O(1)
            if ln:  # O(1)
                out.append(ln)  # O(1)
    return out  # O(1)


def _read(path: str) -> str:  # O(w)
    text: str = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")  # O(w)
    return text  # O(1)


def cmd_check(a: argparse.Namespace) -> int:  # O(f*l*w*n)
    if not a.repo:  # O(1)
        feedback._repo(a)  # sets a.repo | O(1) + spawns
    bad, total, failed = 0, 0, False  # O(1)
    names, hosts = private_names(a.repo)  # read once for all files | O(e*w) + h ssh processes
    allow = allowed(a.allow)  # O(a)
    for path in a.files:  # O(f) iterations
        try:  # O(1)
            text = _read(path)  # O(w)
        except (OSError, ValueError) as e:  # O(1)
            print(f"feedback check: cannot read {path} ({e})", file=sys.stderr)  # O(1)
            failed = True  # O(1)
            continue  # O(1)
        for ln, kind, hit in private_hits(text, names, hosts, allow):  # O(l*w*n)
            print(f'{path}:{ln}: {kind} "{hit}"')  # O(1)
            bad += 1  # O(1)
        total += 1  # O(1)
    if bad:  # O(1)
        print(f"feedback check: {bad} private hits; remove them or pass --allow TEXT")  # O(1)
        return 2  # O(1)
    if failed:  # O(1)
        return 2  # O(1)
    unread = f"; not read: {', '.join(NOT_READ)} (their names were not checked)" if NOT_READ else ""  # O(h)
    print(f"feedback check: clean ({total} files){unread}")  # O(1)
    return 0  # O(1)


def visibility(repo: str) -> str:  # O(1) + one gh process (network)
    """PUBLIC, PRIVATE or INTERNAL of a GitHub repository, '' when gh cannot tell."""
    cmd = ["gh", "repo", "view", repo, "--json", "visibility", "--jq", ".visibility"]  # O(1)
    try:  # O(1)
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",  # O(1) + spawn
                           stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.TimeoutExpired):  # O(1)
        return ""  # O(1)
    return r.stdout.strip().upper() if r.returncode == 0 else ""  # O(1)


def gate(repo: str, title: str, body: str, names: Sequence[str], hosts: Sequence[str], allow: Sequence[str]) -> tuple[list[str], bool, str]:  # O(l*w*n) + spawn
    """(hit lines, refused, visibility) for a title and body bound for `repo`: refused when there are hits and the
    repository is not PRIVATE or INTERNAL. The one copy of the public-repository guard."""
    lines = [f'title: {k} "{t}"' for _, k, t in private_hits(title, names, hosts, allow)]  # O(w*n)
    lines += [f'line {n}: {k} "{t}"' for n, k, t in private_hits(body, names, hosts, allow)]  # O(l*w*n)
    vis = visibility(repo) if lines else ""  # O(1) + spawn
    return lines, bool(lines) and vis not in ("PRIVATE", "INTERNAL"), vis  # O(1)


def cmd_file(a: argparse.Namespace) -> int:  # O(l*w*n) + two gh processes
    if not a.repo:  # O(1)
        feedback._repo(a)  # sets a.repo | O(1) + spawns
    if not a.repo:  # O(1)
        print("feedback file: no GitHub repository (pass --repo)", file=sys.stderr)  # O(1)
        return 2  # O(1)
    try:  # O(1)
        body = _read(a.body_file)  # O(w)
    except (OSError, ValueError) as e:  # O(1)
        print(f"feedback file: cannot read {a.body_file} ({e})", file=sys.stderr)  # O(1)
        return 2  # O(1)
    names, hosts = private_names(a.repo)  # read once for title and body | O(e*w) + h ssh processes
    for host in NOT_READ:  # O(h) iterations
        print(f"feedback file: warning: inbox of {host} not read, its names were not checked", file=sys.stderr)  # O(1)
    lines, refused, vis = gate(a.repo, a.title, body, names, hosts, allowed(a.allow))  # O(l*w*n) + spawn
    if lines and not vis:  # O(1)
        print(f"feedback file: visibility of {a.repo} unknown, treated as public", file=sys.stderr)  # O(1)
    if refused:  # O(1)
        print(f"feedback file: refused, {len(lines)} private hits for public {a.repo}:", file=sys.stderr)  # O(1)
        for ln in lines:  # O(hits) iterations
            print(ln, file=sys.stderr)  # O(1)
        print("nothing filed; remove them, or pass --allow TEXT for a false hit", file=sys.stderr)  # O(1)
        return 2  # O(1)
    for ln in lines:  # O(hits) iterations
        print(f"feedback file: warning: {ln}", file=sys.stderr)  # O(1)
    cmd = ["gh", "issue", "create", "--repo", a.repo, "--title", a.title, "--body-file", "-"]  # O(1)
    try:  # O(1)
        r = subprocess.run(cmd, input=body, capture_output=True, text=True, encoding="utf-8", errors="replace",  # O(w) + spawn
                           timeout=60)
        if r.returncode == 0:  # O(1)
            print(r.stdout.strip())  # O(1)
            return 0  # O(1)
        err = (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1]  # O(len stderr)
    except (OSError, subprocess.TimeoutExpired) as e:  # O(1)
        err = str(e)  # O(1)
    print(f"feedback file: gh issue create failed for {a.repo} ({err})", file=sys.stderr)  # O(1)
    return 1  # O(1)
