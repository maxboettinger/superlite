# B362: the first run in a fresh mutation tree is priced as a cold build (#1205)

**Goal:** a package reviewer's first `run_tests` in a fresh `sl mutate` tree on a compiled stack gets a predicted length (and so a `--wait` length and timed-out text) that prices the cold build, and the reviewer recipe runs it in the background with its wait line.
**Architecture:** `predict.cold_factor(config, coef)` holds the prior and its overrides; run_tests' `start_background` asks `mutation_cold_factor(a)` (first run in the tree, isolated stack) and `write_run_meta` multiplies the predicted length by it; `sl mutate start`'s `run:` line, the package-reviewer rule and docs/tools.md name the background run and the cold build.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1205 (Expected: "either the first build in a mutation tree is close to a warm build, or predict prices the cold tree build so the reviewer's time budget holds"); measurement in Design below.
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: agents/package-reviewer.md, docs/tools.md, skills/subagent-driven-development/scripts/mutate.py, skills/subagent-driven-development/scripts/predict.py, skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_mutate_1178.py, tests/scripts/test_docs_reviewer_mutation_1097.py (no open batch lists it), new tests/scripts/test_run_tests_cold_1205.py and tests/scripts/test_docs_cold_1205.py. No other file.
- Default cold factor: 2.2 (from #1178: 700 to 770 s cold against about 340 s predicted).
- `predicted_from` text of a cold-priced run: `f"{source} x {cold:g}, first build in a fresh mutation tree"`.
- Stderr line of a cold-priced background start: `f"run_tests: first run in a fresh mutation tree builds from scratch: predicted {predicted:.0f} s ({source})"` where `source` is the cold `predicted_from` text.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b362-mutation-tree-cold-build/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Measured on this Mac (Swift 6.4.2, Xcode 27.2; a 40-file library with a test target and a 30-file git dependency): a fresh tree made like `sl mutate start` builds in 7.4 s (`swift build --build-tests`, 74 objects), warm 1.8 s. With the project's `.build` cloned in (`cp -c -R`, 0.5 s) it builds in 5.1 s and still recompiles all 74 objects and all 132 precompiled modules (184 `Stale file ... outside of the allowed root paths` warnings); `xcodebuild build-for-testing -derivedDataPath <tree>/.build/DerivedData` with a cloned DerivedData: 5.0 s against 7.2 s fresh, 73 objects and 132 modules rebuilt. No compiled output survives the path change; a clone only skips package resolution. So `mutate start` copies none, and the prediction prices the cold build (the issue's second branch).

The only prediction a reviewer sees is run_tests' `<summary>.meta` `predicted` (from `predict_live.project_tests`: `run_min` in test-cmd.json, else the median of the checkouts' ledgers, all warm-dominated), which sizes `--wait` and its timed-out text (`about N s left of a predicted M s run`). A run is cold when it is the first in a mutation tree: the tree's own ledger (`<tree>/.superlite/progress.md`) holds no `- tests` line yet. Only a compiled stack (`isolate` in the resolved test spec: swift, go, rust, csharp by default, test-cmd.json `isolate` wins) is priced cold.

Ruling: [scope] no build-output clone at `sl mutate start`: measured, a cloned SwiftPM `.build` or DerivedData rebuilds every object and precompiled module in the new path, saving only package resolution; predict prices the cold build instead (lead's ruling).
Ruling: cold pricing multiplies the warm prediction by `predict.cold_factor` (test-cmd.json `cold_factor` >= 1 wins, then predictor.json `tests.cold_factor`, else 2.2) for the first run in a mutation tree on an isolated stack; a stack with a shared build cache (Go) is overpriced, which only lengthens a wait's upper bound; such a project sets `"cold_factor": 1` (lead's ruling).
Ruling: [scope] the reviewer's mutation rule and `mutate start`'s `run:` line run `run_tests --fast PATHS --background` and its wait line: a foreground cold build (700 to 770 s) outlasts one harness call, and only a background run carries the prediction (lead's ruling).
Ruling: [scope] task and worker trees' first runs stay priced warm: the issue names mutation trees; a Follow-up names them (lead's ruling).
LAYERS: unit, headless, evals

