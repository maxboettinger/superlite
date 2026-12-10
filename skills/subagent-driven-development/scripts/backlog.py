#!/usr/bin/env python3
"""sl backlog: status, plan (triage worker proposes batches, or plan --proposal FILE applies a kept or repaired proposal through the same checks, no worker; over-long question texts are shortened and named; a plan clears the ship approval and lists left-out issues), decide (Max's answers; decide --print --batch cuts a lead's question like plan), skip <issue>, plan --jql/--issues reads a Jira backlog through acli, plan --issues also pins GitHub numbers (362,#433), issues an earlier cap left out are ranked first and named in the brief (#433), park <batch> --reason R (--after B2 resumes it once B2 shipped, #1365); a plan refused by planned or parked batches names --reset, and status with no batch open ends with next: sl backlog plan (#369); a plan records its round, status counts the shipped batches of earlier rounds in one line and status --all lists them (#406); start|wait|run|answer and ship are routed; plan --issues X --add plans an urgent issue next to open batches and keeps running ones and the ship approval (#505); start --note FILE stores a standing note every lead brief carries (#504); note FILE (#1113) stores or clears it and starts no batch; tell B --text T messages a running lead (#487); decide --file records who answered (by: user, main or a per-question map, #477) and decide --approve-ship --source prompt records an approval the user's prompt gave; skip also takes an issue out of a parked batch and stops a parked batch's lead once it is empty (#506); plan accepts the triage worker's own proposal (any batch id, depends on open batches, topic case slugged and named, #583), plans one pinned issue that names tracked files without a worker, and with --add prints only the batches it added and keeps the ship approval even when no batch is open (#583, #584); plan leaves out issues already shipped (a shipped batch, or a merged subject on the default branch; a pinned one is planned anyway), reads Jira keys the search missed by key, and status refreshes OPEN markers in one tracker query (#585); unskip <issue> and reset B [--discard] undo a skip and a started batch, --help lists every subcommand, a status with only parked batches ends with next:, decide --file takes the one answer rule (a label, or a label plus a note) and a pinned skipped issue names unskip, and plan offers sl backlog ship B done --pr N for a batch whose issues a merged PR already names (#586); a file two batches only append to (append_only) shows an overlap line without a hold, and `notes B` prints a batch's notes through ship (#602); plan --issues reads a pinned GitHub issue the lagging open-issue list misses by number, plans the found pins and prints a not-found line for the rest beside the batch table (#776); decide --print --batch B falls back to B's open plan questions when B has no lead question.json (#1073); plan reads issues from origin's repository (#1306); add B <issues> (main only) adds issues to an unshipped batch (#1389); owed lists the round's unverified items, left-undone steps and follow-ups; owed --filed ID=KEY marks one filed (#1389); followups drafts each open follow-up as an issue (privacy lint, --file files and marks it, #1411); owed --drop ID --reason R closes an item without an issue and --filed takes several ID=KEY pairs (#1411); owed --done also marks an unverified step verified (#1615)."""
# Complexity notation: i = open issues, b = batches, q = questions
from __future__ import annotations  # O(1)
import argparse  # O(1)
import copy  # O(1)
import json  # O(1)
import os  # O(1)
import re  # O(1)
import shlex  # O(1)
import shutil  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import time  # O(1)
from collections.abc import Set as AbstractSet  # O(1)
from datetime import datetime, timezone  # O(1)
from pathlib import Path  # O(1)
from collections.abc import Callable  # O(1)
from types import ModuleType  # O(1)
from typing import Any  # O(1)

TRUSTED = ("OWNER", "MEMBER", "COLLABORATOR")  # O(1)
MAX_BATCHES = 7  # O(1)
ISSUE_LIMIT = 200  # O(1)
ROUTED = ("start", "wait", "run", "answer", "tell")  # O(1)
KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-[1-9][0-9]*$")  # O(1)
GH_RE = re.compile(r"^#?[1-9][0-9]*$")  # O(1)
CAP_RE = re.compile(r"^not (?:planned \(cap\)|triaged \(\d+ cap\))$")  # O(1)
ACLI_TIMEOUT = 300  # O(1)
BLOCKS = ("paragraph", "heading", "codeBlock", "blockquote", "listItem", "tableRow", "panel", "rule")  # O(1)
MAX_DEPTH = 100  # O(1)


def _root() -> Path:
    import backlog_state as bs  # O(1)
    return bs.main_root(Path.cwd())  # O(1)


TEST_CMD = Path(".superlite") / "test-cmd.json"  # O(1)


def seed_test_cmd(root: Path, wt: Path) -> bool:
    """Copy the main checkout's .superlite/test-cmd.json into a new lead worktree (#334).

    Only when the main checkout has the file and the worktree has none (a lead's own file is kept).
    On True, backlog_run.cmd_start calls testcmd.record_seed(wt), which writes the copied bytes to the
    worktree's .superlite/test-cmd.seeded, so an unedited copy follows the main checkout's file (#638).
    A failed copy prints one stderr line and returns False; `backlog start` goes on."""
    src, dst = Path(root) / TEST_CMD, Path(wt) / TEST_CMD  # O(1)
    if not src.is_file() or os.path.lexists(dst):  # O(1)
        return False  # O(1)
    try:  # O(1)
        dst.parent.mkdir(parents=True, exist_ok=True)  # O(1)
        shutil.copyfile(src, dst)  # O(size)
    except OSError as e:  # O(1)
        print(f"test-cmd.json not seeded into {wt}: {e}", file=sys.stderr)  # O(1)
        return False  # O(1)
    return True  # O(1)


ISSUES_JQ = (".[] | select(has(\"pull_request\") | not) | {number, title, body, author: {login: .user.login}, "
             "authorAssociation: .author_association}")
ISSUE_JQ = '{number, title, body, author: {login: .user.login}, authorAssociation: .author_association, state, pull: has("pull_request")}'
BODY_LIMIT = 4000  # characters of one issue body kept in the triage brief


def _body(s: object) -> str:
    s = str(s or "")
    return s if len(s) <= BODY_LIMIT else s[:BODY_LIMIT] + "\n[truncated]"


def _gh(args: list[str]) -> object:
    try:  # O(1)
        r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120)  # O(network)
        if r.returncode:  # O(1)
            raise RuntimeError(f"gh {' '.join(args[:2])} failed: {(r.stderr or '').strip()[:200]}")  # O(1)
        if "--paginate" in args:  # O(1): --jq output is one JSON object per line
            return [json.loads(x) for x in r.stdout.splitlines() if x.strip()]  # O(size)
        return json.loads(r.stdout)  # O(size)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:  # O(1)
        raise RuntimeError(f"gh {' '.join(args[:2])} failed: {e}") from None  # O(1)


def _acli(args: list[str]) -> object:
    name = " ".join(args[:3])  # O(1)
    try:  # O(1)
        r = subprocess.run(["acli", *args], capture_output=True, text=True, timeout=ACLI_TIMEOUT)  # O(network)
    except FileNotFoundError:  # O(1)
        raise RuntimeError("acli not found: install the Atlassian CLI and run `acli jira auth login`") from None  # O(1)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:  # O(1) ValueError: output not decodable
        raise RuntimeError(f"acli {name} failed: {e}") from None  # O(1)
    if r.returncode:  # O(1)
        msg = " ".join(re.sub(r"^[✗\s]+", "", (r.stderr or r.stdout or "").strip()).split())[:200]  # O(len)
        raise RuntimeError(f"acli {name} failed: {msg}")  # O(1)
    try:  # O(1)
        return json.loads(r.stdout)  # O(size)
    except (ValueError, RecursionError):  # O(1)
        raise RuntimeError(f"acli {name} gave no JSON") from None  # O(1)


def adf_text(node: object) -> str:
    """Plain text of an Atlassian Document Format value; iterative, nodes deeper than MAX_DEPTH are dropped."""
    out: list[Any] = []  # O(1)
    stack: list[Any] = [(node, 0)]  # O(1)
    while stack:  # O(nodes)
        n, depth = stack.pop()  # O(1)
        if isinstance(n, str):  # O(1)
            out.append(n)  # O(1)
            continue  # O(1)
        if not isinstance(n, dict) or depth > MAX_DEPTH:  # O(1)
            continue  # O(1)
        t, at = n.get("type"), n.get("attrs")  # O(1)
        at = at if isinstance(at, dict) else {}  # O(1)
        if t == "text":  # O(1)
            out.append(n.get("text") if isinstance(n.get("text"), str) else "")  # O(1)
        elif t == "hardBreak":  # O(1)
            out.append("\n")  # O(1)
        elif t == "mention":  # O(1)
            out.append(str(at.get("text") or ""))  # O(1)
        elif t == "emoji":  # O(1)
            out.append(str(at.get("text") or at.get("shortName") or ""))  # O(1)
        elif t in ("inlineCard", "blockCard"):  # O(1)
            out.append(str(at.get("url") or ""))  # O(1)
        else:  # O(1)
            kids = n.get("content") if isinstance(n.get("content"), list) else []  # O(1)
            if t in BLOCKS:  # O(1)
                stack.append(("\n", depth))  # O(1)
            stack.extend((k, depth + 1) for k in reversed(kids))  # O(kids)
            if t == "listItem":  # O(1)
                stack.append(("- ", depth))  # O(1)
    return re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()  # O(len)


def jira_keys(text: str) -> list[str]:
    keys: list[str] = []  # O(1)
    for item in re.split(r"[,\s]+", text or ""):  # O(len)
        if not item:  # O(1)
            continue  # O(1)
        if not KEY_RE.fullmatch(item.upper()):  # O(1)
            raise ValueError(f"not a Jira key: {item}")  # O(1)
        if item.upper() not in keys:  # O(keys)
            keys.append(item.upper())  # O(1)
    return keys  # O(1)


def pin_list(text: str) -> tuple[bool, list[Any]]:
    """--issues list: (False, [GitHub numbers]) or (True, [Jira keys]); the first item picks the source."""
    items = [x for x in re.split(r"[,\s]+", text or "") if x]  # O(len)
    if not items:  # O(1)
        return False, []  # O(1)
    if GH_RE.fullmatch(items[0]):  # O(1)
        nums: list[Any] = []  # O(1)
        for item in items:  # O(len)
            if not GH_RE.fullmatch(item):  # O(1)
                raise ValueError(f"not a GitHub issue number: {item}")  # O(1)
            if int(item.lstrip("#")) not in nums:  # O(nums)
                nums.append(int(item.lstrip("#")))  # O(1)
        return False, nums  # O(1)
    if KEY_RE.fullmatch(items[0].upper()):  # O(1)
        return True, jira_keys(text)  # O(len)
    raise ValueError(f"not a GitHub issue number or Jira key: {items[0]}")  # O(1)


SLUG_PART = re.compile(r"[A-Za-z0-9_.-]+")  # O(1)
ORIGIN_RE = re.compile(r"(?:[a-z][a-z0-9+.-]*://(?:[^@/]*@)?([^/:]+)(?::\d+)?/|(?:[^@/:]*@)?([^/:]+):(?!//))(.+)", re.I)  # O(1) scheme://[user@]host[:port]/path, or scp's [user@]host:path


def origin_slug(root: Path) -> str | None:
    """owner/name of origin when it is a github.com remote, else None (#1306)."""
    try:  # O(1)
        r = subprocess.run(["git", "-C", str(root), "remote", "get-url", "origin"], capture_output=True, text=True, timeout=10)  # O(1)
    except (OSError, ValueError, subprocess.SubprocessError):  # O(1) ValueError: a URL that does not decode
        return None  # O(1)
    url = r.stdout.strip() if r.returncode == 0 else ""  # O(1)
    m = ORIGIN_RE.fullmatch(url)  # O(len)
    if not m or (m.group(1) or m.group(2)).lower() != "github.com" or url.lower().startswith("file:"):  # O(1)
        return None  # O(1)
    path: str = m.group(3)  # O(1)
    path = path[:-1] if path.endswith("/") else path  # O(1)
    path = path[:-4] if path.endswith(".git") else path  # O(1)
    parts = path.split("/")  # O(len)
    if len(parts) != 2 or any(not SLUG_PART.fullmatch(x) or x in (".", "..") for x in parts):  # O(1)
        return None  # O(1)
    return path  # O(1)


