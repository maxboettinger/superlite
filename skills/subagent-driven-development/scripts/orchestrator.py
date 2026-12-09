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
# Complexity notation:
#   everything here is O(1) file work
from __future__ import annotations  # O(1)

import argparse  # O(1)
import hashlib  # O(1)
import json  # O(1)
import os  # O(1)
import re  # O(1)
import shutil  # O(1)
import subprocess  # O(1)
import sys  # O(1)
from datetime import datetime, timezone  # O(1)
from pathlib import Path  # O(1)
from collections.abc import Sequence  # O(1)
from typing import Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import state  # noqa: E402 | O(1)

FILE = "orchestrator.json"  # O(1)
REPLIES = "human-replies.jsonl"  # written only by hooks/record-human-reply | O(1)
NO_REPLY = ("BLOCKED: no human approval reply since the review plan was written; show the plan, ask the human to reply approve, "
            "end your turn")  # O(1)
NO_REVIEW = "BLOCKED: write the review plan first, then approve --review <path>"  # O(1)
EXIT_BLOCKED = 4  # exit 3 already means "no Python" for sl | O(1)
BLOCK = ("BLOCKED: human orchestrator selected, show the plan, ask for approval, then run sl orchestrator approve")  # O(1)
RUN_FILES = ("stable.json", "prime.md", "prime-haiku.md", "pool.json", FILE, REPLIES,  # what `end` archives: markers, gate, | O(1)
             "progress.md", "incidents.jsonl", "metrics.jsonl", "lint-log.jsonl", "dispatch-log.jsonl", "chain-rulings.json",  # and the run's logs, so
             "test-summary.json", "briefs", "remote")  # the next run starts clean (config, checkpoints and probes stay)
LEFTOVERS = "leftovers"  # the folder inside a run's archive that holds files written before the run started (#1418) | O(1)
KEEP_BRIEFS = ("lead.md", "lead-build.md", "ref")  # the lead's own briefs and the standing note's copies in ref/ outlive `end` (#791, #1287) | O(1)
SCRATCH_MAX_ENTRIES = 64  # `end` archives a scratch folder of at most this many entries (files, links and folders), the guard inlines at most as many files (#1607) | O(1)
SCRATCH_MAX_BYTES = 10 * 1024 * 1024  # and at most this many bytes; a larger one is removed | O(1)
NO_SESSION = "orchestrator: no session id (CLAUDE_CODE_SESSION_ID); set SUPERLITE_STATE_DIR instead"  # O(1)


def sl_dir(plan_or_dir: str | Path | None = None) -> Path:  # O(d)
    """The `.superlite` folder: the argument itself when it is one, else the plan's git toplevel (see state.resolve)."""
    return state.resolve(plan_or_dir)  # O(d)


def read_state(plan_or_dir: str | Path | None = None) -> dict[str, Any] | None:  # O(file)
    f = sl_dir(plan_or_dir) / FILE  # O(1)
    try:  # O(1)
        d = json.loads(f.read_text(encoding="utf-8"))  # O(file)
    except (OSError, ValueError):  # O(1)
        return None  # O(1)
    return d if isinstance(d, dict) and d.get("mode") in ("human", "ai") else None  # O(1)


def write_state(plan_or_dir: str | Path | None, state: dict[str, Any]) -> None:  # O(1)
    d = sl_dir(plan_or_dir)  # O(1)
    d.mkdir(parents=True, exist_ok=True)  # O(1)
    (d / FILE).write_text(json.dumps(state, indent=1) + chr(10), encoding="utf-8")  # O(1)


def gate(plan_or_dir: str | Path | None = None, tool: str = "") -> str | None:  # O(file)
    """None when the tool may run, else the one-line reason. Only human mode without an approval blocks."""
    st = read_state(plan_or_dir)  # O(file)
    if st and st["mode"] == "human" and not st.get("approved"):  # O(1)
        return BLOCK  # O(1)
    return None  # O(1)


def require(plan_or_dir: str | Path | None = None, tool: str = "") -> int:  # O(file)
    """0 to go on; prints the reason to stderr and returns EXIT_BLOCKED when the gate is shut."""
    msg = gate(plan_or_dir, tool)  # O(file)
    if msg:  # O(1)
        print(msg, file=sys.stderr)  # O(1)
        return EXIT_BLOCKED  # O(1)
    return 0  # O(1)


def read_replies(plan_or_dir: str | Path | None = None) -> list[dict[str, Any]]:  # O(replies)
    f = sl_dir(plan_or_dir) / REPLIES  # O(1)
    out = []  # O(1)
    try:  # O(1)
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()  # O(file)
    except OSError:  # O(1)
        return out  # O(1)
    for ln in lines:  # O(replies)
        try:  # O(1)
            e = json.loads(ln)  # O(w)
        except ValueError:  # O(1)
            continue  # O(1)
        if isinstance(e, dict) and isinstance(e.get("t"), (int, float)):  # O(1)
            out.append(e)  # O(1)
    return out  # O(replies)


def approving_reply(plan_or_dir: str | Path | None = None, since_ms: float = 0) -> dict[str, Any] | None:  # O(replies)
    """The newest human reply with approves true and t later than since_ms, or None."""
    hits = [e for e in read_replies(plan_or_dir) if e.get("approves") is True and e["t"] > since_ms]  # O(replies)
    return max(hits, key=lambda e: e["t"]) if hits else None  # O(replies)


def reply_note(plan_or_dir: str | Path | None = None, review: str | Path | None = None) -> str:  # O(replies)
    since = 0  # O(1)
    if review and Path(review).is_file():  # O(1)
        since = Path(review).stat().st_mtime * 1000  # O(1)
    hit = approving_reply(plan_or_dir, since)  # O(replies)
    if hit:  # O(1)
        return f"approving reply at {datetime.fromtimestamp(hit['t'] / 1000).isoformat(timespec='seconds')}"  # O(1)
    return "no qualifying human reply yet" if review else "no approving human reply yet"  # O(1)


def summary_line(plan_or_dir: str | Path | None = None, review: str | Path | None = None) -> str:  # O(file)
    st = read_state(plan_or_dir)  # O(file)
    if not st:  # O(1)
        return "orchestrator: not set (ungated)"  # O(1)
    if st["mode"] == "ai":  # O(1)
        return f"orchestrator: AI (set {st.get('time', '?')} by {st.get('by', '?')})"  # O(1)
    if st.get("approved"):  # O(1)
        review = f", review plan {st['review_path']}" if st.get("review_path") else ""  # O(1)
        return f"orchestrator: human, approved {st.get('approved_time') or st.get('time')} by {st.get('approved_by') or st.get('by')}{review}"  # O(1)
    return f"orchestrator: human, awaiting approval (set {st.get('time', '?')}; {reply_note(plan_or_dir, review)})"  # O(1)


def now() -> str:  # O(1)
    return datetime.now().isoformat(timespec="seconds")  # O(1)


