#!/usr/bin/env python3
"""Backlog runner (phase 3): start batch leads, wait for them, answer an escalated lead.

    backlog_run.py start [B ...] [--cap N] [--model opus] [--config NAME] [--room-wait S] [--retry 300]
    backlog_run.py wait [--timeout 21600] [--poll 10] [--window 0]
    backlog_run.py run [--timeout 43200] [--poll 10] [--cap N] [--model M] [--config NAME] [--machine-wait 100] [--over-limit] [--retry 300] [--drain]
    backlog_run.py answer B --file F        (F = {"answers": {question: answer}, "by": "user"|"main"|{question: ...}})
    backlog_run.py tell B --text T          (send main's text to the running lead of B)

A `run end:` output also names a stored standing note and the command that clears it (#777).
`run` starts, waits and starts again until a batch needs main (needs_decision, parked, a fatal start refusal) or nothing runs; while a startable batch only lacks a slot it holds and retries, and `run --drain` starts nothing and ends after the last running lead or on needs_decision (#1365); `wait --window S` keeps collecting ends for S seconds after the first (#673). `start --room-wait S B ...` retries the ids refused only for a free slot every --retry s for up to S s (#1365). `start` takes several ids: each refusal prints BLOCKED, the others start. A lead that does not start prints `BLOCKED: B lead did not start; ...` after its spawn's own line, sets exit 2 and the batches after it still start (#551). Each lead worktree gets a copy of the main
checkout's `.superlite/test-cmd.json` before its brief, unless it already has one (#334); the copied bytes are recorded in `.superlite/test-cmd.seeded` so an unedited copy follows the main checkout's file, and a lead brief gets one `Test command:` line when the copy and the main file differ (#638). A lead whose stop text holds no
Status line is re-prompted once (`reprompted`; a planning lead's re-prompt names `DONE planned: <plan path>`), then parked. A running lead with no stop record, no shell child process, no session-file write, no ship lock and no unanswered question for lead.idle_minutes (IDLE_MIN, 10; 0 is off) is re-prompted once (`idle_reprompted`, `idle_at`), then parked after a second idle period (#769). A question.json is cut to the limits (header, label,
description; each cut is reported as `shortened:`); one still invalid is sent back to the lead once
(`question_reprompted`), then parked. A stop record whose transcript lags (blank, or
without the status its `last` holds) is re-read for fleet_io.READ_MS, then parked "(transcript unread)".
A lead whose brief Herdr refuses (after send_brief's one resend on a stall) is stopped and its batch keeps its state (BLOCKED line, exit 2).
A resumed batch's lead brief ends with the worktree state (commits, uncommitted files, answers already given).
`wait` tells a live lead once when the Herdr panes of its fleet workers stay gone for GONE_MS (a crash), and flags it; a worker counts only while it holds an unreported task, and a remote worker is listed by its own machine, an unreachable one never gone (#996).
`answer` takes one answer rule (backlog_answer, #586): a label, a label plus a note, or free text up to 2000 characters. `_shipped` also runs for a batch without lead or worktree (`ship B done` on a planned batch, #585).
`remove_worktree` is the git-only worktree and branch removal (a PR head gets `-D`, #589); `_shipped(push=False)` uses it, never maxapp. A failed cleanup line carries git's error and the core.bare cause and is stored as the batch's `cleanup_owed`. `start` blocks a batch whose worktree.ensure raises or gives the main checkout.
`sync_main` fast-forwards the main checkout to origin's default branch when it is on that branch, clean and behind, or moves a detached ancestor with `git checkout --detach` (cmd_plan calls it, #590); `sync_after_ship` does the same after each shipped batch (#1688). A bisect, rebase or merge in progress, a dirty tree and local commits are never moved: one `sync:` line names each skip.
`run_end` turns main's fleet off when every batch is shipped or parked and only stopped workers remain, or names `sl fleet off` while a worker lives; every `wait` exit but TIMEOUT appends its line (#590). It stays silent while a resumable batch is left and names each parked batch whose from-main ship holds or waits for the ship lock (#1365). While another run's worker in the same session fleet lives, the fleet stays on and the ended run only leaves it (#1459).
`start` starts no batch below the free-disk floor (trees.disk_gate, SUPERLITE_DISK_FLOOR_GB): it prints `BLOCKED: waiting for disk: ...` per batch, which keeps its state, and a warn level prints one line (#672). The ship cleanup shuts down and deletes every simulator the lead listed in `.superlite/simulators.txt` and records the ones it could not as the batch's `simulators_owed` (#672).
`start` lets two batches share a file both list in `append_only` (#602). Exit 0 done, 2 refused, 3 BLOCKED. Fleet modules are imported inside functions so tests can swap them.
"""
from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
import os
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Container, Iterable, Mapping, Sequence
    from types import ModuleType

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import backlog_answer as ba  # noqa: E402
import backlog_brief as bb  # noqa: E402 | imported here, so a test's stub of lead_brief in sys.modules leaves cut_note and summary real
import backlog_checks as bc  # noqa: E402
import backlog_state as bs  # noqa: E402
import testcmd  # noqa: E402
import usage_limits  # noqa: E402
import run_config  # noqa: E402
import experiment  # noqa: E402

ACTIVE = ("running", "needs_decision")
STATUS = re.compile(r"\bStatus:\s*\**\s*(DONE_WITH_CONCERNS|DONE|NEEDS_DECISION|NEEDS_CONTEXT|BLOCKED)\b", re.I)
NO_CHANGE = re.compile(r"(?i)\bStatus:\s*\**\s*DONE\**\s+no[- ]change\s*:\s*(\S[^\n]*)")
PLANNED = re.compile(r"(?i)\bStatus:\s*\**\s*DONE\**\s+planned\s*:\s*`?([^\s`]+)")
CTRL = re.compile(r"[\x00-\x1f\x7f]")
REASON_MAX = 2000  # characters of a parked or no-change reason kept whole
REPROMPT = ("superlite: your last turn ended without a status line. Go on with the batch; end your turn only with "
            "Status: DONE, DONE_WITH_CONCERNS, NEEDS_CONTEXT or BLOCKED, or write .superlite/question.json and end with "
            "Status: NEEDS_DECISION.")
REPROMPT_PLAN = REPROMPT.replace("Status: DONE, ", "Status: DONE planned: <plan path>, DONE, ", 1)  # a planning lead's re-prompt (#732)
QUESTION_FIX = ("superlite: your .superlite/question.json is invalid: {errs}. Limits: 1 to 4 distinct questions, each question 1 to 300 "
                "characters, a header of 1 to 12, 2 to 4 options with distinct labels of 1 to 60 and descriptions up to 200 "
                "(an over-long header, label or description is cut for you). Rewrite the file and end your turn with "
                "Status: NEEDS_DECISION.")

PLAN_FIX = ("superlite: your plan {plan} does not run: {errs}. Fix it (lint must pass and every task must own its files), "
            "then end your turn with Status: DONE planned: <plan path> again.")
ANSWER_MAIN = ("Main answered your question as AI orchestrator, not Max: read {af}; its by map names who answered each question "
               "(user: Max's decision, main: main's ruling); record each that way, then go on with the batch.")
ANSWERS_LINE = ("- Answers given mid-run: {names} in .superlite/ (also under Max's decisions or main's rulings above; each file's by "
                "names who answered; never ask them again)")
BG_LINE = ("- Background commands seen running before the park stopped the lead (each cut to 80 characters; the stop killed them): {cmds}. "
           "Check each one's state and output before you rerun any.")
STAMPED = ("Main ran `python3 scripts/test_layers.py stamp {layer}` in your worktree ({out}); bump sees it. "
           "Edit no file the {layer} layer covers from now on, or ask again.")
LIMIT_RESUME = ("superlite: the usage limit that stopped your last turn has reset. Go on with the batch from where you stopped; "
                "end your turn only with a Status line.")
NO_HEADROOM = ": no account with headroom; "  # the start refusal of a lead whose spawn found no account with headroom: a usage limit may clear it (#1692)
RESUME_MS = 60000  # a paused batch resumes this long after its reset
LAPSE_MS = 86400000  # an account with a lapsed subscription is skipped this long (#1864)
OWNER_WAIT_S = 10  # the stopped lead's session may take this long to end before the move parks (#1864)
LAPSED = ("Claude Code can't use your Claude subscription", "Claude Code can’t use your Claude subscription")
TELL = "superlite: main says (sl backlog tell): {text}"

CLEANUP = Path(".superlite") / "cleanup-cmd.json"
CLEANUP_TIMEOUT = 600
IDLE_MIN = 10  # minutes of silence before an idle lead is re-prompted (run config lead.idle_minutes overrides; 0 is off)
IDLE = ("superlite: backlog wait saw no stop event, no command running and no session-file write from you for {minutes} min. "
        "Go on with the batch where you left off; never end a turn while your workers run, and end your turn only with a Status line "
        "(Status: DONE, DONE_WITH_CONCERNS, NEEDS_CONTEXT or BLOCKED), or write .superlite/question.json and end with Status: NEEDS_DECISION. "
        "If every task is committed and your full suite is green, nothing is left to build: go on to the finish your brief names "
        "(the final review, sl finish --plan .superlite, the full run its stamp: line names, then sl backlog ship {bid} lock, bump and merge).")
SHELLS = ("sh", "bash", "zsh", "dash", "fish", "ksh", "tcsh", "csh")
GONE_MS = 30000
GONE = ("superlite: the Herdr panes of your fleet workers {ids} are gone (a crash?), so their tasks will never report. "
        "Run `{sl} fleet stop {ids} --plan .superlite`, then dispatch their unfinished tasks again.")


def _root() -> Path:
    return bs.main_root(Path.cwd())


def _now_ms() -> int:
    return int(time.time() * 1000)


def _run(cmd: Sequence[str], cwd: str | Path) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
    except OSError as e:
        return 127, str(e)
    return r.returncode, (r.stdout + r.stderr).strip()


def _ctrl(s: str) -> bool:
    return any(_bad(c) for c in s)


def _bad(c: str) -> bool:
    return (ord(c) < 32 and c not in "\n\t") or ord(c) == 127


def _clean(t: str) -> str:
    return "".join("?" if _bad(c) else c for c in t)[:120]


LEDGER_COMMIT = re.compile(r"^- commit ([A-Z]{1,3}\d+[A-Za-z]?) (\S+) (.*)$")
REVIEW_ROLES = ("package-reviewer", "final-reviewer")


def _json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError, RecursionError):
        return None


def _progress_lines(sd: Path) -> list[str]:
    """What the parked lead already did: checkpoints, reviews, the last full run and the steps left (#829)."""
    done: dict[str, str] = {}
    try:
        for ln in (sd / "progress.md").read_text(encoding="utf-8", errors="replace").splitlines():
            m = LEDGER_COMMIT.match(ln)
            if m:
                done[m.group(1)] = f"{m.group(1)} {m.group(2)} {m.group(3).strip()}"  # last line per task wins, first-seen order
    except OSError:
        pass
    shown = [_clean(x) for x in list(done.values())[:5]]
    more = f" (+{len(done) - 5} more)" if len(done) > 5 else ""
    lines = ["- Checkpointed tasks (ledger .superlite/progress.md; hidden checkpoints are not in the commits above): "
             + str(len(done)) + (": " + "; ".join(shown) + more if done else "")]
    reps = []
    for f in (sd / "fleet" / "reports").glob("*.json"):
        d = _json(f)
        if not isinstance(d, dict) or d.get("role") not in REVIEW_ROLES:
            continue
        try:
            mt = f.stat().st_mtime
        except OSError:
            continue
        reps.append((mt, f.name, d))
    reps.sort(key=lambda r: (r[0], r[1]))  # oldest first
    items = [_clean(f"{d.get('label', '?')} {d.get('status', '?')} ({d['role']})") for _, _, d in reps[-5:]]
    earlier = f"(+{len(reps) - 5} earlier); " if len(reps) > 5 else ""
    lines.append("- Reviews (.superlite/fleet/reports): " + str(len(reps)) + (": " + earlier + "; ".join(items) if reps else ""))
    full, label = None, ".superlite/test-summary-full.json"
    if (sd / "test-summary-full.json").is_file():
        full = _json(sd / "test-summary-full.json")
    else:
        cand = _json(sd / "test-summary.json")
        if isinstance(cand, dict) and cand.get("mode") == "full":
            full, label = cand, ".superlite/test-summary.json"
    green = False
    shown_run = "none"
    if isinstance(full, dict) and isinstance(full.get("passed"), int) and isinstance(full.get("failed"), int):
        shown_run = f"{full['passed']} passed, {full['failed']} failed"
        green = full["failed"] == 0 and full["passed"] > 0
    lines.append(f"- Last full run ({label}): {shown_run}")
    finals = [d for _, _, d in reps if d["role"] == "final-reviewer"]
    st = str(finals[-1].get("status", "")) if finals else ""
    approved = st.startswith("APPROVED") and not st.startswith("APPROVED (partial")
    left = [x for x, need in (("final review", not approved), ("full suite", not green), ("ship", True)) if need]
    lines.append("- Steps left after the park: " + ", ".join(left))
    return lines


