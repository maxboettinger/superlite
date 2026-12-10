"""#1389: follow-ups naming a later batch's file reach that batch."""
import sys
from backlog_fixtures import batch as b
from helpers import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402
import backlog_run as br  # noqa: E402
import backlog_state as bs  # noqa: E402
from helpers.backlog import backlog_run_bk as bk, get, put, run, running  # noqa: E402,F401  (bk is a fixture)

TWO = [{"id": "B1", "state": "shipped", "files": ["a.py"]}, {"id": "B2", "state": "planned", "files": ["scripts/c.py"]}]


def route(text, batches=TWO):
    return br.route_followups(batches, "B1", [text])


def test_route_examples():
    for t in ("fix scripts/c.py: x", "fix c.py later", "see scripts/c.py."):
        assert route(t) == [("B2", "planned", "scripts/c.py", t)], t
    for t in ("fix abc.py", "fix scripts/c.py.bak", "fix xscripts/c.py"):
        assert route(t) == [], t


def test_route_ambiguous_basename():
    bs_ = [TWO[0], {"id": "B2", "state": "planned", "files": ["a/c.py"]}, {"id": "B3", "state": "planned", "files": ["b/c.py"]}]
    assert route("fix c.py", bs_) == []
    assert route("fix a/c.py", bs_) == [("B2", "planned", "a/c.py", "fix a/c.py")]


def test_route_skips_shipped_and_self():
    bs_ = [{"id": "B1", "state": "running", "files": ["a.py"]}, {"id": "B2", "state": "planned", "files": ["x.py"]},
           {"id": "B3", "state": "parked", "files": ["y.py"]}, {"id": "B4", "state": "shipped", "files": ["scripts/c.py"]}]
    assert route("fix scripts/c.py and a.py", bs_) == []
    assert route("fix y.py and x.py", bs_) == [("B2", "planned", "x.py", "fix y.py and x.py"), ("B3", "parked", "y.py", "fix y.py and x.py")]


def merged(bk, state):
    running(bk, merged=True, followups=["fix c.py"])
    bs.update(bs.path(bk.root), lambda d: d["batches"].append(b("B2", ["c.py"], state)))
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}


def test_shipped_routes_to_planned_batch(bk, capsys):
    merged(bk, "planned")
    lines = run(capsys, "wait")[1].splitlines()
    i = lines.index("B1 follow-up: fix c.py")
    assert lines[i + 1] == "B1 follow-up routed: B2 (planned) holds c.py; its lead brief carries it"
    assert get(bk, "B2")["routed_followups"] == ["B1: fix c.py"]
    rec = get(bk, "B1")
    br._shipped(bs.path(bk.root), bk.sd, bk.root, rec, None)
    assert get(bk, "B2")["routed_followups"] == ["B1: fix c.py"]


def test_shipped_reports_routable_running_batch(bk, capsys):
    merged(bk, "running")
    out = run(capsys, "wait")[1].splitlines()
    assert "B1 follow-up routable: B2 (running) holds c.py; sl backlog tell B2 --text T gives it to its lead" in out
    assert "routed_followups" not in get(bk, "B2")


def test_lead_brief_lists_routed_followups():
    batch = {"id": "B2", "topic": "t", "issues": [7], "files": ["c.py"], "routed_followups": ["B1: fix c.py", "B3: y\nz"]}
    ctx = {"sl": "sl", "repo": "o/r", "backlog_md": "backlog.md"}
    lines = bb.lead_brief(batch, ctx).splitlines()
    i = lines.index(bb.ROOT_DOC_RULE)
    assert lines[i - 1] == bb.ROUTED_LINE + "B1: fix c.py; B3: y z."
    assert bb.ROUTED_LINE not in bb.lead_brief({**batch, "routed_followups": []}, ctx)


def test_lead_brief_keeps_long_routed_followup_whole():
    text = "B1: " + "x" * 280 + " fix c.py now"
    batch = {"id": "B2", "topic": "t", "issues": [7], "files": ["c.py"], "routed_followups": [text]}
    lines = bb.lead_brief(batch, {"sl": "sl", "repo": "o/r", "backlog_md": "backlog.md"}).splitlines()
    assert bb.ROUTED_LINE + text + "." in lines


def test_route_basename_counts_shipping_batch_files():
    bs_ = [{"id": "B1", "state": "shipped", "files": ["a/c.py"]}, {"id": "B2", "state": "planned", "files": ["b/c.py"]}]
    assert route("fix c.py", bs_) == []


def test_shipped_routable_needs_decision_names_answer(bk, capsys):
    merged(bk, "needs_decision")
    out = run(capsys, "wait")[1].splitlines()
    assert "B1 follow-up routable: B2 (needs_decision) holds c.py; sl backlog tell B2 --text T works after sl backlog answer B2 --file F" in out
