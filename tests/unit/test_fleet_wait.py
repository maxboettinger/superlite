"""Fleet wait, waits and background commands."""
import json
import os
import pytest
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from helpers import make_plan, SCRIPTS
from helpers.backlog import backlog_run_bk as bk, get, run, running
from helpers.fleet import FleetIoFakeHerdr as FakeHerdr, FakeHerdr as FakeHerdrBgRelease, fleet_io_world, io, world

from unit.backlog_support import doc, row_next, running as running_bg_release_hint, STOPPED, WAIT
from unit.fleet_support import (
    _sleep, _worker, assistant, at, env_plan_lead, FINDINGS, fleet_wait_wave as fleet, HOOK, NOTE, on, PAUSED,
    prompts, rec, REPORT, sent, setw, stop_wait_wave as stop, stop_at, stops, transcript, turn, user,
    worker_wait_bg as worker,
)
from unit.reporting_support import LEAD, transcript as transcript_bg_release

from superlite.backends import herdr as herdr_client
from superlite.backlog import run as backlog_run, state as backlog_state
from superlite.fleet import (
    cli as fleet_cli, io as fleet_io, lead as fleet_lead, lead_view as fleet_lead_view, panes as fleet_panes,
    placement as fleet_placement, state as fleet_state, waits as fleet_waits, wire as fleet_wire,
)
from superlite.reporting import status
from superlite.workflow import run_tests


# --- bg_commands_1704 -----------------------------------------------------------------------------------------------
# fleet_waits lists every background command of a pane (#1704).

COUNCIL = [
    (101, 100, 900, "claude"),
    (102, 101, 600, "/bin/zsh -c eval 'council run --stage plan'"),
    (103, 102, 590, "python3 council.py"),
    (104, 101, 30, "/bin/zsh -c eval 'sl run_tests --full'"),
    (105, 104, 29, "python3 run_tests.py"),
]


def test_bg_leaves_lists_each_shell():
    assert fleet_waits.bg_leaves(100, COUNCIL) == ["council run --stage plan", "sl run_tests --full"]


def test_bg_leaves_empty_without_shell():
    assert fleet_waits.bg_leaves(100, [(101, 100, 900, "claude")]) == []


def test_nested_shell_listed_once():
    procs = [
        (101, 100, 900, "claude"),
        (102, 101, 600, "/bin/zsh -c eval 'make all'"),
        (106, 102, 500, "/bin/zsh -c eval 'inner step'"),
    ]
    assert fleet_waits.bg_leaves(100, procs) == ["make all"]


def test_order_longest_first():
    procs = [
        (101, 100, 900, "claude"),
        (102, 101, 10, "/bin/zsh -c eval 'short one'"),
        (103, 101, 50, "/bin/zsh -c eval 'long one'"),
    ]
    assert fleet_waits.bg_leaves(100, procs) == ["long one", "short one"]


def test_bg_leaf_unchanged():
    assert fleet_waits.bg_leaf(100, COUNCIL) == "council run --stage plan"
    assert fleet_waits.bg_leaf(100, [(101, 100, 900, "claude")]) is None


def test_bg_commands_lists_pane_shells(monkeypatch):
    monkeypatch.setattr(fleet_waits.hc, "call", lambda argv: {"process_info": {"shell_pid": 100}})
    monkeypatch.setattr(fleet_waits.hc, "_pick", lambda out, key: out[key])
    monkeypatch.setattr(fleet_waits, "_ps", lambda: [(100, 1, 900, "-zsh")] + COUNCIL)
    assert fleet_waits.bg_commands("p1") == ["council run --stage plan", "sl run_tests --full"]


def test_bg_commands_failure_gives_empty(monkeypatch):
    def boom(argv):
        raise fleet_waits.hc.HerdrError("pane_not_found", "no pane")
    monkeypatch.setattr(fleet_waits.hc, "call", boom)
    assert fleet_waits.bg_commands("p1") == []


# --- bg_release_1409 ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,bg,st,age,want", [
    (REPORT, True, "idle", io.BG_MS, True),
    (REPORT, True, None, io.BG_MS + 1, True),
    (REPORT, True, "done", io.BG_MS + 1, True),
    (REPORT, True, "idle", io.BG_MS - 1, False),
    (REPORT, True, "working", io.BG_MS + 1, False),
    (PAUSED, True, "idle", io.BG_MS + 1, False),
    (REPORT, False, "idle", io.BG_MS + 1, False),
])
def test_bg_released_rule(tmp_path, text, bg, st, age, want):
    r = {"ev": "stop", "t": 2000, "transcript": transcript_bg_release(tmp_path, text), "last": "x", **({"bg": True} if bg else {})}
    assert io.bg_released(r, st, 2000 + age) is want


def test_bg_released_without_transcript_or_record():
    assert io.bg_released({"ev": "stop", "t": 0, "bg": True, "last": "Status: DONE"}, "idle", io.BG_MS * 2) is False
    assert io.bg_released(None, "idle", io.BG_MS) is False


def test_fleet_wait_uses_the_shared_rule(fleet_io_world, tmp_path, monkeypatch):  # a young bg stop the rule releases is collected
    turn(fleet_io_world, tmp_path, REPORT, bg=True); fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]
    monkeypatch.setattr(io, "bg_released", lambda rec, st, now: True)
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "transcript")] and worker(fleet_io_world)["state"] != "busy"


def lead_stop(bk, tmp_path, monkeypatch, age, pane):  # a bg stop of lead W1 with a complete report, AGE ms before now
    running(bk); bk.states["sl-m-W1"] = pane
    bk.stops["W1"] = {"t": 2000, "last": "Status: BLOCKED - tui red", "transcript": transcript_bg_release(tmp_path, LEAD), "bg": True}
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "report_text", io.report_text, raising=False)
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "READ_MS", io.READ_MS, raising=False)
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: 2000 + age)


def test_backlog_wait_releases_an_old_complete_bg_stop(bk, tmp_path, monkeypatch, capsys):
    lead_stop(bk, tmp_path, monkeypatch, io.BG_MS + 1000, "done")
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert out.startswith("B1 parked: Status: BLOCKED - tui red") and get(bk, "B1")["state"] == "parked"


def test_backlog_wait_holds_a_young_bg_stop(bk, tmp_path, monkeypatch, capsys):
    lead_stop(bk, tmp_path, monkeypatch, 3000, "done")
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "parked" not in out and get(bk, "B1")["state"] == "running" and not any(c[0] in ("text", "stop") for c in bk.calls)


def test_backlog_wait_holds_a_bg_stop_while_working(bk, tmp_path, monkeypatch, capsys):
    lead_stop(bk, tmp_path, monkeypatch, io.BG_MS + 1000, "working")
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert get(bk, "B1")["state"] == "running" and not any(c[0] in ("text", "stop") for c in bk.calls)


# --- bg_release_fleet_1415 ------------------------------------------------------------------------------------------
# fleet status and fleet report release a bg stop by fleet_io.bg_released: BG_MS old, json-valid report, pane not working (#1415).

NOW = 50_000_000


@pytest.fixture
def listing(monkeypatch):
    box = {"calls": 0, "states": {}, "err": None}

    def agent_states():
        box["calls"] += 1
        err = box["err"]
        if isinstance(err, BaseException):
            raise err
        return box["states"]
    monkeypatch.setattr(fleet_wire, "now_ms", lambda: NOW)
    monkeypatch.setattr(fleet_cli.hc, "agent_states", agent_states, raising=False)
    return box


def _busy(w, tmp_path, t, text=REPORT, wid="W4"):
    _worker(w.sd, wid, state="busy", task="T3", sent=1000)
    d = tmp_path / wid; d.mkdir(exist_ok=True)
    tr = transcript_bg_release(d, text)
    with (w.sd / "metrics.jsonl").open("a") as f:
        f.write(json.dumps({"ev": "stop", "t": t, "agent_id": wid, "bg": True, "transcript": tr, "last": "Status: DONE"}) + "\n")
    return tr


def _name(w, wid="W4"):
    return fleet_state.name_of(w.sd, wid, fleet_state.workers(w.sd)[wid])


def _status(w, capsys):
    fleet_cli.main(["status", "--plan", str(w.sd)])
    return capsys.readouterr().out


OLD = NOW - fleet_io.BG_MS - 1000


def test_status_shows_old_complete_bg_stop_reported(on, tmp_path, capsys, listing):
    _busy(on, tmp_path, OLD); listing["states"] = {_name(on): "idle"}
    assert "W4 reported " in _status(on, capsys)


def test_status_keeps_young_bg_stop_busy(on, tmp_path, capsys, listing):
    _busy(on, tmp_path, NOW - 3000)
    assert "W4 busy " in _status(on, capsys)
    assert listing["calls"] == 0


def test_status_keeps_old_bg_stop_busy_while_working(on, tmp_path, capsys, listing):
    _busy(on, tmp_path, OLD); listing["states"] = {_name(on): "working"}
    assert "W4 busy " in _status(on, capsys)


def test_status_old_bg_stop_unreachable_herdr_reported(on, tmp_path, capsys, listing):
    _busy(on, tmp_path, OLD); listing["err"] = fleet_cli.hc.HerdrError("unreachable", "x")
    assert "W4 reported " in _status(on, capsys)


def test_status_keeps_old_paused_bg_stop_busy(on, tmp_path, capsys, listing):
    _busy(on, tmp_path, OLD, PAUSED); listing["states"] = {_name(on): "idle"}
    assert "W4 busy " in _status(on, capsys)


def test_status_reads_one_listing_for_two_workers(on, tmp_path, capsys, listing):
    _busy(on, tmp_path, OLD); _busy(on, tmp_path, OLD, wid="W5")
    out = _status(on, capsys)
    assert "W4 reported " in out and "W5 reported " in out
    assert listing["calls"] == 1


def test_report_prints_old_complete_bg_stop(on, tmp_path, capsys, listing):
    tr = _busy(on, tmp_path, OLD); listing["states"] = {_name(on): "idle"}
    assert fleet_cli.main(["report", "W4", "--plan", str(on.sd)]) == 0
    cap = capsys.readouterr()
    assert cap.out.strip() == fleet_io.report_text(tr).strip()
    assert "turn ended, not collected" in cap.err


def test_report_refuses_young_bg_stop(on, tmp_path, capsys, listing):
    _busy(on, tmp_path, NOW - 3000)
    assert fleet_cli.main(["report", "W4", "--plan", str(on.sd)]) != 0
    assert "error: W4 is busy on T3; run sl fleet wait W4 first" in capsys.readouterr().err


# --- bg_release_hint_1415 -------------------------------------------------------------------------------------------

def hint(tmp_path, monkeypatch, age, pane="done", text=LEAD, error=None):  # (row next, herdr listing calls) for a bg lead stop AGE ms old
    stop = {"ev": "stop", "t": 2000, "agent_id": "W2", "bg": True, "transcript": transcript_bg_release(tmp_path, text), "last": "Status: BLOCKED - tui red"}
    (tmp_path / "metrics.jsonl").write_text(json.dumps(stop) + "\n", encoding="utf-8")
    calls = []

    def states():
        calls.append(1)
        if error:
            raise error
        return {"sl-m-W2": pane}

    monkeypatch.setattr(fleet_io, "now_ms", lambda: 2000 + age)
    monkeypatch.setattr(herdr_client, "agent_states", states)
    lines = backlog_state.status_lines(doc([running_bg_release_hint(lead="W2", since=1000, agent="sl-m-W2")]), sd=tmp_path)
    return row_next(lines), len(calls)


def test_hint_names_lead_with_old_complete_bg_stop(tmp_path, monkeypatch):
    assert hint(tmp_path, monkeypatch, fleet_io.BG_MS + 1000)[0] == STOPPED


def test_hint_skips_young_bg_stop(tmp_path, monkeypatch):
    assert hint(tmp_path, monkeypatch, 3000) == (WAIT, 0)


def test_hint_skips_old_bg_stop_while_working(tmp_path, monkeypatch):
    assert hint(tmp_path, monkeypatch, fleet_io.BG_MS + 1000, pane="working")[0] == WAIT


def test_hint_old_bg_stop_unreachable_herdr_stopped(tmp_path, monkeypatch):
    err = herdr_client.HerdrError("unreachable", "x")
    assert hint(tmp_path, monkeypatch, fleet_io.BG_MS + 1000, error=err)[0] == STOPPED


def test_hint_old_bg_stop_without_report_skipped(tmp_path, monkeypatch):
    assert hint(tmp_path, monkeypatch, fleet_io.BG_MS + 1000, text=PAUSED)[0] == WAIT


# --- fleet_timeout_1314 ---------------------------------------------------------------------------------------------
# A bare --timeout of 1000 to 59999 is refused: it meant 1.8 s for `1800` (#1314).

@pytest.mark.parametrize("v", ["1000", "1800", "59999"])
def test_bare_ambiguous_refused(v):
    with pytest.raises(ValueError) as e:
        io.parse_timeout(v)
    assert str(e.value) == f"--timeout {v} is ambiguous (a bare 1000 to 59999 is refused): write {v}s for {v} seconds or {int(v) * 1000} for the same in ms (#1314)"


def test_edges():
    for v, ms in [("999", 999000), ("60000", 60000), ("0", 0), ("1800s", 1800000), ("1800ms", 1800), ("30m", 1800000)]:
        assert io.parse_timeout(v) == ms


def test_wait_cli_refuses(fleet_io_world, capsys):
    assert io.main(["wait", "--timeout", "1800", "--plan", str(fleet_io_world.sd)]) == 2
    err = capsys.readouterr().err
    assert err == "error: " + "--timeout 1800 is ambiguous (a bare 1000 to 59999 is refused): write 1800s for 1800 seconds or 1800000 for the same in ms (#1314)" + "\n"
    assert fleet_io_world.fh.calls == [] if hasattr(fleet_io_world.fh, "calls") else True


# --- fleet_wait_bg_1180 ---------------------------------------------------------------------------------------------

LEFTOVERS = "> Uncommitted work. Do /commit-merge now?"


