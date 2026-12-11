"""sl status."""
import json
import os
import pytest
import re
import shutil
import subprocess
import time
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from helpers.fleet import fleet_io_world

from unit.reporting_support import lead, lead_titles, plan_text, three, write

from superlite.backlog import state as backlog_state
from superlite.core import state
from superlite.fleet import cli as fleet, io as fleet_io, lead_view as fleet_lead_view, waits as fleet_waits
from superlite.gitops import autocommit
from superlite.orchestrator import orchestrator
from superlite.plan import review_gap
from superlite.reporting import compact_text, status


# --- status_active_671 ----------------------------------------------------------------------------------------------
# `status.active` / `status.active_lines` and `state.run_markers` (#671).

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"


@pytest.fixture
def held(monkeypatch):
    monkeypatch.setattr(autocommit, "held_files", lambda root: {"covered": [], "edited": []}, raising=False)


def put(sd, name, data):
    sd.mkdir(parents=True, exist_ok=True)
    (sd / name).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def make_sd(tmp_path):
    sd = tmp_path / "proj" / ".superlite"
    sd.mkdir(parents=True)
    return sd


@pytest.mark.usefixtures("held")
def test_run_markers_order(tmp_path):
    sd = make_sd(tmp_path)
    put(sd, "orchestrator.json", {})
    put(sd, "inline-flow.json", {})
    put(sd, "prime.md", "x")
    (sd / "pool.json").mkdir()
    assert state.run_markers(sd) == ["prime.md", "orchestrator.json", "inline-flow.json"]


@pytest.mark.usefixtures("held")
def test_no_run(tmp_path):
    sd = make_sd(tmp_path)
    r = status.active(sd)
    assert r["active"] is False and r["kind"] is None
    assert r["worktrees"][0]["busy"] == []


@pytest.mark.usefixtures("held")
def test_plan_run_markers_and_busy(tmp_path):
    sd = make_sd(tmp_path)
    put(sd, "stable.json", {})
    put(sd, "pool.json", {"agents": [{"id": "a1", "busy": True}]})
    assert status.active(sd) == {
        "active": True, "kind": "plan run", "state_dir": str(sd), "markers": ["stable.json", "pool.json"],
        "batch": None, "worktrees": [{"path": str(sd.parent), "batch": None, "state": None, "busy": ["a1"]}],
        "checkpoint_files": [], "edited_after_checkpoint": []}


@pytest.mark.usefixtures("held")
def test_orchestrator_alone_is_plan_run(tmp_path):
    sd = make_sd(tmp_path)
    put(sd, "orchestrator.json", {})
    r = status.active(sd)
    assert r["kind"] == "plan run" and r["markers"] == ["orchestrator.json"]


@pytest.mark.usefixtures("held")
def test_busy_worker_alone_is_plan_run(tmp_path):
    sd = make_sd(tmp_path)
    put(sd, "fleet.json", {"on": True, "workers": {"W1": {"state": "ready"}, "W2": {"state": "busy", "task": "T3"},
                                                    "W3": {"state": "stopped"}}})
    r = status.active(sd)
    assert r["kind"] == "plan run" and r["markers"] == [] and r["worktrees"][0]["busy"] == ["W2"]


def backlog_main(tmp_path):
    sd = make_sd(tmp_path)
    wt1, wt2 = tmp_path / "wt1", tmp_path / "wt2"
    put(wt1 / ".superlite", "fleet.json", {"on": True, "workers": {"W2": {"state": "busy", "task": "T1"}}})
    put(wt1 / ".superlite", "pool.json", {"agents": [{"id": "a9", "busy": True}]})
    put(sd, "backlog.json", {"batches": [
        {"id": "B1", "state": "running", "worktree": str(wt1)},
        {"id": "B2", "state": "shipped", "worktree": str(wt2)},
        {"id": "B3", "state": "needs_decision", "worktree": ""},
        {"id": "B4", "state": "parked"}, {"id": "B5", "state": "planned"}]})
    put(sd, "fleet.json", {"on": True, "workers": {"W5": {"state": "busy", "task": "T9"}}})
    return sd, wt1


@pytest.mark.usefixtures("held")
def test_backlog_main(tmp_path):
    sd, wt1 = backlog_main(tmp_path)
    r = status.active(sd)
    assert r["kind"] == "backlog main" and r["markers"] == ["backlog.json"]
    assert r["worktrees"] == [
        {"path": str(sd.parent), "batch": None, "state": None, "busy": ["W5"]},
        {"path": str(wt1), "batch": "B1", "state": "running", "busy": ["a9", "W2"]},
        {"path": "", "batch": "B3", "state": "needs_decision", "busy": []}]


@pytest.mark.usefixtures("held")
def test_backlog_all_done_is_no_run(tmp_path):
    sd = make_sd(tmp_path)
    put(sd, "backlog.json", {"batches": [{"id": "B1", "state": "shipped"}, {"id": "B2", "state": "parked"},
                                         {"id": "B3", "state": "planned"}]})
    r = status.active(sd)
    assert r["active"] is False and r["markers"] == []


def git(cwd, *a):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True,
                   capture_output=True)


def lead_repo(tmp_path, st):
    main = tmp_path / "main"
    main.mkdir()
    git(main, "init", "-q")
    (main / "f").write_text("x")
    git(main, "add", "f")
    git(main, "commit", "-q", "-m", "c")
    git(main, "worktree", "add", "-q", "../wt", "-b", "b")
    wt = tmp_path / "wt"
    put(main / ".superlite", "backlog.json", {"batches": [{"id": "B7", "state": st, "worktree": str(wt)}]})
    return wt


