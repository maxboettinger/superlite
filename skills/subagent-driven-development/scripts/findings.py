#!/usr/bin/env python3
"""Turn reviewer findings into fixer briefs: one brief per owning task, at the highest tier of its findings.

    findings.py route --plan P [--also [Tn=]FILE ...] [--task Tn[=FILE] ...] [--note FILE] REPORT.json ...      (as `sl findings route --plan P ...`)

Reads the report JSON files `fleet wait` wrote (`<sd>/fleet/reports/<id>.json`), groups every finding by the plan task that
owns its file, numbers them `F-<Tn>-<n>` (continuing after the ids already
in `<sd>/fixes/` and `<sd>/briefs/`), writes `<sd>/briefs/fix-<first id>.md` and prints one line per brief:

    fixer tier=<sonnet|sonnet-high|opus> brief=<abs path> files=<a,b> task=<Tn|coordinator>

A finding never goes to a task in progress (busy in `<sd>/pool.json` or `<sd>/fleet.json`). A file a task owns goes to the
first owner not running. A file no task owns goes to the closest committed task not running (most shared path words, later
task on a tie); with no commit in the ledger at all, to the last task not running. When every owner, or every candidate,
is running, the finding joins the `task=coordinator` group (ids `F-C-<n>`): a brief whose fixer does not commit
(`commit: held for the coordinator`); the coordinator commits those files once the running tasks are done.

A run without a plan (`--plan` names a run folder holding no plan file) gets one `task=coordinator` brief for every finding,
whose fixer never commits (the coordinator commits); `--also FILE` adds a file to it, and `--also Tn=FILE` is refused.

`--task Tn` routes every finding of the call to task Tn and `--task Tn=FILE` those in FILE, ahead of the owner rules (a task in progress,
an unknown task, a run without a plan or a second task for the same scope exits 2; a file outside Tn's Owns gets its `--claim` line).

`--also FILE` adds a file the fix may edit beyond its findings (the call must write one task brief; `--also Tn=FILE` names the
task's brief): the brief lists it and carries its `commit_task --claim` line. Every brief copies the standing note of
`<sd>/briefs/lead.md`, then the "copy this sentence into every worker brief." sentences of `<sd>/briefs/lead-build.md`
(else lead.md), carries the format rule, and in another superlite checkout names that worktree's `sl` for the tools it
touches; a task brief says a hidden checkpoint leaves files modified in `git status`. `--note FILE` appends FILE's text as
`## Coordinator notes` to every brief (an empty file adds nothing); a missing file, or one naming paths outside the project, the
run folder and the plugin skills folder, exits 2 before any brief is written.

A finding of an `FR...` report needs a `quote` (the line it rests on): `screen` checks it against the file (a moved quote
corrects the line), drops one that is not there (`UNVERIFIED ...` on stderr), merges findings with one fingerprint at the
highest tier, drops a dismissed fingerprint (`DISMISSED ...`), holds a finding whose problem starts `missing seam:` as a plan
gap (`PLAN GAP <fp> <id> ...`: no brief, its id and tier kept, a repeat of it routed at its tier) and raises a finding a new report repeats by one tier (`repeat of <id>`), while a re-route of a report already routed for it
(to add `--also` files) keeps its id and tier. A report finding's `fp` (a fixer copies its brief line's `fp:`) is its fingerprint when a routed, plan-gap or dismissed ledger row of the same file holds it; otherwise the file and quote (the problem text when unquoted) make it.
Every screened finding is a row of `<sd>/findings.jsonl`. The briefs hold the project corrections after the standing note.

    findings.py dismiss FP --ruling TEXT --plan P     record that finding FP needs no fix in this run: no defect, or a deferred fix (ledger row + progress ruling)
    findings.py rounds --plan P [--out FILE]          the ledger as markdown, one section per round

No findings: `findings: none`; all dropped by the screen: `findings: none routed (u unverified, d dismissed)`, plus `, g plan gap(s)` when g > 0. An unreadable report or plan prints `error: ...` to stderr and exits 2.
Library: route, plan_free, screen, standing_note, worker_rules, with_note, main. Stdlib only.
"""
# Complexity notation:
#   r = reports, k = findings overall, n = plan tasks, o = owned paths overall, f = files in <sd>/fixes and <sd>/briefs
from __future__ import annotations  # O(1)
from collections.abc import Callable  # O(1)
import argparse  # O(1)
import hashlib  # O(1)
import json  # O(1)
import os  # O(1)
import re  # O(1)
import shlex  # O(1)
import subprocess  # O(1)
import sys  # O(1)
from collections.abc import Sequence  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import next_tasks as nt  # noqa: E402 | O(1)
import plan_tools as pt  # noqa: E402 | O(1)
import state  # noqa: E402 | O(1)
import testcmd  # noqa: E402 | O(1)
import commit_task  # noqa: E402 | O(1)
import corrections  # noqa: E402 | O(1)
import finding_check as fc  # noqa: E402 | O(1)
import fleet_state as fs  # noqa: E402 | O(1)
import incident  # noqa: E402 | O(1)
from pool import currents  # noqa: E402 | O(1)

TIERS = {1: "sonnet", 2: "sonnet-high", 3: "opus"}  # finding tier -> fixer tier name | O(1)
RULING = "final-review fix outside every Owns"  # the --claim ruling for a file no task owns | O(1)
ALSO_RULING = "coordinator ruling: the fix needs this file (findings route --also)"  # the --claim ruling for an --also file | O(1)
FORMAT_RULE = ("Formatting: only when the project names a format command (its AGENTS.md, CLAUDE.md or scripts), and then only the lines of "  # O(1)
               "your fix: pass it only the paths of the files you changed, never run it over the whole tree, and leave a file unformatted when "  # O(1)
               "it would change lines outside your fix (preview with its check or diff mode); a format command that takes no paths is the "  # O(1)
               "coordinator's, once at the final-review gate. A project that names no format command: run no formatter at all, not even one "  # O(1)
               "you pick yourself (B416: a fixer ran a formatter over a whole 3,006-line file outside its fix).")  # O(1)
CHECKPOINT_RULE = ("commit_task stores a hidden checkpoint under `refs/superlite/` (not a commit on the branch), so your files stay "  # O(1)
                   "modified in `git status` after it: that is normal, not a concern to report.")  # O(1)
TASK_RULING = "coordinator ruling: findings route --task names this task"  # the --claim ruling for a --task file outside the task's Owns | O(1)
ALSO_RE = re.compile(r"^([A-Z]{1,3}\d+[A-Za-z]?)=(.+)$")  # an --also value `Tn=FILE` | O(1)


class AlsoError(ValueError):  # O(1)
    """An --also value that names no brief this call writes, or a bare file when the call writes not exactly one."""


class TaskError(ValueError):  # O(1)
    """A --task value that is malformed, names no task, a task in progress, or a scope another --task already took."""


TASK_ID = re.compile(r"^[A-Z]{1,3}\d+[A-Za-z]?$")  # O(1)
NOISE = {"tests", "test", "src", "py", ""}  # path words that tell nothing about a task | O(1)


def _json(path: Path) -> object:  # O(file)
    try:  # O(1)
        return json.loads(path.read_text(encoding="utf-8"))  # O(file)
    except (OSError, ValueError):  # O(1)
        return None  # O(1)


