"""Backlog state, decisions, questions and the command line."""
import copy
import json
import pytest
import subprocess
import sys
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from backlog_fixtures import APPROVED, batch as b, batch, Q
from helpers import backlog as backlog_helpers, SCRIPTS
from helpers.backlog import (
    BATCH, bk, backlog_run_bk as bk_answer_stamp, bl, bs, cli, get, ISSUES, load, put, run, running,
)

from unit.backlog_support import briefed, GIT, git_run as git, HEADING, parked

from superlite.backlog import (
    cli as backlog, answer as backlog_answer, base as backlog_base, brief as backlog_brief, checks as backlog_checks,
    run as backlog_run, shipped as backlog_shipped, state as backlog_state, tracker as backlog_tracker,
    undo as backlog_undo,
)
from superlite.gitops import ship_lock


# --- backlog_absent_user_740 ----------------------------------------------------------------------------------------
# #740: the fresh-session rule for backlog main names the case of an absent user.

ROOT = Path(__file__).resolve().parents[2]
COMMAND = ROOT / "commands" / "backlog.md"
MAIN = ROOT / "skills" / "subagent-driven-development" / "backlog-main.md"
FLEET = ROOT / "docs" / "fleet.md"
CMD_AWAY = (
    "When the user is away or pre-approved the run (unattended, overnight, \"decide yourself\"), "
    "do not stop: a session cannot clear itself, and ending the turn stalls the backlog. "
    "Go on in this session, accept the re-injected skills after each compaction, "
    "name it in one `Ruling: going on in a session that already loaded <skill>` line "
    "and load no further superlite skill."
)
MAIN_AWAY = (
    "A user who is away or pre-approved the run (unattended, overnight, \"decide yourself\") "
    "gets no such stop: a session cannot clear itself, so main goes on in this session, "
    "accepts the re-injected skills after each compaction, names it in one "
    "`Ruling: going on in a session that already loaded <skill>` line "
    "and loads no further superlite skill."
)


def _para(text: str, head: str) -> str:
    return next(p for p in text.split("\n\n") if p.startswith(head))


def test_command_names_the_absent_user_case_in_the_fresh_session_paragraph():
    para = _para(COMMAND.read_text(encoding="utf-8"), "Start in a fresh session.")
    assert CMD_AWAY in para
    assert para.index("and end your turn.") < para.index(CMD_AWAY)


def test_main_rules_name_the_absent_user_case_beside_the_fresh_session_rule():
    lines = MAIN.read_text(encoding="utf-8").splitlines()
    line = next(l for l in lines if l.startswith("Start main in a fresh session:"))
    assert line.endswith(MAIN_AWAY)


def test_fleet_doc_names_the_absent_user_case():
    text = FLEET.read_text(encoding="utf-8")
    assert (
        "runs `/clear` first, unless the user is away or pre-approved the run: "
        "then main goes on in this session and loads no further superlite skill."
    ) in text


# --- backlog_answer_586 ---------------------------------------------------------------------------------------------
# One answer rule for decide and answer (#586).

L = ["Keep", "Drop"]


def test_labels_of():
    q = {"question": "Keep?", "options": [{"label": "Keep (Recommended)"}, {"label": "Drop"}, "x", {"label": 3}, {}]}
    assert backlog_answer.labels_of(q) == ["Keep", "Drop"]
    assert backlog_answer.labels_of({"question": "Q?"}) == []


def test_examples():
    assert backlog_answer.answer_text("Keep (Recommended)", L) == ("Keep", "")
    assert backlog_answer.answer_text("Drop, additive only", L) == ("Drop, additive only", "")
    assert backlog_answer.answer_text({"label": "Drop", "note": "old runs unchanged"}, L) == ("Drop; note: old runs unchanged", "")
    assert backlog_answer.answer_text({"label": "Drop", "note": ""}, L) == ("Drop", "")
    assert backlog_answer.answer_text({"label": "Drop"}, L) == ("Drop", "")
    assert backlog_answer.answer_text("Maybe", ["Approve shipping", "Not yet"], fixed=True) == (None, "answer must be one of: Approve shipping, Not yet")
    assert backlog_answer.answer_text({"label": "Admit", "note": "x"}, ["Admit", "Skip"], fixed=True) == (None, "this question takes only its label, no note")
    assert backlog_answer.answer_text({"label": "Later", "note": ""}, L) == (None, 'label "Later" is not one of: Keep, Drop')
    assert backlog_answer.answer_text("x\x1b[2J", ["Keep"]) == (None, backlog_answer.RULE)
    assert backlog_answer.answer_text(3, []) == (None, backlog_answer.RULE)


def test_control_characters_refused_newline_kept():
    assert backlog_answer.answer_text("a\nb\tc", L) == ("a\nb\tc", "")
    for bad in ("a\x07", "a\x7f"):
        assert backlog_answer.answer_text(bad, L) == (None, backlog_answer.RULE)
        assert backlog_answer.answer_text({"label": "Drop", "note": bad}, L) == (None, backlog_answer.RULE)


def test_length_bounds():
    assert backlog_answer.answer_text("a" * 2000, L)[0] == "a" * 2000
    assert backlog_answer.answer_text("a" * 2001, L) == (None, backlog_answer.RULE)
    assert backlog_answer.answer_text("", L) == (None, backlog_answer.RULE)
    assert backlog_answer.answer_text("   ", L) == (None, backlog_answer.RULE)


def test_object_keys():
    assert backlog_answer.answer_text({"label": "Drop", "extra": 1}, L) == (None, backlog_answer.RULE)
    assert backlog_answer.answer_text({"note": "x"}, L) == (None, backlog_answer.RULE)
    assert backlog_answer.answer_text({"label": 3}, L) == (None, backlog_answer.RULE)
    assert backlog_answer.answer_text({"label": "Drop", "note": 3}, L) == (None, backlog_answer.RULE)


def test_unknown_labels_accept_any_label():
    assert backlog_answer.answer_text({"label": "Whatever (Recommended)"}, []) == ("Whatever", "")


def test_fixed_takes_recommended_suffix():
    assert backlog_answer.answer_text("Approve shipping (Recommended)", ["Approve shipping", "Not yet"], fixed=True) == ("Approve shipping", "")


def test_object_answer_text_bounded():
    assert backlog_answer.answer_text({"label": "Drop", "note": "n" * 1980}, L)[1] == ""
    assert backlog_answer.answer_text({"label": "Drop", "note": "n" * 1995}, L) == (None, backlog_answer.RULE)
    out, why = backlog_answer.answer_text({"label": "Drop", "note": "n" * 1900}, L)
    assert why == "" and len(out) <= 2000


# --- backlog_answer_stamp_1701 --------------------------------------------------------------------------------------
# #1701: a stamp-by-ruling answer runs test_layers.py stamp in the batch worktree.

QTEXT = "Evals red on ai-asks-once"
PICK = "Main stamps the evals layer by ruling"
CMD = "python3 scripts/test_layers.py stamp headless --ruling 'x'"
LCTX = {"sl": "/x/sl", "repo": "o/r", "backlog_md": "b.md"}
OPTS = [{"label": PICK, "description": "stamp"}, {"label": "Wait for the fix", "description": "wait"}]


@pytest.fixture
def _env(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)


@pytest.mark.usefixtures("_env")
def test_stamp_layer_examples():
    assert backlog_run.stamp_layer({"question": QTEXT, "options": []}, PICK, None) == "evals"
    assert backlog_run.stamp_layer({}, "Wait for the fix", {"runs": "main", "command": CMD}) == "headless"
    assert backlog_run.stamp_layer({}, "Main stamps it by ruling", {"runs": "main", "command": "rm -rf /"}) is None


@pytest.mark.usefixtures("_env")
def test_stamp_layer_label_rule():
    q = {"question": QTEXT, "options": OPTS}
    sl = backlog_run.stamp_layer
    assert sl({"question": "Evals red"}, "Do not stamp; wait for the fix", None) is None
    assert sl({"question": "Evals red"}, "Wait for the fix; note: main stamps by ruling later", None) is None
    assert sl(q, "Do not stamp evals by ruling", None) is None
    assert sl(q, "Stamp evals by ruling, never wait", None) is None
    assert sl(q, "Stamp the evals layer by ruling", None) is None  # matches no offered label
    assert sl({"options": [{"label": "Stamp evals and tui by ruling"}]}, "Stamp evals and tui by ruling", None) is None
    assert sl(q, PICK + "; note: no rush", None) == "evals"


@pytest.mark.usefixtures("_env")
def test_python_stamp_command_accepted():
    cmd = "python scripts/test_layers.py stamp tui --ruling 'x'"
    assert backlog_run.stamp_layer({}, "Wait", {"runs": "main", "command": cmd}) == "tui"


def setup(bk, tmp_path, script=True, by="main", step=None):
    wt = running(bk)
    bs.update(bs.path(bk.root), lambda d: bs.batch(d, "B1").update({"state": "needs_decision"}))
    if script:
        (wt / "scripts").mkdir(exist_ok=True)
        (wt / "scripts" / "test_layers.py").write_text("")
    qd = {"question": QTEXT, "header": "Evals", "options": OPTS, "multiSelect": False}
    (wt / ".superlite" / "question.json").write_text(json.dumps({"questions": [qd]}))
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"answers": {QTEXT: PICK}, "by": by, **({"steps": {QTEXT: step}} if step else {})}))
    return wt, f


def fake_run(monkeypatch, rc=0, out="evals: stamped\n", err=""):
    calls = []

    def fake(argv, **kw):
        calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, rc, out, err)
    monkeypatch.setattr(backlog_run.subprocess, "run", fake)
    return calls


@pytest.mark.usefixtures("_env")
def test_stamp_runs_in_worktree(bk_answer_stamp, capsys, monkeypatch, tmp_path):
    wt, f = setup(bk_answer_stamp, tmp_path, step={"runs": "main", "command": "python3 scripts/test_layers.py stamp evals --ruling 'x'", "why": "w"})
    calls = fake_run(monkeypatch)
    rc, out = run(capsys, "answer", "B1", "--file", str(f))
    assert rc == 0 and "B1 stamped evals: evals: stamped" in out
    ruling = f"main's answer to B1 question 1: {PICK}"
    assert [c[0] for c in calls] == [[sys.executable, "scripts/test_layers.py", "stamp", "evals", "--ruling", ruling, "--root", str(wt)]]
    assert str(calls[0][1]["cwd"]) == str(wt)
    msg = [c[1] for c in bk_answer_stamp.calls if c[0] == "text"][-1][3]
    assert backlog_run.STAMPED.format(layer="evals", out="evals: stamped") in msg
    assert not get(bk_answer_stamp, "B1").get("main_steps")


@pytest.mark.usefixtures("_env")
def test_stamp_failure_refuses(bk_answer_stamp, capsys, monkeypatch, tmp_path):
    wt, f = setup(bk_answer_stamp, tmp_path)
    fake_run(monkeypatch, rc=1, out="", err="boom")
    rc, out = run(capsys, "answer", "B1", "--file", str(f))
    assert rc == 2 and "boom" in out
    assert (wt / ".superlite" / "question.json").is_file() and not (wt / ".superlite" / "answer-1.json").exists()
    assert get(bk_answer_stamp, "B1")["state"] == "needs_decision"


@pytest.mark.usefixtures("_env")
def test_no_script_no_stamp(bk_answer_stamp, capsys, monkeypatch, tmp_path):
    wt, f = setup(bk_answer_stamp, tmp_path, script=False)
    calls = fake_run(monkeypatch)
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 0
    assert calls == [] and (wt / ".superlite" / "answer-1.json").is_file()


@pytest.mark.usefixtures("_env")
def test_user_answer_stamps_too(bk_answer_stamp, capsys, monkeypatch, tmp_path):
    wt, f = setup(bk_answer_stamp, tmp_path, by="user")
    calls = fake_run(monkeypatch)
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 0
    assert calls[0][0][5] == f"Max's answer to B1 question 1: {PICK}"


@pytest.mark.usefixtures("_env")
def test_brief_has_stamp_option_line():
    lines = backlog_brief.lead_brief({"id": "B1", "issues": [7]}, LCTX).splitlines()
    from unit.backlog_support import RULE
    assert lines[lines.index(RULE) + 1] == backlog_brief.STAMP_OPTION
    assert '"runs": "main"' in backlog_brief.STAMP_OPTION and "stamp evals --ruling" in backlog_brief.STAMP_OPTION


@pytest.mark.usefixtures("_env")
@pytest.mark.parametrize("exc", [subprocess.TimeoutExpired("x", 120), OSError("gone")])
def test_stamp_timeout_or_oserror_refuses(bk_answer_stamp, capsys, monkeypatch, tmp_path, exc):
    wt, f = setup(bk_answer_stamp, tmp_path)
    kws = []

    def fake(argv, **kw):
        kws.append(kw)
        raise exc
    monkeypatch.setattr(backlog_run.subprocess, "run", fake)
    rc, out = run(capsys, "answer", "B1", "--file", str(f))
    assert rc == 2 and kws[0]["timeout"] == 120
    assert not (wt / ".superlite" / "answer-1.json").exists() and get(bk_answer_stamp, "B1")["state"] == "needs_decision"


