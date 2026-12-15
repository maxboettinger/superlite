"""Backlog run, answer, park and the run loop."""
import contextlib
import json
import os
import pytest
import subprocess
import sys
import types
from datetime import datetime
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from backlog_fixtures import APPROVED, batch as b, batch, Q
from helpers import SCRIPTS
from helpers.backlog import (
    _bk, b as b_run_answer, backlog_run_bk as bk, br, bs, get, Herdr, locked, put, run, running, sh, ship,
)
from helpers.workflow import make_run

from unit.backlog_support import brief_of, clock, fleet_of, GIT, git_run as git, parked

from superlite.backlog import (
    cli as backlog, base as backlog_base, brief as backlog_brief, checks as backlog_checks,
    in_progress as backlog_in_progress, run as backlog_run, shipped as backlog_shipped, state as backlog_state,
)
from superlite.core import run_config
from superlite.fleet import io as fleet_io, lead as fleet_lead
from superlite.gitops import trees
from superlite.orchestrator import orchestrator
from superlite.core import usage_limits


# --- backlog_in_progress_813 ----------------------------------------------------------------------------------------

ACLI_ERR = "acli jira workitem search failed: x"


def br_in_progress(name):
    return {"kind": "branch", "name": name}


def test_match_jira_key_bounds():
    names = [br_in_progress("feature/pix-2-login"), br_in_progress("PIX-21"), br_in_progress("XPIX-2"), br_in_progress("bugfix/abc_PIX-2")]
    assert backlog_in_progress.match("PIX-2", names) == [br_in_progress("feature/pix-2-login"), br_in_progress("bugfix/abc_PIX-2")]


def test_match_github_number_last_part():
    names = [br_in_progress(n) for n in ["fix/812-release", "issue-812", "gh_812", "812", "dependabot/x/action-1.2.812",
                             "superlite/b812-x", "node-812", "fix/8120-x"]]
    assert backlog_in_progress.match(812, names) == names[:4]


def test_match_worktree_hides_its_branch_hit():
    wt = {"kind": "worktree", "name": "/r/.claude/worktrees/7-login", "branch": "7-login"}
    assert backlog_in_progress.match(7, [wt, br_in_progress("7-login")]) == [wt]
    wt2 = {"kind": "worktree", "name": "/r/wt/issue-7", "branch": "misc"}
    assert backlog_in_progress.match(7, [wt2, br_in_progress("misc")]) == [wt2]


def _git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-c", "user.email=a@b.c", "-c", "user.name=t", *args], cwd=cwd, env=env, check=True,
                   capture_output=True)


def test_git_names_reads_worktrees_and_branches(tmp_path, monkeypatch):
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "c")
    _git(repo, "branch", "5-x")
    w1, w2 = tmp_path / "w1", tmp_path / "w2"
    _git(repo, "worktree", "add", "-q", "-b", "6-y", str(w1))
    _git(repo, "worktree", "add", "-q", "--detach", str(w2))
    _git(repo, "update-ref", "refs/remotes/origin/7-z", "HEAD")
    _git(repo, "update-ref", "refs/remotes/origin/HEAD", "HEAD")
    names, err = backlog_in_progress.git_names(repo)
    assert err is None
    assert [n for n in names if n["kind"] == "worktree"] == [
        {"kind": "worktree", "name": os.path.realpath(w1), "branch": "6-y"},
        {"kind": "worktree", "name": os.path.realpath(w2), "branch": ""}]
    branches = [n["name"] for n in names if n["kind"] == "branch"]
    assert sorted(branches) == ["5-x", "6-y", "7-z", "main"]


def test_git_names_outside_a_repo(tmp_path, monkeypatch):
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    names, err = backlog_in_progress.git_names(tmp_path)
    assert names == []
    assert "git worktree list" in err


def fake_acli(monkeypatch, reply, calls):
    def acli(args):
        calls.append(args)
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(backlog_base, "_acli", acli)


def test_jira_in_progress_one_search(monkeypatch):
    calls = []
    fake_acli(monkeypatch, [{"key": "PIX-2", "fields": {"status": {"name": "In Review"}}}, {"key": "PIX-9"}], calls)
    assert backlog_in_progress.jira_in_progress(["PIX-2", "PIX-3"]) == ({"PIX-2": "In Review"}, None)
    assert calls == [["jira", "workitem", "search", "--jql", 'key in (PIX-2, PIX-3) AND statusCategory = "In Progress"',
                      "--fields", "key,status", "--paginate", "--json"]]
    calls.clear()
    fake_acli(monkeypatch, [{"key": "PIX-2"}], calls)
    assert backlog_in_progress.jira_in_progress(["PIX-2"]) == ({"PIX-2": "In Progress"}, None)
    calls.clear()
    assert backlog_in_progress.jira_in_progress([]) == ({}, None)
    assert calls == []


def test_jira_in_progress_failure(monkeypatch):
    fake_acli(monkeypatch, RuntimeError(ACLI_ERR), [])
    assert backlog_in_progress.jira_in_progress(["PIX-2"]) == ({}, ACLI_ERR)
    fake_acli(monkeypatch, {"a": 1}, [])
    assert backlog_in_progress.jira_in_progress(["PIX-2"]) == ({}, "acli search gave no issue list")


def test_label_cuts_and_cleans():
    evil = "a" * 50 + "\x1b[31m\n" + "b" * 150
    out = backlog_in_progress.label([br_in_progress(evil)])
    assert out.startswith("branch ") and len(out) <= 87
    assert not any(ord(c) < 32 or ord(c) == 127 for c in out)
    hits = [{"kind": "status", "name": "In Progress"}, {"kind": "worktree", "name": "/r/wt/pix-2-login", "branch": "pix-2-login"},
            br_in_progress("origin-only/PIX-2")]
    assert backlog_in_progress.label(hits) == "Jira status In Progress; worktree pix-2-login (+1 more)"


def test_hits_gate_off_reads_nothing(monkeypatch):
    monkeypatch.setenv("SUPERLITE_IN_PROGRESS_LIVE", "0")
    monkeypatch.setattr(backlog_in_progress, "git_names", lambda root: (_ for _ in ()).throw(AssertionError("git read")))
    monkeypatch.setattr(backlog_in_progress, "jira_in_progress", lambda keys: (_ for _ in ()).throw(AssertionError("acli read")))
    assert backlog_in_progress.hits([{"number": "PIX-2"}], True, Path(".")) == ({}, [])


def test_hits_lines_on_failures(monkeypatch):
    monkeypatch.delenv("SUPERLITE_IN_PROGRESS_LIVE", raising=False)
    fake_acli(monkeypatch, RuntimeError(ACLI_ERR), [])
    monkeypatch.setattr(backlog_in_progress, "git_names", lambda root: ([], "git worktree list failed: boom"))
    assert backlog_in_progress.hits([{"number": "PIX-2"}], True, Path(".")) == ({}, [
        "in progress: Jira status not read (acli jira workitem search failed: x); worktrees and branches still checked",
        "in progress: worktrees and branches not read (git worktree list failed: boom)"])


def test_hits_example(monkeypatch):
    monkeypatch.delenv("SUPERLITE_IN_PROGRESS_LIVE", raising=False)
    monkeypatch.setattr(backlog_in_progress, "git_names", lambda root: ([br_in_progress("feature/PIX-3-x")], None))
    monkeypatch.setattr(backlog_in_progress, "jira_in_progress", lambda keys: ({"PIX-2": "In Review"}, None))
    got = backlog_in_progress.hits([{"number": "PIX-2"}, {"number": "PIX-3"}], True, Path("."))
    assert got == ({"PIX-2": [{"kind": "status", "name": "In Review"}], "PIX-3": [br_in_progress("feature/PIX-3-x")]}, [])


# --- backlog_lead_archive_1452 --------------------------------------------------------------------------------------
# A backlog batch lead's run reaches the main checkout before its worktree goes (#1452).

RUN_FILES = ("progress.md", "stable.json", "metrics.jsonl")


@pytest.fixture
def private_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))


def records(sd):
    sd.mkdir(exist_ok=True)
    (sd / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": datetime.now().isoformat(timespec="seconds")}))


def lead_run(tmp_path, bid="B9"):
    (tmp_path / "r").mkdir()
    main, wt, sd, _ = make_run(tmp_path / "r", brief=f"# Lead brief: {bid} (topic)\n")
    records(sd)
    return types.SimpleNamespace(main=main, wt=wt, sd=sd, runs=main / ".superlite" / "runs")


@pytest.fixture
def run_lead_archive(tmp_path):
    return lead_run(tmp_path)


def archived(r, bid):
    folders = list(r.runs.iterdir())
    assert len(folders) == 1 and json.loads((folders[0] / "run.json").read_text())["batch"] == bid


@pytest.mark.usefixtures("private_home")
def test_archive_moves_batch_lead_records_to_main_runs(run_lead_archive):
    line = fleet_lead.archive_batch_lead_run(run_lead_archive.wt, "B9", run_lead_archive.main)
    assert line.startswith("B9 lead run archived: orchestrator: run ended;")
    archived(run_lead_archive, "B9")
    assert not any((run_lead_archive.sd / f).exists() for f in RUN_FILES)
    assert (run_lead_archive.sd / "briefs" / "lead.md").is_file()


@pytest.mark.usefixtures("private_home")
def test_archive_skips_another_batch(tmp_path):
    r = lead_run(tmp_path, "B8")
    assert fleet_lead.archive_batch_lead_run(r.wt, "B9", r.main) is None
    assert (r.sd / "progress.md").is_file()


@pytest.mark.usefixtures("private_home")
def test_archive_skips_main_checkout(run_lead_archive):
    assert fleet_lead.archive_batch_lead_run(run_lead_archive.wt, "B9", run_lead_archive.wt) is None
    assert all((run_lead_archive.sd / f).exists() for f in RUN_FILES) and not run_lead_archive.runs.exists()


@pytest.mark.usefixtures("private_home")
def test_archive_nothing_to_end_is_none(tmp_path):
    wt = tmp_path / "wt"
    (wt / ".superlite" / "briefs").mkdir(parents=True)
    (wt / ".superlite" / "briefs" / "lead.md").write_text("# Lead brief: B9 (topic)\n")
    assert fleet_lead.archive_batch_lead_run(wt, "B9") is None
    assert not (wt / ".superlite" / "runs").exists()


@pytest.mark.usefixtures("private_home")
def test_archive_error_is_a_line(run_lead_archive, monkeypatch):
    def boom(*a, **k):
        raise OSError("boom")
    monkeypatch.setattr(orchestrator, "end", boom)
    assert fleet_lead.archive_batch_lead_run(run_lead_archive.wt, "B9", run_lead_archive.main) == "B9 lead run not archived: boom"


def merge_setup(sh, capsys, tmp_path, bid, rc, out):
    r = lead_run(tmp_path, bid)
    backlog_state.update(backlog_state.path(sh.root), lambda d: backlog_state.batch(d, "B1").update({"worktree": str(r.wt)}))
    locked(sh, capsys)
    body = tmp_path / "b.md"
    body.write_text("Batch B1.\n")
    r.at_ship = []

    def fake(cmd, cwd, timeout=None):
        if cmd[:2] == ["maxapp", "ship"]:
            r.at_ship.append((r.sd / "progress.md").exists())
            return rc, out
        return 0, ""
    return r, fake, ("B1", "merge", "--title", "t", "--body-file", str(body))


@pytest.mark.usefixtures("private_home")
def test_merge_archives_before_maxapp_ship(sh, capsys, tmp_path, monkeypatch):
    r, fake, argv = merge_setup(sh, capsys, tmp_path, "B1", 0, "merged #12 as abc\n")
    monkeypatch.setattr(sys.modules["superlite.backlog.ship"], "_run", fake)
    code, text = ship(capsys, *argv)
    assert code == 0 and r.at_ship == [False]
    assert "B1 lead run archived: " in text
    archived(r, "B1")


RED = "lock held: fix with fixers (reopen the run first: sl orchestrator set ai --plan .superlite), commit, run merge again"


@pytest.mark.usefixtures("private_home")
@pytest.mark.parametrize("bid, tail", [("B1", RED), ("B8", "lock held: fix with fixers, commit, run merge again")])
def test_merge_red_after_archive_says_reopen(sh, capsys, tmp_path, monkeypatch, bid, tail):
    _, fake, argv = merge_setup(sh, capsys, tmp_path, bid, 3, "check failed\n")
    monkeypatch.setattr(sys.modules["superlite.backlog.ship"], "_run", fake)
    code, text = ship(capsys, *argv)
    assert code == 6 and text.rstrip().endswith("; " + tail)


def removal_setup(tmp_path, monkeypatch):
    r = lead_run(tmp_path, "B1")
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=lambda sd, ids: None))
    r.b = batch("B1", ["a.py"], "running", lead="W1", worktree=str(r.wt), branch="feat")
    backlog_state.update(backlog_state.path(r.main), lambda d: d.update({"repo": "o/r", "batches": [r.b]}))
    r.at_removal = []

    def remove(root, wt, branch, bid, head=None):
        r.at_removal.append((r.sd / "progress.md").exists())
        return [f"{bid} worktree {wt} removed"]
    monkeypatch.setattr(backlog_shipped, "remove_worktree", remove)
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd, timeout=None: (0, ""))
    return r