def _issue_path(repo: str, n: int) -> str:
    return f"repos/{repo or '{owner}/{repo}'}/issues/{n}"  # O(1)


def read_issue(n: int, repo: str = "") -> tuple[dict[str, Any] | None, str | None]:
    """(issue, None) for open issue n read by number, else (None, reason) (#776)."""
    try:  # O(1)
        r = _gh(["api", _issue_path(repo, n), "--jq", ISSUE_JQ])  # O(network)
    except RuntimeError as e:  # O(1)
        return None, " ".join(str(e).split(" failed: ", 1)[-1].split())[:120] or "gh failed"  # O(1)
    if not isinstance(r, dict) or r.get("number") != n:  # O(1)
        return None, "no issue in the answer"  # O(1)
    if r.get("pull"):  # O(1)
        return None, "a pull request"  # O(1)
    if str(r.get("state", "open")).lower() != "open":  # O(1)
        return None, "closed"  # O(1)
    return {k: v for k, v in r.items() if k not in ("state", "pull")}, None  # O(1)


PROBE_LIMIT = 10  # O(1) numbers a plain plan reads past the newest known one (#1148)
LAG_TAIL = "an issue filed in the last minutes may be missing: sl backlog plan --issues <n> --add plans it"  # O(1)


def newest_known(issues: list[Any], data: dict[str, Any], subjects: list[str]) -> int:
    """The highest issue number the plan already knows: the listing, backlog.json and the default branch's (#N) subjects (#1148)."""
    import backlog_intake as bi  # O(1)
    seen: list[Any] = []  # O(1)

    def add(v: object) -> None:
        if isinstance(v, int) and not isinstance(v, bool):  # O(1)
            seen.append(v)  # O(1)

    def many(v: object) -> None:
        for x in v if isinstance(v, list) else []:  # O(len)
            add(x)  # O(1)

    def nums(v: object) -> None:
        for x in v if isinstance(v, list) else []:  # O(len)
            add(x.get("number") if isinstance(x, dict) else None)  # O(1)

    data = data if isinstance(data, dict) else {}  # O(1)
    nums(issues)  # O(i)
    nums(data.get("outside"))  # O(outside)
    batches = data.get("batches")  # O(1)
    for b in batches if isinstance(batches, list) else []:  # O(b)
        many(b.get("issues") if isinstance(b, dict) else None)  # O(issues)
    many(data.get("admitted"))  # O(admitted)
    many(data.get("skipped"))  # O(skipped)
    titles = data.get("titles")  # O(1)
    for k in titles if isinstance(titles, dict) else []:  # O(titles)
        if isinstance(k, str) and k.isascii() and k.isdigit():  # O(1)
            add(int(k))  # O(1)
    for s in subjects if isinstance(subjects, list) else []:  # O(subjects)
        m = bi.TRAIL_RE.search(str(s).partition("\t")[2])  # O(len)
        if m:  # O(1)
            add(int(m.group(1)))  # O(1)
    return max(seen, default=0)  # O(seen)


def probe_new(top: int, limit: int = PROBE_LIMIT, repo: str = "") -> tuple[list[dict[str, Any]], list[str]]:
    """Open issues top+1 .. top+limit read by number, shaped like the listing, and the lines to print (#1148).
    Stops at the first 404; a pull request or a closed issue goes on."""
    found: list[Any] = []  # O(1)
    lines: list[str] = []  # O(1)
    for n in range(top + 1, top + limit + 1):  # O(limit)
        try:  # O(1)
            r = _gh(["api", _issue_path(repo, n), "--jq", ISSUE_JQ])  # O(network)
        except RuntimeError as e:  # O(1)
            if "HTTP 404" in str(e):  # O(1)
                return found, lines  # O(1)
            why = " ".join(str(e).split(" failed: ", 1)[-1].split())[:120] or "gh failed"  # O(1)
            lines.append(f"listing: stopped reading by number at #{n} ({why}); {LAG_TAIL}")  # O(1)
            return found, lines  # O(1)
        if not isinstance(r, dict) or r.get("number") != n:  # O(1)
            return found, lines  # O(1)
        if r.get("pull") or str(r.get("state", "open")).lower() != "open":  # O(1)
            continue  # O(1)
        found.append({k: v for k, v in r.items() if k not in ("state", "pull")})  # O(1)
        lines.append(f"listing lag: #{n} read by number (not in the open-issue list yet)")  # O(1)
    lines.append(f"listing: read #{top + 1} to #{top + limit} by number and stopped at the {limit}-read cap; {LAG_TAIL}")  # O(1)
    return found, lines  # O(1)


def pinned_issues(issues: list[dict[str, Any]], nums: list[Any], missing: list[Any] | None = None, repo: str = "") -> list[dict[str, Any]]:
    """The issues of nums in nums order; one the list misses is read by number (#776). A miss is added to
    missing as (number, reason); without missing the first miss raises."""
    by = {i["number"]: i for i in issues}  # O(i)
    gone = []  # O(1)
    for n in nums:  # O(nums)
        if n not in by:  # O(1)
            got, why = read_issue(n, repo)  # O(network)
            if got:  # O(1)
                by[n] = got  # O(1)
            else:  # O(1)
                gone.append((n, why))  # O(1)
    if gone and missing is None:  # O(1)
        raise RuntimeError(f"GitHub issue #{gone[0][0]} not found among the open issues nor read by number ({gone[0][1]})")  # O(1)
    if missing is not None:  # O(1)
        missing.extend(gone)  # O(gone)
    return [by[n] for n in nums if n in by]  # O(nums)


def carry_rounds(outside: object) -> dict[Any, int]:
    """{number: rounds} of the issues an earlier cap left out."""
    out: dict[Any, Any] = {}  # O(1)
    for o in outside if isinstance(outside, list) else []:  # O(outside)
        if not isinstance(o, dict) or not isinstance(o.get("reason"), str) or not CAP_RE.fullmatch(o["reason"]):  # O(1)
            continue  # O(1)
        n = o.get("number")  # O(1)
        if isinstance(n, bool) or not isinstance(n, (int, str)):  # O(1)
            continue  # O(1)
        r = o.get("rounds")  # O(1)
        out[n] = r if isinstance(r, int) and not isinstance(r, bool) and r >= 1 else 1  # O(1)
    return out  # O(1)


JIRA_WORD = re.compile(r"(?i)\bjira\b")  # O(1)


def jira_named(root: Path) -> str | None:
    """The first of root/AGENTS.md, root/CLAUDE.md, root/.claude/CLAUDE.md that names Jira (its root-relative path), else None; an unreadable file does not."""
    for f in ("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md"):  # O(1)
        try:  # O(1)
            if JIRA_WORD.search((Path(root) / f).read_text(encoding="utf-8", errors="replace")):  # O(size)
                return f  # O(1)
        except OSError:  # O(1)
            continue  # O(1)
    return None  # O(1)


def remembered_source(source: object, root: Path) -> tuple[str | None, str | None, str | None]:
    """(jql, line, err) of a plain plan: the remembered source, else a refusal when the docs name Jira."""
    if isinstance(source, dict) and source.get("tracker") == "jira":  # O(1)
        jql = source.get("jql")  # O(1)
        if isinstance(jql, str) and jql.strip():  # O(1)
            return jql, f'source: Jira --jql "{jql}" (remembered from the last plan; --github, --jql or --issues picks another)', None  # O(1)
        return None, None, ('BLOCKED: the last plan read Jira issues by key and remembers no JQL; run sl backlog plan --jql "<query>", '
                            '--issues KEYS or --github')  # O(1)
    if isinstance(source, dict) and source.get("tracker") == "github":  # O(1)
        return None, None, None  # O(1)
    named = jira_named(root)  # O(1)
    if named:  # O(1)
        return None, None, (f'BLOCKED: no backlog source remembered and {named} names Jira; run sl backlog plan --jql "<query>" '
                            'for Jira issues or --github for GitHub issues (--issues pins single issues); a plain plan then reuses the choice')  # O(1)
    return None, None, None  # O(1)


def jira_issues(jql: str | None, keys: list[str] | None, missing: list[str] | None = None) -> list[dict[str, Any]]:
    if keys:  # O(1)
        jql = "key in (" + ", ".join(keys) + ")"  # O(keys)
    assert jql is not None  # a plain Jira plan has a jql or keys | O(1)
    res = _acli(["jira", "workitem", "search", "--jql", jql, "--fields", "key,summary,description", "--paginate", "--json"])  # O(network)
    if not isinstance(res, list):  # O(1)
        raise RuntimeError("acli search gave no issue list")  # O(1)
    found: list[Any] = []  # O(1)
    for it in res:  # O(i)
        key = it.get("key") if isinstance(it, dict) else None  # O(1)
        if not isinstance(key, str) or not KEY_RE.fullmatch(key):  # O(1)
            continue  # O(1)
        f = it.get("fields") if isinstance(it.get("fields"), dict) else {}  # O(1)
        found.append({"number": key, "title": str(f.get("summary") or ""), "body": _body(adf_text(f.get("description")))})  # O(body)
    if not keys:  # O(1)
        return found  # O(1)
    by = {x["number"]: x for x in found}  # O(i)
    lack = [k for k in keys if k not in by]  # O(keys)
    if lack:  # O(1) the search missed these: read them by key
        import backlog_tracker  # O(1)
        more, lack = backlog_tracker.jira_by_key(lack)  # O(keys * network)
        by.update({x["number"]: x for x in more})  # O(keys)
    if lack and missing is None:  # O(1)
        raise RuntimeError(f"Jira issue {lack[0]} not found")  # O(1)
    if missing is not None:  # O(1)
        missing.extend(lack)  # O(keys)
    return [by[k] for k in keys if k in by]  # O(keys)


def _key_proposal(prop: object, keys: list[Any]) -> tuple[Any, dict[int, Any]]:
    """Copy of prop whose batch issues hold stand-in numbers: trusted key i -> i, any other item -> a number above; returns (copy, back)."""
    pos = {k: n for n, k in enumerate(keys, 1)}  # O(i)
    back = {n: k for k, n in pos.items()}  # O(i)
    odd: dict[Any, Any] = {}  # O(1)
    cp = copy.deepcopy(prop)  # O(size)
    bl = cp.get("batches") if isinstance(cp, dict) else None  # O(1)
    for b in bl if isinstance(bl, list) else []:  # O(b * issues)
        its = b.get("issues") if isinstance(b, dict) else None  # O(1)
        if not isinstance(its, list):  # O(1)
            continue  # O(1)
        new = []  # O(1)
        for it in its:  # O(issues)
            k = it.upper() if isinstance(it, str) else None  # O(1)
            if k in pos:  # O(1)
                new.append(pos[k])  # O(1)
                continue  # O(1)
            t = str(it)  # O(1)
            n = odd.setdefault(t, len(keys) + len(odd) + 1)  # O(1)
            back[n] = t  # O(1)
            new.append(n)  # O(1)
        b["issues"] = new  # O(1)
    return cp, back  # O(1)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # O(1)


def _num(bid: str) -> int:
    return int(re.sub(r"\D", "", bid) or 0)  # O(1)


def _renumber(new: list[dict[str, Any]], kept: list[dict[str, Any]]) -> list[dict[str, Any]]:
    base = max([_num(b["id"]) for b in kept], default=0)  # O(b)
    ids = {b["id"]: f"B{base + n}" for n, b in enumerate(new, 1)}  # O(b)
    for b in new:  # O(b * deps)
        b["id"] = ids[b["id"]]
        b["depends"] = [ids.get(d, d) for d in b["depends"]]
        if isinstance(b.get("depends_why"), dict):  # O(1)
            b["depends_why"] = {ids.get(d, d): w for d, w in b["depends_why"].items()}  # O(deps)
    return new


