#!/usr/bin/env python3
"""Superlite's own feedback inbox: friction agents hit while using superlite, triaged into issues later.

    feedback.py add [TEXT | --file PATH|-] [--kind K] [--plan P]
                                                   log one finding (what, where, expected) and carry on; the text
                                                   comes from TEXT, a file, or stdin (`-`)
    feedback.py add --target NAME [TEXT]           also file it on GitHub at once (#1646): comment on the matching open issue, else open
                                                   one in the target's repo; without --target the default target is superlite's own repo;
                                                   gh down or filing off keeps the entry pending
    feedback.py targets                            list the default target and the ones of `feedback-targets.json`
    feedback.py retry [--quiet]                    file the pending entries (a second retry running at once exits 0 at once)
    feedback.py list [--project P] [--session S] [--since YYYY-MM-DD] [--host H]...
                                                   one line per entry (id, kind, date, text), oldest first; triaged ones are marked;
                                                   --session also matches a fleet worker's entry by its `owner_session`
                                                   (the session whose fleet spawned it, #1424) or its `root_session`
                                                   (main's session for a batch lead's worker, #1430);
                                                   it also matches the session's other id from its state binding (#1601)
    feedback.py show ID... [--host H]...           print entries in full by id or id prefix; the hosts are read only
                                                   for an id not found here, an unknown or ambiguous id is exit 2
    feedback.py triage [--host H]... [--all] [--since VERSION] [--json | --brief N] [--issues FILE | --repo OWNER/NAME] [--plan P]
                                                   untriaged entries of this machine and the listed hosts, duplicates
                                                   grouped, ranked by count, each matched against the open issues;
                                                   --since keeps entries of that superlite version on (numeric compare), --json prints one object;
                                                   --brief N writes the inputs and N research briefs into <run>/feedback-triage/<time>/ (#1511)
    feedback.py triage --merge DIR                 check that every id of a --brief folder comes back exactly once in its
                                                   proposals, then write merged.json and drafts/<nn>.md; exit 2 and nothing written otherwise
    feedback.py check FILE... [--repo OWNER/NAME] [--allow W]...
                                                   name private text (project, host, home path) in a draft
    feedback.py file TITLE --body-file FILE [--repo OWNER/NAME] [--allow W]...
                                                   check the draft, then file it with gh; refused for a public repo when private text is named
    feedback.py mark ID... [--host H]...           record entries as triaged (filed, merged or dropped); each argument
                                                   splits on whitespace, an id in no inbox (this machine, the triaged
                                                   file, then the hosts) is exit 2 and nothing is written

Files: `$SUPERLITE_HOME/feedback.jsonl` (default `~/.superlite/`), append-only, one per machine;
`feedback-triaged.json` there holds the triaged ids; `feedback-hosts` there lists other machines (one ssh host per
line, `#` comments) whose inbox triage reads over ssh (`$SUPERLITE_SSH` replaces the ssh command). Text is scrubbed
when logged: home paths become `~`, e-mail addresses `<email>`, tokens `<secret>`. Stdlib only.

Library: `add_auto(tool, reason, target, version, command="") -> bool` logs one machine-found stop as an entry of kind `auto` (`finish`
calls it per distinct stop, #140). Triage lists an auto group (signature = tool + reason, a rule-block adds rule and target pattern) only from
two entries on, and matches entry ids against the open issues and those closed within 30 days (#182).
"""
# Complexity notation:
#   i = inbox entries (all hosts), w = width of one entry, g = groups, t = open issues, h = hosts, x = triaged ids
from __future__ import annotations  # O(1)

import argparse  # O(1)
import contextlib  # O(1)
import hashlib  # O(1)
import json  # O(1)
import os  # O(1)
import re  # O(1)
import shlex  # O(1)
import socket  # O(1)
import subprocess  # O(1)
import io  # O(1)
import sys  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any, Generator, Iterable, Sequence  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
from incident import append  # locked append with fsync | O(1)
if TYPE_CHECKING:  # O(1)
    from feedback_github import Filing  # O(1)

KINDS = ("bug", "slow", "unclear", "repeat", "idea", "other", "auto")  # `auto`: logged by `add_auto` | O(1)
MAX_TEXT = 500  # O(1)
CLOSED_DAYS = 30  # triage matches entry ids against issues closed within this many days | O(1)
AUTO_MIN = 2  # an auto group is listed from this many entries on | O(1)
PLUGIN_ROOT = Path(__file__).resolve().parents[3]  # O(1)
SCRUB = [(re.compile(r"[A-Za-z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/)[^\\/\s]+"), "~"),  # O(1)
         (re.compile(r"/(?:Users|home)/[^/\s]+|/root\b"), "~"),
         (re.compile(r"\b(?:gh[pousr]_|github_pat_|glpat-|sk-|xox[abpr]-)[A-Za-z0-9_-]{10,}"), "<secret>"),
         (re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"), "<secret>"),
         (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]+){0,2}"), "<secret>"),
         (re.compile(r"(?i)\b(bearer|token|password|api[_-]?key)([\s:=]+)\S{8,}"), r"\1\2<secret>"),
         (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@"), r"\1<secret>@"),  # O(1)
         (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "<email>")]
ENV_SECRET = re.compile(r"""\b([A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY)[A-Z0-9_]*=)(?!\$)(?:"[^"]*"|'[^']*'|[^\s;|&]+)""")  # O(1)
STOP = {"the", "and", "for", "with", "this", "that", "from", "when", "again", "its", "was", "are", "not", "but",  # O(1)
        "into", "then", "than", "after", "before", "has", "had", "have", "does", "did", "should"}
HARNESS_ENV = [("CLAUDECODE", "claude-code")]  # O(1)


def home() -> Path:  # O(1)
    return Path(os.environ.get("SUPERLITE_HOME") or Path.home() / ".superlite")  # O(1)


def scrub(text: str) -> str:  # O(w)
    text = " ".join(text.split())  # O(w)
    for rx, repl in SCRUB:  # O(1) iterations (8)
        text = rx.sub(repl, text)  # O(w)
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1] + "…"  # O(w)


def scrub_command(command: str) -> str:  # O(w)
    """`scrub` for a refused command: also hides the value of an upper-case secret variable (`GITHUB_TOKEN=...`)."""
    return scrub(ENV_SECRET.sub(r"\1<secret>", command))  # O(w)


def has_secret(text: str) -> bool:  # O(w)
    """True when `text` holds a credential: a `SCRUB` rule that replaces with `<secret>` matches it, or an upper-case secret variable has a value."""
    return ENV_SECRET.search(text) is not None or any(rx.search(text) for rx, repl in SCRUB if "<secret>" in repl)  # O(w)


def version() -> str:  # O(size of package.json)
    try:  # O(1)
        ver: str = json.loads((PLUGIN_ROOT / "package.json").read_text(encoding="utf-8"))["version"]  # O(size)
        return ver  # O(1)
    except (OSError, ValueError, KeyError):  # O(1)
        return "unknown"  # O(1)


def harness() -> str:  # O(1)
    if os.environ.get("SUPERLITE_HARNESS"):  # O(1)
        return os.environ["SUPERLITE_HARNESS"]  # O(1)
    import state  # lazy: keeps the import cost off every feedback command  # O(1)
    profile = state.harness_profile()  # O(1)
    if profile.startswith("t3"):  # O(1)
        return profile  # O(1)
    return next((name for var, name in HARNESS_ENV if os.environ.get(var)), "unknown")  # O(1)


def project(start: str | Path | None = None) -> str:  # O(depth of cwd)
    """The repository's folder name (a linked worktree's main repository), else the working folder's name."""
    cwd = Path(start or os.getcwd()).resolve()  # O(depth)
    for d in (cwd, *cwd.parents):  # O(depth) iterations
        git = d / ".git"  # O(1)
        if git.is_dir():  # O(1)
            return d.name  # O(1)
        if git.is_file():  # O(1)
            m = re.match(r"gitdir:\s*(.+)", git.read_text(encoding="utf-8", errors="replace").strip())  # O(1)
            gd: Path | None = (d / m.group(1)).resolve() if m else None  # relative with worktree.useRelativePaths | O(depth)
            return gd.parents[2].name if gd and gd.parent.name == "worktrees" else d.name  # O(1)
    return cwd.name  # O(1)


def read_lines(text: str) -> list[dict[str, Any]]:  # O(i*w)
    out: list[dict[str, Any]] = []  # O(1)
    for ln in text.splitlines():  # O(i) iterations
        try:  # O(1)
            e = json.loads(ln)  # O(w)
        except ValueError:  # O(1)
            continue  # O(1)
        if isinstance(e, dict) and all(isinstance(e.get(k), str) and e[k] for k in ("id", "text")):  # O(1)
            out.append(e)  # O(1)
    return out  # O(1)


def local_entries() -> list[dict[str, Any]]:  # O(i*w)
    f = home() / "feedback.jsonl"  # O(1)
    return read_lines(f.read_text(encoding="utf-8", errors="replace")) if f.is_file() else []  # O(i*w)


def triaged() -> set[str]:  # O(x)
    f = home() / "feedback-triaged.json"  # O(1)
    try:  # O(1)
        return set(json.loads(f.read_text(encoding="utf-8")).get("ids", []))  # O(x)
    except (OSError, ValueError, AttributeError):  # O(1)
        return set()  # O(1)


