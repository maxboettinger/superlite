"""Importing a paid experiment script must not start its runs (#1360). Read as syntax only: an import could spend money."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

EXPERIMENTS = Path(__file__).resolve().parents[2] / "bench" / "experiments"


@pytest.mark.parametrize("name", ["e4_review", "e5_tiers", "e8_detail"])
def test_runs_start_only_under_the_main_guard(name: str) -> None:
    body = ast.parse((EXPERIMENTS / f"{name}.py").read_text(encoding="utf-8")).body
    top = [n for n in body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.If))]
    names = {x.id for n in top for x in ast.walk(n) if isinstance(x, ast.Name)}
    assert "ThreadPoolExecutor" not in names