def lead_batch(sd: Path) -> str | None:  # O(1)
    """The batch id in the first line of briefs/lead.md (`# Lead brief: B222 (topic)` -> "B222"), None without one."""
    try:  # O(1)
        first = (Path(sd) / "briefs" / "lead.md").read_text(encoding="utf-8").splitlines()[0]  # O(1)
    except (OSError, IndexError, UnicodeDecodeError):  # O(1)
        return None  # O(1)
    m = re.match(r"#\s*Lead brief:\s*(\S+)", first)  # O(1)
    batch: str | None = m.group(1) if m and m.group(1) != "plan" else None  # O(1)
    return batch  # a plan lead's heading names a plan, not a batch (#1418) | O(1)


def lead_brief_hash(sd: Path) -> str | None:  # O(size)
    """sha256 over the name and bytes of briefs/lead.md and briefs/lead-build.md (each that exists, in that order), None when neither exists."""
    h, found = hashlib.sha256(), False  # O(1)
    for name in ("lead.md", "lead-build.md"):  # O(1)
        try:  # O(1)
            data = (Path(sd) / "briefs" / name).read_bytes()  # O(size)
        except OSError:  # O(1)
            continue  # O(1)
        h.update(name.encode() + b"\0" + data + b"\0")  # O(size)
        found = True  # O(1)
    return h.hexdigest() if found else None  # O(1)


def reopen(sd: Path) -> str | None:  # O(size)
    """After `end`, a lead's `set` brings the newest archive of its worktree and batch back into sd (#1626); the report line, else None.
    Nothing changes unless orchestrator.json is absent and the archive's run.json `lead_brief` equals `lead_brief_hash(sd)` (a brief rewritten or added after the end starts fresh)."""
    import run_archive  # O(1)
    sd = Path(sd)  # O(1)
    digest = lead_brief_hash(sd)  # O(size)
    if digest is None or (sd / FILE).exists():  # O(1)
        return None  # O(1)
    dirs = run_archive.run_dirs(sd)  # O(R log R)
    if not dirs:  # O(1)
        return None  # O(1)
    run = dirs[-1]  # O(1)
    if any((d / run.name).is_symlink() for d in (run_archive.archive_dir(sd), sd / "runs")):  # a linked run folder is never followed | O(1)
        return None  # O(1)
    if run.parent not in (run_archive.archive_dir(sd).resolve(), (sd / "runs").resolve()):  # a link to a folder elsewhere is never followed | O(1)
        return None  # O(1)
    info = run_archive.read_manifest(run)  # O(file)
    try:  # O(1)
        same = Path(str(info.get("worktree"))).resolve() == sd.resolve().parent  # O(1)
    except (OSError, ValueError):  # O(1)
        same = False  # O(1)
    if not same or info.get("batch") != lead_batch(sd) or info.get("lead_brief") != digest:  # O(1)
        return None  # O(1)
    skip = (run_archive.MANIFEST, *run_archive.COPIES)  # O(1)
    here = {p.name for p in run.iterdir()}  # O(F)
    files = info.get("files")  # O(1)
    gone = sorted(f for f in files if isinstance(f, str) and f not in here and f not in skip) if isinstance(files, list) else []  # O(F)
    names = run_archive.restore(run, sd)  # O(size)
    if run.exists():  # an entry would not move back | O(F)
        left = sorted(p.name for p in run.iterdir() if p.name not in skip)  # O(F)
        if left:  # O(1)
            print(f"orchestrator: reopen left {', '.join(left)} in {run}, which no longer counts as a run; move them back by hand", file=sys.stderr)  # O(1)
    line = f"orchestrator: run reopened; {len([n for n in names if n != 'scratch'])} files back from {run}"  # O(1)
    if "scratch" in names:  # O(1)
        line += "; scratch folder restored"  # O(1)
    if gone:  # O(1)
        line += f"; trimmed from the archive: {', '.join(gone)}"  # O(1)
    return line  # O(1)


