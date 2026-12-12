#!/usr/bin/env python3
"""Fleet worker I/O: build the task message, send it to a Herdr pane, wait for the report.

    fleet_io.py send WID Tn [Tm ...] [--plan P]     (also as `sl fleet send`)
    fleet_io.py send WID --brief FILE [--label L] [--full] [--plan P]
    fleet_io.py send WID --text TEXT [--plan P]    (task ids, --brief and --text are exclusive: two of them exit 2)
    fleet_io.py keys WID KEY [KEY ...]
    fleet_io.py wait [--timeout MS] [--any | --wave] [--tests PATH ...] [--pid N ...] [--plan P ...] [--task-ids] [WID ...]
    fleet_io.py stopped WID --sd DIR [--t MS] [--bg]  (the worker stop hook: relabel the pane)

A batch's task message has one Verify Tn line per member, each with its own --task, and a Batch line: one run per task (#556).
`task_message` adds the `Also edit:` line (task.also_line) and keeps those files out of `Do not touch`; the `Batch:` line asks for per-task red runs.
`report_contract` gives a batch implementer (task label with a comma) fleet_report.WORK_BATCH, and `_ask` uses `report_contract`; `red_gap` reads a report's `reds[tid]` before `red`.
`inline_red_gaps` lists an inline run's missing red runs: fixer FIXED lines without a proven `- red:` and changed test files with no open test-failure incident since the base time (#1793); `red_gap` stays implementer-only.

`wait` honours `--timeout` as ms, a bare number under 1000 read as seconds, a bare 1000 to 59999 refused as ambiguous #1314 (`540s`, `9m`, `1500ms` work); it returns each
report once (`claim`): a worker another wait collected prints `Wn T3 already collected: <json>`; `BUSY`/`TIMEOUT` end with
`(reported: Wk <json>)` naming this call's finishers. `--timeout 0` waits without a limit (run it as a background command).
Several --plan runs (#1251): one call waits on each run's busy workers; each line a run prints starts "<run folder>: ", BUSY and TIMEOUT name <run folder>:Wn; worker ids need one --plan.
After a TIMEOUT line, one `lead Wn <worktree>: ...` line (lead_view.lead_progress) per lead still pending (#1220); that line is compact and `--task-ids` prints every id (#1453).
`--wave` returns once every pending worker and `--tests PATH` run (a background `run_tests` summary) finished, or right after the first failure (a status outside DONE, DONE_WITH_CONCERNS, APPROVED, GREEN, findings, a partial APPROVED, a RED or DIED run); `--any` and `--wave` exclude each other.
`--pid N` (repeatable, POSIX) also waits until process N is gone and prints one `pid N exited` line; its exit code is unknown, since `fleet wait` is not its parent (EXITED lets a wave go on); a pid shows as `pid:N` in BUSY and TIMEOUT (#1385).
A `--tests PATH` record run (`run_tests --task Tn --record`) is GREEN when it copied or removed a file, whatever its counts or error, and prints the reference lines of `run_tests --wait`; a RED run names its snapshot images (#1197, #1203).

`send`/`keys` to a stopped or dead worker exit 2 naming a fresh `sl fleet spawn`; an `agent_not_found` reply marks the worker dead; `send --brief` remembers the brief
for the respawn. `wait` ends a busy worker whose agent herdr no longer lists (probed every 10 s) as `Wn Tn DEAD (its agent is gone; no report)`.
`send --brief` refuses, before any prompt, a brief its worker cannot read in full: a brief file outside the project, the run folder and the plugin skills folder, or one naming such a path (fleet.outside_paths on the file, which already holds the plan's Global constraints); and a brief naming the worker's own report file (#1094, #1107); a lead is not checked (#1024). Quoted text (fences, the standing-note block, a finding's quote) and paths missing on this machine are text; research may name a path the lead brief's research line lists (#1089).

`wait` prints one line per finished worker (`W1 T3 DONE findings=0 <report json>`; a layer worker: `W3 layer-headless
GREEN exit=0 <log>` plus its last log line), `BLOCKED-UI` plus the screen for a blocked one, and `TIMEOUT W2 ...` for the
rest. A stop record ends the wait in any Herdr state when it holds a status; one without a status on a done or idle
pane is UNKNOWN plus the last pane lines. A stop record whose transcript reads empty, or without the status its cut `last` line holds, is re-read for READ_MS (10 s), then reported UNKNOWN (transcript unread); the cut line is never the report. Its exit code is always 0. A report is written as `<id>.md` (the text) and `<id>.json` (`fleet_report.parse`);
a one-turn worker (fixer, reviewer, research, layer) is stopped once its status is final.
A turn that ends without a status (stop record, or a done/idle screen) is asked once per send for its report (`W1 T3 ASKED`, `asked` in fleet.json); the next miss is UNKNOWN; a stop whose last line is a sign-in error (`fleet_remote_account.signed_out_stop`) is BLOCKED-UI with the signed-out suffix and marks a local worker's account, never asked (#1108). Leads are never asked.
A report with concerns adds ` concerns=N` to the wait line; a report with `Not run:` lines adds ` not_run=N` (a DONE becomes DONE_WITH_CONCERNS, an APPROVED partial; research and writer reports are exempt). A research DONE_WITH_CONCERNS without concerns gets a second line, `<wid> <label> DONE_WITH_CONCERNS without concerns: read <report .md>`. A local research or writer report with status DONE or DONE_WITH_CONCERNS whose declared `Output:` file (recorded on `send_brief` as `declared_output`; legacy records without it are skipped) is missing or escapes its allowed roots adds `missing_output` to the saved report json and wait result dict, appends ` missing_output=<path>` to the wait stdout line, and prints a plain-text warning on stderr naming the saved report once (#2002). `send WID --brief FILE --full` asks a final-reviewer worker for a full review (exit 2 for another role or without --brief).
`send --brief` resends the brief once when Herdr reports agent_prompt_stalled; a second stall is the error.
`send`, `send --brief` and `send --text` resend once after a stall, and after a slow Herdr reply ("timed out waiting for app response") unless the worker already shows `working`.
A lead's stop records written by its own child sessions (a transcript outside the lead's worktree project folder) never count as the lead's stop.
`send --text` to a lead whose newest own stop said only READY resends its own brief (the record's `brief`, else `<lead_sd>/briefs/lead.md`) instead of the text; every text ends with the worker's report contract (`report_contract`: a lead whose brief holds the plan-phase End line gets `fleet_report.PLANNED`) (#732).
A review brief has a `Red runs (task reports):` section for each task none of whose implementer reports (`fleet/reports/*.json`, also a red an overwriting follow-up kept as `reds_before`) shows a red run (`red_gap`, #1379), so its reviewer proves each new test can fail (#606).
A review brief has a `Plan contract outside Tn's Produces` section: the other plan lines (table rows, later tasks' lines) that name the task's types (`contract_mentions`), for the reviewer to hold the build against (#606).
`review_hints` adds the hint `no red run` to a committed task whose report has a red-run gap.
A worker's report lands in the run that spawned it (the `state_dir` of its record, else the run its launch env names, #1444), not the run that waits on it (#986); a run folder that is gone keeps the report in the waiting run.
A stop record with `bg: true` (the turn ended while the worker's own background work runs) is held, printed once per wait as `Wn T3 IDLE-BG` (naming the background command when found), until a newer stop record arrives or, for a json-valid report, BG_MS (5 min) passed (#1366); `backlog wait` releases a lead's such stop by the same rule (#1409); a blocked pane, a sign-in error and a dead agent are still reported (#1180).
A lead whose background stop comes with a `question.json` written after the send is not held: it is NEEDS_DECISION at once, `status_reported` holding what its text said (#1180).
`stopped --bg` labels the pane `idle with background work` (#1180).
A lead whose report is UNKNOWN while its `question.json` was written after the send is NEEDS_DECISION, with `status_reported` UNKNOWN in the report json (#1180).
A done or idle worker is read from its transcript first, before the screen, when the newest turn there began after the send and holds a status (local workers only, #1180, #1366; without a stop record the transcript of its recorded session, #1444); a screen line ends ` (screen) (<why>)`; a screen report that fills SCREEN_LINES starts with CUT_NOTE.
"""
from __future__ import annotations
from superlite.core.harness import SCRIPTS

import argparse
import contextlib
import importlib
import io as _io
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence
    from types import ModuleType

from superlite.core import accounts  # noqa: E402
from superlite.fleet import remote_account as fleet_remote_account  # noqa: E402
from superlite.fleet import report as fleet_report  # noqa: E402
from superlite.fleet import state as fs  # noqa: E402
from superlite.backends import herdr as hc  # noqa: E402
from superlite.metrics import usage as mx  # noqa: E402
from superlite.plan import next_tasks as nt  # noqa: E402
from superlite.workflow import plan_tools as pt  # noqa: E402
from superlite.orchestrator import pool  # noqa: E402
from superlite.plan import review_gap  # noqa: E402
from superlite.core import state  # noqa: E402
from superlite.testing import testcmd  # noqa: E402
from superlite.fleet import worker_backend as wb  # noqa: E402
from superlite.fleet import adapters  # noqa: E402,F401 | registers the herdr and T3 backends in worker_backend
from superlite.fleet import panes  # noqa: E402
from superlite.fleet import wire  # noqa: E402
from superlite.fleet import layer as fleet_layer  # noqa: E402
from superlite.fleet.labels import output_line  # noqa: E402
from superlite.core.jsonfile import read_json, read_jsonl as _records, read_object, write_atomic  # noqa: E402 | a transcript's records; a report file is written whole
from superlite.core.stores.fleet import own_stop, project_dir  # noqa: E402,F401 | moved there (W2.0); flat callers keep these names
from superlite.workflow.hints import _FAIL_COUNT, _FIXED, _hint_state, _inline_proven, _inline_resolve, _norm_path, _own_red, _SUMMARY4, inline_red_gaps, _paths, _proven, _red_names_failure, _shared_files, _test_file, FAIL_COUNT, FAIL_WORD, held_hints, hint_lines, LEDGER_COMMIT, ledger_commits, open_incidents, red_gap, review_hints, review_reasons, RISK, selective_reviews, share_group  # noqa: E402,F401 | moved there (W2.0); flat callers keep these names
from superlite.workflow.briefs import brief_outside, local_path, outside_error, TOOL_DIRS, WORKTREE_REST, worktree_sl  # noqa: E402,F401 | moved there (W2.0); flat callers keep these names
from superlite.fleet.wire import SLOW_MSG, STALLED, STATUS_LINE, SETTLE_MS, DELIVERY_MS, TOOK_MS, now_ms, sleep, DEST_RE, named_destinations, RUN_ITEM, PATH_ITEM, steps_runs, claimed_files, CLAIMED_NOTE, task_message, _stops, stop_dir, latest_stop, machine_of, _on, pane_title, pane_label, waiting_bg, _prompt, _timed_out, delivery, _say_delivery, _deliver, _busy, took_brief, run_of  # noqa: E402,F401 | moved there (W3-B); flat callers keep these names

FINAL = ("DONE", "DONE_WITH_CONCERNS", "BLOCKED", "APPROVED", "CHANGES_REQUESTED")  # a one-turn worker with one of these is stopped
PROBE_MS = 10000  # an unlisted busy worker is probed for existence at most this often
NOTE_MS = 3000  # a stop record that ended a task-notification turn is held this long before it counts as the answer (#1165)
BG_MS = 300000  # a complete report held as IDLE-BG is collected this long after its bg stop record (#1366)
SCREEN_LINES = 80  # pane lines a done or idle worker's screen report reads; a screen that fills them may have lost its start
CUT_NOTE = f"cut: screen capture, start may be missing (last {SCREEN_LINES} pane lines; the transcript held no report)"
READ_MS = 10000  # a transcript that lags its stop record is re-read this long before the report is UNKNOWN
ASK = ("Your last turn ended without your report. If your work is not done, finish it first: run any wait in the foreground and do not end your turn to wait. "
       "Then end your reply with your report.")
HERE = SCRIPTS
RESUME_CMD = "sl fleet resume"  # the spelling every resume hint prints; fleet_resume.CMD is this


TIMEOUT_RE = re.compile(r"^(\d+)(ms|s|m)?$")  # a --timeout value: digits and an optional unit


VANISH_MS = 30000  # ms a remote worker's name stays missing from its reachable machine before placement skips the machine (#1292)


def parse_timeout(v: str | int) -> int:  # ms of a --timeout value: "540000", "1500ms", "580s", "9m"; a bare 1..999 is seconds; a bare 1000..59999 is refused as ambiguous (#1314); ValueError otherwise
    m = TIMEOUT_RE.match(str(v).strip())
    if not m:
        raise ValueError(f"--timeout {v} is no time (use ms, or 580s, 9m)")
    n, unit = int(m.group(1)), m.group(2)
    if unit is None and 1000 <= n < 60000:  # 1800 meant 1.8 s to the old reading: the caller writes 1800s or 1800000 (#1314)
        raise ValueError(f"--timeout {v} is ambiguous (a bare 1000 to 59999 is refused): write {v}s for {v} seconds or {int(v) * 1000} for the same in ms (#1314)")
    if unit == "m":
        return n * 60000
    if unit == "s" or (unit is None and 0 < n < 1000):
        return n * 1000
    return n


