"""Backlog plan."""
import json
import os
import pytest
import subprocess
import sys
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from backlog_fixtures import batch
from helpers import SCRIPTS, backlog as tc
from helpers.backlog import BATCH, bk, bl, bs, cli, ISSUES, load

from unit.backlog_support import (
    ACLI, APPROVED_PLAN_ADD as APPROVED, briefed, DIRECT, direct_reads, JB, jk, NEW, rest, state, write,
)

from superlite.backends import herdr as herdr_client
from superlite.backlog import (
    cli as backlog, base as backlog_base, brief as backlog_brief, in_progress as backlog_in_progress,
    intake as backlog_intake, ship as backlog_ship, state as backlog_state, tracker as backlog_tracker,
)


# --- backlog_nothing_to_plan_956 ------------------------------------------------------------------------------------
# #956: a plan that leaves out an in-progress issue says `already shipped or in progress`; commands/backlog.md step 2 names the lines.

DOC = Path(__file__).resolve().parents[2] / "commands" / "backlog.md"
S956 = ("An issue another session builds (a Jira status in the In Progress category, or a worktree or branch naming it) is not planned: "
        "`in progress: #N (<status, worktree or branch>): not planned, another session builds it; sl backlog plan --issues N --add plans it anyway`; "
        "a pinned one is planned anyway with `in progress?: #N (<status, worktree or branch>): planned anyway (pinned); sl backlog skip N drops it`. "
        "A plan that leaves every issue out says `nothing to plan: every issue is already shipped`, or "
        "`nothing to plan: every issue is already shipped or in progress` when an issue another session builds was among them.")
IP = {"number": 1, "title": "One", "reason": "not planned (in progress: branch 1-x)"}
IP_LINE = "in progress: #1 (branch 1-x): not planned, another session builds it; sl backlog plan --issues 1 --add plans it anyway"
SHIPPED = {"number": 2, "title": "Two", "reason": "not planned (shipped: PR #41)"}


