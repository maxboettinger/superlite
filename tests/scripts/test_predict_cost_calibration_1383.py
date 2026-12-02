"""#1383: history calibrates the task cost per model (median actual / predicted) and adds the measured rework share."""
from __future__ import annotations

import json
import sys

import pytest

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import plan_tools  # noqa: E402
import predict  # noqa: E402

SHIPPED = predict.CONFIG_DIR / "predictor.json"
CAL = {"sonnet": {"rows": 20, "scale": 2.0, "rework": 0.5}}


def rows(n, factor, rework=0.25, model="sonnet", loc=100):
    coef, models = predict.load_coef(str(SHIPPED)), predict.load_models()
    base = predict.cost_from({"components": 1, "loc": loc, "tests": "fast"}, predict.feats_peak(loc, coef), model, models, coef)["usd"]["total"]
    return [{"model": model, "loc": loc, "components": 1, "tests": "fast", "cost_usd": base * factor,
             "rework_cost": base * factor * rework} for _ in range(n)]


def test_cost_scales_per_model():
    out = predict.cost_scales(rows(20, 3.0), predict.load_models(), predict.load_coef(str(SHIPPED)))
    assert out == {"sonnet": {"rows": 20, "scale": 3.0, "rework": 0.25}}


def test_cost_scales_needs_enough_rows_and_clamps():
    models, coef = predict.load_models(), predict.load_coef(str(SHIPPED))
    assert predict.cost_scales(rows(19, 3.0), models, coef) == {}
    assert predict.cost_scales(rows(20, 50.0, rework=5.0), models, coef) == {"sonnet": {"rows": 20, "scale": 6.0, "rework": 2.0}}
    assert predict.cost_scales([{"model": "sonnet", "loc": None, "cost_usd": 1.0}] * 30, models, coef) == {}


def test_predict_task_applies_the_calibration(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text("# P\n\n**Goal:** t.\n\n### T1 task · Complexity 2 · Est. context 30k\n**Owns:** src/a.py\n**Components:** 1\n"
                 "**LOC owned:** 100\n**Tests:** fast\n**Model:** sonnet\n", encoding="utf-8")
    pl, models, coef = plan_tools.Plan.load(str(p)), predict.load_models(), predict.load_coef(str(SHIPPED))
    base = predict.predict_task(pl.tasks[0], models, coef)
    cal = predict.predict_task(pl.tasks[0], models, dict(coef, cost_calibration=CAL))
    assert cal["cost"]["input"] == pytest.approx(base["cost"]["input"] * 2.0, abs=1e-5)
    assert cal["cost"]["rework"] == pytest.approx(base["cost"]["total"], abs=1e-5)
    assert cal["cost"]["total"] == pytest.approx(base["cost"]["total"] * 3.0, abs=1e-5)
    assert cal["cost_calibration"] == CAL["sonnet"]
    assert cal["est_time_min"] == base["est_time_min"] and cal["tokens"] == base["tokens"]
    out = predict.predict_plan(pl, models, dict(coef, cost_calibration=CAL))
    assert out["totals"]["cost_usd"]["rework"] == pytest.approx(cal["cost"]["rework"], abs=1e-6)
    assert out["cost_calibration"] == CAL


def test_load_coef_reads_the_calibration_from_history(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    (home / "history.jsonl").write_text("".join(json.dumps(dict(r, task=f"T{i}", duration_s=300.0, language="python")) + "\n" for i, r in enumerate(rows(20, 3.0))),
                                        encoding="utf-8")
    assert predict.load_coef()["cost_calibration"] == {"sonnet": {"rows": 20, "scale": 3.0, "rework": 0.25}}
    assert "cost_calibration" not in predict.load_coef(str(SHIPPED))


def test_cost_scales_ignores_non_numeric_row_fields():
    models, coef = predict.load_models(), predict.load_coef(str(SHIPPED))
    data = rows(20, 3.0)
    data[0]["rework_cost"] = "n/a"
    data[1]["components"] = "two"
    assert predict.cost_scales(data, models, coef) == {"sonnet": {"rows": 20, "scale": 3.0, "rework": 0.237}}
