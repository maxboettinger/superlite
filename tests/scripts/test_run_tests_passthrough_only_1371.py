"""#1371: a passthrough --only that conflicts with the --fast filter is refused (GitHub #1371)."""
from __future__ import annotations

import json
import sys

from test_run_tests_swift_only_testing import SCRIPTS, rt, xcode_repo  # noqa: F401  # puts the scripts folder on sys.path

import run_tests  # noqa: E402

CFG = {"language": "swift", "test": "echo FULL > .superlite/got.txt", "test_file": "echo ran > .superlite/got.txt; echo {only_testing}"}


def test_passthrough_only_detected():
    assert run_tests.passthrough_only(["--only", "App/X"]) == "--only App/X"
    assert run_tests.passthrough_only(["--only=App"]) == "--only=App"
    assert run_tests.passthrough_only(["-only-testing:App"]) == "-only-testing:App"
    assert run_tests.passthrough_only(["-v"]) is None


def test_passthrough_only_refused(tmp_path):
    root = xcode_repo(tmp_path, CFG)
    cp = rt(root, "--fast", "AppTests/FooTests.swift", "--", "--only", "App")
    assert cp.returncode == 2, cp.stderr
    assert "--only App" in cp.stderr
    assert "--fast paths already select the tests" in cp.stderr
    assert "--fast Tests/<Target>" in cp.stderr and "--fast <Target>" in cp.stderr
    assert not (root / ".superlite" / "got.txt").exists()
    assert not (root / ".superlite" / "incidents.jsonl").exists()


def test_passthrough_without_fast_filter_runs(tmp_path):
    root = xcode_repo(tmp_path, CFG)
    cp = rt(root, "--full", "--", "--only", "App")
    assert "already select the tests" not in cp.stderr
    assert "echo FULL > .superlite/got.txt --only App" in cp.stderr  # the --full command ran with the pass-through
    assert (root / ".superlite" / "got.txt").read_text(encoding="utf-8").split() == ["FULL", "--only", "App"]
