# Superlite: test-runner gates (B396: #1299, #1301, #1302, #1307, #1321)

**Goal:** the final gate also runs the project's non-test checks (#1299); node --test summaries count (#1301); `testcmd --write --test <pytest>` keeps a working `--fast` (#1302); `run_tests --task Tn --record` takes `-- ARGS` and drops owned references in per-device layouts without deleting the ones it never rewrote (#1307); no destinations warning for a non-Swift test command (#1321).
**Architecture:** `testcmd.py` resolves and proposes the new `check` key, parses node --test output and derives a pytest `test_file` at `--write`; `run_tests.py` runs `check` after a full run, narrows the pass-through refusal, keeps un-rewritten references and gates the platform warning; `trees.py` widens `drop_references`; docs rows are appended.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issues #1299 #1301 #1302 #1307 #1321.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off
**Max chars:** 30000

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Files other open batches own (never edit): skills/subagent-driven-development/SKILL.md, skills/subagent-driven-development/fixing.md, docs/fleet.md, docs/hooks.md, every scripts file other than run_tests.py, testcmd.py and trees.py. Existing tests stay green; an existing test file changes only when your task Owns it. An existing test whose verdict your change flips outside your Owns: stop and report NEEDS_CONTEXT with the test, the command and both verdicts. No version edits.
- docs/tools.md and docs/config.md are append-only: add lines, never reorder, rewrite or delete existing ones.
- Verify with `sl run_tests --fast <your test files> --task Tn`, then once more with the existing test files your task's Notes name.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b396-test-runner-gates/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit

## Design

