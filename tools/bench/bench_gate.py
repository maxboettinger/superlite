"""Capability benchmark gate: verdicts A1 and A2 per task, the guard, the Wilson text and the release gate with A3
(design section 7). Stdlib only."""
from __future__ import annotations
from pathlib import Path
import json
import math
import statistics
import sys

from tools.bench.bench_baseline import Repeat, _admissible, _at_head, _ledger, _slots, _weights, comparable, load, repeats, task_gap
from tools.bench.bench_offline import run_offline
from tools.bench.bench_record import RunManifest, TrialRecord
from tools.bench.bench_static import a3_alarms, context_bytes
from superlite.core.jsonfile import write_atomic

A2_FACTOR = 2.0  # candidate median over baseline maximum
REPEATS = 3  # a release run
_Z = 1.96  # 95 % Wilson interval
_EPS = 1e-9


def _usable(reps: list[Repeat], metric: str) -> bool:
    """Every repeat holds the metric; a token metric also needs `unknown_nodes` 0 (design section 7)."""
    if any(r.metrics.get(metric) is None for r in reps):
        return False
    return metric != "weighted_tokens" or all(not r.metrics.get("unknown_nodes") for r in reps)


def verdict(base: list[Repeat], cand: list[Repeat]) -> str:
    """One task: `no baseline`, `A1`, `A2`, `inconclusive` or `ok`."""
    if not base:
        return "no baseline"
    if not cand:
        return "inconclusive"
    base_ok = all(r.status == "success" for r in base)
    if base_ok and not any(r.status == "success" for r in cand):
        return "A1"
    if not (base_ok and all(r.status == "success" for r in cand)):
        return "ok"  # A2 needs success in every repeat on both sides
    metrics = [m for m in ("weighted_tokens", "work_s") if _usable(base, m) and _usable(cand, m)]
    if not metrics:
        return "inconclusive"
    for m in metrics:
        top = max(float(r.metrics[m] or 0) for r in base)
        if statistics.median(float(r.metrics[m] or 0) for r in cand) > A2_FACTOR * top + _EPS:
            return "A2"
    return "ok"


def _rate(reps: list[Repeat]) -> float:
    return sum(1 for r in reps if r.status == "success") / len(reps) if reps else 0.0


def _flipped(base: list[Repeat], cand: list[Repeat]) -> bool:
    """A checkpoint that earned its full weight in every baseline repeat earns less in a candidate repeat."""
    ids = set.intersection(*(set(r.checkpoints) for r in base)) if base else set()
    full = [i for i in ids if all(r.checkpoints[i][0] >= r.checkpoints[i][1] - _EPS for r in base)]
    miss = (0.0, 1.0)  # a checkpoint a candidate repeat lacks earned nothing
    return any(r.checkpoints.get(i, miss)[0] < r.checkpoints.get(i, miss)[1] - _EPS for i in full for r in cand)


def guard(base: dict[str, list[Repeat]], cand: dict[str, list[Repeat]]) -> list[str]:
    """The task ids whose success rate fell or whose full checkpoint flipped; tasks without a baseline are skipped."""
    out: list[str] = []
    for task, reps in cand.items():
        b = base.get(task) or []
        if b and reps and (_rate(reps) < _rate(b) - _EPS or _flipped(b, reps)):
            out.append(task)
    return out


def wilson_text(counts: str) -> str:
    """`k/n` as the success rate and its 95 % Wilson interval, two decimals; `n/a` for no trial."""
    k, _, n = counts.partition("/")
    s, total = int(k), int(n)
    if total <= 0:
        return "n/a"
    p, z2 = s / total, _Z * _Z
    den = 1 + z2 / total
    mid = (p + z2 / (2 * total)) / den
    half = _Z * math.sqrt(p * (1 - p) / total + z2 / (4 * total * total)) / den
    return f"{p:.2f} [{max(0.0, mid - half):.2f}, {min(1.0, mid + half):.2f}]"


def _err(msg: str) -> None:
    print(msg, file=sys.stderr)


