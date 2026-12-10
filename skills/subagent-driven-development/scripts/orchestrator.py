#!/usr/bin/env python3
"""Who orchestrates: a human (approves the plan before it runs) or an AI (does everything itself).

    orchestrator.py set human|ai [--by NAME] [--ruling TEXT]
    orchestrator.py approve [--by NAME] [--review PATH]
    orchestrator.py status [--plan P]
    orchestrator.py bind [--plan P]
    orchestrator.py end [--plan P] [--outcome shipped|done|parked|stopped|failed|abandoned]
    orchestrator.py takeover [--plan P] [--force]
    orchestrator.py resume [--plan P]   (also releases a task dispatched before the stop with no checkpoint and no changed file, #1697)

State: `.superlite/orchestrator.json` {mode, approved, by, time, session, started}, in the folder `state.resolve` finds: the plan's git toplevel
with --plan (the review plan's with `approve --review` and no --plan), else $SUPERLITE_STATE_DIR, the session's binding, ./.superlite.
`set`, `approve` and `bind` bind the session (CLAUDE_CODE_SESSION_ID) to that folder, so the hooks find the same state
whatever directory the session was launched from. `end` closes a run (files older than the run's start, `run_start`, go into its archive's leftovers/ folder, #1418; the scratch folder moves into the archive when it holds at most SCRATCH_MAX_ENTRIES entries and SCRATCH_MAX_BYTES bytes, else it is removed, #1607; a lead's `set` after `end` brings the newest archive of its worktree and batch back, `reopen`, #1626): it moves the run markers (stable.json, prime.md,
prime-haiku.md, pool.json) and the gate files (orchestrator.json, human-replies.jsonl) into the main checkout's `.superlite/runs/<time>-<label>/` (with a run.json manifest and copies of the plan and its build report) and
releases the session's binding, so the coordinator guard stops. `takeover` binds this session to a run folder another
session owns (`bind --force` plus a one-line message), so `end` and `set` act on it; `end` refuses another live session's folder and names it. `takeover` refuses (exit 2) a run whose owner session still runs (`alive_owner`: its Claude pid answers) unless `--force` (#1047). In human mode `plan_tools lint --stable`, `dispatch`,
`wave0` and `build_prime` refuse to run (exit 4, one line) until `approve` has been recorded; `schedule --insert` and
`prune` stay allowed so the plan can be shown whole with its Gantt. In AI mode nothing is gated. With no file nothing is
gated (existing runs behave as before). `end` also drops the run's idle test trees and orphaned DerivedData (#614). `--ruling` on `set ai` also appends a `Ruling:` line to `.superlite/progress.md`
(for a headless run where no human can answer).
Without --plan, `end` and `set` refuse (exit 2, one line naming both folders) when the cwd is in a linked worktree and the folder found lies outside it, so one worktree never ends or rewrites another worktree's run (#199). Every other command without --plan refuses the same way when the session binding names a folder in another worktree (`state.resolve`, #224); `bind` never resolves and binds the launch folder. A submodule's `.git` file is not a linked worktree (#225).
In human mode `approve` needs `--review PATH` (the plain-language review plan; refused without it, exit 2; a missing file exit 2)
and evidence of a real human reply: `.superlite/human-replies.jsonl` (written only by hooks/record-human-reply: on UserPromptSubmit per human prompt and on PostToolUse per AskUserQuestion answer, one
{"t": epoch ms, "approves": bool, "text": ...} per human prompt while unapproved) must hold a line with approves true whose t is
later than the review file's modification time, else exit 3 with a BLOCKED line. The path and sha256 are recorded. AI mode never
needs `approve`. `status` and `finish` print the review plan path; `status` also says whether an approving reply exists. Library: gate(plan_or_dir, tool) -> message or None,
require(plan_or_dir, tool) -> exit code (prints the message), read_state, summary_line, foreign_worktree (= state.foreign_worktree). Stdlib only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Sequence
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import state  # noqa: E402

FILE = "orchestrator.json"
REPLIES = "human-replies.jsonl"  # written only by hooks/record-human-reply
NO_REPLY = ("BLOCKED: no human approval reply since the review plan was written; show the plan, ask the human to reply approve, "
            "end your turn")
NO_REVIEW = "BLOCKED: write the review plan first, then approve --review <path>"
EXIT_BLOCKED = 4  # exit 3 already means "no Python" for sl
BLOCK = ("BLOCKED: human orchestrator selected, show the plan, ask for approval, then run sl orchestrator approve")
RUN_FILES = ("stable.json", "prime.md", "prime-haiku.md", "pool.json", FILE, REPLIES,  # what `end` archives: markers, gate,
             "progress.md", "incidents.jsonl", "metrics.jsonl", "lint-log.jsonl", "dispatch-log.jsonl", "chain-rulings.json",  # and the run's logs, so
             "test-summary.json", "briefs", "remote")  # the next run starts clean (config, checkpoints and probes stay)
LEFTOVERS = "leftovers"  # the folder inside a run's archive that holds files written before the run started (#1418)
KEEP_BRIEFS = ("lead.md", "lead-build.md", "ref")  # the lead's own briefs and the standing note's copies in ref/ outlive `end` (#791, #1287)
SCRATCH_MAX_ENTRIES = 64  # `end` archives a scratch folder of at most this many entries (files, links and folders), the guard inlines at most as many files (#1607)
SCRATCH_MAX_BYTES = 10 * 1024 * 1024  # and at most this many bytes; a larger one is removed
NO_SESSION = "orchestrator: no session id (CLAUDE_CODE_SESSION_ID); set SUPERLITE_STATE_DIR instead"


def sl_dir(plan_or_dir: str | Path | None = None) -> Path:
    """The `.superlite` folder: the argument itself when it is one, else the plan's git toplevel (see state.resolve)."""
    return state.resolve(plan_or_dir)


def read_state(plan_or_dir: str | Path | None = None) -> dict[str, Any] | None:
    f = sl_dir(plan_or_dir) / FILE
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get("mode") in ("human", "ai") else None