Ruling: #1299 (Max's decision: optional `check` key, proposed): `.superlite/test-cmd.json` (and a user entry) may hold `"check": "<shell command>"`. `testcmd.resolve` returns it as `spec["check"]` (`""` when absent; a non-string value is ignored with one stderr note `testcmd: <origin>: "check" must be a command string; ignored`).
Ruling: #1299 (lead's): `run_tests` runs `check` only on a full run of the whole tree: label `full`, no `--task`, no plan `cmd=` spec, not a record run, not a mutation tree (`--mutate`), never in `--base-skips` or the external `--record` form; it runs after the tests whenever they reached a verdict (green or red, not a usage or no-result stop), in the test command's run folder with its env, so one round reports test and check failures together. It also runs on the path where a green `maxapp test` stamp answers the full run (the stamp covers only the tests).
Ruling: #1299 (lead's): a check exit other than 0 (a LimitHit too: `timed out after <N>s`) adds one failure `("-", 0, "check failed (exit N) from `CMD`: <last non-empty output line, cut at 200>")` and 1 to `failed`, so the summary, ledger line, `--wait` and exit code go red and the unit stamp is skipped; the summary gains `"check": {"command": CMD, "exit": N, "seconds": S}`; stderr prints `run_tests: check exit N in S s: CMD`; the output log gets `--- check: CMD` and the check output after the test output.
Ruling: #1299 (lead's): `testcmd --propose` (and so `--write`) adds `check` whenever it proposes a config and the root package.json has scripts: `npm run typecheck && npm run lint` (each only when present, in that order), else `npm run ci` when only `ci` exists (it often reruns the tests), else no key. `npm run` like the proposed `npm test`.
Ruling: [scope] #1299: skills/subagent-driven-development/SKILL.md is not edited: `run_tests --full` runs `check` itself and a red check is a red suite line, which Final review step 4 already sends to fixers; docs/tools.md and docs/config.md document the key. This keeps the batch off the headless and evals layers.
Ruling: #1301 (lead's): `parse_output` reads node --test summary blocks: consecutive column-0 lines `ℹ <key> <n>` or `# <key> <n>` (one space, keys tests, suites, pass, fail, cancelled, skipped, todo, duration_ms, one prefix per block) holding at least `tests`, `pass` and `fail`; per block passed += pass, failed += fail + cancelled, skipped += skipped + todo; blocks of chained runs sum; such a block replaces the generic count (so TAP `ok N` lines are not added). Red names: TAP `not ok N - NAME` without `# SKIP`/`# TODO`, spec `✖ NAME (1.2ms)`, deduped. Captured with node v26.13.0 (fixtures in T4).
Ruling: #1302 (lead's): `testcmd --write` derives `test_file` = `<test> {files}` when `--test` is a plain pytest command: shlex words hold a word whose basename is `pytest` or `py.test`, no shell operator word (`&&`, `||`, `;`, `|`, `>`, `<`, `&`, `(`, `)`), not `maxapp remote`, no `{files}`/`{names}`/`{only_testing}`, and every word after the pytest word is an option (starts with `-`) or the value of a value-taking pytest option (`-k -m -n -p -o -c -W -r --maxfail --tb --durations --deselect --ignore --ignore-glob --rootdir --basetemp --confcutdir --junitxml --log-level --timeout --dist`); stderr `testcmd: "test_file" derived from the pytest "test", so --fast PATHS runs only them: <form>`. A written config that still drops --fast paths (no `test_file`, and `test` holds none of the three placeholders) prints `testcmd: WARNING: "test" has no {files} and no "test_file", so run_tests --fast PATHS runs the whole command; pass --test-file '<command> {files}'`. Exit codes unchanged; `resolve()` unchanged (B335).
Ruling: #1307 (lead's): `run_tests --task Tn --record` accepts `-- ARGS` (appended like any test run); `--record` without `--task` (the external result form) and `--wait` keep the refusal. The `next:` line after a record run repeats the pass-through as `-- <shlex.join(ARGS)>`.
Ruling: #1307 (lead's): `drop_references` drops every owned file below the recorded test file's sibling `__Snapshots__` folder whose directory path below it holds a segment equal to the test file's stem (`<stem>/…`, `<device>/<stem>/…`, `<stem>/<device>/…`), skipping a file whose path also holds a segment naming another test file beside it (`<seg><suffix>` exists there and is not being recorded). Central or custom snapshot folders stay untouched.
Ruling: #1307 (lead's, safe path): after a record run, a dropped reference whose folder got no file written by the run (no file in that folder with an mtime at or after the drop) is restored in the tree (`git checkout -- PATHS` there) before `sync_back`, so a run narrowed by `-- ARGS` or one destination never deletes another platform's or test's references; stderr `run_tests: record kept N dropped reference(s) in folders the run wrote nothing into: <folder>, ...` (first 3 folders).
Ruling: #1321 (lead's): the full-run destinations warning is skipped when test-cmd.json names a language other than `swift` (and not empty or `unknown`), there are no destinations, and the command has no `xcodebuild` word, no `swift test`, no `maxapp test` and no `maxapp remote`.
Ruling: B396 also edits tests/scripts/test_testcmd_propose_570.py only if its exact proposal dicts change (no open batch lists it).
Ruling: accept predicted 20.2 min - T1→T4 and T3→T5 share one file each and the docs wait for the code they describe - a few minutes of wall time.

```mermaid
flowchart LR
  CFG[".superlite/test-cmd.json: test, test_file, check"] --> RES["testcmd.resolve: spec incl. check"]
  PROP["testcmd --propose / --write: check from package.json, pytest test_file"] --> CFG
  RES --> RUN["run_tests --full: tests, then check"]
  RUN --> PARSE["testcmd.parse_output: node --test blocks"]
  RUN --> SUM["summary, ledger, exit"]
  REC["run_tests --task Tn --record -- ARGS"] --> DROP["trees.drop_references: stem segment layouts"]
  DROP --> KEEP["restore dropped refs in folders the run did not write"] --> SYNC["trees.sync_back"]
```

## File structure

- `skills/subagent-driven-development/scripts/testcmd.py`: `check` in resolve and propose (T1); node --test parsing and the pytest `test_file` at `--write` (T4).
- `skills/subagent-driven-development/scripts/trees.py`: `drop_references` layouts (T2).
- `skills/subagent-driven-development/scripts/run_tests.py`: record pass-through, kept references, platform warning gate (T3); running `check` (T5).
- `docs/tools.md`, `docs/config.md`: appended rows and section (T6).

