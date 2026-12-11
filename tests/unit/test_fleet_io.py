"""Fleet io: task messages, reports and delivery."""
from __future__ import annotations

import json
import os
import pytest
import subprocess
import sys
import time
import types
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from _fixtures import FIXTURES
from helpers import make_plan, SCRIPTS
from helpers.fleet import FleetIoFakeHerdr as FakeHerdr, fleet_io_world, io
from helpers.hooks import run_hook

from unit.fleet_support import (
    assistant, fake, FakeBackend, HOOK, lead, no_herdr, prompts, put, rec, script, setw, stop, stop_at, transcript,
    user,
)

from superlite.fleet import (
    cli as fleet, io as fleet_io, report as fleet_report, state as fleet_state, wire as fleet_wire, worker_backend,
)
from superlite.workflow import plan_tools


# --- fleet_io -------------------------------------------------------------------------------------------------------

REAL = os.environ.get("SUPERLITE_REAL") == "1"


def test_task_message_shape(fleet_io_world):
    m = fleet_io.task_message(fleet_io_world.plan, ["T3"], "/sl/sl", "/sl")
    assert m.startswith("# Task T3") and "SUPERLITE=/sl" in m and f"PLAN={fleet_io_world.plan.resolve()}" in m
    assert f"/sl/sl task T3 --plan {fleet_io_world.plan.resolve()}" in m and "Owns:" in m and "Do not touch: any other file (1 files belong to other tasks;" in m and "src/d.py" not in m
    assert "/sl/sl run_tests --fast tests/test_c.py --task T3 --background" in m and "Status: DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED" in m


def test_haiku_message_inlines_block(fleet_io_world):
    assert "### T3" in fleet_io.task_message(fleet_io_world.plan, ["T3"], "/sl/sl", "/sl", tier="haiku")


LEFTOVERS = "> \u26a0\ufe0f **Uncommitted work. Do /commit-merge now?**"


