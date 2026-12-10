#!/usr/bin/env python3
"""Python import roots of a project beyond the repository root and `src/`.

Library: import_roots(root, plan=None) -> sorted repository-relative POSIX directories.
Order: `.superlite/test-cmd.json` key "pythonpath" (a list of strings) wins; else derived from the plan's
`**Produces:**` dotted names (`a.b.c(`): D is a root for `a.b.c` when D/a/b.py or D/a/b/__init__.py exists
(two parts: D/a.py or D/a/__init__.py). The root itself and `src/` are never returned; a directory
holding `__init__.py` is a package, never a root, and nothing is searched below it or below a found root. Stdlib only.
"""
from __future__ import annotations
from collections.abc import Container, Iterable
import ast
import configparser
import json
import os
import re
import sys
from pathlib import Path, PurePosixPath

CONFIG = ".superlite/test-cmd.json"
SKIP = {"node_modules", "__pycache__", "site-packages", ".superlite", "venv", "env", "dist", "build", "target", "Pods"}
MAX_DEPTH = 8
PRODUCES = re.compile(r"^\*\*Produces:\*\*\s*`?([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+)\s*\(", re.M)


def configured(root: str | Path) -> list[str] | None:  # list or None
    try:
        data = json.loads((Path(root) / CONFIG).read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None
    key = data.get("pythonpath") if isinstance(data, dict) else None
    if isinstance(key, list) and all(isinstance(k, str) for k in key):
        names: list[str] = key
        return names
    return None


def produced_names(root: str | Path, plan: str | Path | None) -> list[str]:  # list of dotted names
    if not plan:
        return []
    p = Path(plan)
    p = p if p.is_absolute() else Path(root) / p
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return sorted(set(PRODUCES.findall(text)))


def candidates(name: str) -> list[str]:  # relative file/dir stems whose existence makes a dir a root
    parts = name.split(".")
    out: list[str] = []
    for n in range(len(parts) - 1, 0, -1):  # longest module first
        stem = "/".join(parts[:n])
        out += [stem + ".py", stem + "/__init__.py"]
    return out


def derive(root: str | Path, names: list[str]) -> set[str]:  # set of relative dirs
    root = Path(root)
    found = set()
    cands = [c for n in names for c in candidates(n)]
    for dirpath, dirs, _ in os.walk(root):
        rel = Path(dirpath).relative_to(root)
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SKIP and len(rel.parts) < MAX_DEPTH]
        if rel.parts in ((), ("src",)):
            continue
        if (Path(dirpath) / "__init__.py").is_file():  # a package is never a root, nor holds one
            dirs[:] = []
            continue
        if any((Path(dirpath) / c).is_file() for c in cands):
            found.add(rel.as_posix())
            dirs[:] = []
    return found


def import_roots(root: str | Path, plan: str | Path | None = None) -> list[str]:  # sorted, deduped, repository-relative POSIX
    key = configured(root)
    if key is not None:
        return sorted(set(key))
    names = produced_names(root, plan)
    return sorted(derive(root, names)) if names else []


def advice(root: str | Path, dirs: Iterable[str]) -> str:  # the config change that makes dirs importable
    names = sorted(set(dirs))
    if configured(root) is not None:
        return "add " + ", ".join(json.dumps(n) for n in names) + ' to "pythonpath" in ' + CONFIG
    return 'add "pythonpath": ' + json.dumps(names) + " to " + CONFIG


def _holds(d: str | Path, name: str) -> bool:  # does directory d offer the module `name`
    d = Path(d)
    if (d / (name + ".py")).is_file() or (d / name / "__init__.py").is_file():
        return True
    try:
        return any(e.name.endswith(".py") and e.is_file() for e in os.scandir(d / name))
    except OSError:
        return False


def _resolves(d: str | Path, name: str) -> bool:  # a file or folder `name` in d: a namespace package resolves
    return (Path(d) / (name + ".py")).is_file() or (Path(d) / name).is_dir()