def report_json(world, rid="T3"):
    return json.loads((world.sd / "fleet" / "reports" / f"{rid}.json").read_text())


def test_waiting_bg_examples():
    assert io.waiting_bg({"ev": "stop", "t": 5, "bg": True}) is True
    assert io.waiting_bg({"ev": "stop", "t": 5}) is False
    assert io.waiting_bg(None) is False


def test_bg_stop_with_status_is_held(fleet_io_world, tmp_path, capsys):
    turn(fleet_io_world, tmp_path, PAUSED, bg=True); fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]
    capsys.readouterr(); n = len(prompts(fleet_io_world))  # the send's own prompt is not an ask
    assert io.wait(fleet_io_world.sd, ["W1"], 30000) == []
    out = capsys.readouterr().out
    assert out.count("W1 T3 IDLE-BG") == 1 and "TIMEOUT W1" in out and len(prompts(fleet_io_world)) == n
    assert not (fleet_io_world.sd / "fleet" / "reports" / "T3.md").exists() and worker(fleet_io_world)["state"] == "busy"


def test_bg_hold_ends_on_next_stop(fleet_io_world, tmp_path):
    s, tr, items = turn(fleet_io_world, tmp_path, PAUSED, bg=True); fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]
    assert io.wait(fleet_io_world.sd, ["W1"], 30000) == []
    base = s / 1000
    rec(tr, *items, at(NOTE, base + 60), at(assistant(REPORT), base + 61))
    with (fleet_io_world.sd / "metrics.jsonl").open("a") as f:
        f.write(json.dumps({"ev": "stop", "t": s + 61500, "agent_id": "W1", "type": "x", "transcript": str(tr), "last": "x"}) + "\n")
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [(r["id"], r["status"]) for r in out] == [("W1", "DONE")]


def test_bg_stop_without_status_not_asked(fleet_io_world, tmp_path, capsys):
    turn(fleet_io_world, tmp_path, "Build runs in the background.", bg=True); fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    capsys.readouterr(); n = len(prompts(fleet_io_world))
    assert io.wait(fleet_io_world.sd, ["W1"], 30000) == []
    assert "ASKED" not in capsys.readouterr().out and len(prompts(fleet_io_world)) == n


def test_bg_false_stop_unchanged(fleet_io_world, tmp_path):
    turn(fleet_io_world, tmp_path, REPORT, bg=False); fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]
    t0 = fleet_io_world.clock.t[0]
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["DONE"] and fleet_io_world.clock.t[0] == t0


def test_bg_blocked_pane_reported(fleet_io_world, tmp_path, capsys):
    turn(fleet_io_world, tmp_path, "Build runs in the background.", bg=True); fleet_io_world.fh.states = [{"sl-proj-w1": "blocked"}]
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["BLOCKED-UI"] and "IDLE-BG" not in capsys.readouterr().out


def test_bg_dead_agent(fleet_io_world, tmp_path, capsys):
    turn(fleet_io_world, tmp_path, "Build runs in the background.", bg=True); fleet_io_world.fh.states = [{}]; fleet_io_world.fh.gone.add("sl-proj-w1")
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["DEAD"] and "W1 T3 DEAD" in capsys.readouterr().out


def test_bg_unlisted_live_agent_probed_every_probe_ms(fleet_io_world, tmp_path):  # an unlisted agent herdr still knows stays held
    turn(fleet_io_world, tmp_path, PAUSED, bg=True); fleet_io_world.fh.states = [{}]
    assert io.wait(fleet_io_world.sd, ["W1"], 30000) == []
    assert sum(1 for c in fleet_io_world.fh.calls if c[0] == "agent_state") == 4 and worker(fleet_io_world)["state"] == "busy"


def test_stopped_bg_label(fleet_io_world):
    s = sent(fleet_io_world)
    renamed = lambda: fleet_io_world.fh.calls[-1][1][-1]
    assert io.stopped(fleet_io_world.sd, "W1", s + 10, bg=True) is True and renamed().endswith("W1 idle with background work")
    assert io.stopped(fleet_io_world.sd, "W1", s + 10) is True and renamed().endswith("W1 reported, waiting for coordinator")
    assert io.main(["stopped", "W1", "--sd", str(fleet_io_world.sd), "--t", str(s + 10), "--bg"]) == 0 and renamed().endswith("W1 idle with background work")


def lead(world, tmp_path, said="Waiting for main.", **extra):  # W1 as a busy lead whose turn ended SAID; returns (send ms, its question.json path)
    s = world.clock.t[0]; lead_sd = tmp_path / "b" / ".superlite"; lead_sd.mkdir(parents=True)
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W1"].update({"role": "lead", "lead_sd": str(lead_sd), "state": "busy", "task": "lead-b", "sent": s})
    (world.sd / "fleet.json").write_text(json.dumps(data))
    tr = tmp_path / "lead.jsonl"
    rec(tr, at(user("# lead brief"), s / 1000 + 0.1), at(assistant(said), s / 1000 + 1)); stops(world, tr, s + 1500, **extra)
    q = lead_sd / "question.json"; q.write_text(json.dumps({"question": "which?"}))
    world.fh.states = [{"sl-proj-w1": "done"}]
    return s, q


def test_lead_question_json_gives_needs_decision(fleet_io_world, tmp_path, capsys):
    s, q = lead(fleet_io_world, tmp_path)
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["NEEDS_DECISION"] and out[0]["question"] == str(q.resolve())
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("W1 lead-b "))
    assert line.startswith("W1 lead-b NEEDS_DECISION ") and line.endswith(f"question={q.resolve()}")
    j = report_json(fleet_io_world, "lead-b")
    assert j["status"] == "NEEDS_DECISION" and j["status_reported"] == "UNKNOWN"


def test_lead_old_question_json_stays_unknown(fleet_io_world, tmp_path, capsys):
    s, q = lead(fleet_io_world, tmp_path)
    old = s / 1000 - 60; os.utime(q, (old, old))
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["UNKNOWN"] and "question" not in out[0]
    assert "question=" not in capsys.readouterr().out and report_json(fleet_io_world, "lead-b")["status"] == "UNKNOWN"


def test_screen_branch_reads_transcript(fleet_io_world, tmp_path, capsys):
    s = sent(fleet_io_world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    rec(tr, at(user("# Task T3"), base + 0.5), at(assistant(REPORT), base + 2), at(assistant(LEFTOVERS), base + 3))
    stops(fleet_io_world, tr, s - 5000); fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]; fleet_io_world.fh.screen = "no status here\n"
    capsys.readouterr(); n = len(prompts(fleet_io_world))
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "transcript")] and report_json(fleet_io_world)["source"] == "transcript"
    assert "ASKED" not in capsys.readouterr().out and len(prompts(fleet_io_world)) == n


def test_screen_branch_old_turn_ignored(fleet_io_world, tmp_path, capsys):
    s = sent(fleet_io_world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    rec(tr, at(user("# Task T3"), base - 10), at(assistant(REPORT), base - 9))
    stops(fleet_io_world, tr, s - 5000); fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]; fleet_io_world.fh.screen = "no status here\n"
    capsys.readouterr(); n = len(prompts(fleet_io_world))
    assert io.wait(fleet_io_world.sd, ["W1"], 15000) == []
    assert "W1 T3 ASKED" in capsys.readouterr().out and len(prompts(fleet_io_world)) == n + 1


def test_bg_blocked_pane_with_status_reported(fleet_io_world, tmp_path):  # the paused text's status never hides the dialog
    turn(fleet_io_world, tmp_path, PAUSED, bg=True); fleet_io_world.fh.states = [{"sl-proj-w1": "blocked"}]
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["BLOCKED-UI"] and not (fleet_io_world.sd / "fleet" / "reports" / "T3.md").exists()


def test_bg_signed_out_stop_reported(fleet_io_world, tmp_path, capsys):  # a sign-in error is not background work to wait for
    err = "Not logged in · Please run /login"
    turn(fleet_io_world, tmp_path, err, bg=True, last=err); fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["BLOCKED-UI"] and "(signed out:" in capsys.readouterr().out


@pytest.mark.parametrize("said,reported", [("Waiting for main.", "UNKNOWN"), (PAUSED, "DONE_WITH_CONCERNS")])
def test_lead_bg_stop_with_question_reports_needs_decision(fleet_io_world, tmp_path, capsys, said, reported):
    s, q = lead(fleet_io_world, tmp_path, said, bg=True); fleet_io_world.fh.states = [{"sl-proj-w1": "working"}]
    t0 = fleet_io_world.clock.t[0]
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["NEEDS_DECISION"] and out[0]["question"] == str(q.resolve()) and fleet_io_world.clock.t[0] == t0
    printed = capsys.readouterr().out
    line = next(x for x in printed.splitlines() if x.startswith("W1 lead-b "))
    assert "IDLE-BG" not in printed and line.startswith("W1 lead-b NEEDS_DECISION ") and line.endswith(f"question={q.resolve()}")
    j = report_json(fleet_io_world, "lead-b")
    assert j["status"] == "NEEDS_DECISION" and j["status_reported"] == reported


def test_lead_bg_stop_with_old_question_is_held(fleet_io_world, tmp_path, capsys):
    s, q = lead(fleet_io_world, tmp_path, bg=True); fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]
    old = s / 1000 - 60; os.utime(q, (old, old))
    assert io.wait(fleet_io_world.sd, ["W1"], 30000) == []
    assert "W1 lead-b IDLE-BG" in capsys.readouterr().out and worker(fleet_io_world)["state"] == "busy"


def test_ended_stop_holds_bg(fleet_io_world, tmp_path, capsys, monkeypatch):
    from superlite.fleet import cli as fleet
    s, tr, items = turn(fleet_io_world, tmp_path, PAUSED, bg=True); fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]
    w = worker(fleet_io_world)
    assert fleet._ended_stop(fleet_io_world.sd, "W1", w) is None
    capsys.readouterr()
    assert fleet.main(["report", "W1", "--plan", str(fleet_io_world.plan)]) == 1
    assert "is busy" in capsys.readouterr().err
    monkeypatch.setattr(fleet_panes, "agent_gone", lambda *a, **k: False)
    monkeypatch.setattr(fleet, "_follow", lambda *a, **k: None)
    fleet.main(["status", "--plan", str(fleet_io_world.plan)])
    out = capsys.readouterr().out
    assert "W1 busy" in out and "reported" not in out


def test_ended_stop_bg_lead_question_is_answer(fleet_io_world, tmp_path):
    from superlite.fleet import cli as fleet
    s, q = lead(fleet_io_world, tmp_path, bg=True)
    got = fleet._ended_stop(fleet_io_world.sd, "W1", worker(fleet_io_world))
    assert got is not None and got["bg"] is True


def test_ended_stop_next_plain_stop_counts(fleet_io_world, tmp_path):
    from superlite.fleet import cli as fleet
    s, tr, items = turn(fleet_io_world, tmp_path, PAUSED, bg=True)
    with (fleet_io_world.sd / "metrics.jsonl").open("a") as f:
        f.write(json.dumps({"ev": "stop", "t": s + 2500, "agent_id": "W1", "type": "x", "transcript": str(tr), "last": "x"}) + "\n")
    got = fleet._ended_stop(fleet_io_world.sd, "W1", worker(fleet_io_world))
    assert got is not None and got["t"] == s + 2500 and "bg" not in got


def bg_turn(world, tmp_path, text, age_ms):  # a bg stop record AGE_MS before now
    s, tr, items = turn(world, tmp_path, text, bg=True); world.fh.states = [{"sl-proj-w1": "idle"}]
    world.clock.t[0] = s + 1500 + age_ms
    return s


def test_bg_complete_report_collected_after_bg_ms(fleet_io_world, tmp_path):
    bg_turn(fleet_io_world, tmp_path, REPORT, io.BG_MS + 1000)
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "transcript")] and worker(fleet_io_world)["state"] != "busy"


def test_bg_complete_report_held_before_bg_ms(fleet_io_world, tmp_path, capsys):
    bg_turn(fleet_io_world, tmp_path, REPORT, 1000)
    assert io.wait(fleet_io_world.sd, ["W1"], 30000) == []
    out = capsys.readouterr().out
    assert out.count("W1 T3 IDLE-BG") == 1 and "TIMEOUT W1" in out


def test_bg_status_without_json_held(fleet_io_world, tmp_path, capsys):
    bg_turn(fleet_io_world, tmp_path, PAUSED, io.BG_MS + 1000)
    assert io.wait(fleet_io_world.sd, ["W1"], 30000) == []
    assert "W1 T3 IDLE-BG" in capsys.readouterr().out and worker(fleet_io_world)["state"] == "busy"


