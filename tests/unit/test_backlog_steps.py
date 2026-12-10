"""Backlog steps, checks, follow-ups, owed items and undo."""
import copy
import json
import os
import pytest
import re
import stat
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from backlog_fixtures import APPROVED, batch as b, batch, batch as mk
from helpers import SCRIPTS
from helpers.backlog import (
    AG, bk, backlog_run_bk as bk_other_slug, bl, bs, cli, bk as cli_bk, get, load, put, run, running, sh, ship,
)

from unit.backlog_support import (
    created, data, JB, jk, main_session, seed_owed as seed, seed as seed_followups, shipped_owed as shipped,
    shipped as shipped_followups,
)

from superlite.backlog import (
    cli as backlog, answer as backlog_answer, base as backlog_base, brief as backlog_brief, checks as backlog_checks,
    followups as backlog_followups, in_progress as backlog_in_progress, intake as backlog_intake, run as backlog_run,
    shipped as backlog_shipped, state as backlog_state_mod, tracker as backlog_tracker, undo as backlog_undo,
)
from superlite.core.stores import fleet as stores_fleet
from superlite.feedback import privacy as feedback_privacy
from superlite.fleet import cli as fleet, state as fleet_state
from superlite.gitops import ship_lock, trees


# --- backlog_add_1389 -----------------------------------------------------------------------------------------------
# sl backlog add B <issues>: main adds issues to an unshipped batch (#1389).

def seed_add(bk, batches, source=None, **kw):
    def fn(d):
        d.update({"batches": batches, **kw})
        if source:
            d["source"] = {"tracker": source}
    backlog_state_mod.update(backlog_state_mod.path(bk.root), fn)


def raw(bk):
    return backlog_state_mod.path(bk.root).read_bytes()


@pytest.mark.usefixtures("main_session")
def test_add_to_running_batch(bk, capsys):
    seed_add(bk, [batch("B1", ["a.py"], "running", issues=[5])], "github")
    rc, out = cli(capsys, "add", "b1", "#7,8")
    assert (rc, out) == (0, "added #7 #8 to B1 (running); its merge closes or moves them; its lead's brief predates them: "
                            "sl backlog tell B1 --text T tells the lead\n")
    assert backlog_state_mod.batch(load(bk), "B1")["issues"] == [5, 7, 8]


@pytest.mark.usefixtures("main_session")
def test_add_single_and_planned_messages(bk):
    d = {"batches": [{"id": "B1", "state": "running", "issues": [5]}], "source": {"tracker": "github"}}
    assert backlog.add_issues(d, "B1", "#7") == ("added #7 to B1 (running); its merge closes or moves it; its lead's brief predates it: "
                                            "sl backlog tell B1 --text T tells the lead")
    assert d["batches"][0]["issues"] == [5, 7]
    d = {"batches": [{"id": "B1", "state": "planned", "issues": ["PIX-1"]}], "source": {"tracker": "jira"}}
    assert backlog.add_issues(d, "B1", "pix-9") == "added PIX-9 to B1 (planned); its lead brief lists it"
    assert d["batches"][0]["issues"] == ["PIX-1", "PIX-9"]


@pytest.mark.usefixtures("main_session")
@pytest.mark.parametrize("source,argv,line", [
    ("github", ("B9", "7"), "unknown batch B9"),
    ("github", ("B2", "7"), "B2 is shipped; sl backlog plan --issues 7 --add plans the issue"),
    ("github", ("B3", "7"), "B3 already merged PR #40; sl backlog plan --issues 7 --add plans the issue"),
    ("github", ("B1", "#5"), "#5 is in B1 (running)"),
    ("github", ("B1", "9"), "#9 is skipped; sl backlog unskip 9 takes it back"),
    ("jira", ("B1", "7"), "#7 is a GitHub number, but this backlog reads Jira"),
    ("github", ("B1", "PIX-1"), "PIX-1 is a Jira key, but this backlog reads GitHub"),
    ("github", ("B1", "x!"), "not a GitHub issue number or Jira key: x!"),
    ("github", ("B1", " , "), "no issue to add"),
])
def test_add_refusals(bk, capsys, source, argv, line):
    seed_add(bk, [batch("B1", ["a.py"], "running", issues=[5]), batch("B2", ["b.py"], "shipped"),
              batch("B3", ["c.py"], "running", merged=True, pr=40)], source, skipped=[9])
    before = raw(bk)
    assert cli(capsys, "add", *argv) == (2, f"refused: {line}\n")
    assert raw(bk) == before


@pytest.mark.usefixtures("main_session")
def test_add_main_only(bk, capsys, monkeypatch):
    seed_add(bk, [batch("B1", ["a.py"], "running", issues=[5])])
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W3")
    assert cli(capsys, "add", "B1", "7") == (2, "refused: sl backlog add runs only in the main session\n")


@pytest.mark.usefixtures("main_session")
def test_add_drops_outside_entry(bk, capsys):
    seed_add(bk, [batch("B1", ["a.py"], issues=[5])], outside=[{"number": 7, "title": "t", "author": "eve"},
                                                          {"number": 8, "title": "u", "author": "eve"}])
    assert cli(capsys, "add", "B1", "7")[0] == 0
    assert [o["number"] for o in load(bk)["outside"]] == [8]


@pytest.mark.usefixtures("main_session")
def test_added_key_is_transitioned_at_ship(sh, capsys, monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_WORKER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(backlog_base, "_root", lambda: sh.root)
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=lambda sd, ids: None))
    monkeypatch.setattr(backlog_shipped, "project_cleanup", lambda *a: None)
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd, timeout=None: (0, ""))
    backlog_state_mod.update(backlog_state_mod.path(sh.root), lambda d: (d.update({"source": {"tracker": "jira"}}),
                                           backlog_state_mod.batch(d, "B1").update({"issues": ["PIX-1"]})))
    assert cli(capsys, "add", "B1", "PIX-9")[0] == 0
    ship_lock.acquire(sh.lock, {"batch": "B1", "lead": "W1", "agent": AG, "repo": "o/r"}, None, 9_000)
    sh.replies = {"gh pr view": (0, "MERGED\n"),
                  "acli jira workitem view": (0, '{"fields": {"status": {"statusCategory": {"key": "new"}}}}')}
    assert ship(capsys, "B1", "done", "--pr", "5")[0] == 0
    assert ["acli", "jira", "workitem", "transition", "--key", "PIX-9", "--status", "Done", "--yes"] in sh.calls


@pytest.mark.usefixtures("main_session")
def test_help_lists_add(capsys):
    with pytest.raises(SystemExit):
        backlog.main(["--help"])
    assert "add issues to an unshipped batch" in capsys.readouterr().out


@pytest.mark.usefixtures("main_session")
def test_add_names_only_commands_the_state_accepts():
    d = {"batches": [{"id": "B1", "state": "parked", "lead": None, "issues": [5]}]}
    assert backlog.add_issues(d, "B1", "7") == "added #7 to B1 (parked); its lead brief lists it"
    d["batches"][0]["lead"] = "W1"  # tell refuses a parked batch; the next start rewrites the brief
    assert backlog.add_issues(d, "B1", "8") == "added #8 to B1 (parked); its lead brief lists it"
    d["batches"][0]["state"] = "needs_decision"
    assert backlog.add_issues(d, "B1", "9") == ("added #9 to B1 (needs_decision); its merge closes or moves it; its lead's brief predates it: "
                                           "sl backlog answer B1 --file F first, then sl backlog tell B1 --text T tells the lead")


# --- backlog_b237 ---------------------------------------------------------------------------------------------------

def seed_outside(bk, outside, batches=()):
    def fn(d):
        d["repo"] = "o/r"
        d["outside"] = outside
        d["batches"] = list(batches)
    bs.update(bs.path(bk.root), fn)


def planned(bid, issues, open_issues=None):
    b = {"id": bid, "topic": "t", "issues": issues, "files": [], "depends": [], "decisions": [], "state": "planned"}
    if open_issues is not None:
        b["open_issues"] = open_issues
    return b


LEFT = [{"number": 5, "title": "a", "reason": "not planned (cap)"}, {"number": 6, "title": "b", "reason": "not planned (triage)"}]


def test_status_note_names_characters():
    text = "a" * 1000 + "\n" + "b" * 449
    note = {"text": text, "file": "/m/rules.md", "time": "T"}
    assert bs.note_line({"note": note}) == (
        "note: 2 lines (1450 of 2000 characters) from /m/rules.md (T) go into every lead brief "
        "(sl backlog note FILE replaces it, an empty file clears it)")


def test_start_note_names_characters():
    text = "a" * 1000 + "\n" + "b" * 449
    assert bs.set_note({}, text, "/m/rules.md", "T") == (
        "note: stored from /m/rules.md (2 lines, 1450 of 2000 characters); every lead brief from now on carries it")


def test_status_drops_closed_left_out(bk, capsys, monkeypatch):
    seed_outside(bk, LEFT)
    monkeypatch.setattr(backlog_tracker, "open_now", lambda repo, issues, root, failed=None: [6], raising=False)
    rc, out = cli(capsys, "status")
    assert rc == 0 and "not planned (triage): #6" in out
    assert "not planned (cap)" not in out and "cap:" not in out
    assert [o["number"] for o in load(bk)["outside"]] == [6]


def test_left_out_and_batches_one_call(bk, monkeypatch):
    seed_outside(bk, [LEFT[0]], [planned("B1", [1], [1])])
    calls = []
    def f(repo, issues, root, failed=None):
        calls.append(list(issues))
        return list(issues)
    monkeypatch.setattr(backlog_tracker, "open_now", f, raising=False)
    bl.refresh_open(bk.root)
    assert calls == [[1, 5]]


def test_unreadable_left_out_kept(bk, monkeypatch):
    seed_outside(bk, LEFT)
    monkeypatch.setattr(backlog_tracker, "open_now", lambda repo, issues, root, failed=None: list(issues), raising=False)
    bl.refresh_open(bk.root)
    assert load(bk)["outside"] == LEFT


def test_left_out_held_by_batch_not_asked(bk, monkeypatch):
    seed_outside(bk, [LEFT[0]], [planned("B1", [5], [5])])
    calls = []
    def f(repo, issues, root, failed=None):
        calls.append(list(issues))
        return list(issues)
    monkeypatch.setattr(backlog_tracker, "open_now", f, raising=False)
    bl.refresh_open(bk.root)
    assert calls == [[5]]


BY = ('answers file: {"answers": {"<question>": "<option label>"}, "by": "user"}; "by" is required: '
      '"user" (the user answered), "main" (main ruled) or {"<question>": "user" | "main"}')


def test_decide_print_names_by(bk, capsys):
    bs.update(bs.path(bk.root), lambda d: d.update(outside=[{"number": 3, "title": "T", "author": "e"}]))
    rc = bl.main(["decide", "--print"])
    cap = capsys.readouterr()
    assert rc == 0 and json.loads(cap.out)["questions"]
    assert BY in cap.err.splitlines()


@pytest.mark.parametrize("argv", (["decide", "--help"], ["answer", "B", "--help"]))
def test_help_names_by(argv, capsys, monkeypatch):
    from superlite.backlog import run as backlog_run
    monkeypatch.setattr(backlog_base, "_root", lambda: None)
    with pytest.raises(SystemExit):
        if argv[0] == "decide":
            bl.main(argv)
        else:
            backlog_run.main(argv)
    out = capsys.readouterr().out
    assert '"by"' in out and '"main"' in out


# --- backlog_by_required_586 ----------------------------------------------------------------------------------------
# An answers file must name who answered (#586).

def test_answer_by_examples():
    assert backlog_checks.answer_by({"answers": {"A?": "x"}}, {"A?": "x"}) == ({}, backlog_checks.BY_MISSING)
    assert backlog_checks.answer_by("nope", {"A?": "x"}) == ({}, backlog_checks.BY_MISSING)
    assert backlog_checks.answer_by({"answers": {"A?": "x", "B?": "y"}, "by": {"A?": "main"}}, {"A?": "x", "B?": "y"}) == ({}, "by: the map names no one for B?")
    assert backlog_checks.answer_by({"by": "user"}, {"A?": "x"}) == ({"A?": "user"}, "")
    assert backlog_checks.answer_by({"by": {"A?": "main"}}, {"A?": "x"}) == ({"A?": "main"}, "")
    assert backlog_checks.answer_by({"by": "bot"}, {"A?": "x"}) == ({}, backlog_checks.BY_ERR)


