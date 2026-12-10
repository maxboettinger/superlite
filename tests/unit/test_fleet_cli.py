"""The fleet command line and its docs."""
import json
import os
import pytest
import re
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from _fixtures import FIXTURES
from helpers import make_plan, SCRIPTS
from helpers.fleet import _go, acc, dwld, FakeHerdr, fleet, lim, LIMIT_KEYS, REAL, world

from unit.fleet_support import _three_accounts, env_placement_signed_out, two, WHY

from superlite.core import run_config
from superlite.fleet import (
    adapters as fleet_adapters, cli as fleet_cli, io as fleet_io, panes as fleet_panes, placement as fleet_placement,
    remote_account as fleet_remote_account, remote_worker as fleet_remote_worker, state as fleet_state,
    waits as fleet_waits, wire as fleet_wire, worker_backend,
)


# --- fleet ----------------------------------------------------------------------------------------------------------

def test_spawn_records_launch_pool_and_state(world, capsys):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"])
    r = fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert r["id"] == "W1" and r["account"] == "claude3" and r["pane_id"] == "w6:p1"
    assert "W1 account=claude3 pane=w6:p1 agent=superlite:implementer" in capsys.readouterr().out
    launch = [json.loads(l) for l in (world.sd / "metrics.jsonl").read_text().splitlines()][0]
    assert launch["ev"] == "launch" and launch["agent_id"] == "W1" and launch["type"] == "fleet:superlite:implementer"
    pool = json.loads((world.sd / "pool.json").read_text())["agents"][0]
    assert (pool["id"], pool["backend"], pool["account"], pool["tier"]) == ("W1", "herdr", "claude3", "sonnet")
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "ready"


def test_worker_env_contents(world):
    env = fleet_cli.worker_env(world.sd, "W1", "superlite:implementer", "/u/.claude-account3", {"CLAUDE_CODE_PLUGIN_CACHE_DIR": "/u/.claude/plugins", "HOME": "/u"})
    assert env == {"CLAUDE_CONFIG_DIR": "/u/.claude-account3", "SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_FLEET_AGENT": "superlite:implementer",
                   "SUPERLITE_STATE_DIR": str(world.sd.resolve()), "SUPERLITE_FINAL_REVIEW": "off", "CLAUDE_CODE_PLUGIN_CACHE_DIR": "/u/.claude/plugins"}


def test_gh_config_dir_reaches_workers_and_leads_only_when_set(world, tmp_path):
    """A sealed golden run sets GH_CONFIG_DIR to an empty folder: herdr's explicit --env list must carry it to the lead and its workers."""
    from superlite.fleet import lead as fleet_lead
    m, l = tmp_path / "m", tmp_path / "wt"
    for base, want in (({"HOME": "/u", "GH_CONFIG_DIR": "/empty"}, {"GH_CONFIG_DIR": "/empty"}), ({"HOME": "/u"}, {})):
        w = fleet_cli.worker_env(world.sd, "W1", "superlite:implementer", "/u/.claude", base)
        ld = fleet_lead.lead_env(m, l, "W2", "/u/.claude", base, [])
        assert {k: v for k, v in w.items() if k == "GH_CONFIG_DIR"} == want
        assert {k: v for k, v in ld.items() if k == "GH_CONFIG_DIR"} == want


def _spawn_env(world, monkeypatch, accounts, env):
    seen = {}
    real = fleet_cli.worker_env
    monkeypatch.setattr(fleet_panes, "worker_env", lambda *a: seen.setdefault("env", real(*a)))
    fleet_cli.main(["on"] + (["--accounts", accounts] if accounts else [])); fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj, env=env)
    return seen["env"]


def test_current_account_on_the_default_dir_leaves_config_dir_unset(world, monkeypatch):
    """CLAUDE_CONFIG_DIR=~/.claude makes Claude Code start first-run onboarding; the default dir is chosen by not setting it."""
    monkeypatch.setattr(fleet_cli.ac, "read_usage", lambda env=None: {}); monkeypatch.setattr(fleet_cli.ac, "read_listing", lambda env=None: {})
    assert "CLAUDE_CONFIG_DIR" not in _spawn_env(world, monkeypatch, "", {"HOME": "/u"})


def test_current_account_keeps_the_coordinators_config_dir(world, monkeypatch):
    assert _spawn_env(world, monkeypatch, "current", {"HOME": "/u", "CLAUDE_CONFIG_DIR": "/u/.claude-account1"})["CLAUDE_CONFIG_DIR"] == "/u/.claude-account1"


def test_named_account_on_the_default_dir_leaves_config_dir_unset(world, monkeypatch):
    monkeypatch.setattr(fleet_cli.ac, "read_listing", lambda env=None: {"accounts": [{"name": "claude3", "dir": "/u/.claude"}]})
    assert "CLAUDE_CONFIG_DIR" not in _spawn_env(world, monkeypatch, "claude3", {"HOME": "/u"})


@pytest.mark.skipif(REAL, reason="scripted failure needs the in-process fake")
def test_spawn_accepts_trust_dialog(world):
    fleet_cli.main(["on"]); world.fh.start_error = "agent_not_ready"; world.fh.screen = "Quick safety check\n > No, exit\n   Yes, I trust this folder\n"
    world.fh.screen_after = "READY"
    r = fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    names = [c[0] for c in world.fh.calls]
    assert names[:5] == ["create_workspace", "start_agent", "read_screen", "send_keys", "wait_state"] and r["id"] == "W1"
    assert ("send_keys", fleet_cli.fs.agent_name(world.sd, "W1"), ["Down", "Enter"]) in world.fh.calls


@pytest.mark.skipif(REAL, reason="scripted failure needs the in-process fake")
def test_spawn_login_screen_is_blocked(world, capsys):
    fleet_cli.main(["on"]); world.fh.start_error = "agent_not_ready"; world.fh.screen = "Select login method\n"
    with pytest.raises(SystemExit) as e: fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3 and capsys.readouterr().out.startswith("BLOCKED: W1 account claude3")
    assert ("close_pane", "w6:p1") in world.fh.calls and not any(c[0] == "send_keys" for c in world.fh.calls)
    assert (world.sd / "fleet" / "screens" / "W1.txt").read_text().startswith("Select login")


@pytest.mark.skipif(REAL, reason="scripted screen needs the in-process fake")
def test_spawn_without_ready_is_blocked(world, capsys):
    fleet_cli.main(["on"]); world.fh.screen = "something else\n"
    with pytest.raises(SystemExit) as e: fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3 and "no READY" in capsys.readouterr().out
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "blocked"


@pytest.mark.skipif(REAL, reason="call order is read from the in-process fake")
def test_second_spawn_splits_right_then_down(world):
    fleet_cli.main(["on"])
    for _ in range(3): fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    splits = [c for c in world.fh.calls if c[0] == "split_pane"]
    assert [s[1:] for s in splits] == [("w6:p1", "right"), ("w6:p1", "down")]
    assert json.loads((world.sd / "fleet.json").read_text())["workspace_id"] == "w6"


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_haiku_tier_uses_haiku_agent_and_prime(world):
    fleet_cli.main(["on"]); fleet_cli.spawn(world.sd, world.plan, "haiku", world.proj)
    start = next(c for c in world.fh.calls if c[0] == "start_agent"); prompt = next(c for c in world.fh.calls if c[0] == "prompt")
    assert "--agent" in start[2] and start[2][start[2].index("--agent") + 1] == "superlite:implementer-haiku" and "haiku" in start[2]
    assert "--disallowedTools" in start[2] and "prime-haiku.md" in prompt[2]


def test_no_account_is_blocked_exit_3(world, monkeypatch, capsys):
    fleet_cli.main(["on", "--accounts", "claude1"])
    monkeypatch.setattr(fleet_cli.ac, "read_usage", lambda env=None: {"accounts": [acc("claude1", 1, session=99)]})
    with pytest.raises(SystemExit) as e: fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3 and "BLOCKED: no account with headroom" in capsys.readouterr().out and not world.fh.calls


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_stop_all_closes_everything(world, capsys):
    fleet_cli.main(["on"]); fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj); fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert fleet_cli.stop(world.sd, all_=True) == ["W1", "W2"]
    kinds = [c[0] for c in world.fh.calls]; assert kinds.count("close_pane") == 2 and kinds.count("exit_agent") == 2 and kinds[-1] == "close_workspace"
    data = json.loads((world.sd / "fleet.json").read_text())
    assert all(w["state"] == "stopped" for w in data["workers"].values()) and data["workspace_id"] is None
    assert json.loads((world.sd / "pool.json").read_text())["agents"] == []


def test_on_off_status(world, capsys):
    assert fleet_cli.main(["status"]) == 0 and "fleet: off" in capsys.readouterr().out
    fleet_cli.main(["on", "--accounts", "claude1,claude3"]); assert json.loads((world.sd / "fleet.json").read_text())["accounts"] == ["claude1", "claude3"]
    fleet_cli.main(["status"]); assert "fleet: on" in capsys.readouterr().out
    fleet_cli.main(["off"]); assert not (world.sd / "fleet.json").exists()


