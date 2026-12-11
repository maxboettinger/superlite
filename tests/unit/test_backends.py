"""Worker backends and the herdr client."""
from __future__ import annotations

import json
import pytest
import subprocess
import types
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from _fixtures import FIXTURES
from helpers import SCRIPTS

from unit.reporting_support import FAKE, fake

from superlite.backends import herdr as herdr_client
from superlite.fleet import (
    cli as fleet, adapters as fleet_adapters, io as fleet_io, panes as fleet_panes, state as fleet_state,
    wire as fleet_wire, worker_backend,
)


# --- herdr_client ---------------------------------------------------------------------------------------------------

def test_create_workspace_flags_and_ids(fake, monkeypatch):
    ws, pane = herdr_client.create_workspace("sl:x", "/proj", {"CLAUDE_CONFIG_DIR": "/u/.c1", "SUPERLITE_FLEET_WORKER": "W1"})
    assert (ws, pane) == ("w6", "w6:p1")
    argv = fake()[0]
    assert argv[:5] == ["workspace", "create", "--label", "sl:x", "--cwd"] and argv.count("--env") == 2 and "--no-focus" in argv
    assert "CLAUDE_CONFIG_DIR=/u/.c1" in argv


def test_env_vars_become_repeated_env_flags(fake):
    herdr_client.create_workspace("l", "/p", {"A": "1", "B": "2", "C": ""})
    argv = fake()[0]
    assert argv.count("--env") == 2 and "A=1" in argv and "B=2" in argv and "--no-focus" in argv


def test_split_pane_returns_new_id(fake):
    assert herdr_client.split_pane("w6:p1", "right", "/proj", {}) == "w6:p2"
    assert fake()[0][:4] == ["pane", "split", "w6:p1", "--direction"]


def test_start_agent_ok_and_not_ready(fake, monkeypatch):
    assert herdr_client.start_agent("sl-proj-w1", "w6:p1", ["--agent", "superlite:implementer"]) == "idle"
    argv = fake()[0]; assert "--" in argv and argv[argv.index("--") + 1:] == ["--agent", "superlite:implementer"]
    monkeypatch.setenv("FAKE_HERDR_REPLY", json.dumps({"error": {"code": "agent_not_ready", "message": "blocked during startup"}}))
    with pytest.raises(herdr_client.HerdrError) as e: herdr_client.start_agent("sl-proj-w1", "w6:p1", [])
    assert e.value.code == "agent_not_ready"


def test_prompt_passes_each_until_flag(fake):
    assert herdr_client.prompt("W1", "hi there", ["done", "blocked"], 1000) == "done"
    argv = fake()[0]
    assert argv[:4] == ["agent", "prompt", "W1", "hi there"] and argv.count("--until") == 2 and argv[-2:] == ["--timeout", "1000"]


def test_error_payload_raises_with_code(fake, monkeypatch):
    monkeypatch.setenv("FAKE_HERDR_REPLY", json.dumps({"error": {"code": "agent_prompt_stalled", "message": "no activity"}}))
    with pytest.raises(herdr_client.HerdrError) as e: herdr_client.prompt("W1", "x", ["done"], 10)
    assert (e.value.code, e.value.message) == ("agent_prompt_stalled", "no activity")


def test_nonzero_exit_raises_with_stderr(fake, monkeypatch):
    monkeypatch.setenv("FAKE_HERDR_REPLY", "EXIT 7 boom")
    with pytest.raises(herdr_client.HerdrError) as e: herdr_client.call(["agent", "list"])
    assert e.value.code == "exit" and "boom" in e.value.message


def test_nonzero_exit_with_json_error_keeps_code(fake, monkeypatch):
    monkeypatch.setenv("FAKE_HERDR_REPLY", 'EXIT 3 {"error":{"code":"agent_not_ready","message":"trust"}}')
    with pytest.raises(herdr_client.HerdrError) as e: herdr_client.call(["agent", "list"])
    assert e.value.code == "agent_not_ready" and e.value.message == "trust"


def test_agent_states_maps_name_to_status_and_skips_unnamed_agents(fake):
    assert herdr_client.agent_states() == {"sl-proj-w1": "done", "sl-proj-w2": "working"} and herdr_client.agent_state("sl-proj-w2") == "idle"


def test_read_text_returns_plain_stdout(fake):
    assert "Yes, I trust this folder" in herdr_client.read_screen("W1")
    assert fake()[0][:3] == ["agent", "read", "W1"]


