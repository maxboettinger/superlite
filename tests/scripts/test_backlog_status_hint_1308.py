"""backlog status names a running lead that stopped or wrote question.json (#1308)."""
import json
import os
import sys
import types

import pytest
from backlog_fixtures import APPROVED, batch as b
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import backlog  # noqa: E402
import backlog_state as bs  # noqa: E402
from superlite.backlog import base as _backlog_base  # noqa: E402
import fleet_io  # noqa: E402

WAIT = "sl backlog wait"
QUESTION = "lead W2 stopped with question.json: run sl backlog wait"
STOPPED = "lead W2 stopped: run sl backlog wait"


def data(**kw):
    row = b("B2", ["b.py"], "running", **{"lead": "W2", "since": 1000, **kw})
    return {**bs.default(), "repo": "o/r", "batches": [row], "approved_ship": APPROVED}


def row_next(lines):
    return next(x for x in lines if x.startswith("B2 | ")).split(" | ")[-1]


def question(wt, mtime_s):
    q = wt / ".superlite" / "question.json"
    q.parent.mkdir(parents=True, exist_ok=True)
    q.write_text("{}", encoding="utf-8")
    os.utime(q, (mtime_s, mtime_s))
    return q


@pytest.fixture
def stops(monkeypatch):
    """Fake fleet_io stop reads: `rec` is what latest_stop returns (or raises), `calls` lists its arguments."""
    state = {"rec": None, "bg": False, "calls": []}

    def latest(sd, wid, after_ms, stops=None):
        state["calls"].append((sd, wid, after_ms))
        if isinstance(state["rec"], Exception):
            raise state["rec"]
        return state["rec"]

    monkeypatch.setattr(fleet_io, "latest_stop", latest)
    monkeypatch.setattr(fleet_io, "waiting_bg", lambda rec: state["bg"])
    return state


def test_fresh_question_names_lead(tmp_path, stops):
    question(tmp_path, 2.0)
    assert row_next(bs.status_lines(data(worktree=str(tmp_path)))) == "lead W2 wrote question.json, still running: sl backlog wait"


def test_fresh_question_with_stop_record(tmp_path, stops):
    question(tmp_path, 2.0)
    stops["rec"] = {"t": 3000, "agent_id": "W2"}
    assert row_next(bs.status_lines(data(worktree=str(tmp_path)), sd=tmp_path)) == QUESTION


def test_stale_question_ignored(tmp_path, stops):
    question(tmp_path, 0.5)
    assert row_next(bs.status_lines(data(worktree=str(tmp_path)))) == WAIT


def test_stop_record_names_lead(tmp_path, stops):
    stops["rec"] = {"t": 3000, "agent_id": "W2"}
    assert row_next(bs.status_lines(data(worktree=str(tmp_path)), sd=tmp_path)) == STOPPED
    assert stops["calls"] == [(tmp_path, "W2", 1000)]