def run_start(sd: Path) -> float | None:  # O(file)
    """Epoch seconds the run in sd started: orchestrator.json `started` (kept across `set` in one session), else `time`
    (local), else the UTC stamp opening stable.json's run_id, else None. Never raises."""
    for key in ("started", "time"):  # O(1)
        try:  # O(1)
            return datetime.fromisoformat(str(json.loads((Path(sd) / FILE).read_text(encoding="utf-8"))[key])).timestamp()  # O(file)
        except Exception:  # noqa: BLE001 | O(1)
            pass  # O(1)
    try:  # O(1)
        rid = str(json.loads((Path(sd) / "stable.json").read_text(encoding="utf-8"))["run_id"])  # O(file)
        return datetime.strptime(rid[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        return None  # O(1)


def run_tags(sd: Path, session: str | None = None) -> dict[str, Any]:  # mode, orchestrator and fleet of a run folder; a failing source gives None | O(file)
    """The three tags run_start and run_end carry: mode (backlog for a lead folder, else the session's mode word, else
    backlog under a fleet lead), orchestrator (ai | human) and fleet (bool)."""
    out = {"mode": None, "orchestrator": None, "fleet": None}  # O(1)
    try:  # O(1)
        import telemetry  # O(1)
        out["mode"] = "backlog" if lead_batch(sd) else (telemetry.session_mode(session) or ("backlog" if os.environ.get("SUPERLITE_FLEET_ROLE") == "lead" else None))  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        pass  # O(1)
    try:  # O(1)
        st = read_state(sd)  # O(file)
        out["orchestrator"] = st["mode"] if st else None  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        pass  # O(1)
    try:  # O(1)
        import fleet_state  # O(1)
        out["fleet"] = fleet_state.is_on(sd)  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        pass  # O(1)
    return out  # O(1)


def _branch(checkout: Path) -> str | None:  # O(1) git
    try:  # O(1)
        r = subprocess.run(["git", "-C", str(checkout), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True)  # O(1) git
    except OSError:  # O(1)
        return None  # O(1)
    return r.stdout.strip() or None if r.returncode == 0 else None  # O(1)


OUTCOMES = ("shipped", "done", "parked", "stopped", "failed", "abandoned")  # O(1)


def _run_end_fields(sd: Path, plan_path: Path | None, batch: str | None, outcome: str | None) -> dict[str, Any]:  # the run_end numbers, read before any file moves; a missing source gives None | O(M + B + n*(n + e))
    f = {"outcome": outcome or ("stopped" if (sd / "stopped.md").is_file() else "done"), "run": None}  # O(1)
    for k in ("wall_s", "cost_usd", "tasks", "first_time_pass", "fix_rounds", "final_verdict", "agents", "tests_passed",
              "tests_failed", "ci_red", "questions", "projected_min", "critical_path_min"):  # O(1)
        f[k] = None  # O(1)
    try:  # O(1)
        import telemetry  # O(1)
        f["run"] = telemetry.run_id(sd)  # O(size)
    except Exception:  # noqa: BLE001 telemetry never changes `end` | O(1)
        pass  # O(1)
    try:  # O(1)
        import report  # O(1)
        c = report.collect(plan_path, sd)  # O(M + B + n*(n + e))
        h, q = c["headline"], c.get("quality") or {}  # O(1)
        wall = h["wall_min"]["actual"]  # O(1)
        f["wall_s"] = round(wall * 60, 1) if wall is not None else None  # O(1)
        f["agents"] = h["agents"]["actual"]  # O(1)
        f["cost_usd"] = c["cost_split"]["total_usd"] if f["agents"] else None  # O(1)
        f["tasks"] = len(c["tasks"])  # O(1)
        f["first_time_pass"] = q.get("first_time_pass")  # O(1)
        f["projected_min"] = h["wall_min"]["projected"]  # O(1)
        f["critical_path_min"] = c["critical_path"]["projected_min"]  # O(1)
        tests = q.get("tests")  # O(1)
        if isinstance(tests, dict):  # O(1)
            f["tests_passed"], f["tests_failed"] = tests.get("passed"), tests.get("failed")  # O(1)
    except Exception:  # noqa: BLE001 O(1)
        pass  # O(1)
    try:  # O(1)
        import backlog_state  # O(1)
        import batch_grade  # O(1)
        bd = {}  # O(1)
        if batch:  # O(1)
            try:  # O(1)
                bd = backlog_state.batch(backlog_state.load(backlog_state.path(backlog_state.main_root(sd.parent))), batch)  # O(batches)
            except (KeyError, RuntimeError):  # O(1)
                bd = {}  # O(1)
        g = batch_grade.grade(batch_grade.quality(sd), bd)  # O(R)
        f["fix_rounds"], f["ci_red"], f["questions"] = g["fixer_rounds"], g["ci_red"], g["questions"]  # O(1)
        f["final_verdict"] = g["final_verdicts"][-1] if g["final_verdicts"] else None  # O(1)
    except Exception:  # noqa: BLE001 O(1)
        pass  # O(1)
    try:  # O(1)
        run_session = json.loads((sd / "stable.json").read_text(encoding="utf-8")).get("run_session")  # O(file)
    except (OSError, ValueError, AttributeError):  # O(1)
        run_session = None  # O(1)
    f.update(run_tags(sd, run_session if isinstance(run_session, str) else None))  # O(file)
    return f  # O(1)


def end(sd: Path, plan: str | None = None, outcome: str | None = None) -> str:  # O(files)
    """Archive the run's markers, gate files and logs (those written before the run started go to its leftovers/ folder, #1418) into the main checkout's `.superlite/runs/<time>-<label>/`
    (sd/runs outside git) with a run.json manifest and copies of the plan and its build report; release the session; one line."""
    import report  # O(1)
    import run_archive  # O(1)
    plan_path = plan_file(sd, plan)  # resolved before stable.json moves | O(1)
    checkout = Path(sd).resolve().parent  # O(1)
    branch = _branch(checkout)  # run.json and the end line; the kept lines take run_archive.branch_of(sd) | O(1) git
    try:  # final-review-check reads the kept verdicts after the logs move (#1559) | O(1)
        run_archive.keep_final_reviews(sd, run_archive.branch_of(sd))  # a private state folder takes the launch checkout's branch | O(size)
    except Exception:  # end never fails on it | O(1)
        pass  # O(1)
    present = [f for f in RUN_FILES if f != "briefs" and (sd / f).exists()]  # O(1)
    kept = sorted(p.name for p in (sd / "briefs").iterdir() if p.name not in KEEP_BRIEFS) if (sd / "briefs").is_dir() else []  # briefs, one by one | O(files)
    present += sorted({p.name for pat in ("test-summary-*.json", "test-summary-*.log", "test-summary.latest")  # per-run summaries | O(files)
                       for p in sd.glob(pat)})  # O(files)
    batch = lead_batch(sd)  # O(1)
    start = run_start(sd)  # O(file)
    old_files, old_briefs, dest = [], [], None  # written before the run started: moved aside under leftovers/ (#1418) | O(1)
    if start is not None and (present or kept):  # O(files)
        def older(p: Path) -> bool:  # O(1)
            try:  # O(1)
                return p.lstat().st_mtime < start - 2  # O(1)
            except OSError:  # O(1)
                return False  # O(1)
        old_files = [f for f in present if f != FILE and older(sd / f)]  # O(files)
        old_briefs = [f for f in kept if older(sd / "briefs" / f)]  # O(files)
        present = [f for f in present if f not in old_files]  # O(files)
        kept = [f for f in kept if f not in old_briefs]  # O(files)
    if old_files or old_briefs or present or kept:  # something to end | O(1)
        import run_archive as _ra  # O(1)
        dest = _ra.new_run(sd, batch or Path(sd).resolve().parent.name)  # O(1)
        lo = dest / LEFTOVERS  # O(1)
        for f in old_files:  # O(files)
            lo.mkdir(exist_ok=True)  # O(1)
            shutil.move(str(sd / f), str(lo / f))  # O(size)
        for f in old_briefs:  # O(files)
            (lo / "briefs").mkdir(parents=True, exist_ok=True)  # O(1)
            shutil.move(str(sd / "briefs" / f), str(lo / "briefs" / f))  # O(size)
    leftovers = sorted(old_files + [f"briefs/{f}" for f in old_briefs])  # O(files log files)
    tel = _run_end_fields(sd, plan_path, batch, outcome)  # before stable.json and the logs move; leftovers already left sd | O(M + B + n*(n + e))
    state.unbind(sd)  # O(d)
    (sd / "inline-flow.json").unlink(missing_ok=True)  # the inline-flow marker ends with the run (#148) | O(1)
    (sd / "worktree.json").unlink(missing_ok=True)  # so does the worktree link (#1573) | O(1)
    scratch = sd / "scratch"  # the coordinator's scratch folder: archived with the run under a cap, else removed (#690, #1607) | O(1)
    existed = scratch.is_symlink() or scratch.exists()  # O(1)
    keep, cap_note = False, ""  # O(1)
    if dest is not None and scratch.is_dir() and not scratch.is_symlink():  # O(scratch)
        n_files, n_bytes = 0, 0  # every entry below scratch counts, a link with its lstat size | O(1)
        for root, dirs, names in os.walk(scratch):  # no links followed | O(scratch)
            n_files += len(names) + len(dirs)  # O(1)
            for x in names + [d for d in dirs if (Path(root) / d).is_symlink()]:  # O(entries)
                try:  # O(1)
                    n_bytes += os.lstat(os.path.join(root, x)).st_size  # O(1)
                except OSError:  # a vanished file adds nothing | O(1)
                    pass  # O(1)
        keep = n_files <= SCRATCH_MAX_ENTRIES and n_bytes <= SCRATCH_MAX_BYTES  # O(1)
        if not keep:  # O(1)
            cap_note = f" ({n_files} entries, {n_bytes / 1048576:.1f} MB: over the archive cap of {SCRATCH_MAX_ENTRIES} entries and {SCRATCH_MAX_BYTES // 1048576} MB)"  # O(1)
    if not keep and (scratch.is_symlink() or scratch.is_file()):  # a link is removed, never followed | O(1)
        scratch.unlink()  # O(1)
    elif not keep and scratch.is_dir():  # O(scratch)
        shutil.rmtree(scratch, ignore_errors=True)  # a locked file must not stop the archive below | O(scratch)
    tail = f"; scratch folder removed{cap_note}" if existed and not keep and not (scratch.is_symlink() or scratch.exists()) else ""  # O(1)
    if dest is None:  # O(1)
        return f"orchestrator: nothing to end in {sd}{tail}"  # O(1)
    for f in present:  # O(files)
        shutil.move(str(sd / f), str(dest / f))  # copes with another volume | O(size)
    if kept:  # O(files)
        (dest / "briefs").mkdir()  # O(1)
        for f in kept:  # O(files)
            shutil.move(str(sd / "briefs" / f), str(dest / "briefs" / f))  # O(size)
    moved = len(present) + bool(kept)  # copies are not counted | O(1)
    if keep:  # the scratch folder moves into the archive before run.json lists it (#1607) | O(scratch)
        try:  # O(scratch)
            shutil.move(str(scratch), str(dest / "scratch"))  # O(size)
            tail = "; scratch folder archived"  # O(1)
        except OSError:  # no partial copy stays in the archive, run.json never lists one | O(1)
            shutil.rmtree(dest / "scratch", ignore_errors=True)  # O(scratch)
            shutil.rmtree(scratch, ignore_errors=True)  # O(scratch)
            tail = "; scratch folder removed" if not scratch.exists() else ""  # O(1)
    if plan_path and plan_path.is_file():  # the plan and its build report outlive the worktree | O(size)
        shutil.copy2(plan_path, dest / "plan.md")  # O(size)
        for src, name in zip(report.stored_paths(plan_path), ("build-report.md", "build-report.json")):  # O(1)
            if src.is_file():  # O(1)
                shutil.copy2(src, dest / name)  # O(size)
    info = {"id": dest.name, "run_id": tel["run"], "batch": batch, "branch": branch, "worktree": str(checkout),
            "plan": str(plan_path.resolve()) if plan_path else None, "ended": now(), "lead_brief": lead_brief_hash(sd),
            "started": datetime.fromtimestamp(start).isoformat(timespec="seconds") if start is not None else None, "leftovers": leftovers,
            "mode": tel.get("mode"), "orchestrator": tel.get("orchestrator"), "fleet": tel.get("fleet")}  # O(1)
    run_archive.write_manifest(dest, info)  # O(1)
    run_archive.write_manifest(dest, {**info, "files": sorted(p.name for p in dest.iterdir())})  # run.json lists itself | O(files)
    trimmed = run_archive.prune(dest.parent)  # O(runs)
    more = f"; {trimmed} older runs trimmed" if trimmed else ""  # O(1)
    aside = ""  # O(1)
    if leftovers:  # O(1)
        aside = f"; {len(leftovers)} older files moved to {dest / LEFTOVERS} (written before the run started {info['started']})"  # O(1)
    try:  # a lead's run end waits for its batch (#933) | O(size)
        import telemetry  # O(1)
        if batch:  # O(1)
            telemetry.defer_run_end(telemetry.batch_key(checkout, batch), tel)  # O(size)
        else:  # O(1)
            telemetry.emit("run_end", sd=sd, cwd=str(checkout), **tel)  # O(s)
    except BaseException:  # fail open  # noqa: BLE001 | O(1)
        pass  # O(1)
    parts = ([f"branch {branch}"] if branch else []) + ([f"plan {plan_path.resolve()}"] if plan_path else [])  # O(1)
    who = f"; run {Path(sd).resolve()}" + (f" ({', '.join(parts)})" if parts else "")  # O(1)
    return f"orchestrator: run ended; {moved} files moved to {dest}{who}{aside}{tail}{more}"  # O(1)


foreign_worktree = state.foreign_worktree  # the #199 check and state.resolve share one test (#224) | O(1)

def plan_file(sd: Path, given: str | None = None) -> Path | None:  # O(1)
    """The plan of the run in sd: --plan when it is a file, else stable.json, pool.json, sd/plan.md (the first that exists)."""
    if given and Path(given).is_file():  # O(1)
        return Path(given)  # O(1)
    import plan_tools  # O(1)
    return plan_tools.run_plan(sd)  # O(1)


def changed_since(root: Path, ref: str, files: list[str]) -> list[str]:  # O(f) plus two git calls
    """The files (regular files, or deleted ones) whose working-tree blob differs from ref's, sorted."""
    if not files:  # O(1)
        return []  # O(1)
    want = set(files)  # O(f)
    run = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "-z", ref, "--", *files], capture_output=True, text=True)  # O(f) git
    if run.returncode:  # ref no longer exists (rebased, pruned): compare with HEAD | O(1)
        run = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "-z", "HEAD", "--", *files], capture_output=True, text=True)  # O(f) git
    out = run.stdout  # O(1)
    old = {}  # O(1)
    for ent in out.split("\0"):  # O(f) iterations
        head, _, path = ent.partition("\t")  # O(1)
        if path in want:  # O(1)
            old[path] = head.split()[2]  # O(1)
    live = sorted(f for f in want if (root / f).is_file())  # O(f)
    now_ = {}  # O(1)
    if live:  # O(1)
        hashed = subprocess.run(["git", "-C", str(root), "hash-object", "--", *live],
                                capture_output=True, text=True).stdout.split()  # O(f) git
        now_ = dict(zip(live, hashed))  # O(f)
    return sorted(f for f in want if now_.get(f) != old.get(f) and (f in now_ or f in old))  # O(f log f)


