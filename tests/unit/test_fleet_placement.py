"""Fleet placement, capacity, usage and signed-out accounts."""
import json
import os
import pytest
import re
import subprocess
import time
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from _fixtures import FIXTURES
from helpers import ROOT, SCRIPTS
from helpers.fleet import (
    acc, DIRS, ERR, FakeHerdr, fleet, fleet_io_world, io, REAL, REAL_READ_USAGE, remember, unreadable, usage, world,
)

from unit.fleet_support import (
    _cmd, _fail_send, _three_accounts, _two_boxes, setup as brief_at, disp, env, env_placement_signed_out,
    git_placement_ignored as git, GIT_ENV, LINE, pl, READY, READY_PLACEMENT_SIGNED_OUT, ROOM, setup, two, WHY,
    workers,
)
from unit.reporting_support import fake

from superlite.backends import herdr as herdr_client
from superlite.backlog import brief as backlog_brief
from superlite.core import accounts, machine_load
from superlite.fleet import (
    cli as fleet_cli, io as fleet_io, lead as fleet_lead, panes as fleet_panes, placement as fleet_placement,
    remote as fleet_remote, remote_account as fleet_remote_account, remote_shell as fleet_remote_shell,
    remote_worker as fleet_remote_worker, roles as fleet_roles, state as fleet_state,
)
from superlite.gitops import trees
from datetime import date, datetime, timedelta, timezone


# --- fleet_account_weekly_761 ---------------------------------------------------------------------------------------

def _setup(tmp_path, monkeypatch, usage, entries=("a1", "a2"), workers=None, cap=90):
    home = tmp_path / "home"; home.mkdir()
    if cap is not None:
        (home / "machine.json").write_text(json.dumps({"lead_weekly_max": cap}))
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    sd = tmp_path / "sd"; sd.mkdir()
    ws = {f"W{i}": {"account": a, "state": "busy"} for i, a in enumerate(workers or [], 1)}
    (sd / "fleet.json").write_text(json.dumps({"accounts": list(entries), "workers": ws}))
    listing = {"accounts": [{"name": n, "dir": f"/u/.{n}"} for n in ("a1", "a2")]}
    monkeypatch.setattr(fleet_cli.ac, "read_usage", lambda env=None: {"accounts": usage})
    monkeypatch.setattr(fleet_cli.ac, "read_listing", lambda env=None: listing)
    monkeypatch.setattr(fleet_cli.hc, "agents", lambda: [])
    return sd


def _pick(sd, **kw):
    return fleet_cli.choose_account(sd, None, {"HOME": "/u"}, **kw)[0]


def test_lead_pick_skips_over_weekly_max(tmp_path, monkeypatch):
    sd = _setup(tmp_path, monkeypatch, [acc("a1", 1, weekly_all=95), acc("a2", 2, weekly_all=40)], workers=["a2"])
    assert _pick(sd, lead=True) == "a2"
    assert _pick(sd, lead=False) == "a1"


def test_lead_role_env_gates_worker_pick(tmp_path, monkeypatch):
    sd = _setup(tmp_path, monkeypatch, [acc("a1", 1, weekly_all=95), acc("a2", 2, weekly_all=40)], workers=["a2"])
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "lead")
    assert _pick(sd, lead=False) == "a2"


def test_at_limit_counts_as_over(tmp_path, monkeypatch):
    sd = _setup(tmp_path, monkeypatch, [acc("a1", 1, weekly_all=90), acc("a2", 2, weekly_all=40)], workers=["a2"])
    assert _pick(sd, lead=True) == "a2"


def test_all_over_falls_back(tmp_path, monkeypatch, capsys):
    sd = _setup(tmp_path, monkeypatch, [acc("a1", 1, weekly_all=95), acc("a2", 2, weekly_all=92)], workers=["a2"])  # a2 holds a worker: the plain pick is a1
    assert _pick(sd, lead=True) == "a1"
    assert "a1: weekly_all 95% >= lead_weekly_max 90%; no account under it" in capsys.readouterr().err


def test_unknown_entry_before_over_limit(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg"
    sd = _setup(tmp_path, monkeypatch, [acc("a1", 1, weekly_all=95)], entries=("a1", str(cfg)))
    assert _pick(sd, lead=True) == "cfg"


def test_no_weekly_max_plain_pick(tmp_path, monkeypatch):
    sd = _setup(tmp_path, monkeypatch, [acc("a1", 1, weekly_all=95), acc("a2", 2, weekly_all=40)], workers=["a2"], cap=None)
    assert _pick(sd, lead=True) == "a1"


def test_retry_account_passes_lead(tmp_path, monkeypatch):
    calls = []
    def fake(sd, model, env, avoid=None, lead=False):
        calls.append(lead)
        raise SystemExit(3)
    monkeypatch.setattr(fleet_panes, "choose_account", fake)
    with pytest.raises(SystemExit):
        fleet_cli._retry_account(tmp_path, None, {}, "a1", lead=True)
    assert calls == [True, True]


def test_spawn_lead_asks_lead_pick(tmp_path, monkeypatch):
    seen = []
    def fake(*a, **kw):
        seen.append(kw)
        raise SystemExit(3)
    monkeypatch.setattr(fleet_panes, "choose_account", fake)
    rc = {"lead": {"model": "opus"}}
    with pytest.raises(SystemExit):
        fleet_lead._spawn_lead(tmp_path / "sd", tmp_path / "wt", "opus", {}, None, rc)
    assert seen and seen[0].get("lead") is True


# --- fleet_capacity -------------------------------------------------------------------------------------------------

def _rows(*names):
    return [{"name": n, "agent_status": "working", "cwd": "/u/x", "pane_id": f"w9:p{i}"} for i, n in enumerate(names, 1)]


def _name(world, wid):
    return json.loads((world.sd / "fleet.json").read_text())["workers"][wid]["name"]


def _kinds(world):
    return [c[0] for c in world.fh.calls]


@pytest.mark.skipif(REAL, reason="call order is read from the in-process fake")
def test_fifth_worker_opens_a_tab(world):
    fleet.main(["on"])
    for _ in range(5): fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    k = _kinds(world)
    assert (k.count("create_workspace"), k.count("split_pane"), k.count("create_tab")) == (1, 3, 1)
    assert [w["state"] for w in json.loads((world.sd / "fleet.json").read_text())["workers"].values()] == ["ready"] * 5


@pytest.mark.skipif(REAL, reason="call order is read from the in-process fake")
def test_eight_workers_fill_two_tabs(world):
    fleet.main(["on"])
    for _ in range(8): fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    k = _kinds(world)
    assert (k.count("create_workspace"), k.count("split_pane"), k.count("create_tab")) == (1, 6, 1)


@pytest.mark.skipif(REAL, reason="scripted layout needs the in-process fake")
def test_short_panes_open_a_tab(world):
    fleet.main(["on"]); fleet.spawn(world.sd, world.plan, "sonnet", world.proj); w2 = fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    world.fh.layout = [{"pane_id": "w6:p1", "rows": 30, "cols": 73}, {"pane_id": w2["pane_id"], "rows": 30, "cols": 73}]
    w3 = fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert _kinds(world).count("create_tab") == 1 and w3["pane_id"] not in ("w6:p1", w2["pane_id"])


@pytest.mark.skipif(REAL, reason="scripted screen needs the in-process fake")
def test_no_ready_names_the_pane_size(world, capsys):
    fleet.main(["on"]); world.fh.screen = "something else\n"; world.fh.layout = [{"pane_id": "w6:p1", "rows": 14, "cols": 47}]
    with pytest.raises(SystemExit) as e: fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3 and "BLOCKED: W1 no READY (pane 14 rows, 47 cols)" in capsys.readouterr().out


@pytest.mark.skipif(REAL, reason="scripted failure needs the in-process fake")
def test_stalled_prime_is_resent_once(world):
    fleet.main(["on"]); orig, seen = world.fh.prompt, []
    def flaky(n, t, u, ms):
        seen.append(t)
        if len(seen) == 1: raise world.fh.HerdrError("agent_prompt_stalled", "no working state within 5000 ms")
        return orig(n, t, u, ms)
    world.fh.prompt = flaky
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1" and len(seen) == 2 and seen[0] == seen[1]


@pytest.mark.skipif(REAL, reason="scripted failure needs the in-process fake")
def test_second_stall_blocks_and_other_errors_are_not_resent(world, capsys):
    fleet.main(["on"]); seen = []
    def stalled(n, t, u, ms): seen.append(t); raise world.fh.HerdrError("agent_prompt_stalled", "stalled")
    world.fh.prompt = stalled
    with pytest.raises(SystemExit) as e: fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3 and len(seen) == 4 and "agent_prompt_stalled" in capsys.readouterr().out
    def gone(n, t, u, ms): seen.append(t); raise world.fh.HerdrError("agent_not_found", "gone")
    world.fh.prompt = gone; seen.clear()
    with pytest.raises(SystemExit): fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert len(seen) == 1


@pytest.mark.skipif(REAL, reason="scripted agent list needs the in-process fake")
def test_spawn_avoids_accounts_busy_in_other_sessions(world, monkeypatch):
    """Spike S1: a lead's W1 landed on claude3, the lead's own account and the one with the lowest weekly use."""
    usage = {"accounts": [acc("claude1", 1, weekly_all=70), acc("claude2", 2, weekly_all=32), acc("claude3", 3, weekly_all=13)]}
    listing = {"accounts": [{"name": f"claude{i}", "dir": f"/u/.claude-account{i}"} for i in (1, 2, 3)]}
    monkeypatch.setattr(fleet.ac, "read_usage", lambda env=None: usage); monkeypatch.setattr(fleet.ac, "read_listing", lambda env=None: listing)
    for name in ("sl-main-1a2b-w2", "sl-dashmax-3c4d-w31"):  # the lead itself and a worker of another session, both on claude3
        fleet.fs.register_agent(name, "claude3")
    world.fh.agent_rows = _rows("sl-main-1a2b-w2", "sl-dashmax-3c4d-w31", "sl-old-9e9e-w1")
    fleet.main(["on"])
    assert [fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] for _ in range(2)] == ["claude2", "claude1"]


@pytest.mark.skipif(REAL, reason="scripted agent list needs the in-process fake")
def test_agent_list_error_counts_this_run_only(world, monkeypatch):
    _three_accounts(world, monkeypatch); fleet.fs.register_agent("sl-other-5e6f-w1", "claude1")
    def boom(): raise world.fh.HerdrError("timeout", "herdr agent list timed out")
    world.fh.agents = boom
    fleet.main(["on"])
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude1"


def test_spawn_registers_its_worker_machine_wide(world):
    fleet.main(["on"]); r = fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert fleet.fs.live_by_account(_rows(_name(world, r["id"])), set()) == {"claude3": 1}


def test_capped_current_account_is_refused(world, monkeypatch, capsys):
    monkeypatch.setattr(fleet.ac, "read_usage", lambda env=None: {"accounts": [acc("claude1", 1, session=95, weekly_all=10)]})
    fleet.main(["on", "--accounts", "current"])
    with pytest.raises(SystemExit) as e:
        fleet.spawn(world.sd, world.plan, "sonnet", world.proj, env={"HOME": "/u", "CLAUDE_CONFIG_DIR": "/u/.claude-account1"})
    out = capsys.readouterr().out
    assert e.value.code == 3 and "BLOCKED: no account with headroom" in out and "current: 5-hour 95%" in out


def test_current_with_headroom_registers_its_claude_profile_name(world):
    fleet.main(["on", "--accounts", "current"])
    r = fleet.spawn(world.sd, world.plan, "sonnet", world.proj, env={"HOME": "/u", "CLAUDE_CONFIG_DIR": "/u/.claude-account1"})
    assert r["account"] == "current" and fleet.fs.live_by_account(_rows(_name(world, r["id"])), set()) == {"claude1": 1}


def test_agent_name_is_the_readable_run_name(world):
    fleet.main(["on"]); r = fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert _name(world, r["id"]) == "sl-proj-main-w1"