def write_state(plan_or_dir: str | Path | None, state: dict[str, Any]) -> None:
    d = sl_dir(plan_or_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / FILE).write_text(json.dumps(state, indent=1) + chr(10), encoding="utf-8")


def gate(plan_or_dir: str | Path | None = None, tool: str = "") -> str | None:
    """None when the tool may run, else the one-line reason. Only human mode without an approval blocks."""
    st = read_state(plan_or_dir)
    if st and st["mode"] == "human" and not st.get("approved"):
        return BLOCK
    return None


def require(plan_or_dir: str | Path | None = None, tool: str = "") -> int:
    """0 to go on; prints the reason to stderr and returns EXIT_BLOCKED when the gate is shut."""
    msg = gate(plan_or_dir, tool)
    if msg:
        print(msg, file=sys.stderr)
        return EXIT_BLOCKED
    return 0


def read_replies(plan_or_dir: str | Path | None = None) -> list[dict[str, Any]]:
    f = sl_dir(plan_or_dir) / REPLIES
    out = []
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for ln in lines:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if isinstance(e, dict) and isinstance(e.get("t"), (int, float)):
            out.append(e)
    return out


def approving_reply(plan_or_dir: str | Path | None = None, since_ms: float = 0) -> dict[str, Any] | None:
    """The newest human reply with approves true and t later than since_ms, or None."""
    hits = [e for e in read_replies(plan_or_dir) if e.get("approves") is True and e["t"] > since_ms]
    return max(hits, key=lambda e: e["t"]) if hits else None


def reply_note(plan_or_dir: str | Path | None = None, review: str | Path | None = None) -> str:
    since = 0
    if review and Path(review).is_file():
        since = Path(review).stat().st_mtime * 1000
    hit = approving_reply(plan_or_dir, since)
    if hit:
        return f"approving reply at {datetime.fromtimestamp(hit['t'] / 1000).isoformat(timespec='seconds')}"
    return "no qualifying human reply yet" if review else "no approving human reply yet"


def summary_line(plan_or_dir: str | Path | None = None, review: str | Path | None = None) -> str:
    st = read_state(plan_or_dir)
    if not st:
        return "orchestrator: not set (ungated)"
    if st["mode"] == "ai":
        return f"orchestrator: AI (set {st.get('time', '?')} by {st.get('by', '?')})"
    if st.get("approved"):
        review = f", review plan {st['review_path']}" if st.get("review_path") else ""
        return f"orchestrator: human, approved {st.get('approved_time') or st.get('time')} by {st.get('approved_by') or st.get('by')}{review}"
    return f"orchestrator: human, awaiting approval (set {st.get('time', '?')}; {reply_note(plan_or_dir, review)})"


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def lead_batch(sd: Path) -> str | None:
    """The batch id in the first line of briefs/lead.md (`# Lead brief: B222 (topic)` -> "B222"), None without one."""
    try:
        first = (Path(sd) / "briefs" / "lead.md").read_text(encoding="utf-8").splitlines()[0]
    except (OSError, IndexError, UnicodeDecodeError):
        return None
    m = re.match(r"#\s*Lead brief:\s*(\S+)", first)
    batch: str | None = m.group(1) if m and m.group(1) != "plan" else None
    return batch  # a plan lead's heading names a plan, not a batch (#1418)


def lead_brief_hash(sd: Path) -> str | None:
    """sha256 over the name and bytes of briefs/lead.md and briefs/lead-build.md (each that exists, in that order), None when neither exists."""
    h, found = hashlib.sha256(), False
    for name in ("lead.md", "lead-build.md"):
        try:
            data = (Path(sd) / "briefs" / name).read_bytes()
        except OSError:
            continue
        h.update(name.encode() + b"\0" + data + b"\0")
        found = True
    return h.hexdigest() if found else None


def reopen(sd: Path) -> str | None:
    """After `end`, a lead's `set` brings the newest archive of its worktree and batch back into sd (#1626); the report line, else None.
    Nothing changes unless orchestrator.json is absent and the archive's run.json `lead_brief` equals `lead_brief_hash(sd)` (a brief rewritten or added after the end starts fresh)."""
    import run_archive
    sd = Path(sd)
    digest = lead_brief_hash(sd)
    if digest is None or (sd / FILE).exists():
        return None
    dirs = run_archive.run_dirs(sd)
    if not dirs:
        return None
    run = dirs[-1]
    if any((d / run.name).is_symlink() for d in (run_archive.archive_dir(sd), sd / "runs")):  # a linked run folder is never followed
        return None
    if run.parent not in (run_archive.archive_dir(sd).resolve(), (sd / "runs").resolve()):  # a link to a folder elsewhere is never followed
        return None
    info = run_archive.read_manifest(run)
    try:
        same = Path(str(info.get("worktree"))).resolve() == sd.resolve().parent
    except (OSError, ValueError):
        same = False
    if not same or info.get("batch") != lead_batch(sd) or info.get("lead_brief") != digest:
        return None
    skip = (run_archive.MANIFEST, *run_archive.COPIES)
    here = {p.name for p in run.iterdir()}
    files = info.get("files")
    gone = sorted(f for f in files if isinstance(f, str) and f not in here and f not in skip) if isinstance(files, list) else []
    names = run_archive.restore(run, sd)
    if run.exists():  # an entry would not move back
        left = sorted(p.name for p in run.iterdir() if p.name not in skip)
        if left:
            print(f"orchestrator: reopen left {', '.join(left)} in {run}, which no longer counts as a run; move them back by hand", file=sys.stderr)
    line = f"orchestrator: run reopened; {len([n for n in names if n != 'scratch'])} files back from {run}"
    if "scratch" in names:
        line += "; scratch folder restored"
    if gone:
        line += f"; trimmed from the archive: {', '.join(gone)}"
    return line