def running_tasks(sd: Path) -> set[str]:  # O(file + a)
    """Task ids a busy pool agent or a busy implementer worker of `fleet.json` is on; an unreadable file adds nothing."""
    sd = Path(sd)  # O(1)
    out = set()  # O(1)
    pool = _json(sd / "pool.json")  # O(file)
    agents = pool.get("agents") if isinstance(pool, dict) else None  # O(1)
    for ag in agents if isinstance(agents, list) else []:  # O(a) iterations
        if isinstance(ag, dict) and ag.get("busy"):  # O(1)
            out.update(t for t in currents(ag) if TASK_ID.match(t))  # O(len)
    fleet = _json(sd / "fleet.json")  # O(file)
    workers = fleet.get("workers") if isinstance(fleet, dict) else None  # O(1)
    for w in workers.values() if isinstance(workers, dict) else []:  # O(a) iterations
        if isinstance(w, dict) and w.get("state") == "busy" and w.get("role") in (None, "", "implementer"):  # O(1)
            out.update(t for t in (x.strip() for x in str(w.get("task") or "").split(",")) if TASK_ID.match(t))  # O(len)
    return out  # O(1)


def tokens(path: str) -> set[str]:  # O(s)
    """Lowercase path words: the `/` parts and the words of the stem, without test/src noise."""
    p = str(path).replace("\\", "/").lower()  # O(s)
    parts = [x for x in p.split("/") if x]  # O(s)
    words = list(parts)  # O(s)
    if parts:  # O(1)
        words += re.split(r"[_.\-]", parts[-1])  # O(s)
    return {w for w in words if w not in NOISE}  # O(s)


def closest_task(path: str, tasks: list[pt.Task], committed: set[str], running: set[str]) -> pt.Task | None:  # O(n*o)
    """The committed, not running task sharing most path words with the file (later task on a tie), else None."""
    mine = tokens(path)  # O(s)
    best, key = None, None  # O(1)
    for i, t in enumerate(tasks):  # O(n) iterations
        if t.id not in committed or t.id in running:  # O(1)
            continue  # O(1)
        theirs = set().union(*(tokens(o) for o in t.owns)) if t.owns else set()  # O(o)
        k = (len(mine & theirs), i)  # O(w)
        if key is None or k > key:  # O(1)
            best, key = t, k  # O(1)
    return best  # O(1)


def source_tasks(label: str, tasks: list[pt.Task]) -> list[pt.Task]:  # O(n + s)
    """The plan tasks a `review-T3` or `review-T3,T7` report label names, in plan order; any other label names none."""
    m = re.fullmatch(r"review-([A-Z]{1,3}\d+[A-Za-z]?(?:,[A-Z]{1,3}\d+[A-Za-z]?)*)", str(label or "").strip())  # O(s)
    ids = set(m.group(1).split(",")) if m else set()  # O(s)
    return [t for t in tasks if t.id in ids]  # O(n)


class ReportError(Exception):  # O(1)
    """A report file that cannot be read or is not a JSON object."""


def load_report(path: str) -> dict[str, Any]:  # O(file)
    try:  # O(1)
        data = json.loads(Path(path).read_text(encoding="utf-8"))  # O(file)
    except (OSError, ValueError) as exc:  # O(1)
        raise ReportError(path) from exc  # O(1)
    if not isinstance(data, dict):  # O(1)
        raise ReportError(path)  # O(1)
    return data  # O(1)


def rel(file: str, root: Path) -> str:  # O(s)
    """A finding path as the plan writes it: no `./`, an absolute path made relative to the root (symlinks resolved)."""
    s = str(file).strip().replace("\\", "/")  # O(s)
    while s.startswith("./"):  # O(s)
        s = s[2:]  # O(s)
    if Path(s).is_absolute():  # O(1)
        p = Path(s).resolve()  # O(d) stat I/O
        try:  # O(1)
            return p.relative_to(root).as_posix()  # O(d)
        except ValueError:  # outside the root: keep it as given | O(1)
            return p.as_posix()  # O(1)
    return s  # O(1)


def one_line(s: object) -> str:  # O(s)
    return " ".join(str(s).split())  # O(s)


def report_src(label: str, items: object) -> str:  # a report's source: its label and a hash of its findings list | O(k)
    blob = json.dumps(items if isinstance(items, list) else [], sort_keys=True, ensure_ascii=False)  # O(k)
    return f"{label}@{hashlib.sha256(blob.encode('utf-8')).hexdigest()[:12]}"  # O(k)


def collect(reports: list[str], root: Path) -> list[dict[str, Any]]:  # O(r + k log k)
    """Findings of all reports, normalized and deduped on (file, line, problem); the first report wins."""
    seen, out, kept = set(), [], {}  # O(1)
    for rp in reports:  # O(r) iterations
        data = load_report(rp)  # O(file)
        label = str(data.get("label") or Path(rp).stem)  # O(1)
        items = data.get("findings")  # O(1)
        src = report_src(label, items)  # O(k_r)
        for it in items if isinstance(items, list) else []:  # O(k_r) iterations
            if not isinstance(it, dict) or not it.get("file"):  # O(1)
                continue  # O(1)
            try:  # O(1)
                line = int(it.get("line") or 0)  # O(1)
            except (TypeError, ValueError):  # O(1)
                line = 0  # O(1)
            try:  # O(1)
                tier = min(3, max(1, int(it.get("tier") or 1)))  # O(1)
            except (TypeError, ValueError):  # O(1)
                tier = 1  # O(1)
            f = {"file": rel(it["file"], root), "line": line, "problem": one_line(it.get("problem", "")),  # O(s)
                 "fix": one_line(it.get("fix", "")), "tier": tier, "label": label,  # O(s)
                 "quote": one_line(it.get("quote") or ""), "srcs": [src]}  # O(s)
            carried = it.get("fp")  # O(1)
            if isinstance(carried, str) and re.fullmatch(r"[0-9a-f]{10}", carried.strip().lower()):  # O(1)
                f["cfp"] = carried.strip().lower()  # O(1)
            key = (f["file"], f["line"], f["problem"], f.get("cfp") or "")  # O(1)
            if key not in seen:  # O(1)
                seen.add(key)  # O(1)
                out.append(f)  # O(1)
                kept[key] = f  # O(1)
            elif src not in kept[key]["srcs"]:  # O(1)
                kept[key]["srcs"].append(src)  # O(1)
    return out  # O(1)


def last_n(sd: Path, tid: str) -> int:  # O(f)
    """The highest n of an `F-<tid>-<n>` id in the names of <sd>/fixes and <sd>/briefs and in the heading of a brief."""
    pat = re.compile(rf"(?<![A-Za-z0-9])F-{re.escape(tid)}-(\d+)(?!\d)")  # O(1)
    top = 0  # O(1)
    for sub in ("fixes", "briefs"):  # O(1) iterations (2)
        d = sd / sub  # O(1)
        if not d.is_dir():  # O(1)
            continue  # O(1)
        for p in d.iterdir():  # O(f) iterations
            top = max([top, *(int(m) for m in pat.findall(p.name))])  # O(s)
            if sub == "briefs" and p.name.startswith("fix-") and p.suffix == ".md":  # a brief heading lists all its ids | O(1)
                try:  # O(1)
                    with p.open(encoding="utf-8") as fh:  # O(1)
                        head = fh.readline()  # O(line)
                except OSError:  # O(1)
                    continue  # O(1)
                top = max([top, *(int(m) for m in pat.findall(head))])  # O(line)
    return top  # O(1)