def test_run_line(sd: Path) -> str:  # O(1)
    """One line about the last test run recorded in sd/test-summary.json."""
    f = sd / "test-summary.json"  # O(1)
    if not f.is_file():  # O(1)
        return f"last test run: none in {sd}"  # O(1)
    try:  # O(1)
        d = json.loads(f.read_text(encoding="utf-8"))  # O(file)
        at = datetime.fromtimestamp(f.stat().st_mtime).strftime("%H:%M:%S")  # O(1)
        line = f"last test run: {d['mode']}, {d['passed']} passed, {d['failed']} failed, ended {at}"  # O(1)
        return line + (f", error: {d['error']}" if d.get("error") else "")  # O(1)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):  # O(1)
        return f"last test run: unreadable {f}"  # O(1)


def compare_ref(root: Path, ref: str) -> str:  # O(1) git
    """ref when it still names a commit, else HEAD's full sha."""
    ok = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], capture_output=True, text=True)  # O(1) git
    if ref and ok.returncode == 0:  # O(1)
        return ref  # O(1)
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()  # O(1) git


def task_test_run(sd: Path, files: list[str]) -> dict[str, Any] | None:  # O(s * f)
    """The newest test summary (by mtime) in sd whose files map names one of files: mode, passed, failed in those files, ended."""
    want = {f.replace("\\", "/").removeprefix("./") for f in files}  # O(f)
    best = None  # O(1)
    for p in [*sd.glob("test-summary.json"), *sd.glob("test-summary-*.json")]:  # O(s) iterations
        try:  # O(1)
            d = json.loads(p.read_text(encoding="utf-8"))  # O(file)
            mt = p.stat().st_mtime  # O(1)
        except (OSError, ValueError):  # O(1)
            continue  # O(1)
        if not isinstance(d, dict) or not isinstance(d.get("files"), dict):  # O(1)
            continue  # O(1)
        hit = [v for k, v in d["files"].items() if isinstance(k, str) and k.replace("\\", "/").removeprefix("./") in want]  # O(f)
        if not hit:  # O(1)
            continue  # O(1)
        if not all(isinstance(v, (list, tuple)) and len(v) == 2 and all(type(n) is int for n in v) for v in hit):  # O(f)
            continue  # O(1)
        if best is None or mt > best["ended"]:  # O(1)
            best = {"mode": d.get("mode", "?"), "passed": sum(v[0] for v in hit), "failed": sum(v[1] for v in hit), "ended": mt}  # O(f)
    return best  # O(1)


