"""Annotated scripts postpone annotation evaluation: `from __future__ import annotations` comes first (#1360)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("path", ["src/superlite/guard/lex.py", "skills/subagent-driven-development/scripts/gui_session.py"])
def test_future_annotations_is_the_first_import(path: str) -> None:
    body = ast.parse((ROOT / path).read_text(encoding="utf-8")).body
    first = next(n for n in body if isinstance(n, (ast.Import, ast.ImportFrom)))
    assert isinstance(first, ast.ImportFrom)
    assert (first.module, [a.name for a in first.names]) == ("__future__", ["annotations"])