def test_report_skips_trailing_user_block(fleet_io_world, tmp_path, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]
    tr = tmp_path / "w1.jsonl"
    rec(tr, user("task"), assistant({"type": "tool_use", "id": "t1", "name": "Bash", "input": {}}), user([{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]),
        assistant("Status: DONE\nFiles: a.py"), HOOK, assistant(LEFTOVERS))
    assert fleet_io.report_text(tr) == "Status: DONE\nFiles: a.py"
    (fleet_io_world.sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": sent + 10, "agent_id": "W1", "type": "x", "transcript": str(tr), "last": LEFTOVERS}) + "\n")
    fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    out = fleet_io.wait(fleet_io_world.sd, ["W1"], 5000)
    assert out[0]["status"] == "DONE" and "W1 T3 DONE" in capsys.readouterr().out
    assert (fleet_io_world.sd / "fleet" / "reports" / "T3.md").read_text() == "Status: DONE\nFiles: a.py"


def test_report_falls_back_to_last_text(tmp_path):
    tr = tmp_path / "t.jsonl"; rec(tr, user("task"), assistant("working..."), assistant("All set"))
    assert fleet_io.report_text(tr) == "All set"
    assert fleet_io.report_text(tmp_path / "missing.jsonl") == ""


def test_report_stays_in_latest_turn(tmp_path):
    tr = tmp_path / "t.jsonl"
    rec(tr, user("first task"), assistant("Status: DONE"), user([{"type": "text", "text": "second task"}]), assistant("Status: BLOCKED - no tests"))
    assert fleet_io.report_text(tr) == "Status: BLOCKED - no tests"
    rec(tr, user("first task"), assistant("Status: DONE"), user("second task"), assistant("still working"))
    assert fleet_io.report_text(tr) == "still working"


def test_report_survives_a_broken_json_line_in_the_latest_turn(tmp_path):
    tr = tmp_path / "t.jsonl"
    tr.write_text(json.dumps(user("task")) + "\n" + json.dumps(assistant("Status: DONE")) + "\n{broken json\n" + json.dumps(assistant("Files: a.py")) + "\n", encoding="utf-8")
    assert fleet_io.report_text(tr) == "Status: DONE"


def test_report_empty_turn_returns_empty_and_wait_reports_unknown(fleet_io_world, tmp_path):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]
    tr = tmp_path / "w1.jsonl"; rec(tr, user("task"), assistant("Status: DONE"), user("next"), assistant({"type": "tool_use", "id": "t1", "name": "Bash", "input": {}}))
    assert fleet_io.report_text(tr) == ""
    (fleet_io_world.sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": sent + 10, "agent_id": "W1", "type": "x", "transcript": str(tr), "last": "Status: BLOCKED - from last"}) + "\n")
    fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    assert fleet_io.wait(fleet_io_world.sd, ["W1"], 30000)[0]["status"] == "UNKNOWN"
    md = (fleet_io_world.sd / "fleet" / "reports" / "T3.md").read_text()
    assert "Status: BLOCKED - from last" in md.split("Stop record line (cut at 160 chars, not the report):")[1] and "Status: BLOCKED - from last" not in md.split("Stop record line")[0]


def test_verify_line_lists_test_folder_files(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T2", "owns": "scripts/test_layers.py, tests/scripts/test_test_layers.py, docs/testing.md"}, {"id": "T5", "owns": "src/a_test.go, src/a.go"}, {"id": "T6", "owns": "src/x.py, docs/x.md"}])
    assert "`/sl/sl run_tests --fast tests/scripts/test_test_layers.py --task T2 --background`" in fleet_io.task_message(plan, ["T2"], "/sl/sl", "/sl")
    assert "run_tests --fast src/a_test.go --task T5 --background" in fleet_io.task_message(plan, ["T5"], "/sl/sl", "/sl")
    assert "run_tests --fast src/x.py --task T6 --background" in fleet_io.task_message(plan, ["T6"], "/sl/sl", "/sl")


def test_verify_line_skips_fixture_data_in_test_folder(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T2", "owns": "src/h.py, tests/scripts/test_h.py, tests/scripts/fixtures/fleet/herdr"}, {"id": "T3", "owns": "src/h.py, tests/scripts/fixtures/fleet/herdr"}])
    assert "run_tests --fast tests/scripts/test_h.py --task T2 --background" in fleet_io.task_message(plan, ["T2"], "/sl/sl", "/sl")
    m = fleet_io.task_message(plan, ["T3"], "/sl/sl", "/sl")
    assert "run_tests --fast src/h.py --task T3" in m and "run_tests --fast src/h.py tests/scripts/fixtures" not in m


def test_send_marks_busy_and_prompts_until_working(fleet_io_world, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    c = fleet_io_world.fh.calls[0]; assert c[:2] == ("prompt", "sl-proj-w1") and c[3] == ["working"] and "# Task T3" in c[2]
    assert json.loads((fleet_io_world.sd / "pool.json").read_text())["agents"][0]["busy"] is True
    w = json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]; assert (w["state"], w["task"]) == ("busy", "T3")
    assert "W1 T3 sent" in capsys.readouterr().out


def test_concurrent_sends_keep_both_pool_busy_flags(fleet_io_world, monkeypatch):
    import threading
    from superlite.orchestrator import pool as poolmod
    real = poolmod.load
    monkeypatch.setattr(poolmod, "load", lambda p: (lambda d: (time.sleep(0.2), d)[1])(real(p)))
    ts = [threading.Thread(target=fleet_io.send, args=(fleet_io_world.sd, fleet_io_world.plan, w, [t], "/sl/sl", "/sl")) for w, t in (("W1", "T3"), ("W2", "T4"))]
    [x.start() for x in ts]; [x.join() for x in ts]
    ag = {a["id"]: a for a in json.loads((fleet_io_world.sd / "pool.json").read_text())["agents"]}
    assert ag["W1"]["busy"] is True and ag["W2"]["busy"] is True


def test_wait_reads_report_from_transcript(fleet_io_world, tmp_path, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]
    tr = tmp_path / "w1.jsonl"; transcript(tr, "Status: DONE\nFiles changed: src/c.py")
    (fleet_io_world.sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": sent + 10, "agent_id": "W1", "type": "fleet:superlite:implementer", "transcript": str(tr), "last": "Status: DONE"}) + "\n")
    fleet_io_world.fh.states = [{"sl-proj-w1": "working", "sl-proj-w2": "idle"}, {"sl-proj-w1": "done", "sl-proj-w2": "idle"}]
    out = fleet_io.wait(fleet_io_world.sd, ["W1"], 10000)
    assert out == [{"id": "W1", "task": "T3", "status": "DONE", "report": str(fleet_io_world.sd / "fleet" / "reports" / "T3.json"), "source": "transcript", "findings": 0, "role": "implementer"}]
    assert (fleet_io_world.sd / "fleet" / "reports" / "T3.md").read_text() == "Status: DONE\nFiles changed: src/c.py"
    assert f"W1 T3 DONE findings=0 {fleet_io_world.sd / 'fleet' / 'reports' / 'T3.json'}" in capsys.readouterr().out
    assert json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "ready"


def test_wait_ignores_stop_older_than_send(fleet_io_world, tmp_path, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]
    tr = tmp_path / "old.jsonl"; transcript(tr, "Status: DONE old task")
    (fleet_io_world.sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": sent - 5000, "agent_id": "W1", "type": "x", "transcript": str(tr), "last": ""}) + "\n")
    fleet_io_world.fh.screen = "⏺ T3: DONE_WITH_CONCERNS, one flaky test\n"; fleet_io_world.fh.states = [{"sl-proj-w1": "working"}, {"sl-proj-w1": "done"}]
    out = fleet_io.wait(fleet_io_world.sd, ["W1"], 60000)
    assert out[0]["source"] == "screen" and out[0]["status"] == "DONE_WITH_CONCERNS" and "(screen)" in capsys.readouterr().out
    assert "old task" not in (fleet_io_world.sd / "fleet" / "reports" / "T3.md").read_text()


def test_wait_blocked_prints_screen_and_marks_blocked(fleet_io_world, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W2", ["T4"], "/sl/sl", "/sl")
    fleet_io_world.fh.states = [{"sl-proj-w2": "working"}, {"sl-proj-w2": "blocked"}]
    out = fleet_io.wait(fleet_io_world.sd, ["W2"], 10000)
    assert out[0]["status"] == "BLOCKED-UI" and (fleet_io_world.sd / "fleet" / "screens" / "W2.txt").read_text() == fleet_io_world.fh.screen
    o = capsys.readouterr().out; assert f"W2 T4 BLOCKED-UI {fleet_io_world.sd / 'fleet' / 'screens' / 'W2.txt'}" in o and "Allow once?" in o
    assert json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W2"]["state"] == "blocked"


def test_wait_timeout_lists_rest(fleet_io_world, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W2", ["T4"], "/sl/sl", "/sl"); fleet_io_world.fh.states = [{"sl-proj-w2": "working"}]
    assert fleet_io.wait(fleet_io_world.sd, None, 5000) == [] and "TIMEOUT W2" in capsys.readouterr().out


def test_status_parsed_from_lead_line(fleet_io_world, tmp_path):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]
    tr = tmp_path / "w1.jsonl"; transcript(tr, "T3: DONE_WITH_CONCERNS. Files: src/c.py")
    (fleet_io_world.sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": sent + 1, "agent_id": "W1", "type": "x", "transcript": str(tr), "last": ""}) + "\n")
    fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    assert fleet_io.wait(fleet_io_world.sd, ["W1"], 5000)[0]["status"] == "DONE_WITH_CONCERNS"


def test_send_text_and_keys_cli(fleet_io_world):
    assert fleet_io.main(["send", "W1", "--text", "use the fake", "--plan", str(fleet_io_world.plan)]) == 0
    c = [c for c in fleet_io_world.fh.calls if c[0] != "call"][-1]; assert c[:2] == ("prompt", "sl-proj-w1") and c[2].startswith("use the fake") and json.loads((fleet_io_world.sd / "pool.json").read_text())["agents"][0]["busy"] is False
    assert fleet_io.main(["keys", "W1", "Down", "Enter"]) == 0 and fleet_io_world.fh.calls[-1] == ("send_keys", "sl-proj-w1", ["Down", "Enter"])


def test_real_herdr_binary_argv(fleet_io_world, tmp_path, monkeypatch):
    if not REAL:
        pytest.skip("SUPERLITE_REAL=1 runs the real herdr_client against the fake binary")
    from superlite.backends import herdr as herdr_client
    log = tmp_path / "log"; monkeypatch.setenv("SUPERLITE_HERDR_BIN", str(FIXTURES / "fleet" / "herdr")); monkeypatch.setenv("FAKE_HERDR_LOG", str(log))
    monkeypatch.setattr(fleet_io, "hc", herdr_client)
    monkeypatch.setattr(fleet_wire, "hc", herdr_client)
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    logged = [json.loads(l) for l in log.read_text().splitlines()]; argv = logged[0]; assert argv[:3] == ["agent", "prompt", "sl-proj-w1"] and "--until" in argv and "working" in argv
    assert ["pane", "rename", "w6:p1", fleet_io.pane_title(fleet_io_world.sd, "W1", "T3")] in logged  # the real verb reaches the binary
    assert fleet_io.pane_label(fleet_io_world.sd, "W1", "W1 T3") is True


def test_pane_label_without_timeout_passes_no_keyword(fleet_io_world, monkeypatch):
    calls = []; monkeypatch.setattr(fleet_io.hc, "call", lambda args: calls.append(args))
    assert fleet_io.pane_label(fleet_io_world.sd, "W1", "W1 T3") is True and calls == [["pane", "rename", "w6:p1", "W1 T3"]]


def test_wait_blocked_reads_the_screen_by_agent_name(fleet_io_world):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W2", ["T4"], "/sl/sl", "/sl"); fleet_io_world.fh.states = [{"sl-proj-w2": "blocked"}]
    fleet_io.wait(fleet_io_world.sd, ["W2"], 10000)
    assert ("read_screen", "sl-proj-w2") in fleet_io_world.fh.calls


def test_keys_for_an_unknown_worker_is_exit_2(fleet_io_world, capsys):
    assert fleet_io.main(["keys", "W9", "Enter"]) == 2 and "unknown worker" in capsys.readouterr().err and not fleet_io_world.fh.calls


def test_send_reaches_a_worker_record_without_a_stored_name(fleet_io_world):
    data = json.loads((fleet_io_world.sd / "fleet.json").read_text()); del data["workers"]["W1"]["name"]; (fleet_io_world.sd / "fleet.json").write_text(json.dumps(data))
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    assert fleet_io_world.fh.calls[0][:2] == ("prompt", fleet_state.agent_name(fleet_io_world.sd, "W1"))


def test_keys_takes_plan_to_find_the_run(fleet_io_world, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert fleet_io.main(["keys", "W1", "Enter", "--plan", str(fleet_io_world.plan)]) == 0 and fleet_io_world.fh.calls[-1] == ("send_keys", "sl-proj-w1", ["Enter"])


def test_wait_ends_on_a_reported_stop_while_herdr_says_working(fleet_io_world, tmp_path, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]
    tr = tmp_path / "w1.jsonl"; transcript(tr, "Status: BLOCKED - two background calls still run"); stop_at(fleet_io_world, tr, sent + 10)
    fleet_io_world.fh.states = [{"sl-proj-w1": "working"}]
    out = fleet_io.wait(fleet_io_world.sd, ["W1"], 60000)
    assert [(r["status"], r["source"]) for r in out] == [("BLOCKED", "transcript")] and "TIMEOUT" not in capsys.readouterr().out
    assert json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "ready"


def test_wait_keeps_waiting_on_an_unreported_stop_while_working(fleet_io_world, tmp_path, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]
    tr = tmp_path / "w1.jsonl"; transcript(tr, "Verify runs in the background; waiting for it."); stop_at(fleet_io_world, tr, sent + 10)
    fleet_io_world.fh.states = [{"sl-proj-w1": "working"}]
    assert fleet_io.wait(fleet_io_world.sd, ["W1"], 5000) == [] and "TIMEOUT W1" in capsys.readouterr().out
    assert not (fleet_io_world.sd / "fleet" / "reports" / "T3.md").exists()


def test_wait_unreported_stop_on_idle_is_unknown_with_pane_tail(fleet_io_world, tmp_path, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]
    data = json.loads((fleet_io_world.sd / "fleet.json").read_text()); data["workers"]["W1"]["asked"] = sent; (fleet_io_world.sd / "fleet.json").write_text(json.dumps(data))  # already asked once: the second miss is UNKNOWN
    tr = tmp_path / "w1.jsonl"; rec(tr, user("task"), assistant("Verify runs in the background; waiting for it."), HOOK, assistant(LEFTOVERS))
    stop_at(fleet_io_world, tr, sent + 10, last="Verify runs in the background; waiting for it.")
    fleet_io_world.fh.screen = "Status: DONE (an older turn)\n⏺ Waiting for the verify run\n"; fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]
    out = fleet_io.wait(fleet_io_world.sd, ["W1"], 5000)
    assert [(r["status"], r["source"]) for r in out] == [("UNKNOWN", "transcript")]
    md = (fleet_io_world.sd / "fleet" / "reports" / "T3.md").read_text()
    assert md.startswith("UNKNOWN (turn ended without a report)") and LEFTOVERS in md and "Waiting for the verify run" in md
    assert json.loads((fleet_io_world.sd / "fleet" / "reports" / "T3.json").read_text())["status"] == "UNKNOWN"
    o = capsys.readouterr().out; assert "W1 T3 UNKNOWN findings=0" in o and "(turn ended without a report)" in o
    assert ("read_screen", "sl-proj-w1") in fleet_io_world.fh.calls


def test_wait_reads_metrics_once_per_poll(fleet_io_world, monkeypatch):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W2", ["T4"], "/sl/sl", "/sl")
    fleet_io_world.fh.states = [{"sl-proj-w1": "working", "sl-proj-w2": "working"}]
    calls, real = [], fleet_io._stops
    monkeypatch.setattr(fleet_wire, "_stops", lambda sd: calls.append(1) or real(sd))
    assert fleet_io.wait(fleet_io_world.sd, ["W1", "W2"], 5000) == []
    polls = sum(1 for c in fleet_io_world.fh.calls if c == ("agent_states",))
    assert polls >= 2 and len(calls) == polls


def test_latest_stop_takes_a_preread_list(tmp_path):
    stops = [{"ev": "stop", "t": 5, "agent_id": "W1", "transcript": "a"}, {"ev": "stop", "t": 9, "agent_id": "W1", "transcript": "b"}, {"ev": "stop", "t": 7, "agent_id": "W2"}]
    assert fleet_io.latest_stop(tmp_path, "W1", 6, stops)["transcript"] == "b" and fleet_io.latest_stop(tmp_path, "W1", 10, stops) is None
    (tmp_path / "metrics.jsonl").write_text("".join(json.dumps(s) + "\n" for s in stops) + '{"ev": "turn", "t": 8}\nnot json\n{"ev": "stop", "t": "x", "agent_id": "W1"}\n')
    assert fleet_io._stops(tmp_path) == stops and fleet_io.latest_stop(tmp_path, "W2", 0)["t"] == 7


def test_build_task_verifies_with_a_full_run(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T2", "owns": "Sources/App/AppShell.swift", "tests": "build"}, {"id": "T4", "owns": "src/d.py, tests/test_d.py"}])
    m = fleet_io.task_message(plan, ["T2"], "/sl/sl", "/sl")
    assert "`/sl/sl run_tests --full --task T2 --background`" in m and "--fast" not in m and "in the foreground" in m
    assert "run_tests --fast tests/test_d.py --task T4 --background" in fleet_io.task_message(plan, ["T2", "T4"], "/sl/sl", "/sl")


def test_docs_only_task_gets_no_run_tests_line(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T2", "owns": "docs/fleet.md, README.md"}, {"id": "T3", "owns": "tests/scripts/fixtures/fleet/herdr, docs/x.rst"}])
    for tid in ("T2", "T3"):
        m = fleet_io.task_message(plan, [tid], "/sl/sl", "/sl")
        assert "run_tests" not in m and "Verify: no test command (no code file in Owns)" in m


def test_verify_wait_line_runs_in_the_foreground(fleet_io_world):
    assert "then run the printed `wait:` line in the foreground" in fleet_io.task_message(fleet_io_world.plan, ["T3"], "/sl/sl", "/sl")


def test_send_text_appends_the_report_contract(fleet_io_world):
    prompts = lambda: [c for c in fleet_io_world.fh.calls if c[0] == "prompt"]
    fleet_io.send_text(fleet_io_world.sd, "W1", "use the fake")
    assert prompts()[-1][2].startswith("use the fake") and prompts()[-1][2].endswith(fleet_report.WORK)
    for role, want in (("final-reviewer", "recheck\n\n" + fleet_report.REVIEW), ("layer", "recheck")):
        data = json.loads((fleet_io_world.sd / "fleet.json").read_text()); data["workers"]["W2"]["role"] = role; (fleet_io_world.sd / "fleet.json").write_text(json.dumps(data))
        fleet_io.send_text(fleet_io_world.sd, "W2", "recheck")
        assert prompts()[-1][2] == want


def reported(world): return ["pane", "rename", "w6:p1", fleet_io.pane_title(world.sd, "W1", "T3", "reported, waiting for coordinator")]


def test_stopped_labels_the_pane_reported(fleet_io_world):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]
    assert fleet_io.stopped(fleet_io_world.sd, "W1", sent + 10) is True and fleet_io_world.fh.calls[-1] == ("call", reported(fleet_io_world))


def test_stopped_after_wait_uses_the_last_task(fleet_io_world):
    data = json.loads((fleet_io_world.sd / "fleet.json").read_text()); data["workers"]["W1"].update({"state": "ready", "task": None, "last_task": "T3", "sent": 1500}); (fleet_io_world.sd / "fleet.json").write_text(json.dumps(data))
    assert fleet_io.stopped(fleet_io_world.sd, "W1", 2000) is True and fleet_io_world.fh.calls[-1] == ("call", reported(fleet_io_world))


def test_stopped_skips_a_worker_sent_new_work_and_an_unknown_one(fleet_io_world):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]; n = len(fleet_io_world.fh.calls)
    assert fleet_io.stopped(fleet_io_world.sd, "W1", sent - 1) is False and fleet_io.stopped(fleet_io_world.sd, "W9", sent) is False and len(fleet_io_world.fh.calls) == n


def test_stopped_cli_is_exit_0(fleet_io_world):
    assert fleet_io.main(["stopped", "W9", "--sd", str(fleet_io_world.sd), "--t", "5"]) == 0 and fleet_io.main(["stopped", "W1", "--sd", str(fleet_io_world.sd)]) == 0


def hook_env(sd, log):
    return {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_FLEET_AGENT": "superlite:implementer", "SUPERLITE_STATE_DIR": str(sd),
            "SUPERLITE_HERDR_BIN": str(FIXTURES / "fleet" / "herdr"), "FAKE_HERDR_LOG": str(log)}


def test_stop_hook_writes_the_record_then_renames_the_pane(fleet_io_world, tmp_path):
    data = json.loads((fleet_io_world.sd / "fleet.json").read_text()); data["workers"]["W1"].update({"state": "busy", "task": "T3", "sent": 1000}); (fleet_io_world.sd / "fleet.json").write_text(json.dumps(data))
    (fleet_io_world.sd / "stable.json").write_text("{}"); log = tmp_path / "herdr.log"
    stdin = json.dumps({"session_id": "s1", "transcript_path": "/t/w1.jsonl", "last_assistant_message": "Status: DONE"})
    r = run_hook("capture-worker-stop", stdin, hook_env(fleet_io_world.sd, log), fleet_io_world.proj)
    assert r.returncode == 0 and json.loads((fleet_io_world.sd / "metrics.jsonl").read_text().splitlines()[-1])["agent_id"] == "W1"
    assert reported(fleet_io_world) in [json.loads(line) for line in log.read_text().splitlines()]


def test_stop_hook_without_a_fleet_calls_no_herdr(tmp_path):
    sd = tmp_path / "proj" / ".superlite"; sd.mkdir(parents=True); (sd / "stable.json").write_text("{}"); log = tmp_path / "herdr.log"
    r = run_hook("capture-worker-stop", json.dumps({"session_id": "s1", "transcript_path": "/t", "last_assistant_message": "x"}), hook_env(sd, log), sd.parent)
    assert r.returncode == 0 and (sd / "metrics.jsonl").exists() and not log.exists()


# --- remote workers (#919)
@pytest.fixture
def remote(fleet_io_world, monkeypatch):
    d = json.loads((fleet_io_world.sd / "fleet.json").read_text()); d["workers"]["W2"].update({"machine": "box", "role": "research", "state_dir": str(fleet_io_world.sd / "remote" / "W2")})
    (fleet_io_world.sd / "fleet.json").write_text(json.dumps(d))
    frw = types.SimpleNamespace(sent=[], st={"sl-proj-w2": "working"})
    frw.send_brief = lambda sd, wid, brief, label="": (frw.sent.append((wid, brief, label)), label or "Q1")[1]
    frw.states = lambda sd: frw.st
    monkeypatch.setitem(sys.modules, "superlite.fleet.remote_worker", frw)
    return frw


def busy_w2(world):
    d = json.loads((world.sd / "fleet.json").read_text()); d["workers"]["W2"].update({"state": "busy", "task": "Q1", "sent": 2_000_000}); (world.sd / "fleet.json").write_text(json.dumps(d))


def test_machine_of(fleet_io_world, remote):
    assert fleet_io.machine_of(fleet_io_world.sd, "W2") == "box" and fleet_io.machine_of(fleet_io_world.sd, "W1") is None and fleet_io.machine_of(fleet_io_world.sd, "W9") is None


def test_send_brief_remote_hands_off(fleet_io_world, remote, capsys):
    assert fleet_io.send_brief(fleet_io_world.sd, "W2", "/nowhere/q.md", "Q1") == "Q1"
    assert remote.sent == [("W2", "/nowhere/q.md", "Q1")] and capsys.readouterr().out == ""  # the remote module prints the one line


def test_wait_remote_report(fleet_io_world, remote, tmp_path):
    rd = fleet_io_world.sd / "remote" / "W2"; rd.mkdir(parents=True)
    tr = tmp_path / "w2.jsonl"; transcript(tr, "Status: DONE - found it")
    (rd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": 2_000_010, "agent_id": "W2", "type": "x", "transcript": str(tr), "last": ""}) + "\n")
    busy_w2(fleet_io_world)
    out = fleet_io.wait(fleet_io_world.sd, ["W2"], 60000)
    assert [(r["id"], r["status"]) for r in out] == [("W2", "DONE")]


def test_wait_remote_down_not_dead(fleet_io_world, remote, capsys):
    busy_w2(fleet_io_world); remote.st = {"sl-proj-w2": None}; fleet_io_world.fh.gone.add("sl-proj-w2")
    out = fleet_io.wait(fleet_io_world.sd, ["W2"], 20000)
    assert out == [] and "TIMEOUT W2" in capsys.readouterr().out and not any(c[0] == "agent_state" for c in fleet_io_world.fh.calls)


def test_pane_label_remote(fleet_io_world, remote):
    assert fleet_io.pane_label(fleet_io_world.sd, "W2", "t") is True
    assert fleet_io_world.fh.calls[-2:] == [("on", "box"), ("call", ["pane", "rename", "w6:p2", "t"])]


def test_local_wait_unchanged(fleet_io_world, remote):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    fleet_io_world.fh.states = [{"sl-proj-w1": "working"}]
    fleet_io.wait(fleet_io_world.sd, ["W1"], 5000)
    assert not any(c[0] == "on" for c in fleet_io_world.fh.calls) and remote.sent == []


def test_send_text_and_keys_remote_run_on_machine(fleet_io_world, remote):
    fleet_io.send_text(fleet_io_world.sd, "W2", "recheck")
    i = max(i for i, c in enumerate(fleet_io_world.fh.calls) if c[0] == "prompt")
    assert fleet_io_world.fh.calls[i - 1] == ("on", "box")
    fleet_io_world.fh.calls.clear()
    assert fleet_io.main(["keys", "W2", "Enter", "--plan", str(fleet_io_world.plan)]) == 0
    assert fleet_io_world.fh.calls == [("on", "box"), ("send_keys", "sl-proj-w2", ["Enter"])]


# --- remote write workers (#919 part 2)
@pytest.fixture
def rwrite(fleet_io_world, remote, monkeypatch):
    d = json.loads((fleet_io_world.sd / "fleet.json").read_text()); d["workers"]["W2"].update({"role": "implementer", "remote": {"write": True}})
    (fleet_io_world.sd / "fleet.json").write_text(json.dumps(d))
    remote.stopped, remote.tasks = [], []
    remote.stop = lambda sd, wid: remote.stopped.append(wid)
    remote.send_task = lambda sd, wid, plan, tasks, sl: remote.tasks.append((wid, list(tasks)))
    col = types.SimpleNamespace(seen=[], result=None)
    def collect(sd, wid, report):
        col.seen.append((wid, report["status"])); return col.result(report) if col.result else report
    col.collect = collect
    monkeypatch.setitem(sys.modules, "superlite.fleet.remote_collect", col)
    return col


def stop_w2(world, tmp_path, text="Status: DONE\nFiles: src/c.py"):
    rd = world.sd / "remote" / "W2"; rd.mkdir(parents=True, exist_ok=True)
    tr = tmp_path / "w2.jsonl"; transcript(tr, text)
    (rd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": 2_000_010, "agent_id": "W2", "type": "x", "transcript": str(tr), "last": ""}) + "\n")
    d = json.loads((world.sd / "fleet.json").read_text()); d["workers"]["W2"].update({"state": "busy", "task": "T3", "sent": 2_000_000}); (world.sd / "fleet.json").write_text(json.dumps(d))


def test_wait_collects_then_stops(fleet_io_world, remote, rwrite, tmp_path):
    stop_w2(fleet_io_world, tmp_path)
    rwrite.result = lambda r: {**r, "collected": {"applied": ["src/c.py"], "skipped": [], "sha": "abc"}, "concerns": ["remote changes outside the task not applied: docs/n.md"]}
    out = fleet_io.wait(fleet_io_world.sd, ["W2"], 60000)
    rep = json.loads(Path(out[0]["report"]).read_text())
    assert rwrite.seen == [("W2", "DONE")] and rep["status"] == "DONE" and rep["concerns"] == ["remote changes outside the task not applied: docs/n.md"]
    assert remote.stopped == ["W2"] and out[0]["status"] == "DONE"


def test_wait_collect_blocked_report(fleet_io_world, remote, rwrite, tmp_path):
    stop_w2(fleet_io_world, tmp_path)
    rwrite.result = lambda r: {**r, "status": "BLOCKED", "concerns": ["remote worker W2 left no snapshot"]}
    out = fleet_io.wait(fleet_io_world.sd, ["W2"], 60000)
    rep = json.loads(Path(out[0]["report"]).read_text())
    assert out[0]["status"] == "BLOCKED" and rep["status"] == "BLOCKED" and rep["concerns"] == ["remote worker W2 left no snapshot"]
    assert remote.stopped == []


def test_wait_one_turn_remote_write_blocked_collect_keeps_worker(fleet_io_world, remote, rwrite, tmp_path):
    stop_w2(fleet_io_world, tmp_path)
    d = json.loads((fleet_io_world.sd / "fleet.json").read_text()); d["workers"]["W2"]["one_turn"] = True; (fleet_io_world.sd / "fleet.json").write_text(json.dumps(d))
    rwrite.result = lambda r: {**r, "status": "BLOCKED", "concerns": ["remote worker W2 left no snapshot"]}
    out = fleet_io.wait(fleet_io_world.sd, ["W2"], 60000)
    assert out[0]["status"] == "BLOCKED" and remote.stopped == []
    assert "W2" in json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"] and not any(c[0] == "close" for c in fleet_io_world.fh.calls)


def test_wait_needs_context_is_neither_collected_nor_stopped(fleet_io_world, remote, rwrite, tmp_path):
    stop_w2(fleet_io_world, tmp_path, "Status: NEEDS_CONTEXT\nWhich file?")
    out = fleet_io.wait(fleet_io_world.sd, ["W2"], 60000)
    assert out[0]["status"] == "NEEDS_CONTEXT" and rwrite.seen == [] and remote.stopped == []


def test_wait_read_only_remote_not_collected(fleet_io_world, remote, rwrite, tmp_path):
    d = json.loads((fleet_io_world.sd / "fleet.json").read_text()); d["workers"]["W2"].update({"role": "research", "remote": {}}); (fleet_io_world.sd / "fleet.json").write_text(json.dumps(d))
    stop_w2(fleet_io_world, tmp_path)
    out = fleet_io.wait(fleet_io_world.sd, ["W2"], 60000)
    assert out[0]["status"] == "DONE" and rwrite.seen == [] and remote.stopped == []


def test_send_remote_write_hands_off(fleet_io_world, remote, rwrite, capsys):
    assert fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W2", ["T3"], "/sl/sl", "/sl") == "T3"
    assert remote.tasks == [("W2", ["T3"])] and not any(c[0] == "prompt" for c in fleet_io_world.fh.calls)


# --- fleet_io_ask_470 -----------------------------------------------------------------------------------------------

REPORT_JSON = {"status": "DONE", "files": ["src/c.py"], "tests": "3 passed", "red": "", "findings": [], "summary": "ok"}
REPORT = "Status: DONE\n```json\n" + json.dumps(REPORT_JSON) + "\n```"
NOTE = {"type": "user", "origin": {"kind": "task-notification"}, "message": {"content": "<task-notification>\n<task-id>a1</task-id>\n</task-notification>"}}
STATUSES = "Status: <DONE|DONE_WITH_CONCERNS|NEEDS_CONTEXT|BLOCKED>"


def worker(world, wid="W1"):
    return json.loads((world.sd / "fleet.json").read_text())["workers"][wid]


def sent_t3(world, tmp_path, *items, last="", state="idle", wid="W1", lag=10):
    io.send(world.sd, world.plan, wid, ["T3"], "/sl/sl", "/sl"); sent = world.clock.t[0]
    tr = tmp_path / "w1.jsonl"; rec(tr, *(items or (user("task"), assistant("Verify runs in the background."))))
    stop_at(world, tr, sent + lag, last=last)
    world.fh.states = [{"sl-proj-w1": state}]
    return sent, tr


def test_task_notification_does_not_start_a_turn(tmp_path):
    tr = tmp_path / "t.jsonl"
    rec(tr, user("task"), assistant(REPORT), NOTE, assistant("Background run done."))
    assert io.report_text(tr) == REPORT
    bare = {k: v for k, v in NOTE.items() if k != "origin"}
    rec(tr, user("task"), assistant(REPORT), bare, assistant("Background run done."))
    assert io.report_text(tr) == REPORT


def test_json_report_beats_a_later_bare_status(tmp_path):
    tr = tmp_path / "t.jsonl"
    rec(tr, user("task"), assistant(REPORT), HOOK, assistant("Uncommitted work warning\nStatus: DONE"))
    assert io.report_text(tr) == REPORT


def test_new_sender_turn_bounds_the_report(tmp_path):
    tr = tmp_path / "t.jsonl"
    rec(tr, user("task 1"), assistant(REPORT), user("task 2"), assistant("working on it"))
    assert io.report_text(tr) == "working on it"


def test_unreported_idle_stop_is_asked_once(fleet_io_world, tmp_path, capsys):
    sent, _ = sent_t3(fleet_io_world, tmp_path)
    assert io.wait(fleet_io_world.sd, ["W1"], 5000) == []
    assert "W1 T3 ASKED (turn ended without a report; asked once)" in capsys.readouterr().out
    ps = prompts(fleet_io_world)
    assert len(ps) == 2 and ps[-1][2].startswith(io.ASK) and STATUSES in ps[-1][2]
    w = worker(fleet_io_world); assert w["asked"] == w["sent"] and w["sent"] >= sent and w["state"] == "busy"
    assert not (fleet_io_world.sd / "fleet" / "reports" / "T3.md").exists()


def test_answer_after_ask_is_collected(fleet_io_world, tmp_path, capsys):
    sent_t3(fleet_io_world, tmp_path)
    io.wait(fleet_io_world.sd, ["W1"], 5000); asked = worker(fleet_io_world)["sent"]
    tr = tmp_path / "w1.jsonl"; rec(tr, user("task"), assistant("waiting"), user(io.ASK + " x"), assistant(REPORT))
    stop_at(fleet_io_world, tr, asked + 10)
    out = io.wait(fleet_io_world.sd, ["W1"], 5000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "transcript")] and len(prompts(fleet_io_world)) == 2


def test_second_miss_is_unknown(fleet_io_world, tmp_path, capsys):
    sent_t3(fleet_io_world, tmp_path)
    io.wait(fleet_io_world.sd, ["W1"], 5000); asked = worker(fleet_io_world)["sent"]
    tr = tmp_path / "w1.jsonl"; rec(tr, user("task"), user(io.ASK + " x"), assistant("still waiting"))
    stop_at(fleet_io_world, tr, asked + 10)
    out = io.wait(fleet_io_world.sd, ["W1"], 5000)
    assert [r["status"] for r in out] == ["UNKNOWN"] and "(turn ended without a report)" in capsys.readouterr().out
    assert len(prompts(fleet_io_world)) == 2


def test_other_state_asks_after_settle(fleet_io_world, tmp_path, capsys):
    sent_t3(fleet_io_world, tmp_path, state="unknown")
    assert io.wait(fleet_io_world.sd, ["W1"], io.SETTLE_MS - 4000) == [] and len(prompts(fleet_io_world)) == 1
    capsys.readouterr()
    io.wait(fleet_io_world.sd, ["W1"], 2 * io.SETTLE_MS)
    assert "ASKED" in capsys.readouterr().out and len(prompts(fleet_io_world)) == 2


def test_working_state_is_never_asked(fleet_io_world, tmp_path, capsys):
    sent_t3(fleet_io_world, tmp_path, state="working")
    assert io.wait(fleet_io_world.sd, ["W1"], 2 * io.SETTLE_MS) == []
    assert "TIMEOUT W1" in capsys.readouterr().out and len(prompts(fleet_io_world)) == 1


def test_screen_without_status_is_asked_once(fleet_io_world, tmp_path, capsys):
    io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    fleet_io_world.fh.screen = "⏺ Waiting\n"; fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]
    assert io.wait(fleet_io_world.sd, ["W1"], 5000) == [] and len(prompts(fleet_io_world)) == 1
    io.wait(fleet_io_world.sd, ["W1"], 2 * io.SETTLE_MS)
    assert "W1 T3 ASKED" in capsys.readouterr().out and len(prompts(fleet_io_world)) == 2
    setw(fleet_io_world, "W2", state="busy", task="T4", sent=1)
    with (fleet_io_world.sd / "metrics.jsonl").open("a") as f:  # W2 reported its old T4: the same label may go again (#1293)
        f.write(json.dumps({"ev": "stop", "t": 2, "agent_id": "W2", "type": "x", "transcript": "", "last": ""}) + "\n")
    io.send(fleet_io_world.sd, fleet_io_world.plan, "W2", ["T4"], "/sl/sl", "/sl")
    fleet_io_world.fh.screen = "Status: DONE"; fleet_io_world.fh.states = [{"sl-proj-w2": "idle"}]
    out = io.wait(fleet_io_world.sd, ["W2"], 2 * io.SETTLE_MS)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "screen")] and "(screen)" in capsys.readouterr().out


def test_lead_is_never_asked(fleet_io_world, tmp_path, capsys):
    setw(fleet_io_world, "W1", role="lead")
    sent_t3(fleet_io_world, tmp_path)
    out = io.wait(fleet_io_world.sd, ["W1"], 5000)
    assert [r["status"] for r in out] == ["UNKNOWN"] and len(prompts(fleet_io_world)) == 1


def test_ask_herdr_error_finishes_unknown(fleet_io_world, tmp_path, capsys, monkeypatch):
    sent_t3(fleet_io_world, tmp_path)
    tried, asks, real_ask = [], [], io._ask
    def boom(name, msg):
        tried.append(name)
        raise io.hc.HerdrError("agent_not_found", "nope")
    monkeypatch.setattr(fleet_wire, "_prompt", boom)
    monkeypatch.setattr(io, "_ask", lambda *a, **k: asks.append(real_ask(*a, **k)) or asks[-1])
    out = io.wait(fleet_io_world.sd, ["W1"], 5000)
    assert tried == ["sl-proj-w1"] and asks == [False]  # the ask was sent once and only _ask's except hc.HerdrError returns False; any other error leaves wait (#1355)
    assert [r["status"] for r in out] == ["UNKNOWN"] and "(turn ended without a report)" in (o := capsys.readouterr().out) and "ASKED" not in o
    assert not worker(fleet_io_world).get("asked")


def test_concerns_in_wait_line(fleet_io_world, tmp_path, capsys, monkeypatch):
    sent_t3(fleet_io_world, tmp_path, user("task"), assistant("Status: DONE_WITH_CONCERNS"))
    real = io.fleet_report.parse
    fake = lambda concerns: lambda text, label="", allow_json=True: {**real(text, label, allow_json), "status": "DONE_WITH_CONCERNS", "concerns": concerns}
    monkeypatch.setattr(io.fleet_report, "parse", fake(["a", "b"]))
    io.wait(fleet_io_world.sd, ["W1"], 5000)
    assert "findings=0 concerns=2 " in capsys.readouterr().out
    setw(fleet_io_world, "W1", state="busy", sent=1)
    monkeypatch.setattr(io.fleet_report, "parse", fake([]))
    io.wait(fleet_io_world.sd, ["W1"], 5000)
    assert "concerns=" not in capsys.readouterr().out


def test_send_brief_full(fleet_io_world, tmp_path, capsys, monkeypatch):
    setw(fleet_io_world, "W2", role="final-reviewer", one_turn=True)
    monkeypatch.setattr(io.fleet_report, "brief_message", lambda role, path, full=False: f"{role}|{path}|{full}")
    p = fleet_io_world.sd / "packet.md"; p.write_text("x\n"); P = str(fleet_io_world.plan)
    assert io.main(["send", "W2", "--brief", str(p), "--full", "--plan", P]) == 0
    assert prompts(fleet_io_world)[-1][2] == f"final-reviewer|{p.resolve()}|True"
    (fleet_io_world.sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": fleet_io_world.clock.t[0] + 1, "agent_id": "W2", "type": "x", "transcript": "", "last": ""}) + "\n")  # W2 reported: the same label may go again (#1293)
    assert io.main(["send", "W2", "--brief", str(p), "--plan", P]) == 0
    assert prompts(fleet_io_world)[-1][2].endswith("|False")
    n = len(prompts(fleet_io_world)); capsys.readouterr()
    for argv in (["T3", "--full"], ["--text", "hi", "--full"], ["--full"]):
        assert io.main(["send", "W2", *argv, "--plan", P]) == 2
        assert "error: --full needs --brief" in capsys.readouterr().err
    assert io.main(["send", "W1", "--brief", str(p), "--full", "--plan", P]) == 2
    assert "error: --full is for a final-reviewer worker (W1 is implementer)" in capsys.readouterr().err
    assert len(prompts(fleet_io_world)) == n


# --- fleet_io_b87 ---------------------------------------------------------------------------------------------------

SLOW = ("timeout", "timed out waiting for app response after 5000 ms")


@pytest.mark.skipif(os.environ.get("SUPERLITE_REAL") == "1", reason="scripted herdr replies")
def test_send_slow_reply_resent_once(fleet_io_world, capsys):
    records = script(fleet_io_world, SLOW, "ok", state="idle")
    io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    assert "W1 T3 sent" in capsys.readouterr().out
    assert len(records) == 2 and records[0] == records[1]
    assert worker(fleet_io_world)["state"] == "busy" and worker(fleet_io_world)["task"] == "T3"


@pytest.mark.skipif(os.environ.get("SUPERLITE_REAL") == "1", reason="scripted herdr replies")
def test_send_slow_reply_that_landed_not_resent(fleet_io_world):
    records = script(fleet_io_world, SLOW, state="working")
    io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    assert len(records) == 1 and worker(fleet_io_world)["state"] == "busy"


@pytest.mark.skipif(os.environ.get("SUPERLITE_REAL") == "1", reason="scripted herdr replies")
def test_send_brief_slow_twice_propagates(fleet_io_world):
    records = script(fleet_io_world, SLOW, SLOW, state="idle")
    with pytest.raises(fleet_io_world.fh.HerdrError):
        io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    assert len(records) == 2 and worker(fleet_io_world)["state"] == "ready"


@pytest.mark.skipif(os.environ.get("SUPERLITE_REAL") == "1", reason="scripted herdr replies")
def test_send_text_stall_resent(fleet_io_world):
    records = script(fleet_io_world, ("agent_prompt_stalled", "x"), "ok")
    io.send_text(fleet_io_world.sd, "W1", "hello")
    assert len(records) == 2 and records[0] == records[1]


@pytest.mark.skipif(os.environ.get("SUPERLITE_REAL") == "1", reason="scripted herdr replies")
def test_own_stop():
    w = {"worktree": "/wt/b1"}
    assert io.own_stop({"transcript": "/u/p/-wt-b1/s.jsonl"}, w) is True
    assert io.own_stop({"transcript": "/u/p/-tmp-x-scratchpad/s.jsonl"}, w) is False
    assert io.own_stop({}, w) is True
    assert io.own_stop({"transcript": "/u/p/-x/s.jsonl"}, {}) is True
    assert io.own_stop({"transcript": "/u/p/-x/s.jsonl"}, None) is True
    assert io.project_dir("/Users/a/.claude/w-1") == "-Users-a--claude-w-1"


@pytest.mark.skipif(os.environ.get("SUPERLITE_REAL") == "1", reason="scripted herdr replies")
def test_latest_stop_skips_child_session_of_lead(fleet_io_world):
    lead(fleet_io_world, "Status: DONE")
    assert io.latest_stop(fleet_io_world.sd, "W1", 0)["t"] == 100
    assert io.latest_stop(fleet_io_world.sd, "W2", 0) is None
    fj = json.loads((fleet_io_world.sd / "fleet.json").read_text())
    fj["workers"]["W1"].pop("role")
    fj["workers"]["W1"].pop("worktree")
    (fleet_io_world.sd / "fleet.json").write_text(json.dumps(fj))
    assert io.latest_stop(fleet_io_world.sd, "W1", 0)["t"] == 200


@pytest.mark.skipif(os.environ.get("SUPERLITE_REAL") == "1", reason="scripted herdr replies")
def test_latest_stop_keeps_stops_of_non_lead_worker_with_worktree(fleet_io_world):
    lead(fleet_io_world, "Status: DONE")
    fj = json.loads((fleet_io_world.sd / "fleet.json").read_text())
    fj["workers"]["W1"].pop("role")
    (fleet_io_world.sd / "fleet.json").write_text(json.dumps(fj))
    assert io.latest_stop(fleet_io_world.sd, "W1", 0)["t"] == 200


@pytest.mark.skipif(os.environ.get("SUPERLITE_REAL") == "1", reason="scripted herdr replies")
def test_send_text_resends_brief_after_ready_stop(fleet_io_world, capsys):
    lsd = lead(fleet_io_world, "READY")
    records = script(fleet_io_world, "ok")
    io.send_text(fleet_io_world.sd, "W1", "go on")
    assert records == [io.fleet_report.brief_message("lead", str((lsd / "briefs" / "lead.md").resolve()))]
    assert "W1 brief resent (its last stop said only READY)" in capsys.readouterr().out


@pytest.mark.skipif(os.environ.get("SUPERLITE_REAL") == "1", reason="scripted herdr replies")
def test_send_text_free_text_after_done_stop(fleet_io_world):
    lead(fleet_io_world, "Status: DONE")
    records = script(fleet_io_world, "ok")
    io.send_text(fleet_io_world.sd, "W1", "go on")
    assert records[0].startswith("go on\n\n")


# --- fleet_io_batch_verify_556 --------------------------------------------------------------------------------------
# #556: a batched task message gives each member its own Verify line with its own --task, and says one run per task.

TAIL = ", then run the printed `wait:` line in the foreground."
BATCH = ("Batch: run each task's Verify command on its own (the red run too), never one run_tests for several tasks; "
         "a `--task Tn` run may use Tn's own tree, which holds Tn's files but not another member's unfinished ones, "
         "so each task's change must work without the other's. "
         "Report each task's red run on its own line, `Red run Tn: <summary line>`, and give the json block's `red` as an object keyed by task id.")


def verify_lines(msg):
    return [ln for ln in msg.splitlines() if ln.startswith("Verify")]


def test_batch_without_cmd_gets_a_line_per_member(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "src/a.py, tests/test_a.py"}, {"id": "T2", "owns": "src/b.py, tests/test_b.py"}])
    msg = fleet_io.task_message(plan, ["T2", "T1"], "/sl/sl", "/sl")
    assert verify_lines(msg) == [
        "Verify T2: `/sl/sl run_tests --fast tests/test_b.py --task T2 --background` (or `/sl/sl run_tests --affected --task T2 --background`, which picks the tests your change touches)" + TAIL,
        "Verify T1: `/sl/sl run_tests --fast tests/test_a.py --task T1 --background` (or `/sl/sl run_tests --affected --task T1 --background`, which picks the tests your change touches)" + TAIL,
    ]
    lines = msg.splitlines()
    assert BATCH in lines and lines.index(BATCH) == lines.index(verify_lines(msg)[-1]) + 1


def test_build_member_and_code_member(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T2", "owns": "Sources/App/AppShell.swift", "tests": "build"}, {"id": "T4", "owns": "src/d.py, tests/test_d.py"}])
    msg = fleet_io.task_message(plan, ["T2", "T4"], "/sl/sl", "/sl")
    assert verify_lines(msg) == [
        "Verify T2: `/sl/sl run_tests --full --task T2 --background` (Tests: build, a build check)" + TAIL,
        "Verify T4: `/sl/sl run_tests --fast tests/test_d.py --task T4 --background` (or `/sl/sl run_tests --affected --task T4 --background`, which picks the tests your change touches)" + TAIL,
    ]


def test_docs_only_member_gets_its_own_no_test_line(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "docs/a.md"}, {"id": "T2", "owns": "src/b.py, tests/test_b.py"}])
    msg = fleet_io.task_message(plan, ["T1", "T2"], "/sl/sl", "/sl")
    assert verify_lines(msg) == [
        "Verify T1: no test command (no code file in Owns); check that each owned file exists and says what the task asks.",
        "Verify T2: `/sl/sl run_tests --fast tests/test_b.py --task T2 --background` (or `/sl/sl run_tests --affected --task T2 --background`, which picks the tests your change touches)" + TAIL,
    ]


def test_single_task_message_unchanged(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "src/a.py, tests/test_a.py"}, {"id": "T2", "owns": "docs/b.md"}])
    msg = fleet_io.task_message(plan, ["T1"], "/sl/sl", "/sl")
    assert verify_lines(msg) == ["Verify: `/sl/sl run_tests --fast tests/test_a.py --task T1 --background` (or `/sl/sl run_tests --affected --task T1 --background`, which picks the tests your change touches)" + TAIL]
    assert "Batch:" not in msg
    assert verify_lines(fleet_io.task_message(plan, ["T2"], "/sl/sl", "/sl")) == ["Verify: no test command (no code file in Owns); check that each owned file exists and says what the task asks."]


def test_haiku_batch_gets_the_same_lines(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "src/a.py, tests/test_a.py"}, {"id": "T2", "owns": "src/b.py, tests/test_b.py"}])
    msg = fleet_io.task_message(plan, ["T1", "T2"], "/sl/sl", "/sl", tier="haiku")
    assert [ln.split(":", 1)[0] for ln in verify_lines(msg)] == ["Verify T1", "Verify T2"] and BATCH in msg.splitlines()


