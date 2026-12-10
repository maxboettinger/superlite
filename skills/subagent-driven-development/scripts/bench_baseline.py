"""Capability benchmark baseline: trial records to repeats, the tracked baseline file, its record rules and the stamp comparison. Stdlib only."""
# Complexity notation:
#   t = trials of one run, k = size of the baseline file
from __future__ import annotations  # O(1)
from dataclasses import dataclass  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)
import json  # O(1)
import re  # O(1)
import sys  # O(1)

from bench_record import RunManifest, TrialRecord  # O(1)
from bench_rollup import rollup  # O(1)
from bench_static import context_bytes  # O(1)
from jsonfile import write_atomic  # O(1)

SCHEMA = 1  # O(1)
REPEATS = 3  # O(1) a release run
_TOKEN = re.compile(r"[A-Za-z0-9._+:\[\]-]{1,80}")  # O(1) G4: brackets allowed (`opus[1m]`); no white space, slash, backslash, `~` or `@`
_COMPARE = ("task_version", "models", "backend")  # O(1) fields a comparison must match (design section 7)
_STAMP = ("plugin", "dirty", "models", "claude_code", "backend", "turn_limit", "time_limit_s", "task_version")  # O(1) G4: the only stamp keys stored
_STAMP_MODELS = ("root",)  # O(1) the only keys of a stamp's `models`
_USAGE = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output", "reasoning")  # O(1)


@dataclass  # O(1)
class Repeat:  # O(1)
    """One repeat as the baseline stores it: status, earned and possible per checkpoint id, metric values."""
    status: str  # O(1)
    checkpoints: dict[str, tuple[float, float]]  # O(1)
    metrics: dict[str, float | None]  # O(1)


def repeats(records: list[TrialRecord], weights: dict[str, Any]) -> list[Repeat]:  # O(t * n)
    """The one conversion of trial records into repeats; a gap above the tolerance has made the token metrics `null`."""
    out: list[Repeat] = []  # O(1)
    for r in records:  # O(t)
        t = rollup(r.nodes, weights, r.session)  # O(n)
        m: dict[str, float | None] = {"weighted_tokens": t.weighted_tokens, "work_s": t.work_s,  # O(1)
                                      "collect_wait_s": t.collect_wait_s, "sent_once": t.sent_once,  # O(1)
                                      "reprocessed": t.reprocessed, "unknown_nodes": t.unknown_nodes,  # O(1)
                                      "agents": t.agents, "depth": t.depth, "handoffs": t.handoffs,  # O(1)
                                      "crashes": t.crashes, "retries": sum(t.retries.values())}  # O(1)
        m.update({k: getattr(t.usage, k) for k in _USAGE})  # O(1)
        out.append(Repeat(r.status, {c.id: (c.earned, c.possible) for c in r.checkpoints}, m))  # O(c)
    return out  # O(1)


def _path(root: Path) -> Path:  # O(1)
    return root / "bench" / "capabilities" / "baseline.json"  # O(1)


def _from_dict(d: dict[str, Any]) -> Repeat:  # O(c)
    return Repeat(d["status"], {k: (float(v[0]), float(v[1])) for k, v in d["checkpoints"].items()}, dict(d["metrics"]))  # O(c)


def _to_dict(r: Repeat) -> dict[str, Any]:  # O(c)
    return {"status": r.status, "checkpoints": {k: [v[0], v[1]] for k, v in r.checkpoints.items()}, "metrics": r.metrics}  # O(c)


def load(root: Path) -> dict[str, Any]:  # O(k)
    """`tasks` (task id to `stamp`, `run_id`, `repeats`) and `static`; a missing or unreadable file gives no task and `static` None."""
    try:  # O(1)
        data = json.loads(_path(root).read_text(encoding="utf-8"))  # O(k)
        tasks = {t: {"stamp": e["stamp"], "run_id": e["run_id"], "repeats": [_from_dict(x) for x in e["repeats"]]}  # O(k)
                 for t, e in (data.get("tasks") or {}).items()}  # O(k)
        return {"tasks": tasks, "static": data.get("static")}  # O(1)
    except (OSError, ValueError, KeyError, TypeError, IndexError):  # O(1)
        return {"tasks": {}, "static": None}  # O(1)


def _token(s: object) -> bool:  # O(len)
    """The form of an id, a version or a model name."""
    return isinstance(s, str) and _TOKEN.fullmatch(s) is not None  # O(len)


