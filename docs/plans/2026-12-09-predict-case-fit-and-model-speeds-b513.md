# B513: predict fits a per-run overhead to the fast-run ledgers, and models.json gets measured speeds and the Fable 5.2 price (#1561, #1600)

**Goal:** (1) the forecast's suite term stops charging a compiled project's build and launch time once per test case (#1561); (2) `config/models.json` holds the measured 2026-12-08 output speeds, names that date, and prices Fable at 8 and 40 USD per million tokens (#1600).
**Architecture:** T1 changes `predict.py` (the ledger fit, `_read_live`, `suite_info`) and the predict row of `docs/tools.md`; T2 changes only `config/models.json` and the tests that pin its prices. The tasks share no file and no code path.
**Tech stack:** Python 3.10+ standard library; pytest through `sl run_tests`.
**Spec:** issues #1561 and #1600; the Design section of this file.
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/predict.py, skills/subagent-driven-development/config/models.json, docs/tools.md, tests/scripts/test_predict_suite_review_787.py, tests/scripts/test_metrics_fable.py, the new test files the tasks name, and docs/plans/2026-12-09-predict-case-fit-and-model-speeds-b513.*. Never edit run_tests.py, testcmd.py, plan_tools.py, budget.py or any other file (other batches hold some of them).
- Every new or edited code line in predict.py keeps the trailing `# O(...)` complexity comment the file's lines carry. `uv run ruff check` and `uv run ty check` stay clean for the touched files.
- Verify with `sl run_tests --fast <your test files> --task Tn --background`, then its `wait:` line in the foreground. Never run the whole pytest suite on this Mac. No version edits.
- Standing note from main (binding): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b513-predict-and-models/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.
- docs/tools.md is also edited by other open runs (lint OVERLAP); change only the predict row's suite-term text, so line merges stay clean.

Ruling: [scope] #1561: the case count stays as it is (the owned test files' cases, or the cmd= test files'); it already equals what the fast run selects for Swift, since `testcmd.xcode_only_testing` turns each owned test file into `-only-testing:<Target>/<Suite>` for the suites that file declares. The overcount was `case_s`: the median of a whole fast run's seconds divided by its cases, which on a compiled stack holds the build and launch time. On the field plan (a 20-task plan of a SwiftPM app tested through `maxapp test`) that gave 3.3 s a case at the time and 4.8 s today, while that project's fast runs of 500 or more cases take a median 227 s and runs of 1-5 cases 113 s. budget.py stays unchanged: it takes predict's minutes unless a history band replaces them (lead's ruling).
Ruling: the fit is Theil-Sen (the median of the pairwise slopes; overhead = the median of seconds - slope x cases), not least squares: on the field project's newest 50 fast lines least squares gives a negative slope (-0.067 s a case), Theil-Sen 0.14 s with 202 s overhead; on superlite's own lines it gives 0.09 s a case and 0.2 s overhead, close to today's 0.094 s, so Python projects keep their forecast (lead's ruling).
Ruling: `case_min_cases` (20) leaves TEST_COST_DEFAULTS: the fit needs the small runs to see the overhead, and no other code reads the key (grep over skills, hooks, agents, commands, docs, tests and .pi) (lead's ruling).
Ruling: #1600: `mythos` keeps Fable's prices and speed (its entry was a copy of Fable's and tests/scripts/test_metrics_fable.py `test_mythos_same_prices` pins that); Fable's cache prices follow the file's multipliers (10 and 16) and its cache read is 0.20, as published with the 8 and 40 (lead's ruling).
Ruling: the measurement date goes in a top-level `"output_tps_measured": "2026-12-08"` key, which no reader of models.json looks at (load_models, metrics.load_prices and bench load_speeds read only `models`, `per_tokens` and `cache_write_multipliers`) (lead's ruling).
LAYERS: unit

```mermaid
flowchart LR
  L["ledgers: - tests fast lines"] --> F["ledger_case_fit: overhead_s, case_s"]
  F --> R["_read_live: tests.run_overhead_s, tests.case_s"]
  R --> S["suite_info: run_min = (overhead_s + cases x case_s) / 60"]
  S --> X["test_extra_min: max(fast_min, run_min) x runs x contention"]
  M["models.json: output_tps, prices"] --> P["speed_scale, cost_from, metrics.load_prices"]
```

## Design

### 1. #1561: what overcounts
`test_extra_min` charges each test run `max(fast_min, suite_min)` minutes. `suite_min` is `cases x case_s / 60`, and `case_s` is `ledger_case_seconds`: the median of `seconds / (passed + failed)` over the newest fast lines with at least 20 cases. For pytest that ratio is near the marginal cost of a case. For `maxapp test` or `swift test` a fast run's seconds are mostly build and launch: on the field project the ratio is 3.3 to 4.8 s, the marginal cost of a case is about 0.05 to 0.14 s. T8 of the field plan owns 16 test files with 271 cases, so each run was charged 21.7 min against a measured fast-run median of 2.6 min; with contention x5 and 3 runs that is 286 extra minutes on one task.

### 2. The fix
A fast run takes `overhead_s + cases x case_s` seconds. `ledger_case_fit` fits both over the newest `history_keep` (50) fast lines with at least one case and seconds above 0, by Theil-Sen. `_read_live` stores them as `tests.run_overhead_s` and `tests.case_s` with `case_source: "history"`; without a fit (fewer than `history_min_runs` lines, or fewer than 2 distinct case counts) `case_s` is the 0.2 s prior, `run_overhead_s` 0.0 and `case_source` `"prior"`. `suite_info` computes `run_min = (overhead_s + cases x case_s) / 60`; the `suite` dict gains `overhead_s` only when it is above 0, so a forecast without history keeps its shape. On the field plan T8's run figure drops from 21.7 to about 4.0 min.

### 3. #1600
Speeds measured 2026-12-08 (medians, output tokens per second): haiku 194, sonnet 148, opus 117, fable 117. `speed_scale` divides the reference model's speed (sonnet) by the task model's, so opus tasks now scale by 148/117 = 1.26 instead of 80/45 = 1.78, and haiku by 0.76 instead of 0.53. Fable 5.2 costs 8 input, 40 output, 10 and 16 cache write, 0.20 cache read.

## Task graph

```mermaid
flowchart LR
  T1["predict case fit"]
  T2["models.json speeds and price"]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 suite term fits a per-run overhead to :t1, 0, 856s
  section lane 2
  T2 models.json measured speeds and Fable :t2, 0, 834s
```

critical path: T1 (14.3 min) · peak width 2 · predicted build 14.3 min · predicted total ≈ 40.8 min

## Package: forecast

### T1 suite term fits a per-run overhead to the fast-run ledgers · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/predict.py, tests/scripts/test_predict_case_fit_1561.py, tests/scripts/test_predict_suite_review_787.py, docs/tools.md
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Covers:** 1, 2
**Consumes:** predict_live.ledger_paths(root, files) (existing) · finish.TESTS (existing)
**Produces:** predict.ledger_case_fit(paths: Iterable[str | Path], keep: int = 50) -> tuple[float, float, int] | None
  e.g. ledger_case_fit([led]) for fast lines (1 case, 200.1 s), (10, 201.0), (100, 210.0), (500, 250.0) -> (200.0, 0.1, 4)
  e.g. ledger_case_fit([led]) for three fast lines of 100 cases each -> None (one distinct case count)
**Review Focus:** `test_fit_separates_overhead`; `test_fit_needs_two_case_counts`; `test_field_shape_drops_overhead_per_case`; `test_suite_term_adds_overhead`
**Test code:** new file tests/scripts/test_predict_case_fit_1561.py; import the helpers `live_coef`, `predict_one`, `shipped` and `predict` from test_predict_suite_review_787 (as other test files import from sibling tests). Write ledger lines as `- tests fast passed=N failed=0 skipped=0 seconds=S` into `tmp_path/.superlite/progress.md`.
- `test_fit_separates_overhead`: the four lines of the first e.g. -> `predict.ledger_case_fit([led]) == (200.0, 0.1, 4)`; a `- tests full` line and a `seconds=0.0` line in the same file change nothing.
- `test_fit_needs_two_case_counts`: three lines of 100 cases -> `None`; an empty file -> `None`.
- `test_read_live_history_and_prior`: with the four lines, `predict._read_live(tmp_path, shipped())["tests"]` has `case_s == 0.1`, `run_overhead_s == 200.0`, `case_source == "history"`; with an empty ledger `(0.2, 0.0, "prior")`.
- `test_field_shape_drops_overhead_per_case`: fast lines (1, 110.0), (5, 180.0), (20, 170.0), (60, 160.0), (150, 240.0), (600, 230.0): the fit's `case_s < 0.5` and `overhead_s > 100`; a task owning `Tests/AppTests/BigTests.swift` holding 271 lines `@Test func c<i>() {}` gets a `suite.run_min < 4.0` with the fitted live inputs (today's ratio, median 2.13 s a case, gives 9.636).
- `test_suite_term_adds_overhead`: `live_coef(tmp_path, case_s=0.1)` with `live["tests"]["run_overhead_s"] = 200.0` and the 271-case Swift file owned -> `suite == {"files": ["Tests/AppTests/BigTests.swift"], "cases": 271, "case_s": 0.1, "overhead_s": 200.0, "run_min": 3.785, "extra_min": 8.355}`.
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement, 4 run: PASS (also tests/scripts/test_predict_suite_review_787.py, test_docs_b268_tools.py, test_docs_tools_1106.py, test_predict_live_605.py, test_size_slow_band_1121.py)
**Notes:**
- `ledger_case_fit` reads each path newest line first like today's `ledger_case_seconds`, keeps fast lines with `passed + failed >= 1` and `seconds > 0` until it holds `keep`, then fits with the unrounded slope: slope = median of `(s_j - s_i) / (n_j - n_i)` over pairs with `n_i != n_j`, clamped at 0; overhead = median of `s - slope x n`, clamped at 0. It returns `(round(overhead, 1), round(slope, 4), lines)`, or None with fewer than 2 distinct case counts. It replaces `ledger_case_seconds`; move the old `test_ledger_case_seconds` (test_predict_suite_review_787.py:101-112) into the new file's tests above and delete it there.
- `_read_live` uses the fit when `lines >= max(history_min_runs, 1)`; `run_overhead_s` is always in `tests`. Drop `case_min_cases` from TEST_COST_DEFAULTS. Keep the literal `"case_s": 0.2` in TEST_COST_DEFAULTS (test_docs_b268_tools pins it).
- `suite_info` reads `run_overhead_s` from `live.tests` (a number, else 0) and returns it as `overhead_s` only when above 0; `run_min = round((overhead_s + cases * case_s) / 60.0, 3)`.
- Update predict.py's module docstring paragraph "Suite and review terms (#787)" and docs/tools.md's predict row: replace "times the seconds per case (median of the newest `- tests fast` ledger lines with at least 20 cases, from 3 runs, else the 0.2 s `case_s` prior)" with a per-run overhead plus the cases times the seconds per case, both fitted by Theil-Sen to the newest 50 `- tests fast` ledger lines (from 3 runs with 2 distinct case counts, else no overhead and the 0.2 s `case_s` prior) (#1561); name `overhead_s` (only above 0) in the row's `suite` key list. Keep the phrase "0.2 s `case_s` prior".

### T2 models.json measured speeds and Fable 5.2 price · Complexity 1 (O-1) · Est. context 22k
**Owns:** skills/subagent-driven-development/config/models.json, tests/scripts/test_metrics_fable.py, tests/scripts/test_models_json_1600.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Covers:** 3
**Consumes:** predict.load_models(path) (existing) · metrics.load_prices() (existing)
**Produces:** none (data only)
**Review Focus:** `test_output_tps_measured`; `test_fable_family_and_price`
**Test code:** new file tests/scripts/test_models_json_1600.py, reading the file through `predict.load_models()` (import as test_metrics_fable.py imports metrics):
- `test_output_tps_measured`: `{k: m["output_tps"] for k, m in models["models"].items()} == {"opus": 117, "sonnet": 148, "fable": 117, "mythos": 117, "haiku": 194}` and `models["output_tps_measured"] == "2026-12-08"`.
- `test_fable_prices_5_2`: fable `input == 8.0`, `output == 40.0`, `cache_write_5m == 10.0`, `cache_write_1h == 16.0`, `cache_read == 0.2`; mythos equals fable on those five keys.
In tests/scripts/test_metrics_fable.py: `test_fable_family_and_price` expects 8.0, 40.0 and 0.20; both unknown-model tests expect `(100 * 8.0 + 200 * 40.0 + 500 * 10.0 + 1000 * 0.20) / PER_M` and the comment says "fable, 8 USD per M input".
**Steps:** 1 write the tests, 2 run: FAIL, 3 edit models.json, 4 run: PASS (also tests/scripts/test_plan_tools.py)
**Notes:** in models.json set fable and mythos to input 8.00, output 40.00, cache_write_5m 10.00, cache_write_1h 16.00, cache_read 0.20, output_tps 117; opus output_tps 117; sonnet output_tps 148; haiku output_tps 194; leave every other price as it is. Add `"output_tps_measured": "2026-12-08"` after `"per_tokens"`. `_comment` becomes: "Claude 5.5 and Fable 5.2 prices in USD per million tokens, plus output speed: output_tps is the median output tokens per second, measured on the date in output_tps_measured. Edit this file when prices or speeds change. cache_write_5m and cache_write_1h default to input x cache_write_multipliers when omitted."

## Review Focus

Package forecast (Python library, no runnable entry). Categories: numeric (the fit, rounding, the clamps), compatibility (a forecast without ledger history keeps its numbers and its `suite` keys; Python projects' `case_s` stays near today's).
- T1: `test_fit_separates_overhead`, `test_fit_needs_two_case_counts`, `test_field_shape_drops_overhead_per_case`, `test_suite_term_adds_overhead`.
- T2: `test_output_tps_measured`, `test_fable_family_and_price`.

## Self-review

Both issues map to a task; no placeholders; T1's Produces has two examples; no edges, the tasks share no file; every task has the four measurable fields.
