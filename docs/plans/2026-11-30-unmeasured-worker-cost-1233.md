# B372: report --batches, the experiment comparison and golden leave unmeasured worker cost out of totals (#1233)

**Goal:** a batch row whose workers are unmeasured reads `workers unmeasured` in `sl report --batches`, and its worker cost stays out of every total and mean (report totals and `lead_share`, the experiment comparison's cost per batch, golden's `total_usd`); the totals line names `N unmeasured` as the scoreboard header does.
**Architecture:** the unmeasured test moves out of `scoreboard.metrics` into one helper `scoreboard.workers_unmeasured(row)`; scoreboard, report.py and golden.py (plus golden_case's baseline) call it.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1233 (Expected: "such a row reads `workers unmeasured` and its worker cost stays out of totals and means. The totals line names `N unmeasured`, as the scoreboard header does." Fix: "move scoreboard's unmeasured test into one shared helper and use it in report.py and golden.py, with a test per reader on an unmeasured row.")
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/metrics.md, skills/subagent-driven-development/scripts/golden.py, skills/subagent-driven-development/scripts/golden_case.py, skills/subagent-driven-development/scripts/report.py, skills/subagent-driven-development/scripts/scoreboard.py, tests/scripts/test_experiment_report_682.py, tests/scripts/test_golden.py, tests/scripts/test_report_batches_680.py, tests/scripts/test_scoreboard_unmeasured_1216.py. No other file (release.py imports scoreboard but belongs to open batch B371: never edit it).
- Unmeasured rule, unchanged from #1216: `workers_total.unmeasured > 0`, or `workers_total.n > 0` and `workers_total.cost_usd` 0 or missing. A row without `workers_total`, or with `n` 0 or missing, is measured.
- scoreboard.py keeps stdlib-only top-level imports, so report.py imports it at the top and golden.py and golden_case.py import it without a cycle.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b372-unmeasured-worker-cost-in-reports/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Readers today (from #1233): `report.batches_json` sums `workers_total.cost_usd` into `workers_usd` and `lead_share`; `report.batches_text` prints `workers $X` per row; `report._row_cost` feeds the experiment comparison's per-batch cost; `golden.score` adds it to `total_usd`; `golden_case._baseline` adds it to the case baseline's `total_usd` (nothing reads that field yet).

Ruling: the helper is `scoreboard.workers_unmeasured(row: dict) -> bool` in scoreboard.py, not batch_cost.py: scoreboard already holds the rule and is in this batch's files; its top-level imports are stdlib only, so report.py and golden.py import it without a cycle (lead's ruling).
Ruling: `lead_share` is computed over measured rows only (their lead cost against their worker cost); `lead_usd` still sums every row, as scoreboard keeps lead metrics for an unmeasured row (lead's ruling).
Ruling: an unmeasured row keeps its per-role breakdown after `workers unmeasured` (`workers unmeasured (implementer 3 $0.40)`): the roles and counts are still facts; only the total is not (lead's ruling).
Ruling: `batches_json`'s total always carries `unmeasured` (0 when none), so the JSON shape is stable; the text names `, N unmeasured` after the workers total only when N > 0, so older output is unchanged (lead's ruling).
Ruling: the experiment comparison keeps an unmeasured row in `n`, wall time and quality, and leaves it out of the cost mean, the cost bootstrap and the token mean (tokens are worker cost too); arm stats gain `n_cost`; an arm with no measured row has `cost_usd` None and prints `cost n/a` (lead's ruling).
Ruling: [scope] adjacent fix: `golden_case._baseline` gives an unmeasured batch row `total_usd` None, the same reader bug in a file of this batch (lead's ruling).
Ruling: golden's printed result line moves into `golden.result_line(x)` so the `total unmeasured` text has a unit test (lead's ruling).
LAYERS: unit, headless

## Main diagram

```mermaid
flowchart LR
  ROW["batch-costs.jsonl batch row"] --> WU["scoreboard.workers_unmeasured(row)"]
  WU --> SM["scoreboard.metrics: total_usd None"]
  WU --> RJ["report.batches_json: workers_usd, lead_share, unmeasured"]
  WU --> RT["report.batches_text: workers unmeasured, N unmeasured"]
  WU --> RC["report._row_cost: None -> arm cost mean, n_cost"]
  WU --> GS["golden.score: total_usd None"]
  GS --> GL["golden.result_line: total unmeasured"]
  WU --> GB["golden_case._baseline: total_usd None"]
```

## File structure

- skills/subagent-driven-development/scripts/scoreboard.py: `workers_unmeasured(row)`; `metrics` calls it (T1).
- skills/subagent-driven-development/scripts/report.py: batches totals and text, experiment cost per batch (T1).
- tests/scripts/test_scoreboard_unmeasured_1216.py, tests/scripts/test_report_batches_680.py, tests/scripts/test_experiment_report_682.py: T1's tests.
- skills/subagent-driven-development/scripts/golden.py: `score` total, `result_line` (T2).
- skills/subagent-driven-development/scripts/golden_case.py: `_baseline` total (T2).
- skills/subagent-driven-development/metrics.md: one doc line (T2).
- tests/scripts/test_golden.py: T2's tests.

## Task graph

```mermaid
flowchart LR
  T1[shared helper and report readers]
  T2[golden readers and metrics doc]
  %% taskgraph
  T1 --> T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 shared helper and report readers :t1, 0, 876s
  T2 golden readers and metrics doc :t2, 876, 861s
```

critical path: T1 → T2 (28.9 min) · peak width 1 · predicted build 28.9 min · predicted total ≈ 51.4 min

## scoreboard and report

**Probe entry:** `python3 skills/subagent-driven-development/scripts/report.py --batches` over a `.superlite/batch-costs.jsonl` holding one measured and one unmeasured shipped row.

### T1 shared helper and report readers · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/scoreboard.py, skills/subagent-driven-development/scripts/report.py, tests/scripts/test_scoreboard_unmeasured_1216.py, tests/scripts/test_report_batches_680.py, tests/scripts/test_experiment_report_682.py
**Components:** 2
**LOC owned:** 130
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (2 components, about 130 LOC, fast tests)
**Consumes:** none
**Produces:** scoreboard.workers_unmeasured(row: dict) -> bool
  e.g. scoreboard.workers_unmeasured({"workers_total": {"n": 3, "cost_usd": 1.0, "unmeasured": 1}}) -> True
  e.g. scoreboard.workers_unmeasured({"workers_total": {"n": 2}}) -> True
  e.g. scoreboard.workers_unmeasured({"workers_total": {"n": 2, "cost_usd": 1.0, "unmeasured": 0}}) -> False
  e.g. scoreboard.workers_unmeasured({"lead": {"cost_usd": 1.0}}) -> False
**Review Focus:** `test_batches_unmeasured_row_out_of_totals`: an unmeasured row adds nothing to `workers_usd` and is left out of `lead_share`; `test_experiment_unmeasured_row_out_of_cost_mean`: the arm mean is over measured rows only; a legacy row (`n` > 0, cost 0 or missing) counts as unmeasured in every reader; a bare row (no `workers_total`) stays measured
**Test code (contracts):** in the named test files, with each file's existing helpers (`row`, `exp`, `arm_rows`, `TOK`, `SHIPPED`, `MAIN`, `PARKED`).
- test_scoreboard_unmeasured_1216.py `test_workers_unmeasured_examples`: the four Produces examples, plus `{"workers_total": {"n": 0, "cost_usd": 0.0}}` -> False, `{"workers_total": {"n": 2, "cost_usd": 0.0}}` -> True, `{"workers_total": "x"}` -> False. The existing `sb.metrics` tests stay green unchanged.
- test_report_batches_680.py: `UM = {"row": "batch", "batch": "B2", "end": "shipped", "lead": {"cost_usd": 2.0, "turns": 10, "wall_s": 600.0, "blocked_wait_s": 0.0}, "workers": {"implementer": {"n": 3, "cost_usd": 0.4, "unmeasured": 1}}, "workers_total": {"n": 3, "cost_usd": 0.4, "unmeasured": 1}, "grade": {"points": 0, "letter": "A"}}`.
  - `test_batches_unmeasured_row_out_of_totals`: `report.batches_json(ROWS + [UM])["total"] == {"batches": 2, "lead_usd": 5.0, "workers_usd": 1.0, "lead_share": 0.75, "main_usd": 0.5, "rounds": 1, "unmeasured": 1}`.
  - `test_batches_text_unmeasured_row`: lines of `report.batches_text(ROWS + [UM])`: line 2 == `"B2 shipped grade A (0) | lead $2.00 10 turns, wall 10.0 min, waits 0.0 min | workers unmeasured (implementer 3 $0.40)"`; line 3 == `"total: 2 batches, lead $5.00 (75% of lead + workers), workers $1.00, 1 unmeasured; main $0.50 over 1 rounds"`.
  - `test_batches_legacy_zero_cost_row_unmeasured`: a shipped row B3 with `"lead": {"cost_usd": 1.0}, "workers_total": {"n": 4, "cost_usd": 0.0}` alone: total `workers_usd` 0.0, `lead_share` 0.0, `unmeasured` 1; its line holds `| workers unmeasured` and not `workers $0.00`.
  - Existing `test_latest_row_per_batch`: its expected total gains `"unmeasured": 0`; `test_text_exact` and `test_missing_fields_print_zero` stay byte-identical.
- test_experiment_report_682.py:
  - `test_experiment_unmeasured_row_out_of_cost_mean`: `a = row("B1", "default", 4.0)`, `b = row("B2", "default", 10.0, workers_total={"n": 3, "cost_usd": 5.0, "unmeasured": 1, "tokens": dict(TOK)})`; `rep = report.experiment_report([a, b], exp(min_per_arm=1))`; arm default: `n == 2`, `n_cost == 1`, `cost_usd == 4.0`, `tokens["cache_read"] == 200`; `report.experiment_text(rep)` holds `"default: 2 batches, $4.00 per batch (1 unmeasured), 10.0 min"`.
  - `test_experiment_all_unmeasured_arm_has_no_cost_data`: default = `arm_rows("default", DEFAULT)`; cheap = `arm_rows("cheap", CHEAP)` each with `workers_total` set to `{"n": 2, "cost_usd": 0.0}`; `rep = report.experiment_report(default + cheap, exp())`: `rep["arms"]["cheap"]["cost_usd"] is None`, `n_cost == 0`, `rep["diffs"]["cheap"]["cost_usd"] is None`, verdict == `"no winner: cheap or default has no cost data"`; text holds `"cheap: 6 batches, cost n/a (6 unmeasured), "`.
  - Existing tests stay green unchanged (`test_missing_fields_rows`: a bare row is measured, cost mean 2.0).
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_scoreboard_unmeasured_1216.py tests/scripts/test_report_batches_680.py tests/scripts/test_experiment_report_682.py --task T1`), 3 implement as Notes say, 4 run: PASS, then also `tests/scripts/test_scoreboard.py tests/scripts/test_experiment.py tests/scripts/test_experiment_arms_682.py tests/scripts/test_experiment_e2e_682.py --task T1`: PASS.
**Notes:**
- scoreboard.py: `workers_unmeasured(row)` with a one-line docstring naming #1216 and #1233; a non-dict `workers_total` reads as `{}`; `metrics` replaces its inline test with the helper (behaviour unchanged).
- report.py: `import scoreboard` with the other top-level sibling imports. `batches_json`: `lead_usd` sums every latest row as today; `workers_usd` sums `workers_total.cost_usd` of measured rows only; `lead_share = round(lead_m / (lead_m + wk), 4)` where `lead_m` sums lead cost of measured rows (0.0 when the sum is 0); total adds `"unmeasured": <count of unmeasured latest rows>` as the last key. `batches_text`: the row's workers part is `workers unmeasured` for an unmeasured row, else `workers $X.XX` as today, the role breakdown after it unchanged; the total line becomes `... workers $X.XX` + `, N unmeasured` (only when N > 0) + `; main ...`.
- report.py experiment: `_row_cost(r) -> float | None` returns None for an unmeasured row; `_arm_stats`: `costs` = the non-None `_row_cost` values, `"cost_usd": _mean(costs) if costs else None`, new `"n_cost": len(costs)`, the token mean over the measured rows only; `_arm_values(rs, "cost_usd")` returns the non-None costs. `experiment_text` arm line: `$X.XX per batch` or `cost n/a` when `cost_usd` is None, followed by ` (K unmeasured)` when `K = n - n_cost > 0`, then the rest unchanged.

## golden

**Probe entry:** `golden.score(case, facts)` with a cost row whose `workers_total` is `{"n": 2, "cost_usd": 0.5, "unmeasured": 1}`.

### T2 golden readers and metrics doc · Complexity 2 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/golden.py, skills/subagent-driven-development/scripts/golden_case.py, skills/subagent-driven-development/metrics.md, tests/scripts/test_golden.py
**Components:** 2
**LOC owned:** 80
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (2 components, about 80 LOC, fast tests)
**Consumes:** scoreboard.workers_unmeasured(row: dict) -> bool (T1)
**Produces:** golden.result_line(x: dict) -> str
  e.g. golden.result_line({"case": "small", "passed": True, "lead_usd": 3.0, "total_usd": None, "wall_min": 30.0, "hidden": {"passed": 3, "failed": 0, "errors": 0}, "why": [], "warn": []}) -> "small: PASS lead $3.00 total unmeasured 30.0 min, hidden 3/3"
  e.g. golden.result_line({"case": "small", "passed": False, "lead_usd": 3.0, "total_usd": 3.5, "wall_min": 30.0, "why": ["suite red"], "warn": []}) -> "small: FAIL lead $3.00 total $3.50 30.0 min, hidden n/a; why: suite red"
**Review Focus:** `test_score_unmeasured_workers_no_total`: total_usd None and the row still passes; the started-row loop in `main` prints `result_line(x)` and the NOT RUN branch is unchanged; the no-row live-cost path (`max(res["total_usd"] or 0.0, spent)`) never sees None arithmetic
**Test code (contracts):** in tests/scripts/test_golden.py with its `CASE`, `facts`, `row_with`.
- `test_score_unmeasured_workers_no_total`: `golden.score(CASE, facts(row=row_with(workers_total={"n": 2, "cost_usd": 0.5, "unmeasured": 1})))`: `total_usd is None`, `lead_usd == 3.0`, `passed is True`; `row_with(workers_total={"n": 2})` -> `total_usd is None`; `row_with(workers_total={"n": 0, "cost_usd": 0.0})` -> `total_usd == 3.0`. `test_score_examples` stays unchanged (`total_usd` 3.5).
- `test_result_line_examples`: both Produces examples exactly, plus `warn: ["w1"]` on the second gives a line ending `; why: suite red; warn: w1`.
- `test_baseline_unmeasured_total`: under `tmp_path`, write `.superlite/batch-costs.jsonl` (the path `batch_cost.read_rows(root)` reads) with one line `{"row": "batch", "batch": "B5", "lead": {"cost_usd": 2.0, "turns": 10, "wall_s": 600}, "workers_total": {"n": 2, "cost_usd": 0.0}}`: `golden.golden_case._baseline(tmp_path, "B5") == {"lead_usd": 2.0, "total_usd": None, "lead_turns": 10, "wall_min": 10.0}`; the same row with `"workers_total": {"n": 2, "cost_usd": 1.0}` (batch B6) gives `total_usd == 3.0`.
- `test_metrics_doc_names_unmeasured_readers`: skills/subagent-driven-development/metrics.md holds exactly one line starting `- Unmeasured workers (#1233):`, right after the line starting `- Unmeasured: main turns`, and it holds `` `scoreboard.workers_unmeasured` ``, `` `workers unmeasured` ``, `` `lead_share` ``, `` `n_cost` `` and `` `total_usd` ``.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_golden.py --task T2`), 3 implement as Notes say, 4 run: PASS, then also `tests/scripts/test_golden_case.py tests/scripts/test_golden_results_main_925.py tests/scripts/test_golden_remote_1040.py tests/scripts/test_golden_seal.py --task T2`: PASS.
**Notes:**
- golden.py: `import scoreboard` after `import golden_seal`. `score`: `total_usd` is None when `scoreboard.workers_unmeasured(row)` (row = the `row or {}` already there), else `round(lead_usd + workers cost, 2)` as today. `result_line(x)` holds today's started-row line from `main` (hidden text, `; why:`, `; warn:`), with `total unmeasured` in place of `total $X.XX` when `x.get("total_usd")` is None; `main` prints `result_line(x)`. The no-row live-cost line uses `max(res["total_usd"] or 0.0, spent)`.
- golden_case.py `_baseline`: `import scoreboard` beside the lazy `import batch_cost`; `total_usd` None when `scoreboard.workers_unmeasured(rows[-1])`, else today's value.
- metrics.md: insert right after the line starting `- Unmeasured: main turns`: `- Unmeasured workers (#1233): a batch row with \`workers_total.unmeasured\` > 0, or \`workers_total.n\` > 0 and \`cost_usd\` 0 or missing (\`scoreboard.workers_unmeasured\`), has no worker total. \`sl report --batches\` prints \`workers unmeasured\` on its line, leaves its worker cost out of \`workers_usd\` and the row out of \`lead_share\`, and names \`, N unmeasured\` after the workers total; the experiment comparison leaves it out of the arm's cost and token means (\`n_cost\` counts the rest); scoreboard and golden give it no \`total_usd\`.`

## Review Focus

- scoreboard and report (CLI, pure functions): categories regression, numeric. Cases: T1's Review Focus; measured-only output stays byte-identical; `lead_share` with only unmeasured rows is 0.0, never a division by zero.
- golden (CLI, pure functions): categories regression, error-path. Cases: T2's Review Focus; a NOT RUN row (`total_usd` 0.0) prints as before.

## Self-review

Coverage: #1233's four readers are T1 (report totals, per-row text, `_row_cost`) and T2 (golden score); the shared helper is T1; a test per reader on an unmeasured row is in each task; the totals line `N unmeasured` is T1. No placeholders. One edge (T2's tests run T1's helper; no Wave 0). Measurable fields set.