@pytest.mark.usefixtures("held")
def test_lead(tmp_path):
    wt = lead_repo(tmp_path, "running")
    sd = wt / ".superlite"
    sd.mkdir()
    r = status.active(sd)
    assert r["kind"] == "lead" and r["batch"] == "B7"
    assert r["worktrees"][0] == {"path": str(wt), "batch": "B7", "state": "running", "busy": []}


@pytest.mark.usefixtures("held")
def test_lead_shipped_is_no_run(tmp_path):
    wt = lead_repo(tmp_path, "shipped")
    sd = wt / ".superlite"
    sd.mkdir()
    assert status.active(sd)["active"] is False


@pytest.mark.usefixtures("held")
def test_corrupt_files(tmp_path):
    sd = make_sd(tmp_path)
    for n in ("pool.json", "fleet.json", "backlog.json"):
        put(sd, n, "{")
    assert status.active(sd)["active"] is False


@pytest.mark.usefixtures("held")
def test_checkpoint_fields(tmp_path, monkeypatch):
    sd = make_sd(tmp_path)
    monkeypatch.setattr(autocommit, "held_files", lambda root: {"covered": ["a.py"], "edited": ["b.py"]},
                        raising=False)
    r = status.active(sd)
    assert r["checkpoint_files"] == ["a.py"] and r["edited_after_checkpoint"] == ["b.py"] and not r["active"]


@pytest.mark.usefixtures("held")
def test_lines_active(tmp_path):
    sd, wt1 = backlog_main(tmp_path)
    assert status.active_lines(status.active(sd)) == [
        f"run active: backlog main in {sd}; markers: backlog.json",
        f"worktree {sd.parent} (this checkout): busy W5",
        f"worktree {wt1} (B1 running): busy a9, W2",
        "worktree  (B3 needs_decision): no busy workers"]


@pytest.mark.usefixtures("held")
def test_lines_lead_and_checkpoints():
    files = [f"f{i:02d}.py" for i in range(12)]
    rep = {"active": True, "kind": "lead", "state_dir": "/w/.superlite", "markers": [], "batch": "B7",
           "worktrees": [{"path": "/w", "batch": "B7", "state": "running", "busy": []}],
           "checkpoint_files": files, "edited_after_checkpoint": ["b.py"]}
    assert status.active_lines(rep) == [
        "run active: lead B7 in /w/.superlite",
        "worktree /w (this checkout): no busy workers",
        "checkpoint files: 12: " + ", ".join(files[:10]) + " (+2 more)",
        "edited after checkpoint: 1: b.py"]


@pytest.mark.usefixtures("held")
def test_lines_none():
    rep = {"active": False, "kind": None, "state_dir": "/r/.superlite", "markers": [], "batch": None,
           "worktrees": [{"path": "/r", "batch": None, "state": None, "busy": []}], "checkpoint_files": [],
           "edited_after_checkpoint": []}
    assert status.active_lines(rep) == ["run active: none in /r/.superlite"]


@pytest.mark.usefixtures("held")
def test_signatures_match_plan_671():
    import inspect
    from superlite.core import state
    from superlite.reporting import status
    for fn in (state.run_markers, status.busy_ids, status.active_lines):
        assert inspect.signature(fn).return_annotation == "list[str]" or inspect.signature(fn).return_annotation == list[str], fn.__name__


# --- status_backlog_1367 --------------------------------------------------------------------------------------------
# `status.backlog_line` and the backlog-mode overview (#1367).

PLAN = """# Plan

**Goal:** g

### T1 one
**Owns:** src/a.py, tests/test_a.py
**Tests:** fast
"""


def make(tmp_path, batches=("running",), raw=None):
    sd = tmp_path / "p" / ".superlite"
    sd.mkdir(parents=True)
    data = {"repo": "o/r", "batches": [{"id": f"B{i}", "state": s} for i, s in enumerate(batches, 1)]}
    (sd / "backlog.json").write_text(raw if raw is not None else json.dumps(data), encoding="utf-8")
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {"W1": {"state": "busy", "role": "lead"}}}), encoding="utf-8")
    return sd


def starting(lines, prefix):
    return [x for x in lines if x.startswith(prefix)]


def test_backlog_main_has_backlog_line_not_plan_lines(tmp_path):
    lines = status.overview(make(tmp_path), None)
    for prefix in ("plan: none found", "budget:", "after a crash:"):
        assert not starting(lines, prefix)
    assert len(starting(lines, "backlog: 1 batches, 1 running")) == 1


def test_without_backlog_keeps_plan_none_line(tmp_path):
    sd = make(tmp_path)
    (sd / "backlog.json").unlink()
    lines = status.overview(sd, None)
    assert "plan: none found (pass --plan <plan.md>)" in lines
    assert starting(lines, "budget:") and starting(lines, "after a crash:") and not starting(lines, "backlog:")


def test_plan_and_backlog_keep_plan_lines(tmp_path):
    sd = make(tmp_path)
    plan = sd.parent / "plan.md"
    plan.write_text(PLAN, encoding="utf-8")
    lines = status.overview(sd, plan)
    assert f"plan: {plan}: 1 tasks" in lines
    assert starting(lines, "budget:") and not starting(lines, "backlog:")


def test_backlog_line_text(tmp_path):
    sd = make(tmp_path, ("running", "shipped"))
    assert status.backlog_line(sd) == (
        f"backlog: 2 batches, 1 running, 1 shipped, ship not approved; next: sl backlog status --plan {sd}")


def test_backlog_line_unreadable(tmp_path):
    assert status.backlog_line(make(tmp_path, raw="{")) == "backlog: unreadable (JSONDecodeError)"


