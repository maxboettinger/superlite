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
# Complexity notation: b = batches, w = workers, m = lines of metrics.jsonl
from __future__ import annotations  # O(1)

import argparse  # O(1)
import json  # O(1)
import re  # O(1)
import shlex  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import os  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Container, Iterable, Mapping, Sequence  # O(1)
    from types import ModuleType  # O(1)

HERE = Path(__file__).resolve().parent  # O(1)
sys.path.insert(0, str(HERE))  # O(1)
import backlog_answer as ba  # noqa: E402 | O(1)
import backlog_brief as bb  # noqa: E402 | O(1) imported here, so a test's stub of lead_brief in sys.modules leaves cut_note and summary real
import backlog_checks as bc  # noqa: E402 | O(1)
import backlog_state as bs  # noqa: E402 | O(1)
import testcmd  # noqa: E402 | O(1)
import usage_limits  # noqa: E402 | O(1)
import run_config  # noqa: E402 | O(1)
import experiment  # noqa: E402 | O(1)

ACTIVE = ("running", "needs_decision")
STATUS = re.compile(r"\bStatus:\s*\**\s*(DONE_WITH_CONCERNS|DONE|NEEDS_DECISION|NEEDS_CONTEXT|BLOCKED)\b", re.I)
NO_CHANGE = re.compile(r"(?i)\bStatus:\s*\**\s*DONE\**\s+no[- ]change\s*:\s*(\S[^\n]*)")  # O(1)
PLANNED = re.compile(r"(?i)\bStatus:\s*\**\s*DONE\**\s+planned\s*:\s*`?([^\s`]+)")  # O(1)
CTRL = re.compile(r"[\x00-\x1f\x7f]")  # O(1)
REASON_MAX = 2000  # O(1) characters of a parked or no-change reason kept whole
REPROMPT = ("superlite: your last turn ended without a status line. Go on with the batch; end your turn only with "
            "Status: DONE, DONE_WITH_CONCERNS, NEEDS_CONTEXT or BLOCKED, or write .superlite/question.json and end with "
            "Status: NEEDS_DECISION.")
REPROMPT_PLAN = REPROMPT.replace("Status: DONE, ", "Status: DONE planned: <plan path>, DONE, ", 1)  # O(1) a planning lead's re-prompt (#732)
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
LAPSED = ("Claude Code can't use your Claude subscription", "Claude Code can’t use your Claude subscription")  # O(1)
TELL = "superlite: main says (sl backlog tell): {text}"

CLEANUP = Path(".superlite") / "cleanup-cmd.json"  # O(1)
CLEANUP_TIMEOUT = 600  # O(1)
IDLE_MIN = 10  # O(1) minutes of silence before an idle lead is re-prompted (run config lead.idle_minutes overrides; 0 is off)
IDLE = ("superlite: backlog wait saw no stop event, no command running and no session-file write from you for {minutes} min. "
        "Go on with the batch where you left off; never end a turn while your workers run, and end your turn only with a Status line "
        "(Status: DONE, DONE_WITH_CONCERNS, NEEDS_CONTEXT or BLOCKED), or write .superlite/question.json and end with Status: NEEDS_DECISION. "
        "If every task is committed and your full suite is green, nothing is left to build: go on to the finish your brief names "
        "(the final review, sl finish --plan .superlite, the full run its stamp: line names, then sl backlog ship {bid} lock, bump and merge).")  # O(1)
SHELLS = ("sh", "bash", "zsh", "dash", "fish", "ksh", "tcsh", "csh")  # O(1)
GONE_MS = 30000  # O(1)
GONE = ("superlite: the Herdr panes of your fleet workers {ids} are gone (a crash?), so their tasks will never report. "
        "Run `{sl} fleet stop {ids} --plan .superlite`, then dispatch their unfinished tasks again.")


def _root() -> Path:
    return bs.main_root(Path.cwd())  # O(1) + spawn


def _now_ms() -> int:
    return int(time.time() * 1000)  # O(1)


def _run(cmd: Sequence[str], cwd: str | Path) -> tuple[int, str]:
    try:  # O(1)
        r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)  # O(cmd)
    except OSError as e:  # O(1)
        return 127, str(e)  # O(1)
    return r.returncode, (r.stdout + r.stderr).strip()  # O(out)


def _ctrl(s: str) -> bool:
    return any(_bad(c) for c in s)  # O(len)


def _bad(c: str) -> bool:  # O(1)
    return (ord(c) < 32 and c not in "\n\t") or ord(c) == 127  # O(1)


def _clean(t: str) -> str:  # O(len)
    return "".join("?" if _bad(c) else c for c in t)[:120]  # O(len)


LEDGER_COMMIT = re.compile(r"^- commit ([A-Z]{1,3}\d+[A-Za-z]?) (\S+) (.*)$")  # O(1)
REVIEW_ROLES = ("package-reviewer", "final-reviewer")  # O(1)


def _json(path: Path) -> object:  # O(file size)
    try:  # O(file size)
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))  # O(file size)
    except (OSError, ValueError, RecursionError):  # O(1)
        return None  # O(1)


def _progress_lines(sd: Path) -> list[str]:  # O(ledger + reports log reports)
    """What the parked lead already did: checkpoints, reviews, the last full run and the steps left (#829)."""
    done: dict[str, str] = {}  # O(1)
    try:  # O(ledger size)
        for ln in (sd / "progress.md").read_text(encoding="utf-8", errors="replace").splitlines():  # O(lines)
            m = LEDGER_COMMIT.match(ln)  # O(len)
            if m:  # O(1)
                done[m.group(1)] = f"{m.group(1)} {m.group(2)} {m.group(3).strip()}"  # last line per task wins, first-seen order | O(len)
    except OSError:  # O(1)
        pass  # O(1)
    shown = [_clean(x) for x in list(done.values())[:5]]  # O(1)
    more = f" (+{len(done) - 5} more)" if len(done) > 5 else ""  # O(1)
    lines = ["- Checkpointed tasks (ledger .superlite/progress.md; hidden checkpoints are not in the commits above): "
             + str(len(done)) + (": " + "; ".join(shown) + more if done else "")]  # O(1)
    reps = []  # O(1)
    for f in (sd / "fleet" / "reports").glob("*.json"):  # O(r)
        d = _json(f)  # O(file size)
        if not isinstance(d, dict) or d.get("role") not in REVIEW_ROLES:  # O(1)
            continue  # O(1)
        try:  # O(1)
            mt = f.stat().st_mtime  # O(1)
        except OSError:  # O(1)
            continue  # O(1)
        reps.append((mt, f.name, d))  # O(1)
    reps.sort(key=lambda r: (r[0], r[1]))  # oldest first | O(r log r)
    items = [_clean(f"{d.get('label', '?')} {d.get('status', '?')} ({d['role']})") for _, _, d in reps[-5:]]  # O(1)
    earlier = f"(+{len(reps) - 5} earlier); " if len(reps) > 5 else ""  # O(1)
    lines.append("- Reviews (.superlite/fleet/reports): " + str(len(reps)) + (": " + earlier + "; ".join(items) if reps else ""))  # O(1)
    full, label = None, ".superlite/test-summary-full.json"  # O(1)
    if (sd / "test-summary-full.json").is_file():  # O(1)
        full = _json(sd / "test-summary-full.json")  # O(file size)
    else:  # O(1)
        cand = _json(sd / "test-summary.json")  # O(file size)
        if isinstance(cand, dict) and cand.get("mode") == "full":  # O(1)
            full, label = cand, ".superlite/test-summary.json"  # O(1)
    green = False  # O(1)
    shown_run = "none"  # O(1)
    if isinstance(full, dict) and isinstance(full.get("passed"), int) and isinstance(full.get("failed"), int):  # O(1)
        shown_run = f"{full['passed']} passed, {full['failed']} failed"  # O(1)
        green = full["failed"] == 0 and full["passed"] > 0  # O(1)
    lines.append(f"- Last full run ({label}): {shown_run}")  # O(1)
    finals = [d for _, _, d in reps if d["role"] == "final-reviewer"]  # O(r)
    st = str(finals[-1].get("status", "")) if finals else ""  # O(1)
    approved = st.startswith("APPROVED") and not st.startswith("APPROVED (partial")  # O(1)
    left = [x for x, need in (("final review", not approved), ("full suite", not green), ("ship", True)) if need]  # O(1)
    lines.append("- Steps left after the park: " + ", ".join(left))  # O(1)
    return lines  # O(1)


def _resume_state(batch: dict[str, Any], wt: Path, branch: str) -> list[str]:
    cut = _clean  # O(1)
    rc, ref = _run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], wt)  # O(cmd)
    base = ref.split("/", 1)[1] if rc == 0 and "/" in ref else "main"  # O(1)
    out = [f"Previous lead {batch['lead']}: parked ({_clean(' '.join(str(batch['reason']).split()))}); its work stays in this worktree. "
           "Read it before you plan; keep, finish or drop each part on purpose:"]  # O(1)
    rc, log = _run(["git", "log", "--format=%h %s", f"origin/{base}..HEAD"], wt)  # O(cmd)
    lines = [cut(x) for x in log.splitlines() if x.strip()] if rc == 0 else []  # O(lines)
    more = f" (+{len(lines) - 5} more)" if len(lines) > 5 else ""  # O(1)
    head = f"- Commits on {branch} not on origin/{base}: "  # O(1)
    out.append(head + (f"{len(lines)}" + (": " + "; ".join(lines[:5]) + more if lines else "") if rc == 0 else "unknown (git log failed)"))  # O(1)
    rc, st = _run(["git", "status", "--short"], wt)  # O(cmd)
    files = [cut(x.strip()) for x in st.splitlines() if x.strip()] if rc == 0 else []  # O(lines)
    more = f" (+{len(files) - 10} more)" if len(files) > 10 else ""  # O(1)
    out.append("- Uncommitted files: " + (f"{len(files)}" + (": " + ", ".join(files[:10]) + more if files else "") if rc == 0 else "unknown (git status failed)"))  # O(1)
    out.extend(_progress_lines(wt / ".superlite"))  # O(ledger + reports)
    names = [x.name for x in sorted((wt / ".superlite").glob("answer-*.json"))]  # O(a log a)
    if names:  # O(1)
        out.append(ANSWERS_LINE.format(names=", ".join(names)))  # O(a)
    if batch.get("bg_at_park"):  # O(1)
        out.append(BG_LINE.format(cmds="; ".join(f"`{cut(str(c))[:80]}`" for c in batch["bg_at_park"])))  # O(c)
    return out  # O(1)


def _holds_task(w: dict[str, Any]) -> bool:  # O(1)
    if not w.get("task") or w.get("state") not in ("busy", "blocked"):  # O(1)
        return False  # O(1)
    sent = w.get("sent")  # O(1)
    return not (sent and int(w.get("collected") or 0) == int(sent))  # a taken report holds no task | O(1)


def _gone(p: Path, sd: Path, b: dict[str, Any], states: Mapping[str, object]) -> list[str]:
    import fleet_io
    import fleet_state
    lsd, bid = Path(b["worktree"]) / ".superlite", b["id"]  # O(1)
    old = b.get("gone_seen") or {}  # O(1)
    done = list(b.get("gone_workers") or [])  # O(1)
    now = _now_ms()  # O(1)
    seen = {}  # O(1)
    fstate: dict[str, Any] = fleet_state.load(lsd)  # O(w)
    cands = {wid: w for wid, w in fstate.get("workers", {}).items() if _holds_task(w) and w.get("role") != "layer" and wid not in done}  # O(w)
    remote: dict[str, Any] = {}  # O(1) set below whenever a worker has a machine
    if any(w.get("machine") for w in cands.values()):  # one listing per call, asked of the workers' own machines, no sync | O(1)
        import fleet_remote_worker
        remote = fleet_remote_worker.states(lsd, sync=False)  # O(w + a)
    for wid, w in cands.items():  # O(w)
        listed = states if not w.get("machine") else remote  # O(1)
        if fleet_state.name_of(lsd, wid, w) not in listed:  # O(1)
            seen[wid] = old.get(wid, now)  # O(1)
    due = [wid for wid, t in seen.items() if now - t >= GONE_MS]  # O(w)
    keep = {wid: t for wid, t in seen.items() if wid not in due}  # O(w)
    if keep != old or due:  # O(1)
        bs.update(p, lambda d: bs.batch(d, bid).update({"gone_seen": keep, "gone_workers": done + due}))  # O(size)
    if not due:  # O(1)
        return []  # O(1)
    ids = " ".join(due)  # O(w)
    rc = fleet_io.main(["send", b["lead"], "--text", GONE.format(ids=ids, sl=HERE / "sl"), "--plan", str(sd)])  # O(w)
    out = [f"{bid} worker panes gone: {ids}; lead {b['lead']} " + ("not told (send failed)" if rc else "told")]  # O(1)
    by = {}  # O(1)
    for wid in due:  # O(w)
        m = cands[wid].get("machine")  # O(1)
        if m:  # O(1)
            by.setdefault(m, []).append(wid)  # O(1)
    for m, wids in by.items():  # O(m)
        try:  # O(1)
            import fleet_placement  # O(1) lazy
            out.append(fleet_placement.skip_gone(lsd, m, wids))  # O(k)
        except Exception:  # O(1)
            pass  # O(1)
    return out  # O(1)


def _lead_pid(sid: str, wt: Path) -> int | None:
    import state
    try:  # O(1)
        lines = (state.home() / "sessions" / sid).read_text(encoding="utf-8").splitlines()  # O(1)
        if len(lines) > 1 and lines[1].strip().isdigit():  # O(1)
            return int(lines[1].strip())  # O(1)
    except OSError:  # O(1)
        pass  # O(1)
    own = json.loads((wt / ".superlite" / "fleet.json").read_text(encoding="utf-8"))  # O(1)
    pid = own.get("owner_pid")  # O(1)
    return pid if own.get("owner_session") == sid and isinstance(pid, int) else None  # O(1)