def test_send_keys_wait_close(fake):
    herdr_client.send_keys("W1", ["Down", "Enter"]); assert herdr_client.wait_state("W1", ["idle"], 500) == "idle"
    herdr_client.close_pane("w6:p2"); herdr_client.close_workspace("w6")
    assert [c[:2] for c in fake()] == [["agent", "send-keys"], ["agent", "wait"], ["pane", "close"], ["workspace", "close"]]


def test_missing_binary_is_herdr_error(monkeypatch):
    monkeypatch.setenv("SUPERLITE_HERDR_BIN", "/nonexistent/herdr")
    with pytest.raises(herdr_client.HerdrError) as e: herdr_client.call(["agent", "list"])
    assert e.value.code == "missing"


def test_exit_sends_no_bare_timeout(fake):
    herdr_client.exit_agent("sl-x-w1", slash=True)
    assert fake() == [["agent", "prompt", "sl-x-w1", "/exit"],
                      ["agent", "wait", "sl-x-w1", "--until", "unknown", "--timeout", "10000"]]


def test_exit_wait_error_counts_as_gone(fake, monkeypatch):
    monkeypatch.setenv("FAKE_HERDR_FAIL", "agent wait")
    herdr_client.exit_agent("sl-x-w1", slash=True)
    assert [c[:2] for c in fake()] == [["agent", "prompt"], ["agent", "wait"]]


def test_exit_prompt_error_raises(fake, monkeypatch):
    monkeypatch.setenv("FAKE_HERDR_FAIL", "agent prompt")
    with pytest.raises(herdr_client.HerdrError):
        herdr_client.exit_agent("sl-x-w1", slash=True)
    assert [c[:2] for c in fake()] == [["agent", "prompt"]]


def test_fake_herdr_rejects_bare_timeout(fake):
    bare = subprocess.run([str(FAKE), "agent", "prompt", "X", "hi", "--timeout", "5000"], capture_output=True, text=True)
    assert bare.returncode != 0 and "--timeout requires --wait" in bare.stderr
    ok = subprocess.run([str(FAKE), "agent", "prompt", "X", "hi", "--wait", "--timeout", "5000"], capture_output=True, text=True)
    assert ok.returncode == 0


def test_string_error_is_herdr_error(fake, monkeypatch):
    monkeypatch.setenv("FAKE_HERDR_REPLY", json.dumps({"error": "boom"}))
    with pytest.raises(herdr_client.HerdrError) as e:
        herdr_client.call(["agent", "list"])
    assert e.value.code == "error" and e.value.message == "boom"


def test_list_payload_is_parse_error(fake, monkeypatch):
    monkeypatch.setenv("FAKE_HERDR_REPLY", "[1, 2]")
    with pytest.raises(herdr_client.HerdrError) as e:
        herdr_client.call(["agent", "list"])
    assert e.value.code == "parse"


@pytest.mark.parametrize("call", [
    lambda: herdr_client.create_workspace("l", "/tmp", {}),
    lambda: herdr_client.start_agent("a", "p1", ["x"]),
    lambda: herdr_client.agent_states(),
])
def test_success_reply_without_result_shape_is_parse_error(fake, monkeypatch, call):
    monkeypatch.setenv("FAKE_HERDR_REPLY", '{"result":{}}')
    with pytest.raises(herdr_client.HerdrError) as e:
        call()
    assert e.value.code == "parse"


@pytest.mark.parametrize("name", ["W1", "1w", ".claude-account1", "a" * 33])
def test_start_agent_surfaces_invalid_agent_name_of_herdr_0_9_5(fake, name):
    with pytest.raises(herdr_client.HerdrError) as e: herdr_client.start_agent(name, "w6:p1", [])
    assert e.value.code == "invalid_agent_name"


def test_on_routes_with_machine_flag(fake):
    with herdr_client.on("box"):
        assert herdr_client.agent_state("a") == "idle"
        with herdr_client.on("b"):
            herdr_client.agent_state("a")
        herdr_client.agent_state("a")
        with herdr_client.on(None):
            herdr_client.agent_state("a")
    herdr_client.agent_state("a")
    assert fake() == [["--machine", "box", "agent", "get", "a"], ["--machine", "b", "agent", "get", "a"],
                      ["--machine", "box", "agent", "get", "a"], ["agent", "get", "a"], ["agent", "get", "a"]]


