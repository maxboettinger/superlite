# tests/scripts/test_fleet_wait_bg_1180.py - a turn that ended while the worker's own background work runs is no answer; a missing stop record is read from the transcript (#1180)
import json
import os

import pytest
from test_fleet_io import rec, user, assistant  # noqa: F401  (world is a fixture)
from helpers.fleet import fleet_io_world as world, io  # noqa: F401  (world is a fixture)
from superlite.fleet import panes as _fleet_panes  # noqa: E402
from test_fleet_wait_stale_stop_1165 import NOTE, REPORT, at, prompts, sent

PAUSED = "Dry run started. I'll pick up when it finishes.\nStatus: DONE_WITH_CONCERNS"
LEFTOVERS = "> Uncommitted work. Do /commit-merge now?"


def stops(world, tr, *ts, **extra):  # stop records at the given ms; EXTRA (bg) goes on each
    (world.sd / "metrics.jsonl").write_text("".join(json.dumps({"ev": "stop", "t": t, "agent_id": "W1", "type": "x", "transcript": str(tr), "last": "x", **extra}) + "\n" for t in ts))


def turn(world, tmp_path, text, **extra):  # send T3 to W1, one turn answering TEXT, its stop record
    s = sent(world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    items = [at(user("# Task T3"), base + 0.1), at(assistant(text), base + 1)]
    rec(tr, *items); stops(world, tr, s + 1500, **extra)
    return s, tr, items


def worker(world):
    return json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]


def report_json(world, rid="T3"):
    return json.loads((world.sd / "fleet" / "reports" / f"{rid}.json").read_text())


def test_waiting_bg_examples():
    assert io.waiting_bg({"ev": "stop", "t": 5, "bg": True}) is True
    assert io.waiting_bg({"ev": "stop", "t": 5}) is False
    assert io.waiting_bg(None) is False


def test_bg_stop_with_status_is_held(world, tmp_path, capsys):
    turn(world, tmp_path, PAUSED, bg=True); world.fh.states = [{"sl-proj-w1": "idle"}]
    capsys.readouterr(); n = len(prompts(world))  # the send's own prompt is not an ask
    assert io.wait(world.sd, ["W1"], 30000) == []
    out = capsys.readouterr().out
    assert out.count("W1 T3 IDLE-BG") == 1 and "TIMEOUT W1" in out and len(prompts(world)) == n
    assert not (world.sd / "fleet" / "reports" / "T3.md").exists() and worker(world)["state"] == "busy"


def test_bg_hold_ends_on_next_stop(world, tmp_path):
    s, tr, items = turn(world, tmp_path, PAUSED, bg=True); world.fh.states = [{"sl-proj-w1": "idle"}]
    assert io.wait(world.sd, ["W1"], 30000) == []
    base = s / 1000
    rec(tr, *items, at(NOTE, base + 60), at(assistant(REPORT), base + 61))
    with (world.sd / "metrics.jsonl").open("a") as f:
        f.write(json.dumps({"ev": "stop", "t": s + 61500, "agent_id": "W1", "type": "x", "transcript": str(tr), "last": "x"}) + "\n")
    out = io.wait(world.sd, ["W1"], 30000)
    assert [(r["id"], r["status"]) for r in out] == [("W1", "DONE")]


def test_bg_stop_without_status_not_asked(world, tmp_path, capsys):
    turn(world, tmp_path, "Build runs in the background.", bg=True); world.fh.states = [{"sl-proj-w1": "done"}]
    capsys.readouterr(); n = len(prompts(world))
    assert io.wait(world.sd, ["W1"], 30000) == []
    assert "ASKED" not in capsys.readouterr().out and len(prompts(world)) == n


