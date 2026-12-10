# tests/scripts/test_fleet_wait_pid_1385.py - fleet wait --pid (#1385)
import os, subprocess, sys, threading, time
import pytest
from helpers.fleet import fleet_io_world as world, io  # noqa: F401
from superlite.fleet import wire as _fleet_wire  # noqa: E402
from test_fleet_wait_wave_683 import fleet, stop, _sleep  # noqa: F401

LINE = "exited (exit code unknown: fleet wait is not its parent; read its output)"


@pytest.fixture
def cli(world, monkeypatch):  # main() on the fake world's run folder
    monkeypatch.setattr(io.state, "resolve", lambda *a, **k: world.sd)
    return lambda *args: io.main(["wait", *args])


def real_time(monkeypatch):
    monkeypatch.setattr(_fleet_wire, "sleep", time.sleep)
    monkeypatch.setattr(_fleet_wire, "now_ms", lambda: int(time.time() * 1000))


def gone_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"]); p.wait()
    return p.pid


def test_pid_exits(world, cli, monkeypatch, capsys):
    real_time(monkeypatch)
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.5)"])
    threading.Thread(target=p.wait, daemon=True).start()
    start = time.monotonic()
    assert cli("--pid", str(p.pid), "--timeout", "30s", "--poll", "0.1") == 0
    assert time.monotonic() - start < 10
    assert capsys.readouterr().out.splitlines() == [f"pid {p.pid} {LINE}"]


def test_pid_gone(world, cli, capsys):
    pid = gone_pid()
    assert cli("--pid", str(pid), "--timeout", "30s") == 0
    assert capsys.readouterr().out.splitlines() == [f"pid {pid} {LINE}"]
    assert world.clock.t[0] == 2_000_000  # no poll slept


def assert_refused(cli, monkeypatch, capsys, value):
    monkeypatch.setattr(io, "wait", lambda *a, **k: pytest.fail("waited"))
    assert cli("--pid", str(os.getpid()), f"--pid={value}") == 2
    assert "error: --pid takes a process id above 0" in capsys.readouterr().err


def test_pid_zero_refused(world, cli, monkeypatch, capsys):
    assert_refused(cli, monkeypatch, capsys, "0")


def test_pid_negative_refused(world, cli, monkeypatch, capsys):
    assert_refused(cli, monkeypatch, capsys, "-5")


def test_pid_refused_on_windows(world, cli, monkeypatch, capsys):
    monkeypatch.setattr(io, "wait", lambda *a, **k: pytest.fail("waited"))
    monkeypatch.setattr(io, "_posix", lambda: False)
    assert cli("--pid", "4242") == 2
    assert "error: --pid needs a POSIX system" in capsys.readouterr().err


def test_pid_timeout_lists(world, capsys):
    pid = os.getpid()
    assert io.wait(world.sd, None, 5000, pids=[pid]) == []
    assert capsys.readouterr().out.strip().splitlines()[-1] == f"TIMEOUT pid:{pid}"


def test_pid_wave_busy(world, tmp_path, monkeypatch, capsys):
    fleet(world, 2)
    stop(world, tmp_path, "W1", 10, "Status: BLOCKED - stuck"); stop(world, tmp_path, "W2", 20, "Status: DONE")
    alive = [True]
    import full_queue
    monkeypatch.setattr(full_queue, "pid_alive", lambda p: alive[0])
    capsys.readouterr()
    assert [r["id"] for r in io.wait(world.sd, None, 600000, wave=True, pids=[4242])] == ["W1"]
    assert "BUSY W2 pid:4242 (reported: W1 " in capsys.readouterr().out
    world.todo.append((30, lambda: alive.__setitem__(0, False)))
    out = io.wait(world.sd, None, 600000, wave=True, pids=[4242])
    assert [(r["id"], r["status"]) for r in out] == [("W2", "DONE"), ("pid", "EXITED")]
    o = capsys.readouterr().out
    assert o.count(f"pid 4242 {LINE}") == 1 and "BUSY" not in o
    assert out[1]["task"] == "pid:4242" and not io.wave_failure(out[1])


def test_pid_any(world, tmp_path, capsys):
    fleet(world, 1)
    pid = gone_pid()
    out = io.wait(world.sd, None, 600000, any_=True, pids=[pid])
    assert [r["task"] for r in out] == [f"pid:{pid}"]
    assert f"BUSY W1 (reported: pid:{pid})" in capsys.readouterr().out.splitlines()  # the finisher is named


def test_help_names_pid(world, capsys):  # world: the run folder is a temporary one
    import fleet
    for argv in (["wait", "--help"], ["--help"]):
        with pytest.raises(SystemExit) as e:
            fleet.main(argv)
        assert e.value.code == 0
        assert "--pid" in capsys.readouterr().out
