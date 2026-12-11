"""Shared helpers: run_tests projects and records."""

import json
import os
from pathlib import Path
import subprocess
import sys

from helpers import SCRIPTS, make_plan, run
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


from superlite.workflow import run_tests


# --- from test_run_tests_env_args_598.py ----------------------------------------------------------------------

RUN_TESTS = "run_tests"

RUNNER = 'echo "$@" > .superlite/args.txt\necho "FOO=$FOO" > .superlite/env.txt\necho "1 passed"\n'


def child_env(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k != "FOO"}
    env.update(SUPERLITE_HOME=os.environ.get("SUPERLITE_HOME") or str(tmp_path / "home"), PYTHONIOENCODING="utf-8")
    env.update(SUPERLITE_DISK_FLOOR_GB="0", SUPERLITE_DISK_WARN_GB="0", SUPERLITE_MACHINE_LIMIT="0")
    if "SUPERLITE_USER_TEST_CMD" in os.environ:
        env["SUPERLITE_USER_TEST_CMD"] = os.environ["SUPERLITE_USER_TEST_CMD"]
    return env


def run_tests_env_args_run(tmp_path, *args):
    env = child_env(tmp_path)
    sl = tmp_path / ".superlite"
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, "--log", str(sl / "incidents.jsonl"),
                         "--ledger", str(sl / "ledger.md"), "--summary", str(sl / "test-summary.json"), *map(str, args)],
                        capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)
    cp.both = cp.stdout + cp.stderr
    return cp


def project(tmp_path, cfg_env=None):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "runner.sh").write_text(RUNNER, encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    cfg = {"language": "shell", "test": "sh runner.sh"}
    if cfg_env:
        cfg["env"] = cfg_env
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    return tmp_path


def read(tmp_path, name):
    return (tmp_path / ".superlite" / name).read_text(encoding="utf-8").strip()


def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


# --- from test_run_tests_plan_fallback.py ---------------------------------------------------------------------

OUT = "Executed 2 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds"


# --- from test_run_tests_record_1176.py -----------------------------------------------------------------------

RUN_TESTS_RECORD_RUN_TESTS = "run_tests"

SNAP = "Tests/AppTests/__Snapshots__/CardTests"

FAST = "Tests/AppTests/CardTests.swift"

SCRIPT = f'''
import os, pathlib, sys
here = pathlib.Path(__file__).parent
mode = (here / "mode").read_text() if (here / "mode").exists() else "write"
(here / "env.txt").write_text(os.environ.get("SNAPSHOT_TESTING_RECORD", "") + "," + os.environ.get("TEST_RUNNER_SNAPSHOT_TESTING_RECORD", ""))
if mode == "crash":
    sys.exit(2)
if mode == "none":
    sys.exit(0)
if mode == "write" and os.environ.get("SNAPSHOT_TESTING_RECORD") == "all":
    d = pathlib.Path("{SNAP}")
    d.mkdir(parents=True, exist_ok=True)
    (d / "testCard.1.png").write_text("v2")
    (d / "testNew.1.png").write_text("new")
print({OUT!r})
'''


def git(tmp_path, *args):
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                   check=True, capture_output=True)


def setup(tmp_path, isolate=True):
    snaps = tmp_path / SNAP
    snaps.mkdir(parents=True)
    (tmp_path / FAST).write_text("// test", encoding="utf-8")
    (snaps / "testCard.1.png").write_text("v1", encoding="utf-8")
    (snaps / "testOld.1.png").write_text("old", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = make_plan(tmp_path / "docs" / "plans", [{"id": "T1", "owns": "Tests/AppTests/"}], name="p.md")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "rec.py").write_text(SCRIPT, encoding="utf-8")
    cmd = f"{sys.executable} {sl / 'rec.py'}"
    cfg = {"language": "swift", "test": cmd, "test_file": cmd}
    cfg["isolate"] = isolate
    (sl / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "init")
    return plan


def rec(tmp_path, plan, *args):
    return run(RUN_TESTS_RECORD_RUN_TESTS, *args, "--task", "T1", "--plan", plan, "--record", cwd=tmp_path)


def ref(tmp_path, name):
    return tmp_path / SNAP / name
