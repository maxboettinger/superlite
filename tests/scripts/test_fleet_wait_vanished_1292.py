"""A remote worker whose pane stays missing from a reachable machine gets the machine skipped once (#1292)."""
import json, types
from helpers.fleet import io, fleet_io_world as world  # noqa: F401
import fleet_placement


def setup(world, monkeypatch, listing, machine="m1"):
    data = json.loads((world.sd / "fleet.json").read_text())
    w = data["workers"]["W1"]
    w.update(state="busy", task="T3", sent=5)
    if machine:
        w.update(machine=machine, state_dir=str(world.sd / "remote" / "W1"))
    (world.sd / "fleet.json").write_text(json.dumps(data))
    cur = {"v": listing}
    monkeypatch.setattr(io, "_remote", lambda: types.SimpleNamespace(states=lambda sd: cur["v"]))
    calls = []
    monkeypatch.setattr(fleet_placement, "skip_gone", lambda sd, label, wids, **k: calls.append((sd, label, wids)) or "placement: LINE")
    return io._Run(world.sd, ["W1"]), calls, cur


def poll(run, t):
    run.step({}, True, lambda: t, [])


def test_missing_30s_skips_once(world, monkeypatch, capsys):
    run, calls, _ = setup(world, monkeypatch, {})
    poll(run, 0); poll(run, 29999)
    assert calls == []
    poll(run, 30000)
    assert calls == [(world.sd, "m1", ["W1"])] and "placement: LINE" in capsys.readouterr().err
    poll(run, 60000)
    assert len(calls) == 1


def test_listed_again_resets(world, monkeypatch):
    run, calls, cur = setup(world, monkeypatch, {})
    poll(run, 0)
    cur["v"] = {"sl-proj-w1": "working"}
    poll(run, 20000)
    cur["v"] = {}
    poll(run, 40000); poll(run, 60000)
    assert calls == []
    poll(run, 70000)
    assert len(calls) == 1


def test_unreachable_never_skips(world, monkeypatch):
    run, calls, _ = setup(world, monkeypatch, {"sl-proj-w1": None})
    poll(run, 0); poll(run, 100000)
    assert calls == []


def test_local_worker_never_skips(world, monkeypatch):
    run, calls, _ = setup(world, monkeypatch, {}, machine=None)
    poll(run, 0); poll(run, 100000)
    assert calls == []