def plan_free(plan: Path) -> bool:  # O(file)
    """True when PLAN is a run folder with no plan file (#1303)."""
    return Path(plan).is_dir() and pt.run_plan(state.plan_dir(plan)) is None  # O(file)


def standing_note(sd: Path) -> list[str]:  # O(file)
    """The standing-note line of `<sd>/briefs/lead.md` and the four-space lines right after it; [] when absent or unreadable."""
    import backlog_brief as bb  # lazy, as fleet_io below | O(1)
    try:  # O(1)
        rows = (Path(sd) / "briefs" / "lead.md").read_text(encoding="utf-8").splitlines()  # O(file)
    except (OSError, UnicodeError):  # O(1)
        return []  # O(1)
    for i, ln in enumerate(rows):  # O(file) iterations
        if ln == bb.NOTE_HEAD:  # O(len)
            out = [ln]  # O(1)
            for nxt in rows[i + 1:]:  # O(file) iterations
                if not nxt.startswith("    "):  # O(1)
                    break  # O(1)
                out.append(nxt)  # O(1)
            return out  # O(1)
    return []  # O(1)


RULE_PHRASE = "copy this sentence into every worker brief."  # the lead brief's mark of a sentence every worker gets (#1310) | O(1)
NOTES_HEAD = "## Coordinator notes\n\nThese notes add to the fix brief above; fix only the findings it lists all the same."  # O(1)


def worker_rules(sd: Path) -> list[str]:  # O(file)
    """The sentences ending in RULE_PHRASE of `<sd>/briefs/lead-build.md`, else lead.md; standing-note lines and duplicates skipped."""
    briefs = Path(sd) / "briefs"  # O(1)
    path = briefs / "lead-build.md"  # O(1)
    try:  # O(1)
        rows = (path if path.is_file() else briefs / "lead.md").read_text(encoding="utf-8").splitlines()  # O(file)
    except (OSError, UnicodeError):  # O(1)
        return []  # O(1)
    import backlog_brief as bb  # lazy, as standing_note above | O(1)
    out, in_note = {}, False  # a dict keeps file order and drops duplicates | O(1)
    for ln in rows:  # O(file) iterations
        if ln == bb.NOTE_HEAD or (in_note and ln.startswith("    ")):  # O(len)
            in_note = True  # O(1)
            continue  # O(1)
        in_note = False  # O(1)
        end = ln.find(RULE_PHRASE)  # O(len)
        while end >= 0:  # O(hits) iterations
            cut = ln.rfind(". ", 0, end)  # O(len)
            out[ln[cut + 2 if cut >= 0 else 0:end + len(RULE_PHRASE)].strip()] = None  # O(len)
            end = ln.find(RULE_PHRASE, end + len(RULE_PHRASE))  # O(len)
    return list(out)  # O(s)


def with_note(text: str, note: str | None) -> str:  # TEXT with NOTE as `## Coordinator notes`; an empty note adds nothing | O(len)
    body = (note or "").strip()  # O(len)
    return f"{text}\n{NOTES_HEAD}\n\n{body}\n" if body else text  # O(len)


QUOTE_SPAN = re.compile(r" quote: `.*`(?=(?: fp: \S+)?$)", re.M)  # a finding's quote span, up to its fp or the line end | O(1)
FINDING_TEXT = re.compile(r"^(- \S+ .+?:\d+ - ).*( \(tier \d+, from [^()\n]*\)(?: quote: ``)?(?: fp: \S+)?)$", re.M)  # a finding line around its problem and fix text, after QUOTE_SPAN | O(1)
ROUND_TEXT = re.compile(r"^(- \S+ .+?:\S+ - ).*( \(tier [^()\n]*\) fp \S+: .*)$", re.M)  # a rounds line around its problem text | O(1)


NOTE_MARK = re.compile(r"^(?:[>*+-]\s+)+")  # leading list or quote markers of a copied note line | O(1)


def _note_key(ln: str) -> str:  # LN trimmed, leading list or quote markers dropped | O(len)
    return NOTE_MARK.sub("", ln.strip()).strip()  # O(len)


def unquoted(text: str, sd: Path | None = None) -> str:  # TEXT with the standing-note block, each finding's problem, fix and quote text and each rounds line's problem blanked, line count kept; with SD, every line equal to a line of its standing note too, wherever copied (#1089, #1243, #1264) | O(len)
    import backlog_brief as bb  # lazy, as standing_note above | O(1)
    keys = {k for k in map(_note_key, standing_note(sd) + worker_rules(sd)) if k and not k.startswith(("```", "~~~"))} if sd is not None else set()  # a fence line stays: blanking one would hide the paths after it from the check; worker rule sentences blank like the note (F-T2-1) | O(file)
    out, in_note = [], False  # O(1)
    for ln in text.split("\n"):  # O(len) iterations
        if ln.strip() == bb.NOTE_HEAD:  # O(len)
            in_note = True  # O(1)
            out.append("")  # O(1)
        elif in_note and ln.startswith("    "):  # O(1)
            out.append("")  # O(1)
        elif _note_key(ln) in keys:  # O(len)
            in_note = False  # O(1)
            out.append("")  # O(1)
        else:  # O(1)
            in_note = False  # O(1)
            out.append(ln)  # O(1)
    return ROUND_TEXT.sub(r"\1\2", FINDING_TEXT.sub(r"\1\2", QUOTE_SPAN.sub(" quote: ``", "\n".join(out))))  # O(len * line)


def task_cmd(task: object) -> str | None:  # the task's **Tests:** cmd= command, or None | O(len)
    field = getattr(task, "field_text", None)  # O(1)
    return testcmd.task_command(field("tests")) if field else None  # O(len)


def worker_name(fid: str) -> str:  # the run_tests --worker name of a fixer brief: fix-<first finding id>, 64 characters at most | O(s)
    return ("fix-" + re.sub(r"[^A-Za-z0-9_-]", "-", fid))[:64]  # O(s)


