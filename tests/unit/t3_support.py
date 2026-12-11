"""Helpers that more than one unit test module uses (t3)."""
from __future__ import annotations

import copy
import pytest

import _t3fake

from superlite.fleet import panes as fleet_panes, t3_accounts, t3_ready, t3_spawn


# --- t3_spawn -------------------------------------------------------------------------------------------------------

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
    monkeypatch.setattr(fleet_panes, "worker_spec", lambda *a, **k: spec["v"], raising=False)
    monkeypatch.setattr(t3_accounts, "instances", lambda path=None: {"claudeAgent_c1": "/u/.claude-account1"})
    ready = {"v": ("ready", "completed"), "calls": []}

    def wait(address, thread, run, nonce):
        ready["calls"].append((address, thread, run, nonce))
        return ready["v"]

    monkeypatch.setattr(t3_ready, "wait_ready", wait)
    monkeypatch.setattr(fleet_panes, "_launch_line", lambda *a, **k: None)
    world.sd, world.spec, world.ready = sd, spec, ready
    return world


def _go(w, after=None, role="implementer"):
    return t3_spawn.spawn(w.sd, "plan", None, "/r", {}, {}, role, after)