def test_machine_calls_never_prefixed(fake):
    with herdr_client.on("box"):
        assert herdr_client.machines()[0]["label"] == "box"
        assert herdr_client.machine_status("box") == "reachable"
    assert all(c[0] == "machine" for c in fake())


def test_on_restores_after_error(fake):
    with pytest.raises(RuntimeError):
        with herdr_client.on("box"):
            raise RuntimeError("x")
    herdr_client.agent_state("a")
    assert fake() == [["agent", "get", "a"]]


def test_machine_status_unreachable(fake, monkeypatch):
    monkeypatch.setenv("FAKE_HERDR_MACHINE_DOWN", "box")
    assert herdr_client.machine_status("box") == "unreachable: ssh: connect to host box port 22: Connection refused"


def test_machine_status_unknown_machine(fake, monkeypatch):
    monkeypatch.setenv("FAKE_HERDR_REPLY", "[]")
    assert herdr_client.machine_status("zz") == "unknown machine zz"


# --- herdr_client_restore_577 ---------------------------------------------------------------------------------------
# herdr_client helpers a fleet restore needs: session id, all agents, pane existence (#577).

def fake_herdr_client_restore(monkeypatch, result=None, raises=None):
    seen = []

    def call(args, *a, **k):
        seen.append(list(args))
        if raises:
            raise herdr_client.HerdrError(*raises)
        return result

    monkeypatch.setattr(herdr_client, "call", call)
    return seen


def test_session_of_shapes():
    assert herdr_client.session_of({"agent_session": {"kind": "id", "value": "84f86f13-02e3"}}) == "84f86f13-02e3"
    assert herdr_client.session_of({"name": "x"}) is None
    assert herdr_client.session_of({"agent_session": {"value": ""}}) is None


def test_agent_session_reads_agent_get(monkeypatch):
    seen = fake_herdr_client_restore(monkeypatch, {"agent": {"agent_session": {"value": "abc"}}})
    assert herdr_client.agent_session("sl-a-w1") == "abc"
    assert seen == [["agent", "get", "sl-a-w1"]]
    fake_herdr_client_restore(monkeypatch, {"agent": {}})
    assert herdr_client.agent_session("sl-a-w1") is None


def test_all_agents_keeps_unnamed(monkeypatch):
    rows = [{"pane_id": "w5:p9"}, {"name": "sl-a-w1", "pane_id": "w6:p1"}, "junk"]
    seen = fake_herdr_client_restore(monkeypatch, {"agents": rows})
    assert herdr_client.all_agents() == rows[:2]
    assert seen == [["agent", "list"]]


def test_pane_exists_false_on_not_found(monkeypatch):
    seen = fake_herdr_client_restore(monkeypatch, raises=("pane_not_found", "no pane"))
    assert herdr_client.pane_exists("w6:p1") is False
    assert seen == [["pane", "get", "w6:p1"]]
    fake_herdr_client_restore(monkeypatch, {"pane": {}})
    assert herdr_client.pane_exists("w6:p1") is True


@pytest.mark.parametrize("code", ["missing", "timeout"])
def test_pane_exists_reraises_missing_and_timeout(monkeypatch, code):
    fake_herdr_client_restore(monkeypatch, raises=(code, "x"))
    with pytest.raises(herdr_client.HerdrError):
        herdr_client.pane_exists("w6:p1")


# --- worker_backend -------------------------------------------------------------------------------------------------

SCRIPTS_WORKER_BACKEND = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"


class HErr(Exception):
    pass


class Double:
    HerdrError = HErr

    def __init__(self, states=None, rows=None, error=None):
        self.calls = []
        self._states, self._rows, self._error = states or {}, rows or [], error

    def agent_states(self):
        self.calls.append(("agent_states",))
        if self._error:
            raise HErr("x")
        return self._states

    def agents(self):
        if self._error:
            raise HErr("x")
        return self._rows

    def exit_agent(self, name, slash=False):
        self.calls.append(("exit_agent", name, slash))
        if self._error == "exit":
            raise HErr("x")

    def close_pane(self, pane):
        self.calls.append(("close_pane", pane))
        if self._error == "close":
            raise HErr("x")

    def read_screen(self, name, lines=40, source="visible"):
        self.calls.append(("read_screen", name, lines, source))
        return "screen"


def run_dir(tmp_path, name="a", workers=None, **extra):
    sd = tmp_path / name
    sd.mkdir()
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": workers or {}, "next": 1, **extra}))
    return sd