def task_test_line(tid: str, run: dict[str, Any] | None, changed: list[str], root: Path) -> str:  # O(f)
    """One line: the last test run that named the task's files, and which changed files were edited after it."""
    if run is None:  # O(1)
        return f"{tid} last test run: none covers its files"  # O(1)
    at = datetime.fromtimestamp(run["ended"]).strftime("%H:%M:%S")  # O(1)
    late = [f for f in changed if (root / f).is_file() and (root / f).stat().st_mtime > run["ended"]]  # O(f)
    tail = f"; edited after it: {', '.join(late)}" if late else "; nothing edited after it"  # O(f)
    return f"{tid} last test run: {run['mode']}, {run['passed']} passed, {run['failed']} failed in its files, ended {at}{tail}"  # O(1)


def resume_lines(sd: Path, plan: Path) -> list[str]:  # O(t * f) plus git calls
    return resume_report(sd, plan)[0]  # O(t * f)


def chain_entries(root: Path, plan: Path) -> list[dict[str, Any]]:  # O(file) | the checkpoint chain entries of this plan, oldest first; [] without a readable chain
    import autocommit  # lazy: orchestrator is imported by every gated tool | O(1)
    try:  # O(1)
        ck = json.loads((root / ".superlite" / "checkpoints.json").read_text(encoding="utf-8"))  # O(file)
        if ck.get("plan") == autocommit.plan_key(str(plan)) and ck.get("entries"):  # O(1)
            return [e for e in ck["entries"] if isinstance(e, dict)]  # O(e)
    except (OSError, ValueError, AttributeError):  # O(1)
        pass  # O(1)
    return []  # O(1)


def touched_since(root: Path, ref: str, specs: list[str]) -> bool:  # O(f) plus two git calls | a path under these pathspecs differs from HEAD (index, worktree, untracked, mode) or from ref, or git cannot tell
    if not specs:  # an empty pathspec list would name the whole tree | O(1)
        return False  # O(1)
    status = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=all", "--", *specs], capture_output=True, text=True)  # O(f) git
    if status.returncode or status.stdout.strip():  # O(1)
        return True  # O(1)
    return subprocess.run(["git", "-C", str(root), "diff", "--quiet", compare_ref(root, ref), "--", *specs], capture_output=True).returncode != 0  # O(f) git


def resume_report(sd: Path, plan: Path) -> tuple[list[str], list[str]]:  # O(t * f) plus git calls | (report lines, ids with no checkpoint and no changed file)
    """Per plan task, what a dead coordinator left behind: checkpoint, edits after it, uncommitted Owns files."""
    import plan_tools  # O(1)
    root = state.git_root(sd)  # O(d)
    tasks = plan_tools.Plan.load(str(plan)).tasks  # O(plan)
    assert root is not None  # resume() returns early outside a git checkout | O(1)
    entries = chain_entries(root, plan)  # O(file)
    shas, efiles = {}, {}  # O(1)
    for e in entries:  # O(e) iterations
        shas[e.get("task")] = e.get("sha", "")  # newest entry wins | O(1)
        efiles.setdefault(e.get("task"), []).extend(e.get("files") or [])  # O(f)
    try:  # O(1)
        ledger = (sd / "progress.md").read_text(encoding="utf-8").splitlines()  # O(file)
    except OSError:  # O(1)
        ledger = []  # O(1)
    for ln in ledger:  # O(lines) iterations
        m = re.match(r"\s*[-*+]?\s*commit\s+([A-Z]{1,3}\d+[A-Za-z]?)\s+([0-9a-f]{7,40})", ln)  # O(1)
        if m:  # O(1)
            shas.setdefault(m.group(1), m.group(2))  # O(1)
    if entries:  # O(1)
        ref = entries[-1].get("sha", "")  # O(1)
        head = (f"resume: plan {plan}; checkpointed tasks compared with their own checkpoint, "
                f"the others with the chain head {ref[:7]} ({entries[-1].get('task')})")  # O(1)
    else:  # O(1)
        ref = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()  # O(1)
        if shas:  # O(1)
            head = (f"resume: plan {plan}; no checkpoint chain; checkpointed tasks compared with their own checkpoint, "
                    f"the others with HEAD {ref[:7]}")  # O(1)
        else:  # O(1)
            head = f"resume: plan {plan}; no checkpoints; files compared with HEAD {ref[:7]}"  # O(1)
    lines: list[str] = [head]  # O(1)
    clean: list[str] = []  # O(1)
    none: list[str] = []  # O(1)
    for t in tasks:  # O(t) iterations
        files = list(dict.fromkeys([*t.owns, *efiles.get(t.id, [])]))  # O(f)
        full = shas.get(t.id, "")  # O(1)
        tref = compare_ref(root, full) if full else ref  # O(1) git
        ch = changed_since(root, tref, files)  # O(f) git
        sha = full[:7]  # O(1)
        if sha and ch:  # O(1)
            gone = f" (gone; compared with HEAD {tref[:7]})" if tref != full else ""  # O(1)
            lines.append(f"{t.id} checkpointed {sha}{gone}: edited after the checkpoint: {', '.join(ch)}; keep: sl commit_task {t.id} --plan {plan}; "
                         f"drop: git restore --source {tref[:7]} -- {' '.join(ch)}")  # O(f)
        elif sha:  # O(1)
            clean.append(t.id)  # O(1)
        elif ch:  # O(1)
            lines.append(f"{t.id} not checkpointed: uncommitted Owns files: {', '.join(ch)}; run its tests, then sl commit_task {t.id} --plan {plan}")  # O(f)
        else:  # O(1)
            none.append(t.id)  # O(1)
        if ch:  # O(1)
            lines.append(task_test_line(t.id, task_test_run(sd, files), ch, root))  # O(s * f)
    if clean:  # O(1)
        lines.append("checkpointed, nothing edited after: " + " ".join(clean))  # O(t)
    if none:  # O(1)
        lines.append("no changes: " + " ".join(none))  # O(t)
    lines.append(test_run_line(sd))  # O(1)
    return lines, none  # O(1)


