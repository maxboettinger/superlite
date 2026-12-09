# B541: run_tests names the worktree it tested; --full predicts from its own command's history (#1372, #1703)

**Goal:** (1) a `--task`, fleet worker or `--worker` run that tests the run root (no isolated tree) says so on its summary line and stderr, so a caller never mistakes it for a task checkpoint run (#1372, reopened); the maxapp gate's new grant line closes a queue span (#1372, first half). (2) A `--full` run's prediction comes from `run_min` or from this command's own suite-time rows, never from the median of every command's ledger lines; with neither there is no prediction (#1703).
**Architecture:** run_tests.py only, plus docs. T1 adds a `worktree` summary key that `tested_tail` renders; T2 gives `predicted_length` a `command` argument that reads `suite_time` rows for full runs, and the background child rewrites its `.meta` prediction once it knows its command.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** docs/plans/2026-12-09-run-tests-worktree-tail-full-prediction-b541.md (this file, section Design); issues #1372, #1703.
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Edges:** hard
LAYERS: unit

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/run_tests.py, docs/tools.md, docs/testing.md, docs/fleet.md, tests/scripts/test_run_tests_worktree_tail_1372.py, tests/scripts/test_run_tests_full_predict_1703.py, and an existing test file only to update a pin your change breaks (name it in your report). Never edit any other file; other batches hold them.
- Every new or changed code line in skills/subagent-driven-development/scripts/*.py keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Existing tests stay green, in particular tests/scripts/test_run_tests_tested_818.py, test_run_tests_lacks_own_1372.py, test_run_tests_gate_queue_1372.py, test_run_tests_task_cmd_1579_1617.py, test_run_tests_wait_timeout_823.py, test_run_tests_cold_1205.py, test_run_tests_cold_trees_1215.py, test_run_tests_suite_time_1509.py, test_predict_live_605.py, test_docs_b268_fleet.py, test_docs_b268_tools.py, test_docs_tools_1106.py and every other tests/scripts/test_docs_*.py file.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b541-run-tests-queue-and-tree-warning/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

**#1372, reopened case (cause).** The 1.9.33 report ("run_tests --fast --task T3 reported 86 passed while a fixer's hand revert sat in the worktree; the run used the task checkpoint") came from a shell project with no `"isolate"`: the run had no task tree and tested the worktree (its summary has no `tree` key). It ran only T3's `**Tests:** cmd=` and printed `--fast paths are not passed to T3's **Tests:** cmd=`; the reverted fix's red test sat in T1's suite, which the fixer passed as a `--fast` path. Since B506 (1.9.48) the summary line names such paths (`--fast paths not run: ...`, #1579). What is still missing: nothing on the summary line says the run tested the worktree, so the caller guesses "task checkpoint". An isolated tree run already names its tree (`tree .superlite/trees/Tn`) and its drift on green runs.
**Fix:** a run with a caller key (`--task Tn` outside a mutation tree, a non-lead fleet worker id, or `--worker NAME`) that runs without an isolated tree (python built-in runner, or a test-cmd.json command without `"isolate": true`) writes summary key `"worktree": true`; `tested_tail` renders it first as `tested the worktree (no isolated tree)`, so the summary line and the `--wait` line end with it, and stderr prints `run_tests: tested the worktree (no isolated tree)`. Plain runs (no caller key) and tree runs are unchanged.
**#1372, gate queue:** max-core's build gate now prints `maxapp: build gate granted after N s` when a queued job starts. `QueueSpans` closes a span on any later non-wait line, so the local gate's queue time already leaves `--limit`. T1 pins that with a test; no code change.

**#1703 (cause).** `predicted_length(root, "full")` takes `run_min` from test-cmd.json, else the median of `- tests full ... seconds=` lines from every checkout's ledgers (`predict_live.ledger_paths`, 20 files). Those lines carry no command, so a project whose batches set their own test commands (max-core) gets a median of other commands' runs: 24 s for a command that ran about 10 min.
**Fix:** for mode `full`, `predicted_length(root, mode, command)` keeps `run_min` (the project's own statement for its config), else reads `suite_time` rows (`$SUPERLITE_HOME/suite-times.jsonl`, written by green plain full runs on a clean tree) whose `repo`, `host` and `command` equal this run's, leaves out carried copies (rows with a `from` key), and returns the median `seconds` of the newest 5 (file order) with source `median of N suite-time run(s) of this command`; with no such row, or without a command, `(None, None)`. The ledger median stays for `fast`. The parent of a `--background` run builds the same command key the child records (`suite_key`) for a plain full run and writes `.meta` before it spawns the child, so `--wait` sizes its deadline from it from the start; a `--task`, `--env`, `--destination` or mutation full run gets `run_min` or no prediction.

Ruling: [scope] #1372: the reopened case needs no change to which files a run tests (it tested the worktree; the paths it skipped are named since #1579); this batch adds the missing "tested the worktree" text instead of a byte check of the run root (lead's ruling).
Ruling: no drift check for run-root runs: other workers edit the shared run root during a run, so a root drift list would name their edits; isolated trees keep their drift list (lead's ruling).
Ruling: [scope] #1703: a full run predicts from `run_min` or this command's own green plain full runs (suite-time rows, newest 5, same repo and host); the mixed ledger median no longer predicts a full run; `predict_live.project_tests` and the plan forecast stay unchanged (lead's ruling).
Ruling: `--full --task` runs and fast runs keep their current prediction sources: suite-time rows hold only plain full runs (lead's ruling) (superseded)
Ruling: a full run never predicts from the ledger median: a plain full run from `run_min` or its own suite-time rows (carried copies left out), a `--task`, `--env`, `--destination` or mutation full run from `run_min` only; fast runs keep the ledger median; the parent writes `.meta` before it spawns the child, from the same command key the child records (plan pass astra-1 to astra-5, sol-1 to sol-4, lead's ruling).
Ruling: `suite_key(a, spec)` keeps its declared call and gains two optional parameters, `argv` (the runner argv the child already built) and `junit` (its report path), so the child asks the runner once and the key never depends on the temp path's quoting (final review round 2, FR2-2; lead's ruling).
Ruling: T3 carries T1's plan-pass follow-ups (no worktree text on a run that never started, the pytest stderr line, a `--worker --background` test, the docs order) since T1 was already dispatched (lead's ruling).
Ruling: sequential - T1, T2 and T3 all edit run_tests.py; T2 waits for T1's commit and T3 for T2's (lead's ruling).

```mermaid
flowchart LR
  RUN["run_tests --task / worker run"] -->|no isolated tree| WK["summary worktree: true"]
  WK --> TT["tested_tail: tested the worktree"]
  BG["--full --background parent"] -->|suite_key| PL["predicted_length(root, full, command)"]
  ST["suite-times.jsonl rows"] --> PL
  PL -->|before the spawn| META[".meta"]
  CH["background child"] -->|same suite_key| ST
  META --> WT["--wait length and timed-out text"]
```

## File structure

- skills/subagent-driven-development/scripts/run_tests.py: `worktree` key and its tail (T1, T3); `predicted_length` command rows, `suite_key`, meta before the spawn (T2).
- docs/fleet.md: the worktree tail next to the tree tail line (T1, T3).
- docs/tools.md, docs/testing.md: the `predicted_from` sources for full runs (T2).
- tests/scripts/test_run_tests_worktree_tail_1372.py (T1), tests/scripts/test_run_tests_full_predict_1703.py (T2).

```mermaid
flowchart LR
  T1[worktree tail]
  T2[full prediction from own rows]
  T3[worktree tail follow-ups]
  %% taskgraph
  T1 --> T2
  T2 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 worktree tail :t1, 0, 495s
  T2 full prediction from own rows :t2, 495, 505s
  T3 worktree tail follow-ups :t3, 1000, 482s
```

critical path: T1 → T2 → T3 (24.7 min) · peak width 1 · predicted build 24.7 min · predicted total ≈ 43.9 min

### T1 worktree tail · Complexity 4 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, docs/fleet.md, tests/scripts/test_run_tests_worktree_tail_1372.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Consumes:** tested_tail(data: dict) -> str (existing) · summary_line(data: dict) -> str (existing) · worker_tree_name(env=None, worker=None) -> str | None (existing) · QueueSpans (existing)
**Produces:** none (summary key `worktree` and its tail text; no new name other tasks call)
**Review Focus:** state, protocol. `test_tested_tail_worktree_examples`: `tested_tail({"worktree": True}) == "tested the worktree (no isolated tree)"`; `tested_tail({"worktree": True, "result_bundles": ["r.xcresult"]}) == "tested the worktree (no isolated tree); result bundle r.xcresult"`; `tested_tail({}) == ""`. `test_task_run_in_root_names_worktree`: a project with test-cmd.json `{"language": "go", "isolate": false, "test": "true", "test_file": "true {files}"}` and a plan whose T1 owns `src/a.go`; `--fast src/a_test.go --task T1 --plan <plan>`: exit 0, summary `worktree` is True and has no `tree` key, `summary_line(summary)` ends with `; tested the worktree (no isolated tree)`, stderr holds `run_tests: tested the worktree (no isolated tree)`. `test_reported_case_names_paths_not_run_and_worktree`: shell project without isolate, plan T3 `**Tests:** fast cmd=bash tests/a_test.sh` (a script that exits 0), `--fast tests/b_test.sh --task T3`: the summary line holds `--fast paths not run: tests/b_test.sh` and ends `tested the worktree (no isolated tree)`. `test_fleet_worker_run_names_worktree`: same project, no `--task`, env `SUPERLITE_FLEET_WORKER=W3` and an implementer role (as test_run_tests_lacks_own_1372.py's `fleet` helper sets it): the tail is present. `test_plain_run_has_no_worktree_tail`: the same `--fast` run with no `--task`, no worker env and no `--worker`: no `worktree` key, no `tested the worktree` text. `test_tree_run_keeps_tree_tail`: `"isolate": true` with `--task T1`: summary has `tree` `.superlite/trees/T1` and no `worktree` key. `test_python_task_run_names_worktree`: a pytest project (one passing `test_ok.py`, no test-cmd.json) run with `--fast test_ok.py --task T1 --plan <plan>`: `worktree` is True. `test_gate_grant_line_closes_span`: `QueueSpans` fed `GATE` (the wait line test_run_tests_gate_queue_1372.py uses) at 0.0 and `maxapp: build gate granted after 30 s` at 30.0: `closed() == 30.0`, `waiting()` is False; `not_started(GATE + "\nmaxapp: build gate granted after 30 s\n") is None`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 docs/fleet.md: after the `- A run in a tree prints ...` bullet, one bullet: a `--task`, fleet worker or `--worker` run without an isolated tree ends its summary line, its `--wait` line and its `run_tests:` stderr line with `tested the worktree (no isolated tree)` (#1372).
**Notes:** Set the key in a module global the way `TESTED` is set (main clears it per run; `write_summary` writes `"worktree": true` only when set), in both the test-cmd.json command path (inside `if not spec["python"]`, when `tree` stays None) and the built-in pytest path. The caller key is `a.task` after the mutation check (a mutation run sets `a.task = None`) or `worker_tree_name(worker=a.worker)` when the run is not in a mutation tree. In `tested_tail` put the worktree part first. The stderr line after the run prints `run_tests: ` plus the tail for root runs too (today it prints only when `tail` is non-empty; keep the `tested ` prefix for tree runs only). Add `"worktree"` to `WAIT_STDERR_KEYS` only if `--wait`'s stdout JSON pins elsewhere stay green. Copy test project helpers from tests/scripts/test_run_tests_task_cmd_1579_1617.py (`setup`, `run`) and test_run_tests_lacks_own_1372.py (`fleet`).

### T2 full prediction from own rows · Complexity 5 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, docs/tools.md, docs/testing.md, tests/scripts/test_run_tests_full_predict_1703.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Consumes:** suite_time.load(path: Path) -> list[dict] (existing) · suite_time.default_path() -> Path (existing) · state.git_root(path) (existing) · state.common_dir(path) (existing) · predict_live.project_tests(root, cfg) -> dict (existing) · write_run_meta(...) (existing) · fast_spec(paths, quiet=False) -> dict | None (existing) · testcmd.python_command(root, paths, marker, junit) -> list[str] (existing)
**Produces:** run_tests.predicted_length(root: str | Path, mode: str, command: str | None = None) -> tuple[float | None, str | None] · run_tests.suite_key(a: argparse.Namespace, spec: dict) -> str
e.g. predicted_length(root, "full", "cmd A") with rows cmd A 600.0, 620.0, 640.0 and cmd B 24.0 for this repo and host, no run_min -> (620.0, "median of 3 suite-time runs of this command")
e.g. predicted_length(root, "full") with three `- tests full ... seconds=24.0` ledger lines and no run_min -> (None, None)
e.g. predicted_length(root, "full", "cmd A") with test-cmd.json `"run_min": {"full": 4}` -> (240.0, "run_min in test-cmd.json")
**Review Focus:** numeric, state, file. `test_full_ignores_ledger_of_other_commands`: ledger with three full lines of 24.0 s and no cmd A row: `predicted_length(root, "full", "cmd A") == (None, None)`; the second e.g. `test_full_from_own_rows`: the first e.g. (rows written with `suite_time.record` under `SUPERLITE_HOME=tmp`, repo `str(state.common_dir(state.git_root(root)))`, host `socket.gethostname()`). `test_full_newest_five`: seven cmd A rows with seconds 10.0 to 70.0 in file order -> `(50.0, "median of 5 suite-time runs of this command")`. `test_full_one_row_wording`: one row 90.0 -> `(90.0, "median of 1 suite-time run of this command")`. `test_full_skips_carried_rows`: one row 100.0 plus three copies with a `from` key and seconds 100.0, then one row 300.0 -> `(200.0, "median of 2 suite-time runs of this command")`. `test_full_other_host_or_repo_ignored`: a cmd A row with host `elsewhere`, one with repo `/other/.git` -> `(None, None)`. `test_run_min_wins`: the third e.g., with cmd A rows present. `test_fast_unchanged`: three `- tests fast passed=3 failed=0 skipped=0 seconds=30.0` ledger lines -> `predicted_length(root, "fast") == (30.0, "median of 3 ledger runs")`. `test_suite_key_configured`: spec command `echo 1 passed` with pass-through `-x` -> `"echo 1 passed -- -x"`; without pass-through -> `"echo 1 passed"`. `test_background_full_meta_configured`: a clean committed tmp repo (helpers of tests/scripts/test_run_tests_suite_time_1509.py) with a configured command that prints `1 passed`: one foreground `--full` records its row; then `--full --background` writes `.meta` before its child starts with `predicted` equal to that row's seconds and `predicted_from == "median of 1 suite-time run of this command"`. `test_background_full_meta_builtin_pytest`: the same with a pytest project and no test-cmd.json command (the built-in runner): the parent's key equals the row's `command`, so `.meta` `predicted` is that row's seconds. `test_background_full_meta_none_without_rows`: an empty `SUPERLITE_HOME`: `.meta` `predicted` is None. `test_background_task_full_no_ledger_median`: `--full --task T1 --background` with three full ledger lines and no run_min: `.meta` `predicted` is None. `test_background_env_full_no_rows`: `--full --env K=V --background` with a matching row: `.meta` `predicted` is None.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 docs: in docs/tools.md's `run_tests --wait` sentence, `predicted_from` becomes `run_min in <file>`, `median of N ledger runs` (fast) or `median of N suite-time runs of this command` (plain full: the newest 5 green plain full runs of the same command, repo and host, carried rows left out), and a full run with neither, or a `--task`, `--env`, `--destination` or mutation full run without run_min, has none (#1703); fix any sentence in docs/testing.md that says a full run's wait uses the ledger median.
**Notes:** `suite_key(a, spec)` is the one place that builds the suite-time command key, used by both suite-time recording sites in `run()` (today near `suite_start` and in the built-in pytest block) and by the parent: for a test-cmd.json command, `spec["command"]` plus ` -- <shlex.join(pass-through)>` when there are pass-through words; for the built-in runner, `shlex.join([*testcmd.python_command(Path("."), [], a.marker, J), *pass-through])` with `J` the junit path, then `J` replaced by `{junit}` (the parent passes a fixed placeholder path such as `/tmp/superlite-junit.xml`, the child its temp path; both strings must match). In `start_background`, write `.meta` before `pyrun.spawn_detached` (keep the pid write after it); for a plain full run pass `suite_key(a, fast_spec([], quiet=True))` as `command` (any error: no command); plain means the pre-run parts of `suite_time_eligible`: label full, no `--task`, no worker tree, no `--env`, no `--record`, no mutation tree, no `--destination` (factor them into one helper both use). In `predicted_length`, use `project_tests`' minutes only when `<mode>_source` is not `history` for `full`; then read `suite_time.load(suite_time.default_path())` rows with `repo == str(state.common_dir(top))` (`top = state.git_root(Path(root))`), `host == socket.gethostname()`, `command == command`, no `from` key, `seconds` a number above 0; median of the last 5. `fast` keeps today's history median. Any error returns `(None, None)`. Keep `write_run_meta`'s cold factor path.

### T3 worktree tail follow-ups · Complexity 3 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, docs/fleet.md, tests/scripts/test_run_tests_worktree_tail_1372.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Model:** sonnet
**Consumes:** tested_tail(data: dict) -> str (existing) · summary_line(data: dict) -> str (existing) · write_summary(...) (existing)
**Produces:** none (follow-ups of T1 from the plan pass: astra-6, astra-7, astra-8, sol-6, sol-7)
**Review Focus:** state, protocol. `test_queued_task_run_has_no_worktree_tail`: as test_run_tests_gate_queue_1372.py's `test_limit_kill_while_queued_is_not_started` (a command that only prints the gate wait line, `--limit` short), run with `--task T1` and a plan: the summary has `not_started` and no `worktree` key; the `--wait` line of the same run started with `--background` holds `not started` and no `tested the worktree`. `test_pytest_task_run_prints_worktree_line`: a pytest project (one passing `test_ok.py`) run in the foreground with `--fast test_ok.py --worker rev-1`: stderr holds `run_tests: tested the worktree (no isolated tree)` and the summary `worktree` is True. `test_worker_background_wait_names_worktree`: the configured-command project of T1's tests run with `--fast <test file> --worker rev-1 --background`, then its `--wait`: the `--wait` stderr summary line ends with `tested the worktree (no isolated tree)`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 docs/fleet.md: the T1 bullet says the run's summary line, `--wait` line and `run_tests:` stderr line hold `tested the worktree (no isolated tree)`, followed by the result bundle part when there is one.
**Notes:** `write_summary` leaves `worktree` out when `queued` is set (a run that never started tested nothing). The built-in pytest path prints `run_tests: tested the worktree (no isolated tree)` on stderr once the run finished, as the configured-command path does.

## Review Focus

run_tests (CLI): protocol (summary line and stderr text), state (module globals cleared per run, meta rewrite keeps keys), numeric (median of the newest 5, seconds above 0), file (suite-times.jsonl read only).
**Probe entry:** none (run_tests runs as a subprocess in tmp repos; `predicted_length` takes a root folder and needs prepared files)

## Self-review

Coverage: #1372 (worktree tail, grant line pin) in T1, #1703 in T2. No placeholders. T2's run_tests.py edits ride on T1's commit (hard edge, sequential ruling). Probe entry none with reason.
