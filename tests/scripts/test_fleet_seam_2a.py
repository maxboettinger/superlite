# tests/scripts/test_fleet_seam_2a.py: fleet.py reaches workers through the worker_backend seam (T2)
import json
import pytest
from helpers.fleet import acc
from helpers.fleet import fleet, world  # noqa: F401  (world is a fixture; the import also sets sys.path)
from superlite.fleet import panes as _fleet_panes  # noqa: E402
import fleet_state as fs  # noqa: E402
import worker_backend as wb  # noqa: E402
from superlite.fleet import adapters as fa  # noqa: E402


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
    monkeypatch.setattr(wb, "get", lambda name, client=None: fake if name == "fake" else fa.HerdrBackend(client))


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
    monkeypatch.setattr(_fleet_panes, "_hc_call", lambda name, *a: reads.append(name) or {"sl-x-w2": "working"})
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
    monkeypatch.setattr(wb, "live_by_account", lambda own, client=None: seen.append(client) or {"claude2": 3})
    assert fleet.choose_account(world.sd, None, {"HOME": "/u"})[0] == "claude1"
    assert seen == [fleet.hc]


def test_set_on_backend_field(world):
    assert fs.set_on(world.sd, "sl:x", [])["backend"] == "herdr"
    assert fs.set_on(world.sd, "sl:x", [], backend="t3")["backend"] == "t3"
    assert json.loads((world.sd / "fleet.json").read_text())["backend"] == "t3"


def test_fleet_on_stores_herdr_backend(world):
    fleet.main(["on"])
    assert json.loads((world.sd / "fleet.json").read_text())["backend"] == "herdr"


def test_register_pool_backend(world):
    fleet._register_pool(world.sd, "W2", "sonnet", "claude1", backend="t3")
    fleet._register_pool(world.sd, "W3", "sonnet", "claude1")
    ag = {a["id"]: a for a in json.loads((world.sd / "pool.json").read_text())["agents"]}
    assert ag["W2"]["backend"] == "t3" and ag["W2"]["account"] == "claude1" and ag["W3"]["backend"] == "herdr"
