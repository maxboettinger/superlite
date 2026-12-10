from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import _t3fake
import pytest
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import accounts  # noqa: E402
from superlite.fleet import wire as _fleet_wire  # noqa: E402
import fleet_io  # noqa: E402
import fleet_state as fs  # noqa: E402
import fleet_t3  # noqa: E402
import herdr_client  # noqa: E402
import pool  # noqa: E402
import t3_client  # noqa: E402
import t3_registry  # noqa: E402

NONCE = "0123456789abcdef"
INST = {"claudeAgent_c1": "/d1", "claudeAgent_c4": "/d4"}
LISTING = {"accounts": [{"name": "claude1", "dir": "/d1"}, {"name": "claude4", "dir": "/d4"}]}


@pytest.fixture
def world(tmp_path, monkeypatch):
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
    data = fs.default()
    data["workers"] = workers
    fs.save(sd, data)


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


def test_states_one_list_per_project(world, sd):
    for i in range(3):
        start(f"sl-a-w{i} writer {NONCE}")
    world.set_thread("thr-1", status="running")
    world.set_thread("thr-3", status="completed")
    put(sd, W1=worker("thr-1"), W2=worker("thr-2"), W3=worker("thr-3"))
    got = fleet_t3.T3Backend().states([sd])
    assert got == ({"t3:thr-1": "working", "t3:thr-2": "idle", "t3:thr-3": "idle"}, True)
    assert [c[:2] for c in world.calls()].count(["thread", "list"]) == 1


def test_states_gone_and_unknown(world, sd):
    start()
    world.set_thread("thr-1", status="running")
    put(sd, W1=worker("thr-1"), W2=worker("thr-2"), W3=worker("thr-9", state="stopped"))
    assert fleet_t3.T3Backend().states([sd]) == ({"t3:thr-1": "working", "t3:thr-2": "gone"}, True)


def test_instance_switch_moves_account(world, sd):
    start()
    world.set_thread("thr-1", status="running", providerInstanceId="claudeAgent_c4")
    put(sd, W1=worker("thr-1"))
    pp = sd / "pool.json"
    pool.save(pp, {"agents": [{"id": "W1", "tier": "sonnet", "account": "claude1", "busy": True}]})
    fleet_t3.T3Backend().states([sd])
    w = fs.load(sd)["workers"]["W1"]
    assert (w["instance"], w["account"]) == ("claudeAgent_c4", "claude4")
    assert pool.find(pool.load(pp), "W1")["account"] == "claude4"


def test_unknown_never_gone(world, sd, monkeypatch):
    start()
    put(sd, W1=worker("thr-1"), W2=worker("thr-2"))
    monkeypatch.setenv("FAKE_T3_FAIL", "thread list")
    be = fleet_t3.T3Backend()
    assert be.states([sd]) == ({"t3:thr-1": "unknown", "t3:thr-2": "unknown"}, True)
    assert be.gone(sd, "W1", worker("thr-1")) is False


def test_gone(world, sd):
    start()
    be = fleet_t3.T3Backend()
    assert be.gone(sd, "W2", worker("thr-2")) is True
    assert be.gone(sd, "W1", worker("thr-1")) is False


def test_send(world, sd, monkeypatch):
    start()
    put(sd, W1=worker("thr-1"))
    fleet_t3.T3Backend().send(sd, "W1", worker("thr-1"), "T1", "msg", 5, False)
    assert ["thread", "send", "thr-1", "-", "--json"] in world.calls()
    assert world.state()["threads"]["thr-1"]["messages"][-2]["text"] == "msg"
    assert fs.load(sd)["workers"]["W1"]["run"] == "run-1-2"
    monkeypatch.setenv("FAKE_T3_FAIL", "thread send")
    with pytest.raises(t3_client.T3Error) as e:
        fleet_t3.T3Backend().send(sd, "W1", worker("thr-1"), "T1", "msg", 5, False)
    assert isinstance(e.value, herdr_client.HerdrError)


def test_took_true_label_noop_key(world, sd):
    be = fleet_t3.T3Backend()
    assert be.took(sd, "W1", worker("thr-1"), 5) is True
    assert be.label(sd, "W1", "T1") is False and world.calls() == []
    assert be.key(sd, "W1", worker("thr-1")) == "t3:thr-1"


def test_read_last_message(world, sd):
    start()
    be = fleet_t3.T3Backend()
    assert be.read(sd, "W1", worker("thr-1"), 80, "recent") == "READY"
    world.set_thread("thr-1", messages=[])
    assert be.read(sd, "W1", worker("thr-1"), 80, "recent") == "(no messages)"


def test_blocked_why(world, sd):
    start()
    be = fleet_t3.T3Backend()
    assert be.blocked_why(sd, "W1", worker("thr-1")) == "open question in t3://thread/thr-1"
    world.set_thread("thr-1", link="")
    assert be.blocked_why(sd, "W1", worker("thr-1")) == "open question in thread thr-1"


@pytest.fixture
def entry():
    t3_registry.write(NONCE, {"SUPERLITE_FLEET_WORKER": "W1"}, ["--agent", "superlite:implementer"], {"wid": "W1"})


def test_stop_idle_retires(world, sd, entry, capsys):
    start()
    assert fleet_t3.T3Backend().stop(sd, "W1", worker("thr-1")) == "stopped"
    assert t3_registry.retired(NONCE) and "t3-stop" not in capsys.readouterr().out


def test_stop_working_prints_line(world, sd, entry, capsys):
    start()
    world.set_thread("thr-1", status="running")
    assert fleet_t3.T3Backend().stop(sd, "W1", worker("thr-1")) == "stopping"
    assert capsys.readouterr().out.strip() == "t3-stop: call t3_thread_interrupt threadId=thr-1 stop=true"
    assert not t3_registry.retired(NONCE)


def test_stop_one_turn_final_record(world, sd, entry, monkeypatch, capsys):
    start()
    world.set_thread("thr-1", status="running")
    monkeypatch.setattr(_fleet_wire, "latest_stop", lambda sd, wid, after: {"agent_id": wid, "t": after + 1})
    assert fleet_t3.T3Backend().stop(sd, "W1", worker("thr-1", one_turn=True, sent=1000)) == "stopped"
    assert t3_registry.retired(NONCE) and "t3-stop" not in capsys.readouterr().out


def test_stop_unknown_is_stopping(world, sd, entry, monkeypatch, capsys):
    start()
    monkeypatch.setenv("FAKE_T3_FAIL", "thread list")
    assert fleet_t3.T3Backend().stop(sd, "W1", worker("thr-1")) == "stopping"
    assert "t3-stop: call t3_thread_interrupt threadId=thr-1 stop=true" in capsys.readouterr().out
    assert not t3_registry.retired(NONCE)


def test_live_delegates(world):
    got = fleet_t3.T3Backend().live({"thr-1"})
    assert got["listing"] == LISTING and got["inst"] == INST and got["own"] == ["thr-1"]


def test_spawn_delegates(world, sd, monkeypatch):
    seen = []
    monkeypatch.setitem(sys.modules, "superlite.fleet.t3_spawn", SimpleNamespace(spawn=lambda *a, **k: seen.append((a, k)) or {"id": "W1"}))
    got = fleet_t3.T3Backend().spawn(sd, "plan.md", None, "/r", {}, {"A": "1"}, "implementer", None, brief=True)
    assert got == {"id": "W1"}
    assert seen == [((sd, "plan.md", None, "/r", {}, {"A": "1"}, "implementer", None), {"brief": True})]
