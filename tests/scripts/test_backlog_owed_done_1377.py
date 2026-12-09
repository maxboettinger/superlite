"""sl backlog owed --done: main marks a left-undone step done (#1377)."""

from test_backlog_cli import bk, cli, load  # noqa: F401
from test_backlog_owed_1389 import data, shipped, seed, main_session  # noqa: F401
import backlog_state as bs

HEAD = "owed: {} open, {} filed, {} done (sl backlog owed --filed ID=KEY marks one filed, --done ID marks a left-undone or unverified step done)\n"


def one(bk, **kw):
    seed(bk, data(shipped("B1", undone=["a", "b"], followups=["x"], **kw), round=["B1"]))


def test_done_marks_step(bk, capsys):
    one(bk)
    rc, out = cli(capsys, "owed", "--done", "b1.D2")
    assert rc == 0 and "done: B1.d2: b" in out
    b = bs.batch(load(bk), "B1")
    assert b["undone_done"] == ["b"] and b["undone"] == ["a", "b"]


def test_done_twice_no_duplicate(bk, capsys):
    one(bk)
    cli(capsys, "owed", "--done", "B1.d2")
    cli(capsys, "owed", "--done", "B1.d2")
    assert bs.batch(load(bk), "B1")["undone_done"] == ["b"]


def test_done_refuses_other_kinds(bk, capsys):
    one(bk)
    before = bs.path(bk.root).read_bytes()
    rc, out = cli(capsys, "owed", "--done", "B1.f1")
    assert rc == 2 and "--done takes a left-undone or unverified id such as B1.d1 or B1.u1" in out
    assert bs.path(bk.root).read_bytes() == before


def test_done_unknown_id(bk, capsys):
    one(bk)
    rc, out = cli(capsys, "owed", "--done", "B9.d1")
    assert rc == 2 and "unknown item B9.d1; sl backlog owed lists the ids" in out


def test_done_refused_in_worker(bk, capsys, monkeypatch):
    one(bk)
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W3")
    rc, out = cli(capsys, "owed", "--done", "B1.d1")
    assert rc == 2 and "refused: sl backlog owed --done runs only in the main session" in out


def test_owed_lists_done_apart(bk, capsys):
    seed(bk, data(shipped("B1", undone=["a", "b"], undone_done=["a"]), round=["B1"]))
    rc, out = cli(capsys, "owed")
    assert out.splitlines() == [HEAD.format(1, 0, 1).rstrip("\n"), "B1.d2 left undone: b",
                                "done:", "B1.d1 left undone: a"]


def test_filed_and_done_in_one_call(bk, capsys):
    one(bk)
    rc, out = cli(capsys, "owed", "--filed", "B1.f1=#12", "--done", "B1.d1")
    b = bs.batch(load(bk), "B1")
    assert rc == 0 and b["filed"] == {"f1": "#12"} and b["undone_done"] == ["a"]
