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
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shlex
import socket
import subprocess
import io
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Generator, Iterable, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))
from incident import append  # locked append with fsync
if TYPE_CHECKING:
    from feedback_github import Filing

KINDS = ("bug", "slow", "unclear", "repeat", "idea", "other", "auto")  # `auto`: logged by `add_auto`
MAX_TEXT = 500
CLOSED_DAYS = 30  # triage matches entry ids against issues closed within this many days
AUTO_MIN = 2  # an auto group is listed from this many entries on
PLUGIN_ROOT = Path(__file__).resolve().parents[3]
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
HARNESS_ENV = [("CLAUDECODE", "claude-code")]


def home() -> Path:
    return Path(os.environ.get("SUPERLITE_HOME") or Path.home() / ".superlite")


def scrub(text: str) -> str:
    text = " ".join(text.split())
    for rx, repl in SCRUB:
        text = rx.sub(repl, text)
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1] + "…"


def scrub_command(command: str) -> str:
    """`scrub` for a refused command: also hides the value of an upper-case secret variable (`GITHUB_TOKEN=...`)."""
    return scrub(ENV_SECRET.sub(r"\1<secret>", command))


def has_secret(text: str) -> bool:
    """True when `text` holds a credential: a `SCRUB` rule that replaces with `<secret>` matches it, or an upper-case secret variable has a value."""
    return ENV_SECRET.search(text) is not None or any(rx.search(text) for rx, repl in SCRUB if "<secret>" in repl)


def version() -> str:
    try:
        ver: str = json.loads((PLUGIN_ROOT / "package.json").read_text(encoding="utf-8"))["version"]
        return ver
    except (OSError, ValueError, KeyError):
        return "unknown"


def harness() -> str:
    if os.environ.get("SUPERLITE_HARNESS"):
        return os.environ["SUPERLITE_HARNESS"]
    import state  # lazy: keeps the import cost off every feedback command
    profile = state.harness_profile()
    if profile.startswith("t3"):
        return profile
    return next((name for var, name in HARNESS_ENV if os.environ.get(var)), "unknown")


def project(start: str | Path | None = None) -> str:
    """The repository's folder name (a linked worktree's main repository), else the working folder's name."""
    cwd = Path(start or os.getcwd()).resolve()
    for d in (cwd, *cwd.parents):
        git = d / ".git"
        if git.is_dir():
            return d.name
        if git.is_file():
            m = re.match(r"gitdir:\s*(.+)", git.read_text(encoding="utf-8", errors="replace").strip())
            gd: Path | None = (d / m.group(1)).resolve() if m else None  # relative with worktree.useRelativePaths
            return gd.parents[2].name if gd and gd.parent.name == "worktrees" else d.name
    return cwd.name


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


def triaged() -> set[str]:
    f = home() / "feedback-triaged.json"
    try:
        return set(json.loads(f.read_text(encoding="utf-8")).get("ids", []))
    except (OSError, ValueError, AttributeError):
        return set()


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


def remote_state(host: str) -> tuple[list[dict[str, Any]], set[str], set[str]] | None:
    """(entries, ids that host's triaged and filing files cover, ids in that host's retry queue) from one ssh call. A missing
    state file counts as empty; one that exists and cannot be read or is not JSON, or None from the read, skips the host for
    this run with one stderr line naming it."""
    got = remote_fetch(host, REMOTE_FILES)
    if got is None:
        return None
    done: set[str] = set()
    marked: set[str] = set()  # triaged ids and ids with a final filing status, held ones too: no pending entry
    for name in REMOTE_FILES[1:]:
        text = got.get(name, "").strip()
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            data = None
        if not isinstance(data, dict):
            print(f"feedback: host {host} state file {name} unreadable, skipped", file=sys.stderr)
            return None
        if name == "feedback-triaged.json":
            ids = data.get("ids")
            done |= {i for i in ids if isinstance(i, str)} if isinstance(ids, list) else set()
            marked |= done
        else:
            done |= {k for k, v in data.items() if isinstance(v, dict) and v.get("status") in DONE_STATUS}
            marked |= {k for k, v in data.items() if isinstance(v, dict) and v.get("status") in FINAL}
    entries = read_lines(got.get(REMOTE_FILES[0], ""))
    return entries, done, {e["id"] for e in entries if is_pending(e, marked)}


def remote_entries(host: str) -> list[dict[str, Any]]:
    return remote_read(host) or []


def tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9_]+", text.lower()) if len(t) >= 3 and t not in STOP}


SUFFIX = re.compile(r"\s+\((?:rule ([^,()]*)(?:, cwd [^()]*)?|cwd [^()]*)\)\s*$")  # trailing `(rule R, cwd D)`
FLEET = re.compile(r"\s+\(fleet on\)\s*$")


def split_target(target: str) -> tuple[str, str]:
    """(bare target, rule) of a logged rule-block target: the `(rule R, cwd D)` and `(fleet on)` suffixes come off."""
    m = SUFFIX.search(target)
    rule: str = (m.group(1) or "").strip() if m else ""
    bare = target[:m.start()] if m else target
    return FLEET.sub("", bare).strip(), rule


def blocked_path(bare: str) -> str:
    """The first path-like word (has a `/`, no redirect or heredoc mark) of a bare target, quotes and `;` stripped, else ''."""
    for word in bare.split():
        word = word.strip("'\";,")
        if "/" in word and word[0] not in "<>" and not word.startswith("2>"):
            return word
    return ""


def target_pattern(bare: str) -> str:
    """`dir/*` of the blocked path, else the first word of the command: many files in one folder are one pattern."""
    path = blocked_path(bare)
    if path:
        return path.rsplit("/", 1)[0] + "/*"
    return bare.split()[0] if bare.split() else ""


def auto_sig(e: dict[str, Any]) -> tuple[str, ...] | None:
    """(tool, reason) of an auto entry, else None; a rule-block adds (rule, target pattern), so unrelated blocks differ."""
    tool, reason = e.get("tool"), e.get("reason")
    if e.get("kind") != "auto" or not (isinstance(tool, str) and tool and isinstance(reason, str)):
        return None
    if reason != "rule-block":
        return (tool, reason)
    bare, rule = split_target(str(e.get("target") or ""))
    return (tool, reason, rule, target_pattern(bare))


