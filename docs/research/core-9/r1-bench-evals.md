# R1: what the existing benchmark and eval assets already do

Paths are relative to the repository root (``). Only headers read: `bench/run_human.sh`, `run_min.sh`, `experiments/e4_*`, `e8_*`, `reviewer_eval*.py`, `predict_calibration.py`.

## Conclusions

- `bench/harness.py` is the only asset that scores a whole plugin run with per-dispatch tokens, cache, timing and concurrency. It runs live `claude -p` arms against hidden test suites. Code last changed 2026-12-09 (`aaf8939b`); newest results date from 2026-10-18.
- Results are one JSON per run in `bench/results/`. They hold no plugin version, commit or baseline link. Comparison is a printed table or reading two files.
- Partial completion exists as hidden-test counts, `hidden_share`, ladder10 steps and eval scores. Nothing maps a task to a capability.
- Repetition exists in `run_combo.sh` (3 reps), `mechanical_ab.py` (pass rate, medians, n>=3), eval `runs:` and golden reruns.
- Nothing measures reasoning tokens, CPU, peak memory, retries, nesting depth or redundant calls. Nested delegation is not modelled.
- `sl release` gates on scoreboard and golden batches. The Stop hook gates only unit, headless, tui and evals. `bench/harness.py` gates nothing.
- No keep-if-better loop is in the repo.
- Reusable: harness stream parsing and hidden-suite scoring, `taskmetrics.py`, golden's sealed-clone runner and noise report, `replay.jsonl` with `sl experiment report`, `claude plugin eval` cases.

## 1. Inventory

| Asset | Runs | Cost or time recorded | Last change |
|---|---|---|---|
| `bench/harness.py`, `run_all.sh`, `run_combo.sh` | live Opus arms; an Opus decider plays the human (`harness.py:247-268`) | sitegen $3.28, 8.8 min (`docs/benchmark-report.md:9-13`); combo k1 $9.38, 964 s (`bench/results/combo-superlite-k1.json:11`, `.meta.json:6`); budget cap $60 (`harness.py:295`), combo $40 (`run_combo.sh:10`) | 2026-12-09 |
| `bench/taskmetrics.py` | replay over stream logs | none | 2026-12-09 |
| `bench/mechanical_ab.py`, `replay` | live, same task n times per arm (`:1-18`); replay cap $10 (`:478`) | per-run cost and wall time | 2026-12-03 |
| `bench/ladder10/run.py` | live, 10-step task on model tiers (`:1-15`) | none in code | 2026-10-17 |
| `bench/experiments/e2..e8` | live micro-experiments | `experiments/results/e2_e6.json` | 2026-12-03 |
| `bench/reviewer_eval*.py` | live reviewer, one strong-model grader (`docs/experiments.md:51-65`) | cost per review | 2026-11-18 |
| `bench/guard_replay/` | offline hook replay, no model | none | 2026-12-09 |
| `bench/golden/{small,typical,large}`, `golden.py` | live lead in sealed clone (`docs/release.md:49-59`) | issue #915 comment: $4.75/17.8 min, $4.48/27.0, $6.86/22.6 | 2026-12-09 |
| `evals/` (10 cases), `scripts/evals.sh` | live Sonnet, Haiku judge, cap $5 (`scripts/evals.sh:9`) | about $2-4 (`docs/testing.md:10`) | 2026-12-09 |
| `tests/e2e/harness.py` | live Haiku, 8 turns max (`docs/testing.md:12`) | under $0.30 per layer | not checked |
| `tests/bench/` | unit tests on trimmed real streams (`fixtures/*.trim.jsonl`) | free | 2026-12-09 |
| `history_import.py`, `report_mechanical.py`, `routing_evidence.py`, `build_shape_audit.py` | offline over stored scores | free | 2026-10-18 |

Tasks in `bench/tasks/`: brownfield, combo, combo-planted, minisheet, sitegen-core, ts-logflow, ts-logflow-plus, ts-sitegen, ts-textkit, ts-wordstat (Glob `bench/tasks/*/{task.yaml,PLANTED.md,prompt.md}`), plus legacy `bench/task` and `bench/hidden_tests`.

## 2. Task definitions and acceptance

- Task folder: `SPEC.md`, `prompt.md`, `hidden/`, optional `start/`, `robustness/`, `task.yaml` (language, extensions, src_dirs, needs_node; `harness.py:77-94`). `BENCH_TASK` selects it (`:59-64`).
- Acceptance: hidden suite copied into a temp copy of the run, JUnit output (`harness.py:1086-1112`); a task may bring `run.sh` (`:1096`). Robustness probes score separately (`:1281`). combo-planted counts 8 planted defects, one test each (`combo-planted/PLANTED.md:10-19,29`).
- Golden: `case.json` holds base, merge, frozen issue, hidden tests, baseline (`bench/golden/small/case.json:5-26`). Pass rests on run facts: ship stop, plan tasks, final review, green full suite (`golden.py:60-105`). Hidden tests only warn (`:98-102`).
- Evals: `case.yaml` (`runs`, model, max_turns) plus `graders/*.md` (`evals/research-delegation/case.yaml:1-11`, `graders/research-agent.md:1-6`).
- Partial completion: hidden passed/total and `hidden_by_file` (`harness.py:1082-1083`); ladder10 `steps_clean_in_a_row` (`ladder10/run.py:33-40`); golden `hidden_share` (`golden.py:120-124`); eval `aggregates.score` against a threshold (`scripts/evals_retry.py:15-20`); task `first_time_pass` and status (`taskmetrics.py:299-303`); failure causes (`mechanical_ab.py:324-339`).

## 3. Results

