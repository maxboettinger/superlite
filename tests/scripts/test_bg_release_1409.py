# tests/scripts/test_bg_release_1409.py - one BG_MS release rule: fleet wait and backlog wait release the same held bg stop (#1409)
import json
import sys

import pytest
from test_fleet_io import rec, user, assistant  # noqa: F401  (world is a fixture)
from helpers.fleet import fleet_io_world as world, io  # noqa: F401  (world is a fixture)
from test_fleet_wait_stale_stop_1165 import REPORT, at
from test_fleet_wait_bg_1180 import PAUSED, turn, worker
from helpers.backlog import backlog_run_bk as bk, get, run, running  # noqa: F401  (bk is a fixture)
import backlog_run as br  # noqa: E402

LEAD = "Status: BLOCKED - tui red\n```json\n" + json.dumps({"status": "BLOCKED", "files": [], "tests": "none", "red": "none", "findings": [], "summary": "tui red"}) + "\n```"


def transcript(tmp_path, text):  # one sender turn answered by TEXT
    tr = tmp_path / "w.jsonl"
    rec(tr, at(user("# Task T3"), 1.0), at(assistant(text), 1.5))
    return str(tr)


@pytest.mark.parametrize("text,bg,st,age,want", [
    (REPORT, True, "idle", io.BG_MS, True),
    (REPORT, True, None, io.BG_MS + 1, True),
    (REPORT, True, "done", io.BG_MS + 1, True),
    (REPORT, True, "idle", io.BG_MS - 1, False),
    (REPORT, True, "working", io.BG_MS + 1, False),
    (PAUSED, True, "idle", io.BG_MS + 1, False),
    (REPORT, False, "idle", io.BG_MS + 1, False),
])
def test_bg_released_rule(tmp_path, text, bg, st, age, want):
    r = {"ev": "stop", "t": 2000, "transcript": transcript(tmp_path, text), "last": "x", **({"bg": True} if bg else {})}
    assert io.bg_released(r, st, 2000 + age) is want


def test_bg_released_without_transcript_or_record():
    assert io.bg_released({"ev": "stop", "t": 0, "bg": True, "last": "Status: DONE"}, "idle", io.BG_MS * 2) is False
    assert io.bg_released(None, "idle", io.BG_MS) is False


def test_fleet_wait_uses_the_shared_rule(world, tmp_path, monkeypatch):  # a young bg stop the rule releases is collected
    turn(world, tmp_path, REPORT, bg=True); world.fh.states = [{"sl-proj-w1": "idle"}]
    monkeypatch.setattr(io, "bg_released", lambda rec, st, now: True)
    out = io.wait(world.sd, ["W1"], 30000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "transcript")] and worker(world)["state"] != "busy"


def lead_stop(bk, tmp_path, monkeypatch, age, pane):  # a bg stop of lead W1 with a complete report, AGE ms before now
    running(bk); bk.states["sl-m-W1"] = pane
    bk.stops["W1"] = {"t": 2000, "last": "Status: BLOCKED - tui red", "transcript": transcript(tmp_path, LEAD), "bg": True}
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "report_text", io.report_text, raising=False)
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "READ_MS", io.READ_MS, raising=False)
    monkeypatch.setattr(br, "_now_ms", lambda: 2000 + age)


def test_backlog_wait_releases_an_old_complete_bg_stop(bk, tmp_path, monkeypatch, capsys):
    lead_stop(bk, tmp_path, monkeypatch, io.BG_MS + 1000, "done")
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert out.startswith("B1 parked: Status: BLOCKED - tui red") and get(bk, "B1")["state"] == "parked"


def test_backlog_wait_holds_a_young_bg_stop(bk, tmp_path, monkeypatch, capsys):
    lead_stop(bk, tmp_path, monkeypatch, 3000, "done")
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "parked" not in out and get(bk, "B1")["state"] == "running" and not any(c[0] in ("text", "stop") for c in bk.calls)


def test_backlog_wait_holds_a_bg_stop_while_working(bk, tmp_path, monkeypatch, capsys):
    lead_stop(bk, tmp_path, monkeypatch, io.BG_MS + 1000, "working")
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert get(bk, "B1")["state"] == "running" and not any(c[0] in ("text", "stop") for c in bk.calls)