def _probe(sd: Path, data: dict[str, Any], b: dict[str, Any], states: dict[str, Any]) -> int | None:
    import fleet
    import fleet_io
    import fleet_state
    import machine_load
    import run_config
    import ship_lock
    wt = Path(b["worktree"])  # O(1)
    lim = (run_config.active(wt / ".superlite").get("lead") or {}).get("idle_minutes")  # O(1)
    lim = IDLE_MIN if lim is None else int(lim)  # O(1)
    if lim <= 0 or _unanswered(b):  # O(q)
        return None  # O(1)
    held = ship_lock.holder(ship_lock.lock_path(data.get("repo", "")))  # O(1)
    if isinstance(held, dict) and held.get("batch") == b["id"]:  # O(1)
        return None  # O(1)
    if "rows" not in states:  # O(1)
        states["rows"] = fleet.hc.agents()  # O(w)
    row = next((r for r in states["rows"] if r.get("name") == b.get("agent")), None)  # O(w)
    fstate: dict[str, Any] = fleet_state.load(sd)  # O(w)
    w = fstate.get("workers", {}).get(b["lead"]) or {}  # O(w)
    sid = fleet.hc.session_of(row) if row else None  # O(1)
    if not row or not (sid or w.get("session")):  # O(1)
        return None  # O(1)
    sid = sid or w["session"]  # O(1)
    launch = w.get("launch") or {}  # O(1)
    cfg = Path((launch.get("env") or {}).get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")  # O(1)
    pd = cfg / "projects" / fleet_io.project_dir(launch.get("cwd") or b["worktree"])  # O(1)
    files = [pd / f"{sid}.jsonl", *(pd / sid).rglob("*.jsonl")]  # O(files)
    mt = [int(f.stat().st_mtime * 1000) for f in files if f.is_file()]  # O(files)
    if not mt:  # O(1)
        return None  # O(1)
    sil = _now_ms() - max(max(mt), int(b.get("since") or 0), int(b.get("idle_at") or 0))  # O(1)
    if sil < lim * 60000:  # O(1)
        return None  # O(1)
    pid = _lead_pid(sid, wt)  # O(1)
    if not pid:  # O(1)
        return None  # O(1)
    try:  # O(1)
        os.kill(pid, 0)  # O(1)
    except PermissionError:  # O(1)
        pass  # alive, another user's process
    except OSError:  # O(1)
        return None  # O(1)
    if any(pp == pid and Path(c.split()[0] if c.split() else "").name.lstrip("-") in SHELLS for _, pp, _, c in machine_load._ps()):  # O(p)
        return None  # O(p)
    return sil  # O(1)


def idle_silence(sd: Path, data: dict[str, Any], b: dict[str, Any], states: dict[str, Any]) -> int | None:
    """Silence in ms when the lead is idle (no shell child, no session-file write, no ship lock, no open question), else None; never raises."""
    try:  # O(1)
        return _probe(sd, data, b, states)  # O(w + files + p)
    except Exception:  # O(1)
        return None  # O(1)


def _idle(p: Path, sd: Path, data: dict[str, Any], b: dict[str, Any], states: dict[str, Any]) -> list[str]:
    sil = idle_silence(sd, data, b, states)  # O(w + files + p)
    if sil is None:  # O(1)
        return []  # O(1)
    import fleet_io
    bid, m = b["id"], sil // 60000  # O(1)
    out: list[str] = []  # O(1)
    if b.get("idle_reprompted"):  # O(1)
        _park(p, sd, data.get("repo", ""), b, f"idle {m} min after an idle re-prompt (no child process, no session-file write, no stop event)", out)  # O(size)
        return out  # O(1)
    bs.update(p, lambda d: bs.batch(d, bid).update({"idle_reprompted": True, "idle_at": _now_ms()}))  # O(size)
    if fleet_io.main(["send", b["lead"], "--text", IDLE.format(minutes=m, bid=bid), "--plan", str(sd)]):  # O(w)
        _park(p, sd, data.get("repo", ""), b, f"idle {m} min: re-prompt not delivered", out)  # O(size)
        return out  # O(1)
    return [f"{bid} idle {m} min: re-prompted"]  # O(1)


def _bg_at_park(sd: Path, lead: str) -> list[str]:  # O(w + p^2): the lead's background commands; [] for a remote, t3 or paneless lead and on any error (#1704)
    try:  # O(1)
        import fleet_state
        import fleet_waits
        w = fleet_state.load(sd)["workers"].get(lead) or {}  # O(w)
        if w.get("machine") or w.get("backend") == "t3" or not w.get("pane_id"):  # O(1)
            return []  # O(1)
        return [str(c) for c in fleet_waits.bg_commands(str(w["pane_id"]))]  # O(p^2)
    except Exception:  # O(1)
        return []  # O(1)


def _stop(sd: Path, lead: str) -> None:  # O(w)
    import fleet
    try:  # O(1)
        fleet.stop(sd, [lead])  # O(w)
    except (Exception, SystemExit):  # O(1)
        pass  # O(1)


def _unanswered(b: dict[str, Any]) -> bool:
    return any(not b.get("answers", {}).get(q["question"]) for d in b.get("decisions", []) for q in d.get("questions", []))  # O(q)


def _refuse(msg: str, code: int = 2) -> int:
    print(f"BLOCKED: {msg}")  # O(1)
    return code  # O(1)


def _pick(data: dict[str, Any], bids: list[str], cap: int, live: Mapping[str, object]) -> tuple[list[str], list[str]]:
    """-> (ids to start, refusal messages); a passed id counts as active for the later ids."""
    active = [x for x in data["batches"] if x["state"] in ACTIVE]  # O(b)
    ids: list[str] = []  # O(1)
    msgs: list[str] = []  # O(1)
    if not bids and cap < 1:  # O(1) cap 0: name the batch that waits for room (#1114)
        first = bs.startable(data, len(active) + 1)  # O(b * files)
        if first:  # O(1)
            return [], [f"no free slot for {first[0]} (cap {cap}); rerun once the cap: line shows room"]  # O(1)
    for bid in (list(dict.fromkeys(bids)) if bids else bs.startable(data, cap)):  # O(ids * b * files)
        try:  # O(1)
            b = bs.batch(data, bid)  # O(b)
        except KeyError:  # O(1)
            msgs.append(f"unknown batch {bid}")  # O(1)
            continue  # O(1)
        if b["state"] not in ("planned", "parked"):  # O(1)
            msgs.append(f"{bid} is {b['state']}")  # O(1)
            continue  # O(1)
        wait = bs.waits_for(data, b)  # O(depends * b)
        if wait:  # O(1)
            msgs.append(f"{bid} waits for {wait}")  # O(1)
            continue  # O(1)
        other = next((o for o in active if bc.serial_files(b, o)), None)  # O(b * files)
        if other:  # O(1)
            msgs.append(f"{bid} shares files with running {other['id']}")  # O(1)
            continue  # O(1)
        if _unanswered(b):  # O(q)
            msgs.append(f"{bid} has open decisions (sl backlog decide --print)")  # O(1)
            continue  # O(1)
        if len(active) >= cap:  # O(1)
            msgs.append(f"no free slot for {bid} (cap {cap}); sl backlog start {bid} --room-wait S waits for one")  # O(1)
            continue  # O(1)
        if b.get("agent") and b["agent"] in live:  # O(1)
            msgs.append(f"{bid} lead {b.get('lead', '')} is still running (sl backlog wait)")  # O(1)
            continue  # O(1)
        ids.append(bid)  # O(1)
        active.append(b)  # O(1)
    return ids, msgs  # O(ids)


MACHINE = [("runner offline", re.compile(r"runner offline|offline runner", re.I)), ("GUI session", re.compile(r"GUI session", re.I)),  # O(1)
           ("login session", re.compile(r"login session", re.I)), ("WindowServer", re.compile(r"WindowServer", re.I))]  # O(1)


def machine_park_line(lines: Sequence[object]) -> str | None:  # O(lines * patterns)
    """One `machine: ...` line naming the batches a round parked for a machine reason, else None."""
    by, ids = {}, []  # O(1)
    for ln in lines:  # O(lines)
        m = re.match(r"(\S+) parked: (.*)", str(ln))  # O(len)
        label = m and next((n for n, r in MACHINE if r.search(m.group(2))), None)  # O(patterns)
        if label:  # O(1)
            by.setdefault(label, []).append(m.group(1))  # O(1)
            ids.append(m.group(1))  # O(1)
    if not by:  # O(1)
        return None  # O(1)
    parts = "; ".join(f"{n} parks {', '.join(v)}" for n, v in by.items())  # O(lines)
    return f"machine: {parts}; fix the machine first, then sl backlog start {' '.join(ids)}"  # O(lines)


def planned_path(text: object) -> str | None:  # the plan path of a `Status: DONE planned: <path>` line, else None | O(len)
    m = PLANNED.search(str(text))  # O(len)
    return (str(m.group(1)).rstrip("*.,;)") or None) if m else None  # O(len)


def lead_phase(batch: dict[str, Any], rc: dict[str, Any]) -> str:  # "single", "plan" or "build" | O(k)
    if run_config.build_lead(rc) is None:  # O(k)
        return "single"  # O(1)
    return "build" if batch.get("phase") == "build" and batch.get("plan") else "plan"  # O(1)


def plan_errors(wt: str | Path, plan: str) -> list[str]:  # why the plan does not run in wt; [] when it does | O(size) + spawn
    wt = Path(wt)  # O(1)
    f = (wt / plan).resolve()  # O(1)
    if not f.is_file() or wt.resolve() not in f.parents:  # O(1)
        return [f"plan {plan} not found in the worktree"]  # O(1)
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_") and k != "SUPERLITE_STATE_DIR"}  # O(env)
    errs = []  # O(1)
    try:  # O(1)
        cp = subprocess.run([sys.executable, str(HERE / "plan_tools.py"), "lint", "--plan", str(f)], cwd=str(wt), env=env,
                            capture_output=True, text=True, timeout=300)  # O(size)
        if cp.returncode:  # O(1)
            tail = [x for x in (cp.stdout + "\n" + cp.stderr).splitlines() if x.strip()][-3:]  # O(len)
            errs.append(f"lint exit {cp.returncode}: {' / '.join(x.strip() for x in tail)}")  # O(1)
    except subprocess.TimeoutExpired:  # O(1)
        errs.append("lint timed out")  # O(1)
    except OSError as e:  # O(1)
        errs.append(f"lint did not run: {e}")  # O(1)
    try:  # O(1)
        text = f.read_text(encoding="utf-8", errors="replace")  # O(size)
    except OSError:  # O(1)
        return errs  # O(1)
    for m in re.finditer(r"(?m)^### (T\d+)\b[^\n]*\n(.*?)(?=^### |\Z)", text, re.S):  # O(size)
        own = re.search(r"(?m)^\*\*Owns:\*\*[ \t]*(.*)$", m.group(2))  # O(len)
        if not own or not re.search(r"[\w./-]+", own.group(1)):  # O(len)
            errs.append(f"{m.group(1)} owns no files")  # O(1)
    return errs  # O(t)


def _summaries(sd: str | Path, data: dict[str, Any], batch: dict[str, Any], backlog_brief: ModuleType) -> tuple[list[str], int]:  # (picked paths, count left out) | O(b)
    shipped = []  # O(1)
    for x in data["batches"]:  # O(b)
        f = Path(sd) / "backlog" / f"{x['id']}.md"  # O(1)
        if x["state"] != "shipped" or not f.is_file():  # O(1)
            continue  # O(1)
        try:  # O(1)
            txt = f.read_text(encoding="utf-8", errors="replace")  # O(size)
        except OSError:  # O(1)
            txt = ""  # O(1)
        shipped.append({"id": x["id"], "path": str(f), "files": list(x.get("files") or []), "text": txt})  # O(1)
    picked, rest = backlog_brief.pick_summaries(batch, shipped)  # O(b)
    left: int = rest  # O(1)
    return list(picked), left  # O(b)


def _owned(sd: str | Path, starting: Container[str]) -> list[dict[str, Any]]:  # the open batches' files as stored now; the ids this start round still starts count as running | O(size)
    import backlog
    rows = backlog.open_batches(bs.load(Path(sd) / "backlog.json"))  # O(size)
    return [{**o, "state": "running"} if o["id"] in starting else o for o in rows]  # O(b * ids)


def _write_brief(sd: Path, data: dict[str, Any], batch: dict[str, Any], wt: Path, branch: str, brc: dict[str, Any], phase: str, summaries: tuple[list[str], int], starting: tuple[str, ...] = ()) -> Path:  # O(size) + spawns
    import backlog_brief
    picked, rest = summaries  # O(1)
    ctx = {"sl": str(HERE / "sl"), "backlog_md": str(HERE.parent / "backlog.md"), "repo": data.get("repo", ""),
           "approved": data.get("approved_ship"), "titles": data.get("titles", {}), "summaries": picked,
           "resume": batch["state"] == "parked" and bool(batch.get("worktree")), "worktree": str(wt),
           "text": brc["lead"].get("text"), "owned": _owned(sd, starting)}  # O(size)
    if (data.get("sealed") or {}).get("issue_dir"):  # O(1)
        ctx["issue_dir"] = data["sealed"]["issue_dir"]  # O(1)
    if rest:  # O(1)
        ctx["summaries_more"] = {"count": rest, "dir": str(Path(sd) / "backlog")}  # O(1)
    if phase != "single":  # O(1)
        ctx["phase"] = phase  # O(1)
    if phase == "build":  # O(1)
        ctx["plan"] = batch.get("plan")  # O(1)
    brief = wt / ".superlite" / "briefs" / ("lead-build.md" if phase == "build" else "lead.md")  # O(1)
    brief.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    text = backlog_brief.lead_brief(batch, ctx)  # O(size)
    if ctx["resume"]:  # O(1)
        text = text.rstrip("\n") + "\n" + "\n".join(_resume_state(batch, wt, branch)) + "\n"  # O(size) + spawns
    note = testcmd.seed_note(wt)  # O(size) + spawn
    if note:  # O(1)
        text = text.rstrip("\n") + "\nTest command: " + note + "\n"  # O(size)
    brief.write_text(text, encoding="utf-8")  # O(size)
    return brief  # O(1)


def cmd_start(a: argparse.Namespace) -> int:
    """_start_once; with --room-wait S, retry the ids that only lack a slot (#1365)."""
    import contextlib
    import io
    wait = getattr(a, "room_wait", 0)  # O(1) run's Namespace has none
    if not wait or wait <= 0:  # O(1)
        return _start_once(a)  # O(start)
    if not a.batch:  # O(1)
        return _refuse("--room-wait needs batch ids; sl backlog run waits for room by itself")  # O(1)
    prefix = "BLOCKED: no free slot for "  # O(1)
    cap, deadline = a.cap, time.monotonic() + wait  # O(1)
    shown, told, code = None, False, 0  # O(1) the last cap: line; the wait line printed; the exit code
    while True:  # O(wait / retry)
        a.cap = cap  # O(1) a cap not given is read again each round
        buf = io.StringIO()  # O(1)
        try:  # O(1)
            with contextlib.redirect_stdout(buf):  # O(1)
                rc = _start_once(a)  # O(start)
        except BaseException:  # O(1)
            print(buf.getvalue(), end="", flush=True)  # O(lines)
            raise  # O(1)
        out = buf.getvalue().splitlines()  # O(lines)
        held = [] if rc == 3 else [x for x in out if x.startswith(prefix)]  # O(lines)
        for x in out:  # O(lines)
            if x in held or (x.startswith("cap: ") and x.split()[1:2] == shown):  # O(held) the same cap number: no new line
                continue  # O(1)
            if x.startswith("cap: "):  # O(1)
                shown = x.split()[1:2]  # O(1) the number after "cap: "
            elif x.startswith("BLOCKED:"):  # O(1)
                code = 2  # O(1) another batch was refused
            print(x, flush=True)  # O(1)
        if rc == 3:  # O(1)
            return 3  # O(1)
        if not held:  # O(1)
            return code  # O(1)
        a.batch = [x[len(prefix):].split()[0] for x in held]  # O(held)
        left = deadline - time.monotonic()  # O(1)
        if left <= 0:  # O(1)
            print("\n".join(held), flush=True)  # O(held)
            return 2  # O(1)
        if not told:  # O(1)
            print(f"waiting for room: {' '.join(a.batch)} (cap {a.cap}); start retried every {a.retry} s for up to {wait:g} s", flush=True)  # O(held)
            told = True  # O(1)
        time.sleep(min(a.retry, left))  # O(retry)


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
        return _refuse("sl backlog_run start runs only in the main session")  # O(1)
    root = _root()  # O(1)
    try:  # O(1)
        import main_cost  # O(1)
        main_cost.note_session(root)  # O(size)
    except Exception:  # O(1)
        pass  # O(1)
    sd, p = root / ".superlite", bs.path(root)  # O(1)
    data = bs.load(p)  # O(size)
    if not data.get("approved_ship") and not data.get("sealed"):  # O(1)
        return _refuse("no ship approval yet (sl backlog decide --print)")  # O(1)
    if a.cap is None:  # O(1) no --cap: read the lead cap now
        import backlog_cap  # O(1)
        a.cap, cap_line = backlog_cap.start_cap(root, a.model, a.config)  # O(b + a*l)
        print(cap_line)  # O(1)
    try:  # O(1)
        rc = run_config.resolve(a.config, root, {"lead": {"model": a.model}} if a.model else None)  # O(file)
    except run_config.ConfigError as e:  # O(1)
        return _refuse(f"run config: {e}")  # O(1)
    config_line = f"run config: {rc['id']} (lead {rc['lead']['model']}, effort {rc['lead']['effort']})"  # O(1)
    if config_line != getattr(a, "config_line", None):  # a run prints it once, and again when it changes (#1365) | O(1)
        print(config_line, file=sys.stderr)  # O(1)
    a.config_line = config_line  # O(1)
    try:  # O(1)
        live = fleet.hc.agent_states()  # O(w)
    except fleet.hc.HerdrError as e:  # O(1)
        return _refuse(f"Herdr not reachable ({e})", 3)  # O(1)
    ids, msgs = _pick(data, a.batch, a.cap, live)  # O(b log b)
    for m in msgs:  # O(msgs)
        _refuse(m)  # O(1)
    if not ids and not msgs:  # O(1)
        print("no startable batch")  # O(1)
        return 0  # O(1)
    code = 2 if msgs else 0  # O(1)
    import trees  # O(1) lazy
    fleet_on, warned = False, False  # O(1)
    deadline = time.monotonic() + a.machine_wait  # one budget for the whole call | O(1)
    for bid in ids:  # O(ids)
        level, dline = trees.disk_gate(root)  # O(1)
        if level == "refuse":  # O(1)
            print(f"BLOCKED: waiting for disk: {bid} not started: {dline.removeprefix('disk: ')} sl backlog start {bid} ({bid} keeps its state)")  # O(1)
            code = 2  # O(1)
            continue  # O(1)
        if level == "warn" and not warned:  # O(1)
            print(dline)  # O(1)
            warned = True  # O(1)
        busy = machine_load.gate(f"backlog start {bid}", max(0.0, deadline - time.monotonic()), a.over_limit)  # O(wait)
        if busy:  # O(1)
            print(f"BLOCKED: {bid} not started: {busy}; rerun sl backlog start {bid}, or --over-limit")  # O(1)
            code = 2  # O(1)
            continue  # O(1)
        batch = bs.batch(data, bid)  # O(b)
        try:  # O(1)
            wt, state = worktree.ensure(f"{bid.lower()}-{batch['topic']}", root)  # O(w) + spawns
        except (worktree.BareCheckout, worktree.Taken, worktree.BadBranch, RuntimeError) as e:  # O(1)
            print(f"BLOCKED: {bid} not started: {e}")  # O(1)
            code = 2  # O(1)
            continue  # O(1)
        wt = Path(wt)  # O(1)
        linked = wt.resolve() != Path(root).resolve() and (Path(root) / worktree.PARENT).resolve() in wt.resolve().parents  # O(1)
        if state not in ("created", "exists") or not linked:  # O(1)
            cause = worktree.bare_flag(root)  # O(1) + spawn
            print(f"BLOCKED: {bid} not started: worktree ensure gave {wt} ({state}), not a linked worktree under {root}/.claude/worktrees" + (f"; cause: {cause}" if cause else ""))  # O(1)
            code = 2  # O(1)
            continue  # O(1)
        import orchestrator  # O(1) lazy
        live = orchestrator.alive_owner(wt / ".superlite")  # O(1) + syscall
        if live:  # a running lead session gets no second lead (#1047) | O(1)
            print(f"BLOCKED: {bid} not started: lead session {live[0]} is still running (pid {live[1]}) in {wt}; no second lead: sl backlog wait; to restart it, stop that session first, then sl backlog start {bid} (if pid {live[1]} is not that session, delete {wt}/.superlite/session first)")  # O(1)
            code = 2  # O(1)
            continue  # O(1)
        brc, arm = rc, None  # O(1)
        if a.config is None:  # O(1)
            try:  # O(1)
                arm = experiment.assign(root, bid)  # O(f)
            except experiment.ExperimentError as e:  # O(1)
                print(f"BLOCKED: {bid} not started: experiment: {e}")  # O(1)
                code = 2  # O(1)
                continue  # O(1)
        if arm:  # O(1)
            try:  # O(1)
                brc = run_config.resolve(arm["config"], root, {"lead": {"model": a.model}} if a.model else None)  # O(file)
            except run_config.ConfigError as e:  # O(1)
                print(f"BLOCKED: {bid} not started: run config: {e}")  # O(1)
                code = 2  # O(1)
                continue  # O(1)
            print(f"run config: {brc['id']} for {bid} (experiment {arm['experiment']} arm {arm['arm']})", file=sys.stderr)  # O(1)
        if backlog.seed_test_cmd(root, wt):  # main's .superlite/test-cmd.json before the brief (#334), recorded so it can follow main (#638) | O(size)
            testcmd.record_seed(wt)  # O(size)
        branch = "superlite/" + wt.name.replace("superlite-", "", 1)  # O(1)
        phase = lead_phase(batch, brc)  # O(k)
        replan = False  # O(1)
        if phase == "build":  # O(1)
            perrs = plan_errors(wt, batch["plan"])  # O(size) + spawn
            if perrs:  # the stored plan is not in this worktree or does not lint: plan again
                print(f"{bid} plan {batch['plan']} does not run ({'; '.join(perrs)}); starting a planning lead", file=sys.stderr)  # O(1)
                phase, replan = "plan", True  # O(1)
        lrc = run_config.build_lead(brc) if phase == "build" else brc  # O(k)
        assert lrc is not None  # O(1) lead_phase said "build" only because build_lead(brc) is a dict
        brief = _write_brief(sd, data, batch, wt, branch, lrc, phase, _summaries(sd, data, batch, backlog_brief), tuple(ids[ids.index(bid):]))  # O(size) + spawns; earlier ids that started are stored as running
        if not fleet_on and not fleet_state.is_on(sd):  # O(w)
            fleet.main(["on", "--plan", str(sd)])  # O(w)
        fleet_on = True  # O(1)
        import contextlib
        import io
        spawned, real = io.StringIO(), sys.stdout  # O(1)

        class _Tee(io.TextIOBase):  # O(1): the spawn's lines reach stdout at once and also land in `spawned`
            def write(self, t: str) -> int:  # O(len)
                spawned.write(t)  # O(len)
                real.write(t)  # O(len)
                return len(t)  # O(1)
        try:  # O(1)
            with contextlib.redirect_stdout(_Tee()):  # O(1)
                rec = fleet_lead.spawn_lead(sd, wt, lrc["lead"]["model"], rc=lrc)  # O(1) + spawns
        except SystemExit:  # O(1)
            why = NO_HEADROOM if "BLOCKED: no account with headroom" in spawned.getvalue() else "; "  # O(len)
            print(f"BLOCKED: {bid} lead did not start{why}{bid} keeps its state, rerun sl backlog start {bid}")  # O(1)
            code = 2  # O(1)
            continue  # O(1)
        try:  # O(1)
            fleet_io.send_brief(sd, rec["id"], str(brief), bid)  # O(w)
        except fleet.hc.HerdrError as e:  # O(1)
            _stop(sd, rec["id"])  # O(w)
            print(f"BLOCKED: {bid} lead {rec['id']} got no brief ({e}); lead stopped, rerun sl backlog start {bid}")  # O(1)
            code = 2  # O(1)
            continue  # O(1)

        def mark(d: dict[str, Any], bid: str = bid, rec: dict[str, Any] = rec, wt: Path = wt, branch: str = branch, brc: dict[str, Any] = brc, arm: dict[str, Any] | None = arm, phase: str = phase, lrc: dict[str, Any] = lrc, replan: bool = replan) -> None:  # O(b)
            x = bs.batch(d, bid)
            x.update({"state": "running", "lead": rec["id"], "agent": rec["name"], "worktree": str(wt), "branch": branch,
                      "since": _now_ms(), "run_config": brc["id"], "reason": "", "ship_runs": 0, "ship_waits": 0, "reprompted": False, "question_reprompted": False, "idle_reprompted": False, "idle_at": 0,
                      "gone_seen": {}, "gone_workers": [], "phase": phase, "plan_returned": False,
                      "leads": list(x.get("leads") or []) + [{"id": rec["id"], "phase": phase, "model": lrc["lead"]["model"]}]})  # O(1)
            x.pop("after", None)  # O(1)
            for k in ("limited_until", "limited_account", "bg_at_park"):  # O(1)
                x.pop(k, None)  # O(1)
            if replan:  # O(1)
                x.pop("plan", None)  # O(1)
            if arm:  # O(1)
                x.update({"experiment": arm["experiment"], "arm": arm["arm"]})  # O(1)
        bs.update(p, mark)  # O(size)
        print(f"{bid} running lead={rec['id']} worktree={wt}")  # O(1)
    return code  # O(1)


def _flat(t: object) -> str:  # O(len)
    return " ".join(CTRL.sub(" ", str(t)).split())[:REASON_MAX]  # O(len)


def status_reason(text: object, last: str) -> str:  # O(len)
    """The last Status line of text that has text after the status word, from `Status:` on, else last; whole up to 2000 characters, one line."""
    hit = None  # O(1)
    for ln in str(text).splitlines():  # O(lines)
        m = STATUS.search(ln)  # O(len)
        if m and ln[m.end():].strip("* \t-:\u2013\u2014"):  # O(len)
            hit = ln[ln.lower().rfind("status:", 0, m.end()):]  # O(len)
    return _flat(hit if hit is not None else last) or "lead stopped"  # O(len)


def no_change_reason(text: object) -> str | None:  # O(len)
    m = NO_CHANGE.search(str(text))  # O(len)
    return (_flat(m.group(1).strip("* ")) or None) if m else None  # O(len)


def _cut(reason: str, bid: str) -> str:  # O(len)
    note: str = bb.cut_note(reason, bid, 200)  # O(len)
    return note


def _lags(text: str, last: str) -> bool:
    return not STATUS.search(text) and (not text.strip() or bool(STATUS.search(last)))  # O(len)


def _stop_text(rec: dict[str, Any]) -> str:
    import fleet_io
    text = ""  # O(1)
    if rec.get("transcript"):  # O(1)
        try:  # O(1)
            text = str(fleet_io.report_text(rec["transcript"]) or "")  # O(size)
        except Exception:  # O(1)
            text = ""  # O(1)
    return text or str(rec.get("last") or "")  # O(len)


def _cost(fn: str, *args: object) -> None:  # O(1)
    """Cost recording never changes a ship or park outcome."""
    try:  # O(1)
        import batch_cost  # O(1)
        getattr(batch_cost, fn)(*args)  # O(size)
    except Exception:  # O(1)
        pass  # O(1)


def _park(p: Path, sd: Path, repo: str, b: dict[str, Any], reason: str, out: list[str], capture: bool = True) -> None:  # O(size)
    import fleet  # noqa: F401
    import ship_lock
    bid, lead = b["id"], b["lead"]  # O(1)
    bg = _bg_at_park(sd, lead) if capture else []  # before the stop closes the pane | O(w + p^2)

    def mark(d: dict[str, Any]) -> None:  # O(b)
        x = bs.batch(d, bid)
        x["state"], x["reason"] = "parked", reason
        x.pop("limited_until", None)  # O(1)
        x.pop("limited_account", None)  # O(1)
        if bg:  # O(1)
            x["bg_at_park"] = bg  # O(1)
        else:  # O(1)
            x.pop("bg_at_park", None)  # O(1)
    bs.update(p, mark)  # O(size)
    _cost("record", Path(p).parent.parent, {**b, "state": "parked", "reason": reason}, "parked")  # O(size)
    try:  # O(1)
        ship_lock.release(ship_lock.lock_path(repo), bid)  # O(1)
    except (OSError, ValueError):  # O(1)
        pass  # O(1)
    _stop(sd, lead)  # O(w)
    out.append(f"{bid} parked: {_cut(reason, bid)}")  # O(len)


def cleanup_cmd(root: str | Path) -> str | None:  # O(size)
    f = Path(root) / CLEANUP  # O(1)
    if not f.is_file():  # O(1)
        return None  # O(1)
    try:  # O(1)
        d = json.loads(f.read_text())  # O(size)
    except (OSError, ValueError) as e:  # O(1)
        print(f"cleanup-cmd.json ignored: {e}", file=sys.stderr)  # O(1)
        return None  # O(1)
    c = d.get("cleanup") if isinstance(d, dict) else None  # O(1)
    if not isinstance(c, str) or not c.strip():  # O(1)
        print('cleanup-cmd.json ignored: needs a JSON object with a "cleanup" command', file=sys.stderr)  # O(1)
        return None  # O(1)
    return c  # O(1)


def simulators_owed_line(bid: str, owed: list[dict[str, Any]]) -> str:  # O(owed)
    items = ", ".join(f"{o['sim']} ({o['why']})" for o in owed)  # O(owed)
    return f"{bid} simulators owed: {items}; delete each with xcrun simctl delete <udid>, then sl backlog status"  # O(owed)


def _remove_sims(root: Path, wt: Path, bid: str) -> None:  # records simulators_owed; best effort | O(sims)
    try:  # O(1)
        import trees  # O(1) lazy
        removed, gone, owed = trees.remove_simulators(wt)  # O(sims) + spawns
    except Exception:  # O(1)
        return None  # O(1)
    if removed or gone:  # O(1)
        print(f"{bid} simulators: removed {len(removed)}" + (f": {', '.join(removed)}" if removed else "") + (f"; already gone: {', '.join(gone)}" if gone else ""))  # O(sims)
    if not (removed or gone or owed):  # O(1)
        return None  # O(1)

    def mark(d: dict[str, Any]) -> None:  # O(b)
        x = bs.batch(d, bid)
        if owed:
            x["simulators_owed"] = owed
        else:
            x.pop("simulators_owed", None)
    try:  # O(1)
        bs.update(bs.path(root), mark)  # O(size)
    except Exception:  # no backlog.json or no such batch | O(1)
        pass  # O(1)
    return None  # O(1)


def stored_owed_line(root: Path, bid: str) -> str | None:  # the owed line of the batch's stored simulators_owed, else None | O(size)
    try:  # O(1)
        owed = bs.batch(bs.load(bs.path(root)), bid).get("simulators_owed") or []  # O(size)
    except Exception:  # O(1)
        return None  # O(1)
    return simulators_owed_line(bid, owed) if owed else None  # O(owed)


def project_cleanup(root: Path, wt: Path, branch: str, bid: str) -> str | None:  # O(cmd)
    if str(wt) in ("", "."):  # O(1)
        return None  # O(1)
    try:  # Xcode build folders in the worktree's session scratchpads; best effort (#614) | O(files)
        import trees  # O(1) lazy
        n, freed = trees.sweep_scratch_builds(wt)  # O(files)
        if n:  # O(1)
            print(f"{bid} scratch builds: removed {n} folder(s), {freed / 1024 ** 3:.1f} GB")  # O(1)
    except Exception:  # O(1)
        pass  # O(1)
    _remove_sims(root, wt, bid)  # O(sims)
    return _run_cleanup_cmd(root, wt, branch, bid)  # O(cmd)


def _run_cleanup_cmd(root: Path, wt: Path, branch: str, bid: str) -> str | None:  # O(cmd)
    cmd = cleanup_cmd(root)  # O(size)
    if not cmd:  # O(1)
        return None  # O(1)
    import shlex
    cmd = cmd.replace("{worktree}", shlex.quote(str(wt)))  # O(len)
    cmd = cmd.replace("{branch}", shlex.quote(branch))  # O(len)
    env = {**os.environ, "SUPERLITE_WORKTREE": str(wt), "SUPERLITE_BRANCH": branch, "SUPERLITE_BATCH": bid}  # O(env)
    try:  # O(1)
        r = subprocess.run(["/bin/sh", "-c", cmd], cwd=str(wt), env=env, capture_output=True, text=True, timeout=CLEANUP_TIMEOUT)  # O(cmd)
    except subprocess.TimeoutExpired:  # O(1)
        return f"{bid} project cleanup: timed out after {CLEANUP_TIMEOUT} s"  # O(1)
    except OSError as e:  # O(1)
        return f"{bid} project cleanup: {e}"  # O(1)
    if r.returncode == 0:  # O(1)
        return None  # O(1)
    lines = [x for x in (r.stdout + r.stderr).splitlines() if x.strip()]  # O(out)
    return f"{bid} project cleanup: exit {r.returncode}" + (f": {lines[-1].strip()[:120]}" if lines else "")  # O(1)


def _archive_lead(root: Path, wt: str | Path, bid: str) -> list[str]:  # O(files)
    import orchestrator  # O(1)
    if orchestrator.lead_batch(Path(wt) / ".superlite") != bid:  # no run of this batch's lead to archive | O(1)
        return []  # O(1)
    import fleet_lead  # O(1)
    line = fleet_lead.archive_batch_lead_run(wt, bid, root)  # O(files)
    return [line] if line else []  # O(1)


def drop_worktree(root: Path, b: dict[str, Any]) -> list[str]:  # O(cmd)
    bid, wt, br = b.get("id", "?"), b.get("worktree"), b.get("branch") or ""  # O(1)
    if not wt or not Path(wt).is_dir():  # O(1)
        return []  # O(1)
    if Path(wt).resolve() == Path(root).resolve():  # O(1)
        return [f"{bid} worktree {wt} kept: it is the main checkout"]  # O(1)
    out = []  # O(1)
    if b.get("lead"):  # O(1)
        _stop(Path(root) / ".superlite", b["lead"])  # O(w)
    out.extend(_archive_lead(root, wt, bid))  # before the worktree goes (#1452) | O(files)
    fail = project_cleanup(root, Path(wt), br, bid)  # O(cmd)
    if fail:  # O(1)
        out.append(fail)  # O(1)
    owed = stored_owed_line(root, bid)  # O(size)
    if owed:  # O(1)
        out.append(owed)  # O(1)
    return out + remove_worktree(root, Path(wt), br, bid)  # O(cmd)


def _git_err(msg: str) -> str:  # the last fatal:/error: line of git's output, else ""
    ls = [x.strip() for x in msg.splitlines() if x.strip().startswith(("fatal:", "error:"))]  # O(out)
    return ls[-1][:200] if ls else ""  # O(1)


def remove_worktree(root: Path, wt: Path, branch: str, bid: str, head: str | None = None) -> list[str]:  # O(cmd)
    rc, msg = _run(["git", "worktree", "remove", str(wt)], root)  # O(cmd)
    if rc:  # O(1)
        last = _git_err(msg) or ([x for x in msg.splitlines() if x.strip()] or ["failed"])[-1].strip()[:200]  # O(out)
        return [f"{bid} worktree {wt} kept: {last}"]  # O(1)
    line = f"{bid} worktree {wt} removed"  # O(1)
    if branch:  # O(1)
        rc, _ = _run(["git", "branch", "-d", branch], root)  # O(cmd)
        if rc and head:  # O(1)
            rc2, tip = _run(["git", "rev-parse", branch], root)  # O(cmd)
            if rc2 == 0 and tip.strip() == head and _run(["git", "branch", "-D", branch], root)[0] == 0:  # O(cmd)
                return [line + f", branch {branch} deleted (PR head)"]  # O(1)
        line += f", branch {branch} deleted" if rc == 0 else f", branch {branch} kept (not merged)"  # O(1)
    return [line]  # O(1)


def removes_worktree(text: str, wt: str, root: str) -> bool:  # O(len + targets)
    """True when the undone step only removes the gone worktree wt (#1369)."""
    import shlex  # O(1)
    t = re.sub(r"^main runs this:", "", text.strip(), flags=re.I).replace("`", "")  # O(len)
    real = os.path.realpath(wt)  # O(len)
    if os.path.exists(real):  # O(1)
        return False  # O(1)
    hit = False  # O(1)
    for part in re.split(r"&&|;", t):  # O(len)
        if any(c in part for c in "|&<>$\n"):  # O(len) a pipe, redirect, variable or second line is more work than a removal
            return False  # O(1)
        try:  # O(1)
            a = shlex.split(part)  # O(len)
        except ValueError:  # O(1)
            return False  # O(1)
        if not a:  # O(1)
            continue  # O(1)
        base = root  # O(1)
        if a[0] == "rm":  # O(1)
            args, flags = a[1:], None  # O(len)
        elif a[0] == "git":  # O(1)
            args = a[1:]  # O(len)
            if args[:1] == ["-C"] and len(args) > 1:  # O(1)
                base, args = os.path.join(root, os.path.expanduser(args[1])), args[2:]  # O(len)
            if args[:2] == ["worktree", "prune"] and all(x.startswith("-") for x in args[2:]):  # O(len)
                continue  # O(1)
            if args[:2] != ["worktree", "remove"]:  # O(1)
                return False  # O(1)
            args, flags = args[2:], ("-f", "--force")  # O(len)
        else:  # O(1)
            return False  # O(1)
        while args and args[0].startswith("-"):  # O(len)
            if flags and args[0] not in flags:  # O(1)
                return False  # O(1)
            args = args[1:]  # O(len)
        if not args:  # O(1)
            return False  # O(1)
        for x in args:  # O(targets)
            if x.startswith("-") or any(c in x for c in "*?[{"):  # O(len)
                return False  # O(1)
            path = os.path.realpath(os.path.join(base, os.path.expanduser(x)))  # O(len)
            if path == real:  # O(1)
                hit = True  # O(1)
            elif not path.startswith(real + os.sep) and (os.sep not in x or os.path.exists(path)):  # O(len) a bare word is prose ("then push")
                return False  # O(1)
    return hit  # O(1)


def _drop_done_steps(p: Path, root: Path, b: dict[str, Any], out: list[str]) -> list[str]:  # O(size)
    """Drop worktree-removal steps already done from the lines, the count and the record (#1369)."""
    bid, wt, un = b["id"], b.get("worktree"), list(b.get("undone") or [])  # O(k)
    if not wt or Path(wt).exists():  # O(1)
        return out  # O(1)
    done = [t for t in un if removes_worktree(str(t), wt, str(root))]  # O(k * len)
    if not done:  # O(1)
        return out  # O(1)
    keep = [t for t in un if t not in done]  # O(k^2)
    gone = {f"{bid} left undone: {t}" for t in done}  # O(k)
    head = re.sub(r" undone=\d+", f" undone={len(keep)}" if keep else "", out[0], count=1)  # O(len)
    moved = {f"d{old}": f"d{new}" for new, old in enumerate((n for n, t in enumerate(un, 1) if t not in done), 1)}  # O(k^2)

    def drop(d: dict[str, Any]) -> None:  # O(b + k)
        x = bs.batch(d, bid)  # O(b)
        x["undone"] = keep  # O(1)
        if x.get("filed"):  # O(1) d<n> keys are positions in undone: renumber them, drop a dropped step's mark
            x["filed"] = {moved.get(k, k): v for k, v in x["filed"].items() if k in moved or not k.startswith("d")}  # O(k)
    bs.update(p, drop)  # O(size)
    return [head] + [x for x in out[1:] if x not in gone]  # O(out)


def route_followups(batches: list[dict[str, Any]], bid: str, texts: list[str]) -> list[tuple[str, str, str, str]]:  # O(texts * files * len)
    """(batch id, state, file, text) for each follow-up naming a file of a batch not yet shipped (#1389)."""
    live = [o for o in batches if o.get("id") != bid and o.get("state") != "shipped"]  # O(b)
    names = [Path(f).name for f in {f for o in batches for f in o.get("files") or []}]  # O(files) every batch counts, the shipping one too

    def named(path: str, text: str) -> bool:  # O(len)
        return re.search(rf"(?<![\w./-]){re.escape(path)}(?![\w/-]|\.\w)", text) is not None  # O(len)

    def hit(f: str, text: str) -> bool:  # O(files + len)
        base = Path(f).name  # O(1)
        return named(f, text) or ("/" in f and names.count(base) == 1 and named(base, text))  # O(files + len)

    out: list[tuple[str, str, str, str]] = []  # O(1)
    for text in texts:  # O(texts)
        for o in live:  # O(b)
            f = next((f for f in o.get("files") or [] if hit(f, str(text))), None)  # O(files * len)
            if f:  # O(1)
                out.append((o["id"], o["state"], f, text))  # O(1)
    return out  # O(texts * b)


def _route(p: Path, bid: str, texts: list[str]) -> list[str]:  # O(size)
    """Routing lines for the shipping batch's follow-ups; planned and parked targets store them (#1389)."""
    if not texts:  # O(1)
        return []  # O(1)
    hits = route_followups(bs.load(p)["batches"], bid, texts)  # O(size)
    lines: list[str] = []  # O(1)
    store: list[tuple[str, str]] = []  # O(1)
    for tid, state, f, text in hits:  # O(hits)
        if state in ("planned", "parked"):  # O(1)
            lines.append(f"{bid} follow-up routed: {tid} ({state}) holds {f}; its lead brief carries it")  # O(1)
            store.append((tid, f"{bid}: {text}"))  # O(1)
        else:  # O(1)
            how = f"works after sl backlog answer {tid} --file F" if state == "needs_decision" else "gives it to its lead"  # O(1)
            lines.append(f"{bid} follow-up routable: {tid} ({state}) holds {f}; sl backlog tell {tid} --text T {how}")  # O(1)

    def mark(d: dict[str, Any]) -> None:  # O(hits * k)
        for tid, entry in store:  # O(hits)
            have = bs.batch(d, tid).setdefault("routed_followups", [])  # O(b)
            if entry not in have:  # O(k)
                have.append(entry)  # O(1)
    if store:  # O(1)
        bs.update(p, mark)  # O(size)
    return lines  # O(hits)


def _shipped(p: Path, sd: Path, root: Path, b: dict[str, Any], wt: str | Path | None, push: bool = True, head: str | None = None) -> list[str]:  # O(size)
    bid = b["id"]
    bs.update(p, lambda d: bs.batch(d, bid).__setitem__("state", "shipped"))  # O(size)
    _cost("record", root, b, "no-change" if b.get("no_change") else "shipped")  # O(size)
    if b.get("lead"):  # O(1)
        _stop(sd, b["lead"])  # O(w)
    archived = _archive_lead(root, wt, bid) if wt is not None and Path(wt).is_dir() else []  # before cleanup (#1452) | O(files)
    pr = f" PR #{b['pr']}" if b.get("pr") else ""
    ver = f" {b['version']}" if b.get("version") else ""
    fu, un = list(b.get("followups") or []), list(b.get("undone") or [])  # O(k)
    uv = list(b.get("unverified") or [])  # O(k)
    cnt = (f" followups={len(fu)}" if fu else "") + (f" undone={len(un)}" if un else "") + (f" unverified={len(uv)}" if uv else "")  # O(1)
    sc = list(b.get("scope") or [])  # O(k)
    cnt += f" scope={len(sc)}" if sc else ""  # O(1)
    lt = list(b.get("late") or [])  # O(k)
    cnt += f" late={len(lt)}" if lt else ""  # O(1)
    cnt += " design: awaits plan approval" if b.get("kind") == "design" else ""  # O(1)
    summ = sd / "backlog" / (bid + ".md")  # O(1)
    if b.get("no_change"):  # O(1)
        out = [f"{bid} no-change: {bb.cut_note(b['no_change'], bid, 200)} summary={summ}"]  # O(len)
    else:  # O(1)
        out = [f"{bid} shipped{pr}{ver} summary={summ}{cnt}"]  # O(1)
    import backlog_followups  # imports backlog, so not at module level | O(1)
    repo = bs.load(p).get("repo", "")  # O(size)
    out.extend(archived)  # O(1)
    out.extend(f"{bid} follow-up: {backlog_followups.other_slug(t, repo)}" for t in fu)  # O(k * w)
    out.extend(_route(p, bid, fu))  # O(size)
    out.extend(f"{bid} left undone: {t}" for t in un)  # O(k)
    out.extend(f"{bid} UNVERIFIED: {t}" for t in uv)  # O(k)
    out.extend(f"{bid} late note: {t}" for t in lt)  # O(k)
    if b.get("open_issues"):  # O(k)
        out.append(f"{bid} OPEN " + " ".join(bs.ref(n) for n in b["open_issues"]))  # O(k)
    out.extend(f"{bid} {t}" for t in b.get("jira_failed") or [])  # O(k)
    if not b.get("cleaned") and b.get("worktree"):  # O(1)
        fail = project_cleanup(root, Path(b["worktree"]), b.get("branch") or "", bid)  # O(cmd)
        if fail:  # O(1)
            out.append(fail)  # O(1)
    owed_line = stored_owed_line(root, bid)  # O(size)
    if owed_line:  # O(1)
        out.append(owed_line)  # O(1)
    if not b.get("worktree") or wt is None:  # O(1)
        out.extend([] if b.get("no_change") else sync_after_ship(root, repo, bid))  # O(repo)
        return _drop_done_steps(p, root, b, out)  # O(size)
    if push:  # O(1)
        import ship_tool  # O(1)
        tool = ship_tool.name()  # O(1)
        rc, msg = _run([tool, "ship", "-C", str(wt)], root) if tool else (127, ship_tool.missing("ship"))  # O(cmd)
        if rc:  # O(1)
            line = f"{bid} cleanup: {([x for x in msg.splitlines() if x.strip()] or ['failed'])[-1].strip()[:120]}"  # O(out)
            git_err = _git_err(msg)  # O(out)
            if git_err and git_err not in line:  # O(1)
                line += f": {git_err}"  # O(1)
            import worktree
            cause = worktree.bare_flag(root)  # O(1) + spawn
            out.append(line + (f"; cause: {cause}" if cause else ""))  # O(1)
        owed = out[-1] if rc else None  # O(1)
    else:  # O(1)
        lines = remove_worktree(root, Path(wt), b.get("branch") or "", bid, head)  # O(cmd)
        out.extend(lines)  # O(1)
        owed = lines[0] if " kept: " in lines[0] or (b.get("no_change") and "kept (not merged)" in lines[0]) else None  # O(1)

    def mark(d: dict[str, Any]) -> None:  # O(b)
        x = bs.batch(d, bid)
        if owed:
            x["cleanup_owed"] = owed
        else:
            x.pop("cleanup_owed", None)
    bs.update(p, mark)  # O(size)
    out.extend([] if b.get("no_change") else sync_after_ship(root, repo, bid))  # O(repo)
    return _drop_done_steps(p, root, b, out)  # O(size)


def _build_start(p: Path, sd: Path, data: dict[str, Any], b: dict[str, Any], wt: Path, plan: str, fleet_io: ModuleType) -> list[str]:  # the planning lead is done: check the plan, start the build lead | O(size) + spawns
    import fleet
    import fleet_lead
    out: list[str] = []  # O(1)
    repo, bid = data.get("repo", ""), b["id"]  # O(1)
    errs = plan_errors(wt, plan)  # O(size) + spawn
    if errs and b.get("plan_returned"):  # O(1)
        _park(p, sd, repo, b, "plan does not run: " + "; ".join(errs), out)  # O(size)
        return out  # O(1)
    if errs:  # O(1)
        bs.update(p, lambda d, bid=bid: bs.batch(d, bid).update({"plan_returned": True, "since": _now_ms()}))  # O(size)
        if fleet_io.main(["send", b["lead"], "--text", PLAN_FIX.format(plan=plan, errs="; ".join(errs[:5])), "--plan", str(sd)]):  # O(w)
            _park(p, sd, repo, b, "plan does not run: " + "; ".join(errs), out)  # O(size)
        return out  # O(1)
    blc = run_config.build_lead(run_config.active(wt / ".superlite"))  # O(file)
    if blc is None:  # O(1)
        _park(p, sd, repo, b, "no lead.build_model in the run config", out)  # O(size)
        return out  # O(1)
    nb = {**b, "phase": "build", "plan": plan}  # O(1)
    import backlog_brief
    brief = _write_brief(sd, data, nb, wt, b.get("branch") or "", blc, "build", _summaries(sd, data, nb, backlog_brief))  # O(size) + spawns
    model = blc["lead"]["model"]  # O(1)
    try:  # O(1)
        rec = fleet_lead.spawn_lead(sd, wt, model, rc=blc)  # O(1) + spawns
    except SystemExit:  # O(1)
        bs.update(p, lambda d, bid=bid: bs.batch(d, bid).update({"phase": "build", "plan": plan}))  # O(size)
        _park(p, sd, repo, b, "build lead did not start", out)  # O(size)
        return out  # O(1)
    try:  # O(1)
        fleet_io.send_brief(sd, rec["id"], str(brief), bid)  # O(w)
    except fleet.hc.HerdrError:  # O(1)
        _stop(sd, rec["id"])  # O(w)
        bs.update(p, lambda d, bid=bid: bs.batch(d, bid).update({"phase": "build", "plan": plan}))  # O(size)
        _park(p, sd, repo, b, "build lead got no brief", out)  # O(size)
        return out  # O(1)
    _stop(sd, b["lead"])  # O(w)

    def mark(d: dict[str, Any]) -> None:  # O(b)
        x = bs.batch(d, bid)
        x.update({"lead": rec["id"], "agent": rec["name"], "since": _now_ms(), "phase": "build", "plan": plan,
                  "leads": list(x.get("leads") or []) + [{"id": rec["id"], "phase": "build", "model": model}],
                  "reprompted": False, "question_reprompted": False, "idle_reprompted": False, "idle_at": 0, "gone_seen": {}, "gone_workers": []})  # O(1)
    bs.update(p, mark)  # O(size)
    out.append(f"{bid} building lead={rec['id']} model={model} plan={plan}")  # O(1)
    return out  # O(1)


def _lead_account(sd: Path, lead: str) -> str | None:  # O(w): the account of the lead's worker record, without a remote's `@label`; None when unknown
    try:  # O(1)
        import fleet_state
        acct = str((fleet_state.load(sd)["workers"].get(lead) or {}).get("account") or "")  # O(w)
    except Exception:  # O(1)
        return None  # O(1)
    return acct.split("@")[0] or None  # O(1)


def _lead_profile(sd: Path, lead: str) -> str | None:  # O(w): the claude-profile name of the lead's worker record (an older record has none); None when unknown
    try:  # O(1)
        import fleet_state
        prof = str((fleet_state.load(sd)["workers"].get(lead) or {}).get("profile") or "")  # O(w)
    except Exception:  # O(1)
        return None  # O(1)
    return prof or None  # O(1)


def _limit_pause(p: Path, sd: Path, b: dict[str, Any], rec: dict[str, Any], until: int) -> list[str]:  # O(size)
    """The lead stopped on a usage limit: keep the batch running but paused until the reset (#1692)."""
    acct = _lead_account(sd, b["lead"])  # O(w)
    if acct:  # O(1)
        usage_limits.mark(acct, until)  # O(a)
        prof = _lead_profile(sd, b["lead"])  # the entry name `current` or a config-dir basename may differ from the profile name other runs hold | O(w)
        if prof and prof != acct:  # O(1)
            usage_limits.mark(prof, until)  # O(a)
    now = _now_ms()  # O(1)

    def mark(d: dict[str, Any]) -> None:  # O(b)
        x = bs.batch(d, b["id"])
        x.update({"limited_until": until, "since": now, "reprompted": False})
        if acct:  # O(1)
            x["limited_account"] = acct  # O(1)
        else:  # O(1)
            x.pop("limited_account", None)  # O(1)
    bs.update(p, mark)  # O(size)
    who = f"account {acct}" if acct else "its account (account unknown)"  # O(1)
    return [f"{b['id']} paused: lead {b['lead']} hit the usage limit of {who}; resumes after {usage_limits.clock(until)}"]  # O(1)


def _limit_wait(p: Path, sd: Path, data: dict[str, Any], b: dict[str, Any]) -> list[str]:  # O(size)
    """A paused batch: nothing before the reset plus RESUME_MS, then the resume message to its lead."""
    import fleet_io
    until, acct, bid = int(b["limited_until"]), b.get("limited_account"), b["id"]  # O(1)
    now = _now_ms()  # O(1)
    if now < until + RESUME_MS:  # O(1)
        return []  # O(1)

    def mark(d: dict[str, Any]) -> None:  # O(b)
        x = bs.batch(d, bid)
        x.pop("limited_until", None)  # O(1)
        x.pop("limited_account", None)  # O(1)
        x.update({"since": now, "idle_at": 0})
    bs.update(p, mark)  # O(size)
    if fleet_io.main(["send", b["lead"], "--text", LIMIT_RESUME, "--plan", str(sd)]):  # O(w)
        out: list[str] = []  # O(1)
        _park(p, sd, data.get("repo", ""), b, "usage limit reset: resume not delivered to the lead", out)  # O(size)
        return out  # O(1)
    return [f"{bid} resumed: usage limit of {acct or 'its account'} reset at {usage_limits.clock(until)}"]  # O(1)


def lapsed_stop(rec: dict[str, Any] | None) -> bool:  # O(len)
    """True when the stop text is Claude's lapsed-subscription message, alone on its line."""
    last = str((rec or {}).get("last") or "").strip()  # O(len)
    return "\n" not in last and len(last) <= usage_limits.TEXT_MAX and last.startswith(LAPSED)  # O(len)


def _move_lead(p: Path, sd: Path, data: dict[str, Any], b: dict[str, Any], wt: Path) -> list[str]:  # O(size) + spawns
    """The lead's account cannot use its subscription: skip it for LAPSE_MS and restart the lead on another account (#1864)."""
    import fleet
    import fleet_io
    import fleet_lead
    import backlog_brief
    import orchestrator
    out: list[str] = []  # O(1)
    repo, bid, old = data.get("repo", ""), b["id"], b["lead"]  # O(1)
    acct, prof = _lead_account(sd, old), _lead_profile(sd, old)  # O(w)
    if not acct:  # O(1)
        _park(p, sd, repo, b, "lead stopped: its account cannot use its subscription (account unknown)", out)  # O(size)
        return out  # O(1)
    until = _now_ms() + LAPSE_MS  # O(1)
    usage_limits.mark(acct, until, why="subscription unusable")  # O(a)
    if prof and prof != acct:  # O(1)
        usage_limits.mark(prof, until, why="subscription unusable")  # O(a)
    why = f"account {acct} cannot use its subscription"  # O(1)
    live_marks = usage_limits.active()  # O(a)
    if any(live_marks.get(n, 0) < until for n in ({acct, prof} if prof else {acct})):  # mark swallows write errors; an older, shorter mark is no recorded skip | O(a)
        _park(p, sd, repo, b, f"lead stopped: {why}; its skip could not be recorded", out)  # O(size)
        return out  # O(1)
    left = list(b.get("moved_from") or [])  # O(m)
    if acct in left or prof in left:  # O(m)
        _park(p, sd, repo, b, f"lead stopped again: {why}", out)  # O(size)
        return out  # O(1)
    phase = b.get("phase") or "single"  # O(1)
    rc = run_config.active(wt / ".superlite")  # O(file)
    lrc = run_config.build_lead(rc) if phase == "build" else rc  # O(1)
    if lrc is None:  # O(1)
        _park(p, sd, repo, b, f"lead stopped: {why}; no lead.build_model in the run config", out)  # O(size)
        return out  # O(1)
    brief = _write_brief(sd, data, {**b, "state": "parked", "reason": f"lead stopped: {why}"}, wt, b.get("branch") or "", lrc, phase, _summaries(sd, data, b, backlog_brief))  # O(size) + spawns
    model = lrc["lead"]["model"]  # O(1)
    _stop(sd, old)  # the old session stays bound to the run until stopped; stopping it after the spawn would also stop the new lead's workers | O(w)
    live = orchestrator.alive_owner(wt / ".superlite")  # O(d)
    for _ in range(int(OWNER_WAIT_S / 0.25)):  # the stopped lead's process may still be ending | O(1)
        if not live:  # O(1)
            break  # O(1)
        time.sleep(0.25)  # O(1)
        live = orchestrator.alive_owner(wt / ".superlite")  # O(d)
    if live:  # its session stays bound and the new lead's orchestrator set would refuse | O(1)
        _park(p, sd, repo, b, f"lead stopped: {why}; old lead session {live[0]} still runs (pid {live[1]})", out)  # O(size)
        return out  # O(1)
    since = _now_ms()  # taken before the spawn: a stop the new lead records during the brief send is kept | O(1)
    try:  # O(1)
        rec = fleet_lead.spawn_lead(sd, wt, model, rc=lrc)  # O(1) + spawns
    except SystemExit:  # O(1)
        _park(p, sd, repo, b, f"lead stopped: {why}; no lead started on another account", out)  # O(size)
        return out  # O(1)
    try:  # O(1)
        fleet_io.send_brief(sd, rec["id"], str(brief), bid)  # O(w)
    except (fleet.hc.HerdrError, OSError, KeyError):  # O(1)
        _stop(sd, rec["id"])  # O(w)
        _park(p, sd, repo, b, f"lead stopped: {why}; new lead {rec['id']} got no brief", out)  # O(size)
        return out  # O(1)

    def mark(d: dict[str, Any]) -> None:  # O(b)
        x = bs.batch(d, bid)
        x.update({"lead": rec["id"], "agent": rec["name"], "since": since,
                  "leads": list(x.get("leads") or []) + [{"id": rec["id"], "phase": phase, "model": model}],
                  "moved_from": left + [acct], "reprompted": False, "question_reprompted": False, "idle_reprompted": False,
                  "idle_at": 0, "gone_seen": {}, "gone_workers": []})  # O(1)
    bs.update(p, mark)  # O(size)
    return [f"{bid} moved: lead {old} stopped: {why}; skipped until {usage_limits.clock(until)}; lead {rec['id']} runs on account {rec.get('account') or 'unknown'}"]  # O(1)


def _round(root: Path, sd: Path, p: Path, states: dict[str, Any]) -> list[str]:
    import fleet_io
    import fleet
    import ship_lock
    data = bs.load(p)  # O(size)
    out: list[str] = []  # O(1)
    for b in [x for x in data["batches"] if x["state"] == "parked" and x.get("agent") and x.get("lead")]:  # O(b)
        if states.get("v") is None:  # O(1)
            try:  # O(1)
                states["v"] = fleet.hc.agent_states()  # O(w)
            except fleet.hc.HerdrError:  # O(1)
                states["v"] = False  # O(1)
        if states["v"] is not False and b["agent"] in states["v"]:  # the lead parked the batch itself and still lives
            _cost("record", root, b, "parked")  # O(size)
            bg = _bg_at_park(sd, b["lead"])  # before the stop closes the pane | O(w + p^2)
            bs.update(p, lambda d, bid=b["id"], bg=bg: bs.batch(d, bid).__setitem__("bg_at_park", bg) if bg else bs.batch(d, bid).pop("bg_at_park", None))  # the key holds this park's commands only, as _park does | O(size)
            try:  # O(1)
                ship_lock.release(ship_lock.lock_path(data.get("repo", "")), b["id"])  # O(1)
            except (OSError, ValueError):  # O(1)
                pass  # O(1)
            _stop(sd, b["lead"])  # O(w)
            out.append(f"{b['id']} parked: {_cut(_flat(b.get('reason') or 'parked by its lead'), b['id'])}")  # O(len)
    for b in [x for x in data["batches"] if x["state"] == "running"]:  # O(b)
        if b.get("limited_until"):  # O(1)
            out.extend(_limit_wait(p, sd, data, b))  # O(size)
            continue  # O(1)
        bid, wt, since = b["id"], Path(b.get("worktree") or ""), b.get("since", 0)  # O(1)
        rec = fleet_io.latest_stop(sd, b["lead"], since)  # O(m)
        q = wt / ".superlite" / "question.json"  # O(1)
        try:  # O(1)
            fresh = q.stat().st_mtime * 1000 >= since  # O(1)
        except OSError:  # O(1)
            fresh = False  # O(1)
        if rec is not None and not fresh and fleet_io.waiting_bg(rec):  # O(1)
            import fleet_remote_account
            if not fleet_remote_account.signed_out_stop(rec) and not lapsed_stop(rec) and usage_limits.limit_until(rec.get("last"), _now_ms()) is None:  # a limit stop passes the gate like a sign-in stop (#1692); a held background stop is no answer until fleet wait's release rule holds (#1196, #1409) | O(l)
                if states.get("v") is None:  # O(1)
                    try:  # O(1)
                        states["v"] = fleet.hc.agent_states()  # O(w)
                    except fleet.hc.HerdrError:  # O(1)
                        states["v"] = False  # O(1)
                st = states["v"].get(b.get("agent")) if isinstance(states["v"], dict) else None  # O(1)
                if not fleet_io.bg_released(rec, st, _now_ms()):  # O(T)
                    rec = None  # O(1)
        if rec is None:  # O(1)
            if states.get("v") is None:  # O(1)
                try:  # O(1)
                    states["v"] = fleet.hc.agent_states()  # O(w)
                except fleet.hc.HerdrError:  # O(1)
                    states["v"] = False  # O(1)
            if states["v"] is not False and b.get("agent") not in states["v"]:  # O(1)
                if b.get("merged"):  # PR is merged: the lead's pane ending is the normal end
                    out.extend(_shipped(p, sd, root, b, wt))  # O(size)
                    continue  # O(1)
                _park(p, sd, data.get("repo", ""), b, "lead pane gone", out, capture=False)  # O(size)
            elif isinstance(states["v"], dict) and b.get("agent") in states["v"] and b.get("worktree"):  # O(1)
                out.extend(_gone(p, sd, b, states["v"]))  # O(w)
                out.extend(_idle(p, sd, data, b, states))  # O(w + files)
            continue  # O(1)
        if fresh:  # O(1)
            try:  # O(1)
                obj = json.loads(q.read_text(encoding="utf-8"))  # O(size)
                cuts = bc.fit_question(obj)  # O(size)
                errs = bc.check_question(obj)  # O(size)
            except (OSError, ValueError, RecursionError):  # O(1)
                cuts, errs = [], ["not JSON"]  # O(1)
            reason = f"invalid question.json: {'; '.join(errs)}"  # O(1)
            if errs and b.get("question_reprompted"):  # O(1)
                _park(p, sd, data.get("repo", ""), b, reason, out)  # O(size)
            elif errs:  # O(1)
                bs.update(p, lambda d, bid=bid: bs.batch(d, bid).update({"question_reprompted": True, "since": _now_ms()}))  # O(size)
                if fleet_io.main(["send", b["lead"], "--text", QUESTION_FIX.format(errs="; ".join(errs[:5])), "--plan", str(sd)]):  # O(w)
                    _park(p, sd, data.get("repo", ""), b, reason, out)  # O(size)
            else:  # O(1)
                bs.update(p, lambda d, bid=bid: bs.batch(d, bid).__setitem__("state", "needs_decision"))  # O(size)
                out.append(f"{bid} needs_decision question={q}")  # O(1)
                out.extend(bc.cut_lines(cuts, f"{bid} "))  # O(c)
            continue  # O(1)
        if b.get("merged"):  # O(1)
            out.extend(_shipped(p, sd, root, b, wt))  # O(size)
            continue  # O(1)
        if lapsed_stop(rec) and not STATUS.search(_stop_text(rec)):  # a report with a Status line is no lapsed stop | O(size)
            out.extend(_move_lead(p, sd, data, b, wt))  # O(size) + spawns
            continue  # O(1)
        until = usage_limits.limit_until(rec.get("last"), int(rec.get("t") or _now_ms()))  # O(len)
        if until is not None and not STATUS.search(_stop_text(rec)):  # a report with a Status line is no limit stop, even when it opens with a limit quote | O(size)  # a usage-limit stop pauses the batch, never parks it (#1692) | O(1)
            out.extend(_limit_pause(p, sd, b, rec, until))  # O(size)
            continue  # O(1)
        if rec.get("transcript"):  # O(1)
            try:  # O(1)
                text = str(fleet_io.report_text(rec["transcript"]) or "")  # O(size)
            except Exception:  # O(1)
                text = ""  # O(1)
            lastc = status_reason(text, str(rec.get("last") or "lead stopped"))  # O(len)
            if _lags(text, str(rec.get("last") or "")):  # O(len)
                if _now_ms() - rec.get("t", 0) < fleet_io.READ_MS:  # O(1)
                    continue  # O(1)
                if STATUS.search(str(rec.get("last") or "")) and not no_change_reason(str(rec.get("last") or "")) and not (b.get("phase") == "plan" and planned_path(str(rec.get("last") or ""))):  # O(len)
                    _park(p, sd, data.get("repo", ""), b, f"{lastc} (transcript unread)", out)  # O(size)
                    continue  # O(1)
        stop = _stop_text(rec)  # O(size)
        pp = planned_path(status_reason(stop, str(rec.get("last") or "lead stopped"))) if b.get("phase") == "plan" else None  # O(len)
        if pp:  # O(1)
            out.extend(_build_start(p, sd, data, b, wt, pp, fleet_io))  # O(size) + spawns
            continue  # O(1)
        nc = no_change_reason(status_reason(stop, str(rec.get("last") or "lead stopped")))  # O(len)
        if nc:  # O(1)
            import backlog_ship
            try:  # O(1)
                notes = (wt / ".superlite" / "notes.md").read_text(encoding="utf-8", errors="replace")  # O(size)
            except OSError:  # O(1)
                notes = ""  # O(1)
            items = backlog_ship._keep_notes(sd, bid, notes)  # O(len)
            summ = sd / "backlog" / f"{bid}.md"  # O(1)
            summ.parent.mkdir(parents=True, exist_ok=True)  # O(1)
            summ.write_text(bb.summary({**b, "no_change": nc, **items}, notes), encoding="utf-8")  # O(len)
            fields = {"no_change": nc, "open_issues": list(b.get("issues") or []), **items}  # O(i)
            bs.update(p, lambda d, bid=bid, fields=fields: bs.batch(d, bid).update(fields))  # O(size)
            out.extend(_shipped(p, sd, root, {**b, **fields}, wt, push=False))  # O(size)
            continue  # O(1)
        if STATUS.search(stop):  # O(len)
            _park(p, sd, data.get("repo", ""), b, status_reason(stop, str(rec.get("last") or "lead stopped")), out)  # O(size)
            continue  # O(1)
        cut = " ".join(str(rec.get("last") or "").split())[:120] or "-"  # O(len)
        reason = f"no status in stop text: {cut}"  # O(1)
        if b.get("reprompted"):  # O(1)
            _park(p, sd, data.get("repo", ""), b, reason, out)  # O(size)
            continue  # O(1)
        bs.update(p, lambda d, bid=bid: bs.batch(d, bid).update({"reprompted": True, "since": _now_ms()}))  # O(size)
        if fleet_io.main(["send", b["lead"], "--text", REPROMPT_PLAN if b.get("phase") == "plan" else REPROMPT, "--plan", str(sd)]):  # O(w)
            _park(p, sd, data.get("repo", ""), b, reason, out)  # O(size)
    return out  # O(b)


def _git(root: str | Path, args: Sequence[str], timeout: float = 30) -> tuple[int, str, str]:  # -> (rc, stdout, last stderr line cut to 200)
    try:  # O(1)
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=timeout)  # O(repo)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:  # O(1) ValueError: UnicodeDecodeError on undecodable output
        return 1, "", (str(e).strip().splitlines() or [type(e).__name__])[-1][:200]  # O(1)
    err = [x for x in r.stderr.splitlines() if x.strip()]  # O(len)
    return r.returncode, r.stdout.strip(), (err[-1].strip()[:200] if err else "")  # O(1)