def _resume_state(batch: dict[str, Any], wt: Path, branch: str) -> list[str]:
    cut = _clean
    rc, ref = _run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], wt)
    base = ref.split("/", 1)[1] if rc == 0 and "/" in ref else "main"
    out = [f"Previous lead {batch['lead']}: parked ({_clean(' '.join(str(batch['reason']).split()))}); its work stays in this worktree. "
           "Read it before you plan; keep, finish or drop each part on purpose:"]
    rc, log = _run(["git", "log", "--format=%h %s", f"origin/{base}..HEAD"], wt)
    lines = [cut(x) for x in log.splitlines() if x.strip()] if rc == 0 else []
    more = f" (+{len(lines) - 5} more)" if len(lines) > 5 else ""
    head = f"- Commits on {branch} not on origin/{base}: "
    out.append(head + (f"{len(lines)}" + (": " + "; ".join(lines[:5]) + more if lines else "") if rc == 0 else "unknown (git log failed)"))
    rc, st = _run(["git", "status", "--short"], wt)
    files = [cut(x.strip()) for x in st.splitlines() if x.strip()] if rc == 0 else []
    more = f" (+{len(files) - 10} more)" if len(files) > 10 else ""
    out.append("- Uncommitted files: " + (f"{len(files)}" + (": " + ", ".join(files[:10]) + more if files else "") if rc == 0 else "unknown (git status failed)"))
    out.extend(_progress_lines(wt / ".superlite"))
    names = [x.name for x in sorted((wt / ".superlite").glob("answer-*.json"))]
    if names:
        out.append(ANSWERS_LINE.format(names=", ".join(names)))
    if batch.get("bg_at_park"):
        out.append(BG_LINE.format(cmds="; ".join(f"`{cut(str(c))[:80]}`" for c in batch["bg_at_park"])))
    return out


def _holds_task(w: dict[str, Any]) -> bool:
    if not w.get("task") or w.get("state") not in ("busy", "blocked"):
        return False
    sent = w.get("sent")
    return not (sent and int(w.get("collected") or 0) == int(sent))  # a taken report holds no task


def _gone(p: Path, sd: Path, b: dict[str, Any], states: Mapping[str, object]) -> list[str]:
    import fleet_io
    import fleet_state
    lsd, bid = Path(b["worktree"]) / ".superlite", b["id"]
    old = b.get("gone_seen") or {}
    done = list(b.get("gone_workers") or [])
    now = _now_ms()
    seen = {}
    fstate: dict[str, Any] = fleet_state.load(lsd)
    cands = {wid: w for wid, w in fstate.get("workers", {}).items() if _holds_task(w) and w.get("role") != "layer" and wid not in done}
    remote: dict[str, Any] = {}  # set below whenever a worker has a machine
    if any(w.get("machine") for w in cands.values()):  # one listing per call, asked of the workers' own machines, no sync
        import fleet_remote_worker
        remote = fleet_remote_worker.states(lsd, sync=False)
    for wid, w in cands.items():
        listed = states if not w.get("machine") else remote
        if fleet_state.name_of(lsd, wid, w) not in listed:
            seen[wid] = old.get(wid, now)
    due = [wid for wid, t in seen.items() if now - t >= GONE_MS]
    keep = {wid: t for wid, t in seen.items() if wid not in due}
    if keep != old or due:
        bs.update(p, lambda d: bs.batch(d, bid).update({"gone_seen": keep, "gone_workers": done + due}))
    if not due:
        return []
    ids = " ".join(due)
    rc = fleet_io.main(["send", b["lead"], "--text", GONE.format(ids=ids, sl=HERE / "sl"), "--plan", str(sd)])
    out = [f"{bid} worker panes gone: {ids}; lead {b['lead']} " + ("not told (send failed)" if rc else "told")]
    by = {}
    for wid in due:
        m = cands[wid].get("machine")
        if m:
            by.setdefault(m, []).append(wid)
    for m, wids in by.items():
        try:
            import fleet_placement  # lazy
            out.append(fleet_placement.skip_gone(lsd, m, wids))
        except Exception:
            pass
    return out


def _lead_pid(sid: str, wt: Path) -> int | None:
    import state
    try:
        lines = (state.home() / "sessions" / sid).read_text(encoding="utf-8").splitlines()
        if len(lines) > 1 and lines[1].strip().isdigit():
            return int(lines[1].strip())
    except OSError:
        pass
    own = json.loads((wt / ".superlite" / "fleet.json").read_text(encoding="utf-8"))
    pid = own.get("owner_pid")
    return pid if own.get("owner_session") == sid and isinstance(pid, int) else None