def test_partial_map_refused():
    long = "Q" * 80 + "\x1b"
    err = backlog_checks.answer_by({"by": {"A?": "main"}}, {"A?": "x", long: "y"})[1]
    assert err == "by: the map names no one for " + "Q" * 60
    err = backlog_checks.answer_by({"by": {"A?": "main"}}, {"A?": "x", "a\x1bb": "y"})[1]
    assert err == "by: the map names no one for a?b"


def test_decide_refuses_missing_by(bk, capsys, tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    cli(capsys, "plan")
    q = json.loads(cli(capsys, "decide", "--print")[1])["questions"][0]["question"]
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"answers": {q: "Skip"}}))
    assert cli(capsys, "decide", "--file", str(f)) == (2, "BLOCKED: " + backlog_checks.BY_MISSING + "\n")
    assert all(not b.get("answers") for b in load(bk)["batches"])


def test_decide_counts_user_answers(bk, capsys, tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    cli(capsys, "plan")
    q = json.loads(cli(capsys, "decide", "--print")[1])["questions"][0]["question"]
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"answers": {q: "Skip"}, "by": "main"}))
    assert cli(capsys, "decide", "--file", str(f))[1].startswith("recorded 1 answers (1 ruled by main), ")
    f.write_text(json.dumps({"answers": {bs.SHIP_Q: "Approve shipping"}, "by": {bs.SHIP_Q: "user"}}))
    assert cli(capsys, "decide", "--file", str(f))[1] == "recorded 1 answers (1 as the user's), 0 open\n"


# --- backlog_checks -------------------------------------------------------------------------------------------------

OPT = [{"label": "Keep (Recommended)", "description": "no break"}, {"label": "Drop", "description": "smaller"}]
Q0 = {"question": "Keep the v1 API?", "header": "API", "options": OPT, "multiSelect": False}
DEFAULTS = {"state": "planned", "answers": {}, "lead": None, "agent": None, "worktree": None, "branch": None, "since": 0,
            "pr": None, "merged": False, "version": None, "reason": "", "ship_runs": 0, "questions": 0}


def bt(bid, issues, files, depends=(), decisions=()):
    return {"id": bid, "topic": "t" + bid[1:], "issues": list(issues), "files": list(files), "depends": list(depends), "decisions": list(decisions)}


def norm(*bs):
    return backlog_checks.check_proposal({"batches": list(bs)}, {1, 2, 3, 4})[0]


def test_questions():
    assert backlog_checks.check_question({"questions": [Q0, {**Q0, "question": "Other?", "multiSelect": True}]}) == []
    for q, err in [({"questions": []}, "questions: 1 to 4 entries"), ({"questions": [Q0] * 5}, "questions: 1 to 4 entries"),
                   ({"questions": [{**Q0, "header": "a much too long header"}]}, "q1 header: 1 to 12 characters"),
                   ({"questions": [{**Q0, "options": OPT[:1]}]}, "q1 options: 2 to 4 entries"),
                   ({"questions": [{**Q0, "question": "Keep?\x1b[2J"}]}, "q1 question: control character"),
                   ({"questions": [{**Q0, "options": [OPT[0], OPT[0]]}]}, "q1 options: duplicate label Keep (Recommended)"),
                   ({"questions": [{**Q0, "multiSelect": "yes"}]}, "q1 multiSelect: true or false"), ([], "not an object with questions")]:
        assert err in backlog_checks.check_question(q), err


def test_bare_question_is_accepted_and_stored_normalised():
    bare = {"question": "Keep the v1 API?", "header": "API", "options": OPT}
    assert backlog_checks.check_question(bare) == [] and backlog_checks.clean_question(bare) == {"questions": [bare]}
    assert "q1 header: 1 to 12 characters" in backlog_checks.check_question({**bare, "header": "a much too long header"})
    assert norm(bt("B1", [1], ["a.py"], decisions=[bare]))[0]["decisions"] == [{"questions": [bare]}]


def test_proposal_is_normalised():
    assert norm(bt("B1", [2, 1], ["./b.py", "a.py", "a.py"])) == [{**bt("B1", [1, 2], ["a.py", "b.py"]), **DEFAULTS}]


@pytest.mark.parametrize("bad,err", [
    ([bt("B1", [9], ["a.py"])], "B1: unknown issue #9"),
    ([bt("B1", [1], ["/etc/passwd"])], "B1: file '/etc/passwd' is not a plain relative path"),
    ([bt("B1", [1], ["src/../../x"])], "B1: file 'src/../../x' is not a plain relative path"),
    ([bt("B1", [1], ["a.py"], ["B7"])], "B1: depends on unknown batch B7"),
    ([bt("B1", [1], ["a.py"]), bt("B2", [1], ["b.py"])], "#1 is in B1 and B2"),
    ([bt("B1", [1], ["a.py"], ["B2"]), bt("B2", [2], ["b.py"], ["B1"])], "dependency cycle: B1 B2"),
    ([{**bt("B1", [1], ["a.py"]), "id": "X1"}], "batch 1: id must be B<n>, B1 to B999999 (got 'X1')"),
    ([{**bt("B1", [1], ["a.py"]), "topic": "Bad Topic!"}], "B1: topic must be lowercase words joined by -, at most 40 characters"),
    ([bt("B1", [1], ["a.py"], decisions=[{"questions": []}])], "B1 decision 1: questions: 1 to 4 entries"),
    ([], "batches: 1 to 20 entries")])
def test_one_error_rejects_the_whole_proposal(bad, err):
    batches, errors = backlog_checks.check_proposal({"batches": bad + ([bt("B9", [4], ["z.py"])] if bad else [])}, {1, 2, 3, 4})
    assert batches == [] and err in errors
    assert backlog_checks.check_proposal([], {1}) == ([], ["proposal: not an object with batches"])


def test_separate_merges_unordered_clashes_only():
    ids = lambda bs: [(b["id"], b["issues"], b["files"], b["depends"]) for b in bs]
    out = backlog_checks.separate(norm(bt("B1", [1], ["a.py"], decisions=[{"questions": [Q0]}]), bt("B2", [2], ["a.py", "b.py"]), bt("B3", [3], ["b.py"]),
                           bt("B4", [4], ["c.py"], ["B2"])))
    assert ids(out) == [("B1", [1, 2, 3], ["a.py", "b.py"], []), ("B4", [4], ["c.py"], ["B1"])] and out[0]["decisions"] == [{"questions": [Q0]}]
    chain = norm(bt("B1", [1], ["a.py"]), bt("B2", [2], ["b.py"], ["B1"]), bt("B3", [3], ["a.py"], ["B2"]))
    assert backlog_checks.separate(chain) == chain


def test_proposal_from_takes_the_last_block_with_batches():
    text = 'x\n```json\n{"batches": [1]}\n```\nStatus: DONE\n```json\n{"status": "DONE", "batches": []}\n```'
    assert backlog_checks.proposal_from(text) == {"status": "DONE", "batches": []}
    assert backlog_checks.proposal_from('```json\n{"status": "DONE"}\n```') is None and backlog_checks.proposal_from("```json\n" + "[" * 5000 + "\n```") is None


def test_decisions_are_rebuilt_from_validated_fields_only():
    deep = cur = {}
    for _ in range(5000):
        cur["x"] = {}
        cur = cur["x"]
    dirty = {"questions": [{**Q0, "extra": deep, "options": [{**o, "evil": deep} for o in OPT]}], "also": deep}
    out = norm(bt("B1", [1], ["a.py"], decisions=[dirty]))
    assert out[0]["decisions"] == [{"questions": [Q0]}]
    assert backlog_checks.clean_question(dirty) == {"questions": [Q0]}


@pytest.mark.parametrize("drop", [False, True])
def test_a_batch_without_files_is_rejected(drop):
    b = bt("B1", [1], [])
    if drop:
        del b["files"]
    assert backlog_checks.check_proposal({"batches": [b]}, {1}) == ([], ["B1: files must list at least one repo-relative file"])


def test_a_files_value_that_is_not_a_list_gets_one_error():
    assert backlog_checks.check_proposal({"batches": [{**bt("B1", [1], []), "files": "a.py"}]}, {1}) == ([], ["B1: files must be a list"])


# --- backlog_checks_583 ---------------------------------------------------------------------------------------------

def bt_checks(bid, issues=(1,), files=("a.py",), depends=(), topic="t"):
    return {"id": bid, "topic": topic, "issues": list(issues), "files": list(files), "depends": list(depends), "decisions": []}


def test_topic_slug():
    assert backlog_checks.topic_slug("Backlog Plan --add: Rejects") == "backlog-plan-add-rejects"
    assert backlog_checks.topic_slug("!!!") == ""


def test_slug_cut_keeps_whole_words():
    t = "backlog plan --add rejects the triage worker's own proposal: batch id"
    assert backlog_checks.topic_slug(t) == "backlog-plan-add-rejects-the-triage"


def test_normalise_topics():
    obj = {"batches": [{"id": "B1", "topic": "Backlog Plan"}, {"topic": "ok-topic"}, {"topic": "Two Words"}]}
    assert backlog_checks.normalise_topics(obj) == ['topic: "B1" "Backlog Plan" -> backlog-plan', 'topic: "batch 3" "Two Words" -> two-words']
    assert [b["topic"] for b in obj["batches"]] == ["backlog-plan", "ok-topic", "two-words"]
    assert backlog_checks.normalise_topics("x") == [] and backlog_checks.normalise_topics({"batches": [3, {"topic": 5}, {"topic": "!!!"}]}) == []


def test_normalise_note_drops_control_characters():
    obj = {"batches": [{"id": "B1", "topic": "Bad\x1b[2J Topic"}]}
    notes = backlog_checks.normalise_topics(obj)
    assert len(notes) == 1 and "\x1b" not in notes[0] and obj["batches"][0]["topic"] == "bad-2j-topic"


def test_check_proposal_accepts_backlog_depends():
    b = bt_checks("B174", depends=["B112"], topic="t")
    out, errs = backlog_checks.check_proposal({"batches": [b]}, {1}, frozenset({"B112"}))
    assert errs == [] and out[0]["id"] == "B174" and out[0]["depends"] == ["B112"]


@pytest.mark.parametrize("bid,ok", [("B999999", True), ("B1000000", False), ("B0", False), ("X1", False)])
def test_id_range_and_message(bid, ok):
    out, errs = backlog_checks.check_proposal({"batches": [bt_checks(bid)]}, {1})
    if ok:
        assert errs == [] and out[0]["id"] == bid
    else:
        assert out == [] and f"batch 1: id must be B<n>, B1 to B999999 (got {bid!r})" in errs


def test_local_id_wins_over_backlog_id():
    out, errs = backlog_checks.check_proposal({"batches": [bt_checks("B1", [1], ["a.py"]), bt_checks("B2", [2], ["a.py"], ["B1"])]}, {1, 2}, frozenset({"B1"}))
    assert errs == [] and out[1]["depends"] == ["B1"]
    assert [b["id"] for b in backlog_checks.separate(out)] == ["B1", "B2"]


def test_unknown_depends_still_rejected():
    out, errs = backlog_checks.check_proposal({"batches": [bt_checks("B1", depends=["B7"])]}, {1}, frozenset({"B1"}))
    assert out == [] and "B1: depends on unknown batch B7" in errs


def test_trailing_newline_id_and_topic_rejected():
    out, errs = backlog_checks.check_proposal({"batches": [bt_checks("B1\n")]}, {1})
    assert out == [] and errs
    out, errs = backlog_checks.check_proposal({"batches": [bt_checks("B1", topic="ok\n")]}, {1})
    assert any("topic must be" in e for e in errs)
    obj = {"batches": [{"id": "B1", "topic": "ok\n"}]}
    assert backlog_checks.normalise_topics(obj) == ['topic: "B1" "ok" -> ok'] and obj["batches"][0]["topic"] == "ok"


def test_normalise_note_drops_control_characters_in_id():
    obj = {"batches": [{"id": "B1\x1b[2J", "topic": "Two Words"}]}
    notes = backlog_checks.normalise_topics(obj)
    assert len(notes) == 1 and "\x1b" not in notes[0]


# --- backlog_checks_b86 ---------------------------------------------------------------------------------------------

def prop(topic, bid="B3", **kw):
    return {"batches": [{"id": bid, "topic": topic, "issues": [1], "files": ["a.py"], "depends": [], "decisions": [], **kw}]}


def test_topic_cut_at_last_dash():
    p = prop("backlog-plan-intake-and-status-output-fixes")
    assert backlog_checks.fit_proposal(p) == ['"B3" topic: 43 -> 37 characters']
    assert p["batches"][0]["topic"] == "backlog-plan-intake-and-status-output"
    assert backlog_checks.check_proposal(p, {1})[1] == []


