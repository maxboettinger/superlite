"""Run a command and measure its CPU time and peak memory; kill its process group on timeout or interrupt. Stdlib only."""
# Complexity notation:
#   t = seconds the command runs
from __future__ import annotations  # O(1)
from pathlib import Path  # O(1)
from typing import Any, BinaryIO  # O(1)
import os  # O(1)
import signal  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import time  # O(1)

POLL_S = 0.05  # O(1) wait between exit checks


def maxrss_bytes(value: int, platform: str) -> int:  # O(1)
    """ru_maxrss in bytes: Linux reports KiB, macOS reports bytes."""
    return value * 1024 if platform.startswith("linux") else value  # O(1)


def _open(path: Path | None) -> BinaryIO:  # O(1)
    return open(path if path is not None else os.devnull, "ab")  # O(1)


if os.name == "nt":  # O(1)

    def run_measured(cmd: list[str], env: dict[str, str], cwd: Path, timeout_s: float, stdout: Path | None = None, stderr: Path | None = None) -> dict[str, Any]:  # O(t)
        """Windows has no wait4: run the command with a timeout and report no CPU or memory."""
        with _open(stdout) as out, _open(stderr) as err:  # O(1)
            proc = subprocess.Popen(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err)  # O(1)
            try:  # O(1)
                code, timed_out = proc.wait(timeout=timeout_s), False  # O(t)
            except subprocess.TimeoutExpired:  # O(1)
                proc.kill()  # O(1)
                code, timed_out = proc.wait(), True  # O(1)
            except BaseException:  # O(1)
                proc.kill()  # O(1)
                proc.wait()  # O(1)
                raise  # O(1)
        return {"returncode": code, "cpu_s": 0.0, "peak_mem_bytes": 0, "method": "wait", "timed_out": timed_out}  # O(1)
else:  # O(1)

    def run_measured(cmd: list[str], env: dict[str, str], cwd: Path, timeout_s: float, stdout: Path | None = None, stderr: Path | None = None) -> dict[str, Any]:  # O(t)
        """Run cmd in its own process group; return exit code, CPU seconds and peak memory of the direct child."""
        with _open(stdout) as out, _open(stderr) as err:  # O(1)
            proc = subprocess.Popen(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)  # O(1)
        deadline = time.monotonic() + timeout_s  # O(1)
        timed_out = False  # O(1)
        status, ru = 0, None  # O(1)
        try:  # O(1)
            while True:  # O(t / POLL_S)
                pid, status, ru = os.wait4(proc.pid, os.WNOHANG)  # O(1)
                if pid:  # O(1)
                    break  # O(1)
                if time.monotonic() >= deadline:  # O(1)
                    timed_out = True  # O(1)
                    break  # O(1)
                time.sleep(POLL_S)  # O(1)
        except BaseException:  # O(1)
            _kill_and_reap(proc.pid)  # O(1)
            raise  # O(1)
        if timed_out:  # O(1)
            status, ru = _kill_and_reap(proc.pid)  # O(1)
        proc.returncode = os.waitstatus_to_exitcode(status)  # O(1) keeps Popen from waiting again
        cpu = (ru.ru_utime + ru.ru_stime) if ru is not None else 0.0  # O(1)
        mem = maxrss_bytes(int(ru.ru_maxrss), sys.platform) if ru is not None else 0  # O(1)
        return {"returncode": proc.returncode, "cpu_s": cpu, "peak_mem_bytes": mem, "method": "exit", "timed_out": timed_out}  # O(1)

    def _kill_group(pid: int) -> None:  # O(1)
        try:  # O(1)
            os.killpg(pid, signal.SIGKILL)  # O(1)
        except OSError:  # O(1)
            pass  # O(1) the group is already gone

    def _kill_and_reap(pid: int) -> tuple[int, Any]:  # O(1)
        _kill_group(pid)  # O(1)
        try:  # O(1)
            _, status, ru = os.wait4(pid, 0)  # O(1) SIGKILL ends the child at once
        except ChildProcessError:  # O(1)
            return 0, None  # O(1)
        return status, ru  # O(1)
