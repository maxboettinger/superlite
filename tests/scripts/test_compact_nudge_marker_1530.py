import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
from hook_cmd import hook_argv

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the tests put sh shims on PATH")

ROOT = Path(__file__).resolve().parents[2]
HOOK = hook_argv("compact-nudge")
BASH = shutil.which("bash")
_DROPPED = ("SUPERLITE_STATE_DIR", "CLAUDE_PLUGIN_ROOT", "SUPERLITE_NO_AUTOCOMPACT", "SUPERLITE_FLEET_WORKER",
            "SUPERLITE_FLEET_ROLE", "SUPERLITE_PYTHON", "SUPERLITE_HARNESS", "CLAUDE_CODE_ENTRYPOINT")


def _state(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / ("orchestrator" + ".json")).write_text("{}", encoding="utf-8")
    return sl


def _run(tmp_path, sid):
    """Run the hook with a python stand-in that leaves <fake>.ran and exits 1 (not due)."""
    py = tmp_path / "fake-python"
    py.write_text('#!/bin/sh\n: > "$0.ran"\nexit 1\n', encoding="utf-8")
    py.chmod(py.stat().st_mode | stat.S_IXUSR)
    env = {k: v for k, v in os.environ.items() if k not in _DROPPED}
    env.update({"CLAUDE_PROJECT_DIR": str(tmp_path), "SUPERLITE_HOME": str(tmp_path / "home"),
                "SUPERLITE_PYTHON": str(py)})
    inp = json.dumps({"session_id": sid, "cwd": str(tmp_path), "hook_event_name": "UserPromptSubmit", "prompt": "go on"})
    r = subprocess.run([BASH, *HOOK], input=inp, capture_output=True, text=True, env=env, cwd=str(tmp_path))
    return r, (tmp_path / "fake-python.ran").exists()


def test_told_session_skips_python(tmp_path):
    (_state(tmp_path) / "compact-hint.s1").write_text("", encoding="utf-8")
    r, ran = _run(tmp_path, "s1")
    assert r.returncode == 0 and r.stdout == "" and not ran


def test_marker_folder_counts_as_told(tmp_path):   # compact_due checks Path.exists()
    (_state(tmp_path) / "compact-hint.s1").mkdir()
    r, ran = _run(tmp_path, "s1")
    assert r.returncode == 0 and r.stdout == "" and not ran


def test_other_sessions_marker_still_runs_python(tmp_path):
    (_state(tmp_path) / "compact-hint.s2").write_text("", encoding="utf-8")
    r, ran = _run(tmp_path, "s1")
    assert r.returncode == 0 and r.stdout == "" and ran


def test_sid_outside_the_set_leaves_the_check_to_python(tmp_path):
    (_state(tmp_path) / "compact-hint.ab").write_text("", encoding="utf-8")   # compact_due._marker_name("a.b")
    r, ran = _run(tmp_path, "a.b")
    assert r.returncode == 0 and r.stdout == "" and ran


def test_no_marker_runs_python(tmp_path):
    _state(tmp_path)
    r, ran = _run(tmp_path, "s1")
    assert r.returncode == 0 and ran