def hosts(given: Iterable[str] | None) -> list[str]:  # O(h)
    if given:  # O(1)
        return list(given)  # O(h)
    f = home() / "feedback-hosts"  # O(1)
    if not f.is_file():  # O(1)
        return []  # O(1)
    lines = (ln.split("#", 1)[0].strip() for ln in f.read_text(encoding="utf-8").splitlines())  # O(h)
    return [ln for ln in lines if ln]  # O(h)


SECTION = "@@sl-feedback "  # a marker line of the one-call remote read: no JSON line starts with it | O(1)
READ_ERROR = "@@sl-feedback-error "  # a marker line: the file after it exists but `cat` failed | O(1)
REMOTE_FILES = ("feedback.jsonl", "feedback-triaged.json", "feedback-filing.json")  # O(1)


def remote_fetch(host: str, need: Sequence[str] = REMOTE_FILES[:1]) -> dict[str, str] | None:  # O(i*w) + one ssh process (network)
    """The inbox and both state files of `host` in one ssh call, {file name: text}; a missing file is "". None (with one
    stderr line naming the host) when the host cannot be read, or when a file of `need` exists and cannot be read.
    Output without a marker line is the inbox alone (a legacy host)."""
    raw = os.environ.get("SUPERLITE_SSH") or "ssh -o BatchMode=yes -o ConnectTimeout=5"  # O(1)
    ssh = [raw] if os.path.isfile(raw) else shlex.split(raw, posix=os.name != "nt")  # a file path may hold spaces | O(1)
    script = ("for f in " + " ".join(REMOTE_FILES) + f"; do echo '{SECTION}'$f; "  # O(1)
              f"if [ -e .superlite/$f ]; then cat .superlite/$f 2>/dev/null || echo '{READ_ERROR}'$f; fi; echo; done; true")
    try:  # O(1)
        r = subprocess.run(ssh + [host, script], capture_output=True, text=True, encoding="utf-8", errors="replace",  # O(i*w) + spawn
                           stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:  # O(1)
        print(f"feedback: host {host} unreachable ({e}), skipped", file=sys.stderr)  # O(1)
        return None  # O(1)
    if r.returncode != 0:  # O(1)
        print(f"feedback: host {host} unreachable (exit {r.returncode}), skipped", file=sys.stderr)  # O(1)
        return None  # O(1)
    parts: dict[str, list[str]] = {REMOTE_FILES[0]: []}  # lines before a marker are the inbox | O(1)
    cur = REMOTE_FILES[0]  # O(1)
    broken: list[str] = []  # files that exist and could not be read | O(1)
    for ln in r.stdout.splitlines():  # O(i) iterations
        if ln.startswith(READ_ERROR):  # O(1)
            broken.append(ln[len(READ_ERROR):].strip())  # O(1)
        elif ln.startswith(SECTION):  # O(1)
            cur = ln[len(SECTION):].strip()  # O(1)
            parts.setdefault(cur, [])  # O(1)
        else:  # O(1)
            parts[cur].append(ln)  # O(1)
    for name in need:  # O(1) iterations
        if name in broken:  # O(1)
            print(f"feedback: host {host} file {name} unreadable, skipped", file=sys.stderr)  # O(1)
            return None  # O(1)
    return {k: "\n".join(v) for k, v in parts.items()}  # O(i*w)


def remote_read(host: str) -> list[dict[str, Any]] | None:  # O(i*w) + one ssh process (network)
    """The entries of `host`'s inbox, or None (with one stderr line) when the host cannot be read."""
    got = remote_fetch(host)  # O(i*w) + spawn
    return None if got is None else read_lines(got.get(REMOTE_FILES[0], ""))  # O(i*w)


def remote_state(host: str) -> tuple[list[dict[str, Any]], set[str], set[str]] | None:  # O(i*w + x) + one ssh process (network)
    """(entries, ids that host's triaged and filing files cover, ids in that host's retry queue) from one ssh call. A missing
    state file counts as empty; one that exists and cannot be read or is not JSON, or None from the read, skips the host for
    this run with one stderr line naming it."""
    got = remote_fetch(host, REMOTE_FILES)  # O(i*w) + spawn
    if got is None:  # O(1)
        return None  # O(1)
    done: set[str] = set()  # O(1)
    marked: set[str] = set()  # triaged ids and ids with a final filing status, held ones too: no pending entry | O(x)
    for name in REMOTE_FILES[1:]:  # O(1) iterations
        text = got.get(name, "").strip()  # O(x)
        try:  # O(1)
            data = json.loads(text) if text else {}  # O(x)
        except ValueError:  # O(1)
            data = None  # O(1)
        if not isinstance(data, dict):  # O(1)
            print(f"feedback: host {host} state file {name} unreadable, skipped", file=sys.stderr)  # O(1)
            return None  # O(1)
        if name == "feedback-triaged.json":  # O(1)
            ids = data.get("ids")  # O(1)
            done |= {i for i in ids if isinstance(i, str)} if isinstance(ids, list) else set()  # O(x)
            marked |= done  # O(x)
        else:  # O(1)
            done |= {k for k, v in data.items() if isinstance(v, dict) and v.get("status") in DONE_STATUS}  # O(x)
            marked |= {k for k, v in data.items() if isinstance(v, dict) and v.get("status") in FINAL}  # O(x)
    entries = read_lines(got.get(REMOTE_FILES[0], ""))  # O(i*w)
    return entries, done, {e["id"] for e in entries if is_pending(e, marked)}  # O(i)


def remote_entries(host: str) -> list[dict[str, Any]]:  # O(i*w) + one ssh process (network)
    return remote_read(host) or []  # O(i*w) + spawn


def tokens(text: str) -> set[str]:  # O(w)
    return {t for t in re.findall(r"[a-z0-9_]+", text.lower()) if len(t) >= 3 and t not in STOP}  # O(w)


SUFFIX = re.compile(r"\s+\((?:rule ([^,()]*)(?:, cwd [^()]*)?|cwd [^()]*)\)\s*$")  # trailing `(rule R, cwd D)` | O(1)
FLEET = re.compile(r"\s+\(fleet on\)\s*$")  # O(1)


def split_target(target: str) -> tuple[str, str]:  # O(w)
    """(bare target, rule) of a logged rule-block target: the `(rule R, cwd D)` and `(fleet on)` suffixes come off."""
    m = SUFFIX.search(target)  # O(w)
    rule: str = (m.group(1) or "").strip() if m else ""  # O(1)
    bare = target[:m.start()] if m else target  # O(w)
    return FLEET.sub("", bare).strip(), rule  # O(w)


def blocked_path(bare: str) -> str:  # O(w)
    """The first path-like word (has a `/`, no redirect or heredoc mark) of a bare target, quotes and `;` stripped, else ''."""
    for word in bare.split():  # O(w) iterations
        word = word.strip("'\";,")  # O(1)
        if "/" in word and word[0] not in "<>" and not word.startswith("2>"):  # O(1)
            return word  # O(1)
    return ""  # O(1)


def target_pattern(bare: str) -> str:  # O(w)
    """`dir/*` of the blocked path, else the first word of the command: many files in one folder are one pattern."""
    path = blocked_path(bare)  # O(w)
    if path:  # O(1)
        return path.rsplit("/", 1)[0] + "/*"  # O(1)
    return bare.split()[0] if bare.split() else ""  # O(w)


def auto_sig(e: dict[str, Any]) -> tuple[str, ...] | None:  # O(w)
    """(tool, reason) of an auto entry, else None; a rule-block adds (rule, target pattern), so unrelated blocks differ."""
    tool, reason = e.get("tool"), e.get("reason")  # O(1)
    if e.get("kind") != "auto" or not (isinstance(tool, str) and tool and isinstance(reason, str)):  # O(1)
        return None  # O(1)
    if reason != "rule-block":  # O(1)
        return (tool, reason)  # O(1)
    bare, rule = split_target(str(e.get("target") or ""))  # O(w)
    return (tool, reason, rule, target_pattern(bare))  # O(w)


def names_path(text: str, path: str) -> bool:  # O(w)
    """True when `text` holds `path` as a whole path (not inside a longer one)."""
    return bool(path) and re.search(r"(?<![\w./~-])" + re.escape(path) + r"(?![\w/-]|\.\w)", text) is not None  # O(w)


def split_groups(entries: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:  # O(i*g*w)
    """(listed groups, held-back auto entries). Greedy grouping by word overlap (Jaccard >= 0.5 with a group's first
    entry); largest, then latest, first. Auto entries group by `auto_sig`; a rule-block whose blocked path a hand-written
    group names joins that group; an auto group of fewer than AUTO_MIN entries is held back (a one-off waits)."""
    groups, by_sig, autos = [], {}, []  # O(1)
    ordered = sorted(entries, key=lambda e: e.get("date", ""))  # O(i log i)
    for e in ordered:  # O(i) iterations
        if auto_sig(e):  # O(w)
            autos.append(e)  # O(1)
            continue  # O(1)
        tk = tokens(e["text"])  # O(w)
        for g in groups:  # O(g) iterations
            union = tk | g["tokens"]  # O(w)
            if union and len(tk & g["tokens"]) / len(union) >= 0.5:  # O(w)
                g["entries"].append(e)  # O(1)
                break  # O(1)
        else:  # O(1)
            groups.append({"tokens": tk, "entries": [e]})  # O(1)
    hand = list(groups)  # the hand-written groups, before any auto group is added | O(g)
    for e in autos:  # O(i) iterations
        path = blocked_path(split_target(str(e.get("target") or ""))[0]) if e.get("reason") == "rule-block" else ""  # O(w)
        home = next((g for g in hand if path and any(names_path(h["text"], path) for h in g["entries"] if not auto_sig(h))), None)  # O(g*w)
        if home:  # O(1)
            home["entries"].append(e)  # O(1)
            continue  # O(1)
        sig = auto_sig(e)  # O(w)
        if sig not in by_sig:  # O(1)
            by_sig[sig] = {"tokens": set(), "entries": [], "auto": True}  # O(1)
            groups.append(by_sig[sig])  # O(1)
        by_sig[sig]["entries"].append(e)  # O(1)
    held = sorted((e for g in groups if g.get("auto") and len(g["entries"]) < AUTO_MIN for e in g["entries"]), key=lambda e: e["id"])  # O(i log i)
    groups = [g for g in groups if not g.get("auto") or len(g["entries"]) >= AUTO_MIN]  # O(g)
    return sorted(groups, key=lambda g: (len(g["entries"]), max(e.get("date", "") for e in g["entries"])), reverse=True), held  # O(g log g + i)


def group(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:  # O(i*g*w)
    """The listed groups of `split_groups`."""
    return split_groups(entries)[0]  # O(i*g*w)


def match_issue(tk: set[str], issues: list[dict[str, Any]]) -> dict[str, Any] | None:  # O(t*w)
    """The open issue whose title shares at least two words and 60 % of the shorter word set, best first."""
    best, score = None, 0.0  # O(1)
    for iss in issues:  # O(t) iterations
        it = tokens(str(iss.get("title", "")))  # O(w)
        common = len(tk & it)  # O(w)
        s = common / min(len(tk), len(it)) if common >= 2 else 0.0  # O(1)
        if s >= 0.6 and s > score:  # O(1)
            best, score = iss, s  # O(1)
    return best  # O(1)


def filed(entries: list[dict[str, Any]], issues: list[dict[str, Any]]) -> dict[str, Any]:  # O(i*t*w)
    """{entry id: issue number} for every entry whose id appears in an issue's body or a comment's body."""
    out = {}  # O(1)
    for iss in issues:  # O(t) iterations
        comments = iss.get("comments")  # O(1)
        cs: list[Any] = comments if isinstance(comments, list) else []  # O(1)
        blob = "\n".join(str(x) for x in [iss.get("body")] + [c.get("body") for c in cs if isinstance(c, dict)] if x)  # O(w)
        toks = set(re.findall(r"[0-9A-Za-z]+", blob))  # O(w) whole alphanumeric tokens: no match inside a longer string
        for e in entries:  # O(i) iterations
            if e["id"] not in out and e["id"] in toks:  # O(1)
                out[e["id"]] = iss.get("number")  # O(1)
    return out  # O(1)


def origin_repo(folder: str | Path) -> str | None:  # O(1) + one git process
    """OWNER/NAME of the GitHub origin of `folder` (a checkout of superlite first, then the working folder)."""
    try:  # O(1)
        url = subprocess.run(["git", "-C", str(folder), "remote", "get-url", "origin"], capture_output=True,  # O(1) + spawn
                             text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):  # O(1)
        return None  # O(1)
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?\s*$", url)  # O(len url)
    found: str | None = m.group(1) if m else None  # O(1)
    return found  # O(1)


def _repo(a: argparse.Namespace) -> str | None:  # O(1) + up to two git processes, once per run
    """OWNER/NAME for gh: --repo, else the origin of superlite's checkout, else of the working folder (kept on `a`)."""
    if not a.repo:  # O(1)
        a.repo = origin_repo(PLUGIN_ROOT) or origin_repo(Path.cwd())  # O(1) + spawns
    repo: str | None = a.repo  # O(1)
    return repo  # O(1)


def open_issues(a: argparse.Namespace) -> list[dict[str, Any]] | None:  # O(t) + up to two git processes and one gh process (network)
    """Open issues as [{number, title, body, comments}], or None when they could not be read (matching is then unknown, not new)."""
    if a.issues:  # O(1)
        try:  # O(1)
            data = json.loads(Path(a.issues).read_text(encoding="utf-8"))  # O(t)
        except (OSError, ValueError) as e:  # O(1)
            print(f"feedback: cannot read --issues {a.issues} ({e}), issues not matched", file=sys.stderr)  # O(1)
            return None  # O(1)
        return [i for i in data if isinstance(i, dict)] if isinstance(data, list) else None  # O(t)
    repo = _repo(a)  # O(1) + spawns
    if not repo:  # O(1)
        print("feedback: no GitHub repository (pass --repo), issues not matched", file=sys.stderr)  # O(1)
        return None  # O(1)
    print(f"feedback: matching against open issues of {repo}", file=sys.stderr)  # O(1)
    cmd = ["gh", "issue", "list", "--repo", repo, "--state", "open", "--json", "number,title,body,comments", "--limit", "300"]  # O(1)
    try:  # O(1)
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",  # O(t) + spawn
                           stdin=subprocess.DEVNULL, timeout=60)
        if r.returncode == 0:  # O(1)
            return json.loads(r.stdout)  # O(t)
        err = (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1]  # O(len stderr)
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:  # O(1)
        err = str(e)  # O(1)
    print(f"feedback: gh issue list failed for {repo} ({err}), issues not matched", file=sys.stderr)  # O(1)
    return None  # O(1)


def closed_issues(a: argparse.Namespace) -> list[dict[str, Any]]:  # O(t) + one gh process (network)
    """Issues closed within CLOSED_DAYS days as [{number, title, body, comments}], so an entry filed in a fixed issue is still
    found (#182). A --issues file is the whole list already; a failing gh gives [] with one stderr line (open ones still match)."""
    repo = None if a.issues else _repo(a)  # O(1)
    if not repo:  # O(1)
        return []  # O(1)
    since = time.strftime("%Y-%m-%d", time.gmtime(time.time() - CLOSED_DAYS * 86400))  # O(1)
    cmd = ["gh", "issue", "list", "--repo", repo, "--state", "closed", "--search", f"closed:>={since}",  # O(1)
           "--json", "number,title,body,comments", "--limit", "300"]
    try:  # O(1)
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",  # O(t) + spawn
                           stdin=subprocess.DEVNULL, timeout=60)
        if r.returncode == 0:  # O(1)
            data = json.loads(r.stdout)  # O(t)
            return [i for i in data if isinstance(i, dict)] if isinstance(data, list) else []  # O(t)
        err = (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1]  # O(len stderr)
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:  # O(1)
        err = str(e)  # O(1)
    print(f"feedback: gh issue list (closed) failed for {repo} ({err}), closed issues not matched", file=sys.stderr)  # O(1)
    return []  # O(1)


def owner_session(own: str) -> str:  # the session whose fleet spawned this worker, "" when unknown or `own`; never raises | O(1)
    if not os.environ.get("SUPERLITE_FLEET_WORKER"):  # O(1)
        return ""  # O(1)
    run = os.environ.get("SUPERLITE_FLEET_PARENT_DIR") or os.environ.get("SUPERLITE_STATE_DIR")  # O(1)
    if not run:  # O(1)
        return ""  # O(1)
    try:  # O(1)
        import fleet_state  # lazy: it imports fcntl | O(1)
        sid = fleet_state.load(run).get("owner_session")  # O(1)
    except Exception:  # O(1)
        return ""  # O(1)
    return sid if isinstance(sid, str) and sid and sid != own else ""  # O(1)


def root_session(own: str, owner: str) -> str:  # main's session for a batch lead's worker (SUPERLITE_FLEET_ROOT_SESSION), "" when unknown or already `own`/`owner` | O(1)
    if not os.environ.get("SUPERLITE_FLEET_WORKER"):  # O(1)
        return ""  # O(1)
    sid = os.environ.get("SUPERLITE_FLEET_ROOT_SESSION", "").strip()  # O(1)
    return sid if sid and sid not in (own, owner) else ""  # O(1)


def new_entry(kind: str, text: str, plan: str = "", ver: str = "", **extra: object) -> dict[str, Any]:  # O(w)
    """One inbox entry for already scrubbed text: id, date, host and the run's context; `extra` adds fields."""
    date = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())  # O(1)
    host = socket.gethostname().split(".")[0]  # O(1)
    eid = hashlib.sha1(f"{host}|{date}|{text}|{time.time_ns()}".encode("utf-8")).hexdigest()[:12]  # O(w)
    session = os.environ.get("SUPERLITE_SESSION_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID") or ""  # O(1)
    owner = owner_session(session)  # O(1)
    root = root_session(session, owner)  # O(1)
    return {"v": 1, "id": eid, "date": date, "host": host, "kind": kind, "text": text, "version": ver or version(),  # O(w)
            "harness": harness(), "project": project(), "session": session, **({"owner_session": owner} if owner else {}),
            **({"root_session": root} if root else {}),
            "plan": Path(plan).name if plan else "", **extra}