def run_start(sd: Path) -> float | None:
    """Epoch seconds the run in sd started: orchestrator.json `started` (kept across `set` in one session), else `time`
    (local), else the UTC stamp opening stable.json's run_id, else None. Never raises."""
    for key in ("started", "time"):
        try:
            return datetime.fromisoformat(str(json.loads((Path(sd) / FILE).read_text(encoding="utf-8"))[key])).timestamp()
        except Exception:  # noqa: BLE001
            pass
    try:
        rid = str(json.loads((Path(sd) / "stable.json").read_text(encoding="utf-8"))["run_id"])
        return datetime.strptime(rid[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()
    except Exception:  # noqa: BLE001
        return None


def run_tags(sd: Path, session: str | None = None) -> dict[str, Any]:  # mode, orchestrator and fleet of a run folder; a failing source gives None
    """The three tags run_start and run_end carry: mode (backlog for a lead folder, else the session's mode word, else
    backlog under a fleet lead), orchestrator (ai | human) and fleet (bool)."""
    out = {"mode": None, "orchestrator": None, "fleet": None}
    try:
        import telemetry
        out["mode"] = "backlog" if lead_batch(sd) else (telemetry.session_mode(session) or ("backlog" if os.environ.get("SUPERLITE_FLEET_ROLE") == "lead" else None))
    except Exception:  # noqa: BLE001
        pass
    try:
        st = read_state(sd)
        out["orchestrator"] = st["mode"] if st else None
    except Exception:  # noqa: BLE001
        pass
    try:
        import fleet_state
        out["fleet"] = fleet_state.is_on(sd)
    except Exception:  # noqa: BLE001
        pass
    return out


def _branch(checkout: Path) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(checkout), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True)
    except OSError:
        return None
    return r.stdout.strip() or None if r.returncode == 0 else None


OUTCOMES = ("shipped", "done", "parked", "stopped", "failed", "abandoned")


def _run_end_fields(sd: Path, plan_path: Path | None, batch: str | None, outcome: str | None) -> dict[str, Any]:  # the run_end numbers, read before any file moves; a missing source gives None
    f = {"outcome": outcome or ("stopped" if (sd / "stopped.md").is_file() else "done"), "run": None}
    for k in ("wall_s", "cost_usd", "tasks", "first_time_pass", "fix_rounds", "final_verdict", "agents", "tests_passed",
              "tests_failed", "ci_red", "questions", "projected_min", "critical_path_min"):
        f[k] = None
    try:
        import telemetry
        f["run"] = telemetry.run_id(sd)
    except Exception:  # noqa: BLE001 telemetry never changes `end`
        pass
    try:
        import report
        c = report.collect(plan_path, sd)
        h, q = c["headline"], c.get("quality") or {}
        wall = h["wall_min"]["actual"]
        f["wall_s"] = round(wall * 60, 1) if wall is not None else None
        f["agents"] = h["agents"]["actual"]
        f["cost_usd"] = c["cost_split"]["total_usd"] if f["agents"] else None
        f["tasks"] = len(c["tasks"])
        f["first_time_pass"] = q.get("first_time_pass")
        f["projected_min"] = h["wall_min"]["projected"]
        f["critical_path_min"] = c["critical_path"]["projected_min"]
        tests = q.get("tests")
        if isinstance(tests, dict):
            f["tests_passed"], f["tests_failed"] = tests.get("passed"), tests.get("failed")
    except Exception:  # noqa: BLE001
        pass
    try:
        import backlog_state
        import batch_grade
        bd = {}
        if batch:
            try:
                bd = backlog_state.batch(backlog_state.load(backlog_state.path(backlog_state.main_root(sd.parent))), batch)
            except (KeyError, RuntimeError):
                bd = {}
        g = batch_grade.grade(batch_grade.quality(sd), bd)
        f["fix_rounds"], f["ci_red"], f["questions"] = g["fixer_rounds"], g["ci_red"], g["questions"]
        f["final_verdict"] = g["final_verdicts"][-1] if g["final_verdicts"] else None
    except Exception:  # noqa: BLE001
        pass
    try:
        run_session = json.loads((sd / "stable.json").read_text(encoding="utf-8")).get("run_session")
    except (OSError, ValueError, AttributeError):
        run_session = None
    f.update(run_tags(sd, run_session if isinstance(run_session, str) else None))
    return f


def end(sd: Path, plan: str | None = None, outcome: str | None = None) -> str:
    """Archive the run's markers, gate files and logs (those written before the run started go to its leftovers/ folder, #1418) into the main checkout's `.superlite/runs/<time>-<label>/`
    (sd/runs outside git) with a run.json manifest and copies of the plan and its build report; release the session; one line."""
    import report
    import run_archive
    plan_path = plan_file(sd, plan)  # resolved before stable.json moves
    checkout = Path(sd).resolve().parent
    branch = _branch(checkout)  # run.json and the end line; the kept lines take run_archive.branch_of(sd)
    try:  # final-review-check reads the kept verdicts after the logs move (#1559)
        run_archive.keep_final_reviews(sd, run_archive.branch_of(sd))  # a private state folder takes the launch checkout's branch
    except Exception:  # end never fails on it
        pass
    present = [f for f in RUN_FILES if f != "briefs" and (sd / f).exists()]
    kept = sorted(p.name for p in (sd / "briefs").iterdir() if p.name not in KEEP_BRIEFS) if (sd / "briefs").is_dir() else []  # briefs, one by one
    present += sorted({p.name for pat in ("test-summary-*.json", "test-summary-*.log", "test-summary.latest")  # per-run summaries
                       for p in sd.glob(pat)})
    batch = lead_batch(sd)
    start = run_start(sd)
    old_files, old_briefs, dest = [], [], None  # written before the run started: moved aside under leftovers/ (#1418)
    if start is not None and (present or kept):
        def older(p: Path) -> bool:
            try:
                return p.lstat().st_mtime < start - 2
            except OSError:
                return False
        old_files = [f for f in present if f != FILE and older(sd / f)]
        old_briefs = [f for f in kept if older(sd / "briefs" / f)]
        present = [f for f in present if f not in old_files]
        kept = [f for f in kept if f not in old_briefs]
    if old_files or old_briefs or present or kept:  # something to end
        import run_archive as _ra
        dest = _ra.new_run(sd, batch or Path(sd).resolve().parent.name)
        lo = dest / LEFTOVERS
        for f in old_files:
            lo.mkdir(exist_ok=True)
            shutil.move(str(sd / f), str(lo / f))
        for f in old_briefs:
            (lo / "briefs").mkdir(parents=True, exist_ok=True)
            shutil.move(str(sd / "briefs" / f), str(lo / "briefs" / f))
    leftovers = sorted(old_files + [f"briefs/{f}" for f in old_briefs])
    tel = _run_end_fields(sd, plan_path, batch, outcome)  # before stable.json and the logs move; leftovers already left sd
    state.unbind(sd)
    (sd / "inline-flow.json").unlink(missing_ok=True)  # the inline-flow marker ends with the run (#148)
    (sd / "worktree.json").unlink(missing_ok=True)  # so does the worktree link (#1573)
    scratch = sd / "scratch"  # the coordinator's scratch folder: archived with the run under a cap, else removed (#690, #1607)
    existed = scratch.is_symlink() or scratch.exists()
    keep, cap_note = False, ""
    if dest is not None and scratch.is_dir() and not scratch.is_symlink():
        n_files, n_bytes = 0, 0  # every entry below scratch counts, a link with its lstat size
        for root, dirs, names in os.walk(scratch):  # no links followed
            n_files += len(names) + len(dirs)
            for x in names + [d for d in dirs if (Path(root) / d).is_symlink()]:
                try:
                    n_bytes += os.lstat(os.path.join(root, x)).st_size
                except OSError:  # a vanished file adds nothing
                    pass
        keep = n_files <= SCRATCH_MAX_ENTRIES and n_bytes <= SCRATCH_MAX_BYTES
        if not keep:
            cap_note = f" ({n_files} entries, {n_bytes / 1048576:.1f} MB: over the archive cap of {SCRATCH_MAX_ENTRIES} entries and {SCRATCH_MAX_BYTES // 1048576} MB)"
    if not keep and (scratch.is_symlink() or scratch.is_file()):  # a link is removed, never followed
        scratch.unlink()
    elif not keep and scratch.is_dir():
        shutil.rmtree(scratch, ignore_errors=True)  # a locked file must not stop the archive below
    tail = f"; scratch folder removed{cap_note}" if existed and not keep and not (scratch.is_symlink() or scratch.exists()) else ""
    if dest is None:
        return f"orchestrator: nothing to end in {sd}{tail}"
    for f in present:
        shutil.move(str(sd / f), str(dest / f))  # copes with another volume
    if kept:
        (dest / "briefs").mkdir()
        for f in kept:
            shutil.move(str(sd / "briefs" / f), str(dest / "briefs" / f))
    moved = len(present) + bool(kept)  # copies are not counted
    if keep:  # the scratch folder moves into the archive before run.json lists it (#1607)
        try:
            shutil.move(str(scratch), str(dest / "scratch"))
            tail = "; scratch folder archived"
        except OSError:  # no partial copy stays in the archive, run.json never lists one
            shutil.rmtree(dest / "scratch", ignore_errors=True)
            shutil.rmtree(scratch, ignore_errors=True)
            tail = "; scratch folder removed" if not scratch.exists() else ""
    if plan_path and plan_path.is_file():  # the plan and its build report outlive the worktree
        shutil.copy2(plan_path, dest / "plan.md")
        for src, name in zip(report.stored_paths(plan_path), ("build-report.md", "build-report.json")):
            if src.is_file():
                shutil.copy2(src, dest / name)
    info = {"id": dest.name, "run_id": tel["run"], "batch": batch, "branch": branch, "worktree": str(checkout),
            "plan": str(plan_path.resolve()) if plan_path else None, "ended": now(), "lead_brief": lead_brief_hash(sd),
            "started": datetime.fromtimestamp(start).isoformat(timespec="seconds") if start is not None else None, "leftovers": leftovers,
            "mode": tel.get("mode"), "orchestrator": tel.get("orchestrator"), "fleet": tel.get("fleet")}
    run_archive.write_manifest(dest, info)
    run_archive.write_manifest(dest, {**info, "files": sorted(p.name for p in dest.iterdir())})  # run.json lists itself
    trimmed = run_archive.prune(dest.parent)
    more = f"; {trimmed} older runs trimmed" if trimmed else ""
    aside = ""
    if leftovers:
        aside = f"; {len(leftovers)} older files moved to {dest / LEFTOVERS} (written before the run started {info['started']})"
    try:  # a lead's run end waits for its batch (#933)
        import telemetry
        if batch:
            telemetry.defer_run_end(telemetry.batch_key(checkout, batch), tel)
        else:
            telemetry.emit("run_end", sd=sd, cwd=str(checkout), **tel)
    except BaseException:  # fail open  # noqa: BLE001
        pass
    parts = ([f"branch {branch}"] if branch else []) + ([f"plan {plan_path.resolve()}"] if plan_path else [])
    who = f"; run {Path(sd).resolve()}" + (f" ({', '.join(parts)})" if parts else "")
    return f"orchestrator: run ended; {moved} files moved to {dest}{who}{aside}{tail}{more}"


foreign_worktree = state.foreign_worktree  # the #199 check and state.resolve share one test (#224)

def plan_file(sd: Path, given: str | None = None) -> Path | None:
    """The plan of the run in sd: --plan when it is a file, else stable.json, pool.json, sd/plan.md (the first that exists)."""
    if given and Path(given).is_file():
        return Path(given)
    import plan_tools
    return plan_tools.run_plan(sd)


def changed_since(root: Path, ref: str, files: list[str]) -> list[str]:
    """The files (regular files, or deleted ones) whose working-tree blob differs from ref's, sorted."""
    if not files:
        return []
    want = set(files)
    run = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "-z", ref, "--", *files], capture_output=True, text=True)
    if run.returncode:  # ref no longer exists (rebased, pruned): compare with HEAD
        run = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "-z", "HEAD", "--", *files], capture_output=True, text=True)
    out = run.stdout
    old = {}
    for ent in out.split("\0"):
        head, _, path = ent.partition("\t")
        if path in want:
            old[path] = head.split()[2]
    live = sorted(f for f in want if (root / f).is_file())
    now_ = {}
    if live:
        hashed = subprocess.run(["git", "-C", str(root), "hash-object", "--", *live],
                                capture_output=True, text=True).stdout.split()
        now_ = dict(zip(live, hashed))
    return sorted(f for f in want if now_.get(f) != old.get(f) and (f in now_ or f in old))


