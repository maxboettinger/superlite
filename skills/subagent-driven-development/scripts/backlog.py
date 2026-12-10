#!/usr/bin/env python3
"""sl backlog: status, plan (triage worker proposes batches, or plan --proposal FILE applies a kept or repaired proposal through the same checks, no worker; over-long question texts are shortened and named; a plan clears the ship approval and lists left-out issues), decide (Max's answers; decide --print --batch cuts a lead's question like plan), skip <issue>, plan --jql/--issues reads a Jira backlog through acli, plan --issues also pins GitHub numbers (362,#433), issues an earlier cap left out are ranked first and named in the brief (#433), park <batch> --reason R (--after B2 resumes it once B2 shipped, #1365); a plan refused by planned or parked batches names --reset, and status with no batch open ends with next: sl backlog plan (#369); a plan records its round, status counts the shipped batches of earlier rounds in one line and status --all lists them (#406); start|wait|run|answer and ship are routed; plan --issues X --add plans an urgent issue next to open batches and keeps running ones and the ship approval (#505); start --note FILE stores a standing note every lead brief carries (#504); note FILE (#1113) stores or clears it and starts no batch; tell B --text T messages a running lead (#487); decide --file records who answered (by: user, main or a per-question map, #477) and decide --approve-ship --source prompt records an approval the user's prompt gave; skip also takes an issue out of a parked batch and stops a parked batch's lead once it is empty (#506); plan accepts the triage worker's own proposal (any batch id, depends on open batches, topic case slugged and named, #583), plans one pinned issue that names tracked files without a worker, and with --add prints only the batches it added and keeps the ship approval even when no batch is open (#583, #584); plan leaves out issues already shipped (a shipped batch, or a merged subject on the default branch; a pinned one is planned anyway), reads Jira keys the search missed by key, and status refreshes OPEN markers in one tracker query (#585); unskip <issue> and reset B [--discard] undo a skip and a started batch, --help lists every subcommand, a status with only parked batches ends with next:, decide --file takes the one answer rule (a label, or a label plus a note) and a pinned skipped issue names unskip, and plan offers sl backlog ship B done --pr N for a batch whose issues a merged PR already names (#586); a file two batches only append to (append_only) shows an overlap line without a hold, and `notes B` prints a batch's notes through ship (#602); plan --issues reads a pinned GitHub issue the lagging open-issue list misses by number, plans the found pins and prints a not-found line for the rest beside the batch table (#776); decide --print --batch B falls back to B's open plan questions when B has no lead question.json (#1073); plan reads issues from origin's repository (#1306); add B <issues> (main only) adds issues to an unshipped batch (#1389); owed lists the round's unverified items, left-undone steps and follow-ups; owed --filed ID=KEY marks one filed (#1389); followups drafts each open follow-up as an issue (privacy lint, --file files and marks it, #1411); owed --drop ID --reason R closes an item without an issue and --filed takes several ID=KEY pairs (#1411); owed --done also marks an unverified step verified (#1615)."""
from __future__ import annotations
import argparse
import copy
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Set as AbstractSet
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Callable
from types import ModuleType
from typing import Any
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package

TRUSTED = ("OWNER", "MEMBER", "COLLABORATOR")
MAX_BATCHES = 7
ISSUE_LIMIT = 200
ROUTED = ("start", "wait", "run", "answer", "tell")
KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-[1-9][0-9]*$")
GH_RE = re.compile(r"^#?[1-9][0-9]*$")
CAP_RE = re.compile(r"^not (?:planned \(cap\)|triaged \(\d+ cap\))$")
ACLI_TIMEOUT = 300
BLOCKS = ("paragraph", "heading", "codeBlock", "blockquote", "listItem", "tableRow", "panel", "rule")
MAX_DEPTH = 100


def _root() -> Path:
    import backlog_state as bs
    return bs.main_root(Path.cwd())


TEST_CMD = Path(".superlite") / "test-cmd.json"


def seed_test_cmd(root: Path, wt: Path) -> bool:
    """Copy the main checkout's .superlite/test-cmd.json into a new lead worktree (#334).

    Only when the main checkout has the file and the worktree has none (a lead's own file is kept).
    On True, backlog_run.cmd_start calls testcmd.record_seed(wt), which writes the copied bytes to the
    worktree's .superlite/test-cmd.seeded, so an unedited copy follows the main checkout's file (#638).
    A failed copy prints one stderr line and returns False; `backlog start` goes on."""
    src, dst = Path(root) / TEST_CMD, Path(wt) / TEST_CMD
    if not src.is_file() or os.path.lexists(dst):
        return False
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    except OSError as e:
        print(f"test-cmd.json not seeded into {wt}: {e}", file=sys.stderr)
        return False
    return True


ISSUES_JQ = (".[] | select(has(\"pull_request\") | not) | {number, title, body, author: {login: .user.login}, "
             "authorAssociation: .author_association}")
ISSUE_JQ = '{number, title, body, author: {login: .user.login}, authorAssociation: .author_association, state, pull: has("pull_request")}'
BODY_LIMIT = 4000  # characters of one issue body kept in the triage brief


def _body(s: object) -> str:
    s = str(s or "")
    return s if len(s) <= BODY_LIMIT else s[:BODY_LIMIT] + "\n[truncated]"


def _gh(args: list[str]) -> object:
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120)
        if r.returncode:
            raise RuntimeError(f"gh {' '.join(args[:2])} failed: {(r.stderr or '').strip()[:200]}")
        if "--paginate" in args:  # --jq output is one JSON object per line
            return [json.loads(x) for x in r.stdout.splitlines() if x.strip()]
        return json.loads(r.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"gh {' '.join(args[:2])} failed: {e}") from None


def _acli(args: list[str]) -> object:
    name = " ".join(args[:3])
    try:
        r = subprocess.run(["acli", *args], capture_output=True, text=True, timeout=ACLI_TIMEOUT)
    except FileNotFoundError:
        raise RuntimeError("acli not found: install the Atlassian CLI and run `acli jira auth login`") from None
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:  # ValueError: output not decodable
        raise RuntimeError(f"acli {name} failed: {e}") from None
    if r.returncode:
        msg = " ".join(re.sub(r"^[✗\s]+", "", (r.stderr or r.stdout or "").strip()).split())[:200]
        raise RuntimeError(f"acli {name} failed: {msg}")
    try:
        return json.loads(r.stdout)
    except (ValueError, RecursionError):
        raise RuntimeError(f"acli {name} gave no JSON") from None


def adf_text(node: object) -> str:
    """Plain text of an Atlassian Document Format value; iterative, nodes deeper than MAX_DEPTH are dropped."""
    out: list[Any] = []
    stack: list[Any] = [(node, 0)]
    while stack:
        n, depth = stack.pop()
        if isinstance(n, str):
            out.append(n)
            continue
        if not isinstance(n, dict) or depth > MAX_DEPTH:
            continue
        t, at = n.get("type"), n.get("attrs")
        at = at if isinstance(at, dict) else {}
        if t == "text":
            out.append(n.get("text") if isinstance(n.get("text"), str) else "")
        elif t == "hardBreak":
            out.append("\n")
        elif t == "mention":
            out.append(str(at.get("text") or ""))
        elif t == "emoji":
            out.append(str(at.get("text") or at.get("shortName") or ""))
        elif t in ("inlineCard", "blockCard"):
            out.append(str(at.get("url") or ""))
        else:
            kids = n.get("content") if isinstance(n.get("content"), list) else []
            if t in BLOCKS:
                stack.append(("\n", depth))
            stack.extend((k, depth + 1) for k in reversed(kids))
            if t == "listItem":
                stack.append(("- ", depth))
    return re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()


def jira_keys(text: str) -> list[str]:
    keys: list[str] = []
    for item in re.split(r"[,\s]+", text or ""):
        if not item:
            continue
        if not KEY_RE.fullmatch(item.upper()):
            raise ValueError(f"not a Jira key: {item}")
        if item.upper() not in keys:
            keys.append(item.upper())
    return keys


def pin_list(text: str) -> tuple[bool, list[Any]]:
    """--issues list: (False, [GitHub numbers]) or (True, [Jira keys]); the first item picks the source."""
    items = [x for x in re.split(r"[,\s]+", text or "") if x]
    if not items:
        return False, []
    if GH_RE.fullmatch(items[0]):
        nums: list[Any] = []
        for item in items:
            if not GH_RE.fullmatch(item):
                raise ValueError(f"not a GitHub issue number: {item}")
            if int(item.lstrip("#")) not in nums:
                nums.append(int(item.lstrip("#")))
        return False, nums
    if KEY_RE.fullmatch(items[0].upper()):
        return True, jira_keys(text)
    raise ValueError(f"not a GitHub issue number or Jira key: {items[0]}")


SLUG_PART = re.compile(r"[A-Za-z0-9_.-]+")
ORIGIN_RE = re.compile(r"(?:[a-z][a-z0-9+.-]*://(?:[^@/]*@)?([^/:]+)(?::\d+)?/|(?:[^@/:]*@)?([^/:]+):(?!//))(.+)", re.I)  # scheme://[user@]host[:port]/path, or scp's [user@]host:path


