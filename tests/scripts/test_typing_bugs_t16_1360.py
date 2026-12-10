"""superlite.core.proc (once _pyrun.py) keeps its docstring whole and has `from __future__ import annotations` as a real first import (#1360)."""

import ast
from pathlib import Path

SRC = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "superlite"
    / "core"
    / "proc.py"
)


def test_pyrun_future_import_is_a_real_first_import():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    imports = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    first = imports[0]
    assert isinstance(first, ast.ImportFrom) and first.module == "__future__"


def test_pyrun_docstring_has_no_stray_import_line():
    doc = ast.get_docstring(ast.parse(SRC.read_text(encoding="utf-8"))) or ""
    assert "from __future__" not in doc
    assert "can\nimport pytest" in doc


def test_guard_tools_future_import_once_1360():
    guard = SRC.parents[3] / "skills" / "subagent-driven-development" / "scripts" / "guard_tools.py"
    tree = ast.parse(guard.read_text(encoding="utf-8"))
    futures = [
        n
        for n in tree.body
        if isinstance(n, ast.ImportFrom) and n.module == "__future__"
    ]
    assert len(futures) == 1
