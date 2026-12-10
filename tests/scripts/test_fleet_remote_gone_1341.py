"""#1341: a remote start registers its pane in fleet._INFLIGHT until it is ready or blocked."""
import pytest
from test_fleet_remote_worker import started  # noqa: F401
from helpers.fleet import fleet_remote_worker_world as world, Routed  # noqa: F401
import fleet  # noqa: E402
import fleet_state as fs  # noqa: E402
import fleet_remote_worker as rw  # noqa: E402


@pytest.fixture(autouse=True)
def _clean():
    fleet._INFLIGHT.clear()
    yield
    fleet._INFLIGHT.clear()


def test_remote_start_with_vanished_record_leaves_its_pane_in_flight(world):
    def wait_state(name, until, ms):
        with fs.locked(world.sd):
            d = fs.load(world.sd); d["workers"].pop("W1"); fs.save(world.sd, d)
        return "idle"
    world.fh.wait_state = wait_state
    with pytest.raises(fs.Gone):
        started(world)
    e = fleet._INFLIGHT
    assert (e["wid"], e["pane"], e["machine"], e["project"]) == ("W1", "w6:p1", "box", str(world.proj))


def test_remote_start_ready_clears_inflight(world):
    started(world)
    assert fleet._INFLIGHT == {}


def test_remote_signed_out_clears_inflight(world):
    world.fh.screen = "Please run /login\n"
    with pytest.raises(SystemExit) as e:
        started(world)
    assert e.value.code == 3 and fleet._INFLIGHT == {}
