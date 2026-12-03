"""Annotated scripts postpone annotation evaluation: `from __future__ import annotations` comes first (#1360)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"


@pytest.mark.parametrize("name", ["guard_lex", "gui_session"])
def test_future_annotations_is_the_first_import(name: str) -> None:
    body = ast.parse((SCRIPTS / f"{name}.py").read_text(encoding="utf-8")).body
    first = next(n for n in body if isinstance(n, (ast.Import, ast.ImportFrom)))
    assert isinstance(first, ast.ImportFrom)
    assert (first.module, [a.name for a in first.names]) == ("__future__", ["annotations"])
