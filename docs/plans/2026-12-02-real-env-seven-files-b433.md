# B433: the seven test files pass with SUPERLITE_REAL=1 (#1392)

**Goal:** `SUPERLITE_REAL=1` on the seven files of #1392 reports 0 failed; the default (fake) run of those files stays 48 passed, 0 skipped.
**Architecture:** test-only change. Tests that assert what only the in-process fakes give (the FakeHerdr call list and scripted replies, the fake session_usage numbers) are skipped in the seam check with `@FAKE_ONLY` and a reason (B414's convention); tests that fail for another reason get that cause fixed in the test, since no real seam is broken.
**Tech stack:** Python 3 pytest via `sl run_tests`.
**Spec:** issue #1392 ("With `SUPERLITE_REAL=1` the suite is green: a test that asserts numbers or behaviour only its fake gives carries the `@FAKE_ONLY` skip with a reason ...; a test that fails for another reason gets its cause fixed, in the product when the real seam is the broken one. Check: the full suite with `SUPERLITE_REAL=1`: 0 failed; the normal run skips nothing more than before.").
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: tests/scripts/test_backlog_run_resume_829.py, tests/scripts/test_backlog_scratch_614.py, tests/scripts/test_batch_cost_leads_699.py, tests/scripts/test_fleet_brief_taken_909.py, tests/scripts/test_fleet_launch_record_577.py, tests/scripts/test_fleet_spawn_gone_1341.py, tests/scripts/test_fleet_usage_unknown_917.py. tests/scripts/test_backlog_run.py (T3, the `bk` fixture; no started batch holds it). Never edit product scripts (other batches hold fleet.py, fleet_io.py, run_tests.py, backlog_run.py) or pyproject.toml.
- A `FAKE_ONLY` marker is `pytest.mark.skipif(REAL, reason="...")`; it never skips in the default run.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b433-15-more-tests-in-7-files-fail-with/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.
- REAL check of a file: `SUPERLITE_REAL=1 uv run --group dev python -m pytest <file> -q -rs -p no:cacheprovider`. `sl run_tests --env SUPERLITE_REAL=1` does not reach the remote test command, so never use it for the REAL check.

## Design

Reproduced on 69e2f87 (`SUPERLITE_REAL=1`, the seven files: 14 failed, 34 passed; default: 48 passed). Causes:
- test_fleet_spawn_gone_1341.py (5), test_fleet_launch_record_577.py (3), test_fleet_usage_unknown_917.py (1): under REAL the `world` fixture (test_fleet.py) leaves `fleet.hc` the real herdr_client against the fake binary, so `world.fh.calls`, `world.fh.gone`, `world.fh.agent_session` and a replaced `world.fh.create_workspace` are never used: the asserts read or script the in-process fake only.
- test_batch_cost_leads_699.py (3): the fixture fakes `metrics.session_usage` by transcript name (2 or 3 turns, opus or sonnet) only without REAL; `/x/*.jsonl` does not exist, so the real one gives 0 turns (#1361's cause).
- test_backlog_scratch_614.py (1): the test names the scratchpad folder `str(wt).replace("/", "-")`, but the real `trees._slug` (Claude Code's scratchpad naming) maps every non-alphanumeric character to `-`; pytest's tmp_path holds `_`, so the real sweep never finds the folder. A test defect.
- test_fleet_brief_taken_909.py (1): `test_brief_cli_prints_not_sent` raises the fake's `HerdrError` class and swaps `fleet_io.hc` for the fake; fleet's `spawn --brief` catches `hc.HerdrError` of its own `hc`, the real module under REAL, so the fake class escapes to the generic `BLOCKED: fleet spawn: ...` line. A test defect.
- test_backlog_run_resume_829.py (1, only in the full suite): `test_run_refreshes_standing_before_each_start` (test_backlog_run_loop_673.py) runs `backlog run`, whose start route (backlog.py) rebinds the module global `backlog_brief.STANDING` to the stored note `keep it short`; nothing restores it. Under REAL the `bk` fixture keeps the real backlog_brief, so a later `bk` test in the same process (829's `test_resume_brief_lists_checkpoints_after_uncommitted`) gets that note, and `note_refs` calls `fleet.outside_paths` on the fixture's fake `fleet`: AttributeError. Reproduced: the two tests in that order under REAL, 1 failed; default 2 passed.

Ruling: fake-only tests carry `@FAKE_ONLY` with a reason instead of a rewrite onto the fake binary's argv log, as B414 ruled for #1361: the real herdr_client's argv and `--machine` routing already run against the fake binary in test_herdr_client.py and test_fleet_io.py, and the real batch_cost seam in test_batch_cost_flow_680.py (lead's ruling).
Ruling: the fleet files import `REAL` from test_fleet.py, the switch their `world` fixture reads, so skip and fixture cannot drift; test_batch_cost_leads_699.py gets its own `REAL` constant read by its fixture, as test_batch_cost_680.py has (lead's ruling).
Ruling: 829 is fixed in the `bk` fixture (tests/scripts/test_backlog_run.py, listed by no started or later batch), not in 829's file: under REAL it monkeypatches the real `backlog_brief.STANDING` to `{}`, so every `bk` test starts with no standing note and teardown undoes backlog.py's rebinding; this stops the leak at its source for every `bk` test, where a fix in 829 would only shield one victim (lead's ruling).
Ruling: 614 and 909 are fixed in the test, not skipped: they pin real behaviour that holds under REAL once the test stops depending on a fake detail (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  E["SUPERLITE_REAL=1"] --> F["fixtures: real herdr_client, session_usage, sweep"]
  F --> K["tests that hold against real producers run"]
  E --> S["FAKE_ONLY tests skipped with a reason"]
  F --> X["614, 909: test defects fixed, run in both modes"]
```

## File structure

- tests/scripts/test_fleet_spawn_gone_1341.py, test_fleet_launch_record_577.py, test_fleet_usage_unknown_917.py, test_batch_cost_leads_699.py: `FAKE_ONLY` marker and marks (T1).
- tests/scripts/test_backlog_scratch_614.py, test_fleet_brief_taken_909.py: test defects fixed (T2).
- tests/scripts/test_backlog_run.py: the `bk` fixture isolates `backlog_brief.STANDING` under REAL (T3).

## Task graph

```mermaid
flowchart LR
  T1[fake-only tests skip in the seam check]
  T2[614 and 909 test defects fixed]
  T3[bk fixture isolates the standing note]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 fake-only tests skip in the seam chec :t1, 0, 455s
  section lane 2
  T2 614 and 909 test defects fixed :t2, 0, 453s
  section lane 3
  T3 bk fixture isolates the standing note :t3, 0, 452s
```

critical path: T1 (7.6 min) · peak width 3 · predicted build 7.6 min · predicted total ≈ 22.1 min

## Tests

### T1 fake-only tests skip in the seam check · Complexity 1 (O-1) · Est. context 18k
**Owns:** tests/scripts/test_fleet_spawn_gone_1341.py, tests/scripts/test_fleet_launch_record_577.py, tests/scripts/test_fleet_usage_unknown_917.py, tests/scripts/test_batch_cost_leads_699.py
**Components:** 1
**LOC owned:** 24
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min (1 component, about 24 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** with `SUPERLITE_REAL=1` the four files report 20 passed, 12 skipped, 0 failed, each skip reason naming the fake; without it 32 passed, 0 skipped.
**Test code (verbatim):** in each of the three fleet files, extend the `from test_fleet import ...` line with `REAL` and add below the imports:
```python
FAKE_ONLY = pytest.mark.skipif(REAL, reason="<reason below>")
```
reasons: test_fleet_spawn_gone_1341.py `"reads the in-process herdr fake's call list; the real herdr_client's --machine routing runs in test_herdr_client.py"`; test_fleet_launch_record_577.py `"scripts or reads the in-process herdr fake (create_workspace, agent_session, gone agents); the real herdr_client runs against the fake binary"`; test_fleet_usage_unknown_917.py `"reads the in-process herdr fake's call list"`. test_batch_cost_leads_699.py, after `Q0 = ...`:
```python
REAL = os.environ.get("SUPERLITE_REAL") == "1"
FAKE_ONLY = pytest.mark.skipif(REAL, reason="asserts turns and models only the fake session_usage gives by transcript name; the real seam runs in test_batch_cost_flow_680.py")
```
**Steps:** 1 run the REAL check on the four files: FAIL (12 failed), 2 make the edits, 3 rerun with and without `SUPERLITE_REAL=1`: PASS
**Notes:** `@FAKE_ONLY` goes on the line above: test_fleet_spawn_gone_1341.py `test_stopped_line_closes_remote_pane_on_its_machine_and_drops_tree`, `test_stopped_line_keeps_tree_of_recorded_remote_worker`, `test_stopped_line_local_entry_never_calls_on`, `test_remote_brief_send_with_vanished_record_closes_its_pane`, `test_local_fallback_gone_closes_local_pane_not_on_the_failed_machine`; test_fleet_launch_record_577.py `test_spawn_records_launch`, `test_spawn_records_session`, `test_status_names_restore_after_dead`; test_fleet_usage_unknown_917.py `test_every_usage_unreadable_starts_on_the_coordinators_account`; test_batch_cost_leads_699.py `test_two_leads_summed`, `test_one_lead_unchanged`, `test_report_names_leads`, and its `bc` fixture's `if os.environ.get("SUPERLITE_REAL") != "1":` becomes `if not REAL:`. Verify also with `<abs sl> run_tests --fast <the four files> --plan .superlite`.

### T2 614 and 909 test defects fixed · Complexity 1 (O-1) · Est. context 20k
**Owns:** tests/scripts/test_backlog_scratch_614.py, tests/scripts/test_fleet_brief_taken_909.py
**Components:** 1
**LOC owned:** 6
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1 min (1 component, about 6 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** with `SUPERLITE_REAL=1` test_backlog_scratch_614.py reports 3 passed (the real sweep removes the folder) and test_fleet_brief_taken_909.py 6 passed; without it the same counts, 0 skipped.
**Test code (verbatim):** in test_backlog_scratch_614.py `test_cleanup_sweeps_scratch_builds`, the slug line becomes
```python
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(wt))  # Claude Code's scratchpad naming: every non-alphanumeric character is "-"
```
with `import re` added to the module imports. In test_fleet_brief_taken_909.py `test_brief_cli_prints_not_sent`, the two fake-bound lines become
```python
        raise fleet.hc.HerdrError("brief_not_taken", "brief not taken after one resend")
```
and
```python
    monkeypatch.setattr(fleet_io, "hc", fleet.hc)
```
**Steps:** 1 run the REAL check on the two files: FAIL (2 failed), 2 make the edits, 3 rerun with and without `SUPERLITE_REAL=1`: PASS
**Notes:** cause 614: the real `trees._slug` maps every non-alphanumeric character to `-` and pytest's tmp_path holds `_`, so the old `str(wt).replace("/", "-")` folder is never swept. Cause 909: fleet's `spawn --brief` catches `hc.HerdrError` of fleet's own `hc` (the in-process fake by default, the real herdr_client under REAL), so the raised class and `fleet_io.hc` must be `fleet.hc`'s. Change nothing else in either file. Verify also with `<abs sl> run_tests --fast <the two files> --task T2 --plan .superlite`.

### T3 bk fixture isolates the standing note · Complexity 1 (O-1) · Est. context 22k
**Owns:** tests/scripts/test_backlog_run.py
**Components:** 1
**LOC owned:** 4
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1 min (1 component, about 4 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** with `SUPERLITE_REAL=1`, `pytest "tests/scripts/test_backlog_run_loop_673.py::test_run_refreshes_standing_before_each_start" "tests/scripts/test_backlog_run_resume_829.py::test_resume_brief_lists_checkpoints_after_uncommitted"` reports 2 passed (before: 1 failed, AttributeError `outside_paths`); test_backlog_run.py, test_backlog_run_loop_673.py and test_backlog_run_resume_829.py pass with and without `SUPERLITE_REAL=1`, with no new skip.
**Test code (verbatim):** in `_bk`, the `if os.environ.get("SUPERLITE_REAL") != "1":` block that fakes `backlog_brief` gains an else branch:
```python
    else:  # the real backlog_brief: backlog.py's start route rebinds its module global STANDING; each test starts without a standing note and teardown undoes the rebinding
        monkeypatch.setattr(importlib.import_module("backlog_brief"), "STANDING", {})
```
with `importlib` added to the `import contextlib, json, os, sys, types` line (keep it one line, alphabetical).
**Steps:** 1 run the two-test REAL command of the Review Focus: FAIL (1 failed), 2 make the edit, 3 rerun it: PASS, then the three files with and without `SUPERLITE_REAL=1`: PASS
**Notes:** the else branch sits before `before = set(sys.modules)`, so the real backlog_brief counts as imported before the fakes and teardown keeps it. Change nothing else in the file. Verify also with `<abs sl> run_tests --fast tests/scripts/test_backlog_run.py tests/scripts/test_backlog_run_loop_673.py tests/scripts/test_backlog_run_resume_829.py --task T3 --plan .superlite`.