@pytest.mark.usefixtures("_env")
def test_ruling_text_uses_label_not_note(bk_answer_stamp, capsys, monkeypatch, tmp_path):
    wt, f = setup(bk_answer_stamp, tmp_path)
    f.write_text(json.dumps({"answers": {QTEXT: PICK + "; note: later, please"}, "by": "main"}))
    calls = fake_run(monkeypatch)
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 0
    assert calls[0][0][5] == f"main's answer to B1 question 1: {PICK}"


@pytest.mark.usefixtures("_env")
def test_partial_stamp_names_the_stamped_layers(bk_answer_stamp, capsys, monkeypatch, tmp_path):
    wt, f = setup(bk_answer_stamp, tmp_path)
    q2, pick2 = "Tui red on x", "Main stamps the tui layer by ruling"
    qd = [{"question": QTEXT, "header": "Evals", "options": OPTS, "multiSelect": False},
          {"question": q2, "header": "Tui", "options": [{"label": pick2, "description": "s"}, {"label": "Wait", "description": "w"}], "multiSelect": False}]
    (wt / ".superlite" / "question.json").write_text(json.dumps({"questions": qd}))
    f.write_text(json.dumps({"answers": {QTEXT: PICK, q2: pick2}, "by": "main"}))
    n = []

    def fake(argv, **kw):
        n.append(argv)
        return subprocess.CompletedProcess(argv, 0 if len(n) == 1 else 1, "ok\n", "" if len(n) == 1 else "boom")
    monkeypatch.setattr(backlog_run.subprocess, "run", fake)
    rc, out = run(capsys, "answer", "B1", "--file", str(f))
    assert rc == 2 and "boom" in out and "already stamped: evals" in out


# --- backlog_append_only_602 ----------------------------------------------------------------------------------------

def _bt(**kw):
    return {"batches": [{"id": "B1", "topic": "t", "issues": [1], "files": ["x.py"], "depends": [], "decisions": [], **kw}]}


def _sb(bid, files, depends=(), **kw):
    return {"id": bid, "issues": [int(bid[1:])], "files": files, "depends": list(depends), "decisions": [], **kw}


def test_serial_files_drops_files_both_append():
    a = {"files": ["a.md", "x.py"], "append_only": ["a.md"]}
    assert backlog_checks.serial_files(a, {"files": ["a.md"], "append_only": ["a.md"]}) == []
    assert backlog_checks.serial_files(a, {"files": ["a.md", "x.py"]}) == ["a.md", "x.py"]


def test_serial_files_without_append_only_is_the_plain_intersection():
    assert backlog_checks.serial_files({"files": ["b.py", "a.py"]}, {"files": ["a.py", "b.py", "c.py"]}) == ["a.py", "b.py"]


def test_appended_files_needs_both_sides():
    a = {"files": ["a.md", "x.py"], "append_only": ["a.md"]}
    assert backlog_checks.appended_files(a, {"files": ["a.md", "x.py"], "append_only": ["a.md"]}) == ["a.md"]
    assert backlog_checks.appended_files({"files": ["a.md"], "append_only": ["a.md"]}, {"files": ["a.md"]}) == []


def test_check_proposal_keeps_append_only():
    out, errs = backlog_checks.check_proposal(_bt(append_only=["a.md"]), {1})
    assert errs == [] and out[0]["files"] == ["a.md", "x.py"] and out[0]["append_only"] == ["a.md"]


def test_check_proposal_omits_an_empty_append_only():
    for extra in ({}, {"append_only": []}):
        out, errs = backlog_checks.check_proposal(_bt(**extra), {1})
        assert errs == [] and "append_only" not in out[0]


def test_check_proposal_rejects_bad_append_only():
    assert "B1: append_only must be a list" in backlog_checks.check_proposal(_bt(append_only="a.md"), {1})[1]
    assert "B1: append_only file '/etc/x' is not a plain relative path" in backlog_checks.check_proposal(_bt(append_only=["/etc/x"]), {1})[1]


def test_separate_keeps_batches_that_share_only_append_only_files():
    out = backlog_checks.separate([_sb("B1", ["a.md", "x.py"], append_only=["a.md"]), _sb("B2", ["a.md", "y.py"], append_only=["a.md"])])
    assert [x["id"] for x in out] == ["B1", "B2"] and out[1]["depends"] == []


def test_separate_merge_drops_a_rewritten_file_from_append_only():
    out = backlog_checks.separate([_sb("B1", ["a.md", "s.md"], append_only=["a.md", "s.md"]), _sb("B2", ["s.md", "x.py"])])
    assert len(out) == 1 and out[0]["id"] == "B1"
    assert out[0]["files"] == ["a.md", "s.md", "x.py"] and out[0]["append_only"] == ["a.md"]


def test_separate_merge_without_append_only_files_has_no_key():
    out = backlog_checks.separate([_sb("B1", ["s.md"], append_only=["s.md"]), _sb("B2", ["s.md"])])
    assert len(out) == 1 and "append_only" not in out[0]


def _data():
    return {"batches": [batch("B1", ["a.md"], "running", append_only=["a.md"]),
                        batch("B2", ["a.md", "y.py"], append_only=["a.md"]), batch("B3", ["a.md"])]}


def test_startable_skips_only_a_rewriting_batch():
    assert backlog_state.startable(_data(), cap=3) == ["B2"]


def test_pick_refuses_only_the_rewriting_batch():
    assert backlog_run._pick(_data(), ["B2", "B3"], 3, {}) == (["B2"], ["B3 shares files with running B1"])


# --- backlog_cli ----------------------------------------------------------------------------------------------------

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
    monkeypatch.setattr(backlog_helpers, "ISSUES", [{**ISSUES[0], "body": long}, ISSUES[1], {**ISSUES[2], "body": None}])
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
    backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, "B1").update({"state": "shipped", "issues": [91]})); bk.batches = [{**BATCH, "issues": [2]}]
    assert cli(capsys, "plan")[0] == 0 and [(x["id"], x["state"]) for x in load(bk)["batches"]] == [("B1", "shipped"), ("B2", "planned")]


def test_decide_print_and_file(bk, capsys, tmp_path):
    cli(capsys, "plan")
    qs = json.loads(cli(capsys, "decide", "--print")[1])["questions"]
    assert qs[-1]["question"] == backlog_state.SHIP_Q and qs[0]["question"].startswith("Admit outside issue #3")
    f = tmp_path / "a.json"; f.write_text(json.dumps({"answers": {backlog_state.SHIP_Q: "Approve shipping", qs[0]["question"]: "Skip"}, "by": "user"}))
    assert cli(capsys, "decide", "--file", str(f)) == (0, "recorded 2 answers (2 as the user's), 0 open\n")
    assert load(bk)["approved_ship"]["by"] == "AskUserQuestion" and load(bk)["skipped"] == [3]
    wt = tmp_path / "wt"; (wt / ".superlite").mkdir(parents=True); q = wt / ".superlite" / "question.json"
    backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, "B1").update({"state": "needs_decision", "worktree": str(wt)}))
    q.write_text(json.dumps(Q)); assert json.loads(cli(capsys, "decide", "--print", "--batch", "B1")[1]) == Q
    q.write_text('{"questions": []}')
    assert cli(capsys, "decide", "--print", "--batch", "B1") == (3, "BLOCKED: B1 question.json invalid: questions: 1 to 4 entries\n")


def test_status_and_router(bk, capsys, monkeypatch):
    assert cli(capsys, "status") == (0, "backlog: 0 batches, 0 running, 0 shipped, ship not approved\nnext: sl backlog plan\n")
    seen = []
    monkeypatch.setenv("SUPERLITE_LEAD_CAP_LIVE", "0")
    from superlite.backlog import cap as backlog_cap
    monkeypatch.setattr(backlog_cap, "account_state", lambda *a, **k: ("unknown", []))
    monkeypatch.setenv("SUPERLITE_HOME", str(bk.root / "home"))
    monkeypatch.setitem(sys.modules, "superlite.backlog.run", types.SimpleNamespace(main=lambda argv: seen.append(argv) or 0))
    monkeypatch.setitem(sys.modules, "superlite.backlog.ship", types.SimpleNamespace(main=lambda argv: seen.append(argv) or 4))
    assert [backlog.main(a) for a in (["start", "B2"], ["wait"], ["answer", "B2", "--file", "a.json"], ["ship", "B2", "merge"])] == [0, 0, 0, 4]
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


# --- backlog_cli_586 ------------------------------------------------------------------------------------------------
# B126 (#586): decide takes the one answer rule, unskip, reset, full help, parked-only next line, ship-done offer.

@pytest.fixture
def _env_cli(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(bl, "_tracked", lambda root: [])
    monkeypatch.setattr(bl, "_subjects", lambda root, ref: [])


def seed(bk, **kw):
    bs.update(bs.path(bk.root), lambda d: d.update(kw))


def answers_file(tmp_path, answers):
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"answers": answers, "by": "user"}))
    return str(f)


@pytest.mark.usefixtures("_env_cli")
def test_help_lists_every_subcommand(capsys):
    with pytest.raises(SystemExit) as e:
        bl.main(["--help"])
    out = capsys.readouterr().out
    assert e.value.code == 0
    for name in ("status", "plan", "decide", "start", "wait", "answer", "tell", "ship", "skip", "unskip", "park", "reset"):
        assert name in out


@pytest.mark.usefixtures("_env_cli")
def test_unskip_cli(bk, capsys, monkeypatch):
    seed(bk, skipped=[2])
    rc, out = cli(capsys, "unskip", "2")
    assert rc == 0 and out.startswith("unskipped #2: ") and load(bk)["skipped"] == []
    assert cli(capsys, "unskip", "2") == (2, "refused: #2 is not skipped\n")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W3")
    assert cli(capsys, "unskip", "2") == (2, "refused: sl backlog unskip runs only in the main session\n")


@pytest.mark.usefixtures("_env_cli")
def test_reset_cli_passes_discard(bk, capsys, monkeypatch):
    seen = []
    monkeypatch.setattr(backlog_undo, "reset_batch", lambda root, bid, discard=False: seen.append((root, bid, discard)) or (3, ["one", "two"]))
    assert cli(capsys, "reset", "B1", "--discard") == (3, "one\ntwo\n")
    assert cli(capsys, "reset", "B1")[0] == 3
    assert seen == [(bk.root, "B1", True), (bk.root, "B1", False)]


@pytest.mark.usefixtures("_env_cli")
def test_skipped_pin_names_unskip(bk, capsys):
    seed(bk, skipped=[2, "PIX-1"])
    assert cli(capsys, "plan", "--issues", "1,2") == (2, "BLOCKED: --issues: #2 is skipped; sl backlog unskip 2 takes it back\n")
    assert cli(capsys, "plan", "--issues", "pix-1") == (2, "BLOCKED: --issues: PIX-1 is skipped; sl backlog unskip PIX-1 takes it back\n")


@pytest.mark.usefixtures("_env_cli")
def test_status_parked_only_next_line(bk, capsys):
    seed(bk, batches=[batch("B60", ["a.py"], "parked"), batch("B59", ["b.py"], "shipped")])
    rc, out = cli(capsys, "status")
    assert rc == 0 and out.splitlines()[-1] == bl.parked_next(load(bk))
    assert out.splitlines()[-1].startswith("next: sl backlog start B60 resumes the parked batch")


@pytest.mark.usefixtures("_env_cli")
def test_parked_next_values():
    p = lambda *s: {"batches": [{"id": f"B{i}", "state": x} for i, x in zip((60, 61, 62), s)]}
    assert bl.parked_next(p("parked", "shipped")) == ("next: sl backlog start B60 resumes the parked batch, or sl backlog plan --reset "
                                                      "drops it and plans every open issue again")
    assert bl.parked_next(p("parked", "parked")) == ("next: sl backlog start B60 B61 resumes the parked batches, or sl backlog plan --reset "
                                                     "drops them and plans every open issue again")
    for s in ("planned", "running", "needs_decision"):
        assert bl.parked_next(p("parked", s)) is None
    assert bl.parked_next(p("shipped")) is None and bl.parked_next({"batches": []}) is None


@pytest.mark.usefixtures("_env_cli")
def test_decide_label_plus_note(bk, capsys, tmp_path):
    bk.batches = [{**BATCH, "decisions": [Q["questions"][0]]}]
    cli(capsys, "plan")
    q = "B1: Keep the v1 API?"
    rc, out = cli(capsys, "decide", "--file", answers_file(tmp_path, {q: {"label": "Drop", "note": "log it"}}))
    assert rc == 0 and out.startswith("recorded 1 answers")
    assert load(bk)["batches"][0]["answers"]["Keep the v1 API?"] == "Drop; note: log it"


