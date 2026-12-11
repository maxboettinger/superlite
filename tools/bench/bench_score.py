"""Capability benchmark score for optimisation sessions: run one task, print one flat JSON object for `hillclimb eval` (design section 8). Stdlib only."""
from __future__ import annotations
from pathlib import Path
from statistics import median
from typing import Any, Callable
import json
import sys

from tools.bench import bench_run
from tools.bench.bench_baseline import _ledger, _weights, comparable, load, repeats
from tools.bench.bench_gate import guard

_LAUNCH = Path(__file__).resolve().parents[1] / "_launch.py"  # the launcher that runs `bench` with this checkout importable


def _err(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _eval_line(task: str, reps: int, root: Path) -> str:
    try:
        launch = _LAUNCH.relative_to(root).as_posix()
    except ValueError:  # the launcher lives outside the checkout
        launch = _LAUNCH.as_posix()
    return f"hillclimb_eval=python3 {launch} bench score --task {task} --reps {reps}"


def score(task: str, reps: int, home: Path, root: Path, run: Callable[..., tuple[int, str | None]] = bench_run.run) -> int:
    """Run `task` `reps` times on `root` and score only the returned run id. 0 printed, 1 rejected, else the run's exit code."""
    home, root = Path(home), Path(root)
    code, run_id = run({"task": task, "reps": reps}, home, root, False, on_start=lambda r: _err(f"bench: run {r}"))
    if code != 0 or run_id is None:
        return code or 3
    recs = [r for r in _ledger(home, run_id) if r.task == task and r.status != "invalid"]
    if not recs:
        _err(f"score: run {run_id} has no valid trial of {task}")
        return 3
    cand = repeats(recs, _weights(root))
    entry = load(root)["tasks"].get(task)
    base = entry["repeats"] if entry else []
    differs = comparable(entry["stamp"], {**recs[0].stamp, "task_version": recs[0].task_version}) if entry else []
    if base and not differs:
        flipped = guard({task: base}, {task: cand})
        if flipped:
            _err("saving rejected: quality lower")
            _err("flipped: " + ", ".join(flipped))
            return 1
    else:
        _err("no baseline" + (f" (differs: {', '.join(differs)})" if differs else ""))
    out: dict[str, Any] = {"success_rate": sum(r.status == "success" for r in recs) / len(recs),
                           "score": sum(r.score or 0.0 for r in recs) / len(recs)}
    left: list[str] = []
    for name in sorted(cand[0].metrics):
        vals = [r.metrics.get(name) for r in cand]
        usable = all(v is not None for v in vals) and (name != "weighted_tokens" or not any(r.metrics.get("unknown_nodes") for r in cand))
        if usable:
            out[name] = float(median(v for v in vals if v is not None))
        else:
            left.append(name)
    if left:
        _err("left out, no value: " + ", ".join(left))
    _err(_eval_line(task, reps, root))
    print(json.dumps(out, sort_keys=True))
    return 0
