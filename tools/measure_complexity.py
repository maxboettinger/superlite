#!/usr/bin/env python3
"""Size and complexity scorecard: the working tree against the pinned baseline commit.

    python3 tools/measure_complexity.py [--json] [--base REV]

Both sides run through the same code, so the percentages compare like with like. The baseline side reads
blobs from git, the current side reads the tracked files of the working tree (uncommitted edits count).

Scopes (a path belongs to the first one that matches):
  dev tools   tools/**/*.py, and at the baseline the 23 flat scripts bench*.py, golden*.py, release.py
  runtime py  the plugin's Python: *.py under skills/, src/superlite/ and hooks/
  shell       hooks/* that are neither .py nor .json, and the `sl` launcher
  tests       every tracked file under tests/

Cyclomatic complexity is McCabe per function: 1, plus 1 for each if/elif, for, while, except, with, assert,
conditional expression, comprehension clause and comprehension condition, match case, and each extra
operand of and/or. Module-level code is one more unit per file. A nested function is its own unit.
Circular imports are the modules inside a strongly connected component of the runtime import graph, with
function-level (lazy) imports and literal importlib.import_module() calls counted as edges.

Exit codes: 0 measured, 2 usage or the baseline commit is missing.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

BASE = "6523a267b"
ROOT = Path(__file__).resolve().parents[1]
IMPORT_ROOT = re.compile(r"^(?:src|skills/[^/]+/(?:scripts|probes))/")
FLAT_DEV = re.compile(r"skills/[^/]+/scripts/(?:bench[^/]*|golden[^/]*|release)\.py$")
FUNC = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
BRANCH = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.With, ast.AsyncWith, ast.Assert, ast.IfExp,
          ast.match_case)
# The cuts Max's revised Decision C accepts after Wave 1A/1B measured zero-regression runtime Python dedup (~1-2%),
# keeping 0 circular imports, >=79% Bash hooks cut, >=65% test LOC cut, >=79% repo file cut and >=74% repo line cut.
TARGETS = {"repo.files": 79, "repo.lines": 74, "runtime.lines": 1, "runtime.cc": 1, "shell.lines": 79,
           "tests.lines": 65, "runtime.cyclic_modules": 100}


def git(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], input=data, capture_output=True, check=True).stdout


def baseline_tree(rev: str) -> dict[str, bytes]:
    """Every blob of `rev` by path, read through one `git cat-file --batch`."""
    paths = [p for p in git("ls-tree", "-r", "-z", "--name-only", rev).decode().split("\0") if p]
    out = git("cat-file", "--batch", data="".join(f"{rev}:{p}\n" for p in paths).encode())
    tree: dict[str, bytes] = {}
    pos = 0
    for path in paths:
        end = out.index(b"\n", pos)
        kind, size = out[pos:end].split()[1:3]
        body = out[end + 1:end + 1 + int(size)]
        pos = end + 2 + int(size)
        if kind == b"blob":  # a submodule entry is a commit and has no content here
            tree[path] = body
    return tree


def working_tree() -> dict[str, bytes]:
    tree: dict[str, bytes] = {}
    for p in git("ls-files", "-z").decode().split("\0"):
        f = ROOT / p
        if p and f.is_file() and not f.is_symlink():
            tree[p] = f.read_bytes()
    return tree


def scope(path: str) -> str | None:
    if path.startswith("tools/") and path.endswith(".py") or FLAT_DEV.match(path):
        return "dev"
    if path.endswith(".py") and path.startswith(("skills/", "src/superlite/", "hooks/")):
        return "runtime"
    if path.startswith("hooks/") and not path.endswith(".json") or path.endswith("/scripts/sl"):
        return "shell"
    if path.startswith("tests/"):
        return "tests"
    return None


def lines(body: bytes) -> int:
    """Text lines as `git grep -c ''` counts them: none for a binary file, a final unterminated line counts."""
    if b"\0" in body[:8000]:
        return 0
    return body.count(b"\n") + (not body.endswith(b"\n") and bool(body))


def unit_cc(unit: ast.AST) -> int:
    """McCabe number of one unit; a nested function belongs to its own unit and is not entered."""
    cc = 1
    stack = list(ast.iter_child_nodes(unit))
    while stack:
        node = stack.pop()
        if isinstance(node, FUNC):
            continue
        if isinstance(node, BRANCH):
            cc += 1
        elif isinstance(node, ast.BoolOp):
            cc += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            cc += 1 + len(node.ifs)
        stack.extend(ast.iter_child_nodes(node))
    return cc


def module_name(path: str) -> str:
    """The dotted name under its import root: superlite.core.state, pack.deep, or a flat script's stem."""
    parts = PurePosixPath(IMPORT_ROOT.sub("", path)).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" and len(parts) > 1 else parts)