@pytest.fixture
def _env(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(bl, "_tracked", lambda root: [])
    monkeypatch.setattr(bl, "_subjects", lambda root, ref: [])


@pytest.mark.usefixtures("_env")
def test_in_progress_left_out_names_it(bk, capsys, monkeypatch):
    monkeypatch.setattr(backlog_intake, "split_shipped", lambda *a, **k: ([], [IP, SHIPPED], [IP_LINE]))
    rc, out = cli(capsys, "plan")
    assert rc == 0
    assert IP_LINE in out
    assert "nothing to plan: every issue is already shipped or in progress" in out.splitlines()
    assert not any(c[0] in ("spawn", "send") for c in bk.calls)


@pytest.mark.usefixtures("_env")
def test_shipped_only_keeps_text(bk, capsys, monkeypatch):
    monkeypatch.setattr(backlog_intake, "split_shipped", lambda *a, **k: ([], [SHIPPED], ["already shipped: #2 named by merged PR #41"]))
    rc, out = cli(capsys, "plan")
    assert rc == 0
    assert "nothing to plan: every issue is already shipped" in out.splitlines()
    assert "or in progress" not in out


@pytest.mark.usefixtures("_env")
def test_command_step2_names_lines():
    line = next(l for l in DOC.read_text(encoding="utf-8").splitlines() if l.startswith("2. "))
    assert " " + S956 + " An urgent issue while batches run: " in line


# --- backlog_plan_602 -----------------------------------------------------------------------------------------------

@pytest.mark.usefixtures("_env")
def test_overlap_line_for_append_only_shared_file():
    new = [{"id": "B3", "files": ["a.md", "x.py"], "append_only": ["a.md"]}]
    old = [{"id": "B1", "state": "running", "files": ["a.md"], "append_only": ["a.md"]}]
    assert bl.overlap_lines(new, old) == ["overlap: B3 shares a.md with B1 (running): append-only in both, no hold; conflicts resolve at the ship rebase"]


@pytest.mark.usefixtures("_env")
def test_overlap_line_names_only_serialising_files():
    new = [{"id": "B3", "files": ["a.md", "b.py"], "append_only": ["a.md"]}]
    old = [{"id": "B1", "state": "planned", "files": ["a.md", "b.py"], "append_only": ["a.md"]}]
    assert bl.overlap_lines(new, old) == ["overlap: B3 shares b.py with B1 (planned): whichever starts first holds the files"]


@pytest.mark.usefixtures("_env")
def test_open_batches_carries_append_only():
    data = {"batches": [{"id": "B2", "state": "planned", "files": ["a.md"], "append_only": ["a.md"]},
                        {"id": "B1", "state": "running", "files": ["b.py"]},
                        {"id": "B0", "state": "shipped", "files": ["c.py"]}]}
    assert bl.open_batches(data) == [{"id": "B1", "state": "running", "files": ["b.py"]},
                                     {"id": "B2", "state": "planned", "files": ["a.md"], "append_only": ["a.md"]}]


@pytest.mark.usefixtures("_env")
def test_notes_routes_to_ship_notes(monkeypatch):
    seen = []
    monkeypatch.setattr(backlog_ship, "main", lambda argv: seen.append(list(argv)) or 0)
    assert bl.main(["notes", "B4"]) == 0
    assert bl.main(["notes", "B4", "--plan", ".superlite"]) == 0
    assert seen == [["B4", "notes"], ["B4", "notes", "--plan", ".superlite"]]


@pytest.mark.usefixtures("_env")
def test_notes_without_batch_is_refused(monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(backlog_ship, "main", lambda argv: seen.append(list(argv)) or 0)
    for argv in (["notes"], ["notes", "--plan", "x"]):
        assert bl.main(argv) == 2
        assert capsys.readouterr().out == "BLOCKED: usage: sl backlog notes B\n"
    assert seen == []


@pytest.mark.usefixtures("_env")
def test_help_lists_notes(capsys):
    with pytest.raises(SystemExit) as e:
        bl.main(["--help"])
    assert e.value.code == 0 and "notes" in capsys.readouterr().out


@pytest.mark.usefixtures("_env")
def test_plan_reads_comments_and_plans_a_reopened_shipped_issue(bk, capsys, monkeypatch):
    bs.update(bs.path(bk.root), lambda d: d["batches"].append({**BATCH, "id": "B1", "issues": [7], "state": "shipped", "pr": 70}))
    bk.batches = [{**BATCH, "id": "B2", "issues": [7]}]
    issues = [{"number": 7, "title": "Seven", "author": {"login": "max"}, "authorAssociation": "OWNER", "body": "b7"}]
    gql = {"data": {"repository": {"i7": {"stateReason": "REOPENED", "comments": {"nodes": [
        {"authorAssociation": "OWNER", "author": {"login": "max"}, "body": "still broken"}]}}}}}

    def gh(args):
        if args[:2] == ["repo", "view"]:
            return {"nameWithOwner": "o/r", "visibility": "PUBLIC"}
        return gql if args[:2] == ["api", "graphql"] else issues
    monkeypatch.setattr(backlog_base, "_gh", gh)
    rc, out = cli(capsys, "plan")
    brief = (bk.sd / "briefs" / "triage.md").read_text()
    assert rc == 0 and "reopened: #7 was shipped in B1" in out
    assert "## #7 Seven (reopened)" in brief and "still broken" in brief


@pytest.mark.usefixtures("_env")
def test_gh_chunk_treats_a_non_dict_answer_as_no_comments(monkeypatch):
    monkeypatch.setattr(backlog_base, "_gh", lambda args: [])
    assert backlog_intake._gh_chunk("o", "r", [1, 2], True) == {1: ([], False), 2: ([], False)}


@pytest.mark.usefixtures("_env")
def test_jira_comment_answer_not_a_dict_gives_no_comments(monkeypatch):
    monkeypatch.setattr(backlog_base, "_acli", lambda args: [])
    item = {"number": "PIX-1", "title": "t", "body": ""}
    assert backlog_intake.with_comments([item], "o/r", False, jira=True) == ([{**item, "comments": []}], [])


# --- backlog_plan_add_505 -------------------------------------------------------------------------------------------

@pytest.fixture
def _env_plan_add(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)


OPEN = "Open batches (planned, parked or running; their issues are not yours): B1 running: a.py. "


def check_open(bk, open_batches):
    brief = (bk.sd / "briefs" / "triage.md").read_text()
    assert (OPEN in brief) if open_batches else ("Open batches (" not in brief)


def setup(bk, capsys):
    bk.batches = [{**BATCH, "issues": [1]}]
    cli(capsys, "plan")
    def up(d):
        b = bs.batch(d, "B1")
        b["state"] = "running"
        d["approved_ship"] = APPROVED
    bs.update(bs.path(bk.root), up)
    bk.batches = [NEW]
    bk.gh.clear()


@pytest.mark.usefixtures("_env_plan_add")
def test_add_plans_next_to_running(bk, capsys):
    setup(bk, capsys)
    rc, out = cli(capsys, "plan", "--issues", "2", "--add")
    d = load(bk)
    assert rc == 0
    assert [(b["id"], b["state"]) for b in d["batches"]] == [("B1", "running"), ("B2", "planned")]
    assert d["approved_ship"] == APPROVED and d["round"] == ["B1", "B2"]
    assert set(d["titles"]) == {"1", "2"}
    assert "B2 | #2 | planned" in out
    check_open(bk, True)


@pytest.mark.usefixtures("_env_plan_add")
def test_add_overlap_line(bk, capsys):
    setup(bk, capsys)
    bk.batches = [{**NEW, "files": ["a.py"]}]
    rc, out = cli(capsys, "plan", "--issues", "2", "--add")
    assert rc == 0
    assert "overlap: B2 shares a.py with B1 (running): start holds B2 until B1 ships" in out and "clash B1" in out


@pytest.mark.usefixtures("_env_plan_add")
def test_add_flag_errors(bk, capsys):
    assert cli(capsys, "plan", "--add") == (2, "BLOCKED: --add needs --issues\n")
    assert cli(capsys, "plan", "--issues", "2", "--add", "--reset") == (2, "BLOCKED: --add and --reset exclude each other\n")


@pytest.mark.usefixtures("_env_plan_add")
def test_add_refuses_an_open_issue(bk, capsys):
    setup(bk, capsys)
    assert cli(capsys, "plan", "--issues", "1", "--add") == (2, "BLOCKED: --issues: #1 is in B1 (running)\n")
    assert bk.gh == []


@pytest.mark.usefixtures("_env_plan_add")
def test_pinned_refusal_names_add(bk, capsys):
    setup(bk, capsys)
    assert cli(capsys, "plan", "--issues", "2") == (2, "BLOCKED: backlog has open batches (B1 running); --reset is refused too while a batch is running or needs_decision; --add plans the --issues next to them\n")
    assert cli(capsys, "plan") == (2, "BLOCKED: backlog has open batches (B1 running); --reset is refused too while a batch is running or needs_decision\n")


@pytest.mark.usefixtures("_env_plan_add")
def test_add_without_open_batch(bk, capsys):
    bk.batches = [{**BATCH, "issues": [1]}]
    rc, _ = cli(capsys, "plan", "--issues", "1", "--add")
    d = load(bk)
    assert rc == 0 and d["approved_ship"] is None and d["round"] == ["B1"]
    check_open(bk, False)


@pytest.mark.usefixtures("_env_plan_add")
def test_add_keeps_source_cap_outside(bk, capsys):
    setup(bk, capsys)
    out0 = [{"number": 7, "title": "s", "reason": "not planned (cap)"}, {"number": 2, "title": "t", "reason": "not planned (cap)"}]
    def up(d):
        d["source"] = {"tracker": "jira", "jql": "project = X"}
        d["max_batches"] = 9
        d["outside"] = out0
    bs.update(bs.path(bk.root), up)
    assert cli(capsys, "plan", "--issues", "2", "--add")[0] == 0
    d = load(bk)
    assert d["source"] == {"tracker": "jira", "jql": "project = X"} and d["max_batches"] == 9
    assert [o["number"] for o in d["outside"]] == [7]


@pytest.mark.usefixtures("_env_plan_add")
def test_add_race_refused(bk, capsys):
    setup(bk, capsys)
    real = sys.modules["superlite.fleet.io"].wait
    def wait(sd, ids, t):
        r = real(sd, ids, t)
        bs.update(bs.path(bk.root), lambda d: d["batches"].append({"id": "B7", "topic": "x", "issues": [2], "files": [], "depends": [], "decisions": [], "state": "planned"}))
        return r
    sys.modules["superlite.fleet.io"].wait = wait
    before = [b["id"] for b in load(bk)["batches"]]
    rc, out = cli(capsys, "plan", "--issues", "2", "--add")
    assert (rc, out) == (3, "BLOCKED: backlog changed while triage ran (#2 is in B7 planned)\n")
    assert [b["id"] for b in load(bk)["batches"]] == before + ["B7"]


@pytest.mark.usefixtures("_env_plan_add")
def test_plan_help_names_add(bk, capsys):
    with pytest.raises(SystemExit) as e:
        bl.main(["plan", "--help"])
    assert e.value.code == 0 and "--add" in capsys.readouterr().out


@pytest.mark.usefixtures("_env_plan_add")
def test_open_batches_and_overlap_examples():
    data = {"batches": [{"id": "B1", "state": "shipped", "files": ["x.py"]}, {"id": "B10", "state": "running", "files": ["b.py"]}, {"id": "B2", "state": "planned", "files": ["a.py"]}]}
    assert bl.open_batches(data) == [{"id": "B2", "state": "planned", "files": ["a.py"]}, {"id": "B10", "state": "running", "files": ["b.py"]}]
    assert bl.overlap_lines([{"id": "B96", "files": ["a.py", "b.py"]}], [{"id": "B89", "state": "running", "files": ["a.py"]}]) == ["overlap: B96 shares a.py with B89 (running): start holds B96 until B89 ships"]
    assert bl.overlap_lines([{"id": "B96", "files": ["b.py"]}], [{"id": "B90", "state": "planned", "files": ["b.py"]}]) == ["overlap: B96 shares b.py with B90 (planned): whichever starts first holds the files"]
    f = ["a.py", "b.py", "c.py", "d.py", "e.py"]
    assert bl.overlap_lines([{"id": "B9", "files": f}], [{"id": "B1", "state": "planned", "files": f}])[0].startswith("overlap: B9 shares a.py, b.py, c.py (+2 more) with B1")


# --- backlog_plan_add_583 -------------------------------------------------------------------------------------------

@pytest.fixture
def _env_plan_add_583(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(bl, "_tracked", lambda root: [])


@pytest.mark.usefixtures("_env_plan_add_583")
def test_add_keeps_approval_on_drained_backlog(bk, capsys):
    state(bk, "shipped")
    capsys.readouterr()
    rc, out = cli(capsys, "plan", "--issues", "2", "--add")
    d = load(bk)
    assert rc == 0 and d["approved_ship"] == APPROVED and d["round"] == ["B2"]
    assert "B2 | #2 | planned" in out


@pytest.mark.usefixtures("_env_plan_add_583")
def test_plain_pinned_plan_still_clears_approval(bk, capsys):
    state(bk, "shipped")
    rc, out = cli(capsys, "plan", "--issues", "2")
    assert rc == 0 and load(bk)["approved_ship"] is None
    assert "backlog o/r:" in out


@pytest.mark.usefixtures("_env_plan_add_583")
def test_add_prints_only_the_new_batch(bk, capsys):
    state(bk, "running", {"outside": [{"number": 7, "title": "s", "reason": "not planned (cap)"}]})
    capsys.readouterr()
    rc, out = cli(capsys, "plan", "--issues", "2", "--add")
    assert rc == 0
    assert out.splitlines()[:2] == ["batch | issues | state | lead | PR | next", "B2 | #2 | planned | - | - | start"]
    assert "B1 |" not in out and "not planned" not in out and "backlog o/r:" not in out


@pytest.mark.usefixtures("_env_plan_add_583")
def test_added_lines_unit():
    data = {"batches": [{"id": "B1", "state": "shipped", "issues": [1], "topic": "t", "files": [], "depends": [], "decisions": [], "answers": {}},
                        {"id": "B2", "state": "planned", "issues": [2], "topic": "t", "files": [], "depends": [], "decisions": [], "answers": {}}],
            "outside": [{"number": 3, "title": "T", "reason": "not planned (triage)"}, {"number": 9, "title": "T", "reason": "not planned (cap)"}],
            "round": ["B2"], "approved_ship": APPROVED}
    assert bl.added_lines(data, ["B2"], [2]) == ["batch | issues | state | lead | PR | next", "B2 | #2 | planned | - | - | start"]
    got = bl.added_lines(data, ["B2"], [2, 3])
    assert got[-1] == "not planned (triage): #3"


@pytest.mark.usefixtures("_env_plan_add_583")
def test_worker_ids_and_open_depends_are_accepted(bk, capsys):
    state(bk, "running")
    bk.batches = [{"id": "B174", "topic": "Urgent Fix", "issues": [2], "files": ["b.py"], "depends": [{"id": "B1", "why": "issue #2 says after #1"}], "decisions": []}]
    rc, out = cli(capsys, "plan", "--issues", "2", "--add")
    d = load(bk)
    assert rc == 0
    b2 = bs.batch(d, "B2")
    assert b2["depends"] == ["B1"] and b2["depends_why"] == {"B1": "issue #2 says after #1"} and b2["topic"] == "urgent-fix"
    assert 'topic: "B174" "Urgent Fix" -> urgent-fix' in out


@pytest.mark.usefixtures("_env_plan_add_583")
def test_fast_path_plans_without_worker(bk, capsys, monkeypatch):
    monkeypatch.setattr(bl, "_tracked", lambda root: ["s/scripts/backlog.py", "README.md"])
    monkeypatch.setattr(tc, "ISSUES", [tc.ISSUES[0], {**tc.ISSUES[1], "body": "Where: backlog.py"}, tc.ISSUES[2]])
    rc, out = cli(capsys, "plan", "--issues", "2")
    assert rc == 0
    assert not any(c[0] in ("spawn", "send") for c in bk.calls)
    assert bs.batch(load(bk), "B1")["files"] == ["s/scripts/backlog.py"]
    assert "fast path: #2 names s/scripts/backlog.py; no triage worker" in out


@pytest.mark.usefixtures("_env_plan_add_583")
def test_fast_path_falls_back_without_named_files(bk, capsys, monkeypatch):
    monkeypatch.setattr(bl, "_tracked", lambda root: ["s/scripts/backlog.py"])
    bk.batches = [NEW]
    rc, out = cli(capsys, "plan", "--issues", "2")
    assert rc == 0 and any(c[0] == "spawn" for c in bk.calls) and "fast path" not in out


@pytest.mark.usefixtures("_env_plan_add_583")
def test_two_pins_use_the_worker(bk, capsys, monkeypatch):
    monkeypatch.setattr(bl, "_tracked", lambda root: ["s/scripts/backlog.py"])
    monkeypatch.setattr(tc, "ISSUES", [{**i, "body": "Where: backlog.py"} for i in tc.ISSUES])
    rc, out = cli(capsys, "plan", "--issues", "1,2")
    assert rc == 0 and any(c[0] == "spawn" for c in bk.calls) and "fast path" not in out


@pytest.mark.usefixtures("_env_plan_add_583")
def test_tracked_reads_ls_files_and_fails_soft(tmp_path, monkeypatch):
    import types
    monkeypatch.undo()
    seen = []

    def run(cmd, **kw):
        seen.append(cmd)
        return types.SimpleNamespace(returncode=0, stdout="a/b.py\nc.md\n")
    monkeypatch.setattr(bl.subprocess, "run", run)
    assert bl._tracked(tmp_path) == ["a/b.py", "c.md"] and seen[0][:3] == ["git", "-C", str(tmp_path)]
    monkeypatch.setattr(bl.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=128, stdout=""))
    assert bl._tracked(tmp_path) == []

    def boom(*a, **k):
        raise OSError("no git")
    monkeypatch.setattr(bl.subprocess, "run", boom)
    assert bl._tracked(tmp_path) == []


@pytest.mark.usefixtures("_env_plan_add_583")
def test_reset_rejects_depends_on_dropped_batch(bk, capsys):
    state(bk, "planned")
    bk.batches = [{**NEW, "id": "B9", "depends": ["B1"]}]
    rc, out = cli(capsys, "plan", "--reset")
    assert rc == 3 and "depends on unknown batch B1" in out


# --- backlog_plan_depends_742 ---------------------------------------------------------------------------------------
# backlog plan drops a dependency with no shared file and no why, names it under the stored ids and keeps every reason (#742).

def bt(bid, n, files, depends=()):
    return {"id": bid, "topic": "t", "issues": [n], "files": list(files), "depends": list(depends), "decisions": []}


@pytest.mark.usefixtures("_env_plan_add_583")
def test_plan_drops_a_dependency_without_shared_file_or_why(bk, capsys):
    bk.batches = [bt("B7", 1, ["a.py"]), bt("B8", 2, ["b.py"], ["B7"])]
    rc, out = cli(capsys, "plan")
    b2 = bs.batch(load(bk), "B2")
    assert rc == 0 and b2["depends"] == [] and "depends_why" not in b2
    assert "depends: B2 no longer waits for B1: no shared file and no reason" in out.splitlines()


@pytest.mark.usefixtures("_env_plan_add_583")
@pytest.mark.parametrize("dep,why", [("B7", "shares a.py"), ({"id": "B7", "why": "issue #2 says after #1"}, "issue #2 says after #1")])
def test_plan_stores_the_reason_under_the_new_ids(bk, capsys, dep, why):
    bk.batches = [bt("B7", 1, ["a.py"]), bt("B8", 2, ["a.py", "c.py"], [dep])]
    rc, out = cli(capsys, "plan")
    b2 = bs.batch(load(bk), "B2")
    assert rc == 0 and b2["depends"] == ["B1"] and b2["depends_why"] == {"B1": why} and "no longer waits" not in out


@pytest.mark.usefixtures("_env_plan_add_583")
def test_plan_add_checks_a_dependency_on_an_open_batch(bk, capsys):
    state(bk, "running")
    bk.batches = [bt("B174", 2, ["b.py"], ["B1"])]
    rc, out = cli(capsys, "plan", "--issues", "2", "--add")
    assert rc == 0 and bs.batch(load(bk), "B2")["depends"] == []
    assert "depends: B2 no longer waits for B1: no shared file and no reason" in out.splitlines()


@pytest.mark.usefixtures("_env_plan_add_583")
def test_triage_rules_name_the_why(bk, capsys):
    assert cli(capsys, "plan")[0] == 0
    text = (bk.sd / "briefs" / "triage.md").read_text(encoding="utf-8")
    assert ('depends lists a batch that must ship first, only when the two batches share a file or an issue\'s text names the order, as '
            '{"id": "<batch>", "why": "<the shared file, or the issue words that name the order; one line, at most 80 characters, no batch ids>"}; '
            'plan drops a dependency with neither a shared file nor a why, since every dependency keeps a lead idle until the other batch ships') in text
    assert "depends names batches that must ship first" not in text


@pytest.mark.usefixtures("_env_plan_add_583")
def test_repair_lines_drop_a_batch_that_was_merged_away_and_keep_backlog_ids():
    lines = ["depends: B3 no longer waits for B1: x", "depends: B4 no longer waits for B2: x", "depends: B2 no longer waits for B9: x"]
    out = bl._dlines(lines, ["B1", "B2", "B4"], [{"id": "B1"}, {"id": "B2"}, {"id": "B3"}], {"B1", "B2", "B3", "B4"})
    assert out == ["depends: B3 no longer waits for B2: x", "depends: B2 no longer waits for B9: x"]


# --- backlog_plan_empty_1148 ----------------------------------------------------------------------------------------
# An empty triage proposal reads as nothing to plan; plan reads new issues by number (#1148).

LAST = "nothing to plan: the proposal holds no batch; sl backlog skip <issue> keeps an issue out of every later plan"
TAIL = "an issue filed in the last minutes may be missing: sl backlog plan --issues <n> --add plans it"
LAG = "listing lag: #{} read by number (not in the open-issue list yet)"


@pytest.fixture
def clean_env(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def probe(bk, monkeypatch):
    """bk with a gh whose open list is ISSUES; issues/N answers from probe.reads, a missing number is a 404, probe.fail[N] raises."""
    from helpers.backlog import ISSUES
    st = type("P", (), {})()
    st.reads, st.fail, st.open = {}, {}, ISSUES
    st.subj = []

    def gh(args):
        bk.gh.append(args)
        if args[:2] == ["repo", "view"]:
            return {"nameWithOwner": "o/r", "visibility": bk.vis}
        m = DIRECT.fullmatch(args[1]) if args[0] == "api" and len(args) > 1 else None
        if m:
            n = int(m.group(1))
            if n in st.fail:
                raise RuntimeError(st.fail[n])
            if n not in st.reads:
                raise RuntimeError(f"gh api repos/{{owner}}/{{repo}}/issues/{n} failed: gh: Not Found (HTTP 404)")
            return st.reads[n]
        return st.open
    monkeypatch.setattr(backlog_base, "_gh", gh)
    monkeypatch.setattr(bl, "_subjects", lambda root, ref: st.subj)
    return st


@pytest.mark.usefixtures("clean_env")
def test_newest_known_1148():
    data = {"batches": [{"issues": [7]}], "outside": [{"number": 5}, {"number": "PIX-1"}],
            "titles": {"9": "x", "PIX-2": "y"}, "admitted": [2], "skipped": [11]}
    assert bl.newest_known([{"number": 3}], data, ["a\tFix (#8)", "b\tno ref"]) == 11
    assert bl.newest_known([{"number": True}], {"admitted": [True], "titles": {"x9": 1}}, []) == 0
    assert bl.newest_known([], {}, []) == 0
    assert bl.newest_known([], {}, ["a\tno trailing ref (#4) here"]) == 0


@pytest.mark.usefixtures("clean_env")
def test_empty_done_proposal_reads_nothing_to_plan_1148(bk, capsys):
    bk.batches, bk.summary = [], "all covered"
    rc, out = cli(capsys, "plan")
    lines = out.splitlines()
    assert rc == 0
    assert not [x for x in lines if x.startswith("BLOCKED")]
    assert "not planned (triage): #1 #2" in lines and "triage worker DONE: all covered" in lines
    assert lines[-1] == LAST
    assert not (bk.sd / "backlog-proposal.json").exists()
    assert load(bk)["batches"] == []


@pytest.mark.usefixtures("clean_env")
def test_empty_proposal_file_reads_nothing_to_plan_1148(bk, capsys):
    f = bk.root / "e.json"
    f.write_text(json.dumps({"batches": []}))
    rc, out = cli(capsys, "plan", "--proposal", str(f))
    lines = out.splitlines()
    assert rc == 0 and lines[-1] == LAST
    assert not [x for x in lines if x.startswith("BLOCKED") or x.startswith("triage worker")]
    assert not [c for c in bk.calls if c[0] == "spawn"]


@pytest.mark.usefixtures("clean_env")
def test_failed_worker_empty_proposal_stays_blocked_1148(bk, capsys):
    bk.batches, bk.status = [], "NEEDS_CONTEXT"
    rc, out = cli(capsys, "plan")
    assert rc == 3 and "BLOCKED: proposal rejected" in out
    assert not [x for x in out.splitlines() if x.startswith(("nothing to plan", "not planned"))]


@pytest.mark.usefixtures("clean_env")
def test_plain_plan_reads_new_issue_by_number_1148(bk, probe, capsys):
    probe.reads = {4: rest(4, "Four")}
    bk.batches = [{**BATCH, "issues": [1, 2, 4]}]
    rc, out = cli(capsys, "plan")
    lines = out.splitlines()
    assert rc == 0
    assert LAG.format(4) in lines
    assert 4 in [i["number"] for i in briefed(bk)]
    assert direct_reads(bk) == [4, 5]
    assert not [x for x in lines if x.startswith("listing: ")]


@pytest.mark.usefixtures("clean_env")
def test_probe_walks_past_prs_and_closed_issues_1148(bk, probe, capsys):
    probe.reads = {4: rest(4, "P", pull=True), 5: rest(5, "C", state="closed"), 6: rest(6, "Six")}
    bk.batches = [{**BATCH, "issues": [1, 2, 6]}]
    rc, out = cli(capsys, "plan")
    assert rc == 0
    assert direct_reads(bk) == [4, 5, 6, 7]
    assert [i["number"] for i in briefed(bk)] == [1, 2, 6]
    assert [x for x in out.splitlines() if x.startswith("listing lag:")] == [LAG.format(6)]


@pytest.mark.usefixtures("clean_env")
def test_probe_starts_above_newest_known_number_1148(bk, probe, capsys):
    bs.update(bs.path(bk.root), lambda d: d.update(outside=[{"number": 10, "title": "Ten", "reason": "not planned (triage)"}]))
    probe.subj = ["abc\tFix x (#12)"]
    assert cli(capsys, "plan")[0] == 0
    assert direct_reads(bk)[0] == 13


@pytest.mark.usefixtures("clean_env")
def test_probe_cap_prints_listing_hint_1148(bk, probe, capsys):
    probe.reads = {n: rest(n, "C", state="closed") for n in range(4, 21)}
    rc, out = cli(capsys, "plan")
    assert rc == 0
    assert direct_reads(bk) == list(range(4, 14))
    assert f"listing: read #4 to #13 by number and stopped at the 10-read cap; {TAIL}" in out.splitlines()


@pytest.mark.usefixtures("clean_env")
def test_probe_gh_failure_prints_listing_hint_1148(bk, probe, capsys):
    probe.fail = {4: "gh api repos/{owner}/{repo}/issues/4 failed: HTTP 502 Bad Gateway"}
    rc, out = cli(capsys, "plan")
    assert rc == 0 and direct_reads(bk) == [4]
    assert f"listing: stopped reading by number at #4 (HTTP 502 Bad Gateway); {TAIL}" in out.splitlines()


@pytest.mark.usefixtures("clean_env")
def test_pinned_plan_does_not_probe_1148(bk, probe, capsys):
    bk.batches = [{**BATCH, "issues": [1]}]
    assert cli(capsys, "plan", "--issues", "1")[0] == 0
    assert direct_reads(bk) == []


@pytest.mark.usefixtures("clean_env")
def test_proposal_plan_does_not_probe_1148(bk, probe, capsys):
    f = bk.root / "p.json"
    f.write_text(json.dumps({"batches": [{**BATCH, "issues": [1]}]}))
    assert cli(capsys, "plan", "--proposal", str(f))[0] == 0
    assert direct_reads(bk) == []


@pytest.mark.usefixtures("clean_env")
def test_no_open_issue_plans_nothing_without_a_worker_1148(bk, probe, capsys):
    probe.open = []
    rc, out = cli(capsys, "plan")
    assert rc == 0 and out.splitlines()[-1] == "nothing to plan: no open issue to triage"
    assert not [c for c in bk.calls if c[0] == "spawn"]
    assert direct_reads(bk) == [1]


@pytest.mark.usefixtures("clean_env")
def test_probed_outsider_stays_outside_1148(bk, probe, capsys):
    probe.reads = {4: rest(4, "Four", assoc="NONE", login="eve")}
    bk.batches = [BATCH]
    rc, out = cli(capsys, "plan")
    assert rc == 0
    assert 4 not in [i["number"] for i in briefed(bk)]
    assert {"number": 4, "title": "Four", "author": "eve"} in load(bk)["outside"]


# --- backlog_plan_in_progress_813 -----------------------------------------------------------------------------------

GHLINE = "in progress: #7 (branch 7-login): not planned, another session builds it; sl backlog plan --issues 7 --add plans it anyway"
JLINE = "in progress: PIX-2 (Jira status In Progress): not planned, another session builds it; sl backlog plan --issues PIX-2 --add plans it anyway"


def item(n, **kw):
    return {"number": n, "title": "T", "body": "", **kw}


@pytest.mark.usefixtures("_env_plan_in_progress")
def test_split_drops_busy_unpinned():
    busy = [{"kind": "status", "name": "In Progress"}]
    assert backlog_intake.split_shipped([item("PIX-2", busy=busy)], [], {}, []) == (
        [], [{"number": "PIX-2", "title": "T", "reason": "not planned (in progress: Jira status In Progress)"}],
        ["in progress: PIX-2 (Jira status In Progress): not planned, another session builds it; sl backlog plan --issues PIX-2 --add plans it anyway"])


@pytest.mark.usefixtures("_env_plan_in_progress")
def test_split_keeps_busy_pinned():
    assert backlog_intake.split_shipped([item(5, busy=[{"kind": "branch", "name": "5-x"}])], [], {}, [5]) == (
        [item(5)], [], ["in progress?: #5 (branch 5-x): planned anyway (pinned); sl backlog skip 5 drops it"])


@pytest.mark.usefixtures("_env_plan_in_progress")
def test_split_ignores_own_batch_branch_and_worktree(tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    real = os.path.realpath(wt)
    busy = [{"kind": "branch", "name": "superlite/b3-5-x"}, {"kind": "worktree", "name": real, "branch": "other"}]
    batches = [{"id": "B3", "state": "parked", "issues": [5], "branch": "superlite/b3-5-x", "worktree": str(wt)}]
    assert backlog_intake.split_shipped([item(5, busy=busy)], batches, {}, []) == ([item(5)], [], [])


@pytest.mark.usefixtures("_env_plan_in_progress")
def test_split_shipped_wins_over_busy():
    batches = [{"id": "B7", "state": "shipped", "issues": [5], "pr": 9}]
    kept, dropped, lines = backlog_intake.split_shipped([item(5, busy=[{"kind": "branch", "name": "5-x"}])], batches, {}, [])
    assert kept == [] and dropped == []
    assert lines == ["already shipped: #5 in B7 (PR #9): not planned again"]


@pytest.mark.usefixtures("_env_plan_in_progress")
def test_split_reopened_busy_unpinned_is_left_out():
    batches = [{"id": "B7", "state": "shipped", "issues": [5]}]
    it = item(5, reopened=True, busy=[{"kind": "branch", "name": "5-x"}])
    kept, dropped, lines = backlog_intake.split_shipped([it], batches, {}, [])
    assert kept == [] and dropped[0]["reason"] == "not planned (in progress: branch 5-x)"
    assert len(lines) == 1 and lines[0].startswith("in progress: #5")


@pytest.mark.usefixtures("_env_plan_in_progress")
def test_split_never_returns_busy_key():
    busy = [{"kind": "branch", "name": "5-x"}]
    kept, _, _ = backlog_intake.split_shipped([item(5, busy=busy), item(6, busy=busy), item(7)], [], {}, [5])
    assert [k["number"] for k in kept] == [5, 7]
    assert all("busy" not in k for k in kept)


@pytest.mark.usefixtures("_env_plan_in_progress")
def test_with_comments_attaches_busy(monkeypatch):
    seen = []

    def hits(items, jira, root):
        seen.append(jira)
        return {5: [{"kind": "branch", "name": "5-x"}]}, ["in progress: worktrees and branches not read (x)"]
    monkeypatch.setattr(backlog_in_progress, "hits", hits)
    monkeypatch.setattr(backlog_base, "_gh", lambda a: {"data": {"repository": {}}})
    out, lines = backlog_intake.with_comments([item(5), item(6)], "o/r", True)
    assert out[0]["busy"] == [{"kind": "branch", "name": "5-x"}] and "busy" not in out[1]
    assert lines[-1] == "in progress: worktrees and branches not read (x)"
    monkeypatch.setattr(backlog_base, "_acli", lambda a: {"comments": []})
    backlog_intake.with_comments([item("PIX-1")], "", False, True)
    assert seen == [False, True]


@pytest.mark.usefixtures("_env_plan_in_progress")
def test_with_comments_empty_reads_nothing(monkeypatch):
    monkeypatch.setattr(backlog_in_progress, "hits", lambda *a: (_ for _ in ()).throw(AssertionError("read")))
    assert backlog_intake.with_comments([], "o/r", True) == ([], [])


@pytest.mark.usefixtures("_env_plan_in_progress")
def test_with_comments_gate_off_runs_no_git(monkeypatch):
    monkeypatch.setenv("SUPERLITE_IN_PROGRESS_LIVE", "0")
    monkeypatch.setattr(backlog_base, "_root", lambda: (_ for _ in ()).throw(AssertionError("git")))
    monkeypatch.setattr(backlog_base, "_gh", lambda a: {"data": {"repository": {}}})
    out, lines = backlog_intake.with_comments([item(5)], "o/r", True)
    assert all("busy" not in o for o in out) and not any(line.startswith("in progress") for line in lines)


@pytest.mark.usefixtures("_env_plan_in_progress")
def test_with_comments_outside_git_fails_soft(monkeypatch):
    monkeypatch.delenv("SUPERLITE_IN_PROGRESS_LIVE", raising=False)

    def no_root():
        raise RuntimeError("not in a git repository")
    monkeypatch.setattr(backlog_base, "_root", no_root)
    monkeypatch.setattr(backlog_in_progress, "hits", lambda *a: (_ for _ in ()).throw(AssertionError("read")))
    monkeypatch.setattr(backlog_base, "_gh", lambda a: {"data": {"repository": {}}})
    out, lines = backlog_intake.with_comments([item(5)], "o/r", True)
    assert all("busy" not in o for o in out)
    assert lines[-1] == "in progress: worktrees and branches not read (not in a git repository)"


def git_root(root, *branches):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "c"], *[["branch", b] for b in branches]):
        subprocess.run(["git", "-c", "user.email=a@b.c", "-c", "user.name=t", *args], cwd=root, env=env, check=True, capture_output=True)


@pytest.fixture
def _env_plan_in_progress(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR",
              "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(bl, "_tracked", lambda root: [])
    monkeypatch.setattr(bl, "_subjects", lambda root, ref: [])


@pytest.mark.usefixtures("_env_plan_in_progress")
def test_plan_jira_leaves_out_in_progress(bk, capsys, monkeypatch):
    monkeypatch.delenv("SUPERLITE_IN_PROGRESS_LIVE", raising=False)
    (bk.root / "f").write_text("x")
    git_root(bk.root)
    acli_issues = [{"key": "PIX-1", "fields": {"summary": "One", "description": None}},
                   {"key": "PIX-2", "fields": {"summary": "Two", "description": None}}]

    def acli(args):
        if args[:3] == ["jira", "workitem", "search"] and "statusCategory" in args[4]:
            return [{"key": "PIX-2", "fields": {"status": {"name": "In Progress"}}}]
        return acli_issues if args[:3] == ["jira", "workitem", "search"] else {"comments": []}
    monkeypatch.setattr(backlog_base, "_acli", acli)
    bk.batches = [{**BATCH, "issues": ["PIX-1"]}]
    rc, out = cli(capsys, "plan", "--jql", "project = PIX")
    assert rc == 0 and JLINE in out
    assert [b["number"] for b in briefed(bk)] == ["PIX-1"]
    assert {"number": "PIX-2", "title": "Two", "reason": "not planned (in progress: Jira status In Progress)"} in [
        {k: o[k] for k in ("number", "title", "reason") if k in o} for o in load(bk)["outside"]]


@pytest.mark.usefixtures("_env_plan_in_progress")
def test_plan_github_leaves_out_issue_with_branch(bk, capsys, monkeypatch):
    monkeypatch.delenv("SUPERLITE_IN_PROGRESS_LIVE", raising=False)
    monkeypatch.setattr(backlog_base, "_gh", lambda a: _gh(bk, a))
    (bk.root / "f").write_text("x")
    git_root(bk.root, "7-login")
    bk.batches = [{**BATCH, "issues": [8]}]
    rc, out = cli(capsys, "plan")
    assert rc == 0 and GHLINE in out
    assert [b["number"] for b in briefed(bk)] == [8]


@pytest.mark.usefixtures("_env_plan_in_progress")
def test_plan_pinned_in_progress_is_planned(bk, capsys, monkeypatch):
    monkeypatch.delenv("SUPERLITE_IN_PROGRESS_LIVE", raising=False)
    monkeypatch.setattr(backlog_base, "_gh", lambda a: _gh(bk, a))
    (bk.root / "f").write_text("x")
    git_root(bk.root, "7-login")
    bk.batches = [{**BATCH, "issues": [7]}]
    rc, out = cli(capsys, "plan", "--issues", "7")
    assert rc == 0
    assert "in progress?: #7 (branch 7-login): planned anyway (pinned); sl backlog skip 7 drops it" in out
    assert load(bk)["batches"][0]["issues"] == [7]


def _gh(ns, args):
    ns.gh.append(args)
    if args[:2] == ["repo", "view"]:
        return {"nameWithOwner": "o/r", "visibility": ns.vis}
    if args[:2] == ["api", "graphql"]:
        return {"data": {"repository": {}}}
    return [{"number": n, "title": f"I{n}", "author": {"login": "max"}, "authorAssociation": "OWNER", "body": f"b{n}"} for n in (7, 8)]


# --- backlog_plan_pin_433 -------------------------------------------------------------------------------------------
# sl backlog plan --issues takes GitHub numbers, and issues an earlier cap left out are ranked first (#433).

CAP = "not planned (cap)"
HEAD = "Carry-over: the batch cap left these issues out of earlier plan rounds: "
TAIL_PLAN_PIN = ". Plan them before the other issues, unless one is an umbrella or tracking issue."


def brief(ns):
    return (ns.sd / "briefs" / "triage.md").read_text()


def nums(ns):
    return [i["number"] for i in briefed(ns)]


def seed(ns, **kw):
    bs.update(bs.path(ns.root), lambda d: d.update(kw))


@pytest.fixture
def no_acli(monkeypatch):
    monkeypatch.setattr(backlog_base, "_acli", lambda a: pytest.fail("acli called"))


def test_pin_list_kinds_and_duplicates():
    assert bl.pin_list("1,1 #1, 433") == (False, [1, 433])
    assert bl.pin_list("pix-1, PIX-1 pix-2") == (True, ["PIX-1", "PIX-2"])
    assert bl.pin_list(" , ") == (False, [])


def test_issues_takes_github_numbers(bk, capsys, no_acli):
    rc, out = cli(capsys, "plan", "--issues", "2,#1")
    d = load(bk)
    assert rc == 0 and "B1 | #1 #2 | planned" in out
    assert nums(bk) == [2, 1] and "#3" not in brief(bk)
    assert d["outside"] == [] and d["titles"] == {"1": "One", "2": "Two"}


GONE = "gh: Not Found (HTTP 404)"


def lagging(bk, monkeypatch, read):
    """gh whose open-issue list holds only ISSUES (1 to 3); issues/N answers from read, any other number is a 404 (#776)."""
    def gh(args):
        bk.gh.append(args)
        if args[:2] == ["repo", "view"]:
            return {"nameWithOwner": "o/r", "visibility": bk.vis}
        m = DIRECT.fullmatch(args[1]) if args[0] == "api" and len(args) > 1 else None
        if m:
            n = int(m.group(1))
            if n not in read:
                raise RuntimeError(f"gh api repos/{{owner}}/{{repo}}/issues/{n} failed: {GONE}")
            return read[n]
        return ISSUES
    monkeypatch.setattr(backlog_base, "_gh", gh)


def test_pinned_issue_missing_from_the_list_is_read_by_number_776(bk, capsys, monkeypatch, no_acli):
    lagging(bk, monkeypatch, {4: rest(4, "Four")})
    bk.batches = [{**BATCH, "issues": [4]}]
    rc, out = cli(capsys, "plan", "--issues", "4")
    assert rc == 0 and "B1 | #4 | planned" in out and "not found" not in out
    assert nums(bk) == [4] and "body 4" in brief(bk)
    assert ["api", "repos/o/r/issues/4", "--jq", bl.ISSUE_JQ] in bk.gh
    assert load(bk)["titles"] == {"4": "Four"}


def test_listed_pins_read_nothing_by_number_776(bk, capsys, monkeypatch, no_acli):
    lagging(bk, monkeypatch, {})
    assert cli(capsys, "plan", "--issues", "2,1")[0] == 0
    assert direct_reads(bk) == []


def test_partial_miss_plans_the_rest_and_prints_not_found_on_stdout_776(bk, capsys, monkeypatch, no_acli):
    lagging(bk, monkeypatch, {})
    bk.batches = [{**BATCH, "issues": [1]}]
    rc, out = cli(capsys, "plan", "--issues", "1,9")
    line = f"not found: #9 (not in the open-issue list; read by number: {GONE}); sl backlog plan --issues 9 --add retries it"
    assert rc == 0 and line in out.splitlines()
    assert out.index("B1 | #1 | planned") < out.index(line)
    assert nums(bk) == [1] and [b["issues"] for b in load(bk)["batches"]] == [[1]]
    assert direct_reads(bk) == [9]


def test_every_pin_missing_blocks_with_the_reason_776(bk, capsys, monkeypatch, no_acli):
    lagging(bk, monkeypatch, {})
    assert cli(capsys, "plan", "--issues", "9,8") == (
        3, f"BLOCKED: GitHub issue #9 not found among the open issues nor read by number ({GONE})\n")
    assert load(bk)["batches"] == []


def test_closed_issue_and_pull_request_are_not_found_776(bk, capsys, monkeypatch, no_acli):
    lagging(bk, monkeypatch, {8: rest(8, "Eight", state="closed"), 7: rest(7, "Seven", pull=True)})
    bk.batches = [{**BATCH, "issues": [1]}]
    rc, out = cli(capsys, "plan", "--issues", "1,8,7")
    lines = out.splitlines()
    assert rc == 0 and nums(bk) == [1]
    assert "not found: #8 (not in the open-issue list; read by number: closed)" in lines
    assert "not found: #7 (not in the open-issue list; read by number: a pull request)" in lines


def test_issue_read_by_number_keeps_the_trust_check_776(bk, capsys, monkeypatch, no_acli):
    lagging(bk, monkeypatch, {5: rest(5, "Five", assoc="NONE", login="eve")})
    bk.batches = [{**BATCH, "issues": [1]}]
    assert cli(capsys, "plan", "--issues", "1,5")[0] == 0
    assert nums(bk) == [1] and load(bk)["outside"] == [{"number": 5, "title": "Five", "author": "eve"}]


def test_add_reads_a_fresh_issue_by_number_776(bk, capsys, monkeypatch, no_acli):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    bk.batches = [{**BATCH, "issues": [1]}]
    assert cli(capsys, "plan")[0] == 0
    bs.update(bs.path(bk.root), lambda d: bs.batch(d, "B1").update(state="running"))
    lagging(bk, monkeypatch, {4: rest(4, "Four")})
    bk.batches = [{**BATCH, "topic": "urgent", "issues": [4], "files": ["b.py"]}]
    rc, out = cli(capsys, "plan", "--issues", "4", "--add")
    assert rc == 0 and "B2 | #4 | planned" in out
    assert [b["issues"] for b in load(bk)["batches"]] == [[1], [4]]


def test_pinned_issues_reads_only_missing_numbers_776(monkeypatch):
    reads = []
    monkeypatch.setattr(bl, "read_issue", lambda n, repo="": reads.append(n) or (None, "closed"))
    gone = []
    assert bl.pinned_issues(ISSUES, [2, 9, 1], gone) == [ISSUES[1], ISSUES[0]]
    assert reads == [9] and gone == [(9, "closed")]
    with pytest.raises(RuntimeError, match=r"^GitHub issue #9 not found among the open issues nor read by number \(closed\)$"):
        bl.pinned_issues(ISSUES, [9])


def test_read_issue_answer_shapes_776(monkeypatch):
    seen = []
    answers = {4: rest(4, "Four"), 8: rest(8, "Eight", state="closed"), 7: rest(7, "Seven", pull=True),
               6: [rest(6, "Six")], 5: rest(3, "Three")}
    fails = {9: f"failed:   gh: Not Found\n(HTTP 404)", 10: "failed: " + "x" * 300, 11: "failed: "}

    def gh(args):
        seen.append(args)
        n = int(DIRECT.fullmatch(args[1]).group(1))
        if n in fails:
            raise RuntimeError(f"gh api repos/{{owner}}/{{repo}}/issues/{n} {fails[n]}")
        return answers[n]
    monkeypatch.setattr(backlog_base, "_gh", gh)
    assert bl.read_issue(4) == ({"number": 4, "title": "Four", "body": "body 4", "author": {"login": "max"},
                                 "authorAssociation": "OWNER"}, None)
    assert seen[0] == ["api", "repos/{owner}/{repo}/issues/4", "--jq", bl.ISSUE_JQ]
    assert bl.read_issue(8) == (None, "closed")
    assert bl.read_issue(7) == (None, "a pull request")
    assert bl.read_issue(6) == (None, "no issue in the answer")
    assert bl.read_issue(5) == (None, "no issue in the answer")
    assert bl.read_issue(9) == (None, GONE)
    assert bl.read_issue(10) == (None, "x" * 120)
    assert bl.read_issue(11) == (None, "gh failed")


def test_issue_jq_keeps_the_listing_fields_776():
    for field in ("number", "title", "body", "author: {login: .user.login}", "authorAssociation: .author_association"):
        assert field in bl.ISSUES_JQ and field in bl.ISSUE_JQ
    assert "state" in bl.ISSUE_JQ and 'pull: has("pull_request")' in bl.ISSUE_JQ


def test_bad_pin_lists_refused_before_any_call(bk, capsys, no_acli):
    assert cli(capsys, "plan", "--issues", "12,PIX-1") == (2, "BLOCKED: --issues: not a GitHub issue number: PIX-1\n")
    assert cli(capsys, "plan", "--issues", "foo") == (2, "BLOCKED: --issues: not a GitHub issue number or Jira key: foo\n")
    assert cli(capsys, "plan", "--issues", "#0,1") == (2, "BLOCKED: --issues: not a GitHub issue number or Jira key: #0\n")
    assert cli(capsys, "plan", "--issues", "PIX-1,12") == (2, "BLOCKED: --issues: not a Jira key: 12\n")
    assert cli(capsys, "plan", "--issues", " ") == (2, "BLOCKED: --issues is empty\n")
    assert bk.gh == []


def test_pinned_skipped_issue_refused(bk, capsys, no_acli):
    seed(bk, skipped=[2, "PIX-1"])
    assert cli(capsys, "plan", "--issues", "1,2") == (2, "BLOCKED: --issues: #2 is skipped; sl backlog unskip 2 takes it back\n")
    assert cli(capsys, "plan", "--issues", "pix-1") == (2, "BLOCKED: --issues: PIX-1 is skipped; sl backlog unskip PIX-1 takes it back\n")
    assert bk.gh == []


def test_untrusted_pinned_issue_stays_an_admit_entry(bk, capsys, no_acli):
    bk.batches = [{**BATCH, "issues": [1]}]
    assert cli(capsys, "plan", "--issues", "3,1")[0] == 0
    assert nums(bk) == [1] and load(bk)["outside"] == [{"number": 3, "title": "Three", "author": "eve"}]


def test_pinned_plan_keeps_left_out_entries_of_other_issues(bk, capsys, no_acli):
    eve = {"number": 3, "title": "Three", "author": "eve"}
    two = {"number": 2, "title": "Two", "reason": CAP}
    seed(bk, outside=[eve, two, {"number": "PIX-9", "title": "J", "reason": CAP}])
    bk.batches = [{**BATCH, "issues": [1]}]
    assert cli(capsys, "plan", "--issues", "1")[0] == 0
    assert load(bk)["outside"] == [eve, two]
    assert "Carry-over" not in brief(bk)


def test_cap_carry_over_ranked_first_and_counted(bk, capsys, monkeypatch):
    monkeypatch.setattr(bl, "MAX_BATCHES", 1)
    bk.vis = "PRIVATE"
    bk.batches = [{**BATCH, "issues": [1]}]
    assert cli(capsys, "plan")[0] == 0
    assert nums(bk) == [1, 2, 3] and "Carry-over" not in brief(bk)
    assert load(bk)["outside"] == [{"number": 2, "title": "Two", "reason": CAP}, {"number": 3, "title": "Three", "reason": CAP}]
    assert cli(capsys, "plan", "--reset")[0] == 0
    assert nums(bk) == [2, 3, 1] and HEAD + "#2 (1 round), #3 (1 round)" + TAIL_PLAN_PIN in brief(bk)
    assert load(bk)["outside"] == [{"number": 2, "title": "Two", "reason": CAP, "rounds": 2},
                                   {"number": 3, "title": "Three", "reason": CAP, "rounds": 2}]
    bk.batches = [{**BATCH, "issues": [2]}]
    assert cli(capsys, "plan", "--reset")[0] == 0
    assert nums(bk) == [2, 3, 1] and HEAD + "#2 (2 rounds), #3 (2 rounds)" + TAIL_PLAN_PIN in brief(bk)
    assert load(bk)["outside"] == [{"number": 3, "title": "Three", "reason": CAP, "rounds": 3},
                                   {"number": 1, "title": "One", "reason": CAP}]


def test_most_rounds_first_and_triage_resets_the_count(bk, capsys):
    bk.vis = "PRIVATE"
    seed(bk, outside=[{"number": 3, "title": "Three", "reason": CAP}, {"number": 2, "title": "Two", "reason": CAP, "rounds": 3}])
    assert cli(capsys, "plan")[0] == 0
    assert nums(bk) == [2, 3, 1] and HEAD + "#2 (3 rounds), #3 (1 round)" + TAIL_PLAN_PIN in brief(bk)
    assert load(bk)["outside"] == [{"number": 3, "title": "Three", "reason": "not planned (triage)"}]


def test_issue_past_the_fetch_limit_carried_into_the_brief(bk, capsys, monkeypatch):
    monkeypatch.setattr(bl, "ISSUE_LIMIT", 2)
    bk.vis = "PRIVATE"
    seed(bk, outside=[{"number": 3, "title": "Three", "reason": "not triaged (2 cap)"}])
    bk.batches = [{**BATCH, "issues": [3, 1]}]
    assert cli(capsys, "plan")[0] == 0
    assert nums(bk) == [3, 1] and HEAD + "#3 (1 round)" + TAIL_PLAN_PIN in brief(bk) and "#2" not in brief(bk)
    assert load(bk)["outside"] == [{"number": 2, "title": "Two", "reason": "not triaged (2 cap)"}]


def test_bad_rounds_count_as_one_and_bad_entries_are_ignored(bk, capsys, monkeypatch):
    monkeypatch.setattr(bl, "MAX_BATCHES", 1)
    bk.vis = "PRIVATE"
    seed(bk, outside=[{"number": 2, "title": "Two", "reason": CAP, "rounds": True},
                      {"number": 3, "title": "Three", "reason": CAP, "rounds": "x"}, {"number": [1], "reason": CAP}, "junk"])
    bk.batches = [{**BATCH, "issues": [1]}]
    assert cli(capsys, "plan")[0] == 0
    assert load(bk)["outside"] == [{"number": 2, "title": "Two", "reason": CAP, "rounds": 2},
                                   {"number": 3, "title": "Three", "reason": CAP, "rounds": 2}]


def test_jira_key_carried_first(jk, capsys):
    seed(jk, outside=[{"number": "PIX-2", "title": "Two", "reason": CAP}])
    assert cli(capsys, "plan", "--jql", "x")[0] == 0
    assert nums(jk) == ["PIX-2", "PIX-1"] and HEAD + "PIX-2 (1 round)" + TAIL_PLAN_PIN in brief(jk)
    d = load(jk)
    assert sorted(d["batches"][0]["issues"]) == ["PIX-1", "PIX-2"] and d["outside"] == []


def test_no_carry_no_line(bk, capsys):
    assert cli(capsys, "plan")[0] == 0
    assert "Carry-over" not in brief(bk)


def test_carry_helpers():
    out = [{"number": 2, "reason": CAP, "rounds": 4}, {"number": 5, "reason": "not triaged (200 cap)"},
           {"number": 6, "reason": "not planned (triage)"}, {"number": 7, "author": "eve"}, {"number": True, "reason": CAP}]
    assert bl.carry_rounds(out) == {2: 4, 5: 1}
    assert bl.carry_rounds(None) == {}
    trusted = [{"number": 5}, {"number": 2}, {"number": 9}]
    assert backlog_brief.carry_line(trusted, {2: 4, 5: 1}) == HEAD + "#5 (1 round), #2 (4 rounds)" + TAIL_PLAN_PIN
    assert backlog_brief.carry_line(trusted, {}) is None


def test_help_names_github_numbers(capsys):
    with pytest.raises(SystemExit):
        bl.main(["plan", "--help"])
    assert "GitHub numbers (362,#433) or Jira keys" in " ".join(capsys.readouterr().out.split())


PIN_HEAD = "Pinned: main chose these issues with --issues; plan each one."
PIN_AT = "work already on the default branch (at 48888dd, version 1.5.125) is not missing."


def test_pinned_line_text_622():
    r = backlog_brief.pinned_line("48888dd", "1.5.125")
    assert r.startswith(PIN_HEAD) and r.endswith('(e.g. "needs 1.6.0 first"); ' + PIN_AT)
    assert backlog_brief.pinned_line(None, None).endswith("work already on the default branch is not missing.")
    assert backlog_brief.pinned_line(None, "1.5.125").endswith("work already on the default branch (version 1.5.125) is not missing.")
    assert "\x1b" not in backlog_brief.pinned_line("ab\x1bcd", "1.5\x1b")


def test_triage_brief_puts_the_pinned_line_before_rules_622():
    issues = [{"number": 1, "title": "t", "body": "b"}]
    lines = backlog_brief.triage_brief(issues, {"repo": "r", "max_batches": 3, "pinned": {"head": "48888dd", "version": "1.5.125"}}).splitlines()
    i = next(k for k, x in enumerate(lines) if x.startswith("Pinned: "))
    assert lines[i] == backlog_brief.pinned_line("48888dd", "1.5.125") and lines[i + 1].startswith("Rules: ")
    assert "Pinned:" not in backlog_brief.triage_brief(issues, {"repo": "r", "max_batches": 3})


def test_pinned_plan_writes_one_line_built_by_the_brief_622(bk, capsys, no_acli, monkeypatch):
    import inspect
    from superlite.backlog import intake as bi
    from superlite.backlog import ship as backlog_ship
    monkeypatch.setattr(bl, "_subjects", lambda root, ref: ["48888dd\tsubject"])
    monkeypatch.setattr(backlog_ship, "_current_version", lambda root: "1.5.125")
    assert cli(capsys, "plan", "--issues", "2,#1")[0] == 0
    lines = brief(bk).splitlines()
    pins = [k for k, x in enumerate(lines) if x.startswith("Pinned: ")]
    assert len(pins) == 1 and lines[pins[0]] == backlog_brief.pinned_line("48888dd", "1.5.125") and lines[pins[0] + 1].startswith("Rules: ")
    assert not hasattr(bi, "pinned_rule") and not hasattr(bi, "insert_before_rules")
    assert "extra" not in inspect.signature(bl._triage).parameters


@pytest.mark.parametrize("opened", [[], [batch("B8", ["c.py"], issues=[1])]], ids=["no_open_batch", "next_to_an_open_batch"])
def test_pinned_shipped_issue_triage_leaves_out_stays_listed_1298(bk, capsys, monkeypatch, no_acli, opened):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    seed(bk, batches=[batch("B7", ["a.py"], "shipped", issues=[5]), *opened])
    lagging(bk, monkeypatch, {5: rest(5, "Five"), 6: rest(6, "Six")})
    bk.batches = [{**BATCH, "topic": "six", "issues": [6], "files": ["b.py"]}]
    rc, out = cli(capsys, "plan", "--issues", "5,6", "--add")
    assert rc == 0 and "already shipped?: #5 in B7: planned anyway (pinned)" in out
    assert [(o["number"], o["reason"]) for o in load(bk)["outside"]] == [(5, "not planned (triage)")]
    assert "not planned (triage): #5" in out.splitlines()
    assert "not planned (triage): #5" in cli(capsys, "status")[1].splitlines()


# --- backlog_plan_proposal_297 --------------------------------------------------------------------------------------

Q = {"questions": [{"question": "Which store?", "header": "Dependencies!",
                    "options": [{"label": "A (Recommended)", "description": "a"}, {"label": "B", "description": "b"}]}]}
OK = {"by": "AskUserQuestion", "time": "2026-11-08T10:00:00Z"}


def test_a_proposal_file_is_applied_without_a_worker(bk, capsys):
    backlog_state.update(backlog_state.path(bk.root), lambda d: d.update(approved_ship=OK))
    f = write(bk, {"batches": [BATCH]})
    rc, out = cli(capsys, "plan", "--proposal", f)
    d = load(bk)
    assert rc == 0 and "B1 | #1 #2 | planned" in out
    assert bk.calls == [] and not (bk.sd / "briefs" / "triage.md").exists()
    assert d["repo"] == "o/r" and d["approved_ship"] is None and [b["id"] for b in d["batches"]] == ["B1"]
    assert d["titles"] == {"1": "One", "2": "Two"} and d["outside"] == [{"number": 3, "title": "Three", "author": "eve"}]


def test_a_triage_report_with_a_json_block_is_read(bk, capsys):
    f = write(bk, "Status: DONE\n```json\n" + json.dumps({"status": "DONE", "batches": [BATCH]}) + "\n```\n", "triage.md")
    assert cli(capsys, "plan", "--proposal", f)[0] == 0 and load(bk)["batches"][0]["issues"] == [1, 2]


def test_texts_in_the_file_are_cut_and_named(bk, capsys):
    f = write(bk, {"batches": [{**BATCH, "decisions": [Q]}]})
    rc, out = cli(capsys, "plan", "--proposal", f)
    assert rc == 0 and out.endswith('shortened: "Which store?" header: 13 -> 12 characters\n')
    assert load(bk)["batches"][0]["decisions"][0]["questions"][0]["header"] == "Dependencies"


def test_a_kept_proposal_applies_after_a_repair(bk, capsys):
    bk.batches = [{**BATCH, "issues": [1, 9], "decisions": [Q]}]
    rc, out = cli(capsys, "plan")
    kept = bk.sd / "backlog-proposal.json"
    assert rc == 3 and "B1: unknown issue #9" in out and f"proposal kept: {kept}" in out
    p = json.loads(kept.read_text())
    p["batches"][0]["issues"] = [1]
    kept.write_text(json.dumps(p))
    rc, out = cli(capsys, "plan", "--proposal", str(kept))
    assert rc == 0 and "B1 | #1 | planned" in out and "shortened" not in out


def test_a_rejected_file_is_kept_and_names_no_worker(bk, capsys):
    f = write(bk, {"status": "DONE", "summary": "s", "batches": [{**BATCH, "issues": [9]}]})
    rc, out = cli(capsys, "plan", "--proposal", f)
    kept = bk.sd / "backlog-proposal.json"
    assert (rc, out) == (3, f"BLOCKED: proposal rejected\nB1: unknown issue #9\nproposal kept: {kept}\n")
    assert json.loads(kept.read_text())["batches"][0]["issues"] == [9] and load(bk)["batches"] == []


def test_unreadable_or_shapeless_files_are_refused_before_gh(bk, capsys):
    missing = str(bk.root / "nope.json")
    rc, out = cli(capsys, "plan", "--proposal", missing)
    assert rc == 2 and out.startswith(f"BLOCKED: proposal {missing} unreadable: ") and out.count("\n") == 1
    raw = bk.root / "bin.json"
    raw.write_bytes(b"\xff\xfe\x00")
    rc, out = cli(capsys, "plan", "--proposal", str(raw))
    assert rc == 2 and out.startswith(f"BLOCKED: proposal {raw} unreadable: ")
    for body in ("[1, 2]", "no json here", '```json\n{"x": 1}\n```\n', "[" * 100000 + "]" * 100000):
        f = write(bk, body, "bad.txt")
        assert cli(capsys, "plan", "--proposal", f) == (2, f"BLOCKED: proposal {f} holds no JSON object\n")
    assert bk.gh == [] and bk.calls == []


def test_open_batches_refuse_before_the_file_is_read(bk, capsys):
    f = write(bk, {"batches": [BATCH]})
    assert cli(capsys, "plan", "--proposal", f)[0] == 0
    assert cli(capsys, "plan", "--proposal", str(bk.root / "nope.json")) == (2, "BLOCKED: backlog has open batches (B1 planned); sl backlog plan --reset drops them and plans every open issue again (shipped batches stay)\n")
    assert cli(capsys, "plan", "--reset", "--proposal", f)[0] == 0 and [b["id"] for b in load(bk)["batches"]] == ["B1"]


def test_clashing_batches_merge_and_renumber_after_shipped_ones(bk, capsys):
    assert cli(capsys, "plan")[0] == 0
    backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, "B1").update({"state": "shipped", "issues": [91]}))
    f = write(bk, {"batches": [{**BATCH, "issues": [1]}, {**BATCH, "id": "B2", "topic": "second", "issues": [2]}]})
    assert cli(capsys, "plan", "--proposal", f)[0] == 0
    assert [(b["id"], b["state"], b["issues"]) for b in load(bk)["batches"]] == [("B1", "shipped", [91]), ("B2", "planned", [1, 2])]


def test_deeply_nested_and_non_dict_batches_are_rejected_not_crashed(bk, capsys):
    deep = '{"batches": [1, "x", null], "x": ' + "[" * 900 + "]" * 900 + "}"
    rc, out = cli(capsys, "plan", "--proposal", write(bk, deep))
    assert rc == 3 and out.startswith("BLOCKED: proposal rejected\nbatch 1: not an object") and "triage worker" not in out
    rc, out = cli(capsys, "plan", "--proposal", write(bk, {"foo": 1}))
    assert rc == 3 and "not an object with batches" in out


def test_a_batch_started_meanwhile_is_not_overwritten_and_names_no_triage(bk, capsys, monkeypatch):
    from superlite.backlog import cli as bl
    f = write(bk, {"batches": [BATCH]})
    real = backlog_base._gh

    def gh(*a, **k):
        r = real(*a, **k)
        backlog_state.update(backlog_state.path(bk.root), lambda d: d["batches"].append({**BATCH, "id": "B9", "state": "running"}))
        return r
    monkeypatch.setattr(backlog_base, "_gh", gh)
    rc, out = cli(capsys, "plan", "--proposal", f)
    assert rc == 3 and "changed while the proposal was checked" in out and "triage" not in out


def test_a_bom_prefixed_proposal_is_applied(bk, capsys):
    f = bk.root / "bom.json"
    f.write_bytes(b"\xef\xbb\xbf" + json.dumps({"batches": [BATCH]}).encode())
    rc, out = cli(capsys, "plan", "--proposal", str(f))
    assert rc == 0 and "B1 | #1 #2 | planned" in out and bk.calls == []


def test_an_empty_proposal_path_is_unreadable_not_a_triage(bk, capsys):
    rc, out = cli(capsys, "plan", "--proposal", "")
    assert rc == 2 and out.startswith("BLOCKED: proposal  unreadable: ")
    assert bk.calls == [] and bk.gh == []


# --- backlog_plan_reasons_472 ---------------------------------------------------------------------------------------
# sl backlog plan stores the triage worker's left-out reasons and names the empty-proposal way out (#472, #509).

@pytest.fixture
def lo(bk, monkeypatch):
    """bk.left_out goes into the triage report next to the batches."""
    bk.left_out = None
    io = sys.modules["superlite.fleet.io"]

    def wait(sd, ids, timeout_ms):
        (sd / "fleet" / "reports").mkdir(parents=True, exist_ok=True)
        block = {"status": bk.status, "files": [], "tests": "", "findings": [], "summary": bk.summary, "batches": bk.batches}
        if bk.left_out is not None:
            block["left_out"] = bk.left_out
        (sd / "fleet" / "reports" / "triage.md").write_text("Status: DONE\n```json\n" + json.dumps(block) + "\n```")
        return [{"id": ids[0], "status": "DONE"}]
    monkeypatch.setattr(io, "wait", wait)
    return bk


@pytest.mark.usefixtures("clean_env")
def test_triage_reason_stored_and_shown(lo, capsys):
    lo.batches = [{**BATCH, "issues": [1]}]
    lo.left_out = [{"issues": [2], "reason": "needs design"}]
    rc, out = cli(capsys, "plan")
    assert rc == 0
    assert {"number": 2, "title": "Two", "reason": "not planned (triage: needs design)"} in load(lo)["outside"]
    assert "not planned (triage: needs design): #2" in out.splitlines()


@pytest.mark.usefixtures("clean_env")
def test_cap_without_reason_keeps_cap(lo, capsys, monkeypatch):
    monkeypatch.setattr(bl, "MAX_BATCHES", 1)
    lo.vis = "PRIVATE"
    lo.batches = [{**BATCH, "issues": [1]}]
    lo.left_out = [{"issues": [3], "reason": "dup of 1"}]
    assert cli(capsys, "plan")[0] == 0
    by = {o["number"]: o["reason"] for o in load(lo)["outside"]}
    assert by == {2: "not planned (cap)", 3: "not planned (triage: dup of 1)"}


@pytest.mark.usefixtures("clean_env")
def test_shipped_issue_never_left_out(lo, capsys):
    p = bs.path(lo.root)
    d = bs.default()
    d["batches"] = [{"id": "B1", "topic": "old", "issues": [2], "state": "shipped"}]
    d["outside"] = [{"number": 2, "title": "Two", "reason": "not planned (cap)"}]
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d))
    lo.batches = [{**BATCH, "issues": [1]}]
    assert cli(capsys, "plan", "--issues", "1")[0] == 0
    assert all(o["number"] != 2 for o in load(lo)["outside"])


