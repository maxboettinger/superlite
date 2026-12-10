"""#598: run_tests runs one xcodebuild per destination, merges the results and warns about platforms a full run skipped."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import run_tests  # noqa: E402

from helpers.destinations import FAKE, IOS, MAC, RUN_TESTS, child_env, project, run, summary


def ran(tmp_path):
    log = tmp_path / "fake.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def test_red_destination_named(tmp_path):
    project(tmp_path, [MAC, IOS])
    cp = run(tmp_path, "--full", red=True)
    assert cp.returncode == 1, cp.both
    assert "destination platform=macOS: exit 65" in " ".join(summary(tmp_path)["failures"])
    assert ran(tmp_path) == [MAC, IOS]


def test_platform_warning_full_run(tmp_path):
    pkg = 'let package = Package(name: "P", platforms: [.iOS(.v17), .macOS(.v14)], targets: [])\n'
    project(tmp_path, None, "xcodebuild test -scheme A -destination 'platform=iOS Simulator,name=iPhone 16'", package=pkg)
    cp = run(tmp_path, "--full")
    assert "WARNING: Package.swift declares iOS, macOS" in cp.stderr, cp.both
    assert "macOS" in summary(tmp_path)["warning"]
    started = run(tmp_path, "--full", "--background")
    path = next(ln.split(" ", 1)[1] for ln in started.stdout.splitlines() if ln.startswith("summary: "))
    waited = run(tmp_path, "--wait", path)
    assert waited.stderr.index("warning: ") < waited.stderr.index("tests (full)"), waited.both


def test_full_runs_every_destination(tmp_path):
    project(tmp_path, [MAC, IOS])
    cp = run(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert ran(tmp_path) == [MAC, IOS]
    assert "run_tests: destination platform=macOS" in (Path(summary(tmp_path)["output"]).read_text(encoding="utf-8"))


def test_fast_runs_first_destination(tmp_path):
    project(tmp_path, [MAC, IOS])
    (tmp_path / "FooTests.swift").write_text("import XCTest\n", encoding="utf-8")
    cp = run(tmp_path, "--fast", "FooTests.swift")
    assert ran(tmp_path) == [MAC], cp.both


def test_destination_flag_overrides(tmp_path):
    project(tmp_path, [MAC, IOS])
    run(tmp_path, "--full", "--destination", IOS)
    assert ran(tmp_path) == [IOS]


def test_destination_all(tmp_path):
    project(tmp_path, [MAC, IOS])
    (tmp_path / "FooTests.swift").write_text("import XCTest\n", encoding="utf-8")
    run(tmp_path, "--fast", "FooTests.swift", "--destination", "all")
    assert ran(tmp_path) == [MAC, IOS]


def test_counts_summed(tmp_path):
    project(tmp_path, [MAC, IOS])
    run(tmp_path, "--full")
    assert summary(tmp_path)["passed"] == 4


def test_non_xcodebuild_warns_runs_once(tmp_path):
    project(tmp_path, [MAC, IOS], command="echo 'Executed 2 tests, with 0 failures (0 unexpected)' >> $FAKE_LOG")
    cp = run(tmp_path, "--full")
    assert "destinations need an xcodebuild command; ran `" in cp.stderr, cp.both
    assert len(ran(tmp_path)) == 1


def test_no_warning_when_covered(tmp_path):
    pkg = 'let package = Package(name: "P", platforms: [.iOS(.v17), .macOS(.v14)], targets: [])\n'
    project(tmp_path, [MAC, IOS], package=pkg)
    cp = run(tmp_path, "--full")
    assert "WARNING" not in cp.stderr, cp.both
    assert "warning" not in summary(tmp_path)


def test_child_env_ignores_outer_disk_floor(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "100000")
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", "x")
    env = child_env(tmp_path)
    assert (env["SUPERLITE_DISK_FLOOR_GB"], env["SUPERLITE_DISK_WARN_GB"], env["SUPERLITE_MACHINE_LIMIT"]) == ("0", "0", "0")
    assert env["SUPERLITE_HOME"] == str(tmp_path / "home") and env["SUPERLITE_USER_TEST_CMD"] == "x"