def test_fleet_docs_name_capacity_and_hard_stop():
    skill = (ROOT / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")
    docs = (ROOT / "docs" / "fleet.md").read_text(encoding="utf-8")
    for text in (skill, docs):
        assert "report BLOCKED" in text and "never fall back to in-process" in text and "sl-<repo>-<worktree>-w" in text
    assert "one taskgraph plan in one checkout" in skill and "in addition" in skill
    assert "4 panes" in docs and "20 rows" in docs and "fleet/agents" in docs and "different names" not in docs


# --- fleet_capacity_helpers -----------------------------------------------------------------------------------------

LISTING = {"accounts": [{"name": "claude1", "dir": "/u/.claude-account1"}, {"name": "claude3", "dir": "/u/.claude-account3"}]}


def pane(i, rows, cols=73):
    return {"pane_id": f"w6:p{i}", "rows": rows, "cols": cols}


def row(name, i=1):
    return {"name": name, "agent_status": "working", "cwd": "/u/x", "pane_id": f"w9:p{i}"}


def test_place_examples():
    assert fleet_state.place([pane(1, 64, 147)]) == ("right", "w6:p1")
    assert fleet_state.place([pane(1, 64), pane(2, 64)]) == ("down", "w6:p1")
    assert fleet_state.place([pane(1, 32), pane(2, 64), pane(3, 32)]) == ("down", "w6:p2")
    assert fleet_state.place([pane(i, 32) for i in (1, 2, 3, 4)]) == ("tab", None)
    assert fleet_state.place([]) == ("tab", None)


def test_place_down_split_under_20_rows_opens_tab():
    assert fleet_state.place([pane(1, 39), pane(2, 39)]) == ("tab", None)
    assert fleet_state.place([pane(1, 40), pane(2, 39)]) == ("down", "w6:p1")


def test_live_by_account_counts_other_sessions():
    for name, account in (("sl-main-1a2b-w2", "claude3"), ("sl-dashmax-3c4d-w31", "claude3"),
                          ("sl-other-5e6f-w1", "current"), ("sl-proj-7a8b-w1", "claude1")):
        fleet_state.register_agent(name, account)
    names = ("sl-main-1a2b-w2", "sl-dashmax-3c4d-w31", "sl-other-5e6f-w1", "sl-proj-7a8b-w1", "sl-gone-0000-w1", "reviewer")
    assert fleet_state.live_by_account([row(n, i) for i, n in enumerate(names)], {"sl-proj-7a8b-w1"}) == {"claude3": 2}


def test_register_agent_overwrites_under_superlite_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "h"))
    fleet_state.register_agent("sl-a-0000-w1", "claude1"); fleet_state.register_agent("sl-a-0000-w1", "claude2")
    assert (tmp_path / "h" / "fleet" / "agents" / "sl-a-0000-w1").read_text().strip() == "claude2"
    assert fleet_state.live_by_account([row("sl-a-0000-w1")], set()) == {"claude2": 1}


def test_aliases_match_config_dirs():
    entries = ["current", "/u/.claude-account1/", "/u/.claude-x", "claude3"]
    assert accounts.aliases(LISTING, entries, {"CLAUDE_CONFIG_DIR": "/u/.claude-account1"}) == {"current": "claude1", ".claude-account1": "claude1"}
    assert accounts.aliases({}, ["current"], {"CLAUDE_CONFIG_DIR": "/u/.claude-account1"}) == {}


def test_capped_alias_is_refused_with_reason():
    usage = {"accounts": [acc("claude1", 1, session=95, weekly_all=10)]}
    assert accounts.pick_account(usage, ["current"], {}, "sonnet", {"current": "claude1"}) is None
    assert accounts.reasons(usage, ["current"], "sonnet", {"current": "claude1"}) == ["current: 5-hour 95%"]
    weekly = {"accounts": [acc("claude1", 1, weekly_all=100)]}
    assert accounts.reasons(weekly, [".claude-account1"], "sonnet", {".claude-account1": "claude1"}) == [".claude-account1: weekly_all 100%"]


def test_alias_with_headroom_is_picked():
    usage = {"accounts": [acc("claude1", 1, weekly_all=10)]}
    assert accounts.pick_account(usage, ["current"], {}, "sonnet", {"current": "claude1"}) == "current"
    assert accounts.pick_account(usage, ["current"]) is None   # no alias: no usage data, as before


def test_create_tab_flags_and_ids(fake):
    assert herdr_client.create_tab("w6", "/proj", {"SUPERLITE_FLEET_WORKER": "W5"}) == ("w6:t2", "w6:p5")
    argv = fake()[0]
    assert argv[:4] == ["tab", "create", "--workspace", "w6"] and "SUPERLITE_FLEET_WORKER=W5" in argv and "--no-focus" in argv


def test_pane_layout_reads_rects(fake):
    assert herdr_client.pane_layout("w6:p1") == [{"pane_id": "w6:p1", "rows": 64, "cols": 73}, {"pane_id": "w6:p2", "rows": 64, "cols": 73}]
    assert fake()[0] == ["pane", "layout", "--pane", "w6:p1"]


def test_agents_lists_named_agents_with_cwd(fake):
    assert [(a["name"], a["cwd"]) for a in herdr_client.agents()] == [("sl-proj-w1", "/u/proj"), ("sl-proj-w2", "/u/proj")]


# --- fleet_machine_gate_560 -----------------------------------------------------------------------------------------
# #560, #643: every fleet spawn passes the machine gate; fleet status shows the machine line.

BUSY = "machine busy after 0 s: memory 10% free, floor 15% (23 agents, about 0.7 GB each)"
LINE_MACHINE_GATE = "machine: memory 81% free, floor 15% (15 agents, about 0.6 GB each); no count cap"


def _gate(monkeypatch, ret):
    calls = []
    monkeypatch.setattr(machine_load, "gate", lambda *a, **k: calls.append((a, k)) or ret)
    return calls


def test_fixer_spawn_blocked_when_busy(world, monkeypatch, capsys):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    _gate(monkeypatch, BUSY)
    capsys.readouterr()
    world.fh.calls.clear()
    with pytest.raises(SystemExit) as e:
        fleet.main(["spawn", "--role", "fixer", "--tier", "1"])
    assert e.value.code == 3
    assert capsys.readouterr().out.strip() == f"BLOCKED: fleet spawn: {BUSY}; rerun later, or pass --over-limit"
    assert world.fh.calls == []


def test_implementer_spawn_is_gated(world, monkeypatch):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    calls = _gate(monkeypatch, BUSY)
    with pytest.raises(SystemExit):
        fleet.main(["spawn", "--tier", "sonnet"])
    assert len(calls) == 1 and calls[0][0][0] == "fleet spawn (implementer)"


def test_over_limit_and_wait_reach_the_gate(world, monkeypatch):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    calls = _gate(monkeypatch, None)
    monkeypatch.setattr(fleet, "_spawn", lambda *a, **k: {"id": "W1"})
    assert fleet.main(["spawn", "--role", "fixer", "--tier", "1", "--over-limit", "--machine-wait", "5"]) == 0
    (args, _), = calls
    assert args[1] == 5.0 and args[2] is True


def test_default_wait_is_100(world, monkeypatch):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    calls = _gate(monkeypatch, None)
    monkeypatch.setattr(fleet, "_spawn", lambda *a, **k: {"id": "W1"})
    fleet.main(["spawn", "--role", "fixer", "--tier", "1"])
    assert calls[0][0][1] == 100.0 and calls[0][0][2] is False


def test_retry_is_not_gated_again(world, monkeypatch):
    calls = _gate(monkeypatch, None)
    seen = []

    def fake(sd, plan, tier, project, cfg, env, role, after, output=None):
        seen.append(after)
        if after is None:
            raise fleet._Slow("W1", "claude1", "slow")
        return {"id": "W2"}
    monkeypatch.setattr(fleet, "_spawn", fake)
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W2"
    assert len(calls) == 1 and len(seen) == 2


def test_spawn_quiet_reports_machine_busy(world, monkeypatch):
    _gate(monkeypatch, BUSY)
    w, why = fleet._spawn_quiet(world.sd, world.plan, "sonnet", world.proj, False, 0.0)
    assert w is None and why == f"fleet spawn: {BUSY}; rerun later, or pass --over-limit"


def test_spawn_writes_no_registry(world, monkeypatch):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    _gate(monkeypatch, None)
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert not (machine_load.home() / "load").exists()


def test_status_prints_machine_line(world, monkeypatch, capsys):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    monkeypatch.setattr(machine_load, "enabled", lambda: True, raising=False)
    monkeypatch.setattr(machine_load, "snapshot_text", lambda: LINE_MACHINE_GATE)
    capsys.readouterr()
    fleet.main(["status"])
    assert LINE_MACHINE_GATE in capsys.readouterr().out.splitlines()


def test_status_without_checks_has_no_machine_line(world, monkeypatch, capsys):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    monkeypatch.setattr(machine_load, "enabled", lambda: False, raising=False)
    monkeypatch.setattr(machine_load, "snapshot_text", lambda: pytest.fail("no measurement when both checks are off"))
    capsys.readouterr()
    fleet.main(["status"])
    assert not any(x.startswith("machine:") for x in capsys.readouterr().out.splitlines())


# --- fleet_placement ------------------------------------------------------------------------------------------------

def runs(e):
    return len(e.log.read_text().splitlines()) if e.log.exists() else 0


def test_room_maps_local(env):
    assert fleet_placement.room(env.sd, now=100.0) == {"local": {"state": "ready", "room": 12}, "box": {"state": "ready", "room": 12},
                                          "far": {"state": "unreachable", "room": 0}}


def test_cache_ttl(env):
    fleet_placement.room(env.sd, now=100.0)
    fleet_placement.room(env.sd, now=130.0)
    assert runs(env) == 1
    assert (env.sd / "room.json").exists()
    fleet_placement.room(env.sd, now=161.0)
    assert runs(env) == 2


@pytest.mark.parametrize("how", ["nokey", "exit", "json"])
def test_room_failure_means_local(env, monkeypatch, how):
    if how == "nokey":
        (env.home / "machine.json").write_text("{}")
    elif how == "exit":
        monkeypatch.setenv("FAKE_ROOM_EXIT", "1")
    else:
        monkeypatch.setenv("FAKE_ROOM_JSON", "not json")
    assert fleet_placement.room(env.sd, now=1.0) == {"local": {"state": "unknown", "room": None}}
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None


def test_room_timeout_means_local(env, monkeypatch):
    import subprocess
    def boom(*a, **k):
        raise subprocess.TimeoutExpired("x", 20)
    monkeypatch.setattr(subprocess, "run", boom)
    assert fleet_placement.room(env.sd, now=1.0) == {"local": {"state": "unknown", "room": None}}


def test_enabled_and_mode(env):
    assert fleet_placement.enabled(env.sd) is True
    fleet_placement.set_mode(env.sd, "local")
    assert fleet_placement.enabled(env.sd) is False
    fleet_placement.set_mode(env.sd, "spread")
    assert fleet_placement.enabled(env.sd) is True
    with pytest.raises(ValueError):
        fleet_placement.set_mode(env.sd, "x")
    (env.home / "machine.json").write_text(json.dumps({"remote_room": [ROOM]}))
    assert fleet_placement.enabled(env.sd) is False


def test_tie_goes_local(env):
    workers(env, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None


def test_busier_local_goes_remote(env):
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "box"


def test_remote_workers_count(env):
    workers(env, None, None, None, "box", "box")
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None


@pytest.mark.parametrize("marker", ["a.xcodeproj", "a.xcworkspace", "Package.swift"])
def test_xcode_project_local(env, marker):
    workers(env, None, None, None)
    (env.proj / marker).mkdir()
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None


def test_swift_language_local(env):
    workers(env, None, None, None)
    (env.sd / "test-cmd.json").write_text(json.dumps({"language": "swift"}))
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None


@pytest.mark.parametrize("role", ["checker", "writer", "lead"])
def test_local_roles(env, role):
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, role, env.proj, now=1.0) is None


def test_disabled_local(env):
    workers(env, None, None, None)
    fleet_placement.set_mode(env.sd, "local")
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None


def test_not_saved_machine(env, monkeypatch):
    workers(env, None, None, None)
    monkeypatch.setattr(herdr_client, "machines", lambda: [{"label": "box", "enabled": False}])
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None


def test_skip_expires(env):
    workers(env, None, None, None)
    fleet_placement.skip(env.sd, "box", "unreachable", now=1000.0)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1100.0) is None
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1000.0 + 601) == "box"


def _margin_room(monkeypatch, box_room):
    rows = [{"name": "host1", "state": "ready", "room": 12}, {"name": "box", "state": "ready", "room": box_room}]
    monkeypatch.setenv("FAKE_ROOM_JSON", json.dumps({"machines": rows}))