def test_run_line(sd: Path) -> str:
    """One line about the last test run recorded in sd/test-summary.json."""
    f = sd / "test-summary.json"
    if not f.is_file():
        return f"last test run: none in {sd}"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        at = datetime.fromtimestamp(f.stat().st_mtime).strftime("%H:%M:%S")
        line = f"last test run: {d['mode']}, {d['passed']} passed, {d['failed']} failed, ended {at}"
        return line + (f", error: {d['error']}" if d.get("error") else "")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return f"last test run: unreadable {f}"


def compare_ref(root: Path, ref: str) -> str:
    """ref when it still names a commit, else HEAD's full sha."""
    ok = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], capture_output=True, text=True)
    if ref and ok.returncode == 0:
        return ref
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


def task_test_run(sd: Path, files: list[str]) -> dict[str, Any] | None:
    """The newest test summary (by mtime) in sd whose files map names one of files: mode, passed, failed in those files, ended."""
    want = {f.replace("\\", "/").removeprefix("./") for f in files}
    best = None
    for p in [*sd.glob("test-summary.json"), *sd.glob("test-summary-*.json")]:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            mt = p.stat().st_mtime
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict) or not isinstance(d.get("files"), dict):
            continue
        hit = [v for k, v in d["files"].items() if isinstance(k, str) and k.replace("\\", "/").removeprefix("./") in want]
        if not hit:
            continue
        if not all(isinstance(v, (list, tuple)) and len(v) == 2 and all(type(n) is int for n in v) for v in hit):
            continue
        if best is None or mt > best["ended"]:
            best = {"mode": d.get("mode", "?"), "passed": sum(v[0] for v in hit), "failed": sum(v[1] for v in hit), "ended": mt}
    return best


