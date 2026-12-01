"""F-T1-1: a test-cmd.json holding only "check" keeps the built-in pytest runner and runs the check."""
from __future__ import annotations

import json
import os
import subprocess
import sys

from test_plan_tools import SCRIPTS

RUN_TESTS = SCRIPTS / "run_tests.py"
ENV_DROP = ("SUPERLITE_STATE_DIR", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")


def project(tmp_path, check):
    proj = tmp_path / "proj"
    (proj / "tests").mkdir(parents=True)
    (proj / "tests" / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    (proj / ".superlite").mkdir()
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"check": check}), encoding="utf-8")
    (proj / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=proj, check=True, env={k: v for k, v in os.environ.items() if k not in ENV_DROP})
    return proj


def rt(tmp_path, proj):
    env = {**{k: v for k, v in os.environ.items() if k not in ENV_DROP}, "SUPERLITE_HOME": str(tmp_path / "home"),
           "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0"}
    return subprocess.run([sys.executable, str(RUN_TESTS), "--full"], cwd=proj, env=env, capture_output=True, text=True, timeout=240)


def test_check_only_red(tmp_path):
    proj = project(tmp_path, "echo bad; exit 3")
    cp = rt(tmp_path, proj)
    both = cp.stdout + cp.stderr
    assert cp.returncode == 1, both
    summary = json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert any("check failed (exit 3)" in f for f in summary["failures"]), summary
    assert "test-cmd.json ignored" not in cp.stderr


def test_check_only_green(tmp_path):
    proj = project(tmp_path, "true")
    cp = rt(tmp_path, proj)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "test-cmd.json ignored" not in cp.stderr
    summary = json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert summary["check"]["exit"] == 0