def test_on_uses_env_accounts(world, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_ACCOUNTS", "claude1, claude3")
    fleet_cli.main(["on"]); assert json.loads((world.sd / "fleet.json").read_text())["accounts"] == ["claude1", "claude3"]
    fleet_cli.main(["on", "--accounts", "claude2"]); assert json.loads((world.sd / "fleet.json").read_text())["accounts"] == ["claude2"]


@pytest.mark.skipif(REAL, reason="scripted failure needs the in-process fake")
def test_prime_error_is_blocked_not_traceback(world, capsys):
    fleet_cli.main(["on"])
    def boom(*a, **k): raise world.fh.HerdrError("agent_prompt_stalled", "stalled")
    world.fh.prompt = boom
    with pytest.raises(SystemExit) as e: fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3 and "BLOCKED: W2" in capsys.readouterr().out and ("close_pane", "w6:p1") in world.fh.calls
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "blocked"


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_prime_timeout_and_launch_desc(world):
    fleet_cli.main(["on"]); seen = []
    orig = world.fh.prompt
    world.fh.prompt = lambda n, t, u, ms: (seen.append(ms), orig(n, t, u, ms))[1]
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert seen == [180000]
    launch = json.loads((world.sd / "metrics.jsonl").read_text().splitlines()[0])
    assert launch["desc"] == "fleet worker claude3 pane w6:p1"


@pytest.mark.skipif(REAL, reason="scripted failure needs the in-process fake")
def test_spawn_herdr_missing_is_blocked(world, capsys):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"])
    world.fh.create_error = "missing"
    with pytest.raises(SystemExit) as ei:
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert ei.value.code == 3
    assert capsys.readouterr().out.startswith("BLOCKED:")


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_spawn_after_stop_w1_splits_live_pane(world):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"])
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    w2 = fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    fleet_cli.stop(world.sd, ["W1"])
    world.fh.calls.clear()
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    splits = [c for c in world.fh.calls if c[0] == "split_pane"]
    assert splits and splits[0][1] == w2["pane_id"] and splits[0][1] != "w6:p1"


@pytest.mark.skipif(REAL, reason="call order is read from the in-process fake")
def test_parallel_spawns_create_one_workspace(world):
    import threading
    fleet_cli.main(["on"])
    ids, errs = [], []
    def go():
        try: ids.append(fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"])
        except BaseException as e: errs.append(e)
    ts = [threading.Thread(target=go) for _ in range(2)]
    for t in ts: t.start()
    for t in ts: t.join()
    assert not errs and len(set(ids)) == 2
    names = [c[0] for c in list(world.fh.calls)]
    assert names.count("create_workspace") == 1 and names.count("split_pane") == 1
    assert set(json.loads((world.sd / "fleet.json").read_text())["workers"]) == set(ids)
    assert {a["id"] for a in json.loads((world.sd / "pool.json").read_text())["agents"]} == set(ids)


@pytest.mark.skipif(REAL, reason="scripted failure needs the in-process fake")
def test_dead_source_pane_is_stopped_and_spawn_retries(world):
    fleet_cli.main(["on"])
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj); w2 = fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    world.fh.calls.clear(); world.fh.split_error = "pane_not_found"
    w3 = fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    splits = [c for c in world.fh.calls if c[0] == "split_pane"]
    assert [s[1] for s in splits] == ["w6:p1", w2["pane_id"]]
    workers = json.loads((world.sd / "fleet.json").read_text())["workers"]
    assert workers["W1"]["state"] == "stopped" and workers["W2"]["state"] == "ready" and workers[w3["id"]]["state"] == "ready"
    assert {a["id"] for a in json.loads((world.sd / "pool.json").read_text())["agents"]} == {"W2", "W3"}


@pytest.mark.skipif(REAL, reason="scripted failure needs the in-process fake")
def test_dead_only_pane_recreates_workspace(world):
    fleet_cli.main(["on"]); fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    world.fh.split_error = "pane_not_found"
    r = fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert [c[0] for c in world.fh.calls].count("create_workspace") == 2 and r["id"] == "W2"
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "stopped"


@pytest.mark.skipif(REAL, reason="scripted screen needs the in-process fake")
def test_echoed_prime_prompt_is_not_ready(world, capsys):
    fleet_cli.main(["on"]); world.fh.screen = "❯ Read /x/.superlite/prime.md, then reply READY\n"
    with pytest.raises(SystemExit) as e: fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3 and "no READY" in capsys.readouterr().out


@pytest.mark.skipif(REAL, reason="scripted screen needs the in-process fake")
def test_echoed_prompt_plus_answer_is_ready(world):
    fleet_cli.main(["on"]); world.fh.screen = "❯ Read /x/.superlite/prime.md, then reply READY\n\n⏺ READY\n"
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1"


def _no_profile(world, monkeypatch):
    monkeypatch.setenv("SUPERLITE_CLAUDE_PROFILE_BIN", "/nonexistent/claude-profile")
    monkeypatch.setattr(fleet_cli.ac, "read_usage", lambda env=None: fleet_cli.ac._run("usage", env)); monkeypatch.setattr(fleet_cli.ac, "read_listing", lambda env=None: fleet_cli.ac._run("list", env))


def test_path_account_works_without_claude_profile(world, monkeypatch, capsys):
    _no_profile(world, monkeypatch)
    fleet_cli.main(["on", "--accounts", "/tmp/.claude-x"]); assert "warning" not in capsys.readouterr().err
    r = fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert r["account"] == ".claude-x" and "account=.claude-x" in capsys.readouterr().out


def test_named_account_without_claude_profile_is_blocked(world, monkeypatch, capsys):
    _no_profile(world, monkeypatch)
    fleet_cli.main(["on", "--accounts", "claude1"]); assert "claude-profile list unavailable" in capsys.readouterr().err
    with pytest.raises(SystemExit) as e: fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert e.value.code == 3 and "BLOCKED: no config dir for account claude1 (claude-profile list unavailable; pass a config dir path instead)" in capsys.readouterr().out


def test_current_account_spawns_although_usage_lists_other_accounts(world, capsys):
    fleet_cli.main(["on", "--accounts", "current"])
    r = fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj, env={"CLAUDE_CONFIG_DIR": "/u/.claude-cur"})
    assert r["account"] == "current" and "W1 account=current" in capsys.readouterr().out


def test_current_is_the_fallback_when_named_accounts_have_no_headroom(world, monkeypatch):
    monkeypatch.setattr(fleet_cli.ac, "read_usage", lambda env=None: {"accounts": [acc("claude1", 1, weekly_all=100)]})
    fleet_cli.main(["on", "--accounts", "claude1,current"])
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj, env={"CLAUDE_CONFIG_DIR": "/u/.claude-cur"})["account"] == "current"


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_spawn_and_stop_address_herdr_by_one_valid_agent_name(world):
    fleet_cli.main(["on"]); world.fh.start_error = "agent_not_ready"; world.fh.screen = "Yes, I trust this folder\n"; world.fh.screen_after = "READY"
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1"
    fleet_cli.stop(world.sd, ["W1"])
    by_name = ("start_agent", "read_screen", "send_keys", "wait_state", "prompt", "exit_agent")
    assert {c[0] for c in world.fh.calls if c[0] in by_name} == set(by_name)
    assert {c[1] for c in world.fh.calls if c[0] in by_name} == {fleet_cli.fs.agent_name(world.sd, "W1")}
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["name"] == fleet_cli.fs.agent_name(world.sd, "W1")


@pytest.mark.skipif(REAL, reason="scripted screen needs the in-process fake")
def test_ready_at_the_top_of_a_tall_fullscreen_pane_is_seen(world):
    fleet_cli.main(["on"]); world.fh.screen = "❯ Read /x/.superlite/prime.md, then reply READY\n\n⏺ READY\n" + "\n" * 62 + "❯\n  ⏵⏵ auto mode on\n"
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1"


@pytest.mark.skipif(REAL, reason="scripted failure needs the in-process fake")
def test_trust_dialog_at_the_top_of_a_tall_pane_is_accepted(world):
    fleet_cli.main(["on"]); world.fh.start_error = "agent_not_ready"; world.fh.screen = "Yes, I trust this folder\n" + "\n" * 70; world.fh.screen_after = "READY"
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1"


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_prime_prompt_also_settles_on_idle(world):
    """A pane the user is looking at settles as `idle`, never `done` (herdr 0.9.5)."""
    fleet_cli.main(["on"]); seen = []; world.fh.prompt_state = "idle"
    orig = world.fh.prompt
    world.fh.prompt = lambda n, t, u, ms: (seen.append(u), orig(n, t, u, ms))[1]
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["id"] == "W1" and set(seen[0]) == {"idle", "done", "blocked"}


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_stop_handles_a_worker_record_written_before_names_were_stored(world):
    """A fleet.json of 1.5.0 holds blocked workers without `name`; `fleet stop --all` and `fleet off` must still close them."""
    fleet_cli.main(["on"])
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W1"] = {"pane_id": "w6:p1", "account": "claude3", "agent": "superlite:implementer", "tier": "sonnet", "state": "blocked", "task": None}
    (world.sd / "fleet.json").write_text(json.dumps(data))
    assert fleet_cli.stop(world.sd, all_=True) == ["W1"] and ("exit_agent", fleet_cli.fs.agent_name(world.sd, "W1")) in world.fh.calls


def _accounts_in_fleet_json(world):
    return {k: v["account"] for k, v in json.loads((world.sd / "fleet.json").read_text())["workers"].items()}


def test_three_spawns_spread(world, monkeypatch):
    _three_accounts(world, monkeypatch)
    fleet_cli.main(["on"])
    for _ in range(3): fleet_cli.main(["spawn", "--tier", "sonnet"])
    assert _accounts_in_fleet_json(world) == {"W1": "claude1", "W2": "claude3", "W3": "claude2"}


def test_stopped_worker_frees_account(world, monkeypatch):
    _three_accounts(world, monkeypatch)
    fleet_cli.main(["on", "--accounts", "claude1,claude2"])
    assert [fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] for _ in range(2)] == ["claude1", "claude2"]
    fleet_cli.stop(world.sd, ["W2"])  # claude2 now runs nothing; counting the stopped worker would tie 1:1 and pick claude1 by its lower weekly
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude2"


def test_blocked_worker_holds_no_account(world, monkeypatch):
    _three_accounts(world, monkeypatch)
    fleet_cli.main(["on", "--accounts", "claude1,claude2"])
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W1"] = {"name": "sl-proj-w1", "pane_id": "w6:p1", "account": "claude1", "agent": "superlite:implementer", "tier": "sonnet", "state": "blocked", "task": None}
    data["next"] = 2; (world.sd / "fleet.json").write_text(json.dumps(data))
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude1"


def test_spawn_passes_its_tier_to_the_account_choice(world, monkeypatch):
    seen = []
    real = fleet_cli.ac.pick_account
    monkeypatch.setattr(fleet_cli.ac, "pick_account", lambda usage, allowed, running=None, tier=None, alias=None: (seen.append((dict(running or {}), tier)), real(usage, allowed, running, tier, alias))[1])
    fleet_cli.main(["on"]); fleet_cli.spawn(world.sd, world.plan, "haiku", world.proj); fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert seen == [({}, "haiku"), ({"claude3": 1}, "sonnet")]


def test_scoped_limit_of_the_workers_model_blocks_the_account(world, monkeypatch, capsys):
    usage = {"accounts": [acc("claude1", 1, lim("weekly_scoped", 70, "Sonnet", 70), weekly_all=1), acc("claude3", 3, weekly_all=50)]}
    monkeypatch.setattr(fleet_cli.ac, "read_usage", lambda env=None: usage)
    fleet_cli.main(["on"])
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude3"
    assert fleet_cli.spawn(world.sd, world.plan, "haiku", world.proj)["account"] == "claude1"


def test_fixtures_use_real_shape(world):
    limits = [l for a in world.usage["accounts"] for l in a["limits"]]
    assert limits and all(set(l) == LIMIT_KEYS for l in limits)


def test_status_hides_stopped_rows(world, capsys):
    fleet_cli.main(["on"]); fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj); fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W3"] = {"name": "sl-proj-w3", "pane_id": "w6:p9", "account": "claude1", "agent": "superlite:implementer", "tier": "sonnet", "state": "blocked", "task": None}
    (world.sd / "fleet.json").write_text(json.dumps(data))
    fleet_cli.stop(world.sd, ["W1"]); capsys.readouterr()
    fleet_cli.main(["status"]); out = capsys.readouterr().out
    assert "fleet: on" in out and "W2 ready" in out and "W1" not in out and "W3" not in out
    fleet_cli.main(["status", "--all"]); out = capsys.readouterr().out
    assert "W1 stopped" in out and "W2 ready" in out and "W3 blocked" in out


# --- remote workers (#919) ---
def _remote_rec(machine, pane, state="ready"):
    return {"name": "sl-proj-w", "state": state, "pane_id": pane, "machine": machine, "role": "research", "account": f"default@{machine}"}


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_open_pane_machine_workspace_is_its_own(world):
    r1 = fleet_cli.open_pane(world.sd, "W1", "/h/t", {}, _remote_rec("box", None), machine="box")
    assert r1 == "w6:p1"
    data = json.loads((world.sd / "fleet.json").read_text())
    assert data["machines"] == {"box": {"workspace_id": "w6", "root_pane": "w6:p1"}} and data["workspace_id"] is None
    assert world.fh.calls[0] == ("on", "box") and ("create_workspace", "sl:fleet", {}) in world.fh.calls and world.fh.calls[-1] == ("off", "box")


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_open_pane_splits_only_from_same_machine(world):
    fleet_cli.open_pane(world.sd, "W1", "/h/t", {}, _remote_rec("box", None), machine="box")
    fleet_cli.open_pane(world.sd, "W2", "/p", {}, {"name": "sl-proj-w2", "state": "ready", "role": "implementer"})  # local: own workspace
    splits = [c for c in world.fh.calls if c[0] == "split_pane"]
    assert splits == [] and [c[0] for c in world.fh.calls].count("create_workspace") == 2
    fleet_cli.open_pane(world.sd, "W3", "/h/t", {}, _remote_rec("box", None), machine="box")
    assert [c for c in world.fh.calls if c[0] == "split_pane"][0][1] == "w6:p1"