def task_test_line(tid: str, run: dict[str, Any] | None, changed: list[str], root: Path) -> str:
    """One line: the last test run that named the task's files, and which changed files were edited after it."""
    if run is None:
        return f"{tid} last test run: none covers its files"
    at = datetime.fromtimestamp(run["ended"]).strftime("%H:%M:%S")
    late = [f for f in changed if (root / f).is_file() and (root / f).stat().st_mtime > run["ended"]]
    tail = f"; edited after it: {', '.join(late)}" if late else "; nothing edited after it"
    return f"{tid} last test run: {run['mode']}, {run['passed']} passed, {run['failed']} failed in its files, ended {at}{tail}"


def resume_lines(sd: Path, plan: Path) -> list[str]:
    return resume_report(sd, plan)[0]


def chain_entries(root: Path, plan: Path) -> list[dict[str, Any]]:  # the checkpoint chain entries of this plan, oldest first; [] without a readable chain
    import autocommit  # lazy: orchestrator is imported by every gated tool
    try:
        ck = json.loads((root / ".superlite" / "checkpoints.json").read_text(encoding="utf-8"))
        if ck.get("plan") == autocommit.plan_key(str(plan)) and ck.get("entries"):
            return [e for e in ck["entries"] if isinstance(e, dict)]
    except (OSError, ValueError, AttributeError):
        pass
    return []


def touched_since(root: Path, ref: str, specs: list[str]) -> bool:  # a path under these pathspecs differs from HEAD (index, worktree, untracked, mode) or from ref, or git cannot tell
    if not specs:  # an empty pathspec list would name the whole tree
        return False
    status = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=all", "--", *specs], capture_output=True, text=True)
    if status.returncode or status.stdout.strip():
        return True
    return subprocess.run(["git", "-C", str(root), "diff", "--quiet", compare_ref(root, ref), "--", *specs], capture_output=True).returncode != 0


def resume_report(sd: Path, plan: Path) -> tuple[list[str], list[str]]:  # (report lines, ids with no checkpoint and no changed file)
    """Per plan task, what a dead coordinator left behind: checkpoint, edits after it, uncommitted Owns files."""
    import plan_tools
    root = state.git_root(sd)
    tasks = plan_tools.Plan.load(str(plan)).tasks
    assert root is not None  # resume() returns early outside a git checkout
    entries = chain_entries(root, plan)
    shas, efiles = {}, {}
    for e in entries:
        shas[e.get("task")] = e.get("sha", "")  # newest entry wins
        efiles.setdefault(e.get("task"), []).extend(e.get("files") or [])
    try:
        ledger = (sd / "progress.md").read_text(encoding="utf-8").splitlines()
    except OSError:
        ledger = []
    for ln in ledger:
        m = re.match(r"\s*[-*+]?\s*commit\s+([A-Z]{1,3}\d+[A-Za-z]?)\s+([0-9a-f]{7,40})", ln)
        if m:
            shas.setdefault(m.group(1), m.group(2))
    if entries:
        ref = entries[-1].get("sha", "")
        head = (f"resume: plan {plan}; checkpointed tasks compared with their own checkpoint, "
                f"the others with the chain head {ref[:7]} ({entries[-1].get('task')})")
    else:
        ref = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        if shas:
            head = (f"resume: plan {plan}; no checkpoint chain; checkpointed tasks compared with their own checkpoint, "
                    f"the others with HEAD {ref[:7]}")
        else:
            head = f"resume: plan {plan}; no checkpoints; files compared with HEAD {ref[:7]}"
    lines: list[str] = [head]
    clean: list[str] = []
    none: list[str] = []
    for t in tasks:
        files = list(dict.fromkeys([*t.owns, *efiles.get(t.id, [])]))
        full = shas.get(t.id, "")
        tref = compare_ref(root, full) if full else ref
        ch = changed_since(root, tref, files)
        sha = full[:7]
        if sha and ch:
            gone = f" (gone; compared with HEAD {tref[:7]})" if tref != full else ""
            lines.append(f"{t.id} checkpointed {sha}{gone}: edited after the checkpoint: {', '.join(ch)}; keep: sl commit_task {t.id} --plan {plan}; "
                         f"drop: git restore --source {tref[:7]} -- {' '.join(ch)}")
        elif sha:
            clean.append(t.id)
        elif ch:
            lines.append(f"{t.id} not checkpointed: uncommitted Owns files: {', '.join(ch)}; run its tests, then sl commit_task {t.id} --plan {plan}")
        else:
            none.append(t.id)
        if ch:
            lines.append(task_test_line(t.id, task_test_run(sd, files), ch, root))
    if clean:
        lines.append("checkpointed, nothing edited after: " + " ".join(clean))
    if none:
        lines.append("no changes: " + " ".join(none))
    lines.append(test_run_line(sd))
    return lines, none