def test_backlog_line_system_exit_and_odd_shape(tmp_path, monkeypatch):
    sd = make(tmp_path, raw='{"batches": [{}]}')
    assert status.backlog_line(sd) == "backlog: unreadable (KeyError)"

    def stop(p):
        raise SystemExit(2)

    monkeypatch.setattr(backlog_state, "load", stop)
    assert status.backlog_line(sd) == "backlog: unreadable (SystemExit)"


# --- status_final_review_round_1383 ---------------------------------------------------------------------------------
# #1383: the lead progress line names the final-review round from the FR label review_gap records.

def record(sd, label):
    (Path(sd) / review_gap.RECORD).write_text(json.dumps({"head": "1a2b3c4", "root": str(sd), "label": label, "t": 1}) + "\n", encoding="utf-8")


def test_round_of_reads_the_fr_label(tmp_path):
    record(tmp_path, "FR3")
    assert review_gap.round_of(tmp_path) == 3
    record(tmp_path, "")
    assert review_gap.round_of(tmp_path) is None
    (tmp_path / review_gap.RECORD).write_text("{bad", encoding="utf-8")
    assert review_gap.round_of(tmp_path) is None
    assert review_gap.round_of(tmp_path / "none") is None


def test_lead_progress_names_the_round(tmp_path, monkeypatch):
    wt, sd, w = three(tmp_path)
    monkeypatch.setattr(review_gap, "line", lambda d: None)
    record(sd, "FR2")
    assert re.search(r"workers busy \d+; final review round 2; question: none", status.lead_progress("W4", w))


# --- status_full_wait_655 -------------------------------------------------------------------------------------------
# `sl status` waiting line (#655): one line per waiting full run, read from the `.lockwait` notes.

LOCK = {"lock": "/h/locks/full-suite-python.lock", "holder": {"pid": 77, "root": "/r"}, "pid": 4242,
        "since": 1000.0, "place": 2, "queued": 3}


def note(sd, name, data):
    (sd / name).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def test_lock_note_line(tmp_path):
    note(tmp_path, "test-summary.lockwait", LOCK)
    assert status.waiting_lines(tmp_path, now=1720.0, alive=lambda p: True) == [
        "full run waiting: 12 min for the python full-suite lock, queue place 2 of 3 (held by pid 77 in /r)"]


def test_admission_note_line(tmp_path):
    note(tmp_path, "test-summary-r1.lockwait", {"admission": "gate", "pid": 4242, "since": 1000.0})
    assert status.waiting_lines(tmp_path, now=1190.0, alive=lambda p: True) == [
        "full run waiting: 3 min for the admission command gate"]


def test_dead_pid_skipped(tmp_path):
    note(tmp_path, "test-summary.lockwait", LOCK)
    note(tmp_path, "test-summary-r1.lockwait", {"admission": "gate", "pid": 4242, "since": 1000.0})
    assert status.waiting_lines(tmp_path, now=1720.0, alive=lambda p: False) == []


def test_note_without_place_or_holder(tmp_path):
    note(tmp_path, "test-summary.lockwait",
         {"lock": "/h/locks/full-suite-xcode.lock", "holder": {}, "pid": 1, "since": 0.0})
    assert status.waiting_lines(tmp_path, now=60.0, alive=lambda p: True) == [
        "full run waiting: 1 min for the xcode full-suite lock"]


def test_unreadable_note_skipped(tmp_path):
    note(tmp_path, "test-summary.lockwait", "{")
    assert status.waiting_lines(tmp_path, now=60.0, alive=lambda p: True) == []


def test_note_without_pid_skipped(tmp_path):
    note(tmp_path, "test-summary.lockwait", {"lock": "/x/full-suite-python.lock", "holder": {"pid": 2}})
    assert status.waiting_lines(tmp_path, now=60.0, alive=lambda p: True) == []


def test_overview_adds_line(tmp_path, monkeypatch):
    note(tmp_path, "test-summary.lockwait", {**LOCK, "pid": __import__("os").getpid(), "since": 0.0})
    lines = status.overview(tmp_path, None)
    i = next(n for n, ln in enumerate(lines) if ln.startswith("last test run:"))
    assert lines[i + 1].startswith("full run waiting: ")


def test_nonpositive_pid_not_alive():
    assert status.pid_alive(-1) is False and status.pid_alive(0) is False


# --- status_held_count_1453 -----------------------------------------------------------------------------------------
# #1453: a lead's progress line counts held tasks per reason; `--task-ids` prints every id.

IDS = [f"T{n}" for n in range(1, 101)]
A, B = "waiting on T0 commit", "coordinator rebases onto main first"
HELD = f"held 100: {A} 60, {B} 40 (T1, T2, T3, +97 more)"


def _plan(sd, n):
    p = sd / "plan.md"
    p.write_text("# Plan\n\n**Goal:** g\n\n" + "".join(
        f"### T{i} t{i}\n**Owns:** src/f{i}.py\n**Tests:** fast\n\n" for i in range(1, n + 1)), encoding="utf-8")
    return p


def _held_run(sd):
    plan = _plan(sd, 100)
    (sd / "progress.md").write_text("".join(f"- Hold T{i}: {A if i <= 60 else B}\n" for i in range(1, 101)), encoding="utf-8")
    return plan


def test_held_counts_per_reason_under_300(tmp_path):
    b, sd, w = lead(tmp_path)
    plan = _held_run(sd)
    line = status.lead_progress("W4", w)
    assert HELD in line
    assert len(line.replace(str(b), "").replace(str(plan), "")) < 300


def test_task_ids_flag_prints_every_held_id(tmp_path):
    b, sd, w = lead(tmp_path)
    _held_run(sd)
    line = status.lead_progress("W4", w, full=True)
    assert f"T1 ({A})" in line and f"T100 ({B})" in line
    assert all(f"T{n} (" in line for n in range(1, 101))