@pytest.mark.usefixtures("_env_cli")
def test_decide_free_text_still_accepted(bk, capsys, tmp_path):
    bk.batches = [{**BATCH, "decisions": [Q["questions"][0]]}]
    cli(capsys, "plan")
    q = "B1: Keep the v1 API?"
    assert cli(capsys, "decide", "--file", answers_file(tmp_path, {q: "Drop, and log it"}))[0] == 0
    assert load(bk)["batches"][0]["answers"]["Keep the v1 API?"] == "Drop, and log it"


@pytest.mark.usefixtures("_env_cli")
def test_decide_ship_refuses_note_and_free_text(bk, capsys, tmp_path):
    cli(capsys, "plan")
    rc, out = cli(capsys, "decide", "--file", answers_file(tmp_path, {bs.SHIP_Q: "Yes please"}))
    assert rc == 2
    assert out == ("BLOCKED: bad answer for Approve that every batch lead ships its own batch (rebase, v"
                   ": answer must be one of: Approve shipping, Not yet\n")
    assert load(bk)["approved_ship"] is None
    rc, out = cli(capsys, "decide", "--file", answers_file(tmp_path, {bs.SHIP_Q: {"label": "Approve shipping", "note": "x"}}))
    assert rc == 2 and "takes only its label" in out and load(bk)["approved_ship"] is None


@pytest.mark.usefixtures("_env_cli")
def test_decide_bad_answer_question_has_no_control_chars(bk, capsys, tmp_path, monkeypatch):
    q = {"question": "Keep\x1b[2J\nthe API?", "options": [{"label": "Keep"}, {"label": "Drop"}]}
    cli(capsys, "plan")
    monkeypatch.setattr(bs, "open_questions", lambda d: [q])
    rc, out = cli(capsys, "decide", "--file", answers_file(tmp_path, {q["question"]: {"label": "Later", "note": ""}}))
    assert rc == 2 and out.startswith("BLOCKED: bad answer for Keep?[2J?the API?: ") and out.count("\n") == 1 and "\x1b" not in out


@pytest.mark.usefixtures("_env_cli")
def test_decide_unknown_question_passes_unchanged(bk, capsys, tmp_path):
    cli(capsys, "plan")
    assert cli(capsys, "decide", "--file", answers_file(tmp_path, {"Nope?": "x"})) == (2, "no open question: Nope?\n")


@pytest.mark.usefixtures("_env_cli")
def test_plan_offers_ship_done(bk, capsys, monkeypatch):
    monkeypatch.setattr(bl, "_subjects", lambda root, ref: ["a1b2c3d\tFix #1 (#20)"])
    bk.batches = [{**BATCH, "issues": [1]}]
    rc, out = cli(capsys, "plan", "--issues", "1")
    assert rc == 0
    assert ("offer: B1 holds only #1, named by merged PR #20: sl backlog ship B1 done --pr 20 records it as shipped "
            "(no lead, no worktree)") in out.splitlines()


@pytest.mark.usefixtures("_env_cli")
def test_offer_lines():
    ship = lambda b, i, pr: f"offer: {b} holds only {i}, named by merged PR #{pr}: sl backlog ship {b} done --pr {pr} records it as shipped (no lead, no worktree)"
    assert bl.offer_lines([{"id": "B2", "issues": [6]}], {6: "PR #20"}) == [ship("B2", "#6", 20)]
    assert bl.offer_lines([{"id": "B2", "issues": [6, 7]}], {6: "PR #20", 7: "commit a1b2c3d"}) == []
    assert bl.offer_lines([{"id": "B2", "issues": [6, 7]}], {6: "PR #20", 7: "PR #21"}) == []
    assert bl.offer_lines([{"id": "B2", "issues": [6, 7]}], {6: "PR #20"}) == []
    assert bl.offer_lines([{"id": "B3", "issues": ["PIX-3", "PIX-4"]}], {"PIX-3": "PR #9", "PIX-4": "PR #9"}) == [ship("B3", "PIX-3 PIX-4", 9)]
    assert bl.offer_lines([{"id": "B4", "issues": []}], {}) == []


# --- backlog_decide_batch_737 ---------------------------------------------------------------------------------------

def _set(bk, **kw):
    backlog_state.update(backlog_state.path(bk.root), lambda d: d.update({"batches": [batch("B1", ["a.py"], "needs_decision", **kw)]}))


def test_decide_no_worktree(bk, capsys):
    _set(bk, worktree=None)
    assert cli(capsys, "decide", "--print", "--batch", "B1") == (0, "B1 has no open question\n")


def test_decide_missing_question_file(bk, tmp_path, capsys):
    wt = tmp_path / "wt"
    (wt / ".superlite").mkdir(parents=True)
    _set(bk, worktree=str(wt))
    assert cli(capsys, "decide", "--print", "--batch", "B1") == (0, "B1 has no open question\n")


def test_decide_worktree_gone(bk, tmp_path, capsys):
    _set(bk, worktree=str(tmp_path / "gone"))
    assert cli(capsys, "decide", "--print", "--batch", "B1") == (0, "B1 has no open question\n")


def test_decide_unknown_batch(bk, capsys):
    _set(bk)
    assert cli(capsys, "decide", "--print", "--batch", "B9") == (3, "BLOCKED: unknown batch B9\n")


def test_decide_bad_json_still_blocked(bk, tmp_path, capsys):
    wt = tmp_path / "wt"
    (wt / ".superlite").mkdir(parents=True)
    (wt / ".superlite" / "question.json").write_text("{")
    _set(bk, worktree=str(wt))
    rc, out = cli(capsys, "decide", "--print", "--batch", "B1")
    assert rc == 3 and out.startswith("BLOCKED: B1 question.json unreadable: ")


# --- backlog_decide_by_477 ------------------------------------------------------------------------------------------

