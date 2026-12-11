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
from __future__ import annotations
from collections.abc import Callable
import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import next_tasks as nt  # noqa: E402
import plan_tools as pt  # noqa: E402
import state  # noqa: E402
import testcmd  # noqa: E402
import commit_task  # noqa: E402
import corrections  # noqa: E402
import finding_check as fc  # noqa: E402
import fleet_state as fs  # noqa: E402
import incident  # noqa: E402
from pool import currents  # noqa: E402

TIERS = {1: "sonnet", 2: "sonnet-high", 3: "opus"}  # finding tier -> fixer tier name
RULING = "final-review fix outside every Owns"  # the --claim ruling for a file no task owns
ALSO_RULING = "coordinator ruling: the fix needs this file (findings route --also)"  # the --claim ruling for an --also file
FORMAT_RULE = ("Formatting: only when the project names a format command (its AGENTS.md, CLAUDE.md or scripts), and then only the lines of "
               "your fix: pass it only the paths of the files you changed, never run it over the whole tree, and leave a file unformatted when "
               "it would change lines outside your fix (preview with its check or diff mode); a format command that takes no paths is the "
               "coordinator's, once at the final-review gate. A project that names no format command: run no formatter at all, not even one "
               "you pick yourself (B416: a fixer ran a formatter over a whole 3,006-line file outside its fix).")
CHECKPOINT_RULE = ("commit_task stores a hidden checkpoint under `refs/superlite/` (not a commit on the branch), so your files stay "
                   "modified in `git status` after it: that is normal, not a concern to report.")
TASK_RULING = "coordinator ruling: findings route --task names this task"  # the --claim ruling for a --task file outside the task's Owns
ALSO_RE = re.compile(r"^([A-Z]{1,3}\d+[A-Za-z]?)=(.+)$")  # an --also value `Tn=FILE`


class AlsoError(ValueError):
    """An --also value that names no brief this call writes, or a bare file when the call writes not exactly one."""


class TaskError(ValueError):
    """A --task value that is malformed, names no task, a task in progress, or a scope another --task already took."""


TASK_ID = re.compile(r"^[A-Z]{1,3}\d+[A-Za-z]?$")
NOISE = {"tests", "test", "src", "py", ""}  # path words that tell nothing about a task


def _json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def running_tasks(sd: Path) -> set[str]:
    """Task ids a busy pool agent or a busy implementer worker of `fleet.json` is on; an unreadable file adds nothing."""
    sd = Path(sd)
    out = set()
    pool = _json(sd / "pool.json")
    agents = pool.get("agents") if isinstance(pool, dict) else None
    for ag in agents if isinstance(agents, list) else []:
        if isinstance(ag, dict) and ag.get("busy"):
            out.update(t for t in currents(ag) if TASK_ID.match(t))
    fleet = _json(sd / "fleet.json")
    workers = fleet.get("workers") if isinstance(fleet, dict) else None
    for w in workers.values() if isinstance(workers, dict) else []:
        if isinstance(w, dict) and w.get("state") == "busy" and w.get("role") in (None, "", "implementer"):
            out.update(t for t in (x.strip() for x in str(w.get("task") or "").split(",")) if TASK_ID.match(t))
    return out


def tokens(path: str) -> set[str]:
    """Lowercase path words: the `/` parts and the words of the stem, without test/src noise."""
    p = str(path).replace("\\", "/").lower()
    parts = [x for x in p.split("/") if x]
    words = list(parts)
    if parts:
        words += re.split(r"[_.\-]", parts[-1])
    return {w for w in words if w not in NOISE}


def closest_task(path: str, tasks: list[pt.Task], committed: set[str], running: set[str]) -> pt.Task | None:
    """The committed, not running task sharing most path words with the file (later task on a tie), else None."""
    mine = tokens(path)
    best, key = None, None
    for i, t in enumerate(tasks):
        if t.id not in committed or t.id in running:
            continue
        theirs = set().union(*(tokens(o) for o in t.owns)) if t.owns else set()
        k = (len(mine & theirs), i)
        if key is None or k > key:
            best, key = t, k
    return best


def source_tasks(label: str, tasks: list[pt.Task]) -> list[pt.Task]:
    """The plan tasks a `review-T3` or `review-T3,T7` report label names, in plan order; any other label names none."""
    m = re.fullmatch(r"review-([A-Z]{1,3}\d+[A-Za-z]?(?:,[A-Z]{1,3}\d+[A-Za-z]?)*)", str(label or "").strip())
    ids = set(m.group(1).split(",")) if m else set()
    return [t for t in tasks if t.id in ids]


class ReportError(Exception):
    """A report file that cannot be read or is not a JSON object."""


def load_report(path: str) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReportError(path) from exc
    if not isinstance(data, dict):
        raise ReportError(path)
    return data


def rel(file: str, root: Path) -> str:
    """A finding path as the plan writes it: no `./`, an absolute path made relative to the root (symlinks resolved)."""
    s = str(file).strip().replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    if Path(s).is_absolute():
        p = Path(s).resolve()
        try:
            return p.relative_to(root).as_posix()
        except ValueError:  # outside the root: keep it as given
            return p.as_posix()
    return s


def one_line(s: object) -> str:
    return " ".join(str(s).split())


def report_src(label: str, items: object) -> str:  # a report's source: its label and a hash of its findings list
    blob = json.dumps(items if isinstance(items, list) else [], sort_keys=True, ensure_ascii=False)
    return f"{label}@{hashlib.sha256(blob.encode('utf-8')).hexdigest()[:12]}"


