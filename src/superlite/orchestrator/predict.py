#!/usr/bin/env python3
"""predict.py: the stored predictor for task time, context and cost.

  predict.py --plan PLAN.md [--models config/models.json] [--coef config/predictor.json]
  predict.py --refit RESULTS.json|history.jsonl [...] [--coef config/predictor.json] [--out FILE] [--dry-run] [--holdout-runs N]

Reads each task's measurable features (Components, LOC owned, Tests: fast|slow, Model),
computes Est. time, Est. context and a per-task cost, and prints run totals as JSON.
Prices and speeds live in config/models.json; coefficients in config/predictor.json.
--refit fits the time coefficients to predicted-against-actual data (ridge toward the
current coefficients) and writes them back. --holdout-runs N first fits on all runs but the latest N and writes
only when that fit has a lower MAE on the held-out runs than the current coefficients; otherwise it writes nothing
and exits 1. Observations group by run id (a results record's run, else its file's stem) and runs order by date, then
run id; rows without a run id are skipped, and a (run, task) read twice counts once. `fit.holdout` names both errors. With LANG_MIN_ROWS history rows of the project's
language, its time is scaled by their median actual/predicted ratio (clamped). Stdlib only.

Live inputs (#605): with no explicit --coef and SUPERLITE_FORECAST_LIVE not "0", load_coef adds the project's
test-run minutes (test-cmd.json run_min, else the run ledgers) and the contention of other live runs
(predict_live.py): each task adds its test runs to its time, the size band's high end and the schedule tail rise,
and the JSON names them under `live`. A task owning only prose files (or Kind: prose) counts the prose
time and calls factors. Any failure reading them leaves the coefficients as they were.

Suite and review terms (#787): with live inputs, a task's existing test cases (its cmd= test files, else its owned test
files; counted statically per language) times the fitted seconds per case, plus the fitted per-run overhead (#1561: Theil-Sen over the newest 50 `- tests fast` ledger lines, from 3 distinct case counts, the largest at least twice the smallest, else no overhead and the 0.2 s prior), set the minutes of each test run when they
exceed the project's fast-run figure (`suite`). With `plan=`, a task of a package whose Review Focus line names `security`
or `auth` adds `review.rounds` review/fix rounds (`review`, priced on `review.model`). Both fold into est_time_min, only the review term adds
cost (cost.total); the suite term adds time only. `extra_min` names their minutes so lint SIZE can leave them out.
Final review (#1383): every plan's forecast adds the expected final-review rounds (`final_review`: the history mean of archived runs' metrics.jsonl, else a prior) to its time and cost as `totals.parts`.
Cost calibration (#1383): with COST_MIN_ROWS history rows of a model, its task cost is scaled by the median actual / predicted and gains the measured `rework` share (`cost_calibration`).
Slow tests (#1121): a `Tests: slow` task's minutes beyond its fast twin (the same features with `Tests: fast`, no suite term) are `slow_min`; they join `extra_min`, since splitting does not shrink them.
"""

from __future__ import annotations
from superlite.core.harness import SCRIPTS

import argparse
import datetime
import glob
import io
import json
import math
import os
import re
import shlex
import statistics
import sys
import time
from pathlib import Path
from collections.abc import Iterable
from typing import Any

SCRIPT_DIR = SCRIPTS
CONFIG_DIR = SCRIPT_DIR.parent / "config"

from superlite.core import plan as core_plan  # noqa: E402  (plan_tools imports this module lazily, so no cycle)


FINAL_REVIEW_DEFAULTS = {"rounds": 1.25, "round_min": 2.5, "usd_round": 0.5, "history_runs": 30, "history_min_runs": 5, "max_rounds": 8}


class PredictError(Exception):
    pass


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

def _load_json(path: Path, what: str) -> dict[str, Any]:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))  # read + JSON parse
    except FileNotFoundError as exc:
        raise PredictError(f"{what} not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise PredictError(f"{what} is not valid JSON ({path}): {exc}") from exc


def _factor(v: object) -> float | None:  # a cold factor counts when it is a number (no bool) of at least 1
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 1 else None


def cold_factor(config: dict[str, Any] | None = None, coef: dict[str, Any] | None = None) -> float:  # when coef is read
    """The factor on a warm run's predicted length for the first run in a fresh mutation, task or worker tree on a compiled stack (#1205, #1215): no compiled output survives a copy into a new path, so that run builds from scratch. test-cmd.json's cold_factor wins, then the predictor file's tests.cold_factor, then the default."""
    got = _factor((config or {}).get("cold_factor")) if isinstance(config, dict) else None
    if got is not None:
        return got
    if coef is None:
        try:
            coef = _load_json(CONFIG_DIR / "predictor.json", "predictor file")
        except Exception:  # noqa: BLE001
            coef = {}
    tests = coef.get("tests") if isinstance(coef, dict) else None
    got = _factor(tests.get("cold_factor")) if isinstance(tests, dict) else None
    return got if got is not None else float(TEST_COST_DEFAULTS["cold_factor"])


def load_models(path: str | Path | None = None) -> dict[str, Any]:
    data = _load_json(Path(path) if path else CONFIG_DIR / "models.json", "models file")
    mult = data.get("cache_write_multipliers", {"5m": 1.25, "1h": 2.0})
    for m in data.get("models", {}).values():
        m.setdefault("cache_write_5m", m["input"] * mult.get("5m", 1.25))
        m.setdefault("cache_write_1h", m["input"] * mult.get("1h", 2.0))
        m.setdefault("output_tps", 60)
    return data


HISTORY_MIN_ROWS = 30  # rows with loc and duration needed before history replaces the shipped coefficients
SLOW_MIN_ROWS = 8  # slow-test rows needed before a refit moves slow_tests_min off its prior
LANG_MIN_ROWS = 20  # history rows of one language needed before its time scale applies
LANG_CLAMP = (0.5, 3.0)  # bounds of a language's time scale
COST_MIN_ROWS = 20  # history rows of one model with a cost needed before its cost calibration applies
COST_CLAMP = (0.5, 6.0)  # bounds of a model's cost scale
REWORK_CLAMP = (0.0, 2.0)  # bounds of a model's rework share
_HIST_CACHE: dict[tuple[str, int, int], tuple[dict[str, Any] | None, dict[str, Any], dict[str, Any]]] = {}
LIVE_ENV = "SUPERLITE_FORECAST_LIVE"  # "0" turns the live inputs off
LIVE_TTL = 10.0  # seconds a read of the live inputs is reused
_LIVE_CACHE: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}
TEST_COST_DEFAULTS: dict[str, Any] = {"runs": {"fast": 3, "slow": 3, "build": 1}, "included_run_min": 0.5, "included_full_min": 1.0, "case_s": 0.2, "cold_factor": 2.2}
REVIEW_DEFAULTS: dict[str, Any] = {"words": ["security", "auth"], "rounds": 2.0, "round_min": 2.5, "model": "opus", "cost_factor": 1.0}  # #787 review rounds of a flagged package
_PY_CASE = r"^\s*(?:async\s+)?def\s+(test\w*)\s*\("
_JS_CASE = r"^\s*(?:it|test)(?:\.\w+)?\s*\("
CASE_RES = {".py": _PY_CASE, ".swift": r"^\s*(?:@Test\b|(?:override\s+)?func\s+test\w*\s*\()", ".go": r"^func\s+Test\w*\s*\(",
            ".rs": r"#\[(?:tokio::)?test\]", ".kt": r"@Test\b", ".java": r"@Test\b", ".rb": r"^\s*(?:it\s+['\"]|def\s+test_)"}