def _emit(fkind: str, reason: object) -> None:  # one telemetry line, no text; never raises | O(s)
    try:  # O(1)
        import telemetry  # O(1)
        telemetry.emit("feedback", fkind=fkind, reason=reason or None)  # O(s)
    except BaseException:  # O(1)
        pass  # O(1)


def add_auto(tool: str, reason: str, target: str, version: str, command: str = "") -> bool:  # O(w) + locked append
    """Log one machine-found stop as an entry of kind `auto`, scrubbed like `add` (home paths, e-mail addresses, tokens).
    Called again with the same tool and reason it writes a second entry: triage groups them. False when the tool is empty
    or the inbox cannot be written; never raises. A non-empty `command` (the refused command) is stored as its own field (#1398)."""
    tool, reason, target = scrub(str(tool)), scrub(str(reason)), scrub(str(target))  # O(w)
    if not tool:  # O(1)
        return False  # O(1)
    command = scrub_command(" ".join(str(command or "").split()))  # O(w)
    text = scrub(f"{tool} {reason}" + (f": {target}" if target else ""))  # O(w)
    entry = new_entry("auto", text, ver=scrub(str(version)), tool=tool, reason=reason, target=target,  # O(w)
                      **({"command": command} if command else {}))
    try:  # O(1)
        append(home() / "feedback.jsonl", [entry])  # O(w) + fsync
    except OSError:  # O(1)
        return False  # O(1)
    _emit("auto", reason)  # O(s)
    return True  # O(1)


