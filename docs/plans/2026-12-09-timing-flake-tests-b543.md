# B543: timing tests survive a stepping wall clock and a loaded runner

**Goal:** the seven timing flakes of #1797, #1801, #1802, #1803, #1804, #1809 and #1817 stop: elapsed time and deadlines read the monotonic clock, epoch comparisons tolerate a 20 to 40 s clock step, and pt_review's producer server start survives load.
**Architecture:** one production change each in full_gate.run_admitted (monotonic limit, wall `since`) and pt_review.ServerHandle (monotonic 60 s wait, a last read, a failure text that names exit or timeout); the rest are test edits plus one guard test that scans tests/ for wall-clock spans.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b543.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Clock steps seen on the remote test host: 20 to 40 s. Epoch tolerance in tests: 120 s (60 s where a test file already uses 60).
- Evidence for each edit: .superlite/research/R1.md (line table), R2.md, R3.md, R4.md in the run root.
- Never run the whole pytest suite on this Mac; run only the test files the task touches with `sl run_tests --fast <files> --task Tn`.
- pt_review.py is listed by the later batch B553; tests/e2e/tui_driver.py and the other test files outside the brief's list are held by no started batch. Every edit keeps each test's assertion meaning: only the clock source or the tolerance changes.

Ruling: #1797's scope is every SAFE-MONOTONIC row in R1 (elapsed asserts and deadline loops, 18 files), not only the 15 asserts the issue counted, since a deadline loop breaks the same way under a forward step (lead's ruling).
Ruling: ServerHandle's default wait goes from 20 to 60 s: a healthy start returns at its READY line and a dead child at once, so only a hung child waits longer (lead's ruling, #1817).
Ruling: the host clock sync #1797 asks for is a system change a lead cannot make; notes.md carries it as a `Left undone:` line (lead's ruling).
LAYERS: unit tui

## Main diagram

```mermaid
flowchart LR
  FG["full_gate.run_admitted"] -->|"monotonic t0, now, admitted"| L["limit and wait_limit"]
  FG -->|"wall since"| N[(".lockwait note")]
  SH["pt_review.ServerHandle"] -->|"monotonic 60 s wait"| R["READY line in out.txt"]
  SH -->|"exited rc or in T s + stderr"| E["error text"]
  G["test_monotonic_elapsed_1797"] -->|"scans"| TS["tests/**/*.py"]
```

## File structure

- skills/subagent-driven-development/scripts/full_gate.py: run_admitted clock source.
- tests/scripts/test_full_gate_655.py: limit-from-admission outcome test, clock-step test, wall `since`.
- skills/subagent-driven-development/scripts/pt_review.py: ServerHandle wait and failure text.
- tests/scripts/test_pt_review_server_start_1817.py (new): ServerHandle start under a clock step, exit, hang.
- tests/scripts/test_test_layers.py, test_run_tests_close_incidents.py, test_packet_run_start.py, test_mark_inline_flow.py, test_human_gate.py, test_worktree_link_1573.py, test_run_tests_tree_state_511.py: epoch comparisons.
- tests/scripts/test_monotonic_elapsed_1797.py (new) and the 18 files of T4: monotonic spans.

## Task graph

```mermaid
flowchart LR
  T1[full_gate monotonic limit]
  T2[ServerHandle robust start]
  T3[epoch tests tolerate steps]
  T4[monotonic spans in tests]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T4 monotonic spans in tests :t4, 0, 710s
  section lane 2
  T3 epoch tests tolerate steps :t3, 0, 704s
  section lane 3
  T2 ServerHandle robust start :t2, 0, 670s
  section lane 4
  T1 full_gate monotonic limit :t1, 0, 658s
```

critical path: T4 (11.8 min) · peak width 4 · predicted build 11.8 min · predicted total ≈ 35.0 min

## gate

**Probe entry:** none (run_admitted takes an argv prefix and a command; its tests drive it with a stub gate script)