def test_of_run_default_herdr(tmp_path):
    assert worker_backend.of_run(run_dir(tmp_path, "a")) == "herdr"
    assert worker_backend.of_run(run_dir(tmp_path, "b", backend="t3")) == "t3"
    assert worker_backend.of_run(tmp_path / "none") == "herdr"


def test_of_worker():
    assert worker_backend.of_worker({}) == "herdr"
    assert worker_backend.of_worker({"backend": "t3"}) == "t3"


def test_unknown_backend_raises():
    with pytest.raises(ValueError) as e:
        worker_backend.get("pi")
    assert "herdr" in str(e.value) and "t3" in str(e.value)


def test_registry_holds_herdr_and_t3_and_takes_a_new_backend(monkeypatch):
    """W3.0: get builds the backend through the factory registered under its name; register adds or replaces one."""
    assert list(worker_backend._BACKENDS) == ["herdr", "t3"]
    d = Double()
    herdr = worker_backend.get("herdr", d)
    assert isinstance(herdr, fleet_adapters.HerdrBackend) and herdr.hc is d
    monkeypatch.setattr(worker_backend, "_BACKENDS", dict(worker_backend._BACKENDS))
    seen = []
    fake = types.SimpleNamespace(name="pi")
    worker_backend.register("pi", lambda client: seen.append(client) or fake)
    assert worker_backend.get("pi", d) is fake and seen == [d]
    worker_backend.register("herdr", lambda client: fake)
    assert worker_backend.get("herdr") is fake


def test_herdr_backend_delegates(tmp_path):
    d = Double()
    w = {"name": "sl-a-w1", "pane_id": "w6:p2", "launch": {"argv": ["--disable-slash-commands"]}}
    assert fleet_adapters.HerdrBackend(d).stop(tmp_path, "W1", w) == "stopped"
    assert d.calls == [("exit_agent", "sl-a-w1", False), ("close_pane", "w6:p2")]
    for err in ("exit", "close"):
        assert fleet_adapters.HerdrBackend(Double(error=err)).stop(tmp_path, "W1", w) == "stopped"


def test_herdr_gone_passes_client(tmp_path, monkeypatch):
    got = []
    monkeypatch.setattr(fleet_panes, "agent_gone", lambda name, client=None: got.append((name, client)) or True)
    d = Double()
    assert fleet_adapters.HerdrBackend(d).gone(tmp_path, "W1", {"name": "sl-a-w1"}) is True
    assert got == [("sl-a-w1", d)]


def test_herdr_spawn_calls_fleet_spawn(tmp_path, monkeypatch):
    got = []
    monkeypatch.setattr(fleet, "_spawn", lambda *a, **k: got.append((a, k)) or {"id": "W1"})
    r = fleet_adapters.HerdrBackend(Double()).spawn(tmp_path, "plan", "sonnet", "proj", None, None, "implementer", None, output="x")
    assert r == {"id": "W1"}
    assert got == [((tmp_path, "plan", "sonnet", "proj", None, None, "implementer", None), {"output": "x"})]


def test_herdr_send_took_label_delegate(tmp_path, monkeypatch):
    got = []
    monkeypatch.setattr(fleet_wire, "_deliver", lambda *a: got.append(("deliver", a)))
    monkeypatch.setattr(fleet_wire, "took_brief", lambda *a: got.append(("took", a)) or True)
    monkeypatch.setattr(fleet_wire, "pane_label", lambda *a: got.append(("label", a)) or True)
    b, w = fleet_adapters.HerdrBackend(Double()), {"name": "sl-a-w1"}
    b.send(tmp_path, "W1", w, "T1", "msg", 5, True, False)
    assert b.took(tmp_path, "W1", w, 7) is True and b.label(tmp_path, "W1", "txt", 9) is True
    assert got == [("deliver", (tmp_path, "W1", "T1", "sl-a-w1", "msg", 5, True, False)), ("took", (tmp_path, "W1", "sl-a-w1", 7)), ("label", (tmp_path, "W1", "txt", 9))]


def test_herdr_states_listed_false_on_error(tmp_path):
    assert fleet_adapters.HerdrBackend(Double(error=True)).states([tmp_path]) == ({}, False)
    assert fleet_adapters.HerdrBackend(Double(states={"sl-a-w1": "idle"})).states([tmp_path]) == ({"sl-a-w1": "idle"}, True)


