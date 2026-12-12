"""Session lifecycle hooks: session start and end, stop and final review, agent and worker capture, prompt and human
reply records, compaction, permission, feedback reminder and the T3 hooks."""
from __future__ import annotations

import atexit
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import NamedTuple

import pytest
from helpers import ROOT, run, SCRIPTS
from helpers.hooks import run_hook, sd
from helpers.state_dirs import A, B, ORCH, repo, sl
from hook_cmd import hook_argv

from superlite.core import state
from superlite.core import telemetry
from superlite.feedback import cli as feedback
from superlite.hooks.dispatch import EVENTS as DISPATCH_EVENTS
from superlite.hooks.dispatch import legacy_hooks

import _fixtures  # noqa: F401  drops the host vars, sets the disk floor 0 and a git identity, copies the fixtures
from _fixtures import HOST_VARS
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]
from superlite.orchestrator import corrections

# a session home at import: module-level ENV dicts and subprocesses never see the real ~/.superlite (#550)
_SESSION_HOME = tempfile.mkdtemp(prefix="sl-home-")
os.environ["SUPERLITE_HOME"] = _SESSION_HOME
atexit.register(shutil.rmtree, _SESSION_HOME, True)
os.environ["SUPERLITE_GUARD_SECONDS"] = "30"  # the judge's wall-clock budget under suite load (#739)
QUIET = {"SUPERLITE_AUTOCOMMIT": "1", "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0",
         "SUPERLITE_DISK_REMEASURE_S": "0", "SUPERLITE_FORECAST_LIVE": "0", "SUPERLITE_MACHINE_LIMIT": "0",
         "SUPERLITE_MACHINE_FLOOR": "0", "SUPERLITE_MCP_CHECK": "0", "SUPERLITE_LEAD_CAP_LIVE": "0",
         "SUPERLITE_IN_PROGRESS_LIVE": "0", "SUPERLITE_AUTH_STATUS_LIVE": "0"}


@pytest.fixture(autouse=True)
def _isolated_superlite_home(tmp_path, monkeypatch):
    """The user's ~/.superlite, real machine load, MCP servers and host session stay out of every test."""
    homes = {"SUPERLITE_HOME": "_sl_home", "SUPERLITE_USER_TEST_CMD": "_user_test_cmd.json",
             "SUPERLITE_DERIVED_DATA_HOME": "_derived_data", "SUPERLITE_SCRATCH_HOME": "_scratch"}
    for k, v in {**QUIET, **{k: str(tmp_path / v) for k, v in homes.items()}}.items():
        monkeypatch.setenv(k, v)
    for var in HOST_VARS:
        monkeypatch.delenv(var, raising=False)



# --- fleet_hooks
# tests/scripts/test_fleet_hooks.py
HOOKS = ROOT / "hooks"
def worker_env(sd):
    return {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_FLEET_AGENT": "superlite:implementer", "SUPERLITE_STATE_DIR": str(sd)}
def test_worker_stop_writes_record(sd):
    stdin = json.dumps({"session_id": "s1", "transcript_path": "/t/w1.jsonl", "last_assistant_message": "Status: DONE\nFiles: a"})
    r = run_hook("capture-worker-stop", stdin, worker_env(sd), sd.parent); assert r.returncode == 0
    rec = json.loads((sd / "metrics.jsonl").read_text().splitlines()[-1])
    assert rec["ev"] == "stop" and rec["agent_id"] == "W1" and rec["type"] == "fleet:superlite:implementer"
    assert rec["transcript"] == "/t/w1.jsonl" and rec["last"] == "Status: DONE Files: a" and isinstance(rec["t"], int) and rec["t"] > 10**12
def test_worker_stop_silent_without_env(sd):
    r = run_hook("capture-worker-stop", json.dumps({"session_id": "s1", "transcript_path": "/t"}), {"SUPERLITE_STATE_DIR": str(sd)}, sd.parent)
    assert r.returncode == 0 and r.stdout == "" and not (sd / "metrics.jsonl").exists()
def test_worker_stop_silent_when_stop_hook_active(sd):
    stdin = json.dumps({"session_id": "s1", "transcript_path": "/t", "stop_hook_active": True, "last_assistant_message": "x"})
    r = run_hook("capture-worker-stop", stdin, worker_env(sd), sd.parent)
    assert r.returncode == 0 and not (sd / "metrics.jsonl").exists()
def test_guard_exempts_worker(sd):
    call = json.dumps({"session_id": "s1", "tool_name": "Write", "tool_input": {"file_path": str(sd.parent / "src" / "a.py"), "content": "x"}, "cwd": str(sd.parent)})
    r = run_hook("block-coordinator-edits", call, worker_env(sd), sd.parent)
    assert r.returncode == 0 and r.stdout.strip() == ""
    plain = run_hook("block-coordinator-edits", call, {"SUPERLITE_STATE_DIR": str(sd)}, sd.parent)
    assert plain.returncode != 0 or '"deny"' in plain.stdout or "Blocked" in plain.stderr
def test_session_start_worker_note(sd):
    stdin = json.dumps({"session_id": "s1", "source": "startup", "cwd": str(sd.parent)})
    r = run_hook("session-start", stdin, worker_env(sd), sd.parent); assert r.returncode == 0
    assert "superlite fleet worker W1" in r.stdout and "superlite:implementer" in r.stdout and "/superlite:start" not in r.stdout and json.loads(r.stdout)
    normal = run_hook("session-start", stdin, {}, sd.parent)  # #1347: the injected skill says "every role is a fleet worker"
    assert "You are superlite fleet worker" not in normal.stdout and "superlite" in normal.stdout
def test_hooks_json_registers_worker_stop():
    cfg = legacy_hooks()
    cmds = [h["command"] for entry in cfg["hooks"]["Stop"] for h in entry["hooks"]]
    assert any("final-review-check" in c for c in cmds) and any("capture-worker-stop" in c for c in cmds)
    assert [i for i, c in enumerate(cmds) if "final-review-check" in c][0] < [i for i, c in enumerate(cmds) if "capture-worker-stop" in c][0]


# --- capture_stop_bg_1180
# tests/scripts/test_capture_stop_bg_1180.py - the worker stop record says whether background work was in flight (#1180)
def hook(sd, stdin):
    r = run_hook("capture-worker-stop", stdin, worker_env(sd), sd.parent)
    assert r.returncode == 0
    return json.loads((sd / "metrics.jsonl").read_text().splitlines()[-1])
def inp(**extra):
    return json.dumps({"session_id": "s1", "transcript_path": "/t/w1.jsonl", "last_assistant_message": "Status: DONE", **extra})
def test_bg_true_when_tasks_in_flight(sd):
    tasks = [{"id": "bs5vdlml1", "type": "shell", "status": "running", "description": "dry run", "command": "maxapp testflight --skip-upload"}]
    rec = hook(sd, inp(background_tasks=tasks))
    assert rec["bg"] is True and rec["last"] == "Status: DONE"
def test_bg_false_when_empty(sd):
    assert hook(sd, inp(background_tasks=[]))["bg"] is False
def test_bg_absent_without_field(sd):
    assert "bg" not in hook(sd, inp())
def test_bg_ignores_text_mentioning_the_field(sd):
    assert hook(sd, inp(last_assistant_message='"background_tasks":[{"id":"x"}]', background_tasks=[]))["bg"] is False
def test_bg_pretty_printed_input(sd):
    stdin = json.dumps({"session_id": "s1", "transcript_path": "/t", "background_tasks": [{"id": "m1", "type": "monitor", "status": "running", "description": "watch"}]}, indent=2)
    assert hook(sd, stdin)["bg"] is True


# --- session_start_main_checkout_1479
HEAD = "Project corrections (binding, from the user; docs/superlite/corrections.md):"
BASH = shutil.which("bash")
def put(root, *rules):
    p = root / "docs" / "superlite" / "corrections.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# Corrections\n\n" + "".join(f"- {r}\n" for r in rules), encoding="utf-8")
def git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                    "-c", "core.hooksPath=/dev/null", *args], cwd=cwd, env=env, check=True, capture_output=True)
def repos(tmp_path, main_rules=None, wt_rules=None):
    main, wt = tmp_path / "main", tmp_path / "wt"
    main.mkdir()
    git(main, "init", "-q")
    git(main, "commit", "-q", "--allow-empty", "-m", "init")
    git(main, "worktree", "add", "-q", str(wt))
    if main_rules:
        put(main, *main_rules)
    if wt_rules:
        put(wt, *wt_rules)
    return main, wt
def ctx(proj, **env):
    stdin = json.dumps({"session_id": "s1", "source": "startup", "cwd": str(proj)})
    r = run_hook("session-start", stdin, env, proj)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
def state_line(text):
    return [line for line in text.splitlines() if line.startswith("Project state:")]
def test_worktree_gets_the_main_checkouts_line(tmp_path):
    _, wt = repos(tmp_path, ["Use uv", "German UI"], ["Use uv"])
    t = ctx(wt)
    assert HEAD + "\n- Use uv\n- German UI" in t
    assert t.count("- Use uv") == 1 and t.count("- German UI") == 1
def test_worktree_without_own_file(tmp_path):
    _, wt = repos(tmp_path, ["Use uv"])
    assert HEAD + "\n- Use uv" in ctx(wt)
def test_case_insensitive_duplicate_dropped(tmp_path):
    _, wt = repos(tmp_path, ["use uv"], ["Use uv"])
    t = ctx(wt)
    assert HEAD + "\n- Use uv" in t and "- use uv" not in t
def test_relative_gitdir_file(tmp_path):
    main, wt = tmp_path / "main", tmp_path / "wt2"
    (main / ".git" / "worktrees" / "wt2").mkdir(parents=True)
    wt.mkdir()
    (wt / ".git").write_text("gitdir: ../main/.git/worktrees/wt2\r\n", encoding="utf-8")
    put(main, "Use uv")
    assert HEAD + "\n- Use uv" in ctx(wt)
def test_oversize_main_file_skipped(tmp_path):
    _, wt = repos(tmp_path, ["é" * 1100], ["Use uv"])
    t = ctx(wt, LC_ALL="en_US.UTF-8", LANG="en_US.UTF-8")
    assert HEAD + "\n- Use uv\n\nWhen the user corrects you" in t
    assert "é" not in t
def test_main_checkout_unchanged(tmp_path):
    main, _ = repos(tmp_path, ["Use uv"], ["German UI"])
    t = ctx(main)
    assert HEAD + "\n- Use uv\n\nWhen the user corrects you" in t
    assert "German UI" not in t
def test_no_fork_in_a_worktree(tmp_path):
    _, wt = repos(tmp_path, ["Use uv"])
    normal = ctx(wt)
    stdin = json.dumps({"session_id": "s1", "source": "startup", "cwd": str(wt)})
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k != "CLAUDE_ENV_FILE"}
    env.update(CLAUDE_PLUGIN_ROOT=str(ROOT), PATH="")
    r = subprocess.run([BASH, *hook_argv("session-start")], input=stdin, capture_output=True, text=True, env=env, cwd=wt)
    assert r.returncode == 0 and r.stderr == "", r.stderr
    empty = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
    assert empty == normal and HEAD + "\n- Use uv" in empty
def test_nocasematch_left_off(tmp_path):
    main, wt = repos(tmp_path, None, ["Use uv"])
    without = ctx(wt)
    put(main, "USE UV", "Other")
    t = ctx(wt)
    assert t.count("- Other") == 1 and "- USE UV" not in t
    assert state_line(t) == state_line(without) != []
def test_nocasematch_restored_before_later_matches(tmp_path):
    # the lead id check runs after the corrections block: a leaked nocasematch would accept "w3" as a worker id
    _, wt = repos(tmp_path, ["Other"], ["Use uv"])
    t = ctx(wt, SUPERLITE_FLEET_ROLE="lead", SUPERLITE_FLEET_WORKER="w3")
    assert "- Other" in t
    assert "You are superlite batch lead W?." in t


# --- session_start_roles
# tests/scripts/test_session_start_roles.py
BUILD = "The coordinator sends your task as a message; build it, then finish with your report."
def note(sd, **extra):
    stdin = json.dumps({"session_id": "s1", "source": "startup", "cwd": str(sd.parent)})
    r = run_hook("session-start", stdin, {**worker_env(sd), **extra}, sd.parent)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
def test_implementer_note_is_unchanged(sd):
    assert BUILD in note(sd) and BUILD in note(sd, SUPERLITE_FLEET_ROLE="implementer")
@pytest.mark.parametrize("role,agent", [("fixer", "superlite:fixer-opus"), ("package-reviewer", "superlite:package-reviewer"),
                                        ("final-reviewer", "superlite:final-reviewer"), ("research", "superlite:researcher"),
                                        ("checker", "superlite:checker"), ("writer", "superlite:writer")])
def test_brief_roles_get_the_brief_note(sd, role, agent):
    assert note(sd, SUPERLITE_FLEET_ROLE=role, SUPERLITE_FLEET_AGENT=agent) == (
        f"You are superlite fleet worker W1 ({role}, {agent}). The coordinator sends one brief file: "
        "do what it says, then end with the status line and the JSON block it asks for. Do not start a superlite run.")
def test_unknown_role_falls_back_to_the_implementer_note(sd):
    t = note(sd, SUPERLITE_FLEET_ROLE='x" injected')
    assert BUILD in t and "injected" not in t


# --- stopfailure_capture_887
# tests/scripts/test_stopfailure_capture_887.py
# #887: a turn that ends on an API error fires StopFailure, not Stop; it is bound to capture-worker-stop so the
# worker's stop record still lands in metrics.jsonl (the record carries the API error text in `last`).
STOP_FAILURE_INPUT = {"session_id": "s1", "transcript_path": "/tmp/t1.jsonl", "cwd": "/tmp", "hook_event_name": "StopFailure",
                      "error": "rate_limit", "error_details": "429 Too Many Requests"}
@pytest.fixture
def sd_stopcapt887(tmp_path):
    d = tmp_path / "state"; d.mkdir(); return d
def worker_env_stopcapt887(sd_stopcapt887):
    return {"SUPERLITE_FLEET_WORKER": "W3", "SUPERLITE_FLEET_AGENT": "superlite:implementer", "SUPERLITE_FLEET_PARENT_DIR": str(sd_stopcapt887)}
