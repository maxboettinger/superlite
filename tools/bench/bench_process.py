"""Run a command and measure its CPU time and peak memory; kill its process group on timeout or interrupt. Stdlib only."""
from __future__ import annotations
from pathlib import Path
from typing import Any, BinaryIO
import os
import signal
import subprocess
import sys
import time

POLL_S = 0.05  # wait between exit checks


def maxrss_bytes(value: int, platform: str) -> int:
    """ru_maxrss in bytes: Linux reports KiB, macOS reports bytes."""
    return value * 1024 if platform.startswith("linux") else value


def _open(path: Path | None) -> BinaryIO:
    return open(path if path is not None else os.devnull, "ab")


if os.name == "nt":

    def run_measured(cmd: list[str], env: dict[str, str], cwd: Path, timeout_s: float, stdout: Path | None = None, stderr: Path | None = None) -> dict[str, Any]:
        """Windows has no wait4: run the command with a timeout and report no CPU or memory."""
        with _open(stdout) as out, _open(stderr) as err:
            proc = subprocess.Popen(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
            try:
                code, timed_out = proc.wait(timeout=timeout_s), False
            except subprocess.TimeoutExpired:
                proc.kill()
                code, timed_out = proc.wait(), True
            except BaseException:
                proc.kill()
                proc.wait()
                raise
        return {"returncode": code, "cpu_s": 0.0, "peak_mem_bytes": 0, "method": "wait", "timed_out": timed_out}
else:

    def run_measured(cmd: list[str], env: dict[str, str], cwd: Path, timeout_s: float, stdout: Path | None = None, stderr: Path | None = None) -> dict[str, Any]:
        """Run cmd in its own process group; return exit code, CPU seconds and peak memory of the direct child."""
        with _open(stdout) as out, _open(stderr) as err:
            proc = subprocess.Popen(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
        deadline = time.monotonic() + timeout_s
        timed_out = False
        status, ru = 0, None
        try:
            while True:
                pid, status, ru = os.wait4(proc.pid, os.WNOHANG)
                if pid:
                    break
                if time.monotonic() >= deadline:
                    timed_out = True
                    break
                time.sleep(POLL_S)
        except BaseException:
            _kill_and_reap(proc.pid)
            raise
        if timed_out:
            status, ru = _kill_and_reap(proc.pid)
        proc.returncode = os.waitstatus_to_exitcode(status)  # keeps Popen from waiting again
        cpu = (ru.ru_utime + ru.ru_stime) if ru is not None else 0.0
        mem = maxrss_bytes(int(ru.ru_maxrss), sys.platform) if ru is not None else 0
        return {"returncode": proc.returncode, "cpu_s": cpu, "peak_mem_bytes": mem, "method": "exit", "timed_out": timed_out}

    def _kill_group(pid: int) -> None:
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass  # the group is already gone

    def _kill_and_reap(pid: int) -> tuple[int, Any]:
        _kill_group(pid)
        try:
            _, status, ru = os.wait4(pid, 0)  # SIGKILL ends the child at once
        except ChildProcessError:
            return 0, None
        return status, ru