@pytest.mark.usefixtures("clean_env")
def test_empty_proposal_names_reasons_and_skip(lo, capsys):
    lo.batches = []
    lo.left_out = [{"issues": [1], "reason": "needs a human"}]
    rc, out = cli(capsys, "plan")
    lines = out.splitlines()
    assert rc == 0
    assert "not planned (triage: needs a human): #1" in lines
    assert "not planned (triage): #2" in lines
    assert lines[-1] == "nothing to plan: the proposal holds no batch; sl backlog skip <issue> keeps an issue out of every later plan"
    assert next(x for x in lines if x.startswith("triage worker")) == "triage worker DONE: x"


@pytest.mark.usefixtures("clean_env")
def test_reject_line_counts_batches(lo, capsys):
    two = [{**BATCH, "id": "B1", "issues": [9]}, {**BATCH, "id": "B2", "issues": [9], "files": ["b.py"]}]
    lo.batches = two
    rc, out = cli(capsys, "plan")
    assert rc == 3 and "(the proposal holds 2 batches)" in out
    (lo.root / ".superlite" / "backlog-proposal.json").unlink()
    lo.batches = two[:1]
    rc, out = cli(capsys, "plan")
    assert rc == 3 and "1 batch)" in out and "1 batches" not in out


@pytest.mark.usefixtures("clean_env")
def test_jira_left_out_reason(jk, lo, capsys):
    jk.batches = [{**JB, "issues": ["PIX-1"]}]
    jk.left_out = [{"issues": ["pix-2"], "reason": "outside work"}]
    assert cli(capsys, "plan", "--jql", "project = PIX")[0] == 0
    by = {o["number"]: o["reason"] for o in load(jk)["outside"]}
    assert by == {"PIX-2": "not planned (triage: outside work)"}


