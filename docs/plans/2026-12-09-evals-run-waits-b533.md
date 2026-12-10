# A second `test_layers.py run evals` waits on the live run instead of starting a second suite (#1696)

**Goal:** `python3 scripts/test_layers.py run evals` (and `run headless`, `run tui`), started while a live run of the same layer holds the run lock for the same layer hash, waits on that run and starts no second command; it reports the first run's outcome (green, red, or still running after the wait).
**Architecture:** `scripts/test_layers.py` `cmd_run` gains one check before it claims the lock (`layer_store.start_run`): `live_holder(state, layer, before)` returns the pid of another live run of this layer recorded with the same digests and no `wait` field; `wait_for_exit(pid, wait)` polls that pid with `layer_store.pid_alive` until it exits or the wait (`unit_wait(args)`: `--wait`, else `SUPERLITE_UNIT_WAIT`, else 540 s) ends. The unit layer keeps its #630 resume (`pending_wait`) and never takes the new path. No change to `scripts/layer_store.py`.
**Tech stack:** Python 3.10+ stdlib, pytest (through `sl run_tests`).
**Spec:** this file, section Design; issue #1696.
**Detail:** contracts
**Coverage:** off
**Target-min:** 11
**Wave0:** none

Global constraints:
- Every new or changed code line in `scripts/test_layers.py` keeps the trailing `# O(...)` complexity comment the existing lines carry; `uv run ruff check` and `uv run ty check` stay clean on the changed files.
- New tests go in the new test file the task Owns; existing test files stay unchanged and green.
- Verify with `/Users/max/github/superlite/skills/subagent-driven-development/scripts/sl run_tests --fast <own test file> tests/scripts/test_test_layers.py tests/scripts/test_test_layers_resume_630.py tests/scripts/test_test_layers_wait_494.py tests/scripts/test_test_layers_wait_detail_1566.py tests/scripts/test_test_layers_eval_cap_1598.py --task T1`; never the whole suite.
- Standing note from main (sl backlog note): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b533-evals-run-waits/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

