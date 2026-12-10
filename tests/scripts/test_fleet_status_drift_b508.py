# tests/scripts/test_fleet_status_drift_b508.py - fleet status names a worker Herdr resumed without its launch argv (B508)
import json

import pytest
from test_fleet import FakeHerdr, fleet, world  # noqa: F401

ARGV = ["claude", "--agent", "superlite:implementer", "--strict-mcp-config"]


def arm(world, monkeypatch, answer, machine=None, listed=True, extra=None):  # one ready W1 with a launch argv; _drift answers ANSWER and logs its calls
    import fleet_io
    fleet.main(["on"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    data = json.loads((world.sd / "fleet.json").read_text())
    w = data["workers"]["W1"]
    w["launch"] = {"argv": list(ARGV)}
    if machine:
        w["machine"] = machine
    for k, v in (extra or {}).items():
        w[k] = v
    (world.sd / "fleet.json").write_text(json.dumps(data))
    calls = []
    answers = list(answer) if isinstance(answer, tuple) else [answer]
    monkeypatch.setattr(fleet_io, "_drift", lambda pane, a: calls.append((pane, list(a))) or (answers.pop(0) if len(answers) > 1 else answers[0]))
    name = data["workers"]["W1"]["name"]
    world.fh.agent_rows = [{"name": name, "pane_id": "p1"}] if listed else []
    return calls


def test_status_names_restore_for_a_resumed_worker(world, monkeypatch, capsys):
    calls = arm(world, monkeypatch, ["--strict-mcp-config"])
    capsys.readouterr()
    fleet.main(["status"])
    out = capsys.readouterr().out
    assert f"W1 RESUMED (Herdr resumed its session without its launch argv: missing --strict-mcp-config); run sl fleet restore --plan {world.sd}" in out
    assert calls == [("p1", ARGV)] and out.count("RESUMED") == 1


def test_status_quiet_when_argv_whole_or_unknown(world, monkeypatch, capsys):
    arm(world, monkeypatch, [])
    capsys.readouterr()
    fleet.main(["status"])
    assert "RESUMED" not in capsys.readouterr().out
    arm(world, monkeypatch, None)
    capsys.readouterr()
    fleet.main(["status"])
    assert "RESUMED" not in capsys.readouterr().out


@pytest.mark.parametrize("kw", [{"machine": "box"}, {"listed": False}, {"extra": {"role": "layer"}}, {"extra": {"launch": {}}}])
def test_status_skips_remote_and_unlisted_workers(world, monkeypatch, capsys, kw):
    calls = arm(world, monkeypatch, ["--x"], **kw)
    capsys.readouterr()
    fleet.main(["status"])
    assert calls == [] and "RESUMED" not in capsys.readouterr().out


def test_status_skips_a_t3_worker(world, monkeypatch, capsys):  # a T3 worker has a launch argv and a Herdr row of the same name, yet no pane to check
    import fleet_t3
    calls = arm(world, monkeypatch, ["--x"], extra={"backend": "t3", "thread": "th1"})
    monkeypatch.setattr(fleet_t3.t3_client, "thread_list", lambda project: [{"threadId": "th1"}])
    capsys.readouterr()
    fleet.main(["status"])
    assert calls == [] and "RESUMED" not in capsys.readouterr().out


def test_status_lists_agents_once(world, monkeypatch, capsys):
    arm(world, monkeypatch, [])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W2"]["launch"] = {"argv": list(ARGV)}
    (world.sd / "fleet.json").write_text(json.dumps(data))
    n = []
    world.fh.agents = lambda: n.append(1) or []
    fleet.main(["status"])
    assert n == [1]
