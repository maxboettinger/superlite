"""Importing a paid experiment script must not start its runs (#1360, #1474). Read as syntax only: an import could spend money."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

EXPERIMENTS = Path(__file__).resolve().parents[2] / "bench" / "experiments"
SCRIPTS = sorted(p.name for p in EXPERIMENTS.glob("*.py") if p.name != "common.py")  # common.py: the helpers the scripts import
PAID = frozenset({"run_claude", "ThreadPoolExecutor", "ProcessPoolExecutor", "subprocess"})
FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def is_main_guard(node: ast.stmt) -> bool:
    return isinstance(node, ast.If) and not node.orelse and ast.unparse(node.test) == "__name__ == '__main__'"


def names(nodes: list[ast.stmt]) -> set[str]:
    return {x.id for n in nodes for x in ast.walk(n) if isinstance(x, ast.Name)}


def paid_names(body: list[ast.stmt]) -> set[str]:
    """PAID plus every function of the file that reaches one of them."""
    used = {n.name: names([n]) for n in body if isinstance(n, FUNCS)}
    paid = set(PAID)
    while True:
        more = {f for f, u in used.items() if f not in paid and u & paid}
        if not more:
            return paid
        paid |= more


def test_every_experiment_is_checked() -> None:
    assert {"e2_e6_cache.py", "e4_review.py", "e5_tiers.py", "e8_detail.py"} <= set(SCRIPTS)


@pytest.mark.parametrize("name", SCRIPTS)
def test_runs_start_only_under_the_main_guard(name: str) -> None:
    body = ast.parse((EXPERIMENTS / name).read_text(encoding="utf-8")).body
    paid = paid_names(body)
    guards = [n for n in body if is_main_guard(n)]
    top = [n for n in body if not isinstance(n, FUNCS) and not is_main_guard(n)]
    assert not names(top) & paid, f"{name} names {names(top) & paid} at import time"
    assert names(guards) & paid, f"{name}: the main guard starts no run"
