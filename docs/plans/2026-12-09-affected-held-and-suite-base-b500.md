# B500: --affected drops picks a task tree keeps at base; the suite-time base survives squash merges (#1555, #1554)

**Goal:** (1) `run_tests --affected` in an isolated task or worker tree never hands the runner a test file the tree keeps at base: it drops such picks, names them, and exits 2 when nothing runnable remains (#1555); (2) a later batch's green `--full` run finds a suite-time base on main without an extra suite run: the lead's bump carries its tested row to the bump commit, and the base lookup matches an ancestor by its tree as well as by its commit (#1554).
**Architecture:** run_tests.py computes the held map for an `--affected` selection before the runner command is resolved and reuses it for the tree; suite_time.py gains a tree match in `base_row` and a `carry` function; run_tests.py records each row's tree and reads ancestors with their trees in one `git log`; backlog_ship.py `_bump` calls `suite_time.carry` after the bump commit.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** docs/plans/2026-12-09-affected-held-and-suite-base-b500.md (this file, section Design); issues #1555, #1554.
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Edges:** hard

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/run_tests.py, skills/subagent-driven-development/scripts/suite_time.py, skills/subagent-driven-development/scripts/backlog_ship.py, docs/tools.md, and new test files under tests/scripts/. Never edit any other file; other batches hold them.
- Every new or changed code line in skills/subagent-driven-development/scripts/*.py keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Existing tests stay green unchanged, in particular tests/scripts/test_run_tests_affected_847.py, test_testcmd_affected_847.py, test_docs_affected_847.py, test_run_tests_tree_siblings_1179.py, test_run_tests_fast_tree_siblings.py, test_run_tests_tree_busy_785.py, test_run_tests_other_checkout_1508.py, test_suite_time_1509.py, test_run_tests_suite_time_1509.py, and every tests/scripts/test_backlog_ship*.py and test_docs_*tools*.py file.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b500-run-tests-full-base-affected/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

**#1555 (cause):** `run()` turns an `--affected` selection into `paths` (`run_affected`), resolves the runner command with them (`fast_spec(paths)`), and only then, in the isolated-tree block, computes `fast_overlay` / `worker_overlay` with `asked = []`. A selected test file that a sibling owns (B40), that a busy worker's brief names (B214), or that is a running sibling's new file (B480) is kept at base in the tree, but the command still names it: the runner gets a path the tree lacks (new file) or a filter for tests the tree's copy lacks.
**Fix:** when the paths come from an `--affected` selection (not a whole-suite trigger, no **Tests:** cmd=) and the run tests in an isolated task or worker tree (non-python spec with isolate, key = the task or the worker tree), compute the held map before the command is resolved and drop every selected path that is a key of it. The tree block reuses that same overlay and held map, so `fast_overlay` / `worker_overlay` runs once per run. Caller-named `--fast` paths keep today's rules.
- stderr, after the existing `--affected: N changed, M selected` line: `run_tests: --affected: kept at base in <key>'s tree, not run: <path> (of unfinished T3), <path> (of busy W2)`; at most 10 paths, then ` (+N more)`.
- summary: the `affected` key gains `held` ({path: owner list as the held map gives it}) only when a pick was dropped; `selected` keeps the selection as made.
- nothing left: exit 2 through `usage_error`, reason `--affected: every selected test file is kept at base in <key>'s tree: <paths with owners>; ` plus `if <task> needs one, rerun with --also F` for a task run, else `they stay at base while their task or worker is busy; rerun after it commits`.
- python built-in runner, no tree, a whole-suite trigger, `--files` with no tree: unchanged.

**#1554 (cause):** `suite_time.base_row` matches only an ancestor's commit sha. Main's commits are squash merges, so a lead's tested commit is never an ancestor of a later base, and only a plain full run on a clean main checkout leaves a row a later base finds.
**Fix:** a squash merge's tree equals the PR head's tree (checked: PRs 1627, 1630 and 1635), and the PR head is the lead's bump commit, whose parent is the tested commit. So: (a) every recorded row also holds `"tree"` (the tested HEAD's tree); (b) after `bump` commits the version, `_bump` copies the newest row of the same repo and host whose commit or tree is the pre-bump HEAD's onto the bump commit (`suite_time.carry`), with the bump commit's tree; (c) `base_row` matches each ancestor by commit first, then by tree, so main's squash commit finds the carried row. No extra suite run.

Ruling: [scope] #1554: main's loop runs no extra full suite per main commit, as the issue proposed; the lead's bump carries its tested full run's row to the bump commit and the base lookup matches ancestors by tree, since a squash commit keeps the PR head's tree; this costs no suite run (lead's ruling).
Ruling: #1555: `selected` keeps the selection as made and a new `held` key names the dropped picks; a run with every pick held exits 2 with no incident, like the other `--affected` usage errors (lead's ruling).
Ruling: a carry happens only at `_bump`, only when the pre-bump HEAD's commit or tree has a row and the bump commit changes only `.version-bump.json` files; one row per command is carried. A sync that changed not-code paths after the full run, and a parked batch shipped from main through `_second_bump`, leave no carried row: the next base falls back to the nearest recorded ancestor (lead's ruling, plan pass astra-2, astra-3, astra-7, sol-2 to sol-5, sol-7).
Ruling: sequential - T1 and T2 both edit run_tests.py; T2 waits for T1's commit (lead's ruling).

```mermaid
flowchart LR
  RA[run_affected selection] --> HM[held map of the task or worker tree]
  HM -->|drop held picks| FS[fast_spec: command with paths]
  HM -->|same overlay| TR[isolated tree]
  FR[green plain --full] -->|row with commit and tree| SJ["SUPERLITE_HOME/suite-times.jsonl"]
  BU[backlog_ship _bump] -->|carry row to bump commit| SJ
  SJ -->|base_row: commit, then tree| CMP[suite time compare]
```

## File structure

- skills/subagent-driven-development/scripts/run_tests.py: `--affected` held drop (T1); row tree and ancestor trees in `suite_time_check` (T2).
- skills/subagent-driven-development/scripts/suite_time.py: tree match in `base_row`, new `carry` (T2).
- skills/subagent-driven-development/scripts/backlog_ship.py: `_bump` carries the tested row (T2).
- docs/tools.md: run_tests `--affected` row (T1) and the `run_tests --full` suite time row (T2).
- tests/scripts/test_run_tests_affected_held_1555.py (T1), tests/scripts/test_suite_time_carry_1554.py (T2).

```mermaid
flowchart LR
  T1[affected drops held picks]
  T2[suite time base by tree]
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
  T1 affected drops held picks :t1, 0, 1078s
  T2 suite time base by tree :t2, 1078, 1121s
```

critical path: T1 → T2 (36.7 min) · peak width 1 · predicted build 36.7 min · predicted total ≈ 67.7 min

### T1 affected drops held picks · Complexity 6 · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, docs/tools.md, tests/scripts/test_run_tests_affected_held_1555.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Model:** opus
**Consumes:** fast_overlay(root, task, info, ledger, asked) -> tuple[list[str], dict[str, list[str]]] (existing) · worker_overlay(root, key, info, ledger, asked) -> tuple[list[str], dict[str, list[str]]] (existing) · testcmd.resolve(root, paths) -> dict | None (existing)
**Produces:** none (behaviour of `run_tests --affected`; no new public name other tasks call)
**Review Focus:** state, file, protocol. `test_affected_drops_sibling_owned_pick`: isolated shell project (test-cmd.json `"isolate": true`, `test_file` with `{files}`), plan T1 owns src/a.sh, T2 (unfinished) owns tests/test_b.sh; both changed; `--affected --task T1` selects tests/test_a.sh and tests/test_b.sh; the runner's argv names tests/test_a.sh only, stderr has `--affected: kept at base in T1's tree, not run: tests/test_b.sh (of unfinished T2)`, summary `affected.held == {"tests/test_b.sh": ["T2"]}`. `test_affected_drops_running_sibling_new_file`: T2 is running (fresh dispatch-log line) and wrote untracked tests/test_new.sh in a folder its Owns share; the pick is dropped the same way. `test_affected_all_held_exits_2`: every pick held: exit 2, summary error starts `--affected: every selected test file is kept at base in T1's tree:` and ends `if T1 needs one, rerun with --also F`, the runner never ran, no incident line. `test_affected_worker_tree_all_held_tail`: a worker tree (SUPERLITE_FLEET_WORKER set, no --task) with every pick held ends `they stay at base while their task or worker is busy; rerun after it commits`. `test_affected_overlay_once`: one `--affected --task T1` run calls fast_overlay exactly once (patch it in-process or count via a spy). `test_fast_paths_unchanged`: `--fast tests/test_b.sh --task T1` keeps today's behaviour (no `--affected` line, no `held` key). `test_python_runner_no_drop`: a python project (no test command) with the same selection runs both files.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 docs/tools.md: one sentence in the run_tests `--affected` text naming the drop, the `held` key and the exit 2.
**Notes:** Find the isolate and python flags before `fast_spec(paths)` with `testcmd.resolve(".")` (no paths; a config read). Factor the tree block's info preparation (plan parse, `ct.add_also_owns`, `add_report_owns`) into one helper both places use, and keep the held map on the run (for example on `a`) so the tree block reuses it instead of a second `fast_overlay`. Held keys and selected paths are both root-relative posix paths; compare them as such. The drop happens before `skip_non_test`, `expand_fast_paths` and `fast_spec`.

### T2 suite time base by tree · Complexity 4 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/suite_time.py, skills/subagent-driven-development/scripts/backlog_ship.py, skills/subagent-driven-development/scripts/run_tests.py, docs/tools.md, tests/scripts/test_suite_time_carry_1554.py
**Components:** 3
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Consumes:** suite_time.load(path) -> list[dict] (existing) · suite_time.record(path, row) -> None (existing) · state.common_dir(path) (existing)
**Produces:** suite_time.base_row(rows: list[dict], ancestors: list[str], repo: str, command: str, host: str, trees: Mapping[str, str] | None = None) -> dict | None · suite_time.record(path: Path, row: dict) -> bool · suite_time.carry(path: Path, frm: str, frm_tree: str, to_commit: str, to_tree: str, repo: str, host: str) -> list[dict]
e.g. base_row([{"repo": "r", "command": "c", "host": "h", "commit": "x1", "tree": "t9", "seconds": 700.0}], ["m2", "m1"], "r", "c", "h", trees={"m2": "t8", "m1": "t9"}) -> {"repo": "r", "command": "c", "host": "h", "commit": "m1", "tree": "t9", "seconds": 700.0, "via": "x1"}
e.g. base_row(same rows, ["m2", "m1"], "r", "c", "h") -> None
e.g. carry(p, "x1", "t9", "b1", "t7", "r", "h") with rows of commit x1 for commands c (700.0) and "c -- -x" (650.0) in p -> appends and returns two rows, one per command, each with commit "b1", tree "t7", "from": "x1", a fresh "at" and its own seconds; with no row of commit x1 or tree t9 for repo r and host h -> [], nothing written; when the append fails -> [] and no exception
**Review Focus:** state, file, numeric. `test_base_row_commit_wins_over_tree`: ancestors ["m1"], one row with commit m1 and one newer with tree of m1: returns the commit row itself (`is`). `test_base_row_tree_match_names_ancestor`: the first e.g. above; the original row dict is not mutated. `test_base_row_skips_other_host_tree`: a tree match on another host is no base. `test_record_reports_append`: record returns True after an append, False when the folder cannot be written. `test_carry_one_row_per_command`: the carry e.g. above, with the gated `c -- -x` row written last: the plain `c` row is still carried. `test_carry_append_failure_empty`: a readable file with a matching row whose append fails (record patched to return False) returns []. `test_full_run_row_has_tree`: run_tests `--full` on a clean tmp repo records a row whose `tree` equals `git rev-parse HEAD^{tree}`. `test_bump_carries_row`: `_bump` in a tmp worktree with scripts/bump-version.sh and .version-bump.json: after exit 0 the file holds a row with the bump commit and its tree, `from` the pre-bump HEAD, and the version line ends `; suite time row carried from <7-char sha>`. `test_bump_no_row_no_carry`: no row for HEAD: exit 0, file unchanged, no carried line. `test_bump_touching_source_no_carry`: a bump script that also edits a tracked source file: exit 0, nothing carried. `test_squash_end_to_end`: tmp repo: `run_tests --full` on a clean branch commit records a row; `_bump` carries it; a squash commit S of the bump commit's tree on main (`git commit-tree`); `run_tests --full` from a new worktree branched at S prints `vs base ... at <S short>`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 docs/tools.md: the suite time row names the tree match and the bump carry.
**Notes:** `base_row` keeps returning the row object itself on a commit match (test_suite_time_1509 asserts `is`); a tree match returns a copy with `commit` set to the matched ancestor and `via` set to the row's own commit, so the stderr line names a commit on the run's history. In run_tests `suite_time_check` read ancestors with `git log --format=%H %T --max-count=200 <base>` (one spawn for both) and add `"tree"` to the recorded row. `carry` matches rows by repo and host, commit == frm or tree == frm_tree, takes the newest in file order, copies it with `commit`, `tree`, `from` and `at` replaced, appends it with `record`, and never raises. In `_bump` take HEAD and its tree before `bump-version.sh`, call `carry` after the commit succeeds with repo `str(state.common_dir(state.git_root(wt)))` and `socket.gethostname()`, and add `; suite time row carried from <7-char sha>` to the version line when it returned rows; a carry error never changes the exit code. Carry only when every path the bump commit changed is a modified file listed in the worktree's `.version-bump.json` `files[].path` (no such file, or any other changed path: no carry). `record` returns True when the row was appended, False otherwise, still never raising. `_second_bump` carries nothing (parked ship from main).

## Review Focus

run_tests `--affected` (CLI): protocol (exit 2 text), state (held map once per run), file (paths in the runner argv). suite_time and `_bump` (library): state (newest row, no mutation), file (append, unwritable folder), numeric (seconds copied as is).
**Probe entry:** none (run_tests and backlog_ship run as subprocesses in tmp repos; suite_time's functions take several arguments)

## Self-review

Coverage: #1555 in T1, #1554 in T2. No placeholders. T2's run_tests.py and docs/tools.md edits ride on T1's commit (hard edge). Probe entry none with reason.