FINAL = ("commented", "filed", "held")  # sidecar statuses that end filing | O(1)
DONE_STATUS = ("commented", "filed")  # statuses after which an entry is in an issue: a held one is still untriaged | O(1)


LOCK_WAIT = 5.0  # seconds `add` waits for the filing lock before it keeps the entry offline | O(1)


def filing_off() -> bool:  # O(1)
    return os.environ.get("SUPERLITE_FEEDBACK_FILING", "").strip().lower() == "off"  # O(1)


def package_repo(folder: str | Path) -> str | None:  # O(size of package.json)
    """OWNER/NAME of the GitHub repository in `folder`/package.json (`repository.url`, or a string): an installed copy has no git metadata."""
    try:  # O(1)
        repo = json.loads((Path(folder) / "package.json").read_text(encoding="utf-8")).get("repository")  # O(size)
    except (OSError, ValueError, AttributeError):  # O(1)
        return None  # O(1)
    url = str(repo.get("url", "") if isinstance(repo, dict) else repo or "")  # O(1)
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?\s*$", url) or re.match(r"^(?:github:)?([\w.-]+/[\w.-]+)$", url)  # O(len url)
    found: str | None = m.group(1) if m else None  # O(1)
    return found  # O(1)


def default_repo() -> str | None:  # O(1) + one git process
    return origin_repo(PLUGIN_ROOT) or package_repo(PLUGIN_ROOT)  # the checkout's origin, else an installed copy's package.json | O(1) + spawn


def filing_map() -> dict[str, dict[str, Any]]:  # O(x)
    try:  # O(1)
        data = json.loads((home() / "feedback-filing.json").read_text(encoding="utf-8"))  # O(x)
    except (OSError, ValueError):  # O(1)
        return {}  # O(1)
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}  # O(x)


def _write_json(f: Path, data: object) -> None:  # O(size)
    f.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    tmp = f.with_suffix(".tmp")  # O(1)
    tmp.write_text(json.dumps(data) + "\n", encoding="utf-8")  # O(size)
    tmp.replace(f)  # O(1) atomic replace


@contextlib.contextmanager  # O(1)
def filing_lock(wait: float, name: str = "feedback-filing.lock") -> Generator[bool]:  # O(wait); yields False when another process still holds the lock after `wait` seconds (0: no wait)
    path = home() / name  # O(1)
    path.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    with open(path, "ab+") as f:  # O(1)
        got = False  # O(1)
        deadline = time.monotonic() + wait  # O(1)
        while True:  # O(wait / 0.05) iterations
            try:  # O(1)
                import fcntl  # O(1)
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)  # O(1)
                got = True  # O(1)
            except ImportError:  # no fcntl: Windows | O(1)
                import msvcrt  # O(1)
                f.seek(0)  # O(1)
                try:  # O(1)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)  # O(1)
                    got = True  # O(1)
                except OSError:  # O(1)
                    pass  # O(1)
            except OSError:  # O(1)
                pass  # O(1)
            if got or time.monotonic() >= deadline:  # O(1)
                break  # O(1)
            time.sleep(0.05)  # O(1)
        try:  # O(1)
            yield got  # O(1)
        finally:  # O(1)
            if got:  # O(1)
                try:  # O(1)
                    import fcntl  # O(1)
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)  # O(1)
                except ImportError:  # O(1)
                    import msvcrt  # O(1)
                    f.seek(0)  # O(1)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)  # O(1)


def is_pending(e: dict[str, Any], marked: set[str]) -> bool:  # O(1)
    """An entry with a `file_repo`, not of kind `auto`, that no final filing status and no triage mark covers (`marked` holds both kinds of id)."""
    return bool(e.get("file_repo") and e.get("kind") != "auto" and e["id"] not in marked)  # O(1)


def pending_entries() -> list[dict[str, Any]]:  # O(i*w + x)
    """Local entries with a `file_repo`, not of kind `auto`, that no final filing status and no triage mark covers."""
    done, sidecar = triaged(), filing_map()  # O(x)
    marked = done | {k for k, v in sidecar.items() if v.get("status") in FINAL}  # O(x)
    return [e for e in local_entries() if is_pending(e, marked)]  # O(i)


def queue_lock() -> contextlib.AbstractContextManager[bool]:  # O(wait) | guards the marker and the inbox append, never a GitHub call
    return filing_lock(float("inf"), "feedback-queue.lock")  # O(wait)


def sync_marker() -> None:  # O(i*w + x)
    """`<home>/feedback-pending` exists while an entry waits for filing; the session-end hook tests it."""
    marker = home() / "feedback-pending"  # O(1)
    if pending_entries():  # O(i*w + x)
        marker.write_text("1\n", encoding="utf-8")  # O(1)
    else:  # O(1)
        marker.unlink(missing_ok=True)  # O(1)
        if pending_entries():  # an add appended after the check above: restore the marker | O(i*w + x)
            marker.write_text("1\n", encoding="utf-8")  # O(1)


def posting_issue(eid: str) -> int | None:  # O(x)
    """The issue a comment post for entry `eid` began on with its result unknown (filing state `posting`), else None."""
    state = filing_map().get(eid, {})  # O(x)
    issue = state.get("issue")  # O(1)
    return issue if state.get("status") == "posting" and isinstance(issue, int) else None  # O(1)


def record_posting(eid: str, repo: str, prefix: str, issue: int) -> None:  # O(x) | the caller holds the filing lock
    side = filing_map()  # O(x)
    side[eid] = {"status": "posting", "issue": issue, "url": "", "why": "", "repo": repo, "target": prefix or "superlite"}  # O(1)
    _write_json(home() / "feedback-filing.json", side)  # O(x)


def file_one(e: dict[str, Any], retry: bool = False) -> Filing:  # O(w*n + t*w) + gh processes; records the result in the sidecar and the triaged file
    import feedback_github  # lazy: add_auto and the other commands never load it | O(1)
    name = str(e.get("file_target") or "superlite")  # O(1)
    res = feedback_github.file_entry(e, str(e["file_repo"]), "" if name == "superlite" else name, retry=retry)  # O(w*n + t*w) + spawns
    sidecar = filing_map()  # O(x)
    posting = posting_issue(e["id"])  # O(1)
    sidecar[e["id"]] = {"status": res.status, "url": res.url, "why": res.why, "repo": e["file_repo"], "target": name}  # O(1)
    if res.status == "pending" and posting is not None:  # the post's result stays unknown: the next retry reads that issue's comments first | O(1)
        sidecar[e["id"]] |= {"status": "posting", "issue": posting}  # O(1)
    _write_json(home() / "feedback-filing.json", sidecar)  # O(x)
    if res.status in ("commented", "filed"):  # O(1)
        _write_json(home() / "feedback-triaged.json", {"ids": sorted(triaged() | {e["id"]})})  # O(x)
    return res  # O(1)


def retry_pending(quiet: bool = False) -> int:  # O(p * filing) under the filing lock
    """File the pending entries; the number filed or commented. Another process holding the lock: 0, nothing done."""
    n = 0  # O(1)
    with filing_lock(0) as got:  # O(1)
        if not got:  # O(1)
            return 0  # O(1)
        down: set[str] = set()  # repos whose gh call failed in this run | O(1)
        for e in pending_entries():  # O(p) iterations
            if e["file_repo"] in down:  # O(1)
                continue  # after a gh failure for a repo, its other entries stay pending with no gh call | O(1)
            res = file_one(e, retry=True)  # O(filing)
            if res.status == "pending":  # O(1)
                down.add(e["file_repo"])  # O(1)
            if res.status in ("commented", "filed"):  # O(1)
                n += 1  # O(1)
            if not quiet:  # O(1)
                print(f"feedback {res.status}: {res.url or res.why} ({e['id']})")  # O(1)
        with queue_lock():  # the empty-queue check and the marker removal never interleave with an add's append | O(wait)
            sync_marker()  # O(i*w + x)
    return n  # O(1)


