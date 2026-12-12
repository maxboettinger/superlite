"""The fleet's wire to a worker: the send (prompt, delivery judgment, busy mark), stop records, pane titles, the task message and T3 thread states (W3-B, from fleet_io and fleet_t3, which re-export every name).

Below every other fleet module: it imports no fleet module but fleet_state and the backend registry (worker_backend).
"""
from __future__ import annotations

import contextlib
import json
import re
import shlex
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from contextlib import AbstractContextManager

from superlite.fleet import state as fs  # noqa: E402
from superlite.backends import herdr as hc  # noqa: E402
from superlite.workflow import plan_tools as pt  # noqa: E402
from superlite.orchestrator import pool  # noqa: E402
from superlite.core import state  # noqa: E402,F401
from superlite.workflow import task as taskmod  # noqa: E402
from superlite.testing import testcmd  # noqa: E402
from superlite.fleet import worker_backend as wb  # noqa: E402
from superlite.core.proc import now_ms  # noqa: E402 | wall-clock ms; tests swap this module's name
from superlite.core.stores.fleet import own_stop  # noqa: E402

SLOW_MSG = "timed out waiting for app response"  # a Herdr reply that came late; the prompt may still have landed


STALLED = "agent_prompt_stalled"  # the one Herdr prompt error a second send can fix


STATUS_LINE = "Status: DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED"


SETTLE_MS = 10000  # a stop record must appear within this long after the state change


DELIVERY_MS = 3000  # the pause between the two state reads that judge a timed-out send (#1293)


TOOK_MS = 10000  # a fresh one-turn worker is given this long to start or finish a turn after its brief


def sleep(s: float) -> None:
    time.sleep(s)


DEST_RE = re.compile(r"""--?destination[ =]+(?:'([^']*)'|"([^"]*)"|([^\s'"`,;.)]+(?:\.[^\s'"`,;.)]+)*))""")  # a destination flag and its value, quoted or bare


def named_destinations(text: str | None) -> list[str]:  # the destinations TEXT names after -destination / --destination, deduped in order
    return list(dict.fromkeys(next(g for g in m.groups() if g is not None) for m in DEST_RE.finditer(text or "")))


RUN_ITEM = re.compile(r"^\s*\d+\s+run\b:?\s*(.+)$", re.I)  # a Steps item that runs something


PATH_ITEM = re.compile(r"[\w./\\-]+\.\w+")  # a run item that is a file path, not a class or test name


def steps_runs(steps: str | None) -> list[str]:  # what a task's Steps line runs beyond its FAIL/PASS runs, deduped in order
    out: list[str] = []
    for item in (steps or "").split(","):
        m = RUN_ITEM.match(item)
        x: str = m.group(1).replace("`", "").strip() if m else ""
        if x and not re.match(r"(?i)(fail|pass)\b", x) and x not in out:
            out.append(x)
    return out


def claimed_files(ledger: str | Path, tasks: Sequence[str]) -> list[str]:  # the files the run's ledger rules to TASKS (`Ruling: Tn also commits F - why`), ledger order
    from superlite.workflow import commit_task as ct  # noqa: E402 | lazy
    return [f for f, t in ct.also_owned(ledger).items() if t in tasks]


CLAIMED_NOTE = "(ruled to this task in the run's ledger by commit_task --claim or --also; commit_task commits them with this task)"