@pytest.mark.usefixtures("private_home")
def test_shipped_done_archives_before_cleanup(tmp_path, monkeypatch):
    r = removal_setup(tmp_path, monkeypatch)
    out = backlog_run._shipped(backlog_state.path(r.main), r.main / ".superlite", r.main, r.b, str(r.wt), push=False)
    assert r.at_removal == [False]
    assert any(x.startswith("B1 lead run archived: ") for x in out)
    archived(r, "B1")


@pytest.mark.usefixtures("private_home")
def test_drop_worktree_archives_before_removal(tmp_path, monkeypatch):
    r = removal_setup(tmp_path, monkeypatch)
    out = backlog_run.drop_worktree(r.main, r.b)
    assert r.at_removal == [False]
    assert out[0].startswith("B1 lead run archived: ")
    archived(r, "B1")


@pytest.mark.usefixtures("private_home")
def test_ci_rule_names_merge_archive():
    text = backlog_brief.CI_RULE.format(sl="/x/sl", bid="B9")
    for part in ("`/x/sl orchestrator end`) right before `maxapp ship`", ".superlite/runs/", "run no `orchestrator end` yourself",
                 "`/x/sl orchestrator set ai --plan .superlite` before you dispatch fixers"):
        assert part in text


@pytest.mark.usefixtures("private_home")
@pytest.mark.parametrize("doc", [SCRIPTS.parent / "backlog.md", SCRIPTS.parents[2] / "docs" / "fleet.md"])
def test_backlog_md_and_fleet_doc_name_merge_archive(doc):
    lines = doc.read_text(encoding="utf-8").splitlines()
    assert any("#1452" in x and "orchestrator end" in x for x in lines)


@pytest.mark.usefixtures("private_home")
@pytest.mark.parametrize("brief", [None, "brief B1\n", "# Lead brief: B8 (topic)\n"])
def test_archive_step_without_a_lead_brief_leaves_fleet_lead_alone(tmp_path, monkeypatch, brief):
    (tmp_path / "wt" / ".superlite" / "briefs").mkdir(parents=True)
    if brief:
        (tmp_path / "wt" / ".superlite" / "briefs" / "lead.md").write_text(brief)
    monkeypatch.setitem(sys.modules, "superlite.fleet.lead", types.SimpleNamespace())
    assert backlog_run._archive_lead(tmp_path, tmp_path / "wt", "B1") == []


# --- backlog_reprompt_plan_732 --------------------------------------------------------------------------------------
# backlog wait's status re-prompt to a planning lead names `DONE planned: <plan path>` (#732).

def texts(bk):
    return [c[1][3] for c in bk.calls if c[0] == "text"]


def test_reprompt_plan_names_done_planned():
    assert br.REPROMPT_PLAN == br.REPROMPT.replace("Status: DONE, ", "Status: DONE planned: <plan path>, DONE, ", 1)
    assert "end your turn only with Status: DONE planned: <plan path>, DONE, DONE_WITH_CONCERNS, NEEDS_CONTEXT or BLOCKED" in br.REPROMPT_PLAN
    assert br.REPROMPT.count("Status: DONE, ") == 1 and "planned" not in br.REPROMPT


@pytest.mark.parametrize("phase,want", [("plan", "REPROMPT_PLAN"), ("build", "REPROMPT"), ("single", "REPROMPT"), (None, "REPROMPT")])
def test_wait_reprompts_with_the_phase_text(bk, capsys, phase, want):
    running(bk, **({"phase": phase} if phase else {}))
    bk.stops["W1"] = {"t": 2000, "last": "PONG"}
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert texts(bk) == [getattr(br, want)]


def test_planning_lead_second_miss_still_parks(bk, capsys):
    running(bk, phase="plan", reprompted=True)
    bk.stops["W1"] = {"t": 2000, "last": "PONG"}
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: no status in stop text: PONG\n")
    assert texts(bk) == []


# --- backlog_run ----------------------------------------------------------------------------------------------------

def test_start_picks_disjoint_batches_up_to_the_cap(bk, capsys):
    put(bk, b("B1", ["a.py"]), b("B2", ["a.py"]), b("B3", ["c.py"]))
    w1, w3 = bk.root / ".claude" / "worktrees" / "superlite-b1-t", bk.root / ".claude" / "worktrees" / "superlite-b3-t"
    assert run(capsys, "start", "--cap", "2") == (0, f"B1 running lead=W1 worktree={w1}\nB3 running lead=W2 worktree={w3}\n")
    x = get(bk, "B1")
    assert (x["state"], x["agent"], x["branch"], x["since"]) == ("running", "sl-m-W1", "superlite/b1-t", 5000) and get(bk, "B2")["state"] == "planned"
    assert "B1" in (w1 / ".superlite" / "briefs" / "lead.md").read_text() and ("send", "W1", "lead.md", "B1") in bk.calls
    assert ("fleet", ["on", "--plan", str(bk.sd)]) in bk.calls


def test_bk_leaks_no_fake_into_a_module_first_imported_under_it(tmp_path, monkeypatch, capsys):
    # start imports main_cost -> batch_cost -> batch_grade -> run_archive, whose `import worktree` would keep the fake
    for k in ("main_cost", "batch_cost", "batch_grade", "run_archive"):
        monkeypatch.delitem(sys.modules, k, raising=False)
    with pytest.MonkeyPatch.context() as mp, contextlib.contextmanager(_bk)(tmp_path, mp) as ns:
        put(ns, b("B1", ["a.py"]))
        assert run(capsys, "start", "B1", "--cap", "1")[0] == 0
    from superlite.gitops import run_archive
    assert not isinstance(getattr(run_archive, "worktree", None), types.SimpleNamespace)  # run_archive reaches git through superlite.core.git since W2.0
    assert run_archive.archive_dir(ns.sd).parts[-2:] == (".superlite", "runs")


def test_start_refusals(bk, capsys):
    put(bk, b("B1", ["a.py"]), approved=None)
    assert run(capsys, "start") == (2, "BLOCKED: no ship approval yet (sl backlog decide --print)\n")
    put(bk, b("B1", ["a.py"], "running"), b("B2", ["a.py"]), b("B3", ["c.py"], decisions=[Q]))
    assert run(capsys, "start", "B2", "--cap", "2") == (2, "BLOCKED: B2 shares files with running B1\n")
    assert run(capsys, "start", "B3", "--cap", "2") == (2, "BLOCKED: B3 has open decisions (sl backlog decide --print)\n")
    bk.down = True
    assert run(capsys, "start")[0] == 3 and not any(c[0] == "spawn" for c in bk.calls)


def test_start_resumes_a_parked_batch_and_survives_a_blocked_spawn(bk, capsys, monkeypatch):
    put(bk, b("B1", ["a.py"], "parked", reason="tui red", worktree=str(bk.root / ".claude" / "worktrees" / "superlite-b1-t")), b("B2", ["b.py"]))
    assert run(capsys, "start", "B1")[0] == 0 and get(bk, "B1")["state"] == "running"
    brief = (bk.root / ".claude" / "worktrees" / "superlite-b1-t" / ".superlite" / "briefs" / "lead.md").read_text()
    assert "resume=True" in brief or "Resume: this batch was parked (tui red)" in brief
    def boom(*a, **k):
        print("BLOCKED: no account with headroom"); raise SystemExit(3)
    monkeypatch.setattr(sys.modules["superlite.fleet.lead"], "spawn_lead", boom)
    assert run(capsys, "start", "B2")[0] == 2 and get(bk, "B2")["state"] == "planned"


def test_wait_needs_decision_or_invalid_question(bk, capsys):
    wt = running(bk); q = wt / ".superlite" / "question.json"; q.write_text(json.dumps(Q)); bk.stops["W1"] = {"t": 2000, "last": "Status: NEEDS_DECISION"}
    assert run(capsys, "wait", "--timeout", "0") == (0, f"B1 needs_decision question={q}\n")
    assert get(bk, "B1")["state"] == "needs_decision" and not any(c[0] == "stop" for c in bk.calls)
    running(bk, question_reprompted=True); q.write_text('{"questions": []}')
    assert run(capsys, "wait", "--timeout", "0")[1] == "B1 parked: invalid question.json: questions: 1 to 4 entries\n"


def test_wait_ships_stops_the_lead_and_cleans_up(bk, capsys):
    running(bk, merged=True, pr=201, version="1.5.8"); bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    assert run(capsys, "wait", "--timeout", "0")[1] == f"B1 shipped PR #201 1.5.8 summary={bk.sd / 'backlog' / 'B1.md'}\n"
    assert ("stop", ["W1"]) in bk.calls and ("run", ["maxapp", "ship", "-C"], "main") in bk.calls and get(bk, "B1")["state"] == "shipped"


def test_wait_parks_a_blocked_or_gone_lead_and_releases_the_lock(bk, capsys):
    running(bk); bk.stops["W1"] = {"t": 2000, "last": "Status: BLOCKED - tui red"}
    assert run(capsys, "wait", "--timeout", "0")[1] == "B1 parked: Status: BLOCKED - tui red\n"
    assert ("release", "B1") in bk.calls and ("stop", ["W1"]) in bk.calls and get(bk, "B1")["reason"] == "Status: BLOCKED - tui red"
    running(bk); bk.stops.clear(); bk.states.clear()
    assert run(capsys, "wait", "--timeout", "0")[1] == "B1 parked: lead pane gone\n"


def test_wait_ignores_old_stops_and_herdr_outages(bk, capsys):
    running(bk); bk.stops["W1"] = {"t": 500, "last": "Status: DONE"}; bk.states["sl-m-W1"] = "working"
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    bk.down = True; bk.states.clear()
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n") and get(bk, "B1")["state"] == "running"
    put(bk, b("B1", ["a.py"]))
    assert run(capsys, "wait", "--timeout", "0") == (0, "no running batch\n")


def test_answer_sends_the_file_and_resumes_the_lead(bk, capsys, tmp_path):
    wt = running(bk); waiting = lambda: backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, "B1").update({"state": "needs_decision"}))
    waiting(); (wt / ".superlite" / "question.json").write_text(json.dumps(Q))
    f = tmp_path / "a.json"; f.write_text(json.dumps({"answers": {"Keep the v1 API?": "Drop"}, "by": "user"})); ans = wt / ".superlite" / "answer-1.json"
    assert run(capsys, "answer", "B1", "--file", str(f)) == (0, "B1 answered: answer-1.json sent to W1\n")
    assert json.loads(ans.read_text()) == {"answers": {"Keep the v1 API?": "Drop"}, "by": {"Keep the v1 API?": "user"}} and (wt / ".superlite" / "question-1.json").exists()
    text = next(c[1] for c in bk.calls if c[0] == "text")
    assert text[:3] == ["send", "W1", "--text"] and str(ans) in text[3] and text[4:] == ["--plan", str(bk.sd)]
    x = get(bk, "B1")
    assert (x["state"], x["since"], x["questions"], x["answers"]) == ("running", 5000, 1, {"Keep the v1 API?": "Drop"})
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 2
    waiting(); f.write_text(json.dumps({"answers": {"K?": "x\x1b[2J"}, "by": "user"}))
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 2


def test_start_passes_summary_paths_not_contents(bk, capsys, monkeypatch):
    seen = []
    monkeypatch.setitem(sys.modules, "superlite.backlog.brief", types.SimpleNamespace(lead_brief=lambda batch, ctx: seen.append(ctx["summaries"]) or "brief", pick_summaries=lambda batch, shipped: ([x["path"] for x in shipped], 0)))
    f = bk.sd / "backlog" / "B1.md"; f.parent.mkdir(parents=True); f.write_text("# ruling text\nbody")
    put(bk, b("B1", ["a.py"], "shipped"), b("B2", ["c.py"]))
    assert run(capsys, "start")[0] == 0 and seen == [[str(f)]]


def test_wait_parks_on_a_deeply_nested_question_json(bk, capsys):
    wt = running(bk, question_reprompted=True); bk.stops["W1"] = {"t": 2000, "last": "Status: NEEDS_DECISION"}
    (wt / ".superlite" / "question.json").write_text("[" * 200000 + "]" * 200000)
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert rc == 0 and out.startswith("B1 parked: invalid question.json") and get(bk, "B1")["state"] == "parked"


def test_wait_reports_a_batch_its_lead_parked_once_and_stops_the_lead(bk, capsys):
    running(bk); backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, "B1").update({"state": "parked", "reason": "release --park: tui red"}))
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: release --park: tui red\n")
    assert ("stop", ["W1"]) in bk.calls and ("release", "B1") in bk.calls
    bk.states.clear()
    assert run(capsys, "wait", "--timeout", "0") == (0, "no running batch\nB1 is parked: release --park: tui red; sl backlog start B1 resumes it\n")