```mermaid
flowchart LR
  T1[testcmd check key]
  T2[trees drop layouts]
  T3[run_tests record args and warning]
  T4[testcmd node counts and pytest test_file]
  T5[run_tests runs check]
  T6[docs rows]
  %% taskgraph
  T1 --> T4
  T1 --> T5
  T3 --> T5
  T2 --> T6
  T4 --> T6
  T5 --> T6
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T3 run_tests record args kept references :t3, 0, 264s
  T5 run_tests runs check :t5, 264, 216s
  T6 docs rows :t6, 515, 184s
  section lane 2
  T1 testcmd check key :t1, 0, 249s
  T4 testcmd node counts and pytest test_f :t4, 249, 266s
  section lane 3
  T2 trees drop layouts :t2, 0, 198s
```

critical path: T1 → T4 → T6 (11.7 min) · peak width 3 · predicted build 11.7 min · predicted total ≈ 20.2 min (target ✗ 11.0)

## Test command

**Probe entry:** none (CLI scripts; every case is a named test in its task)
Review Focus: cli; state (which runs run check; record folders kept or dropped), deep (node block parsing, pytest word scan), error (check failure, timeout, non-string check).

### T1 testcmd check key · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/testcmd.py, tests/scripts/test_testcmd_check_1299.py, tests/scripts/test_testcmd_propose_570.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** testcmd.resolve(root, paths, notes) also returns key "check", e.g. `resolve(p)["check"] -> "npm run lint"` for a config `{"test": "npm test", "check": "npm run lint"}`, `-> ""` without the key · testcmd.propose_check(root: Path) -> str, e.g. scripts {typecheck, lint, test} -> "npm run typecheck && npm run lint"; scripts {ci, test} -> "npm run ci"; no package.json -> ""
**Review Focus:** `test_resolve_passes_check`; `test_resolve_ignores_non_string_check` (`"check": ["x"]` gives "" and one note naming "check"); `test_propose_check_typecheck_and_lint`; `test_propose_check_lint_only` ("npm run lint"); `test_propose_check_ci_fallback`; `test_propose_check_none` (scripts {test} -> ""); `test_propose_adds_check_to_node_config` (package.json scripts {test, lint} -> proposal config has "check": "npm run lint"); `test_write_writes_check` (`testcmd --write` in such a project writes "check").
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- resolve builds a fixed dict (testcmd.py:1558, the returns near 1567 and 1599): add `"check"` to every returned spec. Validate like other optional keys; the note goes to `notes` when given, else stderr, once.
- propose (testcmd.py:834) has several returns; add check once on every non-None result (read package.json with the existing `_pkg` helper, guard a non-dict). Update the module docstring key list (testcmd.py:9).
- Also run: tests/scripts/test_testcmd_propose_570.py tests/scripts/test_testcmd_remote_1147.py tests/scripts/test_testcmd_seed_638.py tests/scripts/test_root_defaults_1131.py

