"""Experiments (#53, #682): the one-shot global experiment and its per-plan claim, and the config-arm store per backlog batch.

L1 part of scripts/experiment.py, which keeps the CLI and the report, and re-exports these names. `$SUPERLITE_HOME/experiment.json` holds the global experiment, `<root>/.superlite/experiments.json`
the arms. Stdlib and superlite.core only.
"""
from __future__ import annotations

import json
import random
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from superlite.core import jsonfile
from superlite.core.run_config import SECTIONS  # the config sections an arm may differ in
from superlite.metrics.history import home  # $SUPERLITE_HOME

if TYPE_CHECKING:
    from contextlib import AbstractContextManager as ContextManager

NAME = "experiment.json"


ARMS_NAME = "experiments.json"


class ExperimentError(ValueError):
    pass


def global_path() -> Path:
    return home() / NAME


def load(path: str | Path) -> dict[str, Any] | None:
    data = jsonfile.read_json(path)
    return data if isinstance(data, dict) else None


def _write(path: str | Path, data: dict[str, Any]) -> None:
    jsonfile.write_atomic(path, json.dumps(data, indent=2, sort_keys=True) + "\n")  # atomic


def for_plan(plan: str | Path, sl_dir: str | Path) -> dict[str, Any] | None:
    """The claim in sl_dir when it was made for this plan, else None."""
    c = load(Path(sl_dir) / NAME)
    return c if c and c.get("plan") == str(Path(plan).resolve()) else None


def claim(plan: str | Path, sl_dir: str | Path) -> dict[str, Any] | None:
    """This plan's claim: kept when it has one, else one run of the global experiment when the run has not
    dispatched yet (no agents in sl_dir/pool.json), the plan has at least min_tasks tasks and runs are left. None
    otherwise (also for an unreadable plan)."""
    mine = for_plan(plan, sl_dir)
    if mine:
        return mine
    g = global_path()
    if not g.is_file():
        return None
    if ((load(Path(sl_dir) / "pool.json") or {}).get("agents")):  # the run already dispatched: a mid-run rebuild
        return None  # stays on the settings it started with
    from superlite.core import plan as core_plan
    try:
        n = len(core_plan.Plan.load(str(plan)).tasks)
    except Exception:  # noqa: BLE001 | an unreadable plan claims nothing; build_prime reports it
        return None
    with jsonfile.locked(g.with_name(NAME + ".lock")):  # two builds starting at once: one claim
        exp = load(g)
        if not exp or int(exp.get("runs_left") or 0) < 1 or n < int(exp.get("min_tasks") or 0):
            return None
        exp["runs_left"] = int(exp["runs_left"]) - 1
        _write(g, exp)  # first: a crash after it loses the run instead of granting a second
        c = {"id": exp.get("id"), "plan": str(Path(plan).resolve()), "prime": exp.get("prime"), "batch": exp.get("batch")}
        _write(Path(sl_dir) / NAME, c)
        return c


def _arms_path(root: str | Path) -> Path:
    return Path(root) / ".superlite" / ARMS_NAME


def _read_arms(root: str | Path) -> dict[str, Any]:
    """The arms store; a missing file is empty, an unreadable one raises ExperimentError."""
    p = _arms_path(root)
    try:
        text = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"active": None, "experiments": {}}
    except OSError as e:
        raise ExperimentError(f"{p}: unreadable: {e}") from None
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("experiments"), dict):
        raise ExperimentError(f"{p}: not an experiments store; fix or remove the file")
    data.setdefault("active", None)
    return data


def _locked(root: str | Path) -> ContextManager[None]:  # the arms store lock; makes its folder
    p = _arms_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    return jsonfile.locked(p.with_name(ARMS_NAME + ".lock"))


def _flat(cfg: dict[str, Any]) -> dict[str, Any]:
    return {f"{s}.{k}": v for s in SECTIONS for k, v in (cfg.get(s) or {}).items()}