def test_topic_without_dash_plain_cut():
    p = prop("a" * 45, bid="B1")
    assert backlog_checks.fit_proposal(p) == ['"B1" topic: 45 -> 40 characters']
    assert p["batches"][0]["topic"] == "a" * 40


def test_topic_40_untouched():
    p = prop("a" * 40)
    assert backlog_checks.fit_proposal(p) == [] and p["batches"][0]["topic"] == "a" * 40


def test_topic_note_names_batch_k():
    p = prop("a" * 45)
    del p["batches"][0]["id"]
    assert backlog_checks.fit_proposal(p) == ['"batch 1" topic: 45 -> 40 characters']


def test_topic_note_before_question_notes():
    q = {"question": "Keep?", "header": "a much too long header", "options": [{"label": "A"}, {"label": "B"}]}
    notes = backlog_checks.fit_proposal(prop("a" * 45, decisions=[q]))
    assert notes[0].startswith('"B3" topic:') and len(notes) == 2


def test_left_out_reasons_examples():
    assert backlog_checks.left_out_reasons({"batches": [], "left_out": [{"issues": [2, "#3", 9], "reason": "needs design"}, {"issues": [2], "reason": "dup"}]}, {1, 2, 3}) == {2: "needs design", 3: "needs design"}
    assert backlog_checks.left_out_reasons({"left_out": [{"issues": ["pix-2"], "reason": " blocked\nby PIX-1 "}]}, {"PIX-1", "PIX-2"}) == {"PIX-2": "blocked by PIX-1"}
    assert backlog_checks.left_out_reasons({"left_out": "x"}, {1}) == {}


def test_reason_cut_and_cleaned():
    r = backlog_checks.left_out_reasons({"left_out": [{"issues": [1], "reason": "x\x00y " + "word " * 14}]}, {1})[1]
    assert not any(ord(c) < 32 for c in r) and len(r) <= 60 and r == r.rstrip() and r.endswith("word")


def test_bad_entries_ignored():
    bad = ["s", {"issues": 2, "reason": "r"}, {"issues": [1], "reason": 5}, {"issues": [True], "reason": "r"}, {"issues": [1], "reason": "   "}]
    assert backlog_checks.left_out_reasons({"left_out": bad}, {1, 2}) == {}


# --- backlog_followups_1411 -----------------------------------------------------------------------------------------
# sl backlog followups drafts each open follow-up as an issue, lints it, files it with --file and marks it (#1411).

REAL_CREATE = backlog_followups.create_issue
NOTHING = "; nothing filed (sl backlog followups --file files the clean drafts and marks each filed)\n"
TWO = ["Add a --json flag to owed. Main reads it.", "other repository pix: add a flag"]
BODY = "Add a --json flag to owed. Main reads it.\n\nFollow-up from superlite batch B1 (PR #12, version 1.7.40), owed item B1.f1."
DRAFT = "--- B1.f1 draft\ntitle: Add a --json flag to owed\nbody:\n" + BODY + "\n"
LEFT_FOLLOWUPS = "B1.f2 left out: other repository o/pix; the user files it there, then sl backlog owed --drop B1.f2 --reason TEXT\n"
REFUSED = ('B1.f1 refused: home path "/Users/someone", project "zebra-app"; file it by hand without them, '
           'then sl backlog owed --filed B1.f1=KEY, or pass --allow TEXT for a false hit\n')


@pytest.mark.usefixtures("created")
def test_two_followups_one_other_repository_print_one_draft(bk, capsys, created):
    seed_followups(bk, shipped_followups(TWO))
    assert cli(capsys, "followups") == (0, DRAFT + LEFT_FOLLOWUPS + "followups: 1 drafted, 0 refused, 1 left out" + NOTHING)
    assert created == [] and "filed" not in backlog_state_mod.batch(load(bk), "B1")


@pytest.mark.usefixtures("created")
def test_file_creates_one_issue_and_marks_it(bk, capsys, created):
    seed_followups(bk, shipped_followups(TWO))
    assert cli(capsys, "followups", "--file") == (0, "filed: B1.f1 -> #77 (https://github.com/o/r/issues/77)\n"
                                                  + LEFT_FOLLOWUPS + "followups: 1 filed, 0 refused, 1 left out, 0 failed\n")
    assert created == [("o/r", "Add a --json flag to owed", BODY)]
    assert backlog_state_mod.batch(load(bk), "B1")["filed"] == {"f1": "#77"}
    assert cli(capsys, "followups", "--file") == (0, LEFT_FOLLOWUPS + "followups: 0 filed, 0 refused, 1 left out, 0 failed\n")
    assert len(created) == 1


@pytest.mark.usefixtures("created")
def test_private_path_refused_with_lint_line(bk, capsys, created):
    seed_followups(bk, shipped_followups(["Fix the hook in /Users/someone/x for zebra-app."]))
    assert cli(capsys, "followups") == (2, REFUSED + "followups: 0 drafted, 1 refused, 0 left out" + NOTHING)
    assert cli(capsys, "followups", "--file") == (2, REFUSED + "followups: 0 filed, 1 refused, 0 left out, 0 failed\n")
    assert created == [] and "filed" not in backlog_state_mod.batch(load(bk), "B1")


@pytest.mark.usefixtures("created")
def test_allow_drops_a_false_hit(bk, capsys):
    seed_followups(bk, shipped_followups(["Rename zebra-app in the docs"]))
    rc, out = cli(capsys, "followups", "--allow", "zebra-app")
    assert rc == 0 and out.startswith("--- B1.f1 draft\ntitle: Rename zebra-app in the docs\n")


@pytest.mark.usefixtures("created")
def test_filed_and_dropped_items_are_not_drafted(bk, capsys):
    seed_followups(bk, shipped_followups(["fix a", "fix b", "fix c"], filed={"f1": "#5"}, dropped={"f2": "dup"}))
    rc, out = cli(capsys, "followups")
    assert rc == 0 and out.startswith("--- B1.f3 draft\n") and "B1.f1" not in out and "B1.f2" not in out


@pytest.mark.usefixtures("created")
def test_none_open(bk, capsys):
    seed_followups(bk, shipped_followups([], unverified=["check b (#3)"]))
    assert cli(capsys, "followups") == (0, "followups: none open in this round\n")


@pytest.mark.usefixtures("created")
def test_jira_backlog_still_prints_drafts(bk, capsys):
    seed_followups(bk, shipped_followups(["fix a"]), source={"tracker": "jira"})
    rc, out = cli(capsys, "followups")
    assert rc == 0 and out.startswith("--- B1.f1 draft\ntitle: fix a\n")


@pytest.mark.usefixtures("created")
@pytest.mark.parametrize("env,kw,line", [
    ({"SUPERLITE_FLEET_WORKER": "1"}, {}, "sl backlog followups --file runs only in the main session"),
    ({}, {"source": {"tracker": "jira"}},
     "followups --file files GitHub issues; this backlog reads Jira: file each draft there, then sl backlog owed --filed ID=KEY"),
    ({}, {"repo": ""}, "no repository in backlog.json; run sl backlog plan first"),
])
def test_file_refusals(bk, capsys, created, monkeypatch, env, kw, line):
    seed_followups(bk, shipped_followups(TWO), **kw)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert cli(capsys, "followups", "--file") == (2, f"refused: {line}\n")
    assert created == []


@pytest.mark.usefixtures("created")
def test_gh_failure_leaves_the_item_open(bk, capsys, monkeypatch):
    seed_followups(bk, shipped_followups(["fix a"]))

    def boom(repo, title, body):
        raise RuntimeError("gh issue create failed: boom")
    monkeypatch.setattr(backlog_followups, "create_issue", boom)
    assert cli(capsys, "followups", "--file") == (
        1, "B1.f1 not filed: gh issue create failed: boom\nfollowups: 0 filed, 0 refused, 0 left out, 1 failed\n")
    assert "filed" not in backlog_state_mod.batch(load(bk), "B1")


@pytest.mark.usefixtures("created")
def test_unparsable_gh_output_is_not_marked(bk, capsys, monkeypatch):
    seed_followups(bk, shipped_followups(["fix a"]))
    monkeypatch.setattr(backlog_followups, "create_issue", lambda repo, title, body: "created")
    assert cli(capsys, "followups", "--file") == (
        1, "B1.f1 filed: created; not marked (no issue number in gh's output)\n"
           "followups: 0 filed, 0 refused, 0 left out, 1 failed\n")
    assert "filed" not in backlog_state_mod.batch(load(bk), "B1")


@pytest.mark.usefixtures("created")
def test_marking_failure_after_filing_exits_one_with_the_url(bk, capsys, monkeypatch):
    seed_followups(bk, shipped_followups(["fix a"]))

    def gone(bs_, cur, marks):
        raise ValueError("B1.f1 left the round")
    monkeypatch.setattr(backlog_base, "_mark_filed", gone)
    assert cli(capsys, "followups", "--file") == (
        1, "B1.f1 filed: https://github.com/o/r/issues/77; not marked: B1.f1 left the round\n"
           "followups: 0 filed, 0 refused, 0 left out, 1 failed\n")
    assert "filed" not in backlog_state_mod.batch(load(bk), "B1")


@pytest.mark.usefixtures("created")
def test_title_of():
    assert backlog_followups.title_of("Add a --json flag to owed. Main reads it.") == "Add a --json flag to owed"
    assert backlog_followups.title_of("fix a") == "fix a"
    assert backlog_followups.title_of("see backlog.md for it") == "see backlog.md for it"
    long = backlog_followups.title_of("word " * 40)
    assert long.endswith("...") and len(long) <= 80 and " ..." not in long


@pytest.mark.usefixtures("created")
def test_other_repository():
    assert backlog_followups.other_repository("other repository piX: add a flag") == "piX"
    assert backlog_followups.other_repository("Other Repository pix-app : x") == "pix-app"
    assert backlog_followups.other_repository("fix the other repository: x") is None


@pytest.mark.usefixtures("created")
def test_draft_without_pr_or_version():
    item = {"id": "B3.f1", "batch": "B3", "kind": "follow-up", "text": "fix a", "filed": None, "done": False}
    assert backlog_followups.draft(item, {"id": "B3", "pr": None, "version": None}) == {
        "id": "B3.f1", "title": "fix a", "body": "fix a\n\nFollow-up from superlite batch B3, owed item B3.f1."}


@pytest.mark.usefixtures("created")
@pytest.mark.skipif(os.name == "nt", reason="fake gh is an sh script")
def test_create_issue_runs_gh(tmp_path, monkeypatch):
    log = tmp_path / "gh.log"
    g = tmp_path / "bin" / "gh"
    g.parent.mkdir()
    g.write_text(f'#!/bin/sh\necho "$*" >> "{log}"\ncat >> "{log}"\necho https://github.com/o/r/issues/9\n', encoding="utf-8")
    g.chmod(g.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(g.parent) + os.pathsep + os.environ["PATH"])
    assert REAL_CREATE("o/r", "a title", "the body") == "https://github.com/o/r/issues/9"
    assert log.read_text(encoding="utf-8") == "issue create --repo o/r --title a title --body-file -\nthe body"
    g.write_text('#!/bin/sh\necho "no auth" >&2\nexit 1\n', encoding="utf-8")
    with pytest.raises(RuntimeError, match="gh issue create failed: no auth"):
        REAL_CREATE("o/r", "t", "b")


# --- backlog_other_slug_1386 ----------------------------------------------------------------------------------------
# Printed other-repository follow-ups name <owner>/<repo> (#1386).

@pytest.fixture
def _env(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)


@pytest.mark.usefixtures("created", "_env")
def test_other_slug_examples():
    repo = "maxboettinger/superlite"
    assert backlog_followups.other_slug("other repository piX: add a flag", repo) == "other repository maxboettinger/piX: add a flag"
    assert backlog_followups.other_slug("other repository acme/tool: add a flag", repo) == "other repository acme/tool: add a flag"
    assert backlog_followups.other_slug("fix the other repository: x", repo) == "fix the other repository: x"
    assert backlog_followups.other_slug("other repository piX: add a flag", "") == "other repository piX: add a flag"


@pytest.mark.usefixtures("created", "_env")
def test_shipped_line_has_slug(bk_other_slug, capsys):
    running(bk_other_slug, merged=True, pr=201, version="1.5.8", followups=["other repository piX: add b", "plain one"])
    bs.update(bs.path(bk_other_slug.root), lambda d: d.__setitem__("repo", "o/r"))
    bk_other_slug.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    out = run(capsys, "wait", "--timeout", "0")[1]
    assert "B1 follow-up: other repository o/piX: add b\nB1 follow-up: plain one\n" in out
    assert bs.batch(bs.load(bs.path(bk_other_slug.root)), "B1")["followups"] == ["other repository piX: add b", "plain one"]


