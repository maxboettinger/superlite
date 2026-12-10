#!/usr/bin/env python3
"""Live inputs of the plan forecast (#605): a project's test-run minutes and the machine's contention.

    project_tests(root, cfg)  minutes per fast and full run, where they came from, the build slots
    contention(root, cfg)     other live superlite runs, the full-suite lock, the factors

Test minutes, per mode: `run_min` in the test-cmd.json in effect (a positive number sets both modes, a dict sets `fast` and
`full`; a bad value is ignored; a user-level entry counts too), else the median `seconds=` of the newest `- tests fast|full`
ledger lines (runs that ran nothing do not count) in the repository's checkouts (`.superlite/progress.md` and
`.superlite/runs/*/progress.md`), when at least `history_min_runs` lines exist. `slots` is an int >= 1 or None.
Contention: other runs are session bindings with a live pid, a started run (`state.has_run`) outside `root` (this run's task
trees included) and a marker or ledger changed within `active_window_min`; two sessions of one run count once. The full-suite
lock (any toolchain's) counts when a live process outside `root` holds it. factor = max(1, (1 + others) / slots); full_factor = 1 +
full_wait_share x max(others, 1 when the lock is held). A live `.lockwait` note with "admission" outside `root` (a run waiting
at the machine's admission command) counts like a held lock (#659). Stdlib only; predict.py wraps every call, so a failure here never
breaks a prediction.
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core import state  # noqa: E402
from superlite.testing import runner_core, testcmd  # noqa: E402
from superlite.core import git as core_git  # noqa: E402

MARKERS = ("progress.md", "stable.json", "pool.json", "prime.md", "fleet.json")  # files whose mtime shows a run is active
SOURCES = {"test-cmd.json": "test-cmd.json", "user": "user test-cmd.json"}  # config_source label to the shown label


def _num(v: object) -> bool:  # a positive int or float, not a bool
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0


def config_minutes(config: dict[str, Any] | None) -> tuple[dict[str, Any], int | None]:  # ({mode: minutes}, slots) from a test-cmd.json dict
    mins: dict[str, Any] = {}
    slots = None
    if isinstance(config, dict):
        rm = config.get("run_min")
        if rm is not None and _num(rm):
            mins = {"fast": float(rm), "full": float(rm)}
        elif isinstance(rm, dict):
            mins = {m: float(rm[m]) for m in ("fast", "full") if _num(rm.get(m))}
        s = config.get("slots")
        if isinstance(s, int) and not isinstance(s, bool) and s >= 1:
            slots = s
    return mins, slots


def checkouts(root: Path) -> list[Path]:  # root first, then every worktree of the repository
    root = Path(root)
    out = [root.resolve()]
    try:
        code, text, _ = core_git.git(root, "worktree", "list", "--porcelain")
    except Exception:
        return out
    if code != 0:
        return out
    for line in text.splitlines():
        if line.startswith("worktree "):
            p = Path(line[len("worktree "):]).resolve()
            if p not in out:
                out.append(p)
    return out


def ledger_paths(root: Path, limit: int = 20) -> list[Path]:  # the newest ledgers of the checkouts
    found: list[Path] = []
    for co in checkouts(root):
        sd = co / ".superlite"
        for p in [sd / "progress.md", *sorted((sd / "runs").glob("*/progress.md"))]:
            if p.is_file() and p not in found:
                found.append(p)

    def mtime(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0

    found.sort(key=mtime, reverse=True)
    return found[:limit]


def ledger_minutes(paths: list[Path], keep: int = 50) -> dict[str, Any]:  # {"fast": [min...], "full": [min...]}, newest first
    out: dict[str, Any] = {"fast": [], "full": []}
    for p in paths:
        try:
            lines = Path(p).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            m = runner_core.TESTS.match(line)
            if not m or m.group(1) not in out or len(out[m.group(1)]) >= keep:
                continue
            if int(m.group(2)) + int(m.group(3)) > 0:
                out[m.group(1)].append(float(m.group(5)) / 60.0)
    return out


def project_tests(root: Path, cfg: dict[str, Any]) -> dict[str, Any]:  # minutes per mode, their source, the slots | when a mode lacks a config value
    cfg = cfg or {}
    config, source, _ = testcmd.config_source(Path(root))
    mins, slots = config_minutes(config) if source in SOURCES else ({}, None)
    label = SOURCES.get(source)
    out: dict[str, Any] = {"slots": slots}
    lacking = [m for m in ("fast", "full") if m not in mins]
    hist = ledger_minutes(ledger_paths(Path(root), int(cfg.get("history_files", 20))), int(cfg.get("history_keep", 50))) if lacking else {}
    need = int(cfg.get("history_min_runs", 3))
    res: dict[str, Any] = {}
    for m in ("fast", "full"):
        if m in mins:
            res[m] = (mins[m], label, 0)
        elif len(hist.get(m, [])) >= max(need, 1):
            res[m] = (round(statistics.median(hist[m]), 3), "history", len(hist[m]))
        else:
            res[m] = (None, None, 0)
    return {"fast_min": res["fast"][0], "full_min": res["full"][0], "fast_source": res["fast"][1], "full_source": res["full"][1],
            "fast_runs": res["fast"][2], "full_runs": res["full"][2], "slots": out["slots"]}


def is_alive(pid: object) -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False
    return True


def _inside(path: Path, root: Path) -> bool:  # path is root or below it
    return path == root or root in path.parents


def _newest(sd: Path) -> float:  # newest mtime of the run's marker files, 0 when none
    best = 0.0
    for name in MARKERS:
        try:
            best = max(best, (sd / name).stat().st_mtime)
        except OSError:
            continue
    return best


def other_runs(root: Path, window_min: float, now: float | None = None) -> int:  # live runs outside root, changed within the window
    sessions = state.home() / "sessions"
    now = time.time() if now is None else now
    root = Path(root).resolve()
    seen: set[Path] = set()
    try:
        entries = sorted(sessions.iterdir())
    except OSError:
        return 0
    for f in entries:
        try:
            if f.is_dir():
                continue
            lines = f.read_text(encoding="utf-8").splitlines()
            sd = Path(lines[0].strip())
            pid = int(lines[1].strip())
            if not sd.is_absolute() or not sd.is_dir():
                continue
            sd = sd.resolve()
        except (OSError, ValueError, IndexError):
            continue
        if sd in seen or not is_alive(pid) or not state.has_run(sd) or _inside(sd, root):
            continue
        if now - _newest(sd) <= window_min * 60.0:
            seen.add(sd)
    return len(seen)


def _run_folders(root: Path) -> list[Path]:  # run folders outside root: session bindings, then the checkouts' .superlite
    mine = Path(root).resolve()
    cands: list[Path] = []
    try:
        entries = sorted((state.home() / "sessions").iterdir())
    except OSError:
        entries = []
    for f in entries:
        try:
            if f.is_dir():
                continue
            cands.append(Path(f.read_text(encoding="utf-8").splitlines()[0].strip()))
        except (OSError, ValueError, IndexError):
            continue
    cands.extend(c / ".superlite" for c in checkouts(mine))
    out: list[Path] = []
    for c in cands:
        try:
            if not c.is_absolute() or not c.is_dir():
                continue
            c = c.resolve()
        except (OSError, ValueError):
            continue
        if c not in out and not _inside(c, mine):
            out.append(c)
    return out


def admission_waiting(root: Path) -> bool:  # a live run outside root waits at an admission command (#659)
    for folder in _run_folders(root):
        try:
            notes = sorted(folder.glob("test-summary*.lockwait"))
        except OSError:
            continue
        for n in notes:
            try:
                data = json.loads(n.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and isinstance(data.get("admission"), str) and is_alive(data.get("pid")):
                return True
    return False


def full_lock_held(root: Path) -> bool:  # a live process outside root holds any toolchain's full-suite lock, or one waits at admission
    mine = Path(root).resolve()
    try:
        locks = sorted(runner_core.full_lock_path("x").parent.glob("full-suite-*.lock"))
    except OSError:
        return admission_waiting(mine)
    for lock in locks:
        info = runner_core.lock_holder(lock)
        if not info or not is_alive(info.get("pid")):
            continue
        where = info.get("root")
        if not isinstance(where, str) or not where or not _inside(Path(where).resolve(), mine):
            return True
    return admission_waiting(mine)


def contention(root: Path, cfg: dict[str, Any], slots: int | None = None) -> dict[str, Any]:  # others, lock, factors
    cfg = cfg or {}
    if not (isinstance(slots, int) and not isinstance(slots, bool) and slots >= 1):
        slots = max(1, int(cfg.get("slots", 2)))
    others = other_runs(Path(root), float(cfg.get("active_window_min", 120)))
    lock = full_lock_held(Path(root))
    share = float(cfg.get("full_wait_share", 0.5))
    return {"others": others, "full_lock": lock, "slots": slots,
            "factor": round(max(1, (1 + others) / slots), 3),
            "full_factor": round(1 + share * max(others, 1 if lock else 0), 3)}