def config_diff(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    """Sorted dotted keys (`lead.model`) whose value differs between two resolved run configs."""
    fa, fb = _flat(a), _flat(b)
    return sorted(k for k in set(fa) | set(fb) if fa.get(k) != fb.get(k))


def set_arms(root: str | Path, exp_id: str, arms: list[str], batches: int = 10, margin: float = 10.0, min_per_arm: int = 5, force: bool = False, seed: int | None = None) -> dict[str, Any]:
    """Start experiment exp_id over the named run configs. Refuses (ExperimentError) a corrupt store, a second active or
    reused id, fewer than two distinct arms, an unknown or identical config and more than one differing factor."""
    from superlite.core import run_config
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


def assign(root: str | Path, batch: str) -> dict[str, Any] | None:
    """The arm of this batch in the active experiment (the next slot, kept for a batch asked twice); None without one.
    The last slot ends the experiment."""
    with _locked(root):
        store = _read_arms(root)
        for eid, old in store["experiments"].items():
            if isinstance(old, dict) and batch in (old.get("assigned") or {}):
                arm = old["assigned"][batch]
                return {"experiment": eid, "arm": arm, "config": arm}
        exp = store["experiments"].get(store["active"] or "")
        if not exp:
            return None
        arm = exp["assigned"].get(batch)
        if arm is None:
            arm = exp["order"][len(exp["assigned"])]
            exp["assigned"][batch] = arm
            if len(exp["assigned"]) >= exp["batches"]:
                exp["ended"] = date.today().isoformat()
                store["active"] = None
            _write(_arms_path(root), store)
        return {"experiment": exp["id"], "arm": arm, "config": arm}


def assignment(root: str | Path, batch: str) -> dict[str, Any] | None:
    """Read-only: the experiment and arm that batch was assigned to, else None (also for an unreadable store)."""
    try:
        store = _read_arms(root)
    except ExperimentError:
        return None
    for eid, exp in store["experiments"].items():
        if isinstance(exp, dict) and batch in (exp.get("assigned") or {}):
            return {"experiment": eid, "arm": exp["assigned"][batch]}
    return None


def load_arms(root: str | Path, exp_id: str) -> dict[str, Any] | None:
    """The stored record of exp_id, else None."""
    exp = _read_arms(root)["experiments"].get(exp_id)
    return exp if isinstance(exp, dict) else None


def _rows_file(path: str | Path) -> list[dict[str, Any]]:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    try:
        data = json.loads(text)
        if isinstance(data, list):
            return [r for r in data if isinstance(r, dict)]
    except ValueError:
        pass
    out = []
    for line in text.splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            out.append(r)
    return out


def rows_arms(rows: list[dict[str, Any]]) -> list[str]:  # every arm the rows name, first declared list first
    out: list[str] = []
    seed = next((r["arms"] for r in rows if isinstance(r.get("arms"), list) and any(isinstance(n, str) for n in r["arms"])), [])
    for n in seed:
        if isinstance(n, str) and n not in out:
            out.append(n)
    for r in rows:
        listed = r.get("arms")
        names: list[Any] = listed if isinstance(listed, list) else []
        for n in [*names, r.get("arm")]:
            if isinstance(n, str) and n not in out:
                out.append(n)
    return out


def excluded_arms(rows: list[dict[str, Any]], arms: list[str]) -> dict[str, int]:  # batches per arm outside arms
    """Counts each (batch, arm) pair whose newest batch or replay row is not skipped and whose arm is a str not in arms."""
    newest: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        if r.get("row") in ("batch", "replay"):
            newest[(repr(r.get("batch")), repr(r.get("arm")))] = r  # repr keys: a row's batch or arm may be unhashable
    out: dict[str, int] = {}
    for r in newest.values():
        arm = r.get("arm")
        if r.get("end") != "skipped" and isinstance(arm, str) and arm not in arms:
            out[arm] = out.get(arm, 0) + 1
    return out