CASE_RES.update({e: _JS_CASE for e in (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")})
_CASE_CACHE: dict[tuple[str, int, int], int] = {}  # (path, mtime_ns, size) -> case count
PROSE_DEFAULTS: dict[str, Any] = {"extensions": [".md", ".mdx", ".markdown", ".rst", ".txt", ".adoc"], "time_factor": 2.0, "calls_factor": 3.0}


def history_observations(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Refit observations from history rows (aggregates only): loc, components, tests and duration."""
    obs: list[dict[str, Any]] = []
    for r in rows:
        loc, secs = r.get("loc"), r.get("duration_s")
        if isinstance(loc, (int, float)) and isinstance(secs, (int, float)) and secs > 0:
            obs.append({"components": float(r.get("components") or 1.0), "loc": float(loc), "slow": r.get("tests") == "slow",
                        "model": r.get("model"), "actual": secs / 60.0, "overhead": None, "language": r.get("language"),
                        "run": r.get("run"), "task": r.get("task"), "date": r.get("date")})
    return obs


def language_scales(obs: list[dict[str, Any]], models: dict[str, Any], coef: dict[str, Any]) -> dict[str, Any]:
    """{language: (rows, scale)}: the median actual / predicted per language with at least LANG_MIN_ROWS rows, clamped.
    The prediction is recomputed from each row's features under coef (unscaled), never the row's stored pred_min."""
    ratios: dict[str, list[float]] = {}
    for o in obs:
        if o.get("language") in (None, "unknown"):
            continue
        try:
            model = resolve_model(o["model"], models, coef)
        except PredictError:
            continue
        pred = time_from({"components": o["components"], "loc": o["loc"], "tests": "slow" if o["slow"] else "fast"}, model, models, coef)
        if pred > 0:
            ratios.setdefault(o["language"], []).append(o["actual"] / pred)
    lo, hi = LANG_CLAMP
    return {k: (len(v), round(min(hi, max(lo, statistics.median(v))), 3)) for k, v in sorted(ratios.items()) if len(v) >= LANG_MIN_ROWS}


def feats_peak(loc: float, coef: dict[str, Any]) -> int:  # context_from without docs and reads
    c = coef["context"]
    return int(round(c["prefix"] + (c["base"] + c["per_loc"] * loc) * c["margin"]))


def cost_scales(rows: list[dict[str, Any]], models: dict[str, Any], coef: dict[str, Any]) -> dict[str, Any]:
    """{model: {"rows", "scale", "rework"}} for models with at least COST_MIN_ROWS rows: the median actual / predicted
    cost and the rework share of the cost, both clamped. The prediction is recomputed from each row's features."""
    seen: dict[str, list[tuple[float, float, float]]] = {}  # model -> (ratio, cost, rework)
    for r in rows:
        loc, usd = r.get("loc"), r.get("cost_usd")
        if not (isinstance(loc, (int, float)) and isinstance(usd, (int, float)) and usd > 0 and r.get("model")):
            continue
        try:
            model = resolve_model(r["model"], models, coef)
        except PredictError:
            continue
        comp = r.get("components")
        feats = {"components": comp if isinstance(comp, (int, float)) and comp > 0 else 1, "loc": loc, "tests": r.get("tests") or "fast"}
        pred = cost_from(feats, feats_peak(loc, coef), model, models, coef)["usd"]["total"]
        if pred > 0:
            rw = r.get("rework_cost")
            seen.setdefault(model, []).append((usd / pred, usd, rw if isinstance(rw, (int, float)) and rw > 0 else 0))
    clamp = lambda v, b: round(min(b[1], max(b[0], v)), 3)  # noqa: E731
    return {m: {"rows": len(v), "scale": clamp(statistics.median(x[0] for x in v), COST_CLAMP),
                "rework": clamp(sum(x[2] for x in v) / sum(x[1] for x in v), REWORK_CLAMP)}
            for m, v in sorted(seen.items()) if len(v) >= COST_MIN_ROWS}


def project_language() -> str:
    """The language of the project the tools run in: the folder holding `.superlite/` above the cwd, else the cwd."""
    from superlite.metrics import history
    from superlite.testing import runner_core
    return history.detect_language(runner_core.project_root(Path.cwd()) or Path.cwd())


def load_coef(path: str | Path | None = None) -> dict[str, Any]:
    """Shipped coefficients; with no explicit path and at least HISTORY_MIN_ROWS usable history rows
    (`$SUPERLITE_HOME/history.jsonl`) the refit from history instead (deterministic: same rows, same fit).
    With no explicit path, the project's language scale from history (language_scales) goes to time.language_scale."""
    coef = _load_json(Path(path) if path else CONFIG_DIR / "predictor.json", "predictor file")
    if path:
        return coef
    return _with_live(_history_coef(coef))


def _with_live(coef: dict[str, Any]) -> dict[str, Any]:
    """coef with the live inputs applied; any failure, or SUPERLITE_FORECAST_LIVE=0, keeps coef."""
    if os.environ.get(LIVE_ENV) == "0":
        return coef
    try:
        live = live_inputs(coef)  # cached, else the reads
        return apply_live(coef, live) if live else coef
    except Exception:  # noqa: BLE001
        return coef


def _history_coef(coef: dict[str, Any]) -> dict[str, Any]:  # with enough history
    try:  # history never breaks a prediction
        from superlite.metrics import history
        hp = history.home() / "history.jsonl"
        key = (str(hp), hp.stat().st_mtime_ns, hp.stat().st_size) if hp.is_file() else None
        if key is None:
            return coef
        if key not in _HIST_CACHE:
            rows = history.read_rows(hp)
            obs = history_observations(rows)
            fitted = None
            models = load_models()
            if len(obs) >= int(os.environ.get("SUPERLITE_HISTORY_MIN", HISTORY_MIN_ROWS)):
                fitted, _ = refit(obs, models, coef)
                fitted["fit"]["source"] = "history"
            _HIST_CACHE[key] = (fitted, language_scales(obs, models, fitted or coef), cost_scales(rows, models, fitted or coef))
        fitted, scales, calibration = _HIST_CACHE[key]
        out = json.loads(json.dumps(fitted or coef))  # a copy: the cached fit stays unscaled
        if calibration:
            out["cost_calibration"] = json.loads(json.dumps(calibration))  # a copy of the cached value
        lang = project_language()
        if lang in scales:
            rows, scale = scales[lang]
            out["time"]["language_scale"] = scale
            out["language"] = {"name": lang, "rows": rows, "scale": scale}
        return out
    except Exception:  # noqa: BLE001
        return coef


def live_inputs(coef: dict[str, Any]) -> dict[str, Any] | None:  # cached; else the reads of predict_live
    """The project's test minutes and the contention, read once per LIVE_TTL seconds."""
    from superlite.testing import runner_core
    from superlite.core import state
    root = runner_core.project_root(Path.cwd()) or Path.cwd()
    key = (str(root.resolve()), str(state.home()), os.environ.get("SUPERLITE_USER_TEST_CMD", ""))
    hit = _LIVE_CACHE.get(key)
    if hit and time.monotonic() - hit[0] < LIVE_TTL:
        return hit[1]
    live = _read_live(root, coef)
    _LIVE_CACHE[key] = (time.monotonic(), live)
    return live


def _read_live(root: Path, coef: dict[str, Any]) -> dict[str, Any]:
    from superlite.orchestrator import predict_live
    tests = predict_live.project_tests(root, coef.get("tests") or {})
    cfg = dict(TEST_COST_DEFAULTS, **(coef.get("tests") or {}))
    tests: dict[str, Any] = dict(tests, case_s=float(cfg["case_s"]), case_source="prior")
    tests["run_overhead_s"] = 0.0
    try:  # per-run overhead and seconds per case from the ledgers; any failure keeps the prior
        fit = ledger_case_fit(predict_live.ledger_paths(root, int(cfg.get("history_files", 20))), int(cfg.get("history_keep", 50)))
        if fit and fit[2] >= max(int(cfg.get("history_min_runs", 3)), 1):
            tests["run_overhead_s"], tests["case_s"], tests["case_source"] = fit[0], fit[1], "history"
    except Exception:  # noqa: BLE001
        pass
    out = {"tests": tests, "contention": predict_live.contention(root, coef.get("contention") or {}, tests.get("slots")), "root": str(root)}
    try:  # the mean final-review rounds of archived runs; any failure leaves it out
        fcfg = dict(FINAL_REVIEW_DEFAULTS, **(coef.get("final_review") or {}))
        rounds = history_final_rounds(root, int(fcfg["history_runs"]), int(fcfg["max_rounds"]))
        if len(rounds) >= max(int(fcfg["history_min_runs"]), 1):
            out["final_review"] = {"rounds": round(statistics.mean(rounds), 3), "runs": len(rounds)}
    except Exception:  # noqa: BLE001
        pass
    return out


def final_review(coef: dict[str, Any]) -> dict[str, Any]:  # the expected final-review rounds, minutes and dollars of one plan
    cfg = dict(FINAL_REVIEW_DEFAULTS, **(coef.get("final_review") or {}))
    rounds, source = float(cfg["rounds"]), "prior"
    hist = (coef.get("live") or {}).get("final_review")
    if hist and rounds > 0:  # a configured 0 is the off switch
        rounds, source = float(hist["rounds"]), f"history ({hist['runs']} runs)"
    return {"rounds": rounds, "round_min": float(cfg["round_min"]), "min": round(rounds * float(cfg["round_min"]), 3),
            "usd": round(rounds * float(cfg["usd_round"]), 6), "source": source}


def final_review_rounds(metrics_path: Path) -> int:  # distinct final-reviewer agents launched or stopped
    agents = set()
    try:
        with open(metrics_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict) and e.get("ev") in ("launch", "stop") and str(e.get("type") or "").endswith("final-reviewer"):
                    agents.add(str(e.get("agent_id")))
    except OSError:
        return 0
    return len(agents)


def history_final_rounds(root: Path, keep: int = 30, max_rounds: int = 8) -> list[int]:
    from superlite.orchestrator import predict_live
    found = []  # (mtime, path)
    for co in predict_live.checkouts(root):
        for m in glob.glob(str(co / ".superlite" / "runs" / "*" / "metrics.jsonl")):
            try:
                found.append((os.path.getmtime(m), m))
            except OSError:
                continue
    found.sort(reverse=True)  # newest first
    counts = []  # rounds of the newest `keep` runs only
    for _, m in found[:max(keep, 0)]:
        n = final_review_rounds(Path(m))
        for r in glob.glob(str(Path(m).parent / "remote" / "*" / "metrics.jsonl")):
            n += final_review_rounds(Path(r))
        counts.append(n)
    return [n for n in counts if 0 < n <= max_rounds]


def ledger_case_fit(paths: Iterable[str | Path], keep: int = 50) -> tuple[float, float, int] | None:
    """Theil-Sen fit of the newest `- tests fast` ledger lines: (overhead seconds a run, seconds a case, lines); None under 3 case counts or when the largest is under twice the smallest."""
    from superlite.testing import runner_core
    pts: list[tuple[int, float]] = []
    for p in paths:
        try:
            lines = Path(p).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            m = runner_core.TESTS.match(line)
            if not m or m.group(1) != "fast" or len(pts) >= keep:
                continue
            n, secs = int(m.group(2)) + int(m.group(3)), float(m.group(5))
            if n >= 1 and secs > 0:
                pts.append((n, secs))
    counts = {n for n, _ in pts}
    if len(counts) < 3 or max(counts) < 2 * min(counts):
        return None
    slopes = [(b[1] - a[1]) / (b[0] - a[0]) for i, a in enumerate(pts) for b in pts[i + 1:] if a[0] != b[0]]
    slope = max(statistics.median(slopes), 0.0)
    overhead = max(statistics.median(s - slope * n for n, s in pts), 0.0)
    return round(overhead, 1), round(slope, 4), len(pts)


def count_cases(path: Path) -> int:  # cached on path, mtime_ns and size
    """Test cases a file holds, counted statically by its extension; 0 for a missing file or an unknown extension."""
    path = Path(path)
    pat = CASE_RES.get(path.suffix.lower())
    try:
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
        if pat is None or not path.is_file():
            return 0
        if key not in _CASE_CACHE:
            _CASE_CACHE[key] = len(re.findall(pat, path.read_text(encoding="utf-8", errors="replace"), re.M))
        return _CASE_CACHE[key]
    except OSError:
        return 0


def suite_cases(task: core_plan.Task, root: str | Path) -> tuple[list[str], int]:
    """(files, cases): the existing test files a task's runs rerun (relative paths) and their case count."""
    root = Path(root).resolve()
    from superlite.testing import testcmd  # lazy

    def under(rel: str) -> Path | None:  # an existing regular file below root, else None
        f = (root / rel).resolve()
        return f if f.is_file() and (f == root or root in f.parents) else None

    files: list[str] = []
    cases = 0
    cmd = testcmd.task_command(task.field_text("tests"))
    if cmd:
        try:  # an unbalanced quote counts nothing
            toks = shlex.split(cmd)
        except ValueError:
            return [], 0
        words: set[str] | None = None
        skip = set()
        for i, tk in enumerate(toks):
            if tk == "-k" and i + 1 < len(toks):
                ws = {w.lower() for w in re.findall(r"\w+", toks[i + 1])}
                words = None if "not" in ws else ws - {"and", "or"}  # a negated filter counts the whole file
                skip.add(i + 1)
        for i, tk in enumerate(toks):
            if i in skip or tk.startswith("-"):
                continue
            rel, sep, name = tk.partition("::")
            f = under(rel) if testcmd.is_test_path(rel) else None  # only test files count
            if f is None:
                continue
            rp = f.relative_to(root).as_posix()
            if rp in files and not sep:
                continue
            if rp not in files:
                files.append(rp)
            if sep and name:  # path::name is one case
                cases += 1
            elif words is not None and f.suffix.lower() == ".py":
                names = re.findall(_PY_CASE, f.read_text(encoding="utf-8", errors="replace"), re.M)
                cases += sum(1 for n in names if any(w in n.lower() for w in words))
            else:
                cases += count_cases(f)
        if files:  # a command naming no test file falls through to the owned files
            return files, cases
    for o in testcmd.verify_paths([str(x) for x in (task.owns or [])]):
        if not testcmd.is_test_path(o):
            continue
        f = under(o)
        if f is not None and f.relative_to(root).as_posix() not in files:
            files.append(f.relative_to(root).as_posix())
            cases += count_cases(f)
    return files, cases


def suite_info(task: core_plan.Task, coef: dict[str, Any]) -> dict[str, Any] | None:  # with live inputs, else None
    """{files, cases, case_s, overhead_s (above 0), run_min} of the task's existing test cases; None without live inputs, a root or cases."""
    lv = coef.get("live") or {}
    if not lv.get("root"):
        return None
    try:  # a failure leaves the term at 0
        files, cases = suite_cases(task, lv["root"])
    except Exception:  # noqa: BLE001
        return None
    cfg = dict(TEST_COST_DEFAULTS, **(coef.get("tests") or {}))
    case_s = _num_or_none((lv.get("tests") or {}).get("case_s"))
    case_s = float(cfg["case_s"]) if case_s is None else case_s
    overhead_s = _num_or_none((lv.get("tests") or {}).get("run_overhead_s")) or 0.0
    if cases <= 0 or (case_s <= 0 and overhead_s <= 0):
        return None
    out: dict[str, Any] = {"files": files, "cases": cases, "case_s": case_s}
    if overhead_s > 0:
        out["overhead_s"] = overhead_s
    out["run_min"] = round((overhead_s + cases * case_s) / 60.0, 3)
    return out


def _num_or_none(v: object) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def test_extra_min(feats: dict[str, Any], coef: dict[str, Any]) -> float:
    """Minutes the task's test runs add beyond what the time coefficients already hold (0 without live inputs)."""
    lv = coef.get("live") or {}
    fast = _num_or_none((lv.get("tests") or {}).get("fast_min"))
    suite = _num_or_none(feats.get("suite_run_min"))
    if fast is None and suite is None:
        return 0.0
    run_min = max(fast or 0.0, suite or 0.0)  # the suite replaces the fast-run figure, never adds to it
    cfg = dict(TEST_COST_DEFAULTS, **(coef.get("tests") or {}))
    mode = feats.get("tests")
    runs = cfg["runs"].get(mode, cfg["runs"]["fast"])  # unknown: fast
    factor = _num_or_none((lv.get("contention") or {}).get("factor")) or 1.0
    slow = coef["time"]["slow_tests_min"] if mode == "slow" else 0.0
    return max(0.0, runs * run_min * factor - runs * cfg["included_run_min"] - slow)


def apply_live(coef: dict[str, Any], live: dict[str, Any]) -> dict[str, Any]:
    """A copy of coef with the live inputs: a `live` block, size_band.high_min and schedule.tail_min raised."""
    out = json.loads(json.dumps(coef))
    band, sched = out.setdefault("size_band", {"low_min": 1.5, "high_min": 6.0}), out.setdefault("schedule", {"tail_min": 3.5})
    base = {"tail_min": sched.get("tail_min", 3.5), "high_min": band.get("high_min", 6.0)}
    out["live"] = {"tests": live.get("tests") or {}, "contention": live.get("contention") or {}, "base": base}
    if live.get("final_review"):
        out["live"]["final_review"] = live["final_review"]
    if live.get("root"):
        out["live"]["root"] = live["root"]
    task_min = round(test_extra_min({"tests": "fast"}, out), 3)
    full = _num_or_none((live.get("tests") or {}).get("full_min"))
    cfg = dict(TEST_COST_DEFAULTS, **(coef.get("tests") or {}))
    ff = _num_or_none((live.get("contention") or {}).get("full_factor")) or 1.0
    tail_add = round(max(0.0, full * ff - cfg["included_full_min"]), 3) if full is not None else 0.0
    out["live"]["task_test_min"], out["live"]["tail_add_min"] = task_min, tail_add
    if task_min > 0:
        band["high_min"] = round(base["high_min"] + task_min, 3)
    if tail_add > 0:
        sched["tail_min"] = round(base["tail_min"] + tail_add, 3)
    return out


def strip_live(coef: dict[str, Any]) -> dict[str, Any]:
    """A copy of coef without the live block, the band and tail back to their base values."""
    out = json.loads(json.dumps(coef))
    lv = out.pop("live", None)
    if lv and lv.get("base"):
        if lv.get("task_test_min", 0) > 0 and "size_band" in out:
            out["size_band"]["high_min"] = lv["base"]["high_min"]
        if lv.get("tail_add_min", 0) > 0 and "schedule" in out:
            out["schedule"]["tail_min"] = lv["base"]["tail_min"]
    return out


def is_prose(task: core_plan.Task, coef: dict[str, Any]) -> bool:
    """Kind: prose, or every owned file has a prose extension; Kind: mechanical never."""
    kind = str(task.field_text("kind") or "").lower()
    if "mechanical" in kind:
        return False
    if "prose" in kind:
        return True
    exts = tuple(e.lower() for e in (coef.get("prose") or PROSE_DEFAULTS)["extensions"])
    owns = [o for o in (getattr(task, "owns", None) or []) if str(o).strip()]
    return bool(owns) and all(str(o).strip().lower().endswith(exts) for o in owns)


def resolve_model(name: str | None, models: dict[str, Any], coef: dict[str, Any]) -> str:
    table = models["models"]
    wanted = (name or coef.get("default_model", "sonnet")).lower()
    if wanted in table:
        return str(wanted)
    for key in table:
        if key in wanted:  # substring test on short names
            return str(key)
    raise PredictError(f"unknown model {name!r}; known: {', '.join(table)}")


# --------------------------------------------------------------------------
# Prediction
# --------------------------------------------------------------------------

def speed_scale(model: str, models: dict[str, Any], coef: dict[str, Any]) -> float:
    ref = models["models"][coef.get("reference_model", "sonnet")]["output_tps"]
    return float(ref / models["models"][model]["output_tps"])


def time_from(feats: dict[str, Any], model: str, models: dict[str, Any], coef: dict[str, Any]) -> float:
    t = coef["time"]
    total: float = (t["base_min"] + t["per_component_min"] * feats["components"]
            + (t["slow_tests_min"] if feats["tests"] == "slow" else 0.0)
            + t["per_loc_min"] * feats["loc"] * speed_scale(model, models, coef)) * t.get("language_scale", 1.0) \
        * (float((coef.get("prose") or PROSE_DEFAULTS)["time_factor"]) if feats.get("prose") else 1.0) + test_extra_min(feats, coef)
    return total


def context_from(task: core_plan.Task, feats: dict[str, Any], coef: dict[str, Any]) -> int:
    c = coef["context"]
    docs = feats.get("docs_chars")
    if docs is None:
        docs = len(task.text)
    reads = feats.get("reads_loc")
    if reads is None:
        reads = len(task.consumes) * c["read_loc_per_consume"]
    var = c["base"] + c["per_loc"] * feats["loc"] + c["per_doc_char"] * docs + c["per_read_loc"] * reads
    return int(round(c["prefix"] + var * c["margin"]))


def cost_from(feats: dict[str, Any], peak: int, model: str, models: dict[str, Any], coef: dict[str, Any]) -> dict[str, Any]:
    c, price = coef["cost"], models["models"][model]
    prefix = coef["context"]["prefix"]
    calls = c["calls_base"] + c["calls_per_100_loc"] * feats["loc"] / 100
    if feats.get("prose"):
        calls *= float((coef.get("prose") or PROSE_DEFAULTS)["calls_factor"])
    variable = max(0, peak - prefix)
    avg_ctx = prefix + variable / 2
    tokens = {
        "input": c["fresh_input_tokens"],
        "output": feats["loc"] * c["output_per_loc"] + calls * c["output_per_call"],
        "cache_write": variable,
        "cache_read": calls * avg_ctx,
    }
    write_price = price["cache_write_1h" if c.get("cache_ttl") == "1h" else "cache_write_5m"]
    per_m = {"input": price["input"], "output": price["output"], "cache_write": write_price,
             "cache_read": price["cache_read"]}
    cost = {k: tokens[k] * per_m[k] / 1e6 for k in tokens}
    cost["total"] = sum(cost.values())
    return {"usd": {k: round(v, 6) for k, v in cost.items()}, "tokens": {k: int(round(v)) for k, v in tokens.items()}}


def task_features(task: core_plan.Task, coef: dict[str, Any]) -> tuple[dict[str, Any], str]:
    raw = task.features
    d = coef["defaults"]
    feats = {
        "components": raw.get("components", d["components"]),
        "loc": raw.get("loc", d["loc"]),
        "tests": raw.get("tests", d["tests"]),
        "model": raw.get("model"),
        "kind": raw.get("kind"),  # mechanical|design, informational
        "docs_chars": raw.get("docs_chars"),
        "reads_loc": raw.get("reads_loc"),
        "prose": True if is_prose(task, coef) else None,
    }
    if "live" in coef:
        info = suite_info(task, coef)
        if info:
            feats["suite_run_min"] = info["run_min"]
    source = "features" if task.has_features else ("parenthetical" if "loc" in raw else "defaults")
    return feats, source


def _section_name(plan: core_plan.Plan, task: core_plan.Task) -> str:  # the task's `## ` section, `Package:` and a trailing (...) stripped; "" when none
    name = ""
    for i, ln in enumerate(plan.lines[: task.line + 1]):
        if not plan.fenced[i] and re.match(r"^## (?!#)", ln):
            name = re.sub(r"\s*\([^()]*\)\s*$", "", re.sub(r"(?i)^package:\s*", "", ln[3:].strip())).strip().lower()
    return name


def security_review(task: core_plan.Task, plan: core_plan.Plan | None, coef: dict[str, Any]) -> list[str]:
    """Why a task's package is security-flagged: Review Focus lines of its package naming a `review.words` word."""
    cfg = dict(REVIEW_DEFAULTS, **(coef.get("review") or {}))
    if plan is None or float(cfg["rounds"]) <= 0:
        return []
    words = {str(w).lower() for w in cfg["words"]}
    parts = {seg.lower() for o in task.owns for seg in re.split(r"[/.]", o)}
    sec = _section_name(plan, task)
    if sec:
        parts.add(sec)
    focus = core_plan.review_focus_cases(plan)
    return [f"Review Focus {pkg}: {', '.join(sorted(cases & words))}" for pkg, cases in focus.items() if pkg in parts and cases & words]


def predict_task(task: core_plan.Task, models: dict[str, Any], coef: dict[str, Any], plan: core_plan.Plan | None = None) -> dict[str, Any]:
    feats, source = task_features(task, coef)
    model = resolve_model(feats["model"], models, coef)
    minutes = time_from(feats, model, models, coef)
    peak = context_from(task, feats, coef)
    cost = cost_from(feats, peak, model, models, coef)
    cal = (coef.get("cost_calibration") or {}).get(model)
    if cal:  # history scales the cost, not the tokens or minutes (#1383)
        usd_cal = {k: round(cost["usd"][k] * cal["scale"], 6) for k in ("input", "output", "cache_write", "cache_read")}
        scaled = cost["usd"]["total"] * cal["scale"]
        usd_cal["rework"] = round(scaled * cal["rework"], 6)
        usd_cal["total"] = round(scaled + scaled * cal["rework"], 6)
        cost["usd"] = usd_cal
    extra = 0.0  # minutes of the suite and review terms
    suite = None
    no_suite = {k: v for k, v in feats.items() if k != "suite_run_min"}
    slow_min = 0.0  # minutes a Tests: slow task adds beyond its fast twin (#1121)
    if feats["tests"] == "slow":
        slow_min = round(max(0.0, time_from(no_suite, model, models, coef) - time_from(dict(no_suite, tests="fast"), model, models, coef)), 3)
        extra += slow_min
    info = suite_info(task, coef) if "live" in coef else None
    if info:
        gain = round(test_extra_min(feats, coef) - test_extra_min(no_suite, coef), 3)
        if gain > 0:
            suite = dict(info, extra_min=gain)
            extra += gain
    review: dict[str, Any] | None = None
    usd = 0.0
    why = []
    try:  # a failure reading the plan leaves the review term at 0
        why = security_review(task, plan, coef)
    except Exception:  # noqa: BLE001
        why = []
    if why:
        try:  # a bad review setting leaves the term at 0
            rc = dict(REVIEW_DEFAULTS, **(coef.get("review") or {}))
            rmodel = str(rc["model"]).lower()
            rmodel = rmodel if rmodel in models["models"] else model
            rounds = float(rc["rounds"])
            usd = round(rounds * float(rc["cost_factor"]) * cost_from(feats, peak, rmodel, models, coef)["usd"]["total"], 6)
            review = {"why": why, "rounds": rounds, "model": rmodel, "min": round(rounds * float(rc["round_min"]), 3), "usd": usd}
        except (TypeError, ValueError, KeyError):
            review = None
    if review:
        extra += review["min"]
        minutes += review["min"]
        cost["usd"] = dict(cost["usd"], review=usd, total=round(cost["usd"]["total"] + usd, 6))
    out = {
        "task": task.id,
        "model": model,
        "features": {k: v for k, v in feats.items() if v is not None},
        "source": source,
        "est_time_min": round(minutes, 3),
        "est_context": peak,
        "est_context_k": round(peak / 1000),
        "stated_time_min": task.stated_time,
        "stated_context": task.stated_context,
        "cost": cost["usd"],
        "tokens": cost["tokens"],
    }
    if "live" in coef:
        out["test_min"] = round(test_extra_min(feats, coef), 3)
    if cal:
        out["cost_calibration"] = cal
    if slow_min > 0:
        out["slow_min"] = slow_min
    if suite:
        out["suite"] = suite
    if review:
        out["review"] = review
    if suite or review or slow_min > 0:
        out["extra_min"] = round(extra, 3)
    return out


def predict_plan(plan: core_plan.Plan, models: dict[str, Any], coef: dict[str, Any]) -> dict[str, Any]:
    tasks = {}
    totals = {"input": 0.0, "output": 0.0, "cache_write": 0.0, "cache_read": 0.0, "total": 0.0}
    minutes = 0.0
    for t in plan.tasks:
        p = predict_task(t, models, coef, plan=plan)
        tasks[t.id] = p
        minutes += p["est_time_min"]
        for k in ("input", "output", "cache_write", "cache_read", "total"):
            totals[k] += p["cost"][k]
        for k in ("review", "rework"):
            if k in p["cost"]:
                totals[k] = totals.get(k, 0.0) + p["cost"][k]
    out = {
        "tasks": tasks,
        "totals": {
            "tasks": len(tasks),
            "sum_task_min": round(minutes, 3),
            "cost_usd": {k: round(v, 6) for k, v in totals.items()},
        },
    }
    fr = final_review(coef)
    out["final_review"] = fr
    out["totals"]["extra_min"], out["totals"]["parts"] = fr["min"], {"final_review": fr["min"]}
    out["totals"]["cost_usd"]["final_review"] = fr["usd"]
    out["totals"]["cost_usd"]["total"] = round(out["totals"]["cost_usd"]["total"] + fr["usd"], 6)
    if coef.get("cost_calibration"):
        out["cost_calibration"] = coef["cost_calibration"]
    if coef.get("language"):  # the history time scale in force, so a scaled forecast says so
        out["language"] = coef["language"]
    lv = coef.get("live")
    if lv:  # the live inputs in force, so the forecast names them
        out["live"] = {k: lv[k] for k in ("tests", "contention", "task_test_min", "tail_add_min", "final_review") if k in lv}
    return out


# --------------------------------------------------------------------------
# Refit
# --------------------------------------------------------------------------

def _record_list(data: object) -> list[Any]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("tasks", "task_times", "records", "est_time"):
            v = data.get(key)
            if isinstance(v, list):
                return v
            if isinstance(v, dict):
                return [dict(r, task=k) if isinstance(r, dict) else r for k, r in v.items()]
    return []


def _num(rec: dict[str, Any], *names: str) -> float | None:
    for n in names:
        if n in rec and isinstance(rec[n], (int, float)):
            return float(rec[n])
    return None


def load_observations(paths: list[str]) -> list[dict[str, Any]]:
    """Observations from results JSON files and history JSONL files. A results record's run is its `run`, else the file's
    `run`, else the file stem (as history.import_file names it); its date likewise, else the file's mtime day. The first
    observation of each (run, task) wins, so a run read from two sources counts once."""
    obs = []
    for pattern in paths:
        files = sorted(glob.glob(pattern)) or [pattern]
        for f in files:
            if f.endswith(".jsonl"):
                if not Path(f).is_file():
                    raise PredictError(f"history file not found: {f}")
                from superlite.metrics import history
                obs += history_observations(history.read_rows(f))
                continue
            data = _load_json(Path(f), "results file")
            top = data if isinstance(data, dict) else {}
            file_run = top.get("run") or Path(f).stem
            file_date = top.get("date") or datetime.date.fromtimestamp(Path(f).stat().st_mtime).isoformat()
            for r in _record_list(data):
                if not isinstance(r, dict):
                    continue
                loc = _num(r, "loc", "loc_owned", "LOC")
                actual = _num(r, "actual_min", "actual_time_min", "actual_minutes")
                if actual is None:
                    secs = _num(r, "actual_s", "actual_seconds", "seconds", "duration_s")
                    actual = secs / 60 if secs is not None else None
                if loc is None or actual is None:
                    continue
                slow = r.get("tests") == "slow" or r.get("slow") is True
                ov = _num(r, "start_overhead_min")
                if ov is None:
                    s_ov = _num(r, "start_overhead_s", "agent_start_overhead_s", "overhead_s")
                    ov = s_ov / 60 if s_ov is not None else None
                obs.append({"components": _num(r, "components") or 1.0, "loc": loc, "slow": bool(slow),
                            "model": r.get("model"), "actual": actual, "overhead": ov, "run": r.get("run") or file_run,
                            "task": r.get("task"), "date": r.get("date") or file_date})
    seen: set[tuple[str, str]] = set()
    out = []
    for o in obs:
        key = (str(o["run"]), str(o["task"])) if o.get("run") is not None and o.get("task") is not None else None
        if key in seen:
            continue
        if key is not None:
            seen.add(key)
        out.append(o)
    return out


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            raise PredictError("singular system while refitting")
        m[col], m[piv] = m[piv], m[col]
        for r in range(n):
            if r != col:
                f = m[r][col] / m[col][col]
                for c in range(col, n + 1):
                    m[r][c] -= f * m[col][c]
    return [m[i][n] / m[i][i] for i in range(n)]


def mean_abs_error(obs: list[dict[str, Any]], models: dict[str, Any], coef: dict[str, Any]) -> float:
    errs: list[float] = []
    for o in obs:
        feats = {"components": o["components"], "loc": o["loc"], "tests": "slow" if o["slow"] else "fast"}
        model = resolve_model(o["model"], models, coef)
        errs.append(abs(time_from(feats, model, models, coef) - o["actual"]))
    return sum(errs) / len(errs)


def _percentile(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    pos = (len(xs) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def refit_band(obs: list[dict[str, Any]], coef: dict[str, Any]) -> dict[str, Any]:
    """high_min = p90 of observed actual task minutes, clamped to [4, 8], rounded to 0.5;
    low_min = 2.5 x the median agent start overhead when the results carry one, else unchanged."""
    band = dict(coef.get("size_band") or {"low_min": 1.5, "high_min": 6.0})
    p90 = _percentile([o["actual"] for o in obs], 0.9)
    band["high_min"] = round(min(8.0, max(4.0, p90)) * 2) / 2
    over = sorted(o["overhead"] for o in obs if o.get("overhead") is not None)
    if over:
        med = _percentile(over, 0.5)
        band["low_min"] = round(2.5 * med, 2)
    return band


def refit(obs: list[dict[str, Any]], models: dict[str, Any], coef: dict[str, Any], ridge: float = 0.25) -> tuple[dict[str, Any], dict[str, Any]]:
    if len(obs) < 4:
        raise PredictError(f"need at least 4 usable observations to refit, got {len(obs)}")
    coef = strip_live(coef)  # no live value is ever written
    t = coef["time"]
    prior = [t["base_min"], t["per_component_min"], t["per_loc_min"] * 100, t["slow_tests_min"]]
    fit_slow = sum(1 for o in obs if o["slow"]) >= SLOW_MIN_ROWS  # too few slow rows: keep the prior, one outlier would set it
    rows, ys = [], []
    for o in obs:
        model = resolve_model(o["model"], models, coef)
        row = [1.0, o["components"], o["loc"] * speed_scale(model, models, coef) / 100]
        slow = 1.0 if o["slow"] else 0.0
        rows.append(row + [slow] if fit_slow else row)
        ys.append(o["actual"] if fit_slow else o["actual"] - prior[3] * slow)
    k = len(rows[0])
    a = [[sum(r[i] * r[j] for r in rows) + (ridge if i == j else 0.0) for j in range(k)] for i in range(k)]
    b = [sum(r[i] * y for r, y in zip(rows, ys)) + ridge * prior[i] for i in range(k)]
    sol = _solve(a, b)
    sol = [max(0.0, v) for v in sol] + ([] if fit_slow else [prior[3]])
    new = json.loads(json.dumps(coef))  # JSON round trip
    new.pop("language", None)  # a project's history scale never goes into a coefficients file
    new.pop("cost_calibration", None)  # nor does the user's history cost calibration
    new["time"] = {"base_min": round(sol[0], 4), "per_component_min": round(sol[1], 4),
                   "per_loc_min": round(sol[2] / 100, 6), "slow_tests_min": round(sol[3], 4)}
    new["size_band"] = refit_band(obs, coef)
    before = mean_abs_error(obs, models, coef)
    after = mean_abs_error(obs, models, new)
    new["fit"] = {"n": len(obs), "mae_before_min": round(before, 4), "mae_after_min": round(after, 4)}
    return new, new["fit"]


def holdout_check(obs: list[dict[str, Any]], runs: int, models: dict[str, Any], coef: dict[str, Any]) -> dict[str, Any]:
    """Fit on every run but the latest `runs` and compare the MAE of coef and of that fit on the held-out runs. Runs are
    ordered by time: their earliest date, then their run id (superlite run ids are YYYYMMDD-HHMMSS stamps). Every
    observation needs a run id (main drops the others). A refit ships only when it predicts unseen runs better than the
    coefficients it replaces."""
    if runs < 1:
        raise PredictError(f"--holdout-runs must be at least 1, got {runs}")
    first: dict[str, str] = {}
    for o in obs:
        run, day = str(o["run"]), str(o.get("date") or "")
        first[run] = min(first.get(run, day), day)
    order = sorted(first, key=lambda r: (first[r], r))
    if runs >= len(order):
        raise PredictError(f"--holdout-runs {runs} leaves no training run: the results hold {len(order)} run(s)")
    held = set(order[-runs:])
    train = [o for o in obs if str(o["run"]) not in held]
    test = [o for o in obs if str(o["run"]) in held]
    fitted, _ = refit(train, models, coef)
    before = mean_abs_error(test, models, strip_live(coef))
    after = mean_abs_error(test, models, fitted)
    return {"runs": runs, "n_train": len(train), "n_test": len(test), "mae_before_min": round(before, 4),
            "mae_after_min": round(after, 4), "improved": after < before}


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        if isinstance(s, io.TextIOWrapper):
            s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="predict.py", description="Stored predictor for task time, context and cost.")
    ap.add_argument("--plan", help="plan to predict")
    ap.add_argument("--models", help="models.json (default: config/models.json)")
    ap.add_argument("--coef", help="predictor.json (default: config/predictor.json)")
    ap.add_argument("--refit", nargs="+", metavar="RESULTS", help="refit coefficients from results JSON files")
    ap.add_argument("--out", help="write refitted coefficients here (default: the --coef file)")
    ap.add_argument("--dry-run", action="store_true", help="with --refit: print, do not write")
    ap.add_argument("--holdout-runs", type=int, metavar="N",
                    help="with --refit: check a fit on all but the last N runs against them; write only if it beats the current coefficients (else exit 1)")
    args = ap.parse_args(argv)
    if args.holdout_runs is not None and not args.refit:
        ap.error("--holdout-runs needs --refit")
    try:
        models = load_models(args.models)
        coef = load_coef(args.coef)
        if args.refit:
            obs = load_observations(args.refit)
            if args.holdout_runs is not None:
                dropped = sum(1 for o in obs if o.get("run") is None)
                if dropped:
                    print(f"predict: --holdout-runs skips {dropped} row(s) without a run id", file=sys.stderr)
                obs = [o for o in obs if o.get("run") is not None]
            held = holdout_check(obs, args.holdout_runs, models, coef) if args.holdout_runs is not None else None
            new, fit = refit(obs, models, coef)
            if held is not None:
                fit["holdout"] = held
            write = not args.dry_run and (held is None or held["improved"])
            dest = Path(args.out or args.coef or CONFIG_DIR / "predictor.json")
            if write:
                dest.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(json.dumps({"fit": fit, "time": new["time"], "size_band": new["size_band"], "written": str(dest) if write else None}, indent=2))
            return 1 if held is not None and not held["improved"] else 0
        if not args.plan:
            ap.error("--plan is required (or use --refit)")
        plan = core_plan.Plan.load(args.plan)
        print(json.dumps(predict_plan(plan, models, coef), indent=2, ensure_ascii=False))
        return 0
    except (PredictError, core_plan.PlanError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        code: int = getattr(exc, "code", 2)
        return code


if __name__ == "__main__":
    sys.exit(main())
