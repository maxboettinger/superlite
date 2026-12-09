# tests/scripts/test_fleet_restore_drift_1587.py: restore relaunches a pane Herdr resumed without its launch argv (#1587)
import pytest

from test_fleet_restore_577 import fr, idle_agent, w, worker  # noqa: F401

SUFFIX = "(Herdr resumed it without its launch argv: missing --agent, --model)"


def working(pane="p7", session="s3", status="working"):
    return idle_agent(pane=pane, session=session, status=status, name="sl-a-w1")


@pytest.fixture
def drift(monkeypatch):
    seen = []
    box = {"v": []}
    monkeypatch.setattr(fr, "_drift", lambda pane, argv: (seen.append((pane, list(argv))), box["v"])[1])
    return seen, box


def test_drift_relaunches_working(w, drift):
    seen, box = drift
    box["v"] = ["--agent", "--model"]
    w.fake.panes.add("p7")
    w.save({"W3": worker(name="sl-a-w1", session="s3", pane_id="p7")})
    w.fake.agents = [working()]
    lines, blocked = w.run()
    assert not blocked and lines[0] == f"W3 restored pane=w6:p2 session=s3 busy {SUFFIX}, continued"
    assert ("close_pane", "p7") in w.fake.calls
    argv = next(c for c in w.fake.calls if c[0] == "start_agent")[3]
    assert argv == ["--agent", "superlite:implementer", "--model", "sonnet", "--resume", "s3"]


def test_drift_idle_suffix(w, drift):
    seen, box = drift
    box["v"] = ["--agent", "--model"]
    w.fake.panes.add("p7")
    w.save({"W3": worker(name="sl-a-w1", state="ready", task=None, session="s3", pane_id="p7")})
    w.fake.agents = [working(status="idle")]
    lines, _ = w.run()
    assert lines[0] == f"W3 restored pane=w6:p2 session=s3 ready {SUFFIX}"


@pytest.mark.parametrize("v", [[], None])
def test_working_without_drift_skipped(w, drift, v):
    seen, box = drift
    box["v"] = v
    w.save({"W3": worker(name="sl-a-w1", session="s3", pane_id="p7")})
    w.fake.agents = [working()]
    lines, _ = w.run()
    assert lines[0] == "W3 skipped (its agent is working in pane p7)"


def test_dead_working_record_back(w, drift):
    w.save({"W3": worker(name="sl-a-w1", state="stopped", dead=True, was="busy", task=None, last_task="T5", session="s3", pane_id="w6:p1")})
    w.fake.agents = [working()]
    lines, _ = w.run()
    assert lines[0] == "W3 skipped (its agent is working in pane p7; record back to busy)"
    rec = w.data()["workers"]["W3"]
    assert (rec["state"], rec["task"], rec["pane_id"]) == ("busy", "T5", "p7") and "dead" not in rec and "was" not in rec
    assert "W3" in (w.sd / "pool.json").read_text() and not any(c[0] == "start_agent" for c in w.fake.calls)


def test_no_pane_no_drift_call(w, drift):
    seen, box = drift
    a = working()
    del a["pane_id"]
    w.save({"W3": worker(name="sl-a-w1", session="s3")})
    w.fake.agents = [a]
    w.run()
    w.save({"W3": worker(name="sl-a-w1", session="s3", launch={"argv": [], "env": {}, "cwd": "/p"})})
    w.fake.agents = [working()]
    w.run()
    assert seen == []


def test_record_back_pool_busy(w, drift):
    w.save({"W3": worker(name="sl-a-w1", state="stopped", dead=True, was="busy", task=None, last_task="T5", session="s3", pane_id="w6:p1")})
    w.fake.agents = [working()]
    w.run()
    import json
    ag = next(a for a in json.loads((w.sd / "pool.json").read_text())["agents"] if a["id"] == "W3")
    assert ag["busy"] is True and ag["current"] == "T5"
