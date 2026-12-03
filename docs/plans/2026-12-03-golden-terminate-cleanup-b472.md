# B472: a stopped golden run ends its leads and removes its folders (#1489)

**Goal:** SIGTERM and SIGHUP end `sl golden run` and the golden part of `sl release` the way Ctrl-C does: every attempt stops its lead, the lead's own workers and their fleets, and its folders go. One `golden-gh-*` folder per process, removed at its end. `sl release --help` says that `--dry-run` runs the paid golden cases and that `--no-golden` skips them.
**Architecture:** `golden_seal` gets one command runner `call` that ends a running command (its whole process group) when the shared `ABORT` event is set; `golden.run` turns SIGHUP and SIGTERM into one KeyboardInterrupt in the main thread, sets `ABORT`, and the attempts' `finally` clauses clean up; `release._golden` reports the stop as exit 130.
**Tech stack:** Python 3 stdlib scripts, pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-03-golden-terminate-cleanup-b472.md (this file, section Design; issue #1489).
**Detail:** contracts
**Wave0:** none
**Coverage:** off (bounded change of an existing flow)

## Global constraints

- Files this batch may touch: docs/release.md, docs/tools.md, skills/subagent-driven-development/scripts/golden.py, golden_seal.py, release.py (same folder), tests/scripts/test_golden.py, test_golden_seal.py, test_release.py. Never edit golden_remote.py, golden_case.py, fleet*.py or backlog*.py.
- Every code line of these scripts keeps its trailing complexity comment (`# O(...)`), as the neighbouring lines do. Python 3.10+, stdlib only, full type annotations (`uv run ruff check` and `uv run ty check` must pass).
- No test starts a real lead, a real Herdr call or a real `gh`; every test that sets `golden.ABORT` clears it again, and every test that changes a signal handler restores it.
- No formatter runs on any file (superlite names no format command).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b472-golden-terminate-cleanup/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today only `golden attempt` (`_host_attempt`) handles SIGHUP and SIGTERM. `golden.run` (used by `golden run` and `sl release`) dies on SIGTERM without its `finally` clauses, and even on an interrupt its threads sit up to 300 s in a `backlog wait` child before they clean up. `golden_seal._env` creates the gh folder without a lock, and each `cleanup` drops the folder while the other case still uses it.

### Runner

`golden_seal.call(cmd, cwd, timeout, env, stop, detach)` runs one command and returns `(exit code, stripped stdout + stderr)`: 124 `timeout`, 127 an OSError's text, 130 `stopped`. Without `stop` it is today's `subprocess.run` (`detach` adds `start_new_session=True`). With `stop` (an Event) the command runs in its own process group; a set event returns `(130, "stopped")` without a start, and an event set during the run ends the group within `POLL_S` (0.5 s): SIGTERM, then SIGKILL after `KILL_S` (5 s). Any exception in the waiting thread (a KeyboardInterrupt too) ends the group first. `golden_seal.ABORT` is the one event; `golden.ABORT` is the same object. `start` and `wait` pass `stop=ABORT`; `golden._run` (hidden tests) too.

### Cleanup

`golden_seal.cleanup(clone)` runs `fleet.py stop --all --plan <clone>/.superlite`, then the same for every `<clone>/.claude/worktrees/*/.superlite` that holds a `fleet.json` (the lead's own fleet: a worker that outlived a lead already marked stopped, or started while the lead was stopped), then the clone's own again when its first call failed, then removes the clone. The stop calls are detached, so a signal to the run's process group does not cut them.

### Signals

`golden._interruptible()` is a context manager: in the main thread SIGHUP and SIGTERM raise one KeyboardInterrupt (`_hangup`), later ones are ignored so the cleanup ends, the old handlers come back at the end; in another thread it does nothing; a signal the caller ignores (nohup) stays ignored, except for `golden attempt`, which always listens (`ignored=True`, as today). `golden.run` runs inside it; an interrupted run waits for the attempts' cleanup, removes the work folder and the gh folder, and keeps the rows it had. `golden.main` prints one line and returns 130; `release._golden` the same, before any bump.

Ruling: a stopped attempt writes no result row: it is neither red nor green (lead's ruling).
Ruling: the gh folder is dropped at the end of `golden.run`, of `golden attempt` and at exit, no longer by each `cleanup`, since a parallel case still uses it (lead's ruling).
Ruling: a signal after the golden run (bump, tag, push) keeps today's behaviour; #1489 asks only for the attempts (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
sequenceDiagram
  participant H as "harness"
  participant M as "golden.run main thread"
  participant A as "attempt threads"
  participant S as "golden_seal"
  H->>M: "SIGTERM or SIGHUP"
  M->>M: "KeyboardInterrupt, ABORT.set()"
  A->>S: "wait or start ends within 0.5 s (130)"
  A->>S: "cleanup: stop clone fleet, then worktree fleets"
  M->>S: "drop_gh, work folder removed"
  M-->>H: "exit 130"
```

## File structure

- skills/subagent-driven-development/scripts/golden_seal.py: the stoppable runner, the one gh folder, the wider cleanup (T1).
- tests/scripts/test_golden_seal.py: its tests (T1).
- skills/subagent-driven-development/scripts/golden.py: signals of `run` and `attempt`, exit 130 (T2).
- tests/scripts/test_golden.py: its tests (T2).
- skills/subagent-driven-development/scripts/release.py: exit 130 and the help text (T3).
- tests/scripts/test_release.py, docs/release.md, docs/tools.md: its tests and the docs of all three (T3).

## Task graph

```mermaid
flowchart LR
  T1[golden_seal runner and cleanup]
  T2[golden signals]
  T3[release exit 130, help, docs]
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
  T1 golden_seal stoppable runner one gh f :t1, 0, 308s
  T2 golden SIGHUP and SIGTERM end a run l :t2, 308, 311s
  section lane 2
  T3 release exit 130 help text docs :t3, 0, 286s
```

critical path: T1 → T2 (10.3 min) · peak width 2 · predicted build 10.3 min · predicted total ≈ 24.0 min

## Golden stop

### T1 golden_seal: stoppable runner, one gh folder, nested fleets · Complexity 4 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/golden_seal.py, tests/scripts/test_golden_seal.py
**Components:** 1
**LOC owned:** 130
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (1 component, about 130 LOC, fast tests)
**Covers:** Runner, Cleanup
**Consumes:** worktree.PARENT: str (existing, ".claude/worktrees")
**Produces:** golden_seal.ABORT: threading.Event · golden_seal.call(cmd: list[str], cwd: str | Path | None = None, timeout: float | None = None, env: dict[str, str] | None = None, stop: threading.Event | None = None, detach: bool = False) -> tuple[int, str] · golden_seal.drop_gh() -> None
e.g. call(["true"]) -> (0, "")
e.g. call(["sleep", "60"], stop=<a set event>) -> (130, "stopped")
e.g. call(["sleep", "60"], timeout=1) -> (124, "timeout")
**Review Focus:** state (threads, process groups): the tests below
**Test code (contracts):** tests/scripts/test_golden_seal.py. Update what exists: the helper `fake`'s `_run` takes `**kw` (record calls as today); `gs._drop_gh` becomes `gs.drop_gh`; `test_run_env_has_no_gh_login` and `test_seal_leaves_the_gh_keychain_login_readable` end with `gs.drop_gh()`; `test_gh_config_folder_goes_with_cleanup_and_exit` becomes `test_gh_config_folder_goes_at_the_end`: `registered == [gs.drop_gh]` once, `gs.cleanup(tmp_path / "gone")` and the cleanup of an existing clone (with `_run` faked) leave the folder, `gs.drop_gh()` removes it, a later `gs._env()` makes a new one and the exit hook removes that. A new autouse fixture clears `gs.ABORT` after each test. New tests:
- `test_gh_folder_one_per_process_1489`: TMPDIR = tmp_path, `gs.tempfile.tempdir` None, fresh `_GH_DIR` and `_EXIT`, `gs.atexit.register` faked, `gs.tempfile.mkdtemp` wrapped to sleep 0.05 s first; 8 threads through one Barrier call `gs._env()`; all give the same GH_CONFIG_DIR, `len(list(tmp_path.glob("golden-gh-*"))) == 1`, the exit hook is registered once.
- `test_call_stops_the_whole_group_1489`: `sh -c 'sleep 60 & echo $! > <pidfile>; sleep 60'` with a stop event that a `threading.Timer` sets once the pid file exists (or after 1 s): returns `(130, "stopped")` in under 10 s and the sleep's pid is gone (`os.kill(pid, 0)` raises ProcessLookupError within 5 s).
- `test_call_stop_set_before_start_1489`: a set event returns `(130, "stopped")` and the command (`touch <file>`) never ran.
- `test_call_with_stop_timeout_and_output_1489`: with an unset event, `call([sys.executable, "-c", "print('a')"], stop=ev) == (0, "a")`; `call(["sleep", "60"], timeout=0.5, stop=ev) == (124, "timeout")` in under 10 s; a missing binary gives exit 127.
- `test_call_interrupt_ends_the_command_1489`: in the main thread, Popen's `communicate` patched to raise KeyboardInterrupt on its first call: `call` raises KeyboardInterrupt and the child is dead.
- `test_start_and_wait_stop_on_abort_1489`: with the recording `fake`, `gs.start(tmp_path)` and `gs.wait(tmp_path)` pass `stop=gs.ABORT`; `_run` giving `(130, "stopped")`: `wait` returns `{"state": "timeout", "reason": "stopped"}`, `start` returns `{"ok": False, "lead": None, "out": "stopped"}`.
- `test_cleanup_stops_the_fleets_of_the_worktrees_1489`: a clone with `.claude/worktrees/w1/.superlite/fleet.json`, `.claude/worktrees/w2/.superlite/` (no fleet.json) and `w3/.superlite/fleet.json`: the calls are `stop --all --plan` for the clone's `.superlite`, then w1's, then w3's, each with `detach=True` and cwd the clone; the clone is gone after.
- `test_cleanup_stops_the_clone_again_after_a_failure_1489`: the first call returns `(124, "timeout")`: the clone's stop runs again last; with `(0, "")` it runs once.
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement, 4 run the file plus tests/scripts/test_golden.py, test_golden_case.py, test_golden_results_main_925.py and test_golden_remote_1040.py: PASS
**Notes:** `_run(cmd, cwd=None, timeout=None, stop=None, detach=False)` stays the module's runner and is `call(..., env=_env(), ...)`; without `stop` it must still go through `subprocess.run` (existing tests patch it). Constants `POLL_S = 0.5`, `KILL_S = 5`, `STOP_TIMEOUT = 120`. With `stop`: `Popen(..., start_new_session=True)`, text mode utf-8 with errors replace, `communicate(timeout=POLL_S)` in a loop; ending a group is `os.killpg(p.pid, SIGTERM)`, `communicate(timeout=KILL_S)`, then SIGKILL and `communicate(timeout=KILL_S)` once more (OSError and TimeoutExpired suppressed). `_env` takes a module lock around the check, mkdtemp and the atexit registration; `drop_gh` takes the same lock. The function `worktree` of this module shadows the module name: import `from worktree import PARENT` inside `cleanup`. Update the module docstring (`call`, `drop_gh`, `cleanup`).

### T2 golden: SIGHUP and SIGTERM end a run like Ctrl-C · Complexity 4 (O-1) · Est. context 36k
**Owns:** skills/subagent-driven-development/scripts/golden.py, tests/scripts/test_golden.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Est. time:** 4.5 min (1 component, about 140 LOC, fast tests)
**Covers:** Signals
**Consumes:** golden_seal.ABORT: threading.Event (T1) · golden_seal.call(cmd: list[str], cwd: str | Path | None = None, timeout: float | None = None, env: dict[str, str] | None = None, stop: threading.Event | None = None, detach: bool = False) -> tuple[int, str] (T1) · golden_seal.drop_gh() -> None (T1)
**Produces:** none (behaviour of golden.run and golden.main: KeyboardInterrupt out of run, exit 130 out of main)
**Review Focus:** state (signals, threads): the tests below
**Test code (contracts):** tests/scripts/test_golden.py. Update what exists: an autouse fixture clears `golden.ABORT` after each test; `test_hangup_raises_keyboard_interrupt` resets the once-flag first and asserts that a second call returns None. New tests:
- `test_abort_is_the_seals_event_1489`: `golden.ABORT is golden_seal.ABORT` (import golden_seal in the test).
- `test_signal_ends_a_run_like_ctrl_c_1489`, parametrized over SIGTERM and SIGHUP and over the entry (`golden.run` and `golden.main(["run", "--ids", "small,typical", "--root", R])`): a child Python process (started with SIGHUP and SIGTERM at SIG_DFL, TMPDIR in tmp_path, no SUPERLITE_FLEET_WORKER) imports golden, replaces `golden.golden_seal` (and passes the same fake as `seal` for `golden.run`) by a fake seal whose `seal` makes the clone folder, whose `start` writes `started-<case>` and whose `wait` blocks in 0.05 s steps until `golden.ABORT.is_set()` (then returns a timeout), whose `cleanup` writes `cleaned-<case>` after 0.3 s, and whose `drop_gh` writes `dropped`; `golden_case.cases` gives the two cases for the main entry. The test waits until both `started-*` files exist (deadline 20 s), sends the signal to the child's pid, sends it a second time 0.1 s later, and waits for the child (30 s): both `cleaned-*` files and `dropped` exist, no `golden-*` folder is left in TMPDIR, no result row was written, the exit code is 130 (the `golden.run` script exits 130 on KeyboardInterrupt), and the main entry's stderr holds the line `golden: stopped; leads, workers and work folder are cleaned up` and no `Traceback`.
- `test_run_leaves_signals_as_they_were_1489`: after `golden.run` with a passing Fake the two handlers are what they were, inside (seen from the fake's `seal`, read with `signal.getsignal`) SIGTERM's is `golden._hangup`.
- `test_run_keeps_an_ignored_hangup_1489`: SIGHUP set to SIG_IGN before: it is still SIG_IGN inside the run and after it.
- `test_run_in_a_thread_sets_no_handler_1489`: `golden.run` in a `threading.Thread` with a passing Fake returns its row.
- `test_stopped_attempt_skips_hidden_tests_1489`: `golden.ABORT` set by the fake's `wait` (which returns parked): `golden._attempt` raises RuntimeError, `cleanup` ran once and `hidden_run` never ran.
- `test_run_drops_the_gh_folder_1489`: a Fake with a counting `drop_gh`: called once after the cleanups, also when an attempt raises; a Fake without it still works.
- `test_hidden_run_ends_on_abort_1489`: `golden._run(["sleep", "60"])` with `golden.ABORT` set by a Timer after 0.3 s returns exit 130 in under 10 s.
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement, 4 run the file plus tests/scripts/test_golden_results_main_925.py, test_golden_remote_1040.py, test_golden_case.py and test_release.py: PASS
**Notes:** `ABORT = golden_seal.ABORT`; bind the runner at import (`_call = golden_seal.call`), since tests replace `golden.golden_seal`; `_run(cmd, cwd=None, timeout=None)` keeps its signature and is `_call(cmd, cwd, timeout, stop=ABORT)`. `_interruptible(ignored: bool = False)` per the Design; `signal.getsignal` giving None restores SIG_DFL; `_hangup` raises KeyboardInterrupt once per `_interruptible` (a module list `_HUNG`, cleared on entry) and returns after that. In `run` the submits move inside the inner `try` (a signal between submit and result must set ABORT too); after `ex.shutdown` re-raise as today; the outer `finally` writes the rows, removes `work` and calls `getattr(seal, "drop_gh", None)`, each in its own `finally` step. `_attempt`: right after `_await`, a set ABORT raises `RuntimeError("golden run stopped")` (the finally cleans up, no row). `_host_attempt` uses `_interruptible(ignored=True)`, clears ABORT first and drops the gh folder through `getattr(golden_seal, "drop_gh", None)`; its exit 130 and its existing tests stay. `main`'s `run` branch: KeyboardInterrupt prints `golden: stopped; leads, workers and work folder are cleaned up` on stderr and returns 130. Module docstring: one sentence on Ctrl-C, SIGTERM and SIGHUP (exit 130, #1489).

### T3 release: exit 130, help text, docs · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/release.py, tests/scripts/test_release.py, docs/release.md, docs/tools.md
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (1 component, about 60 LOC, fast tests)
**Covers:** Signals
**Consumes:** golden.run(cases: list[dict[str, Any]], src: Path, out: Path) -> list[dict[str, Any]] (existing)
**Produces:** none (CLI behaviour and docs)
**Review Focus:** protocol (exit codes): the tests below
**Test code (contracts):** tests/scripts/test_release.py, new:
- `test_golden_interrupt_exit_130_1489`, parametrized with and without `--dry-run`: `release.golden.run` raising KeyboardInterrupt: `go(fx, "minor", ...) == 130`, stderr holds `golden run stopped: its leads and workers are stopped, nothing is released`, stdout is empty, no bump, commit, push or `gh release` command ran (`_no_publish(fx)`), and the ship lock is free (`ship_lock.holder(release._ship_lock(Path(fx["root"])))` is falsy).
- `test_help_names_the_golden_cost_1489`: COLUMNS=400, `release.main(["--help"]) == 0`; the output holds `still runs the paid golden cases (minor 2, major 3 lead runs, a red one once more); add --no-golden to skip them` and `skip the paid golden cases; only with --dry-run`.
- `test_docs_name_the_stop_1489`: docs/release.md holds the line `- 130: stopped by Ctrl-C, SIGTERM or SIGHUP during the golden run; nothing is released`, the text `--no-golden` in its `` `--dry-run` runs `` sentence and the Golden runs bullet below; docs/tools.md's release row holds `130 stopped by Ctrl-C, SIGTERM or SIGHUP during the golden run`; `release.__doc__` (whitespace joined) holds `130 stopped by Ctrl-C, SIGTERM or SIGHUP during the golden run`.
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement, 4 run the file plus tests/scripts/test_doc_contract.py and test_plan_flag_every_tool_1312.py: PASS
**Notes:** in `_golden`, `except KeyboardInterrupt` beside the existing `except Exception`: print the line with `_err`, return 130; `main` already returns that code. Help strings: `--dry-run`: `print what would be released and change nothing; it still runs the paid golden cases (minor 2, major 3 lead runs, a red one once more); add --no-golden to skip them`; `--no-golden`: `skip the paid golden cases; only with --dry-run`. docs/release.md: the exit code line above after `4:`; the last sentence of the release section becomes ``` `--dry-run` runs the paid golden batches too (`--no-golden` skips them) and prints `would release v<version> (tag v<version>, stable -> v<version>)`. ```; a new Golden runs bullet: `- Ctrl-C, SIGTERM and SIGHUP end a run (exit 130, #1489): each attempt stops its lead, the lead's workers and every fleet in the copy's worktrees, the copies, the work folder and the one golden-gh folder are removed, and the stopped attempt writes no row. After a SIGKILL, stop each copy and each lead worktree by hand: sl fleet stop --all --plan <folder>/.superlite.` (with backticks around the command). docs/tools.md: the golden row gains `Ctrl-C, SIGTERM and SIGHUP stop the leads and their workers, remove the copies and exit 130 (#1489)`, the release row `--dry-run` runs the golden batches unless `--no-golden`, and `130 stopped by Ctrl-C, SIGTERM or SIGHUP during the golden run` after its exit 4 text. Keep every phrase existing doc tests pin.

## Review Focus

- golden stop (concurrency, CLI): state (a signal in any phase of a run, a second signal during cleanup, parallel `_env`, process groups that outlive their leader, a cleanup whose first stop call fails), protocol (exit codes 130, 2 and 1 stay apart, no release after a stop). Probe entry: none (each call starts processes or a paid run; the cases are named tests of the owning tasks).

**Probe entry:** none (each call starts processes or a paid run)
