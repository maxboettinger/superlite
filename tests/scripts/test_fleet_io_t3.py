# tests/scripts/test_fleet_io_t3.py - fleet_io and a worker whose T3 interrupt is pending (state "stopping")
import json
import sys
from pathlib import Path

import pytest
from helpers.fleet import io, fleet_io_world as world  # noqa: F401  (the Herdr fake and the world fixture are reused)
from test_fleet_io_seam_2a import fake, no_herdr  # noqa: F401  (a fake t3-kind backend for W1)
from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import fleet_io  # noqa: E402
import fleet  # noqa: E402
import worker_backend as wb  # noqa: E402


@pytest.fixture(autouse=True)
def finishes(monkeypatch):  # fleet.finish_stopping is T10's: record its calls
    calls = []
    monkeypatch.setattr(fleet_io, "finish_stopping", lambda sd: calls.append(str(sd)) or [], raising=False)
    return calls


def edit(world, wid="W1", **fields):
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"][wid].update(fields)
    (world.sd / "fleet.json").write_text(json.dumps(data))


def record(world, wid="W1"):
    return json.loads((world.sd / "fleet.json").read_text())["workers"][wid]


def stopping(world, **extra):
    edit(world, state="stopping", task="T3", sent=world.clock.t[0], **extra)


def test_stopping_refusal(world, fake):
    assert io.stopping_refusal(world.sd, "W1") is None
    stopping(world)
    assert io.stopping_refusal(world.sd, "W1") == f"W1 is stopping: its t3-stop interrupt is pending; send nothing until sl fleet status --plan {world.sd} shows it stopped"
    assert io.stopping_refusal(world.sd, "W9") is None


def test_send_refused_under_lock(world, fake, monkeypatch):
    real = io.fs.locked

    def locked(sd):  # the stop lands between send's first read and its claim
        edit(world, state="stopping", task="T3")
        return real(sd)
    monkeypatch.setattr(io.fs, "locked", locked)
    with pytest.raises(io.hc.HerdrError) as e:
        io.send(world.sd, world.plan, "W1", ["T4"], "/sl/sl", "/sl")
    assert e.value.code == "send_pending" and "is stopping" in e.value.message
    assert fake.of("send") == [] and "pending" not in record(world)
    assert io.claim_send(world.sd, "W1", "T4", 5) == io.stopping_refusal(world.sd, "W1")


def test_late_report_keeps_stopping(world, fake, monkeypatch, capsys):
    stopping(world)
    monkeypatch.setattr(wb, "states", lambda sds, client=None: ({"t3:thr-1": "idle"}, True))
    out = io.wait_runs([world.sd], None, io.SETTLE_MS * 3)
    assert [(r["id"], r["status"]) for r in out] == [("W1", "DONE")]
    assert (world.sd / "fleet" / "reports" / "T3.json").is_file() and (world.sd / "fleet" / "reports" / "T3.md").is_file()
    w = record(world)
    assert (w["state"], w["task"]) == ("stopping", "T3")
    assert io.wait_runs([world.sd], None, 10) == []  # collected: not waited on again


def test_send_text_refused(world, fake, capsys):
    stopping(world)
    why = io.stopping_refusal(world.sd, "W1")
    with pytest.raises(io.hc.HerdrError) as e:
        io.send_text(world.sd, "W1", "x")
    assert e.value.code == "send_pending" and e.value.message == why
    assert io.main(["send", "W1", "--text", "x", "--plan", str(world.plan)]) != 0
    assert why in capsys.readouterr().err and fake.of("send") == []


def test_ask_skips_stopping(world, fake):
    stopping(world)
    assert io._ask(world.sd, "W1", record(world)) is None and fake.of("send") == []


