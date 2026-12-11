"""`codex exec` transport for a second opinion: read-only sandbox, brief on stdin, JSON in the `-o` file."""

from __future__ import annotations

import json
import os
import subprocess
from typing import TYPE_CHECKING

from superlite.core import proc as core_proc

if TYPE_CHECKING:
    from pathlib import Path


def binary() -> str:  # SUPERLITE_CODEX_BIN, then codex
    return os.environ.get("SUPERLITE_CODEX_BIN") or "codex"


def argv(model: str, schema: Path, out: Path, checkout: Path) -> list[str]:
    return [binary(), "exec", "-m", model, "-c", "model_reasoning_effort=high", "-s", "read-only", "--ephemeral",
            "--skip-git-repo-check", "--output-schema", str(schema), "-o", str(out), "-C", str(checkout), "-"]


def ask(model: str, brief: str, schema: Path, out: Path, checkout: Path, timeout: float = 900.0) -> tuple[object | None, str]:
    """(parsed answer, "") or (None, why). The whole process group dies when the call ends without codex having exited."""
    out.unlink(missing_ok=True)  # an earlier run's answer must not count
    try:
        p = subprocess.Popen(argv(model, schema, out, checkout), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", start_new_session=True)
    except FileNotFoundError:
        return None, "codex not found"
    except OSError as e:
        return None, str(e)
    try:
        _, err = p.communicate(brief, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, f"timed out after {int(timeout)} s"
    finally:
        if p.returncode is None:  # timeout or interrupt: the new session gets no Ctrl-C of its own
            core_proc.kill_tree(p)  # the process group; taskkill /T on Windows | descendants
            p.wait()
    if p.returncode != 0:
        lines = [x.strip() for x in err.splitlines() if x.strip()]
        # real codex prints a WARNING block and a session banner first; its reason sits on an `ERROR:` line
        line = next((x for x in lines if x.lower().startswith("error")), lines[0] if lines else "")
        return None, line or f"codex exited {p.returncode}"
    text = ""
    try:
        text = out.read_text(encoding="utf-8")
        data: object = json.loads(text)
    except (OSError, ValueError) as e:
        return None, f"malformed output: {text[:200] or e}"
    return data, ""
