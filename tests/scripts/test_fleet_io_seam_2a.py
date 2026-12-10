# tests/scripts/test_fleet_io_seam_2a.py - fleet_io's callers go through worker_backend (a non-herdr worker never touches herdr)
import json
import sys

import pytest
from helpers.fleet import io, fleet_io_world as world  # noqa: F401  (the Herdr fake and the world fixture are reused)
from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import worker_backend as wb  # noqa: E402


class FakeBackend:
    name = "fake"

    def __init__(self):
        self.calls, self.took_results, self.gone_result, self.read_text = [], [True], False, "Status: DONE"

    def send(self, sd, wid, w, label, msg, sent, was_busy=False, claimed=True):
        self.calls.append(("send", sd, wid, dict(w), label, msg, sent, was_busy, claimed))

    def took(self, sd, wid, w, sent):
        self.calls.append(("took", wid, sent))
        return self.took_results.pop(0) if self.took_results else False

    def gone(self, sd, wid, w):
        self.calls.append(("gone", wid))
        return self.gone_result

    def read(self, sd, wid, w, lines=40, source="visible"):
        self.calls.append(("read", sd, wid, dict(w), lines, source))
        return self.read_text

    def blocked_why(self, sd, wid, w):
        self.calls.append(("blocked_why", wid))
        return "open question in t3://thread/thr-1"

    def label(self, sd, wid, text, timeout_ms=None):
        self.calls.append(("label", wid))
        return True

    def of(self, kind):
        return [c for c in self.calls if c[0] == kind]


@pytest.fixture
def fake(world, monkeypatch):  # W1 is a t3 worker served by the fake backend (lookup keys only the name "t3" by thread); no test here may reach herdr for it
    fb = FakeBackend()
    real = wb.get
    monkeypatch.setattr(wb, "get", lambda n, c=None: fb if n == "t3" else real(n, c))
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W1"].update({"backend": "t3", "thread": "thr-1"})
    del data["workers"]["W1"]["pane_id"]
    (world.sd / "fleet.json").write_text(json.dumps(data))
    fb.world = world
    return fb


def set_busy(world, **extra):
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W1"].update({"state": "busy", "task": "T3", "sent": world.clock.t[0], **extra})
    (world.sd / "fleet.json").write_text(json.dumps(data))


def no_herdr(world):
    return [c for c in world.fh.calls if c[0] in ("prompt", "call", "read_screen", "agent_state")]


def test_send_routes_through_backend(world, fake, capsys):
    io.send(world.sd, world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    (_, sd, wid, rec, label, msg, sent, busy, claimed), = fake.of("send")
    assert (wid, label, sent, busy, claimed) == ("W1", "T3", world.clock.t[0], False, True) and rec["thread"] == "thr-1" and msg.startswith("# Task T3")
    assert "W1 T3 sent" in capsys.readouterr().out and no_herdr(world) == []


def test_send_brief_uses_took(world, fake, tmp_path):
    brief = world.proj / "brief.md"
    brief.write_text("brief")
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W1"].update({"one_turn": True, "role": "writer"})
    (world.sd / "fleet.json").write_text(json.dumps(data))
    fake.took_results = [True]
    assert io.send_brief(world.sd, "W1", brief, "B") == "B"
    assert [c[0] for c in fake.calls if c[0] in ("send", "took")] == ["send", "took"]
    data["workers"]["W1"].pop("sent", None)
    (world.sd / "fleet.json").write_text(json.dumps(data))
    fake.calls.clear()
    fake.took_results = [False, False]
    with pytest.raises(io.hc.HerdrError) as e:
        io.send_brief(world.sd, "W1", brief, "B2")
    assert e.value.code == "brief_not_taken"
    assert [c[0] for c in fake.calls if c[0] in ("send", "took")] == ["send", "took", "send", "took"]


def test_send_text_unclaimed(world, fake):
    io.send_text(world.sd, "W1", "hello")
    (call,) = fake.of("send")
    assert call[2] == "W1" and "hello" in call[5] and call[8] is False and no_herdr(world) == []


def test_ask_non_herdr_sends_once(world, fake):
    set_busy(world)
    w = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert io._ask(world.sd, "W1", w) is True
    (call,) = fake.of("send")
    assert call[5].startswith(io.ASK) and no_herdr(world) == []
    w2 = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert w2["asked"] == w2["sent"]
    assert io._ask(world.sd, "W1", w2) is None and len(fake.of("send")) == 1


def test_wait_states_lookup(world, fake, monkeypatch):
    set_busy(world)
    seen = []
    monkeypatch.setattr(wb, "states", lambda sds, client=None: seen.append(list(sds)) or ({"t3:thr-1": "blocked"}, True))
    out = io.wait_runs([world.sd], None, 10)
    assert out[0]["status"] == "BLOCKED-UI" and seen == [[world.sd.resolve()]]
    assert (world.sd / "fleet" / "screens" / "W1.txt").read_text() == "open question in t3://thread/thr-1"


def test_wait_gone_t3_worker_dead(world, fake, monkeypatch, capsys):
    set_busy(world)
    fake.gone_result = True
    monkeypatch.setattr(wb, "states", lambda sds, client=None: ({"t3:thr-1": "gone"}, True))
    out = io.wait_runs([world.sd], None, 10)
    assert out[0]["status"] == "DEAD" and fake.of("gone") == [("gone", "W1")] and no_herdr(world) == []
    assert "W1 T3 DEAD" in capsys.readouterr().out


def test_wait_unknown_t3_worker_never_probed(world, fake, monkeypatch):
    set_busy(world)
    fake.gone_result = True
    monkeypatch.setattr(wb, "states", lambda sds, client=None: ({"t3:thr-1": "unknown"}, True))
    assert io.wait_runs([world.sd], None, 10) == []
    assert fake.of("gone") == []
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "busy"


def test_pane_label_non_herdr(world, fake):
    assert io.pane_label(world.sd, "W1", "x") is True
    assert fake.of("label") == [("label", "W1")] and no_herdr(world) == []


def test_settle_reads_backend(world, fake, monkeypatch):
    set_busy(world)
    monkeypatch.setattr(wb, "states", lambda sds, client=None: ({"t3:thr-1": "idle"}, True))
    out = io.wait_runs([world.sd], None, io.SETTLE_MS * 3)
    assert out[0]["status"] == "DONE"
    (call,) = fake.of("read")
    assert call[2] == "W1" and call[3]["thread"] == "thr-1" and call[4:] == (80, "recent") and no_herdr(world) == []
