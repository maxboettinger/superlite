# B3: run_tests keeps host state out of the test command and orders incidents and the Stop gate without the wall clock (#1808, #1873)

**Goal:** a test that spawns sl inside a run_tests run never reaches the host run's `.superlite`; a wall-clock step neither keeps a fixed incident open nor skips or fires the test-layer Stop gate.
**Architecture:** T1 widens run_tests.child_env's strip list. T2 orders incident closing by the incident log's byte size at the run's start. T3 records a per-session content baseline on SessionStart and lets the Stop gate compare contents with it, keeping the mtime rule as the fallback.
**Tech stack:** Python 3, git, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b3.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- B550's tasks T1 to T5 (#1771, #1782, #1787, #1789) are committed on this branch; build on them, never redo them (docs/plans/2026-12-10-b550-run-tests-modes.md).
- Files this batch may touch: skills/subagent-driven-development/scripts/run_tests.py, skills/subagent-driven-development/scripts/incident.py, scripts/test_layers.py, tests/scripts/test_run_tests_mutate_1178.py, plus the files each task's Owns names. Never touch state.py, hooks/session-start, hooks/superlite-state.sh, hooks/hooks.json, layer_store.py, pt_review.py, fleet_io.py, fleet.py, testcmd.py (other batches hold them or they stay out of scope).
- Every function and statement keeps run_tests.py's and test_layers.py's `# O(...)` comment style; docstring sentences that describe changed behaviour change with it.
- Standing note from main: Run the unit layer through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`, once per batch. While editing, run only the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. Other projects' test runs share this machine. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a full run whose tree a green test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /home/max/github/superlite/.claude/worktrees/superlite-b3-run-tests-follow-ups/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

Ruling: #1808's strip list is test_final_review_b6_b's HOST list (SUPERLITE_STATE_DIR, SUPERLITE_SESSION_ID, CLAUDE_CODE_SESSION_ID, CLAUDE_PROJECT_DIR, SUPERLITE_PROJECT_DIR); a mutation tree keeps passing its own state folder, as the run_tests docstring documents (lead's ruling).
Ruling: #1873's incident order is the incident log's byte size at the run's start; a caller without it keeps the epoch rule (lead's ruling).
Ruling: #1873's Stop gate gets its baseline from a SessionStart entry in .claude/settings.json, the file that registers the Stop gate; without a baseline the mtime rule stays (lead's ruling).
Ruling: `**Coverage:** off`: three small changes to existing flows, each with its spec section (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  RT["run_tests run_main"] -->|"child_env drops host vars"| TC["test command"]
  RT -->|"log size at start"| RP["resolve_passed: line start below size"]
  SS["SessionStart hook"] -->|"check --hook"| BL["sessions/ID.json baseline"]
  ST["Stop hook"] -->|"check --hook"| G{"baseline for ID?"}
  G -->|"yes"| C["content differs from baseline"]
  G -->|"no"| M["mtime since transcript start"]
```

## File structure

- skills/subagent-driven-development/scripts/run_tests.py: child_env strip list (T1), the start size and resolve_passed order (T2).
- scripts/test_layers.py: SessionStart baseline and the Stop gate's content compare (T3).
- .claude/settings.json: the SessionStart entry (T3).
- docs/tools.md: the run_tests incident closing sentence (T2). docs/testing.md: the Stop hook paragraph (T3).
- tests: each task's own files below.

## Task graph

```mermaid
flowchart LR
  T1[run_tests host env]
  T2[incident order by log size]
  T3[Stop gate session baseline]
  %% taskgraph
  T1 -->|hard| T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T3 Stop gate session baseline :t3, 0, 140s
  section lane 2
  T1 run_tests host env :t1, 0, 101s
  T2 incident order by log size :t2, 101, 107s
```

critical path: T1 → T2 (3.5 min) · peak width 2 · predicted build 3.5 min · predicted total ≈ 10.1 min

## run_tests