def _dlines(lines: list[str], before: list[str], new: list[dict[str, Any]], proposed: AbstractSet[str] = frozenset()) -> list[str]:
    """The prune repair lines with both batch ids renamed to the stored ids; a backlog id stays; a line naming a batch separate merged away is dropped (#742)."""
    ids = dict(zip(before, [b["id"] for b in new]))  # O(b)
    lines = [ln for ln in lines if all(i in ids or i not in proposed for i in re.findall(r"\bB\d+\b", ln.split(":")[1]))]  # O(lines)
    return [re.sub(r"^(depends: )(B\d+)( (?:no longer )?waits for )(B\d+)", lambda m: m[1] + ids.get(m[2], m[2]) + m[3] + ids.get(m[4], m[4]), ln) for ln in lines]  # O(lines)


def _tracked(root: Path) -> list[str]:
    """The files git tracks in root; [] when git fails."""
    try:  # O(1)
        r = subprocess.run(["git", "-C", str(root), "ls-files"], capture_output=True, text=True, timeout=60)  # O(files)
    except (OSError, subprocess.SubprocessError):  # O(1)
        return []  # O(1)
    return r.stdout.splitlines() if r.returncode == 0 else []  # O(files)


def _subjects(root: Path, ref: str) -> list[str]:
    """First-parent subjects of ref as 'sha<TAB>subject' lines, newest first; [] when git fails."""
    try:  # O(1)
        r = subprocess.run(["git", "-C", str(root), "log", "--first-parent", "-n", "2000", "--format=%h%x09%s", ref], capture_output=True, text=True, timeout=60)  # O(2000)
    except (OSError, subprocess.SubprocessError):  # O(1)
        return []  # O(1)
    return r.stdout.splitlines() if r.returncode == 0 else []  # O(2000)


def added_lines(data: dict[str, Any], ids: list[str], pin: list[Any] | None) -> list[str]:
    """What --add prints: the table header and the rows of the added batches, the pinned issues left out, the open-questions line (#583)."""
    import backlog_state as bs  # O(1)
    rows = bs.status_lines(data, all_=True)  # O(b)
    keep: list[str] = [x for x in rows if x.startswith("batch | issues | ") or x.split(" | ", 1)[0] in ids or x.partition(":")[0].removeprefix("step ") in ids and x.startswith("step ")]  # O(b)
    keep = keep if len(keep) > 1 else []  # O(1)
    held = set(pin or [])  # O(pin)
    cut = {**data, "outside": [o for o in data.get("outside", []) if isinstance(o, dict) and o.get("number") in held]}  # O(outside)
    out: list[str] = keep + bs.left_out_lines(cut) + [x for x in rows if x.startswith("questions: ")]  # O(b)
    return out  # O(1)


def _author(i: dict[str, Any]) -> str:
    a = i.get("author")
    login: str = a.get("login", "") if isinstance(a, dict) else str(a or "")  # O(1)
    return login  # O(1)


def _triage(sd: Path, root: Path, trusted: list[dict[str, Any]], repo: str, tier: str, timeout_min: int, carry: dict[Any, int] | None = None, cap: int | None = None, open_: list[dict[str, Any]] | None = None, pinned: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, list[str] | None]:
    """Run the triage worker; returns (proposal, None) or (None, error line list)."""
    import backlog_brief  # O(1)
    import fleet  # O(1)
    import fleet_io  # O(1)
    import fleet_state  # O(1)
    brief = sd / "briefs" / "triage.md"
    brief.parent.mkdir(parents=True, exist_ok=True)
    ctx = {"repo": repo, "max_batches": cap or MAX_BATCHES, "carry": carry or {}, "open": open_ or []}  # O(1)
    if pinned is not None:  # O(1) the brief builds its own Pinned: line (#622)
        ctx["pinned"] = pinned  # O(1)
    brief.write_text(backlog_brief.triage_brief(trusted, ctx))  # O(i)
    if not fleet_state.is_on(sd):  # O(w)
        fleet.main(["on", "--plan", str(sd)])
    w = fleet.spawn(sd, sd, tier, root, role="research")
    assert w is not None  # spawn returns a worker or raises | O(1)
    wid = w["id"]
    import herdr_client as hc  # O(1)
    try:  # O(1)
        fleet_io.send_brief(sd, wid, str(brief), "triage")  # O(w)
    except hc.HerdrError as e:  # O(1)
        try:  # O(1)
            fleet.stop(sd, [wid])  # O(w)
        except (Exception, SystemExit):  # O(1)
            pass  # O(1)
        return None, [f"BLOCKED: triage worker {wid} got no brief ({e}); worker stopped"]  # O(1)
    deadline = time.time() + timeout_min * 60
    while True:  # O(timeout)
        if fleet_io.wait(sd, [wid], 540000):
            break
        if time.time() >= deadline:
            return None, [f"BLOCKED: triage worker {wid} did not finish in {timeout_min} minutes"]
    import backlog_checks as bc  # O(1)
    rp = sd / "fleet" / "reports" / "triage.md"
    try:
        text = rp.read_text()  # O(size)
    except OSError:
        text = ""
    prop = bc.proposal_from(text)
    if prop is None:
        why = bc.proposal_error(text)  # O(len)
        if why:  # O(1)
            return None, [f"BLOCKED: proposal block is not valid JSON: {why}; repair it in {rp} and run sl backlog plan --proposal {rp}"]  # O(1)
        return None, ["BLOCKED: no proposal block in the triage report"]
    return prop, None


def _plan_flags(a: argparse.Namespace) -> str:
    """The flags of this plan that a repairing plan --proposal run needs again, shell-quoted; "" for a plain plan (#1316)."""
    out = [x for n in ("issues", "jql") if getattr(a, n, None) is not None for x in (f"--{n}", shlex.quote(getattr(a, n)))]  # O(len)
    if getattr(a, "max_batches", None) is not None:  # O(1)
        out += ["--max-batches", str(a.max_batches)]  # O(1)
    out += [f"--{n}" for n in ("add", "reset", "github") if getattr(a, n, False)]  # O(1)
    return " ".join(out)  # O(len)


def _read_proposal(f: str) -> tuple[dict[str, Any] | None, str | None]:
    import backlog_checks as bc  # O(1)
    try:  # O(1)
        text = Path(f).read_text(encoding="utf-8-sig")  # O(len)
    except (OSError, ValueError) as e:
        return None, f"BLOCKED: proposal {f} unreadable: {e}"
    try:  # O(1)
        o = json.loads(text)  # O(len)
    except (ValueError, RecursionError):
        o = bc.proposal_from(text)  # O(len)
    if not isinstance(o, dict):
        why = bc.proposal_error(text)  # O(len)
        if why:  # O(1)
            return None, f"BLOCKED: proposal {f} is not valid JSON: {why}"  # O(1)
        return None, f"BLOCKED: proposal {f} holds no JSON object"
    return o, None


RESET_HINT = "; sl backlog plan --reset drops them and plans every open issue again (shipped batches stay)"  # O(1) #369
BUSY_HINT = "; --reset is refused too while a batch is running or needs_decision"  # O(1) #369


def open_refusal(open_: list[dict[str, Any]], busy: list[dict[str, Any]]) -> str:
    """The plan refusal while batches are open; it names --reset only when only planned or parked batches block (#369)."""
    head = "BLOCKED: backlog has open batches (" + ", ".join(f"{b['id']} {b['state']}" for b in open_) + ")"  # O(b)
    return head + (BUSY_HINT if busy else RESET_HINT)  # O(1)


ADD_HINT = "; --add plans the --issues next to them"  # O(1) #505


