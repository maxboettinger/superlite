"""F-T1-1, F-T1-3, F-T1-4: a pass-through gate word that makes pytest exit 1 over a green result is RED.

The gate is a real gate word (`--maxfail=7`), so the run stays labelled full; the built-in pytest
runner and a JUnit-writing pytest test-cmd.json command both report it red and stamp nothing.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from helpers.runner import project, read, run_tests_env_args_run as run, summary  # noqa: E402

GATE = "--maxfail=7"


def gate_project(tmp_path, junit=False):
    project(tmp_path)
    (tmp_path / "conftest.py").write_text(
        "def pytest_sessionfinish(session, exitstatus):\n"
        "    if session.config.getoption('maxfail') == 7:\n"
        "        session.exitstatus = 1\n", encoding="utf-8")
    cfg = tmp_path / ".superlite" / "test-cmd.json"
    if junit:
        cfg.write_text(json.dumps({"language": "python", "test": f"{sys.executable} -m pytest tests -p no:cacheprovider --junitxml=junit.xml",
                                   "junit": "junit.xml"}), encoding="utf-8")
    else:
        cfg.unlink()
    return tmp_path


def assert_red(tmp_path, cp):
    assert cp.returncode == 1, cp.both
    data = summary(tmp_path)
    assert data["mode"] == "full"
    assert data["failed"] >= 1
    assert "exit 1 from pytest (a pass-through gate failed)" in str(data)
    assert "failed=1" in read(tmp_path, "ledger.md")  # a red run: finish_run stamps no unit layer and closes no failure


def test_gate_exit_is_red(tmp_path):
    gate_project(tmp_path)
    assert_red(tmp_path, run(tmp_path, "--full", "--", GATE))


def test_gate_exit_is_red_with_junit_command(tmp_path):
    gate_project(tmp_path, junit=True)
    assert_red(tmp_path, run(tmp_path, "--full", "--", GATE))


def test_no_passthrough_keeps_verdict(tmp_path):
    gate_project(tmp_path)
    cp = run(tmp_path, "--full")
    assert cp.returncode == 0, cp.both


def test_no_passthrough_keeps_verdict_with_junit_command(tmp_path):
    gate_project(tmp_path, junit=True)
    cp = run(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["mode"] == "full"


def gate_line(text):
    import argparse
    import run_tests
    failures, counts = [], {"failed": 0}
    run_tests.gate_exit_red(argparse.Namespace(passthrough=["--cov"]), 1, counts, failures, text)
    return failures[0][2]


def test_coverage_success_line_is_not_the_gate_line():
    out = "Required test coverage of 90% reached. Total coverage: 95.00%\n"
    assert gate_line(out) == "exit 1 from pytest (a pass-through gate failed)"


def test_coverage_failure_line_is_the_gate_line():
    out = "FAIL Required test coverage of 90% not reached. Total coverage: 50.00%\n"
    assert gate_line(out).startswith("FAIL Required test coverage of 90% not reached")
