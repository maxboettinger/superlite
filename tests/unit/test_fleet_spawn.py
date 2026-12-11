"""Fleet spawn and launch."""
import json
import os
import pytest
import signal
import subprocess
import types
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from helpers import SCRIPTS
from helpers.fleet import _go, dwld, FakeHerdr, fleet, REAL, world

from unit.fleet_support import (
    _argv, _brief, _fail_send, _other, disp, FRESH, idle_agent, lead_shell as lead, MSG, pauses, pl, roots,
    script_spawn_shell_retry as script, starts, w,
)

from superlite.fleet import (
    cli as fleet_cli, io as fleet_io, lead as fleet_lead, lead_view as fleet_lead_view, mcp as fleet_mcp,
    panes as fleet_panes, placement as fleet_placement, remote_worker as fleet_remote_worker,
    restore as fleet_restore, roles as fleet_roles, state as fleet_state, waits as fleet_waits, wire as fleet_wire,
    mcp_check,
)
from superlite.reporting import status


# --- fleet_launch_drift_1587 ----------------------------------------------------------------------------------------
# fleet_waits finds recorded launch flags a pane's live claude lacks (#1587).

REC = ["--agent", "superlite:researcher", "--model", "sonnet", "--strict-mcp-config", "--resume", "s0"]


def test_missing_in_order():
    assert fleet_waits.missing_flags(REC, "claude --resume s1") == ["--agent", "--model", "--strict-mcp-config"]
    assert fleet_waits.missing_flags(["--a", "x", "--a", "y"], "claude") == ["--a"]


def test_equals_forms_match():
    assert fleet_waits.missing_flags(["--agent", "x", "--model=sonnet"], "claude --agent x --model sonnet --resume s1") == []
    assert fleet_waits.missing_flags(["--model", "sonnet"], "claude --model=claude-sonnet-5-5") == []


def test_value_like_flag_word_ignored():
    assert fleet_waits.missing_flags(["--allowedTools", "Bash(git log *)"], "claude --allowedTools x") == []


def test_resume_and_double_dash_ignored():
    assert fleet_waits.missing_flags(["--resume", "s", "--"], "claude") == []


def test_claude_args_nearest():
    procs = [(11, 10, 5, "claude --resume s1"), (12, 11, 5, "claude --x")]
    assert fleet_waits.claude_args(10, procs) == "claude --resume s1"
    assert fleet_waits.claude_args(10, [(11, 10, 5, "/Users/u/.local/bin/claude --a")]) == "/Users/u/.local/bin/claude --a"
    assert fleet_waits.claude_args(10, [(11, 10, 5, "claude-helper --a"), (12, 10, 5, "node claude")]) is None


def test_claude_args_none():
    assert fleet_waits.claude_args(10, [(11, 10, 5, "zsh -c sleep 1")]) is None
    assert fleet_waits.claude_args(10, [(21, 20, 5, "claude --x")]) is None


def _info(monkeypatch, shell_pid="10"):
    monkeypatch.setattr(fleet_waits.hc, "call", lambda args, *a, **k: {"process_info": {"shell_pid": shell_pid}})


def test_drift_found(monkeypatch):
    _info(monkeypatch)
    assert fleet_waits.launch_drift("w1:p2", ["--agent", "a", "--model", "m"], [(11, 10, 5, "claude --resume s1")]) == ["--agent", "--model"]


def test_drift_clean(monkeypatch):
    _info(monkeypatch)
    assert fleet_waits.launch_drift("w1:p2", ["--agent", "a"], [(11, 10, 5, "claude --agent a --resume s1")]) == []


def test_no_claude_is_none(monkeypatch):
    _info(monkeypatch)
    assert fleet_waits.launch_drift("w1:p2", ["--agent", "a"], [(11, 10, 5, "zsh")]) is None


def test_no_flags_is_none(monkeypatch):
    _info(monkeypatch)
    assert fleet_waits.launch_drift("w1:p2", [], [(11, 10, 5, "claude")]) is None


def test_herdr_error_is_none(monkeypatch):
    def boom(*a, **k):
        raise fleet_waits.hc.HerdrError("timeout", "x")
    monkeypatch.setattr(fleet_waits.hc, "call", boom)
    assert fleet_waits.launch_drift("w1:p2", ["--a"], [(11, 10, 5, "claude")]) is None


def test_bad_shell_pid_is_none(monkeypatch):
    _info(monkeypatch, "x")
    assert fleet_waits.launch_drift("w1:p2", ["--a"], [(11, 10, 5, "claude")]) is None


def test_ps_called_once_when_procs_none(monkeypatch):
    _info(monkeypatch)
    n = []
    monkeypatch.setattr(fleet_waits, "_ps", lambda: n.append(1) or [(11, 10, 5, "claude --resume s1")])
    assert fleet_waits.launch_drift("w1:p2", ["--a"]) == ["--a"] and n == [1]


def test_no_resume_is_unknown(monkeypatch):
    _info(monkeypatch)
    assert fleet_waits.launch_drift("w1:p2", ["--agent", "a"], [(11, 10, 5, "claude")]) is None


def test_normal_launch_without_resume_is_clean(monkeypatch):
    _info(monkeypatch)
    assert fleet_waits.launch_drift("w1:p2", ["--agent", "a", "--model", "m"], [(11, 10, 5, "claude --agent a --model m")]) == []


def test_resume_equals_form(monkeypatch):
    _info(monkeypatch)
    assert fleet_waits.launch_drift("w1:p2", ["--agent", "a"], [(11, 10, 5, "claude --resume=s1")]) == ["--agent"]


# --- fleet_launch_record_577 ----------------------------------------------------------------------------------------
# fleet.py records the launch and session of a worker, delegates restore, names it after a death (#577).

FAKE_ONLY = pytest.mark.skipif(REAL, reason="scripts or reads the in-process herdr fake (create_workspace, agent_session, gone agents); the real herdr_client runs against the fake binary")


def _workers(world):
    return json.loads((world.sd / "fleet.json").read_text())["workers"]


@FAKE_ONLY
def test_spawn_records_launch(world, monkeypatch):
    seen = {}
    real = world.fh.create_workspace
    def cw(label, cwd, env):
        seen["env"] = env
        return real(label, cwd, env)
    world.fh.create_workspace = cw
    fleet_cli.main(["on", "--accounts", "claude1,claude3"])
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    argv = next(c[2] for c in world.fh.calls if c[0] == "start_agent")
    assert _workers(world)["W1"]["launch"] == {"argv": argv, "env": seen["env"], "cwd": str(world.proj)}


@FAKE_ONLY
def test_spawn_records_session(world):
    world.fh.agent_session = lambda name: "sid-1"
    fleet_cli.main(["on", "--accounts", "claude1,claude3"])
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert _workers(world)["W1"]["session"] == "sid-1"


def test_spawn_without_agent_session_still_works(world):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"])
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    w = _workers(world)["W1"]
    assert "session" not in w and w["state"] == "ready"


def test_spawn_session_error_is_ignored(world):
    def boom(name): raise RuntimeError("x")
    world.fh.agent_session = boom
    fleet_cli.main(["on", "--accounts", "claude1,claude3"])
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert "session" not in _workers(world)["W1"]


def test_mark_dead_keeps_was(world):
    fleet_cli.main(["on"])
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    from superlite.fleet import state as fs
    fs.set_state(world.sd, "W1", "busy")
    data = json.loads((world.sd / "fleet.json").read_text()); data["workers"]["W1"]["task"] = "T3"
    (world.sd / "fleet.json").write_text(json.dumps(data))
    fleet_cli.mark_dead(world.sd, "W1")
    w = _workers(world)["W1"]
    assert (w["state"], w["dead"], w["was"], w["last_task"], w["task"]) == ("stopped", True, "busy", "T3", None)


def test_restore_is_delegated(world, monkeypatch):
    calls = []
    from superlite.fleet import restore as fleet_restore
    monkeypatch.setattr(fleet_restore, "main", lambda argv: (calls.append(argv), 7)[1])
    assert fleet_cli.main(["restore", "--plan", str(world.sd)]) == 7
    assert calls == [["--plan", str(world.sd)]]


@FAKE_ONLY
def test_status_names_restore_after_dead(world, capsys):
    fleet_cli.main(["on"])
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    world.fh.gone.add(fleet_cli.fs.name_of(world.sd, "W1", _workers(world)["W1"]))
    capsys.readouterr()
    fleet_cli.main(["status", "--plan", str(world.sd)])
    out = capsys.readouterr().out
    assert f"restore: after a Herdr restart, sl fleet restore --plan {world.sd.resolve()} resumes the workers in their own sessions" in out


def test_status_without_dead_has_no_restore_line(world, capsys):
    fleet_cli.main(["on"])
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    capsys.readouterr()
    fleet_cli.main(["status", "--plan", str(world.sd)])
    assert "restore:" not in capsys.readouterr().out


def test_docstring_lists_checker_and_writer():
    doc = fleet_cli.__doc__
    assert "checker, writer" in doc and "fleet restore" in doc and "--note" in doc and "Output:" in doc


def test_mark_dead_twice_keeps_first_was(world):
    fleet_cli.main(["on"])
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    from superlite.fleet import state as fs
    fs.set_state(world.sd, "W1", "busy")
    fleet_cli.mark_dead(world.sd, "W1")
    fleet_cli.mark_dead(world.sd, "W1")
    assert _workers(world)["W1"]["was"] == "busy"


# --- fleet_spawn_account_retry_428 ----------------------------------------------------------------------------------
# #428: a stalled prime is waited for longer and resent once; a start that stays slow is retried once on another account.

REAL_SPAWN_ACCOUNT_RETRY = os.environ.get("SUPERLITE_REAL") == "1"
STALL = ("agent_prompt_stalled", "agent prompt produced no observed working or blocked state within 5000 ms; current status is idle")
APP = "timed out waiting for app response after 5000 ms"


