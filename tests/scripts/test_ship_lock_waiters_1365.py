"""ship_lock.waiters lists the queue without writing it (#1365)."""
import sys
from pathlib import Path
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import ship_lock  # noqa: E402


def owner(bid, lead):
    return {"batch": bid, "lead": lead, "agent": None, "repo": "o/r"}


def test_waiters_lists_the_queue_and_writes_nothing(tmp_path):
    p = tmp_path / "locks" / "ship-o-r.lock"
    assert ship_lock.waiters(p, 1000) == [] and not p.parent.exists()
    ship_lock.acquire(p, owner("B1", "W1"), None, 1000)
    assert ship_lock.waiters(p, 1500) == []
    ship_lock.acquire(p, owner("B2", "main"), None, 2000)
    assert [(w["batch"], w["lead"]) for w in ship_lock.waiters(p, 3000)] == [("B2", "main")]
    q = Path(str(p) + ".queue")
    before = q.read_text()
    assert ship_lock.waiters(p, 2000 + ship_lock.QUEUE_STALE_MS + 1) == [] and q.read_text() == before
    ship_lock.release(p, "B2")
    assert ship_lock.waiters(p, 3000) == []