def test_decide_approve_ship_prompt(bk, capsys, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(bl, "_now", lambda: "T")
    assert cli(capsys, "decide", "--approve-ship", "--source", "prompt")[0] == 2
    cli(capsys, "plan")
    assert cli(capsys, "decide", "--approve-ship") == (2, "BLOCKED: --approve-ship needs --source prompt\n")
    assert cli(capsys, "decide", "--approve-ship", "--source", "user") == (2, "refused: --source: only prompt (an AskUserQuestion answer goes through decide --file)\n")
    assert cli(capsys, "decide", "--approve-ship", "--source", "prompt") == (0, "ship approved (prompt T): every batch of this plan round may ship\n")
    assert load(bk)["approved_ship"] == {"by": "prompt", "time": "T"}


def test_decide_file_by_main(bk, capsys, tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    cli(capsys, "plan")
    q = json.loads(cli(capsys, "decide", "--print")[1])["questions"][0]["question"]
    def go(obj):
        f = tmp_path / "a.json"; f.write_text(json.dumps(obj))
        return cli(capsys, "decide", "--file", str(f))
    rc, out = go({"answers": {bs.SHIP_Q: "Approve shipping"}, "by": "main"})
    assert rc == 2 and bs.SHIP_MAIN in out
    assert go({"answers": {q: "Skip"}, "by": {q: "main"}}) == (0, "recorded 1 answers (1 ruled by main), 1 open\n")
    assert go({"answers": {q: "Skip"}, "by": "bot"}) == (2, 'BLOCKED: by: "user", "main" or a {question: "user"|"main"} map\n')


def test_tell_is_routed(monkeypatch):
    seen = []
    monkeypatch.setitem(sys.modules, "superlite.backlog.run", types.SimpleNamespace(main=lambda argv: seen.append(list(argv)) or 0))
    assert bl.main(["tell", "B1", "--text", "x"]) == 0
    assert seen == [["tell", "B1", "--text", "x"]]


# --- backlog_decide_fit ---------------------------------------------------------------------------------------------

REC = " (Recommended)"


def _put(bk, tmp_path, q):
    wt = tmp_path / "wt"
    (wt / ".superlite").mkdir(parents=True, exist_ok=True)
    f = wt / ".superlite" / "question.json"
    f.write_text(json.dumps(q))
    backlog_state.update(backlog_state.path(bk.root), lambda d: d.update({"batches": [batch("B1", ["a.py"], "needs_decision", worktree=str(wt))]}))
    return f


def _q():
    q = copy.deepcopy(Q)
    q["questions"][0]["header"] = "Compatibility"
    q["questions"][0]["options"][0]["label"] = "k" * 70 + REC
    q["questions"][0]["options"][1]["description"] = "y" * 250
    return q


def test_decide_batch_cuts_and_names_cuts_on_stderr(bk, tmp_path, capsys):
    f = _put(bk, tmp_path, _q())
    before = f.read_text()
    rc = backlog.main(["decide", "--print", "--batch", "B1"])
    cap = capsys.readouterr()
    want = copy.deepcopy(Q)
    want["questions"][0]["header"] = "Compatibilit"
    want["questions"][0]["options"][0]["label"] = "k" * 46 + REC
    want["questions"][0]["options"][0]["description"] = "k" * 70 + ". no break"
    want["questions"][0]["options"][1]["description"] = "y" * 200
    assert rc == 0 and json.loads(cap.out) == want
    assert cap.err == ('shortened: "Keep the v1 API?" header: 13 -> 12 characters\n'
                       'shortened: "Keep the v1 API?" option 1 label: 84 -> 60 characters\n'
                       'shortened: "Keep the v1 API?" option 2 description: 250 -> 200 characters\n')
    assert f.read_text() == before


def test_decide_batch_valid_file_prints_no_cut_lines(bk, tmp_path, capsys):
    _put(bk, tmp_path, Q)
    assert backlog.main(["decide", "--print", "--batch", "B1"]) == 0
    cap = capsys.readouterr()
    assert json.loads(cap.out) == Q and cap.err == ""


def test_decide_batch_still_refuses_an_over_long_question(bk, tmp_path, capsys):
    q = copy.deepcopy(Q)
    q["questions"][0]["question"] = "a" * 301
    _put(bk, tmp_path, q)
    rc = backlog.main(["decide", "--print", "--batch", "B1"])
    assert rc == 3 and capsys.readouterr().out == "BLOCKED: B1 question.json invalid: q1 question: 1 to 300 characters\n"


def test_decide_batch_caps_cut_lines_at_five(bk, tmp_path, capsys):
    qs = []
    for n in range(1, 5):
        qs.append({"question": f"Q{n}?", "header": "Compatibility", "multiSelect": False,
                   "options": [{"label": "k" * 70, "description": "a"}, {"label": "Drop", "description": "b"}]})
    _put(bk, tmp_path, {"questions": qs})
    assert backlog.main(["decide", "--print", "--batch", "B1"]) == 0
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 6 and lines[-1] == "shortened: 3 more"


def test_plan_cut_lines_unchanged(bk, capsys):
    dec = {"questions": [{"question": "Which store?", "header": "Dependencies!",
                          "options": [{"label": "Keep", "description": "a"}, {"label": "Drop", "description": "b"}]}]}
    bk.batches = [{**BATCH, "decisions": [dec]}]
    rc, out = cli(capsys, "plan")
    assert rc == 0 and 'shortened: "Which store?" header: 13 -> 12 characters' in out


def test_command_step5_names_decide_batch_and_the_send_back():
    t = (ROOT / "commands" / "backlog.md").read_text()
    for s in ('"$SL" backlog decide --print --batch B', "shortened:", "invalid question.json", "rewrite"):
        assert s in t
    assert t.index("decide --print --batch B") < t.index('"$SL" backlog answer B --file F')


def test_decide_batch_deeply_nested_file_blocks_without_raising(bk, tmp_path, capsys):
    f = _put(bk, tmp_path, Q)
    f.write_text("[" * 100000 + "]" * 100000)
    assert backlog.main(["decide", "--print", "--batch", "B1"]) == 3
    assert capsys.readouterr().out.startswith("BLOCKED: B1 question.json unreadable")


# --- backlog_depends_status_742 -------------------------------------------------------------------------------------
# status and start name the reason a planned batch waits for another (#742).

def data_depends(*batches):
    return {**backlog_state.default(), "repo": "o/r", "batches": list(batches)}


def test_waits_for_names_the_first_unshipped_dependency_and_its_reason():
    d = data_depends(b("B1", ["a.py"], "shipped"), b("B2", ["b.py"]),
             b("B3", ["a.py", "b.py"], depends=["B1", "B2"], depends_why={"B1": "shares a.py", "B2": "shares b.py"}))
    b3 = d["batches"][2]
    assert backlog_state.waits_for(d, b3) == "B2: shares b.py" and backlog_state.waits_for(d, d["batches"][1]) == ""
    b3["depends_why"] = {}
    assert backlog_state.waits_for(d, b3) == "B2"
    b3["depends_why"] = {"B2": "issue #3\x1b[2J says\nafter #2"}
    assert backlog_state.waits_for(d, b3) == "B2: issue #3 [2J says after #2"
    b3["depends_why"] = "broken"
    assert backlog_state.waits_for(d, b3) == "B2"


def test_status_keeps_the_cell_and_adds_one_reason_line():
    d = data_depends(b("B1", ["a.py"], "running"), b("B2", ["a.py"], depends=["B1"], depends_why={"B1": "shares a.py"}), b("B3", ["c.py"], depends=["B1"]))
    lines = backlog_state.status_lines(d)
    assert "B2 | #2 | planned | - | - | waits B1" in lines and "B3 | #3 | planned | - | - | waits B1" in lines
    assert [x for x in lines if " waits for " in x] == ["B2 waits for B1: shares a.py"]
    assert lines.index("B2 waits for B1: shares a.py") > lines.index("B3 | #3 | planned | - | - | waits B1")


def test_skip_drops_the_reason_with_the_dependency():
    d = data_depends(b("B1", ["a.py"]), b("B2", ["a.py"], depends=["B1"], depends_why={"B1": "shares a.py"}))
    backlog_state.skip_issue(d, 1)
    assert [x["id"] for x in d["batches"]] == ["B2"] and d["batches"][0]["depends"] == [] and "depends_why" not in d["batches"][0]


def test_start_refusal_names_the_reason(bk_answer_stamp, capsys):
    put(bk_answer_stamp, b("B1", ["a.py"]), b("B2", ["a.py"], depends=["B1"], depends_why={"B1": "shares a.py"}))
    rc, out = run(capsys, "start", "B2")
    assert rc == 2 and "BLOCKED: B2 waits for B1: shares a.py" in out.splitlines()


# --- backlog_depends_why_742 ----------------------------------------------------------------------------------------
# A dependency is kept only where the batches share a file or the triage gives a why; every kept one carries its reason (#742).

DROP = "depends: {} no longer waits for {}: no shared file and no reason"


def bt(bid, files, depends=()):
    return {"id": bid, "topic": "t", "issues": [int(bid[1:])], "files": list(files), "depends": list(depends), "decisions": []}


def check(*bs, backlog=frozenset()):
    out, errs = backlog_checks.check_proposal({"batches": list(bs)}, {int(b["id"][1:]) for b in bs}, backlog)
    assert errs == []
    return out


def test_depends_takes_ids_and_why_objects():
    out = check(bt("B1", ["a.py"]), bt("B2", ["b.py"]), bt("B3", ["c.py"], ["B1", {"id": "B2", "why": "  issue #3\tsays after\n#2 "}, {"id": "B2", "why": "x"}]))
    assert out[2]["depends"] == ["B1", "B2"] and out[2]["depends_why"] == {"B2": "issue #3 says after #2"}
    assert "depends_why" not in out[0]


def test_a_long_why_is_cut_at_a_whole_word():
    out = check(bt("B1", ["a.py"]), bt("B2", ["b.py"], [{"id": "B1", "why": "word " * 30}]))
    assert out[1]["depends_why"]["B1"] == ("word " * 16).strip() and backlog_checks.DEPENDS_WHY_MAX == 80


@pytest.mark.parametrize("bad", [[7], [{"why": "x"}], [{"id": "B1", "why": 3}], "B1"])
def test_a_bad_depends_entry_rejects(bad):
    b = bt("B2", ["b.py"])
    b["depends"] = bad
    out, errs = backlog_checks.check_proposal({"batches": [bt("B1", ["a.py"]), b]}, {1, 2})
    assert out == [] and any(e.startswith("B2: depends must be a list of batch ids") for e in errs)


def test_an_unknown_id_in_a_why_object_is_still_rejected():
    out, errs = backlog_checks.check_proposal({"batches": [bt("B1", ["a.py"], [{"id": "B7", "why": "x"}])]}, {1})
    assert out == [] and "B1: depends on unknown batch B7" in errs


def test_prune_keeps_shared_and_reasoned_and_drops_the_rest():
    out, lines = backlog_checks.prune_depends(check(bt("B1", ["a.py", "b.py"]), bt("B2", ["c.py"]), bt("B3", ["d.py"]),
                                        bt("B4", ["b.py", "a.py"], ["B1", {"id": "B2", "why": "issue #4 needs #2 first"}, "B3"])))
    assert out[3]["depends"] == ["B1", "B2"] and out[3]["depends_why"] == {"B1": "shares a.py (+1 more)", "B2": "issue #4 needs #2 first"}
    assert lines == [DROP.format("B4", "B3")]


def test_a_triage_why_wins_over_the_generated_one():
    out, lines = backlog_checks.prune_depends(check(bt("B1", ["a.py"]), bt("B2", ["a.py"], [{"id": "B1", "why": "issue #2 says after #1"}])))
    assert out[1]["depends_why"] == {"B1": "issue #2 says after #1"} and lines == []


def test_append_only_in_both_is_no_shared_file():
    out, lines = backlog_checks.prune_depends(check({**bt("B1", ["n.md"]), "append_only": ["n.md"]}, {**bt("B2", ["n.md"], ["B1"]), "append_only": ["n.md"]}))
    assert out[1]["depends"] == [] and "depends_why" not in out[1] and lines == [DROP.format("B2", "B1")]


def test_the_issue_round_keeps_only_the_file_orders():
    out, lines = backlog_checks.prune_depends(check(bt("B10", ["x.py"]), bt("B11", ["k.py"], ["B10"]), bt("B12", ["x.py"], ["B11"]), bt("B13", ["y.py"], ["B11"]),
                                        bt("B14", ["m.py"], ["B12", "B13"]), bt("B15", ["y.py"], ["B14"])))
    assert {b["id"]: b["depends"] for b in out} == {"B10": [], "B11": [], "B12": ["B10"], "B13": [], "B14": [], "B15": ["B13"]}
    assert out[2]["depends_why"] == {"B10": "shares x.py"} and out[5]["depends_why"] == {"B13": "shares y.py"}
    assert lines == [DROP.format("B11", "B10"), DROP.format("B12", "B11"), DROP.format("B13", "B11"), DROP.format("B14", "B12"),
                     DROP.format("B14", "B13"), DROP.format("B15", "B14"),
                     "depends: B12 waits for B10: shares x.py (the order the dropped dependencies held)",
                     "depends: B15 waits for B13: shares y.py (the order the dropped dependencies held)"]
    assert [b["id"] for b in backlog_checks.separate(out)] == ["B10", "B11", "B12", "B13", "B14", "B15"]


def test_a_backlog_batch_dependency_is_checked_against_its_files():
    run = {"id": "B5", "state": "running", "files": ["a.py"], "depends": []}
    out, lines = backlog_checks.prune_depends(check(bt("B1", ["a.py"], ["B5"]), bt("B2", ["b.py"], ["B5"]), backlog=frozenset({"B5"})), [run])
    assert out[0]["depends_why"] == {"B5": "shares a.py"} and out[1]["depends"] == [] and lines == [DROP.format("B2", "B5")]


def test_a_local_id_wins_over_a_backlog_id():
    out, lines = backlog_checks.prune_depends(check(bt("B1", ["a.py"]), bt("B2", ["b.py"], ["B1"]), backlog=frozenset({"B1"})),
                                  [{"id": "B1", "state": "running", "files": ["b.py"], "depends": []}])
    assert out[1]["depends"] == [] and lines == [DROP.format("B2", "B1")]


def test_prune_leaves_its_input_alone():
    bs_ = check(bt("B1", ["a.py"]), bt("B2", ["b.py"], ["B1"]))
    backlog_checks.prune_depends(bs_)
    assert bs_[1]["depends"] == ["B1"]


def test_separate_carries_the_reasons_through_a_merge():
    out, _ = backlog_checks.prune_depends(check(bt("B1", ["z.py"]), bt("B2", ["a.py", "z.py"], ["B1"]), bt("B3", ["a.py"]),
                                    bt("B4", ["q.py"], [{"id": "B3", "why": "issue #4 says after #3"}])))
    assert [(b["id"], b["depends"], b.get("depends_why")) for b in backlog_checks.separate(out)] == [
        ("B1", [], None), ("B2", ["B1"], {"B1": "shares z.py"}), ("B4", ["B2"], {"B2": "issue #4 says after #3"})]


def test_a_merge_keeps_the_first_reason_for_a_renamed_dependency():
    out, _ = backlog_checks.prune_depends(check(bt("B1", ["a.py"]), bt("B2", ["a.py"]),
                                    bt("B3", ["q.py"], [{"id": "B1", "why": "issue #3 after #1"}, {"id": "B2", "why": "issue #3 after #2"}])))
    assert [(b["id"], b["depends"], b.get("depends_why")) for b in backlog_checks.separate(out)] == [("B1", [], None), ("B3", ["B1"], {"B1": "issue #3 after #1"})]


# --- backlog_label_cut_370 ------------------------------------------------------------------------------------------

FULL = "Refuse, name the lost env and the resume command first"


def one(label, desc="trade-off"):
    o = {"label": label} if desc is None else {"label": label, "description": desc}
    return {"questions": [{"question": "Q?", "header": "H", "options": [o, {"label": "Drop", "description": "b"}]}]}


def opt(q):
    return q["questions"][0]["options"][0]


def test_a_suffixed_label_is_cut_at_a_word_and_its_full_text_leads_the_description():
    q = one(FULL + REC)
    assert backlog_checks.fit_question(q) == ['"Q?" option 1 label: 68 -> 54 characters']
    assert opt(q) == {"label": "Refuse, name the lost env and the resume" + REC, "description": FULL + ". trade-off"}
    assert backlog_checks.check_question(q) == []


def test_the_issue_labels_end_at_a_whole_word():
    for full, cut in (("Allow writes under .superlite/ and plans; name the guard file", "Allow writes under .superlite/ and plans; name"),
                      ("Try the project-package prefix first, then the plain module name", "Try the project-package prefix first, then the")):
        q = one(full + REC)
        backlog_checks.fit_question(q)
        assert opt(q) == {"label": cut + REC, "description": full + ". trade-off"}


def test_trailing_punctuation_is_dropped_and_a_cut_on_a_blank_keeps_the_last_word():
    q = one("x" * 50 + " abcdef; ghijkl")
    assert backlog_checks.fit_question(q) == ['"Q?" option 1 label: 65 -> 57 characters'] and opt(q)["label"] == "x" * 50 + " abcdef"
    q = one("w" * 30 + " " + "x" * 29 + " tail")
    assert backlog_checks.fit_question(q) == ['"Q?" option 1 label: 65 -> 60 characters'] and opt(q)["label"] == "w" * 30 + " " + "x" * 29


def test_one_long_word_is_cut_inside_it_and_still_moved():
    q = one("k" * 70 + REC)
    assert backlog_checks.fit_question(q) == ['"Q?" option 1 label: 84 -> 60 characters']
    assert opt(q) == {"label": "k" * 46 + REC, "description": "k" * 70 + ". trade-off"}


def test_description_absent_blank_or_after_a_sentence():
    full = "Keep the old v1 flag for one more minor release, then remove it in 1.6"
    cut = "Keep the old v1 flag for one more minor release, then remove"
    q = one(full, desc=None)
    assert backlog_checks.fit_question(q) == ['"Q?" option 1 label: 70 -> 60 characters'] and opt(q) == {"label": cut, "description": full}
    q = one(full, desc="  ")
    backlog_checks.fit_question(q)
    assert opt(q)["description"] == full
    q = one(full + ".", desc="  no break")
    backlog_checks.fit_question(q)
    assert opt(q) == {"label": cut, "description": full + ". no break"}


def test_a_moved_label_that_overflows_the_description_is_cut_to_200_and_named():
    q = one("k" * 70 + REC, desc="d" * 190)
    assert backlog_checks.fit_question(q) == ['"Q?" option 1 label: 84 -> 60 characters', '"Q?" option 1 description: 262 -> 200 characters']
    assert opt(q)["description"] == ("k" * 70 + ". " + "d" * 190)[:200]


def test_a_label_at_the_limit_and_a_non_string_description_stay():
    q = one("y" * 60)
    assert backlog_checks.fit_question(q) == [] and opt(q) == {"label": "y" * 60, "description": "trade-off"}
    q = one("k" * 70, desc=5)
    assert backlog_checks.fit_question(q) == ['"Q?" option 1 label: 70 -> 60 characters'] and opt(q) == {"label": "k" * 60, "description": 5}
    assert backlog_checks.check_question(q) == ["q1 options description: description 0 to 200 characters"]


def test_plan_proposals_get_the_same_word_cut():
    p = {"batches": [{"decisions": [one(FULL + REC)]}]}
    assert backlog_checks.fit_proposal(p) == ['"Q?" option 1 label: 68 -> 54 characters']
    assert opt(p["batches"][0]["decisions"][0])["description"] == FULL + ". trade-off"


def test_triage_brief_names_the_suffix_and_the_word_cut():
    t = backlog_brief.triage_brief([{"number": 1, "title": "t"}], {"repo": "r", "max_batches": 2})
    assert "option label at most 60 characters including a ` (Recommended)` suffix" in t
    assert "(a label at its last whole word, its full text moved to the front of its description)" in t


# --- backlog_park_after_1365 ----------------------------------------------------------------------------------------
# sl backlog park --after: a parked batch resumes once the batches it waits for shipped (#1365).

def data_park_after(*batches):
    return {"batches": list(batches), "skipped": [], "outside": []}


def test_park_after_links_a_parked_batch_and_keeps_its_reason():
    d = data_park_after(b("B1", ["a.py"], "parked", reason="BLOCKED: still waiting"), b("B2", ["b.py"], "running"))
    assert backlog_state.park(d, "B1", None, ["B2"]) == "B1 parked: BLOCKED: still waiting; sl backlog run resumes it once B2 shipped"
    assert d["batches"][0]["after"] == ["B2"] and d["batches"][0]["state"] == "parked"


def test_park_after_parks_a_planned_batch():
    d = data_park_after(b("B1", ["a.py"]), b("B2", ["b.py"]), b("B3", ["c.py"], "running"))
    assert backlog_state.park(d, "B1", None, ["B2", "B3", "B2"]) == "B1 parked: waits for B2 and B3; sl backlog run resumes it once B2 and B3 shipped"
    x = d["batches"][0]
    assert (x["state"], x["after"], x["parked_by"]) == ("parked", ["B2", "B3"], "main")


def test_park_without_after_drops_the_link():
    d = data_park_after(b("B1", ["a.py"], "parked", reason="r", after=["B2"]), b("B2", ["b.py"], "running"))
    assert backlog_state.park(d, "B1", "hold for Max") == "B1 parked: hold for Max; no longer waits for B2"
    assert "after" not in d["batches"][0] and d["batches"][0]["state"] == "parked"


@pytest.mark.parametrize("bid,reason,after,text", [
    ("B1", None, ["B1"], "B1 cannot wait for itself"),
    ("B1", None, ["B9"], "unknown batch B9"),
    ("B1", None, ["B4"], "B4 is already shipped"),
    ("B1", None, ["B2"], "B2 already waits for B1"),
    ("B1", None, ["B5"], "B5 already waits for B1"),
    ("B1", None, None, "reason: 1 to 200 characters, no control characters"),
    ("B1", "a\x07b", ["B3"], "reason: 1 to 200 characters, no control characters"),
    ("B3", "r", ["B1"], "B3 is running; only a planned batch can be parked"),
    ("B6", "r", None, "B6 is parked; only a planned batch can be parked"),
])
def test_refusals(bid, reason, after, text):
    d = data_park_after(b("B1", ["a.py"]), b("B2", ["b.py"], "parked", reason="r", after=["B1"]), b("B3", ["c.py"], "running"),
             b("B4", ["d.py"], "shipped"), b("B5", ["e.py"], depends=["B2"]), b("B6", ["f.py"], "parked", reason="old"))
    before = repr(d)
    with pytest.raises((ValueError, KeyError)) as e:
        backlog_state.park(d, bid, reason, after)
    assert e.value.args[0] == text and repr(d) == before


def test_startable_resumes_after_ship():
    d = data_park_after(b("B1", ["a.py"], "parked", reason="r", after=["B2"]), b("B2", ["b.py"], "running"), b("B3", ["c.py"]))
    assert backlog_state.startable(d, 3) == ["B3"] and not backlog_state.resumable(d, d["batches"][0])
    d["batches"][1]["state"] = "shipped"
    assert backlog_state.resumable(d, d["batches"][0]) and backlog_state.startable(d, 3) == ["B1", "B3"] and backlog_state.startable(d, 1) == ["B1"]
    assert not backlog_state.resumable(d, b("B7", ["x.py"], "parked", reason="r")) and not backlog_state.resumable(d, d["batches"][2])


def test_status_rows_name_the_link():
    d = data_park_after(b("B1", ["a.py"], "parked", reason="still waiting", after=["B2"]), b("B2", ["b.py"], "running"))
    row = lambda: next(x for x in backlog_state.status_lines(d) if x.startswith("B1 |"))
    assert row().endswith("| after B2; still waiting")
    d["batches"][1]["state"] = "shipped"
    assert row().endswith("| resumes next start; still waiting")


def test_skip_takes_a_dropped_batch_out_of_after():
    d = data_park_after(b("B1", ["a.py"], "parked", reason="r", after=["B2"]), b("B3", ["c.py"], "parked", reason="r", after=["B2", "B1"]), b("B2", ["b.py"]))
    backlog_state.skip_issue(d, 2)
    assert "after" not in d["batches"][0] and d["batches"][1]["after"] == ["B1"]
    assert "after" in backlog_undo.CLEARED


def test_cli_park_after(bk, capsys):
    backlog_state.update(backlog_state.path(bk.root), lambda d: d.update(batches=[b("B1", ["a.py"], "parked", reason="still waiting"), b("B2", ["b.py"], "running")]))
    assert cli(capsys, "park", "B1", "--after", "B2") == (0, "B1 parked: still waiting; sl backlog run resumes it once B2 shipped\n")
    assert cli(capsys, "park", "B1", "--after", "B9") == (2, "refused: unknown batch B9\n")
    assert cli(capsys, "park", "B2", "--reason", "x") == (2, "refused: B2 is running; only a planned batch can be parked\n")


def test_start_with_room_wait_leaves_the_cap_to_backlog_run(bk, monkeypatch):
    seen = []
    monkeypatch.setitem(sys.modules, "superlite.backlog.run", types.SimpleNamespace(main=lambda argv: seen.append(argv) or 0))
    assert backlog.main(["start", "B1", "--room-wait", "600"]) == 0 and backlog.main(["start", "B1", "--room-wait=600"]) == 0
    assert seen == [["start", "B1", "--room-wait", "600"], ["start", "B1", "--room-wait=600"]]


# --- backlog_park_bg_1704 -------------------------------------------------------------------------------------------

CMD_PARK_BG = ["council run --stage plan"]


@pytest.fixture
def bg(bk_answer_stamp, monkeypatch):
    box = types.SimpleNamespace(cmds=list(CMD_PARK_BG), exc=None)

    def bg_commands(pane_id):
        bk_answer_stamp.calls.append(("bg", pane_id))
        if box.exc:
            raise box.exc
        return list(box.cmds)
    monkeypatch.setitem(sys.modules, "superlite.fleet.waits", types.SimpleNamespace(bg_commands=bg_commands))
    return box


def workers(bk, rec):
    bk.fleets[str(bk.sd)] = {"workers": {"W1": rec}}


def test_bg_at_park_examples(bk_answer_stamp, bg):
    workers(bk_answer_stamp, {"pane_id": "p1"})
    assert backlog_run._bg_at_park(bk_answer_stamp.sd, "W1") == CMD_PARK_BG
    workers(bk_answer_stamp, {"pane_id": "p1", "machine": "mxn"})
    assert backlog_run._bg_at_park(bk_answer_stamp.sd, "W1") == []
    workers(bk_answer_stamp, {"pane_id": "p1", "backend": "t3"})
    assert backlog_run._bg_at_park(bk_answer_stamp.sd, "W1") == []
    workers(bk_answer_stamp, {})
    assert backlog_run._bg_at_park(bk_answer_stamp.sd, "W1") == []
    assert backlog_run._bg_at_park(bk_answer_stamp.sd, "W9") == []


def test_bg_line_example():
    assert backlog_run.BG_LINE.format(cmds="`council run --stage plan`") == (
        "- Background commands seen running before the park stopped the lead (each cut to 80 characters; the stop killed them): "
        "`council run --stage plan`. Check each one's state and output before you rerun any.")


def test_capture_before_stop(bk_answer_stamp, bg, capsys):
    running(bk_answer_stamp); workers(bk_answer_stamp, {"pane_id": "p1"}); bk_answer_stamp.stops["W1"] = {"t": 2000, "last": "Status: BLOCKED stuck"}
    run(capsys, "wait", "--timeout", "0")
    kinds = [c[0] for c in bk_answer_stamp.calls]
    assert kinds.index("bg") < kinds.index("stop")


def test_pane_gone_park_records_nothing(bk_answer_stamp, bg, capsys):
    running(bk_answer_stamp); workers(bk_answer_stamp, {"pane_id": "p1"}); bk_answer_stamp.stops.clear(); bk_answer_stamp.states.clear()
    assert run(capsys, "wait", "--timeout", "0")[1] == "B1 parked: lead pane gone\n"
    assert not [c for c in bk_answer_stamp.calls if c[0] == "bg"] and "bg_at_park" not in get(bk_answer_stamp, "B1")


def test_capture_error_is_empty(bk_answer_stamp, bg, capsys):
    bg.exc = OSError("boom")
    running(bk_answer_stamp); workers(bk_answer_stamp, {"pane_id": "p1"}); bk_answer_stamp.stops["W1"] = {"t": 2000, "last": "Status: BLOCKED stuck"}
    assert backlog_run._bg_at_park(bk_answer_stamp.sd, "W1") == []
    assert run(capsys, "wait", "--timeout", "0")[1] == "B1 parked: Status: BLOCKED stuck\n"
    assert get(bk_answer_stamp, "B1")["state"] == "parked" and "bg_at_park" not in get(bk_answer_stamp, "B1")


def test_park_records_bg_commands(bk_answer_stamp, bg, capsys):
    running(bk_answer_stamp); workers(bk_answer_stamp, {"pane_id": "p1"}); bk_answer_stamp.stops["W1"] = {"t": 2000, "last": "Status: BLOCKED stuck"}
    run(capsys, "wait", "--timeout", "0")
    assert get(bk_answer_stamp, "B1")["bg_at_park"] == CMD_PARK_BG


def test_park_without_bg_drops_key(bk_answer_stamp, bg, capsys):
    running(bk_answer_stamp, bg_at_park=["old"]); workers(bk_answer_stamp, {"pane_id": "p1"}); bg.cmds = []
    bk_answer_stamp.stops["W1"] = {"t": 2000, "last": "Status: BLOCKED stuck"}
    run(capsys, "wait", "--timeout", "0")
    assert get(bk_answer_stamp, "B1")["state"] == "parked" and "bg_at_park" not in get(bk_answer_stamp, "B1")


def test_self_parked_lead_recorded(bk_answer_stamp, bg, capsys):
    wt = bk_answer_stamp.root / ".claude" / "worktrees" / "superlite-b1-t"; (wt / ".superlite").mkdir(parents=True, exist_ok=True)
    put(bk_answer_stamp, b("B1", ["a.py"], "parked", reason="stuck", lead="W1", agent="sl-m-W1", worktree=str(wt)))
    bk_answer_stamp.states["sl-m-W1"] = "working"; workers(bk_answer_stamp, {"pane_id": "p1"})
    run(capsys, "wait", "--timeout", "0")
    kinds = [c[0] for c in bk_answer_stamp.calls]
    assert get(bk_answer_stamp, "B1")["bg_at_park"] == CMD_PARK_BG and kinds.index("bg") < kinds.index("stop")


def test_resume_brief_lists_bg(bk_answer_stamp, tmp_path, monkeypatch):
    wt = tmp_path / "wt"; (wt / ".superlite").mkdir(parents=True)
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd: (0, ""))
    batch = {"lead": "W1", "reason": "stuck", "bg_at_park": ["council run --stage plan", "sl run_tests --full"]}
    out = backlog_run._resume_state(batch, wt, "superlite/b1-t")
    assert backlog_run.BG_LINE.format(cmds="`council run --stage plan`; `sl run_tests --full`") in out
    assert not [x for x in backlog_run._resume_state({"lead": "W1", "reason": "stuck"}, wt, "br") if "Background commands" in x]


def test_resume_brief_cuts_each_command_to_80(tmp_path, monkeypatch):
    wt = tmp_path / "wt"; (wt / ".superlite").mkdir(parents=True)
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd: (0, ""))
    out = backlog_run._resume_state({"lead": "W1", "reason": "stuck", "bg_at_park": ["a" * 100, "b" * 100]}, wt, "br")
    assert backlog_run.BG_LINE.format(cmds=f"`{'a' * 80}`; `{'b' * 80}`") in out