### T1 full_gate monotonic limit · Complexity 3 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/full_gate.py, tests/scripts/test_full_gate_655.py
**Components:** 1
**LOC owned:** 45
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 45 LOC, fast tests)
**Covers:** 1
**Consumes:** full_gate.run_admitted(prefix: list[str], cmd: str | list[str], ...) -> _Done (existing)
**Produces:** none (run_admitted keeps its signature; `t0`, `now`, `admitted` become time.monotonic() readings, the note's `since` one time.time() reading taken beside t0)
**Review Focus:** state: `test_wall_clock_step_does_not_fire_the_limit`: monkeypatch `full_gate.time.time` to return the real time plus 100 s more on each call; `run_admitted([gate, "run", "--"], "sleep 0.5; echo done", limit=3)` returns returncode 0 and stdout "done\n" (the old code raises TimeoutExpired). `test_limit_counts_from_admission` (rewritten, no elapsed bound): `run_admitted([gate, "run", "--"], "sleep 0.5; echo done", limit=3, env={**os.environ, "GATE_SLEEP": "4"})` returns returncode 0, stdout "done\n" and `waited >= 3.5` (a limit counted from the call fires at the first poll after admission). `test_wait_line_and_note` gains `abs(seen[0]["since"] - time.time()) < 60` (a monotonic `since` fails it).
**Steps:** 1 write the clock-step test and the `since` assert, 2 run the file: both FAIL on the unchanged full_gate.py, 3 switch t0/now to time.monotonic() and add `since = time.time()` for the note, 4 rewrite test_limit_counts_from_admission, 5 run test_full_gate_655.py and tests/scripts/test_run_tests_admission_655.py: PASS, 6 DONE.
**Notes:** `test_timeout_carries_output` still proves the limit fires; keep it unchanged.

## server

**Probe entry:** none (ServerHandle starts a child process; its tests build a tiny server module in tmp_path)

### T2 ServerHandle robust start · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_pt_review_server_start_1817.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 90 LOC, fast tests)
**Covers:** 2
**Consumes:** pt_review.ServerHandle(root: Path, target: str, args: str | None, timeout: float = 20.0) (existing)
**Produces:** none (ServerHandle's `timeout` default becomes 60.0; `error` texts `server did not start: exited <rc>` and `server did not start in <timeout:g> s`, each followed by `: <stderr tail>` when stderr is not empty)
**Review Focus:** state: `test_wall_clock_step_does_not_end_the_wait`: a server module like test_pt_review_unwrap_1436.py's SERVER (stdlib HTTPServer on port 0) in tmp_path, `pt_review.time.time` monkeypatched to add 100 s per call: `ServerHandle(tmp_path, "srv1817.make", None, timeout=20)` gets `info` and `error is None`. `test_exited_child_names_its_exit_code`: a module whose import runs `os._exit(3)`: `error == "server did not start: exited 3"`. `test_hung_child_names_the_wait`: a factory that sleeps 30 s, `timeout=0.5`: `error == "server did not start in 0.5 s"`, and `close()` leaves no live child (`proc.poll() is not None`). `test_default_wait_is_60_s`: `inspect.signature(pt_review.ServerHandle).parameters["timeout"].default == 60.0`. `test_ready_after_the_last_poll_counts`: out.txt gets the READY line only after the deadline passes (monkeypatch `pt_review.time.sleep` to write it on its last call, or a factory that sleeps just past a 0.3 s timeout before READY): `info` is set.
**Steps:** 1 write the five tests, 2 run them: the clock-step, exit, hang and default tests FAIL, 3 change ServerHandle.__init__ (monotonic deadline, 60.0 default, one read after the loop, the two error texts, `close()` unchanged), 4 run the new file plus tests/scripts/test_pt_review_unwrap_1436.py, test_pt_review_serve_args_838.py, test_pt_review_noise_batch.py, test_pyrun_worktree_env_1145.py, test_pt_review.py and test_pt_review_part3_env_1244.py: PASS, 5 DONE.
**Notes:** keep the `server did not start` prefix and the `"needs arguments" in err` path at pt_review.py:1803. If `test_ready_after_the_last_poll_counts` cannot be made deterministic without a sleep shorter than 0.3 s, drop it and say so in the report.

## tests

**Probe entry:** none (test-only edits)

### T3 epoch tests tolerate steps · Complexity 3 (O-1) · Est. context 38k
**Owns:** tests/scripts/test_test_layers.py, tests/scripts/test_run_tests_close_incidents.py, tests/scripts/test_packet_run_start.py, tests/scripts/test_mark_inline_flow.py, tests/scripts/test_human_gate.py, tests/scripts/test_worktree_link_1573.py, tests/scripts/test_run_tests_tree_state_511.py
**Components:** 2
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (2 components, about 60 LOC, fast tests)
**Covers:** 3
**Consumes:** none (existing tests only)
**Produces:** none (test-only)
**Review Focus:** state: `test_hook_ignores_changes_outside_stale_layers_in_the_session` (test_test_layers.py:594): drop both sleeps; `st = (repo/"agents"/"a.md").stat(); start = max(st.st_mtime, st.st_ctime) + 1`; `transcript = session_log(tmp_path, start)`; `os.utime` docs/notes.md and, after its write, commands/a.md to `(start + 60, start + 60)`; both asserts unchanged. test_run_tests_close_incidents.py: one helper `age(tmp_path)` rewrites every `epoch` in .superlite/incidents.jsonl to `epoch - 3600`; call it after each red run in test_green_task_run_closes_its_dash_failures, test_green_run_of_another_task_keeps_it_open and test_red_runs_close_no_dash_failure (R2 B). test_packet_run_start.py:57 and :69: `abs(e["epoch"] - before) < 60`, `abs(s["started"] - before) < 60`. Epoch brackets to `abs(x - now) < 120` with `now` read after the call: test_mark_inline_flow.py:50 (`data["at"]`), test_human_gate.py:172 (`rec["t"]`, in ms: 120000), test_worktree_link_1573.py:53, :81, :95, test_run_tests_tree_state_511.py:60 (its guarded value 1000 stays far outside).
**Steps:** 1 edit the seven files as listed, 2 run them with `sl run_tests --fast <the seven files> --task T3`: PASS, 3 DONE.
**Notes:** no red run: the flake needs a clock step; report `Red run: none - test-only`. Keep every other assert of these files unchanged.

### T4 monotonic spans in tests · Complexity 2 (O-1) · Est. context 40k
**Owns:** tests/scripts/test_monotonic_elapsed_1797.py, tests/bench/test_replay_682.py, tests/e2e/tui_driver.py, tests/regression/test_full_lock_ancestor_holder_479.py, tests/scripts/test_compact_inline_1573.py, tests/scripts/test_external_repo_review_pt.py, tests/scripts/test_fleet_report_labelled_500.py, tests/scripts/test_full_lock_queue_655.py, tests/scripts/test_golden.py, tests/scripts/test_golden_seal.py, tests/scripts/test_guard_mktemp_1217.py, tests/scripts/test_metrics_history.py, tests/scripts/test_packet_stale.py, tests/scripts/test_pt_review_ts_methods.py, tests/scripts/test_record_human_reply_stdin_489.py, tests/scripts/test_session_end_feedback_1646.py, tests/scripts/test_probe_run.py, tests/scripts/test_test_layers_evals_wait_1696.py, tests/scripts/test_worktree_scratch_816.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 3 min (2 components, about 110 LOC, fast tests)
**Covers:** 4
**Consumes:** none (existing tests only)
**Produces:** none (test-only)
**Review Focus:** `test_monotonic_elapsed_1797.py`: `WALL_SPAN` is one compiled regex matching `while time.time() <`, `time.time() - t0` (also `- t`, `- start`, `- begin`, `- t1`) and `time.time() < end` (also `< deadline`); `test_pattern_shapes`: it matches `"while time.time() < end:"`, `"assert time.time() - t0 < 5"`, `"assert time.time() < deadline"`, and not `"old = time.time() - 3600"`, `"before = time.time()"`, `"os.utime(p, (time.time() - 60, time.time() - 60))"`, `"assert time.monotonic() - t0 < 5"`; `test_no_wall_clock_spans_in_tests`: scanning every `tests/**/*.py` except paths with a `fixtures` part and itself gives `[]`, else it fails listing `path:line: text`. Edits: every SAFE-MONOTONIC row of .superlite/research/R1.md: the start reading and the compared reading become `time.monotonic()` (`t0 = time.monotonic()`, `end = time.monotonic() + N`, `while time.monotonic() < end`); a stored stamp beside them (`started`, `time`, `seen`, a pointer time) stays `time.time()`. test_session_end_feedback_1646.py also: `wait_for` default 30 s (was 10), the call at :88-89 uses 30, and the fake sl at :78 writes `echo "$@" > {out}.tmp && mv {out}.tmp {out}`.
**Steps:** 1 write test_monotonic_elapsed_1797.py, 2 run it: test_no_wall_clock_spans_in_tests FAILS listing the 18 files, 3 edit the 18 files, 4 run it again: PASS, then `sl run_tests --fast` on the 18 files (one call, `--task T4`): PASS, 5 DONE.
**Notes:** tests/e2e/tui_driver.py lies outside tests/scripts; the guard still scans it. Count `import time` per file: add `import time` nowhere new.

## Review Focus

- T1 and T2: each new test fails on the unchanged production file (red run in the report).
- The `.lockwait` note keeps epoch `since`; status.py and run_tests.py read it as wall time.
- ServerHandle callers that pass `timeout` (test_pt_review_noise_batch 0.2 s, test_pyrun_worktree_env_1145 1 s) keep their fast failure.
- No converted line feeds a value that production code stores or compares with wall time (R1's WALL-NEEDED rows stay wall).

## Self-review

Spec sections 1 to 4 map to T1 to T4; no two tasks share a file; no edges, the four tasks run at once.
