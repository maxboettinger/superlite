"""#1561: the suite term fits a per-run overhead and a seconds-per-case slope to the fast-run ledger lines."""
from __future__ import annotations

from test_predict_suite_review_787 import live_coef, plan_of, block, predict, predict_one, shipped, write_cases

FOUR = [(1, 200.1), (10, 201.0), (100, 210.0), (500, 250.0)]
SWIFT = "Tests/AppTests/BigTests.swift"


def ledger(tmp_path, runs, extra=()):
    led = tmp_path / ".superlite" / "progress.md"
    led.parent.mkdir(exist_ok=True)
    lines = [f"- tests fast passed={n} failed=0 skipped=0 seconds={s}" for n, s in runs] + list(extra)
    led.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return led


def write_swift(tmp_path, n=271):
    f = tmp_path / SWIFT
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("".join(f"@Test func c{i}() {{}}\n" for i in range(n)), encoding="utf-8")


def test_fit_separates_overhead(tmp_path):
    extra = ["- tests full passed=900 failed=0 skipped=0 seconds=90.0", "- tests fast passed=50 failed=0 skipped=0 seconds=0.0"]
    led = ledger(tmp_path, FOUR, extra)
    assert predict.ledger_case_fit([led]) == (200.0, 0.1, 4)


def test_fit_needs_two_case_counts(tmp_path):
    assert predict.ledger_case_fit([ledger(tmp_path, [(100, 50.0)] * 3)]) is None
    assert predict.ledger_case_fit([ledger(tmp_path, [])]) is None


def test_read_live_history_and_prior(tmp_path):
    ledger(tmp_path, FOUR)
    t = predict._read_live(tmp_path, shipped())["tests"]
    assert (t["case_s"], t["run_overhead_s"], t["case_source"]) == (0.1, 200.0, "history")
    ledger(tmp_path, [])
    t = predict._read_live(tmp_path, shipped())["tests"]
    assert (t["case_s"], t["run_overhead_s"], t["case_source"]) == (0.2, 0.0, "prior")


def test_field_shape_drops_overhead_per_case(tmp_path):
    runs = [(1, 110.0), (5, 180.0), (20, 170.0), (60, 160.0), (150, 240.0), (600, 230.0)]
    fit = predict.ledger_case_fit([ledger(tmp_path, runs)])
    assert fit is not None
    overhead, slope, lines = fit
    assert slope < 0.5 and overhead > 100 and lines == 6
    write_swift(tmp_path)
    live = predict._read_live(tmp_path, shipped())
    coef = predict.apply_live(shipped(), live)
    got = predict_one(tmp_path, coef, owns=SWIFT)
    assert got["suite"]["run_min"] < 4.0


def test_suite_term_adds_overhead(tmp_path):
    write_swift(tmp_path)
    coef = live_coef(tmp_path, case_s=0.1)
    coef["live"]["tests"]["run_overhead_s"] = 200.0
    got = predict_one(tmp_path, coef, owns=SWIFT)
    assert got["suite"] == {"files": [SWIFT], "cases": 271, "case_s": 0.1, "overhead_s": 200.0, "run_min": 3.785, "extra_min": 8.355}


def test_nearby_case_counts_give_no_fit(tmp_path):
    runs = [(20, 110.0)] * 3 + [(21, 230.0)]
    assert predict.ledger_case_fit([ledger(tmp_path, runs)]) is None


def test_fit_needs_three_counts_spanning_double(tmp_path):
    runs = [(20, 110.0), (21, 112.0)]
    assert predict.ledger_case_fit([ledger(tmp_path, runs)]) is None
    fit = predict.ledger_case_fit([ledger(tmp_path, runs + [(60, 130.0)])])
    assert fit is not None and abs(fit[1] - 0.5) < 0.01
    t = predict._read_live(tmp_path, shipped())["tests"]
    assert t["case_source"] == "history" and abs(t["case_s"] - 0.5) < 0.01


def test_zero_slope_with_overhead_keeps_suite(tmp_path):
    write_cases(tmp_path, 30)
    coef = live_coef(tmp_path, case_s=0.0)
    coef["live"]["tests"]["run_overhead_s"] = 180.0
    got = predict_one(tmp_path, coef)
    assert got["suite"]["run_min"] == 3.0
    assert got["extra_min"] == 6.0