# --- backlog_parked_1313 --------------------------------------------------------------------------------------------
# backlog run/wait name each parked batch and the way back (#1313).

def park(bk, *batches):
    put(bk, *batches)
    return backlog_state.path(bk.root)


def test_parked_lines(bk_answer_stamp):
    p = park(bk_answer_stamp, b("B65", ["a.py"], "parked", reason="idle 12 min after an idle re-prompt"),
             b("B2", ["b.py"], "parked", reason="line one\nline two"),
             b("B3", ["c.py"], "parked", reason="x" * 300),
             b("B4", ["d.py"], "parked", reason="stuck; sl backlog start B4 resumes it"))
    ls = backlog_run.parked_lines(p)
    assert ls[0] == "B65 is parked: idle 12 min after an idle re-prompt; sl backlog start B65 resumes it"
    assert ls[1] == "B2 is parked: line one line two; sl backlog start B2 resumes it"
    assert ls[2].endswith("; sl backlog start B3 resumes it") and len(ls[2]) < 400
    assert ls[3] == "B4 is parked: stuck; sl backlog start B4 resumes it"
    assert backlog_run.parked_lines(p, skip=("B65",))[0].startswith("B2 ")


def test_wait_no_running_names_parked(bk_answer_stamp, capsys):
    park(bk_answer_stamp, b("B65", ["a.py"], "parked", reason="tui red"))
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert out.splitlines() == ["no running batch", "B65 is parked: tui red; sl backlog start B65 resumes it"]