@pytest.mark.usefixtures("created", "_env")
def test_left_out_line_has_slug(cli_bk, capsys):
    seed_followups(cli_bk, shipped_followups(["other repository pix: add a flag"]))
    out = cli(capsys, "followups")[1]
    assert "B1.f1 left out: other repository o/pix; the user files it there, " in out


@pytest.mark.usefixtures("created", "_env")
@pytest.mark.parametrize("name", ["https://github.com/acme/tool", "git@github.com:acme/tool", "the pi fork"])
def test_other_slug_leaves_a_non_name_alone(name):
    text = f"other repository {name}: add a flag"
    assert backlog_followups.other_slug(text, "o/r") == text


@pytest.mark.usefixtures("created", "_env")
def test_left_out_line_leaves_a_url_alone(cli_bk, capsys):
    seed_followups(cli_bk, shipped_followups(["other repository https://github.com/acme/tool: add a flag"]))
    out = cli(capsys, "followups")[1]
    assert "B1.f1 left out: other repository https; the user files it there, " in out


# --- backlog_owed_1389 ----------------------------------------------------------------------------------------------
# sl backlog owed: the round's unverified items, left-undone steps and follow-ups, with filed marks (#1389).

HEAD = "owed: {} open, {} filed, {} done (sl backlog owed --filed ID=KEY marks one filed, --done ID marks a left-undone or unverified step done)\n"
U1 = "B1.u1 unverified: check b (#3)\n"
F1 = "B1.f1 follow-up: fix a"
D1 = "B2.d1 left undone: main runs this: x\n"


def two(bk):
    seed(bk, data(shipped("B1", followups=["fix a"], unverified=["check b (#3)"]),
                  shipped("B2", undone=["main runs this: x"]), round=["B1", "B2"]))


@pytest.mark.usefixtures("main_session")
def test_owed_items_orders_kinds():
    d = {"round": ["B1"], "batches": [{"id": "B1", "state": "shipped", "followups": ["fix a"],
                                       "unverified": ["check b (#3)"], "filed": {"f1": "#9"}}]}
    assert backlog.owed_items(d) == [
        {"id": "B1.u1", "batch": "B1", "kind": "unverified", "text": "check b (#3)", "filed": None, "done": False},
        {"id": "B1.f1", "batch": "B1", "kind": "follow-up", "text": "fix a", "filed": "#9", "done": False}]


@pytest.mark.usefixtures("main_session")
def test_owed_lists_two_batches(bk, capsys):
    two(bk)
    assert cli(capsys, "owed") == (0, HEAD.format(3, 0, 0) + U1 + F1 + "\n" + D1)


@pytest.mark.usefixtures("main_session")
def test_owed_filed_moves_line(bk, capsys):
    two(bk)
    assert cli(capsys, "owed", "--filed", "B1.f1=#1450") == (
        0, "filed: B1.f1 -> #1450\n" + HEAD.format(2, 1, 0) + U1 + D1 + "filed:\n" + F1 + " -> #1450\n")
    assert backlog_state_mod.batch(load(bk), "B1")["filed"] == {"f1": "#1450"}
    assert cli(capsys, "owed", "--filed", "b2.D1=pix-7", "--filed", "B1.u1=12")[0] == 0
    assert backlog_state_mod.batch(load(bk), "B2")["filed"] == {"d1": "PIX-7"}
    assert backlog_state_mod.batch(load(bk), "B1")["filed"] == {"f1": "#1450", "u1": "#12"}


@pytest.mark.usefixtures("main_session")
def test_owed_nothing(bk, capsys):
    seed(bk, data(shipped("B1"), round=["B1"]))
    assert cli(capsys, "owed") == (0, "owed: nothing in this round\n")


@pytest.mark.usefixtures("main_session")
def test_owed_skips_earlier_rounds(bk, capsys):
    seed(bk, data(shipped("B0", followups=["old"]), shipped("B1", followups=["fix a"]), round=["B1"]))
    assert cli(capsys, "owed") == (0, HEAD.format(1, 0, 0) + F1 + "\n")


@pytest.mark.usefixtures("main_session")
@pytest.mark.parametrize("mark,line", [
    ("B1.f9=#1", "unknown item B1.f9; sl backlog owed lists the ids"),
    ("B1.x1=#1", "unknown item B1.x1; sl backlog owed lists the ids"),
    ("B1.f1=bad key", "not an issue key: bad key"),
    ("B1.f1", "--filed takes ID=KEY, such as B1.f1=#1450"),
])
def test_owed_filed_refusals(bk, capsys, mark, line):
    two(bk)
    before = backlog_state_mod.path(bk.root).read_bytes()
    assert cli(capsys, "owed", "--filed", "B1.u1=#2", "--filed", mark) == (2, f"refused: {line}\n")
    assert backlog_state_mod.path(bk.root).read_bytes() == before


@pytest.mark.usefixtures("main_session")
def test_owed_filed_main_only(bk, capsys, monkeypatch):
    two(bk)
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W3")
    assert cli(capsys, "owed", "--filed", "B1.f1=#1") == (2, "refused: sl backlog owed --filed runs only in the main session\n")
    assert cli(capsys, "owed")[0] == 0


# --- backlog_owed_done_1377 -----------------------------------------------------------------------------------------
# sl backlog owed --done: main marks a left-undone step done (#1377).

def one(bk, **kw):
    seed(bk, data(shipped("B1", undone=["a", "b"], followups=["x"], **kw), round=["B1"]))


@pytest.mark.usefixtures("main_session")
def test_done_marks_step(bk, capsys):
    one(bk)
    rc, out = cli(capsys, "owed", "--done", "b1.D2")
    assert rc == 0 and "done: B1.d2: b" in out
    b = backlog_state_mod.batch(load(bk), "B1")
    assert b["undone_done"] == ["b"] and b["undone"] == ["a", "b"]


@pytest.mark.usefixtures("main_session")
def test_done_twice_no_duplicate(bk, capsys):
    one(bk)
    cli(capsys, "owed", "--done", "B1.d2")
    cli(capsys, "owed", "--done", "B1.d2")
    assert backlog_state_mod.batch(load(bk), "B1")["undone_done"] == ["b"]


@pytest.mark.usefixtures("main_session")
def test_done_refuses_other_kinds(bk, capsys):
    one(bk)
    before = backlog_state_mod.path(bk.root).read_bytes()
    rc, out = cli(capsys, "owed", "--done", "B1.f1")
    assert rc == 2 and "--done takes a left-undone or unverified id such as B1.d1 or B1.u1" in out
    assert backlog_state_mod.path(bk.root).read_bytes() == before


@pytest.mark.usefixtures("main_session")
def test_done_unknown_id(bk, capsys):
    one(bk)
    rc, out = cli(capsys, "owed", "--done", "B9.d1")
    assert rc == 2 and "unknown item B9.d1; sl backlog owed lists the ids" in out


@pytest.mark.usefixtures("main_session")
def test_done_refused_in_worker(bk, capsys, monkeypatch):
    one(bk)
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W3")
    rc, out = cli(capsys, "owed", "--done", "B1.d1")
    assert rc == 2 and "refused: sl backlog owed --done runs only in the main session" in out


@pytest.mark.usefixtures("main_session")
def test_owed_lists_done_apart(bk, capsys):
    seed(bk, data(shipped("B1", undone=["a", "b"], undone_done=["a"]), round=["B1"]))
    rc, out = cli(capsys, "owed")
    assert out.splitlines() == [HEAD.format(1, 0, 1).rstrip("\n"), "B1.d2 left undone: b",
                                "done:", "B1.d1 left undone: a"]


@pytest.mark.usefixtures("main_session")
def test_filed_and_done_in_one_call(bk, capsys):
    one(bk)
    rc, out = cli(capsys, "owed", "--filed", "B1.f1=#12", "--done", "B1.d1")
    b = backlog_state_mod.batch(load(bk), "B1")
    assert rc == 0 and b["filed"] == {"f1": "#12"} and b["undone_done"] == ["a"]


# --- backlog_owed_drop_1411 -----------------------------------------------------------------------------------------
# sl backlog owed --drop ID --reason R closes an item without an issue; --filed takes several ID=KEY pairs (#1411).

HINT = " (sl backlog owed --filed ID=KEY marks one filed, --done ID marks a left-undone or unverified step done)\n"


def seed_owed_drop(bk, *batches):
    d = {**backlog_state_mod.default(), "repo": "o/r", "batches": list(batches), "approved_ship": APPROVED, "round": [b["id"] for b in batches]}
    backlog_state_mod.update(backlog_state_mod.path(bk.root), lambda cur: cur.update(d))


def two_owed_drop(bk):
    seed_owed_drop(bk, batch("B1", ["B1.py"], "shipped", followups=["fix a", "other repository pix: add b"], unverified=["check c (#3)"]),
         batch("B2", ["B2.py"], "shipped", undone=["main runs this: x", "main runs this: y"]))


@pytest.mark.usefixtures("main_session")
def test_drop_marks_items_with_reason(bk, capsys):
    two_owed_drop(bk)
    rc, out = cli(capsys, "owed", "--drop", "B1.f2", "b2.D1", "--reason", "  the user   takes it ")
    assert rc == 0
    assert out == ("dropped: B1.f2: the user takes it\ndropped: B2.d1: the user takes it\n"
                   "owed: 3 open, 0 filed, 0 done, 2 dropped" + HINT
                   + "B1.u1 unverified: check c (#3)\nB1.f1 follow-up: fix a\nB2.d2 left undone: main runs this: y\n"
                   "dropped:\nB1.f2 follow-up: other repository pix: add b -> dropped: the user takes it\n"
                   "B2.d1 left undone: main runs this: x -> dropped: the user takes it\n")
    assert backlog_state_mod.batch(load(bk), "B1")["dropped"] == {"f2": "the user takes it"}
    assert backlog_state_mod.batch(load(bk), "B2")["dropped"] == {"d1": "the user takes it"}


@pytest.mark.usefixtures("main_session")
def test_owed_header_keeps_its_shape_without_drops(bk, capsys):
    two_owed_drop(bk)
    assert cli(capsys, "owed")[1].splitlines()[0] == "owed: 5 open, 0 filed, 0 done" + HINT.rstrip("\n")


@pytest.mark.usefixtures("main_session")
@pytest.mark.parametrize("argv,line", [
    (["--drop", "B1.f1"], "--drop needs --reason TEXT"),
    (["--drop", "B1.f1", "--reason", "   "], "--drop needs --reason TEXT"),
    (["--reason", "x"], "--reason goes with --drop"),
    (["--drop", "B1.f1", "--reason", "x" * 301], "--reason takes 1 to 300 characters"),
    (["--drop", "B1.f9", "--reason", "x"], "unknown item B1.f9; sl backlog owed lists the ids"),
])
def test_drop_refusals_write_nothing(bk, capsys, argv, line):
    two_owed_drop(bk)
    before = backlog_state_mod.path(bk.root).read_bytes()
    assert cli(capsys, "owed", *argv) == (2, f"refused: {line}\n")
    assert backlog_state_mod.path(bk.root).read_bytes() == before


@pytest.mark.usefixtures("main_session")
def test_mixed_marks_are_one_write(bk, capsys):
    two_owed_drop(bk)
    before = backlog_state_mod.path(bk.root).read_bytes()
    assert cli(capsys, "owed", "--filed", "B1.f1=#10", "--drop", "B1.f9", "--reason", "x")[0] == 2
    assert backlog_state_mod.path(bk.root).read_bytes() == before


@pytest.mark.usefixtures("main_session")
def test_drop_in_fleet_worker_refused(bk, capsys, monkeypatch):
    two_owed_drop(bk)
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "1")
    assert cli(capsys, "owed", "--drop", "B1.f1", "--reason", "x") == (
        2, "refused: sl backlog owed --drop runs only in the main session\n")


@pytest.mark.usefixtures("main_session")
def test_filed_takes_several_pairs(bk, capsys):
    two_owed_drop(bk)
    rc, out = cli(capsys, "owed", "--filed", "B1.f1=#10", "B1.u1=11", "--filed", "b2.d1=PIX-3")
    assert rc == 0
    assert out.startswith("filed: B1.f1 -> #10\nfiled: B1.u1 -> #11\nfiled: B2.d1 -> PIX-3\n"
                          "owed: 2 open, 3 filed, 0 done" + HINT)
    assert backlog_state_mod.batch(load(bk), "B1")["filed"] == {"f1": "#10", "u1": "#11"}


