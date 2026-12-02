# B449: contract location of a decorated function comes from its own file (#1436)

**Goal:** `pt_review contract` and the probe server runner read a decorated function's file and line from the function `inspect.unwrap` reaches (through `__wrapped__`), never from a `functools.wraps` wrapper such as contextlib.py's, so incidents and the review packet name the project file.
**Architecture:** pt_review.py only: inside the `_INTROSPECT` snippet one helper `where(obj) -> (file, line)` used by both location reads (the no-signature class path and the signature path); `_SERVER_RUNNER` unwraps `fn` the same way before reading its file and line. `read_real`'s `module_aliases(Path(r["file"]))` then reads the decorated function's own module without a change.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1436.md (issue #1436).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/pt_review.py and tests/scripts/test_pt_review_unwrap_1436.py. Never edit any other file.
- Mismatch texts, the `read_real` result keys (`ok`, `params`, `returns`, `bases`, `file`, `line`, `aliases`, `error`) and the `@@READY@@` keys (`host`, `port`, `file`, `line`) are unchanged; only the values of `file` and `line` change for a wrapped object.
- Every new module-level line keeps the file's `# O(...)` comment style; lines inside the `r'''...'''` snippet strings carry none, as today.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b449-contract-unwrap-location/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Cause: `inspect.getsourcefile(obj)` does not follow `__wrapped__` and returns the wrapper's module (contextlib.py for `@contextmanager`), while `inspect.getsourcelines(obj)` does unwrap and returns the project line, so the reported location mixes two files.

New in `_INTROSPECT`, next to `default_srcs`:

```python
def where(obj):
    try:
        src = inspect.unwrap(obj)
    except ValueError:
        src = obj
    try:
        return inspect.getsourcefile(src), inspect.getsourcelines(src)[1]
    except (TypeError, OSError):
        return None, 0
```

Both `r["file"] = ...; r["line"] = ...` blocks become `r["file"], r["line"] = where(obj)`. In `_SERVER_RUNNER`, `f, line = ...` reads from `inspect.unwrap(fn)` (ValueError: `fn` itself) with the same `(None, 0)` fallback.

Ruling: an unwrapped object without readable source (a wrapped builtin) reports `file None, line 0`, the existing no-source result, instead of the wrapper's file; the mismatch then falls back to `locate`'s file as today (lead's ruling).
Ruling: adjacent fix: the probe server runner's serve-factory location gets the same unwrap (spec 2), since a `functools.wraps` factory names the decorator's module today; same file, no new decision (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  P["Produces item"] --> L["locate(root, plan, p)"]
  L --> R["read_real: _INTROSPECT subprocess"]
  R --> W["where(obj): unwrap, then file and line"]
  W --> A["module_aliases(file)"]
  W --> M["Mismatch(file, line)"]
  S["ServerHandle: _SERVER_RUNNER"] --> U["unwrap(fn): file and line"]
  U --> Q["probe mismatch location"]
```

## File structure

- skills/subagent-driven-development/scripts/pt_review.py: `where` in `_INTROSPECT`, both location reads, the unwrap in `_SERVER_RUNNER` (T1).
- tests/scripts/test_pt_review_unwrap_1436.py: the tests below (T1).

## Task graph

```mermaid
flowchart LR
  T1[decorated function location]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 decorated function location :t1, 0, 486s
```

critical path: T1 (8.1 min) · peak width 1 · predicted build 8.1 min · predicted total ≈ 22.6 min

## Contract

### T1 decorated function location · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_pt_review_unwrap_1436.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 120 LOC, fast tests)
**Covers:** 1, 2
**Consumes:** pt_review.read_real(root: Path, located: list[tuple[str, list[str]]]) -> list[dict] (existing) · pt_review.check_interfaces(plan, root, task_ids) (existing) · pt_review.ServerHandle(root: Path, target: str, args: str | None, timeout: float = 20.0) (existing)
**Produces:** none (the location fix lives inside the `_INTROSPECT` and `_SERVER_RUNNER` snippet strings; no new module-level name)
**Review Focus:** `test_contextmanager_function_located_in_its_own_file`; `test_mismatch_names_the_project_file_not_contextlib` (file `src/pkg/codec.py`, decorator line); `test_alias_resolved_from_the_decorated_functions_module`; `test_server_location_is_the_decorated_factory`.
**Test code (verbatim):**
```python
"""#1436: pt_review contract reads a decorated function's file and line through __wrapped__, never from the wrapper's module."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent.parent / "skills" / "subagent-driven-development" / "scripts" / "pt_review.py"
_spec = importlib.util.spec_from_file_location("pt_review_1436", SCRIPT)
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
```
**Steps:** 1 write the test file, 2 run: FAIL (every test but `test_undecorated_function_unchanged`), 3 add `where` to `_INTROSPECT` and use it in both location reads, unwrap `fn` in `_SERVER_RUNNER`, 4 run: PASS, also tests/scripts/test_pt_review.py, test_pt_review_serve_args_838.py, test_pt_review_self_param_1370.py, test_pt_review_constant_default_402.py and test_pt_review_alias_statement_594.py.
**Notes:** `inspect.getsourcelines` already unwraps, so the line values do not change; only the file does. A decorated function's line is its first decorator's line (`co_firstlineno`). Keep `default_srcs` as is (it already unwraps).

## Review Focus

Package pt_review contract (library, file): app type library; categories file (source location of a wrapped object). Risks: an `__wrapped__` cycle raising out of the snippet (ValueError must fall back to the object itself), a wrapped builtin without source, the class path without a signature, aliases read from the wrong module.
**Probe entry:** none (the introspection runs in a subprocess over a project tree on disk; the cases are named tests in T1)

## Self-review

Coverage: spec 1 and 2 both in T1. No placeholders. One task, no edges. Measurable fields filled.
