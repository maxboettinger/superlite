"""F-T3-1: on the built-in pytest runner the project `check` runs under the full-suite lock (#1299)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
ENV_DROP = ("SUPERLITE_STATE_DIR", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FULL_SUITE_LOCK",
            "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
# exits 2 and says whether another process holds the full-suite lock while the check runs
PROBE = """import fcntl, os, sys
try:
    fd = os.open(os.path.join(os.environ["SUPERLITE_HOME"], "locks", "full-suite-python.lock"), os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    print("lock free")
except BlockingIOError:
    print("lock held")
except OSError:
    print("lock missing")
sys.exit(2)
"""
# the built-in pytest runner comes from marker detection only (a test-cmd.json needs "test"): hand its spec the check there
DRIVER = """import sys
sys.path.insert(0, sys.argv[1])
import testcmd, run_tests
detect = testcmd.detect
testcmd.detect = lambda root: {**detect(root), "check": sys.argv[2]}
sys.exit(run_tests.main(["--full"]))
"""


@pytest.mark.skipif(sys.platform == "win32", reason="no fcntl lock")
def test_builtin_pytest_full_run_checks_under_the_lock(tmp_path):
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True)
    (proj / ".superlite" / "probe.py").write_text(PROBE, encoding="utf-8")
    check = f"{sys.executable} .superlite/probe.py"
    (proj / ".gitignore").write_text(".superlite/\n__pycache__/\n", encoding="utf-8")
    (proj / "tests").mkdir()
    (proj / "tests" / "test_ok.py").write_text("def test_ok():\n    pass\n", encoding="utf-8")
    env = {**{k: v for k, v in os.environ.items() if k not in ENV_DROP}, "SUPERLITE_HOME": str(tmp_path / "home"),
           "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0", "SUPERLITE_USER_TEST_CMD": str(tmp_path / "no-user-cmd.json")}
    subprocess.run(["git", "init", "-q"], cwd=proj, env=env, check=True)
    cp = subprocess.run([sys.executable, "-c", DRIVER, str(SCRIPTS), check], cwd=proj, env=env, capture_output=True, text=True, timeout=120)
    summary = json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert cp.returncode == 1, cp.stdout + cp.stderr
    assert (summary["passed"], summary["failed"], summary["check"]["exit"]) == (1, 1, 2), summary
    assert summary["failures"] == [f"-::check failed (exit 2) from `{check}`: lock held"], summary