def test_idle_bg_line_names_command(fleet_io_world, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(io, "_bg_command", lambda *a: "cat > notes.txt")
    bg_turn(fleet_io_world, tmp_path, PAUSED, 1000)
    io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert "W1 T3 IDLE-BG (its turn ended while its own background work runs: cat > notes.txt; waiting for that work's notification, or 5 min for a complete report)\n" in capsys.readouterr().out


def test_idle_bg_line_without_command(fleet_io_world, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(io, "_bg_command", lambda *a: None)
    bg_turn(fleet_io_world, tmp_path, PAUSED, 1000)
    io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert "W1 T3 IDLE-BG (its turn ended while its own background work runs; waiting for that work's notification, or 5 min for a complete report)\n" in capsys.readouterr().out


def test_bg_complete_report_held_while_working(fleet_io_world, tmp_path):  # Herdr shows the notification turn running: no collection
    bg_turn(fleet_io_world, tmp_path, REPORT, io.BG_MS + 1000); fleet_io_world.fh.states = [{"sl-proj-w1": "working"}]
    assert io.wait(fleet_io_world.sd, ["W1"], 30000) == [] and worker(fleet_io_world)["state"] == "busy"


# --- fleet_wait_brief_paths_1220 ------------------------------------------------------------------------------------
# #1220: the lead spawn hint names a background unlimited wait; a TIMEOUT that still waits on a lead prints the lead's progress line.

PROG = "lead {} X: plan: none yet; workers busy 0; question: none"


def _setup(world, lead=True):
    wt = world.proj.parent / "wt"
    (wt / ".superlite").mkdir(parents=True)
    fj = world.sd / "fleet.json"
    data = json.loads(fj.read_text())
    for wid in ("W1", "W2"):
        data["workers"][wid].update(state="busy", task="T3" if wid == "W1" else "T4")
    if lead:
        data["workers"]["W1"].update(role="lead", lead_sd=str(wt / ".superlite"), worktree=str(wt), task=None)
    fj.write_text(json.dumps(data))
    return wt


def test_lead_hint_names_a_background_unlimited_wait(env_plan_lead, capsys):  # noqa: F811
    assert fleet_lead.start_plan_lead(env_plan_lead.sd, str(env_plan_lead.plan)) == (0, "W2")
    assert ("wait: sl fleet wait W2 --timeout 0 as a background command (no time limit; returns at DONE, NEEDS_DECISION or BLOCKED); "
            "answer: sl fleet send W2 --text T") in capsys.readouterr().out


def test_timeout_prints_each_pending_leads_progress(fleet_io_world, capsys, monkeypatch):  # noqa: F811
    _setup(fleet_io_world)
    monkeypatch.setattr(fleet_lead_view, "lead_progress", lambda wid, w, full=False: PROG.format(wid) if w.get("role") == "lead" else None)
    fleet_io.wait(fleet_io_world.sd, None, 5000)
    assert capsys.readouterr().out.splitlines()[-2:] == ["TIMEOUT W1 W2", PROG.format("W1")]


def test_timeout_uses_the_real_lead_progress(fleet_io_world, capsys):  # noqa: F811
    wt = _setup(fleet_io_world)
    fleet_io.wait(fleet_io_world.sd, ["W1"], 5000)
    assert capsys.readouterr().out.splitlines()[-1] == f"lead W1 {wt}: plan: none yet; workers busy 0; question: none"


def test_timeout_without_a_lead_is_unchanged(fleet_io_world, capsys):  # noqa: F811
    _setup(fleet_io_world, lead=False)
    fleet_io.wait(fleet_io_world.sd, ["W2"], 5000)
    assert capsys.readouterr().out.splitlines()[-1] == "TIMEOUT W2"


def test_progress_error_drops_only_that_line(fleet_io_world, capsys, monkeypatch):  # noqa: F811
    _setup(fleet_io_world)
    def boom(wid, w, full=False): raise OSError("gone")
    monkeypatch.setattr(fleet_lead_view, "lead_progress", boom)
    assert fleet_io.wait(fleet_io_world.sd, ["W1"], 5000) == []
    assert capsys.readouterr().out.splitlines()[-1] == "TIMEOUT W1"


def test_busy_line_has_no_progress(fleet_io_world, capsys, monkeypatch):  # noqa: F811
    _setup(fleet_io_world)
    monkeypatch.setattr(fleet_lead_view, "lead_progress", lambda wid, w, full=False: PROG.format(wid))
    fleet_io_world.fh.states = [{"sl-proj-w1": "working", "sl-proj-w2": "done"}]
    (fleet_io_world.sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": 3_000_000, "agent_id": "W2", "type": "x", "transcript": "", "last": "Status: DONE"}) + "\n")
    fleet_io.wait(fleet_io_world.sd, ["W1", "W2"], 5000, any_=True)
    out = capsys.readouterr().out
    assert "BUSY W1" in out and "lead " not in out.replace("BUSY", "").split("BUSY")[0] and "lead W1 X" not in out


# --- fleet_wait_nocap_673 -------------------------------------------------------------------------------------------

def _stop(world, tmp_path, wid, at, text="Status: DONE\nFiles: a.py"):
    tr = tmp_path / f"{wid}.jsonl"; rec(tr, user("task"), assistant(text))
    with (world.sd / "metrics.jsonl").open("a") as f:
        f.write(json.dumps({"ev": "stop", "t": at, "agent_id": wid, "type": "x", "transcript": str(tr), "last": text}) + "\n")


def test_wait_zero_timeout_never_times_out(fleet_io_world, tmp_path, capsys):
    io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); start = fleet_io_world.clock.t[0]
    t = [start]
    def clock():
        t[0] += 600_000  # ten minutes per read
        if t[0] - start > 3_600_000 and not (fleet_io_world.sd / "metrics.jsonl").exists():
            _stop(fleet_io_world, tmp_path, "W1", start + 10)
            fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
        return t[0]
    out = io.wait(fleet_io_world.sd, ["W1"], 0, poll_s=0, clock=clock)
    assert out and out[0]["status"] == "DONE" and "TIMEOUT" not in capsys.readouterr().out and t[0] - start > 3_600_000


def test_wait_any_zero_timeout_ends_on_first_report(fleet_io_world, tmp_path, capsys):
    io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); io.send(fleet_io_world.sd, fleet_io_world.plan, "W2", ["T4"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]
    _stop(fleet_io_world, tmp_path, "W1", sent + 10)
    fleet_io_world.fh.states = [{"sl-proj-w1": "done", "sl-proj-w2": "working"}]
    out = io.wait(fleet_io_world.sd, ["W1", "W2"], 0, poll_s=0, any_=True)
    text = capsys.readouterr().out
    assert len(out) == 1 and "BUSY W2" in text and "TIMEOUT" not in text


def test_parse_zero_forms():
    assert io.parse_timeout("0") == io.parse_timeout("0s") == io.parse_timeout("0m") == 0


def test_cli_zero_timeout_note(fleet_io_world, capsys):
    assert io.main(["wait", "--timeout", "0", "--plan", str(fleet_io_world.sd)]) == 0
    err = capsys.readouterr().err
    assert "--timeout 0 waits without a limit" in err and "background command" in err


def test_nonzero_timeout_unchanged(fleet_io_world, capsys):
    io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    fleet_io_world.fh.states = [{"sl-proj-w1": "working"}]
    assert io.wait(fleet_io_world.sd, ["W1"], 1500, poll_s=1) == []
    assert "TIMEOUT W1" in capsys.readouterr().out


# --- fleet_wait_nothing_1569 ----------------------------------------------------------------------------------------

NOTHING = "nothing to wait for in {}: no busy worker of this run"


def put(sd, workers):
    data = json.loads((sd / "fleet.json").read_text())
    data["workers"] = workers
    (sd / "fleet.json").write_text(json.dumps(data))


def run_wait_nothing(args, capsys):
    rc = io.main(["wait", *args])
    return rc, capsys.readouterr().out.splitlines()


def test_empty_run_says_why(fleet_io_world, capsys):
    put(fleet_io_world.sd, {})
    assert run_wait_nothing(["--wave", "--timeout", "5s", "--plan", str(fleet_io_world.sd)], capsys) == (0, [NOTHING.format(fleet_io_world.sd)])


def test_dead_lead_named(fleet_io_world, capsys):
    put(fleet_io_world.sd, {"W1": {"name": "sl-proj-w1", "role": "lead", "state": "stopped", "dead": True, "was": "busy", "last_task": "B12"}})
    rc, out = run_wait_nothing(["--wave", "--timeout", "5s", "--plan", str(fleet_io_world.sd)], capsys)
    assert rc == 0 and out == [NOTHING.format(fleet_io_world.sd), f"W1 is dead (was busy with B12): sl fleet restore --plan {fleet_io_world.sd} relaunches it"]


def test_busy_elsewhere_named(fleet_io_world, tmp_path, capsys):
    other = tmp_path / "other" / ".superlite"
    put(fleet_io_world.sd, {"W2": {"name": "sl-proj-w2", "state": "busy", "launch": {"env": {"SUPERLITE_STATE_DIR": str(other)}}}})
    rc, out = run_wait_nothing(["--wave", "--timeout", "5s", "--plan", str(fleet_io_world.sd)], capsys)
    assert rc == 0 and out == [NOTHING.format(fleet_io_world.sd), f"W2 is busy in run {other}: wait with --plan {other}"]


def test_pending_no_line(fleet_io_world, capsys):
    put(fleet_io_world.sd, {"W2": {"name": "sl-proj-w2", "pane_id": "w6:p2", "state": "busy", "task": "T3", "sent": 1, "started": 1000}})
    assert io.idle_lines(fleet_io_world.sd) == []
    fleet_io_world.fh.states = [{"sl-proj-w2": "working"}]
    rc, out = run_wait_nothing(["--wave", "--timeout", "5s", "--plan", str(fleet_io_world.sd)], capsys)
    assert not any("nothing to wait for" in x for x in out)


def test_two_runs_prefixed(fleet_io_world, tmp_path, capsys):
    put(fleet_io_world.sd, {})
    sd2 = tmp_path / "p2" / ".superlite"; (sd2 / "fleet").mkdir(parents=True)
    (sd2 / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}))
    rc, out = run_wait_nothing(["--wave", "--timeout", "5s", "--plan", str(fleet_io_world.sd), "--plan", str(sd2)], capsys)
    assert rc == 0 and out == [f"{fleet_io_world.sd}: {NOTHING.format(fleet_io_world.sd)}", f"{sd2}: {NOTHING.format(sd2)}"]


def test_explicit_ids_unchanged(fleet_io_world, capsys):
    rc, out = run_wait_nothing(["--timeout", "5s", "--plan", str(fleet_io_world.sd), "W1"], capsys)
    assert not any("nothing to wait for" in x for x in out)


def test_tests_flag_unchanged(fleet_io_world, tmp_path, capsys):
    put(fleet_io_world.sd, {})
    summary = tmp_path / "s.json"; summary.write_text(json.dumps({"passed": 1, "failed": 0}))
    rc, out = run_wait_nothing(["--timeout", "5s", "--plan", str(fleet_io_world.sd), "--tests", str(summary)], capsys)
    assert not any("nothing to wait for" in x for x in out)


def test_wait_runs_itself_says_why(fleet_io_world, capsys):
    put(fleet_io_world.sd, {})
    assert io.wait_runs([fleet_io_world.sd], None, 5000, wave=True) == []
    assert capsys.readouterr().out.splitlines() == [NOTHING.format(fleet_io_world.sd)]


def test_dead_worker_of_other_run_not_named(fleet_io_world, tmp_path, capsys):
    other = tmp_path / "other" / ".superlite"
    dead = {"state": "stopped", "dead": True, "was": "busy", "last_task": "B12"}
    put(fleet_io_world.sd, {"W1": {"name": "sl-proj-w1", **dead}, "W2": {"name": "sl-proj-w2", **dead, "launch": {"env": {"SUPERLITE_STATE_DIR": str(other)}}}})
    rc, out = run_wait_nothing(["--wave", "--timeout", "5s", "--plan", str(fleet_io_world.sd)], capsys)
    assert rc == 0 and out == [NOTHING.format(fleet_io_world.sd), f"W1 is dead (was busy with B12): sl fleet restore --plan {fleet_io_world.sd} relaunches it"]


# --- fleet_wait_once_578 --------------------------------------------------------------------------------------------

def stop_wait_once(w, wid, tr, t):
    with open(w.sd / "metrics.jsonl", "a") as f:
        f.write(json.dumps({"ev": "stop", "t": t, "agent_id": wid, "type": "x", "transcript": str(tr), "last": ""}) + "\n")


def fj(w): return json.loads((w.sd / "fleet.json").read_text())["workers"]


def busy_done(w, tmp_path, wid="W1", task="T3"):
    fleet_io.send(w.sd, w.plan, wid, [task], "/sl/sl", "/sl"); sent = w.clock.t[0]
    tr = tmp_path / f"{wid}.jsonl"; transcript(tr, "Status: DONE")
    stop_wait_once(w, wid, tr, sent + 10)
    return sent


def test_parse_timeout_units():
    for v, ms in [("540000", 540000), ("580", 580000), ("580s", 580000), ("9m", 540000), ("1500ms", 1500), ("0", 0)]:
        assert fleet_io.parse_timeout(v) == ms
    for v in ["abc", "-5", "5h", "", "1000", "59999"]:
        with pytest.raises(ValueError):
            fleet_io.parse_timeout(v)


def test_cli_small_timeout_reads_seconds(fleet_io_world, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(fleet_io, "wait", lambda sd, ids, t, *a, **k: seen.append(t))
    assert fleet_io.main(["wait", "--timeout", "580"]) == 0
    assert seen == [580000] and "--timeout 580 read as 580 s" in capsys.readouterr().err
    assert fleet_io.main(["wait", "--timeout", "540000"]) == 0
    assert seen[-1] == 540000 and capsys.readouterr().err == ""


def test_cli_bad_timeout_exits_2(fleet_io_world, capsys):
    assert fleet_io.main(["wait", "--timeout", "abc"]) == 2
    assert capsys.readouterr().err.startswith("error: --timeout abc")


def test_claim_once(fleet_io_world):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); s = fleet_io_world.clock.t[0]
    assert fleet_io.claim(fleet_io_world.sd, "W1", s) is True
    assert fleet_io.claim(fleet_io_world.sd, "W1", s) is False
    assert fj(fleet_io_world)["W1"]["collected"] == s
    assert fleet_io.claim(fleet_io_world.sd, "W1", s + 1) is False
    assert fleet_io.claim(fleet_io_world.sd, "W2", s) is False  # ready
    assert fleet_io.claim(fleet_io_world.sd, "W9", s) is False  # unknown


def test_concurrent_finish_reports_once(fleet_io_world, tmp_path, capsys):
    s = busy_done(fleet_io_world, tmp_path); fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    assert fleet_io.claim(fleet_io_world.sd, "W1", s) is True  # another wait got it first
    assert fleet_io.wait(fleet_io_world.sd, ["W1"], 5000) == []
    out = capsys.readouterr().out
    assert "W1 T3 already collected" in out and "W1 T3 DONE" not in out
    assert not (fleet_io_world.sd / "fleet" / "reports" / "T3.json").exists()