def nm(w, wid):
    return fleet_cli.fs.agent_name(w.sd, wid)


def workers(w):
    return json.loads((w.sd / "fleet.json").read_text())["workers"]


def stall(w, times):
    """prompt raises the stall for the first times[wid] prompts to that worker, then answers as the fake; returns the prompted names."""
    orig, seen, limit = w.fh.prompt, [], {nm(w, k): n for k, n in times.items()}
    def prompt(name, text, until, ms):
        seen.append(name)
        if seen.count(name) <= limit.get(name, 0):
            raise w.fh.HerdrError(*STALL)
        return orig(name, text, until, ms)
    w.fh.prompt = prompt
    return seen


def late(w, reply):
    """The wait for a late start (until working or blocked): `reply` is the state herdr reports, or "timeout" to raise herdr's timeout."""
    orig = w.fh.wait_state
    def wait(name, until, ms):
        if list(until) == ["working", "blocked"]:
            w.fh.calls.append(("late_wait", name, ms))
            if reply == "timeout":
                raise w.fh.HerdrError("timeout", "agent wait timed out")
            return reply
        return orig(name, until, ms)
    w.fh.wait_state = wait


def blank(w, *wids):
    """These workers' screens never show READY."""
    orig, names = w.fh.read_screen, {nm(w, k) for k in wids}
    w.fh.read_screen = lambda name, lines=40, source="visible": "\n" if name in names else orig(name, lines, source)