**Probe entry:** none (run_tests runs as a CLI in each test's temporary project)
**Review Focus:** CLI: state (which environment the test command sees; which incidents a run closes), protocol (the documented rules keep their wording).

### T1 run_tests host env · Complexity 2 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_host_env_1808.py, tests/scripts/test_run_tests_fleet_env.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 90 LOC, fast tests)
**Covers:** 1
**Consumes:** run_tests.child_env(extra: Mapping[str, str] | None = None) -> dict[str, str] (existing)
**Produces:** run_tests.HOST_VARS: tuple[str, ...] (the five host variable names; child_env keeps its signature)
**Review Focus:** state: `test_cli_test_command_and_setup_see_no_host_vars`, `test_mutation_tree_child_keeps_tree_state_dir`
**Test code (contracts):** tests/scripts/test_run_tests_host_env_1808.py; copy `rt`, `counts` and the env-dumping test command from tests/scripts/test_run_tests_fleet_env.py (read it first) and the mutation tree setup from tests/scripts/test_run_tests_mutate_1178.py.
- `test_child_env_drops_host_state_and_session`: monkeypatch.setenv each of the five HOST_VARS to `/host/x` and `SUPERLITE_FLEET_ROLE` to `lead`; `run_tests.child_env()` holds none of the six, holds `PATH`; `os.environ` still holds all six.
- `test_child_env_extra_wins`: with the host values set, `run_tests.child_env({"SUPERLITE_STATE_DIR": "/mine"})["SUPERLITE_STATE_DIR"] == "/mine"`.
- `test_cli_test_command_and_setup_see_no_host_vars`: a tmp project whose test-cmd.json test and setup each dump the env keys they see (as the fleet env test does); run_tests `--full` with the five host vars in its env, `SUPERLITE_STATE_DIR` pointing at a separate tmp host folder: exit 0; neither dump holds any of the five; the host folder stays empty.
- `test_run_command_sees_no_host_vars`: `--run "<python> dump.py"` with the five host vars set: the dump holds none.
- `test_env_flag_sets_one_back`: `--full --env SUPERLITE_STATE_DIR=/explicit` with the host value set: the test command's dump shows `SUPERLITE_STATE_DIR` equal to `/explicit`.
- `test_mutation_tree_child_keeps_tree_state_dir`: a run from a mutation tree (`.superlite/mutate/m1`) with the host `SUPERLITE_STATE_DIR` set to a tmp host folder: the test command sees `SUPERLITE_STATE_DIR` equal to the tree's `.superlite`, never the host folder.
tests/scripts/test_run_tests_fleet_env.py: `test_child_env_strips_only_the_fleet_prefix` becomes `test_child_env_strips_the_fleet_prefix`; `SUPERLITE_STATE_DIR` is now absent from child_env's result, `XSUPERLITE_FLEET_Y` and `SUPERLITE_FLEET_CONFIG` still pass, and the last comparison drops HOST_VARS too.
**Steps:** 1 write the tests, 2 run them with `run_tests --fast <files> --task T1 --background` and its wait line: the host-var tests FAIL, 3 implement, 4 run: PASS, 5 run tests/scripts/test_run_tests_mutate_1178.py, test_run_tests_run_1787.py and test_run_tests_remote_1602.py the same way.
**Notes:**
- child_env: drop HOST_VARS and the fleet prefix, then set `SUPERLITE_STATE_DIR` to the mutation tree's state folder when this run set one (record it where run_tests.py sets `os.environ["SUPERLITE_STATE_DIR"]` for the tree and clear it where main restores the env), then `extra` on top. `SUPERLITE_FULL_SUITE_LOCK` stays (nested-run detection).
- Check every place that starts a test command, its setup, the project check, the base-skips rerun, the `uv run --no-project` branch and `Gate.run_admitted`'s `env if env is not None else os.environ` fallback: each passes child_env's result; name any you change in the report.
- Module docstring: the "Every test subprocess ... gets the environment without `SUPERLITE_FLEET_*` variables" sentence names the five host variables, the mutation tree exception and #1808.

### T2 incident order by log size · Complexity 3 (O-1) · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, docs/tools.md, tests/scripts/test_run_tests_incident_order_1873.py, tests/scripts/test_run_tests_close_incidents.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 140 LOC, fast tests)
**Covers:** 2
**Consumes:** run_tests.resolve_passed (existing) · run_tests.finish_run (existing)
**Produces:** run_tests.log_size(log: str | Path) -> int (0 for a missing file) · run_tests.resolve_passed(..., offset: int | None = None) -> None (a new keyword after `covered`)
**Review Focus:** state: `test_offset_closes_entry_written_before_start_with_later_epoch`, `test_offset_keeps_entry_written_after_start_with_earlier_epoch`, `test_log_shorter_than_offset_closes_nothing`
**Test code (contracts):** tests/scripts/test_run_tests_incident_order_1873.py; entries are JSON lines `{"file", "line", "context", "kind": "test-failure", "agent": "run_tests", "task", "epoch"}`; copy the log helpers and the CLI project setup from tests/scripts/test_run_tests_close_incidents.py (read it first). `now = time.time()`.
- `test_log_size`: missing file gives 0; a file of 37 bytes gives 37.
- `test_offset_closes_entry_written_before_start_with_later_epoch`: log holds one open T1 entry at `tests/test_a.py` line 3 with epoch `now + 3600`; `off = log_size(log)`; `resolve_passed(log, "T1", [], {"tests/test_a.py": [1, 0]}, started=now, offset=off)`: the log gains one entry for `tests/test_a.py` line 3 with resolution `fixed` and context `fixed: passed on a later run`.
- `test_offset_keeps_entry_written_after_start_with_earlier_epoch`: `off = log_size(log)` of an empty log, then append the T1 entry with epoch `now - 3600`; the same call with `offset=off`: the log's bytes are unchanged.
- `test_offset_none_keeps_epoch_rule`: the first case with `offset=None`: unchanged log (epoch `now + 3600` is not before `started`).
- `test_log_shorter_than_offset_closes_nothing`: the first case with `offset=off + 10_000`: unchanged log.
- `test_green_task_stretch_uses_offset`: two `-` entries for T1 (file `-`, line 0): A written before `off` with epoch `now + 3600`, B appended after with epoch `now - 3600`; `resolve_passed(log, "T1", [], {}, green=True, started=now, offset=off)`: one `fixed: a green T1 run` entry is appended, followed by an exact copy of B (equal dict, no offset key), and no copy of A.
- `test_cli_green_full_closes_entry_with_future_epoch`: CLI, a tmp pytest project with one passing test; its incident log holds an open `run_tests` test-failure with epoch `now + 3600`; `run_tests --full`: exit 0 and the entry's location gets `fixed: the full suite passed`.
tests/scripts/test_run_tests_close_incidents.py: flip only a CLI assertion that relies on a pre-written future epoch staying open; tests that call resolve_passed with `started=` alone keep their assertions.
**Steps:** 1 write the tests, 2 run them with `run_tests --fast <files> --task T2 --background` and its wait line: FAIL, 3 implement, 4 run: PASS, 5 run test_run_tests_close_incidents.py, test_run_tests_leftover_1782.py, test_run_tests_finish_order_1789.py, test_incident*.py and test_docs_*.py the same way.
**Notes:**
- run_main: once `a.log` is final (after the mutation-tree branch sets it) and before any test runs, `a.log_offset = log_size(a.log)`. Every resolve_passed call passes `offset=getattr(a, "log_offset", None)`, the two-half merge of a task cmd= run (#1782) included.
- resolve_passed: read the log as bytes and keep each line's start in a side dict keyed by `id(e)`, never in the entry (raw copies are re-logged verbatim). `before(e)`: offset given and the log's size at least offset: line start < offset; size below offset: False; offset None: today's epoch rule.
- Docstrings of resolve_passed and the module, and docs/tools.md's run_tests row: keep "no rule closes an entry logged at or after the run's start" and add that the order is the incident log's size when the run starts, not the clock (#1873).

## test layers

**Probe entry:** none (a hook command run with a JSON stdin)
**Review Focus:** CLI: state (baseline file per session, written once), protocol (SessionStart prints nothing; the Stop gate's decision).

### T3 Stop gate session baseline · Complexity 4 (O-1) · Est. context 60k
**Owns:** scripts/test_layers.py, .claude/settings.json, docs/testing.md, tests/scripts/test_test_layers_baseline_1873.py
**Components:** 2
**LOC owned:** 200
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4.5 min (2 components, about 200 LOC, fast tests)
**Covers:** 3
**Consumes:** test_layers.stale_changes (existing) · test_layers.changed_since (existing) · test_layers.existing_files (existing) · layer_store.store_path (existing) · layer_store.write_json (existing)
**Produces:** none (hook behaviour; the baseline file `<store dir>/sessions/<session_id>.json` holds `{"root": str, "files": {path: sha256 hex of the raw bytes, first 16 chars}}`)
**Review Focus:** state: `test_stop_with_baseline_gates_on_content_not_clock`, `test_stop_with_baseline_silent_after_forward_clock`, `test_session_start_keeps_first_baseline`; protocol: `test_session_start_prints_nothing`
**Test code (contracts):** tests/scripts/test_test_layers_baseline_1873.py; reuse `repo`, `cli`, `stamp_all`, `session_log` and `git` from tests/scripts/test_test_layers.py (import or copy; read it first). `start(repo, sid, source="startup")` sends `{"hook_event_name": "SessionStart", "source": source, "session_id": sid, "cwd": str(repo)}` to `cli(repo, "check", "--hook", stdin=...)`; `stop(repo, sid, transcript)` sends `{"hook_event_name": "Stop", "stop_hook_active": false, "session_id": sid, "cwd": str(repo), "transcript_path": str(transcript)}`. `sessions` is the folder beside the state file `cli` passes.
- `test_session_start_prints_nothing`: `stamp_all(repo)`; `start(repo, "s1")`: exit 0, stdout `""`, `sessions/s1.json` exists with `root` equal to the repo path and `agents/a.md` among its files.
- `test_stop_with_baseline_gates_on_content_not_clock`: stamp_all, start s1, change `agents/a.md`, set its atime and mtime to the transcript start minus 3600 (a backward clock step); `stop(repo, "s1", session_log(tmp_path, time.time()))`: decision `block`.
- `test_stop_with_baseline_silent_after_forward_clock`: stamp_all, change `agents/a.md` before start s1, then set its mtime to `time.time() + 3600`; stop s1 with a transcript started now: exit 0, stdout `""`.
- `test_edit_undone_in_session_is_silent`: stamp_all, change `agents/a.md`, start s1, change it again and write the s1-time content back: stop s1: silent.
- `test_removed_file_in_session_blocks`: stamp_all, start s1, unlink `hooks/x`: stop s1: `block`.
- `test_no_baseline_keeps_mtime_rule`: stamp_all, change `agents/a.md`; stop with session id `s9` (no baseline) and a transcript started 60 s in the future: silent; started 60 s in the past: `block`.
- `test_resume_and_compact_write_no_baseline`: start with source `resume` and with source `compact` for `s2`: no `sessions/s2.json`.
- `test_session_start_keeps_first_baseline`: start s1; change `agents/a.md`; start s1 again (source `clear`): `sessions/s1.json` bytes unchanged; stop s1: `block`.
- `test_unsafe_or_missing_session_id_writes_nothing`: start with session id `../x`, with `""` and with none: exit 0, stdout `""`, no file written outside `sessions/`, `sessions/` holds no file.
- `test_other_root_baseline_falls_back`: a baseline file for s1 whose `root` is another path: stop s1 follows the mtime rule (transcript started 60 s in the future: silent).
- `test_keeps_newest_20_baselines`: start 25 distinct ids: `sessions/` holds 20 files.
- `test_session_start_silent_for_worker_and_off`: with `SUPERLITE_FLEET_WORKER=W1`, and with `SUPERLITE_TEST_LAYERS=off`: no baseline file.
- `test_settings_registers_session_start`: `.claude/settings.json` has a `SessionStart` hook whose command is the Stop hook's command, and the Stop entry is unchanged.
- `test_testing_md_names_the_baseline`: the Stop hook paragraph of docs/testing.md holds `SessionStart`, `sessions/<session_id>.json` and `compares the contents`; test_test_layers.py's `test_testing_md_names_every_stop_hook_silence` stays green.
**Steps:** 1 write the tests, 2 run them with `run_tests --fast <files> --task T3 --background` and its wait line: FAIL, 3 implement, 4 run: PASS, 5 run tests/scripts/test_test_layers.py and tests/scripts/test_test_layers_rebase_1577.py the same way.
**Notes:**
- hook_check: after the existing silences (stop_hook_active, `SUPERLITE_TEST_LAYERS=off`, fleet worker, run markers), a `hook_event_name` of `SessionStart` with `source` `startup` or `clear` records the baseline and returns 0 without output; any other SessionStart source returns 0. Write once per session id: an existing file stays. Session ids match `[A-Za-z0-9_-]{1,128}`; any other id records and reads nothing.
- Baseline: every file of every layer (`existing_files` plus each layer's file list), raw-byte sha256, first 16 hex chars; written with `layer_store.write_json` to `layer_store.store_path(root).parent / "sessions" / f"{sid}.json"` (the `--state` folder in tests); then remove all but the 20 newest files by mtime.
- Stop: after `stale_changes`, a readable baseline for the input's `session_id` whose `root` equals this root decides: block when any changed path's current raw digest (None when gone) differs from the baseline's (None when absent); else the transcript start and `changed_since` decide as today. Every error falls back to the mtime rule, never to silence.
- .claude/settings.json: add `"SessionStart": [{"hooks": [{"type": "command", "command": <the Stop command>, "timeout": 20}]}]`; keep the Stop entry byte for byte.
- docs/testing.md `## Stop hook`: add after the session-start sentences: "The same command runs on `SessionStart`: a session that starts fresh (`source` `startup` or `clear`) records a baseline once, the content digest of every layer file, in `<git common dir>/superlite/sessions/<session_id>.json` (the newest 20 kept). A Stop with a baseline for its `session_id` and checkout compares the contents of the stale files with it and reads no mtime, so a clock step neither skips nor fires the gate, and an edit undone in the session does not gate (#1873). Without a baseline (a resumed or compacted session, a pruned file) the mtime rule above applies."
