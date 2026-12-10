# B8: pt_review.parse_sig cuts a Produces note the way plan_tools.parse_signature does (#1781)

**Goal:** the contract check reads a Produces item's return type without its `(Tn)` ref or trailing note, so `-> int (cached)` and `-> None (T1)` give no false return mismatch, `-> str (lower case)` is checked, and a backticked name with the return type outside (`` `f(x)` -> `int` ``) is checked at all (#1781).
**Architecture:** plan_tools.parse_signature is already the one reader that cuts a note (B504, PR #1705); pt_review.parse_sig calls it for name, arguments and return type and keeps only its own Python checks (return type parses with ast, `...` arguments, def-form or dotted-bases arguments).
**Tech stack:** Python 3.10+ standard library; pytest through `sl run_tests`.
**Spec:** issue #1781; the Design section of this file.
**Detail:** tests
**Wave0:** none
**Coverage:** off (bounded one-function fix; the Design section rules each choice)

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_pt_review.py, this plan file. Never edit plan_tools.py or any other file.
- Keep the trailing `# O(...)` comment on every new or edited code line of pt_review.py. `uv run ruff check` and `uv run ty check` stay clean for the touched files.
- Standing note from main (follow it): Run the unit layer through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`, once per batch. While editing, run only the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. Other projects' test runs share this machine. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a full run whose tree a green test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /home/max/github/superlite/.claude/worktrees/superlite-b8-signature-note-parsing/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

### 1 parse_sig reads through parse_signature

Today parse_sig (pt_review.py:334) strips the item's two end backticks, finds the argument list's closing parenthesis itself and takes everything after `->` as the return type. Measured on the `_dotted_check` fixture (`boom(n: int) -> None`): `-> None (raises)` and `-> None (T1)` report `returns None, planned None(...)`; `-> str (lower case)` fails ast, becomes None and reports nothing; `` `boom(n: int)` -> `None` `` returns None, so 0 items are checked.

New parse_sig:
1. `sig = plan_tools.parse_signature(item)` (lazy import, as `Task.produces` and `parse_plan` already do); None gives None.
2. `ret = sig["ret"]`; when it is not None and `ast.parse(ret, mode="eval")` raises SyntaxError, ret becomes None (a non-Python return type stays unchecked, as today).
3. `args = sig["args"]`; `...` or `…` returns `(sig["name"], None, ret)`.
4. The def-form check and the `_bases_only` fallback stay as they are; the result is `(sig["name"], args, ret)`.
5. The old close-parenthesis scan and `->` reader go: parse_signature does both.

Ruling: parse_sig reads every item parse_signature reads, so text after a backticked signature or after an argument list without `->` is a note too (because plan lint already reads Produces items that way, and one reader keeps lint and the contract check in step).
Ruling: no docs change (because task-template.md's `Consumes`/`Produces` row already names the accepted note forms; the contract check now follows it).
Ruling: the return tuple keeps its shape `(name, args | None, ret | None)` (because `planned_items` is its only caller).

## Main diagram

```mermaid
flowchart LR
  I["Produces item"] --> PS["plan_tools.parse_signature: span, REF tail, return note cut"]
  PS --> PR["pt_review.parse_sig: ast checks on ret and args"]
  PR --> PI["planned_items"]
  PI --> CI["check_interfaces: compare with the real code"]
```

## File structure

- skills/subagent-driven-development/scripts/pt_review.py: parse_sig reads through parse_signature (T1).
- tests/scripts/test_pt_review.py: T1's tests.

## Task graph

```mermaid
flowchart LR
  T1[parse_sig cuts Produces notes]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 parse_sig cuts Produces notes :t1, 0, 97s
```

critical path: T1 (1.6 min) · peak width 1 · predicted build 1.6 min · predicted total ≈ 8.2 min

## Section: pt_review contract check

App type: library / parser. Categories: deep (nested brackets in return types), encoding (backtick spans), state (a note never changes name or args).
**Probe entry:** none (pt_review is a CLI over plan files; the named tests are the cases)

### T1 parse_sig cuts Produces notes · Complexity 3 · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_pt_review.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 1 parse_sig reads through parse_signature
**Consumes:** plan_tools.parse_signature(item: str) -> dict[str, Any] | None (existing)
**Produces:** pt_review.parse_sig(item: str) -> tuple[str, str | None, str | None] | None
**Review Focus:** `test_parse_sig_cuts_produces_note_1781`; `test_contract_reads_return_without_note_1781`
**Test code (verbatim):** append to tests/scripts/test_pt_review.py, after `test_dotted_base_on_a_function_is_a_mismatch`:
```python
@pytest.mark.parametrize("item, want", [
    ("pkg.mod.f(a: int) -> int (cached)", ("pkg.mod.f", "a: int", "int")),
    ("pkg.mod.f(a: int) -> str (lower case)", ("pkg.mod.f", "a: int", "str")),
    ("pkg.mod.f(a: int) -> int (T3)", ("pkg.mod.f", "a: int", "int")),
    ("pkg.mod.f(a: int) -> int (T3, T4)", ("pkg.mod.f", "a: int", "int")),
    ("pkg.mod.f(a: int) -> int: the count", ("pkg.mod.f", "a: int", "int")),
    ("`pkg.mod.f(a: int) -> int`: the count", ("pkg.mod.f", "a: int", "int")),
    ("`pkg.mod.f(a: int)` -> `int`", ("pkg.mod.f", "a: int", "int")),
    ("`pkg.mod.f(a: int)` (T2, helper)", ("pkg.mod.f", "a: int", None)),
    ("pkg.mod.f(...) -> int (cached)", ("pkg.mod.f", None, "int")),
    ("pkg.errors.ParseError(errors.Base) (T1)", ("pkg.errors.ParseError", "errors.Base", None)),
    ("pkg.mod.f(a) -> Callable[[int], str] | None", ("pkg.mod.f", "a", "Callable[[int], str] | None")),
    ("pkg.mod.f(a) -> some Shape", ("pkg.mod.f", "a", None)),
    ("Foo.bar(_:) -> Baz", None),
])
def test_parse_sig_cuts_produces_note_1781(item, want):
    assert pt_review.parse_sig(item) == want


@pytest.mark.parametrize("produces, want", [
    ("pkg.errors.boom(n: int) -> None (raises ParseError)", ([], 1)),
    ("pkg.errors.boom(n: int) -> None (T1)", ([], 1)),
    ("`pkg.errors.boom(n: int)` -> `None`", ([], 1)),
    ("pkg.errors.boom(n: int) -> str (lower case)",
     (["T1 Produces: pkg.errors.boom: returns None, planned str"], 1)),
])
def test_contract_reads_return_without_note_1781(tmp_path, produces, want):
    assert _dotted_check(tmp_path, produces) == want
```
**Steps:** 1 append the tests, 2 run `sl run_tests --fast tests/scripts/test_pt_review.py`: FAIL (keep the red summary line), 3 rewrite parse_sig as Design 1 steps 1-5 says, 4 run: PASS, with every existing test_pt_review.py case green unchanged.
**Notes:** pt_review imports plan_tools lazily (plan_tools imports pt_review); copy the `sys.path` guard `Task.produces` uses before the import, since a test loads pt_review through `spec_from_file_location`. parse_signature returns `args` as the text between the parentheses, stripped, so `...` compares as before.

## Review Focus

Package pt_review contract check, app type library / parser: categories deep, encoding, state. Specific risks: a real return type cut as a note (`Callable[[int], str] | None`, tuples); an item parse_sig returned None for before that now becomes a checked Planned (a backticked name with a note); dotted bases and `...` arguments read as before.

## Self-review

- Coverage: Design 1 to T1.
- No placeholders; one task, no edges; parse_sig's return shape is unchanged for its one caller, planned_items.
