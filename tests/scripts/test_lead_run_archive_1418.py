"""orchestrator: run_start and the leftovers split of `end` (#1418)."""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from test_orchestrator_end_archive_843 import dest_of
from helpers.workflow import make_run
from helpers import SCRIPTS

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


def _set_ai(sd):
    assert orchestrator.main(["set", "ai", "--plan", str(sd)]) == 0


def test_second_set_same_session_keeps_start(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-a")
    main, wt, sd, plan = __import__("test_orchestrator_end_archive_843").make_run(tmp_path)
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan), "run_id": "20261202T090000Z-ab12cd", "run_session": "sess-a"}))
    (sd / "prime.md").write_text("p")
    (sd / "pool.json").write_text("{}")
    _set_ai(sd)
    before = time.time() - 60
    st = json.loads((sd / "orchestrator.json").read_text())
    st["started"] = now_iso(before)
    (sd / "orchestrator.json").write_text(json.dumps(st))
    for p in sd.rglob("*"):
        os.utime(p, (before + 30, before + 30))
    os.utime(sd / "orchestrator.json", (before, before))
    _set_ai(sd)
    assert orchestrator.run_start(sd) == datetime.fromisoformat(now_iso(before)).timestamp()
    line = orchestrator.end(sd)
    dest = Path(dest_of(line))
    for n in ("stable.json", "prime.md", "pool.json"):
        assert (dest / n).is_file()
    assert json.loads((dest / "run.json").read_text())["leftovers"] == []
    assert not (dest / "leftovers").exists()


def test_set_from_new_session_resets_start(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-b")
    sd = tmp_path / ".superlite"
    sd.mkdir()
    old = now_iso(time.time() - 30 * 86400)
    (sd / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": old, "started": old, "session": "sess-a"}))
    _set_ai(sd)
    assert abs(orchestrator.run_start(sd) - time.time()) < 60


def _started_by_a(tmp_path, marker):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    old = now_iso(time.time() - 3600)
    (sd / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": old, "started": old, "session": "sess-a"}))
    (sd / marker).write_text("{}")
    return sd, datetime.fromisoformat(old).timestamp()


def test_set_after_takeover_keeps_start(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-b")
    sd, old = _started_by_a(tmp_path, "stable.json")
    _set_ai(sd)
    assert orchestrator.run_start(sd) == old


def test_set_without_session_keeps_start_mid_run(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator.state, "session_id", lambda: None)
    sd, old = _started_by_a(tmp_path, "pool.json")
    _set_ai(sd)
    assert orchestrator.run_start(sd) == old


def test_run_start_prefers_started(tmp_path):
    (tmp_path / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": "2026-12-02T10:00:00", "started": "2026-12-01T08:00:00"}))
    assert orchestrator.run_start(tmp_path) == datetime(2026, 12, 1, 8, 0, 0).timestamp()


def test_set_on_run_without_started_keeps_time(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-b")
    main, wt, sd, plan = make_run(tmp_path)
    before = time.time() - 3600
    (sd / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": now_iso(before), "session": "sess-a"}))
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan), "run_id": "20261202T090000Z-ab12cd", "run_session": "sess-a"}))
    for p in sd.rglob("*"):
        os.utime(p, (before + 30, before + 30))
    _set_ai(sd)
    assert orchestrator.run_start(sd) == datetime.fromisoformat(now_iso(before)).timestamp()
    dest = Path(dest_of(orchestrator.end(sd)))
    assert (dest / "stable.json").is_file()
    assert not (dest / "leftovers" / "stable.json").exists()