def shared_lines(sl_path: str, task_id: str | None = None, plan_file: Path | None = None, cmd: str | None = None, coordinator: bool = False, worker: str | None = None, plan_free: bool = False) -> list[str]:  # O(1)
    """The Per finding and Verify paragraphs every fixer brief holds."""
    tail = "then run the printed `wait:` line in the foreground (never as a background command) and end your turn only after it reports."  # O(1)
    if task_id and plan_file and cmd:  # O(1)
        verify = (f"Verify: `{sl_path} run_tests --fast <the test files you touched> --task {task_id} --plan {plan_file} --background` "  # O(1)
                  f"runs {task_id}'s **Tests:** cmd= (`{cmd}`), then the paths it does not name through the project's fast runner, {tail}")  # O(1)
    else:  # O(1)
        wflag = f" --worker {worker}" if worker else ""  # O(1)
        verify = f"Verify: `{sl_path} run_tests --fast <the test files you touched>{wflag} --background`, {tail}"  # O(1)
    out = ["",  # O(1)
           "Per finding: read `.superlite/fixes/<id>.md` first if it exists, and rewrite it when you finish (fixing.md format). "  # O(1)
           "Fix only these findings, one regression test each, except a doc- or comment-only fix (no code a test runs): "  # O(1)
           "its `FIXED` line ends `- no test: doc-only`. Red run first: run each regression test red before its fix "  # O(1)
           "(a fix already in place: get its red run in a mutation tree, `sl mutate start`, your `Red run first:` rule, never by taking it out in the shared tree); its `FIXED` line ends "  # O(1)
           "`- red: <that run's summary line>`, for example `- red: tests (fast): 0 passed, 1 failed`. "  # O(1)
           "A finding you report open keeps its brief line's file and copies that line's `fp:` value into its JSON finding as `\"fp\"`, so `findings route` matches it to the finding it reports on (#1549). "  # O(1)
           "Seams (`superlite:test-driven-development`, Bugfixes), for a fix that needs a regression test: test at the "  # O(1)
           "bug's call site; when that seam is missing, test at the closest seam that fails on the unfixed code for the "  # O(1)
           "same defect and put `- missing seam: <seam>` before the `- red:` part; when no seam fails first, make no fix, "  # O(1)
           "report `NOT_FIXED - <finding> - missing seam: <seam>; evidence: <reproduction>` and start that finding's JSON "  # O(1)
           "`problem` with `missing seam:` (a plan gap the coordinator rules on).",  # O(1)
           "",  # O(1)
           verify]  # O(1)
    if plan_free:  # O(1)
        out.append("No `--task` here: this run has no plan, so the project's test command runs these files.")  # O(1)
    elif coordinator:  # O(1)
        out.append("No `--task` here: the tasks owning these files are in progress, so the project's test command runs these files "  # O(1)
                   "(a task's **Tests:** cmd= does not apply).")  # O(1)
    return out + ["The `--background` run prints a `next:` cue and, as its last line, the `wait:` line; give that wait's Bash call a timeout of "  # O(1)
                  "600000 ms (the default 120000 ms ends a longer wait early).",  # O(1)
                  FORMAT_RULE]  # O(1)


def head_lines(sl_path: str, plan: Path, note: Sequence[str], wt: tuple[str, list[str]] | None, root: Path | None = None) -> list[str]:  # the sl, PLAN and worktree-sl lines | O(1)
    import fleet_io  # lazy: it imports herdr_client | O(1)
    out = [f"sl (type it literally in every command): {sl_path}"]  # O(1)
    if wt:  # O(1)
        out += [f"Worktree sl (live checks of the tools this fix touches: {', '.join(wt[1])}; type it literally): {wt[0]}",  # O(1)
                fleet_io.WORKTREE_REST]  # O(1)
    return out + [f"PLAN={plan}", *([f"Root: {Path(root).resolve().as_posix()}"] if root else [])]  # O(1)



def checkpoint_line(st: dict[str, Any] | None, task_id: str | None = None) -> str:  # the reviewed-version line of a fix brief | O(e)
    entries = st.get("entries") if isinstance(st, dict) and st.get("run") else None  # O(1)
    entries = [e for e in entries if isinstance(e, dict) and e.get("task") and e.get("sha")] if isinstance(entries, list) else []  # O(e)
    if not entries:  # O(1)
        return ("Reviewed version: no checkpoint yet; run an experiment in a mutation tree of `HEAD` "  # O(1)
                "(`sl mutate start HEAD --name NAME`), never edited and reverted in the shared tree, and never with `git checkout --` there.")  # O(1)
    own = next((e for e in reversed(entries) if e["task"] == task_id), None) if task_id else None  # a task's last entry | O(e)
    e = own or entries[-1]  # O(1)
    assert st is not None  # entries are non-empty only for a dict state | O(1)
    ref = f"{commit_task.autocommit.REF_ROOT}/{st['run']}/{e['task']}"  # O(1)
    what = f"{e['task']}'s checkpoint {e['sha']}" if own else f"newest checkpoint {e['sha']} ({e['task']}"  # O(1)
    what += f" (ref {ref})" if own else f", ref {ref})"  # O(1)
    return (f"Reviewed version: {what}: `git show {e['sha']}:<path>` prints a file as reviewed; "  # O(1)
            f"for an experiment make a mutation tree of that checkpoint (`sl mutate start {e['sha']} --name NAME`), "  # O(1)
            "never edit and revert in the shared tree, and never with `git checkout --` there.")  # O(1)


TREE_RULE = ("Edit only files under Root, by absolute paths; a copy elsewhere (the main checkout, the folder that holds sl) is not yours. "  # O(1)
             "`git status` showing files changed against HEAD is the run's normal state: never revert, restore or stash a file you did not change "  # O(1)
             "(`git checkout`, `git restore` and `git stash` are denied to workers).")  # O(1)
CURRENT: Any = object()  # checkpoints default: the current checkout's state | O(1)


def run_checkpoints(plan: Path) -> dict[str, Any] | None:  # the checkpoint state commit_task writes for this plan's checkout, or None | O(d + file)
    gr = state.git_root(plan)  # O(d)
    try:  # O(1)
        return json.loads((Path(gr) / commit_task.autocommit.STATE).read_text(encoding="utf-8")) if gr else None  # O(file)
    except (OSError, ValueError):  # O(1)
        return None  # O(1)


def finding_line(i: dict[str, Any]) -> str:  # one finding of a brief, ending in its quote and fingerprint | O(s)
    rep = f", repeat of {i['repeat']}" if i.get("repeat") else ""  # O(1)
    quote = f" quote: `{i['quote']}`" if i.get("quote") else ""  # O(s)
    fp = f" fp: {i['fp']}" if i.get("fp") else ""  # O(1)
    return f"- {i['id']} {i['file']}:{i['line']} - {i['problem']} - {i['fix']} (tier {i['tier']}, from {i['label']}{rep}){quote}{fp}"  # O(s)


def corr_lines(corr: str | None) -> list[str]:  # the corrections block after the standing note | O(s)
    return [corr, ""] if corr else []  # O(1)


def brief_text(sl_path: str, plan: Path, task: pt.Task, items: list[dict[str, Any]], tier: int, note: Sequence[str] = (), wt: tuple[str, list[str]] | None = None, extras: Sequence[str] = (), checkpoints: dict[str, Any] | None = CURRENT, plan_file: Path | None = None, root: Path | None = None, corr: str | None = None, forced: Sequence[str] = (), claimed: Sequence[str] = ()) -> str:  # O(k + o)
    ids = ", ".join(i["id"] for i in items)  # O(k)
    owns = [*task.owns, *claimed]  # plan Owns plus the ledger-claimed entries | O(o)
    outside = sorted({i["file"] for i in items if not nt.owns_match(i["file"], owns)})  # files no Owns of this task lists | O(k)
    found = {i["file"] for i in items}  # O(k)
    extra_outside = sorted(e for e in extras if e not in found and not nt.owns_match(e, owns))  # O(e*o)
    lines = [f"# Fix {ids} · tier {tier} · task {task.id}",  # O(1)
             *head_lines(sl_path, plan, note, wt, root),  # O(1)
             f"Task: {task.id} · Owns: {', '.join(task.owns)}{' · Claimed: ' + ', '.join(claimed) if claimed else ''}",  # O(o)
             checkpoint_line(commit_task.autocommit.load_state() if checkpoints is CURRENT else checkpoints, task.id),  # O(e)
             TREE_RULE]  # O(1)
    if extras:  # O(1)
        lines.append(f"Extra files (findings route --also; the fix may edit them too): {', '.join(extras)}")  # O(e)
    lines += ["", *note] if note else []  # O(note)
    lines += ["", *corr_lines(corr)] if corr else [""]  # O(1)
    lines.append("Findings:")  # O(1)
    lines += [finding_line(i) for i in items]  # O(k)
    lines += shared_lines(sl_path, task.id, plan_file or plan, task_cmd(task), worker=worker_name(items[0]["id"]))  # O(1)
    lines.append(f"Commit: `{sl_path} commit_task {task.id} --fix {','.join(i['id'] for i in items)} --plan {plan}`")  # O(k)
    if not commit_task.autocommit.is_on():  # autocommit makes real commits: a dirty status then means files left uncommitted | O(1)
        lines.append(CHECKPOINT_RULE)  # O(1)
    for f in outside:  # O(k) iterations
        lines.append(f"Before committing {f} (outside {task.id}'s Owns): "  # O(1)
                     f"`{sl_path} commit_task {task.id} --claim {shlex.quote(f)} --ruling \"{TASK_RULING if f in forced else RULING}\" --plan {plan}`")  # O(1)
    for f in extra_outside:  # O(e) iterations
        lines.append(f"Before committing {f} (outside {task.id}'s Owns): "  # O(1)
                     f"`{sl_path} commit_task {task.id} --claim {shlex.quote(f)} --ruling \"{ALSO_RULING}\" --plan {plan}`")  # O(1)
    return "\n".join(lines) + "\n"  # O(k)