def claim(sd: str | Path, wid: str, sent: float | str) -> bool:  # True once per send: a busy worker whose SENT matches and is not yet collected is marked collected
    with fs.locked(sd):
        data = fs.load(sd)
        w = data["workers"].get(wid)
        if not w or w.get("state") not in ("busy", "blocked", "stopping") or int(w.get("sent") or 0) != int(sent) or int(w.get("collected") or 0) == int(sent):
            return False
        w["collected"] = int(sent)
        fs.save(sd, data)
        return True


DOCS = (".md", ".markdown", ".mdx", ".rst", ".txt", ".adoc")  # files that are no code


def _sections(pl: pt.Plan) -> list[tuple[str, list[str]]]:  # [(package name, [task ids])] of the plan's unfenced `## ` headings
    heads = [(i, re.sub(r"\s*\([^()]*\)\s*$", "", re.sub(r"(?i)^package:\s*", "", ln[3:].strip())).strip())
             for i, ln in enumerate(pl.lines) if not pl.fenced[i] and re.match(r"^## (?!#)", ln)]
    out: list[tuple[str, list[str]]] = [(name, []) for _, name in heads]
    for t in pl.tasks:
        above = [k for k, (i, _) in enumerate(heads) if i <= t.line]
        if above:
            out[above[-1]][1].append(t.id)
    return out


def _pkg_key(name: object) -> str:
    return re.sub(r"\s*\([^()]*\)\s*$", "", str(name).strip()).strip().lower()


def package_tasks(plan: str | Path, name: str) -> list[str]:  # the task ids of the plan section NAME, in plan order
    want = _pkg_key(name)
    return [t for sec, ids in _sections(pt.Plan.load(str(plan))) if _pkg_key(sec) == want for t in ids]


def package_names(plan: str | Path) -> list[str]:  # the section names of the plan that hold tasks, heading case kept
    return [sec for sec, ids in _sections(pt.Plan.load(str(plan))) if ids]


def _hotspots(sd: str | Path, files: list[str]) -> str:  # the stdout of `incident hotspots` for FILES, or why it failed
    from superlite.orchestrator import incident  # lazy: only a review brief needs it
    buf = _io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            incident.main(["hotspots", "--files", ",".join(files), "--log", str(Path(sd) / "incidents.jsonl")])
    except (Exception, SystemExit) as e:
        return f"(hotspots failed: {e})"
    return buf.getvalue().strip() or "(none)"


RED_PROOF = ("Prove each new test of these tasks can fail: take out or break the code it tests, run the test red through run_tests, "
             "put the code back, and list each red run's summary line under tests; a test that stays green is a finding.")
CONTRACT_LIMIT = 12  # plan lines a review brief lists per task; the rest are counted
NAME_SKIP = frozenset({"None", "True", "False", "Self", "Any"})


def _type_names(task: pt.Task) -> list[str]:  # the type names TASK defines: the classes of its Produces and the stems of its non-test owned files
    names = []
    for item in task.produces:
        sig = pt.parse_signature(item)
        if sig and sig.get("cls"):
            names.append(sig["cls"])
        elif not sig:
            head = re.match(r"\s*`?([A-Za-z_][\w.]*)", item)
            names += [seg for seg in head.group(1).split(".") if seg[:1].isupper()] if head else []
    for o in task.owns:
        stem = Path(str(o)).stem
        if re.fullmatch(r"[A-Z][A-Za-z0-9]+", stem) and not testcmd.is_test_path(str(o)):
            names.append(stem)
    return [n for n in dict.fromkeys(names) if len(n) >= 3 and n not in NAME_SKIP]


def contract_mentions(pl: pt.Plan, tid: str, limit: int = 12) -> tuple[list[str], list[tuple[int, str, str]], int]:  # (type names of TID, [(plan line, "table" | task id, text)] up to LIMIT, all mentions) outside TID's own block
    task = pl.by_id[tid]
    names = _type_names(task)
    if not names:
        return [], [], 0
    pat = re.compile(r"(?<![\w])(?:" + "|".join(re.escape(n) for n in names) + r")(?![\w])")
    own = range(task.line, task.line + task.text.count("\n") + 1)
    skip = set()  # lines of mermaid blocks
    for blk in pl.mermaid_blocks():
        skip.update(range(blk.start, blk.end + 1))
    owner = {}  # line index -> task id
    for t in pl.tasks:
        for i in range(t.line, t.line + t.text.count("\n") + 1):
            owner[i] = t.id
    found = []
    for i, ln in enumerate(pl.lines):
        if i in skip or i in own or re.match(r"#{1,4}\s", ln) or not pat.search(ln):
            continue
        s = ln.strip()
        who = owner.get(i) or ("table" if s.startswith("|") else None)
        if who:
            found.append((i + 1, who, s[:240]))
    return names, found[:limit], len(found)


def review_brief(sd: str | Path, plan: str | Path, tasks: list[str], sl_path: str | Path, superlite_root: str | Path, package: str | None = None) -> str:  # the package-reviewer's brief
    sd = Path(sd)
    plan_p = Path(plan).resolve()
    pl = pt.Plan.load(str(plan_p))
    root = state.project(sd)
    commits = ledger_commits(sd / "progress.md")
    files = list(dict.fromkeys(o for t in tasks for o in pl.by_id[t].owns))
    ids = ", ".join(tasks)
    if package:
        why = f"Why: every committed task of package {package}"
    else:
        selective = selective_reviews(sd)
        incidents = open_incidents(sd) if selective else []
        why = "Why: " + "; ".join(f"{t}: {'; '.join(review_reasons(plan_p, t, incidents, selective)) or 'asked for'}" for t in tasks)
    lines = [f"# Review: {ids}" + (f" (package {package})" if package else ""), "", f"SUPERLITE={superlite_root}", f"PLAN={plan_p}", f"Root: {root}",
             f"sl (type it literally in every command): {sl_path}"]
    wt = worktree_sl(root, superlite_root, files)
    if wt:
        lines += [f"Worktree sl (live checks of the tools these tasks add or change: {', '.join(wt[1])}; type it literally): {wt[0]}",
                  WORKTREE_REST]
    lines += [why, "", "Commits:"]
    for t in tasks:
        lines += [f"- {c}" for c in commits.get(t, [])]
    if not any(commits.get(t) for t in tasks):
        lines.append("- (no commit line in progress.md)")
    lines += ["Diffs: `git show <sha>` for each commit above, in Root."]
    lines += [f"Spec slice: `{sl_path} task {t} --plan {plan_p}`" for t in tasks]
    lines += [f"Files in scope: {', '.join(files)}", "",
              f"Incident hotspots (`{sl_path} incident hotspots --files <the files in scope, comma-joined>`):", _hotspots(sd, files), ""]
    for t in tasks:
        names, rows, total = contract_mentions(pl, t, CONTRACT_LIMIT)
        if total:
            lines.append(f"Plan contract outside {t}'s Produces (other plan lines that name {', '.join(names)}; "
                         "the build must fit each line, a mismatch is a finding):")
            lines += [f"- plan:{n} ({who}): {text}" for n, who, text in rows]
            if total > len(rows):
                lines.append(f"- ({total - len(rows)} more: grep the plan for {', '.join(names)})")
            lines.append("")
    gaps = [(t, red_gap(sd, t, pl.by_id[t].owns)) for t in tasks]
    gaps = [(t, g) for t, g in gaps if g]
    if gaps:
        lines += ["Red runs (task reports):"] + [f"- {t}: {g}" for t, g in gaps] + [RED_PROOF, ""]
    adapter = sd / "probes" / "adapter.py"
    lines.append(f"Probe adapter: {adapter if adapter.is_file() else 'none'}")
    try:  # fail open: a corrections error leaves the brief as it was
        from superlite.orchestrator import corrections  # lazy
        sec = corrections.section(root)
    except Exception:
        sec = None
    if sec:
        lines += ["", sec]
    return "\n".join(lines) + "\n"


