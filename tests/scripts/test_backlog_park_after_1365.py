"""sl backlog park --after: a parked batch resumes once the batches it waits for shipped (#1365)."""
import sys
import types
import pytest
from backlog_fixtures import batch as b
from test_backlog_cli import bk, cli  # noqa: F401
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog as bl  # noqa: E402
import backlog_state as bs  # noqa: E402
import backlog_undo  # noqa: E402


def data(*batches):
    return {"batches": list(batches), "skipped": [], "outside": []}


def test_park_after_links_a_parked_batch_and_keeps_its_reason():
    d = data(b("B1", ["a.py"], "parked", reason="BLOCKED: still waiting"), b("B2", ["b.py"], "running"))
    assert bs.park(d, "B1", None, ["B2"]) == "B1 parked: BLOCKED: still waiting; sl backlog run resumes it once B2 shipped"
    assert d["batches"][0]["after"] == ["B2"] and d["batches"][0]["state"] == "parked"


def test_park_after_parks_a_planned_batch():
    d = data(b("B1", ["a.py"]), b("B2", ["b.py"]), b("B3", ["c.py"], "running"))
    assert bs.park(d, "B1", None, ["B2", "B3", "B2"]) == "B1 parked: waits for B2 and B3; sl backlog run resumes it once B2 and B3 shipped"
    x = d["batches"][0]
    assert (x["state"], x["after"], x["parked_by"]) == ("parked", ["B2", "B3"], "main")


def test_park_without_after_drops_the_link():
    d = data(b("B1", ["a.py"], "parked", reason="r", after=["B2"]), b("B2", ["b.py"], "running"))
    assert bs.park(d, "B1", "hold for Max") == "B1 parked: hold for Max; no longer waits for B2"
    assert "after" not in d["batches"][0] and d["batches"][0]["state"] == "parked"


@pytest.mark.parametrize("bid,reason,after,text", [
    ("B1", None, ["B1"], "B1 cannot wait for itself"),
    ("B1", None, ["B9"], "unknown batch B9"),
    ("B1", None, ["B4"], "B4 is already shipped"),
    ("B1", None, ["B2"], "B2 already waits for B1"),
    ("B1", None, ["B5"], "B5 already waits for B1"),
    ("B1", None, None, "reason: 1 to 200 characters, no control characters"),
    ("B1", "a\x07b", ["B3"], "reason: 1 to 200 characters, no control characters"),
    ("B3", "r", ["B1"], "B3 is running; only a planned batch can be parked"),
    ("B6", "r", None, "B6 is parked; only a planned batch can be parked"),
])
def test_refusals(bid, reason, after, text):
    d = data(b("B1", ["a.py"]), b("B2", ["b.py"], "parked", reason="r", after=["B1"]), b("B3", ["c.py"], "running"),
             b("B4", ["d.py"], "shipped"), b("B5", ["e.py"], depends=["B2"]), b("B6", ["f.py"], "parked", reason="old"))
    before = repr(d)
    with pytest.raises((ValueError, KeyError)) as e:
        bs.park(d, bid, reason, after)
    assert e.value.args[0] == text and repr(d) == before


def test_startable_resumes_after_ship():
    d = data(b("B1", ["a.py"], "parked", reason="r", after=["B2"]), b("B2", ["b.py"], "running"), b("B3", ["c.py"]))
    assert bs.startable(d, 3) == ["B3"] and not bs.resumable(d, d["batches"][0])
    d["batches"][1]["state"] = "shipped"
    assert bs.resumable(d, d["batches"][0]) and bs.startable(d, 3) == ["B1", "B3"] and bs.startable(d, 1) == ["B1"]
    assert not bs.resumable(d, b("B7", ["x.py"], "parked", reason="r")) and not bs.resumable(d, d["batches"][2])


def test_status_rows_name_the_link():
    d = data(b("B1", ["a.py"], "parked", reason="still waiting", after=["B2"]), b("B2", ["b.py"], "running"))
    row = lambda: next(x for x in bs.status_lines(d) if x.startswith("B1 |"))
    assert row().endswith("| after B2; still waiting")
    d["batches"][1]["state"] = "shipped"
    assert row().endswith("| resumes next start; still waiting")


def test_skip_takes_a_dropped_batch_out_of_after():
    d = data(b("B1", ["a.py"], "parked", reason="r", after=["B2"]), b("B3", ["c.py"], "parked", reason="r", after=["B2", "B1"]), b("B2", ["b.py"]))
    bs.skip_issue(d, 2)
    assert "after" not in d["batches"][0] and d["batches"][1]["after"] == ["B1"]
    assert "after" in backlog_undo.CLEARED


def test_cli_park_after(bk, capsys):
    bs.update(bs.path(bk.root), lambda d: d.update(batches=[b("B1", ["a.py"], "parked", reason="still waiting"), b("B2", ["b.py"], "running")]))
    assert cli(capsys, "park", "B1", "--after", "B2") == (0, "B1 parked: still waiting; sl backlog run resumes it once B2 shipped\n")
    assert cli(capsys, "park", "B1", "--after", "B9") == (2, "refused: unknown batch B9\n")
    assert cli(capsys, "park", "B2", "--reason", "x") == (2, "refused: B2 is running; only a planned batch can be parked\n")


def test_start_with_room_wait_leaves_the_cap_to_backlog_run(bk, monkeypatch):
    seen = []
    monkeypatch.setitem(sys.modules, "superlite.backlog.run", types.SimpleNamespace(main=lambda argv: seen.append(argv) or 0))
    assert bl.main(["start", "B1", "--room-wait", "600"]) == 0 and bl.main(["start", "B1", "--room-wait=600"]) == 0
    assert seen == [["start", "B1", "--room-wait", "600"], ["start", "B1", "--room-wait=600"]]