@pytest.mark.usefixtures("clean_env")
def test_brief_names_topic_limit_and_left_out():
    b = backlog_brief.triage_brief([{"number": 1, "title": "t"}], {"repo": "r", "max_batches": 3})
    assert "at most 40 characters" in b and "left_out" in b and "batch cap of 3" in b
    j = backlog_brief.triage_brief([{"number": "PIX-1", "title": "t"}], {"repo": "r", "max_batches": 3})
    assert '"left_out": [{"issues": ["<KEY>"]' in j


@pytest.mark.usefixtures("clean_env")
def test_brief_cap_cut_issues_get_no_left_out_entry():
    brief = backlog_brief.triage_brief([{"number": 1, "title": "t"}], {"repo": "r", "max_batches": 3})
    assert "only because of the batch cap" in brief and "no left_out entry" in brief


# --- backlog_plan_reset_369 -----------------------------------------------------------------------------------------

RESET = "; sl backlog plan --reset drops them and plans every open issue again (shipped batches stay)"
BUSY = "; --reset is refused too while a batch is running or needs_decision"
TWO = [{**BATCH, "issues": [1]}, {**BATCH, "id": "B2", "topic": "second", "issues": [2], "files": ["b.py"]}]


def _state(bk, bid, state):
    backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, bid).update({"state": state}))


