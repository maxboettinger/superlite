"""#1371: multi-line @Suite attributes and a test target folder in Swift test selection."""
from __future__ import annotations

import json
import os
import sys

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import testcmd  # noqa: E402


def test_multiline_suite_attribute():
    text = "@Suite(\n    .enabled(if: Flag.on)\n)\nstruct Name {\n    @Test func a() {}\n}\n"
    assert testcmd.swift_suites(text) == ["Name"]


def test_closing_paren_on_decl_line():
    assert testcmd.swift_suites("@Suite(\n  .serialized\n) struct Name {\n  @Test func a() {}\n}\n") == ["Name"]
    text = "@Suite(.serialized,\n  .tags(.x)) final class Old: XCTestCase {\n  func testA() {}\n}\n"
    assert testcmd.swift_suites(text) == ["Old"]


def test_paren_in_string_not_counted():
    assert testcmd.swift_suites('@Suite("a ( b")\nstruct S {\n  @Test func a() {}\n}\n') == ["S"]


def project(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    exe = bindir / "maxapp"
    exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    root = tmp_path / "app"
    (root / "Tests" / "AppTests").mkdir(parents=True)
    (root / "Sources" / "App").mkdir(parents=True)
    (root / "Package.swift").write_text('// swift\n.testTarget(name: "AppTests")\n', encoding="utf-8")
    (root / "Tests" / "AppTests" / "ATests.swift").write_text("struct ATests {\n  @Test func a() {}\n}\n", encoding="utf-8")
    (root / ".superlite").mkdir()
    (root / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "swift", "test": "maxapp test {only_testing}"}), encoding="utf-8")
    return root


def test_target_folder_maps_to_target(tmp_path, monkeypatch):
    root = project(tmp_path, monkeypatch)
    for p in ("Tests/AppTests", "Tests/AppTests/"):
        command = testcmd.resolve(root, [p])["command"]
        assert "--only AppTests" in command and "/ATests" not in command
        assert testcmd.unfiltered_paths(root, [p]) == []


def test_non_target_folder_still_unmapped(tmp_path, monkeypatch):
    root = project(tmp_path, monkeypatch)
    assert testcmd.unfiltered_paths(root, ["Sources/App"]) == ["Sources/App"]


def test_brace_on_first_line_of_joined_attribute_line():
    text = "@Test func a() { #expect(\n  x == 1\n) }\nstruct After {\n  @Test func b() {}\n}\n"
    assert [(n, f, l) for n, f, l in testcmd.swift_types(text)] == [("After", 4, 6)]
    assert testcmd.swift_suites(text) == ["a()", "After"]