# --- fleet_io_brief_stall -------------------------------------------------------------------------------------------

def stall_cls(world):
    class Stall(world.fh.HerdrError):
        def __init__(self, code, message=""):
            super().__init__(code, message)
    return Stall


def setup(world, *outcomes):
    Stall = stall_cls(world)
    records, queue = [], list(outcomes)

    def prompt(name, text, until, timeout_ms):
        records.append((name, text, until, timeout_ms))
        o = queue.pop(0)
        if isinstance(o, Exception):
            raise o
        return o
    world.fh.prompt = prompt
    b = world.sd / "briefs" / "b.md"
    b.parent.mkdir(parents=True, exist_ok=True)
    b.write_text("brief")
    return Stall, records, b


def worker_io_brief_stall(world, wid):
    return json.loads((world.sd / "fleet.json").read_text())["workers"][wid]


def test_send_brief_resends_once_on_a_stall(fleet_io_world, capsys):
    Stall = stall_cls(fleet_io_world)
    _, records, b = setup(fleet_io_world, Stall("agent_prompt_stalled", "no working state"), "working")
    assert io.send_brief(fleet_io_world.sd, "W2", str(b)) == "b"
    assert len(records) == 2 and records[0] == records[1]
    assert records[0][2] == ["working"] and records[0][3] == 15000
    assert worker_io_brief_stall(fleet_io_world, "W2")["state"] == "busy" and worker_io_brief_stall(fleet_io_world, "W2")["task"] == "b"
    assert "W2 b sent" in capsys.readouterr().out


