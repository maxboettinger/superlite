"""backlog status shows only markers that hold now (#1377): header counts, answered questions, undone count."""
import json
import os
import sys

import pytest
from backlog_fixtures import APPROVED, batch as b
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import backlog_state as bs  # noqa: E402
import fleet_io  # noqa: E402

WAIT = "sl backlog wait"
QUESTION = "lead W2 stopped with question.json: run sl backlog wait"
STOPPED = "lead W2 stopped: run sl backlog wait"
STILL = "lead W2 wrote question.json, still running: sl backlog wait"
UNDONE = "marks a step done"


def doc(rows, **kw):
    return {**bs.default(), "repo": "o/r", "batches": rows, "approved_ship": APPROVED, **kw}


def running(**kw):
    return b("B2", ["b.py"], "running", **{"lead": "W2", "since": 1000, **kw})


def row_next(lines):
    return next(x for x in lines if x.startswith("B2 | ")).split(" | ")[-1]


def question(wt, body, mtime_s=2.0):
    q = wt / ".superlite" / "question.json"
    q.parent.mkdir(parents=True, exist_ok=True)
    q.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
    os.utime(q, (mtime_s, mtime_s))


@pytest.fixture
def stops(monkeypatch):
    state = {"rec": None, "bg": False}
    monkeypatch.setattr(fleet_io, "latest_stop", lambda sd, wid, after_ms, stops=None: state["rec"])
    monkeypatch.setattr(fleet_io, "waiting_bg", lambda rec: state["bg"])
    return state


def lines_for(tmp_path, **kw):
    return bs.status_lines(doc([running(worktree=str(tmp_path), **kw)]), sd=tmp_path)


def test_header_needs_decision_apart():
    head = bs.status_lines(doc([b("B1", ["a.py"], "needs_decision")]))[0]
    assert head.startswith("backlog o/r: 1 batches, 0 running, 1 needs_decision, 0 shipped, ship approved (")


def test_header_parked_apart():
    rows = [b("B1", ["a.py"], "running"), b("B2", ["b.py"], "parked"), b("B3", ["c.py"], "parked"), b("B4", ["d.py"], "shipped")]
    head = bs.status_lines(doc(rows))[0]
    assert "4 batches, 1 running, 2 parked, 1 shipped," in head and "needs_decision" not in head


Q = {"questions": [{"question": "Ship?"}]}


def test_answered_question_not_shown(tmp_path, stops):
    question(tmp_path, Q)
    assert row_next(lines_for(tmp_path, answers={"Ship?": "Yes"})) == WAIT
    stops["rec"] = {"t": 3000}
    assert row_next(lines_for(tmp_path, answers={"Ship?": "Yes"})) == STOPPED


def test_question_without_stop_still_running(tmp_path, stops):
    question(tmp_path, Q)
    assert row_next(lines_for(tmp_path)) == STILL
    stops["rec"], stops["bg"] = {"t": 3000}, True
    assert row_next(lines_for(tmp_path)) == STILL


def test_question_with_stop_record(tmp_path, stops):
    question(tmp_path, Q)
    stops["rec"] = {"t": 3000}
    assert row_next(lines_for(tmp_path)) == QUESTION


def test_partly_answered_is_unanswered(tmp_path, stops):
    question(tmp_path, {"questions": [{"question": "A?"}, {"question": "B?"}]})
    stops["rec"] = {"t": 3000}
    assert row_next(lines_for(tmp_path, answers={"A?": "x"})) == QUESTION


@pytest.mark.parametrize("body", ["not json", "{}"])
def test_unreadable_question_is_unanswered(tmp_path, stops, body):
    question(tmp_path, body)
    stops["rec"] = {"t": 3000}
    assert row_next(lines_for(tmp_path)) == QUESTION


def shipped(bid, undone, **kw):
    return b(bid, ["s.py"], "shipped", version="1.5.9", undone=undone, **kw)


def test_undone_count_skips_done_and_filed():
    lines = bs.status_lines(doc([shipped("B3", ["a", "b", "c"], undone_done=["a"], filed={"d2": "#12"})]))
    assert next(x for x in lines if x.startswith("B3 | ")).endswith("| 1.5.9 undone=1")
    assert f"undone: B3.d3: sl backlog owed --done <id> {UNDONE}" in lines


def test_undone_all_done_no_marker():
    lines = bs.status_lines(doc([shipped("B3", ["a"], undone_done=["a"])]))
    assert "undone=" not in next(x for x in lines if x.startswith("B3 | "))
    assert not [x for x in lines if x.startswith("undone:")]


def test_undone_line_caps_ids():
    lines = bs.status_lines(doc([shipped("B3", list("wxyz")), shipped("B4", list("abc"))]))
    assert "undone: B3.d1 B3.d2 B3.d3 B3.d4 B4.d1 (+2 more): sl backlog owed --done <id> marks a step done" in lines


def test_undone_line_all_skips_earlier_round_ids():
    lines = bs.status_lines(doc([shipped("B3", ["a"]), shipped("B4", ["b"])], round=["B4"]), all_=True)
    assert next(x for x in lines if x.startswith("B3 | ")).endswith("| 1.5.9 undone=1")
    assert f"undone: B4.d1: sl backlog owed --done <id> {UNDONE}" in lines
    assert not [x for x in lines if x.startswith("undone:") and "B3.d1" in x]
