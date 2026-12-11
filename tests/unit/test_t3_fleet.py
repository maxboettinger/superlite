"""The fleet on the T3 backend: leads, workers, hooks and launcher."""
from __future__ import annotations

import json
import os
import pytest
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

import _t3fake
from helpers import ROOT, SCRIPTS
from helpers.fleet import fleet, REAL, world
from hook_cmd import hook_argv

from unit.fleet_support import _fail_send, _fleet, _rec, _use, _workers, FakeT3, pl
from unit.reporting_support import git, Run, run
from unit.t3_support import _go, env

from superlite.backends import herdr as herdr_client, t3 as t3_client, t3_registry
from superlite.core import accounts, machine_load
from superlite.fleet import (
    adapters as fleet_adapters, cli as fleet_cli, io as fleet_io, panes as fleet_panes, placement as fleet_placement,
    state as fleet_state, t3 as fleet_t3, wire as fleet_wire, opinion_cleanup, t3_accounts, t3_projects, t3_ready,
    worker_backend,
)
from superlite.gitops import trees
from superlite.opinion import git as opinion_git
from superlite.orchestrator import pool


# --- fleet_open_pane_t3_1641 ----------------------------------------------------------------------------------------

T3_W = {"state": "ready", "pane_id": None, "backend": "t3", "thread": "t-1"}


def _seed(world, workers):
    d = fleet.fs.load(world.sd); d["workers"] = workers; d["workspace_id"] = "w6"; fleet.fs.save(world.sd, d)


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_t3_worker_is_no_split_source(world):
    _seed(world, {"W1": {"state": "ready", "pane_id": "w6:p1", "role": "lead"}, "W2": dict(T3_W)})
    world.fh.tab_panes = ["w6:p1"]
    fleet.open_pane(world.sd, "W3", "/p", {}, {"name": "x", "state": "starting"})
    assert ("pane_layout", None) not in world.fh.calls and ("pane_layout", "w6:p1") in world.fh.calls


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_only_t3_workers_open_a_new_workspace(world):
    _seed(world, {"W2": dict(T3_W)})
    fleet.open_pane(world.sd, "W3", "/p", {}, {"name": "x", "state": "starting"})
    names = [c[0] for c in world.fh.calls]
    assert "create_workspace" in names and "pane_layout" not in names


# --- fleet_t3 -------------------------------------------------------------------------------------------------------

NONCE = "0123456789abcdef"
INST = {"claudeAgent_c1": "/d1", "claudeAgent_c4": "/d4"}
LISTING = {"accounts": [{"name": "claude1", "dir": "/d1"}, {"name": "claude4", "dir": "/d4"}]}


@pytest.fixture
def world_fleet_t3(tmp_path, monkeypatch):
    w = _t3fake.install(tmp_path, monkeypatch)
    w.add_project("/r")
    fake = SimpleNamespace(
        instances=lambda path=None: dict(INST),
        account_of_instance=lambda instance, listing, inst=None: {"claudeAgent_c1": "claude1", "claudeAgent_c4": "claude4"}.get(instance),
        live_counts=lambda own, listing, inst=None: {"claude3": 1, "own": sorted(own), "listing": listing, "inst": inst},
    )
    monkeypatch.setitem(sys.modules, "superlite.fleet.t3_accounts", fake)
    monkeypatch.setattr(accounts, "read_listing", lambda env=None: LISTING)
    return w


@pytest.fixture
def sd(tmp_path):
    d = tmp_path / "run" / ".superlite"
    d.mkdir(parents=True)
    return d


def start(title="sl-a-w1 writer " + NONCE):
    return t3_client.thread_start("proj-1", "Reply READY only.", title, "claudeAgent_c1", "sonnet")


def worker(thread, **kw):
    return {"backend": "t3", "thread": thread, "nonce": NONCE, "project": "proj-1", "instance": "claudeAgent_c1", "account": "claude1", "state": "busy", **kw}


def put(sd, **workers):
    data = fleet_state.default()
    data["workers"] = workers
    fleet_state.save(sd, data)


def test_map_status():
    m = fleet_t3.map_status
    assert m({"status": "running"}) == "working"
    assert m({"status": "waiting", "pendingBackgroundTasks": [{"taskId": "b1", "kind": "command"}]}) == "working"
    assert m({"status": "waiting", "pendingBackgroundTasks": []}) == "blocked"
    assert m({"status": "waiting"}) == "blocked"
    assert m({"status": "completed"}) == "idle"
    assert m({"status": "idle"}) == "idle" and m({"status": "interrupted"}) == "idle"
    assert m({"status": "queued"}) == "working"
    assert m({"status": "failed"}) == "blocked" and m({"status": "cancelled"}) == "blocked"


def test_states_one_list_per_project(world_fleet_t3, sd):
    for i in range(3):
        start(f"sl-a-w{i} writer {NONCE}")
    world_fleet_t3.set_thread("thr-1", status="running")
    world_fleet_t3.set_thread("thr-3", status="completed")
    put(sd, W1=worker("thr-1"), W2=worker("thr-2"), W3=worker("thr-3"))
    got = fleet_t3.T3Backend().states([sd])
    assert got == ({"t3:thr-1": "working", "t3:thr-2": "idle", "t3:thr-3": "idle"}, True)
    assert [c[:2] for c in world_fleet_t3.calls()].count(["thread", "list"]) == 1


def test_states_gone_and_unknown(world_fleet_t3, sd):
    start()
    world_fleet_t3.set_thread("thr-1", status="running")
    put(sd, W1=worker("thr-1"), W2=worker("thr-2"), W3=worker("thr-9", state="stopped"))
    assert fleet_t3.T3Backend().states([sd]) == ({"t3:thr-1": "working", "t3:thr-2": "gone"}, True)


def test_instance_switch_moves_account(world_fleet_t3, sd):
    start()
    world_fleet_t3.set_thread("thr-1", status="running", providerInstanceId="claudeAgent_c4")
    put(sd, W1=worker("thr-1"))
    pp = sd / "pool.json"
    pool.save(pp, {"agents": [{"id": "W1", "tier": "sonnet", "account": "claude1", "busy": True}]})
    fleet_t3.T3Backend().states([sd])
    w = fleet_state.load(sd)["workers"]["W1"]
    assert (w["instance"], w["account"]) == ("claudeAgent_c4", "claude4")
    assert pool.find(pool.load(pp), "W1")["account"] == "claude4"


def test_unknown_never_gone(world_fleet_t3, sd, monkeypatch):
    start()
    put(sd, W1=worker("thr-1"), W2=worker("thr-2"))
    monkeypatch.setenv("FAKE_T3_FAIL", "thread list")
    be = fleet_t3.T3Backend()
    assert be.states([sd]) == ({"t3:thr-1": "unknown", "t3:thr-2": "unknown"}, True)
    assert be.gone(sd, "W1", worker("thr-1")) is False


def test_gone(world_fleet_t3, sd):
    start()
    be = fleet_t3.T3Backend()
    assert be.gone(sd, "W2", worker("thr-2")) is True
    assert be.gone(sd, "W1", worker("thr-1")) is False


def test_send(world_fleet_t3, sd, monkeypatch):
    start()
    put(sd, W1=worker("thr-1"))
    fleet_t3.T3Backend().send(sd, "W1", worker("thr-1"), "T1", "msg", 5, False)
    assert ["thread", "send", "thr-1", "-", "--json"] in world_fleet_t3.calls()
    assert world_fleet_t3.state()["threads"]["thr-1"]["messages"][-2]["text"] == "msg"
    assert fleet_state.load(sd)["workers"]["W1"]["run"] == "run-1-2"
    monkeypatch.setenv("FAKE_T3_FAIL", "thread send")
    with pytest.raises(t3_client.T3Error) as e:
        fleet_t3.T3Backend().send(sd, "W1", worker("thr-1"), "T1", "msg", 5, False)
    assert isinstance(e.value, herdr_client.HerdrError)