def collect(reports: list[str], root: Path) -> list[dict[str, Any]]:
    """Findings of all reports, normalized and deduped on (file, line, problem); the first report wins."""
    seen, out, kept = set(), [], {}
    for rp in reports:
        data = load_report(rp)
        label = str(data.get("label") or Path(rp).stem)
        items = data.get("findings")
        src = report_src(label, items)
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict) or not it.get("file"):
                continue
            try:
                line = int(it.get("line") or 0)
            except (TypeError, ValueError):
                line = 0
            try:
                tier = min(3, max(1, int(it.get("tier") or 1)))
            except (TypeError, ValueError):
                tier = 1
            f = {"file": rel(it["file"], root), "line": line, "problem": one_line(it.get("problem", "")),
                 "fix": one_line(it.get("fix", "")), "tier": tier, "label": label,
                 "quote": one_line(it.get("quote") or ""), "srcs": [src]}
            carried = it.get("fp")
            if isinstance(carried, str) and re.fullmatch(r"[0-9a-f]{10}", carried.strip().lower()):
                f["cfp"] = carried.strip().lower()
            key = (f["file"], f["line"], f["problem"], f.get("cfp") or "")
            if key not in seen:
                seen.add(key)
                out.append(f)
                kept[key] = f
            elif src not in kept[key]["srcs"]:
                kept[key]["srcs"].append(src)
    return out


def last_n(sd: Path, tid: str) -> int:
    """The highest n of an `F-<tid>-<n>` id in the names of <sd>/fixes and <sd>/briefs and in the heading of a brief."""
    pat = re.compile(rf"(?<![A-Za-z0-9])F-{re.escape(tid)}-(\d+)(?!\d)")
    top = 0
    for sub in ("fixes", "briefs"):
        d = sd / sub
        if not d.is_dir():
            continue
        for p in d.iterdir():
            top = max([top, *(int(m) for m in pat.findall(p.name))])
            if sub == "briefs" and p.name.startswith("fix-") and p.suffix == ".md":  # a brief heading lists all its ids
                try:
                    with p.open(encoding="utf-8") as fh:
                        head = fh.readline()
                except OSError:
                    continue
                top = max([top, *(int(m) for m in pat.findall(head))])
    return top


def plan_free(plan: Path) -> bool:
    """True when PLAN is a run folder with no plan file (#1303)."""
    return Path(plan).is_dir() and pt.run_plan(state.plan_dir(plan)) is None


def standing_note(sd: Path) -> list[str]:
    """The standing-note line of `<sd>/briefs/lead.md` and the four-space lines right after it; [] when absent or unreadable."""
    import backlog_brief as bb  # lazy, as fleet_io below
    try:
        rows = (Path(sd) / "briefs" / "lead.md").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return []
    for i, ln in enumerate(rows):
        if ln == bb.NOTE_HEAD:
            out = [ln]
            for nxt in rows[i + 1:]:
                if not nxt.startswith("    "):
                    break
                out.append(nxt)
            return out
    return []


RULE_PHRASE = "copy this sentence into every worker brief."  # the lead brief's mark of a sentence every worker gets (#1310)
NOTES_HEAD = "## Coordinator notes\n\nThese notes add to the fix brief above; fix only the findings it lists all the same."


def worker_rules(sd: Path) -> list[str]:
    """The sentences ending in RULE_PHRASE of `<sd>/briefs/lead-build.md`, else lead.md; standing-note lines and duplicates skipped."""
    briefs = Path(sd) / "briefs"
    path = briefs / "lead-build.md"
    try:
        rows = (path if path.is_file() else briefs / "lead.md").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return []
    import backlog_brief as bb  # lazy, as standing_note above
    out, in_note = {}, False  # a dict keeps file order and drops duplicates
    for ln in rows:
        if ln == bb.NOTE_HEAD or (in_note and ln.startswith("    ")):
            in_note = True
            continue
        in_note = False
        end = ln.find(RULE_PHRASE)
        while end >= 0:
            cut = ln.rfind(". ", 0, end)
            out[ln[cut + 2 if cut >= 0 else 0:end + len(RULE_PHRASE)].strip()] = None
            end = ln.find(RULE_PHRASE, end + len(RULE_PHRASE))
    return list(out)


def with_note(text: str, note: str | None) -> str:  # TEXT with NOTE as `## Coordinator notes`; an empty note adds nothing
    body = (note or "").strip()
    return f"{text}\n{NOTES_HEAD}\n\n{body}\n" if body else text


QUOTE_SPAN = re.compile(r" quote: `.*`(?=(?: fp: \S+)?$)", re.M)  # a finding's quote span, up to its fp or the line end
FINDING_TEXT = re.compile(r"^(- \S+ .+?:\d+ - ).*( \(tier \d+, from [^()\n]*\)(?: quote: ``)?(?: fp: \S+)?)$", re.M)  # a finding line around its problem and fix text, after QUOTE_SPAN
ROUND_TEXT = re.compile(r"^(- \S+ .+?:\S+ - ).*( \(tier [^()\n]*\) fp \S+: .*)$", re.M)  # a rounds line around its problem text


NOTE_MARK = re.compile(r"^(?:[>*+-]\s+)+")  # leading list or quote markers of a copied note line