def test_bg_false_stop_unchanged(world, tmp_path):
    turn(world, tmp_path, REPORT, bg=False); world.fh.states = [{"sl-proj-w1": "idle"}]
    t0 = world.clock.t[0]
    out = io.wait(world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["DONE"] and world.clock.t[0] == t0


def test_bg_blocked_pane_reported(world, tmp_path, capsys):
    turn(world, tmp_path, "Build runs in the background.", bg=True); world.fh.states = [{"sl-proj-w1": "blocked"}]
    out = io.wait(world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["BLOCKED-UI"] and "IDLE-BG" not in capsys.readouterr().out


def test_bg_dead_agent(world, tmp_path, capsys):
    turn(world, tmp_path, "Build runs in the background.", bg=True); world.fh.states = [{}]; world.fh.gone.add("sl-proj-w1")
    out = io.wait(world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["DEAD"] and "W1 T3 DEAD" in capsys.readouterr().out


def test_bg_unlisted_live_agent_probed_every_probe_ms(world, tmp_path):  # an unlisted agent herdr still knows stays held
    turn(world, tmp_path, PAUSED, bg=True); world.fh.states = [{}]
    assert io.wait(world.sd, ["W1"], 30000) == []
    assert sum(1 for c in world.fh.calls if c[0] == "agent_state") == 4 and worker(world)["state"] == "busy"


def test_stopped_bg_label(world):
    s = sent(world)
    renamed = lambda: world.fh.calls[-1][1][-1]
    assert io.stopped(world.sd, "W1", s + 10, bg=True) is True and renamed().endswith("W1 idle with background work")
    assert io.stopped(world.sd, "W1", s + 10) is True and renamed().endswith("W1 reported, waiting for coordinator")
    assert io.main(["stopped", "W1", "--sd", str(world.sd), "--t", str(s + 10), "--bg"]) == 0 and renamed().endswith("W1 idle with background work")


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


def test_lead_question_json_gives_needs_decision(world, tmp_path, capsys):
    s, q = lead(world, tmp_path)
    out = io.wait(world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["NEEDS_DECISION"] and out[0]["question"] == str(q.resolve())
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("W1 lead-b "))
    assert line.startswith("W1 lead-b NEEDS_DECISION ") and line.endswith(f"question={q.resolve()}")
    j = report_json(world, "lead-b")
    assert j["status"] == "NEEDS_DECISION" and j["status_reported"] == "UNKNOWN"


def test_lead_old_question_json_stays_unknown(world, tmp_path, capsys):
    s, q = lead(world, tmp_path)
    old = s / 1000 - 60; os.utime(q, (old, old))
    out = io.wait(world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["UNKNOWN"] and "question" not in out[0]
    assert "question=" not in capsys.readouterr().out and report_json(world, "lead-b")["status"] == "UNKNOWN"


def test_screen_branch_reads_transcript(world, tmp_path, capsys):
    s = sent(world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    rec(tr, at(user("# Task T3"), base + 0.5), at(assistant(REPORT), base + 2), at(assistant(LEFTOVERS), base + 3))
    stops(world, tr, s - 5000); world.fh.states = [{"sl-proj-w1": "done"}]; world.fh.screen = "no status here\n"
    capsys.readouterr(); n = len(prompts(world))
    out = io.wait(world.sd, ["W1"], 30000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "transcript")] and report_json(world)["source"] == "transcript"
    assert "ASKED" not in capsys.readouterr().out and len(prompts(world)) == n


def test_screen_branch_old_turn_ignored(world, tmp_path, capsys):
    s = sent(world); tr = tmp_path / "w1.jsonl"; base = s / 1000
    rec(tr, at(user("# Task T3"), base - 10), at(assistant(REPORT), base - 9))
    stops(world, tr, s - 5000); world.fh.states = [{"sl-proj-w1": "done"}]; world.fh.screen = "no status here\n"
    capsys.readouterr(); n = len(prompts(world))
    assert io.wait(world.sd, ["W1"], 15000) == []
    assert "W1 T3 ASKED" in capsys.readouterr().out and len(prompts(world)) == n + 1


def test_bg_blocked_pane_with_status_reported(world, tmp_path):  # the paused text's status never hides the dialog
    turn(world, tmp_path, PAUSED, bg=True); world.fh.states = [{"sl-proj-w1": "blocked"}]
    out = io.wait(world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["BLOCKED-UI"] and not (world.sd / "fleet" / "reports" / "T3.md").exists()


def test_bg_signed_out_stop_reported(world, tmp_path, capsys):  # a sign-in error is not background work to wait for
    err = "Not logged in · Please run /login"
    turn(world, tmp_path, err, bg=True, last=err); world.fh.states = [{"sl-proj-w1": "idle"}]
    out = io.wait(world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["BLOCKED-UI"] and "(signed out:" in capsys.readouterr().out


@pytest.mark.parametrize("said,reported", [("Waiting for main.", "UNKNOWN"), (PAUSED, "DONE_WITH_CONCERNS")])
def test_lead_bg_stop_with_question_reports_needs_decision(world, tmp_path, capsys, said, reported):
    s, q = lead(world, tmp_path, said, bg=True); world.fh.states = [{"sl-proj-w1": "working"}]
    t0 = world.clock.t[0]
    out = io.wait(world.sd, ["W1"], 30000)
    assert [r["status"] for r in out] == ["NEEDS_DECISION"] and out[0]["question"] == str(q.resolve()) and world.clock.t[0] == t0
    printed = capsys.readouterr().out
    line = next(x for x in printed.splitlines() if x.startswith("W1 lead-b "))
    assert "IDLE-BG" not in printed and line.startswith("W1 lead-b NEEDS_DECISION ") and line.endswith(f"question={q.resolve()}")
    j = report_json(world, "lead-b")
    assert j["status"] == "NEEDS_DECISION" and j["status_reported"] == reported


def test_lead_bg_stop_with_old_question_is_held(world, tmp_path, capsys):
    s, q = lead(world, tmp_path, bg=True); world.fh.states = [{"sl-proj-w1": "idle"}]
    old = s / 1000 - 60; os.utime(q, (old, old))
    assert io.wait(world.sd, ["W1"], 30000) == []
    assert "W1 lead-b IDLE-BG" in capsys.readouterr().out and worker(world)["state"] == "busy"


def test_ended_stop_holds_bg(world, tmp_path, capsys, monkeypatch):
    import fleet
    s, tr, items = turn(world, tmp_path, PAUSED, bg=True); world.fh.states = [{"sl-proj-w1": "idle"}]
    w = worker(world)
    assert fleet._ended_stop(world.sd, "W1", w) is None
    capsys.readouterr()
    assert fleet.main(["report", "W1", "--plan", str(world.plan)]) == 1
    assert "is busy" in capsys.readouterr().err
    monkeypatch.setattr(_fleet_panes, "agent_gone", lambda *a, **k: False)
    monkeypatch.setattr(fleet, "_follow", lambda *a, **k: None)
    fleet.main(["status", "--plan", str(world.plan)])
    out = capsys.readouterr().out
    assert "W1 busy" in out and "reported" not in out


def test_ended_stop_bg_lead_question_is_answer(world, tmp_path):
    import fleet
    s, q = lead(world, tmp_path, bg=True)
    got = fleet._ended_stop(world.sd, "W1", worker(world))
    assert got is not None and got["bg"] is True


def test_ended_stop_next_plain_stop_counts(world, tmp_path):
    import fleet
    s, tr, items = turn(world, tmp_path, PAUSED, bg=True)
    with (world.sd / "metrics.jsonl").open("a") as f:
        f.write(json.dumps({"ev": "stop", "t": s + 2500, "agent_id": "W1", "type": "x", "transcript": str(tr), "last": "x"}) + "\n")
    got = fleet._ended_stop(world.sd, "W1", worker(world))
    assert got is not None and got["t"] == s + 2500 and "bg" not in got


def bg_turn(world, tmp_path, text, age_ms):  # a bg stop record AGE_MS before now
    s, tr, items = turn(world, tmp_path, text, bg=True); world.fh.states = [{"sl-proj-w1": "idle"}]
    world.clock.t[0] = s + 1500 + age_ms
    return s


def test_bg_complete_report_collected_after_bg_ms(world, tmp_path):
    bg_turn(world, tmp_path, REPORT, io.BG_MS + 1000)
    out = io.wait(world.sd, ["W1"], 30000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "transcript")] and worker(world)["state"] != "busy"


def test_bg_complete_report_held_before_bg_ms(world, tmp_path, capsys):
    bg_turn(world, tmp_path, REPORT, 1000)
    assert io.wait(world.sd, ["W1"], 30000) == []
    out = capsys.readouterr().out
    assert out.count("W1 T3 IDLE-BG") == 1 and "TIMEOUT W1" in out


def test_bg_status_without_json_held(world, tmp_path, capsys):
    bg_turn(world, tmp_path, PAUSED, io.BG_MS + 1000)
    assert io.wait(world.sd, ["W1"], 30000) == []
    assert "W1 T3 IDLE-BG" in capsys.readouterr().out and worker(world)["state"] == "busy"


def test_idle_bg_line_names_command(world, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(io, "_bg_command", lambda *a: "cat > notes.txt")
    bg_turn(world, tmp_path, PAUSED, 1000)
    io.wait(world.sd, ["W1"], 30000)
    assert "W1 T3 IDLE-BG (its turn ended while its own background work runs: cat > notes.txt; waiting for that work's notification, or 5 min for a complete report)\n" in capsys.readouterr().out


def test_idle_bg_line_without_command(world, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(io, "_bg_command", lambda *a: None)
    bg_turn(world, tmp_path, PAUSED, 1000)
    io.wait(world.sd, ["W1"], 30000)
    assert "W1 T3 IDLE-BG (its turn ended while its own background work runs; waiting for that work's notification, or 5 min for a complete report)\n" in capsys.readouterr().out


def test_bg_complete_report_held_while_working(world, tmp_path):  # Herdr shows the notification turn running: no collection
    bg_turn(world, tmp_path, REPORT, io.BG_MS + 1000); world.fh.states = [{"sl-proj-w1": "working"}]
    assert io.wait(world.sd, ["W1"], 30000) == [] and worker(world)["state"] == "busy"