def test_wait_pends_stopping(world, fake, monkeypatch, capsys):
    stopping(world)
    monkeypatch.setattr(wb, "states", lambda sds, client=None: ({"t3:thr-1": "working"}, True))
    assert io.wait_runs([world.sd], None, 10) == []
    assert "TIMEOUT W1" in capsys.readouterr().out
    edit(world, sent=0)  # a stopping worker that was never sent anything is not waited on
    assert io.wait_runs([world.sd], None, 10) == []


def test_wait_finishes_stops(world, fake, monkeypatch, finishes):
    polls = []
    monkeypatch.setattr(wb, "states", lambda sds, client=None: polls.append(1) or ({"t3:thr-1": "working"}, True))
    edit(world, state="busy", task="T3", sent=world.clock.t[0])
    io.wait_runs([world.sd], None, 10)
    assert polls and finishes == []
    stopping(world)
    polls.clear()
    io.wait_runs([world.sd], None, 10)
    assert polls and len(finishes) == len(polls) and {str(Path(c).resolve()) for c in finishes} == {str(world.sd.resolve())}


def test_multi_run_w1_t3(world, fake, monkeypatch, tmp_path, capsys):
    edit(world, state="busy", task="T3", sent=world.clock.t[0])
    sd2 = tmp_path / "proj2" / ".superlite"
    sd2.mkdir(parents=True)
    (sd2 / "fleet.json").write_text(json.dumps({"on": True, "backend": "t3", "next": 2, "workers": {"W1": {
        "name": "sl-proj2-w1", "backend": "t3", "thread": "thr-2", "account": "claude1", "agent": "superlite:implementer", "tier": "sonnet",
        "state": "busy", "task": "T3", "sent": world.clock.t[0], "started": 1000}}}))
    monkeypatch.setattr(wb, "states", lambda sds, client=None: ({"t3:thr-1": "idle", "t3:thr-2": "idle"}, True))
    out = io.wait_runs([world.sd, sd2], None, io.SETTLE_MS * 3)
    assert sorted((r["id"], r["status"], r["run"]) for r in out) == sorted([("W1", "DONE", str(world.sd.resolve())), ("W1", "DONE", str(sd2.resolve()))])
    lines = [x for x in capsys.readouterr().out.splitlines() if " T3 DONE " in x]
    assert len(lines) == 2 and all(x.startswith((f"{world.sd.resolve()}: ", f"{sd2.resolve()}: ")) for x in lines)


def test_one_turn_release_retires(world, fake, monkeypatch):
    edit(world, state="busy", task="T3", sent=world.clock.t[0], one_turn=True)
    stops = []
    monkeypatch.setattr(fleet_io, "stop", lambda sd, ids, *a, **k: stops.append((str(sd), list(ids))))
    monkeypatch.setattr(wb, "states", lambda sds, client=None: ({"t3:thr-1": "idle"}, True))
    out = io.wait_runs([world.sd], None, io.SETTLE_MS * 3)
    assert out[0]["status"] == "DONE" and stops == [(str(world.sd), ["W1"])]
    assert record(world)["state"] == "ready"


def test_wait_drops_stopped_worker(world, fake, monkeypatch, capsys):  # finish_stopping turns a waited worker stopped: the wait ends with one STOPPED line
    stopping(world)
    monkeypatch.setattr(wb, "states", lambda sds, client=None: ({"t3:thr-1": "idle"}, True))

    def finish(sd):
        edit(world, state="stopped", task=None)
        return ["W1 stopped (thread thr-1 idle)"]
    monkeypatch.setattr(fleet_io, "finish_stopping", finish)
    out = io.wait_runs([world.sd], None, io.SETTLE_MS * 20)
    assert [(r["id"], r["status"]) for r in out] == [("W1", "STOPPED")]
    text = capsys.readouterr().out
    assert "W1 W1 STOPPED" in text and "TIMEOUT" not in text


def test_ask_skips_stopped(world, fake):
    edit(world, state="stopped", task=None, sent=world.clock.t[0])
    assert io._ask(world.sd, "W1", record(world)) is None and fake.of("send") == []