## Main diagram

```mermaid
flowchart LR
  MS["sl mutate start: tree, run: line with --background"] --> RT["run_tests --fast PATHS --background in the tree"]
  RT --> MC["mutation_cold_factor(a): first run? isolated stack?"]
  MC --> CF["predict.cold_factor(config, coef)"]
  RT --> WM["write_run_meta(..., cold): predicted x cold"]
  WM --> META["summary .meta: predicted, predicted_from"]
  META --> WAIT["run_tests --wait: wait length, timed-out text"]
```

## File structure

- skills/subagent-driven-development/scripts/predict.py: `TEST_COST_DEFAULTS["cold_factor"]`, `cold_factor()` (T1).
- skills/subagent-driven-development/scripts/run_tests.py: `tree_has_run`, `mutation_cold_factor`, `write_run_meta(..., cold)`, the stderr line, a docstring sentence (T1).
- tests/scripts/test_run_tests_cold_1205.py: T1's tests.
- skills/subagent-driven-development/scripts/mutate.py, tests/scripts/test_mutate_1178.py: the `run:` line (T2).
- agents/package-reviewer.md, tests/scripts/test_docs_reviewer_mutation_1097.py: the mutation rule (T2).
- docs/tools.md, tests/scripts/test_docs_cold_1205.py: the mutate, run_tests mutation tree and predict rows (T2).

## Task graph

```mermaid
flowchart LR
  T1[cold pricing in predict and run_tests]
  T2[mutate run line, reviewer rule, docs]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 cold pricing in predict and run_tests :t1, 0, 349s
  section lane 2
  T2 mutate run line reviewer rule docs :t2, 0, 307s
```

critical path: T1 (5.8 min) · peak width 2 · predicted build 5.8 min · predicted total ≈ 16.3 min

## predict and run_tests

**Probe entry:** `sl run_tests --fast src/b.py --background` inside `<project>/.superlite/mutate/NAME` of a project whose test-cmd.json is `{"language": "swift", "isolate": true, "run_min": 5, ...}`.

### T1 cold pricing in predict and run_tests · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/predict.py, skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_cold_1205.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (2 components, about 170 LOC, fast tests)
**Consumes:** none
**Produces:** predict.cold_factor(config: dict | None = None, coef: dict | None = None) -> float · run_tests.tree_has_run(tree) -> bool · run_tests.mutation_cold_factor(a) -> float · run_tests.write_run_meta(mine, started: float, mode: str, limit: float, root, cold: float = 1.0) -> tuple
  e.g. predict.cold_factor({"cold_factor": 3}, {}) -> 3.0
  e.g. predict.cold_factor({}, {"tests": {"cold_factor": 1.5}}) -> 1.5
  e.g. predict.cold_factor({"cold_factor": 0.5}, {"tests": {"cold_factor": True}}) -> 2.2