def test_took_true_label_noop_key(world_fleet_t3, sd):
    be = fleet_t3.T3Backend()
    assert be.took(sd, "W1", worker("thr-1"), 5) is True
    assert be.label(sd, "W1", "T1") is False and world_fleet_t3.calls() == []
    assert be.key(sd, "W1", worker("thr-1")) == "t3:thr-1"


def test_read_last_message(world_fleet_t3, sd):
    start()
    be = fleet_t3.T3Backend()
    assert be.read(sd, "W1", worker("thr-1"), 80, "recent") == "READY"
    world_fleet_t3.set_thread("thr-1", messages=[])
    assert be.read(sd, "W1", worker("thr-1"), 80, "recent") == "(no messages)"


def test_blocked_why(world_fleet_t3, sd):
    start()
    be = fleet_t3.T3Backend()
    assert be.blocked_why(sd, "W1", worker("thr-1")) == "open question in t3://thread/thr-1"
    world_fleet_t3.set_thread("thr-1", link="")
    assert be.blocked_why(sd, "W1", worker("thr-1")) == "open question in thread thr-1"


@pytest.fixture
def entry():
    t3_registry.write(NONCE, {"SUPERLITE_FLEET_WORKER": "W1"}, ["--agent", "superlite:implementer"], {"wid": "W1"})


def test_stop_idle_retires(world_fleet_t3, sd, entry, capsys):
    start()
    assert fleet_t3.T3Backend().stop(sd, "W1", worker("thr-1")) == "stopped"
    assert t3_registry.retired(NONCE) and "t3-stop" not in capsys.readouterr().out


def test_stop_working_prints_line(world_fleet_t3, sd, entry, capsys):
    start()
    world_fleet_t3.set_thread("thr-1", status="running")
    assert fleet_t3.T3Backend().stop(sd, "W1", worker("thr-1")) == "stopping"
    assert capsys.readouterr().out.strip() == "t3-stop: call t3_thread_interrupt threadId=thr-1 stop=true"
    assert not t3_registry.retired(NONCE)


def test_stop_one_turn_final_record(world_fleet_t3, sd, entry, monkeypatch, capsys):
    start()
    world_fleet_t3.set_thread("thr-1", status="running")
    monkeypatch.setattr(fleet_wire, "latest_stop", lambda sd, wid, after: {"agent_id": wid, "t": after + 1})
    assert fleet_t3.T3Backend().stop(sd, "W1", worker("thr-1", one_turn=True, sent=1000)) == "stopped"
    assert t3_registry.retired(NONCE) and "t3-stop" not in capsys.readouterr().out


def test_stop_unknown_is_stopping(world_fleet_t3, sd, entry, monkeypatch, capsys):
    start()
    monkeypatch.setenv("FAKE_T3_FAIL", "thread list")
    assert fleet_t3.T3Backend().stop(sd, "W1", worker("thr-1")) == "stopping"
    assert "t3-stop: call t3_thread_interrupt threadId=thr-1 stop=true" in capsys.readouterr().out
    assert not t3_registry.retired(NONCE)


def test_live_delegates(world_fleet_t3):
    got = fleet_t3.T3Backend().live({"thr-1"})
    assert got["listing"] == LISTING and got["inst"] == INST and got["own"] == ["thr-1"]


def test_spawn_delegates(world_fleet_t3, sd, monkeypatch):
    seen = []
    monkeypatch.setitem(sys.modules, "superlite.fleet.t3_spawn", SimpleNamespace(spawn=lambda *a, **k: seen.append((a, k)) or {"id": "W1"}))
    got = fleet_t3.T3Backend().spawn(sd, "plan.md", None, "/r", {}, {"A": "1"}, "implementer", None, brief=True)
    assert got == {"id": "W1"}
    assert seen == [((sd, "plan.md", None, "/r", {}, {"A": "1"}, "implementer", None), {"brief": True})]


# --- fleet_t3_cli ---------------------------------------------------------------------------------------------------

STOP1 = "t3-stop: call t3_thread_interrupt threadId=thr-1 stop=true"


def _pooled(world):
    return [a["id"] for a in json.loads((world.sd / "pool.json").read_text())["agents"]]


def _no_problems(monkeypatch):
    monkeypatch.setattr(t3_accounts, "launcher_problems", lambda *a, **k: [])


def test_on_default_backend(world, monkeypatch, capsys):
    _no_problems(monkeypatch)
    monkeypatch.setenv("SUPERLITE_HARNESS", "t3")
    assert fleet.main(["on"]) == 0
    assert "fleet: on accounts=auto backend=t3" in capsys.readouterr().err
    assert json.loads((world.sd / "fleet.json").read_text())["backend"] == "t3"
    monkeypatch.setenv("SUPERLITE_HARNESS", "claude-code")
    assert fleet.main(["on"]) == 0
    assert json.loads((world.sd / "fleet.json").read_text())["backend"] == "herdr"
    assert "backend=" not in capsys.readouterr().err
    (world.sd / "fleet.json").unlink()
    for prof in ("t3-child", "t3-unknown"):
        monkeypatch.setenv("SUPERLITE_HARNESS", prof)
        assert fleet.main(["on"]) == 2
        assert capsys.readouterr().err.strip() == f"error: fleet on: this T3 thread is {prof}; fleet runs only in a top-level T3 thread"
        assert not (world.sd / "fleet.json").exists()
        assert fleet.main(["on", "--backend", "herdr"]) == 2
        assert "fleet runs only in a top-level T3 thread" in capsys.readouterr().err
        assert not (world.sd / "fleet.json").exists()


