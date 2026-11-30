# B358: run_tests gate pass-through stays full, fleet wait reads record runs, tree runs keep snapshot images, exit-4 docs (#1197, #1199, #1200, #1203)

**Goal:** `sl run_tests --full -- --cov=pkg --cov-fail-under=90` counts as the full run (#1199); `fleet wait --tests` judges a `run_tests --task Tn --record` summary as `run_tests --wait` does (#1197); a tree run writes failed-snapshot images to `<tree>/.build/snapshot-artifacts` and a red run names that folder (#1203); docs/tools.md's run_tests row names the pytest exit 4 usage error (#1200).
**Architecture:** run_tests.py gains a pure `selects_tests(args)` that every "is this run narrowed" check uses instead of "any pass-through", plus three pure snapshot-artifact helpers and a module global `ARTIFACTS` that `write_summary` turns into a summary key; fleet_io.test_result branches on mode `record` and prints the record and image lines; docs/tools.md gets the four clauses.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issues #1197, #1199, #1200, #1203 (their Expected sections are quoted in Global constraints).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/run_tests.py, skills/subagent-driven-development/scripts/fleet_io.py, docs/tools.md, tests/scripts/test_docs_b16.py (its RT_ADD pin), tests/scripts/test_run_tests_env_args_598.py (its `-x` narrowing pin, T3), new test files named in the tasks. No other file.
- #1199 expected: "pass-through options that only add gates or warnings and do not narrow the selection (`--cov*`, `--maxfail`, `-x`, `-W`, `-p`) keep a `--full` run full; options that select tests (paths, `-k`, `-m`, node ids) still narrow it."
- Gate words (#1199): flags `-x`, `--exitfirst`, `--no-cov`, `--no-cov-on-fail` and any word starting `--cov` (`--cov`, `--cov=V`, `--cov-NAME`, `--cov-NAME=V`); value options that take the next word unless glued with `=`: `--cov-report`, `--cov-fail-under`, `--cov-config`, `--cov-context`, `--maxfail`, `--pythonwarnings`, `-W`, `-p`; glued short forms `-WV` and `-pV`; a bare `--cov` takes the next word as its value when that word does not start with `-` (pytest-cov's optional value, as pytest's argparse reads it). Every other word selects tests.
- #1197 expected: "for mode `record`, `fleet wait` reports GREEN when the run copied or removed a reference, RED otherwise or on `error`, and prints the same reference lines as `run_tests --wait`."
- #1203 expected: "a tree run writes failed-snapshot images to `<tree>/.build/snapshot-artifacts`, and a red run's summary or stderr names that folder when it holds files"; set `SNAPSHOT_ARTIFACTS` and `TEST_RUNNER_SNAPSHOT_ARTIFACTS`; one line on a red run and in `fleet wait --tests` output.
- Summary key contract (#1203, written by T3, read by T2): `"snapshot_artifacts": {"path": "<absolute folder>", "files": <int, at least 1>}`, present only when the tree run's folder holds at least one regular file when the summary is written.
- Image line texts: run_tests (stderr) `run_tests: failed-snapshot images: <path> (<N> file)` for N == 1, `(<N> files)` otherwise; fleet wait (stdout) `tests <summary path> snapshot images: <path> (<N> file|files)`, same plural rule.
- #1200 expected clause (inserted after the `test path not found` clause of the run_tests row): `a pytest exit 4 (a path, node id or option pytest cannot use) is a usage error (exit 2, `pytest usage error (exit 4): <pytest's ERROR: line> (cwd C)`, no incident; #1173);`
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b358-run-tests-record-coverage-snapshots/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: fleet wait's record verdict is `run_tests.record_green(refs)`, the one `run_tests --wait` uses, so both always agree: a record run that copied or removed a file is GREEN whatever its `error`; one with nothing copied or removed, or no `references`, is RED (lead's ruling, #1197).
Ruling: a `--full` run with gate-only pass-through words still runs them but never takes a green maxapp test stamp's result (`stamp_hit`): the stamped run did not check those gates (lead's ruling, #1199).
Ruling: a bare `--cov` takes the next non-dash word as its value, as pytest's argparse does, so `--cov src` keeps a run full (lead's ruling, #1199).
Ruling: run_tests empties and recreates `<tree>/.build/snapshot-artifacts` before each tree run (task, worker or mutation tree), so a red run's folder holds only that run's images; a test-cmd.json `env` entry or `--env` for either key wins, and then the folder named is still superlite's own (lead's ruling, #1203).
Ruling: a `--task Tn --record` run prints no image line (it is no test verdict); fleet wait and `run_tests --wait` print the image line only for a red result (lead's ruling, #1203).
Ruling: the #1200 clause backticks the error text as the neighbouring `test path not found` clause does (lead's ruling).
Ruling: docs/fleet.md (B359's) gets no `fleet wait --tests` record or image sentence here; fleet_io.py's module docstring carries it and notes.md names the follow-up (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  ARGS["-- ARGS"] --> SEL["selects_tests(args)"]
  SEL -- "False: gate words only" --> FULL["label full: lock, unit stamp, no maxapp stamp hit"]
  SEL -- "True" --> FAST["label fast (narrowed)"]
  TREE["tree run (home)"] --> ENV["SNAPSHOT_ARTIFACTS, TEST_RUNNER_SNAPSHOT_ARTIFACTS = home/.build/snapshot-artifacts"]
  ENV --> SUM["write_summary: snapshot_artifacts {path, files}"]
  SUM --> FG["red foreground run: stderr image line"]
  SUM --> WT["run_tests --wait red: image line"]
  SUM --> FW["fleet_io.test_result: RED image line"]
  REC["summary mode record"] --> FW
```

## File structure

- skills/subagent-driven-development/scripts/run_tests.py: `selects_tests` and its users (T1); snapshot artifact helpers, env, summary key, image lines (T3).
- skills/subagent-driven-development/scripts/fleet_io.py: `test_result` record verdict, record lines, image line, module docstring (T2).
- docs/tools.md, tests/scripts/test_docs_b16.py: the four doc clauses and the RT_ADD pin (T4).
- tests/scripts/test_run_tests_gate_args_1199.py (T1), tests/scripts/test_fleet_wait_tests_record_1197.py (T2), tests/scripts/test_run_tests_snapshot_artifacts_1203.py (T3), tests/scripts/test_docs_run_tests_1200.py (T4): new tests.

## Task graph

```mermaid
flowchart LR
  T1[gate pass-through keeps full]
  T2[fleet wait reads record runs]
  T3[tree runs keep snapshot images]
  T4[run_tests docs clauses]
  %% taskgraph
  T1 --> T3
  T1 --> T4
  T3 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 gate pass-through keeps full :t1, 0, 202s
  T3 tree runs keep snapshot images :t3, 202, 211s
  T4 run_tests docs clauses :t4, 413, 177s
  section lane 2
  T2 fleet wait reads record runs :t2, 0, 196s
```

critical path: T1 → T3 → T4 (9.8 min) · peak width 2 · predicted build 9.8 min · predicted total ≈ 18.3 min

## run_tests

**Probe entry:** `sl run_tests --full -- --maxfail=3` and `sl run_tests --fast PATHS --task Tn` in a tmp project with an isolated (`"isolate": true`) shell stack.

### T1 gate pass-through keeps full · Complexity 3 (O-1) · Est. context 34k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_gate_args_1199.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (1 component, about 110 LOC, fast tests)
**Consumes:** none
**Produces:** run_tests.selects_tests(args: list[str]) -> bool
e.g. selects_tests(["--cov=pkg", "--cov-fail-under=90"]) -> False
e.g. selects_tests(["--cov", "src", "--cov-report", "term-missing", "-x", "--maxfail", "3", "-W", "error", "-p", "no:randomly"]) -> False
e.g. selects_tests(["--cov=pkg", "tests/test_a.py::test_x"]) -> True
**Review Focus:** `test_gate_words_do_not_select`; `test_selecting_words_select`; `test_full_run_with_gate_args_is_full`: summary mode `full`; `test_full_run_with_k_is_fast`: summary mode `fast`; `test_gate_args_skip_stamp_hit`
**Test code (contracts):**
- `test_gate_words_do_not_select`: False for `[]`, `["--cov=pkg", "--cov-fail-under=90"]`, `["--cov", "src", "--cov-report", "term-missing", "-x", "--maxfail", "3", "-W", "error", "-p", "no:randomly"]`, `["--exitfirst", "--maxfail=2", "-Werror", "-pno:randomly", "--no-cov-on-fail", "--cov-branch", "--pythonwarnings=ignore", "--no-cov"]`, `["--cov"]`.
- `test_selecting_words_select`: True for `["tests/test_a.py"]`, `["-k", "slow"]`, `["-m", "not slow"]`, `["--cov=pkg", "tests/test_a.py::test_x"]`, `["--lf"]`, `["--maxfail", "3", "tests"]`, `["--deselect", "tests/a.py::t"]`.
- `test_narrowed_uses_selects_tests`: `narrowed(Namespace(fast=None, affected=False, marker=None, passthrough=["--maxfail=1"]))` is False; with `passthrough=["-k", "x"]` True.
- `test_full_run_with_gate_args_is_full`: a tmp project (as test_run_tests_env_args_598.py builds one) run `run_tests --full -- --maxfail=3`: exit 0, `.superlite/test-summary.json` mode `full`, ledger line starts `- tests full`.
- `test_full_run_with_k_is_fast`: the same project, `run_tests --full -- -k test_ok`: summary mode `fast`.
- `test_background_pointer_mode_full`: `run_tests --full --background -- --cov-fail-under=0` writes a pointer whose `mode` is `full` (wait for it with `--wait`).
- `test_gate_args_skip_stamp_hit`: in-process `run_tests.main([...,"--full","--","--maxfail=1"])` on a non-Python spec with `run_tests.stamp_hit` monkeypatched to record calls: no call; without pass-through words it is called once.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `narrowed(a)` becomes `bool(a.fast or a.affected or a.marker or selects_tests(getattr(a, "passthrough", None) or []))`. Replace the three other `getattr(a, "passthrough", None)` narrowing checks (the `--affected` full-trigger branch, `run()`'s `label = ...` line, the `whole = ...` dropped-run line) with `selects_tests(getattr(a, "passthrough", None) or [])`; `start_background`, `run_other`'s `with_args` and the pytest `cmd` keep passing every word. Add `and not getattr(a, "passthrough", None)` to the `stamp_hit` condition in `run()`. Update the `narrowed` comment and any module docstring sentence saying pass-through args narrow a run.

### T3 tree runs keep snapshot images · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_snapshot_artifacts_1203.py, tests/scripts/test_run_tests_env_args_598.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (1 component, about 140 LOC, fast tests)
**Consumes:** none
**Produces:** run_tests.snapshot_artifacts_path(home) -> Path · run_tests.snapshot_artifacts(folder) -> dict | None · run_tests.artifacts_line(data: dict) -> str | None
e.g. snapshot_artifacts_path(Path("/t")) -> Path("/t/.build/snapshot-artifacts")
e.g. snapshot_artifacts(folder holding a.png and sub/b.png) -> {"path": str(folder), "files": 2}; empty or missing folder -> None
e.g. artifacts_line({"snapshot_artifacts": {"path": "/t/.build/snapshot-artifacts", "files": 1}}) -> "run_tests: failed-snapshot images: /t/.build/snapshot-artifacts (1 file)"
**Review Focus:** `test_red_tree_run_names_images`; `test_tree_run_empties_old_images`; `test_green_tree_run_prints_no_image_line`; `test_wait_names_images_on_red`; `test_test_cmd_env_wins`
**Test code (contracts):**
- `test_artifacts_path`, `test_snapshot_artifacts_counts_files`, `test_artifacts_line`: the three e.g. lines above, plus `artifacts_line({})` is None and `files: 3` reads `(3 files)`.
- `test_red_tree_run_names_images`: an isolated shell stack (as test_run_tests_record_1176.py's `setup` builds one) whose command writes `$SNAPSHOT_ARTIFACTS/A/x.png`, checks `$TEST_RUNNER_SNAPSHOT_ARTIFACTS` equals it, and fails one test; `run_tests --fast PATH --task T1 --plan P`: exit 1, stderr holds `run_tests: failed-snapshot images: <tree>/.build/snapshot-artifacts (1 file)`, summary `snapshot_artifacts` == `{"path": "<tree>/.build/snapshot-artifacts", "files": 1}`.
- `test_tree_run_empties_old_images`: a stale `<tree>/.build/snapshot-artifacts/old.png` placed before a second run is gone after it.
- `test_green_tree_run_prints_no_image_line`: the command writes an image and passes: exit 0, no `failed-snapshot images` on stderr.
- `test_test_cmd_env_wins`: test-cmd.json `env` `{"SNAPSHOT_ARTIFACTS": "<tmp>/elsewhere"}`: the command sees `<tmp>/elsewhere`.
- `test_wait_names_images_on_red`: a hand-written finished summary (mode `fast`, failed 1, the key) given to `run_tests --wait PATH`: exit 1, stderr holds the image line; with failed 0 and passed 1 no line.
- `test_record_run_prints_no_image_line`: `--task T1 --record` whose command writes an image: no image line.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Add module global `ARTIFACTS = None` beside `TESTED`, reset in `main` with it. In `run()`'s `if home:` block: `folder = snapshot_artifacts_path(home)`, `shutil.rmtree(folder, ignore_errors=True)`, `folder.mkdir(parents=True, exist_ok=True)`, `ARTIFACTS = folder`, and put `"SNAPSHOT_ARTIFACTS": str(folder), "TEST_RUNNER_SNAPSHOT_ARTIFACTS": str(folder)` before `**(spec.get("env") or {})` in the same `env` dict as `SUPERLITE_DERIVED_DATA_PATH`. `write_summary` adds `data["snapshot_artifacts"] = snapshot_artifacts(ARTIFACTS)` when that is not None. After the tree run's `tail` line, when `rc != 0` and not `RECORDING`, print `artifacts_line(summary)` to stderr when it is not None. `wait_background` prints it after `summary_line` when the final verdict is not green and the mode is not `record`. Module docstring: one sentence after the `SUPERLITE_DERIVED_DATA_PATH` one (#1203). T1 left `test_run_tests_env_args_598.py::test_passthrough_makes_run_fast` red (`--full -- -x` is a full run since #1199): change its pass-through to `"-k", "x"` so it still pins a narrowing word.

## fleet_io

**Probe entry:** `sl fleet wait --tests <summary>` on a hand-written record summary.

### T2 fleet wait reads record runs · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_wait_tests_record_1197.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 90 LOC, fast tests)
**Consumes:** none
**Produces:** fleet_io.test_result(path) -> dict | None
e.g. test_result(record summary with references.copied ["a.png"]) -> {"id": "tests", "status": "GREEN", ...}
**Review Focus:** `test_record_copied_is_green`; `test_record_nothing_is_red`; `test_red_run_names_snapshot_images`
**Test code (contracts):** each test writes a finished summary file (the way `run_tests.read_summary` accepts one) and calls `fleet_io.test_result(path)` with capsys.
- `test_record_copied_is_green`: `{"mode": "record", "passed": 0, "failed": 3, "skipped": 0, "references": {"copied": ["Tests/__Snapshots__/A/a.png"], "removed": [], "not_copied": []}}` -> status `GREEN`; stdout holds `run_tests: record: copied 1, removed 0, not copied 0` and `run_tests:   copied: Tests/__Snapshots__/A/a.png`; `wave_failure(result)` is False.
- `test_record_removed_is_green`: removed `["Tests/__Snapshots__/A/b.png"]` only -> `GREEN`.
- `test_record_nothing_is_red`: all three lists empty, `"error": "record: nothing recorded"` -> `RED`, stdout holds `run_tests: record: copied 0, removed 0, not copied 0`.
- `test_record_without_references_is_red`: no `references` key -> `RED`, no KeyError.
- `test_red_run_names_snapshot_images`: mode `fast`, failed 1, passed 2, `"snapshot_artifacts": {"path": "/x/.build/snapshot-artifacts", "files": 2}` -> `RED`; stdout holds `tests <path> snapshot images: /x/.build/snapshot-artifacts (2 files)`.
- `test_green_run_names_no_images`: passed 1 with the key -> `GREEN`, no `snapshot images` line.
- `test_plain_run_unchanged`: mode `fast`, failed 1 -> `RED`, stdout's first line `tests <path> RED <summary_line>` as today.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** For mode `record`: `refs = {"copied": [], "removed": [], "not_copied": [], **(data.get("references") or {})}`, status from `run_tests.record_green(refs)`, then print each `run_tests.record_lines(refs)` line after the `tests ...` line. Any RED result whose summary has `snapshot_artifacts` prints the image line after it (record runs never carry the key from T3, but read it the same way). Update the module docstring's `--tests PATH` sentence: a record run is GREEN when it copied or removed a file; a RED run names its snapshot images.

## docs

**Probe entry:** none (docs only; the docs tests read docs/tools.md).

### T4 run_tests docs clauses · Complexity 1 (O-1) · Est. context 26k
**Owns:** docs/tools.md, tests/scripts/test_docs_b16.py, tests/scripts/test_docs_run_tests_1200.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 50 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** `test_exit_4_clause_follows_missing_path_clause`
**Test code (contracts):** new tests/scripts/test_docs_run_tests_1200.py reads the `| \`run_tests\` |` row (line 31) and the `| \`run_tests --task Tn --record\` (#1176) |` row:
- `test_exit_4_clause_follows_missing_path_clause`: the run_tests row holds `no incident); a pytest exit 4 (a path, node id or option pytest cannot use) is a usage error (exit 2, \`pytest usage error (exit 4): <pytest's ERROR: line> (cwd C)\`, no incident; #1173); a non-Python run`.
- `test_gate_args_clause`: the run_tests row holds `gate options alone` and `#1199` and no longer holds `makes the run a narrowed fast run)`.
- `test_artifacts_clause`: the run_tests row holds `<tree>/.build/snapshot-artifacts` and `#1203`.
- `test_record_row_names_fleet_wait`: the record row holds `fleet wait --tests` and `#1197`.
- `test_rows_stay_one_line`: both rows end with ` |`.
**Steps:** 1 edit tests/scripts/test_docs_b16.py RT_ADD (insert the #1200 clause after `no incident);`) and write the new tests, 2 run: FAIL, 3 edit docs/tools.md, 4 run both test files: PASS
**Notes:** Four edits in docs/tools.md, nothing else. (a) In the run_tests row after `a missing pytest \`--fast\` path is a usage error (exit 2, \`test path not found: P (cwd C, root R)\`, no incident);` insert ` a pytest exit 4 (a path, node id or option pytest cannot use) is a usage error (exit 2, \`pytest usage error (exit 4): <pytest's ERROR: line> (cwd C)\`, no incident; #1173);`. (b) Replace `(after a bare \`--\`; makes the run a narrowed fast run)` with `(after a bare \`--\`; words that select tests (a path, a node id, \`-k\`, \`-m\`, any option outside the gate list) make the run a narrowed fast run, while gate options alone (\`--cov\`, \`--cov-*\`, \`--no-cov\`, \`--no-cov-on-fail\`, \`--maxfail\`, \`-x\`/\`--exitfirst\`, \`-W\`/\`--pythonwarnings\`, \`-p\`, with their values) keep a \`--full\` run full, with the full-run gate and the unit stamp, though a green maxapp test stamp never answers it; #1199)`, and `unless \`-m\`, pass-through arguments or an honoured marker narrow it (#714)` with `unless \`-m\`, test-selecting pass-through arguments or an honoured marker narrow it (#714)`. (c) After `A tree run exports SUPERLITE_DERIVED_DATA_PATH=<tree>/.build/DerivedData to its setup and command (a test-cmd.json env entry wins);` insert ` it also sets SNAPSHOT_ARTIFACTS and TEST_RUNNER_SNAPSHOT_ARTIFACTS to <tree>/.build/snapshot-artifacts, emptied before the run (a test-cmd.json env entry wins), and a red run whose folder then holds files names it: summary \`snapshot_artifacts\` {path, files}, stderr \`run_tests: failed-snapshot images: <dir> (N files)\` (also from \`run_tests --wait\`; a record run prints none) and \`fleet wait --tests\` \`tests <summary> snapshot images: <dir> (N files)\` (#1203);`. (d) At the end of the record row's description cell (before its final ` |`) add ` \`fleet wait --tests\` judges a record summary the same way (GREEN when it copied or removed a file, else RED) and prints the same \`run_tests: record: ...\` lines (#1197).`

## Review Focus

- run_tests (CLI, numeric/state): T1 `test_full_run_with_gate_args_is_full`, `test_gate_args_skip_stamp_hit`; T3 `test_red_tree_run_names_images`, `test_tree_run_empties_old_images`, `test_wait_names_images_on_red`.
- fleet_io (CLI): T2 `test_record_copied_is_green`, `test_record_nothing_is_red`, `test_red_run_names_snapshot_images`.
- docs: T4 `test_exit_4_clause_follows_missing_path_clause`.

## Running-app checks

None: CLI tools; no UI, widget, extension or browser target.

## Self-review

Every issue maps to a task (#1199 T1+T4, #1197 T2+T4, #1203 T3+T2+T4, #1200 T4); T1 and T3 share run_tests.py and run in order; T2 reads T3's summary key through the Global constraints contract, so it needs no edge.