def imports(tree: ast.AST, name: str, is_package: bool, known: set[str]) -> set[str]:
    """The measured modules `name` imports, at any nesting depth."""
    package = name if is_package else name.rpartition(".")[0]
    found: set[str] = set()

    def add(target: str) -> None:
        while target and target not in known:  # `import a.b.c` loads a.b.c; an unknown tail is an attribute
            target = target.rpartition(".")[0]
        if target and target != name:
            found.add(target)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parent = package.split(".")[:len(package.split(".")) - node.level + 1] if package else []
                base = ".".join([*parent, base] if base else parent)
            for alias in node.names:
                add(f"{base}.{alias.name}")  # falls back to `base` when the name is not a module
        elif (isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) == "import_module"
              and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
            add(node.args[0].value)
    return found


def cyclic(graph: dict[str, set[str]]) -> list[list[str]]:
    """Strongly connected components with more than one module (Tarjan, iterative)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    result: list[list[str]] = []
    for root in graph:
        if root in index:
            continue
        work = [(root, iter(sorted(graph[root])))]
        index[root] = low[root] = len(index)
        stack.append(root)
        on_stack.add(root)
        while work:
            node, edges = work[-1]
            for nxt in edges:
                if nxt not in index:
                    index[nxt] = low[nxt] = len(index)
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, iter(sorted(graph[nxt]))))
                    break
                if nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[node])
                if low[node] == index[node]:
                    comp: list[str] = []
                    while True:
                        top = stack.pop()
                        on_stack.discard(top)
                        comp.append(top)
                        if top == node:
                            break
                    if len(comp) > 1:
                        result.append(sorted(comp))
    return result


def python_metrics(files: dict[str, bytes], with_graph: bool) -> dict[str, int]:
    trees = {p: ast.parse(b, filename=p) for p, b in files.items()}
    units = [unit_cc(n) for t in trees.values() for n in ast.walk(t) if isinstance(n, (ast.Module, *FUNC))]
    functions = sum(isinstance(n, FUNC[:2]) for t in trees.values() for n in ast.walk(t))
    out = {"files": len(files), "lines": sum(map(lines, files.values())), "functions": functions, "cc": sum(units),
           "peak_cc": max(units, default=0)}
    if with_graph:
        names = {p: module_name(p) for p in trees}
        known = set(names.values())
        graph = {names[p]: imports(t, names[p], p.endswith("/__init__.py"), known) for p, t in trees.items()}
        out["cyclic_modules"] = sum(map(len, cyclic(graph)))
    return out


def measure(tree: dict[str, bytes]) -> dict[str, dict[str, int]]:
    by_scope: dict[str, dict[str, bytes]] = {"dev": {}, "runtime": {}, "shell": {}, "tests": {}}
    for path, body in tree.items():
        if (s := scope(path)) is not None:
            by_scope[s][path] = body
    runtime = python_metrics(by_scope["runtime"], with_graph=True)
    dev = python_metrics(by_scope["dev"], with_graph=False)
    combined = {k: (max if k == "peak_cc" else int.__add__)(runtime[k], dev[k]) for k in dev}
    plain = {s: {"files": len(by_scope[s]), "lines": sum(map(lines, by_scope[s].values()))} for s in ("shell", "tests")}
    repo = {"files": len(tree), "lines": sum(map(lines, tree.values()))}
    return {"repo": repo, "runtime": runtime, "dev": dev, "combined": combined, **plain}


LABELS = {"repo": "Repository (tracked)", "runtime": "Plugin runtime Python", "dev": "Dev tools Python",
          "combined": "Runtime + dev tools Python", "shell": "Bash hooks + sl", "tests": "Tests"}


def rows(before: dict[str, dict[str, int]], after: dict[str, dict[str, int]]) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for s, label in LABELS.items():
        for metric, a in after[s].items():
            b = before[s][metric]
            cut = round((b - a) / b * 100, 1) if b else 0.0
            target = TARGETS.get(f"{s}.{metric}")
            out.append({"scope": s, "label": label, "metric": metric, "before": b, "after": a, "cut_percent": cut,
                        "target_percent": target, "met": None if target is None else cut >= target})
    return out


def render(table: list[dict[str, object]], base: str) -> str:
    out = [f"| Scope | Metric | {base} | Now | Cut | Target |", "|---|---|---:|---:|---:|---|"]
    for r in table:
        target = "" if r["target_percent"] is None else f">= {r['target_percent']}% {'met' if r['met'] else 'not met'}"
        out.append(f"| {r['label']} | {r['metric']} | {r['before']:,} | {r['after']:,} | {r['cut_percent']}% | {target} |")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Size and complexity of the working tree against the baseline commit.")
    ap.add_argument("--base", default=BASE, help=f"baseline commit (default {BASE})")
    ap.add_argument("--json", action="store_true", help="one JSON document instead of the Markdown table")
    args = ap.parse_args(argv)
    try:
        before = measure(baseline_tree(args.base))
    except subprocess.CalledProcessError as e:
        print(f"measure_complexity: cannot read commit {args.base}: {e.stderr.decode().strip()}", file=sys.stderr)
        return 2
    table = rows(before, measure(working_tree()))
    print(json.dumps({"base": args.base, "rows": table}, indent=2) if args.json else render(table, args.base))
    return 0


if __name__ == "__main__":
    sys.exit(main())