def test_on_backend_flag(world, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_HARNESS", "t3")
    assert fleet.main(["on", "--backend", "herdr"]) == 0
    assert json.loads((world.sd / "fleet.json").read_text())["backend"] == "herdr"
    capsys.readouterr()
    (world.sd / "fleet.json").unlink()
    monkeypatch.setattr(t3_accounts, "launcher_problems", lambda *a, **k: ["claudeAgent_c1: /b/claude-t3 does not run the launcher"])
    assert fleet.main(["on", "--backend", "t3"]) == 2
    assert "claudeAgent_c1: /b/claude-t3 does not run the launcher" in capsys.readouterr().err
    assert not (world.sd / "fleet.json").exists()
    assert fleet.main(["on", "--backend", "pi"]) == 2
    assert capsys.readouterr().err.startswith("error: ")
    assert not (world.sd / "fleet.json").exists()
    _no_problems(monkeypatch)
    monkeypatch.setenv("SUPERLITE_HARNESS", "claude-code")
    assert fleet.main(["on", "--backend", "t3"]) == 0
    assert json.loads((world.sd / "fleet.json").read_text())["backend"] == "t3"


@pytest.mark.parametrize("argv", [
    ["restore"],
    ["resume", "W1", "--text", "x"],
    ["keys", "W1", "Enter"],
    ["run", "--layer", "headless"],
    ["spawn"],
])
def test_refusals_under_t3(world, monkeypatch, capsys, argv):
    _fleet(world, {"W1": _rec()})
    if argv == ["spawn"]:
        monkeypatch.setenv("GH_CONFIG_DIR", "/empty-gh")
    assert fleet.main(argv) == 2
    cap = capsys.readouterr()
    lines = cap.err.strip().splitlines()
    assert len(lines) == 1 and lines[0].startswith("error: ")
    if argv[0] == "run":
        assert "scripts/test_layers.py run headless" in lines[0] and "t3_background_wait" in lines[0]
    assert fleet_state.load(world.sd)["workers"]["W1"]["state"] == "ready"


def test_refusal_table_has_every_command():
    assert set(fleet.T3_REFUSALS) == {"restore", "resume", "keys", "run", "sealed"}  # --machine and --role lead start on Herdr (#1534, #1535)
    assert all(v.startswith("error: ") and "\n" not in v for v in fleet.T3_REFUSALS.values())


def test_stop_stopping(world, monkeypatch, capsys):
    fake = FakeT3("stopping"); _use(monkeypatch, fake)
    _fleet(world, {"W1": _rec(state="busy", task="T1", sent=5)}, pooled=["W1"])
    assert fleet.main(["stop", "W1"]) == 3
    out = capsys.readouterr().out
    assert f"W1 stopping: {STOP1}" in out and "stopped W1" not in out
    w = _workers(world)["W1"]
    assert (w["state"], w["task"]) == ("stopping", "T1")
    assert _pooled(world) == ["W1"]
    assert fleet.stop(world.sd, ["W1"]) == []


def test_stop_idle_t3(world, monkeypatch, capsys):
    fake = FakeT3("stopped"); _use(monkeypatch, fake)
    _fleet(world, {"W1": _rec()}, pooled=["W1"])
    assert fleet.main(["stop", "W1"]) == 0
    assert "stopped W1" in capsys.readouterr().out
    assert _workers(world)["W1"]["state"] == "stopped"
    assert _pooled(world) == []


def test_finish_stopping(world, monkeypatch):
    n1, n2 = t3_registry.new_nonce(), t3_registry.new_nonce()
    for n in (n1, n2):
        t3_registry.write(n, {}, [], {})
    ws = {"W2": _rec(state="stopping", task="T2", thread="thr-2", nonce=n1), "W3": _rec(state="stopping", task="T3", thread="thr-3", nonce=n2)}
    fake = FakeT3(st={"t3:thr-2": "idle", "t3:thr-3": "working"}); _use(monkeypatch, fake)
    _fleet(world, ws, pooled=["W2", "W3"])
    assert fleet.finish_stopping(world.sd) == ["W2 stopped (thread thr-2 idle)", "t3-settle: call t3_thread_organize action=settle threadId=thr-2"]
    got = _workers(world)
    assert (got["W2"]["state"], got["W2"]["task"]) == ("stopped", None)
    assert got["W3"]["state"] == "stopping" and got["W3"]["task"] == "T3"
    assert _pooled(world) == ["W3"]
    assert t3_registry.retired(n1) and not t3_registry.retired(n2)
    assert fleet.finish_stopping(world.sd) == []
    fake.st = {}  # a successful list without the thread: gone
    fake.st = {"t3:thr-3": "gone"}
    assert fleet.finish_stopping(world.sd) == ["W3 stopped (thread thr-3 gone)"]
    assert t3_registry.retired(n2) and _pooled(world) == []


def test_finish_stopping_unknown_keeps_stopping(world, monkeypatch):
    fake = FakeT3(st={"t3:thr-2": "unknown"}); _use(monkeypatch, fake)
    _fleet(world, {"W2": _rec(state="stopping", thread="thr-2")})
    assert fleet.finish_stopping(world.sd) == []
    assert _workers(world)["W2"]["state"] == "stopping"


def test_finish_stopping_runs_once_under_a_race(world, monkeypatch):
    n = t3_registry.new_nonce()
    t3_registry.write(n, {}, [], {})
    retired, inner = [], []
    monkeypatch.setattr(t3_registry, "retire", lambda nonce: retired.append(nonce))

    class Racing(FakeT3):
        def states(self, sds):
            if not inner:  # a second caller finishes the worker between this one's read and write
                inner.append(None)
                inner[0] = fleet.finish_stopping(world.sd)
            return super().states(sds)

    _use(monkeypatch, Racing(st={"t3:thr-2": "idle"}))
    _fleet(world, {"W2": _rec(state="stopping", task="T2", thread="thr-2", nonce=n)}, pooled=["W2"])
    got = [fleet.finish_stopping(world.sd), inner[0]]
    assert sorted(map(len, got)) == [0, 2]  # the winner returns the stopped line and its settle line
    assert retired == [n]


def test_off_waits_for_stopping(world, monkeypatch, capsys):
    fake = FakeT3("stopping"); _use(monkeypatch, fake)
    monkeypatch.setattr(t3_projects, "remove_ours", lambda sd: pytest.fail("projects removed while a worker is stopping"))
    _fleet(world, {"W1": _rec(state="stopping", task="T1")}, pooled=["W1"])
    assert fleet.main(["off"]) == 3
    out = capsys.readouterr().out
    assert f"W1 stopping: {STOP1}" in out and "fleet: off" not in out
    assert fleet_state.is_on(world.sd) and _workers(world)["W1"]["state"] == "stopping"
    assert _pooled(world) == ["W1"]


def test_off_removes_projects(world, monkeypatch, capsys):
    fake = FakeT3("stopped"); _use(monkeypatch, fake)
    monkeypatch.setattr(t3_projects, "remove_ours", lambda sd: ["t3: removed project proj-1 (/r)"])
    _fleet(world, {"W1": _rec()}, pooled=["W1"])
    assert fleet.main(["off"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines.index("t3: removed project proj-1 (/r)") < lines.index("fleet: off")
    assert not fleet_state.is_on(world.sd)


def test_status_t3_line(world, monkeypatch, capsys):
    fake = FakeT3(); _use(monkeypatch, fake)
    _fleet(world, {"W1": _rec(state="busy", task="T1", sent=1 << 60), "W2": _rec(thread="thr-2", name="sl-proj-main-w2")}, pooled=["W1"])
    assert fleet.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "W2 ready account=claude1 thread=thr-2 task=-" in out and "pane=" not in out
    assert "restore:" not in out and "dead:" not in out
    got = _workers(world)
    assert (got["W1"]["state"], got["W1"]["task"]) == ("busy", "T1") and got["W2"]["state"] == "ready"
    fake.is_gone = True
    assert fleet.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "dead: W2" in out and "restore:" not in out
    assert _workers(world)["W2"]["state"] == "stopped"


def test_status_finishes_stopping(world, monkeypatch, capsys):
    fake = FakeT3(st={"t3:thr-2": "idle"}); _use(monkeypatch, fake)
    _fleet(world, {"W2": _rec(state="stopping", thread="thr-2", name="sl-proj-main-w2")})
    assert fleet.main(["status", "--all"]) == 0
    out = capsys.readouterr().out
    assert "W2 stopped (thread thr-2 idle)" in out
    assert _workers(world)["W2"]["state"] == "stopped"


def test_spawn_machine_and_lead_not_refused():  # a remote worker and a lead start on Herdr inside a T3 run (#1534, #1535)
    for argv in (["spawn", "--machine", "local"], ["spawn", "--machine", "box"], ["spawn", "--role", "lead", "--plan", "P"]):
        assert fleet._t3_refusal(argv) is None


# --- t3_fleet_e2e ---------------------------------------------------------------------------------------------------

@pytest.fixture
def t3w(world, tmp_path, monkeypatch):  # noqa: F811
    t3 = _t3fake.install(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_T3_BIND", "1")
    monkeypatch.setenv("SUPERLITE_HARNESS", "t3")
    wrapper = tmp_path / "claude-t3"
    wrapper.write_text("#!/bin/sh\nexec t3-claude-launch \"$@\"\n")
    inst = {f"claudeAgent_{n}": {"driver": "claudeAgent", "enabled": True, "config": {"homePath": f"/u/.claude-account{n}", "binaryPath": str(wrapper)}} for n in (1, 3)}
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"providerInstances": inst}))
    monkeypatch.setenv("SUPERLITE_T3_SETTINGS", str(settings))
    monkeypatch.setattr(fleet_panes, "_pause", lambda s: None)
    monkeypatch.setattr(fleet_wire, "sleep", lambda s: None)
    monkeypatch.setattr(t3_ready, "_sleep", lambda s: None)
    world.t3 = t3
    return world


def _fj(w):
    return json.loads((w.sd / "fleet.json").read_text())


def _stop_record(w, tmp_path, wid, wait=True):  # a stop record whose transcript holds a DONE report
    tr = tmp_path / f"{wid}.jsonl"
    tr.write_text(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "Status: DONE\nbuilt it"}]}}) + "\n")
    with open(w.sd / "metrics.jsonl", "a") as f:
        f.write(json.dumps({"ev": "stop", "t": fleet_io.now_ms() + 1000, "agent_id": wid, "type": "x", "transcript": str(tr), "last": "Status: DONE\nbuilt it"}) + "\n")