@pytest.mark.usefixtures("main_session")
def test_filed_wins_over_dropped_in_the_listing(bk, capsys):
    two_owed_drop(bk)
    assert cli(capsys, "owed", "--drop", "B1.f1", "--reason", "dup")[0] == 0
    rc, out = cli(capsys, "owed", "--filed", "B1.f1=#4")
    assert rc == 0 and "dropped:" not in out and "B1.f1 follow-up: fix a -> #4\n" in out


@pytest.mark.usefixtures("main_session")
def test_owed_items_names_dropped_only_when_dropped():
    d = {"round": ["B1"], "batches": [{"id": "B1", "state": "shipped", "followups": ["fix a", "fix b"], "dropped": {"f2": "dup"}}]}
    assert backlog.owed_items(d) == [
        {"id": "B1.f1", "batch": "B1", "kind": "follow-up", "text": "fix a", "filed": None, "done": False},
        {"id": "B1.f2", "batch": "B1", "kind": "follow-up", "text": "fix b", "filed": None, "done": False, "dropped": "dup"}]


@pytest.mark.usefixtures("main_session")
def test_dropped_undone_step_leaves_the_undone_count():
    b = {"id": "B2", "undone": ["x", "y", "z"], "undone_done": ["z"], "dropped": {"d1": "r"}}
    assert backlog_state_mod._undone_ids(b) == ["B2.d2"]


@pytest.mark.usefixtures("main_session")
def test_reset_clears_dropped():
    assert "dropped" in backlog_undo.CLEARED


@pytest.mark.usefixtures("main_session")
def test_followups_is_a_subcommand(capsys):
    with pytest.raises(SystemExit):
        backlog.main(["followups", "--help"])
    out = capsys.readouterr().out
    assert "--file" in out and "--allow TEXT" in out


# --- backlog_owed_verified_1615 -------------------------------------------------------------------------------------
# sl backlog owed --done takes unverified ids (#1615).

HEAD_OWED_VERIFIED = "owed: {} open, {} filed, {} done (sl backlog owed --filed ID=KEY marks one filed, --done ID marks a left-undone or unverified step done)"


def one_owed_verified(bk):
    seed(bk, data(shipped("B1", unverified=["check a (#3)", "check b (#4)"], undone=["x"]), round=["B1"]))


@pytest.mark.usefixtures("main_session")
def test_done_marks_unverified_step(bk, capsys):
    one_owed_verified(bk)
    rc, out = cli(capsys, "owed", "--done", "b1.U2")
    assert rc == 0 and "done: B1.u2: check b (#4)" in out
    b = backlog_state_mod.batch(load(bk), "B1")
    assert b["unverified_done"] == ["check b (#4)"] and b["unverified"] == ["check a (#3)", "check b (#4)"]
    assert "undone_done" not in b


@pytest.mark.usefixtures("main_session")
def test_done_unverified_twice_no_duplicate(bk, capsys):
    one_owed_verified(bk)
    cli(capsys, "owed", "--done", "B1.u2")
    cli(capsys, "owed", "--done", "B1.u2")
    assert backlog_state_mod.batch(load(bk), "B1")["unverified_done"] == ["check b (#4)"]


@pytest.mark.usefixtures("main_session")
def test_owed_lists_verified_under_done(bk, capsys):
    one_owed_verified(bk)
    cli(capsys, "owed", "--done", "B1.u1")
    rc, out = cli(capsys, "owed")
    assert out.splitlines() == [HEAD_OWED_VERIFIED.format(2, 0, 1), "B1.u2 unverified: check b (#4)", "B1.d1 left undone: x",
                                "done:", "B1.u1 unverified: check a (#3)"]


@pytest.mark.usefixtures("main_session")
def test_done_mixes_kinds_in_one_call(bk, capsys):
    one_owed_verified(bk)
    rc, out = cli(capsys, "owed", "--done", "B1.u1", "--done", "B1.d1")
    b = backlog_state_mod.batch(load(bk), "B1")
    assert rc == 0 and b["unverified_done"] == ["check a (#3)"] and b["undone_done"] == ["x"]


@pytest.mark.usefixtures("main_session")
def test_status_unverified_count_skips_marked(bk):
    b = shipped("B1", unverified=["a", "b", "c"], unverified_done=["a"], filed={"u2": "#5"})
    row = next(l for l in backlog_state_mod.status_lines(data(b, round=["B1"])) if l.lstrip().startswith("B1"))
    assert " unverified=1" in row and " unverified=3" not in row
    assert backlog_state_mod._unverified_ids({"id": "B1", "unverified": ["a", "b", "c"], "unverified_done": ["a"], "filed": {"u2": "#5"}}) == ["B1.u3"]
    assert backlog_state_mod._unverified_ids({"id": "B2", "unverified": ["a"], "dropped": {"u1": "gone"}}) == []


@pytest.mark.usefixtures("main_session")
def test_status_unverified_count_skips_dropped_and_omits_zero(bk):
    b1 = shipped("B1", unverified=["a", "b"], unverified_done=["a"], dropped={"u2": "gone"})
    b2 = shipped("B2", unverified=["a", "b"], dropped={"u1": "gone"})
    rows = backlog_state_mod.status_lines(data(b1, b2, round=["B1", "B2"]))
    r1 = next(l for l in rows if l.lstrip().startswith("B1"))
    r2 = next(l for l in rows if l.lstrip().startswith("B2"))
    assert " unverified=" not in r1
    assert " unverified=1" in r2


@pytest.mark.usefixtures("main_session")
def test_reset_clears_unverified_done():
    assert "unverified_done" in backlog_undo.CLEARED


# --- backlog_recheck_1377 -------------------------------------------------------------------------------------------

HITS_OFF = "SUPERLITE_IN_PROGRESS_LIVE"


def gh(monkeypatch, reply):
    def run(cmd, **kw):
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(backlog_tracker.subprocess, "run", run)


def shipped_recheck(bid, issues, open_, **kw):
    return {"id": bid, "topic": "t", "issues": issues, "files": [], "depends": [], "decisions": [],
            "state": "shipped", "version": "1.0", "open_issues": open_, **kw}


def gh_open(monkeypatch):
    import json
    body = {"data": {"repository": {"i812": {"state": "OPEN"}}}}
    gh(monkeypatch, SimpleNamespace(returncode=0, stdout=json.dumps(body), stderr=""))


def seed_recheck(bk, batches, outside=()):
    def fn(d):
        d["repo"] = "o/r"
        d["batches"] = batches
        d["outside"] = list(outside)
    bs.update(bs.path(bk.root), fn)


def test_open_now_names_gh_failure(monkeypatch):
    f = []
    gh(monkeypatch, SimpleNamespace(returncode=1, stdout="", stderr=""))
    assert backlog_tracker.open_now("o/r", [5], Path("."), failed=f) == [5]
    assert f == ["GitHub issue states not read (gh exit 1)"]
    f = []
    gh(monkeypatch, subprocess.TimeoutExpired("gh", 60))
    assert backlog_tracker.open_now("o/r", [5], Path("."), failed=f) == [5]
    assert f == ["GitHub issue states not read (gh timed out)"]


def test_open_now_names_jira_failure(monkeypatch):
    def boom(a):
        raise RuntimeError("not logged in")
    monkeypatch.setattr(backlog_base, "_acli", boom)
    f = []
    assert backlog_tracker.open_now("o/r", ["PIX-1"], Path("."), failed=f) == ["PIX-1"]
    assert f == ["Jira issue states not read (not logged in)"]
    monkeypatch.setattr(backlog_base, "_acli", lambda a: {"x": 1})
    f = []
    backlog_tracker.open_now("o/r", ["PIX-1"], Path("."), failed=f)
    assert f == ["Jira issue states not read (acli returned no list)"]


def test_open_now_no_repo():
    f = []
    assert backlog_tracker.open_now("", [5], Path("."), failed=f) == [5]
    assert f == ["GitHub issue states not read (no owner/repo for this backlog)"]


def test_open_now_quiet_without_list(monkeypatch):
    gh(monkeypatch, SimpleNamespace(returncode=1, stdout="", stderr=""))
    assert backlog_tracker.open_now("o/r", [5], Path(".")) == [5]


def test_status_names_failed_recheck_once(bk, capsys, monkeypatch):
    seed_recheck(bk, [shipped_recheck("B1", [1], ["PIX-1"]), shipped_recheck("B2", [2], ["PIX-2"])])
    def boom(a):
        raise RuntimeError("down")
    monkeypatch.setattr(backlog_base, "_acli", boom)
    rc, out = cli(capsys, "status")
    lines = [ln for ln in out.splitlines() if ln.startswith("re-check failed: ")]
    assert lines == ["re-check failed: Jira issue states not read (down); their markers stay as last read"]
    assert "OPEN PIX-1" in out and "OPEN PIX-2" in out


def out_entry(n=812, reason="not planned (in progress: worktree 812-x)"):
    return {"number": n, "title": "t", "reason": reason}


def test_status_drops_done_marker_and_gone_worktree(bk, capsys, monkeypatch):
    gh_open(monkeypatch)
    seed_recheck(bk, [shipped_recheck("B1", [1], ["PIX-1"])], [out_entry()])
    monkeypatch.setattr(backlog_base, "_acli", lambda a: [{"key": "PIX-1"}])
    monkeypatch.setenv(HITS_OFF, "1")
    monkeypatch.setattr(backlog_in_progress, "hits", lambda items, jira, root: ({}, []))
    rc, out = cli(capsys, "status")
    assert "OPEN PIX-1" not in out and "in progress" not in out and "re-check failed" not in out


def test_in_progress_label_updated(bk, monkeypatch):
    gh_open(monkeypatch)
    seed_recheck(bk, [], [out_entry()])
    monkeypatch.setenv(HITS_OFF, "1")
    monkeypatch.setattr(backlog_in_progress, "hits",
                        lambda items, jira, root: ({812: [{"kind": "branch", "name": "812-y"}]}, []))
    bl.refresh_open(bk.root)
    assert load(bk)["outside"][0]["reason"] == "not planned (in progress: branch 812-y)"


def test_in_progress_own_branch_ignored(bk, monkeypatch):
    gh_open(monkeypatch)
    seed_recheck(bk, [{"id": "B3", "topic": "t", "issues": [3], "files": [], "depends": [], "decisions": [],
               "state": "running", "branch": "superlite/b3-x"}], [out_entry()])
    monkeypatch.setenv(HITS_OFF, "1")
    monkeypatch.setattr(backlog_in_progress, "hits",
                        lambda items, jira, root: ({812: [{"kind": "branch", "name": "superlite/b3-x"}]}, []))
    bl.refresh_open(bk.root)
    assert load(bk)["outside"] == []


def test_in_progress_read_failure_keeps_entry(bk, monkeypatch):
    gh_open(monkeypatch)
    seed_recheck(bk, [], [out_entry()])
    monkeypatch.setenv(HITS_OFF, "1")
    msg = "in progress: worktrees and branches not read (git exit 128)"
    monkeypatch.setattr(backlog_in_progress, "hits", lambda items, jira, root: ({}, [msg]))
    f = []
    bl.refresh_open(bk.root, f)
    assert f == ["worktrees and branches not read (git exit 128)"]
    assert load(bk)["outside"] == [out_entry()]


def test_in_progress_gate_off(bk, monkeypatch):
    seed_recheck(bk, [], [out_entry()])
    monkeypatch.setenv(HITS_OFF, "0")
    def never(*a):
        raise AssertionError("hits called")
    monkeypatch.setattr(backlog_in_progress, "hits", never)
    bl.refresh_open(bk.root)
    assert load(bk)["outside"] == [out_entry()]


def test_not_own():
    hits = [{"kind": "branch", "name": "superlite/b3-x"}, {"kind": "worktree", "name": "/w/o", "branch": "fix/812"}]
    assert backlog_intake.not_own(hits, [{"branch": "superlite/b3-x", "worktree": "/w/b3"}]) == [hits[1]]


def test_split_shipped_unchanged():
    t = [{"number": 7, "title": "x", "busy": [{"kind": "branch", "name": "superlite/b3-x"}]}]
    kept, dropped, lines = backlog_intake.split_shipped(t, [{"branch": "superlite/b3-x"}], {}, [])
    assert [i["number"] for i in kept] == [7] and dropped == []


