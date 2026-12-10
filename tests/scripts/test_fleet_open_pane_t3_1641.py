# tests/scripts/test_fleet_open_pane_t3_1641.py: open_pane takes only workers with a Herdr pane as split sources (#1641)
import pytest
from helpers.fleet import world, REAL, fleet  # noqa: F401

T3_W = {"state": "ready", "pane_id": None, "backend": "t3", "thread": "t-1"}

def _seed(world, workers):
    d = fleet.fs.load(world.sd); d["workers"] = workers; d["workspace_id"] = "w6"; fleet.fs.save(world.sd, d)

@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_t3_worker_is_no_split_source(world):
    _seed(world, {"W1": {"state": "ready", "pane_id": "w6:p1", "role": "lead"}, "W2": dict(T3_W)})
    world.fh.tab_panes = ["w6:p1"]
    fleet.open_pane(world.sd, "W3", "/p", {}, {"name": "x", "state": "starting"})
    assert ("pane_layout", None) not in world.fh.calls and ("pane_layout", "w6:p1") in world.fh.calls

@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_only_t3_workers_open_a_new_workspace(world):
    _seed(world, {"W2": dict(T3_W)})
    fleet.open_pane(world.sd, "W3", "/p", {}, {"name": "x", "state": "starting"})
    names = [c[0] for c in world.fh.calls]
    assert "create_workspace" in names and "pane_layout" not in names
