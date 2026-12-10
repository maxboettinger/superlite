import json
import os
import shutil
import subprocess
from pathlib import Path

from hook_cmd import hook_argv

from superlite.hooks.dispatch import (
    legacy_hooks,  # the old per-script registration, rebuilt from hooks.json
)

ROOT = Path(__file__).resolve().parents[2]
HOOK = hook_argv("feedback-reminder")
SL = ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl"
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")
ENV_DROP = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_HARNESS", "CLAUDE_CODE_ENTRYPOINT",
            "T3CODE_THREAD_ID")


def run(home, payload=None, env=None, raw=None):
    e = {k: v for k, v in os.environ.items() if k not in ENV_DROP}
    e.update({"SUPERLITE_HOME": str(home), **(env or {})})
    data = raw if raw is not None else json.dumps(payload if payload is not None else {})
    return subprocess.run([BASH, *HOOK], input=data, capture_output=True, text=True, env=e)


def marker(home, sid="s1"):
    return Path(home) / "telemetry" / "sessions" / f"{sid}.fbremind"


def test_first_stop_blocks(tmp_path):
    r = run(tmp_path, {"session_id": "s1", "cwd": str(tmp_path)})
    assert r.returncode == 0
    out = json.loads(r.stdout)
    assert out["decision"] == "block"
    assert "sl feedback add" in out["reason"] and str(SL) in out["reason"]
    assert marker(tmp_path).exists()


def test_second_stop_silent(tmp_path):
    p = {"session_id": "s1", "cwd": str(tmp_path)}
    assert run(tmp_path, p).stdout != ""
    r = run(tmp_path, p)
    assert r.returncode == 0 and r.stdout == ""


def test_skips_print_mode(tmp_path):
    r = run(tmp_path, {"session_id": "s1"}, env={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"})
    assert r.returncode == 0 and r.stdout == "" and not marker(tmp_path).exists()


def test_skips_worker(tmp_path):
    r = run(tmp_path, {"session_id": "s1"}, env={"SUPERLITE_FLEET_WORKER": "W3"})
    assert r.returncode == 0 and r.stdout == "" and not marker(tmp_path).exists()


def test_skips_t3_child(tmp_path):
    r = run(tmp_path, {"session_id": "s1"}, env={"SUPERLITE_HARNESS": "t3-child"})
    assert r.returncode == 0 and r.stdout == ""


def test_stop_hook_active(tmp_path):
    r = run(tmp_path, {"session_id": "s1", "stop_hook_active": True})
    assert r.returncode == 0 and r.stdout == "" and not marker(tmp_path).exists()


def test_bad_input_silent(tmp_path):
    r = run(tmp_path, raw="{")
    assert r.returncode == 0 and r.stdout == ""


def test_registered_as_stop_hook():
    hooks = legacy_hooks()["hooks"]["Stop"]
    cmds = [h["command"] for e in hooks for h in e["hooks"]]
    assert any("hooks/feedback-reminder" in c for c in cmds)