### T2 trees drop layouts · Complexity 3 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/trees.py, tests/scripts/test_trees_drop_layouts_1307.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** trees.drop_references(tree, tests, owns) -> list[str] (unchanged signature; sorted tree-relative paths), e.g. tests ["Tests/CardTests.swift"], owned files `Tests/__Snapshots__/CardTests/a.png`, `Tests/__Snapshots__/iPhone/CardTests/b.png`, `Tests/__Snapshots__/CardTests/macOS/c.png` -> all three dropped
**Review Focus:** in a git repo with `Tests/CardTests.swift` and `Tests/ListTests.swift`, recording `Tests/CardTests.swift` with Owns `Tests/**`: `test_drops_stem_folder` (`__Snapshots__/CardTests/a.png`); `test_drops_device_then_stem` (`__Snapshots__/iPhone/CardTests/b.png`); `test_drops_stem_then_device` (`__Snapshots__/CardTests/macOS/c.png`); `test_keeps_other_test_file_folder` (`__Snapshots__/ListTests/CardTests/d.png` kept, ListTests.swift exists and is not recorded); `test_drops_when_both_recorded` (same file dropped when tests holds both files); `test_keeps_unowned` (Owns `Tests/CardTests.swift` only: nothing dropped); `test_keeps_other_folder_same_stem` (`Other/__Snapshots__/CardTests/e.png` kept); `test_keeps_stem_in_file_name_only` (`__Snapshots__/iPhone/CardTests.png` kept: the stem must be a folder).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- trees.py:187 today scans `<test dir>/__Snapshots__/<stem>/` only; scan `<test dir>/__Snapshots__` recursively and apply the segment rule from the Design ruling. Update the comment at :187 and the module docstring (:28).
- Fixture style: tests/scripts/test_trees_sync_back_1176.py (`root`, `tree` via trees.prepare, `put`).
- Also run: tests/scripts/test_trees_sync_back_1176.py tests/scripts/test_run_tests_record_1176.py

### T3 run_tests record args, kept references, platform warning gate · Complexity 5 (O-1) · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_record_args_1307.py, tests/scripts/test_run_tests_platform_lang_1321.py
**Components:** 2
**LOC owned:** 160
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** run_tests.platform_warning_applies(spec: dict, command: str, dests: list) -> bool, e.g. ({"language": "shell"}, "bash run.sh", []) -> False; ({"language": "swift"}, "make test", []) -> True; ({"language": "unknown"}, "xcodebuild test -scheme X", []) -> True; ({"language": "shell"}, "maxapp test", []) -> True
**Review Focus:** `test_record_task_accepts_passthrough` (rec.py records sys.argv: `--task T1 --record --fast F -- --ios-only` exits 0 and the command got `--ios-only`); `test_record_external_refuses_passthrough` (`--record --passed 1 --command x -- -x` exits 2 with "pass-through args (after --) need a test run"); `test_record_background_forwards_passthrough`; `test_record_next_line_keeps_passthrough` (next: line ends `-- --ios-only`); `test_record_keeps_unwritten_folder` (base refs `__Snapshots__/CardTests/iOS/old.png` and `__Snapshots__/CardTests/macOS/m.png`; the run writes only `iOS/new.png`: root keeps `macOS/m.png`, loses `iOS/old.png`, gains `iOS/new.png`, stderr names the kept count 1); `test_record_drops_stale_in_written_folder`; `test_shell_language_no_platform_warning` (language shell, `bash run.sh`, Package.swift platforms iOS, macOS: no "Package.swift declares" on stderr, no summary warning); `test_swift_make_test_still_warns`; `test_unknown_language_xcodebuild_still_warns`; unit cases of `platform_warning_applies` from Produces.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Refusal at run_tests.py:1872: `if tail and ((a.record and not a.task) or a.wait_path is not None)`. Pass-through reaches the record run through run_other's `with_args` (:2438); --background already forwards the tail (:678). Update the module docstring and the `--record` help text where they state the refusal.
- Kept references: the drop happens at :3124-3127 (`dropped`); `record_finish` (:3227) calls `trees.sync_back` with `counted`. Remember the drop time and list (module global like `DROPPED`), and before sync_back restore with `trees.git(tree, "checkout", "--", *paths)` each dropped path whose parent folder has no file with mtime >= the drop time. `next:` line at :3242.
- Platform gate: the full-run branch at :2498 calls `platform_warning` only when `platform_warning_applies(spec, spec["command"], dests)`; use the existing words: run_tests `XCODEBUILD` (:1542), `testcmd.SWIFT_TEST_WORD`, `suite_stamp.maxapp_test`, `testcmd.is_remote_command`.
- Fixtures: tests/scripts/test_run_tests_record_1176.py (rec.py, setup, `rec` appends flags after *args, so call `run(RUN_TESTS, ..., "--record", "--", "--ios-only")` directly); tests/scripts/test_run_tests_maxapp_platforms_1076.py and test_run_tests_destinations_598.py for the warning.
- Also run: tests/scripts/test_run_tests_record_1176.py tests/scripts/test_run_tests_record.py tests/scripts/test_run_tests_env_args_598.py tests/scripts/test_run_tests_destinations_598.py tests/scripts/test_run_tests_maxapp_platforms_1076.py tests/regression/test_run_tests_record_exit_next_f_t2.py