def _repo_path(s: object) -> bool:  # O(len)
    """A `static` key: a relative path below the repository root."""
    return isinstance(s, str) and len(s) <= 80 and ":" not in s and all(_token(p) and p != ".." for p in s.split("/"))  # O(len) no drive path


def _bad(v: object, at: str = "") -> str | None:  # O(size of v)
    """G4: keys and values are numbers, null, bool or tokens, `static` keys paths. The key path of the first offender, without its text."""
    if isinstance(v, dict):  # O(1)
        key_ok = _repo_path if at == "static" else _token  # O(1)
        for k, x in v.items():  # O(size)
            if not key_ok(k):  # O(len)
                return f"{at}.<key>" if at else "<key>"  # O(1)
            found = _bad(x, f"{at}.{k}" if at else k)  # O(size)
            if found:  # O(1)
                return found  # O(1)
        return None  # O(1)
    if isinstance(v, (list, tuple)):  # O(1)
        for i, x in enumerate(v):  # O(size)
            found = _bad(x, f"{at}.{i}")  # O(size)
            if found:  # O(1)
                return found  # O(1)
        return None  # O(1)
    return None if v is None or isinstance(v, (bool, int, float)) or _token(v) else at  # O(len)


def _unknown_key(tasks: dict[str, Any]) -> str | None:  # O(T * s)
    """The key path of the first stamp key outside `_STAMP` or `_STAMP_MODELS`, without its text."""
    for task, e in tasks.items():  # O(T)
        stamp = e["stamp"]  # O(1)
        if any(k not in _STAMP for k in stamp):  # O(s)
            return f"tasks.{task}.stamp.<key>"  # O(1)
        models = stamp.get("models")  # O(1)
        if isinstance(models, dict) and any(k not in _STAMP_MODELS for k in models):  # O(s)
            return f"tasks.{task}.stamp.models.<key>"  # O(1)
    return None  # O(1)


def _write(root: Path, tasks: dict[str, Any], static: dict[str, int] | None) -> bool:  # O(k)
    """Write the file after the pre-write check; False writes nothing."""
    data = {"schema": SCHEMA, "tasks": {t: {"stamp": e["stamp"], "run_id": e["run_id"], "repeats": [_to_dict(r) for r in e["repeats"]]}  # O(k)
                                        for t, e in tasks.items()}, "static": static}  # O(k)
    bad = _bad(data) or _unknown_key(data["tasks"])  # O(k) `_bad` first: it proves the task ids printable
    if bad:  # O(1)
        print(f"baseline: refused, not a known stamp key, number, null, id, version or model name at {bad}", file=sys.stderr)  # O(1)
        return False  # O(1)
    write_atomic(_path(root), json.dumps(data, indent=1, sort_keys=True) + "\n")  # O(k)
    return True  # O(1)


def _weights(root: Path) -> dict[str, Any]:  # O(file size)
    try:  # O(1)
        d = json.loads((root / "bench" / "capabilities" / "weights.json").read_text(encoding="utf-8"))  # O(file size)
        return d if isinstance(d, dict) else {}  # O(1)
    except (OSError, ValueError):  # O(1)
        return {}  # O(1)


def _ledger(home: Path, run_id: str) -> list[TrialRecord]:  # O(t)
    out: list[TrialRecord] = []  # O(1)
    try:  # O(1)
        lines = (home / "bench" / "trials.jsonl").read_text(encoding="utf-8").splitlines()  # O(file size)
    except OSError:  # O(1)
        return out  # O(1)
    for line in lines:  # O(t)
        try:  # O(1)
            r = TrialRecord.from_json(line)  # O(n)
        except (ValueError, KeyError, TypeError):  # O(1)
            continue  # O(1)
        if r.run_id == run_id:  # O(1)
            out.append(r)  # O(1)
    return out  # O(1)


def _slots(recs: list[TrialRecord], tasks: list[str], reps: int) -> dict[str, list[TrialRecord]] | None:  # O(t)
    """The first valid attempt of every (task, repeat) slot, by task in repeat order; None when a slot has none."""
    out: dict[str, list[TrialRecord]] = {}  # O(1)
    for task in tasks:  # O(tasks)
        row: list[TrialRecord] = []  # O(1)
        for rep in range(1, reps + 1):  # O(reps)
            valid = sorted((r for r in recs if r.task == task and r.repeat == rep and r.status != "invalid"), key=lambda r: r.attempt)  # O(t log t)
            if not valid:  # O(1)
                return None  # O(1)
            row.append(valid[0])  # O(1)
        out[task] = row  # O(1)
    return out  # O(1)


