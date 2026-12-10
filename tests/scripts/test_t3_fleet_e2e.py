# tests/scripts/test_t3_fleet_e2e.py: the T3 fleet end to end on the fake t3 (T16)
from __future__ import annotations

import json

import _t3fake
import pytest
from helpers.fleet import fleet, world  # noqa: F401  (world is a fixture; the import also sets sys.path)
from superlite.fleet import panes as _fleet_panes  # noqa: E402
from superlite.fleet import wire as _fleet_wire  # noqa: E402
import fleet_io  # noqa: E402
import t3_ready  # noqa: E402
import t3_registry  # noqa: E402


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
    monkeypatch.setattr(_fleet_panes, "_pause", lambda s: None)
    monkeypatch.setattr(_fleet_wire, "sleep", lambda s: None)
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