def test_send_brief_second_stall_raises_and_leaves_the_worker_ready(fleet_io_world, capsys):
    Stall = stall_cls(fleet_io_world)
    _, records, b = setup(fleet_io_world, Stall("agent_prompt_stalled", "x"), Stall("agent_prompt_stalled", "x"))
    with pytest.raises(fleet_io_world.fh.HerdrError) as ei:
        io.send_brief(fleet_io_world.sd, "W2", str(b))
    assert ei.value.code == "agent_prompt_stalled"
    assert len(records) == 2
    assert worker_io_brief_stall(fleet_io_world, "W2")["state"] == "ready" and worker_io_brief_stall(fleet_io_world, "W2")["task"] is None
    assert "sent" not in capsys.readouterr().out


def test_send_brief_does_not_resend_other_errors(fleet_io_world):
    Stall = stall_cls(fleet_io_world)
    _, records, b = setup(fleet_io_world, Stall("timeout", "15000 ms"))
    with pytest.raises(fleet_io_world.fh.HerdrError) as ei:
        io.send_brief(fleet_io_world.sd, "W2", str(b))
    assert ei.value.code == "timeout" and len(records) == 1
    assert worker_io_brief_stall(fleet_io_world, "W2")["state"] == "ready"


def test_send_brief_cli_second_stall_exits_1(fleet_io_world, capsys):
    Stall = stall_cls(fleet_io_world)
    _, records, b = setup(fleet_io_world, Stall("agent_prompt_stalled", "no working state"), Stall("agent_prompt_stalled", "no working state"))
    assert io.main(["send", "W1", "--brief", str(b)]) == 1
    assert "error: agent_prompt_stalled: no working state" in capsys.readouterr().err
    assert worker_io_brief_stall(fleet_io_world, "W1")["state"] == "ready"


# --- fleet_io_destinations_598 --------------------------------------------------------------------------------------
# #598: a task's Verify line carries the destinations its Steps and Notes name.

def plan(tmp_path, owns, tests, steps="", notes=""):
    out = ["# Plan", "**Goal:** test.", "", "Global constraints:", "- small", "", "```mermaid", "flowchart LR", "  T1[a]", "  %% taskgraph", "```", "",
           "### T1 thing · Complexity 1", f"**Owns:** {owns}", f"**Tests:** {tests}"]
    if steps:
        out.append(f"**Steps:** {steps}")
    if notes:
        out += ["**Notes:**", f"- {notes}"]
    p = tmp_path / "plan.md"
    p.write_text("\n".join(out) + "\n", encoding="utf-8")
    return p


def test_verify_line_carries_named_destinations(tmp_path):
    p = plan(tmp_path, "src/a.py, tests/test_a.py", "fast", steps="Run on -destination 'platform=macOS' and -destination \"platform=iOS Simulator,name=iPhone 16\".")
    msg = fleet_io.task_message(p, ["T1"], "/sl/sl", "/sl")
    assert ("Verify: `/sl/sl run_tests --fast tests/test_a.py --task T1 --destination platform=macOS --destination 'platform=iOS Simulator,name=iPhone 16' --background` (or `/sl/sl run_tests --affected --task T1 --destination platform=macOS --destination 'platform=iOS Simulator,name=iPhone 16' --background`, which picks the tests your change touches)" + TAIL) in msg


def test_cmd_task_line_unchanged(tmp_path):
    p = plan(tmp_path, "tests/hooks/test.sh", "fast cmd=bash tests/hooks/test.sh", steps="Run on -destination 'platform=macOS'.")
    msg = fleet_io.task_message(p, ["T1"], "/sl/sl", "/sl")
    assert ("Verify: `/sl/sl run_tests --task T1 --background` (runs its **Tests:** cmd=`bash tests/hooks/test.sh`)" + TAIL) in msg


def test_build_form_and_notes_dedup(tmp_path):
    p = plan(tmp_path, "app/x.swift", "build", notes="use --destination platform=macOS twice: -destination platform=macOS")
    msg = fleet_io.task_message(p, ["T1"], "/sl/sl", "/sl")
    assert "run_tests --full --task T1 --destination platform=macOS --background` (Tests: build" in msg
    assert msg.count("--destination") == 1


def test_named_destinations():
    f = fleet_io.named_destinations
    assert f("Run on -destination 'platform=macOS' and -destination \"platform=iOS Simulator,name=iPhone 16\".") == ["platform=macOS", "platform=iOS Simulator,name=iPhone 16"]
    assert f("run_tests --destination platform=macOS") == ["platform=macOS"]
    assert f("no platform") == []


# --- fleet_io_notify ------------------------------------------------------------------------------------------------

@pytest.fixture
def cw(fleet_io_world):
    fleet_io_world.fh.call = lambda args: (fleet_io_world.fh.calls.append(("call", args)), {})[1]
    return fleet_io_world


def renames(w): return [c[1] for c in w.fh.calls if c[0] == "call"]


def stop_io_notify(w, wid, tr, t):
    with open(w.sd / "metrics.jsonl", "a") as f:
        f.write(json.dumps({"ev": "stop", "t": t, "agent_id": wid, "type": "x", "transcript": str(tr), "last": ""}) + "\n")


def test_send_labels_pane(cw):
    fleet_io.send(cw.sd, cw.plan, "W1", ["T3"], "/sl/sl", "/sl")
    assert ("call", ["pane", "rename", "w6:p1", fleet_io.pane_title(cw.sd, "W1", "T3")]) in cw.fh.calls


def test_finish_labels_reported(cw, tmp_path):
    fleet_io.send(cw.sd, cw.plan, "W1", ["T3"], "/sl/sl", "/sl"); sent = cw.clock.t[0]
    tr = tmp_path / "w1.jsonl"; transcript(tr, "Status: DONE")
    stop_io_notify(cw, "W1", tr, sent + 10); cw.fh.states = [{"sl-proj-w1": "done"}]
    fleet_io.wait(cw.sd, ["W1"], 5000)
    assert ["pane", "rename", "w6:p1", fleet_io.pane_title(cw.sd, "W1", "T3", "reported, waiting for coordinator")] in renames(cw)


def test_blocked_ui_labels(cw):
    fleet_io.send(cw.sd, cw.plan, "W2", ["T4"], "/sl/sl", "/sl")
    cw.fh.states = [{"sl-proj-w2": "blocked"}]
    fleet_io.wait(cw.sd, ["W2"], 5000)
    assert ["pane", "rename", "w6:p2", fleet_io.pane_title(cw.sd, "W2", "T4", "BLOCKED-UI")] in renames(cw)


def test_label_failure_never_breaks_send(fleet_io_world, capsys):
    def boom(args): raise fleet_io_world.fh.HerdrError("exit", "no")
    fleet_io_world.fh.call = boom
    assert fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl") == "T3"
    assert "W1 T3 sent" in capsys.readouterr().out
    assert fleet_io.pane_label(fleet_io_world.sd, "W1", "x") is False
    assert fleet_io.pane_label(fleet_io_world.sd, "W9", "x") is False  # an unknown worker


def test_label_programming_errors_are_not_hidden(fleet_io_world):
    del type(fleet_io_world.fh).call  # hc without `call` (a wrong verb or a missing function) must surface
    try:
        with pytest.raises(AttributeError):
            fleet_io.pane_label(fleet_io_world.sd, "W1", "x")
    finally:
        type(fleet_io_world.fh).call = lambda self, args, timeout_ms=30000, env=None: (self.calls.append(("call", args)), {})[1]


def test_wait_any_returns_first(cw, tmp_path, capsys):
    fleet_io.send(cw.sd, cw.plan, "W1", ["T3"], "/sl/sl", "/sl"); fleet_io.send(cw.sd, cw.plan, "W2", ["T4"], "/sl/sl", "/sl"); sent = cw.clock.t[0]
    tr = tmp_path / "w1.jsonl"; transcript(tr, "Status: DONE")
    stop_io_notify(cw, "W1", tr, sent + 10); cw.fh.states = [{"sl-proj-w1": "done", "sl-proj-w2": "working"}]
    out = fleet_io.wait(cw.sd, None, 60000, any_=True)
    assert len(out) == 1 and out[0]["id"] == "W1"
    assert capsys.readouterr().out.strip().splitlines()[-1] == f"BUSY W2 (reported: W1 {cw.sd}/fleet/reports/T3.json)"
    assert json.loads((cw.sd / "fleet.json").read_text())["workers"]["W2"]["state"] == "busy"
    assert [c for c in cw.fh.calls if c[0] == "agent_states"] == [("agent_states",)]


def test_wait_any_cli_flag(fleet_io_world, monkeypatch):
    seen = {}
    monkeypatch.setattr(fleet_io, "wait", lambda *a, **k: seen.update(k))
    assert fleet_io.main(["wait", "--any", "--timeout", "5000ms"]) == 0
    assert seen["any_"] is True


def test_ready_k_first_turn(tmp_path):
    p = tmp_path / "a.jsonl"
    rec(p, user("Read /x/.superlite/prime.md, then reply READY"),
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "READY"}], "usage": {"input_tokens": 3, "cache_read_input_tokens": 12000, "cache_creation_input_tokens": 2400}}},
        user("# Task T1"),
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Status: DONE"}], "usage": {"input_tokens": 5, "cache_read_input_tokens": 40000}}})
    assert fleet_io.ready_k(str(p)) == 14.4
    q = tmp_path / "b.jsonl"
    rec(q, user("Read prime"), {"type": "assistant", "message": {"content": [{"type": "text", "text": "READY"}], "usage": {"input_tokens": 1000, "cache_read_input_tokens": 9000}}})
    assert fleet_io.ready_k(str(q)) == 10.0
    assert fleet_io.ready_k("/missing.jsonl") is None
    r = tmp_path / "c.jsonl"  # a tool pair inside the READY turn does not end it
    rec(r, user("Read prime"),
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Read", "input": {}}], "usage": {"input_tokens": 1000}}},
        user([{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]),
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "READY"}], "usage": {"input_tokens": 2000, "cache_read_input_tokens": 3000}}},
        user("# Task"), {"type": "assistant", "message": {"content": [{"type": "text", "text": "x"}], "usage": {"input_tokens": 99000}}})
    assert fleet_io.ready_k(str(r)) == 5.0