def task_message(plan: str | Path, tasks: list[str], sl_path: str | Path, superlite_root: str | Path, tier: str = "sonnet", ledger: str | Path | None = None) -> str:
    plan = Path(plan).resolve()
    pl = pt.Plan.load(str(plan))
    mine = [pl.by_id[t] for t in tasks]
    ids = ", ".join(tasks)
    owns = [o for t in mine for o in t.owns]
    also = list(dict.fromkeys(f for t in mine if not t.repo for f in taskmod.also_touches(t) if f not in owns))  # Also-touches files, editable
    claimed = [f for f in claimed_files(ledger, tasks) if f not in owns and f not in also] if ledger else []
    others = list(dict.fromkeys(o for t in pl.tasks if t.id not in tasks for o in t.owns if o not in owns and o not in also and o not in claimed))  # own files are never off limits, repeats dropped
    ext = mine[0].repo if len(mine) == 1 else None  # dispatch never batches an external task
    root_line = [] if ext else [f"ROOT={pt.stable_root(str(plan)).resolve().as_posix()}"]  # the run root, as build_prime.with_root writes it
    out = [f"# Task{'s' if len(tasks) > 1 else ''} {ids}", "", f"SUPERLITE={superlite_root}", f"PLAN={plan}", *root_line, f"sl (type it literally in every command): {sl_path}"]
    if tier == "haiku":
        out += ["", "Your task text:", ""] + [taskmod.render(pl, t) for t in tasks]
    else:
        out += ["Your task text: " + " and ".join(f"`{sl_path} task {t} --plan {plan}`" for t in tasks)]
    own_line = f"Owns (relative to the task's tree of {ext['root']}): {', '.join(mine[0].written_owns)}" if ext else f"Owns: {', '.join(owns)}"
    dont = "Do not touch: (nothing else is owned)" if not others else f"Do not touch: {', '.join(others)}" if tier == "haiku" else f"Do not touch: any other file ({len(others)} files belong to other tasks; the prime's task list names their owners)"
    out += [own_line] + ([taskmod.also_line(also)] if also else []) + ([f"Also edit (claimed): {', '.join(claimed)} {CLAIMED_NOTE}"] if claimed else []) + [dont]
    cmds = {t.id: testcmd.task_command(t.field_text("tests")) for t in mine} if not ext else {}
    tail = ", then run the printed `wait:` line in the foreground."

    def line(ts: object, tid: str, tests: list[str], build: bool, code: bool) -> str | None:
        c = cmds.get(tid)
        t = pl.by_id[tid]
        dest = "".join(f" --destination {shlex.quote(d)}" for d in named_destinations(t.field_text("steps") + " " + t.field_text("notes")))
        if c:
            return f"`{sl_path} run_tests --task {tid} --background` (runs its **Tests:** cmd=`{c}`)" + tail
        if build:
            return f"`{sl_path} run_tests --full --task {tid}{dest} --background` (Tests: build, a build check)" + tail
        if not code:
            return None
        return f"`{sl_path} run_tests --fast {' '.join(tests)} --task {tid}{dest} --background` (or `{sl_path} run_tests --affected --task {tid}{dest} --background`, which picks the tests your change touches)" + tail
    if ext:
        out += [f"Verify: `{sl_path} plan_tools external {tasks[0]} --plan {plan} --test` (its **Repo test:** command in the task's tree), not run_tests."]
    else:
        for t in mine:
            tt = testcmd.verify_paths(t.owns)
            runs = steps_runs(t.field_text("steps"))
            fast = not cmds.get(t.id) and t.features.get("tests") != "build" and bool(tt)  # only the --fast form takes path items
            paths = [x for x in runs if PATH_ITEM.fullmatch(x) and testcmd.verify_paths([x]) == [x] and x not in tt] if fast else []
            ln = line(None, t.id, tt + paths, t.features.get("tests") == "build", bool(tt))
            out += [("Verify: " if len(mine) == 1 else f"Verify {t.id}: ") + (ln or "no test command (no code file in Owns); check that each owned file exists and says what the task asks.")]
            rest = [x for x in runs if x not in paths and not (fast and x in tt)]
            if rest:
                out += [f"Steps also run{'' if len(mine) == 1 else ' ' + t.id}: {', '.join(rest)}; run each before you report DONE (the Verify line does not cover them)."]
        if len(mine) > 1:
            out += ["Batch: run each task's Verify command on its own (the red run too), never one run_tests for several tasks; a `--task Tn` run may use Tn's own tree, which holds Tn's files but not another member's unfinished ones, so each task's change must work without the other's. Report each task's red run on its own line, `Red run Tn: <summary line>`, and give the json block's `red` as an object keyed by task id."]
    out += ["", f"Reply in at most 200 words, starting with `{STATUS_LINE}` (pick one), then files changed, the test command and its result line, and open questions."]
    return "\n".join(out) + "\n"


