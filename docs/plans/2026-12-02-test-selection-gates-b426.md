# B426: test selection gates (#1371, #1372, #1387)

**Goal:** Swift test selection keeps multi-line `@Suite` suites and maps a test target folder to the whole target, refusing a conflicting passthrough `--only`; run_tests reports a run killed while queued at a build gate as not started and leaves closed queue spans out of `--limit`; a tree run that lacks the caller's own files warns on its summary line; nested pytest.ini/conftest.py folders count as per-file import roots; a reviewer's mutation tree runs the task's test command.
**Architecture:** edits to existing scripts only (testcmd.py, run_tests.py, _pyrun.py, pyroots.py, commit_task.py) plus one docs/tools.md row; no new module.
**Tech stack:** Python 3 stdlib scripts, pytest via `sl run_tests`.
**Spec:** issues #1371, #1372, #1387 (each task quotes its issue's Expected).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/{testcmd,run_tests,mutate,_pyrun,pyroots,commit_task}.py, docs/tools.md, tests under tests/scripts/. Never edit a file another started batch holds: plan_tools.py, fleet.py, fleet_io.py, fleet_roles.py, backlog_*.py, findings.py, pt_review.py, autocommit.py, build_prime.py, finish.py, shape.py, guard_judge.py, worktree.py, hooks/rewrite-test-runs, skills/subagent-driven-development/SKILL.md, docs/fleet.md, pyproject.toml, any agents/*.md.
- Scripts keep their per-line `# O(...)` complexity comments on every code line you add; results stay on stdout in today's format, every new message goes to stderr; `uv run ty check` stays clean (tests/scripts/test_ty_check_1356.py).
- New test files end in the issue number (`..._1371.py`); each new test fails before its fix (report the red run).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b426-test-selection-gates/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Ruling: a --fast path that is a folder inside a Swift test target (its root folder included, e.g. `Tests/AppTests`) maps to the whole target (`-only-testing:AppTests`, maxapp `--only AppTests`); a bare target name already maps (researcher R2) (lead's ruling).
Ruling: a --fast run whose paths gave a test filter and whose passthrough (after `--`) holds `--only`, `--only=X` or `-only-testing:` exits 2 before any tree or run, no incident: refused rather than warned, since how the two filters combine is the tool's choice and it narrowed silently in #1371 (lead's ruling).
Ruling: a run the wall-clock limit killed whose output's last non-blank line is a build-gate wait line (`GATE_WAIT`) is not started: failed stays 0, exit 2, no incident (no code defect); a wait line followed by another non-blank line is a closed queue span that extends the limit by its length (lead's ruling).
Ruling: [scope] maxapp's local gate prints no line when it grants, so its queue time stays inside `--limit` until maxapp prints one (Follow-up for max-core); output read live only for file-backed runs (`run_captured`) (lead's ruling).
Ruling: a tree run warns, never fails, when it lacks the caller's own files: the --fast paths and the Owns of the caller's task (`--task`, else the fleet worker's label in the run's fleet.json, else a `--worker` value that is a plan task id); a fleet id beating `--worker` is named (lead's ruling).
Ruling: the nearest pytest.ini/conftest.py folders of a file are import roots for that file only, never in the global `import_roots` (two skill folders' same-named modules would collide) (lead's ruling).
Ruling: [scope] "every command of test-cmd.json": test-cmd.json holds one command (R5); the run's other command is a task's `cmd=`, which a mutation tree now runs (`--task Tn`, or the one task owning every --fast path); agents/package-reviewer.md stays unchanged (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  F["--fast paths"] --> TC["testcmd: suites, target folders"]
  TC --> RT["run_tests: filter, tree, limit"]
  RT --> PY["_pyrun.run_tree"]
  RT --> SUM["summary + summary_line"]
  PR["pyroots.config_roots"] --> CT["commit_task import check"]
  PR --> LINT["lint via owned_hint"]
  MT["mutation tree"] --> RT
```

## File structure

- skills/subagent-driven-development/scripts/testcmd.py: `_swift_scan` attribute join, `owning_test_target` folders (T1); `pythonpath_derived` in `sl testcmd` output (T2).
- skills/subagent-driven-development/scripts/pyroots.py, commit_task.py: per-file config roots (T2).
- skills/subagent-driven-development/scripts/run_tests.py: passthrough refusal, lacks-own warning (T3); mutation tree task command (T4); not-started result and queue spans (T5).
- skills/subagent-driven-development/scripts/_pyrun.py: `run_tree` live deadline hook (T5).
- docs/tools.md: the `run_tests` mutation tree row (T4).

## Task graph

```mermaid
flowchart LR
  T1[Swift suites and target folders]
  T3[passthrough only and lacks-own warning]
  T2[nested pytest roots]
  T4[mutation tree task command]
  T5[build gate queue]
  %% taskgraph
  T1 -->|hard| T2
  T3 -->|hard| T4
  T4 -->|hard| T5
```

Ruling: the three edges order tasks that edit the same file (testcmd.py; run_tests.py), not code a test runs (lead's ruling).

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T3 passthrough only and lacks-own warnin :t3, 0, 1079s
  T4 mutation tree task command :t4, 1079, 1068s
  T5 build gate queue :t5, 2147, 1079s
  section lane 2
  T1 Swift suites and target folders :t1, 0, 1063s
  T2 nested pytest roots :t2, 1063, 1113s
```

critical path: T3 → T4 → T5 (53.8 min) · peak width 2 · predicted build 53.8 min · predicted total ≈ 80.3 min

## Swift selection

### T1 Swift suites and target folders · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/testcmd.py, tests/scripts/test_testcmd_swift_select_1371.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 110 LOC, fast tests)
**Consumes:** none
**Produces:** testcmd.swift_suites(text: str) -> list[str] · testcmd.owning_test_target(path: str, targets: set[str], members: dict | None = None, is_dir: bool = False)
**Review Focus:** `test_multiline_suite_attribute`, `test_target_folder_maps_to_target` (state, encoding)
**Test code:** in tests/scripts/test_testcmd_swift_select_1371.py:
- `test_multiline_suite_attribute`: `swift_suites("@Suite(\n    .enabled(if: Flag.on)\n)\nstruct Name {\n    @Test func a() {}\n}\n") == ["Name"]`.
- `test_closing_paren_on_decl_line`: `"@Suite(\n  .serialized\n) struct Name {\n  @Test func a() {}\n}\n"` gives `["Name"]`; `"@Suite(.serialized,\n  .tags(.x)) final class Old: XCTestCase {\n  func testA() {}\n}\n"` gives `["Old"]`.
- `test_paren_in_string_not_counted`: `"@Suite(\"a ( b\")\nstruct S {\n  @Test func a() {}\n}\n"` gives `["S"]` (strip_swift blanks the string first).
- `test_target_folder_maps_to_target`: a SwiftPM fixture (Package.swift with `.testTarget(name: "AppTests")`, `Tests/AppTests/ATests.swift` declaring `struct ATests` with one `@Test`) and test-cmd.json `{"language":"swift","test":"maxapp test {only_testing}"}` with `maxapp` treated as a maxapp command: `resolve(root, ["Tests/AppTests"])["command"]` holds `--only AppTests` and no `/ATests`; `unfiltered_paths(root, ["Tests/AppTests"]) == []`; `Tests/AppTests/` (trailing slash) the same.
- `test_non_target_folder_still_unmapped`: `unfiltered_paths(root, ["Sources/App"]) == ["Sources/App"]`.
**Steps:** 1 write the tests, 2 run: FAIL, 3 in `_swift_scan` join an `@` line with more `(` than `)` with the following lines until the depth is 0 (join with a space; the joined text then takes the existing attribute and declaration path; a declaration's reported line stays its own line), 4 `owning_test_target(..., is_dir=True)` treats every path part as a folder (deepest first, membership `dirs` and the `Tests/<Target>` and `*Tests` fallbacks alike); `xcode_only_testing` and `swift_names` pass `is_dir=(root / rel).is_dir()`, 5 run: PASS, plus tests/scripts/test_testcmd_suites_510.py, test_testcmd_swift_strip.py, test_testcmd_xcode_suites.py, test_run_tests_swift_only_testing.py, test_testcmd_unfiltered_paths_1119.py, test_testcmd_names_597.py, test_testcmd_maxapp_627.py.
**Notes:** `_swift_scan` also feeds `swift_types` (failure_sites.py): the join must keep its entries. Check how test_testcmd_maxapp_627.py makes `maxapp` count as a maxapp command in a fixture and do the same. #1371 Expected: "attributes spanning lines are joined by parenthesis depth"; "a folder or target name maps to `--only <Target>`".

## Run selection warnings

### T3 passthrough only and lacks-own warning · Complexity 4 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_passthrough_only_1371.py, tests/scripts/test_run_tests_lacks_own_1372.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 170 LOC, fast tests)
**Consumes:** none
**Produces:** run_tests.passthrough_only(passthrough: list[str]) -> str | None · run_tests.caller_owns(info: dict, task: str | None, worker: str | None, fleet_label: str | None, paths: list[str]) -> tuple[str | None, list[str]]
**Review Focus:** `test_passthrough_only_refused`, `test_green_tree_run_warns_lacking_own`, `test_worker_flag_ignored_named` (protocol, state)
**Test code:** tests/scripts/test_run_tests_passthrough_only_1371.py:
- `test_passthrough_only_detected`: `passthrough_only(["--only", "App/X"]) == "--only App/X"`, `passthrough_only(["--only=App"]) == "--only=App"`, `passthrough_only(["-only-testing:App"]) == "-only-testing:App"`, `passthrough_only(["-v"]) is None`.
- `test_passthrough_only_refused`: a fixture whose test-cmd.json is `{"language":"swift","test":"sh -c 'echo ran' {only_testing}"}` (or the fixture style test_run_tests_swift_only_testing.py uses) and a mapped test file: `run_tests --fast <file> -- --only App` exits 2, stderr names the passthrough `--only App`, says the --fast paths already select the tests and to pass the target as a --fast path (`--fast Tests/<Target>` or `--fast <Target>`); the command never ran; no incident line.
- `test_passthrough_without_fast_filter_runs`: `--full -- --only App` is not refused by this check.
tests/scripts/test_run_tests_lacks_own_1372.py (fixture style of test_run_tests_tested_818.py / test_run_tests_worker_flag_826.py: isolated stack, a plan with unfinished T1 owning `src/a.py`, `src/a.py` dirty):
- `test_caller_owns`: `caller_owns({"T1": {"owns": ["src/a.py"]}}, None, None, "T1", ["tests/t.py"]) == ("T1", ["src/a.py", "tests/t.py"])`; label `"T1,T2"` takes both tasks' owns; label `"rev-T1"` or `None` with worker `"W3"` gives `(None, ["tests/t.py"])`; worker `"T1"` (a plan task id) gives `("T1", [...])`.
- `test_green_tree_run_warns_lacking_own`: env `SUPERLITE_FLEET_WORKER=W3` (fleet.json label `T1`), `run_tests --fast tests/t.py` (green): exit 0; stderr has a `run_tests: WARNING:` line naming `src/a.py`, `T1` and `--task T1`; summary `warning` holds it; summary `lacks_own == {"task": "T1", "files": ["src/a.py"]}`; `run_tests --wait`'s summary line ends with `; WARNING: tested without your changes to 1 file (src/a.py); rerun with --task T1`.
- `test_no_warning_when_tree_holds_own`: with `--task T1` no `lacks_own` key.
- `test_worker_flag_ignored_named`: fleet worker W3 passing `--worker T1`: stderr `run_tests: --worker T1 ignored: fleet worker W3 tests in tree worker-W3`.
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement: refuse right after the --fast filter is known (near the `drop_unfiltered` call), compute own lacks after `lacks` (near `TESTED = ...`), add the `lacks_own` key in `write_summary` from `TESTED`, extend `summary_line`, 4 run: PASS plus test_run_tests_tested_818.py, test_run_tests_worker_flag_826.py, test_isolated_review_builds_479.py, test_run_tests_wait_trim_1085.py, test_run_tests_swift_only_testing.py.
**Notes:** the fleet label: `.superlite/fleet.json` `workers[<SUPERLITE_FLEET_WORKER>]["label"]` (read only; fleet.py belongs to another batch), split on commas, kept when a plan task id. `owns_match` is `nt.owns_match`. The worker-ignored line comes from `worker_tree_name`'s caller, once. #1372 Expected: "when the lacking files include files the caller edited or the named task owns, warn on the summary line or fail; say that --worker was ignored". #1371 Expected: "a passthrough --only that conflicts with the --fast filter is refused or warned".

## Import roots

### T2 nested pytest roots · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/pyroots.py, skills/subagent-driven-development/scripts/commit_task.py, skills/subagent-driven-development/scripts/testcmd.py, tests/scripts/test_pyroots_config_roots_1387.py, tests/scripts/test_commit_task_config_roots_1387.py
**Components:** 3
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (3 components, about 150 LOC, fast tests)
**Consumes:** none
**Produces:** pyroots.config_roots(root, rel: str) -> list[str]
e.g. `config/skills/a/pytest.ini` = `[pytest]` and rel `config/skills/a/tests/test_x.py` -> `["config/skills/a"]`
e.g. plus `config/skills/a/tests/conftest.py` and pytest.ini `pythonpath = src` -> `["config/skills/a/tests", "config/skills/a/src", "config/skills/a"]`
e.g. only the repo root's pytest.ini, or no config -> `[]`
**Review Focus:** `test_two_skills_same_module_name` (state, file)
**Test code:** tests/scripts/test_pyroots_config_roots_1387.py: the three e.g. cases as `test_config_roots_*`; `test_conftest_only`: `lib/x/conftest.py`, rel `lib/x/t/test_a.py` -> `["lib/x"]`; `test_owned_hint_nested_ini_no_warning`: `config/skills/a/pytest.ini`, `config/skills/a/helper.py`, `config/skills/a/tests/test_x.py` (`from helper import A`): `owned_hint(root, "config/skills/a/tests/test_x.py", [])` is None, and not None once pytest.ini is removed; `test_import_roots_skip_nested`: `import_roots(root, None)` holds no `config/skills/a`; `test_testcmd_output_pythonpath_derived`: `sl testcmd --root <fixture>` with skills a and b (each with pytest.ini) prints JSON whose `pythonpath_derived == ["config/skills/a", "config/skills/b"]`; without nested pytest.ini the key is absent.
tests/scripts/test_commit_task_config_roots_1387.py (fixture style of test_commit_task_pythonpath_712.py): `test_two_skills_same_module_name`: skills a and b each with pytest.ini, `helper.py` (`A = 1` / `B = 2`) and `tests/test_x.py` (`from helper import A` / `from helper import B`), one task owning all six: commit_task commits it; `test_no_config_still_hints`: the same files under `config/skills/c` without pytest.ini fail the import check with today's pythonpath hint.
**Steps:** 1 write the tests, 2 run: FAIL, 3 `config_roots`: walk up from the file's folder to below the repo root; collect each folder holding conftest.py (nearest first); stop at the first folder holding pytest.ini and add its `[pytest]` `pythonpath` entries (resolved against it, kept inside the repo, file order), then that folder; drop duplicates, 4 `owned_hint` checks with `roots + config_roots(root, rel)`, 5 commit_task's import driver gets a `{rel: [roots]}` map (an env variable, as `SUPERLITE_IMPORT_SCRIPTS` is passed): per file it puts that file's roots first on `sys.path`, names the module from the longest of them holding the file, then removes them again and drops `sys.modules` entries whose `__file__` lies under them, 6 `sl testcmd` (its `main`, not `resolve`) adds `pythonpath_derived`: every folder below the root holding a pytest.ini (depth at most 8, skipping dot folders, node_modules, .venv, __pycache__, .build), sorted; `--write` unchanged, 7 run: PASS plus test_pyroots.py, test_pyroots_hint_712.py, test_pyroots_packages.py, test_lint_pythonpath_712.py, test_commit_task_pythonpath_712.py, test_testcmd_pythonpath_only_712.py, test_testcmd_write_pytest_1302.py.
**Notes:** lint's warning (plan_tools.pythonpath_warnings, another batch's file) calls `owned_hint`, so step 4 fixes lint with no plan_tools edit. pt_review joins `import_roots` into PYTHONPATH (another batch's file): leave it. #1387 Expected: "testcmd/lint derive pythonpath roots from the nearest pytest.ini or conftest.py of owned files (or `testcmd --write` offers them)".

## Mutation tree

### T4 mutation tree task command · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, docs/tools.md, tests/scripts/test_run_tests_mutate_1178.py, tests/scripts/test_run_tests_mutate_task_1387.py
**Components:** 2
**LOC owned:** 130
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 130 LOC, fast tests)
**Consumes:** none
**Produces:** run_tests.mutation_task(plan: str, paths: list[str]) -> str | None
e.g. a plan whose T2 owns `tests/py/test_a.py` with `**Tests:** fast cmd=uv run pytest tests/py`: `mutation_task(plan, ["tests/py/test_a.py"]) -> "T2"`
e.g. a path no task owns, paths of two tasks, or an owner without `cmd=` -> `None`
**Review Focus:** `test_mutate_tree_runs_task_cmd`, `test_mutate_tree_task_keeps_state_in_tree` (state, protocol)
**Test code:** tests/scripts/test_run_tests_mutate_task_1387.py (fixture style of test_run_tests_mutate_1178.py): the two e.g. cases; `test_mutate_tree_runs_task_cmd`: plan T1 owning `src/b.py` with `**Tests:** fast cmd=echo ran > ran.txt`; in the tree `run_tests --fast src/b.py --task T1` exits 0, `<tree>/ran.txt` exists, `<project>/ran.txt` does not, no `.superlite/trees` folder appears; `test_mutate_tree_task_keeps_state_in_tree`: the project's incidents, ledger and summaries stay byte-identical; `test_mutate_tree_owner_task_implied`: the same run without `--task` runs the cmd and stderr has `run_tests: mutation tree: src/b.py belong to T1; runs its test command`; `test_mutate_tree_task_refuses_tree_flags`: `--task T1 --also x`, `--task T1 --record` and `--task T1 --affected` each exit 2 with `run_tests: a mutation tree runs in place: drop <flag>`; `test_mutate_tree_unowned_path_keeps_project_command`; `test_docs_mutation_row_names_task`: docs/tools.md's `run_tests` mutation tree row holds ``--task Tn`` and ``cmd=`` and no longer says `` `--task` exits 2``. In test_run_tests_mutate_1178.py drop `test_mutate_tree_refuses_task` (replaced).
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement: drop the refusal; in a mutation tree `--task` selects the task's command only (`task_cmd_spec`), never a task tree, `free_disk` for it or a task ledger or incident write outside the tree; the plan is `--plan`, else the project's `.superlite/stable.json` plan, else `<project>/.superlite/plan.md`; without `--task`, `mutation_task` picks the task, 4 docs/tools.md row `run_tests` mutation tree (#1178): replace "`--task` exits 2" with the new rule (#1387), and the module docstring of run_tests.py likewise, 5 run: PASS plus test_run_tests_mutate_1178.py, test_mutate_1178.py, test_docs_mutate_1178.py, test_docs_reviewer_mutation_1097.py, test_run_tests_cold_1205.py.
**Notes:** the tree's project: `mutate.tree_of` / `enter_mutation_tree`. #1387 Expected: "the mutation tree runs every command of test-cmd.json and accepts --task".

## Build gate

### T5 build gate queue · Complexity 5 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, skills/subagent-driven-development/scripts/_pyrun.py, tests/scripts/test_run_tests_gate_queue_1372.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 5 min (2 components, about 170 LOC, fast tests)
**Consumes:** none
**Produces:** run_tests.not_started(text: str) -> str | None · run_tests.QueueSpans.feed(now: float, chunk: str) -> None · run_tests.QueueSpans.closed() -> float · _pyrun.run_tree(cmd, timeout=None, extend=None, **kw)
e.g. `not_started("x\nmaxapp: waiting for the build gate (cpu; 2 running, 1 waiting)\n") -> "maxapp: waiting for the build gate (cpu; 2 running, 1 waiting)"`
e.g. `not_started("maxapp pool: waiting for a build slot (local 2 of 2 in use)\nmaxapp pool: running on mini\n") -> None`; `not_started("") -> None`
e.g. `q.feed(0, "job.sh: waiting for a free job slot\n"); q.feed(5, "collected 3 items\n"); q.closed() -> 5.0`; a wait line with no later line -> `0.0`
**Review Focus:** `test_limit_kill_while_queued_is_not_started`, `test_closed_queue_span_not_counted` (state, numeric)
**Test code:** tests/scripts/test_run_tests_gate_queue_1372.py: the e.g. cases (QueueSpans also: a line split over two feeds, two spans add); `test_run_tree_extend`: `run_tree(["sh","-c","sleep 2; echo done"], timeout=1, extend=lambda: 5.0, capture_output=True)` returns rc 0 with `done`; `extend=lambda: 0.0` raises `subprocess.TimeoutExpired`; `test_limit_kill_while_queued_is_not_started`: test-cmd.json `test` = `sh -c 'echo "maxapp: waiting for the build gate (cpu; 1 running, 1 waiting)" >&2; sleep 30'`, `run_tests --full --limit 2`: exit 2, summary `passed == 0`, `failed == 0`, `not_started` holds the wait line, `--wait`'s summary line starts `tests (full): not started`, no new incidents.jsonl line; `test_limit_kill_after_output_stays_failed`: wait line, then `building`, then `sleep 30`: today's wall-clock limit result (failed 1, incident); `test_closed_queue_span_not_counted`: `echo "maxapp pool: waiting for a build slot (local 2 of 2 in use)" >&2; sleep 2; echo "maxapp pool: running on mini" >&2; sleep 2; echo ok` with `--limit 3`: exit 0, green.
**Steps:** 1 write the tests, 2 run: FAIL, 3 `GATE_WAIT = re.compile(r"\bwaiting for (?:the build gate|a build slot|this checkout's build lock|a free job slot)\b")`; `QueueSpans`: a wait line opens a span, the next non-blank line that is no wait line closes it, `closed()` sums closed spans, 4 `run_tree` with `extend` waits in steps of at most 1 s and kills the tree once elapsed minus `extend()` passes `timeout`; without `extend` unchanged, 5 `run_captured` passes an `extend` that reads the two temp files' new bytes into one `QueueSpans`, 6 the `LimitHit` handler: `not_started(text)` gives the not-started summary (error `not started: queued at the build gate when the wall-clock limit (S s) stopped the run: <line>`, `write_summary` adds no failure for it, no incident, exit 2, one stderr line saying no test ran and to rerun when the gate is free); `summary_line` prints `not started` instead of counts, 7 run: PASS plus test_run_tests_limit_489.py, test_run_tests_output_501.py, test_run_tests_remote_638.py, test_run_tests_wait_line.py, test_run_tests_build_error_912.py.
**Notes:** pipe-backed runs (`Gate.run`) keep a plain timeout. #1372 Expected: "a distinct not-started/queued result instead of a failed test, and queue time excluded where the command reports it".
