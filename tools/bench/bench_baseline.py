"""Capability benchmark baseline: trial records to repeats, the tracked baseline file, its record rules and the stamp comparison. Stdlib only."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import json
import re
import sys

from tools.bench.bench_record import RunManifest, TrialRecord
from tools.bench.bench_rollup import rollup
from tools.bench.bench_static import context_bytes
from superlite.core.jsonfile import write_atomic

SCHEMA = 1
REPEATS = 3  # a release run
_TOKEN = re.compile(r"[A-Za-z0-9._+:\[\]-]{1,80}")  # G4: brackets allowed (`opus[1m]`); no white space, slash, backslash, `~` or `@`
_COMPARE = ("task_version", "models", "backend")  # fields a comparison must match (design section 7)
_STAMP = ("plugin", "dirty", "models", "claude_code", "backend", "turn_limit", "time_limit_s", "task_version")  # G4: the only stamp keys stored
_STAMP_MODELS = ("root",)  # the only keys of a stamp's `models`
_USAGE = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output", "reasoning")


@dataclass
class Repeat:
    """One repeat as the baseline stores it: status, earned and possible per checkpoint id, metric values."""
    status: str
    checkpoints: dict[str, tuple[float, float]]
    metrics: dict[str, float | None]


def repeats(records: list[TrialRecord], weights: dict[str, Any]) -> list[Repeat]:
    """The one conversion of trial records into repeats; a gap above the tolerance has made the token metrics `null`."""
    out: list[Repeat] = []
    for r in records:
        t = rollup(r.nodes, weights, r.session)
        m: dict[str, float | None] = {"weighted_tokens": t.weighted_tokens, "work_s": t.work_s,
                                      "collect_wait_s": t.collect_wait_s, "sent_once": t.sent_once,
                                      "reprocessed": t.reprocessed, "unknown_nodes": t.unknown_nodes,
                                      "agents": t.agents, "depth": t.depth, "handoffs": t.handoffs,
                                      "crashes": t.crashes, "retries": sum(t.retries.values())}
        m.update({k: getattr(t.usage, k) for k in _USAGE})
        out.append(Repeat(r.status, {c.id: (c.earned, c.possible) for c in r.checkpoints}, m))
    return out


def _path(root: Path) -> Path:
    return root / "bench" / "capabilities" / "baseline.json"


def _from_dict(d: dict[str, Any]) -> Repeat:
    return Repeat(d["status"], {k: (float(v[0]), float(v[1])) for k, v in d["checkpoints"].items()}, dict(d["metrics"]))


def _to_dict(r: Repeat) -> dict[str, Any]:
    return {"status": r.status, "checkpoints": {k: [v[0], v[1]] for k, v in r.checkpoints.items()}, "metrics": r.metrics}


def load(root: Path) -> dict[str, Any]:
    """`tasks` (task id to `stamp`, `run_id`, `repeats`) and `static`; a missing or unreadable file gives no task and `static` None."""
    try:
        data = json.loads(_path(root).read_text(encoding="utf-8"))
        tasks = {t: {"stamp": e["stamp"], "run_id": e["run_id"], "repeats": [_from_dict(x) for x in e["repeats"]]}
                 for t, e in (data.get("tasks") or {}).items()}
        return {"tasks": tasks, "static": data.get("static")}
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return {"tasks": {}, "static": None}


def _token(s: object) -> bool:
    """The form of an id, a version or a model name."""
    return isinstance(s, str) and _TOKEN.fullmatch(s) is not None


def _repo_path(s: object) -> bool:
    """A `static` key: a relative path below the repository root."""
    return isinstance(s, str) and len(s) <= 80 and ":" not in s and all(_token(p) and p != ".." for p in s.split("/"))  # no drive path


def _bad(v: object, at: str = "") -> str | None:
    """G4: keys and values are numbers, null, bool or tokens, `static` keys paths. The key path of the first offender, without its text."""
    if isinstance(v, dict):
        key_ok = _repo_path if at == "static" else _token
        for k, x in v.items():
            if not key_ok(k):
                return f"{at}.<key>" if at else "<key>"
            found = _bad(x, f"{at}.{k}" if at else k)
            if found:
                return found
        return None
    if isinstance(v, (list, tuple)):
        for i, x in enumerate(v):
            found = _bad(x, f"{at}.{i}")
            if found:
                return found
        return None
    return None if v is None or isinstance(v, (bool, int, float)) or _token(v) else at


def _unknown_key(tasks: dict[str, Any]) -> str | None:
    """The key path of the first stamp key outside `_STAMP` or `_STAMP_MODELS`, without its text."""
    for task, e in tasks.items():
        stamp = e["stamp"]
        if any(k not in _STAMP for k in stamp):
            return f"tasks.{task}.stamp.<key>"
        models = stamp.get("models")
        if isinstance(models, dict) and any(k not in _STAMP_MODELS for k in models):
            return f"tasks.{task}.stamp.models.<key>"
    return None


def _write(root: Path, tasks: dict[str, Any], static: dict[str, int] | None) -> bool:
    """Write the file after the pre-write check; False writes nothing."""
    data = {"schema": SCHEMA, "tasks": {t: {"stamp": e["stamp"], "run_id": e["run_id"], "repeats": [_to_dict(r) for r in e["repeats"]]}
                                        for t, e in tasks.items()}, "static": static}
    bad = _bad(data) or _unknown_key(data["tasks"])  # `_bad` first: it proves the task ids printable
    if bad:
        print(f"baseline: refused, not a known stamp key, number, null, id, version or model name at {bad}", file=sys.stderr)
        return False
    write_atomic(_path(root), json.dumps(data, indent=1, sort_keys=True) + "\n")
    return True


def _weights(root: Path) -> dict[str, Any]:
    try:
        d = json.loads((root / "bench" / "capabilities" / "weights.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _ledger(home: Path, run_id: str) -> list[TrialRecord]:
    out: list[TrialRecord] = []
    try:
        lines = (home / "bench" / "trials.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            r = TrialRecord.from_json(line)
        except (ValueError, KeyError, TypeError):
            continue
        if r.run_id == run_id:
            out.append(r)
    return out


def _slots(recs: list[TrialRecord], tasks: list[str], reps: int) -> dict[str, list[TrialRecord]] | None:
    """The first valid attempt of every (task, repeat) slot, by task in repeat order; None when a slot has none."""
    out: dict[str, list[TrialRecord]] = {}
    for task in tasks:
        row: list[TrialRecord] = []
        for rep in range(1, reps + 1):
            valid = sorted((r for r in recs if r.task == task and r.repeat == rep and r.status != "invalid"), key=lambda r: r.attempt)
            if not valid:
                return None
            row.append(valid[0])
        out[task] = row
    return out


def _at_head(stamp: dict[str, Any], head: str) -> bool:
    sha = str(stamp.get("plugin", "")).rpartition("+")[2]
    return bool(sha) and bool(head) and (head.startswith(sha) or sha.startswith(head))


def _admissible(man: RunManifest, slots: dict[str, list[TrialRecord]]) -> bool:
    """True when no run stamp or chosen trial stamp is dirty and each chosen trial ran the plugin its task's run stamp names."""
    for task, row in slots.items():
        if man.stamp[task].get("dirty"):
            return False
        if any(r.stamp.get("dirty") or r.stamp.get("plugin") != man.stamp[task].get("plugin") for r in row):
            return False
    return True