def _note_key(ln: str) -> str:  # LN trimmed, leading list or quote markers dropped
    return NOTE_MARK.sub("", ln.strip()).strip()


def unquoted(text: str, sd: Path | None = None) -> str:  # TEXT with the standing-note block, each finding's problem, fix and quote text and each rounds line's problem blanked, line count kept; with SD, every line equal to a line of its standing note too, wherever copied (#1089, #1243, #1264)
    import backlog_brief as bb  # lazy, as standing_note above
    keys = {k for k in map(_note_key, standing_note(sd) + worker_rules(sd)) if k and not k.startswith(("```", "~~~"))} if sd is not None else set()  # a fence line stays: blanking one would hide the paths after it from the check; worker rule sentences blank like the note (F-T2-1)
    out, in_note = [], False
    for ln in text.split("\n"):
        if ln.strip() == bb.NOTE_HEAD:
            in_note = True
            out.append("")
        elif in_note and ln.startswith("    "):
            out.append("")
        elif _note_key(ln) in keys:
            in_note = False
            out.append("")
        else:
            in_note = False
            out.append(ln)
    return ROUND_TEXT.sub(r"\1\2", FINDING_TEXT.sub(r"\1\2", QUOTE_SPAN.sub(" quote: ``", "\n".join(out))))


def task_cmd(task: object) -> str | None:  # the task's **Tests:** cmd= command, or None
    field = getattr(task, "field_text", None)
    return testcmd.task_command(field("tests")) if field else None


def worker_name(fid: str) -> str:  # the run_tests --worker name of a fixer brief: fix-<first finding id>, 64 characters at most
    return ("fix-" + re.sub(r"[^A-Za-z0-9_-]", "-", fid))[:64]


def shared_lines(sl_path: str, task_id: str | None = None, plan_file: Path | None = None, cmd: str | None = None, coordinator: bool = False, worker: str | None = None, plan_free: bool = False) -> list[str]:
    """The Per finding and Verify paragraphs every fixer brief holds."""
    tail = "then run the printed `wait:` line in the foreground (never as a background command) and end your turn only after it reports."
    if task_id and plan_file and cmd:
        verify = (f"Verify: `{sl_path} run_tests --fast <the test files you touched> --task {task_id} --plan {plan_file} --background` "
                  f"runs {task_id}'s **Tests:** cmd= (`{cmd}`), then the paths it does not name through the project's fast runner, {tail}")
    else:
        wflag = f" --worker {worker}" if worker else ""
        verify = f"Verify: `{sl_path} run_tests --fast <the test files you touched>{wflag} --background`, {tail}"
    out = ["",
           "Per finding: read `.superlite/fixes/<id>.md` first if it exists, and rewrite it when you finish (fixing.md format). "
           "Fix only these findings, one regression test each, except a doc- or comment-only fix (no code a test runs): "
           "its `FIXED` line ends `- no test: doc-only`. Red run first: run each regression test red before its fix "
           "(a fix already in place: get its red run in a mutation tree, `sl mutate start`, your `Red run first:` rule, never by taking it out in the shared tree); its `FIXED` line ends "
           "`- red: <that run's summary line>`, for example `- red: tests (fast): 0 passed, 1 failed`. "
           "A finding you report open keeps its brief line's file and copies that line's `fp:` value into its JSON finding as `\"fp\"`, so `findings route` matches it to the finding it reports on (#1549). "
           "Seams (`superlite:test-driven-development`, Bugfixes), for a fix that needs a regression test: test at the "
           "bug's call site; when that seam is missing, test at the closest seam that fails on the unfixed code for the "
           "same defect and put `- missing seam: <seam>` before the `- red:` part; when no seam fails first, make no fix, "
           "report `NOT_FIXED - <finding> - missing seam: <seam>; evidence: <reproduction>` and start that finding's JSON "
           "`problem` with `missing seam:` (a plan gap the coordinator rules on).",
           "",
           verify]
    if plan_free:
        out.append("No `--task` here: this run has no plan, so the project's test command runs these files.")
    elif coordinator:
        out.append("No `--task` here: the tasks owning these files are in progress, so the project's test command runs these files "
                   "(a task's **Tests:** cmd= does not apply).")
    return out + ["The `--background` run prints a `next:` cue and, as its last line, the `wait:` line; give that wait's Bash call a timeout of "
                  "600000 ms (the default 120000 ms ends a longer wait early).",
                  FORMAT_RULE]


def head_lines(sl_path: str, plan: Path, note: Sequence[str], wt: tuple[str, list[str]] | None, root: Path | None = None) -> list[str]:  # the sl, PLAN and worktree-sl lines
    import fleet_io  # lazy: it imports herdr_client
    out = [f"sl (type it literally in every command): {sl_path}"]
    if wt:
        out += [f"Worktree sl (live checks of the tools this fix touches: {', '.join(wt[1])}; type it literally): {wt[0]}",
                fleet_io.WORKTREE_REST]
    return out + [f"PLAN={plan}", *([f"Root: {Path(root).resolve().as_posix()}"] if root else [])]



