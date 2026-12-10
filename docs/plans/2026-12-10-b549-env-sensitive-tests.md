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
Ruling: no `os` proxy scoped to `opinion_records` (because it would stop catching an `os.kill` call made from `opinion_cleanup` or another module). (superseded by section 4)

### 2 Remote-worker marker (#1779)

`run_tests.remote_full_refusal` refuses a full run (exit 2) when `SUPERLITE_REMOTE_SNAPSHOT` is set and test-cmd.json sets `"lock": false`; the test's `CFG` sets `"lock": False`, and `rt()` inherits the caller's environment, so on a remote fleet worker the nested `--affected` run that widens to the whole suite exits 2. Fix: `rt()` passes `env=` the caller's environment without `SUPERLITE_REMOTE_SNAPSHOT`, so every `run_tests` call in the file runs as on the lead's machine.

### 3 Git identity variables (#1790)

`GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME` and `GIT_COMMITTER_EMAIL` override the repo's `user.name` and `user.email`, so `commit_task` writes the caller's identity and the `%an <%ae>` assert fails. Fix: a module-level `BASE_ENV` is `os.environ` without every key that starts with `GIT_AUTHOR_` or `GIT_COMMITTER_`; `ENV` builds on `BASE_ENV`, `git()` runs with `env=BASE_ENV`, and the side-index env in the plumbing test builds on `BASE_ENV`.
Ruling: each file fixes its own environment; no shared conftest fixture (because a fixture in tests/conftest.py would reach files outside this batch's list).

### 4 Plan pass round 1 (T2)

T1 is committed; T2 changes the same three files after it. Accepted: astra-1, sol-1, astra-2, astra-3, astra-4 (without its committer assert), sol-2, sol-3, sol-5. Rejected: astra-5 and sol-4 (the lead's full run is the gate and ran: 22919 passed, 0 failed), sol-6 (the red text `cannot instantiate 'WindowsPath'` is the same on 3.13 and 3.14).
- tests/conftest.py's autouse fixture sets per-test variables (`SUPERLITE_USER_TEST_CMD`, `SUPERLITE_DISK_FLOOR_GB`, `SUPERLITE_MACHINE_LIMIT`, ...) after collection, so T1's module-level `RT_ENV` drops them for every `rt()` child. `rt()` builds its env at call time instead, from the live `os.environ`, without `SUPERLITE_REMOTE_SNAPSHOT`, `GIT_DIR`, `GIT_INDEX_FILE` and `GIT_WORK_TREE`; `RT_ENV` goes (astra-1, sol-1, sol-2).
- test_autocommit.py: an autouse fixture deletes the caller's git variables (every key starting with `GIT_AUTHOR_` or `GIT_COMMITTER_`, plus `GIT_DIR`, `GIT_INDEX_FILE`, `GIT_WORK_TREE`) from `os.environ` for each test, so `git()`, the side-index env and the in-process `autocommit.checkpoint` calls see none of them; `git()` and the side-index env go back to their base form. The module-level `ENV` drops the same keys, since it is built at import (astra-4, sol-2, sol-3). agents/implementer.md requires the three routing variables out of a temporary-repo test.
- test_opinion_records.py: `os.name` becomes "nt" only inside `opinion_records`, through a module-level proxy class whose `name` is "nt" and whose other attributes are the real `os` module's; the test keeps its spy on the global `os.kill`, so it still catches a signal from any module, and `import opinion_cleanup` goes back inside the test (astra-2, sol-5). pathlib then never sees "nt", in any import order.
Ruling: the os proxy replaces T1's import move (because a global `os.name` of "nt" still breaks any `Path()` a failing assert or a future `clean_one` change builds; the spy on the global `os.kill` keeps the coverage section 1's ruling wanted).
Ruling: T2 runs on this Mac (because astra-3 asks for the #1773 check on Python 3.15, which this Mac has and mxn lacks; the task runs three test files only).

## Main diagram

```mermaid
flowchart LR
  E["caller environment"] -->|"caller_git keys dropped: ENV and autouse fixture"| A["test_autocommit"]
  E -->|"read per call, RT_DROP keys dropped"| R["test_run_tests_affected_847.rt"]
  W["_WindowsOs proxy"] -->|"os.name nt inside opinion_records only"| O["test_opinion_records"]
```

## File structure

Final state after T2 (T1's first version is described in sections 1 to 3):
- `tests/scripts/test_opinion_records.py`: a `_WindowsOs` proxy gives `opinion_records` an `os.name` of "nt"; `import opinion_cleanup` stays inside the test.
- `tests/scripts/test_run_tests_affected_847.py`: `rt()` reads `os.environ` per call and drops `RT_DROP` (`SUPERLITE_REMOTE_SNAPSHOT`, `GIT_DIR`, `GIT_INDEX_FILE`, `GIT_WORK_TREE`).
- `tests/scripts/test_autocommit.py`: `caller_git` names the git identity and routing variables; `ENV` drops them, and an autouse fixture deletes them from `os.environ` for each test.

## Task graph

```mermaid
flowchart LR
  T1[three env-proof tests]
  T2[env read at call time]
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
  T1 three tests stop depending on the cal :t1, 0, 559s
  T2 the three tests read the environment :t2, 559, 561s
```

critical path: T1 → T2 (18.7 min) · peak width 1 · predicted build 18.7 min · predicted total ≈ 40.0 min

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

### T2 the three tests read the environment at call time · Complexity 2 (O-1) · Est. context 26k
**Owns:** tests/scripts/test_opinion_records.py, tests/scripts/test_run_tests_affected_847.py, tests/scripts/test_autocommit.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Covers:** 4 Plan pass round 1 (T2)
**Consumes:** none (existing run_tests.py, commit_task.py, autocommit.py, opinion_records.py)
**Produces:** none (test-only change)
**Review Focus:** none (the red runs below prove each change)
**Test code:** no new test. Edits on top of T1's commit:
- test_run_tests_affected_847.py: delete `RT_ENV` and its comment; in `rt()` pass `env={k: v for k, v in os.environ.items() if k not in RT_DROP}`, with module-level `RT_DROP = ("SUPERLITE_REMOTE_SNAPSHOT", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")` and the comment `# read at call time: conftest's autouse fixture sets per-test variables; a remote fleet worker's marker refuses the nested full run (#1362, #1779); git's hook variables would reach the caller's repo`.
- test_autocommit.py: add `def caller_git(k): return k.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_")) or k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")`; delete `BASE_ENV` and its comment and build `ENV = {**{k: v for k, v in os.environ.items() if not caller_git(k)}, "SUPERLITE_SL": ...}` (rest unchanged); add an autouse fixture `_no_caller_git(monkeypatch)` that runs `monkeypatch.delenv(k)` for every `k` in `list(os.environ)` with `caller_git(k)`, comment `# the caller's git identity overrides the repo's user.name (#1790); its hook variables would reach the caller's repo`; restore `git()` to its base form (no `env=`) and the side-index env to `{**os.environ, "GIT_INDEX_FILE": str(idx)}`.
- test_opinion_records.py: move `import opinion_cleanup` back to its base place inside `test_pid_alive_on_windows_never_signals` (after the `for bad` loop) and delete the module-level one; add a module-level class `_WindowsOs` with class attribute `name = "nt"` and `def __getattr__(self, attr): return getattr(os, attr)`, comment `# "nt" for opinion_records only: pathlib reads the global os.name (#1773)`; in the test replace `monkeypatch.setattr(opinion_records.os, "name", "nt")` with `monkeypatch.setattr(opinion_records, "os", _WindowsOs())`, keeping the `os.kill` spy line before it unchanged.
Red and green runs, each named by its command (`uv run --group dev python -m pytest <file> -q -p no:cacheprovider`, plus `-k <test>` where named):
- #1773 red: with `pid_alive`'s `if os.name == "nt": return True` branch removed by hand from opinion_records.py, `-k test_pid_alive_on_windows_never_signals` FAILS (a signal reaches the spy or 4242 reads dead); restore opinion_records.py with `git checkout -- skills/subagent-driven-development/scripts/opinion_records.py` and check `git status` shows it clean. Green: the same command passes run alone, and `uv run --python 3.15 --group dev python -m pytest tests/scripts/test_opinion_records.py -q -p no:cacheprovider` passes all 10 (when uv finds no local 3.15 without a download, write `Not run: Python 3.15 check - no local 3.15` and download nothing).
- #1779 green: `SUPERLITE_REMOTE_SNAPSHOT=1 GIT_DIR=/nonexistent ... -k test_shared_setup_change_runs_the_whole_suite` passes; then the whole file passes with `SUPERLITE_REMOTE_SNAPSHOT=1`.
- #1790 green: `GIT_AUTHOR_NAME=Other GIT_AUTHOR_EMAIL=o@example.org GIT_COMMITTER_NAME=Other GIT_COMMITTER_EMAIL=o@example.org GIT_AUTHOR_DATE=not-a-date GIT_DIR=/nonexistent` on test_autocommit.py: all 21 pass (red on T1's commit for the in-process `checkpoint` tests, since T1 kept `GIT_AUTHOR_DATE` and `GIT_DIR` there).
**Steps:** 1 run the #1790 command on T1's code and record the red summary line, 2 make the edits, 3 run the #1773 red with the broken `pid_alive`, restore it, 4 run every green command, 5 verdict: `<abs sl> run_tests --fast tests/scripts/test_opinion_records.py tests/scripts/test_run_tests_affected_847.py tests/scripts/test_autocommit.py --task T2`, then `uv run ruff check` on the three files.
**Notes:** a run with `GIT_DIR=/nonexistent` that fails before any test of the file runs (collection, conftest or `_fixtures`) says nothing about T2: drop that variable from the command and name it in the report. Change nothing else in the three files. opinion_records.py is not yours: only the temporary break in step 3, restored by `git checkout`.

## Review Focus

No runnable entry: a test-only change. The final review checks that each fix removes the cause the Design names and that no other test in the three files changes its assertions.

## Self-review

Coverage: #1773, #1779 and #1790 each map to T1 step 2a, 2b and 2c. No placeholders. One task, no edges. Under low_min by design: three small edits of one kind, one worker.
