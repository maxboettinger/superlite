"""tools/measure_complexity.py: the scope rule, the McCabe count, the import graph and the cycle finder."""
import ast

import pytest

from tools import measure_complexity as mc


@pytest.mark.parametrize("path, scope", [
    ("skills/subagent-driven-development/scripts/state.py", "runtime"),
    ("skills/subagent-driven-development/probes/pack/deep.py", "runtime"),
    ("src/superlite/core/state.py", "runtime"),
    ("hooks/_entry.py", "runtime"),
    ("skills/subagent-driven-development/scripts/bench_run.py", "dev"),
    ("skills/subagent-driven-development/scripts/release.py", "dev"),
    ("tools/bench/bench_run.py", "dev"),
    ("hooks/session-start", "shell"),
    ("skills/subagent-driven-development/scripts/sl", "shell"),
    ("hooks/hooks.json", None),
    ("tests/scripts/fixtures/fleet/herdr", "tests"),
    ("docs/tools.md", None),
])
def test_scope(path, scope):
    assert mc.scope(path) == scope


def test_unit_cc_counts_branches_and_leaves_nested_functions_out():
    fn = ast.parse(
        "def f(a, b):\n"
        "    if a and b or a:\n"          # if + two extra operands
        "        return [x for x in a if x]\n"  # clause + condition
        "    def g():\n"
        "        while a: pass\n"
        "    return 1 if b else 2\n"      # conditional expression
    ).body[0]
    assert mc.unit_cc(fn) == 1 + 3 + 2 + 1
    assert mc.unit_cc(fn.body[1]) == 2


def test_lines_counts_like_git_grep():
    assert [mc.lines(b) for b in (b"", b"a\n", b"a\nb", b"\0\n\n")] == [0, 1, 2, 0]


def test_module_name():
    assert mc.module_name("src/superlite/core/__init__.py") == "superlite.core"
    assert mc.module_name("skills/x/probes/pack/deep.py") == "pack.deep"
    assert mc.module_name("skills/x/scripts/state.py") == "state"


def test_imports_resolve_lazy_relative_and_literal_forms():
    known = {"superlite.core", "superlite.core.state", "superlite.core.paths", "fleet", "jsonfile"}
    src = (
        "import os, jsonfile\n"
        "from . import paths\n"
        "from .state import load\n"
        "def f():\n"
        "    import fleet.sub\n"
        "    importlib.import_module('superlite.core')\n"
    )
    got = mc.imports(ast.parse(src), "superlite.core.x", False, known)
    assert got == {"jsonfile", "superlite.core.paths", "superlite.core.state", "fleet", "superlite.core"}


def test_cyclic_reports_only_components_with_two_or_more_modules():
    graph = {"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"a"}, "e": {"f"}, "f": {"e"}, "g": set()}
    assert sorted(mc.cyclic(graph)) == [["a", "b", "c"], ["e", "f"]]


def test_measure_reports_a_cut_against_itself_of_zero():
    tree = {"skills/x/scripts/a.py": b"import b\n", "skills/x/scripts/b.py": b"def f():\n    import a\n",
            "tests/t.py": b"x = 1\n", "hooks/h": b"#!/bin/bash\n"}
    m = mc.measure(tree)
    assert m["runtime"]["cyclic_modules"] == 2
    assert m["repo"] == {"files": 4, "lines": 5}
    assert all(r["cut_percent"] == 0 for r in mc.rows(m, m))