def live_fleet_tasks(sd: Path) -> set[str] | None:  # tasks a not-stopped fleet worker holds (fleet.json read as JSON); no fleet.json is no worker, None when it is unreadable or invalid
    out: set[str] = set()
    try:
        workers = json.loads((sd / "fleet.json").read_text(encoding="utf-8")).get("workers") or {}
        for w in workers.values():
            if w.get("state") != "stopped":
                out.update(x.strip() for x in str(w.get("task") or "").split(",") if x.strip())
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError):
        return None
    return out


def release_stale(sd: Path, ids: list[str], plan: Path) -> list[str]:  # release each id that is provably idle: ledger shows dispatched, no pool agent or live fleet worker holds it, plan is the run's, local task, Owns and Also-touches unchanged (#1697); returns them, writes nothing when none
    import jsonfile  # lazy
    import plan_tools
    try:
        mine = json.loads((sd / "stable.json").read_text(encoding="utf-8")).get("plan")
    except (OSError, ValueError, AttributeError):
        mine = None
    if not isinstance(mine, str) or not mine:
        return []
    held = plan_tools.ledger_dispatched(sd) - plan_tools.pool_tasks(sd)
    out = [i for i in ids if i in held]
    if not out:
        return []
    fleet = live_fleet_tasks(sd)
    if fleet is None:
        print("resume: nothing released: fleet.json unreadable")
        return []
    out = [i for i in out if i not in fleet]
    if not out:
        return []
    run_plan = next((c for c in (Path(mine), sd.parent / mine) if c.is_file()), Path(mine))
    if run_plan.resolve() != Path(plan).resolve():
        print(f"resume: nothing released: {plan} is not the run's plan {mine}")
        return []
    root = state.git_root(sd)
    by_id = {t.id: t for t in plan_tools.Plan.load(str(plan)).tasks}
    chain = chain_entries(root, plan) if root is not None else []
    ref = chain[-1].get("sha", "") if chain else "HEAD"  # the ref the report compares an uncheckpointed task with
    keep = []
    for i in out:
        t = by_id.get(i)
        if t is None or t.repo or (root is not None and touched_since(root, ref, [*t.owns, *t.also_touches])):
            continue
        keep.append(i)
    if not keep:
        return []
    before = jsonfile.read_object(sd / "sent.json")  # to restore when the ledger write fails
    if not plan_tools.drop_sent(sd, keep):
        print(f"resume: not released {' '.join(keep)}: its sent record could not be dropped")
        return []
    try:
        with open(sd / "progress.md", "a", encoding="utf-8") as f:
            f.write(f"- resume: released {' '.join(keep)} (dispatched, no checkpoint, no changes) at {datetime.now().strftime('%H:%M:%S')}\n")
    except OSError:
        plan_tools.restore_sent(sd, before)
        print(f"resume: not released {' '.join(keep)}: the ledger could not be written")
        return []
    return keep


SECOND_LEAD = "a second session never takes over a live run (a batch lead ends here with Status: BLOCKED second lead); "


def alive_owner(sd: Path) -> tuple[str, int] | None:  # (session, pid) of the other session that owns sd, is bound to it and whose Claude process answers, else None (#1047)
    """Unknown is never alive: no pid recorded, Windows, an unusable pid or any probe error give None."""
    other = state.live_owner(sd)
    if not other or os.name == "nt":
        return None
    try:
        lines = state._binding(other).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    pid_text = lines[1].strip() if len(lines) > 1 else ""
    if not pid_text.isascii() or not pid_text.isdigit() or int(pid_text) <= 0:
        return None
    pid = int(pid_text)
    mine = os.environ.get("CLAUDE_PID", "")
    if mine.isascii() and mine.isdigit() and int(mine) == pid:  # a /clear handoff in the same Claude process
        return None
    try:
        os.kill(pid, 0)
    except PermissionError:  # the process exists
        return other, pid
    except (OSError, ValueError, OverflowError):
        return None
    return other, pid


def not_pruned_line(sd: Path, other: str) -> str:  # the pool prune refusal line for owner `other` (#1047)
    live = alive_owner(sd)
    if live and live[0] == other:
        return f"pool: not pruned: {sd} belongs to session {other}, still running (pid {live[1]}); prune in that session, or once it has ended: sl orchestrator takeover --plan {sd}"
    return f"pool: not pruned: {sd} belongs to session {other}; take the run over first: sl orchestrator takeover --plan {sd}"