def test_plan_names_reset_while_only_planned_or_parked_batches_are_open(bk, capsys):
    bk.batches = TWO
    assert cli(capsys, "plan")[0] == 0
    _state(bk, "B2", "parked")
    assert cli(capsys, "plan") == (2, "BLOCKED: backlog has open batches (B1 planned, B2 parked)" + RESET + "\n")
    assert cli(capsys, "plan", "--reset")[0] == 0
    assert [(b["id"], b["state"]) for b in load(bk)["batches"]] == [("B1", "planned"), ("B2", "planned")]


@pytest.mark.parametrize("state", ["running", "needs_decision"])
def test_plan_refusal_says_reset_is_refused_with_a_live_batch(bk, capsys, state):
    bk.batches = TWO
    cli(capsys, "plan")
    _state(bk, "B1", state)
    want = (2, f"BLOCKED: backlog has open batches (B1 {state}, B2 planned)" + BUSY + "\n")
    assert cli(capsys, "plan") == want
    assert cli(capsys, "plan", "--reset") == want
    assert [b["state"] for b in load(bk)["batches"]] == [state, "planned"]


def test_open_refusal_lists_every_open_batch():
    open_ = [{"id": "B4", "state": "planned"}, {"id": "B5", "state": "needs_decision"}]
    assert backlog.open_refusal(open_, open_[1:]) == "BLOCKED: backlog has open batches (B4 planned, B5 needs_decision)" + BUSY
    assert backlog.open_refusal(open_[:1], []) == "BLOCKED: backlog has open batches (B4 planned)" + RESET