def test_spawn_machine_hands_off(world, monkeypatch):
    from superlite.fleet import remote_worker as frw
    seen = []
    monkeypatch.setattr(frw, "spawn", lambda *a: seen.append(a) or {"id": "W1"})
    monkeypatch.setattr(fleet_cli.ml, "gate", lambda *a, **k: pytest.fail("local machine gate ran"))
    assert fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj, role="research", machine="box") == {"id": "W1"}
    assert seen == [(world.sd, "research", "sonnet", world.proj, "box", None)]


def test_status_does_not_probe_remote_worker(world, monkeypatch, capsys):
    fleet_cli.main(["on"]); fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W7"] = _remote_rec("box", "w9:p9")
    (world.sd / "fleet.json").write_text(json.dumps(data)); capsys.readouterr()
    probed = []
    monkeypatch.setattr(fleet_panes, "agent_gone", lambda name: probed.append(name) or True)
    fleet_cli.main(["status"]); out = capsys.readouterr().out
    assert "W7 ready" in out and "dead: W7" not in out and "sl-proj-w" not in probed
    assert "dead: W1" in out and len(probed) == 1


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_stop_remote_worker(world, monkeypatch):
    from superlite.fleet import remote_worker as frw
    fleet_cli.main(["on"]); fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    d = json.loads((world.sd / "fleet.json").read_text()); d["workers"]["W2"] = _remote_rec("box", "w6:p9"); d["next"] = 3
    d["machines"] = {"box": {"workspace_id": "w9", "root_pane": "w9:p1"}}; (world.sd / "fleet.json").write_text(json.dumps(d))
    stopped = []
    monkeypatch.setattr(frw, "stop", lambda sd, wid: (stopped.append(wid), fleet_cli.fs.set_state(sd, wid, "stopped")))
    assert fleet_cli.stop(world.sd, ["W2"]) == ["W2"] and stopped == ["W2"]
    assert not any(c[0] == "exit_agent" for c in world.fh.calls)
    fleet_cli.stop(world.sd, ["W1"])
    assert [c[0] for c in world.fh.calls].count("exit_agent") == 1 and stopped == ["W2"]


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_last_remote_stop_closes_its_workspace(world, monkeypatch):
    from superlite.fleet import remote_worker as frw
    d = fleet_cli.fs.default(); d["workers"] = {"W1": _remote_rec("box", "w9:p1"), "W2": _remote_rec("box", "w9:p2")}
    d["machines"] = {"box": {"workspace_id": "w9", "root_pane": "w9:p1"}}; fleet_cli.fs.save(world.sd, d)
    monkeypatch.setattr(frw, "stop", lambda sd, wid: fleet_cli.fs.set_state(sd, wid, "stopped"))
    fleet_cli.stop(world.sd, ["W1"])
    assert not any(c[0] == "close_workspace" for c in world.fh.calls)
    fleet_cli.stop(world.sd, ["W2"])
    assert ("close_workspace", "w9") in world.fh.calls and ("on", "box") in world.fh.calls
    assert json.loads((world.sd / "fleet.json").read_text())["machines"] == {}


def test_cli_machine_needs_supported_spawn(world, capsys):
    fleet_cli.main(["on"])
    assert fleet_cli.main(["spawn", "--package", "X", "--machine", "box"]) == 2
    assert "--machine works with --for-dispatch, --for-review Tn or a plain spawn (--role R --brief F)" in capsys.readouterr().err
    assert fleet_cli.main(["spawn", "--role", "research", "--machine", "box"]) == 2


def test_cli_machine_passed_to_spawn(world, monkeypatch):
    seen = {}; fleet_cli.main(["on"])
    monkeypatch.setattr(fleet_cli, "spawn", lambda *a, **k: seen.update(k) or (_ for _ in ()).throw(ValueError("stop here")))
    brief = world.proj / "b.md"; brief.write_text("q")
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(brief), "--machine", "box"]) == 2
    assert seen["machine"] == "box"


@pytest.fixture
def rdisp(world, monkeypatch, capsys):
    """Remote dispatch: scripted dispatch lines, fleet_remote_worker.spawn/send_task record their calls."""
    from superlite.workflow import dispatch
    from superlite.fleet import remote_worker as frw
    fleet_cli.main(["on"]); capsys.readouterr()
    plan = make_plan(world.proj, [{"id": t, "owns": f"src/{t.lower()}.py"} for t in ("T1", "T2", "T3")], name="plan2.md")
    r = types.SimpleNamespace(**vars(world), plan2=plan, lines=[], spawns=[], sends=[], n=[0])
    monkeypatch.setattr(dispatch, "run", lambda *a, **k: (list(r.lines), {}))
    def spawn(sd, role, tier, project, label, cfg=None, task=None, plan=None, brief=None):
        r.n[0] += 1; wid = f"W{r.n[0]}"; r.spawns.append((role, tier, label, task, plan, brief))
        d = fleet_cli.fs.load(sd); d["workers"][wid] = {"state": "ready", "role": role, "machine": label}; fleet_cli.fs.save(sd, d)
        return {"id": wid}
    def send_task(sd, wid, plan, tasks, sl_path):
        r.sends.append((wid, list(tasks)))
    monkeypatch.setattr(frw, "spawn", spawn); monkeypatch.setattr(frw, "send_task", send_task)
    return r


def test_for_dispatch_machine_never_reuses(rdisp, capsys):
    rdisp.lines = [("T1,T2", "fresh tier=sonnet agent=superlite:implementer"), ("T3", "agent=W9 tier=haiku")]
    d = fleet_cli.fs.load(rdisp.sd); d["workers"]["W9"] = {"state": "ready", "role": "implementer", "machine": "box"}; fleet_cli.fs.save(rdisp.sd, d)
    assert fleet_cli.main(["spawn", "--for-dispatch", "--machine", "box", "--plan", str(rdisp.plan2)]) == 0
    assert capsys.readouterr().out.splitlines()[:3] == ["W1 T1 sent machine=box", "W2 T2 sent machine=box", "W3 T3 sent machine=box"]
    assert [x[:4] for x in rdisp.spawns] == [("implementer", "sonnet", "box", "T1"), ("implementer", "sonnet", "box", "T2"), ("implementer", "haiku", "box", "T3")]
    assert rdisp.sends == [("W1", ["T1"]), ("W2", ["T2"]), ("W3", ["T3"])]
    assert fleet_cli.fs.load(rdisp.sd)["workers"]["W9"]["state"] == "ready"  # an idle remote worker is neither reused nor stopped


def test_dropped_ready_skips_remote_workers(world):
    d = fleet_cli.fs.default(); d["workers"] = {"W1": {"state": "ready", "role": "implementer", "machine": "box"}, "W2": {"state": "ready", "role": "implementer"}}
    fleet_cli.fs.save(world.sd, d)
    (world.sd / "pool.json").write_text(json.dumps({"agents": []}))
    assert fleet_cli._dropped_ready(world.sd) == ["W2"]


def test_for_dispatch_machine_blocked_spawn_continues(rdisp, capsys, monkeypatch):
    from superlite.fleet import remote_worker as frw
    real = frw.spawn
    def spawn(sd, role, tier, project, label, cfg=None, task=None, plan=None, brief=None):
        if task == "T1":
            print(f"BLOCKED: fleet spawn: machine {label}: account claude2 is not signed in on {label}"); raise SystemExit(3)
        return real(sd, role, tier, project, label, cfg, task, plan, brief)
    monkeypatch.setattr(frw, "spawn", spawn)
    rdisp.lines = [("T1,T2", "fresh tier=sonnet agent=superlite:implementer")]
    assert fleet_cli.main(["spawn", "--for-dispatch", "--machine", "box", "--plan", str(rdisp.plan2)]) == 3
    out = capsys.readouterr().out
    assert "BLOCKED: T1 not sent (" in out and "not signed in" in out and "W1 T2 sent machine=box" in out


def test_local_dispatch_unchanged(rdisp, capsys):
    from superlite.fleet import remote_worker as frw
    rdisp.lines = [("T1", "fresh tier=sonnet agent=superlite:implementer")]
    assert fleet_cli.main(["spawn", "--for-dispatch", "--plan", str(rdisp.plan2)]) in (0, 3)
    assert rdisp.spawns == [] and rdisp.sends == []


def test_spawn_machine_passes_task_and_brief(world, monkeypatch):
    from superlite.fleet import remote_worker as frw
    seen = []
    monkeypatch.setattr(frw, "spawn", lambda *a, **k: seen.append((a, k)) or {"id": "W1"})
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj, role="fixer", machine="box", remote_brief="/p/b.md")
    fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj, role="implementer", machine="box", task="T1")
    assert seen[0][1] == {"brief": "/p/b.md"} and seen[1][1] == {"task": "T1", "plan": str(world.plan)}


def test_cli_machine_fixer_brief_reaches_remote_spawn(world, monkeypatch):
    from superlite.fleet import remote_worker as frw
    from superlite.fleet import io as fio
    fleet_cli.main(["on"]); seen, sent = [], []
    brief = world.proj / "b.md"; brief.write_text("fix")
    monkeypatch.setattr(frw, "spawn", lambda *a, **k: seen.append((a, k)) or {"id": "W1"})
    monkeypatch.setattr(fio, "send_brief", lambda sd, wid, b, label="", **k: sent.append((wid, b)) or label)
    assert fleet_cli.main(["spawn", "--role", "fixer", "--brief", str(brief), "--machine", "box"]) == 0
    assert seen[0][0][1] == "fixer" and seen[0][1]["brief"] == str(brief) and sent == [("W1", str(brief))]


def test_for_review_machine_spawns_remote_reviewer(world, monkeypatch, capsys):
    from superlite.fleet import remote_worker as frw
    from superlite.fleet import io as fio
    plan = world.proj / "rp.md"; plan.write_text("# Plan\n\n### T1 first · Complexity 3 (O-1) · Est. context 40k\n**Owns:** src/a.py\n")
    fleet_cli.main(["on"]); capsys.readouterr()
    (world.sd / "progress.md").write_text("- commit T1 abc1234 first\n")
    seen, sent = [], []
    monkeypatch.setattr(fio, "review_brief", lambda *a, **k: "BRIEF\n")
    monkeypatch.setattr(frw, "spawn", lambda *a, **k: seen.append((a, k)) or {"id": "W1"})
    monkeypatch.setattr(fio, "send_brief", lambda sd, wid, b, label="", **k: sent.append((wid, b)) or label)
    d = fleet_cli.fs.load(world.sd); d["workers"]["W1"] = {"state": "ready", "role": "package-reviewer", "machine": "box"}; fleet_cli.fs.save(world.sd, d)
    assert fleet_cli.main(["spawn", "--for-review", "T1", "--machine", "box", "--plan", str(plan)]) == 0
    assert seen[0][0][1] == "package-reviewer" and seen[0][0][4] == "box" and seen[0][1]["brief"].endswith("review-T1.md") and sent[0][0] == "W1"