def test_in_progress_jira_failure_keeps_entry(bk, monkeypatch):
    entry = out_entry("PIX-9", "not planned (in progress: Jira status In Progress)")
    seed_recheck(bk, [], [entry])
    monkeypatch.setenv(HITS_OFF, "1")
    monkeypatch.setattr(backlog_base, "_acli", lambda a: [])
    msg = "in progress: Jira status not read (down); worktrees and branches still checked"
    monkeypatch.setattr(backlog_in_progress, "hits", lambda items, jira, root: ({}, [msg]))
    f = []
    bl.refresh_open(bk.root, f)
    assert f == ["Jira status not read (down)"]
    assert load(bk)["outside"] == [entry]


# --- backlog_scratch_614 --------------------------------------------------------------------------------------------
# #614: the backlog worktree cleanup sweeps Xcode build folders from the worktree's session scratchpads.

@pytest.fixture
def sweep(monkeypatch, tmp_path):
    """Swappable: a fake sweep by default, the real trees.sweep_scratch_builds with SUPERLITE_REAL=1."""
    import os
    if os.environ.get("SUPERLITE_REAL") == "1":
        monkeypatch.setenv("SUPERLITE_SCRATCH_HOME", str(tmp_path / "scratch"))
        return None
    calls = []

    def fake(wt, home=None):
        calls.append(str(wt))
        return (1, 0)
    monkeypatch.setattr(trees, "sweep_scratch_builds", fake, raising=False)
    return calls


def test_cleanup_sweeps_scratch_builds(sweep, tmp_path, capsys):
    wt = tmp_path / "wt"; wt.mkdir()
    home = tmp_path / "scratch"
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(wt))  # Claude Code's scratchpad naming: every non-alphanumeric character is "-"
    dd = home / slug / "s" / "scratchpad" / "dd"
    (dd / "Build").mkdir(parents=True); (dd / "Logs").mkdir()
    assert backlog_run.project_cleanup(tmp_path, wt, "b", "B1") is None
    assert capsys.readouterr().out == "B1 scratch builds: removed 1 folder(s), 0.0 GB\n"
    if sweep is None:
        assert not dd.exists()
    else:
        assert sweep == [str(wt)]


def test_sweep_runs_without_cleanup_cmd(sweep, tmp_path):
    wt = tmp_path / "wt"; wt.mkdir()
    assert not (tmp_path / ".superlite" / "cleanup-cmd.json").exists()
    assert backlog_run.project_cleanup(tmp_path, wt, "b", "B1") is None
    if sweep is not None:
        assert sweep == [str(wt)]


def test_sweep_error_never_fails_cleanup(tmp_path, monkeypatch, capsys):
    def boom(wt, home=None):
        raise OSError("disk")
    monkeypatch.setattr(trees, "sweep_scratch_builds", boom, raising=False)
    wt = tmp_path / "wt"; wt.mkdir()
    sd = tmp_path / ".superlite"; sd.mkdir()
    (sd / "cleanup-cmd.json").write_text(json.dumps({"cleanup": "touch ran"}))
    assert backlog_run.project_cleanup(tmp_path, wt, "b", "B1") is None
    assert capsys.readouterr().out == ""
    assert (wt / "ran").exists()


# --- backlog_steps_answer_674 ---------------------------------------------------------------------------------------

QT = "Store assets?"
STEP = {"runs": "main", "command": "git lfs install"}
OPTS = [{"label": "Git LFS (Recommended)", "description": "main installs git-lfs", **STEP}, {"label": "Plain git", "description": "no tool"}]
QS = {"B1: " + QT: {"question": "B1: " + QT, "options": OPTS}}


def test_answer_steps_examples():
    k = "B1: " + QT
    assert backlog_answer.answer_steps({"answers": {k: "Git LFS"}}, {k: "Git LFS"}, QS) == ({k: STEP}, "")
    s = {"runs": "user", "command": "gh auth login", "why": "sign in"}
    assert backlog_answer.answer_steps({"answers": {"Q": "own text"}, "steps": {"Q": s}}, {"Q": "own text"}, {}) == ({"Q": s}, "")
    assert backlog_answer.answer_steps({"answers": {"Q": "x"}, "steps": {"Other": {"runs": "main", "command": "c"}}}, {"Q": "x"}, {}) == (
        {}, "steps: Other is not answered in this file")


def test_answer_steps_bad_map():
    assert backlog_answer.answer_steps({"steps": "x"}, {"Q": "x"}, {}) == ({}, "steps: an object {question: {runs, command, why}}")
    assert backlog_answer.answer_steps({"steps": {"Q": {"runs": "lead", "command": "c"}}}, {"Q": "x"}, {}) == ({}, "steps Q runs: main or user")


def test_option_step_with_note():
    k = "B1: " + QT
    assert backlog_answer.answer_steps({}, {k: "Git LFS; note: fine"}, QS) == ({k: STEP}, "")


def test_add_steps():
    b = {"id": "B1"}
    assert backlog_answer.add_steps(b, {QT: dict(STEP)}) == 1
    assert b["main_steps"] == [{**STEP, "question": QT}]
    assert backlog_answer.add_steps(b, {"Again?": dict(STEP)}) == 0


def test_steps_text():
    assert backlog_answer.steps_text({"Q": STEP}) == ("Steps for main or Max (never run one yourself; write each you cannot see done as one "
                                          "`Left undone: main runs this: <command>` line into .superlite/notes.md now): main runs this: git lfs install.")
    assert backlog_answer.steps_text({}) == ""


def cli_steps_answer(capsys, *argv):
    rc = backlog.main(list(argv))
    return rc, capsys.readouterr().out


def load_steps_answer(bk):
    return backlog_state_mod.load(backlog_state_mod.path(bk.root))


def planned_steps_answer(bk, capsys, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(backlog_base, "_root", lambda: bk.root)
    d = [{"questions": [{"question": QT, "header": "Assets", "options": copy.deepcopy(OPTS)}]}]
    put(bk, mk("B1", ["a.py"], decisions=d), approved=None)


def answer_file(tmp_path, answers, **kw):
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"answers": answers, "by": "user", **kw}))
    return str(f)


def test_decide_records_option_step(bk_other_slug, capsys, tmp_path, monkeypatch):
    planned_steps_answer(bk_other_slug, capsys, monkeypatch)
    rc, out = cli_steps_answer(capsys, "decide", "--file", answer_file(tmp_path, {"B1: " + QT: "Git LFS"}))
    assert rc == 0 and out.rstrip().endswith(", 1 main steps (sl backlog status lists them)")
    assert get(bk_other_slug, "B1")["main_steps"] == [{**STEP, "question": QT}]


def test_decide_plain_option_no_step(bk_other_slug, capsys, tmp_path, monkeypatch):
    planned_steps_answer(bk_other_slug, capsys, monkeypatch)
    assert cli_steps_answer(capsys, "decide", "--file", answer_file(tmp_path, {"B1: " + QT: "Plain git"}))[0] == 0
    assert "main_steps" not in get(bk_other_slug, "B1")


def test_decide_explicit_step_wins(bk_other_slug, capsys, tmp_path, monkeypatch):
    planned_steps_answer(bk_other_slug, capsys, monkeypatch)
    f = answer_file(tmp_path, {"B1: " + QT: "Git LFS"}, steps={"B1: " + QT: {"runs": "user", "command": "gh auth login"}})
    assert cli_steps_answer(capsys, "decide", "--file", f)[0] == 0
    assert get(bk_other_slug, "B1")["main_steps"] == [{"runs": "user", "command": "gh auth login", "question": QT}]


def test_decide_step_on_ship_refused(bk_other_slug, capsys, tmp_path, monkeypatch):
    planned_steps_answer(bk_other_slug, capsys, monkeypatch)
    before = backlog_state_mod.path(bk_other_slug.root).read_text()
    f = answer_file(tmp_path, {backlog_state_mod.SHIP_Q: "Approve shipping"}, steps={backlog_state_mod.SHIP_Q: STEP})
    assert cli_steps_answer(capsys, "decide", "--file", f) == (2, f"BLOCKED: steps: {backlog_state_mod.SHIP_Q[:60]} takes no step\n")
    assert backlog_state_mod.path(bk_other_slug.root).read_text() == before


def test_decide_print_strips_step_keys(bk_other_slug, capsys, tmp_path, monkeypatch):
    planned_steps_answer(bk_other_slug, capsys, monkeypatch)
    rc = backlog.main(["decide", "--print"])
    cap = capsys.readouterr()
    assert rc == 0 and '"runs"' not in cap.out and '"command"' not in cap.out
    assert 'step: "B1: Store assets?" / "Git LFS (Recommended)": main runs this: git lfs install' in cap.err


def test_decide_print_batch_strips_step_keys(bk_other_slug, capsys, tmp_path, monkeypatch):
    planned_steps_answer(bk_other_slug, capsys, monkeypatch)
    wt = tmp_path / "wt"
    (wt / ".superlite").mkdir(parents=True)
    (wt / ".superlite" / "question.json").write_text(json.dumps({"questions": [{"question": QT, "header": "Assets", "options": OPTS}]}))
    backlog_state_mod.update(backlog_state_mod.path(bk_other_slug.root), lambda d: backlog_state_mod.batch(d, "B1").update({"worktree": str(wt)}))
    rc = backlog.main(["decide", "--print", "--batch", "B1"])
    cap = capsys.readouterr()
    assert rc == 0 and '"runs"' not in cap.out and '"command"' not in cap.out
    assert 'step: "Store assets?" / "Git LFS (Recommended)": main runs this: git lfs install' in cap.err


def test_answer_writes_steps(bk_other_slug, capsys):
    wt = running(bk_other_slug)
    backlog_state_mod.update(backlog_state_mod.path(bk_other_slug.root), lambda d: backlog_state_mod.batch(d, "B1").update({"state": "needs_decision"}))
    (wt / ".superlite" / "question.json").write_text(json.dumps({"questions": [{"question": QT, "header": "Assets", "options": OPTS}]}))
    f = bk_other_slug.root / "a.json"
    f.write_text(json.dumps({"answers": {QT: "Git LFS"}, "by": "user"}))
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 0
    assert json.loads((wt / ".superlite" / "answer-1.json").read_text())["steps"] == {QT: STEP}
    sent = [c for c in bk_other_slug.calls if c[0] == "text"]
    assert any("main runs this: git lfs install" in " ".join(map(str, c[1])) for c in sent)
    assert get(bk_other_slug, "B1")["main_steps"] == [{**STEP, "question": QT}]


def test_answer_without_step_writes_none(bk_other_slug, capsys):
    wt = running(bk_other_slug)
    backlog_state_mod.update(backlog_state_mod.path(bk_other_slug.root), lambda d: backlog_state_mod.batch(d, "B1").update({"state": "needs_decision"}))
    (wt / ".superlite" / "question.json").write_text(json.dumps({"questions": [{"question": QT, "header": "Assets", "options": OPTS}]}))
    f = bk_other_slug.root / "a.json"
    f.write_text(json.dumps({"answers": {QT: "Plain git"}, "by": "user"}))
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 0
    assert "steps" not in json.loads((wt / ".superlite" / "answer-1.json").read_text())


def test_added_lines_keep_step_lines(monkeypatch):
    from superlite.backlog import state as backlog_state
    rows = ["batch | issues | state | lead | PR | next", "B3 | #9 | planned | - | - | start",
            "step B3: main runs this: c (#9)", "step B1: main runs this: d (#1)"]
    monkeypatch.setattr(backlog_state, "status_lines", lambda *a, **k: rows)
    got = backlog.added_lines({}, ["B3"], None)
    assert rows[2] in got and rows[1] in got and rows[3] not in got


# --- backlog_steps_brief_674 ----------------------------------------------------------------------------------------

CTX = {"sl": "/x/sl", "repo": "o/r", "backlog_md": "/x/backlog.md", "titles": {"12": "Twelve"}, "summaries": [],
       "approved": {"by": "AskUserQuestion", "time": "t"}}
ONE = {"id": "B1", "topic": "t", "issues": [12], "files": ["a.py"], "decisions": []}
STEPS = [{"issues": [12], "runs": "main", "command": "git lfs install", "why": "LFS hooks"},
         {"runs": "user", "command": "gh auth login", "question": "Who signs in?"}]


def test_lead_brief_rule_always():
    t = backlog_brief.lead_brief(ONE, {**CTX, "text": "default"})
    assert t.count(backlog_brief.STEPS_RULE) == 1 and backlog_brief.STEPS_HEAD not in t
    assert "main runs this: <command>" in backlog_brief.STEPS_RULE