def _set_margin(e, value):
    (e.home / "machine.json").write_text(json.dumps({"remote_room": [ROOM], "remote_tree": ["x"], "remote_margin": value}))


def test_margin_zero_prefers_roomier_box(env, monkeypatch):
    _margin_room(monkeypatch, 13)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None  # default margin 2: 11 < 12
    (env.sd / "room.json").unlink()
    _set_margin(env, 0)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "box"


@pytest.mark.parametrize("bad", ["0", 1.5, True, None, [0]])
def test_margin_non_int_means_two(env, monkeypatch, bad):
    _margin_room(monkeypatch, 13)
    _set_margin(env, bad)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None


def test_docstring_names_margin_key():
    assert "remote_margin" in fleet_placement.__doc__


def test_skip_threads_keep_both_entries(env, monkeypatch):
    import threading, time
    real = fleet_placement._skips

    def slow(sd):
        d = real(sd)
        time.sleep(0.2)  # widen the read-modify-write window
        return d
    monkeypatch.setattr(fleet_placement, "_skips", slow)
    ts = [threading.Thread(target=fleet_placement.skip, args=(env.sd, label, "x", 10.0, 1000.0)) for label in ("a", "b")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert set(json.loads((env.sd / "room-skip.json").read_text())) == {"a", "b"}


def test_cache_files_replaced_never_half_written(env):
    fleet_placement.skip(env.sd, "a", "x", now=1000.0)
    with open(env.sd / "room-skip.json") as old:  # a reader holding the file during the next write
        fleet_placement.skip(env.sd, "b", "x", now=1000.0)
        assert set(json.loads(old.read())) == {"a"}  # the old content whole, not a truncated one
    assert set(json.loads((env.sd / "room-skip.json").read_text())) == {"a", "b"}
    fleet_placement.room(env.sd, now=1000.0)
    assert sorted(p.name for p in env.sd.iterdir() if p.name.startswith("room")) == ["room-skip.json", "room-skip.json.lock", "room.json"]


# --- fleet_placement_exclude_1096 -----------------------------------------------------------------------------------
# A project config entry keeps named machines out of fleet placement (#1096).

THREE = {"machines": [{"name": "host1", "state": "ready", "room": 12}, {"name": "box", "state": "ready", "room": 12},
                      {"name": "mxn", "state": "ready", "room": 20}]}


def cfg(folder, data):
    p = folder / ".superlite" / "placement.json"; p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data if isinstance(data, str) else json.dumps(data))
    return p


def test_no_config_keeps_placement(env):
    assert fleet_placement.excluded(env.proj) == (set(), [], None)
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "box"


def test_excluded_machine_is_never_chosen(env):
    p = cfg(env.proj, {"exclude": [" Box "]})
    assert fleet_placement.excluded(env.proj) == ({"box"}, [p], None)
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None


def test_other_machines_still_placed(env, monkeypatch):
    monkeypatch.setenv("FAKE_ROOM_JSON", json.dumps(THREE))
    monkeypatch.setattr(fleet_placement.hc, "machines", lambda: [{"label": "box", "enabled": True}, {"label": "mxn", "enabled": True}])
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "mxn"
    cfg(env.proj, {"exclude": ["MXN.lan"]})
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=2.0) == "box"


def test_is_excluded_by_short_name():
    assert fleet_placement.is_excluded("box.lan", {"box"}) and fleet_placement.is_excluded("BOX", {"box"}) and fleet_placement.is_excluded("box", {"box.lan"})
    assert not fleet_placement.is_excluded("boxer", {"box"}) and not fleet_placement.is_excluded("box", set())


@pytest.mark.parametrize("bad,why", [("{", "not valid JSON"), ("[]", "not a JSON object"),
                                     ('{"exclude": "box"}', "exclude must be a list of machine names"),
                                     ('{"exclude": ["box", " "]}', "exclude must be a list of machine names")])
def test_unreadable_config_keeps_every_worker_local(env, capsys, bad, why):
    p = cfg(env.proj, bad)
    assert fleet_placement.excluded(env.proj) == (set(), [p], f"{p}: {why}")
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert f"placement: {p}: {why}; every worker of this project stays local (#1096)" in capsys.readouterr().err


def test_object_without_exclude_excludes_nothing(env):
    p = cfg(env.proj, {"note": "x"})
    assert fleet_placement.excluded(env.proj) == (set(), [p], None)


def git_placement_exclude(*a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], check=True, capture_output=True)


def test_worktree_reads_the_main_checkout_config(tmp_path):
    main = tmp_path / "main"; main.mkdir()
    git_placement_exclude("-C", str(main), "init", "-q"); git_placement_exclude("-C", str(main), "commit", "-q", "--allow-empty", "-m", "x")
    wt = tmp_path / "wt"; git_placement_exclude("-C", str(main), "worktree", "add", "-q", str(wt))
    pm, pw = cfg(main, {"exclude": ["mxn"]}), cfg(wt, {"exclude": ["box"]})
    names, files, err = fleet_placement.excluded(wt)
    assert names == {"mxn", "box"} and err is None
    assert [f.resolve() for f in files] == [pw.resolve(), pm.resolve()]
    assert [f.resolve() for f in fleet_placement.config_files(main)] == [pm.resolve()]
    assert [f.resolve() for f in fleet_placement.config_files(tmp_path / "nogit")] == [(tmp_path / "nogit" / ".superlite" / "placement.json").resolve()]


def test_machine_refusal(env):
    assert fleet_placement.machine_refusal(env.proj, "box") is None
    p = cfg(env.proj, {"exclude": ["box"]})
    assert fleet_placement.machine_refusal(env.proj, "Box") == f"error: machine Box is excluded from this project's fleet by {p}; drop --machine or pass --machine local (#1096)"
    assert fleet_placement.machine_refusal(env.proj, "mxn") is None and fleet_placement.machine_refusal(env.proj, "local") is None and fleet_placement.machine_refusal(env.proj, None) is None
    cfg(env.proj, "{")
    assert fleet_placement.machine_refusal(env.proj, "mxn") == f"error: {p}: not valid JSON; fix it before a remote spawn (#1096)"


def test_docstring_names_the_config():
    assert ".superlite/placement.json" in fleet_placement.__doc__ and "(#1096)" in fleet_placement.__doc__


# --- fleet_placement_ignored_1177 -----------------------------------------------------------------------------------
# A brief naming git-ignored files keeps its worker local (#1177).

def test_output_in_ignored_folder_stays_local(env, capsys):
    b = setup(env, "Output: .superlite/research/x.md\n")
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0, brief=b) is None
    assert LINE(".superlite/research/x.md") in capsys.readouterr().err


def test_bold_and_bullet_output_lines(env):
    b = setup(env, "- **Output:** `build/out.md`\n")
    assert fleet_placement.local_only(env.sd, env.proj, b) == ["build/out.md"]


def test_absolute_output_under_project(env):
    b = setup(env, "Output: {proj}/.superlite/notes/y.md")
    assert fleet_placement.local_only(env.sd, env.proj, b) == [".superlite/notes/y.md"]


def test_existing_ignored_reference_stays_local(env):
    (env.sd / "briefs" / "ref").mkdir(parents=True)
    (env.sd / "briefs" / "ref" / "notes.md").write_text("n")
    b = setup(env, "Read {sd}/briefs/ref/notes.md.")
    assert fleet_placement.choose(env.sd, "research", env.proj, now=1.0, brief=b) is None
    assert fleet_placement.local_only(env.sd, env.proj, b) == [".superlite/briefs/ref/notes.md"]


def test_tracked_and_missing_references_are_placed(env, capsys):
    b = setup(env, "Read src/a.py and .superlite/research/missing.md.")
    assert fleet_placement.choose(env.sd, "research", env.proj, now=1.0, brief=b) == "box"
    assert "#1177" not in capsys.readouterr().err


def test_brief_itself_and_folders_do_not_count(env):
    (env.proj / ".build" / "DerivedData").mkdir(parents=True)
    b = setup(env, "Brief {sd}/briefs/W1.md --plan .superlite and .build/DerivedData")
    assert fleet_placement.local_only(env.sd, env.proj, b) == []


def test_review_packet_tests_beside_packet_do_not_count(env):
    (env.sd / "review-packet-tests.md").write_text("t")
    b = setup(env, "See .superlite/review-packet-tests.md", name="review-packet.md")
    assert fleet_placement.local_only(env.sd, env.proj, b) == []


def test_fenced_reference_does_not_count(env):
    (env.sd / "briefs").mkdir(exist_ok=True)
    (env.sd / "briefs" / "n.md").write_text("n")
    b = setup(env, "Text\n```\n.superlite/briefs/n.md\n```\n")
    assert fleet_placement.local_only(env.sd, env.proj, b) == []


def test_run_folder_outside_project_counts(env, tmp_path):
    sd2 = tmp_path / "osd"; sd2.mkdir()
    (sd2 / "notes.md").write_text("n")
    b = setup(env, f"Read {sd2}/notes.md")
    assert fleet_placement.local_only(sd2, env.proj, b) == [str((sd2 / "notes.md").resolve())]


def test_more_than_three_named(env, capsys):
    (env.proj / "build").mkdir()
    for i in range(1, 5):
        (env.proj / "build" / f"o{i}.md").write_text("x")
    b = setup(env, "Read build/o1.md, build/o2.md, build/o3.md and build/o4.md.\n")
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0, brief=b) is None
    assert LINE("build/o1.md, build/o2.md, build/o3.md and 1 more") in capsys.readouterr().err


def test_git_failure_keeps_local(env, monkeypatch):
    (env.proj / "notes").mkdir()
    (env.proj / "notes" / "x.md").write_text("x")
    b = setup(env, "Read notes/x.md", repo=False)
    assert fleet_placement.local_only(env.sd, env.proj, b) == ["notes/x.md"]
    def boom(*a, **k):
        raise subprocess.TimeoutExpired(["git"], 10)
    monkeypatch.setattr(fleet_placement.subprocess, "run", boom)
    assert fleet_placement.local_only(env.sd, env.proj, b) == ["notes/x.md"]


def test_unreadable_brief_keeps_local(env, tmp_path):
    p = tmp_path / "nope.md"
    assert fleet_placement.local_only(env.sd, env.proj, p) == [str(p)]


def test_no_brief_is_unchanged(env):
    setup(env, "x")
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "box"


# --- fleet_placement_output_1400 ------------------------------------------------------------------------------------
# fleet_placement reads a brief's Output: line with fleet_roles.output_line, as spawn does (#1400).

def test_bold_label_output_keeps_worker_local(env, capsys):
    b = brief_at(env, "**Output**: .superlite/research/x.md\n")
    assert fleet_placement.local_only(env.sd, env.proj, b) == [".superlite/research/x.md"]
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0, brief=b) is None
    assert LINE(".superlite/research/x.md") in capsys.readouterr().err


@pytest.mark.parametrize("line", [
    "Output: .superlite/research/a.md",
    "**Output**: `.superlite/research/b.md`",
    "__Output__: .superlite/research/c.md (the answer)",
    "1. Output: .superlite/research/d.md",
    "> Output: \".superlite/research/e.md\"",
    "+ **Output:** .superlite/research/f.md.",
    "Output: none",
    "**Output**:",
])
def test_placement_reads_the_line_spawn_reads(env, line):
    b = brief_at(env, line + "\n")
    path, _ = fleet_roles.output_line(b.read_text())
    assert fleet_placement.local_only(env.sd, env.proj, b) == ([path] if path else [])


def test_only_the_first_output_line_counts(env):
    b = brief_at(env, "Output: src/out.md\nOutput: .superlite/research/second.md\n")
    assert fleet_placement.local_only(env.sd, env.proj, b) == []


def test_placement_has_no_output_regex_of_its_own():
    assert not hasattr(fleet_placement, "OUTPUT")


# --- fleet_placement_platform_1265 ----------------------------------------------------------------------------------

REPO = Path(__file__).resolve().parents[2]
FILE = "uv run pytest {files}"


def _os(monkeypatch, answer=("Linux", [])):
    """Stub the remote probe: answer is (os, missing); returns the recorded calls. This machine is Darwin."""
    calls = []

    def fake(label, words):
        calls.append((label, list(words)))
        return list(answer[1]), answer[0]
    monkeypatch.setattr(fleet_placement, "_probe_remote", fake, raising=False)
    monkeypatch.setattr(fleet_placement.platform, "system", lambda: "Darwin")
    return calls


