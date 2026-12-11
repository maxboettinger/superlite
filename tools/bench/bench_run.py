"""Run loop of `sl bench run`: picks the tasks, holds the manifest and machine locks, runs each open slot, appends every attempt (design sections 6 and 7)."""
from __future__ import annotations
from collections.abc import Callable
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, IO
import json
import os
import shutil
import sys
import time
import uuid

from tools.bench import bench_trial
from superlite.fleet import cli as fleet  # noqa: E402
from superlite.testing import full_queue  # noqa: E402
from superlite.core import jsonfile  # noqa: E402
from tools.bench.bench_record import RunManifest  # noqa: E402

try:
    import fcntl
except ImportError:
    fcntl = None

POLL = 0.5  # seconds between tries for the machine lock
MAX_ATTEMPTS = 2  # attempts one invocation gives an open slot


def select_tasks(plugin: Path, request: dict[str, Any]) -> list[Path]:  # the task folders a request names, in folder-name order
    root = Path(plugin) / "bench" / "capabilities" / "tasks"
    if request.get("task"):
        one = root / str(request["task"])
        return [one] if (one / "task.json").is_file() else []
    tiers = {"light", "heavy"} if request.get("tier") == "release" else {str(request.get("tier"))}
    return [d for d in sorted(root.iterdir()) if jsonfile.read_object(d / "task.json").get("tier") in tiers] if root.is_dir() else []


def _try_lock(path: Path) -> IO[Any] | None:  # a non-blocking exclusive flock on path; None when another process holds it
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a")
    if fcntl is not None:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return None
    return f


def _records(home: Path, run_id: str) -> list[dict[str, Any]]:  # the ledger lines of one run
    path = home / "bench" / "trials.jsonl"
    out: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return out
    for line in text.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("run_id") == run_id:
            out.append(d)
    return out


def _open_slots(tasks: list[Path], reps: int, records: list[dict[str, Any]]) -> list[tuple[str, int, int]]:  # (task, repeat, next attempt) of slots with no valid trial
    done = {(r.get("task"), r.get("repeat")) for r in records if r.get("outcome", {}).get("status") != "invalid"}
    last: dict[tuple[Any, Any], int] = {}
    for r in records:
        key = (r.get("task"), r.get("repeat"))
        last[key] = max(last.get(key, 0), int(r.get("attempt") or 0))
    return [(t.name, n, last.get((t.name, n), 0) + 1) for t in tasks for n in range(1, reps + 1) if (t.name, n) not in done]


def _find_resume(home: Path, request: dict[str, Any], stamps: dict[str, Any], tasks: list[Path]) -> tuple[str, IO[Any]] | None:  # the latest matching incomplete unlocked run
    if request.get("tier") != "release" or any(s.get("dirty") for s in stamps.values()):
        return None
    runs = home / "bench" / "runs"
    for path in sorted(runs.glob("*.json"), reverse=True) if runs.is_dir() else []:
        try:
            man = RunManifest.from_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError):
            continue
        if man.request != request or man.stamp != stamps:
            continue
        lock = _try_lock(runs / f"{path.stem}.lock")
        if lock is None:
            continue
        if _open_slots(tasks, int(request.get("reps") or 1), _records(home, path.stem)):
            return path.stem, lock
        lock.close()
        return None  # the latest matching run is complete
    return None


def _wait_turn(home: Path, entry: dict[str, Any]) -> IO[Any]:  # join the arrival queue and flock bench/lock when first
    lock = home / "bench" / "lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    f = open(lock, "a")
    told = False
    try:
        while True:
            entry["seen"] = time.time()
            try:
                snap = full_queue.join(lock, entry)
            except OSError:  # an unwritable queue never blocks the run
                snap = {"place": 1}
            if snap["place"] == 1:
                if fcntl is None:
                    return f
                try:
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return f
                except OSError:
                    pass
            if not told:
                told = True
                print("bench: waiting for the machine lock (one trial at a time)", file=sys.stderr, flush=True)
            time.sleep(POLL)
    except BaseException:
        f.close()
        full_queue.leave(lock, entry["id"])
        raise


def run(request: dict[str, Any], home: Path, plugin: Path, resume: bool, trial: Callable[..., Any] = bench_trial.run_trial,
        pick: Callable[..., tuple[str, str, str]] = fleet.choose_account, on_start: Callable[[str], None] | None = None,
        stamp: Callable[[Path, Path], dict[str, Any]] = bench_trial.stamp) -> tuple[int, str | None]:
    """Run the open slots of `request` and return (exit code, run id): 0 completed, 2 configuration error, 3 cannot start, 130 stopped."""
    home, plugin = Path(home), Path(plugin)
    if trial is bench_trial.run_trial and shutil.which("claude") is None:
        print("bench: `claude` is not on PATH", file=sys.stderr)
        return 3, None
    tasks = select_tasks(plugin, request)
    if not tasks:
        print(f"bench: no task matches {json.dumps(request, sort_keys=True)}", file=sys.stderr)
        return 2, None
    reps = int(request.get("reps") or 1)
    stamps = {t.name: stamp(plugin, t) for t in tasks}
    found = _find_resume(home, request, stamps, tasks) if resume else None
    if found:
        run_id, mlock = found
    else:
        run_id = time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:4]
        mlock = _try_lock(home / "bench" / "runs" / f"{run_id}.lock")
        jsonfile.write_atomic(home / "bench" / "runs" / f"{run_id}.json", RunManifest(request, stamps).to_json())
    try:
        if on_start is not None:
            on_start(run_id)
        runs = home / "bench" / "runs" / run_id
        ledger = home / "bench" / "trials.jsonl"
        entry: dict[str, Any] = {"id": uuid.uuid4().hex, "pid": os.getpid(), "task": run_id, "time": time.time(), "seen": time.time()}
        slots = _open_slots(tasks, reps, _records(home, run_id))
        by_name = {t.name: t for t in tasks}
        try:
            for name, repeat, first in slots:
                failed: list[str] = []
                for attempt in range(first, first + MAX_ATTEMPTS):
                    lock = _wait_turn(home, entry)
                    try:
                        try:
                            with redirect_stdout(sys.stderr):
                                acct = pick(runs, None, os.environ, avoid=list(failed) or None)
                        except SystemExit as err:
                            print(f"bench: no account available; {len(slots)} slots were open, resume continues", file=sys.stderr)
                            return (int(err.code) if isinstance(err.code, int) and err.code else 3), run_id
                        print(f"bench: {name} repeat {repeat} attempt {attempt} on account {acct[0]}", file=sys.stderr, flush=True)
                        rec = trial(by_name[name], (name, repeat, attempt), run_id, plugin, (acct[0], acct[1]))
                        ledger.parent.mkdir(parents=True, exist_ok=True)
                        with open(ledger, "a", encoding="utf-8") as f:
                            f.write(rec.to_json() + "\n")
                    finally:
                        lock.close()
                        full_queue.leave(home / "bench" / "lock", entry["id"])
                    if rec.status != "invalid":
                        break
                    failed.append(acct[0])
        except KeyboardInterrupt:
            print(f"bench: stopped; resume continues run {run_id}", file=sys.stderr)
            return 130, run_id
        return 0, run_id
    finally:
        if mlock is not None:
            mlock.close()