def origin_slug(root: Path) -> str | None:
    """owner/name of origin when it is a github.com remote, else None (#1306)."""
    try:
        r = subprocess.run(["git", "-C", str(root), "remote", "get-url", "origin"], capture_output=True, text=True, timeout=10)
    except (OSError, ValueError, subprocess.SubprocessError):  # ValueError: a URL that does not decode
        return None
    url = r.stdout.strip() if r.returncode == 0 else ""
    m = ORIGIN_RE.fullmatch(url)
    if not m or (m.group(1) or m.group(2)).lower() != "github.com" or url.lower().startswith("file:"):
        return None
    path: str = m.group(3)
    path = path[:-1] if path.endswith("/") else path
    path = path[:-4] if path.endswith(".git") else path
    parts = path.split("/")
    if len(parts) != 2 or any(not SLUG_PART.fullmatch(x) or x in (".", "..") for x in parts):
        return None
    return path


def _issue_path(repo: str, n: int) -> str:
    return f"repos/{repo or '{owner}/{repo}'}/issues/{n}"


def read_issue(n: int, repo: str = "") -> tuple[dict[str, Any] | None, str | None]:
    """(issue, None) for open issue n read by number, else (None, reason) (#776)."""
    try:
        r = _gh(["api", _issue_path(repo, n), "--jq", ISSUE_JQ])
    except RuntimeError as e:
        return None, " ".join(str(e).split(" failed: ", 1)[-1].split())[:120] or "gh failed"
    if not isinstance(r, dict) or r.get("number") != n:
        return None, "no issue in the answer"
    if r.get("pull"):
        return None, "a pull request"
    if str(r.get("state", "open")).lower() != "open":
        return None, "closed"
    return {k: v for k, v in r.items() if k not in ("state", "pull")}, None


PROBE_LIMIT = 10  # numbers a plain plan reads past the newest known one (#1148)
LAG_TAIL = "an issue filed in the last minutes may be missing: sl backlog plan --issues <n> --add plans it"


def newest_known(issues: list[Any], data: dict[str, Any], subjects: list[str]) -> int:
    """The highest issue number the plan already knows: the listing, backlog.json and the default branch's (#N) subjects (#1148)."""
    import backlog_intake as bi
    seen: list[Any] = []

    def add(v: object) -> None:
        if isinstance(v, int) and not isinstance(v, bool):
            seen.append(v)

    def many(v: object) -> None:
        for x in v if isinstance(v, list) else []:
            add(x)

    def nums(v: object) -> None:
        for x in v if isinstance(v, list) else []:
            add(x.get("number") if isinstance(x, dict) else None)

    data = data if isinstance(data, dict) else {}
    nums(issues)
    nums(data.get("outside"))
    batches = data.get("batches")
    for b in batches if isinstance(batches, list) else []:
        many(b.get("issues") if isinstance(b, dict) else None)
    many(data.get("admitted"))
    many(data.get("skipped"))
    titles = data.get("titles")
    for k in titles if isinstance(titles, dict) else []:
        if isinstance(k, str) and k.isascii() and k.isdigit():
            add(int(k))
    for s in subjects if isinstance(subjects, list) else []:
        m = bi.TRAIL_RE.search(str(s).partition("\t")[2])
        if m:
            add(int(m.group(1)))
    return max(seen, default=0)


def probe_new(top: int, limit: int = PROBE_LIMIT, repo: str = "") -> tuple[list[dict[str, Any]], list[str]]:
    """Open issues top+1 .. top+limit read by number, shaped like the listing, and the lines to print (#1148).
    Stops at the first 404; a pull request or a closed issue goes on."""
    found: list[Any] = []
    lines: list[str] = []
    for n in range(top + 1, top + limit + 1):
        try:
            r = _gh(["api", _issue_path(repo, n), "--jq", ISSUE_JQ])
        except RuntimeError as e:
            if "HTTP 404" in str(e):
                return found, lines
            why = " ".join(str(e).split(" failed: ", 1)[-1].split())[:120] or "gh failed"
            lines.append(f"listing: stopped reading by number at #{n} ({why}); {LAG_TAIL}")
            return found, lines
        if not isinstance(r, dict) or r.get("number") != n:
            return found, lines
        if r.get("pull") or str(r.get("state", "open")).lower() != "open":
            continue
        found.append({k: v for k, v in r.items() if k not in ("state", "pull")})
        lines.append(f"listing lag: #{n} read by number (not in the open-issue list yet)")
    lines.append(f"listing: read #{top + 1} to #{top + limit} by number and stopped at the {limit}-read cap; {LAG_TAIL}")
    return found, lines


def pinned_issues(issues: list[dict[str, Any]], nums: list[Any], missing: list[Any] | None = None, repo: str = "") -> list[dict[str, Any]]:
    """The issues of nums in nums order; one the list misses is read by number (#776). A miss is added to
    missing as (number, reason); without missing the first miss raises."""
    by = {i["number"]: i for i in issues}
    gone = []
    for n in nums:
        if n not in by:
            got, why = read_issue(n, repo)
            if got:
                by[n] = got
            else:
                gone.append((n, why))
    if gone and missing is None:
        raise RuntimeError(f"GitHub issue #{gone[0][0]} not found among the open issues nor read by number ({gone[0][1]})")
    if missing is not None:
        missing.extend(gone)
    return [by[n] for n in nums if n in by]


def carry_rounds(outside: object) -> dict[Any, int]:
    """{number: rounds} of the issues an earlier cap left out."""
    out: dict[Any, Any] = {}
    for o in outside if isinstance(outside, list) else []:
        if not isinstance(o, dict) or not isinstance(o.get("reason"), str) or not CAP_RE.fullmatch(o["reason"]):
            continue
        n = o.get("number")
        if isinstance(n, bool) or not isinstance(n, (int, str)):
            continue
        r = o.get("rounds")
        out[n] = r if isinstance(r, int) and not isinstance(r, bool) and r >= 1 else 1
    return out


JIRA_WORD = re.compile(r"(?i)\bjira\b")


def jira_named(root: Path) -> str | None:
    """The first of root/AGENTS.md, root/CLAUDE.md, root/.claude/CLAUDE.md that names Jira (its root-relative path), else None; an unreadable file does not."""
    for f in ("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md"):
        try:
            if JIRA_WORD.search((Path(root) / f).read_text(encoding="utf-8", errors="replace")):
                return f
        except OSError:
            continue
    return None


def remembered_source(source: object, root: Path) -> tuple[str | None, str | None, str | None]:
    """(jql, line, err) of a plain plan: the remembered source, else a refusal when the docs name Jira."""
    if isinstance(source, dict) and source.get("tracker") == "jira":
        jql = source.get("jql")
        if isinstance(jql, str) and jql.strip():
            return jql, f'source: Jira --jql "{jql}" (remembered from the last plan; --github, --jql or --issues picks another)', None
        return None, None, ('BLOCKED: the last plan read Jira issues by key and remembers no JQL; run sl backlog plan --jql "<query>", '
                            '--issues KEYS or --github')
    if isinstance(source, dict) and source.get("tracker") == "github":
        return None, None, None
    named = jira_named(root)
    if named:
        return None, None, (f'BLOCKED: no backlog source remembered and {named} names Jira; run sl backlog plan --jql "<query>" '
                            'for Jira issues or --github for GitHub issues (--issues pins single issues); a plain plan then reuses the choice')
    return None, None, None


def jira_issues(jql: str | None, keys: list[str] | None, missing: list[str] | None = None) -> list[dict[str, Any]]:
    if keys:
        jql = "key in (" + ", ".join(keys) + ")"
    assert jql is not None  # a plain Jira plan has a jql or keys
    res = _acli(["jira", "workitem", "search", "--jql", jql, "--fields", "key,summary,description", "--paginate", "--json"])
    if not isinstance(res, list):
        raise RuntimeError("acli search gave no issue list")
    found: list[Any] = []
    for it in res:
        key = it.get("key") if isinstance(it, dict) else None
        if not isinstance(key, str) or not KEY_RE.fullmatch(key):
            continue
        f = it.get("fields") if isinstance(it.get("fields"), dict) else {}
        found.append({"number": key, "title": str(f.get("summary") or ""), "body": _body(adf_text(f.get("description")))})
    if not keys:
        return found
    by = {x["number"]: x for x in found}
    lack = [k for k in keys if k not in by]
    if lack:  # the search missed these: read them by key
        import backlog_tracker
        more, lack = backlog_tracker.jira_by_key(lack)
        by.update({x["number"]: x for x in more})
    if lack and missing is None:
        raise RuntimeError(f"Jira issue {lack[0]} not found")
    if missing is not None:
        missing.extend(lack)
    return [by[k] for k in keys if k in by]


def _key_proposal(prop: object, keys: list[Any]) -> tuple[Any, dict[int, Any]]:
    """Copy of prop whose batch issues hold stand-in numbers: trusted key i -> i, any other item -> a number above; returns (copy, back)."""
    pos = {k: n for n, k in enumerate(keys, 1)}
    back = {n: k for k, n in pos.items()}
    odd: dict[Any, Any] = {}
    cp = copy.deepcopy(prop)
    bl = cp.get("batches") if isinstance(cp, dict) else None
    for b in bl if isinstance(bl, list) else []:
        its = b.get("issues") if isinstance(b, dict) else None
        if not isinstance(its, list):
            continue
        new = []
        for it in its:
            k = it.upper() if isinstance(it, str) else None
            if k in pos:
                new.append(pos[k])
                continue
            t = str(it)
            n = odd.setdefault(t, len(keys) + len(odd) + 1)
            back[n] = t
            new.append(n)
        b["issues"] = new
    return cp, back


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _num(bid: str) -> int:
    return int(re.sub(r"\D", "", bid) or 0)


