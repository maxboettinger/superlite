#!/usr/bin/env python3
"""`codex exec` transport for a second opinion: read-only sandbox, brief on stdin, JSON in the `-o` file."""

# Complexity notation:
# m = brief length, output = bytes codex prints or writes
from __future__ import annotations  # O(1)

import contextlib  # O(1)
import json  # O(1)
import os  # O(1)
import signal  # O(1)
import subprocess  # O(1)
from typing import TYPE_CHECKING  # O(1)

if TYPE_CHECKING:  # O(1)
    from pathlib import Path  # O(1)


def binary() -> str:  # SUPERLITE_CODEX_BIN, then codex | O(1)
    return os.environ.get("SUPERLITE_CODEX_BIN") or "codex"  # O(1)


def argv(model: str, schema: Path, out: Path, checkout: Path) -> list[str]:  # O(1)
    return [binary(), "exec", "-m", model, "-c", "model_reasoning_effort=high", "-s", "read-only", "--ephemeral",  # O(1)
            "--skip-git-repo-check", "--output-schema", str(schema), "-o", str(out), "-C", str(checkout), "-"]  # O(1)


def ask(model: str, brief: str, schema: Path, out: Path, checkout: Path, timeout: float = 900.0) -> tuple[object | None, str]:  # O(m + output)
    """(parsed answer, "") or (None, why). The whole process group dies when the call ends without codex having exited."""
    out.unlink(missing_ok=True)  # an earlier run's answer must not count | O(1)
    try:  # O(1)
        p = subprocess.Popen(argv(model, schema, out, checkout), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,  # O(1)
                             stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", start_new_session=True)  # O(1)
    except FileNotFoundError:  # O(1)
        return None, "codex not found"  # O(1)
    except OSError as e:  # O(1)
        return None, str(e)  # O(1)
    try:  # O(1)
        _, err = p.communicate(brief, timeout=timeout)  # O(m + output)
    except subprocess.TimeoutExpired:  # O(1)
        return None, f"timed out after {int(timeout)} s"  # O(1)
    finally:  # O(1)
        if p.returncode is None:  # timeout or interrupt: the new session gets no Ctrl-C of its own | O(1)
            with contextlib.suppress(OSError):  # O(1)
                os.killpg(p.pid, signal.SIGKILL)  # O(1)
            p.wait()  # O(1)
    if p.returncode != 0:  # O(1)
        lines = [x.strip() for x in err.splitlines() if x.strip()]  # O(output)
        # real codex prints a WARNING block and a session banner first; its reason sits on an `ERROR:` line | O(1)
        line = next((x for x in lines if x.lower().startswith("error")), lines[0] if lines else "")  # O(output)
        return None, line or f"codex exited {p.returncode}"  # O(1)
    text = ""  # O(1)
    try:  # O(1)
        text = out.read_text(encoding="utf-8")  # O(output)
        data: object = json.loads(text)  # O(output)
    except (OSError, ValueError) as e:  # O(1)
        return None, f"malformed output: {text[:200] or e}"  # O(output)
    return data, ""  # O(1)
