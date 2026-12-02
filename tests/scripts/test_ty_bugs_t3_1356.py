"""Runtime bugs ty exposed in task T3's files (#1356)."""
from __future__ import annotations

import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parents[2] / "bench"
sys.path.insert(0, str(BENCH))
import predict_calibration as pc  # noqa: E402


def test_load_skips_run_whose_plan_graph_does_not_parse(tmp_path, monkeypatch):
    """plan_report returns None for such a plan; load() subscripted it and raised TypeError."""
    results, runs = tmp_path / "results", tmp_path / "runs"
    results.mkdir()
    (runs / "combo-superlite-x").mkdir(parents=True)
    (results / "combo-superlite-x.jsonl").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(pc.harness, "RESULTS", results)
    monkeypatch.setattr(pc.harness, "RUNS", runs)
    monkeypatch.setattr(pc.harness, "read_events", lambda p: [{"type": "system"}])
    monkeypatch.setattr(pc.bsa, "final_plan", lambda rd: tmp_path / "plan.md")
    monkeypatch.setattr(pc.bsa, "plan_report", lambda pp: None)
    timeline = {"first_implementer_s": 1.0, "last_build_end_s": 2.0, "final_review_end_s": None,
                "plan_write_s": None, "last_event_s": 3.0}
    monkeypatch.setattr(pc.harness, "dispatch_stats",
                        lambda events, rd: {"timeline": timeline, "dispatches": [], "max_concurrent_agents": 1})
    monkeypatch.setattr(pc.harness, "mechanical_score", lambda rd, events, dispatches: ([], None))
    assert pc.load() == ([], {})