def resume(sd: Path, given: str | None) -> int:  # the `resume` command
    """Prune dead pool entries (unless another live session owns sd), then print the per-task report; exit 2 without a plan."""
    other = state.live_owner(sd)
    pruned = False  # release only after a clean prune
    if other:
        print(not_pruned_line(sd, other))
    else:
        import pool  # lazy
        try:
            got = pool.prune_file(str(sd / "pool.json"))
            print(chr(10).join(got))
            pruned = not any("not pruned" in ln for ln in got)
        except SystemExit as e:  # a corrupt pool.json must not stop the report
            print(f"pool: not pruned: {e}")
        except Exception as e:  # noqa: BLE001 any prune failure is one line
            print(f"pool: not pruned: {type(e).__name__}: {e}")
    plan = plan_file(sd, given)
    if plan is None:
        print(f"resume: no plan found for {sd}; pass --plan <plan.md>")
        return 2
    if state.git_root(sd) is None:
        print(f"resume: {sd} is in no git checkout")
        return 2
    try:
        import plan_tools
        plan_tools.Plan.load(str(plan))
    except Exception as err:  # noqa: BLE001 any load failure is one line
        print(f"resume: plan {plan} unreadable: {err}")
        return 2
    lines, none = resume_report(sd, plan)
    print(chr(10).join(lines))
    freed = release_stale(sd, none, plan) if pruned else []  # a live owner's or an unpruned run is never touched
    if freed:
        print(f"resume: released {' '.join(freed)}: dispatched before the stop, no checkpoint, no changes; a plan edit of them is no longer FROZEN")
    return 0


def drop_trees(sd: str | Path) -> None:  # best effort: drop the run's idle test trees and orphaned DerivedData, one stderr line (#614)
    try:
        if Path(sd).name != ".superlite":
            return
        import trees
        dropped = trees.clean_idle(Path(sd).parent)
        n, freed = trees.sweep_derived_data()
        if dropped or n:
            print(f"orchestrator: removed {len(dropped)} test tree(s) and {n} orphaned DerivedData folder(s), {freed / 1024 ** 3:.1f} GB", file=sys.stderr)
    except Exception:  # cleanup never changes the exit code or stdout
        pass


def _anchor(value: str | None) -> str | None:
    """A relative path valid at the checkout's top but not at the cwd becomes absolute; other values stay (#1006)."""
    if not value or os.path.isabs(value):
        return value
    import plan_tools  # lazy: every gated tool imports orchestrator
    return plan_tools.anchor_plan(value)


