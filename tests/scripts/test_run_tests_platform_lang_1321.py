"""#1321: a non-Swift test command gets no declared-platforms warning."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402

RUN_TESTS = SCRIPTS / "run_tests.py"
PKG = 'let package = Package(name: "P", platforms: [.iOS(.v17), .macOS(.v14)], targets: [])\n'
ENV_DROP = ("SUPERLITE_STATE_DIR", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR")


def full_run(tmp_path, language, command):
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True)
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": language, "test": command}), encoding="utf-8")
    (proj / "Package.swift").write_text(PKG, encoding="utf-8")
    (proj / "run.sh").write_text("echo 'Executed 3 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds'\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=proj, check=True)
    env = {**{k: v for k, v in os.environ.items() if k not in ENV_DROP}, "SUPERLITE_HOME": str(tmp_path / "home"),
           "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0"}
    cp = subprocess.run([sys.executable, str(RUN_TESTS), "--full"], cwd=proj, env=env, capture_output=True, text=True, timeout=120)
    summ = json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    return cp, summ


def test_shell_language_no_platform_warning(tmp_path):
    cp, summ = full_run(tmp_path, "shell", "bash run.sh")
    assert "Package.swift declares" not in cp.stderr and "warning" not in summ, cp.stdout + cp.stderr


def test_swift_make_test_still_warns(tmp_path):
    cp, _ = full_run(tmp_path, "swift", "bash run.sh")
    assert "Package.swift declares" in cp.stderr, cp.stderr


def test_unknown_language_xcodebuild_still_warns(tmp_path):
    cp, _ = full_run(tmp_path, "unknown", "echo xcodebuild test -scheme X")
    assert "Package.swift declares" in cp.stderr, cp.stderr


@pytest.mark.parametrize("spec,command,dests,want", [
    ({"language": "shell"}, "bash run.sh", [], False),
    ({"language": "swift"}, "make test", [], True),
    ({"language": "unknown"}, "xcodebuild test -scheme X", [], True),
    ({"language": "shell"}, "maxapp test", [], True),
    ({"language": "shell"}, "bash run.sh", ["platform=macOS"], True),
])
def test_platform_warning_applies(spec, command, dests, want):
    assert run_tests.platform_warning_applies(spec, command, dests) is want


@pytest.mark.parametrize("language", ["", "unknown"])
def test_unnamed_language_make_test_still_warns(language):
    assert run_tests.platform_warning_applies({"language": language}, "make test", []) is True