def _blocked_by_corrections(root: Path, d: str, file: str) -> tuple[str, str] | None:  # (why, command) when incoming commits change `file`
    if _git(root, ["diff", "--quiet", "HEAD", f"origin/{d}", "--", file])[0] != 1:  # O(size)
        return None  # O(1)
    try:  # O(1)
        mine = (root / file).read_bytes()  # O(size)
        theirs = subprocess.run(["git", "-C", str(root), "show", f"origin/{d}:{file}"], capture_output=True, timeout=30)  # O(size)
    except (OSError, subprocess.TimeoutExpired):  # O(1) unreadable: nothing is known to be held, so name no command
        return None  # O(1)
    q = shlex.quote(str(root))  # O(len)
    # the checkout drops the whole edit: safe only when HEAD has the file, origin holds the working bytes exactly and the index is HEAD's or origin's
    held = (theirs.returncode == 0 and theirs.stdout == mine and _git(root, ["show", f"HEAD:{file}"])[0] == 0  # O(size)
            and any(_git(root, ["diff", "--cached", "--quiet", ref, "--", file])[0] == 0 for ref in ("HEAD", f"origin/{d}")))  # O(size)
    if held:  # O(1)
        return f"whose uncommitted edit origin/{d} already holds", f"git -C {q} checkout HEAD -- {file}"  # O(1)
    return (f"whose uncommitted edit origin/{d} lacks",  # O(1)
            f"git -C {q} merge --ff-only --autostash origin/{d} (keeps the edit; a conflict leaves both sides in the file)")


