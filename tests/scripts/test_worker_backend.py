# tests/scripts/test_worker_backend.py
import json
import sys
import types
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import fleet  # noqa: E402
import fleet_io  # noqa: E402
import fleet_state as fs  # noqa: E402
import worker_backend as wb  # noqa: E402
from superlite.fleet import adapters as fa  # noqa: E402
from superlite.fleet import panes as _fleet_panes  # noqa: E402
from superlite.fleet import wire as _fleet_wire  # noqa: E402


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
    assert wb.of_run(run_dir(tmp_path, "a")) == "herdr"
    assert wb.of_run(run_dir(tmp_path, "b", backend="t3")) == "t3"
    assert wb.of_run(tmp_path / "none") == "herdr"


def test_of_worker():
    assert wb.of_worker({}) == "herdr"
    assert wb.of_worker({"backend": "t3"}) == "t3"


def test_unknown_backend_raises():
    with pytest.raises(ValueError) as e:
        wb.get("pi")
    assert "herdr" in str(e.value) and "t3" in str(e.value)


def test_registry_holds_herdr_and_t3_and_takes_a_new_backend(monkeypatch):
    """W3.0: get builds the backend through the factory registered under its name; register adds or replaces one."""
    assert list(wb._BACKENDS) == ["herdr", "t3"]
    d = Double()
    herdr = wb.get("herdr", d)
    assert isinstance(herdr, fa.HerdrBackend) and herdr.hc is d
    monkeypatch.setattr(wb, "_BACKENDS", dict(wb._BACKENDS))
    seen = []
    fake = types.SimpleNamespace(name="pi")
    wb.register("pi", lambda client: seen.append(client) or fake)
    assert wb.get("pi", d) is fake and seen == [d]
    wb.register("herdr", lambda client: fake)
    assert wb.get("herdr") is fake


def test_herdr_backend_delegates(tmp_path):
    d = Double()
    w = {"name": "sl-a-w1", "pane_id": "w6:p2", "launch": {"argv": ["--disable-slash-commands"]}}
    assert fa.HerdrBackend(d).stop(tmp_path, "W1", w) == "stopped"
    assert d.calls == [("exit_agent", "sl-a-w1", False), ("close_pane", "w6:p2")]
    for err in ("exit", "close"):
        assert fa.HerdrBackend(Double(error=err)).stop(tmp_path, "W1", w) == "stopped"


def test_herdr_gone_passes_client(tmp_path, monkeypatch):
    got = []
    monkeypatch.setattr(_fleet_panes, "agent_gone", lambda name, client=None: got.append((name, client)) or True)
    d = Double()
    assert fa.HerdrBackend(d).gone(tmp_path, "W1", {"name": "sl-a-w1"}) is True
    assert got == [("sl-a-w1", d)]


def test_herdr_spawn_calls_fleet_spawn(tmp_path, monkeypatch):
    got = []
    monkeypatch.setattr(fleet, "_spawn", lambda *a, **k: got.append((a, k)) or {"id": "W1"})
    r = fa.HerdrBackend(Double()).spawn(tmp_path, "plan", "sonnet", "proj", None, None, "implementer", None, output="x")
    assert r == {"id": "W1"}
    assert got == [((tmp_path, "plan", "sonnet", "proj", None, None, "implementer", None), {"output": "x"})]


def test_herdr_send_took_label_delegate(tmp_path, monkeypatch):
    got = []
    monkeypatch.setattr(_fleet_wire, "_deliver", lambda *a: got.append(("deliver", a)))
    monkeypatch.setattr(_fleet_wire, "took_brief", lambda *a: got.append(("took", a)) or True)
    monkeypatch.setattr(_fleet_wire, "pane_label", lambda *a: got.append(("label", a)) or True)
    b, w = fa.HerdrBackend(Double()), {"name": "sl-a-w1"}
    b.send(tmp_path, "W1", w, "T1", "msg", 5, True, False)
    assert b.took(tmp_path, "W1", w, 7) is True and b.label(tmp_path, "W1", "txt", 9) is True
    assert got == [("deliver", (tmp_path, "W1", "T1", "sl-a-w1", "msg", 5, True, False)), ("took", (tmp_path, "W1", "sl-a-w1", 7)), ("label", (tmp_path, "W1", "txt", 9))]


