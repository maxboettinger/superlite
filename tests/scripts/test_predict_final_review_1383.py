"""#1383: every plan's forecast carries the expected final-review rounds, from history when the live inputs hold enough runs."""
from __future__ import annotations

import json
import os
import sys

import pytest

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import plan_tools  # noqa: E402
import predict  # noqa: E402

SHIPPED = predict.CONFIG_DIR / "predictor.json"


def plan_of(tmp_path, n=2):
    blocks = "".join(f"### T{i} task · Complexity 2 · Est. context 30k\n**Owns:** src/m{i}.py\n**Components:** 1\n**LOC owned:** 80\n"
                     "**Tests:** fast\n**Model:** sonnet\n\n" for i in range(1, n + 1))
    p = tmp_path / "plan.md"
    p.write_text("# P\n\n**Goal:** test.\n\n" + blocks, encoding="utf-8")
    return plan_tools.Plan.load(str(p))


def metrics_file(path, events):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in events) + "not json\n", encoding="utf-8")
    return path


def ev(kind, agent, typ="fleet:superlite:final-reviewer"):
    return {"ev": kind, "t": 1, "agent_id": agent, "type": typ}


def test_final_review_prior():
    assert predict.final_review({}) == {"rounds": 1.25, "round_min": 2.5, "min": 3.125, "usd": 0.625, "source": "prior"}


def test_final_review_from_live_history():
    fr = predict.final_review({"live": {"final_review": {"rounds": 1.5, "runs": 12}}})
    assert fr == {"rounds": 1.5, "round_min": 2.5, "min": 3.75, "usd": 0.75, "source": "history (12 runs)"}


def test_final_review_off():
    assert predict.final_review({"final_review": {"rounds": 0}}) == {"rounds": 0.0, "round_min": 2.5, "min": 0.0, "usd": 0.0, "source": "prior"}


def test_plan_without_flagged_words_gets_a_final_review_part(tmp_path):
    out = predict.predict_plan(plan_of(tmp_path), predict.load_models(), predict.load_coef(str(SHIPPED)))
    t = out["tasks"]
    assert all("review" not in x for x in t.values())
    assert out["final_review"]["source"] == "prior"
    assert out["totals"]["parts"] == {"final_review": 3.125} and out["totals"]["extra_min"] == 3.125
    assert out["totals"]["cost_usd"]["final_review"] == 0.625
    assert out["totals"]["cost_usd"]["total"] == pytest.approx(t["T1"]["cost"]["total"] + t["T2"]["cost"]["total"] + 0.625, abs=1e-5)
    assert out["totals"]["sum_task_min"] == round(t["T1"]["est_time_min"] + t["T2"]["est_time_min"], 3)


def test_final_review_rounds_counts_distinct_reviewers(tmp_path):
    p = metrics_file(tmp_path / "m.jsonl", [ev("launch", "W4"), ev("stop", "W4"), ev("launch", "W7"), ev("stop", "W7"),
                                             ev("stop", "a1", "superlite:final-reviewer"), ev("launch", "W2", "fleet:superlite:implementer")])
    assert predict.final_review_rounds(p) == 3
    assert predict.final_review_rounds(tmp_path / "missing.jsonl") == 0


def test_history_final_rounds_reads_archived_runs(tmp_path):
    runs = tmp_path / ".superlite" / "runs"
    metrics_file(runs / "20261201-100000-B1" / "metrics.jsonl", [ev("launch", "W1")])
    metrics_file(runs / "20261201-110000-B2" / "metrics.jsonl", [ev("launch", "W1"), ev("launch", "W2")])
    metrics_file(runs / "20261201-120000-B3" / "metrics.jsonl", [ev("launch", "W1", "fleet:superlite:implementer")])
    metrics_file(runs / "20261201-130000-B4" / "metrics.jsonl", [ev("launch", f"W{i}") for i in range(20)])
    assert sorted(predict.history_final_rounds(tmp_path)) == [1, 2]


def test_live_block_carries_history_rounds():
    coef = predict.apply_live(predict.load_coef(str(SHIPPED)), {"tests": {}, "contention": {}, "final_review": {"rounds": 1.4, "runs": 5}})
    assert predict.final_review(coef)["source"] == "history (5 runs)"
    assert predict.final_review(predict.strip_live(coef))["source"] == "prior"


def test_read_live_takes_the_history_mean(tmp_path, monkeypatch):
    monkeypatch.setattr(predict, "history_final_rounds", lambda root, keep=30, max_rounds=8: [1, 1, 2, 1, 2])
    assert predict._read_live(tmp_path, predict.load_coef(str(SHIPPED)))["final_review"] == {"rounds": 1.4, "runs": 5}
    monkeypatch.setattr(predict, "history_final_rounds", lambda root, keep=30, max_rounds=8: [1, 2])
    assert "final_review" not in predict._read_live(tmp_path, predict.load_coef(str(SHIPPED)))


def test_final_review_off_ignores_live_history():
    fr = predict.final_review({"final_review": {"rounds": 0}, "live": {"final_review": {"rounds": 1.5, "runs": 12}}})
    assert fr == {"rounds": 0.0, "round_min": 2.5, "min": 0.0, "usd": 0.0, "source": "prior"}


def test_history_final_rounds_never_opens_runs_beyond_keep(tmp_path, monkeypatch):
    runs = tmp_path / ".superlite" / "runs"
    old = metrics_file(runs / "old" / "metrics.jsonl", [ev("launch", "W1")])
    new = metrics_file(runs / "new" / "metrics.jsonl", [ev("launch", "W1"), ev("launch", "W2")])
    os.utime(old, (1000, 1000))
    os.utime(new, (2000, 2000))
    opened, real = [], predict.final_review_rounds
    monkeypatch.setattr(predict, "final_review_rounds", lambda p: opened.append(p) or real(p))
    assert predict.history_final_rounds(tmp_path, keep=1) == [2]
    assert opened == [new]


def test_refit_never_writes_the_users_cost_calibration(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    row = {"model": "sonnet", "loc": 100, "components": 1, "tests": "fast", "cost_usd": 5.0, "duration_s": 300.0}
    (tmp_path / "history.jsonl").write_text("".join(json.dumps(dict(row, task=f"T{i}")) + "\n" for i in range(predict.COST_MIN_ROWS)), encoding="utf-8")
    assert "cost_calibration" in predict.load_coef()
    results = tmp_path / "results.json"
    results.write_text(json.dumps([dict(row, loc=100 * i) for i in range(1, 5)]), encoding="utf-8")
    out = tmp_path / "predictor.json"
    assert predict.main(["--refit", str(results), "--out", str(out)]) == 0
    assert "cost_calibration" not in json.loads(out.read_text(encoding="utf-8"))