def _blocks_text(e: dict[str, Any]) -> str | None:  # the text blocks of a message joined; None for a message with a tool_result
    content = (e.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    blocks = [b for b in content or [] if isinstance(b, dict)]
    if any(b.get("type") == "tool_result" for b in blocks):
        return None
    joined: str = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    return joined


def _starts_turn(e: dict[str, Any]) -> bool:  # a message from the task sender: not a tool result, hook feedback, meta or task-notification message
    if e.get("type") != "user" or e.get("isMeta") or e.get("isCompactSummary"):  # a compaction summary is no sender turn
        return False
    origin = e.get("origin")
    if isinstance(origin, dict) and origin.get("kind") not in (None, "human"):
        return False
    text = _blocks_text(e)
    if not (text and text.strip()):
        return False
    head = text.lstrip()
    return not head.startswith(("Stop hook feedback", "<task-notification>"))


def _is_note(e: dict[str, Any]) -> bool:  # a task-notification message: a user record, not meta, no tool_result
    if e.get("type") != "user" or e.get("isMeta"):
        return False
    text = _blocks_text(e)
    if text is None:
        return False
    origin = e.get("origin")
    note: bool = (isinstance(origin, dict) and origin.get("kind") == "task-notification") or text.lstrip().startswith("<task-notification>")
    return note


def stop_turn(transcript: str | Path, t_ms: int) -> str:  # "after": a sender turn began after the stop; "note": it ended a task-notification turn; else "answer" (#1165)
    recs = _records(transcript)
    t = (t_ms + 999 if t_ms % 1000 == 0 else t_ms) / 1000  # a whole-second t is the date +%s000 fallback: it may lie 999 ms early
    stamped = [(e, mx._ts(e)) for e in recs]
    last = next((ts for e, ts in reversed(stamped) if _starts_turn(e)), None)  # the newest sender turn
    if last is not None and last > t:
        return "after"
    for e, ts in reversed(stamped):  # the newest opener at or before the stop
        if ts is not None and ts <= t and (_is_note(e) or _starts_turn(e)):
            return "note" if _is_note(e) else "answer"
    return "answer"


def _has_status(text: str) -> bool:
    return bool(mx.STATUS.search(text) or mx.LEAD.search(text.lstrip().split("\n", 1)[0]))


def _rank(text: str) -> int:  # json-valid report 3, a status with a parsed field 2, a status 1, else 0
    rep = fleet_report.parse(text)
    if rep.get("valid"):
        return 3
    if not _has_status(text):
        return 0
    return 2 if any(rep.get(k) for k in ("files", "tests", "summary", "findings", "concerns")) else 1


def report_text(transcript: str | Path) -> str:  # the best text of the latest sender turn (newest of the best rank), else its last text
    recs = _records(transcript)
    start = max((i for i, e in enumerate(recs) if _starts_turn(e)), default=0)
    texts = [t for e in recs[start:] if e.get("type") == "assistant" for t in [_blocks_text(e)] if t and t.strip()]
    return max(reversed(texts), key=_rank) if texts else ""  # first maximum = the newest


def session_transcript(w: dict[str, Any]) -> Path | None:  # the transcript of a local worker's recorded Claude session, None when it is not on this machine (#1444)
    launch = w.get("launch") or {}
    sid, cwd = w.get("session"), launch.get("cwd") or w.get("worktree")
    if w.get("machine") or not sid or not cwd:
        return None
    cfg = (launch.get("env") or {}).get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"  # unset at launch = the default account, never this process's (fleet.worker_env)
    root = Path(cfg).expanduser() / "projects"
    for p in (str(cwd), str(Path(cwd).resolve())):
        d = project_dir(p)
        folders = [root / d]
        if len(d) > 200 and root.is_dir():  # Claude Code cuts a long folder name and adds a suffix
            folders += sorted(x for x in root.iterdir() if x.name.startswith(d[:200]))
        for folder in folders:
            path = folder / f"{sid}.jsonl"
            if path.is_file():
                return path
    return None


def ready_k(transcript: str | Path) -> float | None:  # context in thousands after the first turn (READY), from the records before the second turn
    recs = _records(transcript)
    if not recs:
        return None
    starts = [i for i, e in enumerate(recs) if _starts_turn(e)]
    cut = recs[:starts[1]] if len(starts) > 1 else recs
    with tempfile.TemporaryDirectory() as td:
        tp = Path(td) / "ready.jsonl"
        tp.write_text("".join(json.dumps(e) + "\n" for e in cut), encoding="utf-8")
        k: float | None = pool.context_k(tp)  # the token formula stays in pool.py
        return k


def baseline_k(sd: str | Path, wid: str) -> float | None:  # context after READY, cached in fleet.json; None is never cached
    sd = Path(sd)
    cached = fs.load(sd)["workers"].get(wid, {}).get("baseline_k")
    if isinstance(cached, (int, float)):
        return cached
    last = wire.latest_stop(sd, wid, 0)  # every stop of one worker shares its session transcript; ready_k cuts it at the second turn
    k = ready_k(last["transcript"]) if last and last.get("transcript") else None
    if k is None:
        return None
    with fs.locked(sd):
        data = fs.load(sd)
        if wid in data["workers"]:
            data["workers"][wid]["baseline_k"] = k
            fs.save(sd, data)
    return k


def _remote() -> ModuleType:  # the remote worker module, loaded on demand (it imports this one)
    return importlib.import_module("superlite.fleet.remote_worker")


def bg_released(rec: dict[str, Any], st: str | None, now: float) -> bool:  # True when a held bg stop is the answer: BG_MS old, a json-valid report, pane not working; fleet wait and backlog wait (#1366, #1409)
    tr = rec.get("transcript") if wire.waiting_bg(rec) else None
    return bool(tr) and st != "working" and now - int(rec["t"]) >= BG_MS and _rank(report_text(tr)) == 3


def stopped(sd: str | Path, wid: str, t_ms: int, bg: bool = False) -> bool:  # the stop hook: label the pane reported (BG: idle with background work) unless the worker was sent new work after the stop
    sd = fs.home(sd)  # a worker started before a move labels its pane in the fleet's new folder
    w = fs.load(Path(sd))["workers"].get(wid)
    if w is None or int(w.get("sent") or 0) > t_ms:
        return False
    label = w.get("task") or w.get("last_task") or wid
    status = "idle with background work" if bg else "reported, waiting for coordinator"
    return wire.pane_label(sd, wid, wire.pane_title(sd, wid, label, status), 3000)


def _stopping_text(sd: str | Path, wid: str) -> str:
    return f"{wid} is stopping: its t3-stop interrupt is pending; send nothing until sl fleet status --plan {sd} shows it stopped"


def stopping_refusal(sd: str | Path, wid: str) -> str | None:  # the refusal text for a send to a `stopping` worker, else None (an unknown worker too)
    w = fs.load(Path(sd))["workers"].get(wid)
    return _stopping_text(sd, wid) if w is not None and w.get("state") == "stopping" else None


def claim_send(sd: str | Path, wid: str, label: str, t: int) -> str | None:  # record LABEL as being sent to WID at T, or the refusal text while an earlier send of it has no report; KeyError for an unknown worker (#1293)
    with fs.locked(sd):  # the check and the write are one step
        data = fs.load(sd)
        w = data["workers"][wid]
        if w.get("state") == "stopping":  # a stop is pending: no send, whatever the caller read before the lock
            return _stopping_text(sd, wid)
        pending = w.get("pending") or {}
        t0 = None
        if pending.get("label") == label:
            t0 = int(pending.get("t") or 0)
        elif w.get("state") == "busy" and w.get("task") == label:
            t0 = int(w.get("sent") or 0)
        if t0 is not None:
            last = wire.latest_stop(sd, wid, t0)
            if last is None or wire.waiting_bg(last):
                return f"{wid} already has {label} queued or running (sent {max(0, t - t0) // 1000} s ago, no report yet): sl fleet wait {wid} takes its report, sl fleet stop {wid} ends it"
        w["pending"] = {"label": label, "t": t}
        fs.save(sd, data)
    return None


def _unclaim(sd: str | Path, wid: str, label: str) -> None:  # drop WID's pending send of LABEL
    with fs.locked(sd):
        data = fs.load(sd)
        w = data["workers"].get(wid) or {}
        if (w.get("pending") or {}).get("label") == label:
            del w["pending"]
            fs.save(sd, data)


@contextlib.contextmanager
def _claimed(sd: str | Path, wid: str, label: str) -> Generator[None]:  # one guarded send of LABEL: refused as a `send_pending` HerdrError; a failure drops the claim unless the delivery is unknown
    why = claim_send(sd, wid, label, wire.now_ms())
    if why:
        raise hc.HerdrError("send_pending", why)
    try:
        yield
    except Exception as e:
        if getattr(e, "delivery", None) != "unknown":
            _unclaim(sd, wid, label)
        raise


def _remote_send(sd: str | Path, wid: str, label: str, call: Callable[[], object]) -> object:  # CALL the remote module's send; its timeout is unknown unjudged (it already resent to an idle agent)
    try:
        out = call()
    except hc.HerdrError as e:
        if wire._timed_out(e):
            e.delivery = "unknown"
            wire._say_delivery(wid, label, "unknown", str(getattr(e, "message", "") or e))
        raise
    _unclaim(sd, wid, label)
    return out


def _tel(kind: str, sd: str | Path, **fields: object) -> None:  # one telemetry line; a failure, SystemExit too, never reaches the caller
    try:
        from superlite.core import telemetry  # noqa: E402 | lazy
        telemetry.emit(kind, sd=sd, **fields)  # # ty: ignore[invalid-argument-type]  # no caller passes cwd or session in fields
    except BaseException:
        pass


def _tel_dispatch(sd: str | Path, wid: str, label: str, tasks: list[str] | None = None) -> None:  # a `dispatch` line per task of a send (one for a brief)
    try:
        w = fs.load(Path(sd))["workers"].get(wid) or {}
        tids = tasks if tasks else [(re.match(r"T\d+", label or "") or [None])[0]]
        for tid in tids:
            _tel("dispatch", sd, task=tid, role=w.get("role") or "implementer", agent_type=w.get("agent"), model=w.get("model") or w.get("tier"),
                 tier=w.get("tier"), account=w.get("account"), machine=w.get("machine") or None, label=label)
    except BaseException:
        pass


def send(sd: str | Path, plan: str | Path, wid: str, tasks: list[str], sl_path: str | Path, superlite_root: str | Path) -> str:
    sd = Path(sd)
    data = fs.load(sd)
    if wid not in data["workers"]:
        raise KeyError(wid)
    w, label = data["workers"][wid], ",".join(tasks)
    with _claimed(sd, wid, label):
        if _write_remote(w):  # a remote write worker: its own module maps paths, prompts and prints the `sent` line
            _remote_send(sd, wid, label, lambda: _remote().send_task(sd, wid, plan, tasks, sl_path))
            _tel_dispatch(sd, wid, label, tasks)
            return label
        msg = wire.task_message(plan, tasks, sl_path, superlite_root, w.get("tier", "sonnet"), ledger=sd / "progress.md")
        sent = wire.now_ms()
        with wire._on(w.get("machine")):
            wb.for_worker(w, hc).send(sd, wid, w, label, msg, sent, w.get("state") == "busy")
        pt.record_sent(sd, str(plan), tasks)  # the blocks as sent, for lint --stable (#1315)
        wire._busy(sd, wid, label, sent, declared_output=None)
    wire.pane_label(sd, wid, wire.pane_title(sd, wid, label))
    print(f"{wid} {label} sent")
    _tel_dispatch(sd, wid, label, tasks)
    return label


def _write_remote(w: dict[str, Any]) -> bool:  # a worker on a saved machine that writes (implementer, fixer, package-reviewer)
    return bool(w.get("machine") and (w.get("remote") or {}).get("write"))


def send_brief(sd: str | Path, wid: str, brief: str | Path, label: str = "", full: bool = False, preface: str = "") -> object:
    """Tell worker WID to read the brief file and answer as its role's report contract says; returns the label
    (LABEL, else the brief's stem). FileNotFoundError for a missing brief, KeyError for an unknown worker,
    HerdrError `send_pending` while an earlier send of the label has no report."""
    sd = Path(sd)
    label = label or Path(brief).stem
    with _claimed(sd, wid, label):
        if wire.machine_of(sd, wid):  # a remote worker: its own module copies the brief and prompts inside on(machine)
            out = _remote_send(sd, wid, label, lambda: _remote().send_brief(sd, wid, brief, label))  # it prints the one `sent` line
            _tel_dispatch(sd, wid, out if isinstance(out, str) and out else label)
            _record_review(sd, wid, label)
            return out
        path = Path(brief).resolve()
        if not path.is_file():
            raise FileNotFoundError(str(brief))
        w = fs.load(sd)["workers"][wid]
        role = w.get("role") or "implementer"
        declared = _declared_output_for_brief(path, w, sd) if role in ("research", "writer") else None
        msg = fleet_report.brief_message(role, str(path), full) if full else fleet_report.brief_message(role, str(path))
        msg = f"{preface} {msg}" if preface else msg
        sent = wire.now_ms()
        be = wb.for_worker(w, hc)
        first = bool(w.get("one_turn")) and not w.get("sent")  # a fresh one-turn worker may drop its brief
        was_busy = w.get("state") == "busy"
        be.send(sd, wid, w, label, msg, sent, was_busy)
        if first and not be.took(sd, wid, w, sent):
            print(f"{wid}: brief not taken (the pane went idle with no turn); resending once", file=sys.stderr)
            sent = wire.now_ms()
            be.send(sd, wid, w, label, msg, sent, was_busy)
            if not be.took(sd, wid, w, sent):
                raise hc.HerdrError("brief_not_taken", "brief not taken after one resend")
        wire._busy(sd, wid, label, sent, str(path), declared_output=declared)
        wire.pane_label(sd, wid, wire.pane_title(sd, wid, label))
        print(f"{wid} {label} sent")
        _tel_dispatch(sd, wid, label)
        _record_review(sd, wid, label)
        return label


def _record_review(sd: Path, wid: str, label: str) -> None:
    """Remember the commit a final reviewer was sent to (#1384); an error never fails the send."""
    try:
        w = fs.load(sd)["workers"].get(wid, {})
        if w.get("role") == "final-reviewer":
            review_gap.record(sd, state.project(sd).resolve(), label)  # the run checkout (a private folder: the launch repository), never the reviewer's own worktree | spawn
    except Exception as e:
        print(f"{wid}: reviewed commit not recorded: {e}", file=sys.stderr)


def lead_brief(wrec: dict[str, Any]) -> Path | None:  # the brief file a lead was sent (record's brief, else <lead_sd>/briefs/lead.md), or None
    b = str(wrec.get("brief") or "")
    if b and Path(b).is_file():
        return Path(b)
    lsd = str(wrec.get("lead_sd") or "")
    p = Path(lsd) / "briefs" / "lead.md" if lsd else None
    return p if p is not None and p.is_file() else None


def report_contract(wrec: dict[str, Any]) -> str:  # the contract a worker's texts end with
    role = wrec.get("role") or "implementer"
    if role == "layer":
        return ""
    if role == "final-reviewer":
        return fleet_report.REVIEW
    brief = lead_brief(wrec) if role == "lead" else None
    if brief is not None and fleet_report._planning(str(brief)):
        return fleet_report.PLANNED
    if role == "lead":
        return fleet_report.LEAD_WORK
    if role == "implementer" and "," in str(wrec.get("task") or ""):  # a batch implementer reports its red run per task
        return fleet_report.WORK_BATCH
    if role == "package-reviewer":
        return fleet_report.WORK + " " + fleet_report.NOT_RUN
    if role == "research":
        return fleet_report.RESEARCH_WORK
    return fleet_report.WORK


def reopen_line() -> str:  # the line a text to a lead whose run ended starts with (#1471)
    sl = SCRIPTS / "sl"
    return (f"Your run has ended: before this work reopen it with `{sl} orchestrator set ai --plan .superlite`, build it through run_tests, commit_task and a review, "
            f"then run `{sl} finish --plan .superlite` and end the run again with `{sl} orchestrator end --plan .superlite`.")


def lead_run_ended(w: Mapping[str, Any]) -> bool:  # a lead's run folder holds no open run and an archive of its worktree ended since the spawn (#1471)
    from datetime import datetime  # noqa: PLC0415
    from superlite.core.stores import archive as archive_store  # noqa: PLC0415
    lsd = Path(str(w.get("lead_sd") or ""))
    if not str(w.get("lead_sd") or "") or (lsd / "orchestrator.json").exists():
        return False
    spawned = w.get("spawned")
    floor = spawned / 1000 - 1 if isinstance(spawned, (int, float)) else None  # 1 s slack
    for run in archive_store.run_dirs(lsd):
        ended = archive_store.read_manifest(run).get("ended")
        if not ended:
            continue
        if floor is None or datetime.fromisoformat(str(ended)).timestamp() >= floor:
            return True
    return False


def send_text(sd: str | Path, wid: str, text: str) -> None:
    """Answer a worker with free text. It is busy again on its last task, so a bare `wait` waits for the answer; the pool stays as it was."""
    sd = Path(sd)
    fs.worker_name(sd, wid)  # KeyError for an unknown worker
    if (why := stopping_refusal(sd, wid)) is not None:
        raise hc.HerdrError("send_pending", why)
    sent = wire.now_ms()
    wrec = fs.load(sd)["workers"].get(wid, {})
    role = wrec.get("role") or "implementer"
    contract = report_contract(wrec)
    msg = f"{text}\n\n{contract}" if contract else text
    brief = lead_brief(wrec) if role == "lead" else None
    last = wire.latest_stop(sd, wid, int(wrec.get("sent") or 0)) if brief is not None else None
    if last is not None and brief is not None and " ".join(str(last.get("last") or "").split()) == "READY":  # the lead stopped after READY alone: its brief never ran
        msg = fleet_report.brief_message("lead", str(brief.resolve()))
        print(f"{wid} brief resent (its last stop said only READY)")
    elif role == "lead":
        try:  # a failing lookup sends the plain text
            if lead_run_ended(wrec):
                msg = f"{reopen_line()}\n\n{msg}"
        except Exception:  # noqa: BLE001
            pass
    with wire._on(wrec.get("machine")):  # never refused, only judged on a timeout (#1293)
        wb.for_worker(wrec, hc).send(sd, wid, wrec, wrec.get("task") or wrec.get("last_task") or wid, msg, sent, wrec.get("state") == "busy", claimed=False)
    task = None
    with fs.locked(sd):
        data = fs.load(sd)
        w = data["workers"].get(wid)
        if w is not None:
            task = w.get("task") or w.get("last_task") or wid
            if w.get("state") != "stopping":  # a stop that landed during the send stays
                w.update({"state": "busy", "task": task, "sent": sent})
                fs.save(sd, data)
    if task:
        wire.pane_label(sd, wid, wire.pane_title(sd, wid, task))
    print(f"{wid} text sent")


def _ready(sd: str | Path, wid: str, label: str) -> None:  # one lock-held write: ready, no task, LABEL remembered as the last task
    with fs.locked(sd):
        data = fs.load(sd)
        if wid in data["workers"]:
            if data["workers"][wid].get("state") == "stopping":  # a late report of a stopping worker: it stays stopping with its task until the thread is idle or gone
                data["workers"][wid]["last_task"] = label
            else:
                data["workers"][wid].update({"state": "ready", "task": None, "last_task": label})
            fs.save(sd, data)


_LEAD_STOP: list[Callable[[dict[str, Any]], str | None]] = []  # the run archive a stopped plan lead takes (fleet_lead.archive_lead_run), registered by fleet_lead, which sits above this module


def on_lead_stop(archive: Callable[[dict[str, Any]], str | None]) -> None:  # fleet_lead registers its run archive at import; a later call replaces it
    _LEAD_STOP[:] = [archive]


def report_refusal(sd: str | Path, brief: str | Path, label: str, project: str | Path) -> str | None:  # the refusal when BRIEF names the worker's own report file, which fleet wait overwrites (#1094), else None
    rid = label.split(",")[0]
    rd = Path(sd).resolve() / "fleet" / "reports"
    reserved = {rd / f"{rid}.md", rd / f"{rid}.json"}
    text = Path(brief).read_text(encoding="utf-8", errors="replace")  # an unreadable outside brief keeps its location line (#1363)
    rx = r"(?:file://)?([^\s`'\"()\[\]{}<>,;:=]*fleet/reports/" + re.escape(rid) + r"\.(?:md|json))(?![\w-]|\.\w)"
    for m in re.finditer(rx, text):
        tok = m.group(1)
        p = Path(os.path.expanduser(tok))
        cands = [p] if p.is_absolute() else [Path(project) / tok, Path(sd) / tok, Path(sd).parent / tok]
        if any(c.resolve() in reserved for c in cands):
            return (f"error: brief {Path(brief).resolve()} names {tok}: fleet wait saves the worker's reply as {rd}/{rid}.md and {rd}/{rid}.json "
                    f"and would overwrite a report the worker writes there; name another file, such as {rd}/{rid}-full.md (#1094)")
    return None


def _contained(path: Path, bases: Sequence[Path]) -> bool:
    """True when PATH's resolved target lies at or inside at least one base in BASES."""
    real = path.resolve()
    for base in bases:
        b = base.resolve()
        if real == b or b in real.parents:
            return True
    return False


def _worker_roots(sd: str | Path, w: dict[str, Any]) -> tuple[Path, Path]:
    """(run_sd, project_root) for worker W, honoring cross-run state_dir and launch.cwd (#2002)."""
    r = wire.run_of(w)
    run_sd = r if r is not None and r.is_dir() else Path(sd)
    cwd = (w.get("launch") or {}).get("cwd")
    root = Path(cwd) if isinstance(cwd, str) and cwd and Path(cwd).is_dir() else Path(state.project(run_sd))
    return run_sd, root


def _declared_output_for_brief(brief: Path, w: dict[str, Any], sd: str | Path) -> str | None:
    """Normalized absolute Output: path named by BRIEF (without dereferencing a final symlink) if contained in worker roots, else None (#2002)."""
    try:
        raw, bad = output_line(brief.read_text(encoding="utf-8"))
        if bad or raw is None:
            return None
        run_sd, root = _worker_roots(sd, w)
        out = Path(os.path.normpath(Path(raw) if os.path.isabs(raw) else root / raw))
        return str(out) if _contained(out, (root, run_sd)) else None
    except Exception:  # noqa: BLE001 | a resolution error never blocks send_brief
        return None


def _missing_output(sd: str | Path, w: dict[str, Any], status: str) -> str | None:
    """Declared output path missing (or escaped outside allowed roots) for local research/writer DONE/DONE_WITH_CONCERNS; None otherwise (#2002)."""
    role = w.get("role") or "implementer"
    if role not in ("research", "writer") or status not in ("DONE", "DONE_WITH_CONCERNS") or w.get("machine"):
        return None
    declared = w.get("declared_output")
    if not isinstance(declared, str) or not declared:
        return None
    try:
        p = Path(declared)
        run_sd, root = _worker_roots(sd, w)
        if p.is_file() and _contained(p, (root, run_sd)):
            return None
    except Exception:  # noqa: BLE001 | a check error never hides or breaks report collection
        return None
    return declared


def _output_line(brief: str | Path, root: str | Path, sd: str | Path, who: str) -> Path | None:  # the file on BRIEF's `Output:` line, absolute and inside root or sd, or None without the line
    text = Path(brief).read_text(encoding="utf-8")
    raw, bad = output_line(text)
    if bad:  # an Output: line without a path is refused, never dropped (#1363)
        raise ValueError(f"{who} brief {Path(brief).resolve()} has an Output: line without a file path: `{bad}`; write Output: <file> with the path as its first word "
                         "(a list marker, bold label, backticks or a trailing note may stay) (#1363)")
    if raw is None:
        return None
    out = Path(os.path.normpath(Path(raw) if os.path.isabs(raw) else Path(root) / raw))
    if _contained(out, (Path(root), Path(sd))):  # resolved containment only: a symlink cannot lead out
        return out.resolve()
    raise ValueError(f"{who} output {out} is outside {root} and {sd}")


def writer_output(brief: str | Path, root: str | Path, sd: str | Path) -> Path:  # the one file a writer brief names on its `Output:` line, which it must have
    out = _output_line(brief, root, sd, "writer")
    if out is None:
        raise ValueError(f"writer brief {Path(brief).resolve()} names no Output: <file> line")
    return out


def research_output(brief: str | Path, root: str | Path, sd: str | Path) -> Path | None:  # the one file a research brief may name for its worker to write, else None (#1252)
    return _output_line(brief, root, sd, "research")


def _close_machine_workspace(sd: str | Path, machine: str) -> None:  # the last live worker of `machine` stopped: forget and close its workspace
    with fs.locked(sd):
        data = fs.load(sd)
        if [v for v in data["workers"].values() if v.get("machine") == machine and v.get("state") != "stopped"]:
            return
        slot = (data.get("machines") or {}).pop(machine, None)
        if not slot:
            return
        fs.save(sd, data)  # state first, as for the local workspace
    try:
        with hc.on(machine):
            hc.close_workspace(slot["workspace_id"])
    except hc.HerdrError:
        pass


def _settle_line(w: dict[str, Any]) -> str:  # the t3-settle line the lead model acts on once a T3 worker's thread is done (#1565)
    return str(importlib.import_module("superlite.backends.t3").settle_line(str(w.get("thread"))))


def _after_stop(sd: Path, wid: str, w: dict[str, Any], pdata: dict[str, Any] | None) -> None:  # the tail of every finished stop: dropped task, telemetry, worker tree, pool entry
    _record_dropped(sd, wid, w)
    panes._tel_worker_stop(sd, w, "STOPPED")
    if sd.name == ".superlite":  # the worker's tree is no longer needed (#614)
        try:
            from superlite.gitops import trees  # noqa: E402 | lazy
            if not trees.is_busy(sd.parent, f"worker-{wid}"):
                trees.drop(sd.parent, f"worker-{wid}")
        except Exception:  # noqa: BLE001 | cleanup is best effort
            pass
    if pdata is not None:
        pool.remove(pdata, wid)


def finish_stopping(sd: str | Path) -> list[str]:  # finish every `stopping` T3 worker whose thread is idle or gone: stopped, registry retired, pool entry dropped; one line each (spec 6)
    sd = Path(sd)
    stopping = {k: v for k, v in fs.workers(sd).items() if v.get("state") == "stopping" and wb.of_worker(v) == "t3"}
    if not stopping:
        return []
    sts, listed = wb.get("t3", hc).states([sd])
    p = sd / "pool.json"
    pdata = pool.load(p) if p.exists() else None
    lines: list[str] = []
    for wid, w in stopping.items():
        st, known = wb.lookup(sts, listed, sd, wid, w)
        if not known or st not in (None, "idle"):  # still working, blocked or unreadable: the interrupt is pending
            continue
        with fs.locked(sd):  # one caller finishes a worker: a concurrent wait loop and command both read it `stopping`
            data = fs.load(sd)
            cur = data["workers"].get(wid)
            if cur is None or cur.get("state") != "stopping":
                continue
            cur.update({"state": "stopped", "task": None})
            fs.save(sd, data)
        if w.get("nonce"):
            importlib.import_module("superlite.backends.t3_registry").retire(str(w["nonce"]))
        _after_stop(sd, wid, w, pdata)
        lines.append(f"{wid} stopped (thread {w.get('thread')} {'gone' if st is None else st})")
        if st is not None and w.get("thread"):  # an idle thread is settled; a gone one is not in T3 any more (#1565)
            lines.append(_settle_line(w))
    if pdata is not None and lines:
        pool.save(p, pdata)
    return lines


def stop(sd: str | Path, ids: Sequence[str] | None = None, all_: bool = False, keep_workspace: bool = False, every: bool = False) -> list[str]:  # the workers stopped; a T3 worker with a pending interrupt is not in it (see _stop_run)
    return _stop_run(sd, ids, all_, keep_workspace, every)[0]


def _stop_run(sd: str | Path, ids: Sequence[str] | None = None, all_: bool = False, keep_workspace: bool = False, every: bool = False) -> tuple[list[str], list[str]]:  # (stopped ids, ids left `stopping`)
    sd = Path(sd)
    for line in finish_stopping(sd):  # a pending interrupt that landed since the last command
        print(line)
    live = {k: v for k, v in fs.workers(sd).items() if v.get("state") != "stopped"}
    targets: list[str] = ([k for k, v in live.items() if every or of_run(sd, v)] if all_ else [i for i in (ids or []) if i in live])  # all_ stays in this run, every takes all runs (#1164)
    pending: list[str] = []
    p = sd / "pool.json"
    pdata = pool.load(p) if p.exists() else None
    for wid in targets:
        if live[wid].get("machine"):  # a remote worker: exit, close and tree drop run on its machine
            frw = importlib.import_module("superlite.fleet.remote_worker")  # noqa: E402 | lazy
            frw.stop(sd, wid)
            _record_dropped(sd, wid, live[wid])
            if pdata is not None:
                pool.remove(pdata, wid)
            _close_machine_workspace(sd, live[wid]["machine"])
            continue
        if live[wid].get("role") == "lead" and live[wid].get("lead_sd") and Path(live[wid]["lead_sd"]).is_dir():  # a lead's workers exit before the lead
            try:
                stop(Path(live[wid]["lead_sd"]), all_=True)
            except Exception:  # noqa: BLE001
                pass
        if wb.of_worker(live[wid]) == "herdr":  # herdr: exit the agent (a lean agent gets no /exit: close_pane ends it, #930), close the pane
            result = wb.for_worker(live[wid], hc).stop(sd, wid, live[wid])
        else:  # a T3 backend prints its stop line itself; the commands print it with the worker id; a stopped T3 thread gets a t3-settle line (#1565)
            with contextlib.redirect_stdout(_io.StringIO()):
                result = wb.for_worker(live[wid], hc).stop(sd, wid, live[wid])
        if result == "stopping":  # an interrupt is pending: the worker stays busy, its task and pool entry stay reserved (spec 6)
            fs.set_state(sd, wid, "stopping", live[wid].get("task"))
            pending.append(wid)
            continue
        fs.set_state(sd, wid, "stopped")
        if wb.of_worker(live[wid]) == "t3" and live[wid].get("thread"):  # the thread is done: print the settle line next to the stop lines (#1565)
            print(_settle_line(live[wid]))
        if live[wid].get("role") == "lead" and live[wid].get("plan") and live[wid].get("lead_sd") and Path(live[wid]["lead_sd"]).is_dir():  # a plan lead's run reaches the main checkout before its worktree can go (#1418)
            if not _LEAD_STOP:  # never a silent skip: the run would stay in the worktree that goes next
                raise RuntimeError("fleet stop of a plan lead needs fleet_lead loaded, which registers the run archive (fleet_io.on_lead_stop)")
            try:
                line = _LEAD_STOP[0](live[wid])
                if line:
                    print(f"{wid} {line}", file=sys.stderr)
            except Exception:  # noqa: BLE001 | never fails the stop
                pass
        _after_stop(sd, wid, live[wid], pdata)
    if pdata is not None and targets:
        pool.save(p, pdata)
    data = fs.load(sd)
    if data.get("workspace_id") and not [v for v in data["workers"].values() if v.get("state") != "stopped" and not v.get("machine")]:
        fs.set_workspace(sd, None, None)  # state first: closing the workspace kills the pane of a caller that runs inside it
        if not keep_workspace:  # `off` closes it itself, after it has said so
            try:
                hc.close_workspace(data["workspace_id"])
            except hc.HerdrError:
                pass
    return [t for t in targets if t not in pending], pending


def _record_dropped(sd: str | Path, wid: str, before: dict[str, Any]) -> None:  # the task a stop left uncollected, kept on the record; a stop with no task clears an older one (#1366)
    with fs.locked(sd):
        data = fs.load(sd)
        w = data["workers"].get(wid)
        if w is None:
            return
        collected = before.get("sent") and w.get("collected") == before.get("sent")  # a wait took the report while the agent exited
        if before.get("task") and not collected:
            w.update({"dropped": before["task"], "dropped_sent": before.get("sent")})
        else:
            w.pop("dropped", None)
            w.pop("dropped_sent", None)
        fs.save(sd, data)


def before_footer(text: str, block: str) -> str:  # TEXT with BLOCK appended; before a review packet's `End of packet (N lines)` footer, whose counts it updates (#1693)
    body, _, last = text.rstrip("\n").rpartition("\n")
    if not re.fullmatch(r"End of packet \(\d+ lines\)", last):
        return text.rstrip("\n") + "\n\n" + block
    body = body.rstrip("\n") + "\n\n" + block.rstrip("\n")
    n = body.count("\n") + 1 + 2  # the blank line and the End line, as pt_review counts
    head = f"This packet has {n} lines and ends with `End of packet ({n} lines)`"
    body = re.sub(r"This packet has \d+ lines and ends with `End of packet \(\d+ lines\)`", head, body, count=1)  # the head line only, not a quote of it
    return body + f"\n\nEnd of packet ({n} lines)\n"


def with_constraints(text: str, plan: str | Path | None) -> str:  # TEXT with the plan's Global constraints appended as one section; unchanged when it has them, no plan, or none stated (#635); review and fix briefs keep it by ruling (#1059)
    if plan is None or re.search(r"^#{1,4}\s+Global constraints", text, re.I | re.M):
        return text
    from superlite.core import plan as core_plan  # noqa: E402 | lazy
    from superlite.orchestrator import wave0  # noqa: E402 | lazy
    lines = wave0.constraint_lines(core_plan.Plan.load(str(plan)))
    if not lines:
        return text
    return before_footer(text, "## Global constraints\n\n" + "\n".join(lines) + "\n")


def _stop_worker(sd: str | Path, wid: str) -> None:
    try:  # a failed stop must not lose the report
        stop(sd, [wid])
    except Exception:
        pass


def _lags(text: str, last: str, label: str) -> bool:  # the transcript text is behind its stop record: empty, or without a status while the cut line has one
    if fleet_report.parse(text, label)["status"] != "UNKNOWN":
        return False
    lags: bool = not text.strip() or fleet_report.parse(last, label)["status"] != "UNKNOWN"
    return lags


def turn_report(sd: str | Path, wid: str, w: dict[str, Any]) -> tuple[str, str]:  # (the report of a local worker's newest transcript turn, "") or ("", why the screen is read instead) (#1180, #1444)
    if w.get("machine"):  # a remote transcript is not on this machine
        return "", f"transcript on {w['machine']}"
    tr = (wire.latest_stop(sd, wid, 0) or {}).get("transcript")  # an older stop record names the session transcript
    if not tr or not Path(tr).is_file():
        tr = session_transcript(w)
    if not tr:
        return "", "no transcript found"
    began = next((mx._ts(e) for e in reversed(_records(tr)) if _starts_turn(e)), None)  # the newest sender turn
    if began is None or began < (int(w.get("sent") or 0) - 2000) / 1000:  # it answers an earlier send (2 s slack)
        return "", "transcript turn predates the send"
    text = report_text(tr)
    label = (w.get("task") or wid).split(",")[0]
    if fleet_report.parse(text, label)["status"] == "UNKNOWN":
        return "", "transcript turn holds no status"
    return text, ""


def _usage_since(transcript: str | Path | None, since_s: float) -> dict[str, Any]:  # tokens, cost and tool calls of the transcript from SINCE_S on, else all None
    none = {"tokens": None, "cost_usd": None, "tool_calls": None}
    if not transcript:
        return none
    u = mx.session_usage(transcript, since=since_s)
    if not u.get("turns"):
        return none
    t = u["tokens"]
    calls = 0
    for e in _records(transcript):
        ts = mx._ts(e)
        if e.get("type") == "assistant" and (ts is None or ts >= since_s):
            calls += sum(1 for b in (e.get("message") or {}).get("content") or [] if isinstance(b, dict) and b.get("type") == "tool_use")
    return {"tokens": {"in": t["input"], "out": t["output"], "cache_read": t["cache_read"], "cache_write": t["cache_write"]}, "cost_usd": u["cost_usd"], "tool_calls": calls}


def _tel_finish(sd: str | Path, wid: str, w: dict[str, Any], rep: dict[str, Any], label: str) -> None:  # the `agent_stop` line of a worker's turn end, and a `review` line for a reviewer; once per send
    try:
        sent = int(w.get("sent") or 0)
        key = f"{sent}:{label}"
        with fs.locked(sd):
            data = fs.load(Path(sd))
            cur = data["workers"].get(wid)
            if cur is None or cur.get("tel_stop") == key:
                return
            cur["tel_stop"] = key
            fs.save(Path(sd), data)
        role = w.get("role") or "implementer"
        stop = wire.latest_stop(sd, wid, sent) if sent else None
        use = _usage_since((stop or {}).get("transcript"), sent / 1000)
        tid = (re.match(r"T\d+", label or "") or [None])[0]
        _tel("agent_stop", sd, task=tid, role=role, model=w.get("model") or w.get("tier"), effort=None, account=w.get("account"), machine=w.get("machine") or None,
             duration_s=round((wire.now_ms() - sent) / 1000, 1) if sent else None, status=rep["status"], agent_session=cur.get("session"), **use)
        kind = {"package-reviewer": "package", "final-reviewer": "final"}.get(role)
        if kind:
            from superlite.core import telemetry  # noqa: E402 | lazy
            m = re.search(r"FR(\d+)", label or "")
            run = telemetry.run_id(sd)
            rnd = int(m.group(1)) if m else (1 + telemetry.count("review", run, review_kind=kind) if run else None)
            _tel("review", sd, review_kind=kind, verdict=rep["status"], findings=len(rep["findings"]), round=rnd)
    except BaseException:
        pass


def report_dir(sd: str | Path, w: dict[str, Any]) -> Path:  # the report folder of worker record W: its own run's, else the waiting run's SD
    home = Path(sd) / "fleet" / "reports"
    sdir = wire.stop_dir(w)
    if not sdir:
        return home
    run = Path(sdir)
    if w.get("machine") and run.parent.name == "remote":  # a remote record keeps <run>/remote/<wid>
        run = run.parent.parent
    if not run.is_dir() or run.resolve() == Path(sd).resolve():
        return home
    return run / "fleet" / "reports"


def _bg_command(sd: str | Path, wid: str, w: dict[str, Any]) -> str | None:  # the command of the worker's own background shell, None for a remote worker, no pane or no such process (#1366)
    if w.get("machine") or not w.get("pane_id") or wb.of_worker(w) != "herdr":
        return None
    try:
        fleet_waits = importlib.import_module("superlite.fleet.waits")  # noqa: E402 | lazy
        return fleet_waits.bg_command(w["pane_id"]) or None
    except Exception:
        return None


def _asks_main(w: dict[str, Any]) -> bool:  # True for a lead whose question.json was written at or after its send (#1180)
    if w.get("role") != "lead" or not w.get("lead_sd"):
        return False
    q = Path(w["lead_sd"]) / "question.json"
    return q.is_file() and q.stat().st_mtime * 1000 >= int(w.get("sent") or 0)


def _reds_before(jp: str | Path, w: dict[str, Any]) -> dict[str, str]:  # the proven red runs of the implementer report at JP that a new implementer report overwrites, with those it carried already (#1379)
    if (w.get("role") or "implementer") != "implementer":
        return {}
    old = read_json(jp)
    if not isinstance(old, dict) or old.get("role") != "implementer":
        return {}
    carried = old.get("reds_before")
    out: dict[str, str] = dict(carried) if isinstance(carried, dict) else {}
    for i in [x.strip() for x in str(old.get("label") or "").split(",")]:
        red = _own_red(old, i)
        if _proven(red):
            out[i] = red
    return out


def _result(sd: str | Path, wid: str, w: dict[str, Any], text: str, source: str, label: str, jp: Path, mp: Path, sync: bool = False, bg: bool = False, screen_why: str = "") -> tuple[dict[str, Any], list[str], bool]:  # parse TEXT, bring a remote write worker's snapshot home, write the .json; (report, not-run lines, partial); BG: the turn ended on background work
    rid = label.split(",")[0]
    rep = fleet_report.parse(text, rid, allow_json=source == "transcript")  # a screen holds no trustworthy json block
    if _write_remote(w) and rep["status"] in FINAL:  # its snapshot comes home first (a final turn only): the report holds the collected status and concerns
        rep = importlib.import_module("superlite.fleet.remote_collect").collect(sd, wid, rep, **({"sync": True} if sync else {}))
    role = w.get("role") or "implementer"
    unrun = [] if role in ("research", "writer") else fleet_report.not_run(text)
    extra: dict[str, Any] = {}
    if unrun:
        extra = {"not_run": unrun}
        if rep["status"] == "DONE":
            extra["status_reported"] = "DONE"
            rep = {**rep, "status": "DONE_WITH_CONCERNS"}
    if (bg or rep["status"] == "UNKNOWN") and rep["status"] != "NEEDS_DECISION" and _asks_main(w):  # asked main since the send, whatever its last line says; a background stop's status is only a pause (#1180)
        extra["status_reported"] = rep["status"]
        rep = {**rep, "status": "NEEDS_DECISION"}
    part = rep["status"] == "APPROVED" and (fleet_report.partial(text) or bool(unrun))
    if screen_why:
        extra["screen_why"] = screen_why
    missing_out = _missing_output(sd, w, rep["status"])
    if missing_out:
        rep = {**rep, "missing_output": missing_out}
    before = _reds_before(jp, w)
    if before:
        extra["reds_before"] = before
    write_atomic(jp, json.dumps({**rep, **extra, **({"partial": True} if part else {}), "id": wid, "label": label, "role": w.get("role") or "implementer", "source": source, "report": str(mp)}, indent=2) + "\n")
    if role == "final-reviewer" and rep["status"] in ("APPROVED", "CHANGES_REQUESTED"):
        try:  # the Stop hook reads the kept file when no stop record names the verdict; a failed keep must not lose the report
            ra = importlib.import_module("superlite.gitops.run_archive")
            ra.keep_review(Path(sd), wid, rep["status"] + (" (partial)" if part else ""), ra.branch_of(Path(sd)), review_gap.reviewed(Path(sd), label))
        except Exception:
            pass
    return rep, unrun, part


def _release(sd: str | Path, wid: str, w: dict[str, Any], rep: dict[str, Any]) -> None:  # stop the worker of a finished report: a one-turn worker, or a remote write worker once its snapshot is collected
    if w.get("state") == "stopping":  # its stop is already out
        return
    if w.get("one_turn") and rep["status"] in FINAL and (not _write_remote(w) or rep.get("collected")):  # NEEDS_CONTEXT, UNKNOWN and BLOCKED-UI keep the worker; a remote write worker only once its snapshot is collected
        _stop_worker(sd, wid)
    elif _write_remote(w) and rep["status"] in FINAL and rep.get("collected"):  # a remote write worker takes one task: stopped, its tree dropped, once its snapshot is collected
        try:  # a failed stop must not lose the report
            _remote().stop(sd, wid)
        except Exception:
            pass


def _finish(sd: str | Path, wid: str, w: dict[str, Any], text: str, source: str, tail: str | None = None, cut: tuple[str, str] | None = None, bg: bool = False, screen_why: str = "") -> dict[str, Any]:  # " partial" follows an APPROVED that left packet lines unread; TAIL: the last pane lines of a turn that ended without a report; CUT: the stop record line of a transcript that stayed behind; BG: as _result; SCREEN_WHY: why a screen report is no transcript report
    label = w.get("task") or wid
    rid = label.split(",")[0]
    rdir = report_dir(sd, w)
    mp, jp = rdir / f"{rid}.md", rdir / f"{rid}.json"
    if cut is not None:
        body = f"UNKNOWN (transcript empty or behind its stop record after {READ_MS // 1000} s: {cut[0]})\n\n" + (text + "\n\n" if text.strip() else "") + "Stop record line (cut at 160 chars, not the report):\n" + cut[1] + "\n\nLast pane lines:\n" + (tail or "")
    else:
        body = CUT_NOTE + "\n\n" + text if source == "screen" and tail is None and len(text.splitlines()) >= SCREEN_LINES else text if tail is None else "UNKNOWN (turn ended without a report)\n\n" + text + "\n\nLast pane lines:\n" + tail
    write_atomic(mp, body)
    rep, unrun, part = _result(sd, wid, w, text, source, label, jp, mp, bg=bg, screen_why=screen_why)
    n = len(rep["findings"])
    nc = len(rep.get("concerns") or [])
    qp = Path(w["lead_sd"]) / "question.json" if w.get("role") == "lead" and rep["status"] == "NEEDS_DECISION" and w.get("lead_sd") else None
    question = str(qp.resolve()) if qp is not None and qp.is_file() else None
    missing_out = rep.get("missing_output")
    print(f"{wid} {label} {rep['status']} findings={n}" + (f" concerns={nc}" if nc else "") + (f" not_run={len(unrun)}" if unrun else "") + (" partial" if part else "") + f" {jp}" + (" (screen)" if source == "screen" else "") + (f" ({screen_why})" if screen_why else "") + (" (turn ended without a report)" if tail is not None else "") + (" (transcript unread)" if cut is not None else "") + (f" question={question}" if question else "") + (f" missing_output={missing_out}" if missing_out else ""))
    no_concerns_note = w.get("role") == "research" and rep["status"] == "DONE_WITH_CONCERNS" and nc == 0 and not unrun
    if no_concerns_note:
        print(f"{wid} {label} DONE_WITH_CONCERNS without concerns: read {mp}")
    if missing_out:
        recovery = "" if no_concerns_note else f"; answer saved in {mp}"
        print(f"{wid} {label} warning: declared output missing{recovery}", file=sys.stderr)
    _tel_finish(sd, wid, w, rep, label)
    _ready(sd, wid, label)
    wire.pane_label(sd, wid, wire.pane_title(sd, wid, label, "reported, waiting for coordinator"))  # before the worker may be stopped
    _release(sd, wid, w, rep)
    return {"id": wid, "task": label, "status": rep["status"], "report": str(jp), "source": source, "findings": n, "role": w.get("role") or "implementer", **({"partial": True} if part else {}), **({"question": question} if question else {}), **({"missing_output": missing_out} if missing_out else {})}


def _refuse(msg: str) -> int:
    print(f"error: {msg}", file=sys.stderr)
    return 2


def recollect(sd: str | Path, wid: str) -> int:  # bring a remote write worker's late snapshot home from its saved report: 0 collected, 2 refused, 3 still BLOCKED (#984)
    w = fs.workers(Path(sd)).get(wid)
    if w is None:
        return _refuse(f"unknown worker {wid}")
    if not _write_remote(w):
        return _refuse(f"{wid} is not a remote write worker: nothing to collect")
    if w.get("state") == "busy":
        return _refuse(f"{wid} is busy on {w.get('task') or w.get('last_task')}; run sl fleet wait {wid} first")
    frc = importlib.import_module("superlite.fleet.remote_collect")  # noqa: E402 | lazy: it imports this module
    if w.get("state") == "stopped":
        if frc.saved(sd, wid):
            return frc.grant(sd, wid)
        return _refuse(f"{wid} is stopped: its remote tree is gone")
    label = w.get("last_task")
    if not label:
        return _refuse(f"{wid} has no collected report; run sl fleet wait {wid} first")
    rid = label.split(",")[0]
    rdir = report_dir(sd, w)
    mp, jp = rdir / f"{rid}.md", rdir / f"{rid}.json"
    if not mp.is_file():
        return _refuse(f"{wid} {label}: no report file in {rdir}")
    old = read_object(jp)
    if old.get("collected"):
        print(f"{wid} {label} already collected: {jp}")
        return frc.grant(sd, wid) if frc.saved(sd, wid) else 0
    source = old.get("source") or "transcript"
    text = mp.read_text(encoding="utf-8")
    st = fleet_report.parse(text, rid, allow_json=source == "transcript")["status"]
    if st not in FINAL:
        return _refuse(f"{wid} {label} is {st}: nothing to collect")
    rep, unrun, part = _result(sd, wid, w, text, source, label, jp, mp, sync=True)
    nc = len(rep.get("concerns") or [])
    print(f"{wid} {label} {rep['status']} findings={len(rep['findings'])}" + (f" concerns={nc}" if nc else "") + (f" not_run={len(unrun)}" if unrun else "") + (" partial" if part else "") + f" {jp}")
    _release(sd, wid, w, rep)
    return 0 if rep.get("collected") else 3


def _pane_tail(sd: str | Path, wid: str, w: dict[str, Any]) -> str:  # the last pane lines, or the reason there are none
    try:
        if wb.of_worker(w) != "herdr":
            return wb.for_worker(w, hc).read(Path(sd), wid, w, 20, "recent")
        with wire._on(w.get("machine")):
            return hc.read_screen(fs.name_of(sd, wid, w), 20, "recent")
    except hc.HerdrError as e:
        return f"(no screen: {e})"


def _finish_layer(sd: str | Path, wid: str, w: dict[str, Any], r: dict[str, Any]) -> dict[str, Any]:  # a finished layer worker: its result as json and two lines, then the worker is stopped
    label = w.get("task") or wid
    jp = report_dir(sd, w) / f"{label.split(',')[0]}.json"
    write_atomic(jp, json.dumps({**r, "id": wid, "label": label, "role": "layer"}, indent=2) + "\n")
    print(f"{wid} {label} {r['status']} exit={r['exit']} {r['log']}")
    print(f"  {r['last']}")
    _ready(sd, wid, label)
    _stop_worker(sd, wid)
    return {"id": wid, "task": label, "status": r["status"], "report": str(jp), "source": "layer", "findings": 0}


def _ask(sd: str | Path, wid: str, w: dict[str, Any], after: int = 0) -> bool | None:  # ask a worker whose turn ended without a report, once per send; None: not askable, False: Herdr failed
    role = w.get("role") or "implementer"
    asked = int(w.get("asked") or 0)
    if role in ("lead", "layer") or (asked and asked == int(w.get("sent") or 0)) or stopping_refusal(sd, wid) is not None or w.get("state") == "stopped":  # a stopping or stopped worker is never asked
        return None
    sent = max(wire.now_ms(), after + 1)  # newer than the stop record it answers, whatever the clocks say
    try:
        if wb.of_worker(w) != "herdr":  # one send, no screen judging
            wb.for_worker(w, hc).send(Path(sd), wid, w, w.get("task") or wid, ASK + " " + report_contract(w), sent)
        else:
            with wire._on(w.get("machine")):
                wire._prompt(fs.name_of(sd, wid, w), ASK + " " + report_contract(w))
    except hc.HerdrError:
        return False
    label = w.get("task") or wid
    with fs.locked(sd):
        data = fs.load(sd)
        if wid in data["workers"]:
            data["workers"][wid].update({"state": "busy", "sent": sent, "asked": sent})
            fs.save(sd, data)
    wire.pane_label(sd, wid, wire.pane_title(sd, wid, label))
    print(f"{wid} {label} ASKED (turn ended without a report; asked once)")
    return True


def _blocked(sd: str | Path, wid: str, w: dict[str, Any], screen: str | None = None, signed_out: bool = False) -> dict[str, Any]:
    if screen is None and wb.of_worker(w) != "herdr":
        screen = wb.for_worker(w, hc).blocked_why(Path(sd), wid, w)
    elif screen is None:
        with wire._on(w.get("machine")):
            screen = hc.read_screen(fs.name_of(sd, wid, w), 40, "visible")
    sp = Path(sd) / "fleet" / "screens" / f"{wid}.txt"
    write_atomic(sp, screen)
    fs.set_state(sd, wid, "blocked", w.get("task"))
    task = w.get("task") or wid
    wire.pane_label(sd, wid, wire.pane_title(sd, wid, task, "BLOCKED-UI"))
    why = f" (signed out: account {w.get('account')} shows the Claude Code sign-in screen; sign in there, then respawn)" if signed_out or accounts.sign_in_screen(screen) else ""
    print(f"{wid} {task} BLOCKED-UI {sp}{why}")
    for line in [x for x in screen.splitlines() if x.strip()][-5:]:
        print(f"  {line}")
    return {"id": wid, "task": task, "status": "BLOCKED-UI", "report": str(sp), "source": "screen"}


def _collected(sd: str | Path, wid: str, w: dict[str, Any]) -> bool:  # True (and a line) when another wait already took WID's report
    sent = int(w.get("sent") or 0)
    gone = (w.get("state") == "ready" and w.get("last_task")) or (w.get("state") in ("busy", "stopping") and sent and int(w.get("collected") or 0) == sent)
    if not gone:
        return False
    label = (w.get("task") or w.get("last_task") or wid).split(",")[0]
    print(f"{wid} {w.get('task') or w.get('last_task')} already collected: {report_dir(sd, w) / (label + '.json')}")
    return True


def _take(sd: str | Path, wid: str, w: dict[str, Any]) -> bool:  # claim WID's current send before its report is written; False (and a line) when another wait did
    return claim(sd, wid, int(w.get("sent") or 0)) or not _collected(sd, wid, {**w, "state": "busy", "collected": int(w.get("sent") or 0)})


def _brief_bad(sd: str | Path, real: Path, plan: str | Path | None, role: str = "") -> list[str]:  # the outside paths BRIEF (read at REAL, plus PLAN's Global constraints) names, role as brief_outside
    sd = Path(sd)
    text = real.read_text(encoding="utf-8")
    if plan is not None:
        try:
            text = with_constraints(text, plan)
        except Exception:  # noqa: BLE001 | a constraints error leaves the brief text alone
            pass
    return brief_outside(text, state.project(sd), sd, role)


def brief_reads(sd: str | Path, brief: str | Path, plan: str | Path | None = None) -> list[str]:  # the existing outside paths BRIEF (with PLAN's Global constraints) names, strict, no role
    return _brief_bad(sd, Path(brief).resolve(), plan)


def brief_refusal(sd: str | Path, brief: str | Path, role: str = "", plan: str | Path | None = None, local: bool = False) -> str | None:  # the #1015 error lines ("\n"-joined when both the location and the named paths fail, #1363) when a worker of ROLE could not read BRIEF in full (file outside, or a named outside path), else None; a lead is never checked (#1024); PLAN: the plan whose Global constraints spawn adds before it sends (#635, #1027); a LOCAL research worker may name outside paths (#1158)
    if role == "lead":
        return None
    from superlite.fleet import roles as fleet_roles  # noqa: E402
    sd = Path(sd)
    proj = state.project(sd)
    real = Path(brief).resolve()
    why = []
    if not any(real == b.resolve() or b.resolve() in real.parents for b in (Path(proj), sd, Path(fleet_roles.SKILLS))):
        why.append(f"error: brief {real} is outside the project, the run folder and the plugin skills folder; a worker cannot read it: move it into {sd.resolve()}/briefs/ (#1015)")
    if not (role == "research" and local):
        try:
            bad = _brief_bad(sd, real, plan, role)
        except (OSError, UnicodeError):
            if not why:
                raise
            bad = []  # an unreadable outside brief keeps its location line
        if bad:
            why.append(outside_error("brief", real, bad, sd.resolve()))
    return "\n".join(why) or None


def _output_refusal(sd: str | Path, wid: str, w: dict[str, Any], brief: str | Path) -> str | None:  # why research worker WID cannot write BRIEF's Output: file, else None (#1363)
    from superlite.fleet import roles as fleet_roles  # noqa: E402
    sd = Path(sd)
    try:
        out = research_output(brief, state.project(sd), sd)
    except ValueError as e:
        return f"error: {e}"
    granted, web = fleet_roles.argv_rules((w.get("launch") or {}).get("argv") or [])
    if out is None or str(out) == granted:
        return None
    tier = f" --tier {w['tier']}" if w.get("tier") else ""
    line = f"sl fleet spawn --role research{tier} --brief {Path(brief).resolve()} --plan {sd.resolve()}{' --web' if web else ''}"
    return (f"error: {wid} cannot write {out}: a research worker's write rule is fixed at spawn and {wid} may write {granted or 'nothing'}; "
            f"start one for this brief: {line} (#1363)")


def _refusal(sd: str | Path, wid: str) -> str | None:  # why a send or keys to WID is refused (a stopped or dead worker), else None; an unknown worker is None
    w = fs.load(Path(sd))["workers"].get(wid)
    if w is None or w.get("state") != "stopped":
        return None
    last = w.get("last_task") or w.get("task") or "none"
    why = f"dead (its agent is gone; last task {last})" if w.get("dead") else f"stopped ({w.get('role') or 'implementer'}, last task {last})"
    if w.get("one_turn") and w.get("launch") and not w.get("machine") and w.get("role") not in ("lead", "layer"):  # a local one-turn worker continues in its session (#808)
        return f'error: {wid} is {why}; continue its session: {RESUME_CMD} {wid} --text "..." --plan {sd}; or start a fresh one: {panes.respawn_hint(sd, wid)}'
    return f"error: {wid} is {why}; start a fresh one: {panes.respawn_hint(sd, wid)}"


def _dead(sd: str | Path, wid: str, w: dict[str, Any]) -> dict[str, Any]:  # end a worker whose agent is gone: stopped, dead, off the pool; the result and its line
    task = w.get("task") or wid
    panes.mark_dead(sd, wid)
    print(f"{wid} {task} DEAD (its agent is gone; no report); start a fresh one: {panes.respawn_hint(sd, wid)}")
    return {"id": wid, "task": task, "status": "DEAD", "report": "", "source": "herdr", "findings": 0}


def _drift(pane_id: str, argv: Sequence[str]) -> list[str] | None:  # the recorded launch flags the pane's live claude lacks, None when it cannot be told; tests swap it (#1587)
    fleet_waits = importlib.import_module("superlite.fleet.waits")  # noqa: E402 | lazy
    return fleet_waits.launch_drift(pane_id, argv)


def _probe_dead(sd: str | Path, wid: str, w: dict[str, Any], now: float, probed: dict[str, float]) -> bool:  # True when herdr says an unlisted local worker's agent is gone; probed at most every PROBE_MS
    if w.get("machine") or now - probed.get(wid, -PROBE_MS) < PROBE_MS:
        return False
    probed[wid] = now
    if wb.of_worker(w) != "herdr":
        return wb.for_worker(w, hc).gone(Path(sd), wid, w)
    gone: bool = panes.agent_gone(fs.name_of(sd, wid, w), hc)  # only herdr's agent_not_found counts
    return gone


def _reported(results: list[dict[str, Any]]) -> str:  # the suffix naming the finishers of this call
    return " (reported: " + ", ".join((f"{r['run']}:" if "run" in r else "") + (f"{r['id']} {r['report']}" if r["report"] else r["task"]) for r in results) + ")" if results else ""


WAVE_OK = ("DONE", "DONE_WITH_CONCERNS", "APPROVED", "GREEN", "EXITED")  # statuses that let a wave go on


def wave_failure(r: dict[str, Any]) -> bool:  # a result that ends a wave: a status outside WAVE_OK, findings, or a partial review
    found = (r.get("findings") or 0) > 0 and r.get("role") not in ("research", "writer")  # a research or writer report lists findings as its result
    failed: bool = r.get("status") not in WAVE_OK or found or bool(r.get("partial"))
    return failed


def test_result(path: str | Path) -> dict[str, Any] | None:  # the finished background test run PATH as a wait result (and its line), else None while it runs
    from superlite.workflow import run_tests
    path = Path(path)
    data = run_tests.finished_summary(path)  # None also for a live record run without its references yet (#1197)
    if data is None:
        pid = run_tests.pid_gone(path)
        if pid is None or path.exists():  # still running, or a summary being written
            return None
        print(f"tests {path} DIED (pid {pid}, no summary); log {path.with_suffix('.log')}")
        status = "DIED"
    else:
        green = not data.get("failed") and bool(data.get("passed") or data.get("skipped"))
        refs = None
        if data.get("mode") == "record":  # judged as run_tests --wait judges it (#1197)
            refs = {"copied": [], "removed": [], "not_copied": [], **(data.get("references") or {})}
            green = run_tests.record_green(refs)
        status = "GREEN" if green else "RED"
        print(f"tests {path} {status} {run_tests.summary_line(data)}")
        for line in run_tests.record_lines(refs) if refs else []:
            print(line)
        images = data.get("snapshot_artifacts")
        if images and not green and refs is None:  # a record run prints no image line (lead's ruling, #1203)
            print(f"tests {path} snapshot images: {images['path']} ({images['files']} file{'' if images['files'] == 1 else 's'})")
    return {"id": "tests", "task": str(path), "status": status, "report": str(path), "source": "tests", "findings": 0}


def pid_result(pid: int) -> dict[str, Any] | None:  # the exited process PID as a wait result (and its line), else None while it runs
    from superlite.testing import full_queue
    if full_queue.pid_alive(pid):
        return None
    print(f"pid {pid} exited (exit code unknown: fleet wait is not its parent; read its output)")
    return {"id": "pid", "task": f"pid:{pid}", "status": "EXITED", "report": "", "source": "pid", "findings": 0}


def _posix() -> bool:  # tests swap it: signal 0 probes a process only on POSIX
    return os.name != "nt"


def of_run(sd: str | Path, w: dict[str, Any]) -> bool:  # True when worker record W belongs to run SD, or names no run
    r = wire.run_of(w)
    return r is None or r.resolve() == Path(sd).resolve()


def idle_lines(sd: str | Path) -> list[str]:  # why a wait on run SD has nothing pending: [] when a worker is busy or stopping in it (#1569)
    workers = fs.load(sd)["workers"]
    if _Run(sd, None).pending:
        return []
    lines = [f"nothing to wait for in {sd}: no busy worker of this run"]
    for wid, w in workers.items():
        if w.get("state") == "busy" and not of_run(sd, w):
            lines.append(f"{wid} is busy in run {wire.run_of(w)}: wait with --plan {wire.run_of(w)}")
        elif w.get("state") == "stopped" and w.get("dead") and w.get("was") == "busy" and of_run(sd, w):
            lines.append(f"{wid} is dead (was busy with {w.get('task') or w.get('last_task') or 'no task'}): sl fleet restore --plan {sd} relaunches it")
    return lines


def _lead_lines(sd: str | Path, pending: list[str], task_ids: bool = False) -> None:  # print each pending lead's progress line after a TIMEOUT line (#1220); a load or progress error drops only its lines
    try:
        workers = fs.load(sd)["workers"]
    except (OSError, ValueError):
        return
    from superlite.fleet import lead_view  # lazy: loads pool only when a lead is pending
    for wid in pending:
        w = workers.get(wid) or {}
        if w.get("role") != "lead":
            continue
        try:
            line = lead_view.lead_progress(wid, w, full=task_ids)
        except Exception:
            continue
        if line is not None:
            print(line)


class _Run:  # one run folder of a wait: its pending workers and their per-worker state
    def __init__(self, sd: str | Path, ids: list[str] | None) -> None:
        sd = self.sd = Path(sd)
        workers = fs.load(sd)["workers"]
        self.pending = list(ids) if ids else [k for k, v in workers.items() if v.get("state") == "busy" and of_run(sd, v)] + [k for k, v in workers.items() if v.get("state") == "stopping" and v.get("sent") and int(v.get("collected") or 0) != int(v.get("sent") or 0) and of_run(sd, v)]  # busy, then stopping with a send not yet collected
        self.changed = {}  # wid -> ms the state first read done or idle
        self.seen: dict[str, dict[str, Any]] = {}  # wid -> {t: stop t, first: ms first seen, text, lag}; a flushed transcript is read once per stop record, a lagging one each poll
        self.kinds = {}  # wid -> (stop t, transcript size, stop_turn kind): one transcript read per stop record and size
        self.skipped, self.held = {}, {}  # wid -> t of a stop record that ended an earlier turn; wid -> (t, ms first seen) of one that ended a notification turn
        self.probed = {}  # wid -> ms its agent was last probed for existence
        self.drift_checked: set[str] = set()  # workers whose pane gave a final answer on a bare resume (#1587)
        self.drift_at: dict[str, float] = {}  # wid -> ms of its last unknown answer; rechecked after PROBE_MS
        self.idle_bg = set()  # workers whose IDLE-BG line this call printed
        self.vanished, self.vanish_told = {}, set()  # wid -> ms its remote name was first missing from its machine's listing; workers whose machine was skipped (#1292)

    def step(self, states: dict[str, Any], listed: bool, clock: Callable[[], float], results: list[dict[str, Any]]) -> None:  # one poll of this run's pending workers; finished ones go to RESULTS
        sd, pending, changed, seen, kinds = self.sd, self.pending, self.changed, self.seen, self.kinds
        skipped, held, probed, idle_bg = self.skipped, self.held, self.probed, self.idle_bg
        if any(fs.load(sd)["workers"].get(x, {}).get("machine") for x in pending):  # remote workers are listed by their own machine; None: unreachable, never dead
            states = {**states, **_remote().states(sd)}
        now = clock()
        stops = wire._stops(sd)  # one metrics read per poll
        agents: list[dict[str, Any]] | None = None  # Herdr's agent list, read at most once per step (#1587)
        for wid in list(pending):
            w = fs.load(sd)["workers"].get(wid, {})
            if _collected(sd, wid, w):  # another wait took the report: nothing new to return
                pending.remove(wid)
                continue
            if w.get("state") == "stopped":  # finish_stopping retired it while this wait ran: no report is coming, end the wait on it
                label = w.get("task") or w.get("last_task") or wid
                print(f"{wid} {label} STOPPED (its t3-stop interrupt landed; no report)")
                results.append({"id": wid, "task": label, "status": "STOPPED", "report": "", "source": "t3", "findings": 0})
                pending.remove(wid)
                continue
            if w.get("role") == "layer":  # a shell pane: its exit file tells, herdr has no agent state for it
                r = fleet_layer.result(sd, wid, w)
                if r is not None:
                    if not _take(sd, wid, w):
                        pending.remove(wid)
                        continue
                    results.append(_finish_layer(sd, wid, w, r))
                    pending.remove(wid)
                continue
            st, lw = wb.lookup(states, listed or bool(w.get("machine")), sd, wid, w)  # herdr lists agents by name, T3 by thread; a remote worker's state came from its own machine
            rec = wire.latest_stop(sd, wid, int(w.get("sent") or 0), stops)
            label = (w.get("task") or wid).split(",")[0]
            if rec is None and w.get("machine"):  # a pane missing from a reachable machine for VANISH_MS: placement skips that machine (#1292); None is unreachable, never counted
                nm = fs.name_of(sd, wid, w)
                if nm not in states:
                    first = self.vanished.setdefault(wid, now)
                    if now - first >= VANISH_MS and wid not in self.vanish_told:
                        self.vanish_told.add(wid)
                        try:
                            from superlite.fleet import placement as fleet_placement
                            print(fleet_placement.skip_gone(wire.run_of(w) or sd, w["machine"], [wid]), file=sys.stderr)
                        except Exception:
                            pass
                else:
                    self.vanished.pop(wid, None)
            if rec is not None and rec.get("transcript"):
                if skipped.get(wid) == rec["t"]:  # a stop record that ended an earlier turn: not read again
                    rec = None
                else:
                    try:
                        size = os.stat(rec["transcript"]).st_size
                    except OSError:
                        size = -1
                    kc = kinds.get(wid)  # the kind is read again only when the stop record or the transcript size changed
                    if kc is None or kc[:2] != (rec["t"], size):
                        kc = kinds[wid] = (rec["t"], size, stop_turn(rec["transcript"], rec["t"]))
                    kind = kc[2]
                    if kind == "after":  # a send landed after this stop: it answers an earlier turn
                        skipped[wid] = rec["t"]
                        rec = None
                    elif kind == "note":
                        nf = held.get(wid)
                        if nf is None or nf[0] != rec["t"]:
                            nf = held[wid] = (rec["t"], now)
                        if now - nf[1] < NOTE_MS:  # a queued send may still land in the transcript
                            continue
            if wire.waiting_bg(rec) and st == "blocked":  # the pane shows a dialog: BLOCKED-UI, never the paused text's status (#1180)
                rec = None
            elif wire.waiting_bg(rec) and not fleet_remote_account.signed_out_stop(rec):  # the turn ended on its own background work: no answer yet, a newer stop record follows (#1180)
                if _asks_main(w):  # a lead's question needs main now; its background work's notification starts a later turn
                    if _take(sd, wid, w):
                        assert rec is not None  # waiting_bg(None) is False
                        tr = rec.get("transcript")
                        results.append(_finish(sd, wid, w, report_text(tr) if tr else rec.get("last", ""), "transcript", bg=True))
                    pending.remove(wid)
                    continue
                assert rec is not None  # waiting_bg(None) is False
                tr = rec.get("transcript")
                if bg_released(rec, st, now):  # a complete report held this long is the answer (#1366)
                    if _take(sd, wid, w):
                        assert tr is not None  # bg_released is False without a transcript
                        results.append(_finish(sd, wid, w, report_text(tr), "transcript", bg=True))
                    pending.remove(wid)
                    continue
                if wid not in idle_bg:
                    idle_bg.add(wid)
                    cmd = _bg_command(sd, wid, w)
                    print(f"{wid} {w.get('task') or wid} IDLE-BG (its turn ended while its own background work runs{': ' + cmd if cmd else ''}; waiting for that work's notification, or {BG_MS // 60000} min for a complete report)")
                if lw and st is None and _probe_dead(sd, wid, w, now, probed):  # listed workers exist
                    results.append(_dead(sd, wid, w))
                    pending.remove(wid)
                continue
            if rec is not None:
                sn = seen.get(wid)
                if sn is None or sn["t"] != rec["t"]:  # a newer stop record resets
                    fresh: dict[str, Any] = {"t": rec["t"], "first": now, "text": "", "lag": True}
                    sn = seen[wid] = fresh
                if sn["lag"]:  # read once per stop record, again only while the transcript lags
                    tr = rec.get("transcript")
                    text = (report_text(tr) if tr else "") or ("" if tr else rec.get("last", ""))
                    sn["text"], sn["lag"] = text, bool(tr) and _lags(text, rec.get("last", ""), label)
                    if sn["lag"] and now - sn["first"] >= READ_MS:  # the window is over: the cut line is no report
                        if not _take(sd, wid, w):
                            pending.remove(wid)
                            continue
                        assert tr is not None  # sn["lag"] is False without a transcript
                        results.append(_finish(sd, wid, w, text, "transcript", tail=_pane_tail(sd, wid, w), cut=(tr, rec.get("last", ""))))
                        pending.remove(wid)
                        continue
                    if sn["lag"]:  # keep re-reading; neither the blocked screen nor the settle fallback applies to a turn that has a stop record
                        continue
            if rec is None and wid not in self.drift_checked and not w.get("machine") and wb.of_worker(w) == "herdr" and (w.get("launch") or {}).get("argv") and now - self.drift_at.get(wid, -PROBE_MS) >= PROBE_MS:  # no report: Herdr may have resumed the session without the launch argv; the pane comes from Herdr's agent list; unknown is rechecked every PROBE_MS (#1587)
                if agents is None:  # one agent list per step
                    try:
                        agents = hc.agents()
                    except hc.HerdrError:
                        agents = []
                name = fs.name_of(sd, wid, w)
                pane = next((x.get("pane_id") for x in agents if x.get("name") == name), None)
                gone = _drift(pane, w["launch"]["argv"]) if pane else []  # an unlisted worker is not checked
                if pane:
                    if gone is None:
                        self.drift_at[wid] = now
                    else:
                        self.drift_checked.add(wid)
                if gone:
                    print(f"{wid} {label} RESUMED (Herdr resumed its session without its launch argv: missing {', '.join(gone)}); run sl fleet restore --plan {sd}")
                    results.append({"id": wid, "task": label, "status": "RESUMED", "report": "", "source": "herdr", "findings": 0})
                    pending.remove(wid)
                    continue
            text = seen[wid]["text"] if rec is not None else ""
            reported = rec is not None and fleet_report.parse(text, label)["status"] != "UNKNOWN"
            ended = rec is not None and not reported and (st in ("done", "idle") or (st not in ("working", "blocked") and now - seen[wid]["first"] >= wire.SETTLE_MS))
            if reported or ended:  # a stop record ends the wait in any herdr state once it holds a status
                if ended and fleet_remote_account.signed_out_stop(rec):  # a sign-in error ends the turn: BLOCKED-UI, never an ask (#1108)
                    if not w.get("machine"):
                        panes.mark_signed_out(sd, w.get("account") or "")
                    results.append(_blocked(sd, wid, w, signed_out=True))
                    pending.remove(wid)
                    continue
                if ended and _ask(sd, wid, w, rec["t"]):  # asked once: the worker is busy again
                    seen.pop(wid, None)
                    changed.pop(wid, None)
                    continue
                if not _take(sd, wid, w):
                    pending.remove(wid)
                    continue
                results.append(_finish(sd, wid, w, text, "transcript", None if reported else _pane_tail(sd, wid, w)))
                pending.remove(wid)
            elif st == "blocked":
                results.append(_blocked(sd, wid, w))
                pending.remove(wid)
            elif st in ("done", "idle"):
                changed.setdefault(wid, now)
                if now - changed[wid] >= wire.SETTLE_MS:
                    try:
                        if wb.of_worker(w) != "herdr":
                            text = wb.for_worker(w, hc).read(sd, wid, w, SCREEN_LINES, "recent")
                        else:
                            with wire._on(w.get("machine")):
                                text = hc.read_screen(fs.name_of(sd, wid, w), SCREEN_LINES, "recent")
                    except hc.HerdrError as e:
                        text = f"(no screen: {e})"
                    if accounts.sign_in_screen(text):  # a signed-out account: never DONE, never an ask typed into the code prompt
                        results.append(_blocked(sd, wid, w, text))
                        pending.remove(wid)
                        continue
                    late, why = turn_report(sd, wid, w)  # the transcript first: a turn whose stop record is missing (#1180), a screen that lost its start (#1366)
                    unread = fleet_report.parse(text, label, allow_json=False)["status"] == "UNKNOWN"
                    if late:
                        if _take(sd, wid, w):
                            results.append(_finish(sd, wid, w, late, "transcript"))
                        pending.remove(wid)
                        continue
                    asked = _ask(sd, wid, w) if unread else None
                    if asked:
                        seen.pop(wid, None)
                        changed.pop(wid, None)
                        continue
                    if not _take(sd, wid, w):
                        pending.remove(wid)
                        continue
                    results.append(_finish(sd, wid, w, "", "screen", tail=text, screen_why=why) if asked is False else _finish(sd, wid, w, text, "screen", screen_why=why))
                    pending.remove(wid)
            else:
                changed.pop(wid, None)
                if lw and rec is None and st is None and _probe_dead(sd, wid, w, now, probed):  # listed workers exist; probe an unlisted one every PROBE_MS
                    results.append(_dead(sd, wid, w))
                    pending.remove(wid)


@contextlib.contextmanager
def _prefixed(run: Path | None) -> Generator[None]:  # RUN not None: each line printed inside starts "<RUN>: ", also when the block raises
    if run is None:
        yield
        return
    buf = _io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            yield
    finally:
        for line in buf.getvalue().splitlines():
            print(f"{run}: {line}")


def wait_runs(sds: Sequence[str | Path], ids: list[str] | None, timeout_ms: float, poll_s: float = 2.0, clock: Callable[[], float] | None = None, any_: bool = False, wave: bool = False, tests: Sequence[str | Path] | None = None, pids: list[int] | None = None, task_ids: bool = False) -> list[dict[str, Any]]:
    distinct = {}  # resolved run folder -> the path as given
    for sd in sds:
        distinct.setdefault(Path(sd).resolve(), Path(sd))
    many = len(distinct) > 1  # one run: no prefix, no `run` key
    if many and ids is not None:
        raise ValueError("worker ids need one run: ids repeat across runs")
    if not (ids or tests or pids):  # no id, test summary or pid: when every run has nothing pending, say why and end (#1569)
        idle = [idle_lines(x) for x in distinct.values()]
        if idle and all(idle):
            for x, ls in zip(distinct.values(), idle):
                for ln in ls:
                    print(f"{x}: {ln}" if many else ln)
            return []
    clock = clock or wire.now_ms
    runs = [_Run(sd, ids) for sd in (distinct if many else distinct.values())]
    results = []
    tp = [Path(t).absolute() for t in tests or []]  # test summaries still awaited
    pp = list(dict.fromkeys(pids or []))  # processes still awaited, each once
    start = clock()
    while any(r.pending for r in runs) or tp or pp:
        states, listed = wb.states([run.sd for run in runs], hc)  # one herdr call per poll for all runs, T3 only for a run with a T3 worker
        for run in runs:
            before = len(results)
            with _prefixed(run.sd if many else None):
                run.step(states, listed, clock, results)
                if any(x.get("state") == "stopping" for x in fs.load(run.sd)["workers"].values()):  # a pending t3-stop interrupt: finish it once its thread is idle or gone
                    for line in finish_stopping(run.sd):
                        print(line)
            if many:
                for r in results[before:]:
                    r["run"] = str(run.sd)
        for tpath in list(tp):
            r = test_result(tpath)
            if r is not None:
                results.append(r)
                tp.remove(tpath)
        for pid in list(pp):
            r = pid_result(pid)
            if r is not None:
                results.append(r)
                pp.remove(pid)
        busy = [f"{run.sd}:{wid}" if many else wid for run in runs for wid in run.pending]
        if not busy and not tp and not pp:
            break
        rest = " ".join(busy + [f"tests:{t}" for t in tp] + [f"pid:{p}" for p in pp])
        if (any_ and results) or (wave and any(wave_failure(r) for r in results)):  # the first finisher (any_) or failure (wave) ends the round; the rest stay busy
            print("BUSY " + rest + _reported(results))
            break
        if timeout_ms and clock() - start >= timeout_ms:  # a 0 timeout waits without a limit
            print("TIMEOUT " + rest + _reported(results))
            for run in runs:
                with _prefixed(run.sd if many else None):
                    _lead_lines(run.sd, run.pending, task_ids)
            break
        wire.sleep(poll_s)
    return results


def wait(sd: str | Path, ids: list[str] | None, timeout_ms: float, poll_s: float = 2.0, clock: Callable[[], float] | None = None, any_: bool = False, wave: bool = False, tests: Sequence[str | Path] | None = None, pids: list[int] | None = None, task_ids: bool = False) -> list[dict[str, Any]]:
    return wait_runs([sd], ids, timeout_ms, poll_s, clock=clock, any_=any_, wave=wave, tests=tests, pids=pids, task_ids=task_ids)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("send")
    sp.add_argument("wid")
    sp.add_argument("tasks", nargs="*")
    sp.add_argument("--text")
    sp.add_argument("--brief")
    sp.add_argument("--label", default="")
    sp.add_argument("--full", action="store_true")
    sp.add_argument("--plan")
    sp.add_argument("--sl", default=str(HERE / "sl"))
    sp.add_argument("--root", default=str(HERE.parents[2]))
    kp = sub.add_parser("keys")
    kp.add_argument("wid")
    kp.add_argument("keys", nargs="+")
    kp.add_argument("--plan")
    stp = sub.add_parser("stopped")
    stp.add_argument("wid")
    stp.add_argument("--sd", required=True)
    stp.add_argument("--t", type=int)
    stp.add_argument("--bg", action="store_true")
    stp.add_argument("--plan", help="accepted and ignored (#336)")
    wp = sub.add_parser("wait")
    wp.add_argument("--timeout", default="540000")
    wp.add_argument("--poll", type=float, default=2.0)
    wp.add_argument("--plan", action="append")  # repeatable: one run each (#1251)
    wp.add_argument("--any", action="store_true")
    wp.add_argument("--wave", action="store_true")
    wp.add_argument("--tests", action="append")
    wp.add_argument("--pid", action="append", type=int, metavar="N", help="also wait until process N is gone (POSIX; repeatable)")
    wp.add_argument("--task-ids", action="store_true")  # every id in a lead's progress line (#1453)
    wp.add_argument("ids", nargs="*")
    a = ap.parse_args(argv)
    t_ms = 0
    if a.cmd == "stopped":  # the hook calls this: it never fails
        try:
            stopped(a.sd, a.wid, a.t if a.t is not None else wire.now_ms(), a.bg)
        except Exception:
            pass
        return 0
    if a.cmd == "wait":  # before any state or herdr call
        if a.any and a.wave:
            print("error: --any and --wave exclude each other", file=sys.stderr)
            return 2
        if a.pid and any(p <= 0 for p in a.pid):
            print("error: --pid takes a process id above 0", file=sys.stderr)
            return 2
        if a.pid and not _posix():
            print("error: --pid needs a POSIX system", file=sys.stderr)
            return 2
        try:
            t_ms = parse_timeout(a.timeout)
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        if str(a.timeout).strip().isdigit() and 0 < int(a.timeout) < 1000:
            print(f"note: --timeout {a.timeout} read as {a.timeout} s; bare values of 60000 and more are ms", file=sys.stderr)
        if t_ms == 0:
            print("note: --timeout 0 waits without a limit; run it as a background command (a foreground Bash call ends at 600000 ms)", file=sys.stderr)
    sds: list[Path] = []
    many = False
    if a.cmd == "wait":
        sds = [state.resolve(p) for p in a.plan or [] if p] or [state.resolve()]
        many = len({Path(x).resolve() for x in sds}) > 1
        if many and a.ids:
            print("error: worker ids need one --plan: ids repeat across runs (#1251)", file=sys.stderr)
            return 2
        sd = sds[0]
    else:
        sd = state.resolve(a.plan) if getattr(a, "plan", None) else state.resolve()
    try:
        if a.cmd == "send" and sum([bool(a.tasks), a.text is not None, a.brief is not None]) > 1:  # before any herdr call or file check
            print("error: send takes task ids, --text or --brief, not two of them", file=sys.stderr)
            return 2
        if a.cmd == "send" and a.full and a.brief is None:
            print("error: --full needs --brief", file=sys.stderr)
            return 2
        if a.cmd in ("send", "keys") and (why := _refusal(sd, a.wid)):  # before any herdr call
            print(why, file=sys.stderr)
            return 2
        if a.cmd == "keys":
            with wire._on(wire.machine_of(sd, a.wid)):
                hc.send_keys(fs.worker_name(sd, a.wid), a.keys)
            print(f"{a.wid} keys sent")
        elif a.cmd == "wait":
            if many:
                wait_runs(sds, a.ids or None, t_ms, a.poll, any_=a.any, wave=a.wave, tests=a.tests, pids=a.pid, task_ids=a.task_ids)
            else:
                wait(sd, a.ids or None, t_ms, a.poll, any_=a.any, wave=a.wave, tests=a.tests, pids=a.pid, task_ids=a.task_ids)
        elif a.text is not None:
            send_text(sd, a.wid, a.text)
        elif a.brief:
            if not Path(a.brief).is_file():  # before any prompt
                print(f"error: brief not found: {Path(a.brief).resolve()}", file=sys.stderr)
                return 2
            w = fs.load(sd)["workers"][a.wid]  # KeyError for an unknown worker
            role = w.get("role") or "implementer"
            if a.full and role != "final-reviewer":  # before any prompt
                print(f"error: --full is for a final-reviewer worker ({a.wid} is {role})", file=sys.stderr)
                return 2
            from superlite.fleet import roles as fleet_roles  # noqa: E402
            why = [brief_refusal(sd, a.brief, role, local=wire.machine_of(sd, a.wid) is None)]  # every refusal, before any prompt (#1024, #1363)
            if role != "lead":
                why.append(report_refusal(sd, a.brief, a.label or Path(a.brief).stem, state.project(sd)))
            if role == "research":
                why.append(_output_refusal(sd, a.wid, w, a.brief))
            if any(why):
                print("\n".join([*filter(None, why), fleet_roles.BRIEF_RULES]), file=sys.stderr)
                return 2
            text = Path(a.brief).read_text(encoding="utf-8", errors="replace")
            for line in fleet_roles.brief_warnings(text, role, fleet_roles.argv_rules((w.get("launch") or {}).get("argv") or [])[1], sd=sd):
                print(line, file=sys.stderr)
            preface = fleet_roles.checker_preface(text) if role == "checker" else ""
            send_brief(sd, a.wid, a.brief, a.label, a.full, preface=preface)
        elif not a.tasks:
            print("error: send needs task ids, --text or --brief", file=sys.stderr)
            return 2
        else:
            send(sd, str(pt.resolve_plan(a.plan)) if a.plan else nt.default_plan(), a.wid, a.tasks, a.sl, a.root)
    except KeyError as e:
        print(f"error: unknown worker or task {e}", file=sys.stderr)
        return 2
    except pt.PlanError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except hc.HerdrError as e:
        if a.cmd == "send" and getattr(e, "code", "") == "send_pending":  # the same label is still out (#1293)
            print(f"error: {e.message}", file=sys.stderr)
            return 2
        if a.cmd in ("send", "keys") and getattr(e, "code", "") == "agent_not_found":  # the agent is gone: mark it, say so
            panes.mark_dead(sd, a.wid)
            print(_refusal(sd, a.wid), file=sys.stderr)
            return 2
        print(f"error: {e}", file=sys.stderr)
        return 1 if a.cmd != "wait" else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