def coordinator_text(sl_path: str, plan: Path, items: list[dict[str, Any]], tier: int, running: list[str], note: Sequence[str] = (), wt: tuple[str, list[str]] | None = None, checkpoints: dict[str, Any] | None = CURRENT, root: Path | None = None, corr: str | None = None, extras: Sequence[str] = (), plan_free: bool = False) -> str:  # O(k + e)
    ids = ", ".join(i["id"] for i in items)  # O(k)
    held = ", ".join(running) or "-"  # O(n)
    lines = [f"# Fix {ids} · tier {tier} · coordinator commit",  # O(1)
             *head_lines(sl_path, plan, note, wt, root),  # O(1)
             "Task: none · run without a plan" if plan_free else f"Task: none · running: {held}",  # O(1)
             checkpoint_line(commit_task.autocommit.load_state() if checkpoints is CURRENT else checkpoints, None),  # O(e)
             TREE_RULE]  # O(1)
    if extras:  # O(1)
        lines.append(f"Extra files (findings route --also; the fix may edit them too): {', '.join(extras)}")  # O(e)
    lines += ["", *note] if note else []  # O(note)
    lines += ["", *corr_lines(corr)] if corr else [""]  # O(1)
    lines.append("Findings:")  # O(1)
    lines += [finding_line(i) for i in items]  # O(k)
    lines += shared_lines(sl_path, coordinator=True, worker=worker_name(items[0]["id"]), plan_free=plan_free)  # O(1)
    if plan_free:  # O(1)
        lines.append("Commit: none by you: this run has no plan, so no task commits these files. Do not run commit_task; "  # O(1)
                     "end your report with `commit: held for the coordinator` instead of the commit id. "  # O(1)
                     "The coordinator commits these files.")  # O(1)
        return "\n".join(lines) + "\n"  # O(k)
    lines.append(f"Commit: none by you: no committed task is free ({held} in progress). Do not run commit_task; "  # O(1)
                 "end your report with `commit: held for the coordinator` instead of the commit id. "  # O(1)
                 "The coordinator commits these files once those tasks are done.")  # O(1)
    return "\n".join(lines) + "\n"  # O(k)


def _is_gap(f: dict[str, Any]) -> bool:  # a fixer's missing-seam finding: its problem starts `missing seam:` | O(s)
    return str(f.get("problem") or "").strip().lower().startswith("missing seam:")  # O(s)


def _newest(rows: list[dict[str, Any]], fp: str) -> dict[str, Any] | None:  # the newest routed, dismissed or plan-gap row of FP | O(r)
    for r in reversed(rows):  # O(r)
        if r.get("fp") == fp and r.get("state") in ("routed", "dismissed", "plan-gap"):  # O(1)
            return r  # O(1)
    return None  # O(1)


def _tier(row: dict[str, Any], tier: int) -> int:  # TIER or ROW's tier, whichever is higher | O(1)
    try:  # O(1)
        return max(tier, int(row.get("tier") or 1))  # O(1)
    except (TypeError, ValueError):  # O(1)
        return tier  # O(1)


def _screen(found: list[dict[str, Any]], root: Path, rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]]]:  # O(k*(L+s) + k*r)
    """Survivors (a plan gap marked `gap`), stderr notes and the dropped unverified findings (each with a `reason`)."""
    notes, bad, merged = [], [], {}  # O(1)
    for f in found:  # O(k) iterations
        f = dict(f)  # O(1)
        carried = f.pop("cfp", None)  # a carried fp counts only after verification | O(1)
        need = str(f.get("label", "")).upper().startswith("FR")  # a final-review finding must quote | O(1)
        if need or f.get("quote"):  # O(1)
            v = fc.verify(root, f)  # O(L*q + s)
            if v["state"] == "unverified":  # O(1)
                f["reason"] = v["reason"]  # O(1)
                bad.append(f)  # O(1)
                notes.append(f"UNVERIFIED {f['file']}:{f['line']} - {f['problem']} ({v['reason']}) from {f['label']}")  # O(1)
                continue  # O(1)
            f["line"] = v["line"]  # a moved quote corrects the line | O(1)
        own = fc.fingerprint(f["file"], f.get("quote", ""), f["problem"])  # O(q)
        held = _newest(rows, carried) if carried else None  # a carried fp: the fixer's copy of its brief line's fp | O(r)
        f["fp"] = carried if held and held.get("file") == f["file"] else own  # O(1)
        if f["fp"] in merged:  # O(1)
            kept = merged[f["fp"]]  # O(1)
            kept["tier"] = max(kept["tier"], f["tier"])  # O(1)
            kept["srcs"] = [*(kept.get("srcs") or []), *(s for s in (f.get("srcs") or []) if s not in (kept.get("srcs") or []))]  # O(s)
            if _is_gap(f) and not _is_gap(kept):  # the gap text leads, so report order never routes a gap (#1522) | O(s)
                kept["problem"], f["problem"] = f["problem"], kept["problem"]  # O(1)
            for key in ("problem", "fix"):  # a different second defect or fix is kept, not lost | O(1)
                extra = str(f.get(key) or "")  # O(s)
                if extra and extra not in str(kept.get(key) or ""):  # O(s)
                    kept[key] = f"{kept[key]}; {extra}" if kept.get(key) else extra  # O(s)
        else:  # O(1)
            merged[f["fp"]] = f  # O(1)
    out = []  # O(1)
    for f in merged.values():  # O(k) iterations
        old = fc.prior(rows, f["fp"])  # O(r)
        if old and old.get("state") == "dismissed":  # O(1)
            notes.append(f"DISMISSED {f['fp']} {f['file']}:{f['line']} - {f['problem']} (ruled: {old.get('ruling', '')})")  # O(1)
            continue  # O(1)
        last = _newest(rows, f["fp"])  # O(r)
        if _is_gap(f):  # a fixer's missing seam: no brief, id and tier kept (#1522) | O(s)
            if last:  # O(1)
                f["id"] = last.get("id") or ""  # O(1)
                try:  # the row's tier, never the fixer's own | O(1)
                    f["tier"] = int(last.get("tier") or f["tier"])  # O(1)
                except (TypeError, ValueError):  # O(1)
                    pass  # O(1)
            f["gap"] = True  # O(1)
            notes.append(f"PLAN GAP {f['fp']} {f.get('id') or '-'} {f['file']}:{f['line']} - {f['problem']} from {f['label']}")  # O(1)
            out.append(f)  # O(1)
            continue  # O(1)
        seen = {s for r in rows if r.get("fp") == f["fp"] and r.get("state") == "routed" for s in (r.get("srcs") or [])}  # O(r)
        if old and f.get("srcs") and set(f["srcs"]) <= seen and old.get("id"):  # a re-route of a routed report: id and tier kept (#1155) | O(k)
            f["id"] = old["id"]  # O(1)
            try:  # O(1)
                f["tier"] = max(f["tier"], int(old.get("tier") or 1))  # O(1)
            except (TypeError, ValueError):  # O(1)
                pass  # O(1)
            f["repeat"] = old.get("repeat") or ""  # O(1)
        elif last and last.get("state") == "plan-gap":  # a repeat of a plan gap: its tier, no raise (#1522) | O(1)
            f["tier"] = _tier(last, f["tier"])  # O(1)
            f["repeat"] = last.get("id") or ""  # O(1)
        elif old:  # a repeat: one tier up, at most 3 | O(1)
            try:  # O(1)
                f["tier"] = min(3, max(f["tier"], int(old.get("tier") or 1) + 1))  # O(1)
            except (TypeError, ValueError):  # O(1)
                pass  # O(1)
            f["repeat"] = old.get("id") or ""  # O(1)
        out.append(f)  # O(1)
    return out, notes, bad  # O(1)


