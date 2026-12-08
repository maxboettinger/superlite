"""`opinion_codex`: the `codex exec` transport for a second opinion."""
import contextlib
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

import _codexfake

sys.path.insert(0, str(Path(__file__).parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import opinion_codex

APPROVE = {"verdict": "APPROVE", "findings": []}


@pytest.fixture
def codex(tmp_path: Path, monkeypatch: Any) -> _codexfake.CodexWorld:
    return _codexfake.install(tmp_path, monkeypatch)


@pytest.fixture
def spawned(monkeypatch: Any) -> list[int]:
    pids: list[int] = []
    real = subprocess.Popen

    class Spy(real):  # type: ignore[type-arg]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            pids.append(self.pid)

    monkeypatch.setattr(subprocess, "Popen", Spy)
    return pids


def ask(tmp_path: Path, brief: str = "brief", timeout: float = 30.0) -> tuple[object | None, str]:
    return opinion_codex.ask("gpt-6.2-sol", brief, tmp_path / "schema.json", tmp_path / "out.json", tmp_path, timeout)


def gone(check: Any) -> bool:
    for _ in range(100):
        try:
            check()
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def test_argv_exact(monkeypatch: Any) -> None:
    monkeypatch.delenv("SUPERLITE_CODEX_BIN", raising=False)
    got = opinion_codex.argv("gpt-6.2-sol", Path("/s/schema-review.json"), Path("/s/out-sol.json"), Path("/r"))
    assert got == ["codex", "exec", "-m", "gpt-6.2-sol", "-c", "model_reasoning_effort=high", "-s", "read-only", "--ephemeral",
                   "--skip-git-repo-check", "--output-schema", "/s/schema-review.json", "-o", "/s/out-sol.json", "-C", "/r", "-"]
    monkeypatch.setenv("SUPERLITE_CODEX_BIN", "/opt/codex")
    assert opinion_codex.binary() == "/opt/codex"
    assert opinion_codex.argv("m", Path("/s"), Path("/o"), Path("/r"))[0] == "/opt/codex"


def test_ask_returns_output_and_sends_brief_on_stdin(tmp_path: Path, codex: _codexfake.CodexWorld) -> None:
    assert ask(tmp_path, "review this: ü") == (APPROVE, "")
    call = codex.calls()[0]
    assert call["stdin"] == "review this: ü"
    assert call["argv"] == opinion_codex.argv("gpt-6.2-sol", tmp_path / "schema.json", tmp_path / "out.json", tmp_path)[1:]


def test_ask_missing_binary(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any) -> None:
    monkeypatch.setenv("SUPERLITE_CODEX_BIN", str(tmp_path / "none"))
    assert ask(tmp_path) == (None, "codex not found")


def test_ask_exit_gives_first_stderr_line(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_CODEX_EXIT", "1")
    monkeypatch.setenv("FAKE_CODEX_STDERR", "error: not logged in\nsecond line")
    assert ask(tmp_path) == (None, "error: not logged in")


def test_ask_exit_skips_the_real_codex_banner(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any) -> None:
    # stderr shape of codex-cli 0.174.0 for a rejected model
    monkeypatch.setenv("FAKE_CODEX_EXIT", "1")
    monkeypatch.setenv("FAKE_CODEX_STDERR", "WARNING: This thread is configured to ask a human for approval.\n"
                       "OpenAI Codex v0.174.0\n--------\nworkdir: /r\nmodel: m\n--------\nuser\nbrief\n\n"
                       "warning: Model metadata for `m` not found.\n"
                       "ERROR: The 'm' model is not supported when using Codex with a ChatGPT account.\n")
    assert ask(tmp_path) == (None, "ERROR: The 'm' model is not supported when using Codex with a ChatGPT account.")


def test_ask_exit_without_stderr(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_CODEX_EXIT", "3")
    monkeypatch.setenv("FAKE_CODEX_STDERR", "")
    assert ask(tmp_path) == (None, "codex exited 3")


def test_ask_timeout_kills_process(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any, spawned: list[int]) -> None:
    monkeypatch.setenv("FAKE_CODEX_HANG", "1")
    assert ask(tmp_path, timeout=1) == (None, "timed out after 1 s")
    assert len(spawned) == 1
    assert gone(lambda: os.killpg(spawned[0], 0))


def test_ask_timeout_kills_the_whole_group(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any) -> None:
    child = tmp_path / "child.pid"
    fake = tmp_path / "codex-with-child"
    fake.write_text(f"#!/bin/sh\nsleep 60 &\necho $! > '{child}'\nwait\n")
    fake.chmod(0o755)
    monkeypatch.setenv("SUPERLITE_CODEX_BIN", str(fake))
    assert ask(tmp_path, timeout=2) == (None, "timed out after 2 s")
    pid = int(child.read_text())
    assert gone(lambda: os.kill(pid, 0))


def test_ask_timeout_on_windows_uses_taskkill(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any,
                                              spawned: list[int]) -> None:
    log = tmp_path / "taskkill.log"
    fake = tmp_path / "bin" / "taskkill"
    fake.parent.mkdir()
    fake.write_text(f"#!/bin/sh\necho \"$@\" > '{log}'\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_CODEX_HANG", "1")
    try:
        with monkeypatch.context() as windows:  # os.name is back before pytest formats a failure
            windows.setattr(os, "name", "nt")
            windows.delattr(os, "killpg")
            got = ask(tmp_path, timeout=1)
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(spawned[0], signal.SIGKILL)  # a failed run must not leave the fake hanging
    assert got == (None, "timed out after 1 s")
    assert log.read_text() == f"/T /F /PID {spawned[0]}\n"


def test_ask_malformed_output(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any) -> None:
    monkeypatch.setenv("FAKE_CODEX_OUTPUT", "not json")
    assert ask(tmp_path) == (None, "malformed output: not json")


def test_ask_ignores_a_stale_output_file(tmp_path: Path, codex: _codexfake.CodexWorld, monkeypatch: Any) -> None:
    (tmp_path / "out.json").write_text('{"verdict":"APPROVE","findings":[]}')
    silent = tmp_path / "silent"
    silent.write_text("#!/bin/sh\ncat >/dev/null\n")
    silent.chmod(0o755)
    monkeypatch.setenv("SUPERLITE_CODEX_BIN", str(silent))
    got, why = ask(tmp_path)
    assert got is None
    assert why.startswith("malformed output: ")