def test_t3_fleet_round_trip(t3w, tmp_path, capsys):
    w = t3w
    assert fleet.main(["on"]) == 0
    assert _fj(w)["backend"] == "t3"
    (w.sd / "briefs").mkdir(exist_ok=True)
    brief = w.sd / "briefs" / "notes.md"
    brief.write_text(f"Write the notes.\nOutput: {w.proj}/notes.md\n")
    assert fleet.main(["spawn", "--role", "writer", "--brief", str(brief), "--plan", str(w.sd)]) == 0
    got = _fj(w)["workers"]["W1"]
    assert got["backend"] == "t3" and got["thread"] == "thr-1"
    assert ["thread", "send", "thr-1", "-"] == [c for c in w.t3.calls() if c[:2] == ["thread", "send"]][0][:4]
    nonce = got["nonce"]
    assert not t3_registry.retired(nonce)
    _stop_record(w, tmp_path, "W1")
    w.t3.set_thread("thr-1", status="completed")
    capsys.readouterr()
    assert fleet.main(["wait", "W1", "--plan", str(w.sd)]) == 0
    out = capsys.readouterr().out
    assert "W1" in out and "DONE" in out
    assert _fj(w)["workers"]["W1"]["state"] == "stopped"
    assert t3_registry.retired(nonce)
    assert fleet.main(["off"]) == 0
    assert ["project", "remove", "proj-1", "--force"] in w.t3.calls()
    assert "fleet: off" in capsys.readouterr().out


def test_t3_stop_interrupt_flow(t3w, capsys):
    w = t3w
    assert fleet.main(["on"]) == 0
    assert fleet.main(["spawn", "--role", "implementer", "--plan", str(w.sd)]) == 0
    assert fleet.main(["send", "W1", "T1", "--plan", str(w.plan)]) == 0
    assert _fj(w)["workers"]["W1"]["state"] == "busy"
    nonce = _fj(w)["workers"]["W1"]["nonce"]
    capsys.readouterr()
    assert fleet.main(["stop", "W1", "--plan", str(w.sd)]) == 3
    assert "t3-stop: call t3_thread_interrupt threadId=thr-1 stop=true" in capsys.readouterr().out
    assert _fj(w)["workers"]["W1"]["state"] == "stopping"
    sends = len([c for c in w.t3.calls() if c[:2] == ["thread", "send"]])
    assert fleet.main(["send", "W1", "--text", "x", "--plan", str(w.plan)]) != 0
    assert "W1 is stopping" in capsys.readouterr().err
    assert len([c for c in w.t3.calls() if c[:2] == ["thread", "send"]]) == sends
    w.t3.set_thread("thr-1", status="interrupted")
    assert fleet.main(["status", "--plan", str(w.sd)]) == 0
    assert "W1 stopped" in capsys.readouterr().out
    assert _fj(w)["workers"]["W1"]["state"] == "stopped" and t3_registry.retired(nonce)
    assert json.loads((w.sd / "pool.json").read_text())["agents"] == []


def test_t3_herdr_untouched(world, tmp_path, monkeypatch, capsys):  # noqa: F811
    t3 = _t3fake.install(tmp_path, monkeypatch)
    monkeypatch.delenv("SUPERLITE_HARNESS", raising=False)
    assert fleet.main(["on"]) == 0
    assert _fj(world)["backend"] == "herdr"
    assert t3.calls() == []


# --- t3_launcher ----------------------------------------------------------------------------------------------------
# hooks/t3-claude-launch: steps 1 to 6 of the T3 worker launch, and the probe split in superlite-state.sh.

LAUNCH = ROOT / "hooks" / "t3-claude-launch"
STATE = ROOT / "hooks" / "superlite-state.sh"
BASH_LAUNCHER = shutil.which("bash") or "bash"
GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
SCRUB = ("SUPERLITE_HARNESS", "SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "CLAUDE_CODE_ENTRYPOINT", "T3CODE_THREAD_ID",
         "T3CODE_CLI_PATH", "SUPERLITE_T3_BIN", "SUPERLITE_HOME", "SUPERLITE_STATE_DIR", "SUPERLITE_FLEET_AGENT",
         "SUPERLITE_FINAL_REVIEW", "SUPERLITE_FLEET_ROOT_SESSION")
N = "0123456789abcdef"
TITLE = f"sl-r-main-w1 writer {N}"
TOP = '{"thread":{"threadId":"thr-1","title":"%s","relationshipToParent":null}}'
CHILD = '{"thread":{"threadId":"thr-1","title":"Sub","relationshipToParent":"subagent"}}'


class World:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.bin = tmp / "bin"
        self.bin.mkdir()
        self.home = tmp / "sl"
        self.show = tmp / "show.json"
        self.t3log = tmp / "t3.log"
        self.out = tmp / "claude"
        self.t3 = self._script("t3", f'printf \'%s\\n\' "$*" >> \'{self.t3log}\'\n'
                               f'[ -f \'{self.show}\' ] || exit 1\ncat \'{self.show}\'\n')
        self._script("claude", f'printf \'%s\\n\' "$@" > \'{self.out}.argv\'\nenv > \'{self.out}.env\'\n')

    def _script(self, name: str, body: str) -> Path:
        p = self.bin / name
        p.write_text("#!/bin/bash\n" + body)
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
        return p

    def set_show(self, text: str | None) -> None:
        if text is None:
            self.show.unlink(missing_ok=True)
        else:
            self.show.write_text(text)

    def run(self, *args: str, thread: str | None = "thr-1", **env: str) -> subprocess.CompletedProcess[str]:
        for f in (Path(f"{self.out}.argv"), Path(f"{self.out}.env")):
            f.unlink(missing_ok=True)
        e = {k: v for k, v in os.environ.items() if k not in SCRUB + GIT_VARS}
        e.update(HOME=str(self.tmp / "home"), SUPERLITE_HOME=str(self.home), SUPERLITE_T3_BIN=str(self.t3),
                 PATH=f"{self.bin}:{e['PATH']}")
        if thread is not None:
            e["T3CODE_THREAD_ID"] = thread
        e.update(env)
        return subprocess.run([str(LAUNCH), *args], capture_output=True, text=True, env=e, timeout=30)

    def claude_argv(self) -> list[str] | None:
        p = Path(f"{self.out}.argv")
        return p.read_text().splitlines() if p.exists() else None

    def claude_env(self) -> dict[str, str]:
        p = Path(f"{self.out}.env")
        return dict(line.split("=", 1) for line in p.read_text().splitlines() if "=" in line) if p.exists() else {}

    def t3_calls(self) -> list[str]:
        return self.t3log.read_text().splitlines() if self.t3log.exists() else []

    def cache(self, key: str = "thr-1") -> Path:
        return self.home / "harness" / key

    def entry(self, argv: list[str] | None = None, env: dict[str, str] | None = None, nonce: str = N) -> Path:
        os.environ["SUPERLITE_HOME"] = str(self.home)
        return t3_registry.write(nonce, env if env is not None else {"SUPERLITE_FLEET_WORKER": "W1"},
                         argv if argv is not None else ["--agent", "superlite:writer", "--permission-mode", "default"],
                         {"role": "writer", "wid": "W1"})


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "sl"))
    return World(tmp_path)


