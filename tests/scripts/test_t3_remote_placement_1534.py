# tests/scripts/test_t3_remote_placement_1534.py: under a T3 run, placement and --machine start a remote worker in a Herdr pane on its machine (#1534)
import json
from helpers.fleet import world  # noqa: F401  (world is a fixture; the import also sets sys.path)
from test_fleet_placement_spawn import pl  # noqa: F401  (pl is a fixture)
import fleet  # noqa: E402
import fleet_placement as fp  # noqa: E402


def _t3(sd):
    d = fleet.fs.load(sd)
    d["backend"] = "t3"
    fleet.fs.save(sd, d)


def test_placed_returns_the_machine_under_t3(world, monkeypatch):
    monkeypatch.setattr(fp, "enabled", lambda sd: True)
    monkeypatch.setattr(fp, "choose", lambda sd, role, project, brief=None: "box")
    (world.sd / "fleet.json").write_text(json.dumps({"on": True, "backend": "t3", "workers": {}}))
    assert fleet._placed(world.sd, "implementer", world.proj) == "box"


def test_placed_spawn_goes_remote_under_t3(pl, capsys):
    _t3(pl.sd)
    assert fleet.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert pl.asked == ["research"] and pl.remote == [("research", None, "box", None, str(pl.brief))] and pl.local == []
    assert pl.sent_briefs == ["W1"]
    assert fleet.fs.load(pl.sd)["workers"]["W1"]["machine"] == "box"


def test_machine_flag_starts_the_worker_there_under_t3(pl, capsys):
    _t3(pl.sd)
    assert fleet.main(["spawn", "--machine", "box", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert pl.asked == [] and pl.remote == [("research", None, "box", None, str(pl.brief))] and pl.local == []
    assert "Herdr-only" not in capsys.readouterr().err


def test_dispatch_places_remote_tasks_under_t3(pl, monkeypatch):
    _t3(pl.sd)
    import fleet_io as fio
    left, blocked = fleet._dispatch_placed(pl.sd, pl.plan, pl.proj, "T1", "fresh tier=sonnet", "sl", fio)
    assert (left, blocked) == ("", False) and pl.remote == [("implementer", "sonnet", "box", "T1", None)] and pl.sends == [("W1", ["T1"])]


def test_placement_names_the_backends_under_t3(pl, monkeypatch, capsys):
    monkeypatch.setattr(fp, "room", lambda sd, ttl=60.0, now=None: {"box": {"state": "ready", "room": 4}})
    assert fleet.main(["placement"]) == 0
    assert fleet.T3_PLACEMENT not in capsys.readouterr().out
    _t3(pl.sd)
    assert fleet.main(["placement"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "placement: spread" and out[1] == fleet.T3_PLACEMENT and "box: ready room 4" in out
