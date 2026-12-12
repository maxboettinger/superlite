"""Core layer: state and run config, json files, process runner, telemetry, machine load, accounts and usage
limits, compaction, stores, harness, owners, paths, config and git."""
from __future__ import annotations

import _fixtures
import argparse
import atexit
import contextlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import types
from backlog_fixtures import batch as b
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tools.golden import golden
from typing import Any

import pytest
from _fixtures import FIXTURES
from helpers import chain_scripts as t031, make_plan, PREDICT, pt, run, run_scripts as trs, SCRIPTS
from helpers.fleet import acc, DIRS, ERR, fleet_io_world as fleet_io_world_alt, io, LABELS, lim, LIMIT_KEYS, remember, unreadable, usage, world
from helpers.golden_fakes import _attempt_args, CASE, env, Fake, flaky
from helpers.state_dirs import A, ORCH, plug, repo, sl, state as state_alt, STATE_PLUGIN_FOLDER_A as STATE_PLUGIN_FOLDER_A_alt
from helpers.state_probes import _cwd_holds_sd, _cwd_outside_git, _external_repo_tree, _linked_outside, _nested_below, _nested_in_task_tree, _old_submodule, _own_is_a_file, _own_is_home, _own_symlinks_to_sd, _probe, _remote_tree, _same, _state_outside_git, _submodule, _symlinked_run, checkout, linked, NESTED, outside_git, run_of
from helpers.workflow import plan
from hook_cmd import hook_argv

from superlite.backends import t3_registry
from superlite.backlog import base as _backlog_base
from superlite.backlog import cli as backlog
from superlite.backlog import state as backlog_state
from superlite.backlog import state as bs
from superlite.core import accounts
from superlite.core import accounts as ac
from superlite.core import claude_auth, compact_due
from superlite.core import jsonfile
from superlite.core import machine_load as ml
from superlite.core import proc as _pyrun
from superlite.core import run_config
from superlite.core import run_config as rc
from superlite.core import state
from superlite.core import telemetry
from superlite.core import usage_limits as ul
from superlite.fleet import cli as fleet
from superlite.fleet import mcp as fleet_mcp
from superlite.fleet import mcp_check
from superlite.fleet import panes as _fleet_panes
from superlite.fleet import placement as fp
from superlite.fleet import remote as fr
from superlite.fleet import remote_account as fra
from superlite.fleet import state as fleet_state
from superlite.gitops import autocommit
from superlite.gitops import run_archive
from superlite.gitops import ship_lock
from superlite.metrics import usage as metrics
from superlite.opinion import records as opinion_records
from superlite.opinion import results as opinion_results
from superlite.orchestrator import corrections
from superlite.orchestrator import history
from superlite.orchestrator import incident
from superlite.orchestrator import plan_ops as _plan_tools_orchestrator
from superlite.plan import next_tasks
from superlite.reporting import experiment
from superlite.reporting import report
from superlite.reporting import telemetry_export
from superlite.testing import full_queue
from superlite.testing import suite_time
from superlite.testing import testcmd
from superlite.workflow import finish
from superlite.workflow import plan_tools
from superlite.workflow import pt_review
from superlite.workflow import run_tests

import _fixtures  # noqa: F401  drops the host vars, sets the disk floor 0 and a git identity, copies the fixtures
from _fixtures import HOST_VARS
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]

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



# --- accounts
FAKE = FIXTURES / "fleet" / "claude-profile"
def test_picks_lowest_weekly():
    u = {"accounts": [acc("claude1", 1, weekly_all=65), acc("claude3", 3, weekly_all=3, session=22)]}
    assert ac.pick_account(u, ["claude1", "claude3"]) == "claude3"
def test_session_kind_is_the_5_hour_cap():
    u = {"accounts": [acc("claude1", 1, session=90, weekly_all=10)]}
    assert ac.pick_account(u, ["claude1"]) is None and ac.reasons(u, ["claude1"]) == ["claude1: 5-hour 90%"]
    assert ac.pick_account({"accounts": [acc("claude1", 1, session=89, weekly_all=10)]}, ["claude1"]) == "claude1"
    old = {"accounts": [acc("claude1", 1, five_hour=95, weekly_all=10)]}  # the kind of older claude-profile reports
    assert ac.pick_account(old, ["claude1"]) is None and ac.reasons(old, ["claude1"]) == ["claude1: 5-hour 95%"]
def test_weekly_100_is_skipped():
    u = {"accounts": [acc("claude1", 1, session=0, weekly_all=100), acc("claude2", 2, weekly_all=99)]}
    assert ac.pick_account(u, ["claude1", "claude2"]) == "claude2"
def test_tie_lowest_n_wins():
    u = {"accounts": [acc("claude3", 3, weekly_all=40), acc("claude1", 1, weekly_all=40)]}
    assert ac.pick_account(u, ["claude3", "claude1"]) == "claude1"
def test_error_account_skipped():
    a = acc("claude1", 1, weekly_all=1); a["error"] = "login expired"
    u = {"accounts": [a, acc("claude2", 2, weekly_all=50)]}
    assert ac.pick_account(u, ["claude1", "claude2"]) == "claude2"
    assert "claude1: usage unreadable: login expired" in ac.reasons(u, ["claude1", "claude2"])
def test_empty_usage_takes_first_allowed():
    assert ac.pick_account({}, ["claude2", "claude1"]) == "claude2"
def test_allowed_filters_usage():
    u = {"accounts": [acc("claude1", 1, weekly_all=1), acc("claude2", 2, weekly_all=50)]}
    assert ac.pick_account(u, ["claude2"]) == "claude2"
def test_account_dir_and_current(monkeypatch):
    listing = {"accounts": [{"name": "claude1", "dir": "/x/.claude-account1"}]}
    assert ac.account_dir(listing, "claude1") == "/x/.claude-account1"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/y"); assert ac.account_dir(listing, "current") == "/y"
    monkeypatch.delenv("CLAUDE_CONFIG_DIR"); assert ac.account_dir(listing, "current") == os.path.expanduser("~/.claude")
    assert ac.account_dir(listing, "current", {"CLAUDE_CONFIG_DIR": "/z"}) == "/z" and ac.account_dir(listing, "current", {}) == os.path.expanduser("~/.claude")
    assert ac.account_dir(listing, "nope") is None
def test_missing_binary_returns_empty():
    env = {**os.environ, "SUPERLITE_CLAUDE_PROFILE_BIN": "/nonexistent/claude-profile"}
    assert ac.read_usage(env) == {} and ac.read_listing(env) == {}
def test_fake_binary_parsed_and_bad_json_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    env = {**os.environ, "SUPERLITE_CLAUDE_PROFILE_BIN": str(FAKE), "FAKE_PROFILE_USAGE": json.dumps({"accounts": [acc("claude1", 1, weekly_all=5)]})}
    env["FAKE_PROFILE_USAGE"] = "not json"; assert ac.read_usage(env) == {}  # no stored reading yet
    env["FAKE_PROFILE_USAGE"] = json.dumps({"accounts": [acc("claude1", 1, weekly_all=5)]})
    assert ac.read_usage(env)["accounts"][0]["name"] == "claude1"
    env["FAKE_PROFILE_USAGE"] = "not json"
    again = ac.read_usage(env)["accounts"]  # rebuilt from the store
    assert [a["name"] for a in again] == ["claude1"] and "stale_s" in again[0]
def test_account_dir_path_entry_needs_no_listing(monkeypatch):
    monkeypatch.setenv("HOME", "/h")
    assert ac.account_dir({}, "/tmp/.claude-x") == "/tmp/.claude-x" and ac.account_dir({}, "~/.claude-y") == "/h/.claude-y"
    assert ac.entry_name("/tmp/.claude-x/") == ".claude-x" and ac.entry_name("claude1") == "claude1"
    assert ac.account_dir({}, "claude1") is None
def test_account_dir_reads_dir_field_of_claude_profile_schema_1():
    listing = {"schema_version": 1, "active": "claude2", "accounts": [
        {"name": "claude2", "n": 2, "dir": "/Users/max/.claude", "available": True, "active": True, "plan": "Ultra", "signed_in": True}]}
    assert ac.account_dir(listing, "claude2") == "/Users/max/.claude"
def test_default_dir_is_home_dot_claude_only():
    env = {"HOME": "/u"}
    assert ac.is_default_dir("/u/.claude", env) and ac.is_default_dir("/u/.claude/", env)
    assert not ac.is_default_dir("/u/.claude-account1", env) and not ac.is_default_dir("/v/.claude", env)
def test_current_without_config_dir_is_the_default_dir_of_that_env():
    assert ac.account_dir({}, "current", {"HOME": "/u"}) == "/u/.claude"
def _spread_usage():
    return {"accounts": [acc("a", 1, weekly_all=10), acc("b", 2, weekly_all=30)]}
def test_spread_prefers_unused_account():
    u = _spread_usage()
    assert ac.pick_account(u, ["a", "b"]) == "a" and ac.pick_account(u, ["a", "b"], running={}) == "a"
    assert ac.pick_account(u, ["a", "b"], running={"a": 1}) == "b"
def test_spread_ties_by_weekly():
    u = _spread_usage()
    assert ac.pick_account(u, ["a", "b"], running={"a": 1, "b": 1}) == "a"
    assert ac.pick_account(u, ["a", "b"], running={"a": 2, "b": 1}) == "b"
def test_spread_does_not_pick_a_skipped_account():
    u = {"accounts": [acc("a", 1, weekly_all=10), acc("b", 2, weekly_all=30, session=95)]}
    assert ac.pick_account(u, ["a", "b"], running={"a": 3}) == "a"
def test_spread_without_usage_takes_the_least_used_entry():
    assert ac.pick_account({}, ["x", "y"], running={"x": 1}) == "y" and ac.pick_account({}, ["x", "y"], running={}) == "x"
def test_weekly_scoped_counts_for_its_model():
    sonnet = {"accounts": [acc("a", 1, lim("weekly_scoped", 50, "Sonnet", 50), weekly_all=10)]}
    assert ac.pick_account(sonnet, ["a"], tier="sonnet") is None
    assert ac.pick_account(sonnet, ["a"], tier="haiku") == "a" and ac.pick_account(sonnet, ["a"]) == "a"
    assert ac.reasons(sonnet, ["a"], tier="sonnet") == ["a: weekly_scoped Sonnet 50%"] and ac.reasons(sonnet, ["a"]) == []
    fable = {"accounts": [acc("a", 1, lim("weekly_scoped", 60, "Fable", 50))]}
    assert ac.pick_account(fable, ["a"], tier="sonnet") == "a"
    uncapped = {"accounts": [acc("a", 1, lim("weekly_scoped", 100, "Sonnet", None))]}
    assert ac.pick_account(uncapped, ["a"], tier="sonnet") is None
    below = {"accounts": [acc("a", 1, lim("weekly_scoped", 99, "Sonnet", None))]}
    assert ac.pick_account(below, ["a"], tier="sonnet") == "a"
def test_fixtures_use_real_shape():
    u = {"accounts": [acc("a", 1, lim("weekly_scoped", 50, "Sonnet", 50), session=1, weekly_all=2)]}
    limits = [l for a in u["accounts"] for l in a["limits"]]
    assert {l["kind"] for l in limits} == {"session", "weekly_all", "weekly_scoped"} and all(set(l) == LIMIT_KEYS for l in limits)
    for f in (FIXTURES / "fleet").glob("*.json"):
        for a in json.loads(f.read_text()).get("accounts") or []:
            assert all(LIMIT_KEYS <= set(l) for l in a.get("limits") or []), f


# --- accounts_cli_b54
USAGE = {"accounts": [
    {"name": "claude1", "n": 1, "limits": [{"kind": "session", "percent": 12}, {"kind": "weekly_all", "percent": 40}]},
    {"name": "claude2", "n": 2, "limits": [{"kind": "session", "percent": 95}, {"kind": "weekly_all", "percent": 10}]},
    {"name": "claude3", "n": 3, "error": "token expired"},
    {"name": "claude4", "n": 4, "limits": [{"kind": "session", "percent": 5}, {"kind": "weekly_all", "percent": 20},
                                            {"kind": "weekly_scoped", "label": "Opus", "percent": 100}]}]}
def test_lines_per_account(monkeypatch, capsys):
    monkeypatch.setattr(ac, "read_usage", lambda env=None: USAGE)
    assert ac.main([]) == 0
    assert capsys.readouterr().out.splitlines() == ["claude1 ok 5h=12% weekly=40%", "claude2 skip 5-hour 95%",
                                                    "claude3 skip usage unreadable: token expired", "claude4 ok 5h=5% weekly=20%"]
def test_tier_adds_the_scoped_cap(monkeypatch, capsys):
    monkeypatch.setattr(ac, "read_usage", lambda env=None: USAGE)
    assert ac.main(["--tier", "opus"]) == 0
    assert capsys.readouterr().out.splitlines()[3] == "claude4 skip weekly_scoped Opus 100%"
def test_no_usage_data_prints_usage_and_exits_3(monkeypatch, capsys):
    monkeypatch.setattr(ac, "read_usage", lambda env=None: {})
    assert ac.main([]) == 3
    cap = capsys.readouterr()
    assert cap.out == ""
    assert "accounts: no usage data from claude-profile usage --json" in cap.err and "usage: sl accounts [--tier MODEL]" in cap.err
def test_sl_accounts_runs_main(tmp_path):
    fake = tmp_path / "claude-profile"
    fake.write_text("#!/bin/sh\nif [ \"$1\" = usage ]; then echo '" + json.dumps(USAGE) + "'; exit 0; fi\nexit 1\n")
    fake.chmod(0o755)
    r = subprocess.run([str(SCRIPTS / "sl"), "accounts"], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "SUPERLITE_CLAUDE_PROFILE_BIN": str(fake)})
    assert r.returncode == 0 and r.stdout.splitlines()[0] == "claude1 ok 5h=12% weekly=40%"
def test_nameless_and_non_object_entries(monkeypatch, capsys):
    monkeypatch.setattr(ac, "read_usage", lambda env=None: {"accounts": ["junk", {"limits": []}, {"name": "c", "limits": []}]})
    assert ac.main([]) == 0
    assert capsys.readouterr().out.splitlines() == ["? ok 5h=0% weekly=0%", "c ok 5h=0% weekly=0%"]


# --- accounts_fallback_909
@pytest.fixture
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    monkeypatch.setattr(ac, "read_listing", lambda env=None: {"accounts": []})
    return tmp_path
def iso(delta_s):
    return (datetime.now(timezone.utc) + timedelta(seconds=delta_s)).isoformat()
def store(name, age_s, now, *limits, n=1):
    f = ac._store()
    f.parent.mkdir(parents=True, exist_ok=True)
    last = json.loads(f.read_text()) if f.exists() else {}
    last[name] = {"at": now - age_s, "account": {"name": name, "n": n, "limits": list(limits)}}
    f.write_text(json.dumps(last))
def limit(kind, pct, resets):
    return {**lim(kind, pct), "resets_at": resets}
@pytest.mark.usefixtures("_home")
def test_failed_reading_uses_old_stored_reading(capsys):
    now = time.time()
    store("a", 7200, now, limit("weekly_all", 100, iso(3600)), limit("session", 95, iso(-60)))
    out = ac.with_fallback({"accounts": [{"name": "a", "error": "timeout"}]}, now=now)
    (a,) = out["accounts"]
    assert [x["kind"] for x in a["limits"]] == ["weekly_all"] and a["error"] is None and a["stale_s"] == 7200
    assert capsys.readouterr().err.splitlines() == ["a: usage unreadable (timeout); using its reading from 2 h ago"]
@pytest.mark.usefixtures("_home")
def test_whole_call_failure_uses_store(capsys):
    now = time.time()
    store("a", 7200, now, limit("weekly_all", 100, iso(3600)))
    out = ac.with_fallback({}, now=now)
    assert len(out["accounts"]) == 1 and out["accounts"][0]["name"] == "a" and out["accounts"][0]["stale_s"] == 7200
    assert capsys.readouterr().err.splitlines() == ["usage: claude-profile usage gave no report; using last readings: a 2 h old"]
@pytest.mark.usefixtures("_home")
def test_whole_call_failure_empty_store(capsys):
    assert ac.with_fallback({}, now=time.time()) == {}
    assert capsys.readouterr().err == ""
@pytest.mark.usefixtures("_home")
def test_old_full_account_still_skipped():
    now = time.time()
    store("a", 7200, now, limit("weekly_all", 100, iso(3600)))
    store("b", 600, now, limit("weekly_all", 10, iso(3600)), n=2)
    usage = ac.with_fallback({}, now=now)
    assert ac.pick_account(usage, ["a", "b"]) == "b"
    assert ac.reasons(usage, ["a", "b"]) == ["a: weekly_all 100%"]
@pytest.mark.usefixtures("_home")
def test_age_text_examples():
    assert ac.age_text(600) == "10 min"
    assert ac.age_text(7199) == "119 min"
    assert ac.age_text(7200) == "2 h"
    assert ac.age_text(90000) == "25 h"
@pytest.mark.usefixtures("_home")
def test_skip_line_examples():
    U = {"accounts": [{"name": "a", "limits": [{"kind": "weekly_all", "percent": 100}]}, {"name": "b", "limits": []},
                      {"name": "c", "error": "timeout"}]}
    assert ac.skip_line(U, ["a", "b", "c"]) == "accounts skipped: a (weekly_all 100%), c (usage unreadable: timeout)"
    assert ac.skip_line(U, ["a", "b", "c"], signed_out=["d"]) == "accounts skipped: a (weekly_all 100%), c (usage unreadable: timeout), d (signed out)"
    assert ac.skip_line(U, ["b"]) is None
    assert ac.skip_line({}, ["a", "b"]) is None
    assert ac.skip_line({}, ["a"], signed_out=["d"]) == "accounts skipped: d (signed out)"
@pytest.mark.usefixtures("_home")
def test_whole_call_failure_unstored_listed_account_is_usable(capsys, monkeypatch):
    now = time.time()
    store("a", 600, now, limit("weekly_all", 100, iso(3600)))
    monkeypatch.setattr(ac, "read_listing", lambda env=None: {"accounts": [{"name": "a"}, {"name": "b"}, {"name": "c", "signed_in": False}]})
    usage = ac.with_fallback({}, now=now)
    assert ac.pick_account(usage, ["a", "b"]) == "b"
    assert [x["name"] for x in usage["accounts"]] == ["a", "b"]
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 1 and err[0].endswith("; no stored reading: b")


# --- accounts_signed_out_1182
ac_accosign1182 = fleet.ac
def status(by_dir, calls=None):
    """A logged_in stub: the bool or None `by_dir` holds for a config dir; records each dir asked."""
    def f(cdir, env=None):
        if calls is not None:
            calls.append(cdir)
        return by_dir.get(cdir)
    return f
def test_signed_out_account_takes_no_stored_reading(world, usage, monkeypatch, capsys):
    remember("claude1", 10, weekly_all=5)
    monkeypatch.setattr(ac_accosign1182, "logged_in", status({DIRS["claude1"]: False}))
    usage["report"] = {"accounts": [unreadable("claude1", 1), acc("claude3", 3, weekly_all=50)]}
    got = {a["name"]: a for a in ac_accosign1182.read_usage()["accounts"]}
    assert got["claude1"]["signed_out"] is True and got["claude1"]["error"] == ERR.format("claude1")
    assert "stale_s" not in got["claude1"]
    line = "claude1: signed out (claude auth status: not logged in; usage: %s); skipped, its stored reading is not used" % ERR.format("claude1")
    assert line in capsys.readouterr().err.splitlines()
    u = {"accounts": list(got.values())}
    assert ac_accosign1182.pick_account(u, ["claude1", "claude3"]) == "claude3"
    assert ac_accosign1182.reasons(u, ["claude1", "claude3"]) == ["claude1: signed out: " + ERR.format("claude1")]
def test_spawn_skips_the_signed_out_account_and_names_it(world, usage, monkeypatch, capsys):
    remember("claude1", 67, weekly_all=5)  # the issue's 67-min-old reading would rank claude1 first
    monkeypatch.setattr(ac_accosign1182, "logged_in", status({DIRS["claude1"]: False}))
    usage["report"] = {"accounts": [unreadable("claude1", 1), acc("claude3", 3, weekly_all=50)]}
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude3"
    err = capsys.readouterr().err
    assert "accounts skipped: claude1 (signed out: %s)" % ERR.format("claude1") in err
    assert "using its reading from" not in err
def test_logged_in_status_keeps_the_917_fallback(world, usage, monkeypatch, capsys):
    remember("claude1", 10, weekly_all=5)
    calls = []
    monkeypatch.setattr(ac_accosign1182, "logged_in", status({DIRS["claude1"]: True}, calls))
    usage["report"] = {"accounts": [unreadable("claude1", 1), acc("claude3", 3, weekly_all=50)]}
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude1"
    assert calls == [DIRS["claude1"]]
    assert f"claude1: usage unreadable ({ERR.format('claude1')}); using its reading from 10 min ago" in capsys.readouterr().err.splitlines()
def test_unreadable_status_keeps_the_917_fallback(world, usage, monkeypatch):
    remember("claude1", 10, weekly_all=5)
    monkeypatch.setattr(ac_accosign1182, "logged_in", status({}))
    usage["report"] = {"accounts": [unreadable("claude1", 1), acc("claude3", 3, weekly_all=50)]}
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude1"
def test_other_errors_never_run_status(world, usage, monkeypatch):
    remember("claude1", 10, weekly_all=5)
    calls = []
    monkeypatch.setattr(ac_accosign1182, "logged_in", status({}, calls))
    for err in ("claude timed out after 30 s", {"code": 401}, 500):
        a = acc("claude1", 1)
        a["error"], a["limits"] = err, []
        usage["report"] = {"accounts": [a, acc("claude3", 3, weekly_all=50)]}
        assert ac_accosign1182.read_usage()["accounts"][0].get("stale_s") is not None
    assert calls == []
def test_error_text_case_and_space(world, usage, monkeypatch):
    monkeypatch.setattr(ac_accosign1182, "logged_in", status({DIRS["claude1"]: False}))
    a = acc("claude1", 1)
    a["error"], a["limits"] = "  Not Signed In with a Claude subscription", []
    usage["report"] = {"accounts": [a, acc("claude3", 3, weekly_all=50)]}
    assert ac_accosign1182.read_usage()["accounts"][0]["signed_out"] is True
def test_coordinators_own_account_signed_out_is_skipped(world, usage, monkeypatch, capsys):
    monkeypatch.setattr(ac_accosign1182, "logged_in", status({DIRS["claude3"]: False}))
    usage["report"] = {"accounts": [acc("claude1", 1, weekly_all=80), unreadable("claude3", 3)]}
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude1"
    assert "usable as the coordinator's own account" not in capsys.readouterr().err
def test_every_account_signed_out_blocks_and_names_each(world, usage, monkeypatch, capsys):
    monkeypatch.setattr(ac_accosign1182, "logged_in", status({DIRS["claude1"]: False, DIRS["claude3"]: False}))
    usage["report"] = {"accounts": [unreadable("claude1", 1), unreadable("claude3", 3)]}
    with pytest.raises(SystemExit) as e:
        fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    out = capsys.readouterr().out.splitlines()
    assert e.value.code == 3 and "BLOCKED: no account with headroom" in out
    assert "claude1: signed out: " + ERR.format("claude1") in out and "claude3: signed out: " + ERR.format("claude3") in out
    assert not any(c[0] == "start_agent" for c in world.fh.calls)
def test_sl_accounts_prints_signed_out(monkeypatch, capsys):
    monkeypatch.setattr(ac_accosign1182, "_run", lambda sub, env: {"accounts": [unreadable("claude1", 1)]} if sub == "usage" else {"accounts": [{"name": "claude1", "dir": DIRS["claude1"]}]})
    monkeypatch.setattr(ac_accosign1182, "logged_in", status({DIRS["claude1"]: False}))
    assert ac_accosign1182.main([]) == 0
    assert "claude1 skip signed out: " + ERR.format("claude1") in capsys.readouterr().out.splitlines()
@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    """A fake `claude` that records CLAUDE_CONFIG_DIR (or `unset`) and prints the FAKE_STATUS text."""
    seen = tmp_path / "seen.txt"
    exe = tmp_path / "claude"
    exe.write_text('#!/bin/sh\nprintf "%%s" "${CLAUDE_CONFIG_DIR-unset}" > "%s"\nprintf "%%s" "$FAKE_STATUS"\nexit 1\n' % seen)
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("SUPERLITE_AUTH_STATUS_LIVE", "1")
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path), "SUPERLITE_CLAUDE_BIN": str(exe), "CLAUDE_CONFIG_DIR": "/u/.claude-other"}
    return env, seen
def test_logged_in_reads_the_status_of_the_named_dir(fake_claude):
    env, seen = fake_claude
    env["FAKE_STATUS"] = json.dumps({"loggedIn": False, "authMethod": "none"})
    assert ac_accosign1182.logged_in("/u/.claude-account1", env) is False and seen.read_text() == "/u/.claude-account1"
    env["FAKE_STATUS"] = json.dumps({"loggedIn": True})
    assert ac_accosign1182.logged_in("/u/.claude-account1", env) is True
def test_logged_in_leaves_the_variable_unset_for_the_default_dir(fake_claude):
    env, seen = fake_claude
    env["FAKE_STATUS"] = json.dumps({"loggedIn": True})
    assert ac_accosign1182.logged_in(os.path.join(env["HOME"], ".claude"), env) is True and seen.read_text() == "unset"
def test_status_noise_or_string_bool_is_unknown(fake_claude):
    env, _ = fake_claude
    for text in ('warning\n{"loggedIn": false}', '{"loggedIn": "false"}', "[]", ""):
        env["FAKE_STATUS"] = text
        assert ac_accosign1182.logged_in("/u/.claude-account1", env) is None
def test_missing_binary_or_gate_off_is_unknown(fake_claude, monkeypatch):
    env, seen = fake_claude
    env["FAKE_STATUS"] = json.dumps({"loggedIn": False})
    assert ac_accosign1182.logged_in("/u/.claude-account1", {**env, "SUPERLITE_CLAUDE_BIN": env["HOME"] + "/missing"}) is None
    monkeypatch.setenv("SUPERLITE_AUTH_STATUS_LIVE", "0")
    assert ac_accosign1182.logged_in("/u/.claude-account1", env) is None and not seen.exists()


@pytest.mark.parametrize("filename", ["settings.json", "settings.local.json"])
@pytest.mark.parametrize("contents,capped", [
    ('{"env":{"ANTHROPIC_API_KEY":"fake"}}', True),
    ('{"env":{"ANTHROPIC_AUTH_TOKEN":"fake"}}', True),
    ('{"env":{"ANTHROPIC_BASE_URL":"https://example.invalid"}}', True),
    ('{"apiKeyHelper":"false"}', True),
    ('{"env":[]}', True),
    ('[]', True),
    ('{', True),
    (None, True),  # a directory in place of a readable file
    ('{"env":{"LANG":"C"}}', False),
])
def test_subscription_checks_launch_settings(tmp_path, monkeypatch, filename, contents, capped):
    profile = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty", "subscriptionType": "max"}
    monkeypatch.setattr(claude_auth, "status", lambda *args: (True, profile))
    settings = tmp_path / ".claude" / filename
    settings.parent.mkdir()
    if contents is None:
        settings.mkdir()
    else:
        settings.write_text(contents, encoding="utf-8")
    assert claude_auth.budget_args("claude", {}, tmp_path, "5") == (["--max-budget-usd", "5"] if capped else [])
    monkeypatch.chdir(tmp_path)
    assert claude_auth.subscription("claude", {}) is not capped


# --- accounts_signed_out_782
MARKS = ("Select login method:", "Paste code here if prompted", "Browser didn't open? Use the url below to sign in", "Opening browser to sign in")
USAGE_accosign782 = {"accounts": [{"name": "a1", "error": "not signed in", "limits": []}, {"name": "a2", "error": None, "limits": []}]}
def fake_bin(tmp_path, out, code):
    p = tmp_path / "claude-profile"
    p.write_text(f"#!/bin/sh\ncat <<'EOF'\n{out}\nEOF\nexit {code}\n")
    p.chmod(p.stat().st_mode | stat.S_IXUSR)
    return {"SUPERLITE_CLAUDE_PROFILE_BIN": str(p)}
def test_run_keeps_json_of_exit_1(tmp_path):
    env = fake_bin(tmp_path, json.dumps(USAGE_accosign782), 1)
    u = ac.read_usage(env)
    assert u == USAGE_accosign782 and ac.pick_account(u, ["a1", "a2"]) == "a2"
def test_run_exit_1_bad_json_is_empty(tmp_path):
    assert ac.read_usage(fake_bin(tmp_path, "oops", 1)) == {}
def test_run_exit_1_json_list_is_empty(tmp_path):
    assert ac.read_usage(fake_bin(tmp_path, "[1]", 1)) == {}
def test_sign_in_marks():
    for m in MARKS:
        for pre in ("", "  ", "│ ", "❯ ", "● ", "> "):
            assert ac.sign_in_screen(f"top\n{pre}{m}\nbottom") is True
    assert ac.sign_in_screen(" Select login method:\n\n ❯ 1. Claude account with subscription") is True
    assert ac.sign_in_screen("│ Paste code here if prompted >  │") is True
def test_sign_in_quoted_is_false():
    assert ac.sign_in_screen("+    MARKS = ('Select login method:',)") is False
    assert ac.sign_in_screen("+Select login method:") is False
    assert ac.sign_in_screen("I saw Select login method: there") is False
    assert ac.sign_in_screen('"Select login method:"') is False
def test_sign_in_empty_false():
    assert ac.sign_in_screen("") is False
    assert ac.sign_in_screen("READY") is False