def live_fleet_tasks(sd: Path) -> set[str] | None:  # O(w) | tasks a not-stopped fleet worker holds (fleet.json read as JSON); no fleet.json is no worker, None when it is unreadable or invalid
    out: set[str] = set()  # O(1)
    try:  # O(1)
        workers = json.loads((sd / "fleet.json").read_text(encoding="utf-8")).get("workers") or {}  # O(file)
        for w in workers.values():  # O(w)
            if w.get("state") != "stopped":  # O(1)
                out.update(x.strip() for x in str(w.get("task") or "").split(",") if x.strip())  # O(len)
    except FileNotFoundError:  # O(1)
        pass  # O(1)
    except (OSError, ValueError, AttributeError):  # O(1)
        return None  # O(1)
    return out  # O(1)


def release_stale(sd: Path, ids: list[str], plan: Path) -> list[str]:  # O(L + pool + S + t * f) plus git calls | release each id that is provably idle: ledger shows dispatched, no pool agent or live fleet worker holds it, plan is the run's, local task, Owns and Also-touches unchanged (#1697); returns them, writes nothing when none
    import jsonfile  # lazy | O(1)
    import plan_tools  # O(1)
    try:  # O(1)
        mine = json.loads((sd / "stable.json").read_text(encoding="utf-8")).get("plan")  # O(file)
    except (OSError, ValueError, AttributeError):  # O(1)
        mine = None  # O(1)
    if not isinstance(mine, str) or not mine:  # O(1)
        return []  # O(1)
    held = plan_tools.ledger_dispatched(sd) - plan_tools.pool_tasks(sd)  # O(L + pool)
    out = [i for i in ids if i in held]  # O(ids)
    if not out:  # O(1)
        return []  # O(1)
    fleet = live_fleet_tasks(sd)  # O(w)
    if fleet is None:  # O(1)
        print("resume: nothing released: fleet.json unreadable")  # O(1)
        return []  # O(1)
    out = [i for i in out if i not in fleet]  # O(ids)
    if not out:  # O(1)
        return []  # O(1)
    run_plan = next((c for c in (Path(mine), sd.parent / mine) if c.is_file()), Path(mine))  # O(1)
    if run_plan.resolve() != Path(plan).resolve():  # O(1)
        print(f"resume: nothing released: {plan} is not the run's plan {mine}")  # O(1)
        return []  # O(1)
    root = state.git_root(sd)  # O(d)
    by_id = {t.id: t for t in plan_tools.Plan.load(str(plan)).tasks}  # O(plan)
    chain = chain_entries(root, plan) if root is not None else []  # O(file)
    ref = chain[-1].get("sha", "") if chain else "HEAD"  # the ref the report compares an uncheckpointed task with | O(1)
    keep = []  # O(1)
    for i in out:  # O(ids) iterations
        t = by_id.get(i)  # O(1)
        if t is None or t.repo or (root is not None and touched_since(root, ref, [*t.owns, *t.also_touches])):  # O(f) git
            continue  # O(1)
        keep.append(i)  # O(1)
    if not keep:  # O(1)
        return []  # O(1)
    before = jsonfile.read_object(sd / "sent.json")  # O(S) | to restore when the ledger write fails
    if not plan_tools.drop_sent(sd, keep):  # O(S)
        print(f"resume: not released {' '.join(keep)}: its sent record could not be dropped")  # O(1)
        return []  # O(1)
    try:  # O(1)
        with open(sd / "progress.md", "a", encoding="utf-8") as f:  # O(1)
            f.write(f"- resume: released {' '.join(keep)} (dispatched, no checkpoint, no changes) at {datetime.now().strftime('%H:%M:%S')}\n")  # O(ids)
    except OSError:  # O(1)
        plan_tools.restore_sent(sd, before)  # O(S)
        print(f"resume: not released {' '.join(keep)}: the ledger could not be written")  # O(1)
        return []  # O(1)
    return keep  # O(ids)


SECOND_LEAD = "a second session never takes over a live run (a batch lead ends here with Status: BLOCKED second lead); "  # O(1)


def alive_owner(sd: Path) -> tuple[str, int] | None:  # (session, pid) of the other session that owns sd, is bound to it and whose Claude process answers, else None (#1047) | O(d)
    """Unknown is never alive: no pid recorded, Windows, an unusable pid or any probe error give None."""
    other = state.live_owner(sd)  # O(d)
    if not other or os.name == "nt":  # O(1)
        return None  # O(1)
    try:  # O(1)
        lines = state._binding(other).read_text(encoding="utf-8").splitlines()  # O(1)
    except OSError:  # O(1)
        return None  # O(1)
    pid_text = lines[1].strip() if len(lines) > 1 else ""  # O(1)
    if not pid_text.isascii() or not pid_text.isdigit() or int(pid_text) <= 0:  # O(1)
        return None  # O(1)
    pid = int(pid_text)  # O(1)
    mine = os.environ.get("CLAUDE_PID", "")  # O(1)
    if mine.isascii() and mine.isdigit() and int(mine) == pid:  # a /clear handoff in the same Claude process | O(1)
        return None  # O(1)
    try:  # O(1)
        os.kill(pid, 0)  # O(1)
    except PermissionError:  # the process exists | O(1)
        return other, pid  # O(1)
    except (OSError, ValueError, OverflowError):  # O(1)
        return None  # O(1)
    return other, pid  # O(1)


def not_pruned_line(sd: Path, other: str) -> str:  # the pool prune refusal line for owner `other` (#1047) | O(d)
    live = alive_owner(sd)  # O(d)
    if live and live[0] == other:  # O(1)
        return f"pool: not pruned: {sd} belongs to session {other}, still running (pid {live[1]}); prune in that session, or once it has ended: sl orchestrator takeover --plan {sd}"  # O(1)
    return f"pool: not pruned: {sd} belongs to session {other}; take the run over first: sl orchestrator takeover --plan {sd}"  # O(1)