def test_reason_cut_at_40():
    r = "the coordinator rebases this branch onto origin/main before it goes on"
    assert status.held_summary({"T1": r}) == "the coordinator rebases this branch onto... 1 (T1)"
    assert status.held_summary({"T1": "x" * 40 + "y" * 10}) == "x" * 40 + "... 1 (T1)"
    assert status.held_summary({"T1": "z" * 40}) == "z" * 40 + " 1 (T1)"


def test_more_reasons_tail():
    def held(counts):
        reasons = [f"r{i}" for i, c in enumerate(counts) for _ in range(c)]
        return {f"T{n}": r for n, r in enumerate(reasons, 1)}
    assert status.held_summary(held([4, 3, 2, 1, 1])).startswith("r0 4, r1 3, r2 2, +2 more reasons (")
    assert status.held_summary(held([2, 1, 1, 1])).startswith("r0 2, r1 1, r2 1, +1 more reason (")
    assert status.held_summary({"T1": "b", "T2": "a"}) == "b 1, a 1 (T1, T2)"
    assert status.held_summary({"T1": ""}) == "no reason 1 (T1)"
    assert status.compact_ids(["T1", "T2", "T3", "T4", "T5", "T6", "T7"], 5) == "T1, T2, T3, T4, T5, +2 more"
    assert status.compact_ids(["T1", "T2"], 5) == "T1, T2"


def test_checkpointed_and_open_capped_at_5(tmp_path):
    b, sd, w = lead(tmp_path)
    _plan(sd, 12)
    (sd / "progress.md").write_text("".join(f"- commit T{i} abc1234 x\n" for i in range(1, 8)), encoding="utf-8")
    line = status.lead_progress("W4", w)
    assert "checkpointed 7: T1, T2, T3, T4, T5, +2 more;" in line
    assert "open 5: T8, T9, T10, T11, T12;" in line


def test_sl_status_keeps_every_id(tmp_path):
    b, sd, w = lead(tmp_path)
    _held_run(sd)
    line = status.tasks_line(sd, IDS, {"agents": []}, {"workers": {}})
    assert all(f"T{n} ({A if n <= 60 else B})" in line for n in range(1, 101))


def _busy_lead(world):
    wt = world.proj.parent / "wt"
    (wt / ".superlite").mkdir(parents=True)
    _held_run(wt / ".superlite")
    fj = world.sd / "fleet.json"
    data = json.loads(fj.read_text())
    data["workers"]["W1"].update(state="busy", task=None, role="lead", lead_sd=str(wt / ".superlite"), worktree=str(wt))
    fj.write_text(json.dumps(data))


def test_fleet_status_task_ids_flag(fleet_io_world, capsys, monkeypatch):  # noqa: F811
    _busy_lead(fleet_io_world)
    monkeypatch.chdir(fleet_io_world.proj)
    monkeypatch.setattr(fleet_waits, "suffixes", lambda sd, ws: {})
    # no herdr here: the lead stays busy
    from superlite.fleet import panes
    monkeypatch.setattr(panes, "agent_gone", lambda *a, **k: False)
    monkeypatch.setattr(fleet, "_ended_stop", lambda *a: None)
    assert fleet.main(["status", "--plan", str(fleet_io_world.sd)]) == 0
    assert HELD in capsys.readouterr().out
    assert fleet.main(["status", "--task-ids", "--plan", str(fleet_io_world.sd)]) == 0
    assert f"T100 ({B})" in capsys.readouterr().out


def test_fleet_wait_timeout_task_ids_flag(fleet_io_world, capsys, monkeypatch):  # noqa: F811
    _busy_lead(fleet_io_world)
    fleet_io.wait(fleet_io_world.sd, ["W1"], 5000)
    out = capsys.readouterr().out
    assert HELD in out and f"T100 ({B})" not in out
    fleet_io.wait(fleet_io_world.sd, ["W1"], 5000, task_ids=True)
    assert f"T100 ({B})" in capsys.readouterr().out
    monkeypatch.chdir(fleet_io_world.proj)
    assert fleet_io.main(["wait", "--timeout", "5000ms", "--task-ids", "--plan", str(fleet_io_world.sd), "W1"]) == 0
    assert f"T100 ({B})" in capsys.readouterr().out


def _keyword_only(wid, w, *, full=False):
    return f"fake {wid} full={full}"


def test_fleet_status_passes_full_by_keyword(fleet_io_world, capsys, monkeypatch):  # noqa: F811
    _busy_lead(fleet_io_world)
    monkeypatch.chdir(fleet_io_world.proj)
    monkeypatch.setattr(fleet_lead_view, "lead_progress", _keyword_only)
    monkeypatch.setattr(fleet_waits, "suffixes", lambda sd, ws: {})
    monkeypatch.setattr(fleet, "agent_gone", lambda name: False)
    monkeypatch.setattr(fleet, "_ended_stop", lambda *a: None)
    assert fleet.main(["status", "--task-ids", "--plan", str(fleet_io_world.sd)]) == 0
    assert "fake W1 full=True" in capsys.readouterr().out


def test_fleet_wait_passes_full_by_keyword(fleet_io_world, capsys, monkeypatch):  # noqa: F811
    _busy_lead(fleet_io_world)
    monkeypatch.setattr(fleet_lead_view, "lead_progress", _keyword_only)
    fleet_io.wait(fleet_io_world.sd, ["W1"], 5000, task_ids=True)
    assert "fake W1 full=True" in capsys.readouterr().out


# --- status_lead_progress_906 ---------------------------------------------------------------------------------------
# `status.lead_progress` (#906): one progress line per live lead, read from the lead's own run folder.

