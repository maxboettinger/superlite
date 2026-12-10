# tests/scripts/test_fleet_send_delivery_1293.py
"""A timed-out `fleet send` says whether the prompt landed, and a repeat of the same label is refused (#1293)."""
import json
import threading
import time
import types

import pytest
from helpers.fleet import io, fleet_io_world as world  # noqa: F401  (world is a fixture)
from superlite.fleet import wire as _fleet_wire  # noqa: E402

LATE = "herdr agent prompt timed out"
REFUSAL = "already has B queued or running"
UNKNOWN = f"W1 B delivery unknown (Herdr: {LATE}); a resend of B is refused until W1 reports or sl fleet stop W1"


@pytest.fixture(autouse=True)
def no_delivery_pause(monkeypatch):
    monkeypatch.setattr(_fleet_wire, "DELIVERY_MS", 0, raising=False)


def setup(world, *outcomes, state="idle", screen=""):
    """Prompt takes OUTCOMES in order, then "working"; agent_state answers STATE. Returns (prompt records, brief)."""
    records, queue = [], list(outcomes)

    def prompt(name, text, until, timeout_ms):
        records.append((name, text))
        o = queue.pop(0) if queue else "working"
        if isinstance(o, Exception):
            raise o
        return o

    def agent_state(name):
        world.fh.calls.append(("agent_state", name))
        return state

    world.fh.prompt, world.fh.agent_state, world.fh.screen = prompt, agent_state, screen
    brief = world.sd / "briefs" / "b.md"
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text("brief")
    return records, brief


def late(world):
    return world.fh.HerdrError("timeout", LATE)


def worker(world, wid="W1"):
    return json.loads((world.sd / "fleet.json").read_text())["workers"][wid]


def setw(world, wid="W1", **kw):
    p = world.sd / "fleet.json"
    data = json.loads(p.read_text())
    data["workers"][wid].update(kw)
    p.write_text(json.dumps(data))


def stop_record(world, t, wid="W1", **extra):
    with (world.sd / "metrics.jsonl").open("a") as f:
        f.write(json.dumps({"ev": "stop", "t": t, "agent_id": wid, "type": "x", "transcript": "", "last": "", **extra}) + "\n")


def cli(world, brief, label="B"):
    return io.main(["send", "W1", "--brief", str(brief), "--label", label, "--plan", str(world.sd)])


def test_claim_records_pending_then_refuses_same_label(world):
    assert io.claim_send(world.sd, "W1", "B", 5000) is None
    assert worker(world)["pending"] == {"label": "B", "t": 5000}
    assert io.claim_send(world.sd, "W1", "B", 6000) == "W1 already has B queued or running (sent 1 s ago, no report yet): sl fleet wait W1 takes its report, sl fleet stop W1 ends it"
    assert worker(world)["pending"] == {"label": "B", "t": 5000}


