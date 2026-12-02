"""orchestrator: run_start and the leftovers split of `end` (#1418)."""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from test_orchestrator_end_archive_843 import dest_of, make_run
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import orchestrator  # noqa: E402


@pytest.fixture(autouse=True)
def private_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))


def age(p, days=30, at=None):
    t = (at or time.time()) - days * 86400
    os.utime(p, (t, t))


def now_iso(at=None):
    return datetime.fromtimestamp(at or time.time()).isoformat(timespec="seconds")


def test_run_start_reads_orchestrator_time(tmp_path):
    (tmp_path / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": "2026-12-02T10:00:00"}))
    assert orchestrator.run_start(tmp_path) == datetime(2026, 12, 2, 10, 0, 0).timestamp()


def test_run_start_falls_back_to_run_id(tmp_path):
    (tmp_path / "stable.json").write_text(json.dumps({"run_id": "20261202T090000Z-ab12cd"}))
    assert orchestrator.run_start(tmp_path) == datetime(2026, 12, 2, 9, 0, 0, tzinfo=timezone.utc).timestamp()


def test_run_start_none_without_markers(tmp_path):
    assert orchestrator.run_start(tmp_path) is None
    (tmp_path / "orchestrator.json").write_text(json.dumps({"time": "garbage"}))
    assert orchestrator.run_start(tmp_path) is None


def old_run(tmp_path, orch=True, at=None):
    """A run started at `at` (default: now) holding three files written 30 days before it."""
    main, wt, sd, plan = make_run(tmp_path)
    (sd / "stable.json").unlink()
    if orch:
        (sd / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": now_iso(at)}))
    (sd / "test-summary-old.json").write_text("{}")
    (sd / "briefs" / "old.md").write_text("old")
    if at:  # the current files are written at the run's start too
        for p in sd.rglob("*"):
            os.utime(p, (at, at))
    for p in (sd / "test-summary-old.json", sd / "metrics.jsonl", sd / "briefs" / "old.md"):
        age(p, at=at)
    return main, wt, sd


@pytest.mark.parametrize("at", [None, datetime(2027, 3, 1, 12, 0, 0).timestamp()], ids=["today", "2027"])
def test_end_moves_old_files_to_leftovers(tmp_path, at):
    main, wt, sd = old_run(tmp_path, at=at)
    (sd / "incidents.jsonl").write_text("{}\n")
    age(sd / "incidents.jsonl", at=at)
    (sd / "metrics.jsonl").unlink()
    started = json.loads((sd / "orchestrator.json").read_text())["time"]
    line = orchestrator.end(sd)
    dest = Path(dest_of(line))
    assert (dest / "progress.md").is_file() and (dest / "briefs" / "T1.md").is_file()
    lo = dest / "leftovers"
    assert (lo / "test-summary-old.json").is_file() and (lo / "incidents.jsonl").is_file()
    assert (lo / "briefs" / "old.md").is_file()
    for n in ("test-summary-old.json", "incidents.jsonl"):
        assert not (dest / n).exists()
    assert not (dest / "briefs" / "old.md").exists()
    info = json.loads((dest / "run.json").read_text())
    assert info["leftovers"] == ["briefs/old.md", "incidents.jsonl", "test-summary-old.json"]
    assert info["started"] == started
    assert "; 3 older files moved to " in line
    assert f"/leftovers (written before the run started {started})" in line


def test_end_leftovers_left_out_of_run_numbers(tmp_path, monkeypatch):
    main, wt, sd = old_run(tmp_path)
    (sd / "incidents.jsonl").write_text("{}\n")
    age(sd / "incidents.jsonl")
    seen = {}
    real = orchestrator._run_end_fields

    def spy(sd_, *a, **k):
        seen["files"] = {p.name for p in Path(sd_).iterdir()}
        return real(sd_, *a, **k)

    monkeypatch.setattr(orchestrator, "_run_end_fields", spy)
    orchestrator.end(sd)
    assert "incidents.jsonl" not in seen["files"] and "progress.md" in seen["files"]


def test_end_without_start_moves_nothing_aside(tmp_path):
    main, wt, sd = old_run(tmp_path, orch=False)
    age(sd / "progress.md")
    line = orchestrator.end(sd)
    dest = Path(dest_of(line))
    assert (dest / "progress.md").is_file()
    assert json.loads((dest / "run.json").read_text())["leftovers"] == []
    assert not (dest / "leftovers").exists()
    assert "older files" not in line


def test_end_only_leftovers_still_archives(tmp_path):
    main, wt, sd = old_run(tmp_path)
    for p in list(sd.iterdir()):
        if p.name not in ("orchestrator.json", "progress.md"):
            if p.is_dir():
                import shutil
                shutil.rmtree(p)
            else:
                p.unlink()
    age(sd / "progress.md")
    line = orchestrator.end(sd)
    dest = Path(dest_of(line))
    assert (dest / "orchestrator.json").is_file() and (dest / "leftovers" / "progress.md").is_file()


def test_lead_batch_ignores_plan_heading(tmp_path):
    (tmp_path / "briefs").mkdir()
    lead = tmp_path / "briefs" / "lead.md"
    lead.write_text("# Lead brief: plan /x/docs/plans/p.md\n")
    assert orchestrator.lead_batch(tmp_path) is None
    lead.write_text("# Lead brief: B441 (lead-run-archive)\n")
    assert orchestrator.lead_batch(tmp_path) == "B441"
