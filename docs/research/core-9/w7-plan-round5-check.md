14 of 14 findings resolved, 0 partly, 0 open; 5 new defects (1 should, 4 minor).

# Check of the round 5 fixes in the CORE-9 plan

Plan: `docs/plans/2026-12-09-core-9-capability-benchmark-plan.md` (cited as `plan:N`). Design: `docs/plans/2026-12-09-core-9-capability-benchmark.md` (cited as `design:N`).

## 1. Verdicts on the 14 findings

- astra-5.1, sol-5.1, neon-5.1, fable-5.4 (one defect): resolved. `run_measured(..., stdout: Path | None = None, stderr: Path | None = None)` (plan:288) sends output to the files or `os.devnull` with `DEVNULL` stdin (plan:294). T32 passes no paths, and `test_hidden_results` asserts that the summary stays off stdout (plan:376, :379). T12 writes `stream.jsonl` and `stderr.txt` (plan:398).
- sol-5.2: resolved. "a metric field may hold `null`" (plan:20), and `test_gap_nulls_stored_tokens` requires the pre-write check to accept it (plan:620). design:219 agrees.
- sol-5.3: resolved. `test_null_metric_left_out` leaves the key out and names it on stderr (plan:651).
- sol-5.4: resolved. "polls up to 5 s until neither process still runs, because a killed descendant can stay a zombie" (plan:291). T32 uses the same wording (plan:376).
- fable-5.1: resolved. The plan adds edges `T13 --> T28` and `T13 --> T30` (plan:194-195).
- fable-5.2: resolved. "every leaf accepts `--plan P`" (plan:427), `test_plan_flag_every_leaf`, `test_dispatch_gate` with `head` and `clean` (plan:429), and the dispatch signatures (plan:432) match the T25, T26, T27 and T29 Produces lines.
- fable-5.3: resolved. T10 owns `pyproject.toml` and `test_pyproject_excludes_tasks` (plan:347, :359). T14 no longer lists the file (plan:436).
- fable-5.5: resolved. T27 produces `Repeat`, `repeats` and `load` (plan:616). T26 and T29 consume them (plan:594, :647). The plan adds edge `T27 --> T29` (plan:193) and `test_gate_reads_recorded_file` (plan:601).
- fable-5.6: resolved. T12 produces `bench_trial.stamp` with `test_stamp_from_task` (plan:391, :395). T11 consumes it (plan:408). Turn limit, model and weights are named at plan:398.
- fable-5.7: resolved. The plan excludes `bench/capabilities/baseline.json` and tests it in `test_bench_matrix` (plan:444, :447). design:207 agrees.
- fable-5.8: resolved. T12 names `accounts.SIGN_IN_MARKS` and `fleet_remote_account.AUTH_ERRORS` (plan:389, :398). T8 drops the duplicate test and uses the 20,000 boundary (plan:325).

## 2. Seams

- Signatures: `run_measured` (plan:288 = :370 = :389), `bench_run.run` (plan:410 = :425 = :647), `stamp` (plan:391 = :408), `repeats` and `load` (plan:616 = :594 = :647) and `guard` (plan:597 = :647) are equal. `Repeat` is consumed by name only. No task outside T26 consumes `verdict`.
- Edges: every Consumes reference has its edge, directly or through another task. I found no cycle and no missing edge.
- T26 and T29 without `rollup`: their tests reach the roll-up only through `bench_baseline.repeats`, and `T3 --> T27 --> T26` and `T27 --> T29` cover that. No gap.
- T11 and T12 stamps: both use the same default function on the same `(plugin, task)`. They disagree only if the run config or the dirty state of the checkout changes during a run, and nothing compares the two stamps. This is not a defect in version 1.
- T12 trial folder: plan:398 says `run_trial` removes the folder after a `success`, and in the same paragraph puts `collect_trial` as the last statement of the `try` block with only `golden_seal.cleanup` in `finally`. The removal has no place that satisfies both sentences (new defect 1). The interrupt case keeps the folder, which matches design:209 and design:453.
- T13 flags: the leaves cover every call `docs/release.md` gets (plan:634). Design section 11 lists `sl bench report` without `--last N` and `sl bench score --task T` without `--reps N` (design:323-324), and plan:432 adds both (new defect 5).
- `pyproject.toml`: no other task owns the file or its test.
- A3 at 20,000 bytes: plan:16, :323, :325, :601 and design:22, :219, :228 are consistent.

## 3. Code facts

Every cited line matches: `test_doc_contract.py:232-238`, `doc_contract_parsers.py:62-70`, `test_skill_guards_941.py:13` and `:48`, `pyproject.toml:46-52` and `:70-76`, `bench/harness.py:241`, `accounts.py:46`, `fleet_remote_account.py:23`, `fleet_lead.py:73` and `:152-153`, `telemetry.py:58-59`, `release.py:270`, `tests/e2e/harness.py:68-70` and `:75-76`. The design still cites `pyproject.toml` at `:46-50` and `:70-74` (design:205), which miss the last two entries and the closing bracket (new defect 4).

## 4. New defects and remaining guesses

1. Should. T12 trial folder removal conflicts with the try/finally rule (plan:398). Fix: say that `run_trial` removes the folder after `collect_trial` returns a `success` record, inside the `try` block, so an exception or interrupt keeps it.
2. Minor. T10 does not name the exclude strings. ty uses globs (`"bench/tasks/**"`, pyproject:47), and ruff uses plain folders (`"bench/tasks"`, pyproject:71), while `test_pyproject_excludes_tasks` only says "hold `bench/capabilities/tasks`" (plan:359). Fix: name `bench/capabilities/tasks/**` for ty and `bench/capabilities/tasks` for ruff.
3. Minor. T12 `stamp` does not say where `claude_code` and `backend` come from (plan:391, :398), so the T12 builder has to guess. Fix: name the source, for example `claude --version` and the task's backend field.
4. Minor. design:205 cites `pyproject.toml:46-50` and `:70-74`, and the lists span `:46-52` and `:70-76`. Fix: update the design citation.
5. Minor. The design section 11 table lacks `report --last N` and `score --reps N` (design:323-324), which T13 adds (plan:432). Fix: add both flags to the design table.

Also, existing code matches login marks by line start (`accounts.py:51`, `fleet_remote_account.py:28`), and plan:398 says only "holds a mark". This is unverified as a defect. A T12 builder might pick substring matching, and `test_mark_in_green_stream_ignored` only partly settles the choice.