def test_for_dispatch_machine_poll_line_gets_fresh_workers(rdisp, capsys):
    rdisp.lines = [("T1,T2", "poll W7,W8 tier=sonnet")]
    assert fleet_cli.main(["spawn", "--for-dispatch", "--machine", "box", "--plan", str(rdisp.plan2)]) == 0
    assert capsys.readouterr().out.splitlines()[:2] == ["W1 T1 sent machine=box", "W2 T2 sent machine=box"]
    assert [x[3] for x in rdisp.spawns] == ["T1", "T2"]


def test_for_dispatch_machine_wave0_says_run_without_machine(rdisp, capsys):
    rdisp.lines = [("T0", "wave0 tier=haiku")]
    assert fleet_cli.main(["spawn", "--for-dispatch", "--machine", "box", "--plan", str(rdisp.plan2)]) == 3
    assert "run Wave 0 without --machine" in capsys.readouterr().out and rdisp.spawns == []


def _two_runs(world, other="/elsewhere/b/.superlite"):  # W1 of this run and W2 of another run share one fleet.json, both busy
    fleet_cli.main(["on"])
    data = json.loads((world.sd / "fleet.json").read_text())
    base = {"agent": "superlite:implementer", "tier": "sonnet", "state": "busy", "task": "T1", "account": "claude3"}
    data["workspace_id"] = "w6"
    data["workers"] = {"W1": {**base, "name": "sl-proj-w1", "pane_id": "w6:p1", "launch": {"env": {"SUPERLITE_STATE_DIR": str(world.sd)}}},
                       "W2": {**base, "name": "sl-proj-w2", "pane_id": "w6:p2", "launch": {"env": {"SUPERLITE_STATE_DIR": other}}}}
    (world.sd / "fleet.json").write_text(json.dumps(data))


def test_run_of_examples():
    from superlite.fleet import io as fio
    assert fio.run_of({"launch": {"env": {"SUPERLITE_STATE_DIR": "/r/b/.superlite"}}}) == Path("/r/b/.superlite")
    assert fio.run_of({"role": "lead", "launch": {"env": {"SUPERLITE_STATE_DIR": "/wt/.superlite", "SUPERLITE_FLEET_PARENT_DIR": "/m/.superlite"}}}) == Path("/m/.superlite")
    assert fio.run_of({"machine": "m1", "state_dir": "/r/a/.superlite/remote/W9", "launch": {"env": {"SUPERLITE_STATE_DIR": "/trees/W9/.superlite"}}}) == Path("/r/a/.superlite")
    assert fio.run_of({"state_dir": "/r/a/.superlite"}) == Path("/r/a/.superlite")
    assert fio.run_of({}) is None and fio.of_run(Path("/r/a/.superlite"), {}) is True


def test_of_run_compares_resolved_paths(tmp_path):
    from superlite.fleet import io as fio
    real = tmp_path / "real"; real.mkdir(); link = tmp_path / "link"; link.symlink_to(real)
    assert fio.of_run(link, {"launch": {"env": {"SUPERLITE_STATE_DIR": str(real)}}}) and fio.of_run(real, {"launch": {"env": {"SUPERLITE_STATE_DIR": str(link)}}})
    assert not fio.of_run(real, {"launch": {"env": {"SUPERLITE_STATE_DIR": str(tmp_path / "other")}}})


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_stop_all_keeps_other_runs_workers(world):
    _two_runs(world)
    assert fleet_cli.stop(world.sd, all_=True) == ["W1"]
    data = json.loads((world.sd / "fleet.json").read_text())
    assert data["workers"]["W1"]["state"] == "stopped" and data["workers"]["W2"]["state"] == "busy" and data["workspace_id"] == "w6"
    assert not any(c[0] == "exit_agent" and c[1] == "sl-proj-w2" or c[0] == "close_pane" and c[1] == "w6:p2" or c[0] == "close_workspace" for c in world.fh.calls)


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_stop_all_takes_lead_of_this_run(world):
    _two_runs(world)
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W2"]["role"] = "lead"
    data["workers"]["W2"]["launch"]["env"] = {"SUPERLITE_STATE_DIR": "/wt/.superlite", "SUPERLITE_FLEET_PARENT_DIR": str(world.sd)}
    (world.sd / "fleet.json").write_text(json.dumps(data))
    assert fleet_cli.stop(world.sd, all_=True) == ["W1", "W2"]


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_off_stops_every_run(world):
    _two_runs(world)
    fleet_cli.main(["off"])
    assert ("close_pane", "w6:p1") in world.fh.calls and ("close_pane", "w6:p2") in world.fh.calls


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_stop_ids_ignores_run(world):
    _two_runs(world)
    assert fleet_cli.stop(world.sd, ["W2"]) == ["W2"]


# --- fleet_b1_docs --------------------------------------------------------------------------------------------------
# Docs checks for the B1 fleet dispatch round changes.

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "subagent-driven-development" / "fleet.md"
DOC = ROOT / "docs" / "fleet.md"


def test_fleet_md_wait_any_background():
    text = SKILL.read_text(encoding="utf-8")
    for needle in ("fleet wait --any", "background", "BUSY Wn"):
        assert needle in text, needle


def test_fleet_md_names_stopped_line():
    text = SKILL.read_text(encoding="utf-8")
    for needle in ("stopped Wn", "build_prime"):
        assert needle in text, needle


def test_docs_fleet_lists_new_output():
    text = DOC.read_text(encoding="utf-8")
    needles = ("--any", "BUSY", "stopped W", "baseline_k=",
               "reported, waiting for coordinator",
               "run build_prime --plan PLAN first")
    for needle in needles:
        assert needle in text, needle


# --- fleet_b252 -----------------------------------------------------------------------------------------------------
# B252 fleet.py: choose_account(avoid=) takes a set, pick passes its signed-out pairs, a sign-in skip names only the account (#966); _follow prints follow's line (#786).

def test_choose_account_avoids_a_set(two):
    assert fleet_cli.choose_account(two.sd, "sonnet", {})[0] == "a1"
    assert fleet_cli.choose_account(two.sd, "sonnet", {}, avoid={"a1"})[0] == "a2"
    assert fleet_cli.choose_account(two.sd, "sonnet", {}, avoid=set())[0] == "a1"
    with pytest.raises(SystemExit) as e:
        fleet_cli.choose_account(two.sd, "sonnet", {}, avoid={"a1", "a2"})
    assert e.value.code == 3


def test_choose_account_str_avoid_is_one_name(two):
    assert fleet_cli.choose_account(two.sd, "sonnet", {}, avoid="a1")[0] == "a2"


def test_retry_account_avoids_the_first_try(two):
    assert fleet_cli._retry_account(two.sd, "sonnet", {}, "a1")[0] == "a2"


def test_pick_passes_signed_out_pairs_as_avoid(env_placement_signed_out, monkeypatch):
    fleet_placement.skip(env_placement_signed_out.sd, "box", WHY, now=time.time())
    seen = []
    def choose(sd, model, e, avoid=None, lead=False):
        seen.append(set(avoid or ()))
        a = "claude1" if "claude2" in (avoid or ()) else "claude2"
        return a, "/Users/u/.claude-" + a, a
    monkeypatch.setattr(fleet_panes, "choose_account", choose)
    orig = fleet_cli.signed_out_accounts
    e = {"HOME": "/Users/u"}
    assert fleet_remote_worker.pick(env_placement_signed_out.sd, "box", "sonnet", e, "/home/u", "/Users/u")[0] == "claude1@box"
    assert fleet_remote_worker.pick(env_placement_signed_out.sd, "other", "sonnet", e, "/home/u", "/Users/u")[0] == "claude2@other"
    assert seen == [{"claude2"}, set()] and fleet_cli.signed_out_accounts is orig


def test_unavailable_sign_in_names_only_the_account(env_placement_signed_out, capsys):
    fleet_cli._unavailable(env_placement_signed_out.sd, "box", "BLOCKED: fleet spawn: machine box: W3 not sent: account claude2 is not signed in on box; run /login for it there")
    assert capsys.readouterr().out.strip() == "placement: account claude2 skipped on box (not signed in there); local"
    assert fleet_placement.signed_out_pairs(env_placement_signed_out.sd, "box") == {"claude2"}


def test_unavailable_other_reason_unchanged(env_placement_signed_out, capsys):
    fleet_cli._unavailable(env_placement_signed_out.sd, "box", "unreachable: ssh refused")
    assert capsys.readouterr().out.strip() == "placement: box unavailable (unreachable: ssh refused); local"


def test_follow_prints_the_line_follow_returns(monkeypatch, tmp_path, capsys):
    sd = tmp_path / "r" / ".superlite"; sd.mkdir(parents=True)
    monkeypatch.setattr(fleet_cli.fs, "follow", lambda d, named=False: {"from": "/a", "to": str(d), "home": "/h", "workers": 2, "line": "fleet: L1\nfleet: L2"})
    fleet_cli._follow(str(sd))
    assert capsys.readouterr().err == "fleet: L1\nfleet: L2\n"


# --- fleet_cli_b54 --------------------------------------------------------------------------------------------------
# fleet.py CLI: --help lists every subcommand (#387), fleet report (#376), an unusable --plan exits 2 (#372).

SUBS = ("on", "off", "status", "spawn", "stop", "name", "report", "collect", "send", "keys", "wait", "run", "restore", "resume", "placement", "brief")
HINT = "; pass the plan file or the run's .superlite folder, or leave --plan out to use the current directory's run"


def test_help_lists_every_subcommand(capsys):
    with pytest.raises(SystemExit) as e:
        fleet_cli.main(["--help"])
    out = capsys.readouterr().out
    assert e.value.code == 0
    choices = re.search(r"\{([a-z,]+)\}", out).group(1)
    assert set(choices.split(",")) == set(SUBS)
    for s in SUBS:
        assert any(x.split()[:1] == [s] and len(x.split()) > 1 for x in out.splitlines()), s


@pytest.fixture
def run(tmp_path):
    sd = (tmp_path / ".superlite").resolve(); (sd / "fleet" / "reports").mkdir(parents=True)
    (sd / "fleet.json").write_text(json.dumps({"on": True, "label": "sl:x", "workspace_id": None, "root_pane": None, "accounts": [], "next": 6,
        "workers": {"W1": {"state": "ready", "task": None, "last_task": "T3,T4"}, "W2": {"state": "busy", "task": "T5", "last_task": "T1"},
                    "W3": {"state": "stopped", "task": None, "last_task": "layer-headless"}, "W4": {"state": "ready", "task": None},
                    "W5": {"state": "stopped", "task": None, "last_task": "T9"}}}))
    (sd / "fleet" / "reports" / "T3.md").write_text("Status: DONE\nchanged src/c.py\n")
    (sd / "fleet" / "reports" / "FR1.md").write_text("Verdict: APPROVED")
    (sd / "fleet" / "reports" / "layer-headless.json").write_text('{"status": "GREEN"}\n')
    return sd


def test_report_prints_the_workers_last_report(run, capsys):
    before = (run / "fleet.json").read_text()
    assert fleet_cli.main(["report", "W1", "--plan", str(run)]) == 0
    assert capsys.readouterr().out == "Status: DONE\nchanged src/c.py\n"
    assert (run / "fleet.json").read_text() == before