def test_lead_brief_lists_steps():
    lines = backlog_brief.lead_brief({**ONE, "main_steps": STEPS}, {**CTX, "text": "default"}).splitlines()
    i = lines.index(backlog_brief.STEPS_RULE)
    assert lines[i + 1:i + 4] == [backlog_brief.STEPS_HEAD, "- main runs this: git lfs install (#12: LFS hooks)",
                                  "- Max runs this: gh auth login (decision: Who signs in?)"]


def test_lead_brief_steps_control_chars():
    t = backlog_brief.lead_brief({**ONE, "main_steps": [{"issues": [12], "runs": "main", "command": "x", "why": "a\x07b"}]}, CTX)
    assert "(#12: ab)" in t and "\x07" not in t


def test_lean_brief_has_steps():
    t = backlog_brief.lead_brief({**ONE, "main_steps": STEPS}, {**CTX, "text": "lean"})
    assert backlog_brief.LEAN_BUILD.format(sl="/x/sl")[:20] in t
    assert t.count(backlog_brief.STEPS_RULE) == 1 and "- main runs this: git lfs install (#12: LFS hooks)" in t


def test_triage_brief_names_main_steps():
    t = backlog_brief.triage_brief([{"number": 1, "title": "t"}], {"repo": "r", "max_batches": 2})
    assert backlog_brief.TRIAGE_RUN in t
    for s in ("main_steps", '"runs"', '"command"', '"files": ["<path>"], "append_only": [], "depends": [], "main_steps": [], "decisions"'):
        assert s in t, s


def test_steps_block_follows_attribution():
    t = backlog_brief.lead_brief({**ONE, "main_steps": STEPS, "answers": {"Q?": "x"}, "answered_by": {"Q?": "main"}}, {**CTX, "note": "n"})
    assert backlog_brief.MAIN_HEAD + "\n- Q?: x\n" + backlog_brief.ATTRIBUTION + "\n" + backlog_brief.STEPS_RULE + "\n" + backlog_brief.STEPS_HEAD + "\n" in t
    assert t.index(backlog_brief.STEPS_HEAD) < t.index(backlog_brief.NOTE_HEAD)


# --- backlog_steps_checks_674 ---------------------------------------------------------------------------------------

CMD = "command: 1 to 300 characters, one line"


def prop_steps_checks(steps=None, **kw):
    b = {"id": "B1", "topic": "t", "issues": [12], "files": ["a.py"], "depends": []}
    if steps is not None:
        b["main_steps"] = steps
    b.update(kw)
    return {"batches": [b]}


def test_check_step_ok():
    s = {"runs": "main", "command": "git lfs install", "why": "LFS hooks"}
    assert backlog_checks.check_step(s, "B1 main_steps 1") == (s, [])


def test_check_step_errors():
    assert backlog_checks.check_step({"runs": "lead", "command": ""}, "x") == (None, ["x runs: main or user", "x " + CMD])


def test_check_step_drops_unknown():
    got = backlog_checks.check_step({"issues": [12], "runs": "user", "command": "gh auth login", "sudo": True}, "B1 main_steps 1", [12, 13])
    assert got == ({"issues": [12], "runs": "user", "command": "gh auth login"}, [])


def test_check_step_issues_subset():
    err = ["w issues: a non-empty list of this batch's issues"]
    assert backlog_checks.check_step({"issues": [99], "runs": "main", "command": "c"}, "w", [12]) == (None, err)
    assert backlog_checks.check_step({"issues": [12], "runs": "main", "command": "c"}, "w", []) == (None, err)


def test_command_one_line():
    assert backlog_checks.check_step({"runs": "main", "command": "a\nb"}, "w") == (None, ["w " + CMD])
    assert backlog_checks.check_step({"runs": "main", "command": "c" * 301}, "w") == (None, ["w " + CMD])
    assert backlog_checks.check_step({"runs": "main", "command": "c" * 300}, "w")[1] == []


def test_why_limits():
    e = ["w why: 0 to 200 characters, one line"]
    assert backlog_checks.check_step({"runs": "main", "command": "c", "why": "x" * 201}, "w") == (None, e)
    assert backlog_checks.check_step({"runs": "main", "command": "c", "why": "a\x07"}, "w") == (None, e)


def test_not_an_object():
    assert backlog_checks.check_step("x", "w") == (None, ["w: not an object"])


def q(opt):
    return {"questions": [{"question": "Q", "header": "H", "options": [opt, {"label": "B"}]}]}


def test_option_runs_needs_command():
    errs = backlog_checks.check_question(q({"label": "A", "runs": "main"}))
    assert "q1 option 1 command: 1 to 300 characters, one line" in errs


def test_clean_question_keeps_option_step():
    c = backlog_checks.clean_question(q({"label": "A", "runs": "main", "command": "x", "junk": 1}))
    assert c["questions"][0]["options"][0] == {"label": "A", "runs": "main", "command": "x"}


def test_proposal_main_steps_stored():
    st = [{"issues": [12], "runs": "main", "command": "git lfs install", "why": "LFS"}]
    out, errs = backlog_checks.check_proposal(prop_steps_checks(st), {12})
    assert errs == [] and out[0]["main_steps"] == st
    for p in (prop_steps_checks([]), prop_steps_checks()):
        out, errs = backlog_checks.check_proposal(p, {12})
        assert errs == [] and "main_steps" not in out[0]


def test_proposal_main_steps_errors():
    assert backlog_checks.check_proposal(prop_steps_checks("x"), {12})[1] == ["B1: main_steps must be a list"]
    nine = [{"issues": [12], "runs": "main", "command": "c"}] * 9
    assert "B1: main_steps: at most 8 entries" in backlog_checks.check_proposal(prop_steps_checks(nine), {12})[1]
    bad = [{"issues": [12], "runs": "lead", "command": "c"}]
    assert "B1 main_steps 1 runs: main or user" in backlog_checks.check_proposal(prop_steps_checks(bad), {12})[1]


def test_step_line():
    assert backlog_checks.step_line({"runs": "main", "command": "git lfs install"}) == "main runs this: git lfs install"
    assert backlog_checks.step_line({"runs": "user", "command": "gh auth login"}) == "Max runs this: gh auth login"


def test_ask_shape():
    inp = {"questions": [{"question": "Store assets?", "header": "Assets", "options": [
        {"label": "Git LFS (Recommended)", "description": "main installs git-lfs", "runs": "main", "command": "git lfs install"},
        {"label": "Plain git", "description": "no tool"}]}]}
    keep = copy.deepcopy(inp)
    out, lines = backlog_checks.ask_shape(inp)
    assert inp == keep
    assert out["questions"][0]["options"] == [{"label": "Git LFS (Recommended)", "description": "main installs git-lfs"},
                                              {"label": "Plain git", "description": "no tool"}]
    assert lines == ['step: "Store assets?" / "Git LFS (Recommended)": main runs this: git lfs install']
    plain = {"questions": [{"question": "Q", "header": "H", "multiSelect": False, "options": [{"label": "A"}, {"label": "B"}]}]}
    assert backlog_checks.ask_shape(plain) == (plain, [])


def test_runs_unhashable_is_an_error():
    assert backlog_checks.check_step({"runs": ["main"], "command": "c"}, "w") == (None, ["w runs: main or user"])
    assert backlog_checks.check_step({"runs": {"a": 1}, "command": "c"}, "w") == (None, ["w runs: main or user"])
    out, lines = backlog_checks.ask_shape(q({"label": "A", "runs": ["main"], "command": "x"}))
    assert lines == [] and "runs" not in out["questions"][0]["options"][0]


def test_option_step_error_names_its_own_position():
    twin = {"label": "A", "runs": "lead", "command": "x"}
    errs = backlog_checks.check_question({"questions": [{"question": "Q", "header": "H", "options": [{"label": "B", "runs": "lead", "command": "x"}, dict(twin)]}]})
    assert "q1 option 1 runs: main or user" in errs and "q1 option 2 runs: main or user" in errs
    same = {"label": "A", "runs": "lead", "command": "x"}
    errs = backlog_checks.check_question({"questions": [{"question": "Q", "header": "H", "options": [same, dict(same)]}]})
    assert "q1 option 2 runs: main or user" in errs


# --- backlog_steps_jira_1095 ----------------------------------------------------------------------------------------
# #1095: a Jira-source plan's main_steps name the batch's Jira keys; a bare number is matched to its key or named.

KEYS = {1: "PIX-123", 2: "PIX-7"}
GEN = "w issues: a non-empty list of this batch's issues"


def step(issues):
    return {"issues": issues, "runs": "main", "command": "git lfs install"}


def test_key_kept_and_upper_cased():
    assert backlog_checks.check_step(step(["PIX-7"]), "w", [1, 2], KEYS) == (step(["PIX-7"]), [])
    assert backlog_checks.check_step(step(["pix-123"]), "w", [1, 2], KEYS) == (step(["PIX-123"]), [])


def test_bare_number_matches_its_key_not_the_index():
    assert backlog_checks.check_step(step([123, 7]), "w", [1, 2], KEYS) == (step(["PIX-123", "PIX-7"]), [])
    assert backlog_checks.check_step(step([1]), "w", [1, 2], KEYS) == (None, ["w issues: 1 matches no Jira key of this batch (PIX-123, PIX-7)"])


def test_same_issue_twice_kept_once():
    assert backlog_checks.check_step(step([123, "PIX-123"]), "w", [1, 2], KEYS) == (step(["PIX-123"]), [])


def test_key_of_another_batch_named():
    assert backlog_checks.check_step(step(["PIX-7"]), "w", [1], KEYS) == (None, ["w issues: PIX-7 is not one of this batch's issues (PIX-123)"])


def test_number_two_keys_share_is_named():
    keys = {1: "PIX-5", 2: "ABC-5"}
    assert backlog_checks.check_step(step([5]), "w", [1, 2], keys) == (None, ["w issues: 5 matches PIX-5 and ABC-5; write the key"])


def test_empty_or_odd_items_keep_the_old_message():
    for bad in ([], "PIX-7", [True], [None], [1.5]):
        assert backlog_checks.check_step(step(bad), "w", [1, 2], KEYS) == (None, [GEN])


def test_without_keys_numbers_only_as_before():
    assert backlog_checks.check_step(step(["PIX-7"]), "w", [12]) == (None, [GEN])
    assert backlog_checks.check_step(step([12]), "w", [12]) == (step([12]), [])


def test_proposal_stores_keys():
    p = {"batches": [{"id": "B1", "topic": "t", "issues": [1, 2], "files": ["a.py"], "depends": [], "main_steps": [step([7])]}]}
    out, errs = backlog_checks.check_proposal(p, {1, 2}, keys=KEYS)
    assert errs == [] and out[0]["main_steps"] == [step(["PIX-7"])] and out[0]["issues"] == [1, 2]


def test_plan_stores_step_keys(jk, capsys):
    jk.batches = [{**JB, "main_steps": [step(["PIX-2"]), {"issues": [1], "runs": "user", "command": "acli jira auth login"}]}]
    rc, out = cli(capsys, "plan", "--jql", "x")
    assert rc == 0, out
    assert load(jk)["batches"][0]["main_steps"] == [step(["PIX-2"]), {"issues": ["PIX-1"], "runs": "user", "command": "acli jira auth login"}]
    assert "step B1: main runs this: git lfs install (PIX-2)" in out and "step B1: Max runs this: acli jira auth login (PIX-1)" in out


def test_plan_names_an_unmatched_number(jk, capsys):
    jk.batches = [{**JB, "main_steps": [step([9])]}]
    rc, out = cli(capsys, "plan", "--jql", "x")
    assert rc == 3 and "B1 main_steps 1 issues: 9 matches no Jira key of this batch (PIX-1, PIX-2)" in out


# --- backlog_steps_status_674 ---------------------------------------------------------------------------------------

S1 = {"issues": [12], "runs": "main", "command": "git lfs install", "why": "LFS hooks"}
S2 = {"runs": "user", "command": "gh auth login", "question": "Who signs in?"}
L1 = "step B2: main runs this: git lfs install (#12: LFS hooks)"


def data_steps(*batches, **kw):
    return {**backlog_state_mod.default(), "repo": "o/r", "batches": list(batches), **kw}


def test_step_lines_examples():
    assert backlog_state_mod.step_lines([{"id": "B2", "state": "planned", "main_steps": [S1]}]) == [L1]
    assert backlog_state_mod.step_lines([{"id": "B3", "state": "running", "main_steps": [S2]}]) == ["step B3: Max runs this: gh auth login (decision: Who signs in?)"]
    assert backlog_state_mod.step_lines([{"id": "B4", "state": "shipped", "main_steps": [{"runs": "main", "command": "x"}]}]) == []