def _renumber(new: list[dict[str, Any]], kept: list[dict[str, Any]]) -> list[dict[str, Any]]:
    base = max([_num(b["id"]) for b in kept], default=0)
    ids = {b["id"]: f"B{base + n}" for n, b in enumerate(new, 1)}
    for b in new:
        b["id"] = ids[b["id"]]
        b["depends"] = [ids.get(d, d) for d in b["depends"]]
        if isinstance(b.get("depends_why"), dict):
            b["depends_why"] = {ids.get(d, d): w for d, w in b["depends_why"].items()}
    return new


def _dlines(lines: list[str], before: list[str], new: list[dict[str, Any]], proposed: AbstractSet[str] = frozenset()) -> list[str]:
    """The prune repair lines with both batch ids renamed to the stored ids; a backlog id stays; a line naming a batch separate merged away is dropped (#742)."""
    ids = dict(zip(before, [b["id"] for b in new]))
    lines = [ln for ln in lines if all(i in ids or i not in proposed for i in re.findall(r"\bB\d+\b", ln.split(":")[1]))]
    return [re.sub(r"^(depends: )(B\d+)( (?:no longer )?waits for )(B\d+)", lambda m: m[1] + ids.get(m[2], m[2]) + m[3] + ids.get(m[4], m[4]), ln) for ln in lines]


def _tracked(root: Path) -> list[str]:
    """The files git tracks in root; [] when git fails."""
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-files"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    return r.stdout.splitlines() if r.returncode == 0 else []