def sync_main(root: Path, repo: str = "") -> list[str]:
    """Plan-time sync (#590): fast-forward the main checkout, or move a detached ancestor to origin's default branch; at most one line.
    A bisect, rebase or merge in progress, a dirty tracked file and local commits are never touched; every skip is one `sync:` line."""
    return _sync(root, repo, "; triage reads the local files")  # O(repo)


def sync_after_ship(root: Path, repo: str, bid: str) -> list[str]:
    """The same move after batch `bid` shipped (#1688); the batch's own ship lock does not block it, another batch's does."""
    return _sync(root, repo, "", own=bid)  # O(repo)


def _sync(root: Path, repo: str, tail: str, own: str = "") -> list[str]:
    """Fast-forward the main checkout when it is on the default branch, clean and behind (#590); returns at most one output line.
    A detached checkout that is an ancestor of origin's default branch moves with `git checkout --detach` (#1688).
    An uncommitted corrections file alone does not block it; when an incoming commit changes that file, the line names the command (#1479)."""
    if os.environ.get("SUPERLITE_FLEET_WORKER"):  # O(1) a lead or worker never moves main's checkout
        return []  # O(1)
    if not (Path(root) / ".git").exists():  # O(1) no checkout (a directory in a main checkout, a file in a linked worktree): spawn no git
        return []  # O(1)
    rc, out, _ = _git(root, ["remote"])  # O(1)
    if rc != 0 or "origin" not in out.split():  # O(1)
        return []  # O(1)
    rc, ref, _ = _git(root, ["symbolic-ref", "--short", "refs/remotes/origin/HEAD"])  # O(1)
    if rc != 0 or not ref.startswith("origin/"):  # O(1)
        return ["sync: origin/HEAD is not set; not fast-forwarded (git remote set-head origin --auto sets it)"]  # O(1)
    d = ref[len("origin/"):]  # O(1)
    rc, cur, err = _git(root, ["branch", "--show-current"])  # O(1)
    if rc != 0:  # O(1)
        return [f"sync: git branch --show-current failed ({err}){tail}"]  # O(1)
    detached = not cur  # O(1)
    verb = "not moved" if detached else "not fast-forwarded"  # O(1)
    if not detached and cur != d:  # O(1)
        return [f"sync: main checkout is on {cur}, not {d}; not fast-forwarded{tail}"]  # O(1)
    if repo:  # O(1)
        import ship_lock
        try:  # O(1)
            held = ship_lock.holder(ship_lock.lock_path(repo))  # O(1)
        except Exception:  # O(1) an unreadable lock dir never stops the plan
            held = None  # O(1)
        if isinstance(held, dict) and held.get("batch") and held["batch"] != own:  # O(1)
            how = "moves" if detached else "fast-forwards"  # O(1)
            return [f"sync: {held['batch']} holds the ship lock; {verb} (its merge {how} the checkout)"]  # O(1)
    rc, _, err = _git(root, ["fetch", "--quiet", "origin", d], 60)  # O(repo)
    if rc != 0:  # O(1)
        return [f"sync: git fetch origin {d} failed ({err}){tail}"]  # O(1)
    rc, behind, err = _git(root, ["rev-list", "--count", f"HEAD..origin/{d}"])  # O(commits)
    if rc != 0 or not behind.isdigit():  # O(1)
        return [f"sync: git rev-list failed ({err}){tail}"]  # O(1)
    if behind == "0":  # O(1)
        return []  # O(1)
    rc, ahead, err = _git(root, ["rev-list", "--count", f"origin/{d}..HEAD"])  # O(commits)
    if rc != 0 or not ahead.isdigit():  # O(1)
        return [f"sync: git rev-list failed ({err}){tail}"]  # O(1)
    if ahead != "0":  # O(1)
        return [f"sync: main checkout is {behind} behind and {ahead} ahead of origin/{d}; {verb}{tail}"]  # O(1)
    names = ("BISECT_LOG", "rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD")  # O(1)
    rc, paths, err = _git(root, ["rev-parse", *[x for n in names for x in ("--git-path", n)]])  # O(1)
    if rc != 0 or len(paths.splitlines()) < len(names):  # O(1)
        return [f"sync: git rev-parse --git-path failed ({err}); {verb}{tail}"]  # O(1)
    if any((root / x).exists() for x in paths.splitlines()):  # O(1)
        return [f"sync: main checkout has a git bisect, rebase or merge in progress; {verb}{tail}"]  # O(1)
    rc, dirty, _ = _git(root, ["status", "--porcelain", "--untracked-files=no"])  # O(files)
    import corrections  # O(1)
    kept = False  # O(1)
    if dirty:  # O(1)
        diffs = [_git(root, ["diff", *a, "--name-only", "--no-renames", *b]) for a, b in (([], ["HEAD", "--"]), (["--cached"], []))]  # O(files)
        unmerged = _git(root, ["diff", "--name-only", "--diff-filter=U"])  # O(files)
        kept = all(r[0] == 0 for r in diffs) and unmerged[0] == 0 and not unmerged[1] and {n for r in diffs for n in r[1].splitlines()} == {corrections.FILE}  # O(files)
    if dirty and not kept:  # O(1)
        return [f"sync: main checkout is {behind} behind origin/{d} and has uncommitted changes; {verb}{tail}"]  # O(1)
    old = _git(root, ["rev-parse", "--short=7", "HEAD"])[1]  # O(1)
    cmd = ["checkout", "--detach", "--no-overwrite-ignore", "--quiet", f"origin/{d}"] if detached else ["merge", "--ff-only", "--no-autostash", "--quiet", f"origin/{d}"]  # O(1)
    rc, _, err = _git(root, cmd)  # O(files)
    if rc != 0:  # O(1)
        why = _blocked_by_corrections(root, d, corrections.FILE) if kept else None  # O(size)
        if why:  # O(1)
            return [f"sync: main checkout is {behind} behind origin/{d}; {verb}: origin/{d} changes {corrections.FILE}, "  # O(1)
                    f"{why[0]}; next: {why[1]}{tail}"]
        return [f"sync: git {'checkout --detach' if detached else 'merge --ff-only'} origin/{d} failed ({err}){tail}"]  # O(1)
    new = _git(root, ["rev-parse", "--short=7", "HEAD"])[1]  # O(1)
    what = f"moved {old}..{new} to origin/{d} (detached, {behind} new)" if detached else f"fast-forwarded {old}..{new} to origin/{d} ({behind} new)"  # O(1)
    return [f"sync: main checkout {what}"  # O(1)
            + (f"; {corrections.FILE} keeps its uncommitted lines" if kept else "")]