def test_no_thread_execs_plain(w: World) -> None:
    r = w.run("--print", "x y", thread=None)
    assert r.returncode == 0, r.stderr
    assert w.claude_argv() == ["--print", "x y"] and w.t3_calls() == []
    r = w.run("--print", SUPERLITE_FLEET_WORKER="W1")
    assert r.returncode == 0, r.stderr
    assert w.claude_argv() == ["--print"] and w.t3_calls() == []


@pytest.mark.parametrize("word", ["t3", "t3-child"])
def test_cached_t3_no_probe(w: World, word: str) -> None:
    w.cache().parent.mkdir(parents=True)
    w.cache().write_text(word + "\n")
    assert w.run("--print").returncode == 0
    assert w.claude_argv() == ["--print"] and w.t3_calls() == []


def test_plain_thread_writes_cache(w: World) -> None:
    w.set_show(TOP % "Fix bug")
    assert w.run("--print").returncode == 0
    assert w.cache().read_text() == "t3\n" and w.claude_argv() == ["--print"]
    w.cache().unlink()
    w.set_show(CHILD)
    assert w.run("--print").returncode == 0
    assert w.cache().read_text() == "t3-child\n"
    w.cache().unlink()
    w.set_show(None)
    r = w.run("--print")
    assert r.returncode == 0 and w.claude_argv() == ["--print"] and not w.cache().exists()


def test_worker_title_binds_and_execs(w: World) -> None:
    w.entry()
    w.set_show(TOP % TITLE)
    r = w.run("--resume", "abc")
    assert r.returncode == 0, r.stderr
    assert w.claude_argv() == ["--resume", "abc", "--agent", "superlite:writer", "--permission-mode", "default"]
    assert w.claude_env()["SUPERLITE_FLEET_WORKER"] == "W1"
    assert (w.home / "harness" / "workers" / N / "thread").read_text() == "thr-1"
    assert (w.home / "harness" / "workers" / "by-thread" / "thr-1").read_text().strip() == N
    assert not w.cache().exists()


def test_resume_uses_binding(w: World) -> None:
    w.entry()
    w.set_show(TOP % TITLE)
    assert w.run("--resume", "abc").returncode == 0
    first = w.claude_argv()
    assert len(w.t3_calls()) == 1
    w.set_show(None)
    assert w.run("--resume", "abc").returncode == 0
    assert w.claude_argv() == first and len(w.t3_calls()) == 1


def test_retired_refuses(w: World) -> None:
    w.entry()
    w.set_show(TOP % TITLE)
    assert w.run().returncode == 0
    t3_registry.retire(N)
    r = w.run("--resume", "abc")
    assert r.returncode == 1 and "retired" in r.stderr and N in r.stderr and w.claude_argv() is None


def test_refuses_foreign_bound(w: World) -> None:
    w.entry()
    assert t3_registry.bind(N, "thr-2")
    w.set_show(TOP % TITLE)
    r = w.run("--print")
    assert r.returncode == 1 and w.claude_argv() is None
    assert len(r.stderr.strip().splitlines()) == 1 and r.stderr.startswith("t3-claude-launch: ")
    assert t3_registry.thread_of(N) == "thr-2"


def test_refuses_unknown_flag_or_env(w: World) -> None:
    d = w.entry()
    w.set_show(TOP % TITLE)
    (d / "argv").write_bytes(b"--agent\0superlite:writer\0--dangerously-skip-permissions\0")
    r = w.run("--print")
    assert r.returncode == 1 and "--dangerously-skip-permissions" in r.stderr and w.claude_argv() is None
    assert len(r.stderr.strip().splitlines()) == 1
    (d / "argv").write_bytes(b"--agent\0superlite:writer\0")
    (d / "env").write_bytes(b"SUPERLITE_FLEET_WORKER=W1\0EVIL=1\0")
    r = w.run("--print")
    assert r.returncode == 1 and "EVIL" in r.stderr and w.claude_argv() is None
    assert not (d / "thread").exists()


def test_flag_value_is_not_a_flag(w: World) -> None:
    w.entry(argv=["--agent", "--weird", "--add-dir", "--x"])
    w.set_show(TOP % TITLE)
    r = w.run("--print")
    assert r.returncode == 0, r.stderr
    assert w.claude_argv() == ["--print", "--agent", "--weird", "--add-dir", "--x"]


def test_permission_flags(w: World) -> None:
    t3 = ["--permission-mode=bypassPermissions", "--allow-dangerously-skip-permissions", "--print"]
    w.entry(argv=["--agent", "superlite:implementer", "--disallowedTools", "AskUserQuestion"])
    w.set_show(TOP % TITLE)
    assert w.run(*t3).returncode == 0
    assert w.claude_argv() == ["--print", "--agent", "superlite:implementer", "--disallowedTools", "AskUserQuestion"]
    # the two-word form goes too
    shutil.rmtree(w.home / "harness")
    w.entry(argv=["--agent", "superlite:implementer"])
    assert w.run("--permission-mode", "bypassPermissions", "--print").returncode == 0
    assert w.claude_argv() == ["--print", "--agent", "superlite:implementer"]
    # a role with its own mode keeps T3's flags and appends its own after them
    shutil.rmtree(w.home / "harness")
    w.entry()
    assert w.run(*t3).returncode == 0
    assert w.claude_argv() == [*t3, "--agent", "superlite:writer", "--permission-mode", "default"]


def test_missing_entry_refuses(w: World) -> None:
    w.set_show(TOP % TITLE)
    r = w.run("--print")
    assert r.returncode == 1 and w.claude_argv() is None and len(r.stderr.strip().splitlines()) == 1


def _list(name: str) -> set[str]:
    text = LAUNCH.read_text()
    m = re.search("^" + name + r"=\(([^)]*)\)", text, re.M)
    assert m, name
    return set(re.sub(r"#[^\n]*", "", m.group(1)).split())


def test_allowlists_match_python() -> None:
    assert _list("SL_ARGV_FLAGS") == set(t3_registry.ARGV_FLAGS)
    assert _list("SL_ENV_KEYS") == set(t3_registry.ENV_KEYS)


def _check(w: World, **env: str) -> subprocess.CompletedProcess[str]:
    e = {k: v for k, v in os.environ.items() if k not in SCRUB + GIT_VARS}
    e.update(HOME=str(w.tmp / "home"), SUPERLITE_HOME=str(w.home), PATH=f"{w.bin}:{e['PATH']}",
             CLAUDE_CODE_ENTRYPOINT="t3-code", T3CODE_THREAD_ID="thr-1", **env)
    return subprocess.run([BASH_LAUNCHER, "-c", f". '{STATE}'; superlite_harness_check; printf %s \"$SL_HARNESS\""],
                          capture_output=True, text=True, env=e, timeout=30)


def test_harness_check_unchanged(w: World) -> None:
    w.set_show(TOP % "Fix bug")
    r = _check(w, SUPERLITE_T3_BIN=str(w.t3))
    assert r.stdout == "t3" and w.cache().read_text() == "t3\n"
    w.cache().unlink()
    w.set_show(CHILD)
    r = _check(w, SUPERLITE_T3_BIN=str(w.t3))
    assert r.stdout == "t3-child" and w.cache().read_text() == "t3-child\n"
    # SUPERLITE_T3_BIN wins over T3CODE_CLI_PATH
    w.cache().unlink()
    w.t3log.unlink()
    r = _check(w, SUPERLITE_T3_BIN=str(w.t3), T3CODE_CLI_PATH=str(w.bin / "nope"))
    assert r.stdout == "t3-child" and len(w.t3_calls()) == 1
    # T3CODE_CLI_PATH alone still works
    w.cache().unlink()
    r = _check(w, T3CODE_CLI_PATH=str(w.t3))
    assert r.stdout == "t3-child"