### T4 testcmd node counts and pytest test_file · Complexity 5 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/testcmd.py, tests/scripts/test_testcmd_node_1301.py, tests/scripts/test_testcmd_write_pytest_1302.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** testcmd.pytest_test_file(test: str) -> str | None, e.g. "uv run pytest -q" -> "uv run pytest -q {files}"; "uv run --group dev python -m pytest -q -n 4 -p no:cacheprovider" -> that + " {files}"; "uv run pytest tests" -> None; "cd a && pytest" -> None; "npm test" -> None
**Review Focus:** node (fixtures below, exact): `test_spec_green` -> passed 1, failed 0, skipped 2; `test_tap_green_no_double_count` -> passed 1, failed 0, skipped 2; `test_spec_red_names` (rc 1) -> passed 1, failed 1, names ["breaks"]; `test_tap_red_names` -> passed 1, failed 1, names ["breaks"]; `test_two_blocks_sum` (SPEC_GREEN + SPEC_RED) -> passed 2, failed 1; `test_cancelled_counts_failed`; `test_zero_block_not_counted` (`ℹ tests 0` … all 0, rc 0 -> counted False); `test_tape_two_space_unchanged` (`# tests 3\n# pass  3` -> generic result as today); end-to-end `test_run_tests_counts_node_spec` (test-cmd.json `"test": "cat out.txt"` with SPEC_GREEN: summary passed 1, no "no tests ran"). pytest: `test_pytest_test_file_cases` (Produces examples plus "pytest -k 'a or b'" -> + " {files}", "pytest -- x" -> None, "pytest | tee o" -> None, "maxapp remote 'pytest'" -> None, "pytest {files}" -> None); `test_write_derives_test_file` (`--write --test 'uv run pytest -q'` writes test_file "uv run pytest -q {files}" and prints the derived line); `test_write_keeps_given_test_file`; `test_write_warns_when_paths_dropped` (`--write --test 'make test'` prints the WARNING line, exit 0, no test_file).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Fixtures (node v26.13.0, `ℹ` is U+2139 followed by one space): SPEC_GREEN = `✔ adds (0.26ms)`, `﹣ skipped one (0.04ms) # SKIP`, `✔ todo one (0.03ms) # TODO`, `ℹ tests 3`, `ℹ suites 0`, `ℹ pass 1`, `ℹ fail 0`, `ℹ cancelled 0`, `ℹ skipped 1`, `ℹ todo 1`, `ℹ duration_ms 83.651917`. TAP_GREEN = `TAP version 13`, `# Subtest: adds`, `ok 1 - adds`, `  ---`, `  duration_ms: 0.26`, `  ...`, `ok 2 - skipped one # SKIP`, `ok 3 - todo one # TODO`, `1..3`, `# tests 3`, `# suites 0`, `# pass 1`, `# fail 0`, `# cancelled 0`, `# skipped 1`, `# todo 1`, `# duration_ms 86.51`. SPEC_RED = `✔ adds (0.27ms)`, `✖ breaks (0.90ms)`, `ℹ tests 2`, `ℹ suites 0`, `ℹ pass 1`, `ℹ fail 1`, `ℹ cancelled 0`, `ℹ skipped 0`, `ℹ todo 0`, `ℹ duration_ms 94.6`, ``, `✖ failing tests:`, ``, `test at r.test.mjs:4:1`, `✖ breaks (0.90ms)`, `  AssertionError [ERR_ASSERTION]: 1 == 2`. TAP_RED = `ok 1 - adds`, `not ok 2 - breaks`, `  ---`, `  error: '1 == 2'`, `  ...`, `1..2`, `# tests 2`, `# suites 0`, `# pass 1`, `# fail 1`, `# cancelled 0`, `# skipped 0`, `# todo 0`, `# duration_ms 91.6`.
- Node: add `_parse_node(lines, rc)` returning `_parse_unittest`'s tuple shape or None, wired after `_parse_unittest` in parse_output (testcmd.py:1955). A block replaces the generic branch.
- pytest test_file: in main's `--write` path (testcmd.py:2031-2041), after `remote_test_file`; derive only when `--test` is given and no test_file is set; the WARNING check runs for every `--write`. Messages exactly as in the Design ruling. Words via `shlex.shlex(..., posix=True, punctuation_chars=True)` like run_tests.is_pytest_command (:1313).
- Also run: tests/scripts/test_testcmd_unittest_1092.py tests/scripts/test_testcmd_counts_481.py tests/scripts/test_testcmd_remote_1147.py tests/scripts/test_testcmd_propose_570.py tests/scripts/test_testcmd_seed_638.py

