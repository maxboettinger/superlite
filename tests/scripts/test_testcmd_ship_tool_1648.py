"""#1648: testcmd and suite_stamp read the ship tool name: marker, PATH lookup, `<tool> test`, stamp folder."""
from __future__ import annotations

import os
import subprocess
import sys

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import suite_stamp  # noqa: E402
import testcmd  # noqa: E402


def fake_tool(tmp_path, monkeypatch, name):
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    exe = bindir / name
    exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))


def project(tmp_path, marker):
    root = tmp_path / "app"
    root.mkdir()
    (root / "Package.swift").write_text("// swift\n", encoding="utf-8")
    (root / marker).write_text("package=App\npackage_scheme=App\n", encoding="utf-8")
    return root


def test_unset_ignores_marker(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SHIP_TOOL", raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    fake_tool(tmp_path, monkeypatch, "maxapp")
    root = project(tmp_path, ".maxapp")
    assert testcmd.detect_maxapp(root) is None
    assert testcmd.resolve(root)["command"] != "maxapp test"
    assert suite_stamp.green_base(root, "maxapp test", []) is None


def test_other_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    fake_tool(tmp_path, monkeypatch, "acme")
    root = project(tmp_path, ".acme")
    assert testcmd.resolve(root)["command"] == "acme test"
    assert testcmd.is_maxapp_command("acme test --only X")
    assert not testcmd.is_maxapp_command("maxapp test")


def test_regex_escaped(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "a.b")
    assert testcmd.is_maxapp_command("a.b test")
    assert not testcmd.is_maxapp_command("axb test")
    assert suite_stamp.maxapp_test("a.b test")
    assert not suite_stamp.maxapp_test("axb test")


def test_remote_follows_tool(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    assert testcmd.is_remote_command("acme remote --host h test")
    assert not testcmd.is_remote_command("maxapp remote --host h test")


def test_stamp_folder_follows_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    root = tmp_path / "r"
    root.mkdir()

    def git(*a):
        return subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, check=True, env=env).stdout.strip()

    git("init", "-q")
    git("config", "user.email", "a@b")
    git("config", "user.name", "n")
    (root / "f.txt").write_text("x", encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "c")
    tree = git("rev-parse", "HEAD^{tree}")
    common = root / ".git"
    for folder in ("acme", "maxapp"):
        d = common / folder / "test"
        d.mkdir(parents=True)
        (d / f"{tree}.macOS").write_text(f"tree={tree}\nplatform=macOS\ncommit=x\ntests=3\n", encoding="utf-8")
        if folder == "maxapp":
            (d / f"{tree}.macOS").unlink()
    got = suite_stamp.green_base(root, "acme test", [])
    assert got is not None and got["tests"] == 3 and "/acme/test/" in got["stamps"][0]


def test_remote_test_file_and_fetch_follow_tool(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    form = testcmd.remote_test_file("acme remote --host h test", "x {files}")
    assert form is not None and form.startswith("acme remote --host h")
    assert testcmd.remote_test_file("maxapp remote --host h test", "x {files}") is None
    fetched = testcmd.remote_fetch("acme remote --host h test", "out")
    assert fetched is not None and "--fetch out" in fetched
    assert testcmd.remote_fetch("maxapp remote --host h test", "out") is None
