# B549: three tests stop depending on the caller's environment (#1773, #1779, #1790)

**Goal:** three unit tests pass in any process order and on any fleet machine: `test_pid_alive_on_windows_never_signals` (#1773), `test_shared_setup_change_runs_the_whole_suite` (#1779) and `test_checkpoint_leaves_branch_index_and_tree_alone` (#1790).
**Architecture:** test-only change. Each test file stops passing on the part of the caller's environment that changes its result: the import order of `opinion_cleanup`, the `SUPERLITE_REMOTE_SNAPSHOT` marker, the `GIT_AUTHOR_*` and `GIT_COMMITTER_*` identity variables. No product code changes.
**Tech stack:** Python 3.10+, pytest through `sl run_tests`.
**Spec:** issues #1773, #1779 and #1790; the Design section of this file.
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: tests/scripts/test_opinion_records.py, tests/scripts/test_run_tests_affected_847.py, tests/scripts/test_autocommit.py, docs/plans/2026-12-10-b549-*. Never edit any other file (other batches hold some of them; run_tests.py belongs to B550).
- `uv run ruff check` stays clean for the touched files.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b549-env-sensitive-tests/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

### 1 Import order (#1773)

Measured: the test fails on Python 3.13.18 too when it runs alone (`pytest tests/scripts/test_opinion_records.py -k test_pid_alive_on_windows_never_signals`) or as part of its file. It sets the global `os.name` to "nt" and only then runs `import opinion_cleanup`, whose import of `opinion_run` builds a `pathlib.Path` at module level; with `os.name == "nt"`, `Path()` picks `WindowsPath`, which raises `cannot instantiate 'WindowsPath' on your system`. In the full suite another test in the same xdist worker has usually imported `opinion_cleanup` before, so the import is a cache hit and the test passes.
Fix: `import opinion_cleanup` moves to the module's imports, next to `import opinion_records`, so the import runs with the real `os.name`. The test keeps patching the global `os.kill` and `os.name`, so it still catches a signal from any module.
Ruling: the issue's "fails on Python 3.15" is the visible case of this import-order failure, not a Python 3.15 change (because the test fails alone on 3.13 as well).
Ruling: no `os` proxy scoped to `opinion_records` (because it would stop catching an `os.kill` call made from `opinion_cleanup` or another module).

### 2 Remote-worker marker (#1779)

`run_tests.remote_full_refusal` refuses a full run (exit 2) when `SUPERLITE_REMOTE_SNAPSHOT` is set and test-cmd.json sets `"lock": false`; the test's `CFG` sets `"lock": False`, and `rt()` inherits the caller's environment, so on a remote fleet worker the nested `--affected` run that widens to the whole suite exits 2. Fix: `rt()` passes `env=` the caller's environment without `SUPERLITE_REMOTE_SNAPSHOT`, so every `run_tests` call in the file runs as on the lead's machine.

### 3 Git identity variables (#1790)

`GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME` and `GIT_COMMITTER_EMAIL` override the repo's `user.name` and `user.email`, so `commit_task` writes the caller's identity and the `%an <%ae>` assert fails. Fix: a module-level `BASE_ENV` is `os.environ` without every key that starts with `GIT_AUTHOR_` or `GIT_COMMITTER_`; `ENV` builds on `BASE_ENV`, `git()` runs with `env=BASE_ENV`, and the side-index env in the plumbing test builds on `BASE_ENV`.
Ruling: each file fixes its own environment; no shared conftest fixture (because a fixture in tests/conftest.py would reach files outside this batch's list).

## Main diagram

```mermaid
flowchart LR
  E["caller environment"] -->|"filtered"| A["test_autocommit.BASE_ENV"]
  E -->|"minus SUPERLITE_REMOTE_SNAPSHOT"| R["test_run_tests_affected_847.rt"]
  I["module imports"] -->|"real os.name"| O["test_opinion_records: opinion_cleanup"]
```

## File structure

- `tests/scripts/test_opinion_records.py`: `opinion_cleanup` imported at module level.
- `tests/scripts/test_run_tests_affected_847.py`: `rt()` runs without the remote-worker marker.
- `tests/scripts/test_autocommit.py`: `BASE_ENV` without git identity variables.

## Task graph

```mermaid
flowchart LR
  T1[three env-proof tests]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 three tests stop depending on the cal :t1, 0, 289s
```

critical path: T1 (4.8 min) · peak width 1 · predicted build 4.8 min · predicted total ≈ 20.1 min

## Tasks

### T1 three tests stop depending on the caller's environment · Complexity 1 (O-1) · Est. context 24k
**Owns:** tests/scripts/test_opinion_records.py, tests/scripts/test_run_tests_affected_847.py, tests/scripts/test_autocommit.py
**Components:** 1
**LOC owned:** 15
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Covers:** 1 Import order (#1773), 2 Remote-worker marker (#1779), 3 Git identity variables (#1790)
**Consumes:** none (existing run_tests.py, commit_task.py, opinion_cleanup.py)
**Produces:** none (test-only change)
**Review Focus:** none (each fix is the regression test itself; the red runs below prove it)
**Test code:** no new test; the three existing tests become the regression tests. Red before the fix, green after, each named by its command:
- #1773: `uv run --group dev python -m pytest tests/scripts/test_opinion_records.py -q -p no:cacheprovider -k test_pid_alive_on_windows_never_signals` FAILS with `cannot instantiate 'WindowsPath'`, then passes.
- #1779: `SUPERLITE_REMOTE_SNAPSHOT=1 uv run --group dev python -m pytest tests/scripts/test_run_tests_affected_847.py -q -p no:cacheprovider -k test_shared_setup_change_runs_the_whole_suite` FAILS at `assert r.returncode == 0`, then passes.
- #1790: `GIT_AUTHOR_NAME=Other GIT_AUTHOR_EMAIL=o@example.org GIT_COMMITTER_NAME=Other GIT_COMMITTER_EMAIL=o@example.org uv run --group dev python -m pytest tests/scripts/test_autocommit.py -q -p no:cacheprovider` FAILS on `test_checkpoint_leaves_branch_index_and_tree_alone`, then all 21 pass.
**Steps:** 1 run the three red commands and record each FAIL summary line, 2 edit: (a) test_opinion_records.py: delete the `import opinion_cleanup` line inside `test_pid_alive_on_windows_never_signals` and add `import opinion_cleanup  # noqa: E402  # before a test patches os.name: opinion_run builds a Path at import (#1773)` right after `import opinion_records  # noqa: E402`; (b) test_run_tests_affected_847.py: add `RT_ENV = {k: v for k, v in os.environ.items() if k != "SUPERLITE_REMOTE_SNAPSHOT"}` with the comment `# a remote fleet worker's marker refuses the nested full run (#1362, #1779)` and pass `env=RT_ENV` in `rt()`'s `subprocess.run`; (c) test_autocommit.py: add `BASE_ENV = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_"))}` with the comment `# the caller's git identity would override the repo's user.name (#1790)` above `ENV`, build `ENV` as `{**BASE_ENV, ...}` instead of `{**os.environ, ...}`, pass `env=BASE_ENV` in `git()`, and change the side-index env to `{**BASE_ENV, "GIT_INDEX_FILE": str(idx)}`; 3 run the three commands again: PASS; 4 verdict: `<abs sl> run_tests --fast tests/scripts/test_opinion_records.py tests/scripts/test_run_tests_affected_847.py tests/scripts/test_autocommit.py --task T1`, then `uv run ruff check` on the three files.
**Notes:** on a remote fleet worker `SUPERLITE_REMOTE_SNAPSHOT` is already set, so step 1's #1779 command fails there without the prefix too. Change nothing else in the three files.

## Review Focus

No runnable entry: a test-only change. The final review checks that each fix removes the cause the Design names and that no other test in the three files changes its assertions.

## Self-review

Coverage: #1773, #1779 and #1790 each map to T1 step 2a, 2b and 2c. No placeholders. One task, no edges. Under low_min by design: three small edits of one kind, one worker.