def test_baseline_k_caches(fleet_io_world, tmp_path):
    tr = tmp_path / "w1.jsonl"
    rec(tr, user("Read prime"),
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "READY"}], "usage": {"input_tokens": 3, "cache_read_input_tokens": 12000, "cache_creation_input_tokens": 2400}}},
        user("# Task T1"), {"type": "assistant", "message": {"content": [{"type": "text", "text": "x"}], "usage": {"input_tokens": 50000}}})
    stop_io_notify(fleet_io_world, "W1", tr, 1500)
    assert fleet_io.baseline_k(fleet_io_world.sd, "W9") is None
    assert fleet_io.baseline_k(fleet_io_world.sd, "W1") == 14.4
    assert json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]["baseline_k"] == 14.4
    tr.unlink()
    assert fleet_io.baseline_k(fleet_io_world.sd, "W1") == 14.4
    assert "baseline_k" not in json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W2"]
    assert fleet_io.baseline_k(fleet_io_world.sd, "W2") is None
    assert "baseline_k" not in json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W2"]


def test_baseline_k_uses_latest_stop_after_fleet_off(fleet_io_world, tmp_path):  # an old W1 stays in metrics.jsonl
    def tr_for(name, tokens):
        p = tmp_path / name
        rec(p, user("Read prime"), {"type": "assistant", "message": {"content": [{"type": "text", "text": "READY"}], "usage": {"input_tokens": tokens}}})
        return p
    stop_io_notify(fleet_io_world, "W1", tr_for("old.jsonl", 10000), 1000)
    stop_io_notify(fleet_io_world, "W1", tr_for("new.jsonl", 14400), 2000)
    assert fleet_io.baseline_k(fleet_io_world.sd, "W1") == 14.4


def test_send_tasks_after_brief_clears_brief(cw, tmp_path):
    b = tmp_path / "b.md"; b.write_text("x")
    fleet_io.send_brief(cw.sd, "W1", str(b))
    assert "--brief" in fleet.respawn_hint(cw.sd, "W1")
    fleet_io.send(cw.sd, cw.plan, "W1", ["T3"], "/sl/sl", "/sl")
    assert "--brief" not in fleet.respawn_hint(cw.sd, "W1")


# --- fleet_io_reds_736 ----------------------------------------------------------------------------------------------
# red_gap reads a batch member's own red run; a batch implementer gets the per-task report contract (#736).

R1 = "tests (fast): 0 passed, 1 failed"
R2 = "tests (fast): 0 passed, 2 failed"
OWNS = ["src/a.py", "tests/test_a.py"]
GOOD = {"status": "DONE", "files": ["src/a.py"], "tests": "3 passed", "findings": [], "summary": "ok", "concerns": []}
FORMS = {
    "header": f"Red run:\n- T5: {R1}\n- T6: {R2}\n\nStatus: DONE\n",
    "indented": f"Red run:\n  T5: {R1}\n  T6: {R2}\nStatus: DONE\n",
    "lines": f"Red run T5: {R1}\nRed run T6: {R2}\nStatus: DONE\n",
    "json": "Status: DONE\n```json\n" + json.dumps({**GOOD, "red": {"T5": R1, "T6": R2}}) + "\n```\n",
}


def write(sd, report, label="T5,T6", role="implementer"):
    d = Path(sd) / "fleet" / "reports"
    d.mkdir(parents=True, exist_ok=True)
    (d / "T5.json").write_text(json.dumps({**report, "label": label, "role": role}))


def put_io_reds(sd, text):
    write(sd, fleet_report.parse(text, "T5,T6"))


def test_every_batch_form_proves_each_member(tmp_path):
    gaps = 0
    for text in FORMS.values():
        put_io_reds(tmp_path, text)
        gaps += sum(io.red_gap(tmp_path, t, OWNS) is not None for t in ("T5", "T6"))
    assert gaps == 0


def test_member_none_with_test_files(tmp_path):
    write(tmp_path, {"red": "", "reds": {"T5": R1, "T6": "none - no test"}})
    assert io.red_gap(tmp_path, "T6", ["src/b.py", "tests/test_b.py"]) == "its report says `none - no test`, but it owns test files (tests/test_b.py)"
    assert io.red_gap(tmp_path, "T5", OWNS) is None


def test_missing_member_falls_back_to_red(tmp_path):
    write(tmp_path, {"red": "", "reds": {"T5": R1}})
    assert io.red_gap(tmp_path, "T6", OWNS) == "its report names no red run"
    write(tmp_path, {"red": "tests (fast): 0 passed, 3 failed", "reds": {"T5": R1}})
    assert io.red_gap(tmp_path, "T6", OWNS) is None


def test_report_without_reds(tmp_path):
    write(tmp_path, {"status": "DONE", "red": R1})
    assert io.red_gap(tmp_path, "T5", OWNS) is None and io.red_gap(tmp_path, "T6", OWNS) is None


def test_batch_contract():
    assert io.report_contract({"role": "implementer", "task": "T5,T6"}) == fleet_report.WORK_BATCH
    assert io.report_contract({"task": "T5,T6"}) == fleet_report.WORK_BATCH
    assert io.report_contract({"task": "T5"}) == fleet_report.WORK
    assert io.report_contract({"role": "fixer", "task": "T5,T6"}) == fleet_report.WORK
    assert io.report_contract({"role": "final-reviewer", "task": "T5,T6"}) == fleet_report.REVIEW


def test_ask_to_a_busy_batch_implementer_uses_the_batch_contract(fleet_io_world, tmp_path):
    io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3", "T4"], "/sl/sl", "/sl"); sent = fleet_io_world.clock.t[0]
    tr = tmp_path / "w1.jsonl"; rec(tr, user("task"), assistant("Verify runs in the background."))
    stop_at(fleet_io_world, tr, sent + 10, last="")
    fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]
    io.wait(fleet_io_world.sd, ["W1"], 5000)
    ps = [c for c in fleet_io_world.fh.calls if c[0] == "prompt"]
    assert ps[-1][2] == io.ASK + " " + fleet_report.WORK_BATCH


def test_batch_line_names_the_per_task_form(fleet_io_world):
    msg = io.task_message(fleet_io_world.plan, ["T3", "T4"], "/sl/sl", "/sl")
    batch = [ln for ln in msg.splitlines() if ln.startswith("Batch:")]
    assert len(batch) == 1 and batch[0].endswith(
        " Report each task's red run on its own line, `Red run Tn: <summary line>`, and give the json block's `red` as an object keyed by task id.")


def test_module_docstring_names_the_batch_and_also_edit_behaviour():
    for word in ("WORK_BATCH", "reds", "Also edit:"):
        assert word in io.__doc__


# --- fleet_io_review_422 --------------------------------------------------------------------------------------------

PLAN_TEXT = """# Plan
**Goal:** x.

```mermaid
%% taskgraph
flowchart LR
  T1 --> T3
```

## Package: cli (CLI)

### T1 entry · Complexity 3 · Est. context 30k
**Owns:** src/app/cli.py

## Package: Core lib (library)

### T3 engine · Complexity 6 · Est. context 30k
**Owns:** src/core/engine.py, tests/test_engine.py

### T4 docs · Complexity 4 · Est. context 30k
**Owns:** docs/notes.md

## Review Focus
- core: state, encoding
"""


@pytest.fixture
def world(tmp_path):
    proj = tmp_path / "proj"; sd = proj / ".superlite"; sd.mkdir(parents=True)
    (proj / ".git").mkdir()
    plan = proj / "plan.md"; plan.write_text(PLAN_TEXT, encoding="utf-8")
    return type("W", (), {"proj": proj, "sd": sd, "plan": str(plan)})