def cmd_retry(a: argparse.Namespace) -> int:  # O(p * filing)
    retry_pending(a.quiet)  # O(p * filing)
    return 0  # O(1)


def cmd_targets(a: argparse.Namespace) -> int:  # O(t) + up to two git processes
    import feedback_target  # lazy | O(1)
    targets = feedback_target.load_targets(home())  # O(t*c)
    if "superlite" not in targets:  # O(1)
        print(f"superlite {default_repo() or '(no repo)'} (default)")  # O(1)
    for name in sorted(targets):  # O(t)
        print(f"{name} {targets[name].repo}" + (" (default)" if name == "superlite" else ""))  # O(1)
    return 0  # O(1)


def file_new(entry: dict[str, Any]) -> int:  # O(p * filing) under the filing lock
    """Append `entry` (it names file_target and file_repo), then file it and every older pending entry; print the new one's result."""
    home().mkdir(parents=True, exist_ok=True)  # O(1)
    marker = home() / "feedback-pending"  # O(1)
    with filing_lock(LOCK_WAIT) as got:  # held across the queue write and the filing: a retry never sees an entry this add is filing | O(LOCK_WAIT)
        with queue_lock():  # marker and append, no GitHub call under it | O(wait)
            marker.write_text("1\n", encoding="utf-8")  # the marker first: a crash after the append still leaves it | O(1)
            append(home() / "feedback.jsonl", [entry])  # O(w) + fsync
            if not got:  # another filing runs: the entry stays pending; the marker again, in case a retry removed it before the append | O(1)
                marker.write_text("1\n", encoding="utf-8")  # O(1)
        if not got:  # O(1)
            print(f"feedback kept offline: another filing runs; the next sl feedback add or session end retries it ({entry['id']})")  # O(1)
            return 0  # O(1)
        down: set[str] = set()  # repos whose gh call failed in this run | O(1)
        for e in pending_entries():  # O(p) iterations
            if e["file_repo"] in down:  # O(1)
                if e["id"] == entry["id"]:  # O(1)
                    print(f"feedback kept offline: gh failed for {e['file_repo']} in this run ({e['id']}); the next sl feedback add or session end retries it")  # O(1)
                continue  # O(1)
            res = file_one(e, retry=e["id"] != entry["id"])  # O(filing)
            if res.status == "pending":  # O(1)
                down.add(e["file_repo"])  # O(1)
            if e["id"] != entry["id"]:  # O(1)
                continue  # O(1)
            if res.status in ("commented", "filed"):  # O(1)
                print(f"feedback {'filed' if res.status == 'filed' else 'commented'}: {res.url} ({e['id']})")  # O(1)
            elif res.status == "held":  # O(1)
                print(f"feedback held: {res.why} ({e['id']}); it stays untriaged")  # O(1)
            else:  # O(1)
                print(f"feedback kept offline: {res.why} ({e['id']}); the next sl feedback add or session end retries it")  # O(1)
        with queue_lock():  # O(wait)
            sync_marker()  # O(i*w + x)
    return 0  # O(1)


def cmd_add(a: argparse.Namespace) -> int:  # O(i*w) + locked append
    if a.file is not None and a.text is not None:  # O(1)
        print("error: give the text or --file, not both", file=sys.stderr)  # O(1)
        return 2  # O(1)
    if a.file is not None:  # O(1)
        try:  # O(1)
            raw = sys.stdin.read() if a.file == "-" else Path(a.file).read_text(encoding="utf-8")  # O(w)
        except (OSError, ValueError) as e:  # O(1)
            print(f"error: cannot read {a.file} ({e})", file=sys.stderr)  # O(1)
            return 2  # O(1)
    else:  # O(1)
        raw = a.text or ""  # O(w)
    text = scrub_command(raw)  # the secret variable's value is hidden before the text is cut to MAX_TEXT: no quoted value leaks its tail | O(w)
    if not text:  # O(1)
        print("error: feedback text is empty", file=sys.stderr)  # O(1)
        return 2  # O(1)
    if getattr(a, "target", None) is not None or not filing_off():  # O(1)
        import feedback_target  # lazy | O(1)
        key = getattr(a, "target", None) or "superlite"  # a plain add files to the superlite default | O(1)
        try:  # O(1)
            configured = feedback_target.read_targets(home())  # O(t*c)
        except feedback_target.TargetError as e:  # the file exists and cannot be used: the default repo does not apply | O(1)
            asked = {"file_target": scrub(key)} if key != "superlite" else {}  # an explicit target stays on the entry for triage; the repo stays unresolved | O(w)
            entry = new_entry(a.kind, text, a.plan or "", **asked)  # O(w)
            append(home() / "feedback.jsonl", [entry])  # O(w) + fsync
            _emit(a.kind, None)  # O(s)
            print(f"feedback kept offline: cannot use targets file {e} ({entry['id']})")  # O(1)
            return 0  # O(1)
        try:  # O(1)
            tgt = feedback_target.resolve(key, configured,  # O(t*c)
                                          default_repo() if key in (None, "superlite") else None)  # O(1) + spawn
        except feedback_target.TargetError as e:  # O(1)
            if key not in (None, "superlite"):  # O(1)
                print(f"error: {e}", file=sys.stderr)  # O(1)
                return 2  # O(1)
            entry = new_entry(a.kind, text, a.plan or "")  # no repository for superlite: the entry stays in the inbox | O(w)
            append(home() / "feedback.jsonl", [entry])  # O(w) + fsync
            _emit(a.kind, None)  # O(s)
            print(f"feedback kept offline: no repository for superlite; set a superlite target in {home() / 'feedback-targets.json'} ({entry['id']})")  # O(1)
            return 0  # O(1)
        label = tgt.name if feedback_target.is_path_key(key) else key  # a path-shaped key, however it matched, files under the resolved target's name: no path reaches a public title | O(1)
        entry = new_entry(a.kind, text, a.plan or "", file_target=label, file_repo=tgt.repo)  # O(w)
        _emit(a.kind, None)  # O(s)
        return file_new(entry)  # O(p * filing)
    entry = new_entry(a.kind, text, a.plan or "")  # O(w)
    eid = entry["id"]  # O(1)
    append(home() / "feedback.jsonl", [entry])  # O(w) + fsync
    _emit(a.kind, None)  # O(s)
    done = triaged()  # O(x)
    left = sum(1 for e in local_entries() if e["id"] not in done)  # O(i*w)
    print(f"feedback logged: {eid} ({left} untriaged on this machine)")  # O(1)
    return 0  # O(1)


def _vals(entries: Iterable[dict[str, Any]], key: str) -> str:  # O(i)
    return ", ".join(sorted({str(e.get(key) or "?") for e in entries})) or "?"  # O(i log i)


VERSION_RX = re.compile(r"v?(\d+(?:\.\d+)*)")  # O(1)


def version_key(v: str) -> tuple[int, ...]:  # O(len v)
    """The numeric parts of a version (`v1.7.22-dev` -> (1, 7, 22)); () when it has none (`unknown`)."""
    m = VERSION_RX.match(str(v).strip())  # O(len v)
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()  # O(len v)


def _padded(k: tuple[int, ...]) -> tuple[int, ...]:  # O(1)
    return k + (0,) * (3 - len(k))  # `1.6` equals `1.6.0` | O(1)


def all_entries(host_args: Iterable[str] | None) -> list[dict[str, Any]]:  # O(i*w) + h ssh processes
    """Entries of this machine and the hosts, each id once."""
    seen: set[str] = set()  # O(1)
    out: list[dict[str, Any]] = []  # O(1)
    for e in local_entries() + [e for h in hosts(host_args) for e in remote_entries(h)]:  # O(i) iterations
        if e["id"] not in seen:  # O(1)
            seen.add(e["id"])  # O(1)
            out.append(e)  # O(1)
    return out  # O(1)


_SID = re.compile(r"[A-Za-z0-9_-]{1,128}")  # O(1)


def _bound_id(sid: str, base: str) -> str | None:  # the id of the live folder sid's binding names | O(1)
    import state  # lazy | O(1)
    f = state.home() / "sessions" / sid  # O(1)
    lines = f.read_text(encoding="utf-8").splitlines() if f.is_file() else []  # O(1)
    t = os.path.normpath(lines[0].strip()) if lines and os.path.isabs(lines[0].strip()) else ""  # O(1)
    d, name = os.path.split(os.path.dirname(t)) if t and os.path.basename(t) == ".superlite" else ("", "")  # O(1)
    if not (d and os.path.normpath(d) == base and name.endswith(".d") and _SID.fullmatch(name[:-2]) and os.path.isdir(t)):  # O(1)
        return None  # O(1)
    try:  # a missing owner file is unowned; a failed read cannot verify the owner | O(1)
        o = (Path(t) / state.OWNER).read_text(encoding="utf-8").strip() or None  # O(1)
    except FileNotFoundError:  # O(1)
        o = None  # O(1)
    except OSError:  # O(1)
        return None  # O(1)
    return name[:-2] if o in (None, sid) else None  # O(1)