@pytest.mark.parametrize("cfg, want", [
    ({}, None), ({"platform": None}, None), ({"platform": "Darwin"}, ("darwin",)), ({"platform": "macos"}, ("darwin",)),
    ({"platform": ["linux", "MacOS", "darwin"]}, ("darwin", "linux")),
])
def test_platforms(cfg, want):
    assert fleet_placement.platforms(cfg) == want


@pytest.mark.parametrize("val", ["", [], [""], 3, ["darwin", 1]])
def test_platforms_malformed(val):
    with pytest.raises(ValueError):
        fleet_placement.platforms({"platform": val})


def test_platform_skips_other_os(env, monkeypatch, capsys):
    _os(monkeypatch, ("Linux", []))
    _cmd(env.sd, {"test_file": FILE, "platform": "darwin"})
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert ('placement: implementer worker skips box: test-cmd.json "platform" is darwin and the machine runs Linux (#1265)'
            in capsys.readouterr().err)


def test_platform_match_places(env, monkeypatch):
    _os(monkeypatch, ("Darwin", []))
    _cmd(env.sd, {"test_file": FILE, "platform": "darwin"})
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "box"


def test_platform_without_words_still_probes(env, monkeypatch):
    calls = _os(monkeypatch, ("Linux", []))
    _cmd(env.sd, {"test": "./scripts/t.sh", "platform": "darwin"})
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert calls == [("box", [])]


def test_platform_unknown_os_fails_closed(env, monkeypatch, capsys):
    _os(monkeypatch, ("", []))
    _cmd(env.sd, {"test": "uv x", "platform": "darwin"})
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert "the machine runs an unknown OS" in capsys.readouterr().err


@pytest.mark.parametrize("role", ["implementer", "fixer", "package-reviewer"])
def test_platform_malformed_stays_local(env, monkeypatch, capsys, role):
    calls = _os(monkeypatch, ("Darwin", []))
    _cmd(env.sd, {"test": "uv x", "platform": 3})
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, role, env.proj, now=1.0) is None
    assert fleet_placement.PLATFORM_LINE.format(role=role) in capsys.readouterr().err
    assert calls == []


@pytest.mark.parametrize("role", ["research", "final-reviewer"])
def test_platform_ignored_for_readers(env, monkeypatch, role):
    calls = _os(monkeypatch, ("Linux", []))
    _cmd(env.sd, {"test": "uv x", "platform": "darwin"})
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, role, env.proj, now=1.0) == "box"
    assert calls == []


def test_hint_once_per_fresh_probe(env, monkeypatch, capsys):
    calls = _os(monkeypatch, ("Linux", []))
    _cmd(env.sd, {"test": "uv x"})
    workers(env, None, None, None)
    hint = ('placement: box runs Linux, this machine Darwin; a test command that needs Darwin sets '
            '"platform": "darwin" in test-cmd.json (#1265)')
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
    assert hint in capsys.readouterr().err
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
    assert "runs Linux" not in capsys.readouterr().err
    assert len(calls) == 1


def test_same_os_no_hint(env, monkeypatch, capsys):
    _os(monkeypatch, ("Darwin", []))
    _cmd(env.sd, {"test": "uv x"})
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
    assert "runs Darwin" not in capsys.readouterr().err


def test_cache_entry_without_os_reprobes(env, monkeypatch):
    calls = _os(monkeypatch, ("Linux", []))
    (env.sd / "probe.json").write_text(json.dumps({"box": {"words": ["uv"], "missing": [], "error": "", "at": 1.0}}))
    assert fleet_placement.probe(env.sd, "box", ["uv"], now=2.0) == ""
    assert len(calls) == 1
    assert json.loads((env.sd / "probe.json").read_text())["box"]["os"] == "Linux"


def test_fleet_md_and_config_md():
    fleet = (REPO / "docs" / "fleet.md").read_text(encoding="utf-8").splitlines()
    assert any(all(s in x for s in ("(#1265)", "probe.json", '"platform"')) for x in fleet)
    cfg = (REPO / "docs" / "config.md").read_text(encoding="utf-8").splitlines()
    assert any('"platform"' in x and "uname -s" in x for x in cfg)


def _linked_worktree(tmp_path, monkeypatch):
    """A main repo with one commit and a linked worktree of it; returns (main, worktree)."""
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    main, wt = tmp_path / "main", tmp_path / "wt"
    main.mkdir()
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"], ["worktree", "add", "-q", "--detach", str(wt)]):
        subprocess.run([*git, *args], cwd=main, check=True, capture_output=True)
    return main, wt


def test_linked_worktree_follows_main_platform(env, monkeypatch, capsys, tmp_path):
    _os(monkeypatch, ("Linux", []))
    main, wt = _linked_worktree(tmp_path, monkeypatch)
    (main / ".superlite").mkdir()
    _cmd(main / ".superlite", {"test": "uv run pytest", "test_file": FILE, "platform": "darwin"})
    sd = wt / ".superlite"
    sd.mkdir()
    workers(type("E", (), {"sd": sd}), None, None, None)
    assert fleet_placement.choose(sd, "implementer", wt, now=1.0) is None
    assert 'test-cmd.json "platform" is darwin and the machine runs Linux (#1265)' in capsys.readouterr().err


def test_worktree_platform_only_file_wins(env, monkeypatch, tmp_path):
    _os(monkeypatch, ("Linux", []))
    main, wt = _linked_worktree(tmp_path, monkeypatch)
    (main / ".superlite").mkdir()
    _cmd(main / ".superlite", {"test": "uv run pytest", "test_file": FILE})
    sd = wt / ".superlite"
    sd.mkdir()
    _cmd(sd, {"platform": "darwin"})
    workers(type("E", (), {"sd": sd}), None, None, None)
    assert fleet_placement.choose(sd, "implementer", wt, now=1.0) is None


def test_seed_without_platform_takes_main(env, monkeypatch, tmp_path):
    calls = _os(monkeypatch, ("Linux", []))
    main, wt = _linked_worktree(tmp_path, monkeypatch)
    (main / ".superlite").mkdir()
    _cmd(main / ".superlite", {"test": "other x", "test_file": "other {files}", "platform": "darwin"})
    sd = wt / ".superlite"
    sd.mkdir()
    _cmd(sd, {"test_file": FILE})
    workers(type("E", (), {"sd": sd}), None, None, None)
    assert fleet_placement.choose(sd, "implementer", wt, now=1.0) is None
    assert calls and all(words == ["uv"] for _label, words in calls)


# --- fleet_placement_research_1111 ----------------------------------------------------------------------------------
# A research worker whose brief names a read-only reference path stays local (#1111).

LINE_PLACEMENT_RESEARCH = ("placement: research worker stays local: its brief may name a read-only reference path from the lead brief's research line, "
        "which only this machine has (#1111)")


def setup_placement_research(env, tmp_path, text, lead=True):
    ref = tmp_path / "ref"; ref.mkdir(); (ref / "notes.md").write_text("n")
    ref2 = tmp_path / "ref2"; ref2.mkdir(); (ref2 / "x.md").write_text("x")
    (env.sd / "briefs").mkdir(exist_ok=True)
    if lead:
        (env.sd / "briefs" / "lead.md").write_text(backlog_brief.REF_READ.format(items=str(ref)) + "\n")
    b = env.sd / "briefs" / "R1.md"
    if text is not None:
        b.write_text(text.format(ref=ref, ref2=ref2))
    workers(env, None, None, None)
    return b


def test_research_brief_naming_read_path_stays_local(env, tmp_path, capsys):
    b = setup_placement_research(env, tmp_path, "Read {ref}/notes.md and answer.")
    assert fleet_placement.choose(env.sd, "research", env.proj, now=1.0, brief=b) is None
    assert LINE_PLACEMENT_RESEARCH in capsys.readouterr().err


def test_research_brief_naming_read_folder_stays_local(env, tmp_path):
    b = setup_placement_research(env, tmp_path, "Read {ref} and answer.")
    assert fleet_placement.choose(env.sd, "research", env.proj, now=1.0, brief=b) is None


def test_research_brief_without_read_path_is_placed(env, tmp_path, capsys):
    b = setup_placement_research(env, tmp_path, "Read src/a.py.")
    assert fleet_placement.choose(env.sd, "research", env.proj, now=1.0, brief=b) == "box"
    assert "#1111" not in capsys.readouterr().err


def test_sibling_path_is_no_match(env, tmp_path):
    b = setup_placement_research(env, tmp_path, "Read {ref2}/x.md.")
    assert fleet_placement.choose(env.sd, "research", env.proj, now=1.0, brief=b) == "box"


def test_research_without_brief_stays_local_when_reads_exist(env, tmp_path):
    setup_placement_research(env, tmp_path, None)
    assert fleet_placement.choose(env.sd, "research", env.proj, now=1.0, brief=None) is None


def test_no_research_line_places_research(env, tmp_path):
    setup_placement_research(env, tmp_path, None, lead=False)
    assert fleet_placement.choose(env.sd, "research", env.proj, now=1.0) == "box"
    assert fleet_placement.research_local(env.sd, env.proj, None) is False


def test_implementer_ignores_research_line(env, tmp_path):
    b = setup_placement_research(env, tmp_path, "Read {ref}/notes.md and answer.")
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0, brief=b) == "box"


def test_unreadable_brief_stays_local(env, tmp_path):
    setup_placement_research(env, tmp_path, None)
    assert fleet_placement.research_local(env.sd, env.proj, env.sd / "briefs" / "missing.md") is True


# --- fleet_placement_run_exclude_1368 -------------------------------------------------------------------------------
# A machine exclusion written into the run folder through `fleet placement exclude` is honoured by placement (#1368).

@pytest.fixture
def repo(env, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("FAKE_ROOM_JSON", json.dumps(THREE))
    monkeypatch.setattr(fleet_placement.hc, "machines", lambda: [{"label": "box", "enabled": True}, {"label": "mxn", "enabled": True}])
    root = tmp_path / "repo"; sd = root / "app" / ".superlite"; sd.mkdir(parents=True)
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, capture_output=True)
    return type("R", (), {"root": root, "sd": sd})


def test_run_folder_exclusion_never_placed(repo):
    assert fleet_placement.choose(repo.sd, "implementer", repo.root, now=1.0) == "mxn"
    (repo.sd / "placement.json").write_text(json.dumps({"exclude": ["mxn"]}))
    assert fleet_placement.choose(repo.sd, "implementer", repo.root, now=2.0) != "mxn"


def test_explicit_machine_refused_by_run_file(repo):
    p = repo.sd / "placement.json"; p.write_text(json.dumps({"exclude": ["mxn"]}))
    why = fleet_placement.machine_refusal(repo.root, "mxn.tail", repo.sd)
    assert str(p) in why and "(#1096)" in why
    assert fleet_placement.machine_refusal(repo.root, "local", repo.sd) is None
    assert fleet_placement.machine_refusal(repo.root, "mxn.tail") is None


def test_add_excluded_merges_and_refuses_malformed(tmp_path):
    sd = tmp_path / "sd"; sd.mkdir()
    assert fleet_placement.add_excluded(sd, ["mxn"]) == (sd / "placement.json", ["mxn"])
    assert fleet_placement.add_excluded(sd, ["MXN", "studio"]) == (sd / "placement.json", ["mxn", "studio"])
    assert json.loads((sd / "placement.json").read_text())["exclude"] == ["mxn", "studio"]
    assert fleet_placement.add_excluded(sd, ["studio.lan"])[1] == ["mxn", "studio"]
    bad = tmp_path / "bad"; bad.mkdir(); (bad / "placement.json").write_text("not json")
    with pytest.raises(ValueError, match="not JSON"):
        fleet_placement.add_excluded(bad, ["x"])
    assert (bad / "placement.json").read_text() == "not json"


def test_cli_exclude_writes_and_shows(world, capsys, monkeypatch):  # noqa: F811
    monkeypatch.setattr(fleet_placement, "room", lambda sd, **k: {"local": {"state": "ready", "room": 12}})
    sd = str(world.sd)
    assert fleet_cli.main(["placement", "exclude", "mxn", "studio", "--plan", sd]) == 0
    assert f"placement: excluded mxn, studio ({world.sd}/placement.json)" in capsys.readouterr().out
    assert fleet_cli.main(["placement", "--plan", sd]) == 0
    assert f"excluded: mxn, studio ({world.sd}/placement.json" in capsys.readouterr().out


