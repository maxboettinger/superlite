"""F-T1-1: a pass-through gate that makes pytest exit 1 over a green junit is RED."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from test_run_tests_env_args_598 import project, read, run, summary  # noqa: E402


def gate_project(tmp_path):
    project(tmp_path)
    (tmp_path / "conftest.py").write_text(
        "def pytest_sessionfinish(session, exitstatus):\n"
        "    if session.config.getoption('--gate-on', default=False):\n"
        "        session.exitstatus = 1\n"
        "def pytest_addoption(parser):\n"
        "    parser.addoption('--gate-on', action='store_true')\n", encoding="utf-8")
    (tmp_path / ".superlite" / "test-cmd.json").unlink()
    return tmp_path


def test_gate_exit_is_red(tmp_path):
    gate_project(tmp_path)
    cp = run(tmp_path, "--full", "--", "--gate-on")
    assert cp.returncode == 1, cp.both
    data = summary(tmp_path)
    assert data["failed"] >= 1
    assert "exit 1 from pytest (a pass-through gate failed)" in str(data)
    assert not (tmp_path / ".superlite" / "test-summary-full.json").exists()


def test_no_passthrough_keeps_verdict(tmp_path):
    gate_project(tmp_path)
    cp = run(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
