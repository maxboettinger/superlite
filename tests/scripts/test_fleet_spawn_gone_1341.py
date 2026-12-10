"""#1341: every spawn path registers its pane in fleet._INFLIGHT; a remote entry closes on its machine."""
from pathlib import Path
import pytest
from test_fleet import SCRIPTS  # noqa: F401
from helpers.fleet import world, REAL  # noqa: F401
import fleet  # noqa: E402
import fleet_io  # noqa: E402
import fleet_remote_worker  # noqa: E402
import fleet_state  # noqa: E402

FAKE_ONLY = pytest.mark.skipif(REAL, reason="reads the in-process herdr fake's call list; the real herdr_client's --machine routing runs in test_herdr_client.py")


@pytest.fixture(autouse=True)
def _clean():
    fleet._INFLIGHT.clear()
    yield
    fleet._INFLIGHT.clear()


def test_inflight_replaces_the_whole_entry(world):
    fleet.main(["on"])
    fleet._inflight(world.sd, "W2", "p2")
    assert fleet._INFLIGHT == {"sd": world.sd, "wid": "W2", "pane": "p2"}
    fleet._inflight(world.sd, "W3", "w6:p1", machine="m1", project=Path("/p"))
    assert fleet._INFLIGHT == {"sd": world.sd, "wid": "W3", "pane": "w6:p1", "machine": "m1", "project": "/p", "name": None}
    fleet._inflight(world.sd, "W4", "p4")
    assert fleet._INFLIGHT == {"sd": world.sd, "wid": "W4", "pane": "p4"}


def _calls(world):
    return world.fh.calls


@FAKE_ONLY
def test_stopped_line_closes_remote_pane_on_its_machine_and_drops_tree(world, monkeypatch, capsys):
    fleet.main(["on"])
    drops = []
    monkeypatch.setattr(fleet_remote_worker, "_drop", lambda *a: drops.append(a))
    fleet._inflight(world.sd, "W9", "p9", machine="m1", project="/p", name="tree-W9-ab12")
    assert fleet._stopped_line(None, 0, "fleet spawn: x") == 3
    assert capsys.readouterr().out == "BLOCKED: fleet spawn: x; W9 pane closed\n"
    calls = _calls(world)
    assert calls.index(("on", "m1")) < calls.index(("close_pane", "p9")) < calls.index(("off", "m1"))
    assert drops == [("m1", "/p", "tree-W9-ab12")]


@FAKE_ONLY
def test_stopped_line_keeps_tree_of_recorded_remote_worker(world, monkeypatch, capsys):
    fleet.main(["on"])
    drops = []
    monkeypatch.setattr(fleet_remote_worker, "_drop", lambda *a: drops.append(a))
    fleet_state.add_worker(world.sd, "W1", "p1", "claude1", "implementer", "sonnet")
    fleet._inflight(world.sd, "W1", "p1", machine="m1", project="/p")
    assert fleet._stopped_line(None, 0, "fleet spawn: x") == 3
    assert capsys.readouterr().out.endswith("; W1 left blocked\n")
    assert fleet_state.load(world.sd)["workers"]["W1"]["state"] == "blocked"
    calls = _calls(world)
    assert calls.index(("on", "m1")) < calls.index(("close_pane", "p1")) < calls.index(("off", "m1"))
    assert drops == []


@FAKE_ONLY
def test_stopped_line_local_entry_never_calls_on(world, capsys):
    fleet.main(["on"])
    fleet_state.add_worker(world.sd, "W1", "p1", "claude1", "implementer", "sonnet")
    fleet._inflight(world.sd, "W1", "p1")
    assert fleet._stopped_line(None, 0, "fleet spawn: x") == 3
    assert ("close_pane", "p1") in _calls(world)
    assert not [c for c in _calls(world) if c[0] == "on"]


def test_placed_remote_gone_is_not_started_locally(world, monkeypatch, capsys):
    fleet.main(["on"])
    brief = world.sd / "b.md"
    brief.write_text("do it\n")
    drops = []
    monkeypatch.setattr(fleet_remote_worker, "_drop", lambda *a: drops.append(a))
    monkeypatch.setattr(fleet, "_placed", lambda *a, **k: "m1")
    def spawn(sd, plan, tier, project, **kw):
        assert kw.get("machine") == "m1", "a placed spawn must pass its machine"
        fleet._inflight(sd, "W1", "p1", machine="m1", project="/p")
        raise fleet_state.Gone("W1", fleet_state.path(world.sd))
    monkeypatch.setattr(fleet, "spawn", spawn)
    capsys.readouterr()
    assert fleet.main(["spawn", "--role", "research", "--brief", str(brief), "--plan", str(world.sd)]) == 3
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and out.startswith("BLOCKED: fleet spawn: W1 has no record in")
    assert out.endswith("; W1 pane closed\n")


@FAKE_ONLY
def test_remote_brief_send_with_vanished_record_closes_its_pane(world, monkeypatch, capsys):
    fleet.main(["on"])
    brief = world.sd / "b.md"
    brief.write_text("do it\n")
    drops = []
    monkeypatch.setattr(fleet_remote_worker, "_drop", lambda *a: drops.append(a))
    monkeypatch.setattr(fleet, "spawn", lambda *a, **k: {"id": "W1", "pane_id": "p1", "machine": "m1", "project": "/p", "remote": {"name": "tree-W1-cd34"}})
    def boom(*a, **k): raise KeyError("W1")
    monkeypatch.setattr(fleet_io, "send_brief", boom)
    capsys.readouterr()
    assert fleet.main(["spawn", "--role", "research", "--machine", "m1", "--brief", str(brief), "--plan", str(world.sd)]) == 3
    assert capsys.readouterr().out.endswith("; W1 pane closed\n")
    calls = _calls(world)
    assert calls.index(("on", "m1")) < calls.index(("close_pane", "p1")) < calls.index(("off", "m1"))
    assert [d[2] for d in drops] == ["tree-W1-cd34"]


@FAKE_ONLY
def test_local_fallback_gone_closes_local_pane_not_on_the_failed_machine(world, monkeypatch, capsys):
    fleet.main(["on"])
    brief = world.sd / "b.md"
    brief.write_text("do it\n")
    drops = []
    monkeypatch.setattr(fleet_remote_worker, "_drop", lambda *a: drops.append(a))
    monkeypatch.setattr(fleet, "_placed", lambda *a, **k: "m1")
    def spawn(sd, plan, tier, project, **kw):
        if kw.get("machine"):
            raise SystemExit(3)
        fleet._inflight(sd, "W1", "p1")
        return {"id": "W1", "pane_id": "p1"}
    monkeypatch.setattr(fleet, "spawn", spawn)
    def boom(*a, **k): raise KeyError("W1")
    monkeypatch.setattr(fleet_io, "send_brief", boom)
    capsys.readouterr()
    assert fleet.main(["spawn", "--role", "research", "--brief", str(brief), "--plan", str(world.sd)]) == 3
    assert capsys.readouterr().out.endswith("; W1 pane closed\n")
    calls = _calls(world)
    assert ("close_pane", "p1") in calls
    assert not [c for c in calls if c[0] == "on"]
    assert drops == []