def test_cli_exclude_errors(world, capsys):  # noqa: F811
    sd = str(world.sd)
    assert fleet_cli.main(["placement", "exclude", "--plan", sd]) == 2
    assert "error: fleet placement exclude needs at least one machine label" in capsys.readouterr().err
    assert fleet_cli.main(["placement", "local", "mxn", "--plan", sd]) == 2
    assert "error: machine labels go only with exclude" in capsys.readouterr().err
    p = world.sd / "placement.json"; p.write_text("{")
    assert fleet_cli.main(["placement", "exclude", "mxn", "--plan", sd]) == 2
    err = capsys.readouterr().err
    assert f"error: {p}: " in err and "; fix or remove it first" in err
    assert p.read_text() == "{"


# --- fleet_placement_signed_out_932 ---------------------------------------------------------------------------------

LINE_PLACEMENT_SIGNED_OUT = ("placement: account claude2 is signed out on box; box stays in placement with its other accounts; "
        "sign claude2 in there once (claude, then /login)")


def test_signed_out_account_parse():
    assert fleet_remote_account.signed_out_account("W3 not sent: account claude2 is not signed in on box; run /login for it there") == "claude2"
    assert fleet_remote_account.signed_out_account("BLOCKED: no account with headroom") is None
    assert fleet_remote_account.signed_out_account(None) is None
    assert fleet_remote_account.signed_out_account("") is None
    assert fleet_remote_account.signed_out_account(WHY) == "claude2"


def test_signed_out_skip_keeps_machine(env_placement_signed_out):
    fleet_placement.skip(env_placement_signed_out.sd, "box", WHY, now=1000.0)
    assert fleet_placement.choose(env_placement_signed_out.sd, "research", env_placement_signed_out.proj, now=1001.0) == "box"
    fleet_placement.skip(env_placement_signed_out.sd, "box", "startup: timeout", now=1000.0)
    assert fleet_placement.choose(env_placement_signed_out.sd, "research", env_placement_signed_out.proj, now=1001.0) is None


def test_pair_named_once(env_placement_signed_out, capsys):
    fleet_placement.skip(env_placement_signed_out.sd, "box", WHY, now=1000.0)
    assert capsys.readouterr().err.strip() == LINE_PLACEMENT_SIGNED_OUT
    fleet_placement.skip(env_placement_signed_out.sd, "box", WHY, now=1001.0)
    fleet_placement.skip(env_placement_signed_out.sd, "box", WHY, now=5000.0)
    assert capsys.readouterr().err == ""
    fleet_placement.skip(env_placement_signed_out.sd, "box", "account claude3 is not signed in on box", now=5001.0)
    err = capsys.readouterr().err
    assert "account claude3 is signed out on box" in err and err.count("\n") == 1


def test_signed_out_pairs_ttl(env_placement_signed_out):
    fleet_placement.skip(env_placement_signed_out.sd, "box", WHY, now=1000.0)
    assert fleet_placement.signed_out_pairs(env_placement_signed_out.sd, "box", now=1001.0) == {"claude2"}
    assert fleet_placement.signed_out_pairs(env_placement_signed_out.sd, "box", now=1901.0) == set()
    assert fleet_placement.signed_out_pairs(env_placement_signed_out.sd, "other", now=1001.0) == set()


def test_machine_skip_keeps_pairs(env_placement_signed_out):
    fleet_placement.skip(env_placement_signed_out.sd, "box", WHY, now=1000.0)
    fleet_placement.skip(env_placement_signed_out.sd, "box", "startup: timeout", now=1000.0)
    assert fleet_placement.signed_out_pairs(env_placement_signed_out.sd, "box", now=1001.0) == {"claude2"}
    assert fleet_placement.choose(env_placement_signed_out.sd, "research", env_placement_signed_out.proj, now=1001.0) is None
    assert fleet_placement.choose(env_placement_signed_out.sd, "research", env_placement_signed_out.proj, now=1000.0 + 601) == "box"


def test_pick_skips_signed_out_pair(env_placement_signed_out, monkeypatch):
    import time
    fleet_placement.skip(env_placement_signed_out.sd, "box", WHY, now=time.time())

    def choose(sd, model, e, avoid=None, lead=False):
        a = "claude1" if "claude2" in (avoid or ()) else "claude2"
        return a, "/Users/u/.claude-" + a, a
    monkeypatch.setattr(fleet_panes, "choose_account", choose)
    e = {"HOME": "/Users/u"}
    assert fleet_remote_worker.pick(env_placement_signed_out.sd, "box", "sonnet", e, "/home/u", "/Users/u")[0] == "claude1@box"
    assert fleet_remote_worker.pick(env_placement_signed_out.sd, "other", "sonnet", e, "/home/u", "/Users/u")[0] == "claude2@other"


# --- fleet_placement_spawn ------------------------------------------------------------------------------------------

def test_placed_remote_spawn(pl, capsys):
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert pl.asked == ["research"] and pl.remote == [("research", None, "box", None, str(pl.brief))] and pl.local == []
    assert pl.sent_briefs == ["W1"]


def test_remote_failure_spawns_local_without_blocked_line(pl, capsys):
    pl.fail = "unreachable: ssh refused"
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    out = capsys.readouterr().out
    assert "placement: box unavailable (unreachable: ssh refused); local" in out
    assert "BLOCKED" not in out and "W1 local" in out
    assert [s[0] for s in pl.skips] == ["box"] and "unreachable" in pl.skips[0][1] and len(pl.local) == 1


def test_remote_other_exit_keeps_its_output(pl, capsys, monkeypatch):
    def boom(*a, **k):
        print("BLOCKED: fleet spawn: something else"); raise SystemExit(2)
    monkeypatch.setattr(fleet_remote_worker, "spawn", boom)
    with pytest.raises(SystemExit) as ei:
        fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)])
    assert ei.value.code == 2 and "something else" in capsys.readouterr().out and pl.local == [] and pl.skips == []