def resume(sd: Path, given: str | None) -> int:  # O(t * f) the `resume` command
    """Prune dead pool entries (unless another live session owns sd), then print the per-task report; exit 2 without a plan."""
    other = state.live_owner(sd)  # O(d)
    pruned = False  # O(1) | release only after a clean prune
    if other:  # O(1)
        print(not_pruned_line(sd, other))  # O(d)
    else:  # O(1)
        import pool  # lazy | O(1)
        try:  # O(1)
            got = pool.prune_file(str(sd / "pool.json"))  # O(lines)
            print(chr(10).join(got))  # O(lines)
            pruned = not any("not pruned" in ln for ln in got)  # O(lines)
        except SystemExit as e:  # a corrupt pool.json must not stop the report | O(1)
            print(f"pool: not pruned: {e}")  # O(1)
        except Exception as e:  # noqa: BLE001 any prune failure is one line | O(1)
            print(f"pool: not pruned: {type(e).__name__}: {e}")  # O(1)
    plan = plan_file(sd, given)  # O(1)
    if plan is None:  # O(1)
        print(f"resume: no plan found for {sd}; pass --plan <plan.md>")  # O(1)
        return 2  # O(1)
    if state.git_root(sd) is None:  # O(d)
        print(f"resume: {sd} is in no git checkout")  # O(1)
        return 2  # O(1)
    try:  # O(1)
        import plan_tools  # O(1)
        plan_tools.Plan.load(str(plan))  # O(plan)
    except Exception as err:  # noqa: BLE001 any load failure is one line | O(1)
        print(f"resume: plan {plan} unreadable: {err}")  # O(1)
        return 2  # O(1)
    lines, none = resume_report(sd, plan)  # O(t * f)
    print(chr(10).join(lines))  # O(t)
    freed = release_stale(sd, none, plan) if pruned else []  # O(L + pool + S) | a live owner's or an unpruned run is never touched
    if freed:  # O(1)
        print(f"resume: released {' '.join(freed)}: dispatched before the stop, no checkpoint, no changes; a plan edit of them is no longer FROZEN")  # O(1)
    return 0  # O(1)


def drop_trees(sd: str | Path) -> None:  # best effort: drop the run's idle test trees and orphaned DerivedData, one stderr line (#614) | O(T + folders)
    try:  # O(1)
        if Path(sd).name != ".superlite":  # O(1)
            return  # O(1)
        import trees  # O(1)
        dropped = trees.clean_idle(Path(sd).parent)  # O(T)
        n, freed = trees.sweep_derived_data()  # O(folders + files)
        if dropped or n:  # O(1)
            print(f"orchestrator: removed {len(dropped)} test tree(s) and {n} orphaned DerivedData folder(s), {freed / 1024 ** 3:.1f} GB", file=sys.stderr)  # O(1)
    except Exception:  # cleanup never changes the exit code or stdout | O(1)
        pass  # O(1)


def _anchor(value: str | None) -> str | None:  # O(d)
    """A relative path valid at the checkout's top but not at the cwd becomes absolute; other values stay (#1006)."""
    if not value or os.path.isabs(value):  # O(1)
        return value  # O(1)
    import plan_tools  # lazy: every gated tool imports orchestrator | O(1)
    return plan_tools.anchor_plan(value)  # O(d)


def unanchored(value: str | None) -> Path | None:  # O(d)
    """The checkout top when a relative value names nothing at the cwd or the top from a subfolder; else None (#1006)."""
    if not value or os.path.isabs(value) or Path(value).exists() or Path(os.path.normpath(value)).name == ".superlite":  # O(1)
        return None  # O(1)
    cwd = state._abs(".")  # O(d)
    top = state.git_root(cwd)  # O(d)
    return top if top is not None and Path(top) != Path(cwd) else None  # O(1)


