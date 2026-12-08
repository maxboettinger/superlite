"""pool entries for T3 workers (T12): a T3 record is remote, so prune leaves it to fleet.json, and sync
takes the herdr baseline path for it."""
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import fleet_io  # noqa: E402
import pool  # noqa: E402


def test_remote_t3():
    assert pool._remote({"id": "W1", "backend": "t3"}, {"state": "ready"}) is True
    assert pool._remote({"id": "W1", "backend": "herdr"}, {"state": "ready"}) is False
    assert pool._remote({}, {"backend": "t3"}) is True


def test_prune_keeps_t3_without_herdr():
    data = {"agents": [{"id": "W1", "backend": "t3"}]}
    assert pool.prune(data, {"W1": {"name": "sl-a-w1", "state": "ready", "backend": "t3"}}, "s", set()) == ([], [])
    assert data["agents"] == [{"id": "W1", "backend": "t3"}]


def test_sync_baseline_t3(tmp_path, monkeypatch):
    (tmp_path / "fleet.json").write_text("{}")
    monkeypatch.setattr(fleet_io, "baseline_k", lambda sd, wid: 12.5)
    data = {"agents": [{"id": "W1", "backend": "t3"}]}
    pool.sync(data, tmp_path, 0)
    assert data["agents"][0]["baseline_k"] == 12.5