def checkpoint_line(st: dict[str, Any] | None, task_id: str | None = None) -> str:  # the reviewed-version line of a fix brief
    entries = st.get("entries") if isinstance(st, dict) and st.get("run") else None
    entries = [e for e in entries if isinstance(e, dict) and e.get("task") and e.get("sha")] if isinstance(entries, list) else []
    if not entries:
        return ("Reviewed version: no checkpoint yet; run an experiment in a mutation tree of `HEAD` "
                "(`sl mutate start HEAD --name NAME`), never edited and reverted in the shared tree, and never with `git checkout --` there.")
    own = next((e for e in reversed(entries) if e["task"] == task_id), None) if task_id else None  # a task's last entry
    e = own or entries[-1]
    assert st is not None  # entries are non-empty only for a dict state
    ref = f"{commit_task.autocommit.REF_ROOT}/{st['run']}/{e['task']}"
    what = f"{e['task']}'s checkpoint {e['sha']}" if own else f"newest checkpoint {e['sha']} ({e['task']}"
    what += f" (ref {ref})" if own else f", ref {ref})"
    return (f"Reviewed version: {what}: `git show {e['sha']}:<path>` prints a file as reviewed; "
            f"for an experiment make a mutation tree of that checkpoint (`sl mutate start {e['sha']} --name NAME`), "
            "never edit and revert in the shared tree, and never with `git checkout --` there.")


TREE_RULE = ("Edit only files under Root, by absolute paths; a copy elsewhere (the main checkout, the folder that holds sl) is not yours. "
             "`git status` showing files changed against HEAD is the run's normal state: never revert, restore or stash a file you did not change "
             "(`git checkout`, `git restore` and `git stash` are denied to workers).")
CURRENT: Any = object()  # checkpoints default: the current checkout's state


def run_checkpoints(plan: Path) -> dict[str, Any] | None:  # the checkpoint state commit_task writes for this plan's checkout, or None
    gr = state.git_root(plan)
    try:
        return json.loads((Path(gr) / commit_task.autocommit.STATE).read_text(encoding="utf-8")) if gr else None
    except (OSError, ValueError):
        return None


def finding_line(i: dict[str, Any]) -> str:  # one finding of a brief, ending in its quote and fingerprint
    rep = f", repeat of {i['repeat']}" if i.get("repeat") else ""
    quote = f" quote: `{i['quote']}`" if i.get("quote") else ""
    fp = f" fp: {i['fp']}" if i.get("fp") else ""
    return f"- {i['id']} {i['file']}:{i['line']} - {i['problem']} - {i['fix']} (tier {i['tier']}, from {i['label']}{rep}){quote}{fp}"


def corr_lines(corr: str | None) -> list[str]:  # the corrections block after the standing note
    return [corr, ""] if corr else []


def brief_text(sl_path: str, plan: Path, task: pt.Task, items: list[dict[str, Any]], tier: int, note: Sequence[str] = (), wt: tuple[str, list[str]] | None = None, extras: Sequence[str] = (), checkpoints: dict[str, Any] | None = CURRENT, plan_file: Path | None = None, root: Path | None = None, corr: str | None = None, forced: Sequence[str] = (), claimed: Sequence[str] = ()) -> str:
    ids = ", ".join(i["id"] for i in items)
    owns = [*task.owns, *claimed]  # plan Owns plus the ledger-claimed entries
    outside = sorted({i["file"] for i in items if not nt.owns_match(i["file"], owns)})  # files no Owns of this task lists
    found = {i["file"] for i in items}
    extra_outside = sorted(e for e in extras if e not in found and not nt.owns_match(e, owns))
    lines = [f"# Fix {ids} · tier {tier} · task {task.id}",
             *head_lines(sl_path, plan, note, wt, root),
             f"Task: {task.id} · Owns: {', '.join(task.owns)}{' · Claimed: ' + ', '.join(claimed) if claimed else ''}",
             checkpoint_line(commit_task.autocommit.load_state() if checkpoints is CURRENT else checkpoints, task.id),
             TREE_RULE]
    if extras:
        lines.append(f"Extra files (findings route --also; the fix may edit them too): {', '.join(extras)}")
    lines += ["", *note] if note else []
    lines += ["", *corr_lines(corr)] if corr else [""]
    lines.append("Findings:")
    lines += [finding_line(i) for i in items]
    lines += shared_lines(sl_path, task.id, plan_file or plan, task_cmd(task), worker=worker_name(items[0]["id"]))
    lines.append(f"Commit: `{sl_path} commit_task {task.id} --fix {','.join(i['id'] for i in items)} --plan {plan}`")
    if not commit_task.autocommit.is_on():  # autocommit makes real commits: a dirty status then means files left uncommitted
        lines.append(CHECKPOINT_RULE)
    for f in outside:
        lines.append(f"Before committing {f} (outside {task.id}'s Owns): "
                     f"`{sl_path} commit_task {task.id} --claim {shlex.quote(f)} --ruling \"{TASK_RULING if f in forced else RULING}\" --plan {plan}`")
    for f in extra_outside:
        lines.append(f"Before committing {f} (outside {task.id}'s Owns): "
                     f"`{sl_path} commit_task {task.id} --claim {shlex.quote(f)} --ruling \"{ALSO_RULING}\" --plan {plan}`")
    return "\n".join(lines) + "\n"