def open_batches(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The batches not shipped yet as {id, state, files}, in id order."""
    rows = [{"id": b["id"], "state": b["state"], "files": list(b.get("files", [])), **({"append_only": list(b["append_only"])} if b.get("append_only") else {})} for b in data.get("batches", []) if b["state"] != "shipped"]  # O(b * files)
    return sorted(rows, key=lambda b: _num(b["id"]))  # O(b log b)


def overlap_lines(new: list[dict[str, Any]], open_: list[dict[str, Any]]) -> list[str]:
    """One line per new batch and open batch that share files; says who holds the files."""
    import backlog_checks as bc  # O(1)
    out = []  # O(1)
    for n in new:  # O(new * open * files)
        for o in open_:  # O(open * files)
            both = bc.serial_files(n, o)  # O(files)
            if not both:  # O(1)
                shared = bc.appended_files(n, o)  # O(files)
                if shared:  # O(1)
                    shown = ", ".join(shared[:3]) + (f" (+{len(shared) - 3} more)" if len(shared) > 3 else "")  # O(1)
                    out.append(f"overlap: {n['id']} shares {shown} with {o['id']} ({o['state']}): append-only in both, no hold; conflicts resolve at the ship rebase")  # O(1)
                continue  # O(1)
            shown = ", ".join(both[:3]) + (f" (+{len(both) - 3} more)" if len(both) > 3 else "")  # O(1)
            tail = f"start holds {n['id']} until {o['id']} ships" if o["state"] in ("running", "needs_decision") else "whichever starts first holds the files"  # O(1)
            out.append(f"overlap: {n['id']} shares {shown} with {o['id']} ({o['state']}): {tail}")  # O(1)
    return out  # O(1)


def _left_out(n: int | str, title: str, why: str, carry: dict[Any, int]) -> dict[str, Any]:
    """An outside[] entry for a left-out issue; a cap entry seen before counts its rounds."""
    e = {"number": n, "title": title, "reason": why}  # O(1)
    if CAP_RE.fullmatch(why) and carry.get(n, 0) + 1 >= 2:  # O(1)
        e["rounds"] = carry.get(n, 0) + 1  # O(1)
    return e  # O(1)


def offer_lines(new: list[dict[str, Any]], merged: dict[Any, str]) -> list[str]:
    """One offer per new batch whose issues all name the same merged PR: `ship B done --pr N` records it (#586)."""
    import backlog_state as bs  # O(1)
    out = []  # O(1)
    for b in new:  # O(new * issues)
        iss = b.get("issues") or []  # O(1)
        refs = {merged.get(n) for n in iss}  # O(issues)
        if not iss or len(refs) != 1:  # O(1)
            continue  # O(1)
        m = re.fullmatch(r"PR #(\d+)", str(next(iter(refs))))  # O(1)
        if m:  # O(1)
            out.append(f"offer: {b['id']} holds only {' '.join(bs.ref(n) for n in iss)}, named by merged PR #{m.group(1)}: "
                       f"sl backlog ship {b['id']} done --pr {m.group(1)} records it as shipped (no lead, no worktree)")  # O(issues)
    return out  # O(new)


def parked_next(data: dict[str, Any]) -> str | None:
    """The next: line when every open batch is parked (#586); None otherwise."""
    open_ = [b for b in data.get("batches", []) if b["state"] != "shipped"]  # O(b)
    if not open_ or any(b["state"] != "parked" for b in open_):  # O(b)
        return None  # O(1)
    one = len(open_) == 1  # O(1)
    return (f"next: sl backlog start {' '.join(b['id'] for b in open_)} resumes the parked batch{'' if one else 'es'}, "
            f"or sl backlog plan --reset drops {'it' if one else 'them'} and plans every open issue again")  # O(b)


def _drop_shipped(data: dict[str, Any], pin: list[Any] | None) -> list[Any]:
    """The outside entries without the issues of shipped batches; a pinned one stays, marked so left_out_lines lists it (#1298)."""
    done = {n for b in data["batches"] if b["state"] == "shipped" for n in b.get("issues", [])}  # O(b * issues)
    kept = [o for o in data["outside"] if not isinstance(o, dict) or o.get("number") not in done or o.get("number") in (pin or [])]  # O(outside * pin)
    return [{**o, "pinned": True} if isinstance(o, dict) and o.get("number") in done else o for o in kept]  # O(outside)


def cmd_plan(a: argparse.Namespace) -> int:
    import backlog_checks as bc  # O(1)
    import backlog_intake as bi  # O(1)
    import backlog_state as bs  # O(1)
    proposal = getattr(a, "proposal", None)
    root = _root()
    sd, p = root / ".superlite", bs.path(root)
    d = bs.load(p)
    open_ = [b for b in d["batches"] if b["state"] != "shipped"]
    busy = [b for b in open_ if b["state"] in ("running", "needs_decision")]  # O(b) --reset never drops these
    add = add_flag = bool(getattr(a, "add", False))  # O(1)
    if add and getattr(a, "issues", None) is None:  # O(1)
        print("BLOCKED: --add needs --issues")  # O(1)
        return 2  # O(1)
    if add and a.reset:  # O(1)
        print("BLOCKED: --add and --reset exclude each other")  # O(1)
        return 2  # O(1)
    add = add and bool(open_)  # O(1) without open batches it is a plain pinned plan
    if open_ and not add and (not a.reset or busy):  # O(1)
        print(open_refusal(open_, busy) + (ADD_HINT if getattr(a, "issues", None) is not None else ""))  # O(b)
        return 2
    import backlog_run  # O(1)
    for line in backlog_run.sync_main(root, str(d.get("repo") or "")):  # O(1) one git fast-forward, never raises
        print(line, flush=True)  # O(1)
    prop = None
    if proposal is not None:
        prop, perr = _read_proposal(proposal)
        if perr:
            print(perr)
            return 2
    jql, keys, pin, pin_jira = getattr(a, "jql", None), None, None, False  # O(1)
    cap = getattr(a, "max_batches", None)  # O(1)
    if cap is not None and not 1 <= cap <= 20:  # O(1)
        print("BLOCKED: --max-batches: 1 to 20")  # O(1)
        return 2  # O(1)
    github = bool(getattr(a, "github", False))  # O(1)
    if getattr(a, "issues", None) is not None:
        try:
            pin_jira, pin = pin_list(a.issues)  # O(len)
        except ValueError as e:
            print(f"BLOCKED: --issues: {e}")
            return 2
        if not pin:
            print("BLOCKED: --issues is empty")
            return 2
        for n in pin:  # O(pin * skipped)
            if n in d["skipped"]:  # O(skipped)
                r = '#' + str(n) if isinstance(n, int) else n  # O(1)
                print(f"BLOCKED: --issues: {r} is skipped; sl backlog unskip {n} takes it back")  # O(1)
                return 2  # O(1)
        keys = pin if pin_jira else None  # O(1)
        if add:  # O(1)
            for b in open_:  # O(b * issues * pin)
                hit = next((n for n in pin if n in b.get("issues", [])), None)  # O(issues * pin)
                if hit is not None:  # O(1)
                    print(f"BLOCKED: --issues: {bs.ref(hit)} is in {b['id']} ({b['state']})")  # O(1)
                    return 2  # O(1)
    if jql is not None and not jql.strip():
        print("BLOCKED: --jql is empty")
        return 2
    line = None  # O(1)
    if jql is None and getattr(a, "issues", None) is None and not github:  # O(1) a plain plan reuses the remembered source
        jql, line, err = remembered_source(d.get("source"), root)  # O(1)
        if err:  # O(1)
            print(err)  # O(1)
            return 2  # O(1)
    if line:  # O(1)
        print(line)  # O(1)
    cap = cap or MAX_BATCHES  # O(1)
    jira = jql is not None or keys is not None
    notes: list[Any] = []  # O(1)
    slug = origin_slug(root)  # O(1)
    info: Any = _gh(["repo", "view", *([slug] if slug else []), "--json", "nameWithOwner,visibility,defaultBranchRef"])
    repo = (info.get("nameWithOwner") if isinstance(info, dict) else None) or ""  # O(1)
    br = info.get("defaultBranchRef") if isinstance(info, dict) else None  # O(1)
    ref = br["name"] if isinstance(br, dict) and isinstance(br.get("name"), str) and br["name"] else "HEAD"  # O(1)
    subjects = [] if jira else _subjects(root, ref)  # O(2000) Jira reads its subjects after the issues
    issues: Any  # parsed JSON or the Jira issue list | O(1)
    if jira:
        gone: list[Any] = []  # O(1)
        issues = jira_issues(jql, keys, gone if keys else None)  # O(i)
        if gone and keys is not None and len(gone) == len(keys):  # O(1)
            print(f"BLOCKED: Jira issue {gone[0]} not found")  # O(1)
            return 3  # O(1)
        for k in gone:  # O(keys)
            notes.append(f"not found: {k} (Jira search and read by key); sl backlog plan --issues {k} --add retries it")  # O(1)
        pin = [k for k in pin if k not in gone] if gone and pin is not None else pin  # O(pin)
        keys = [k for k in keys if k not in gone] if gone and keys is not None else keys  # O(keys)
    else:
        listed: Any = _gh(["api", "--paginate", f"repos/{repo or '{owner}/{repo}'}/issues?state=open&per_page=100", "--jq", ISSUES_JQ])  # O(network)
        issues = listed  # O(1)
        if pin is not None:  # O(1)
            gone = []  # O(1)
            issues = pinned_issues(issues, pin, gone, repo)  # O(i)
            if gone and len(gone) == len(pin):  # O(1)
                print(f"BLOCKED: GitHub issue #{gone[0][0]} not found among the open issues nor read by number ({gone[0][1]})")  # O(1)
                return 3  # O(1)
            for n, why in gone:  # O(pin)
                hint = "" if why in ("closed", "a pull request") else f"; sl backlog plan --issues {n} --add retries it"  # O(1)
                notes.append(f"not found: #{n} (not in the open-issue list; read by number: {why}){hint}")  # O(1)
            if gone:  # O(1)
                lost = {g[0] for g in gone}  # O(gone)
                pin = [n for n in pin if n not in lost]  # O(pin)
    if not jira and pin is None and proposal is None:  # O(1) a plain GitHub plan reads issues past the lagging list by number (#1148)
        found, plines = probe_new(newest_known(issues, d, subjects), repo=repo)  # O(PROBE_LIMIT * network)
        listed = {i["number"] for i in issues}  # O(i)
        issues = issues + [f for f in found if f["number"] not in listed]  # O(i)
        notes += plines  # O(PROBE_LIMIT)
    carry = carry_rounds(d["outside"])  # O(outside)
    issues = sorted(issues, key=lambda i: -carry.get(i["number"], 0))  # O(i log i)
    rest = issues[ISSUE_LIMIT:]
    issues = issues[:ISSUE_LIMIT]
    admitted, skipped = set(d["admitted"]), set(d["skipped"])
    public = not jira and info.get("visibility") == "PUBLIC"
    trusted, outside = [], []
    for i in issues:  # O(i)
        n = i["number"]
        if n in skipped:
            continue
        if not public or i.get("authorAssociation") in TRUSTED or n in admitted:
            trusted.append({"number": n, "title": i.get("title", ""), "body": _body(i.get("body"))})
        else:
            outside.append({"number": n, "title": i.get("title", ""), "author": _author(i)})
    subjects = _subjects(root, ref) if jira else subjects  # O(2000)
    merged = bi.merged_refs(subjects, jira)  # O(2000)
    trusted, cnotes = bi.with_comments(trusted, info.get("nameWithOwner") or "", public, jira)  # O(i * comments)
    notes += cnotes  # O(i)
    trusted, more, lines = bi.split_shipped(trusted, d["batches"], merged, pin or [])  # O(i * b)
    outside += [_left_out(m["number"], m["title"], m["reason"], carry) for m in more]  # O(i)
    notes += lines  # O(i)
    if not trusted and proposal is None and (more or lines):  # O(1)
        busy = any(str(m.get("reason", "")).startswith("not planned (in progress") for m in more)  # an in-progress issue was left out (#956) | O(i)
        print("\n".join(notes + ["nothing to plan: every issue is already shipped" + (" or in progress" if busy else "")]))  # O(i)
        return 0  # O(1)
    if not trusted and not outside and proposal is None:  # O(1) nothing open to triage: start no worker (#1148)
        print("\n".join(notes + ["nothing to plan: no open issue to triage"]))  # O(i)
        return 0  # O(1)
    head = subjects[0].split("\t", 1)[0] if subjects else None  # O(1)
    try:  # O(1)
        import backlog_ship  # O(1)
        version = backlog_ship._current_version(root)  # O(file)
    except Exception:  # O(1)
        version = None  # O(1)
    one = trusted[0] if len(trusted) == 1 and pin is not None and len(pin) == 1 and trusted[0]["number"] == pin[0] else None  # O(1)
    if proposal is None and one is not None:  # O(1) one pinned issue that names tracked files needs no worker (#583)
        files = bi.named_files(one["body"], _tracked(root))  # O(body)
        if files:  # O(1)
            n = one["number"]
            prop = {"status": "DONE", "summary": "fast path", "batches": [{"id": "B1", "topic": bc.topic_slug(one["title"]) or bc.topic_slug(f"issue {n}"),
                                                                          "issues": [n], "files": files, "depends": [], "decisions": []}]}  # O(1)
            notes.append(f"fast path: {bs.ref(n)} names {', '.join(files)}; no triage worker")  # O(files)
    if prop is None:
        extra: dict[str, Any] = {**({"open_": open_batches(d)} if add else {}), **({"pinned": {"head": head, "version": version}} if pin is not None else {})}  # O(b)
        prop, err = _triage(sd, root, trusted, info["nameWithOwner"], a.tier, a.timeout_min, carry, cap, **extra)  # O(i)
        if err:
            print("\n".join(err))
            flags = _plan_flags(a) if err[0].startswith("BLOCKED: proposal block is not valid JSON") else ""  # O(len)
            if flags:  # O(1) without them the repair command plans something else or is refused
                print(f"keep this plan's flags on that command: {flags}")  # O(len)
            return 3
    assert prop is not None  # _triage returns a proposal or error lines | O(1)
    if isinstance(prop.get("batches"), list) and not prop["batches"] and str(prop.get("status", "DONE")).startswith("DONE"):  # O(1)
        reasons = bc.left_out_reasons(prop, {t["number"] for t in trusted})  # O(q)
        groups: dict[Any, Any] = {}  # O(1)
        for t in trusted:  # O(i)
            groups.setdefault(f"not planned (triage: {reasons[t['number']]})" if t["number"] in reasons else "not planned (triage)", []).append(bs.ref(t["number"]))  # O(1)
        out = list(notes) + [f"{r}: {' '.join(ns)}" for r, ns in groups.items()]  # O(i)
        if proposal is None:  # O(1)
            why = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(prop.get("summary", ""))).split())[:300]  # O(len)
            out.append(f"triage worker {prop.get('status', '?')}: {why or 'no summary'}")  # O(1)
        out.append("nothing to plan: the proposal holds no batch; sl backlog skip <issue> keeps an issue out of every later plan")  # O(1)
        print("\n".join(out))  # O(i)
        return 0  # O(1) nothing stored
    topics = bc.normalise_topics(prop)  # O(b)
    cuts = bc.cut_lines(bc.fit_proposal(prop))  # O(q)
    known_b = frozenset(b["id"] for b in d["batches"] if b["state"] == "shipped" or add)  # O(b) only batches that survive this plan
    back: dict[int, Any] = {}  # O(1)
    if jira:
        cp, back = _key_proposal(prop, [t["number"] for t in trusted])
        batches, errs = bc.check_proposal(cp, set(range(1, len(trusted) + 1)), known_b, keys=back)
        errs = [re.sub(r"(?:(?<=unknown issue )|^)#(\d+)(?= is in |$)", lambda m: back.get(int(m.group(1)), m.group(0)), e).replace("list of numbers", "list of Jira keys") for e in errs]  # O(errs)
    else:
        batches, errs = bc.check_proposal(prop, {t["number"] for t in trusted}, known_b)
    if errs:
        why = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(prop.get("summary", ""))).split())[:300]
        kept = sd / "backlog-proposal.json"
        try:
            kept.write_text(json.dumps(prop, indent=2), encoding="utf-8")
            where = f"\nproposal kept: {kept}"
        except (OSError, TypeError, ValueError, RecursionError):
            where = ""
        nb = len(prop["batches"]) if isinstance(prop.get("batches"), list) else 0  # O(1)
        held = f" (the proposal holds {nb} batch{'' if nb == 1 else 'es'})"  # O(1)
        print("BLOCKED: proposal rejected\n" + "\n".join(errs[:5]) + where + ("" if proposal is not None else f"\ntriage worker {prop.get('status', '?')}: {why or 'no summary'}{held}"))
        if topics:
            print("\n".join(topics))
        if cuts:
            print("\n".join(cuts))
        return 3
    if pin:  # O(1)
        notes += bi.blocked_lines(prop, pin, version)  # O(pin)
    batches, dlines = bc.prune_depends(batches, [b for b in d["batches"] if b["id"] in known_b])  # O(b^2)
    proposed = {b["id"] for b in batches}  # O(b)
    batches = bc.separate(batches)
    before = [b["id"] for b in batches]  # O(b)
    if jira:
        for b in batches:
            b["issues"] = [back[n] for n in b["issues"]]
    planned = {n for b in batches for n in b["issues"]}
    why_out = "not planned (cap)" if len(prop["batches"]) >= cap else "not planned (triage)"  # O(1)
    reasons = bc.left_out_reasons(prop, {t["number"] for t in trusted})  # O(q)
    outside += [_left_out(t["number"], t["title"], f"not planned (triage: {reasons[t['number']]})" if t["number"] in reasons else why_out, carry)
                for t in trusted if t["number"] not in planned]  # O(i)
    outside += [_left_out(i["number"], i.get("title", ""), f"not triaged ({ISSUE_LIMIT} cap)", carry)
                for i in rest if i["number"] not in skipped]  # O(i)
    shown = {}  # O(1)
    made: list[Any] = []  # O(1)

    pinned: list[Any] = pin or []  # O(1) --add always comes with --issues

    def apply(data: dict[str, Any]) -> None:
        if add:  # O(1) open batches stay; only a pinned issue now in one of them refuses
            clash = next(((n, b) for b in data["batches"] if b["state"] != "shipped" for n in pinned if n in b.get("issues", [])), None)  # O(b * pin)
            if clash:  # O(1)
                raise RuntimeError("backlog changed while " + ("the proposal was checked" if proposal else "triage ran") + f" ({bs.ref(clash[0])} is in {clash[1]['id']} {clash[1]['state']})")
            was = open_batches(data)  # O(b)
            data["titles"] = {**(data.get("titles") or {}), **{str(t["number"]): t["title"] for t in trusted}}  # O(i)
            data["outside"] = outside + [o for o in data["outside"] if not (isinstance(o, dict) and o.get("number") in pinned)]  # O(outside * pin)
            data["outside"] = _drop_shipped(data, pin)  # O(b * issues + outside * pin)
            new = _renumber(copy.deepcopy(batches), data["batches"])  # O(b)
            shown["dlines"] = _dlines(dlines, before, new, proposed)  # O(b)
            data["batches"] += new  # O(b)
            data["round"] = (data["round"] if isinstance(data.get("round"), list) else [b["id"] for b in was]) + [x["id"] for x in new]  # O(b)
            made[:] = new  # O(b)
            shown["lines"] = added_lines(data, [x["id"] for x in new], pin) + overlap_lines(new, was)  # O(b)
            return
        live = [b for b in data["batches"] if b["state"] != "shipped" and (not a.reset or b["state"] in ("running", "needs_decision"))]
        if live:  # a batch changed while the triage worker ran: never overwrite it
            raise RuntimeError("backlog changed while " + ("the proposal was checked" if proposal else "triage ran") + " (" + ", ".join(f"{b['id']} {b['state']}" for b in live) + ")")
        shown["dropped"] = copy.deepcopy([b for b in data["batches"] if b["state"] != "shipped"]) if a.reset else []  # O(b)
        data["batches"] = [b for b in data["batches"] if b["state"] == "shipped"]
        data["repo"] = info["nameWithOwner"]
        data["titles"] = {str(t["number"]): t["title"] for t in trusted}
        data["outside"] = outside + ([o for o in data["outside"] if isinstance(o, dict) and isinstance(o.get("number"), (int, str))
                                     and o["number"] not in pin and isinstance(o["number"], str) == pin_jira] if pin else [])  # O(outside * pin)
        data["outside"] = _drop_shipped(data, pin)  # O(b * issues + outside * pin)
        if not add_flag:  # O(1) --add keeps the ship approval (#584)
            data["approved_ship"] = None
        prev = data.get("source")  # O(1)
        if jql is not None:  # O(1)
            data["source"] = {"tracker": "jira", "jql": jql}  # O(1)
        elif keys is not None:  # O(1)
            old = prev.get("jql") if isinstance(prev, dict) and prev.get("tracker") == "jira" else None  # O(1)
            data["source"] = {"tracker": "jira", "jql": old} if isinstance(old, str) and old.strip() else {"tracker": "jira"}  # O(1)
        else:  # O(1)
            data["source"] = {"tracker": "github"}  # O(1)
        data["max_batches"] = cap  # O(1)
        new = _renumber(copy.deepcopy(batches), data["batches"])  # O(b)
        shown["dlines"] = _dlines(dlines, before, new, proposed)  # O(b)
        data["batches"] += new  # O(b)
        data["round"] = [x["id"] for x in new]  # O(b)
        made[:] = new  # O(b)
        shown["lines"] = added_lines(data, [x["id"] for x in new], pin) if add_flag else bs.status_lines(data)  # O(b)
    bs.update(p, apply)
    drops = []  # O(1)
    if shown.get("dropped"):  # O(1)
        import backlog_run  # O(1)
        for b in shown["dropped"]:  # O(b)
            if b.get("worktree"):  # O(1)
                drops += backlog_run.drop_worktree(root, b)  # O(git)
    print("\n".join(shown["lines"] + offer_lines(made, merged) + notes + shown.get("dlines", []) + topics + cuts + drops))
    return 0


