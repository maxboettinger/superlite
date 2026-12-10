#!/usr/bin/env python3
"""A one-shot run setting for a measurement (#53): the next big enough build runs with it, nobody passes flags.

    experiment.py set --id ID [--prime full|slim] [--batch N] [--min-tasks N] [--runs N]
    experiment.py show | clear

Config arms (#682): per backlog batch, one run config out of a list, state in `<root>/.superlite/experiments.json`.

    experiment.py set --id ID --arms A,B[,C] [--batches N] [--margin PTS] [--min-per-arm N] [--force] [--seed N] [--root R]
    experiment.py next --batch B [--root R]     the arm of batch B (the same one when asked again)
    experiment.py report ID [--json] [--rows FILE] [--margin PTS] [--min N] [--root R]

`$SUPERLITE_HOME/experiment.json` (default `~/.superlite/`) holds the experiment. A sonnet `build_prime` without
`--prime` calls `claim`: the first plan with at least min_tasks tasks whose run has not dispatched yet takes one run (runs_left - 1, under a lock) and
its claim `{id, plan, prime, batch}` goes to `experiment.json` beside its prime (`.superlite/`); rebuilding that plan's
prime keeps the claim. `dispatch` without `--batch` and `history write` read the claim of their plan (`for_plan`), so
the run's dispatches use its batch and its history rows carry its id. Explicit `--prime`/`--batch` always win.
Stdlib only.
"""
from __future__ import annotations
from typing import Any
import argparse
import json
import random
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.metrics.experiment import *  # noqa: E402,F403 | the L1 part moved there (W2-B); flat callers keep these names
from superlite.metrics.experiment import _arms_path, _locked, _read_arms, _rows_file, _write  # noqa: E402,F401 | private names this file and tests read


def set_arms(root: str | Path, exp_id: str, arms: list[str], batches: int = 10, margin: float = 10.0, min_per_arm: int = 5, force: bool = False, seed: int | None = None) -> dict[str, Any]:
    """Start experiment exp_id over the named run configs. Refuses (ExperimentError) a corrupt store, a second active or
    reused id, fewer than two distinct arms, an unknown or identical config and more than one differing factor."""
    import run_config
    arms = list(arms)
    if len(arms) < 2 or len(set(arms)) != len(arms):
        raise ExperimentError("--arms needs at least two different run config names")
    if batches < 1:
        raise ExperimentError("--batches must be at least 1")
    with _locked(root):
        store = _read_arms(root)
        if exp_id in store["experiments"]:
            raise ExperimentError(f"experiment id {exp_id} was used before; pick a new id")
        if store["active"]:
            raise ExperimentError(f"experiment {store['active']} is still active; let it end or remove it first")
        try:
            res = {a: run_config.resolve(a, root) for a in arms}
        except run_config.ConfigError as e:
            raise ExperimentError(str(e)) from None
        factor = set()
        for a in arms[1:]:
            d = config_diff(res[arms[0]], res[a])
            if not d:
                raise ExperimentError(f"{arms[0]} and {a} have the same config")
            factor.update(d)
        factor = sorted(factor)
        if len(factor) > 1 and not force:
            raise ExperimentError(f"the arms differ in {len(factor)} factors ({', '.join(factor)}); the result could not "
                                  "say which one mattered. Change one, or pass --force")
        if seed is None:
            seed = random.SystemRandom().randrange(2 ** 31)
        k = random.Random(seed).randrange(len(arms))
        rot = arms[k:] + arms[:k]
        exp = {"id": exp_id, "arms": arms, "configs": {a: res[a]["id"] for a in arms}, "factor": factor,
               "batches": batches, "order": [rot[i % len(rot)] for i in range(batches)], "assigned": {},
               "margin": float(margin), "min_per_arm": int(min_per_arm), "seed": seed,
               "set": date.today().isoformat(), "ended": None}
        store["experiments"][exp_id] = exp
        store["active"] = exp_id
        _write(_arms_path(root), store)
        return exp


