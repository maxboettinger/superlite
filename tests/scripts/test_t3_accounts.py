# tests/scripts/test_t3_accounts.py
from __future__ import annotations

import json
import sys

import _t3fake
import pytest
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import t3_accounts as acc  # noqa: E402
import t3_registry as reg  # noqa: E402

LAUNCHER = "/p/hooks/t3-claude-launch"


@pytest.fixture
def env(tmp_path, monkeypatch):
    world = _t3fake.install(tmp_path, monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("SUPERLITE_T3_SETTINGS", raising=False)
    monkeypatch.delenv("T3CODE_HOME", raising=False)
    return world


def _settings(tmp_path, rows):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"providerInstances": rows}))
    return p


def _rows(binary=None):
    c1 = {"homePath": "~/.claude-account9"} | ({"binaryPath": binary} if binary else {})
    return {"claudeAgent_c1": {"driver": "claudeAgent", "config": c1},
            "claudeAgent": {"driver": "claudeAgent", "config": {}}, "codex": {"driver": "codex"}}


def test_settings_path(tmp_path, monkeypatch, env):
    assert acc.settings_path() == tmp_path / ".t3" / "userdata" / "settings.json"
    monkeypatch.setenv("T3CODE_HOME", "/th")
    assert str(acc.settings_path()) == "/th/userdata/settings.json"
    monkeypatch.setenv("SUPERLITE_T3_SETTINGS", "/s.json")
    assert str(acc.settings_path()) == "/s.json"


def test_instances(tmp_path, env):
    p = _settings(tmp_path, _rows())
    assert acc.instances(p) == {"claudeAgent_c1": str(tmp_path / ".claude-account9"), "claudeAgent": str(tmp_path / ".claude")}


def test_disabled_instance_skipped(tmp_path, env):
    rows = _rows()
    rows["claudeAgent_c1"]["enabled"] = False
    assert list(acc.instances(_settings(tmp_path, rows))) == ["claudeAgent"]


def test_instance_for_dir(tmp_path, env):
    inst = acc.instances(_settings(tmp_path, _rows()))
    assert acc.instance_for_dir("~/.claude-account9", inst) == "claudeAgent_c1"
    assert acc.instance_for_dir("/x", inst) is None


def test_account_of_instance(tmp_path, env):
    inst = acc.instances(_settings(tmp_path, _rows()))
    listing = {"accounts": [{"name": "claude1", "dir": str(tmp_path / ".claude-account9")}]}
    assert acc.account_of_instance("claudeAgent_c1", listing, inst) == "claude1"
    assert acc.account_of_instance("claudeAgent", listing, inst) == str(tmp_path / ".claude")
    assert acc.account_of_instance("nope", listing, inst) is None


def test_launcher_problems(tmp_path, env):
    wrapper = tmp_path / "claude-t3"
    wrapper.write_text("#!/bin/sh\nexec claude \"$@\"\n")
    p = _settings(tmp_path, {"claudeAgent_c1": _rows(str(wrapper))["claudeAgent_c1"]})
    assert acc.launcher_problems(p, LAUNCHER) == [
        f'claudeAgent_c1: {wrapper} does not run {LAUNCHER}; add this line before its exec claude: '
        f'[ -x "{LAUNCHER}" ] && exec "{LAUNCHER}" "$@"']


def test_launcher_ok(tmp_path, env):
    wrapper = tmp_path / "claude-t3"
    wrapper.write_text("#!/bin/sh\n[ -x /p/hooks/t3-claude-launch ] && exec /p/hooks/t3-claude-launch \"$@\"\nexec claude\n")
    launcher = tmp_path / "t3-claude-launch"
    launcher.write_text("#!/bin/sh\n")
    rows = {"claudeAgent_c1": _rows(str(wrapper))["claudeAgent_c1"], "claudeAgent": {"driver": "claudeAgent", "config": {"binaryPath": str(launcher)}}}
    assert acc.launcher_problems(_settings(tmp_path, rows), launcher) == []


def test_settings_unreadable(tmp_path, env):
    missing = tmp_path / "none.json"
    assert acc.instances(missing) == {}
    out = acc.launcher_problems(missing, LAUNCHER)
    assert len(out) == 1 and str(missing) in out[0]
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert acc.instances(bad) == {}
    out = acc.launcher_problems(bad, LAUNCHER)
    assert len(out) == 1 and str(bad) in out[0]


def _worker(n, project, thread, instance="claudeAgent_c3", retired=False):
    reg.write(f"{n:016x}", {}, [], {"instance": instance, "project": project})
    reg.bind(f"{n:016x}", thread)
    if retired:
        reg.retire(f"{n:016x}")


def _threads(world, project, rows):
    pid = world.add_project(project)
    st = world.state()
    for tid, status, inst in rows:
        st["threads"][tid] = {"threadId": tid, "projectId": pid, "title": "t", "status": status, "providerInstanceId": inst,
                              "latestRunId": "r", "link": "", "pendingRequestCount": 0, "pendingBackgroundTasks": [],
                              "runs": 1, "messages": []}
    world.state_file.write_text(json.dumps(st))
    return pid


def test_live_counts(tmp_path, env):
    inst = {"claudeAgent_c3": "/d3"}
    listing = {"accounts": [{"name": "claude3", "dir": "/d3"}]}
    pid = _threads(env, "/proj", [("thr-1", "running", "claudeAgent_c3"), ("thr-2", "completed", "claudeAgent_c3"),
                                  ("thr-9", "running", "claudeAgent_c3")])
    _worker(1, pid, "thr-1")
    _worker(2, pid, "thr-2")
    _worker(9, pid, "thr-9")
    assert acc.live_counts({"thr-9"}, listing, inst) == {"claude3": 1}


def test_live_counts_lists_project_once(tmp_path, env, monkeypatch):
    inst = {"claudeAgent_c3": "/d3"}
    pid = _threads(env, "/proj", [(f"thr-{i}", "running", "claudeAgent_c3") for i in (1, 2, 3)])
    for i in (1, 2, 3):
        _worker(i, pid, f"thr-{i}")
    assert acc.live_counts(set(), None, inst) == {"/d3": 3}
    assert [c[:2] for c in env.calls() if c[0] == "thread"] == [["thread", "list"]]
    monkeypatch.setenv("FAKE_T3_FAIL", "thread list")
    assert acc.live_counts(set(), None, inst) == {}


def test_live_counts_retired_skipped(tmp_path, env):
    pid = _threads(env, "/proj", [("thr-1", "running", "claudeAgent_c3")])
    _worker(1, pid, "thr-1", retired=True)
    assert acc.live_counts(set(), None, {"claudeAgent_c3": "/d3"}) == {}


def test_launcher_problems_no_claude_instance(tmp_path, env):
    out = acc.launcher_problems(_settings(tmp_path, {"codex": {"driver": "codex"}}), LAUNCHER)
    assert len(out) == 1 and "no enabled Claude instance" in out[0]
    off = {"claudeAgent": {"driver": "claudeAgent", "enabled": False, "config": {}}}
    assert len(acc.launcher_problems(_settings(tmp_path, off), LAUNCHER)) == 1