def test_stop_record_in_metrics_names_lead(tmp_path):
    (tmp_path / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": 3000, "agent_id": "W2"}) + "\n", encoding="utf-8")
    assert row_next(bs.status_lines(data(), sd=tmp_path)) == STOPPED
    assert row_next(bs.status_lines(data(since=4000), sd=tmp_path)) == WAIT


def test_background_stop_not_a_stop(tmp_path, stops):
    stops["rec"], stops["bg"] = {"t": 3000, "agent_id": "W2", "bg": True}, True
    assert row_next(bs.status_lines(data(), sd=tmp_path)) == WAIT
    assert len(stops["calls"]) == 1


def test_no_sd_skips_stop_check(stops):
    stops["rec"] = {"t": 3000, "agent_id": "W2"}
    assert row_next(bs.status_lines(data())) == WAIT
    assert stops["calls"] == []


@pytest.mark.parametrize("err", [OSError("gone"), ValueError("bad"), KeyError("workers"), TypeError("t")])
def test_stop_read_error_keeps_wait(tmp_path, stops, err):
    stops["rec"] = err
    assert row_next(bs.status_lines(data(), sd=tmp_path)) == WAIT
    assert len(stops["calls"]) == 1


def test_no_worktree_key(tmp_path, stops, monkeypatch):
    question(tmp_path, 2.0)  # the current folder's question.json is not this batch's
    monkeypatch.chdir(tmp_path)
    d = data()
    assert d["batches"][0].pop("worktree") is None
    assert row_next(bs.status_lines(d, sd=tmp_path)) == WAIT
    assert row_next(bs.status_lines(data(worktree=None), sd=tmp_path)) == WAIT


def test_no_lead_id(tmp_path, stops):
    question(tmp_path, 2.0)
    lines = bs.status_lines(data(worktree=str(tmp_path), lead=""), sd=tmp_path)
    assert row_next(lines) == "lead wrote question.json, still running: sl backlog wait"
    assert stops["calls"] == []


def test_no_lead_id_without_question_skips_stop_check(tmp_path, stops):
    stops["rec"] = {"t": 3000, "agent_id": ""}
    assert row_next(bs.status_lines(data(lead=""), sd=tmp_path)) == WAIT
    assert stops["calls"] == []


def test_only_running_rows_get_the_hint(tmp_path, stops):
    question(tmp_path, 2.0)
    d = data(worktree=str(tmp_path))
    d["batches"][0]["state"] = "needs_decision"
    assert row_next(bs.status_lines(d, sd=tmp_path)) == "sl backlog decide --print --batch B2"
    assert stops["calls"] == []


def repinned(state, **kw):
    """#5 shipped in B7 and, planned again as a pin (#1298), held by B8 too."""
    return {**bs.default(), "repo": "o/r",
            "batches": [b("B7", ["a.py"], "shipped", issues=[5]), b("B8", ["b.py"], state, **{"issues": [5, 6], **kw})]}


def test_skip_takes_a_repinned_issue_out_of_the_unshipped_batch_1298():
    d = repinned("planned")
    shipped = dict(d["batches"][0])
    assert bs.skip_issue(d, 5) == "skipped #5 (B8 keeps #6)"
    assert d["batches"][0] == shipped
    assert d["batches"][1]["issues"] == [6] and d["skipped"] == [5]


def test_cmd_skip_stops_the_lead_of_an_emptied_parked_batch_behind_a_shipped_one_1298(tmp_path, monkeypatch, capsys):
    stopped, released = [], []
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(_backlog_base, "_root", lambda: tmp_path)
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=lambda sd, ids: stopped.extend(ids)))
    monkeypatch.setitem(sys.modules, "superlite.gitops.ship_lock", types.SimpleNamespace(lock_path=lambda repo: repo,
                                                                        release=lambda p, bid: released.append((p, bid))))
    (tmp_path / ".superlite").mkdir()
    bs.update(bs.path(tmp_path), lambda d: d.update(repinned("parked", issues=[5], lead="W8")))
    assert backlog.main(["skip", "5"]) == 0
    assert "B8 lead W8 stopped" in capsys.readouterr().out.splitlines()
    assert stopped == ["W8"] and released == [("o/r", "B8")]
    assert [x["id"] for x in bs.load(bs.path(tmp_path))["batches"]] == ["B7"]


def test_cmd_skip_drops_a_left_out_repinned_issue_only_a_shipped_batch_holds_1298(tmp_path, monkeypatch, capsys):
    stopped = []
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(_backlog_base, "_root", lambda: tmp_path)
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=lambda sd, ids: stopped.extend(ids)))
    (tmp_path / ".superlite").mkdir()
    shipped = b("B7", ["a.py"], "shipped", issues=[5], lead="W7")
    left = {"number": 5, "title": "Five", "reason": "not planned (triage)", "pinned": True}
    bs.update(bs.path(tmp_path), lambda d: d.update(batches=[shipped], outside=[left]))
    assert backlog.main(["skip", "5"]) == 0
    assert capsys.readouterr().out.splitlines() == ["skipped #5 (left out; shipped in B7)"]
    d = bs.load(bs.path(tmp_path))
    assert d["batches"] == [shipped] and d["outside"] == [] and d["skipped"] == [5]
    assert stopped == []
