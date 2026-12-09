"""#1563: PLATFORM counts what `swift test` and `maxapp test` build on this host."""
from __future__ import annotations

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
