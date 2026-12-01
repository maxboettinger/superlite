# B405: commit_task's probe-files hint states its condition (#1323)

**Goal:** the `Tn: probe files committed: ...` line tells an agent to dismiss a generated probe test only when the failure was ruled no defect, and that a test for a fixed defect stays; it no longer reads as a verdict that the probe is a false positive.
**Architecture:** one string in `commit_task.main`'s per-task output loop (the `hint` built from the first generated test's stem) and the matching sentence of the module docstring; the pinned expectation in tests/scripts/test_commit_probe_files_417.py moves to the new text.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1323 ("Expected: the line states the condition, so an agent does not read it as a result. Suggested fix: print `only if ruled no defect: sl probe_run --dismiss <id> ...; a test for a fixed defect stays`, and update the docstring.")
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/commit_task.py, tests/scripts/test_commit_probe_files_417.py (its pinned line; no open batch lists it). Never edit any other file (docs/tools.md belongs to B403 and is a follow-up).
- Every code line in `skills/subagent-driven-development/scripts/*.py` carries the trailing `# O(...)` complexity comment the existing lines carry; stdlib only.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b405-probe-hint-wording/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today the hint is `; a false positive: sl probe_run --dismiss ID --plan P`, which four fixers in one run read as the result of the probe and dismissed a test that guarded a real, fixed crash.

Ruling: the hint becomes `; only if ruled no defect: sl probe_run --dismiss ID --plan P; a test for a fixed defect stays`, the issue's suggested text word for word (lead's ruling, because it states the condition first and the keep rule last, inside the existing parenthesis).
Ruling: the adapter-only line (no generated test, so no dismiss ID) keeps no hint, as today (lead's ruling, because there is nothing to dismiss).
Ruling: docs/tools.md's commit_task row carries the old wording too; B403 owns that file, so it is a Follow-up line, not an edit (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  A["commit_one: new checkpoint takes tests/regression/test_probe_*.py"] --> B["a.probe_files[tid]"]
  B --> C["main: hint from the first test stem"]
  C --> D["stdout: Tn: probe files committed: F ... (a background probe_run wrote them; only if ruled no defect: ...; a test for a fixed defect stays)"]
```

## File structure

- skills/subagent-driven-development/scripts/commit_task.py: the hint string in `main` and the docstring sentence (T1).
- tests/scripts/test_commit_probe_files_417.py: the pinned probe-files line (T1).

## Task graph

```mermaid
flowchart LR
  T1[probe hint states its condition]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 probe hint states its condition :t1, 0, 449s
```

critical path: T1 (7.5 min) · peak width 1 · predicted build 7.5 min · predicted total ≈ 22.0 min

## commit_task

**Probe entry:** `commit_task.py T1 --plan plan.md` in a repo whose working tree holds a new `tests/regression/test_probe_*.py`.

### T1 probe hint states its condition · Complexity 1 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/commit_task.py, tests/scripts/test_commit_probe_files_417.py
**Components:** 1
**LOC owned:** 8
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1 min (1 component, about 8 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** regression: the generated-test line ends `only if ruled no defect: sl probe_run --dismiss test_probe_deep_1 --plan plan.md; a test for a fixed defect stays)`; the adapter-only line is unchanged; no `false positive` text is left in commit_task.py
**Test code (tests):** tests/scripts/test_commit_probe_files_417.py
- `test_probe_files_line`: change its expected line to `f"T1: probe files committed: {ADAPTER} {DEEP} (a background probe_run wrote them; "` + `"only if ruled no defect: sl probe_run --dismiss test_probe_deep_1 --plan plan.md; a test for a fixed defect stays)"`; also `assert "false positive" not in r.stdout`.
- `test_no_false_positive_wording_left` (new): `src = (SCRIPTS / "commit_task.py").read_text(encoding="utf-8")`; `assert "a false positive: sl probe_run" not in src`; `assert "only if ruled no defect: sl probe_run --dismiss ID --plan P; a test for a fixed defect stays" in src` (the docstring).
- `test_adapter_only_line`, `test_no_line_without_probe_files`, `test_unchanged_recheckpoint_no_line`, `test_launch_passes_plan`: unchanged.
**Steps:** 1 edit the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_commit_probe_files_417.py --task T1`), 3 implement as Notes say, 4 run: PASS, then also `tests/scripts/test_docs_b95_tools.py tests/scripts/test_docs_b95_sdd.py --task T1`: PASS.
**Notes:**
- commit_task.py line 1316: the f-string `f"; a false positive: sl probe_run --dismiss {tests[0]} --plan {plan_arg}"` becomes `f"; only if ruled no defect: sl probe_run --dismiss {tests[0]} --plan {plan_arg}; a test for a fixed defect stays"`; keep `if tests else ""` and the line's `# O(1)` comment (append ` (#1323)` to it).
- commit_task.py line 11 (docstring): `(a background probe_run wrote them; a false positive: sl probe_run --dismiss ID --plan P)` becomes `(a background probe_run wrote them; only if ruled no defect: sl probe_run --dismiss ID --plan P; a test for a fixed defect stays)`; change nothing else in the docstring.

## Review Focus

- commit_task (CLI): categories regression. Cases: T1's Review Focus.

## Self-review

Coverage: #1323's "states the condition" and "a test for a fixed defect stays" are T1's hint string; "update the docstring" is T1's second note. No placeholders. No edges. Measurable fields set.