def run_end(root: Path, sd: Path, p: Path) -> list[str]:
    """The run end line (#590): every batch shipped or parked and the fleet still on; never stops a live worker.
    A stored standing note adds one more line after it (#777). A fleet another run's live worker uses stays on (#1459)."""
    data = bs.load(p)  # O(size)
    lines = _run_end_lines(root, sd, data)  # O(w)
    nt = data.get("note")  # O(1)
    if not lines or not isinstance(nt, dict) or bs.note_line(data) is None:  # O(1) note_line is None for a non-dict note
        return lines  # O(1)
    cl = lambda v: re.sub(r"[\x00-\x1f\x7f]", " ", str(v))  # O(len)
    n = len(nt["text"].split("\n"))  # O(len)
    return lines + [f"run end: standing note from {cl(nt.get('file'))} ({cl(nt.get('time'))}, {n} line{'' if n == 1 else 's'}) "
                    "still goes into every later lead brief; sl backlog note /dev/null clears it"]  # O(len)


def ship_lines(data: dict[str, Any]) -> list[str]:
    """One line per parked batch whose from-main ship holds or waits for the ship lock; [] on any error (#1365)."""
    try:  # O(1)
        import ship_lock  # O(1)
        parked = [b["id"] for b in data["batches"] if b["state"] == "parked"]  # O(b)
        if not parked:  # O(1)
            return []  # O(1)
        path, now = ship_lock.lock_path(data["repo"]), _now_ms()  # O(1)
        h: dict[str, Any] | None = ship_lock.holder(path)  # O(1)
        held = h["batch"] if h and now - h["time"] <= ship_lock.STALE_MS else None  # O(1)
        queued = {e.get("batch") for e in ship_lock.waiters(path, now)}  # O(q)
        out = []  # O(1)
        for bid in parked:  # O(b)
            how = "holds" if bid == held else "waits for" if bid in queued else None  # O(1)
            if how:  # O(1)
                out.append(f"run end: {bid} is parked and a ship of it (merge --from-main) {how} the ship lock; fleet off does not stop it")  # O(1)
        return out  # O(b)
    except Exception:  # O(1) a hint only: never break the run end
        return []  # O(1)