def test_report_by_label_and_json_fallback(run, capsys):
    assert fleet_cli.main(["report", "FR1", "W3", "--plan", str(run)]) == 0
    r = run / "fleet" / "reports"
    assert capsys.readouterr().out == f"== FR1 {r / 'FR1.md'}\nVerdict: APPROVED\n== W3 {r / 'layer-headless.json'}\n{{\"status\": \"GREEN\"}}\n"


def test_report_busy_unknown_and_missing(run, capsys):
    assert fleet_cli.main(["report", "W2", "W9", "W4", "W5", "W1", "--plan", str(run)]) == 1
    cap = capsys.readouterr()
    for s in ("error: W2 is busy on T5; run sl fleet wait W2 first", "error: unknown worker or report label W9",
              "error: W4 has no collected report; run sl fleet wait W4 first", f"error: W5 T9: no report file in {run / 'fleet' / 'reports'}"):
        assert s in cap.err, s
    assert cap.out == f"== W1 {run / 'fleet' / 'reports' / 'T3.md'}\nStatus: DONE\nchanged src/c.py\n"


@pytest.mark.parametrize("argv", [["spawn", "--role", "research", "--plan", "/dev/null"], ["on", "--plan", "/dev/null"],
                                  ["wait", "--plan=/dev/null"], ["report", "W1", "--plan", "/dev/null"], ["run", "--layer", "tui", "--plan", "/dev/null"]])
def test_plan_that_is_no_file_or_folder_exits_2(argv, capsys):
    assert fleet_cli.main(argv) == 2
    assert capsys.readouterr().err == "error: --plan /dev/null: not a plan file or folder" + HINT + "\n"


@pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="root writes everywhere")
def test_plan_whose_state_folder_cannot_be_created_exits_2(tmp_path, capsys):
    ro = tmp_path / "ro"; ro.mkdir(); ro.chmod(0o555)
    try:
        assert fleet_cli.main(["on", "--plan", str(ro / "plan.md")]) == 2
    finally:
        ro.chmod(0o755)
    assert capsys.readouterr().err == f"error: --plan {ro / 'plan.md'}: cannot create {(ro / '.superlite').resolve()}" + HINT + "\n"
    assert not (ro / ".superlite").exists()


def test_new_plan_file_without_run_state(tmp_path, capsys):
    plan = tmp_path / "docs" / "new-plan.md"
    sd = (tmp_path / "docs" / ".superlite").resolve()
    assert fleet_cli.main(["status", "--plan", str(plan)]) == 2
    assert capsys.readouterr().err == f"error: --plan {plan}: no run state at {sd}\n"
    assert fleet_cli.main(["on", "--plan", str(plan)]) == 0
    assert sd.is_dir()


def test_spawn_without_plan_uses_the_current_directorys_run(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    monkeypatch.setattr(fleet_cli.state, "bound", lambda: None)
    monkeypatch.setattr(fleet_cli.state, "session_id", lambda: "")
    monkeypatch.chdir(tmp_path)
    assert fleet_cli.main(["spawn", "--role", "research"]) == 3
    assert capsys.readouterr().out.startswith(f"BLOCKED: fleet is off in {(tmp_path / '.superlite').resolve()}; run sl fleet on first")


def test_report_blocked_worker_names_its_screen_not_an_older_report(run, capsys):
    data = json.loads((run / "fleet.json").read_text(encoding="utf-8"))
    data["workers"]["W1"].update({"state": "blocked", "task": "T7"})
    (run / "fleet.json").write_text(json.dumps(data), encoding="utf-8")
    assert fleet_cli.main(["report", "W1", "--plan", str(run)]) == 1
    cap = capsys.readouterr()
    assert cap.out == ""
    assert cap.err == f"error: W1 is blocked on T7 (BLOCKED-UI); screen: {run / 'fleet' / 'screens' / 'W1.txt'}\n"


def test_last_plan_flag_wins_like_argparse(capsys):
    assert fleet_cli._plan_arg(["status", "--plan", "/a", "--plan=/b"]) == "/b"
    assert fleet_cli._plan_arg(["status", "--plan=/a", "--plan", "/b"]) == "/b"
    assert fleet_cli.main(["status", "--plan", "/dev/null", "--plan", "/dev/null"]) == 2


# --- fleet_docs_1366 ------------------------------------------------------------------------------------------------

DOC_DOCS = (Path(__file__).resolve().parents[2] / "docs" / "fleet.md").read_text(encoding="utf-8")
SENTENCES = [
    "- A done or idle worker without a stop record for the send is read from its transcript first (its newest turn, when it began after the send and holds a status); the screen is the fallback, and a screen report whose capture fills the 80 lines wait reads starts with `cut: screen capture, start may be missing (last 80 pane lines; the transcript held no report)` (#1366).",
    "- `Wn T3 IDLE-BG (its turn ended while its own background work runs: <command>; ...)`: the turn ended while the worker's own background shell runs, named from the process list when one is found; a stop record at least 5 min old whose transcript holds a complete report (a Status line and the JSON block) is collected then (#1366).",
    "- `fleet report <label>` reads the run folder of the worker that held the label (its `state_dir`); `fleet report Wn` for a worker stopped before its report was collected prints `error: Wn L was stopped before its report was collected; transcript: <path>` (exit 1) instead of an older report (#1366).",
    "- Stopping a worker whose report was not collected prints `Wn L: stopped before its report was collected; transcript: <path>` on stderr (#1366).",
    "- A spawn that sends a brief prints `Wn L report: <run>/fleet/reports/<id>.json` after its `Wn L sent` line (#1366).",
    "Timeout units (#1366):",
]
TABLE = [
    "| Flag | Unit |",
    "| `fleet wait --timeout`, `fleet spawn --wait --timeout` | ms; a bare 1 to 999 is seconds (`fleet wait` adds a note), a bare 1000 to 59999 is refused, `580s`, `9m` and `1500ms` work, `0` waits without a limit; default 540000 |",
    "| `fleet spawn --machine-wait` | seconds (default 100) |",
    "| `run_tests --wait --timeout` | seconds |",
    "| `backlog wait --timeout`, `backlog run --timeout` | seconds |",
    "| `golden run --timeout` | seconds |",
]


def test_fleet_docs_1366_sentences():
    assert [DOC_DOCS.count(s) for s in SENTENCES] == [1] * len(SENTENCES)


def test_fleet_docs_timeout_table():
    lines = DOC_DOCS.splitlines()
    assert [lines.count(r) for r in TABLE] == [1] * len(TABLE)


# --- fleet_docs_669 -------------------------------------------------------------------------------------------------
# Docs name the brief-only implementer, tier roles, reviewer commit, checkpoint line, plan resolution, debug path.

SKILL_DOCS = "skills/subagent-driven-development/fleet.md"
FLEET = "docs/fleet.md"
SKILLS = "docs/skills-and-agents.md"


def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_docs_name_tier_roles():
    for rel in (SKILL_DOCS, FLEET, SKILLS):
        assert "package-reviewer, final-reviewer and checker take no `--tier`" in text(rel), rel


def test_docs_name_brief_only_implementer():
    for rel in (SKILL_DOCS, FLEET, SKILLS):
        t = text(rel)
        assert "fleet spawn --role implementer --brief" in t, rel
        assert "brief-only" in t, rel


def test_fleet_docs_quote_blocked_tail():
    for rel in (SKILL_DOCS, FLEET):
        assert "or pass --brief FILE for a brief-only task outside a plan run" in text(rel), rel


def test_docs_reviewer_commits_outside_a_run():
    for rel in (SKILL_DOCS, FLEET, SKILLS):
        assert "outside a run it commits its own fixes with a plain `git commit`" in text(rel), rel


def test_fleet_docs_name_reviewed_version():
    for rel in (SKILL_DOCS, FLEET):
        assert "Reviewed version:" in text(rel), rel


def test_docs_fleet_md_names_plan_resolution():
    t = text(FLEET)
    assert "plan_tools.run_plan" in t
    assert "stable.json, then pool.json, then plan.md" in t


def test_debug_md_names_fleet_path():
    t = text("commands/debug.md")
    for phrase in (
        "fleet spawn --role fixer --tier 3 --brief",
        "Outside a run: commit with plain git commit",
        "Fix inline",
        "only inside a plan run",
    ):
        assert phrase in t, phrase
    assert t.index("worktree ensure") < t.index("Fix inline")


# --- fleet_docs_b54 -------------------------------------------------------------------------------------------------
# docs/fleet.md names fleet report, --help, the --plan check, sl accounts, the sonnet researcher and its reach, the run root and task trees (#372 #374 #376 #378 #387).

FLEET_DOCS = (Path(__file__).resolve().parents[2] / "docs" / "fleet.md").read_text(encoding="utf-8")


def line_starting(prefix):
    found = [x for x in FLEET_DOCS.splitlines() if x.startswith(prefix)]
    assert len(found) == 1, prefix
    return found[0]


def test_research_row_defaults_to_sonnet():
    assert "| sonnet, low (`--tier 1\\|sonnet` the default, `2\\|sonnet-high` sonnet at high effort, `3\\|opus` opus; no haiku tier: `haiku` and any other tier exits 2; with fleet off the in-process researcher runs on the agent file's sonnet);" in line_starting("| `research` |")


def test_researcher_reach_and_plan():
    para = line_starting("Research worker limits:")
    for s in ("context7", "Xcode DocumentationSearch", "WebFetch", "stays with the coordinator", "without `--plan` the run is the current directory's", "`sl fleet report Wn`"):
        assert s in para, s


def test_commands_name_report_help_plan_and_accounts():
    for s in ("`fleet report Wn [Wm ...]`", "`== <id> <path>`", "`fleet --help` lists every subcommand (on, off, status, spawn, placement, stop, name, report, collect, send, keys, wait, run, restore, resume)",
              "`error: --plan P: not a plan file or folder; pass the plan file", "`sl accounts [--tier MODEL]`", "`claude1 ok 5h=12% weekly=40%`", "`claude2 skip 5-hour 95%`"):
        assert s in FLEET_DOCS, s


def test_run_root_and_task_trees():
    sec = FLEET_DOCS.split("## Run root and task trees", 1)[1].split("\n## ", 1)[0]
    for s in ("shared run root", "`.superlite/trees/Tn`", "`\"isolate\": true`", "one fixer at a time per run root", "disjoint files may run at once"):
        assert s in sec, s
    assert FLEET_DOCS.index("## Run root and task trees") < FLEET_DOCS.index("## Limits")


def test_isolate_is_not_claimed_for_pytest():
    assert "a pytest run ignores it" in FLEET_DOCS


# --- fleet_hard_stop ------------------------------------------------------------------------------------------------

SL = ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl"
VERSION = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
LINE = f"superlite {VERSION} at {ROOT}"


def run_hard_stop(argv, cwd, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k != "CLAUDE_ENV_FILE"}
    env.update(CLAUDE_PLUGIN_ROOT=str(ROOT), SUPERLITE_HOME=str(cwd / "home"), SUPERLITE_CACHE_DIR=str(cwd / "cache"), **extra)
    return subprocess.run(["bash", *map(str, argv)], input="", capture_output=True, text=True, encoding="utf-8", cwd=cwd, env=env)


def context(r):
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def test_session_start_names_root_version_and_sl(tmp_path):
    ctx = context(run_hard_stop([ROOT / "hooks" / "session-start"], tmp_path))
    assert LINE in ctx and f"{ROOT}/skills/subagent-driven-development/scripts/sl <tool>" in ctx


def test_worker_note_stays_short(tmp_path):
    r = run_hard_stop([ROOT / "hooks" / "session-start"], tmp_path, SUPERLITE_FLEET_WORKER="W1")
    assert "superlite fleet worker W1" in r.stdout and LINE not in r.stdout


def test_root_with_space_stays_valid_json(tmp_path):
    root = tmp_path / "plug in"
    for rel in ("hooks/session-start", "hooks/superlite-state.sh", "skills/using-superlite/SKILL.md", "package.json"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True); shutil.copy(ROOT / rel, root / rel)
    assert f"superlite {VERSION} at {root.resolve()}" in context(run_hard_stop([root / "hooks" / "session-start"], tmp_path))


def test_sl_version_prints_root_and_tools(tmp_path):
    r = run_hard_stop([SL, "version"], tmp_path)
    assert r.returncode == 0 and r.stdout.splitlines()[0] == LINE and "fleet" in r.stdout.split()


def test_unknown_and_bare_sl_name_the_copy(tmp_path):
    r = run_hard_stop([SL, "fleeet"], tmp_path)
    assert r.returncode == 2 and "sl: unknown tool 'fleeet'" in r.stderr and LINE in r.stderr
    r = run_hard_stop([SL], tmp_path)
    assert r.returncode == 2 and LINE in r.stderr


def test_sdd_fleet_line_is_a_hard_stop():
    sdd = (ROOT / "skills" / "subagent-driven-development" / "SKILL.md").read_text(encoding="utf-8")
    line = next(l for l in sdd.splitlines() if l.startswith("Fleet mode"))
    assert '"$SL" fleet on' in line and "report BLOCKED" in line and "never in-process" in line


# --- fleet_hint_wording ---------------------------------------------------------------------------------------------

TEXT = (ROOT / "skills" / "using-superlite" / "SKILL.md").read_text(encoding="utf-8")
# every rule, command and skill name of the text before the fleet sentence was added (wording trimmed to fit the cap)
OLD_RULES = [
    "/superlite:start", "A new app is never trivial", "human mode: after an approved review plan",
    "chat design, build", "one AskUserQuestion (≤4), one design+plan",
    "human (approves plan first) or AI", '"decide yourself", away, headless, no AskUserQuestion: AI (a Ruling)',
    "`brainstorming`, no menu", "sl orchestrator set human|ai",
    "build `brainstorming`", "plan `writing-plans`", "bug `systematic-debugging`",
    "TDD `test-driven-development`", "done `verification-before-completion`", "finish `finishing-a-development-branch`",
    "2+ tasks: `subagent-driven-development`,",
    "inline only if small (one task, few files; say so)", "Bounded (existing flow)", "fresh `superlite:final-reviewer`",
    "<skill-dir>/../subagent-driven-development/scripts/sl <tool>", "never `python`",
    "sl feedback add --kind bug|slow|unclear|repeat|idea", "don't fix mid-task",
    "Superlite broke/unclear?", '"<what, where, expected>"',
    "references/<harness>-tools.md", "agents/*.md",
]


def test_root_skill_names_fleet_on():
    assert "`sl fleet on` before the first dispatch" in TEXT
    # #1347: with fleet on every superlite role is a fleet worker; an inline build starts no implementer worker
    assert "every role is a fleet worker" in TEXT and "inline starts no implementer" in TEXT
    assert "taskgraph implementers only" not in TEXT and "inline starts no worker" not in TEXT


def test_moved_rules_live_in_their_files():
    # #1538: wording cut from using-superlite to fit the 1500 cap; the files below keep each rule
    sdd = (ROOT / "skills" / "subagent-driven-development")
    orch = (sdd / "orchestrator.md").read_text(encoding="utf-8")
    assert "asks only major questions" in orch and "destructive, outward-facing or security-sensitive" in orch
    assert "Never use `general-purpose` agents" in (ROOT / "skills" / "writing-plans" / "SKILL.md").read_text(encoding="utf-8")
    assert "graphify_gate" in (sdd / "SKILL.md").read_text(encoding="utf-8")
    assert "load it before writing the plan" in (ROOT / "skills" / "writing-plans" / "SKILL.md").read_text(encoding="utf-8")


def test_root_skill_keeps_old_rules():
    missing = [r for r in OLD_RULES if r not in TEXT]
    assert not missing, missing


def test_fleet_worker_env_stays_out_of_unit_tests(monkeypatch):
    import os
    import subprocess
    import sys
    assert "SUPERLITE_FLEET_WORKER" not in os.environ and "SUPERLITE_FLEET_AGENT" not in os.environ
    env = dict(os.environ, SUPERLITE_FLEET_WORKER="W1", SUPERLITE_FLEET_AGENT="claude")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider",
                        str(ROOT / "tests" / "scripts" / "test_session_start.py")],
                       env=env, cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-1500:]


