# tests/scripts/test_fleet_wait_resumed_1587.py - fleet wait ends on a worker Herdr resumed without its launch argv (#1587)
import json
from test_fleet_io import transcript, fs  # noqa: F401
from helpers import make_plan  # noqa: F401
from helpers.fleet import FleetIoFakeHerdr as FakeHerdr, fleet_io_world as world, io  # noqa: F401
from test_fleet_wait_wave_683 import fleet, stop, _sleep  # noqa: F401  (the busy-worker fixture, stop records and the sleep reset)


def arm(world, monkeypatch, answer, argv=("--agent", "a"), machine=None, pane="w1:p2"):  # one busy W1 with a launch argv; _drift answers ANSWER and logs its calls
    fleet(world, 1)
    data = json.loads((world.sd / "fleet.json").read_text())
    w = data["workers"]["W1"]
    w["pane_id"] = "w1:p2"
    if argv is not None:
        w["launch"] = {"argv": list(argv)}
    if machine:
        w["machine"] = machine
    (world.sd / "fleet.json").write_text(json.dumps(data))
    calls = []
    answers = list(answer) if isinstance(answer, tuple) else [answer]  # a tuple: one answer per call, the last repeats
    monkeypatch.setattr(io, "_drift", lambda pane, a: calls.append((pane, list(a))) or (answers.pop(0) if len(answers) > 1 else answers[0]), raising=False)
    world.fh.agents = lambda: [{"name": "sl-proj-w1", "pane_id": pane}]  # Herdr's agent list holds W1 in PANE
    return calls


def test_resumed_ends_wave(world, monkeypatch, capsys):
    arm(world, monkeypatch, ["--agent"])
    out = io.wait(world.sd, None, 600000, wave=True)
    assert [(r["id"], r["status"]) for r in out] == [("W1", "RESUMED")]
    assert f"W1 T1 RESUMED (Herdr resumed its session without its launch argv: missing --agent); run sl fleet restore --plan {world.sd}" in capsys.readouterr().out
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "busy"


def test_wave_failure_true():
    assert io.wave_failure({"status": "RESUMED", "findings": 0})


def test_reported_collected_first(world, tmp_path, monkeypatch):
    calls = arm(world, monkeypatch, ["--agent"])
    stop(world, tmp_path, "W1", 0, "Status: DONE")
    world.todo[0][1]()
    world.todo.clear()
    out = io.wait(world.sd, None, 600000, wave=True)
    assert [r["status"] for r in out] == ["DONE"] and calls == []


def test_checked_once(world, tmp_path, monkeypatch):
    calls = arm(world, monkeypatch, [])
    stop(world, tmp_path, "W1", 10, "Status: DONE")
    out = io.wait(world.sd, None, 600000, wave=True)
    assert [r["status"] for r in out] == ["DONE"] and len(calls) == 1


def test_clean_keeps_waiting(world, tmp_path, monkeypatch):
    arm(world, monkeypatch, [])
    stop(world, tmp_path, "W1", 10, "Status: DONE")
    assert [r["status"] for r in io.wait(world.sd, None, 600000, wave=True)] == ["DONE"]


def test_none_keeps_waiting(world, tmp_path, monkeypatch):
    arm(world, monkeypatch, None)
    stop(world, tmp_path, "W1", 10, "Status: DONE")
    assert [r["status"] for r in io.wait(world.sd, None, 600000, wave=True)] == ["DONE"]


def test_remote_not_checked(world, tmp_path, monkeypatch):
    calls = arm(world, monkeypatch, ["--agent"], machine="mxn")
    stop(world, tmp_path, "W1", 10, "Status: DONE")
    try:
        io.wait(world.sd, None, 30000, wave=True)
    except Exception:
        pass
    assert calls == []


def test_no_launch_not_checked(world, tmp_path, monkeypatch):
    calls = arm(world, monkeypatch, ["--agent"], argv=None)
    stop(world, tmp_path, "W1", 10, "Status: DONE")
    assert [r["status"] for r in io.wait(world.sd, None, 600000, wave=True)] == ["DONE"] and calls == []


def test_pane_from_agent_list(world, tmp_path, monkeypatch):
    calls = arm(world, monkeypatch, [], pane="w1:p9")
    stop(world, tmp_path, "W1", 10, "Status: DONE")
    io.wait(world.sd, None, 600000, wave=True)
    assert calls[0][0] == "w1:p9"


def test_unknown_rechecked(world, monkeypatch, capsys):
    calls = arm(world, monkeypatch, (None, ["--agent"]))
    out = io.wait(world.sd, None, 600000, wave=True)
    assert [r["status"] for r in out] == ["RESUMED"] and len(calls) == 2
    assert world.clock.t[0] - world.sent >= io.PROBE_MS


def test_not_listed_no_check(world, tmp_path, monkeypatch):
    calls = arm(world, monkeypatch, ["--agent"])
    world.fh.agents = lambda: [{"name": "sl-proj-other", "pane_id": "w1:p5"}]
    stop(world, tmp_path, "W1", 10, "Status: DONE")
    assert [r["status"] for r in io.wait(world.sd, None, 600000, wave=True)] == ["DONE"] and calls == []


def test_two_flags_comma(world, monkeypatch, capsys):
    arm(world, monkeypatch, ["--agent", "--model"])
    io.wait(world.sd, None, 600000, wave=True)
    assert "missing --agent, --model);" in capsys.readouterr().out


def test_resumed_with_busy_sibling(world, monkeypatch):
    arm(world, monkeypatch, ["--agent"])
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W2"] = {**data["workers"]["W1"], "name": "sl-proj-w2", "pane_id": "w6:p2", "launch": {}}
    (world.sd / "fleet.json").write_text(json.dumps(data))
    world.fh.states = [{"sl-proj-w1": "working", "sl-proj-w2": "working"}]
    out = io.wait(world.sd, None, 600000, wave=True)
    assert [(r["id"], r["status"]) for r in out] == [("W1", "RESUMED")]
