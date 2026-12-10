"""sl backlog run: hold for a slot, one run config line, after links, drain (#1365)."""
import json, sys
from backlog_fixtures import Q, batch as b
from helpers.backlog import backlog_run_bk as bk, put, get, run, running  # noqa: F401
from test_backlog_run_loop_673 import clock  # noqa: F401
from helpers import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_run as br  # noqa: E402
import backlog_state as bs  # noqa: E402

HOLD = "waiting for room: cap 1; start retried every 5 s until --timeout; B2 B3 wait; needs_decision: B1 (sl backlog decide --print --batch B1)"


def test_run_holds_for_a_slot_next_to_a_needs_decision_batch(bk, capsys, clock):
    put(bk, b("B1", ["a.py"], "needs_decision"), b("B2", ["b.py"]), b("B3", ["c.py"]))
    rc, out = run(capsys, "run", "--cap", "1", "--timeout", "25", "--poll", "10", "--retry", "5")
    assert rc == 0 and out.splitlines() == [HOLD, "TIMEOUT"] and clock == [10, 10, 10]


def test_run_starts_a_waiting_batch_once_the_cap_grows(bk, capsys, clock, monkeypatch):
    import backlog_cap
    caps = iter([(1, "cap: 1 (room 0 cores)")] * 2)
    monkeypatch.setattr(backlog_cap, "start_cap", lambda *a, **k: next(caps, (2, "cap: 2 (room 4 cores)")))
    put(bk, b("B1", ["a.py"], "needs_decision"), b("B2", ["b.py"]), b("B3", ["c.py"]))
    rc, out = run(capsys, "run", "--timeout", "35", "--poll", "10", "--retry", "5")
    lines = out.splitlines()
    assert lines[:3] == ["cap: 1 (room 0 cores)", HOLD, "cap: 2 (room 4 cores)"] and lines[3].startswith("B2 running lead=")
    assert get(bk, "B3")["state"] == "planned" and lines[-1] == "TIMEOUT"


def test_planned_lines(bk):
    put(bk, b("B1", ["a.py"], "needs_decision"), b("B2", ["b.py"], depends=["B1"]), b("B3", ["c.py"], decisions=[Q]),
        b("B4", ["a.py"]), b("B5", ["e.py"]), b("B6", ["f.py"], "parked", reason="r"))
    assert br.planned_lines(bs.path(bk.root)) == [
        "B2 is planned: waits for B1", "B3 is planned: open decisions (sl backlog decide --print)",
        "B4 is planned: shares files with needs_decision B1", "B5 is planned; sl backlog start B5 or sl backlog run starts it"]


def test_slot_waits(bk):
    put(bk, b("B1", ["a.py"], "running"), b("B2", ["b.py"]), b("B3", ["b.py"]), b("B4", ["d.py"]))
    d = bs.load(bs.path(bk.root))
    assert br.slot_waits(d, 1) == ["B2", "B4"] and br.slot_waits(d, 0) == ["B2", "B4"] and br.slot_waits(d, 2) == []


def test_run_end_names_the_planned_batches(bk, capsys, clock, monkeypatch):
    import trees
    monkeypatch.setattr(trees, "disk_gate", lambda root: ("refuse", "disk: 12 GB free on /r, below the 20 GB floor"))
    put(bk, b("B2", ["b.py"]), b("B3", ["c.py"], depends=["B2"]))
    rc, out = run(capsys, "run", "--cap", "2", "--timeout", "15", "--poll", "10")
    assert rc == 0 and out.splitlines()[-3:] == ["no running batch", "B2 is planned; sl backlog start B2 or sl backlog run starts it", "B3 is planned: waits for B2"]


def test_run_config_line_once_per_run(bk, capsys, clock, monkeypatch):
    picks, real = [], br._pick
    monkeypatch.setattr(br, "_pick", lambda *a: picks.append(1) or real(*a))
    put(bk, b("B2", ["b.py"]))
    assert br.main(["run", "--cap", "0", "--timeout", "25", "--poll", "10", "--retry", "5"]) == 0
    assert len(picks) >= 3 and capsys.readouterr().err.count("run config: ") == 1


def test_run_config_line_again_when_it_changes(bk, capsys, clock, monkeypatch):
    real, ids = br.run_config.resolve, iter(["a", "a", "b", "b"])
    monkeypatch.setattr(br.run_config, "resolve", lambda *a, **k: {**real(*a, **k), "id": next(ids, "b")})
    put(bk, b("B2", ["b.py"]))
    assert br.main(["run", "--cap", "0", "--timeout", "25", "--poll", "10", "--retry", "5"]) == 0
    err = [x for x in capsys.readouterr().err.splitlines() if x.startswith("run config: ")]
    assert [x.split()[2] for x in err] == ["a", "b"]


