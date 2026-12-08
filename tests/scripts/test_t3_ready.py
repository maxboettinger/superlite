# tests/scripts/test_t3_ready.py
from __future__ import annotations

import sys

import pytest
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS.parents[2] / "tests" / "scripts"))
import _t3fake  # noqa: E402
import t3_client  # noqa: E402
import t3_ready  # noqa: E402
import t3_registry  # noqa: E402

N = "0123456789abcdef"


class Clock:
    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps = 0

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s
        self.sleeps += 1


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = _t3fake.install(tmp_path, monkeypatch)
    w.add_project("/r/wt")
    clock = Clock()
    monkeypatch.setattr(t3_ready, "_now", clock.now)
    monkeypatch.setattr(t3_ready, "_sleep", clock.sleep)
    w.clock = clock
    return w


def _start(world, reply="READY", status="completed", bind=True, monkeypatch=None):
    t3_client.thread_start("proj-1", "hi", f"sl-a-w1 writer {N}", "claudeAgent_c1", "sonnet")
    world.set_thread("thr-1", status=status)
    if reply != "READY":
        st = world.state()
        st["threads"]["thr-1"]["messages"][-1]["text"] = reply
        world._save(st)
    if bind:
        t3_registry.root().mkdir(parents=True, exist_ok=True)
        (t3_registry.root() / N).mkdir(exist_ok=True)
        t3_registry.bind(N, "thr-1")


def test_ready(world):
    _start(world)
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("ready", "completed")


def test_unbound(world):
    _start(world, bind=False)
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("unbound", "completed")


def test_no_ready(world):
    _start(world, reply="hello")
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("no_ready", "completed")


def test_signed_out(world, monkeypatch):
    _start(world, status="failed")
    real = t3_client.thread_show
    monkeypatch.setattr(t3_client, "thread_show", lambda t, m=3: {**real(t, m), "error": "Please run /login"})
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("signed_out", "Please run /login")


def test_signed_out_from_last_message(world):
    _start(world, reply="Please run /login", status="failed")
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N)[0] == "signed_out"


def test_failed_not_signed_out(world, monkeypatch):
    _start(world, status="failed")
    real = t3_client.thread_show
    monkeypatch.setattr(t3_client, "thread_show", lambda t, m=3: {**real(t, m), "error": "boom"})
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("blocked", "failed: boom")


def test_failed_text_with_sign_in_lookalikes_not_signed_out(world):
    _start(world, reply="Logging stopped: the design interface assigning step broke", status="failed")
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N)[0] == "blocked"


def test_blocked_waiting(world):
    _start(world, status="waiting")
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("blocked", "waiting")


def test_timeout_running(world):
    _start(world, status="running")
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("timeout", "running")


def test_ready_from_other_run_ignored(world):
    _start(world)
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-0", N) == ("no_ready", "completed")


def test_run_none_accepts_any_run(world):
    _start(world)
    assert t3_ready.wait_ready("proj-1", "thr-1", None, N) == ("ready", "completed")


def test_wait_is_bounded(world):
    assert t3_ready.SPAWN_WAIT_S == 90
    _start(world, status="running")
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N)[0] == "timeout"
    assert world.clock.t == 90
    assert world.clock.sleeps == 45
    assert sum(1 for c in world.calls() if c[:2] == ["thread", "list"]) == 46


def test_ready_line_exact(world):
    for reply, want in (("READY.", "no_ready"), ("not READY", "no_ready"), ("Loaded.\nREADY\nBye", "ready")):
        _start(world, reply=reply)
        assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N)[0] == want
        world.state_file.unlink()
        world.add_project("/r/wt")
        (t3_registry.root() / N / "thread").unlink()


def test_missing_thread_keeps_polling(world, monkeypatch):
    _start(world)
    real = t3_client.thread_list
    calls = []

    def lst(p):
        calls.append(p)
        return [] if len(calls) <= 2 else real(p)

    monkeypatch.setattr(t3_client, "thread_list", lst)
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("ready", "completed")
    assert len(calls) == 3


def test_missing_until_deadline(world):
    assert t3_ready.wait_ready("proj-1", "thr-9", "run-1-1", N) == ("timeout", "missing")


def test_list_failure_keeps_polling(world, monkeypatch):
    _start(world)
    monkeypatch.setenv("FAKE_T3_FAIL", "thread list")
    assert t3_ready.wait_ready("proj-1", "thr-1", "run-1-1", N) == ("timeout", "unknown")