def test_plan_help_describes_reset(capsys):
    with pytest.raises(SystemExit):
        backlog.main(["plan", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert ("drop the planned and parked batches and plan every open issue again; shipped batches stay; "
            "refused while a batch is running or needs_decision") in out


def test_status_names_plan_when_nothing_is_open(bk, capsys):
    assert cli(capsys, "status") == (0, "backlog: 0 batches, 0 running, 0 shipped, ship not approved\nnext: sl backlog plan\n")
    cli(capsys, "plan")
    assert "next: sl backlog plan" not in cli(capsys, "status")[1]
    _state(bk, "B1", "shipped")
    assert cli(capsys, "status")[1].splitlines()[-1] == "next: sl backlog plan"
    _state(bk, "B1", "parked")
    assert "next: sl backlog plan" not in cli(capsys, "status")[1]


# --- backlog_plan_round ---------------------------------------------------------------------------------------------

APPROVAL = {"by": "AskUserQuestion", "time": "t"}


def approve(bk):
    backlog_state.update(backlog_state.path(bk.root), lambda d: d.__setitem__("approved_ship", dict(APPROVAL)))


def questions(capsys):
    import json
    return json.loads(cli(capsys, "decide", "--print")[1])["questions"]


def test_reset_plan_clears_ship_approval(bk, capsys):
    assert cli(capsys, "plan")[0] == 0
    approve(bk)
    rc, out = cli(capsys, "plan", "--reset")
    assert rc == 0 and load(bk)["approved_ship"] is None
    assert out.splitlines()[0].endswith("ship not approved")
    assert questions(capsys)[-1]["question"] == backlog_state.SHIP_Q


def test_next_round_plan_clears_ship_approval(bk, capsys):
    cli(capsys, "plan")
    approve(bk)
    backlog_state.update(backlog_state.path(bk.root), lambda d: d["batches"][0].update(state="shipped", issues=[91]))
    bk.batches = [{**BATCH, "issues": [2]}]
    assert cli(capsys, "plan")[0] == 0
    assert load(bk)["approved_ship"] is None


def test_rejected_plan_keeps_ship_approval(bk, capsys):
    cli(capsys, "plan")
    approve(bk)
    bk.batches = [{**BATCH, "issues": [99]}]
    assert cli(capsys, "plan", "--reset")[0] == 3
    assert load(bk)["approved_ship"] == APPROVAL


def test_left_out_issue_in_outside_with_triage_reason(bk, capsys):
    bk.batches = [{**BATCH, "issues": [1]}]
    rc, out = cli(capsys, "plan")
    assert rc == 0
    assert load(bk)["outside"] == [{"number": 3, "title": "Three", "author": "eve"},
                                   {"number": 2, "title": "Two", "reason": "not planned (triage)"}]
    assert "not planned (triage): #2" in out.splitlines()


def test_left_out_at_cap_reason(bk, capsys, monkeypatch):
    monkeypatch.setattr(backlog, "MAX_BATCHES", 1)
    bk.batches = [{**BATCH, "issues": [1]}]
    assert cli(capsys, "plan")[0] == 0
    assert {"number": 2, "title": "Two", "reason": "not planned (cap)"} in load(bk)["outside"]


def test_issues_past_limit_listed(bk, capsys, monkeypatch):
    monkeypatch.setattr(backlog, "ISSUE_LIMIT", 2)
    bk.batches = [{**BATCH, "issues": [1, 2]}]
    assert cli(capsys, "plan")[0] == 0
    assert "#3" not in (bk.sd / "briefs" / "triage.md").read_text()
    assert load(bk)["outside"] == [{"number": 3, "title": "Three", "reason": "not triaged (2 cap)"}]
    assert not any("#3" in q["question"] for q in questions(capsys))


def test_skipped_issue_past_limit_not_listed(bk, capsys, monkeypatch):
    monkeypatch.setattr(backlog, "ISSUE_LIMIT", 2)
    cli(capsys, "skip", "3")
    bk.batches = [{**BATCH, "issues": [1, 2]}]
    assert cli(capsys, "plan")[0] == 0
    assert load(bk)["outside"] == []


def test_status_lists_left_out(bk, capsys):
    bk.batches = [{**BATCH, "issues": [1]}]
    cli(capsys, "plan")
    assert "not planned (triage): #2" in cli(capsys, "status")[1].splitlines()
    assert not any("#2" in q["question"] for q in questions(capsys))


def test_next_plan_replaces_left_out(bk, capsys):
    bk.batches = [{**BATCH, "issues": [1]}]
    cli(capsys, "plan")
    bk.batches = [BATCH]
    assert cli(capsys, "plan", "--reset")[0] == 0
    assert not any("reason" in o for o in load(bk)["outside"])


def test_cap_reason_uses_proposal_batch_count_after_separate(bk, capsys, monkeypatch):
    monkeypatch.setattr(backlog, "MAX_BATCHES", 2)
    bk.vis = "PRIVATE"
    bk.batches = [{**BATCH, "issues": [1]}, {**BATCH, "id": "B2", "issues": [2]}]
    rc, _ = cli(capsys, "plan")
    d = load(bk)
    assert rc == 0 and len(d["batches"]) == 1
    assert {"number": 3, "title": "Three", "reason": "not planned (cap)"} in d["outside"]


# --- backlog_plan_shipped_585 ---------------------------------------------------------------------------------------

TWO_PLAN_SHIPPED = {**BATCH, "issues": [2]}
REAL_SUBJECTS = bl._subjects  # saved before the autouse fake patches it; no importlib.reload mid-suite


def brief_plan_shipped(bk):
    return (bk.sd / "briefs" / "triage.md").read_text()


@pytest.mark.usefixtures("_env")
def test_issue_of_shipped_batch_is_not_triaged(bk, capsys):
    bs.update(bs.path(bk.root), lambda d: d["batches"].append({**BATCH, "id": "B7", "issues": [1], "state": "shipped"}))
    bk.batches = [TWO_PLAN_SHIPPED]
    rc, out = cli(capsys, "plan")
    assert rc == 0 and "#1 One" not in brief_plan_shipped(bk) and "#2 Two" in brief_plan_shipped(bk)
    assert "already shipped: #1 in B7" in out


@pytest.mark.usefixtures("_env")
def test_merged_subject_leaves_issue_out(bk, capsys, monkeypatch):
    monkeypatch.setattr(bl, "_subjects", lambda root, ref: ["abc1234\tFix two (#2) (#40)"])
    bk.batches = [{**BATCH, "issues": [1]}]
    rc, out = cli(capsys, "plan")
    assert rc == 0 and "#2 Two" not in brief_plan_shipped(bk)
    assert {"number": 2, "title": "Two", "reason": "not planned (shipped: PR #40)"} in [
        {k: o[k] for k in ("number", "title", "reason")} for o in load(bk)["outside"] if "reason" in o]
    assert "not planned (shipped: PR #40): #2" in out


@pytest.mark.usefixtures("_env")
def test_pinned_shipped_issue_is_planned_anyway(bk, capsys, monkeypatch):
    monkeypatch.setattr(bl, "_subjects", lambda root, ref: ["abc1234\tFix two (#2) (#40)"])
    bk.batches = [TWO_PLAN_SHIPPED]
    rc, out = cli(capsys, "plan", "--issues", "2")
    assert rc == 0 and load(bk)["batches"][0]["issues"] == [2]
    assert "already shipped?: #2 named by merged PR #40: planned anyway (pinned)" in out


@pytest.mark.usefixtures("_env")
def test_everything_shipped_plans_nothing(bk, capsys, monkeypatch):
    monkeypatch.setattr(bl, "_subjects", lambda root, ref: ["abc1234\tFix (#1) (#40)", "def5678\tFix (#2) (#41)"])
    before = bs.path(bk.root).exists()
    rc, out = cli(capsys, "plan")
    assert rc == 0 and "nothing to plan: every issue is already shipped" in out
    assert bs.path(bk.root).exists() == before
    assert not any(c[0] in ("spawn", "send") for c in bk.calls)


@pytest.mark.usefixtures("_env")
def test_pinned_brief_has_the_rule(bk, capsys):
    bk.batches = [TWO_PLAN_SHIPPED]
    assert cli(capsys, "plan", "--issues", "2")[0] == 0
    assert "Pinned: main chose these issues" in brief_plan_shipped(bk)
    cli(capsys, "plan", "--reset")
    assert "Pinned:" not in brief_plan_shipped(bk)


@pytest.mark.usefixtures("_env")
def test_blocked_pin_gets_check_line(bk, capsys):
    prop = {"status": "DONE", "summary": "x", "batches": [{**BATCH, "issues": [1]}],
            "left_out": [{"issues": [2], "reason": "needs the fleet rework first"}]}
    f = bk.root / "p.json"
    f.write_text(json.dumps(prop))
    rc, out = cli(capsys, "plan", "--issues", "1,2", "--proposal", str(f))
    assert rc == 0
    assert 'check: #2 left out as "needs the fleet rework first" without naming the missing commit or version; sl backlog plan --issues 2 --add plans it again' in out


@pytest.mark.usefixtures("_env")
def test_subjects_failure_gives_empty(tmp_path):
    main = bl.main
    assert REAL_SUBJECTS(tmp_path / "nope", "main") == []
    assert bl.main is main  # no reload: test_backlog_cli and the others keep the module's own objects


class Jira:
    def __init__(self, bk, monkeypatch, view):
        self.bk = bk
        bk.batches = [{**BATCH, "issues": ["PIX-1", "PIX-2"]}]
        monkeypatch.setattr(backlog_base, "_acli", lambda args: [tc_acli()[0]])
        self.seen = []

        def by_key(keys):
            self.seen.append(list(keys))
            return view(keys)
        monkeypatch.setattr(backlog_tracker, "jira_by_key", by_key)


def tc_acli():
    return [{"key": "PIX-1", "fields": {"summary": "One", "description": None}}]


@pytest.mark.usefixtures("_env")
def test_missing_jira_key_read_by_key(bk, capsys, monkeypatch):
    j = Jira(bk, monkeypatch, lambda keys: ([{"number": "PIX-2", "title": "Two", "body": ""}], []))
    rc, out = cli(capsys, "plan", "--issues", "PIX-1,PIX-2")
    assert rc == 0 and j.seen == [["PIX-2"]]
    assert load(bk)["batches"][0]["issues"] == ["PIX-1", "PIX-2"]


@pytest.mark.usefixtures("_env")
def test_missing_jira_key_others_plan(bk, capsys, monkeypatch):
    Jira(bk, monkeypatch, lambda keys: ([], list(keys)))
    bk.batches = [{**BATCH, "issues": ["PIX-1"]}]
    rc, out = cli(capsys, "plan", "--issues", "PIX-1,PIX-2")
    assert rc == 0 and load(bk)["batches"][0]["issues"] == ["PIX-1"]
    assert "not found: PIX-2 (Jira search and read by key); sl backlog plan --issues PIX-2 --add retries it" in out


@pytest.mark.usefixtures("_env")
def test_all_pinned_jira_keys_missing_blocks(bk, capsys, monkeypatch):
    Jira(bk, monkeypatch, lambda keys: ([], list(keys)))
    monkeypatch.setattr(backlog_base, "_acli", lambda args: [])
    rc, out = cli(capsys, "plan", "--issues", "PIX-2")
    assert (rc, out) == (3, "BLOCKED: Jira issue PIX-2 not found\n")


@pytest.mark.usefixtures("_env")
def test_status_reads_markers_in_one_call(bk, capsys, monkeypatch):
    def seed(d):
        d["repo"] = "o/r"
        d["batches"] = [{**BATCH, "id": "B1", "issues": [5], "state": "shipped", "open_issues": [5]},
                        {**BATCH, "id": "B2", "issues": [6], "state": "shipped", "open_issues": [6, "PIX-1"]}]
    bs.update(bs.path(bk.root), seed)
    calls = []

    def fake(repo, issues, root, failed=None):
        calls.append((repo, list(issues)))
        return [6]
    monkeypatch.setattr(backlog_tracker, "open_now", fake)
    rc, out = cli(capsys, "status")
    assert rc == 0 and calls == [("o/r", [5, 6, "PIX-1"])]
    assert [b["open_issues"] for b in load(bk)["batches"]] == [[], [6]]


# --- backlog_plan_source_473 ----------------------------------------------------------------------------------------
# sl backlog plan remembers its source, takes --github and --max-batches, and passes the carry dict (#473, #452).

NO_SOURCE = ('BLOCKED: no backlog source remembered and {} names Jira; run sl backlog plan --jql "<query>" '
             'for Jira issues or --github for GitHub issues (--issues pins single issues); a plain plan then reuses the choice')
NO_JQL = ('BLOCKED: the last plan read Jira issues by key and remembers no JQL; run sl backlog plan --jql "<query>", '
          '--issues KEYS or --github')
LINE = 'source: Jira --jql "project = PIX" (remembered from the last plan; --github, --jql or --issues picks another)'


def source(ns):
    return load(ns).get("source")


@pytest.mark.usefixtures("clean_env")
def test_jql_remembered_and_reused(jk, capsys):
    assert cli(capsys, "plan", "--jql", "project = PIX")[0] == 0
    assert source(jk) == {"tracker": "jira", "jql": "project = PIX"}
    jk.acli.clear()
    jk.gh.clear()
    rc, out = cli(capsys, "plan", "--reset")
    assert rc == 0 and out.splitlines()[0] == LINE
    assert jk.acli[0][jk.acli[0].index("--jql") + 1] == "project = PIX"
    assert not any(g[:1] == ["api"] for g in jk.gh)


@pytest.mark.usefixtures("clean_env")
def test_github_remembered_no_line(bk, capsys):
    rc, out = cli(capsys, "plan")
    assert rc == 0 and source(bk) == {"tracker": "github"} and "source:" not in out


@pytest.mark.usefixtures("clean_env")
def test_agents_md_jira_refuses_before_any_call(bk, capsys):
    (bk.root / "AGENTS.md").write_text("Tracker: JIRA project PIX")
    assert cli(capsys, "plan") == (2, NO_SOURCE.format("AGENTS.md") + "\n")
    assert bk.gh == []
    assert cli(capsys, "plan", "--github")[0] == 0 and source(bk) == {"tracker": "github"}
    assert cli(capsys, "plan", "--reset")[0] == 0


@pytest.mark.usefixtures("clean_env")
def test_claude_md_checked(bk, capsys):
    (bk.root / "CLAUDE.md").write_text("we use jira here")
    assert cli(capsys, "plan") == (2, NO_SOURCE.format("CLAUDE.md") + "\n")


@pytest.mark.usefixtures("clean_env")
def test_word_inside_name_not_jira(bk, capsys):
    (bk.root / "AGENTS.md").write_text("see jirafy.py")
    assert cli(capsys, "plan")[0] == 0


@pytest.mark.usefixtures("clean_env")
def test_key_pin_keeps_jql(jk, capsys):
    assert cli(capsys, "plan", "--jql", "Q")[0] == 0
    jk.batches = [{**JB, "issues": ["PIX-1"]}]
    jk.ret = [ACLI[0]]
    assert cli(capsys, "plan", "--reset", "--issues", "PIX-1")[0] == 0
    assert source(jk) == {"tracker": "jira", "jql": "Q"}


@pytest.mark.usefixtures("clean_env")
def test_key_pin_without_jql_then_plain_refused(jk, capsys):
    jk.batches = [{**JB, "issues": ["PIX-1"]}]
    jk.ret = [ACLI[0]]
    assert cli(capsys, "plan", "--issues", "PIX-1")[0] == 0
    assert source(jk) == {"tracker": "jira"}
    assert cli(capsys, "plan", "--reset") == (2, NO_JQL + "\n")


@pytest.mark.usefixtures("clean_env")
def test_github_excludes_jql(bk, capsys):
    with pytest.raises(SystemExit) as e:
        cli(capsys, "plan", "--github", "--jql", "x")
    assert e.value.code == 2


@pytest.mark.usefixtures("clean_env")
@pytest.mark.parametrize("n", ["0", "21"])
def test_max_batches_bounds(bk, capsys, n):
    assert cli(capsys, "plan", "--max-batches", n) == (2, "BLOCKED: --max-batches: 1 to 20\n")
    assert bk.gh == []


@pytest.mark.usefixtures("clean_env")
def test_max_batches_sets_cap(bk, capsys):
    bk.vis = "PRIVATE"
    bk.batches = [{**BATCH, "issues": [1]}]
    assert cli(capsys, "plan", "--max-batches", "1")[0] == 0
    d = load(bk)
    assert [o["reason"] for o in d["outside"] if o["number"] == 2] == ["not planned (cap)"]
    assert d["max_batches"] == 1 and "Propose at most 1 batches" in (bk.sd / "briefs" / "triage.md").read_text()


@pytest.mark.usefixtures("clean_env")
def test_rejected_plan_keeps_source(jk, capsys):
    assert cli(capsys, "plan", "--jql", "Q")[0] == 0
    jk.batches, jk.status = [], "NEEDS_CONTEXT"
    assert cli(capsys, "plan", "--reset", "--github")[0] == 3
    assert source(jk) == {"tracker": "jira", "jql": "Q"}
    jk.batches, jk.status = [], "DONE"
    assert cli(capsys, "plan", "--reset", "--github")[0] == 0
    assert source(jk) == {"tracker": "jira", "jql": "Q"}


@pytest.mark.usefixtures("clean_env")
def test_carry_always_passed(bk, capsys):
    assert cli(capsys, "plan")[0] == 0
    assert "Carry-over" not in (bk.sd / "briefs" / "triage.md").read_text()


# --- backlog_plan_stall ---------------------------------------------------------------------------------------------

def test_plan_stops_a_triage_worker_whose_brief_stalls(bk, capsys, monkeypatch):
    def send(sd, wid, brief, label=""):
        raise herdr_client.HerdrError("agent_prompt_stalled", "no working state")
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "send_brief", send, raising=False)
    monkeypatch.setattr(sys.modules["superlite.fleet.cli"], "stop", lambda sd, ids=None, all_=False: bk.calls.append(("stop", ids)), raising=False)
    assert cli(capsys, "plan") == (3, "BLOCKED: triage worker W1 got no brief (agent_prompt_stalled: no working state); worker stopped\n")
    assert ("stop", ["W1"]) in bk.calls
    assert load(bk)["batches"] == []