def _stops(sd: str | Path) -> list[dict[str, Any]]:  # the stop records of metrics.jsonl in file order
    try:
        lines = (Path(sd) / "metrics.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("ev") == "stop" and isinstance(e.get("t"), int):
            out.append(e)
    return out


def stop_dir(w: dict[str, Any]) -> Path | None:  # the folder worker record W's stop hook writes to: its state_dir, else the run its launch env names (#1444)
    own = w.get("state_dir")
    return Path(own) if own else run_of(w)


def latest_stop(sd: str | Path, wid: str, after_ms: float, stops: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:  # the newest own stop record of WID at or after AFTER_MS; STOPS is a pre-read _stops list
    try:
        worker = fs.load(Path(sd))["workers"].get(wid)  # read once
    except (OSError, ValueError, KeyError):
        worker = None
    own = stop_dir(worker or {})  # the folder its stop hook writes to (#580, #1444)
    other = own is not None and own.resolve() != Path(sd).resolve()
    sources: list[list[dict[str, Any]] | None] = [_stops(own)] if other else []
    if not other or not (worker or {}).get("state_dir"):  # a folder only the launch env names falls back to SD (#1444)
        sources.append(None)  # None: SD's own records, read only when needed
    for records in sources:
        if records is None:
            records = _stops(sd) if stops is None else stops
        found = None
        for e in records:
            if e.get("agent_id") == wid and e["t"] >= after_ms and (found is None or e["t"] >= found["t"]) and own_stop(e, worker if (worker or {}).get("role") == "lead" else None):
                found = e
        if found is not None:
            return found
    return None


def machine_of(sd: str | Path, wid: str) -> str | None:  # the saved Herdr machine WID runs on; None for a local or unknown worker
    try:
        machine = fs.load(Path(sd))["workers"].get(wid, {}).get("machine")
        return str(machine) if machine else None
    except (OSError, ValueError, KeyError):
        return None


def _on(machine: str | None) -> AbstractContextManager[object]:  # Herdr calls inside route to MACHINE; a local worker needs no routing
    return hc.on(machine) if machine else contextlib.nullcontext()


def pane_title(sd: str | Path, wid: str, label: str, status: str = "") -> str:  # `<full name of label> <worker> [status]`; a lead is named by its worktree, an unknown worker by the run
    w = fs.load(Path(sd))["workers"].get(wid) or {}
    root = Path(w["worktree"]) if w.get("worktree") else None
    return " ".join(x for x in (fs.full_name(sd, label, root), wid, status) if x)


def pane_label(sd: str | Path, wid: str, text: str, timeout_ms: int | None = None) -> bool:  # rename the worker's Herdr pane; a Herdr failure or an unknown worker never matters, a wrong verb or a missing hc.call does
    try:
        w = fs.load(Path(sd))["workers"][wid]
        if wb.of_worker(w) != "herdr":  # a T3 thread has no pane: its backend names the thread
            return wb.for_worker(w, hc).label(Path(sd), wid, text, timeout_ms)
        pane = w["pane_id"]
        args = ["pane", "rename", pane, text]
        with _on(machine_of(sd, wid)):
            hc.call(args) if timeout_ms is None else hc.call(args, timeout_ms=timeout_ms)  # a caller's default timeout stays hc's own
        return True
    except (hc.HerdrError, KeyError):
        return False


def waiting_bg(rec: dict[str, Any] | None) -> bool:  # True for a stop record of a turn that ended while the worker's own background work runs (#1180)
    return bool(rec) and rec.get("bg") is True


def _prompt(name: str, msg: str, judge: Callable[[], str] | None = None) -> None:  # prompt NAME; one resend after a stall or a slow reply that did not land; JUDGE() names a slow send's delivery, else a working agent counts as landed
    try:
        hc.prompt(name, msg, ["working"], 15000)
        return
    except hc.HerdrError as e:
        code, text = getattr(e, "code", ""), str(getattr(e, "message", "") or e)
        if code == STALLED:
            pass
        elif SLOW_MSG not in text:
            raise
        elif judge is None:
            try:
                state = hc.agent_state(name)
            except hc.HerdrError:
                state = None
            if state == "working":  # the prompt landed
                return
        else:
            word = judge()
            if word == "queued":
                return
            if word != "not delivered":
                e.delivery = word  # judged: the caller does not judge again
                raise
    hc.prompt(name, msg, ["working"], 15000)  # resent once; a second failure propagates


def _timed_out(e: hc.HerdrError) -> bool:  # a Herdr error after which the prompt may still have landed
    late: bool = getattr(e, "code", "") == "timeout" or "timed out" in str(getattr(e, "message", "") or e)
    return late


def delivery(sd: str | Path, wid: str, name: str, msg: str, sent: int, was_busy: bool = False) -> str:  # whether a timed-out send of MSG at SENT landed: "queued", "not delivered" or "unknown"; WAS_BUSY: a working agent proves nothing (#1293)
    states = []
    for again in (False, True):
        if again:
            sleep(DELIVERY_MS / 1000)
        if latest_stop(sd, wid, sent) is not None:
            return "unknown" if was_busy else "queued"  # a busy worker's stop record may end the earlier turn
        try:
            now = hc.agent_state(name)
        except hc.HerdrError:
            now = None
        if now == "working" and not was_busy:
            return "queued"
        states.append(now)
    if any(x not in ("idle", "done") for x in states):
        return "unknown"
    try:
        screen = hc.read_screen(name)
    except hc.HerdrError:
        return "unknown"
    return "unknown" if " ".join(msg.split())[:40] in " ".join(screen.split()) else "not delivered"


def _say_delivery(wid: str, label: str, word: str, why: str, claimed: bool = True) -> None:  # the one stderr line of a judged send; CLAIMED: a repeat of LABEL is refused
    tail = "; not resent" if word == "queued" else f"; a resend of {label} is refused until {wid} reports or sl fleet stop {wid}" if word == "unknown" and claimed else ""
    print(f"{wid} {label} {'delivery unknown' if word == 'unknown' else word} (Herdr: {why}){tail}", file=sys.stderr)


def _deliver(sd: str | Path, wid: str, label: str, name: str, msg: str, sent: int, was_busy: bool = False, claimed: bool = True) -> None:  # prompt NAME, judging a timed-out send once: returns when it counts as sent, else raises with `.delivery` set
    def judge(why: str = SLOW_MSG) -> str:
        word = delivery(sd, wid, name, msg, sent, was_busy)
        _say_delivery(wid, label, word, why, claimed)
        return word

    try:
        _prompt(name, msg, judge)
    except hc.HerdrError as e:
        if getattr(e, "delivery", None) or not _timed_out(e):
            raise
        e.delivery = judge(str(getattr(e, "message", "") or e))
        if e.delivery != "queued":
            raise


_KEEP: object = object()  # sentinel: omit declared_output on restore to keep the worker's existing value (#2002)


def _busy(sd: str | Path, wid: str, label: str, sent: int, brief: str | None = None, declared_output: object = _KEEP) -> None:  # worker busy on LABEL since SENT, in the pool too (a worker the pool lacks is fine); BRIEF is remembered for a respawn
    pp = Path(sd) / "pool.json"
    with fs.locked(sd):  # serialise the fleet.json and pool.json read-change-save
        data = fs.load(sd)
        if wid not in data["workers"]:
            raise KeyError(wid)
        upd: dict[str, Any] = {"state": "busy", "task": label, "sent": sent, "brief": brief}
        if declared_output is not _KEEP:
            upd["declared_output"] = declared_output
        data["workers"][wid].update(upd)
        data["workers"][wid].pop("pending", None)  # the send landed (#1293)
        fs.save(sd, data)
        if pp.exists():
            pdata = pool.load(pp)
            try:
                pool.busy(pdata, wid, label, sent)
                pool.save(pp, pdata)
            except KeyError:  # a worker the pool does not know
                pass


def took_brief(sd: str | Path, wid: str, name: str, sent_ms: int) -> bool:  # False when the pane went idle after the send with no turn of its own; a failed wait counts as taken
    try:
        hc.wait_state(name, ["idle", "done"], TOOK_MS)
    except hc.HerdrError:  # a timeout means it is still working
        return True
    end = now_ms() + SETTLE_MS  # a stop record can lag the state change by up to SETTLE_MS
    while True:
        if latest_stop(sd, wid, sent_ms) is not None:
            return True
        if now_ms() >= end:
            return False
        sleep(0.5)


def run_of(w: dict[str, Any]) -> Path | None:  # the run folder a worker record belongs to, None when the record names none (#1164)
    env = (w.get("launch") or {}).get("env") or {}
    if w.get("machine") and w.get("state_dir") and Path(w["state_dir"]).parent.name == "remote":  # a remote record: state_dir is <run>/remote/<wid>
        return Path(w["state_dir"]).parent.parent
    d = env.get("SUPERLITE_FLEET_PARENT_DIR") or env.get("SUPERLITE_STATE_DIR") or w.get("state_dir")  # a lead's workers belong to its parent run
    return Path(d) if d else None


STOP_LINE = "t3-stop: call t3_thread_interrupt threadId={thread} stop=true"


_WORKING = frozenset({"preparing", "queued", "starting", "running"})


_IDLE = frozenset({"idle", "completed", "interrupted"})


def map_status(row: Mapping[str, Any]) -> str:  # the fleet state of one thread row: working, idle or blocked
    status = row.get("status")
    if status in _WORKING:
        return "working"
    if status == "waiting":
        return "working" if row.get("pendingBackgroundTasks") else "blocked"
    return "idle" if status in _IDLE else "blocked"
