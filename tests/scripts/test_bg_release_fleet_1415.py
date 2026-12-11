"""fleet status and fleet report release a bg stop by fleet_io.bg_released: BG_MS old, json-valid report, pane not working (#1415)."""
import json
import sys

import pytest

from test_fleet import FakeHerdr, world  # noqa: F401
from test_plan_tools import SCRIPTS
from test_fleet_report_stop_1366 import on, _worker  # noqa: F401  (on is a fixture)
from test_bg_release_1409 import transcript
from test_fleet_wait_stale_stop_1165 import REPORT
from test_fleet_wait_bg_1180 import PAUSED
sys.path.insert(0, str(SCRIPTS))
import fleet  # noqa: E402
from superlite.fleet import wire as _fleet_wire  # noqa: E402
import fleet_io as fio  # noqa: E402
import fleet_state as fs  # noqa: E402

NOW = 50_000_000


@pytest.fixture
def listing(monkeypatch):
    box = {"calls": 0, "states": {}, "err": None}

    def agent_states():
        box["calls"] += 1
        err = box["err"]
        if isinstance(err, BaseException):
            raise err
        return box["states"]
    monkeypatch.setattr(_fleet_wire, "now_ms", lambda: NOW)
    monkeypatch.setattr(fleet.hc, "agent_states", agent_states, raising=False)
    return box


def _busy(w, tmp_path, t, text=REPORT, wid="W4"):
    _worker(w.sd, wid, state="busy", task="T3", sent=1000)
    d = tmp_path / wid; d.mkdir(exist_ok=True)
    tr = transcript(d, text)
    with (w.sd / "metrics.jsonl").open("a") as f:
        f.write(json.dumps({"ev": "stop", "t": t, "agent_id": wid, "bg": True, "transcript": tr, "last": "Status: DONE"}) + "\n")
    return tr


def _name(w, wid="W4"):
    return fs.name_of(w.sd, wid, fs.workers(w.sd)[wid])


def _status(w, capsys):
    fleet.main(["status", "--plan", str(w.sd)])
    return capsys.readouterr().out


OLD = NOW - fio.BG_MS - 1000


def test_status_shows_old_complete_bg_stop_reported(on, tmp_path, capsys, listing):
    _busy(on, tmp_path, OLD); listing["states"] = {_name(on): "idle"}
    assert "W4 reported " in _status(on, capsys)


def test_status_keeps_young_bg_stop_busy(on, tmp_path, capsys, listing):
    _busy(on, tmp_path, NOW - 3000)
    assert "W4 busy " in _status(on, capsys)
    assert listing["calls"] == 0


def test_status_keeps_old_bg_stop_busy_while_working(on, tmp_path, capsys, listing):
    _busy(on, tmp_path, OLD); listing["states"] = {_name(on): "working"}
    assert "W4 busy " in _status(on, capsys)


def test_status_old_bg_stop_unreachable_herdr_reported(on, tmp_path, capsys, listing):
    _busy(on, tmp_path, OLD); listing["err"] = fleet.hc.HerdrError("unreachable", "x")
    assert "W4 reported " in _status(on, capsys)


def test_status_keeps_old_paused_bg_stop_busy(on, tmp_path, capsys, listing):
    _busy(on, tmp_path, OLD, PAUSED); listing["states"] = {_name(on): "idle"}
    assert "W4 busy " in _status(on, capsys)


def test_status_reads_one_listing_for_two_workers(on, tmp_path, capsys, listing):
    _busy(on, tmp_path, OLD); _busy(on, tmp_path, OLD, wid="W5")
    out = _status(on, capsys)
    assert "W4 reported " in out and "W5 reported " in out
    assert listing["calls"] == 1


def test_report_prints_old_complete_bg_stop(on, tmp_path, capsys, listing):
    tr = _busy(on, tmp_path, OLD); listing["states"] = {_name(on): "idle"}
    assert fleet.main(["report", "W4", "--plan", str(on.sd)]) == 0
    cap = capsys.readouterr()
    assert cap.out.strip() == fio.report_text(tr).strip()
    assert "turn ended, not collected" in cap.err


def test_report_refuses_young_bg_stop(on, tmp_path, capsys, listing):
    _busy(on, tmp_path, NOW - 3000)
    assert fleet.main(["report", "W4", "--plan", str(on.sd)]) != 0
    assert "error: W4 is busy on T3; run sl fleet wait W4 first" in capsys.readouterr().err