def test_stopfailure_bound_to_capture_worker_stop():
    cfg = legacy_hooks()["hooks"]
    assert cfg["StopFailure"] == [{"hooks": [{"type": "command", "command": 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/capture-worker-stop"', "shell": "bash"}]}]
    assert [h["command"] for e in cfg["Stop"] for h in e["hooks"]] == [
        'bash "${CLAUDE_PLUGIN_ROOT}/hooks/final-review-check"', 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/capture-worker-stop"',
        'bash "${CLAUDE_PLUGIN_ROOT}/hooks/feedback-reminder"']
def test_stopfailure_payload_writes_stop_record(sd_stopcapt887):
    stdin = json.dumps({**STOP_FAILURE_INPUT, "last_assistant_message": "API Error: Rate limit reached"})
    r = run_hook("capture-worker-stop", stdin, worker_env_stopcapt887(sd_stopcapt887), sd_stopcapt887.parent)
    assert r.returncode == 0 and r.stdout == ""
    lines = (sd_stopcapt887 / "metrics.jsonl").read_text().splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert (rec["ev"], rec["agent_id"], rec["type"], rec["transcript"], rec["last"]) == (
        "stop", "W3", "fleet:superlite:implementer", "/tmp/t1.jsonl", "API Error: Rate limit reached")
def test_stopfailure_without_message_writes_empty_last(sd_stopcapt887):
    r = run_hook("capture-worker-stop", json.dumps(STOP_FAILURE_INPUT), worker_env_stopcapt887(sd_stopcapt887), sd_stopcapt887.parent)
    assert r.returncode == 0
    lines = (sd_stopcapt887 / "metrics.jsonl").read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["last"] == ""
def test_stopfailure_outside_worker_writes_nothing(sd_stopcapt887):
    env = {k: v for k, v in worker_env_stopcapt887(sd_stopcapt887).items() if k != "SUPERLITE_FLEET_WORKER"}
    r = run_hook("capture-worker-stop", json.dumps(STOP_FAILURE_INPUT), env, sd_stopcapt887.parent)
    assert r.returncode == 0 and not (sd_stopcapt887 / "metrics.jsonl").exists()


# --- worker_plumbing_hooks
def test_lead_stop_record_goes_to_the_parent_run(tmp_path):
    main, lsd = tmp_path / "main" / ".superlite", tmp_path / "wt" / ".superlite"
    for d in (main, lsd):
        d.mkdir(parents=True)
    env = {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_AGENT": "lead", "SUPERLITE_FLEET_ROLE": "lead", "SUPERLITE_STATE_DIR": str(lsd)}
    stdin = json.dumps({"session_id": "s1", "transcript_path": "/t/l.jsonl", "last_assistant_message": "Status: DONE"})
    run_hook("capture-worker-stop", stdin, {**env, "SUPERLITE_FLEET_PARENT_DIR": str(main)}, lsd.parent)
    rec = json.loads((main / "metrics.jsonl").read_text().splitlines()[-1])
    assert (rec["agent_id"], rec["type"], rec["last"]) == ("W2", "fleet:lead", "Status: DONE") and not (lsd / "metrics.jsonl").exists()
    run_hook("capture-worker-stop", stdin, {**env, "SUPERLITE_FLEET_PARENT_DIR": str(tmp_path / "gone")}, lsd.parent)
    assert (lsd / "metrics.jsonl").exists() and not (tmp_path / "gone").exists()
def test_worker_prompts_are_never_human_replies(tmp_path):
    sd = tmp_path / ".superlite"; sd.mkdir(); (sd / "orchestrator.json").write_text('{"mode": "human", "approved": false}')
    stdin = json.dumps({"session_id": "s1", "prompt": "go ahead and ship it"})
    run_hook("record-human-reply", stdin, {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_ROLE": "lead", "SUPERLITE_STATE_DIR": str(sd)}, tmp_path)
    assert not (sd / "human-replies.jsonl").exists()
    run_hook("record-human-reply", stdin, {"SUPERLITE_STATE_DIR": str(sd)}, tmp_path)
    assert json.loads((sd / "human-replies.jsonl").read_text())["approves"] is True
def test_permission_dialogs_are_denied_in_every_fleet_pane(tmp_path):
    req = json.dumps({"session_id": "s1", "hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": "rm -rf x"}})
    for role in ("lead", "implementer", "final-reviewer"):
        d = json.loads(run_hook("deny-worker-permission", req, {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_ROLE": role}, tmp_path).stdout)
        dec = d["hookSpecificOutput"]
        assert (dec["hookEventName"], dec["decision"]["behavior"]) == ("PermissionRequest", "deny") and "No human watches this pane" in dec["decision"]["message"]
    assert run_hook("deny-worker-permission", req, {}, tmp_path).stdout == ""
    cfg = legacy_hooks()
    assert [h["command"] for e in cfg["hooks"]["PermissionRequest"] for h in e["hooks"]] == ['bash "${CLAUDE_PLUGIN_ROOT}/hooks/deny-worker-permission"']


# --- capture_hooks
LAUNCH = hook_argv("capture-agent-launch")
STOP = hook_argv("capture-agent-stop")
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
LAUNCH_PAYLOAD = {
    "tool_name": "Agent",
    "tool_input": {"subagent_type": "implementer-haiku", "description": "T1 build parser",
                   "prompt": "do it", "model": "haiku"},
    "tool_response": {"status": "async_launched", "agentId": "a123", "description": "T1 build parser",
                      "resolvedModel": "claude-haiku-5-5", "outputFile": "x"},
}
STOP_PAYLOAD = {
    "hook_event_name": "SubagentStop", "agent_id": "a123", "agent_type": "implementer-haiku",
    "agent_transcript_path": "C:\\Users\\me\\.claude\\agent-a123.jsonl", "last_assistant_message": "Done: T1",
    "session_id": "s", "transcript_path": "t",
}
@pytest.fixture
def proj(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "pool.json").write_text("{}")
    return tmp_path
def run_capthook(hook, proj, payload=None, raw=None):
    if raw is None:
        raw = json.dumps(payload)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
    return subprocess.run([BASH, *hook], input=raw, capture_output=True, text=True, env=env)
def records(proj):
    p = proj / ".superlite" / "metrics.jsonl"
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
def ms():
    return time.time() * 1000
def test_launch_record(proj):
    t0 = ms()
    r = run_capthook(LAUNCH, proj, LAUNCH_PAYLOAD)
    t1 = ms()
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
    (rec,) = records(proj)
    t = rec.pop("t")
    assert t0 - 50 <= t <= t1 + 50
    assert rec == {"ev": "launch", "agent_id": "a123", "type": "implementer-haiku",
                   "model": "claude-haiku-5-5", "desc": "T1 build parser"}
    assert list(json.loads((proj / ".superlite" / "metrics.jsonl").read_text()).keys())[:2] == ["ev", "t"]
def test_stop_record(proj):
    t0 = ms()
    r = run_capthook(STOP, proj, STOP_PAYLOAD)
    t1 = ms()
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
    (rec,) = records(proj)
    t = rec.pop("t")
    assert t0 - 50 <= t <= t1 + 50
    assert rec == {"ev": "stop", "agent_id": "a123", "type": "implementer-haiku",
                   "transcript": "C:/Users/me/.claude/agent-a123.jsonl", "last": "Done: T1"}
def test_records_append(proj):
    run_capthook(LAUNCH, proj, LAUNCH_PAYLOAD)
    run_capthook(STOP, proj, STOP_PAYLOAD)
    assert [r["ev"] for r in records(proj)] == ["launch", "stop"]
@pytest.mark.parametrize("marker", ["stable.json", "prime.md", "pool.json"])
def test_markers(tmp_path, marker):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / marker).write_text("x")
    run_capthook(STOP, tmp_path, STOP_PAYLOAD)
    assert len(records(tmp_path)) == 1
def test_inactive_run_writes_nothing(tmp_path):
    for hook, payload in ((LAUNCH, LAUNCH_PAYLOAD), (STOP, STOP_PAYLOAD)):
        r = run_capthook(hook, tmp_path, payload)
        assert r.returncode == 0
    assert not (tmp_path / ".superlite").exists()
def test_other_tool_ignored(proj):
    run_capthook(LAUNCH, proj, {**LAUNCH_PAYLOAD, "tool_name": "Bash"})
    assert records(proj) == []
def test_malformed_input_fails_open(proj):
    for hook in (LAUNCH, STOP):
        for raw in ("", "not json", "[]", "{", '{"tool_name":"Agent"', '{"agent_id": 5}'):
            r = run_capthook(hook, proj, raw=raw)
            assert r.returncode == 0, raw
            assert r.stdout == "" and r.stderr == ""
    for rec in records(proj):  # whatever was written must still be valid JSON
        assert rec["ev"] in ("launch", "stop")
def test_escaping_round_trips(proj):
    nasty = 'say "hi" \\ back\\slash\nnew\tline {x}'
    p = json.loads(json.dumps(LAUNCH_PAYLOAD))
    p["tool_response"]["description"] = nasty
    p["tool_input"]["description"] = nasty
    run_capthook(LAUNCH, proj, p)
    s = {**STOP_PAYLOAD, "last_assistant_message": nasty + "é" * 10, "agent_type": 'a"b'}
    run_capthook(STOP, proj, s)
    launch, stop = records(proj)
    assert launch["desc"] == 'say "hi" \\ back\\slash new line {x}'
    assert stop["last"].startswith('say "hi" \\ back\\slash new line {x}')
    assert stop["type"] == 'a"b'
def test_truncation(proj):
    p = json.loads(json.dumps(LAUNCH_PAYLOAD))
    p["tool_input"]["description"] = "d" * 300
    run_capthook(LAUNCH, proj, p)
    run_capthook(STOP, proj, {**STOP_PAYLOAD, "last_assistant_message": 'q"' * 200})
    launch, stop = records(proj)
    assert len(launch["desc"]) == 120
    assert len(stop["last"]) == 160
def test_hooks_json_registers_both():
    data = legacy_hooks()["hooks"]
    post = data["PostToolUse"][0]
    assert post["matcher"] == "Agent"
    assert post["hooks"][0]["command"] == 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/capture-agent-launch"'
    assert data["SubagentStop"][0]["hooks"][0]["command"] == 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/capture-agent-stop"'
def test_lf_endings():
    for h in (LAUNCH, STOP):
        assert b"\r" not in Path(h[0]).read_bytes()
def test_fast(proj):
    def best(argv, raw=""):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
        times = []
        for _ in range(3):
            t = time.perf_counter()
            subprocess.run(argv, input=raw, capture_output=True, text=True, env=env)
            times.append(time.perf_counter() - t)
        return min(times)
    base = best([BASH, "-c", "exit 0"])
    for hook, payload in ((LAUNCH, LAUNCH_PAYLOAD), (STOP, STOP_PAYLOAD)):
        t = best([BASH, *hook], json.dumps(payload))
        assert t < max(0.6, base + 0.35), (hook[-1], t, base)


# --- compact_nudge_marker_1530
pytestmark = pytest.mark.skipif(os.name == "nt", reason="the tests put sh shims on PATH")
HOOK = hook_argv("compact-nudge")
BASH_compnudg1530 = shutil.which("bash")
_DROPPED = ("SUPERLITE_STATE_DIR", "CLAUDE_PLUGIN_ROOT", "SUPERLITE_NO_AUTOCOMPACT", "SUPERLITE_FLEET_WORKER",
            "SUPERLITE_FLEET_ROLE", "SUPERLITE_PYTHON", "SUPERLITE_HARNESS", "CLAUDE_CODE_ENTRYPOINT")
def _state(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / ("orchestrator" + ".json")).write_text("{}", encoding="utf-8")
    return sl
def _run(tmp_path, sid):
    """Run the hook with a python stand-in that leaves <fake>.ran and exits 1 (not due)."""
    py = tmp_path / "fake-python"
    py.write_text('#!/bin/sh\n: > "$0.ran"\nexit 1\n', encoding="utf-8")
    py.chmod(py.stat().st_mode | stat.S_IXUSR)
    env = {k: v for k, v in os.environ.items() if k not in _DROPPED}
    env.update({"CLAUDE_PROJECT_DIR": str(tmp_path), "SUPERLITE_HOME": str(tmp_path / "home"),
                "SUPERLITE_PYTHON": str(py)})
    inp = json.dumps({"session_id": sid, "cwd": str(tmp_path), "hook_event_name": "UserPromptSubmit", "prompt": "go on"})
    r = subprocess.run([BASH_compnudg1530, *HOOK], input=inp, capture_output=True, text=True, env=env, cwd=str(tmp_path))
    return r, (tmp_path / "fake-python.ran").exists()
def test_told_session_skips_python(tmp_path):
    (_state(tmp_path) / "compact-hint.s1").write_text("", encoding="utf-8")
    r, ran = _run(tmp_path, "s1")
    assert r.returncode == 0 and r.stdout == "" and not ran
def test_marker_folder_counts_as_told(tmp_path):   # compact_due checks Path.exists()
    (_state(tmp_path) / "compact-hint.s1").mkdir()
    r, ran = _run(tmp_path, "s1")
    assert r.returncode == 0 and r.stdout == "" and not ran
def test_other_sessions_marker_still_runs_python(tmp_path):
    (_state(tmp_path) / "compact-hint.s2").write_text("", encoding="utf-8")
    r, ran = _run(tmp_path, "s1")
    assert r.returncode == 0 and r.stdout == "" and ran
def test_sid_outside_the_set_leaves_the_check_to_python(tmp_path):
    (_state(tmp_path) / "compact-hint.ab").write_text("", encoding="utf-8")   # compact_due._marker_name("a.b")
    r, ran = _run(tmp_path, "a.b")
    assert r.returncode == 0 and r.stdout == "" and ran
def test_no_marker_runs_python(tmp_path):
    _state(tmp_path)
    r, ran = _run(tmp_path, "s1")
    assert r.returncode == 0 and ran


# --- hook_hosts_1046
SCRIPTS_hookhost1046 = ROOT / "skills" / "subagent-driven-development" / "scripts"
BASH_hookhost1046 = shutil.which("bash")
needs_bash = pytest.mark.skipif(not BASH_hookhost1046, reason="bash not available")
GONE_VARS = ("CURSOR_PLUGIN_ROOT", "COPILOT_CLI", "MUSE_PLUGIN_ROOT")
HOST_ENV = GONE_VARS + ("CLAUDE_PLUGIN_ROOT", "CLAUDE_ENV_FILE", "CLAUDE_PID", "CURSOR_AGENT", "CURSOR_TRACE_ID")
MODE_FILE = "orchestrator" + ".json"
def _env(tmp_path, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k not in HOST_ENV}
    env.update({"CLAUDE_PROJECT_DIR": str(tmp_path), "SUPERLITE_HOME": str(tmp_path / "home"), "HOME": str(tmp_path)})
    env.update(extra)
    return env
def _hook(tmp_path, name, inp, **extra):
    r = subprocess.run([BASH_hookhost1046, *hook_argv(name)], input=json.dumps(inp), capture_output=True, text=True,
                       encoding="utf-8", env=_env(tmp_path, **extra), cwd=str(tmp_path))
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)
def _session_start(tmp_path, **extra):
    inp = {"hook_event_name": "SessionStart", "source": "startup", "session_id": "s1046", "cwd": str(tmp_path)}
    return _hook(tmp_path, "session-start", inp, **extra)
def _nudge(tmp_path, **extra):
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    (sl / MODE_FILE).write_text("{}", encoding="utf-8")
    usage = {"input_tokens": 2, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": 650000 - 1002,
             "output_tokens": 70000}
    t = tmp_path / "transcript.jsonl"
    t.write_text(json.dumps({"type": "assistant", "isSidechain": False,
                             "message": {"role": "assistant", "usage": usage}}) + "\n", encoding="utf-8")
    inp = {"hook_event_name": "UserPromptSubmit", "prompt": "go on", "session_id": "s1046", "transcript_path": str(t)}
    return _hook(tmp_path, "compact-nudge", inp, **extra)
@needs_bash
@pytest.mark.parametrize("var", GONE_VARS)
def test_session_start_under_claude_code_ignores_removed_host_vars(tmp_path, var):
    out = _session_start(tmp_path, CLAUDE_PLUGIN_ROOT=str(ROOT), **{var: "1"})
    assert list(out) == ["hookSpecificOutput"]
    assert out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert "superlite:using-superlite" in out["hookSpecificOutput"]["additionalContext"]
@needs_bash
def test_session_start_without_claude_plugin_root_keeps_top_level_fallback(tmp_path):
    out = _session_start(tmp_path, CURSOR_PLUGIN_ROOT=str(ROOT))
    assert list(out) == ["additionalContext"]
    assert "superlite:using-superlite" in out["additionalContext"]
@needs_bash
@pytest.mark.parametrize("var", GONE_VARS)
def test_compact_nudge_under_claude_code_ignores_removed_host_vars(tmp_path, var):
    out = _nudge(tmp_path, CLAUDE_PLUGIN_ROOT=str(ROOT), **{var: "1"})
    assert list(out) == ["hookSpecificOutput"]
    assert out["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert "650k" in out["hookSpecificOutput"]["additionalContext"]
@needs_bash
def test_compact_nudge_without_claude_plugin_root_keeps_top_level_fallback(tmp_path):
    out = _nudge(tmp_path, CURSOR_PLUGIN_ROOT=str(ROOT))
    assert list(out) == ["additionalContext"]
    assert "650k" in out["additionalContext"]
def test_hooks_name_no_removed_host():
    assert not (HOOKS / "hooks-cursor.json").exists()
    for path in (HOOKS / "session-start", HOOKS / "dispatch", HOOKS / "telemetry.sh",
                 ROOT / "src" / "superlite" / "hooks" / "prompt.py", ROOT / "src" / "superlite" / "hooks" / "stop.py"):
        name, text = path.name, path.read_text(encoding="utf-8")
        for word in GONE_VARS + ("CODEX_", "GEMINI_CLI", "Cursor", "Copilot", "Muse", "Factory Droid", "Qwen"):
            assert word not in text, (name, word)
    assert "hooks-cursor.json" not in (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
def test_feedback_detects_only_claude_code(monkeypatch):
    assert feedback.HARNESS_ENV == [("CLAUDECODE", "claude-code")]
    for var in ("SUPERLITE_HARNESS", "CLAUDECODE", "CODEX_THREAD_ID", "CODEX_SANDBOX", "GEMINI_CLI"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID", "t1")
    monkeypatch.setenv("GEMINI_CLI", "1")
    assert feedback.harness() == "unknown"
    monkeypatch.setenv("CLAUDECODE", "1")
    assert feedback.harness() == "claude-code"
def test_feedback_session_ignores_codex_thread(monkeypatch, tmp_path):
    for var in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID", "t1")
    monkeypatch.chdir(tmp_path)
    assert feedback.new_entry("bug", "x y z", ver="1.0.0")["session"] == ""


# --- hooks_contract
needs_bash_hookcont = pytest.mark.skipif(not BASH, reason="bash not available")
CLAUDE_EVENTS = {"SessionStart", "SessionEnd", "UserPromptSubmit", "PreToolUse", "PostToolUse",
                 "PostToolUseFailure", "PermissionRequest", "Notification", "Stop", "StopFailure", "SubagentStart",
                 "SubagentStop", "PreCompact"}
TOOLS = {"Bash", "PowerShell", "Monitor", "Edit", "Write", "NotebookEdit", "MultiEdit", "Agent", "Task",
         "Skill", "Read", "Grep", "Glob", "WebFetch", "WebSearch", "TodoWrite", "AskUserQuestion",
         "ExitPlanMode"}
MATCHER_WORDS = {"SessionStart": {"startup", "resume", "clear", "compact"}, "PreCompact": {"manual", "auto"},
                 **{e: TOOLS | {"mcp__t3-code__delegate_task", "mcp__t3-code__t3_thread_launch", "mcp__t3-code__create_threads"}
                    for e in ("PreToolUse", "PostToolUse", "PostToolUseFailure", "PermissionRequest")}}
COMMAND = {"claude": re.compile(r'bash "\$\{CLAUDE_PLUGIN_ROOT\}/hooks/([\w-]+)"(?: ([A-Za-z]+))?')}
PLUGIN_ROOT_VAR = {"claude": "CLAUDE_PLUGIN_ROOT"}
class Hook(NamedTuple):
    host: str
    event: str
    matcher: str | None
    entry: dict
    @property
    def script(self) -> str | None:
        m = COMMAND[self.host].fullmatch(str(self.entry.get("command")))
        return m.group(1) if m else None
    @property
    def name(self) -> str | None:
        """The script, or `dispatch <Event>` for an entry that passes the event."""
        m = COMMAND[self.host].fullmatch(str(self.entry.get("command")))
        return " ".join(g for g in m.groups() if g) if m else None
def registered(manifest: Path | dict) -> list[Hook]:
    data = manifest if isinstance(manifest, dict) else json.loads(manifest.read_text(encoding="utf-8"))
    found = []
    for event, groups in data["hooks"].items():  # Claude: {event: [{matcher?, hooks: [{...}]}]}
        for g in groups:
            found += [Hook("claude", event, g.get("matcher"), h) for h in g["hooks"]]
    return found
def entry_problems(hook: Hook, hooks_dir: Path = HOOKS) -> list[str]:
    out = []
    if hook.event not in CLAUDE_EVENTS:
        return [f"unknown {hook.host} event {hook.event}"]
    cmd = hook.entry.get("command")
    if hook.script is None:
        out.append(f"command {cmd!r} does not run a hooks/ script")
    elif not (hooks_dir / hook.script).is_file():
        out.append(f"hooks/{hook.script} missing")
    if hook.matcher is not None:
        words = MATCHER_WORDS.get(hook.event) if hook.host == "claude" else None
        if words is None:
            out.append(f"{hook.event} takes no matcher")
        else:
            bad = [a for a in hook.matcher.split("|") if a not in words]
            if bad:
                out.append(f"{hook.event} matcher {hook.matcher!r}: {', '.join(bad)} not allowed")
    if hook.host == "claude":
        e = hook.entry
        if e.get("type") != "command":
            out.append(f"type {e.get('type')!r} is not command")
        if "shell" in e and e["shell"] != "bash":
            out.append(f"shell {e['shell']!r} is not bash")
        if "async" in e and not isinstance(e["async"], bool):
            out.append(f"async {e['async']!r} is not a boolean")
    return out
def has_cr(path: Path) -> bool:
    return b"\r" in path.read_bytes()
STATES = {
    "gate": {"orchestrator.json": {"mode": "human", "approved": False}},
    "run": {"orchestrator.json": {"mode": "ai", "approved": True}, "stable.json": {}},
}
def project(tmp_path: Path, state: str) -> Path:
    (tmp_path / "home").mkdir(exist_ok=True)
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True, exist_ok=True)
    for name, data in STATES[state].items():
        (proj / ".superlite" / name).write_text(json.dumps(data), encoding="utf-8")
    return proj
def argv_for(name: str) -> list[str]:
    """`dispatch <Event>` runs the whole event; a check name runs that check alone (hook_cmd.hook_argv)."""
    return [str(HOOKS / "dispatch"), name.split()[1]] if name.startswith("dispatch ") else hook_argv(name)
def checks_of(name: str) -> list[str]:
    """The checks a case runs: the event's for `dispatch <Event>`, else the one named."""
    return [c for c, _m in DISPATCH_EVENTS[name.split()[1]]] if name.startswith("dispatch ") else [name]
def run_hook_hookcont(script: Path | list[str], raw: str, project: Path, host: str = "claude") -> subprocess.CompletedProcess:
    drop = ("SUPERLITE_FLEET_", "CLAUDE_", "SUPERLITE_STATE_DIR", "SUPERLITE_FINAL_REVIEW")
    env = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
    env.update({"HOME": str(project.parent / "home"), "CLAUDE_PROJECT_DIR": str(project),
                PLUGIN_ROOT_VAR[host]: str(ROOT if isinstance(script, list) else script.parent.parent)})
    return subprocess.run([BASH, *(script if isinstance(script, list) else [str(script)])], input=raw, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", cwd=project, env=env, timeout=60)
def _decision(node):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("decision", "permissionDecision", "behavior") and v in ("block", "deny"):
                return v
            if k == "continue" and v is False:
                return "continue: false"
            found = _decision(v)
            if found:
                return found
    elif isinstance(node, list):
        for v in node:
            found = _decision(v)
            if found:
                return found
    return None
def _stdout_decision(r):
    try:
        return _decision(json.loads(r.stdout))
    except ValueError:
        return None
def blocks(r) -> bool:
    return r.returncode == 2 or _stdout_decision(r) is not None
def run_problems(r, talks: bool) -> list[str]:
    out = []
    if r.returncode != 0:
        out.append(f"exit {r.returncode}")
    if (d := _stdout_decision(r)) is not None:
        out.append(f"stdout decision {d}")
    if r.stdout and not talks:
        out.append(f"stdout {r.stdout[:200]!r}")
    if r.stderr:
        out.append(f"stderr {r.stderr[:200]!r}")
    return out
def test_contract_catches_a_crlf_hook_and_a_crash_on_empty_stdin(tmp_path):
    hooks = tmp_path / "plugin" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "good").write_bytes(b"#!/usr/bin/env bash\nIFS= read -r -d '' input\nexit 0\n")
    (hooks / "crlf").write_bytes(b"#!/usr/bin/env bash\r\nexit 0\r\n")
    (hooks / "crash").write_bytes(b"#!/usr/bin/env bash\nset -e\nIFS= read -r -d '' input\nexit 0\n")
    cmd = 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/%s"'
    data = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "shell": "bash", "command": cmd % n}
                                                                    for n in ("good", "crlf", "crash")]}]}}
    (hooks / "hooks.json").write_text(json.dumps(data), encoding="utf-8")
    found = registered(hooks / "hooks.json")
    assert [h.script for h in found] == ["good", "crlf", "crash"]
    assert [entry_problems(h, hooks) for h in found] == [[], [], []]
    assert [h.script for h in found if has_cr(hooks / h.script)] == ["crlf"]
    if BASH:
        proj = project(tmp_path, "gate")
        assert run_problems(run_hook_hookcont(hooks / "good", "", proj), talks=False) == []
        assert run_problems(run_hook_hookcont(hooks / "crash", "", proj), talks=False) == ["exit 1"]
def test_contract_rejects_a_bad_event_matcher_or_command(tmp_path):
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    (hooks / "ok").write_text("exit 0\n", encoding="utf-8")
    ok = {"type": "command", "command": 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/ok"'}
    data = {"hooks": {
        "PreToolUs": [{"matcher": "Bash", "hooks": [ok]}],
        "PreToolUse": [{"matcher": "Bash|Bsh", "hooks": [ok]},
                       {"matcher": "Bash", "hooks": [{"type": "command", "command": "python3 x.py"}]},
                       {"matcher": "Bash", "hooks": [{"type": "command", "command": 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/gone"'}]}],
        "Stop": [{"matcher": "x", "hooks": [ok]}],
    }}
    (hooks / "hooks.json").write_text(json.dumps(data), encoding="utf-8")
    got = [entry_problems(h, hooks) for h in registered(hooks / "hooks.json")]
    assert [len(p) for p in got] == [1, 1, 1, 1, 1], got
    for problems, needle in zip(got, ("unknown claude event PreToolUs", "Bsh", "does not run a hooks/ script",
                                      "hooks/gone missing", "Stop takes no matcher")):
        assert needle in problems[0], (needle, problems)
CLAUDE = registered(HOOKS / "hooks.json")
HOOK_FILES = sorted(p for p in HOOKS.iterdir() if p.is_file() and p.suffix != ".json")
def test_manifests_register_hooks():
    assert CLAUDE
    assert ("claude", "session-start") in {(h.host, h.script) for h in CLAUDE}
@pytest.mark.parametrize("hook", CLAUDE, ids=lambda h: f"{h.host}-{h.event}-{h.script}")
def test_manifest_entry_is_valid(hook):
    assert entry_problems(hook) == []
@pytest.mark.parametrize("path", HOOK_FILES, ids=lambda p: p.name)
def test_hook_files_have_lf_endings(path):
    assert not has_cr(path), f"{path.name} has CR bytes"
@needs_bash_hookcont
@pytest.mark.parametrize("path", [p for p in HOOK_FILES if p.suffix != ".py"], ids=lambda p: p.name)
def test_hook_files_parse_under_bash(path):
    r = subprocess.run([BASH, "-n", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
def _tool(name, tool_input=None, **extra):
    return json.dumps({"tool_name": name, **({} if tool_input is None else {"tool_input": tool_input}), **extra})
MALFORMED = {
    "empty": "",
    "not-json": "not json",
    "brace-not-json": "{not json",
    "garbage": "garbage {{{",
    "empty-object": "{}",
    "empty-array": "[]",
    "open-brace": "{",
    "truncated": '{"tool_name": "Bash", "tool_input": {"command": "pk',
    "truncated-agent": '{"tool_name":"Agent"',
    "no-tool-name": json.dumps({"tool_input": {"command": "ls"}}),
    "no-tool-input-bash": _tool("Bash"),
    "no-tool-input-agent": _tool("Agent"),
    "edit-empty-input": _tool("Edit", {}),
    "bash-command-int": _tool("Bash", {"command": 5}),
    "agent-id-int": '{"agent_id": 5}',
    "prompt-int": '{"prompt": 5}',
    "prompt-cwd-only": '{"cwd": "x"}',
    "null-fields": json.dumps({"tool_name": None, "tool_input": None, "cwd": None}),
    "unknown-tool": _tool("Frobnicate", {"x": 1}),
    "binary": "\x01\x02\x7f" * 50,
    "big-write": _tool("Write", {"file_path": "docs/a.md", "content": "x" * 1_000_000}),
    "big-prompt": json.dumps({"prompt": "x" * 1_000_000}),
    "session-id-traversal": json.dumps({"session_id": "../../etc", "prompt": "hi"}),
    "stop-fields-wrong-type": json.dumps({"stop_hook_active": "yes", "transcript_path": 5, "agent_type": 5}),
    "permission-no-input": json.dumps({"hook_event_name": "PermissionRequest", "tool_name": "Bash"}),
}
# (script, state, input): must block, with the reason. Asserted, never skipped.
FAIL_CLOSED = {
    ("block-coordinator-edits", "gate", "truncated-agent"):
        "an Agent call with no subagent_type is general-purpose, which the human gate denies by design",
    ("block-coordinator-edits", "gate", "no-tool-input-agent"):
        "an Agent call with no subagent_type is general-purpose, which the human gate denies by design",
    ("block-coordinator-edits", "gate", "big-write"):
        "a well-formed Write outside the review plan while the human gate is unapproved; the human gate "
        "denies it by design (the run state still checks that the 1 MB input fails open)",
}
# script: why it prints on stdout in every run.
TALKS = {
    "session-start": "injects the intro JSON",
    "pre-compact": "prints the plain-text compaction instructions in any run",
}
SESSION_START_INPUTS = ("empty", "garbage", "binary")
LEGACY = registered(legacy_hooks())  # one entry per check
SCRIPTS_hookcont = sorted({(h.host, h.name) for h in CLAUDE + LEGACY if h.name and h.name != "dispatch"})
CASES = [pytest.param(host, script, state, name, id=f"{host}-{script}-{state}-{name}")
         for host, script in SCRIPTS_hookcont for state in STATES for name in MALFORMED
         if script != "session-start" or name in SESSION_START_INPUTS]
@needs_bash_hookcont
@pytest.mark.parametrize("host,script,state,name", CASES)
def test_fails_open(host, script, state, name, tmp_path):
    proj = project(tmp_path, state)
    r = run_hook_hookcont(argv_for(script), MALFORMED[name], proj, host)
    closed = [(c, state, name) for c in checks_of(script) if (c, state, name) in FAIL_CLOSED]
    if closed:
        assert blocks(r), (script, state, name, FAIL_CLOSED[closed[0]], r.returncode, r.stdout[:200])
    else:
        assert run_problems(r, any(c in TALKS for c in checks_of(script))) == [], (script, state, name, r.stdout[:300], r.stderr[:300])
    for log in (proj / ".superlite").glob("*.jsonl"):
        for line in log.read_text(encoding="utf-8").splitlines():
            json.loads(line)
def test_fail_closed_cases_are_real():
    scripts = {s for _h, s in SCRIPTS_hookcont}
    for script, state, name in FAIL_CLOSED:
        assert script in scripts and state in STATES and name in MALFORMED, (script, state, name)
    assert set(TALKS) <= scripts
# --- telemetry (#933): a hook's telemetry write never changes its exit code, stdout or stderr ---
VALID = {
    "bash": _tool("Bash", {"command": "ls"}, session_id="s1", cwd="/tmp"),
    "edit": _tool("Edit", {"file_path": "docs/a.md"}, session_id="s1", cwd="/tmp"),
    "skill": _tool("Skill", {"skill": "x"}, session_id="s1"),
    "agent": json.dumps({"tool_name": "Agent", "tool_input": {"subagent_type": "worker", "description": "d"},
                         "session_id": "s1", "cwd": "/tmp"}),
    "stop": json.dumps({"session_id": "s1", "agent_id": "a1", "agent_type": "worker", "cwd": "/tmp"}),
    "prompt": json.dumps({"session_id": "s1", "prompt": "hi", "cwd": "/tmp"}),
    "permission": json.dumps({"hook_event_name": "PermissionRequest", "tool_name": "Bash", "session_id": "s1",
                              "tool_input": {"command": "ls"}}),
    "session": json.dumps({"session_id": "s1", "source": "startup", "reason": "other", "cwd": "/tmp"}),
}
RO_INPUTS = {**MALFORMED, **{f"valid-{k}": v for k, v in VALID.items()}}
HOOK_SCRIPTS = sorted(name for _host, name in SCRIPTS_hookcont)
def run_with_home(script: str, raw: str, proj: Path, sl_home: Path) -> subprocess.CompletedProcess:
    drop = ("SUPERLITE_FLEET_", "CLAUDE_", "SUPERLITE_STATE_DIR", "SUPERLITE_FINAL_REVIEW")
    env = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
    env.update({"HOME": str(proj.parent / "home"), "CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_HOME": str(sl_home),
                "CLAUDE_PLUGIN_ROOT": str(ROOT)})
    return subprocess.run([BASH, *argv_for(script)], input=raw, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", cwd=proj, env=env, timeout=60)
@needs_bash_hookcont
@pytest.mark.parametrize("script", HOOK_SCRIPTS)
def test_hooks_fail_open_read_only_home(script, tmp_path):
    proj = project(tmp_path, "run")
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, so no folder can be made under it", encoding="utf-8")
    writable, read_only = tmp_path / "wh", blocker / "home"  # read-only also for a root user
    for name, raw in RO_INPUTS.items():
        if script == "session-start" and name not in (*SESSION_START_INPUTS, "valid-session"):
            continue
        a = run_with_home(script, raw, proj, writable)
        b = run_with_home(script, raw, proj, read_only)
        if "feedback-reminder" in checks_of(script):  # a reminder needs its once-per-session marker: unwritable, it stays silent
            assert (b.returncode, b.stdout, b.stderr) == (0, "", ""), (script, name)
            continue
        assert (b.returncode, b.stdout, b.stderr) == (a.returncode, a.stdout, a.stderr), (script, name)
    assert not read_only.exists()
@needs_bash_hookcont
def test_hook_events_valid(tmp_path):
    sl_home = tmp_path / "events_home"
    for state in STATES:
        (tmp_path / state).mkdir()
        proj = project(tmp_path / state, state)
        for script in HOOK_SCRIPTS:
            for name, raw in RO_INPUTS.items():
                if script == "session-start" and name not in (*SESSION_START_INPUTS, "valid-session"):
                    continue
                run_with_home(script, raw, proj, sl_home)
    events = telemetry.read_events(sl_home / "events.jsonl")
    assert {e.get("kind") for e in events} >= {"gate", "session_start"}, "the hooks wrote no lines"
    bad = [(e.get("kind"), p) for e in events if (p := telemetry.validate(e))]
    assert bad == []
    raw_lines = (sl_home / "events.jsonl").read_text(encoding="utf-8").splitlines() if events else []
    assert len(raw_lines) == len(events)
    assert all(len(line.encode("utf-8")) <= 4096 for line in raw_lines)


# --- hooks_doc
HOOKS_hookdoc = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
def section(text, heading):
    m = re.search(rf"^{re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1) if m else ""
def test_run_detection_section():
    assert "## Detecting an active run" in HOOKS_hookdoc
    body = section(HOOKS_hookdoc, "## Detecting an active run")
    for needle in ("~/.superlite/sessions/<session_id>", "pool.json", "prime.md", "stable.json"):
        assert needle in body, needle
def test_guard_line_names_new_rules():
    line = next(x for x in HOOKS_hookdoc.splitlines() if x.startswith("- `block-coordinator-edits`"))
    for needle in ("outside the project", "quoted", "`cd`"):
        assert needle in line, needle
def test_run_detection_matches_state_order():
    body = section(HOOKS_hookdoc, "## Detecting an active run")
    for needle in ("SUPERLITE_STATE_DIR", "`session` file", "Legacy", "CLAUDE_PROJECT_DIR"):
        assert needle in body, needle
def test_guard_line_names_cd_voiding():
    line = next(x for x in HOOKS_hookdoc.splitlines() if x.startswith("- `block-coordinator-edits`"))
    for needle in ("`pushd`", "`chdir`", "turns the outside base off"):
        assert needle in line, needle
def test_guard_line_names_the_124_rules():
    line = next(x for x in HOOKS_hookdoc.splitlines() if x.startswith("- `block-coordinator-edits`"))
    for needle in ("with or without a writer call", "allowed only by its prefix", "`c''d`", "`CDPATH` set or named",
                   "`rm>/dev/null`", "`GIT_WORK_TREE`", "every `-C` that member names follow", "it may enter",
                   "reads stdin as its program"):
        assert needle in line, needle
    assert "File APIs without a writer call" not in line
def test_new_hooks_documented():
    for name in ("mark-inline-flow", "inline-worktree-guard"):
        assert any(x.startswith(f"- `{name}`") for x in HOOKS_hookdoc.splitlines()), name
    line = next(x for x in HOOKS_hookdoc.splitlines() if x.startswith("- `block-coordinator-edits`"))
    assert "`src/superlite/guard/judge.py`" in line
def test_tools_row_names_inplace():
    tools = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    row = next(x for x in tools.splitlines() if x.startswith("| `worktree` |"))
    assert "inplace --reason" in row


# --- inline_compact_e2e_1573
SCRIPTS_inlicomp1573 = ROOT / "skills" / "subagent-driven-development" / "scripts"
def _git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True, env=env).stdout
def test_ensure_then_compact_through_private_session_folder(tmp_path, monkeypatch):
    home = tmp_path / "slhome"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    sid = "S"
    repo = tmp_path.resolve() / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@t")
    (repo / "a.txt").write_text("one\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "init")
    priv = state.private_dir(sid)
    priv.mkdir(parents=True)
    assert state.bind(priv, sid) == sid
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SUPERLITE_", "CLAUDE_"))}
    env.update(SUPERLITE_HOME=str(home), SUPERLITE_SESSION_ID=sid, CLAUDE_PROJECT_DIR=str(repo),
               CLAUDE_PLUGIN_ROOT=str(ROOT))
    r = subprocess.run([sys.executable, str(ENTRY), "worktree", "ensure", "foo"], capture_output=True, text=True,
                       encoding="utf-8", cwd=repo, env=env)
    assert r.returncode == 0, r.stderr
    wt = r.stdout.splitlines()[-1]
    assert (priv / "worktree.json").is_file()
    def hook(source):
        h = subprocess.run([shutil.which("bash"), str(ROOT / "hooks" / "session-start")],
                           input=json.dumps({"session_id": sid, "source": source, "cwd": str(repo)}), capture_output=True,
                           text=True, encoding="utf-8", cwd=repo, env=env)
        assert h.returncode == 0, h.stderr
        return json.loads(h.stdout)["hookSpecificOutput"]["additionalContext"]
    ctx = hook("compact")
    assert "Inline build:" in ctx
    assert wt in ctx
    assert "final review: owed" in ctx
    hook("clear")
    assert not (priv / "worktree.json").exists()


# --- lead_hooks
# tests/scripts/test_lead_hooks.py
def env(sd, **kw):
    return {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_AGENT": "lead", "SUPERLITE_FLEET_ROLE": "lead", "SUPERLITE_STATE_DIR": str(sd), **kw}
def start(sd, **kw):
    r = run_hook("session-start", json.dumps({"session_id": "s1", "source": "startup", "cwd": str(sd.parent)}), env(sd, **kw), sd.parent)
    return r.stdout, json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
def test_session_start_gives_a_lead_its_note_and_the_full_context(tmp_path):
    sd = tmp_path / "wt" / ".superlite"; sd.mkdir(parents=True)
    t = start(sd)[1]
    assert "You are superlite batch lead W2." in t and "using-superlite" in t and "fleet worker W2" not in t
    assert "Never end your turn while your fleet workers run" in t and "NEEDS_DECISION" in t
    assert "fleet worker W2" in start(sd, SUPERLITE_FLEET_ROLE="implementer")[1]
    raw, t = start(sd, SUPERLITE_FLEET_WORKER='W2" x')
    assert "batch lead W?." in t and 'W2" x' not in raw
def test_lead_test_runs_are_rewritten_like_the_coordinators(tmp_path):
    sd = tmp_path / "wt" / ".superlite"; sd.mkdir(parents=True); (sd / "pool.json").write_text("{}")
    call = json.dumps({"session_id": "s1", "tool_name": "Bash", "tool_input": {"command": "pytest"}, "cwd": str(sd.parent)})
    out = json.loads(run_hook("rewrite-test-runs", call, env(sd), sd.parent).stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "allow" and "run_tests --full" in out["updatedInput"]["command"]
    r = run_hook("rewrite-test-runs", call, env(sd, SUPERLITE_FLEET_ROLE="fixer"), sd.parent)
    assert r.returncode == 2 and "must not run the full test suite" in r.stderr


# --- pre_compact
SCRIPTS_precomp = ROOT / "skills" / "subagent-driven-development" / "scripts"
HOOK_precomp = hook_argv("pre-compact")
_DROPPED_precomp = ("SUPERLITE_STATE_DIR", "CLAUDE_PLUGIN_ROOT", "SUPERLITE_NO_AUTOCOMPACT", "SUPERLITE_FLEET_WORKER",
            "SUPERLITE_FLEET_ROLE", "SUPERLITE_PYTHON")
def _run_dir(tmp_path, marker="orchestrator.json"):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    if marker:
        (sl / marker).write_text("{}", encoding="utf-8")
    return sl
def _run_precomp(tmp_path, trigger="auto", **extra):
    env = {k: v for k, v in os.environ.items() if k not in _DROPPED_precomp}
    env.update({"CLAUDE_PROJECT_DIR": str(tmp_path), "SUPERLITE_HOME": str(tmp_path / "home")})
    env.update(extra)
    inp = json.dumps({"session_id": "s1", "hook_event_name": "PreCompact", "trigger": trigger,
                      "custom_instructions": None})
    return subprocess.run([BASH, *HOOK_precomp], input=inp, capture_output=True, text=True, encoding="utf-8",
                          env=env, cwd=str(tmp_path))
def test_prints_instructions_for_a_run(tmp_path):
    _run_dir(tmp_path)
    r = _run_precomp(tmp_path)
    assert r.returncode == 0, r.stderr
    assert "standing instruction" in r.stdout
    assert "next step" in r.stdout
def test_output_is_plain_text_under_the_cap(tmp_path):
    _run_dir(tmp_path)
    out = _run_precomp(tmp_path).stdout
    assert not out.lstrip().startswith("{")   # PreCompact stdout is read as plain instructions
    assert 200 < len(out) < 2000              # Claude Code cuts PreCompact output at 10,000 characters
def test_manual_compact_gets_the_same_text(tmp_path):
    _run_dir(tmp_path)
    assert _run_precomp(tmp_path, trigger="manual").stdout == _run_precomp(tmp_path, trigger="auto").stdout
@pytest.mark.parametrize("marker", ["orchestrator.json", "backlog.json", "stable.json", "prime.md", "pool.json",
                                    "inline-flow.json"])
def test_each_run_marker_counts(tmp_path, marker):
    _run_dir(tmp_path, marker)
    assert _run_precomp(tmp_path).stdout != ""
def test_silent_without_state_folder(tmp_path):
    r = _run_precomp(tmp_path)
    assert r.returncode == 0 and r.stdout == ""
def test_silent_when_folder_holds_no_run(tmp_path):
    _run_dir(tmp_path, "test-summary.json")
    r = _run_precomp(tmp_path)
    assert r.returncode == 0 and r.stdout == ""
def test_silent_with_opt_out(tmp_path):
    _run_dir(tmp_path)
    r = _run_precomp(tmp_path, SUPERLITE_NO_AUTOCOMPACT="1")
    assert r.returncode == 0 and r.stdout == ""
def test_silent_for_fleet_worker(tmp_path):
    _run_dir(tmp_path)
    r = _run_precomp(tmp_path, SUPERLITE_FLEET_WORKER="W3", SUPERLITE_FLEET_ROLE="implementer")
    assert r.returncode == 0 and r.stdout == ""
def test_batch_lead_gets_instructions(tmp_path):
    _run_dir(tmp_path)
    r = _run_precomp(tmp_path, SUPERLITE_FLEET_WORKER="W3", SUPERLITE_FLEET_ROLE="lead")
    assert "next step" in r.stdout
def test_fails_open_without_python(tmp_path):
    _run_dir(tmp_path)
    r = _run_precomp(tmp_path, SUPERLITE_PYTHON=str(tmp_path / "no-such-python"))
    assert r.returncode == 0 and r.stdout == ""
def test_hooks_json_registers_pre_compact_for_auto_and_manual():
    data = legacy_hooks()["hooks"]
    groups = data["PreCompact"]
    assert [h["command"] for g in groups for h in g["hooks"]] == ['bash "${CLAUDE_PLUGIN_ROOT}/hooks/pre-compact"']
    assert all("matcher" not in g for g in groups)   # no matcher: both triggers
def test_instructions_name_what_to_keep_and_drop():
    from superlite.reporting import compact_text
    text = compact_text.instructions()
    for needle in ("standing instruction", "Decisions", "In flight", "next step", "Drop:"):
        assert needle in text
    assert "\r" not in text


# --- record_human_reply_stdin_489
REPLY = hook_argv("record-human-reply")
@pytest.fixture
def proj_recohuma489(tmp_path):
    sd = tmp_path / "proj" / ".superlite"
    sd.mkdir(parents=True)
    (sd / "orchestrator.json").write_text(json.dumps({"mode": "human", "approved": False}))
    return tmp_path / "proj"
def env_for(proj_recohuma489, tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(CLAUDE_PROJECT_DIR=str(proj_recohuma489), SUPERLITE_HOME=str(tmp_path / "home"))
    return env
def jsonl(proj_recohuma489):
    return proj_recohuma489 / ".superlite" / "human-replies.jsonl"
def test_open_silent_stdin_exits(proj_recohuma489, tmp_path):
    p = subprocess.Popen([BASH, *REPLY], stdin=subprocess.PIPE, env=env_for(proj_recohuma489, tmp_path))
    try:
        assert p.wait(timeout=15) == 0
    finally:
        p.kill()
        p.stdin.close()
    assert not jsonl(proj_recohuma489).exists()
def test_endless_stdin_exits(proj_recohuma489, tmp_path):
    p = subprocess.Popen([BASH, *REPLY], stdin=subprocess.PIPE, env=env_for(proj_recohuma489, tmp_path))
    stop = threading.Event()
    def feed():
        try:
            while not stop.is_set():
                p.stdin.write(b"y" * 65536)
                p.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass
    t = threading.Thread(target=feed, daemon=True)
    t.start()
    try:
        assert p.wait(timeout=20) == 0
    finally:
        stop.set()
        p.kill()
        t.join(timeout=5)
@pytest.mark.skipif(os.name == "nt", reason="pty is POSIX only")
def test_tty_stdin_exits_at_once(proj_recohuma489, tmp_path):
    import pty
    master, slave = pty.openpty()
    try:
        p = subprocess.Popen([BASH, *REPLY], stdin=slave, env=env_for(proj_recohuma489, tmp_path))
        try:
            assert p.wait(timeout=3) == 0
        finally:
            p.kill()
    finally:
        os.close(master)
        os.close(slave)
    assert not jsonl(proj_recohuma489).exists()
def test_prompt_still_recorded(proj_recohuma489, tmp_path):
    t0 = time.monotonic()
    r = subprocess.run([BASH, *REPLY], input=json.dumps({"session_id": "s1", "prompt": "approve"}),
                       text=True, env=env_for(proj_recohuma489, tmp_path), timeout=15)
    assert r.returncode == 0 and time.monotonic() - t0 < 3
    last = jsonl(proj_recohuma489).read_text().splitlines()[-1]
    assert '"approves":true' in last and '"text":"approve"' in last
def test_oversize_input_cut(proj_recohuma489, tmp_path):
    big = json.dumps({"prompt": "a" * 2_000_000})
    r = subprocess.run([BASH, *REPLY], input=big, text=True, env=env_for(proj_recohuma489, tmp_path), timeout=20)
    assert r.returncode == 0
# ---- #852: short yes-words approve a short reply; veto words in English and German ----
def approves(proj_recohuma489, tmp_path, prompt, ascii_json=False):
    jsonl(proj_recohuma489).unlink(missing_ok=True)
    raw = json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": prompt}, ensure_ascii=ascii_json)
    r = subprocess.run([BASH, *REPLY], input=raw.encode("utf-8"), capture_output=True,
                       env=env_for(proj_recohuma489, tmp_path), timeout=15)
    assert r.returncode == 0 and r.stdout == b"" and r.stderr == b""
    (line,) = jsonl(proj_recohuma489).read_text(encoding="utf-8").splitlines()
    return json.loads(line)["approves"]
SHORT_WORDS = ["ok", "okay", "sure", "yep", "yeah", "fine", "good", "great", "perfect", "alright", "go",
               "ja", "jo", "jep", "passt", "mach", "machs", "los", "klar", "gut", "genau", "gerne", "gern",
               "perfekt", "super", "prima", "weiter", "einverstanden"]
@pytest.mark.parametrize("word", SHORT_WORDS)
def test_short_yes_word_alone_approves(proj_recohuma489, tmp_path, word):
    assert approves(proj_recohuma489, tmp_path, word) is True
    assert approves(proj_recohuma489, tmp_path, word.capitalize() + "!") is True
@pytest.mark.parametrize("prompt", [
    "ja, passt", "Passt so.", "ok mach", "Mach's", "ok, mach weiter", "Ja bitte", "sure, thanks",
    "sounds good", "klingt gut", "let's go", "Let’s go", "passt für mich", "ok dann mach mal", "  OK  ",
    "Sieht gut aus, leg los", "Genehmigt.", "Plan freigegeben, danke dir für die Arbeit an den Tests",
    "Der Plan sieht gut aus und die Tests decken alles ab",
])
def test_short_and_german_replies_approve(proj_recohuma489, tmp_path, prompt):
    assert approves(proj_recohuma489, tmp_path, prompt) is True
GERMAN_VETO = ["nein", "nicht", "kein", "keine", "aber", "warte", "warten", "moment", "stopp", "ändere", "Ändere",
               "ändern", "Änderung", "aendere", "aendern", "statt", "stattdessen"]
@pytest.mark.parametrize("word", GERMAN_VETO)
def test_german_veto_word_blocks(proj_recohuma489, tmp_path, word):
    assert approves(proj_recohuma489, tmp_path, "Sieht gut aus, " + word + " den Titel") is False
    assert approves(proj_recohuma489, tmp_path, "approve, " + word) is False
def test_veto_control_approves(proj_recohuma489, tmp_path):
    assert approves(proj_recohuma489, tmp_path, "Sieht gut aus, den Titel") is True
    assert approves(proj_recohuma489, tmp_path, "approve, ok") is True
@pytest.mark.parametrize("prompt", [
    "ja, aber nimm einen anderen Namen", "ok warte", "passt, ändere aber den Titel", "Ändere den Titel, dann ok",
    "Nein, mach das", "leg los, aber ohne Tests", "genehmigt, keine Doku", "Sieht gut aus, stattdessen Variante B",
    "ok but rename it", "sure, wait", "looks good, but change the name", "go ahead, no tests", "lgtm, stop",
])
def test_veto_words_block(proj_recohuma489, tmp_path, prompt):
    assert approves(proj_recohuma489, tmp_path, prompt) is False
@pytest.mark.parametrize("prompt", [
    "ok so I think we should rework the parser first and then look at the export",
    "ok, schreib zuerst die Tests für den Parser und den Export",
    "ok rename the file", "ja den Export auch", "ok?", "passt das?", "ja? mach",
    "ok " * 30, "so", "bitte", "thanks", "okey dokey", "gutes Wetter heute",
])
def test_long_or_questioning_reply_does_not_approve(proj_recohuma489, tmp_path, prompt):
    assert approves(proj_recohuma489, tmp_path, prompt) is False
def test_veto_hidden_by_json_escape(proj_recohuma489, tmp_path):
    assert approves(proj_recohuma489, tmp_path, "Sieht gut aus, Ändere den Titel", ascii_json=True) is False
    assert approves(proj_recohuma489, tmp_path, "Sieht gut aus, ändere den Titel", ascii_json=True) is False
    assert approves(proj_recohuma489, tmp_path, "passt für mich", ascii_json=True) is True
    assert approves(proj_recohuma489, tmp_path, "Let’s go", ascii_json=True) is True


# --- remote_snapshot_hook
# tests/scripts/test_remote_snapshot_hook.py
REF = "refs/superlite/remote/p/W2/stop"
def run_hook_remosnap(name, stdin, env_remosnap, cwd):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    e.update(env_remosnap); e["CLAUDE_PLUGIN_ROOT"] = str(ROOT)
    return subprocess.run(["bash", *hook_argv(name)], input=stdin, capture_output=True, text=True, env=e, cwd=cwd)
def git_remosnap(cwd, *a):
    e = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, env=e, capture_output=True, text=True, check=True).stdout.strip()
@pytest.fixture
def proj_remosnap(tmp_path):
    p = tmp_path / "proj"; sd = p / ".superlite"; sd.mkdir(parents=True); (sd / "stable.json").write_text("{}")
    git_remosnap(p, "init", "-q"); (p / "a.py").write_text("base\n"); git_remosnap(p, "add", "a.py"); git_remosnap(p, "commit", "-qm", "b")
    (p / "a.py").write_text("edited\n")
    return p
def env_remosnap(p, ref=REF):
    e = {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_AGENT": "superlite:implementer", "SUPERLITE_STATE_DIR": str(p / ".superlite")}
    if ref:
        e["SUPERLITE_REMOTE_SNAPSHOT"] = ref
    return e
def last(p):
    return (p / ".superlite" / "metrics.jsonl").read_text().splitlines()[-1]
def test_snapshot_in_record(proj_remosnap):
    stdin = json.dumps({"transcript_path": "/t/w2.jsonl", "last_assistant_message": "Status: DONE", "cwd": str(proj_remosnap)})
    r = run_hook_remosnap("capture-worker-stop", stdin, env_remosnap(proj_remosnap), proj_remosnap); assert r.returncode == 0
    line = last(proj_remosnap); rec = json.loads(line)
    assert re.fullmatch(r"[0-9a-f]{40}", rec["snapshot"]) and line.endswith(',"snapshot":"' + rec["snapshot"] + '"}')
    assert git_remosnap(proj_remosnap, "rev-parse", REF) == rec["snapshot"]
def test_record_unchanged_without_ref(proj_remosnap):
    r = run_hook_remosnap("capture-worker-stop", json.dumps({"cwd": str(proj_remosnap)}), env_remosnap(proj_remosnap, None), proj_remosnap); assert r.returncode == 0
    assert "snapshot" not in json.loads(last(proj_remosnap))
    assert last(proj_remosnap).endswith('"last":""}')
def test_hook_never_blocks(proj_remosnap, tmp_path):
    plain = tmp_path / "plain"; plain.mkdir()
    r = run_hook_remosnap("capture-worker-stop", json.dumps({"cwd": str(plain)}), env_remosnap(proj_remosnap), proj_remosnap)
    assert r.returncode == 0 and "snapshot" not in json.loads(last(proj_remosnap))
    r = run_hook_remosnap("capture-worker-stop", "", env_remosnap(proj_remosnap), plain)
    assert r.returncode == 0
def test_snapshot_runs_in_hook_cwd(proj_remosnap, tmp_path):
    other = tmp_path / "other"; other.mkdir()
    run_hook_remosnap("capture-worker-stop", json.dumps({"cwd": str(proj_remosnap)}), env_remosnap(proj_remosnap), other)
    assert re.fullmatch(r"[0-9a-f]{40}", json.loads(last(proj_remosnap)).get("snapshot", ""))
    run_hook_remosnap("capture-worker-stop", "{}", env_remosnap(proj_remosnap, REF + "2"), proj_remosnap)
    assert git_remosnap(proj_remosnap, "rev-parse", REF + "2")


# --- session_end_feedback_1646
pytestmark_sessend1646 = pytest.mark.skipif(os.name == "nt", reason="fake gh and sl are POSIX scripts")
SLEEP = 5
def fake_gh(tmp_path, delay=0.0):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text("#!/usr/bin/env python3\n"
                  "import sys, time\n"
                  "a = sys.argv[1:]\n"
                  "if a[:2] == ['repo', 'view']:\n    print('PRIVATE')\n"
                  "elif a[:2] == ['issue', 'list']:\n    print('[]')\n"
                  f"elif a[:2] == ['issue', 'create']:\n    time.sleep({delay!r}); print('https://github.com/o/max-core/issues/9')\n",
                  encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    return f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
def plugin_copy(tmp_path, sl_body):
    """A plugin folder holding the real hook files and a fake `sl`."""
    plug = tmp_path / "plugin"
    (plug / "hooks").mkdir(parents=True)
    for n in ("dispatch", "superlite-state.sh", "telemetry.sh"):
        shutil.copy(ROOT / "hooks" / n, plug / "hooks" / n)
    (plug / "hooks" / "_entry.py").symlink_to(ROOT / "hooks" / "_entry.py")  # the checks load from this checkout
    sl = plug / "skills" / "subagent-driven-development" / "scripts" / "sl"
    sl.parent.mkdir(parents=True)
    sl.write_text(sl_body, encoding="utf-8")
    sl.chmod(sl.stat().st_mode | stat.S_IEXEC)
    return plug
def run_sessend1646(hook_dir, home, env=None, sid="s1"):
    e = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FEEDBACK_FILING")}
    e.update({"SUPERLITE_HOME": str(home), **(env or {})})
    payload = json.dumps({"session_id": sid, "reason": "other", "cwd": str(home)})
    t = time.monotonic()
    r = subprocess.run([BASH, str(hook_dir / "dispatch"), "SessionEnd"], input=payload, capture_output=True, text=True, env=e, timeout=60)
    return r, time.monotonic() - t
def wait_for(path, secs=30):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if path.exists():
            return True
        time.sleep(0.1)
    return path.exists()
def pending_row(home, eid="aaaaaaaaaaaa"):
    row = {"v": 1, "id": eid, "date": "2026-11-01T10:00:00Z", "host": "h", "kind": "bug", "text": "plan skips neon",
           "version": "1", "harness": "x", "project": "p", "session": "", "plan": "", "file_target": "max-core",
           "file_repo": "o/max-core"}
    (home / "feedback.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    (home / "feedback-pending").write_text("1\n", encoding="utf-8")
    (home / "feedback-targets.json").write_text(
        json.dumps({"targets": {"max-core": {"repo": "o/max-core", "commands": ["council"]}}}), encoding="utf-8")
def marker_fake_sl(tmp_path):
    out = tmp_path / "sl-ran"
    return plugin_copy(tmp_path, f"#!/bin/sh\necho \"$@\" > {out}.tmp && mv {out}.tmp {out}\n"), out
def test_retry_files_pending(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    pending_row(home)
    r, _ = run_sessend1646(ROOT / "hooks", home, {"PATH": fake_gh(tmp_path)})
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
    f = home / "feedback-filing.json"
    end = time.monotonic() + 30
    while time.monotonic() < end and not (f.exists() and json.loads(f.read_text()).get("aaaaaaaaaaaa", {}).get("status") == "filed"):
        time.sleep(0.1)
    assert json.loads(f.read_text())["aaaaaaaaaaaa"]["status"] == "filed"
def test_session_end_fast(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    pending_row(home)
    r, secs = run_sessend1646(ROOT / "hooks", home, {"PATH": fake_gh(tmp_path, delay=SLEEP)})
    assert r.returncode == 0 and secs < 1
    time.sleep(SLEEP + 2)  # let the detached retry finish before the tmp folder goes
def test_no_marker_no_spawn(tmp_path):
    plug, out = marker_fake_sl(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    r, _ = run_sessend1646(plug / "hooks", home)
    assert r.returncode == 0 and not wait_for(out, 1.5)
def test_marker_spawns_fake_sl(tmp_path):
    plug, out = marker_fake_sl(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    (home / "feedback-pending").write_text("1\n")
    r, _ = run_sessend1646(plug / "hooks", home)
    assert r.returncode == 0 and wait_for(out)
    assert out.read_text().split() == ["feedback", "retry", "--quiet"]
def test_worker_no_spawn(tmp_path):
    plug, out = marker_fake_sl(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    (home / "feedback-pending").write_text("1\n")
    r, _ = run_sessend1646(plug / "hooks", home, {"SUPERLITE_FLEET_WORKER": "W2"})
    assert r.returncode == 0 and not wait_for(out, 1.5)
def test_fbremind_removed(tmp_path):
    home = tmp_path / "home"
    sessions = home / "telemetry" / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "s1.fbremind").write_text("")
    (sessions / "s2.fbremind").write_text("")
    r, _ = run_sessend1646(ROOT / "hooks", home)
    assert r.returncode == 0 and not (sessions / "s1.fbremind").exists() and (sessions / "s2.fbremind").exists()


# --- session_handover
ORCH_sesshand = "orchestrator"
A_sesshand, B_sesshand = "aaaa-1111", "bbbb-2222"
@pytest.fixture
def repo_sesshand(tmp_path):
    main = tmp_path / "main"
    (main / ".git").mkdir(parents=True)
    w = main / ".claude" / "worktrees" / "wa"
    (w / "docs" / "superpowers" / "plans").mkdir(parents=True)
    (w / ".git").write_text(f"gitdir: {main}/.git/worktrees/wa\n")
    return main, w
def sl_sesshand(launch, sid, *args):
    env = dict(os.environ, PYTHONIOENCODING="utf-8", CLAUDE_CODE_SESSION_ID=sid, CLAUDE_PROJECT_DIR=str(launch))
    env.pop("SUPERLITE_SESSION_ID", None)
    env.pop("SUPERLITE_STATE_DIR", None)
    return subprocess.run([sys.executable, str(ENTRY), ORCH_sesshand, *map(str, args)], capture_output=True, text=True,
                          cwd=launch, env=env, timeout=60)
def plan(w):
    return w / "docs" / "superpowers" / "plans" / "p.md"
def test_build_session_in_worktree_takes_over_plan_sessions_binding(repo_sesshand):
    main, wa = repo_sesshand
    assert sl_sesshand(main, A_sesshand, "set", "ai", "--plan", plan(wa)).returncode == 0
    assert state.owner(wa / ".superlite") == A_sesshand
    r = sl_sesshand(wa, B_sesshand, "set", "ai")
    assert r.returncode == 0, r.stderr
    assert state.owner(wa / ".superlite") == B_sesshand
    assert state.bound(A_sesshand) is None
    assert state.bound(B_sesshand) == wa / ".superlite"
def test_two_sessions_from_one_launch_dir_still_never_share(repo_sesshand):
    main, wa = repo_sesshand
    assert sl_sesshand(main, A_sesshand, "set", "human").returncode == 0
    r = sl_sesshand(main, B_sesshand, "set", "human")
    assert state.owner(main / ".superlite") == A_sesshand
    assert state.bound(B_sesshand) is None or state.bound(B_sesshand) != main / ".superlite"
    assert r.returncode in (0, 2)
    r = sl_sesshand(main, B_sesshand, "bind")
    assert r.returncode == 2 and "belongs to session" in r.stderr
def test_old_binding_without_launch_dir_needs_force(repo_sesshand, tmp_path):
    main, wa = repo_sesshand
    assert sl_sesshand(main, A_sesshand, "set", "ai", "--plan", plan(wa)).returncode == 0
    b = state._binding(A_sesshand)
    b.write_text(b.read_text().splitlines()[0] + "\n")  # an old two-line (path only) binding
    assert state.owner_launch_dir(A_sesshand) is None
    r = sl_sesshand(wa, B_sesshand, "bind")
    assert r.returncode == 2 and "belongs to session" in r.stderr
    assert sl_sesshand(wa, B_sesshand, "bind", "--force").returncode == 0
    assert state.owner(wa / ".superlite") == B_sesshand
def test_bind_without_plan_targets_launch_dir(repo_sesshand):
    main, wa = repo_sesshand
    r = sl_sesshand(wa, B_sesshand, "bind")
    assert r.returncode == 0, r.stderr
    assert str(wa / ".superlite") in r.stdout and "sessions" not in r.stdout
    assert state.owner_launch_dir(B_sesshand) == wa
def test_force_still_takes_over_from_elsewhere(repo_sesshand):
    main, wa = repo_sesshand
    assert sl_sesshand(wa, A_sesshand, "set", "ai").returncode == 0
    r = sl_sesshand(main, B_sesshand, "bind")
    assert r.returncode == 0 and str(main / ".superlite") in r.stdout
    r = sl_sesshand(main, B_sesshand, "bind", "--force")
    assert r.returncode == 0 and state.owner(main / ".superlite") == B_sesshand
def test_launch_dir_env_then_pwd(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert state.launch_dir() == tmp_path
    monkeypatch.delenv("CLAUDE_PROJECT_DIR")
    monkeypatch.setenv("PWD", str(tmp_path / "w" / "sub"))
    assert state.launch_dir() == tmp_path / "w" / "sub"


# --- session_start_corrections
CAPTURE = 'When the user corrects you in a way later runs need, record it: sl corrections add "<rule>".'
HEADER = "# Corrections\n\nOne line per correction from the user; superlite gives this file to every run. Managed by sl corrections.\n\n"
def put_sessstar(proj, body):
    p = proj / "docs" / "superlite" / "corrections.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")
def test_main_session_gets_the_corrections_lines(tmp_path):
    put_sessstar(tmp_path, HEADER + "- Use uv, never pip\n- German UI strings\n")
    t = ctx(tmp_path)
    assert HEAD + "\n- Use uv, never pip\n- German UI strings" in t
    assert "One line per correction" not in t
def test_every_main_session_gets_the_capture_line(tmp_path):
    assert CAPTURE in ctx(tmp_path)
    assert "Project corrections" not in ctx(tmp_path)
    put_sessstar(tmp_path, HEADER + "- a\n")
    assert CAPTURE in ctx(tmp_path)
def test_oversize_file_is_skipped(tmp_path):
    put_sessstar(tmp_path, HEADER + "- " + "a" * 3000 + "\n")
    t = ctx(tmp_path)
    assert "Project corrections" not in t and CAPTURE in t
def test_worker_session_gets_no_corrections(tmp_path):
    put_sessstar(tmp_path, HEADER + "- a\n")
    t = ctx(tmp_path, SUPERLITE_FLEET_WORKER="W1")
    assert "Project corrections" not in t and CAPTURE not in t
def test_lead_session_gets_them(tmp_path):
    put_sessstar(tmp_path, HEADER + "- a\n")
    t = ctx(tmp_path, SUPERLITE_FLEET_WORKER="W1", SUPERLITE_FLEET_ROLE="lead")
    assert HEAD + "\n- a" in t and CAPTURE in t
def test_output_stays_valid_json(tmp_path):
    put_sessstar(tmp_path, HEADER + '- say "hi" \\ there\tend\n')
    assert 'say "hi" \\ there\tend' in ctx(tmp_path)
def test_oversize_in_bytes_is_skipped(tmp_path):
    put_sessstar(tmp_path, HEADER + "- " + "é" * 1100 + "\n")
    t = ctx(tmp_path, LC_ALL="en_US.UTF-8", LANG="en_US.UTF-8")
    assert "Project corrections" not in t and CAPTURE in t


# --- session_start_gone_cwd_1304
REPO = Path(__file__).resolve().parents[2]
BASH_sessstar1304 = shutil.which("bash")
HOOK_sessstar1304 = REPO / "hooks" / "session-start"
DROP = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_AGENT",
        "CLAUDE_ENV_FILE", "SUPERLITE_HOME", "CLAUDE_PID", "CLAUDE_PROJECT_DIR",
        "SUPERLITE_STATE_DIR", "SUPERLITE_NO_AUTOCOMPACT")
PLUGIN_FILES = ("hooks/session-start", "hooks/telemetry.sh", "hooks/superlite-state.sh",
                "skills/using-superlite/SKILL.md", "package.json")
COMPACTED = "The context was compacted automatically"
needs_removable_cwd = pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps a folder in use")
def _env_sessstar1304(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in DROP}
    env.update(CLAUDE_PLUGIN_ROOT=str(REPO), HOME=str(tmp_path))
    return env
def _input(source):
    return json.dumps({"session_id": "s1304", "source": source})
def _plugin_copy(tmp_path):
    """A minimal plugin tree whose own corrections and run state must never reach a session."""
    root = tmp_path / "plugin"
    for rel in PLUGIN_FILES:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, root / rel)
    (root / "docs" / "superlite").mkdir(parents=True)
    (root / "docs" / "superlite" / "corrections.md").write_text("- PLUGIN-RULE\n", encoding="utf-8")
    (root / ".superlite").mkdir()
    (root / ".superlite" / "orchestrator.json").write_text("{}", encoding="utf-8")
    return root
def _run_sessstar1304(tmp_path, cwd, source="startup", hook=HOOK_sessstar1304):
    return subprocess.run([BASH_sessstar1304, str(hook)], input=_input(source), text=True, capture_output=True,
                          cwd=cwd, env=_env_sessstar1304(tmp_path), timeout=60)
def _run_gone(tmp_path, source="startup", hook=HOOK_sessstar1304, before_exec=""):
    """Start the hook from a folder removed after the cd, so it inherits a removed cwd."""
    d = tmp_path / "gone"
    d.mkdir()
    script = 'cd "$1" && rmdir "$1" && ' + before_exec + 'exec "$0" "$2"'
    r = subprocess.run([BASH_sessstar1304, "-c", script, BASH_sessstar1304, str(d), str(hook)], input=_input(source), text=True,
                       capture_output=True, env=_env_sessstar1304(tmp_path), timeout=60)
    assert not d.exists()
    return r
def _context(r):
    assert r.returncode == 0, r.stderr
    ctx = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "superlite" in ctx
    assert "Project state:" in ctx
    return ctx
@needs_removable_cwd
def test_deleted_launch_folder_startup(tmp_path):
    _context(_run_gone(tmp_path))
@needs_removable_cwd
def test_deleted_launch_folder_compact(tmp_path):
    _context(_run_gone(tmp_path, source="compact"))
@needs_removable_cwd
def test_deleted_launch_folder_skips_plugin_corrections(tmp_path):
    hook = _plugin_copy(tmp_path) / "hooks" / "session-start"
    ctx = _context(_run_gone(tmp_path, hook=hook))
    assert "PLUGIN-RULE" not in ctx
    assert "sl corrections add" in ctx
@needs_removable_cwd
def test_deleted_launch_folder_skips_plugin_run_state(tmp_path):
    root = _plugin_copy(tmp_path)
    hook = root / "hooks" / "session-start"
    assert COMPACTED in _context(_run_sessstar1304(tmp_path, cwd=root, source="compact", hook=hook))  # the run is detectable
    assert COMPACTED not in _context(_run_gone(tmp_path, source="compact", hook=hook))
@needs_removable_cwd
@pytest.mark.parametrize("source", ["startup", "compact"])
def test_no_old_folder_name_skips_plugin_reads(tmp_path, source):
    """Without PWD and OLDPWD in the environment the shell has no folder name to return to."""
    hook = _plugin_copy(tmp_path) / "hooks" / "session-start"
    ctx = _context(_run_gone(tmp_path, source=source, hook=hook, before_exec="unset PWD OLDPWD && "))
    assert "PLUGIN-RULE" not in ctx
    assert COMPACTED not in ctx
def test_inline_flow_only_folder_startup(tmp_path):
    work = tmp_path / "work"
    (work / ".superlite").mkdir(parents=True)
    (work / ".superlite" / "inline-flow.json").write_text("{}", encoding="utf-8")
    _context(_run_sessstar1304(tmp_path, cwd=work))
    assert not (work / ".superlite" / "inline-flow.json").exists()
def test_normal_start_unchanged(tmp_path):
    work = tmp_path / "work"
    (work / "docs" / "superlite").mkdir(parents=True)
    (work / "docs" / "superlite" / "corrections.md").write_text("- KEEP-RULE\n", encoding="utf-8")
    ctx = _context(_run_sessstar1304(tmp_path, cwd=work, hook=_plugin_copy(tmp_path) / "hooks" / "session-start"))
    assert "- KEEP-RULE" in ctx
    assert "PLUGIN-RULE" not in ctx


# --- session_start_inline_1586
HOOK_sessstar1586 = ROOT / "hooks" / "session-start"
BASH_sessstar1586 = shutil.which("bash")
def _run_sessstar1586(tmp_path, sd, source, sid="s1"):
    env = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_STATE_DIR", "CLAUDE_ENV_FILE", "SUPERLITE_FLEET_WORKER")}
    env.update(CLAUDE_PLUGIN_ROOT=str(ROOT), SUPERLITE_HOME=str(tmp_path / "home"), CLAUDE_PROJECT_DIR=str(tmp_path),
               SUPERLITE_STATE_DIR=str(sd))
    r = subprocess.run([BASH_sessstar1586, str(HOOK_sessstar1586)], input=json.dumps({"session_id": sid, "source": source}), capture_output=True,
                       text=True, encoding="utf-8", cwd=tmp_path, env=env)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
def _sd(tmp_path):
    w2 = tmp_path / "w2"
    w2.mkdir()
    sd = tmp_path / "sd"
    sd.mkdir()
    (sd / "inline-flow.json").write_text(json.dumps({"flow": "tdd", "at": 1765170000, "inplace": None}), encoding="utf-8")
    (sd / "worktree.json").write_text(json.dumps({"path": str(w2), "at": 1765170000}) + "\n", encoding="utf-8")
    return sd
def test_compact_hook_prints_inline_block(tmp_path):
    ctx = _run_sessstar1586(tmp_path, _sd(tmp_path), "compact")
    assert "Inline build:" in ctx
    assert "final review: owed" in ctx
def test_startup_removes_link_and_marker(tmp_path):
    sd = _sd(tmp_path)
    _run_sessstar1586(tmp_path, sd, "startup")
    assert not (sd / "worktree.json").exists()
    assert not (sd / "inline-flow.json").exists()


# --- session_start_noforks_941
BASH_sessstar941 = shutil.which("bash")
INPUT = '{"session_id":"s941","source":"startup"}'
DROP_sessstar941 = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_AGENT",
        "CLAUDE_ENV_FILE", "SUPERLITE_HOME", "CLAUDE_PID")
def _env_sessstar941(tmp_path, path=None, **extra):
    env = {k: v for k, v in os.environ.items() if k not in DROP_sessstar941}
    env.update(CLAUDE_PLUGIN_ROOT=str(REPO), HOME=str(tmp_path))
    if path is not None:
        env["PATH"] = path
    env.update(extra)
    return env
def _empty_cwd(tmp_path):
    d = tmp_path / "empty"
    d.mkdir(exist_ok=True)
    return d
def _run_sessstar941(tmp_path, path=None, script=None, cwd=None, **extra):
    return subprocess.run([BASH_sessstar941, script or str(REPO / "hooks" / "session-start")], input=INPUT, text=True,
                          capture_output=True, cwd=cwd or _empty_cwd(tmp_path), env=_env_sessstar941(tmp_path, path, **extra))
def test_empty_path_same_output(tmp_path):
    normal = _run_sessstar941(tmp_path)
    empty = _run_sessstar941(tmp_path, path="")
    assert normal.returncode == 0 and empty.returncode == 0
    assert empty.stdout == normal.stdout
    ctx = json.loads(empty.stdout)["hookSpecificOutput"]["additionalContext"]
    version = json.loads((REPO / "package.json").read_text(encoding="utf-8"))["version"]
    assert "You have superlite" in ctx
    assert "Project state: empty folder." in ctx
    assert f"superlite {version} at {os.path.realpath(REPO)}" in ctx
    assert "Error reading" not in ctx
def test_relative_invocation_gives_physical_root(tmp_path):
    # A run's own .superlite files in the repo would say "run in progress": use a folder with code and a hooks link.
    work = tmp_path / "work"
    work.mkdir()
    (work / "a.txt").write_text("x", encoding="utf-8")
    (work / "hooks").symlink_to(REPO / "hooks", target_is_directory=True)
    r = _run_sessstar941(tmp_path, script="hooks/session-start", cwd=work)
    assert r.returncode == 0
    ctx = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
    assert f"at {os.path.realpath(REPO)}:" in ctx
    assert "Project state: existing code." in ctx
def _closed_stdout(tmp_path, **extra):
    p = subprocess.Popen([BASH_sessstar941, str(REPO / "hooks" / "session-start")], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=_empty_cwd(tmp_path),
                         env=_env_sessstar941(tmp_path, **extra))
    p.stdout.close()
    p.stdin.write(INPUT.encode())
    p.stdin.close()
    err = p.stderr.read()
    rc = p.wait(timeout=30)
    p.stderr.close()
    return rc, err
def test_closed_stdout_exits_0(tmp_path):
    rc, err = _closed_stdout(tmp_path)
    assert rc == 0
    assert err == b""
def test_worker_note_closed_stdout_exits_0(tmp_path):
    rc, err = _closed_stdout(tmp_path, SUPERLITE_FLEET_WORKER="W1", SUPERLITE_FLEET_ROLE="research")
    assert rc == 0
    assert err == b""


# --- session_start_t3
BASH_sessstar = shutil.which("bash")
HOOK_sessstar = str(REPO / "hooks" / "session-start")
CHILD = ("You are a delegated T3 child thread. Never start a superlite run. Do the brief yourself unless it asks for "
         "reviewers or subagents. Return PR URL, head SHA, checks and reviews to the parent. Only the parent watches.")
UNKNOWN = ("superlite could not identify this T3 thread (the T3 check failed): superlite run starts refuse until the "
           "check succeeds, which every prompt retries; if it keeps failing, run /clear.")
T3_PAGE = (REPO / "skills/using-superlite/references/t3-tools.md").read_text(encoding="utf-8").rstrip("\n")
DROP_sessstar = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_AGENT", "CLAUDE_ENV_FILE", "SUPERLITE_HOME",
        "CLAUDE_PID", "SUPERLITE_HARNESS", "CLAUDE_CODE_ENTRYPOINT", "T3CODE_THREAD_ID", "T3CODE_CLI_PATH")
KEY = "mcp_abc"
def _fake(tmp_path, body):
    log = tmp_path / "fake.log"
    f = tmp_path / "fake-t3"
    f.write_text('#!/bin/sh\necho "$@" >> "%s"\n%s\n' % (log, body), encoding="utf-8")
    f.chmod(0o755)
    return f, log
def _run_sessstar(tmp_path, source="startup", t3=False, fake=None, **extra):
    cwd = tmp_path / "work"
    cwd.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in DROP_sessstar}
    env.update(CLAUDE_PLUGIN_ROOT=str(REPO), HOME=str(tmp_path), SUPERLITE_HOME=str(tmp_path / "home"))
    if t3:
        env.update(CLAUDE_CODE_ENTRYPOINT="t3-code", T3CODE_THREAD_ID="mcp:abc")
    if fake is not None:
        env["T3CODE_CLI_PATH"] = str(fake)
    env.update(extra)
    stdin = json.dumps({"session_id": "s1", "source": source})
    return subprocess.run([BASH_sessstar, HOOK_sessstar], input=stdin, text=True, capture_output=True, cwd=cwd, env=env)
def _ctx(r):
    assert r.returncode == 0
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
def _cache(tmp_path):
    return tmp_path / "home" / "harness" / KEY
def _marker(tmp_path):
    """An inline-flow marker in the state folder the hook would find for the work folder."""
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    sd = work / ".superlite"
    sd.mkdir(exist_ok=True)
    m = sd / "inline-flow.json"
    m.write_text("{}", encoding="utf-8")
    return m
def test_claude_code_output_unchanged(tmp_path):
    ctx = _ctx(_run_sessstar(tmp_path))
    assert T3_PAGE.splitlines()[0] not in ctx
    assert not (tmp_path / "home" / "harness").exists()
@pytest.mark.parametrize("source", ["startup", "clear", "compact"])
@pytest.mark.parametrize("profile", ["t3", "t3-unknown"])
def test_t3_scopes_the_bootstrap_before_the_start_rule(tmp_path, source, profile):
    if source == "compact":
        sd = tmp_path / "work" / ".superlite"
        sd.mkdir(parents=True)
        (sd / "pool.json").write_text("{}", encoding="utf-8")
    ctx = _ctx(_run_sessstar(tmp_path, source, SUPERLITE_HARNESS=profile))
    assert ("Project state: run in progress." in ctx) == (source == "compact")
    assert ctx.count(T3_PAGE) == 1
    assert ctx.index(T3_PAGE) + len(T3_PAGE) <= ctx.index("`/superlite:start`") < ctx.index("Project state:")
    assert (UNKNOWN in ctx) == (profile == "t3-unknown")
def test_child_note_only(tmp_path):
    marker = _marker(tmp_path)
    r = _run_sessstar(tmp_path, SUPERLITE_HARNESS="t3-child")
    assert _ctx(r) == CHILD
    assert marker.exists()
def test_unknown_full_text_keeps_marker(tmp_path):
    marker = _marker(tmp_path)
    ctx = _ctx(_run_sessstar(tmp_path, SUPERLITE_HARNESS="t3-unknown"))
    assert ctx.index("You have superlite") < ctx.index(T3_PAGE) < ctx.index(UNKNOWN) < ctx.index("Project state:")
    assert marker.exists()
def test_probe_child_at_start(tmp_path):
    fake, log = _fake(tmp_path, 'echo \'{"thread":{"threadId":"x","relationshipToParent":"subagent"}}\'')
    r = _run_sessstar(tmp_path, t3=True, fake=fake)
    assert _ctx(r) == CHILD
    assert _cache(tmp_path).read_text(encoding="utf-8") == "t3-child\n"
def test_probe_top_level_at_start(tmp_path):
    fake, log = _fake(tmp_path, 'echo \'{"thread":{"threadId":"x","relationshipToParent":null}}\'')
    ctx = _ctx(_run_sessstar(tmp_path, t3=True, fake=fake))
    assert _cache(tmp_path).read_text(encoding="utf-8") == "t3\n"
    assert T3_PAGE in ctx and UNKNOWN not in ctx
def test_probe_failure_at_start(tmp_path):
    fake, log = _fake(tmp_path, "exit 1")
    ctx = _ctx(_run_sessstar(tmp_path, t3=True, fake=fake))
    assert _cache(tmp_path).read_text(encoding="utf-8") == "t3-unknown\n"
    assert UNKNOWN in ctx
def test_resume_probe_only(tmp_path):
    fake, log = _fake(tmp_path, 'echo \'{"thread":{"threadId":"x"}}\'')
    env_file = tmp_path / "env"
    r = _run_sessstar(tmp_path, source="resume", t3=True, fake=fake, CLAUDE_ENV_FILE=str(env_file))
    assert r.returncode == 0 and r.stdout == ""
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1
    assert _cache(tmp_path).read_text(encoding="utf-8") == "t3\n"
    assert not env_file.exists()
def test_resume_cached_silent(tmp_path):
    fake, log = _fake(tmp_path, "exit 1")
    _cache(tmp_path).parent.mkdir(parents=True)
    _cache(tmp_path).write_text("t3\n", encoding="utf-8")
    r = _run_sessstar(tmp_path, source="resume", t3=True, fake=fake)
    assert r.returncode == 0 and r.stdout == ""
    assert not log.exists()
def test_resume_outside_t3_silent(tmp_path):
    env_file = tmp_path / "env"
    r = _run_sessstar(tmp_path, source="resume", CLAUDE_ENV_FILE=str(env_file))
    assert r.returncode == 0 and r.stdout == ""
    assert not env_file.exists()
def test_hooks_json_matchers():
    hooks = legacy_hooks()["hooks"]
    assert hooks["SessionStart"][0]["matcher"] == "startup|clear|compact|resume"
    pre = [e for e in hooks["PreToolUse"] if "block-coordinator-edits" in e["hooks"][0]["command"]]
    assert pre[0]["matcher"].endswith(
        "|mcp__t3-code__delegate_task|mcp__t3-code__t3_thread_launch|mcp__t3-code__create_threads")
def test_probe_command_line(tmp_path):
    fake, log = _fake(tmp_path, 'echo \'{"thread":{"threadId":"x"}}\'')
    _ctx(_run_sessstar(tmp_path, t3=True, fake=fake))
    assert log.read_text(encoding="utf-8").splitlines() == ["thread show mcp:abc --json --messages 0"]


# --- session_state
ROOT_sessstat = SCRIPTS.parents[2]
GUARD = hook_argv("block-coordinator-edits")
def review(w, name="x"):
    f = w / "docs" / "superpowers" / "plans" / f"{name}.review.md"
    f.write_text("# Review\n\nplan\n")
    os.utime(f, (f.stat().st_mtime - 60, f.stat().st_mtime - 60))  # replies come later
    return f
def hook_sessstat(script, launch, sid, payload):
    raw = json.dumps({"session_id": sid, "cwd": str(launch), **payload})
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(launch))
    return subprocess.run([BASH, *script], input=raw, capture_output=True, text=True, env=env)
def prompt(launch, sid, text):
    return hook_sessstat(REPLY, launch, sid, {"prompt": text, "hook_event_name": "UserPromptSubmit"})
def write(launch, sid, path):
    return hook_sessstat(GUARD, launch, sid, {"tool_name": "Write", "tool_input": {"file_path": str(path)}})
def dispatch(launch, sid, cwd):
    return hook_sessstat(GUARD, launch, sid, {"tool_name": "Bash", "tool_input": {"command": f"cd {cwd} && sl dispatch --plan p.md"}})
# ------------------------------------------------------------------ state.py
def test_plan_in_worktree_resolves_to_its_toplevel(repo):
    main, wa, _ = repo
    plan = wa / "docs" / "superpowers" / "plans" / "p.md"
    assert state.plan_dir(plan) == wa.resolve() / ".superlite"
    assert state.plan_dir(main / "docs" / "plans" / "p.md") == main.resolve() / ".superlite"
def test_outside_git_keeps_the_old_rule(tmp_path):
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    assert state.plan_dir(tmp_path / "docs" / "plans" / "p.md") == tmp_path.resolve() / ".superlite"
    assert state.plan_dir(tmp_path / "p.md") == tmp_path.resolve() / ".superlite"
    assert state.plan_dir(tmp_path / ".superlite") == tmp_path.resolve() / ".superlite"
def test_resolve_order_env_binding_cwd(repo, monkeypatch):
    main, wa, wb = repo
    monkeypatch.chdir(main)
    assert state.resolve() == Path(".superlite")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", A)
    assert state.bind(wa / ".superlite") == A
    assert state.resolve() == wa.resolve() / ".superlite"
    assert state.owner(wa / ".superlite") == A
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(wb / ".superlite"))
    assert state.resolve() == wb / ".superlite"
    assert state.resolve(main / "p.md") == main.resolve() / ".superlite"  # an explicit plan wins
def test_rebinding_releases_the_old_folder_and_unbind_keeps_others(repo, monkeypatch):
    _, wa, wb = repo
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", A)
    state.bind(wa / ".superlite")
    state.bind(wb / ".superlite")
    assert state.owner(wa / ".superlite") is None and state.owner(wb / ".superlite") == A
    state.unbind(wb / ".superlite", sid=B)  # another session never takes A's folder
    assert state.owner(wb / ".superlite") == A and state.bound(A) == wb.resolve() / ".superlite"
    state.unbind(wb / ".superlite")
    assert state.owner(wb / ".superlite") is None and state.bound(A) is None
def test_no_session_id_binds_nothing(repo):
    _, wa, _ = repo
    assert state.bind(wa / ".superlite") is None
    assert not (wa / ".superlite" / "session").exists()
def test_bad_session_ids_are_ignored(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "../../etc")
    assert state.session_id() is None
def test_stale_bindings_are_pruned(repo, monkeypatch):
    _, wa, _ = repo
    old = state.home() / "sessions" / "old-1"
    old.parent.mkdir(parents=True)
    old.write_text(str(wa / ".superlite"))
    os.utime(old, (0, 0))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", A)
    state.bind(wa / ".superlite")
    assert not old.exists()
# ------------------------------------------------------------------ sl orchestrator
def test_set_binds_the_plans_worktree_and_status_finds_it_from_the_launch_dir(repo):
    main, wa, _ = repo
    plan = wa / "docs" / "superpowers" / "plans" / "p.md"
    r = sl(main, A, "set", "human", "--plan", plan)
    assert r.returncode == 0, r.stderr
    assert json.loads((wa / ".superlite" / "orchestrator.json").read_text())["approved"] is False
    assert not (main / ".superlite").exists()
    assert state.owner(wa / ".superlite") == A
    r = sl(main, A, "status")  # no --plan: the session's binding, not the launch directory
    assert r.returncode == 0 and "awaiting approval" in r.stdout, r.stdout + r.stderr
def test_approve_uses_the_review_plans_worktree(repo):
    main, wa, _ = repo
    assert sl(main, A, "set", "human", "--plan", wa / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    f = review(wa)
    assert prompt(main, A, "approve").returncode == 0
    r = sl(main, A, "approve", "--review", f)
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads((wa / ".superlite" / "orchestrator.json").read_text())["approved"] is True
def test_bind_command(repo):
    main, wa, _ = repo
    r = sl(main, A, "bind", "--plan", wa / "docs" / "superpowers" / "plans" / "p.md")
    assert r.returncode == 0 and str(wa.resolve() / ".superlite") in r.stdout, r.stdout + r.stderr
    assert state.bound(A) == wa.resolve() / ".superlite"
    r = sl(main, None, "bind")
    assert r.returncode == 2 and "CLAUDE_CODE_SESSION_ID" in r.stderr
def test_end_archives_the_run_and_releases_the_session(repo):
    main, wa, _ = repo
    sd = wa / ".superlite"
    assert sl(main, A, "set", "human", "--plan", wa / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    for f in ("stable.json", "prime.md", "prime-haiku.md", "pool.json", "human-replies.jsonl"):
        (sd / f).write_text("{}\n")
    (sd / "progress.md").write_text("ledger\n")
    r = sl(main, A, "end")
    assert r.returncode == 0, r.stderr
    assert "ended" in r.stdout
    from superlite.gitops import run_archive
    runs = list(run_archive.archive_dir(sd).iterdir())  # the main checkout's archive (sd/runs here: the fixture's .git is no real repository)
    assert len(runs) == 1
    assert sorted(p.name for p in runs[0].iterdir()) == sorted(
        ["stable.json", "prime.md", "prime-haiku.md", "pool.json", "human-replies.jsonl", "orchestrator.json", "progress.md",
         "run.json"])
    assert not (sd / "progress.md").exists()  # the next run starts with a fresh ledger
    assert state.owner(sd) is None and state.bound(A) is None
    assert write(wa, A, wa / "src" / "a.py").returncode == 0  # the guard is off
    plan = wa / "docs" / "superpowers" / "plans" / "p.md"
    plan.write_text("# p\n")
    r = sl(main, A, "end", "--plan", plan)
    assert r.returncode == 0 and "nothing to end" in r.stdout
# ------------------------------------------------------------------ hooks
def test_two_sessions_from_one_launch_dir_never_share_a_gate(repo):
    """The 2026-10-21 incident: A and B are launched from main; A's human gate never stops B's build."""
    main, wa, wb = repo
    assert sl(main, A, "set", "human", "--plan", wa / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    assert sl(main, B, "set", "ai", "--plan", wb / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    (wb / ".superlite" / "pool.json").write_text("{}")  # B's run is active
    assert dispatch(main, B, wb).returncode == 0  # B builds while A waits for approval
    r = dispatch(main, A, wa)
    assert r.returncode == 2 and "Human orchestrator" in r.stderr  # A is gated
    assert write(main, B, wb / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    assert write(main, B, wb / "src" / "a.py").returncode == 2  # B's own run guard still holds
    assert write(main, A, wb / "src" / "a.py").returncode == 0  # but not for A
    assert write(main, A, wa / "src" / "a.py").returncode == 2
def test_replies_land_in_the_sessions_own_pending_plan(repo):
    main, wa, wb = repo
    assert sl(main, A, "set", "human", "--plan", wa / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    assert sl(main, B, "set", "human", "--plan", wb / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    assert prompt(main, A, "approve").returncode == 0
    assert (wa / ".superlite" / "human-replies.jsonl").exists()
    assert not (wb / ".superlite" / "human-replies.jsonl").exists()
    assert not (main / ".superlite").exists()
def test_legacy_folder_owned_by_another_session_is_ignored(repo):
    main, _, _ = repo
    assert sl(main, A, "set", "human", "--plan", main / "plan.md").returncode == 0  # A works in main itself
    assert write(main, A, main / "src" / "a.py").returncode == 2
    assert write(main, B, main / "src" / "a.py").returncode == 0  # B, unbound, launched in main: not A's gate
    assert prompt(main, B, "approve").returncode == 0
    assert not (main / ".superlite" / "human-replies.jsonl").exists()
def test_without_session_ids_the_launch_dir_still_works(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "orchestrator.json").write_text('{"mode": "human", "approved": false}')
    raw = json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(tmp_path / "a.py")}})
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path))
    assert subprocess.run([BASH, *GUARD], input=raw, capture_output=True, text=True, env=env).returncode == 2
def test_state_dir_override(repo, monkeypatch):
    main, wa, _ = repo
    (wa / ".superlite").mkdir()
    (wa / ".superlite" / "orchestrator.json").write_text('{"mode": "human", "approved": false}')
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(wa / ".superlite"))
    assert write(main, A, wa / "src" / "a.py").returncode == 2
    assert write(main, A, main / "src" / "a.py").returncode == 0
# ------------------------------------------------------------------ tools
def test_lint_stable_writes_at_the_worktree_root_and_binds(repo):
    from helpers.workflow import mech_plan
    main, wa, _ = repo
    p = mech_plan(wa / "docs" / "superpowers" / "plans", 2)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", CLAUDE_CODE_SESSION_ID=A)
    r = subprocess.run([sys.executable, str(ENTRY), "plan_tools", "lint", "--stable", "--plan", str(p)],
                       capture_output=True, text=True, cwd=main, env=env, timeout=120)
    assert (wa / ".superlite" / "stable.json").is_file(), r.stdout + r.stderr
    assert not (wa / "docs" / "superpowers" / "plans" / ".superlite").exists()
    assert state.bound(A) == wa.resolve() / ".superlite"
def test_hotspots_takes_several_files(tmp_path):
    log = tmp_path / "i.jsonl"
    for f in ("a.swift", "b.swift", "c.swift"):
        assert run("incident", "add", "--file", f, "--line", 1, "--context", "x", "--kind", "flaky",
                   "--log", log, cwd=tmp_path).returncode == 0
    r = run("incident", "hotspots", "--files", "a.swift", "b.swift", "--log", log, cwd=tmp_path)
    assert r.returncode == 0, r.err
    assert "a.swift" in r.out and "b.swift" in r.out and "c.swift" not in r.out
    r = run("incident", "hotspots", "--files", "a.swift,c.swift", "--log", log, cwd=tmp_path)
    assert "a.swift" in r.out and "c.swift" in r.out and "b.swift" not in r.out
def test_build_prime_numbers_unnumbered_sections_in_order(tmp_path):
    spec = tmp_path / "x.review.md"
    spec.write_text("# Review\n\n## Goal\n\ngoal text\n\n## What changes\n\nchanges text\n\n### Detail\n\nd\n\n## Risks\n\nrisk text\n")
    plan = tmp_path / "plan.md"
    plan.write_text("# Plan\n")
    out = tmp_path / "prime.md"
    r = run("build_prime", "--plan", plan, "--spec", spec, "--sections", "1,3", "--prime", "full", "--out", out, cwd=tmp_path)
    assert r.returncode == 0, r.err
    text = out.read_text()
    assert "goal text" in text and "risk text" in text and "changes text" not in text
    r = run("build_prime", "--plan", plan, "--spec", spec, "--sections", "7", "--prime", "full", "--out", out, cwd=tmp_path)
    assert r.returncode != 0 and "Goal" in r.err and "Risks" in r.err  # the error lists what exists
# ------------------------------------------------------------------ review findings (fix wave)
def guard_bash(launch, sid, cmd):
    return hook_sessstat(GUARD, launch, sid, {"tool_name": "Bash", "tool_input": {"command": cmd}})
def test_set_without_plan_never_takes_another_sessions_folder(repo):
    """C1: the skills run `sl orchestrator set` before any plan exists, both sessions from the launch directory."""
    main, _, _ = repo
    assert sl(main, A, "set", "human").returncode == 0
    r = sl(main, B, "set", "ai")
    assert r.returncode == 0, r.stderr
    assert "awaiting approval" in sl(main, A, "status").stdout  # A keeps its own gate
    assert "AI" in sl(main, B, "status").stdout
    assert state.owner(main / ".superlite") == A
    assert state.bound(B) == state.private_dir(B)
    assert guard_bash(main, A, "sl dispatch --plan p.md").returncode == 2
    assert guard_bash(main, B, "sl dispatch --plan p.md").returncode == 0
def test_pending_gate_follows_the_session_to_its_worktree(repo):
    """C2: set human before the plan, then lint --stable on the worktree's plan: still gated, and approvable there."""
    from helpers.workflow import mech_plan
    main, wa, _ = repo
    assert sl(main, A, "set", "human").returncode == 0
    p = mech_plan(wa / "docs" / "superpowers" / "plans", 2)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", CLAUDE_CODE_SESSION_ID=A)
    r = subprocess.run([sys.executable, str(ENTRY), "plan_tools", "lint", "--stable", "--plan", str(p)],
                       capture_output=True, text=True, cwd=main, env=env, timeout=120)
    assert r.returncode == 4, r.stdout + r.stderr
    assert not (wa / ".superlite" / "stable.json").exists()
    assert json.loads((wa / ".superlite" / "orchestrator.json").read_text())["mode"] == "human"
    assert not (main / ".superlite" / "orchestrator.json").exists()
    assert guard_bash(main, A, f"cd {wa} && sl dispatch --plan p.md").returncode == 2
    f = review(wa)
    assert prompt(main, A, "approve").returncode == 0
    assert sl(main, A, "approve", "--review", f).returncode == 0
def test_bounded_review_in_worktree_approves_without_lint(repo):
    """B483: set human, review plan in the worktree, typed approve: the gate moves and approves."""
    main, wa, _ = repo
    assert sl(main, A, "set", "human").returncode == 0
    f = review(wa)
    assert prompt(main, A, "approve").returncode == 0
    assert sl(main, A, "approve", "--review", f).returncode == 0
    state_json = json.loads((wa / ".superlite" / "orchestrator.json").read_text())
    assert state_json["approved"] and state_json["review_path"]
    assert not (main / ".superlite" / "orchestrator.json").exists()
def test_reply_before_set_human_is_not_recorded(repo):
    """B483: a reply typed before `set human` never counts."""
    main, _, _ = repo
    (main / "docs" / "superpowers" / "plans").mkdir(parents=True)
    f = review(main)  # its mtime precedes the reply, so only a missing record can explain the 3
    assert prompt(main, A, "approve").returncode == 0
    assert not (main / ".superlite" / "human-replies.jsonl").exists()
    assert sl(main, A, "set", "human").returncode == 0
    assert sl(main, A, "approve", "--review", f).returncode == 3
def test_end_refuses_another_sessions_folder_and_a_missing_plan(repo):
    """C3: A ends after removing its worktree; the path walks up to main, which B's run owns."""
    main, wa, _ = repo
    assert sl(main, B, "set", "human").returncode == 0
    (main / ".superlite" / "stable.json").write_text("{}")
    r = sl(main, A, "end", "--plan", main / "docs" / "plans" / "gone.md")
    assert r.returncode == 2 and "end before removing the worktree" in r.stderr
    (main / "docs" / "plans").mkdir(parents=True)
    (main / "docs" / "plans" / "p.md").write_text("# p\n")
    r = sl(main, A, "end", "--plan", main / "docs" / "plans" / "p.md")
    assert r.returncode == 2 and "belongs to session" in r.stderr
    assert (main / ".superlite" / "orchestrator.json").exists() and (main / ".superlite" / "stable.json").exists()
def test_bind_force_takes_over(repo):
    main, _, _ = repo
    assert sl(main, A, "set", "human").returncode == 0
    r = sl(main, B, "bind", "--plan", main / "plan.md")
    assert r.returncode == 2 and "belongs to session" in r.stderr
    assert sl(main, B, "bind", "--force", "--plan", main / "plan.md").returncode == 0
    assert state.owner(main / ".superlite") == B
    assert state.bound(A) is None  # A no longer resolves to it
def test_symlinked_project_path_is_still_guarded(repo, tmp_path):
    """M1: Claude passes the logical path; the binding keeps it, not the resolved one."""
    main, wa, _ = repo
    link = tmp_path / "link"
    link.symlink_to(main)
    lwa = link / ".claude" / "worktrees" / "wa"
    assert sl(link, A, "set", "ai", "--plan", lwa / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    (wa / ".superlite" / "pool.json").write_text("{}")
    assert state.bound(A) == lwa / ".superlite"
    assert write(link, A, lwa / "src" / "a.py").returncode == 2
def test_stale_owner_does_not_lock_out_a_new_session(repo):
    """M2: after /clear the old id's binding is gone; the new session uses the folder (and its gate)."""
    main, _, _ = repo
    assert sl(main, A, "set", "human").returncode == 0
    (state.home() / "sessions" / A).unlink()
    assert write(main, B, main / "src" / "a.py").returncode == 2
    assert prompt(main, B, "approve").returncode == 0
    assert (main / ".superlite" / "human-replies.jsonl").exists()
def test_session_start_exports_the_hook_session_id(tmp_path):
    env_file = tmp_path / "env.sh"
    env = dict(os.environ, CLAUDE_ENV_FILE=str(env_file), CLAUDE_PLUGIN_ROOT=str(ROOT_sessstat))
    env.pop("CLAUDE_PROJECT_DIR", None)
    r = subprocess.run([BASH, str(ROOT_sessstat / "hooks" / "session-start")], input=json.dumps({"session_id": A, "source": "clear"}),
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    assert env_file.read_text().splitlines()[0] == f"export SUPERLITE_SESSION_ID={A}"
def test_superlite_session_id_wins(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", A)
    monkeypatch.setenv("SUPERLITE_SESSION_ID", B)
    assert state.session_id() == B
def test_next_tasks_reads_stable_json_at_the_worktree_root(repo):
    """M3: dispatch must see the stable set lint wrote at the toplevel."""
    from superlite.plan import next_tasks
    _, wa, _ = repo
    (wa / ".superlite").mkdir()
    (wa / ".superlite" / "stable.json").write_text(json.dumps({"stable": ["T1"], "fix": []}))
    got = next_tasks.stable_filter(str(wa / "docs" / "superpowers" / "plans" / "p.md"))
    assert got is not None and "T1" in got
def test_monorepo_plan_resolves_next_to_its_docs(repo):
    main, _, _ = repo
    assert state.plan_dir(main / "app" / "docs" / "plans" / "p.md") == main / "app" / ".superlite"
@pytest.mark.parametrize("cmd", [
    "python3 - <<'EOF'\nfrom pathlib import Path\nPath('.superlite/notes.md').write_text('n')\nfor f in Path('src').glob('*'):\n    f.write_text('x')\nEOF",
    "python3 -c \"t='a'; open(f'src/{t}.py','w').write('x'); print('.superlite/stable.json')\"",
    "python3 -c \"import os; open(os.path.join('src','main'),'w'); open('docs/plans/x.md','w')\"",
    "python3 -c \"import sys; open(sys.argv[1],'w').write('x')\" src/a.py && cat 'docs/plans/x.md'",
    "python3 -c \"from pathlib import Path; Path('src/a.py').with_suffix('.md').write_text('x'); open('docs/plans/x.md','w')\"",
])
def test_interpreter_writes_with_unknown_or_project_targets_block(repo, cmd):
    """M4: an allowed literal elsewhere in the command no longer approves the whole script."""
    main, wa, _ = repo
    assert sl(main, A, "set", "ai", "--plan", wa / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    (wa / ".superlite" / "pool.json").write_text("{}")
    assert guard_bash(main, A, f"cd {wa} && {cmd}").returncode == 2, cmd
def test_traversal_out_of_docs_is_project_code(repo):
    main, wa, _ = repo
    assert sl(main, A, "set", "ai", "--plan", wa / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    (wa / ".superlite" / "pool.json").write_text("{}")
    assert write(main, A, "docs/superpowers/plans/../../../src/a.py").returncode == 2
def test_read_only_home_does_not_break_set(repo, tmp_path):
    """M5: a sandbox that denies writes to the home folder must not stop the run."""
    main, _, _ = repo
    home = tmp_path / "ro_home"
    home.mkdir()
    home.chmod(0o500)
    try:
        env = dict(os.environ, PYTHONIOENCODING="utf-8", CLAUDE_CODE_SESSION_ID=A, SUPERLITE_HOME=str(home))
        r = subprocess.run([sys.executable, str(ENTRY), ORCH, "set", "ai"], capture_output=True, text=True, cwd=main, env=env)
        assert r.returncode == 0, r.stderr
        assert "session binding not written" in r.stderr
        assert (main / ".superlite" / "orchestrator.json").exists()
    finally:
        home.chmod(0o700)
def test_relative_state_dir_override_is_absolute_in_hooks(repo):
    main, wa, _ = repo
    (wa / ".superlite").mkdir()
    (wa / ".superlite" / "orchestrator.json").write_text('{"mode": "human", "approved": false}')
    raw = json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(wa / "src" / "a.py")}})
    env = dict(os.environ, SUPERLITE_STATE_DIR=".superlite")
    r = subprocess.run([BASH, *GUARD], input=raw, capture_output=True, text=True, env=env, cwd=wa)
    assert r.returncode == 2
PARITY = r'''input="$1"; . "$2"; superlite_state; printf '%s' "$SL_SD"'''
@pytest.mark.parametrize("case", ["none", "bound", "bound-missing", "taken-over", "crlf", "owned-live", "owned-stale"])
def test_bash_and_python_resolve_the_same_folder(repo, monkeypatch, case):
    main, wa, wb = repo
    sessions = state.home() / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    msd = main / ".superlite"
    if case in ("bound", "taken-over", "crlf"):
        (wa / ".superlite").mkdir()
        (sessions / A).write_text(f"{wa / '.superlite'}" + ("\r\n" if case == "crlf" else "\n"))
        if case == "taken-over":
            (wa / ".superlite" / "session").write_text(B + "\n")
    if case == "bound-missing":
        (sessions / A).write_text(f"{wb / '.superlite'}\n")
    if case in ("owned-live", "owned-stale"):
        msd.mkdir()
        (msd / "session").write_text(B + "\n")
        if case == "owned-live":
            (sessions / B).write_text(f"{msd}\n")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", A)
    monkeypatch.chdir(main)
    py = state.resolve()
    py = None if py == state.private_dir(A) else state._abs(py)  # the hooks have no private folder before a bind
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(main))
    r = subprocess.run([BASH, "-c", PARITY, "_", json.dumps({"session_id": A}), str(ROOT_sessstat / "hooks" / "superlite-state.sh")],
                       capture_output=True, text=True, env=env)
    sh = Path(r.stdout) if r.stdout else None
    assert sh == py, (case, sh, py)
# ------------------------------------------------------------------ re-review findings
def test_second_session_human_gate_without_plan_is_enforced(repo):
    """N1: B's `set human` lands in its private folder; the hooks must read it and judge paths against main."""
    from helpers.workflow import mech_plan
    main, _, wb = repo
    assert sl(main, A, "set", "ai").returncode == 0
    assert sl(main, B, "set", "human").returncode == 0
    assert (state.private_dir(B) / "orchestrator.json").is_file()
    assert write(main, B, main / "src" / "a.py").returncode == 2
    assert write(main, B, "src/a.py").returncode == 2
    agent = hook_sessstat(GUARD, main, B, {"tool_name": "Agent", "tool_input": {"subagent_type": "superlite:implementer"}})
    assert agent.returncode == 2
    assert write(main, A, main / "src" / "a.py").returncode == 0  # A is AI and has no run
    assert prompt(main, B, "approve").returncode == 0
    assert (state.private_dir(B) / "human-replies.jsonl").is_file()
    p = mech_plan(wb / "docs" / "superpowers" / "plans", 2)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", CLAUDE_CODE_SESSION_ID=B)
    r = subprocess.run([sys.executable, str(ENTRY), "plan_tools", "lint", "--stable", "--plan", str(p)],
                       capture_output=True, text=True, cwd=main, env=env, timeout=120)
    assert r.returncode == 4, r.stdout + r.stderr
    assert (wb / ".superlite" / "orchestrator.json").is_file() and (wb / ".superlite" / "human-replies.jsonl").is_file()
def test_clear_hands_the_binding_to_the_new_session_id(repo):
    """R1: /clear keeps the Claude process (CLAUDE_PID) and starts a new id; the gate stays with the conversation."""
    main, _, _ = repo
    env = dict(os.environ, PYTHONIOENCODING="utf-8", CLAUDE_CODE_SESSION_ID=A, CLAUDE_PID="4242")
    assert subprocess.run([sys.executable, str(ENTRY), ORCH, "set", "human"], cwd=main, env=env, capture_output=True).returncode == 0
    a2 = "aaaa-2222"
    r = subprocess.run([BASH, str(ROOT_sessstat / "hooks" / "session-start")],
                       input=json.dumps({"session_id": a2, "source": "clear"}), capture_output=True, text=True,
                       env=dict(os.environ, CLAUDE_PID="4242", CLAUDE_PLUGIN_ROOT=str(ROOT_sessstat)))
    assert r.returncode == 0, r.stderr
    assert state.owner(main / ".superlite") == a2 and state.bound(a2) == main / ".superlite"
    assert not (state.home() / "sessions" / A).exists()
    assert write(main, a2, main / "src" / "a.py").returncode == 2
    assert prompt(main, a2, "approve").returncode == 0
    assert (main / ".superlite" / "human-replies.jsonl").is_file()
def test_clear_in_another_process_hands_nothing_over(repo):
    main, _, _ = repo
    env = dict(os.environ, PYTHONIOENCODING="utf-8", CLAUDE_CODE_SESSION_ID=A, CLAUDE_PID="4242")
    assert subprocess.run([sys.executable, str(ENTRY), ORCH, "set", "human"], cwd=main, env=env, capture_output=True).returncode == 0
    subprocess.run([BASH, str(ROOT_sessstat / "hooks" / "session-start")], input=json.dumps({"session_id": B, "source": "clear"}),
                   capture_output=True, text=True, env=dict(os.environ, CLAUDE_PID="999", CLAUDE_PLUGIN_ROOT=str(ROOT_sessstat)))
    assert state.owner(main / ".superlite") == A
def test_symlinked_launch_dir_without_plan(repo, tmp_path):
    """R2: `set` without --plan keeps the logical $PWD, as Claude passes paths."""
    main, _, _ = repo
    link = tmp_path / "link"
    link.symlink_to(main)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", CLAUDE_CODE_SESSION_ID=A, PWD=str(link))
    assert subprocess.run([sys.executable, str(ENTRY), ORCH, "set", "ai"], cwd=link, env=env, capture_output=True).returncode == 0
    assert state.bound(A) == link / ".superlite"
    (main / ".superlite" / "pool.json").write_text("{}")
    assert write(link, A, link / "src" / "a.py").returncode == 2
@pytest.mark.parametrize("cmd", [
    "python3 -c \"f = '.superlite/notes.md'; open(f,'w').write('x'); f = 'src/config.py'; open(f,'w').write('y')\"",
    "python3 -c \"f = '.superlite/n.md'\nfor f in ['src/a.py']:\n    open(f,'w')\"",
])
def test_reassigned_names_are_judged_by_every_value(repo, cmd):
    """R4: the second assignment is project code."""
    main, wa, _ = repo
    assert sl(main, A, "set", "ai", "--plan", wa / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    (wa / ".superlite" / "pool.json").write_text("{}")
    assert guard_bash(main, A, f"cd {wa} && {cmd}").returncode == 2, cmd
def test_reads_with_keyword_arguments_pass(repo):
    main, wa, _ = repo
    assert sl(main, A, "set", "ai", "--plan", wa / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    (wa / ".superlite" / "pool.json").write_text("{}")
    cmd = ("python3 -c \"d = open('src/a.py', encoding='utf-8', errors='replace').read(); "
           "open('.superlite/notes.md','w').write(d)\"")
    assert guard_bash(main, A, f"cd {wa} && {cmd}").returncode == 0
def test_clear_with_two_sessions_in_one_process_hands_nothing_over(repo):
    main, wa, _ = repo
    for sid, d in ((A, main), (B, wa)):
        env = dict(os.environ, PYTHONIOENCODING="utf-8", CLAUDE_CODE_SESSION_ID=sid, CLAUDE_PID="4242")
        args = ["set", "human"] if sid == A else ["set", "human", "--plan", str(wa / "docs" / "superpowers" / "plans" / "p.md")]
        assert subprocess.run([sys.executable, str(ENTRY), ORCH, *args], cwd=main, env=env, capture_output=True).returncode == 0
    subprocess.run([BASH, str(ROOT_sessstat / "hooks" / "session-start")], input=json.dumps({"session_id": "cccc-3", "source": "clear"}),
                   capture_output=True, text=True, env=dict(os.environ, CLAUDE_PID="4242", CLAUDE_PLUGIN_ROOT=str(ROOT_sessstat)))
    assert state.owner(main / ".superlite") == A and state.owner(wa / ".superlite") == B


# --- session_start_project_dir_1116
# tests/scripts/test_session_start_project_dir_1116.py: session-start exports the launch folder as SUPERLITE_PROJECT_DIR (#1116)
def run_hook_sessstar1116(tmp_path, extra_input=None, project_dir=None):
    env_file = tmp_path / "env.sh"
    env = dict(os.environ, CLAUDE_ENV_FILE=str(env_file), CLAUDE_PLUGIN_ROOT=str(ROOT_sessstat))
    env.pop("CLAUDE_PROJECT_DIR", None)
    env.pop("SUPERLITE_PROJECT_DIR", None)
    if project_dir:
        env["CLAUDE_PROJECT_DIR"] = project_dir
    data = {"session_id": "a1", "source": "clear", **(extra_input or {})}
    r = subprocess.run([BASH, str(ROOT_sessstat / "hooks" / "session-start")], input=json.dumps(data), capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    got = subprocess.run([BASH, "-c", '. "$1"; printf %s "${SUPERLITE_PROJECT_DIR-unset}"', "x", str(env_file)],
                         capture_output=True, text=True, env={k: v for k, v in os.environ.items() if k != "SUPERLITE_PROJECT_DIR"})
    return got.stdout, env_file.read_text()
def test_exports_claude_project_dir_with_a_space(tmp_path):
    assert run_hook_sessstar1116(tmp_path, project_dir="/tmp/my proj")[0] == "/tmp/my proj"
def test_falls_back_to_the_input_cwd(tmp_path):
    assert run_hook_sessstar1116(tmp_path, {"cwd": "/w/proj"})[0] == "/w/proj"
def test_no_launch_folder_no_export(tmp_path):
    value, text = run_hook_sessstar1116(tmp_path)
    assert value == "unset"
    assert "export SUPERLITE_SESSION_ID=a1" in text


# --- from test_session_start_corrections_frontmatter_1795.py --------------------------------------------------
# #1795: session-start skips a leading corrections.md frontmatter block, as corrections.lines does.
def rules(text):
    """The `- ` lines after the head; empty when there is no head."""
    after = text.split(HEAD, 1)[1] if HEAD in text else ""
    return [ln for ln in after.split("\n\n")[0].split("\n") if ln.startswith("- ")]


def test_frontmatter_items_skipped(tmp_path):
    put_sessstar(tmp_path, "---\ntags:\n- yaml-item\n---\n- real rule\n")
    t = ctx(tmp_path)
    assert HEAD + "\n- real rule" in t and "yaml-item" not in t


def test_crlf_frontmatter_skipped(tmp_path):
    (tmp_path / "docs" / "superlite").mkdir(parents=True)
    (tmp_path / "docs" / "superlite" / "corrections.md").write_bytes(b"---\r\ntags:\r\n- yaml-item\r\n---\r\n- real rule\r\n")
    t = ctx(tmp_path)
    assert HEAD + "\n- real rule" in t and "yaml-item" not in t


def test_closing_line_trailing_blanks(tmp_path):
    put_sessstar(tmp_path, "---\n- yaml\n--- \t\n- rule\n")
    assert rules(ctx(tmp_path)) == ["- rule"]


def test_unclosed_block_reads_all(tmp_path):
    put_sessstar(tmp_path, "---\n- a\n- b\n")
    assert rules(ctx(tmp_path)) == ["- a", "- b"]


def test_leading_blank_line_is_no_frontmatter(tmp_path):
    put_sessstar(tmp_path, "\n---\n- a\n---\n- b\n")
    assert rules(ctx(tmp_path)) == ["- a", "- b"]


def test_indented_closing_line_does_not_close(tmp_path):
    put_sessstar(tmp_path, "---\n- a\n ---\n- b\n")
    assert rules(ctx(tmp_path)) == ["- a", "- b"]


def test_frontmatter_only_file_adds_no_head(tmp_path):
    put_sessstar(tmp_path, "---\n- a\n---\n")
    t = ctx(tmp_path)
    assert "Project corrections" not in t and CAPTURE in t


def test_frontmatter_counts_toward_cap(tmp_path):
    put_sessstar(tmp_path, "---\nnote: " + "x" * 2100 + "\n---\n- rule\n")
    t = ctx(tmp_path)
    assert "Project corrections" not in t and CAPTURE in t


def test_main_checkout_frontmatter_skipped(tmp_path):
    _, wt = repos(tmp_path)
    put_sessstar(tmp_path / "main", "---\n- m-yaml\n---\n- m-rule\n")
    t = ctx(wt)
    assert "- m-rule" in t and "m-yaml" not in t


@pytest.mark.parametrize("text", [
    "---\ntags:\n- yaml-item\n---\n- real rule\n",
    "---\n- yaml\n--- \t\n- rule\n",
    "---\n- a\n- b\n",
    "\n---\n- a\n---\n- b\n",
    "---\n- a\n ---\n- b\n",
    "---\n- a\n---",
    "---\n- a\n---\n- x\n---\n- y\n",
])
def test_parity_with_python_reader(tmp_path, text):
    put_sessstar(tmp_path, text)
    assert rules(ctx(tmp_path)) == ["- " + x for x in corrections.lines(tmp_path)]


# --- from test_session_start_sl_path_1799.py ------------------------------------------------------------------
# tests/scripts/test_session_start_sl_path_1799.py: session-start puts the shim folder (only `sl`) on the Bash tool's PATH (#1799)

SHIM = ROOT / "skills" / "subagent-driven-development" / "shim"


def hook_slp1799(tmp_path, source="startup", cmd=None, cwd=None, env_extra=None):
    env_file = tmp_path / "env.sh"
    env = dict(os.environ, CLAUDE_ENV_FILE=str(env_file), CLAUDE_PLUGIN_ROOT=str(ROOT), **(env_extra or {}))
    env.pop("CLAUDE_PROJECT_DIR", None)
    r = subprocess.run(cmd or [BASH, str(ROOT / "hooks" / "session-start")], input=json.dumps({"session_id": "s1", "source": source}),
                       capture_output=True, text=True, env=env, cwd=cwd)
    assert r.returncode == 0, r.stderr
    return env_file


def source(env_file, script):
    return subprocess.run([BASH, "-c", 'PATH=/usr/bin:/bin; . "$1"; . "$1"; ' + script, "_", str(env_file)],
                          capture_output=True, text=True)


def test_env_file_puts_shim_on_path(tmp_path):
    f = hook_slp1799(tmp_path)
    r = source(f, 'command -v sl; printf "%s\\n" "$PATH"')
    assert r.stdout.splitlines() == [f"{SHIM}/sl", f"/usr/bin:/bin:{SHIM}"]


def test_bare_sl_runs_the_launcher(tmp_path):
    r = source(hook_slp1799(tmp_path), "sl version")
    assert r.returncode == 0 and str(ROOT) in r.stdout, r.stderr


@pytest.mark.parametrize("src", ["startup", "clear", "compact"])
def test_sources_write_it(tmp_path, src):
    assert str(SHIM) in hook_slp1799(tmp_path, src).read_text()


def test_resume_leaves_no_env_file(tmp_path):
    assert not hook_slp1799(tmp_path, "resume").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="symlink")
def test_root_with_space(tmp_path):
    link = tmp_path / "p q"
    link.symlink_to(ROOT)
    f = hook_slp1799(tmp_path, cmd=[BASH, str(link / "hooks" / "session-start")])
    assert source(f, "command -v sl").stdout.strip() == f"{link}/skills/subagent-driven-development/shim/sl"


def test_relative_hook_path(tmp_path):
    f = hook_slp1799(tmp_path, cmd=[BASH, "hooks/session-start"], cwd=ROOT)
    assert source(f, 'printf "%s" "$PATH"').stdout == f"/usr/bin:/bin:{SHIM}"


def test_builtins_only(tmp_path):
    f = hook_slp1799(tmp_path, cmd=[BASH, str(ROOT / "hooks" / "session-start")], env_extra={"PATH": ""})
    assert str(SHIM) in f.read_text()


def test_shim_folder_holds_only_sl():
    assert [p.name for p in SHIM.iterdir()] == ["sl"]
    if sys.platform != "win32":
        assert os.access(SHIM / "sl", os.X_OK)


def test_shim_runs_from_its_folder():
    for arg in ("sl", "./sl"):
        r = subprocess.run([BASH, arg, "version"], cwd=SHIM, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("zero", ["C:/plugin/hooks/session-start", "C:\\plugin\\hooks\\session-start"])
def test_drive_letter_hook_path_gets_no_path_line(tmp_path, zero):
    # $0 set through `bash -c TEXT $0`: the hook text runs with a drive-letter $0 and a /-absolute PWD (Git Bash)
    text = (ROOT / "hooks" / "session-start").read_text()
    f = hook_slp1799(tmp_path, cmd=[BASH, "-c", text, zero], cwd=tmp_path)
    assert "PATH" not in (f.read_text() if f.exists() else "")
