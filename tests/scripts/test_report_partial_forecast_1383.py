"""#1383: the build report compares only the tasks its forecast covered, says so, and names the biggest cost miss."""
from __future__ import annotations

import json
import sys

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import metrics  # noqa: E402
import report  # noqa: E402


def row(tid, minutes, cost, rework=0.0):
    return {"task": tid, "model": "sonnet", "duration_s": minutes * 60, "start_s": 0.0, "done_s": minutes * 60, "cost_usd": cost,
            "rework_cost": rework, "first_time_pass": True, "rework_dispatches": 0, "on_critical_path": False}


def collect(tmp_path, monkeypatch, ptasks, rows):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    proj = {"v": 1, "saved": "2026-12-02T10:00:00", "plan_sha": None, "wall_min": 4.0, "critical_path": ["T1"], "critical_path_min": 4.0,
            "peak_width": 2, "sum_task_min": sum(t["pred_min"] for t in ptasks.values()), "cost_usd": 9.99, "agents": len(ptasks), "tasks": ptasks}
    (sl / "projection.json").write_text(json.dumps(proj), encoding="utf-8")
    monkeypatch.setattr(metrics, "task_records", lambda *a, **k: rows)
    monkeypatch.setattr(metrics, "agent_records", lambda *a, **k: [{} for _ in rows])
    monkeypatch.setattr(metrics, "coordinator_record", lambda *a, **k: None)
    return report.collect(None, sl)


def fc(pred_min, cost=None):
    return {"pred_min": pred_min, "model": "sonnet", **({"cost_usd": cost} if cost is not None else {})}


def test_partial_forecast_compares_covered_tasks_only(tmp_path, monkeypatch):
    c = collect(tmp_path, monkeypatch, {"T1": fc(2.0, 0.10), "T8": fc(4.0, 0.20)}, [row(f"T{i}", 3.0, 0.30) for i in range(1, 11)])
    assert c["coverage"] == {"covered": 2, "tasks": 10}
    assert "partial forecast: 2 of 10 tasks" in c["projection_note"]
    h = c["headline"]
    assert h["task_min"] == {"projected": 6.0, "actual": 6.0}
    assert h["cost_usd_agents"] == {"projected": 0.3, "actual": 0.6}
    assert h["wall_min"]["projected"] is None and h["agents"]["projected"] is None
    txt = report.render(c)
    assert "partial forecast: 2 of 10 tasks" in txt
    assert next(ln for ln in txt.splitlines() if ln.startswith("wall-clock")).rstrip().endswith("n/a")
    assert report.takeaway(c).startswith("partial forecast 2 of 10")
    s = report.summary(c, tmp_path / "r.md")
    assert "partial forecast: 2 of 10 tasks; wall-clock and agents not compared" in s and len(s.splitlines()) <= 10


def test_full_forecast_names_the_cost_miss(tmp_path, monkeypatch):
    c = collect(tmp_path, monkeypatch, {"T1": fc(1.0, 0.25), "T2": fc(2.0, 0.30)}, [row("T1", 3.0, 0.30), row("T2", 2.0, 0.90, rework=0.60)])
    assert c["coverage"] == {"covered": 2, "tasks": 2} and "partial" not in c["projection_note"]
    h = c["headline"]
    assert h["wall_min"]["projected"] == 4.0 and h["agents"]["projected"] == 2
    assert h["cost_usd_agents"] == {"projected": 0.55, "actual": 1.8}
    t2 = next(t for t in c["tasks"] if t["task"] == "T2")
    assert t2["pred_cost"] == 0.3 and t2["cost_delta"]["abs"] == 1.2
    assert "biggest miss T1; biggest cost miss T2 (+$1.20)" in report.takeaway(c)
    assert "biggest cost miss T2: predicted $0.30 actual $1.50 (+$1.20, +400%)" in report.summary(c, tmp_path / "r.md")


def test_old_projection_without_task_costs_keeps_its_total(tmp_path, monkeypatch):
    c = collect(tmp_path, monkeypatch, {"T1": fc(1.0)}, [row("T1", 1.0, 0.2)])
    assert c["headline"]["cost_usd_agents"]["projected"] == 9.99
    assert c["tasks"][0]["pred_cost"] is None and c["tasks"][0]["cost_delta"] == {"abs": None, "pct": None}
