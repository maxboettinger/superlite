"""No fixed tool name (#1648): the scripts hold no `maxapp` string literal, define no per-project layout helper
(`remote_home`, `_repo_name`), and `scripts/sl` names no tool outside its comment lines. Docstrings are not checked."""
import ast
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
SL = SCRIPTS / "sl"
LAYOUT_HELPERS = ("remote_home", "_repo_name")


def _script_files():
    return sorted(SCRIPTS.glob("*.py"))


def _docstring_nodes(tree):
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docs.add(first.value)
    return docs


def test_no_tool_literal():
    offenders = []
    for path in _script_files():
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        lines = source.splitlines()
        docs = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node not in docs
                and "maxapp" in node.value.lower()
            ):
                offenders.append(f"{path.name}:{node.lineno}: {lines[node.lineno - 1].strip()}")
    assert not offenders, "\n".join(offenders)


def test_no_layout_helpers():
    offenders = []
    for path in _script_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in LAYOUT_HELPERS:
                offenders.append(f"{path.name}:{node.lineno}: def {node.name}")
    assert not offenders, "\n".join(offenders)


def test_shell_scripts():
    offenders = []
    for number, line in enumerate(SL.read_text(encoding="utf-8").splitlines(), start=1):
        if line.lstrip().startswith("#"):
            continue
        if "maxapp" in line.lower():
            offenders.append(f"sl:{number}: {line.strip()}")
    assert not offenders, "\n".join(offenders)