def session_ids(sid: str) -> set[str]:  # sid plus the session's other id from its state binding (#1601); never raises | O(1)
    ids = {sid}  # O(1)
    if not _SID.fullmatch(sid):  # O(1)
        return ids  # O(1)
    try:  # O(1)
        import state  # lazy | O(1)
        base = os.path.abspath(str(state.home() / "sessions"))  # O(1)
    except Exception:  # O(1)
        return ids  # O(1)
    try:  # forward: the folder the binding names | O(1)
        fwd = _bound_id(sid, base)  # O(1)
        if fwd:  # O(1)
            ids.add(fwd)  # O(1)
    except Exception:  # O(1)
        pass  # O(1)
    try:  # backward: the id the session's own folder holds | O(1)
        other = state.owner(state.private_dir(sid))  # O(1)
        if other and _SID.fullmatch(other):  # O(1)
            ids.add(other)  # O(1)
    except Exception:  # O(1)
        pass  # O(1)
    return ids  # O(1)


def cmd_list(a: argparse.Namespace) -> int:  # O(i*w + i log i) + h ssh processes
    if a.since and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.since):  # O(1)
        print("error: --since takes a date YYYY-MM-DD", file=sys.stderr)  # O(1)
        return 2  # O(1)
    sids = session_ids(a.session) if a.session else set()  # O(1)
    es = [e for e in all_entries(a.host)  # O(i)
          if (not a.project or e.get("project") == a.project) and (not a.session or any(isinstance(v, str) and v in sids for v in (e.get("session"), e.get("owner_session"), e.get("root_session"))))
          and (not a.since or str(e.get("date", ""))[:10] >= a.since)]
    es.sort(key=lambda e: (str(e.get("date", "")), str(e["id"])))  # O(i log i)
    done = triaged()  # O(x)
    print(f"feedback list: {len(es)} entries")  # O(1)
    cut = 0  # O(1)
    for e in es:  # O(i) iterations
        text = scrub(e["text"])  # O(w)
        if len(text) > 100:  # O(1)
            text, cut = text[:99] + "…", cut + 1  # O(1)
        print(f"{e['id']}  {e.get('kind', '?')}  {str(e.get('date', '?'))[:10]}  {text}" + ("  (triaged)" if e["id"] in done else ""))  # O(w)
    if cut:  # O(1)
        print(f"next: {cut} of {len(es)} entries cut at 100 characters; sl feedback show <id> [<id> ...] prints an entry in full"  # O(1)
              " (an id prefix works)")
    return 0  # O(1)


def _matches(token: str, entries: dict[str, dict[str, Any]]) -> list[str]:  # O(i)
    """The ids `token` names: itself when it is one, else every id it is a prefix of, sorted."""
    return [token] if token in entries else sorted(i for i in entries if i.startswith(token))  # O(i log i)


def _show_entry(e: dict[str, Any], done: set[str]) -> None:  # O(w)
    head = ("kind", "date", "version")  # O(1)
    print(f"\n## {e['id']}")  # O(1)
    for k in head:  # O(1) iterations
        print(f"- {k}: {scrub(str(e.get(k) or '?'))}")  # O(w)
    print(f"- status: {'triaged' if e['id'] in done else 'untriaged'}")  # O(1)
    for k, v in e.items():  # O(w) iterations
        if k in ("v", "id", "text", *head) or v in (None, ""):  # O(1)
            continue  # O(1)
        print(f"- {k}: {scrub_command(str(v)) if k == 'command' else scrub(str(v))}")  # O(w)
    print("- text:")  # O(1)
    print("\n".join(scrub(ln) for ln in e["text"].splitlines()))  # per line: scrub joins line breaks | O(w)


def cmd_show(a: argparse.Namespace) -> int:  # O(n*i + i*w) + h ssh processes only when an id matches nothing locally
    want = list(dict.fromkeys(t for x in a.ids for t in x.split()))  # O(n)
    if not want:  # O(1)
        print("feedback show: no feedback ids given", file=sys.stderr)  # O(1)
        return 2  # O(1)
    entries: dict[str, dict[str, Any]] = {}  # O(1)
    for e in local_entries():  # O(i) iterations
        entries.setdefault(e["id"], e)  # O(1)
    missing = [t for t in want if not _matches(t, entries)]  # O(n*i)
    hs = hosts(a.host) if missing else []  # O(h)
    remote: dict[str, dict[str, Any]] = {}  # O(1)
    for h in hs:  # O(h) iterations
        for e in remote_entries(h):  # O(i) iterations
            remote.setdefault(e["id"], e)  # O(1)
    found: dict[str, dict[str, Any]] = {}  # O(1)
    errors: list[str] = []  # O(1)
    where = f" (searched hosts: {', '.join(hs)})" if hs else ""  # O(h)
    for t in want:  # O(n) iterations
        pool = remote if t in missing else entries  # O(n)
        ids = _matches(t, pool)  # O(i log i)
        if len(ids) == 1:  # O(1)
            found.setdefault(ids[0], pool[ids[0]])  # O(1)
        elif ids:  # O(1)
            more = f" (+{len(ids) - 5} more)" if len(ids) > 5 else ""  # O(1)
            errors.append(f"ambiguous feedback id {t}: matches {len(ids)} entries: {', '.join(ids[:5])}{more}")  # O(1)
        else:  # O(1)
            errors.append(f"unknown feedback id {t}{where}")  # O(1)
    done = triaged()  # O(x)
    print(f"feedback show: {len(found)} {'entry' if len(found) == 1 else 'entries'}")  # O(1)
    for e in found.values():  # O(n) iterations
        _show_entry(e, done)  # O(w)
    sys.stdout.flush()  # O(1)
    for msg in errors:  # O(n) iterations
        print(f"feedback show: {msg}", file=sys.stderr)  # O(1)
    return 2 if errors else 0  # O(1)


def group_commands(entries: list[dict[str, Any]]) -> list[str]:  # O(i*w)
    """The distinct non-empty refused commands of the entries, scrubbed, in first-seen order (#1398)."""
    return list(dict.fromkeys(c for c in (scrub_command(str(e.get("command") or "")) for e in entries) if c))  # O(i*w)


def _group_json(n: int, g: dict[str, Any], issues: list[dict[str, Any]] | None) -> dict[str, Any]:  # O(w*i + t*w)
    es = g["entries"]  # O(1)
    texts = list(dict.fromkeys(scrub(e["text"]) for e in es))  # O(i*w)
    iss = match_issue(set().union(*(tokens(t) for t in texts)), issues or [])  # O(t*w)
    dates = [str(e.get("date", "?"))[:10] for e in es]  # O(i)
    vals = lambda k: sorted({str(e.get(k) or "?") for e in es})  # O(i log i)
    return {"rank": n, "count": len(es), "kinds": vals("kind"), "versions": sorted(vals("version"), key=lambda v: (version_key(v), v)),  # O(i log i)
            "text": texts[0], "also": texts[1:3], "commands": group_commands(es), "first": min(dates), "last": max(dates), "harness": vals("harness"),
            "projects": vals("project"), "hosts": vals("host"),
            "issue": {"number": iss.get("number"), "title": iss.get("title", "")} if iss else None, "ids": [e["id"] for e in es]}


NO_REPO = "feedback triage: entries name a repository but there is no triage repo; pass --repo OWNER/NAME"  # O(1)