def _at_head(stamp: dict[str, Any], head: str) -> bool:  # O(1)
    sha = str(stamp.get("plugin", "")).rpartition("+")[2]  # O(1)
    return bool(sha) and bool(head) and (head.startswith(sha) or sha.startswith(head))  # O(1)


def _admissible(man: RunManifest, slots: dict[str, list[TrialRecord]]) -> bool:  # O(T * r)
    """True when no run stamp or chosen trial stamp is dirty and each chosen trial ran the plugin its task's run stamp names."""
    for task, row in slots.items():  # O(T)
        if man.stamp[task].get("dirty"):  # O(1)
            return False  # O(1)
        if any(r.stamp.get("dirty") or r.stamp.get("plugin") != man.stamp[task].get("plugin") for r in row):  # O(r)
            return False  # O(1)
    return True  # O(1)


def task_gap(man: RunManifest, root: Path) -> str | None:  # O(T log T) + folder reads
    """None when the manifest lists exactly the tasks `bench run --tier release` runs in this checkout, else a message naming both sides."""
    from bench_run import select_tasks  # O(1) the runner's own pick; late, bench_run is heavy
    want = {d.name for d in select_tasks(root, {"tier": "release"})}  # O(T)
    have = set(man.stamp)  # O(T)
    if want == have:  # O(T)
        return None  # O(1)
    return f"manifest tasks differ from the release tasks: missing {sorted(want - have)}, extra {sorted(have - want)}"  # O(T log T)


def record(run_id: str | None, home: Path, root: Path, head: str) -> int:  # O(t * n + k)
    """Write the baseline (design section 7). Exit 0 written, 3 refused. `None` writes only `static`."""
    old = load(root)  # O(k)
    if run_id is None:  # O(1)
        return 0 if _write(root, old["tasks"], context_bytes(root)) else 3  # O(k)
    try:  # O(1)
        man = RunManifest.from_json((home / "bench" / "runs" / f"{run_id}.json").read_text(encoding="utf-8"))  # O(k)
    except (OSError, ValueError, KeyError):  # O(1)
        print(f"baseline: no manifest for run {run_id}", file=sys.stderr)  # O(1)
        return 3  # O(1)
    tasks = sorted(man.stamp)  # O(tasks log tasks)
    if man.request.get("tier") != "release" or man.request.get("reps") != REPEATS or not tasks:  # O(1)
        print(f"baseline: run {run_id} is not a release run at {REPEATS} repeats", file=sys.stderr)  # O(1)
        return 3  # O(1)
    if not all(isinstance(s, dict) and _at_head(s, head) for s in man.stamp.values()):  # O(tasks)
        print(f"baseline: run {run_id} did not run on HEAD", file=sys.stderr)  # O(1)
        return 3  # O(1)
    slots = _slots(_ledger(home, run_id), tasks, REPEATS)  # O(t log t)
    if slots is None:  # O(1)
        print(f"baseline: run {run_id} has an open slot", file=sys.stderr)  # O(1)
        return 3  # O(1)
    if not _admissible(man, slots):  # O(T * r)
        print(f"baseline: run {run_id} has a dirty or mixed-revision stamp", file=sys.stderr)  # O(1)
        return 3  # O(1)
    gap = task_gap(man, root)  # O(T log T)
    if gap:  # O(1)
        print(f"baseline: run {run_id}: {gap}", file=sys.stderr)  # O(1)
        return 3  # O(1)
    weights = _weights(root)  # O(file size)
    merged: dict[str, Any] = dict(old["tasks"])  # O(k)
    for task, row in slots.items():  # O(tasks)
        new = repeats(row, weights)  # O(reps * n)
        keep = task in merged and not (all(r.status == "success" for r in new) or man.accepted_alarms)  # O(reps)
        if keep:  # O(1)
            print(f"baseline: kept the entry of {task}, run {run_id} did not succeed in every repeat")  # O(1)
            continue  # O(1)
        stamp = {k: v for k, v in man.stamp[task].items() if k != "loaded_plugin"}  # O(1)
        stamp["task_version"] = row[0].task_version  # O(1)
        merged[task] = {"stamp": stamp, "run_id": run_id, "repeats": new}  # O(1)
    return 0 if _write(root, merged, context_bytes(root)) else 3  # O(k)


def comparable(base: dict[str, Any], cand: dict[str, Any]) -> list[str]:  # O(1)
    """The stamp fields that differ: task version, model ids and backend class (design section 7)."""
    return [k for k in _COMPARE if (k in base or k in cand) and base.get(k) != cand.get(k)]  # O(1)