def cmd_decide(a: argparse.Namespace) -> int:
    import backlog_checks as bc  # O(1)
    import backlog_state as bs  # O(1)
    if os.environ.get("SUPERLITE_FLEET_WORKER"):  # only Max's session records answers; never a lead or worker
        print("refused: sl backlog decide runs only in the main session")
        return 2
    root = _root()
    p = bs.path(root)
    d = bs.load(p)
    if a.approve_ship:
        if a.source is None:
            print("BLOCKED: --approve-ship needs --source prompt")
            return 2
        res = {}

        def approve(data: dict[str, Any]) -> None:
            try:
                res["msg"] = bs.approve_ship(data, a.source, _now())
            except ValueError as e:
                res["err"] = str(e)
        bs.update(p, approve)
        if "err" in res:
            print(f"refused: {res['err']}")
            return 2
        print(res["msg"])
        return 0
    if a.print:
        if not a.batch:
            shape, steps = bc.ask_shape({"questions": bs.open_questions(d)})  # O(q)
            print(json.dumps(shape, indent=2))
            for line in steps:  # O(q)
                print(line, file=sys.stderr)
            print(BY_LINE, file=sys.stderr)  # O(1)
            return 0
        try:
            b = bs.batch(d, a.batch)
        except (KeyError, TypeError, ValueError) as e:
            print(f"BLOCKED: unknown batch {a.batch}" if isinstance(e, KeyError) else f"BLOCKED: {a.batch} question.json unreadable: {e}")
            return 3
        def plan_questions() -> int:  # O(q)
            mine = [x for x in bs.open_questions(d) if x["question"].startswith(f"{a.batch}: ")]  # O(q)
            if not mine:  # O(1)
                print(f"{a.batch} has no open question")  # O(1)
                return 0  # O(1)
            shape, steps = bc.ask_shape({"questions": mine})  # O(q)
            print(json.dumps(shape, indent=2))  # O(q)
            for line in steps:  # O(q)
                print(line, file=sys.stderr)  # O(1)
            print(BY_LINE, file=sys.stderr)  # O(1)
            return 0  # O(1)
        if not b.get("worktree"):
            return plan_questions()  # O(q)
        try:
            q = json.loads((Path(b["worktree"]) / ".superlite" / "question.json").read_text())
        except FileNotFoundError:
            return plan_questions()  # O(q)
        except (KeyError, TypeError, OSError, ValueError, RecursionError) as e:
            print(f"BLOCKED: {a.batch} question.json unreadable: {e}")
            return 3
        cuts = bc.fit_question(q)  # O(q)
        errs = bc.check_question(q)
        if errs:
            print(f"BLOCKED: {a.batch} question.json invalid: " + "; ".join(errs[:5]))
            return 3
        shape, steps = bc.ask_shape(bc.clean_question(q))  # O(q)
        print(json.dumps(shape, indent=2))
        for line in bc.cut_lines(cuts) + steps:  # O(q)
            print(line, file=sys.stderr)
        return 0
    if not a.file:
        print("BLOCKED: decide needs --print or --file")
        return 2
    try:
        obj = json.loads(Path(a.file).read_text())
        answers = obj["answers"]
        assert isinstance(answers, dict)
    except (OSError, ValueError, KeyError, AssertionError):
        print(f"BLOCKED: {a.file} is not {{\"answers\": {{question: answer}}}}")
        return 2
    by, err = bc.answer_by(obj, answers)
    if err:
        print(f"BLOCKED: {err}")
        return 2
    import backlog_answer  # O(1)
    qs = {q["question"]: q for q in bs.open_questions(d)}  # O(q)
    bad = []  # O(1)
    for t in list(answers):  # O(answers)
        if t not in qs:  # O(1) bs.answer reports it
            continue  # O(1)
        fixed = t == bs.SHIP_Q or t.startswith("Admit outside issue #")  # O(1)
        text, why = backlog_answer.answer_text(answers[t], backlog_answer.labels_of(qs[t]), fixed)  # O(len)
        if text is None:  # O(1)
            shown_t = "".join("?" if ord(c) < 32 or ord(c) == 127 else c for c in t)[:60]  # O(len)
            bad.append(f"BLOCKED: bad answer for {shown_t}: {why}")  # O(1)
        else:  # O(1)
            answers[t] = text  # O(1)
    if bad:  # O(1)
        print("\n".join(bad))  # O(answers)
        return 2  # O(1)
    steps, serr = backlog_answer.answer_steps(obj, answers, qs)  # O(answers * options)
    if serr:  # O(1)
        print(f"BLOCKED: {serr}")  # O(1)
        return 2  # O(1)
    for t in steps:  # O(steps)
        if t == bs.SHIP_Q or t.startswith("Admit outside issue #"):  # O(1)
            print(f"BLOCKED: steps: {t[:60]} takes no step")  # O(1)
            return 2  # O(1)
    res = {}

    def apply(data: dict[str, Any]) -> None:
        c = copy.deepcopy(data)
        errs = bs.answer(c, answers, by, _now())
        res["errs"] = errs
        res["steps"] = 0
        if not errs:
            for t, st in steps.items():  # O(steps * b)
                bid, sep, text = t.partition(": ")
                if sep and any(x.get("id") == bid for x in c.get("batches", [])):  # O(b)
                    res["steps"] += backlog_answer.add_steps(bs.batch(c, bid), {text: st})  # O(have)
            data.clear()
            data.update(c)
        res["open"] = len(bs.open_questions(data))
    bs.update(p, apply)
    if res["errs"]:
        print("\n".join(res["errs"]))
        return 2
    ruled, own = sum(1 for v in by.values() if v == "main"), sum(1 for v in by.values() if v == "user")  # O(answers)
    parts = ([f"{own} as the user's"] if own else []) + ([f"{ruled} ruled by main"] if ruled else [])  # O(1)
    print(f"recorded {len(answers)} answers" + (f" ({', '.join(parts)})" if parts else "") + f", {res['open']} open"
          + (f", {res['steps']} main steps (sl backlog status lists them)" if res["steps"] else ""))
    return 0