def test_second_wait_returns_nothing_new(fleet_io_world, tmp_path, capsys):
    busy_done(fleet_io_world, tmp_path); fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    assert len(fleet_io.wait(fleet_io_world.sd, ["W1"], 5000)) == 1
    assert "W1 T3 DONE" in capsys.readouterr().out
    assert fleet_io.wait(fleet_io_world.sd, ["W1"], 5000) == []
    assert f"W1 T3 already collected: {fleet_io_world.sd}/fleet/reports/T3.json" in capsys.readouterr().out


def test_worker_collected_mid_wait_leaves_pending(fleet_io_world, tmp_path, capsys, monkeypatch):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W2", ["T4"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]
    tr = tmp_path / "w2.jsonl"; transcript(tr, "Status: DONE")
    fleet_io_world.fh.states = [{"sl-proj-w1": "working", "sl-proj-w2": "working"}]
    calls = []
    def fake_sleep(s):
        calls.append(s)
        fleet_io_world.clock.t[0] += int(s * 1000)
        if len(calls) == 1:
            fleet_io._ready(fleet_io_world.sd, "W1", "T3")  # another process collected W1
            stop_wait_once(fleet_io_world, "W2", tr, sent + 10); fleet_io_world.fh.states = [{"sl-proj-w1": "idle", "sl-proj-w2": "done"}]
    monkeypatch.setattr(fleet_wire, "sleep", fake_sleep)
    out = fleet_io.wait(fleet_io_world.sd, ["W1", "W2"], 60000)
    text = capsys.readouterr().out
    assert [r["id"] for r in out] == ["W2"] and "W1 T3 already collected" in text and "W2 T4 DONE" in text


def test_wait_any_busy_line_names_finisher(fleet_io_world, tmp_path, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W2", ["T4"], "/sl/sl", "/sl"); busy_done(fleet_io_world, tmp_path)
    fleet_io_world.fh.states = [{"sl-proj-w1": "done", "sl-proj-w2": "working"}]
    fleet_io.wait(fleet_io_world.sd, None, 60000, any_=True)
    assert capsys.readouterr().out.strip().splitlines()[-1] == f"BUSY W2 (reported: W1 {fleet_io_world.sd}/fleet/reports/T3.json)"


def test_timeout_line_names_finishers(fleet_io_world, tmp_path, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W2", ["T4"], "/sl/sl", "/sl"); busy_done(fleet_io_world, tmp_path)
    fleet_io_world.fh.states = [{"sl-proj-w1": "done", "sl-proj-w2": "working"}]
    fleet_io.wait(fleet_io_world.sd, None, 5000)
    assert capsys.readouterr().out.strip().splitlines()[-1] == f"TIMEOUT W2 (reported: W1 {fleet_io_world.sd}/fleet/reports/T3.json)"
    fleet_io_world.fh.states = [{"sl-proj-w2": "working"}]
    fleet_io.wait(fleet_io_world.sd, ["W2"], 5000)
    assert capsys.readouterr().out.strip().splitlines()[-1] == "TIMEOUT W2"


def test_blocked_then_answered_report_is_taken(fleet_io_world, tmp_path, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]
    fleet_io_world.fh.states = [{"sl-proj-w1": "blocked"}]
    assert fleet_io.wait(fleet_io_world.sd, ["W1"], 5000)[0]["status"] == "BLOCKED-UI"
    assert fj(fleet_io_world)["W1"]["state"] == "blocked"; capsys.readouterr()
    tr = tmp_path / "W1.jsonl"; transcript(tr, "Status: DONE")
    stop_wait_once(fleet_io_world, "W1", tr, sent + 10); fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    out = fleet_io.wait(fleet_io_world.sd, ["W1"], 5000)
    o = capsys.readouterr().out
    assert len(out) == 1 and out[0]["status"] == "DONE" and "already collected" not in o and "W1 T3 DONE" in o
    assert (fleet_io_world.sd / "fleet" / "reports" / "T3.json").exists()


# --- fleet_wait_pid_1385 --------------------------------------------------------------------------------------------

LINE = "exited (exit code unknown: fleet wait is not its parent; read its output)"


@pytest.fixture
def cli(fleet_io_world, monkeypatch):  # main() on the fake world's run folder
    monkeypatch.setattr(io.state, "resolve", lambda *a, **k: fleet_io_world.sd)
    return lambda *args: io.main(["wait", *args])


def real_time(monkeypatch):
    monkeypatch.setattr(fleet_wire, "sleep", time.sleep)
    monkeypatch.setattr(fleet_wire, "now_ms", lambda: int(time.time() * 1000))


def gone_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"]); p.wait()
    return p.pid


@pytest.mark.usefixtures("_sleep")
def test_pid_exits(fleet_io_world, cli, monkeypatch, capsys):
    real_time(monkeypatch)
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.5)"])
    threading.Thread(target=p.wait, daemon=True).start()
    start = time.monotonic()
    assert cli("--pid", str(p.pid), "--timeout", "30s", "--poll", "0.1") == 0
    assert time.monotonic() - start < 10
    assert capsys.readouterr().out.splitlines() == [f"pid {p.pid} {LINE}"]


@pytest.mark.usefixtures("_sleep")
def test_pid_gone(fleet_io_world, cli, capsys):
    pid = gone_pid()
    assert cli("--pid", str(pid), "--timeout", "30s") == 0
    assert capsys.readouterr().out.splitlines() == [f"pid {pid} {LINE}"]
    assert fleet_io_world.clock.t[0] == 2_000_000  # no poll slept


def assert_refused(cli, monkeypatch, capsys, value):
    monkeypatch.setattr(io, "wait", lambda *a, **k: pytest.fail("waited"))
    assert cli("--pid", str(os.getpid()), f"--pid={value}") == 2
    assert "error: --pid takes a process id above 0" in capsys.readouterr().err


@pytest.mark.usefixtures("_sleep")
def test_pid_zero_refused(fleet_io_world, cli, monkeypatch, capsys):
    assert_refused(cli, monkeypatch, capsys, "0")


@pytest.mark.usefixtures("_sleep")
def test_pid_negative_refused(fleet_io_world, cli, monkeypatch, capsys):
    assert_refused(cli, monkeypatch, capsys, "-5")


@pytest.mark.usefixtures("_sleep")
def test_pid_refused_on_windows(fleet_io_world, cli, monkeypatch, capsys):
    monkeypatch.setattr(io, "wait", lambda *a, **k: pytest.fail("waited"))
    monkeypatch.setattr(io, "_posix", lambda: False)
    assert cli("--pid", "4242") == 2
    assert "error: --pid needs a POSIX system" in capsys.readouterr().err


@pytest.mark.usefixtures("_sleep")
def test_pid_timeout_lists(fleet_io_world, capsys):
    pid = os.getpid()
    assert io.wait(fleet_io_world.sd, None, 5000, pids=[pid]) == []
    assert capsys.readouterr().out.strip().splitlines()[-1] == f"TIMEOUT pid:{pid}"


@pytest.mark.usefixtures("_sleep")
def test_pid_wave_busy(fleet_io_world, tmp_path, monkeypatch, capsys):
    fleet(fleet_io_world, 2)
    stop(fleet_io_world, tmp_path, "W1", 10, "Status: BLOCKED - stuck"); stop(fleet_io_world, tmp_path, "W2", 20, "Status: DONE")
    alive = [True]
    from superlite.testing import full_queue
    monkeypatch.setattr(full_queue, "pid_alive", lambda p: alive[0])
    capsys.readouterr()
    assert [r["id"] for r in io.wait(fleet_io_world.sd, None, 600000, wave=True, pids=[4242])] == ["W1"]
    assert "BUSY W2 pid:4242 (reported: W1 " in capsys.readouterr().out
    fleet_io_world.todo.append((30, lambda: alive.__setitem__(0, False)))
    out = io.wait(fleet_io_world.sd, None, 600000, wave=True, pids=[4242])
    assert [(r["id"], r["status"]) for r in out] == [("W2", "DONE"), ("pid", "EXITED")]
    o = capsys.readouterr().out
    assert o.count(f"pid 4242 {LINE}") == 1 and "BUSY" not in o
    assert out[1]["task"] == "pid:4242" and not io.wave_failure(out[1])


@pytest.mark.usefixtures("_sleep")
def test_pid_any(fleet_io_world, tmp_path, capsys):
    fleet(fleet_io_world, 1)
    pid = gone_pid()
    out = io.wait(fleet_io_world.sd, None, 600000, any_=True, pids=[pid])
    assert [r["task"] for r in out] == [f"pid:{pid}"]
    assert f"BUSY W1 (reported: pid:{pid})" in capsys.readouterr().out.splitlines()  # the finisher is named


@pytest.mark.usefixtures("_sleep")
def test_help_names_pid(fleet_io_world, capsys):  # world: the run folder is a temporary one
    from superlite.fleet import cli as fleet
    for argv in (["wait", "--help"], ["--help"]):
        with pytest.raises(SystemExit) as e:
            fleet.main(argv)
        assert e.value.code == 0
        assert "--pid" in capsys.readouterr().out


# --- fleet_wait_report_1366 -----------------------------------------------------------------------------------------

def test_idle_status_screen_reads_transcript_first(fleet_io_world, tmp_path, capsys):
    s = sent(fleet_io_world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    compact = {"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": "This session is being continued ..."}}
    rec(tr, at(user("# Task T3"), base + 0.1), at(compact, base + 0.5), at(assistant(REPORT), base + 1))
    stops(fleet_io_world, tr, s - 5000); fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]; fleet_io_world.fh.screen = "Status: DONE\n"
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "transcript")]
    assert (fleet_io_world.sd / "fleet" / "reports" / "T3.md").read_text() == io.report_text(tr)
    assert "(screen)" not in capsys.readouterr().out


def test_idle_screen_used_without_transcript_status(fleet_io_world, tmp_path):
    s = sent(fleet_io_world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    rec(tr, at(user("# Task T3"), base + 0.1), at(assistant("Working on it."), base + 1))
    stops(fleet_io_world, tr, s - 5000); fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]; fleet_io_world.fh.screen = "Status: DONE\n"
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "screen")]


def test_idle_earlier_turn_not_taken(fleet_io_world, tmp_path):
    s = sent(fleet_io_world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    rec(tr, at(user("# Task T3"), base - 10), at(assistant(REPORT), base - 9))
    stops(fleet_io_world, tr, s - 5000); fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]; fleet_io_world.fh.screen = "Status: DONE\n"
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "screen")]


def screen_report(world, n):
    s = sent(world); world.fh.states = [{"sl-proj-w1": "idle"}]
    world.fh.screen = "".join(f"line {i}\n" for i in range(n - 1)) + "Status: DONE\n"
    out = io.wait(world.sd, ["W1"], 30000)
    assert [r["source"] for r in out] == ["screen"]
    return (world.sd / "fleet" / "reports" / "T3.md").read_text()


def test_full_screen_report_has_cut_note(fleet_io_world):
    assert screen_report(fleet_io_world, io.SCREEN_LINES).startswith(io.CUT_NOTE + "\n\n")


def test_short_screen_report_no_note(fleet_io_world):
    assert screen_report(fleet_io_world, 10) == "".join(f"line {i}\n" for i in range(9)) + "Status: DONE\n"


def test_cut_note_text():
    assert io.CUT_NOTE == "cut: screen capture, start may be missing (last 80 pane lines; the transcript held no report)" and io.SCREEN_LINES == 80


def test_timeout_note_wording(fleet_io_world, monkeypatch, capsys):
    monkeypatch.setattr(io, "wait", lambda *a, **k: [])
    assert io.main(["wait", "--timeout", "590", "W1"]) == 0
    assert "note: --timeout 590 read as 590 s; bare values of 60000 and more are ms" in capsys.readouterr().err


# --- fleet_wait_report_b91 ------------------------------------------------------------------------------------------
# Seam: a labelled report reaches fleet wait whole; --full reaches a final reviewer; the docs name the Checked lines (B91).

ROOT = Path(__file__).resolve().parents[2]
LAB = ("Status: DONE_WITH_CONCERNS\n\nFiles changed:\n- `skills/a.py`\n- tests/test_a.py: new cases\n* docs/a.md\n\n"
       "Test: tests (fast): 37 passed, 0 failed\nRed run: tests (fast): 2 failed\nConcerns:\n- slow path untested\n- **name clash** with b.py\n")


def test_wait_collects_a_labelled_report_in_full(fleet_io_world, tmp_path, capsys):
    io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]
    tr = tmp_path / "w1.jsonl"; rec(tr, user("task"), assistant(LAB)); stop_at(fleet_io_world, tr, sent + 10)
    fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    out = io.wait(fleet_io_world.sd, ["W1"], 5000)
    assert out[0]["status"] == "DONE_WITH_CONCERNS"
    rep = json.loads((fleet_io_world.sd / "fleet" / "reports" / "T3.json").read_text())
    assert rep["files"] == ["skills/a.py", "tests/test_a.py", "docs/a.md"]
    assert rep["concerns"] == ["slow path untested", "name clash with b.py"]
    assert "findings=0 concerns=2" in capsys.readouterr().out


def test_labelled_report_beats_a_later_hook_status(tmp_path):
    tr = tmp_path / "t.jsonl"
    rec(tr, user("task"), assistant(LAB), HOOK, assistant("Uncommitted work warning\nStatus: DONE"))
    assert io.report_text(tr) == LAB


def test_full_brief_reaches_the_final_reviewer(fleet_io_world):
    setw(fleet_io_world, "W2", role="final-reviewer")
    p = fleet_io_world.sd / "briefs" / "packet.md"; p.parent.mkdir(exist_ok=True); p.write_text("packet\n")
    assert io.main(["send", "W2", "--brief", str(p), "--full"]) == 0
    assert "Full review: the packet's FAST PATH line does not apply" in prompts(fleet_io_world)[-1][2]


def test_final_reviewer_fast_path_lists_checked():
    doc = (ROOT / "agents" / "final-reviewer.md").read_text()
    line = next(l for l in doc.splitlines() if l.startswith("- Fast path"))
    for s in ("`FAST PATH`", "inline", "`Full review`", "`Checked:`"):
        assert s in line, s
    assert "On the fast path reply with the bare verdict line" not in doc
    skill = (ROOT / "skills" / "subagent-driven-development" / "SKILL.md").read_text()
    assert "fast path too" in skill and "--full" in skill


