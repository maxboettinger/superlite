# B550: run_tests writes state before its summary, gains `--run CMD`, runs a task's leftover --fast paths (#1771, #1782, #1787, #1789)

**Goal:** a returned `--wait` finds the run's ledger line and incidents; a lead backgrounds an ad-hoc check with `run_tests --run CMD --background` and waits on it with `fleet wait --tests`; `run_tests --task Tn --fast PATHS` runs the paths Tn's cmd= does not name in the same call, with one merged summary.
**Architecture:** T1 reorders finish_run, finish_remote and record_run and adds `--run CMD` as a variant of the `--remote` path (exit-code verdict when CMD prints no count). T2 makes run() a two-half driver for a task cmd= plus leftover paths, with a deferred finish_run that merges both halves. T3 changes the lead brief's ad-hoc sentence; T4 the docs rows.
**Tech stack:** Python 3, git, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b550.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/run_tests.py, skills/subagent-driven-development/scripts/findings.py, skills/subagent-driven-development/scripts/backlog_brief.py, docs/tools.md, the test files each task owns. Never touch fleet_io.py, fleet_lead.py, fleet.py, testcmd.py, jsonfile.py, plan_tools.py (other batches hold them).
- Every function and statement keeps run_tests.py's `# O(...)` comment style; module docstring sentences that describe changed behaviour change with it.
- Standing note from main: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b550-run-tests-modes/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

Ruling: [scope] #1771 needs no change: run_tests.atomic_write already wraps jsonfile.write_atomic (run_tests.py:599, B506's adjacent fix, test_run_tests_wait_missing_1593.py `test_atomic_write_uses_jsonfile`); the PR closes it (lead's ruling).
Ruling: #1787 is a new `--run CMD` flag on the `--remote` code path, not a change to `--remote`: `--remote` documents that a count-less run records nothing (#1602), and an ad-hoc check needs an exit-code verdict, as a task cmd= has (B106) (lead's ruling).
Ruling: #1782's leftover half runs as `--task Tn --fast <leftover>` would for a task without cmd= (same tree, incidents carry Tn), and a leftover the fast runner cannot take stays named, so no call that works today turns into a usage error (lead's ruling).
Ruling: #1789 moves incidents and the ledger line before the summary; telemetry and the unit stamp stay after it, since `test_layers.py run unit` stamps from its own digests and no waiter reads telemetry (lead's ruling).
Ruling: [scope] #1782 runs leftover paths only outside an isolated task tree; an isolated stack (test-cmd.json `isolate`) keeps today's naming, since the cmd= half and a fast half prepare the tree with different overlays (plan pass sol-2); Follow-up (lead's ruling).
Ruling: `--run` keeps the shell's start errors (exit 126, 127) and kill stops as stops (exit 2, no ledger line), as `--remote` and a task cmd= do; an observed zero total stops with `no tests ran:`; only a run that printed no count takes the exit-code verdict (plan pass astra-5, astra-6, sol-3) (lead's ruling).
Ruling: the merged leftover run keeps check_due's rule and runs no project check (plan pass astra-3, sol-6) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  M["run_main"] -->|"--run CMD"| RR["run_remote: run_other(remote_spec)"]
  RR --> FR["finish_remote: ledger, then summary"]
  M -->|"--task Tn --fast PATHS"| D["run(): cmd= half, then leftover half"]
  D --> F["finish_run once on merged data"]
  F --> I["incidents + ledger line"] --> S["write_summary + publish"] --> W["--wait / fleet wait --tests returns"]
  BB["backlog_brief.WAVE_WAIT"] -->|"names --run --background"| L["lead briefs"]
```

## File structure

- skills/subagent-driven-development/scripts/run_tests.py: finish order (T1), `--run` (T1), the two-half driver (T2).
- skills/subagent-driven-development/scripts/findings.py: the fixer brief's task Verify sentence (T2).
- skills/subagent-driven-development/scripts/backlog_brief.py: WAVE_WAIT's ad-hoc sentence (T3).
- docs/tools.md: run_tests rows (T4).
- tests: each task's own files below.

## Task graph

```mermaid
flowchart LR
  T1[finish order and run mode]
  T2[task cmd leftover paths]
  T3[lead brief ad-hoc route]
  T4[run_tests docs rows]
  T5[run mode count and fleet route]
  %% taskgraph
  T1 -->|hard| T2
  T2 -->|hard| T5
  T1 --> T4
  T2 --> T4
  T5 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 finish order and run mode :t1, 0, 636s
  T2 task cmd leftover paths :t2, 636, 668s
  T5 run mode count and fleet route :t5, 1304, 568s
  T4 run_tests docs rows :t4, 1872, 558s
  section lane 2
  T3 lead brief ad-hoc route :t3, 0, 560s