def _probe(sd: Path, data: dict[str, Any], b: dict[str, Any], states: dict[str, Any]) -> int | None:
    import fleet
    import fleet_io
    import fleet_state
    import machine_load
    import run_config
    import ship_lock
    wt = Path(b["worktree"])
    lim = (run_config.active(wt / ".superlite").get("lead") or {}).get("idle_minutes")
    lim = IDLE_MIN if lim is None else int(lim)
    if lim <= 0 or _unanswered(b):
        return None
    held = ship_lock.holder(ship_lock.lock_path(data.get("repo", "")))
    if isinstance(held, dict) and held.get("batch") == b["id"]:
        return None
    if "rows" not in states:
        states["rows"] = fleet.hc.agents()
    row = next((r for r in states["rows"] if r.get("name") == b.get("agent")), None)
    fstate: dict[str, Any] = fleet_state.load(sd)
    w = fstate.get("workers", {}).get(b["lead"]) or {}
    sid = fleet.hc.session_of(row) if row else None
    if not row or not (sid or w.get("session")):
        return None
    sid = sid or w["session"]
    launch = w.get("launch") or {}
    cfg = Path((launch.get("env") or {}).get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    pd = cfg / "projects" / fleet_io.project_dir(launch.get("cwd") or b["worktree"])
    files = [pd / f"{sid}.jsonl", *(pd / sid).rglob("*.jsonl")]
    mt = [int(f.stat().st_mtime * 1000) for f in files if f.is_file()]
    if not mt:
        return None
    sil = _now_ms() - max(max(mt), int(b.get("since") or 0), int(b.get("idle_at") or 0))
    if sil < lim * 60000:
        return None
    pid = _lead_pid(sid, wt)
    if not pid:
        return None
    try:
        os.kill(pid, 0)
    except PermissionError:
        pass  # alive, another user's process
    except OSError:
        return None
    if any(pp == pid and Path(c.split()[0] if c.split() else "").name.lstrip("-") in SHELLS for _, pp, _, c in machine_load._ps()):
        return None
    return sil


def idle_silence(sd: Path, data: dict[str, Any], b: dict[str, Any], states: dict[str, Any]) -> int | None:
    """Silence in ms when the lead is idle (no shell child, no session-file write, no ship lock, no open question), else None; never raises."""
    try:
        return _probe(sd, data, b, states)
    except Exception:
        return None


def _idle(p: Path, sd: Path, data: dict[str, Any], b: dict[str, Any], states: dict[str, Any]) -> list[str]:
    sil = idle_silence(sd, data, b, states)
    if sil is None:
        return []
    import fleet_io
    bid, m = b["id"], sil // 60000
    out: list[str] = []
    if b.get("idle_reprompted"):
        _park(p, sd, data.get("repo", ""), b, f"idle {m} min after an idle re-prompt (no child process, no session-file write, no stop event)", out)
        return out
    bs.update(p, lambda d: bs.batch(d, bid).update({"idle_reprompted": True, "idle_at": _now_ms()}))
    if fleet_io.main(["send", b["lead"], "--text", IDLE.format(minutes=m, bid=bid), "--plan", str(sd)]):
        _park(p, sd, data.get("repo", ""), b, f"idle {m} min: re-prompt not delivered", out)
        return out
    return [f"{bid} idle {m} min: re-prompted"]


def _bg_at_park(sd: Path, lead: str) -> list[str]:  # the lead's background commands; [] for a remote, t3 or paneless lead and on any error (#1704)
    try:
        import fleet_state
        import fleet_waits
        w = fleet_state.load(sd)["workers"].get(lead) or {}
        if w.get("machine") or w.get("backend") == "t3" or not w.get("pane_id"):
            return []
        return [str(c) for c in fleet_waits.bg_commands(str(w["pane_id"]))]
    except Exception:
        return []


def _stop(sd: Path, lead: str) -> None:
    import fleet
    try:
        fleet.stop(sd, [lead])
    except (Exception, SystemExit):
        pass


def _unanswered(b: dict[str, Any]) -> bool:
    return any(not b.get("answers", {}).get(q["question"]) for d in b.get("decisions", []) for q in d.get("questions", []))


def _refuse(msg: str, code: int = 2) -> int:
    print(f"BLOCKED: {msg}")
    return code


def _pick(data: dict[str, Any], bids: list[str], cap: int, live: Mapping[str, object]) -> tuple[list[str], list[str]]:
    """-> (ids to start, refusal messages); a passed id counts as active for the later ids."""
    active = [x for x in data["batches"] if x["state"] in ACTIVE]
    ids: list[str] = []
    msgs: list[str] = []
    if not bids and cap < 1:  # cap 0: name the batch that waits for room (#1114)
        first = bs.startable(data, len(active) + 1)
        if first:
            return [], [f"no free slot for {first[0]} (cap {cap}); rerun once the cap: line shows room"]
    for bid in (list(dict.fromkeys(bids)) if bids else bs.startable(data, cap)):
        try:
            b = bs.batch(data, bid)
        except KeyError:
            msgs.append(f"unknown batch {bid}")
            continue
        if b["state"] not in ("planned", "parked"):
            msgs.append(f"{bid} is {b['state']}")
            continue
        wait = bs.waits_for(data, b)
        if wait:
            msgs.append(f"{bid} waits for {wait}")
            continue
        other = next((o for o in active if bc.serial_files(b, o)), None)
        if other:
            msgs.append(f"{bid} shares files with running {other['id']}")
            continue
        if _unanswered(b):
            msgs.append(f"{bid} has open decisions (sl backlog decide --print)")
            continue
        if len(active) >= cap:
            msgs.append(f"no free slot for {bid} (cap {cap}); sl backlog start {bid} --room-wait S waits for one")
            continue
        if b.get("agent") and b["agent"] in live:
            msgs.append(f"{bid} lead {b.get('lead', '')} is still running (sl backlog wait)")
            continue
        ids.append(bid)
        active.append(b)
    return ids, msgs


MACHINE = [("runner offline", re.compile(r"runner offline|offline runner", re.I)), ("GUI session", re.compile(r"GUI session", re.I)),
           ("login session", re.compile(r"login session", re.I)), ("WindowServer", re.compile(r"WindowServer", re.I))]


def machine_park_line(lines: Sequence[object]) -> str | None:
    """One `machine: ...` line naming the batches a round parked for a machine reason, else None."""
    by, ids = {}, []
    for ln in lines:
        m = re.match(r"(\S+) parked: (.*)", str(ln))
        label = m and next((n for n, r in MACHINE if r.search(m.group(2))), None)
        if label:
            by.setdefault(label, []).append(m.group(1))
            ids.append(m.group(1))
    if not by:
        return None
    parts = "; ".join(f"{n} parks {', '.join(v)}" for n, v in by.items())
    return f"machine: {parts}; fix the machine first, then sl backlog start {' '.join(ids)}"


def planned_path(text: object) -> str | None:  # the plan path of a `Status: DONE planned: <path>` line, else None
    m = PLANNED.search(str(text))
    return (str(m.group(1)).rstrip("*.,;)") or None) if m else None


def lead_phase(batch: dict[str, Any], rc: dict[str, Any]) -> str:  # "single", "plan" or "build"
    if run_config.build_lead(rc) is None:
        return "single"
    return "build" if batch.get("phase") == "build" and batch.get("plan") else "plan"


def plan_errors(wt: str | Path, plan: str) -> list[str]:  # why the plan does not run in wt; [] when it does
    wt = Path(wt)
    f = (wt / plan).resolve()
    if not f.is_file() or wt.resolve() not in f.parents:
        return [f"plan {plan} not found in the worktree"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_") and k != "SUPERLITE_STATE_DIR"}
    errs = []
    try:
        cp = subprocess.run([sys.executable, str(HERE / "plan_tools.py"), "lint", "--plan", str(f)], cwd=str(wt), env=env,
                            capture_output=True, text=True, timeout=300)
        if cp.returncode:
            tail = [x for x in (cp.stdout + "\n" + cp.stderr).splitlines() if x.strip()][-3:]
            errs.append(f"lint exit {cp.returncode}: {' / '.join(x.strip() for x in tail)}")
    except subprocess.TimeoutExpired:
        errs.append("lint timed out")
    except OSError as e:
        errs.append(f"lint did not run: {e}")
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return errs
    for m in re.finditer(r"(?m)^### (T\d+)\b[^\n]*\n(.*?)(?=^### |\Z)", text, re.S):
        own = re.search(r"(?m)^\*\*Owns:\*\*[ \t]*(.*)$", m.group(2))
        if not own or not re.search(r"[\w./-]+", own.group(1)):
            errs.append(f"{m.group(1)} owns no files")
    return errs


def _summaries(sd: str | Path, data: dict[str, Any], batch: dict[str, Any], backlog_brief: ModuleType) -> tuple[list[str], int]:  # (picked paths, count left out)
    shipped = []
    for x in data["batches"]:
        f = Path(sd) / "backlog" / f"{x['id']}.md"
        if x["state"] != "shipped" or not f.is_file():
            continue
        try:
            txt = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            txt = ""
        shipped.append({"id": x["id"], "path": str(f), "files": list(x.get("files") or []), "text": txt})
    picked, rest = backlog_brief.pick_summaries(batch, shipped)
    left: int = rest
    return list(picked), left


def _owned(sd: str | Path, starting: Container[str]) -> list[dict[str, Any]]:  # the open batches' files as stored now; the ids this start round still starts count as running
    import backlog
    rows = backlog.open_batches(bs.load(Path(sd) / "backlog.json"))
    return [{**o, "state": "running"} if o["id"] in starting else o for o in rows]


def _write_brief(sd: Path, data: dict[str, Any], batch: dict[str, Any], wt: Path, branch: str, brc: dict[str, Any], phase: str, summaries: tuple[list[str], int], starting: tuple[str, ...] = ()) -> Path:
    import backlog_brief
    picked, rest = summaries
    ctx = {"sl": str(HERE / "sl"), "backlog_md": str(HERE.parent / "backlog.md"), "repo": data.get("repo", ""),
           "approved": data.get("approved_ship"), "titles": data.get("titles", {}), "summaries": picked,
           "resume": batch["state"] == "parked" and bool(batch.get("worktree")), "worktree": str(wt),
           "text": brc["lead"].get("text"), "owned": _owned(sd, starting)}
    if (data.get("sealed") or {}).get("issue_dir"):
        ctx["issue_dir"] = data["sealed"]["issue_dir"]
    if rest:
        ctx["summaries_more"] = {"count": rest, "dir": str(Path(sd) / "backlog")}
    if phase != "single":
        ctx["phase"] = phase
    if phase == "build":
        ctx["plan"] = batch.get("plan")
    brief = wt / ".superlite" / "briefs" / ("lead-build.md" if phase == "build" else "lead.md")
    brief.parent.mkdir(parents=True, exist_ok=True)
    text = backlog_brief.lead_brief(batch, ctx)
    if ctx["resume"]:
        text = text.rstrip("\n") + "\n" + "\n".join(_resume_state(batch, wt, branch)) + "\n"
    note = testcmd.seed_note(wt)
    if note:
        text = text.rstrip("\n") + "\nTest command: " + note + "\n"
    brief.write_text(text, encoding="utf-8")
    return brief


def cmd_start(a: argparse.Namespace) -> int:
    """_start_once; with --room-wait S, retry the ids that only lack a slot (#1365)."""
    import contextlib
    import io
    wait = getattr(a, "room_wait", 0)  # run's Namespace has none
    if not wait or wait <= 0:
        return _start_once(a)
    if not a.batch:
        return _refuse("--room-wait needs batch ids; sl backlog run waits for room by itself")
    prefix = "BLOCKED: no free slot for "
    cap, deadline = a.cap, time.monotonic() + wait
    shown, told, code = None, False, 0  # the last cap: line; the wait line printed; the exit code
    while True:
        a.cap = cap  # a cap not given is read again each round
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = _start_once(a)
        except BaseException:
            print(buf.getvalue(), end="", flush=True)
            raise
        out = buf.getvalue().splitlines()
        held = [] if rc == 3 else [x for x in out if x.startswith(prefix)]
        for x in out:
            if x in held or (x.startswith("cap: ") and x.split()[1:2] == shown):  # the same cap number: no new line
                continue
            if x.startswith("cap: "):
                shown = x.split()[1:2]  # the number after "cap: "
            elif x.startswith("BLOCKED:"):
                code = 2  # another batch was refused
            print(x, flush=True)
        if rc == 3:
            return 3
        if not held:
            return code
        a.batch = [x[len(prefix):].split()[0] for x in held]
        left = deadline - time.monotonic()
        if left <= 0:
            print("\n".join(held), flush=True)
            return 2
        if not told:
            print(f"waiting for room: {' '.join(a.batch)} (cap {a.cap}); start retried every {a.retry} s for up to {wait:g} s", flush=True)
            told = True
        time.sleep(min(a.retry, left))


def _start_once(a: argparse.Namespace) -> int:
    import fleet
    import machine_load
    import fleet_io
    import fleet_lead
    import fleet_state
    import worktree
    import backlog
    import backlog_brief
    if os.environ.get("SUPERLITE_FLEET_WORKER"):  # only Max's session runs this; never a lead or worker
        return _refuse("sl backlog_run start runs only in the main session")
    root = _root()
    try:
        import main_cost
        main_cost.note_session(root)
    except Exception:
        pass
    sd, p = root / ".superlite", bs.path(root)
    data = bs.load(p)
    if not data.get("approved_ship") and not data.get("sealed"):
        return _refuse("no ship approval yet (sl backlog decide --print)")
    if a.cap is None:  # no --cap: read the lead cap now
        import backlog_cap
        a.cap, cap_line = backlog_cap.start_cap(root, a.model, a.config)
        print(cap_line)
    try:
        rc = run_config.resolve(a.config, root, {"lead": {"model": a.model}} if a.model else None)
    except run_config.ConfigError as e:
        return _refuse(f"run config: {e}")
    config_line = f"run config: {rc['id']} (lead {rc['lead']['model']}, effort {rc['lead']['effort']})"
    if config_line != getattr(a, "config_line", None):  # a run prints it once, and again when it changes (#1365)
        print(config_line, file=sys.stderr)
    a.config_line = config_line
    try:
        live = fleet.hc.agent_states()
    except fleet.hc.HerdrError as e:
        return _refuse(f"Herdr not reachable ({e})", 3)
    ids, msgs = _pick(data, a.batch, a.cap, live)
    for m in msgs:
        _refuse(m)
    if not ids and not msgs:
        print("no startable batch")
        return 0
    code = 2 if msgs else 0
    import trees  # lazy
    fleet_on, warned = False, False
    deadline = time.monotonic() + a.machine_wait  # one budget for the whole call
    for bid in ids:
        level, dline = trees.disk_gate(root)
        if level == "refuse":
            print(f"BLOCKED: waiting for disk: {bid} not started: {dline.removeprefix('disk: ')} sl backlog start {bid} ({bid} keeps its state)")
            code = 2
            continue
        if level == "warn" and not warned:
            print(dline)
            warned = True
        busy = machine_load.gate(f"backlog start {bid}", max(0.0, deadline - time.monotonic()), a.over_limit)
        if busy:
            print(f"BLOCKED: {bid} not started: {busy}; rerun sl backlog start {bid}, or --over-limit")
            code = 2
            continue
        batch = bs.batch(data, bid)
        try:
            wt, state = worktree.ensure(f"{bid.lower()}-{batch['topic']}", root)
        except (worktree.BareCheckout, worktree.Taken, worktree.BadBranch, RuntimeError) as e:
            print(f"BLOCKED: {bid} not started: {e}")
            code = 2
            continue
        wt = Path(wt)
        linked = wt.resolve() != Path(root).resolve() and (Path(root) / worktree.PARENT).resolve() in wt.resolve().parents
        if state not in ("created", "exists") or not linked:
            cause = worktree.bare_flag(root)
            print(f"BLOCKED: {bid} not started: worktree ensure gave {wt} ({state}), not a linked worktree under {root}/.claude/worktrees" + (f"; cause: {cause}" if cause else ""))
            code = 2
            continue
        import orchestrator  # lazy
        live = orchestrator.alive_owner(wt / ".superlite")
        if live:  # a running lead session gets no second lead (#1047)
            print(f"BLOCKED: {bid} not started: lead session {live[0]} is still running (pid {live[1]}) in {wt}; no second lead: sl backlog wait; to restart it, stop that session first, then sl backlog start {bid} (if pid {live[1]} is not that session, delete {wt}/.superlite/session first)")
            code = 2
            continue
        brc, arm = rc, None
        if a.config is None:
            try:
                arm = experiment.assign(root, bid)
            except experiment.ExperimentError as e:
                print(f"BLOCKED: {bid} not started: experiment: {e}")
                code = 2
                continue
        if arm:
            try:
                brc = run_config.resolve(arm["config"], root, {"lead": {"model": a.model}} if a.model else None)
            except run_config.ConfigError as e:
                print(f"BLOCKED: {bid} not started: run config: {e}")
                code = 2
                continue
            print(f"run config: {brc['id']} for {bid} (experiment {arm['experiment']} arm {arm['arm']})", file=sys.stderr)
        if backlog.seed_test_cmd(root, wt):  # main's .superlite/test-cmd.json before the brief (#334), recorded so it can follow main (#638)
            testcmd.record_seed(wt)
        branch = "superlite/" + wt.name.replace("superlite-", "", 1)
        phase = lead_phase(batch, brc)
        replan = False
        if phase == "build":
            perrs = plan_errors(wt, batch["plan"])
            if perrs:  # the stored plan is not in this worktree or does not lint: plan again
                print(f"{bid} plan {batch['plan']} does not run ({'; '.join(perrs)}); starting a planning lead", file=sys.stderr)
                phase, replan = "plan", True
        lrc = run_config.build_lead(brc) if phase == "build" else brc
        assert lrc is not None  # lead_phase said "build" only because build_lead(brc) is a dict
        brief = _write_brief(sd, data, batch, wt, branch, lrc, phase, _summaries(sd, data, batch, backlog_brief), tuple(ids[ids.index(bid):]))  # spawns; earlier ids that started are stored as running
        if not fleet_on and not fleet_state.is_on(sd):
            fleet.main(["on", "--plan", str(sd)])
        fleet_on = True
        import contextlib
        import io
        spawned, real = io.StringIO(), sys.stdout

        class _Tee(io.TextIOBase):  # the spawn's lines reach stdout at once and also land in `spawned`
            def write(self, t: str) -> int:
                spawned.write(t)
                real.write(t)
                return len(t)
        try:
            with contextlib.redirect_stdout(_Tee()):
                rec = fleet_lead.spawn_lead(sd, wt, lrc["lead"]["model"], rc=lrc)
        except SystemExit:
            why = NO_HEADROOM if "BLOCKED: no account with headroom" in spawned.getvalue() else "; "
            print(f"BLOCKED: {bid} lead did not start{why}{bid} keeps its state, rerun sl backlog start {bid}")
            code = 2
            continue
        try:
            fleet_io.send_brief(sd, rec["id"], str(brief), bid)
        except fleet.hc.HerdrError as e:
            _stop(sd, rec["id"])
            print(f"BLOCKED: {bid} lead {rec['id']} got no brief ({e}); lead stopped, rerun sl backlog start {bid}")
            code = 2
            continue

        def mark(d: dict[str, Any], bid: str = bid, rec: dict[str, Any] = rec, wt: Path = wt, branch: str = branch, brc: dict[str, Any] = brc, arm: dict[str, Any] | None = arm, phase: str = phase, lrc: dict[str, Any] = lrc, replan: bool = replan) -> None:
            x = bs.batch(d, bid)
            x.update({"state": "running", "lead": rec["id"], "agent": rec["name"], "worktree": str(wt), "branch": branch,
                      "since": _now_ms(), "run_config": brc["id"], "reason": "", "ship_runs": 0, "ship_waits": 0, "reprompted": False, "question_reprompted": False, "idle_reprompted": False, "idle_at": 0,
                      "gone_seen": {}, "gone_workers": [], "phase": phase, "plan_returned": False,
                      "leads": list(x.get("leads") or []) + [{"id": rec["id"], "phase": phase, "model": lrc["lead"]["model"]}]})
            x.pop("after", None)
            for k in ("limited_until", "limited_account", "bg_at_park"):
                x.pop(k, None)
            if replan:
                x.pop("plan", None)
            if arm:
                x.update({"experiment": arm["experiment"], "arm": arm["arm"]})
        bs.update(p, mark)
        print(f"{bid} running lead={rec['id']} worktree={wt}")
    return code


def _flat(t: object) -> str:
    return " ".join(CTRL.sub(" ", str(t)).split())[:REASON_MAX]


def status_reason(text: object, last: str) -> str:
    """The last Status line of text that has text after the status word, from `Status:` on, else last; whole up to 2000 characters, one line."""
    hit = None
    for ln in str(text).splitlines():
        m = STATUS.search(ln)
        if m and ln[m.end():].strip("* \t-:\u2013\u2014"):
            hit = ln[ln.lower().rfind("status:", 0, m.end()):]
    return _flat(hit if hit is not None else last) or "lead stopped"


def no_change_reason(text: object) -> str | None:
    m = NO_CHANGE.search(str(text))
    return (_flat(m.group(1).strip("* ")) or None) if m else None


def _cut(reason: str, bid: str) -> str:
    note: str = bb.cut_note(reason, bid, 200)
    return note


def _lags(text: str, last: str) -> bool:
    return not STATUS.search(text) and (not text.strip() or bool(STATUS.search(last)))


def _stop_text(rec: dict[str, Any]) -> str:
    import fleet_io
    text = ""
    if rec.get("transcript"):
        try:
            text = str(fleet_io.report_text(rec["transcript"]) or "")
        except Exception:
            text = ""
    return text or str(rec.get("last") or "")


def _cost(fn: str, *args: object) -> None:
    """Cost recording never changes a ship or park outcome."""
    try:
        import batch_cost
        getattr(batch_cost, fn)(*args)
    except Exception:
        pass


def _park(p: Path, sd: Path, repo: str, b: dict[str, Any], reason: str, out: list[str], capture: bool = True) -> None:
    import fleet  # noqa: F401
    import ship_lock
    bid, lead = b["id"], b["lead"]
    bg = _bg_at_park(sd, lead) if capture else []  # before the stop closes the pane

    def mark(d: dict[str, Any]) -> None:
        x = bs.batch(d, bid)
        x["state"], x["reason"] = "parked", reason
        x.pop("limited_until", None)
        x.pop("limited_account", None)
        if bg:
            x["bg_at_park"] = bg
        else:
            x.pop("bg_at_park", None)
    bs.update(p, mark)
    _cost("record", Path(p).parent.parent, {**b, "state": "parked", "reason": reason}, "parked")
    try:
        ship_lock.release(ship_lock.lock_path(repo), bid)
    except (OSError, ValueError):
        pass
    _stop(sd, lead)
    out.append(f"{bid} parked: {_cut(reason, bid)}")


def cleanup_cmd(root: str | Path) -> str | None:
    f = Path(root) / CLEANUP
    if not f.is_file():
        return None
    try:
        d = json.loads(f.read_text())
    except (OSError, ValueError) as e:
        print(f"cleanup-cmd.json ignored: {e}", file=sys.stderr)
        return None
    c = d.get("cleanup") if isinstance(d, dict) else None
    if not isinstance(c, str) or not c.strip():
        print('cleanup-cmd.json ignored: needs a JSON object with a "cleanup" command', file=sys.stderr)
        return None
    return c


def simulators_owed_line(bid: str, owed: list[dict[str, Any]]) -> str:
    items = ", ".join(f"{o['sim']} ({o['why']})" for o in owed)
    return f"{bid} simulators owed: {items}; delete each with xcrun simctl delete <udid>, then sl backlog status"


def _remove_sims(root: Path, wt: Path, bid: str) -> None:  # records simulators_owed; best effort
    try:
        import trees  # lazy
        removed, gone, owed = trees.remove_simulators(wt)
    except Exception:
        return None
    if removed or gone:
        print(f"{bid} simulators: removed {len(removed)}" + (f": {', '.join(removed)}" if removed else "") + (f"; already gone: {', '.join(gone)}" if gone else ""))
    if not (removed or gone or owed):
        return None

    def mark(d: dict[str, Any]) -> None:
        x = bs.batch(d, bid)
        if owed:
            x["simulators_owed"] = owed
        else:
            x.pop("simulators_owed", None)
    try:
        bs.update(bs.path(root), mark)
    except Exception:  # no backlog.json or no such batch
        pass
    return None


def stored_owed_line(root: Path, bid: str) -> str | None:  # the owed line of the batch's stored simulators_owed, else None
    try:
        owed = bs.batch(bs.load(bs.path(root)), bid).get("simulators_owed") or []
    except Exception:
        return None
    return simulators_owed_line(bid, owed) if owed else None


def project_cleanup(root: Path, wt: Path, branch: str, bid: str) -> str | None:
    if str(wt) in ("", "."):
        return None
    try:  # Xcode build folders in the worktree's session scratchpads; best effort (#614)
        import trees  # lazy
        n, freed = trees.sweep_scratch_builds(wt)
        if n:
            print(f"{bid} scratch builds: removed {n} folder(s), {freed / 1024 ** 3:.1f} GB")
    except Exception:
        pass
    _remove_sims(root, wt, bid)
    return _run_cleanup_cmd(root, wt, branch, bid)


def _run_cleanup_cmd(root: Path, wt: Path, branch: str, bid: str) -> str | None:
    cmd = cleanup_cmd(root)
    if not cmd:
        return None
    import shlex
    cmd = cmd.replace("{worktree}", shlex.quote(str(wt)))
    cmd = cmd.replace("{branch}", shlex.quote(branch))
    env = {**os.environ, "SUPERLITE_WORKTREE": str(wt), "SUPERLITE_BRANCH": branch, "SUPERLITE_BATCH": bid}
    try:
        r = subprocess.run(["/bin/sh", "-c", cmd], cwd=str(wt), env=env, capture_output=True, text=True, timeout=CLEANUP_TIMEOUT)
    except subprocess.TimeoutExpired:
        return f"{bid} project cleanup: timed out after {CLEANUP_TIMEOUT} s"
    except OSError as e:
        return f"{bid} project cleanup: {e}"
    if r.returncode == 0:
        return None
    lines = [x for x in (r.stdout + r.stderr).splitlines() if x.strip()]
    return f"{bid} project cleanup: exit {r.returncode}" + (f": {lines[-1].strip()[:120]}" if lines else "")


def _archive_lead(root: Path, wt: str | Path, bid: str) -> list[str]:
    import orchestrator
    if orchestrator.lead_batch(Path(wt) / ".superlite") != bid:  # no run of this batch's lead to archive
        return []
    import fleet_lead
    line = fleet_lead.archive_batch_lead_run(wt, bid, root)
    return [line] if line else []


def drop_worktree(root: Path, b: dict[str, Any]) -> list[str]:
    bid, wt, br = b.get("id", "?"), b.get("worktree"), b.get("branch") or ""
    if not wt or not Path(wt).is_dir():
        return []
    if Path(wt).resolve() == Path(root).resolve():
        return [f"{bid} worktree {wt} kept: it is the main checkout"]
    out = []
    if b.get("lead"):
        _stop(Path(root) / ".superlite", b["lead"])
    out.extend(_archive_lead(root, wt, bid))  # before the worktree goes (#1452)
    fail = project_cleanup(root, Path(wt), br, bid)
    if fail:
        out.append(fail)
    owed = stored_owed_line(root, bid)
    if owed:
        out.append(owed)
    return out + remove_worktree(root, Path(wt), br, bid)


def _git_err(msg: str) -> str:  # the last fatal:/error: line of git's output, else ""
    ls = [x.strip() for x in msg.splitlines() if x.strip().startswith(("fatal:", "error:"))]
    return ls[-1][:200] if ls else ""


def remove_worktree(root: Path, wt: Path, branch: str, bid: str, head: str | None = None) -> list[str]:
    rc, msg = _run(["git", "worktree", "remove", str(wt)], root)
    if rc:
        last = _git_err(msg) or ([x for x in msg.splitlines() if x.strip()] or ["failed"])[-1].strip()[:200]
        return [f"{bid} worktree {wt} kept: {last}"]
    line = f"{bid} worktree {wt} removed"
    if branch:
        rc, _ = _run(["git", "branch", "-d", branch], root)
        if rc and head:
            rc2, tip = _run(["git", "rev-parse", branch], root)
            if rc2 == 0 and tip.strip() == head and _run(["git", "branch", "-D", branch], root)[0] == 0:
                return [line + f", branch {branch} deleted (PR head)"]
        line += f", branch {branch} deleted" if rc == 0 else f", branch {branch} kept (not merged)"
    return [line]


def removes_worktree(text: str, wt: str, root: str) -> bool:
    """True when the undone step only removes the gone worktree wt (#1369)."""
    import shlex
    t = re.sub(r"^main runs this:", "", text.strip(), flags=re.I).replace("`", "")
    real = os.path.realpath(wt)
    if os.path.exists(real):
        return False
    hit = False
    for part in re.split(r"&&|;", t):
        if any(c in part for c in "|&<>$\n"):  # a pipe, redirect, variable or second line is more work than a removal
            return False
        try:
            a = shlex.split(part)
        except ValueError:
            return False
        if not a:
            continue
        base = root
        if a[0] == "rm":
            args, flags = a[1:], None
        elif a[0] == "git":
            args = a[1:]
            if args[:1] == ["-C"] and len(args) > 1:
                base, args = os.path.join(root, os.path.expanduser(args[1])), args[2:]
            if args[:2] == ["worktree", "prune"] and all(x.startswith("-") for x in args[2:]):
                continue
            if args[:2] != ["worktree", "remove"]:
                return False
            args, flags = args[2:], ("-f", "--force")
        else:
            return False
        while args and args[0].startswith("-"):
            if flags and args[0] not in flags:
                return False
            args = args[1:]
        if not args:
            return False
        for x in args:
            if x.startswith("-") or any(c in x for c in "*?[{"):
                return False
            path = os.path.realpath(os.path.join(base, os.path.expanduser(x)))
            if path == real:
                hit = True
            elif not path.startswith(real + os.sep) and (os.sep not in x or os.path.exists(path)):  # a bare word is prose ("then push")
                return False
    return hit


def _drop_done_steps(p: Path, root: Path, b: dict[str, Any], out: list[str]) -> list[str]:
    """Drop worktree-removal steps already done from the lines, the count and the record (#1369)."""
    bid, wt, un = b["id"], b.get("worktree"), list(b.get("undone") or [])
    if not wt or Path(wt).exists():
        return out
    done = [t for t in un if removes_worktree(str(t), wt, str(root))]
    if not done:
        return out
    keep = [t for t in un if t not in done]
    gone = {f"{bid} left undone: {t}" for t in done}
    head = re.sub(r" undone=\d+", f" undone={len(keep)}" if keep else "", out[0], count=1)
    moved = {f"d{old}": f"d{new}" for new, old in enumerate((n for n, t in enumerate(un, 1) if t not in done), 1)}

    def drop(d: dict[str, Any]) -> None:
        x = bs.batch(d, bid)
        x["undone"] = keep
        if x.get("filed"):  # d<n> keys are positions in undone: renumber them, drop a dropped step's mark
            x["filed"] = {moved.get(k, k): v for k, v in x["filed"].items() if k in moved or not k.startswith("d")}
    bs.update(p, drop)
    return [head] + [x for x in out[1:] if x not in gone]


def route_followups(batches: list[dict[str, Any]], bid: str, texts: list[str]) -> list[tuple[str, str, str, str]]:
    """(batch id, state, file, text) for each follow-up naming a file of a batch not yet shipped (#1389)."""
    live = [o for o in batches if o.get("id") != bid and o.get("state") != "shipped"]
    names = [Path(f).name for f in {f for o in batches for f in o.get("files") or []}]  # every batch counts, the shipping one too

    def named(path: str, text: str) -> bool:
        return re.search(rf"(?<![\w./-]){re.escape(path)}(?![\w/-]|\.\w)", text) is not None

    def hit(f: str, text: str) -> bool:
        base = Path(f).name
        return named(f, text) or ("/" in f and names.count(base) == 1 and named(base, text))

    out: list[tuple[str, str, str, str]] = []
    for text in texts:
        for o in live:
            f = next((f for f in o.get("files") or [] if hit(f, str(text))), None)
            if f:
                out.append((o["id"], o["state"], f, text))
    return out


def _route(p: Path, bid: str, texts: list[str]) -> list[str]:
    """Routing lines for the shipping batch's follow-ups; planned and parked targets store them (#1389)."""
    if not texts:
        return []
    hits = route_followups(bs.load(p)["batches"], bid, texts)
    lines: list[str] = []
    store: list[tuple[str, str]] = []
    for tid, state, f, text in hits:
        if state in ("planned", "parked"):
            lines.append(f"{bid} follow-up routed: {tid} ({state}) holds {f}; its lead brief carries it")
            store.append((tid, f"{bid}: {text}"))
        else:
            how = f"works after sl backlog answer {tid} --file F" if state == "needs_decision" else "gives it to its lead"
            lines.append(f"{bid} follow-up routable: {tid} ({state}) holds {f}; sl backlog tell {tid} --text T {how}")

    def mark(d: dict[str, Any]) -> None:
        for tid, entry in store:
            have = bs.batch(d, tid).setdefault("routed_followups", [])
            if entry not in have:
                have.append(entry)
    if store:
        bs.update(p, mark)
    return lines


def _shipped(p: Path, sd: Path, root: Path, b: dict[str, Any], wt: str | Path | None, push: bool = True, head: str | None = None) -> list[str]:
    bid = b["id"]
    bs.update(p, lambda d: bs.batch(d, bid).__setitem__("state", "shipped"))
    _cost("record", root, b, "no-change" if b.get("no_change") else "shipped")
    if b.get("lead"):
        _stop(sd, b["lead"])
    archived = _archive_lead(root, wt, bid) if wt is not None and Path(wt).is_dir() else []  # before cleanup (#1452)
    pr = f" PR #{b['pr']}" if b.get("pr") else ""
    ver = f" {b['version']}" if b.get("version") else ""
    fu, un = list(b.get("followups") or []), list(b.get("undone") or [])
    uv = list(b.get("unverified") or [])
    cnt = (f" followups={len(fu)}" if fu else "") + (f" undone={len(un)}" if un else "") + (f" unverified={len(uv)}" if uv else "")
    sc = list(b.get("scope") or [])
    cnt += f" scope={len(sc)}" if sc else ""
    lt = list(b.get("late") or [])
    cnt += f" late={len(lt)}" if lt else ""
    cnt += " design: awaits plan approval" if b.get("kind") == "design" else ""
    summ = sd / "backlog" / (bid + ".md")
    if b.get("no_change"):
        out = [f"{bid} no-change: {bb.cut_note(b['no_change'], bid, 200)} summary={summ}"]
    else:
        out = [f"{bid} shipped{pr}{ver} summary={summ}{cnt}"]
    import backlog_followups  # imports backlog, so not at module level
    repo = bs.load(p).get("repo", "")
    out.extend(archived)
    out.extend(f"{bid} follow-up: {backlog_followups.other_slug(t, repo)}" for t in fu)
    out.extend(_route(p, bid, fu))
    out.extend(f"{bid} left undone: {t}" for t in un)
    out.extend(f"{bid} UNVERIFIED: {t}" for t in uv)
    out.extend(f"{bid} late note: {t}" for t in lt)
    if b.get("open_issues"):
        out.append(f"{bid} OPEN " + " ".join(bs.ref(n) for n in b["open_issues"]))
    out.extend(f"{bid} {t}" for t in b.get("jira_failed") or [])
    if not b.get("cleaned") and b.get("worktree"):
        fail = project_cleanup(root, Path(b["worktree"]), b.get("branch") or "", bid)
        if fail:
            out.append(fail)
    owed_line = stored_owed_line(root, bid)
    if owed_line:
        out.append(owed_line)
    if not b.get("worktree") or wt is None:
        out.extend([] if b.get("no_change") else sync_after_ship(root, repo, bid))
        return _drop_done_steps(p, root, b, out)
    if push:
        import ship_tool
        tool = ship_tool.name()
        rc, msg = _run([tool, "ship", "-C", str(wt)], root) if tool else (127, ship_tool.missing("ship"))
        if rc:
            line = f"{bid} cleanup: {([x for x in msg.splitlines() if x.strip()] or ['failed'])[-1].strip()[:120]}"
            git_err = _git_err(msg)
            if git_err and git_err not in line:
                line += f": {git_err}"
            import worktree
            cause = worktree.bare_flag(root)
            out.append(line + (f"; cause: {cause}" if cause else ""))
        owed = out[-1] if rc else None
    else:
        lines = remove_worktree(root, Path(wt), b.get("branch") or "", bid, head)
        out.extend(lines)
        owed = lines[0] if " kept: " in lines[0] or (b.get("no_change") and "kept (not merged)" in lines[0]) else None

    def mark(d: dict[str, Any]) -> None:
        x = bs.batch(d, bid)
        if owed:
            x["cleanup_owed"] = owed
        else:
            x.pop("cleanup_owed", None)
    bs.update(p, mark)
    out.extend([] if b.get("no_change") else sync_after_ship(root, repo, bid))
    return _drop_done_steps(p, root, b, out)


def _build_start(p: Path, sd: Path, data: dict[str, Any], b: dict[str, Any], wt: Path, plan: str, fleet_io: ModuleType) -> list[str]:  # the planning lead is done: check the plan, start the build lead
    import fleet
    import fleet_lead
    out: list[str] = []
    repo, bid = data.get("repo", ""), b["id"]
    errs = plan_errors(wt, plan)
    if errs and b.get("plan_returned"):
        _park(p, sd, repo, b, "plan does not run: " + "; ".join(errs), out)
        return out
    if errs:
        bs.update(p, lambda d, bid=bid: bs.batch(d, bid).update({"plan_returned": True, "since": _now_ms()}))
        if fleet_io.main(["send", b["lead"], "--text", PLAN_FIX.format(plan=plan, errs="; ".join(errs[:5])), "--plan", str(sd)]):
            _park(p, sd, repo, b, "plan does not run: " + "; ".join(errs), out)
        return out
    blc = run_config.build_lead(run_config.active(wt / ".superlite"))
    if blc is None:
        _park(p, sd, repo, b, "no lead.build_model in the run config", out)
        return out
    nb = {**b, "phase": "build", "plan": plan}
    import backlog_brief
    brief = _write_brief(sd, data, nb, wt, b.get("branch") or "", blc, "build", _summaries(sd, data, nb, backlog_brief))
    model = blc["lead"]["model"]
    try:
        rec = fleet_lead.spawn_lead(sd, wt, model, rc=blc)
    except SystemExit:
        bs.update(p, lambda d, bid=bid: bs.batch(d, bid).update({"phase": "build", "plan": plan}))
        _park(p, sd, repo, b, "build lead did not start", out)
        return out
    try:
        fleet_io.send_brief(sd, rec["id"], str(brief), bid)
    except fleet.hc.HerdrError:
        _stop(sd, rec["id"])
        bs.update(p, lambda d, bid=bid: bs.batch(d, bid).update({"phase": "build", "plan": plan}))
        _park(p, sd, repo, b, "build lead got no brief", out)
        return out
    _stop(sd, b["lead"])

    def mark(d: dict[str, Any]) -> None:
        x = bs.batch(d, bid)
        x.update({"lead": rec["id"], "agent": rec["name"], "since": _now_ms(), "phase": "build", "plan": plan,
                  "leads": list(x.get("leads") or []) + [{"id": rec["id"], "phase": "build", "model": model}],
                  "reprompted": False, "question_reprompted": False, "idle_reprompted": False, "idle_at": 0, "gone_seen": {}, "gone_workers": []})
    bs.update(p, mark)
    out.append(f"{bid} building lead={rec['id']} model={model} plan={plan}")
    return out


def _lead_account(sd: Path, lead: str) -> str | None:  # the account of the lead's worker record, without a remote's `@label`; None when unknown
    try:
        import fleet_state
        acct = str((fleet_state.load(sd)["workers"].get(lead) or {}).get("account") or "")
    except Exception:
        return None
    return acct.split("@")[0] or None


def _lead_profile(sd: Path, lead: str) -> str | None:  # the claude-profile name of the lead's worker record (an older record has none); None when unknown
    try:
        import fleet_state
        prof = str((fleet_state.load(sd)["workers"].get(lead) or {}).get("profile") or "")
    except Exception:
        return None
    return prof or None


def _limit_pause(p: Path, sd: Path, b: dict[str, Any], rec: dict[str, Any], until: int) -> list[str]:
    """The lead stopped on a usage limit: keep the batch running but paused until the reset (#1692)."""
    acct = _lead_account(sd, b["lead"])
    if acct:
        usage_limits.mark(acct, until)
        prof = _lead_profile(sd, b["lead"])  # the entry name `current` or a config-dir basename may differ from the profile name other runs hold
        if prof and prof != acct:
            usage_limits.mark(prof, until)
    now = _now_ms()

    def mark(d: dict[str, Any]) -> None:
        x = bs.batch(d, b["id"])
        x.update({"limited_until": until, "since": now, "reprompted": False})
        if acct:
            x["limited_account"] = acct
        else:
            x.pop("limited_account", None)
    bs.update(p, mark)
    who = f"account {acct}" if acct else "its account (account unknown)"
    return [f"{b['id']} paused: lead {b['lead']} hit the usage limit of {who}; resumes after {usage_limits.clock(until)}"]


def _limit_wait(p: Path, sd: Path, data: dict[str, Any], b: dict[str, Any]) -> list[str]:
    """A paused batch: nothing before the reset plus RESUME_MS, then the resume message to its lead."""
    import fleet_io
    until, acct, bid = int(b["limited_until"]), b.get("limited_account"), b["id"]
    now = _now_ms()
    if now < until + RESUME_MS:
        return []

    def mark(d: dict[str, Any]) -> None:
        x = bs.batch(d, bid)
        x.pop("limited_until", None)
        x.pop("limited_account", None)
        x.update({"since": now, "idle_at": 0})
    bs.update(p, mark)
    if fleet_io.main(["send", b["lead"], "--text", LIMIT_RESUME, "--plan", str(sd)]):
        out: list[str] = []
        _park(p, sd, data.get("repo", ""), b, "usage limit reset: resume not delivered to the lead", out)
        return out
    return [f"{bid} resumed: usage limit of {acct or 'its account'} reset at {usage_limits.clock(until)}"]


def lapsed_stop(rec: dict[str, Any] | None) -> bool:
    """True when the stop text is Claude's lapsed-subscription message, alone on its line."""
    last = str((rec or {}).get("last") or "").strip()
    return "\n" not in last and len(last) <= usage_limits.TEXT_MAX and last.startswith(LAPSED)


def _move_lead(p: Path, sd: Path, data: dict[str, Any], b: dict[str, Any], wt: Path) -> list[str]:
    """The lead's account cannot use its subscription: skip it for LAPSE_MS and restart the lead on another account (#1864)."""
    import fleet
    import fleet_io
    import fleet_lead
    import backlog_brief
    import orchestrator
    out: list[str] = []
    repo, bid, old = data.get("repo", ""), b["id"], b["lead"]
    acct, prof = _lead_account(sd, old), _lead_profile(sd, old)
    if not acct:
        _park(p, sd, repo, b, "lead stopped: its account cannot use its subscription (account unknown)", out)
        return out
    until = _now_ms() + LAPSE_MS
    usage_limits.mark(acct, until, why="subscription unusable")
    if prof and prof != acct:
        usage_limits.mark(prof, until, why="subscription unusable")
    why = f"account {acct} cannot use its subscription"
    live_marks = usage_limits.active()
    if any(live_marks.get(n, 0) < until for n in ({acct, prof} if prof else {acct})):  # mark swallows write errors; an older, shorter mark is no recorded skip
        _park(p, sd, repo, b, f"lead stopped: {why}; its skip could not be recorded", out)
        return out
    left = list(b.get("moved_from") or [])
    if acct in left or prof in left:
        _park(p, sd, repo, b, f"lead stopped again: {why}", out)
        return out
    phase = b.get("phase") or "single"
    rc = run_config.active(wt / ".superlite")
    lrc = run_config.build_lead(rc) if phase == "build" else rc
    if lrc is None:
        _park(p, sd, repo, b, f"lead stopped: {why}; no lead.build_model in the run config", out)
        return out
    brief = _write_brief(sd, data, {**b, "state": "parked", "reason": f"lead stopped: {why}"}, wt, b.get("branch") or "", lrc, phase, _summaries(sd, data, b, backlog_brief))
    model = lrc["lead"]["model"]
    _stop(sd, old)  # the old session stays bound to the run until stopped; stopping it after the spawn would also stop the new lead's workers
    live = orchestrator.alive_owner(wt / ".superlite")
    for _ in range(int(OWNER_WAIT_S / 0.25)):  # the stopped lead's process may still be ending
        if not live:
            break
        time.sleep(0.25)
        live = orchestrator.alive_owner(wt / ".superlite")
    if live:  # its session stays bound and the new lead's orchestrator set would refuse
        _park(p, sd, repo, b, f"lead stopped: {why}; old lead session {live[0]} still runs (pid {live[1]})", out)
        return out
    since = _now_ms()  # taken before the spawn: a stop the new lead records during the brief send is kept
    try:
        rec = fleet_lead.spawn_lead(sd, wt, model, rc=lrc)
    except SystemExit:
        _park(p, sd, repo, b, f"lead stopped: {why}; no lead started on another account", out)
        return out
    try:
        fleet_io.send_brief(sd, rec["id"], str(brief), bid)
    except (fleet.hc.HerdrError, OSError, KeyError):
        _stop(sd, rec["id"])
        _park(p, sd, repo, b, f"lead stopped: {why}; new lead {rec['id']} got no brief", out)
        return out

    def mark(d: dict[str, Any]) -> None:
        x = bs.batch(d, bid)
        x.update({"lead": rec["id"], "agent": rec["name"], "since": since,
                  "leads": list(x.get("leads") or []) + [{"id": rec["id"], "phase": phase, "model": model}],
                  "moved_from": left + [acct], "reprompted": False, "question_reprompted": False, "idle_reprompted": False,
                  "idle_at": 0, "gone_seen": {}, "gone_workers": []})
    bs.update(p, mark)
    return [f"{bid} moved: lead {old} stopped: {why}; skipped until {usage_limits.clock(until)}; lead {rec['id']} runs on account {rec.get('account') or 'unknown'}"]


def _round(root: Path, sd: Path, p: Path, states: dict[str, Any]) -> list[str]:
    import fleet_io
    import fleet
    import ship_lock
    data = bs.load(p)
    out: list[str] = []
    for b in [x for x in data["batches"] if x["state"] == "parked" and x.get("agent") and x.get("lead")]:
        if states.get("v") is None:
            try:
                states["v"] = fleet.hc.agent_states()
            except fleet.hc.HerdrError:
                states["v"] = False
        if states["v"] is not False and b["agent"] in states["v"]:  # the lead parked the batch itself and still lives
            _cost("record", root, b, "parked")
            bg = _bg_at_park(sd, b["lead"])  # before the stop closes the pane
            bs.update(p, lambda d, bid=b["id"], bg=bg: bs.batch(d, bid).__setitem__("bg_at_park", bg) if bg else bs.batch(d, bid).pop("bg_at_park", None))  # the key holds this park's commands only, as _park does
            try:
                ship_lock.release(ship_lock.lock_path(data.get("repo", "")), b["id"])
            except (OSError, ValueError):
                pass
            _stop(sd, b["lead"])
            out.append(f"{b['id']} parked: {_cut(_flat(b.get('reason') or 'parked by its lead'), b['id'])}")
    for b in [x for x in data["batches"] if x["state"] == "running"]:
        if b.get("limited_until"):
            out.extend(_limit_wait(p, sd, data, b))
            continue
        bid, wt, since = b["id"], Path(b.get("worktree") or ""), b.get("since", 0)
        rec = fleet_io.latest_stop(sd, b["lead"], since)
        q = wt / ".superlite" / "question.json"
        try:
            fresh = q.stat().st_mtime * 1000 >= since
        except OSError:
            fresh = False
        if rec is not None and not fresh and fleet_io.waiting_bg(rec):
            import fleet_remote_account
            if not fleet_remote_account.signed_out_stop(rec) and not lapsed_stop(rec) and usage_limits.limit_until(rec.get("last"), _now_ms()) is None:  # a limit stop passes the gate like a sign-in stop (#1692); a held background stop is no answer until fleet wait's release rule holds (#1196, #1409)
                if states.get("v") is None:
                    try:
                        states["v"] = fleet.hc.agent_states()
                    except fleet.hc.HerdrError:
                        states["v"] = False
                st = states["v"].get(b.get("agent")) if isinstance(states["v"], dict) else None
                if not fleet_io.bg_released(rec, st, _now_ms()):
                    rec = None
        if rec is None:
            if states.get("v") is None:
                try:
                    states["v"] = fleet.hc.agent_states()
                except fleet.hc.HerdrError:
                    states["v"] = False
            if states["v"] is not False and b.get("agent") not in states["v"]:
                if b.get("merged"):  # PR is merged: the lead's pane ending is the normal end
                    out.extend(_shipped(p, sd, root, b, wt))
                    continue
                _park(p, sd, data.get("repo", ""), b, "lead pane gone", out, capture=False)
            elif isinstance(states["v"], dict) and b.get("agent") in states["v"] and b.get("worktree"):
                out.extend(_gone(p, sd, b, states["v"]))
                out.extend(_idle(p, sd, data, b, states))
            continue
        if fresh:
            try:
                obj = json.loads(q.read_text(encoding="utf-8"))
                cuts = bc.fit_question(obj)
                errs = bc.check_question(obj)
            except (OSError, ValueError, RecursionError):
                cuts, errs = [], ["not JSON"]
            reason = f"invalid question.json: {'; '.join(errs)}"
            if errs and b.get("question_reprompted"):
                _park(p, sd, data.get("repo", ""), b, reason, out)
            elif errs:
                bs.update(p, lambda d, bid=bid: bs.batch(d, bid).update({"question_reprompted": True, "since": _now_ms()}))
                if fleet_io.main(["send", b["lead"], "--text", QUESTION_FIX.format(errs="; ".join(errs[:5])), "--plan", str(sd)]):
                    _park(p, sd, data.get("repo", ""), b, reason, out)
            else:
                bs.update(p, lambda d, bid=bid: bs.batch(d, bid).__setitem__("state", "needs_decision"))
                out.append(f"{bid} needs_decision question={q}")
                out.extend(bc.cut_lines(cuts, f"{bid} "))
            continue
        if b.get("merged"):
            out.extend(_shipped(p, sd, root, b, wt))
            continue
        if lapsed_stop(rec) and not STATUS.search(_stop_text(rec)):  # a report with a Status line is no lapsed stop
            out.extend(_move_lead(p, sd, data, b, wt))
            continue
        until = usage_limits.limit_until(rec.get("last"), int(rec.get("t") or _now_ms()))
        if until is not None and not STATUS.search(_stop_text(rec)):  # a report with a Status line is no limit stop, even when it opens with a limit quote | # a usage-limit stop pauses the batch, never parks it (#1692)
            out.extend(_limit_pause(p, sd, b, rec, until))
            continue
        if rec.get("transcript"):
            try:
                text = str(fleet_io.report_text(rec["transcript"]) or "")
            except Exception:
                text = ""
            lastc = status_reason(text, str(rec.get("last") or "lead stopped"))
            if _lags(text, str(rec.get("last") or "")):
                if _now_ms() - rec.get("t", 0) < fleet_io.READ_MS:
                    continue
                if STATUS.search(str(rec.get("last") or "")) and not no_change_reason(str(rec.get("last") or "")) and not (b.get("phase") == "plan" and planned_path(str(rec.get("last") or ""))):
                    _park(p, sd, data.get("repo", ""), b, f"{lastc} (transcript unread)", out)
                    continue
        stop = _stop_text(rec)
        pp = planned_path(status_reason(stop, str(rec.get("last") or "lead stopped"))) if b.get("phase") == "plan" else None
        if pp:
            out.extend(_build_start(p, sd, data, b, wt, pp, fleet_io))
            continue
        nc = no_change_reason(status_reason(stop, str(rec.get("last") or "lead stopped")))
        if nc:
            import backlog_ship
            try:
                notes = (wt / ".superlite" / "notes.md").read_text(encoding="utf-8", errors="replace")
            except OSError:
                notes = ""
            items = backlog_ship._keep_notes(sd, bid, notes)
            summ = sd / "backlog" / f"{bid}.md"
            summ.parent.mkdir(parents=True, exist_ok=True)
            summ.write_text(bb.summary({**b, "no_change": nc, **items}, notes), encoding="utf-8")
            fields = {"no_change": nc, "open_issues": list(b.get("issues") or []), **items}
            bs.update(p, lambda d, bid=bid, fields=fields: bs.batch(d, bid).update(fields))
            out.extend(_shipped(p, sd, root, {**b, **fields}, wt, push=False))
            continue
        if STATUS.search(stop):
            _park(p, sd, data.get("repo", ""), b, status_reason(stop, str(rec.get("last") or "lead stopped")), out)
            continue
        cut = " ".join(str(rec.get("last") or "").split())[:120] or "-"
        reason = f"no status in stop text: {cut}"
        if b.get("reprompted"):
            _park(p, sd, data.get("repo", ""), b, reason, out)
            continue
        bs.update(p, lambda d, bid=bid: bs.batch(d, bid).update({"reprompted": True, "since": _now_ms()}))
        if fleet_io.main(["send", b["lead"], "--text", REPROMPT_PLAN if b.get("phase") == "plan" else REPROMPT, "--plan", str(sd)]):
            _park(p, sd, data.get("repo", ""), b, reason, out)
    return out


def _git(root: str | Path, args: Sequence[str], timeout: float = 30) -> tuple[int, str, str]:  # -> (rc, stdout, last stderr line cut to 200)
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:  # ValueError: UnicodeDecodeError on undecodable output
        return 1, "", (str(e).strip().splitlines() or [type(e).__name__])[-1][:200]
    err = [x for x in r.stderr.splitlines() if x.strip()]
    return r.returncode, r.stdout.strip(), (err[-1].strip()[:200] if err else "")


def _blocked_by_corrections(root: Path, d: str, file: str) -> tuple[str, str] | None:  # (why, command) when incoming commits change `file`
    if _git(root, ["diff", "--quiet", "HEAD", f"origin/{d}", "--", file])[0] != 1:
        return None
    try:
        mine = (root / file).read_bytes()
        theirs = subprocess.run(["git", "-C", str(root), "show", f"origin/{d}:{file}"], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):  # unreadable: nothing is known to be held, so name no command
        return None
    q = shlex.quote(str(root))
    # the checkout drops the whole edit: safe only when HEAD has the file, origin holds the working bytes exactly and the index is HEAD's or origin's
    held = (theirs.returncode == 0 and theirs.stdout == mine and _git(root, ["show", f"HEAD:{file}"])[0] == 0
            and any(_git(root, ["diff", "--cached", "--quiet", ref, "--", file])[0] == 0 for ref in ("HEAD", f"origin/{d}")))
    if held:
        return f"whose uncommitted edit origin/{d} already holds", f"git -C {q} checkout HEAD -- {file}"
    return (f"whose uncommitted edit origin/{d} lacks",
            f"git -C {q} merge --ff-only --autostash origin/{d} (keeps the edit; a conflict leaves both sides in the file)")


def sync_main(root: Path, repo: str = "") -> list[str]:
    """Plan-time sync (#590): fast-forward the main checkout, or move a detached ancestor to origin's default branch; at most one line.
    A bisect, rebase or merge in progress, a dirty tracked file and local commits are never touched; every skip is one `sync:` line."""
    return _sync(root, repo, "; triage reads the local files")


def sync_after_ship(root: Path, repo: str, bid: str) -> list[str]:
    """The same move after batch `bid` shipped (#1688); the batch's own ship lock does not block it, another batch's does."""
    return _sync(root, repo, "", own=bid)


def _sync(root: Path, repo: str, tail: str, own: str = "") -> list[str]:
    """Fast-forward the main checkout when it is on the default branch, clean and behind (#590); returns at most one output line.
    A detached checkout that is an ancestor of origin's default branch moves with `git checkout --detach` (#1688).
    An uncommitted corrections file alone does not block it; when an incoming commit changes that file, the line names the command (#1479)."""
    if os.environ.get("SUPERLITE_FLEET_WORKER"):  # a lead or worker never moves main's checkout
        return []
    if not (Path(root) / ".git").exists():  # no checkout (a directory in a main checkout, a file in a linked worktree): spawn no git
        return []
    rc, out, _ = _git(root, ["remote"])
    if rc != 0 or "origin" not in out.split():
        return []
    rc, ref, _ = _git(root, ["symbolic-ref", "--short", "refs/remotes/origin/HEAD"])
    if rc != 0 or not ref.startswith("origin/"):
        return ["sync: origin/HEAD is not set; not fast-forwarded (git remote set-head origin --auto sets it)"]
    d = ref[len("origin/"):]
    rc, cur, err = _git(root, ["branch", "--show-current"])
    if rc != 0:
        return [f"sync: git branch --show-current failed ({err}){tail}"]
    detached = not cur
    verb = "not moved" if detached else "not fast-forwarded"
    if not detached and cur != d:
        return [f"sync: main checkout is on {cur}, not {d}; not fast-forwarded{tail}"]
    if repo:
        import ship_lock
        try:
            held = ship_lock.holder(ship_lock.lock_path(repo))
        except Exception:  # an unreadable lock dir never stops the plan
            held = None
        if isinstance(held, dict) and held.get("batch") and held["batch"] != own:
            how = "moves" if detached else "fast-forwards"
            return [f"sync: {held['batch']} holds the ship lock; {verb} (its merge {how} the checkout)"]
    rc, _, err = _git(root, ["fetch", "--quiet", "origin", d], 60)
    if rc != 0:
        return [f"sync: git fetch origin {d} failed ({err}){tail}"]
    rc, behind, err = _git(root, ["rev-list", "--count", f"HEAD..origin/{d}"])
    if rc != 0 or not behind.isdigit():
        return [f"sync: git rev-list failed ({err}){tail}"]
    if behind == "0":
        return []
    rc, ahead, err = _git(root, ["rev-list", "--count", f"origin/{d}..HEAD"])
    if rc != 0 or not ahead.isdigit():
        return [f"sync: git rev-list failed ({err}){tail}"]
    if ahead != "0":
        return [f"sync: main checkout is {behind} behind and {ahead} ahead of origin/{d}; {verb}{tail}"]
    names = ("BISECT_LOG", "rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD")
    rc, paths, err = _git(root, ["rev-parse", *[x for n in names for x in ("--git-path", n)]])
    if rc != 0 or len(paths.splitlines()) < len(names):
        return [f"sync: git rev-parse --git-path failed ({err}); {verb}{tail}"]
    if any((root / x).exists() for x in paths.splitlines()):
        return [f"sync: main checkout has a git bisect, rebase or merge in progress; {verb}{tail}"]
    rc, dirty, _ = _git(root, ["status", "--porcelain", "--untracked-files=no"])
    import corrections
    kept = False
    if dirty:
        diffs = [_git(root, ["diff", *a, "--name-only", "--no-renames", *b]) for a, b in (([], ["HEAD", "--"]), (["--cached"], []))]
        unmerged = _git(root, ["diff", "--name-only", "--diff-filter=U"])
        kept = all(r[0] == 0 for r in diffs) and unmerged[0] == 0 and not unmerged[1] and {n for r in diffs for n in r[1].splitlines()} == {corrections.FILE}
    if dirty and not kept:
        return [f"sync: main checkout is {behind} behind origin/{d} and has uncommitted changes; {verb}{tail}"]
    old = _git(root, ["rev-parse", "--short=7", "HEAD"])[1]
    cmd = ["checkout", "--detach", "--no-overwrite-ignore", "--quiet", f"origin/{d}"] if detached else ["merge", "--ff-only", "--no-autostash", "--quiet", f"origin/{d}"]
    rc, _, err = _git(root, cmd)
    if rc != 0:
        why = _blocked_by_corrections(root, d, corrections.FILE) if kept else None
        if why:
            return [f"sync: main checkout is {behind} behind origin/{d}; {verb}: origin/{d} changes {corrections.FILE}, "
                    f"{why[0]}; next: {why[1]}{tail}"]
        return [f"sync: git {'checkout --detach' if detached else 'merge --ff-only'} origin/{d} failed ({err}){tail}"]
    new = _git(root, ["rev-parse", "--short=7", "HEAD"])[1]
    what = f"moved {old}..{new} to origin/{d} (detached, {behind} new)" if detached else f"fast-forwarded {old}..{new} to origin/{d} ({behind} new)"
    return [f"sync: main checkout {what}"
            + (f"; {corrections.FILE} keeps its uncommitted lines" if kept else "")]


def run_end(root: Path, sd: Path, p: Path) -> list[str]:
    """The run end line (#590): every batch shipped or parked and the fleet still on; never stops a live worker.
    A stored standing note adds one more line after it (#777). A fleet another run's live worker uses stays on (#1459)."""
    data = bs.load(p)
    lines = _run_end_lines(root, sd, data)
    nt = data.get("note")
    if not lines or not isinstance(nt, dict) or bs.note_line(data) is None:  # note_line is None for a non-dict note
        return lines
    cl = lambda v: re.sub(r"[\x00-\x1f\x7f]", " ", str(v))
    n = len(nt["text"].split("\n"))
    return lines + [f"run end: standing note from {cl(nt.get('file'))} ({cl(nt.get('time'))}, {n} line{'' if n == 1 else 's'}) "
                    "still goes into every later lead brief; sl backlog note /dev/null clears it"]


def ship_lines(data: dict[str, Any]) -> list[str]:
    """One line per parked batch whose from-main ship holds or waits for the ship lock; [] on any error (#1365)."""
    try:
        import ship_lock
        parked = [b["id"] for b in data["batches"] if b["state"] == "parked"]
        if not parked:
            return []
        path, now = ship_lock.lock_path(data["repo"]), _now_ms()
        h: dict[str, Any] | None = ship_lock.holder(path)
        held = h["batch"] if h and now - h["time"] <= ship_lock.STALE_MS else None
        queued = {e.get("batch") for e in ship_lock.waiters(path, now)}
        out = []
        for bid in parked:
            how = "holds" if bid == held else "waits for" if bid in queued else None
            if how:
                out.append(f"run end: {bid} is parked and a ship of it (merge --from-main) {how} the ship lock; fleet off does not stop it")
        return out
    except Exception:  # a hint only: never break the run end
        return []


def _leave_fleet(sd: Path) -> int | None:  # take run `sd` out of a shared fleet: its stopped workers and its link go (#1459); the count, None without a link
    import fleet_io
    import fleet_state
    link = sd / "fleet.json"
    if not link.is_symlink():
        return None
    with fleet_state.locked(sd):
        data = fleet_state.load(sd)
        me = sd.resolve()
        gone = [w for w, v in data["workers"].items() if v.get("state") == "stopped" and (r := fleet_io.run_of(v)) is not None and r.resolve() == me]
        for w in gone:
            del data["workers"][w]
        fleet_state.save(sd, data)
    link.unlink()
    return len(gone)


def _session_fleet() -> Path | None:  # the folder of the session's fleet pointer (#1464); None without one
    try:  # a hint: it never fails the run end
        import fleet_state
        d = fleet_state.session_fleet()
        return None if d is None else Path(d).resolve()
    except Exception:
        return None


def _run_end_lines(root: Path, sd: Path, data: dict[str, Any]) -> list[str]:
    import contextlib
    import io
    if os.environ.get("SUPERLITE_FLEET_WORKER"):
        return []
    batches = data["batches"]
    if not batches or any(b["state"] in ("planned", "running", "needs_decision") or bs.resumable(data, b) for b in batches):
        return []
    import fleet
    import fleet_io
    import fleet_state
    if not fleet_state.is_on(sd):
        return []
    try:
        import main_cost
        main_cost.record_main(root)
    except Exception:
        pass
    head = "run end: every batch shipped or parked; "
    ships = ship_lines(data)
    fstate: dict[str, Any] = fleet_state.load(sd)
    workers = fstate.get("workers", {})
    num = lambda w: int(re.sub(r"\D", "", w) or 0)
    live = sorted((w for w, v in workers.items() if v.get("state") != "stopped"), key=num)
    own = [w for w in live if fleet_io.of_run(sd, workers[w])]
    other = " ".join(w for w in live if w not in own)
    if own:
        way = (f"sl fleet stop --all --plan {sd} stops them; the fleet stays on for other runs (live workers {other})" if other
               else "sl fleet off stops and clears them")
        return [head + f"live workers {' '.join(own)} still run: {way}"] + ships
    if other:  # another run's worker lives: this run only leaves the fleet (#1459)
        n = _leave_fleet(sd)
        left = "" if n is None else f"; this run's link removed (stopped workers cleared: {n})"
        return [head + f"fleet stays on for other runs (live workers {other}){left}"] + ships
    before = _session_fleet()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = fleet.main(["off", "--plan", str(sd)])
    except (Exception, SystemExit) as e:
        return [head + f"sl fleet off failed ({e}): run it again"] + ships
    if rc:
        return [head + f"sl fleet off failed ({rc}): run it again"] + ships
    back = _session_fleet()
    again = f"; this session's fleet is {back} now" if back is not None and back != before else ""
    return [head + f"fleet off (stopped workers cleared: {len(workers)}){again}"] + ships


def urgent(line: str) -> bool:  # a line main must see now: a question or a park
    return bool(re.match(r"\S+ (needs_decision |parked: )", line))


def retry_refusal(line: str) -> bool:  # a start refusal that a later start can clear
    if not line.startswith("BLOCKED:"):
        return False
    if (line == "BLOCKED: no account with headroom" or f" lead did not start{NO_HEADROOM}" in line) and usage_limits.active():  # accounts wait on a usage limit: the paused lead resumes later (#1692)
        return True
    return any(x in line for x in ("waiting for disk:", "is still running", "no free slot", " waits for ", "shares files with running")) or line.endswith(", or --over-limit")


def parked_lines(p: Path, skip: Container[str] = ()) -> list[str]:  # one line per parked batch with the way back (#1313)
    out = []
    batches = bs.load(p)["batches"]
    done = {b["id"] for b in batches if b.get("state") == "shipped"}
    for b in batches:
        if b.get("state") != "parked" or b["id"] in skip:
            continue
        bid = b["id"]
        r = _cut(_flat(b.get("reason") or "-"), bid)
        after = b.get("after")
        if after:
            left = [x for x in after if x not in done]
            way = (f"; sl backlog run resumes it once {' and '.join(left)} shipped, sl backlog start {bid} now" if left
                   else f"; {' and '.join(after)} shipped: sl backlog run or sl backlog start {bid} resumes it")
        else:
            way = "" if f"sl backlog start {bid}" in r else f"; sl backlog start {bid} resumes it"
        out.append(f"{bid} is parked: {r}{way}")
    return out


def planned_lines(p: Path) -> list[str]:  # one line per planned batch: what it waits on, or how it starts (#1365)
    data = bs.load(p)
    active = [x for x in data["batches"] if x["state"] in ACTIVE]
    out = []
    for b in [x for x in data["batches"] if x["state"] == "planned"]:
        bid = b["id"]
        wait = bs.waits_for(data, b)
        other = next((o for o in active if bc.serial_files(b, o)), None)
        if wait:
            why = f": waits for {wait}"
        elif other:
            why = f": shares files with {other['state']} {other['id']}"
        elif _unanswered(b):
            why = ": open decisions (sl backlog decide --print)"
        else:
            why = f"; sl backlog start {bid} or sl backlog run starts it"
        out.append(f"{bid} is planned{why}")
    return out


def slot_waits(data: dict[str, Any], cap: int) -> list[str]:  # the startable batches that only lack a slot (#1365)
    active = sum(1 for b in data["batches"] if b["state"] in ACTIVE)
    return [] if cap > active else bs.startable(data, active + len(data["batches"]))


def _with_parked(p: Path, ends: list[str], lines: Iterable[str] = ()) -> list[str]:  # run end lines plus the parked batches no round line named
    if not ends:
        return ends
    return ends + parked_lines(p, skip=tuple(m.group(1) for m in (re.match(r"(B\d+) parked:", x) for x in lines) if m))


def _no_running(root: Path, sd: Path, p: Path, extra: Iterable[str] = (), head: str = "no running batch") -> int:
    print("\n".join([head, *parked_lines(p), *planned_lines(p), *extra, *run_end(root, sd, p)]), flush=True)
    return 0


def cmd_wait(a: argparse.Namespace) -> int:
    root = _root()
    try:
        import main_cost
        main_cost.note_session(root)
    except Exception:
        pass
    sd, p = root / ".superlite", bs.path(root)
    if not any(b["state"] == "running" or (b["state"] == "parked" and b.get("lead")) for b in bs.load(p)["batches"]):
        print("\n".join(["no running batch", *parked_lines(p), *run_end(root, sd, p)]))
        return 0
    window = getattr(a, "window", 0) or 0
    deadline = time.monotonic() + a.timeout
    first = None  # when the first round with lines ended (a window only)
    while True:
        lines = _round(root, sd, p, {})
        if lines:
            mline = machine_park_line(lines)
            if window <= 0 or any(urgent(x) for x in lines):
                print("\n".join(([mline] if mline else []) + lines + _with_parked(p, run_end(root, sd, p), lines)))
                return 0
            print("\n".join(([mline] if mline else []) + lines), flush=True)
            if first is None:
                first = time.monotonic()
        if not any(b["state"] == "running" for b in bs.load(p)["batches"]):
            if first is not None:
                ends = _with_parked(p, run_end(root, sd, p))
                if ends:
                    print("\n".join(ends))
                return 0
            print("\n".join(["no running batch", *parked_lines(p), *run_end(root, sd, p)]))
            return 0
        if first is not None and (time.monotonic() - first >= window or time.monotonic() >= deadline):
            ends = _with_parked(p, run_end(root, sd, p))
            if ends:
                print("\n".join(ends))
            return 0
        if time.monotonic() >= deadline:
            print("TIMEOUT")
            return 0
        time.sleep(a.poll)


def take_fleet(sd: Path) -> str | None:  # move the run's fleet to the session that runs `sl backlog run` (#1603); the stderr line, or None when nothing moved
    import fleet_state
    if not fleet_state.is_on(sd):
        return None
    me = fleet_state.owner()
    sid = me.get("owner_session")
    if not sid:
        return None
    with fleet_state.locked(sd):
        data = fleet_state.load(sd)
        if not data.get("on"):  # fleet went off while this waited for the lock
            return None
        old = data.get("owner_session")
        if old == sid:  # this session owns it: only a missing pointer needs repair
            if fleet_state.session_fleet(sid) is None:
                fleet_state.remember(sd, sid)
            return None
        mine = fleet_state.session_fleet(sid)
        if mine is not None and Path(mine).resolve() != fleet_state.path(sd).parent.resolve():
            return None
        data.pop("owner_pid", None)
        data.update(me)
        fleet_state.save(sd, data)
    kept = fleet_state.remember(sd, sid) is not None
    return f"fleet: owner_session moved from {str(old)[:8]} to {sid[:8]} (sl backlog run runs here)" + ("" if kept else "; the session pointer was not written")


def cmd_run(a: argparse.Namespace) -> int:
    """Start, wait, start again until a batch needs main (#673)."""
    import contextlib
    import io
    if os.environ.get("SUPERLITE_FLEET_WORKER"):
        return _refuse("sl backlog run runs only in the main session")
    root = _root()
    moved = take_fleet(root / ".superlite")
    if moved:
        print(moved, file=sys.stderr)
    try:
        import main_cost
        main_cost.note_session(root)
    except Exception:
        pass
    import backlog
    sd, p = root / ".superlite", bs.path(root)
    deadline = time.monotonic() + a.timeout
    drain = a.drain  # start nothing; end after the last lead (#1365)
    due, retry, last, seen = not drain, False, 0.0, set()
    shown = None  # the cap of the last printed cap: line
    held, config_line = None, None  # the hold line printed since a batch ran; the printed run config line
    cap, shipped = a.cap, set()  # shipped ids as of the last start round
    shipped_now = lambda: {b["id"] for b in bs.load(p)["batches"] if b["state"] == "shipped"}
    while True:
        if not drain and (due or (retry and time.monotonic() - last >= a.retry)):
            backlog.set_standing(root)
            cap = a.cap
            if cap is None:  # read the cap again for each start round
                data = bs.load(p)
                if any(b["state"] == "planned" or bs.resumable(data, b) for b in data["batches"]):
                    import backlog_cap
                    cap, cap_line = backlog_cap.start_cap(root, a.model, a.config)
                    if cap != shown:
                        print(cap_line, flush=True)
                        shown = cap
                else:
                    import backlog_cap
                    cap = backlog_cap.FIXED_CAP
            ns = argparse.Namespace(batch=[], cap=cap, model=a.model, config=a.config, machine_wait=a.machine_wait, over_limit=a.over_limit, config_line=config_line)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cmd_start(ns)
            due, last = False, time.monotonic()
            config_line, shipped = getattr(ns, "config_line", config_line), shipped_now()
            out = [x for x in buf.getvalue().splitlines() if x != "no startable batch"]
            retry = any(retry_refusal(x) for x in out)
            show = [x for x in out if not (retry_refusal(x) and x in seen)]
            seen.update(x for x in out if retry_refusal(x))
            fatal = any(x.startswith("BLOCKED:") and not retry_refusal(x) for x in out)
            if show or fatal:
                print("\n".join(show + (run_end(root, sd, p) if fatal else [])), flush=True)
            if fatal:
                return 3 if rc == 3 else 2
        lines = _round(root, sd, p, {})
        if lines:
            mline = machine_park_line(lines)
            stop = any(urgent(x) and not (drain and " parked: " in x) for x in lines)  # a drain goes on after a park
            end = _with_parked(p, run_end(root, sd, p), lines) if stop else []
            print("\n".join(([mline] if mline else []) + lines + end), flush=True)
            if stop:
                return 0
            due = True
            continue
        if not drain and shipped_now() != shipped:  # main shipped a batch: start again
            due = True
            continue
        data = bs.load(p)
        if any(b["state"] == "running" for b in data["batches"]):
            held = None
        else:
            ids = [] if drain else slot_waits(data, cap)
            if not ids:
                return _no_running(root, sd, p, head="drained: no lead runs" if drain else "no running batch")
            hold = f"waiting for room: cap {cap}; start retried every {a.retry} s until --timeout"
            asks = [b["id"] for b in data["batches"] if b["state"] == "needs_decision"]
            if asks:
                how = ", ".join(f"{x} (sl backlog decide --print --batch {x})" for x in asks)
                hold += f"; {' '.join(ids)} wait; needs_decision: {how}"
            if hold != held:
                print(hold, flush=True)
                held = hold
            retry = True
        if time.monotonic() >= deadline:
            print("TIMEOUT", flush=True)
            return 0
        time.sleep(a.poll)


def _answers(f: str | Path, questions: Sequence[object] = ()) -> tuple[dict[str, str] | None, dict[str, str], dict[str, Any], str]:  # -> (answers, by map, steps, error)
    try:
        obj = json.loads(Path(f).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return None, {}, {}, f"cannot read {f}: {e}"
    ans = obj.get("answers") if isinstance(obj, dict) else None
    if not isinstance(ans, dict) or not 1 <= len(ans) <= 4:
        return None, {}, {}, "answers: 1 to 4 entries"
    out = {}
    for k, v in ans.items():
        if not isinstance(k, str) or _ctrl(k):
            return None, {}, {}, f"bad answer for {_clean(str(k))[:60]}"
        q = next((x for x in questions if isinstance(x, dict) and x.get("question") == k), {})
        text, why = ba.answer_text(v, ba.labels_of(q), False)
        if text is None:
            return None, {}, {}, f"bad answer for {_clean(k)[:60]}: {why}"
        out[k] = text
    by, err = bc.answer_by(obj, out)
    if err:
        return None, {}, {}, err
    steps, err = ba.answer_steps(obj, out, {x["question"]: x for x in questions if isinstance(x, dict) and isinstance(x.get("question"), str)})
    return (out, by, steps, "") if not err else (None, {}, {}, err)


def _stamp_cmd_layer(command: str) -> str | None:  # the layer of a `python3 scripts/test_layers.py stamp <layer> ...` step command, read as argv; None for any other command, a shell operator or an unbalanced quote
    lex = shlex.shlex(command, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        argv = list(lex)
    except ValueError:
        return None
    if len(argv) < 4 or argv[0] not in ("python3", "python") or argv[1] != "scripts/test_layers.py" or argv[2] != "stamp" or argv[3] not in ("unit", "headless", "tui", "evals"):
        return None
    return None if any(set(x) <= set("();<>|&") for x in argv) else argv[3]  # an unquoted operator would chain another command


def stamp_layer(question: dict[str, Any], answer: str, step: dict[str, Any] | None) -> str | None:
    """The layer main must stamp for this answer (#1701), or None: from a main step's stamp command, else from an answer that picks a stamp."""
    if step:
        return _stamp_cmd_layer(str(step.get("command", ""))) if step.get("runs") == "main" else None
    label = answer.split("; note: ", 1)[0].strip()
    offered = ba.labels_of(question)  # the labels without ` (Recommended)`, like the parsed answer
    if (offered and label not in offered) or not re.search(r"\bstamps?\b", label, re.I) or not re.search(r"\bby ruling\b", label, re.I):
        return None
    if re.search(r"\b(no|not|never|don't|do not|without)\b|n't\b", label, re.I):
        return None
    named = {"evals" if x.lower().startswith("eval") else x.lower() for x in re.findall(r"\b(unit|headless|tui|evals?)\b", label, re.I)}
    if len(named) > 1:
        return None
    if named:
        return next(iter(named))
    m = re.search(r"\b(unit|headless|tui|evals?)\b", str(question.get("question", "")), re.I)
    return ("evals" if str(m.group(1)).lower().startswith("eval") else str(m.group(1)).lower()) if m else None


def _stamp(wt: Path, batch: str, n: int, qs: Sequence[object], ans: dict[str, str], by: dict[str, str], steps: dict[str, Any]) -> tuple[list[str], str]:
    """Run the stamp of each answered question in the batch worktree: (lead message parts, error); a failure stops before any answer file exists."""
    parts: list[str] = []
    stamped: list[str] = []
    if not (wt / "scripts" / "test_layers.py").is_file():
        return parts, ""
    for k, text in ans.items():
        q = next((x for x in qs if isinstance(x, dict) and x.get("question") == k), {})
        layer = stamp_layer(q, text, steps.get(k))
        if not layer:
            continue
        who = "Max" if by.get(k) == "user" else "main"
        label = text.split("; note: ", 1)[0].strip()
        done = f"; already stamped: {', '.join(stamped)} (the store and progress.md keep them)" if stamped else ""
        try:
            r = subprocess.run([sys.executable, "scripts/test_layers.py", "stamp", layer, "--ruling", f"{who}'s answer to {batch} question {n}: {label}", "--root", str(wt)],
                               cwd=wt, capture_output=True, text=True, timeout=120)
        except (subprocess.TimeoutExpired, OSError) as e:
            return parts, f"{batch} stamp {layer} failed ({type(e).__name__}): {_clean(str(e))[-300:]}{done}"
        if r.returncode:
            return parts, f"{batch} stamp {layer} failed ({r.returncode}): {_clean((r.stderr or r.stdout).strip())[-300:]}{done}"
        stamped.append(layer)
        lines = (r.stdout or "").strip().splitlines()
        out = lines[-1] if lines else "stamped"
        steps.pop(k, None)
        parts.append(STAMPED.format(layer=layer, out=out))
        print(f"{batch} stamped {layer}: {out}")
    return parts, ""


def cmd_answer(a: argparse.Namespace) -> int:
    import fleet_io
    if os.environ.get("SUPERLITE_FLEET_WORKER"):  # only Max's session runs this; never a lead or worker
        return _refuse("sl backlog_run answer runs only in the main session")
    root = _root()
    sd, p = root / ".superlite", bs.path(root)
    try:
        b = bs.batch(bs.load(p), a.batch)
    except KeyError:
        return _refuse(f"unknown batch {a.batch}")
    if b["state"] != "needs_decision":
        return _refuse(f"{a.batch} is {b['state']}, not waiting for an answer")
    ed = Path(b["worktree"]) / ".superlite"
    q = ed / "question.json"
    try:
        qs = json.loads(q.read_text(encoding="utf-8")).get("questions") or []
    except (OSError, ValueError, AttributeError):
        qs = []
    ans, by, steps, err = _answers(a.file, qs)
    if ans is None:
        return _refuse(err)
    n = int(b.get("questions", 0)) + 1
    stamped, err = _stamp(Path(b["worktree"]), a.batch, n, qs, ans, by, steps)
    if err:
        return _refuse(err)
    if q.is_file():
        q.replace(ed / f"question-{n}.json")
    af = ed / f"answer-{n}.json"
    af.write_text(json.dumps({"answers": ans, "by": by, **({"steps": steps} if steps else {})}, indent=2), encoding="utf-8")

    def mark(d: dict[str, Any]) -> None:
        x = bs.batch(d, a.batch)
        x.setdefault("answers", {}).update(ans)
        x.setdefault("answered_by", {}).update(by)
        ba.add_steps(x, steps) if steps else None
        x.update({"questions": n, "state": "running", "since": _now_ms(), "reprompted": False, "question_reprompted": False, "idle_reprompted": False, "idle_at": 0})
    bs.update(p, mark)
    if "main" in by.values():
        msg = ANSWER_MAIN.format(af=af)
    else:
        msg = f"Max answered your question: read {af} (record it as a Ruling), then go on with the batch."
    msg += (" " + ba.steps_text(steps)) if steps else ""
    msg += "".join(" " + s for s in stamped)
    rc = fleet_io.main(["send", b["lead"], "--text", msg, "--plan", str(sd)])
    if rc:
        bs.update(p, lambda d: bs.batch(d, a.batch).__setitem__("state", "needs_decision"))
        return 3
    print(f"{a.batch} answered: {af.name} sent to {b['lead']}")
    return 0


def cmd_tell(a: argparse.Namespace) -> int:
    import fleet_io
    if os.environ.get("SUPERLITE_FLEET_WORKER"):  # only Max's session runs this; never a lead or worker
        return _refuse("sl backlog tell runs only in the main session")
    root = _root()
    sd, p = root / ".superlite", bs.path(root)
    try:
        b = bs.batch(bs.load(p), a.batch)
    except KeyError:
        return _refuse(f"unknown batch {a.batch}")
    if b["state"] == "needs_decision":
        return _refuse(f"{a.batch} waits for an answer: sl backlog answer {a.batch} --file F")
    if b["state"] != "running" or not b.get("lead"):
        return _refuse(f"{a.batch} is {b['state']}; only a running batch has a lead to tell")
    if not a.text.strip() or len(a.text) > 2000 or _ctrl(a.text):
        return _refuse("--text: 1 to 2000 characters, no control characters")
    if fleet_io.main(["send", b["lead"], "--text", TELL.format(text=a.text), "--plan", str(sd)]):
        return _refuse(f"{a.batch} lead {b['lead']} not told (fleet send failed)", 3)
    print(f"{a.batch} told lead {b['lead']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="backlog_run", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--plan", help="accepted and ignored (#336)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("batch", nargs="*")
    s.add_argument("--cap", type=int, default=None)
    s.add_argument("--model", default=None)
    s.add_argument("--config", default=None)
    s.add_argument("--machine-wait", type=float, default=100)
    s.add_argument("--over-limit", action="store_true")
    s.add_argument("--room-wait", type=float, default=0, help="retry the named batches that only lack a free slot for up to S seconds")
    s.add_argument("--retry", type=int, default=300, help="seconds between --room-wait retries")
    w = sub.add_parser("wait")
    w.add_argument("--timeout", type=int, default=21600)
    w.add_argument("--poll", type=int, default=10)
    w.add_argument("--window", type=int, default=0)
    r = sub.add_parser("run")
    r.add_argument("--timeout", type=int, default=43200)
    r.add_argument("--poll", type=int, default=10)
    r.add_argument("--cap", type=int, default=None)
    r.add_argument("--model", default=None)
    r.add_argument("--config", default=None)
    r.add_argument("--machine-wait", type=float, default=100)
    r.add_argument("--over-limit", action="store_true")
    r.add_argument("--retry", type=int, default=300)
    r.add_argument("--drain", action="store_true", help="start nothing new; report each running lead's end and end with the last one")
    an = sub.add_parser("answer")
    an.add_argument("batch")
    an.add_argument("--file", required=True, help='answers file {"answers": {question: answer}, "by": "user"|"main"|{question: "user"|"main"}}; "by" is required')
    t = sub.add_parser("tell")
    t.add_argument("batch")
    t.add_argument("--text", required=True)
    for sp in dict.fromkeys(sub.choices.values()):
        if "--plan" not in sp._option_string_actions:
            sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")
    a = ap.parse_args(argv)
    return {"start": cmd_start, "wait": cmd_wait, "run": cmd_run, "answer": cmd_answer, "tell": cmd_tell}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