# --- brief_checks_private_1107
@pytest.fixture
def priv(tmp_path, monkeypatch):
    home = tmp_path / "home"; psd = home / "sessions" / "s1.d" / ".superlite"; psd.mkdir(parents=True)
    proj = tmp_path / "proj"; (proj / ".git").mkdir(parents=True); (proj / "src").mkdir(); (proj / "src" / "a.py").write_text("x")
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    for v in ("CLAUDE_PROJECT_DIR", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.chdir(proj / "src")
    return types.SimpleNamespace(home=home, psd=psd, proj=proj, tmp=tmp_path)
def test_brief_refusal_passes_a_project_brief_for_a_private_folder(priv):
    b = priv.proj / "notes" / "b.md"; b.parent.mkdir(); b.write_text(f"Read {priv.proj}/src/a.py.\n")
    assert io.brief_refusal(priv.psd, b, "research") is None
def test_brief_refusal_still_refuses_outside_paths_for_a_private_folder(priv):
    other = priv.tmp / "other"; other.mkdir(); (other / "x.md").write_text("x")
    b = priv.psd / "briefs" / "b.md"; b.parent.mkdir(); b.write_text(f"Read {other}/x.md.\n")
    why = io.brief_refusal(priv.psd, b, "research")
    assert why.startswith("error: brief") and "other/x.md" in why
def test_review_brief_root_is_the_launch_project(fleet_io_world_alt, monkeypatch):  # inputs as test_fleet_io_review_422
    sentinel = fleet_io_world_alt.proj / "sentinel"
    monkeypatch.setattr(state, "project", lambda sd: sentinel)
    assert f"Root: {sentinel}" in io.review_brief(fleet_io_world_alt.sd, fleet_io_world_alt.plan, ["T3"], "/sl/sl", "/sl")
def test_findings_route_takes_state_project():
    for name in ("../../../src/superlite/workflow/findings.py", "../../../src/superlite/fleet/io.py"):  # moved there (W3.9)
        text = (SCRIPTS / name).read_text(encoding="utf-8")
        assert "state.git_root(sd) or sd.parent" not in text and "state.project(sd)" in text
def _brief(fleet_io_world_alt, text, name="R1.md"):
    b = fleet_io_world_alt.sd / "briefs" / name; b.parent.mkdir(exist_ok=True); b.write_text(text)
    return b
def test_send_refuses_brief_naming_own_report(fleet_io_world_alt, capsys):
    b = _brief(fleet_io_world_alt, f"Write {fleet_io_world_alt.sd}/fleet/reports/R1.md.\n")
    assert io.main(["send", "W1", "--brief", str(b), "--plan", str(fleet_io_world_alt.sd)]) == 2
    err = capsys.readouterr().err
    assert "(#1094)" in err and "fleet wait saves the worker's reply" in err
    assert [c for c in fleet_io_world_alt.fh.calls if c[0] == "prompt"] == []
def test_send_allows_full_report_name(fleet_io_world_alt):
    b = _brief(fleet_io_world_alt, f"Write {fleet_io_world_alt.sd}/fleet/reports/R1-full.md.\n")
    assert io.main(["send", "W1", "--brief", str(b), "--plan", str(fleet_io_world_alt.sd)]) == 0
    assert [c for c in fleet_io_world_alt.fh.calls if c[0] == "prompt"]


# --- compact_due
ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_compdue = ROOT / "skills" / "subagent-driven-development" / "scripts"
HOOK = hook_argv("compact-nudge")
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")
MODE_FILE = "orchestrator" + ".json"
_DROPPED = ("SUPERLITE_STATE_DIR", "CLAUDE_PLUGIN_ROOT",
            "SUPERLITE_NO_AUTOCOMPACT", "SUPERLITE_FLEET_WORKER",
            "SUPERLITE_FLEET_ROLE", "SUPERLITE_PYTHON")
def _entry(tokens, sidechain=False):
    usage = {"input_tokens": 2, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": tokens - 1002,
             "output_tokens": 70000}
    return json.dumps({"type": "assistant", "isSidechain": sidechain, "message": {"role": "assistant", "usage": usage}})
def _transcript(tmp_path, *lines):
    p = tmp_path / "transcript.jsonl"
    p.write_text("".join(ln + "\n" for ln in lines), encoding="utf-8")
    return p
def _sl(tmp_path, run=True):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    if run:
        (sl / MODE_FILE).write_text("{}", encoding="utf-8")
    return sl
def _run(tmp_path, transcript=None, sid="s1", **extra):
    env = {k: v for k, v in os.environ.items() if k not in _DROPPED}
    env.update({"CLAUDE_PROJECT_DIR": str(tmp_path), "SUPERLITE_HOME": str(tmp_path / "home")})
    env.update(extra)
    inp = {"hook_event_name": "UserPromptSubmit", "prompt": "go on"}
    if sid:
        inp["session_id"] = sid
    if transcript is not None:
        inp["transcript_path"] = str(transcript)
    return subprocess.run([BASH, *HOOK], input=json.dumps(inp), capture_output=True, text=True, encoding="utf-8",
                          env=env, cwd=str(tmp_path))
# --- context_tokens: the size of the last main-conversation request -------------------------------------------------
def test_context_tokens_sums_the_input_side_of_the_last_request(tmp_path):
    t = _transcript(tmp_path, _entry(120000), json.dumps({"type": "user", "message": {"content": "x"}}), _entry(612345))
    assert compact_due.context_tokens(str(t)) == 612345      # output tokens are not context
def test_context_tokens_skips_subagent_requests(tmp_path):
    t = _transcript(tmp_path, _entry(300000), _entry(900000, sidechain=True))
    assert compact_due.context_tokens(str(t)) == 300000
def test_context_tokens_reads_only_the_tail(tmp_path):
    big = json.dumps({"type": "user", "message": {"content": "y" * 400000}})
    t = _transcript(tmp_path, _entry(900000), big, _entry(250000))
    assert compact_due.context_tokens(str(t)) == 250000
    assert compact_due.context_tokens(str(_transcript(tmp_path, _entry(900000), big))) is None   # outside the tail
def test_context_tokens_tolerates_bad_input(tmp_path):
    assert compact_due.context_tokens(str(tmp_path / "missing.jsonl")) is None
    assert compact_due.context_tokens("") is None
    t = _transcript(tmp_path, "{not json", json.dumps({"type": "assistant", "message": {"usage": "x"}}), "[1, 2]")
    assert compact_due.context_tokens(str(t)) is None
# --- is_due: over the threshold, once per session -------------------------------------------------------------------
def test_due_only_above_the_threshold(tmp_path):
    sl = _sl(tmp_path)
    assert compact_due.is_due(str(sl), 500000, "s1") is False
    assert compact_due.is_due(str(sl), 500001, "s1") is True
    assert compact_due.is_due(str(sl), None, "s1") is False
def test_not_due_again_once_marked(tmp_path):
    sl = _sl(tmp_path)
    compact_due.mark(str(sl), "s1")
    assert compact_due.is_due(str(sl), 900000, "s1") is False
    assert compact_due.is_due(str(sl), 900000, "s2") is True   # another session has its own hint
def test_unsafe_sid_writes_no_odd_marker(tmp_path):
    sl = _sl(tmp_path)
    compact_due.mark(str(sl), "../../x/y")
    assert [p.name for p in tmp_path.iterdir()] == [".superlite"]
    assert all(p.name.startswith(("compact-hint", MODE_FILE)) for p in sl.iterdir())
def test_nudge_line_names_the_size_and_the_fix():
    line = compact_due.nudge_line(612345)
    assert "612k" in line and "/autocompact 400k" in line and "/superlite:setup" in line
# --- the hook --------------------------------------------------------------------------------------------------------
def test_hook_hints_once_per_session(tmp_path):
    _sl(tmp_path)
    t = _transcript(tmp_path, _entry(650000))
    first = _run(tmp_path, t)
    assert first.returncode == 0 and "/autocompact 400k" in first.stdout
    second = _run(tmp_path, t)
    assert second.returncode == 0 and second.stdout == ""
    assert "/autocompact 400k" in _run(tmp_path, t, sid="s2").stdout
def test_hook_claude_output_shape(tmp_path):
    _sl(tmp_path)
    r = _run(tmp_path, _transcript(tmp_path, _entry(650000)), CLAUDE_PLUGIN_ROOT=str(ROOT))
    out = json.loads(r.stdout)
    assert out["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert "650k" in out["hookSpecificOutput"]["additionalContext"]
def test_hook_silent_below_the_threshold(tmp_path):
    _sl(tmp_path)
    r = _run(tmp_path, _transcript(tmp_path, _entry(400000)))
    assert r.returncode == 0 and r.stdout == ""
    assert not list((tmp_path / ".superlite").glob("compact-hint*"))   # still armed for later
def test_hook_silent_without_a_run(tmp_path):
    t = _transcript(tmp_path, _entry(650000))
    assert _run(tmp_path, t).stdout == ""                 # no state folder
    _sl(tmp_path, run=False)
    assert _run(tmp_path, t).stdout == ""                 # a folder without a run
def test_hook_silent_with_opt_out(tmp_path):
    _sl(tmp_path)
    r = _run(tmp_path, _transcript(tmp_path, _entry(650000)), SUPERLITE_NO_AUTOCOMPACT="1")
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
def test_hook_silent_for_workers_and_leads(tmp_path):
    _sl(tmp_path)
    t = _transcript(tmp_path, _entry(650000))
    for role in ("implementer", "lead"):                   # nobody reads a hint for the user there
        r = _run(tmp_path, t, SUPERLITE_FLEET_WORKER="W1", SUPERLITE_FLEET_ROLE=role)
        assert r.returncode == 0 and r.stdout == ""
def test_hook_silent_without_a_readable_transcript(tmp_path):
    _sl(tmp_path)
    assert _run(tmp_path, None).stdout == ""
    assert _run(tmp_path, tmp_path / "missing.jsonl").stdout == ""
    assert _run(tmp_path, _transcript(tmp_path, "{garbage")).stdout == ""
def test_hook_fails_open_without_python(tmp_path):
    _sl(tmp_path)
    r = _run(tmp_path, _transcript(tmp_path, _entry(650000)), SUPERLITE_PYTHON=str(tmp_path / "no-such-python"))
    assert r.returncode == 0 and r.stdout == ""
# --- session-start: stale stamps and hint markers (#466) -------------------------------------------------------------
START = ROOT / "hooks" / "session-start"
_START_DROPPED = ("CLAUDE_ENV_FILE", "CLAUDE_PID")
KEPT = {MODE_FILE, "compact-hint.live", "compact-hint.s1", "compact-hint", "compact-hint.odd.name", "notes.md"}
def _start(tmp_path, source="startup", sid="s1", **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k not in _START_DROPPED}
    env.update({"CLAUDE_PLUGIN_ROOT": str(ROOT), "CLAUDE_PROJECT_DIR": str(tmp_path),
                "SUPERLITE_HOME": str(tmp_path / "home")})
    env.update(extra)
    inp = {"hook_event_name": "SessionStart", "source": source, "cwd": str(tmp_path)}
    if sid:
        inp["session_id"] = sid
    r = subprocess.run([BASH, str(START)], input=json.dumps(inp), capture_output=True, text=True,
                       encoding="utf-8", env=env, cwd=str(tmp_path))
    assert r.returncode == 0, r.stderr
    if source == "resume":
        assert r.stdout == ""   # a resumed session only runs the T3 probe
    else:
        json.loads(r.stdout)
    return r
def _stale_folder(tmp_path):
    sl = _sl(tmp_path)
    for name in ("last-compact", "last-compact.old-1", "last-compact.old-2", "compact-hint.dead",
                 "compact-hint.live", "compact-hint.s1", "compact-hint", "compact-hint.odd.name", "notes.md"):
        (sl / name).write_text("", encoding="utf-8")
    sessions = tmp_path / "home" / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "live").write_text(str(tmp_path / "elsewhere" / ".superlite") + "\n", encoding="utf-8")
    (sessions / "dead.d").mkdir()                     # a private folder is no binding
    return sl
def _names(sl):
    return {p.name for p in sl.iterdir()}
def test_startup_drops_old_stamps_and_unbound_hint_markers(tmp_path):
    sl = _stale_folder(tmp_path)
    r = _start(tmp_path)
    assert _names(sl) == KEPT
    assert "You have superlite" in r.stdout
def test_clear_drops_them_too(tmp_path):
    sl = _stale_folder(tmp_path)
    _start(tmp_path, source="clear", sid="s9")
    assert _names(sl) == KEPT - {"compact-hint.s1"}    # /clear ended s1: s9 is the session now
def test_compact_and_resume_keep_everything(tmp_path):
    sl = _stale_folder(tmp_path)
    before = _names(sl)
    for source in ("compact", "resume"):
        _start(tmp_path, source=source)
        assert _names(sl) == before
def test_fleet_pane_prunes_nothing(tmp_path):
    sl = _stale_folder(tmp_path)
    before = _names(sl)
    for role in ("implementer", "lead"):
        _start(tmp_path, SUPERLITE_FLEET_WORKER="W3", SUPERLITE_FLEET_ROLE=role)
        assert _names(sl) == before
def test_another_live_sessions_folder_is_left_alone(tmp_path):
    sl = _stale_folder(tmp_path)
    (sl / "session").write_text("owner\n", encoding="utf-8")
    (tmp_path / "home" / "sessions" / "owner").write_text(str(sl) + "\n", encoding="utf-8")
    before = _names(sl)
    _start(tmp_path)
    assert _names(sl) == before
def test_without_a_session_id_nothing_is_removed(tmp_path):
    sl = _stale_folder(tmp_path)
    before = _names(sl)
    _start(tmp_path, sid=None)
    assert _names(sl) == before
def test_folders_with_marker_names_survive(tmp_path):
    sl = _sl(tmp_path)
    (sl / "last-compact.dir").mkdir()
    (sl / "compact-hint.gone").mkdir()
    (sl / "last-compact").write_text("", encoding="utf-8")
    _start(tmp_path)
    assert _names(sl) == {MODE_FILE, "last-compact.dir", "compact-hint.gone"}
def test_nothing_left_to_remove_keeps_the_hook_green(tmp_path):
    sl = _stale_folder(tmp_path)
    _start(tmp_path)
    assert _names(sl) == KEPT
    (sl / "compact-hint.s1").unlink()
    _start(tmp_path)                # nothing left to remove: the empty list must not fail
    assert _names(sl) == KEPT - {"compact-hint.s1"}


# --- fixture_isolation
HERE = Path(__file__).resolve().parent
ROOT_fixtisol = HERE.parents[1]
SCRIPTS_fixtisol = ROOT_fixtisol / "skills" / "subagent-driven-development" / "scripts"
def test_fixture_copy_is_outside_git():
    r = subprocess.run(["git", "-C", str(FIXTURES), "rev-parse"], capture_output=True)
    assert r.returncode != 0
    assert ROOT_fixtisol.resolve() not in FIXTURES.resolve().parents
def test_fixture_plan_resolves_to_copy():
    plan = FIXTURES / "run_plan" / "plan.md"
    assert state.plan_dir(plan) == FIXTURES / "run_plan" / ".superlite"
def test_no_module_reads_live_fixtures():
    pat = re.compile(r'/\s*"fixtures"')
    for f in HERE.glob("test_*.py"):
        if f.name == Path(__file__).name:
            continue
        for n, line in enumerate(f.read_text().splitlines(), 1):
            assert not pat.search(line), f"{f.name}:{n} builds a live fixtures path"
def test_fake_sl_is_run_through_bash_only():
    src = (ROOT_fixtisol / "src" / "superlite" / "plan" / "next_tasks.py").read_text()  # moved there (W2-A)
    assert 'os.environ.get("SUPERLITE_BASH") or "bash", launcher' in src
def test_next_tasks_ignores_live_stable_json():
    from helpers.run_scripts import ready
    assert ready() == ["T2", "T5", "T4", "T1"]


# --- fixture_servers_no_dns_841
SCRIPT = r'''
import http.client, socket, sys, threading
def no_dns(*a, **k):
    raise AssertionError("socket.getfqdn called")
socket.getfqdn = no_dns
if sys.argv[1] == "probe":
    import fixture_site
    srv = fixture_site.create_server()
    path = "/echo"
else:
    from minisheet.server import create_server
    from minisheet.workbook import Workbook
    srv = create_server(Workbook())
    path = "/nope"
host, port = srv.server_address[:2]
assert (srv.server_name, srv.server_port) == (host, port), (srv.server_name, srv.server_port)
t = threading.Thread(target=srv.handle_request, daemon=True)
t.start()
conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
conn.request("GET", path)
print(conn.getresponse().status)
t.join(10)
srv.server_close()
'''
def _run_fixtserv841(kind, src):
    return subprocess.run([sys.executable, "-c", SCRIPT, kind], cwd=src, capture_output=True, text=True, timeout=60)
def test_probe_fixture_binds_without_dns_841():
    r = _run_fixtserv841("probe", FIXTURES / "probe_server" / "src")
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["200"]
def test_minisheet_fixture_binds_without_dns_841():
    r = _run_fixtserv841("sheet", FIXTURES / "review_basic" / "src")
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["404"]


# --- fixtures_git_identity_631
SESSION_GLOBAL = os.environ.get("GIT_CONFIG_GLOBAL")  # the value every test here must leave behind
def git(repo, *args):  # inherits os.environ as monkeypatch set it
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
def includes(cfg):  # as git itself parses them
    r = subprocess.run(["git", "config", "--file", str(cfg), "--get-all", "include.path"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()
def no_identity_host(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "unset")  # set first: delenv of an unset var records nothing to undo, and
    monkeypatch.delenv("GIT_CONFIG_GLOBAL")  # _git_identity writes os.environ directly
    base = tmp_path / "base"
    base.mkdir()
    return home, base
def test_includes_xdg_then_home_gitconfig(tmp_path, monkeypatch):
    home, base = no_identity_host(tmp_path, monkeypatch)
    _fixtures._git_identity(base)
    assert os.environ["GIT_CONFIG_GLOBAL"] == str(base / "gitconfig")
    assert includes(base / "gitconfig") == [str(tmp_path / "xdg" / "git" / "config"), str(home / ".gitconfig")]
def test_a_set_global_config_is_included_alone(tmp_path, monkeypatch):
    _, base = no_identity_host(tmp_path, monkeypatch)
    own = tmp_path / "own.gitconfig"
    own.write_text("[init]\n\tdefaultBranch = trunk\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(own))
    _fixtures._git_identity(base)
    assert includes(base / "gitconfig") == [str(own)]
    repo = tmp_path / "repo"
    repo.mkdir()
    assert git(repo, "init", "-q").returncode == 0
    assert git(repo, "branch", "--show-current").stdout.strip() == "trunk"  # the host's own config still reads
def test_commit_works_and_a_repo_identity_wins(tmp_path, monkeypatch):
    _, base = no_identity_host(tmp_path, monkeypatch)
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    _fixtures._git_identity(base)
    assert git(repo, "commit", "-q", "--allow-empty", "-m", "a").returncode == 0
    assert git(repo, "log", "-1", "--format=%an <%ae>").stdout.strip() == "superlite tests <tests@superlite.invalid>"
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "commit", "-q", "--allow-empty", "-m", "b")
    assert git(repo, "log", "-1", "--format=%an <%ae>").stdout.strip() == "Test <test@example.com>"
def test_a_host_with_an_identity_is_untouched(tmp_path, monkeypatch):
    _, base = no_identity_host(tmp_path, monkeypatch)
    own = tmp_path / "own.gitconfig"
    own.write_text("[user]\n\tname = Host\n\temail = host@example.com\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(own))
    _fixtures._git_identity(base)
    assert os.environ["GIT_CONFIG_GLOBAL"] == str(own)
    assert not (base / "gitconfig").exists()
def test_odd_paths_round_trip(tmp_path, monkeypatch):
    _, base = no_identity_host(tmp_path, monkeypatch)
    own = tmp_path / ("a b #c;d" + ('' if os.name == "nt" else ' "e\\f')) / "own.gitconfig"  # a Windows name holds no quote or backslash
    own.parent.mkdir()
    own.write_text("[init]\n\tdefaultBranch = trunk\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(own))
    _fixtures._git_identity(base)
    assert includes(base / "gitconfig") == [str(own)]
def test_quote_escapes_backslash_and_quote():
    assert _fixtures._git_quote('C:\\Users\\a "b"') == '"C:\\\\Users\\\\a \\"b\\""'
def test_session_global_config_left_as_it_was():  # runs last in this file: no test above leaked its tmp config
    assert os.environ.get("GIT_CONFIG_GLOBAL") == SESSION_GLOBAL


# --- forecast_e2e_605
def live_project(tmp_path, monkeypatch, run_min):
    monkeypatch.setenv("SUPERLITE_FORECAST_LIVE", "1")
    root = tmp_path / "proj"
    (root / ".superlite").mkdir(parents=True)
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps({"test": "true", "run_min": run_min}), encoding="utf-8")
    plan = make_plan(root, [{"id": "T1", "features": "components=1 · loc=100 · tests=fast · model=sonnet"}])
    return root, plan
def schedule(plan, cwd):
    cp = pt("schedule", "--plan", plan, "--json", cwd=cwd)
    assert cp.returncode == 0, cp.both
    return json.loads(cp.out)
def test_schedule_adds_the_test_runs_and_the_full_run(tmp_path, monkeypatch):
    root, plan = live_project(tmp_path, monkeypatch, {"fast": 6, "full": 12})
    got = schedule(plan, root)
    monkeypatch.setenv("SUPERLITE_FORECAST_LIVE", "0")
    base = schedule(plan, root)
    assert got["tasks"]["T1"]["min"] == pytest.approx(base["tasks"]["T1"]["min"] + 16.5, abs=0.01)
    assert got["tail_min"] == pytest.approx(base["tail_min"] + 11.0)
def test_lint_keeps_the_size_band_above_the_test_runs(tmp_path, monkeypatch):
    root, plan = live_project(tmp_path, monkeypatch, {"fast": 6, "full": 12})
    cp = pt("lint", "--plan", plan, cwd=root)
    assert "SIZE:" not in cp.both, cp.both
def test_another_live_run_makes_the_full_run_wait(tmp_path, monkeypatch):
    root, plan = live_project(tmp_path, monkeypatch, {"fast": 6, "full": 12})
    other = tmp_path / "other" / ".superlite"
    other.mkdir(parents=True)
    (other / "stable.json").write_text("{}", encoding="utf-8")
    binding = state.home() / "sessions" / "other-session"
    binding.parent.mkdir(parents=True, exist_ok=True)
    binding.write_text(f"{other}\n{os.getpid()}\n{other.parent}\n", encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_FORECAST_LIVE", "0")
    base = schedule(plan, root)["tail_min"]
    monkeypatch.setenv("SUPERLITE_FORECAST_LIVE", "1")
    assert schedule(plan, root)["tail_min"] == pytest.approx(base + 12.0 * 1.5 - 1.0)
def test_predict_json_names_the_live_inputs(tmp_path, monkeypatch):
    root, plan = live_project(tmp_path, monkeypatch, 6)
    cp = run(PREDICT, "--plan", plan, cwd=root)
    assert cp.returncode == 0, cp.both
    out = json.loads(cp.out)
    assert out["live"]["tests"]["fast_source"] == "test-cmd.json"
    assert out["tasks"]["T1"]["test_min"] == pytest.approx(16.5)


# --- harness_leftovers_1046
REFS = ROOT / "skills" / "using-superlite" / "references"
REMOVED = ("GEMINI.md", "gemini-extension.json", ".muse-plugin",
           *(f"skills/using-superlite/references/{h}-tools.md" for h in ("antigravity", "codex", "gemini", "hermes", "muse")))
GONE_WORDS = ("Antigravity", "Factory Droid", "Gemini", "Copilot", "Grok", "Qwen", "Muse", "Codex", "Hermes",
              "iha2/superlite")
def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")
def test_removed_harness_files_are_gone():
    assert [rel for rel in REMOVED if (ROOT / rel).exists()] == []
def test_only_claude_code_pi_and_t3_tool_mappings_remain():
    assert sorted(p.name for p in REFS.glob("*-tools.md")) == ["claude-code-tools.md", "pi-tools.md", "t3-tools.md"]
def test_version_bump_lists_three_files():
    data = json.loads(_read(".version-bump.json"))
    assert [f["path"] for f in data["files"]] == ["package.json", ".claude-plugin/plugin.json",
                                                   ".claude-plugin/marketplace.json"]
    assert "scripts/bump-version.sh" in data["audit"]["exclude"]
def test_readme_installs_only_claude_code_and_pi():
    readme = _read("README.md")
    install = readme.split("\n## Installation\n", 1)[1].split("\n## ", 1)[0]
    assert re.findall(r"^### (.+)$", install, re.M) == ["Claude Code", "Pi", "Keeping versions in sync"]
    assert [w for w in GONE_WORDS if w in readme] == []
    assert "The Pi install is in [Installation](#installation) below." in readme
    assert "superlite runs on Claude Code and Pi. If you use both," in readme
    assert "(Pi, plus Claude Code notes)" in readme
def test_agents_md_harness_table():
    text = _read("AGENTS.md")
    table = text.split("## Harness files", 1)[1].split("\n## ", 1)[0]
    rows = [ln.split("|")[1].strip() for ln in table.splitlines() if ln.startswith("| ") and "---" not in ln]
    assert rows == ["Harness", "Claude Code", "Pi", "T3 Code"]
    assert [w for w in GONE_WORDS if w in text] == []
def test_docs_name_no_removed_manifest():
    assert "gemini-extension.json" not in _read("docs/testing.md")
    assert "Hermes" not in _read("scripts/bump-version.sh")
def test_t3_page_names_tools():
    page = _read("skills/using-superlite/references/t3-tools.md")
    assert page.startswith("# T3 Code Tool Notes\n")
    for word in ("run_in_background: false", "SendMessage", "t3_background_wait", "send_to_user", "[T3 Code:",
                 "<task-notification>", "link_pull_request", "t3-stop:", "t3-settle:", "t3_thread_organize"):
        assert word in page, word
def test_t3_routing_and_review_rules():
    page = _read("skills/using-superlite/references/t3-tools.md")
    for rule in ("live T3", "small work local", "active run", "Never use `delegate_task` for superlite roles",
                 "typed reply", "independent final review", "Only the parent calls `watch_pull_request`", "Children return PR"):
        assert rule in page, rule
    opt_in = next(sentence for sentence in page.split(".") if "explicitly requests" in sentence)
    for launch in ("council", "fleet", "workflow", "top-level thread"):
        assert launch in opt_in, launch
    for text in (page, _read("skills/using-superlite/SKILL.md"), _read("skills/subagent-driven-development/SKILL.md")):
        assert "2+ Greps" not in text
def test_t3_opinion_workflows_require_an_explicit_request():
    for path, section in (("writing-plans/split.md", "## AI plan pass"), ("subagent-driven-development/SKILL.md", "## Final review"),
                          ("subagent-driven-development/fixing.md", "## Opinion pass")):
        before, command, _ = _read("skills/" + path).split(section, 1)[1].partition("opinion run --stage")
        assert command and "explicitly requests" in before and "T3" in before, path
    assert "Start a fresh final reviewer." in _read("skills/subagent-driven-development/SKILL.md")
def test_t3_page_short():
    assert len(_read("skills/using-superlite/references/t3-tools.md")) < 3000


# --- harness_python
VARS = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_HARNESS", "CLAUDE_CODE_ENTRYPOINT",
        "T3CODE_THREAD_ID", "T3CODE_CLI_PATH", "CLAUDECODE")
CHILD = ("superlite: this T3 thread is a delegated child; superlite runs start only in a top-level T3 thread. "
         "Do the brief yourself.")
UNKNOWN = ("superlite: this T3 thread's identity is unknown (the T3 check failed or has not run yet); "
           "send any message to retry it, or run /clear.")
@pytest.fixture
def env_harnpyth(monkeypatch, tmp_path):
    for v in VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    def put(cache=None, tid="mcp:abc", **kw):
        monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "t3-code")
        if tid is not None:
            monkeypatch.setenv("T3CODE_THREAD_ID", tid)
        for k, v in kw.items():
            monkeypatch.setenv(k, v)
        if cache is not None:
            d = tmp_path / "harness"
            d.mkdir(exist_ok=True)
            (d / state.harness_key(tid or "")).write_bytes(cache.encode())
    return put
def feedback():
    spec = importlib.util.spec_from_file_location("feedback_t2", SCRIPTS.parents[2] / "src" / "superlite" / "feedback" / "cli.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m
def test_key_examples():
    assert state.harness_key("mcp:170468a3-f63c") == "mcp_170468a3-f63c"
    assert (state.harness_key("thread:delegated-task:command%3Ax")
            == "thread_delegated-task_command_3Ax")
def test_key_cut_200():
    assert state.harness_key("a" * 250) == "a" * 200
    assert state.harness_key("") == ""
def test_profile_table(monkeypatch, tmp_path, env_harnpyth):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "w")
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "lead")
    assert state.harness_profile() == "fleet-lead"
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "x")
    assert state.harness_profile() == "fleet-worker"
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE")
    assert state.harness_profile() == "fleet-worker"
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    for word in ("t3", "t3-child", "t3-unknown"):
        monkeypatch.setenv("SUPERLITE_HARNESS", word)
        assert state.harness_profile() == word
    monkeypatch.setenv("SUPERLITE_HARNESS", "codex")
    assert state.harness_profile() == "claude-code"
    monkeypatch.delenv("SUPERLITE_HARNESS")
    assert state.harness_profile() == "claude-code"  # no entrypoint
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "cli")
    assert state.harness_profile() == "claude-code"
    env_harnpyth(tid="")  # empty thread id
    assert state.harness_profile() == "t3-unknown"
    env_harnpyth(cache="t3\n", tid="mcp:abc")
    assert state.harness_profile() == "t3"
    env_harnpyth(cache="t3-child\n", tid="mcp:abc")
    assert state.harness_profile() == "t3-child"
def test_cache_missing_unknown(env_harnpyth):
    env_harnpyth()
    assert state.harness_profile() == "t3-unknown"
def test_cache_crlf(env_harnpyth):
    env_harnpyth(cache="t3-child\r\n")
    assert state.harness_profile() == "t3-child"
def test_cache_other_text_unknown(env_harnpyth):
    env_harnpyth(cache="yes\n")
    assert state.harness_profile() == "t3-unknown"
    env_harnpyth(cache="t3-unknown\n")
    assert state.harness_profile() == "t3-unknown"
def test_python_never_writes_cache(env_harnpyth, tmp_path):
    env_harnpyth()
    state.harness_profile()
    assert not (tmp_path / "harness").exists()
def test_refusal_texts(env_harnpyth, monkeypatch):
    env_harnpyth(cache="t3-child\n")
    assert state.run_entry_refusal() == CHILD
    env_harnpyth(cache="x\n")
    assert state.run_entry_refusal() == UNKNOWN
    env_harnpyth(cache="t3\n")
    assert state.run_entry_refusal() is None
    monkeypatch.delenv("CLAUDE_CODE_ENTRYPOINT")
    assert state.run_entry_refusal() is None
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "w")
    assert state.run_entry_refusal() is None
def test_feedback_harness_t3(env_harnpyth):
    env_harnpyth(cache="t3\n")
    assert feedback().harness() == "t3"
def test_feedback_override_wins(env_harnpyth, monkeypatch):
    env_harnpyth(cache="t3\n", SUPERLITE_HARNESS="codex")
    assert feedback().harness() == "codex"
def test_feedback_claude_code(monkeypatch, env_harnpyth):
    monkeypatch.setenv("CLAUDECODE", "1")
    assert feedback().harness() == "claude-code"
def test_host_vars_scrub():
    # Load under a unique name: another test may already have a different `harness` in sys.modules.
    sys.modules.setdefault("harness", type(sys)("harness"))  # a colliding module, as in the full suite
    path = Path(__file__).resolve().parents[2] / "tests" / "e2e" / "harness.py"
    spec = importlib.util.spec_from_file_location("_e2e_harness_scrub", path)
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    for v in ("T3CODE_THREAD_ID", "T3CODE_CLI_PATH"):
        assert v in _fixtures.HOST_VARS
        assert v in harness.SCRUB