def _subjects(root: Path, ref: str) -> list[str]:
    """First-parent subjects of ref as 'sha<TAB>subject' lines, newest first; [] when git fails."""
    try:
        r = subprocess.run(["git", "-C", str(root), "log", "--first-parent", "-n", "2000", "--format=%h%x09%s", ref], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    return r.stdout.splitlines() if r.returncode == 0 else []


def added_lines(data: dict[str, Any], ids: list[str], pin: list[Any] | None) -> list[str]:
    """What --add prints: the table header and the rows of the added batches, the pinned issues left out, the open-questions line (#583)."""
    import backlog_state as bs
    rows = bs.status_lines(data, all_=True)
    keep: list[str] = [x for x in rows if x.startswith("batch | issues | ") or x.split(" | ", 1)[0] in ids or x.partition(":")[0].removeprefix("step ") in ids and x.startswith("step ")]
    keep = keep if len(keep) > 1 else []
    held = set(pin or [])
    cut = {**data, "outside": [o for o in data.get("outside", []) if isinstance(o, dict) and o.get("number") in held]}
    out: list[str] = keep + bs.left_out_lines(cut) + [x for x in rows if x.startswith("questions: ")]
    return out


def _author(i: dict[str, Any]) -> str:
    a = i.get("author")
    login: str = a.get("login", "") if isinstance(a, dict) else str(a or "")
    return login


def _triage(sd: Path, root: Path, trusted: list[dict[str, Any]], repo: str, tier: str, timeout_min: int, carry: dict[Any, int] | None = None, cap: int | None = None, open_: list[dict[str, Any]] | None = None, pinned: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, list[str] | None]:
    """Run the triage worker; returns (proposal, None) or (None, error line list)."""
    import backlog_brief
    import fleet
    import fleet_io
    from superlite.core.stores import fleet as fleet_store
    brief = sd / "briefs" / "triage.md"
    brief.parent.mkdir(parents=True, exist_ok=True)
    ctx = {"repo": repo, "max_batches": cap or MAX_BATCHES, "carry": carry or {}, "open": open_ or []}
    if pinned is not None:  # the brief builds its own Pinned: line (#622)
        ctx["pinned"] = pinned
    brief.write_text(backlog_brief.triage_brief(trusted, ctx))
    if not fleet_store.is_on(sd):
        fleet.main(["on", "--plan", str(sd)])
    w = fleet.spawn(sd, sd, tier, root, role="research")
    assert w is not None  # spawn returns a worker or raises
    wid = w["id"]
    import herdr_client as hc
    try:
        fleet_io.send_brief(sd, wid, str(brief), "triage")
    except hc.HerdrError as e:
        try:
            fleet.stop(sd, [wid])
        except (Exception, SystemExit):
            pass
        return None, [f"BLOCKED: triage worker {wid} got no brief ({e}); worker stopped"]
    deadline = time.time() + timeout_min * 60
    while True:
        if fleet_io.wait(sd, [wid], 540000):
            break
        if time.time() >= deadline:
            return None, [f"BLOCKED: triage worker {wid} did not finish in {timeout_min} minutes"]
    import backlog_checks as bc
    rp = sd / "fleet" / "reports" / "triage.md"
    try:
        text = rp.read_text()
    except OSError:
        text = ""
    prop = bc.proposal_from(text)
    if prop is None:
        why = bc.proposal_error(text)
        if why:
            return None, [f"BLOCKED: proposal block is not valid JSON: {why}; repair it in {rp} and run sl backlog plan --proposal {rp}"]
        return None, ["BLOCKED: no proposal block in the triage report"]
    return prop, None


def _plan_flags(a: argparse.Namespace) -> str:
    """The flags of this plan that a repairing plan --proposal run needs again, shell-quoted; "" for a plain plan (#1316)."""
    out = [x for n in ("issues", "jql") if getattr(a, n, None) is not None for x in (f"--{n}", shlex.quote(getattr(a, n)))]
    if getattr(a, "max_batches", None) is not None:
        out += ["--max-batches", str(a.max_batches)]
    out += [f"--{n}" for n in ("add", "reset", "github") if getattr(a, n, False)]
    return " ".join(out)


def _read_proposal(f: str) -> tuple[dict[str, Any] | None, str | None]:
    import backlog_checks as bc
    try:
        text = Path(f).read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as e:
        return None, f"BLOCKED: proposal {f} unreadable: {e}"
    try:
        o = json.loads(text)
    except (ValueError, RecursionError):
        o = bc.proposal_from(text)
    if not isinstance(o, dict):
        why = bc.proposal_error(text)
        if why:
            return None, f"BLOCKED: proposal {f} is not valid JSON: {why}"
        return None, f"BLOCKED: proposal {f} holds no JSON object"
    return o, None


RESET_HINT = "; sl backlog plan --reset drops them and plans every open issue again (shipped batches stay)"  # #369
BUSY_HINT = "; --reset is refused too while a batch is running or needs_decision"  # #369


def open_refusal(open_: list[dict[str, Any]], busy: list[dict[str, Any]]) -> str:
    """The plan refusal while batches are open; it names --reset only when only planned or parked batches block (#369)."""
    head = "BLOCKED: backlog has open batches (" + ", ".join(f"{b['id']} {b['state']}" for b in open_) + ")"
    return head + (BUSY_HINT if busy else RESET_HINT)


ADD_HINT = "; --add plans the --issues next to them"  # #505


def open_batches(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The batches not shipped yet as {id, state, files}, in id order."""
    rows = [{"id": b["id"], "state": b["state"], "files": list(b.get("files", [])), **({"append_only": list(b["append_only"])} if b.get("append_only") else {})} for b in data.get("batches", []) if b["state"] != "shipped"]
    return sorted(rows, key=lambda b: _num(b["id"]))


def overlap_lines(new: list[dict[str, Any]], open_: list[dict[str, Any]]) -> list[str]:
    """One line per new batch and open batch that share files; says who holds the files."""
    import backlog_checks as bc
    out = []
    for n in new:
        for o in open_:
            both = bc.serial_files(n, o)
            if not both:
                shared = bc.appended_files(n, o)
                if shared:
                    shown = ", ".join(shared[:3]) + (f" (+{len(shared) - 3} more)" if len(shared) > 3 else "")
                    out.append(f"overlap: {n['id']} shares {shown} with {o['id']} ({o['state']}): append-only in both, no hold; conflicts resolve at the ship rebase")
                continue
            shown = ", ".join(both[:3]) + (f" (+{len(both) - 3} more)" if len(both) > 3 else "")
            tail = f"start holds {n['id']} until {o['id']} ships" if o["state"] in ("running", "needs_decision") else "whichever starts first holds the files"
            out.append(f"overlap: {n['id']} shares {shown} with {o['id']} ({o['state']}): {tail}")
    return out


def _left_out(n: int | str, title: str, why: str, carry: dict[Any, int]) -> dict[str, Any]:
    """An outside[] entry for a left-out issue; a cap entry seen before counts its rounds."""
    e = {"number": n, "title": title, "reason": why}
    if CAP_RE.fullmatch(why) and carry.get(n, 0) + 1 >= 2:
        e["rounds"] = carry.get(n, 0) + 1
    return e


def offer_lines(new: list[dict[str, Any]], merged: dict[Any, str]) -> list[str]:
    """One offer per new batch whose issues all name the same merged PR: `ship B done --pr N` records it (#586)."""
    import backlog_state as bs
    out = []
    for b in new:
        iss = b.get("issues") or []
        refs = {merged.get(n) for n in iss}
        if not iss or len(refs) != 1:
            continue
        m = re.fullmatch(r"PR #(\d+)", str(next(iter(refs))))
        if m:
            out.append(f"offer: {b['id']} holds only {' '.join(bs.ref(n) for n in iss)}, named by merged PR #{m.group(1)}: "
                       f"sl backlog ship {b['id']} done --pr {m.group(1)} records it as shipped (no lead, no worktree)")
    return out


def parked_next(data: dict[str, Any]) -> str | None:
    """The next: line when every open batch is parked (#586); None otherwise."""
    open_ = [b for b in data.get("batches", []) if b["state"] != "shipped"]
    if not open_ or any(b["state"] != "parked" for b in open_):
        return None
    one = len(open_) == 1
    return (f"next: sl backlog start {' '.join(b['id'] for b in open_)} resumes the parked batch{'' if one else 'es'}, "
            f"or sl backlog plan --reset drops {'it' if one else 'them'} and plans every open issue again")


def _drop_shipped(data: dict[str, Any], pin: list[Any] | None) -> list[Any]:
    """The outside entries without the issues of shipped batches; a pinned one stays, marked so left_out_lines lists it (#1298)."""
    done = {n for b in data["batches"] if b["state"] == "shipped" for n in b.get("issues", [])}
    kept = [o for o in data["outside"] if not isinstance(o, dict) or o.get("number") not in done or o.get("number") in (pin or [])]
    return [{**o, "pinned": True} if isinstance(o, dict) and o.get("number") in done else o for o in kept]


def cmd_plan(a: argparse.Namespace) -> int:
    import backlog_checks as bc
    import backlog_intake as bi
    import backlog_state as bs
    proposal = getattr(a, "proposal", None)
    root = _root()
    sd, p = root / ".superlite", bs.path(root)
    d = bs.load(p)
    open_ = [b for b in d["batches"] if b["state"] != "shipped"]
    busy = [b for b in open_ if b["state"] in ("running", "needs_decision")]  # --reset never drops these
    add = add_flag = bool(getattr(a, "add", False))
    if add and getattr(a, "issues", None) is None:
        print("BLOCKED: --add needs --issues")
        return 2
    if add and a.reset:
        print("BLOCKED: --add and --reset exclude each other")
        return 2
    add = add and bool(open_)  # without open batches it is a plain pinned plan
    if open_ and not add and (not a.reset or busy):
        print(open_refusal(open_, busy) + (ADD_HINT if getattr(a, "issues", None) is not None else ""))
        return 2
    import backlog_run
    for line in backlog_run.sync_main(root, str(d.get("repo") or "")):  # one git fast-forward, never raises
        print(line, flush=True)
    prop = None
    if proposal is not None:
        prop, perr = _read_proposal(proposal)
        if perr:
            print(perr)
            return 2
    jql, keys, pin, pin_jira = getattr(a, "jql", None), None, None, False
    cap = getattr(a, "max_batches", None)
    if cap is not None and not 1 <= cap <= 20:
        print("BLOCKED: --max-batches: 1 to 20")
        return 2
    github = bool(getattr(a, "github", False))
    if getattr(a, "issues", None) is not None:
        try:
            pin_jira, pin = pin_list(a.issues)
        except ValueError as e:
            print(f"BLOCKED: --issues: {e}")
            return 2
        if not pin:
            print("BLOCKED: --issues is empty")
            return 2
        for n in pin:
            if n in d["skipped"]:
                r = '#' + str(n) if isinstance(n, int) else n
                print(f"BLOCKED: --issues: {r} is skipped; sl backlog unskip {n} takes it back")
                return 2
        keys = pin if pin_jira else None
        if add:
            for b in open_:
                hit = next((n for n in pin if n in b.get("issues", [])), None)
                if hit is not None:
                    print(f"BLOCKED: --issues: {bs.ref(hit)} is in {b['id']} ({b['state']})")
                    return 2
    if jql is not None and not jql.strip():
        print("BLOCKED: --jql is empty")
        return 2
    line = None
    if jql is None and getattr(a, "issues", None) is None and not github:  # a plain plan reuses the remembered source
        jql, line, err = remembered_source(d.get("source"), root)
        if err:
            print(err)
            return 2
    if line:
        print(line)
    cap = cap or MAX_BATCHES
    jira = jql is not None or keys is not None
    notes: list[Any] = []
    slug = origin_slug(root)
    info: Any = _gh(["repo", "view", *([slug] if slug else []), "--json", "nameWithOwner,visibility,defaultBranchRef"])
    repo = (info.get("nameWithOwner") if isinstance(info, dict) else None) or ""
    br = info.get("defaultBranchRef") if isinstance(info, dict) else None
    ref = br["name"] if isinstance(br, dict) and isinstance(br.get("name"), str) and br["name"] else "HEAD"
    subjects = [] if jira else _subjects(root, ref)  # Jira reads its subjects after the issues
    issues: Any  # parsed JSON or the Jira issue list
    if jira:
        gone: list[Any] = []
        issues = jira_issues(jql, keys, gone if keys else None)
        if gone and keys is not None and len(gone) == len(keys):
            print(f"BLOCKED: Jira issue {gone[0]} not found")
            return 3
        for k in gone:
            notes.append(f"not found: {k} (Jira search and read by key); sl backlog plan --issues {k} --add retries it")
        pin = [k for k in pin if k not in gone] if gone and pin is not None else pin
        keys = [k for k in keys if k not in gone] if gone and keys is not None else keys
    else:
        listed: Any = _gh(["api", "--paginate", f"repos/{repo or '{owner}/{repo}'}/issues?state=open&per_page=100", "--jq", ISSUES_JQ])
        issues = listed
        if pin is not None:
            gone = []
            issues = pinned_issues(issues, pin, gone, repo)
            if gone and len(gone) == len(pin):
                print(f"BLOCKED: GitHub issue #{gone[0][0]} not found among the open issues nor read by number ({gone[0][1]})")
                return 3
            for n, why in gone:
                hint = "" if why in ("closed", "a pull request") else f"; sl backlog plan --issues {n} --add retries it"
                notes.append(f"not found: #{n} (not in the open-issue list; read by number: {why}){hint}")
            if gone:
                lost = {g[0] for g in gone}
                pin = [n for n in pin if n not in lost]
    if not jira and pin is None and proposal is None:  # a plain GitHub plan reads issues past the lagging list by number (#1148)
        found, plines = probe_new(newest_known(issues, d, subjects), repo=repo)
        listed = {i["number"] for i in issues}
        issues = issues + [f for f in found if f["number"] not in listed]
        notes += plines
    carry = carry_rounds(d["outside"])
    issues = sorted(issues, key=lambda i: -carry.get(i["number"], 0))
    rest = issues[ISSUE_LIMIT:]
    issues = issues[:ISSUE_LIMIT]
    admitted, skipped = set(d["admitted"]), set(d["skipped"])
    public = not jira and info.get("visibility") == "PUBLIC"
    trusted, outside = [], []
    for i in issues:
        n = i["number"]
        if n in skipped:
            continue
        if not public or i.get("authorAssociation") in TRUSTED or n in admitted:
            trusted.append({"number": n, "title": i.get("title", ""), "body": _body(i.get("body"))})
        else:
            outside.append({"number": n, "title": i.get("title", ""), "author": _author(i)})
    subjects = _subjects(root, ref) if jira else subjects
    merged = bi.merged_refs(subjects, jira)
    trusted, cnotes = bi.with_comments(trusted, info.get("nameWithOwner") or "", public, jira)
    notes += cnotes
    trusted, more, lines = bi.split_shipped(trusted, d["batches"], merged, pin or [])
    outside += [_left_out(m["number"], m["title"], m["reason"], carry) for m in more]
    notes += lines
    if not trusted and proposal is None and (more or lines):
        busy = any(str(m.get("reason", "")).startswith("not planned (in progress") for m in more)  # an in-progress issue was left out (#956)
        print("\n".join(notes + ["nothing to plan: every issue is already shipped" + (" or in progress" if busy else "")]))
        return 0
    if not trusted and not outside and proposal is None:  # nothing open to triage: start no worker (#1148)
        print("\n".join(notes + ["nothing to plan: no open issue to triage"]))
        return 0
    head = subjects[0].split("\t", 1)[0] if subjects else None
    try:
        import backlog_ship
        version = backlog_ship._current_version(root)
    except Exception:
        version = None
    one = trusted[0] if len(trusted) == 1 and pin is not None and len(pin) == 1 and trusted[0]["number"] == pin[0] else None
    if proposal is None and one is not None:  # one pinned issue that names tracked files needs no worker (#583)
        files = bi.named_files(one["body"], _tracked(root))
        if files:
            n = one["number"]
            prop = {"status": "DONE", "summary": "fast path", "batches": [{"id": "B1", "topic": bc.topic_slug(one["title"]) or bc.topic_slug(f"issue {n}"),
                                                                          "issues": [n], "files": files, "depends": [], "decisions": []}]}
            notes.append(f"fast path: {bs.ref(n)} names {', '.join(files)}; no triage worker")
    if prop is None:
        extra: dict[str, Any] = {**({"open_": open_batches(d)} if add else {}), **({"pinned": {"head": head, "version": version}} if pin is not None else {})}
        prop, err = _triage(sd, root, trusted, info["nameWithOwner"], a.tier, a.timeout_min, carry, cap, **extra)
        if err:
            print("\n".join(err))
            flags = _plan_flags(a) if err[0].startswith("BLOCKED: proposal block is not valid JSON") else ""
            if flags:  # without them the repair command plans something else or is refused
                print(f"keep this plan's flags on that command: {flags}")
            return 3
    assert prop is not None  # _triage returns a proposal or error lines
    if isinstance(prop.get("batches"), list) and not prop["batches"] and str(prop.get("status", "DONE")).startswith("DONE"):
        reasons = bc.left_out_reasons(prop, {t["number"] for t in trusted})
        groups: dict[Any, Any] = {}
        for t in trusted:
            groups.setdefault(f"not planned (triage: {reasons[t['number']]})" if t["number"] in reasons else "not planned (triage)", []).append(bs.ref(t["number"]))
        out = list(notes) + [f"{r}: {' '.join(ns)}" for r, ns in groups.items()]
        if proposal is None:
            why = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(prop.get("summary", ""))).split())[:300]
            out.append(f"triage worker {prop.get('status', '?')}: {why or 'no summary'}")
        out.append("nothing to plan: the proposal holds no batch; sl backlog skip <issue> keeps an issue out of every later plan")
        print("\n".join(out))
        return 0  # nothing stored
    topics = bc.normalise_topics(prop)
    cuts = bc.cut_lines(bc.fit_proposal(prop))
    known_b = frozenset(b["id"] for b in d["batches"] if b["state"] == "shipped" or add)  # only batches that survive this plan
    back: dict[int, Any] = {}
    if jira:
        cp, back = _key_proposal(prop, [t["number"] for t in trusted])
        batches, errs = bc.check_proposal(cp, set(range(1, len(trusted) + 1)), known_b, keys=back)
        errs = [re.sub(r"(?:(?<=unknown issue )|^)#(\d+)(?= is in |$)", lambda m: back.get(int(m.group(1)), m.group(0)), e).replace("list of numbers", "list of Jira keys") for e in errs]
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
        nb = len(prop["batches"]) if isinstance(prop.get("batches"), list) else 0
        held = f" (the proposal holds {nb} batch{'' if nb == 1 else 'es'})"
        print("BLOCKED: proposal rejected\n" + "\n".join(errs[:5]) + where + ("" if proposal is not None else f"\ntriage worker {prop.get('status', '?')}: {why or 'no summary'}{held}"))
        if topics:
            print("\n".join(topics))
        if cuts:
            print("\n".join(cuts))
        return 3
    if pin:
        notes += bi.blocked_lines(prop, pin, version)
    batches, dlines = bc.prune_depends(batches, [b for b in d["batches"] if b["id"] in known_b])
    proposed = {b["id"] for b in batches}
    batches = bc.separate(batches)
    before = [b["id"] for b in batches]
    if jira:
        for b in batches:
            b["issues"] = [back[n] for n in b["issues"]]
    planned = {n for b in batches for n in b["issues"]}
    why_out = "not planned (cap)" if len(prop["batches"]) >= cap else "not planned (triage)"
    reasons = bc.left_out_reasons(prop, {t["number"] for t in trusted})
    outside += [_left_out(t["number"], t["title"], f"not planned (triage: {reasons[t['number']]})" if t["number"] in reasons else why_out, carry)
                for t in trusted if t["number"] not in planned]
    outside += [_left_out(i["number"], i.get("title", ""), f"not triaged ({ISSUE_LIMIT} cap)", carry)
                for i in rest if i["number"] not in skipped]
    shown = {}
    made: list[Any] = []

    pinned: list[Any] = pin or []  # --add always comes with --issues

    def apply(data: dict[str, Any]) -> None:
        if add:  # open batches stay; only a pinned issue now in one of them refuses
            clash = next(((n, b) for b in data["batches"] if b["state"] != "shipped" for n in pinned if n in b.get("issues", [])), None)
            if clash:
                raise RuntimeError("backlog changed while " + ("the proposal was checked" if proposal else "triage ran") + f" ({bs.ref(clash[0])} is in {clash[1]['id']} {clash[1]['state']})")
            was = open_batches(data)
            data["titles"] = {**(data.get("titles") or {}), **{str(t["number"]): t["title"] for t in trusted}}
            data["outside"] = outside + [o for o in data["outside"] if not (isinstance(o, dict) and o.get("number") in pinned)]
            data["outside"] = _drop_shipped(data, pin)
            new = _renumber(copy.deepcopy(batches), data["batches"])
            shown["dlines"] = _dlines(dlines, before, new, proposed)
            data["batches"] += new
            data["round"] = (data["round"] if isinstance(data.get("round"), list) else [b["id"] for b in was]) + [x["id"] for x in new]
            made[:] = new
            shown["lines"] = added_lines(data, [x["id"] for x in new], pin) + overlap_lines(new, was)
            return
        live = [b for b in data["batches"] if b["state"] != "shipped" and (not a.reset or b["state"] in ("running", "needs_decision"))]
        if live:  # a batch changed while the triage worker ran: never overwrite it
            raise RuntimeError("backlog changed while " + ("the proposal was checked" if proposal else "triage ran") + " (" + ", ".join(f"{b['id']} {b['state']}" for b in live) + ")")
        shown["dropped"] = copy.deepcopy([b for b in data["batches"] if b["state"] != "shipped"]) if a.reset else []
        data["batches"] = [b for b in data["batches"] if b["state"] == "shipped"]
        data["repo"] = info["nameWithOwner"]
        data["titles"] = {str(t["number"]): t["title"] for t in trusted}
        data["outside"] = outside + ([o for o in data["outside"] if isinstance(o, dict) and isinstance(o.get("number"), (int, str))
                                     and o["number"] not in pin and isinstance(o["number"], str) == pin_jira] if pin else [])
        data["outside"] = _drop_shipped(data, pin)
        if not add_flag:  # --add keeps the ship approval (#584)
            data["approved_ship"] = None
        prev = data.get("source")
        if jql is not None:
            data["source"] = {"tracker": "jira", "jql": jql}
        elif keys is not None:
            old = prev.get("jql") if isinstance(prev, dict) and prev.get("tracker") == "jira" else None
            data["source"] = {"tracker": "jira", "jql": old} if isinstance(old, str) and old.strip() else {"tracker": "jira"}
        else:
            data["source"] = {"tracker": "github"}
        data["max_batches"] = cap
        new = _renumber(copy.deepcopy(batches), data["batches"])
        shown["dlines"] = _dlines(dlines, before, new, proposed)
        data["batches"] += new
        data["round"] = [x["id"] for x in new]
        made[:] = new
        shown["lines"] = added_lines(data, [x["id"] for x in new], pin) if add_flag else bs.status_lines(data)
    bs.update(p, apply)
    drops = []
    if shown.get("dropped"):
        import backlog_run
        for b in shown["dropped"]:
            if b.get("worktree"):
                drops += backlog_run.drop_worktree(root, b)
    print("\n".join(shown["lines"] + offer_lines(made, merged) + notes + shown.get("dlines", []) + topics + cuts + drops))
    return 0


def cmd_decide(a: argparse.Namespace) -> int:
    import backlog_checks as bc
    import backlog_state as bs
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
            shape, steps = bc.ask_shape({"questions": bs.open_questions(d)})
            print(json.dumps(shape, indent=2))
            for line in steps:
                print(line, file=sys.stderr)
            print(BY_LINE, file=sys.stderr)
            return 0
        try:
            b = bs.batch(d, a.batch)
        except (KeyError, TypeError, ValueError) as e:
            print(f"BLOCKED: unknown batch {a.batch}" if isinstance(e, KeyError) else f"BLOCKED: {a.batch} question.json unreadable: {e}")
            return 3
        def plan_questions() -> int:
            mine = [x for x in bs.open_questions(d) if x["question"].startswith(f"{a.batch}: ")]
            if not mine:
                print(f"{a.batch} has no open question")
                return 0
            shape, steps = bc.ask_shape({"questions": mine})
            print(json.dumps(shape, indent=2))
            for line in steps:
                print(line, file=sys.stderr)
            print(BY_LINE, file=sys.stderr)
            return 0
        if not b.get("worktree"):
            return plan_questions()
        try:
            q = json.loads((Path(b["worktree"]) / ".superlite" / "question.json").read_text())
        except FileNotFoundError:
            return plan_questions()
        except (KeyError, TypeError, OSError, ValueError, RecursionError) as e:
            print(f"BLOCKED: {a.batch} question.json unreadable: {e}")
            return 3
        cuts = bc.fit_question(q)
        errs = bc.check_question(q)
        if errs:
            print(f"BLOCKED: {a.batch} question.json invalid: " + "; ".join(errs[:5]))
            return 3
        shape, steps = bc.ask_shape(bc.clean_question(q))
        print(json.dumps(shape, indent=2))
        for line in bc.cut_lines(cuts) + steps:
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
    import backlog_answer
    qs = {q["question"]: q for q in bs.open_questions(d)}
    bad = []
    for t in list(answers):
        if t not in qs:  # bs.answer reports it
            continue
        fixed = t == bs.SHIP_Q or t.startswith("Admit outside issue #")
        text, why = backlog_answer.answer_text(answers[t], backlog_answer.labels_of(qs[t]), fixed)
        if text is None:
            shown_t = "".join("?" if ord(c) < 32 or ord(c) == 127 else c for c in t)[:60]
            bad.append(f"BLOCKED: bad answer for {shown_t}: {why}")
        else:
            answers[t] = text
    if bad:
        print("\n".join(bad))
        return 2
    steps, serr = backlog_answer.answer_steps(obj, answers, qs)
    if serr:
        print(f"BLOCKED: {serr}")
        return 2
    for t in steps:
        if t == bs.SHIP_Q or t.startswith("Admit outside issue #"):
            print(f"BLOCKED: steps: {t[:60]} takes no step")
            return 2
    res = {}

    def apply(data: dict[str, Any]) -> None:
        c = copy.deepcopy(data)
        errs = bs.answer(c, answers, by, _now())
        res["errs"] = errs
        res["steps"] = 0
        if not errs:
            for t, st in steps.items():
                bid, sep, text = t.partition(": ")
                if sep and any(x.get("id") == bid for x in c.get("batches", [])):
                    res["steps"] += backlog_answer.add_steps(bs.batch(c, bid), {text: st})
            data.clear()
            data.update(c)
        res["open"] = len(bs.open_questions(data))
    bs.update(p, apply)
    if res["errs"]:
        print("\n".join(res["errs"]))
        return 2
    ruled, own = sum(1 for v in by.values() if v == "main"), sum(1 for v in by.values() if v == "user")
    parts = ([f"{own} as the user's"] if own else []) + ([f"{ruled} ruled by main"] if ruled else [])
    print(f"recorded {len(answers)} answers" + (f" ({', '.join(parts)})" if parts else "") + f", {res['open']} open"
          + (f", {res['steps']} main steps (sl backlog status lists them)" if res["steps"] else ""))
    return 0


NOTE_HELP = "  --note FILE  standing note: FILE's text (at most 2000 characters) goes into every lead brief from now on; an empty file clears it; sl backlog note FILE stores it without starting a batch (backlog.py)"  # #504


def set_standing(root: Path) -> dict[str, Any]:
    """Hand the stored standing note and the open batches' files to the lead brief; returns them."""
    import backlog_brief
    import backlog_state as bs
    data = bs.load(bs.path(root))
    nt = data.get("note")
    backlog_brief.STANDING = {"note": nt["text"] if isinstance(nt, dict) and isinstance(nt.get("text"), str) else "", "owned": open_batches(data)}
    return backlog_brief.STANDING


def _arg_val(rest: list[str], flag: str) -> str | None:
    """The value of --flag V or --flag=V in rest, else None."""
    for i, x in enumerate(rest):
        if x == flag and i + 1 < len(rest):
            return rest[i + 1]
        if x.startswith(flag + "="):
            return x[len(flag) + 1:]
    return None


def _cap_line(root: Path, rest: list[str]) -> tuple[int | None, str]:
    """(cap, line) of the lead cap for a start without --cap; (None, "") when it does not apply."""
    if os.environ.get("SUPERLITE_FLEET_WORKER") or any(x in ("-h", "--help") or x == "--cap" or x.startswith("--cap=") for x in rest):
        return None, ""
    import backlog_cap
    return backlog_cap.start_cap(root, _arg_val(rest, "--model"), _arg_val(rest, "--config"))


def _with_cap(cmd: str, rest: list[str], root: Path) -> list[str]:
    """The argv for backlog_run: cmd and rest, plus --cap N (and its cap: line on stdout) when rest names no cap."""
    cap, line = _cap_line(root, rest)
    if cap is None:
        return [cmd] + rest
    print(line)
    return [cmd] + rest + ["--cap", str(cap)]


def _store_note(f: str) -> int:
    """Store FILE as the standing note (empty clears it), print the result and the running leads it missed; 2 when FILE is unreadable (#1113)."""
    import backlog_state as bs
    try:
        text = bs.read_note(f)
    except ValueError as e:
        print(f"BLOCKED: {e}")
        return 2
    p, src, res = bs.path(_root()), str(Path(f).resolve()), {}
    bs.update(p, lambda d: res.update(msg=bs.set_note(d, text, src, _now())))
    print(res["msg"])
    if text:
        for b in bs.load(p)["batches"]:
            if b["state"] in bs.ACTIVE and b.get("lead"):
                print(f"note: {b['id']} lead {b['lead']} started before this note; sl backlog tell {b['id']} --text \"$(cat {shlex.quote(src)})\" tells it")
    return 0


def cmd_note(a: argparse.Namespace) -> int:
    """sl backlog note FILE: store or clear the standing note and start nothing (#1113)."""
    if os.environ.get("SUPERLITE_FLEET_WORKER"):
        print("BLOCKED: sl backlog note runs only in the main session")
        return 2
    return _store_note(a.file)


def _start(argv: list[str]) -> int:
    """Route start: strip --note FILE, store it, hand the note and the open batches' files to the lead brief, then run it."""
    import backlog_run
    rest, f, i = [], None, 0
    while i < len(argv):
        x = argv[i]
        if x == "--note":
            if i + 1 >= len(argv):
                print("BLOCKED: --note needs a FILE")
                return 2
            f, i = argv[i + 1], i + 2
            continue
        if x.startswith("--note="):
            f, i = x[7:], i + 1
            continue
        rest.append(x)
        i += 1
    if f is not None and not os.environ.get("SUPERLITE_FLEET_WORKER"):
        rc = _store_note(f)
        if rc:
            return rc
    set_standing(_root())
    try:
        if any(x == "--room-wait" or x.startswith("--room-wait=") for x in rest):
            return backlog_run.main(["start"] + rest)  # the cap is read again each retry there
        return backlog_run.main(_with_cap("start", rest, _root()))
    except SystemExit:
        if any(x in ("-h", "--help") for x in rest):
            print(NOTE_HELP)
        raise


def _main_only(name: str, fn: Callable[..., str]) -> int:
    import backlog_state as bs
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
    seen = {}

    def fn(bs: ModuleType, d: dict[str, Any]) -> str:
        hit = bs.skip_pick(d, a.issue)
        msg: str = bs.skip_issue(d, a.issue)
        if hit is not None and hit["state"] == "parked" and hit.get("lead") and not any(b["id"] == hit["id"] for b in d["batches"]):
            seen.update(bid=hit["id"], lead=hit["lead"], repo=d.get("repo", ""))
        return msg
    rc = _main_only("skip", fn)
    if rc == 0 and seen:  # an emptied parked batch: its lead and ship lock go too
        import fleet
        try:
            fleet.stop(_root() / ".superlite", [seen["lead"]])
            print(f"{seen['bid']} lead {seen['lead']} stopped")
        except (Exception, SystemExit) as e:
            print(f"{seen['bid']} lead {seen['lead']} not stopped: {e}; sl fleet stop {seen['lead']}")
        try:
            import ship_lock
            ship_lock.release(ship_lock.lock_path(seen["repo"]), seen["bid"])
        except (OSError, ValueError):
            pass
    return rc


def add_issues(data: dict[str, Any], bid: str, text: str) -> str:
    """Add the issues in text (pin_list syntax) to the unshipped batch bid, or raise ValueError/KeyError (#1389)."""
    import backlog_state as bs
    b = bs.batch(data, bid)
    plain = ",".join(x.lstrip("#") for x in re.split(r"[,\s]+", text or "") if x)
    replan = f"sl backlog plan --issues {plain} --add plans the issue"
    if b["state"] == "shipped":
        raise ValueError(f"{bid} is shipped; {replan}")
    if b.get("merged"):
        raise ValueError(f"{bid} already merged PR #{b.get('pr')}; {replan}")
    is_jira, ids = pin_list(text)
    if not ids:
        raise ValueError("no issue to add")
    source = data.get("source", {}).get("tracker")
    if source and is_jira != (source == "jira"):
        kind, reads = ("a Jira key", "GitHub") if is_jira else ("a GitHub number", "Jira")
        raise ValueError(f"{bs.ref(ids[0])} is {kind}, but this backlog reads {reads}")
    for n in ids:
        if n in data.get("skipped", []):
            raise ValueError(f"{bs.ref(n)} is skipped; sl backlog unskip {n} takes it back")
        held = next((o for o in data["batches"] if o["state"] != "shipped" and n in o.get("issues", [])), None)
        if held:
            raise ValueError(f"{bs.ref(n)} is in {held['id']} ({held['state']})")
    b["issues"] = b["issues"] + ids
    if "outside" in data:
        data["outside"] = [o for o in data["outside"] if o.get("number") not in ids]
    one = len(ids) == 1
    msg = f"added {' '.join(bs.ref(n) for n in ids)} to {bid} ({b['state']}); "
    it = "it" if one else "them"
    if b["state"] in ("planned", "parked"):  # the next start writes the brief; tell refuses both
        return msg + f"its lead brief lists {it}"
    first = f"sl backlog answer {bid} --file F first, then " if b["state"] == "needs_decision" else ""  # tell refuses until answered
    return msg + (f"its merge closes or moves {it}; its lead's brief predates {it}: "
                  f"{first}sl backlog tell {bid} --text T tells the lead")


def cmd_add(a: argparse.Namespace) -> int:
    """sl backlog add B <issues>, main session only (#1389)."""
    return _main_only("add", lambda bs, d: add_issues(d, a.batch, a.issues))


def cmd_unskip(a: argparse.Namespace) -> int:
    import backlog_undo
    return _main_only("unskip", lambda bs, d: backlog_undo.unskip_issue(d, a.issue))


def cmd_reset(a: argparse.Namespace) -> int:
    import backlog_undo
    rc, lines = backlog_undo.reset_batch(_root(), a.batch, a.discard)
    print("\n".join(lines))
    return rc


def cmd_park(a: argparse.Namespace) -> int:
    return _main_only("park", lambda bs, d: bs.park(d, a.batch, a.reason, a.after))


FILE_HELP = 'answers file {"answers": {question: answer}, "by": "user"|"main"|{question: "user"|"main"}}; "by" is required'
BY_LINE = ('answers file: {"answers": {"<question>": "<option label>"}, "by": "user"}; "by" is required: '
           '"user" (the user answered), "main" (main ruled) or {"<question>": "user" | "main"}')


def _in_progress_recheck(data: dict[str, Any], held: set[Any], root: Path, failed: list[str] | None) -> dict[Any, str | None]:
    """{number: new reason, or None to drop} for in-progress left-out entries, from one `hits` read; a failed read (worktrees, branches or Jira status) keeps them and adds its reason to `failed`."""
    import backlog_in_progress as bip
    import backlog_intake
    import backlog_state as bs
    ents = [o for o in data.get("outside", []) if bs._left_out(o) and o["reason"].startswith("not planned (in progress") and o.get("number") not in held]
    if not ents or os.environ.get(bip.LIVE_ENV) == "0":
        return {}
    found, lines = bip.hits([{"number": o["number"]} for o in ents], any(isinstance(o["number"], str) for o in ents), root)
    blind = bool(lines)
    for ln in lines:
        text = ln[len("in progress: "):] if ln.startswith("in progress: ") else ln
        text = text.removesuffix("; worktrees and branches still checked")
        if failed is not None and text not in failed:
            failed.append(text)
    if blind:
        return {}
    out: dict[Any, Any] = {}
    for o in ents:
        left = backlog_intake.not_own(found.get(o["number"], []), data["batches"])
        out[o["number"]] = f"not planned (in progress: {backlog_intake._clean(bip.label(left))})" if left else None
    return out


def refresh_open(root: Path, failed: list[str] | None = None) -> dict[str, Any]:
    """Re-reads OPEN markers and left-out entries from the trackers and the in-progress entries from git; each failed read adds one text to `failed`."""
    import backlog_state as bs
    p = bs.path(root)
    data = bs.load(p)
    marked = {b["id"]: list(b["open_issues"]) for b in data["batches"] if b.get("open_issues")}
    held = {i for b in data["batches"] for i in b.get("issues", [])}
    left = [o["number"] for o in data.get("outside", []) if bs._left_out(o) and o.get("number") not in held]
    if not marked and not left:
        return {}
    import backlog_tracker
    union = list(dict.fromkeys([i for old in marked.values() for i in old] + left))
    still = set(backlog_tracker.open_now(data.get("repo") or "", union, root, failed))
    gone = set(left) - still
    prog = _in_progress_recheck(data, held, root, failed)
    fresh = {bid: [i for i in old if i in still] for bid, old in marked.items()}
    changed = {}

    def apply(d: dict[str, Any]) -> None:
        for b in d["batches"]:
            if b["id"] in fresh and b.get("open_issues") == marked[b["id"]] and fresh[b["id"]] != marked[b["id"]]:
                b["open_issues"] = fresh[b["id"]]
                changed[b["id"]] = fresh[b["id"]]
        if gone:
            d["outside"] = [o for o in d.get("outside", []) if not (bs._left_out(o) and o.get("number") in gone)]
        for o in list(d.get("outside", [])):
            if bs._left_out(o) and o["reason"].startswith("not planned (in progress") and o.get("number") in prog:
                if prog[o["number"]] is None:
                    d["outside"].remove(o)
                else:
                    o["reason"] = prog[o["number"]]
    bs.update(p, apply)
    return changed


def machine_line(root: str | Path) -> str:
    import trees
    try:
        free = shutil.disk_usage(root).free / 1024 ** 3
        floor, warn = trees.disk_levels()
        text = f"machine: {free:.1f} GB free disk"
        if floor > 0 and free < floor:
            text += f", below the {floor:g} GB floor (sl backlog start starts no lead)"
        elif warn > 0 and free < warn:
            text += f", below the {warn:g} GB warn level"
    except OSError:
        text = "machine: disk unknown"
    import ship_tool
    slot = f"{ship_tool.name()}-slot" if ship_tool.name() else None
    if not slot or not shutil.which(slot):
        return text
    try:
        r = subprocess.run([slot, "--busy"], capture_output=True, text=True, timeout=5)
        busy, total = r.stdout.split()
        if r.returncode != 0 or int(busy) < 0 or int(total) < 1:
            return text
        return f"{text}; build slots {int(busy)}/{int(total)} busy ({slot})"
    except (OSError, ValueError, subprocess.SubprocessError):
        return text


def disk_low(root: str | Path) -> bool:
    import trees
    try:
        warn = trees.disk_levels()[1]
        return warn > 0 and shutil.disk_usage(root).free / 1024 ** 3 < warn
    except OSError:
        return False


def owed_lines(d: dict[str, Any], bs: ModuleType) -> list[str]:
    """One line per batch that still owes simulators; one `simctl list` re-read drops the gone ones (#672)."""
    import backlog_run
    import trees
    owed = {b["id"]: list(b["simulators_owed"]) for b in d["batches"] if b.get("simulators_owed")}
    if not owed:
        return []
    present = trees.present_simulators([o["sim"] for v in owed.values() for o in v])
    if present is not None:
        keep = set(present)
        kept = {k: [o for o in v if o["sim"] in keep] for k, v in owed.items()}
        changed = kept != owed
        owed = kept
        if not changed:
            return [backlog_run.simulators_owed_line(k, v) for k, v in owed.items() if v]

        def apply(data: dict[str, Any]) -> None:
            for b in data["batches"]:
                if b["id"] in owed and b.get("simulators_owed"):
                    if owed[b["id"]]:
                        b["simulators_owed"] = owed[b["id"]]
                    else:
                        del b["simulators_owed"]
        bs.update(bs.path(_root()), apply)
    return [backlog_run.simulators_owed_line(k, v) for k, v in owed.items() if v]


def version_line(root: Path, data: dict[str, Any]) -> str | None:
    """One status line when the main checkout's version differs from the newest shipped batch's version (#1688)."""
    import backlog_ship
    cur = backlog_ship._current_version(root)
    if not cur:
        return None
    best: tuple[tuple[int, ...], str, str] | None = None
    for b in data.get("batches", []):
        v = b.get("version")
        if b.get("state") != "shipped" or not isinstance(v, str) or not re.fullmatch(r"\d+\.\d+\.\d+", v):
            continue
        key = tuple(int(x) for x in v.split("."))
        if best is None or key > best[0]:  # a tie keeps the first batch
            best = (key, v, b["id"])
    if best is None or best[0] == tuple(int(x) for x in cur.split(".")):
        return None
    return f"main checkout: version {cur}, newest shipped {best[1]} ({best[2]})"


def cmd_status(a: argparse.Namespace) -> int:
    import backlog_state as bs
    failed: list[Any] = []
    refresh_open(_root(), failed)
    d = bs.load(bs.path(_root()))
    lines = bs.status_lines(d, all_=getattr(a, "all", False), sd=_root() / ".superlite")
    lines += owed_lines(d, bs)
    import usage_limits  # noqa: PLC0415
    limited = usage_limits.status_line()
    lines += [limited] if limited else []
    vl = version_line(_root(), d)
    if vl is not None:
        lines.append(vl)
    if failed:
        lines.append("re-check failed: " + "; ".join(failed) + "; their markers stay as last read")
    if any(b["state"] in ("planned", "running", "needs_decision") for b in d["batches"]) or disk_low(_root()):  # machine line while leads run or start, or the disk is low, before any next: line
        lines.append(machine_line(_root()))
    if all(b["state"] == "shipped" for b in d["batches"]):  # no batch yet, or every batch shipped (#369)
        lines.append("next: sl backlog plan")
    nxt = parked_next(d)
    if nxt is not None:
        lines.append(nxt)
    if any(b["state"] == "planned" for b in d["batches"]):  # the cap a start would take; _cap_line skips a fleet worker
        cap_line = _cap_line(_root(), [])[1]
        if cap_line:
            lines.append(cap_line)
    print("\n".join(lines))
    return 0


OWED_KINDS = (("u", "unverified", "unverified"), ("d", "undone", "left undone"), ("f", "followups", "follow-up"))  # id letter, batch key, label


def owed_items(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The round's unverified items, left-undone steps and follow-ups, in batch order, each with its filed key or None (#1389)."""
    import backlog_state as bs
    return [{"id": f"{b['id']}.{letter}{n}", "batch": b["id"], "kind": kind, "text": text,
             "filed": (b.get("filed") or {}).get(f"{letter}{n}"),
             "done": text in (b.get({"d": "undone_done", "u": "unverified_done"}.get(letter, "")) or []),
             **({"dropped": b["dropped"][f"{letter}{n}"]} if f"{letter}{n}" in (b.get("dropped") or {}) else {})}  # #1411
            for b in data.get("batches", []) if bs.in_round(data, b)
            for letter, key, kind in OWED_KINDS for n, text in enumerate(b.get(key) or [], 1)]


def _mark_filed(bs: ModuleType, data: dict[str, Any], marks: list[str]) -> str:
    """Store each ID=KEY mark on its batch's filed dict, or raise ValueError (#1389)."""
    known = {i["id"]: i for i in owed_items(data)}
    done = []
    for mark in marks:
        item, sep, key = mark.partition("=")
        if not sep:
            raise ValueError("--filed takes ID=KEY, such as B1.f1=#1450")
        bid, _, rest = item.partition(".")
        iid = f"{bid.upper()}.{rest.lower()}"
        if iid not in known:
            raise ValueError(f"unknown item {item}; sl backlog owed lists the ids")
        if GH_RE.fullmatch(key):
            key = "#" + key.lstrip("#")
        elif KEY_RE.fullmatch(key.upper()):
            key = key.upper()
        else:
            raise ValueError(f"not an issue key: {key}")
        bs.batch(data, known[iid]["batch"]).setdefault("filed", {})[rest.lower()] = key
        done.append(f"filed: {iid} -> {key}")
    return "\n".join(done)


def _mark_done(bs: ModuleType, data: dict[str, Any], marks: list[str]) -> str:
    """Record each left-undone step in its batch's undone_done and each unverified step in unverified_done, or raise ValueError (#1377, #1615)."""
    known = {i["id"]: i for i in owed_items(data)}
    out = []
    for mark in marks:
        bid, _, rest = mark.partition(".")
        iid = f"{bid.upper()}.{rest.lower()}"
        if iid not in known:
            raise ValueError(f"unknown item {mark}; sl backlog owed lists the ids")
        key = {"left undone": "undone_done", "unverified": "unverified_done"}.get(known[iid]["kind"])
        if not key:
            raise ValueError("--done takes a left-undone or unverified id such as B1.d1 or B1.u1")
        text = known[iid]["text"]
        marked = bs.batch(data, known[iid]["batch"]).setdefault(key, [])
        if text not in marked:
            marked.append(text)
        out.append(f"done: {iid}: {text}")
    return "\n".join(out)


def _mark_dropped(bs: ModuleType, data: dict[str, Any], ids: list[str], reason: str) -> str:
    """Store the reason for each ID on its batch's dropped dict, or raise ValueError (#1411)."""
    known = {i["id"]: i for i in owed_items(data)}
    out = []
    for mark in ids:
        bid, _, rest = mark.partition(".")
        iid = f"{bid.upper()}.{rest.lower()}"
        if iid not in known:
            raise ValueError(f"unknown item {mark}; sl backlog owed lists the ids")
        bs.batch(data, known[iid]["batch"]).setdefault("dropped", {})[rest.lower()] = reason
        out.append(f"dropped: {iid}: {reason}")
    return "\n".join(out)


def cmd_followups(a: argparse.Namespace) -> int:
    """sl backlog followups [--file] [--allow TEXT]: see backlog_followups (#1411)."""
    import backlog_followups
    return backlog_followups.cmd_followups(a)


def cmd_owed(a: argparse.Namespace) -> int:
    """sl backlog owed [--filed ID=KEY] [--done ID] [--drop ID --reason TEXT]: what main still owes this round; marking is main only (#1389, #1377, #1411)."""
    import backlog_state as bs
    reason = " ".join((a.reason or "").split())
    bad = ("--reason goes with --drop" if a.reason is not None and not a.drop
           else "--drop needs --reason TEXT" if a.drop and not reason
           else "--reason takes 1 to 300 characters" if len(reason) > 300 else "")
    if bad:
        print(f"refused: {bad}")
        return 2
    if a.filed or a.done or a.drop:
        name = "owed --filed" if a.filed else "owed --done" if a.done else "owed --drop"
        rc = _main_only(name, lambda state, d: "\n".join(m for m in (_mark_filed(state, d, a.filed) if a.filed else "", _mark_done(state, d, a.done) if a.done else "", _mark_dropped(state, d, a.drop, reason) if a.drop else "") if m))
        if rc:
            return rc
    items = owed_items(bs.load(bs.path(_root())))
    if not items:
        print("owed: nothing in this round")
        return 0
    todo = [i for i in items if not i["filed"] and not i["done"] and "dropped" not in i]
    filed = [i for i in items if i["filed"]]
    done = [i for i in items if i["done"] and not i["filed"]]
    dropped = [i for i in items if "dropped" in i and not i["filed"] and not i["done"]]
    line = "{id} {kind}: {text}".format_map
    count = f", {len(dropped)} dropped" if dropped else ""
    out = [f"owed: {len(todo)} open, {len(filed)} filed, {len(done)} done{count} (sl backlog owed --filed ID=KEY marks one filed, --done ID marks a left-undone or unverified step done)", *map(line, todo)]
    if filed:
        out += ["filed:", *(f"{line(i)} -> {i['filed']}" for i in filed)]
    if done:
        out += ["done:", *map(line, done)]
    if dropped:
        out += ["dropped:", *(f"{line(i)} -> dropped: {i['dropped']}" for i in dropped)]
    print("\n".join(out))
    return 0


def _issue_arg(s: str) -> int | str:
    if s.isdigit():
        return int(s)
    if KEY_RE.fullmatch(s.upper()):
        return s.upper()
    raise argparse.ArgumentTypeError(f"not an issue number or Jira key: {s}")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    import autocommit
    rest, plan = autocommit.split_plan(argv)  # --plan P anywhere: moved to the end for every route's parser (#336, #1346)
    argv = rest + (["--plan", plan] if plan else [])  # a valueless --plan is dropped
    if argv and argv[0] == "start":
        return _start(argv[1:])
    if argv and argv[0] in ROUTED:
        import backlog_run
        return backlog_run.main(argv)
    if argv and argv[0] == "ship":
        import backlog_ship
        shipped: int = backlog_ship.main(argv[1:])
        return shipped
    if argv and argv[0] == "notes":
        if len(argv) < 2 or argv[1].startswith("-"):
            print("BLOCKED: usage: sl backlog notes B")
            return 2
        import backlog_ship
        noted: int = backlog_ship.main([argv[1], "notes"] + argv[2:])
        return noted
    ap = argparse.ArgumentParser(prog="sl backlog", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--plan", help="accepted and ignored (#336)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("status", help="batches, questions and the next step")
    st.add_argument("--all", action="store_true", help="list every batch, also the shipped batches of earlier plan rounds (#406)")
    st.set_defaults(fn=cmd_status)
    pl = sub.add_parser("plan", help="triage the open issues into batches (--issues pins, --add, --reset, --proposal FILE)")
    pl.add_argument("--tier", default="sonnet")
    pl.add_argument("--timeout-min", type=int, default=60)
    pl.add_argument("--reset", action="store_true", help="drop the planned and parked batches and plan every open issue again; "
                    "shipped batches stay; refused while a batch is running or needs_decision")  # #369
    pl.add_argument("--add", action="store_true", help="with --issues: plan those issues as new batches next to the open batches; "
                    "running batches and the ship approval stay")  # #505
    pl.add_argument("--proposal", metavar="FILE")
    src = pl.add_mutually_exclusive_group()
    src.add_argument("--jql", metavar="QUERY")
    src.add_argument("--github", action="store_true", help="read GitHub issues and remember GitHub as the source")
    pl.add_argument("--max-batches", type=int, metavar="N", help="batches one plan round holds, 1 to 20 (default 7)")
    src.add_argument("--issues", metavar="LIST", help="pin the plan to these issues: GitHub numbers (362,#433) or Jira keys (PIX-1,PIX-2); the first item picks the source")
    pl.set_defaults(fn=cmd_plan)
    for name, text in (("start", "start the planned batches' leads (--note FILE stores a standing note; sl backlog note FILE stores it without starting a batch); without --cap: the cap: line's limit (machine room, accounts, overlap)"),
                       ("wait", "wait for running batches to finish or ask"),
                       ("run", "start, wait and start again until a batch needs main"),
                       ("answer", "answer a lead's question: answer B --file FILE"),
                       ("tell", "message a running lead: tell B --text T"),
                       ("ship", "ship a batch: ship B merge|done|..."),
                       ("notes", "print a batch's full reason, no-change text and notes: notes B")):  # routed before parsing; listed for --help
        sub.add_parser(name, help=text)
    ow = sub.add_parser("owed", help="list what main still owes this round (--filed ID=KEY marks one filed, --done ID marks a left-undone or unverified step done, --drop ID --reason TEXT closes one without an issue, main only)")  # #1389
    ow.add_argument("--filed", action="extend", nargs="+", metavar="ID=KEY")
    ow.add_argument("--drop", action="extend", nargs="+", metavar="ID")  # #1411
    ow.add_argument("--reason", metavar="TEXT")  # #1411
    ow.add_argument("--done", action="append", metavar="ID")  # #1377
    ow.set_defaults(fn=cmd_owed)
    fu = sub.add_parser("followups", help="draft each open follow-up of this round as an issue; --file files the clean drafts and marks each filed (main only)")  # #1411
    fu.add_argument("--file", action="store_true")
    fu.add_argument("--allow", action="append", metavar="TEXT", help="a text the privacy lint does not count (repeatable)")
    fu.set_defaults(fn=cmd_followups)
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
    ad = sub.add_parser("add", help="add issues to an unshipped batch: add B <issues> (main only)")  # #1389
    ad.add_argument("batch", type=str.upper)
    ad.add_argument("issues", help="GitHub numbers (362,#433) or Jira keys (PIX-1,PIX-2)")
    ad.set_defaults(fn=cmd_add)
    us = sub.add_parser("unskip", help="take an issue off the skipped list")
    us.add_argument("issue", type=_issue_arg)
    us.set_defaults(fn=cmd_unskip)
    pk = sub.add_parser("park", help="park a planned batch: park B --reason R; park B --after B2 resumes it once B2 shipped")
    pk.add_argument("batch")
    pk.add_argument("--reason")
    pk.add_argument("--after", nargs="+", metavar="B")
    pk.set_defaults(fn=cmd_park)
    rs = sub.add_parser("reset", help="stop a batch's lead and set it back to planned in a fresh worktree (--discard drops unmerged work)")
    rs.add_argument("batch")
    rs.add_argument("--discard", action="store_true")
    rs.set_defaults(fn=cmd_reset)
    nt = sub.add_parser("note", help="store FILE as the standing note every later lead brief carries (an empty file or /dev/null clears it); starts no batch")
    nt.add_argument("file")
    nt.set_defaults(fn=cmd_note)
    for sp in (st, pl, de, sk, ad, ow, fu, us, pk, rs, nt):
        sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")
    a = ap.parse_args(argv)
    try:
        rc: int = a.fn(a)
        return rc
    except RuntimeError as e:
        print(f"BLOCKED: {e}")
        return 3


if __name__ == "__main__":
    sys.exit(main())