# --- fleet_wait_resumed_1587 ----------------------------------------------------------------------------------------

def arm(world, monkeypatch, answer, argv=("--agent", "a"), machine=None, pane="w1:p2"):  # one busy W1 with a launch argv; _drift answers ANSWER and logs its calls
    fleet(world, 1)
    data = json.loads((world.sd / "fleet.json").read_text())
    w = data["workers"]["W1"]
    w["pane_id"] = "w1:p2"
    if argv is not None:
        w["launch"] = {"argv": list(argv)}
    if machine:
        w["machine"] = machine
    (world.sd / "fleet.json").write_text(json.dumps(data))
    calls = []
    answers = list(answer) if isinstance(answer, tuple) else [answer]  # a tuple: one answer per call, the last repeats
    monkeypatch.setattr(io, "_drift", lambda pane, a: calls.append((pane, list(a))) or (answers.pop(0) if len(answers) > 1 else answers[0]), raising=False)
    world.fh.agents = lambda: [{"name": "sl-proj-w1", "pane_id": pane}]  # Herdr's agent list holds W1 in PANE
    return calls


@pytest.mark.usefixtures("_sleep")
def test_resumed_ends_wave(fleet_io_world, monkeypatch, capsys):
    arm(fleet_io_world, monkeypatch, ["--agent"])
    out = io.wait(fleet_io_world.sd, None, 600000, wave=True)
    assert [(r["id"], r["status"]) for r in out] == [("W1", "RESUMED")]
    assert f"W1 T1 RESUMED (Herdr resumed its session without its launch argv: missing --agent); run sl fleet restore --plan {fleet_io_world.sd}" in capsys.readouterr().out
    assert json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "busy"


@pytest.mark.usefixtures("_sleep")
def test_wave_failure_true():
    assert io.wave_failure({"status": "RESUMED", "findings": 0})


@pytest.mark.usefixtures("_sleep")
def test_reported_collected_first(fleet_io_world, tmp_path, monkeypatch):
    calls = arm(fleet_io_world, monkeypatch, ["--agent"])
    stop(fleet_io_world, tmp_path, "W1", 0, "Status: DONE")
    fleet_io_world.todo[0][1]()
    fleet_io_world.todo.clear()
    out = io.wait(fleet_io_world.sd, None, 600000, wave=True)
    assert [r["status"] for r in out] == ["DONE"] and calls == []


@pytest.mark.usefixtures("_sleep")
def test_checked_once(fleet_io_world, tmp_path, monkeypatch):
    calls = arm(fleet_io_world, monkeypatch, [])
    stop(fleet_io_world, tmp_path, "W1", 10, "Status: DONE")
    out = io.wait(fleet_io_world.sd, None, 600000, wave=True)
    assert [r["status"] for r in out] == ["DONE"] and len(calls) == 1


@pytest.mark.usefixtures("_sleep")
def test_clean_keeps_waiting(fleet_io_world, tmp_path, monkeypatch):
    arm(fleet_io_world, monkeypatch, [])
    stop(fleet_io_world, tmp_path, "W1", 10, "Status: DONE")
    assert [r["status"] for r in io.wait(fleet_io_world.sd, None, 600000, wave=True)] == ["DONE"]


@pytest.mark.usefixtures("_sleep")
def test_none_keeps_waiting(fleet_io_world, tmp_path, monkeypatch):
    arm(fleet_io_world, monkeypatch, None)
    stop(fleet_io_world, tmp_path, "W1", 10, "Status: DONE")
    assert [r["status"] for r in io.wait(fleet_io_world.sd, None, 600000, wave=True)] == ["DONE"]


@pytest.mark.usefixtures("_sleep")
def test_remote_not_checked(fleet_io_world, tmp_path, monkeypatch):
    calls = arm(fleet_io_world, monkeypatch, ["--agent"], machine="mxn")
    stop(fleet_io_world, tmp_path, "W1", 10, "Status: DONE")
    try:
        io.wait(fleet_io_world.sd, None, 30000, wave=True)
    except Exception:
        pass
    assert calls == []


@pytest.mark.usefixtures("_sleep")
def test_no_launch_not_checked(fleet_io_world, tmp_path, monkeypatch):
    calls = arm(fleet_io_world, monkeypatch, ["--agent"], argv=None)
    stop(fleet_io_world, tmp_path, "W1", 10, "Status: DONE")
    assert [r["status"] for r in io.wait(fleet_io_world.sd, None, 600000, wave=True)] == ["DONE"] and calls == []


@pytest.mark.usefixtures("_sleep")
def test_pane_from_agent_list(fleet_io_world, tmp_path, monkeypatch):
    calls = arm(fleet_io_world, monkeypatch, [], pane="w1:p9")
    stop(fleet_io_world, tmp_path, "W1", 10, "Status: DONE")
    io.wait(fleet_io_world.sd, None, 600000, wave=True)
    assert calls[0][0] == "w1:p9"


@pytest.mark.usefixtures("_sleep")
def test_unknown_rechecked(fleet_io_world, monkeypatch, capsys):
    calls = arm(fleet_io_world, monkeypatch, (None, ["--agent"]))
    out = io.wait(fleet_io_world.sd, None, 600000, wave=True)
    assert [r["status"] for r in out] == ["RESUMED"] and len(calls) == 2
    assert fleet_io_world.clock.t[0] - fleet_io_world.sent >= io.PROBE_MS


@pytest.mark.usefixtures("_sleep")
def test_not_listed_no_check(fleet_io_world, tmp_path, monkeypatch):
    calls = arm(fleet_io_world, monkeypatch, ["--agent"])
    fleet_io_world.fh.agents = lambda: [{"name": "sl-proj-other", "pane_id": "w1:p5"}]
    stop(fleet_io_world, tmp_path, "W1", 10, "Status: DONE")
    assert [r["status"] for r in io.wait(fleet_io_world.sd, None, 600000, wave=True)] == ["DONE"] and calls == []


@pytest.mark.usefixtures("_sleep")
def test_two_flags_comma(fleet_io_world, monkeypatch, capsys):
    arm(fleet_io_world, monkeypatch, ["--agent", "--model"])
    io.wait(fleet_io_world.sd, None, 600000, wave=True)
    assert "missing --agent, --model);" in capsys.readouterr().out


@pytest.mark.usefixtures("_sleep")
def test_resumed_with_busy_sibling(fleet_io_world, monkeypatch):
    arm(fleet_io_world, monkeypatch, ["--agent"])
    data = json.loads((fleet_io_world.sd / "fleet.json").read_text())
    data["workers"]["W2"] = {**data["workers"]["W1"], "name": "sl-proj-w2", "pane_id": "w6:p2", "launch": {}}
    (fleet_io_world.sd / "fleet.json").write_text(json.dumps(data))
    fleet_io_world.fh.states = [{"sl-proj-w1": "working", "sl-proj-w2": "working"}]
    out = io.wait(fleet_io_world.sd, None, 600000, wave=True)
    assert [(r["id"], r["status"]) for r in out] == [("W1", "RESUMED")]


# --- fleet_wait_runs_1251 -------------------------------------------------------------------------------------------

NAMES = {"A": "sl-proj-w1", "B": "sl-projb-w1"}


def busy_run(sd, name, sent):  # SD's fleet.json holds one busy W1 on task T1
    (sd / "fleet").mkdir(parents=True, exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"on": True, "label": "sl:x", "workspace_id": "w6", "root_pane": "w6:p1", "accounts": ["claude1"], "next": 2,
        "workers": {"W1": {"name": name, "pane_id": "w6:p1", "account": "claude1", "agent": "superlite:implementer", "tier": "sonnet",
                           "state": "busy", "task": "T1", "sent": sent, "started": 1000}}}))
    return sd.resolve()


@pytest.fixture
def runs(fleet_io_world, tmp_path):  # A is the world's run, B a second run folder; both W1 busy and working
    fleet_io_world.a = busy_run(fleet_io_world.sd, NAMES["A"], fleet_io_world.clock.t[0])
    fleet_io_world.b = busy_run(tmp_path / "projb" / ".superlite", NAMES["B"], fleet_io_world.clock.t[0])
    fleet_io_world.fh.states = [{n: "working" for n in NAMES.values()}]
    return fleet_io_world


