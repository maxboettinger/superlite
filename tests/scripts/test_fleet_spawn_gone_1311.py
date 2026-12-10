"""#1311: a spawn whose worker record vanished ends in one BLOCKED line, no traceback."""
import os
from pathlib import Path
import pytest
from test_fleet import SCRIPTS  # noqa: F401
from helpers.fleet import world  # noqa: F401
import fleet  # noqa: E402
import fleet_state  # noqa: E402

REAL = os.environ.get("SUPERLITE_REAL") == "1"


def test_gone_record_is_one_blocked_line(world, monkeypatch, capsys):
    fleet.main(["on"])
    def boom(*a, **k): raise fleet_state.Gone("W8", Path("/x/fleet.json"))
    monkeypatch.setattr(fleet, "_spawn_cmd", boom)
    assert fleet.main(["spawn", "--plan", str(world.sd)]) == 3
    cap = capsys.readouterr()
    assert cap.out == (f"BLOCKED: fleet spawn: W8 has no record in /x/fleet.json any more; another run may share or have replaced "
                       f"this fleet file (#1311): run sl fleet status --plan {world.sd}, then rerun the spawn\n")
    assert "Traceback" not in cap.err


def test_stopped_line_names_closed_pane_of_gone_worker(world, monkeypatch, capsys):
    fleet.main(["on"])
    closed = []
    monkeypatch.setattr(fleet.hc, "close_pane", lambda p, *a, **k: closed.append(p), raising=False)
    fleet._INFLIGHT.update(sd=world.sd, wid="W9", pane="p9")
    assert fleet._stopped_line(None, 0, "fleet spawn: x") == 3
    assert capsys.readouterr().out == "BLOCKED: fleet spawn: x; W9 pane closed\n"
    assert closed == ["p9"]


def test_stopped_line_existing_worker_left_blocked(world, monkeypatch, capsys):
    fleet.main(["on"])
    fleet_state.add_worker(world.sd, "W1", "p1", "claude1", "implementer", "sonnet")
    monkeypatch.setattr(fleet.hc, "close_pane", lambda p, *a, **k: None, raising=False)
    fleet._INFLIGHT.update(sd=world.sd, wid="W1", pane="p1")
    assert fleet._stopped_line(None, 0, "fleet spawn: x") == 3
    assert capsys.readouterr().out.endswith("; W1 left blocked\n")
    assert fleet_state.load(world.sd)["workers"]["W1"]["state"] == "blocked"


def _drop_record(sd, wid):
    with fleet_state.locked(sd):
        data = fleet_state.load(sd)
        data["workers"].pop(wid)
        fleet_state.save(sd, data)


def _gone_line(sd, tail):
    return (f"BLOCKED: fleet spawn: W1 has no record in {fleet_state.path(sd.resolve())} any more; another run may share or have replaced "
            f"this fleet file (#1311): run sl fleet status --plan {sd.resolve()}, then rerun the spawn{tail}\n")


@pytest.mark.skipif(REAL, reason="scripted prompt and close_pane calls need the in-process fake")
def test_record_gone_during_failed_start_still_closes_pane(world, monkeypatch, capsys):
    fleet.main(["on"])
    capsys.readouterr()
    def prompt(*a, **k):
        _drop_record(world.sd, "W1")
        return "blocked"
    monkeypatch.setattr(world.fh, "prompt", prompt)
    assert fleet.main(["spawn", "--plan", str(world.sd)]) == 3
    assert capsys.readouterr().out == _gone_line(world.sd, "; W1 pane closed")
    assert ("close_pane", "w6:p1") in world.fh.calls


@pytest.mark.skipif(REAL, reason="scripted prompt and close_pane calls need the in-process fake")
def test_record_gone_before_brief_send_closes_pane(world, monkeypatch, capsys):
    fleet.main(["on"])
    brief = world.sd / "b.md"
    brief.write_text("do it\n")
    real = fleet.spawn
    def spawn(*a, **k):
        w = real(*a, **k)
        capsys.readouterr()
        _drop_record(world.sd, w["id"])
        return w
    monkeypatch.setattr(fleet, "spawn", spawn)
    assert fleet.main(["spawn", "--plan", str(world.sd), "--brief", str(brief)]) == 3
    assert capsys.readouterr().out == _gone_line(world.sd, "; W1 pane closed")
    assert ("close_pane", "w6:p1") in world.fh.calls
