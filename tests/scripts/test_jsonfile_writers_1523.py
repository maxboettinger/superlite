"""fleet_state.save, full_queue.write, corrections._write and t3_registry._atomic use jsonfile.write_atomic (#1523)."""
from __future__ import annotations

import json
import sys

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import corrections  # noqa: E402
import fleet_state  # noqa: E402
import full_queue  # noqa: E402
import jsonfile  # noqa: E402
import t3_registry  # noqa: E402


def record(monkeypatch):
    calls = []
    real = jsonfile.write_atomic

    def rec(path, data, **kw):
        calls.append((str(path), data, kw))
        return real(path, data, **kw)

    monkeypatch.setattr(jsonfile, "write_atomic", rec)
    return calls


def test_fleet_state_save_mode_0600_same_text(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    d = tmp_path / ".superlite"
    data = {"on": True, "workers": {}}
    fleet_state.save(d, data)
    p = fleet_state.path(d)
    assert p.read_text() == json.dumps(data, indent=2) + "\n"
    assert p.stat().st_mode & 0o777 == 0o600
    assert calls[0][2] == {"mode": 0o600}
    assert [x.name for x in p.parent.iterdir()] == [p.name]


def test_full_queue_write_mode_0600_no_mkdir(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    lock = tmp_path / "lock"
    full_queue.write(lock, [{"a": 1}])
    q = full_queue.queue_path(lock)
    assert q.read_text() == json.dumps([{"a": 1}]) and q.stat().st_mode & 0o777 == 0o600
    assert calls[0][2] == {"mode": 0o600, "mkdir": False}


def test_corrections_write_bytes_mode_0600(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    corrections._write(tmp_path, ["one"])
    p = tmp_path / corrections.FILE
    assert p.read_text() == corrections._render(["one"])
    assert p.stat().st_mode & 0o777 == 0o600
    assert calls[0][2] == {"mode": 0o600}
    assert [x.name for x in p.parent.iterdir()] == [p.name]


def test_t3_registry_files_stay_0600(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    f = tmp_path / "rec.json"
    t3_registry._atomic(f, b"{}")
    assert f.read_bytes() == b"{}" and f.stat().st_mode & 0o777 == 0o600
    assert calls[0][2] == {"mode": 0o600, "mkdir": False}
    assert [x.name for x in tmp_path.iterdir()] == ["rec.json"]


def test_save_and_corrections_create_missing_parent(tmp_path):
    d = tmp_path / "a" / "b"
    fleet_state.save(d, {"on": False})
    assert fleet_state.path(d).is_file()
    root = tmp_path / "repo"
    corrections._write(root, ["x"])
    assert (root / corrections.FILE).is_file()


def test_full_queue_write_missing_parent_raises(tmp_path):
    import pytest  # noqa: PLC0415
    with pytest.raises(FileNotFoundError):
        full_queue.write(tmp_path / "nope" / "lock", [])