def test_start_never_spawns_a_second_lead_while_the_first_pane_lives(bk, capsys):
    running(bk); backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, "B1").update({"state": "parked", "reason": "x"}))
    rc, out = run(capsys, "start", "B1")
    assert rc == 2 and "still running" in out and not any(c[0] == "spawn" for c in bk.calls)
    bk.states.clear()
    assert run(capsys, "start", "B1")[0] == 0 and any(c[0] == "spawn" for c in bk.calls)


def test_a_batch_main_parked_starts_only_by_name_and_fresh(bk, capsys):
    put(bk, b("B1", ["a.py"], "parked", reason="hold", parked_by="main"))
    assert run(capsys, "start", "--cap", "2") == (0, "no startable batch\n")
    assert run(capsys, "start", "B1")[0] == 0 and get(bk, "B1")["state"] == "running"
    brief = (bk.root / ".claude" / "worktrees" / "superlite-b1-t" / ".superlite" / "briefs" / "lead.md").read_text()
    assert ("resume=False" in brief) if brief.startswith("brief ") else ("Resume" not in brief)


def test_wait_names_issues_the_merge_left_open(bk, capsys):
    running(bk, merged=True, pr=201, version="1.5.8", open_issues=[1, 9]); bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    assert run(capsys, "wait", "--timeout", "0")[1] == f"B1 shipped PR #201 1.5.8 summary={bk.sd / 'backlog' / 'B1.md'}\nB1 OPEN #1 #9\n"


def test_start_after_a_crash_briefs_the_worktree_state_and_the_answers(bk, capsys, monkeypatch):
    wt = parked(bk, questions=1, answers={"Keep the v1 API?": "Drop"}); (wt / ".superlite" / "answer-1.json").write_text("{}")
    calls = []
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd: calls.append((cmd[0], Path(cwd))) or git(GIT)(cmd, cwd))
    assert run(capsys, "start", "B1")[0] == 0
    text = brief_of(wt)
    assert ("Previous lead W7: parked (lead pane gone); its work stays in this worktree. Read it before you plan; "
            "keep, finish or drop each part on purpose:\n") in text
    assert "- Commits on superlite/b1-t not on origin/main: 2: abc1234 T1 ship guard; def5678 T0 stubs\n" in text
    assert "- Uncommitted files: 2: M skills/x.py, ?? tests/y.py\n" in text
    assert "- Answers given mid-run: answer-1.json in .superlite/ (also under Max's decisions or main's rulings above; each file's by names who answered; never ask them again)\n" in text
    assert calls and all(cwd == wt for c, cwd in calls if c == "git")


def test_start_after_a_crash_caps_the_lists_and_names_git_failures(bk, capsys, monkeypatch):
    wt = parked(bk)
    log = "\n".join(f"c{i:06d} subject {i}" for i in range(7)); st = "\n".join(f"?? f{i}.py" for i in range(12))
    monkeypatch.setattr(backlog_shipped, "_run", git({"git symbolic-ref": (128, "fatal: no ref"), "git log": (0, log), "git status": (0, st)}))
    assert run(capsys, "start", "B1")[0] == 0
    text = brief_of(wt)
    assert ("- Commits on superlite/b1-t not on origin/main: 7: c000000 subject 0; c000001 subject 1; c000002 subject 2; "
            "c000003 subject 3; c000004 subject 4 (+2 more)\n") in text
    assert "- Uncommitted files: 12: " + ", ".join(f"?? f{i}.py" for i in range(10)) + " (+2 more)\n" in text
    assert "Answers Max gave" not in text
    parked(bk); monkeypatch.setattr(backlog_shipped, "_run", git({"git log": (128, "fatal: bad revision"), "git status": (0, "")}))
    assert run(capsys, "start", "B1")[0] == 0
    text = brief_of(wt)
    assert "- Commits on superlite/b1-t not on origin/main: unknown (git log failed)\n" in text and "- Uncommitted files: 0\n" in text


def test_start_after_a_crash_strips_control_characters(bk, capsys, monkeypatch):
    wt = parked(bk)
    monkeypatch.setattr(backlog_shipped, "_run", git({"git log": (0, "abc1234 evil\x1b[2J subject"), "git status": (0, "?? a\x07.py")}))
    assert run(capsys, "start", "B1")[0] == 0
    text = brief_of(wt)
    assert "\x1b" not in text and "\x07" not in text and "abc1234 evil?[2J subject" in text and "?? a?.py" in text


def test_a_fresh_start_gets_no_worktree_state(bk, capsys, monkeypatch):
    put(bk, b("B1", ["a.py"])); monkeypatch.setattr(backlog_shipped, "_run", git(GIT))
    assert run(capsys, "start", "B1")[0] == 0
    assert "Previous lead" not in brief_of(bk.root / ".claude" / "worktrees" / "superlite-b1-t")


def test_wait_flags_vanished_worker_panes_of_a_live_lead_once(bk, capsys, monkeypatch):
    wt = running(bk); bk.states.update({"sl-m-W1": "working", "sl-l-w3": "working"})
    fleet_of(bk, wt, W2={"name": "sl-l-w2", "state": "busy", "task": "T2", "sent": 1}, W3={"name": "sl-l-w3", "state": "busy"},
             W4={"name": "sl-l-w4", "state": "stopped"}, W5={"name": "sl-l-w5", "state": "busy", "role": "layer"},
             W6={"name": "sl-l-w6", "state": "starting"}, W7={"name": "sl-l-w7", "state": "blocked", "task": "T7", "sent": 1})
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert get(bk, "B1")["gone_seen"] == {"W2": 5000, "W7": 5000} and not any(c[0] == "text" for c in bk.calls)
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: 5000 + backlog_run.GONE_MS)
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 worker panes gone: W2 W7; lead W1 told\n")
    text = next(c[1] for c in bk.calls if c[0] == "text")
    assert text[:3] == ["send", "W1", "--text"] and "fleet stop W2 W7 --plan .superlite" in text[3] and text[4:] == ["--plan", str(bk.sd)]
    x = get(bk, "B1")
    assert (x["gone_workers"], x["gone_seen"], x["state"]) == (["W2", "W7"], {}, "running")
    bk.calls.clear()
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n") and not any(c[0] == "text" for c in bk.calls)


def test_wait_forgets_a_worker_pane_that_comes_back_and_skips_herdr_outages(bk, capsys, monkeypatch):
    wt = running(bk); bk.states["sl-m-W1"] = "working"
    fleet_of(bk, wt, W2={"name": "sl-l-w2", "state": "busy", "task": "T2"})
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n") and get(bk, "B1")["gone_seen"] == {"W2": 5000}
    bk.states["sl-l-w2"] = "working"; monkeypatch.setattr(backlog_run, "_now_ms", lambda: 5000 + backlog_run.GONE_MS)
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n") and get(bk, "B1")["gone_seen"] == {}
    del bk.states["sl-l-w2"]; bk.down = True
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n") and get(bk, "B1")["gone_seen"] == {}


def test_wait_names_a_lead_it_could_not_tell(bk, capsys, monkeypatch):
    wt = running(bk, gone_seen={"W2": 0}); bk.states["sl-m-W1"] = "working"
    fleet_of(bk, wt, W2={"name": "sl-l-w2", "state": "busy", "task": "T2"})
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: backlog_run.GONE_MS); monkeypatch.setattr(sys.modules["superlite.fleet.io"], "main", lambda argv: 1)
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 worker panes gone: W2; lead W1 not told (send failed)\n")
    assert get(bk, "B1")["gone_workers"] == ["W2"]


def test_start_clears_the_gone_worker_marks(bk, capsys):
    parked(bk, gone_seen={"W2": 1}, gone_workers=["W3"])
    assert run(capsys, "start", "B1")[0] == 0
    x = get(bk, "B1"); assert (x["gone_seen"], x["gone_workers"]) == ({}, [])


def test_start_after_a_crash_cleans_the_park_reason_in_the_header(bk, capsys, monkeypatch):
    wt = parked(bk); put(bk, b("B1", ["a.py"], "parked", reason="lead\x1b[2J pane\ngone", lead="W7", agent="sl-m-W7", worktree=str(wt)))
    monkeypatch.setattr(backlog_shipped, "_run", git(GIT))
    assert run(capsys, "start", "B1")[0] == 0
    text = brief_of(wt)
    assert "\x1b" not in text and "Previous lead W7: parked (lead?[2J pane gone);" in text


def test_wait_open_line_jira_key(bk, capsys):
    running(bk, merged=True, pr=201, version="1.5.8", open_issues=["PIX-9"]); bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    assert run(capsys, "wait", "--timeout", "0")[1].endswith("B1 OPEN PIX-9\n")


def test_wait_bg_lead_stop_not_reprompted(bk, capsys):
    running(bk); bk.stops["W1"] = {"t": 2000, "last": "Status: DONE", "bg": True}; bk.states["sl-m-W1"] = "working"
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert get(bk, "B1")["state"] == "running" and not get(bk, "B1").get("reprompted") and not any(c[0] in ("text", "stop") for c in bk.calls)


def test_wait_bg_lead_question_needs_decision(bk, capsys):
    wt = running(bk); q = wt / ".superlite" / "question.json"; q.write_text(json.dumps(Q)); bk.stops["W1"] = {"t": 2000, "last": "Waiting", "bg": True}
    assert run(capsys, "wait", "--timeout", "0") == (0, f"B1 needs_decision question={q}\n")


def test_wait_bg_lead_pane_gone_parks(bk, capsys):
    running(bk); bk.stops["W1"] = {"t": 2000, "last": "Waiting", "bg": True}; bk.states.clear()
    assert run(capsys, "wait", "--timeout", "0")[1] == "B1 parked: lead pane gone\n"


# --- backlog_run_581 ------------------------------------------------------------------------------------------------

TAIL = " [cut: sl backlog ship B1 notes prints the full text]"


@pytest.fixture
def real_brief(monkeypatch):
    monkeypatch.setitem(sys.modules, "superlite.backlog.brief", backlog_brief)


@pytest.mark.usefixtures("real_brief")
def test_status_reason_and_no_change_examples():
    assert backlog_run.status_reason("Outcome\nStatus: BLOCKED merge denied: main runs it\n```json\n{}\n```", "Outcome") == "Status: BLOCKED merge denied: main runs it"
    assert backlog_run.status_reason("", "Status: BLOCKED - tui red") == "Status: BLOCKED - tui red"
    assert backlog_run.status_reason("", "") == "lead stopped"
    assert backlog_run.no_change_reason("Status: **DONE** no-change: duplicate of #12") == "duplicate of #12"
    assert backlog_run.no_change_reason("Status: DONE") is None


@pytest.mark.usefixtures("real_brief")
def test_wait_ends_a_no_change_batch(bk, capsys):
    wt = running(bk, issues=[7]); (wt / ".superlite" / "notes.md").write_text("Ruling: dup\n")
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE no-change: duplicate of #3"}
    rc, out = run(capsys, "wait", "--timeout", "0")
    lines = out.splitlines()
    assert rc == 0 and lines[0] == f"B1 no-change: duplicate of #3 summary={bk.sd / 'backlog' / 'B1.md'}" and "B1 OPEN #7" in lines
    b = get(bk, "B1")
    assert (b["state"], b["no_change"], b["open_issues"]) == ("shipped", "duplicate of #3", [7])
    assert (bk.sd / "backlog" / "B1.md").read_text().startswith("B1 no-change: #7\n")
    assert (bk.sd / "backlog" / "B1.notes.md").read_text() == "Ruling: dup\n"


@pytest.mark.usefixtures("real_brief")
def test_wait_parks_with_the_full_status_line(bk, capsys):
    running(bk); reason = "Status: BLOCKED " + "word " * 180
    bk.stops["W1"] = {"t": 2000, "last": reason[:160]}
    backlog_run.sys.modules["superlite.fleet.io"].report_text = lambda tr: "Outcome: BLOCKED\n" + reason + "\n```json\n{}\n```"
    bk.stops["W1"]["transcript"] = "/t.jsonl"
    out = run(capsys, "wait", "--timeout", "0")[1]
    assert get(bk, "B1")["reason"] == reason.strip()
    assert out.startswith("B1 parked: Status: BLOCKED word") and out.rstrip("\n").endswith(TAIL) and len(out) < 270


@pytest.mark.usefixtures("real_brief")
def test_shipped_line_counts_unverified_and_design(bk, capsys):
    running(bk, merged=True, pr=201, version="1.5.8", unverified=["app check (#5)"], kind="design")
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    lines = run(capsys, "wait", "--timeout", "0")[1].splitlines()
    assert lines[0] == f"B1 shipped PR #201 1.5.8 summary={bk.sd / 'backlog' / 'B1.md'} unverified=1 design: awaits plan approval"
    assert "B1 UNVERIFIED: app check (#5)" in lines


@pytest.mark.usefixtures("real_brief")
def test_status_shows_a_long_reason_below_the_table(bk):
    reason = "Status: BLOCKED merge denied. " + "detail " * 80
    backlog_state.update(backlog_state.path(bk.root), lambda d: d.update({"batches": [{"id": "B1", "issues": [1], "files": [], "state": "parked", "reason": reason},
                                                               {"id": "B2", "issues": [2], "files": [], "state": "shipped", "version": "1.0", "no_change": "dup of #1"}]}))
    lines = backlog_state.status_lines(backlog_state.load(backlog_state.path(bk.root)))
    row = next(x for x in lines if x.startswith("B1 |"))
    assert len(row.split(" | ")[-1]) <= 40
    assert any(x.startswith("reason B1: Status: BLOCKED merge denied.") and x.endswith(TAIL) for x in lines)
    assert next(x for x in lines if x.startswith("B2 |")).endswith("| no-change")