def test_status_lines_print_steps():
    d = data_steps(b("B1", ["a.py"], "shipped"), b("B2", ["b.py"], main_steps=[S1]),
             outside=[{"number": 9, "title": "t", "reason": "too big"}])
    lines = backlog_state_mod.status_lines(d)
    i = lines.index(L1)
    assert lines[i - 1].startswith("B2 |") and lines[i + 1].startswith("too big")


def test_status_why_cut():
    why = " ".join(["word"] * 40)[:200]
    ln = backlog_state_mod.step_lines([{"id": "B2", "state": "planned", "main_steps": [{**S1, "why": why}]}])[0]
    cut = ln.split("(#12: ")[1][:-1]
    assert len(cut) <= 80 and why.startswith(cut) and cut.endswith("word")


def test_status_strips_control_chars():
    ln = backlog_state_mod.step_lines([{"id": "B2", "state": "planned", "main_steps": [{"runs": "main", "command": "a\x07b"}]}])
    assert ln == ["step B2: main runs this: a b"]


def test_plan_prints_steps():
    d = data_steps(b("B2", ["b.py"], main_steps=[S1]))
    assert L1 in backlog_state_mod.status_lines(d)


# --- backlog_undo_586 -----------------------------------------------------------------------------------------------

def test_unskip_removes_int_and_key():
    d = {"skipped": [5, "PIX-1"], "batches": []}
    assert backlog_undo.unskip_issue(d, 5) == ("unskipped #5: the next sl backlog plan triages it again; "
                                               "sl backlog plan --issues 5 --add plans it now")
    assert d["skipped"] == ["PIX-1"]
    assert backlog_undo.unskip_issue(d, "PIX-1").startswith("unskipped PIX-1: ")
    assert "--issues PIX-1 --add" in backlog_undo.unskip_issue({"skipped": ["PIX-1"]}, "PIX-1")


def test_unskip_not_skipped():
    with pytest.raises(ValueError, match="PIX-2 is not skipped"):
        backlog_undo.unskip_issue({"skipped": []}, "PIX-2")
    with pytest.raises(ValueError, match="#7 is not skipped"):
        backlog_undo.unskip_issue({"skipped": [5]}, 7)


FULL = {"id": "B1", "state": "running", "lead": "W1", "agent": "sl-m-W1", "branch": "superlite/b1-t", "pr": 7,
        "version": "1.0", "since": 5, "ship_runs": 2, "questions": 3, "merged": False, "reason": "x",
        "reprompted": True, "question_reprompted": True, "gone_seen": {"a": 1}, "gone_workers": ["W2"],
        "open_issues": [1], "followups": ["f"], "undone": ["u"], "undone_done": ["u"], "unverified_done": ["v"], "cleaned": True, "parked_by": "main", "parked_at": 1,
        "issues": [1, 2], "files": ["a"], "depends": ["B0"], "decisions": [{"questions": []}], "answers": {"q": "a"},
        "answered_by": {"q": "main"}}


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "root"; (root / ".superlite").mkdir(parents=True)
    wt = tmp_path / "wt"; wt.mkdir()
    b = {**FULL, "worktree": str(wt), "pr": None}
    p = backlog_state_mod.path(root)
    p.write_text(json.dumps({**backlog_state_mod.default(), "repo": "o/r", "batches": [b]}))
    e = types.SimpleNamespace(root=root, wt=wt, p=p, git=[], calls=[], states=[{"sl-m-W1": "idle"}, {}],
                              git_rc={}, released=[], cleanup=None)
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(backlog_undo, "_sleep", lambda s: None)

    def run(cmd, cwd):
        e.git.append(cmd)
        key = " ".join(cmd[1:3])
        rc, msg = e.git_rc.get(key, (0, ""))
        if cmd[1:3] == ["worktree", "remove"] and rc == 0:
            pass
        return rc, msg
    monkeypatch.setattr(backlog_shipped, "_run", run)
    monkeypatch.setattr(backlog_shipped, "project_cleanup", lambda r, w, br, bid: e.cleanup)
    monkeypatch.setattr(fleet, "stop", lambda sd, ids=None, all_=False, **k: e.calls.append(("stop", str(sd), ids, all_)))
    monkeypatch.setattr(fleet_state, "workers", lambda sd, state=None: {"W1": {"pane_id": "p1"}})
    monkeypatch.setattr(stores_fleet, "workers", lambda sd, state=None: {"W1": {"pane_id": "p1"}})

    def states():
        if isinstance(e.states, Exception):
            raise e.states
        return e.states[0] if len(e.states) == 1 else e.states.pop(0)
    monkeypatch.setattr(fleet.hc, "agent_states", states)
    monkeypatch.setattr(fleet.hc, "exit_agent", lambda n, slash=False: e.calls.append(("exit", n) if slash else ("exit-lean", n)))
    monkeypatch.setattr(fleet.hc, "close_pane", lambda pid: e.calls.append(("close", pid)))
    monkeypatch.setattr(ship_lock, "release", lambda lp, bid: e.released.append((lp, bid)))
    return e


def batch_undo(e):
    return json.loads(e.p.read_text())["batches"][0]


def test_reset_happy_path(env):
    rc, lines = backlog_undo.reset_batch(env.root, "B1")
    assert rc == 0
    assert lines == ["B1 lead W1 stopped", f"B1 worktree {env.wt} removed", "B1 branch superlite/b1-t deleted",
                     "B1 reset: planned; sl backlog start B1 starts a fresh lead in a fresh worktree"]
    assert ["git", "worktree", "remove", str(env.wt)] in env.git
    assert ["git", "branch", "-d", "superlite/b1-t"] in env.git


def test_reset_clears_run_fields_keeps_decisions(env):
    backlog_undo.reset_batch(env.root, "B1")
    b = batch_undo(env)
    assert b["state"] == "planned"
    for k in ("lead", "agent", "worktree", "branch", "pr", "version"):
        assert b[k] is None
    for k in ("since", "ship_runs", "questions"):
        assert b[k] == 0
    assert b["merged"] is False and b["reason"] == ""
    for k in ("reprompted", "question_reprompted", "gone_seen", "gone_workers", "open_issues", "followups", "undone", "undone_done", "unverified_done",
              "cleaned", "parked_by", "parked_at"):
        assert k not in b
    for k in ("issues", "files", "depends", "decisions", "answers", "answered_by"):
        assert b[k] == FULL[k]


def test_reset_keeps_work_and_parks(env):
    env.git_rc["worktree remove"] = (1, "x\nfatal: contains modified or untracked files")
    rc, lines = backlog_undo.reset_batch(env.root, "B1")
    assert rc == 3
    assert lines == ["B1 lead W1 stopped",
                     f"B1 worktree {env.wt} kept: fatal: contains modified or untracked files",
                     "BLOCKED: B1 parked: reset kept its worktree; sl backlog reset B1 --discard drops it, "
                     "sl backlog start B1 resumes it"]
    b = batch_undo(env)
    assert b["state"] == "parked" and b["worktree"] == str(env.wt) and b["branch"] == "superlite/b1-t"
    assert b["lead"] is None and b["agent"] is None and b["since"] == 0
    assert b["reprompted"] is False and b["question_reprompted"] is False


def test_reset_keeps_unmerged_branch(env):
    env.git_rc["branch -d"] = (1, "error: not fully merged")
    rc, lines = backlog_undo.reset_batch(env.root, "B1")
    assert rc == 3
    assert "B1 branch superlite/b1-t kept (not merged)" in lines
    assert lines[-1].startswith("BLOCKED: B1 parked: reset kept its branch;")
    assert batch_undo(env)["state"] == "parked" and batch_undo(env)["branch"] == "superlite/b1-t"


def test_discard_forces(env):
    backlog_undo.reset_batch(env.root, "B1", discard=True)
    assert ["git", "worktree", "remove", "--force", str(env.wt)] in env.git
    assert ["git", "branch", "-D", "superlite/b1-t"] in env.git


def test_lead_still_live_blocks_without_change(env):
    env.states = [{"sl-m-W1": "idle"}]
    before = env.p.read_text()
    rc, lines = backlog_undo.reset_batch(env.root, "B1")
    assert (rc, lines) == (3, ["BLOCKED: B1 lead W1 still runs after stop; close its Herdr pane, then rerun "
                               "sl backlog reset B1"])
    assert env.p.read_text() == before
    assert ("stop", str(env.root / ".superlite"), ["W1"], False) in env.calls
    assert env.calls.count(("exit", "sl-m-W1")) == 1 and env.calls.count(("close", "p1")) == 1
    assert env.git == []


def test_herdr_down_blocks(env):
    env.states = fleet.hc.HerdrError("E", "down")
    before = env.p.read_text()
    rc, lines = backlog_undo.reset_batch(env.root, "B1")
    assert (rc, lines) == (3, ["BLOCKED: Herdr not reachable (E: down); B1 keeps its state"])
    assert env.p.read_text() == before


def test_refusals(env, monkeypatch):
    before = env.p.read_text()
    assert backlog_undo.reset_batch(env.root, "B9") == (2, ["refused: unknown batch B9"])
    for patch, msg in (({"state": "shipped"}, "refused: B1 is shipped"),
                       ({"merged": True, "pr": 7}, "refused: B1 merged PR #7; sl backlog wait records it as shipped"),
                       ({"state": "planned", "lead": None, "worktree": None, "agent": None},
                        "refused: B1 is planned; nothing to reset")):
        d = json.loads(before); d["batches"][0].update(patch); env.p.write_text(json.dumps(d))
        snap = env.p.read_text()
        assert backlog_undo.reset_batch(env.root, "B1") == (2, [msg])
        assert env.p.read_text() == snap
    env.p.write_text(before)
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    assert backlog_undo.reset_batch(env.root, "B1") == (2, ["refused: sl backlog reset runs only in the main session"])
    assert env.p.read_text() == before and env.git == []


def test_main_checkout_is_never_removed(env):
    d = json.loads(env.p.read_text()); d["batches"][0]["worktree"] = str(env.root); env.p.write_text(json.dumps(d))
    rc, lines = backlog_undo.reset_batch(env.root, "B1")
    assert rc == 3 and f"B1 worktree {env.root} kept: it is the main checkout" in lines
    assert not any(c[1:3] == ["worktree", "remove"] for c in env.git)


def test_missing_worktree_prunes_then_deletes_branch(env):
    env.wt.rmdir()
    rc, lines = backlog_undo.reset_batch(env.root, "B1")
    assert rc == 0
    assert env.git == [["git", "worktree", "prune"], ["git", "branch", "-d", "superlite/b1-t"]]


def test_parked_by_main_unparks(env):
    d = json.loads(env.p.read_text())
    d["batches"][0].update({"state": "parked", "reason": "dup", "parked_by": "main", "lead": None, "agent": None,
                            "worktree": None, "branch": None})
    env.p.write_text(json.dumps(d))
    rc, lines = backlog_undo.reset_batch(env.root, "B1")
    assert (rc, lines) == (0, ["B1 reset: planned; sl backlog start B1 starts a fresh lead in a fresh worktree"])
    assert batch_undo(env)["state"] == "planned" and "parked_by" not in batch_undo(env)


def test_ship_lock_released(env):
    backlog_undo.reset_batch(env.root, "B1")
    assert env.released == [(ship_lock.lock_path("o/r"), "B1")]


def test_cleanup_failure_line_shown(env):
    env.cleanup = "B1 project cleanup: exit 1"
    _, lines = backlog_undo.reset_batch(env.root, "B1")
    assert "B1 project cleanup: exit 1" in lines


def test_main_checkout_fleet_is_not_stopped(env):
    (env.root / ".superlite").mkdir(exist_ok=True)
    d = json.loads(env.p.read_text()); d["batches"][0]["worktree"] = str(env.root); env.p.write_text(json.dumps(d))
    backlog_undo.reset_batch(env.root, "B1")
    assert not any(c[0] == "stop" and c[3] for c in env.calls)


def test_fleet_stop_systemexit_still_blocks(env, monkeypatch):
    env.states = [{"sl-m-W1": "idle"}]

    def boom(*a, **k):
        raise SystemExit(2)
    monkeypatch.setattr(fleet, "stop", boom)
    rc, lines = backlog_undo.reset_batch(env.root, "B1")
    assert rc == 3 and lines[0].startswith("BLOCKED: B1 lead W1 still runs")