def ledger(world, *lines):
    (world.sd / "progress.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_ledger_commits_keeps_each_commit_line_in_order(tmp_path):
    p = tmp_path / "progress.md"
    p.write_text("- start abc1234\n- commit T1 abc1234 lean launch\n- Ruling: x\n- commit T1 def5678 fix\n- commit T2 0123abc brief\n")
    assert fleet_io.ledger_commits(p) == {"T1": ["commit T1 abc1234 lean launch", "commit T1 def5678 fix"], "T2": ["commit T2 0123abc brief"]}
    assert fleet_io.ledger_commits(tmp_path / "nope.md") == {}


def test_review_reasons_names_complexity_seam_and_focus(world):
    assert fleet_io.review_reasons(world.plan, "T3") == ["Complexity 6", "seam T1↔T3", "Review Focus state"]
    assert fleet_io.review_reasons(world.plan, "T1") == ["seam T1↔T3"]
    assert fleet_io.review_reasons(world.plan, "T4") == []
    with pytest.raises(KeyError):
        fleet_io.review_reasons(world.plan, "T9")


def test_package_tasks_by_section(world):
    assert fleet_io.package_tasks(world.plan, "core lib") == ["T3", "T4"]
    assert fleet_io.package_tasks(world.plan, "Core Lib (library)") == ["T3", "T4"]
    assert fleet_io.package_tasks(world.plan, "nope") == []
    assert fleet_io.package_names(world.plan) == ["cli", "Core lib"]


def test_review_hints_skip_uncommitted_and_reviewed_tasks(world):
    ledger(world, "- commit T1 abc1234 a", "- commit T3 def5678 b", "- commit T0 1111111 c")
    (world.sd / "fleet.json").write_text(json.dumps({"workers": {"W5": {"role": "package-reviewer", "review": ["T1"]}}}))
    assert fleet_io.review_hints(world.sd, world.plan) == [("T3", ["Complexity 6", "seam T1↔T3", "Review Focus state"])]
    (world.sd / "fleet.json").write_text(json.dumps({"workers": {}}))
    assert fleet_io.review_hints(world.sd, world.plan) == [("T1", ["seam T1↔T3"]), ("T3", ["Complexity 6", "seam T1↔T3", "Review Focus state"])]


def test_review_brief_lines(world):
    ledger(world, "- commit T3 abc1234 engine")
    plan = str(Path(world.plan).resolve())
    (world.sd / "incidents.jsonl").write_text(json.dumps({"file": "src/core/engine.py", "line": 4, "kind": "unsure", "context": "c", "agent": "T3", "resolution": "open"}) + "\n")
    (world.sd / "probes").mkdir(); (world.sd / "probes" / "adapter.py").write_text("x")
    out = fleet_io.review_brief(world.sd, world.plan, ["T3"], "/sl/sl", "/sl")
    lines = out.splitlines()
    for want in ["# Review: T3", "SUPERLITE=/sl", f"PLAN={plan}", f"Root: {world.proj}", "sl (type it literally in every command): /sl/sl",
                 "Why: T3: Complexity 6; seam T1↔T3; Review Focus state", "- commit T3 abc1234 engine",
                 "Diffs: `git show <sha>` for each commit above, in Root.", f"Spec slice: `/sl/sl task T3 --plan {plan}`",
                 "Files in scope: src/core/engine.py, tests/test_engine.py", f"Probe adapter: {world.sd / 'probes' / 'adapter.py'}"]:
        assert want in lines, want
    i = lines.index("Incident hotspots (`/sl/sl incident hotspots --files <the files in scope, comma-joined>`):")
    assert json.loads(lines[i + 1])["file"] == "src/core/engine.py"
    pk = fleet_io.review_brief(world.sd, world.plan, ["T3", "T4"], "/sl/sl", "/sl", package="Core lib").splitlines()
    assert "# Review: T3, T4 (package Core lib)" in pk and "Why: every committed task of package Core lib" in pk


def test_review_brief_without_ledger_adapter_or_incidents(world):
    lines = fleet_io.review_brief(world.sd, world.plan, ["T3"], "/sl/sl", "/sl").splitlines()
    assert "- (no commit line in progress.md)" in lines and "Probe adapter: none" in lines
    i = [n for n, l in enumerate(lines) if l.startswith("Incident hotspots")][0]
    assert lines[i + 1] == "(none)"


def test_review_brief_leaves_the_report_contract_to_the_agent(world):
    out = fleet_io.review_brief(world.sd, world.plan, ["T3"], "/sl/sl", "/sl")
    assert "APPROVED" not in out and "CHANGES_REQUESTED" not in out and "200 words" not in out
    assert [l for l in out.splitlines() if l.strip()][-1].startswith("Probe adapter:")


def test_review_reasons_without_a_taskgraph_block_does_not_exit(tmp_path):
    p = tmp_path / "p.md"
    p.write_text("# P\n\n## Package: cli (CLI)\n\n### T1 entry · Complexity 6 · Est. context 30k\n**Owns:** src/app/cli.py\n", encoding="utf-8")
    assert fleet_io.review_reasons(str(p), "T1") == ["Complexity 6"]


# --- fleet_io_roles -------------------------------------------------------------------------------------------------

FINDING = {"file": "src/c.py", "line": 12, "problem": "off by one", "fix": "use <=", "tier": 1}


def stop_record(world, wid, transcript):
    with open(world.sd / "metrics.jsonl", "a") as f:
        f.write(json.dumps({"ev": "stop", "t": world.clock.t[0] + 10, "agent_id": wid, "type": "x", "transcript": str(transcript), "last": ""}) + "\n")


def brief(world, name, text="x\n"):
    p = world.sd / "briefs" / name; p.parent.mkdir(exist_ok=True); p.write_text(text); return p


@pytest.fixture
def stopped(monkeypatch):
    seen = []
    monkeypatch.setattr(io, "_stop_worker", lambda sd, wid: seen.append(wid), raising=False)
    return seen


def test_send_brief_marks_busy_and_prompts_the_role_message(fleet_io_world, capsys):
    setw(fleet_io_world, "W2", role="fixer", one_turn=True)
    b = brief(fleet_io_world, "fix-F-T3-1.md")
    assert io.send_brief(fleet_io_world.sd, "W2", str(b)) == "fix-F-T3-1"
    name, text, until = [c for c in fleet_io_world.fh.calls if c[0] == "prompt"][-1][1:]
    assert name == "sl-proj-w2" and until == ["working"] and text.startswith(f"Read {b.resolve()} and do what it says.")
    w = worker_io_brief_stall(fleet_io_world, "W2")
    assert (w["state"], w["task"], w["sent"]) == ("busy", "fix-F-T3-1", fleet_io_world.clock.t[0])
    assert "W2 fix-F-T3-1 sent" in capsys.readouterr().out


def test_send_brief_cli_label_and_missing_file(fleet_io_world, capsys):
    b = brief(fleet_io_world, "wave0.md", "skeleton\n")
    assert io.main(["send", "W1", "--brief", str(b), "--label", "T0"]) == 0
    assert worker_io_brief_stall(fleet_io_world, "W1")["task"] == "T0" and "W1 T0 sent" in capsys.readouterr().out
    pool = json.loads((fleet_io_world.sd / "pool.json").read_text())["agents"][0]
    assert pool["busy"] is True and pool["current"] == "T0"
    assert io.main(["send", "W2", "--brief", str(fleet_io_world.sd / "briefs" / "nope.md")]) == 2
    assert "brief not found" in capsys.readouterr().err and worker_io_brief_stall(fleet_io_world, "W2")["state"] == "ready"


def test_final_reviewer_report_becomes_json_and_worker_stops(fleet_io_world, tmp_path, capsys, stopped):
    setw(fleet_io_world, "W2", role="final-reviewer", one_turn=True, agent="superlite:final-reviewer")
    io.send_brief(fleet_io_world.sd, "W2", str(brief(fleet_io_world, "review-packet.md")), "FR1")
    tr = tmp_path / "w2.jsonl"
    body = {"status": "CHANGES_REQUESTED", "files": [], "tests": "", "findings": [FINDING], "summary": "1 finding"}
    rec(tr, user("review"), assistant("Verdict: CHANGES_REQUESTED\nsrc/c.py:12 - off by one - use <= - tier 1\nChecked:\nT3 diff: read\n```json\n" + json.dumps(body) + "\n```"))
    stop_record(fleet_io_world, "W2", tr); fleet_io_world.fh.states = [{"sl-proj-w2": "done"}]
    out = io.wait(fleet_io_world.sd, ["W2"], 5000)
    jp = fleet_io_world.sd / "fleet" / "reports" / "FR1.json"
    assert out[0]["status"] == "CHANGES_REQUESTED" and out[0]["findings"] == 1 and out[0]["report"] == str(jp)
    assert f"W2 FR1 CHANGES_REQUESTED findings=1 {jp}" in capsys.readouterr().out
    data = json.loads(jp.read_text())
    assert data["findings"] == [FINDING] and data["valid"] is True and (data["id"], data["label"], data["role"]) == ("W2", "FR1", "final-reviewer")
    assert data["report"] == str(fleet_io_world.sd / "fleet" / "reports" / "FR1.md") and stopped == ["W2"]


def test_implementer_line_gains_findings_and_json_but_keeps_running(fleet_io_world, tmp_path, capsys, stopped):
    io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    tr = tmp_path / "w1.jsonl"; rec(tr, user("task"), assistant("Status: DONE\nFiles: src/c.py"))
    stop_record(fleet_io_world, "W1", tr); fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    io.wait(fleet_io_world.sd, ["W1"], 5000)
    jp = fleet_io_world.sd / "fleet" / "reports" / "T3.json"
    assert f"W1 T3 DONE findings=0 {jp}" in capsys.readouterr().out
    assert json.loads(jp.read_text())["valid"] is False and (fleet_io_world.sd / "fleet" / "reports" / "T3.md").read_text() == "Status: DONE\nFiles: src/c.py"
    assert stopped == [] and worker_io_brief_stall(fleet_io_world, "W1")["state"] == "ready"


def test_unknown_report_keeps_the_worker(fleet_io_world, tmp_path, capsys, stopped):
    setw(fleet_io_world, "W2", role="fixer", one_turn=True)
    io.send_brief(fleet_io_world.sd, "W2", str(brief(fleet_io_world, "b.md"))); setw(fleet_io_world, "W2", asked=fleet_io_world.clock.t[0])  # already asked once: the second miss is UNKNOWN
    tr = tmp_path / "w2.jsonl"; rec(tr, user("fix"), assistant("I looked at it."))
    stop_record(fleet_io_world, "W2", tr); fleet_io_world.fh.states = [{"sl-proj-w2": "done"}]
    io.wait(fleet_io_world.sd, ["W2"], 5000)
    assert "W2 b UNKNOWN findings=0" in capsys.readouterr().out and stopped == []


def test_screen_fallback_takes_status_but_no_json(fleet_io_world, capsys, stopped):
    setw(fleet_io_world, "W2", role="research", one_turn=True)
    io.send_brief(fleet_io_world.sd, "W2", str(brief(fleet_io_world, "r1.md")))
    fleet_io_world.fh.screen = 'Status: DONE\n```json\n{"status": "BLOCKED", "files": [], "tests": "", "findings": [], "summary": ""}\n```\n'
    fleet_io_world.fh.states = [{"sl-proj-w2": "idle"}]
    io.wait(fleet_io_world.sd, ["W2"], 60000)
    out = capsys.readouterr().out
    assert "W2 r1 DONE findings=0" in out and out.rstrip().endswith("(screen) (no transcript found)") and stopped == ["W2"]


def test_text_answer_marks_busy_so_a_bare_wait_waits(fleet_io_world, tmp_path, capsys):
    io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    tr = tmp_path / "w1.jsonl"; rec(tr, user("task"), assistant("Status: NEEDS_CONTEXT - which API?"))
    stop_record(fleet_io_world, "W1", tr); fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    io.wait(fleet_io_world.sd, ["W1"], 5000)
    fleet_io_world.clock.t[0] += 1000
    assert io.main(["send", "W1", "--text", "use v2"]) == 0
    w = worker_io_brief_stall(fleet_io_world, "W1")
    assert (w["state"], w["task"], w["sent"]) == ("busy", "T3", fleet_io_world.clock.t[0])
    rec(tr, user("task"), assistant("Status: NEEDS_CONTEXT - which API?"), user("use v2"), assistant("Status: DONE"))
    stop_record(fleet_io_world, "W1", tr); fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    capsys.readouterr(); io.wait(fleet_io_world.sd, None, 5000)
    assert "W1 T3 DONE findings=0" in capsys.readouterr().out


def test_layer_worker_reports_exit_and_last_line(fleet_io_world, monkeypatch, capsys, stopped):
    p = fleet_io_world.sd / "fleet.json"; data = json.loads(p.read_text())
    data["workers"]["W3"] = {"role": "layer", "layer": "headless", "pane_id": "w6:p3", "account": "claude1", "state": "busy",
                             "task": "layer-headless", "sent": fleet_io_world.clock.t[0], "one_turn": True}
    p.write_text(json.dumps(data))
    results = [None, {"status": "RED", "exit": 1, "last": "FAILED tests/e2e/test_headless.py::test_x - assert 1 == 2",
                      "log": "/r/.superlite/fleet/layers/W3-headless.log"}]
    monkeypatch.setattr(io.fleet_layer, "result", lambda sd, wid, w: results.pop(0))
    out = io.wait(fleet_io_world.sd, None, 60000)
    text = capsys.readouterr().out
    assert "W3 layer-headless RED exit=1 /r/.superlite/fleet/layers/W3-headless.log\n  FAILED tests/e2e/test_headless.py::test_x - assert 1 == 2" in text
    assert out[0]["status"] == "RED" and stopped == ["W3"] and worker_io_brief_stall(fleet_io_world, "W3")["state"] == "ready"
    assert json.loads((fleet_io_world.sd / "fleet" / "reports" / "layer-headless.json").read_text())["exit"] == 1


# --- fleet_io_root_784 ----------------------------------------------------------------------------------------------
# #784: the fleet task message names the run root right after PLAN=, except for an external-repo task.

def plan_io_root(tmp_path, repo=None):
    out = ["# Plan", "**Goal:** test.", "", "Global constraints:", "- small", "", "```mermaid", "flowchart LR", "  T1[a]", "  T2[b]", "  %% taskgraph", "```", ""]
    out += ["### T1 thing · Complexity 1", "**Owns:** src/a.py, tests/test_a.py", "**Tests:** fast"] + ([f"**Repo:** {repo}", "**Repo test:** `pytest -q`"] if repo else []) + [""]
    out += ["### T2 other · Complexity 1", "**Owns:** src/b.py, tests/test_b.py", "**Tests:** fast", ""]
    p = tmp_path / "plan.md"
    p.write_text("\n".join(out), encoding="utf-8")
    return p


def root_of(p):
    return plan_tools.stable_root(str(p)).resolve().as_posix()


def test_task_message_names_root_after_plan(tmp_path):
    p = plan_io_root(tmp_path)
    lines = fleet_io.task_message(p, ["T1"], "/sl/sl", "/sl").splitlines()
    i = lines.index(f"PLAN={p.resolve()}")
    assert lines[i + 1] == f"ROOT={root_of(p)}"


def test_batch_message_names_root_once(tmp_path):
    p = plan_io_root(tmp_path)
    lines = fleet_io.task_message(p, ["T1", "T2"], "/sl/sl", "/sl").splitlines()
    assert len([ln for ln in lines if ln.startswith("ROOT=")]) == 1


def test_haiku_message_names_root(tmp_path):
    p = plan_io_root(tmp_path)
    lines = fleet_io.task_message(p, ["T1"], "/sl/sl", "/sl", tier="haiku").splitlines()
    i = lines.index(f"PLAN={p.resolve()}")
    assert lines[i + 1] == f"ROOT={root_of(p)}"


def test_external_task_has_no_root_line(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    subprocess.run(["git", "init", "-q", str(shared)], check=True)
    p = plan_io_root(tmp_path, repo=shared)
    msg = fleet_io.task_message(p, ["T1"], "/sl/sl", "/sl")
    assert not [ln for ln in msg.splitlines() if ln.startswith("ROOT=")]


# --- fleet_io_seam_2a -----------------------------------------------------------------------------------------------

def set_busy(world, **extra):
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W1"].update({"state": "busy", "task": "T3", "sent": world.clock.t[0], **extra})
    (world.sd / "fleet.json").write_text(json.dumps(data))


def test_send_routes_through_backend(fleet_io_world, fake, capsys):
    io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    (_, sd, wid, rec, label, msg, sent, busy, claimed), = fake.of("send")
    assert (wid, label, sent, busy, claimed) == ("W1", "T3", fleet_io_world.clock.t[0], False, True) and rec["thread"] == "thr-1" and msg.startswith("# Task T3")
    assert "W1 T3 sent" in capsys.readouterr().out and no_herdr(fleet_io_world) == []


def test_send_brief_uses_took(fleet_io_world, fake, tmp_path):
    brief = fleet_io_world.proj / "brief.md"
    brief.write_text("brief")
    data = json.loads((fleet_io_world.sd / "fleet.json").read_text())
    data["workers"]["W1"].update({"one_turn": True, "role": "writer"})
    (fleet_io_world.sd / "fleet.json").write_text(json.dumps(data))
    fake.took_results = [True]
    assert io.send_brief(fleet_io_world.sd, "W1", brief, "B") == "B"
    assert [c[0] for c in fake.calls if c[0] in ("send", "took")] == ["send", "took"]
    data["workers"]["W1"].pop("sent", None)
    (fleet_io_world.sd / "fleet.json").write_text(json.dumps(data))
    fake.calls.clear()
    fake.took_results = [False, False]
    with pytest.raises(io.hc.HerdrError) as e:
        io.send_brief(fleet_io_world.sd, "W1", brief, "B2")
    assert e.value.code == "brief_not_taken"
    assert [c[0] for c in fake.calls if c[0] in ("send", "took")] == ["send", "took", "send", "took"]


def test_send_text_unclaimed(fleet_io_world, fake):
    io.send_text(fleet_io_world.sd, "W1", "hello")
    (call,) = fake.of("send")
    assert call[2] == "W1" and "hello" in call[5] and call[8] is False and no_herdr(fleet_io_world) == []


def test_ask_non_herdr_sends_once(fleet_io_world, fake):
    set_busy(fleet_io_world)
    w = json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert io._ask(fleet_io_world.sd, "W1", w) is True
    (call,) = fake.of("send")
    assert call[5].startswith(io.ASK) and no_herdr(fleet_io_world) == []
    w2 = json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert w2["asked"] == w2["sent"]
    assert io._ask(fleet_io_world.sd, "W1", w2) is None and len(fake.of("send")) == 1


def test_wait_states_lookup(fleet_io_world, fake, monkeypatch):
    set_busy(fleet_io_world)
    seen = []
    monkeypatch.setattr(worker_backend, "states", lambda sds, client=None: seen.append(list(sds)) or ({"t3:thr-1": "blocked"}, True))
    out = io.wait_runs([fleet_io_world.sd], None, 10)
    assert out[0]["status"] == "BLOCKED-UI" and seen == [[fleet_io_world.sd.resolve()]]
    assert (fleet_io_world.sd / "fleet" / "screens" / "W1.txt").read_text() == "open question in t3://thread/thr-1"


def test_wait_gone_t3_worker_dead(fleet_io_world, fake, monkeypatch, capsys):
    set_busy(fleet_io_world)
    fake.gone_result = True
    monkeypatch.setattr(worker_backend, "states", lambda sds, client=None: ({"t3:thr-1": "gone"}, True))
    out = io.wait_runs([fleet_io_world.sd], None, 10)
    assert out[0]["status"] == "DEAD" and fake.of("gone") == [("gone", "W1")] and no_herdr(fleet_io_world) == []
    assert "W1 T3 DEAD" in capsys.readouterr().out


def test_wait_unknown_t3_worker_never_probed(fleet_io_world, fake, monkeypatch):
    set_busy(fleet_io_world)
    fake.gone_result = True
    monkeypatch.setattr(worker_backend, "states", lambda sds, client=None: ({"t3:thr-1": "unknown"}, True))
    assert io.wait_runs([fleet_io_world.sd], None, 10) == []
    assert fake.of("gone") == []
    assert json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "busy"


def test_pane_label_non_herdr(fleet_io_world, fake):
    assert io.pane_label(fleet_io_world.sd, "W1", "x") is True
    assert fake.of("label") == [("label", "W1")] and no_herdr(fleet_io_world) == []


def test_settle_reads_backend(fleet_io_world, fake, monkeypatch):
    set_busy(fleet_io_world)
    monkeypatch.setattr(worker_backend, "states", lambda sds, client=None: ({"t3:thr-1": "idle"}, True))
    out = io.wait_runs([fleet_io_world.sd], None, io.SETTLE_MS * 3)
    assert out[0]["status"] == "DONE"
    (call,) = fake.of("read")
    assert call[2] == "W1" and call[3]["thread"] == "thr-1" and call[4:] == (80, "recent") and no_herdr(fleet_io_world) == []


# --- fleet_io_signed_out_782 ----------------------------------------------------------------------------------------

MARKS = ("Select login method:", "Paste code here if prompted", "Browser didn't open? Use the url below to sign in", "Opening browser to sign in")


def fake_sign_in(screen):
    """Follows accounts.sign_in_screen: a line that starts with a mark."""
    return any(ln.strip(" \t│❯>●").startswith(MARKS) for ln in (screen or "").splitlines())


def busy(world, monkeypatch, capsys, account="a1"):
    monkeypatch.setattr(io.accounts, "sign_in_screen", fake_sign_in, raising=False)
    io.send(world.sd, world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    p = world.sd / "fleet.json"; data = json.loads(p.read_text())
    data["workers"]["W1"].update(task="R1", account=account); p.write_text(json.dumps(data))
    capsys.readouterr()


def prompts_io_signed_out(world):
    return [c for c in world.fh.calls if c[0] in ("prompt", "send_keys")]


def test_wait_sign_in_screen_is_blocked_not_done(fleet_io_world, monkeypatch, capsys):
    busy(fleet_io_world, monkeypatch, capsys)
    before = len(prompts_io_signed_out(fleet_io_world))
    fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]
    fleet_io_world.fh.screen = "Select login method:\nStatus: DONE\n"
    out = io.wait(fleet_io_world.sd, ["W1"], 60000)
    text = capsys.readouterr().out
    assert [r["status"] for r in out] == ["BLOCKED-UI"]
    assert "W1 R1 BLOCKED-UI" in text and "signed out: account a1 shows the Claude Code sign-in screen; sign in there, then respawn" in text
    assert "W1 R1 DONE" not in text
    assert json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "blocked"
    assert len(prompts_io_signed_out(fleet_io_world)) == before


def test_wait_blocked_state_names_signed_out(fleet_io_world, monkeypatch, capsys):
    busy(fleet_io_world, monkeypatch, capsys)
    fleet_io_world.fh.states = [{"sl-proj-w1": "blocked"}]
    fleet_io_world.fh.screen = "Select login method:\n"
    out = io.wait(fleet_io_world.sd, ["W1"], 60000)
    assert [r["status"] for r in out] == ["BLOCKED-UI"]
    assert "signed out: account a1" in capsys.readouterr().out


def test_wait_plain_screen_unchanged(fleet_io_world, monkeypatch, capsys):
    busy(fleet_io_world, monkeypatch, capsys)
    fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]
    fleet_io_world.fh.screen = "Status: DONE\n"
    out = io.wait(fleet_io_world.sd, ["W1"], 60000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "screen")]
    assert "signed out" not in capsys.readouterr().out