@pytest.mark.usefixtures("real_brief")
def test_status_reason_bare_status_falls_back_to_last():
    assert backlog_run.status_reason("Outcome: merge denied\nStatus: BLOCKED", "B1 stop last") == "B1 stop last"
    assert backlog_run.status_reason("Status: **BLOCKED** -", "the last") == "the last"
    assert backlog_run.status_reason("Status: BLOCKED - tui red", "the last") == "Status: BLOCKED - tui red"


@pytest.mark.usefixtures("real_brief")
def test_no_change_batch_with_an_unmerged_branch_owes_cleanup(bk, capsys, monkeypatch):
    wt = running(bk, issues=[7], branch="superlite/b1-t")
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE no-change: dup of #3"}
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd: (1, "not fully merged") if cmd[:3] == ["git", "branch", "-d"] else (0, ""))
    run(capsys, "wait", "--timeout", "0")
    b = get(bk, "B1")
    assert b["state"] == "shipped" and "kept (not merged)" in b["cleanup_owed"]
    assert any("cleanup owed" in x for x in backlog_state.status_lines(backlog_state.load(backlog_state.path(bk.root))))


@pytest.mark.usefixtures("real_brief")
def test_lagging_transcript_does_not_park_a_no_change_lead(bk, capsys, monkeypatch):
    running(bk, issues=[7])
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: 50000)
    backlog_run.sys.modules["superlite.fleet.io"].report_text = lambda tr: ""
    backlog_run.sys.modules["superlite.fleet.io"].READ_MS = 10000
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE no-change: dup of #3", "transcript": "/t.jsonl"}
    run(capsys, "wait", "--timeout", "0")
    b = get(bk, "B1")
    assert (b["state"], b["no_change"]) == ("shipped", "dup of #3")


@pytest.mark.usefixtures("real_brief")
def test_quoted_no_change_line_before_a_final_blocked_parks(bk, capsys):
    running(bk, issues=[7])
    bk.stops["W1"] = {"t": 2000, "last": "x", "transcript": "/t.jsonl"}
    backlog_run.sys.modules["superlite.fleet.io"].report_text = lambda tr: "I quoted: Status: DONE no-change: dup\nStatus: BLOCKED merge denied\n"
    run(capsys, "wait", "--timeout", "0")
    b = get(bk, "B1")
    assert b["state"] == "parked" and not b.get("no_change")


@pytest.mark.usefixtures("real_brief")
def test_status_lines_strip_control_characters_from_a_park_reason(bk):
    reason = "Status: BLOCKED \x1b[2Jevil\x07 " + "detail " * 20
    backlog_state.update(backlog_state.path(bk.root), lambda d: d.update({"batches": [{"id": "B1", "issues": [1], "files": [], "state": "parked", "reason": reason}]}))
    lines = backlog_state.status_lines(backlog_state.load(backlog_state.path(bk.root)))
    assert not any(ch in x for x in lines for ch in "\x1b\x07")
    short = "\x1b[2Jab"
    backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, "B1").update({"reason": short}))
    assert not any("\x1b" in x for x in backlog_state.status_lines(backlog_state.load(backlog_state.path(bk.root))))


# --- backlog_run_answer_586 -----------------------------------------------------------------------------------------
# backlog_run answer takes the one answer rule; _shipped runs without lead or worktree (#586).

KEY = "Keep the v1 API?"


def waiting(bk, answers, by="user"):
    wt = running(bk)
    backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, "B1").update({"state": "needs_decision"}))
    (wt / ".superlite" / "question.json").write_text(json.dumps(Q))
    f = bk.root / "a.json"
    f.write_text(json.dumps({"answers": answers, **({"by": by} if by else {})}))
    return wt, f


def test_answer_label_plus_note_reaches_lead(bk, capsys):
    wt, f = waiting(bk, {KEY: {"label": "Keep", "note": "additive only, old runs unchanged"}})
    want = "Keep; note: additive only, old runs unchanged"
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 0
    assert json.loads((wt / ".superlite" / "answer-1.json").read_text())["answers"] == {KEY: want}
    assert get(bk, "B1")["answers"] == {KEY: want}


def test_answer_long_free_text(bk, capsys):
    wt, f = waiting(bk, {KEY: "z" * 1200})
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 0
    assert get(bk, "B1")["answers"] == {KEY: "z" * 1200}


def test_answer_bad_label_names_the_rule(bk, capsys):
    wt, f = waiting(bk, {KEY: {"label": "Later"}})
    assert run(capsys, "answer", "B1", "--file", str(f)) == (
        2, f'BLOCKED: bad answer for {KEY}: label "Later" is not one of: Keep, Drop\n')
    assert not (wt / ".superlite" / "answer-1.json").exists()
    assert get(bk, "B1")["state"] == "needs_decision"


def test_answer_control_characters(bk, capsys):
    wt, f = waiting(bk, {"K?": "x\x1b[2J"})
    rc, out = run(capsys, "answer", "B1", "--file", str(f))
    assert rc == 2 and out.startswith("BLOCKED: bad answer for K?: an answer is an option label")
    assert "\x1b" not in out


def test_wait_ships_without_worktree_field(bk, capsys):
    put(bk, b_run_answer("B1", ["a.py"], "running", pr=7))
    out = backlog_run._shipped(backlog_state.path(bk.root), bk.sd, bk.root, get(bk, "B1"), None)
    assert out[0].startswith("B1 shipped PR #7")
    assert not [c for c in bk.calls if c[0] == "stop"]
    assert not [c for c in bk.calls if c[0] == "run"]


def test_answer_refuses_missing_by(bk, capsys):
    wt, f = waiting(bk, {KEY: "Drop"}, by=None)
    assert run(capsys, "answer", "B1", "--file", str(f)) == (2, "BLOCKED: " + backlog_checks.BY_MISSING + "\n")
    assert not (wt / ".superlite" / "answer-1.json").exists()
    assert get(bk, "B1")["state"] == "needs_decision"


# --- backlog_run_b90 ------------------------------------------------------------------------------------------------

TELL = "superlite: main says (sl backlog tell): "


@pytest.fixture
def _env(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)


def texts_run(bk):
    return [c[1] for c in bk.calls if c[0] == "text"]


@pytest.mark.usefixtures("_env")
def test_shipped_line_carries_followups(bk, capsys):
    running(bk, merged=True, pr=201, version="1.5.8", followups=["file docs", "fix x"], undone=["run migration"])
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    s = bk.sd / "backlog" / "B1.md"
    assert run(capsys, "wait", "--timeout", "0") == (0, f"B1 shipped PR #201 1.5.8 summary={s} followups=2 undone=1\n"
                                                       "B1 follow-up: file docs\nB1 follow-up: fix x\nB1 left undone: run migration\n")


@pytest.mark.usefixtures("_env")
def test_shipped_line_unchanged_without_followups(bk, capsys):
    running(bk, merged=True, pr=201, version="1.5.8")
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    assert run(capsys, "wait", "--timeout", "0")[1] == f"B1 shipped PR #201 1.5.8 summary={bk.sd / 'backlog' / 'B1.md'}\n"


@pytest.mark.usefixtures("_env")
def test_tell_sends_to_the_lead(bk, capsys):
    running(bk)
    before = dict(get(bk, "B1"))
    assert run(capsys, "tell", "B1", "--text", "rebase first") == (0, "B1 told lead W1\n")
    assert texts_run(bk) == [["send", "W1", "--text", TELL + "rebase first", "--plan", str(bk.sd)]]
    x = get(bk, "B1")
    assert (x["state"], x["since"]) == (before["state"], before["since"])


@pytest.mark.usefixtures("_env")
def test_tell_refusals(bk, capsys, monkeypatch):
    put(bk, b("B1", ["a.py"]))
    assert run(capsys, "tell", "B9", "--text", "x") == (2, "BLOCKED: unknown batch B9\n")
    assert run(capsys, "tell", "B1", "--text", "x") == (2, "BLOCKED: B1 is planned; only a running batch has a lead to tell\n")
    put(bk, b("B1", ["a.py"], "needs_decision", lead="W1"))
    assert run(capsys, "tell", "B1", "--text", "x") == (2, "BLOCKED: B1 waits for an answer: sl backlog answer B1 --file F\n")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    assert run(capsys, "tell", "B1", "--text", "x") == (2, "BLOCKED: sl backlog tell runs only in the main session\n")
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    assert texts_run(bk) == []
    running(bk)
    import sys
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "main", lambda argv: 1)
    assert run(capsys, "tell", "B1", "--text", "x") == (3, "BLOCKED: B1 lead W1 not told (fleet send failed)\n")


@pytest.mark.usefixtures("_env")
def test_tell_text_limits(bk, capsys):
    running(bk)
    assert run(capsys, "tell", "B1", "--text", "a" * 2000)[0] == 0
    assert run(capsys, "tell", "B1", "--text", "a\nb")[0] == 0
    n = len(texts_run(bk))
    bad = "BLOCKED: --text: 1 to 2000 characters, no control characters\n"
    for t in ("a" * 2001, "  ", "x\x1b[2J"):
        assert run(capsys, "tell", "B1", "--text", t) == (2, bad)
    assert len(texts_run(bk)) == n


def answer_file(tmp_path, **kw):
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"answers": {"Keep the v1 API?": "Drop"}, "by": "user", **kw}))
    return f


@pytest.mark.usefixtures("_env")
def test_answer_records_by(bk, capsys, tmp_path):
    wt = running(bk)
    waiting = lambda: bs.update(bs.path(bk.root), lambda d: bs.batch(d, "B1").update({"state": "needs_decision"}))
    waiting()
    (wt / ".superlite" / "question.json").write_text(json.dumps(Q))
    assert run(capsys, "answer", "B1", "--file", str(answer_file(tmp_path, by="main")))[0] == 0
    assert json.loads((wt / ".superlite" / "answer-1.json").read_text()) == {
        "answers": {"Keep the v1 API?": "Drop"}, "by": {"Keep the v1 API?": "main"}}
    assert get(bk, "B1")["answered_by"] == {"Keep the v1 API?": "main"}
    assert texts_run(bk)[-1][3].startswith("Main answered your question as AI orchestrator, not Max: read ")
    waiting()
    assert run(capsys, "answer", "B1", "--file", str(answer_file(tmp_path)))[0] == 0
    assert texts_run(bk)[-1][3].startswith("Max answered your question: read ")
    assert get(bk, "B1")["answered_by"] == {"Keep the v1 API?": "user"}
    waiting()
    assert run(capsys, "answer", "B1", "--file", str(answer_file(tmp_path, by="bot")))[0] == 2


# --- backlog_run_build_lead_699 -------------------------------------------------------------------------------------
# #699: with lead.build_model set the planning lead stops after a linted plan and wait starts a build lead on it.

BUILD = {"configs": {"default": {"lead": {"build_model": "sonnet", "build_effort": "high"}}}}