def _admit(run_id: str, home: Path, root: Path, head: str, clean: bool) -> tuple[RunManifest, dict[str, list[TrialRecord]]] | None:
    """The manifest and the first valid attempt of every slot, or None after a refusal on stderr."""
    try:
        man = RunManifest.from_json((home / "bench" / "runs" / f"{run_id}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError, TypeError):
        _err(f"gate: no manifest for run {run_id}")
        return None
    tasks = sorted(man.stamp)
    if man.request.get("tier") != "release" or man.request.get("reps") != REPEATS or not tasks:
        _err(f"gate: run {run_id} is not a release run at {REPEATS} repeats")
        return None
    if not clean:
        _err("gate: the checkout is not clean")
        return None
    if not all(isinstance(s, dict) and _at_head(s, head) for s in man.stamp.values()):
        _err(f"gate: run {run_id} did not run on HEAD {head[:12]}")
        return None
    slots = _slots(_ledger(home, run_id), tasks, REPEATS)
    if slots is None:
        _err(f"gate: run {run_id} has an open slot")
        return None
    if not _admissible(man, slots):
        _err(f"gate: run {run_id} has a dirty or mixed-revision stamp")
        return None
    gap = task_gap(man, root)
    if gap:
        _err(f"gate: run {run_id}: {gap}")
        return None
    return man, slots


def _print(result: dict[str, object], verdicts: dict[str, str], rates: dict[str, str], alarms: list[str]) -> None:
    """Results on stdout: JSON when stdout is not a terminal, else one line per task (design section 11)."""
    if not sys.stdout.isatty():
        print(json.dumps(result, sort_keys=True))
        return
    for t in sorted(verdicts):
        print(f"{t}: {verdicts[t]}  success {rates[t]}")
    print(f"run_id={result['run_id']} alarms={len(alarms)}")


def gate(run_id: str, home: Path, root: Path, head: str, clean: bool, accept: bool) -> int:
    """Alarms A1, A2 and A3 over one release run. Exit 0 no alarm or accepted, 1 alarm, 3 refused."""
    got = _admit(run_id, home, root, head, clean)
    if got is None:
        return 3
    man, slots = got
    base, weights = load(root), _weights(root)
    verdicts: dict[str, str] = {}
    alarms: list[str] = []
    base_reps: dict[str, list[Repeat]] = {}
    cand_reps: dict[str, list[Repeat]] = {}
    for task, row in slots.items():
        cand = repeats(row, weights)
        entry = base["tasks"].get(task)
        diff = comparable(entry["stamp"], {**man.stamp[task], "task_version": row[0].task_version}) if entry else []
        if entry is None or diff:
            why = f"differs in {', '.join(diff)}" if diff else "none stored"
            _err(f"gate: {task}: no baseline ({why}); trials recorded, nothing alarms")
            verdicts[task] = "no baseline"
            continue
        base_reps[task], cand_reps[task] = entry["repeats"], cand
        verdicts[task] = verdict(entry["repeats"], cand)
        if verdicts[task] in ("A1", "A2"):
            alarms.append(f"{verdicts[task]} {task}")
        elif verdicts[task] == "inconclusive":
            _err(f"gate: {task}: inconclusive, unknown or missing metrics")
    for key, cps in sorted(run_offline(root).items()):
        alarms += [f"A3 offline {key} {c.id} failed" for c in cps if not c.passed]
    if base["static"] is None:
        _err("gate: A3 ratio: no baseline, only the skill body cap applies")
    alarms += [f"A3 {a}" for a in a3_alarms(context_bytes(root), base["static"])]
    flipped = guard(base_reps, cand_reps)
    if flipped:
        _err(f"gate: saving rejected: quality lower: {', '.join(flipped)}")
    man.verdicts = verdicts
    if accept:
        man.accepted_alarms = list(alarms)
    for a in alarms:
        _err(f"accepted: {a}" if accept else f"alarm: {a} (run {run_id})")
    write_atomic(home / "bench" / "runs" / f"{run_id}.json", man.to_json())
    rates = {t: wilson_text(f"{sum(r.status == 'success' for r in row)}/{len(row)}") for t, row in slots.items()}
    _print({"run_id": run_id, "verdicts": verdicts, "alarms": alarms, "accepted": alarms if accept else [],
            "guard": flipped, "success_rate": rates}, verdicts, rates, alarms)
    return 0 if accept or not alarms else 1
