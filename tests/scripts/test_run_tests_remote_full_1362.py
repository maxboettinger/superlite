"""#1362: a remote write worker's full run under test-cmd.json "lock": false is refused; the lead runs the full suite."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
import run_tests  # noqa: E402
from _fixtures import DISK_FREE  # noqa: E402

RUN_TESTS = (run_tests.SCRIPTS / "run_tests.py")
REMOTE = {"SUPERLITE_REMOTE_SNAPSHOT": "refs/superlite/x"}
CFG = {"language": "shell", "test": "sh all.sh", "test_file": "sh run.sh {files}", "lock": False}


def run(tmp_path, *args, extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), PYTHONIOENCODING="utf-8", **(extra or {}))
    sl = tmp_path / ".superlite"
    cp = subprocess.run([sys.executable, str(RUN_TESTS), "--log", str(sl / "incidents.jsonl"), "--ledger", str(sl / "ledger.md"),
                         "--summary", str(sl / "test-summary.json"), *args],
                        capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)
    cp.both = cp.stdout + cp.stderr
    return cp


def project(tmp_path, cfg=CFG):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    (tmp_path / "all.sh").write_text('echo ran > all.ran\necho "3 passed"\n', encoding="utf-8")
    (tmp_path / "run.sh").write_text('echo "$# passed"\n', encoding="utf-8")
    (tmp_path / "t1.sh").write_text("exit 0\n", encoding="utf-8")


def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def test_helper_cases():
    refusal, msg = run_tests.remote_full_refusal, run_tests.REMOTE_FULL
    off = {"lock": False}
    assert refusal(off, "full", False, None, env=REMOTE) == msg
    assert refusal(off, "fast", True, None, env=REMOTE) == msg
    assert refusal(off, "fast", False, None, env=REMOTE) == ""
    assert refusal(off, "full", False, {"command": "x"}, env=REMOTE) == ""
    assert refusal({"lock": True}, "full", False, None, env=REMOTE) == ""
    assert refusal({}, "full", False, None, env=REMOTE) == ""
    assert refusal(off, "full", False, None, env={}) == ""
    assert refusal(off, "full", False, None, env={"SUPERLITE_REMOTE_SNAPSHOT": ""}) == ""


@pytest.mark.parametrize("args", [["--full"], []], ids=["--full", "no flag"])
def test_remote_full_refused(tmp_path, args):
    project(tmp_path)
    cp = run(tmp_path, *args, extra=REMOTE)
    assert cp.returncode == 2, cp.both
    assert "run_tests: " + run_tests.REMOTE_FULL in cp.stderr
    assert not (tmp_path / "all.ran").exists()
    assert summary(tmp_path)["error"] == run_tests.REMOTE_FULL
    assert not (tmp_path / ".superlite" / "incidents.jsonl").exists()


def test_remote_fast_runs(tmp_path):
    project(tmp_path)
    cp = run(tmp_path, "--fast", "t1.sh", extra=REMOTE)
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["passed"] == 1
    assert run_tests.REMOTE_FULL not in cp.both


def test_local_full_runs(tmp_path):
    project(tmp_path)
    cp = run(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert (tmp_path / "all.ran").exists()


def test_remote_lock_true_full_runs(tmp_path):
    project(tmp_path, {k: v for k, v in CFG.items() if k != "lock"})
    cp = run(tmp_path, "--full", extra=REMOTE)
    assert cp.returncode == 0, cp.both
    assert (tmp_path / "all.ran").exists()