def coordinator_text(sl_path: str, plan: Path, items: list[dict[str, Any]], tier: int, running: list[str], note: Sequence[str] = (), wt: tuple[str, list[str]] | None = None, checkpoints: dict[str, Any] | None = CURRENT, root: Path | None = None, corr: str | None = None, extras: Sequence[str] = (), plan_free: bool = False) -> str:
    ids = ", ".join(i["id"] for i in items)
    held = ", ".join(running) or "-"
    lines = [f"# Fix {ids} · tier {tier} · coordinator commit",
             *head_lines(sl_path, plan, note, wt, root),
             "Task: none · run without a plan" if plan_free else f"Task: none · running: {held}",
             checkpoint_line(commit_task.autocommit.load_state() if checkpoints is CURRENT else checkpoints, None),
             TREE_RULE]
    if extras:
        lines.append(f"Extra files (findings route --also; the fix may edit them too): {', '.join(extras)}")
    lines += ["", *note] if note else []
    lines += ["", *corr_lines(corr)] if corr else [""]
    lines.append("Findings:")
    lines += [finding_line(i) for i in items]
    lines += shared_lines(sl_path, coordinator=True, worker=worker_name(items[0]["id"]), plan_free=plan_free)
    if plan_free:
        lines.append("Commit: none by you: this run has no plan, so no task commits these files. Do not run commit_task; "
                     "end your report with `commit: held for the coordinator` instead of the commit id. "
                     "The coordinator commits these files.")
        return "\n".join(lines) + "\n"
    lines.append(f"Commit: none by you: no committed task is free ({held} in progress). Do not run commit_task; "
                 "end your report with `commit: held for the coordinator` instead of the commit id. "
                 "The coordinator commits these files once those tasks are done.")
    return "\n".join(lines) + "\n"


def _is_gap(f: dict[str, Any]) -> bool:  # a fixer's missing-seam finding: its problem starts `missing seam:`
    return str(f.get("problem") or "").strip().lower().startswith("missing seam:")


def _newest(rows: list[dict[str, Any]], fp: str) -> dict[str, Any] | None:  # the newest routed, dismissed or plan-gap row of FP
    for r in reversed(rows):
        if r.get("fp") == fp and r.get("state") in ("routed", "dismissed", "plan-gap"):
            return r
    return None


def _tier(row: dict[str, Any], tier: int) -> int:  # TIER or ROW's tier, whichever is higher
    try:
        return max(tier, int(row.get("tier") or 1))
    except (TypeError, ValueError):
        return tier


