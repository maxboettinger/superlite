"""The import rules of src/superlite: a strict layer order, no cycle, no path edits, nothing from outside the package.

    L0 core <- L1 pure domains <- L2a orchestrator <- L2b workflow <- L2c fleet <- L2d backlog <- L2e reporting <- L3 shells

A module imports its own layer's package and lower layers only; the L1 domains never import each other. Imports inside
functions count like top-level ones. A new package fails here until LAYERS names it.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tools import measure_complexity as mc

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "superlite"
L1 = ("guard", "plan", "testing", "gitops", "metrics", "feedback", "opinion", "backends")
LAYERS = {"core": 0, **dict.fromkeys(L1, 1), "orchestrator": 2, "workflow": 3, "fleet": 4, "backlog": 5, "reporting": 6,
          "cli": 7, "hooks": 7}
FLAT = {p.stem for p in (ROOT / "skills" / "subagent-driven-development" / "probes").glob("*.py")}  # the probe scripts beside the package


def _sources() -> dict[str, tuple[Path, ast.Module]]:
    out = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        out[mc.module_name(rel)] = (path, ast.parse(path.read_text(encoding="utf-8"), filename=rel))
    return out


SOURCES = _sources()
GRAPH = {name: mc.imports(tree, name, path.name == "__init__.py", set(SOURCES)) for name, (path, tree) in SOURCES.items()}


def domain(module: str) -> str:
    """superlite.core.state -> core; superlite.cli -> cli; the package itself -> ''."""
    return module.split(".")[1] if "." in module else ""


def imported_roots(tree: ast.Module) -> set[str]:
    """The first name of every absolute import in the file, at any depth."""
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_the_package_has_modules():
    assert "superlite.core.state" in SOURCES  # an empty scan would pass every rule below


def test_every_package_has_a_layer():
    unknown = sorted({domain(m) for m in SOURCES} - set(LAYERS) - {""})
    assert not unknown, f"name the layer of {unknown} in LAYERS"


def test_no_import_cycle():
    assert mc.cyclic(GRAPH) == []


@pytest.mark.parametrize("module", sorted(SOURCES))
def test_imports_point_down(module):
    here = domain(module)
    for target in sorted(GRAPH[module]):
        there = domain(target)
        if not here or not there or here == there:
            continue  # the package root holds no code; a package may import itself
        assert LAYERS[there] < LAYERS[here], f"{module} (L{LAYERS[here]}) imports {target} (L{LAYERS[there]})"


@pytest.mark.parametrize("module", sorted(SOURCES))
def test_no_path_edits_and_no_outside_code(module):
    tree = SOURCES[module][1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in ("path", "meta_path", "path_hooks"):
            assert not (isinstance(node.value, ast.Name) and node.value.id == "sys"), f"{module}:{node.lineno} touches sys.{node.attr}"
    outside = imported_roots(tree) & (FLAT | {"tools", "bench", "tests", "scripts"})
    assert not outside, f"{module} imports {sorted(outside)}: probe scripts and repository tools stay outside the package"


def test_the_rules_catch_a_violation():
    low = ast.parse("def f():\n    from superlite.fleet import state\n")
    names = {"superlite.core.x", "superlite.fleet.state"}
    assert mc.imports(low, "superlite.core.x", False, names) == {"superlite.fleet.state"}
    assert LAYERS["fleet"] > LAYERS["core"]
    assert imported_roots(ast.parse("def f():\n    import fleet_state\nfrom tools.bench import bench\n")) == {"fleet_state", "tools"}
