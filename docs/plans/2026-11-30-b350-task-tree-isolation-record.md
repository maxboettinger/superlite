# B350: re-record references in a task tree (#1176); task trees leave out a running sibling's edits (#1179)

**Goal:** `run_tests --task Tn --record` records snapshot references in Tn's isolated tree and brings the new, changed and dropped references back into the run root (#1176); a task tree keeps at the checkpoint a file another running task is shown to edit even when that file is outside the sibling's plan Owns (#1179).
**Architecture:** trees.py gains `drop_references` (removes a `--fast` test file's `__Snapshots__/<stem>/` files in the tree) and `sync_back` (copies what a run changed in the tree, inside the task's Owns, back to the run root, refusing files the run root changed meanwhile). run_tests.py gains a record mode on `--record` with `--task`: the record environment, the drop before the run, the sync after it, a `record` summary and no incidents. For #1179 run_tests.py adds `add_report_owns` (an unfinished task's newest fleet report files count as its Owns, like an `also commits` claim) and `named_by_started` (a changed file outside every Owns that a started unfinished sibling's plan task text names is held in `fast_overlay`).
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`; Markdown.
**Spec:** GitHub issues #1176 and #1179 (bodies quoted in the Rulings below); B40 ruling (Max): a `--fast --task` tree overlays every working-tree change except files owned (plan Owns plus `also commits` claims) by another task with no ledger commit line; B157 ruling: a sibling that shares a changed file comes in whole.
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/run_tests.py, skills/subagent-driven-development/scripts/trees.py, the three new test files this plan names, docs/tools.md (two new rows; never reorder, rewrite or delete existing lines), and this plan. Batches B356 and B357 also change run_tests.py later: keep edits local to the functions this plan names.
- Keep the repo's per-line `# O(...)` complexity comment on every new code line (see the existing lines of both scripts).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b350-task-tree-isolation-record/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

Ruling: `--record` together with `--task Tn` is the reference re-record mode (main's ruling picked the flag); `--record --task` with `--passed`, `--command` or `--scope` exits 2; `--record` without `--task` keeps its meaning (a result run outside run_tests) and its missing-`--passed` message also names `--task Tn` (lead's ruling).
Ruling: the record environment is `SNAPSHOT_TESTING_RECORD=all` plus `TEST_RUNNER_SNAPSHOT_TESTING_RECORD=all` (swift-snapshot-testing; xcodebuild and `maxapp test` pass `TEST_RUNNER_*` into the test process without the prefix); a caller `--env` for either key sets both to its value; another library's switch goes in with `--env` (lead's ruling).
Ruling: old references are dropped only for the `--fast` test files: in Tn's tree, the files below `<test file folder>/__Snapshots__/<test file stem>/` that Tn owns; a drop reaches the run root only when the run counted a test (passed + failed + skipped > 0), so a build failure never deletes references (lead's ruling).
Ruling: a record run is no test verdict: summary `mode` `record` with the run's real counts and a `references` object, no incident written or closed, no unit stamp, no `test-summary-full.json`, ledger line `- tests record ...`; exit 0 when it copied or removed a file, 1 when it recorded nothing, 2 for a usage error (lead's ruling).
Ruling: `--record` needs an isolated stack (test-cmd.json `"isolate": true`); elsewhere it exits 2 naming the in-place route `run_tests --fast PATHS --task Tn --env SNAPSHOT_TESTING_RECORD=all` (lead's ruling).
Ruling: #1179 keeps B40 (Max's decision) and B157 and grows only the evidence: an unfinished task's newest fleet report files count as its Owns everywhere run_tests reads Owns (hold, shared-file pull, worker trees), like an `also commits` claim; in a `--fast --task` tree a changed file no task owns that a started unfinished sibling's plan task text names is held too (hold only, never a pull), unless Tn's own text names it; started = one of the sibling's Owns matches a changed file (lead's ruling).
Ruling: [scope] kept failed-snapshot images (#1176's last bullet) and a coordinator grant registered at grant time (#1179's third example; `commit_task Tn --claim F` exists) stay out: follow-ups for the files other batches own (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  CLI["run_tests --task Tn --record --fast T.swift"] --> PREP["trees.prepare: base + overlay"]
  PREP --> DROP["trees.drop_references(tree, tests, owns)"]
  DROP --> RUN["test command in tree, record env"]
  RUN --> SYNC["trees.sync_back(root, tree, owns, deletions)"]
  SYNC --> SUM["summary mode record + references"]
  PLAN["plan Owns + claims"] --> AO["add_also_owns"] --> AR["add_report_owns: fleet report files"]
  AR --> FO["fast_overlay"]
  NB["named_by_started: sibling task text"] --> FO
  FO -->|"held: kept at base"| PREP
```

## File structure

- skills/subagent-driven-development/scripts/trees.py: `drop_references`, `sync_back`; module docstring (T1).
- tests/scripts/test_trees_sync_back_1176.py: T1's cases.
- skills/subagent-driven-development/scripts/run_tests.py: `add_report_owns`, `named_by_started`, their calls (T2); the record mode (T3); module docstring lines for both.
- tests/scripts/test_run_tests_tree_siblings_1179.py: T2's cases.
- tests/scripts/test_run_tests_record_1176.py: T3's cases and the docs pin.
- docs/tools.md: two rows after the `run_tests` --fast filter and uv env row (T3).

## Task graph

```mermaid
flowchart LR
  T1[trees sync_back and drop_references]
  T2[trees hold a running sibling's edits]
  T3[run_tests record mode]
  %% taskgraph
  T1 --> T3
  T2 --> T3
  %% hard: T1->T3, T2->T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 trees sync_back and drop_references :t1, 0, 727s
  T3 run_tests record mode :t3, 727, 736s
  section lane 2
  T2 trees hold a running sibling's edits :t2, 0, 721s
```

critical path: T1 → T3 (24.4 min) · peak width 2 · predicted build 24.4 min · predicted total ≈ 42.9 min

## Package trees and run_tests

App type: CLI library. Categories: file (copy, delete, paths outside Owns), state (the run root changing while a run runs; a sibling started or not), protocol (flag combinations).
**Probe entry:** none (file and git side effects in a scratch repo; the cases are named tests in each task)

### T1 trees sync_back and drop_references · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/trees.py, tests/scripts/test_trees_sync_back_1176.py
**Components:** 2
**LOC owned:** 230
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** trees.drop_references(tree: Path, tests: list[str], owns: list[str]) -> list[str] · trees.sync_back(root: Path, tree: Path, owns: list[str], deletions: bool = True) -> dict[str, list[str]]
e.g. drop_references(tree, ["Tests/AppTests/CardTests.swift"], ["Tests/AppTests/**"]) -> ["Tests/AppTests/__Snapshots__/CardTests/testCard.1.png"]
e.g. drop_references(tree, ["Tests/AppTests/CardTests.swift"], ["Sources/**"]) -> []
e.g. sync_back(root, tree, ["Tests/**"]) -> {"copied": ["Tests/AppTests/__Snapshots__/CardTests/testCard.1.png"], "removed": [], "not_copied": []}
e.g. sync_back(root, tree, ["Sources/**"]) -> {"copied": [], "removed": [], "not_copied": ["Tests/AppTests/__Snapshots__/CardTests/testCard.1.png: outside the task's Owns"]}
**Review Focus:** `test_sync_back_skips_a_root_file_changed_during_the_run`: root bytes differ from the tree index's bytes, so the root keeps its bytes and the path is `not_copied` with `changed in the run root while the run ran`; `test_sync_back_keeps_deleted_reference_without_deletions`: `deletions=False` keeps the root file, `not_copied` says `kept, the run counted no test`; `test_sync_back_ignores_tool_paths`: `.superlite` (a link), `.build/x` and `node_modules/x` in the tree show in no list.
**Steps:**
1. Write the tests below in tests/scripts/test_trees_sync_back_1176.py (a scratch git repo, `trees.prepare(root, "T1", owns)` makes the tree); run: FAIL.
2. `drop_references`: for each test path `t`, the folder `tree / dirname(t) / "__Snapshots__" / stem(t)`; unlink every file below it whose repo-relative POSIX path `nt.owns_match` accepts; return those paths sorted; a missing folder adds nothing.
3. `sync_back`: changed paths of the tree against its index = `git -C tree diff --name-only --no-renames -z` (modified, deleted) plus `git -C tree ls-files -o --exclude-standard -z` (untracked); drop every path whose first part is `.superlite`, `.build` or `node_modules`. Per path `p`, in sorted order: not owned -> `not_copied` `"<p>: outside the task's Owns"`. The "before" bytes are the tree index's (`git -C tree cat-file blob :<p>`; none when the index lacks `p`). Tree has `p`: root bytes equal tree bytes -> no entry; root has `p` and its bytes differ from the before bytes (or the index lacks `p`) -> `not_copied` `"<p>: changed in the run root while the run ran"`; else copy (parents made, `shutil.copy2`) -> `copied`. Tree lacks `p`: root lacks it -> no entry; `deletions` False -> `not_copied` `"<p>: kept, the run counted no test"`; root bytes differ from the before bytes -> the changed-in-root entry; else unlink -> `removed`. Never raises on one path's OSError: that path goes to `not_copied` with `"<p>: <error>"`.
4. Module docstring: one sentence each for both functions (#1176). Run the verify command: PASS.
**Test code:** named cases, exact values:
- `test_drop_references_removes_owned_snapshot_files`: tree files `Tests/AppTests/__Snapshots__/CardTests/testCard.1.png` and `Tests/AppTests/__Snapshots__/ListTests/testList.1.png`; first e.g. above; the ListTests file still exists.
- `test_drop_references_keeps_unowned_and_missing`: owns `["Sources/**"]` -> `[]`, the file stays; test path `Tests/AppTests/NoTests.swift` -> `[]`.
- `test_sync_back_copies_new_and_changed_owned_files`: after prepare, tree writes `testCard.1.png` = `v2` over committed `v1` and a new `testNew.1.png` = `new` -> `copied` both (sorted), root holds `v2` and `new`.
- `test_sync_back_outside_owns_not_copied`: the fourth e.g. above; root unchanged.
- `test_sync_back_skips_a_root_file_changed_during_the_run`: after prepare, root `testCard.1.png` = `mine`, tree = `v2` -> `not_copied` `["Tests/AppTests/__Snapshots__/CardTests/testCard.1.png: changed in the run root while the run ran"]`, root still `mine`.
- `test_sync_back_removes_deleted_reference`: tree deletes `testOld.1.png`; `deletions=True` -> `removed` `[".../testOld.1.png"]`, root file gone.
- `test_sync_back_keeps_deleted_reference_without_deletions`: same with `deletions=False` -> root file stays, `not_copied` `[".../testOld.1.png: kept, the run counted no test"]`.
- `test_sync_back_equal_bytes_no_entry`: tree file equal to the root's -> all three lists empty.
- `test_sync_back_ignores_tool_paths`: the Review Focus case.

### T2 trees hold a running sibling's edits · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_tree_siblings_1179.py
**Components:** 2
**LOC owned:** 210
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** run_tests.add_report_owns(info: dict, done: set, sd: Path) -> None · run_tests.named_by_started(paths: list[str], task: str, info: dict, done: set, pulled: dict) -> dict[str, list[str]]
e.g. add_report_owns(info, set(), sd) with report `{"label": "T3", "files": ["tests/test_api.py"]}` -> info["T3"]["owns"] ends with "tests/test_api.py"
e.g. named_by_started(["src/api.py", "tests/test_api.py"], "T2", info, set(), {}) -> {"tests/test_api.py": ["T3"]}
e.g. named_by_started(["tests/test_api.py"], "T2", info, set(), {}) -> {}
**Review Focus:** `test_named_file_of_unstarted_sibling_is_overlaid`: no changed file matches T3's Owns and T3 has no report, so T3's text naming a changed file holds nothing; `test_shared_reported_file_pulls_sibling_whole`: T2 owns `tests/test_api.py`, T3's report lists it, so T3 comes whole (`T2's tree takes T3 whole: it shares tests/test_api.py`) with `src/api.py`; `test_committed_task_report_adds_nothing`: a task with a ledger commit line gains no Owns from its report.
**Steps:**
1. Write the tests below in tests/scripts/test_run_tests_tree_siblings_1179.py, reusing `repo`, `call` and `swift` of tests/scripts/test_run_tests_fast_tree_siblings.py (import them) or a plan written by hand when a task needs body text; run: FAIL.
2. `add_report_owns(info, done, sd)`: for each task id `t` in `info` not in `done`, every path `ct.report_files(sd, t)` lists that is not yet in `info[t]["owns"]` is appended (as `ct.add_also_owns` does). Call it in `main` on the line after `ct.add_also_owns(info, a.ledger)` with `ct.committed_tasks(a.ledger)` and `Path(".superlite")`.
3. `named_by_started(paths, task, info, done, pulled)`: started siblings = ids `t` not `task`, not in `done`, not in `pulled`, with some `p` in `paths` that `nt.owns_match(p, info[t]["owns"])` accepts. For each `p` in `paths` that no task's Owns in `info` matches and that `ct.brief_names(info[task].get("body", ""), p)` does not name: the started siblings whose `info[t].get("body", "")` names `p` (`ct.brief_names`), sorted; only non-empty entries.
4. `fast_overlay`: after `pulled` is known, `named = named_by_started(paths, task, info, done, pulled)`; a path's owners are the sorted union of today's unfinished owners and `named.get(p, [])`, then today's busy entries. `worker_overlay` and `full_overlay` stay as they are (they see report files through `info`).
5. Module docstring: extend the `--fast` tree sentence (line starting `An isolated --task run prints a stderr tree line`) with the report files and the named-file rule (#1179). Run the verify command plus tests/scripts/test_run_tests_fast_tree_siblings.py and tests/scripts/test_run_tests_fast_tree.py: PASS.
**Test code:** named cases, exact values (T2 owns `src/b.py`, T3 owns `src/api.py`; T3's plan block text names `tests/test_api.py` where a case says so):
- `test_report_files_count_as_owns`: the first e.g. above; `.superlite/fleet/reports/r1.json` holds the report.
- `test_committed_task_report_adds_nothing`: ledger `- commit T3 5e9dd8b464 x`, same report -> T3's Owns unchanged.
- `test_fast_overlay_holds_reported_file_of_unfinished_sibling`: `src/api.py`, `tests/test_api.py` and `src/b.py` changed, report as above, after `add_report_owns` -> `(["src/b.py"], {"src/api.py": ["T3"], "tests/test_api.py": ["T3"]})`.
- `test_fast_overlay_holds_file_named_by_started_sibling`: no report, T3's text names `tests/test_api.py`, `src/api.py` and `tests/test_api.py` changed -> held `{"src/api.py": ["T3"], "tests/test_api.py": ["T3"]}`.
- `test_named_file_of_unstarted_sibling_is_overlaid`: only `tests/test_api.py` changed -> overlay `["tests/test_api.py"]`, held `{}`.
- `test_named_file_the_task_names_too_is_overlaid`: T2's text names `tests/test_api.py` too -> it is overlaid.
- `test_shared_reported_file_pulls_sibling_whole`: the Review Focus case; overlay holds `src/api.py` and `tests/test_api.py`.
- `test_fast_run_names_reported_and_named_files`: end to end with `swift(...)`, `--fast src/b.py --task T2` -> exit 0, stderr has `; kept at base: 2 files of unfinished T3`, the tree's `tests/test_api.py` is absent (new at base) and `src/api.py` reads `base`.

### T3 run_tests record mode · Complexity 5 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_record_1176.py, docs/tools.md
**Components:** 2
**LOC owned:** 260
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Consumes:** trees.drop_references(tree: Path, tests: list[str], owns: list[str]) -> list[str] (T1) · trees.sync_back(root: Path, tree: Path, owns: list[str], deletions: bool = True) -> dict[str, list[str]] (T1)
**Review Focus:** `test_record_run_counting_no_test_keeps_old_references`: a command that exits 2 with no count drops nothing in the run root; `test_record_writes_no_incident`: incidents.jsonl gains no line; `test_record_full_writes_no_full_summary`: `--full --record` leaves no test-summary-full.json; `test_record_background_wait_is_green`: `--background` then `--wait` exits 0 and prints the record line.
**Steps:**
1. Write the tests below in tests/scripts/test_run_tests_record_1176.py; run: FAIL.
2. Mode: in `main`, before `if a.record: return record_run(a)`: with `a.task`, `--record` plus any of `--passed`, `--command`, `--scope` -> stderr `run_tests: --record with --task re-records Tn's reference files; a result run outside run_tests takes --passed and --command without --task`, exit 2; plain `--record --task` sets a module flag `RECORDING = True` and continues as a task test run. `record_run`'s `--record needs --passed` message adds `, or --task Tn to re-record the task's reference files`.
3. Record environment: in `a.cli_env`, value `v` = the caller's `SNAPSHOT_TESTING_RECORD`, else its `TEST_RUNNER_SNAPSHOT_TESTING_RECORD`, else `all`; set both keys to `v`.
4. In the tree block of `main` (after `trees.prepare` and `announce_tree`): when `RECORDING` and no tree will be used (`not spec.get("isolate")`), usage error with the in-place route of the Rulings. With a tree: `dropped = trees.drop_references(tree, paths, info[a.task]["owns"])` (paths empty: nothing); stderr `run_tests: record: dropped N old reference file(s) in <task>'s tree` when N > 0. After `run_other` returns: `deletions` = the summary counted a test; `refs = trees.sync_back(Path.cwd(), tree, info[a.task]["owns"], deletions)`; write `"mode": "record"` and `"references": refs` into the summary (atomic, then `publish_summary`); stderr `run_tests: record: copied N, removed M, not copied K` and one line per non-empty list with up to 5 entries (`(+k more)`); then `next: <abs sl> run_tests --fast <paths> --task <task> to test against the new references`; exit 0 when `copied` or `removed` is non-empty, else summary `error` `record run recorded nothing under <task>'s Owns` and exit 1.
5. A record run is no verdict: while `RECORDING`, `add_incidents` and `resolve_passed` write nothing, `stamp_unit` and `stamp_hit` are skipped, telemetry is not sent, `write_summary` writes mode `record` (so no `test-summary-full.json`), the ledger line reads `- tests record passed=...`. `main` resets `RECORDING` at start like the other globals. `wait_background`: a summary with mode `record` is green when `references.copied` or `references.removed` is non-empty and it has no `error`, and prints the same `run_tests: record:` line; add `references` to `WAIT_STDERR_KEYS`.
6. Module docstring: the usage line `run_tests.py --task Tn --record [--fast PATHS | --full] [--env K=V] [--also F]` and one paragraph (#1176). docs/tools.md: two rows right after the row starting `` | `run_tests` --fast filter and uv env ``: `` | `run_tests --task Tn --record` (#1176) | `` (record env, the drop, sync back, the not-copied reasons, the exit codes, the isolate need) and `` | `run_tests` task trees and running siblings (#1179) | `` (report files count as Owns; a started sibling's named file is held).
7. Run the verify command plus tests/scripts/test_run_tests_exit_paths.py, tests/scripts/test_run_tests_fast_tree.py and tests/scripts/test_doc_contract.py: PASS.
**Test code:** named cases, exact values. Fixture: a scratch repo with `Tests/AppTests/CardTests.swift`, `Tests/AppTests/__Snapshots__/CardTests/testCard.1.png` = `v1` and `testOld.1.png` = `old`; plan T1 owns `Tests/AppTests/` (a folder entry: `nt.owns_match` does not recurse a trailing `**`, T1 report); test-cmd.json `{"language": "swift", "isolate": true}` whose `test` and `test_file` run a Python script that, when `SNAPSHOT_TESTING_RECORD` is `all`, writes `testCard.1.png` = `v2` and `testNew.1.png` = `new` in its cwd's `Tests/AppTests/__Snapshots__/CardTests/`, then prints `OUT` of tests/scripts/test_run_tests_plan_fallback.py.
- `test_record_copies_new_and_changed_references`: `--fast Tests/AppTests/CardTests.swift --task T1 --record` -> exit 0; root `testCard.1.png` = `v2`, `testNew.1.png` = `new`, `testOld.1.png` gone; summary `mode` `record`, `references` `{"copied": [card, new], "removed": [old], "not_copied": []}`.
- `test_record_without_fast_drops_nothing`: `--task T1 --record` -> `testOld.1.png` still `old`.
- `test_record_run_counting_no_test_keeps_old_references`: script exits 2 and prints nothing -> exit 1, `testOld.1.png` still `old`.
- `test_record_recorded_nothing_exits_1`: script writes nothing -> exit 1, summary `error` `record run recorded nothing under T1's Owns`.
- `test_record_writes_no_incident`: the Review Focus case.
- `test_record_with_passed_and_task_is_usage_error`: `--record --task T1 --passed 1 --command x` -> exit 2, stderr names `without --task`.
- `test_record_without_task_names_task`: `--record` alone -> exit 2, stderr has `--task Tn`.
- `test_record_env_default_and_override`: the script writes both variables to a file: default `all` and `all`; with `--env SNAPSHOT_TESTING_RECORD=missing`: `missing` and `missing`.
- `test_record_needs_isolated_stack`: test-cmd.json without `isolate` -> exit 2, stderr names `--env SNAPSHOT_TESTING_RECORD=all`.
- `test_record_full_writes_no_full_summary` and `test_record_background_wait_is_green`: the Review Focus cases.
- `test_tools_md_rows`: both rows sit right after the `--fast filter and uv env` row, in that order; the first names `--record`, `__Snapshots__`, `TEST_RUNNER_SNAPSHOT_TESTING_RECORD` and `isolate`, the second names `fleet report` and `started`.

## Review Focus

Package trees and run_tests: CLI library; file (copies and deletes only inside the task's Owns, never a root file changed meanwhile), state (started versus not started siblings; deletions only after a counted run), protocol (`--record` with and without `--task`). Each case is a named test in its task.

## Self-review

Coverage: #1176 Expected (owning task drops and re-records references and brings them back) -> T1 + T3; suggested `--task Tn --record` (main's ruling) -> T3; #1179 Expected (another running task's Owns or granted extra stays at the checkpoint) -> T2 via report files and named files, registered claims already held (B40). No placeholders. T2 and T3 share run_tests.py, so T3 waits for T2; T3's tests run T1's real file operations.
