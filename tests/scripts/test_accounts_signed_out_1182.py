"""#1182: a usage reading that failed with `not signed in` takes no stored reading when `claude auth status` says the
account is not logged in: the account is signed out, skipped and named; a logged-in or unreadable status keeps #917."""
import json
import os
import stat

import pytest
from test_fleet import world  # noqa: F401
from test_fleet_usage_unknown_917 import ERR, DIRS, unreadable, remember, usage  # noqa: F401
from test_accounts import acc
import fleet

ac = fleet.ac


def status(by_dir, calls=None):
    """A logged_in stub: the bool or None `by_dir` holds for a config dir; records each dir asked."""
    def f(cdir, env=None):
        if calls is not None:
            calls.append(cdir)
        return by_dir.get(cdir)
    return f


def test_signed_out_account_takes_no_stored_reading(world, usage, monkeypatch, capsys):
    remember("claude1", 10, weekly_all=5)
    monkeypatch.setattr(ac, "logged_in", status({DIRS["claude1"]: False}))
    usage["report"] = {"accounts": [unreadable("claude1", 1), acc("claude3", 3, weekly_all=50)]}
    got = {a["name"]: a for a in ac.read_usage()["accounts"]}
    assert got["claude1"]["signed_out"] is True and got["claude1"]["error"] == ERR.format("claude1")
    assert "stale_s" not in got["claude1"]
    line = "claude1: signed out (claude auth status: not logged in; usage: %s); skipped, its stored reading is not used" % ERR.format("claude1")
    assert line in capsys.readouterr().err.splitlines()
    u = {"accounts": list(got.values())}
    assert ac.pick_account(u, ["claude1", "claude3"]) == "claude3"
    assert ac.reasons(u, ["claude1", "claude3"]) == ["claude1: signed out: " + ERR.format("claude1")]


def test_spawn_skips_the_signed_out_account_and_names_it(world, usage, monkeypatch, capsys):
    remember("claude1", 67, weekly_all=5)  # the issue's 67-min-old reading would rank claude1 first
    monkeypatch.setattr(ac, "logged_in", status({DIRS["claude1"]: False}))
    usage["report"] = {"accounts": [unreadable("claude1", 1), acc("claude3", 3, weekly_all=50)]}
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude3"
    err = capsys.readouterr().err
    assert "accounts skipped: claude1 (signed out: %s)" % ERR.format("claude1") in err
    assert "using its reading from" not in err


def test_logged_in_status_keeps_the_917_fallback(world, usage, monkeypatch, capsys):
    remember("claude1", 10, weekly_all=5)
    calls = []
    monkeypatch.setattr(ac, "logged_in", status({DIRS["claude1"]: True}, calls))
    usage["report"] = {"accounts": [unreadable("claude1", 1), acc("claude3", 3, weekly_all=50)]}
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude1"
    assert calls == [DIRS["claude1"]]
    assert f"claude1: usage unreadable ({ERR.format('claude1')}); using its reading from 10 min ago" in capsys.readouterr().err.splitlines()


def test_unreadable_status_keeps_the_917_fallback(world, usage, monkeypatch):
    remember("claude1", 10, weekly_all=5)
    monkeypatch.setattr(ac, "logged_in", status({}))
    usage["report"] = {"accounts": [unreadable("claude1", 1), acc("claude3", 3, weekly_all=50)]}
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude1"


def test_other_errors_never_run_status(world, usage, monkeypatch):
    remember("claude1", 10, weekly_all=5)
    calls = []
    monkeypatch.setattr(ac, "logged_in", status({}, calls))
    for err in ("claude timed out after 30 s", {"code": 401}, 500):
        a = acc("claude1", 1)
        a["error"], a["limits"] = err, []
        usage["report"] = {"accounts": [a, acc("claude3", 3, weekly_all=50)]}
        assert ac.read_usage()["accounts"][0].get("stale_s") is not None
    assert calls == []


def test_error_text_case_and_space(world, usage, monkeypatch):
    monkeypatch.setattr(ac, "logged_in", status({DIRS["claude1"]: False}))
    a = acc("claude1", 1)
    a["error"], a["limits"] = "  Not Signed In with a Claude subscription", []
    usage["report"] = {"accounts": [a, acc("claude3", 3, weekly_all=50)]}
    assert ac.read_usage()["accounts"][0]["signed_out"] is True


def test_coordinators_own_account_signed_out_is_skipped(world, usage, monkeypatch, capsys):
    monkeypatch.setattr(ac, "logged_in", status({DIRS["claude3"]: False}))
    usage["report"] = {"accounts": [acc("claude1", 1, weekly_all=80), unreadable("claude3", 3)]}
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude1"
    assert "usable as the coordinator's own account" not in capsys.readouterr().err


def test_every_account_signed_out_blocks_and_names_each(world, usage, monkeypatch, capsys):
    monkeypatch.setattr(ac, "logged_in", status({DIRS["claude1"]: False, DIRS["claude3"]: False}))
    usage["report"] = {"accounts": [unreadable("claude1", 1), unreadable("claude3", 3)]}
    with pytest.raises(SystemExit) as e:
        fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    out = capsys.readouterr().out.splitlines()
    assert e.value.code == 3 and "BLOCKED: no account with headroom" in out
    assert "claude1: signed out: " + ERR.format("claude1") in out and "claude3: signed out: " + ERR.format("claude3") in out
    assert not any(c[0] == "start_agent" for c in world.fh.calls)


def test_sl_accounts_prints_signed_out(monkeypatch, capsys):
    monkeypatch.setattr(ac, "_run", lambda sub, env: {"accounts": [unreadable("claude1", 1)]} if sub == "usage" else {"accounts": [{"name": "claude1", "dir": DIRS["claude1"]}]})
    monkeypatch.setattr(ac, "logged_in", status({DIRS["claude1"]: False}))
    assert ac.main([]) == 0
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
    assert ac.logged_in("/u/.claude-account1", env) is False and seen.read_text() == "/u/.claude-account1"
    env["FAKE_STATUS"] = json.dumps({"loggedIn": True})
    assert ac.logged_in("/u/.claude-account1", env) is True


def test_logged_in_leaves_the_variable_unset_for_the_default_dir(fake_claude):
    env, seen = fake_claude
    env["FAKE_STATUS"] = json.dumps({"loggedIn": True})
    assert ac.logged_in(os.path.join(env["HOME"], ".claude"), env) is True and seen.read_text() == "unset"


def test_status_noise_or_string_bool_is_unknown(fake_claude):
    env, _ = fake_claude
    for text in ('warning\n{"loggedIn": false}', '{"loggedIn": "false"}', "[]", ""):
        env["FAKE_STATUS"] = text
        assert ac.logged_in("/u/.claude-account1", env) is None


def test_missing_binary_or_gate_off_is_unknown(fake_claude, monkeypatch):
    env, seen = fake_claude
    env["FAKE_STATUS"] = json.dumps({"loggedIn": False})
    assert ac.logged_in("/u/.claude-account1", {**env, "SUPERLITE_CLAUDE_BIN": env["HOME"] + "/missing"}) is None
    monkeypatch.setenv("SUPERLITE_AUTH_STATUS_LIVE", "0")
    assert ac.logged_in("/u/.claude-account1", env) is None and not seen.exists()
