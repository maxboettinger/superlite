#!/usr/bin/env python3
"""predict.py: the stored predictor for task time, context and cost.

  predict.py --plan PLAN.md [--models config/models.json] [--coef config/predictor.json]
  predict.py --refit RESULTS.json [RESULTS.json ...] [--coef config/predictor.json] [--out FILE] [--dry-run]

Reads each task's measurable features (Components, LOC owned, Tests: fast|slow, Model),
computes Est. time, Est. context and a per-task cost, and prints run totals as JSON.
Prices and speeds live in config/models.json; coefficients in config/predictor.json.
--refit fits the time coefficients to predicted-against-actual data (ridge toward the
current coefficients) and writes them back. With LANG_MIN_ROWS history rows of the project's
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

# Complexity notation:
# n = tasks in the plan, e = dependency edges, L = plan text size (chars/lines)
# M = models in models.json (<= ~5), S = bytes of a JSON file read
# N = refit observations, R = records per results file, F = files/globs matched, P = result patterns
# k = 4 regression coefficients (constant), per-task feature/cost math is O(1)
from __future__ import annotations  # O(1)

import argparse  # O(1)
import glob  # O(1)
import io  # O(1)
import json  # O(1)
import math
import os  # O(1)
import re  # O(1)
import shlex  # O(1)
import statistics  # O(1)
import sys  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from collections.abc import Iterable  # O(1)
from typing import Any  # O(1)

SCRIPT_DIR = Path(__file__).resolve().parent  # O(1)
CONFIG_DIR = SCRIPT_DIR.parent / "config"  # O(1)
if str(SCRIPT_DIR) not in sys.path:  # O(1)
    sys.path.insert(0, str(SCRIPT_DIR))  # O(1)

import plan_tools  # noqa: E402  (plan_tools imports this module lazily, so no cycle) | O(1)


FINAL_REVIEW_DEFAULTS = {"rounds": 1.25, "round_min": 2.5, "usd_round": 0.5, "history_runs": 30, "history_min_runs": 5, "max_rounds": 8}  # O(1)


class PredictError(Exception):  # O(1)
    pass  # O(1)


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

def _load_json(path: Path, what: str) -> dict[str, Any]:  # O(S) read+parse
    try:  # O(1)
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))  # O(S) read + JSON parse
    except FileNotFoundError as exc:  # O(1)
        raise PredictError(f"{what} not found: {path}") from exc  # O(1)
    except json.JSONDecodeError as exc:  # O(1)
        raise PredictError(f"{what} is not valid JSON ({path}): {exc}") from exc  # O(1)


def _factor(v: object) -> float | None:  # a cold factor counts when it is a number (no bool) of at least 1 | O(1)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 1 else None  # O(1)


def cold_factor(config: dict[str, Any] | None = None, coef: dict[str, Any] | None = None) -> float:  # O(S) when coef is read
    """The factor on a warm run's predicted length for the first run in a fresh mutation, task or worker tree on a compiled stack (#1205, #1215): no compiled output survives a copy into a new path, so that run builds from scratch. test-cmd.json's cold_factor wins, then the predictor file's tests.cold_factor, then the default."""
    got = _factor((config or {}).get("cold_factor")) if isinstance(config, dict) else None  # O(1)
    if got is not None:  # O(1)
        return got  # O(1)
    if coef is None:  # O(1)
        try:  # O(S)
            coef = _load_json(CONFIG_DIR / "predictor.json", "predictor file")  # O(S)
        except Exception:  # noqa: BLE001 | O(1)
            coef = {}  # O(1)
    tests = coef.get("tests") if isinstance(coef, dict) else None  # O(1)
    got = _factor(tests.get("cold_factor")) if isinstance(tests, dict) else None  # O(1)
    return got if got is not None else float(TEST_COST_DEFAULTS["cold_factor"])  # O(1)


def load_models(path: str | Path | None = None) -> dict[str, Any]:  # O(S + M)
    data = _load_json(Path(path) if path else CONFIG_DIR / "models.json", "models file")  # O(S)
    mult = data.get("cache_write_multipliers", {"5m": 1.25, "1h": 2.0})  # O(1)
    for m in data.get("models", {}).values():  # O(M) iterations
        m.setdefault("cache_write_5m", m["input"] * mult.get("5m", 1.25))  # O(1)
        m.setdefault("cache_write_1h", m["input"] * mult.get("1h", 2.0))  # O(1)
        m.setdefault("output_tps", 60)  # O(1)
    return data  # O(1)


HISTORY_MIN_ROWS = 30  # rows with loc and duration needed before history replaces the shipped coefficients | O(1)
SLOW_MIN_ROWS = 8  # slow-test rows needed before a refit moves slow_tests_min off its prior | O(1)
LANG_MIN_ROWS = 20  # history rows of one language needed before its time scale applies | O(1)
LANG_CLAMP = (0.5, 3.0)  # bounds of a language's time scale | O(1)
COST_MIN_ROWS = 20  # history rows of one model with a cost needed before its cost calibration applies | O(1)
COST_CLAMP = (0.5, 6.0)  # bounds of a model's cost scale | O(1)
REWORK_CLAMP = (0.0, 2.0)  # bounds of a model's rework share | O(1)
_HIST_CACHE: dict[tuple[str, int, int], tuple[dict[str, Any] | None, dict[str, Any], dict[str, Any]]] = {}  # O(1)
LIVE_ENV = "SUPERLITE_FORECAST_LIVE"  # "0" turns the live inputs off | O(1)
LIVE_TTL = 10.0  # seconds a read of the live inputs is reused | O(1)
_LIVE_CACHE: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}  # O(1)
TEST_COST_DEFAULTS: dict[str, Any] = {"runs": {"fast": 3, "slow": 3, "build": 1}, "included_run_min": 0.5, "included_full_min": 1.0, "case_s": 0.2, "cold_factor": 2.2}  # O(1)
REVIEW_DEFAULTS: dict[str, Any] = {"words": ["security", "auth"], "rounds": 2.0, "round_min": 2.5, "model": "opus", "cost_factor": 1.0}  # #787 review rounds of a flagged package | O(1)
_PY_CASE = r"^\s*(?:async\s+)?def\s+(test\w*)\s*\("  # O(1)
_JS_CASE = r"^\s*(?:it|test)(?:\.\w+)?\s*\("  # O(1)
CASE_RES = {".py": _PY_CASE, ".swift": r"^\s*(?:@Test\b|(?:override\s+)?func\s+test\w*\s*\()", ".go": r"^func\s+Test\w*\s*\(",  # O(1)
            ".rs": r"#\[(?:tokio::)?test\]", ".kt": r"@Test\b", ".java": r"@Test\b", ".rb": r"^\s*(?:it\s+['\"]|def\s+test_)"}  # O(1)