def test_blocked_without_sign_in_unchanged(fleet_io_world, monkeypatch, capsys):
    busy(fleet_io_world, monkeypatch, capsys)
    w = json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]
    fleet_io_world.fh.screen = "Do you trust the files in this folder?\n"
    r = io._blocked(fleet_io_world.sd, "W1", w)
    text = capsys.readouterr().out
    assert r["status"] == "BLOCKED-UI" and "signed out" not in text
    assert text.splitlines()[0] == f"W1 R1 BLOCKED-UI {fleet_io_world.sd}/fleet/screens/W1.txt"


# --- fleet_io_state_dir_580 -----------------------------------------------------------------------------------------

def test_latest_stop_reads_the_worker_state_dir(tmp_path):
    w, s = tmp_path / "W", tmp_path / "S"
    put(w, {"W1": {"state_dir": str(s)}})
    s.mkdir()
    (s / "metrics.jsonl").write_text(json.dumps(stop("W1", 7)) + "\n", encoding="utf-8")
    assert fleet_io.latest_stop(w, "W1", 0)["t"] == 7
    assert fleet_io.latest_stop(w, "W1", 0, stops=[])["t"] == 7  # a pre-read list of W is ignored


def test_latest_stop_same_folder_unchanged(tmp_path):
    w = tmp_path / "W"
    put(w, {"W1": {}})
    (w / "metrics.jsonl").write_text(json.dumps(stop("W1", 3)) + "\n", encoding="utf-8")
    assert fleet_io.latest_stop(w, "W1", 0)["t"] == 3
    assert fleet_io.latest_stop(w, "W1", 4) is None


def test_stopped_follows_moved_to(tmp_path, monkeypatch):
    s, w = tmp_path / "S", tmp_path / "W"
    s.mkdir()
    (s / "fleet.json").write_text(json.dumps({"on": False, "moved_to": str(w)}), encoding="utf-8")
    put(w, {"W1": {"sent": 5, "task": "T1", "pane_id": "p"}})
    seen = []
    monkeypatch.setattr(fleet_wire, "pane_label", lambda sd, wid, text, timeout_ms=None: seen.append(sd) or True)
    assert fleet_io.stopped(s, "W1", 10) is True
    assert [str(x) for x in seen] == [str(w)]


# --- fleet_io_steps_825 ---------------------------------------------------------------------------------------------
# #825: task messages offer run_tests --affected and name extra runs from the Steps line.

ALSO = "; run each before you report DONE (the Verify line does not cover them)."


def plan_with(tmp_path, tasks, steps):
    p = make_plan(tmp_path, tasks)
    text = p.read_text(encoding="utf-8")
    for tid, st in steps.items():
        head = f"### {tid} "
        i = text.index(head)
        j = text.index("\n", text.index("**Owns:**", i))
        text = text[:j] + f"\n**Steps:** {st}" + text[j:]
    p.write_text(text, encoding="utf-8")
    return p


def lines(msg):
    return msg.splitlines()


def test_steps_runs_examples():
    assert fleet_io.steps_runs("1 failing test, 2 run: FAIL, 3 implement, 4 run: PASS, 5 run TestCompactDue") == ["TestCompactDue"]
    assert fleet_io.steps_runs("1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS") == []
    assert fleet_io.steps_runs("1 edit, 2 run `tests/scripts/test_x.py`, 3 run: pass") == ["tests/scripts/test_x.py"]


def test_steps_runs_empty_and_odd():
    assert fleet_io.steps_runs("") == []
    assert fleet_io.steps_runs("2 run: FAIL (red)") == []
    assert fleet_io.steps_runs("5 run X, 6 run X") == ["X"]
    assert fleet_io.steps_runs("5 run failover_test.py") == ["failover_test.py"]
    assert fleet_io.steps_runs("5 run PasswordTests") == ["PasswordTests"]


def test_fast_line_offers_affected(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "src/a.py, tests/a_test.py"}])
    msg = fleet_io.task_message(plan, ["T1"], "/sl/sl", "/sl")
    assert ("Verify: `/sl/sl run_tests --fast tests/a_test.py --task T1 --background` "
            "(or `/sl/sl run_tests --affected --task T1 --background`, which picks the tests your change touches)" + TAIL) in lines(msg)


def test_steps_test_file_joins_fast_paths(tmp_path):
    plan = plan_with(tmp_path, [{"id": "T1", "owns": "src/a.py, tests/a_test.py"}], {"T1": "1 edit, 5 run tests/b_test.py"})
    msg = fleet_io.task_message(plan, ["T1"], "/sl/sl", "/sl")
    assert "run_tests --fast tests/a_test.py tests/b_test.py --task T1 --background`" in msg
    assert "Steps also run" not in msg


def test_steps_class_gets_line(tmp_path):
    plan = plan_with(tmp_path, [{"id": "T1", "owns": "src/a.py, tests/a_test.py"}], {"T1": "1 edit, 5 run TestCompactDue"})
    ls = lines(fleet_io.task_message(plan, ["T1"], "/sl/sl", "/sl"))
    i = next(k for k, x in enumerate(ls) if x.startswith("Verify: "))
    assert ls[i + 1] == "Steps also run: TestCompactDue" + ALSO


def test_batch_steps_line_per_member(tmp_path):
    plan = plan_with(tmp_path, [{"id": "T1", "owns": "src/a.py, tests/a_test.py"}, {"id": "T2", "owns": "src/b.py, tests/b_test.py"}], {"T2": "5 run TestX"})
    ls = lines(fleet_io.task_message(plan, ["T1", "T2"], "/sl/sl", "/sl"))
    i = next(k for k, x in enumerate(ls) if x.startswith("Verify T2: "))
    assert ls[i + 1] == "Steps also run T2: TestX" + ALSO
    assert not any(x.startswith("Steps also run T1") for x in ls)


def test_cmd_and_build_forms_unchanged(tmp_path):
    plan = plan_with(tmp_path, [{"id": "T1", "owns": "src/a.py", "tests": "cmd=make check"}, {"id": "T2", "owns": "Sources/App/A.swift", "tests": "build"}],
                     {"T1": "5 run tests/b_test.py", "T2": "5 run tests/c_test.py"})
    ls = lines(fleet_io.task_message(plan, ["T1", "T2"], "/sl/sl", "/sl"))
    assert "Verify T1: `/sl/sl run_tests --task T1 --background` (runs its **Tests:** cmd=`make check`)" + TAIL in ls
    assert "Verify T2: `/sl/sl run_tests --full --task T2 --background` (Tests: build, a build check)" + TAIL in ls
    assert "Steps also run T1: tests/b_test.py" + ALSO in ls
    assert "Steps also run T2: tests/c_test.py" + ALSO in ls


# --- fleet_io_t3 ----------------------------------------------------------------------------------------------------

@pytest.fixture
def finishes(monkeypatch):  # fleet.finish_stopping is T10's: record its calls
    calls = []
    monkeypatch.setattr(fleet_io, "finish_stopping", lambda sd: calls.append(str(sd)) or [], raising=False)
    return calls


def edit(world, wid="W1", **fields):
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"][wid].update(fields)
    (world.sd / "fleet.json").write_text(json.dumps(data))


def record(world, wid="W1"):
    return json.loads((world.sd / "fleet.json").read_text())["workers"][wid]


def stopping(world, **extra):
    edit(world, state="stopping", task="T3", sent=world.clock.t[0], **extra)


@pytest.mark.usefixtures("finishes")
def test_stopping_refusal(fleet_io_world, fake):
    assert io.stopping_refusal(fleet_io_world.sd, "W1") is None
    stopping(fleet_io_world)
    assert io.stopping_refusal(fleet_io_world.sd, "W1") == f"W1 is stopping: its t3-stop interrupt is pending; send nothing until sl fleet status --plan {fleet_io_world.sd} shows it stopped"
    assert io.stopping_refusal(fleet_io_world.sd, "W9") is None


@pytest.mark.usefixtures("finishes")
def test_send_refused_under_lock(fleet_io_world, fake, monkeypatch):
    real = io.fs.locked

    def locked(sd):  # the stop lands between send's first read and its claim
        edit(fleet_io_world, state="stopping", task="T3")
        return real(sd)
    monkeypatch.setattr(io.fs, "locked", locked)
    with pytest.raises(io.hc.HerdrError) as e:
        io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T4"], "/sl/sl", "/sl")
    assert e.value.code == "send_pending" and "is stopping" in e.value.message
    assert fake.of("send") == [] and "pending" not in record(fleet_io_world)
    assert io.claim_send(fleet_io_world.sd, "W1", "T4", 5) == io.stopping_refusal(fleet_io_world.sd, "W1")


@pytest.mark.usefixtures("finishes")
def test_late_report_keeps_stopping(fleet_io_world, fake, monkeypatch, capsys):
    stopping(fleet_io_world)
    monkeypatch.setattr(worker_backend, "states", lambda sds, client=None: ({"t3:thr-1": "idle"}, True))
    out = io.wait_runs([fleet_io_world.sd], None, io.SETTLE_MS * 3)
    assert [(r["id"], r["status"]) for r in out] == [("W1", "DONE")]
    assert (fleet_io_world.sd / "fleet" / "reports" / "T3.json").is_file() and (fleet_io_world.sd / "fleet" / "reports" / "T3.md").is_file()
    w = record(fleet_io_world)
    assert (w["state"], w["task"]) == ("stopping", "T3")
    assert io.wait_runs([fleet_io_world.sd], None, 10) == []  # collected: not waited on again


@pytest.mark.usefixtures("finishes")
def test_send_text_refused(fleet_io_world, fake, capsys):
    stopping(fleet_io_world)
    why = io.stopping_refusal(fleet_io_world.sd, "W1")
    with pytest.raises(io.hc.HerdrError) as e:
        io.send_text(fleet_io_world.sd, "W1", "x")
    assert e.value.code == "send_pending" and e.value.message == why
    assert io.main(["send", "W1", "--text", "x", "--plan", str(fleet_io_world.plan)]) != 0
    assert why in capsys.readouterr().err and fake.of("send") == []


@pytest.mark.usefixtures("finishes")
def test_ask_skips_stopping(fleet_io_world, fake):
    stopping(fleet_io_world)
    assert io._ask(fleet_io_world.sd, "W1", record(fleet_io_world)) is None and fake.of("send") == []


@pytest.mark.usefixtures("finishes")
def test_wait_pends_stopping(fleet_io_world, fake, monkeypatch, capsys):
    stopping(fleet_io_world)
    monkeypatch.setattr(worker_backend, "states", lambda sds, client=None: ({"t3:thr-1": "working"}, True))
    assert io.wait_runs([fleet_io_world.sd], None, 10) == []
    assert "TIMEOUT W1" in capsys.readouterr().out
    edit(fleet_io_world, sent=0)  # a stopping worker that was never sent anything is not waited on
    assert io.wait_runs([fleet_io_world.sd], None, 10) == []


@pytest.mark.usefixtures("finishes")
def test_wait_finishes_stops(fleet_io_world, fake, monkeypatch, finishes):
    polls = []
    monkeypatch.setattr(worker_backend, "states", lambda sds, client=None: polls.append(1) or ({"t3:thr-1": "working"}, True))
    edit(fleet_io_world, state="busy", task="T3", sent=fleet_io_world.clock.t[0])
    io.wait_runs([fleet_io_world.sd], None, 10)
    assert polls and finishes == []
    stopping(fleet_io_world)
    polls.clear()
    io.wait_runs([fleet_io_world.sd], None, 10)
    assert polls and len(finishes) == len(polls) and {str(Path(c).resolve()) for c in finishes} == {str(fleet_io_world.sd.resolve())}


@pytest.mark.usefixtures("finishes")
def test_multi_run_w1_t3(fleet_io_world, fake, monkeypatch, tmp_path, capsys):
    edit(fleet_io_world, state="busy", task="T3", sent=fleet_io_world.clock.t[0])
    sd2 = tmp_path / "proj2" / ".superlite"
    sd2.mkdir(parents=True)
    (sd2 / "fleet.json").write_text(json.dumps({"on": True, "backend": "t3", "next": 2, "workers": {"W1": {
        "name": "sl-proj2-w1", "backend": "t3", "thread": "thr-2", "account": "claude1", "agent": "superlite:implementer", "tier": "sonnet",
        "state": "busy", "task": "T3", "sent": fleet_io_world.clock.t[0], "started": 1000}}}))
    monkeypatch.setattr(worker_backend, "states", lambda sds, client=None: ({"t3:thr-1": "idle", "t3:thr-2": "idle"}, True))
    out = io.wait_runs([fleet_io_world.sd, sd2], None, io.SETTLE_MS * 3)
    assert sorted((r["id"], r["status"], r["run"]) for r in out) == sorted([("W1", "DONE", str(fleet_io_world.sd.resolve())), ("W1", "DONE", str(sd2.resolve()))])
    lines = [x for x in capsys.readouterr().out.splitlines() if " T3 DONE " in x]
    assert len(lines) == 2 and all(x.startswith((f"{fleet_io_world.sd.resolve()}: ", f"{sd2.resolve()}: ")) for x in lines)


@pytest.mark.usefixtures("finishes")
def test_one_turn_release_retires(fleet_io_world, fake, monkeypatch):
    edit(fleet_io_world, state="busy", task="T3", sent=fleet_io_world.clock.t[0], one_turn=True)
    stops = []
    monkeypatch.setattr(fleet_io, "stop", lambda sd, ids, *a, **k: stops.append((str(sd), list(ids))))
    monkeypatch.setattr(worker_backend, "states", lambda sds, client=None: ({"t3:thr-1": "idle"}, True))
    out = io.wait_runs([fleet_io_world.sd], None, io.SETTLE_MS * 3)
    assert out[0]["status"] == "DONE" and stops == [(str(fleet_io_world.sd), ["W1"])]
    assert record(fleet_io_world)["state"] == "ready"


@pytest.mark.usefixtures("finishes")
def test_wait_drops_stopped_worker(fleet_io_world, fake, monkeypatch, capsys):  # finish_stopping turns a waited worker stopped: the wait ends with one STOPPED line
    stopping(fleet_io_world)
    monkeypatch.setattr(worker_backend, "states", lambda sds, client=None: ({"t3:thr-1": "idle"}, True))

    def finish(sd):
        edit(fleet_io_world, state="stopped", task=None)
        return ["W1 stopped (thread thr-1 idle)"]
    monkeypatch.setattr(fleet_io, "finish_stopping", finish)
    out = io.wait_runs([fleet_io_world.sd], None, io.SETTLE_MS * 20)
    assert [(r["id"], r["status"]) for r in out] == [("W1", "STOPPED")]
    text = capsys.readouterr().out
    assert "W1 W1 STOPPED" in text and "TIMEOUT" not in text


@pytest.mark.usefixtures("finishes")
def test_ask_skips_stopped(fleet_io_world, fake):
    edit(fleet_io_world, state="stopped", task=None, sent=fleet_io_world.clock.t[0])
    assert io._ask(fleet_io_world.sd, "W1", record(fleet_io_world)) is None and fake.of("send") == []


# --- fleet_io_task_cmd_475 ------------------------------------------------------------------------------------------
# #475: the fleet task message names a task's `cmd=` in its Verify line.

def plan_io_task_cmd(tmp_path, tasks):
    out = ["# Plan", "**Goal:** test.", "", "Global constraints:", "- small", "", "```mermaid", "flowchart LR", "  T1[a]", "  %% taskgraph", "```", ""]
    for tid, owns, tests in tasks:
        out += [f"### {tid} thing · Complexity 1", f"**Owns:** {owns}", f"**Tests:** {tests}", ""]
    p = tmp_path / "plan.md"
    p.write_text("\n".join(out), encoding="utf-8")
    return p