def collect(a: argparse.Namespace) -> dict[str, Any] | None:  # O(i*g*w + i*t*w) + h ssh processes + up to two gh processes
    """The triage's inputs, shared by the text, --json and --brief output: None after a bad --since (one stderr line).
    Keys: total, read (entries after --all and --since), issues (open, None when unread), closed, by_id, groups, held."""
    since = None  # O(1)
    if a.since:  # O(1)
        since = version_key(a.since)  # O(1)
        if not since:  # O(1)
            print("error: --since takes a version such as 1.6.8", file=sys.stderr)  # O(1)
            return None  # O(1)
    entries, seen = [], set()  # O(1)
    done = set() if a.all else triaged()  # O(x)
    pool = list(local_entries())  # O(i*w)
    local_ids = {e["id"] for e in pool}  # only these may resolve a target-only entry with the local targets config | O(i)
    queued = {e["id"] for e in pending_entries()}  # the retry queues file these: one filing owner, so triage leaves them out; held and legacy entries stay | O(i*w + x)
    for h in hosts(a.host):  # O(h) iterations: one ssh call per host reads its inbox and both state files
        snap = remote_state(h)  # O(i*w + x) + spawn
        if snap is None:  # the host is skipped for this run | O(1)
            continue  # O(1)
        pool += snap[0]  # O(i)
        queued |= snap[2]  # that host's retry queue files these | O(i)
        if not a.all:  # O(1)
            done |= snap[1]  # O(x)
    for e in pool:  # O(i) iterations
        if e["id"] not in seen and e["id"] not in done and e["id"] not in queued:  # O(1)
            seen.add(e["id"])  # O(1)
            entries.append(e)  # O(1)
    if since:  # entries of an unknown version stay: they cannot be placed | O(1)
        entries = [e for e in entries if not version_key(e.get("version", "")) or _padded(version_key(e["version"])) >= _padded(since)]  # O(i)
    other: dict[str, list[str]] = {}  # entries held for another repo, by repo | O(1)
    unrouted: dict[str, list[str]] = {}  # entries that name a target but no repo (its targets file was unreadable), by target: no destination is known | O(1)
    if any(e.get("file_target") and not e.get("file_repo") and e["id"] in local_ids for e in entries):  # a local target saved while its targets file was broken: resolve it against the current config | O(i)
        import feedback_target  # lazy | O(1)
        try:  # O(1)
            configured = feedback_target.read_targets(home())  # O(t*c)
        except feedback_target.TargetError:  # still unreadable: the entries stay held | O(1)
            configured = None  # O(1)
        for n, e in enumerate(entries):  # O(i) iterations
            if configured is not None and e["id"] in local_ids and e.get("file_target") and not e.get("file_repo"):  # a remote entry stays held: its own host's config resolves it | O(1)
                try:  # O(1)
                    entries[n] = e | {"file_repo": feedback_target.resolve(str(e["file_target"]), configured, None).repo}  # O(t*c)
                except feedback_target.TargetError:  # unknown target: stays held | O(1)
                    pass  # O(1)
    for e in [e for e in entries if e.get("file_target") and not e.get("file_repo")]:  # O(i)
        unrouted.setdefault(str(e["file_target"]), []).append(e["id"])  # O(1)
    if unrouted:  # O(1)
        gone_t = {i for ids in unrouted.values() for i in ids}  # O(i)
        entries = [e for e in entries if e["id"] not in gone_t]  # O(i)
    if any(e.get("file_repo") for e in entries):  # legacy inboxes spawn no git | O(i)
        repo = a.repo or origin_repo(PLUGIN_ROOT)  # --repo, else superlite's origin; never the working folder's | O(1) + spawn
        if not repo:  # O(1)
            print(NO_REPO, file=sys.stderr)  # O(1)
            return None  # O(1)
        a.repo = repo  # gh matches against the triage repo, not the working folder's | O(1)
        for e in [e for e in entries if e.get("file_repo") and e["file_repo"] != repo]:  # O(i)
            other.setdefault(str(e["file_repo"]), []).append(e["id"])  # O(1)
        gone = {i for ids in other.values() for i in ids}  # O(i)
        entries = [e for e in entries if e["id"] not in gone]  # O(i)
    c: dict[str, Any] = {"total": len(entries), "read": entries, "issues": None, "closed": [], "by_id": {}, "groups": [], "held": [], "other_repo": other, "unrouted": unrouted}  # O(1)
    if not entries:  # O(1)
        return c  # O(1)
    issues = open_issues(a)  # O(t) + spawn
    closed = closed_issues(a) if issues is not None else []  # O(t) + spawn
    known = (issues or []) + closed  # open and recently closed: an id in either is filed | O(t)
    by_id = filed(entries, known) if known else {}  # O(i*t*w)
    groups, held = split_groups([e for e in entries if e["id"] not in by_id])  # O(i*g*w)
    c.update(issues=issues, closed=closed, by_id=by_id, groups=groups, held=held)  # O(1)
    return c  # O(1)


def triage_json(a: argparse.Namespace, c: dict[str, Any]) -> dict[str, Any]:  # O(i*g*w + g*t*w)
    by_id = c["by_id"]  # O(1)
    return {"entries": c["total"], "since": a.since, "issues_read": c["issues"] is not None,  # O(i*g*w)
            "groups": [_group_json(n, g, c["issues"]) for n, g in enumerate(c["groups"], 1)],
            "filed": [{"issue": num, "ids": [k for k in by_id if by_id[k] == num]} for num in sorted(set(by_id.values()))],
            "held": [e["id"] for e in c["held"]], **({"held_other": c["other_repo"]} if c["other_repo"] else {}), **({"held_target": c["unrouted"]} if c["unrouted"] else {})}


def triage_merge(folder: str, repo: str | None = None) -> int:  # O(merge) | reads no inbox and no gh
    import feedback_brief  # lazy: only --merge and --brief load it | O(1)
    lines, errors = feedback_brief.merge(Path(folder), repo, lambda: origin_repo(PLUGIN_ROOT))  # O(merge)
    for err in errors:  # O(e) iterations
        print(f"feedback triage merge: {err}", file=sys.stderr)  # O(1)
    for ln in lines:  # O(l) iterations
        print(ln)  # O(1)
    return 2 if errors else 0  # O(1)


def triage_brief(a: argparse.Namespace, c: dict[str, Any]) -> int:  # O(i*g*w + g*t*w + writes)
    filed_ids = list(c["by_id"])  # O(i)
    if c["total"] and c["issues"] is None:  # covered needs the open issues | O(1)
        print("feedback triage: --brief needs the open issues; pass --issues FILE or --repo OWNER/NAME", file=sys.stderr)  # O(1)
        return 2  # O(1)
    if not c["groups"] and not c["held"]:  # O(1)
        print("feedback triage: no group or held-back entry to brief")  # O(1)
        if filed_ids:  # O(1)
            host = "".join(f" --host {shlex.quote(str(h))}" for h in a.host or [])  # as feedback_brief's merge line | O(h)
            print("filed already: `sl feedback mark " + " ".join(filed_ids) + host + "`")  # O(i)
        return 0  # O(1)
    import feedback_brief  # lazy | O(1)
    import findings  # lazy | O(1)
    import state  # lazy | O(1)
    sd = state.resolve(a.plan).absolute()  # the briefs name paths for workers in any folder; the ./.superlite fallback is relative | O(d)
    entries = [e | {"text": scrub(str(e.get("text") or ""))} | ({"command": scrub_command(str(e["command"]))} if e.get("command") else {})  # O(i*w)
               for e in c["read"]]
    tail = findings.standing_note(sd) + findings.worker_rules(sd)  # O(file)
    folder = feedback_brief.write_folder(sd, {k: v for k, v in triage_json(a, c).items() if k not in ("held_other", "held_target")}, entries, c["issues"], c["closed"], a.brief, tail,  # O(i*w + t*w)
                                       repo=a.repo, hosts=a.host)
    for ln in feedback_brief.brief_lines(folder):  # O(n) iterations
        print(ln)  # O(1)
    return 0  # O(1)


def print_other_repo(other: dict[str, list[str]]) -> None:  # O(r)
    for repo, ids in other.items():  # O(r) iterations
        print(f"next: sl feedback triage --repo {repo}")  # O(1)
        print(f"held for {repo}: {len(ids)} entries (sl feedback show {' '.join(ids)})")  # O(i)


def print_unrouted(unrouted: dict[str, list[str]]) -> None:  # O(r)
    for name, ids in unrouted.items():  # O(r) iterations
        print(f"held for target {name}: {len(ids)} entries, no destination known (sl feedback show {' '.join(ids)})")  # O(i)


def cmd_triage(a: argparse.Namespace) -> int:  # O(i*g*w + g*t*w) + h ssh processes + one gh process
    if a.merge is not None:  # O(1)
        if not a.merge:  # Path("") is the working folder | O(1)
            print("feedback triage: --merge takes a --brief folder", file=sys.stderr)  # O(1)
            return 2  # O(1)
        return triage_merge(a.merge, a.repo)  # O(merge)
    if a.brief is not None and a.brief < 1:  # O(1)
        print("feedback triage: --brief takes a number from 1 on", file=sys.stderr)  # O(1)
        return 2  # O(1)
    c = collect(a)  # O(i*g*w + i*t*w) + spawns
    if c is None:  # O(1)
        return 2  # O(1)
    if a.brief is not None:  # O(1)
        return triage_brief(a, c)  # O(writes)
    total, issues, by_id, groups, held = c["total"], c["issues"], c["by_id"], c["groups"], c["held"]  # O(1)
    if not total:  # O(1)
        if a.json:  # O(1)
            print(json.dumps({"entries": 0, "since": a.since, "issues_read": False, "groups": [], "filed": [], "held": [], **({"held_other": c["other_repo"]} if c["other_repo"] else {}), **({"held_target": c["unrouted"]} if c["unrouted"] else {})}, ensure_ascii=False))  # O(1)
        else:  # O(1)
            print(f"feedback triage: 0 {'' if a.all else 'untriaged '}entries" + (f" since {a.since}" if a.since else "") + ", 0 groups")  # O(1)
            print_other_repo(c["other_repo"])  # O(r)
            print_unrouted(c["unrouted"])  # O(r)
        return 0  # O(1)
    if a.json:  # O(1)
        print(json.dumps(triage_json(a, c), ensure_ascii=False))  # O(i*w)
        return 0  # O(1)
    print(f"feedback triage: {total} {'' if a.all else 'untriaged '}entries" + (f" since {a.since}" if a.since else "")  # O(1)
          + f", {len(groups) + len({by_id[k] for k in by_id})} groups" + (f", {len(held)} held back" if held else ""))
    if by_id:  # O(1)
        for num in sorted(set(by_id.values())):  # O(t) iterations
            ids = [k for k in by_id if by_id[k] == num]  # O(i)
            print(f"\n## filed: #{num}\n- ids: " + " ".join(ids))  # O(i)
        print("\nfiled already: `sl feedback mark " + " ".join(by_id) + (f" --repo {shlex.quote(a.repo)}" if a.repo else "") + "`")  # O(i)
    for n, g in enumerate(groups, 1):  # O(g) iterations
        es = g["entries"]  # O(1)
        texts = list(dict.fromkeys(scrub(e["text"]) for e in es))  # O(i*w) scrub again: older or remote entries
        iss = match_issue(set().union(*(tokens(t) for t in texts)), issues or [])  # O(t*w)
        print(f"\n## {n}. ×{len(es)} {_vals(es, 'kind')}: {texts[0]}")  # O(w)
        print(f"- seen: {min(e.get('date', '?') for e in es)[:10]}..{max(e.get('date', '?') for e in es)[:10]} · versions {_vals(es, 'version')}"  # O(i)
              f" · harness {_vals(es, 'harness')} · projects {_vals(es, 'project')} · hosts {_vals(es, 'host')}")
        if issues is None:  # O(1)
            print("- issue: unmatched (open issues not read): check before filing")  # O(1)
        else:  # O(1)
            print(f"- issue: maybe #{iss.get('number')} {iss.get('title', '')}" if iss else "- issue: none (new)")  # O(1)
        if len(texts) > 1:  # O(1)
            print("- also: " + "; ".join(f'"{t}"' for t in texts[1:3]))  # O(w)
        if cs := group_commands(es):  # O(i*w)
            print("- commands: " + "; ".join(f'"{c}"' for c in cs[:3]) + (f" (+{len(cs) - 3} more)" if len(cs) > 3 else ""))  # O(w)
        print("- ids: " + " ".join(e["id"] for e in es))  # O(i)
    if held:  # O(1)
        print(f"\n## held back: {len(held)} one-off auto entries (an auto group is listed from {AUTO_MIN} entries on)")  # O(1)
        print("- ids: " + " ".join(e["id"] for e in held))  # O(i)
    rp = f" --repo {shlex.quote(a.repo)}" if a.repo else ""  # carried to every step when --repo was given | O(1)
    print(f"\nnext: draft one issue per new group (a comment on a matched one), check drafts with `sl feedback check{rp} <draft>`, "  # O(1)
          f"ask Max to approve the batch, file each with `sl feedback file TITLE --body-file <draft>{rp}` (it refuses private text "
          f"for a public repo), then `sl feedback mark <ids>{rp}` for every group filed, merged or dropped")
    print_other_repo(c["other_repo"])  # O(r)
    print_unrouted(c["unrouted"])  # O(r)
    return 0  # O(1)