def _leave_fleet(sd: Path) -> int | None:  # take run `sd` out of a shared fleet: its stopped workers and its link go (#1459); the count, None without a link | O(w)
    import fleet_io  # O(1)
    import fleet_state  # O(1)
    link = sd / "fleet.json"  # O(1)
    if not link.is_symlink():  # O(1)
        return None  # O(1)
    with fleet_state.locked(sd):  # O(1) plus wait
        data = fleet_state.load(sd)  # O(w)
        me = sd.resolve()  # O(1)
        gone = [w for w, v in data["workers"].items() if v.get("state") == "stopped" and (r := fleet_io.run_of(v)) is not None and r.resolve() == me]  # O(w)
        for w in gone:  # O(w)
            del data["workers"][w]  # O(1)
        fleet_state.save(sd, data)  # O(w)
    link.unlink()  # O(1)
    return len(gone)  # O(1)


def _session_fleet() -> Path | None:  # the folder of the session's fleet pointer (#1464); None without one | O(w)
    try:  # a hint: it never fails the run end | O(1)
        import fleet_state  # O(1)
        d = fleet_state.session_fleet()  # O(w)
        return None if d is None else Path(d).resolve()  # O(1)
    except Exception:  # O(1)
        return None  # O(1)


def _run_end_lines(root: Path, sd: Path, data: dict[str, Any]) -> list[str]:
    import contextlib
    import io
    if os.environ.get("SUPERLITE_FLEET_WORKER"):  # O(1)
        return []  # O(1)
    batches = data["batches"]  # O(b)
    if not batches or any(b["state"] in ("planned", "running", "needs_decision") or bs.resumable(data, b) for b in batches):  # O(b * after)
        return []  # O(1)
    import fleet
    import fleet_io
    import fleet_state
    if not fleet_state.is_on(sd):  # O(1)
        return []  # O(1)
    try:  # O(1)
        import main_cost  # O(1)
        main_cost.record_main(root)  # O(size)
    except Exception:  # O(1)
        pass  # O(1)
    head = "run end: every batch shipped or parked; "  # O(1)
    ships = ship_lines(data)  # O(b * q)
    fstate: dict[str, Any] = fleet_state.load(sd)  # O(w)
    workers = fstate.get("workers", {})  # O(w)
    num = lambda w: int(re.sub(r"\D", "", w) or 0)  # O(len)
    live = sorted((w for w, v in workers.items() if v.get("state") != "stopped"), key=num)  # O(w log w)
    own = [w for w in live if fleet_io.of_run(sd, workers[w])]  # O(w)
    other = " ".join(w for w in live if w not in own)  # O(w^2)
    if own:  # O(1)
        way = (f"sl fleet stop --all --plan {sd} stops them; the fleet stays on for other runs (live workers {other})" if other
               else "sl fleet off stops and clears them")  # O(w)
        return [head + f"live workers {' '.join(own)} still run: {way}"] + ships  # O(w)
    if other:  # another run's worker lives: this run only leaves the fleet (#1459) | O(1)
        n = _leave_fleet(sd)  # O(w)
        left = "" if n is None else f"; this run's link removed (stopped workers cleared: {n})"  # O(1)
        return [head + f"fleet stays on for other runs (live workers {other}){left}"] + ships  # O(q)
    before = _session_fleet()  # O(w)
    try:  # O(1)
        with contextlib.redirect_stdout(io.StringIO()):  # O(1)
            rc = fleet.main(["off", "--plan", str(sd)])  # O(w)
    except (Exception, SystemExit) as e:  # O(1)
        return [head + f"sl fleet off failed ({e}): run it again"] + ships  # O(q)
    if rc:  # O(1)
        return [head + f"sl fleet off failed ({rc}): run it again"] + ships  # O(q)
    back = _session_fleet()  # O(w)
    again = f"; this session's fleet is {back} now" if back is not None and back != before else ""  # O(1)
    return [head + f"fleet off (stopped workers cleared: {len(workers)}){again}"] + ships  # O(q)


