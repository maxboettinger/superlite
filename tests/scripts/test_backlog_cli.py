import json, re, sys, types
import pytest
from backlog_fixtures import Q
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog as bl  # noqa: E402
import backlog_state as bs  # noqa: E402
from superlite.backlog import base as _backlog_base  # noqa: E402

ISSUES = [{"number": n, "title": t, "author": {"login": a}, "authorAssociation": r, "body": f"body {n}"}
          for n, t, a, r in ((1, "One", "max", "OWNER"), (2, "Two", "co", "COLLABORATOR"), (3, "Three", "eve", "NONE"))]
BATCH = {"id": "B1", "topic": "first", "issues": [1, 2], "files": ["a.py"], "depends": [], "decisions": []}

@pytest.fixture
def bk(tmp_path, monkeypatch):
    root = tmp_path / "main"; (root / ".superlite").mkdir(parents=True)
    ns = types.SimpleNamespace(root=root, sd=root / ".superlite", calls=[], vis="PUBLIC", batches=[BATCH],
                               status="DONE", summary="x", gh=[])
    monkeypatch.setattr(_backlog_base, "_root", lambda: root)
    def gh(args):
        ns.gh.append(args)
        return {"nameWithOwner": "o/r", "visibility": ns.vis} if args[:2] == ["repo", "view"] else ISSUES
    monkeypatch.setattr(_backlog_base, "_gh", gh)
    def wait(sd, ids, timeout_ms):
        (sd / "fleet" / "reports").mkdir(parents=True, exist_ok=True)
        block = {"status": ns.status, "files": [], "tests": "", "findings": [], "summary": ns.summary, "batches": ns.batches}
        (sd / "fleet" / "reports" / "triage.md").write_text("Status: DONE\n```json\n" + json.dumps(block) + "\n```")
        return [{"id": ids[0], "status": "DONE"}]
    log = lambda *a: ns.calls.append(a)
    fakes = {"superlite.fleet.cli": types.SimpleNamespace(main=lambda argv: log("fleet", argv) or 0,
                                            spawn=lambda sd, plan, tier, project, role="implementer": log("spawn", tier, role) or {"id": "W1"}),
             "superlite.fleet.state": types.SimpleNamespace(is_on=lambda sd: False),
             "superlite.fleet.io": types.SimpleNamespace(send_brief=lambda sd, wid, brief, label="": log("send", wid, brief, label) or label, wait=wait)}
    for k, v in fakes.items():
        monkeypatch.setitem(sys.modules, k, v)
    return ns

def cli(capsys, *argv):
    rc = bl.main(list(argv)); return rc, capsys.readouterr().out

def load(bk):
    return bs.load(bs.path(bk.root))

HEADING = re.compile(r"^## (?:#(\d+)|(\S+)) ?(.*?)(?: \(reopened\))?$")

def briefed(ns):
    """The issues the written triage brief quotes, in brief order: [{"number", "title", "body"}] (#622: read the real brief)."""
    out, body = [], None
    for ln in (ns.sd / "briefs" / "triage.md").read_text().splitlines():
        m = HEADING.match(ln)
        if m:
            body = []
            out.append({"number": int(m.group(1)) if m.group(1) else m.group(2), "title": m.group(3), "body": body})
        elif body is not None and ln.startswith("    "):
            body.append(ln[4:])
        else:
            body = None
    return [{**c, "body": "\n".join(c["body"])} for c in out]

def test_plan_records_trusted_batches_and_lists_outside_issues(bk, capsys):
    rc, out = cli(capsys, "plan")
    d, brief = load(bk), (bk.sd / "briefs" / "triage.md").read_text()
    assert rc == 0 and "B1 | #1 #2 | planned" in out and "questions: 2 open (sl backlog decide --print)" in out
    assert (d["repo"], d["titles"], d["outside"]) == ("o/r", {"1": "One", "2": "Two"}, [{"number": 3, "title": "Three", "author": "eve"}])
    assert "## #1 One" in brief and "#3" not in brief
    assert all(c in bk.calls for c in (("fleet", ["on", "--plan", str(bk.sd)]), ("spawn", "sonnet", "research"),
                                       ("send", "W1", str(bk.sd / "briefs" / "triage.md"), "triage")))

def test_plan_fetches_bodies_and_caps_them(bk, capsys, monkeypatch):
    long = "x" * 5000
    monkeypatch.setitem(globals(), "ISSUES", [{**ISSUES[0], "body": long}, ISSUES[1], {**ISSUES[2], "body": None}])
    assert cli(capsys, "plan")[0] == 0
    api = next(a for a in bk.gh if a[0] == "api")
    assert "body" in api[-1]
    one, two = briefed(bk)
    assert two["body"] == "body 2" and one["body"].endswith("\n[truncated]") and len(one["body"]) < 4100 and one["body"].startswith("x" * 4000)

def test_rejected_proposal_prints_the_worker_summary(bk, capsys):
    bk.batches, bk.status, bk.summary = [], "NEEDS_CONTEXT", "0 batches: no shell to read issue bodies"
    rc, out = cli(capsys, "plan")
    assert rc == 3 and "BLOCKED: proposal rejected" in out and "batches: 1 to 20 entries" in out
    assert "triage worker NEEDS_CONTEXT: 0 batches: no shell to read issue bodies" in out

def test_rejected_proposal_is_kept_on_disk(bk, capsys):
    bk.batches = [{**BATCH, "decisions": [{"questions": []}]}]
    rc, out = cli(capsys, "plan")
    kept = bk.sd / "backlog-proposal.json"
    assert rc == 3 and f"proposal kept: {kept}" in out
    assert json.loads(kept.read_text())["batches"] == bk.batches

