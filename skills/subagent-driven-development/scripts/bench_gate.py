"""Capability benchmark gate: verdicts A1 and A2 per task, the guard, the Wilson text and the release gate with A3
(design section 7). Stdlib only."""
# Complexity notation:
#   r = repeats of one task, c = checkpoints of one repeat, T = tasks of a run, t = trials of a run, k = manifest size
from __future__ import annotations  # O(1)
from pathlib import Path  # O(1)
import json  # O(1)
import math  # O(1)
import statistics  # O(1)
import sys  # O(1)

from bench_baseline import Repeat, _admissible, _at_head, _ledger, _slots, _weights, comparable, load, repeats, task_gap  # O(1)
from bench_offline import run_offline  # O(1)
from bench_record import RunManifest, TrialRecord  # O(1)
from bench_static import a3_alarms, context_bytes  # O(1)
from jsonfile import write_atomic  # O(1)

A2_FACTOR = 2.0  # O(1) candidate median over baseline maximum
REPEATS = 3  # O(1) a release run
_Z = 1.96  # O(1) 95 % Wilson interval
_EPS = 1e-9  # O(1)


def _usable(reps: list[Repeat], metric: str) -> bool:  # O(r)
    """Every repeat holds the metric; a token metric also needs `unknown_nodes` 0 (design section 7)."""
    if any(r.metrics.get(metric) is None for r in reps):  # O(r)
        return False  # O(1)
    return metric != "weighted_tokens" or all(not r.metrics.get("unknown_nodes") for r in reps)  # O(r)


def verdict(base: list[Repeat], cand: list[Repeat]) -> str:  # O(r log r)
    """One task: `no baseline`, `A1`, `A2`, `inconclusive` or `ok`."""
    if not base:  # O(1)
        return "no baseline"  # O(1)
    if not cand:  # O(1)
        return "inconclusive"  # O(1)
    base_ok = all(r.status == "success" for r in base)  # O(r)
    if base_ok and not any(r.status == "success" for r in cand):  # O(r)
        return "A1"  # O(1)
    if not (base_ok and all(r.status == "success" for r in cand)):  # O(r)
        return "ok"  # O(1) A2 needs success in every repeat on both sides
    metrics = [m for m in ("weighted_tokens", "work_s") if _usable(base, m) and _usable(cand, m)]  # O(r)
    if not metrics:  # O(1)
        return "inconclusive"  # O(1)
    for m in metrics:  # O(1)
        top = max(float(r.metrics[m] or 0) for r in base)  # O(r)
        if statistics.median(float(r.metrics[m] or 0) for r in cand) > A2_FACTOR * top + _EPS:  # O(r log r)
            return "A2"  # O(1)
    return "ok"  # O(1)


def _rate(reps: list[Repeat]) -> float:  # O(r)
    return sum(1 for r in reps if r.status == "success") / len(reps) if reps else 0.0  # O(r)


def _flipped(base: list[Repeat], cand: list[Repeat]) -> bool:  # O(r * c)
    """A checkpoint that earned its full weight in every baseline repeat earns less in a candidate repeat."""
    ids = set.intersection(*(set(r.checkpoints) for r in base)) if base else set()  # O(r * c)
    full = [i for i in ids if all(r.checkpoints[i][0] >= r.checkpoints[i][1] - _EPS for r in base)]  # O(r * c)
    miss = (0.0, 1.0)  # O(1) a checkpoint a candidate repeat lacks earned nothing
    return any(r.checkpoints.get(i, miss)[0] < r.checkpoints.get(i, miss)[1] - _EPS for i in full for r in cand)  # O(r * c)


def guard(base: dict[str, list[Repeat]], cand: dict[str, list[Repeat]]) -> list[str]:  # O(T * r * c)
    """The task ids whose success rate fell or whose full checkpoint flipped; tasks without a baseline are skipped."""
    out: list[str] = []  # O(1)
    for task, reps in cand.items():  # O(T)
        b = base.get(task) or []  # O(1)
        if b and reps and (_rate(reps) < _rate(b) - _EPS or _flipped(b, reps)):  # O(r * c)
            out.append(task)  # O(1)
    return out  # O(1)


def wilson_text(counts: str) -> str:  # O(1)
    """`k/n` as the success rate and its 95 % Wilson interval, two decimals; `n/a` for no trial."""
    k, _, n = counts.partition("/")  # O(1)
    s, total = int(k), int(n)  # O(1)
    if total <= 0:  # O(1)
        return "n/a"  # O(1)
    p, z2 = s / total, _Z * _Z  # O(1)
    den = 1 + z2 / total  # O(1)
    mid = (p + z2 / (2 * total)) / den  # O(1)
    half = _Z * math.sqrt(p * (1 - p) / total + z2 / (4 * total * total)) / den  # O(1)
    return f"{p:.2f} [{max(0.0, mid - half):.2f}, {min(1.0, mid + half):.2f}]"  # O(1)


def _err(msg: str) -> None:  # O(1)
    print(msg, file=sys.stderr)  # O(1)