**Review Focus:** `test_background_first_run_in_mutation_tree_is_priced_cold`: meta predicted 660, the stderr line; `test_second_run_in_mutation_tree_is_priced_warm`: a ledger `- tests` line in the tree keeps 300
**Test code (contracts):** tests/scripts/test_run_tests_cold_1205.py; import `repo`, `go`, `printing` from `test_run_tests_mutate_1178` (as that file imports its helpers). Helper `with_config(root, **extra)`: read `root/.superlite/test-cmd.json`, update it with `extra`, write it back. `bg(x, cwd, plan)`: `cp = go(x, cwd, plan, "--fast", "src/b.py", "--background")`, assert exit 0, summary = the path after `summary: ` in `cp.out`, then `go(x, cwd, plan, "--wait", str(summary))` exits 0; returns `(cp, json.loads(summary.with_suffix(".meta").read_text()))`.
- `test_cold_factor_precedence`: `predict.cold_factor({"cold_factor": 3}, {}) == 3.0`; `({}, {"tests": {"cold_factor": 1.5}}) == 1.5`; `({"cold_factor": 0.5}, {"tests": {"cold_factor": True}}) == 2.2`; `(None, {}) == 2.2`; `({"cold_factor": 1}, {"tests": {"cold_factor": 4}}) == 1.0`; `({"cold_factor": "3"}, {}) == 2.2`; `predict.cold_factor() == 2.2` (the shipped predictor.json has no `cold_factor`).
- `test_tree_has_run`: a tmp folder with no `.superlite` -> False; `.superlite/progress.md` holding `- start abc\n` -> False; holding `- tests fast passed=1 failed=0 skipped=0 seconds=3.2\n` -> True.
- `test_write_run_meta_prices_cold` (monkeypatch `run_tests.predicted_length` to return `(300.0, "median of 4 ledger runs")`): `write_run_meta(tmp/"s.json", 1.0, "fast", 3600.0, tmp, 2.2)` returns `(approx 660.0, "median of 4 ledger runs x 2.2, first build in a fresh mutation tree")` and `tmp/"s.meta"` holds those as `predicted` and `predicted_from` with `started` 1.0, `mode` "fast", `limit` 3600.0; with no `cold` argument it returns `(300.0, "median of 4 ledger runs")`; with `predicted_length` returning `(None, None)` and cold 2.2 it returns `(None, None)` and the meta holds `predicted` null.
- `test_background_first_run_in_mutation_tree_is_priced_cold`: `x, tree, plan = repo(tmp_path)`, `with_config(x, run_min=5)`, `bg(x, tree, plan)`: meta `predicted` approx 660, `predicted_from == "run_min in test-cmd.json x 2.2, first build in a fresh mutation tree"`, and `cp.err` holds `run_tests: first run in a fresh mutation tree builds from scratch: predicted 660 s (run_min in test-cmd.json x 2.2, first build in a fresh mutation tree)`.
- `test_second_run_in_mutation_tree_is_priced_warm`: as above, but first write `tree/.superlite/progress.md` holding `- tests fast passed=1 failed=0 skipped=0 seconds=3.2\n`: `predicted` approx 300, `predicted_from == "run_min in test-cmd.json"`, `"fresh mutation tree" not in cp.err`.
- `test_cold_factor_from_test_cmd_json`: `with_config(x, run_min=5, cold_factor=3)`: `predicted` approx 900, `predicted_from == "run_min in test-cmd.json x 3, first build in a fresh mutation tree"`.
- `test_non_isolated_stack_is_priced_warm`: `with_config(x, run_min=5, isolate=False)`: `predicted` approx 300, `"fresh mutation tree" not in cp.err`.
- `test_project_checkout_run_is_never_cold`: `with_config(x, run_min=5)`, `bg(x, x, plan)` (the project, no mutation tree): `predicted` approx 300, `"fresh mutation tree" not in cp.err`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_run_tests_cold_1205.py --task T1`), 3 implement as Notes say, 4 run: PASS, then `sl run_tests --fast tests/scripts/test_run_tests_mutate_1178.py tests/scripts/test_run_tests_wait_timeout_823.py tests/scripts/test_predict_suite_review_787.py --task T1`: PASS.
**Notes:**
- predict.py: `TEST_COST_DEFAULTS` gains `"cold_factor": 2.2`. `cold_factor(config=None, coef=None)`: a value counts when it is an int or float, not a bool, and >= 1. `config` (a test-cmd.json dict) key `cold_factor` wins; else `(coef or {}).get("tests", {}).get("cold_factor")`; `coef=None` reads the shipped `CONFIG_DIR / "predictor.json"` through `_load_json`, and any failure there counts as `{}`; else `float(TEST_COST_DEFAULTS["cold_factor"])`. Docstring: the factor on a warm run's predicted length for the first run in a fresh mutation tree on a compiled stack (#1205): no compiled output survives a copy into a new path, so that run builds from scratch.
- run_tests.py `tree_has_run(tree)`: True when `Path(tree) / ".superlite" / "progress.md"` is a file and one of its lines matches `finish.TESTS` (import finish lazily if run_tests does not import it yet); unreadable: False.
- `mutation_cold_factor(a)`: 1.0 unless `getattr(a, "mutate", None)`; then 1.0 when `tree_has_run(a.mutate[1])`; else resolve the spec the way `link_mutation_modules` does (`testcmd.resolve(".", ())`) and return 1.0 when it is None, `spec["python"]` or not `spec.get("isolate")`; else `config, _src, _ = testcmd.config_source(Path("."))` and `return predict.cold_factor(config if isinstance(config, dict) else None)` (import predict inside the function). Any exception: 1.0.
- `write_run_meta(mine, started, mode, limit, root, cold=1.0)`: after `predicted_length`, when `predicted is not None and cold > 1`: `predicted, source = predicted * cold, f"{source} x {cold:g}, first build in a fresh mutation tree"`; write the same four-key-plus-started JSON as today; return `(predicted, source)`.
- `start_background`: `cold = mutation_cold_factor(a)` before the meta write; pass it; when `cold > 1` and the returned predicted is not None print the Global constraints stderr line (before `summary:`; stdout lines stay as they are, the wait line last).
- Module docstring: after the mutation tree sentence (line 28, ending `... uses nor writes a suite stamp.`) add: `A --background run there that is the tree's first (no - tests line in the tree's ledger) on a compiled stack (isolate) prices the cold build: its predicted length times predict.cold_factor (test-cmd.json cold_factor wins, default 2.2), named in predicted_from and one stderr line (#1205).`

## mutate, reviewer rule, docs

**Probe entry:** none (text and one printed line; T2's tests pin them).

### T2 mutate run line, reviewer rule, docs · Complexity 1 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/mutate.py, tests/scripts/test_mutate_1178.py, agents/package-reviewer.md, tests/scripts/test_docs_reviewer_mutation_1097.py, docs/tools.md, tests/scripts/test_docs_cold_1205.py
**Kind:** mechanical
**Components:** 2
**LOC owned:** 60
**Tests:** fast
**Model:** haiku
**Est. time:** 2 min (2 components, about 60 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** `test_reviewer_rule_runs_the_mutation_check_in_the_background`: the agent rule holds the new sentence once
**Test code (verbatim):**
```python
"""#1205: the mutation tree's first run builds from scratch; sl mutate, the reviewer rule and docs/tools.md say so."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
REVIEWER = (ROOT / "agents" / "package-reviewer.md").read_text(encoding="utf-8")
MUTATE = (ROOT / "skills" / "subagent-driven-development" / "scripts" / "mutate.py").read_text(encoding="utf-8")


def row(prefix):
    (line,) = [ln for ln in TOOLS if ln.startswith(prefix)]
    return line


def test_reviewer_rule_runs_the_mutation_check_in_the_background():
    assert REVIEWER.count("`cd` into it and run `<abs sl> run_tests --fast PATHS --background`, then its `wait:` line in the foreground, to see the failure") == 1
    assert REVIEWER.count("The tree's first run builds from scratch (no build output survives a copy into a new path), so on a compiled stack it takes about twice a warm run; its wait is priced for that.") == 1


def test_mutate_prints_a_background_run_line():
    assert 'run_tests --fast PATHS --background")' in MUTATE
    assert "It copies no build output" in MUTATE


def test_tools_rows_name_the_cold_build():
    assert "`run:` (`run_tests --fast PATHS --background` in the tree)" in row("| `mutate` (#1178) |")
    assert "It copies no build output: a cloned SwiftPM `.build` or DerivedData rebuilds everything in the new path (measured, #1205)" in row("| `mutate` (#1178) |")
    rt = row("| `run_tests` mutation tree (#1178) |")
    assert "prices its wait for the cold build (#1205)" in rt
    assert "`run_tests: first run in a fresh mutation tree builds from scratch: predicted N s (<source>)`" in rt
    assert rt.endswith(" |")
    assert "`cold_factor(config, coef)` (#1205)" in row("| `predict` |")
```
**Steps:** 1 write tests/scripts/test_docs_cold_1205.py as above, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_docs_cold_1205.py --task T2`), 3 make the edits in Notes with exact-match edits, 4 run: PASS, then `sl run_tests --fast tests/scripts/test_docs_cold_1205.py tests/scripts/test_mutate_1178.py tests/scripts/test_docs_reviewer_mutation_1097.py tests/scripts/test_docs_mutate_1178.py tests/scripts/test_docs_tools_1106.py --task T2`: PASS.
**Notes:**
- mutate.py `_run_start`: the `run:` print becomes `print(f"run: cd {shlex.quote(str(tree))} && {shlex.quote(str(sl))} run_tests --fast PATHS --background")`. Module docstring: after the sentence ending `and the project's\n\`.superlite/test-cmd.json\`.` add the sentence `It copies no build output: a cloned .build or DerivedData rebuilds everything in a new path (#1205), so the tree's first run builds from scratch and run_tests prices its wait for that.` (wrap lines at about 120 characters like the rest).
- tests/scripts/test_mutate_1178.py line 90: `ln.endswith(" run_tests --fast PATHS")` becomes `ln.endswith(" run_tests --fast PATHS --background")`.
- agents/package-reviewer.md and the `MUTATION` constant in tests/scripts/test_docs_reviewer_mutation_1097.py, the same replacement in both: old `Break the code there, \`cd\` into it and run \`<abs sl> run_tests --fast PATHS\` to see the failure: run_tests runs in that tree itself and makes no worker tree.` new `Break the code there, \`cd\` into it and run \`<abs sl> run_tests --fast PATHS --background\`, then its \`wait:\` line in the foreground, to see the failure: run_tests runs in that tree itself and makes no worker tree. The tree's first run builds from scratch (no build output survives a copy into a new path), so on a compiled stack it takes about twice a warm run; its wait is priced for that.`
- docs/tools.md `| \`mutate\` (#1178) |` row: replace `and prints \`tree:\`, \`run:\` and \`end:\` lines; a tree of the same NAME is replaced.` with `and prints \`tree:\`, \`run:\` (\`run_tests --fast PATHS --background\` in the tree) and \`end:\` lines; a tree of the same NAME is replaced. It copies no build output: a cloned SwiftPM \`.build\` or DerivedData rebuilds everything in the new path (measured, #1205), so the tree's first run builds from scratch.`
- docs/tools.md `| \`run_tests\` mutation tree (#1178) |` row: replace its ending `and stamps nothing. |` with `and stamps nothing. A \`--background\` run that is the tree's first (no \`- tests\` line in the tree's ledger yet) on a compiled stack (test-cmd.json \`isolate\`) prices its wait for the cold build (#1205): the predicted length times \`predict.cold_factor\` (test-cmd.json \`cold_factor\`, a number of at least 1, wins; else \`tests.cold_factor\` in predictor.json; else 2.2, from #1178's 700 to 770 s against about 340 s), \`predicted_from\` ending \`x F, first build in a fresh mutation tree\`, and one stderr line \`run_tests: first run in a fresh mutation tree builds from scratch: predicted N s (<source>)\`. |`
- docs/tools.md `| \`predict\` |` row: replace its ending `while \`est_time_min\` and cost stay (#1121) |` with `while \`est_time_min\` and cost stay (#1121); \`cold_factor(config, coef)\` (#1205) is the factor run_tests puts on the predicted length of the first run in a fresh mutation tree on a compiled stack: test-cmd.json \`cold_factor\` (a number of at least 1) wins, else \`tests.cold_factor\` in predictor.json, else 2.2 |`

## Review Focus

- run_tests (CLI) and predict: categories regression, error-path. Cases: T1's Review Focus; a bad `cold_factor` (bool, string, below 1) falls back; a forecast failure never blocks a background start (meta write stays inside its `try`).
- Docs and agent text: T2's tests pin each sentence once; existing pins (test_docs_mutate_1178, test_docs_tools_1106, test_fixer_foreground_b26) stay green.

## Self-review

Coverage: the issue's second branch (predict prices the cold tree build) is T1; the first branch is ruled out by the measurement in Design; the reviewer's budget (wait line) is T1 plus T2's recipe. No placeholders. Two tasks, disjoint Owns, no edges (T2's text names T1's behaviour; its tests read only text). Measurable fields set.
