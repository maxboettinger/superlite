# B459: a run end turns the fleet off only for the run folder that ended (#1459)

**Goal:** `backlog_run._run_end_lines` never turns a session fleet off while another run folder's worker in it still runs: the ended run leaves the shared fleet (its link and its own stopped workers go) and the fleet stays on for the others; the last run's end turns it off as before. An off that leaves the session pointer on the fleet it just turned off points it back at the session's fleet that is still on. `sl fleet off` (with or without `--plan`) is unchanged.
**Architecture:** backlog_run.py only: `_run_end_lines` splits the live workers by run with `fleet_io.run_of` / `fleet_io.of_run` (existing, #1164); two new helpers `_leave_fleet` and `_repoint`. docs/tools.md `backlog_run` row gains one clause.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-03-run-end-session-fleet-b459.md (this file, section Design; issue #1459).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/backlog_run.py, docs/tools.md, tests/scripts/test_backlog_run_end_session_1459.py. Never edit fleet.py, fleet_state.py, fleet_io.py, pyproject.toml (B416), commit_task.py (B457), guard_tools.py or agents/package-reviewer.md (B458).
- The existing run-end tests stay green unchanged: tests/scripts/test_backlog_run_end_590.py, test_backlog_run_end_1365.py, test_backlog_run_end_note_777.py, test_backlog_docs_590.py, test_backlog_cost_hooks_680.py. Their fake `fleet_state` has only `is_on`, `load`, `name_of`; their worker records name no run (`{"state": "stopped"}`), which count as this run's.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b459-the-run-end-of-a-golden-case-turns/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Issue #1459: a golden case runs its own backlog in a sealed copy under main's session; its run end calls `fleet.main(["off", "--plan", <copy>/.superlite])`. Expected: a run end turns the fleet off only for the run folder that ended; a session fleet that still serves another run folder with a live lead stays on.
Reproduced (real fleet_state, one session `s1`, runs A and B, herdr stubbed): (1) B linked to A's session folder `fleets/s1`, A's lead live: B's run end already keeps the fleet on, but prints `live workers W1 still run: sl fleet off stops and clears them` (that command stops A's lead, since `off` stops every run's workers) and leaves B linked; (2) A's live lead blocks `follow` (`_blocked`), so B's `fleet on` makes `fleets/s1-2` and `set_on` points the session pointer `sessions/s1.fleet` at it; B's run end turns `s1-2` off and leaves the pointer naming a deleted fleet, so `fleet_state.session_fleet("s1")` is None while A's fleet is on.
New run end, after the existing early returns and `main_cost.record_main` (HEAD = `run end: every batch shipped or parked; `):
- `live` = workers whose state is not `stopped`; `own` = live ones with `fleet_io.of_run(sd, w)` (a record naming no run counts as own); `other` = the rest. Both sorted by worker number as today.
- own and no other: unchanged `HEAD + "live workers <own> still run: sl fleet off stops and clears them"`.
- own and other: `HEAD + "live workers <own> still run: sl fleet stop --all --plan <sd> stops them; the fleet stays on for other runs (live workers <other>)"`; nothing changes.
- other only: `_leave_fleet(sd)`; with a link: `HEAD + "fleet stays on for other runs (live workers <other>); this run's link removed (stopped workers cleared: <n>)"`; without one (a plain fleet file): `HEAD + "fleet stays on for other runs (live workers <other>)"`. No `fleet off` call.
- none: `fleet off --plan sd` as today; after a 0 exit, `_repoint(gone)` where `gone` is the session folder `sd/fleet.json` linked to before the off (None for a plain file); when it returns a folder the off line gains `; this session's fleet is <folder> again`.
Ship lines (`ship_lines`) follow every variant as today.

Ruling: liveness by run uses `fleet_io.run_of` / `of_run` (#1164; a lead belongs to the run that spawned it through `SUPERLITE_FLEET_PARENT_DIR`) instead of a new run record, because fleet.json keeps no list of the runs it serves and every worker record names its run (lead's ruling).
Ruling: `_leave_fleet` clears only stopped workers whose `run_of` resolves to this run (records naming no run stay), because in a shared file such a record may belong to another run (lead's ruling).
Ruling: adjacent fix: `_repoint` repairs the session pointer an off left on a deleted fleet (reproduced case 2), inside the run end; `fleet_state.set_on` moving the pointer to a second session folder stays as it is (outside this batch's files) (lead's ruling).
Ruling: main's own `fleet: off` from the issue was not reproduced with fleet_state alone (main's run keeps its link to `fleets/s1` in both cases); the remaining suspect is the golden copy sharing main's session id (binding and pointer), a Follow-up for golden_seal (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  W["backlog wait / run"] --> RE["run_end(root, sd, p)"]
  RE --> RL["_run_end_lines"]
  RL --> SPLIT["live workers split by fleet_io.of_run"]
  SPLIT -->|"own live"| HINT["hint line, no change"]
  SPLIT -->|"other live only"| LEAVE["_leave_fleet(sd)"]
  SPLIT -->|"none live"| OFF["fleet.main off --plan sd"]
  OFF --> RP["_repoint(gone)"]
```

## File structure

- skills/subagent-driven-development/scripts/backlog_run.py: `_run_end_lines` split, `_leave_fleet`, `_repoint` (T1).
- tests/scripts/test_backlog_run_end_session_1459.py: T1's tests, real fleet_state.
- docs/tools.md: `backlog_run` row clause (T1).

## Task graph

```mermaid
flowchart LR
  T1[run end leaves a shared fleet]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 run end leaves a shared fleet :t1, 0, 442s
```

critical path: T1 (7.4 min) · peak width 1 · predicted build 7.4 min · predicted total ≈ 22.8 min

## Run end

### T1 run end leaves a shared fleet · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/backlog_run.py, tests/scripts/test_backlog_run_end_session_1459.py, docs/tools.md
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 5 min (2 components, about 150 LOC, fast tests)
**Covers:** Design
**Consumes:** fleet_io.run_of(w: dict) -> Path | None (existing) · fleet_io.of_run(sd, w: dict) -> bool (existing) · fleet_state.locked(sd), load(sd) -> dict, save(sd, data), path(sd) -> Path, pointer_path(sid) -> Path, session_fleet(sid=None) -> Path | None, remember(sd, sid=None), _fleets() -> Path, _owned(d, sid) -> bool (existing) · state.session_id() -> str | None (existing)
**Produces:** backlog_run._leave_fleet(sd: Path) -> int | None · backlog_run._repoint(gone: Path | None) -> Path | None
  e.g. `_leave_fleet(B)` with `B/fleet.json` a link to `fleets/s1/fleet.json` holding W1 (A, busy) and W2 (B, stopped) -> 1; afterwards W2 is gone from the shared file, W1 stays and `B/fleet.json` no longer exists; a plain `B/fleet.json` -> None and nothing changes
  e.g. `_repoint(fleets/s1-2)` with `sessions/s1.fleet` naming `fleets/s1-2` (deleted) and `fleets/s1` on and owned by `s1` -> `fleets/s1` and the pointer names it; pointer naming another folder, no session id, or no other owned fleet on -> None and the pointer is unchanged
**Review Focus:** state and protocol: `test_run_end_leaves_a_shared_fleet_on_for_another_runs_lead`, `test_last_run_end_turns_the_shared_fleet_off`, `test_run_end_with_own_and_other_live_workers_changes_nothing`, `test_run_end_points_the_session_back_at_its_live_fleet`, `test_repoint_keeps_a_pointer_it_did_not_cause`, `test_docs_1459_row`; the 590/1365/777/680 run-end tests unchanged
**Test code (contracts):** tests/scripts/test_backlog_run_end_session_1459.py with the real fleet_state, fleet and fleet_io: autouse fixture as tests/scripts/test_fleet_session_folder_786.py sets it up (`SUPERLITE_HOME` = tmp, `SUPERLITE_SESSION_ID=s1`, `SUPERLITE_FLEET_WORKER`, `SUPERLITE_STATE_DIR` and `CLAUDE_CODE_SESSION_ID` unset); herdr stubbed with monkeypatch (`herdr_client.exit_agent`, `close_pane`, `close_workspace` no-ops, `fleet._tel_fleet` no-op); runs `<tmp>/A/.superlite` and `<tmp>/B/.superlite` each holding run state (an `inline-flow.json` file), turned on with `fleet.main(["on", "--plan", str(sd)])`; worker records written under `fleet_state.locked(sd)` with `launch.env` naming their run (lead: `{"role": "lead", "state": "busy", "launch": {"env": {"SUPERLITE_STATE_DIR": <lead sd>, "SUPERLITE_FLEET_PARENT_DIR": str(A)}}}`, plain worker: `{"state": "stopped", "state_dir": str(B)}`); the backlog record and `run_end(root, sd, bs.path(root))` driven as tests/scripts/test_backlog_run_end_590.py does (batches all shipped; `br.sync_main` and `br._now_ms` patched there too):
- `test_run_end_leaves_a_shared_fleet_on_for_another_runs_lead`: A on, B on (B links to `fleets/s1`), then A's lead W1 busy, B's W2 stopped -> B's `run_end` == `[HEAD + "fleet stays on for other runs (live workers W1); this run's link removed (stopped workers cleared: 1)"]`; `fleet_state.is_on(A)` True; `(B / "fleet.json").exists()` False; W1 in A's workers, W2 not. This is the issue's test idea, first half.
- `test_last_run_end_turns_the_shared_fleet_off`: continue the case above, W1 set stopped -> A's `run_end` == `[HEAD + "fleet off (stopped workers cleared: 1)"]`; `is_on(A)` False; `fleets/s1/fleet.json` gone. Second half.
- `test_run_end_with_own_and_other_live_workers_changes_nothing`: shared fleet, A's lead W1 busy, B's W2 busy (`state_dir` B) -> B's `run_end` == `[HEAD + f"live workers W2 still run: sl fleet stop --all --plan {B} stops them; the fleet stays on for other runs (live workers W1)"]`; fleet file unchanged, B still linked.
- `test_run_end_points_the_session_back_at_its_live_fleet`: A on, A's lead W1 busy, then B on (B gets `fleets/s1-2`, the pointer names it) -> B's `run_end` == `[HEAD + f"fleet off (stopped workers cleared: 0); this session's fleet is {fleets/s1 resolved} again"]`; `fleet_state.session_fleet("s1")` resolves to `fleets/s1`; `is_on(A)` True.
- `test_repoint_keeps_a_pointer_it_did_not_cause`: `_repoint(None)` -> None; pointer naming `fleets/s1` (on) and `_repoint(<tmp>/home/fleets/s1-2)` -> None, pointer text unchanged; with `SUPERLITE_SESSION_ID` unset -> None.
- `test_docs_1459_row`: docs/tools.md's `| \`backlog_run\` |` row contains `#1459` and `this run's link removed`.
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement, 4 run the new file plus tests/scripts/test_backlog_run_end_590.py, test_backlog_run_end_1365.py, test_backlog_run_end_note_777.py, test_backlog_docs_590.py, test_backlog_cost_hooks_680.py, test_fleet_session_folder_786.py: PASS
**Notes:** in `_run_end_lines` import `fleet_io` lazily next to `fleet` and `fleet_state`. `_leave_fleet(sd)`: return None unless `(sd / "fleet.json").is_symlink()`; under `fleet_state.locked(sd)` load, drop each worker with state `stopped` whose `run_of` is not None and resolves to `sd.resolve()`, save, count them; then unlink `sd / "fleet.json"` (only the link). `_repoint(gone)`: compute `gone` before the off as `fleet_state.path(sd).parent.resolve()` only when `sd/fleet.json` is a symlink; inside `_repoint` wrap everything in `try/except Exception: return None` (a hint, as `ship_lines`; the 590 tests' fake fleet_state has no `pointer_path`); return None when `gone` is None, `state.session_id()` is None, `fleet_state.session_fleet(sid)` is not None, or the pointer's first line does not resolve to `gone`; else take the folders of `fleet_state._fleets()` named `sid` or `f"{sid}-{n}"` (n digits), in numeric order, first with `fleet_state._owned(d, sid)`, `fleet_state.remember(d, sid)`, return `d.resolve()`. docs/tools.md `backlog_run` row: after `turns main's fleet off when only stopped workers remain` insert `; while another run's worker in the same session fleet still runs, the fleet stays on and the ended run only leaves it (\`fleet stays on for other runs (live workers ...); this run's link removed (stopped workers cleared: N)\`), and an off that left the session pointer on the fleet it ended points it back at the session's fleet that is on (#1459)`. Module and function docstrings: one clause each naming #1459.

## Review Focus

- run end (state): which workers count as this run's; a shared file never deleted while another run's worker is live; only the ended run's link and stopped records go; the last run's end still turns the fleet off; `sl fleet off` untouched.
- session pointer (protocol): repointed only when the off itself left it on a deleted fleet; never to another session's fleet.
**Probe entry:** none (library code under `backlog wait`; the cases are the named tests above)

## Self-review

Every Design bullet maps to T1; no placeholders; one task, so no shared files; existing run-end tests named as regression guards.