def first_try(err):
    return [l for l in err.splitlines() if l.startswith("W1 ")]


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr replies need the in-process fake")
def test_a_prime_that_starts_late_is_not_resent(world):
    fleet_cli.main(["on"]); seen = stall(world, {"W1": 9}); late(world, "working")
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1"
    assert seen == [nm(world, "W1")] and fleet_cli.STALL_WAIT_MS == 30000
    assert ("late_wait", nm(world, "W1"), fleet_cli.STALL_WAIT_MS) in world.fh.calls
    assert ("wait_state", nm(world, "W1"), ["idle", "done", "blocked"]) in world.fh.calls


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr replies need the in-process fake")
def test_ready_on_screen_after_the_late_wait_is_not_resent(world):
    fleet_cli.main(["on"]); seen = stall(world, {"W1": 9}); late(world, "timeout")
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1" and seen == [nm(world, "W1")]


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr replies need the in-process fake")
def test_no_late_start_resends_the_prime_once(world):
    fleet_cli.main(["on"]); seen = stall(world, {"W1": 1}); late(world, "timeout")
    orig = world.fh.read_screen
    world.fh.read_screen = lambda name, lines=40, source="visible": orig(name, lines, source) if len(seen) >= 2 else "\n"
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1"
    assert seen == [nm(world, "W1")] * 2 and "W2" not in workers(world)


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr replies need the in-process fake")
def test_a_late_blocked_state_is_no_ready_and_not_retried(world, capsys):
    fleet_cli.main(["on"]); capsys.readouterr(); stall(world, {"W1": 9}); late(world, "blocked")
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3 and capsys.readouterr().out.startswith("BLOCKED: W1 no READY")
    assert list(workers(world)) == ["W1"]


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr replies need the in-process fake")
def test_a_second_stall_retries_once_on_another_account(world, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    seen = stall(world, {"W1": 2}); late(world, "timeout"); blank(world, "W1")
    w = fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert (w["id"], w["account"]) == ("W2", "claude1")
    ws = workers(world)
    assert (ws["W1"]["state"], ws["W1"]["account"], ws["W2"]["state"]) == ("blocked", "claude3", "ready")
    cap = capsys.readouterr()
    assert cap.out.splitlines() == [f"W2 account=claude1 pane={w['pane_id']} agent={w['agent']}"]
    assert first_try(cap.err) == [f"W1 account claude3 startup: {STALL[0]}: {STALL[1]}; retrying on account claude1"]
    assert seen == [nm(world, "W1")] * 2 + [nm(world, "W2")]
    assert ("close_pane", ws["W1"]["pane_id"]) in world.fh.calls
    assert "fleet spawn retry: startup: agent_prompt_stalled" in (world.sd / "incidents.jsonl").read_text()


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr replies need the in-process fake")
def test_with_no_other_account_the_retry_uses_the_same_one(world, capsys):
    fleet_cli.main(["on", "--accounts", "claude3"]); capsys.readouterr()
    stall(world, {"W1": 2}); late(world, "timeout"); blank(world, "W1")
    w = fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert (w["id"], w["account"]) == ("W2", "claude3")
    cap = capsys.readouterr()
    assert first_try(cap.err)[0].endswith("; retrying on account claude3") and "BLOCKED" not in cap.out


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr replies need the in-process fake")
def test_a_retry_that_fails_again_blocks_naming_the_first_try(world, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    seen = stall(world, {"W1": 2, "W2": 2}); late(world, "timeout"); blank(world, "W1", "W2")
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3
    assert capsys.readouterr().out.splitlines() == [f"BLOCKED: W2 account claude1 startup: {STALL[0]}: {STALL[1]}; retried after W1 on claude3"]
    assert len(seen) == 4 and sorted(workers(world)) == ["W1", "W2"]
    assert {v["state"] for v in workers(world).values()} == {"blocked"}


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr replies need the in-process fake")
@pytest.mark.parametrize("code,message", [("timeout", "herdr agent start timed out"), ("exit", APP)])
def test_a_slow_start_retries_on_another_account(world, capsys, code, message):
    fleet_cli.main(["on"]); capsys.readouterr()
    orig, n = world.fh.start_agent, [0]
    def start(*a, **k):
        n[0] += 1
        if n[0] == 1:
            raise world.fh.HerdrError(code, message)
        return orig(*a, **k)
    world.fh.start_agent = start
    w = fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert (w["id"], w["account"], n[0]) == ("W2", "claude1", 2)
    assert first_try(capsys.readouterr().err)[0].endswith("; retrying on account claude1")


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr replies need the in-process fake")
def test_other_startup_errors_get_no_account_retry(world, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    world.fh.start_error = "agent_not_ready"; world.fh.screen = "Select login method\n"
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    cap = capsys.readouterr()
    assert e.value.code == 3 and cap.out.startswith("BLOCKED: W1 account claude3 startup: Select login method")
    assert "retrying" not in cap.err and list(workers(world)) == ["W1"]


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr replies need the in-process fake")
def test_for_dispatch_sends_to_the_retried_worker(dwld, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    stall(dwld, {"W1": 2}); late(dwld, "timeout"); blank(dwld, "W1")
    dwld.lines = [("T2", FRESH)]
    assert _go(dwld) == 0
    assert capsys.readouterr().out.splitlines() == ["W2 T2 sent"]


# --- fleet_spawn_brief_578 ------------------------------------------------------------------------------------------

@pytest.fixture
def rec(world, monkeypatch):
    fleet_cli.main(["on"])
    calls = {"send": [], "wait": []}
    monkeypatch.setattr(fleet_io, "send_brief", lambda sd, wid, brief, label="", full=False: calls["send"].append((wid, brief, label)) or label)
    monkeypatch.setattr(fleet_io, "wait", lambda sd, ids, t, *a, **k: calls["wait"].append((ids, t)) or [])
    brief = world.proj / "b.md"; brief.write_text("do it\n")
    calls["brief"] = str(brief)
    return calls


def state(w, wid): return json.loads((w.sd / "fleet.json").read_text())["workers"][wid]["state"]


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr failures need the in-process fake")
def test_spawn_brief_sends_after_spawn(world, rec):
    assert fleet_cli.main(["spawn", "--role", "fixer", "--tier", "2", "--brief", rec["brief"], "--label", "FX1"]) == 0
    assert rec["send"] == [("W1", rec["brief"], "FX1")] and rec["wait"] == []


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr failures need the in-process fake")
def test_spawn_brief_wait_one_call(world, rec):
    base = ["spawn", "--role", "fixer", "--tier", "2", "--brief", rec["brief"], "--label", "FX1", "--wait"]
    assert fleet_cli.main(base + ["--timeout", "580"]) == 0
    assert rec["wait"] == [(["W1"], 580000)]
    assert fleet_cli.main(base) == 0
    assert rec["wait"][-1] == (["W2"], 540000)


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr failures need the in-process fake")
def test_spawn_brief_missing_file_exits_2(world, rec, capsys):
    assert fleet_cli.main(["spawn", "--role", "fixer", "--tier", "2", "--brief", str(world.proj / "nope.md")]) == 2
    assert capsys.readouterr().err.startswith("error: brief not found: ")
    assert not [c for c in world.fh.calls if c[0] == "create_workspace"]


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr failures need the in-process fake")
def test_spawn_wait_needs_brief(world, rec, capsys):
    assert fleet_cli.main(["spawn", "--wait"]) == 2
    assert "error: --wait needs --brief" in capsys.readouterr().err
    assert fleet_cli.main(["spawn", "--brief", rec["brief"], "--timeout", "5"]) == 2
    assert "error: --timeout needs --wait" in capsys.readouterr().err


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr failures need the in-process fake")
def test_spawn_brief_refused_with_dispatch(world, rec, capsys):
    assert fleet_cli.main(["spawn", "--for-dispatch", "--brief", rec["brief"]]) == 2
    assert "error: --brief is for a plain spawn" in capsys.readouterr().err


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr failures need the in-process fake")
def test_spawn_brief_send_failure_stops_worker(world, rec, monkeypatch, capsys):
    def boom(*a, **k): raise world.fh.HerdrError("agent_prompt_stalled", "x")
    monkeypatch.setattr(fleet_io, "send_brief", boom)
    monkeypatch.setattr(fleet_io, "hc", world.fh)
    monkeypatch.setattr(fleet_wire, "hc", world.fh)
    capsys.readouterr()
    assert fleet_cli.main(["spawn", "--role", "fixer", "--tier", "2", "--brief", rec["brief"], "--label", "FX1"]) == 3
    assert "BLOCKED: W1 FX1 not sent (x)" in capsys.readouterr().out
    assert state(world, "W1") == "stopped"


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr failures need the in-process fake")
def test_worker_fresh_pane_after_two_shell_failures(world, pauses, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    script(world, {1: ("agent_start_failed", MSG), 2: ("agent_start_failed", MSG)})
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W2"
    assert state(world, "W1") == "blocked" and state(world, "W2") == "ready"
    assert ("close_pane", "w6:p1") in world.fh.calls
    assert len(starts(world)) == 3 and len(pauses) == 1
    assert f"W1 startup: {MSG}; retried once; retrying in a fresh pane" in capsys.readouterr().err


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr failures need the in-process fake")
def test_worker_blocks_after_fresh_pane_fails(world, pauses, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    script(world, {n: ("agent_start_failed", MSG) for n in (1, 2, 3, 4)})
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3
    line = capsys.readouterr().out.splitlines()[0]
    assert line.startswith("BLOCKED: W2 account ") and line.endswith(f"startup: {MSG}; retried once; retried in a fresh pane after W1")
    assert len(starts(world)) == 4 and len(pauses) == 2


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted herdr failures need the in-process fake")
def test_lead_noshell_is_fleet_noshell():
    assert fleet_lead.NoShell is fleet_cli.NoShell


# --- fleet_spawn_brief_missing_1472 ---------------------------------------------------------------------------------
# #1472: spawn and brief check warn on a missing run-folder copy; the outside-path refusal names the other checkout.

def warning(named, sd):
    return f"warning: the brief names {named}, which does not exist under {sd}/briefs/: create the copy before the worker needs it, or drop the path (#1472)"


@pytest.fixture
def stub(monkeypatch):
    monkeypatch.setattr(fleet_cli, "spawn", lambda *a, **k: {"id": "W1"})
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)


def spawn(world, brief):
    return fleet_cli.main(["spawn", "--role", "research", "--brief", str(brief), "--plan", str(world.sd)])


def test_spawn_warns_on_a_missing_copy(world, stub, capsys):
    fleet_cli.main(["on"])
    sd = world.sd.resolve()
    brief = _brief(world, f"Read {sd}/briefs/ctx.md first, then {sd}/briefs/ctx.md.\n")
    assert spawn(world, brief) == 0
    assert capsys.readouterr().err.count(warning(f"{sd}/briefs/ctx.md", sd)) == 1


def test_relative_copy_warns(world, stub, capsys):
    fleet_cli.main(["on"])
    brief = _brief(world, "Read .superlite/briefs/ctx.md.\n")
    assert spawn(world, brief) == 0
    assert warning(".superlite/briefs/ctx.md", world.sd.resolve()) in capsys.readouterr().err


def test_silent_cases(world, stub, capsys):
    fleet_cli.main(["on"])
    sd = world.sd.resolve()
    _brief(world, "x", "have.md")
    brief = _brief(world, f"Output: {sd}/briefs/out.md\nWrite your notes to {sd}/briefs/out.md.\nRead {sd}/briefs/have.md.\n"
                          f"```\n{sd}/briefs/fenced.md\n```\nDo not touch: {sd}/briefs/off.md\n"
                          f"Template: {sd}/briefs/<label>.md and <sd>/briefs/<label>.md\nSee {sd}/reports/r.md.\n")
    assert spawn(world, brief) == 0
    assert "which does not exist under" not in capsys.readouterr().err


def test_missing_copies_values(tmp_path):
    sd = tmp_path / ".superlite"; (sd / "briefs").mkdir(parents=True)
    text = f"Read {sd}/briefs/ctx.md first."
    assert fleet_cli.missing_copies(text, sd, tmp_path) == [f"{sd}/briefs/ctx.md"]
    (sd / "briefs" / "ctx.md").write_text("x")
    assert fleet_cli.missing_copies(text, sd, tmp_path) == []
    both = f"Read .superlite/briefs/c.md.\nOutput: {sd}/briefs/out.md"
    assert fleet_cli.missing_copies(both, sd, tmp_path) == [".superlite/briefs/c.md"]


def test_brief_check_warns_and_passes(world, capsys):
    brief = _brief(world, "Read .superlite/briefs/ctx.md.\n")
    assert fleet_cli.main(["brief", "check", str(brief), "--role", "research", "--plan", str(world.sd)]) == 0
    c = capsys.readouterr()
    assert warning(".superlite/briefs/ctx.md", world.sd.resolve()) in c.err and "brief ok:" in c.out


def test_refusal_names_the_other_checkout(world, capsys, tmp_path):
    fleet_cli.main(["on"])
    other = _other(tmp_path).resolve(); (other / ".git").mkdir(); (other / "a.md").write_text("a")
    brief = _brief(world, f"Read {other}/a.md.\n")
    assert fleet_cli.main(["spawn", "--role", "implementer", "--brief", str(brief), "--plan", str(world.sd)]) == 2
    err = capsys.readouterr().err
    assert f"lies in the git checkout {other}" in err and f"sl fleet spawn --plan {other}/.superlite" in err


def test_hint_text(tmp_path):
    o = (tmp_path / "o").resolve(); (o / ".git").mkdir(parents=True)
    sd = tmp_path / "r" / ".superlite"; sd.mkdir(parents=True)
    assert fleet_cli.checkout_hint([f"{o}/a.md"], sd) == (f"; {o}/a.md lies in the git checkout {o}: brief a worker there with sl fleet on --plan {o}/.superlite, "
                                                      f"the brief under {o}/.superlite/briefs/ and sl fleet spawn --plan {o}/.superlite (#1472)")


def test_refusal_without_checkout_is_unchanged():
    assert fleet_cli.outside_error("brief", "/x", ["/a"], "/r/.superlite").endswith("fenced code blocks are not checked (#1219)")


def test_main_checkout_gets_no_hint(tmp_path):
    main = (tmp_path / "main").resolve(); gitdir = main / ".git" / "worktrees" / "wt"; gitdir.mkdir(parents=True)
    (gitdir / "commondir").write_text("../..\n")
    wt = tmp_path / "wt"; sd = wt / ".superlite"; sd.mkdir(parents=True)
    (wt / ".git").write_text(f"gitdir: {gitdir}\n")
    assert fleet_cli.main_checkout(wt) == main
    assert fleet_cli.checkout_hint([f"{main}/a.md", f"{wt}/b.md"], sd) == ""


# --- fleet_spawn_brief_rules_1363 -----------------------------------------------------------------------------------
# fleet spawn --brief and brief check name every failing rule, parse Output: lines one way and warn on web and simulator asks (#1363).

UDID = "0A1B2C3D-0000-1111-2222-333344445555"


def _brief_spawn_rules(world, text, name="b.md"):
    b = world.sd / "briefs" / name
    b.parent.mkdir(exist_ok=True)
    b.write_text(text)
    return b


def _capture(monkeypatch):
    got, sent = [], []
    monkeypatch.setattr(fleet_cli, "_spawn", lambda *a, **k: (got.append((a, k)), {"id": "W1"})[1])
    monkeypatch.setattr(fleet_cli.ml, "gate", lambda *a, **k: None)
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: sent.append((a, k)))
    return got, sent


def _spawn(world, brief, *extra):
    return fleet_cli.main(["spawn", "--brief", str(brief), *extra, "--plan", str(world.sd)])


def test_spawn_prints_every_problem_then_rules(world, capsys, monkeypatch, tmp_path):
    fleet_cli.main(["on"])
    capsys.readouterr()
    got, sent = _capture(monkeypatch)
    out = tmp_path / "outside"
    out.mkdir()
    x = out / "x.txt"
    x.write_text("x")
    b = out / "b.md"
    b.write_text(f"Read {x}.\nWrite {world.sd}/fleet/reports/b.md.\n")
    n = len(world.fh.calls)
    assert _spawn(world, b, "--role", "research", "--machine", "m1") == 2  # a local research brief may name outside paths (#1158)
    lines = capsys.readouterr().err.splitlines()
    assert "is outside the project" in lines[0] and f"{x}; a worker cannot read them" in lines[1]
    assert "fleet/reports/b" in lines[2] and lines[3:] == [fleet_roles.BRIEF_RULES]
    assert got == [] and len(world.fh.calls) == n


def test_brief_not_found_has_no_rules_line(world, capsys):
    fleet_cli.main(["on"])
    capsys.readouterr()
    p = world.sd / "briefs" / "nope.md"
    assert _spawn(world, p) == 2
    assert capsys.readouterr().err == f"error: brief not found: {p.resolve()}\n"
    assert fleet_cli.main(["brief", "check", str(p), "--plan", str(world.sd)]) == 2
    assert capsys.readouterr().err == f"error: brief not found: {p.resolve()}\n"


def test_research_bold_output_gets_edit_rule(world, monkeypatch):
    fleet_cli.main(["on"])
    got, sent = _capture(monkeypatch)
    b = _brief_spawn_rules(world, "Look.\n**Output:** r.md\n")
    assert _spawn(world, b, "--role", "research") == 0
    out = got[0][1]["output"]
    assert out == str(world.proj.resolve() / "r.md")
    assert f"Edit(/{out})" in fleet_roles.research_tail(out)


def test_research_bad_output_refused(world, capsys, monkeypatch):
    fleet_cli.main(["on"])
    capsys.readouterr()
    got, sent = _capture(monkeypatch)
    b = _brief_spawn_rules(world, "Look.\nOutput: none\n")
    assert _spawn(world, b, "--role", "research") == 2
    err = capsys.readouterr().err
    assert err.startswith("error: research brief ") and "has an Output: line without a file path" in err
    assert err.splitlines()[-1] == fleet_roles.BRIEF_RULES and got == []


def test_writer_bad_output_refused(world, capsys, monkeypatch):
    fleet_cli.main(["on"])
    capsys.readouterr()
    got, sent = _capture(monkeypatch)
    b = _brief_spawn_rules(world, "Write.\n**Output:** a table\n")
    assert _spawn(world, b, "--role", "writer") == 2
    err = capsys.readouterr().err
    assert err.startswith("error: writer brief ") and "has an Output: line without a file path: `**Output:** a table`" in err
    assert got == []


def test_writer_without_output_line_keeps_text(world, capsys):
    b = _brief_spawn_rules(world, "Write.\n")
    assert fleet_cli.main(["brief", "check", str(b), "--role", "writer", "--plan", str(world.sd)]) == 2
    assert capsys.readouterr().err == f"error: writer brief {b.resolve()} names no Output: <file> line\n{fleet_roles.BRIEF_RULES}\n"


def test_relative_output_in_linked_worktree(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    main, wt = tmp_path / "main", tmp_path / "wt"
    main.mkdir()
    for cmd in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"], ["worktree", "add", "-q", str(wt), "-b", "w"]):
        subprocess.run(["git", *cmd], cwd=main, env=env, check=True, capture_output=True)
    sd = wt / ".superlite"
    sd.mkdir()
    b = wt / "b.md"
    b.write_text("Output: docs/research/x.md\n")
    out = fleet_cli.research_output(str(b), fleet_cli.state.project(sd), sd)
    assert out == wt.resolve() / "docs/research/x.md"
    assert f"Edit(/{out})" in fleet_roles.research_tail(str(out))


def test_research_spawn_prints_write_and_web(world, capsys, monkeypatch):
    fleet_cli.main(["on"])
    _capture(monkeypatch)
    b = _brief_spawn_rules(world, "Look.\nOutput: notes/r.md\n")
    capsys.readouterr()
    assert _spawn(world, b, "--role", "research") == 0
    assert f"research worker: writes {world.proj.resolve() / 'notes/r.md'}; web: off (#1363)\n" in capsys.readouterr().err
    b = _brief_spawn_rules(world, "Look.\n", "c.md")
    assert _spawn(world, b, "--role", "research", "--web") == 0
    assert "research worker: writes nothing; web: on (#1363)\n" in capsys.readouterr().err


def test_spawn_web_warning(world, capsys, monkeypatch):
    fleet_cli.main(["on"])
    got, sent = _capture(monkeypatch)
    b = _brief_spawn_rules(world, "Use WebSearch for it.\n")
    capsys.readouterr()
    assert _spawn(world, b, "--role", "research") == 0
    assert fleet_roles.brief_warnings("Use WebSearch for it.\n", "research", False)[0] in capsys.readouterr().err
    assert _spawn(world, b, "--role", "research", "--web") == 0
    assert "warning:" not in capsys.readouterr().err
    assert len(got) == 2


def test_brief_check_web_flag(world, capsys):
    b = _brief_spawn_rules(world, "Use WebFetch for it.\n")
    base = ["brief", "check", str(b), "--role", "research", "--plan", str(world.sd)]
    assert fleet_cli.main(base) == 0
    c = capsys.readouterr()
    assert "warning: the brief asks for web access ('WebFetch')" in c.err and c.out.startswith("brief ok:")
    assert fleet_cli.main(base + ["--web"]) == 0
    assert capsys.readouterr().err == ""


def test_checker_udid_warning_and_preface(world, capsys, monkeypatch):
    fleet_cli.main(["on"])
    got, sent = _capture(monkeypatch)
    text = f"Check on {UDID}.\n"
    b = _brief_spawn_rules(world, text)
    capsys.readouterr()
    assert _spawn(world, b, "--role", "checker") == 0
    assert fleet_roles.brief_warnings(text, "checker", False)[0] in capsys.readouterr().err
    assert sent[0][1]["preface"].startswith(fleet_roles.checker_preface(text))


# --- fleet_spawn_canonical_1151 -------------------------------------------------------------------------------------
# #1151: a start Herdr refuses because the pane's terminal is still in canonical mode (a start line over its line limit
# before the shell prompt) is a pane that is not a shell yet: one pause, one more start, then one start in a fresh pane.

ROOT = Path(__file__).resolve().parents[2]
CANON = ("input contains a 1190-byte line but the terminal is in canonical mode with a 1024-byte limit; "
         "wait for the shell prompt and retry")
REFUSED = ("agent_start_failed", CANON)


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_no_shell_matches_both_refusals():
    assert fleet_cli.CANON_MSG == "terminal is in canonical mode" and fleet_cli.SHELL_MSGS == (fleet_cli.SHELL_MSG, fleet_cli.CANON_MSG)
    assert fleet_cli.no_shell(MSG) and fleet_cli.no_shell(CANON)
    assert not fleet_cli.no_shell("blocked during startup") and not fleet_cli.no_shell("") and not fleet_cli.no_shell(None)


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_start_on_shell_retries_the_canonical_refusal(world, pauses):
    script(world, {1: REFUSED})
    assert fleet_cli.start_on_shell("a", "w6:p1", ["x"]) == "; retried once"
    assert len(starts(world)) == 2 and pauses == [fleet_cli.SHELL_PAUSE_S]


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_spawn_retries_the_canonical_refusal_on_the_same_pane(world, pauses):
    fleet_cli.main(["on"]); script(world, {1: REFUSED})
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1"
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "ready"
    assert len(starts(world)) == 2 and pauses == [fleet_cli.SHELL_PAUSE_S]


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_spawn_starts_a_fresh_pane_after_two_canonical_refusals(world, pauses, capsys):
    fleet_cli.main(["on"]); capsys.readouterr(); script(world, {1: REFUSED, 2: REFUSED})
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W2"
    err = capsys.readouterr().err
    assert f"W1 startup: {CANON}; retried once; retrying in a fresh pane" in err
    assert len(starts(world)) == 3 and pauses == [fleet_cli.SHELL_PAUSE_S]
    assert any(c[0] == "close_pane" for c in world.fh.calls)


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_spawn_blocks_after_the_fresh_pane_is_refused_too(world, pauses, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    script(world, {n: REFUSED for n in (1, 2, 3, 4)})
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    line = capsys.readouterr().out.splitlines()[0]
    assert e.value.code == 3 and line.startswith("BLOCKED: W2 account ")
    assert line.endswith(f"startup: {CANON}; retried once; retried in a fresh pane after W1")
    assert len(starts(world)) == 4 and len(pauses) == 2


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_other_startup_errors_still_get_no_retry(world, pauses, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    script(world, {1: ("agent_start_failed", "the terminal refused the line")})
    with pytest.raises(SystemExit):
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    out = capsys.readouterr().out
    assert out.startswith("BLOCKED: ") and "retried" not in out
    assert len(starts(world)) == 1 and pauses == []


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_for_dispatch_names_the_rerun_on_a_canonical_refusal(dwld, pauses, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    script(dwld, {n: REFUSED for n in (1, 2, 3, 4)})
    dwld.lines = [("T2", FRESH), ("T3", FRESH)]
    assert _go(dwld) == 3
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("BLOCKED: T2 not sent (")
    assert out[0].endswith(f"{CANON}; retried once; retried in a fresh pane after W1; rerun sl fleet spawn --for-dispatch)")
    assert out[1:] == ["W3 T3 sent"]


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_lead_starts_in_a_fresh_pane_after_two_canonical_refusals(world, tmp_path, monkeypatch, pauses, capsys):
    wt = lead(world, tmp_path, monkeypatch); capsys.readouterr(); script(world, {1: REFUSED, 2: REFUSED})
    r = fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    out, err = capsys.readouterr()
    workers = json.loads((world.sd / "fleet.json").read_text())["workers"]
    assert r["id"] == "W2" and (workers["W1"]["state"], workers["W2"]["state"]) == ("blocked", "ready")
    assert len(starts(world)) == 3 and pauses == [fleet_cli.SHELL_PAUSE_S] and "BLOCKED" not in out
    assert f"W1 startup: {CANON}; retried once; retrying in a fresh pane" in err


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_restore_retries_the_canonical_refusal(w):
    w.fake.agents = [idle_agent()]
    w.fake.start_errors = [REFUSED]
    lines, blocked = w.run()
    assert not blocked and lines[0].startswith("W1 restored") and w.pauses == [fleet_restore.panes.SHELL_PAUSE_S]
    assert sum(1 for c in w.fake.calls if c[0] == "start_agent") == 2


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_docs_name_the_canonical_refusal():
    fleet_md = (ROOT / "docs" / "fleet.md").read_text(encoding="utf-8")
    bullet = next(x for x in fleet_md.splitlines() if "terminal is in canonical mode" in x)
    assert bullet.startswith("- ") and "(#1151)" in bullet and "fleet restore" in bullet
    row = next(x for x in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if x.startswith("| `fleet` |"))
    assert "`not an available shell` or Herdr's canonical-mode refusal (`terminal is in canonical mode`, #1151)" in row
    assert "only when the reason holds `not an available shell` or `terminal is in canonical mode`" in row


# --- fleet_spawn_exclude_1096 ---------------------------------------------------------------------------------------
# fleet spawn refuses a machine the project excludes; fleet placement names the exclusions (#1096).

def cfg(proj, data):
    p = proj / ".superlite" / "placement.json"; p.write_text(data if isinstance(data, str) else json.dumps(data))
    return p


def test_explicit_excluded_machine_refused(pl, capsys):
    p = cfg(pl.proj, {"exclude": ["box"]})
    assert fleet_cli.main(["spawn", "--machine", "box", "--role", "research", "--brief", str(pl.brief)]) == 2
    assert f"error: machine box is excluded from this project's fleet by {p}; drop --machine or pass --machine local (#1096)" in capsys.readouterr().err
    assert pl.remote == [] and pl.local == []


def test_explicit_excluded_machine_refused_for_dispatch(disp, capsys):
    cfg(disp.proj, {"exclude": ["BOX"]})
    disp.lines = [("T3", "fresh tier=sonnet agent=superlite:implementer")]
    assert fleet_cli.main(["spawn", "--for-dispatch", "--machine", "box", "--plan", str(disp.plan2)]) == 2
    assert disp.remote == [] and disp.local == [] and disp.fsends == []


def test_explicit_other_machine_still_spawns(pl):
    cfg(pl.proj, {"exclude": ["mxn"]})
    assert fleet_cli.main(["spawn", "--machine", "box", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert [x[2] for x in pl.remote] == ["box"]


def test_machine_local_ignores_a_broken_config(pl):
    cfg(pl.proj, "{")
    assert fleet_cli.main(["spawn", "--machine", "local", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert pl.remote == [] and len(pl.local) == 1


def test_broken_config_refuses_an_explicit_remote(pl, capsys):
    p = cfg(pl.proj, "{")
    assert fleet_cli.main(["spawn", "--machine", "box", "--role", "research", "--brief", str(pl.brief)]) == 2
    assert f"error: {p}: not valid JSON; fix it before a remote spawn (#1096)" in capsys.readouterr().err


def placement_out(world, tmp_path, monkeypatch, capsys, data):
    home = tmp_path / "home"; home.mkdir(); monkeypatch.setenv("SUPERLITE_HOME", str(home))
    (home / "machine.json").write_text(json.dumps({"remote_room": ["x"], "remote_tree": ["y"]}))
    monkeypatch.setattr(fleet_placement, "room", lambda sd, **k: {"local": {"state": "ready", "room": 12}, "box": {"state": "ready", "room": 10},
                                                     "far": {"state": "ready", "room": 4}})
    fleet_cli.main(["on"]); capsys.readouterr()
    p = cfg(world.proj, data)
    assert fleet_cli.main(["placement"]) == 0
    return p, capsys.readouterr().out


def test_placement_command_names_exclusions(world, tmp_path, monkeypatch, capsys):
    p, out = placement_out(world, tmp_path, monkeypatch, capsys, {"exclude": ["mxn", "box"]})
    assert f"excluded: box, mxn ({p})" in out.splitlines()
    assert "box: ready room 10 (excluded)" in out and "far: ready room 4\n" in out and "local: ready room 12\n" in out


def test_placement_command_names_a_broken_config(world, tmp_path, monkeypatch, capsys):
    p, out = placement_out(world, tmp_path, monkeypatch, capsys, "[]")
    assert f"excluded: {p}: not a JSON object; every worker of this project stays local" in out.splitlines()


def test_fleet_doc_and_docs_name_the_config():
    assert "(#1096)" in fleet_cli.__doc__
    text = (SCRIPTS.parents[2] / "docs" / "fleet.md").read_text(encoding="utf-8")
    assert ".superlite/placement.json" in text and "(#1096)" in text


# --- fleet_spawn_gone_1311 ------------------------------------------------------------------------------------------
# #1311: a spawn whose worker record vanished ends in one BLOCKED line, no traceback.

def test_gone_record_is_one_blocked_line(world, monkeypatch, capsys):
    fleet_cli.main(["on"])
    def boom(*a, **k): raise fleet_state.Gone("W8", Path("/x/fleet.json"))
    monkeypatch.setattr(fleet_cli, "_spawn_cmd", boom)
    assert fleet_cli.main(["spawn", "--plan", str(world.sd)]) == 3
    cap = capsys.readouterr()
    assert cap.out == (f"BLOCKED: fleet spawn: W8 has no record in /x/fleet.json any more; another run may share or have replaced "
                       f"this fleet file (#1311): run sl fleet status --plan {world.sd}, then rerun the spawn\n")
    assert "Traceback" not in cap.err


def test_stopped_line_names_closed_pane_of_gone_worker(world, monkeypatch, capsys):
    fleet_cli.main(["on"])
    closed = []
    monkeypatch.setattr(fleet_cli.hc, "close_pane", lambda p, *a, **k: closed.append(p), raising=False)
    fleet_cli._INFLIGHT.update(sd=world.sd, wid="W9", pane="p9")
    assert fleet_cli._stopped_line(None, 0, "fleet spawn: x") == 3
    assert capsys.readouterr().out == "BLOCKED: fleet spawn: x; W9 pane closed\n"
    assert closed == ["p9"]


def test_stopped_line_existing_worker_left_blocked(world, monkeypatch, capsys):
    fleet_cli.main(["on"])
    fleet_state.add_worker(world.sd, "W1", "p1", "claude1", "implementer", "sonnet")
    monkeypatch.setattr(fleet_cli.hc, "close_pane", lambda p, *a, **k: None, raising=False)
    fleet_cli._INFLIGHT.update(sd=world.sd, wid="W1", pane="p1")
    assert fleet_cli._stopped_line(None, 0, "fleet spawn: x") == 3
    assert capsys.readouterr().out.endswith("; W1 left blocked\n")
    assert fleet_state.load(world.sd)["workers"]["W1"]["state"] == "blocked"


def _drop_record(sd, wid):
    with fleet_state.locked(sd):
        data = fleet_state.load(sd)
        data["workers"].pop(wid)
        fleet_state.save(sd, data)


def _gone_line(sd, tail):
    return (f"BLOCKED: fleet spawn: W1 has no record in {fleet_state.path(sd.resolve())} any more; another run may share or have replaced "
            f"this fleet file (#1311): run sl fleet status --plan {sd.resolve()}, then rerun the spawn{tail}\n")


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted prompt and close_pane calls need the in-process fake")
def test_record_gone_during_failed_start_still_closes_pane(world, monkeypatch, capsys):
    fleet_cli.main(["on"])
    capsys.readouterr()
    def prompt(*a, **k):
        _drop_record(world.sd, "W1")
        return "blocked"
    monkeypatch.setattr(world.fh, "prompt", prompt)
    assert fleet_cli.main(["spawn", "--plan", str(world.sd)]) == 3
    assert capsys.readouterr().out == _gone_line(world.sd, "; W1 pane closed")
    assert ("close_pane", "w6:p1") in world.fh.calls


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted prompt and close_pane calls need the in-process fake")
def test_record_gone_before_brief_send_closes_pane(world, monkeypatch, capsys):
    fleet_cli.main(["on"])
    brief = world.sd / "b.md"
    brief.write_text("do it\n")
    real = fleet_cli.spawn
    def spawn(*a, **k):
        w = real(*a, **k)
        capsys.readouterr()
        _drop_record(world.sd, w["id"])
        return w
    monkeypatch.setattr(fleet_cli, "spawn", spawn)
    assert fleet_cli.main(["spawn", "--plan", str(world.sd), "--brief", str(brief)]) == 3
    assert capsys.readouterr().out == _gone_line(world.sd, "; W1 pane closed")
    assert ("close_pane", "w6:p1") in world.fh.calls


# --- fleet_spawn_gone_1341 ------------------------------------------------------------------------------------------
# #1341: every spawn path registers its pane in fleet._INFLIGHT; a remote entry closes on its machine.

FAKE_ONLY_SPAWN_GONE = pytest.mark.skipif(REAL, reason="reads the in-process herdr fake's call list; the real herdr_client's --machine routing runs in test_herdr_client.py")


@pytest.fixture
def _clean():
    fleet_cli._INFLIGHT.clear()
    yield
    fleet_cli._INFLIGHT.clear()


@pytest.mark.usefixtures("_clean")
def test_inflight_replaces_the_whole_entry(world):
    fleet_cli.main(["on"])
    fleet_cli._inflight(world.sd, "W2", "p2")
    assert fleet_cli._INFLIGHT == {"sd": world.sd, "wid": "W2", "pane": "p2"}
    fleet_cli._inflight(world.sd, "W3", "w6:p1", machine="m1", project=Path("/p"))
    assert fleet_cli._INFLIGHT == {"sd": world.sd, "wid": "W3", "pane": "w6:p1", "machine": "m1", "project": "/p", "name": None}
    fleet_cli._inflight(world.sd, "W4", "p4")
    assert fleet_cli._INFLIGHT == {"sd": world.sd, "wid": "W4", "pane": "p4"}


def _calls(world):
    return world.fh.calls


@pytest.mark.usefixtures("_clean")
@FAKE_ONLY_SPAWN_GONE
def test_stopped_line_closes_remote_pane_on_its_machine_and_drops_tree(world, monkeypatch, capsys):
    fleet_cli.main(["on"])
    drops = []
    monkeypatch.setattr(fleet_remote_worker, "_drop", lambda *a: drops.append(a))
    fleet_cli._inflight(world.sd, "W9", "p9", machine="m1", project="/p", name="tree-W9-ab12")
    assert fleet_cli._stopped_line(None, 0, "fleet spawn: x") == 3
    assert capsys.readouterr().out == "BLOCKED: fleet spawn: x; W9 pane closed\n"
    calls = _calls(world)
    assert calls.index(("on", "m1")) < calls.index(("close_pane", "p9")) < calls.index(("off", "m1"))
    assert drops == [("m1", "/p", "tree-W9-ab12")]


@pytest.mark.usefixtures("_clean")
@FAKE_ONLY_SPAWN_GONE
def test_stopped_line_keeps_tree_of_recorded_remote_worker(world, monkeypatch, capsys):
    fleet_cli.main(["on"])
    drops = []
    monkeypatch.setattr(fleet_remote_worker, "_drop", lambda *a: drops.append(a))
    fleet_state.add_worker(world.sd, "W1", "p1", "claude1", "implementer", "sonnet")
    fleet_cli._inflight(world.sd, "W1", "p1", machine="m1", project="/p")
    assert fleet_cli._stopped_line(None, 0, "fleet spawn: x") == 3
    assert capsys.readouterr().out.endswith("; W1 left blocked\n")
    assert fleet_state.load(world.sd)["workers"]["W1"]["state"] == "blocked"
    calls = _calls(world)
    assert calls.index(("on", "m1")) < calls.index(("close_pane", "p1")) < calls.index(("off", "m1"))
    assert drops == []


@pytest.mark.usefixtures("_clean")
@FAKE_ONLY_SPAWN_GONE
def test_stopped_line_local_entry_never_calls_on(world, capsys):
    fleet_cli.main(["on"])
    fleet_state.add_worker(world.sd, "W1", "p1", "claude1", "implementer", "sonnet")
    fleet_cli._inflight(world.sd, "W1", "p1")
    assert fleet_cli._stopped_line(None, 0, "fleet spawn: x") == 3
    assert ("close_pane", "p1") in _calls(world)
    assert not [c for c in _calls(world) if c[0] == "on"]


@pytest.mark.usefixtures("_clean")
def test_placed_remote_gone_is_not_started_locally(world, monkeypatch, capsys):
    fleet_cli.main(["on"])
    brief = world.sd / "b.md"
    brief.write_text("do it\n")
    drops = []
    monkeypatch.setattr(fleet_remote_worker, "_drop", lambda *a: drops.append(a))
    monkeypatch.setattr(fleet_cli, "_placed", lambda *a, **k: "m1")
    def spawn(sd, plan, tier, project, **kw):
        assert kw.get("machine") == "m1", "a placed spawn must pass its machine"
        fleet_cli._inflight(sd, "W1", "p1", machine="m1", project="/p")
        raise fleet_state.Gone("W1", fleet_state.path(world.sd))
    monkeypatch.setattr(fleet_cli, "spawn", spawn)
    capsys.readouterr()
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(brief), "--plan", str(world.sd)]) == 3
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and out.startswith("BLOCKED: fleet spawn: W1 has no record in")
    assert out.endswith("; W1 pane closed\n")


@pytest.mark.usefixtures("_clean")
@FAKE_ONLY_SPAWN_GONE
def test_remote_brief_send_with_vanished_record_closes_its_pane(world, monkeypatch, capsys):
    fleet_cli.main(["on"])
    brief = world.sd / "b.md"
    brief.write_text("do it\n")
    drops = []
    monkeypatch.setattr(fleet_remote_worker, "_drop", lambda *a: drops.append(a))
    monkeypatch.setattr(fleet_cli, "spawn", lambda *a, **k: {"id": "W1", "pane_id": "p1", "machine": "m1", "project": "/p", "remote": {"name": "tree-W1-cd34"}})
    def boom(*a, **k): raise KeyError("W1")
    monkeypatch.setattr(fleet_io, "send_brief", boom)
    capsys.readouterr()
    assert fleet_cli.main(["spawn", "--role", "research", "--machine", "m1", "--brief", str(brief), "--plan", str(world.sd)]) == 3
    assert capsys.readouterr().out.endswith("; W1 pane closed\n")
    calls = _calls(world)
    assert calls.index(("on", "m1")) < calls.index(("close_pane", "p1")) < calls.index(("off", "m1"))
    assert [d[2] for d in drops] == ["tree-W1-cd34"]


@pytest.mark.usefixtures("_clean")
@FAKE_ONLY_SPAWN_GONE
def test_local_fallback_gone_closes_local_pane_not_on_the_failed_machine(world, monkeypatch, capsys):
    fleet_cli.main(["on"])
    brief = world.sd / "b.md"
    brief.write_text("do it\n")
    drops = []
    monkeypatch.setattr(fleet_remote_worker, "_drop", lambda *a: drops.append(a))
    monkeypatch.setattr(fleet_cli, "_placed", lambda *a, **k: "m1")
    def spawn(sd, plan, tier, project, **kw):
        if kw.get("machine"):
            raise SystemExit(3)
        fleet_cli._inflight(sd, "W1", "p1")
        return {"id": "W1", "pane_id": "p1"}
    monkeypatch.setattr(fleet_cli, "spawn", spawn)
    def boom(*a, **k): raise KeyError("W1")
    monkeypatch.setattr(fleet_io, "send_brief", boom)
    capsys.readouterr()
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(brief), "--plan", str(world.sd)]) == 3
    assert capsys.readouterr().out.endswith("; W1 pane closed\n")
    calls = _calls(world)
    assert ("close_pane", "p1") in calls
    assert not [c for c in calls if c[0] == "on"]
    assert drops == []


# --- fleet_spawn_held_line_1182 -------------------------------------------------------------------------------------

def _wire(monkeypatch, fail_ids=(), seen=None, capsys=None, hook=None):
    stub = fleet_remote_worker.spawn

    def spawn(sd, role, tier, project, label, *a, **k):
        w = stub(sd, role, tier, project, label, *a, **k)
        print(f"{w['id']} account=claude1 pane=p machine={label}")
        return w
    monkeypatch.setattr(fleet_remote_worker, "spawn", spawn)

    def send(sd, wid, b, label="", **k):
        if seen is not None:
            got = capsys.readouterr().out
            print(got, end="")
            seen.append("W1 account=claude1 pane=p machine=box" in got)
        if hook:
            hook(sd)
        if wid in fail_ids:
            print(f"{wid} remote send chatter")
            raise fleet_cli.hc.HerdrError("account_signed_out", "the account claude1 is not signed in on box; run /login for it there")
        print(f"{wid} {label or 'b'} sent")
    monkeypatch.setattr(fleet_io, "send_brief", send)


def _lines(capsys):
    return capsys.readouterr().out.splitlines()


def test_signed_out_send_drops_remote_worker_line(pl, capsys, monkeypatch):
    _wire(monkeypatch, {"W1"})
    monkeypatch.setattr(fleet_io, "stop", lambda sd, ids=None, **k: None)
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    out = _lines(capsys)
    assert not [x for x in out if x.startswith("W1 ")]
    assert "W2 local" in out
    pi = [i for i, x in enumerate(out) if x.startswith("placement:")]
    assert len(pi) == 1 and out.index("W2 b sent") > pi[0]


def test_placed_send_ok_prints_held_line_before_sent(pl, capsys, monkeypatch):
    seen = []
    _wire(monkeypatch, seen=seen, capsys=capsys)
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert seen == [False]
    out = _lines(capsys)
    held, sent = "W1 account=claude1 pane=p machine=box", "W1 b sent"
    assert out.count(held) == 1 and out.count(sent) == 1 and out.index(held) < out.index(sent)


def test_forced_machine_prints_worker_line_at_once(pl, capsys, monkeypatch):
    seen = []
    _wire(monkeypatch, seen=seen, capsys=capsys)
    assert fleet_cli.main(["spawn", "--machine", "box", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert seen == [True]
    out = _lines(capsys)
    held = "W1 account=claude1 pane=p machine=box"
    assert out.count(held) == 1 and out.index(held) < out.index("W1 b sent")


def test_unplaced_spawn_unchanged(pl, capsys, monkeypatch):
    _wire(monkeypatch)
    pl.pick = None
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    out = _lines(capsys)
    assert "W1 local" in out and "W1 b sent" in out and not [x for x in out if x.startswith("placement:")]


def test_gone_record_prints_no_worker_line(pl, capsys, monkeypatch):
    def vanish(sd):
        d = fleet_cli.fs.load(sd)
        d["workers"].pop("W1", None)
        fleet_cli.fs.save(sd, d)
        raise fleet_cli.hc.HerdrError("timeout", "timed out")
    _wire(monkeypatch, hook=vanish)
    wired = fleet_remote_worker.spawn
    monkeypatch.setattr(fleet_remote_worker, "spawn", lambda *a, **k: {**wired(*a, **k), "pane_id": "p"})
    calls = []
    monkeypatch.setattr(fleet_panes, "_inflight", lambda sd, wid, pane, **k: calls.append((wid, pane)))
    rc = fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)])
    out = capsys.readouterr()
    assert rc == 3
    assert calls == [("W1", "p")]
    assert "KeyError" not in out.out + out.err
    assert "W1" in out.out and "another run may share or have replaced this fleet file" in out.out
    assert not [x for x in out.out.splitlines() if x.startswith("W1 account=")]


def test_unexpected_send_error_still_prints_held_line(pl, capsys, monkeypatch):
    def boom(sd):
        raise RuntimeError("boom")
    _wire(monkeypatch, hook=boom)
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 3
    assert "W1 account=claude1 pane=p machine=box" in _lines(capsys)


# --- fleet_spawn_lead_906 -------------------------------------------------------------------------------------------

REFUSE = "error: --role lead takes no --tier, --machine, --for-dispatch, --for-review, --package or --note"


@pytest.fixture
def env(tmp_path, monkeypatch):
    for v in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(v, raising=False)
    a, b = tmp_path / "a", tmp_path / "b"
    (a / ".git").mkdir(parents=True)
    (a / ".superlite").mkdir()
    (b / ".git").mkdir(parents=True)
    (b / "docs" / "plans").mkdir(parents=True)
    p = b / "docs" / "plans" / "p.md"
    p.write_text("# plan\n")
    fleet_state.save(a / ".superlite", {**fleet_state.default(), "on": True})
    monkeypatch.chdir(a)
    calls = []
    def fake(sd, plan, brief=None, label="", over=False, machine_wait=100.0):
        calls.append((sd, plan, brief, label, over, machine_wait))
        return fake.ret
    fake.ret = (0, "W3")
    monkeypatch.setattr(fleet_lead, "start_plan_lead", fake, raising=False)
    monkeypatch.setattr(fleet_panes, "agent_gone", lambda *x, **k: False)
    return a, b, p, calls, fake


def test_lead_spawn_routes_to_start_plan_lead(env):
    a, b, p, calls, _ = env
    assert fleet_cli.main(["spawn", "--role", "lead", "--plan", str(p)]) == 0
    assert calls == [((a / ".superlite").resolve(), str(p), None, "", False, 100.0)]


def test_lead_spawn_does_not_follow_into_plan(env, monkeypatch):
    a, b, p, calls, _ = env
    seen = []
    monkeypatch.setattr(fleet_cli, "_follow", lambda plan, named=False: seen.append(plan))
    assert fleet_cli.main(["spawn", "--role", "lead", "--plan", str(p)]) == 0
    assert seen == [None]
    assert not (b / ".superlite" / "fleet.json").exists()


def test_lead_spawn_plan_without_run_state_is_not_refused(env, capsys):
    a, b, p, calls, _ = env
    assert not (b / ".superlite").exists()
    fleet_cli.main(["spawn", "--role", "lead", "--plan", str(p)])
    assert "no run state" not in capsys.readouterr().err
    assert len(calls) == 1


@pytest.mark.parametrize("flags", [["--tier", "opus"], ["--machine", "m"], ["--for-dispatch"], ["--for-review", "T1"],
                                   ["--package", "X"], ["--note", "f"]])
def test_lead_spawn_refuses_flags(env, capsys, flags):
    a, b, p, calls, _ = env
    assert fleet_cli.main(["spawn", "--role", "lead", "--plan", str(p), *flags]) == 2
    assert REFUSE in capsys.readouterr().err
    assert calls == []


def test_lead_spawn_refuses_missing_plan(env, capsys):
    a, b, p, calls, _ = env
    assert fleet_cli.main(["spawn", "--role", "lead"]) == 2
    assert "error: --role lead needs --plan P (the lead's plan; with --brief F any path inside its worktree)" in capsys.readouterr().err
    assert calls == []


def test_lead_spawn_fleet_off_hint(env, capsys):
    a, b, p, calls, _ = env
    fleet_state.save(a / ".superlite", {**fleet_state.default(), "on": False})
    assert fleet_cli.main(["spawn", "--role", "lead", "--plan", str(p)]) == 3
    out = capsys.readouterr().out
    assert f"BLOCKED: fleet is off in {(a / '.superlite').resolve()}; run sl fleet on first" in out
    assert "--plan" not in out.split("run sl fleet on")[1].split("first")[0]
    assert calls == []


def test_lead_spawn_wait(env, monkeypatch):
    a, b, p, calls, _ = env
    got = []
    monkeypatch.setattr(fleet_io, "wait", lambda sd, ids, tmo: got.append((sd, ids, tmo)) or 0)
    assert fleet_cli.main(["spawn", "--role", "lead", "--plan", str(p), "--wait"]) == 0
    assert got == [((a / ".superlite").resolve(), ["W3"], 540000)]
    got.clear()
    assert fleet_cli.main(["spawn", "--role", "lead", "--plan", str(p), "--wait", "--timeout", "9m"]) == 0
    assert got[0][2] == 540000


def test_lead_spawn_timeout_needs_wait(env, capsys):
    a, b, p, calls, _ = env
    assert fleet_cli.main(["spawn", "--role", "lead", "--plan", str(p), "--timeout", "9m"]) == 2
    assert "--timeout needs --wait" in capsys.readouterr().err


def test_lead_spawn_exit_passes(env, monkeypatch):
    a, b, p, calls, fake = env
    fake.ret = (3, None)
    called = []
    monkeypatch.setattr(fleet_io, "wait", lambda *x: called.append(x) or 0)
    assert fleet_cli.main(["spawn", "--role", "lead", "--plan", str(p), "--wait"]) == 3
    assert called == []


def test_status_prints_lead_progress(env, monkeypatch, capsys):
    a, b, p, calls, _ = env
    fleet_state.save(a / ".superlite", {**fleet_state.default(), "on": True, "workers": {
        "W1": {"name": "sl-l", "role": "lead", "state": "busy", "lead_sd": str(b / ".superlite"), "pane_id": "p"},
        "W2": {"name": "sl-i", "state": "busy", "pane_id": "q"}}})
    line = "lead W1 x: plan: none yet; workers busy 0; question: none"
    monkeypatch.setattr(fleet_lead_view, "lead_progress", lambda wid, w, full=False: line if wid == "W1" else None, raising=False)
    monkeypatch.setattr(fleet_waits, "suffixes", lambda sd, ws: {})
    assert fleet_cli.main(["status"]) == 0
    lines = capsys.readouterr().out.splitlines()
    i = next(n for n, l in enumerate(lines) if l.startswith("W1 "))
    assert lines[i + 1] == line or (lines[i + 1].startswith("W2 ") and line in lines[i + 2:])


# --- fleet_spawn_mcp_576 --------------------------------------------------------------------------------------------

LEAN = ["--strict-mcp-config", "--no-chrome", "--disable-slash-commands"]
DENY = ["Artifact", "ArtifactComments", "ArtifactData", "ListAgents", "ReadNotifications", "ReportFindings"]


def _docs_project(world):
    (world.sd / "test-cmd.json").write_text(json.dumps({"test": "pytest", "mcp": ["docs"]}))
    (world.proj / ".mcp.json").write_text(json.dumps({"mcpServers": {"docs": {"command": "npx", "args": ["-y", "docs-mcp"]}}}))


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_lean_argv_mcp_config_and_deny():
    out = fleet.lean_argv(["--agent", "x", "--disallowedTools", "AskUserQuestion"], "/s/fleet/mcp-a.json", ["mcp__xcode__XcodeOpenWorkspace"])
    assert out == ["--agent", "x", "--strict-mcp-config", "--mcp-config", "/s/fleet/mcp-a.json", "--no-chrome", "--disable-slash-commands",
                   "--disallowedTools", "AskUserQuestion", *DENY, "mcp__xcode__XcodeOpenWorkspace"]


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_lean_argv_without_mcp_is_as_today():
    assert fleet.lean_argv(["--agent", "x"]) == ["--agent", "x", *LEAN, "--disallowedTools", *DENY]


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_lean_argv_mcp_idempotent():
    a, p, d = ["--agent", "x", "--disallowedTools", "AskUserQuestion"], "/s/fleet/mcp-a.json", ["mcp__xcode__XcodeOpenWorkspace", "mcp__xcode__XcodeCloseWorkspace"]
    once = fleet.lean_argv(a, p, d)
    assert fleet.lean_argv(once, p, d) == once
    assert once.count("--mcp-config") == 1 and once.count("mcp__xcode__XcodeOpenWorkspace") == 1


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_claude_json():
    assert fleet.claude_json("/u/.claude-account3", {"HOME": "/u"}) == Path("/u/.claude-account3/.claude.json")
    assert fleet.claude_json("/u/.claude", {"HOME": "/u"}) == Path("/u/.claude.json")


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_implementer_gets_the_file(world, capsys):
    _docs_project(world)
    fleet.main(["on"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    argv = _argv(world)
    assert argv.count("--mcp-config") == 1
    path = Path(argv[argv.index("--mcp-config") + 1])
    assert path.parent == world.sd / "fleet" and path.name.startswith("mcp-")
    assert list(json.loads(path.read_text())["mcpServers"]) == ["docs"]
    assert any(l.endswith(" mcp=docs") for l in capsys.readouterr().out.splitlines())


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_research_spawn_stays_lean(world):
    _docs_project(world)
    fleet.main(["on"])
    fleet.spawn(world.sd, world.plan, None, world.proj, role="research")
    argv = _argv(world)
    assert "--mcp-config" not in argv and "--append-system-prompt" not in argv
    assert [a for a in argv if a in LEAN] == LEAN


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_failed_check_left_out(world, monkeypatch, capsys):
    _docs_project(world)
    monkeypatch.setattr(mcp_check, "check", lambda *a, **k: "did not answer tools/list in 15 s")
    fleet.main(["on"])
    r = fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert r["id"] == "W1"
    assert "W1 mcp: docs left out: did not answer tools/list in 15 s" in capsys.readouterr().err
    assert "--mcp-config" not in _argv(world)


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_lookup_error_keeps_worker_lean(world, monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError("bad")
    monkeypatch.setattr(fleet_mcp, "servers", boom)
    fleet.main(["on"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert "W1 mcp: none: bad" in capsys.readouterr().err
    assert "--mcp-config" not in _argv(world)


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_xcode_kept_adds_deny_and_note(world, monkeypatch):
    monkeypatch.setattr(fleet_mcp, "servers", lambda *a, **k: ({"xcode": fleet_mcp.XCODE}, []))
    fleet.main(["on"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    argv = _argv(world)
    for n in fleet_mcp.XCODE_DENY:
        assert n in argv[argv.index("--disallowedTools"):]
    assert argv[argv.index("--append-system-prompt") + 1] == fleet_mcp.usage_note(["xcode"], world.proj)


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_lean_project_argv_unchanged(world, capsys):
    fleet.main(["on"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    argv = _argv(world)
    assert "--mcp-config" not in argv and "--append-system-prompt" not in argv
    assert " mcp=" not in capsys.readouterr().out


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_restore_replays_the_file(world):
    _docs_project(world)
    fleet.main(["on"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    rec = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    argv = rec["launch"]["argv"]
    assert argv == _argv(world)
    assert Path(argv[argv.index("--mcp-config") + 1]).is_file()
    assert rec["mcp"] == ["docs"]


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_write_config_error_keeps_worker_lean(world, monkeypatch, capsys):
    _docs_project(world)

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(fleet_mcp, "write_config", boom)
    fleet.main(["on"])
    r = fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert r["id"] == "W1"
    assert "W1 mcp: none: disk full" in capsys.readouterr().err
    argv = _argv(world)
    assert "--mcp-config" not in argv and "--append-system-prompt" not in argv


# --- fleet_spawn_research_reads_1158 --------------------------------------------------------------------------------
# fleet spawn: a research worker on this machine may name outside paths; a remote one keeps the #1015 refusal (#1158).

LINE = "placement: research worker stays local: its brief names paths outside the project that only this machine has (#1158)"


def _brief_spawn_research_reads(world, tmp_path, text=None):
    other = tmp_path / "other"; other.mkdir(exist_ok=True); (other / "spec.md").write_text("s")
    b = world.sd / "briefs" / "R1.md"; b.parent.mkdir(exist_ok=True)
    b.write_text(text if text is not None else f"Read {other}/spec.md.\n")
    return b, other


def _stub(monkeypatch, spawned):
    monkeypatch.setattr(fleet_cli, "spawn", lambda *a, **k: spawned.append(k) or {"id": "W1"})
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)


def test_spawn_local_research_naming_outside_path_starts(world, tmp_path, monkeypatch):
    fleet_cli.main(["on"])
    b, _ = _brief_spawn_research_reads(world, tmp_path)
    spawned = []
    _stub(monkeypatch, spawned)
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(b), "--plan", str(world.sd)]) == 0
    assert len(spawned) == 1 and not spawned[0].get("machine")


def test_spawn_pins_research_local(world, tmp_path, monkeypatch, capsys):
    fleet_cli.main(["on"])
    b, _ = _brief_spawn_research_reads(world, tmp_path)
    spawned = []
    _stub(monkeypatch, spawned)
    monkeypatch.setattr(fleet_placement, "enabled", lambda sd: True)
    monkeypatch.setattr(fleet_cli, "_placed", lambda *a, **k: pytest.fail("placement asked"))
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(b), "--plan", str(world.sd)]) == 0
    assert LINE in capsys.readouterr().err
    monkeypatch.setattr(fleet_placement, "enabled", lambda sd: False)
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(b), "--plan", str(world.sd)]) == 0
    assert LINE not in capsys.readouterr().err


def test_spawn_research_brief_without_outside_path_is_placed(world, tmp_path, monkeypatch):
    fleet_cli.main(["on"])
    b, _ = _brief_spawn_research_reads(world, tmp_path, "Answer the question.\n")
    _stub(monkeypatch, [])
    asked = []
    monkeypatch.setattr(fleet_cli, "_placed", lambda *a, **k: asked.append(1))
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(b), "--plan", str(world.sd)]) == 0
    assert asked


def test_spawn_research_on_remote_machine_still_refused(world, tmp_path, monkeypatch, capsys):
    fleet_cli.main(["on"])
    b, other = _brief_spawn_research_reads(world, tmp_path)
    spawned = []
    _stub(monkeypatch, spawned)
    monkeypatch.setattr(fleet_placement, "machine_refusal", lambda *a, **k: None)
    assert fleet_cli.main(["spawn", "--role", "research", "--machine", "mxn", "--brief", str(b), "--plan", str(world.sd)]) == 2
    assert f"{other}/spec.md; a worker cannot read them" in capsys.readouterr().err
    assert not spawned


def test_spawn_implementer_still_refused(world, tmp_path, monkeypatch, capsys):
    fleet_cli.main(["on"])
    b, other = _brief_spawn_research_reads(world, tmp_path)
    spawned = []
    _stub(monkeypatch, spawned)
    assert fleet_cli.main(["spawn", "--role", "implementer", "--brief", str(b), "--plan", str(world.sd)]) == 2
    assert f"{other}/spec.md; a worker cannot read them" in capsys.readouterr().err
    assert not spawned


def test_docs_name_1158():
    root = SCRIPTS.parents[2]
    for rel in ("docs/fleet.md", "docs/tools.md", "skills/subagent-driven-development/fleet.md"):
        assert "#1158" in (root / rel).read_text(encoding="utf-8"), rel
    assert "#1158" in fleet_cli.__doc__


# --- fleet_spawn_shell_retry ----------------------------------------------------------------------------------------
# #295: `fleet spawn` retries once, after a pause, a pane that is not a shell yet (a freed pane after an evict).

@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_spawn_retries_once_after_a_pause(world, pauses):
    fleet_cli.main(["on"]); script(world, {1: ("agent_start_failed", MSG)})
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1"
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "ready"
    assert len(starts(world)) == 2 and pauses == [fleet_cli.SHELL_PAUSE_S]
    assert [c for c in world.fh.calls if c[0] == "split_pane" or c[0] == "create_workspace"].__len__() <= 1


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_second_shell_failure_blocks(world, pauses, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    script(world, {n: ("agent_start_failed", MSG) for n in (1, 2, 3, 4)})
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3
    line = capsys.readouterr().out.splitlines()[0]
    assert line.startswith("BLOCKED: W2 account ") and line.endswith(f"startup: {MSG}; retried once; retried in a fresh pane after W1")
    assert len(starts(world)) == 4 and len(pauses) == 2
    assert any(c[0] == "close_pane" for c in world.fh.calls)


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_other_startup_errors_are_not_retried(world, pauses, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    world.fh.start_error = "agent_not_ready"; world.fh.screen = "Select login method\n"
    with pytest.raises(SystemExit):
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    out = capsys.readouterr().out
    assert out.startswith("BLOCKED: ") and "retried once" not in out
    assert len(starts(world)) == 1 and pauses == []


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_retry_then_trust_dialog(world, pauses):
    fleet_cli.main(["on"]); world.fh.screen = f"{fleet_cli.TRUST}\nREADY\n"
    script(world, {1: ("agent_start_failed", MSG), 2: ("agent_not_ready", "blocked during startup")})
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1"
    assert ("send_keys", fleet_cli.fs.agent_name(world.sd, "W1"), ["Down", "Enter"]) in world.fh.calls
    assert len(starts(world)) == 2 and len(pauses) == 1


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_for_dispatch_names_the_rerun(dwld, pauses, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    script(dwld, {n: ("agent_start_failed", MSG) for n in (1, 2, 3, 4)})
    dwld.lines = [("T2", FRESH), ("T3", FRESH)]
    assert _go(dwld) == 3
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("BLOCKED: T2 not sent (") and out[0].endswith("is not an available shell; retried once; retried in a fresh pane after W1; rerun sl fleet spawn --for-dispatch)")
    assert out[1:] == ["W3 T3 sent"]


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_for_dispatch_retry_success_sends(dwld, pauses, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    script(dwld, {1: ("agent_start_failed", MSG)})
    dwld.lines = [("T2", FRESH)]
    assert _go(dwld) == 0
    assert capsys.readouterr().out.splitlines() == ["W1 T2 sent"]


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted start failures need the in-process fake")
def test_pause_defaults(monkeypatch):
    assert fleet_cli.SHELL_PAUSE_S == 3.0
    seen = []
    monkeypatch.setattr(fleet_panes, "time", types.SimpleNamespace(sleep=seen.append))
    fleet_panes._pause(1.5)
    assert seen == [1.5]


# --- fleet_spawn_stopped_783 ----------------------------------------------------------------------------------------
# #783: `fleet spawn` cut short by a signal or an error ends with one BLOCKED line and leaves no worker in `starting`.

SIGS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)


def data(w):
    return json.loads((w.sd / "fleet.json").read_text())


def term_in_start(w):
    orig = w.fh.start_agent
    def start(name, pane_id, argv, timeout_ms=90000):
        os.kill(os.getpid(), signal.SIGTERM)
        return orig(name, pane_id, argv, timeout_ms)
    w.fh.start_agent = start


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted signals need the in-process fake")
def test_sigterm_during_start_blocks_and_closes_worker(world, capsys):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"]); capsys.readouterr()
    term_in_start(world)
    assert fleet_cli.main(["spawn", "--role", "fixer", "--plan", str(world.sd)]) == 3
    last = capsys.readouterr().out.splitlines()[-1]
    assert last.startswith("BLOCKED: fleet spawn stopped by SIGTERM after ") and "W1 left blocked" in last
    w1 = data(world)["workers"]["W1"]
    assert w1["state"] == "blocked"
    assert ("close_pane", w1["pane_id"]) in world.fh.calls


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted signals need the in-process fake")
def test_sigterm_in_machine_gate_blocks(world, monkeypatch, capsys):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"]); capsys.readouterr()
    def gate(*a, **k):
        os.kill(os.getpid(), signal.SIGTERM)
    monkeypatch.setattr(fleet_cli.ml, "gate", gate)
    assert fleet_cli.main(["spawn", "--plan", str(world.sd)]) == 3
    last = capsys.readouterr().out.splitlines()[-1]
    assert last.startswith("BLOCKED: fleet spawn stopped by SIGTERM after ")
    assert "left blocked" not in last and "W1" not in last


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted signals need the in-process fake")
def test_unexpected_error_blocks(world, monkeypatch, capsys):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"]); capsys.readouterr()
    def boom(sd):
        raise RuntimeError("boom")
    monkeypatch.setattr(fleet_cli.fs, "next_id", boom)
    assert fleet_cli.main(["spawn", "--plan", str(world.sd)]) == 3
    cap = capsys.readouterr()
    assert cap.out.splitlines()[-1] == "BLOCKED: fleet spawn: RuntimeError: boom"
    assert "Traceback" in cap.err


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted signals need the in-process fake")
def test_for_dispatch_sigterm_blocks(dwld, capsys):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"]); capsys.readouterr()
    term_in_start(dwld)
    dwld.lines = [("T2", FRESH)]
    assert fleet_cli.main(["spawn", "--for-dispatch", "--plan", str(dwld.tasks_plan)]) == 3
    last = capsys.readouterr().out.splitlines()[-1]
    assert last.startswith("BLOCKED: fleet spawn stopped by SIGTERM after ") and "W1 left blocked" in last
    assert data(dwld)["workers"]["W1"]["state"] == "blocked"


@pytest.mark.skipif(REAL_SPAWN_ACCOUNT_RETRY, reason="scripted signals need the in-process fake")
def test_handlers_restored(world, capsys):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"]); capsys.readouterr()
    before = [signal.getsignal(s) for s in SIGS]
    assert fleet_cli.main(["spawn", "--plan", str(world.sd)]) == 0
    assert [signal.getsignal(s) for s in SIGS] == before
    term_in_start(world)
    assert fleet_cli.main(["spawn", "--plan", str(world.sd)]) == 3
    assert [signal.getsignal(s) for s in SIGS] == before