def main(argv: Sequence[str] | None = None) -> int:  # O(1)
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10))[0])  # O(1)
    sub = ap.add_subparsers(dest="cmd", required=True)  # O(1)
    s = sub.add_parser("set")  # O(1)
    s.add_argument("mode", choices=["human", "ai"])  # O(1)
    s.add_argument("--by", default="user")  # O(1)
    s.add_argument("--ruling", help="with ai: also record a Ruling: line in .superlite/progress.md")  # O(1)
    a_ = sub.add_parser("approve")  # O(1)
    a_.add_argument("--by", default="human")  # O(1)
    a_.add_argument("--review", help="the approved review plan (docs/plans/<date>-<topic>.review.md): path and sha256 are recorded")  # O(1)
    st = sub.add_parser("status")  # O(1)
    st.add_argument("--review", help="review plan path: status says whether a reply newer than it approves")  # O(1)
    b_ = sub.add_parser("bind")  # O(1)
    e_ = sub.add_parser("end")  # O(1)
    e_.add_argument("--outcome", choices=OUTCOMES, help="the run's outcome for the telemetry line (default: stopped when stopped.md exists, else done)")  # O(1)
    t_ = sub.add_parser("takeover")  # O(1)
    r_ = sub.add_parser("resume")  # O(1)
    for p in (s, a_, st, b_, e_, t_, r_):  # O(1)
        p.add_argument("--plan", help="plan path (locates .superlite at its git toplevel; from a subfolder a relative path is also tried at the checkout top); default: the session's binding, else ./.superlite")  # O(1)
    b_.add_argument("--force", action="store_true", help="take over a folder another live session owns")  # O(1)
    t_.add_argument("--force", action="store_true", help="take over a run whose owner session still runs")  # O(1)
    a = ap.parse_args(argv)  # O(1)
    refusal = state.run_entry_refusal() if a.cmd == "set" else None  # a T3 child or unknown thread starts no run | O(1)
    if refusal:  # before state.bind: nothing is written | O(1)
        print(refusal, file=sys.stderr)  # O(1)
        return 2  # O(1)
    a.plan = _anchor(a.plan)  # O(d)
    if getattr(a, "review", None):  # O(d)
        a.review = _anchor(a.review)  # O(d)
    review = getattr(a, "review", None)  # O(1)
    word = {"set": "set", "bind": "bound", "approve": "approved"}.get(a.cmd)  # O(1)
    top = unanchored(a.plan) if word and a.plan else None  # O(d)
    if top:  # O(1)
        print(f"orchestrator: plan not found: {a.plan} (neither at the cwd nor at {top}); not {word}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    top = unanchored(review) if a.cmd == "approve" and review and not a.plan else None  # O(d)
    if top:  # O(1)
        print(f"orchestrator: review plan not found: {review} (neither at the cwd nor at {top}); not approved", file=sys.stderr)  # O(1)
        return 2  # O(1)
    if a.cmd == "bind" and not a.plan:  # bind without a plan targets the launch directory, never resolves | O(d)
        sd = state.launch_dir() / ".superlite"  # O(d)
    elif a.cmd in ("end", "set", "takeover") and not a.plan:  # the #199 check below words the refusal | O(d)
        sd = state.resolve(None, strict=False)  # O(d)
    elif a.cmd == "approve" and review and not a.plan:  # O(1)
        sd = state.plan_dir(review)  # O(d)
    else:  # a writer or reader following a foreign binding exits 2 inside resolve (#224) | O(d)
        sd = sl_dir(a.plan)  # O(d)
    if a.cmd == "resume":  # O(1)
        return resume(sd, a.plan)  # O(t * f)
    if a.cmd in ("end", "set", "takeover") and not a.plan:  # without --plan never act on another worktree's run (#199) | O(d)
        top = foreign_worktree(sd)  # O(d)
        if top:  # O(1)
            how = "SUPERLITE_STATE_DIR" if state.state_env() else "session binding"  # O(1)
            print(f"orchestrator: cwd is in worktree {top}, but the run folder found is {state._abs(sd)} ({how}); "
                  f"{ {'end': 'not ended', 'set': 'not set'}.get(a.cmd, 'not taken over') }; pass --plan {top / '.superlite'} for this worktree's run, "
                  f"or --plan {state._abs(sd)}", file=sys.stderr)  # O(d)
            return 2  # O(1)
    if a.cmd == "takeover":  # O(1)
        if a.plan and not Path(a.plan).exists():  # O(1)
            print(f"orchestrator: plan not found: {a.plan}", file=sys.stderr)  # O(1)
            return 2  # O(1)
        if not sd.is_dir():  # O(1)
            print(f"orchestrator: no run folder {sd}; nothing to take over", file=sys.stderr)  # O(1)
            return 2  # O(1)
        old = state.owner(sd)  # O(1)
        live = alive_owner(sd)  # O(d)
        if live and not a.force:  # O(1)
            print(f"orchestrator: {state._abs(sd)} belongs to session {live[0]}, still running (pid {live[1]}); not taken over: {SECOND_LEAD}"
                  f"once that session has ended rerun this, or take it over anyway: sl orchestrator takeover --force --plan {state._abs(sd)}", file=sys.stderr)  # O(d)
            return 2  # O(1)
        if not state.bind(sd, force=True):  # O(b + d)
            print(NO_SESSION, file=sys.stderr)  # O(1)
            return 2  # O(1)
        if old and old != state.session_id():  # O(1)
            print(f"orchestrator: run {state._abs(sd)} taken over from session {old}; this session owns it now"
                  + (f"; session {live[0]} is still running (pid {live[1]})" if live else ""))  # O(d)
        else:  # O(1)
            print(f"orchestrator: session bound to {state._abs(sd)}; no other session owned it")  # O(d)
        return 0  # O(1)
    if a.cmd == "end":  # O(1)
        if a.plan and not Path(a.plan).exists():  # a removed worktree's path would walk up to another checkout | O(1)
            print(f"orchestrator: plan not found: {a.plan}; end before removing the worktree", file=sys.stderr)  # O(1)
            return 2  # O(1)
        other = state.live_owner(sd)  # O(d)
        live = alive_owner(sd)  # O(d)
        if live:  # O(1)
            print(f"orchestrator: {sd} belongs to session {live[0]}, still running (pid {live[1]}); not ended; end the run in that session, or once it has ended: sl orchestrator takeover --plan {sd}", file=sys.stderr)  # O(1)
            return 2  # O(1)
        if other:  # O(1)
            print(f"orchestrator: {sd} belongs to session {other}; not ended; take the run over first: sl orchestrator takeover --plan {sd}", file=sys.stderr)  # O(1)
            return 2  # O(1)
        print(end(sd, a.plan, a.outcome))  # O(files)
        drop_trees(sd)  # the run's trees end with it (#614) | O(T + folders)
        return 0  # O(1)
    if a.cmd in ("bind", "set", "approve"):  # bind first: it refuses another session's folder and brings a pending gate | O(1)
        try:  # O(1)
            bound = state.bind(sd, force=getattr(a, "force", False))  # O(b + d)
        except state.Owned:  # O(1)
            other = state.live_owner(sd) or state.owner(sd)  # O(d)
            live = alive_owner(sd)  # O(d)
            if live:  # O(1)
                print(f"orchestrator: {state._abs(sd)} belongs to session {live[0]}, still running (pid {live[1]}); not {word}: {SECOND_LEAD}pass --plan with your own worktree's plan, "
                      f"or once that session has ended: sl orchestrator takeover --plan {state._abs(sd)}", file=sys.stderr)  # O(d)
                return 2  # O(1)
            print(f"orchestrator: {state._abs(sd)} belongs to session {other}; pass --plan with your own worktree's plan, "
                  f"or take the run over: sl orchestrator takeover --plan {state._abs(sd)}", file=sys.stderr)  # O(d)
            return 2  # O(1)
        if a.cmd == "bind":  # O(1)
            if not bound:  # O(1)
                print(NO_SESSION, file=sys.stderr)  # O(1)
                return 2  # O(1)
            print(f"orchestrator: session bound to {state._abs(sd)}")  # O(d)
            return 0  # O(1)
    if a.cmd == "set":  # O(1)
        reopened = None  # O(1)
        try:  # a lead's run that `end` archived comes back before the previous state is read (#1626) | O(size)
            reopened = reopen(sd)  # O(size)
        except OSError as e:  # O(1)
            print(f"orchestrator: reopen failed: {e}", file=sys.stderr)  # O(1)
        if reopened:  # O(1)
            print(reopened)  # O(1)
        sid = state.session_id()  # O(1)
        prev = read_state(sd) or {}  # O(file)
        running = (sd / "stable.json").exists() or (sd / "pool.json").exists()  # a run in progress | O(1)
        first = prev.get("started") or prev.get("time")  # a run written before `started` existed has only `time` | O(1)
        keep = bool(first and (reopened or running or sid and prev.get("session") == sid))  # a later set of the same session or mid-run (takeover, no session id) keeps the run's first start | O(1)
        write_state(sd, {"mode": a.mode, "approved": a.mode == "ai", "by": a.by, "time": now(), "session": sid,
                         "started": first if keep else now()})  # O(1)
        if a.mode == "ai" and a.ruling:  # O(1)
            f = sd / "progress.md"  # O(1)
            with f.open("a", encoding="utf-8") as fh:  # O(1)
                fh.write(f"Ruling: {a.ruling}" + chr(10))  # O(1)
        try:  # O(1)
            import telemetry  # O(1)
            telemetry.emit("orchestrator", sd=sd, mode=a.mode, by=a.by)  # O(s)
        except BaseException:  # fail open  # noqa: BLE001 | O(1)
            pass  # O(1)
        print(summary_line(sd))  # O(1)
        return 0  # O(1)
    cur = read_state(sd)  # O(file)
    if a.cmd == "approve":  # O(1)
        if not cur or cur["mode"] != "human":  # O(1)
            print("orchestrator: approve applies to human mode only; run: sl orchestrator set human", file=sys.stderr)  # O(1)
            return 2  # O(1)
        if not a.review:  # a human orchestrator approves a written review plan, never a bare yes | O(1)
            print(NO_REVIEW, file=sys.stderr)  # O(1)
            return 2  # O(1)
        if a.review:  # O(1)
            rp = Path(a.review)  # O(1)
            if not rp.is_file():  # O(1)
                print(f"orchestrator: review plan not found: {a.review}", file=sys.stderr)  # O(1)
                return 2  # O(1)
            if not approving_reply(sd, rp.stat().st_mtime * 1000):  # a real human reply, written by the hook, after the plan | O(replies)
                print(NO_REPLY, file=sys.stderr)  # O(1)
                return 3  # O(1)
            cur.update(review_path=a.review.replace(chr(92), "/"), review_sha256=hashlib.sha256(rp.read_bytes()).hexdigest())  # O(size)
        cur.update(approved=True, approved_by=a.by, approved_time=now())  # O(1)
        write_state(sd, cur)  # O(1)
    print(summary_line(sd, review))  # O(1)
    return 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