def test_run_no_running_names_parked(bk_answer_stamp, capsys):
    park(bk_answer_stamp, b("B65", ["a.py"], "parked", reason="tui red"))
    rc, out = run(capsys, "run", "--timeout", "0")
    assert out.splitlines()[-2:] == ["no running batch", "B65 is parked: tui red; sl backlog start B65 resumes it"]


def test_idle_text_names_finish():
    t = backlog_run.IDLE.format(minutes=12, bid="B7")
    assert "12 min" in t and "Status:" in t and "sl finish --plan .superlite" in t and "sl backlog ship B7 lock" in t


def test_parked_lines_annotation():
    import inspect
    assert inspect.signature(backlog_run.parked_lines).return_annotation in (list[str], "list[str]")


# --- backlog_parked_decide_1073 -------------------------------------------------------------------------------------

QT = "B2: Keep the v1 API?"


def _set_parked_decide(bk, *batches):
    backlog_state.update(backlog_state.path(bk.root), lambda d: d.update({"batches": list(batches), "approved_ship": {"by": "AskUserQuestion", "time": "t"}}))


def _parked(**kw):
    return batch("B2", ["a.py"], "parked", questions=1, decisions=[Q], **kw)


def test_open_questions_list_a_parked_batch():
    d = {"batches": [_parked()], "approved_ship": {"by": "AskUserQuestion", "time": "t"}}
    assert [q["question"] for q in backlog_state.open_questions(d)] == [QT]


def test_open_questions_skip_running_and_shipped():
    bs_ = [batch("B3", ["a.py"], s, questions=1, decisions=[Q]) for s in ("running", "shipped")]
    assert backlog_state.open_questions({"batches": bs_, "approved_ship": {"by": "x", "time": "t"}}) == []


def test_decide_file_answers_a_parked_batch(bk, capsys, tmp_path):
    _set_parked_decide(bk, _parked())
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"answers": {QT: "Drop"}, "by": "user"}))
    rc, out = cli(capsys, "decide", "--file", str(f))
    b = backlog_state.batch(backlog_state.load(backlog_state.path(bk.root)), "B2")
    assert rc == 0, out
    assert b["answers"]["Keep the v1 API?"] == "Drop" and backlog_state._unanswered(b) == [] and b["state"] == "parked"


def test_decide_print_lists_a_parked_batch(bk, capsys):
    _set_parked_decide(bk, _parked())
    rc, out = cli(capsys, "decide", "--print")
    assert rc == 0 and QT in [q["question"] for q in json.loads(out)["questions"]]


def test_decide_print_batch_falls_back_to_plan_questions(bk, capsys):
    _set_parked_decide(bk, _parked())
    rc, out = cli(capsys, "decide", "--print", "--batch", "B2")
    assert rc == 0 and json.loads(out)["questions"][0]["question"] == QT


def test_decide_print_batch_prefers_question_json(bk, capsys, tmp_path):
    wt = tmp_path / "wt"
    (wt / ".superlite").mkdir(parents=True)
    q = {"questions": [{**Q["questions"][0], "question": "Own lead question?"}]}
    (wt / ".superlite" / "question.json").write_text(json.dumps(q))
    _set_parked_decide(bk, _parked(worktree=str(wt)))
    rc, out = cli(capsys, "decide", "--print", "--batch", "B2")
    assert rc == 0 and [x["question"] for x in json.loads(out)["questions"]] == ["Own lead question?"]


def test_decide_print_batch_without_questions(bk, capsys):
    _set_parked_decide(bk, batch("B2", ["a.py"], "parked"))
    assert cli(capsys, "decide", "--print", "--batch", "B2") == (0, "B2 has no open question\n")


def test_decide_print_batch_prefix_does_not_match_b10(bk, capsys):
    _set_parked_decide(bk, batch("B1", ["a.py"], "parked"), batch("B10", ["b.py"], "parked", questions=1, decisions=[Q]))
    assert cli(capsys, "decide", "--print", "--batch", "B1") == (0, "B1 has no open question\n")


# --- backlog_question_cut_297 ---------------------------------------------------------------------------------------

LONG = "Keep the old API " + "x" * 330 + "?"
NOTE = f'"{LONG[:60]}" question: 348 -> 300 characters'


def opts():
    return [{"label": "Keep (Recommended)", "description": "a"}, {"label": "Drop", "description": "b"}]


def prop(*texts):
    return {"batches": [{"id": "B1", "topic": "t", "issues": [1], "files": ["a.py"], "depends": [],
                         "decisions": [{"questions": [{"question": t, "header": "H", "options": opts()} for t in texts]}]}]}


def qs(p):
    return p["batches"][0]["decisions"][0]["questions"]


def test_plan_cuts_a_question_over_300_and_names_the_cut():
    p = prop(LONG)
    assert len(LONG) == 348 and backlog_checks.fit_proposal(p) == [NOTE]
    assert qs(p)[0]["question"] == LONG[:300]
    batches, errs = backlog_checks.check_proposal(p, {1})
    assert errs == [] and batches[0]["decisions"][0]["questions"][0]["question"] == LONG[:300]


def test_a_question_of_300_is_untouched():
    p = prop("q" * 300)
    assert backlog_checks.fit_proposal(p) == [] and qs(p)[0]["question"] == "q" * 300


def test_question_cut_drops_trailing_blanks_and_never_leaves_nothing():
    p = prop("a" * 298 + "   tail", " " * 301)
    assert backlog_checks.fit_proposal(p) == ['"' + "a" * 60 + '" question: 305 -> 298 characters']
    assert qs(p)[0]["question"] == "a" * 298 and qs(p)[1]["question"] == " " * 301
    assert "B1 decision 1: q2 question: 1 to 300 characters" in backlog_checks.check_proposal(p, {1})[1]


def test_two_questions_equal_after_the_cut_still_reject():
    p = prop("q" * 310, "q" * 320)
    assert len(backlog_checks.fit_proposal(p)) == 2
    assert "B1 decision 1: q2 question: duplicate" in backlog_checks.check_proposal(p, {1})[1]


def test_the_question_note_comes_before_the_header_note():
    p = prop(LONG)
    qs(p)[0]["header"] = "Dependencies!"
    assert backlog_checks.fit_proposal(p) == [NOTE, f'"{LONG[:60]}" header: 13 -> 12 characters']


def test_a_lead_question_keeps_its_text_unless_asked():
    q = {"questions": [{"question": LONG, "header": "H", "options": opts()}]}
    assert backlog_checks.fit_question(q) == [] and q["questions"][0]["question"] == LONG
    c = copy.deepcopy(q)
    assert backlog_checks.fit_question(c, question=True) == [NOTE] and c["questions"][0]["question"] == LONG[:300]


def test_plan_stores_the_cut_question_and_decide_asks_it(bk, capsys, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    bk.batches = [{**BATCH, "decisions": [{"questions": [{"question": LONG, "header": "API", "options": opts()}]}]}]
    rc, out = cli(capsys, "plan")
    assert rc == 0 and out.endswith(f"shortened: {NOTE}\n")
    assert load(bk)["batches"][0]["decisions"][0]["questions"][0]["question"] == LONG[:300]
    asked = [q["question"] for q in json.loads(cli(capsys, "decide", "--print")[1])["questions"]]
    assert f"B1: {LONG[:300]}" in asked


# --- backlog_question_fit -------------------------------------------------------------------------------------------

def test_fit_question_cuts_header_label_description():
    q = {"questions": [{"question": "Keep the v1 API?", "header": "Compatibility",
                        "options": [{"label": "k" * 70 + " (Recommended)", "description": "x"},
                                    {"label": "Drop", "description": "y" * 250}]}]}
    assert backlog_checks.fit_question(q) == ['"Keep the v1 API?" header: 13 -> 12 characters',
                                  '"Keep the v1 API?" option 1 label: 84 -> 60 characters',
                                  '"Keep the v1 API?" option 2 description: 250 -> 200 characters']
    assert q["questions"][0]["options"][0]["label"] == "k" * 46 + " (Recommended)"
    assert backlog_checks.check_question(q) == []


def test_fit_question_cuts_a_bare_question_in_place():
    q = {"question": "Q?", "header": "Dependencies!", "options": opts()}
    assert backlog_checks.fit_question(q) == ['"Q?" header: 13 -> 12 characters']
    assert q["header"] == "Dependencies"


def test_fit_question_never_cuts_the_question():
    q = {"questions": [{"question": "a" * 301, "header": "H", "options": opts()}]}
    assert backlog_checks.fit_question(q) == []
    assert q["questions"][0]["question"] == "a" * 301
    assert "q1 question: 1 to 300 characters" in " ".join(backlog_checks.check_question(q))


def test_fit_question_ignores_other_shapes():
    for v in (None, [], "x", {"questions": "x"}, {"questions": [None, {"header": 5, "options": "x"}]}):
        assert backlog_checks.fit_question(v) == []


def test_fit_proposal_is_fit_question_per_decision():
    def d(a, b):
        return {"header": "x", "questions": [{"question": a, "header": "Compatibility", "options": opts()},
                                             {"question": b, "header": "Compatibility", "options": opts()}]}
    d1, d2 = d("One?", "Two?"), d("Three?", "Four?")
    p = {"batches": [{"decisions": [copy.deepcopy(d1)]}, {"decisions": [copy.deepcopy(d2)]}]}
    expect = backlog_checks.fit_question(copy.deepcopy(d1)) + backlog_checks.fit_question(copy.deepcopy(d2))
    assert expect and backlog_checks.fit_proposal(p) == expect


def test_cut_lines_prefix_and_cap():
    assert backlog_checks.cut_lines(['"Q?" header: 13 -> 12 characters'], "B1 ") == ['B1 shortened: "Q?" header: 13 -> 12 characters']
    assert backlog_checks.cut_lines([f"n{i}" for i in range(7)]) == [f"shortened: n{i}" for i in range(5)] + ["shortened: 2 more"]
    assert backlog_checks.cut_lines([]) == []
    assert backlog_checks.cut_lines(list("abcde")) == [f"shortened: {c}" for c in "abcde"]


# --- backlog_skip_parked_506 ----------------------------------------------------------------------------------------

@pytest.fixture
def sk(bk, monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    ns = types.SimpleNamespace(stops=[], rels=[], stop_exc=None, bk=bk)
    def stop(sd, ids=None, **kw):
        if ns.stop_exc:
            raise ns.stop_exc
        ns.stops.append((sd, ids))
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=stop))
    monkeypatch.setitem(sys.modules, "superlite.gitops.ship_lock", types.SimpleNamespace(lock_path=ship_lock.lock_path, release=lambda p, b: ns.rels.append((p, b))))
    return ns


def park_skip_parked(sk, issues):
    def up(d):
        d["repo"] = "o/r"
        d["batches"] = [{"id": "B2", "state": "parked", "issues": issues, "files": [], "depends": [], "decisions": [], "worktree": "/w/b2", "lead": "W4"}]
    bs.update(bs.path(sk.bk.root), up)


def test_skip_parked_cli(sk, capsys):
    park_skip_parked(sk, [2, 5])
    assert cli(capsys, "skip", "2") == (0, "skipped #2 (B2 keeps #5)\n")
    assert sk.stops == [] and sk.rels == []


def test_skip_parked_last_stops_lead(sk, capsys):
    park_skip_parked(sk, [5])
    assert cli(capsys, "skip", "5") == (0, "skipped #5 (B2 dropped; its worktree /w/b2 stays)\nB2 lead W4 stopped\n")
    assert sk.stops == [(sk.bk.root / ".superlite", ["W4"])]
    assert sk.rels == [(ship_lock.lock_path("o/r"), "B2")]


def test_skip_stop_failure_reported(sk, capsys):
    park_skip_parked(sk, [5])
    sk.stop_exc = RuntimeError("no such worker")
    assert cli(capsys, "skip", "5") == (0, "skipped #5 (B2 dropped; its worktree /w/b2 stays)\nB2 lead W4 not stopped: no such worker; sl fleet stop W4\n")


def test_skip_running_refused_cli(sk, capsys):
    def up(d):
        d["batches"] = [{"id": "B1", "state": "running", "issues": [1], "files": [], "depends": [], "decisions": []}]
    bs.update(bs.path(sk.bk.root), up)
    assert cli(capsys, "skip", "1") == (2, "refused: #1 is in B1, which is running\n")


# --- backlog_state --------------------------------------------------------------------------------------------------

def data(*batches, **kw):
    return {**backlog_state.default(), "repo": "o/r", "batches": list(batches), **kw}


