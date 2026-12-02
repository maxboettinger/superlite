"""A machine exclusion written into the run folder through `fleet placement exclude` is honoured by placement (#1368)."""
import json, subprocess, sys
import pytest
from test_fleet import world  # noqa: F401 (fixture)
from test_fleet_placement import env  # noqa: F401 (fixture)
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet  # noqa: E402
import fleet_placement as fp  # noqa: E402

THREE = {"machines": [{"name": "host1", "state": "ready", "room": 12}, {"name": "box", "state": "ready", "room": 12},
                      {"name": "mxn", "state": "ready", "room": 20}]}


@pytest.fixture
def repo(env, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("FAKE_ROOM_JSON", json.dumps(THREE))
    monkeypatch.setattr(fp.hc, "machines", lambda: [{"label": "box", "enabled": True}, {"label": "mxn", "enabled": True}])
    root = tmp_path / "repo"; sd = root / "app" / ".superlite"; sd.mkdir(parents=True)
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, capture_output=True)
    return type("R", (), {"root": root, "sd": sd})


def test_run_folder_exclusion_never_placed(repo):
    assert fp.choose(repo.sd, "implementer", repo.root, now=1.0) == "mxn"
    (repo.sd / "placement.json").write_text(json.dumps({"exclude": ["mxn"]}))
    assert fp.choose(repo.sd, "implementer", repo.root, now=2.0) != "mxn"


def test_explicit_machine_refused_by_run_file(repo):
    p = repo.sd / "placement.json"; p.write_text(json.dumps({"exclude": ["mxn"]}))
    why = fp.machine_refusal(repo.root, "mxn.tail", repo.sd)
    assert str(p) in why and "(#1096)" in why
    assert fp.machine_refusal(repo.root, "local", repo.sd) is None
    assert fp.machine_refusal(repo.root, "mxn.tail") is None


def test_add_excluded_merges_and_refuses_malformed(tmp_path):
    sd = tmp_path / "sd"; sd.mkdir()
    assert fp.add_excluded(sd, ["mxn"]) == (sd / "placement.json", ["mxn"])
    assert fp.add_excluded(sd, ["MXN", "studio"]) == (sd / "placement.json", ["mxn", "studio"])
    assert json.loads((sd / "placement.json").read_text())["exclude"] == ["mxn", "studio"]
    assert fp.add_excluded(sd, ["studio.lan"])[1] == ["mxn", "studio"]
    bad = tmp_path / "bad"; bad.mkdir(); (bad / "placement.json").write_text("not json")
    with pytest.raises(ValueError, match="not JSON"):
        fp.add_excluded(bad, ["x"])
    assert (bad / "placement.json").read_text() == "not json"


def test_cli_exclude_writes_and_shows(world, capsys, monkeypatch):  # noqa: F811
    monkeypatch.setattr(fp, "room", lambda sd, **k: {"local": {"state": "ready", "room": 12}})
    sd = str(world.sd)
    assert fleet.main(["placement", "exclude", "mxn", "studio", "--plan", sd]) == 0
    assert f"placement: excluded mxn, studio ({world.sd}/placement.json)" in capsys.readouterr().out
    assert fleet.main(["placement", "--plan", sd]) == 0
    assert f"excluded: mxn, studio ({world.sd}/placement.json" in capsys.readouterr().out


def test_cli_exclude_errors(world, capsys):  # noqa: F811
    sd = str(world.sd)
    assert fleet.main(["placement", "exclude", "--plan", sd]) == 2
    assert "error: fleet placement exclude needs at least one machine label" in capsys.readouterr().err
    assert fleet.main(["placement", "local", "mxn", "--plan", sd]) == 2
    assert "error: machine labels go only with exclude" in capsys.readouterr().err
    p = world.sd / "placement.json"; p.write_text("{")
    assert fleet.main(["placement", "exclude", "mxn", "--plan", sd]) == 2
    err = capsys.readouterr().err
    assert f"error: {p}: " in err and "; fix or remove it first" in err
    assert p.read_text() == "{"