def test_herdr_states_listed_false_on_error(tmp_path):
    assert fa.HerdrBackend(Double(error=True)).states([tmp_path]) == ({}, False)
    assert fa.HerdrBackend(Double(states={"sl-a-w1": "idle"})).states([tmp_path]) == ({"sl-a-w1": "idle"}, True)


def test_herdr_read_and_blocked(tmp_path):
    d = Double()
    b, w = fa.HerdrBackend(d), {"name": "sl-a-w1"}
    assert b.read(tmp_path, "W1", w, 20, "recent") == "screen"
    assert b.blocked_why(tmp_path, "W1", w) == "screen"
    assert d.calls == [("read_screen", "sl-a-w1", 20, "recent"), ("read_screen", "sl-a-w1", 40, "visible")]


def test_herdr_live(tmp_path, monkeypatch):
    rows = [{"name": "sl-x-w1"}]
    seen = []
    monkeypatch.setattr(fs, "live_by_account", lambda r, own: seen.append((r, own)) or {"c1": 1})
    assert fa.HerdrBackend(Double(rows=rows)).live({"own"}) == {"c1": 1}
    assert seen == [(rows, {"own"})]
    assert fa.HerdrBackend(Double(error=True)).live({"own"}) == {}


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
    real = wb.get
    monkeypatch.setattr(wb, "get", lambda n, c=None: t3 if n == "t3" else real(n, c))
    out = wb.states([sd], Double(states={"sl-a-w1": "idle"}))
    assert out == ({"sl-a-w1": "idle", "t3:thr-1": "working"}, True)


def test_states_calls_herdr_once_without_t3(tmp_path, monkeypatch):
    sds = [run_dir(tmp_path, "a", workers={"W1": {"name": "sl-a-w1", "state": "busy"}}), run_dir(tmp_path, "b", workers={"W1": {"name": "sl-b-w1", "state": "idle"}, "W2": {"backend": "t3", "thread": "t", "state": "stopped"}})]
    built = []
    real = wb.get
    monkeypatch.setattr(wb, "get", lambda n, c=None: built.append(n) or real(n, c))
    d = Double(states={"sl-a-w1": "working"})
    assert wb.states(sds, d) == ({"sl-a-w1": "working"}, True)
    assert d.calls == [("agent_states",)] and built == ["herdr"]


def test_lookup_table(tmp_path):
    t3w = {"backend": "t3", "thread": "thr-1"}
    assert wb.lookup({"t3:thr-1": "idle"}, False, tmp_path, "W1", t3w) == ("idle", True)
    assert wb.lookup({"t3:thr-1": "gone"}, False, tmp_path, "W1", t3w) == (None, True)
    assert wb.lookup({}, True, tmp_path, "W1", t3w) == (None, False)
    assert wb.lookup({"t3:thr-1": "unknown"}, True, tmp_path, "W1", t3w) == (None, False)
    assert wb.lookup({"sl-x-w1": "working"}, True, tmp_path, "W1", {"name": "sl-x-w1"}) == ("working", True)
    assert wb.lookup({}, False, tmp_path, "W1", {"name": "sl-x-w1"}) == (None, False)


def test_live_by_account_adds_t3_only_with_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    built = []
    t3 = FakeT3(live={"c1": 2, "c2": 1})
    real = wb.get
    monkeypatch.setattr(wb, "get", lambda n, c=None: built.append(n) or (t3 if n == "t3" else real(n, c)))
    d = Double(rows=[])
    monkeypatch.setattr(fs, "live_by_account", lambda r, own: {"c1": 1})
    assert wb.live_by_account(set(), d) == {"c1": 1} and built == ["herdr"]
    reg = tmp_path / "home" / "harness" / "workers"
    (reg / "by-thread").mkdir(parents=True)
    assert wb.live_by_account(set(), d) == {"c1": 1}
    (reg / "0123456789abcdef").mkdir()
    assert wb.live_by_account(set(), d) == {"c1": 3, "c2": 1}