def _admit(run_id: str, home: Path, root: Path, head: str, clean: bool) -> tuple[RunManifest, dict[str, list[TrialRecord]]] | None:  # O(t log t)
    """The manifest and the first valid attempt of every slot, or None after a refusal on stderr."""
    try:  # O(1)
        man = RunManifest.from_json((home / "bench" / "runs" / f"{run_id}.json").read_text(encoding="utf-8"))  # O(k)
    except (OSError, ValueError, KeyError, TypeError):  # O(1)
        _err(f"gate: no manifest for run {run_id}")  # O(1)
        return None  # O(1)
    tasks = sorted(man.stamp)  # O(T log T)
    if man.request.get("tier") != "release" or man.request.get("reps") != REPEATS or not tasks:  # O(1)
        _err(f"gate: run {run_id} is not a release run at {REPEATS} repeats")  # O(1)
        return None  # O(1)
    if not clean:  # O(1)
        _err("gate: the checkout is not clean")  # O(1)
        return None  # O(1)
    if not all(isinstance(s, dict) and _at_head(s, head) for s in man.stamp.values()):  # O(T)
        _err(f"gate: run {run_id} did not run on HEAD {head[:12]}")  # O(1)
        return None  # O(1)
    slots = _slots(_ledger(home, run_id), tasks, REPEATS)  # O(t log t)
    if slots is None:  # O(1)
        _err(f"gate: run {run_id} has an open slot")  # O(1)
        return None  # O(1)
    if not _admissible(man, slots):  # O(T * r)
        _err(f"gate: run {run_id} has a dirty or mixed-revision stamp")  # O(1)
        return None  # O(1)
    gap = task_gap(man, root)  # O(T log T)
    if gap:  # O(1)
        _err(f"gate: run {run_id}: {gap}")  # O(1)
        return None  # O(1)
    return man, slots  # O(1)


def _print(result: dict[str, object], verdicts: dict[str, str], rates: dict[str, str], alarms: list[str]) -> None:  # O(T)
    """Results on stdout: JSON when stdout is not a terminal, else one line per task (design section 11)."""
    if not sys.stdout.isatty():  # O(1)
        print(json.dumps(result, sort_keys=True))  # O(T)
        return  # O(1)
    for t in sorted(verdicts):  # O(T)
        print(f"{t}: {verdicts[t]}  success {rates[t]}")  # O(1)
    print(f"run_id={result['run_id']} alarms={len(alarms)}")  # O(1)


def gate(run_id: str, home: Path, root: Path, head: str, clean: bool, accept: bool) -> int:  # O(t * n + k) + spawn
    """Alarms A1, A2 and A3 over one release run. Exit 0 no alarm or accepted, 1 alarm, 3 refused."""
    got = _admit(run_id, home, root, head, clean)  # O(t log t)
    if got is None:  # O(1)
        return 3  # O(1)
    man, slots = got  # O(1)
    base, weights = load(root), _weights(root)  # O(k)
    verdicts: dict[str, str] = {}  # O(1)
    alarms: list[str] = []  # O(1)
    base_reps: dict[str, list[Repeat]] = {}  # O(1)
    cand_reps: dict[str, list[Repeat]] = {}  # O(1)
    for task, row in slots.items():  # O(T)
        cand = repeats(row, weights)  # O(r * n)
        entry = base["tasks"].get(task)  # O(1)
        diff = comparable(entry["stamp"], {**man.stamp[task], "task_version": row[0].task_version}) if entry else []  # O(1)
        if entry is None or diff:  # O(1)
            why = f"differs in {', '.join(diff)}" if diff else "none stored"  # O(1)
            _err(f"gate: {task}: no baseline ({why}); trials recorded, nothing alarms")  # O(1)
            verdicts[task] = "no baseline"  # O(1)
            continue  # O(1)
        base_reps[task], cand_reps[task] = entry["repeats"], cand  # O(1)
        verdicts[task] = verdict(entry["repeats"], cand)  # O(r log r)
        if verdicts[task] in ("A1", "A2"):  # O(1)
            alarms.append(f"{verdicts[task]} {task}")  # O(1)
        elif verdicts[task] == "inconclusive":  # O(1)
            _err(f"gate: {task}: inconclusive, unknown or missing metrics")  # O(1)
    for key, cps in sorted(run_offline(root).items()):  # O(c) + spawn
        alarms += [f"A3 offline {key} {c.id} failed" for c in cps if not c.passed]  # O(c)
    if base["static"] is None:  # O(1)
        _err("gate: A3 ratio: no baseline, only the skill body cap applies")  # O(1)
    alarms += [f"A3 {a}" for a in a3_alarms(context_bytes(root), base["static"])]  # O(files)
    flipped = guard(base_reps, cand_reps)  # O(T * r * c)
    if flipped:  # O(1)
        _err(f"gate: saving rejected: quality lower: {', '.join(flipped)}")  # O(1)
    man.verdicts = verdicts  # O(1)
    if accept:  # O(1)
        man.accepted_alarms = list(alarms)  # O(1)
    for a in alarms:  # O(alarms)
        _err(f"accepted: {a}" if accept else f"alarm: {a} (run {run_id})")  # O(1)
    write_atomic(home / "bench" / "runs" / f"{run_id}.json", man.to_json())  # O(k)
    rates = {t: wilson_text(f"{sum(r.status == 'success' for r in row)}/{len(row)}") for t, row in slots.items()}  # O(t)
    _print({"run_id": run_id, "verdicts": verdicts, "alarms": alarms, "accepted": alarms if accept else [],  # O(T)
            "guard": flipped, "success_rate": rates}, verdicts, rates, alarms)  # O(1)
    return 0 if accept or not alarms else 1  # O(1)
