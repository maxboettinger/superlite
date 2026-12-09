"""sl backlog owed --done takes unverified ids (#1615)."""

from test_backlog_cli import bk, cli, load  # noqa: F401
from test_backlog_owed_1389 import data, shipped, seed, main_session  # noqa: F401
import backlog_state as bs
import backlog_undo

HEAD = "owed: {} open, {} filed, {} done (sl backlog owed --filed ID=KEY marks one filed, --done ID marks a left-undone or unverified step done)"


def one(bk):
    seed(bk, data(shipped("B1", unverified=["check a (#3)", "check b (#4)"], undone=["x"]), round=["B1"]))


def test_done_marks_unverified_step(bk, capsys):
    one(bk)
    rc, out = cli(capsys, "owed", "--done", "b1.U2")
    assert rc == 0 and "done: B1.u2: check b (#4)" in out
    b = bs.batch(load(bk), "B1")
    assert b["unverified_done"] == ["check b (#4)"] and b["unverified"] == ["check a (#3)", "check b (#4)"]
    assert "undone_done" not in b


def test_done_unverified_twice_no_duplicate(bk, capsys):
    one(bk)
    cli(capsys, "owed", "--done", "B1.u2")
    cli(capsys, "owed", "--done", "B1.u2")
    assert bs.batch(load(bk), "B1")["unverified_done"] == ["check b (#4)"]


def test_owed_lists_verified_under_done(bk, capsys):
    one(bk)
    cli(capsys, "owed", "--done", "B1.u1")
    rc, out = cli(capsys, "owed")
    assert out.splitlines() == [HEAD.format(2, 0, 1), "B1.u2 unverified: check b (#4)", "B1.d1 left undone: x",
                                "done:", "B1.u1 unverified: check a (#3)"]


def test_done_mixes_kinds_in_one_call(bk, capsys):
    one(bk)
    rc, out = cli(capsys, "owed", "--done", "B1.u1", "--done", "B1.d1")
    b = bs.batch(load(bk), "B1")
    assert rc == 0 and b["unverified_done"] == ["check a (#3)"] and b["undone_done"] == ["x"]


def test_status_unverified_count_skips_marked(bk):
    b = shipped("B1", unverified=["a", "b", "c"], unverified_done=["a"], filed={"u2": "#5"})
    row = next(l for l in bs.status_lines(data(b, round=["B1"])) if l.lstrip().startswith("B1"))
    assert " unverified=1" in row and " unverified=3" not in row
    assert bs._unverified_ids({"id": "B1", "unverified": ["a", "b", "c"], "unverified_done": ["a"], "filed": {"u2": "#5"}}) == ["B1.u3"]
    assert bs._unverified_ids({"id": "B2", "unverified": ["a"], "dropped": {"u1": "gone"}}) == []


def test_status_unverified_count_skips_dropped_and_omits_zero(bk):
    b1 = shipped("B1", unverified=["a", "b"], unverified_done=["a"], dropped={"u2": "gone"})
    b2 = shipped("B2", unverified=["a", "b"], dropped={"u1": "gone"})
    rows = bs.status_lines(data(b1, b2, round=["B1", "B2"]))
    r1 = next(l for l in rows if l.lstrip().startswith("B1"))
    r2 = next(l for l in rows if l.lstrip().startswith("B2"))
    assert " unverified=" not in r1
    assert " unverified=1" in r2


def test_reset_clears_unverified_done():
    assert "unverified_done" in backlog_undo.CLEARED
