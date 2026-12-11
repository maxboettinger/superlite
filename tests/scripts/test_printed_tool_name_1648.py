"""#1648: messages and briefs name the configured ship tool, not a fixed `maxapp`; tool unset: `the ship tool`."""
import importlib
import json
import shlex
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import finish  # noqa: E402
from tools.golden import golden_remote  # noqa: E402
import plan_tools  # noqa: E402


def reload(name):
    if name == "backlog_brief":  # its ship-tool rules (BUILD_TAIL ...) moved to fleet_brief_rules (W2.0), read once at import too
        importlib.reload(importlib.import_module("superlite.fleet.brief_rules"))
    return importlib.reload(importlib.import_module(name))


def test_stamp_line_other_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    (tmp_path / ".acme").write_text("test_paths=Sources\n", encoding="utf-8")
    line = finish.stamp_line(tmp_path, "abcdef0123456789", "none")
    assert "run acme test in" in line and "acme ship needs" in line and "maxapp" not in line
    (tmp_path / ".acme").write_text("x=1\n", encoding="utf-8")
    assert finish.stamp_line(tmp_path, "abc") == f"stamp: none (no ship gate: {tmp_path}/.acme sets no test_paths and no smoke_plan with ui_paths)"


def test_stamp_line_unset(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    assert finish.stamp_line(tmp_path, "abc").startswith("stamp: none (no ship tool configured")


def test_brief_names_tool(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    bb = reload("backlog_brief")
    try:
        assert "acme ship" in bb.CI_RULE and "`.acme` runs `acme test`" in bb.BUILD_TAIL and "maxapp" not in bb.BUILD_TAIL
        assert "{sl}" in bb.CI_RULE
        monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
        bb = reload("backlog_brief")
        assert "the ship tool ship" in bb.CI_RULE and "maxapp" not in bb.CI_RULE
    finally:
        monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "maxapp")
        reload("backlog_brief")


def test_golden_remote_follows_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    shim = str(tmp_path / "scripts" / "ci" / "acme")
    assert golden_remote.shim_paths(tmp_path)[0] == shim
    cfg = json.dumps({"test": f"{shlex.quote(shim)} remote 'pytest'"}).encode()
    got = json.loads(golden_remote.portable_test_cmd(cfg, golden_remote.shim_paths(tmp_path)))
    assert got == {"test": "acme remote 'pytest'"}
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    assert golden_remote.shim_paths(tmp_path) == []


def test_repo_ship_lint_names_tool(monkeypatch):
    from types import SimpleNamespace
    task = SimpleNamespace(id="T1", repo={"root": "../other", "test": "make", "ship": ""}, fields={})
    plan = SimpleNamespace(tasks=[task], path=None)
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    msgs = [str(i) for i in plan_tools.repo_issues(plan)]
    assert any("e.g. acme ship -C {tree}" in m for m in msgs) and not any("maxapp" in m for m in msgs)
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    msgs = [str(i) for i in plan_tools.repo_issues(plan)]
    assert any("e.g. the ship tool ship -C {tree}" in m for m in msgs)


def test_wave_wait_without_tool_names_no_remote_command(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    bb = reload("backlog_brief")
    try:
        text = bb.WAVE_WAIT.format(sl="/s/sl")
        assert "a one-off remote run) that fits one Bash call" in text and "maxapp" not in text and "remote '<command>'" not in text
    finally:
        monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "maxapp")
        reload("backlog_brief")


def test_build_tail_without_tool_has_no_marker_file_clause(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    bb = reload("backlog_brief")
    try:
        assert "a project with `." not in bb.BUILD_TAIL and "the ship tool test" not in bb.BUILD_TAIL
        assert "the verdict is `sl run_tests` (the project's test command; a full run whose tree a green test stamp covers returns" in bb.BUILD_TAIL
    finally:
        monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "maxapp")
        reload("backlog_brief")