def screen(found: list[dict[str, Any]], root: Path, sd: Path) -> tuple[list[dict[str, Any]], list[str]]:  # O(k*(L+s) + r)
    """Verify, fingerprint, merge and ledger-check findings; return the survivors and the stderr notes."""
    out, notes, _ = _screen(found, Path(root), fc.load(sd))  # O(k*(L+s) + r)
    return [f for f in out if not f.get("gap")], notes  # O(k)


def _row(f: dict[str, Any], rnd: int, state: str) -> dict[str, Any]:  # one ledger row | O(1)
    return {"round": rnd, "id": f.get("id", ""), "fp": f.get("fp") or fc.fingerprint(f["file"], f.get("quote", ""), f["problem"]),  # O(q)
            "file": f["file"], "line": f["line"], "problem": f["problem"], "tier": f["tier"], "label": f["label"],  # O(1)
            "state": state, "reason": f.get("reason", ""), "srcs": list(f.get("srcs") or [])}  # O(1)


def route(sd: Path, plan: Path, reports: list[str], sl_path: str, also: list[str] | None = None,  # O(r + k log k + n*o + f)
          superlite_root: str | None = None, notes: list[str] | None = None, coord_note: str | None = None, task: list[str] | None = None) -> list[str]:
    """Write one fixer brief per owning task; return the `fixer ...` lines in plan task order."""
    sd = Path(sd).resolve()  # O(d)
    root = Path(state.project(sd))  # the project root, as fleet.py takes it | O(d)
    plan = Path(plan).resolve()  # O(d)
    free_run = plan_free(plan)  # O(file)
    tasks = [] if free_run else pt.Plan.load(str(plan)).tasks  # O(C+L)
    if not tasks and not free_run:  # O(1)
        raise pt.PlanError(f"plan has no tasks: {plan}")  # O(1)
    plan_file = None if free_run else pt.resolve_plan(str(plan)).resolve()  # run_tests reads cmd= only from a plan file | O(d)
    cps = run_checkpoints(plan)  # O(d + file)
    committed = commit_task.committed_tasks(sd / "progress.md")  # O(c)
    running = running_tasks(sd)  # O(file)
    held = [t.id for t in tasks if t.id in running]  # plan order | O(n)
    every: str | None = None  # O(1)
    per: dict[str, str] = {}  # --task: the task for every finding, and file -> task | O(1)
    claims: dict[str, list[str]] = {}  # task id -> entries its ledger rulings claim | O(1)
    for entry, tid in commit_task.also_owned(sd / "progress.md").items():  # O(c) iterations
        claims.setdefault(tid, []).append(entry)  # O(1)
    def target(path: str, labels: Sequence[str] = ()) -> str:  # a task id, or "C" for the coordinator | O(n*o)
        if path in per:  # O(1)
            return per[path]  # O(1)
        if every:  # O(1)
            return str(every)  # O(1)
        owners = [t for t in tasks if nt.owns_match(path, t.owns)]  # plan owners first, then ledger claimers | O(n*o)
        owners += [t for t in tasks if t not in owners and nt.owns_match(path, claims.get(t.id, []))]  # O(n*o)
        if owners:  # O(1)
            free = [t for t in owners if t.id not in running]  # O(n)
            return free[0].id if free else "C"  # O(1)
        src = [t for t in tasks if t.id not in running and any(t in source_tasks(lb, tasks) for lb in labels)]  # sources of every report on the file | O(n*l)
        if len(src) == 1:  # O(1)
            return src[0].id  # O(1)
        if src:  # O(1)
            near = closest_task(path, src, committed, running)  # O(n*o)
            if near:  # O(1)
                return near.id  # O(1)
        near = closest_task(path, tasks, committed, running)  # O(n*o)
        if near:  # O(1)
            return near.id  # O(1)
        if not committed:  # O(1)
            free = [t for t in tasks if t.id not in running]  # O(n)
            if free:  # O(1)
                return free[-1].id  # O(1)
        return "C"  # O(1)
    groups = {t.id: [] for t in tasks}  # O(n)
    groups["C"] = []  # O(1)
    rows = fc.load(sd)  # O(r)
    rnd = fc.next_round(rows)  # O(r)
    found, said, bad = _screen(collect(reports, root), root, rows)  # O(k*(L+s) + r)
    gaps = [f for f in found if f.get("gap")]  # no brief, a plan-gap ledger row (#1522) | O(k)
    found = [f for f in found if not f.get("gap")]  # O(k)
    for v in task or []:  # O(t) iterations
        m = ALSO_RE.match(v)  # O(len)
        if m:  # O(1)
            tid, fl = m.group(1), rel(m.group(2), root)  # O(len)
        elif TASK_ID.match(v):  # O(1)
            tid, fl = v, None  # O(1)
        else:  # O(1)
            raise TaskError(f"--task {v}: write Tn or Tn=FILE")  # O(1)
        if free_run:  # O(1)
            raise TaskError(f"--task {v}: this run has no plan, so no task brief")  # O(1)
        if tid not in groups:  # O(1)
            raise TaskError(f"--task {v}: no such task in the plan ({', '.join(t.id for t in tasks)})")  # O(n)
        if tid in running:  # O(1)
            raise TaskError(f"--task {v}: {tid} is in progress; route after its commit")  # O(1)
        if fl is None:  # O(1)
            if every not in (None, tid):  # O(1)
                raise TaskError(f"--task {v}: every finding already goes to {every}")  # O(1)
            every = tid  # O(1)
        else:  # O(1)
            if per.get(fl, tid) != tid:  # O(1)
                raise TaskError(f"--task {v}: {fl} already goes to {per[fl]}")  # O(1)
            per[fl] = tid  # O(1)
    for fl in per if found else []:  # O(t) iterations
        if all(f["file"] != fl for f in [*found, *gaps]):  # a held gap is a finding of the call too | O(k)
            raise TaskError(f"--task {per[fl]}={fl}: no finding of this call is in {fl}")  # O(k)
    labels: dict[str, list[str]] = {}  # file -> report labels of all its findings, srcs included | O(1)
    for f in found:  # O(k) iterations
        ls = labels.setdefault(f["file"], [])  # O(1)
        ls += [lb for lb in [f.get("label", ""), *(str(x).rpartition("@")[0] for x in f.get("srcs") or [])] if lb and lb not in ls]  # O(s)
    dest = {fl: target(fl, ls) for fl, ls in labels.items()}  # one task per file | O(F*n*o)
    for f in found:  # O(k) iterations
        groups[dest[f["file"]]].append(f)  # O(1)
    import fleet_io  # lazy: it imports herdr_client | O(1)
    sroot = superlite_root or Path(__file__).resolve().parents[3]  # O(1)
    briefed = [t.id for t in tasks if groups[t.id]]  # task briefs this call writes, plan order | O(n)
    names = ", ".join(briefed) or "none"  # O(n)
    extras = {}  # task id -> extra files | O(1)
    for v in (also or []) if any(groups.values()) else []:  # O(a) iterations
        m = ALSO_RE.match(v)  # O(len)
        if free_run:  # every finding is the coordinator's, so every plain file joins its brief | O(1)
            if m:  # O(1)
                raise AlsoError(f"--also {v}: this run has no plan, so no task brief; pass --also FILE")  # O(1)
            tid, ef = "C", rel(v, root)  # O(len)
        elif m:  # O(1)
            tid, ef = m.group(1), rel(m.group(2), root)  # O(len)
            if tid not in briefed:  # O(1)
                raise AlsoError(f"--also {v}: {tid} gets no brief in this call ({names})")  # O(1)
        elif len(briefed) == 1:  # O(1)
            tid, ef = briefed[0], rel(v, root)  # O(len)
        else:  # O(1)
            raise AlsoError(f"--also {v} needs one task brief; this call writes {len(briefed)} ({names}): pass --also Tn={v}")  # O(1)
        if ef not in extras.setdefault(tid, []):  # O(e)
            extras[tid].append(ef)  # O(1)
    standing, rules = standing_note(sd), worker_rules(sd)  # O(file)
    note = [*standing, *([""] if standing and rules else []), *rules]  # the block every brief copies | O(note)
    try:  # a corrections error leaves the briefs without the section | O(1)
        corr = corrections.section(root)  # O(b)
    except Exception:  # O(1)
        corr = None  # O(1)
    lines: list[str] = []  # O(1)
    ledger = []  # O(1)
    for t in [*tasks, None]:  # O(n) iterations
        tid = t.id if t else "C"  # O(1)
        items = sorted(groups[tid], key=lambda f: (f["file"], f["line"]))  # O(k_t log k_t)
        if not items:  # O(1)
            continue  # O(1)
        n = last_n(sd, tid)  # O(f)
        for i, f in enumerate([f for f in items if not f.get("id")], n + 1):  # O(k_t) iterations
            f["id"] = f"F-{tid}-{i}"  # O(1)
        tier = max(f["tier"] for f in items)  # O(k_t)
        brief = sd / "briefs" / f"fix-{items[0]['id']}.md"  # O(1)
        brief.parent.mkdir(parents=True, exist_ok=True)  # O(1) I/O
        ex = extras.get(tid, [])  # O(1)
        found = [f["file"] for f in items]  # O(k_t)
        wt = fleet_io.worktree_sl(root, sroot, [*(t.owns if t else []), *found, *ex])  # O(k_t)
        text = (brief_text(sl_path, plan, t, items, tier, note, wt, ex, cps, plan_file, root.resolve(), corr, [f['file'] for f in items if f['file'] in per or every], claims.get(t.id, [])) if t  # O(k_t)
                else coordinator_text(sl_path, plan, items, tier, held, note, wt, cps, root.resolve(), corr, ex, free_run))  # O(k_t)
        brief.write_text(with_note(text, coord_note), encoding="utf-8")  # O(k_t) I/O
        files = ",".join(sorted({*found, *ex}))  # O(k_t log k_t)
        for f in items:  # O(k_t) iterations
            ledger.append(_row(f, rnd, "routed") | {"repeat": f.get("repeat", ""), "quote": f.get("quote", "")})  # O(1)
        lines.append(f"fixer tier={TIERS[tier]} brief={brief} files={files} task={t.id if t else 'coordinator'}")  # O(1)
    ledger += [_row(f, rnd, "plan-gap") | {"quote": f.get("quote", "")} for f in gaps]  # O(k)
    ledger += [_row(f, rnd, "unverified") for f in bad]  # O(k)
    for row in ledger:  # O(k) iterations
        try:  # the ledger is a record, not a gate | O(1)
            fc.append(sd, row)  # O(1) I/O
        except OSError:  # O(1)
            break  # O(1)
    for n in said:  # O(k) iterations
        print(n, file=sys.stderr)  # O(1)
    if notes is not None:  # O(1)
        notes.extend(said)  # O(k)
    return lines  # O(n)


