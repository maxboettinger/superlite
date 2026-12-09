"""sl backlog owed: the round's unverified items, left-undone steps and follow-ups, with filed marks (#1389)."""
import pytest

from backlog_fixtures import APPROVED, batch
from test_backlog_cli import bk, cli, load  # noqa: F401
import backlog as bl
import backlog_state as bs

HEAD = "owed: {} open, {} filed, {} done (sl backlog owed --filed ID=KEY marks one filed, --done ID marks a left-undone or unverified step done)\n"
U1 = "B1.u1 unverified: check b (#3)\n"
F1 = "B1.f1 follow-up: fix a"
D1 = "B2.d1 left undone: main runs this: x\n"


@pytest.fixture(autouse=True)
def main_session(monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE", raising=False)


def data(*batches, **kw):
    return {**bs.default(), "repo": "o/r", "batches": list(batches), "approved_ship": APPROVED, **kw}


def shipped(bid, **kw):
    return batch(bid, [f"{bid}.py"], "shipped", **kw)


def seed(bk, d):
    bs.update(bs.path(bk.root), lambda cur: cur.update(d))


def two(bk):
    seed(bk, data(shipped("B1", followups=["fix a"], unverified=["check b (#3)"]),
                  shipped("B2", undone=["main runs this: x"]), round=["B1", "B2"]))


def test_owed_items_orders_kinds():
    d = {"round": ["B1"], "batches": [{"id": "B1", "state": "shipped", "followups": ["fix a"],
                                       "unverified": ["check b (#3)"], "filed": {"f1": "#9"}}]}
    assert bl.owed_items(d) == [
        {"id": "B1.u1", "batch": "B1", "kind": "unverified", "text": "check b (#3)", "filed": None, "done": False},
        {"id": "B1.f1", "batch": "B1", "kind": "follow-up", "text": "fix a", "filed": "#9", "done": False}]


def test_owed_lists_two_batches(bk, capsys):
    two(bk)
    assert cli(capsys, "owed") == (0, HEAD.format(3, 0, 0) + U1 + F1 + "\n" + D1)


def test_owed_filed_moves_line(bk, capsys):
    two(bk)
    assert cli(capsys, "owed", "--filed", "B1.f1=#1450") == (
        0, "filed: B1.f1 -> #1450\n" + HEAD.format(2, 1, 0) + U1 + D1 + "filed:\n" + F1 + " -> #1450\n")
    assert bs.batch(load(bk), "B1")["filed"] == {"f1": "#1450"}
    assert cli(capsys, "owed", "--filed", "b2.D1=pix-7", "--filed", "B1.u1=12")[0] == 0
    assert bs.batch(load(bk), "B2")["filed"] == {"d1": "PIX-7"}
    assert bs.batch(load(bk), "B1")["filed"] == {"f1": "#1450", "u1": "#12"}


def test_owed_nothing(bk, capsys):
    seed(bk, data(shipped("B1"), round=["B1"]))
    assert cli(capsys, "owed") == (0, "owed: nothing in this round\n")


def test_owed_skips_earlier_rounds(bk, capsys):
    seed(bk, data(shipped("B0", followups=["old"]), shipped("B1", followups=["fix a"]), round=["B1"]))
    assert cli(capsys, "owed") == (0, HEAD.format(1, 0, 0) + F1 + "\n")


@pytest.mark.parametrize("mark,line", [
    ("B1.f9=#1", "unknown item B1.f9; sl backlog owed lists the ids"),
    ("B1.x1=#1", "unknown item B1.x1; sl backlog owed lists the ids"),
    ("B1.f1=bad key", "not an issue key: bad key"),
    ("B1.f1", "--filed takes ID=KEY, such as B1.f1=#1450"),
])
def test_owed_filed_refusals(bk, capsys, mark, line):
    two(bk)
    before = bs.path(bk.root).read_bytes()
    assert cli(capsys, "owed", "--filed", "B1.u1=#2", "--filed", mark) == (2, f"refused: {line}\n")
    assert bs.path(bk.root).read_bytes() == before


def test_owed_filed_main_only(bk, capsys, monkeypatch):
    two(bk)
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W3")
    assert cli(capsys, "owed", "--filed", "B1.f1=#1") == (2, "refused: sl backlog owed --filed runs only in the main session\n")
    assert cli(capsys, "owed")[0] == 0