def test_claim_checks_and_sets_under_one_lock(world, monkeypatch):
    real = io.fs.load

    def slow(sd):
        data = real(sd)
        time.sleep(0.05)
        return data

    monkeypatch.setattr(io.fs, "load", slow)
    got = []
    threads = [threading.Thread(target=lambda: got.append(io.claim_send(world.sd, "W1", "B", 5000))) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(got) == 4 and got.count(None) == 1


def test_claim_unknown_worker(world):
    with pytest.raises(KeyError):
        io.claim_send(world.sd, "W9", "B", 5000)


@pytest.mark.parametrize("state,screen,was_busy,word", [
    ("working", "", False, "queued"),
    ("working", "", True, "unknown"),
    ("idle", "", False, "not delivered"),
    ("done", "", False, "not delivered"),
    ("idle", "> Read the brief\n  file and answer as your report contract says\n", False, "unknown"),
    ("blocked", "", False, "unknown"),
])
def test_delivery_words(world, state, screen, was_busy, word):
    setup(world, state=state, screen=screen)
    msg = "Read   the brief file and answer as your report contract says, then stop."
    assert io.delivery(world.sd, "W1", "sl-proj-w1", msg, world.clock.t[0], was_busy) == word


def test_delivery_stop_record_means_queued_and_read_failures_mean_unknown(world):
    setup(world, state="idle")
    stop_record(world, world.clock.t[0] + 1)
    assert io.delivery(world.sd, "W1", "sl-proj-w1", "hello", world.clock.t[0]) == "queued"

    def broken(*a, **k):
        raise world.fh.HerdrError("exit", "no screen")

    world.fh.read_screen = broken
    assert io.delivery(world.sd, "W2", "sl-proj-w2", "hello", world.clock.t[0]) == "unknown"
    world.fh.agent_state = broken
    assert io.delivery(world.sd, "W2", "sl-proj-w2", "hello", world.clock.t[0]) == "unknown"


def test_delivery_busy_worker_with_a_stop_record_is_unknown_not_queued(world):
    setup(world, state="working")
    stop_record(world, world.clock.t[0] + 1)
    assert io.delivery(world.sd, "W1", "sl-proj-w1", "hello", world.clock.t[0], True) == "unknown"
    world.fh.agent_state = lambda name: "idle"
    assert io.delivery(world.sd, "W1", "sl-proj-w1", "hello", world.clock.t[0], True) == "unknown"
    assert io.delivery(world.sd, "W1", "sl-proj-w1", "hello", world.clock.t[0], False) == "queued"


def test_delivery_reads_twice_with_a_pause(world, monkeypatch):
    setup(world)
    states, slept = ["idle", "working"], []
    world.fh.agent_state = lambda name: states.pop(0)
    monkeypatch.setattr(_fleet_wire, "DELIVERY_MS", 3000)
    monkeypatch.setattr(_fleet_wire, "sleep", slept.append)
    assert io.delivery(world.sd, "W1", "sl-proj-w1", "hello", world.clock.t[0]) == "queued"
    assert slept == [3.0] and states == []


def test_queued_timeout_counts_as_sent(world, capsys):
    records, brief = setup(world, late(world), state="working")
    assert io.send_brief(world.sd, "W1", str(brief), "B") == "B"
    assert len(records) == 1
    w = worker(world)
    assert (w["state"], w["task"]) == ("busy", "B") and "pending" not in w
    out = capsys.readouterr()
    assert f"W1 B queued (Herdr: {LATE}); not resent" in out.err and "W1 B sent" in out.out


def test_not_delivered_timeout_fails_and_clears(world, capsys):
    records, brief = setup(world, late(world), state="idle", screen="")
    with pytest.raises(world.fh.HerdrError):
        io.send_brief(world.sd, "W1", str(brief), "B")
    assert f"W1 B not delivered (Herdr: {LATE})" in capsys.readouterr().err
    w = worker(world)
    assert w["state"] == "ready" and "pending" not in w
    assert io.send_brief(world.sd, "W1", str(brief), "B") == "B"
    assert len(records) == 2 and worker(world)["state"] == "busy"


def test_unknown_timeout_keeps_pending_and_refuses(world, capsys):
    records, brief = setup(world, late(world), state="blocked")
    with pytest.raises(world.fh.HerdrError):
        io.send_brief(world.sd, "W1", str(brief), "B")
    assert UNKNOWN in capsys.readouterr().err
    assert worker(world)["pending"] == {"label": "B", "t": world.clock.t[0]} and worker(world)["state"] == "ready"
    assert cli(world, brief) == 2
    assert capsys.readouterr().err.startswith(f"error: W1 {REFUSAL}")
    assert len(records) == 1 and worker(world)["pending"]["label"] == "B"


def test_busy_same_label_refused_until_stop(world, capsys):
    records, brief = setup(world)
    io.send_brief(world.sd, "W1", str(brief), "B")
    sent = worker(world)["sent"]
    world.clock.t[0] += 10_000
    assert cli(world, brief) == 2
    assert f"error: W1 {REFUSAL} (sent 10 s ago" in capsys.readouterr().err
    stop_record(world, sent + 1)
    assert cli(world, brief) == 0
    assert len(records) == 2
    sent = worker(world)["sent"]
    stop_record(world, sent + 1, bg=True)
    assert cli(world, brief) == 2
    assert len(records) == 2


def test_other_label_and_tasks(world, capsys):
    records, brief = setup(world)
    io.send_brief(world.sd, "W1", str(brief), "B")
    assert io.send_brief(world.sd, "W1", str(brief), "C") == "C"
    assert worker(world)["task"] == "C"
    assert io.send(world.sd, world.plan, "W1", ["T3"], "/sl/sl", "/sl") == "T3"
    with pytest.raises(world.fh.HerdrError) as ei:
        io.send(world.sd, world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    assert ei.value.code == "send_pending" and len(records) == 3
    capsys.readouterr()
    assert io.main(["send", "W1", "T3", "--plan", str(world.plan)]) == 2
    assert capsys.readouterr().err.startswith("error: W1 already has T3 queued or running")


def test_default_label_is_the_brief_stem(world):
    records, brief = setup(world, late(world), state="blocked")
    with pytest.raises(world.fh.HerdrError):
        io.send_brief(world.sd, "W1", str(brief))
    assert worker(world)["pending"]["label"] == "b"


@pytest.mark.parametrize("state,calls,raises", [("working", 1, False), ("idle", 2, False), ("blocked", 1, True)])
def test_slow_reply_not_resent_unless_not_delivered(world, capsys, state, calls, raises):
    records, brief = setup(world, world.fh.HerdrError("x", io.SLOW_MSG), state=state)
    if raises:
        with pytest.raises(world.fh.HerdrError):
            io.send_brief(world.sd, "W1", str(brief), "B")
        assert worker(world)["pending"]["label"] == "B"
    else:
        assert io.send_brief(world.sd, "W1", str(brief), "B") == "B"
        assert worker(world)["state"] == "busy" and "pending" not in worker(world)
    assert len(records) == calls
    assert capsys.readouterr().err.count("(Herdr: ") == 1  # judged once


def test_send_text_never_refused(world, capsys):
    records, brief = setup(world, state="working")
    io.send_brief(world.sd, "W1", str(brief), "B")
    setw(world, pending={"label": "B", "t": world.clock.t[0]})
    io.send_text(world.sd, "W1", "go on")
    io.send_text(world.sd, "W1", "go on")
    assert len(records) == 3
    capsys.readouterr()

    def timeout(name, text, until, timeout_ms):
        raise late(world)

    world.fh.prompt = timeout
    with pytest.raises(world.fh.HerdrError):
        io.send_text(world.sd, "W1", "go on")
    err = capsys.readouterr().err
    assert f"W1 B delivery unknown (Herdr: {LATE})" in err and "refused" not in err


def test_send_text_queued_timeout_marks_busy(world, capsys):
    records, _ = setup(world, late(world), state="working")
    io.send_text(world.sd, "W1", "go on")
    assert len(records) == 1 and worker(world)["state"] == "busy"
    assert f"queued (Herdr: {LATE}); not resent" in capsys.readouterr().err


def test_busy_worker_timeout_on_a_new_label_is_unknown(world, capsys):
    records, brief = setup(world, "working", late(world), state="working")
    io.send_brief(world.sd, "W1", str(brief), "A")
    with pytest.raises(world.fh.HerdrError):
        io.send_brief(world.sd, "W1", str(brief), "B")
    assert UNKNOWN in capsys.readouterr().err
    assert worker(world)["task"] == "A" and worker(world)["pending"]["label"] == "B"


@pytest.mark.parametrize("code", ["agent_not_found", "brief_not_taken", "account_signed_out"])
def test_other_errors_unjudged(world, capsys, code):
    records, brief = setup(world, world.fh.HerdrError(code, "gone"))
    with pytest.raises(world.fh.HerdrError) as ei:
        io.send_brief(world.sd, "W1", str(brief), "B")
    assert ei.value.code == code and len(records) == 1
    assert not [c for c in world.fh.calls if c[0] == "agent_state"]
    assert "(Herdr: " not in capsys.readouterr().err
    assert "pending" not in worker(world)


def test_failure_before_the_prompt_clears_pending(world):
    records, _ = setup(world)
    with pytest.raises(FileNotFoundError):
        io.send_brief(world.sd, "W1", str(world.sd / "briefs" / "missing.md"), "B")
    assert records == [] and "pending" not in worker(world)


def remote(monkeypatch, outcome):
    calls = []

    def go(*a):
        calls.append(a)
        if isinstance(outcome, Exception):
            raise outcome
        return "B"

    monkeypatch.setattr(io, "_remote", lambda: types.SimpleNamespace(send_brief=go, send_task=go))
    return calls


@pytest.mark.parametrize("kind", ["brief", "tasks"])
def test_remote_timeout_is_unknown_without_a_judgement(world, monkeypatch, capsys, kind):
    _, brief = setup(world)
    setw(world, machine="mini", remote={"write": True})
    calls = remote(monkeypatch, late(world))
    label = "B" if kind == "brief" else "T3"
    send = (lambda: io.send_brief(world.sd, "W1", str(brief), "B")) if kind == "brief" else (lambda: io.send(world.sd, world.plan, "W1", ["T3"], "/sl/sl", "/sl"))
    with pytest.raises(world.fh.HerdrError):
        send()
    assert f"W1 {label} delivery unknown (Herdr: {LATE}); a resend of {label} is refused" in capsys.readouterr().err
    assert worker(world)["pending"]["label"] == label
    assert not [c for c in world.fh.calls if c[0] == "agent_state"]
    with pytest.raises(world.fh.HerdrError) as ei:
        send()
    assert ei.value.code == "send_pending" and len(calls) == 1


@pytest.mark.parametrize("fails", [False, True])
def test_remote_success_and_other_errors_clear_pending(world, monkeypatch, fails):
    _, brief = setup(world)
    setw(world, machine="mini", remote={"write": True})
    remote(monkeypatch, OSError("push failed") if fails else None)
    if fails:
        with pytest.raises(OSError):
            io.send_brief(world.sd, "W1", str(brief), "B")
    else:
        assert io.send_brief(world.sd, "W1", str(brief), "B") == "B"
        assert io.send(world.sd, world.plan, "W1", ["T3"], "/sl/sl", "/sl") == "T3"
    assert "pending" not in worker(world)