PLAN_LEAD_PROGRESS = """# Plan

**Goal:** g

### T1 one
**Owns:** src/a.py, tests/test_a.py
**Tests:** fast

### T2 two
**Owns:** src/b.py, tests/test_b.py
**Tests:** fast

### T3 three
**Owns:** src/c.py, tests/test_c.py
**Tests:** fast
"""


def test_tasks_and_busy_workers(tmp_path):
    b, sd, w = lead(tmp_path, sent=1)
    (sd / "plan.md").write_text(PLAN_LEAD_PROGRESS, encoding="utf-8")
    (sd / "progress.md").write_text("- commit T1 abc1234 first\n", encoding="utf-8")
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W1": {"state": "busy", "task": "T2"}}}), encoding="utf-8")
    assert status.lead_progress("W4", w) == (
        f"lead W4 {b}: plan {sd}/plan.md (3 tasks); tasks: checkpointed 1: T1; running 1: T2 (W1); open 1: T3; "
        "workers busy 1; question: none")


def test_empty_run(tmp_path):
    b, sd, w = lead(tmp_path, state="ready")
    assert status.lead_progress("W4", w) == f"lead W4 {b}: plan: none yet; workers busy 0; question: none"


def test_open_question(tmp_path):
    b, sd, w = lead(tmp_path, sent=1)
    (sd / "question.json").write_text("{}", encoding="utf-8")
    assert status.lead_progress("W4", w).endswith(f"question: open {sd}/question.json")


def test_question_answered_is_none(tmp_path):
    b, sd, w = lead(tmp_path)
    q = sd / "question.json"
    q.write_text("{}", encoding="utf-8")
    old = time.time() - 100
    os.utime(q, (old, old))
    w["sent"] = int(time.time() * 1000)
    assert status.lead_progress("W4", w).endswith("question: none")


def test_corrupt_plan_never_raises(tmp_path, monkeypatch):
    b, sd, w = lead(tmp_path)
    (sd / "plan.md").write_text(PLAN_LEAD_PROGRESS, encoding="utf-8")
    from superlite.workflow import plan_tools

    def boom(path):
        raise plan_tools.PlanError("bad")
    monkeypatch.setattr(plan_tools.Plan, "load", staticmethod(boom))
    line = status.lead_progress("W4", w)
    assert f"plan {sd}/plan.md (unreadable)" in line
    assert "tasks:" not in line


def test_record_plan_fallback(tmp_path):
    b, sd, w = lead(tmp_path)
    p = tmp_path / "elsewhere.md"
    p.write_text(PLAN_LEAD_PROGRESS, encoding="utf-8")
    w["plan"] = str(p)
    assert f"plan {p} (3 tasks)" in status.lead_progress("W4", w)


def test_not_a_live_lead(tmp_path):
    b, sd, w = lead(tmp_path)
    assert status.lead_progress("W1", dict(w, role="implementer")) is None
    assert status.lead_progress("W4", dict(w, state="stopped")) is None
    assert status.lead_progress("W4", dict(w, lead_sd=str(tmp_path / "nope"))) is None


def test_unexpected_error_is_a_line(tmp_path, monkeypatch):
    b, sd, w = lead(tmp_path)

    def boom(sd):
        raise RuntimeError("x")
    monkeypatch.setattr(fleet_lead_view, "clean_state", boom)
    assert status.lead_progress("W4", w) == f"lead W4 {b}: progress unreadable (RuntimeError)"


# --- status_lead_titles_1384 ----------------------------------------------------------------------------------------
# `status.lead_plan`, `task_states`, `task_title_lines` and the review line (#1384).

REVIEW = "2 commits after the last final review (1a2b3c4)"
DESIGN = "# Design\n\nNo tasks here.\n"


def test_lead_plan_prefers_run_plan(tmp_path):
    wt, sd, w = lead_titles(tmp_path, spawn=plan_text("spawned"))
    own = write(sd / "plan.md", plan_text("own"))
    write(wt / "docs" / "plans" / "x.md", plan_text("later"))
    assert status.lead_plan(w) == own


def test_lead_plan_keeps_spawn_plan_with_tasks(tmp_path):
    wt, sd, w = lead_titles(tmp_path, spawn=plan_text("spawned"))
    write(wt / "docs" / "plans" / "x.md", plan_text("later"))
    assert status.lead_plan(w) == Path(w["plan"])


def test_lead_plan_follows_plan_written_after_spawn(tmp_path):
    wt, sd, w = lead_titles(tmp_path, spawn=DESIGN)
    write(wt / "docs" / "plans" / "w.md", plan_text("first"), age=50)
    new = write(wt / "docs" / "plans" / "x.md", plan_text("a", "b"))
    assert status.lead_plan(w) == new
    assert f"plan {new} (2 tasks)" in status.lead_progress("W4", w)


def test_lead_plan_finds_superpowers_plans(tmp_path):
    wt, sd, w = lead_titles(tmp_path, spawn=DESIGN)
    new = write(wt / "docs" / "superpowers" / "plans" / "x.md", plan_text("a"))
    assert status.lead_plan(w) == new


def test_lead_plan_ignores_older_plans(tmp_path):
    wt, sd, w = lead_titles(tmp_path, spawn=DESIGN)
    write(wt / "docs" / "plans" / "x.md", plan_text("a"), age=1000)
    write(wt / "docs" / "plans" / "notes.md", DESIGN)
    assert status.lead_plan(w) == Path(w["plan"])


def test_lead_plan_without_spawned_keeps_spawn_plan(tmp_path):
    wt, sd, w = lead_titles(tmp_path, spawn=DESIGN, spawned=False)
    write(wt / "docs" / "plans" / "x.md", plan_text("a"))
    assert status.lead_plan(w) == Path(w["plan"])