NOTE_HELP = "  --note FILE  standing note: FILE's text (at most 2000 characters) goes into every lead brief from now on; an empty file clears it; sl backlog note FILE stores it without starting a batch (backlog.py)"  # O(1) #504


def set_standing(root: Path) -> dict[str, Any]:
    """Hand the stored standing note and the open batches' files to the lead brief; returns them."""
    import backlog_brief  # O(1)
    import backlog_state as bs  # O(1)
    data = bs.load(bs.path(root))  # O(size)
    nt = data.get("note")  # O(1)
    backlog_brief.STANDING = {"note": nt["text"] if isinstance(nt, dict) and isinstance(nt.get("text"), str) else "", "owned": open_batches(data)}  # O(b)
    return backlog_brief.STANDING  # O(1)


def _arg_val(rest: list[str], flag: str) -> str | None:
    """The value of --flag V or --flag=V in rest, else None."""
    for i, x in enumerate(rest):  # O(args)
        if x == flag and i + 1 < len(rest):  # O(1)
            return rest[i + 1]  # O(1)
        if x.startswith(flag + "="):  # O(1)
            return x[len(flag) + 1:]  # O(1)
    return None  # O(1)


def _cap_line(root: Path, rest: list[str]) -> tuple[int | None, str]:
    """(cap, line) of the lead cap for a start without --cap; (None, "") when it does not apply."""
    if os.environ.get("SUPERLITE_FLEET_WORKER") or any(x in ("-h", "--help") or x == "--cap" or x.startswith("--cap=") for x in rest):  # O(args)
        return None, ""  # O(1)
    import backlog_cap  # O(1)
    return backlog_cap.start_cap(root, _arg_val(rest, "--model"), _arg_val(rest, "--config"))  # O(b + a*l)


def _with_cap(cmd: str, rest: list[str], root: Path) -> list[str]:
    """The argv for backlog_run: cmd and rest, plus --cap N (and its cap: line on stdout) when rest names no cap."""
    cap, line = _cap_line(root, rest)  # O(b)
    if cap is None:  # O(1)
        return [cmd] + rest  # O(args)
    print(line)  # O(1)
    return [cmd] + rest + ["--cap", str(cap)]  # O(args)


def _store_note(f: str) -> int:
    """Store FILE as the standing note (empty clears it), print the result and the running leads it missed; 2 when FILE is unreadable (#1113)."""
    import backlog_state as bs  # O(1)
    try:  # O(1)
        text = bs.read_note(f)  # O(len)
    except ValueError as e:  # O(1)
        print(f"BLOCKED: {e}")  # O(1)
        return 2  # O(1)
    p, src, res = bs.path(_root()), str(Path(f).resolve()), {}  # O(1)
    bs.update(p, lambda d: res.update(msg=bs.set_note(d, text, src, _now())))  # O(1)
    print(res["msg"])  # O(1)
    if text:  # O(1)
        for b in bs.load(p)["batches"]:  # O(b)
            if b["state"] in bs.ACTIVE and b.get("lead"):  # O(1)
                print(f"note: {b['id']} lead {b['lead']} started before this note; sl backlog tell {b['id']} --text \"$(cat {shlex.quote(src)})\" tells it")  # O(1)
    return 0  # O(1)


def cmd_note(a: argparse.Namespace) -> int:
    """sl backlog note FILE: store or clear the standing note and start nothing (#1113)."""
    if os.environ.get("SUPERLITE_FLEET_WORKER"):  # O(1)
        print("BLOCKED: sl backlog note runs only in the main session")  # O(1)
        return 2  # O(1)
    return _store_note(a.file)  # O(b)


def _start(argv: list[str]) -> int:
    """Route start: strip --note FILE, store it, hand the note and the open batches' files to the lead brief, then run it."""
    import backlog_run  # O(1)
    rest, f, i = [], None, 0  # O(1)
    while i < len(argv):  # O(args)
        x = argv[i]  # O(1)
        if x == "--note":  # O(1)
            if i + 1 >= len(argv):  # O(1)
                print("BLOCKED: --note needs a FILE")  # O(1)
                return 2  # O(1)
            f, i = argv[i + 1], i + 2  # O(1)
            continue  # O(1)
        if x.startswith("--note="):  # O(1)
            f, i = x[7:], i + 1  # O(1)
            continue  # O(1)
        rest.append(x)  # O(1)
        i += 1  # O(1)
    if f is not None and not os.environ.get("SUPERLITE_FLEET_WORKER"):  # O(1)
        rc = _store_note(f)  # O(b)
        if rc:  # O(1)
            return rc  # O(1)
    set_standing(_root())  # O(b)
    try:  # O(1)
        if any(x == "--room-wait" or x.startswith("--room-wait=") for x in rest):  # O(args)
            return backlog_run.main(["start"] + rest)  # O(start) the cap is read again each retry there
        return backlog_run.main(_with_cap("start", rest, _root()))  # O(start)
    except SystemExit:  # O(1)
        if any(x in ("-h", "--help") for x in rest):  # O(args)
            print(NOTE_HELP)  # O(1)
        raise  # O(1)


def _main_only(name: str, fn: Callable[..., str]) -> int:
    import backlog_state as bs  # O(1)
    if os.environ.get("SUPERLITE_FLEET_WORKER"):
        print(f"refused: sl backlog {name} runs only in the main session")
        return 2
    res = {}
    try:
        bs.update(bs.path(_root()), lambda data: res.update(msg=fn(bs, data)))
    except (ValueError, KeyError) as e:
        print(f"refused: {e.args[0]}")
        return 2
    print(res["msg"])
    return 0


def cmd_skip(a: argparse.Namespace) -> int:
    seen = {}  # O(1)

    def fn(bs: ModuleType, d: dict[str, Any]) -> str:
        hit = bs.skip_pick(d, a.issue)  # O(b * issues)
        msg: str = bs.skip_issue(d, a.issue)  # O(b)
        if hit is not None and hit["state"] == "parked" and hit.get("lead") and not any(b["id"] == hit["id"] for b in d["batches"]):  # O(b)
            seen.update(bid=hit["id"], lead=hit["lead"], repo=d.get("repo", ""))  # O(1)
        return msg  # O(1)
    rc = _main_only("skip", fn)
    if rc == 0 and seen:  # O(1) an emptied parked batch: its lead and ship lock go too
        import fleet  # O(1)
        try:  # O(1)
            fleet.stop(_root() / ".superlite", [seen["lead"]])  # O(w)
            print(f"{seen['bid']} lead {seen['lead']} stopped")  # O(1)
        except (Exception, SystemExit) as e:  # O(1)
            print(f"{seen['bid']} lead {seen['lead']} not stopped: {e}; sl fleet stop {seen['lead']}")  # O(1)
        try:  # O(1)
            import ship_lock  # O(1)
            ship_lock.release(ship_lock.lock_path(seen["repo"]), seen["bid"])  # O(1)
        except (OSError, ValueError):  # O(1)
            pass  # O(1)
    return rc  # O(1)


def add_issues(data: dict[str, Any], bid: str, text: str) -> str:
    """Add the issues in text (pin_list syntax) to the unshipped batch bid, or raise ValueError/KeyError (#1389)."""
    import backlog_state as bs  # O(1)
    b = bs.batch(data, bid)  # O(batches)
    plain = ",".join(x.lstrip("#") for x in re.split(r"[,\s]+", text or "") if x)  # O(len)
    replan = f"sl backlog plan --issues {plain} --add plans the issue"  # O(1)
    if b["state"] == "shipped":  # O(1)
        raise ValueError(f"{bid} is shipped; {replan}")  # O(1)
    if b.get("merged"):  # O(1)
        raise ValueError(f"{bid} already merged PR #{b.get('pr')}; {replan}")  # O(1)
    is_jira, ids = pin_list(text)  # O(len)
    if not ids:  # O(1)
        raise ValueError("no issue to add")  # O(1)
    source = data.get("source", {}).get("tracker")  # O(1)
    if source and is_jira != (source == "jira"):  # O(1)
        kind, reads = ("a Jira key", "GitHub") if is_jira else ("a GitHub number", "Jira")  # O(1)
        raise ValueError(f"{bs.ref(ids[0])} is {kind}, but this backlog reads {reads}")  # O(1)
    for n in ids:  # O(ids * (skipped + batches * issues))
        if n in data.get("skipped", []):  # O(skipped)
            raise ValueError(f"{bs.ref(n)} is skipped; sl backlog unskip {n} takes it back")  # O(1)
        held = next((o for o in data["batches"] if o["state"] != "shipped" and n in o.get("issues", [])), None)  # O(batches * issues)
        if held:  # O(1)
            raise ValueError(f"{bs.ref(n)} is in {held['id']} ({held['state']})")  # O(1)
    b["issues"] = b["issues"] + ids  # O(issues)
    if "outside" in data:  # O(1)
        data["outside"] = [o for o in data["outside"] if o.get("number") not in ids]  # O(outside * ids)
    one = len(ids) == 1  # O(1)
    msg = f"added {' '.join(bs.ref(n) for n in ids)} to {bid} ({b['state']}); "  # O(ids)
    it = "it" if one else "them"  # O(1)
    if b["state"] in ("planned", "parked"):  # O(1) the next start writes the brief; tell refuses both
        return msg + f"its lead brief lists {it}"  # O(1)
    first = f"sl backlog answer {bid} --file F first, then " if b["state"] == "needs_decision" else ""  # O(1) tell refuses until answered
    return msg + (f"its merge closes or moves {it}; its lead's brief predates {it}: "
                  f"{first}sl backlog tell {bid} --text T tells the lead")  # O(1)


def cmd_add(a: argparse.Namespace) -> int:
    """sl backlog add B <issues>, main session only (#1389)."""
    return _main_only("add", lambda bs, d: add_issues(d, a.batch, a.issues))  # O(b * issues)


def cmd_unskip(a: argparse.Namespace) -> int:
    import backlog_undo  # O(1)
    return _main_only("unskip", lambda bs, d: backlog_undo.unskip_issue(d, a.issue))  # O(skipped)


def cmd_reset(a: argparse.Namespace) -> int:
    import backlog_undo  # O(1)
    rc, lines = backlog_undo.reset_batch(_root(), a.batch, a.discard)  # O(git)
    print("\n".join(lines))  # O(lines)
    return rc  # O(1)


def cmd_park(a: argparse.Namespace) -> int:
    return _main_only("park", lambda bs, d: bs.park(d, a.batch, a.reason, a.after))  # O(b * links)


FILE_HELP = 'answers file {"answers": {question: answer}, "by": "user"|"main"|{question: "user"|"main"}}; "by" is required'  # O(1)
BY_LINE = ('answers file: {"answers": {"<question>": "<option label>"}, "by": "user"}; "by" is required: '
           '"user" (the user answered), "main" (main ruled) or {"<question>": "user" | "main"}')  # O(1)