def _screen(found: list[dict[str, Any]], root: Path, rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    """Survivors (a plan gap marked `gap`), stderr notes and the dropped unverified findings (each with a `reason`)."""
    notes, bad, merged = [], [], {}
    for f in found:
        f = dict(f)
        carried = f.pop("cfp", None)  # a carried fp counts only after verification
        need = str(f.get("label", "")).upper().startswith("FR")  # a final-review finding must quote
        if need or f.get("quote"):
            v = fc.verify(root, f)
            if v["state"] == "unverified":
                f["reason"] = v["reason"]
                bad.append(f)
                notes.append(f"UNVERIFIED {f['file']}:{f['line']} - {f['problem']} ({v['reason']}) from {f['label']}")
                continue
            f["line"] = v["line"]  # a moved quote corrects the line
        own = fc.fingerprint(f["file"], f.get("quote", ""), f["problem"])
        held = _newest(rows, carried) if carried else None  # a carried fp: the fixer's copy of its brief line's fp
        f["fp"] = carried if held and held.get("file") == f["file"] else own
        if f["fp"] in merged:
            kept = merged[f["fp"]]
            kept["tier"] = max(kept["tier"], f["tier"])
            kept["srcs"] = [*(kept.get("srcs") or []), *(s for s in (f.get("srcs") or []) if s not in (kept.get("srcs") or []))]
            if _is_gap(f) and not _is_gap(kept):  # the gap text leads, so report order never routes a gap (#1522)
                kept["problem"], f["problem"] = f["problem"], kept["problem"]
            for key in ("problem", "fix"):  # a different second defect or fix is kept, not lost
                extra = str(f.get(key) or "")
                if extra and extra not in str(kept.get(key) or ""):
                    kept[key] = f"{kept[key]}; {extra}" if kept.get(key) else extra
        else:
            merged[f["fp"]] = f
    out = []
    for f in merged.values():
        old = fc.prior(rows, f["fp"])
        if old and old.get("state") == "dismissed":
            notes.append(f"DISMISSED {f['fp']} {f['file']}:{f['line']} - {f['problem']} (ruled: {old.get('ruling', '')})")
            continue
        last = _newest(rows, f["fp"])
        if _is_gap(f):  # a fixer's missing seam: no brief, id and tier kept (#1522)
            if last:
                f["id"] = last.get("id") or ""
                try:  # the row's tier, never the fixer's own
                    f["tier"] = int(last.get("tier") or f["tier"])
                except (TypeError, ValueError):
                    pass
            f["gap"] = True
            notes.append(f"PLAN GAP {f['fp']} {f.get('id') or '-'} {f['file']}:{f['line']} - {f['problem']} from {f['label']}")
            out.append(f)
            continue
        seen = {s for r in rows if r.get("fp") == f["fp"] and r.get("state") == "routed" for s in (r.get("srcs") or [])}
        if old and f.get("srcs") and set(f["srcs"]) <= seen and old.get("id"):  # a re-route of a routed report: id and tier kept (#1155)
            f["id"] = old["id"]
            try:
                f["tier"] = max(f["tier"], int(old.get("tier") or 1))
            except (TypeError, ValueError):
                pass
            f["repeat"] = old.get("repeat") or ""
        elif last and last.get("state") == "plan-gap":  # a repeat of a plan gap: its tier, no raise (#1522)
            f["tier"] = _tier(last, f["tier"])
            f["repeat"] = last.get("id") or ""
        elif old:  # a repeat: one tier up, at most 3
            try:
                f["tier"] = min(3, max(f["tier"], int(old.get("tier") or 1) + 1))
            except (TypeError, ValueError):
                pass
            f["repeat"] = old.get("id") or ""
        out.append(f)
    return out, notes, bad


def screen(found: list[dict[str, Any]], root: Path, sd: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Verify, fingerprint, merge and ledger-check findings; return the survivors and the stderr notes."""
    out, notes, _ = _screen(found, Path(root), fc.load(sd))
    return [f for f in out if not f.get("gap")], notes


def _row(f: dict[str, Any], rnd: int, state: str) -> dict[str, Any]:  # one ledger row
    return {"round": rnd, "id": f.get("id", ""), "fp": f.get("fp") or fc.fingerprint(f["file"], f.get("quote", ""), f["problem"]),
            "file": f["file"], "line": f["line"], "problem": f["problem"], "tier": f["tier"], "label": f["label"],
            "state": state, "reason": f.get("reason", ""), "srcs": list(f.get("srcs") or [])}


def route(sd: Path, plan: Path, reports: list[str], sl_path: str, also: list[str] | None = None,
          superlite_root: str | None = None, notes: list[str] | None = None, coord_note: str | None = None, task: list[str] | None = None) -> list[str]:
    """Write one fixer brief per owning task; return the `fixer ...` lines in plan task order."""
    sd = Path(sd).resolve()
    root = Path(state.project(sd))  # the project root, as fleet.py takes it
    plan = Path(plan).resolve()
    free_run = plan_free(plan)
    tasks = [] if free_run else pt.Plan.load(str(plan)).tasks
    if not tasks and not free_run:
        raise pt.PlanError(f"plan has no tasks: {plan}")
    plan_file = None if free_run else pt.resolve_plan(str(plan)).resolve()  # run_tests reads cmd= only from a plan file
    cps = run_checkpoints(plan)
    committed = commit_task.committed_tasks(sd / "progress.md")
    running = running_tasks(sd)
    held = [t.id for t in tasks if t.id in running]  # plan order
    every: str | None = None
    per: dict[str, str] = {}  # --task: the task for every finding, and file -> task
    claims: dict[str, list[str]] = {}  # task id -> entries its ledger rulings claim
    for entry, tid in commit_task.also_owned(sd / "progress.md").items():
        claims.setdefault(tid, []).append(entry)
    def target(path: str, labels: Sequence[str] = ()) -> str:  # a task id, or "C" for the coordinator
        if path in per:
            return per[path]
        if every:
            return str(every)
        owners = [t for t in tasks if nt.owns_match(path, t.owns)]  # plan owners first, then ledger claimers
        owners += [t for t in tasks if t not in owners and nt.owns_match(path, claims.get(t.id, []))]
        if owners:
            free = [t for t in owners if t.id not in running]
            return free[0].id if free else "C"
        src = [t for t in tasks if t.id not in running and any(t in source_tasks(lb, tasks) for lb in labels)]  # sources of every report on the file
        if len(src) == 1:
            return src[0].id
        if src:
            near = closest_task(path, src, committed, running)
            if near:
                return near.id
        near = closest_task(path, tasks, committed, running)
        if near:
            return near.id
        if not committed:
            free = [t for t in tasks if t.id not in running]
            if free:
                return free[-1].id
        return "C"
    groups = {t.id: [] for t in tasks}
    groups["C"] = []
    rows = fc.load(sd)
    rnd = fc.next_round(rows)
    found, said, bad = _screen(collect(reports, root), root, rows)
    gaps = [f for f in found if f.get("gap")]  # no brief, a plan-gap ledger row (#1522)
    found = [f for f in found if not f.get("gap")]
    for v in task or []:
        m = ALSO_RE.match(v)
        if m:
            tid, fl = m.group(1), rel(m.group(2), root)
        elif TASK_ID.match(v):
            tid, fl = v, None
        else:
            raise TaskError(f"--task {v}: write Tn or Tn=FILE")
        if free_run:
            raise TaskError(f"--task {v}: this run has no plan, so no task brief")
        if tid not in groups:
            raise TaskError(f"--task {v}: no such task in the plan ({', '.join(t.id for t in tasks)})")
        if tid in running:
            raise TaskError(f"--task {v}: {tid} is in progress; route after its commit")
        if fl is None:
            if every not in (None, tid):
                raise TaskError(f"--task {v}: every finding already goes to {every}")
            every = tid
        else:
            if per.get(fl, tid) != tid:
                raise TaskError(f"--task {v}: {fl} already goes to {per[fl]}")
            per[fl] = tid
    for fl in per if found else []:
        if all(f["file"] != fl for f in [*found, *gaps]):  # a held gap is a finding of the call too
            raise TaskError(f"--task {per[fl]}={fl}: no finding of this call is in {fl}")
    labels: dict[str, list[str]] = {}  # file -> report labels of all its findings, srcs included
    for f in found:
        ls = labels.setdefault(f["file"], [])
        ls += [lb for lb in [f.get("label", ""), *(str(x).rpartition("@")[0] for x in f.get("srcs") or [])] if lb and lb not in ls]
    dest = {fl: target(fl, ls) for fl, ls in labels.items()}  # one task per file
    for f in found:
        groups[dest[f["file"]]].append(f)
    import fleet_io  # lazy: it imports herdr_client
    sroot = superlite_root or Path(__file__).resolve().parents[3]
    briefed = [t.id for t in tasks if groups[t.id]]  # task briefs this call writes, plan order
    names = ", ".join(briefed) or "none"
    extras = {}  # task id -> extra files
    for v in (also or []) if any(groups.values()) else []:
        m = ALSO_RE.match(v)
        if free_run:  # every finding is the coordinator's, so every plain file joins its brief
            if m:
                raise AlsoError(f"--also {v}: this run has no plan, so no task brief; pass --also FILE")
            tid, ef = "C", rel(v, root)
        elif m:
            tid, ef = m.group(1), rel(m.group(2), root)
            if tid not in briefed:
                raise AlsoError(f"--also {v}: {tid} gets no brief in this call ({names})")
        elif len(briefed) == 1:
            tid, ef = briefed[0], rel(v, root)
        else:
            raise AlsoError(f"--also {v} needs one task brief; this call writes {len(briefed)} ({names}): pass --also Tn={v}")
        if ef not in extras.setdefault(tid, []):
            extras[tid].append(ef)
    standing, rules = standing_note(sd), worker_rules(sd)
    note = [*standing, *([""] if standing and rules else []), *rules]  # the block every brief copies
    try:  # a corrections error leaves the briefs without the section
        corr = corrections.section(root)
    except Exception:
        corr = None
    lines: list[str] = []
    ledger = []
    for t in [*tasks, None]:
        tid = t.id if t else "C"
        items = sorted(groups[tid], key=lambda f: (f["file"], f["line"]))
        if not items:
            continue
        n = last_n(sd, tid)
        for i, f in enumerate([f for f in items if not f.get("id")], n + 1):
            f["id"] = f"F-{tid}-{i}"
        tier = max(f["tier"] for f in items)
        brief = sd / "briefs" / f"fix-{items[0]['id']}.md"
        brief.parent.mkdir(parents=True, exist_ok=True)
        ex = extras.get(tid, [])
        found = [f["file"] for f in items]
        wt = fleet_io.worktree_sl(root, sroot, [*(t.owns if t else []), *found, *ex])
        text = (brief_text(sl_path, plan, t, items, tier, note, wt, ex, cps, plan_file, root.resolve(), corr, [f['file'] for f in items if f['file'] in per or every], claims.get(t.id, [])) if t
                else coordinator_text(sl_path, plan, items, tier, held, note, wt, cps, root.resolve(), corr, ex, free_run))
        brief.write_text(with_note(text, coord_note), encoding="utf-8")
        files = ",".join(sorted({*found, *ex}))
        for f in items:
            ledger.append(_row(f, rnd, "routed") | {"repeat": f.get("repeat", ""), "quote": f.get("quote", "")})
        lines.append(f"fixer tier={TIERS[tier]} brief={brief} files={files} task={t.id if t else 'coordinator'}")
    ledger += [_row(f, rnd, "plan-gap") | {"quote": f.get("quote", "")} for f in gaps]
    ledger += [_row(f, rnd, "unverified") for f in bad]
    for row in ledger:
        try:  # the ledger is a record, not a gate
            fc.append(sd, row)
        except OSError:
            break
    for n in said:
        print(n, file=sys.stderr)
    if notes is not None:
        notes.extend(said)
    return lines


def dismiss(sd: Path, fp: str, ruling: str) -> tuple[int, str]:
    """Record finding `fp` as dismissed: a ledger row and a ruling line in progress.md."""
    ruling = one_line(ruling)
    old = next((r for r in reversed(fc.load(sd)) if r.get("fp") == fp), None)
    if not ruling:
        return 2, "error: --ruling must not be empty"
    if not old:
        return 2, f"error: unknown finding fingerprint {fp}"
    fc.append(sd, {**old, "state": "dismissed", "ruling": ruling})
    line = f"- Ruling: finding {fp} {old.get('file')}:{old.get('line')} dismissed - {ruling}\n"
    with open(Path(sd) / "progress.md", "ab+") as fh:  # incident's lock, text line (its append writes JSON)
        incident._lock(fh)
        try:
            fh.seek(0, 2)
            fh.write(line.encode("utf-8"))
            fh.flush()
            os.fsync(fh.fileno())
        finally:
            incident._unlock(fh)
    return 0, f"dismissed {fp}"


def _state(r: dict[str, Any], root: Path | None) -> str:  # a row's state; a routed finding whose quote left its file shows as fixed
    if root is None or r.get("state") != "routed" or not r.get("quote"):
        return str(r.get("state"))
    why = fc.verify(root, r)["reason"]
    return {"quote not in file": "fixed (quote gone)", "file not found": "fixed (file gone)"}.get(why, str(r.get("state")))


def rounds_text(rows: list[dict[str, Any]], root: Path | None = None) -> str:  # the ledger as markdown, one section per round, one line per fingerprint and round
    if not rows:
        return "rounds: none"
    newest = {r["fp"]: r for r in rows if r.get("fp")}  # the last ledger row of each fingerprint
    out: list[str] = []
    for rn in sorted({int(r.get("round") or 0) for r in rows}):
        out += [f"## Round {rn}", ""]
        shown: dict[object, dict[str, Any]] = {}  # fingerprint (or row index without one) -> its newest row; insertion keeps the first row's place
        for i, r in enumerate(rows):
            if int(r.get("round") or 0) == rn:
                shown[r.get("fp") or i] = r
        for r in shown.values():
            line = f"- {r.get('id') or '-'} {r.get('file')}:{r.get('line')} - {r.get('problem')} (tier {r.get('tier')}) fp {r.get('fp')}: {_state(r, root)}"
            last = newest.get(r.get("fp"), r)
            if last.get("state") == "dismissed" and rn < int(last.get("round") or 0):
                line += f" (dismissed in round {int(last.get('round') or 0)})"
            out.append(line)
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def send_lines(lines: list[str], sl_path: str, plan: str, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run) -> int:  # spawns; start one fixer worker per `fixer tier= brief=` line, first non-zero exit code (a timeout is 3)
    code = 0
    for line in lines:
        tier = re.search(r"\btier=(\S+)", line)
        brief = re.search(r"\bbrief=(\S+)", line)
        if not tier or not brief:
            print(f"error: cannot send: {line}", file=sys.stderr)
            code = code or 2
            continue
        label = Path(brief.group(1)).stem.removeprefix("fix-")
        argv = [sl_path, "fleet", "spawn", "--role", "fixer", "--tier", tier.group(1), "--brief", brief.group(1), "--label", label, "--plan", plan]
        try:
            cp = run(argv, capture_output=True, text=True, timeout=600)
            rc, out, err = cp.returncode, cp.stdout or "", cp.stderr or ""
        except subprocess.TimeoutExpired:
            rc, out, err = 3, "", f"error: fleet spawn timed out for {label}\n"
        print(out, end="" if out.endswith("\n") or not out else "\n")
        if err:
            print(err, end="" if err.endswith("\n") else "\n", file=sys.stderr)
        code = code or rc
    return code


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10))[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("route", help="write one fixer brief per owning task and print the fixer lines")
    r.add_argument("--plan", required=True)
    r.add_argument("--also", action="append", default=[], metavar="[Tn=]FILE", help="an extra file the fix may edit (repeatable)")
    r.add_argument("--task", action="append", default=[], metavar="Tn[=FILE]", help="route every finding (or those in FILE) to task Tn (repeatable)")
    r.add_argument("--note", metavar="FILE", help="path to a notes file appended as ## Coordinator notes to every fix brief; inline text is not accepted")
    r.add_argument("--send", action="store_true", help="start one fixer worker per brief (fleet on only)")
    r.add_argument("reports", nargs="+", metavar="REPORT.json")
    d = sub.add_parser("dismiss", help="record a finding fingerprint as no defect or as a deferred fix")
    d.add_argument("fp")
    d.add_argument("--ruling", required=True)
    d.add_argument("--plan", required=True)
    q = sub.add_parser("rounds", help="print the findings ledger as markdown")
    q.add_argument("--plan", required=True)
    q.add_argument("--out")
    a = ap.parse_args(argv)
    if a.cmd == "dismiss":
        try:
            code, msg = dismiss(state.resolve(a.plan), a.fp, a.ruling)
        except (OSError, pt.PlanError) as exc:
            code, msg = 2, f"error: {exc}"
        print(msg, file=sys.stderr if code else sys.stdout)
        return code
    if a.cmd == "rounds":
        sd = state.resolve(a.plan)
        text = rounds_text(fc.load(sd), Path(state.project(sd)))
        if a.out:
            Path(a.out).write_text(text, encoding="utf-8")
        print(text, end="" if text.endswith("\n") else "\n")
        return 0
    sl_path = str(Path(__file__).resolve().parent / "sl")
    if a.send and not fs.is_on(state.resolve(a.plan)):
        print("error: --send needs the fleet on (sl fleet on --plan PLAN); without the fleet start each brief with the Agent tool", file=sys.stderr)
        return 2
    note = None
    if a.note is not None:  # before any brief
        if not Path(a.note).is_file():
            print(f"error: note not found: {Path(a.note).resolve()}; --note takes the path of a notes file, not inline text: write the notes to a file (for example under .superlite/briefs/) and pass its path", file=sys.stderr)
            return 2
        try:
            note = Path(a.note).read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            print(f"error: cannot read note {Path(a.note).resolve()}: {exc}", file=sys.stderr)
            return 2  # before any brief
        import fleet  # lazy: fleet imports this module
        import fleet_io  # lazy: it imports herdr_client
        sd = state.resolve(a.plan)
        bad = fleet_io.brief_outside(note, state.project(sd), sd)
        if bad:
            print(fleet.outside_error("note", Path(a.note).resolve(), bad, sd), file=sys.stderr)
            return 2
    try:
        said = []
        lines = route(state.resolve(a.plan), Path(a.plan), a.reports, sl_path, also=a.also, notes=said, coord_note=note, task=a.task)
    except ReportError as exc:
        print(f"error: cannot read report {exc}", file=sys.stderr)
        return 2
    except (AlsoError, TaskError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except pt.PlanError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    u, dm = sum(n.startswith("UNVERIFIED") for n in said), sum(n.startswith("DISMISSED") for n in said)
    g = sum(n.startswith("PLAN GAP") for n in said)
    gap = f", {g} plan gap{'s' if g > 1 else ''}" if g else ""
    none = f"findings: none routed ({u} unverified, {dm} dismissed{gap})" if said else "findings: none"
    print("\n".join(lines) if lines else none)
    return send_lines(lines, sl_path, a.plan) if a.send else 0


if __name__ == "__main__":
    sys.exit(main())
