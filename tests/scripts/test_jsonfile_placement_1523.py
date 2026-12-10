"""fleet_placement and fleet_remote read, write and lock through jsonfile (#1523)."""
import json
import sys
from pathlib import Path

import pytest

SCRIPTS = (Path(__file__).resolve().parents[2] / "skills"
           / "subagent-driven-development" / "scripts")
sys.path.insert(0, str(SCRIPTS))
import fleet_placement as fp  # noqa: E402
import fleet_remote as fr  # noqa: E402
import jsonfile  # noqa: E402

BAD = ("[1]", "{nope", None)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    return tmp_path


def put(home, text):
    m = home / "machine.json"
    m.unlink(missing_ok=True)
    if text is not None:
        m.write_text(text)


def test_machine_cfg_and_margin_read_through_read_object(home, monkeypatch):
    seen = []
    real = jsonfile.read_object
    monkeypatch.setattr(jsonfile, "read_object", lambda p, **kw: (seen.append(Path(p)), real(p, **kw))[1])
    put(home, json.dumps({"remote_tree": ["ssh", "x"], "remote_margin": -2}))
    assert fp._machine_cfg("remote_tree") == ["ssh", "x"]
    assert fp._margin() == -2
    assert seen == [home / "machine.json"] * 2
    for bad in (*BAD, '{"remote_margin": true}'):
        put(home, bad)
        assert fp._machine_cfg("remote_tree") is None
        assert fp._margin() == fp.MARGIN


def test_tree_argv_reads_through_read_object(home, monkeypatch):
    seen = []
    real = jsonfile.read_object
    monkeypatch.setattr(jsonfile, "read_object", lambda p, **kw: (seen.append(Path(p)), real(p, **kw))[1])
    put(home, '{"remote_tree": ["ssh", "x"]}')
    assert fr.tree_argv() == ["ssh", "x"]
    assert seen == [home / "machine.json"]
    for bad in (*BAD, '{"remote_tree": []}'):
        put(home, bad)
        assert fr.tree_argv() is None


def test_placement_write_keeps_mode_0600_and_no_mkdir(tmp_path, monkeypatch):
    seen = []
    real = jsonfile.write_atomic
    monkeypatch.setattr(jsonfile, "write_atomic", lambda p, d, **kw: (seen.append(kw), real(p, d, **kw))[1])
    p = tmp_path / "room-skip.json"
    fp._write(p, {"a": 1})
    assert json.loads(p.read_text()) == {"a": 1}
    assert seen == [{"mode": 0o600, "mkdir": False}]
    assert p.stat().st_mode & 0o777 == 0o600


def test_placement_lock_file_name_kept(tmp_path, monkeypatch):
    seen = []
    real = jsonfile.locked
    monkeypatch.setattr(jsonfile, "locked", lambda p: (seen.append(Path(p)), real(p))[1])
    with fp._lock(tmp_path):
        pass
    assert seen == [tmp_path / "room-skip.json.lock"]