### T5 run_tests runs check · Complexity 5 (O-1) · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_check_1299.py
**Components:** 1
**LOC owned:** 130
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Consumes:** testcmd.resolve(root, paths, notes) also returns key "check" (T1)
**Produces:** run_tests.run_check(a, spec: dict, cwd, env: dict, gate, counts: dict, failures: list) -> str, e.g. check "true" -> counts unchanged, returns its output, summary check {"command": "true", "exit": 0}; check "echo Found 2 errors; exit 2" -> counts["failed"] += 1, failures gains ("-", 0, "check failed (exit 2) from `echo Found 2 errors; exit 2`: Found 2 errors")
**Review Focus:** with test-cmd.json `{"language": "shell", "test": "echo 1 passed", "check": C}`: `test_full_green_check_green` (exit 0, summary check.exit 0); `test_full_green_check_red` (C = `echo Found 2 errors; exit 2`: exit 1, failed 1, failure text as Produces, summary check.exit 2, ledger line red); `test_full_red_tests_still_run_check` (test `echo 1 failed; exit 1`: check runs, failed 2); `test_fast_skips_check` (`--fast x` with a test_file: no check key); `test_task_skips_check`; `test_no_check_key_no_summary_key`; `test_check_timeout_is_red` (LimitHit: failure text holds "timed out"); `test_check_output_in_log` (output log holds `--- check: C`); `test_background_wait_red_on_check`; `test_stamp_hit_still_runs_check` (fake green maxapp test stamp, C red: exit 1); `test_red_check_skips_unit_stamp`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Call sites, each right before its `finish_run`: run_other (:2681 area, reuse its `env`, run folder and `gate`; apply `with_derived_data` when the setup gets it), the built-in pytest path (:3224), the stamp-hit path (`stamp_hit` :1637, which calls finish_run before any tree or setup: run in the run folder from `run_folder`, child env + spec env + `a.cli_env`). The gate for when check runs is in the Design ruling.
- Run it like setup (`gate.run(cmd, limit=a.limit, shell=True, env=env, cwd=...)`) but read the returncode; catch LimitHit. Add the summary key the way STAMP/WARNING globals are reset (:1876) and written (write_summary :1098). Do not set `error=`. Append the check text to the output saved by `save_output` (:517) with one call.
- Fixtures: tests/scripts/test_run_tests_stamp_639.py (stamp), test_run_tests_summary.py, test_run_tests_unit_stamp.py.
- Also run: tests/scripts/test_run_tests_summary.py tests/scripts/test_run_tests_stamp_639.py tests/scripts/test_run_tests_unit_stamp.py tests/scripts/test_run_tests_exit_paths.py tests/scripts/test_run_tests_wait_line.py tests/scripts/test_run_tests_record_args_1307.py