CASE_RES.update({e: _JS_CASE for e in (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")})  # O(1)
_CASE_CACHE: dict[tuple[str, int, int], int] = {}  # (path, mtime_ns, size) -> case count | O(1)
PROSE_DEFAULTS: dict[str, Any] = {"extensions": [".md", ".mdx", ".markdown", ".rst", ".txt", ".adoc"], "time_factor": 2.0, "calls_factor": 3.0}  # O(1)


def history_observations(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:  # O(R)
    """Refit observations from history rows (aggregates only): loc, components, tests and duration."""
    obs: list[dict[str, Any]] = []  # O(1)
    for r in rows:  # O(R)
        loc, secs = r.get("loc"), r.get("duration_s")  # O(1)
        if isinstance(loc, (int, float)) and isinstance(secs, (int, float)) and secs > 0:  # O(1)
            obs.append({"components": float(r.get("components") or 1.0), "loc": float(loc), "slow": r.get("tests") == "slow",  # O(1)
                        "model": r.get("model"), "actual": secs / 60.0, "overhead": None, "language": r.get("language")})
    return obs  # O(R)


def language_scales(obs: list[dict[str, Any]], models: dict[str, Any], coef: dict[str, Any]) -> dict[str, Any]:  # O(R*M)
    """{language: (rows, scale)}: the median actual / predicted per language with at least LANG_MIN_ROWS rows, clamped.
    The prediction is recomputed from each row's features under coef (unscaled), never the row's stored pred_min."""
    ratios: dict[str, list[float]] = {}  # O(1)
    for o in obs:  # O(R)
        if o.get("language") in (None, "unknown"):  # O(1)
            continue  # O(1)
        try:  # O(1)
            model = resolve_model(o["model"], models, coef)  # O(M)
        except PredictError:  # O(1)
            continue  # O(1)
        pred = time_from({"components": o["components"], "loc": o["loc"], "tests": "slow" if o["slow"] else "fast"}, model, models, coef)  # O(1)
        if pred > 0:  # O(1)
            ratios.setdefault(o["language"], []).append(o["actual"] / pred)  # O(1)
    lo, hi = LANG_CLAMP  # O(1)
    return {k: (len(v), round(min(hi, max(lo, statistics.median(v))), 3)) for k, v in sorted(ratios.items()) if len(v) >= LANG_MIN_ROWS}  # O(R log R)


def feats_peak(loc: float, coef: dict[str, Any]) -> int:  # context_from without docs and reads | O(1)
    c = coef["context"]  # O(1)
    return int(round(c["prefix"] + (c["base"] + c["per_loc"] * loc) * c["margin"]))  # O(1)


def cost_scales(rows: list[dict[str, Any]], models: dict[str, Any], coef: dict[str, Any]) -> dict[str, Any]:  # O(R*M + R log R)
    """{model: {"rows", "scale", "rework"}} for models with at least COST_MIN_ROWS rows: the median actual / predicted
    cost and the rework share of the cost, both clamped. The prediction is recomputed from each row's features."""
    seen: dict[str, list[tuple[float, float, float]]] = {}  # model -> (ratio, cost, rework) | O(1)
    for r in rows:  # O(R)
        loc, usd = r.get("loc"), r.get("cost_usd")  # O(1)
        if not (isinstance(loc, (int, float)) and isinstance(usd, (int, float)) and usd > 0 and r.get("model")):  # O(1)
            continue  # O(1)
        try:  # O(1)
            model = resolve_model(r["model"], models, coef)  # O(M)
        except PredictError:  # O(1)
            continue  # O(1)
        comp = r.get("components")  # O(1)
        feats = {"components": comp if isinstance(comp, (int, float)) and comp > 0 else 1, "loc": loc, "tests": r.get("tests") or "fast"}  # O(1)
        pred = cost_from(feats, feats_peak(loc, coef), model, models, coef)["usd"]["total"]  # O(1)
        if pred > 0:  # O(1)
            rw = r.get("rework_cost")  # O(1)
            seen.setdefault(model, []).append((usd / pred, usd, rw if isinstance(rw, (int, float)) and rw > 0 else 0))  # O(1)
    clamp = lambda v, b: round(min(b[1], max(b[0], v)), 3)  # noqa: E731 | O(1)
    return {m: {"rows": len(v), "scale": clamp(statistics.median(x[0] for x in v), COST_CLAMP),  # O(R log R)
                "rework": clamp(sum(x[2] for x in v) / sum(x[1] for x in v), REWORK_CLAMP)}  # O(R)
            for m, v in sorted(seen.items()) if len(v) >= COST_MIN_ROWS}  # O(M log M)


def project_language() -> str:  # O(d + entries)
    """The language of the project the tools run in: the folder holding `.superlite/` above the cwd, else the cwd."""
    import history  # O(1)
    import run_tests  # O(1)
    return history.detect_language(run_tests.project_root(Path.cwd()) or Path.cwd())  # O(d + entries)


def load_coef(path: str | Path | None = None) -> dict[str, Any]:  # O(S) shipped; O(R) with enough history
    """Shipped coefficients; with no explicit path and at least HISTORY_MIN_ROWS usable history rows
    (`$SUPERLITE_HOME/history.jsonl`) the refit from history instead (deterministic: same rows, same fit).
    With no explicit path, the project's language scale from history (language_scales) goes to time.language_scale."""
    coef = _load_json(Path(path) if path else CONFIG_DIR / "predictor.json", "predictor file")  # O(S)
    if path:  # O(1)
        return coef  # O(1)
    return _with_live(_history_coef(coef))  # O(S) + live read


def _with_live(coef: dict[str, Any]) -> dict[str, Any]:  # O(size of coef) plus the live read, cached
    """coef with the live inputs applied; any failure, or SUPERLITE_FORECAST_LIVE=0, keeps coef."""
    if os.environ.get(LIVE_ENV) == "0":  # O(1)
        return coef  # O(1)
    try:  # O(1)
        live = live_inputs(coef)  # O(1) cached, else the reads
        return apply_live(coef, live) if live else coef  # O(size of coef)
    except Exception:  # noqa: BLE001 | O(1)
        return coef  # O(1)


def _history_coef(coef: dict[str, Any]) -> dict[str, Any]:  # O(R) with enough history
    try:  # history never breaks a prediction | O(1)
        import history  # O(1)
        hp = history.home() / "history.jsonl"  # O(1)
        key = (str(hp), hp.stat().st_mtime_ns, hp.stat().st_size) if hp.is_file() else None  # O(1)
        if key is None:  # O(1)
            return coef  # O(1)
        if key not in _HIST_CACHE:  # O(R)
            rows = history.read_rows(hp)  # O(R)
            obs = history_observations(rows)  # O(R)
            fitted = None  # O(1)
            models = load_models()  # O(S)
            if len(obs) >= int(os.environ.get("SUPERLITE_HISTORY_MIN", HISTORY_MIN_ROWS)):  # O(1)
                fitted, _ = refit(obs, models, coef)  # O(R*M)
                fitted["fit"]["source"] = "history"  # O(1)
            _HIST_CACHE[key] = (fitted, language_scales(obs, models, fitted or coef), cost_scales(rows, models, fitted or coef))  # O(R*M)
        fitted, scales, calibration = _HIST_CACHE[key]  # O(1)
        out = json.loads(json.dumps(fitted or coef))  # a copy: the cached fit stays unscaled | O(size of coef)
        if calibration:  # O(1)
            out["cost_calibration"] = json.loads(json.dumps(calibration))  # a copy of the cached value | O(M)
        lang = project_language()  # O(d + entries)
        if lang in scales:  # O(1)
            rows, scale = scales[lang]  # O(1)
            out["time"]["language_scale"] = scale  # O(1)
            out["language"] = {"name": lang, "rows": rows, "scale": scale}  # O(1)
        return out  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        return coef  # O(1)


def live_inputs(coef: dict[str, Any]) -> dict[str, Any] | None:  # O(1) cached; else the reads of predict_live
    """The project's test minutes and the contention, read once per LIVE_TTL seconds."""
    import run_tests  # O(1)
    import state  # O(1)
    root = run_tests.project_root(Path.cwd()) or Path.cwd()  # O(d)
    key = (str(root.resolve()), str(state.home()), os.environ.get("SUPERLITE_USER_TEST_CMD", ""))  # O(1)
    hit = _LIVE_CACHE.get(key)  # O(1)
    if hit and time.monotonic() - hit[0] < LIVE_TTL:  # O(1)
        return hit[1]  # O(1)
    live = _read_live(root, coef)  # O(reads)
    _LIVE_CACHE[key] = (time.monotonic(), live)  # O(1)
    return live  # O(1)


def _read_live(root: Path, coef: dict[str, Any]) -> dict[str, Any]:  # O(reads)
    import predict_live  # O(1)
    tests = predict_live.project_tests(root, coef.get("tests") or {})  # O(ledgers)
    cfg = dict(TEST_COST_DEFAULTS, **(coef.get("tests") or {}))  # O(1)
    tests: dict[str, Any] = dict(tests, case_s=float(cfg["case_s"]), case_source="prior")  # O(1)
    tests["run_overhead_s"] = 0.0  # O(1)
    try:  # per-run overhead and seconds per case from the ledgers; any failure keeps the prior | O(L)
        fit = ledger_case_fit(predict_live.ledger_paths(root, int(cfg.get("history_files", 20))), int(cfg.get("history_keep", 50)))  # O(L)
        if fit and fit[2] >= max(int(cfg.get("history_min_runs", 3)), 1):  # O(1)
            tests["run_overhead_s"], tests["case_s"], tests["case_source"] = fit[0], fit[1], "history"  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        pass  # O(1)
    out = {"tests": tests, "contention": predict_live.contention(root, coef.get("contention") or {}, tests.get("slots")), "root": str(root)}  # O(sessions)
    try:  # the mean final-review rounds of archived runs; any failure leaves it out | O(runs)
        fcfg = dict(FINAL_REVIEW_DEFAULTS, **(coef.get("final_review") or {}))  # O(1)
        rounds = history_final_rounds(root, int(fcfg["history_runs"]), int(fcfg["max_rounds"]))  # O(runs)
        if len(rounds) >= max(int(fcfg["history_min_runs"]), 1):  # O(1)
            out["final_review"] = {"rounds": round(statistics.mean(rounds), 3), "runs": len(rounds)}  # O(k)
    except Exception:  # noqa: BLE001 | O(1)
        pass  # O(1)
    return out  # O(1)


def final_review(coef: dict[str, Any]) -> dict[str, Any]:  # the expected final-review rounds, minutes and dollars of one plan | O(1)
    cfg = dict(FINAL_REVIEW_DEFAULTS, **(coef.get("final_review") or {}))  # O(1)
    rounds, source = float(cfg["rounds"]), "prior"  # O(1)
    hist = (coef.get("live") or {}).get("final_review")  # O(1)
    if hist and rounds > 0:  # a configured 0 is the off switch | O(1)
        rounds, source = float(hist["rounds"]), f"history ({hist['runs']} runs)"  # O(1)
    return {"rounds": rounds, "round_min": float(cfg["round_min"]), "min": round(rounds * float(cfg["round_min"]), 3),
            "usd": round(rounds * float(cfg["usd_round"]), 6), "source": source}  # O(1)


def final_review_rounds(metrics_path: Path) -> int:  # distinct final-reviewer agents launched or stopped | O(lines)
    agents = set()  # O(1)
    try:  # O(lines)
        with open(metrics_path, encoding="utf-8", errors="replace") as f:  # O(1)
            for line in f:  # O(lines) iterations
                try:  # O(1)
                    e = json.loads(line)  # O(line)
                except ValueError:  # O(1)
                    continue  # O(1)
                if isinstance(e, dict) and e.get("ev") in ("launch", "stop") and str(e.get("type") or "").endswith("final-reviewer"):  # O(1)
                    agents.add(str(e.get("agent_id")))  # O(1)
    except OSError:  # O(1)
        return 0  # O(1)
    return len(agents)  # O(1)


def history_final_rounds(root: Path, keep: int = 30, max_rounds: int = 8) -> list[int]:  # O(checkouts * runs * lines)
    import predict_live  # O(1)
    found = []  # (mtime, path) | O(1)
    for co in predict_live.checkouts(root):  # O(c) iterations
        for m in glob.glob(str(co / ".superlite" / "runs" / "*" / "metrics.jsonl")):  # O(runs) iterations
            try:  # O(1)
                found.append((os.path.getmtime(m), m))  # O(1)
            except OSError:  # O(1)
                continue  # O(1)
    found.sort(reverse=True)  # newest first | O(R log R)
    counts = []  # rounds of the newest `keep` runs only | O(1)
    for _, m in found[:max(keep, 0)]:  # O(keep) iterations
        n = final_review_rounds(Path(m))  # O(lines)
        for r in glob.glob(str(Path(m).parent / "remote" / "*" / "metrics.jsonl")):  # O(remotes) iterations
            n += final_review_rounds(Path(r))  # O(lines)
        counts.append(n)  # O(1)
    return [n for n in counts if 0 < n <= max_rounds]  # O(keep)


def ledger_case_fit(paths: Iterable[str | Path], keep: int = 50) -> tuple[float, float, int] | None:  # O(k^2 log k)
    """Theil-Sen fit of the newest `- tests fast` ledger lines: (overhead seconds a run, seconds a case, lines); None under 3 case counts or when the largest is under twice the smallest."""
    import finish  # O(1)
    pts: list[tuple[int, float]] = []  # O(1)
    for p in paths:  # O(f) iterations
        try:  # O(1)
            lines = Path(p).read_text(encoding="utf-8", errors="replace").splitlines()  # O(file)
        except OSError:  # O(1)
            continue  # O(1)
        for line in reversed(lines):  # O(L) iterations
            m = finish.TESTS.match(line)  # O(w)
            if not m or m.group(1) != "fast" or len(pts) >= keep:  # O(1)
                continue  # O(1)
            n, secs = int(m.group(2)) + int(m.group(3)), float(m.group(5))  # O(1)
            if n >= 1 and secs > 0:  # O(1)
                pts.append((n, secs))  # O(1)
    counts = {n for n, _ in pts}  # O(k)
    if len(counts) < 3 or max(counts) < 2 * min(counts):  # O(k)
        return None  # O(1)
    slopes = [(b[1] - a[1]) / (b[0] - a[0]) for i, a in enumerate(pts) for b in pts[i + 1:] if a[0] != b[0]]  # O(k^2)
    slope = max(statistics.median(slopes), 0.0)  # O(k^2 log k)
    overhead = max(statistics.median(s - slope * n for n, s in pts), 0.0)  # O(k log k)
    return round(overhead, 1), round(slope, 4), len(pts)  # O(1)


def count_cases(path: Path) -> int:  # O(file), cached on path, mtime_ns and size
    """Test cases a file holds, counted statically by its extension; 0 for a missing file or an unknown extension."""
    path = Path(path)  # O(1)
    pat = CASE_RES.get(path.suffix.lower())  # O(1)
    try:  # O(1)
        st = path.stat()  # O(1)
        key = (str(path), st.st_mtime_ns, st.st_size)  # O(1)
        if pat is None or not path.is_file():  # O(1)
            return 0  # O(1)
        if key not in _CASE_CACHE:  # O(1)
            _CASE_CACHE[key] = len(re.findall(pat, path.read_text(encoding="utf-8", errors="replace"), re.M))  # O(file)
        return _CASE_CACHE[key]  # O(1)
    except OSError:  # O(1)
        return 0  # O(1)


def suite_cases(task: plan_tools.Task, root: str | Path) -> tuple[list[str], int]:  # O(tokens + files)
    """(files, cases): the existing test files a task's runs rerun (relative paths) and their case count."""
    root = Path(root).resolve()  # O(d)
    if str(SCRIPT_DIR) not in sys.path:  # O(1)
        sys.path.insert(0, str(SCRIPT_DIR))  # O(1)
    import testcmd  # lazy | O(1)

    def under(rel: str) -> Path | None:  # an existing regular file below root, else None | O(d)
        f = (root / rel).resolve()  # O(d)
        return f if f.is_file() and (f == root or root in f.parents) else None  # O(d)

    files: list[str] = []  # O(1)
    cases = 0  # O(1)
    cmd = testcmd.task_command(task.field_text("tests"))  # O(len)
    if cmd:  # O(1)
        try:  # an unbalanced quote counts nothing | O(len)
            toks = shlex.split(cmd)  # O(len)
        except ValueError:  # O(1)
            return [], 0  # O(1)
        words: set[str] | None = None  # O(1)
        skip = set()  # O(1)
        for i, tk in enumerate(toks):  # O(tokens) iterations
            if tk == "-k" and i + 1 < len(toks):  # O(1)
                ws = {w.lower() for w in re.findall(r"\w+", toks[i + 1])}  # O(len)
                words = None if "not" in ws else ws - {"and", "or"}  # a negated filter counts the whole file | O(len)
                skip.add(i + 1)  # O(1)
        for i, tk in enumerate(toks):  # O(tokens) iterations
            if i in skip or tk.startswith("-"):  # O(1)
                continue  # O(1)
            rel, sep, name = tk.partition("::")  # O(len)
            f = under(rel) if testcmd.is_test_path(rel) else None  # only test files count | O(d)
            if f is None:  # O(1)
                continue  # O(1)
            rp = f.relative_to(root).as_posix()  # O(d)
            if rp in files and not sep:  # O(files)
                continue  # O(1)
            if rp not in files:  # O(files)
                files.append(rp)  # O(1)
            if sep and name:  # path::name is one case | O(1)
                cases += 1  # O(1)
            elif words is not None and f.suffix.lower() == ".py":  # O(1)
                names = re.findall(_PY_CASE, f.read_text(encoding="utf-8", errors="replace"), re.M)  # O(file)
                cases += sum(1 for n in names if any(w in n.lower() for w in words))  # O(names*words)
            else:  # O(1)
                cases += count_cases(f)  # O(file)
        if files:  # a command naming no test file falls through to the owned files | O(1)
            return files, cases  # O(1)
    for o in testcmd.verify_paths([str(x) for x in (task.owns or [])]):  # O(owns)
        if not testcmd.is_test_path(o):  # O(1)
            continue  # O(1)
        f = under(o)  # O(d)
        if f is not None and f.relative_to(root).as_posix() not in files:  # O(files)
            files.append(f.relative_to(root).as_posix())  # O(1)
            cases += count_cases(f)  # O(file)
    return files, cases  # O(1)


def suite_info(task: plan_tools.Task, coef: dict[str, Any]) -> dict[str, Any] | None:  # O(files) with live inputs, else None
    """{files, cases, case_s, overhead_s (above 0), run_min} of the task's existing test cases; None without live inputs, a root or cases."""
    lv = coef.get("live") or {}  # O(1)
    if not lv.get("root"):  # O(1)
        return None  # O(1)
    try:  # a failure leaves the term at 0 | O(files)
        files, cases = suite_cases(task, lv["root"])  # O(files)
    except Exception:  # noqa: BLE001 | O(1)
        return None  # O(1)
    cfg = dict(TEST_COST_DEFAULTS, **(coef.get("tests") or {}))  # O(1)
    case_s = _num_or_none((lv.get("tests") or {}).get("case_s"))  # O(1)
    case_s = float(cfg["case_s"]) if case_s is None else case_s  # O(1)
    overhead_s = _num_or_none((lv.get("tests") or {}).get("run_overhead_s")) or 0.0  # O(1)
    if cases <= 0 or (case_s <= 0 and overhead_s <= 0):  # O(1)
        return None  # O(1)
    out: dict[str, Any] = {"files": files, "cases": cases, "case_s": case_s}  # O(1)
    if overhead_s > 0:  # O(1)
        out["overhead_s"] = overhead_s  # O(1)
    out["run_min"] = round((overhead_s + cases * case_s) / 60.0, 3)  # O(1)
    return out  # O(1)


def _num_or_none(v: object) -> float | None:  # O(1)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None  # O(1)


def test_extra_min(feats: dict[str, Any], coef: dict[str, Any]) -> float:  # O(1)
    """Minutes the task's test runs add beyond what the time coefficients already hold (0 without live inputs)."""
    lv = coef.get("live") or {}  # O(1)
    fast = _num_or_none((lv.get("tests") or {}).get("fast_min"))  # O(1)
    suite = _num_or_none(feats.get("suite_run_min"))  # O(1)
    if fast is None and suite is None:  # O(1)
        return 0.0  # O(1)
    run_min = max(fast or 0.0, suite or 0.0)  # the suite replaces the fast-run figure, never adds to it | O(1)
    cfg = dict(TEST_COST_DEFAULTS, **(coef.get("tests") or {}))  # O(1)
    mode = feats.get("tests")  # O(1)
    runs = cfg["runs"].get(mode, cfg["runs"]["fast"])  # unknown: fast | O(1)
    factor = _num_or_none((lv.get("contention") or {}).get("factor")) or 1.0  # O(1)
    slow = coef["time"]["slow_tests_min"] if mode == "slow" else 0.0  # O(1)
    return max(0.0, runs * run_min * factor - runs * cfg["included_run_min"] - slow)  # O(1)


def apply_live(coef: dict[str, Any], live: dict[str, Any]) -> dict[str, Any]:  # O(size of coef)
    """A copy of coef with the live inputs: a `live` block, size_band.high_min and schedule.tail_min raised."""
    out = json.loads(json.dumps(coef))  # O(size of coef)
    band, sched = out.setdefault("size_band", {"low_min": 1.5, "high_min": 6.0}), out.setdefault("schedule", {"tail_min": 3.5})  # O(1)
    base = {"tail_min": sched.get("tail_min", 3.5), "high_min": band.get("high_min", 6.0)}  # O(1)
    out["live"] = {"tests": live.get("tests") or {}, "contention": live.get("contention") or {}, "base": base}  # O(1)
    if live.get("final_review"):  # O(1)
        out["live"]["final_review"] = live["final_review"]  # O(1)
    if live.get("root"):  # O(1)
        out["live"]["root"] = live["root"]  # O(1)
    task_min = round(test_extra_min({"tests": "fast"}, out), 3)  # O(1)
    full = _num_or_none((live.get("tests") or {}).get("full_min"))  # O(1)
    cfg = dict(TEST_COST_DEFAULTS, **(coef.get("tests") or {}))  # O(1)
    ff = _num_or_none((live.get("contention") or {}).get("full_factor")) or 1.0  # O(1)
    tail_add = round(max(0.0, full * ff - cfg["included_full_min"]), 3) if full is not None else 0.0  # O(1)
    out["live"]["task_test_min"], out["live"]["tail_add_min"] = task_min, tail_add  # O(1)
    if task_min > 0:  # O(1)
        band["high_min"] = round(base["high_min"] + task_min, 3)  # O(1)
    if tail_add > 0:  # O(1)
        sched["tail_min"] = round(base["tail_min"] + tail_add, 3)  # O(1)
    return out  # O(1)


def strip_live(coef: dict[str, Any]) -> dict[str, Any]:  # O(size of coef)
    """A copy of coef without the live block, the band and tail back to their base values."""
    out = json.loads(json.dumps(coef))  # O(size of coef)
    lv = out.pop("live", None)  # O(1)
    if lv and lv.get("base"):  # O(1)
        if lv.get("task_test_min", 0) > 0 and "size_band" in out:  # O(1)
            out["size_band"]["high_min"] = lv["base"]["high_min"]  # O(1)
        if lv.get("tail_add_min", 0) > 0 and "schedule" in out:  # O(1)
            out["schedule"]["tail_min"] = lv["base"]["tail_min"]  # O(1)
    return out  # O(1)


def is_prose(task: plan_tools.Task, coef: dict[str, Any]) -> bool:  # O(owns)
    """Kind: prose, or every owned file has a prose extension; Kind: mechanical never."""
    kind = str(task.field_text("kind") or "").lower()  # O(1)
    if "mechanical" in kind:  # O(1)
        return False  # O(1)
    if "prose" in kind:  # O(1)
        return True  # O(1)
    exts = tuple(e.lower() for e in (coef.get("prose") or PROSE_DEFAULTS)["extensions"])  # O(1)
    owns = [o for o in (getattr(task, "owns", None) or []) if str(o).strip()]  # O(owns)
    return bool(owns) and all(str(o).strip().lower().endswith(exts) for o in owns)  # O(owns)


def resolve_model(name: str | None, models: dict[str, Any], coef: dict[str, Any]) -> str:  # O(M)
    table = models["models"]  # O(1)
    wanted = (name or coef.get("default_model", "sonnet")).lower()  # O(1)
    if wanted in table:  # O(1)
        return str(wanted)  # O(1)
    for key in table:  # O(M) iterations
        if key in wanted:  # O(1) substring test on short names
            return str(key)  # O(1)
    raise PredictError(f"unknown model {name!r}; known: {', '.join(table)}")  # O(M) join


# --------------------------------------------------------------------------
# Prediction
# --------------------------------------------------------------------------

def speed_scale(model: str, models: dict[str, Any], coef: dict[str, Any]) -> float:  # O(1)
    ref = models["models"][coef.get("reference_model", "sonnet")]["output_tps"]  # O(1)
    return float(ref / models["models"][model]["output_tps"])  # O(1)


def time_from(feats: dict[str, Any], model: str, models: dict[str, Any], coef: dict[str, Any]) -> float:  # O(1)
    t = coef["time"]  # O(1)
    total: float = (t["base_min"] + t["per_component_min"] * feats["components"]  # O(1)
            + (t["slow_tests_min"] if feats["tests"] == "slow" else 0.0)  # O(1)
            + t["per_loc_min"] * feats["loc"] * speed_scale(model, models, coef)) * t.get("language_scale", 1.0) \
        * (float((coef.get("prose") or PROSE_DEFAULTS)["time_factor"]) if feats.get("prose") else 1.0) + test_extra_min(feats, coef)  # O(1)
    return total  # O(1)


def context_from(task: plan_tools.Task, feats: dict[str, Any], coef: dict[str, Any]) -> int:  # O(1)
    c = coef["context"]  # O(1)
    docs = feats.get("docs_chars")  # O(1)
    if docs is None:  # O(1)
        docs = len(task.text)  # O(1)
    reads = feats.get("reads_loc")  # O(1)
    if reads is None:  # O(1)
        reads = len(task.consumes) * c["read_loc_per_consume"]  # O(1)
    var = c["base"] + c["per_loc"] * feats["loc"] + c["per_doc_char"] * docs + c["per_read_loc"] * reads  # O(1)
    return int(round(c["prefix"] + var * c["margin"]))  # O(1)


def cost_from(feats: dict[str, Any], peak: int, model: str, models: dict[str, Any], coef: dict[str, Any]) -> dict[str, Any]:  # O(1)
    c, price = coef["cost"], models["models"][model]  # O(1)
    prefix = coef["context"]["prefix"]  # O(1)
    calls = c["calls_base"] + c["calls_per_100_loc"] * feats["loc"] / 100  # O(1)
    if feats.get("prose"):  # O(1)
        calls *= float((coef.get("prose") or PROSE_DEFAULTS)["calls_factor"])  # O(1)
    variable = max(0, peak - prefix)  # O(1)
    avg_ctx = prefix + variable / 2  # O(1)
    tokens = {  # O(1)
        "input": c["fresh_input_tokens"],  # O(1)
        "output": feats["loc"] * c["output_per_loc"] + calls * c["output_per_call"],  # O(1)
        "cache_write": variable,  # O(1)
        "cache_read": calls * avg_ctx,  # O(1)
    }  # O(1)
    write_price = price["cache_write_1h" if c.get("cache_ttl") == "1h" else "cache_write_5m"]  # O(1)
    per_m = {"input": price["input"], "output": price["output"], "cache_write": write_price,  # O(1)
             "cache_read": price["cache_read"]}  # O(1)
    cost = {k: tokens[k] * per_m[k] / 1e6 for k in tokens}  # O(1)
    cost["total"] = sum(cost.values())  # O(1)
    return {"usd": {k: round(v, 6) for k, v in cost.items()}, "tokens": {k: int(round(v)) for k, v in tokens.items()}}  # O(1)


def task_features(task: plan_tools.Task, coef: dict[str, Any]) -> tuple[dict[str, Any], str]:  # O(1)
    raw = task.features  # O(1)
    d = coef["defaults"]  # O(1)
    feats = {  # O(1)
        "components": raw.get("components", d["components"]),  # O(1)
        "loc": raw.get("loc", d["loc"]),  # O(1)
        "tests": raw.get("tests", d["tests"]),  # O(1)
        "model": raw.get("model"),  # O(1)
        "kind": raw.get("kind"),  # O(1) mechanical|design, informational
        "docs_chars": raw.get("docs_chars"),  # O(1)
        "reads_loc": raw.get("reads_loc"),  # O(1)
        "prose": True if is_prose(task, coef) else None,  # O(owns)
    }  # O(1)
    if "live" in coef:  # O(files)
        info = suite_info(task, coef)  # O(files)
        if info:  # O(1)
            feats["suite_run_min"] = info["run_min"]  # O(1)
    source = "features" if task.has_features else ("parenthetical" if "loc" in raw else "defaults")  # O(1)
    return feats, source  # O(1)


def _section_name(plan: plan_tools.Plan, task: plan_tools.Task) -> str:  # the task's `## ` section, `Package:` and a trailing (...) stripped; "" when none | O(L)
    name = ""  # O(1)
    for i, ln in enumerate(plan.lines[: task.line + 1]):  # O(L) iterations
        if not plan.fenced[i] and re.match(r"^## (?!#)", ln):  # O(s)
            name = re.sub(r"\s*\([^()]*\)\s*$", "", re.sub(r"(?i)^package:\s*", "", ln[3:].strip())).strip().lower()  # O(s)
    return name  # O(1)


def security_review(task: plan_tools.Task, plan: plan_tools.Plan | None, coef: dict[str, Any]) -> list[str]:  # O(L + owns)
    """Why a task's package is security-flagged: Review Focus lines of its package naming a `review.words` word."""
    cfg = dict(REVIEW_DEFAULTS, **(coef.get("review") or {}))  # O(1)
    if plan is None or float(cfg["rounds"]) <= 0:  # O(1)
        return []  # O(1)
    words = {str(w).lower() for w in cfg["words"]}  # O(1)
    parts = {seg.lower() for o in task.owns for seg in re.split(r"[/.]", o)}  # O(owns*s)
    sec = _section_name(plan, task)  # O(L)
    if sec:  # O(1)
        parts.add(sec)  # O(1)
    focus = plan_tools.review_focus_cases(plan)  # O(L)
    return [f"Review Focus {pkg}: {', '.join(sorted(cases & words))}" for pkg, cases in focus.items() if pkg in parts and cases & words]  # O(pkgs)


def predict_task(task: plan_tools.Task, models: dict[str, Any], coef: dict[str, Any], plan: plan_tools.Plan | None = None) -> dict[str, Any]:  # O(M) via resolve_model, else O(L) with a plan
    feats, source = task_features(task, coef)  # O(1)
    model = resolve_model(feats["model"], models, coef)  # O(M)
    minutes = time_from(feats, model, models, coef)  # O(1)
    peak = context_from(task, feats, coef)  # O(1)
    cost = cost_from(feats, peak, model, models, coef)  # O(1)
    cal = (coef.get("cost_calibration") or {}).get(model)  # O(1)
    if cal:  # history scales the cost, not the tokens or minutes (#1383) | O(1)
        usd_cal = {k: round(cost["usd"][k] * cal["scale"], 6) for k in ("input", "output", "cache_write", "cache_read")}  # O(1)
        scaled = cost["usd"]["total"] * cal["scale"]  # O(1)
        usd_cal["rework"] = round(scaled * cal["rework"], 6)  # O(1)
        usd_cal["total"] = round(scaled + scaled * cal["rework"], 6)  # O(1)
        cost["usd"] = usd_cal  # O(1)
    extra = 0.0  # minutes of the suite and review terms | O(1)
    suite = None  # O(1)
    no_suite = {k: v for k, v in feats.items() if k != "suite_run_min"}  # O(1)
    slow_min = 0.0  # minutes a Tests: slow task adds beyond its fast twin (#1121) | O(1)
    if feats["tests"] == "slow":  # O(1)
        slow_min = round(max(0.0, time_from(no_suite, model, models, coef) - time_from(dict(no_suite, tests="fast"), model, models, coef)), 3)  # O(1)
        extra += slow_min  # O(1)
    info = suite_info(task, coef) if "live" in coef else None  # O(files)
    if info:  # O(1)
        gain = round(test_extra_min(feats, coef) - test_extra_min(no_suite, coef), 3)  # O(1)
        if gain > 0:  # O(1)
            suite = dict(info, extra_min=gain)  # O(1)
            extra += gain  # O(1)
    review: dict[str, Any] | None = None  # O(1)
    usd = 0.0  # O(1)
    why = []  # O(1)
    try:  # a failure reading the plan leaves the review term at 0 | O(L)
        why = security_review(task, plan, coef)  # O(L)
    except Exception:  # noqa: BLE001 | O(1)
        why = []  # O(1)
    if why:  # O(1)
        try:  # a bad review setting leaves the term at 0 | O(1)
            rc = dict(REVIEW_DEFAULTS, **(coef.get("review") or {}))  # O(1)
            rmodel = str(rc["model"]).lower()  # O(1)
            rmodel = rmodel if rmodel in models["models"] else model  # O(1)
            rounds = float(rc["rounds"])  # O(1)
            usd = round(rounds * float(rc["cost_factor"]) * cost_from(feats, peak, rmodel, models, coef)["usd"]["total"], 6)  # O(1)
            review = {"why": why, "rounds": rounds, "model": rmodel, "min": round(rounds * float(rc["round_min"]), 3), "usd": usd}  # O(1)
        except (TypeError, ValueError, KeyError):  # O(1)
            review = None  # O(1)
    if review:  # O(1)
        extra += review["min"]  # O(1)
        minutes += review["min"]  # O(1)
        cost["usd"] = dict(cost["usd"], review=usd, total=round(cost["usd"]["total"] + usd, 6))  # O(1)
    out = {  # O(1)
        "task": task.id,  # O(1)
        "model": model,  # O(1)
        "features": {k: v for k, v in feats.items() if v is not None},  # O(1)
        "source": source,  # O(1)
        "est_time_min": round(minutes, 3),  # O(1)
        "est_context": peak,  # O(1)
        "est_context_k": round(peak / 1000),  # O(1)
        "stated_time_min": task.stated_time,  # O(1)
        "stated_context": task.stated_context,  # O(1)
        "cost": cost["usd"],  # O(1)
        "tokens": cost["tokens"],  # O(1)
    }  # O(1)
    if "live" in coef:  # O(1)
        out["test_min"] = round(test_extra_min(feats, coef), 3)  # O(1)
    if cal:  # O(1)
        out["cost_calibration"] = cal  # O(1)
    if slow_min > 0:  # O(1)
        out["slow_min"] = slow_min  # O(1)
    if suite:  # O(1)
        out["suite"] = suite  # O(1)
    if review:  # O(1)
        out["review"] = review  # O(1)
    if suite or review or slow_min > 0:  # O(1)
        out["extra_min"] = round(extra, 3)  # O(1)
    return out  # O(1)


def predict_plan(plan: plan_tools.Plan, models: dict[str, Any], coef: dict[str, Any]) -> dict[str, Any]:  # O(n)
    tasks = {}  # O(1)
    totals = {"input": 0.0, "output": 0.0, "cache_write": 0.0, "cache_read": 0.0, "total": 0.0}  # O(1)
    minutes = 0.0  # O(1)
    for t in plan.tasks:  # O(n) iterations
        p = predict_task(t, models, coef, plan=plan)  # O(M + L) per task
        tasks[t.id] = p  # O(1)
        minutes += p["est_time_min"]  # O(1)
        for k in ("input", "output", "cache_write", "cache_read", "total"):  # O(1) iterations (5 cost keys)
            totals[k] += p["cost"][k]  # O(1)
        for k in ("review", "rework"):  # O(1) iterations
            if k in p["cost"]:  # O(1)
                totals[k] = totals.get(k, 0.0) + p["cost"][k]  # O(1)
    out = {  # O(1)
        "tasks": tasks,  # O(1)
        "totals": {  # O(1)
            "tasks": len(tasks),  # O(1)
            "sum_task_min": round(minutes, 3),  # O(1)
            "cost_usd": {k: round(v, 6) for k, v in totals.items()},  # O(1)
        },  # O(1)
    }  # O(1)
    fr = final_review(coef)  # O(1)
    out["final_review"] = fr  # O(1)
    out["totals"]["extra_min"], out["totals"]["parts"] = fr["min"], {"final_review": fr["min"]}  # O(1)
    out["totals"]["cost_usd"]["final_review"] = fr["usd"]  # O(1)
    out["totals"]["cost_usd"]["total"] = round(out["totals"]["cost_usd"]["total"] + fr["usd"], 6)  # O(1)
    if coef.get("cost_calibration"):  # O(1)
        out["cost_calibration"] = coef["cost_calibration"]  # O(1)
    if coef.get("language"):  # the history time scale in force, so a scaled forecast says so | O(1)
        out["language"] = coef["language"]  # O(1)
    lv = coef.get("live")  # O(1)
    if lv:  # the live inputs in force, so the forecast names them | O(1)
        out["live"] = {k: lv[k] for k in ("tests", "contention", "task_test_min", "tail_add_min", "final_review") if k in lv}  # O(1)
    return out  # O(1)


# --------------------------------------------------------------------------
# Refit
# --------------------------------------------------------------------------

def _record_list(data: object) -> list[Any]:  # O(R)
    if isinstance(data, list):  # O(1)
        return data  # O(1)
    if isinstance(data, dict):  # O(1)
        for key in ("tasks", "task_times", "records", "est_time"):  # O(1) iterations (4 keys)
            v = data.get(key)  # O(1)
            if isinstance(v, list):  # O(1)
                return v  # O(1)
            if isinstance(v, dict):  # O(1)
                return [dict(r, task=k) if isinstance(r, dict) else r for k, r in v.items()]  # O(R) copy per dict
    return []  # O(1)


def _num(rec: dict[str, Any], *names: str) -> float | None:  # O(1)
    for n in names:  # O(1) iterations (<= 4 names)
        if n in rec and isinstance(rec[n], (int, float)):  # O(1)
            return float(rec[n])  # O(1)
    return None  # O(1)


def load_observations(paths: list[str]) -> list[dict[str, Any]]:  # O(S) total input + glob
    obs = []  # O(1)
    for pattern in paths:  # O(P) iterations
        files = sorted(glob.glob(pattern)) or [pattern]  # O(F log F) glob + sort
        for f in files:  # O(F) iterations per pattern
            data = _load_json(Path(f), "results file")  # O(S_f) read + parse
            for r in _record_list(data):  # O(R) iterations per file
                if not isinstance(r, dict):  # O(1)
                    continue  # O(1)
                loc = _num(r, "loc", "loc_owned", "LOC")  # O(1)
                actual = _num(r, "actual_min", "actual_time_min", "actual_minutes")  # O(1)
                if actual is None:  # O(1)
                    secs = _num(r, "actual_s", "actual_seconds", "seconds", "duration_s")  # O(1)
                    actual = secs / 60 if secs is not None else None  # O(1)
                if loc is None or actual is None:  # O(1)
                    continue  # O(1)
                slow = r.get("tests") == "slow" or r.get("slow") is True  # O(1)
                ov = _num(r, "start_overhead_min")  # O(1)
                if ov is None:  # O(1)
                    s_ov = _num(r, "start_overhead_s", "agent_start_overhead_s", "overhead_s")  # O(1)
                    ov = s_ov / 60 if s_ov is not None else None  # O(1)
                obs.append({"components": _num(r, "components") or 1.0, "loc": loc, "slow": bool(slow),  # O(1)
                            "model": r.get("model"), "actual": actual, "overhead": ov})  # O(1)
    return obs  # O(1)


def _solve(a: list[list[float]], b: list[float]) -> list[float]:  # O(k^3) = O(1) for k=4
    n = len(b)  # O(1)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]  # O(k^2)
    for col in range(n):  # O(k) iterations
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))  # O(k) per iteration
        if abs(m[piv][col]) < 1e-12:  # O(1)
            raise PredictError("singular system while refitting")  # O(1)
        m[col], m[piv] = m[piv], m[col]  # O(1)
        for r in range(n):  # O(k) iterations
            if r != col:  # O(1)
                f = m[r][col] / m[col][col]  # O(1)
                for c in range(col, n + 1):  # O(k) iterations
                    m[r][c] -= f * m[col][c]  # O(1)
    return [m[i][n] / m[i][i] for i in range(n)]  # O(k)


def mean_abs_error(obs: list[dict[str, Any]], models: dict[str, Any], coef: dict[str, Any]) -> float:  # O(N*M)
    errs: list[float] = []  # O(1)
    for o in obs:  # O(N) iterations
        feats = {"components": o["components"], "loc": o["loc"], "tests": "slow" if o["slow"] else "fast"}  # O(1)
        model = resolve_model(o["model"], models, coef)  # O(M)
        errs.append(abs(time_from(feats, model, models, coef) - o["actual"]))  # O(1)
    return sum(errs) / len(errs)  # O(N)


def _percentile(xs: list[float], q: float) -> float:  # O(N log N)
    xs = sorted(xs)  # O(N log N)
    pos = (len(xs) - 1) * q  # O(1)
    lo = int(math.floor(pos))  # O(1)
    hi = min(lo + 1, len(xs) - 1)  # O(1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)  # O(1)


def refit_band(obs: list[dict[str, Any]], coef: dict[str, Any]) -> dict[str, Any]:  # O(N log N)
    """high_min = p90 of observed actual task minutes, clamped to [4, 8], rounded to 0.5;
    low_min = 2.5 x the median agent start overhead when the results carry one, else unchanged."""
    band = dict(coef.get("size_band") or {"low_min": 1.5, "high_min": 6.0})  # O(1)
    p90 = _percentile([o["actual"] for o in obs], 0.9)  # O(N log N)
    band["high_min"] = round(min(8.0, max(4.0, p90)) * 2) / 2  # O(1)
    over = sorted(o["overhead"] for o in obs if o.get("overhead") is not None)  # O(N log N)
    if over:  # O(1)
        med = _percentile(over, 0.5)  # O(N)
        band["low_min"] = round(2.5 * med, 2)  # O(1)
    return band  # O(1)


def refit(obs: list[dict[str, Any]], models: dict[str, Any], coef: dict[str, Any], ridge: float = 0.25) -> tuple[dict[str, Any], dict[str, Any]]:  # O(N*M + N*k^2)
    if len(obs) < 4:  # O(1)
        raise PredictError(f"need at least 4 usable observations to refit, got {len(obs)}")  # O(1)
    coef = strip_live(coef)  # no live value is ever written | O(size of coef)
    t = coef["time"]  # O(1)
    prior = [t["base_min"], t["per_component_min"], t["per_loc_min"] * 100, t["slow_tests_min"]]  # O(1)
    fit_slow = sum(1 for o in obs if o["slow"]) >= SLOW_MIN_ROWS  # too few slow rows: keep the prior, one outlier would set it | O(N)
    rows, ys = [], []  # O(1)
    for o in obs:  # O(N) iterations
        model = resolve_model(o["model"], models, coef)  # O(M)
        row = [1.0, o["components"], o["loc"] * speed_scale(model, models, coef) / 100]  # O(1)
        slow = 1.0 if o["slow"] else 0.0  # O(1)
        rows.append(row + [slow] if fit_slow else row)  # O(1)
        ys.append(o["actual"] if fit_slow else o["actual"] - prior[3] * slow)  # O(1)
    k = len(rows[0])  # O(1)
    a = [[sum(r[i] * r[j] for r in rows) + (ridge if i == j else 0.0) for j in range(k)] for i in range(k)]  # O(N*k^2) = O(N)
    b = [sum(r[i] * y for r, y in zip(rows, ys)) + ridge * prior[i] for i in range(k)]  # O(N*k) = O(N)
    sol = _solve(a, b)  # O(k^3) = O(1)
    sol = [max(0.0, v) for v in sol] + ([] if fit_slow else [prior[3]])  # O(1)
    new = json.loads(json.dumps(coef))  # O(size of coef) JSON round trip
    new.pop("language", None)  # a project's history scale never goes into a coefficients file | O(1)
    new.pop("cost_calibration", None)  # nor does the user's history cost calibration | O(1)
    new["time"] = {"base_min": round(sol[0], 4), "per_component_min": round(sol[1], 4),  # O(1)
                   "per_loc_min": round(sol[2] / 100, 6), "slow_tests_min": round(sol[3], 4)}  # O(1)
    new["size_band"] = refit_band(obs, coef)  # O(N log N)
    before = mean_abs_error(obs, models, coef)  # O(N*M)
    after = mean_abs_error(obs, models, new)  # O(N*M)
    new["fit"] = {"n": len(obs), "mae_before_min": round(before, 4), "mae_after_min": round(after, 4)}  # O(1)
    return new, new["fit"]  # O(1)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:  # O(S + n*M + N*M) plus file I/O
    for s in (sys.stdout, sys.stderr):  # O(1) iterations (2 streams)
        if isinstance(s, io.TextIOWrapper):  # O(1)
            s.reconfigure(encoding="utf-8")  # O(1)
    ap = argparse.ArgumentParser(prog="predict.py", description="Stored predictor for task time, context and cost.")  # O(1)
    ap.add_argument("--plan", help="plan to predict")  # O(1)
    ap.add_argument("--models", help="models.json (default: config/models.json)")  # O(1)
    ap.add_argument("--coef", help="predictor.json (default: config/predictor.json)")  # O(1)
    ap.add_argument("--refit", nargs="+", metavar="RESULTS", help="refit coefficients from results JSON files")  # O(1)
    ap.add_argument("--out", help="write refitted coefficients here (default: the --coef file)")  # O(1)
    ap.add_argument("--dry-run", action="store_true", help="with --refit: print, do not write")  # O(1)
    args = ap.parse_args(argv)  # O(1)
    try:  # O(1)
        models = load_models(args.models)  # O(1)
        coef = load_coef(args.coef)  # O(1)
        if args.refit:  # O(1)
            obs = load_observations(args.refit)  # O(S_f) file reads
            new, fit = refit(obs, models, coef)  # O(N*M)
            dest = Path(args.out or args.coef or CONFIG_DIR / "predictor.json")  # O(1)
            if not args.dry_run:  # O(1)
                dest.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")  # O(1) file write
            print(json.dumps({"fit": fit, "time": new["time"], "size_band": new["size_band"], "written": None if args.dry_run else str(dest)}, indent=2))  # O(1)
            return 0  # O(1)
        if not args.plan:  # O(1)
            ap.error("--plan is required (or use --refit)")  # O(1)
        plan = plan_tools.Plan.load(args.plan)  # O(L) parse plan
        print(json.dumps(predict_plan(plan, models, coef), indent=2, ensure_ascii=False))  # O(n*M)
        return 0  # O(1)
    except (PredictError, plan_tools.PlanError) as exc:  # O(1)
        print(f"error: {exc}", file=sys.stderr)  # O(1)
        code: int = getattr(exc, "code", 2)  # O(1)
        return code  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