def done(runs, tmp_path, sd, tag, text="Status: DONE"):  # a stop record for SD's W1
    tr = tmp_path / f"{tag}.jsonl"; transcript(tr, text)
    (sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": runs.clock.t[0] + 10, "agent_id": "W1", "type": "x", "transcript": str(tr), "last": text.splitlines()[0]}) + "\n")


def line(sd, status="DONE"):
    return f"W1 T1 {status} findings=0 {sd}/fleet/reports/T1.json"


def state_of(sd):
    return json.loads((sd / "fleet.json").read_text())["workers"]["W1"]["state"]


def test_single_run_unchanged(runs, tmp_path, capsys):
    before = (runs.a / "fleet.json").read_text()
    done(runs, tmp_path, runs.a, "a")
    old = io.wait(runs.a, None, 540000)
    first = capsys.readouterr().out
    (runs.a / "fleet.json").write_text(before)
    new = io.wait_runs([runs.a], None, 540000)
    assert capsys.readouterr().out == first == line(runs.a) + "\n"
    assert new == old and "run" not in new[0]


def test_two_runs_any_returns_first(runs, tmp_path, capsys):
    done(runs, tmp_path, runs.b, "b")
    out = io.wait_runs([runs.a, runs.b], None, 540000, any_=True)
    assert capsys.readouterr().out.splitlines() == [f"{runs.b}: {line(runs.b)}", f"BUSY {runs.a}:W1 (reported: {runs.b}:W1 {runs.b}/fleet/reports/T1.json)"]
    assert len(out) == 1 and out[0]["run"] == str(runs.b)
    assert state_of(runs.a) == "busy"


def test_two_runs_same_wid_kept_apart(runs, tmp_path, capsys):
    done(runs, tmp_path, runs.a, "a"); done(runs, tmp_path, runs.b, "b")
    out = io.wait_runs([runs.a, runs.b], None, 540000)
    text = capsys.readouterr().out
    assert text.splitlines() == [f"{runs.a}: {line(runs.a)}", f"{runs.b}: {line(runs.b)}"]
    assert [(r["run"], r["report"]) for r in out] == [(str(sd), f"{sd}/fleet/reports/T1.json") for sd in (runs.a, runs.b)]
    for sd in (runs.a, runs.b):
        assert (sd / "fleet" / "reports" / "T1.json").is_file() and state_of(sd) != "busy"
    assert "already collected" not in text


def test_two_runs_one_states_call_per_poll(runs):
    io.wait_runs([runs.a, runs.b], None, 4000)
    assert len([c for c in runs.fh.calls if c[0] == "agent_states"]) == 3  # polls at 0, 2 and 4 s


def test_two_runs_timeout_lists_both(runs, tmp_path, capsys):
    s = tmp_path / "S.json"
    assert io.wait_runs([runs.a, runs.b], None, 4000, tests=[str(s)]) == []
    assert capsys.readouterr().out.splitlines()[-1] == f"TIMEOUT {runs.a}:W1 {runs.b}:W1 tests:{s}"


def test_two_runs_timeout_without_tests(runs, capsys):
    io.wait_runs([runs.a, runs.b], None, 4000)
    assert capsys.readouterr().out.splitlines()[-1] == f"TIMEOUT {runs.a}:W1 {runs.b}:W1"


def test_two_runs_timeout_lead_lines_prefixed(runs, capsys, monkeypatch):
    from superlite.fleet import lead_view
    monkeypatch.setattr(lead_view, "lead_progress", lambda wid, w, full=False: f"lead {wid} {w['name']}")
    for sd in (runs.a, runs.b):
        data = json.loads((sd / "fleet.json").read_text()); data["workers"]["W1"]["role"] = "lead"
        (sd / "fleet.json").write_text(json.dumps(data))
    io.wait_runs([runs.a, runs.b], None, 4000)
    assert capsys.readouterr().out.splitlines()[-2:] == [f"{runs.a}: lead W1 {NAMES['A']}", f"{runs.b}: lead W1 {NAMES['B']}"]


def test_two_runs_wave_failure_ends(runs, tmp_path, capsys):
    done(runs, tmp_path, runs.b, "b", "Status: BLOCKED - stuck")
    io.wait_runs([runs.a, runs.b], None, 540000, wave=True)
    assert capsys.readouterr().out.splitlines()[-1] == f"BUSY {runs.a}:W1 (reported: {runs.b}:W1 {runs.b}/fleet/reports/T1.json)"


@pytest.mark.parametrize("error", [RuntimeError("boom"), KeyboardInterrupt()])
def test_failing_step_keeps_its_prefixed_lines(runs, tmp_path, capsys, monkeypatch, error):
    done(runs, tmp_path, runs.b, "b")

    def boom(*a):
        raise error
    monkeypatch.setattr(io, "_tel_finish", boom)  # runs right after the result line is printed
    with pytest.raises(type(error)):
        io.wait_runs([runs.a, runs.b], None, 540000)
    assert capsys.readouterr().out.splitlines() == [f"{runs.b}: {line(runs.b)}"]


def test_duplicate_run_is_one_run(runs, tmp_path, capsys):
    done(runs, tmp_path, runs.a, "a")
    out = io.wait_runs([runs.a, runs.a], None, 540000)
    assert capsys.readouterr().out == line(runs.a) + "\n"
    assert len(out) == 1 and "run" not in out[0]


def test_ids_with_two_runs_raise(runs):
    with pytest.raises(ValueError):
        io.wait_runs([runs.a, runs.b], ["W1"], 4000)


@pytest.fixture
def calls(monkeypatch):
    got = []
    monkeypatch.setattr(io, "wait_runs", lambda sds, ids, tmo, *a, **k: got.append(([Path(s).resolve() for s in sds], ids, tmo, k)) or [])
    return got


def test_main_repeat_plan(runs, calls):
    assert io.main(["wait", "--any", "--timeout", "1000ms", "--plan", str(runs.a), "--plan", str(runs.b)]) == 0
    assert len(calls) == 1
    sds, ids, tmo, kw = calls[0]
    assert sds == [runs.a, runs.b] and ids is None and tmo == 1000 and kw["any_"] is True


def test_main_ids_need_one_plan(runs, calls, capsys):
    assert io.main(["wait", "--plan", str(runs.a), "--plan", str(runs.b), "W1"]) == 2
    assert capsys.readouterr().err == "error: worker ids need one --plan: ids repeat across runs (#1251)\n"
    assert calls == []


@pytest.mark.parametrize("plans", [1, 2])
def test_main_one_plan_unchanged(runs, calls, plans):  # the same run twice is still one run, ids allowed
    assert io.main(["wait"] + ["--plan", str(runs.a)] * plans + ["W1"]) == 0
    assert len(calls) == 1 and calls[0][0] == [runs.a] and calls[0][1] == ["W1"]


# --- fleet_wait_signed_out_1108 -------------------------------------------------------------------------------------
# fleet wait: a turn ended on a sign-in error is BLOCKED-UI with the signed-out suffix, never ASKED (#1108).

LOGIN = "Login reached its time limit · Please run /login"


def _run(world, tmp_path, last, machine=None):
    io.send(world.sd, world.plan, "W1", ["T3"], "/sl/sl", "/sl"); sent = world.clock.t[0]
    if machine:
        p = world.sd / "fleet.json"; d = json.loads(p.read_text()); d["workers"]["W1"]["machine"] = machine; p.write_text(json.dumps(d))
    tr = tmp_path / "w1.jsonl"; transcript(tr, last); stop_at(world, tr, sent + 10, last=last)
    world.fh.screen = "idle prompt\n"; world.fh.states = [{"sl-proj-w1": "idle"}]
    n = len([c for c in world.fh.calls if c[0] == "prompt"])
    io.wait(world.sd, ["W1"], 5000)
    return n


def test_signed_out_stop_is_blocked_not_asked(fleet_io_world, tmp_path, capsys):
    n = _run(fleet_io_world, tmp_path, LOGIN)
    o = capsys.readouterr().out
    assert "BLOCKED-UI" in o and "(signed out: account claude1" in o and "ASKED" not in o
    assert len([c for c in fleet_io_world.fh.calls if c[0] == "prompt"]) == n
    assert "claude1" in fleet_cli.signed_out_accounts(fleet_io_world.sd)
    assert json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "blocked"


def test_plain_unreported_stop_is_still_asked(fleet_io_world, tmp_path, capsys):
    _run(fleet_io_world, tmp_path, "done thinking")
    assert "ASKED" in capsys.readouterr().out


def test_remote_signed_out_stop_marks_no_account(fleet_io_world, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(io, "_remote", lambda: types.SimpleNamespace(states=lambda sd: {"sl-proj-w1": "idle"}))  # the remote machine's own listing
    _run(fleet_io_world, tmp_path, LOGIN, machine="m1")
    assert "BLOCKED-UI" in capsys.readouterr().out
    assert "claude1" not in fleet_cli.signed_out_accounts(fleet_io_world.sd)


# --- fleet_wait_stale_stop_1165 -------------------------------------------------------------------------------------

def stops_wait_stale_stop(world, tr, *ts):  # stop records at the given ms
    (world.sd / "metrics.jsonl").write_text("".join(json.dumps({"ev": "stop", "t": t, "agent_id": "W1", "type": "x", "transcript": str(tr), "last": "x"}) + "\n" for t in ts))


def test_stop_turn_examples(tmp_path):
    p = tmp_path / "t.jsonl"
    head = [at(user("# Task T13"), 10.0), at(assistant("Status: BLOCKED"), 11.0), at(NOTE, 20.0), at(assistant("Status: BLOCKED (notification)"), 21.0)]
    rec(p, *head, at(user("Ruling for T13 ..."), 21.218))
    assert io.stop_turn(p, 21200) == "after"
    rec(p, *head)
    assert io.stop_turn(p, 21200) == "note"
    rec(p, at(user("# Task T13"), 10.0), at(assistant("Status: DONE"), 11.0))
    assert io.stop_turn(p, 11500) == "answer"
    assert io.stop_turn("/missing.jsonl", 5) == "answer"
    rec(p, user("task"), assistant("x"), NOTE)
    assert io.stop_turn(p, 5) == "answer" and io.NOTE_MS == 3000


def test_run_of_machine_state_dir_needs_remote_parent():
    assert io.run_of({"machine": "m1", "state_dir": "/r/a/.superlite"}) == Path("/r/a/.superlite")
    assert io.run_of({"machine": "m1", "state_dir": "/r/a/.superlite/remote/W9"}) == Path("/r/a/.superlite")


def field(world, tmp_path):  # the field shape: a notification turn, the send, its repeated answer, the stop, then the queued send lands
    s = sent(world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    items = [at(user("# Task T3"), base - 100), at(assistant("Status: BLOCKED"), base - 90), at(NOTE, base - 3), at(assistant("Status: BLOCKED (notification)"), base + 0.7), at(user("Ruling for T3 ..."), base + 0.753)]
    rec(tr, *items); stops_wait_stale_stop(world, tr, s + 700)
    return s, tr, items


def test_wait_skips_stop_before_queued_send(fleet_io_world, tmp_path, capsys):
    s, tr, items = field(fleet_io_world, tmp_path); fleet_io_world.fh.states = [{"sl-proj-w1": "working"}]
    capsys.readouterr(); n = len(prompts(fleet_io_world))  # the send's own prompt is not an ask
    assert io.wait(fleet_io_world.sd, ["W1"], 30000) == [] and "TIMEOUT W1" in capsys.readouterr().out
    assert not (fleet_io_world.sd / "fleet" / "reports" / "T3.md").exists() and len(prompts(fleet_io_world)) == n
    assert json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "busy"
    base = s / 1000
    rec(tr, *items, at(assistant(REPORT), base + 59)); stops_wait_stale_stop(fleet_io_world, tr, s + 700, s + 60000)
    out = io.wait(fleet_io_world.sd, ["W1"], 30000)
    assert [(r["id"], r["status"]) for r in out] == [("W1", "DONE")] and "W1 T3 DONE" in capsys.readouterr().out


def test_wait_holds_note_stop_then_takes_it(fleet_io_world, tmp_path, capsys):
    s = sent(fleet_io_world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    rec(tr, at(user("# Task T3"), base + 0.1), at(assistant(REPORT), base + 1), at(NOTE, base + 5), at(assistant("Background run done."), base + 6))
    stops_wait_stale_stop(fleet_io_world, tr, s + 6100); fleet_io_world.fh.states = [{"sl-proj-w1": "working"}]
    assert io.wait(fleet_io_world.sd, ["W1"], io.NOTE_MS - 1000) == []
    t0 = fleet_io_world.clock.t[0]
    out = io.wait(fleet_io_world.sd, ["W1"], 60000)
    assert [r["status"] for r in out] == ["DONE"] and fleet_io_world.clock.t[0] - t0 >= io.NOTE_MS and "W1 T3 DONE" in capsys.readouterr().out


def test_wait_takes_repeated_blocked_answer(fleet_io_world, tmp_path):
    s = sent(fleet_io_world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    rec(tr, at(NOTE, base - 3), at(assistant("Status: BLOCKED - old"), base - 2), at(user("# Task T3"), base + 0.1), at(assistant("Status: BLOCKED - again"), base + 0.5))
    stops_wait_stale_stop(fleet_io_world, tr, s + 600); fleet_io_world.fh.states = [{"sl-proj-w1": "working"}]
    t0 = fleet_io_world.clock.t[0]
    out = io.wait(fleet_io_world.sd, ["W1"], 60000)
    assert [r["status"] for r in out] == ["BLOCKED"] and fleet_io_world.clock.t[0] == t0


def test_lag_window_unchanged(fleet_io_world, tmp_path, capsys):
    s = sent(fleet_io_world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    rec(tr, at(user("# Task T3"), base + 0.1)); stops_wait_stale_stop(fleet_io_world, tr, s + 1000); fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    out = io.wait(fleet_io_world.sd, ["W1"], 60000)
    assert out[0]["status"] == "UNKNOWN" and capsys.readouterr().out.splitlines()[-1].endswith("(transcript unread)")


def test_ended_stop_skips_stale(fleet_io_world, tmp_path):
    s, tr, items = field(fleet_io_world, tmp_path)
    w = json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert fleet_cli._ended_stop(fleet_io_world.sd, "W1", w) is None
    rec(tr, *items[:2]); stops_wait_stale_stop(fleet_io_world, tr, s + 700)
    assert fleet_cli._ended_stop(fleet_io_world.sd, "W1", w)["t"] == s + 700


def test_wait_reads_stop_turn_once_per_stop_record(fleet_io_world, tmp_path, monkeypatch):  # a pending worker with an unreported answer stop is not re-read each poll
    s = sent(fleet_io_world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    rec(tr, at(user("# Task T3"), base + 0.1), at(assistant("still thinking, no status"), base + 1))
    stops_wait_stale_stop(fleet_io_world, tr, s + 1500); fleet_io_world.fh.states = [{"sl-proj-w1": "working"}]
    calls = []; real = io.stop_turn
    monkeypatch.setattr(io, "stop_turn", lambda *a: calls.append(a) or real(*a))
    io.wait(fleet_io_world.sd, ["W1"], 20000)
    assert len(calls) == 1


def test_stop_turn_whole_second_stop_reads_as_end_of_that_second(tmp_path):  # the whole-second `date +%s000` fallback of capture-worker-stop
    p = tmp_path / "t.jsonl"
    rec(p, at(user("# Task T13"), 10.4), at(assistant("Status: DONE"), 10.7))
    assert io.stop_turn(p, 10000) == "answer"
    rec(p, at(user("# Task T13"), 21.218))
    assert io.stop_turn(p, 21200) == "after"


# --- fleet_wait_tests_record_1197 -----------------------------------------------------------------------------------

IMAGES = {"path": "/x/.build/snapshot-artifacts", "files": 2}


def finished(tmp_path, capsys, **data):  # (summary path, test_result of it, stdout lines)
    path = tmp_path / "S.json"
    path.write_text(json.dumps(data))
    result = io.test_result(path)
    return path, result, capsys.readouterr().out.splitlines()


def record(tmp_path, capsys, copied=(), removed=(), **extra):
    refs = {"copied": list(copied), "removed": list(removed), "not_copied": []}
    return finished(tmp_path, capsys, mode="record", passed=0, failed=3, skipped=0, references=refs, **extra)


def test_record_copied_is_green(tmp_path, capsys):
    path, result, out = record(tmp_path, capsys, copied=["Tests/__Snapshots__/A/a.png"])
    assert result["status"] == "GREEN" and result["id"] == "tests"
    assert out[0].startswith(f"tests {path} GREEN tests (record): 0 passed, 3 failed")
    assert out[1:] == ["run_tests: record: copied 1, removed 0, not copied 0",
                       "run_tests:   copied: Tests/__Snapshots__/A/a.png"]
    assert io.wave_failure(result) is False


def test_record_removed_is_green(tmp_path, capsys):
    _, result, out = record(tmp_path, capsys, removed=["Tests/__Snapshots__/A/b.png"])
    assert result["status"] == "GREEN"
    assert "run_tests:   removed: Tests/__Snapshots__/A/b.png" in out


def test_record_nothing_is_red(tmp_path, capsys):
    path, result, out = record(tmp_path, capsys, error="record: nothing recorded")
    assert result["status"] == "RED"
    assert out[0].startswith(f"tests {path} RED ")
    assert out[1:] == ["run_tests: record: copied 0, removed 0, not copied 0"]


def test_red_record_run_prints_no_image_line(tmp_path, capsys):
    path, result, out = record(tmp_path, capsys, error="record: nothing recorded", snapshot_artifacts=IMAGES)
    assert result["status"] == "RED"
    assert out[1:] == ["run_tests: record: copied 0, removed 0, not copied 0"]
    assert not any("snapshot images" in line for line in out)


def test_record_without_references_is_red(tmp_path, capsys):
    _, result, out = finished(tmp_path, capsys, mode="record", passed=2, failed=0, skipped=0)
    assert result["status"] == "RED"
    assert "run_tests: record: copied 0, removed 0, not copied 0" in out


@pytest.mark.skipif(os.name == "nt", reason="pid_alive has no probe on Windows")
def test_live_record_run_without_references_still_runs(tmp_path, capsys):
    (tmp_path / "S.pid").write_text(str(os.getpid()))
    _, result, out = finished(tmp_path, capsys, mode="record", passed=0, failed=3, skipped=0)
    assert result is None and out == []


def test_red_run_names_snapshot_images(tmp_path, capsys):
    path, result, out = finished(tmp_path, capsys, mode="fast", passed=2, failed=1, snapshot_artifacts=IMAGES)
    assert result["status"] == "RED"
    assert out[1:] == [f"tests {path} snapshot images: /x/.build/snapshot-artifacts (2 files)"]


def test_one_snapshot_image_is_singular(tmp_path, capsys):
    path, _, out = finished(tmp_path, capsys, mode="fast", passed=0, failed=1,
                            snapshot_artifacts={**IMAGES, "files": 1})
    assert out[1:] == [f"tests {path} snapshot images: /x/.build/snapshot-artifacts (1 file)"]


def test_green_run_names_no_images(tmp_path, capsys):
    _, result, out = finished(tmp_path, capsys, mode="fast", passed=1, failed=0, snapshot_artifacts=IMAGES)
    assert result["status"] == "GREEN"
    assert len(out) == 1 and "snapshot images" not in out[0]


def test_plain_run_unchanged(tmp_path, capsys):
    data = {"mode": "fast", "passed": 0, "failed": 1, "skipped": 0}
    path, result, out = finished(tmp_path, capsys, **data)
    assert result["status"] == "RED"
    assert out == [f"tests {path} RED {run_tests.summary_line(data)}"]


# --- fleet_wait_vanished_1292 ---------------------------------------------------------------------------------------
# A remote worker whose pane stays missing from a reachable machine gets the machine skipped once (#1292).

def setup(world, monkeypatch, listing, machine="m1"):
    data = json.loads((world.sd / "fleet.json").read_text())
    w = data["workers"]["W1"]
    w.update(state="busy", task="T3", sent=5)
    if machine:
        w.update(machine=machine, state_dir=str(world.sd / "remote" / "W1"))
    (world.sd / "fleet.json").write_text(json.dumps(data))
    cur = {"v": listing}
    monkeypatch.setattr(io, "_remote", lambda: types.SimpleNamespace(states=lambda sd: cur["v"]))
    calls = []
    monkeypatch.setattr(fleet_placement, "skip_gone", lambda sd, label, wids, **k: calls.append((sd, label, wids)) or "placement: LINE")
    return io._Run(world.sd, ["W1"]), calls, cur


def poll(run, t):
    run.step({}, True, lambda: t, [])


def test_missing_30s_skips_once(fleet_io_world, monkeypatch, capsys):
    run, calls, _ = setup(fleet_io_world, monkeypatch, {})
    poll(run, 0); poll(run, 29999)
    assert calls == []
    poll(run, 30000)
    assert calls == [(fleet_io_world.sd, "m1", ["W1"])] and "placement: LINE" in capsys.readouterr().err
    poll(run, 60000)
    assert len(calls) == 1


def test_listed_again_resets(fleet_io_world, monkeypatch):
    run, calls, cur = setup(fleet_io_world, monkeypatch, {})
    poll(run, 0)
    cur["v"] = {"sl-proj-w1": "working"}
    poll(run, 20000)
    cur["v"] = {}
    poll(run, 40000); poll(run, 60000)
    assert calls == []
    poll(run, 70000)
    assert len(calls) == 1


def test_unreachable_never_skips(fleet_io_world, monkeypatch):
    run, calls, _ = setup(fleet_io_world, monkeypatch, {"sl-proj-w1": None})
    poll(run, 0); poll(run, 100000)
    assert calls == []


def test_local_worker_never_skips(fleet_io_world, monkeypatch):
    run, calls, _ = setup(fleet_io_world, monkeypatch, {}, machine=None)
    poll(run, 0); poll(run, 100000)
    assert calls == []


# --- fleet_wait_wave_683 --------------------------------------------------------------------------------------------

def summary_at(world, path, secs, data):
    world.todo.append((secs, lambda: path.write_text(json.dumps(data) if isinstance(data, dict) else data)))


def staggered(world, tmp_path):
    fleet(world)
    for i in range(1, 5):
        stop(world, tmp_path, f"W{i}", i * 10, "Status: DONE")


@pytest.mark.usefixtures("_sleep")
def test_wave_waits_for_all(fleet_io_world, tmp_path, capsys):
    staggered(fleet_io_world, tmp_path)
    out = io.wait(fleet_io_world.sd, None, 600000, wave=True)
    assert [r["id"] for r in out] == ["W1", "W2", "W3", "W4"] and "BUSY" not in capsys.readouterr().out


@pytest.mark.usefixtures("_sleep")
def test_any_needs_one_call_per_finisher(fleet_io_world, tmp_path, capsys):
    staggered(fleet_io_world, tmp_path)
    got = [io.wait(fleet_io_world.sd, None, 600000, any_=True) for _ in range(4)]
    assert [len(g) for g in got] == [1, 1, 1, 1] and capsys.readouterr().out.count("BUSY") == 3


@pytest.mark.usefixtures("_sleep")
def test_wave_ends_at_first_failure(fleet_io_world, tmp_path, capsys):
    fleet(fleet_io_world, 2)
    stop(fleet_io_world, tmp_path, "W1", 10, "Status: BLOCKED - stuck"); stop(fleet_io_world, tmp_path, "W2", 40, "Status: DONE")
    out = io.wait(fleet_io_world.sd, None, 600000, wave=True)
    assert [r["id"] for r in out] == ["W1"] and "BUSY W2" in capsys.readouterr().out
    assert [r["id"] for r in io.wait(fleet_io_world.sd, None, 600000, wave=True)] == ["W2"]


@pytest.mark.usefixtures("_sleep")
def test_findings_end_the_wave(fleet_io_world, tmp_path, capsys):
    fleet(fleet_io_world, 2)
    stop(fleet_io_world, tmp_path, "W1", 10, FINDINGS); stop(fleet_io_world, tmp_path, "W2", 40, "Status: DONE")
    out = io.wait(fleet_io_world.sd, None, 600000, wave=True)
    assert [(r["id"], r["findings"]) for r in out] == [("W1", 2)] and "BUSY W2" in capsys.readouterr().out


@pytest.mark.usefixtures("_sleep")
def test_wave_failure_values():
    assert io.wave_failure({"status": "DONE", "findings": 0}) is False
    assert io.wave_failure({"status": "BLOCKED", "findings": 0}) is True
    assert io.wave_failure({"status": "APPROVED", "findings": 0, "partial": True}) is True
    assert io.wave_failure({"status": "RED", "findings": 0}) is True


@pytest.mark.usefixtures("_sleep")
def test_tests_green_joins(fleet_io_world, tmp_path, capsys):
    fleet(fleet_io_world, 1); fleet_io_world.fh.states = [{}]
    s = tmp_path / "S.json"
    fleet_io_world.sd.joinpath("fleet.json").write_text(json.dumps({**json.loads(fleet_io_world.sd.joinpath("fleet.json").read_text()), "workers": {}}))
    summary_at(fleet_io_world, s, 6, {"passed": 3, "failed": 0, "mode": "full"})
    out = io.wait(fleet_io_world.sd, None, 600000, wave=True, tests=[str(s)])
    assert [r["status"] for r in out] == ["GREEN"] and f"tests {s} GREEN tests (full): 3 passed, 0 failed" in capsys.readouterr().out


@pytest.mark.usefixtures("_sleep")
def test_tests_red_ends_wave(fleet_io_world, tmp_path, capsys):
    fleet(fleet_io_world, 1)
    s = tmp_path / "S.json"
    summary_at(fleet_io_world, s, 6, {"passed": 1, "failed": 2, "mode": "full"})
    stop(fleet_io_world, tmp_path, "W1", 100, "Status: DONE")
    out = io.wait(fleet_io_world.sd, None, 600000, wave=True, tests=[str(s)])
    o = capsys.readouterr().out
    assert [r["status"] for r in out] == ["RED"] and f"tests {s} RED" in o and o.index("RED") < o.index("BUSY W1")


@pytest.mark.usefixtures("_sleep")
def test_half_written_summary_waits(fleet_io_world, tmp_path, capsys):
    fleet(fleet_io_world, 1)
    s = tmp_path / "S.json"; s.write_text('{"pass')
    assert io.wait(fleet_io_world.sd, None, 5000, wave=True, tests=[str(s)]) == [] and f"TIMEOUT W1 tests:{s}" in capsys.readouterr().out


@pytest.mark.usefixtures("_sleep")
def test_died_run(fleet_io_world, tmp_path, capsys):
    fleet(fleet_io_world, 1)
    s = tmp_path / "S.json"
    p = subprocess.Popen([sys.executable, "-c", "pass"]); p.wait()
    s.with_suffix(".pid").write_text(str(p.pid))
    out = io.wait(fleet_io_world.sd, [], 600000, wave=True, tests=[str(s)])
    assert [r["status"] for r in out] == ["DIED"] and f"tests {s} DIED (pid {p.pid}, no summary); log {s.with_suffix('.log')}" in capsys.readouterr().out


@pytest.mark.usefixtures("_sleep")
def test_timeout_lists_tests(fleet_io_world, tmp_path, capsys):
    fleet(fleet_io_world, 2); s = tmp_path / "S.json"
    assert io.wait(fleet_io_world.sd, None, 5000, wave=True, tests=[str(s)]) == []
    assert capsys.readouterr().out.strip().splitlines()[-1] == f"TIMEOUT W1 W2 tests:{s}"


@pytest.mark.usefixtures("_sleep")
def test_any_and_wave_exclusive(fleet_io_world, capsys, monkeypatch):
    monkeypatch.setattr(io.state, "resolve", lambda *a, **k: pytest.fail("state call"))
    assert io.main(["wait", "--any", "--wave"]) == 2
    assert "error: --any and --wave exclude each other" in capsys.readouterr().err


@pytest.mark.usefixtures("_sleep")
def test_partial_flag_in_result(fleet_io_world, tmp_path):
    fleet(fleet_io_world, 1)
    stop(fleet_io_world, tmp_path, "W1", 10, "Verdict: APPROVED (partial: packet lines unread)")
    out = io.wait(fleet_io_world.sd, None, 600000, wave=True)
    assert out[0]["status"] == "APPROVED" and out[0]["partial"] is True


@pytest.mark.usefixtures("_sleep")
def test_restore_rearms_wave():
    from superlite.fleet import restore as fleet_restore
    assert "fleet wait --wave --timeout {WAIT}" in open(fleet_restore.__file__).read()


def _other_run_w2(world, tmp_path, state="busy"):  # W1 of this run, W2 busy in another run; herdr lists only W1
    fleet(world, 2)
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W1"]["launch"] = {"env": {"SUPERLITE_STATE_DIR": str(world.sd)}}
    data["workers"]["W2"]["launch"] = {"env": {"SUPERLITE_STATE_DIR": str(tmp_path / "other" / ".superlite")}}
    (world.sd / "fleet.json").write_text(json.dumps(data))
    world.fh.states = [{"sl-proj-w1": "working"}]


@pytest.mark.usefixtures("_sleep")
def test_wave_waits_only_this_runs_workers(fleet_io_world, tmp_path, capsys):
    _other_run_w2(fleet_io_world, tmp_path)
    stop(fleet_io_world, tmp_path, "W1", 10, "Status: DONE")
    capsys.readouterr()  # drop the send lines of the setup
    out = io.wait(fleet_io_world.sd, [], 600000, wave=True)
    text = capsys.readouterr().out
    assert [r["id"] for r in out] == ["W1"] and "W2" not in text and "DEAD" not in text
    assert json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W2"]["state"] == "busy"


@pytest.mark.usefixtures("_sleep")
def test_wait_ids_takes_other_runs_worker(fleet_io_world, tmp_path, capsys):
    _other_run_w2(fleet_io_world, tmp_path)
    fleet_io_world.fh.states = [{"sl-proj-w1": "working", "sl-proj-w2": "working"}]
    stop(fleet_io_world, tmp_path, "W2", 10, "Status: DONE")
    out = io.wait(fleet_io_world.sd, ["W2"], 600000)
    assert [r["id"] for r in out] == ["W2"]


# --- fleet_waits_909 ------------------------------------------------------------------------------------------------

PROCS = [(100, 1, 600, "-zsh"), (150, 100, 590, "claude --model sonnet"), (200, 150, 500, "/bin/zsh -c sl run_tests --full"),
         (201, 200, 490, "python3 /x/run_tests.py --full"), (202, 201, 480, "python3 -m pytest tests -q"), (300, 1, 50, "-zsh")]


@pytest.mark.parametrize("args,want", [
    ("/usr/bin/python3 /x/scripts/run_tests.py --full --task T3", "run_tests --full --task T3"),
    ("bash /x/scripts/sl run_tests --fast a.py", "run_tests --fast a.py"),
    ("python3 -m pytest tests -q", "pytest tests -q"),
    ("/x/usr/bin/xcodebuild test -scheme App", "xcodebuild test -scheme App"),
    ("maxapp test", "maxapp test"),
    ("npm run test", "npm run test"),
    ("/bin/zsh -c sl run_tests --full", None),
    ("git status", None),
    ("claude --model sonnet", None),
])
def test_label_examples(args, want):
    assert fleet_waits.label(args) == want


def test_label_cut_at_40():
    out = fleet_waits.label("/usr/bin/xcodebuild test -scheme App -destination platform=iOS_Simulator,name=iPhone_15_Pro_Max -derivedDataPath .build")
    assert len(out) <= 40 and out.startswith("xcodebuild test")


@pytest.mark.parametrize("text,want", [("41:07", 2467), ("02:03:04", 7384), ("1-02:03:04", 93784), ("abc", None)])
def test_etime_examples(text, want):
    assert fleet_waits.etime_s(text) == want


def test_waits_on_example():
    assert fleet_waits.waits_on({"W1": 100, "W2": 300}, PROCS) == {"W1": ("run_tests --full", 490)}


def test_suffixes_reads_shell_pid_and_ps(monkeypatch):
    calls = []

    def call(args, *a, **k):
        calls.append(args)
        return {"process_info": {"shell_pid": 100, "x": 1}}
    monkeypatch.setattr(herdr_client, "call", call)
    monkeypatch.setattr(fleet_waits, "_ps", lambda: PROCS)
    got = fleet_waits.suffixes(None, {"W1": {"state": "busy", "pane_id": "p1"}, "W2": {"state": "ready", "pane_id": "p2"}})
    assert got == {"W1": " waits on run_tests --full 8 min"}
    assert calls == [["pane", "process-info", "--pane", "p1"]]
    monkeypatch.setattr(fleet_waits, "_ps", lambda: [(100, 1, 600, "-zsh"), (200, 100, 30, "maxapp test")])
    assert fleet_waits.suffixes(None, {"W1": {"state": "busy", "pane_id": "p1"}}) == {"W1": " waits on maxapp test 30 s"}


def test_suffixes_skips_remote_and_idle(monkeypatch):
    def call(*a, **k):
        raise AssertionError("herdr called")
    monkeypatch.setattr(herdr_client, "call", call)
    monkeypatch.setattr(fleet_waits, "_ps", lambda: PROCS)
    assert fleet_waits.suffixes(None, {"W1": {"state": "busy", "pane_id": "p1", "machine": "m"}, "W2": {"state": "ready", "pane_id": "p2"}}) == {}


def test_suffixes_error_is_empty(monkeypatch):
    def call(*a, **k):
        raise herdr_client.HerdrError("timeout", "x")
    monkeypatch.setattr(herdr_client, "call", call)
    monkeypatch.setattr(fleet_waits, "_ps", lambda: PROCS)
    assert fleet_waits.suffixes(None, {"W1": {"state": "busy", "pane_id": "p1"}}) == {}


# --- fleet_waits_bg_1366 --------------------------------------------------------------------------------------------
# fleet_waits names the command a pane's background shell runs (#1366).

BASE = [(100, 1, 900, "-zsh"), (101, 100, 890, "claude --model opus"), (102, 101, 300, "caffeinate -i -t 300")]


def shell(cmd, pid=103, secs=600):
    return (pid, 101, secs, f"/bin/zsh -c source /x/snap.sh 2>/dev/null || true && eval '{cmd}' < /dev/null && pwd -P >| /tmp/claude-1-cwd")


def test_bg_leaf_names_eval_command():
    assert fleet_waits.bg_leaf(100, BASE + [shell("cat > notes.txt"), (104, 103, 600, "cat")]) == "cat > notes.txt"


def test_bg_leaf_none_without_shell():
    assert fleet_waits.bg_leaf(100, BASE) is None


def test_bg_leaf_unescapes_quotes():
    assert fleet_waits.bg_leaf(100, BASE + [shell("echo '\\''hi'\\''")]) == "echo 'hi'"


def test_bg_leaf_unescapes_claude_codes_quoting():
    # Claude Code writes a single quote inside eval '...' as '"'"'
    assert fleet_waits.bg_leaf(100, BASE + [shell("grep -n '\"'\"'x y'\"'\"' f.txt")]) == "grep -n 'x y' f.txt"


def test_bg_leaf_longest_running_wins():
    procs = BASE + [shell("short one", pid=103, secs=60), shell("long one", pid=105, secs=600)]
    assert fleet_waits.bg_leaf(100, procs) == "long one"


def test_bg_leaf_leaf_args_without_eval():
    sh = (103, 101, 600, "/bin/sh -c sleep 100")
    assert fleet_waits.bg_leaf(100, BASE + [sh, (104, 103, 600, "sleep 100")]) == "sleep 100"
    assert fleet_waits.bg_leaf(100, BASE + [sh]) == "/bin/sh -c sleep 100"


def test_bg_leaf_skips_shell_running_claude():
    procs = [(100, 1, 900, "-zsh"), (101, 100, 890, "zsh -c claude --model x"), (102, 101, 880, "claude --model x")]
    assert fleet_waits.bg_leaf(100, procs) is None


def test_bg_leaf_cut_at_80():
    got = fleet_waits.bg_leaf(100, BASE + [shell(" ".join(["word"] * 40))])
    assert fleet_waits.BG_MAX == 80
    assert len(got) <= 80 and got.endswith("word")


def test_bg_command(monkeypatch):
    monkeypatch.setattr(fleet_waits.hc, "call", lambda argv: {"process_info": {"shell_pid": 100}})
    monkeypatch.setattr(fleet_waits.hc, "_pick", lambda out, key: out[key])
    monkeypatch.setattr(fleet_waits, "_ps", lambda: BASE + [shell("make all")])
    assert fleet_waits.bg_command("p1") == "make all"


def test_bg_command_failure_gives_none(monkeypatch):
    def boom(argv):
        raise fleet_waits.hc.HerdrError("pane_not_found", "no pane")
    monkeypatch.setattr(fleet_waits.hc, "call", boom)
    assert fleet_waits.bg_command("p1") is None


# --- fleet_wait_missing_output_2002 ---------------------------------------------------------------------------------
# #2002: flag a missing declared output for research and writer workers on DONE and DONE_WITH_CONCERNS.

def _make_worker_2002(world, role, wid="W1", cwd=None):
    p = world.sd / "fleet.json"
    d = json.loads(p.read_text())
    d["workers"][wid]["role"] = role
    d["workers"][wid]["one_turn"] = True
    if cwd is not None:
        d["workers"][wid].setdefault("launch", {})["cwd"] = str(cwd)
    p.write_text(json.dumps(d))


def _send_and_finish_2002(world, role, brief_text, reply_text, label="R1", create=None, after_send=None, wid="W1"):
    _make_worker_2002(world, role, wid=wid)
    brief = world.sd / "briefs" / f"{label}.md"
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text(brief_text, encoding="utf-8")
    io.send_brief(world.sd, wid, brief, label=label)
    if after_send is not None:
        after_send(brief)
    if create is not None:
        create()
    w = json.loads((world.sd / "fleet.json").read_text())["workers"][wid]
    res = io._finish(world.sd, wid, w, reply_text, "transcript")
    jp = world.sd / "fleet" / "reports" / f"{label}.json"
    mp = world.sd / "fleet" / "reports" / f"{label}.md"
    return res, json.loads(jp.read_text()), mp


@pytest.mark.parametrize("role", ["research", "writer"])
@pytest.mark.parametrize("status", ["DONE", "DONE_WITH_CONCERNS"])
def test_missing_declared_output_warns_human_and_machine_2002(fleet_io_world, capsys, role, status):
    expected = fleet_io_world.proj / "notes" / f"{role}-{status}.md"
    reply = (
        f"Answer body preserved for recovery.\nStatus: {status}\n"
        f"```json\n{json.dumps({'status': status, 'files': [], 'tests': '', 'concerns': ['c1'] if status == 'DONE_WITH_CONCERNS' else [], 'summary': 'answered inline', 'findings': []})}\n```\n"
    )
    res, saved, mp = _send_and_finish_2002(fleet_io_world, role, f"Write answer.\nOutput: notes/{role}-{status}.md\n", reply, label=f"{role[:1]}{status[:1]}")
    cap = capsys.readouterr()
    assert res["status"] == status and saved["status"] == status
    assert res["missing_output"] == str(expected) and saved["missing_output"] == str(expected)
    assert f" missing_output={expected}" in cap.out
    assert f"warning: declared output missing; answer saved in {mp}" in cap.err
    assert "Answer body preserved for recovery." in mp.read_text() and saved["summary"] == "answered inline"


def test_research_done_with_concerns_no_concerns_prints_recovery_path_once_2002(fleet_io_world, capsys):
    expected = fleet_io_world.proj / "notes" / "missing.md"
    reply = "Inline answer.\nStatus: DONE_WITH_CONCERNS\n"
    res, saved, mp = _send_and_finish_2002(fleet_io_world, "research", "Look.\nOutput: notes/missing.md\n", reply, label="R2")
    cap = capsys.readouterr()
    assert res["missing_output"] == str(expected) and saved["missing_output"] == str(expected)
    assert f"DONE_WITH_CONCERNS without concerns: read {mp}" in cap.out
    assert "warning: declared output missing\n" in cap.err
    assert str(mp) not in cap.err


@pytest.mark.parametrize("role", ["research", "writer"])
@pytest.mark.parametrize("content", ["real content\n", ""])
def test_present_output_does_not_warn_2002(fleet_io_world, capsys, role, content):
    out = fleet_io_world.proj / "notes" / "present.md"

    def make():
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(content, encoding="utf-8")

    res, saved, _ = _send_and_finish_2002(fleet_io_world, role, "Write.\nOutput: notes/present.md\n", "Status: DONE\n", label="R3", create=make)
    cap = capsys.readouterr()
    assert "missing_output" not in res and "missing_output" not in saved
    assert "missing_output=" not in cap.out and "declared output missing" not in cap.err


def test_research_without_output_does_not_warn_2002(fleet_io_world, capsys):
    res, saved, _ = _send_and_finish_2002(fleet_io_world, "research", "Just investigate.\n", "Status: DONE\n", label="R4")
    cap = capsys.readouterr()
    assert "missing_output" not in res and "missing_output" not in saved
    assert "missing_output=" not in cap.out and "declared output missing" not in cap.err


def test_legacy_record_without_declared_output_skips_warning_2002(fleet_io_world, capsys):
    brief = fleet_io_world.sd / "briefs" / "legacy.md"
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text("Write.\nOutput: notes/never-created.md\n", encoding="utf-8")
    _make_worker_2002(fleet_io_world, "research")
    w = json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]
    w.update({"task": "R5", "brief": str(brief), "launch": {"argv": ["--allowedTools", f"Edit(/{fleet_io_world.proj}/notes/never-created.md)"]}})
    w.pop("declared_output", None)
    res = io._finish(fleet_io_world.sd, "W1", w, "Status: DONE\n", "transcript")
    saved = json.loads((fleet_io_world.sd / "fleet" / "reports" / "R5.json").read_text())
    cap = capsys.readouterr()
    assert "missing_output" not in res and "missing_output" not in saved
    assert "missing_output=" not in cap.out and "declared output missing" not in cap.err


@pytest.mark.parametrize("status", ["BLOCKED", "NEEDS_CONTEXT", "UNKNOWN"])
def test_non_success_statuses_do_not_warn_2002(fleet_io_world, capsys, status):
    text = f"Status: {status}\n" if status != "UNKNOWN" else "no status here\n"
    res, saved, _ = _send_and_finish_2002(fleet_io_world, "research", "Look.\nOutput: notes/gone.md\n", text, label="R6")
    cap = capsys.readouterr()
    assert "missing_output" not in res and "missing_output" not in saved
    assert "missing_output=" not in cap.out and "declared output missing" not in cap.err


def test_directory_broken_symlink_deleted_symlink_and_escaped_symlink_warn_2002(fleet_io_world, tmp_path, capsys):
    # Directory at declared path
    d = fleet_io_world.proj / "notes" / "as_dir.md"
    d.mkdir(parents=True)
    res, saved, _ = _send_and_finish_2002(fleet_io_world, "writer", "Output: notes/as_dir.md\n", "Status: DONE\n", label="Wdir")
    assert res["missing_output"] == str(d) and saved["missing_output"] == str(d)
    capsys.readouterr()

    # Broken symlink at declared path
    broken = fleet_io_world.proj / "notes" / "broken.md"
    broken.symlink_to(fleet_io_world.proj / "notes" / "no-such-target.md")
    res, saved, _ = _send_and_finish_2002(fleet_io_world, "writer", "Output: notes/broken.md\n", "Status: DONE\n", label="Wbrk")
    assert res["missing_output"] == str(broken) and saved["missing_output"] == str(broken)
    capsys.readouterr()

    # Deleted symlink whose target still exists
    target = fleet_io_world.proj / "notes" / "real.md"
    target.write_text("still here\n")
    link = fleet_io_world.proj / "notes" / "latest.md"
    link.symlink_to(target)
    res, saved, _ = _send_and_finish_2002(fleet_io_world, "writer", "Output: notes/latest.md\n", "Status: DONE\n", label="Wdel", after_send=lambda _: link.unlink())
    assert res["missing_output"] == str(link) and saved["missing_output"] == str(link)
    capsys.readouterr()

    # Symlink retargeted outside allowed roots after dispatch
    outside = tmp_path / "outside.md"
    outside.write_text("escape\n")
    link2 = fleet_io_world.proj / "notes" / "escape.md"
    link2.symlink_to(target)

    def retarget(_):
        link2.unlink()
        link2.symlink_to(outside)

    res, saved, _ = _send_and_finish_2002(fleet_io_world, "writer", "Output: notes/escape.md\n", "Status: DONE\n", label="Wesc", after_send=retarget)
    assert res["missing_output"] == str(link2) and saved["missing_output"] == str(link2)


def test_brief_deleted_after_send_still_checks_frozen_declaration_2002(fleet_io_world, capsys):
    expected = fleet_io_world.proj / "notes" / "frozen.md"
    res, saved, _ = _send_and_finish_2002(fleet_io_world, "research", "Output: notes/frozen.md\n", "Status: DONE\n", label="Rfroz", after_send=lambda b: b.unlink())
    assert res["missing_output"] == str(expected) and saved["missing_output"] == str(expected)


def test_busy_keep_preserves_and_explicit_none_clears_declared_output_2002(fleet_io_world):
    _make_worker_2002(fleet_io_world, "research")
    fleet_wire._busy(fleet_io_world.sd, "W1", "R1", 1000, "/b.md", declared_output="/tmp/a.md")
    assert json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]["declared_output"] == "/tmp/a.md"
    # Restore omits declared_output -> preserved
    fleet_wire._busy(fleet_io_world.sd, "W1", "R1", 2000, "/b.md")
    assert json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]["declared_output"] == "/tmp/a.md"
    # Task-ID send passes explicit None -> cleared
    fleet_wire._busy(fleet_io_world.sd, "W1", "T1", 3000, None, declared_output=None)
    assert json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]["declared_output"] is None


def test_other_role_and_remote_worker_do_not_warn_2002(fleet_io_world, capsys):
    w_imp = {**json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"], "role": "implementer", "task": "T9", "declared_output": str(fleet_io_world.proj / "notes/x.md")}
    r1 = io._finish(fleet_io_world.sd, "W1", w_imp, "Status: DONE\n", "transcript")
    w_rem = {**w_imp, "role": "research", "machine": "m1", "task": "R9"}
    r2 = io._finish(fleet_io_world.sd, "W1", w_rem, "Status: DONE\n", "transcript")
    cap = capsys.readouterr()
    assert "missing_output" not in r1 and "missing_output" not in r2
    assert "declared output missing" not in cap.err


def test_worktree_launch_cwd_present_output_does_not_warn_2002(fleet_io_world, tmp_path, capsys):
    wt = tmp_path / "wt"
    wt.mkdir()
    _make_worker_2002(fleet_io_world, "writer", cwd=wt)
    brief = fleet_io_world.sd / "briefs" / "wt.md"
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text("Output: docs/out.md\n", encoding="utf-8")
    io.send_brief(fleet_io_world.sd, "W1", brief, label="Wwt")
    out = wt / "docs" / "out.md"
    out.parent.mkdir(parents=True)
    out.write_text("ok\n")
    w = json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]
    res = io._finish(fleet_io_world.sd, "W1", w, "Status: DONE\n", "transcript")
    assert "missing_output" not in res and "declared output missing" not in capsys.readouterr().err
