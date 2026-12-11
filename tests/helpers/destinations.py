"""Shared helpers: run_tests simulator destinations."""

import json
import os
from pathlib import Path
import stat
import subprocess
import sys

from helpers import SCRIPTS
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


from superlite.workflow import run_tests


# --- from test_run_tests_destinations_598.py ------------------------------------------------------------------

RUN_TESTS = "run_tests"

MAC = "platform=macOS"

IOS = "platform=iOS Simulator,name=iPhone 16"

FAKE = """#!/bin/sh
dest=""
while [ $# -gt 0 ]; do
  if [ "$1" = "-destination" ]; then dest="$2"; fi
  shift
done
echo "$dest" >> "$FAKE_LOG"
case "$dest" in
  *macOS*) [ -n "$FAKE_MAC_RED" ] && { echo "Executed 1 test, with 1 failure (1 unexpected) in 0.1 (0.1) seconds"; exit 65; } ;;
esac
echo "Executed 2 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds"
exit 0
"""


def project(tmp_path, destinations=None, command="xcodebuild test -scheme A", package=None):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "xcodebuild"
    fake.write_text(FAKE, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    cfg = {"language": "swift", "test": command}
    if destinations is not None:
        cfg["destinations"] = destinations
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    if package:
        (tmp_path / "Package.swift").write_text(package, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    return tmp_path


def child_env(tmp_path):
    env = {k: v for k, v in os.environ.items() if (not k.startswith("SUPERLITE_") or k == "SUPERLITE_USER_TEST_CMD") and k not in ("FAKE_MAC_RED",)}
    env.update(SUPERLITE_HOME=str(tmp_path / "home"), SUPERLITE_DISK_FLOOR_GB="0", SUPERLITE_DISK_WARN_GB="0",
               SUPERLITE_MACHINE_LIMIT="0", PYTHONIOENCODING="utf-8", FAKE_LOG=str(tmp_path / "fake.log"),
               PATH=str(tmp_path / "bin") + os.pathsep + os.environ["PATH"])
    return env


def run(tmp_path, *args, red=False):
    env = child_env(tmp_path)
    if red:
        env["FAKE_MAC_RED"] = "1"
    sl = tmp_path / ".superlite"
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, "--log", str(sl / "incidents.jsonl"),
                         "--ledger", str(sl / "ledger.md"), "--summary", str(sl / "test-summary.json"), *map(str, args)],
                        capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)
    cp.both = cp.stdout + cp.stderr
    return cp


def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