def urgent(line: str) -> bool:  # a line main must see now: a question or a park | O(len)
    return bool(re.match(r"\S+ (needs_decision |parked: )", line))  # O(len)


def retry_refusal(line: str) -> bool:  # a start refusal that a later start can clear | O(len)
    if not line.startswith("BLOCKED:"):  # O(1)
        return False  # O(1)
    if (line == "BLOCKED: no account with headroom" or f" lead did not start{NO_HEADROOM}" in line) and usage_limits.active():  # accounts wait on a usage limit: the paused lead resumes later (#1692) | O(a)
        return True  # O(1)
    return any(x in line for x in ("waiting for disk:", "is still running", "no free slot", " waits for ", "shares files with running")) or line.endswith(", or --over-limit")  # O(len)


def parked_lines(p: Path, skip: Container[str] = ()) -> list[str]:  # O(b^2 + len): one line per parked batch with the way back (#1313)
    out = []  # O(1)
    batches = bs.load(p)["batches"]  # O(size)
    done = {b["id"] for b in batches if b.get("state") == "shipped"}  # O(b)
    for b in batches:  # O(b)
        if b.get("state") != "parked" or b["id"] in skip:  # O(1)
            continue  # O(1)
        bid = b["id"]  # O(1)
        r = _cut(_flat(b.get("reason") or "-"), bid)  # O(len)
        after = b.get("after")  # O(1)
        if after:  # O(1)
            left = [x for x in after if x not in done]  # O(after)
            way = (f"; sl backlog run resumes it once {' and '.join(left)} shipped, sl backlog start {bid} now" if left
                   else f"; {' and '.join(after)} shipped: sl backlog run or sl backlog start {bid} resumes it")  # O(after)
        else:  # O(1)
            way = "" if f"sl backlog start {bid}" in r else f"; sl backlog start {bid} resumes it"  # O(len)
        out.append(f"{bid} is parked: {r}{way}")  # O(len)
    return out  # O(b)


def planned_lines(p: Path) -> list[str]:  # one line per planned batch: what it waits on, or how it starts (#1365) | O(b^2 * files)
    data = bs.load(p)  # O(size)
    active = [x for x in data["batches"] if x["state"] in ACTIVE]  # O(b)
    out = []  # O(1)
    for b in [x for x in data["batches"] if x["state"] == "planned"]:  # O(b)
        bid = b["id"]  # O(1)
        wait = bs.waits_for(data, b)  # O(depends * b)
        other = next((o for o in active if bc.serial_files(b, o)), None)  # O(b * files)
        if wait:  # O(1)
            why = f": waits for {wait}"  # O(len)
        elif other:  # O(1)
            why = f": shares files with {other['state']} {other['id']}"  # O(1)
        elif _unanswered(b):  # O(q)
            why = ": open decisions (sl backlog decide --print)"  # O(1)
        else:  # O(1)
            why = f"; sl backlog start {bid} or sl backlog run starts it"  # O(1)
        out.append(f"{bid} is planned{why}")  # O(len)
    return out  # O(b)


def slot_waits(data: dict[str, Any], cap: int) -> list[str]:  # the startable batches that only lack a slot (#1365) | O(b log b * files)
    active = sum(1 for b in data["batches"] if b["state"] in ACTIVE)  # O(b)
    return [] if cap > active else bs.startable(data, active + len(data["batches"]))  # O(b log b * files)


def _with_parked(p: Path, ends: list[str], lines: Iterable[str] = ()) -> list[str]:  # O(b + lines): run end lines plus the parked batches no round line named
    if not ends:  # O(1)
        return ends  # O(1)
    return ends + parked_lines(p, skip=tuple(m.group(1) for m in (re.match(r"(B\d+) parked:", x) for x in lines) if m))  # O(b + lines)


def _no_running(root: Path, sd: Path, p: Path, extra: Iterable[str] = (), head: str = "no running batch") -> int:  # O(w)
    print("\n".join([head, *parked_lines(p), *planned_lines(p), *extra, *run_end(root, sd, p)]), flush=True)  # O(w)
    return 0  # O(1)


def cmd_wait(a: argparse.Namespace) -> int:
    root = _root()  # O(1)
    try:  # O(1)
        import main_cost  # O(1)
        main_cost.note_session(root)  # O(size)
    except Exception:  # O(1)
        pass  # O(1)
    sd, p = root / ".superlite", bs.path(root)  # O(1)
    if not any(b["state"] == "running" or (b["state"] == "parked" and b.get("lead")) for b in bs.load(p)["batches"]):  # O(b)
        print("\n".join(["no running batch", *parked_lines(p), *run_end(root, sd, p)]))  # O(w)
        return 0  # O(1)
    window = getattr(a, "window", 0) or 0  # O(1)
    deadline = time.monotonic() + a.timeout  # O(1)
    first = None  # when the first round with lines ended (a window only) | O(1)
    while True:  # O(timeout / poll)
        lines = _round(root, sd, p, {})  # O(b * m)
        if lines:  # O(1)
            mline = machine_park_line(lines)  # O(lines)
            if window <= 0 or any(urgent(x) for x in lines):  # O(lines)
                print("\n".join(([mline] if mline else []) + lines + _with_parked(p, run_end(root, sd, p), lines)))  # O(lines)
                return 0  # O(1)
            print("\n".join(([mline] if mline else []) + lines), flush=True)  # O(lines)
            if first is None:  # O(1)
                first = time.monotonic()  # O(1)
        if not any(b["state"] == "running" for b in bs.load(p)["batches"]):  # O(b)
            if first is not None:  # O(1)
                ends = _with_parked(p, run_end(root, sd, p))  # O(w)
                if ends:  # O(1)
                    print("\n".join(ends))  # O(w)
                return 0  # O(1)
            print("\n".join(["no running batch", *parked_lines(p), *run_end(root, sd, p)]))  # O(w)
            return 0  # O(1)
        if first is not None and (time.monotonic() - first >= window or time.monotonic() >= deadline):  # O(1)
            ends = _with_parked(p, run_end(root, sd, p))  # O(w)
            if ends:  # O(1)
                print("\n".join(ends))  # O(w)
            return 0  # O(1)
        if time.monotonic() >= deadline:  # O(1)
            print("TIMEOUT")  # O(1)
            return 0  # O(1)
        time.sleep(a.poll)  # O(poll)


def take_fleet(sd: Path) -> str | None:  # move the run's fleet to the session that runs `sl backlog run` (#1603); the stderr line, or None when nothing moved | O(w)
    import fleet_state  # O(1)
    if not fleet_state.is_on(sd):  # O(w)
        return None  # O(1)
    me = fleet_state.owner()  # O(1)
    sid = me.get("owner_session")  # O(1)
    if not sid:  # O(1)
        return None  # O(1)
    with fleet_state.locked(sd):  # O(1) plus wait
        data = fleet_state.load(sd)  # O(w)
        if not data.get("on"):  # fleet went off while this waited for the lock | O(1)
            return None  # O(1)
        old = data.get("owner_session")  # O(1)
        if old == sid:  # this session owns it: only a missing pointer needs repair | O(w)
            if fleet_state.session_fleet(sid) is None:  # O(w)
                fleet_state.remember(sd, sid)  # O(1)
            return None  # O(1)
        mine = fleet_state.session_fleet(sid)  # O(w)
        if mine is not None and Path(mine).resolve() != fleet_state.path(sd).parent.resolve():  # O(1)
            return None  # O(1)
        data.pop("owner_pid", None)  # O(1)
        data.update(me)  # O(1)
        fleet_state.save(sd, data)  # O(w)
    kept = fleet_state.remember(sd, sid) is not None  # O(1)
    return f"fleet: owner_session moved from {str(old)[:8]} to {sid[:8]} (sl backlog run runs here)" + ("" if kept else "; the session pointer was not written")  # O(1)


def cmd_run(a: argparse.Namespace) -> int:
    """Start, wait, start again until a batch needs main (#673)."""
    import contextlib
    import io
    if os.environ.get("SUPERLITE_FLEET_WORKER"):  # O(1)
        return _refuse("sl backlog run runs only in the main session")  # O(1)
    root = _root()  # O(1)
    moved = take_fleet(root / ".superlite")  # O(w)
    if moved:  # O(1)
        print(moved, file=sys.stderr)  # O(1)
    try:  # O(1)
        import main_cost  # O(1)
        main_cost.note_session(root)  # O(size)
    except Exception:  # O(1)
        pass  # O(1)
    import backlog
    sd, p = root / ".superlite", bs.path(root)  # O(1)
    deadline = time.monotonic() + a.timeout  # O(1)
    drain = a.drain  # start nothing; end after the last lead (#1365) | O(1)
    due, retry, last, seen = not drain, False, 0.0, set()  # O(1)
    shown = None  # O(1) the cap of the last printed cap: line
    held, config_line = None, None  # O(1) the hold line printed since a batch ran; the printed run config line
    cap, shipped = a.cap, set()  # O(1) shipped ids as of the last start round
    shipped_now = lambda: {b["id"] for b in bs.load(p)["batches"] if b["state"] == "shipped"}  # O(size)
    while True:  # O(timeout / poll)
        if not drain and (due or (retry and time.monotonic() - last >= a.retry)):  # O(1)
            backlog.set_standing(root)  # O(b)
            cap = a.cap  # O(1)
            if cap is None:  # O(1) read the cap again for each start round
                data = bs.load(p)  # O(size)
                if any(b["state"] == "planned" or bs.resumable(data, b) for b in data["batches"]):  # O(b * after)
                    import backlog_cap  # O(1)
                    cap, cap_line = backlog_cap.start_cap(root, a.model, a.config)  # O(b + a*l)
                    if cap != shown:  # O(1)
                        print(cap_line, flush=True)  # O(1)
                        shown = cap  # O(1)
                else:  # O(1)
                    import backlog_cap  # O(1)
                    cap = backlog_cap.FIXED_CAP  # O(1)
            ns = argparse.Namespace(batch=[], cap=cap, model=a.model, config=a.config, machine_wait=a.machine_wait, over_limit=a.over_limit, config_line=config_line)  # O(1)
            buf = io.StringIO()  # O(1)
            with contextlib.redirect_stdout(buf):  # O(1)
                rc = cmd_start(ns)  # O(start)
            due, last = False, time.monotonic()  # O(1)
            config_line, shipped = getattr(ns, "config_line", config_line), shipped_now()  # O(size)
            out = [x for x in buf.getvalue().splitlines() if x != "no startable batch"]  # O(lines)
            retry = any(retry_refusal(x) for x in out)  # O(lines)
            show = [x for x in out if not (retry_refusal(x) and x in seen)]  # O(lines)
            seen.update(x for x in out if retry_refusal(x))  # O(lines)
            fatal = any(x.startswith("BLOCKED:") and not retry_refusal(x) for x in out)  # O(lines)
            if show or fatal:  # O(1)
                print("\n".join(show + (run_end(root, sd, p) if fatal else [])), flush=True)  # O(lines)
            if fatal:  # O(1)
                return 3 if rc == 3 else 2  # O(1)
        lines = _round(root, sd, p, {})  # O(b * m)
        if lines:  # O(1)
            mline = machine_park_line(lines)  # O(lines)
            stop = any(urgent(x) and not (drain and " parked: " in x) for x in lines)  # a drain goes on after a park | O(lines)
            end = _with_parked(p, run_end(root, sd, p), lines) if stop else []  # O(w)
            print("\n".join(([mline] if mline else []) + lines + end), flush=True)  # O(lines)
            if stop:  # O(1)
                return 0  # O(1)
            due = True  # O(1)
            continue  # O(1)
        if not drain and shipped_now() != shipped:  # main shipped a batch: start again | O(size)
            due = True  # O(1)
            continue  # O(1)
        data = bs.load(p)  # O(size)
        if any(b["state"] == "running" for b in data["batches"]):  # O(b)
            held = None  # O(1)
        else:  # O(1)
            ids = [] if drain else slot_waits(data, cap)  # O(b log b * files)
            if not ids:  # O(1)
                return _no_running(root, sd, p, head="drained: no lead runs" if drain else "no running batch")  # O(w)
            hold = f"waiting for room: cap {cap}; start retried every {a.retry} s until --timeout"  # O(1)
            asks = [b["id"] for b in data["batches"] if b["state"] == "needs_decision"]  # O(b)
            if asks:  # O(1)
                how = ", ".join(f"{x} (sl backlog decide --print --batch {x})" for x in asks)  # O(asks)
                hold += f"; {' '.join(ids)} wait; needs_decision: {how}"  # O(ids)
            if hold != held:  # O(1)
                print(hold, flush=True)  # O(1)
                held = hold  # O(1)
            retry = True  # O(1)
        if time.monotonic() >= deadline:  # O(1)
            print("TIMEOUT", flush=True)  # O(1)
            return 0  # O(1)
        time.sleep(a.poll)  # O(poll)