def _in_progress_recheck(data: dict[str, Any], held: set[Any], root: Path, failed: list[str] | None) -> dict[Any, str | None]:
    """{number: new reason, or None to drop} for in-progress left-out entries, from one `hits` read; a failed read (worktrees, branches or Jira status) keeps them and adds its reason to `failed`."""
    import backlog_in_progress as bip  # O(1)
    import backlog_intake  # O(1)
    import backlog_state as bs  # O(1)
    ents = [o for o in data.get("outside", []) if bs._left_out(o) and o["reason"].startswith("not planned (in progress") and o.get("number") not in held]  # O(outside)
    if not ents or os.environ.get(bip.LIVE_ENV) == "0":  # O(1)
        return {}  # O(1)
    found, lines = bip.hits([{"number": o["number"]} for o in ents], any(isinstance(o["number"], str) for o in ents), root)  # O(network)
    blind = bool(lines)  # O(1)
    for ln in lines:  # O(lines)
        text = ln[len("in progress: "):] if ln.startswith("in progress: ") else ln  # O(1)
        text = text.removesuffix("; worktrees and branches still checked")  # O(1)
        if failed is not None and text not in failed:  # O(failed)
            failed.append(text)  # O(1)
    if blind:  # O(1)
        return {}  # O(1)
    out: dict[Any, Any] = {}  # O(1)
    for o in ents:  # O(ents * hits)
        left = backlog_intake.not_own(found.get(o["number"], []), data["batches"])  # O(hits * b)
        out[o["number"]] = f"not planned (in progress: {backlog_intake._clean(bip.label(left))})" if left else None  # O(1)
    return out  # O(ents)


def refresh_open(root: Path, failed: list[str] | None = None) -> dict[str, Any]:
    """Re-reads OPEN markers and left-out entries from the trackers and the in-progress entries from git; each failed read adds one text to `failed`."""
    import backlog_state as bs  # O(1)
    p = bs.path(root)  # O(1)
    data = bs.load(p)  # O(size)
    marked = {b["id"]: list(b["open_issues"]) for b in data["batches"] if b.get("open_issues")}  # O(b)
    held = {i for b in data["batches"] for i in b.get("issues", [])}  # O(b * issues)
    left = [o["number"] for o in data.get("outside", []) if bs._left_out(o) and o.get("number") not in held]  # O(outside)
    if not marked and not left:  # O(1)
        return {}  # O(1)
    import backlog_tracker  # O(1)
    union = list(dict.fromkeys([i for old in marked.values() for i in old] + left))  # O(issues)
    still = set(backlog_tracker.open_now(data.get("repo") or "", union, root, failed))  # O(network)
    gone = set(left) - still  # O(left)
    prog = _in_progress_recheck(data, held, root, failed)  # O(network)
    fresh = {bid: [i for i in old if i in still] for bid, old in marked.items()}  # O(b * issues)
    changed = {}  # O(1)

    def apply(d: dict[str, Any]) -> None:
        for b in d["batches"]:  # O(b)
            if b["id"] in fresh and b.get("open_issues") == marked[b["id"]] and fresh[b["id"]] != marked[b["id"]]:  # O(issues)
                b["open_issues"] = fresh[b["id"]]  # O(1)
                changed[b["id"]] = fresh[b["id"]]  # O(1)
        if gone:  # O(1)
            d["outside"] = [o for o in d.get("outside", []) if not (bs._left_out(o) and o.get("number") in gone)]  # O(outside)
        for o in list(d.get("outside", [])):  # O(outside)
            if bs._left_out(o) and o["reason"].startswith("not planned (in progress") and o.get("number") in prog:  # O(1)
                if prog[o["number"]] is None:  # O(1)
                    d["outside"].remove(o)  # O(outside)
                else:  # O(1)
                    o["reason"] = prog[o["number"]]  # O(1)
    bs.update(p, apply)  # O(size)
    return changed  # O(1)


def machine_line(root: str | Path) -> str:
    import trees  # O(1)
    try:  # O(1)
        free = shutil.disk_usage(root).free / 1024 ** 3  # O(1)
        floor, warn = trees.disk_levels()  # O(1)
        text = f"machine: {free:.1f} GB free disk"  # O(1)
        if floor > 0 and free < floor:  # O(1)
            text += f", below the {floor:g} GB floor (sl backlog start starts no lead)"  # O(1)
        elif warn > 0 and free < warn:  # O(1)
            text += f", below the {warn:g} GB warn level"  # O(1)
    except OSError:  # O(1)
        text = "machine: disk unknown"  # O(1)
    import ship_tool  # O(1)
    slot = f"{ship_tool.name()}-slot" if ship_tool.name() else None  # O(1)
    if not slot or not shutil.which(slot):  # O(1)
        return text  # O(1)
    try:  # O(1)
        r = subprocess.run([slot, "--busy"], capture_output=True, text=True, timeout=5)  # O(1)
        busy, total = r.stdout.split()  # O(1)
        if r.returncode != 0 or int(busy) < 0 or int(total) < 1:  # O(1)
            return text  # O(1)
        return f"{text}; build slots {int(busy)}/{int(total)} busy ({slot})"  # O(1)
    except (OSError, ValueError, subprocess.SubprocessError):  # O(1)
        return text  # O(1)


def disk_low(root: str | Path) -> bool:
    import trees  # O(1)
    try:  # O(1)
        warn = trees.disk_levels()[1]  # O(1)
        return warn > 0 and shutil.disk_usage(root).free / 1024 ** 3 < warn  # O(1)
    except OSError:  # O(1)
        return False  # O(1)


def owed_lines(d: dict[str, Any], bs: ModuleType) -> list[str]:
    """One line per batch that still owes simulators; one `simctl list` re-read drops the gone ones (#672)."""
    import backlog_run  # O(1)
    import trees  # O(1)
    owed = {b["id"]: list(b["simulators_owed"]) for b in d["batches"] if b.get("simulators_owed")}  # O(b)
    if not owed:  # O(1)
        return []  # O(1)
    present = trees.present_simulators([o["sim"] for v in owed.values() for o in v])  # O(simctl)
    if present is not None:  # O(1)
        keep = set(present)  # O(owed)
        kept = {k: [o for o in v if o["sim"] in keep] for k, v in owed.items()}  # O(owed)
        changed = kept != owed  # O(owed)
        owed = kept  # O(1)
        if not changed:  # O(1)
            return [backlog_run.simulators_owed_line(k, v) for k, v in owed.items() if v]  # O(owed)

        def apply(data: dict[str, Any]) -> None:
            for b in data["batches"]:  # O(b)
                if b["id"] in owed and b.get("simulators_owed"):  # O(1)
                    if owed[b["id"]]:  # O(1)
                        b["simulators_owed"] = owed[b["id"]]  # O(1)
                    else:  # O(1)
                        del b["simulators_owed"]  # O(1)
        bs.update(bs.path(_root()), apply)  # O(size)
    return [backlog_run.simulators_owed_line(k, v) for k, v in owed.items() if v]  # O(owed)


def version_line(root: Path, data: dict[str, Any]) -> str | None:
    """One status line when the main checkout's version differs from the newest shipped batch's version (#1688)."""
    import backlog_ship  # O(1)
    cur = backlog_ship._current_version(root)  # O(file)
    if not cur:  # O(1)
        return None  # O(1)
    best: tuple[tuple[int, ...], str, str] | None = None  # O(1)
    for b in data.get("batches", []):  # O(b)
        v = b.get("version")  # O(1)
        if b.get("state") != "shipped" or not isinstance(v, str) or not re.fullmatch(r"\d+\.\d+\.\d+", v):  # O(1)
            continue  # O(1)
        key = tuple(int(x) for x in v.split("."))  # O(1)
        if best is None or key > best[0]:  # O(1) a tie keeps the first batch
            best = (key, v, b["id"])  # O(1)
    if best is None or best[0] == tuple(int(x) for x in cur.split(".")):  # O(1)
        return None  # O(1)
    return f"main checkout: version {cur}, newest shipped {best[1]} ({best[2]})"  # O(1)


def cmd_status(a: argparse.Namespace) -> int:
    import backlog_state as bs  # O(1)
    failed: list[Any] = []  # O(1)
    refresh_open(_root(), failed)  # O(b * network)
    d = bs.load(bs.path(_root()))  # O(size)
    lines = bs.status_lines(d, all_=getattr(a, "all", False), sd=_root() / ".superlite")  # O(b)
    lines += owed_lines(d, bs)  # O(b)
    import usage_limits  # noqa: PLC0415 | O(1)
    limited = usage_limits.status_line()  # O(a)
    lines += [limited] if limited else []  # O(1)
    vl = version_line(_root(), d)  # O(b + file)
    if vl is not None:  # O(1)
        lines.append(vl)  # O(1)
    if failed:  # O(1)
        lines.append("re-check failed: " + "; ".join(failed) + "; their markers stay as last read")  # O(failed)
    if any(b["state"] in ("planned", "running", "needs_decision") for b in d["batches"]) or disk_low(_root()):  # O(b) machine line while leads run or start, or the disk is low, before any next: line
        lines.append(machine_line(_root()))  # O(1)
    if all(b["state"] == "shipped" for b in d["batches"]):  # O(b) no batch yet, or every batch shipped (#369)
        lines.append("next: sl backlog plan")  # O(1)
    nxt = parked_next(d)  # O(b)
    if nxt is not None:  # O(1)
        lines.append(nxt)  # O(1)
    if any(b["state"] == "planned" for b in d["batches"]):  # O(b) the cap a start would take; _cap_line skips a fleet worker
        cap_line = _cap_line(_root(), [])[1]  # O(b + a*l)
        if cap_line:  # O(1)
            lines.append(cap_line)  # O(1)
    print("\n".join(lines))  # O(lines)
    return 0  # O(1)


OWED_KINDS = (("u", "unverified", "unverified"), ("d", "undone", "left undone"), ("f", "followups", "follow-up"))  # O(1) id letter, batch key, label