def test_machine_local_forces_local(pl, capsys):
    assert fleet_cli.main(["spawn", "--machine", "local", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert pl.asked == [] and pl.remote == [] and len(pl.local) == 1


def test_placement_off_unchanged(pl, tmp_path, monkeypatch, capsys):
    (tmp_path / "home" / "machine.json").write_text("{}")
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert pl.asked == [] and pl.remote == [] and capsys.readouterr().out.strip() == f"W1 local\nW1 b report: {fleet_io.report_dir(pl.sd.resolve(), {}) / 'b.json'}"


def test_local_pick_is_local(pl, capsys):
    pl.pick = None
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert pl.asked == ["research"] and pl.remote == [] and len(pl.local) == 1


def test_for_dispatch_mixed_lines(disp, capsys):
    disp.lines = [("T3", "fresh tier=sonnet agent=superlite:implementer"), ("T4", "agent=W2 tier=sonnet"),
                  ("T5", "poll W1,W2 tier=sonnet"), ("T0", "wave0 tier=haiku"), ("T6", "fresh tier=haiku")]
    fleet_cli.main(["spawn", "--for-dispatch", "--plan", str(disp.plan2)])
    out = capsys.readouterr().out
    assert [(x[0], x[2], x[3]) for x in disp.remote] == [("implementer", "box", "T3"), ("implementer", "box", "T5")]
    assert disp.sends == [("W3", ["T3"]), ("W4", ["T5"])]
    assert disp.fsends == [("W2", ["T4"]), ("W5", ["T6"])]  # T4 reused as today, the haiku line local
    assert "W3 T3 sent machine=box" in out and "W4 T5 sent machine=box" in out
    assert disp.local == [("haiku", "implementer")]  # the haiku fresh line; wave0 has no brief file and spawns nothing
    assert disp.asked == ["implementer", "implementer"]


def test_for_dispatch_remote_failure_goes_local(disp, capsys):
    disp.fail = "unreachable: ssh refused"
    disp.lines = [("T3", "fresh tier=sonnet agent=superlite:implementer")]
    assert fleet_cli.main(["spawn", "--for-dispatch", "--plan", str(disp.plan2)]) == 0
    out = capsys.readouterr().out
    assert "placement: box unavailable (unreachable: ssh refused); local" in out and "BLOCKED" not in out
    assert disp.local == [("sonnet", "implementer")] and disp.fsends == [("W3", ["T3"])] and [s[0] for s in disp.skips] == ["box"]


def test_placement_command(world, tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"; home.mkdir(); monkeypatch.setenv("SUPERLITE_HOME", str(home))
    (home / "machine.json").write_text(json.dumps({"remote_room": ["x"], "remote_tree": ["y"]}))
    monkeypatch.setattr(fleet_placement, "room", lambda sd, **k: {"local": {"state": "ready", "room": 12}, "box": {"state": "ready", "room": 10}})
    fleet_cli.main(["on"]); capsys.readouterr()
    assert fleet_cli.main(["placement", "local"]) == 0 and capsys.readouterr().out.strip() == "placement: local"
    assert fleet_placement.enabled(world.sd) is False
    assert fleet_cli.main(["placement", "spread"]) == 0 and capsys.readouterr().out.strip() == "placement: spread"
    assert fleet_cli.main(["placement"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == "placement: spread" and "local: ready room 12" in out and "box: ready room 10" in out


def test_placed_value_error_is_not_a_remote_failure(pl, capsys, monkeypatch):
    def bad(*a, **k):
        raise ValueError("unknown role: zzz")
    monkeypatch.setattr(fleet_remote_worker, "spawn", bad)
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 2
    cap = capsys.readouterr()
    assert "unknown role" in cap.err and "unavailable" not in cap.out and pl.skips == [] and pl.local == []


def test_placed_send_failure_spawns_local(pl, capsys, monkeypatch):
    stopped = _fail_send(pl, monkeypatch, {"W1"})
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    out = capsys.readouterr().out
    assert "placement: box unavailable (W1 not sent: timed out waiting for agent status); local" in out
    assert "BLOCKED" not in out and "stopped" not in out and "W2 local" in out
    assert stopped == ["W1"] and pl.sent_briefs == ["W2"] and len(pl.local) == 1
    assert [s[0] for s in pl.skips] == ["box"] and "not sent" in pl.skips[0][1]


def test_placed_then_local_send_failure_blocks_once(pl, capsys, monkeypatch):
    stopped = _fail_send(pl, monkeypatch, {"*"})
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 3
    out = capsys.readouterr().out
    assert "placement: box unavailable" in out and out.count("BLOCKED") == 1 and "BLOCKED: W2 b not sent (timed out waiting for agent status)" in out
    assert stopped == ["W1", "W2"] and len(pl.local) == 1 and len(pl.skips) == 1


def test_forced_machine_send_failure_still_blocks(pl, capsys, monkeypatch):
    stopped = _fail_send(pl, monkeypatch, {"*"})
    assert fleet_cli.main(["spawn", "--machine", "box", "--role", "research", "--brief", str(pl.brief)]) == 3
    out = capsys.readouterr().out
    assert "BLOCKED: W1 b not sent (timed out waiting for agent status)" in out and "placement:" not in out
    assert stopped == ["W1"] and pl.local == [] and pl.skips == []


def test_for_dispatch_send_failure_goes_local(disp, capsys, monkeypatch):
    stops = []
    monkeypatch.setattr(fleet_io, "stop", lambda sd, ids=None, **k: (stops.append(list(ids or [])), print(f"stopped {list(ids or [])}"), list(ids or []))[-1])

    def bad(sd, wid, plan, tasks, sl):
        raise fleet_io.hc.HerdrError("account_signed_out", "the account is signed out on this machine; run /login for it there")
    monkeypatch.setattr(fleet_remote_worker, "send_task", bad)
    disp.lines = [("T3", "fresh tier=sonnet agent=superlite:implementer")]
    assert fleet_cli.main(["spawn", "--for-dispatch", "--plan", str(disp.plan2)]) == 0
    out = capsys.readouterr().out
    assert "placement: box unavailable (W3 not sent: the account is signed out on this machine; run /login for it there); local" in out
    assert "BLOCKED" not in out and "stopped ['W3']" not in out
    assert disp.local == [("sonnet", "implementer")] and disp.fsends == [("W4", ["T3"])]
    assert ["W3"] in stops and [x[0] for x in disp.skips] == ["box"]


def test_placed_send_failure_survives_failing_stop(pl, capsys, monkeypatch):
    _fail_send(pl, monkeypatch, {"W1"})

    def boom(sd, ids=None, **k):
        raise OSError("host unreachable")
    monkeypatch.setattr(fleet_io, "stop", boom)
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    out = capsys.readouterr().out
    assert "placement: box unavailable" in out and "W2 local" in out and pl.sent_briefs == ["W2"]


def test_plain_spawn_hands_placement_the_brief(pl):
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert pl.asked == ["research"] and pl.briefs == [str(pl.brief)]


def test_placed_passes_brief_to_choose(pl, monkeypatch):
    seen = []
    monkeypatch.setattr(fleet_placement, "choose", lambda sd, role, project, now=None, brief=None: seen.append((role, brief)) or "box")
    assert fleet_cli._placed(pl.sd, "research", pl.proj, brief="/b/R1.md") == "box"
    assert fleet_cli._placed(pl.sd, "implementer", pl.proj) == "box"
    assert seen == [("research", "/b/R1.md"), ("implementer", None)]


def test_placed_haiku_skips_choose_with_brief(pl, monkeypatch):
    monkeypatch.setattr(fleet_placement, "choose", lambda *a, **k: pytest.fail("choose called"))
    assert fleet_cli._placed(pl.sd, "implementer", pl.proj, "haiku", brief="/b/x.md") is None


# --- fleet_placement_testcmd_1265 -----------------------------------------------------------------------------------

PLUGIN = "/h/.maxapp/trees/superlite/plugin/abc"


def _fake(monkeypatch, answer=()):
    """Stub the remote probe; answer is a missing-word list or a callable(label) returning one."""
    calls = []

    def fake(label, words):
        calls.append((label, list(words)))
        return (answer(label) if callable(answer) else list(answer)), "Darwin"
    monkeypatch.setattr(fleet_placement, "_probe_remote", fake, raising=False)
    return calls


def _raise(msg):
    def answer(label):
        raise RuntimeError(msg)
    return answer


def test_probe_cached_for_ttl(env, monkeypatch):
    calls = _fake(monkeypatch)
    assert fleet_placement.probe(env.sd, "box", ["uv"], now=1.0) == ""
    assert fleet_placement.probe(env.sd, "box", ["uv"], now=100.0) == ""
    assert len(calls) == 1
    assert json.loads((env.sd / "probe.json").read_text()) == {"box": {"words": ["uv"], "missing": [], "error": "", "at": 1.0, "os": "Darwin"}}
    fleet_placement.probe(env.sd, "box", ["uv"], now=1.0 + fleet_placement.PROBE_TTL + 1)
    assert len(calls) == 2


def test_probe_cache_other_words_probed_again(env, monkeypatch):
    calls = _fake(monkeypatch)
    fleet_placement.probe(env.sd, "box", ["uv"], now=1.0)
    fleet_placement.probe(env.sd, "box", ["uv", "make"], now=100.0)
    assert calls == [("box", ["uv"]), ("box", ["uv", "make"])]


def test_probe_cache_keeps_other_machines(env, monkeypatch):
    calls = _fake(monkeypatch, lambda label: ["uv"] if label == "box" else [])
    why = "its test command cannot start there (command not found: uv)"
    assert fleet_placement.probe(env.sd, "box", ["uv"], now=1.0) == why
    assert fleet_placement.probe(env.sd, "box2", ["uv"], now=2.0) == ""
    assert fleet_placement.probe(env.sd, "box", ["uv"], now=3.0) == why
    assert len(calls) == 2


def test_probe_error_fails_closed(env, monkeypatch, capsys):
    calls = _fake(monkeypatch, _raise("herdr down"))
    _cmd(env.sd, {"test": "maxapp x"})
    workers(env, None, None, None)
    why = "the test command check failed there (herdr down)"
    assert fleet_placement.probe(env.sd, "box", ["maxapp"], now=1.0) == why
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert f"placement: implementer worker skips box: {why} (#1265)" in capsys.readouterr().err
    assert json.loads((env.sd / "probe.json").read_text())["box"]["error"] == "herdr down"
    assert len(calls) == 1
    fleet_placement.probe(env.sd, "box", ["maxapp"], now=1.0 + fleet_placement.PROBE_ERROR_TTL + 1)
    assert len(calls) == 2


def test_probe_error_tries_next_candidate(env, monkeypatch):
    def answer(label):
        if label == "box":
            raise OSError()
        return []
    calls = _fake(monkeypatch, answer)
    _cmd(env.sd, {"test": "maxapp x"})
    _two_boxes(env, monkeypatch)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "box2"
    assert [c[0] for c in calls] == ["box", "box2"]
    assert json.loads((env.sd / "probe.json").read_text())["box"]["error"] == "OSError"


@pytest.mark.parametrize("cfg", [None, {"language": "python", "test": None}])
def test_no_test_command_no_probe(env, monkeypatch, cfg):
    calls = _fake(monkeypatch, ["x"])
    if cfg is not None:
        _cmd(env.sd, cfg)
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
    assert calls == []


@pytest.mark.parametrize("role", ["research", "final-reviewer"])
def test_lock_false_other_roles_still_placed(env, monkeypatch, role):
    calls = _fake(monkeypatch, ["maxapp"])
    _cmd(env.sd, {"test": "maxapp remote x", "lock": False})
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, role, env.proj, now=1.0) == "box"
    assert calls == []


@pytest.mark.parametrize("role", ["implementer", "fixer", "package-reviewer"])
def test_lock_false_keeps_write_roles_local(env, monkeypatch, capsys, role):
    calls = _fake(monkeypatch)
    _cmd(env.sd, {"test": "maxapp remote x", "lock": False})
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, role, env.proj, now=1.0) is None
    assert fleet_placement.LOCK_LINE.format(role=role) in capsys.readouterr().err
    assert calls == []


@pytest.mark.parametrize("lock", [True, None])
def test_lock_true_or_missing_probes(env, monkeypatch, lock):
    calls = _fake(monkeypatch)
    _cmd(env.sd, {"test": "maxapp x", **({} if lock is None else {"lock": lock})})
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
    assert calls == [("box", ["maxapp"])]


def test_missing_command_skips_machine(env, monkeypatch, capsys):
    _fake(monkeypatch, ["maxapp"])
    _cmd(env.sd, {"test": "maxapp remote 'pytest'"})
    workers(env, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert ("placement: implementer worker skips box: its test command cannot start there "
            "(command not found: maxapp) (#1265)") in capsys.readouterr().err


def test_next_candidate_when_first_lacks_command(env, monkeypatch):
    calls = _fake(monkeypatch, lambda label: ["maxapp"] if label == "box" else [])
    _cmd(env.sd, {"test": "maxapp x"})
    _two_boxes(env, monkeypatch)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "box2"
    assert [c[0] for c in calls] == ["box", "box2"]


@pytest.mark.parametrize("data, words", [
    ({"test": "maxapp remote --timeout 40 'uv run pytest'"}, ["maxapp"]),
    ({"test": "FOO=1 BAR=2 uv run pytest", "test_file": "uv run pytest {files}"}, ["uv"]),
    ({"test": "make test", "test_file": "pytest {files}", "setup": "npm ci"}, ["make", "npm", "pytest"]),
    ({"test": "./scripts/test.sh"}, []),
    ({"test": "scripts/test.sh"}, []),
    ({"test": "~/bin/runner x"}, ["~/bin/runner"]),
    ({"test": "/opt/tools/runner x"}, ["/opt/tools/runner"]),
    ({"test": "(cd sub && make)"}, []),
    ({"test": "unterminated 'quote"}, ["unterminated"]),
    ({"test": ["pytest"]}, []),
    ({"test": ""}, []),
])
def test_probe_words(env, data, words):
    _cmd(env.sd, data)
    assert fleet_placement.probe_words(env.sd, env.proj) == words


def test_probe_words_skip_mapped_paths(env):
    root = Path(fleet_placement.__file__).resolve().parents[3]
    _cmd(env.sd, {"test": f"{env.proj}/scripts/t.sh", "test_file": f"{root}/x/y.py"})
    assert fleet_placement.probe_words(env.sd, env.proj) == []


def test_test_cmd_prefers_run_folder(env, tmp_path):
    run = tmp_path / "run"; run.mkdir()
    _cmd(run, {"test": "a"})
    _cmd(env.sd, {"test": "b"})
    assert fleet_placement.test_cmd(run, env.proj)["test"] == "a"
    (run / "test-cmd.json").unlink()
    assert fleet_placement.test_cmd(run, env.proj)["test"] == "b"
    (env.sd / "test-cmd.json").unlink()
    assert fleet_placement.test_cmd(run, env.proj) == {}
    _cmd(run, [1])
    assert fleet_placement.test_cmd(run, env.proj) == {}


def _remote_fakes(monkeypatch, result):
    seen = {"run": [], "closed": []}

    def run_script(label, cwd, script, out, title):
        seen["run"].append((label, cwd, script, out, title))
        return "ws1"
    monkeypatch.setattr(fleet_remote, "plugin", lambda label, root: PLUGIN)
    monkeypatch.setattr(fleet_remote_shell, "run_script", run_script)
    monkeypatch.setattr(fleet_remote_shell, "script_result", lambda label, out: result)
    monkeypatch.setattr(fleet_remote_shell, "close_script", lambda label, ws: seen["closed"].append((label, ws)))
    return seen


def test_probe_remote_script_and_parse(monkeypatch):
    seen = _remote_fakes(monkeypatch, (0, "maxapp\n"))
    seen_os = fleet_placement._probe_remote("box", ["maxapp", "~/bin/runner"])
    assert seen_os == (["maxapp"], "")
    (label, cwd, script, out, title), = seen["run"]
    assert script == ('echo "os $(uname -s)"; command -v maxapp >/dev/null 2>&1 || echo maxapp; '
                      'command -v "$HOME"/bin/runner >/dev/null 2>&1 || echo \'~/bin/runner\'')
    assert (label, cwd, title) == ("box", PLUGIN, "sl:probe")
    assert re.fullmatch(re.escape(PLUGIN) + r"/\.superlite/probe/[0-9a-f]{12}\.out", out)
    assert seen["closed"] == [("box", "ws1")]


def test_probe_remote_parses_os_row(monkeypatch):
    _remote_fakes(monkeypatch, (0, "os Darwin\nmaxapp\n"))
    assert fleet_placement._probe_remote("box", ["maxapp", "uv"]) == (["maxapp"], "Darwin")


def test_probe_remote_timeout_and_exit(monkeypatch):
    seen = _remote_fakes(monkeypatch, None)
    monkeypatch.setattr(fleet_placement, "PROBE_S", 0)
    with pytest.raises(TimeoutError):
        fleet_placement._probe_remote("box", ["maxapp"])
    assert seen["closed"] == [("box", "ws1")]
    seen = _remote_fakes(monkeypatch, (3, ""))
    with pytest.raises(RuntimeError, match="exit 3"):
        fleet_placement._probe_remote("box", ["maxapp"])
    assert seen["closed"] == [("box", "ws1")]


def test_fleet_md_bullet():
    lines = (REPO / "docs" / "fleet.md").read_text(encoding="utf-8").splitlines()
    assert len([x for x in lines if all(s in x for s in ("(#1265)", '"lock": false', "probe.json", "(#1362)"))]) == 1


@pytest.mark.parametrize("role", ["implementer", "fixer", "package-reviewer"])
def test_lock_false_probes_test_file_only(env, monkeypatch, capsys, role):
    calls = _fake(monkeypatch)
    _cmd(env.sd, {"test": "maxapp remote x", "test_file": "uv run pytest {files}", "lock": False})
    workers(env, None, None, None, None, None)
    assert fleet_placement.choose(env.sd, role, env.proj, now=1.0) == "box"
    assert calls == [("box", ["uv"])]
    assert fleet_placement.LOCK_LINE.format(role=role) not in capsys.readouterr().err


def test_lock_false_setup_probed(env, monkeypatch):
    calls = _fake(monkeypatch)
    _cmd(env.sd, {"test": "maxapp remote x", "test_file": "uv run pytest {files}", "setup": "npm ci", "lock": False})
    workers(env, None, None, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
    assert calls == [("box", ["npm", "uv"])]


def test_lock_false_wrapper_test_file_stays_local(env, monkeypatch, capsys):
    _fake(monkeypatch, ["maxapp"])
    _cmd(env.sd, {"test": "maxapp remote x", "test_file": "maxapp remote y {files}", "lock": False})
    workers(env, None, None, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None
    err = capsys.readouterr().err
    skip = "placement: implementer worker skips box: its test command cannot start there (command not found: maxapp) (#1265)"
    assert skip in err
    assert fleet_placement.LOCK_LINE.format(role="implementer") in err[err.index(skip):]


@pytest.mark.parametrize("tf", [None, "", "  ", ["uv"]], ids=["missing", "empty", "blank", "list"])
def test_lock_false_blank_test_file_stays_local(env, monkeypatch, capsys, tf):
    calls = _fake(monkeypatch)
    _cmd(env.sd, {"test": "maxapp remote x", "lock": False, **({} if tf is None else {"test_file": tf})})
    workers(env, None, None, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert fleet_placement.LOCK_LINE.format(role="implementer") in capsys.readouterr().err
    assert calls == []


def test_lock_false_no_candidate_no_line(env, monkeypatch, capsys):
    calls = _fake(monkeypatch)
    _cmd(env.sd, {"test": "maxapp remote x", "test_file": "uv run pytest {files}", "lock": False})
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert calls == []
    assert fleet_placement.LOCK_LINE.format(role="implementer") not in capsys.readouterr().err


def test_lock_false_relative_test_file_no_probe(env, monkeypatch):
    calls = _fake(monkeypatch)
    _cmd(env.sd, {"test": "maxapp remote x", "test_file": "./scripts/t.sh {files}", "lock": False})
    workers(env, None, None, None, None, None)
    assert fleet_placement.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
    assert calls == []


def test_probe_words_keys(env):
    _cmd(env.sd, {"test": "maxapp x", "test_file": "uv run {files}"})
    assert fleet_placement.probe_words(env.sd, env.proj, keys=fleet_placement.LOCK_KEYS) == ["uv"]
    assert fleet_placement.probe_words(env.sd, env.proj) == ["maxapp", "uv"]


# --- fleet_shared_lock_1364 -----------------------------------------------------------------------------------------
# A path the lead brief lists as a shared machine-wide path passes the #1015 check (#1364).

@pytest.fixture
def shared(fleet_io_world, tmp_path):
    other = tmp_path / "other"; other.mkdir()
    (other / "x.lock").write_text(""); (other / "x.lock2").write_text("")
    briefs = fleet_io_world.sd / "briefs"; briefs.mkdir()
    (briefs / "lead.md").write_text(backlog_brief.REF_SHARED.format(items=str(other / "x.lock")) + "\n")
    return other


def _check(world, text):
    b = world.sd / "briefs" / "b.md"; b.write_text(text)
    return io.brief_refusal(world.sd, b, "implementer"), io.brief_outside(text, world.proj, world.sd)


def test_shared_lock_path_passes(fleet_io_world, shared):
    assert _check(fleet_io_world, f"Run under lockf {shared}/x.lock.\n") == (None, [])


def test_shared_lock_other_path_still_refused(fleet_io_world, shared):
    why, out = _check(fleet_io_world, f"Run under {shared}/x.lock and {shared}/x.lock2 now.\n")
    assert out == [f"{shared}/x.lock2"]
    assert why is not None and f"{shared}/x.lock2;" in why


def test_shared_lock_in_packet(fleet_io_world, shared):
    packet = f"# Review packet\n- incident T1: waited on {shared}/x.lock (flaky)\n"
    assert _check(fleet_io_world, packet) == (None, [])


# --- fleet_signed_out_782 -------------------------------------------------------------------------------------------
# #782: a worker that stands on Claude Code's sign-in screen marks its account signed out; spawn retries once on another account.

REAL_SIGNED_OUT = os.environ.get("SUPERLITE_REAL") == "1"
SIGN_IN = " Select login method:\n\n ❯ 1. Claude account with subscription\n"
PASTE = "│ Paste code here if prompted >  │\n"
PROMPT = "> \n"
MARKS = ("Select login method:", "Paste code here if prompted")


@pytest.fixture
def detector(monkeypatch):
    """T1's detector as its e.g. lines state it, so the tests hold before and after T1 commits."""
    def fake(screen):
        return any(l.strip(" \t│┃╭╮╰╯─❯>").startswith(MARKS) for l in screen.splitlines())
    monkeypatch.setattr(fleet_cli.ac, "sign_in_screen", fake, raising=False)


def nm(w, wid):
    return fleet_cli.fs.agent_name(w.sd, wid)


def screens(w, scripted):
    """read_screen answers each worker from its list (the last entry repeats); other workers keep the fake's screen."""
    orig, seen = w.fh.read_screen, {}
    lists = {nm(w, k): v for k, v in scripted.items()}
    def read(name, lines=40, source="visible"):
        if name not in lists:
            return orig(name, lines, source)
        i = seen.get(name, 0)
        seen[name] = i + 1
        return lists[name][min(i, len(lists[name]) - 1)]
    w.fh.read_screen = read


def data(w):
    return json.loads((w.sd / "fleet.json").read_text())


@pytest.mark.skipif(REAL_SIGNED_OUT, reason="scripted screens need the in-process fake")
@pytest.mark.usefixtures("detector")
def test_one_turn_signed_out_retries_other_account(two, capsys):
    capsys.readouterr()
    screens(two, {"W1": [SIGN_IN], "W2": [PROMPT]})
    w = fleet_cli.spawn(two.sd, two.plan, "sonnet", two.proj, role="research")
    assert (w["id"], w["account"]) == ("W2", "a2")
    cap = capsys.readouterr()
    assert "W1 account a1 signed out: Claude Code sign-in screen; retrying on account a2" in cap.err.splitlines()
    d = data(two)
    assert d["workers"]["W1"]["state"] == "blocked" and "a1" in d["signed_out"]
    assert ("close_pane", d["workers"]["W1"]["pane_id"]) in two.fh.calls
    assert not [c for c in two.fh.calls if c[0] == "prompt" and c[1] == nm(two, "W1")]


@pytest.mark.skipif(REAL_SIGNED_OUT, reason="scripted screens need the in-process fake")
@pytest.mark.usefixtures("detector")
def test_prime_signed_out_retries_other_account(two, capsys):
    capsys.readouterr()
    screens(two, {"W1": [PROMPT, PASTE], "W2": ["READY\n"]})
    w = fleet_cli.spawn(two.sd, two.plan, "sonnet", two.proj)
    assert (w["id"], w["account"]) == ("W2", "a2")
    cap = capsys.readouterr()
    assert f"W2 account=a2 pane={w['pane_id']}" in cap.out
    assert "W1 account a1 signed out: Claude Code sign-in screen; retrying on account a2" in cap.err
    assert "a1" in data(two)["signed_out"]


@pytest.mark.skipif(REAL_SIGNED_OUT, reason="scripted screens need the in-process fake")
@pytest.mark.usefixtures("detector")
def test_only_account_signed_out_blocks(world, monkeypatch, capsys):
    world.usage["accounts"][:] = [acc("a1", 1, weekly_all=3)]
    monkeypatch.setattr(fleet_cli.ac, "read_listing", lambda env=None: {"accounts": [{"name": "a1", "dir": "/u/.claude-a1"}]})
    fleet_cli.main(["on", "--accounts", "a1"]); capsys.readouterr()
    screens(world, {"W1": [SIGN_IN]})
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj, role="research")
    out = capsys.readouterr().out
    assert e.value.code == 3
    assert "BLOCKED: no account with headroom" in out and "a1: signed out (Claude Code sign-in screen)" in out
    assert "account=" not in out


@pytest.mark.skipif(REAL_SIGNED_OUT, reason="scripted screens need the in-process fake")
@pytest.mark.usefixtures("detector")
def test_signed_out_retry_also_signed_out(two, capsys):
    capsys.readouterr()
    screens(two, {"W1": [SIGN_IN], "W2": [SIGN_IN]})
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(two.sd, two.plan, "sonnet", two.proj, role="research")
    assert e.value.code == 3
    last = capsys.readouterr().out.splitlines()[-1]
    assert last == ("BLOCKED: W2 account a2 signed out: Claude Code sign-in screen; sign in once "
                    "(CLAUDE_CONFIG_DIR=/u/.claude-a2 claude, then /login), then rerun; retried after W1 on a1")
    assert set(data(two)["signed_out"]) == {"a1", "a2"}


@pytest.mark.skipif(REAL_SIGNED_OUT, reason="scripted screens need the in-process fake")
@pytest.mark.usefixtures("detector")
def test_choose_account_skips_marked_within_ttl(two, monkeypatch):
    fleet_cli.mark_signed_out(two.sd, "a1")
    stamp = data(two)["signed_out"]["a1"]
    assert fleet_cli.SIGNED_OUT_TTL_MS == 900000
    assert fleet_cli.signed_out_accounts(two.sd, stamp + 60000) == {"a1"}
    assert fleet_cli.signed_out_accounts(two.sd, stamp + 960000) == set()
    monkeypatch.setattr(fleet_cli.time, "time", lambda: (stamp + 60000) / 1000)
    assert fleet_cli.choose_account(two.sd, "sonnet", {})[0] == "a2"
    monkeypatch.setattr(fleet_cli.time, "time", lambda: (stamp + 960000) / 1000)
    assert fleet_cli.choose_account(two.sd, "sonnet", {})[0] == "a1"


@pytest.mark.skipif(REAL_SIGNED_OUT, reason="scripted screens need the in-process fake")
@pytest.mark.usefixtures("detector")
def test_normal_screen_marks_nothing(two):
    screens(two, {"W1": [PROMPT]})
    assert fleet_cli.spawn(two.sd, two.plan, "sonnet", two.proj, role="research")["id"] == "W1"
    assert not data(two).get("signed_out")


# --- fleet_trees_614 ------------------------------------------------------------------------------------------------
# fleet stop drops the worker's tree; fleet spawn gates the disk (#614).

def _git_proj(world):
    for a in (["init", "-q"], ["config", "user.email", "a@b"], ["config", "user.name", "n"],
              ["commit", "-q", "--allow-empty", "-m", "i"]):
        subprocess.run(["git", "-C", str(world.proj), *a], check=True, capture_output=True)


def _on_and_spawn(world):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    return fleet.spawn(world.sd, world.plan, "sonnet", world.proj)


def test_stop_drops_the_worker_tree(world):
    _git_proj(world)
    _on_and_spawn(world)
    trees.prepare(world.proj, "worker-W1", [])
    assert trees.tree_path(world.proj, "worker-W1").is_dir()
    assert fleet.stop(world.sd, ["W1"]) == ["W1"]
    assert not trees.tree_path(world.proj, "worker-W1").exists()


def test_stop_keeps_a_busy_worker_tree(world):
    _git_proj(world)
    _on_and_spawn(world)
    trees.prepare(world.proj, "worker-W1", [])
    (world.proj / trees.TREES / f"worker-W1.busy.{os.getpid()}").write_text("")
    fleet.stop(world.sd, ["W1"])
    assert trees.tree_path(world.proj, "worker-W1").is_dir()


def test_spawn_refused_below_floor_opens_no_pane(world, monkeypatch, capsys):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "1000000")
    world.fh.calls.clear()
    assert fleet.main(["spawn", "--tier", "sonnet"]) == 3
    out = capsys.readouterr().out
    assert out.startswith("BLOCKED: fleet spawn: disk: ")
    assert world.fh.calls == []


def test_spawn_warns_below_warn_level(world, monkeypatch, capsys):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    capsys.readouterr()
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "1000000")
    assert fleet.main(["spawn", "--tier", "sonnet"]) == 0
    cap = capsys.readouterr()
    assert "fleet: disk: WARNING: " in cap.err
    assert "W1 account=" in cap.out


def test_for_dispatch_not_gated_twice(world, monkeypatch):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    from superlite.gitops import trees as t
    calls = []
    monkeypatch.setattr(t, "disk_gate", lambda p: calls.append(p) or ("ok", ""))
    monkeypatch.setattr(fleet, "for_dispatch", lambda *a, **k: 0)
    assert fleet.main(["spawn", "--for-dispatch", "--plan", str(world.plan)]) == 0
    assert calls == []


# --- fleet_usage_unknown_917 ----------------------------------------------------------------------------------------
# #917: an account whose usage cannot be read is unknown, not out of headroom: it takes its last good reading while that
# of any age, else the coordinator's own account goes ahead; BLOCKED only when every account is known full.

FAKE_ONLY = pytest.mark.skipif(REAL, reason="reads the in-process herdr fake's call list")


@FAKE_ONLY
def test_every_usage_unreadable_starts_on_the_coordinators_account(world, usage, capsys):
    usage["report"] = {"accounts": [unreadable("claude1", 1), unreadable("claude3", 3)]}
    w = fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert w["account"] == "claude3" and any(c[0] == "start_agent" for c in world.fh.calls)
    cap = capsys.readouterr()
    assert "BLOCKED" not in cap.out
    assert f"claude3: usage unreadable ({ERR.format('claude3')}), no stored reading; usable as the coordinator's own account" in cap.err.splitlines()


def test_a_recent_reading_stands_in_and_ranks_before_the_unknown_account(world, usage, capsys):
    remember("claude1", 10, weekly_all=5)
    usage["report"] = {"accounts": [unreadable("claude1", 1), unreadable("claude3", 3)]}
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude1"
    assert f"claude1: usage unreadable ({ERR.format('claude1')}); using its reading from 10 min ago" in capsys.readouterr().err.splitlines()


def test_a_recent_reading_over_its_limit_still_skips_the_account(world, usage):
    remember("claude1", 10, session=99)
    usage["report"] = {"accounts": [unreadable("claude1", 1), unreadable("claude3", 3)]}
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude3"


def test_an_old_reading_stands_in_whatever_its_age(world, usage, monkeypatch, capsys):
    remember("claude1", 40, weekly_all=5)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/u/.claude-elsewhere")
    usage["report"] = {"accounts": [unreadable("claude1", 1), unreadable("claude3", 3)]}
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude1"
    assert "using its reading from 40 min ago" in capsys.readouterr().err


def test_no_stored_reading_and_a_foreign_coordinator_block(world, usage, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/u/.claude-elsewhere")
    usage["report"] = {"accounts": [unreadable("claude1", 1), unreadable("claude3", 3)]}
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    out = capsys.readouterr().out
    assert e.value.code == 3 and f"claude1: usage unreadable: {ERR.format('claude1')}" in out.splitlines() and not world.fh.calls


def test_the_coordinators_account_signed_out_in_the_listing_gets_no_fallback(world, usage, monkeypatch):
    listing = {"accounts": [{"name": "claude1", "dir": DIRS["claude1"]}, {"name": "claude3", "dir": DIRS["claude3"], "signed_in": False}]}
    monkeypatch.setattr(fleet_cli.ac, "read_listing", lambda env=None: listing)
    usage["report"] = {"accounts": [unreadable("claude1", 1), unreadable("claude3", 3)]}
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3


def test_unreadable_coordinator_account_beats_one_known_over_its_limit(world, usage):
    usage["report"] = {"accounts": [acc("claude1", 1, session=99), unreadable("claude3", 3)]}
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude3"


def test_every_account_known_over_its_limit_still_blocks(world, usage, capsys):
    usage["report"] = {"accounts": [acc("claude1", 1, session=99), acc("claude3", 3, weekly_all=100)]}
    with pytest.raises(SystemExit) as e:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3 and "BLOCKED: no account with headroom" in capsys.readouterr().out and not world.fh.calls


def test_a_good_reading_is_remembered_and_passes_unchanged(world, usage):
    good = {"accounts": [acc("claude1", 1, weekly_all=7), acc("claude3", 3, weekly_all=3)]}
    usage["report"] = good
    assert fleet_cli.ac.read_usage() == good
    last = json.loads(fleet_cli.ac._store().read_text())
    assert set(last) == {"claude1", "claude3"} and last["claude1"]["account"]["limits"] == good["accounts"][0]["limits"]


def test_an_account_with_a_reading_ranks_before_an_unknown_one_with_fewer_workers():
    u = {"accounts": [acc("claude1", 1, weekly_all=80), {**acc("claude3", 3), "unknown": True}]}
    assert fleet_cli.ac.pick_account(u, ["claude1", "claude3"], running={"claude1": 4}) == "claude1"


def test_parallel_writers_keep_every_reading_and_leave_no_temp_file():
    import threading
    names = [f"claude{i}" for i in range(1, 9)]
    def write(name):
        for _ in range(15):
            fleet_cli.ac._remember({"accounts": [acc(name, int(name[-1]), weekly_all=1)]}, time.time())
    threads = [threading.Thread(target=write, args=(n,)) for n in names]
    for t in threads: t.start()
    for t in threads: t.join()
    store = fleet_cli.ac._store()
    assert set(json.loads(store.read_text())) == set(names)
    assert not list(store.parent.glob("*.tmp"))


# --- from test_accounts_billing_1864.py -----------------------------------------------------------------------
# #1864: an account whose claude-profile billing says its access ended (`ended`, or `ends` dated today or earlier) is
# skipped as `billing: access ended <date>`; the stored reading keeps billing and a fallback keeps the live billing.
ac = fleet.ac
D = date(2026, 12, 10)
ALLOWED = ["claude1", "claude3"]
ENDS_TODAY = {"state": "ends", "date": "2026-12-10"}


def billed(billing, name="claude3", n=3, **limits):
    a = acc(name, n, **limits)
    a["billing"] = billing
    return a


def pair(billing3=ENDS_TODAY):
    return {"accounts": [billed(billing3, weekly_all=3),
                         billed({"state": "renews", "date": "2026-12-20"}, "claude1", 1, weekly_all=65)]}


@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr(ac, "_today", lambda: D)


@pytest.fixture
def store_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    monkeypatch.setattr(ac, "read_listing", lambda env=None: {"accounts": []})


@pytest.mark.parametrize("billing,want", [
    ({"state": "ends", "date": "2026-12-10"}, "2026-12-10"),
    ({"state": "ends", "date": "2026-12-09"}, "2026-12-09"),
    ({"state": "ended", "date": "2026-12-01"}, "2026-12-01"),
    ({"state": "ended"}, "?"),
    ({"state": "ends", "date": "2026-12-11"}, None),
    ({"state": "renews", "date": "2026-12-10"}, None),
])
def test_access_ended_examples(billing, want):
    assert ac.access_ended({"billing": billing}, today=D) == want


@pytest.mark.parametrize("a", [
    {}, {"billing": None}, {"billing": "ends"}, {"billing": {"state": "ends"}},
    {"billing": {"state": "ends", "date": "soon"}}, {"billing": {"state": "ends", "date": 20261210}},
    {"billing": {"state": "ENDS", "date": "2026-12-01"}},
])
def test_access_ended_malformed_is_none(a):
    assert ac.access_ended(a, today=D) is None


def test_today_default(today):
    assert ac.access_ended({"billing": ENDS_TODAY}) == "2026-12-10"


def test_today_is_the_local_date():
    before = date.today()
    got = ac._today()
    assert before <= got <= date.today()


def test_pick_skips_ended_access_and_names_it(today):
    u = pair()
    assert ac.pick_account(u, ALLOWED) == "claude1"
    assert ac.reasons(u, ALLOWED) == ["claude3: billing: access ended 2026-12-10"]
    assert ac.skip_line(u, ALLOWED) == "accounts skipped: claude3 (billing: access ended 2026-12-10)"
    assert ac.pick_account(u, ["claude3"]) is None


def test_future_end_still_picked(today):
    assert ac.pick_account(pair({"state": "ends", "date": "2026-12-11"}), ALLOWED) == "claude3"


# An `ends` billing with `at` (claude-profile entries with a time) ends at that minute, not at 00:00 of its day: the
# account stays usable on its last day until then. Without a usable `at` the dated-day rule holds.
AT = "2026-12-10T19:03:00+01:00"
ENDS_AT = {"state": "ends", "date": "2026-12-10", "at": AT}


def clock(hour, minute=0):
    return datetime(2026, 12, 10, hour, minute, tzinfo=timezone(timedelta(hours=1)))


@pytest.mark.parametrize("billing,now,want", [
    (ENDS_AT, clock(12), None),
    (ENDS_AT, clock(19, 2), None),
    (ENDS_AT, clock(19, 3), "2026-12-10"),
    (ENDS_AT, clock(23), "2026-12-10"),
    ({"state": "ends", "at": AT}, clock(23), "2026-12-10"),
    ({"state": "ends", "date": "", "at": AT}, clock(23), "2026-12-10"),
    ({"state": "ended", "date": "2026-12-10", "at": "2026-12-10T23:59:00+01:00"}, clock(12), "2026-12-10"),
    ({"state": "ends", "date": "2026-12-10", "at": "soon"}, clock(12), "2026-12-10"),
    ({"state": "ends", "date": "2026-12-10", "at": "2026-12-10T19:03:00"}, clock(12), "2026-12-10"),
    ({"state": "ends", "date": "2026-12-10", "at": 1903}, clock(12), "2026-12-10"),
    ({"state": "ends", "date": "2026-12-11", "at": "2026-12-11T19:03:00+01:00"}, clock(12), None),
])
def test_access_ended_honours_the_end_minute(billing, now, want):
    assert ac.access_ended({"billing": billing}, today=D, now=now) == want


def test_now_is_aware_and_current():
    got = ac._now()
    assert got.tzinfo is not None and abs((datetime.now(timezone.utc) - got).total_seconds()) < 5


def test_pick_keeps_an_account_until_its_end_minute(today, monkeypatch):
    monkeypatch.setattr(ac, "_now", lambda: clock(12))
    assert ac.pick_account(pair(ENDS_AT), ALLOWED) == "claude3"
    assert ac.reasons(pair(ENDS_AT), ALLOWED) == []
    monkeypatch.setattr(ac, "_now", lambda: clock(19, 3))
    assert ac.pick_account(pair(ENDS_AT), ALLOWED) == "claude1"
    assert ac.reasons(pair(ENDS_AT), ALLOWED) == ["claude3: billing: access ended 2026-12-10"]


def test_billing_reason_before_others(today):
    unreadable = billed({"state": "ended", "date": "2026-12-01"})
    unreadable["error"] = "usage endpoint unavailable"
    signed_out = billed(ENDS_TODAY)
    signed_out.update(signed_out=True, error="not signed in")
    full = billed({"state": "ends", "date": "2026-12-09"}, weekly_all=100)
    assert ac._skip(unreadable) == "billing: access ended 2026-12-01"
    assert ac._skip(signed_out) == "billing: access ended 2026-12-10"
    assert ac._skip(full) == "billing: access ended 2026-12-09"


def test_sl_accounts_prints_billing_skip(today, monkeypatch, capsys):
    monkeypatch.setattr(ac, "read_usage", lambda env=None: pair())
    assert ac.main([]) == 0
    assert capsys.readouterr().out.splitlines() == ["claude3 skip billing: access ended 2026-12-10",
                                                    "claude1 ok 5h=0% weekly=65%"]


def test_stored_reading_keeps_billing(store_home, today):
    live = billed(ENDS_TODAY, weekly_all=3)
    live.update(email="a@b.c", plan="Ultra")
    ac.with_fallback({"accounts": [live]})
    stored = json.loads(ac._store().read_text())["claude3"]["account"]
    assert stored["billing"] == ENDS_TODAY and "email" not in stored and "plan" not in stored
    (rebuilt,) = ac.with_fallback(None)["accounts"]
    assert rebuilt["billing"] == ENDS_TODAY
    assert ac._skip(rebuilt) == "billing: access ended 2026-12-10"


@pytest.mark.parametrize("live,want", [
    ({"state": "ended", "date": "2026-12-10"}, {"state": "ended", "date": "2026-12-10"}),
    (None, {"state": "renews", "date": "2026-12-20"}),
])
def test_fallback_keeps_live_billing(store_home, live, want):
    ac.with_fallback({"accounts": [billed({"state": "renews", "date": "2026-12-20"}, weekly_all=3)]})
    failed = billed(live)
    failed.update(error="usage endpoint unavailable", limits=[])
    (got,) = ac.with_fallback({"accounts": [failed]})["accounts"]
    assert got["stale_s"] is not None and got["billing"] == want


def test_spawn_skips_ended_account(world, usage, today, capsys):  # noqa: F811
    usage["report"] = {"accounts": [billed(ENDS_TODAY, "claude1", 1, weekly_all=5), acc("claude3", 3, weekly_all=50)]}
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude3"
    assert "accounts skipped: claude1 (billing: access ended 2026-12-10)" in capsys.readouterr().err