def hint(root: str | Path, name: str, roots: Iterable[str], near: str, walk: bool = True) -> str | None:  # directory that would make `name` importable, or None
    root = Path(root)
    skip = {".", "src", *roots}
    if any(_resolves(root / r, name) for r in ("", "src", *roots)):
        return None
    for anc in _ancestors(near):
        if anc not in skip and _holds(root / anc, name):
            return anc
    if not walk:
        return None
    best = None
    for dirpath, dirs, _ in os.walk(root):
        rel = Path(dirpath).relative_to(root)
        dirs[:] = [x for x in dirs if not x.startswith(".") and x not in SKIP and len(rel.parts) < MAX_DEPTH]
        posix = rel.as_posix()
        if posix in skip or not _holds(dirpath, name):
            continue
        key = (len(rel.parts), posix)
        best = key if best is None or key < best else best
    return best[1] if best else None


def _ancestors(near: str) -> list[str]:  # folders of a path, nearest first, never "."
    p = PurePosixPath(near).parent
    return [a.as_posix() for a in [p, *p.parents] if a.as_posix() != "."]


def _top_names(path: str | Path) -> list[str] | None:  # level-0 imported top names, or None when unreadable
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return None
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out.update(a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            out.add(n.module.split(".")[0])
    return sorted(out - set(sys.stdlib_module_names))


def config_roots(root: str | Path, rel: str) -> list[str]:  # import roots of a file from the nearest conftest.py folders and pytest.ini folder below the repo root, nearest first
    root = Path(root)
    out: list[str] = []

    def add(d: str) -> None:
        if d and d != "." and d != ".." and not d.startswith("../") and not d.startswith("/") and d not in out:  # inside the repo, never the root itself, no duplicates
            out.append(d)

    def add_folder(d: str) -> None:  # a package folder is never a root: its first non-package ancestor is, as pytest inserts it
        p = PurePosixPath(d)
        while p.parts and (root / p / "__init__.py").is_file():
            p = p.parent
        add(p.as_posix())
    for anc in _ancestors(rel):
        if (root / anc / "conftest.py").is_file():
            add_folder(anc)
        ini = root / anc / "pytest.ini"
        if ini.is_file():  # the first pytest.ini ends the walk
            cp = configparser.ConfigParser(interpolation=None)
            try:
                cp.read_string(ini.read_text(encoding="utf-8", errors="replace"))
                entries = cp.get("pytest", "pythonpath", fallback="").split()
            except (OSError, configparser.Error):
                entries = []
            for e in entries:
                add(os.path.normpath((PurePosixPath(anc) / e).as_posix()).replace(os.sep, "/"))
            add_folder(anc)
            break
    return out


def owned_hint(root: str | Path, rel: str, roots: Iterable[str], packages: Container[str] = frozenset()) -> str | None:  # directory a task's own python file needs on the path
    root = Path(root)
    roots = [*roots, *config_roots(root, rel)]  # a nested pytest.ini or conftest.py folder is a root of its own files (#1387)
    if not rel.endswith(".py") or any(rel == r or rel.startswith(r.rstrip("/") + "/") for r in roots):
        return None
    if (root / rel).is_file():
        names = _top_names(root / rel)
        if names is not None:
            return next((h for h in (hint(root, n, roots, rel, walk=False) for n in names) if h), None)
    base = "src" if rel.startswith("src/") and (root / "src").is_dir() else "."
    pure = PurePosixPath(rel)
    below = pure.parts if base == "." else pure.parts[1:]
    if not all(p.isidentifier() for p in below[:-1]) or not below[-1][:-3].isidentifier():
        return None

    def is_pkg(d: str) -> bool:
        return (root / d / "__init__.py").exists() or (d + "/__init__.py") in packages

    folder = pure.parent
    b = folder
    while b.as_posix() != base and is_pkg(b.as_posix()):
        b = b.parent
    if b != folder:
        return None if b.as_posix() == base else b.as_posix()
    if folder.as_posix() == base or folder.parent.as_posix() == base:
        return None
    return folder.parent.as_posix()
