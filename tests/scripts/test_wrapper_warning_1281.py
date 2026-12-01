"""#1281: no shared-DerivedData warning for a `maxapp test` command, whatever options follow."""
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_tests as rt  # noqa: E402
import suite_stamp as ss  # noqa: E402


def xcode_root(tmp_path):
    root = tmp_path / "root"
    (root / "App.xcodeproj").mkdir(parents=True)
    tree = root / ".superlite" / "trees" / "worker-W1"
    tree.mkdir(parents=True)
    return root, tree


@pytest.mark.parametrize("cmd", [
    "maxapp test",
    "maxapp test --ios",
    "maxapp test --only AppTests/FooTests",
    "maxapp test --ios --only AppTests/FooTests --only AppTests/BarTests",
    "/usr/local/bin/maxapp test --only 'AppTests/Foo Tests'",
])
def test_no_warning_for_a_maxapp_test_command(tmp_path, cmd):
    root, tree = xcode_root(tmp_path)
    assert rt.wrapped_build_warning(cmd, tree, root, "swift") is None


@pytest.mark.parametrize("cmd", [
    "maxapp build",
    "maxapp",
    "maxapptest test --only A/B",
    "sh maxapp test --only A/B",
    "maxapp test 'unclosed",
])
def test_other_commands_still_warn(tmp_path, cmd):
    root, tree = xcode_root(tmp_path)
    line = rt.wrapped_build_warning(cmd, tree, root, "swift")
    assert line is not None and "builds in the shared DerivedData" in line


def test_maxapp_test_reads_any_options():
    assert ss.maxapp_test("maxapp test") is True
    assert ss.maxapp_test("maxapp test --only A/B") is True
    assert ss.maxapp_test("/opt/bin/maxapp test --ios --only A/B") is True
    assert ss.maxapp_test("maxapp build") is False
    assert ss.maxapp_test("xcodebuild test -scheme X") is False
    assert ss.maxapp_test("") is False
    assert ss.maxapp_test("maxapp test 'unclosed") is False


def test_platform_reader_unchanged():
    assert ss.maxapp_platforms("maxapp test --only A/B") is None
    assert ss.maxapp_platforms("maxapp test --ios") == ["macOS", "iOS"]