def test_lead_plan_skips_progress_and_report_files(tmp_path):
    wt, sd, w = lead_titles(tmp_path)
    for name in ("x.progress.md", "x.build-report.md", "x.review.md"):
        write(wt / "docs" / "plans" / name, plan_text("a"))
    assert status.lead_plan(w) is None


def test_task_states(tmp_path):
    (tmp_path / "progress.md").write_text("- commit T1 abc1234 first\n", encoding="utf-8")
    fleet = {"workers": {"W1": {"state": "busy", "task": "T2"}}}
    assert status.task_states(tmp_path, ["T1", "T2", "T3"], {"agents": []}, fleet) == {
        "T1": "checkpointed", "T2": "running (W1)", "T3": "open"}


def test_task_title_lines_numbers_titles(tmp_path):
    wt, sd, w = three(tmp_path)
    lines = status.task_title_lines("W4", w)
    assert "1/3 parser" in lines[0]
    assert lines == ["  1/3 parser (T1, checkpointed)", "  2/3 evaluator (T2, running (W1))", "  3/3 cli (T3, open)"]


def test_task_title_lines_empty_for_non_lead(tmp_path):
    wt, sd, w = three(tmp_path)
    assert status.task_title_lines("W2", {**w, "role": "implementer"}) == []
    assert status.task_title_lines("W2", {**w, "state": "stopped"}) == []
    (sd / "plan.md").unlink()
    assert status.task_title_lines("W4", w) == []


def test_lead_progress_names_commits_after_review(tmp_path, monkeypatch):
    wt, sd, w = three(tmp_path)
    monkeypatch.setattr(review_gap, "line", lambda d: REVIEW if Path(d) == sd else None)
    assert status.lead_progress("W4", w).endswith(f"question: none; {REVIEW}")


def test_overview_names_commits_after_review(tmp_path, monkeypatch):
    monkeypatch.setattr(review_gap, "line", lambda d: REVIEW)
    lines = status.overview(tmp_path, None)
    at = next(i for i, x in enumerate(lines) if x == REVIEW)
    assert lines[at - 1] == orchestrator.test_run_line(tmp_path)


def test_no_review_record_keeps_lines(tmp_path):
    wt, sd, w = three(tmp_path)
    assert status.lead_progress("W4", w).endswith("question: none")
    assert not any("final review" in x for x in status.overview(sd, None))


# --- status_plan_leads_1425 -----------------------------------------------------------------------------------------
# `status.lead_lines` (#1425): one line per running or stopped plan lead in `sl status` and after a compaction.

PLAN_LEADS = "# Plan\n\n**Goal:** g\n\n### T1 {}\n**Owns:** src/a.py\n**Tests:** fast\n"
UNCOLLECTED = " (its last turn was not collected)"


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    for k in [k for k in os.environ if k.startswith("SUPERLITE_")]:
        monkeypatch.delenv(k)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "me")


def lead_plan_leads(tmp_path, name, **extra):
    """A lead record with its worktree and spawn plan `docs/plans/<name>.md`."""
    wt = tmp_path / name
    (wt / ".superlite").mkdir(parents=True)
    plan = wt / "docs" / "plans" / f"{name}.md"
    plan.parent.mkdir(parents=True)
    plan.write_text(PLAN_LEADS.format(name), encoding="utf-8")
    w = {"agent": "lead", "role": "lead", "state": "stopped", "task": None, "last_task": f"lead-{name}", "worktree": str(wt),
         "lead_sd": str(wt / ".superlite"), "plan": str(plan), "sent": 5}
    w.update(extra)
    return {k: v for k, v in w.items() if v is not ...}


def main_run(tmp_path, workers, on=True):
    sd = tmp_path / "main" / ".superlite"
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"on": on, "workers": workers}), encoding="utf-8")
    return sd


def report(sd, wid, label, word="DONE"):
    p = sd / "fleet" / "reports" / f"{label}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"status": word, "id": wid, "label": label}), encoding="utf-8")
    return p


def two(tmp_path):
    sd = main_run(tmp_path, {"W1": lead_plan_leads(tmp_path, "a"), "W2": lead_plan_leads(tmp_path, "b")})
    return sd, report(sd, "W1", "lead-a"), report(sd, "W2", "lead-b", "BLOCKED")


def expected(tmp_path, pa, pb):
    return [f"lead W1 stopped: last status DONE; report {pa}; worktree {tmp_path}/a; plan docs/plans/a.md",
            f"lead W2 stopped: last status BLOCKED; report {pb}; worktree {tmp_path}/b; plan docs/plans/b.md"]


@pytest.mark.usefixtures("clean_env")
def test_two_stopped_leads_replace_the_empty_lines(tmp_path):
    sd, pa, pb = two(tmp_path)
    assert status.overview(sd, None) == [
        f"run: {sd}; owner: none",
        "orchestrator: not set (ungated)",
        "fleet: on; no workers; stopped: W1, W2",
        f"last test run: none in {sd}",
        *expected(tmp_path, pa, pb),
    ]


