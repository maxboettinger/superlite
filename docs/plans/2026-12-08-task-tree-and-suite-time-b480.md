# B480: task trees hold a running sibling's new files and stay in their run's checkout; run_tests --full compares the suite time with the base (#1508, #1509)

**Goal:** (1) a `--fast --task` tree (and a worker tree) keeps at base a new file a running sibling points at, so a test-first sibling's untracked test file no longer breaks another task's build; (2) a task or worker tree run refuses when the run's state folder lies in another checkout of the same repository than the cwd's, so a lead's task tree is never made in the main checkout; (3) a green plain `run_tests --full` prints its suite time against a recorded base run and puts a warning into the summary (shown by the review packet) when it grew by more than 10 percent.
**Architecture:** run_tests.py's `fast_overlay` and `worker_overlay` gain one hold rule fed by `trees.new_files` and two helpers; `worktree.other_checkout` names the run's checkout when it differs from the cwd's, and run_tests refuses a tree run then; a new module `suite_time.py` keeps a machine-wide record of green full-run times (`$SUPERLITE_HOME/suite-times.jsonl`) and compares; run_tests' `finish_run` calls it.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** docs/plans/2026-12-08-task-tree-and-suite-time-b480.md (this file, section Design); issues #1508, #1509.
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Edges:** hard

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/run_tests.py, trees.py, worktree.py, full_gate.py, the new skills/subagent-driven-development/scripts/suite_time.py, docs/tools.md, and new test files under tests/scripts/. Never edit commit_task.py, pt_review.py, plan_tools.py, findings.py, incident.py, feedback.py, guard_*.py, sl, agents/*, fixing.md (other batches hold them); calling their functions is fine.
- Every new or changed code line in skills/subagent-driven-development/scripts/*.py keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Existing tests stay green unchanged, in particular tests/scripts/test_run_tests_tree_siblings_1179.py, test_run_tests_fast_tree_siblings.py, test_run_tests_tree_whole_sibling_635.py, test_run_tests_tree_busy_785.py, test_isolated_review_builds_479.py, test_trees.py, test_run_tests_root.py, test_run_tests_593.py, test_run_tests_stamp_639.py, test_run_tests_env_verdict_1413.py.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b480-task-tree-and-suite-time/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

**#1508 leak (cause, researcher R1):** `named_by_started` (run_tests.py) counts a sibling as started only when a changed file matches its Owns. A test-first sibling has written only its test file, which its Owns does not list, so it is not started and its plan text holds nothing; `unfinished_owners` misses the file too, and `busy_held` skips implementers. The file is overlaid into every other `--fast` task tree.
**Fix:** a sibling is *running* when it changed an owned file (today's rule), or `.superlite/dispatch-log.jsonl` lists it in a `fresh` line, or `ct.task_running` says a busy pool agent or busy editing fleet worker has it. `named_by_started` uses running siblings. A *new* file (absent at the tree's base: added or untracked) that no task owns and the task's own text does not name (path or file name) is also kept at base for each running sibling that points at it: an Owns entry of the sibling in the same folder (not the repository root), or its text names the file name or the folder.

**#1508 location (cause, researcher R2):** run_tests roots every tree at the cwd's checkout (B330), while its state follows `SUPERLITE_STATE_DIR`; a lead's worker whose cwd was the main checkout made `<main>/.superlite/trees/T2`, which the lead's commit_task, dispatch, finish and orchestrator end never reap (they all look under the lead's worktree).
**Fix:** before a task or worker tree is prepared, `worktree.other_checkout` takes the run's state folder (an explicit `--plan`, else `SUPERLITE_STATE_DIR`); when that lies in another checkout of the same repository (same git common dir) than the cwd's, the run exits 2 naming `sl -C <that checkout> run_tests ...` and `--plan`. No tree is made in the wrong checkout, so nothing stays.

**#1509:** no record pairs a full-run time with a commit today (R3); main's recent full runs in its checkout took 573 to 1341 s, so a base must be the same command on the same machine. Every green plain `--full` run on a clean tree appends `{repo, commit, seconds, host, command, tests, at}` to `$SUPERLITE_HOME/suite-times.jsonl` (newest 500 kept). A green plain `--full` run looks up the newest row at the run's base commit (`base_commit_of`) or its nearest ancestor (`git rev-list --max-count=200 <base>`) with the same repo, command and host, prints `run_tests: suite time ...` on stderr, writes summary `suite_time`, and when the time is more than 10 percent above the base appends the warning to the summary's `warning`, which pt_review's `warning_rows` shows in the review packet.

Ruling: [scope] #1508's "a task tree holds the base plus the task's own files only" is met for new files of running siblings; B40 (Max's decision: a `--fast` tree overlays every other working-tree change) stays, as B350 kept it for #1179; a new file with no Owns, text or folder hint from a running sibling still overlays, and a red tree run already names left-out files (lead's ruling).
Ruling: running = changed an owned file, a `fresh` dispatch-log line, or `ct.task_running` (pool or busy editing fleet worker); no test-stem match (`BarTests` to `Bar`) and no mtime rule, since a dispatched test-first sibling's plan text names its test file (lead's ruling).
Ruling: adjacent fix: `worker_overlay` (reviewer and fixer worker trees) applies the same new-file hold, with no own text to exempt a file (lead's ruling).
Ruling: [scope] #1508's tree location is fixed by refusing (exit 2) a tree run whose state folder is in another checkout of the same repository, not by moving the run root, so B330's cwd-rooted trees stay; checkouts below a `.superlite` folder (task, worker, scratch, mutation trees, B404) are never compared, and an explicit `--plan` wins over the variable (lead's ruling) (superseded).
Ruling: [scope] #1509's "base run" is a recorded green full run of the same command on the same host at the base commit or its nearest recorded ancestor, not a second full run per batch: no extra suite run on mxn; with no such row the run prints `no base run recorded` and warns nothing (lead's ruling).
Ruling: only a plain green `--full` (no `--task`, no worker tree, no `--env`, no stamp answer, no `--record`, no exit cause, failed 0) compares and records; a run records only on a clean tree (`git status --porcelain -- . ':(exclude).superlite'` empty), so a lead's dirty run at its base commit never becomes its own base; the limit is 10 percent, strictly above (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  RT["run_tests --task / worker tree"] --> OC["worktree.other_checkout: refuse exit 2"]
  RT --> FO["fast_overlay / worker_overlay"]
  FO --> NF["trees.new_files"]
  FO --> RS["running_siblings: owned change, dispatch-log, task_running"]
  FO --> NH["new_file_holders: folder or name hint"]
  FULL["run_tests --full green"] --> FR["finish_run"]
  FR --> ST["suite_time: load, base_row, compare, record"]
  ST --> SJ["SUPERLITE_HOME/suite-times.jsonl"]
  FR --> SUM["summary warning + suite_time"] --> PK["pt_review warning_rows: packet"]
```

## File structure

- skills/subagent-driven-development/scripts/trees.py: `new_files` (T1).
- skills/subagent-driven-development/scripts/run_tests.py: running siblings and new-file hold (T1); the other-checkout refusal and the suite-time call in `finish_run` (T4).
- tests/scripts/test_run_tests_tree_new_files_1508.py: the hold (T1).
- skills/subagent-driven-development/scripts/worktree.py: `other_checkout` (T2); tests/scripts/test_worktree_other_checkout_1508.py (T2).
- skills/subagent-driven-development/scripts/suite_time.py: record, lookup, compare (T3); tests/scripts/test_suite_time_1509.py (T3).
- tests/scripts/test_run_tests_suite_time_1509.py, tests/scripts/test_run_tests_other_checkout_1508.py: run_tests integration (T4); docs/tools.md rows (T4).

## Task graph

```mermaid
flowchart LR
  T1[running sibling new files held]
  T2[other checkout helper]
  T3[suite time module]
  T4[run_tests wiring and docs]
  T5[opinion fixes tree side]
  T6[opinion fixes suite time side]
  %% taskgraph
  T1 --> T4
  T2 --> T4
  T3 --> T4
  T4 --> T5
  T5 --> T6
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 running sibling new files held :t1, 0, 731s
  T4 run_tests wiring and docs :t4, 731, 736s
  T5 opinion fixes tree side :t5, 1467, 724s
  T6 opinion fixes suite time side :t6, 2191, 675s
  section lane 2
  T2 other checkout helper :t2, 0, 670s
  section lane 3
  T3 suite time module :t3, 0, 666s
```

critical path: T1 → T4 → T5 → T6 (47.8 min) · peak width 3 · predicted build 47.8 min · predicted total ≈ 70.0 min

## Task trees

### T1 running sibling new files held · Complexity 4 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, skills/subagent-driven-development/scripts/trees.py, tests/scripts/test_run_tests_tree_new_files_1508.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4 min (2 components, about 170 LOC, fast tests)
**Covers:** Design
**Consumes:** ct.task_running(sd: Path, pool_path: str, tid: str) -> bool (existing) · ct.brief_names(text: str, f: str) -> bool (existing) · nt.owns_match(path, owns) (existing) · trees.own_changes (existing)
**Produces:** trees.new_files(root: str | Path, base: str) -> set[str] · run_tests.running_siblings(task: str | None, info: dict[str, dict[str, Any]], done: Collection[str], pulled: Mapping[str, str], paths: list[str], sd: Path) -> list[str] · run_tests.new_file_holders(paths: list[str], new: set[str], task: str | None, info: dict[str, dict[str, Any]], running: list[str]) -> dict[str, list[str]]
e.g. trees.new_files(repo, base) with untracked "Tests/FooTests/BarTests.swift", added (git add) "Sources/Foo/New.swift" and modified tracked "Sources/Foo/A.swift" -> {"Tests/FooTests/BarTests.swift", "Sources/Foo/New.swift"}
e.g. new_file_holders(["Tests/FooTests/BarTests.swift"], {"Tests/FooTests/BarTests.swift"}, "T4", info where T2 owns "Sources/Foo/Bar.swift" and its body says "write BarTests.swift first", ["T2"]) -> {"Tests/FooTests/BarTests.swift": ["T2"]}
e.g. same with T2's body naming nothing and T2 owning "Tests/FooTests/OtherTests.swift" -> {"Tests/FooTests/BarTests.swift": ["T2"]}; with T4's own body naming "BarTests.swift" -> {}
**Review Focus:** state: `test_test_first_sibling_new_file_held` (T2 in dispatch-log.jsonl `fresh`, changed nothing it owns, its body names `Tests/FooTests/BarTests.swift`, the file untracked: T4's `fast_overlay` keeps it at base, held `{path: ["T2"]}`); `test_busy_fleet_worker_counts_as_running` (no dispatch log, fleet.json worker state busy, role implementer, task "T2": held); `test_folder_hint_holds_new_file` (T2 owns a file in the same folder, body silent: held); `test_root_folder_is_no_hint` (new file `NOTES.md` at the root, T2 owns `README.md`: overlaid); `test_own_text_names_file_overlays` (T4's body names the file name: overlaid); `test_modified_tracked_file_not_held_by_hint` (a changed tracked file in T2's folder that no task owns or names: overlaid, B40); `test_unstarted_sibling_does_not_hold` (T2 not dispatched, not busy, no owned change: overlaid); `test_committed_sibling_does_not_hold` (T2 has a ledger commit line: overlaid); `test_worker_overlay_holds_running_sibling_new_file` (worker tree key `worker-W9`, same T2 state: held); `test_new_files_lists_added_and_untracked`.
**Steps:** 1 write the failing tests (model the git project on tests/scripts/test_run_tests_tree_siblings_1179.py `setup`, `change`, `overlay`), 2 run: FAIL, 3 implement, 4 run the new file plus test_run_tests_tree_siblings_1179.py, test_run_tests_fast_tree_siblings.py, test_run_tests_tree_whole_sibling_635.py, test_run_tests_tree_busy_785.py, test_isolated_review_builds_479.py, test_trees.py: PASS
**Notes:** `trees.new_files`: `git diff --name-only --no-renames --diff-filter=A -z <base>` plus `git ls-files -o --exclude-standard -z`, both from `root`, the way `own_changes` runs git. `running_siblings`: sorted ids t of info with t != task, t not in done, t not in pulled, and (any path matches t's Owns) or (t is in the `fresh` list of any line of sd/dispatch-log.jsonl; bad lines and a missing file count as none) or `ct.task_running(sd, str(sd / "pool.json"), t)`. `named_by_started` takes its started list from `running_siblings` (signature may gain `sd`). `new_file_holders(paths, new, task, info, running)`: for each p in paths that is in `new`, matched by no task's Owns, and (task is None or the task's body neither `ct.brief_names` p nor names p's file name as a whole word, regex `(?<![\w.-])NAME(?![\w-])`): holders = running siblings s where (p's folder is not "" and an Owns entry of s has the same parent folder) or s's body names p's file name (same regex) or names p's folder (`(?<![\w./-])FOLDER(?:/|(?![\w-]))`, folder not ""). `fast_overlay` adds these holders to `owners` (pulled siblings and the task's own files are never held, as today); `worker_overlay` does the same with task None. Update the module docstring line about `--fast` task trees (run_tests.py about line 25) with one clause naming the new-file hold (#1508).

## Tree location

### T2 other checkout helper · Complexity 2 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/worktree.py, tests/scripts/test_worktree_other_checkout_1508.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2.5 min (1 component, about 90 LOC, fast tests)
**Covers:** Design
**Consumes:** state.git_root(path) -> Path | None (existing) · state.common_dir(top) -> Path | None (existing)
**Produces:** worktree.other_checkout(root: str | Path, plan: str | None, env: Mapping[str, str]) -> Path | None
e.g. other_checkout(main, None, {"SUPERLITE_STATE_DIR": "<main>/.claude/worktrees/b1/.superlite"}) -> Path("<main>/.claude/worktrees/b1")
e.g. other_checkout(wt, None, {"SUPERLITE_STATE_DIR": "<wt>/.superlite"}) -> None
e.g. other_checkout(main, "<wt>/.superlite", {"SUPERLITE_STATE_DIR": "<main>/.superlite"}) -> Path("<wt>")
**Review Focus:** state: `test_env_in_linked_worktree_from_main` (real `git worktree add` under tmp: cwd checkout main, env names the worktree's `.superlite`: returns the worktree top); `test_same_checkout_none`; `test_plan_wins_over_env` (plan in main's `.superlite`, env in the worktree, root main: None); `test_relative_plan_resolves_against_root` (`.superlite` relative: None); `test_other_repository_none` (env in an unrelated repo: None); `test_tree_below_superlite_never_compared` (root is `<wt>/.superlite/trees/T1`, a linked worktree, env `<wt>/.superlite`: None; and root wt, env `<wt>/.superlite/mutate/M/.superlite`: None); `test_no_state_none` (no plan, no variable: None); `test_symlinked_paths_compare_resolved` (env given through a symlink to the worktree: same answer as the real path).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** The state folder is `plan` when given (a relative path resolves against `root`; a plan file's folder is taken), else `env["SUPERLITE_STATE_DIR"]`, else none: None. Its checkout is `state.git_root(folder)`; the cwd's is `state.git_root(root)`. Return the state folder's checkout top only when both exist, differ after `resolve()`, neither lies below a folder named `.superlite`, and `state.common_dir` of both resolve to the same folder; else None. No git process; reads only `.git` files and folders.

## Suite time

### T3 suite time module · Complexity 2 · Est. context 28k
**Owns:** skills/subagent-driven-development/scripts/suite_time.py, tests/scripts/test_suite_time_1509.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 2.5 min (1 component, about 140 LOC, fast tests)
**Covers:** Design
**Consumes:** state.home() -> Path (existing)
**Produces:** suite_time.LIMIT: float = 0.10 · suite_time.KEEP: int = 500 · suite_time.default_path() -> Path · suite_time.load(path: Path) -> list[dict[str, Any]] · suite_time.record(path: Path, row: dict[str, Any]) -> None · suite_time.base_row(rows: list[dict[str, Any]], ancestors: list[str], repo: str, command: str, host: str) -> dict[str, Any] | None · suite_time.compare(seconds: float, base: dict[str, Any] | None, limit: float = LIMIT) -> tuple[str, str, dict[str, Any]]
e.g. default_path() with SUPERLITE_HOME=/h -> Path("/h/suite-times.jsonl")
e.g. base_row([{"repo": "r", "command": "c", "host": "h", "commit": "aaa", "seconds": 1.0}, {"repo": "r", "command": "c", "host": "h", "commit": "bbb", "seconds": 2.0}, {"repo": "r", "command": "c", "host": "h", "commit": "aaa", "seconds": 3.0}], ["ccc", "aaa", "bbb"], "r", "c", "h") -> the third row (seconds 3.0)
e.g. compare(812.0, {"commit": "5974dc7a1234", "seconds": 700.0}) -> ("run_tests: suite time 812.0 s vs base 700.0 s at 5974dc7 (+16%)", "suite time 812.0 s is 16% above the base run's 700.0 s at 5974dc7 (limit 10%); look for a test that rebuilds an expensive object per test (#1509)", {"seconds": 812.0, "base_seconds": 700.0, "base_commit": "5974dc7a1234", "percent": 16})
e.g. compare(720.0, same base) -> ("run_tests: suite time 720.0 s vs base 700.0 s at 5974dc7 (+3%)", "", {"seconds": 720.0, "base_seconds": 700.0, "base_commit": "5974dc7a1234", "percent": 3})
e.g. compare(812.0, None) -> ("run_tests: suite time 812.0 s, no base run recorded at or before the base commit", "", {"seconds": 812.0, "base_seconds": None, "base_commit": None, "percent": None})
**Review Focus:** numeric: `test_compare_warns_above_limit` (812 vs 700: warning text exact), `test_compare_at_limit_does_not_warn` (770.0 vs 700.0: +10%, warning ""), `test_compare_faster_run` (650.0 vs 700.0: line ends `(-7%)`, warning ""), `test_compare_no_base` (exact line, empty warning, None fields), `test_compare_zero_base_seconds` (base seconds 0.0: treated as no base); file: `test_load_skips_bad_lines` (a non-JSON line and a JSON list line are skipped), `test_load_missing_file_empty`, `test_record_appends_and_keeps_newest` (KEEP monkeypatched to 3, 5 records: the file holds the last 3 in order), `test_record_never_raises` (path inside a missing folder that cannot be made: no exception); state: `test_base_row_nearest_ancestor_newest_row` (the e.g. above), `test_base_row_filters_repo_command_host` (a row differing in any one of the three is skipped), `test_base_row_none`; `test_default_path_uses_superlite_home`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Percent is `round((seconds - base) / base * 100)` as int; the stderr line shows it signed (`+16%`, `-7%`, `+0%`); warn only when `seconds > base * (1 + limit)`. The sha is cut to 7 characters in both texts. `record` creates the parent folder, appends one `json.dumps(row)` line, and when the file then holds more than KEEP + 100 lines rewrites it with the newest KEEP lines (temp file in the same folder, `os.replace`); any OSError is swallowed. `load` returns only dict rows. `base_row` walks `ancestors` in order and, for the first commit with a matching row, returns the last matching row in file order.

## Run_tests wiring

### T4 run_tests wiring and docs · Complexity 4 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, docs/tools.md, tests/scripts/test_run_tests_suite_time_1509.py, tests/scripts/test_run_tests_other_checkout_1508.py
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4.5 min (2 components, about 190 LOC, fast tests)
**Covers:** Design
**Consumes:** worktree.other_checkout(root: str | Path, plan: str | None, env: Mapping[str, str]) -> Path | None (T2) · suite_time.default_path() -> Path (T3) · suite_time.load(path: Path) -> list[dict[str, Any]] (T3) · suite_time.record(path: Path, row: dict[str, Any]) -> None (T3) · suite_time.base_row(rows: list[dict[str, Any]], ancestors: list[str], repo: str, command: str, host: str) -> dict[str, Any] | None (T3) · suite_time.compare(seconds: float, base: dict[str, Any] | None, limit: float = LIMIT) -> tuple[str, str, dict[str, Any]] (T3) · run_tests.base_commit_of(root_dir) -> tuple[str, str] (existing) · pt_review.warning_rows(value: object) -> list[str] (existing)
**Produces:** run_tests.suite_time_check(a: argparse.Namespace, label: str, counts: Counts, seconds: float) -> None
**Review Focus:** state: `test_task_tree_refused_from_other_checkout` (tmp repo with a linked worktree holding the run's `.superlite` and plan; cwd the main checkout, `SUPERLITE_STATE_DIR` the worktree's: `run_tests --fast <file> --task T1` exits 2, stderr names `sl -C <worktree> run_tests` and `--plan`, and no `<main>/.superlite/trees/T1` exists); `test_task_tree_in_own_checkout_runs` (same from the worktree: no refusal line); `test_plain_run_not_refused` (no `--task`, no worker id: no refusal); numeric: `test_full_run_warns_against_base_row` (a fake fast test command, SUPERLITE_HOME in tmp, a row at the base commit with seconds such that the run is more than 10 percent slower, e.g. 0.001; the green `--full` prints `run_tests: suite time` and `run_tests: WARNING:` on stderr, summary `warning` holds the #1509 text, summary `suite_time.base_commit` is the base sha); `test_full_run_no_base_row` (stderr `no base run recorded`, summary `warning` has no suite text); `test_full_run_records_clean_tree` (one row appended with repo, commit = HEAD, host, command, tests, seconds); `test_dirty_tree_not_recorded`; `test_env_and_task_runs_skip_suite_time` (`--full --env K=V` and `--full --task T1` neither print the line nor record); `test_red_full_run_skips_suite_time`; `test_packet_rows_show_suite_warning` (`pt_review.warning_rows(summary["warning"])` from the warning test's summary holds the #1509 text).
**Steps:** 1 failing tests (model the project on tests/scripts/test_run_tests_593.py and test_run_tests_tree_siblings_1179.py), 2 run: FAIL, 3 implement, 4 run the two new files plus test_run_tests_593.py, test_run_tests_stamp_639.py, test_run_tests_env_verdict_1413.py, test_run_tests_root.py, test_run_tests_tree_new_files_1508.py: PASS
**Notes:** Refusal: in `main`, inside `if key and spec.get("isolate", False):` before `task_plan`, `other = worktree.other_checkout(Path.cwd(), a.plan, os.environ)`; when not None return `usage_error(a, label, f"{key}: the run's state folder is in {other}, another checkout than the cwd's {Path.cwd()}; run it there (sl -C {other} run_tests ...) or pass --plan with that checkout's run folder (#1508)")`. Suite time: `suite_time_check` runs in `finish_run` before `write_summary`; it returns at once unless label == "full", not a.task, no worker tree key, not ENV_RUN, not STAMP, not RECORDING, not EXIT_CAUSE, counts["failed"] == 0 and counts["passed"] > 0. It reads `base, why = base_commit_of(".")` (no base: one stderr line `run_tests: suite time X s, no base commit: <why>`, no compare, and the run still records), ancestors from `git rev-list --max-count=200 <base>`, repo = resolved `state.common_dir` of the root, host = `socket.gethostname()`, command = the resolved test command string the run used; prints compare's line on stderr; a warning goes into the global `WARNING` with the existing `"; "` join and one `run_tests: WARNING: <text>` stderr line; the third value goes to a new summary key `suite_time` (a global set like `STAMP`, cleared in `main`, written by `write_summary`). Then, when `git status --porcelain -- . ':(exclude).superlite'` prints nothing, `record` the row `{"repo", "commit": HEAD sha, "seconds": round(seconds, 1), "host", "command", "tests": passed+failed+skipped, "at": ISO time}`. Any git or file error skips silently; the exit code never changes. docs/tools.md: append three rows after the `run_tests` cold task and worker trees (#1215) row: `run_tests` running siblings' new files (#1508), `run_tests` tree runs from another checkout (#1508), `run_tests --full` suite time (#1509), each one sentence group stating the behaviour above.

## Plan pass fixes

Opinion pass plan-1 (astra, sol): 10 findings hold and are fixed by T5 and T6 below; plan-1-astra-4, -astra-5, -astra-7, -astra-8, -sol-3 and -sol-6 were rejected with reasons (`sl opinion reject`).
Ruling: a task or worker tree run is refused when the explicit `--plan`'s checkout or the effective state folder's checkout (`state.default_dir()`: the variable, the cwd's worktree run or the session's binding) is another checkout of the same repository than the cwd's: run_tests' ledger, log and summary follow that folder, so a local `--plan` no longer hides a foreign state folder (plan-1-astra-2, plan-1-sol-1; supersedes "an explicit `--plan` wins over the variable") (lead's ruling).
Ruling: the check runs before `also_claims` and `free_disk`, for every `--task` run and every run with a worker tree name and `--fast` paths, isolated stack or not, since bookkeeping follows the state folder either way (plan-1-astra-1, plan-1-sol-8) (lead's ruling).
Ruling: a dispatched sibling's plan text still holds a modified tracked file no task owns (`named_by_started` keeps running siblings, plan-1-sol-4's second half declined): a changed file a dispatched sibling's text names is that sibling's edit far more often than the coordinator's (lead's ruling).

### T5 opinion fixes tree side · Complexity 4 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, skills/subagent-driven-development/scripts/worktree.py, tests/scripts/test_worktree_other_checkout_1508.py, tests/scripts/test_run_tests_other_checkout_1508.py, tests/scripts/test_run_tests_tree_new_files_1508.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4 min (2 components, about 140 LOC, fast tests)
**Covers:** Design
**Consumes:** worktree.other_checkout(root: str | Path, plan: str | None, env: Mapping[str, str]) -> Path | None (T2) · run_tests.new_file_holders(paths: list[str], new: set[str], task: str | None, info: dict[str, dict[str, Any]], running: list[str]) -> dict[str, list[str]] (T1) · state.default_dir() -> Path (existing) · ct.busy_briefs(sd, me, roles=None) (existing)
**Produces:** none (fixes inside T1's, T2's and T4's functions; signatures unchanged)
**Review Focus:** state: `test_env_checked_even_with_local_plan` (replaces `test_plan_wins_over_env`: plan `<main>/.superlite`, env `<wt>/.superlite`, root main: returns the worktree top); `test_plan_in_other_checkout_refused` (plan `<wt>/.superlite`, env `<main>/.superlite`, root main: returns the worktree top); `test_local_plan_with_foreign_env_refused` (CLI: cwd main, `--plan .superlite`, `SUPERLITE_STATE_DIR` the worktree's, `--fast <file> --task T1`: exit 2, no `<main>/.superlite/trees/T1`); `test_refusal_keeps_trees_and_claims` (CLI: `<main>/.superlite/trees/T2` exists and the worktree's ledger marks T2 committed; a refused `--fast <file> --task T1 --also x.py` leaves the T2 folder and adds no `also commits` line to either ledger); `test_own_basename_beats_sibling_full_path` (T4's body names `BarTests.swift`, running T2's body names `Tests/FooTests/BarTests.swift`, the file untracked: overlaid in T4's `fast_overlay`); `test_worker_own_brief_names_new_file_overlays` (busy fixer W7, its brief names the new file, running T2 points at it by folder: `worker_overlay(".", "worker-W7", ...)` overlays it; another worker key still holds it).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run the four owned test files plus test_run_tests_tree_siblings_1179.py, test_run_tests_tree_busy_785.py, test_isolated_review_builds_479.py, test_run_tests_root.py: PASS
**Notes:** `other_checkout` checks, in order, the explicit plan's checkout and then the checkout of `env["SUPERLITE_STATE_DIR"]`, and returns the first that is another checkout of the same repository than root's (same rules as today: resolved compare, never below a `.superlite` folder, same common dir); update its e.g. lines in the docstring. run_tests passes `{"SUPERLITE_STATE_DIR": str(state.default_dir())}` as env, and runs the check (and its exit 2 with the existing message) before `also_claims(a)` and `free_disk(...)`, for a run with `--task`, or with a worker tree name (`worker_tree_name(worker=a.worker)`) and `--fast` paths; remove the later check inside the tree branch. In `fast_overlay`, a new file the task's own body names (`ct.brief_names` path, or the file name as a whole word, the regex `new_file_holders` uses) is never held by `named_by_started` either. In `worker_overlay`, the new-file hold skips a path the calling worker's own brief names (the `mine` brief `busy_held` pops for `key.removeprefix("worker-")`; path or file name), as `busy_held` already does for its own rule.

### T6 opinion fixes suite time side · Complexity 3 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, docs/tools.md, tests/scripts/test_run_tests_suite_time_1509.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (1 component, about 110 LOC, fast tests)
**Covers:** Design
**Consumes:** run_tests.suite_time_check(a: argparse.Namespace, label: str, counts: Counts, seconds: float) -> None (T4)
**Produces:** run_tests.suite_time_eligible(a: argparse.Namespace, label: str, counts: Counts) -> bool
e.g. suite_time_eligible(Namespace(task=None, worker=None, mutate=None, destination=None, ...), "full", {"passed": 3, "failed": 0, "skipped": 0}) -> True
e.g. same with destination=["platform=iOS Simulator,name=iPhone 17"] -> False; with task="T1" -> False; label "fast" -> False
**Review Focus:** state: `test_head_moved_during_run_not_recorded` (the fake test command commits a new file to the repo while it runs, green: stderr has the suite time line, no row recorded); `test_dirty_at_start_not_recorded` (an uncommitted tracked change exists when the run starts and the fake command reverts it before it returns: no row); `test_eligible_excludes_destination_mutation_task_worker_env_record` (one assert per excluded case through `suite_time_eligible`, plus the plain case True); `test_docs_row_names_launcher_time` (docs/tools.md's #1509 row contains `wall time` and `maxapp remote`).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run the owned test file plus test_run_tests_593.py, test_run_tests_stamp_639.py, test_run_tests_env_verdict_1413.py, test_run_tests_tree_new_files_1508.py, test_run_tests_other_checkout_1508.py: PASS
**Notes:** Move `suite_time_check`'s gate into `suite_time_eligible`: label "full", not a.task, no worker tree name, not ENV_RUN, not STAMP, not RECORDING, not EXIT_CAUSE, failed 0, passed above 0, no mutation tree run (`a.mutate` or the in-place mutation tree root), no caller `--destination`. In `main`, before the test command starts and only for a `--full` run without `--task`, store on `a` the HEAD sha and the clean flag (`git status --porcelain -- . ':(exclude).superlite'` empty); `suite_time_check` records only when that start capture was clean, HEAD at the end equals it and the tree is still clean; the compare itself is unchanged. docs/tools.md: the #1509 row says the time is run_tests' wall time of the test command on the launching host (a `maxapp remote` run includes its transfer and remote wait), rows key on repository, command text and launching host, and HEAD and a clean tree are taken before the run and must still hold at its end; the #1508 other-checkout row says both `--plan` and the effective state folder (variable, worktree run or session binding) are checked, before `--also` claims and tree reaping.

## Review Focus

- task trees (state): T1's cases; a held new file is named on the stderr `kept at base` line. Probe entry: none (run_tests internals; the named tests drive `fast_overlay` and `worker_overlay` in a tmp git project).
- tree location (state): T2's and T4's refusal cases. Probe entry: none (covered by run_tests subprocess tests).
- suite time (numeric, file): T3's and T4's cases; the packet shows the warning through `warning_rows`. Probe entry: none (library and run_tests subprocess tests).