# --- fleet_lean_377 -------------------------------------------------------------------------------------------------

FLAGS = ["--strict-mcp-config", "--no-chrome", "--disable-slash-commands"]
DENY = ["Artifact", "ArtifactComments", "ArtifactData", "ListAgents", "ReadNotifications", "ReportFindings"]
A1 = ["--agent", "superlite:implementer", "--model", "sonnet", "--disallowedTools", "AskUserQuestion"]
A2 = ["--agent", "x"]
A3 = ["--agent", "superlite:researcher", "--model", "sonnet", "--disallowedTools", "AskUserQuestion", "Edit", "Write", "NotebookEdit", "Bash", "Artifact"]


def test_lean_argv_inserts_flags_before_the_deny_list():
    before = list(A1)
    assert fleet.lean_argv(A1) == ["--agent", "superlite:implementer", "--model", "sonnet", *FLAGS, "--disallowedTools", "AskUserQuestion", *DENY]
    assert A1 == before


def test_lean_argv_adds_a_deny_list_when_none():
    assert fleet.lean_argv(A2) == ["--agent", "x", *FLAGS, "--disallowedTools", *DENY]


def test_lean_argv_keeps_research_writers_and_repeats_nothing():
    assert fleet.lean_argv(A3) == ["--agent", "superlite:researcher", "--model", "sonnet", *FLAGS, "--disallowedTools",
                                   "AskUserQuestion", "Edit", "Write", "NotebookEdit", "Bash", "Artifact", *DENY[1:]]
    for a in (A1, A2, A3):
        assert fleet.lean_argv(fleet.lean_argv(a)) == fleet.lean_argv(a)
    out = fleet.lean_argv(["--disallowedTools", "AskUserQuestion", "--effort", "high"])
    assert out == [*FLAGS, "--disallowedTools", "AskUserQuestion", *DENY, "--effort", "high"]


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_spawn_starts_every_role_lean(world, tmp_path):
    fleet.main(["on"])
    other = tmp_path / "elsewhere"; other.mkdir()
    for i, role in enumerate(["implementer", "package-reviewer", "research"]):
        fleet.spawn(world.sd, world.plan, "sonnet" if role == "implementer" else None, other, role=role)
        argv = [c for c in world.fh.calls if c[0] == "start_agent"][i][2]
        for f in FLAGS:
            assert argv.count(f) == 1
        assert "Artifact" in argv[argv.index("--disallowedTools"):]
        assert argv[-2:] == ["--add-dir", str(world.sd.resolve())]
        if role == "implementer":
            assert argv[:6] == ["--agent", "superlite:implementer", "--model", "sonnet", "--effort", "medium"]


# --- fleet_note_help_1309 -------------------------------------------------------------------------------------------
# #1309: `fleet spawn --note` takes a file path; help and the not-found error say so.

def test_spawn_help_says_note_is_a_file(capsys):
    with pytest.raises(SystemExit) as e:
        fleet_cli.main(["spawn", "--help"])
    assert e.value.code == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "--note FILE" in out
    assert "path to a notes file appended as ## Coordinator notes to the review brief (--for-review or --package) or to a final reviewer's --brief F; inline text is not accepted" in out


def test_inline_note_text_error_says_file(world, capsys):
    fleet_cli.main(["on"])
    n = len(world.fh.calls)
    assert fleet_cli.main(["spawn", "--for-review", "T1", "--note", "check the X", "--plan", str(world.sd)]) == 2
    err = capsys.readouterr().err
    assert (f"error: note not found: {Path('check the X').resolve()}; --note takes the path of a notes file, not inline text: "
            "write the notes to a file (for example under .superlite/briefs/) and pass its path") in err
    assert len(world.fh.calls) == n


# --- fleet_run_config_681 -------------------------------------------------------------------------------------------

TTL = "CLAUDE_CODE_PROMPT_CACHE_TTL"


def _snap(world, **over):
    cfg = run_config.resolve(overrides=over or None)
    run_config.write_active(world.sd, cfg)
    return cfg


def _starts(world):
    return [c for c in world.fh.calls if c[0] == "start_agent"]


def _worker(world, wid="W1"):
    return json.loads((world.sd / "fleet.json").read_text())["workers"][wid]


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_with_model_replaces_inserts_prepends():
    A = ["--agent", "superlite:final-reviewer", "--effort", "high", "--disallowedTools", "AskUserQuestion"]
    assert fleet.with_model(A, "sonnet") == ["--agent", "superlite:final-reviewer", "--model", "sonnet", "--effort", "high", "--disallowedTools", "AskUserQuestion"]
    assert fleet.with_model(["--agent", "superlite:implementer", "--model", "sonnet"], "opus") == ["--agent", "superlite:implementer", "--model", "opus"]
    assert fleet.with_model(["--effort", "high"], "opus") == ["--model", "opus", "--effort", "high"]


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_worker_ttl_from_snapshot(world):
    fleet.main(["on"])
    _snap(world, cache_ttl={"workers": "5m"})
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert _worker(world)["launch"]["env"][TTL] == "5m"
    assert _worker(world)["launch"]["env"][TTL] == "5m"


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_worker_ttl_default_without_snapshot(world):
    fleet.main(["on"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert _worker(world)["launch"]["env"][TTL] == "1h"


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_role_pin(world, capsys):
    fleet.main(["on"])
    _snap(world, workers={"final-reviewer": "sonnet"})
    fleet.spawn(world.sd, world.plan, None, world.proj, role="final-reviewer")
    argv = _starts(world)[0][2]
    assert argv.count("--model") == 1 and argv[argv.index("--model") + 1] == "sonnet"
    assert any(json.loads(l).get("model") == "sonnet" for l in (world.sd / "metrics.jsonl").read_text().splitlines())
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert _starts(world)[1][2][_starts(world)[1][2].index("--model") + 1] == "sonnet"
    fleet.spawn(world.sd, world.plan, "haiku", world.proj)
    argv = _starts(world)[2][2]
    assert argv[argv.index("--model") + 1] == "haiku"


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_haiku_tier_keeps_haiku_prime(world, capsys):
    fleet.main(["on"])
    _snap(world, workers={"implementer": "sonnet"})
    (world.sd / "prime-haiku.md").unlink()
    with pytest.raises(SystemExit) as e:
        fleet.spawn(world.sd, world.plan, "haiku", world.proj)
    assert e.value.code == 3 and "prime-haiku.md" in capsys.readouterr().out


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_record_run_config(world):
    fleet.main(["on"])
    cfg = _snap(world)
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert _worker(world)["run_config"] == cfg["id"]


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_on_config_writes_snapshot(world):
    (world.sd / "run-configs.json").write_text(json.dumps({"configs": {"low": {"lead": {"effort": "high"}}}}))
    assert fleet.main(["on", "--config", "low", "--plan", str(world.sd)]) == 0
    snap = json.loads((world.sd / "run-config.json").read_text())
    assert snap["name"] == "low" and snap["lead"]["effort"] == "high"


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_on_bad_config_exits_2(world, capsys):
    assert fleet.main(["on", "--config", "nope", "--plan", str(world.sd)]) == 2
    assert "error: run config nope: not defined; known: default" in capsys.readouterr().err
    assert not (world.sd / "run-config.json").exists()
    assert not fleet.fs.is_on(world.sd)


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_on_without_config_keeps_snapshot(world):
    cfg = _snap(world, cache_ttl={"workers": "5m"})
    assert fleet.main(["on", "--plan", str(world.sd)]) == 0
    assert json.loads((world.sd / "run-config.json").read_text()) == cfg


# --- fleet_seam_2a --------------------------------------------------------------------------------------------------

class FakeBackend:
    name = "fake"

    def __init__(self, gone=False, st=None):
        self.calls, self.is_gone, self.st, self.raise_first = [], gone, st or {}, None

    def spawn(self, sd, plan, tier, project, cfg, env, role, after, **kw):
        self.calls.append(("spawn", role, after))
        if self.raise_first and len(self.calls) == 1: raise self.raise_first
        return {"id": "W1"}

    def stop(self, sd, wid, w): self.calls.append(("stop", sd, wid, dict(w))); return "stopped"

    def gone(self, sd, wid, w): self.calls.append(("gone", wid)); return self.is_gone

    def states(self, sds): self.calls.append(("states",)); return dict(self.st), True


def _use(monkeypatch, fake):
    monkeypatch.setattr(worker_backend, "get", lambda name, client=None: fake if name == "fake" else fleet_adapters.HerdrBackend(client))


def _fleet_json(world, **extra):
    (world.sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}, **extra}))