def dismiss(sd: Path, fp: str, ruling: str) -> tuple[int, str]:  # O(r)
    """Record finding `fp` as dismissed: a ledger row and a ruling line in progress.md."""
    ruling = one_line(ruling)  # O(s)
    old = next((r for r in reversed(fc.load(sd)) if r.get("fp") == fp), None)  # O(r)
    if not ruling:  # O(1)
        return 2, "error: --ruling must not be empty"  # O(1)
    if not old:  # O(1)
        return 2, f"error: unknown finding fingerprint {fp}"  # O(1)
    fc.append(sd, {**old, "state": "dismissed", "ruling": ruling})  # O(1) I/O
    line = f"- Ruling: finding {fp} {old.get('file')}:{old.get('line')} dismissed - {ruling}\n"  # O(s)
    with open(Path(sd) / "progress.md", "ab+") as fh:  # incident's lock, text line (its append writes JSON) | O(1)
        incident._lock(fh)  # O(1)
        try:  # O(1)
            fh.seek(0, 2)  # O(1)
            fh.write(line.encode("utf-8"))  # O(s) I/O
            fh.flush()  # O(1)
            os.fsync(fh.fileno())  # O(s) I/O
        finally:  # O(1)
            incident._unlock(fh)  # O(1)
    return 0, f"dismissed {fp}"  # O(1)


def _state(r: dict[str, Any], root: Path | None) -> str:  # a row's state; a routed finding whose quote left its file shows as fixed | O(L*q + s)
    if root is None or r.get("state") != "routed" or not r.get("quote"):  # O(1)
        return str(r.get("state"))  # O(1)
    why = fc.verify(root, r)["reason"]  # O(L*q + s)
    return {"quote not in file": "fixed (quote gone)", "file not found": "fixed (file gone)"}.get(why, str(r.get("state")))  # O(1)