def test_main_root_load_update_and_batch(tmp_path):
    m = tmp_path / "m"; m.mkdir()
    git = lambda *a: subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", *a], cwd=m, check=True, capture_output=True)
    git("init", "-q"); git("commit", "-q", "--allow-empty", "-m", "x"); git("worktree", "add", "-q", "-b", "l", str(tmp_path / "wt"))
    assert backlog_state.main_root(tmp_path / "wt") == m.resolve() == backlog_state.main_root(m)
    with pytest.raises(RuntimeError, match="not in a git repository"):
        backlog_state.main_root(tmp_path)
    p = backlog_state.path(m); assert p == m / ".superlite" / "backlog.json"
    assert backlog_state.load(p) == backlog_state.default() == {"version": 1, "repo": "", "approved_ship": None, "titles": {}, "outside": [], "admitted": [], "skipped": [], "batches": []}
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda i: backlog_state.update(p, lambda d: d["admitted"].append(i)), range(40)))
    assert sorted(backlog_state.load(p)["admitted"]) == list(range(40)) and backlog_state.update(p, lambda d: "ok") == "ok"
    with pytest.raises(KeyError, match="unknown batch B9"):
        backlog_state.batch(backlog_state.load(p), "B9")
    p.write_text("{broken"); assert backlog_state.load(p) == backlog_state.default()


def test_startable_respects_cap_clash_depends_and_decisions():
    d = data(b("B1", ["a.py"], "running"), b("B2", ["a.py"]), b("B3", ["c.py"]), b("B4", ["d.py"], depends=["B1"]), b("B5", ["e.py"], decisions=[Q]), b("B6", ["f.py"]))
    assert backlog_state.startable(d, 2) == ["B3"] and backlog_state.startable(d, 3) == ["B3", "B6"]
    d["batches"][4]["answers"] = {"Keep the v1 API?": "Drop"}; d["batches"][0]["state"] = "shipped"
    assert backlog_state.startable(d, 9) == ["B2", "B3", "B4", "B5", "B6"]


def test_questions_and_answers():
    d = data(b("B2", ["a.py"], decisions=[Q]), outside=[{"number": 7, "title": "Add\nX", "author": "eve"}, {"number": 8, "title": "Y", "author": "mal"}])
    a7, a8 = "Admit outside issue #7 (Add X, by eve) into the backlog?", "Admit outside issue #8 (Y, by mal) into the backlog?"
    qs = backlog_state.open_questions(d)
    assert [q["question"] for q in qs] == [a7, a8, "B2: Keep the v1 API?", backlog_state.SHIP_Q] and backlog_state.open_questions(data()) == []
    assert [o["label"] for o in qs[3]["options"]] == ["Approve shipping (Recommended)", "Not yet"] and (qs[0]["header"], qs[2]["header"]) == ("#7", "API")
    assert backlog_state.answer(d, {backlog_state.SHIP_Q: "sure"}, "AskUserQuestion", "T") == ["ship: answer must be Approve shipping or Not yet"]
    errs = backlog_state.answer(d, {backlog_state.SHIP_Q: "Approve shipping", a7: "Admit", a8: "Skip", "B2: Keep the v1 API?": "Drop, and log it", "B9: x?": "y"}, "AskUserQuestion", "T")
    assert errs == ["no open question: B9: x?"] and d["approved_ship"] == {"by": "AskUserQuestion", "time": "T"}
    assert (d["admitted"], d["skipped"], d["batches"][0]["answers"]) == ([7], [8], {"Keep the v1 API?": "Drop, and log it"}) and backlog_state.open_questions(d) == []


def test_status_lines_one_screen():
    d = data(b("B1", ["a.py"], "shipped", pr=201, version="1.5.8", lead="W1"), b("B2", ["b.py"], "needs_decision", lead="W2"),
             b("B3", ["c.py"], depends=["B2"]), b("B4", ["d.py"], "parked", reason="tui layer red"), approved_ship=APPROVED)
    assert backlog_state.status_lines(d) == ["backlog o/r: 4 batches, 0 running, 1 needs_decision, 1 parked, 1 shipped, ship approved (AskUserQuestion 2026-11-05T10:00:00Z)",
        "batch | issues | state | lead | PR | next", "B1 | #1 | shipped | W1 | #201 | 1.5.8",
        "B2 | #2 | needs_decision | W2 | - | sl backlog decide --print --batch B2", "B3 | #3 | planned | - | - | waits B2",
        "B4 | #4 | parked | - | - | tui layer red"]
    assert backlog_state.status_lines(backlog_state.default()) == ["backlog: 0 batches, 0 running, 0 shipped, ship not approved"]
    assert backlog_state.status_lines(data(b("B1", ["a.py"], decisions=[Q])))[-2:] == ["B1 | #1 | planned | - | - | decide", "questions: 2 open (sl backlog decide --print)"]


def test_skip_issue_drops_it_and_an_emptied_batch():
    d = data(b("B1", ["a.py"], issues=[1, 7]), b("B2", ["b.py"], depends=["B1"]), b("B3", ["c.py"], depends=["B2"]))
    assert backlog_state.skip_issue(d, 1) == "skipped #1 (B1 keeps #7)" and d["batches"][0]["issues"] == [7]
    assert backlog_state.skip_issue(d, 7) == "skipped #7 (B1 dropped)" and [x["id"] for x in d["batches"]] == ["B2", "B3"]
    assert d["batches"][0]["depends"] == [] and d["batches"][1]["depends"] == ["B2"]
    d["outside"] = [{"number": 9, "title": "x", "author": "eve"}]
    assert backlog_state.skip_issue(d, 9) == "skipped #9 (in no batch)" and d["outside"] == []
    backlog_state.skip_issue(d, 9)
    assert d["skipped"] == [1, 7, 9]


def test_skip_and_park_refuse_started_batches():
    d = data(b("B1", ["a.py"], "running"), b("B2", ["b.py"], "parked", worktree="/w/b2", reason="tui red"), b("B3", ["c.py"]))
    with pytest.raises(ValueError, match="#1 is in B1, which is running"):
        backlog_state.skip_issue(d, 1)
    assert backlog_state.skip_issue(d, 2).startswith("skipped #2 (B2 dropped")
    with pytest.raises(ValueError, match="B1 is running; only a planned batch can be parked"):
        backlog_state.park(d, "B1", "hold")
    for bad in ("", "x" * 201, "a\x1bb"):
        with pytest.raises(ValueError, match="reason: 1 to 200 characters, no control characters"):
            backlog_state.park(d, "B3", bad)
    with pytest.raises(KeyError):
        backlog_state.park(d, "B9", "hold")
    assert d["skipped"] == [2] and d["batches"][1]["state"] == "planned"


def test_park_holds_a_planned_batch_from_plain_start():
    d = data(b("B1", ["a.py"]), b("B2", ["b.py"]))
    assert backlog_state.park(d, "B1", "umbrella: run acceptance") == "B1 parked: umbrella: run acceptance"
    x = d["batches"][0]
    assert (x["state"], x["reason"], x["parked_by"]) == ("parked", "umbrella: run acceptance", "main")
    assert backlog_state.startable(d, 2) == ["B2"] and "B1 | #1 | parked | - | - | umbrella: run acceptance" in backlog_state.status_lines(d)
    assert backlog_state.skip_issue(d, 1) == "skipped #1 (B1 dropped)"


def test_status_names_issues_a_shipped_batch_left_open():
    d = data(b("B1", ["a.py"], "shipped", pr=201, version="1.5.8", lead="W1", open_issues=[1, 9]), approved_ship=APPROVED)
    assert backlog_state.status_lines(d)[-1] == "B1 | #1 | shipped | W1 | #201 | 1.5.8 OPEN #1 #9"


# --- backlog_state_b89 ----------------------------------------------------------------------------------------------

def test_skip_parked_keeps_the_rest():
    d = data(b("B2", ["b.py"], "parked", worktree="/w/b2", issues=[2, 5]))
    assert backlog_state.skip_issue(d, 2) == "skipped #2 (B2 keeps #5)"
    assert d["batches"][0]["state"] == "parked" and d["batches"][0]["issues"] == [5] and 2 in d["skipped"]


def test_skip_parked_last_issue_drops_it():
    d = data(b("B2", ["b.py"], "parked", worktree="/w/b2", issues=[5]), b("B3", ["c.py"], depends=["B2"]))
    assert backlog_state.skip_issue(d, 5) == "skipped #5 (B2 dropped; its worktree /w/b2 stays)"
    assert [x["id"] for x in d["batches"]] == ["B3"] and d["batches"][0]["depends"] == []


def test_skip_parked_without_worktree_unchanged():
    d = data(b("B2", ["b.py"], "parked", issues=[5]))
    assert backlog_state.skip_issue(d, 5) == "skipped #5 (B2 dropped)"


def test_skip_running_and_needs_decision_refused():
    d = data(b("B1", ["a.py"], "running"), b("B2", ["b.py"], "needs_decision"))
    for n, msg in ((1, "#1 is in B1, which is running"), (2, "#2 is in B2, which is needs_decision")):
        with pytest.raises(ValueError, match=msg):
            backlog_state.skip_issue(d, n)


def test_read_note_cleans(tmp_path):
    p = tmp_path / "n.md"
    p.write_bytes(b"Use uv.\r\nNo emojis.\x07  \n\n")
    assert backlog_state.read_note(str(p)) == "Use uv.\nNo emojis."
    p.write_bytes(b"\xef\xbb\xbfUse uv.\r\nNo emojis.\x07  \n\n")
    assert backlog_state.read_note(str(p)) == "Use uv.\nNo emojis."
    p.write_bytes(b"a\n\tx")
    assert backlog_state.read_note(str(p)) == "a\n\tx"


def test_read_note_errors(tmp_path):
    p = tmp_path / "n.md"
    with pytest.raises(ValueError, match="^--note .* unreadable: "):
        backlog_state.read_note(str(p))
    p.write_bytes(b"\xff\xfe\xfa")
    with pytest.raises(ValueError, match="^--note .* unreadable: "):
        backlog_state.read_note(str(p))
    p.write_text("x" * 2001)
    with pytest.raises(ValueError, match="2001 characters, at most 2000") as e:
        backlog_state.read_note(str(p))
    assert str(e.value).startswith(f"--note {p}: ")
    p.write_text("x" * 2000)
    assert backlog_state.read_note(str(p)) == "x" * 2000


def test_set_note_stores_and_clears():
    d = data()
    assert backlog_state.set_note(d, "Use uv.\nNo emojis.", "/m/rules.md", "2026-11-10T22:00:00Z") == \
        "note: stored from /m/rules.md (2 lines, 18 of 2000 characters); every lead brief from now on carries it"
    assert d["note"] == {"text": "Use uv.\nNo emojis.", "file": "/m/rules.md", "time": "2026-11-10T22:00:00Z"}
    assert "(1 line, 3 of 2000 characters)" in backlog_state.set_note(d, "one", "/m/o.md", "T")
    assert backlog_state.set_note(d, "", "/m/empty.md", "T") == "note: cleared; lead briefs carry no note"
    assert "note" not in d
    assert backlog_state.set_note(d, "", "/m/empty.md", "T") == "note: cleared; lead briefs carry no note"


def test_status_shows_note():
    note = {"text": "a\nb", "file": "/m/rules.md", "time": "T"}
    line = ("note: 2 lines (3 of 2000 characters) from /m/rules.md (T) go into every lead brief "
            "(sl backlog note FILE replaces it, an empty file clears it)")
    assert backlog_state.note_line({"note": note}) == line
    assert backlog_state.note_line({}) is None and backlog_state.note_line({"note": {"text": 5}}) is None
    assert backlog_state.status_lines(data(note=note))[-1] == line
    d = data(b("B1", ["a.py"], "needs_decision", questions=1, decisions=[Q]), note=note)
    lines = backlog_state.status_lines(d)
    if any(x.startswith("questions:") for x in lines):
        assert lines[-2] == line and lines[-1].startswith("questions:")
    else:
        assert lines[-1] == line


def test_skip_issue_signature_takes_int_or_str():
    import inspect
    ann = inspect.signature(backlog_state.skip_issue).parameters["n"].annotation
    assert "str" in str(ann) and "int" in str(ann)


def test_skip_shipped_refused_and_batch_kept():
    d = data(b("B1", ["a.py"], "shipped", issues=[1]), b("B2", ["b.py"], depends=["B1"]))
    with pytest.raises(ValueError, match="#1 is in B1, which is shipped"):
        backlog_state.skip_issue(d, 1)
    assert [x["id"] for x in d["batches"]] == ["B1", "B2"] and d["batches"][1]["depends"] == ["B1"]
    assert 1 not in d["skipped"]


# --- backlog_state_b90 ----------------------------------------------------------------------------------------------

BAD = 'by: "user", "main" or a {question: "user"|"main"} map'
SHIP_MAIN = ("ship: main cannot rule the ship approval; ask the user, or record an approval the user's prompt gave "
             "with sl backlog decide --approve-ship --source prompt")
KQ = "B2: Keep the v1 API?"