@pytest.mark.usefixtures("clean_env")
def test_sl_status_names_both_leads(tmp_path):
    sd, pa, pb = two(tmp_path)
    r = subprocess.run(["bash", str(SCRIPTS / "sl"), "status", "--plan", str(sd)], capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    out = r.stdout.splitlines()
    assert out[-2:] == expected(tmp_path, pa, pb)
    assert not any(x.startswith(("plan:", "budget:")) for x in out)


@pytest.mark.usefixtures("clean_env")
def test_compaction_names_both_leads(tmp_path):
    sd, pa, pb = two(tmp_path)
    text = compact_text.continuation(str(sd), "me")
    assert "\nlead W1 stopped: last status DONE; report " in text
    assert "\nlead W2 stopped: last status BLOCKED; report " in text
    assert "plan: none found" not in text and "budget:" not in text


@pytest.mark.usefixtures("clean_env")
def test_running_lead_without_a_report(tmp_path):
    w = lead_plan_leads(tmp_path, "a", state="busy", task="lead-a", last_task=...)
    sd = main_run(tmp_path, {"W1": w})
    lines = status.overview(sd, None)
    assert lines[-1] == f"lead W1 busy: last status none; report none; worktree {tmp_path}/a; plan docs/plans/a.md"
    assert not any(x.startswith(("plan:", "budget:", "after a crash:")) for x in lines)


@pytest.mark.usefixtures("clean_env")
def test_running_lead_shows_its_run_plan_and_last_status(tmp_path):
    w = lead_plan_leads(tmp_path, "a", state="busy", task="lead-a")
    run_plan = Path(w["lead_sd"]) / "plan.md"
    run_plan.write_text(PLAN_LEADS.format("own"), encoding="utf-8")
    sd = main_run(tmp_path, {"W1": w})
    p = report(sd, "W1", "lead-a", "NEEDS_DECISION")
    assert status.lead_line(sd, "W1", w) == (
        f"lead W1 busy: last status NEEDS_DECISION; report {p}; worktree {tmp_path}/a; plan .superlite/plan.md")


@pytest.mark.usefixtures("clean_env")
def test_stopped_lead_keeps_its_spawn_plan(tmp_path):
    w = lead_plan_leads(tmp_path, "a")
    (Path(w["lead_sd"]) / "plan.md").write_text(PLAN_LEADS.format("later"), encoding="utf-8")
    assert status.lead_line(main_run(tmp_path, {"W1": w}), "W1", w).endswith("; plan docs/plans/a.md")


@pytest.mark.usefixtures("clean_env")
def test_report_of_another_worker_is_not_shown(tmp_path):
    w = lead_plan_leads(tmp_path, "a")
    sd = main_run(tmp_path, {"W1": w})
    p = report(sd, "W9", "lead-a")
    assert status.last_report(sd, "W1", w) == ("none", None)
    assert "last status none; report none;" in status.lead_line(sd, "W1", w)
    assert status.last_report(sd, "W9", w) == ("DONE", p)


@pytest.mark.usefixtures("clean_env")
@pytest.mark.parametrize("text", ["{bad", "[]", '{"id": "W1"}', '{"id": "W1", "status": 5}'])
def test_broken_report_is_none(tmp_path, text):
    w = lead_plan_leads(tmp_path, "a")
    sd = main_run(tmp_path, {"W1": w})
    report(sd, "W1", "lead-a").write_text(text, encoding="utf-8")
    assert status.last_report(sd, "W1", w) == ("none", None)


@pytest.mark.usefixtures("clean_env")
def test_report_in_the_spawning_run(tmp_path):
    other = tmp_path / "other" / ".superlite"
    other.mkdir(parents=True)
    w = lead_plan_leads(tmp_path, "a", state_dir=str(other))
    sd = main_run(tmp_path, {"W1": w})
    p = report(other, "W1", "lead-a")  # written before the call: the plan's one-liner read it first
    assert status.last_report(sd, "W1", w) == ("DONE", p)


@pytest.mark.usefixtures("clean_env")
def test_dropped_and_dead_leads(tmp_path):
    w = lead_plan_leads(tmp_path, "a", last_task=..., dropped="lead-a", dropped_sent=5)
    sd = main_run(tmp_path, {"W1": w})
    assert f"lead W1 stopped: last status none{UNCOLLECTED}; report none; " in status.lead_line(sd, "W1", w)
    assert UNCOLLECTED not in status.lead_line(sd, "W1", {**w, "dropped_sent": 4})
    assert status.lead_line(sd, "W1", {**w, "dead": True}).startswith("lead W1 dead: ")


@pytest.mark.usefixtures("clean_env")
def test_gone_worktree_names_the_spawn_plan(tmp_path):
    w = lead_plan_leads(tmp_path, "a")
    sd = main_run(tmp_path, {"W1": w})
    p = report(sd, "W1", "lead-a")
    shutil.rmtree(tmp_path / "a")
    assert status.lead_line(sd, "W1", w) == (
        f"lead W1 stopped: last status DONE; report {p}; worktree {tmp_path}/a; plan docs/plans/a.md (gone)")


@pytest.mark.usefixtures("clean_env")
def test_brief_form_folder_is_no_plan(tmp_path):
    w = lead_plan_leads(tmp_path, "a")
    w["plan"] = w["worktree"]
    sd = main_run(tmp_path, {"W1": w})
    assert status.lead_line(sd, "W1", w).endswith("; plan none found")


@pytest.mark.usefixtures("clean_env")
def test_plan_outside_the_worktree_is_absolute(tmp_path):
    p = tmp_path / "elsewhere.md"
    p.write_text(PLAN_LEADS.format("x"), encoding="utf-8")
    w = lead_plan_leads(tmp_path, "a", plan=str(p))
    assert status.lead_line(main_run(tmp_path, {"W1": w}), "W1", w).endswith(f"; plan {p}")


@pytest.mark.usefixtures("clean_env")
def test_live_leads_first_then_newest_stopped(tmp_path):
    ws = {"W1": lead_plan_leads(tmp_path, "a", spawned=10), "W2": lead_plan_leads(tmp_path, "b", spawned=30), "W3": lead_plan_leads(tmp_path, "c", state="ready"),
          "W4": lead_plan_leads(tmp_path, "d", state="blocked", spawned=20), "W5": lead_plan_leads(tmp_path, "e", state="busy"), "W6": lead_plan_leads(tmp_path, "f", spawned="x")}
    lines = status.lead_lines(tmp_path, {"workers": ws})
    assert [x.split()[1] for x in lines] == ["W3", "W5", "W2", "W4", "W1", "W6"]


@pytest.mark.usefixtures("clean_env")
def test_only_plan_leads(tmp_path):
    batch = lead_plan_leads(tmp_path, "a", plan=...)
    other = {"role": "implementer", "state": "busy", "plan": "x"}
    sd = main_run(tmp_path, {"W1": batch, "W2": other})
    assert status.lead_lines(sd, {"workers": {"W1": batch, "W2": other}}) == []
    assert status.lead_lines(sd, {}) == []
    lines = status.overview(sd, None)
    assert "plan: none found (pass --plan <plan.md>)" in lines and "budget: no plan" in lines


@pytest.mark.usefixtures("clean_env")
def test_lead_lines_beside_a_backlog_and_an_own_plan(tmp_path):
    sd, pa, pb = two(tmp_path)
    plan = tmp_path / "main" / "own.md"
    plan.write_text(PLAN_LEADS.format("own"), encoding="utf-8")
    lines = status.overview(sd, plan)
    assert f"plan: {plan}: 1 tasks" in lines and any(x.startswith("budget:") for x in lines)
    assert lines[-2:] == expected(tmp_path, pa, pb)
    (sd / "backlog.json").write_text(json.dumps({"repo": "o/r", "batches": [{"id": "B1", "state": "running"}]}), encoding="utf-8")
    lines = status.overview(sd, None)
    assert any(x.startswith("backlog: 1 batches") for x in lines) and lines[-2:] == expected(tmp_path, pa, pb)


@pytest.mark.usefixtures("clean_env")
def test_lead_line_never_raises(tmp_path, monkeypatch):
    w = lead_plan_leads(tmp_path, "a")

    def boom(*a):
        raise RuntimeError("x")
    monkeypatch.setattr(status, "last_report", boom)
    assert status.lead_line(main_run(tmp_path, {"W1": w}), "W1", w) == "lead W1 stopped: unreadable (RuntimeError)"


@pytest.mark.usefixtures("clean_env")
def test_docs_name_the_lead_line():
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    assert "`lead Wn <state>: last status <status>; report <json>; worktree <path>; plan <path>`" in text and "(#1425)" in text


@pytest.mark.usefixtures("clean_env")
def test_report_label_is_last_task_before_task(tmp_path):
    w = lead_plan_leads(tmp_path, "a", state="busy", task="lead-b", last_task="lead-a")
    sd = main_run(tmp_path, {"W1": w})
    p = report(sd, "W1", "lead-a")
    assert status.last_report(sd, "W1", w) == ("DONE", p)


@pytest.mark.usefixtures("clean_env")
def test_stopped_lead_on_a_design_doc_shows_the_run_plan(tmp_path):
    w = lead_plan_leads(tmp_path, "a")
    Path(w["plan"]).write_text("# design, no tasks\n", encoding="utf-8")
    (Path(w["lead_sd"]) / "plan.md").write_text(PLAN_LEADS.format("own"), encoding="utf-8")
    assert status.lead_line(main_run(tmp_path, {"W1": w}), "W1", w).endswith("; plan .superlite/plan.md")


@pytest.mark.usefixtures("clean_env")
@pytest.mark.parametrize("state", ["starting", "blocked"])
def test_unstopped_lead_shows_the_run_plan(tmp_path, state):
    w = lead_plan_leads(tmp_path, "a", state=state)
    (Path(w["lead_sd"]) / "plan.md").write_text(PLAN_LEADS.format("own"), encoding="utf-8")
    assert status.lead_line(main_run(tmp_path, {"W1": w}), "W1", w).endswith("; plan .superlite/plan.md")


@pytest.mark.usefixtures("clean_env")
def test_missing_lead_sd_does_not_read_the_current_directory(tmp_path, monkeypatch):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    (cwd / "plan.md").write_text(PLAN_LEADS.format("cwd"), encoding="utf-8")
    monkeypatch.chdir(cwd)
    w = lead_plan_leads(tmp_path, "a", state="busy", lead_sd=...)
    assert status.lead_line(main_run(tmp_path, {"W1": w}), "W1", w).endswith("; plan docs/plans/a.md")


@pytest.mark.usefixtures("clean_env")
def test_plan_through_a_symlinked_worktree_is_relative(tmp_path):
    w = lead_plan_leads(tmp_path, "a")
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "a")
    w["plan"] = str(link / "docs" / "plans" / "a.md")
    assert status.lead_line(main_run(tmp_path, {"W1": w}), "W1", w).endswith("; plan docs/plans/a.md")


@pytest.mark.usefixtures("clean_env")
def test_resumed_lead_keeps_its_state_and_worktree_falls_back(tmp_path):
    w = lead_plan_leads(tmp_path, "a", state="ready", dead=True, worktree=...)
    sd = main_run(tmp_path, {"W1": w})
    assert status.lead_line(sd, "W1", w).startswith(f"lead W1 ready: last status none; report none; worktree {tmp_path}/a;")
    w2 = lead_plan_leads(tmp_path, "b", worktree=..., lead_sd=...)
    assert "; worktree none; " in status.lead_line(sd, "W1", w2)


@pytest.mark.usefixtures("clean_env")
def test_starting_lead_is_live_and_unspawned_sort_as_zero(tmp_path):
    ws = {"W1": lead_plan_leads(tmp_path, "a", spawned=5), "W2": lead_plan_leads(tmp_path, "b", state="starting"), "W3": lead_plan_leads(tmp_path, "c", spawned="x"),
          "W4": lead_plan_leads(tmp_path, "d", spawned=0)}
    lines = status.lead_lines(tmp_path, {"workers": ws})
    assert [x.split()[1] for x in lines] == ["W2", "W1", "W3", "W4"]
