"""#1436: pt_review contract reads a decorated function's file and line through __wrapped__, never from the wrapper's module."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent.parent / "skills" / "subagent-driven-development" / "scripts" / "pt_review.py"
_spec = importlib.util.spec_from_file_location("pt_review_1436", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")
pt_review = importlib.util.module_from_spec(_spec)
sys.modules["pt_review_1436"] = pt_review
_spec.loader.exec_module(pt_review)

DECO = '''import functools


def traced(fn):
    @functools.wraps(fn)
    def inner(*a, **kw):
        return fn(*a, **kw)
    return inner
'''

CODE = '''from __future__ import annotations

import contextlib

from pkg.deco import traced

Key = str


@contextlib.contextmanager
def seam_lock(path: Key, timeout: float = 1.0):
    yield path


@traced
def run(a: int) -> int:
    return a


def plain(a: int) -> int:
    return a


class Box:
    @contextlib.contextmanager
    def held(self, n: int):
        yield n
'''

SERVER = '''from http.server import BaseHTTPRequestHandler, HTTPServer

from deco1436 import traced


@traced
def make(store=None, port=0):
    return HTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
'''


def line_of(text: str, src: str) -> int:
    return src.splitlines().index(text) + 1


def project(root: Path) -> Path:
    pkg = root / "src" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "deco.py").write_text(DECO, encoding="utf-8")
    (pkg / "codec.py").write_text(CODE, encoding="utf-8")
    return pkg / "codec.py"


def real(root: Path, *chain: str) -> dict:
    return pt_review.read_real(root, [("pkg.codec", list(chain))])[0]


def check(root: Path, produces: str) -> list:
    project(root)
    (root / "plan.md").write_text(
        "# p\n\n```mermaid\nflowchart LR\n%% taskgraph\nT1\n```\n\n"
        f"### T1 codec · Complexity 3\n**Owns:** src/pkg/codec.py\n**Produces:** {produces}\n\n"
        "## Review Focus\n- codec: state\n", encoding="utf-8")
    out, _ = pt_review.check_interfaces(pt_review.parse_plan(root / "plan.md"), root, None)
    return out


def test_contextmanager_function_located_in_its_own_file(tmp_path):
    codec = project(tmp_path)
    r = real(tmp_path, "seam_lock")
    assert r["ok"], r
    assert Path(r["file"]).resolve() == codec.resolve()
    assert r["line"] == line_of("@contextlib.contextmanager", CODE)


def test_project_decorator_located_at_the_decorated_function(tmp_path):
    codec = project(tmp_path)
    r = real(tmp_path, "run")
    assert r["ok"], r
    assert Path(r["file"]).resolve() == codec.resolve()
    assert r["line"] == line_of("@traced", CODE)


def test_contextmanager_method_located_in_its_own_file(tmp_path):
    codec = project(tmp_path)
    r = real(tmp_path, "Box", "held")
    assert r["ok"], r
    assert Path(r["file"]).resolve() == codec.resolve()
    assert r["line"] == line_of("    @contextlib.contextmanager", CODE)


def test_undecorated_function_unchanged(tmp_path):
    codec = project(tmp_path)
    r = real(tmp_path, "plain")
    assert r["ok"], r
    assert Path(r["file"]).resolve() == codec.resolve()
    assert r["line"] == line_of("def plain(a: int) -> int:", CODE)


def test_mismatch_names_the_project_file_not_contextlib(tmp_path):
    out = check(tmp_path, "pkg.codec.seam_lock(path: str, timeout: int = 1)")
    assert out, "expected a mismatch"
    assert {(m.file, m.line) for m in out} == {("src/pkg/codec.py", line_of("@contextlib.contextmanager", CODE))}
    assert not any("contextlib" in str(m) for m in out)


def test_alias_resolved_from_the_decorated_functions_module(tmp_path):
    assert [m.msg for m in check(tmp_path, "pkg.codec.seam_lock(path: str, timeout: float = 1.0)")] == []


def test_server_location_is_the_decorated_factory(tmp_path):
    (tmp_path / "deco1436.py").write_text(DECO, encoding="utf-8")
    (tmp_path / "srv1436.py").write_text(SERVER, encoding="utf-8")
    handle = pt_review.ServerHandle(tmp_path, "srv1436.make", None, timeout=20)
    try:
        assert handle.error is None and handle.info, handle.error
        assert Path(handle.info["file"]).resolve() == (tmp_path / "srv1436.py").resolve()
        assert handle.info["line"] == line_of("@traced", SERVER)
    finally:
        handle.close()
