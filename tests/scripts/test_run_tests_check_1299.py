"""#1299: a full run also runs the project's `check` command (lint, typecheck) after the tests."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

from test_plan_tools import SCRIPTS, make_plan
from test_run_tests_stamp_639 import git as git_out, stamp
from test_run_tests_unit_stamp import make_repo, unit_line

sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402

RUN_TESTS = SCRIPTS / "run_tests.py"
ENV_DROP = ("SUPERLITE_STATE_DIR", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR")
RED = "echo Found 2 errors; exit 2"


def project(tmp_path, check, test="echo 1 passed", extra=None):
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True)
    cfg = {"language": "shell", "test": test, "check": check, **(extra or {})}
    if check is None:
        del cfg["check"]
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    (proj / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=proj, check=True)
    return proj


def env(tmp_path):
    return {**{k: v for k, v in os.environ.items() if k not in ENV_DROP}, "SUPERLITE_HOME": str(tmp_path / "home"),
            "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0",
            "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"}


def rt(tmp_path, proj, *args):
    cp = subprocess.run([sys.executable, str(RUN_TESTS), *args], cwd=proj, env=env(tmp_path), capture_output=True, text=True, timeout=120)
    cp.both = cp.stdout + cp.stderr
    return cp


def summary(proj):
    return json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def test_full_green_check_green(tmp_path):
    proj = project(tmp_path, "true")
    cp = rt(tmp_path, proj, "--full")
    assert cp.returncode == 0, cp.both
    assert summary(proj)["check"]["exit"] == 0 and summary(proj)["check"]["command"] == "true"


def test_full_green_check_red(tmp_path):
    proj = project(tmp_path, RED)
    cp = rt(tmp_path, proj, "--full")
    assert cp.returncode == 1, cp.both
    s = summary(proj)
    assert s["failed"] == 1 and s["check"]["exit"] == 2
    assert f"-::check failed (exit 2) from `{RED}`: Found 2 errors" in s["failures"]
    assert "run_tests: check exit 2" in cp.stderr


def test_full_red_tests_still_run_check(tmp_path):
    proj = project(tmp_path, RED, test="echo 1 failed; exit 1")
    cp = rt(tmp_path, proj, "--full")
    assert cp.returncode == 1, cp.both
    assert summary(proj)["failed"] == 2 and summary(proj)["check"]["exit"] == 2


def test_fast_skips_check(tmp_path):
    proj = project(tmp_path, RED, extra={"test_file": "echo 1 passed {files}"})
    (proj / "x").write_text("x", encoding="utf-8")
    cp = rt(tmp_path, proj, "--fast", "x")
    assert cp.returncode == 0, cp.both
    assert "check" not in summary(proj)


def test_task_skips_check(tmp_path):
    proj = project(tmp_path, RED)
    (proj / "docs" / "plans").mkdir(parents=True)
    plan = make_plan(proj / "docs" / "plans", [{"id": "T1", "owns": "src/"}], name="p.md")
    cp = rt(tmp_path, proj, "--full", "--task", "T1", "--plan", str(plan))
    assert "check" not in summary(proj), cp.both


def test_no_check_key_no_summary_key(tmp_path):
    proj = project(tmp_path, None)
    cp = rt(tmp_path, proj, "--full")
    assert cp.returncode == 0, cp.both
    assert "check" not in summary(proj)


def test_check_timeout_is_red(tmp_path):
    proj = project(tmp_path, "sleep 30")
    cp = rt(tmp_path, proj, "--full", "--limit", "2")
    assert cp.returncode == 1, cp.both
    assert any("timed out" in f for f in summary(proj)["failures"]), cp.both


def test_check_output_in_log(tmp_path):
    proj = project(tmp_path, RED)
    rt(tmp_path, proj, "--full")
    log = (proj / summary(proj)["output"]).read_text(encoding="utf-8") if not os.path.isabs(summary(proj)["output"]) else open(summary(proj)["output"], encoding="utf-8").read()
    assert f"--- check: {RED}" in log and "Found 2 errors" in log


def test_background_wait_red_on_check(tmp_path):
    proj = project(tmp_path, RED)
    cp = rt(tmp_path, proj, "--full", "--background")
    wait = re.search(r"--wait (\S+)", cp.both)
    assert wait, cp.both
    done = rt(tmp_path, proj, "--wait", wait.group(1))
    assert done.returncode == 1, done.both


def test_stamp_hit_still_runs_check(tmp_path):
    proj = tmp_path / "proj"
    (proj / "src").mkdir(parents=True)
    (proj / "src" / "a.swift").write_text("x\n")
    (proj / ".superlite").mkdir()
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": "maxapp test", "check": RED}))
    (proj / ".gitignore").write_text(".superlite/\n")
    for args in (("init", "-q"), ("add", "-A"), ("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")):
        git_out(proj, *args)
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "maxapp"
    fake.write_text("#!/bin/sh\necho 'Executed 3 tests, with 0 failures'\n")
    fake.chmod(0o755)
    stamp(proj)
    cp = rt(tmp_path, proj, "--full")
    assert "no run" in cp.stderr and cp.returncode == 1, cp.both
    assert summary(proj)["check"]["exit"] == 2


def test_red_check_skips_unit_stamp(tmp_path):
    _, proj = make_repo(tmp_path)
    cmd = f'{sys.executable} -c "print(\'1 passed\')"'
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "python", "test": cmd, "check": RED}), encoding="utf-8")
    cp = subprocess.run([sys.executable, str(RUN_TESTS), "--full"], cwd=proj, capture_output=True, text=True, env={k: v for k, v in os.environ.items() if k not in ENV_DROP})
    assert cp.returncode == 1, cp.stdout + cp.stderr
    assert "unit layer stamped" not in cp.stderr and unit_line(proj).startswith("unit stale"), cp.stderr


def test_run_check_unit(tmp_path, monkeypatch):
    import argparse
    monkeypatch.chdir(tmp_path)
    a = argparse.Namespace(limit=None, summary=str(tmp_path / "s.json"), lock_wait=None)
    counts, failures = {"passed": 1, "failed": 0, "skipped": 0, "skipped_tests": []}, []
    out = run_tests.run_check(a, {"check": "true"}, None, dict(os.environ), None, counts, failures)
    assert counts["failed"] == 0 and failures == [] and isinstance(out, str)
    run_tests.run_check(a, {"check": RED}, None, dict(os.environ), None, counts, failures)
    assert counts["failed"] == 1
    assert failures == [("-", 0, f"check failed (exit 2) from `{RED}`: Found 2 errors")]
