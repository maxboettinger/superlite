"""bench_process: run a command with CPU and peak-memory accounting and group kill on timeout or interrupt."""
import _thread
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_process  # noqa: E402

pytestmark = pytest.mark.skipif(os.name == "nt", reason="process groups and wait4 are POSIX only")

GROUP_ROOT = (
    "import os, subprocess, sys, time\n"
    "c = subprocess.Popen(['sleep', '30'])\n"
    "print('ready', os.getpid(), c.pid, flush=True)\n"
    "time.sleep(60)\n"
)


def _running(pid: int) -> bool:
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


def _wait_gone(pids: list[int]) -> None:
    end = time.monotonic() + 5
    while time.monotonic() < end and any(_running(p) for p in pids):
        time.sleep(0.05)
    assert not any(_running(p) for p in pids)


def _pids(out: Path) -> list[int]:
    return [int(x) for x in out.read_text().split()[1:]]


def test_maxrss_units():
    assert bench_process.maxrss_bytes(1024, "linux") == 1048576
    assert bench_process.maxrss_bytes(1024, "darwin") == 1024


def test_run_measured_exit(tmp_path):
    r = bench_process.run_measured([sys.executable, "-c", "pass"], dict(os.environ), tmp_path, 10)
    assert r["returncode"] == 0 and r["method"] == "exit" and r["timed_out"] is False
    assert r["cpu_s"] >= 0 and r["peak_mem_bytes"] > 0


def test_output_to_files(tmp_path, capfd):
    code = "import sys; print('o'); print('e', file=sys.stderr)"
    o, e = tmp_path / "o.txt", tmp_path / "e.txt"
    bench_process.run_measured([sys.executable, "-c", code], dict(os.environ), tmp_path, 10, o, e)
    assert o.read_text().strip() == "o" and e.read_text().strip() == "e"
    cap = capfd.readouterr()
    assert cap.out == "" and cap.err == ""


def test_output_dropped(tmp_path, capfd):
    code = "import sys; print('o'); print('e', file=sys.stderr)"
    bench_process.run_measured([sys.executable, "-c", code], dict(os.environ), tmp_path, 10)
    cap = capfd.readouterr()
    assert cap.out == "" and cap.err == ""


def test_timeout_kills_group(tmp_path):
    o = tmp_path / "o.txt"
    t0 = time.monotonic()
    r = bench_process.run_measured([sys.executable, "-c", GROUP_ROOT], dict(os.environ), tmp_path, 0.5, o, tmp_path / "e.txt")
    assert r["timed_out"] is True and time.monotonic() - t0 < 5
    _wait_gone(_pids(o))


def test_interrupt_kills_group(tmp_path):
    o = tmp_path / "o.txt"

    def fire() -> None:
        end = time.monotonic() + 10
        while time.monotonic() < end:
            if o.exists() and len(o.read_text().split()) == 3:
                _thread.interrupt_main()
                return
            time.sleep(0.02)

    threading.Thread(target=fire, daemon=True).start()
    with pytest.raises(KeyboardInterrupt):
        bench_process.run_measured([sys.executable, "-c", GROUP_ROOT], dict(os.environ), tmp_path, 30, o, tmp_path / "e.txt")
    _wait_gone(_pids(o))