def task_gap(man: RunManifest, root: Path) -> str | None:
    """None when the manifest lists exactly the tasks `bench run --tier release` runs in this checkout, else a message naming both sides."""
    from tools.bench.bench_run import select_tasks  # the runner's own pick; late, bench_run is heavy
    want = {d.name for d in select_tasks(root, {"tier": "release"})}
    have = set(man.stamp)
    if want == have:
        return None
    return f"manifest tasks differ from the release tasks: missing {sorted(want - have)}, extra {sorted(have - want)}"


def record(run_id: str | None, home: Path, root: Path, head: str) -> int:
    """Write the baseline (design section 7). Exit 0 written, 3 refused. `None` writes only `static`."""
    old = load(root)
    if run_id is None:
        return 0 if _write(root, old["tasks"], context_bytes(root)) else 3
    try:
        man = RunManifest.from_json((home / "bench" / "runs" / f"{run_id}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        print(f"baseline: no manifest for run {run_id}", file=sys.stderr)
        return 3
    tasks = sorted(man.stamp)
    if man.request.get("tier") != "release" or man.request.get("reps") != REPEATS or not tasks:
        print(f"baseline: run {run_id} is not a release run at {REPEATS} repeats", file=sys.stderr)
        return 3
    if not all(isinstance(s, dict) and _at_head(s, head) for s in man.stamp.values()):
        print(f"baseline: run {run_id} did not run on HEAD", file=sys.stderr)
        return 3
    slots = _slots(_ledger(home, run_id), tasks, REPEATS)
    if slots is None:
        print(f"baseline: run {run_id} has an open slot", file=sys.stderr)
        return 3
    if not _admissible(man, slots):
        print(f"baseline: run {run_id} has a dirty or mixed-revision stamp", file=sys.stderr)
        return 3
    gap = task_gap(man, root)
    if gap:
        print(f"baseline: run {run_id}: {gap}", file=sys.stderr)
        return 3
    weights = _weights(root)
    merged: dict[str, Any] = dict(old["tasks"])
    for task, row in slots.items():
        new = repeats(row, weights)
        keep = task in merged and not (all(r.status == "success" for r in new) or man.accepted_alarms)
        if keep:
            print(f"baseline: kept the entry of {task}, run {run_id} did not succeed in every repeat")
            continue
        stamp = {k: v for k, v in man.stamp[task].items() if k != "loaded_plugin"}
        stamp["task_version"] = row[0].task_version
        merged[task] = {"stamp": stamp, "run_id": run_id, "repeats": new}
    return 0 if _write(root, merged, context_bytes(root)) else 3


def comparable(base: dict[str, Any], cand: dict[str, Any]) -> list[str]:
    """The stamp fields that differ: task version, model ids and backend class (design section 7)."""
    return [k for k in _COMPARE if (k in base or k in cand) and base.get(k) != cand.get(k)]
