"""hooks/rewrite-test-runs under T3: a t3-child takes the worker path; the coordinator rewrite under t3 or
t3-unknown names t3_background_wait; claude-code output is unchanged."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from hook_cmd import hook_argv

ROOT = Path(__file__).resolve().parents[2]
HOOK = hook_argv("rewrite-test-runs")
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")
DROP = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_AGENT", "SUPERLITE_STATE_DIR",
        "CLAUDE_PLUGIN_ROOT", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_HARNESS",
        "CLAUDE_CODE_ENTRYPOINT", "T3CODE_THREAD_ID", "T3CODE_CLI_PATH")
REMINDER = "; under T3 call t3_background_wait with this command's background task id before you end the turn"


def run(proj, command, marker=True, **env):
    sd = proj / ".superlite"
    sd.mkdir(exist_ok=True)
    if marker:
        (sd / "pool.json").write_text("{}")
    data = {"tool_name": "Bash", "tool_input": {"command": command}}
    base = {k: v for k, v in os.environ.items() if k not in DROP}
    base.update({"CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_HOME": str(proj / "_home"), **env})
    return subprocess.run([BASH, *HOOK], input=json.dumps(data), capture_output=True, text=True, env=base)


def child_env(proj, tid="mcp:child-1"):
    key = "".join(c if c.isalnum() or c in "_-" else "_" for c in tid)[:200]
    harness = proj / "_home" / "harness"
    harness.mkdir(parents=True, exist_ok=True)
    (harness / key).write_text("t3-child\n")
    return {"CLAUDE_CODE_ENTRYPOINT": "t3-code", "T3CODE_THREAD_ID": tid}


def test_child_bare_suite_denied_with_run(tmp_path):
    r = run(tmp_path, "pytest", **child_env(tmp_path))
    assert r.returncode == 2 and r.stdout == ""
    rows = [json.loads(ln) for ln in (tmp_path / ".superlite" / "incidents.jsonl").read_text().splitlines()]
    assert rows[-1]["rule"] == "subagent-full-suite"


def test_child_passes_without_run(tmp_path):
    r = run(tmp_path, "pytest", marker=False, **child_env(tmp_path))
    assert r.returncode == 0 and r.stdout == ""


def test_child_targeted_run_passes(tmp_path):
    r = run(tmp_path, "pytest tests/x_test.py", **child_env(tmp_path))
    assert r.returncode == 0 and r.stdout == ""


def test_t3_rewrite_names_wait(tmp_path):
    r = run(tmp_path, "pytest tests", SUPERLITE_HARNESS="t3")
    assert r.returncode == 0
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert "run_in_background" in out["updatedInput"]
    assert out["additionalContext"].endswith(REMINDER)


def test_unknown_rewrite_names_wait(tmp_path):
    r = run(tmp_path, "pytest tests", CLAUDE_CODE_ENTRYPOINT="t3-code", T3CODE_THREAD_ID="mcp:none")
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert "t3_background_wait" in out["additionalContext"]


def test_claude_code_rewrite_unchanged(tmp_path):
    r = run(tmp_path, "pytest tests")
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert "t3_background_wait" not in out["additionalContext"]
    assert "T3" not in out["additionalContext"]
