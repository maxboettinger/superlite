# tests/scripts/test_bg_release_hint_1415.py - backlog status hint applies fleet_io.bg_released to a lead's bg stop (#1415)
import json
import sys

import pytest
from test_plan_tools import SCRIPTS
from test_backlog_status_1377 import STOPPED, WAIT, doc, row_next, running
from test_bg_release_1409 import LEAD, transcript
from test_fleet_wait_bg_1180 import PAUSED

sys.path.insert(0, str(SCRIPTS))
import backlog_state as bs  # noqa: E402
import fleet_io  # noqa: E402
import herdr_client  # noqa: E402


def hint(tmp_path, monkeypatch, age, pane="done", text=LEAD, error=None):  # (row next, herdr listing calls) for a bg lead stop AGE ms old
    stop = {"ev": "stop", "t": 2000, "agent_id": "W2", "bg": True, "transcript": transcript(tmp_path, text), "last": "Status: BLOCKED - tui red"}
    (tmp_path / "metrics.jsonl").write_text(json.dumps(stop) + "\n", encoding="utf-8")
    calls = []

    def states():
        calls.append(1)
        if error:
            raise error
        return {"sl-m-W2": pane}

    monkeypatch.setattr(fleet_io, "now_ms", lambda: 2000 + age)
    monkeypatch.setattr(herdr_client, "agent_states", states)
    lines = bs.status_lines(doc([running(lead="W2", since=1000, agent="sl-m-W2")]), sd=tmp_path)
    return row_next(lines), len(calls)


def test_hint_names_lead_with_old_complete_bg_stop(tmp_path, monkeypatch):
    assert hint(tmp_path, monkeypatch, fleet_io.BG_MS + 1000)[0] == STOPPED


def test_hint_skips_young_bg_stop(tmp_path, monkeypatch):
    assert hint(tmp_path, monkeypatch, 3000) == (WAIT, 0)


def test_hint_skips_old_bg_stop_while_working(tmp_path, monkeypatch):
    assert hint(tmp_path, monkeypatch, fleet_io.BG_MS + 1000, pane="working")[0] == WAIT


def test_hint_old_bg_stop_unreachable_herdr_stopped(tmp_path, monkeypatch):
    err = herdr_client.HerdrError("unreachable", "x")
    assert hint(tmp_path, monkeypatch, fleet_io.BG_MS + 1000, error=err)[0] == STOPPED


def test_hint_old_bg_stop_without_report_skipped(tmp_path, monkeypatch):
    assert hint(tmp_path, monkeypatch, fleet_io.BG_MS + 1000, text=PAUSED)[0] == WAIT
