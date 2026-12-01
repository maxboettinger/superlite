# B402: pt_review contract reads no produced name from a keyword-only span (#1319)

**Goal:** (#1319) in `pt_review contract` part 1 (non-Python Produces), a backticked or unquoted span made only of declaration keywords and modifiers (`async let`, `static func`, `class func`, `case let`, `export default`) declares no name, so a seam check never reports `` `let` not declared ``; a keyword used as a name with something after it (`func open()`, `var type: String`, `case open, closed`) still declares it.
**Architecture:** one guard at the top of `pt_review._span_names`: when the stripped span plus one space is a full match of `DECL_PREFIX_RE`, return `[]`. Callers (`symbol_names`, `planned_items`, `check_declarations`) are unchanged.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1319 (Expected: "a language keyword is never treated as a produced name"; "The same applies to other spans made only of keywords, such as `static func`").
**Detail:** tests
**Wave0:** none

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/pt_review.py and the new tests/scripts/test_pt_review_keyword_spans_1319.py. Never edit docs/tools.md, plan_tools.py, fleet*.py, findings.py, build_prime.py, SKILL.md or any other file; other batches own them.
- Every existing tests/scripts/test_pt_review*.py case stays green unchanged.
- Every new code line carries the file's `# O(...)` complexity comment, like its neighbours.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b402-seam-contract-keywords/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: only a span made wholly of `DECL_PREFIX_RE` words declares nothing; a keyword-named symbol with a tail (`func open()`, `var type: String`, `case open, closed`, `async let x = f()`) keeps its name, so the fix is narrower than the issue's suggested "any keyword name gives no names", which would also drop `func open()` and `var type: String`; a lone `case open` or `var type` becomes prose (unchecked, never a false mismatch) (lead's ruling).
Ruling: `removes_entries` (the `Removes:` reader, which also strips `DECL_PREFIX_RE`) is left as is: a keyword-only Removes entry can only skip a Produces name that no longer exists after this fix (lead's ruling).
LAYERS: unit

## Coverage

| Category | State | Basis |
|---|---|---|
| Scope and success criteria | settled | #1319 Expected; `async let` and `static func` named |
| Domain and data model | n/a | no data change |
| Persistence and migration | n/a | nothing stored |
| Interfaces and contracts | ruled | `_span_names` signature unchanged; only keyword-only spans change output |
| UI states | n/a | CLI |
| Concurrency and state ownership | n/a | pure function |
| Error handling and recovery | n/a | no new failure path |
| Security and privacy | n/a | reads plan text only |
| Performance and limits | ruled | one extra regex fullmatch per span, O(m) |
| Observability | n/a | fewer false mismatch lines, no new output |
| Testing strategy | ruled | unit cases on `symbol_names`; end-to-end `check_interfaces` on a tmp Swift plan |
| Compatibility | ruled | existing pt_review tests unchanged |
| Rollout | n/a | next patch version |
| Research unknowns | settled | reproduced: `async let`->let, `static func`->func, `class func`, `case let`, `export default` |

## Main diagram

```mermaid
flowchart LR
  PR["Produces item"] --> SN["symbol_names"]
  SN --> SP["_span_names: keyword-only span gives []"]
  SP --> PI["planned_items"]
  PI --> CD["check_declarations: not declared mismatch"]
```

## File structure

- skills/subagent-driven-development/scripts/pt_review.py: the keyword-only guard in `_span_names` and one docstring sentence in `symbol_names` (T1).
- tests/scripts/test_pt_review_keyword_spans_1319.py: T1 cases (new).

## Task graph

```mermaid
flowchart LR
  T1[keyword-only spans give no names]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 keyword-only spans give no names :t1, 0, 552s
```

critical path: T1 (9.2 min) · peak width 1 · predicted build 9.2 min · predicted total ≈ 25.7 min

## pt_review contract part 1

**Probe entry:** none (CLI check over a plan and a tree; covered by named tests)

### T1 keyword-only spans give no names · Complexity 2 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_pt_review_keyword_spans_1319.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Produces:** pt_review.symbol_names(item: str, exts: tuple[str, ...] = ()) -> list[str]
  e.g. symbol_names("`async let`", (".swift",)) -> []
  e.g. symbol_names("`func open()`", (".swift",)) -> ["open"]
**Review Focus:** protocol
**Test code (verbatim):**
```python
"""pt_review contract part 1: a span made only of keywords declares no name (#1319)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "skills" / "subagent-driven-development" / "scripts" / "pt_review.py"

_spec = importlib.util.spec_from_file_location("pt_review", SCRIPT)
pt_review = importlib.util.module_from_spec(_spec)
sys.modules["pt_review"] = pt_review
_spec.loader.exec_module(pt_review)


@pytest.mark.parametrize("exts", [(".swift",), (".ts",), (".kt",)])
@pytest.mark.parametrize("span", [
    "async let", "static func", "class func", "case let", "export default",
    "public static func", "static let", "final class", "export const", "async  let",
])
def test_keyword_only_spans_declare_nothing(span, exts):
    assert pt_review.symbol_names(f"`{span}`", exts) == []
    assert pt_review.symbol_names(f"runs both fetches with `{span}`", exts) == []
    assert pt_review.symbol_names(span, exts) == []


@pytest.mark.parametrize("item, want", [
    ("`func open()`", ["open"]),
    ("`var type: String`", ["type"]),
    ("`case open, closed`", ["open", "closed"]),
    ("`async let x = f()`", ["x"]),
    ("`public static func make() -> Foo`", ["make"]),
    ("`static let shared = Store()`", ["shared"]),
    ("`case let`, `struct Loader`", ["Loader"]),
])
def test_keyword_names_with_a_tail_still_declare(item, want):
    assert pt_review.symbol_names(item, (".swift",)) == want


def test_async_let_prose_gives_no_mismatch(tmp_path):
    (tmp_path / "Loader.swift").write_text(
        "struct Loader {\n    func load() async {\n        async let a = fetch()\n        _ = await a\n    }\n}\n",
        encoding="utf-8")
    (tmp_path / "plan.md").write_text(
        "# p\n\n### T1 loader · Complexity 2\n**Owns:** Loader.swift\n"
        "**Produces:** `Loader.load()` runs both fetches with `async let` · `static func` helpers stay private\n\n"
        "## Review Focus\n- loader: state\n", encoding="utf-8")
    plan = pt_review.parse_plan(tmp_path / "plan.md")
    assert [m.msg for m in pt_review.check_interfaces(plan, tmp_path, None)[0]] == []
```
**Steps:** 1 write the test file, 2 run it: FAIL (`['let']`, `['func']` and a `` `let` not declared `` mismatch), 3 implement, 4 run it and every tests/scripts/test_pt_review*.py: PASS
**Notes:** In `_span_names`, right after `s = s.strip()`: `if DECL_PREFIX_RE.fullmatch(s + " "): return []` with the comment `# a span made only of modifiers and declaration keywords (`async let`, `static func`) declares nothing (#1319) | O(m)`. Add one sentence to the `symbol_names` docstring: "A span made only of keywords (`async let`, `static func`) declares nothing (#1319)." Touch nothing else.

## Review Focus

Package type: CLI (pt_review contract). Category: protocol (span forms). Specific risks: a keyword-named symbol with a signature or value (`func open()`, `var type: String`, `case open, closed`) losing its name; a multi-space keyword span (`async  let`) slipping past the guard.

## Self-review

#1319 Expected: `async let` and `static func` give no name (T1 guard, tests 1 and 3); other keyword-only spans (`class func`, `case let`, `export default`) too (test 1). Docs: the docs/tools.md pt_review row belongs to B403 (append-only), so naming the rule there is a follow-up.