def test_spawn_routes_through_backend(world, monkeypatch):
    fake = FakeBackend(); _use(monkeypatch, fake); _fleet_json(world, backend="fake")
    monkeypatch.setattr(fleet.ml, "gate", lambda *a, **k: None)
    assert fleet.spawn(world.sd, world.plan, None, world.proj, cfg={}, env={}) == {"id": "W1"}
    assert fake.calls == [("spawn", "implementer", None)]
    fake2 = FakeBackend(); slow = fleet._Slow("W1", "a", "slow"); fake2.raise_first = slow; _use(monkeypatch, fake2)
    assert fleet.spawn(world.sd, world.plan, None, world.proj, cfg={}, env={}) == {"id": "W1"}
    assert fake2.calls == [("spawn", "implementer", None), ("spawn", "implementer", slow)]


def test_stop_routes_through_backend(world, monkeypatch):
    fake = FakeBackend(); _use(monkeypatch, fake)
    rec = {"name": "sl-x-w1", "state": "ready", "role": "implementer", "backend": "fake", "thread": "thr-1"}
    _fleet_json(world, workers={"W1": rec})
    monkeypatch.setattr(fleet.hc, "exit_agent", lambda *a, **k: pytest.fail("exit_agent called"))
    monkeypatch.setattr(fleet.hc, "close_pane", lambda *a, **k: pytest.fail("close_pane called"))
    fleet.stop(world.sd, ["W1"])
    assert fake.calls == [("stop", world.sd, "W1", rec)]
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "stopped"


def test_status_gone_routes_through_backend(world, monkeypatch, capsys):
    fake = FakeBackend(gone=True); _use(monkeypatch, fake)
    _fleet_json(world, workers={"W1": {"name": "sl-x-w1", "state": "ready", "role": "implementer", "backend": "fake", "thread": "thr-1"}})
    fleet.main(["status"])
    out = capsys.readouterr().out
    assert ("gone", "W1") in fake.calls and "W1 dead" in out


def test_pane_state_non_herdr(world, monkeypatch):
    fake = FakeBackend(st={"sl-x-w1": "idle"}); _use(monkeypatch, fake)
    w = {"backend": "fake", "thread": "x", "name": "sl-x-w1"}
    cache = {}
    assert fleet._pane_state(world.sd, "W1", w, cache) == "idle"
    assert fleet._pane_state(world.sd, "W1", w, cache) == "idle"
    assert fake.calls == [("states",)]
    reads = []
    monkeypatch.setattr(fleet_panes, "_hc_call", lambda name, *a: reads.append(name) or {"sl-x-w2": "working"})
    hc_cache = {}
    assert fleet._pane_state(world.sd, "W2", {"name": "sl-x-w2"}, hc_cache) == "working"
    fleet._pane_state(world.sd, "W2", {"name": "sl-x-w2"}, hc_cache)
    assert reads == ["agent_states"]


def test_choose_account_uses_live_by_account(world, monkeypatch):
    usage = {"accounts": [acc("claude1", 1, weekly_all=30), acc("claude2", 2, weekly_all=10)]}
    listing = {"accounts": [{"name": f"claude{i}", "dir": f"/u/.claude-account{i}"} for i in (1, 2)]}
    monkeypatch.setattr(fleet.ac, "read_usage", lambda env=None: usage); monkeypatch.setattr(fleet.ac, "read_listing", lambda env=None: listing)
    assert fleet.choose_account(world.sd, None, {"HOME": "/u"})[0] == "claude2"
    seen = []
    monkeypatch.setattr(worker_backend, "live_by_account", lambda own, client=None: seen.append(client) or {"claude2": 3})
    assert fleet.choose_account(world.sd, None, {"HOME": "/u"})[0] == "claude1"
    assert seen == [fleet.hc]


def test_set_on_backend_field(world):
    assert fleet_state.set_on(world.sd, "sl:x", [])["backend"] == "herdr"
    assert fleet_state.set_on(world.sd, "sl:x", [], backend="t3")["backend"] == "t3"
    assert json.loads((world.sd / "fleet.json").read_text())["backend"] == "t3"


def test_fleet_on_stores_herdr_backend(world):
    fleet.main(["on"])
    assert json.loads((world.sd / "fleet.json").read_text())["backend"] == "herdr"


def test_register_pool_backend(world):
    fleet._register_pool(world.sd, "W2", "sonnet", "claude1", backend="t3")
    fleet._register_pool(world.sd, "W3", "sonnet", "claude1")
    ag = {a["id"]: a for a in json.loads((world.sd / "pool.json").read_text())["agents"]}
    assert ag["W2"]["backend"] == "t3" and ag["W2"]["account"] == "claude1" and ag["W3"]["backend"] == "herdr"


# --- fleet_state ----------------------------------------------------------------------------------------------------

def sd(tmp_path):
    d = tmp_path / ".superlite"; d.mkdir(); return d


def test_load_missing_file_returns_default(tmp_path):
    assert fleet_state.load(sd(tmp_path)) == {"on": False, "workers": {}, "next": 1, "accounts": [], "workspace_id": None, "root_pane": None, "label": ""}
    assert fleet_state.is_on(tmp_path / ".superlite") is False


def test_set_on_then_is_on_and_ids(tmp_path):
    d = sd(tmp_path); fleet_state.set_on(d, "sl:x", ["claude1"])
    assert fleet_state.is_on(d) is True and fleet_state.load(d)["accounts"] == ["claude1"]
    assert fleet_state.next_id(d) == "W1" and fleet_state.next_id(d) == "W2" and fleet_state.load(d)["next"] == 3


def test_worker_lifecycle(tmp_path):
    d = sd(tmp_path); fleet_state.set_on(d, "sl:x", ["claude1"])
    w = fleet_state.add_worker(d, "W1", "w6:p1", "claude1", "superlite:implementer", "sonnet")
    assert w["state"] == "starting" and w["pane_id"] == "w6:p1" and w["name"] == fleet_state.agent_name(d, "W1")
    assert fleet_state.set_state(d, "W1", "busy", "T3")["task"] == "T3"
    assert list(fleet_state.workers(d, "busy")) == ["W1"] and fleet_state.workers(d, "ready") == {}
    fleet_state.set_workspace(d, "w6", "w6:p1"); assert fleet_state.load(d)["workspace_id"] == "w6"


def test_save_is_atomic_and_rereadable(tmp_path):
    d = sd(tmp_path); data = fleet_state.load(d); data["on"] = True; fleet_state.save(d, data)
    assert json.loads(fleet_state.path(d).read_text())["on"] is True and not list(d.glob("*.tmp"))
    assert fleet_state.load(d) == data


def test_set_state_unknown_worker_raises_keyerror(tmp_path):
    import pytest
    d = sd(tmp_path); fleet_state.set_on(d, "sl:x", [])
    with pytest.raises(KeyError): fleet_state.set_state(d, "W9", "busy")


def test_set_off_removes_file_and_is_on_false(tmp_path):
    d = sd(tmp_path); fleet_state.set_on(d, "sl:x", []); fleet_state.set_off(d)
    assert not fleet_state.path(d).exists() and fleet_state.is_on(d) is False


def test_next_id_parallel_is_unique(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    d = sd(tmp_path)
    with ThreadPoolExecutor(8) as ex:
        ids = list(ex.map(lambda _: fleet_state.next_id(d), range(8)))
    assert sorted(ids) == sorted("W%d" % i for i in range(1, 9)) and not list(d.glob("*.tmp"))


def test_set_off_under_concurrent_writer(tmp_path):
    import threading, time
    d = sd(tmp_path); fleet_state.set_on(d, "sl:x", ["claude1"])
    held = threading.Event()
    def writer():
        with fleet_state.locked(d):
            held.set(); data = fleet_state.load(d); time.sleep(0.3); data["on"] = True; fleet_state.save(d, data)
    t = threading.Thread(target=writer); t.start(); held.wait()
    fleet_state.set_off(d); t.join()
    assert not fleet_state.path(d).exists()


@pytest.mark.parametrize("folder", ["maxOS", ".claude-account1", "My Project (v2)", "x" * 60, "-", "ünïcödé", "9lives"])
def test_agent_name_always_matches_the_herdr_pattern(tmp_path, folder):
    d = tmp_path / folder / ".superlite"; d.mkdir(parents=True)
    for wid in ("W1", "W12", "W999"):
        name = fleet_state.agent_name(d, wid)
        assert re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name) and name.startswith("sl-") and name.endswith("-" + wid.lower())


# --- fleet_wiring_b243 ----------------------------------------------------------------------------------------------
# #902/#909 wiring in fleet.py: --over-limit bounds and rank reach the machine gate, live_workers, the not-sent line,
# the skipped-accounts line and the waits-on suffix of `fleet status`.

def put(sd, **states):
    with fleet_state.locked(sd):
        d = fleet_state.load(sd)
        for wid, st in states.items():
            d["workers"][wid] = {"id": wid, "state": st, "pane_id": "p" + wid, "account": "claude3", "role": "implementer"}
        fleet_state.save(sd, d)


