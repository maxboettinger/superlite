# tests/scripts/test_t3_spawn.py
from __future__ import annotations

import copy
import json
import sys

import _t3fake
import pytest
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from superlite.fleet import panes as _fleet_panes  # noqa: E402
import fleet  # noqa: E402
import fleet_state as fs  # noqa: E402
import t3_accounts  # noqa: E402
import t3_client  # noqa: E402
import t3_ready  # noqa: E402
import t3_registry as reg  # noqa: E402
import t3_spawn  # noqa: E402

STOP = "t3-stop: call t3_thread_interrupt threadId=thr-1 stop=true"


def _spec(**over):
    spec = {"wid": "W1", "name": "sl-r-main-w1", "account": "claude1", "cdir": "/u/.claude-account1", "shared": "claude1",
            "agent": "superlite:implementer", "model": "sonnet", "effort": None,
            "launch": {"prime": True, "pool": True, "one_turn": False},
            "argv": ["--agent", "superlite:implementer", "--model", "sonnet", "--strict-mcp-config"],
            "wenv": {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_FLEET_ROLE": "implementer", "CLAUDE_CONFIG_DIR": "/u/.claude-account1"},
            "cwd": "/r", "record": {"name": "sl-r-main-w1", "account": "claude1", "state": "starting", "role": "implementer",
                                    "one_turn": False, "launch": {"argv": [], "env": {}, "cwd": "/r"}},
            "names": [], "note": "", "prime": "prime.md", "solo": False, "pool_tier": "sonnet", "tail": ""}
    return {**copy.deepcopy(spec), **over}


@pytest.fixture
def env(tmp_path, monkeypatch):
    world = _t3fake.install(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_T3_BIND", "1")
    sd = tmp_path / "r" / ".superlite"
    sd.mkdir(parents=True)
    spec = {"v": _spec()}
    monkeypatch.setattr(_fleet_panes, "worker_spec", lambda *a, **k: spec["v"], raising=False)
    monkeypatch.setattr(t3_accounts, "instances", lambda path=None: {"claudeAgent_c1": "/u/.claude-account1"})
    ready = {"v": ("ready", "completed"), "calls": []}

    def wait(address, thread, run, nonce):
        ready["calls"].append((address, thread, run, nonce))
        return ready["v"]

    monkeypatch.setattr(t3_ready, "wait_ready", wait)
    monkeypatch.setattr(_fleet_panes, "_launch_line", lambda *a, **k: None)
    world.sd, world.spec, world.ready = sd, spec, ready
    return world


def _go(w, after=None, role="implementer"):
    return t3_spawn.spawn(w.sd, "plan", None, "/r", {}, {}, role, after)


def _starts(w):
    return [c for c in w.calls() if c[:2] == ["thread", "start"]]


def _stdin(w):
    return w.state()["threads"]["thr-1"]["messages"][0]["text"]


def _entry():
    return reg.entries()[0]


def test_spawn_ok(env, capsys):
    out = _go(env)
    assert out == {"id": "W1", "account": "claude1", "thread": "thr-1", "agent": "superlite:implementer", "model": "sonnet", "role": "implementer"}
    assert capsys.readouterr().out.strip() == "W1 account=claude1 thread=thr-1 agent=superlite:implementer"
    nonce = env.ready["calls"][0][3]
    call = _starts(env)[0]
    assert call[:4] == ["thread", "start", "proj-1", "-"]
    assert call[call.index("--title") + 1] == f"sl-r-main-w1 implementer {nonce}"
    assert call[call.index("--provider") + 1] == "claudeAgent_c1" and call[call.index("--model") + 1] == "sonnet"
    assert "--option" not in call and call[-1] == "--json"
    assert _stdin(env) == f"Read {env.sd.resolve() / 'prime.md'}, then reply READY"
    assert env.ready["calls"] == [("proj-1", "thr-1", "run-1-1", nonce)]
    d = reg.root() / nonce
    assert (d / "argv").read_bytes().split(b"\0")[:3] == [b"--agent", b"superlite:implementer", b"--strict-mcp-config"]
    assert b"CLAUDE_CONFIG_DIR" not in (d / "env").read_bytes()
    assert json.loads((d / "meta").read_text())["instance"] == "claudeAgent_c1"
    w = fs.load(env.sd)["workers"]["W1"]
    assert (w["backend"], w["thread"], w["nonce"], w["project"], w["instance"], w["state"]) == ("t3", "thr-1", nonce, "proj-1", "claudeAgent_c1", "ready")
    pool = json.loads((env.sd / "pool.json").read_text())
    assert [a["backend"] for a in pool["agents"] if a["id"] == "W1"] == ["t3"]


def test_one_turn_handshake(env, capsys):
    env.spec["v"] = _spec(launch={"prime": False, "pool": False, "one_turn": True})
    _go(env, role="writer")
    assert _stdin(env) == t3_spawn.ONE_TURN_HANDSHAKE
    assert not (env.sd / "pool.json").exists()
    assert fs.load(env.sd)["workers"]["W1"]["state"] == "ready"
    assert "role=writer" in capsys.readouterr().out


def test_effort_passed(env):
    env.spec["v"] = _spec(effort="high")
    _go(env)
    call = _starts(env)[0]
    assert call[call.index("--option") + 1] == "effort=high"


def test_mcp_note_env(env):
    env.spec["v"] = _spec(note="use xcode")
    _go(env)
    assert b"SUPERLITE_FLEET_MCP_NOTE=use xcode" in (reg.root() / env.ready["calls"][0][3] / "env").read_bytes()


def test_unbound_is_slow(env, capsys):
    env.ready["v"] = ("unbound", "completed")
    with pytest.raises(fleet._Slow) as e:
        _go(env)
    assert not isinstance(e.value, fleet._SignedOut)
    nonce = env.ready["calls"][0][3]
    assert fs.load(env.sd)["workers"]["W1"]["state"] == "stopped"
    assert reg.retired(nonce)
    assert [c for c in env.calls() if c[:2] == ["thread", "send"]] == []
    assert "t3-stop" not in capsys.readouterr().out


@pytest.mark.parametrize("verdict", [("timeout", "running"), ("blocked", "waiting")])
def test_timeout_marked_stopping(env, capsys, verdict):
    env.ready["v"] = verdict
    with pytest.raises(fleet._Slow):
        _go(env)
    assert fs.load(env.sd)["workers"]["W1"]["state"] == "stopping"
    assert STOP in capsys.readouterr().out.splitlines()
    assert reg.retired(env.ready["calls"][0][3])


def test_no_ready_stopped(env, capsys):
    env.ready["v"] = ("no_ready", "completed")
    with pytest.raises(fleet._Slow):
        _go(env)
    assert fs.load(env.sd)["workers"]["W1"]["state"] == "stopped"
    assert "t3-stop" not in capsys.readouterr().out


def test_signed_out(env):
    env.ready["v"] = ("signed_out", "Please run /login")
    with pytest.raises(fleet._SignedOut):
        _go(env)
    assert "claude1" in fs.load(env.sd)["signed_out"]
    assert fs.load(env.sd)["workers"]["W1"]["state"] == "stopped"


def test_second_failure_blocked(env, capsys):
    env.ready["v"] = ("no_ready", "completed")
    with pytest.raises(SystemExit) as e:
        _go(env, after=fleet._Slow("W0", "claude2", "slow"))
    assert e.value.code == 3
    assert capsys.readouterr().out.startswith("BLOCKED: W1 ")


def test_start_failure_retires(env, monkeypatch):
    monkeypatch.setenv("FAKE_T3_FAIL", "thread start")
    with pytest.raises(fleet._Slow):
        _go(env)
    assert "W1" not in fs.load(env.sd)["workers"]
    assert reg.entries()[0]["retired"] is True
    assert env.ready["calls"] == []


def test_spawn_records_project_in_meta(env):
    _go(env)
    assert _entry()["meta"]["project"] == "proj-1"


def test_spawn_worker_counted_by_live_counts(env):
    _go(env)
    env.set_thread("thr-1", status="running", providerInstanceId="claudeAgent_c1")
    inst = {"claudeAgent_c1": "/u/.claude-account1"}
    listing = {"accounts": [{"name": "claude1", "dir": "/u/.claude-account1"}]}
    assert t3_accounts.live_counts(set(), listing, inst) == {"claude1": 1}
