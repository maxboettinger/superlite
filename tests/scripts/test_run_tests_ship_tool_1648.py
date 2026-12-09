"""#1648: run_tests reads the ship tool name for placement (xcode lock), bundle checks and detection."""
from __future__ import annotations

import sys

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402
import testcmd  # noqa: E402


def test_unset_plain(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SHIP_TOOL", raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    assert run_tests.lock_toolchain({"command": "maxapp test"}) == "shell"
    bundle = tmp_path / "x.xcresult"
    assert run_tests.outside_bundles([str(bundle)], tmp_path / "tree", "maxapp test") == [str(bundle)]


def test_other_tool_detected(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    assert testcmd.is_maxapp_command("acme test")
    assert run_tests.lock_toolchain({"command": "acme test"}) == "xcode"
    assert run_tests.lock_toolchain({"command": "maxapp test"}) == "shell"
    assert run_tests.outside_bundles(["/elsewhere/x.xcresult"], "/tree", "acme test") == []


def test_no_tool_literal_in_strings():
    import ast

    tree = ast.parse((SCRIPTS / "run_tests.py").read_text(encoding="utf-8"))
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    bad = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and "maxapp" in n.value and id(n) not in docs]
    assert bad == []