def test_bound_without_over_limit_exits_2(world, monkeypatch, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    monkeypatch.setattr(fleet_cli.ml, "gate", lambda *a, **k: pytest.fail("gate ran"))
    assert fleet_cli.main(["spawn", "--role", "research", "--max-workers", "6", "--plan", str(world.sd)]) == 2
    assert "error: --max-workers and --min-swap-free-mb bound --over-limit; pass --over-limit too" in capsys.readouterr().err


def test_bounds_and_rank_reach_gate(world, monkeypatch):
    fleet_cli.main(["on"])
    put(world.sd, W1="busy", W2="stopped")
    calls = []
    monkeypatch.setattr(fleet_cli.ml, "gate", lambda what, wait, over=False, **k: calls.append((over, k)) or None)
    monkeypatch.setattr(fleet_cli, "_spawn", lambda *a, **k: {"id": "W9"})
    fleet_cli.main(["spawn", "--role", "research", "--over-limit", "--max-workers", "6", "--min-swap-free-mb", "1024", "--plan", str(world.sd)])
    rw = calls[-1][1].pop("run_workers")
    assert calls[-1] == (True, {"rank": 1, "bounds": {"max_workers": 6, "min_swap_free_mb": 1024}})
    assert callable(rw) and rw() == fleet_cli.live_workers(world.sd)
    assert fleet_cli.live_workers(world.sd) == 1
    for role in ("package-reviewer", "final-reviewer"):
        fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj, role=role)
        assert calls[-1][1]["rank"] == 0 and calls[-1][1]["bounds"] is None and calls[-1][1]["run_workers"] is None


def test_live_workers_example(world):
    fleet_cli.main(["on"])
    put(world.sd, W1="busy", W2="ready", W3="stopped", W4="blocked", W5="starting")
    assert fleet_cli.live_workers(world.sd) == 3


def test_for_dispatch_and_for_review_pass_bounds(world, monkeypatch, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    seen = []
    monkeypatch.setattr(fleet_cli, "for_dispatch", lambda *a, **k: seen.append(("dispatch", k.get("bounds"))) or 0)
    monkeypatch.setattr(fleet_cli, "for_review", lambda *a, **k: seen.append(("review", k.get("bounds"))) or 0)
    b = {"max_workers": 6, "min_swap_free_mb": None}
    fleet_cli.main(["spawn", "--for-dispatch", "--over-limit", "--max-workers", "6", "--plan", str(world.plan)])
    fleet_cli.main(["spawn", "--for-review", "T1", "--over-limit", "--max-workers", "6", "--plan", str(world.plan)])
    assert seen == [("dispatch", b), ("review", b)]
    # the dispatch round's fresh lines reach _spawn_quiet with the same bounds
    got = []
    monkeypatch.undo()
    monkeypatch.setattr(fleet_cli, "spawn", lambda *a, **k: got.append(k.get("bounds")) or {"id": "W1"})
    fleet_cli._spawn_quiet(world.sd, world.plan, "sonnet", world.proj, True, 0.0, bounds=b)
    assert got == [b]


def test_for_review_blocked_line_names_worker(world, monkeypatch, capsys):
    from superlite.fleet import io as fio
    fleet_cli.main(["on"]); capsys.readouterr()
    (world.sd / "progress.md").write_text("- commit T1 abc1234 first\n")
    monkeypatch.setattr(fleet_cli, "spawn", lambda *a, **k: put(world.sd, W1="ready") or {"id": "W1"})
    monkeypatch.setattr(fleet_io, "stop", lambda *a, **k: None)
    monkeypatch.setattr(fio, "review_brief", lambda *a, **k: "BRIEF\n")
    def boom(*a, **k):
        raise fio.hc.HerdrError("x", "stalled")
    monkeypatch.setattr(fio, "send_brief", boom)
    assert fleet_cli.main(["spawn", "--for-review", "T1", "--plan", str(world.plan)]) == 3
    assert "BLOCKED: W1 review-T1 not sent (stalled)" in capsys.readouterr().out


def test_choose_account_prints_skip_line(world, monkeypatch, capsys):
    fleet_cli.main(["on", "--accounts", "claude1,claude3"])
    usage = {"accounts": [acc("claude1", 1, weekly_all=100), acc("claude3", 3, weekly_all=3)]}
    monkeypatch.setattr(fleet_cli.ac, "read_usage", lambda env=None: usage)
    capsys.readouterr()
    assert fleet_cli.choose_account(world.sd, "sonnet", {})[0] == "claude3"
    assert "accounts skipped: claude1 (weekly_all 100%)" in capsys.readouterr().err.splitlines()


def test_status_appends_waits(world, monkeypatch, capsys):
    fleet_cli.main(["on"])
    put(world.sd, W1="busy", W2="ready")
    monkeypatch.setattr(fleet_panes, "agent_gone", lambda name: False)
    monkeypatch.setattr(fleet_waits, "suffixes", lambda sd, workers: {"W1": " waits on run_tests --full 8 min"})
    capsys.readouterr()
    fleet_cli.main(["status"])
    lines = capsys.readouterr().out.splitlines()
    assert next(l for l in lines if l.startswith("W1 busy")).endswith(" waits on run_tests --full 8 min")
    assert not next(l for l in lines if l.startswith("W2 ready")).endswith("min")
    def broken(sd, workers):
        raise RuntimeError("ps failed")
    monkeypatch.setattr(fleet_waits, "suffixes", broken)
    fleet_cli.main(["status"])
    assert next(l for l in capsys.readouterr().out.splitlines() if l.startswith("W1 busy")).endswith("task=-")


def test_fallback_spawn_after_unsent_remote_brief_keeps_bounds(world, monkeypatch):
    from superlite.fleet import io as fio
    fleet_cli.main(["on"])
    brief = world.sd / "b.md"; brief.write_text("do it\n")
    seen = []
    def fake_spawn(sd, plan, tier, proj, **k):
        seen.append(k.get("bounds")); wid = "W%d" % len(seen)
        fleet_state.add_worker(sd, wid, "p%d" % len(seen), "claude1", "research", "sonnet")
        return {"id": wid, "pane_id": "p%d" % len(seen)}
    def send(sd, wid, *a, **k):
        if wid == "W1":
            raise OSError("not taken")
    monkeypatch.setattr(fleet_cli, "spawn", fake_spawn)
    monkeypatch.setattr(fleet_io, "stop", lambda *a, **k: None)
    monkeypatch.setattr(fleet_cli, "_unavailable", lambda *a, **k: None)
    monkeypatch.setattr(fleet_cli, "add_constraints", lambda *a, **k: None)
    monkeypatch.setattr(fio, "send_brief", send)
    monkeypatch.setattr(fleet_cli, "_placed", lambda *a, **k: "box")
    fleet_cli.main(["spawn", "--role", "research", "--over-limit", "--max-workers", "6", "--brief", str(brief), "--plan", str(world.sd)])
    assert len(seen) == 2 and seen[-1] == seen[0] and seen[-1]["max_workers"] == 6


# --- fleet_worker_spec ----------------------------------------------------------------------------------------------

KEYS = {"wid", "name", "account", "cdir", "shared", "agent", "model", "effort", "launch", "argv", "wenv", "cwd", "record", "names", "note", "prime", "solo", "pool_tier", "tail"}
HEAD = ["--agent", "superlite:implementer", "--model", "sonnet", "--effort", "medium", "--strict-mcp-config", "--no-chrome", "--disable-slash-commands", "--allowedTools"]
TAIL = ["--disallowedTools", "AskUserQuestion", "Bash(git checkout *)", "Bash(git restore *)", "Bash(git stash)", "Bash(git stash *)", "Artifact", "ArtifactComments", "ArtifactData", "ListAgents", "ReadNotifications", "ReportFindings"]


def test_worker_spec_keys_and_values(world):
    s = fleet.worker_spec(world.sd, world.plan, None, world.proj, {}, {"HOME": "/u"}, "implementer", None)
    assert set(s) == KEYS
    assert (s["wid"], s["name"], s["account"], s["cdir"], s["shared"]) == ("W1", "sl-proj-main-w1", "claude3", "/u/.claude-account3", "claude3")
    assert (s["agent"], s["model"], s["effort"], s["prime"], s["solo"], s["pool_tier"], s["tail"], s["names"], s["note"]) == ("superlite:implementer", "sonnet", "medium", "prime.md", False, "sonnet", "", [], "")
    assert s["cwd"] == str(world.proj) and s["record"]["launch"] == {"argv": s["argv"], "env": s["wenv"], "cwd": s["cwd"]}


def test_choose_account_instances_filter(world):
    got = fleet.choose_account(world.sd, "sonnet", {"HOME": "/u"}, instances={"c1": "/u/.claude-account1"})
    assert got == ("claude1", "/u/.claude-account1", "claude1")
    assert fleet.choose_account(world.sd, "sonnet", {"HOME": "/u"})[0] == "claude3"


def test_choose_account_no_instance_blocked(world, capsys):
    with pytest.raises(SystemExit) as e:
        fleet.choose_account(world.sd, "sonnet", {"HOME": "/u"}, instances={"c9": "/u/.claude-account9"})
    assert e.value.code == 3 and "BLOCKED: no account with headroom" in capsys.readouterr().out


def test_retry_account_keeps_instances(world):
    assert fleet._retry_account(world.sd, "sonnet", {"HOME": "/u"}, "claude1", instances={"c1": "/u/.claude-account1"})[0] == "claude1"


def test_spawn_unchanged_after_extraction(world):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    w = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    argv = w["launch"]["argv"]
    if not REAL:  # the seam check (SUPERLITE_REAL=1) runs the real herdr_client: no in-process call list
        start = next(c for c in world.fh.calls if c[0] == "start_agent")
        assert start[1] == "sl-proj-main-w1" and start[2] == argv
    assert argv[:10] == HEAD and argv[10].startswith("Read(//") and argv[11:] == TAIL
    assert {k: v for k, v in w.items() if k not in ("launch", "run_config")} == {"name": "sl-proj-main-w1", "account": "claude3", "agent": "superlite:implementer", "tier": "sonnet", "model": "sonnet", "state": "ready", "task": None, "role": "implementer", "one_turn": False, "pane_id": "w6:p1"}
    assert w["launch"]["env"]["CLAUDE_CONFIG_DIR"] == "/u/.claude-account3" and w["launch"]["env"]["SUPERLITE_FLEET_WORKER"] == "W1"


def test_own_counts_t3_threads(world, monkeypatch):
    fleet.main(["on"])
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W5"] = {"backend": "t3", "thread": "thr-1", "state": "busy", "account": "claude1"}
    (world.sd / "fleet.json").write_text(json.dumps(data))
    seen = []
    monkeypatch.setattr(worker_backend, "live_by_account", lambda own, client=None: seen.append(set(own)) or {})
    fleet.choose_account(world.sd, "sonnet", {"HOME": "/u"})
    assert "thr-1" in seen[0]


def test_baseline_reads_t3_entries(dwld, monkeypatch):  # noqa: F811
    fleet.main(["on"]); fleet.spawn(dwld.sd, dwld.plan, "sonnet", dwld.proj)
    p = dwld.sd / "pool.json"; d = json.loads(p.read_text()); d["agents"][0]["backend"] = "t3"; p.write_text(json.dumps(d))
    monkeypatch.setattr(fleet_io, "baseline_k", lambda sd, wid: 14.4, raising=False)
    assert _go(dwld) == 0
    assert json.loads(p.read_text())["agents"][0]["baseline_k"] == 14.4