def test_bare_question_decision_is_stored_wrapped(bk, capsys):
    q = Q["questions"][0]
    bk.batches = [{**BATCH, "decisions": [q]}]
    assert cli(capsys, "plan")[0] == 0 and load(bk)["batches"][0]["decisions"] == [{"questions": [q]}]

def test_outside_issues_cannot_be_smuggled_and_private_repos_trust_all(bk, capsys):
    bk.batches = [{**BATCH, "issues": [3]}]
    rc, out = cli(capsys, "plan")
    assert rc == 3 and "BLOCKED: proposal rejected" in out and "B1: unknown issue #3" in out and load(bk)["batches"] == []
    bk.vis = "PRIVATE"
    assert cli(capsys, "plan")[0] == 0 and not [o for o in load(bk)["outside"] if "author" in o] and "## #3 Three" in (bk.sd / "briefs" / "triage.md").read_text()

def test_plan_refuses_while_batches_are_open(bk, capsys):
    cli(capsys, "plan")
    assert cli(capsys, "plan") == (2, "BLOCKED: backlog has open batches (B1 planned); sl backlog plan --reset drops them and plans every open issue again (shipped batches stay)\n")
    assert cli(capsys, "plan", "--reset")[0] == 0
    bs.update(bs.path(bk.root), lambda d: bs.batch(d, "B1").update({"state": "shipped", "issues": [91]})); bk.batches = [{**BATCH, "issues": [2]}]
    assert cli(capsys, "plan")[0] == 0 and [(x["id"], x["state"]) for x in load(bk)["batches"]] == [("B1", "shipped"), ("B2", "planned")]

def test_decide_print_and_file(bk, capsys, tmp_path):
    cli(capsys, "plan")
    qs = json.loads(cli(capsys, "decide", "--print")[1])["questions"]
    assert qs[-1]["question"] == bs.SHIP_Q and qs[0]["question"].startswith("Admit outside issue #3")
    f = tmp_path / "a.json"; f.write_text(json.dumps({"answers": {bs.SHIP_Q: "Approve shipping", qs[0]["question"]: "Skip"}, "by": "user"}))
    assert cli(capsys, "decide", "--file", str(f)) == (0, "recorded 2 answers (2 as the user's), 0 open\n")
    assert load(bk)["approved_ship"]["by"] == "AskUserQuestion" and load(bk)["skipped"] == [3]
    wt = tmp_path / "wt"; (wt / ".superlite").mkdir(parents=True); q = wt / ".superlite" / "question.json"
    bs.update(bs.path(bk.root), lambda d: bs.batch(d, "B1").update({"state": "needs_decision", "worktree": str(wt)}))
    q.write_text(json.dumps(Q)); assert json.loads(cli(capsys, "decide", "--print", "--batch", "B1")[1]) == Q
    q.write_text('{"questions": []}')
    assert cli(capsys, "decide", "--print", "--batch", "B1") == (3, "BLOCKED: B1 question.json invalid: questions: 1 to 4 entries\n")

def test_status_and_router(bk, capsys, monkeypatch):
    assert cli(capsys, "status") == (0, "backlog: 0 batches, 0 running, 0 shipped, ship not approved\nnext: sl backlog plan\n")
    seen = []
    monkeypatch.setenv("SUPERLITE_LEAD_CAP_LIVE", "0")
    import backlog_cap
    monkeypatch.setattr(backlog_cap, "account_state", lambda *a, **k: ("unknown", []))
    monkeypatch.setenv("SUPERLITE_HOME", str(bk.root / "home"))
    monkeypatch.setitem(sys.modules, "superlite.backlog.run", types.SimpleNamespace(main=lambda argv: seen.append(argv) or 0))
    monkeypatch.setitem(sys.modules, "superlite.backlog.ship", types.SimpleNamespace(main=lambda argv: seen.append(argv) or 4))
    assert [bl.main(a) for a in (["start", "B2"], ["wait"], ["answer", "B2", "--file", "a.json"], ["ship", "B2", "merge"])] == [0, 0, 0, 4]
    assert seen == [["start", "B2", "--cap", "2"], ["wait"], ["answer", "B2", "--file", "a.json"], ["B2", "merge"]]

def test_skip_and_park_from_main(bk, capsys, monkeypatch):
    cli(capsys, "plan")
    assert cli(capsys, "skip", "1") == (0, "skipped #1 (B1 keeps #2)\n") and load(bk)["skipped"] == [1]
    assert cli(capsys, "park", "B1", "--reason", "hold for #208") == (0, "B1 parked: hold for #208\n")
    assert load(bk)["batches"][0]["state"] == "parked"
    assert cli(capsys, "park", "B9", "--reason", "x") == (2, "refused: unknown batch B9\n")
    assert cli(capsys, "park", "B1", "--reason", "x") == (2, "refused: B1 is parked; only a planned batch can be parked\n")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W3")
    assert cli(capsys, "skip", "2") == (2, "refused: sl backlog skip runs only in the main session\n")
    assert cli(capsys, "park", "B1", "--reason", "x") == (2, "refused: sl backlog park runs only in the main session\n")

def test_a_skipped_issue_stays_out_of_the_next_plan(bk, capsys):
    cli(capsys, "plan"); cli(capsys, "skip", "1"); bk.batches = [{**BATCH, "issues": [2]}]
    assert cli(capsys, "plan", "--reset")[0] == 0
    brief = (bk.sd / "briefs" / "triage.md").read_text()
    assert "#1 One" not in brief and "#2 Two" in brief and load(bk)["batches"][0]["issues"] == [2]