def _report(a: argparse.Namespace, root: Path) -> int:
    import report
    if a.rows:
        try:
            allrows = _rows_file(a.rows)
        except OSError as e:
            raise ExperimentError(f"{a.rows}: unreadable: {e}") from None
    else:
        import batch_cost
        allrows = batch_cost.read_rows(root)
    rows = [r for r in allrows if r.get("experiment") == a.id]
    exp = load_arms(root, a.id)
    if exp is None:
        arms = rows_arms(rows)
        if not a.rows or not arms:
            raise ExperimentError(f"unknown experiment {a.id}")
        exp = {"id": a.id, "arms": arms, "configs": {}, "margin": 10.0, "min_per_arm": 3}
    exp = dict(exp)
    if a.margin is not None:
        exp["margin"] = a.margin
    if a.min is not None:
        exp["min_per_arm"] = a.min
    rep = report.experiment_report(rows, exp)
    named: Any = exp["arms"]
    rep["excluded_arms"] = excluded_arms(rows, [x for x in named if isinstance(x, str)])
    if a.json:
        print(json.dumps(rep, indent=2, sort_keys=True))
    else:
        print(report.experiment_text(rep).rstrip("\n"))
        if rep["excluded_arms"]:
            print("excluded (arm not in the experiment): " + ", ".join(f"{k} {n}" for k, n in rep["excluded_arms"].items()))
    return 0


def _arms_main(a: argparse.Namespace) -> int:
    from superlite.core.git import main_root
    try:
        root = Path(a.root) if a.root else main_root(Path.cwd())
        if a.cmd == "set":
            if a.prime or a.batch is not None:
                raise ExperimentError("--arms cannot be combined with --prime or --batch")
            exp = set_arms(root, a.id, [x for x in a.arms.split(",") if x], a.batches, a.margin, a.min_per_arm,
                           a.force, a.seed)
            print(f"experiment {exp['id']}: arms {','.join(exp['arms'])}, factor {','.join(exp['factor'])}, "
                  f"{exp['batches']} batches, order {','.join(exp['order'])}")
        elif a.cmd == "next":
            r = assign(root, a.batch)
            if r is None:
                print("no active experiment")
            else:
                print(f"{a.batch} arm={r['arm']}: " + "sl backlog " + f"start {a.batch} --config {r['config']}")
                exp = load_arms(root, r["experiment"]) or {}
                if exp.get("ended") and list(exp["assigned"])[-1:] == [a.batch]:
                    print(f"experiment {exp['id']}: all {exp['batches']} batches assigned; ended")
        else:
            return _report(a, root)
    except (ExperimentError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("set")
    s.add_argument("--id", required=True)
    s.add_argument("--prime", choices=("full", "slim"))
    s.add_argument("--batch", type=int)
    s.add_argument("--min-tasks", type=int, default=0)
    s.add_argument("--runs", type=int, default=1)
    s.add_argument("--arms")
    s.add_argument("--batches", type=int, default=10)
    s.add_argument("--margin", type=float, default=10.0)
    s.add_argument("--min-per-arm", type=int, default=5)
    s.add_argument("--force", action="store_true")
    s.add_argument("--seed", type=int)
    s.add_argument("--root")
    n = sub.add_parser("next")
    n.add_argument("--batch", required=True)
    n.add_argument("--root")
    r = sub.add_parser("report")
    r.add_argument("id")
    r.add_argument("--json", action="store_true")
    r.add_argument("--rows")
    r.add_argument("--margin", type=float)
    r.add_argument("--min", type=int)
    r.add_argument("--root")
    sub.add_parser("show")
    sub.add_parser("clear")
    for sp in dict.fromkeys(sub.choices.values()):  # --plan after the verb is accepted and ignored (#1346)
        if "--plan" not in sp._option_string_actions:
            sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")
    a = ap.parse_args(argv)
    if a.cmd in ("next", "report") or (a.cmd == "set" and a.arms):
        return _arms_main(a)
    g = global_path()
    if a.cmd == "set":
        if a.batch is not None and a.batch < 1:
            ap.error("--batch must be at least 1")
        _write(g, {"id": a.id, "prime": a.prime, "batch": a.batch, "min_tasks": a.min_tasks, "runs_left": a.runs,
                   "set": date.today().isoformat()})
        print(g)
    elif a.cmd == "show":
        exp = load(g)
        if exp:
            print(json.dumps(exp, sort_keys=True))
    elif g.exists():  # clear
        g.unlink()
    return 0


if __name__ == "__main__":
    sys.exit(main())
