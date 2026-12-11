#!/usr/bin/env python3
"""Release command: minor and major bumps through `sl release`.

`release.py minor|major [--dry-run] [--no-golden] [--accept-flags] [--bench-run ID] [--machine M] [--root R]`. Order: preflight (with claude plugin
validate --strict .), scoreboard, bench, golden run, then bump, validate, commit, tag, push, GitHub release, stable. Exit
codes: 0 released or dry run fine, 1 golden red, 2 refused (also machine busy: a golden case did not start and none is
red), 3 a step failed after the bump, 4 scoreboard flags need --accept-flags, 130 stopped by Ctrl-C, SIGTERM or SIGHUP
during the golden run (nothing is released). The bench step also refuses with 2 (runner cannot start, trial set incomplete,
another revision), exits 4 on an alarm unless --accept-flags comes with --bench-run ID, and exits 130 on Ctrl-C. Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path

from tools.golden import golden  # noqa: E402
from tools.golden import golden_case  # noqa: E402
from superlite.metrics import cost as batch_cost  # noqa: E402
from superlite.gitops import release_tag  # noqa: E402
from superlite.reporting import scoreboard  # noqa: E402
from superlite.gitops import ship_lock  # noqa: E402

LEVEL_CASES = {"minor": ("small", "typical"), "major": ("small", "typical", "large")}
WORKER_MSG = "release runs only in Max's own session, never in a lead or worker"
GIT_ENV = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
VALIDATE = ["claude", "plugin", "validate", "--strict", "."]


def _sl(root: Path) -> str:
    """The launcher of the release checkout: bench.py takes its plugin, git state and baseline path from the checkout it sits in."""
    return str(root / "skills" / "subagent-driven-development" / "scripts" / "sl")
VALIDATE_TIMEOUT = 300  # seconds, preflight only: a hung claude refuses instead of holding the release


def _run(cmd: list[str], cwd: str | Path | None = None, timeout: float | None = None, live: bool = False) -> tuple[int, str]:
    """Run one external command; return (exit code, output). A missing binary is 127.
    `live` captures stdout only and lets stderr through to the caller; the stdout comes back for every exit code."""
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV}
    try:
        if live:
            p = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, text=True, timeout=timeout)
            return p.returncode, p.stdout
        p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return 127, f"{cmd[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, f"{cmd[0]}: timed out"
    return p.returncode, p.stdout if p.returncode == 0 else p.stdout + p.stderr


def _ver(v: str) -> tuple[int, ...]:
    if not re.fullmatch(r"\d+\.\d+\.\d+", v):
        raise ValueError(f"bad version {v!r}")
    return tuple(int(x) for x in v.split("."))


def next_version(cur: str, level: str) -> str:
    x, y, z = _ver(cur)
    if level == "minor":
        return f"{x}.{y + 1}.0"
    if level == "major":
        return f"{x + 1}.0.0"
    if level == "patch":
        return f"{x}.{y}.{z + 1}"
    raise ValueError(f"bad level {level!r}")


def _branch(root: Path) -> str:
    rc, out = _run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd=root)
    out = out.strip()
    return out[len("origin/"):] if rc == 0 and out.startswith("origin/") and len(out) > 7 else "main"


def preflight(root: Path, env: Mapping[str, str]) -> list[str]:
    """Return the reasons a release must not start (empty list: clear)."""
    if env.get("SUPERLITE_FLEET_WORKER"):
        return [WORKER_MSG]
    b = _branch(root)
    out: list[str] = []
    rc, cur = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root)
    if rc != 0 or cur.strip() != b:
        out.append(f"not on {b} (on {cur.strip() or '?'})")
    rc, st = _run(["git", "status", "--porcelain"], cwd=root)
    if rc != 0:
        out.append("git status failed")
    out += [f"uncommitted: {ln[3:]}" for ln in st.splitlines() if ln.strip()]
    if _run(["git", "fetch", "origin"], cwd=root)[0] != 0:
        out.append("git fetch origin failed")
        return out
    rc, cnt = _run(["git", "rev-list", "--left-right", "--count", f"HEAD...origin/{b}"], cwd=root)
    parts = cnt.split()
    if rc != 0 or len(parts) != 2 or not all(p.isdigit() for p in parts):
        out.append(f"cannot compare {b} with origin/{b}")
    else:
        if int(parts[1]):
            out.append(f"{b} is behind origin/{b}")
        if int(parts[0]):
            out.append(f"{b} is ahead of origin/{b}")
    return out


def _moved(root: Path, b: str) -> str:
    """Fetch again and return why the tree is no longer level with origin ('' when level)."""
    if _run(["git", "fetch", "origin"], cwd=root)[0] != 0:
        return "git fetch origin failed"
    rc, cnt = _run(["git", "rev-list", "--left-right", "--count", f"HEAD...origin/{b}"], cwd=root)
    parts = cnt.split()
    if rc != 0 or len(parts) != 2 or not all(p.isdigit() for p in parts):
        return f"cannot compare {b} with origin/{b}"
    return f"{b} moved during the golden run; pull and run again" if any(int(p) for p in parts) else ""


def _current_version(root: Path) -> str:
    cfg = json.loads((root / ".version-bump.json").read_text(encoding="utf-8"))
    ent = next(e for e in cfg["files"] if e["path"].endswith(".json"))
    node = json.loads((root / ent["path"]).read_text(encoding="utf-8"))
    for k in ent["field"].split("."):
        node = node[int(k)] if isinstance(node, list) else node[k]
    return str(node)


def _notes_start(root: Path, tags: list[str], new: str) -> str | None:
    """Tag the generated notes start at (#1042): the newest tag below `new` that `sl release` made
    (its commit subject is `Release vX.Y.0`), else the newest vX.Y.Z tag below `new`, else None."""
    below = []
    for t in tags:
        m = re.fullmatch(r"v(\d+\.\d+\.\d+)", t)
        if m and _ver(m.group(1)) < _ver(new):
            below.append(m.group(1))
    below.sort(key=_ver, reverse=True)
    for x in below:  # one git call per X.Y.0 candidate, newest first
        if _ver(x)[2] == 0:
            rc, subj = _run(["git", "log", "-1", "--format=%s", f"refs/tags/v{x}"], cwd=root)
            if rc == 0 and subj.strip() == f"Release v{x}":
                return f"v{x}"
    return f"v{below[0]}" if below else None


def _err(msg: str) -> None:
    print(msg, file=sys.stderr)


def _findings(out: str) -> list[str]:
    """The lines of a failed validate worth printing: those before `Provides:` plus the last one, else the first 40."""
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    if "Provides:" not in lines:
        return lines[:40]
    i = lines.index("Provides:")
    return lines[:i] + (lines[-1:] if i < len(lines) - 1 else [])


def validate(root: Path) -> str:
    """Preflight validate (#1253): '' when it passed or `claude` is missing, else the refusal text."""
    rc, out = _run(VALIDATE, cwd=root, timeout=VALIDATE_TIMEOUT)
    if rc == 0:
        return ""
    if rc == 127:
        _err("preflight validate: skipped (claude not found)")
        return ""
    found = "".join(f"\n  {ln}" for ln in _findings(out))
    return f"claude plugin validate --strict . failed (exit {rc}):{found or ' no output'}"


def _golden(root: Path, level: str, machine: str | None = None) -> int:
    want = LEVEL_CASES[level]
    have = {c["id"]: c for c in golden_case.cases(root)}
    missing = [i for i in want if i not in have]
    if missing:
        _err(f"golden case missing: {', '.join(missing)}")
        return 2
    out = golden.results_file(root)
    try:
        picked = [have[i] for i in want]
        rows = golden.run(picked, root, out, machine=machine) if machine else golden.run(picked, root, out)
    except KeyboardInterrupt:
        _err("golden run stopped: its leads and workers are stopped, nothing is released")
        return 130
    except Exception as e:  # noqa: BLE001
        _err(f"golden run failed: {e}")
        return 1
    final = {r.get("case"): r for r in rows}  # the last attempt per case decides (a rerun may pass)
    idle = [r for r in final.values() if not r.get("started", True)]  # no slot: the lead never ran
    bad = [r for r in final.values() if r.get("started", True) and not r.get("passed")]
    for r in final.values():
        if not r.get("started", True):
            why = str((r.get("why") or [""])[0]).partition("\n")[0]
            _err(f"golden {r.get('case')} NOT RUN: {why}".rstrip())
        elif not r.get("passed"):
            _err(f"golden {r.get('case')} red: {'; '.join(r.get('why') or [])}")
            for line in golden.question_lines(r):
                _err(line)
    if bad or any(i not in final for i in want):
        if not bad:
            _err("golden run returned too few rows")
        return 1
    if idle:
        _err("machine busy: retry sl release when a slot is free")
        return 2
    return 0


def _bench(root: Path, dry: bool, bench_run: str | None, accept: bool) -> tuple[int, str | None]:
    """The bench step: run (or reuse) the release trial set, then gate it. Returns (exit code, run id); 0 passes, 4 alarm, 2 refused, 130 stopped.
    `dry` writes nothing here either way: the baseline is recorded only in `_publish`."""
    run_id = bench_run
    try:
        if run_id is None:
            rc, out = _run([_sl(root), "bench", "run", "--tier", "release", "--reps", "3", "--resume"], cwd=root, live=True)
            if rc == 130:
                _err("bench run stopped: nothing is released; `sl release` resumes at the open slots")
                return 130, None
            last = out.strip().splitlines()[-1] if out.strip() else ""
            if rc != 0 or not last.startswith("run_id="):
                _err(f"refused: sl bench run exited {rc}" + ("" if last.startswith("run_id=") else "; no run id printed") + "; rerun sl release to resume")
                return 2, None
            run_id = last[len("run_id="):]
        rc, out = _run([_sl(root), "bench", "gate", "--run", run_id] + (["--accept"] if accept and bench_run else []), cwd=root)
    except KeyboardInterrupt:
        _err("bench step stopped: nothing is released")
        return 130, None
    if rc == 0:
        return 0, run_id
    if out.strip():
        _err(out.strip())
    if rc == 1:
        _err(f"bench alarm in run {run_id}; review it, then rerun: sl release <level> --bench-run {run_id} --accept-flags")
        return 4, run_id
    if rc == 130:
        return 130, run_id
    _err(f"refused: sl bench gate --run {run_id} exited {rc} (usage error, incomplete trial set or another revision)")
    return 2, run_id


def _publish(root: Path, new: str, b: str, notes: str | None, run_id: str | None = None) -> int:
    v, state = f"v{new}", {"commit": False, "pushed": False}

    def fail(what: str, out: str) -> int:
        _err(f"{what} failed: {out.strip()[:300]}")
        if state["pushed"]:  # bump and tag are public already, a reset would diverge from origin
            _err(f"{v} is pushed; finish by hand (gh release create {v} --generate-notes)")
        elif state["commit"]:
            _err(f"undo: git reset --hard origin/{b} && git tag -d {v}")
        else:
            _err(f"undo: git reset --hard origin/{b}")
        return 3

    rc, out = _run(["bash", str(root / "scripts" / "bump-version.sh"), new], cwd=root)
    if rc != 0:
        return fail("bump", out)
    rc, out = _run(VALIDATE, cwd=root)
    if rc == 127:
        _err("validate: skipped (claude not found)")
    elif rc != 0:
        return fail("validate", out)
    if run_id:  # the baseline joins the release commit (`commit -am` skips an untracked file)
        rc, out = _run([_sl(root), "bench", "baseline", "record", "--run", run_id], cwd=root)
        if rc != 0:
            return fail("bench baseline record", out)
        rc, out = _run(["git", "add", "bench/capabilities/baseline.json"], cwd=root)
        if rc != 0:
            return fail("git add baseline", out)
    rc, out = _run(["git", "commit", "-am", f"Release {v}"], cwd=root)
    if rc != 0:
        return fail("commit", out)
    state["commit"] = True
    rc, sha = _run(["git", "rev-parse", "HEAD"], cwd=root)
    if rc != 0 or not sha.strip():
        return fail("rev-parse HEAD", sha)
    try:
        made = release_tag.tag(root, new, sha.strip(), push=False)
    except Exception as e:  # noqa: BLE001
        return fail("tag", str(e))
    if not str(made).endswith("created"):  # tag() returns a status line, never raises
        return fail("tag", str(made))
    rc, out = _run(["git", "push", "--atomic", "origin", f"HEAD:{b}", f"refs/tags/{v}"], cwd=root)
    if rc != 0:
        return fail("push", out)
    state["pushed"] = True
    cmd = ["gh", "release", "create", v, "--generate-notes", "--title", f"superlite {new}"]
    rc, out = _run(cmd + (["--notes-start-tag", notes] if notes else []), cwd=root)
    if rc != 0:
        return fail("gh release", out)
    rc, out = _run(["git", "push", "origin", f"{v}^{{commit}}:refs/heads/stable"], cwd=root)
    if rc != 0:
        _err(f"warning: stable not moved: {out.strip()[:300]}")
    print(f"released {v}")
    return 0


def _ship_lock(root: Path) -> Path | None:
    """The path of the ship lock a lead's `sl backlog ship` takes for this repository, or None when the repo is unknown.

    backlog_ship locks with `ship_lock.lock_path(backlog.json["repo"])` (the nameWithOwner `sl backlog` records from
    `gh repo view`); read the same record, else ask gh the same question, never a different key."""
    from superlite.backlog import state as bs
    try:
        repo = bs.load(bs.path(bs.main_root(root))).get("repo")
    except RuntimeError:
        repo = ""
    if not repo:
        rc, out = _run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"], cwd=root)
        repo = out.strip() if rc == 0 else ""
    try:
        return ship_lock.lock_path(repo) if repo else None
    except ValueError:
        return None


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="release.py", add_help=True, epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346)
    ap.add_argument("level", choices=["patch", "minor", "major"])
    ap.add_argument("--dry-run", action="store_true", help="print what would be released and change nothing; it still runs the paid golden cases (minor 2, major 3 lead runs, a red one once more); add --no-golden to skip them")
    ap.add_argument("--no-golden", action="store_true", help="skip the paid golden cases; only with --dry-run")
    ap.add_argument("--accept-flags", action="store_true")
    ap.add_argument("--bench-run", metavar="RUN_ID", help="gate this bench run instead of running trials; with --accept-flags it also accepts that run's bench alarms")
    ap.add_argument("--machine", help="run the golden cases on this saved Herdr machine (as `sl golden run --machine`); local or empty: this machine")
    ap.add_argument("--root", default=".")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    if a.level == "patch":
        _err("patch versions are released by leads at ship")
        return 2
    if a.no_golden and not a.dry_run:
        _err("--no-golden is only allowed with --dry-run")
        return 2
    root = Path(a.root).resolve()
    problems = preflight(root, os.environ)
    if problems:
        for p in problems:
            _err(f"refused: {p}")
        return 2
    try:
        cur = _current_version(root)
        new = next_version(cur, a.level)
        if release_tag.level(cur, new) != a.level:
            raise ValueError(f"{cur} -> {new} is not a {a.level} step")
    except (OSError, ValueError, KeyError, StopIteration, IndexError) as e:
        _err(f"refused: {e}")
        return 2
    b, v = _branch(root), f"v{new}"
    rc, tl = _run(["git", "tag", "-l", "v*"], cwd=root)
    tags = tl.split() if rc == 0 else []
    if v in tags:
        _err(f"refused: tag {v} exists")
        return 2
    why = validate(root)  # before any golden batch is paid for
    if why:
        _err(f"refused: {why}")
        return 2
    flags = scoreboard.board(batch_cost.read_rows(root)).get("flags") or []
    if flags and not a.accept_flags:
        _err(f"scoreboard flags: {'; '.join(flags)}; rerun with --accept-flags")
        return 4
    machine = None if a.machine in (None, "", "local") else a.machine
    if machine and not a.no_golden:  # before any golden batch is paid for
        from tools.golden import golden_remote  # lazy: only a machine run needs it
        try:
            with golden._interruptible():
                why = golden_remote.ready(machine)
        except KeyboardInterrupt:
            _err("stopped during the machine check: nothing is released")
            return 130
        if why:
            _err(f"refused: machine {machine}: {why}")
            return 2
    lock = None
    if not a.dry_run:  # fail before the golden batch when a lead's ship holds the lock
        lock = _ship_lock(root)
        if lock is None:
            _err("refused: cannot name the repository for the ship lock (no backlog repo, gh repo view failed)")
            return 2
        h = ship_lock.holder(lock)
        if h and int(time.time() * 1000) - h["time"] <= ship_lock.STALE_MS:  # an older lock is stale, as acquire reads it
            _err(f"refused: ship lock held by {h.get('batch', '?')}")
            return 2
    run_id: str | None = None
    if not a.no_golden:  # the bench step comes first: a stopped or alarmed benchmark costs no golden run
        rc, run_id = _bench(root, a.dry_run, a.bench_run, a.accept_flags)
        if rc:
            return rc
        rc = _golden(root, a.level, machine)
        if rc:
            return rc
    notes = _notes_start(root, tags, new)
    if a.dry_run:
        why = _moved(root, b)
        if why:
            _err(f"refused: {why}")
            return 2
        print(f"would release {v} (tag {v}, stable -> {v})")
        if notes:
            print(f"release notes start at {notes}")
        return 0
    assert lock is not None  # a dry run returned above, every other run named the lock
    owner = {"batch": "release", "lead": "release", "agent": None}
    r = ship_lock.acquire(lock, owner, None, int(time.time() * 1000))
    if not r["acquired"]:
        h = r.get("holder") or {}
        ship_lock.release(lock, "release")  # drop the queue entry acquire left
        _err(f"refused: ship lock held by {h.get('batch', '?')}")
        return 2
    try:
        why = _moved(root, b)
        if why:
            _err(f"refused: {why}")
            return 2
        return _publish(root, new, b, notes, run_id)
    finally:
        ship_lock.release(lock, "release")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