def test_probe_writes_nothing(w: World) -> None:
    w.set_show(TOP % "Fix bug")
    e = {k: v for k, v in os.environ.items() if k not in SCRUB + GIT_VARS}
    e.update(HOME=str(w.tmp / "home"), SUPERLITE_HOME=str(w.home), SUPERLITE_T3_BIN=str(w.t3), T3CODE_THREAD_ID="thr-1")
    r = subprocess.run([BASH_LAUNCHER, "-c", f". '{STATE}'; superlite_t3_probe; printf '%s|%s' \"$SL_T3_WORD\" \"$SL_T3_TITLE\""],
                       capture_output=True, text=True, env=e, timeout=30)
    assert r.stdout == "t3|Fix bug" and not (w.home / "harness").exists()


def test_long_thread_id_still_binds(w: World) -> None:
    tid = "t" * 300
    w.entry()
    w.set_show(TOP % TITLE)
    r = w.run("--print", thread=tid)
    assert r.returncode == 0, r.stderr
    assert w.claude_argv() == ["--print", "--agent", "superlite:writer", "--permission-mode", "default"]


# --- t3_plan_lead_1535 ----------------------------------------------------------------------------------------------

class NoT3:
    name = "t3"

    def spawn(self, *a, **k):
        raise AssertionError("a lead never starts as a T3 thread")

    def live(self, own):
        return {}