def cmd_mark(a: argparse.Namespace) -> int:  # O(x + n + i) + h ssh processes only when an id is unknown locally
    want = [t for x in a.ids for t in x.split()]  # O(n)
    if not want:  # O(1)
        print("feedback mark: no feedback ids given", file=sys.stderr)  # O(1)
        return 2  # O(1)
    prior = triaged()  # O(x)
    known = prior | {e["id"] for e in local_entries()}  # O(x + i*w)
    missing = [t for t in dict.fromkeys(want) if t not in known]  # O(n)
    hs = hosts(a.host) if missing else []  # O(h)
    if missing:  # O(1)
        known |= {e["id"] for h in hs for e in remote_entries(h)}  # O(h*i*w) + h ssh processes
    bad = [t for t in dict.fromkeys(want) if t not in known]  # O(n)
    if bad:  # O(1)
        where = f" (searched hosts: {', '.join(hs)})" if hs else ""  # O(h)
        for t in bad:  # O(n) iterations
            print(f"feedback mark: unknown feedback id {t}{where}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    with filing_lock(float("inf")):  # blocking: the filing path writes the same file | O(wait)
        prior = triaged()  # read again under the lock | O(x)
        f = home() / "feedback-triaged.json"  # O(1)
        ids = sorted(prior | set(want))  # O((x + n) log(x + n))
        _write_json(f, {"ids": ids})  # O(x + n)
    print(f"feedback marked: {len(set(want))} ({len(ids)} triaged in total)")  # O(1)
    return 0  # O(1)


def cmd_check(a: argparse.Namespace) -> int:  # O(privacy check)
    import feedback_privacy  # lazy: --help and the other commands never load it | O(1)
    return feedback_privacy.cmd_check(a)  # O(privacy check)


def cmd_file(a: argparse.Namespace) -> int:  # O(privacy check) + one gh process
    import feedback_privacy  # O(1)
    return feedback_privacy.cmd_file(a)  # O(privacy check) + spawn


def main(argv: Sequence[str] | None = None) -> int:  # O(1) + the subcommand
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])  # O(1)
    sub = ap.add_subparsers(dest="cmd", required=True)  # O(1)
    p = sub.add_parser("add", help="log one finding")  # O(1)
    p.add_argument("text", nargs="?")  # O(1)
    p.add_argument("--file", help="read the text from PATH, or from stdin with -")  # O(1)
    p.add_argument("--kind", choices=KINDS, default="other")  # O(1)
    p.add_argument("--plan")  # O(1)
    p.add_argument("--target", help="feedback target (name, command or path of feedback-targets.json); files on GitHub at once")  # O(1)
    p = sub.add_parser("targets", help="list the feedback targets")  # O(1)
    p.add_argument("--plan", help="accepted and ignored (#336)")  # O(1)
    p = sub.add_parser("retry", help="file the pending entries on GitHub")  # O(1)
    p.add_argument("--quiet", action="store_true", help="print nothing")  # O(1)
    p.add_argument("--plan", help="accepted and ignored (#336)")  # O(1)
    p = sub.add_parser("list", help="list entries of a project, session or date range")  # O(1)
    p.add_argument("--project", help="only entries of this project")  # O(1)
    p.add_argument("--session", help="only entries of this session, of its fleet workers and of its leads' workers (#1424, #1430); also matches the session's other id from its state binding (#1601)")  # O(1)
    p.add_argument("--since", help="only entries from this date on (YYYY-MM-DD)")  # O(1)
    p.add_argument("--host", action="append", help="ssh host whose inbox to read (default: feedback-hosts)")  # O(1)
    p.add_argument("--plan", help="accepted and ignored (#336)")  # O(1)
    p = sub.add_parser("show", help="print entries in full by id or id prefix")  # O(1)
    p.add_argument("ids", nargs="+")  # O(1)
    p.add_argument("--host", action="append", help="ssh host to read for an id not found here (default: feedback-hosts)")  # O(1)
    p.add_argument("--plan", help="accepted and ignored (#336)")  # O(1)
    p = sub.add_parser("triage", help="group and rank untriaged entries")  # O(1)
    p.add_argument("--since", help="only entries of this superlite version on (numeric, such as 1.6.8)")  # O(1)
    x = p.add_mutually_exclusive_group()  # O(1)
    x.add_argument("--json", action="store_true", help="print one JSON object instead of text")  # O(1)
    x.add_argument("--brief", type=int, metavar="N", help="write the triage inputs and N research briefs into a folder of the run (#1511)")  # O(1)
    x.add_argument("--merge", metavar="DIR", help="check and merge the proposals of a --brief folder into merged.json and drafts/ (#1511)")  # O(1)
    p.add_argument("--host", action="append", help="ssh host whose inbox to read (default: feedback-hosts)")  # O(1)
    p.add_argument("--all", action="store_true", help="include triaged entries")  # O(1)
    p.add_argument("--issues", help="JSON file of open issues (number, title) instead of gh")  # O(1)
    p.add_argument("--repo", help="OWNER/NAME for gh (default: origin of superlite's checkout, else of the working folder)")  # O(1)
    p.add_argument("--plan", help="run folder for --brief (default: this session's run); ignored otherwise")  # O(1)
    p = sub.add_parser("mark", help="record entries as triaged")  # O(1)
    p.add_argument("--repo", help="accepted and ignored: the triage repo of the printed next step")  # O(1)
    p.add_argument("ids", nargs="+")  # O(1)
    p.add_argument("--host", action="append", help="ssh host whose inbox may hold the ids (default: feedback-hosts)")  # O(1)
    p.add_argument("--plan", help="accepted and ignored (#336)")  # O(1)
    p = sub.add_parser("check", help="name private text in draft files")  # O(1)
    p.add_argument("files", nargs="+")  # O(1)
    p.add_argument("--repo", help="OWNER/NAME the draft is for")  # O(1)
    p.add_argument("--allow", action="append", help="word that may stay (repeatable)")  # O(1)
    p.add_argument("--plan", help="accepted and ignored (#336)")  # O(1)
    p = sub.add_parser("file", help="check a draft, then file it with gh")  # O(1)
    p.add_argument("title")  # O(1)
    p.add_argument("--body-file", required=True, help="the draft issue body")  # O(1)
    p.add_argument("--repo", help="OWNER/NAME to file in")  # O(1)
    p.add_argument("--allow", action="append", help="word that may stay (repeatable)")  # O(1)
    p.add_argument("--plan", help="accepted and ignored (#336)")  # O(1)
    a = ap.parse_args(argv)  # O(1)
    if isinstance(sys.stdout, io.TextIOWrapper):  # O(1)
        sys.stdout.reconfigure(encoding="utf-8")  # O(1)
    return {"add": cmd_add, "targets": cmd_targets, "retry": cmd_retry, "list": cmd_list, "show": cmd_show, "triage": cmd_triage, "mark": cmd_mark, "check": cmd_check, "file": cmd_file}[a.cmd](a)  # O(1) + the subcommand


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