```

critical path: T1 → T2 → T5 → T4 (40.5 min) · peak width 2 · predicted build 40.5 min · predicted total ≈ 61.8 min

## run_tests

**Probe entry:** none (run_tests runs as a CLI in each test's temporary project)
**Review Focus:** CLI: protocol (flag combinations, exit codes), state (ledger, incidents and summary order; merged counts), file (summary keys).

### T1 finish order and run mode · Complexity 4 (O-1) · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_mutate_1178.py, tests/scripts/test_run_tests_finish_order_1789.py, tests/scripts/test_run_tests_run_1787.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 150 LOC, fast tests)
**Covers:** 1, 2
**Consumes:** run_tests.finish_run (existing) · run_tests.finish_remote (existing) · run_tests.record_run (existing) · run_tests.remote_spec(command: str) -> dict (existing) · run_tests.REMOTE_RUN (existing)
**Produces:** none (CLI flag `--run CMD`; finish_run, finish_remote and record_run keep their signatures)
**Review Focus:** state: `test_finish_run_writes_ledger_and_incidents_before_summary`; protocol: `test_run_refuses_other_modes`, `test_remote_count_less_unchanged`
**Test code (contracts):** helpers: copy `proj`, `run`, `summary`, `tests_lines`, `incidents` from tests/scripts/test_run_tests_remote_1602.py (read it first).
tests/scripts/test_run_tests_finish_order_1789.py:
- `test_finish_run_writes_ledger_and_incidents_before_summary`: in process, monkeypatch `rt.write_summary` with a wrapper that records, at call time, whether the ledger holds `- tests fast` and the incident log holds `boom`, then calls the original; `rt.finish_run(a, "fast", {"passed": 1, "failed": 1, "skipped": 0, "skipped_tests": []}, [("tests/test_a.py", 3, "boom")], {"tests/test_a.py": [1, 1]}, 1.0, 1)` with a Namespace whose summary, ledger and log sit under tmp_path: returns 1, both recorded flags True.
- `test_finish_remote_writes_ledger_before_summary`: same wrapper, `rt.REMOTE_RUN = {"scope": "remote", "command": "x"}` (reset after), `rt.finish_remote(...)`: the ledger held `- tests remote passed=` when the summary was written.
- `test_record_run_writes_ledger_before_summary`: wrap `rt.write_summary`; `rt.main(["--record", "--passed", "2", "--command", "x", "--summary", S, "--ledger", L, "--log", G])`: the ledger held `- tests external passed=2` at the first write_summary call.
tests/scripts/test_run_tests_mutate_1178.py: `test_mutate_red_run_keeps_project_state` drops the `deadline` poll loop (and the `time` import if unused) and asserts the ledger line and incidents right after `--wait` returns.
tests/scripts/test_run_tests_run_1787.py (CLI):
- `test_run_green_without_count_is_one_passed`: `--run true`: exit 0; summary passed 1, failed 0, mode `recorded`, scope `adhoc`, recorded `true`; `tests_lines` == one line starting `- tests adhoc passed=1 failed=0 skipped=0 seconds=` and ending ` recorded`; `incidents` == b"".
- `test_run_red_without_count_is_one_failed`: `--run 'exit 3'`: exit 1; summary failed 1, passed 0; one failure string holds ``exit 3 from `exit 3` ``; ledger line `failed=1`; no incident.
- `test_run_counted_output_uses_counts`: `--run` GREEN (the 1602 file's constant): exit 0, passed 3, skipped 1; `--run` RED: exit 1, failed 1, passed 2.
- `test_run_scope_word`: `--run true --scope loop`: scope `loop`, ledger `- tests loop `; `--run true --scope full`: exit 2.
- `test_run_refuses_other_modes`: each of `--task T1`, `--fast x.py`, `--full`, `--affected`, `--record`, `--wait`, `--remote true`, `--base-skips`, `-- -x` together with `--run true`: exit 2, stderr names that flag, no ledger line.
- `test_run_background_then_wait`: `--run "printf '2 passed\n'" --background`: exit 0, last stdout line starts `wait:`; `--wait <summary path>`: exit 0, stdout JSON passed 2; `--run 'exit 1' --background` then `--wait`: exit 1.
- `test_run_writes_no_full_summary_or_stamp`: `--run true`: no `.superlite/test-summary-full.json`, `unit layer stamped` not in stderr.
- `test_remote_count_less_unchanged`: `--remote true`: exit 1, `no tests ran:` in stderr, no ledger line.
**Steps:** 1 write the tests, 2 run them with `run_tests --fast <files> --task T1 --background` and its wait line: the order and `--run` tests FAIL, 3 implement, 4 run: PASS, 5 run tests/scripts/test_run_tests_remote_1602.py, test_run_tests_wait_missing_1593.py, test_run_tests_full_predict_1703.py, test_run_tests_record*.py, test_run_tests_base_skips*.py the same way.
**Notes:**
- finish_run: after `suite_time_check`, build `items`, call `add_incidents`, `resolve_passed` (when not EXIT_CAUSE) and `ct.append_ledger`, then `write_summary` and `publish_summary`; `print(summary)`, telemetry and `stamp_unit` stay after. finish_remote: ledger line before write_summary. record_run: ledger line before the first write_summary.
- `--run CMD` (argparse, metavar CMD): sets REMOTE_RUN like `--remote` with scope default `adhoc` plus a marker for the exit-code verdict; the refusal list of `--remote` gains `--remote`, `--base-skips` and pass-through args for `--run`, checked before base_skips runs. In run_other's count-less REMOTE_RUN branch (`no tests ran:`), a `--run` run instead records one test from the exit code: exit 0 passed 1; exit N failed 1 with failure `("-", 0, f"adhoc: exit {N} from `{CMD[:200]}`")`, then finish_remote.
- Module docstring: add `--run CMD` to the usage lines and one sentence on the write order.

### T2 task cmd leftover paths · Complexity 6 (O-2) · Est. context 75k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, skills/subagent-driven-development/scripts/findings.py, tests/scripts/test_run_tests_leftover_1782.py, tests/scripts/test_run_tests_task_cmd_1579_1617.py, tests/scripts/test_run_tests_wait_missing_1593.py, tests/scripts/test_run_tests_plan_pass_b506.py, tests/scripts/test_run_tests_worktree_tail_1372.py, tests/scripts/test_findings_task_verify_744.py
**Components:** 2
**LOC owned:** 220
**Tests:** fast
**Kind:** design
**Model:** opus
**Est. time:** 5.5 min (2 components, about 220 LOC, fast tests)
**Covers:** 4
**Consumes:** run_tests.finish_run (T1, writes incidents and ledger before the summary) · run_tests.paths_not_named(paths: list[str], cmd: str) -> list[str] (existing) · run_tests.task_cmd_spec (existing) · run_tests.fast_spec (existing) · findings.shared_lines (existing)
**Produces:** none (behaviour of run(); summary keys `paths_run_after_cmd`, `outputs`)
**Review Focus:** state: `test_background_leftover_stop_first_summary_is_merged`, `test_green_call_closes_task_failures`; protocol: `test_passthrough_keeps_naming`, `test_no_fast_runner_keeps_naming`
**Test code (contracts):** helpers: copy `setup`, `run`, `summary` from tests/scripts/test_run_tests_task_cmd_1579_1617.py (read it first), but the project uses the built-in pytest runner: a `pytest.ini` marker file and no `test` key in test-cmd.json, so a `--fast` run takes its paths (plan pass astra-7). Plan T1 `**Tests:** fast cmd=sh tests/a.sh`; tests/a.sh `echo cmd-half-marker; exit 0`; tests/test_b.py one passing test that prints `leftover-marker`; tests/test_other.py one FAILING test no call names (proves the leftover run stays narrow).
- `test_leftover_py_runs_after_cmd`: `--task T1 --fast tests/a.sh tests/test_b.py`: exit 0; summary passed 2, failed 0, `paths_run_after_cmd` == ["tests/test_b.py"], no `paths_not_run`; exactly one new `- tests fast passed=2 failed=0` ledger line; stderr holds `run_tests: --fast paths not in T1's **Tests:** cmd=, run next through the project's fast runner: tests/test_b.py` once; `outputs` holds two distinct files, the first holds `cmd-half-marker`, the second `leftover-marker`; `output` == outputs[0].
- `test_leftover_red_makes_call_red`: test_b.py fails: exit 1, passed 1, failed 1, a failure at `tests/test_b.py`, its incident has task `T1`.
- `test_cmd_red_leftover_green`: a.sh `exit 1`: exit 1, the leftover still ran (passed 1), failed 1.
- `test_green_call_closes_task_failures`: a red call (test_b.py failing), then fix test_b.py and rerun: exit 0, the T1 incident at tests/test_b.py is resolved.
- `test_non_runnable_leftover_stays_named`: `--fast tests/a.sh tests/c.sh` (c.sh exists): exit 0, `paths_not_run` == ["tests/c.sh"], no `paths_run_after_cmd`, the old `--fast paths not run:` stderr line.
- `test_mixed_leftover`: `--fast tests/a.sh tests/test_b.py tests/c.sh tests/gone.py`: passed 2, `paths_run_after_cmd` == ["tests/test_b.py"], `paths_not_run` == ["tests/c.sh", "tests/gone.py"].
- `test_no_fast_runner_keeps_naming`: a test-cmd.json whose fast command takes no paths (`{"language": "python", "test": "sh run-all.sh"}`, no `test_file`, no `{files}`): `--task T1 --fast tests/a.sh tests/test_b.py`: exit 0, passed 1, `paths_not_run` == ["tests/test_b.py"], run-all.sh never ran (plan pass astra-2, sol-4).
- `test_passthrough_keeps_naming`: `--task T1 --fast tests/a.sh tests/test_b.py -- -x`: `paths_not_run` == ["tests/test_b.py"], passed 1.
- `test_cmd_no_result_keeps_naming`: cmd=`no-such-cmd-1782`: exit 2 as today, `paths_not_run` == ["tests/test_b.py"], test_b.py never ran.
- `test_leftover_no_result_keeps_cmd_counts`: tests/test_b.py holds no test (pytest exit 5): exit as a no-task `--fast tests/test_b.py` stop exits, summary error starts `pytest collected nothing`, summary passed 1 (the cmd= half), a `no-result` incident with task T1.
- `test_background_leftover_stop_first_summary_is_merged`: the previous case with `--background`; `--wait <path>` returns; at that moment the summary file already holds passed 1 and the `pytest collected nothing` error, and the no-result incident exists (plan pass astra-1, sol-1).
- `test_background_merged_wait`: the first case with `--background`, then `--wait <path>`: exit 0, stdout JSON passed 2.
- `test_merged_run_skips_project_check`: a test-cmd.json `check` that writes `check.ran`: after the first case, `check.ran` does not exist (plan pass astra-3, sol-6).
Existing tests: flip only assertions about a leftover the fast runner can now take (test_run_tests_task_cmd_1579_1617.py, test_run_tests_wait_missing_1593.py `test_paths_not_run_compared_before_remote_wrap`, test_run_tests_plan_pass_b506.py `test_duplicate_basenames_listed`, test_run_tests_worktree_tail_1372.py); a leftover that is missing, non-`.py` or has no path-taking runner keeps its assertion. test_findings_task_verify_744.py follows the new findings sentence.
**Steps:** 1 write the new tests, 2 run them (`run_tests --fast <files> --task T2 --background`, then the wait line): FAIL, 3 implement, 4 run: PASS, 5 run every owned test file plus tests/scripts/test_run_tests_task_cmd_475.py, test_run_tests_mutate_1178.py, test_run_tests_run_1787.py and test_run_tests_remote_1602.py.
**Notes:**
- When: Tn has cmd=, some PATHS are leftover, the call has no `--record`, no `-m`, no pass-through args, and the task's spec is not isolated (test-cmd.json `isolate`; an isolated tree keeps today's naming, lead's scope ruling). Pre-check each leftover with the checks a no-task `--fast` run makes (missing path, non-test suffix, a non-`.py` path under the built-in pytest runner, a Swift path outside every test target) and resolve the fast runner for the survivors (fast_spec): when it yields no runner, or one that drops the paths and would run the whole command, every leftover stays in PATHS_NOT_RUN as today.
- Halves: run each half on a copy of the namespace whose `summary` is a scratch path beside the real one (`<stem>.cmd.json`, `<stem>.paths.json`) with `run_id` and `publish` None, so its output log gets its own name (save_output derives it from the summary) and nothing a waiter polls appears; finish_run in defer mode returns the half's counts, failures, files, seconds, returncode and covered instead of writing incidents, ledger and summary. A stop inside a half writes its scratch summary and its incident as today. The cmd= half: as today; its no-result stop returns as today (copy its scratch summary to the real one, every leftover in `paths_not_run`). The leftover half: as `--task Tn --fast <leftover>` for a task with no cmd=.
- Merge, once: incidents of the deferred halves (task Tn), resolve_passed only when no half stopped, one `- tests fast` ledger line (none when the leftover half stopped, as a stop writes none), then the real summary (counts summed, failures cmd= half first, files merged per file, seconds summed, `output` = cmd= log, `outputs` = [cmd= log, leftover log], a leftover stop's `error`), then publish once; exit = the stop's exit when the leftover stopped, else 1 when either half is red. Delete the scratch summaries. Keep the project check rule (check_due): no check. unit_snap None. OR EXIT_CAUSE over the halves.
- findings.shared_lines Verify for a task cmd: ``runs {task_id}'s **Tests:** cmd= (`{cmd}`), then the paths it does not name through the project's fast runner, {tail}``.
- Module docstring: the `--task Tn` cmd= sentence names the leftover run and its limits.

### T5 run mode count and fleet route · Complexity 2 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_run_1787.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 50 LOC, fast tests)
**Covers:** 2
**Consumes:** run_tests `--run CMD` (T1)
**Produces:** none (fix of T1's count-less branch; tests)
**Review Focus:** protocol: `test_run_zero_total_is_no_pass`, `test_run_fleet_wait_reports_green_and_red`
**Test code (contracts):** in tests/scripts/test_run_tests_run_1787.py (its helpers):
- `test_run_zero_total_is_no_pass`: `--run "printf 'Executed 0 tests, with 0 failures\n'"` (or the zero-total fixture of test_run_tests_wait_missing_1593.py): exit 1, `no tests ran:` in stderr, no ledger line, summary passed 0 (plan pass astra-5: only a run that printed no count takes the exit-code verdict).
- `test_run_start_errors_stay_stops`: `--run 'exit 127'` and `--run 'exit 126'`: exit 2, no `- tests` ledger line, no incident (lead's ruling: the shell's start errors are stops, as for `--remote`).
- `test_run_fleet_wait_reports_green_and_red`: `--run true --background` and `--run 'exit 1' --background` in one project with distinct `--summary` paths; `sl fleet wait --wave --tests <summary1> --tests <summary2> --timeout 120000 --plan <proj>/.superlite` (run fleet.py by path like the other fleet tests do; read tests/scripts/test_fleet_wait*.py for its env and a fleet-off setup) reports `GREEN` for the first and `RED` for the second (plan pass astra-8, sol-7). If fleet wait misreads a recorded summary, mark that one case `xfail` with the reason and report it: never edit fleet_io.py (B551 holds it).
**Steps:** 1 write the tests, 2 run: the zero-total test FAILS, 3 fix the branch, 4 run: PASS, plus test_run_tests_remote_1602.py and test_run_tests_wait_missing_1593.py.
**Notes:** in run_other's count-less REMOTE_RUN branch, take the `--run` exit-code verdict only when the parser saw no count line (`not p["counted"]`, or the only count is the parser's synthesized stand-in failure); an observed zero total goes on to the `no tests ran:` stop as for `--remote`.

## lead brief

**Probe entry:** none (brief text is a module constant)

### T3 lead brief ad-hoc route · Complexity 1 (O-1) · Est. context 25k
**Owns:** skills/subagent-driven-development/scripts/backlog_brief.py, tests/scripts/test_lead_brief_commit_wait_1576_1606_1624.py
**Components:** 1
**LOC owned:** 20
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min (1 component, about 20 LOC, fast tests)
**Covers:** 3
**Consumes:** backlog_brief.WAVE_WAIT (existing)
**Produces:** none (text of backlog_brief.WAVE_WAIT)
**Review Focus:** protocol: `test_wave_wait_names_ad_hoc_check` (exact sentence)
**Test code (contracts):** in tests/scripts/test_lead_brief_commit_wait_1576_1606_1624.py the `AD_HOC` constant becomes:
```python
AD_HOC = ("An ad-hoc check (a repetition loop under load, a one-off `maxapp remote '<command>'` run) that fits one Bash call "
          "runs in the foreground, with a timeout of at most 600000 ms; a longer one runs as `/s/sl run_tests --run '<command>' "
          "--background` (`--limit S` past an hour), and you wait on it with `/s/sl fleet wait --wave --tests <summary path> "
          "--timeout 540000 --plan .superlite`, never with a background command or a polling loop.")