def test_herdr_read_and_blocked(tmp_path):
    d = Double()
    b, w = fleet_adapters.HerdrBackend(d), {"name": "sl-a-w1"}
    assert b.read(tmp_path, "W1", w, 20, "recent") == "screen"
    assert b.blocked_why(tmp_path, "W1", w) == "screen"
    assert d.calls == [("read_screen", "sl-a-w1", 20, "recent"), ("read_screen", "sl-a-w1", 40, "visible")]


def test_herdr_live(tmp_path, monkeypatch):
    rows = [{"name": "sl-x-w1"}]
    seen = []
    monkeypatch.setattr(fleet_state, "live_by_account", lambda r, own: seen.append((r, own)) or {"c1": 1})
    assert fleet_adapters.HerdrBackend(Double(rows=rows)).live({"own"}) == {"c1": 1}
    assert seen == [(rows, {"own"})]
    assert fleet_adapters.HerdrBackend(Double(error=True)).live({"own"}) == {}


class FakeT3:
    name = "t3"

    def __init__(self, states=None, live=None):
        self._states, self._live, self.asked = states or ({}, True), live or {}, []

    def states(self, sds):
        self.asked.append(list(sds))
        return self._states

    def live(self, own):
        return self._live


def test_states_merges_t3(tmp_path, monkeypatch):
    sd = run_dir(tmp_path, workers={"W1": {"backend": "t3", "thread": "thr-1", "state": "busy"}})
    t3 = FakeT3(({"t3:thr-1": "working"}, True))
    real = worker_backend.get
    monkeypatch.setattr(worker_backend, "get", lambda n, c=None: t3 if n == "t3" else real(n, c))
    out = worker_backend.states([sd], Double(states={"sl-a-w1": "idle"}))
    assert out == ({"sl-a-w1": "idle", "t3:thr-1": "working"}, True)


def test_states_calls_herdr_once_without_t3(tmp_path, monkeypatch):
    sds = [run_dir(tmp_path, "a", workers={"W1": {"name": "sl-a-w1", "state": "busy"}}), run_dir(tmp_path, "b", workers={"W1": {"name": "sl-b-w1", "state": "idle"}, "W2": {"backend": "t3", "thread": "t", "state": "stopped"}})]
    built = []
    real = worker_backend.get
    monkeypatch.setattr(worker_backend, "get", lambda n, c=None: built.append(n) or real(n, c))
    d = Double(states={"sl-a-w1": "working"})
    assert worker_backend.states(sds, d) == ({"sl-a-w1": "working"}, True)
    assert d.calls == [("agent_states",)] and built == ["herdr"]


def test_lookup_table(tmp_path):
    t3w = {"backend": "t3", "thread": "thr-1"}
    assert worker_backend.lookup({"t3:thr-1": "idle"}, False, tmp_path, "W1", t3w) == ("idle", True)
    assert worker_backend.lookup({"t3:thr-1": "gone"}, False, tmp_path, "W1", t3w) == (None, True)
    assert worker_backend.lookup({}, True, tmp_path, "W1", t3w) == (None, False)
    assert worker_backend.lookup({"t3:thr-1": "unknown"}, True, tmp_path, "W1", t3w) == (None, False)
    assert worker_backend.lookup({"sl-x-w1": "working"}, True, tmp_path, "W1", {"name": "sl-x-w1"}) == ("working", True)
    assert worker_backend.lookup({}, False, tmp_path, "W1", {"name": "sl-x-w1"}) == (None, False)


def test_live_by_account_adds_t3_only_with_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    built = []
    t3 = FakeT3(live={"c1": 2, "c2": 1})
    real = worker_backend.get
    monkeypatch.setattr(worker_backend, "get", lambda n, c=None: built.append(n) or (t3 if n == "t3" else real(n, c)))
    d = Double(rows=[])
    monkeypatch.setattr(fleet_state, "live_by_account", lambda r, own: {"c1": 1})
    assert worker_backend.live_by_account(set(), d) == {"c1": 1} and built == ["herdr"]
    reg = tmp_path / "home" / "harness" / "workers"
    (reg / "by-thread").mkdir(parents=True)
    assert worker_backend.live_by_account(set(), d) == {"c1": 1}
    (reg / "0123456789abcdef").mkdir()
    assert worker_backend.live_by_account(set(), d) == {"c1": 3, "c2": 1}