@pytest.fixture
def real(bk, monkeypatch, tmp_path):
    """The real brief writer and a private home; spawn_lead calls are recorded as (model, rc)."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setitem(sys.modules, "superlite.backlog.brief", backlog_brief)
    seen = []
    orig = sys.modules["superlite.fleet.lead"].spawn_lead

    def spawn(main_sd, wt, model="opus", env=None, rc=None):
        seen.append((model, rc))
        return orig(main_sd, wt, model, env, rc)
    monkeypatch.setattr(sys.modules["superlite.fleet.lead"], "spawn_lead", spawn)
    bk.home, bk.seen = home, seen
    return bk


def machine(bk, cfg=BUILD):
    (bk.home / "run-configs.json").write_text(json.dumps(cfg), encoding="utf-8")


def wt_of(bk):
    return bk.root / ".claude" / "worktrees" / "superlite-b1-t"


def brief(wt, name="lead.md"):
    return (wt / ".superlite" / "briefs" / name).read_text(encoding="utf-8")


def planning(bk, phase="plan", **kw):
    wt = wt_of(bk)
    (wt / ".superlite").mkdir(parents=True, exist_ok=True)
    put(bk, b("B1", ["a.py"], "running", lead="W1", agent="sl-m-W1", worktree=str(wt), since=1000, phase=phase,
              leads=[{"id": "W1", "phase": phase, "model": "opus"}], **kw))
    bk.states["sl-m-W1"] = "done"
    return wt


def test_planned_path():
    assert backlog_run.planned_path("Status: DONE planned: docs/plans/p.md") == "docs/plans/p.md"
    assert backlog_run.planned_path("Status: **DONE** planned: `docs/plans/p.md`") == "docs/plans/p.md"
    assert backlog_run.planned_path("Status: DONE") is None
    assert backlog_run.planned_path("**Status: DONE planned: p.md**") == "p.md"
    assert backlog_run.planned_path("Status: DONE planned: docs/plans/p.md.") == "docs/plans/p.md"


def test_plan_errors_real_lint(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    own = "**Owns:** pkg/a.py, tests/test_a.py"
    lines = ["# Lean plan", "**Goal:** fix it.", "**Tech stack:** Python", f"**Spec:** {tmp_path / 'plan.md'}",
             "**Wave0:** none", "**Worktree:** none", "**Coverage:** off", "",
             "```mermaid", "%% taskgraph", "flowchart LR", "  T1", "```", "",
             "### T1 fix a · Complexity 2 (O-1) · Est. context 20k",
             own, "**Components:** 1", "**LOC owned:** 30", "**Tests:** fast",
             "**Kind:** mechanical", "**Model:** haiku", "", "test_a: a(1) == 2.", ""]
    (tmp_path / "plan.md").write_text("\n".join(lines), encoding="utf-8")
    assert backlog_run.plan_errors(tmp_path, "plan.md") == []
    (tmp_path / "bad.md").write_text("\n".join(x for x in lines if x != own), encoding="utf-8")
    errs = backlog_run.plan_errors(tmp_path, "bad.md")
    assert errs and "T1" in " ".join(errs)
    assert backlog_run.plan_errors(tmp_path, "../x.md") == ["plan ../x.md not found in the worktree"]


def test_start_plan_phase(real, capsys):
    machine(real)
    put(real, b("B1", ["a.py"]))
    assert run(capsys, "start", "B1")[0] == 0
    assert real.seen[0][0] == "opus"
    assert "Status: DONE planned:" in brief(wt_of(real))
    x = get(real, "B1")
    assert x["phase"] == "plan" and x["leads"] == [{"id": "W1", "phase": "plan", "model": "opus"}]


def test_start_single_phase(real, capsys):
    put(real, b("B1", ["a.py"]))
    assert run(capsys, "start", "B1")[0] == 0
    assert "DONE planned" not in brief(wt_of(real))
    x = get(real, "B1")
    assert x["phase"] == "single" and x["leads"][0]["phase"] == "single"


def test_wait_planned_starts_build_lead(real, capsys, monkeypatch):
    wt = planning(real)
    real.n[0] = 1  # the planning lead was W1; the fake's next id is W2
    from superlite.core import run_config
    machine(real)
    rcfg = run_config.resolve(None, real.root)
    (wt / ".superlite" / "run-config.json").write_text(json.dumps(rcfg), encoding="utf-8")
    monkeypatch.setattr(backlog_run, "plan_errors", lambda w, p: [])
    real.stops["W1"] = {"t": 2000, "last": "Status: DONE planned: docs/plans/p.md"}
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert real.seen[0][0] == "sonnet" and real.seen[0][1]["lead"]["effort"] == "high"
    text = brief(wt, "lead-build.md")
    assert "You are the build lead" in text and "docs/plans/p.md" in text
    assert ("stop", ["W1"]) in real.calls
    x = get(real, "B1")
    assert x["lead"] == "W2" and x["phase"] == "build" and x["plan"] == "docs/plans/p.md" and len(x["leads"]) == 2
    assert "B1 building lead=W2 model=sonnet plan=docs/plans/p.md" in out


def test_wait_planned_red_returns_once(real, capsys, monkeypatch):
    wt = planning(real)
    monkeypatch.setattr(backlog_run, "plan_errors", lambda w, p: ["T1 owns no files"])
    real.stops["W1"] = {"t": 2000, "last": "Status: DONE planned: p.md"}
    run(capsys, "wait", "--timeout", "0")
    sent = [c for c in real.calls if c[0] == "text"]
    assert sent and "does not run: T1 owns no files" in " ".join(sent[0][1])
    x = get(real, "B1")
    assert x["state"] == "running" and x["plan_returned"] is True
    real.stops["W1"] = {"t": 6000, "last": "Status: DONE planned: p.md"}
    rc, out = run(capsys, "wait", "--timeout", "0")
    x = get(real, "B1")
    assert x["state"] == "parked" and x["reason"].startswith("plan does not run: T1 owns no files")


def test_wait_planned_single_parks(real, capsys):
    planning(real, phase="single")
    real.stops["W1"] = {"t": 2000, "last": "Status: DONE planned: p.md"}
    run(capsys, "wait", "--timeout", "0")
    assert get(real, "B1")["state"] == "parked"
    assert not any(c[0] == "spawn" for c in real.calls)


def test_resume_build_phase(real, capsys, monkeypatch):
    monkeypatch.setattr(backlog_run, "plan_errors", lambda w, p: [])
    machine(real)
    wt = wt_of(real)
    (wt / ".superlite").mkdir(parents=True, exist_ok=True)
    put(real, b("B1", ["a.py"], "parked", reason="lead pane gone", lead="W7", agent="sl-m-W7", worktree=str(wt),
                phase="build", plan="docs/plans/p.md", leads=[{"id": "W1", "phase": "build", "model": "sonnet"}]))
    assert run(capsys, "start", "B1")[0] == 0
    assert real.seen[0][0] == "sonnet"
    text = brief(wt, "lead-build.md")
    assert "Resume:" in text and "docs/plans/p.md" in text
    assert len(get(real, "B1")["leads"]) == 2


def test_resume_build_phase_missing_plan(real, capsys):
    machine(real)
    wt = wt_of(real)
    (wt / ".superlite").mkdir(parents=True, exist_ok=True)
    put(real, b("B1", ["a.py"], "parked", reason="lead pane gone", lead="W7", agent="sl-m-W7", worktree=str(wt),
                phase="build", plan="docs/plans/p.md", plan_returned=True,
                leads=[{"id": "W1", "phase": "build", "model": "sonnet"}]))
    assert run(capsys, "start", "B1")[0] == 0
    assert real.seen[0][0] == "opus"
    assert "Status: DONE planned:" in brief(wt)
    x = get(real, "B1")
    assert x["phase"] == "plan" and x["plan_returned"] is False and not x.get("plan")


def test_start_summaries_filtered(real, capsys):
    d = real.sd / "backlog"
    d.mkdir(parents=True)
    shipped = []
    for i in range(2, 10):
        (d / f"B{i}.md").write_text(f"# B{i} summary\nbody\n", encoding="utf-8")
        shipped.append(b(f"B{i}", ["a.py"] if i == 2 else [f"z{i}.py"], "shipped"))
    put(real, b("B1", ["a.py"]), *shipped)
    assert run(capsys, "start", "B1")[0] == 0
    text = brief(wt_of(real))
    assert str(d / "B2.md") in text
    for i in range(5, 10):
        assert str(d / f"B{i}.md") in text
    assert str(d / "B3.md") not in text and "Other shipped summaries: 2 more in" in text


def test_wait_planned_lagging_transcript_starts_build_lead(real, capsys, monkeypatch, tmp_path):
    wt = planning(real)
    real.n[0] = 1
    from superlite.core import run_config
    machine(real)
    rcfg = run_config.resolve(None, real.root)
    (wt / ".superlite" / "run-config.json").write_text(json.dumps(rcfg), encoding="utf-8")
    monkeypatch.setattr(backlog_run, "plan_errors", lambda w, p: [])
    fio = sys.modules["superlite.fleet.io"]
    monkeypatch.setattr(fio, "READ_MS", 10000, raising=False)
    monkeypatch.setattr(fio, "report_text", lambda tr: "", raising=False)
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: 60000)
    blank = tmp_path / "blank.jsonl"
    blank.write_text("", encoding="utf-8")
    real.stops["W1"] = {"t": 2000, "last": "Status: DONE planned: docs/plans/p.md", "transcript": str(blank)}
    rc, out = run(capsys, "wait", "--timeout", "0")
    x = get(real, "B1")
    assert "transcript unread" not in out and x["state"] != "parked"
    assert x["phase"] == "build" and x["lead"] == "W2"


def test_spawn_failure_keeps_plan_for_build_restart(real, capsys, monkeypatch):
    wt = planning(real)
    real.n[0] = 1
    machine(real)
    monkeypatch.setattr(backlog_run, "plan_errors", lambda w, p: [])
    real.stops["W1"] = {"t": 2000, "last": "Status: DONE planned: docs/plans/p.md"}
    good = sys.modules["superlite.fleet.lead"].spawn_lead

    def boom(*a, **k):
        raise SystemExit(1)
    monkeypatch.setattr(sys.modules["superlite.fleet.lead"], "spawn_lead", boom)
    run(capsys, "wait", "--timeout", "0")
    x = get(real, "B1")
    assert x["state"] == "parked" and x["phase"] == "build" and x["plan"] == "docs/plans/p.md"
    monkeypatch.setattr(sys.modules["superlite.fleet.lead"], "spawn_lead", good)
    real.seen.clear()
    real.states.pop("sl-m-W1", None)  # the planning lead's pane is gone
    rc, out = run(capsys, "start", "B1")
    assert rc == 0, out
    assert real.seen[0][0] == "sonnet"
    assert "You are the build lead" in brief(wt, "lead-build.md")


# --- backlog_run_config_681 -----------------------------------------------------------------------------------------
# #681: the batch start resolves one run config, passes it to the lead spawn and stamps its id on the batch.

def spy(monkeypatch):
    mod, seen = sys.modules["superlite.fleet.lead"], []
    orig = mod.spawn_lead

    def spawn(main_sd, wt, model="opus", env=None, rc=None):
        seen.append((model, rc))
        return orig(main_sd, wt, model, env, rc)
    monkeypatch.setattr(mod, "spawn_lead", spawn)
    return seen


def go(capsys, *argv):
    rc = backlog_run.main(["start", *argv])
    o = capsys.readouterr()
    return rc, o.out, o.err


def test_start_stamps_config_id(bk, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    put(bk, b("B1", ["a.py"]))
    seen = spy(monkeypatch)
    rc, out, err = go(capsys, "B1")
    want = run_config.resolve(None, bk.root)
    assert rc == 0
    assert get(bk, "B1")["run_config"] == want["id"]
    model, cfg = seen[0]
    assert model == "opus" and cfg["lead"]["effort"] == "xhigh"


def test_start_config_from_project_file(bk, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    (bk.sd / "run-configs.json").write_text(json.dumps({"configs": {"low": {"lead": {"effort": "high"}}}}), encoding="utf-8")
    put(bk, b("B1", ["a.py"]))
    seen = spy(monkeypatch)
    rc, out, err = go(capsys, "B1", "--config", "low")
    assert rc == 0
    assert seen[0][1]["lead"]["effort"] == "high"
    assert get(bk, "B1")["run_config"].startswith("low-")


def test_unknown_config_refuses_before_spawn(bk, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    put(bk, b("B1", ["a.py"]))
    seen = spy(monkeypatch)
    rc, out, err = go(capsys, "B1", "--config", "nope")
    assert rc == 2
    assert "BLOCKED: run config: run config nope: not defined; known: default" in out
    assert seen == []
    assert get(bk, "B1")["state"] == "planned"


def test_model_flag_overrides(bk, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    put(bk, b("B1", ["a.py"]))
    seen = spy(monkeypatch)
    rc, out, err = go(capsys, "B1", "--model", "sonnet")
    assert rc == 0
    assert seen[0][0] == "sonnet" and seen[0][1]["lead"]["model"] == "sonnet"


def test_stdout_lines_unchanged(bk, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    put(bk, b("B1", ["a.py"]))
    rc, out, err = go(capsys, "B1", "--cap", "2")
    wt = bk.root / ".claude" / "worktrees" / "superlite-b1-t"
    assert out.splitlines() == [f"B1 running lead=W1 worktree={wt}"]
    assert err.startswith("run config: default-")


# --- backlog_run_disk_sims_672 --------------------------------------------------------------------------------------

UDID = "4F1A2B3C-0000-4000-8000-00000000000A"
STAND_IN = """import json, sys
from pathlib import Path
d = Path(__file__).parent
args = sys.argv[1:]
with open(d / "simctl.log", "a") as f:
    f.write(" ".join(args) + "\\n")
devs = json.loads((d / "devices.json").read_text())
if args[:3] == ["list", "devices", "-j"]:
    print(json.dumps({"devices": {"rt": [{"udid": u, "name": n} for u, n in devs.items()]}}))
elif args[:1] == ["delete"]:
    devs.pop(args[1], None)
    (d / "devices.json").write_text(json.dumps(devs))