def test_cmd_task_verify_line(tmp_path):
    p = plan_io_task_cmd(tmp_path, [("T1", "src/a.py, tests/hooks/test.sh", "fast cmd=bash tests/hooks/test.sh")])
    msg = fleet_io.task_message(p, ["T1"], "/sl/sl", "/sl")
    assert ("Verify: `/sl/sl run_tests --task T1 --background` (runs its **Tests:** cmd=`bash tests/hooks/test.sh`)" + TAIL) in msg
    assert "run_tests --fast" not in msg


def test_batch_with_cmd_task_gets_line_per_task(tmp_path):
    p = plan_io_task_cmd(tmp_path, [("T1", "tests/hooks/test.sh", "fast cmd=bash tests/hooks/test.sh"), ("T2", "src/b.py, tests/test_b.py", "fast")])
    msg = fleet_io.task_message(p, ["T1", "T2"], "/sl/sl", "/sl")
    assert "Verify T1: `/sl/sl run_tests --task T1 --background` (runs its **Tests:** cmd=`bash tests/hooks/test.sh`)" in msg
    assert ("Verify T2: `/sl/sl run_tests --fast tests/test_b.py --task T2 --background` (or `/sl/sl run_tests --affected --task T2 --background`, which picks the tests your change touches)" + TAIL) in msg
    assert "\nVerify: " not in msg


def test_no_cmd_lines_unchanged(tmp_path):
    p = plan_io_task_cmd(tmp_path, [("T1", "src/a.py, tests/test_a.py", "fast"), ("T2", "app/x.swift", "build"), ("T3", "docs/a.md", "fast")])
    assert ("Verify: `/sl/sl run_tests --fast tests/test_a.py --task T1 --background` (or `/sl/sl run_tests --affected --task T1 --background`, which picks the tests your change touches)" + TAIL) in fleet_io.task_message(p, ["T1"], "/sl/sl", "/sl")
    assert ("Verify: `/sl/sl run_tests --full --task T2 --background` (Tests: build, a build check)" + TAIL) in fleet_io.task_message(p, ["T2"], "/sl/sl", "/sl")
    assert "Verify: no test command (no code file in Owns)" in fleet_io.task_message(p, ["T3"], "/sl/sl", "/sl")


# --- fleet_io_transcript_lag ----------------------------------------------------------------------------------------

CHANGES = "Verdict: CHANGES_REQUESTED\n```json\n" + json.dumps({"status": "CHANGES_REQUESTED", "findings": [{"file": "a.py", "line": 3, "problem": "p", "fix": "f", "tier": 1}]}) + "\n```\n"


def stop_io_transcript_lag(world, sent, tr, last):
    (world.sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": sent + 10, "agent_id": "W1", "type": "x", "transcript": str(tr) if tr else "", "last": last}) + "\n")


def setup_io_transcript_lag(world, reviewer=False):
    if reviewer:
        f = world.sd / "fleet.json"; d = json.loads(f.read_text()); d["workers"]["W1"].update({"role": "final-reviewer", "one_turn": True}); f.write_text(json.dumps(d))
    fleet_io.send(world.sd, world.plan, "W1", ["T3"], "/sl/sl", "/sl"); return world.clock.t[0]


def test_transcript_appearing_after_first_poll_is_the_report(fleet_io_world, tmp_path, monkeypatch, capsys):
    stops = []; monkeypatch.setattr(fleet_io, "_stop_worker", lambda sd, wid: stops.append(wid))
    sent = setup_io_transcript_lag(fleet_io_world, True); tr = tmp_path / "w1.jsonl"; stop_io_transcript_lag(fleet_io_world, sent, tr, "Verdict: CHANGES_REQUESTED")
    fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    real = fleet_io.sleep; n = []
    def sl(s):
        if not n: transcript(tr, CHANGES)
        n.append(1); real(s)
    monkeypatch.setattr(fleet_wire, "sleep", sl)
    out = fleet_io.wait(fleet_io_world.sd, ["W1"], 60000)
    assert out[0]["status"] == "CHANGES_REQUESTED" and out[0]["findings"] == 1
    assert (fleet_io_world.sd / "fleet" / "reports" / "T3.md").read_text() == CHANGES
    assert "(transcript unread)" not in capsys.readouterr().out and stops == ["W1"]


def test_stale_transcript_without_status_is_reread(fleet_io_world, tmp_path, monkeypatch):
    sent = setup_io_transcript_lag(fleet_io_world); tr = tmp_path / "w1.jsonl"; rec(tr, user("task"), assistant("Reading the packet."))
    stop_io_transcript_lag(fleet_io_world, sent, tr, "Verdict: APPROVED"); fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    real = fleet_io.sleep; n = []
    def sl(s):
        if not n: rec(tr, user("task"), assistant("Reading the packet."), assistant("Verdict: APPROVED\nChecked: x"))
        n.append(1); real(s)
    monkeypatch.setattr(fleet_wire, "sleep", sl)
    assert fleet_io.wait(fleet_io_world.sd, ["W1"], 60000)[0]["status"] == "APPROVED"
    assert (fleet_io_world.sd / "fleet" / "reports" / "T3.md").read_text() == "Verdict: APPROVED\nChecked: x"


def test_transcript_never_flushed_is_unknown_not_the_cut_line(fleet_io_world, tmp_path, monkeypatch, capsys):
    stops = []; monkeypatch.setattr(fleet_io, "_stop_worker", lambda sd, wid: stops.append(wid))
    sent = setup_io_transcript_lag(fleet_io_world, True); cut = "Verdict: CHANGES_REQUESTED - 3 findings ..."
    stop_io_transcript_lag(fleet_io_world, sent, tmp_path / "missing.jsonl", cut); fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    out = fleet_io.wait(fleet_io_world.sd, ["W1"], 60000)
    assert out[0]["status"] == "UNKNOWN" and out[0]["findings"] == 0
    md = (fleet_io_world.sd / "fleet" / "reports" / "T3.md").read_text()
    assert md.startswith("UNKNOWN (transcript empty or behind its stop record after 10 s:")
    assert "Stop record line (cut at 160 chars, not the report):\n" + cut in md
    assert json.loads((fleet_io_world.sd / "fleet" / "reports" / "T3.json").read_text())["status"] == "UNKNOWN"
    assert "Last pane lines:\n" in md and fleet_io_world.fh.screen in md
    assert capsys.readouterr().out.splitlines()[-1].endswith("(transcript unread)") and stops == []


def test_lag_window_is_read_ms(fleet_io_world, tmp_path, capsys):
    sent = setup_io_transcript_lag(fleet_io_world); stop_io_transcript_lag(fleet_io_world, sent, tmp_path / "missing.jsonl", "Status: DONE"); fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    t0 = fleet_io_world.clock.t[0]
    assert fleet_io.wait(fleet_io_world.sd, ["W1"], 60000)[0]["status"] == "UNKNOWN"
    assert fleet_io.READ_MS <= fleet_io_world.clock.t[0] - t0 <= fleet_io.READ_MS + 2000
    sent = setup_io_transcript_lag(fleet_io_world); stop_io_transcript_lag(fleet_io_world, sent, tmp_path / "missing.jsonl", "Status: DONE")
    capsys.readouterr()
    assert fleet_io.wait(fleet_io_world.sd, ["W1"], fleet_io.READ_MS - 2001) == [] and "TIMEOUT W1" in capsys.readouterr().out


def test_stop_without_transcript_uses_last(fleet_io_world):
    sent = setup_io_transcript_lag(fleet_io_world); stop_io_transcript_lag(fleet_io_world, sent, None, "Status: DONE"); fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    assert fleet_io.wait(fleet_io_world.sd, ["W1"], 60000)[0]["status"] == "DONE"


def test_flushed_transcript_read_once(fleet_io_world, tmp_path, monkeypatch):
    sent = setup_io_transcript_lag(fleet_io_world); tr = tmp_path / "w1.jsonl"; transcript(tr, "Status: DONE\nFiles: a.py"); stop_io_transcript_lag(fleet_io_world, sent, tr, "Status: DONE")
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W2", ["T4"], "/sl/sl", "/sl")
    calls = []; real = fleet_io.report_text; monkeypatch.setattr(fleet_io, "report_text", lambda t: (calls.append(t), real(t))[1])
    fleet_io_world.fh.states = [{"sl-proj-w1": "done", "sl-proj-w2": "working"}]
    out = fleet_io.wait(fleet_io_world.sd, ["W1", "W2"], 5000)
    assert [r["id"] for r in out] == ["W1"] and len(calls) == 1


def test_lags_rules():
    assert fleet_io._lags("", "x", "T3") is True
    assert fleet_io._lags("Reading.", "Status: DONE", "T3") is True
    assert fleet_io._lags("Reading.", "still busy", "T3") is False
    assert fleet_io._lags("Status: DONE", "", "T3") is False


# --- from test_inline_red_gaps_1793.py ------------------------------------------------------------------------
# tests/scripts/test_inline_red_gaps_1793.py - inline_red_gaps lists the missing red runs of an inline run (#1793)


WHEN = time.strftime("%Y-%m-%d %H:%M", time.localtime(0))
OWN = f"no failing run_tests run logged since {WHEN} for tests/test_a.py: take your fix out, run the test red, put it back (a fixer's fix shows it in its `- red:` line)"


def report(sd, label, text, role="fixer", mtime=None):
    d = Path(sd) / "fleet" / "reports"; d.mkdir(parents=True, exist_ok=True)
    md = d / f"{label}.md"; md.write_text(text)
    js = d / f"{label}.json"
    js.write_text(json.dumps({"id": label, "label": label, "role": role, "status": "DONE", "report": str(md)}))
    if mtime is not None:
        os.utime(js, (mtime, mtime)); os.utime(md, (mtime, mtime))


def incidents(sd, *entries):
    (Path(sd) / "incidents.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))


def inc(file="tests/test_a.py", kind="test-failure", resolution="open", epoch=5.0, agent="run_tests"):
    return {"file": file, "kind": kind, "resolution": resolution, "epoch": epoch, "agent": agent}


def test_fixer_line_without_red(tmp_path):
    report(tmp_path, "F1", "FIXED - x off by one\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == ["fixer F1: `FIXED - x off by one` has no `- red:` line"]


def test_fixer_red_without_failure(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: 3 passed\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == ["fixer F1: `FIXED - x` red `3 passed` names no failing test"]


def test_fixer_proven_red_and_no_test_lines_pass(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: 1 failed, 2 passed\n- FIXED - y - no test: doc-only\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == []


def test_not_fixed_and_implementer_reports_ignored(tmp_path):
    report(tmp_path, "F1", "NOT_FIXED - z - reason\n")
    report(tmp_path, "T1", "FIXED - q\n", role="implementer")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == []


def test_old_fixer_report_ignored(tmp_path):
    report(tmp_path, "F1", "FIXED - x\n", mtime=100)
    assert io.inline_red_gaps(tmp_path, 200.0, []) == []


def test_own_test_without_incident(tmp_path):
    incidents(tmp_path)
    assert io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"]) == [OWN]


def test_open_incident_proves_red(tmp_path):
    for f in ("tests/test_a.py", "./tests/test_a.py", "/w/x/tests/test_a.py"):
        incidents(tmp_path, inc(file=f))
        assert io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"]) == []


def test_fixed_or_old_incident_does_not_count(tmp_path):
    incidents(tmp_path, inc(resolution="fixed"))
    assert io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"]) == [OWN]
    incidents(tmp_path, inc(epoch=5.0))
    got = io.inline_red_gaps(tmp_path, 10.0, ["tests/test_a.py"])
    assert len(got) == 1 and got[0].startswith("no failing run_tests run logged since ")


def test_non_test_files_ignored(tmp_path):
    assert io.inline_red_gaps(tmp_path, 0.0, ["src/a.py", "README.md"]) == []


def test_files_cut_after_five(tmp_path):
    files = [f"tests/test_{i}.py" for i in range(7)]
    got = io.inline_red_gaps(tmp_path, 0.0, files)
    assert len(got) == 1 and "for tests/test_0.py, tests/test_1.py, tests/test_2.py, tests/test_3.py, tests/test_4.py and 2 more:" in got[0]


def test_bad_json_skipped(tmp_path):
    d = tmp_path / "fleet" / "reports"; d.mkdir(parents=True)
    (d / "bad.json").write_text("{nope")
    (tmp_path / "incidents.jsonl").write_text("not json\n[1]\n")
    assert io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"]) == [OWN]


def test_accepted_closing_row_alone_does_not_count(tmp_path):
    for res in ("accepted", "wontfix", "fixed"):
        incidents(tmp_path, inc(resolution=res))
        assert io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"]) == [OWN]


def test_open_row_then_fixed_row_counts(tmp_path):
    incidents(tmp_path, inc(), inc(resolution="fixed"))
    assert io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"]) == []


def test_manual_incident_does_not_count(tmp_path):
    incidents(tmp_path, inc(agent="coordinator"))
    assert io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"]) == [OWN]


def test_same_name_in_two_packages_needs_its_own_run(tmp_path):
    incidents(tmp_path, inc())
    files = ["packages/a/tests/test_a.py", "packages/b/tests/test_a.py"]
    got = io.inline_red_gaps(tmp_path, 0.0, files)
    assert len(got) == 1 and "for packages/a/tests/test_a.py, packages/b/tests/test_a.py:" in got[0]


def test_unique_suffix_matches(tmp_path):
    incidents(tmp_path, inc())
    assert io.inline_red_gaps(tmp_path, 0.0, ["packages/a/tests/test_a.py"]) == []


def test_four_field_summary_red(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: 0 1 0 0.4\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == []


def test_four_field_summary_green(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: 3 0 0 0.4\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == ["fixer F1: `FIXED - x` red `3 0 0 0.4` names no failing test"]


def test_zero_failure_forms_are_gaps(tmp_path):
    for red in ("failed=0", "no failures"):
        report(tmp_path, "F1", f"FIXED - x - red: {red}\n")
        assert io.inline_red_gaps(tmp_path, 0.0, []) == [f"fixer F1: `FIXED - x` red `{red}` names no failing test"]


def test_remote_fixer_red_covers_its_test(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: 1 failed, 2 passed\nregression test tests/test_a.py\n")
    incidents(tmp_path)
    got = io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py", "tests/test_b.py"])
    assert len(got) == 1 and " for tests/test_b.py:" in got[0]


def test_fixer_without_proven_red_covers_nothing(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: 3 passed\nregression test tests/test_a.py\n")
    incidents(tmp_path)
    got = io.inline_red_gaps(tmp_path, 0.0, ["tests/test_a.py"])
    assert got[0].startswith("fixer F1:") and got[1] == OWN


def test_red_gap_unchanged():
    assert io.red_gap("/nonexistent", "T1", ["tests/test_a.py"]) is None


def test_precollection_failure_is_a_gap(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: run_tests failed before collecting tests\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == ["fixer F1: `FIXED - x` red `run_tests failed before collecting tests` names no failing test"]


def test_code_formatted_summary_is_proven(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: `0 1 0 0.4`\nFIXED - y - red: `tests (fast): 2 passed, 4 failed`\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == []


def test_no_test_marker_wins_over_red_marker(tmp_path):
    report(tmp_path, "F1", "FIXED - x - no test: doc-only - red: none\n")
    assert io.inline_red_gaps(tmp_path, 0.0, []) == []


def test_absolute_path_credits_longest_changed_file_only(tmp_path):
    incidents(tmp_path, inc(file="/r/pkg/tests/test_a.py"))
    got = io.inline_red_gaps(tmp_path, 0.0, ["pkg/tests/test_a.py", "tests/test_a.py"])
    assert len(got) == 1 and " for tests/test_a.py:" in got[0]


def test_relative_path_ambiguous_before_filtering(tmp_path):
    report(tmp_path, "F1", "FIXED - x - red: 1 failed\nregression pkg/tests/test_a.py\n")
    incidents(tmp_path, inc(file="tests/test_a.py"))
    got = io.inline_red_gaps(tmp_path, 0.0, ["pkg/tests/test_a.py", "other/tests/test_a.py"])
    assert len(got) == 1 and " for other/tests/test_a.py:" in got[0]