def test_answer_by_examples():
    assert backlog_checks.answer_by({"by": "user"}, {"A?": "x"}) == ({"A?": "user"}, "")
    assert backlog_checks.answer_by({"by": "main"}, {"A?": "x", "B?": "y"}) == ({"A?": "main", "B?": "main"}, "")
    assert backlog_checks.answer_by({"by": {"B?": "main", "A?": "user"}}, {"A?": "x", "B?": "y"}) == ({"A?": "user", "B?": "main"}, "")
    assert backlog_checks.answer_by({"by": "bot"}, {"A?": "x"}) == ({}, BAD)
    assert backlog_checks.answer_by({"by": {"C?": "main"}}, {"A?": "x"}) == ({}, "by: no answer for C?")
    assert backlog_checks.answer_by({"by": ["main"]}, {"A?": "x"}) == ({}, BAD)
    assert backlog_checks.answer_by({"by": {"A?": "admin"}}, {"A?": "x"}) == ({}, BAD)


def test_ship_question_last_and_recommended():
    d = data(b("B2", ["a.py"], decisions=[Q]), outside=[{"number": 7, "title": "X", "author": "eve"}])
    qs = backlog_state.open_questions(d)
    assert [q["question"] for q in qs][1:] == ["B2: Keep the v1 API?", backlog_state.SHIP_Q]
    assert qs[0]["question"].startswith("Admit outside issue #7")
    ship = qs[-1]
    assert [o["label"] for o in ship["options"]] == ["Approve shipping (Recommended)", "Not yet"]
    assert ship["options"][0]["description"] == "one yes for every batch of this plan round; a new plan asks again"
    assert ship["options"][1]["description"] == "leads stop before ship"


def test_answer_records_who_answered():
    d = data(b("B2", ["a.py"], decisions=[Q]))
    assert backlog_state.answer(d, {backlog_state.SHIP_Q: "Approve shipping (Recommended)"}, {backlog_state.SHIP_Q: "user"}, "T") == []
    assert d["approved_ship"] == {"by": "AskUserQuestion", "time": "T"}
    d = data(b("B2", ["a.py"], decisions=[Q]))
    assert backlog_state.answer(d, {backlog_state.SHIP_Q: "Approve shipping"}, {backlog_state.SHIP_Q: "main"}, "T") == [SHIP_MAIN]
    assert d["approved_ship"] is None
    assert backlog_state.answer(d, {KQ: "Drop"}, {KQ: "main"}, "T") == []
    assert d["batches"][0]["answers"] == {"Keep the v1 API?": "Drop"}
    assert d["batches"][0]["answered_by"] == {"Keep the v1 API?": "main"}
    d = data(b("B2", ["a.py"], decisions=[Q]))
    assert backlog_state.answer(d, {backlog_state.SHIP_Q: "Approve shipping", KQ: "Drop"}, "AskUserQuestion", "T") == []
    assert d["batches"][0]["answered_by"] == {"Keep the v1 API?": "user"}
    assert d["approved_ship"] == {"by": "AskUserQuestion", "time": "T"}


def test_approve_ship_prompt():
    d = data(b("B1", ["a.py"]))
    assert backlog_state.approve_ship(d, "prompt", "T") == "ship approved (prompt T): every batch of this plan round may ship"
    assert d["approved_ship"] == {"by": "prompt", "time": "T"}
    d["approved_ship"] = {"by": "AskUserQuestion", "time": "T0"}
    assert backlog_state.approve_ship(d, "prompt", "T") == "ship already approved (AskUserQuestion T0)"
    assert d["approved_ship"] == {"by": "AskUserQuestion", "time": "T0"}
    with pytest.raises(ValueError, match=r"--source: only prompt \(an AskUserQuestion answer goes through decide --file\)"):
        backlog_state.approve_ship(data(b("B1", ["a.py"])), "user", "T")
    with pytest.raises(ValueError, match="no batch planned: run sl backlog plan first"):
        backlog_state.approve_ship(data(), "prompt", "T")


def test_status_shipped_counts():
    d = data(b("B3", ["c.py"], "shipped", version="1.5.9", followups=["a", "b"], undone=["c"], open_issues=[6]))
    assert [x for x in backlog_state.status_lines(d) if x.startswith("B3 ")][0].endswith("| 1.5.9 followups=2 undone=1 OPEN #6")
    d = data(b("B3", ["c.py"], "shipped", version="1.5.9"))
    assert [x for x in backlog_state.status_lines(d) if x.startswith("B3 ")][0].endswith("| 1.5.9")


# --- backlog_state_left_out -----------------------------------------------------------------------------------------

OUT = [{"number": 3, "title": "Three", "author": "eve"},
       {"number": 5, "title": "Five", "reason": "not planned (cap)"},
       {"number": 6, "title": "Six", "reason": "not planned (cap)"},
       {"number": 7, "title": "Seven", "reason": "not triaged (200 cap)"}]
CAP_HINT = ("cap: a plan round holds at most 7 batches (sl backlog plan --max-batches N raises it, up to 20); "
            "capped issues rank first in the next round")
TRIAGE_HINT = "cap: a plan round triages only the first 200 open issues; the rest rank first in the next round"


def data_state_left_out(**kw):
    d: dict[str, Any] = {"outside": copy.deepcopy(OUT), "batches": [], "approved_ship": None, "admitted": [], "skipped": []}
    d.update(kw)
    return d


def test_left_out_lines_group_by_reason():
    assert backlog_state.left_out_lines(data_state_left_out()) == ["not planned (cap): #5 #6", "not triaged (200 cap): #7", CAP_HINT, TRIAGE_HINT]


def test_admit_entries_skip_left_out():
    assert backlog_state.admit_entries(data_state_left_out()) == [OUT[0]]


def test_open_questions_ask_admit_only_for_authors():
    qs = backlog_state.open_questions(data_state_left_out())
    assert len(qs) == 1
    assert qs[0]["question"].startswith("Admit outside issue #3")
    assert not any(f"#{n}" in q["question"] for q in qs for n in (5, 6, 7))


def test_answer_refuses_left_out_admit():
    d = data_state_left_out()
    q = "Admit outside issue #5 (Five, by ) into the backlog?"
    assert backlog_state.answer(d, {q: "Admit"}, "AskUserQuestion", "t") == [f"no open question: {q}"]
    assert d["admitted"] == []
    assert any(o["number"] == 5 for o in d["outside"])


def test_status_no_batches_lists_left_out():
    assert backlog_state.status_lines(data_state_left_out()) == ["backlog: 0 batches, 0 running, 0 shipped, ship not approved",
                                       "not planned (cap): #5 #6", "not triaged (200 cap): #7", CAP_HINT, TRIAGE_HINT]


def test_status_order_table_reasons_questions():
    b = {"id": "B1", "topic": "t", "issues": [1], "files": ["a.py"], "depends": [], "decisions": [], "state": "planned"}
    lines = backlog_state.status_lines(data_state_left_out(batches=[b]))
    assert lines[2] == "B1 | #1 | planned | - | - | start"
    assert lines[-5:] == ["not planned (cap): #5 #6", "not triaged (200 cap): #7", CAP_HINT, TRIAGE_HINT,
                          "questions: 2 open (sl backlog " + "decide --print)"]


def test_reason_cleaned():
    d = data_state_left_out(outside=[{"number": 9, "title": "N", "reason": "a\nb" + "x" * 100}])
    assert backlog_state.left_out_lines(d) == ["a b" + "x" * 77 + ": #9"]


def test_entries_without_reason_unchanged():
    outside = [{"number": 3, "title": "Three", "author": "eve"},
               {"number": 4, "title": "Four", "author": "bob", "reason": ""}]
    b = {"id": "B1", "topic": "t", "issues": [1], "files": ["a.py"], "depends": [], "decisions": [], "state": "planned"}
    d = data_state_left_out(outside=outside, batches=[b], approved_ship={"by": "x", "time": "t"})
    assert backlog_state.left_out_lines(d) == []
    assert backlog_state.admit_entries(d) == outside
    assert sum(q["question"].startswith("Admit outside issue") for q in backlog_state.open_questions(d)) == 2


def test_skip_drops_left_out_entry():
    d = data_state_left_out()
    assert backlog_state.skip_issue(d, 5) == "skipped #5 (in no batch)"
    assert backlog_state.left_out_lines(d) == ["not planned (cap): #6", "not triaged (200 cap): #7", CAP_HINT, TRIAGE_HINT]
    assert d["skipped"] == [5]


# --- backlog_tracker ------------------------------------------------------------------------------------------------

def fake_gh(monkeypatch, reply, calls):
    def run(cmd, **kw):
        calls.append(cmd)
        r = reply(cmd) if callable(reply) else reply
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(backlog_tracker.subprocess, "run", run)


def done(payload, rc=0):
    return SimpleNamespace(returncode=rc, stdout=json.dumps(payload), stderr="")


def gql(states):
    return {"data": {"repository": {f"i{n}": ({"state": s} if s else None) for n, s in states.items()}}}


def test_open_now_mixed(monkeypatch):
    calls = []
    fake_gh(monkeypatch, done(gql({5: "OPEN", 6: "CLOSED"})), calls)
    acli = []
    monkeypatch.setattr(backlog_base, "_acli", lambda a: acli.append(a) or [{"key": "PIX-1"}])
    assert backlog_tracker.open_now("o/r", [5, 6, "PIX-1", "PIX-2"], Path(".")) == [5, "PIX-2"]
    assert len(calls) == 1 and len(acli) == 1


def test_gh_failure_keeps_all(monkeypatch):
    fake_gh(monkeypatch, OSError("no gh"), [])
    assert backlog_tracker.open_now("o/r", [5, 6], Path(".")) == [5, 6]
    fake_gh(monkeypatch, SimpleNamespace(returncode=0, stdout="nope", stderr=""), [])
    assert backlog_tracker.open_now("o/r", [5, 6], Path(".")) == [5, 6]


def test_one_graphql_call_for_many_numbers(monkeypatch):
    calls = []
    fake_gh(monkeypatch, done(gql({})), calls)
    backlog_tracker.open_now("o/r", list(range(1, 151)), Path("."))
    assert [c[-1].count("issue(number:") for c in calls] == [100, 50]
    calls.clear()
    backlog_tracker.open_now("o/r", [1, 2, 3], Path("."))
    assert len(calls) == 1


def test_one_jira_search_for_many_keys(monkeypatch):
    acli = []
    monkeypatch.setattr(backlog_base, "_acli", lambda a: acli.append(a) or [{"key": "PIX-2"}])
    assert backlog_tracker.open_now("o/r", ["PIX-1", "PIX-2", "PIX-3"], Path(".")) == ["PIX-1", "PIX-3"]
    assert len(acli) == 1 and all(k in " ".join(acli[0]) for k in ("PIX-1", "PIX-2", "PIX-3"))
    monkeypatch.setattr(backlog_base, "_acli", lambda a: (_ for _ in ()).throw(RuntimeError("x")))
    assert backlog_tracker.open_now("o/r", ["PIX-1"], Path(".")) == ["PIX-1"]


def test_bad_repo_or_key_is_kept_unread(monkeypatch):
    calls, acli = [], []
    fake_gh(monkeypatch, done(gql({})), calls)
    monkeypatch.setattr(backlog_base, "_acli", lambda a: acli.append(a) or [])
    assert backlog_tracker.open_now("o/r; x", [5], Path(".")) == [5]
    assert backlog_tracker.open_now("o/r", ["pix 1"], Path(".")) == ["pix 1"]
    assert calls == [] and acli == []


def test_null_alias_keeps_issue_open(monkeypatch):
    out = SimpleNamespace(returncode=1, stdout=json.dumps(gql({5: None, 6: "MERGED", 7: "CLOSED"})), stderr="err")
    fake_gh(monkeypatch, out, [])
    assert backlog_tracker.open_now("o/r", [5, 6, 7], Path(".")) == [5]


def test_bool_is_not_a_number(monkeypatch):
    calls = []
    fake_gh(monkeypatch, done(gql({})), calls)
    assert backlog_tracker.open_now("o/r", [True], Path(".")) == [True]
    assert calls == []


def test_jira_by_key(monkeypatch):
    monkeypatch.setattr(backlog_base, "_acli", lambda a: {"key": "PIX-2", "fields": {"summary": "Two", "description": None}})
    assert backlog_tracker.jira_by_key(["PIX-2"]) == ([{"number": "PIX-2", "title": "Two", "body": ""}], [])
    monkeypatch.setattr(backlog_base, "_acli", lambda a: (_ for _ in ()).throw(RuntimeError("x")))
    assert backlog_tracker.jira_by_key(["PIX-2"]) == ([], ["PIX-2"])
    monkeypatch.setattr(backlog_base, "_acli", lambda a: [{"key": "PIX-9"}, {"key": "PIX-3", "fields": {"summary": "T"}}])
    assert backlog_tracker.jira_by_key(["PIX-3", "PIX-4"]) == ([{"number": "PIX-3", "title": "T", "body": ""}], ["PIX-4"])


def test_view_body_is_flattened_and_capped(monkeypatch):
    adf = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "x" * (backlog.BODY_LIMIT + 50)}]}]}
    monkeypatch.setattr(backlog_base, "_acli", lambda a: {"key": "PIX-2", "fields": {"summary": "S", "description": adf}})
    found, _ = backlog_tracker.jira_by_key(["PIX-2"])
    assert found[0]["body"] == backlog._body(backlog.adf_text(adf)) and found[0]["body"].endswith("[truncated]")