def rounds_text(rows: list[dict[str, Any]], root: Path | None = None) -> str:  # the ledger as markdown, one section per round, one line per fingerprint and round | O(r log r + r*(L*q + s))
    if not rows:  # O(1)
        return "rounds: none"  # O(1)
    newest = {r["fp"]: r for r in rows if r.get("fp")}  # the last ledger row of each fingerprint | O(r)
    out: list[str] = []  # O(1)
    for rn in sorted({int(r.get("round") or 0) for r in rows}):  # O(r log r)
        out += [f"## Round {rn}", ""]  # O(1)
        shown: dict[object, dict[str, Any]] = {}  # fingerprint (or row index without one) -> its newest row; insertion keeps the first row's place | O(1)
        for i, r in enumerate(rows):  # O(r) iterations
            if int(r.get("round") or 0) == rn:  # O(1)
                shown[r.get("fp") or i] = r  # O(1)
        for r in shown.values():  # O(r) iterations
            line = f"- {r.get('id') or '-'} {r.get('file')}:{r.get('line')} - {r.get('problem')} (tier {r.get('tier')}) fp {r.get('fp')}: {_state(r, root)}"  # O(L*q + s)
            last = newest.get(r.get("fp"), r)  # O(1)
            if last.get("state") == "dismissed" and rn < int(last.get("round") or 0):  # O(1)
                line += f" (dismissed in round {int(last.get('round') or 0)})"  # O(1)
            out.append(line)  # O(1)
        out.append("")  # O(1)
    return "\n".join(out).rstrip() + "\n"  # O(r)


def send_lines(lines: list[str], sl_path: str, plan: str, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run) -> int:  # O(n) spawns; start one fixer worker per `fixer tier= brief=` line, first non-zero exit code (a timeout is 3)
    code = 0  # O(1)
    for line in lines:  # O(n) iterations
        tier = re.search(r"\btier=(\S+)", line)  # O(len)
        brief = re.search(r"\bbrief=(\S+)", line)  # O(len)
        if not tier or not brief:  # O(1)
            print(f"error: cannot send: {line}", file=sys.stderr)  # O(1)
            code = code or 2  # O(1)
            continue  # O(1)
        label = Path(brief.group(1)).stem.removeprefix("fix-")  # O(1)
        argv = [sl_path, "fleet", "spawn", "--role", "fixer", "--tier", tier.group(1), "--brief", brief.group(1), "--label", label, "--plan", plan]  # O(1)
        try:  # O(1)
            cp = run(argv, capture_output=True, text=True, timeout=600)  # O(spawn)
            rc, out, err = cp.returncode, cp.stdout or "", cp.stderr or ""  # O(1)
        except subprocess.TimeoutExpired:  # O(1)
            rc, out, err = 3, "", f"error: fleet spawn timed out for {label}\n"  # O(1)
        print(out, end="" if out.endswith("\n") or not out else "\n")  # O(len)
        if err:  # O(1)
            print(err, end="" if err.endswith("\n") else "\n", file=sys.stderr)  # O(len)
        code = code or rc  # O(1)
    return code  # O(1)


def main(argv: list[str] | None = None) -> int:  # O(d + route)
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10))[0])  # O(1)
    sub = ap.add_subparsers(dest="cmd", required=True)  # O(1)
    r = sub.add_parser("route", help="write one fixer brief per owning task and print the fixer lines")  # O(1)
    r.add_argument("--plan", required=True)  # O(1)
    r.add_argument("--also", action="append", default=[], metavar="[Tn=]FILE", help="an extra file the fix may edit (repeatable)")  # O(1)
    r.add_argument("--task", action="append", default=[], metavar="Tn[=FILE]", help="route every finding (or those in FILE) to task Tn (repeatable)")  # O(1)
    r.add_argument("--note", metavar="FILE", help="path to a notes file appended as ## Coordinator notes to every fix brief; inline text is not accepted")  # O(1)
    r.add_argument("--send", action="store_true", help="start one fixer worker per brief (fleet on only)")  # O(1)
    r.add_argument("reports", nargs="+", metavar="REPORT.json")  # O(1)
    d = sub.add_parser("dismiss", help="record a finding fingerprint as no defect or as a deferred fix")  # O(1)
    d.add_argument("fp")  # O(1)
    d.add_argument("--ruling", required=True)  # O(1)
    d.add_argument("--plan", required=True)  # O(1)
    q = sub.add_parser("rounds", help="print the findings ledger as markdown")  # O(1)
    q.add_argument("--plan", required=True)  # O(1)
    q.add_argument("--out")  # O(1)
    a = ap.parse_args(argv)  # O(1)
    if a.cmd == "dismiss":  # O(1)
        try:  # O(1)
            code, msg = dismiss(state.resolve(a.plan), a.fp, a.ruling)  # O(r)
        except (OSError, pt.PlanError) as exc:  # O(1)
            code, msg = 2, f"error: {exc}"  # O(1)
        print(msg, file=sys.stderr if code else sys.stdout)  # O(1)
        return code  # O(1)
    if a.cmd == "rounds":  # O(1)
        sd = state.resolve(a.plan)  # O(d)
        text = rounds_text(fc.load(sd), Path(state.project(sd)))  # O(r log r)
        if a.out:  # O(1)
            Path(a.out).write_text(text, encoding="utf-8")  # O(r) I/O
        print(text, end="" if text.endswith("\n") else "\n")  # O(r)
        return 0  # O(1)
    sl_path = str(Path(__file__).resolve().parent / "sl")  # O(1)
    if a.send and not fs.is_on(state.resolve(a.plan)):  # O(w)
        print("error: --send needs the fleet on (sl fleet on --plan PLAN); without the fleet start each brief with the Agent tool", file=sys.stderr)  # O(1)
        return 2  # O(1)
    note = None  # O(1)
    if a.note is not None:  # before any brief | O(1)
        if not Path(a.note).is_file():  # O(1)
            print(f"error: note not found: {Path(a.note).resolve()}; --note takes the path of a notes file, not inline text: write the notes to a file (for example under .superlite/briefs/) and pass its path", file=sys.stderr)  # O(1)
            return 2  # O(1)
        try:  # O(1)
            note = Path(a.note).read_text(encoding="utf-8")  # O(file)
        except (OSError, UnicodeError) as exc:  # O(1)
            print(f"error: cannot read note {Path(a.note).resolve()}: {exc}", file=sys.stderr)  # O(1)
            return 2  # O(1) before any brief
        import fleet  # lazy: fleet imports this module | O(1)
        import fleet_io  # lazy: it imports herdr_client | O(1)
        sd = state.resolve(a.plan)  # O(d)
        bad = fleet_io.brief_outside(note, state.project(sd), sd)  # O(file)
        if bad:  # O(1)
            print(fleet.outside_error("note", Path(a.note).resolve(), bad, sd), file=sys.stderr)  # O(1)
            return 2  # O(1)
    try:  # O(1)
        said = []  # O(1)
        lines = route(state.resolve(a.plan), Path(a.plan), a.reports, sl_path, also=a.also, notes=said, coord_note=note, task=a.task)  # O(route)
    except ReportError as exc:  # O(1)
        print(f"error: cannot read report {exc}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    except (AlsoError, TaskError) as exc:  # O(1)
        print(f"error: {exc}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    except pt.PlanError as exc:  # O(1)
        print(f"error: {exc}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    u, dm = sum(n.startswith("UNVERIFIED") for n in said), sum(n.startswith("DISMISSED") for n in said)  # O(k)
    g = sum(n.startswith("PLAN GAP") for n in said)  # O(k)
    gap = f", {g} plan gap{'s' if g > 1 else ''}" if g else ""  # O(1)
    none = f"findings: none routed ({u} unverified, {dm} dismissed{gap})" if said else "findings: none"  # O(1)
    print("\n".join(lines) if lines else none)  # O(n)
    return send_lines(lines, sl_path, a.plan) if a.send else 0  # O(n) spawns


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