Ruling: the wait covers headless, tui and evals, the layers whose run is the `test_layers.py` process itself; unit keeps its #630 resume of the recorded background run (because the issue names unit's behaviour as the model, and unit's live first call ends in a recorded `run_tests --wait` that `pending_wait` already resumes) - cost if wrong: one more layer branch.
Ruling: the second call waits only on a run with the same layer hash, as unit does (#630); a run of changed files starts its own command (because the lock and `status` key a run by its hash, and a run of other files does not answer for these) - cost if wrong: two suites when files change during a run.
Ruling: the wait is `unit_wait(args)` (`--wait`, else `SUPERLITE_UNIT_WAIT`, else 540 s), and the poll is the holder's pid, not the lock (because the first run calls `end_run` before it writes its green stamp, so a lock poll would read red; its pid lives until the stamp is written) - cost if wrong: none.
Ruling: no atomic check-and-claim in `layer_store` (because the issue's second call starts while the first already runs; two calls within the same milliseconds stay possible) - cost if wrong: a rare second suite.
Ruling: `**Detail:** contracts` - cost if wrong: an implementer asks once.
LAYERS: unit

```mermaid
flowchart LR
  R2["second run evals"] --> D["layer_digests, hash before"]
  D --> H{"live_holder: lock pid alive, same hash, no wait field, not this pid"}
  H -- "no" --> S["start_run, run the command (unchanged)"]
  H -- "pid N" --> W{"wait_for_exit N within wait"}
  W -- "still alive" --> RUN["layer: running, exit 4, lock untouched"]
  W -- "exited" --> G{"is_green before"}
  G -- "yes" --> GR["layer: green, no command"]
  G -- "no" --> RED["layer: red, exit 1, no command"]
```

## Design

Today `cmd_run` calls `layer_store.start_run(state, layer, before, os.getpid())` and starts the layer's command whatever the lock holds, so a second `run evals` while the first runs costs a second suite, and both write `evals/results/last.json`. `status` already reads such a run as `running (run in progress)` through `layer_store.running`.

The second call now looks at the lock before it claims it. `live_holder` reads `layer_store.pending(state, layer)` and returns its `pid` when: the layer is not `unit`, the record's `digest` equals `before`, it has no `wait` key, the pid is an int (not a bool), above 0, not `os.getpid()`, and `layer_store.pid_alive(pid)` is true; else None. With a holder, the call prints `<layer>: waiting on the run started earlier (pid N)` to stderr, calls no `start_run` and no command, and waits with `wait_for_exit(pid, unit_wait(args))`, which polls `layer_store.pid_alive` every `POLL_S = 1.0` seconds (the last sleep cut to the time left) and returns True once the pid is gone, False at the deadline.

Outcomes, one line on stdout each, then the next layer of the same call:
- still alive: `<layer>: running (pid N started earlier still runs after S s; run `python3 scripts/test_layers.py run <layer>` again to wait on it)`; the call ends exit 4 unless another layer was red (exit 1); the lock keeps the first run's record.
- exited and `layer_store.is_green(state, layer, before)`: `<layer>: green (stamped by the run of pid N started earlier)`; nothing is written.
- exited, not green: `<layer>: red (the run of pid N started earlier ended without a green stamp; run again to start a new run)`; exit 1.

A dead holder, a holder with another hash, or no record: the call runs as today.

## Task graph

```mermaid
flowchart LR
  T1[evals run waits]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 Second layer run waits on the live ru :t1, 0, 685s
```

critical path: T1 (11.4 min) · peak width 1 · predicted build 11.4 min · predicted total ≈ 33.6 min (target ✗ 11.0)

## Package: test_layers run

**Probe entry:** none (cmd_run starts layer commands that spend quota; the named tests cover it)

### T1 Second layer run waits on the live run · Complexity 3 (O-1) · Est. context 36k
**Owns:** scripts/test_layers.py, tests/scripts/test_test_layers_evals_wait_1696.py, docs/testing.md
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (1 component, about 150 LOC, fast tests)
**Consumes:** layer_store.pending(store: Path, layer: str) -> dict[str, Any] (existing) · layer_store.pid_alive(pid: int) -> bool (existing) · layer_store.is_green(store: Path, layer: str, digest: str) -> bool (existing) · test_layers.unit_wait(args: argparse.Namespace) -> float (existing)
**Produces:** test_layers.live_holder(state: Path, layer: str, before: str) -> int | None · test_layers.wait_for_exit(pid: int, wait: float) -> bool
**Review Focus:** `test_second_run_waits_and_starts_no_command[evals|headless|tui]`; `test_second_run_reports_red_of_first`; `test_second_run_times_out_running_and_keeps_lock`; `test_changed_files_start_own_run`; `test_dead_holder_starts_new_run`; `test_unit_never_waits_on_live_holder`
**Test code (contracts):** in `tests/scripts/test_test_layers_evals_wait_1696.py`, importing `cli`, `repo`, `store_file`, `SCRIPT` from `test_test_layers` (its `repo` fixture holds `skills/a/SKILL.md`, `evals/c/prompt.md`, `hooks/session-start`, `tests/e2e/harness.py`). `first(repo, layer, body)` starts `[sys.executable, SCRIPT, "run", layer, "--command-override", f"{layer}={body}", "--root", repo, "--state", store_file(repo)]` with `subprocess.Popen` (env `SUPERLITE_TEST_LAYERS=""`), starts a daemon thread on `proc.wait` at once (a zombie child reads alive to `os.kill(pid, 0)`), and waits up to 10 s for the count file the body writes. `count` is a file in tmp_path; each body begins `echo run >> <count>;`.
- `test_second_run_waits_and_starts_no_command`, parametrized over `evals`, `headless`, `tui`: first body `...; sleep 3; exit 0`; second `cli(repo, "run", layer, "--command-override", f"{layer}=echo run >> {count}", "--wait", "30")` returns 0, stdout holds `f"{layer}: green (stamped by the run of pid {p.pid}"`, stderr holds `f"waiting on the run started earlier (pid {p.pid})"`, the count file has exactly 1 line, and the first exits 0.
- `test_second_run_reports_red_of_first`: evals, first body `...; sleep 2; exit 1`; second returns 1, stdout holds `evals: red (the run of pid`, count 1 line.
- `test_second_run_times_out_running_and_keeps_lock`: evals, first body `...; sleep 30`; second with `--wait 1` returns 4, stdout holds `evals: running (pid` and ``run `python3 scripts/test_layers.py run evals` again``, count 1 line, and `layer_store.pending(store_file(repo), "evals")["pid"] == p.pid`; kill the first after.
- `test_changed_files_start_own_run`: evals, first body `...; sleep 30`; append a line to `repo/evals/c/prompt.md`; second returns 0, stderr lacks `waiting on`, count 2 lines; kill the first after.
- `test_dead_holder_starts_new_run`: `layer_store.start_run(store_file(repo), "evals", <layer hash of repo>, <pid of a finished, reaped process>)`; `run evals` with the count body returns 0, count 1 line, no `waiting on`.
- `test_unit_never_waits_on_live_holder`: `layer_store.start_run(store_file(repo), "unit", <unit layer hash>, <pid of a live sleep>)` with no `wait`; `run unit --command-override "unit=echo run >> <count>"` returns 0 and count has 1 line; `live_holder(store_file(repo), "unit", <hash>) is None`.
- The layer hash comes from `test_layers.hash_digests(test_layers.layer_digests(layer, repo))`.
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 implement `live_holder`, `wait_for_exit` and the `cmd_run` branch (before `layer_store.start_run`, only when `pending_wait` returned None), 4 run: PASS, 5 docs.
**Notes:** Outcome lines and the stderr waiting line are in the Design section, word for word. `unit_wait` keeps its name. docs/testing.md: after the paragraph that starts "`run` writes a lock (`running.json`", add one paragraph saying that `run headless`, `run tui` and `run evals` wait on a live run of the same layer whose lock hash equals theirs instead of starting the command, for up to the `run --wait` time, and name the three outcome lines and exit codes 0, 1 and 4; in the paragraph that starts "`run --wait S` sets the unit layer's wait", say it also sets this wait. In-process tests with `FakeStore` never reach the new branch (their locks are not held by a live pid); confirm by running tests/scripts/test_test_layers.py.

## Review Focus

Package test_layers run: app type CLI and concurrency; categories protocol (exit codes 0, 1, 4 and output lines), state (lock record kept on timeout, no claim while waiting, pid reuse ignored), file (the store under `--state`). Specific risks: the first run removes the lock before it writes its green stamp, so the wait polls the pid; a zombie child reads alive to `os.kill(pid, 0)`, so tests reap the first run in a thread.

## Running-app checks

None: a CLI change, covered by the named tests.

## Self-review

Coverage: the issue's done line is `test_second_run_waits_and_starts_no_command[evals]`. No placeholders. One task, no edges. Shapes: `live_holder` returns one pid or None.
