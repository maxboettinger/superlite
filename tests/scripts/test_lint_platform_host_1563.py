"""#1563: PLATFORM counts what `swift test` and `maxapp test` build on this host."""
from __future__ import annotations

import os
import subprocess

import pytest

from test_lint_swift_594 import plan_tools, platform


def run(tmp_path, monkeypatch, host, test, conds):
    monkeypatch.setattr(plan_tools.sys, "platform", host)
    return platform(tmp_path, {"language": "swift", "test": test}, [*conds, "#endif"])


def test_swift_test_covers_macos_on_a_mac(tmp_path, monkeypatch):
    assert run(tmp_path, monkeypatch, "darwin", "swift test", ["#if os(macOS)", "#if canImport(AppKit)"]) == []


def test_swift_test_covers_linux_on_linux(tmp_path, monkeypatch):
    assert run(tmp_path, monkeypatch, "linux", "swift test", ["#if os(Linux)"]) == []
    assert len(run(tmp_path, monkeypatch, "linux", "swift test", ["#if os(macOS)"])) == 1


def test_swift_test_with_triple_covers_nothing(tmp_path, monkeypatch):
    assert len(run(tmp_path, monkeypatch, "darwin", "swift test --triple x86_64-unknown-linux-gnu", ["#if os(macOS)"])) == 1


@pytest.mark.parametrize("host", ["darwin", "linux"])
def test_maxapp_test_covers_macos(tmp_path, monkeypatch, host):
    assert run(tmp_path, monkeypatch, host, "maxapp test", ["#if os(macOS)"]) == []
    assert len(run(tmp_path, monkeypatch, host, "maxapp test", ["#if os(iOS)"])) == 1


def test_maxapp_test_ios_covers_ios_simulator(tmp_path, monkeypatch):
    assert run(tmp_path, monkeypatch, "darwin", "maxapp test --ios", ["#if os(iOS)", "#if targetEnvironment(simulator)"]) == []
    assert len(run(tmp_path, monkeypatch, "darwin", "maxapp test --ios-only", ["#if os(macOS)"])) == 1


def test_negated_host_cond_still_warns(tmp_path, monkeypatch):
    assert len(run(tmp_path, monkeypatch, "darwin", "swift test", ["#if !os(macOS)"])) == 1


def test_warning_text_names_the_test_command(tmp_path, monkeypatch):
    out = run(tmp_path, monkeypatch, "darwin", "swift test", ["#if os(iOS)"])
    assert out and all("; the project's test command does not build it: " in w and "a build for the host platform skips it" not in w for w in out)


def test_host_conds(monkeypatch):
    monkeypatch.setattr(plan_tools.sys, "platform", "linux")
    assert plan_tools.host_conds() == {"os(Linux)", "canImport(Glibc)"}
    monkeypatch.setattr(plan_tools.sys, "platform", "darwin")
    assert plan_tools.host_conds() == plan_tools.destination_conds("platform=macOS")
    monkeypatch.setattr(plan_tools.sys, "platform", "win32")
    assert plan_tools.host_conds() == set()


def test_quoted_separator_is_not_a_segment(tmp_path, monkeypatch):
    assert len(run(tmp_path, monkeypatch, "darwin", "printf 'x ; swift test ; y'", ["#if os(macOS)"])) == 1


def test_env_assignment_before_swift_test(tmp_path, monkeypatch):
    assert run(tmp_path, monkeypatch, "darwin", "make lint && FOO=1 swift test", ["#if os(macOS)"]) == []


def test_maxapp_test_full_ios_covers_ios(tmp_path, monkeypatch):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=env, capture_output=True)
    assert len(run(tmp_path, monkeypatch, "darwin", "maxapp test", ["#if os(iOS)"])) == 1
    (tmp_path / ".maxapp").write_text("test_full=macOS iOS\n", encoding="utf-8")
    assert run(tmp_path, monkeypatch, "darwin", "maxapp test", ["#if os(iOS)"]) == []


@pytest.mark.parametrize("flag", ["--triple=x86_64-unknown-linux-gnu", "--swift-sdk=wasm"])
def test_equals_form_cross_flag_covers_nothing(tmp_path, monkeypatch, flag):
    assert len(run(tmp_path, monkeypatch, "darwin", f"swift test {flag}", ["#if os(macOS)"])) == 1


def test_test_command_matches_the_configured_ship_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "othertool")
    assert plan_tools._command_conds("othertool test") == plan_tools.destination_conds("platform=macOS")
    assert plan_tools._command_conds("maxapp test") == set()