"""


@pytest.fixture
def simctl(tmp_path, monkeypatch):
    s = tmp_path / "simctl_standin"; s.mkdir()
    (s / "stand.py").write_text(STAND_IN); (s / "devices.json").write_text(json.dumps({UDID: "sl-check"}))
    monkeypatch.setenv("SUPERLITE_SIMCTL", f"{sys.executable} {s / 'stand.py'}")
    if not hasattr(trees, "remove_simulators"):
        def fake(wt):
            if not (Path(wt) / ".superlite" / "simulators.txt").is_file():
                return [], [], []
            with open(s / "simctl.log", "a") as f:
                f.write(f"shutdown {UDID}\ndelete {UDID}\n")
            return [UDID], [], []
        monkeypatch.setattr(trees, "remove_simulators", fake, raising=False)
    return s


def log_of(s):
    f = s / "simctl.log"
    return f.read_text().splitlines() if f.is_file() else []


def lowdisk(monkeypatch, gb):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "20"); monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "50")
    monkeypatch.setattr(trees, "free_gb", lambda path: gb[0])
    monkeypatch.setattr(trees, "cleanable", lambda root: 1)  # something to clean keeps the sl trees clean line (#1374)


def gate_spy(monkeypatch, calls):
    from superlite.core import machine_load
    monkeypatch.setattr(machine_load, "gate", lambda *a, **k: calls.append(a) or "")


def test_start_below_floor_starts_nothing(bk, capsys, monkeypatch):
    gb = [12.0]; lowdisk(monkeypatch, gb); calls = []; gate_spy(monkeypatch, calls)
    put(bk, b("B7", ["a.py"]), b("B8", ["b.py"]))
    rc, out = run(capsys, "start", "B7", "B8", "--cap", "2")
    lines = out.splitlines()
    assert rc == 2 and len(lines) == 2
    for bid, line in zip(("B7", "B8"), lines):
        assert line.startswith(f"BLOCKED: waiting for disk: {bid} not started: 12.0 GB free on ")
        assert f"below the 20 GB floor; run sl trees clean (trees, orphaned Xcode DerivedData) and free space, then rerun sl backlog start {bid} ({bid} keeps its state)" in line
        assert "disk: " not in line.split("not started: ")[1]
    assert not any(c[0] in ("spawn", "fleet", "send") for c in bk.calls) and calls == []
    for bid in ("B7", "B8"):
        assert get(bk, bid)["state"] == "planned" and not get(bk, bid).get("worktree")


def test_start_after_space_frees(bk, capsys, monkeypatch):
    gb = [12.0]; lowdisk(monkeypatch, gb); gate_spy(monkeypatch, [])
    put(bk, b("B7", ["a.py"]))
    assert run(capsys, "start", "B7")[0] == 2
    gb[0] = 100.0
    rc, out = run(capsys, "start", "B7", "--cap", "2")
    assert rc == 0 and out.startswith("B7 running lead=W1") and get(bk, "B7")["state"] == "running"


def test_warn_line_prints_and_batch_starts(bk, capsys, monkeypatch):
    gb = [30.0]; lowdisk(monkeypatch, gb); gate_spy(monkeypatch, [])
    put(bk, b("B7", ["a.py"]))
    rc, out = run(capsys, "start", "B7")
    assert rc == 0 and "WARNING: 30.0 GB free" in out and "B7 running" in out


def test_parked_batch_keeps_its_reason(bk, capsys, monkeypatch):
    gb = [12.0]; lowdisk(monkeypatch, gb); gate_spy(monkeypatch, [])
    put(bk, b("B7", ["a.py"], "parked", reason="tui red", worktree=str(bk.root / ".claude" / "worktrees" / "superlite-b7-t")))
    rc, out = run(capsys, "start", "B7")
    assert rc == 2 and "waiting for disk: B7 not started" in out
    x = get(bk, "B7")
    assert x["state"] == "parked" and x["reason"] == "tui red"


def test_cleanup_removes_listed_simulator(bk, capsys, simctl):
    wt = bk.root / "wt"; (wt / ".superlite").mkdir(parents=True)
    (wt / ".superlite" / "simulators.txt").write_text(UDID + "\n")
    put(bk, b("B1", ["a.py"], "shipped", worktree=str(wt)))
    assert backlog_run.project_cleanup(bk.root, wt, "superlite/b1-t", "B1") is None
    assert capsys.readouterr().out == f"B1 simulators: removed 1: {UDID}\n"
    log = log_of(simctl)
    assert any(x.startswith("shutdown") for x in log) and any(x.startswith("delete") for x in log)


def test_owed_recorded_and_returned(bk, capsys, simctl, monkeypatch):
    wt = bk.root / "wt"; (wt / ".superlite").mkdir(parents=True)
    (wt / ".superlite" / "simulators.txt").write_text(UDID + "\n")
    put(bk, b("B1", ["a.py"], "shipped", worktree=str(wt)))
    owed = [{"sim": UDID, "why": "delete failed: Unable to delete"}]
    monkeypatch.setattr(trees, "remove_simulators", lambda w: ([], [], owed), raising=False)
    ret = backlog_run.project_cleanup(bk.root, wt, "superlite/b1-t", "B1")
    line = backlog_run.simulators_owed_line("B1", owed)
    assert ret is None and line == f"B1 simulators owed: {UDID} (delete failed: Unable to delete); release each with simlock release <lease id> (run:<id>: simlock release --run <id>; sl-check-watchOS- or sl-check-visionOS-: ~/github/max-core/tools/simctl-watch delete <name>; another device: xcrun simctl delete <udid>), then sl backlog status"
    assert json.loads(bs_path(bk).read_text())["batches"][0]["simulators_owed"] == owed
    assert backlog_run.stored_owed_line(bk.root, "B1") == line
    # once nothing is owed any more, the key goes away
    monkeypatch.setattr(trees, "remove_simulators", lambda w: ([UDID], [], []), raising=False)
    assert backlog_run.project_cleanup(bk.root, wt, "superlite/b1-t", "B1") is None
    assert "simulators_owed" not in get(bk, "B1")


def bs_path(bk):
    return bk.root / ".superlite" / "backlog.json"


def test_owed_line_examples():
    assert backlog_run.simulators_owed_line("B2", [{"sim": "a", "why": "x"}, {"sim": "b", "why": "y"}]) == "B2 simulators owed: a (x), b (y); release each with simlock release <lease id> (run:<id>: simlock release --run <id>; sl-check-watchOS- or sl-check-visionOS-: ~/github/max-core/tools/simctl-watch delete <name>; another device: xcrun simctl delete <udid>), then sl backlog status"


def test_owed_line_joins_cleanup_failure(bk, capsys, monkeypatch):
    wt = bk.root / "wt"; wt.mkdir()
    put(bk, b("B1", ["a.py"], "shipped", worktree=str(wt)))
    (bk.root / ".superlite" / "cleanup-cmd.json").write_text(json.dumps({"cleanup": "exit 3"}))
    owed = [{"sim": "a", "why": "x"}]
    monkeypatch.setattr(trees, "remove_simulators", lambda w: ([], [], owed), raising=False)
    ret = backlog_run.project_cleanup(bk.root, wt, "br", "B1")
    assert ret == "B1 project cleanup: exit 3" and backlog_run.stored_owed_line(bk.root, "B1") == backlog_run.simulators_owed_line("B1", owed)


def test_no_file_no_simctl_call(bk, capsys, simctl):
    wt = bk.root / "wt"; (wt / ".superlite").mkdir(parents=True)
    put(bk, b("B1", ["a.py"], "shipped", worktree=str(wt)))
    assert backlog_run.project_cleanup(bk.root, wt, "br", "B1") is None
    assert capsys.readouterr().out == "" and log_of(simctl) == []


def test_shipped_names_owed_after_open(bk, capsys, monkeypatch):
    wt = bk.root / "wt"; wt.mkdir()
    owed = [{"sim": "a", "why": "x"}]
    put(bk, b("B1", ["a.py"], "running", worktree=str(wt), cleaned=True, open_issues=[5], simulators_owed=owed))
    out = backlog_run._shipped(bs_path(bk), bk.sd, bk.root, get(bk, "B1"), None)
    i = next(i for i, x in enumerate(out) if x.startswith("B1 OPEN"))
    assert out[i + 1] == backlog_run.simulators_owed_line("B1", owed)


def test_shipped_prints_owed_once(bk, capsys, monkeypatch):
    wt = bk.root / "wt"; wt.mkdir()
    owed = [{"sim": "a", "why": "x"}]
    monkeypatch.setattr(trees, "remove_simulators", lambda w: ([], [], owed), raising=False)
    for cleaned in (True, False):
        put(bk, b("B1", ["a.py"], "running", worktree=str(wt), cleaned=cleaned, simulators_owed=owed))
        out = backlog_run._shipped(bs_path(bk), bk.sd, bk.root, get(bk, "B1"), None)
        assert out.count(backlog_run.simulators_owed_line("B1", owed)) == 1


def test_drop_worktree_owed_once(bk, capsys, monkeypatch):
    wt = bk.root / "wt"; wt.mkdir()
    owed = [{"sim": "a", "why": "x"}]
    put(bk, b("B1", ["a.py"], "shipped", worktree=str(wt)))
    monkeypatch.setattr(trees, "remove_simulators", lambda w: ([], [], owed), raising=False)
    monkeypatch.setattr(backlog_shipped, "remove_worktree", lambda *a, **k: ["B1 worktree removed"])
    out = backlog_run.drop_worktree(bk.root, get(bk, "B1"))
    assert out.count(backlog_run.simulators_owed_line("B1", owed)) == 1 and len(out) == 2


# --- backlog_run_lifecycle ------------------------------------------------------------------------------------------

def test_start_takes_several_ids_and_reports_each_refusal(bk, capsys):
    put(bk, b("B1", ["a.py"]), b("B2", ["a.py"]), b("B3", ["c.py"]), b("B4", ["d.py"], depends=["B1"]))
    r = bk.root / ".claude" / "worktrees"
    assert run(capsys, "start", "B1", "B2", "B4", "B3", "--cap", "3") == (2, "BLOCKED: B2 shares files with running B1\nBLOCKED: B4 waits for B1\n"
        f"B1 running lead=W1 worktree={r}/superlite-b1-t\nB3 running lead=W2 worktree={r}/superlite-b3-t\n")
    assert get(bk, "B1")["state"] == get(bk, "B3")["state"] == "running"
    assert get(bk, "B2")["state"] == get(bk, "B4")["state"] == "planned"


def test_start_counts_batches_of_the_same_call_against_the_cap(bk, capsys):
    put(bk, b("B1", ["a.py"]), b("B2", ["b.py"]), b("B3", ["c.py"]))
    rc, out = run(capsys, "start", "B1", "B2", "B3", "--cap", "2")
    assert rc == 2 and out.splitlines()[0] == "BLOCKED: no free slot for B3 (cap 2); sl backlog start B3 --room-wait S waits for one"
    assert get(bk, "B1")["state"] == get(bk, "B2")["state"] == "running" and get(bk, "B3")["state"] == "planned"
    put(bk, b("B5", ["e.py"]))
    n = sum(1 for c in bk.calls if c[0] == "spawn")
    rc, out = run(capsys, "start", "B5", "B5", "--cap", "2")
    assert rc == 0 and out.count("B5 running") == 1 and sum(1 for c in bk.calls if c[0] == "spawn") == n + 1


def test_a_live_lead_refuses_only_its_own_batch(bk, capsys):
    put(bk, b("B1", ["a.py"], "parked", reason="x", lead="W9", agent="sl-m-W9", worktree=str(bk.root / "wts" / "superlite-b1-t")), b("B2", ["b.py"]))
    bk.states["sl-m-W9"] = "working"
    rc, out = run(capsys, "start", "B1", "B2", "--cap", "2")
    lines = out.splitlines()
    assert rc == 2 and lines[0] == "BLOCKED: B1 lead W9 is still running (sl backlog wait)" and lines[1].startswith("B2 running lead=")
    assert get(bk, "B1")["state"] == "parked"


def test_start_keeps_a_started_batch_when_a_later_spawn_blocks(bk, capsys, monkeypatch):
    put(bk, b("B1", ["a.py"]), b("B2", ["b.py"]))
    real = sys.modules["superlite.fleet.lead"].spawn_lead
    n = [0]

    def spawn(*a, **k):
        n[0] += 1
        if n[0] == 1:
            return real(*a, **k)
        print("BLOCKED: no account with headroom")
        raise SystemExit(3)
    monkeypatch.setattr(sys.modules["superlite.fleet.lead"], "spawn_lead", spawn)
    assert run(capsys, "start", "B1", "B2")[0] == 2
    assert get(bk, "B1")["state"] == "running" and get(bk, "B2")["state"] == "planned"


def test_wait_reprompts_a_lead_whose_stop_holds_no_status_once(bk, capsys):
    running(bk); bk.stops["W1"] = {"t": 2000, "last": "PONG"}
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    x = get(bk, "B1")
    assert x["state"] == "running" and x["reprompted"] is True and x["since"] == 5000
    texts = [c[1] for c in bk.calls if c[0] == "text"]
    assert len(texts) == 1 and texts[0][:3] == ["send", "W1", "--text"] and "Status:" in texts[0][3] and texts[0][4:] == ["--plan", str(bk.sd)]
    assert not any(c[0] in ("stop", "release") for c in bk.calls)
    bk.stops["W1"] = {"t": 6000, "last": "PONG again"}
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: no status in stop text: PONG again\n")
    assert get(bk, "B1")["reason"] == "no status in stop text: PONG again"
    assert ("release", "B1") in bk.calls and ("stop", ["W1"]) in bk.calls


def test_wait_reads_the_status_from_the_transcript(bk, capsys, monkeypatch):
    running(bk)
    bk.stops["W1"] = {"t": 2000, "last": "Outcome: BLOCKED, tui layer red", "transcript": "/x/t.jsonl"}
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "report_text", lambda t: "Outcome: BLOCKED, tui layer red\n\nStatus: BLOCKED", raising=False)
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: Outcome: BLOCKED, tui layer red\n")
    assert not any(c[0] == "text" for c in bk.calls)


def test_needs_decision_without_a_question_parks_at_once(bk, capsys):
    running(bk); bk.stops["W1"] = {"t": 2000, "last": "Status: NEEDS_DECISION"}
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: Status: NEEDS_DECISION\n")


def test_a_failed_reprompt_send_parks_with_a_readable_reason(bk, capsys, monkeypatch):
    running(bk); bk.stops["W1"] = {"t": 2000, "last": ""}
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "main", lambda argv: 1)
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: no status in stop text: -\n")


def test_answer_and_start_reset_the_reprompt(bk, capsys, tmp_path):
    wt = running(bk, reprompted=True)
    bs_update = sys.modules["superlite.backlog.state"].update
    bs_update(sys.modules["superlite.backlog.state"].path(bk.root), lambda d: sys.modules["superlite.backlog.state"].batch(d, "B1").update({"state": "needs_decision"}))
    (wt / ".superlite" / "question.json").write_text(json.dumps(Q))
    f = tmp_path / "a.json"; f.write_text(json.dumps({"answers": {"Keep the v1 API?": "Drop"}, "by": "user"}))
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 0 and get(bk, "B1")["reprompted"] is False
    put(bk, b("B2", ["b.py"], reprompted=True))
    assert run(capsys, "start", "B2")[0] == 0 and get(bk, "B2")["reprompted"] is False


# --- backlog_run_loop_1365 ------------------------------------------------------------------------------------------
# sl backlog run: hold for a slot, one run config line, after links, drain (#1365).

HOLD = "waiting for room: cap 1; start retried every 5 s until --timeout; B2 B3 wait; needs_decision: B1 (sl backlog decide --print --batch B1)"


def test_run_holds_for_a_slot_next_to_a_needs_decision_batch(bk, capsys, clock):
    put(bk, b("B1", ["a.py"], "needs_decision"), b("B2", ["b.py"]), b("B3", ["c.py"]))
    rc, out = run(capsys, "run", "--cap", "1", "--timeout", "25", "--poll", "10", "--retry", "5")
    assert rc == 0 and out.splitlines() == [HOLD, "TIMEOUT"] and clock == [10, 10, 10]


def test_run_starts_a_waiting_batch_once_the_cap_grows(bk, capsys, clock, monkeypatch):
    from superlite.backlog import cap as backlog_cap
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
    assert backlog_run.planned_lines(backlog_state.path(bk.root)) == [
        "B2 is planned: waits for B1", "B3 is planned: open decisions (sl backlog decide --print)",
        "B4 is planned: shares files with needs_decision B1", "B5 is planned; sl backlog start B5 or sl backlog run starts it"]


def test_slot_waits(bk):
    put(bk, b("B1", ["a.py"], "running"), b("B2", ["b.py"]), b("B3", ["b.py"]), b("B4", ["d.py"]))
    d = backlog_state.load(backlog_state.path(bk.root))
    assert backlog_run.slot_waits(d, 1) == ["B2", "B4"] and backlog_run.slot_waits(d, 0) == ["B2", "B4"] and backlog_run.slot_waits(d, 2) == []


def test_run_end_names_the_planned_batches(bk, capsys, clock, monkeypatch):
    from superlite.gitops import trees
    monkeypatch.setattr(trees, "disk_gate", lambda root: ("refuse", "disk: 12 GB free on /r, below the 20 GB floor"))
    put(bk, b("B2", ["b.py"]), b("B3", ["c.py"], depends=["B2"]))
    rc, out = run(capsys, "run", "--cap", "2", "--timeout", "15", "--poll", "10")
    assert rc == 0 and out.splitlines()[-3:] == ["no running batch", "B2 is planned; sl backlog start B2 or sl backlog run starts it", "B3 is planned: waits for B2"]


def test_run_config_line_once_per_run(bk, capsys, clock, monkeypatch):
    picks, real = [], backlog_run._pick
    monkeypatch.setattr(backlog_run, "_pick", lambda *a: picks.append(1) or real(*a))
    put(bk, b("B2", ["b.py"]))
    assert backlog_run.main(["run", "--cap", "0", "--timeout", "25", "--poll", "10", "--retry", "5"]) == 0
    assert len(picks) >= 3 and capsys.readouterr().err.count("run config: ") == 1


def test_run_config_line_again_when_it_changes(bk, capsys, clock, monkeypatch):
    real, ids = backlog_run.run_config.resolve, iter(["a", "a", "b", "b"])
    monkeypatch.setattr(backlog_run.run_config, "resolve", lambda *a, **k: {**real(*a, **k), "id": next(ids, "b")})
    put(bk, b("B2", ["b.py"]))
    assert backlog_run.main(["run", "--cap", "0", "--timeout", "25", "--poll", "10", "--retry", "5"]) == 0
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
    real = backlog_run.time.sleep
    def sleep(s):
        real(s); backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, "B3").update(state="shipped"))
    monkeypatch.setattr(backlog_run.time, "sleep", sleep)
    rc, out = run(capsys, "run", "--cap", "2", "--timeout", "15", "--poll", "10", "--retry", "300")
    assert any(x.startswith("B2 running lead=W2") for x in out.splitlines()) and out.splitlines()[-1] == "TIMEOUT"


def test_parked_lines_with_a_link(bk):
    put(bk, b("B1", ["a.py"], "running"), b("B2", ["b.py"], "parked", reason="still waiting", after=["B1"]))
    p = backlog_state.path(bk.root)
    assert backlog_run.parked_lines(p) == ["B2 is parked: still waiting; sl backlog run resumes it once B1 shipped, sl backlog start B2 now"]
    backlog_state.update(p, lambda d: backlog_state.batch(d, "B1").update(state="shipped"))
    assert backlog_run.parked_lines(p) == ["B2 is parked: still waiting; B1 shipped: sl backlog run or sl backlog start B2 resumes it"]


def two_running(bk):
    running(bk)
    wt = bk.root / ".claude" / "worktrees" / "superlite-b2-t"; (wt / ".superlite").mkdir(parents=True, exist_ok=True)
    put(bk, get(bk, "B1"), b("B2", ["b.py"], "running", lead="W2", agent="sl-m-W2", worktree=str(wt), since=1000), b("B3", ["c.py"]))
    bk.states["sl-m-W2"] = "working"
    return wt


def on_sleep(bk, monkeypatch, fn):
    real = backlog_run.time.sleep
    def sleep(s):
        real(s); fn()
    monkeypatch.setattr(backlog_run.time, "sleep", sleep)


def no_start(monkeypatch):
    def boom(a):
        raise AssertionError("drain started a batch")
    monkeypatch.setattr(backlog_run, "cmd_start", boom)


def test_drain_starts_nothing_and_ends_after_the_last_lead(bk, capsys, clock, monkeypatch):
    two_running(bk); no_start(monkeypatch)
    def ship(bid, lead):
        backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, bid).update(merged=True, pr=200 + int(bid[1:]), version="1.5.8"))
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


# --- backlog_run_loop_673 -------------------------------------------------------------------------------------------

def merge_on_spawn(bk, monkeypatch):
    """Every started lead is done with its batch merged by the next round."""
    real = sys.modules["superlite.fleet.lead"].spawn_lead
    def spy(sd, wt, model="opus", env=None, rc=None):
        rec = real(sd, wt, model, env, rc)
        bid = wt.name.split("-")[1].upper()
        backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, bid).update(merged=True, pr=200 + int(bid[1:]), version="1.5.8"))
        bk.stops[rec["id"]] = {"t": 9000, "last": "Status: DONE"}
        bk.states[rec["name"]] = "done"
        return rec
    monkeypatch.setattr(sys.modules["superlite.fleet.lead"], "spawn_lead", spy)


def test_run_starts_next_planned_after_ship(bk, capsys, clock):
    running(bk, merged=True, pr=201, version="1.5.8"); bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    put(bk, get(bk, "B1"), b("B2", ["b.py"]))
    rc, out = run(capsys, "run", "--cap", "1", "--timeout", "0", "--poll", "0")
    lines = out.splitlines()
    assert rc == 0 and lines[0].startswith("B1 shipped") and lines[1].startswith("B2 running lead=") and lines[-1] == "TIMEOUT"
    assert get(bk, "B2")["state"] == "running"


def test_run_returns_on_needs_decision(bk, capsys, clock):
    wt = running(bk); q = wt / ".superlite" / "question.json"; q.write_text(json.dumps(Q)); bk.stops["W1"] = {"t": 2000, "last": "Status: NEEDS_DECISION"}
    assert run(capsys, "run", "--timeout", "60", "--poll", "0") == (0, f"B1 needs_decision question={q}\n")
    assert clock == []


def test_run_one_call_covers_three_ships(bk, capsys, clock, monkeypatch):
    put(bk, b("B1", ["a.py"]), b("B2", ["b.py"]), b("B3", ["c.py"]))
    merge_on_spawn(bk, monkeypatch)
    rc, out = run(capsys, "run", "--cap", "1", "--timeout", "60", "--poll", "0")
    shipped = [x.split()[0] for x in out.splitlines() if " shipped " in x]
    assert rc == 0 and shipped == ["B1", "B2", "B3"] and out.splitlines()[-1] == "no running batch"
    assert [get(bk, x)["state"] for x in ("B1", "B2", "B3")] == ["shipped"] * 3


def test_run_returns_on_parked(bk, capsys, clock):
    running(bk); bk.stops.clear(); bk.states.clear()
    assert run(capsys, "run", "--timeout", "60", "--poll", "0") == (0, "B1 parked: lead pane gone\n")


def test_run_start_refusal_returns_2(bk, capsys, clock, monkeypatch):
    put(bk, b("B2", ["b.py"]))
    def boom(*a, **k):
        raise SystemExit(3)
    monkeypatch.setattr(sys.modules["superlite.fleet.lead"], "spawn_lead", boom)
    assert run(capsys, "run", "--cap", "2", "--timeout", "60", "--poll", "0") == (2, "BLOCKED: B2 lead did not start; B2 keeps its state, rerun sl backlog start B2\n")


def test_run_retries_disk_refusal(bk, capsys, clock, monkeypatch):
    from superlite.gitops import trees
    monkeypatch.setattr(trees, "disk_gate", lambda root: ("refuse", "disk: 12 GB free on /r, below the 20 GB floor"))
    running(bk); bk.stops.clear(); bk.states["sl-m-W1"] = "working"
    put(bk, get(bk, "B1"), b("B2", ["b.py"]))
    rc, out = run(capsys, "run", "--timeout", "15", "--poll", "10", "--retry", "5")
    assert rc == 0 and out.count("waiting for disk: B2") == 1 and out.splitlines()[-1] == "TIMEOUT"
    assert len(clock) == 2
    put(bk, b("B2", ["b.py"]))
    rc, out = run(capsys, "run", "--timeout", "15", "--poll", "10")
    assert rc == 0 and out.count("waiting for disk: B2") == 1
    assert out.splitlines()[-2:] == ["no running batch", "B2 is planned; sl backlog start B2 or sl backlog run starts it"]


def test_run_refuses_in_fleet_worker(bk, capsys, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W3")
    assert run(capsys, "run", "--timeout", "0") == (2, "BLOCKED: sl backlog run runs only in the main session\n")


def test_backlog_cli_routes_run(bk, monkeypatch):
    from superlite.backlog import cli as backlog
    seen = []
    monkeypatch.setattr(backlog_base, "_root", lambda: bk.root)
    monkeypatch.setenv("SUPERLITE_LEAD_CAP_LIVE", "0")
    from superlite.backlog import cap as backlog_cap
    monkeypatch.setattr(backlog_cap, "account_state", lambda *a, **k: ("unknown", []))
    monkeypatch.setenv("SUPERLITE_HOME", str(bk.root / "home"))
    monkeypatch.setattr(backlog_run, "main", lambda argv=None: seen.append(argv) or 0)
    assert backlog.main(["run", "--timeout", "0"]) == 0 and seen == [["run", "--timeout", "0"]]


def test_run_refreshes_standing_before_each_start(bk, capsys, clock, monkeypatch):
    from superlite.backlog import cli as backlog
    backlog_brief = __import__("importlib").import_module("superlite.backlog.brief")  # the fixture's stub, which set_standing writes to
    put(bk, b("B1", ["a.py"]))
    backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.set_note(d, "keep it short", "/x", 1))
    monkeypatch.setattr(backlog_base, "_root", lambda: bk.root)
    got = []
    monkeypatch.setattr(backlog_run, "cmd_start", lambda a: got.append(dict(backlog_brief.STANDING)) or 0)
    assert run(capsys, "run", "--timeout", "0")[0] == 0
    assert got and got[0]["note"] == "keep it short"


def test_urgent_and_retry_refusal():
    assert backlog_run.urgent("B3 needs_decision question=/w/.superlite/question.json")
    assert backlog_run.urgent("B3 parked: lead pane gone")
    assert not backlog_run.urgent("B3 shipped PR #9 1.5.181 summary=/r/.superlite/backlog/B3.md")
    assert backlog_run.retry_refusal("BLOCKED: waiting for disk: B4 not started: 12 GB free on /r, below the 20 GB floor; sl backlog start B4 (B4 keeps its state)")
    assert backlog_run.retry_refusal("BLOCKED: B4 not started: busy; rerun sl backlog start B4, or --over-limit")
    assert backlog_run.retry_refusal("BLOCKED: no free slot for B4 (cap 1)")
    assert not backlog_run.retry_refusal("BLOCKED: B4 lead did not start; B4 keeps its state, rerun sl backlog start B4")


# --- backlog_run_room_1114 ------------------------------------------------------------------------------------------

REFUSAL = "BLOCKED: no free slot for B2 (cap 0); rerun once the cap: line shows room"


def test_start_cap_zero_refuses(bk, capsys):
    put(bk, b("B2", ["b.py"]))
    assert run(capsys, "start", "--cap", "0") == (2, REFUSAL + "\n")
    assert get(bk, "B2")["state"] == "planned"


def test_start_cap_zero_without_planned_batch_stays_quiet(bk, capsys):
    put(bk)
    assert run(capsys, "start", "--cap", "0") == (0, "no startable batch\n")


def test_start_full_cap_stays_quiet(bk, capsys):
    running(bk)
    put(bk, get(bk, "B1"), b("B2", ["b.py"]))
    assert run(capsys, "start", "--cap", "1") == (0, "no startable batch\n")


def test_run_waits_for_room_at_cap_zero(bk, capsys, clock):
    put(bk, b("B2", ["b.py"]))
    rc, out = run(capsys, "run", "--cap", "0", "--timeout", "25", "--poll", "10", "--retry", "5")
    assert rc == 0 and out.splitlines() == [REFUSAL, "waiting for room: cap 0; start retried every 5 s until --timeout", "TIMEOUT"]
    assert clock == [10, 10, 10] and get(bk, "B2")["state"] == "planned"


def test_run_starts_once_room_frees(bk, capsys, clock, monkeypatch):
    from superlite.backlog import cap as backlog_cap
    caps = iter([(0, "cap: 0 (room 0)")])
    monkeypatch.setattr(backlog_cap, "start_cap", lambda *a, **k: next(caps, (1, "cap: 1 (room 2)")))
    put(bk, b("B2", ["b.py"]))
    rc, out = run(capsys, "run", "--timeout", "25", "--poll", "10", "--retry", "5")
    lines = out.splitlines()
    assert lines[:3] == ["cap: 0 (room 0)", REFUSAL, "waiting for room: cap 0; start retried every 5 s until --timeout"]
    assert "cap: 1 (room 2)" in lines and any(x.startswith("B2 running lead=") for x in lines)
    assert get(bk, "B2")["state"] == "running" and "no running batch" not in out


def test_run_holds_at_cap_zero_next_to_a_needs_decision_batch(bk, capsys, clock):
    put(bk, b("B1", ["a.py"], "needs_decision"), b("B2", ["b.py"]))
    rc, out = run(capsys, "run", "--cap", "0", "--timeout", "25", "--poll", "10")
    assert rc == 0 and out.splitlines() == [REFUSAL, "waiting for room: cap 0; start retried every 300 s until --timeout; B2 wait; needs_decision: B1 (sl backlog decide --print --batch B1)", "TIMEOUT"]


# --- question_cap_lead_849 ------------------------------------------------------------------------------------------
# #849: the lead brief and the lead rules cap a lead's questions at 2 rounds of 4, ranked by what the answer saves.

ROOT = Path(__file__).resolve().parents[2]
LCTX = {"sl": "/x/sl", "repo": "o/r", "backlog_md": "b.md"}
BATCH = {"id": "B1", "issues": [7]}


def _lines(ctx):
    return backlog_brief.lead_brief(BATCH, ctx).splitlines()


def test_cap_line_text():
    assert backlog_brief.QUESTION_CAP.startswith("Question cap: rank your open questions by what the answer saves")
    assert "major and uncertain first, never dropped by the cap" in backlog_brief.QUESTION_CAP
    assert "ask at most 2 rounds of 4 (one .superlite/question.json each)" in backlog_brief.QUESTION_CAP
    assert "rule the rest as `Ruling:` lines in .superlite/pr-body.md" in backlog_brief.QUESTION_CAP
    assert "Max" not in backlog_brief.QUESTION_CAP
    assert "where main and the user can veto them" in backlog_brief.QUESTION_CAP


def test_cap_line_before_escalate_in_build_brief():
    lines = _lines(LCTX)
    assert lines.count(backlog_brief.QUESTION_CAP) == 1
    assert lines[lines.index(backlog_brief.QUESTION_CAP) + 1].startswith("Escalate a new major decision:")


def test_cap_line_in_plan_phase():
    lines = _lines({**LCTX, "phase": "plan"})
    assert lines.count(backlog_brief.QUESTION_CAP) == 1
    assert lines[lines.index(backlog_brief.QUESTION_CAP) + 1].startswith("Escalate a new major decision:")


def test_backlog_md_lead_rule():
    text = (ROOT / "skills/subagent-driven-development/backlog.md").read_text(encoding="utf-8")
    lead = text.split("## Lead")[1].split("## Permissions")[0]
    assert "Rank your open questions by what the answer saves (major and uncertain first: the cap never drops them)" in lead
    assert "ask at most 2 rounds of 4 (a round is one question.json)" in lead
    assert "where main and the user can veto them" in lead
    assert "main and Max" not in lead


# --- from test_backlog_lapsed_lead_1864.py --------------------------------------------------------------------
# #1864: a lead that stops on a lapsed subscription restarts on another account; the account is skipped for 24 h.
LAPSED = "Claude Code can't use your Claude subscription, usually because a payment is past due"


@pytest.fixture
def _env_lap1864_impl(monkeypatch, tmp_path):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(usage_limits, "_now", lambda: 5000)


_TESTS_lap1864 = {'test_failed_profile_mark_parks', 'test_lapsed_stop_matcher', 'test_lapsed_stop_moves_the_lead', 'test_lapsed_stop_passes_the_background_gate', 'test_live_old_owner_parks', 'test_new_lead_send_errors_park', 'test_new_lead_without_brief_parks', 'test_no_other_account_parks', 'test_old_owner_gone_after_a_poll', 'test_second_lapse_on_a_left_account_parks', 'test_short_old_mark_is_no_recorded_skip', 'test_since_is_taken_before_the_spawn', 'test_unknown_account_parks', 'test_unrecorded_skip_parks'}


@pytest.fixture(autouse=True)
def _env_lap1864(request):  # autouse for this section's tests only
    if request.function.__name__ in _TESTS_lap1864:
        request.getfixturevalue("_env_lap1864_impl")

def lapsed(bk, account="c3", profile="claude3", text=LAPSED, **kw):
    wt = running(bk, branch="superlite/b1-t", phase="single", **kw)
    bk.n[0] = 1
    if account:
        bk.fleets[str(bk.sd)] = {"workers": {"W1": {"account": account, "profile": profile}}}
    bk.stops["W1"] = {"t": 2000, "last": text}
    return wt


def test_lapsed_stop_matcher():
    assert br.lapsed_stop({"last": LAPSED})
    assert br.lapsed_stop({"last": LAPSED.replace("'", "’")})
    assert not br.lapsed_stop({"last": "Status: DONE\n" + LAPSED})
    assert not br.lapsed_stop({"last": "x " + LAPSED})
    assert not br.lapsed_stop({"last": LAPSED + " " + "y" * 300})
    assert not br.lapsed_stop(None) and not br.lapsed_stop({})


def test_lapsed_stop_moves_the_lead(bk, capsys):
    wt = lapsed(bk)
    rc, out = run(capsys, "wait", "--timeout", "0")
    until = 5000 + br.LAPSE_MS
    assert f"B1 moved: lead W1 stopped: account c3 cannot use its subscription; skipped until {usage_limits.clock(until)}; lead W2 runs on account c3" in out
    assert not br.urgent(next(x for x in out.splitlines() if x.startswith("B1 moved:")))
    x = get(bk, "B1")
    assert x["state"] == "running" and x["lead"] == "W2" and x["agent"] == "sl-m-W2" and x["moved_from"] == ["c3"]
    assert not x.get("reprompted") and x["since"] == 5000 and x["leads"][-1]["id"] == "W2"
    assert usage_limits.active(5000) == {"c3": until, "claude3": until}
    assert usage_limits.reasons(5000) == {"c3": "subscription unusable", "claude3": "subscription unusable"}
    calls = [c for c in bk.calls if c[0] in ("spawn", "send", "stop", "text")]
    assert calls == [("stop", ["W1"]), ("spawn", wt.name), ("send", "W2", "lead.md", "B1")]
    brief = (wt / ".superlite" / "briefs" / "lead.md").read_text()
    assert "resume=True" in brief or "Resume: this batch was parked (lead stopped: account c3" in brief


def test_lapsed_stop_passes_the_background_gate(bk, capsys):
    lapsed(bk)
    bk.stops["W1"]["bg"] = True
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "B1 moved: lead W1" in out


def test_second_lapse_on_a_left_account_parks(bk, capsys):
    lapsed(bk, moved_from=["c3"])
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped again: account c3 cannot use its subscription"
    assert not any(c[0] == "spawn" for c in bk.calls)


def test_unknown_account_parks(bk, capsys):
    lapsed(bk, account=None)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: its account cannot use its subscription (account unknown)"
    assert usage_limits.active(5000) == {} and not any(c[0] == "spawn" for c in bk.calls)


def test_no_other_account_parks(bk, capsys, monkeypatch):
    lapsed(bk)

    def none(*a, **k):
        print("BLOCKED: no account with headroom")
        raise SystemExit(3)
    monkeypatch.setattr(sys.modules["superlite.fleet.lead"], "spawn_lead", none)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; no lead started on another account"
    assert "c3" in usage_limits.active(5000)


def test_new_lead_without_brief_parks(bk, capsys, monkeypatch):
    lapsed(bk)

    def fail(sd, wid, brief, label=""):
        raise sys.modules["superlite.fleet.cli"].hc.HerdrError("pane gone")
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "send_brief", fail)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; new lead W2 got no brief"
    assert ("stop", ["W2"]) in bk.calls


def test_new_lead_send_errors_park(bk, capsys, monkeypatch):
    lapsed(bk)

    def fail(sd, wid, brief, label=""):
        raise KeyError(wid)
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "send_brief", fail)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; new lead W2 got no brief"
    assert ("stop", ["W2"]) in bk.calls


def test_unrecorded_skip_parks(bk, capsys, monkeypatch):
    lapsed(bk)
    monkeypatch.setattr(usage_limits, "mark", lambda *a, **k: None)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; its skip could not be recorded"
    assert not any(c[0] == "spawn" for c in bk.calls)


def test_since_is_taken_before_the_spawn(bk, capsys, monkeypatch):
    lapsed(bk)
    last = [0]
    ticks = iter(range(7000, 100000))

    def now():
        last[0] = next(ticks)
        return last[0]
    monkeypatch.setattr(br, "_now_ms", now)
    seen = []
    real = sys.modules["superlite.fleet.lead"].spawn_lead

    def spawn(*a, **k):
        seen.append(last[0])
        return real(*a, **k)
    monkeypatch.setattr(sys.modules["superlite.fleet.lead"], "spawn_lead", spawn)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["lead"] == "W2" and x["since"] == seen[0]


def test_short_old_mark_is_no_recorded_skip(bk, capsys, monkeypatch):
    lapsed(bk)
    usage_limits.mark("c3", 6000)
    monkeypatch.setattr(br.usage_limits, "mark", lambda *a, **k: None)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; its skip could not be recorded"
    assert not any(c[0] == "spawn" for c in bk.calls)


def test_failed_profile_mark_parks(bk, capsys, monkeypatch):
    lapsed(bk)
    real = usage_limits.mark
    monkeypatch.setattr(br.usage_limits, "mark", lambda a, u, why=None: real(a, u, why) if a == "c3" else None)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; its skip could not be recorded"
    assert not any(c[0] == "spawn" for c in bk.calls)


def test_live_old_owner_parks(bk, capsys, monkeypatch):
    lapsed(bk)
    monkeypatch.setattr(orchestrator, "alive_owner", lambda d: ("s1", 123))
    monkeypatch.setattr(br, "OWNER_WAIT_S", 0, raising=False)
    run(capsys, "wait", "--timeout", "0")
    x = get(bk, "B1")
    assert x["state"] == "parked" and x["reason"] == "lead stopped: account c3 cannot use its subscription; old lead session s1 still runs (pid 123)"
    assert not any(c[0] == "spawn" for c in bk.calls)


def test_old_owner_gone_after_a_poll(bk, capsys, monkeypatch):
    lapsed(bk)
    seen = iter([("s1", 123)])
    monkeypatch.setattr(orchestrator, "alive_owner", lambda d: next(seen, None))
    monkeypatch.setattr(br.time, "sleep", lambda s: None)
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "B1 moved: lead W1" in out and get(bk, "B1")["lead"] == "W2"