### T6 docs rows · Complexity 1 (O-1) · Est. context 25k
**Owns:** docs/tools.md, docs/config.md
**Components:** 1
**LOC owned:** 40
**Tests:** fast cmd=grep -qF 'check (#1299) |' docs/tools.md && grep -qF 'node --test counts (#1301) |' docs/tools.md && grep -qF 'pytest test_file (#1302) |' docs/tools.md && grep -qF 'args and layouts (#1307, #1321) |' docs/tools.md && grep -qF '## Test command check' docs/config.md && git diff --numstat HEAD -- docs/tools.md docs/config.md | awk '$2 != 0 {exit 1}'
**Model:** haiku
**Kind:** mechanical
**Review Focus:** docs/tools.md holds each of the five rows below verbatim, directly after the row starting ``| `run_tests` remote {junit} (#1169) |``, in this order; docs/config.md ends with the section below verbatim; the diff of both files adds lines only (the cmd= check fails on any removed line).
**Steps:** 1 run the cmd= check: FAIL, 2 insert the lines, 3 run: PASS
**Notes:**
- Rows to insert in docs/tools.md (each one line):
- ``| `run_tests` check (#1299) | A full run of the whole tree (no `--task`, `--fast`, plan `cmd=`, `--record` or `--mutate`) runs test-cmd.json's `check` command after the tests, green or red, in the test command's folder and env, also when a green `maxapp test` stamp answers the tests; a non-zero exit or a timeout adds the failure ``check failed (exit N) from `CMD`: <last output line>`` and one failed test, and the summary gains `check` (`command`, `exit`, `seconds`). |``
- ``| `testcmd` check (#1299) | `testcmd --propose` and `--write` add `check` when the root package.json has `typecheck` and/or `lint` scripts (`npm run typecheck && npm run lint`), else a `ci` script (`npm run ci`); a non-string `check` is ignored with a note. |``
- ``| `run_tests` node --test counts (#1301) | The node test runner's summary block (`ℹ` spec or `#` TAP lines `tests`, `pass`, `fail`, `cancelled`, `skipped`, `todo`) gives passed, failed (fail + cancelled) and skipped (skipped + todo), summed over chained runs; red names come from `not ok N - NAME` and `✖ NAME (…ms)`. |``
- ``| `testcmd --write` pytest test_file (#1302) | `--write --test CMD` with a plain pytest command (no shell operators, no path after pytest) writes `test_file` `CMD {files}`; a written config whose `--fast` would still drop its paths prints `testcmd: WARNING: "test" has no {files} and no "test_file", ...`. |``
- ``| `run_tests --task Tn --record` args and layouts (#1307, #1321) | `-- ARGS` pass through to a `--task Tn --record` run (the external `--record` form still refuses them); the record run drops owned references below the test file's `__Snapshots__` in any folder named after its stem (`<stem>/…`, `<device>/<stem>/…`) and restores, instead of deleting, a dropped reference in a folder the run wrote nothing into. A full run's destinations warning is skipped for a non-`swift` language whose command runs no `xcodebuild`, `swift test` or `maxapp`. |``
- Section to append at the end of docs/config.md (after one blank line):
- `## Test command check`
- (blank line)
- ```.superlite/test-cmd.json` may set `"check": "<command>"` (typecheck, lint): `sl run_tests --full` runs it after the tests and a non-zero exit makes the run red (#1299). `sl testcmd --propose` fills it from package.json scripts `typecheck`, `lint` or `ci`.``
- Verify: `sl run_tests --task T6` runs the cmd= check; then `sl run_tests --fast tests/scripts/test_run_tests_record_1176.py tests/scripts/test_docs_run_tests_1200.py tests/scripts/test_doc_contract.py --task T6`.

## Self-review

- Coverage: #1299 resolve/propose (T1), run (T5), docs (T6); #1301 (T4); #1302 (T4); #1307 args and kept refs (T3), layouts (T2); #1321 (T3).
- Edges: T1→T4 and T3→T5 share a file; T1→T5 runs resolve's check; T6 waits for the code it documents.
