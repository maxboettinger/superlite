#!/usr/bin/env python3
"""Bring a remote write worker's result home: fetch its snapshot and apply it to the local tree under the three-state rule.

`collect(sd, wid, report, sync=False)` waits (bounded, syncing the mirror) for the stop record of the worker's task turn (`<sd>/remote/<wid>/metrics.jsonl`, a
record at or after the worker's `sent`), fetches its `snapshot`
(`fleet_remote.fetch`) and applies start..snapshot (`remote_apply.apply`). The report gains `collected` {applied, skipped, sha}; skipped paths,
conflicts, a missing snapshot and an unreachable host become concerns (the last three turn the status BLOCKED). A snapshot is applied once. `sync=True` mirrors once before the first read of the stop record (`sl fleet collect Wn`); the BLOCKED concerns a later
collect can cure (no stop record, fetch, conflict) end with the hint `sl fleet collect Wn ...`.
A stop record without a `snapshot` (the hook's snapshot failed or ran past 30 s) is retaken: `_retake` runs `sl remote_apply snapshot` in a Herdr shell pane
in the worker's host tree, waits up to `RETAKE_S` for its output file and goes on with the sha; the report then carries `collected.retaken` and a concern.
A failed retake ends BLOCKED.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fleet_remote as fr  # noqa: E402
import herdr_client as hc  # noqa: E402
import fleet_state as fs  # noqa: E402
import _fleet_wire as wire  # noqa: E402
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core import git as core_git  # noqa: E402
import remote_apply  # noqa: E402


WAIT_S = 45  # the hook's 30 s snapshot bound plus the mirror read
POLL_S = 2
RECHECKPOINT_S = 120  # one commit_task call of a re-checkpoint
TASK_LINE = re.compile(r"^Task: ([A-Z]{1,3}\d+[A-Za-z]?) ·", re.M)  # the owning task of a fixer brief; `Task: none` matches nothing
FIX_LINE = r"^Commit: .*?commit_task {tid} --fix ([A-Za-z0-9,-]+)"  # a fixer brief's Commit line: the finding ids its checkpoint closes (format with the task)
CLAIM_LINE = re.compile(r"^Before committing (.+?) \(outside ([A-Z]{1,3}\d+[A-Za-z]?)'s Owns\): .*--ruling \"([^\"]*)\"", re.M)  # a brief's claim line: file, task, ruling
RETAKE_S = 120  # remote_apply snapshot runs up to six git calls of 30 s each
now_s = time.monotonic  # tests patch these two
sleep = time.sleep


def _stop(sd: str | Path, wid: str, sent: int) -> dict[str, Any] | None:  # the newest mirrored stop record at or after sent (ms), None when there is none
    try:
        lines = (Path(sd) / "remote" / wid / "metrics.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for raw in reversed(lines):
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("ev") == "stop" and (e.get("t") or 0) >= sent:
            return e
    return None


def _sync(sd: str | Path, wid: str) -> None:  # any failure counts as nothing new
    try:
        fr.sync(sd, wid)
    except Exception:  # noqa: BLE001
        pass


def _await_stop(sd: str | Path, wid: str, sent: int) -> dict[str, Any] | None:  # the task turn's stop record, waiting up to WAIT_S
    end = now_s() + WAIT_S
    stop = _stop(sd, wid, sent)
    while stop is None and now_s() < end:
        _sync(sd, wid)
        stop = _stop(sd, wid, sent)
        if stop is None:
            sleep(POLL_S)
    return stop


def _blocked(report: dict[str, Any], concern: str) -> dict[str, Any]:
    return {**report, "status": "BLOCKED", "concerns": [*(report.get("concerns") or []), concern]}


def _allowed(project: str, start: str, sha: str, owns: list[str] | None) -> list[str] | None:  # owns plus every changed path under tests/regression/ (owns_match skips nested ones)
    if owns is None:
        return None
    try:
        out = subprocess.run(["git", "-C", project, "diff", "--name-only", "-z", start, sha], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return list(owns)
    return [*owns, *(x for x in out.split("\0") if x.startswith("tests/regression/"))]


def _owns(sd: Path, rec: dict[str, Any], owns: list[str] | None) -> list[str] | None:  # owns plus the ledger's claims for the worker's task ids, made before or after the spawn (#1156)
    if owns is None:
        return None
    tasks = [t.strip() for t in str(rec.get("task") or rec.get("last_task") or "").split(",") if t.strip()]  # a batch label T1,T2 gives each id
    return [*owns, *(c for c in wire.claimed_files(sd / "progress.md", tasks) if c not in owns)]


def _result(text: str) -> tuple[str | None, str] | None:  # (sha or None, reason) once the output ends in an `exit N` line, None while it is incomplete
    lines = [x for x in text.splitlines() if x.strip()]
    if not lines or not re.fullmatch(r"exit \d+", lines[-1].strip()):
        return None
    body = lines[-2].strip() if len(lines) > 1 else ""
    if lines[-1].strip() == "exit 0" and re.fullmatch(r"[0-9a-f]{40}", body):
        return body, ""
    return None, (body[:200] or lines[-1].strip())


def _retake(remote: dict[str, Any], wid: str) -> tuple[str | None, str]:  # (sha, "") or (None, reason): the snapshot retaken in a Herdr pane in the host tree
    tree, plugin, ref = remote.get("tree"), remote.get("plugin"), remote.get("snapshot_ref")
    if not (tree and plugin and ref):
        return None, "its record names no host tree or plugin tree"
    label = remote["label"]
    sd = remote.get("sd") or f"{tree}/.superlite"
    out = f"{sd}/collect-{wid}-{time.time_ns()}.out"
    q = shlex.quote
    sl = f"{plugin}/skills/subagent-driven-development/scripts/sl"
    script = f'mkdir -p {q(sd)}; {{ cd {q(tree)} && bash {q(sl)} remote_apply snapshot --ref {q(ref)}; }} > {q(out)}.tmp 2>&1; echo "exit $?" >> {q(out)}.tmp; mv {q(out)}.tmp {q(out)}'
    ws = None
    try:
        with hc.on(label):
            ws, pane = hc.create_workspace(f"sl:collect {wid}", tree, {})
            hc.run_in_pane(pane, f"sh -c {q(script)}")
        end = now_s() + RETAKE_S
        while True:
            try:
                text = fr.read(label, out).decode("utf-8", errors="replace")
            except fr.RemoteError as e:
                return None, str(e)
            res = _result(text)
            if res is not None:
                return res
            if now_s() >= end:
                return None, f"no result within {RETAKE_S} s"
            sleep(POLL_S)
    except hc.HerdrError as e:
        return None, f"herdr {e}"
    finally:
        if ws is not None:
            try:
                with hc.on(label):
                    hc.close_workspace(ws)
            except hc.HerdrError:
                pass


def _rid(rec: dict[str, Any], wid: str) -> str:  # the report id: the first comma part of the worker's task label
    return str(rec.get("task") or rec.get("last_task") or wid).split(",")[0]


def _set_dir(sd: str | Path, wid: str, rec: dict[str, Any]) -> Path:  # the saved set folder of the worker's report id
    return Path(sd) / "remote" / wid / "skipped" / _rid(rec, wid)


def _save(sd: str | Path, wid: str, rec: dict[str, Any], project: str, start: str, sha: str, paths: list[str]) -> Path | None:  # write the skipped paths' start and snapshot bytes into the set folder collect cleared; the folder or None
    label = str(rec.get("task") or rec.get("last_task") or wid)
    d = _set_dir(sd, wid, rec)
    files = {}
    for p in paths:
        mode, start_mode = remote_apply._mode(project, sha, p), remote_apply._mode(project, start, p)
        if "160000" in (mode, start_mode):  # a gitlink has no bytes to save: a grant could only claim it applied
            continue
        new, base = remote_apply._blob(project, sha, p), remote_apply._blob(project, start, p)
        for sub, data in (("new", new), ("base", base)):
            if data is not None:
                (d / sub / p).parent.mkdir(parents=True, exist_ok=True)
                (d / sub / p).write_bytes(data)
        files[p] = {"mode": mode, "start_mode": start_mode, "new": new is not None, "base": base is not None}
    if not files:
        return None
    tasks = [t.strip() for t in label.split(",") if t.strip()]
    d.mkdir(parents=True, exist_ok=True)
    (d / "manifest.json").write_text(json.dumps({"label": label, "tasks": tasks, "sha": sha, "start": start, "files": files}, indent=2), encoding="utf-8")
    return d


def saved(sd: str | Path, wid: str) -> list[Path]:  # the worker's saved sets (folders with a manifest)
    root = Path(sd) / "remote" / wid / "skipped"
    return sorted(m.parent for m in root.glob("*/manifest.json")) if root.is_dir() else []


def _grant_set(sd: str | Path, project: str, d: Path) -> tuple[list[str], dict[str, Any] | list[str], list[str], str]:  # (granted, unclaimed, conflicts, label) of one saved set, unclaimed with its manifest entries unless conflicts; writes only without a conflict
    man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    claimed = wire.claimed_files(Path(sd) / "progress.md", man["tasks"])  # files, dir/ entries and globs
    files: dict[str, Any] = man["files"]
    mine = [p for p in files if core_git.owns_match(p, claimed)]  # matched as remote_apply.apply matches them
    writes, conflicts = [], []
    gone = {q for q in mine if not files[q]["new"]}  # the deletions this grant writes
    for p in mine:
        m = files[p]
        new = (d / "new" / p).read_bytes() if m["new"] else None
        base = (d / "base" / p).read_bytes() if m["base"] else None
        v = remote_apply._judge(project, p, new, m["mode"], base, m["start_mode"], gone)
        if v == "same":
            writes.append((p, None))  # already there: only leaves the set
        elif v == "write":
            writes.append((p, (Path(project) / p, new, m["mode"])))
        else:
            conflicts.append(p)
    if conflicts:
        return [], [p for p in files if p not in mine], conflicts, man["label"]
    remote_apply._write([w for _, w in writes if w])  # deletions first: a file may become a folder
    for p, _ in writes:  # only once every write landed: a failed one leaves the whole set for the next grant
        for sub in ("new", "base"):
            if files[p][sub]:  # new/x may be the folder that holds new/x/y
                (d / sub / p).unlink(missing_ok=True)
        files.pop(p)
    if files:
        (d / "manifest.json").write_text(json.dumps(man, indent=2), encoding="utf-8")
    else:
        shutil.rmtree(d, ignore_errors=True)
    return [p for p, _ in writes], files, [], man["label"]


def grant(sd: str | Path, wid: str) -> int:  # apply the saved files the ledger now claims: 0 done, 3 a conflict or nothing applied while files remain
    sd = Path(sd)
    rec = (fs.load(sd).get("workers") or {}).get(wid) or {}
    project = (rec.get("remote") or {}).get("project") or str(sd.resolve().parent)
    failed, applied, remain = False, False, False
    for d in saved(sd, wid):
        try:
            done, left, conflicts, label = _grant_set(sd, project, d)
        except OSError as e:
            print(f"{wid} {d.name} not applied: {e.strerror or e} (saved copy in {d}); sl fleet collect {wid} retries")
            failed = True
            continue
        if conflicts:
            print(f"{wid} {label} conflict: {', '.join(conflicts)} (local edits since the task's start; saved copy in {d})")
            failed = True
            continue
        if done:
            print(f"{wid} {label} granted: {', '.join(done)}")
            applied = True
        if left:
            first = label.split(",")[0]
            print(f"{wid} {label} still outside the task: {', '.join(left)}; commit_task {first} --claim {shlex.quote(next(iter(left)))} --ruling TEXT, then sl fleet collect {wid}")
            remain = True
    return 3 if failed or (remain and not applied) else 0  # judged over all sets, whatever their order


def _recheckpoint(sd: Path, wid: str, rec: dict[str, Any], out: dict[str, Any], applied: list[str], project: str) -> dict[str, Any]:  # a remote fixer's collected files move its task's checkpoint here (#1494)
    if rec.get("role") != "fixer" or out.get("status") not in ("DONE", "DONE_WITH_CONCERNS") or not applied:
        return out
    try:
        brief = Path(str(rec.get("brief") or "")).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    m = TASK_LINE.search(brief)
    if not m:  # a coordinator commit: Task: none
        return out
    tid = m.group(1)
    env = {**os.environ, "SUPERLITE_FLEET_WORKER": wid, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    script = str(Path(__file__).resolve().parent / "commit_task.py")

    def call(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, script, *args, "--plan", str(sd)], cwd=project, env=env, capture_output=True, text=True, timeout=RECHECKPOINT_S)

    def fail(reason: str) -> dict[str, Any]:
        msg = f"remote fixer {wid}'s files are applied here, but {tid}'s checkpoint did not move: {reason}; run sl commit_task {tid} --plan {sd} before the next review packet"
        return {**out, "concerns": [*(out.get("concerns") or []), msg]}

    try:
        for f, task, ruling in CLAIM_LINE.findall(brief):
            if task == tid and f in applied:  # a failed claim shows as the file left out below
                call(tid, "--claim", f, "--ruling", ruling)
        fixed = re.search(FIX_LINE.format(tid=tid), brief, re.M)
        r = call(tid, *(["--fix", fixed.group(1)] if fixed else []))
    except subprocess.TimeoutExpired:
        return fail(f"timed out after {RECHECKPOINT_S} s")
    except OSError as e:
        return fail(str(e))
    if r.returncode != 0:
        lines = [x.strip() for x in (r.stdout or "").splitlines() if x.strip()] or [x.strip() for x in (r.stderr or "").splitlines() if x.strip()]
        return fail((lines[-1] if lines else f"exit {r.returncode}")[:300])
    shas = re.findall(r"\b[0-9a-f]{40}\b", r.stdout or "")
    if not shas:
        return fail("commit_task printed no checkpoint")
    sha = shas[-1]
    out = {**out, "collected": {**out["collected"], "checkpoint": {"task": tid, "sha": sha}}}
    from superlite.core import git as core_git  # noqa: PLC0415
    left = core_git.changed_since(Path(project), sha, applied)
    if left:
        out["concerns"] = [*(out.get("concerns") or []), f"remote fixer {wid}'s files are applied here but not in {tid}'s checkpoint {sha}: {', '.join(left)}; claim each with sl commit_task {tid} --claim F --ruling TEXT --plan {sd}, then run sl commit_task {tid} --plan {sd}"]
    return out


def collect(sd: str | Path, wid: str, report: dict[str, Any], sync: bool = False) -> dict[str, Any]:
    sd = Path(sd)
    rec = (fs.load(sd).get("workers") or {}).get(wid) or {}
    remote = rec.get("remote") or {}
    if not rec.get("machine") or not remote.get("write"):  # a local or read-only worker
        return report
    tree, label = remote.get("tree"), remote.get("label")
    if sync:  # one mirror before the first read
        _sync(sd, wid)
    stop = _await_stop(sd, wid, int(rec.get("sent") or 0))
    if stop is None:
        return _blocked(report, f"remote worker {wid} left no snapshot: no stop record of its task reached this machine within {WAIT_S} s; its tree {tree} stays on {label} (snapshot ref {remote.get('snapshot_ref')}); sl fleet collect {wid} brings it home once its stop record lands")
    snap = stop.get("snapshot")
    retaken = False
    if not snap:
        snap, why = _retake(remote, wid)
        if not snap:
            return _blocked(report, f"remote worker {wid} left no snapshot: its stop hook took none (remote_apply snapshot failed or ran past 30 s); its tree {tree} stays on {label}; retaking it there failed: {why}; sl fleet collect {wid} retries")
        retaken = True
    if snap == remote.get("collected"):
        return report
    ref = remote.get("snapshot_ref") or ""
    project = remote.get("project") or str(sd.resolve().parent)
    try:
        sha = fr.fetch(remote["label"], project, remote["name"], ref)
    except fr.RemoteError as e:
        return _blocked(report, f"cannot fetch {wid}'s work: {e}; sl fleet collect {wid} retries")
    if sha != snap:
        return _blocked(report, f"fetched {sha} but the stop record names {snap}")
    try:
        res = remote_apply.apply(project, remote["start"], sha, _allowed(project, remote["start"], sha, _owns(sd, rec, remote.get("owns"))))
    except (RuntimeError, OSError) as e:
        return _blocked(report, f"cannot apply {wid}'s work: {e}")
    kept = sha  # the fetched snapshot, a commit of the local repository
    if res["conflicts"]:
        return _blocked(report,f"remote changes conflict with local edits: {', '.join(res['conflicts'])} (kept at {kept}); sl fleet collect {wid} retries once those local edits are resolved")
    with fs.locked(sd):
        data = fs.load(sd)
        live = ((data.get("workers") or {}).get(wid) or {}).get("remote")
        if live is not None:
            live["collected"] = snap
            fs.save(sd, data)
    out = {**report, "collected": {"applied": res["applied"], "skipped": res["skipped"], "sha": snap}}
    if retaken:
        out["collected"]["retaken"] = True
        out["concerns"] = [*(report.get("concerns") or []), f"remote worker {wid}'s stop hook took no snapshot (remote_apply snapshot failed or ran past 30 s); collect retook it on {label}: {snap}"]
    shutil.rmtree(_set_dir(sd, wid, rec), ignore_errors=True)  # an earlier snapshot's set is stale, also when nothing is skipped now
    if res["skipped"]:
        keep = [p for p in res["skipped"] if not p.startswith(".superlite/")]
        tail = ""
        if keep:
            try:  # the snapshot is already marked collected: a failed save must not lose the report
                d = _save(sd, wid, rec, project, remote["start"], sha, keep)
                if d:
                    tail = f" (saved in {d}; commit_task {_rid(rec, wid)} --claim F --ruling TEXT, then sl fleet collect {wid} applies it)"
            except (RuntimeError, OSError) as e:
                tail = f" (not saved: {e}; kept at {kept})"
        out["concerns"] = [*(out.get("concerns") or []), f"remote changes outside the task not applied: {', '.join(res['skipped'])}{tail}"]
    return _recheckpoint(sd, wid, rec, out, res["applied"], project)
