"""sl backlog owed --drop ID --reason R closes an item without an issue; --filed takes several ID=KEY pairs (#1411)."""
import pytest

from backlog_fixtures import APPROVED, batch
from test_backlog_cli import bk, cli, load  # noqa: F401
import backlog as bl
import backlog_state as bs
import backlog_undo

HINT = " (sl backlog owed --filed ID=KEY marks one filed, --done ID marks a left-undone or unverified step done)\n"


@pytest.fixture(autouse=True)
def main_session(monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE", raising=False)


def seed(bk, *batches):
    d = {**bs.default(), "repo": "o/r", "batches": list(batches), "approved_ship": APPROVED, "round": [b["id"] for b in batches]}
    bs.update(bs.path(bk.root), lambda cur: cur.update(d))


def two(bk):
    seed(bk, batch("B1", ["B1.py"], "shipped", followups=["fix a", "other repository pix: add b"], unverified=["check c (#3)"]),
         batch("B2", ["B2.py"], "shipped", undone=["main runs this: x", "main runs this: y"]))


def test_drop_marks_items_with_reason(bk, capsys):
    two(bk)
    rc, out = cli(capsys, "owed", "--drop", "B1.f2", "b2.D1", "--reason", "  the user   takes it ")
    assert rc == 0
    assert out == ("dropped: B1.f2: the user takes it\ndropped: B2.d1: the user takes it\n"
                   "owed: 3 open, 0 filed, 0 done, 2 dropped" + HINT
                   + "B1.u1 unverified: check c (#3)\nB1.f1 follow-up: fix a\nB2.d2 left undone: main runs this: y\n"
                   "dropped:\nB1.f2 follow-up: other repository pix: add b -> dropped: the user takes it\n"
                   "B2.d1 left undone: main runs this: x -> dropped: the user takes it\n")
    assert bs.batch(load(bk), "B1")["dropped"] == {"f2": "the user takes it"}
    assert bs.batch(load(bk), "B2")["dropped"] == {"d1": "the user takes it"}


def test_owed_header_keeps_its_shape_without_drops(bk, capsys):
    two(bk)
    assert cli(capsys, "owed")[1].splitlines()[0] == "owed: 5 open, 0 filed, 0 done" + HINT.rstrip("\n")


@pytest.mark.parametrize("argv,line", [
    (["--drop", "B1.f1"], "--drop needs --reason TEXT"),
    (["--drop", "B1.f1", "--reason", "   "], "--drop needs --reason TEXT"),
    (["--reason", "x"], "--reason goes with --drop"),
    (["--drop", "B1.f1", "--reason", "x" * 301], "--reason takes 1 to 300 characters"),
    (["--drop", "B1.f9", "--reason", "x"], "unknown item B1.f9; sl backlog owed lists the ids"),
])
def test_drop_refusals_write_nothing(bk, capsys, argv, line):
    two(bk)
    before = bs.path(bk.root).read_bytes()
    assert cli(capsys, "owed", *argv) == (2, f"refused: {line}\n")
    assert bs.path(bk.root).read_bytes() == before


def test_mixed_marks_are_one_write(bk, capsys):
    two(bk)
    before = bs.path(bk.root).read_bytes()
    assert cli(capsys, "owed", "--filed", "B1.f1=#10", "--drop", "B1.f9", "--reason", "x")[0] == 2
    assert bs.path(bk.root).read_bytes() == before


def test_drop_in_fleet_worker_refused(bk, capsys, monkeypatch):
    two(bk)
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "1")
    assert cli(capsys, "owed", "--drop", "B1.f1", "--reason", "x") == (
        2, "refused: sl backlog owed --drop runs only in the main session\n")


def test_filed_takes_several_pairs(bk, capsys):
    two(bk)
    rc, out = cli(capsys, "owed", "--filed", "B1.f1=#10", "B1.u1=11", "--filed", "b2.d1=PIX-3")
    assert rc == 0
    assert out.startswith("filed: B1.f1 -> #10\nfiled: B1.u1 -> #11\nfiled: B2.d1 -> PIX-3\n"
                          "owed: 2 open, 3 filed, 0 done" + HINT)
    assert bs.batch(load(bk), "B1")["filed"] == {"f1": "#10", "u1": "#11"}


def test_filed_wins_over_dropped_in_the_listing(bk, capsys):
    two(bk)
    assert cli(capsys, "owed", "--drop", "B1.f1", "--reason", "dup")[0] == 0
    rc, out = cli(capsys, "owed", "--filed", "B1.f1=#4")
    assert rc == 0 and "dropped:" not in out and "B1.f1 follow-up: fix a -> #4\n" in out


def test_owed_items_names_dropped_only_when_dropped():
    d = {"round": ["B1"], "batches": [{"id": "B1", "state": "shipped", "followups": ["fix a", "fix b"], "dropped": {"f2": "dup"}}]}
    assert bl.owed_items(d) == [
        {"id": "B1.f1", "batch": "B1", "kind": "follow-up", "text": "fix a", "filed": None, "done": False},
        {"id": "B1.f2", "batch": "B1", "kind": "follow-up", "text": "fix b", "filed": None, "done": False, "dropped": "dup"}]


def test_dropped_undone_step_leaves_the_undone_count():
    b = {"id": "B2", "undone": ["x", "y", "z"], "undone_done": ["z"], "dropped": {"d1": "r"}}
    assert bs._undone_ids(b) == ["B2.d2"]


def test_reset_clears_dropped():
    assert "dropped" in backlog_undo.CLEARED


def test_followups_is_a_subcommand(capsys):
    with pytest.raises(SystemExit):
        bl.main(["followups", "--help"])
    out = capsys.readouterr().out
    assert "--file" in out and "--allow TEXT" in out
