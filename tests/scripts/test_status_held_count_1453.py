"""#1453: a lead's progress line counts held tasks per reason; `--task-ids` prints every id."""
import json

from helpers.fleet import fleet_io_world as world  # noqa: F401  (fixture)
from test_status_lead_progress_906 import lead
import fleet  # noqa: E402
import fleet_io as io  # noqa: E402
import fleet_waits  # noqa: E402
import status  # noqa: E402
from superlite.fleet import lead_view  # noqa: E402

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


def test_fleet_status_task_ids_flag(world, capsys, monkeypatch):  # noqa: F811
    _busy_lead(world)
    monkeypatch.chdir(world.proj)
    monkeypatch.setattr(fleet_waits, "suffixes", lambda sd, ws: {})
    # no herdr here: the lead stays busy
    from superlite.fleet import panes
    monkeypatch.setattr(panes, "agent_gone", lambda *a, **k: False)
    monkeypatch.setattr(fleet, "_ended_stop", lambda *a: None)
    assert fleet.main(["status", "--plan", str(world.sd)]) == 0
    assert HELD in capsys.readouterr().out
    assert fleet.main(["status", "--task-ids", "--plan", str(world.sd)]) == 0
    assert f"T100 ({B})" in capsys.readouterr().out


def test_fleet_wait_timeout_task_ids_flag(world, capsys, monkeypatch):  # noqa: F811
    _busy_lead(world)
    io.wait(world.sd, ["W1"], 5000)
    out = capsys.readouterr().out
    assert HELD in out and f"T100 ({B})" not in out
    io.wait(world.sd, ["W1"], 5000, task_ids=True)
    assert f"T100 ({B})" in capsys.readouterr().out
    monkeypatch.chdir(world.proj)
    assert io.main(["wait", "--timeout", "5000ms", "--task-ids", "--plan", str(world.sd), "W1"]) == 0
    assert f"T100 ({B})" in capsys.readouterr().out


def _keyword_only(wid, w, *, full=False):
    return f"fake {wid} full={full}"


def test_fleet_status_passes_full_by_keyword(world, capsys, monkeypatch):  # noqa: F811
    _busy_lead(world)
    monkeypatch.chdir(world.proj)
    monkeypatch.setattr(lead_view, "lead_progress", _keyword_only)
    monkeypatch.setattr(fleet_waits, "suffixes", lambda sd, ws: {})
    monkeypatch.setattr(fleet, "agent_gone", lambda name: False)
    monkeypatch.setattr(fleet, "_ended_stop", lambda *a: None)
    assert fleet.main(["status", "--task-ids", "--plan", str(world.sd)]) == 0
    assert "fake W1 full=True" in capsys.readouterr().out


def test_fleet_wait_passes_full_by_keyword(world, capsys, monkeypatch):  # noqa: F811
    _busy_lead(world)
    monkeypatch.setattr(lead_view, "lead_progress", _keyword_only)
    io.wait(world.sd, ["W1"], 5000, task_ids=True)
    assert "fake W1 full=True" in capsys.readouterr().out