def _answers(f: str | Path, questions: Sequence[object] = ()) -> tuple[dict[str, str] | None, dict[str, str], dict[str, Any], str]:  # -> (answers, by map, steps, error)
    try:  # O(1)
        obj = json.loads(Path(f).read_text(encoding="utf-8"))  # O(size)
    except (OSError, ValueError) as e:  # O(1)
        return None, {}, {}, f"cannot read {f}: {e}"  # O(1)
    ans = obj.get("answers") if isinstance(obj, dict) else None  # O(1)
    if not isinstance(ans, dict) or not 1 <= len(ans) <= 4:  # O(1)
        return None, {}, {}, "answers: 1 to 4 entries"  # O(1)
    out = {}  # O(1)
    for k, v in ans.items():  # O(4 * len)
        if not isinstance(k, str) or _ctrl(k):  # O(len)
            return None, {}, {}, f"bad answer for {_clean(str(k))[:60]}"  # O(len)
        q = next((x for x in questions if isinstance(x, dict) and x.get("question") == k), {})  # O(q)
        text, why = ba.answer_text(v, ba.labels_of(q), False)  # O(len)
        if text is None:  # O(1)
            return None, {}, {}, f"bad answer for {_clean(k)[:60]}: {why}"  # O(len)
        out[k] = text  # O(1)
    by, err = bc.answer_by(obj, out)  # O(4)
    if err:  # O(1)
        return None, {}, {}, err  # O(1)
    steps, err = ba.answer_steps(obj, out, {x["question"]: x for x in questions if isinstance(x, dict) and isinstance(x.get("question"), str)})  # O(q)
    return (out, by, steps, "") if not err else (None, {}, {}, err)  # O(1)


def _stamp_cmd_layer(command: str) -> str | None:  # O(len): the layer of a `python3 scripts/test_layers.py stamp <layer> ...` step command, read as argv; None for any other command, a shell operator or an unbalanced quote
    lex = shlex.shlex(command, posix=True, punctuation_chars=True)  # O(1)
    lex.whitespace_split = True  # O(1)
    try:  # O(1)
        argv = list(lex)  # O(len)
    except ValueError:  # O(1)
        return None  # O(1)
    if len(argv) < 4 or argv[0] not in ("python3", "python") or argv[1] != "scripts/test_layers.py" or argv[2] != "stamp" or argv[3] not in ("unit", "headless", "tui", "evals"):  # O(1)
        return None  # O(1)
    return None if any(set(x) <= set("();<>|&") for x in argv) else argv[3]  # an unquoted operator would chain another command | O(len)


def stamp_layer(question: dict[str, Any], answer: str, step: dict[str, Any] | None) -> str | None:
    """The layer main must stamp for this answer (#1701), or None: from a main step's stamp command, else from an answer that picks a stamp."""
    if step:  # O(1)
        return _stamp_cmd_layer(str(step.get("command", ""))) if step.get("runs") == "main" else None  # O(len)
    label = answer.split("; note: ", 1)[0].strip()  # O(len)
    offered = ba.labels_of(question)  # the labels without ` (Recommended)`, like the parsed answer | O(o)
    if (offered and label not in offered) or not re.search(r"\bstamps?\b", label, re.I) or not re.search(r"\bby ruling\b", label, re.I):  # O(len)
        return None  # O(1)
    if re.search(r"\b(no|not|never|don't|do not|without)\b|n't\b", label, re.I):  # O(len)
        return None  # O(1)
    named = {"evals" if x.lower().startswith("eval") else x.lower() for x in re.findall(r"\b(unit|headless|tui|evals?)\b", label, re.I)}  # O(len)
    if len(named) > 1:  # O(1)
        return None  # O(1)
    if named:  # O(1)
        return next(iter(named))  # O(1)
    m = re.search(r"\b(unit|headless|tui|evals?)\b", str(question.get("question", "")), re.I)  # O(len)
    return ("evals" if str(m.group(1)).lower().startswith("eval") else str(m.group(1)).lower()) if m else None  # O(1)


def _stamp(wt: Path, batch: str, n: int, qs: Sequence[object], ans: dict[str, str], by: dict[str, str], steps: dict[str, Any]) -> tuple[list[str], str]:
    """Run the stamp of each answered question in the batch worktree: (lead message parts, error); a failure stops before any answer file exists."""
    parts: list[str] = []  # O(1)
    stamped: list[str] = []  # O(1)
    if not (wt / "scripts" / "test_layers.py").is_file():  # O(1)
        return parts, ""  # O(1)
    for k, text in ans.items():  # O(4)
        q = next((x for x in qs if isinstance(x, dict) and x.get("question") == k), {})  # O(q)
        layer = stamp_layer(q, text, steps.get(k))  # O(len)
        if not layer:  # O(1)
            continue  # O(1)
        who = "Max" if by.get(k) == "user" else "main"  # O(1)
        label = text.split("; note: ", 1)[0].strip()  # O(len)
        done = f"; already stamped: {', '.join(stamped)} (the store and progress.md keep them)" if stamped else ""  # O(1)
        try:  # O(1)
            r = subprocess.run([sys.executable, "scripts/test_layers.py", "stamp", layer, "--ruling", f"{who}'s answer to {batch} question {n}: {label}", "--root", str(wt)],
                               cwd=wt, capture_output=True, text=True, timeout=120)  # O(run)
        except (subprocess.TimeoutExpired, OSError) as e:  # O(1)
            return parts, f"{batch} stamp {layer} failed ({type(e).__name__}): {_clean(str(e))[-300:]}{done}"  # O(1)
        if r.returncode:  # O(1)
            return parts, f"{batch} stamp {layer} failed ({r.returncode}): {_clean((r.stderr or r.stdout).strip())[-300:]}{done}"  # O(1)
        stamped.append(layer)  # O(1)
        lines = (r.stdout or "").strip().splitlines()  # O(size)
        out = lines[-1] if lines else "stamped"  # O(1)
        steps.pop(k, None)  # O(1)
        parts.append(STAMPED.format(layer=layer, out=out))  # O(1)
        print(f"{batch} stamped {layer}: {out}")  # O(1)
    return parts, ""  # O(1)


def cmd_answer(a: argparse.Namespace) -> int:
    import fleet_io
    if os.environ.get("SUPERLITE_FLEET_WORKER"):  # only Max's session runs this; never a lead or worker
        return _refuse("sl backlog_run answer runs only in the main session")  # O(1)
    root = _root()  # O(1)
    sd, p = root / ".superlite", bs.path(root)  # O(1)
    try:  # O(1)
        b = bs.batch(bs.load(p), a.batch)  # O(b)
    except KeyError:  # O(1)
        return _refuse(f"unknown batch {a.batch}")  # O(1)
    if b["state"] != "needs_decision":  # O(1)
        return _refuse(f"{a.batch} is {b['state']}, not waiting for an answer")  # O(1)
    ed = Path(b["worktree"]) / ".superlite"  # O(1)
    q = ed / "question.json"  # O(1)
    try:  # O(1)
        qs = json.loads(q.read_text(encoding="utf-8")).get("questions") or []  # O(size)
    except (OSError, ValueError, AttributeError):  # O(1)
        qs = []  # O(1)
    ans, by, steps, err = _answers(a.file, qs)  # O(size)
    if ans is None:  # O(1)
        return _refuse(err)  # O(1)
    n = int(b.get("questions", 0)) + 1  # O(1)
    stamped, err = _stamp(Path(b["worktree"]), a.batch, n, qs, ans, by, steps)  # O(run)
    if err:  # O(1)
        return _refuse(err)  # O(1)
    if q.is_file():  # O(1)
        q.replace(ed / f"question-{n}.json")  # O(1)
    af = ed / f"answer-{n}.json"  # O(1)
    af.write_text(json.dumps({"answers": ans, "by": by, **({"steps": steps} if steps else {})}, indent=2), encoding="utf-8")  # O(size)

    def mark(d: dict[str, Any]) -> None:  # O(b)
        x = bs.batch(d, a.batch)
        x.setdefault("answers", {}).update(ans)
        x.setdefault("answered_by", {}).update(by)
        ba.add_steps(x, steps) if steps else None
        x.update({"questions": n, "state": "running", "since": _now_ms(), "reprompted": False, "question_reprompted": False, "idle_reprompted": False, "idle_at": 0})
    bs.update(p, mark)  # O(size)
    if "main" in by.values():  # O(4)
        msg = ANSWER_MAIN.format(af=af)  # O(1)
    else:  # O(1)
        msg = f"Max answered your question: read {af} (record it as a Ruling), then go on with the batch."  # O(1)
    msg += (" " + ba.steps_text(steps)) if steps else ""  # O(steps)
    msg += "".join(" " + s for s in stamped)  # O(stamped)
    rc = fleet_io.main(["send", b["lead"], "--text", msg, "--plan", str(sd)])  # O(w)
    if rc:  # O(1)
        bs.update(p, lambda d: bs.batch(d, a.batch).__setitem__("state", "needs_decision"))  # O(size)
        return 3  # O(1)
    print(f"{a.batch} answered: {af.name} sent to {b['lead']}")  # O(1)
    return 0  # O(1)


def cmd_tell(a: argparse.Namespace) -> int:
    import fleet_io
    if os.environ.get("SUPERLITE_FLEET_WORKER"):  # only Max's session runs this; never a lead or worker
        return _refuse("sl backlog tell runs only in the main session")  # O(1)
    root = _root()  # O(1)
    sd, p = root / ".superlite", bs.path(root)  # O(1)
    try:  # O(1)
        b = bs.batch(bs.load(p), a.batch)  # O(b)
    except KeyError:  # O(1)
        return _refuse(f"unknown batch {a.batch}")  # O(1)
    if b["state"] == "needs_decision":  # O(1)
        return _refuse(f"{a.batch} waits for an answer: sl backlog answer {a.batch} --file F")  # O(1)
    if b["state"] != "running" or not b.get("lead"):  # O(1)
        return _refuse(f"{a.batch} is {b['state']}; only a running batch has a lead to tell")  # O(1)
    if not a.text.strip() or len(a.text) > 2000 or _ctrl(a.text):  # O(len)
        return _refuse("--text: 1 to 2000 characters, no control characters")  # O(1)
    if fleet_io.main(["send", b["lead"], "--text", TELL.format(text=a.text), "--plan", str(sd)]):  # O(w)
        return _refuse(f"{a.batch} lead {b['lead']} not told (fleet send failed)", 3)  # O(1)
    print(f"{a.batch} told lead {b['lead']}")  # O(1)
    return 0  # O(1)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="backlog_run", epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")  # O(1)
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # O(1)
    sub = ap.add_subparsers(dest="cmd", required=True)  # O(1)
    s = sub.add_parser("start")  # O(1)
    s.add_argument("batch", nargs="*")  # O(1)
    s.add_argument("--cap", type=int, default=None)  # O(1)
    s.add_argument("--model", default=None)  # O(1)
    s.add_argument("--config", default=None)  # O(1)
    s.add_argument("--machine-wait", type=float, default=100)  # O(1)
    s.add_argument("--over-limit", action="store_true")  # O(1)
    s.add_argument("--room-wait", type=float, default=0, help="retry the named batches that only lack a free slot for up to S seconds")  # O(1)
    s.add_argument("--retry", type=int, default=300, help="seconds between --room-wait retries")  # O(1)
    w = sub.add_parser("wait")  # O(1)
    w.add_argument("--timeout", type=int, default=21600)  # O(1)
    w.add_argument("--poll", type=int, default=10)  # O(1)
    w.add_argument("--window", type=int, default=0)  # O(1)
    r = sub.add_parser("run")  # O(1)
    r.add_argument("--timeout", type=int, default=43200)  # O(1)
    r.add_argument("--poll", type=int, default=10)  # O(1)
    r.add_argument("--cap", type=int, default=None)  # O(1)
    r.add_argument("--model", default=None)  # O(1)
    r.add_argument("--config", default=None)  # O(1)
    r.add_argument("--machine-wait", type=float, default=100)  # O(1)
    r.add_argument("--over-limit", action="store_true")  # O(1)
    r.add_argument("--retry", type=int, default=300)  # O(1)
    r.add_argument("--drain", action="store_true", help="start nothing new; report each running lead's end and end with the last one")  # O(1)
    an = sub.add_parser("answer")  # O(1)
    an.add_argument("batch")  # O(1)
    an.add_argument("--file", required=True, help='answers file {"answers": {question: answer}, "by": "user"|"main"|{question: "user"|"main"}}; "by" is required')  # O(1)
    t = sub.add_parser("tell")  # O(1)
    t.add_argument("batch")  # O(1)
    t.add_argument("--text", required=True)  # O(1)
    for sp in dict.fromkeys(sub.choices.values()):  # O(1)
        if "--plan" not in sp._option_string_actions:  # O(1)
            sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")  # O(1)
    a = ap.parse_args(argv)  # O(1)
    return {"start": cmd_start, "wait": cmd_wait, "run": cmd_run, "answer": cmd_answer, "tell": cmd_tell}[a.cmd](a)  # O(1)


if __name__ == "__main__":
    sys.exit(main())