def test_plan_lead_under_t3_starts_in_a_herdr_pane(world, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    (world.sd / "fleet.json").write_text(json.dumps({"on": True, "backend": "t3", "workers": {}}))
    other = tmp_path / "other"
    (other / ".git").mkdir(parents=True)
    (other / ".superlite").mkdir()
    brief = tmp_path / "lead.md"
    brief.write_text("# Lead brief\nBuild the plan in its worktree.\n")
    monkeypatch.setattr(machine_load, "gate", lambda *a, **k: None)
    monkeypatch.setattr(trees, "disk_gate", lambda p: ("ok", "disk: fine"))
    sent = []
    monkeypatch.setattr(fleet_io, "send_brief", lambda sd, wid, b, label="", **k: sent.append((wid, b, label)))
    monkeypatch.setattr(worker_backend, "get", lambda name, client=None: NoT3() if name == "t3" else fleet_adapters.HerdrBackend(client))
    assert fleet_cli.main(["spawn", "--role", "lead", "--plan", str(other / ".superlite"), "--brief", str(brief)]) == 0
    cap = capsys.readouterr()
    assert "Herdr-only" not in cap.err and "W1 lead " in cap.out
    w = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert w["role"] == "lead" and worker_backend.of_worker(w) == "herdr" and w["pane_id"] and w["lead_sd"] == str((other / ".superlite").resolve())
    assert any(c[0] == "start_agent" for c in world.fh.calls)
    assert sent == [("W1", str(brief.resolve()), "lead-other")]


# --- t3_remote_placement_1534 ---------------------------------------------------------------------------------------

def _t3(sd):
    d = fleet_cli.fs.load(sd)
    d["backend"] = "t3"
    fleet_cli.fs.save(sd, d)


def test_placed_returns_the_machine_under_t3(world, monkeypatch):
    monkeypatch.setattr(fleet_placement, "enabled", lambda sd: True)
    monkeypatch.setattr(fleet_placement, "choose", lambda sd, role, project, brief=None: "box")
    (world.sd / "fleet.json").write_text(json.dumps({"on": True, "backend": "t3", "workers": {}}))
    assert fleet_cli._placed(world.sd, "implementer", world.proj) == "box"


def test_placed_spawn_goes_remote_under_t3(pl, capsys):
    _t3(pl.sd)
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert pl.asked == ["research"] and pl.remote == [("research", None, "box", None, str(pl.brief))] and pl.local == []
    assert pl.sent_briefs == ["W1"]
    assert fleet_cli.fs.load(pl.sd)["workers"]["W1"]["machine"] == "box"


def test_machine_flag_starts_the_worker_there_under_t3(pl, capsys):
    _t3(pl.sd)
    assert fleet_cli.main(["spawn", "--machine", "box", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert pl.asked == [] and pl.remote == [("research", None, "box", None, str(pl.brief))] and pl.local == []
    assert "Herdr-only" not in capsys.readouterr().err


def test_dispatch_places_remote_tasks_under_t3(pl, monkeypatch):
    _t3(pl.sd)
    from superlite.fleet import io as fio
    left, blocked = fleet_cli._dispatch_placed(pl.sd, pl.plan, pl.proj, "T1", "fresh tier=sonnet", "sl", fio)
    assert (left, blocked) == ("", False) and pl.remote == [("implementer", "sonnet", "box", "T1", None)] and pl.sends == [("W1", ["T1"])]


def test_placement_names_the_backends_under_t3(pl, monkeypatch, capsys):
    monkeypatch.setattr(fleet_placement, "room", lambda sd, ttl=60.0, now=None: {"box": {"state": "ready", "room": 4}})
    assert fleet_cli.main(["placement"]) == 0
    assert fleet_cli.T3_PLACEMENT not in capsys.readouterr().out
    _t3(pl.sd)
    assert fleet_cli.main(["placement"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "placement: spread" and out[1] == fleet_cli.T3_PLACEMENT and "box: ready room 4" in out


# --- t3_settle_1565 -------------------------------------------------------------------------------------------------
# t3-settle lines: the coordinator settles each T3 thread superlite is done with (#1565).

SETTLE1 = "t3-settle: call t3_thread_organize action=settle threadId=thr-1"


def test_stop_idle_t3_worker_prints_settle(world, monkeypatch, capsys):
    _use(monkeypatch, FakeT3("stopped"))
    _fleet(world, {"W1": _rec()})
    assert fleet.main(["stop", "W1"]) == 0
    out = capsys.readouterr().out
    assert SETTLE1 in out and "t3-stop" not in out


def test_stop_working_t3_worker_prints_no_settle(world, monkeypatch, capsys):
    _use(monkeypatch, FakeT3("stopping"))
    _fleet(world, {"W1": _rec(state="busy", task="T1")})
    assert fleet.main(["stop", "W1"]) == 3
    out = capsys.readouterr().out
    assert "t3-stop" in out and "t3-settle" not in out


def test_finish_stopping_idle_adds_settle(world, monkeypatch):
    _use(monkeypatch, FakeT3(st={"t3:thr-1": "idle"}))
    _fleet(world, {"W1": _rec(state="stopping", task="T1")})
    assert fleet.finish_stopping(world.sd) == ["W1 stopped (thread thr-1 idle)", SETTLE1]


def test_finish_stopping_gone_no_settle(world, monkeypatch):
    _use(monkeypatch, FakeT3(st={"t3:thr-1": "gone"}))
    _fleet(world, {"W1": _rec(state="stopping", task="T1")})
    assert fleet.finish_stopping(world.sd) == ["W1 stopped (thread thr-1 gone)"]


def test_one_turn_release_prints_settle(world, monkeypatch, capsys):
    _use(monkeypatch, FakeT3("stopped"))
    _fleet(world, {"W1": _rec(one_turn=True)})
    fleet_io._stop_worker(world.sd, "W1")
    assert SETTLE1 in capsys.readouterr().out


def test_herdr_stop_prints_no_settle(world, monkeypatch, capsys):
    fake = FakeT3("stopped")
    monkeypatch.setattr(worker_backend, "get", lambda name, client=None: fake if name == "t3" else fleet_adapters.HerdrBackend(client))
    _fleet(world, {"W1": {"name": "sl-x", "state": "ready", "role": "implementer", "pane_id": "w6:p1", "thread": "thr-1"}}, backend="herdr")
    fleet.main(["stop", "W1"])
    assert "t3-settle" not in capsys.readouterr().out


def test_opinion_remove_adds_settle(run):
    rec, t = run.pending()
    ok, lines = opinion_cleanup.clean_one(run.sd, rec)
    assert ok and lines[-1] == t3_client.settle_line(t["threadId"]) and run.state(rec) == "done"


def test_opinion_retry_no_settle(run):
    rec, t = run.pending()
    git(run.root, "worktree", "lock", t["worktreePath"])
    ok, lines = opinion_cleanup.clean_one(run.sd, rec)
    assert not ok and not any("t3-settle" in x for x in lines) and run.state(rec) == "pending"
    git(run.root, "worktree", "unlock", t["worktreePath"])


def test_settle_texts_equal():
    assert t3_client.settle_line("t-9") == "t3-settle: call t3_thread_organize action=settle threadId=t-9"
    assert "t3-stop" not in t3_client.settle_line("x")


# --- t3_settle_followups_1565 ---------------------------------------------------------------------------------------
# t3-settle follow-ups: one formatter, a failed handshake, a lost done move, the dispatch fallback (#1565).

def test_settle_line_text():
    assert t3_client.settle_line("t-1") == "t3-settle: call t3_thread_organize action=settle threadId=t-1"


def test_failed_handshake_prints_settle(env, capsys, monkeypatch):
    seen = []

    def wait(address, thread, run, nonce):
        seen.append(thread)
        return ("no_ready", "") if len(seen) == 1 else ("ready", "")
    monkeypatch.setattr(t3_ready, "wait_ready", wait)
    with pytest.raises(fleet_cli._Slow):
        _go(env)
    _go(env, after=fleet_cli._Slow("W0", "claude2", "slow"))
    out = capsys.readouterr().out
    first, second = seen
    assert first != second
    assert out.count(t3_client.settle_line(first)) == 1 and t3_client.settle_line(second) not in out


@pytest.mark.parametrize("verdict", ["timeout", "blocked"])
def test_stopping_handshake_prints_no_settle(env, capsys, verdict):
    env.ready["v"] = (verdict, "running")
    with pytest.raises(fleet_cli._Slow):
        _go(env)
    out = capsys.readouterr().out
    assert "t3-stop" in out and "t3-settle" not in out


def test_lost_done_move_prints_no_settle(run, monkeypatch):
    rec, t = run.pending()
    real = opinion_cleanup._move
    monkeypatch.setattr(opinion_cleanup, "_move", lambda sd, r, folder=None, **f: False if f.get("state") == "done" else real(sd, r, folder, **f))
    ok, lines = opinion_cleanup.clean_one(run.sd, rec)
    assert ok and not any("t3-settle" in x for x in lines)


def test_dispatch_fallback_keeps_settle_line(pl, capsys, monkeypatch):  # noqa: F811
    _fail_send(pl, monkeypatch, {"W1"})

    def stop(sd, ids=None, **k):
        print("t3-settle: call t3_thread_organize action=settle threadId=t-2")
        print("W9 stopped (thread t-2 idle)")
    monkeypatch.setattr(fleet_io, "stop", stop)
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    out = capsys.readouterr().out
    assert "t3-settle: call t3_thread_organize action=settle threadId=t-2" in out and "W9 stopped" not in out


# --- t3_side_hooks --------------------------------------------------------------------------------------------------
# T5: the T3 profile in record-human-reply, mark-inline-flow, pre-compact, compact-nudge and final-review-check.

ROOT_SIDE_HOOKS = Path(__file__).resolve().parents[2]
HOOKS = ROOT_SIDE_HOOKS / "hooks"
BASH = shutil.which("bash")
SCRUB_SIDE_HOOKS = ("SUPERLITE_HARNESS", "SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "CLAUDE_CODE_ENTRYPOINT",
         "T3CODE_THREAD_ID", "T3CODE_CLI_PATH", "SUPERLITE_HOME", "SUPERLITE_STATE_DIR", "CLAUDE_PLUGIN_ROOT",
         "SUPERLITE_NO_AUTOCOMPACT", "SUPERLITE_FINAL_REVIEW", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
TOP_SIDE_HOOKS = '{"thread":{"threadId":"x","relationshipToParent":null}}'
SUB = '{"thread":{"threadId":"x","relationshipToParent":"subagent"}}'
T3 = {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": "mcp:abc"}
BANNER = "[T3 Code: the agent in T3 thread \"x\" sent this message, not the user.]"


@pytest.fixture
def proj(tmp_path):
    p = tmp_path / "proj"
    (p / ".superlite").mkdir(parents=True)
    return p


def fake_t3(tmp_path, out):
    log = tmp_path / "t3.log"
    script = tmp_path / "fake-t3"
    script.write_text(f"#!/bin/bash\nprintf '%s\\n' \"$*\" >> '{log}'\nprintf '%s' '{out}'\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script, log


def hook(name, tmp_path, proj, payload, **env):
    e = {k: v for k, v in os.environ.items() if k not in SCRUB_SIDE_HOOKS}
    e.update(CLAUDE_PROJECT_DIR=str(proj), SUPERLITE_HOME=str(tmp_path / "home"), **env)
    return subprocess.run([BASH, *hook_argv(name)], input=json.dumps(payload), capture_output=True, text=True,
                          env=e, cwd=str(proj), timeout=30)


def human_run(proj):
    (proj / ".superlite" / "orchestrator.json").write_text(json.dumps({"mode": "human", "approved": False}))


def replies(proj):
    f = proj / ".superlite" / "human-replies.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def prompt(tmp_path, proj, text, **env):
    r = hook("record-human-reply", tmp_path, proj, {"session_id": "s1", "prompt": text}, **env)
    assert (r.returncode, r.stdout) == (0, "")
    return replies(proj)


def test_delegate_brief_never_approves(tmp_path, proj):
    human_run(proj)
    assert prompt(tmp_path, proj, BANNER + "\n\nLooks good, approve") == []


def test_tool_banner_never_approves(tmp_path, proj):
    human_run(proj)
    t = "[T3 Code: this message came through T3 Code's tools, not from the user typing in this chat.] yes"
    assert prompt(tmp_path, proj, t) == []


def test_task_notification_never_approves(tmp_path, proj):
    human_run(proj)
    assert prompt(tmp_path, proj, "<task-notification>\n<status>completed</status> approve") == []


def test_leading_blank_banner(tmp_path, proj):
    human_run(proj)
    assert prompt(tmp_path, proj, "  \n[T3 Code: x] approve") == []


@pytest.mark.parametrize("lead", [r"\u005bT3 Code: x] approve", r"\u000a[T3 Code: x] approve", r"\u003ctask-notification> approve"])
def test_escaped_banner_never_approves(tmp_path, proj, lead):
    human_run(proj)
    raw = '{"session_id":"s1","prompt":"' + lead + '"}'
    e = {k: v for k, v in os.environ.items() if k not in SCRUB_SIDE_HOOKS}
    e.update(CLAUDE_PROJECT_DIR=str(proj), SUPERLITE_HOME=str(tmp_path / "home"))
    subprocess.run([BASH, *hook_argv("record-human-reply")], input=raw, capture_output=True, text=True, env=e,
                   cwd=str(proj), timeout=30)
    assert replies(proj) == []


def test_banner_inside_text_still_counts(tmp_path, proj):
    human_run(proj)
    assert len(prompt(tmp_path, proj, "approve [T3 Code: x]")) == 1


def test_typed_approve_counts(tmp_path, proj):
    human_run(proj)
    (line,) = prompt(tmp_path, proj, "approve")
    assert line["approves"] is True


def test_child_records_nothing(tmp_path, proj):
    human_run(proj)
    assert prompt(tmp_path, proj, "approve", SUPERLITE_HARNESS="t3-child") == []


def test_failed_probe_then_prompt_then_approval(tmp_path, proj):
    human_run(proj)
    fake, log = fake_t3(tmp_path, TOP_SIDE_HOOKS)
    cache = tmp_path / "home" / "harness" / "mcp_abc"
    cache.parent.mkdir(parents=True)
    cache.write_text("t3-unknown\n")
    (line,) = prompt(tmp_path, proj, "approve", **T3, T3CODE_CLI_PATH=str(fake))
    assert line["approves"] is True and cache.read_text() == "t3\n"


def test_repair_to_child_records_nothing(tmp_path, proj):
    human_run(proj)
    fake, log = fake_t3(tmp_path, SUB)
    cache = tmp_path / "home" / "harness" / "mcp_abc"
    cache.parent.mkdir(parents=True)
    cache.write_text("t3-unknown\n")
    assert prompt(tmp_path, proj, "approve", **T3, T3CODE_CLI_PATH=str(fake)) == []
    assert cache.read_text() == "t3-child\n"


def test_inline_marker_not_in_child_or_unknown(tmp_path, proj):
    payload = {"session_id": "s1", "prompt": "/superlite:small fix x"}
    marker = proj / ".superlite" / "inline-flow.json"
    for word in ("t3-child", "t3-unknown"):
        r = hook("mark-inline-flow", tmp_path, proj, payload, SUPERLITE_HARNESS=word)
        assert r.returncode == 0 and not marker.exists()
    r = hook("mark-inline-flow", tmp_path, proj, payload, SUPERLITE_HARNESS="t3")
    assert r.returncode == 0 and json.loads(marker.read_text())["flow"] == "small"


def test_pre_compact_child_silent(tmp_path, proj):
    (proj / ".superlite" / "orchestrator.json").write_text("{}")
    payload = {"session_id": "s1", "hook_event_name": "PreCompact", "trigger": "auto"}
    assert hook("pre-compact", tmp_path, proj, payload).stdout != ""
    r = hook("pre-compact", tmp_path, proj, payload, SUPERLITE_HARNESS="t3-child")
    assert (r.returncode, r.stdout) == (0, "")


def test_compact_nudge_child_silent(tmp_path, proj):
    (proj / ".superlite" / "orchestrator.json").write_text("{}")
    tr = tmp_path / "t.jsonl"
    tr.write_text(json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": 900000}}}) + "\n")
    payload = {"session_id": "s1", "transcript_path": str(tr), "prompt": "hi"}
    loud = hook("compact-nudge", tmp_path, proj, payload)
    r = hook("compact-nudge", tmp_path, proj, payload, SUPERLITE_HARNESS="t3-child")
    assert (r.returncode, r.stdout) == (0, "")
    assert loud.returncode == 0


def test_final_review_child_silent(tmp_path, proj):
    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=proj, check=True,
                       capture_output=True)
    git("init", "-b", "main")
    (proj / "base.txt").write_text("x\n")
    git("add", "-A"); git("commit", "-m", "c")
    git("switch", "-c", "feat")
    for i in range(6):
        (proj / f"f{i}.py").write_text("x\n" * 40)
    git("add", "-A"); git("commit", "-m", "big")
    child = hook("final-review-check", tmp_path, proj, {}, SUPERLITE_HARNESS="t3-child")
    assert (child.returncode, child.stdout) == (0, "")
    assert not (proj / ".superlite" / "final-review-warned").exists()
    loud = hook("final-review-check", tmp_path, proj, {})
    assert json.loads(loud.stdout)["decision"] == "block"


# --- t3_worker_hooks ------------------------------------------------------------------------------------------------
# T3 worker hooks: the MCP note in the worker session note, the registry guard in block-coordinator-edits.

REPO = Path(__file__).resolve().parents[2]
START = str(REPO / "hooks" / "session-start")
GUARD = hook_argv("block-coordinator-edits")
DROP = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_AGENT", "SUPERLITE_FLEET_MCP_NOTE",
        "CLAUDE_ENV_FILE", "SUPERLITE_HOME", "CLAUDE_PID", "SUPERLITE_HARNESS", "CLAUDE_CODE_ENTRYPOINT",
        "T3CODE_THREAD_ID", "T3CODE_CLI_PATH", "CLAUDE_PROJECT_DIR")
WORKER_NOTE = ("You are superlite fleet worker W1 (superlite:implementer). The coordinator sends your task as a "
               "message; build it, then finish with your report. Do not start a superlite run.")
HARNESS_MSG = "T3 thread identity cache"


def _env(tmp_path, **extra):
    env = {k: v for k, v in os.environ.items() if k not in DROP}
    env.update(CLAUDE_PLUGIN_ROOT=str(REPO), HOME=str(tmp_path), SUPERLITE_HOME=str(tmp_path / "home"))
    env.update(extra)
    return env


def _start(tmp_path, **extra):
    cwd = tmp_path / "work"
    cwd.mkdir(exist_ok=True)
    env = _env(tmp_path, SUPERLITE_FLEET_WORKER="W1", **extra)
    stdin = json.dumps({"session_id": "s1", "source": "startup"})
    r = subprocess.run([BASH, START], input=stdin, text=True, capture_output=True, cwd=cwd, env=env)
    assert r.returncode == 0
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def test_worker_note_with_mcp_note(tmp_path):
    assert _start(tmp_path) == WORKER_NOTE
    ctx = _start(tmp_path, SUPERLITE_FLEET_MCP_NOTE="Use the xcode MCP server for builds.")
    assert ctx == WORKER_NOTE + " Use the xcode MCP server for builds."


def test_mcp_note_escaped(tmp_path):
    note = 'Say "hi" and use C:\\tmp'
    assert _start(tmp_path, SUPERLITE_FLEET_MCP_NOTE=note) == WORKER_NOTE + " " + note


def _guard(tmp_path, tool, path, **extra):
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True, exist_ok=True)
    (proj / ".superlite" / "pool.json").write_text("{}")
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    payload = {"tool_name": tool, "tool_input": {key: str(path)}, "cwd": str(proj)}
    payload.update(extra.pop("payload", {}))
    env = _env(tmp_path, CLAUDE_PROJECT_DIR=str(proj), **extra)
    return subprocess.run([BASH, *GUARD], input=json.dumps(payload), text=True, capture_output=True, cwd=proj, env=env)


def _blocked(r):
    assert r.returncode == 2
    assert HARNESS_MSG in r.stderr


def test_worker_edit_into_registry_blocked(tmp_path):
    target = tmp_path / "home" / "harness" / "workers" / "x" / "env"
    worker = {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_FLEET_ROLE": "implementer"}
    for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        _blocked(_guard(tmp_path, tool, target, **worker))
    _blocked(_guard(tmp_path, "Write", target, payload={"agent_id": "a1"}))
    _blocked(_guard(tmp_path, "Write", target, SUPERLITE_HARNESS="t3-child"))
    _blocked(_guard(tmp_path, "Write", tmp_path / "home" / "harness" / "workers" / ".." / "by-thread" / "k", **worker))


def test_worker_other_edit_passes(tmp_path):
    other = tmp_path / "proj" / "src" / "app.py"
    worker = {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_FLEET_ROLE": "implementer"}
    r = _guard(tmp_path, "Write", other, **worker)
    assert r.returncode == 0 and r.stderr == ""
    assert _guard(tmp_path, "Write", tmp_path / "home" / "harness-other" / "x", **worker).returncode == 0
    assert _guard(tmp_path, "Write", other, payload={"agent_id": "a1"}).returncode == 0
    assert _guard(tmp_path, "Write", other, SUPERLITE_HARNESS="t3-child").returncode == 0


def test_mcp_note_control_characters_stay_valid_json(tmp_path):
    ctx = _start(tmp_path, SUPERLITE_FLEET_MCP_NOTE="a\x08b\x1bc\x01d\ne")
    assert ctx == WORKER_NOTE + " abcd\ne"