PARITY_CASES = [
    {},
    {"SUPERLITE_FLEET_WORKER": "1"},
    {"SUPERLITE_FLEET_WORKER": "1", "SUPERLITE_FLEET_ROLE": "lead"},
    {"SUPERLITE_HARNESS": "t3-child"},
    {"SUPERLITE_HARNESS": "bogus"},
    {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": ""},
    {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": "mcp:abc", "cache": "t3\n"},
    {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": "mcp:abc", "cache": "t3-child\r\n"},
    {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": "mcp:abc", "cache": "junk\n"},
    {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": "mcp:abc"},
    {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": "thräd-日本-\U0001f600", "cache": "t3-child\n"},
    {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": "é" * 150, "cache": "t3\n"},
]
@pytest.mark.parametrize("case", PARITY_CASES)
def test_shell_python_parity(case, monkeypatch, tmp_path):
    """The shell superlite_harness and state.harness_profile agree on one env table, non-ASCII thread ids included."""
    import os
    import subprocess
    for v in VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    case = dict(case)
    cache = case.pop("cache", None)
    for k, v in case.items():
        monkeypatch.setenv(k, v)
    if cache is not None:
        (tmp_path / "harness").mkdir()
        (tmp_path / "harness" / state.harness_key(case["T3CODE_THREAD_ID"])).write_bytes(cache.encode())
    hook = SCRIPTS.parents[2] / "hooks" / "superlite-state.sh"
    out = subprocess.run(["bash", "-c", f'. "{hook}"; superlite_harness; printf %s "$SL_HARNESS"'],
                         env=dict(os.environ), capture_output=True, check=True, timeout=20).stdout.decode()
    assert out == state.harness_profile()
def test_key_non_ascii_per_byte():
    assert state.harness_key("éa") == "__a"
    assert state.harness_key("é" * 150) == "_" * 200


# --- harness_shell
STATE = ROOT / "hooks" / "superlite-state.sh"
TEL = ROOT / "hooks" / "telemetry.sh"
BASH_harnshel = shutil.which("bash")
GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
SCRUB = ("SUPERLITE_HARNESS", "SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "CLAUDE_CODE_ENTRYPOINT",
         "T3CODE_THREAD_ID", "T3CODE_CLI_PATH", "CLAUDECODE", "SUPERLITE_HOME", "SUPERLITE_TELEMETRY",
         "PYTEST_CURRENT_TEST", "SUPERLITE_STATE_DIR", "SL_SD", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID")
TOP = '{"thread":{"threadId":"x","relationshipToParent":null}}'
CHILD_harnshel = '{"thread":{"threadId":"x","relationshipToParent":"subagent"}}'
def fake_t3(tmp_path, out="", code=0, sleep=0):
    """A fake t3: logs its arguments, prints OUT, exits CODE (or `exec sleep`s)."""
    log = tmp_path / "t3.log"
    script = tmp_path / "fake-t3"
    body = f"#!/bin/bash\nprintf '%s\\n' \"$*\" >> '{log}'\n"
    if sleep:
        body += f"exec sleep {sleep}\n"
    body += f"printf '%s' '{out}'\nexit {code}\n"
    script.write_text(body)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script, log
def run_harnshel(script, tmp_path, lib=STATE, path=None, **env):
    e = {k: v for k, v in os.environ.items() if k not in SCRUB + GIT_VARS}
    e["HOME"] = str(tmp_path / "home")
    e["SUPERLITE_HOME"] = str(tmp_path / "sl")
    if path is not None:
        e["PATH"] = path
    e.update(env)
    return subprocess.run([BASH_harnshel, "-c", f". '{lib}'; {script}"], capture_output=True, text=True, env=e, timeout=30)
def harness(tmp_path, cache=None, tid="mcp:abc", **env):
    if cache is not None:
        d = tmp_path / "sl" / "harness"
        d.mkdir(parents=True, exist_ok=True)
        (d / "mcp_abc").write_text(cache)
    if tid is not None:
        env["T3CODE_THREAD_ID"] = tid
    r = run_harnshel('superlite_harness; printf %s "$SL_HARNESS"', tmp_path, **env)
    assert r.returncode == 0, r.stderr
    return r.stdout
T3 = {"CLAUDE_CODE_ENTRYPOINT": "t3-code"}
@pytest.mark.parametrize("env,cache,expected", [
    ({"SUPERLITE_FLEET_WORKER": "w1", "SUPERLITE_FLEET_ROLE": "lead", **T3}, "t3\n", "fleet-lead"),
    ({"SUPERLITE_FLEET_WORKER": "w1", **T3}, "t3\n", "fleet-worker"),
    ({"SUPERLITE_FLEET_WORKER": "w1", "SUPERLITE_FLEET_ROLE": "x"}, None, "fleet-worker"),
    ({"SUPERLITE_FLEET_ROLE": "lead"}, None, "claude-code"),
    ({"SUPERLITE_HARNESS": "t3"}, None, "t3"),
    ({"SUPERLITE_HARNESS": "t3-child"}, None, "t3-child"),
    ({"SUPERLITE_HARNESS": "t3-unknown", **T3}, "t3\n", "t3-unknown"),
    ({"SUPERLITE_HARNESS": "pi", **T3}, "t3\n", "claude-code"),
    ({}, None, "claude-code"),
    ({"CLAUDE_CODE_ENTRYPOINT": "cli"}, "t3\n", "claude-code"),
    (T3, "t3\n", "t3"),
    (T3, "t3-child\n", "t3-child"),
    (T3, "t3-child\r\n", "t3-child"),
    (T3, "t3-unknown\n", "t3-unknown"),
    (T3, "weird\n", "t3-unknown"),
    (T3, None, "t3-unknown"),
])
def test_harnshel_profile_table(tmp_path, env, cache, expected):
    assert harness(tmp_path, cache, **env) == expected
def test_empty_key_unknown(tmp_path):
    assert harness(tmp_path, "t3\n", tid="", **T3) == "t3-unknown"
    assert harness(tmp_path, "t3\n", tid=None, **T3) == "t3-unknown"
def test_unset_set_u_returns_zero(tmp_path):
    r = run_harnshel("set -euo pipefail; superlite_harness; superlite_harness_file; superlite_harness_check; echo ok",
            tmp_path)
    assert (r.returncode, r.stdout) == (0, "ok\n")
def test_key_sanitized(tmp_path):
    r = run_harnshel('superlite_harness_file; printf %s "$SL_HARNESS_FILE"', tmp_path,
            T3CODE_THREAD_ID="thread:delegated-task:command%3Ax")
    assert r.stdout == str(tmp_path / "sl" / "harness" / "thread_delegated-task_command_3Ax")
    r = run_harnshel('superlite_harness_file; printf %s "$SL_HARNESS_FILE"', tmp_path, T3CODE_THREAD_ID="a" * 250)
    assert len(Path(r.stdout).name) == 200
    r = run_harnshel('superlite_harness_file; printf %s "[$SL_HARNESS_FILE]"', tmp_path)
    assert r.stdout == "[]"
def check(tmp_path, out="", code=0, sleep=0, cache=None, tid="mcp:abc", **env):
    fake, log = fake_t3(tmp_path, out, code, sleep)
    if cache is not None:
        d = tmp_path / "sl" / "harness"
        d.mkdir(parents=True, exist_ok=True)
        (d / "mcp_abc").write_text(cache)
    e = {**T3, "T3CODE_THREAD_ID": tid, "T3CODE_CLI_PATH": str(fake), **env}
    r = run_harnshel('superlite_harness_check; printf %s "$SL_HARNESS"', tmp_path, **e)
    f = tmp_path / "sl" / "harness" / "mcp_abc"
    return r, (f.read_text() if f.exists() else None), log
def test_check_child(tmp_path):
    r, cache, _ = check(tmp_path, CHILD_harnshel)
    assert (r.returncode, r.stdout, cache) == (0, "t3-child", "t3-child\n")
def test_check_top_level(tmp_path):
    r, cache, _ = check(tmp_path, TOP)
    assert (r.returncode, r.stdout, cache) == (0, "t3", "t3\n")
    assert not list((tmp_path / "sl" / "harness").glob("*.*"))
def test_check_fork(tmp_path):
    r, cache, _ = check(tmp_path, '{"thread":{"threadId":"x","relationshipToParent":"fork"}}')
    assert (r.stdout, cache) == ("t3", "t3\n")
def test_check_escaped_text_not_child(tmp_path):
    out = '{"thread":{"threadId":"x","relationshipToParent":null,"title":"\\"relationshipToParent\\":\\"subagent\\""}}'
    r, cache, _ = check(tmp_path, out)
    assert (r.stdout, cache) == ("t3", "t3\n")
def test_check_failure_unknown(tmp_path):
    r, cache, _ = check(tmp_path, "", code=1)
    assert (r.returncode, r.stdout, cache) == (0, "t3-unknown", "t3-unknown\n")
def test_check_timeout(tmp_path):
    start = time.monotonic()
    r, cache, _ = check(tmp_path, sleep=5)
    assert time.monotonic() - start < 4
    assert (r.stdout, cache) == ("t3-unknown", "t3-unknown\n")
def test_check_args(tmp_path):
    _, _, log = check(tmp_path, TOP, tid="mcp:abc")
    assert log.read_text().splitlines() == ["thread show mcp:abc --json --messages 0"]
@pytest.mark.parametrize("cache,word", [("t3\n", "t3"), ("t3-child\n", "t3-child")])
def test_check_skips_known(tmp_path, cache, word):
    r, after, log = check(tmp_path, CHILD_harnshel, cache=cache)
    assert (r.stdout, after, log.exists()) == (word, cache, False)
def test_check_retries_unknown(tmp_path):
    r, cache, log = check(tmp_path, TOP, cache="t3-unknown\n")
    assert (r.stdout, cache, log.exists()) == ("t3", "t3\n", True)
def test_check_skips_override(tmp_path):
    r, cache, log = check(tmp_path, CHILD_harnshel, SUPERLITE_HARNESS="t3")
    assert (r.stdout, cache, log.exists()) == ("t3", None, False)
def test_check_skips_fleet(tmp_path):
    r, cache, log = check(tmp_path, CHILD_harnshel, SUPERLITE_FLEET_WORKER="w")
    assert (r.stdout, cache, log.exists()) == ("fleet-worker", None, False)
def test_check_skips_outside_t3(tmp_path):
    fake, log = fake_t3(tmp_path, CHILD_harnshel)
    r = run_harnshel('superlite_harness_check; printf %s "$SL_HARNESS"', tmp_path, T3CODE_THREAD_ID="mcp:abc",
            T3CODE_CLI_PATH=str(fake))
    assert (r.stdout, log.exists(), (tmp_path / "sl" / "harness").exists()) == ("claude-code", False, False)
def test_check_empty_key_no_probe(tmp_path):
    r, cache, log = check(tmp_path, TOP, tid="")
    assert (r.stdout, cache, log.exists()) == ("t3-unknown", None, False)
def test_check_no_perl_unknown(tmp_path):
    fake, log = fake_t3(tmp_path, TOP)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("mkdir", "mv", "rm", "cat"):
        (bindir / tool).symlink_to(shutil.which(tool))
    r = run_harnshel('superlite_harness_check; printf %s "$SL_HARNESS"', tmp_path, path=str(bindir), **T3,
            T3CODE_THREAD_ID="mcp:abc", T3CODE_CLI_PATH=str(fake))
    assert r.returncode == 0
    assert (r.stdout, (tmp_path / "sl" / "harness" / "mcp_abc").read_text()) == ("t3-unknown", "t3-unknown\n")
def test_check_failed_write_keeps_old_file(tmp_path):
    d = tmp_path / "sl" / "harness"
    d.mkdir(parents=True)
    (d / "mcp_abc").write_text("weird\n")
    d.chmod(0o500)
    try:
        r, cache, _ = check(tmp_path, TOP)
    finally:
        d.chmod(0o700)
    assert (r.returncode, r.stdout, cache) == (0, "t3-unknown", "weird\n")
def emit(tmp_path, **env):
    e = {"CLAUDECODE": "1", **env}
    r = run_harnshel('sl_tel_emit mode ""', tmp_path, lib=TEL, **e)
    assert r.returncode == 0, r.stderr
    lines = (tmp_path / "sl" / "events.jsonl").read_text().splitlines()
    return json.loads(lines[-1])
def test_telemetry_harness_t3(tmp_path):
    d = tmp_path / "sl" / "harness"
    d.mkdir(parents=True)
    (d / "mcp_abc").write_text("t3-child\n")
    line = emit(tmp_path, **T3, T3CODE_THREAD_ID="mcp:abc")
    assert line["harness"] == "t3-child"
def test_telemetry_t3_unknown_without_cache(tmp_path):
    assert emit(tmp_path, **T3, T3CODE_THREAD_ID="mcp:abc")["harness"] == "t3-unknown"
def test_telemetry_override_wins(tmp_path):
    d = tmp_path / "sl" / "harness"
    d.mkdir(parents=True)
    (d / "mcp_abc").write_text("t3-child\n")
    assert emit(tmp_path, SUPERLITE_HARNESS="pi", **T3, T3CODE_THREAD_ID="mcp:abc")["harness"] == "pi"
def test_telemetry_claude_code_unchanged(tmp_path):
    assert emit(tmp_path)["harness"] == "claude-code"
    assert emit(tmp_path, CLAUDE_CODE_ENTRYPOINT="cli")["harness"] == "claude-code"
def test_telemetry_fleet_in_t3_keeps_old_rule(tmp_path):
    line = emit(tmp_path, SUPERLITE_FLEET_WORKER="w", **T3, T3CODE_THREAD_ID="mcp:abc")
    assert line["harness"] == "claude-code"


# --- jsonfile_1523
SCRIPTS_json1523 = Path(__file__).resolve().parents[2] / "src"  # the superlite package
def test_read_object_missing_bad_list_deep_give_empty(tmp_path):
    p = tmp_path / "a.json"
    assert jsonfile.read_object(p) == {}
    p.write_text('{"a": 1}')
    assert jsonfile.read_object(p) == {"a": 1}
    for text in ("[1]", "{nope", "[" * 100000):
        p.write_text(text)
        assert jsonfile.read_object(p) == {}
    assert jsonfile.read_object(str(p)) == {}
def test_read_object_errors_replace(tmp_path):
    p = tmp_path / "a.json"
    p.write_bytes(b'{"a": "\xff"}')
    assert jsonfile.read_object(p, errors="replace") == {"a": "�"}
    assert jsonfile.read_object(p, errors="strict") == {}
def test_write_atomic_creates_parent_and_leaves_no_temp(tmp_path):
    p = tmp_path / "x" / "a.json"
    assert jsonfile.write_atomic(p, '{"a": 1}\n') is None
    assert p.read_text() == '{"a": 1}\n'
    assert [f.name for f in p.parent.iterdir()] == ["a.json"]
def test_write_atomic_bytes_and_mode_0600(tmp_path):
    p = tmp_path / "a.bin"
    jsonfile.write_atomic(p, b"\x00\x01", mode=0o600)
    assert p.read_bytes() == b"\x00\x01"
    assert p.stat().st_mode & 0o777 == 0o600
def test_write_atomic_default_mode_follows_umask(tmp_path):
    old = os.umask(0o022)
    try:
        p = tmp_path / "a.json"
        jsonfile.write_atomic(p, "x")
    finally:
        os.umask(old)
    assert p.stat().st_mode & 0o777 == 0o644
def test_write_atomic_mkdir_false_missing_parent_raises(tmp_path):
    p = tmp_path / "nope" / "a.json"
    with pytest.raises(FileNotFoundError):
        jsonfile.write_atomic(p, "x", mkdir=False)
    assert not p.parent.exists()
def test_write_atomic_failure_removes_temp(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise OSError("no")
    monkeypatch.setattr(jsonfile.os, "replace", boom)
    with pytest.raises(OSError):
        jsonfile.write_atomic(tmp_path / "a.json", "x")
    assert list(tmp_path.iterdir()) == []
def test_write_atomic_fdopen_failure_closes_fd_and_removes_temp(tmp_path, monkeypatch):
    opened = []
    real_open = os.open
    def spy(*a, **k):
        fd = real_open(*a, **k)
        opened.append(fd)
        return fd
    def boom(*a, **k):
        raise OSError("no fdopen")
    monkeypatch.setattr(jsonfile.os, "open", spy)
    monkeypatch.setattr(jsonfile.os, "fdopen", boom)
    with pytest.raises(OSError):
        jsonfile.write_atomic(tmp_path / "a.json", "x")
    monkeypatch.undo()
    assert len(opened) == 1
    with pytest.raises(OSError):
        os.fstat(opened[0])
    assert list(tmp_path.iterdir()) == []
def test_locked_excludes_second_process(tmp_path):
    import queue
    import threading
    p = tmp_path / "x.lock"
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from superlite.core import jsonfile\n"
            "f = open(sys.argv[2], 'a')\n"
            "try:\n"
            "    if sys.platform == 'win32':\n"
            "        import msvcrt; msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)\n"
            "    else:\n"
            "        import fcntl; fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            "    print('free', flush=True)\n"
            "except OSError:\n"
            "    print('held', flush=True)\n"
            "f.close()\n"
            "with jsonfile.locked(sys.argv[2]):\n"
            "    print('acquired', flush=True)\n")
    lines: queue.Queue = queue.Queue()
    child = None
    try:
        with jsonfile.locked(p):
            child = subprocess.Popen([sys.executable, "-c", code, str(SCRIPTS_json1523), str(p)],
                                     stdout=subprocess.PIPE, text=True)
            out = child.stdout
            assert out is not None
            threading.Thread(target=lambda: [lines.put(ln.strip()) for ln in out],
                             daemon=True).start()
            assert lines.get(timeout=30) == "held"  # the parent's hold blocks a second process
            with pytest.raises(queue.Empty):
                lines.get(timeout=0.3)  # still waiting while the parent holds the lock
        assert lines.get(timeout=30) == "acquired"
        child.wait(timeout=30)
    finally:
        if child is not None and child.poll() is None:
            child.kill()
            child.wait(timeout=30)
def test_locked_releases_on_exception(tmp_path):
    p = tmp_path / "x.lock"
    with pytest.raises(RuntimeError):
        with jsonfile.locked(p):
            raise RuntimeError("x")
    with jsonfile.locked(p):
        pass
def test_incident_reexports_lock_pair():
    assert incident._lock is jsonfile._lock
    assert incident._unlock is jsonfile._unlock


# --- jsonfile_best_effort_1772
def _raising_lock(monkeypatch):
    files = []
    def lock(f):
        files.append(f)
        raise OSError("no locks")
    monkeypatch.setattr(jsonfile, "_lock", lock)
    return files
def test_best_effort_runs_block_when_open_fails(tmp_path):
    runs = []
    with jsonfile.locked(tmp_path / "missing-dir" / "x.lock", best_effort=True):
        runs.append(1)
    assert runs == [1]
    assert list(tmp_path.iterdir()) == []
def test_best_effort_runs_block_when_lock_raises(tmp_path, monkeypatch):
    files = _raising_lock(monkeypatch)
    runs = []
    with jsonfile.locked(tmp_path / "x.lock", best_effort=True):
        runs.append(1)
    assert runs == [1]
    assert [f.closed for f in files] == [True]
def test_interrupt_during_lock_closes_handle(tmp_path, monkeypatch):
    files = []
    def lock(f):
        files.append(f)
        raise KeyboardInterrupt
    monkeypatch.setattr(jsonfile, "_lock", lock)
    caught = None
    try:
        with jsonfile.locked(tmp_path / "x.lock", best_effort=True):
            pass
    except KeyboardInterrupt as e:
        caught = e  # keeps the traceback, and so the frame, alive
    assert caught is not None
    assert [f.closed for f in files] == [True]
def test_strict_lock_still_raises(tmp_path):
    runs = []
    with pytest.raises(FileNotFoundError):
        with jsonfile.locked(tmp_path / "missing-dir" / "x.lock"):
            runs.append(1)
    assert runs == []
def test_block_exception_propagates_under_best_effort(tmp_path):
    runs = []
    for path in (tmp_path / "x.lock", tmp_path / "missing-dir" / "x.lock"):
        with pytest.raises(ValueError, match="boom"):
            with jsonfile.locked(path, best_effort=True):
                runs.append(path)
                raise ValueError("boom")
    assert runs == [tmp_path / "x.lock", tmp_path / "missing-dir" / "x.lock"]
def _full_log(tmp_path, monkeypatch):
    monkeypatch.setattr(telemetry, "MAX_BYTES", 4)
    log = tmp_path / "events.jsonl"
    log.write_text("full\n")
    return log
def test_rotate_uses_jsonfile_lock_best_effort(tmp_path, monkeypatch):
    log = _full_log(tmp_path, monkeypatch)
    calls = []
    real = jsonfile.locked
    @contextlib.contextmanager
    def locked(path, **kw):
        calls.append((Path(path), kw))
        with real(path, **kw):
            yield
    monkeypatch.setattr(jsonfile, "locked", locked)
    telemetry._rotate(log)
    assert calls == [(tmp_path / "telemetry" / "rotate.lock", {"best_effort": True})]
    assert not log.exists()
    assert (tmp_path / "events.jsonl.1").read_text() == "full\n"
def test_rotate_runs_when_lock_unavailable(tmp_path, monkeypatch):
    log = _full_log(tmp_path, monkeypatch)
    files = _raising_lock(monkeypatch)
    telemetry._rotate(log)
    assert len(files) == 1
    assert (tmp_path / "events.jsonl.1").read_text() == "full\n"


# --- jsonfile_locks_1523
def _record(monkeypatch, calls):
    real_locked, real_read, real_write = jsonfile.locked, jsonfile.read_object, jsonfile.write_atomic
    @contextlib.contextmanager
    def locked(p):
        calls.append(("locked", Path(p)))
        with real_locked(p):
            yield
    def read_object(p, **kw):
        calls.append(("read", Path(p)))
        return real_read(p, **kw)
    def write_atomic(p, data, **kw):
        calls.append(("write", Path(p), kw))
        return real_write(p, data, **kw)
    monkeypatch.setattr(jsonfile, "locked", locked)
    monkeypatch.setattr(jsonfile, "read_object", read_object)
    monkeypatch.setattr(jsonfile, "write_atomic", write_atomic)
REPORT = {"accounts": [{"name": "a", "n": 1, "limits": [{"x": 1}]}]}
def test_accounts_remember_locks_reads_writes_through_helpers(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    store = tmp_path / "usage-last.json"
    store.write_text("[1]")
    calls = []
    _record(monkeypatch, calls)
    accounts._remember(REPORT, 5.0)
    assert ("locked", store.with_name("usage-last.json.lock")) in calls
    assert ("read", store) in calls
    assert ("write", store, {"mode": 0o600}) in calls
    assert list(json.loads(store.read_text())) == ["a"]
    def boom(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(jsonfile, "write_atomic", boom)
    assert accounts._remember(REPORT, 6.0) is None
def test_accounts_load_uses_read_object(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    (tmp_path / "usage-last.json").write_text('{"a": 1}')
    calls = []
    _record(monkeypatch, calls)
    assert accounts._load() == {"a": 1}
    assert ("read", tmp_path / "usage-last.json") in calls
def test_backlog_state_update_locks_and_writes_through_helpers(tmp_path, monkeypatch):
    p = tmp_path / "sub" / "backlog.json"
    calls = []
    _record(monkeypatch, calls)
    def fn(d):
        d["titles"]["1"] = "x"
        return "result"
    assert backlog_state.update(p, fn) == "result"
    assert ("locked", tmp_path / "sub" / "backlog.json.lock") in calls
    assert any(c[0] == "write" and c[1] == p for c in calls)
    d = backlog_state.load(p)
    assert p.read_text() == json.dumps(d, indent=2)
    assert d["titles"] == {"1": "x"}
def test_opinion_records_locked_uses_jsonfile(tmp_path, monkeypatch):
    calls = []
    _record(monkeypatch, calls)
    with opinion_records.locked(tmp_path):
        assert (tmp_path / "opinions").is_dir()
    assert ("locked", tmp_path / "opinions" / "lock") in calls
    opinion_records._save(tmp_path, {"nonce": "n1", "state": "starting"})
    assert any(c[0] == "write" and c[1].name == "n1.json" for c in calls)
    assert opinion_records.load(tmp_path, "n1")["state"] == "starting"
def test_experiment_locks_use_jsonfile(tmp_path, monkeypatch):
    calls = []
    _record(monkeypatch, calls)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    experiment._write(tmp_path / "x" / "e.json", {"a": 1})
    assert ("write", tmp_path / "x" / "e.json", {}) in calls
    assert json.loads((tmp_path / "x" / "e.json").read_text()) == {"a": 1}
    g = tmp_path / "home" / experiment.NAME
    g.parent.mkdir()
    g.write_text(json.dumps({"id": "e", "runs_left": 1, "min_tasks": 0}))
    sl = tmp_path / "sl"
    sl.mkdir()
    plan = tmp_path / "plan.md"
    plan.write_text("x")
    from superlite.workflow import plan_tools
    monkeypatch.setattr(plan_tools.Plan, "load", staticmethod(lambda p: type("P", (), {"tasks": [1]})()))
    assert experiment.claim(plan, sl)["id"] == "e"
    assert ("locked", g.with_name(experiment.NAME + ".lock")) in calls
def test_experiment_arms_lock_uses_jsonfile_in_set_arms_and_assign(tmp_path, monkeypatch):
    calls = []
    _record(monkeypatch, calls)
    lock = experiment._arms_path(tmp_path).with_name(experiment.ARMS_NAME + ".lock")
    assert experiment.assign(tmp_path, "b1") is None
    assert ("locked", lock) in calls
    calls.clear()
    with pytest.raises(experiment.ExperimentError):
        experiment.set_arms(tmp_path, "e1", ["only-one"])
    assert ("locked", lock) not in calls  # refused before the lock
    with pytest.raises(experiment.ExperimentError):
        experiment.set_arms(tmp_path, "e1", ["no-such-a", "no-such-b"])
    assert ("locked", lock) in calls
def test_helpers_keep_a_path_argument_under_nt(tmp_path, monkeypatch):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text('{"a": 1}')
    monkeypatch.setattr(jsonfile.os, "name", "nt")
    assert jsonfile.read_object(a) == {"a": 1}
    jsonfile.write_atomic(b, "x")
    monkeypatch.undo()
    assert b.read_text() == "x"
def test_write_atomic_bytes_and_str_round_trip_byte_exact(tmp_path):
    jsonfile.write_atomic(tmp_path / "b", b"a\nb")
    jsonfile.write_atomic(tmp_path / "s", "a\nb\n")
    assert (tmp_path / "b").read_bytes() == b"a\nb"
    assert (tmp_path / "s").read_bytes() == b"a" + os.linesep.encode() + b"b" + os.linesep.encode()


# --- jsonfile_mcp_1523
def record(monkeypatch):
    calls = []
    real = jsonfile.write_atomic
    def rec(path, data, **kw):
        calls.append((str(path), data, kw))
        return real(path, data, **kw)
    monkeypatch.setattr(jsonfile, "write_atomic", rec)
    return calls
def test_fleet_mcp_load_and_write_config_use_helpers(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    servers = {"docs": {"command": "npx"}}
    p = fleet_mcp.write_config(tmp_path, servers)
    body = json.dumps({"mcpServers": servers}, sort_keys=True, indent=2)
    assert p.read_text() == body + "\n"
    assert p.name.startswith("mcp-") and p.parent == tmp_path / "fleet"
    assert len(calls) == 1 and calls[0][1] == body + "\n" and calls[0][2] == {}
    assert [x.name for x in p.parent.iterdir()] == [p.name]
    seen = []
    monkeypatch.setattr(jsonfile, "read_object", lambda path, **kw: seen.append(str(path)) or {"k": 1})
    assert fleet_mcp._load(tmp_path / "x.json") == {"k": 1} and seen == [str(tmp_path / "x.json")]
def test_mcp_check_store_swallows_oserror(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(jsonfile, "write_atomic", boom)
    assert mcp_check._store(tmp_path / "c.json", {"a": 1}) is None
def test_mcp_check_store_writes_json(tmp_path):
    p = tmp_path / "d" / "c.json"
    mcp_check._store(p, {"a": 1})
    assert json.loads(p.read_text()) == {"a": 1}
def test_mcp_check_load_uses_read_object(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(jsonfile, "read_object", lambda path, **kw: seen.append(str(path)) or {"z": 2})
    assert mcp_check._load(tmp_path / "c.json") == {"z": 2} and seen == [str(tmp_path / "c.json")]
def test_write_gh_seal_uses_write_atomic_mkdir_false(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    env = {"GH_TOKEN": "x"}
    monkeypatch.setattr(_fleet_panes, "gh_seal_env", lambda base: env)
    p = fleet.write_gh_seal(tmp_path, {})
    text = json.dumps({"env": env}, indent=2) + "\n"
    assert p == tmp_path / fleet.GH_SEAL_FILE and p.read_text() == text
    assert calls[0][1] == text and calls[0][2] == {"mkdir": False}
    from superlite.fleet import lead as fl  # noqa: PLC0415
    assert fl.write_gh_seal is fleet.write_gh_seal


# --- jsonfile_placement_1523
BAD = ("[1]", "{nope", None)
@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    return tmp_path
def put(home, text):
    m = home / "machine.json"
    m.unlink(missing_ok=True)
    if text is not None:
        m.write_text(text)
def test_machine_cfg_and_margin_read_through_read_object(home, monkeypatch):
    seen = []
    real = jsonfile.read_object
    monkeypatch.setattr(jsonfile, "read_object", lambda p, **kw: (seen.append(Path(p)), real(p, **kw))[1])
    put(home, json.dumps({"remote_tree": ["ssh", "x"], "remote_margin": -2}))
    assert fp._machine_cfg("remote_tree") == ["ssh", "x"]
    assert fp._margin() == -2
    assert seen == [home / "machine.json"] * 2
    for bad in (*BAD, '{"remote_margin": true}'):
        put(home, bad)
        assert fp._machine_cfg("remote_tree") is None
        assert fp._margin() == fp.MARGIN
def test_tree_argv_reads_through_read_object(home, monkeypatch):
    seen = []
    real = jsonfile.read_object
    monkeypatch.setattr(jsonfile, "read_object", lambda p, **kw: (seen.append(Path(p)), real(p, **kw))[1])
    put(home, '{"remote_tree": ["ssh", "x"]}')
    assert fr.tree_argv() == ["ssh", "x"]
    assert seen == [home / "machine.json"]
    for bad in (*BAD, '{"remote_tree": []}'):
        put(home, bad)
        assert fr.tree_argv() is None
def test_placement_write_keeps_mode_0600_and_no_mkdir(tmp_path, monkeypatch):
    seen = []
    real = jsonfile.write_atomic
    monkeypatch.setattr(jsonfile, "write_atomic", lambda p, d, **kw: (seen.append(kw), real(p, d, **kw))[1])
    p = tmp_path / "room-skip.json"
    fp._write(p, {"a": 1})
    assert json.loads(p.read_text()) == {"a": 1}
    assert seen == [{"mode": 0o600, "mkdir": False}]
    assert p.stat().st_mode & 0o777 == 0o600
def test_placement_lock_file_name_kept(tmp_path, monkeypatch):
    seen = []
    real = jsonfile.locked
    monkeypatch.setattr(jsonfile, "locked", lambda p: (seen.append(Path(p)), real(p))[1])
    with fp._lock(tmp_path):
        pass
    assert seen == [tmp_path / "room-skip.json.lock"]


# --- jsonfile_readers_1523
@pytest.fixture
def seen(monkeypatch):
    calls = []
    real = jsonfile.read_object
    def rec(path, **kw):
        calls.append((Path(path), kw))
        return real(path, **kw)
    monkeypatch.setattr(jsonfile, "read_object", rec)
    return calls
def test_autocommit_read_config_uses_read_object(tmp_path, seen):
    p = tmp_path / autocommit.CONFIG
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"x": 1}')
    assert autocommit.read_config(tmp_path) == {"x": 1}
    p.write_text("[" * 100000)
    assert autocommit.read_config(tmp_path) == {}
    assert [c[0] for c in seen] == [p, p]
def test_telemetry_export_reads_with_errors_replace(tmp_path, seen):
    d = tmp_path / "a" / "b" / "c" / "20260101-000000"
    d.mkdir(parents=True)
    (d / "run.json").write_bytes(b'{"run_id": "r\xff1"}')
    (d / "test-summary-1.json").write_text('{"passed": 1}')
    rows = list(telemetry_export._archive(d))
    assert seen and all(kw == {"errors": "replace"} for _, kw in seen)
    assert {p.name for p, _ in seen} == {"run.json", "build-report.json", "test-summary-1.json"}
    assert any("�" in str(r.get("run")) for r in rows)
    assert any(r["kind"] == "tests" for r in rows)
def test_testcmd_read_map_uses_read_object(tmp_path, seen):
    m = tmp_path / testcmd.TEST_MAP
    m.parent.mkdir(parents=True)
    m.write_text("{}")
    testcmd.select_affected(str(tmp_path), [])
    assert m in [p for p, _ in seen]
def test_run_archive_read_manifest_uses_read_object(tmp_path, seen):
    m = tmp_path / run_archive.MANIFEST
    assert run_archive.read_manifest(tmp_path) == {}
    for text, want in (("{nope", {}), ("[1]", {}), ('{"a": 1}', {"a": 1})):
        m.write_text(text)
        assert run_archive.read_manifest(tmp_path) == want
    assert [p for p, _ in seen] == [m] * 4
def test_plan_tools_sent_records_use_read_object(tmp_path, seen):
    s = tmp_path / "sent.json"
    s.write_text('{"T1": {}}')
    assert plan_tools._sent_records(s) == {"T1": {}}
    assert [p for p, _ in seen] == [s]


# --- jsonfile_sites_b546
def spy(monkeypatch):
    writes, locks = [], []
    real_write, real_locked = jsonfile.write_atomic, jsonfile.locked
    def write(path, data, **kw):
        writes.append((path, data, kw))
        return real_write(path, data, **kw)
    @contextlib.contextmanager
    def locked(path, **kw):
        locks.append(path)
        with real_locked(path, **kw):
            yield
    monkeypatch.setattr(jsonfile, "write_atomic", write)
    monkeypatch.setattr(jsonfile, "locked", locked)
    return writes, locks
def test_record_sent_locks_and_writes_through_jsonfile(tmp_path, monkeypatch):
    p = plan(tmp_path)
    sd = tmp_path / ".superlite"
    plan_tools.record_sent(sd, str(p), ["T1"])
    first = json.loads((sd / "sent.json").read_text())
    writes, locks = spy(monkeypatch)
    plan_tools.record_sent(sd, str(p), ["T2"])
    assert locks == [sd / "sent.json.lock"]
    assert len(writes) == 1
    path, text, kw = writes[0]
    assert path == sd / "sent.json" and kw == {"mkdir": False}
    got = json.loads((sd / "sent.json").read_text())
    assert sorted(got) == ["T1", "T2"] and got["T1"] == first["T1"]
    assert (sd / "sent.json").read_text() == json.dumps(got, indent=1) + "\n" == text
    assert [x.name for x in sd.iterdir() if x.name.endswith(".tmp")] == []
def test_record_seed_writes_bytes_through_jsonfile(tmp_path, monkeypatch):
    wt = tmp_path / "wt"
    (wt / ".superlite").mkdir(parents=True)
    src = wt / testcmd.CONFIG
    src.write_bytes(b'{"a": 1}\r\n')
    writes, _ = spy(monkeypatch)
    assert testcmd.record_seed(wt) is True
    assert writes == [(wt / testcmd.SEEDED, b'{"a": 1}\r\n', {"mkdir": False})]
    assert (wt / testcmd.SEEDED).read_bytes() == src.read_bytes()
    assert list((wt / ".superlite").glob("*.tmp")) == []
def test_record_sent_reads_and_writes_inside_the_lock(tmp_path, monkeypatch):
    p = plan(tmp_path)
    sd = tmp_path / ".superlite"
    plan_tools.record_sent(sd, str(p), ["T1"])
    events = []
    real_write, real_locked, real_read = jsonfile.write_atomic, jsonfile.locked, plan_tools._sent_records
    @contextlib.contextmanager
    def locked(path, **kw):
        events.append("enter")
        with real_locked(path, **kw):
            yield
        events.append("exit")
    def write(path, data, **kw):
        events.append("write")
        return real_write(path, data, **kw)
    def read(path):
        events.append("read")
        return real_read(path)
    monkeypatch.setattr(jsonfile, "locked", locked)
    monkeypatch.setattr(jsonfile, "write_atomic", write)
    monkeypatch.setattr(_plan_tools_orchestrator, "_sent_records", read)  # record_sent moved there (W3-A)
    plan_tools.record_sent(sd, str(p), ["T2"])
    assert events == ["enter", "read", "write", "exit"]


# --- jsonfile_writers_1523
def test_fleet_state_save_mode_0600_same_text(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    d = tmp_path / ".superlite"
    data = {"on": True, "workers": {}}
    fleet_state.save(d, data)
    p = fleet_state.path(d)
    assert p.read_text() == json.dumps(data, indent=2) + "\n"
    assert p.stat().st_mode & 0o777 == 0o600
    assert calls[0][2] == {"mode": 0o600}
    assert [x.name for x in p.parent.iterdir()] == [p.name]
def test_full_queue_write_mode_0600_no_mkdir(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    lock = tmp_path / "lock"
    full_queue.write(lock, [{"a": 1}])
    q = full_queue.queue_path(lock)
    assert q.read_text() == json.dumps([{"a": 1}]) and q.stat().st_mode & 0o777 == 0o600
    assert calls[0][2] == {"mode": 0o600, "mkdir": False}
def test_corrections_write_bytes_mode_0600(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    corrections._write(tmp_path, ["one"])
    p = tmp_path / corrections.FILE
    assert p.read_text() == corrections._render(["one"])
    assert p.stat().st_mode & 0o777 == 0o600
    assert calls[0][2] == {"mode": 0o600}
    assert [x.name for x in p.parent.iterdir()] == [p.name]
def test_t3_registry_files_stay_0600(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    f = tmp_path / "rec.json"
    t3_registry._atomic(f, b"{}")
    assert f.read_bytes() == b"{}" and f.stat().st_mode & 0o777 == 0o600
    assert calls[0][2] == {"mode": 0o600, "mkdir": False}
    assert [x.name for x in tmp_path.iterdir()] == ["rec.json"]
def test_save_and_corrections_create_missing_parent(tmp_path):
    d = tmp_path / "a" / "b"
    fleet_state.save(d, {"on": False})
    assert fleet_state.path(d).is_file()
    root = tmp_path / "repo"
    corrections._write(root, ["x"])
    assert (root / corrections.FILE).is_file()
def test_full_queue_write_missing_parent_raises(tmp_path):
    import pytest  # noqa: PLC0415
    with pytest.raises(FileNotFoundError):
        full_queue.write(tmp_path / "nope" / "lock", [])


# --- jsonfile_writers_b546
def test_ship_lock_write_mode_0600_no_mkdir(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    p = tmp_path / "ship-x.lock"
    ship_lock._write(p, {"a": 1})
    assert p.read_text() == json.dumps({"a": 1})
    assert p.stat().st_mode & 0o777 == 0o600
    assert calls[0][2] == {"mode": 0o600, "mkdir": False}
    assert [x.name for x in tmp_path.iterdir()] == [p.name]
def test_suite_time_trim_mode_0600_keeps_last_rows(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    p = tmp_path / "t" / suite_time.NAME
    total = suite_time.KEEP + suite_time.SLACK + 1
    for i in range(total):
        assert suite_time.record(p, {"i": i})
    rows = suite_time.load(p)
    assert [r["i"] for r in rows] == list(range(total - suite_time.KEEP, total))
    assert p.stat().st_mode & 0o777 == 0o600
    assert calls[-1][2] == {"mode": 0o600, "mkdir": False}
def test_suite_time_trim_failure_keeps_row(tmp_path, monkeypatch):
    p = tmp_path / suite_time.NAME
    total = suite_time.KEEP + suite_time.SLACK
    p.write_text("".join(json.dumps({"i": i}) + "\n" for i in range(total)))
    def boom(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(jsonfile, "write_atomic", boom)
    assert suite_time.record(p, {"i": total}) is True
    assert len(suite_time.load(p)) == total + 1
    assert [x.name for x in tmp_path.iterdir()] == [p.name]
def test_run_config_write_active_same_text(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    cfg = {"b": 1, "a": {"z": 2}}
    dest = run_config.write_active(tmp_path / "new" / "sd", cfg)
    assert dest.read_text() == json.dumps(cfg, indent=1, sort_keys=True)
    assert calls[0][2] == {}
    assert [x.name for x in dest.parent.iterdir()] == [dest.name]
def test_opinion_results_save_no_mkdir(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    p = tmp_path / "o.json"
    opinion_results._save(p, {"é": 1})
    assert p.read_text() == json.dumps({"é": 1}, indent=1, ensure_ascii=False) + "\n"
    assert calls[0][2] == {"mkdir": False}
    with pytest.raises(FileNotFoundError):
        opinion_results._save(tmp_path / "missing" / "o.json", {})
def test_golden_row_written_atomically(env, tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    calls = record(monkeypatch)
    flaky(env, [True])
    fake = Fake()
    fake.patch = lambda wt, base: "diff --git a/a b/a\n"
    monkeypatch.setattr(golden, "golden_seal", fake)
    f, d, r, argv = _attempt_args(tmp_path, env.repo, extra=["--earlier", "0.5,1.0"])
    assert golden.main(argv) == 0
    row = json.loads(r.read_text())
    assert r.read_text() == json.dumps(row) + "\n"
    assert [c for c in calls if c[0] == str(r)][0][2] == {}
    assert [x.name for x in r.parent.iterdir()] == [r.name]


# --- ledger_utf8
S = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
def _ledger(tmp_path):
    p = tmp_path / "progress.md"
    p.write_bytes(b"Ruling: keep \xff byte\nother line \xff\n")
    return p
def test_finish_ledger_ff_byte(tmp_path):
    p = _ledger(tmp_path)
    r = subprocess.run([sys.executable, str(ENTRY), "finish", "--ledger", str(p), "--log", str(tmp_path / "i.jsonl"),
                        "--plan", str(tmp_path / "plan.md")], capture_output=True)
    assert r.returncode == 0, r.stderr
    assert "keep � byte" in r.stdout.decode("utf-8")
def test_finish_second_reader_ff_byte(tmp_path):
    from superlite.workflow import finish
    p = _ledger(tmp_path)
    p.write_bytes(b"unblocked: T1 12:00:00 \xff\n")
    lint = tmp_path / "lint-log.jsonl"
    lint.write_text(json.dumps({"time": "12:00:00", "stable": ["T1"]}) + "\n", encoding="utf-8")
    finish.unblocked_report(str(p), str(lint))  # must not raise
def test_incident_add_surrogate_context(tmp_path):
    log = tmp_path / "inc.jsonl"
    argv = [sys.executable.encode(), str(ENTRY).encode(), b"incident", b"add", b"--file", b"f\xff.py",
            b"--line", b"1", b"--context", b"bad \xff byte", b"--log", str(log).encode()]
    r = subprocess.run(argv, capture_output=True)
    assert r.returncode == 0, r.stderr
    text = log.read_bytes().decode("utf-8")
    e = json.loads(text)
    assert "�" in e["context"] and "�" in e["file"]


# --- limited_accounts_1692
UNTIL = 1796826000000
@pytest.fixture
def home_limiacco1692(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
def now():
    return int(time.time() * 1000)
@pytest.mark.usefixtures("home_limiacco1692")
def test_choose_account_skips_limited(world, capsys):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    assert fleet.choose_account(world.sd, "sonnet", {})[0] == "claude3"  # usage prefers it
    capsys.readouterr()
    ul.mark("claude3", now() + 3600000)
    assert fleet.choose_account(world.sd, "sonnet", {})[0] == "claude1"
    assert "accounts limited: claude3 until" in capsys.readouterr().err
@pytest.mark.usefixtures("home_limiacco1692")
def test_expired_limit_counts_again(world, capsys):
    fleet.main(["on", "--accounts", "claude3"])
    capsys.readouterr()
    ul.mark("claude3", now() - 1000)
    assert fleet.choose_account(world.sd, "sonnet", {})[0] == "claude3"
    assert "accounts limited" not in capsys.readouterr().err
@pytest.mark.usefixtures("home_limiacco1692")
def test_all_limited_blocks(world, capsys):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    ul.mark("claude1", now() + 3600000)
    ul.mark("claude3", now() + 3600000)
    capsys.readouterr()
    with pytest.raises(SystemExit) as e:
        fleet.choose_account(world.sd, "sonnet", {})
    assert e.value.code == 3
    assert "BLOCKED: no account with headroom" in capsys.readouterr().out
def row(d):
    return next(x for x in bs.status_lines(d) if x.startswith("B1 |"))
@pytest.mark.usefixtures("home_limiacco1692")
def test_status_lines_show_paused_batch():
    d = {"batches": [b("B1", ["a.py"], "running", limited_until=UNTIL, limited_account="c3")], "skipped": [], "outside": []}
    assert row(d).endswith("| paused: usage limit of c3 until " + ul.clock(UNTIL))
    del d["batches"][0]["limited_account"]
    assert row(d).endswith("| paused: usage limit of its account until " + ul.clock(UNTIL))
@pytest.mark.usefixtures("home_limiacco1692")
def test_status_lines_running_unpaused_unchanged():
    d = {"batches": [b("B1", ["a.py"], "running")], "skipped": [], "outside": []}
    assert "paused" not in row(d)
    assert row(d).endswith("| " + bs._lead_hint(d["batches"][0], None))
@pytest.mark.usefixtures("home_limiacco1692")
def test_backlog_status_prints_limited_accounts(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(_backlog_base, "_root", lambda: tmp_path)
    monkeypatch.setattr(backlog, "refresh_open", lambda r, failed=None: {})
    monkeypatch.setattr(backlog, "machine_line", lambda r: "machine: x")
    monkeypatch.setattr(bs, "load", lambda p: {"batches": [{"id": "B0", "state": "running"}]})
    monkeypatch.setattr(bs, "status_lines", lambda d, all_=False, sd=None: ["B0 row"])
    assert backlog.cmd_status(argparse.Namespace(all=False)) == 0
    assert "accounts limited" not in capsys.readouterr().out
    ul.mark("c3", now() + 3600000)
    assert backlog.cmd_status(argparse.Namespace(all=False)) == 0
    out = capsys.readouterr().out.splitlines()
    assert ul.status_line() in out and out.index("B0 row") < out.index(ul.status_line())
@pytest.mark.usefixtures("home_limiacco1692")
def test_limit_of_profile_name_drops_aliased_entry(world, capsys):
    fleet.main(["on", "--accounts", "/u/.claude-account3,claude1"])
    capsys.readouterr()
    assert fleet.choose_account(world.sd, "sonnet", {})[0] == ".claude-account3"
    ul.mark("claude3", now() + 3600000)
    assert fleet.choose_account(world.sd, "sonnet", {})[0] == "claude1"
    assert "accounts limited: claude3 until" in capsys.readouterr().err
@pytest.mark.usefixtures("home_limiacco1692")
def test_placement_listing_ends_with_limited_accounts(world, monkeypatch, capsys):
    monkeypatch.setattr(fp, "room", lambda sd, **k: {"local": {"state": "ready", "room": 12}})
    fleet.main(["on"])
    capsys.readouterr()
    assert fleet.main(["placement"]) == 0
    assert "accounts limited" not in capsys.readouterr().out
    ul.mark("claude3", now() + 3600000)
    assert fleet.main(["placement"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == ul.status_line() and out[-2].startswith("local: ready room 12")
    later = now() + 7200000  # two hours pass: the deadline is behind us
    monkeypatch.setattr(ul, "_now", lambda: later)
    assert fleet.main(["placement"]) == 0
    assert "accounts limited" not in capsys.readouterr().out


# --- login_expired_1182
EXPIRED = "Login expired · Run /login to sign in again, or re-authenticate your Anthropic profile"
OLD = ["Login reached its time limit · Please run /login", "Not logged in · Please run /login", "Invalid API key · Please run /login"]
@pytest.mark.parametrize("t", ["Login expired · Please run /login", EXPIRED])
def test_signed_out_stop_login_expired(t):
    assert fra.signed_out_stop({"last": t}) is True
def test_login_expired_quoted_in_report_is_no_stop():
    assert fra.signed_out_stop({"last": "Done.\nLogin expired · Please run /login"}) is False
    assert fra.signed_out_stop({"last": "Login expired"}) is False
def test_sign_in_screen_login_expired():
    assert ac.sign_in_screen("│ " + EXPIRED) is True
    assert ac.sign_in_screen("the Login expired case") is False
def test_login_screen_login_expired():
    assert fra.login_screen("> \nLogin expired · Run /login to sign in again") is True
@pytest.mark.parametrize("t", OLD)
def test_old_marks_kept(t):
    assert fra.signed_out_stop({"last": t}) is True
    assert ac.sign_in_screen(t) is True
def test_login_screen_ignores_midsentence_login_expired():
    assert fra.login_screen("Investigate the Login expired case") is False
    assert fra.login_screen("│ " + EXPIRED) is True
    assert fra.login_screen("»» Login expired · Run /login to sign in again") is True


# --- machine_gate_bounds_902
G, M = 1 << 30, 1 << 20
MX = {"agents": 9, "each": 400 * M, "total": 64 * G, "free": 9 * G, "pressure": "warn", "swap_total": 2 * G,
      "swap_used": 3 * G // 2, "compressed": G, "other": ("bigd", 20 * G)}
@pytest.fixture
def _env(monkeypatch):
    monkeypatch.delenv("SUPERLITE_MACHINE_LIMIT", raising=False)
    monkeypatch.delenv("SUPERLITE_MACHINE_FLOOR", raising=False)
def _patch(monkeypatch, m):
    monkeypatch.setattr(ml, "measure", lambda *a, **k: dict(m))
@pytest.mark.usefixtures("_env")
def test_bounded_cause_examples():
    assert ml.bounded_cause({**MX, "pressure": "critical"}, {"max_workers": 6, "min_swap_free_mb": 1024}, 2) == "critical"
    assert ml.bounded_cause(MX, {"min_swap_free_mb": 1024}, None) == "swap"
    assert ml.bounded_cause({**MX, "swap_total": 0, "swap_used": 0}, {"min_swap_free_mb": 1024}, None) is None
    assert ml.bounded_cause(MX, {"max_workers": 6}, 6) == "workers"
    assert ml.bounded_cause(MX, {"max_workers": 6}, 5) is None
    assert ml.bounded_cause(MX, {"max_workers": None, "min_swap_free_mb": None}, 9) is None
def _waiter(pid, rank=0, what="fleet spawn (package-reviewer)", t=None):
    f = ml.home() / "machine-wait" / f"{pid}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"pid": pid, "rank": rank, "what": what, "t": time.time() if t is None else t}))
    return f
@pytest.fixture
def live():
    p = subprocess.Popen(["sleep", "30"])
    yield p.pid
    p.kill()
    p.wait()
@pytest.mark.usefixtures("_env")
def test_review_waiting_examples(live):
    f = _waiter(live)
    assert ml.review_waiting() == "fleet spawn (package-reviewer)"
    assert ml.review_waiting(own_pid=live) is None
    _waiter(live, rank=1)
    assert ml.review_waiting() is None
    _waiter(live, t=time.time() - 4000)
    assert ml.review_waiting() is None
    f.unlink()
    d = subprocess.Popen(["sleep", "0"])
    d.wait()
    g = _waiter(d.pid)
    assert ml.review_waiting() is None and not g.exists()
@pytest.mark.usefixtures("_env")
def test_bounded_override_admits_past_floor(monkeypatch, capsys):
    _patch(monkeypatch, MX)
    assert ml.gate("w", 0, True, bounds={"min_swap_free_mb": 256}, run_workers=1) is None
    assert "machine limit overridden (--over-limit within --min-swap-free-mb 256): " in capsys.readouterr().err
@pytest.mark.usefixtures("_env")
def test_bounded_override_refuses_critical(monkeypatch):
    _patch(monkeypatch, {**MX, "pressure": "critical"})
    busy = ml.gate("w", 0, True, bounds={"min_swap_free_mb": 256}, run_workers=1)
    assert busy.startswith("machine busy after 0 s: memory pressure critical")
    assert "gave up after 1 check in 0 s: pressure critical" in busy
@pytest.mark.usefixtures("_env")
def test_bounded_override_refuses_low_swap(monkeypatch):
    _patch(monkeypatch, MX)
    busy = ml.gate("w", 0, True, bounds={"min_swap_free_mb": 1024}, run_workers=1)
    assert "; swap free under --min-swap-free-mb 1024" in busy and "swap free under 1024 MB" in busy
@pytest.mark.usefixtures("_env")
def test_bounded_override_refuses_worker_cap(monkeypatch):
    _patch(monkeypatch, MX)
    busy = ml.gate("w", 0, True, bounds={"max_workers": 6}, run_workers=6)
    assert "; 6 live workers in this run, --max-workers 6" in busy and "this run at --max-workers 6" in busy
@pytest.mark.usefixtures("_env")
def test_plain_over_limit_unbounded(monkeypatch):
    _patch(monkeypatch, {**MX, "pressure": "critical"})
    assert ml.gate("w", 0, True) is None
@pytest.mark.usefixtures("_env")
def test_implementer_yields_to_waiting_review(monkeypatch, live):
    _patch(monkeypatch, {**MX, "free": 32 * G})
    _waiter(live)
    busy = ml.gate("fleet spawn (implementer)", 0)
    assert "; a review spawn waits first: fleet spawn (package-reviewer)" in busy
    assert ml.gate("fleet spawn (package-reviewer)", 0, rank=0) is None
@pytest.mark.usefixtures("_env")
def test_review_waiter_registers_and_cleans(monkeypatch):
    it = iter([MX, {**MX, "free": 32 * G}])
    monkeypatch.setattr(ml, "measure", lambda *a, **k: dict(next(it)))
    f = ml.home() / "machine-wait" / f"{os.getpid()}.json"
    seen = []
    def sleep(_):
        d = json.loads(f.read_text())
        seen.append((d["pid"], d["rank"]))
    monkeypatch.setattr(ml.time, "sleep", sleep)
    assert ml.gate("fleet spawn (package-reviewer)", 30, rank=0, poll_s=0) is None
    assert seen == [(os.getpid(), 0)] and not f.exists()


# --- machine_load_560
G_machload560, M_machload560 = 1 << 30, 1 << 20
@pytest.fixture
def _env_machload560(monkeypatch):
    monkeypatch.delenv("SUPERLITE_MACHINE_LIMIT", raising=False)
    monkeypatch.delenv("SUPERLITE_MACHINE_FLOOR", raising=False)
@pytest.mark.usefixtures("_env_machload560")
def test_agent_trees_sum_process_trees():
    procs = [(10, 1, 1000, "/usr/local/bin/claude"), (11, 10, 500, "/bin/zsh"), (12, 11, 2000, "xcodebuild"),
             (20, 1, 300, "claude"), (21, 20, 100, "claude"), (30, 1, 999, "zsh")]
    assert ml._sums(procs, ml._roots(procs)) == [3500, 400]
@pytest.mark.usefixtures("_env_machload560")
def test_agent_trees_survive_cycles_and_unknown_parents():
    procs = [(5, 6, 10, "claude"), (6, 5, 20, "zsh"), (7, 99, 30, "codex"), (0, 0, 5, "kernel_task")]
    assert sorted(ml._sums(procs, ml._roots(procs))) == [30, 30]
@pytest.mark.usefixtures("_env_machload560")
def test_darwin_memory_parse():
    assert ml._darwin(f"{64 * G_machload560}\n81\n1\n") == {"total": 64 * G_machload560, "free": 64 * G_machload560 * 81 // 100, "pressure": "normal", "swap_total": None, "swap_used": None, "compressed": None}
    assert ml._darwin(f"{64 * G_machload560}\n9\n2\n")["pressure"] == "warn"
    assert ml._darwin(f"{64 * G_machload560}\n9\n4\n")["pressure"] == "critical"
    assert ml._darwin("garbage") is None
@pytest.mark.usefixtures("_env_machload560")
def test_linux_memory_parse():
    meminfo = "MemTotal:       16384000 kB\nMemFree:  100 kB\nMemAvailable:    8192000 kB\n"
    psi = "some avg10=0.50 avg60=0.10 avg300=0.00 total=1\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=0\n"
    assert ml._linux(meminfo, psi) == {"total": 16384000 * 1024, "free": 8192000 * 1024, "pressure": "normal", "swap_total": None, "swap_used": None, "compressed": None}
    assert ml._linux(meminfo, psi.replace("some avg10=0.50", "some avg10=12.00"))["pressure"] == "warn"
    assert ml._linux(meminfo, psi.replace("full avg10=0.00", "full avg10=10.00"))["pressure"] == "critical"
    assert ml._linux(meminfo, "")["pressure"] == "normal"
    assert ml._linux("MemTotal: 1 kB\n", "") is None
@pytest.mark.usefixtures("_env_machload560")
def test_other_agent_clis_are_agents():
    procs = [(10, 1, 100, "/opt/bin/gemini"), (20, 1, 200, "opencode"), (30, 1, 300, "cursor-agent"), (40, 1, 400, "node")]
    assert ml._sums(procs, ml._roots(procs)) == [100, 200, 300]
@pytest.mark.usefixtures("_env_machload560")
def test_linux_full_below_ten_is_not_critical():
    meminfo = "MemTotal:       16384000 kB\nMemFree:  100 kB\nMemAvailable:    8192000 kB\n"
    psi = "some avg10=0.00 avg60=0 avg300=0 total=0\nfull avg10=7.50 avg60=0 avg300=0 total=0\n"
    assert ml._linux(meminfo, psi)["pressure"] == "normal"
@pytest.mark.usefixtures("_env_machload560")
def test_floor_and_limit_sources(monkeypatch):
    assert ml.floor() == (15.0, "default") and ml.limit() == (0, "default")
    f = ml.home() / "machine.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"limit": 16, "floor": 20}))
    assert ml.limit() == (16, str(f)) and ml.floor() == (20.0, str(f))
    monkeypatch.setenv("SUPERLITE_MACHINE_LIMIT", "4")
    monkeypatch.setenv("SUPERLITE_MACHINE_FLOOR", "10")
    assert ml.limit() == (4, "SUPERLITE_MACHINE_LIMIT") and ml.floor() == (10.0, "SUPERLITE_MACHINE_FLOOR")
@pytest.mark.usefixtures("_env_machload560")
def test_measure_mean_and_default():
    mem = {"total": 64 * G_machload560, "free": 52 * G_machload560, "pressure": "normal"}
    m = ml.measure(procs=[(10, 1, 600 * M_machload560, "claude"), (20, 1, 800 * M_machload560, "claude")], mem=mem)
    assert m == {"agents": 2, "each": 700 * M_machload560, "total": 64 * G_machload560, "free": 52 * G_machload560, "pressure": "normal", "other": None,
                 "swap_total": None, "swap_used": None, "compressed": None}
    m0 = ml.measure(procs=[], mem=mem)
    assert m0["agents"] == 0 and m0["each"] == G_machload560
@pytest.mark.usefixtures("_env_machload560")
def test_xcodebuild_not_counted():
    procs = [(10, 1, 600 * M_machload560, "claude")] + [(100 + i, 1, 2 * G_machload560, "/usr/bin/xcodebuild") for i in range(5)]
    m = ml.measure(procs=procs, mem={"total": 64 * G_machload560, "free": 40 * G_machload560, "pressure": "normal"})
    assert m["agents"] == 1 and m["each"] == 600 * M_machload560
@pytest.mark.usefixtures("_env_machload560")
def test_describe():
    m = {"agents": 23, "each": 750 * M_machload560, "total": 64 * G_machload560, "free": 7 * G_machload560, "pressure": "normal"}
    assert ml.describe(m, 15) == "memory 10% free, floor 15% (23 agents, about 0.7 GB each)"
    assert ml.describe({**m, "pressure": "warn"}, 15) == "memory pressure warn, 10% free, floor 15% (23 agents, about 0.7 GB each)"
    assert ml.describe({**m, "agents": 1}, 15) == "memory 10% free, floor 15% (1 agent, about 0.7 GB each)"
    assert ml.describe({**m, "agents": 0, "each": G_machload560}, 15) == "memory 10% free, floor 15% (no agents, 1.0 GB assumed)"
    assert ml.describe({**m, "total": None, "free": None, "pressure": None}, 15) == "memory unknown (23 agents, about 0.7 GB each)"
@pytest.mark.usefixtures("_env_machload560")
def test_room():
    m = {"agents": 15, "each": 600 * M_machload560, "total": 64 * G_machload560, "free": 52 * G_machload560, "pressure": "normal"}
    assert ml.room(m, 15, 0) is True
    assert ml.room({**m, "free": 10 * G_machload560}, 15, 0) is False
    assert ml.room({**m, "free": 11 * G_machload560}, 15, 0) is True
    assert ml.room({**m, "pressure": "warn"}, 15, 0) is True  # #916: warn alone refuses nothing
    assert ml.room({**m, "pressure": "critical"}, 15, 0) is False
    assert ml.room(m, 15, 16) is True
    assert ml.room({**m, "agents": 16}, 15, 16) is False
    assert ml.room({**m, "free": 1 * G_machload560, "pressure": "critical"}, 0, 0) is True
    assert ml.room({**m, "total": None, "free": None, "pressure": None}, 15, 0) is True
def _measures(monkeypatch, frees):
    it = iter(frees)
    monkeypatch.setattr(ml, "measure", lambda *a, **k: {"agents": 23, "each": 750 * M_machload560, "total": 64 * G_machload560, "free": next(it), "pressure": "normal"})
@pytest.mark.usefixtures("_env_machload560")
def test_gate_busy_line(monkeypatch):
    _measures(monkeypatch, [7 * G_machload560])
    assert ml.gate("backlog start B7", 0) == ("machine busy after 0 s: memory 10% free, floor 15%, pressure normal (23 agents, about 0.7 GB each); "
                                                 "gave up after 1 check in 0 s: free memory under the floor; room comes when agents end (23 running)")
@pytest.mark.usefixtures("_env_machload560")
def test_gate_waits_then_starts(monkeypatch, capsys):
    _measures(monkeypatch, [7 * G_machload560, 7 * G_machload560, 40 * G_machload560])
    assert ml.gate("fleet spawn (fixer)", 30, poll_s=0) is None
    err = capsys.readouterr().err
    assert [x for x in err.splitlines() if x.startswith("machine busy:")] == [
        "machine busy: memory 10% free, floor 15%, pressure normal (23 agents, about 0.7 GB each); waiting up to 30 s for fleet spawn (fixer)"]
    assert err.count("machine has room after") == 1 and "starting fleet spawn (fixer)" in err
@pytest.mark.usefixtures("_env_machload560")
def test_gate_count_cap_names_source(monkeypatch):
    monkeypatch.setenv("SUPERLITE_MACHINE_LIMIT", "16")
    monkeypatch.setattr(ml, "measure", lambda *a, **k: {"agents": 16, "each": 600 * M_machload560, "total": 64 * G_machload560, "free": 52 * G_machload560, "pressure": "normal"})
    assert ml.gate("x", 0) == (
        "machine busy after 0 s: memory pressure normal (16 agents, about 0.6 GB each); 16 agents of limit 16 from SUPERLITE_MACHINE_LIMIT; "
        "gave up after 1 check in 0 s: agent count at the limit; room comes when agents end (16 running)")
@pytest.mark.usefixtures("_env_machload560")
def test_gate_over_limit(monkeypatch, capsys):
    _measures(monkeypatch, [1 * G_machload560])
    assert ml.gate("x", 0, over=True) is None
    assert "machine limit overridden (--over-limit): memory 1% free" in capsys.readouterr().err
@pytest.mark.usefixtures("_env_machload560")
def test_gate_off_measures_nothing(monkeypatch):
    monkeypatch.setenv("SUPERLITE_MACHINE_FLOOR", "0")
    monkeypatch.setenv("SUPERLITE_MACHINE_LIMIT", "0")
    monkeypatch.setattr(ml, "measure", lambda *a, **k: pytest.fail("no measurement when both checks are off"))
    assert ml.gate("x", 0) is None and ml.enabled() is False
@pytest.mark.usefixtures("_env_machload560")
def test_snapshot_text(monkeypatch):
    monkeypatch.setattr(ml, "measure", lambda *a, **k: {"agents": 15, "each": 600 * M_machload560, "total": 64 * G_machload560, "free": 52 * G_machload560, "pressure": "normal"})
    assert ml.snapshot_text() == "machine: memory 81% free, floor 15% (15 agents, about 0.6 GB each); no count cap"
    monkeypatch.setenv("SUPERLITE_MACHINE_LIMIT", "16")
    assert ml.snapshot_text() == "machine: memory 81% free, floor 15% (15 agents, about 0.6 GB each); 15 agents of limit 16 from SUPERLITE_MACHINE_LIMIT"
@pytest.mark.usefixtures("_env_machload560")
def test_ps_survives_non_utf8_names(monkeypatch):
    out = b"10 1 2048 /bin/\xff\xfeclaude\n11 1 1024 codex\n"
    real = ml.subprocess.run
    def fake(cmd, **kw):
        return real([sys.executable, "-c", "import sys; sys.stdout.buffer.write(%r)" % out], **kw)
    monkeypatch.setattr(ml.subprocess, "run", fake)
    procs = ml._ps()
    assert [p[0] for p in procs] == [10, 11]
@pytest.mark.usefixtures("_env_machload560")
def test_negative_limit_is_no_cap():
    f = ml.home() / "machine.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"limit": -1}))
    assert ml.limit()[0] == 0
@pytest.mark.usefixtures("_env_machload560")
def test_node_script_agent_is_named():
    procs = [(10, 1, 500, "node"), (11, 10, 100, "/bin/zsh"), (20, 1, 300, "node")]
    got = ml._named(procs, {10: "node /opt/homebrew/bin/gemini --yolo", 20: "node /srv/app/server.js"})
    assert got == [(10, 1, 500, "gemini"), (11, 10, 100, "/bin/zsh"), (20, 1, 300, "node")]
    assert ml._sums(got, ml._roots(got)) == [600]
@pytest.mark.usefixtures("_env_machload560")
def test_bun_script_with_extension():
    got = ml._named([(5, 1, 100, "/usr/local/bin/bun")], {5: "bun /usr/local/lib/pi.js"})
    assert got == [(5, 1, 100, "pi")]
@pytest.mark.usefixtures("_env_machload560")
def test_process_title_agent_is_named():
    assert ml._named([(5, 1, 100, "node")], {5: "claude"}) == [(5, 1, 100, "claude")]


# --- machine_load_figures_902
G_machload902, M_machload902 = 1 << 30, 1 << 20
MX_machload902 = {"agents": 9, "each": 400 * M_machload902, "total": 64 * G_machload902, "free": 9 * G_machload902, "pressure": "warn", "swap_total": 2 * G_machload902,
      "swap_used": 3 * G_machload902 // 2, "compressed": G_machload902, "other": ("bigd", 20 * G_machload902)}
TAIL = "swap 1.5 of 2.0 GB used (0.5 GB free), compressor 1.0 GB (9 agents, about 0.4 GB each); largest non-agent process bigd 20.0 GB"
@pytest.fixture
def _env_machload902(monkeypatch):
    monkeypatch.delenv("SUPERLITE_MACHINE_LIMIT", raising=False)
    monkeypatch.delenv("SUPERLITE_MACHINE_FLOOR", raising=False)
@pytest.mark.usefixtures("_env_machload902")
def test_darwin_parses_swap_and_compressor():
    sysctl = "68719476736\n52\n2\ntotal = 2048.00M  used = 1536.00M  free = 512.00M  (encrypted)\n"
    vm = "Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 100.\nPages occupied by compressor: 65536.\n"
    assert ml._darwin(sysctl, vm) == {"total": 68719476736, "free": 35734127902, "pressure": "warn", "swap_total": 2147483648,
                                      "swap_used": 1610612736, "compressed": 1073741824}
    got = ml._darwin(sysctl.replace("2048.00M", "2.00G").replace("1536.00M", "1.50G"), vm)
    assert got["swap_total"] == 2147483648 and got["swap_used"] == 1610612736
@pytest.mark.usefixtures("_env_machload902")
def test_darwin_without_swap_line():
    assert ml._darwin("68719476736 52 2") == {"total": 68719476736, "free": 35734127902, "pressure": "warn",
                                              "swap_total": None, "swap_used": None, "compressed": None}
@pytest.mark.usefixtures("_env_machload902")
def test_linux_swap():
    meminfo = "MemTotal: 16384000 kB\nMemAvailable: 8192000 kB\nSwapTotal: 2097152 kB\nSwapFree: 524288 kB\n"
    got = ml._linux(meminfo, "")
    assert (got["swap_total"], got["swap_used"], got["compressed"]) == (2147483648, 1610612736, None)
    got = ml._linux("MemTotal: 16384000 kB\nMemAvailable: 8192000 kB\n", "")
    assert (got["swap_total"], got["swap_used"]) == (None, None)
@pytest.mark.usefixtures("_env_machload902")
def test_measure_passes_swap_figures(monkeypatch):
    mem = {"total": 64 * G_machload902, "free": 32 * G_machload902, "pressure": "warn", "swap_total": 2 * G_machload902, "swap_used": G_machload902, "compressed": 5}
    m = ml.measure(procs=[], mem=mem)
    assert (m["swap_total"], m["swap_used"], m["compressed"]) == (2 * G_machload902, G_machload902, 5)
    monkeypatch.setattr(ml, "memory", lambda: None)
    m = ml.measure(procs=[], mem=None)
    assert (m["swap_total"], m["swap_used"], m["compressed"]) == (None, None, None)
@pytest.mark.usefixtures("_env_machload902")
def test_figures_examples():
    assert ml.figures({"pressure": "warn", "swap_total": 2147483648, "swap_used": 1610612736, "compressed": 1073741824}) == \
        "pressure warn, swap 1.5 of 2.0 GB used (0.5 GB free), compressor 1.0 GB"
    assert ml.figures({"pressure": "normal", "swap_total": 0, "swap_used": 0, "compressed": None}) == "pressure normal, no swap in use"
    assert ml.figures({"pressure": None}) == "pressure unknown"
@pytest.mark.usefixtures("_env_machload902")
def test_cause_examples():
    assert ml.cause(MX_machload902, 15, 0) == "floor"
    assert ml.cause({**MX_machload902, "free": 32 * G_machload902, "pressure": "critical"}, 15, 0) == "critical"
    assert ml.cause({**MX_machload902, "free": 32 * G_machload902}, 15, 8) == "count"
    assert ml.cause({**MX_machload902, "free": 32 * G_machload902}, 15, 0) is None
@pytest.mark.usefixtures("_env_machload902")
def test_refusal_examples():
    assert ml.refusal(MX_machload902, 15, 0, "default", "floor") == f"memory 14% free, floor 15%, pressure warn, {TAIL}"
    assert ml.refusal({**MX_machload902, "free": 32 * G_machload902, "pressure": "critical"}, 15, 0, "default", "critical") == f"memory pressure critical, {TAIL}"
    assert ml.refusal({**MX_machload902, "free": 32 * G_machload902}, 15, 8, "SUPERLITE_MACHINE_LIMIT", "count") == \
        "memory pressure warn, swap 1.5 of 2.0 GB used (0.5 GB free), compressor 1.0 GB (9 agents, about 0.4 GB each); " \
        "9 agents of limit 8 from SUPERLITE_MACHINE_LIMIT; largest non-agent process bigd 20.0 GB"
@pytest.mark.usefixtures("_env_machload902")
def test_refusal_has_no_percent_unless_floor():
    assert "% free" not in ml.refusal({**MX_machload902, "free": 32 * G_machload902, "pressure": "critical"}, 15, 0, "default", "critical")
    assert "% free" not in ml.refusal({**MX_machload902, "free": 32 * G_machload902}, 15, 8, "x", "count")
    assert "% free" in ml.refusal(MX_machload902, 15, 0, "default", "floor")
@pytest.mark.usefixtures("_env_machload902")
def test_gave_up_examples():
    assert ml.gave_up(["critical"] * 3, 240, MX_machload902) == \
        "gave up after 3 checks in 240 s: pressure critical at every check; room comes when agents end (9 running) or when bigd (20.0 GB) ends"
    assert ml.gave_up(["floor", "critical"], 10, {**MX_machload902, "other": None, "agents": 2}) == \
        "gave up after 2 checks in 10 s: free memory under the floor at 1, pressure critical at 1; room comes when agents end (2 running)"
    assert ml.gave_up(["floor"], 0, {**MX_machload902, "agents": 0}) == \
        "gave up after 1 check in 0 s: free memory under the floor; room comes when bigd (20.0 GB) ends"
    assert ml.gave_up(["count"], 0, {**MX_machload902, "agents": 0, "other": None}).endswith("agent count at the limit; room comes when memory frees up")
@pytest.mark.usefixtures("_env_machload902")
def test_gate_final_line_says_why(monkeypatch):
    m = {**MX_machload902, "free": 32 * G_machload902, "pressure": "critical"}
    monkeypatch.setattr(ml, "measure", lambda *a, **k: dict(m))
    assert ml.gate("x", 0) == "machine busy after 0 s: " + ml.refusal(m, 15, 0, "default", "critical") + "; " + ml.gave_up(["critical"], 0, m)
@pytest.mark.usefixtures("_env_machload902")
def test_describe_adds_swap_and_compressor_only_when_known():
    assert ml.describe(MX_machload902, 15) == "memory pressure warn, 14% free, floor 15%, swap 1.5 of 2.0 GB used (0.5 GB free), compressor 1.0 GB (9 agents, about 0.4 GB each)"
@pytest.mark.usefixtures("_env_machload902")
def test_workers_cause_clears_when_callable_count_drops(monkeypatch):
    monkeypatch.setattr(ml, "measure", lambda *a, **k: dict(MX_machload902))
    counts = iter([6, 6, 5])
    sleeps = []
    monkeypatch.setattr(ml.time, "sleep", lambda s: sleeps.append(s))
    assert ml.gate("w", 100, True, poll_s=1, bounds={"max_workers": 6}, run_workers=lambda: next(counts)) is None
    assert len(sleeps) == 2
@pytest.mark.usefixtures("_env_machload902")
def test_workers_callable_that_raises_counts_as_unknown(monkeypatch):
    monkeypatch.setattr(ml, "measure", lambda *a, **k: dict(MX_machload902))
    def boom():
        raise OSError("gone")
    assert ml.gate("w", 0, True, bounds={"max_workers": 6}, run_workers=boom) is None
@pytest.mark.usefixtures("_env_machload902")
def test_gave_up_workers_cause_names_run_workers_not_agents():
    text = ml.gave_up(["workers"], 0, MX_machload902, {"max_workers": 6}, 6)
    assert text.endswith("room comes when workers of this run end (6 live, --max-workers 6)")
    assert "agents end" not in text
@pytest.mark.usefixtures("_env_machload902")
def test_gave_up_review_cause_names_the_waiting_review_spawn():
    text = ml.gave_up(["review"], 0, MX_machload902, None, None, "fleet spawn (package-reviewer)")
    assert text.endswith("room comes when the waiting review spawn (fleet spawn (package-reviewer)) starts or gives up")
    assert "agents end" not in text and "bigd" not in text
    mixed = ml.gave_up(["review", "critical"], 0, MX_machload902, None, None, "fleet spawn (package-reviewer)")
    assert "agents end (9 running)" in mixed


# --- machine_load_warn_916
G_machload916, M_machload916 = 1 << 30, 1 << 20
HALF_FREE = {"agents": 9, "each": 400 * M_machload916, "total": 64 * G_machload916, "free": 32 * G_machload916, "pressure": "warn"}  # the 15 Nov run
@pytest.fixture
def _env_machload916(monkeypatch):
    monkeypatch.delenv("SUPERLITE_MACHINE_LIMIT", raising=False)
    monkeypatch.delenv("SUPERLITE_MACHINE_FLOOR", raising=False)
@pytest.mark.usefixtures("_env_machload916")
def test_warn_with_half_the_memory_free_has_room():
    assert ml.room(HALF_FREE, 15, 0) is True
@pytest.mark.usefixtures("_env_machload916")
def test_critical_still_refuses():
    assert ml.room({**HALF_FREE, "pressure": "critical"}, 15, 0) is False
@pytest.mark.usefixtures("_env_machload916")
def test_warn_below_the_floor_still_refuses():
    assert ml.room({**HALF_FREE, "free": 9 * G_machload916}, 15, 0) is False
@pytest.mark.usefixtures("_env_machload916")
def test_gate_goes_ahead_on_warn_with_half_free(monkeypatch):
    monkeypatch.setattr(ml, "measure", lambda *a, **k: dict(HALF_FREE))
    monkeypatch.setattr(ml.time, "sleep", lambda s: pytest.fail("gate waited on warn with half the memory free"))
    assert ml.gate("fleet spawn (implementer)", 100) is None
@pytest.mark.usefixtures("_env_machload916")
def test_measure_names_the_largest_process_outside_the_agent_trees():
    procs = [(10, 1, 400 * M_machload916, "claude"), (11, 10, 3 * G_machload916, "xcodebuild"), (20, 1, 20 * G_machload916, "/usr/libexec/bigd"), (30, 1, 2 * G_machload916, "zsh")]
    assert ml.measure(procs=procs, mem={"total": 64 * G_machload916, "free": 32 * G_machload916, "pressure": "warn"})["other"] == ("bigd", 20 * G_machload916)
@pytest.mark.usefixtures("_env_machload916")
def test_busy_line_names_the_largest_non_agent_process(monkeypatch):
    low = {**HALF_FREE, "free": 9 * G_machload916, "other": ("bigd", 20 * G_machload916)}
    monkeypatch.setattr(ml, "measure", lambda *a, **k: dict(low))
    busy = ml.gate("fleet spawn (implementer)", 0)
    assert busy == ("machine busy after 0 s: memory 14% free, floor 15%, pressure warn (9 agents, about 0.4 GB each); "
                    "largest non-agent process bigd 20.0 GB; gave up after 1 check in 0 s: free memory under the floor; "
                    "room comes when agents end (9 running) or when bigd (20.0 GB) ends")


# --- no_popup_windows
SCRIPTS_nopopu = ROOT / "skills" / "subagent-driven-development" / "scripts"
def test_no_spawn_site_uses_detached_process():
    # DETACHED_PROCESS makes CREATE_NO_WINDOW ignored, so every console child opens a visible window.
    bad = []
    files = list((ROOT / "skills").rglob("*.py")) + list((ROOT / "bench").glob("*.py"))
    for f in files:
        if f.name == Path(__file__).name:
            continue
        text = chr(10).join(ln.split("#", 1)[0] for ln in f.read_text(encoding="utf-8", errors="replace").splitlines())  # comments may name the flag
        if re.search(r"DETACHED_PROCESS|creationflags[^\n]*0x0*8\b|0x00000008", text):
            bad.append(f.name)
    assert not bad, bad
@pytest.mark.skipif(os.name != "nt", reason="Windows console behaviour")
def test_detached_helper_children_get_no_console_window(tmp_path):
    from superlite.core import proc as _pyrun
    out = tmp_path / "w.txt"
    child = (
        "import subprocess, sys;"
        "r = subprocess.run([sys.executable, '-c', "
        "'import ctypes; print(ctypes.windll.kernel32.GetConsoleWindow())'], capture_output=True, text=True);"
        f"open(r'{out}', 'w').write(r.stdout.strip())"
    )
    proc = _pyrun.spawn_detached([sys.executable, "-c", child], tmp_path / "log.txt")
    proc.wait(timeout=60)
    for _ in range(100):
        if out.exists() and out.read_text().strip():
            break
        time.sleep(0.1)
    assert out.read_text().strip() == "0"   # a grandchild console window handle of 0 means no window exists


# --- project_python
@pytest.fixture
def _no_virtual_env(monkeypatch):
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
def touch(base, rel):
    p = base / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("")
    return p
@pytest.mark.usefixtures("_no_virtual_env")
def test_root_venv_wins(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    other = tmp_path / "other"
    touch(root, ".venv/bin/python")
    touch(other, "bin/python")
    monkeypatch.setenv("VIRTUAL_ENV", str(other))
    assert _pyrun.project_python(root) == str(root / ".venv/bin/python")
@pytest.mark.usefixtures("_no_virtual_env")
def test_root_venv_windows_layout(tmp_path):
    touch(tmp_path, ".venv/Scripts/python.exe")
    assert _pyrun.project_python(tmp_path) == str(tmp_path / ".venv/Scripts/python.exe")
@pytest.mark.usefixtures("_no_virtual_env")
def test_virtual_env_used(tmp_path, monkeypatch):
    venv = tmp_path / "x" / "venv"
    touch(venv, "bin/python")
    monkeypatch.setenv("VIRTUAL_ENV", str(venv))
    root = tmp_path / "proj"
    root.mkdir()
    assert _pyrun.project_python(root) == str(venv / "bin/python")
@pytest.mark.usefixtures("_no_virtual_env")
def test_virtual_env_windows_layout(tmp_path, monkeypatch):
    venv = tmp_path / "venv"
    touch(venv, "Scripts/python.exe")
    monkeypatch.setenv("VIRTUAL_ENV", str(venv))
    assert _pyrun.project_python(tmp_path / "proj") == str(venv / "Scripts/python.exe")
@pytest.mark.usefixtures("_no_virtual_env")
def test_falls_back_to_sys_executable(tmp_path):
    assert _pyrun.project_python(tmp_path) == sys.executable
@pytest.mark.usefixtures("_no_virtual_env")
def test_missing_interpreter_file_ignored(tmp_path, monkeypatch):
    (tmp_path / ".venv" / "bin").mkdir(parents=True)
    venv = tmp_path / "venv"
    (venv / "bin").mkdir(parents=True)
    monkeypatch.setenv("VIRTUAL_ENV", str(venv))
    assert _pyrun.project_python(tmp_path) == sys.executable
@pytest.mark.usefixtures("_no_virtual_env")
def test_empty_virtual_env_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("VIRTUAL_ENV", "")
    assert _pyrun.project_python(tmp_path) == sys.executable
@pytest.mark.usefixtures("_no_virtual_env")
def test_root_may_be_str(tmp_path):
    touch(tmp_path, ".venv/bin/python")
    got = _pyrun.project_python(str(tmp_path))
    assert isinstance(got, str)
    assert got == str(tmp_path / ".venv/bin/python")
@pytest.mark.usefixtures("_no_virtual_env")
def test_interpreter_not_resolved(tmp_path):
    real = touch(tmp_path, "real/python")
    link = tmp_path / ".venv" / "bin" / "python"
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(real)
    except OSError:
        pytest.skip("symlinks unavailable")
    assert _pyrun.project_python(tmp_path) == str(link)


# --- project_python_1068
@pytest.fixture
def _no_virtual_env_projpyth1068(monkeypatch):
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
def linked_projpyth1068(main, wt, name, gitdir_text=None):
    """wt laid out as git writes a linked worktree of main (no git run): wt/.git names main/.git/worktrees/<name>."""
    gitdir = main / ".git" / "worktrees" / name
    gitdir.mkdir(parents=True, exist_ok=True)
    (gitdir / "commondir").write_text("../..\n")
    wt.mkdir(parents=True, exist_ok=True)
    (wt / ".git").write_text(f"gitdir: {gitdir_text or gitdir}\n")
    return wt
def same(a, b):
    return Path(a).resolve() == Path(b).resolve()
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
def test_lead_worktree_uses_main_checkout_venv(tmp_path):
    main = tmp_path / "main"
    py = touch(main, ".venv/bin/python")
    wt = linked_projpyth1068(main, main / ".claude" / "worktrees" / "b1", "b1")
    assert same(_pyrun.main_checkout(wt), main)
    assert same(_pyrun.project_python(wt), py)
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
def test_task_tree_inside_a_lead_worktree_uses_main_checkout_venv(tmp_path):
    main = tmp_path / "main"
    py = touch(main, ".venv/bin/python")
    wt = linked_projpyth1068(main, tmp_path / "wt", "wt")
    tree = linked_projpyth1068(main, wt / ".superlite" / "trees" / "T1", "T1")
    assert same(_pyrun.project_python(tree), py)
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
def test_relative_gitdir_is_read_from_the_folder_holding_dot_git(tmp_path):
    main = tmp_path / "main"
    py = touch(main, ".venv/bin/python")
    wt = linked_projpyth1068(main, tmp_path / "wt", "wt", gitdir_text="../main/.git/worktrees/wt")
    assert same(_pyrun.project_python(wt), py)
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
def test_own_venv_wins_over_main_checkout_venv(tmp_path):
    main = tmp_path / "main"
    touch(main, ".venv/bin/python")
    wt = linked_projpyth1068(main, tmp_path / "wt", "wt")
    own = touch(wt, ".venv/bin/python")
    assert _pyrun.project_python(wt) == str(own)
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
def test_main_checkout_venv_wins_over_virtual_env(tmp_path, monkeypatch):
    main = tmp_path / "main"
    py = touch(main, ".venv/bin/python")
    other = tmp_path / "other"
    touch(other, "bin/python")
    monkeypatch.setenv("VIRTUAL_ENV", str(other))
    wt = linked_projpyth1068(main, tmp_path / "wt", "wt")
    assert same(_pyrun.project_python(wt), py)
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
def test_main_checkout_without_venv_falls_through_to_virtual_env(tmp_path, monkeypatch):
    main = tmp_path / "main"
    (main / ".git").mkdir(parents=True)
    venv = tmp_path / "venv"
    vpy = touch(venv, "bin/python")
    monkeypatch.setenv("VIRTUAL_ENV", str(venv))
    wt = linked_projpyth1068(main, tmp_path / "wt", "wt")
    assert _pyrun.project_python(wt) == str(vpy)
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
def test_main_checkout_itself_and_a_subfolder(tmp_path):
    main = tmp_path / "main"
    (main / ".git").mkdir(parents=True)
    sub = main / "pkg"
    sub.mkdir()
    assert same(_pyrun.main_checkout(main), main)
    assert same(_pyrun.main_checkout(sub), main)
    assert _pyrun.project_python(main) == sys.executable
    py = touch(main, ".venv/bin/python")
    assert same(_pyrun.project_python(sub), py)
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
@pytest.mark.parametrize("dot_git", ["gitdir: {missing}\n", "not a gitdir line\n", "gitdir: {nocommon}\n"])
def test_unreadable_worktree_link_gives_no_main_checkout(tmp_path, dot_git):
    nocommon = tmp_path / "modules" / "sub"  # a submodule's gitdir: no commondir file
    nocommon.mkdir(parents=True)
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(dot_git.format(missing=tmp_path / "gone", nocommon=nocommon))
    assert _pyrun.main_checkout(wt) is None
    assert _pyrun.project_python(wt) == sys.executable
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
def test_bare_common_dir_gives_no_main_checkout(tmp_path):
    bare = tmp_path / "repo.git"
    gitdir = bare / "worktrees" / "wt"
    gitdir.mkdir(parents=True)
    (gitdir / "commondir").write_text("../..\n")
    touch(tmp_path, ".venv/bin/python")  # beside the bare repo: never used
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {gitdir}\n")
    assert _pyrun.main_checkout(wt) is None
    assert _pyrun.project_python(wt) == sys.executable
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_real_git_worktree(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    def git(*args):
        subprocess.run(["git", *args], cwd=main, check=True, capture_output=True, env=env)
    git("init", "-q")
    git("-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "base")
    git("worktree", "add", "-q", "--detach", str(tmp_path / "wt"))
    py = touch(main, ".venv/bin/python")
    assert same(_pyrun.main_checkout(tmp_path / "wt"), main)
    assert same(_pyrun.project_python(tmp_path / "wt"), py)
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
def test_project_cmd_is_the_found_interpreter(tmp_path, monkeypatch):
    py = touch(tmp_path, ".venv/bin/python")
    touch(tmp_path, "uv.lock")
    touch(tmp_path, "pyproject.toml")
    monkeypatch.setattr(_pyrun.shutil, "which", lambda name: "/opt/bin/uv")
    assert _pyrun.project_cmd(tmp_path) == [str(py)]
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
def test_project_cmd_uv_run_for_a_uv_project_without_venv(tmp_path, monkeypatch):
    touch(tmp_path, "uv.lock")
    touch(tmp_path, "pyproject.toml")
    monkeypatch.setattr(_pyrun.shutil, "which", lambda name: "/opt/bin/uv" if name == "uv" else None)
    assert _pyrun.project_cmd(tmp_path) == ["/opt/bin/uv", "run", "--frozen", "--project", str(tmp_path), "python"]
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
@pytest.mark.parametrize("files,uv", [(["uv.lock", "pyproject.toml"], None),
                                      (["pyproject.toml"], "/opt/bin/uv"),
                                      (["uv.lock"], "/opt/bin/uv")])
def test_project_cmd_without_uv_or_lock_is_our_interpreter(tmp_path, monkeypatch, files, uv):
    for f in files:
        touch(tmp_path, f)
    monkeypatch.setattr(_pyrun.shutil, "which", lambda name: uv)
    assert _pyrun.project_cmd(tmp_path) == [sys.executable]
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
def test_project_cmd_reads_project_python_through_the_module(tmp_path, monkeypatch):
    """The seam test_project_python_callers.py patches: project_cmd calls the module's project_python."""
    monkeypatch.setattr(_pyrun, "project_python", lambda root: "/x/venv/bin/python")
    assert _pyrun.project_cmd(tmp_path) == ["/x/venv/bin/python"]
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
def test_project_cmd_keeps_a_found_interpreter_that_is_our_own(tmp_path, monkeypatch):
    """Review: a session run inside the project's venv finds sys.executable itself; that is found, not the fallback, so no uv run."""
    py = touch(tmp_path, ".venv/bin/python")
    touch(tmp_path, "uv.lock")
    touch(tmp_path, "pyproject.toml")
    monkeypatch.setattr(_pyrun.sys, "executable", str(py))
    monkeypatch.setattr(_pyrun.shutil, "which", lambda name: "/opt/bin/uv")
    assert _pyrun.project_cmd(tmp_path) == [str(py)]
@pytest.mark.usefixtures("_no_virtual_env_projpyth1068")
def test_undecodable_worktree_link_gives_no_main_checkout(tmp_path):
    """Review: a .git file that is not utf-8 is an unreadable link, not a traceback."""
    (tmp_path / ".git").write_bytes(b"\xff\xfe\x00gitdir: x")
    assert _pyrun.main_checkout(tmp_path) is None


# --- pyrun_uv_env_1120
CMD = "uv run --no-project --with pytest python -m pytest a.py -q"
@pytest.fixture
def _no_virtual_env_pyruuv1120(monkeypatch):
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
def uv_project(root):
    touch(root, "uv.lock")
    touch(root, "pyproject.toml")
@pytest.mark.usefixtures("_no_virtual_env_pyruuv1120")
def test_rewrite_when_no_env(tmp_path):
    root = tmp_path / "t"
    uv_project(root)
    out = _pyrun.uv_project_env(CMD, root, root, {})
    assert out == (
        f"uv run --frozen --project {root} --with pytest python -m pytest a.py -q",
        {},
        f"uv run --no-project finds no environment from {root}; running in the project's environment: uv run --frozen --project {root} (#1120)",
    )
@pytest.mark.usefixtures("_no_virtual_env_pyruuv1120")
def test_root_with_space_is_quoted(tmp_path):
    root = tmp_path / "t x"
    uv_project(root)
    cmd, _, _ = _pyrun.uv_project_env(CMD, root, root, {})
    assert f"--project '{root}' --with" in cmd
@pytest.mark.usefixtures("_no_virtual_env_pyruuv1120")
def test_virtual_env_set_leaves_command(tmp_path):
    root = tmp_path / "t"
    uv_project(root)
    assert _pyrun.uv_project_env(CMD, root, root, {"VIRTUAL_ENV": "/v"}) == (CMD, {}, "")
@pytest.mark.usefixtures("_no_virtual_env_pyruuv1120")
def test_parent_venv_runs_project_env(tmp_path):
    touch(tmp_path / "m", ".venv/bin/python")
    wt = tmp_path / "m" / "wt"
    uv_project(wt)
    cmd, env, note = _pyrun.uv_project_env(CMD, wt, wt, {})
    assert cmd == f"uv run --frozen --project {wt} --with pytest python -m pytest a.py -q"
    assert env == {}
    assert note.endswith("(#1133)")
@pytest.mark.usefixtures("_no_virtual_env_pyruuv1120")
def test_main_checkout_venv_exported(tmp_path):
    main = tmp_path.resolve() / "main"
    touch(main, ".venv/bin/python")
    gitdir = main / ".git" / "worktrees" / "wt"
    gitdir.mkdir(parents=True)
    (gitdir / "commondir").write_text("../..\n")
    wt = tmp_path.resolve() / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {gitdir}\n")
    cmd, env, note = _pyrun.uv_project_env(CMD, wt, wt, {})
    assert cmd == CMD
    assert env == {"VIRTUAL_ENV": str(main / ".venv")}
    assert note == (f"uv run --no-project finds no environment from {wt}; using the project's environment {main / '.venv'} (VIRTUAL_ENV), "
                    f"the main checkout's, outside {wt}; {wt} has no uv.lock for an environment of its own, so the tests may import that folder's package, not {wt}'s (#1140)")
@pytest.mark.usefixtures("_no_virtual_env_pyruuv1120")
def test_no_lock_no_venv_note_only(tmp_path):
    root = tmp_path / "t"
    root.mkdir()
    assert _pyrun.uv_project_env(CMD, root, root, {}) == (
        CMD,
        {},
        f"uv run --no-project finds no environment from {root} and {root} has no uv.lock; the project's own package may not import (#1120)",
    )
@pytest.mark.usefixtures("_no_virtual_env_pyruuv1120")
def test_not_no_project_untouched(tmp_path):
    cmd = "uv run --group dev python -m pytest a.py"
    assert _pyrun.uv_project_env(cmd, tmp_path, tmp_path, {}) == (cmd, {}, "")
@pytest.mark.usefixtures("_no_virtual_env_pyruuv1120")
def test_no_project_after_program_untouched(tmp_path):
    cmd = "uv run python -m pytest --no-project"
    assert _pyrun.uv_project_env(cmd, tmp_path, tmp_path, {}) == (cmd, {}, "")
@pytest.mark.usefixtures("_no_virtual_env_pyruuv1120")
def test_env_prefix_and_path_uv(tmp_path):
    uv_project(tmp_path)
    cmd, _, note = _pyrun.uv_project_env("A=1 /opt/bin/uv run --no-project python x.py", tmp_path, tmp_path, {})
    assert cmd == f"A=1 /opt/bin/uv run --frozen --project {tmp_path} python x.py"
    assert note
@pytest.mark.usefixtures("_no_virtual_env_pyruuv1120")
def test_unparsable_untouched(tmp_path):
    cmd = "uv run --no-project python 'x.py"
    assert _pyrun.uv_project_env(cmd, tmp_path, tmp_path, {}) == (cmd, {}, "")
@pytest.mark.usefixtures("_no_virtual_env_pyruuv1120")
@pytest.mark.parametrize("cmd", [
    "uv run --with pytest --no-project python -m pytest a.py -q",
    "uv run --python python3.12 --no-project pytest a.py",
    "uv run --with=pytest --no-project pytest a.py",
])
def test_value_option_before_no_project_rewritten(tmp_path, cmd):
    root = tmp_path / "t"
    uv_project(root)
    out, _, _ = _pyrun.uv_project_env(cmd, root, root, {})
    assert "--frozen --project" in out and "--no-project" not in out


# --- pyrun_worktree_env_1140
UV = "/opt/bin/uv"
@pytest.fixture
def _no_virtual_env_pyruwork1140(monkeypatch):
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
@pytest.fixture
def uv_on_path(monkeypatch):
    monkeypatch.setattr(_pyrun.shutil, "which", lambda name: UV if name == "uv" else None)
def touch_pyruwork1140(base, rel, text=""):
    p = base / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p
def linked_pyruwork1140(main, wt, name):
    """wt laid out as git writes a linked worktree of main (no git run)."""
    gitdir = main / ".git" / "worktrees" / name
    gitdir.mkdir(parents=True, exist_ok=True)
    (gitdir / "commondir").write_text("../..\n")
    wt.mkdir(parents=True, exist_ok=True)
    (wt / ".git").write_text(f"gitdir: {gitdir}\n")
    return wt
def uv_project_pyruwork1140(root):
    touch_pyruwork1140(root, "uv.lock")
    touch_pyruwork1140(root, "pyproject.toml", "[project]\nname = 'where1140'\n")
def nested(tmp_path):
    main = tmp_path.resolve() / "main"
    py = touch_pyruwork1140(main, ".venv/bin/python")
    return main, py, linked_pyruwork1140(main, main / ".claude" / "worktrees" / "wt", "wt")
def base(main, root):
    return f"{main / '.venv'} is the main checkout's environment, outside {root}"
@pytest.mark.usefixtures("_no_virtual_env_pyruwork1140")
def test_uv_worktree_runs_its_own_env(tmp_path, uv_on_path):
    main, py, wt = nested(tmp_path)
    uv_project_pyruwork1140(wt)
    argv = [UV, "run", "--frozen", "--project", str(wt), "python"]
    assert _pyrun.other_checkout_python(wt) == str(py)
    assert _pyrun.project_env(wt) == (argv, f"{base(main, wt)}; running the import check in {wt}'s own environment: uv run --frozen --project {wt} (#1140)")
    assert _pyrun.project_cmd(wt) == argv
@pytest.mark.usefixtures("_no_virtual_env_pyruwork1140")
def test_task_tree_in_a_worktree_runs_its_own_env(tmp_path, uv_on_path):
    main, py, wt = nested(tmp_path)
    tree = linked_pyruwork1140(main, wt / ".superlite" / "trees" / "T1", "T1")
    uv_project_pyruwork1140(tree)
    assert _pyrun.project_cmd(tree) == [UV, "run", "--frozen", "--project", str(tree), "python"]
@pytest.mark.usefixtures("_no_virtual_env_pyruwork1140")
def test_worktree_without_lock_keeps_main_env_with_note(tmp_path, uv_on_path):
    main, py, wt = nested(tmp_path)
    touch_pyruwork1140(wt, "pyproject.toml")
    assert _pyrun.project_env(wt) == ([str(py)], f"{base(main, wt)}, and {wt} has no uv.lock for an environment of its own; the import check may import that folder's package, not {wt}'s (#1140)")
@pytest.mark.usefixtures("_no_virtual_env_pyruwork1140")
def test_uv_missing_keeps_main_env_with_note(tmp_path, monkeypatch):
    main, py, wt = nested(tmp_path)
    uv_project_pyruwork1140(wt)
    monkeypatch.setattr(_pyrun.shutil, "which", lambda name: None)
    assert _pyrun.project_env(wt) == ([str(py)], f"{base(main, wt)}, and uv is not on PATH for {wt}'s own environment; the import check may import that folder's package, not {wt}'s (#1140)")
@pytest.mark.usefixtures("_no_virtual_env_pyruwork1140")
def test_own_venv_has_no_note(tmp_path, uv_on_path):
    main, py, wt = nested(tmp_path)
    uv_project_pyruwork1140(wt)
    own = touch_pyruwork1140(wt, ".venv/bin/python")
    assert _pyrun.other_checkout_python(wt) is None
    assert _pyrun.project_env(wt) == ([str(own)], "")
@pytest.mark.usefixtures("_no_virtual_env_pyruwork1140")
def test_main_checkout_and_its_subfolder_keep_their_env(tmp_path, uv_on_path):
    main, py, wt = nested(tmp_path)
    sub = main / "pkg"
    uv_project_pyruwork1140(sub)
    uv_project_pyruwork1140(main)
    assert _pyrun.project_env(main) == ([str(py)], "")
    assert _pyrun.other_checkout_python(sub) is None
    assert _pyrun.project_env(sub) == ([str(py)], "")
@pytest.mark.usefixtures("_no_virtual_env_pyruwork1140")
def test_no_repository_gives_no_other_checkout(tmp_path):
    assert _pyrun.other_checkout_python(tmp_path / "nowhere") is None
@pytest.mark.usefixtures("_no_virtual_env_pyruwork1140")
def test_virtual_env_without_main_venv_is_unchanged(tmp_path, monkeypatch, uv_on_path):
    main = tmp_path.resolve() / "main"
    (main / ".git").mkdir(parents=True)
    wt = linked_pyruwork1140(main, tmp_path.resolve() / "wt", "wt")
    uv_project_pyruwork1140(wt)
    vpy = touch_pyruwork1140(tmp_path, "venv/bin/python")
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "venv"))
    assert _pyrun.project_env(wt) == ([str(vpy)], "")
@pytest.mark.usefixtures("_no_virtual_env_pyruwork1140")
def test_project_cmd_keeps_the_project_python_seam(tmp_path, monkeypatch):
    main, py, wt = nested(tmp_path)
    monkeypatch.setattr(_pyrun, "project_python", lambda root: "/x/venv/bin/python")
    assert _pyrun.project_env(wt) == (["/x/venv/bin/python"], "")
@pytest.mark.usefixtures("_no_virtual_env_pyruwork1140")
def test_export_of_the_main_checkout_venv_names_it(tmp_path):
    main = tmp_path.resolve() / "main"
    touch_pyruwork1140(main, ".venv/bin/python")
    wt = linked_pyruwork1140(main, tmp_path.resolve() / "wt", "wt")
    cmd, env, note = _pyrun.uv_project_env(CMD, wt, wt, {})
    assert (cmd, env) == (CMD, {"VIRTUAL_ENV": str(main / ".venv")})
    assert note == (f"uv run --no-project finds no environment from {wt}; using the project's environment {main / '.venv'} (VIRTUAL_ENV), "
                    f"the main checkout's, outside {wt}; {wt} has no uv.lock for an environment of its own, so the tests may import that folder's package, not {wt}'s (#1140)")
@pytest.mark.usefixtures("_no_virtual_env_pyruwork1140")
def test_export_of_the_root_own_venv_keeps_the_1120_note(tmp_path):
    root = tmp_path.resolve() / "proj"
    touch_pyruwork1140(root, ".venv/bin/python")
    cwd = tmp_path.resolve() / "elsewhere"
    cwd.mkdir()
    cmd, env, note = _pyrun.uv_project_env(CMD, root, cwd, {})
    assert env == {"VIRTUAL_ENV": str(root / ".venv")}
    assert note == f"uv run --no-project finds no environment from {cwd}; using the project's environment {root / '.venv'} (VIRTUAL_ENV) (#1120)"


# --- pyrun_worktree_env_1145
PROBE_RUN = SCRIPTS.parent / "probes" / "probe_run.py"
LIB = "packages/lib/src"
posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX venv layout and a shell-script uv")
class Stop(Exception):
    pass
@pytest.fixture
def _fresh(monkeypatch):
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    monkeypatch.delenv("UV_PROJECT_ENVIRONMENT", raising=False)
    monkeypatch.setattr(_pyrun, "_SYNCED", {})
    monkeypatch.setattr(_pyrun, "_NOTED", set())
def touch_pyruwork1145(base_pyruwork1145, rel, text=""):
    p = base_pyruwork1145 / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p
def linked_pyruwork1145(main, wt, name="wt"):
    """wt laid out as git writes a linked worktree of main (no git run)."""
    gitdir = main / ".git" / "worktrees" / name
    gitdir.mkdir(parents=True, exist_ok=True)
    (gitdir / "commondir").write_text("../..\n")
    wt.mkdir(parents=True, exist_ok=True)
    (wt / ".git").write_text(f"gitdir: {gitdir}\n")
    return wt
def checkout_pyruwork1145(tmp_path, lock=True):
    """A main checkout with a .venv interpreter and a uv worktree nested in it without one."""
    main = tmp_path.resolve() / "main"
    touch_pyruwork1145(main, ".venv/bin/python")
    wt = linked_pyruwork1145(main, main / ".claude" / "worktrees" / "wt")
    touch_pyruwork1145(wt, "pyproject.toml", "[project]\nname = 'x'\n")
    if lock:
        touch_pyruwork1145(wt, "uv.lock")
    return main, wt
def base_pyruwork1145(main, wt):
    return f"{main / '.venv'} is the main checkout's environment, outside {wt}"
class FakeSync:
    """Stands in for _pyrun.run_tree: records each call; a green sync writes <project>/.venv/bin/python."""
    def __init__(self, returncode=0, stderr="", exc=None):
        self.calls, self.returncode, self.stderr, self.exc = [], returncode, stderr, exc
    def __call__(self, cmd, timeout=None, **kw):
        self.calls.append((cmd, timeout, kw))
        if self.exc:
            raise self.exc
        if self.returncode == 0:
            touch_pyruwork1145(Path(cmd[-1]), ".venv/bin/python")
        return subprocess.CompletedProcess(cmd, self.returncode, "", self.stderr)
@pytest.mark.usefixtures("_fresh")
def test_uv_worktree_syncs_its_own_venv_once(tmp_path, monkeypatch, uv_on_path):
    main, wt = checkout_pyruwork1145(tmp_path)
    sync = FakeSync()
    monkeypatch.setattr(_pyrun, "run_tree", sync)
    own = str(wt / ".venv" / "bin" / "python")
    assert _pyrun.own_python(wt) == (own, f"{base_pyruwork1145(main, wt)}; synced {wt}'s own environment once: uv sync --frozen --project {wt} (#1145)")
    assert [c[0] for c in sync.calls] == [[UV, "sync", "--frozen", "--project", str(wt)]]
    assert _pyrun.own_python(wt) == (own, "")
    assert len(sync.calls) == 1
@pytest.mark.usefixtures("_fresh")
def test_sync_runs_in_the_root_without_virtual_env_or_project_environment(tmp_path, monkeypatch, uv_on_path):
    main, wt = checkout_pyruwork1145(tmp_path)
    monkeypatch.setenv("VIRTUAL_ENV", str(main / ".venv"))
    monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", str(tmp_path / "elsewhere"))
    sync = FakeSync()
    monkeypatch.setattr(_pyrun, "run_tree", sync)
    _pyrun.own_python(wt)
    (cmd, timeout, kw), = sync.calls
    assert timeout == _pyrun.SYNC_TIMEOUT == 300
    assert kw["cwd"] == str(wt)
    assert "VIRTUAL_ENV" not in kw["env"] and "UV_PROJECT_ENVIRONMENT" not in kw["env"]
    assert kw["env"]["PATH"] == os.environ["PATH"]
@pytest.mark.usefixtures("_fresh")
def test_failed_sync_keeps_main_env_with_note_and_is_not_retried(tmp_path, monkeypatch, uv_on_path):
    main, wt = checkout_pyruwork1145(tmp_path)
    sync = FakeSync(returncode=2, stderr="Resolved 3 packages\nerror: The lockfile at `uv.lock` needs to be updated\n")
    monkeypatch.setattr(_pyrun, "run_tree", sync)
    want = (str(main / ".venv" / "bin" / "python"),
            f"{base_pyruwork1145(main, wt)}; uv sync --frozen --project {wt} failed: error: The lockfile at `uv.lock` needs to be updated; "
            f"this check may import that folder's package, not {wt}'s (#1145)")
    assert _pyrun.own_python(wt) == want
    assert _pyrun.own_python(wt) == want
    assert len(sync.calls) == 1
@pytest.mark.usefixtures("_fresh")
def test_sync_timeout_keeps_main_env(tmp_path, monkeypatch, uv_on_path):
    main, wt = checkout_pyruwork1145(tmp_path)
    monkeypatch.setattr(_pyrun, "run_tree", FakeSync(exc=subprocess.TimeoutExpired(["uv"], 300)))
    py, note = _pyrun.own_python(wt)
    assert py == str(main / ".venv" / "bin" / "python")
    assert f"; uv sync --frozen --project {wt} failed: timed out after 300 s; this check may import" in note
@pytest.mark.usefixtures("_fresh")
def test_sync_without_an_interpreter_keeps_main_env(tmp_path, monkeypatch, uv_on_path):
    main, wt = checkout_pyruwork1145(tmp_path)
    monkeypatch.setattr(_pyrun, "run_tree", lambda cmd, timeout=None, **kw: subprocess.CompletedProcess(cmd, 0, "", ""))
    py, note = _pyrun.own_python(wt)
    assert py == str(main / ".venv" / "bin" / "python")
    assert f"failed: {wt / '.venv'} holds no interpreter after the sync; this check may import" in note
@pytest.mark.usefixtures("_fresh")
def test_pyruwork1145_worktree_without_lock_keeps_main_env_with_note(tmp_path, monkeypatch, uv_on_path):
    main, wt = checkout_pyruwork1145(tmp_path, lock=False)
    sync = FakeSync()
    monkeypatch.setattr(_pyrun, "run_tree", sync)
    assert _pyrun.own_python(wt) == (
        str(main / ".venv" / "bin" / "python"),
        f"{base_pyruwork1145(main, wt)}, and {wt} has no uv.lock for an environment of its own; this check may import that folder's package, not {wt}'s (#1145)")
    assert sync.calls == []
@pytest.mark.usefixtures("_fresh")
def test_pyruwork1145_uv_missing_keeps_main_env_with_note(tmp_path, monkeypatch):
    main, wt = checkout_pyruwork1145(tmp_path)
    monkeypatch.setattr(_pyrun.shutil, "which", lambda name: None)
    sync = FakeSync()
    monkeypatch.setattr(_pyrun, "run_tree", sync)
    assert _pyrun.own_python(wt)[1] == (
        f"{base_pyruwork1145(main, wt)}, and uv is not on PATH for {wt}'s own environment; this check may import that folder's package, not {wt}'s (#1145)")
    assert sync.calls == []
@pytest.mark.usefixtures("_fresh")
def test_own_venv_and_main_checkout_never_sync(tmp_path, monkeypatch, uv_on_path):
    main, wt = checkout_pyruwork1145(tmp_path)
    touch_pyruwork1145(main, "uv.lock")
    touch_pyruwork1145(main, "pyproject.toml")
    sync = FakeSync()
    monkeypatch.setattr(_pyrun, "run_tree", sync)
    assert _pyrun.own_python(main) == (str(main / ".venv" / "bin" / "python"), "")
    own = touch_pyruwork1145(wt, ".venv/bin/python")
    assert _pyrun.own_python(wt) == (str(own), "")
    assert sync.calls == []
@pytest.mark.usefixtures("_fresh")
def test_tree_python_prints_its_note_once(tmp_path, capsys):
    main, wt = checkout_pyruwork1145(tmp_path, lock=False)
    assert _pyrun.tree_python(wt, "pt_review") == str(main / ".venv" / "bin" / "python")
    _pyrun.tree_python(wt, "pt_review")
    assert capsys.readouterr().err == (
        f"pt_review: {base_pyruwork1145(main, wt)}, and {wt} has no uv.lock for an environment of its own; "
        f"this check may import that folder's package, not {wt}'s (#1145)\n")
@pytest.mark.usefixtures("_fresh")
def test_server_runner_asks_tree_python(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(_pyrun, "tree_python", lambda root, prog: asked.append((root, prog)) or "/tree/.venv/bin/python")
    def popen(cmd, *a, **k):
        asked.append(cmd[0])
        raise Stop
    monkeypatch.setattr(pt_review.subprocess, "Popen", popen)
    monkeypatch.setattr(pt_review.tempfile, "mkdtemp", lambda prefix="": str(tmp_path))
    with pytest.raises(Stop):
        pt_review.ServerHandle(tmp_path, "app:main", None, timeout=1)
    assert asked == [(tmp_path, "pt_review"), "/tree/.venv/bin/python"]
# A stand-in for uv: `sync --frozen --project P` builds P/.venv as a real venv whose .pth names
# P/packages/lib/src, as an editable install of a workspace member does; every call is logged.
FAKE_UV = r'''
import subprocess
import sys
from pathlib import Path
args = sys.argv[1:]
with open(Path(__file__).with_name("uv-calls.txt"), "a") as f:
    f.write(" ".join(args) + "\n")
if args[:1] != ["sync"]:
    sys.exit(2)
project = Path(args[args.index("--project") + 1])
subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(project / ".venv")], check=True)
site = next((project / ".venv" / "lib").glob("python3*/site-packages"))
(site / "lib1145.pth").write_text(str(project / "packages" / "lib" / "src") + "\n")
'''
def editable_checkout(tmp_path):
    """A main checkout whose real .venv holds a .pth naming main's packages/lib/src (outside the src and root
    paths pt_review and probe_run put first), and a uv worktree nested in it whose member differs."""
    main = tmp_path.resolve() / "main"
    touch_pyruwork1145(main, f"{LIB}/lib1145/__init__.py", "def where():\n    return 'main'\n")
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(main / ".venv")], check=True, capture_output=True)
    site = next((main / ".venv" / "lib").glob("python3*/site-packages"))
    (site / "lib1145.pth").write_text(str(main / LIB) + "\n")
    wt = linked_pyruwork1145(main, main / ".claude" / "worktrees" / "wt")
    touch_pyruwork1145(wt, "pyproject.toml", "[project]\nname = 'x'\n")
    touch_pyruwork1145(wt, "uv.lock")
    touch_pyruwork1145(wt, f"{LIB}/lib1145/__init__.py", "def where(x):\n    return 'tree'\n")
    return main, wt
def fake_uv_on_path(tmp_path, monkeypatch):
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    (bindir / "fake_uv.py").write_text(FAKE_UV)
    uv = bindir / "uv"
    uv.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{bindir / "fake_uv.py"}" "$@"\n')
    uv.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    return bindir / "uv-calls.txt"
@pytest.mark.usefixtures("_fresh")
@posix_only
def test_pt_review_introspects_the_worktree_package(tmp_path, monkeypatch):
    main, wt = editable_checkout(tmp_path)
    calls = fake_uv_on_path(tmp_path, monkeypatch)
    got = pt_review.read_real(wt, [("lib1145", ["where"])])
    assert got[0]["ok"], got
    assert [p["name"] for p in got[0]["params"]] == ["x"]
    assert Path(got[0]["file"]).resolve().is_relative_to(wt)
    assert calls.read_text() == f"sync --frozen --project {wt}\n"
@pytest.mark.usefixtures("_fresh")
@posix_only
def test_probe_worker_runs_the_worktree_interpreter(tmp_path, monkeypatch):
    main, wt = editable_checkout(tmp_path)
    fake_uv_on_path(tmp_path, monkeypatch)
    spec = importlib.util.spec_from_file_location("probe_run_1145_mod", PROBE_RUN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    real_tmp, real_popen, seen = mod.tempfile.NamedTemporaryFile, subprocess.Popen, {}
    monkeypatch.setattr(mod.tempfile, "NamedTemporaryFile", lambda **kw: real_tmp(dir=tmp_path, **kw))
    def popen(cmd, *a, **k):
        if "--worker" not in cmd:  # the uv sync and the venv build run for real
            return real_popen(cmd, *a, **k)
        seen["cmd"] = cmd
        raise Stop
    monkeypatch.setattr(mod.subprocess, "Popen", popen)
    cfg = types.SimpleNamespace(root=wt, adapter=wt / "adapter.py", timeout=5.0, stats_lock=None, workers_started=0)
    with pytest.raises(Stop):
        mod.Worker(cfg)
    py = seen["cmd"][0]
    assert py == str(wt / ".venv" / "bin" / "python")
    r = real_popen([py, "-c", "import inspect, lib1145; print(lib1145.__file__, inspect.signature(lib1145.where))"],
                   cwd=wt, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out, err = r.communicate(timeout=60)
    assert r.returncode == 0, err
    assert out.split() == [str(wt / LIB / "lib1145" / "__init__.py"), "(x)"]


# --- resolve_per_plan
SID = "resolve-per-plan-1"
PLAN = FIXTURES / "run_plan" / "plan.md"
def tool(name, *args, cwd):
    return subprocess.run([sys.executable, str(ENTRY), name, *map(str, args)], capture_output=True,
                          text=True, cwd=cwd, encoding="utf-8", timeout=60)
def offered(out):
    """Task ids on the dispatch lines of stdout."""
    return {t for ln in out.splitlines() if ln.startswith("T") for t in ln.split()[0].split(",")}
def two_runs(tmp_path, monkeypatch):
    """Linked worktrees A and B (`.git` is a file), the session bound to A; -> (a, b, launch, plan_b)."""
    main = tmp_path / "main"
    (main / ".git").mkdir(parents=True)
    trees = {}
    for name in ("wa", "wb"):
        w = main / ".claude" / "worktrees" / name
        (w / "docs" / "plans").mkdir(parents=True)
        (w / ".git").write_text(f"gitdir: {main}/.git/worktrees/{name}\n", encoding="utf-8")
        (w / ".superlite").mkdir()
        trees[name] = w
    a, b = trees["wa"], trees["wb"]
    plan_b = b / "docs" / "plans" / "plan.md"
    shutil.copy(PLAN, plan_b)
    launch = tmp_path / "launch"
    launch.mkdir()
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    state.bind(a / ".superlite")
    return a, b, launch, plan_b
def write_pool(sd, plan, agents=()):
    (sd / "pool.json").write_text(json.dumps({"plan": str(plan), "agents": list(agents)}), encoding="utf-8")
def test_two_plans_one_session(tmp_path, monkeypatch):
    a, b, launch, plan_b = two_runs(tmp_path, monkeypatch)
    write_pool(a / ".superlite", plan_b)  # A: nobody on any task, nothing committed
    write_pool(b / ".superlite", plan_b, [{"id": "a1", "tier": "sonnet", "current": "T1", "busy": True}])  # B: T1 is running
    (b / ".superlite" / "progress.md").write_text("- commit T2 abc1234567 lexer\n", encoding="utf-8")
    monkeypatch.chdir(b)
    assert state._abs(state.resolve()) == state._abs(b / ".superlite")  # the cwd's run wins over the binding
    sub = b / "docs" / "plans"
    monkeypatch.chdir(sub)
    assert state._abs(state.resolve()) == state._abs(b / ".superlite")  # from any folder below the worktree
    own = tool("dispatch", cwd=launch)  # no --plan, launched elsewhere: the binding's run (A)
    assert own.returncode == 0, own.stderr
    assert {"T1", "T2"} <= offered(own.stdout)
    r = tool("dispatch", "--plan", plan_b, cwd=launch)  # B's pool and ledger, the binding still points at A
    assert r.returncode == 0, r.stderr
    assert not offered(r.stdout) & {"T1", "T2"}, r.stdout
    assert "T5" in offered(r.stdout)
    from_b = tool("dispatch", "--plan", plan_b, cwd=sub)  # and the same from inside B
    assert offered(from_b.stdout) == offered(r.stdout)
def test_marker_needed_and_any_marker_counts(tmp_path, monkeypatch):
    a, b, launch, plan_b = two_runs(tmp_path, monkeypatch)
    monkeypatch.chdir(b)
    with pytest.raises(state.Foreign):  # B holds no run yet: the binding points at A, a foreign worktree (#224)
        state.resolve()
    assert state._abs(state.resolve(strict=False)) == state._abs(a / ".superlite")
    for marker in ("stable.json", "prime.md", "pool.json"):
        f = b / ".superlite" / marker
        f.write_text("{}\n", encoding="utf-8")
        assert state._abs(state.resolve()) == state._abs(b / ".superlite"), marker
        f.unlink()
    with pytest.raises(state.Foreign):
        state.resolve()
    assert state._abs(state.resolve(strict=False)) == state._abs(a / ".superlite")
def test_order_unchanged_elsewhere(tmp_path, monkeypatch):
    a, b, launch, plan_b = two_runs(tmp_path, monkeypatch)
    (launch / ".superlite").mkdir()
    monkeypatch.chdir(launch)  # no linked worktree here: the binding beats ./.superlite
    assert state._abs(state.resolve()) == state._abs(a / ".superlite")
    main = tmp_path / "main"
    monkeypatch.chdir(main)  # a main checkout (`.git` is a folder) is not a linked worktree
    (main / ".superlite").mkdir()
    (main / ".superlite" / "pool.json").write_text("{}\n", encoding="utf-8")
    assert state._abs(state.resolve()) == state._abs(a / ".superlite")
    (b / ".superlite" / "pool.json").write_text("{}\n", encoding="utf-8")
    monkeypatch.chdir(b)
    forced = tmp_path / "forced" / ".superlite"
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(forced))  # the override beats the binding and the cwd's run
    assert state._abs(state.resolve()) == state._abs(forced)
    monkeypatch.chdir(launch)
    assert state._abs(state.resolve()) == state._abs(forced)
def test_dispatch_defaults_after_parse(tmp_path, monkeypatch):
    a, b, launch, plan_b = two_runs(tmp_path, monkeypatch)
    write_pool(a / ".superlite", plan_b)
    write_pool(b / ".superlite", plan_b, [{"id": "a1", "tier": "sonnet", "current": "T1", "busy": True}])
    r = tool("dispatch", "--plan", plan_b, cwd=launch)
    assert r.returncode == 0, r.stderr
    assert "T1" not in offered(r.stdout), r.stdout  # B's pool.json was read
    explicit = tool("dispatch", "--plan", plan_b, "--pool", a / ".superlite" / "pool.json", cwd=launch)
    assert explicit.returncode == 0, explicit.stderr
    assert "T1" in offered(explicit.stdout)  # an explicit --pool still wins
    ledger = tool("dispatch", "--plan", plan_b, "--ledger", a / ".superlite" / "progress.md", cwd=launch)
    assert "T1" not in offered(ledger.stdout)  # the pool default (B) is independent of the ledger flag
def test_where_names_the_worktree_run(tmp_path, monkeypatch):
    a, b, launch, plan_b = two_runs(tmp_path, monkeypatch)
    write_pool(b / ".superlite", plan_b)
    r = tool("state", "where", cwd=b)
    assert r.returncode == 0, r.stderr
    assert str(b / ".superlite") in r.stdout and "worktree" in r.stdout, r.stdout


# --- run_active_671
SCRIPTS_runacti671 = ROOT / "skills" / "subagent-driven-development" / "scripts"
SL = SCRIPTS_runacti671 / "sl"
def env_for(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k != "CLAUDE_CODE_SESSION_ID"}
    env.update(SUPERLITE_HOME=str(tmp_path / "home"), SUPERLITE_CACHE_DIR=str(tmp_path / "cache"))
    return env
def sl_runacti671(tmp_path, cwd, *args):
    return subprocess.run(["bash", str(SL), "run", *args], capture_output=True, text=True, cwd=cwd, env=env_for(tmp_path))
def git_runacti671(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout
def make_repo(path):
    path.mkdir(parents=True)
    git_runacti671(path, "init", "-q")
    git_runacti671(path, "config", "user.name", "T")
    git_runacti671(path, "config", "user.email", "t@example.com")
    git_runacti671(path, "config", "commit.gpgsign", "false")
    (path / "README.md").write_text("x\n")
    git_runacti671(path, "add", "-A")
    git_runacti671(path, "commit", "-q", "-m", "base")
    return path
def jwrite(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
def repo_runacti671(tmp_path):
    return make_repo(tmp_path / "repo")
def test_no_run_exit_1(tmp_path):
    r = repo_runacti671(tmp_path)
    p = sl_runacti671(tmp_path, r, "active")
    assert (p.returncode, p.stdout) == (1, f"run active: none in {r}/.superlite\n")
    p = sl_runacti671(tmp_path, r, "active", "--json")
    d = json.loads(p.stdout)
    assert p.returncode == 1 and d["active"] is False and d["kind"] is None
def test_plan_run(tmp_path):
    r = repo_runacti671(tmp_path)
    jwrite(r / ".superlite/stable.json", {})
    jwrite(r / ".superlite/pool.json", {"agents": [{"id": "a1", "busy": True}]})
    p = sl_runacti671(tmp_path, r, "active", "--json")
    d = json.loads(p.stdout)
    assert p.returncode == 0
    assert d["kind"] == "plan run" and d["markers"] == ["stable.json", "pool.json"]
    assert d["worktrees"][0]["busy"] == ["a1"]
def test_backlog_main_running_batch(tmp_path):
    r = repo_runacti671(tmp_path)
    wt = tmp_path / "wt"
    jwrite(wt / ".superlite/fleet.json", {"workers": {"W2": {"state": "busy"}}})
    jwrite(r / ".superlite/backlog.json", {"batches": [
        {"id": "B1", "state": "running", "worktree": str(wt)}, {"id": "B2", "state": "shipped"}]})
    p = sl_runacti671(tmp_path, r, "active", "--json")
    d = json.loads(p.stdout)
    assert p.returncode == 0 and d["kind"] == "backlog main"
    assert [w["path"] for w in d["worktrees"]] == [str(r), str(wt)]
    assert d["worktrees"][1]["busy"] == ["W2"]
def test_lead_worktree(tmp_path):
    r = repo_runacti671(tmp_path)
    wt = tmp_path / "lead-wt"
    git_runacti671(r, "worktree", "add", "-q", "-b", "lead", str(wt))
    jwrite(r / ".superlite/backlog.json", {"batches": [{"id": "B7", "state": "running", "worktree": str(wt)}]})
    p = sl_runacti671(tmp_path, wt, "active", "--json")
    d = json.loads(p.stdout)
    assert p.returncode == 0 and d["kind"] == "lead" and d["batch"] == "B7"
def test_checkpoint_files_listed(tmp_path):
    r = repo_runacti671(tmp_path)
    jwrite(r / ".superlite/orchestrator.json", {"mode": "ai"})
    (r / "a.py").write_text("a = 1\n")
    (r / "b.py").write_text("b = 1\n")
    code = (f"import sys; sys.path.insert(0, {str(SCRIPTS_runacti671.parents[2] / 'src')!r}); from superlite.gitops import autocommit; "
            f"autocommit.record('T1', 't', ['a.py', 'b.py'], {str(r / 'plan.md')!r})")
    env = {**env_for(tmp_path), "SUPERLITE_AUTOCOMMIT": "0"}
    subprocess.run([sys.executable, "-c", code], cwd=r, env=env, check=True, capture_output=True)
    (r / "b.py").write_text("b = 2\n")
    d = json.loads(sl_runacti671(tmp_path, r, "active", "--json").stdout)
    assert d["checkpoint_files"] == ["a.py"] and d["edited_after_checkpoint"] == ["b.py"]
    out = sl_runacti671(tmp_path, r, "active").stdout
    assert "checkpoint files: 1: a.py" in out and "edited after checkpoint: 1: b.py" in out
def test_plan_flag(tmp_path):
    r = repo_runacti671(tmp_path)
    p = sl_runacti671(tmp_path, tmp_path, "active", "--plan", str(r / ".superlite"), "--json")
    assert json.loads(p.stdout)["state_dir"] == str(r / ".superlite")
def active_bound_to(tmp_path, r, other):
    """`active --session s1 --json` from r, with s1 bound to other's state folder, which holds a busy pool."""
    jwrite(other / ".superlite/pool.json", {"agents": [{"id": "a1", "busy": True}]})
    b = tmp_path / "home/sessions/s1"
    b.parent.mkdir(parents=True)
    b.write_text(f"{other}/.superlite\n")
    return json.loads(sl_runacti671(tmp_path, r, "active", "--session", "s1", "--json").stdout)
def test_session_flag(tmp_path):
    r = repo_runacti671(tmp_path)
    other = tmp_path / "other"
    git_runacti671(r, "worktree", "add", "-q", "--detach", str(other))
    d = active_bound_to(tmp_path, r, other)
    assert d["state_dir"] == f"{other}/.superlite" and d["kind"] == "plan run"
def test_session_flag_skips_a_binding_into_another_repo(tmp_path):
    r = repo_runacti671(tmp_path)
    d = active_bound_to(tmp_path, r, make_repo(tmp_path / "other"))
    assert d["state_dir"] == f"{r}/.superlite"
def test_bad_session_exit_2(tmp_path):
    p = sl_runacti671(tmp_path, repo_runacti671(tmp_path), "active", "--session", "../x")
    assert (p.returncode, p.stderr.strip()) == (2, "run: bad session id: ../x")
def test_usage_exit_2(tmp_path):
    r = repo_runacti671(tmp_path)
    for args in ([], ["nope"]):
        p = sl_runacti671(tmp_path, r, *args)
        assert p.returncode == 2 and "active" in p.stderr
def test_docs_name_command():
    hooks = (ROOT / "docs/hooks.md").read_text(encoding="utf-8")
    sec = hooks.split("## Detecting an active run", 1)[1]
    for w in ("sl run active", "orchestrator.json", "backlog.json", "--session", "checkpoint_files", "edited_after_checkpoint"):
        assert w in sec
    assert "sl run active [--plan P] [--session SID] [--json]" in (ROOT / "docs/tools.md").read_text(encoding="utf-8")


# --- run_active_both_1648
def test_session_idle_checkout_active(tmp_path):
    idle = repo_runacti671(tmp_path)
    act = tmp_path / "other"
    act.mkdir()
    jwrite(act / ".superlite/stable.json", {})
    p = sl_runacti671(tmp_path, idle, "active", "--session", "s1", "--plan", str(act), "--json")
    d = json.loads(p.stdout)
    assert p.returncode == 0 and d["active"] is True
    assert len(d["checked"]) == 1
def test_both_idle(tmp_path):
    idle = repo_runacti671(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    p = sl_runacti671(tmp_path, idle, "active", "--session", "s1", "--plan", str(other), "--json")
    assert p.returncode == 1 and json.loads(p.stdout)["active"] is False
def test_session_only_unchanged(tmp_path):
    r = repo_runacti671(tmp_path)
    p = sl_runacti671(tmp_path, r, "active", "--session", "s1", "--json")
    d = json.loads(p.stdout)
    assert p.returncode == 1 and "checked" not in d
    jwrite(r / ".superlite/stable.json", {})
    assert sl_runacti671(tmp_path, r, "active", "--session", "s1").returncode == 0
def test_binding_read_independently_of_state_dir_env(tmp_path):
    r = repo_runacti671(tmp_path)
    bound = r / "bound" / ".superlite"
    jwrite(bound / "stable.json", {})
    (tmp_path / "home" / "sessions").mkdir(parents=True)
    (tmp_path / "home" / "sessions" / "s1").write_text(f"{bound}\n", encoding="utf-8")
    other = tmp_path / "other"
    other.mkdir()
    env = env_for(tmp_path)
    env["SUPERLITE_STATE_DIR"] = str(r / "elsewhere" / ".superlite")
    (r / "elsewhere").mkdir()
    cmd = ["bash", str(SL), "run", "active", "--session", "s1", "--plan", str(other), "--json"]
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=r, env=env)
    d = json.loads(p.stdout)
    assert p.returncode == 0 and d["active"] is True
    assert str(bound) in d["checked"]
def test_unbound_session_ignores_cwd_checkout(tmp_path):
    r = repo_runacti671(tmp_path)
    jwrite(r / ".superlite/stable.json", {})
    idle = tmp_path / "idle"
    idle.mkdir()
    p = sl_runacti671(tmp_path, r, "active", "--session", "s1", "--plan", str(idle), "--json")
    d = json.loads(p.stdout)
    assert p.returncode == 1 and d["active"] is False
    assert len(d["checked"]) == 1


# --- run_config_681
def _txt(cfg):
    return json.dumps({"configs": {"x": cfg}})
def _project(tmp_path, data):
    p = tmp_path / "proj"
    (p / ".superlite").mkdir(parents=True)
    (p / ".superlite" / "run-configs.json").write_text(json.dumps(data))
    return p
def _machine(tmp_path, monkeypatch, text):
    h = tmp_path / "home"
    h.mkdir()
    (h / "run-configs.json").write_text(text)
    monkeypatch.setenv("SUPERLITE_HOME", str(h))
def test_unknown_key_is_an_error():
    with pytest.raises(rc.ConfigError, match="unknown key efort"):
        rc.load_text(_txt({"lead": {"efort": "high"}}))
def test_bool_is_not_a_window():
    with pytest.raises(rc.ConfigError):
        rc.load_text(_txt({"lead": {"autocompact": True}}))
    for bad in (99999, 1000001):
        with pytest.raises(rc.ConfigError):
            rc.load_text(_txt({"lead": {"autocompact": bad}}))
    rc.load_text(_txt({"lead": {"autocompact": 400000}}))
def test_ttl_enum():
    with pytest.raises(rc.ConfigError):
        rc.load_text(_txt({"cache_ttl": {"lead": "2h"}}))
    rc.load_text(_txt({"cache_ttl": {"lead": "5m"}}))
def test_workers_role_names():
    with pytest.raises(rc.ConfigError):
        rc.load_text(_txt({"workers": {"reviewer": "sonnet"}}))
    rc.load_text(_txt({"workers": {"final-reviewer": "sonnet"}}))
def test_load_text_examples():
    assert rc.load_text('{"configs": {"low": {"lead": {"effort": "high"}}}}') == {
        "default": None, "configs": {"low": {"lead": {"effort": "high"}}}}
    with pytest.raises(rc.ConfigError) as e:
        rc.load_text('{"configs": {"x": {"lead": {"effort": "huge"}}}}', "p.json")
    assert str(e.value) == "p.json: x: lead.effort: huge is not one of low, medium, high, xhigh, max"
    with pytest.raises(rc.ConfigError) as e:
        rc.load_text("[1]")
    assert str(e.value) == "<text>: not a JSON object"
def test_resolve_default():
    c = rc.resolve()
    assert c["name"] == "default" and c["sources"] == ["builtin"]
    assert c["id"].startswith("default-") and len(c["id"]) == len("default-") + 8
    assert c["lead"]["model"] == "opus" and c["lead"]["effort"] == "xhigh" and c["lead"]["mcp"] == "project"
    assert c["lead"]["text"] == "default" and c["lead"]["autocompact"] is None
    assert "AskUserQuestion" in c["lead"]["deny"] and "Workflow" in c["lead"]["deny"]
    assert c["cache_ttl"] == {"lead": "1h", "workers": "1h"}
    assert c["workers"] == {"implementer": None, "fixer": None, "package-reviewer": None, "final-reviewer": None}
def test_project_beats_machine(tmp_path, monkeypatch):
    _machine(tmp_path, monkeypatch, json.dumps({"configs": {"low": {"lead": {"effort": "medium"}}}}))
    p = _project(tmp_path, {"configs": {"low": {"lead": {"effort": "high"}}}})
    c = rc.resolve("low", p)
    assert c["lead"]["effort"] == "high" and c["lead"]["model"] == "opus"
    assert c["sources"] == ["machine", "project"]
def test_default_name_from_project_file(tmp_path):
    p = _project(tmp_path, {"default": "low", "configs": {"low": {"lead": {"effort": "high"}}}})
    assert rc.resolve(None, p)["name"] == "low"
def test_unknown_name():
    with pytest.raises(rc.ConfigError) as e:
        rc.resolve("nope")
    assert str(e.value) == "run config nope: not defined; known: default, pkg-selective"
def test_overrides_change_id():
    a = rc.resolve()
    b = rc.resolve(overrides={"lead": {"model": "sonnet"}})
    assert b["lead"]["model"] == "sonnet" and b["id"] != a["id"]
def test_id_stable_and_value_sensitive(tmp_path):
    p = _project(tmp_path, {"configs": {"default": {"lead": {"effort": "high"}}}})
    assert rc.resolve()["id"] == rc.resolve()["id"]
    assert rc.resolve(None, p)["id"] != rc.resolve()["id"]
def test_write_and_active(tmp_path):
    cfg = rc.resolve()
    assert rc.write_active(tmp_path, cfg) == tmp_path / "run-config.json"
    assert rc.active(tmp_path) == cfg
def test_active_without_snapshot(tmp_path):
    assert rc.active(tmp_path) == rc.resolve(None, None)
def test_broken_snapshot_falls_back(tmp_path, capsys):
    (tmp_path / "run-config.json").write_text("{")
    assert rc.active(tmp_path) == rc.resolve()
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and err[0].startswith("run config:")
def test_bad_machine_file_active_falls_back(tmp_path, monkeypatch, capsys):
    _machine(tmp_path, monkeypatch, "[1]")
    sd = tmp_path / "sd"
    sd.mkdir()
    c = rc.active(sd)
    assert c["name"] == "default" and c["sources"] == ["builtin"]
    assert len(capsys.readouterr().err.strip().splitlines()) == 1
def test_cli_show_and_error():
    run = lambda *a: subprocess.run([sys.executable, str(ENTRY), "run_config", *a], capture_output=True, text=True)
    r = run("show", "--config", "nope")
    assert r.returncode == 2 and r.stderr.strip() == "error: run config nope: not defined; known: default, pkg-selective"
    r = run("show")
    assert r.returncode == 0 and json.loads(r.stdout)["name"] == "default"
    r = run("list")
    assert r.returncode == 0 and r.stdout.splitlines() == ["default builtin", "pkg-selective builtin", "default: default"]


# --- run_config_idle_769
@pytest.mark.parametrize("v", [None, 0, 10, 1440])
def test_idle_minutes_takes_null_or_0_to_1440(v):
    rc._lead("t", "x", {"idle_minutes": v})
@pytest.mark.parametrize("v", [-1, 1441, True, 2.5, "10"])
def test_idle_minutes_refuses_other_values(v):
    with pytest.raises(rc.ConfigError, match="lead.idle_minutes"):
        rc._lead("t", "x", {"idle_minutes": v})
@pytest.mark.parametrize("v", ["all", "selective"])
def test_package_reviews_takes_all_or_selective(v):
    rc._lead("t", "x", {"package_reviews": v})
    assert rc.package_reviews({"lead": {"package_reviews": v}}) == v
@pytest.mark.parametrize("v", [None, "none", True, ["selective"]])
def test_package_reviews_refuses_other_values(v):
    with pytest.raises(rc.ConfigError, match="lead.package_reviews"):
        rc._lead("t", "x", {"package_reviews": v})
def test_default_leaves_package_reviews_out_and_pkg_selective_differs_in_it_alone():
    from superlite.metrics import experiment
    d = json.loads(rc.BUILTIN.read_text(encoding="utf-8"))
    assert "package_reviews" not in d["configs"]["default"]["lead"] and "package_reviews" in d["_comment"]
    default, sel = rc.resolve("default"), rc.resolve("pkg-selective")
    assert rc.package_reviews(default) == "all" and rc.package_reviews(sel) == "selective"
    assert experiment.config_diff(default, sel) == ["lead.package_reviews"] and experiment.SECTIONS is rc.SECTIONS
def test_builtin_configs_leave_idle_minutes_out_so_config_ids_stay():
    d = json.loads(rc.BUILTIN.read_text(encoding="utf-8"))
    leads = [(c or {}).get("lead") or {} for c in (d.get("configs") or {}).values()]
    assert all("idle_minutes" not in x for x in leads)
    assert "idle_minutes" in d["_comment"]


# --- run_state_binding
SID_runstat = "run-state-binding-1"
def bound_run(tmp_path, monkeypatch):
    """A run folder bound to the session, and the launch folder the coordinator's cwd fell back to."""
    run, launch = tmp_path / "run", tmp_path / "launch"
    (run / ".git").mkdir(parents=True)
    (run / ".superlite").mkdir()
    launch.mkdir()
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID_runstat)
    state.bind(run / ".superlite")
    return run, launch
def test_state_names_the_bound_ledger_and_incident_log(tmp_path, monkeypatch):
    run, launch = bound_run(tmp_path, monkeypatch)
    monkeypatch.chdir(launch)
    assert Path(state.ledger_path()) == (run / ".superlite" / "progress.md").resolve()
    assert Path(state.incident_log()) == (run / ".superlite" / "incidents.jsonl").resolve()
def test_incident_add_outside_the_run_writes_the_bound_log(tmp_path, monkeypatch):
    run, launch = bound_run(tmp_path, monkeypatch)
    r = tool("incident", "add", "--file", "src/a.py", "--line", "3", "--kind", "unsure", "--context", "seam guess", cwd=launch)
    assert r.returncode == 0, r.stderr
    rows = [json.loads(x) for x in (run / ".superlite" / "incidents.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [x["file"] for x in rows] == ["src/a.py"]
    assert not (launch / ".superlite").exists()
    summary = tool("incident", "summary", cwd=launch)
    assert summary.returncode == 0 and "src/a.py" in summary.stdout, summary.stdout + summary.stderr
def test_finish_outside_the_run_reads_the_bound_ledger_and_log(tmp_path, monkeypatch):
    run, launch = bound_run(tmp_path, monkeypatch)
    (run / ".superlite" / "progress.md").write_text("- Ruling: keep the slim prime - measured in #53\n", encoding="utf-8")
    assert tool("incident", "add", "--file", "src/b.py", "--line", "9", "--kind", "unsure", "--context", "open one",
                cwd=run).returncode == 0
    r = tool("finish", cwd=launch)
    assert r.returncode == 0, r.stderr
    assert "keep the slim prime" in r.stdout and "src/b.py" in r.stdout, r.stdout
def test_dispatch_outside_the_run_reads_the_bound_ledger(tmp_path, monkeypatch):
    run, launch = bound_run(tmp_path, monkeypatch)
    sl = run / ".superlite"
    (sl / "pool.json").write_text(json.dumps({"plan": str(PLAN), "agents": []}), encoding="utf-8")
    before = tool("dispatch", cwd=launch)
    assert before.returncode == 0, before.stderr
    assert "T1" in before.stdout
    (sl / "progress.md").write_text("- commit T1 abc1234567 parser\n", encoding="utf-8")
    after = tool("dispatch", cwd=launch)
    assert after.returncode == 0, after.stderr
    assert not any(ln.split()[0].split(",").count("T1") for ln in after.stdout.splitlines() if ln.startswith("T"))
def test_commit_task_outside_the_run_reads_the_bound_ledger(tmp_path, monkeypatch):
    """A `Ruling: T1 also commits F` line in the bound ledger gives an Owns-less T1 its file, so commit_task gets past
    the Owns check (it then fails later on git in the launch folder, which is not this test's concern)."""
    run, launch = bound_run(tmp_path, monkeypatch)
    plan = run / "plan.md"
    plan.write_text("# Plan\n**Goal:** x.\n\n### T1 notes · Complexity 1 · Est. context 10k\n**Est. time:** 1 min\n\nBody.\n",
                    encoding="utf-8")
    (run / ".superlite" / "progress.md").write_text("- Ruling: T1 also commits notes.md - only file\n", encoding="utf-8")
    r = tool("commit_task", "T1", "--plan", plan, cwd=launch)
    assert "has no Owns line" not in r.stderr + r.stdout, r.stderr
def test_without_a_session_the_defaults_stay_in_the_cwd(tmp_path):
    r = tool("incident", "add", "--file", "x.py", "--line", "1", "--kind", "unsure", "--context", "c", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / ".superlite" / "incidents.jsonl").is_file()


# --- run_state_defaults_1131
A_runstat1131 = "a1"
@pytest.fixture
def plug_runstat1131(tmp_path, monkeypatch):
    plugin = tmp_path / "plugin"
    (plugin / ".git").mkdir(parents=True)
    skills = plugin / "skills"
    scripts = skills / "subagent-driven-development" / "scripts"
    scripts.mkdir(parents=True)
    proj = tmp_path / "proj"
    (proj / ".git").mkdir(parents=True)
    monkeypatch.setattr(state_alt, "PLUGIN_SKILLS", skills)
    for v in ("SUPERLITE_STATE_DIR", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("SUPERLITE_SESSION_ID", A_runstat1131)
    monkeypatch.chdir(scripts)
    monkeypatch.setenv("PWD", str(scripts))
    monkeypatch.setenv("SUPERLITE_PROJECT_DIR", str(proj))
    return tmp_path, skills, proj
@pytest.fixture
def parsed(monkeypatch):
    got = {}
    real = argparse.ArgumentParser.parse_args
    def spy(self, argv=None, namespace=None):
        ns = real(self, argv, namespace)
        got["a"] = ns
        return ns
    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", spy)
    return got
def test_record_from_plugin_writes_summary_in_session_project(plug_runstat1131):
    tmp, skills, proj = plug_runstat1131
    assert run_tests.main(["--record", "--passed", "1", "--command", "true"]) == 0
    assert (proj / ".superlite" / "test-summary.json").is_file()
    assert not any(skills.rglob(".superlite"))
def test_defaults_follow_state_dir(tmp_path, monkeypatch, parsed):
    s, w = tmp_path / "s" / ".superlite", tmp_path / "w"
    s.mkdir(parents=True)
    w.mkdir()
    monkeypatch.chdir(w)
    monkeypatch.setenv("PWD", str(w))
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(s))
    assert run_tests.main(["--record", "--passed", "1", "--command", "true"]) == 0
    a = parsed["a"]
    assert (a.log, a.ledger, a.summary) == (str(s / "incidents.jsonl"), str(s / "progress.md"), str(s / "test-summary.json"))
    assert (s / "test-summary.json").is_file()
def test_defaults_outside_plugin_unchanged(tmp_path, monkeypatch, parsed):
    for v in ("SUPERLITE_STATE_DIR", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR", "SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PWD", str(tmp_path))
    assert run_tests.main(["--record", "--passed", "1", "--command", "true"]) == 0
    a = parsed["a"]
    assert (a.summary, a.log) == (".superlite/test-summary.json", ".superlite/incidents.jsonl")
    assert (tmp_path / ".superlite" / "test-summary.json").is_file()
def test_stable_plan_reads_state_dir(tmp_path, monkeypatch):
    s, w = tmp_path / "s" / ".superlite", tmp_path / "w"
    s.mkdir(parents=True)
    w.mkdir()
    (s / "stable.json").write_text(json.dumps({"plan": "docs/p.md"}), encoding="utf-8")
    monkeypatch.chdir(w)
    monkeypatch.setenv("PWD", str(w))
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(s))
    assert run_tests.stable_plan() == "docs/p.md"
def test_warned_file_in_state_dir(tmp_path, monkeypatch, capsys):
    s, w = tmp_path / "s" / ".superlite", tmp_path / "w"
    s.mkdir(parents=True)
    w.mkdir()
    monkeypatch.chdir(w)
    monkeypatch.setenv("PWD", str(w))
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(s))
    run_tests.warn_once("cmd", "warn line")
    assert json.loads((s / "derived-data-warned.json").read_text(encoding="utf-8")) == ["cmd"]
    assert not (w / ".superlite").exists()
def test_explicit_paths_need_no_state_folder(plug_runstat1131, monkeypatch):
    tmp, skills, proj = plug_runstat1131
    for v in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_PROJECT_DIR"):
        monkeypatch.delenv(v, raising=False)
    out = tmp / "out"
    out.mkdir()
    argv = ["--record", "--passed", "1", "--command", "true", "--log", str(out / "l.jsonl"),
            "--ledger", str(out / "p.md"), "--summary", str(out / "s.json")]
    assert run_tests.main(argv) == 0
    assert (out / "s.json").is_file()
    assert not any(skills.rglob(".superlite"))


# --- run_state_defaults_reports_1131
def clean(tmp):
    assert not any((tmp / "plugin" / "skills").rglob(".superlite"))
@pytest.fixture
def pj(plug, monkeypatch):
    tmp, _, _, proj = plug
    monkeypatch.setenv("SUPERLITE_PROJECT_DIR", str(proj))
    return tmp, proj
def test_next_tasks_default_plan_from_plugin(pj):
    tmp, proj = pj
    assert next_tasks.default_plan() == str(proj / ".superlite" / "plan.md")
    clean(tmp)
def test_next_tasks_default_plan_outside_plugin(tmp_path, monkeypatch):
    for v in ("SUPERLITE_STATE_DIR", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "a1")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    (tmp_path / "w").mkdir()
    monkeypatch.chdir(tmp_path / "w")
    monkeypatch.setenv("PWD", str(tmp_path / "w"))
    assert next_tasks.default_plan() == str(Path(".superlite") / "plan.md")
def test_history_write_from_plugin_lands_in_project(pj, monkeypatch):
    tmp, proj = pj
    seen = []
    monkeypatch.setattr(history, "run_rows", lambda plan, sl_dir=None, run_id=None: seen.append(Path(sl_dir)) or [])
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp / "home"))
    assert history.main(["write", "--plan", "p.md"]) == 0
    assert seen == [proj / ".superlite"]
    clean(tmp)
def test_report_dir_default_from_plugin(pj, capsys):
    tmp, proj = pj
    assert report.main(["--plan", "p.md"]) == 2
    assert str(proj / ".superlite") in capsys.readouterr().err
    clean(tmp)
def test_report_list_root_default_from_plugin(pj, monkeypatch, tmp_path):
    tmp, proj = pj
    seen = []
    monkeypatch.setattr(run_archive, "archive_dir", lambda sd: seen.append(Path(sd)) or tmp / "none")
    monkeypatch.setattr(report, "list_reports", lambda plans, archive: "")
    assert report.main(["--list"]) == 0
    assert seen == [proj / ".superlite"]
    clean(tmp)
def test_metrics_dir_default_from_plugin(pj, capsys):
    tmp, proj = pj
    (proj / ".superlite").mkdir()
    (proj / ".superlite" / "metrics.jsonl").write_text("")
    metrics.main([])
    assert "no metrics.jsonl" not in capsys.readouterr().err
    clean(tmp)
def test_finish_summary_lint_log_default(tmp_path, monkeypatch):
    sd = tmp_path / "s" / ".superlite"
    sd.mkdir(parents=True)
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(sd))
    ledger = sd / "progress.md"
    ledger.write_text("")
    seen = []
    monkeypatch.setattr(finish, "unblocked_report", lambda led, lint, *a, **k: seen.append(Path(lint)) or "")
    finish.summary(str(ledger), str(sd / "incidents.jsonl"), plan="")
    assert seen == [sd / "lint-log.jsonl"]
def test_incident_has_no_cwd_default():
    assert not hasattr(incident, "DEFAULT_LOG")


# --- run_state_docs_b19
# tests/scripts/test_run_state_docs_b19.py
def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")
def test_report_names_the_build_report_pair_and_the_legacy_read():
    t = read("commands/report.md")
    assert "`<plan>.build-report.md` and `.build-report.json`" in t
    assert "`<plan>.report.md` and `.report.json` pair that older builds wrote" in t
    assert t.index("build-report.md") < t.index("older builds wrote")
def test_finishing_names_the_build_report():
    t = read("skills/finishing-a-development-branch/SKILL.md")
    assert "name `<plan>.build-report.md` (next to the plan) as the full report" in t
    assert "<plan>.report.md" not in t
def test_status_lists_held_tasks():
    t = read("commands/status.md")
    assert "held tasks, budget." in t.splitlines()[1]
    assert "`sl hold --plan <plan>`" in t and "`held Tn: reason`" in t and "`held: none`" in t
    assert "each held task with its id and reason" in t
    assert "under 15 lines" in t and t.rstrip().endswith("Change nothing.")
def test_backlog_main_starts_in_a_fresh_session():
    t = read("commands/backlog.md")
    para = next(p for p in t.split("\n\n") if p.startswith("Start in a fresh session."))
    for s in ("re-injects", "`/clear`", "`/superlite:backlog` again", "end your turn", "Never load another superlite skill"):
        assert s in para, s
    assert t.index("Start in a fresh session.") < t.index("1. Run")


# --- state_foreign_project_1221
def said(sd, proj, top):
    return (f"superlite: SUPERLITE_STATE_DIR {sd} belongs to {proj}; the cwd is in another project ({top}), "
            f"so it is ignored. Pass --plan {sd} to use it (#1221)")
def env_for_statfore1221(sd, cwd, launch=None):
    """The subprocess environment; `launch` is the session's launch folder ($SUPERLITE_PROJECT_DIR), unset when None."""
    drop = ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR")
    env = {k: v for k, v in os.environ.items() if k not in drop}
    env.update(SUPERLITE_STATE_DIR=str(sd), PWD=str(cwd), PYTHONIOENCODING="utf-8")
    if launch is not None:
        env["SUPERLITE_PROJECT_DIR"] = str(launch)
    return env
def git_statfore1221(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, timeout=60)
@pytest.fixture
def at(monkeypatch):
    monkeypatch.setattr(state_alt, "_ENV_SAID", set())
    def go(cwd, env_sd=None, sid=None, launch=None, claude=None):
        """`launch` is $SUPERLITE_PROJECT_DIR and `claude` is $CLAUDE_PROJECT_DIR; both unset when None."""
        monkeypatch.chdir(cwd)
        monkeypatch.setenv("PWD", str(cwd))
        for var in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR"):
            monkeypatch.delenv(var, raising=False)
        if launch is not None:
            monkeypatch.setenv("SUPERLITE_PROJECT_DIR", str(launch))
        if claude is not None:
            monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(claude))
        if sid:
            monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", sid)
        if env_sd is None:
            monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
        else:
            monkeypatch.setenv("SUPERLITE_STATE_DIR", str(env_sd))
    return go
def test_foreign_project_ignores_the_env_once(tmp_path, at, capsys):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    other = checkout(tmp_path / "other")
    (other / "src").mkdir()
    at(other / "src", env_sd=sd)
    assert state_alt.state_env() == ""
    assert state_alt.foreign_project(sd) == other
    here = other / "src" / ".superlite"
    assert state_alt._abs(state_alt.resolve()) == here
    assert state_alt._abs(state_alt.default_dir()) == here
    assert state_alt._abs(state_alt.ledger_path()) == here / "progress.md"
    assert state_alt._abs(state_alt.incident_log()) == here / "incidents.jsonl"
    assert capsys.readouterr().err.splitlines() == [said(sd, run, other)]
def _probe_and_state_outside(tmp_path):
    outside_git(tmp_path)
    sd = tmp_path / "a" / ".superlite"
    sd.mkdir(parents=True)
    (tmp_path / "b" / ".superlite").mkdir(parents=True)
    return tmp_path / "b", sd, tmp_path / "a"
@pytest.mark.parametrize("layout", [_same, _linked_outside, _external_repo_tree, _submodule, _remote_tree,
                                    _symlinked_run, _cwd_outside_git, _state_outside_git, _cwd_holds_sd,
                                    _own_symlinks_to_sd, _own_is_a_file])
def test_the_env_is_kept(tmp_path, at, capsys, layout):
    cwd, sd = layout(tmp_path)
    launch = tmp_path / "launch"  # a known launch folder, distinct from the cwd: the keep comes from the layout
    launch.mkdir()
    at(cwd, env_sd=sd, launch=launch)
    assert state_alt.foreign_project(sd) is None
    assert state_alt.state_env() == str(sd)
    assert state_alt.resolve() == sd
    assert capsys.readouterr().err == ""
def test_the_env_is_kept_for_the_home(tmp_path, at, monkeypatch, capsys):
    cwd, sd, home = _own_is_home(tmp_path)
    launch = tmp_path / "launch"
    launch.mkdir()
    at(cwd, env_sd=sd, launch=launch)
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    assert state_alt.foreign_project(sd) is None
    assert state_alt.state_env() == str(sd)
    assert capsys.readouterr().err == ""
    at(cwd, env_sd=home, launch=launch)
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    assert state_alt.foreign_project(home) is None
def _symlink_to_home(tmp_path):
    """A probe whose `.superlite` is a symlink to the superlite home, a run's state folder in a checkout, a launch folder."""
    outside_git(tmp_path)
    run = checkout(tmp_path / "run")
    home = tmp_path / "h" / ".superlite"
    home.mkdir(parents=True)
    (tmp_path / "b").mkdir()
    try:
        os.symlink(home, tmp_path / "b" / ".superlite", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("os.symlink unavailable")
    return tmp_path / "b", run_of(run), home, run
def test_a_probe_symlinked_to_the_home_keeps_the_env(tmp_path, at, monkeypatch, capsys):
    probe, sd, home, run = _symlink_to_home(tmp_path)
    at(probe, env_sd=sd, launch=run)
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    assert state_alt.foreign_project(sd) is None
    assert state_alt.state_env() == str(sd)
    assert capsys.readouterr().err == ""
def test_a_probe_symlinked_to_the_home_keeps_the_binding(tmp_path, at, monkeypatch):
    probe, sd, home, run = _symlink_to_home(tmp_path)
    at(run, sid=A)
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    assert state_alt.bind(sd, A) == A
    at(probe, sid=A, launch=run)
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    assert state_alt.foreign_project(sd) is None
    assert state_alt.resolve() == sd
def test_a_relative_override_aliasing_the_own_state_under_a_symlinked_pwd_is_kept(tmp_path, at, capsys):
    """sd `../state` is `a/state` logically (PWD `a/lnk`) but `b/state` physically; `a/state` links to the probe's own state."""
    outside_git(tmp_path)
    run = checkout(tmp_path / "run")
    probe = tmp_path / "b" / "probe"
    (probe / ".superlite").mkdir(parents=True)
    (tmp_path / "a").mkdir()
    try:
        os.symlink(probe, tmp_path / "a" / "lnk", target_is_directory=True)
        os.symlink(probe / ".superlite", tmp_path / "a" / "state", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("os.symlink unavailable")
    at(tmp_path / "a" / "lnk", env_sd="../state", launch=run)
    assert state_alt.foreign_project("../state") is None
    assert capsys.readouterr().err == ""
def test_probe_with_own_state_ignores_the_env(tmp_path, at, capsys):
    probe, sd, run = _probe(tmp_path)
    at(probe, env_sd=sd, launch=run)
    assert state_alt.foreign_project(sd) == probe
    assert state_alt.state_env() == ""
    assert state_alt._abs(state_alt.resolve()) == probe / ".superlite"
    assert capsys.readouterr().err.splitlines() == [said(sd, run, probe)]
def test_probe_keeps_the_env_without_a_launch_folder(tmp_path, at, capsys):
    probe, sd, run = _probe(tmp_path)
    at(probe, env_sd=sd)
    assert state_alt.foreign_project(sd) is None
    assert state_alt.state_env() == str(sd)
    assert state_alt.resolve() == sd
    assert capsys.readouterr().err == ""
def test_probe_that_is_the_launch_folder_keeps_the_env(tmp_path, at, capsys):
    probe, sd, run = _probe(tmp_path)
    at(probe, env_sd=sd, launch=probe)
    assert state_alt.foreign_project(sd) is None
    assert state_alt.state_env() == str(sd)
    assert state_alt.resolve() == sd
    assert capsys.readouterr().err == ""
    at(probe, env_sd=sd, claude=probe)
    assert state_alt.foreign_project(sd) is None
def test_claude_project_dir_wins_over_the_superlite_one(tmp_path, at):
    probe, sd, run = _probe(tmp_path)
    at(probe, env_sd=sd, launch=run, claude=probe)  # the launch folder is the probe: kept
    assert state_alt.foreign_project(sd) is None
    at(probe, env_sd=sd, launch=probe, claude=run)  # the launch folder is the run: ignored
    assert state_alt.foreign_project(sd) == probe
def test_probe_and_state_both_outside_git(tmp_path, at, capsys):
    b, sd, a = _probe_and_state_outside(tmp_path)
    at(b, env_sd=sd, launch=a)
    assert state_alt.state_env() == ""
    assert state_alt._abs(state_alt.resolve()) == b / ".superlite"
    assert capsys.readouterr().err.splitlines() == [said(sd, a, b)]
def test_a_binding_is_skipped_from_a_probe(tmp_path, at):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    outside_git(tmp_path)
    probe = tmp_path / "probe"
    (probe / ".superlite").mkdir(parents=True)
    at(run, sid=A)
    assert state_alt.bind(sd, A) == A
    at(probe, sid=A, launch=run)
    assert state_alt._abs(state_alt.resolve()) == probe / ".superlite"
def test_run_tests_from_a_probe_writes_its_own_state(tmp_path):
    probe, sd, run = _probe(tmp_path)
    cmd = f"{sys.executable} -c \"print('Executed 2 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds')\""
    (probe / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "swift", "test": cmd, "test_file": cmd}), encoding="utf-8")
    r = subprocess.run([sys.executable, str(ENTRY), "run_tests", "--fast", "a.py"], cwd=probe,
                       env=env_for_statfore1221(sd, probe, run), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    for name in ("progress.md", "test-summary.json", "incidents.jsonl"):
        assert not (sd / name).exists(), name
    assert (probe / ".superlite" / "test-summary.json").is_file()
    assert "- tests" in (probe / ".superlite" / "progress.md").read_text(encoding="utf-8")
def test_a_no_result_run_from_a_probe_logs_into_the_probe(tmp_path):
    probe, sd, run = _probe(tmp_path)
    cmd = f"{sys.executable} -c \"print('nothing counted')\""
    (probe / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "swift", "test": cmd, "test_file": cmd}), encoding="utf-8")
    subprocess.run([sys.executable, str(ENTRY), "run_tests", "--fast", "a.py"], cwd=probe,
                   env=env_for_statfore1221(sd, probe, run), capture_output=True, text=True, timeout=120)
    assert sorted(p.name for p in sd.iterdir()) == ["stable.json"]
    assert "no-result" in (probe / ".superlite" / "incidents.jsonl").read_text(encoding="utf-8")
@pytest.mark.parametrize("text,want", [
    ("gitdir: {c}/worktrees/wt", "{c}"),
    ("gitdir: {c}/modules/sub", "{c}/modules/sub"),
    ("garbage", None),
])
def test_common_dir_reads_the_git_file(tmp_path, text, want):
    c = tmp_path / "main" / ".git"
    c.mkdir(parents=True)
    w = tmp_path / "w"
    w.mkdir()
    (w / ".git").write_text(text.format(c=c) + "\n")
    assert state_alt.common_dir(w) == (None if want is None else Path(want.format(c=c)).resolve())
    assert state_alt.common_dir(tmp_path / "main") == c.resolve()
    assert state_alt.common_dir(tmp_path) is None
def test_real_git_worktree_keeps_and_another_repo_ignores(tmp_path, at, capsys):
    run = tmp_path / "run"
    run.mkdir()
    git_statfore1221("init", "-q", cwd=run)
    git_statfore1221("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "base", cwd=run)
    git_statfore1221("worktree", "add", "-q", "--detach", str(tmp_path / "wt"), cwd=run)
    sd = run_of(run)
    at(tmp_path / "wt", env_sd=sd)
    assert state_alt.common_dir(tmp_path / "wt") == state_alt.common_dir(run) == (run / ".git").resolve()
    assert state_alt.resolve() == sd
    other = tmp_path / "other"
    other.mkdir()
    git_statfore1221("init", "-q", cwd=other)
    at(other, env_sd=sd)
    assert state_alt._abs(state_alt.resolve()) == other / ".superlite"
    assert capsys.readouterr().err.splitlines() == [said(sd, run, other)]
def test_a_binding_into_the_ignored_run_is_skipped(tmp_path, at):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    other = checkout(tmp_path / "other")
    at(run, sid=A)
    assert state_alt.bind(sd, A) == A
    at(other, env_sd=sd, sid=A)
    assert state_alt._abs(state_alt.resolve()) == other / ".superlite"
    at(other, sid=A)
    assert state_alt._abs(state_alt.resolve()) == other / ".superlite"  # #1229, without the variable too
@pytest.mark.parametrize("layout", NESTED)
def test_nested_repo_is_another_project(tmp_path, at, capsys, layout):
    cwd, sd, run = layout(tmp_path)
    at(cwd, env_sd=sd)
    assert state_alt.foreign_project(sd) == cwd
    assert state_alt._abs(state_alt.resolve()) == cwd / ".superlite"
    assert capsys.readouterr().err.splitlines() == [said(sd, run, cwd)]
def test_real_nested_repo_is_another_project(tmp_path, at):
    run = tmp_path / "run"
    n = run / ".build" / "n"
    n.mkdir(parents=True)
    git_statfore1221("init", "-q", cwd=run)
    git_statfore1221("init", "-q", cwd=n)
    sd = run_of(run)
    at(n, env_sd=sd)
    assert state_alt._abs(state_alt.resolve()) == n / ".superlite"
def test_a_binding_into_another_project_is_skipped_without_the_env(tmp_path, at, capsys):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    n = checkout(run / ".build" / "n")
    at(run, sid=A)
    assert state_alt.bind(sd, A) == A
    at(n, sid=A)
    here = n / ".superlite"
    assert state_alt._abs(state_alt.resolve()) == here
    assert state_alt._abs(state_alt.default_dir()) == here
    assert state_alt._abs(state_alt.ledger_path()) == here / "progress.md"
    assert capsys.readouterr().err == ""
    at(run, sid=A)
    assert state_alt.resolve() == sd
    wt = linked(tmp_path / "wt", run / ".git")
    at(wt, sid=A)
    with pytest.raises(state_alt.Foreign):
        state_alt.resolve()
def _bound_home(tmp_path, monkeypatch, run, sd):
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.chdir(run)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", A)
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    assert state_alt.bind(sd, A) == A
    return home
def test_where_names_the_skipped_binding(tmp_path, monkeypatch):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    n = checkout(run / ".build" / "n")
    home = _bound_home(tmp_path, monkeypatch, run, sd)
    env = env_for_statfore1221(sd, n)
    del env["SUPERLITE_STATE_DIR"]
    env.update(SUPERLITE_HOME=str(home), CLAUDE_CODE_SESSION_ID=A)
    r = subprocess.run([sys.executable, str(ENTRY), "state", "where"], cwd=n, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout == f"{n / '.superlite'} (current directory; session binding {sd} skipped: cwd is in another project {n})\n"
@pytest.mark.parametrize("via", ["env", "binding"])
def test_incident_add_from_a_nested_repo_stays_out_of_the_run(tmp_path, monkeypatch, via):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    n = checkout(run / ".build" / "n")
    env = env_for_statfore1221(sd, n)
    if via == "binding":
        home = _bound_home(tmp_path, monkeypatch, run, sd)
        del env["SUPERLITE_STATE_DIR"]
        env.update(SUPERLITE_HOME=str(home), CLAUDE_CODE_SESSION_ID=A)
    r = subprocess.run([sys.executable, str(ENTRY), "incident", "add", "--agent", "t", "--file", "a.py",
                        "--line", "1", "--context", "live check"], cwd=n, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert not (sd / "incidents.jsonl").exists()
    assert (n / ".superlite" / "incidents.jsonl").is_file()
def test_for_plan_and_default_dir_treat_an_ignored_env_as_unset(tmp_path, repo, at):
    main, wa, _ = repo
    msd = run_of(main)
    at(main, sid=A)
    assert state_alt.bind(msd, A) == A
    ysd = run_of(checkout(tmp_path / "y"))
    at(wa, env_sd=ysd, sid=A)
    assert state_alt.state_env() == ""
    assert state_alt._abs(state_alt.default_dir()) == wa / ".superlite"
    plan = wa / "docs" / "superpowers" / "plans" / "p.md"
    plan.write_text("# p\n")
    assert state_alt.for_plan(plan) == wa / ".superlite"
@pytest.mark.skipif(os.name == "nt", reason="Windows cannot delete the working folder")
def test_a_deleted_cwd_keeps_the_env(tmp_path, at, capsys):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    gone = tmp_path / "gone"
    gone.mkdir()
    at(gone, env_sd=sd)
    gone.rmdir()  # as a worker whose own task or mutate tree was removed
    assert state_alt.foreign_project(sd) is None
    assert state_alt.resolve() == sd
    assert state_alt.for_plan(run / "p.md") == sd
    assert state_alt.default_dir() == sd
    assert capsys.readouterr().err == ""
def test_where_names_the_ignored_env(tmp_path):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    other = checkout(tmp_path / "other")
    r = subprocess.run([sys.executable, str(ENTRY), "state", "where"], cwd=other, env=env_for_statfore1221(sd, other),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout == f"{other / '.superlite'} (current directory; SUPERLITE_STATE_DIR ignored: cwd is in another project {other})\n"
    assert r.stderr.splitlines() == [said(sd, run, other)]
def test_incident_add_from_a_foreign_project_stays_out_of_the_run(tmp_path):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    other = checkout(tmp_path / "other")
    r = subprocess.run([sys.executable, str(ENTRY), "incident", "add", "--agent", "t", "--file", "a.py",
                        "--line", "1", "--context", "live check"], cwd=other, env=env_for_statfore1221(sd, other),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert not (sd / "incidents.jsonl").exists()
    assert (other / ".superlite" / "incidents.jsonl").is_file()
def test_orchestrator_refusal_names_the_binding_when_the_env_is_ignored(tmp_path, repo):
    from helpers.state_dirs import ORCH, sl
    main, wa, wb = (p.resolve() for p in repo)
    assert sl(main, A, "set", "ai", "--plan", wb / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    (wb / ".superlite" / "stable.json").write_text("{}\n")
    ysd = run_of(checkout(tmp_path / "y"))
    env = dict(env_for_statfore1221(ysd, wa), CLAUDE_CODE_SESSION_ID=A)
    r = subprocess.run([sys.executable, str(ENTRY), ORCH, "end"], cwd=wa, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 2, r.stdout
    assert f"found is {wb / '.superlite'} (session binding)" in r.stderr, r.stderr


# --- state_foreign_worktree
SCRIPTS_statfore = SCRIPTS
def trees(repo):
    return tuple(p.resolve() for p in repo)
def bind_to(sd, sid=A):
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "stable.json").write_text("{}\n")
    assert state_alt.bind(sd, sid) == sid
    return sd
@pytest.fixture
def at_statfore(monkeypatch):
    def go(cwd, sid=A):
        monkeypatch.chdir(cwd)
        monkeypatch.setenv("PWD", str(cwd))
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", sid)
        monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    return go
@pytest.mark.parametrize("text,want", [
    ("gitdir: /r/.git/worktrees/wa", True),
    ("gitdir: /r/.git/worktrees/wa/", True),
    (r"gitdir: C:\r\.git\worktrees\wa", True),
    ("gitdir: /r/.git/modules/sub", False),
    ("gitdir: /r/sub.git", False),
    ("garbage", False),
])
def test_linked_worktree_reads_the_gitdir(tmp_path, text, want):
    (tmp_path / ".git").write_text(text + "\n")
    assert state_alt.linked_worktree(tmp_path) is want
def test_linked_worktree_folder_and_missing(tmp_path):
    assert state_alt.linked_worktree(tmp_path) is False
    (tmp_path / ".git").mkdir()
    assert state_alt.linked_worktree(tmp_path) is False
def test_worktree_run_skips_a_submodule(repo, at_statfore):
    main, _, wb = trees(repo)
    sub = main / "sub"
    (sub / ".superlite").mkdir(parents=True)
    (sub / ".git").write_text("gitdir: ../.git/modules/sub\n")
    (sub / ".superlite" / "stable.json").write_text("{}\n")
    bind_to(main / ".superlite")
    at_statfore(sub)
    assert state_alt.worktree_run() is None
    assert state_alt.worktree_top(".") is None
    assert state_alt.resolve() == main / ".superlite"
def test_resolve_refuses_a_binding_in_another_worktree(repo, at_statfore, capsys):
    main, wa, wb = trees(repo)
    bind_to(wb / ".superlite")
    at_statfore(wa)
    with pytest.raises(state_alt.Foreign) as ei:
        state_alt.resolve()
    assert ei.value.code == 2
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert f"cwd is in worktree {wa}" in err and f"{wb}/.superlite" in err
def test_resolve_keeps_a_binding_inside_the_worktree(repo, at_statfore):
    _, wa, _ = trees(repo)
    bind_to(wa / ".superlite")
    (wa / "docs").mkdir(exist_ok=True)
    at_statfore(wa / "docs")
    assert state_alt.resolve() == wa / ".superlite"
def test_state_dir_names_the_foreign_run(repo, at_statfore, monkeypatch):
    _, wa, wb = trees(repo)
    bind_to(wb / ".superlite")
    at_statfore(wa)
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(wb / ".superlite"))
    assert state_alt.resolve() == wb / ".superlite"
def test_non_strict_and_main_checkout_follow_the_binding(repo, at_statfore):
    main, wa, wb = trees(repo)
    bind_to(wb / ".superlite")
    at_statfore(wa)
    assert state_alt.resolve(strict=False) == wb / ".superlite"
    at_statfore(main)
    assert state_alt.resolve() == wb / ".superlite"
def test_private_folder_passes(repo, at_statfore):
    _, wa, _ = trees(repo)
    p = state_alt.private_dir(A)
    bind_to(p)
    at_statfore(wa)
    assert state_alt.resolve() == p
def test_for_plan_uses_the_plan_folder_when_the_binding_is_foreign(repo, at_statfore):
    _, wa, wb = trees(repo)
    bind_to(wb / ".superlite")
    at_statfore(wa)
    plan = wa / "docs" / "superpowers" / "plans" / "p.md"
    assert state_alt.for_plan(plan) == wa / ".superlite"
def run_py(script, cwd, *args, **env):
    e = dict(os.environ, PYTHONIOENCODING="utf-8", **env)
    e.pop("SUPERLITE_STATE_DIR", None) if "SUPERLITE_STATE_DIR" not in env else None
    return subprocess.run([sys.executable, str(ENTRY), script.removesuffix(".py"), *map(str, args)], capture_output=True, text=True,
                          cwd=cwd, env=e, timeout=60)
def test_writer_cli_refuses_with_exit_2(repo):
    main, wa, wb = trees(repo)
    bind_to(wb / ".superlite", A)
    log = wb / ".superlite" / "incidents.jsonl"
    args = ("add", "--file", "a.py", "--line", "1", "--context", "x")
    r = run_py("incident.py", wa, *args, CLAUDE_CODE_SESSION_ID=A)
    assert r.returncode == 2, r.stdout + r.stderr
    assert len(r.stderr.strip().splitlines()) == 1 and str(wa) in r.stderr and f"{wb}/.superlite" in r.stderr
    assert not log.exists()
    r = run_py("incident.py", wa, *args, CLAUDE_CODE_SESSION_ID=A, SUPERLITE_STATE_DIR=str(wb / ".superlite"))
    assert r.returncode == 0, r.stderr
    assert log.exists()
def test_where_reports_a_foreign_binding(repo):
    main, wa, wb = trees(repo)
    bind_to(wb / ".superlite", A)
    r = run_py("state.py", wa, "where", CLAUDE_CODE_SESSION_ID=A)
    assert r.returncode == 0, r.stderr
    assert "session binding" in r.stdout and "foreign" in r.stdout
def test_orchestrator_uses_the_state_check(repo):
    from superlite.orchestrator import orchestrator
    assert orchestrator.foreign_worktree is state_alt.foreign_worktree
    main, wa, wb = trees(repo)
    bind_to(wb / ".superlite", A)
    r = sl(wa, A, "bind")
    assert r.returncode == 0, r.stderr
    assert state_alt.bound(A) == wa / ".superlite"


# --- state_plugin_folder_1116
REAL_SCRIPTS = SCRIPTS
def test_resolve_from_plugin_goes_to_session_project(plug, monkeypatch):
    _, _, scripts, proj = plug
    monkeypatch.setenv("SUPERLITE_PROJECT_DIR", str(proj))
    assert state_alt.resolve() == proj / ".superlite"
    assert not (scripts / ".superlite").exists()
def test_claude_project_dir_wins(plug, monkeypatch):
    tmp, _, _, proj = plug
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.setenv("SUPERLITE_PROJECT_DIR", str(tmp / "other"))
    assert state_alt.resolve() == proj / ".superlite"
def test_resolve_from_plugin_without_project_uses_private_folder(plug):
    assert state_alt.resolve() == state_alt.private_dir(STATE_PLUGIN_FOLDER_A_alt)
def test_resolve_from_plugin_without_project_or_session_refuses(plug, monkeypatch, capsys):
    monkeypatch.delenv("SUPERLITE_SESSION_ID")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    with pytest.raises(state_alt.Refused) as e:
        state_alt.resolve()
    assert e.value.code == 2
    assert "lies inside the superlite plugin" in capsys.readouterr().err
def test_owned_project_folder_goes_private(plug, monkeypatch):
    tmp, _, _, proj = plug
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp / "elsewhere"))
    state_alt.bind(proj / ".superlite", sid="b2")
    monkeypatch.delenv("CLAUDE_PROJECT_DIR")
    monkeypatch.setenv("SUPERLITE_PROJECT_DIR", str(proj))
    assert state_alt.resolve() == state_alt.private_dir(STATE_PLUGIN_FOLDER_A_alt)
def test_bare_plan_from_plugin_skips_the_walk(plug, monkeypatch):
    _, plugin, _, proj = plug
    (plugin / ".superlite").mkdir()
    (plugin / ".superlite" / "fleet.json").write_text("{}\n")
    monkeypatch.setenv("SUPERLITE_PROJECT_DIR", str(proj))
    assert state_alt.plan_dir(".superlite") == proj / ".superlite"
def test_explicit_plan_inside_plugin_refused(plug):
    _, _, scripts, _ = plug
    with pytest.raises(state_alt.Refused):
        state_alt.plan_dir(str(scripts / ".superlite"))
    with pytest.raises(state_alt.Refused):
        state_alt.plan_dir(str(scripts))
def test_state_dir_env_inside_plugin_refused(plug, monkeypatch):
    _, _, scripts, _ = plug
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(scripts / ".superlite"))
    with pytest.raises(state_alt.Refused):
        state_alt.resolve()
def stray(scripts, gate=False):
    sd = scripts / ".superlite"
    sd.mkdir(exist_ok=True)
    b = state_alt.home() / "sessions" / STATE_PLUGIN_FOLDER_A_alt
    b.parent.mkdir(parents=True, exist_ok=True)
    b.write_text(f"{sd}\n\n{scripts}\n")
    if gate:
        (sd / "orchestrator.json").write_text('{"mode": "ai"}\n')
        (sd / "session").write_text(STATE_PLUGIN_FOLDER_A_alt + "\n")
    return sd
def test_bound_ignores_a_binding_into_the_plugin(plug, monkeypatch):
    _, _, scripts, proj = plug
    stray(scripts)
    assert state_alt.bound() is None
    monkeypatch.chdir(proj)
    monkeypatch.setenv("PWD", str(proj))
    assert state_alt.resolve() == state_alt.Path(".superlite")
def test_bind_refuses_a_plugin_folder(plug):
    _, _, scripts, _ = plug
    with pytest.raises(state_alt.Refused):
        state_alt.bind(scripts / ".superlite", sid=STATE_PLUGIN_FOLDER_A_alt)
    assert not (scripts / ".superlite").exists()
    assert not (state_alt.home() / "sessions" / STATE_PLUGIN_FOLDER_A_alt).exists()
def test_bind_moves_a_stray_gate_out_of_the_plugin(plug):
    _, _, scripts, proj = plug
    sd = stray(scripts, gate=True)
    state_alt.bind(proj / ".superlite", sid=STATE_PLUGIN_FOLDER_A_alt)
    assert (proj / ".superlite" / "orchestrator.json").exists()
    assert not (sd / "orchestrator.json").exists()
    first = (state_alt.home() / "sessions" / STATE_PLUGIN_FOLDER_A_alt).read_text().splitlines()[0]
    assert first == str(proj / ".superlite")
def test_for_plan_unstarted_plan_stays_out_of_the_plugin(plug, monkeypatch):
    _, _, _, proj = plug
    monkeypatch.setenv("SUPERLITE_PROJECT_DIR", str(proj))
    plan = proj / "docs" / "plans" / "p.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("x\n")
    assert state_alt.for_plan(str(plan)) == proj / ".superlite"
def test_where_names_the_plugin_redirect(plug, monkeypatch, capsys):
    _, _, _, proj = plug
    monkeypatch.setenv("SUPERLITE_PROJECT_DIR", str(proj))
    assert state_alt.main(["where"]) == 0
    assert capsys.readouterr().out == f"{proj}/.superlite (cwd inside the plugin; session project)\n"
def test_orchestrator_set_from_the_real_scripts_folder(tmp_path):
    """Runs a copy of the scripts folder laid out as an installed plugin: the real folder sits in a worktree whose own
    run would answer step 2, and a test must never write that run's gate."""
    import shutil
    proj = tmp_path / "proj"
    (proj / ".git").mkdir(parents=True)
    scripts = tmp_path / "plugin" / "skills" / "subagent-driven-development" / "scripts"
    shutil.copytree(REAL_SCRIPTS, scripts, ignore=shutil.ignore_patterns(".superlite", "__pycache__"))
    shutil.copytree(REAL_SCRIPTS.parents[2] / "src", tmp_path / "plugin" / "src", ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "plugin" / "hooks").mkdir()
    shutil.copy2(REAL_SCRIPTS.parents[2] / "hooks" / "_entry.py", tmp_path / "plugin" / "hooks" / "_entry.py")
    env = {k: v for k, v in os.environ.items()
           if k not in ("SUPERLITE_STATE_DIR", "CLAUDE_PROJECT_DIR") and not k.startswith("SUPERLITE_FLEET_")}
    env.update(SUPERLITE_HOME=str(tmp_path / "home"), SUPERLITE_SESSION_ID=STATE_PLUGIN_FOLDER_A_alt,
               SUPERLITE_PROJECT_DIR=str(proj), PWD=str(scripts))
    r = subprocess.run([sys.executable, str(tmp_path / "plugin" / "hooks" / "_entry.py"), "orchestrator", "set", "ai"],
                       cwd=scripts, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (proj / ".superlite" / "orchestrator.json").exists()
    assert not (scripts / ".superlite").exists()


# --- state_resolve_defaults_1131
@pytest.fixture
def plain(tmp_path, monkeypatch):
    for v in ("SUPERLITE_STATE_DIR", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("SUPERLITE_SESSION_ID", STATE_PLUGIN_FOLDER_A_alt)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    (tmp_path / "w").mkdir()
    monkeypatch.chdir(tmp_path / "w")
    monkeypatch.setenv("PWD", str(tmp_path / "w"))
    return tmp_path
def test_default_dir_outside_plugin_is_cwd_folder(plain):
    assert state_alt.default_dir() == Path(".superlite")
def test_default_dir_env_wins(plain, monkeypatch):
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(plain / "s" / ".superlite"))
    assert state_alt.default_dir() == plain / "s" / ".superlite"
def test_default_dir_from_plugin_goes_to_session_project(plug, monkeypatch):
    tmp, _, _, proj = plug
    monkeypatch.setenv("SUPERLITE_PROJECT_DIR", str(proj))
    assert state_alt.default_dir() == proj / ".superlite"
    assert not any((tmp / "plugin" / "skills").rglob(".superlite"))
def _linked(tmp, monkeypatch):
    main = tmp / "main"
    (main / ".git").mkdir(parents=True)
    w = main / ".claude" / "worktrees" / "x"
    w.mkdir(parents=True)
    (w / ".git").write_text(f"gitdir: {main}/.git/worktrees/x\n")
    monkeypatch.chdir(w)
    monkeypatch.setenv("PWD", str(w))
    return w
def test_default_dir_foreign_binding_keeps_cwd_folder(plain, monkeypatch, capsys):
    w = _linked(plain, monkeypatch)
    other = plain / "elsewhere" / ".superlite"
    other.mkdir(parents=True)
    state_alt.bind(other, sid=STATE_PLUGIN_FOLDER_A_alt)
    assert state_alt.resolve(strict=False) == other
    assert state_alt.default_dir() == state_alt.plan_dir(".superlite")
    assert state_alt.default_dir() == w / ".superlite"
    assert "session binding names" not in capsys.readouterr().err
def test_default_root_outside_plugin_is_dot(plain, monkeypatch):
    assert state_alt.default_root() == Path(".")
    other = plain / "elsewhere" / ".superlite"
    other.mkdir(parents=True)
    state_alt.bind(other, sid=STATE_PLUGIN_FOLDER_A_alt)
    assert state_alt.default_root() == Path(".")
def test_default_root_from_plugin_is_session_project(plug, monkeypatch):
    _, _, _, proj = plug
    monkeypatch.setenv("SUPERLITE_PROJECT_DIR", str(proj))
    assert state_alt.default_root() == proj
def test_default_root_from_plugin_private_folder_refuses(plug, capsys):
    with pytest.raises(state_alt.Refused) as e:
        state_alt.default_root()
    assert e.value.code == 2
    assert "lies inside the superlite plugin" in capsys.readouterr().err
def test_default_root_from_plugin_no_session_refuses(plug, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    with pytest.raises(state_alt.Refused) as e:
        state_alt.default_root()
    assert e.value.code == 2


# --- test_env_home_550
IMPORT_HOME = os.environ.get("SUPERLITE_HOME")  # at import of this module, after conftest ran
def test_conftest_sets_a_session_home_at_import():
    assert IMPORT_HOME
    assert Path(IMPORT_HOME) != Path.home() / ".superlite"
def test_conftest_turns_the_machine_limit_off_per_test():
    assert os.environ["SUPERLITE_MACHINE_LIMIT"] == "0"
@pytest.mark.parametrize("mod", [t031, trs])
def test_run_helpers_pass_the_test_home(mod, monkeypatch, tmp_path):
    seen = {}
    def fake_run(cmd, **kw):
        seen.update(kw["env"])
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "X"))
    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    mod.run("anything")
    assert seen["SUPERLITE_HOME"] == str(tmp_path / "X")


# --- usage_limits_1692
REF = 1796810400000  # Dec 09 10:00 UTC
@pytest.fixture
def _clock(monkeypatch):
    monkeypatch.setattr(time, "time", lambda: REF / 1000)
@pytest.mark.usefixtures("_clock")
def test_report_quoting_a_limit_is_no_stop():
    assert ul.limit_until("Status: DONE\nYou've hit your limit, resets 2pm", REF, "UTC") is None
@pytest.mark.usefixtures("_clock")
def test_long_text_is_no_stop():
    assert ul.limit_until("You've hit your limit " + "x" * 300, REF) is None
@pytest.mark.usefixtures("_clock")
def test_bad_hour_falls_back():
    assert ul.limit_until("5-hour limit reached ∙ resets 25:00", REF, "UTC") == REF + ul.FALLBACK_MS
@pytest.mark.usefixtures("_clock")
def test_corrupt_file_reads_empty():
    p = history.home() / "usage-limits.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{")
    assert ul.active(REF) == {}
    ul.mark("c3", REF + 1000)
    assert ul.active(REF) == {"c3": REF + 1000}
@pytest.mark.usefixtures("_clock")
def test_basic():
    assert ul.limit_until("You've hit your 5-hour limit, resets 2:20pm", REF, "UTC") == 1796826000000
@pytest.mark.usefixtures("_clock")
def test_not_a_limit():
    assert ul.limit_until("PONG", REF) is None
    assert ul.limit_until(None, 1) is None
@pytest.mark.usefixtures("_clock")
def test_mark_active_expiry():
    ul.mark("c3", 1796826000000)
    assert ul.active(REF) == {"c3": 1796826000000}
    assert ul.active(1796826000001) == {}
@pytest.mark.usefixtures("_clock")
def test_clock_and_status_line():
    assert ul.clock(1796826000000, "UTC") == "Dec 09 14:20"
    ul.mark("c3", 1796826000000)
    assert ul.status_line(REF, "UTC") == "accounts limited: c3 until Dec 09 14:20 (usage limit)"
@pytest.mark.usefixtures("_clock")
def test_status_line_none():
    assert ul.status_line(0) is None
@pytest.mark.usefixtures("_clock")
def test_next_day():
    assert ul.limit_until("5-hour limit reached ∙ resets 2pm", 1796828400000, "UTC") == 1796911200000
@pytest.mark.usefixtures("_clock")
def test_zone_in_text_wins():
    t = "Claude usage limit reached. Your limit will reset at 3pm (Europe/Berlin)."
    assert ul.limit_until(t, REF, "UTC") == 1796824800000
@pytest.mark.usefixtures("_clock")
def test_date_form():
    assert ul.limit_until("You've hit your weekly limit · resets Dec 10, 3am", REF, "UTC") == 1796871600000
@pytest.mark.usefixtures("_clock")
def test_epoch_form():
    assert ul.limit_until("Claude AI usage limit reached|1796826000", REF) == 1796826000000
@pytest.mark.usefixtures("_clock")
def test_no_reset_falls_back():
    assert ul.limit_until("You've hit your limit", REF) == REF + 3600000
@pytest.mark.usefixtures("_clock")
def test_noon_midnight():
    assert ul.limit_until("You've hit your limit, resets 12pm", REF, "UTC") == REF + 2 * 3600000
    assert ul.limit_until("You've hit your limit, resets 12am", REF, "UTC") == REF + 14 * 3600000
@pytest.mark.usefixtures("_clock")
def test_mark_drops_expired(monkeypatch):
    ul.mark("a", 10)
    ul.mark("b", 1796826000000)
    data = json.loads((history.home() / "usage-limits.json").read_text())
    assert set(data["accounts"]) == {"b"}
@pytest.mark.usefixtures("_clock")
def test_github_api_rate_limit_is_no_stop():
    assert ul.limit_until("GitHub API rate limit reached", REF, "UTC") is None
    assert ul.limit_until("GitHub API rate limit reached, resets 2pm", REF, "UTC") is None
    assert ul.limit_until("5-hour limit reached ∙ resets 2pm", REF, "UTC") == 1796824800000
    assert ul.limit_until("Claude usage limit reached", REF, "UTC") == REF + ul.FALLBACK_MS
@pytest.mark.usefixtures("_clock")
def test_mark_keeps_the_later_active_reset_and_replaces_an_expired_one():
    week = REF + 7 * 24 * 3600 * 1000
    ul.mark("a", week)
    ul.mark("a", REF + 3600 * 1000)
    assert ul.active() == {"a": week}
    ul.mark("b", 10)
    ul.mark("b", REF + 3600 * 1000)
    assert ul.active()["b"] == REF + 3600 * 1000


# --- from test_usage_limits_why_1864.py -----------------------------------------------------------------------
# #1864: a usage-limits mark carries its reason; status_line groups the accounts by reason.
REF_why1864 = 1796810400000  # Dec 09 10:00 UTC
T1 = 1796826000000  # Dec 09 14:20 UTC
T2 = 1796896800000  # Dec 10 10:00 UTC


@pytest.fixture
def _env_why1864_impl(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(ul.time, "time", lambda: REF_why1864 / 1000)


_TESTS_why1864 = {'test_expired_entry_drops_its_reason', 'test_old_file_without_why', 'test_reason_follows_the_later_time', 'test_reason_stored_and_read', 'test_status_line_groups_by_reason', 'test_status_line_unchanged_without_reasons'}


@pytest.fixture(autouse=True)
def _env_why1864(request):  # autouse for this section's tests only
    if request.function.__name__ in _TESTS_why1864:
        request.getfixturevalue("_env_why1864_impl")

def test_reason_stored_and_read():
    ul.mark("c3", T2, why="subscription unusable")
    ul.mark("c1", T1)
    assert ul.reasons(REF_why1864) == {"c1": "usage limit", "c3": "subscription unusable"}
    data = json.loads(ul._path().read_text())
    assert data["accounts"] == {"c1": T1, "c3": T2} and data["why"] == {"c3": "subscription unusable"}


def test_status_line_groups_by_reason():
    ul.mark("c3", T2, why="subscription unusable")
    ul.mark("c1", T1)
    assert ul.status_line(REF_why1864, "UTC") == "accounts limited: c1 until Dec 09 14:20 (usage limit); c3 until Dec 10 10:00 (subscription unusable)"


def test_status_line_unchanged_without_reasons():
    ul.mark("c3", T1)
    ul.mark("c1", T1)
    assert ul.status_line(REF_why1864, "UTC") == "accounts limited: c1 until Dec 09 14:20, c3 until Dec 09 14:20 (usage limit)"


def test_reason_follows_the_later_time():
    ul.mark("c3", T2, why="subscription unusable")
    ul.mark("c3", T1)
    assert ul.active(REF_why1864) == {"c3": T2} and ul.reasons(REF_why1864) == {"c3": "subscription unusable"}
    ul.mark("c3", T2 + 1)
    assert ul.reasons(REF_why1864) == {"c3": "usage limit"}


def test_expired_entry_drops_its_reason(monkeypatch):
    ul.mark("c3", T1, why="subscription unusable")
    monkeypatch.setattr(ul.time, "time", lambda: (T1 + 1) / 1000)
    ul.mark("c1", T2)
    data = json.loads(ul._path().read_text())
    assert data["accounts"] == {"c1": T2} and data.get("why", {}) == {}


def test_old_file_without_why():
    p = ul._path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"accounts": {"c3": T1}}))
    assert ul.active(REF_why1864) == {"c3": T1} and ul.reasons(REF_why1864) == {"c3": "usage limit"}