def owed_items(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The round's unverified items, left-undone steps and follow-ups, in batch order, each with its filed key or None (#1389)."""
    import backlog_state as bs  # O(1)
    return [{"id": f"{b['id']}.{letter}{n}", "batch": b["id"], "kind": kind, "text": text,
             "filed": (b.get("filed") or {}).get(f"{letter}{n}"),
             "done": text in (b.get({"d": "undone_done", "u": "unverified_done"}.get(letter, "")) or []),
             **({"dropped": b["dropped"][f"{letter}{n}"]} if f"{letter}{n}" in (b.get("dropped") or {}) else {})}  # O(1) #1411
            for b in data.get("batches", []) if bs.in_round(data, b)  # O(b * round)
            for letter, key, kind in OWED_KINDS for n, text in enumerate(b.get(key) or [], 1)]  # O(items)


def _mark_filed(bs: ModuleType, data: dict[str, Any], marks: list[str]) -> str:
    """Store each ID=KEY mark on its batch's filed dict, or raise ValueError (#1389)."""
    known = {i["id"]: i for i in owed_items(data)}  # O(items)
    done = []  # O(1)
    for mark in marks:  # O(marks * batches)
        item, sep, key = mark.partition("=")  # O(len)
        if not sep:  # O(1)
            raise ValueError("--filed takes ID=KEY, such as B1.f1=#1450")  # O(1)
        bid, _, rest = item.partition(".")  # O(len)
        iid = f"{bid.upper()}.{rest.lower()}"  # O(len)
        if iid not in known:  # O(1)
            raise ValueError(f"unknown item {item}; sl backlog owed lists the ids")  # O(1)
        if GH_RE.fullmatch(key):  # O(1)
            key = "#" + key.lstrip("#")  # O(1)
        elif KEY_RE.fullmatch(key.upper()):  # O(1)
            key = key.upper()  # O(1)
        else:
            raise ValueError(f"not an issue key: {key}")  # O(1)
        bs.batch(data, known[iid]["batch"]).setdefault("filed", {})[rest.lower()] = key  # O(batches)
        done.append(f"filed: {iid} -> {key}")  # O(1)
    return "\n".join(done)  # O(marks)


def _mark_done(bs: ModuleType, data: dict[str, Any], marks: list[str]) -> str:
    """Record each left-undone step in its batch's undone_done and each unverified step in unverified_done, or raise ValueError (#1377, #1615)."""
    known = {i["id"]: i for i in owed_items(data)}  # O(items)
    out = []  # O(1)
    for mark in marks:  # O(marks * batches)
        bid, _, rest = mark.partition(".")  # O(len)
        iid = f"{bid.upper()}.{rest.lower()}"  # O(len)
        if iid not in known:  # O(1)
            raise ValueError(f"unknown item {mark}; sl backlog owed lists the ids")  # O(1)
        key = {"left undone": "undone_done", "unverified": "unverified_done"}.get(known[iid]["kind"])  # O(1)
        if not key:  # O(1)
            raise ValueError("--done takes a left-undone or unverified id such as B1.d1 or B1.u1")  # O(1)
        text = known[iid]["text"]  # O(1)
        marked = bs.batch(data, known[iid]["batch"]).setdefault(key, [])  # O(batches)
        if text not in marked:  # O(marked)
            marked.append(text)  # O(1)
        out.append(f"done: {iid}: {text}")  # O(1)
    return "\n".join(out)  # O(marks)


def _mark_dropped(bs: ModuleType, data: dict[str, Any], ids: list[str], reason: str) -> str:
    """Store the reason for each ID on its batch's dropped dict, or raise ValueError (#1411)."""
    known = {i["id"]: i for i in owed_items(data)}  # O(items)
    out = []  # O(1)
    for mark in ids:  # O(ids * batches)
        bid, _, rest = mark.partition(".")  # O(len)
        iid = f"{bid.upper()}.{rest.lower()}"  # O(len)
        if iid not in known:  # O(1)
            raise ValueError(f"unknown item {mark}; sl backlog owed lists the ids")  # O(1)
        bs.batch(data, known[iid]["batch"]).setdefault("dropped", {})[rest.lower()] = reason  # O(batches)
        out.append(f"dropped: {iid}: {reason}")  # O(1)
    return "\n".join(out)  # O(ids)


def cmd_followups(a: argparse.Namespace) -> int:
    """sl backlog followups [--file] [--allow TEXT]: see backlog_followups (#1411)."""
    import backlog_followups  # O(1)
    return backlog_followups.cmd_followups(a)  # O(items)


def cmd_owed(a: argparse.Namespace) -> int:
    """sl backlog owed [--filed ID=KEY] [--done ID] [--drop ID --reason TEXT]: what main still owes this round; marking is main only (#1389, #1377, #1411)."""
    import backlog_state as bs  # O(1)
    reason = " ".join((a.reason or "").split())  # O(len)
    bad = ("--reason goes with --drop" if a.reason is not None and not a.drop  # O(1)
           else "--drop needs --reason TEXT" if a.drop and not reason  # O(1)
           else "--reason takes 1 to 300 characters" if len(reason) > 300 else "")  # O(1)
    if bad:  # O(1)
        print(f"refused: {bad}")  # O(1)
        return 2  # O(1)
    if a.filed or a.done or a.drop:  # O(1)
        name = "owed --filed" if a.filed else "owed --done" if a.done else "owed --drop"  # O(1)
        rc = _main_only(name, lambda state, d: "\n".join(m for m in (_mark_filed(state, d, a.filed) if a.filed else "", _mark_done(state, d, a.done) if a.done else "", _mark_dropped(state, d, a.drop, reason) if a.drop else "") if m))  # O(marks * batches)
        if rc:  # O(1)
            return rc  # O(1)
    items = owed_items(bs.load(bs.path(_root())))  # O(size)
    if not items:  # O(1)
        print("owed: nothing in this round")  # O(1)
        return 0  # O(1)
    todo = [i for i in items if not i["filed"] and not i["done"] and "dropped" not in i]  # O(items)
    filed = [i for i in items if i["filed"]]  # O(items)
    done = [i for i in items if i["done"] and not i["filed"]]  # O(items)
    dropped = [i for i in items if "dropped" in i and not i["filed"] and not i["done"]]  # O(items)
    line = "{id} {kind}: {text}".format_map  # O(1)
    count = f", {len(dropped)} dropped" if dropped else ""  # O(1)
    out = [f"owed: {len(todo)} open, {len(filed)} filed, {len(done)} done{count} (sl backlog owed --filed ID=KEY marks one filed, --done ID marks a left-undone or unverified step done)", *map(line, todo)]  # O(items)
    if filed:  # O(1)
        out += ["filed:", *(f"{line(i)} -> {i['filed']}" for i in filed)]  # O(items)
    if done:  # O(1)
        out += ["done:", *map(line, done)]  # O(items)
    if dropped:  # O(1)
        out += ["dropped:", *(f"{line(i)} -> dropped: {i['dropped']}" for i in dropped)]  # O(items)
    print("\n".join(out))  # O(items)
    return 0  # O(1)


def _issue_arg(s: str) -> int | str:
    if s.isdigit():  # O(1)
        return int(s)  # O(1)
    if KEY_RE.fullmatch(s.upper()):  # O(1)
        return s.upper()  # O(1)
    raise argparse.ArgumentTypeError(f"not an issue number or Jira key: {s}")  # O(1)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    import autocommit  # O(1)
    rest, plan = autocommit.split_plan(argv)  # --plan P anywhere: moved to the end for every route's parser (#336, #1346) | O(len argv)
    argv = rest + (["--plan", plan] if plan else [])  # a valueless --plan is dropped | O(len argv)
    if argv and argv[0] == "start":
        return _start(argv[1:])
    if argv and argv[0] in ROUTED:
        import backlog_run  # O(1)
        return backlog_run.main(argv)
    if argv and argv[0] == "ship":
        import backlog_ship  # O(1)
        shipped: int = backlog_ship.main(argv[1:])
        return shipped
    if argv and argv[0] == "notes":
        if len(argv) < 2 or argv[1].startswith("-"):  # O(1)
            print("BLOCKED: usage: sl backlog notes B")  # O(1)
            return 2  # O(1)
        import backlog_ship  # O(1)
        noted: int = backlog_ship.main([argv[1], "notes"] + argv[2:])  # O(1)
        return noted  # O(1)
    ap = argparse.ArgumentParser(prog="sl backlog", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")  # O(1)
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # O(1)
    sub = ap.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("status", help="batches, questions and the next step")  # O(1)
    st.add_argument("--all", action="store_true", help="list every batch, also the shipped batches of earlier plan rounds (#406)")  # O(1)
    st.set_defaults(fn=cmd_status)  # O(1)
    pl = sub.add_parser("plan", help="triage the open issues into batches (--issues pins, --add, --reset, --proposal FILE)")
    pl.add_argument("--tier", default="sonnet")
    pl.add_argument("--timeout-min", type=int, default=60)
    pl.add_argument("--reset", action="store_true", help="drop the planned and parked batches and plan every open issue again; "
                    "shipped batches stay; refused while a batch is running or needs_decision")  # O(1) #369
    pl.add_argument("--add", action="store_true", help="with --issues: plan those issues as new batches next to the open batches; "
                    "running batches and the ship approval stay")  # O(1) #505
    pl.add_argument("--proposal", metavar="FILE")
    src = pl.add_mutually_exclusive_group()
    src.add_argument("--jql", metavar="QUERY")
    src.add_argument("--github", action="store_true", help="read GitHub issues and remember GitHub as the source")  # O(1)
    pl.add_argument("--max-batches", type=int, metavar="N", help="batches one plan round holds, 1 to 20 (default 7)")  # O(1)
    src.add_argument("--issues", metavar="LIST", help="pin the plan to these issues: GitHub numbers (362,#433) or Jira keys (PIX-1,PIX-2); the first item picks the source")  # O(1)
    pl.set_defaults(fn=cmd_plan)
    for name, text in (("start", "start the planned batches' leads (--note FILE stores a standing note; sl backlog note FILE stores it without starting a batch); without --cap: the cap: line's limit (machine room, accounts, overlap)"),
                       ("wait", "wait for running batches to finish or ask"),
                       ("run", "start, wait and start again until a batch needs main"),
                       ("answer", "answer a lead's question: answer B --file FILE"),
                       ("tell", "message a running lead: tell B --text T"),
                       ("ship", "ship a batch: ship B merge|done|..."),
                       ("notes", "print a batch's full reason, no-change text and notes: notes B")):  # O(1) routed before parsing; listed for --help
        sub.add_parser(name, help=text)  # O(1)
    ow = sub.add_parser("owed", help="list what main still owes this round (--filed ID=KEY marks one filed, --done ID marks a left-undone or unverified step done, --drop ID --reason TEXT closes one without an issue, main only)")  # O(1) #1389
    ow.add_argument("--filed", action="extend", nargs="+", metavar="ID=KEY")  # O(1)
    ow.add_argument("--drop", action="extend", nargs="+", metavar="ID")  # O(1) #1411
    ow.add_argument("--reason", metavar="TEXT")  # O(1) #1411
    ow.add_argument("--done", action="append", metavar="ID")  # O(1) #1377
    ow.set_defaults(fn=cmd_owed)  # O(1)
    fu = sub.add_parser("followups", help="draft each open follow-up of this round as an issue; --file files the clean drafts and marks each filed (main only)")  # O(1) #1411
    fu.add_argument("--file", action="store_true")  # O(1)
    fu.add_argument("--allow", action="append", metavar="TEXT", help="a text the privacy lint does not count (repeatable)")  # O(1)
    fu.set_defaults(fn=cmd_followups)  # O(1)
    de = sub.add_parser("decide", help="record the user's answers (--print, --file FILE, --approve-ship --source prompt); FILE needs \"by\": \"user\", \"main\" or {question: \"user\"|\"main\"}")
    de.add_argument("--print", action="store_true")
    de.add_argument("--batch")
    de.add_argument("--file", help=FILE_HELP)
    de.add_argument("--approve-ship", action="store_true", help="record a ship approval the user's prompt gave (needs --source prompt)")
    de.add_argument("--source")
    de.set_defaults(fn=cmd_decide)
    sk = sub.add_parser("skip", help="keep an issue out of every later plan")
    sk.add_argument("issue", type=_issue_arg)
    sk.set_defaults(fn=cmd_skip)
    ad = sub.add_parser("add", help="add issues to an unshipped batch: add B <issues> (main only)")  # O(1) #1389
    ad.add_argument("batch", type=str.upper)  # O(1)
    ad.add_argument("issues", help="GitHub numbers (362,#433) or Jira keys (PIX-1,PIX-2)")  # O(1)
    ad.set_defaults(fn=cmd_add)  # O(1)
    us = sub.add_parser("unskip", help="take an issue off the skipped list")  # O(1)
    us.add_argument("issue", type=_issue_arg)  # O(1)
    us.set_defaults(fn=cmd_unskip)  # O(1)
    pk = sub.add_parser("park", help="park a planned batch: park B --reason R; park B --after B2 resumes it once B2 shipped")  # O(1)
    pk.add_argument("batch")
    pk.add_argument("--reason")  # O(1)
    pk.add_argument("--after", nargs="+", metavar="B")  # O(1)
    pk.set_defaults(fn=cmd_park)
    rs = sub.add_parser("reset", help="stop a batch's lead and set it back to planned in a fresh worktree (--discard drops unmerged work)")  # O(1)
    rs.add_argument("batch")  # O(1)
    rs.add_argument("--discard", action="store_true")  # O(1)
    rs.set_defaults(fn=cmd_reset)  # O(1)
    nt = sub.add_parser("note", help="store FILE as the standing note every later lead brief carries (an empty file or /dev/null clears it); starts no batch")  # O(1)
    nt.add_argument("file")  # O(1)
    nt.set_defaults(fn=cmd_note)  # O(1)
    for sp in (st, pl, de, sk, ad, ow, fu, us, pk, rs, nt):  # O(1)
        sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")  # O(1)
    a = ap.parse_args(argv)
    try:
        rc: int = a.fn(a)
        return rc
    except RuntimeError as e:
        print(f"BLOCKED: {e}")
        return 3


if __name__ == "__main__":
    sys.exit(main())