def unanchored(value: str | None) -> Path | None:
    """The checkout top when a relative value names nothing at the cwd or the top from a subfolder; else None (#1006)."""
    if not value or os.path.isabs(value) or Path(value).exists() or Path(os.path.normpath(value)).name == ".superlite":
        return None
    cwd = state._abs(".")
    top = state.git_root(cwd)
    return top if top is not None and Path(top) != Path(cwd) else None


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10))[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("set")
    s.add_argument("mode", choices=["human", "ai"])
    s.add_argument("--by", default="user")
    s.add_argument("--ruling", help="with ai: also record a Ruling: line in .superlite/progress.md")
    a_ = sub.add_parser("approve")
    a_.add_argument("--by", default="human")
    a_.add_argument("--review", help="the approved review plan (docs/plans/<date>-<topic>.review.md): path and sha256 are recorded")
    st = sub.add_parser("status")
    st.add_argument("--review", help="review plan path: status says whether a reply newer than it approves")
    b_ = sub.add_parser("bind")
    e_ = sub.add_parser("end")
    e_.add_argument("--outcome", choices=OUTCOMES, help="the run's outcome for the telemetry line (default: stopped when stopped.md exists, else done)")
    t_ = sub.add_parser("takeover")
    r_ = sub.add_parser("resume")
    for p in (s, a_, st, b_, e_, t_, r_):
        p.add_argument("--plan", help="plan path (locates .superlite at its git toplevel; from a subfolder a relative path is also tried at the checkout top); default: the session's binding, else ./.superlite")
    b_.add_argument("--force", action="store_true", help="take over a folder another live session owns")
    t_.add_argument("--force", action="store_true", help="take over a run whose owner session still runs")
    a = ap.parse_args(argv)
    refusal = state.run_entry_refusal() if a.cmd == "set" else None  # a T3 child or unknown thread starts no run
    if refusal:  # before state.bind: nothing is written
        print(refusal, file=sys.stderr)
        return 2
    a.plan = _anchor(a.plan)
    if getattr(a, "review", None):
        a.review = _anchor(a.review)
    review = getattr(a, "review", None)
    word = {"set": "set", "bind": "bound", "approve": "approved"}.get(a.cmd)
    top = unanchored(a.plan) if word and a.plan else None
    if top:
        print(f"orchestrator: plan not found: {a.plan} (neither at the cwd nor at {top}); not {word}", file=sys.stderr)
        return 2
    top = unanchored(review) if a.cmd == "approve" and review and not a.plan else None
    if top:
        print(f"orchestrator: review plan not found: {review} (neither at the cwd nor at {top}); not approved", file=sys.stderr)
        return 2
    if a.cmd == "bind" and not a.plan:  # bind without a plan targets the launch directory, never resolves
        sd = state.launch_dir() / ".superlite"
    elif a.cmd in ("end", "set", "takeover") and not a.plan:  # the #199 check below words the refusal
        sd = state.resolve(None, strict=False)
    elif a.cmd == "approve" and review and not a.plan:
        sd = state.plan_dir(review)
    else:  # a writer or reader following a foreign binding exits 2 inside resolve (#224)
        sd = sl_dir(a.plan)
    if a.cmd == "resume":
        return resume(sd, a.plan)
    if a.cmd in ("end", "set", "takeover") and not a.plan:  # without --plan never act on another worktree's run (#199)
        top = foreign_worktree(sd)
        if top:
            how = "SUPERLITE_STATE_DIR" if state.state_env() else "session binding"
            print(f"orchestrator: cwd is in worktree {top}, but the run folder found is {state._abs(sd)} ({how}); "
                  f"{ {'end': 'not ended', 'set': 'not set'}.get(a.cmd, 'not taken over') }; pass --plan {top / '.superlite'} for this worktree's run, "
                  f"or --plan {state._abs(sd)}", file=sys.stderr)
            return 2
    if a.cmd == "takeover":
        if a.plan and not Path(a.plan).exists():
            print(f"orchestrator: plan not found: {a.plan}", file=sys.stderr)
            return 2
        if not sd.is_dir():
            print(f"orchestrator: no run folder {sd}; nothing to take over", file=sys.stderr)
            return 2
        old = state.owner(sd)
        live = alive_owner(sd)
        if live and not a.force:
            print(f"orchestrator: {state._abs(sd)} belongs to session {live[0]}, still running (pid {live[1]}); not taken over: {SECOND_LEAD}"
                  f"once that session has ended rerun this, or take it over anyway: sl orchestrator takeover --force --plan {state._abs(sd)}", file=sys.stderr)
            return 2
        import fleet_state  # noqa: F401 | registers the fleet's bind hook: the fleet follows the session
        if not state.bind(sd, force=True):
            print(NO_SESSION, file=sys.stderr)
            return 2
        if old and old != state.session_id():
            print(f"orchestrator: run {state._abs(sd)} taken over from session {old}; this session owns it now"
                  + (f"; session {live[0]} is still running (pid {live[1]})" if live else ""))
        else:
            print(f"orchestrator: session bound to {state._abs(sd)}; no other session owned it")
        return 0
    if a.cmd == "end":
        if a.plan and not Path(a.plan).exists():  # a removed worktree's path would walk up to another checkout
            print(f"orchestrator: plan not found: {a.plan}; end before removing the worktree", file=sys.stderr)
            return 2
        other = state.live_owner(sd)
        live = alive_owner(sd)
        if live:
            print(f"orchestrator: {sd} belongs to session {live[0]}, still running (pid {live[1]}); not ended; end the run in that session, or once it has ended: sl orchestrator takeover --plan {sd}", file=sys.stderr)
            return 2
        if other:
            print(f"orchestrator: {sd} belongs to session {other}; not ended; take the run over first: sl orchestrator takeover --plan {sd}", file=sys.stderr)
            return 2
        print(end(sd, a.plan, a.outcome))
        drop_trees(sd)  # the run's trees end with it (#614)
        return 0
    if a.cmd in ("bind", "set", "approve"):  # bind first: it refuses another session's folder and brings a pending gate
        import fleet_state  # noqa: F401 | registers the fleet's bind hook: the fleet follows the session
        try:
            bound = state.bind(sd, force=getattr(a, "force", False))
        except state.Owned:
            other = state.live_owner(sd) or state.owner(sd)
            live = alive_owner(sd)
            if live:
                print(f"orchestrator: {state._abs(sd)} belongs to session {live[0]}, still running (pid {live[1]}); not {word}: {SECOND_LEAD}pass --plan with your own worktree's plan, "
                      f"or once that session has ended: sl orchestrator takeover --plan {state._abs(sd)}", file=sys.stderr)
                return 2
            print(f"orchestrator: {state._abs(sd)} belongs to session {other}; pass --plan with your own worktree's plan, "
                  f"or take the run over: sl orchestrator takeover --plan {state._abs(sd)}", file=sys.stderr)
            return 2
        if a.cmd == "bind":
            if not bound:
                print(NO_SESSION, file=sys.stderr)
                return 2
            print(f"orchestrator: session bound to {state._abs(sd)}")
            return 0
    if a.cmd == "set":
        reopened = None
        try:  # a lead's run that `end` archived comes back before the previous state is read (#1626)
            reopened = reopen(sd)
        except OSError as e:
            print(f"orchestrator: reopen failed: {e}", file=sys.stderr)
        if reopened:
            print(reopened)
        sid = state.session_id()
        prev = read_state(sd) or {}
        running = (sd / "stable.json").exists() or (sd / "pool.json").exists()  # a run in progress
        first = prev.get("started") or prev.get("time")  # a run written before `started` existed has only `time`
        keep = bool(first and (reopened or running or sid and prev.get("session") == sid))  # a later set of the same session or mid-run (takeover, no session id) keeps the run's first start
        write_state(sd, {"mode": a.mode, "approved": a.mode == "ai", "by": a.by, "time": now(), "session": sid,
                         "started": first if keep else now()})
        if a.mode == "ai" and a.ruling:
            f = sd / "progress.md"
            with f.open("a", encoding="utf-8") as fh:
                fh.write(f"Ruling: {a.ruling}" + chr(10))
        try:
            import telemetry
            telemetry.emit("orchestrator", sd=sd, mode=a.mode, by=a.by)
        except BaseException:  # fail open  # noqa: BLE001
            pass
        print(summary_line(sd))
        return 0
    cur = read_state(sd)
    if a.cmd == "approve":
        if not cur or cur["mode"] != "human":
            print("orchestrator: approve applies to human mode only; run: sl orchestrator set human", file=sys.stderr)
            return 2
        if not a.review:  # a human orchestrator approves a written review plan, never a bare yes
            print(NO_REVIEW, file=sys.stderr)
            return 2
        if a.review:
            rp = Path(a.review)
            if not rp.is_file():
                print(f"orchestrator: review plan not found: {a.review}", file=sys.stderr)
                return 2
            if not approving_reply(sd, rp.stat().st_mtime * 1000):  # a real human reply, written by the hook, after the plan
                print(NO_REPLY, file=sys.stderr)
                return 3
            cur.update(review_path=a.review.replace(chr(92), "/"), review_sha256=hashlib.sha256(rp.read_bytes()).hexdigest())
        cur.update(approved=True, approved_by=a.by, approved_time=now())
        write_state(sd, cur)
    print(summary_line(sd, review))
    return 0


if __name__ == "__main__":
    sys.exit(main())