def names_path(text: str, path: str) -> bool:
    """True when `text` holds `path` as a whole path (not inside a longer one)."""
    return bool(path) and re.search(r"(?<![\w./~-])" + re.escape(path) + r"(?![\w/-]|\.\w)", text) is not None


def split_groups(entries: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(listed groups, held-back auto entries). Greedy grouping by word overlap (Jaccard >= 0.5 with a group's first
    entry); largest, then latest, first. Auto entries group by `auto_sig`; a rule-block whose blocked path a hand-written
    group names joins that group; an auto group of fewer than AUTO_MIN entries is held back (a one-off waits)."""
    groups, by_sig, autos = [], {}, []
    ordered = sorted(entries, key=lambda e: e.get("date", ""))
    for e in ordered:
        if auto_sig(e):
            autos.append(e)
            continue
        tk = tokens(e["text"])
        for g in groups:
            union = tk | g["tokens"]
            if union and len(tk & g["tokens"]) / len(union) >= 0.5:
                g["entries"].append(e)
                break
        else:
            groups.append({"tokens": tk, "entries": [e]})
    hand = list(groups)  # the hand-written groups, before any auto group is added
    for e in autos:
        path = blocked_path(split_target(str(e.get("target") or ""))[0]) if e.get("reason") == "rule-block" else ""
        home = next((g for g in hand if path and any(names_path(h["text"], path) for h in g["entries"] if not auto_sig(h))), None)
        if home:
            home["entries"].append(e)
            continue
        sig = auto_sig(e)
        if sig not in by_sig:
            by_sig[sig] = {"tokens": set(), "entries": [], "auto": True}
            groups.append(by_sig[sig])
        by_sig[sig]["entries"].append(e)
    held = sorted((e for g in groups if g.get("auto") and len(g["entries"]) < AUTO_MIN for e in g["entries"]), key=lambda e: e["id"])
    groups = [g for g in groups if not g.get("auto") or len(g["entries"]) >= AUTO_MIN]
    return sorted(groups, key=lambda g: (len(g["entries"]), max(e.get("date", "") for e in g["entries"])), reverse=True), held


def group(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The listed groups of `split_groups`."""
    return split_groups(entries)[0]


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


def open_issues(a: argparse.Namespace) -> list[dict[str, Any]] | None:  # up to two git processes and one gh process (network)
    """Open issues as [{number, title, body, comments}], or None when they could not be read (matching is then unknown, not new)."""
    if a.issues:
        try:
            data = json.loads(Path(a.issues).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            print(f"feedback: cannot read --issues {a.issues} ({e}), issues not matched", file=sys.stderr)
            return None
        return [i for i in data if isinstance(i, dict)] if isinstance(data, list) else None
    repo = _repo(a)
    if not repo:
        print("feedback: no GitHub repository (pass --repo), issues not matched", file=sys.stderr)
        return None
    print(f"feedback: matching against open issues of {repo}", file=sys.stderr)
    cmd = ["gh", "issue", "list", "--repo", repo, "--state", "open", "--json", "number,title,body,comments", "--limit", "300"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, timeout=60)
        if r.returncode == 0:
            return json.loads(r.stdout)
        err = (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1]
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        err = str(e)
    print(f"feedback: gh issue list failed for {repo} ({err}), issues not matched", file=sys.stderr)
    return None


def closed_issues(a: argparse.Namespace) -> list[dict[str, Any]]:
    """Issues closed within CLOSED_DAYS days as [{number, title, body, comments}], so an entry filed in a fixed issue is still
    found (#182). A --issues file is the whole list already; a failing gh gives [] with one stderr line (open ones still match)."""
    repo = None if a.issues else _repo(a)
    if not repo:
        return []
    since = time.strftime("%Y-%m-%d", time.gmtime(time.time() - CLOSED_DAYS * 86400))
    cmd = ["gh", "issue", "list", "--repo", repo, "--state", "closed", "--search", f"closed:>={since}",
           "--json", "number,title,body,comments", "--limit", "300"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, timeout=60)
        if r.returncode == 0:
            data = json.loads(r.stdout)
            return [i for i in data if isinstance(i, dict)] if isinstance(data, list) else []
        err = (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1]
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        err = str(e)
    print(f"feedback: gh issue list (closed) failed for {repo} ({err}), closed issues not matched", file=sys.stderr)
    return []


def owner_session(own: str) -> str:  # the session whose fleet spawned this worker, "" when unknown or `own`; never raises
    if not os.environ.get("SUPERLITE_FLEET_WORKER"):
        return ""
    run = os.environ.get("SUPERLITE_FLEET_PARENT_DIR") or os.environ.get("SUPERLITE_STATE_DIR")
    if not run:
        return ""
    try:
        import fleet_state  # lazy: it imports fcntl
        sid = fleet_state.load(run).get("owner_session")
    except Exception:
        return ""
    return sid if isinstance(sid, str) and sid and sid != own else ""


def root_session(own: str, owner: str) -> str:  # main's session for a batch lead's worker (SUPERLITE_FLEET_ROOT_SESSION), "" when unknown or already `own`/`owner`
    if not os.environ.get("SUPERLITE_FLEET_WORKER"):
        return ""
    sid = os.environ.get("SUPERLITE_FLEET_ROOT_SESSION", "").strip()
    return sid if sid and sid not in (own, owner) else ""


def new_entry(kind: str, text: str, plan: str = "", ver: str = "", **extra: object) -> dict[str, Any]:
    """One inbox entry for already scrubbed text: id, date, host and the run's context; `extra` adds fields."""
    date = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    host = socket.gethostname().split(".")[0]
    eid = hashlib.sha1(f"{host}|{date}|{text}|{time.time_ns()}".encode("utf-8")).hexdigest()[:12]
    session = os.environ.get("SUPERLITE_SESSION_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    owner = owner_session(session)
    root = root_session(session, owner)
    return {"v": 1, "id": eid, "date": date, "host": host, "kind": kind, "text": text, "version": ver or version(),
            "harness": harness(), "project": project(), "session": session, **({"owner_session": owner} if owner else {}),
            **({"root_session": root} if root else {}),
            "plan": Path(plan).name if plan else "", **extra}


def _emit(fkind: str, reason: object) -> None:  # one telemetry line, no text; never raises
    try:
        import telemetry
        telemetry.emit("feedback", fkind=fkind, reason=reason or None)
    except BaseException:
        pass


def add_auto(tool: str, reason: str, target: str, version: str, command: str = "") -> bool:
    """Log one machine-found stop as an entry of kind `auto`, scrubbed like `add` (home paths, e-mail addresses, tokens).
    Called again with the same tool and reason it writes a second entry: triage groups them. False when the tool is empty
    or the inbox cannot be written; never raises. A non-empty `command` (the refused command) is stored as its own field (#1398)."""
    tool, reason, target = scrub(str(tool)), scrub(str(reason)), scrub(str(target))
    if not tool:
        return False
    command = scrub_command(" ".join(str(command or "").split()))
    text = scrub(f"{tool} {reason}" + (f": {target}" if target else ""))
    entry = new_entry("auto", text, ver=scrub(str(version)), tool=tool, reason=reason, target=target,
                      **({"command": command} if command else {}))
    try:
        append(home() / "feedback.jsonl", [entry])
    except OSError:
        return False
    _emit("auto", reason)
    return True


FINAL = ("commented", "filed", "held")  # sidecar statuses that end filing
DONE_STATUS = ("commented", "filed")  # statuses after which an entry is in an issue: a held one is still untriaged


LOCK_WAIT = 5.0  # seconds `add` waits for the filing lock before it keeps the entry offline


def filing_off() -> bool:
    return os.environ.get("SUPERLITE_FEEDBACK_FILING", "").strip().lower() == "off"


def package_repo(folder: str | Path) -> str | None:
    """OWNER/NAME of the GitHub repository in `folder`/package.json (`repository.url`, or a string): an installed copy has no git metadata."""
    try:
        repo = json.loads((Path(folder) / "package.json").read_text(encoding="utf-8")).get("repository")
    except (OSError, ValueError, AttributeError):
        return None
    url = str(repo.get("url", "") if isinstance(repo, dict) else repo or "")
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?\s*$", url) or re.match(r"^(?:github:)?([\w.-]+/[\w.-]+)$", url)
    found: str | None = m.group(1) if m else None
    return found


def default_repo() -> str | None:
    return origin_repo(PLUGIN_ROOT) or package_repo(PLUGIN_ROOT)  # the checkout's origin, else an installed copy's package.json


def filing_map() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads((home() / "feedback-filing.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def _write_json(f: Path, data: object) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data) + "\n", encoding="utf-8")
    tmp.replace(f)


@contextlib.contextmanager
def filing_lock(wait: float, name: str = "feedback-filing.lock") -> Generator[bool]:  # yields False when another process still holds the lock after `wait` seconds (0: no wait)
    path = home() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "ab+") as f:
        got = False
        deadline = time.monotonic() + wait
        while True:
            try:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                got = True
            except ImportError:  # no fcntl: Windows
                import msvcrt
                f.seek(0)
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    got = True
                except OSError:
                    pass
            except OSError:
                pass
            if got or time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        try:
            yield got
        finally:
            if got:
                try:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
                except ImportError:
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def is_pending(e: dict[str, Any], marked: set[str]) -> bool:
    """An entry with a `file_repo`, not of kind `auto`, that no final filing status and no triage mark covers (`marked` holds both kinds of id)."""
    return bool(e.get("file_repo") and e.get("kind") != "auto" and e["id"] not in marked)


def pending_entries() -> list[dict[str, Any]]:
    """Local entries with a `file_repo`, not of kind `auto`, that no final filing status and no triage mark covers."""
    done, sidecar = triaged(), filing_map()
    marked = done | {k for k, v in sidecar.items() if v.get("status") in FINAL}
    return [e for e in local_entries() if is_pending(e, marked)]


def queue_lock() -> contextlib.AbstractContextManager[bool]:  # guards the marker and the inbox append, never a GitHub call
    return filing_lock(float("inf"), "feedback-queue.lock")


def sync_marker() -> None:
    """`<home>/feedback-pending` exists while an entry waits for filing; the session-end hook tests it."""
    marker = home() / "feedback-pending"
    if pending_entries():
        marker.write_text("1\n", encoding="utf-8")
    else:
        marker.unlink(missing_ok=True)
        if pending_entries():  # an add appended after the check above: restore the marker
            marker.write_text("1\n", encoding="utf-8")


def posting_issue(eid: str) -> int | None:
    """The issue a comment post for entry `eid` began on with its result unknown (filing state `posting`), else None."""
    state = filing_map().get(eid, {})
    issue = state.get("issue")
    return issue if state.get("status") == "posting" and isinstance(issue, int) else None


def record_posting(eid: str, repo: str, prefix: str, issue: int) -> None:  # the caller holds the filing lock
    side = filing_map()
    side[eid] = {"status": "posting", "issue": issue, "url": "", "why": "", "repo": repo, "target": prefix or "superlite"}
    _write_json(home() / "feedback-filing.json", side)


def file_one(e: dict[str, Any], retry: bool = False) -> Filing:  # gh processes; records the result in the sidecar and the triaged file
    import feedback_github  # lazy: add_auto and the other commands never load it
    name = str(e.get("file_target") or "superlite")
    res = feedback_github.file_entry(e, str(e["file_repo"]), "" if name == "superlite" else name, retry=retry)
    sidecar = filing_map()
    posting = posting_issue(e["id"])
    sidecar[e["id"]] = {"status": res.status, "url": res.url, "why": res.why, "repo": e["file_repo"], "target": name}
    if res.status == "pending" and posting is not None:  # the post's result stays unknown: the next retry reads that issue's comments first
        sidecar[e["id"]] |= {"status": "posting", "issue": posting}
    _write_json(home() / "feedback-filing.json", sidecar)
    if res.status in ("commented", "filed"):
        _write_json(home() / "feedback-triaged.json", {"ids": sorted(triaged() | {e["id"]})})
    return res


def retry_pending(quiet: bool = False) -> int:  # under the filing lock
    """File the pending entries; the number filed or commented. Another process holding the lock: 0, nothing done."""
    n = 0
    with filing_lock(0) as got:
        if not got:
            return 0
        down: set[str] = set()  # repos whose gh call failed in this run
        for e in pending_entries():
            if e["file_repo"] in down:
                continue  # after a gh failure for a repo, its other entries stay pending with no gh call
            res = file_one(e, retry=True)
            if res.status == "pending":
                down.add(e["file_repo"])
            if res.status in ("commented", "filed"):
                n += 1
            if not quiet:
                print(f"feedback {res.status}: {res.url or res.why} ({e['id']})")
        with queue_lock():  # the empty-queue check and the marker removal never interleave with an add's append
            sync_marker()
    return n


def cmd_retry(a: argparse.Namespace) -> int:
    retry_pending(a.quiet)
    return 0


def cmd_targets(a: argparse.Namespace) -> int:
    import feedback_target  # lazy
    targets = feedback_target.load_targets(home())
    if "superlite" not in targets:
        print(f"superlite {default_repo() or '(no repo)'} (default)")
    for name in sorted(targets):
        print(f"{name} {targets[name].repo}" + (" (default)" if name == "superlite" else ""))
    return 0


def file_new(entry: dict[str, Any]) -> int:  # under the filing lock
    """Append `entry` (it names file_target and file_repo), then file it and every older pending entry; print the new one's result."""
    home().mkdir(parents=True, exist_ok=True)
    marker = home() / "feedback-pending"
    with filing_lock(LOCK_WAIT) as got:  # held across the queue write and the filing: a retry never sees an entry this add is filing
        with queue_lock():  # marker and append, no GitHub call under it
            marker.write_text("1\n", encoding="utf-8")  # the marker first: a crash after the append still leaves it
            append(home() / "feedback.jsonl", [entry])
            if not got:  # another filing runs: the entry stays pending; the marker again, in case a retry removed it before the append
                marker.write_text("1\n", encoding="utf-8")
        if not got:
            print(f"feedback kept offline: another filing runs; the next sl feedback add or session end retries it ({entry['id']})")
            return 0
        down: set[str] = set()  # repos whose gh call failed in this run
        for e in pending_entries():
            if e["file_repo"] in down:
                if e["id"] == entry["id"]:
                    print(f"feedback kept offline: gh failed for {e['file_repo']} in this run ({e['id']}); the next sl feedback add or session end retries it")
                continue
            res = file_one(e, retry=e["id"] != entry["id"])
            if res.status == "pending":
                down.add(e["file_repo"])
            if e["id"] != entry["id"]:
                continue
            if res.status in ("commented", "filed"):
                print(f"feedback {'filed' if res.status == 'filed' else 'commented'}: {res.url} ({e['id']})")
            elif res.status == "held":
                print(f"feedback held: {res.why} ({e['id']}); it stays untriaged")
            else:
                print(f"feedback kept offline: {res.why} ({e['id']}); the next sl feedback add or session end retries it")
        with queue_lock():
            sync_marker()
    return 0


def cmd_add(a: argparse.Namespace) -> int:
    if a.file is not None and a.text is not None:
        print("error: give the text or --file, not both", file=sys.stderr)
        return 2
    if a.file is not None:
        try:
            raw = sys.stdin.read() if a.file == "-" else Path(a.file).read_text(encoding="utf-8")
        except (OSError, ValueError) as e:
            print(f"error: cannot read {a.file} ({e})", file=sys.stderr)
            return 2
    else:
        raw = a.text or ""
    text = scrub_command(raw)  # the secret variable's value is hidden before the text is cut to MAX_TEXT: no quoted value leaks its tail
    if not text:
        print("error: feedback text is empty", file=sys.stderr)
        return 2
    if getattr(a, "target", None) is not None or not filing_off():
        import feedback_target  # lazy
        key = getattr(a, "target", None) or "superlite"  # a plain add files to the superlite default
        try:
            configured = feedback_target.read_targets(home())
        except feedback_target.TargetError as e:  # the file exists and cannot be used: the default repo does not apply
            asked = {"file_target": scrub(key)} if key != "superlite" else {}  # an explicit target stays on the entry for triage; the repo stays unresolved
            entry = new_entry(a.kind, text, a.plan or "", **asked)
            append(home() / "feedback.jsonl", [entry])
            _emit(a.kind, None)
            print(f"feedback kept offline: cannot use targets file {e} ({entry['id']})")
            return 0
        try:
            tgt = feedback_target.resolve(key, configured,
                                          default_repo() if key in (None, "superlite") else None)
        except feedback_target.TargetError as e:
            if key not in (None, "superlite"):
                print(f"error: {e}", file=sys.stderr)
                return 2
            entry = new_entry(a.kind, text, a.plan or "")  # no repository for superlite: the entry stays in the inbox
            append(home() / "feedback.jsonl", [entry])
            _emit(a.kind, None)
            print(f"feedback kept offline: no repository for superlite; set a superlite target in {home() / 'feedback-targets.json'} ({entry['id']})")
            return 0
        label = tgt.name if feedback_target.is_path_key(key) else key  # a path-shaped key, however it matched, files under the resolved target's name: no path reaches a public title
        entry = new_entry(a.kind, text, a.plan or "", file_target=label, file_repo=tgt.repo)
        _emit(a.kind, None)
        return file_new(entry)
    entry = new_entry(a.kind, text, a.plan or "")
    eid = entry["id"]
    append(home() / "feedback.jsonl", [entry])
    _emit(a.kind, None)
    done = triaged()
    left = sum(1 for e in local_entries() if e["id"] not in done)
    print(f"feedback logged: {eid} ({left} untriaged on this machine)")
    return 0


def _vals(entries: Iterable[dict[str, Any]], key: str) -> str:
    return ", ".join(sorted({str(e.get(key) or "?") for e in entries})) or "?"


VERSION_RX = re.compile(r"v?(\d+(?:\.\d+)*)")


def version_key(v: str) -> tuple[int, ...]:
    """The numeric parts of a version (`v1.7.22-dev` -> (1, 7, 22)); () when it has none (`unknown`)."""
    m = VERSION_RX.match(str(v).strip())
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def _padded(k: tuple[int, ...]) -> tuple[int, ...]:
    return k + (0,) * (3 - len(k))  # `1.6` equals `1.6.0`


def all_entries(host_args: Iterable[str] | None) -> list[dict[str, Any]]:
    """Entries of this machine and the hosts, each id once."""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for e in local_entries() + [e for h in hosts(host_args) for e in remote_entries(h)]:
        if e["id"] not in seen:
            seen.add(e["id"])
            out.append(e)
    return out


_SID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def _bound_id(sid: str, base: str) -> str | None:  # the id of the live folder sid's binding names
    import state  # lazy
    f = state.home() / "sessions" / sid
    lines = f.read_text(encoding="utf-8").splitlines() if f.is_file() else []
    t = os.path.normpath(lines[0].strip()) if lines and os.path.isabs(lines[0].strip()) else ""
    d, name = os.path.split(os.path.dirname(t)) if t and os.path.basename(t) == ".superlite" else ("", "")
    if not (d and os.path.normpath(d) == base and name.endswith(".d") and _SID.fullmatch(name[:-2]) and os.path.isdir(t)):
        return None
    try:  # a missing owner file is unowned; a failed read cannot verify the owner
        o = (Path(t) / state.OWNER).read_text(encoding="utf-8").strip() or None
    except FileNotFoundError:
        o = None
    except OSError:
        return None
    return name[:-2] if o in (None, sid) else None


def session_ids(sid: str) -> set[str]:  # sid plus the session's other id from its state binding (#1601); never raises
    ids = {sid}
    if not _SID.fullmatch(sid):
        return ids
    try:
        import state  # lazy
        base = os.path.abspath(str(state.home() / "sessions"))
    except Exception:
        return ids
    try:  # forward: the folder the binding names
        fwd = _bound_id(sid, base)
        if fwd:
            ids.add(fwd)
    except Exception:
        pass
    try:  # backward: the id the session's own folder holds
        other = state.owner(state.private_dir(sid))
        if other and _SID.fullmatch(other):
            ids.add(other)
    except Exception:
        pass
    return ids


def cmd_list(a: argparse.Namespace) -> int:
    if a.since and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.since):
        print("error: --since takes a date YYYY-MM-DD", file=sys.stderr)
        return 2
    sids = session_ids(a.session) if a.session else set()
    es = [e for e in all_entries(a.host)
          if (not a.project or e.get("project") == a.project) and (not a.session or any(isinstance(v, str) and v in sids for v in (e.get("session"), e.get("owner_session"), e.get("root_session"))))
          and (not a.since or str(e.get("date", ""))[:10] >= a.since)]
    es.sort(key=lambda e: (str(e.get("date", "")), str(e["id"])))
    done = triaged()
    print(f"feedback list: {len(es)} entries")
    cut = 0
    for e in es:
        text = scrub(e["text"])
        if len(text) > 100:
            text, cut = text[:99] + "…", cut + 1
        print(f"{e['id']}  {e.get('kind', '?')}  {str(e.get('date', '?'))[:10]}  {text}" + ("  (triaged)" if e["id"] in done else ""))
    if cut:
        print(f"next: {cut} of {len(es)} entries cut at 100 characters; sl feedback show <id> [<id> ...] prints an entry in full"
              " (an id prefix works)")
    return 0


def _matches(token: str, entries: dict[str, dict[str, Any]]) -> list[str]:
    """The ids `token` names: itself when it is one, else every id it is a prefix of, sorted."""
    return [token] if token in entries else sorted(i for i in entries if i.startswith(token))


def _show_entry(e: dict[str, Any], done: set[str]) -> None:
    head = ("kind", "date", "version")
    print(f"\n## {e['id']}")
    for k in head:
        print(f"- {k}: {scrub(str(e.get(k) or '?'))}")
    print(f"- status: {'triaged' if e['id'] in done else 'untriaged'}")
    for k, v in e.items():
        if k in ("v", "id", "text", *head) or v in (None, ""):
            continue
        print(f"- {k}: {scrub_command(str(v)) if k == 'command' else scrub(str(v))}")
    print("- text:")
    print("\n".join(scrub(ln) for ln in e["text"].splitlines()))  # per line: scrub joins line breaks


def cmd_show(a: argparse.Namespace) -> int:  # h ssh processes only when an id matches nothing locally
    want = list(dict.fromkeys(t for x in a.ids for t in x.split()))
    if not want:
        print("feedback show: no feedback ids given", file=sys.stderr)
        return 2
    entries: dict[str, dict[str, Any]] = {}
    for e in local_entries():
        entries.setdefault(e["id"], e)
    missing = [t for t in want if not _matches(t, entries)]
    hs = hosts(a.host) if missing else []
    remote: dict[str, dict[str, Any]] = {}
    for h in hs:
        for e in remote_entries(h):
            remote.setdefault(e["id"], e)
    found: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    where = f" (searched hosts: {', '.join(hs)})" if hs else ""
    for t in want:
        pool = remote if t in missing else entries
        ids = _matches(t, pool)
        if len(ids) == 1:
            found.setdefault(ids[0], pool[ids[0]])
        elif ids:
            more = f" (+{len(ids) - 5} more)" if len(ids) > 5 else ""
            errors.append(f"ambiguous feedback id {t}: matches {len(ids)} entries: {', '.join(ids[:5])}{more}")
        else:
            errors.append(f"unknown feedback id {t}{where}")
    done = triaged()
    print(f"feedback show: {len(found)} {'entry' if len(found) == 1 else 'entries'}")
    for e in found.values():
        _show_entry(e, done)
    sys.stdout.flush()
    for msg in errors:
        print(f"feedback show: {msg}", file=sys.stderr)
    return 2 if errors else 0


def group_commands(entries: list[dict[str, Any]]) -> list[str]:
    """The distinct non-empty refused commands of the entries, scrubbed, in first-seen order (#1398)."""
    return list(dict.fromkeys(c for c in (scrub_command(str(e.get("command") or "")) for e in entries) if c))


def _group_json(n: int, g: dict[str, Any], issues: list[dict[str, Any]] | None) -> dict[str, Any]:
    es = g["entries"]
    texts = list(dict.fromkeys(scrub(e["text"]) for e in es))
    iss = match_issue(set().union(*(tokens(t) for t in texts)), issues or [])
    dates = [str(e.get("date", "?"))[:10] for e in es]
    vals = lambda k: sorted({str(e.get(k) or "?") for e in es})
    return {"rank": n, "count": len(es), "kinds": vals("kind"), "versions": sorted(vals("version"), key=lambda v: (version_key(v), v)),
            "text": texts[0], "also": texts[1:3], "commands": group_commands(es), "first": min(dates), "last": max(dates), "harness": vals("harness"),
            "projects": vals("project"), "hosts": vals("host"),
            "issue": {"number": iss.get("number"), "title": iss.get("title", "")} if iss else None, "ids": [e["id"] for e in es]}


NO_REPO = "feedback triage: entries name a repository but there is no triage repo; pass --repo OWNER/NAME"


def collect(a: argparse.Namespace) -> dict[str, Any] | None:  # h ssh processes + up to two gh processes
    """The triage's inputs, shared by the text, --json and --brief output: None after a bad --since (one stderr line).
    Keys: total, read (entries after --all and --since), issues (open, None when unread), closed, by_id, groups, held."""
    since = None
    if a.since:
        since = version_key(a.since)
        if not since:
            print("error: --since takes a version such as 1.6.8", file=sys.stderr)
            return None
    entries, seen = [], set()
    done = set() if a.all else triaged()
    pool = list(local_entries())
    local_ids = {e["id"] for e in pool}  # only these may resolve a target-only entry with the local targets config
    queued = {e["id"] for e in pending_entries()}  # the retry queues file these: one filing owner, so triage leaves them out; held and legacy entries stay
    for h in hosts(a.host):  # iterations: one ssh call per host reads its inbox and both state files
        snap = remote_state(h)
        if snap is None:  # the host is skipped for this run
            continue
        pool += snap[0]
        queued |= snap[2]  # that host's retry queue files these
        if not a.all:
            done |= snap[1]
    for e in pool:
        if e["id"] not in seen and e["id"] not in done and e["id"] not in queued:
            seen.add(e["id"])
            entries.append(e)
    if since:  # entries of an unknown version stay: they cannot be placed
        entries = [e for e in entries if not version_key(e.get("version", "")) or _padded(version_key(e["version"])) >= _padded(since)]
    other: dict[str, list[str]] = {}  # entries held for another repo, by repo
    unrouted: dict[str, list[str]] = {}  # entries that name a target but no repo (its targets file was unreadable), by target: no destination is known
    if any(e.get("file_target") and not e.get("file_repo") and e["id"] in local_ids for e in entries):  # a local target saved while its targets file was broken: resolve it against the current config
        import feedback_target  # lazy
        try:
            configured = feedback_target.read_targets(home())
        except feedback_target.TargetError:  # still unreadable: the entries stay held
            configured = None
        for n, e in enumerate(entries):
            if configured is not None and e["id"] in local_ids and e.get("file_target") and not e.get("file_repo"):  # a remote entry stays held: its own host's config resolves it
                try:
                    entries[n] = e | {"file_repo": feedback_target.resolve(str(e["file_target"]), configured, None).repo}
                except feedback_target.TargetError:  # unknown target: stays held
                    pass
    for e in [e for e in entries if e.get("file_target") and not e.get("file_repo")]:
        unrouted.setdefault(str(e["file_target"]), []).append(e["id"])
    if unrouted:
        gone_t = {i for ids in unrouted.values() for i in ids}
        entries = [e for e in entries if e["id"] not in gone_t]
    if any(e.get("file_repo") for e in entries):  # legacy inboxes spawn no git
        repo = a.repo or origin_repo(PLUGIN_ROOT)  # --repo, else superlite's origin; never the working folder's
        if not repo:
            print(NO_REPO, file=sys.stderr)
            return None
        a.repo = repo  # gh matches against the triage repo, not the working folder's
        for e in [e for e in entries if e.get("file_repo") and e["file_repo"] != repo]:
            other.setdefault(str(e["file_repo"]), []).append(e["id"])
        gone = {i for ids in other.values() for i in ids}
        entries = [e for e in entries if e["id"] not in gone]
    c: dict[str, Any] = {"total": len(entries), "read": entries, "issues": None, "closed": [], "by_id": {}, "groups": [], "held": [], "other_repo": other, "unrouted": unrouted}
    if not entries:
        return c
    issues = open_issues(a)
    closed = closed_issues(a) if issues is not None else []
    known = (issues or []) + closed  # open and recently closed: an id in either is filed
    by_id = filed(entries, known) if known else {}
    groups, held = split_groups([e for e in entries if e["id"] not in by_id])
    c.update(issues=issues, closed=closed, by_id=by_id, groups=groups, held=held)
    return c


def triage_json(a: argparse.Namespace, c: dict[str, Any]) -> dict[str, Any]:
    by_id = c["by_id"]
    return {"entries": c["total"], "since": a.since, "issues_read": c["issues"] is not None,
            "groups": [_group_json(n, g, c["issues"]) for n, g in enumerate(c["groups"], 1)],
            "filed": [{"issue": num, "ids": [k for k in by_id if by_id[k] == num]} for num in sorted(set(by_id.values()))],
            "held": [e["id"] for e in c["held"]], **({"held_other": c["other_repo"]} if c["other_repo"] else {}), **({"held_target": c["unrouted"]} if c["unrouted"] else {})}


def triage_merge(folder: str, repo: str | None = None) -> int:  # reads no inbox and no gh
    import feedback_brief  # lazy: only --merge and --brief load it
    lines, errors = feedback_brief.merge(Path(folder), repo, lambda: origin_repo(PLUGIN_ROOT))
    for err in errors:
        print(f"feedback triage merge: {err}", file=sys.stderr)
    for ln in lines:
        print(ln)
    return 2 if errors else 0


def triage_brief(a: argparse.Namespace, c: dict[str, Any]) -> int:
    filed_ids = list(c["by_id"])
    if c["total"] and c["issues"] is None:  # covered needs the open issues
        print("feedback triage: --brief needs the open issues; pass --issues FILE or --repo OWNER/NAME", file=sys.stderr)
        return 2
    if not c["groups"] and not c["held"]:
        print("feedback triage: no group or held-back entry to brief")
        if filed_ids:
            host = "".join(f" --host {shlex.quote(str(h))}" for h in a.host or [])  # as feedback_brief's merge line
            print("filed already: `sl feedback mark " + " ".join(filed_ids) + host + "`")
        return 0
    import feedback_brief  # lazy
    import findings  # lazy
    import state  # lazy
    sd = state.resolve(a.plan).absolute()  # the briefs name paths for workers in any folder; the ./.superlite fallback is relative
    entries = [e | {"text": scrub(str(e.get("text") or ""))} | ({"command": scrub_command(str(e["command"]))} if e.get("command") else {})
               for e in c["read"]]
    tail = findings.standing_note(sd) + findings.worker_rules(sd)
    folder = feedback_brief.write_folder(sd, {k: v for k, v in triage_json(a, c).items() if k not in ("held_other", "held_target")}, entries, c["issues"], c["closed"], a.brief, tail,
                                       repo=a.repo, hosts=a.host)
    for ln in feedback_brief.brief_lines(folder):
        print(ln)
    return 0


def print_other_repo(other: dict[str, list[str]]) -> None:
    for repo, ids in other.items():
        print(f"next: sl feedback triage --repo {repo}")
        print(f"held for {repo}: {len(ids)} entries (sl feedback show {' '.join(ids)})")


def print_unrouted(unrouted: dict[str, list[str]]) -> None:
    for name, ids in unrouted.items():
        print(f"held for target {name}: {len(ids)} entries, no destination known (sl feedback show {' '.join(ids)})")


def cmd_triage(a: argparse.Namespace) -> int:
    if a.merge is not None:
        if not a.merge:  # Path("") is the working folder
            print("feedback triage: --merge takes a --brief folder", file=sys.stderr)
            return 2
        return triage_merge(a.merge, a.repo)
    if a.brief is not None and a.brief < 1:
        print("feedback triage: --brief takes a number from 1 on", file=sys.stderr)
        return 2
    c = collect(a)
    if c is None:
        return 2
    if a.brief is not None:
        return triage_brief(a, c)
    total, issues, by_id, groups, held = c["total"], c["issues"], c["by_id"], c["groups"], c["held"]
    if not total:
        if a.json:
            print(json.dumps({"entries": 0, "since": a.since, "issues_read": False, "groups": [], "filed": [], "held": [], **({"held_other": c["other_repo"]} if c["other_repo"] else {}), **({"held_target": c["unrouted"]} if c["unrouted"] else {})}, ensure_ascii=False))
        else:
            print(f"feedback triage: 0 {'' if a.all else 'untriaged '}entries" + (f" since {a.since}" if a.since else "") + ", 0 groups")
            print_other_repo(c["other_repo"])
            print_unrouted(c["unrouted"])
        return 0
    if a.json:
        print(json.dumps(triage_json(a, c), ensure_ascii=False))
        return 0
    print(f"feedback triage: {total} {'' if a.all else 'untriaged '}entries" + (f" since {a.since}" if a.since else "")
          + f", {len(groups) + len({by_id[k] for k in by_id})} groups" + (f", {len(held)} held back" if held else ""))
    if by_id:
        for num in sorted(set(by_id.values())):
            ids = [k for k in by_id if by_id[k] == num]
            print(f"\n## filed: #{num}\n- ids: " + " ".join(ids))
        print("\nfiled already: `sl feedback mark " + " ".join(by_id) + (f" --repo {shlex.quote(a.repo)}" if a.repo else "") + "`")
    for n, g in enumerate(groups, 1):
        es = g["entries"]
        texts = list(dict.fromkeys(scrub(e["text"]) for e in es))  # scrub again: older or remote entries
        iss = match_issue(set().union(*(tokens(t) for t in texts)), issues or [])
        print(f"\n## {n}. ×{len(es)} {_vals(es, 'kind')}: {texts[0]}")
        print(f"- seen: {min(e.get('date', '?') for e in es)[:10]}..{max(e.get('date', '?') for e in es)[:10]} · versions {_vals(es, 'version')}"
              f" · harness {_vals(es, 'harness')} · projects {_vals(es, 'project')} · hosts {_vals(es, 'host')}")
        if issues is None:
            print("- issue: unmatched (open issues not read): check before filing")
        else:
            print(f"- issue: maybe #{iss.get('number')} {iss.get('title', '')}" if iss else "- issue: none (new)")
        if len(texts) > 1:
            print("- also: " + "; ".join(f'"{t}"' for t in texts[1:3]))
        if cs := group_commands(es):
            print("- commands: " + "; ".join(f'"{c}"' for c in cs[:3]) + (f" (+{len(cs) - 3} more)" if len(cs) > 3 else ""))
        print("- ids: " + " ".join(e["id"] for e in es))
    if held:
        print(f"\n## held back: {len(held)} one-off auto entries (an auto group is listed from {AUTO_MIN} entries on)")
        print("- ids: " + " ".join(e["id"] for e in held))
    rp = f" --repo {shlex.quote(a.repo)}" if a.repo else ""  # carried to every step when --repo was given
    print(f"\nnext: draft one issue per new group (a comment on a matched one), check drafts with `sl feedback check{rp} <draft>`, "
          f"ask Max to approve the batch, file each with `sl feedback file TITLE --body-file <draft>{rp}` (it refuses private text "
          f"for a public repo), then `sl feedback mark <ids>{rp}` for every group filed, merged or dropped")
    print_other_repo(c["other_repo"])
    print_unrouted(c["unrouted"])
    return 0


def cmd_mark(a: argparse.Namespace) -> int:  # h ssh processes only when an id is unknown locally
    want = [t for x in a.ids for t in x.split()]
    if not want:
        print("feedback mark: no feedback ids given", file=sys.stderr)
        return 2
    prior = triaged()
    known = prior | {e["id"] for e in local_entries()}
    missing = [t for t in dict.fromkeys(want) if t not in known]
    hs = hosts(a.host) if missing else []
    if missing:
        known |= {e["id"] for h in hs for e in remote_entries(h)}
    bad = [t for t in dict.fromkeys(want) if t not in known]
    if bad:
        where = f" (searched hosts: {', '.join(hs)})" if hs else ""
        for t in bad:
            print(f"feedback mark: unknown feedback id {t}{where}", file=sys.stderr)
        return 2
    with filing_lock(float("inf")):  # blocking: the filing path writes the same file
        prior = triaged()  # read again under the lock
        f = home() / "feedback-triaged.json"
        ids = sorted(prior | set(want))
        _write_json(f, {"ids": ids})
    print(f"feedback marked: {len(set(want))} ({len(ids)} triaged in total)")
    return 0


def cmd_check(a: argparse.Namespace) -> int:
    import feedback_privacy  # lazy: --help and the other commands never load it
    return feedback_privacy.cmd_check(a)


def cmd_file(a: argparse.Namespace) -> int:
    import feedback_privacy
    return feedback_privacy.cmd_file(a)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add", help="log one finding")
    p.add_argument("text", nargs="?")
    p.add_argument("--file", help="read the text from PATH, or from stdin with -")
    p.add_argument("--kind", choices=KINDS, default="other")
    p.add_argument("--plan")
    p.add_argument("--target", help="feedback target (name, command or path of feedback-targets.json); files on GitHub at once")
    p = sub.add_parser("targets", help="list the feedback targets")
    p.add_argument("--plan", help="accepted and ignored (#336)")
    p = sub.add_parser("retry", help="file the pending entries on GitHub")
    p.add_argument("--quiet", action="store_true", help="print nothing")
    p.add_argument("--plan", help="accepted and ignored (#336)")
    p = sub.add_parser("list", help="list entries of a project, session or date range")
    p.add_argument("--project", help="only entries of this project")
    p.add_argument("--session", help="only entries of this session, of its fleet workers and of its leads' workers (#1424, #1430); also matches the session's other id from its state binding (#1601)")
    p.add_argument("--since", help="only entries from this date on (YYYY-MM-DD)")
    p.add_argument("--host", action="append", help="ssh host whose inbox to read (default: feedback-hosts)")
    p.add_argument("--plan", help="accepted and ignored (#336)")
    p = sub.add_parser("show", help="print entries in full by id or id prefix")
    p.add_argument("ids", nargs="+")
    p.add_argument("--host", action="append", help="ssh host to read for an id not found here (default: feedback-hosts)")
    p.add_argument("--plan", help="accepted and ignored (#336)")
    p = sub.add_parser("triage", help="group and rank untriaged entries")
    p.add_argument("--since", help="only entries of this superlite version on (numeric, such as 1.6.8)")
    x = p.add_mutually_exclusive_group()
    x.add_argument("--json", action="store_true", help="print one JSON object instead of text")
    x.add_argument("--brief", type=int, metavar="N", help="write the triage inputs and N research briefs into a folder of the run (#1511)")
    x.add_argument("--merge", metavar="DIR", help="check and merge the proposals of a --brief folder into merged.json and drafts/ (#1511)")
    p.add_argument("--host", action="append", help="ssh host whose inbox to read (default: feedback-hosts)")
    p.add_argument("--all", action="store_true", help="include triaged entries")
    p.add_argument("--issues", help="JSON file of open issues (number, title) instead of gh")
    p.add_argument("--repo", help="OWNER/NAME for gh (default: origin of superlite's checkout, else of the working folder)")
    p.add_argument("--plan", help="run folder for --brief (default: this session's run); ignored otherwise")
    p = sub.add_parser("mark", help="record entries as triaged")
    p.add_argument("--repo", help="accepted and ignored: the triage repo of the printed next step")
    p.add_argument("ids", nargs="+")
    p.add_argument("--host", action="append", help="ssh host whose inbox may hold the ids (default: feedback-hosts)")
    p.add_argument("--plan", help="accepted and ignored (#336)")
    p = sub.add_parser("check", help="name private text in draft files")
    p.add_argument("files", nargs="+")
    p.add_argument("--repo", help="OWNER/NAME the draft is for")
    p.add_argument("--allow", action="append", help="word that may stay (repeatable)")
    p.add_argument("--plan", help="accepted and ignored (#336)")
    p = sub.add_parser("file", help="check a draft, then file it with gh")
    p.add_argument("title")
    p.add_argument("--body-file", required=True, help="the draft issue body")
    p.add_argument("--repo", help="OWNER/NAME to file in")
    p.add_argument("--allow", action="append", help="word that may stay (repeatable)")
    p.add_argument("--plan", help="accepted and ignored (#336)")
    a = ap.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    return {"add": cmd_add, "targets": cmd_targets, "retry": cmd_retry, "list": cmd_list, "show": cmd_show, "triage": cmd_triage, "mark": cmd_mark, "check": cmd_check, "file": cmd_file}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