- Harness files: `bench/results/<task>-<arm>-<rep>.{jsonl,stderr,meta.json,json}` (`harness.py:289,328,1285`). Score keys: `cost_usd`, `turns`, `api_s`, `dispatches[]`, `model_usage`, `tasks[]`, `mechanical`, `hidden_*` (`combo-superlite-k1.json:2-1278`). Only the last `result` per session counts (`harness.py:1244-1251`).
- Tokens: input, output, cache read, cache write 5m and 1h (`taskmetrics.py:60-61`). Output is estimated from text length and flagged (`:280`, `_CPT` `:26`). Batch and replay rows have a `thinking` slot (`batch_cost.py:23`), set to 0 in replay (`mechanical_ab.py:432`).
- Version or baseline: none in harness results (`combo-superlite-k1.meta.json:1-11`). `SUPERLITE_PLUGIN_DIR` can point an arm at an older worktree (`harness.py:50-52`). Golden rows record `lead_plugin` as `<version>+<sha>` (`golden.py:175-182`) and each case has a `baseline` (`case.json:21-26`). Telemetry lines carry `version` (`telemetry.py:34`).
- Comparison today: harness `report` table (`harness.py:1291-1306`); `report_mechanical.py`; golden warns above `WARN_X` times baseline cost or turns and below the lowest earlier hidden share (`golden.py:92-102`); `sl scoreboard` compares the last 15 shipped batches with earlier ones (`scoreboard.py:21-27`); `sl experiment report` gives bootstrap intervals (`docs/experiments.md:11,35-37`).
- The 2026-10 report is n=1 per arm, timings ±30% (`docs/benchmark-report.md:44`).

## 4. Repetition

- `run_combo.sh:20`: 3 reps.
- `mechanical_ab.py:343-359`: per cell `runs`, `pass_rate`, medians of seconds, cost, tool calls, tokens. Replay needs n>=3 (`:493`) and shuffles arm order (`:375-384`).
- Evals: `runs: 2` or `3`; a red case reruns once if its runs disagree (`scripts/evals.sh:16-20`).
- Golden: one rerun on red; `max/min` noise shown from 5 runs (`golden.py:437`).
- `experiments/e5_tiers.py:1`: first-attempt pass rate and retry recovery per tier.
- No stdev or interval is stored for harness runs.

## 5. Entry points and gates

- Manual: `bash bench/run_all.sh`, `run_combo.sh`, `harness.py run|score|rescore-tasks|report` (`:1309-1322`), `mechanical_ab.py`, `ladder10/run.py`, `reviewer_eval_cli.py`, `sl golden run`.
- `scripts/test_layers.py run unit|headless|tui|evals` (`test_layers.py:23,52`). Evals layer maps `skills/*/SKILL.md`, `commands/**`, `agents/**`, `evals/**` (`:35`). `bench/**/*.py` and `tests/bench/**` map to unit (`:32`).
- Stop hook blocks once per turn on a stale layer (`docs/testing.md:104-106`). It never runs `bench/harness.py`.
- `sl release minor|major`: scoreboard flags (exit 4), 2 or 3 golden batches (exit 1 when red), then bump and tag (`docs/release.md:19-36`).
- CI runs unit only (`docs/testing.md:37`).

## 6. Hill climbing

- Grep `hillclimb` over the repo, excluding `docs/plans`, found 8 files: `docs/experiments.md` and `bench/guard_replay/*` with their tests.
- `guard_replay/eval.py` prints `{false_refusals, unsafe_recall}` and checks the `.maxapp` line `hillclimb_eval=` against the corpus digest (`eval.py:97-100,147`; `docs/experiments.md:113-123`). A launcher outside this repo reads it. Its keep-if-better rule is not here, so I could not check it.
- Train and holdout splits exist for the guard corpus only (`docs/experiments.md:109-117`).

## 7. Gaps by criterion

- AC1: partial. Suites and golden cases exist. No capability list, no per-capability status.
- AC2: partial. Input, output, cache per dispatch and session `model_usage` exist. Missing: reasoning tokens (unknown marker), once-sent versus reprocessed split, reply attribution. Output is estimated.
- AC3: partial. Turns (`harness.py:1250`), dispatches, concurrency peak (`:1034-1040`), queued assignments, resumes and elapsed time exist. Missing: nesting depth, descendant roll-up, CPU, peak memory (Grep `ru_maxrss|cpu_time|psutil|getrusage|max_rss|peak_mem` over bench, scripts, skills, hooks, tests: one unrelated test hit), stall and redundant-call flags.
- AC4: partial. Single-agent evals and orchestrated combo runs exist. The harness reads only coordinator-level Agent calls (`harness.py:731`). Grep `grandchild` in `bench/` found no task.
- AC5: partial. Pass rates exist in `mechanical_ab` and evals. No versioned baseline for harness runs, no cost per successful task with failures included.
- AC6: partial. Golden gates on facts and warns on cost. `sl experiment report` judges against a quality margin. No rule rejects a token saving that lowers success.
- AC7: missing. No overhead measurement, no per-metric justification.

## Recommendations for CORE-9

1. AC1, AC4: reuse the `bench/tasks/` and golden `case.json` formats. Add capability tags and a nested-delegation task.
2. AC2, AC3: extend `harness.dispatch_stats` and `taskmetrics.segments`, using `parent_tool_use_id` for depth. Write `null` for absent counts.
3. AC5: stamp results with `<version>+<sha>` as golden does and store a baseline per task.
4. AC5: reuse `mechanical_ab.aggregate` and `sl experiment report` for rates and intervals.
5. AC6: copy golden's rule that run facts gate and cost warns.
6. AC7: price the new counters offline with the `tests/bench` stream fixtures before default-on.