def test_run_resumes_a_parked_batch_once_its_after_batch_shipped(bk, capsys, clock):
    running(bk, merged=True, pr=201, version="1.5.8"); bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    put(bk, get(bk, "B1"), b("B2", ["b.py"], "parked", reason="BLOCKED: still waiting", after=["B1"]))
    rc, out = run(capsys, "run", "--cap", "1", "--timeout", "0", "--poll", "0")
    lines = out.splitlines()
    assert rc == 0 and lines[0].startswith("B1 shipped") and lines[1].startswith("B2 running lead=")
    assert get(bk, "B2")["state"] == "running" and "after" not in get(bk, "B2")


def test_run_notices_a_batch_main_shipped(bk, capsys, clock, monkeypatch):
    running(bk); bk.stops.clear(); bk.states["sl-m-W1"] = "working"; bk.n[0] = 1
    put(bk, get(bk, "B1"), b("B2", ["b.py"], "parked", reason="r", after=["B3"]), b("B3", ["c.py"], "parked", reason="merge denied"))
    real = br.time.sleep
    def sleep(s):
        real(s); bs.update(bs.path(bk.root), lambda d: bs.batch(d, "B3").update(state="shipped"))
    monkeypatch.setattr(br.time, "sleep", sleep)
    rc, out = run(capsys, "run", "--cap", "2", "--timeout", "15", "--poll", "10", "--retry", "300")
    assert any(x.startswith("B2 running lead=W2") for x in out.splitlines()) and out.splitlines()[-1] == "TIMEOUT"


def test_parked_lines_with_a_link(bk):
    put(bk, b("B1", ["a.py"], "running"), b("B2", ["b.py"], "parked", reason="still waiting", after=["B1"]))
    p = bs.path(bk.root)
    assert br.parked_lines(p) == ["B2 is parked: still waiting; sl backlog run resumes it once B1 shipped, sl backlog start B2 now"]
    bs.update(p, lambda d: bs.batch(d, "B1").update(state="shipped"))
    assert br.parked_lines(p) == ["B2 is parked: still waiting; B1 shipped: sl backlog run or sl backlog start B2 resumes it"]


def two_running(bk):
    running(bk)
    wt = bk.root / ".claude" / "worktrees" / "superlite-b2-t"; (wt / ".superlite").mkdir(parents=True, exist_ok=True)
    put(bk, get(bk, "B1"), b("B2", ["b.py"], "running", lead="W2", agent="sl-m-W2", worktree=str(wt), since=1000), b("B3", ["c.py"]))
    bk.states["sl-m-W2"] = "working"
    return wt


def on_sleep(bk, monkeypatch, fn):
    real = br.time.sleep
    def sleep(s):
        real(s); fn()
    monkeypatch.setattr(br.time, "sleep", sleep)


def no_start(monkeypatch):
    def boom(a):
        raise AssertionError("drain started a batch")
    monkeypatch.setattr(br, "cmd_start", boom)


def test_drain_starts_nothing_and_ends_after_the_last_lead(bk, capsys, clock, monkeypatch):
    two_running(bk); no_start(monkeypatch)
    def ship(bid, lead):
        bs.update(bs.path(bk.root), lambda d: bs.batch(d, bid).update(merged=True, pr=200 + int(bid[1:]), version="1.5.8"))
        bk.stops[lead] = {"t": 9000, "last": "Status: DONE"}
    ship("B1", "W1")
    on_sleep(bk, monkeypatch, lambda: ship("B2", "W2"))
    rc, out = run(capsys, "run", "--drain", "--timeout", "60", "--poll", "10")
    lines = out.splitlines()
    assert rc == 0 and lines[0].startswith("B1 shipped") and lines[1].startswith("B2 shipped")
    assert lines[2:] == ["drained: no lead runs", "B3 is planned; sl backlog start B3 or sl backlog run starts it"]


def test_drain_goes_on_after_a_park_and_returns_on_a_question(bk, capsys, clock, monkeypatch):
    wt = two_running(bk); no_start(monkeypatch); bk.stops.clear(); del bk.states["sl-m-W1"]
    q = wt / ".superlite" / "question.json"
    def ask():
        q.write_text(json.dumps(Q)); bk.stops["W2"] = {"t": 9000, "last": "Status: NEEDS_DECISION"}
    on_sleep(bk, monkeypatch, ask)
    rc, out = run(capsys, "run", "--drain", "--timeout", "60", "--poll", "10")
    assert rc == 0 and out.splitlines() == ["B1 parked: lead pane gone", f"B2 needs_decision question={q}"]