```
and `test_wave_wait_names_ad_hoc_check` keeps its two asserts (`.format(sl="/s/sl")` ends with it; `fl.plan_brief` holds it).
**Steps:** 1 change the test constant, 2 run it: FAIL, 3 change WAVE_WAIT, 4 run: PASS, plus tests/scripts/test_backlog_brief*.py, test_lead_brief*.py, test_printed_tool_name_1648.py, test_fleet_plan_lead_906.py with `run_tests --fast`.
**Notes:** in WAVE_WAIT replace the text from `") gets no background wait "` to the end with `") that fits one Bash call runs in the foreground, with a timeout of at most 600000 ms; a longer one runs as `{sl} run_tests --run '<command>' --background` (`--limit S` past an hour), and you wait on it with `{sl} fleet wait --wave --tests <summary path> --timeout 540000 --plan .superlite`, never with a background command or a polling loop."`; keep the conditional `{TOOL} remote` part before it.

## docs

**Probe entry:** none (docs only)

### T4 run_tests docs rows · Complexity 1 (O-1) · Est. context 30k
**Owns:** docs/tools.md
**Components:** 1
**LOC owned:** 10
**Tests:** fast cmd=uv run --group dev python -m pytest tests/scripts/test_docs_*.py -q -p no:cacheprovider
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min (1 component, about 10 LOC, fast tests)
**Covers:** 5
**Consumes:** none (existing behaviour after T1 and T2)
**Produces:** none (docs)
**Review Focus:** protocol: the pinned docs tests stay green
**Test code (contracts):** the cmd= above runs every docs test; all pass.
**Steps:** 1 edit the rows, 2 run the cmd= with `run_tests --task T4 --fast --background` and its wait line: PASS.
**Notes:**
- New row right after the `run_tests --remote CMD` (#1602) row: `| \`run_tests --run CMD\` (#1787) | An ad-hoc check a lead backgrounds and waits on, such as a repetition loop or a timing script: \`run_tests --run '<command>' --background\`, then the \`wait:\` line or \`fleet wait --wave --tests <summary path>\`. It runs CMD as \`--remote\` does and records a recorded run with scope \`adhoc\` (\`--scope WORD\` changes it): no incident, stamp, check, suite time or full-suite lock. When CMD prints no test count, its exit code is one test: exit 0 is 1 passed, exit N is 1 failed (\`adhoc: exit N from \`CMD\`\`), and the run exits 1. \`--limit S\` (default 3600 s) bounds it; any other mode flag exits 2. |`
- In the `run_tests --task Tn` cmd= paths row (#1579, #1617), rewrite the first sentence (up to `summary_line` adds ...) so runnable and skipped leftovers read as one rule (plan pass sol-8), keeping the bare `--fast` and remote wrapper sentences after it: `With a task \`cmd=\`, a \`--fast\` path no word of the cmd= equals (compared before any remote wrapper, after path normalising: \`cd sub && sh ./a.sh\` does not name \`sub/a.sh\`) runs after the cmd= in the same call, as \`--task Tn --fast <path>\` runs it for a task with no cmd= (#1782): stderr \`run_tests: --fast paths not in Tn's **Tests:** cmd=, run next through the project's fast runner: A, B\`, one summary (summed counts, merged failures and files, keys \`paths_run_after_cmd\` and \`outputs\`, one log per half), one \`- tests fast\` ledger line, incidents carrying Tn, no project check, exit 1 when either half is red; a no-result stop of the second half ends the call with its error and keeps the cmd= half's counts. A path the fast runner cannot take (missing, a non-test suffix, a non-\`.py\` path under the built-in pytest runner, a Swift file outside every test target, no fast command that takes paths), every path of a call with \`--record\`, \`-m\` or pass-through args, in an isolated task tree or in a mutation tree, and every path after a cmd= no-result stop are listed instead (two files with one basename are both listed): \`run_tests: --fast paths not run: A, B (Tn's **Tests:** cmd= runs instead); run them without --task: run_tests --fast A B\`, the summary has \`paths_not_run\`, and \`summary_line\` adds \`; --fast paths not run: A, B, C (+N more)\`.`
- In the new `--run CMD` row, after `and the run exits 1.` add: ` An observed zero total stops with \`no tests ran:\` as for \`--remote\`, and a command the shell cannot start (exit 126 or 127) or a killed run is a stop (exit 2, no ledger line).`
- In the `run_tests --wait` (#1069, #1085) row, append before the closing ` |`: ` A returned \`--wait\` finds the run's \`- tests\` ledger line and its incidents: run_tests writes both before the summary that ends the wait (#1789).`
