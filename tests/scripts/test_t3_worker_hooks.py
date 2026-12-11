"""T3 worker hooks: the MCP note in the worker session note, the registry guard in block-coordinator-edits."""
import json
import os
import shutil
import subprocess
from pathlib import Path

from hook_cmd import hook_argv

REPO = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")
START = str(REPO / "hooks" / "session-start")
GUARD = hook_argv("block-coordinator-edits")
DROP = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_AGENT", "SUPERLITE_FLEET_MCP_NOTE",
        "CLAUDE_ENV_FILE", "SUPERLITE_HOME", "CLAUDE_PID", "SUPERLITE_HARNESS", "CLAUDE_CODE_ENTRYPOINT",
        "T3CODE_THREAD_ID", "T3CODE_CLI_PATH", "CLAUDE_PROJECT_DIR")
WORKER_NOTE = ("You are superlite fleet worker W1 (superlite:implementer). The coordinator sends your task as a "
               "message; build it, then finish with your report. Do not start a superlite run.")
HARNESS_MSG = "T3 thread identity cache"


def _env(tmp_path, **extra):
    env = {k: v for k, v in os.environ.items() if k not in DROP}
    env.update(CLAUDE_PLUGIN_ROOT=str(REPO), HOME=str(tmp_path), SUPERLITE_HOME=str(tmp_path / "home"))
    env.update(extra)
    return env


def _start(tmp_path, **extra):
    cwd = tmp_path / "work"
    cwd.mkdir(exist_ok=True)
    env = _env(tmp_path, SUPERLITE_FLEET_WORKER="W1", **extra)
    stdin = json.dumps({"session_id": "s1", "source": "startup"})
    r = subprocess.run([BASH, START], input=stdin, text=True, capture_output=True, cwd=cwd, env=env)
    assert r.returncode == 0
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def test_worker_note_with_mcp_note(tmp_path):
    assert _start(tmp_path) == WORKER_NOTE
    ctx = _start(tmp_path, SUPERLITE_FLEET_MCP_NOTE="Use the xcode MCP server for builds.")
    assert ctx == WORKER_NOTE + " Use the xcode MCP server for builds."


def test_mcp_note_escaped(tmp_path):
    note = 'Say "hi" and use C:\\tmp'
    assert _start(tmp_path, SUPERLITE_FLEET_MCP_NOTE=note) == WORKER_NOTE + " " + note


def _guard(tmp_path, tool, path, **extra):
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True, exist_ok=True)
    (proj / ".superlite" / "pool.json").write_text("{}")
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    payload = {"tool_name": tool, "tool_input": {key: str(path)}, "cwd": str(proj)}
    payload.update(extra.pop("payload", {}))
    env = _env(tmp_path, CLAUDE_PROJECT_DIR=str(proj), **extra)
    return subprocess.run([BASH, *GUARD], input=json.dumps(payload), text=True, capture_output=True, cwd=proj, env=env)


def _blocked(r):
    assert r.returncode == 2
    assert HARNESS_MSG in r.stderr


def test_worker_edit_into_registry_blocked(tmp_path):
    target = tmp_path / "home" / "harness" / "workers" / "x" / "env"
    worker = {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_FLEET_ROLE": "implementer"}
    for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        _blocked(_guard(tmp_path, tool, target, **worker))
    _blocked(_guard(tmp_path, "Write", target, payload={"agent_id": "a1"}))
    _blocked(_guard(tmp_path, "Write", target, SUPERLITE_HARNESS="t3-child"))
    _blocked(_guard(tmp_path, "Write", tmp_path / "home" / "harness" / "workers" / ".." / "by-thread" / "k", **worker))


def test_worker_other_edit_passes(tmp_path):
    other = tmp_path / "proj" / "src" / "app.py"
    worker = {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_FLEET_ROLE": "implementer"}
    r = _guard(tmp_path, "Write", other, **worker)
    assert r.returncode == 0 and r.stderr == ""
    assert _guard(tmp_path, "Write", tmp_path / "home" / "harness-other" / "x", **worker).returncode == 0
    assert _guard(tmp_path, "Write", other, payload={"agent_id": "a1"}).returncode == 0
    assert _guard(tmp_path, "Write", other, SUPERLITE_HARNESS="t3-child").returncode == 0


def test_mcp_note_control_characters_stay_valid_json(tmp_path):
    ctx = _start(tmp_path, SUPERLITE_FLEET_MCP_NOTE="a\x08b\x1bc\x01d\ne")
    assert ctx == WORKER_NOTE + " abcd\ne"
