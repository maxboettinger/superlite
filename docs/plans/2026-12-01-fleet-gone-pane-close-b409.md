# Superlite: every fleet spawn closes its pane on Gone; lead-brief file lists in docs (B409: #1341, #1345)

**Goal:** a lead start (`fleet spawn --role lead`, `fleet_lead`) and a remote worker start (`fleet_remote_worker.spawn`) whose worker record vanishes (`fleet_state.Gone`) close their pane, as a local spawn does since #1311 (#1341); docs/fleet.md names the two lead-brief file lists of #1294 (#1345).
**Architecture:** `fleet._INFLIGHT` (the worker a spawn has a pane for and has not finished) gains a helper `fleet._inflight` that every spawn path calls right after `open_pane`; `fleet._stopped_line` (the one BLOCKED line of a stopped or Gone spawn) closes a remote entry's pane on its machine and drops its host tree when the record is gone; the lead and remote paths clear the entry where `_spawn` does.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issues #1341 #1345.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off
**Max chars:** 30000

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Files this batch may touch: docs/fleet.md, skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/fleet_lead.py, skills/subagent-driven-development/scripts/fleet_remote_worker.py, tests/scripts/test_fleet_lead.py, plus the new test files and tests/scripts/test_docs_b95_fleet.py that a task Owns. Existing tests stay green; an existing test file changes only when your task Owns it. An existing test whose verdict your change flips outside your Owns: stop and report it.
- Verify with `sl run_tests --fast <your test files> --task Tn`, then once more with the existing test files your task's Notes name.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b409-fleet-pane-close-and-lead-brief-doc/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit

## Design

### 1. In-flight registration (#1341)

Ruling: #1341 (main's ruling: register the pane in `_INFLIGHT`): `fleet._inflight(sd, wid, pane, machine=None, project=None)` clears `fleet._INFLIGHT`, then sets `sd`, `wid`, `pane`, and `machine` plus `project` (as `str`) only when `machine` is given, so no key of an earlier spawn survives. Local `_spawn` (fleet.py:736), `fleet_lead._spawn_lead` and `fleet_remote_worker.spawn` call it right after `open_pane` returns.
Ruling: #1341 (lead's): the lead and remote paths clear the entry where `_spawn` does: right after the `set_state(..., "blocked")` of a failed start (lead `fail()`; remote `_signed_out` and the startup `HerdrError` branch) and after the ready `_launch_line`. A record that vanished makes that `set_state` raise `Gone` first, so the entry stays for the Gone handler.

### 2. The Gone handler closes every pane (#1341)

Ruling: #1341 (lead's): `fleet._stopped_line` closes the pane of an entry with a `machine` inside `hc.on(machine)`; a local entry closes as today (no `hc.on` call). When the record is gone and the entry has a `machine`, it also drops the worker's host tree with `fleet_remote_worker._drop(machine, project, sd, wid)`, since no later `fleet stop` can find it; a remote worker whose record still exists keeps its tree for `fleet stop` (adjacent fix: every other failed remote start drops its tree). Each cleanup call stays inside `contextlib.suppress(Exception)`; the BLOCKED text is unchanged (`; Wn pane closed` or `; Wn left blocked`).
Ruling: #1341 (lead's): the brief-send fallback in `fleet._spawn_cmd` (fleet.py:1630) handles a vanished record for a remote worker too: `fleet._inflight(sd, w["id"], w["pane_id"], machine=w.get("machine"), project=state.project(sd) if w.get("machine") else None)`, then `raise fs.Gone(...)`, for `--machine` and placed workers alike. `fleet_lead.start_plan_lead`'s brief-send `except` does the same for a lead whose record vanished (no machine) instead of `fleet.stop`, which cannot close the pane of a vanished record.
Ruling: #1341 (lead's): a placed remote spawn (`placed`, fleet.py:1600) that raises `fs.Gone` is re-raised like a `ValueError` instead of falling back to a local start: the fleet file is gone for the local start too, and the fallback would overwrite the remote entry and leave its pane open.

### 3. Docs (#1341, #1345)

Ruling: #1345 (lead's): docs/fleet.md's Batch leads section names `Files other started batches hold` and `Files later, unstarted batches list` with what each means (B399's ruling text); the Commands bullet of #1311 says a lead's and a remote worker's pane close too. tests/scripts/test_docs_b95_fleet.py pins the new names instead of `Files other open batches own` (no other started batch holds it).

Ruling: accept predicted 31.3 min - T2 calls T1's `fleet._inflight`, so the lead task waits for T1's commit - a few minutes of wall time.

```mermaid
flowchart LR
  SP["_spawn (local)"] --> REG["fleet._inflight(sd, wid, pane, machine, project)"]
  LD["fleet_lead._spawn_lead"] --> REG
  RW["fleet_remote_worker.spawn"] --> REG
  BR["brief-send fallbacks: _spawn_cmd, start_plan_lead"] --> REG
  REG --> E["fleet._INFLIGHT"]
  G["fs.Gone in fleet.main spawn"] --> SL["fleet._stopped_line"]
  E --> SL
  SL --> CL["hc.close_pane (inside hc.on(machine) when remote)"]
  SL --> DR["fleet_remote_worker._drop (remote, record gone)"]
```

## File structure

- `skills/subagent-driven-development/scripts/fleet.py`: `_inflight`, remote close and tree drop in `_stopped_line`, the two `_spawn_cmd` changes (T1).
- `skills/subagent-driven-development/scripts/fleet_remote_worker.py`: registers and clears the entry in `spawn` and `_signed_out` (T1).
- `skills/subagent-driven-development/scripts/fleet_lead.py`: registers and clears the entry in `_spawn_lead`; the `start_plan_lead` brief-send fallback (T2).
- `docs/fleet.md`, `tests/scripts/test_docs_b95_fleet.py`: the two doc sentences and their pin (T3).

```mermaid
flowchart LR
  T1[fleet inflight and remote close]
  T2[lead start closes its pane]
  T3[docs fleet.md]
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
  T1 fleet inflight and remote close :t1, 0, 536s
  T2 lead start closes its pane :t2, 536, 471s
  section lane 2
  T3 docs fleet.md :t3, 0, 450s
```

critical path: T1 → T2 (16.8 min) · peak width 2 · predicted build 16.8 min · predicted total ≈ 31.3 min (target ✗ 11.0)

## Fleet spawn

**Probe entry:** none (CLI scripts driven through fakes; every case is a named test in its task)
Review Focus: state (which entry `_INFLIGHT` holds after each start path; stale keys), error (Gone at each `set_state`, cleanup failures swallowed), protocol (remote close inside `hc.on(machine)`; tree dropped only when the record is gone).

### T1 fleet inflight and remote close · Complexity 5 (O-1) · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/fleet_remote_worker.py, tests/scripts/test_fleet_remote_gone_1341.py, tests/scripts/test_fleet_spawn_gone_1341.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Covers:** 1, 2
**Produces:** fleet._inflight(sd, wid: str, pane: str, machine: str | None = None, project=None) -> None, e.g. `_inflight(sd, "W2", "p2")` -> `fleet._INFLIGHT == {"sd": sd, "wid": "W2", "pane": "p2"}`; `_inflight(sd, "W3", "w6:p1", machine="m1", project=Path("/p"))` -> `{"sd": sd, "wid": "W3", "pane": "w6:p1", "machine": "m1", "project": "/p"}`; a call after that second one with no machine leaves no `machine` or `project` key
**Review Focus:** in tests/scripts/test_fleet_spawn_gone_1341.py (test_fleet's `world`, `fleet.main(["on"])` first): `test_inflight_replaces_the_whole_entry` (the Produces examples); `test_stopped_line_closes_remote_pane_on_its_machine_and_drops_tree` (no W9 record, `_inflight(world.sd, "W9", "p9", machine="m1", project="/p")`, `fleet_remote_worker._drop` and `fleet.hc.on` recorded: `_stopped_line(None, 0, "fleet spawn: x") == 3`, stdout `BLOCKED: fleet spawn: x; W9 pane closed\n`, `close_pane("p9")` called while `on("m1")` is open, drops `[("m1", "/p", world.sd, "W9")]`); `test_stopped_line_keeps_tree_of_recorded_remote_worker` (W1 recorded via `fleet_state.add_worker`, entry with machine "m1": stdout ends `; W1 left blocked\n`, W1 state `blocked`, pane closed inside `on("m1")`, no drop); `test_stopped_line_local_entry_never_calls_on` (local entry: `close_pane("p1")`, no `on` call); `test_placed_remote_gone_is_not_started_locally` (`fleet._placed` returns "m1"; `fleet.spawn` with `machine="m1"` calls `fleet._inflight(sd, "W1", "p1", machine="m1", project="/p")` and raises `fleet_state.Gone("W1", fleet_state.path(world.sd))`; a spawn without machine fails the test; `fleet.main(["spawn", "--role", "research", "--brief", B, "--plan", str(world.sd)]) == 3`, stdout is one line starting `BLOCKED: fleet spawn: W1 has no record in` and ending `; W1 pane closed`); `test_remote_brief_send_with_vanished_record_closes_its_pane` (`--machine m1 --brief B`, `fleet.spawn` returns `{"id": "W1", "pane_id": "p1", "machine": "m1", ...}` with no W1 record, `fleet_io.send_brief` raises `KeyError("W1")`: exit 3, stdout ends `; W1 pane closed\n`, `close_pane("p1")` inside `on("m1")`, drop called for W1). In tests/scripts/test_fleet_remote_gone_1341.py (`world` and `Routed` from test_fleet_remote_worker): `test_remote_start_with_vanished_record_leaves_its_pane_in_flight` (the record is dropped once the agent starts, e.g. in a patched `wait_state`: `rw.spawn(...)` raises `fs.Gone`, `fleet._INFLIGHT` holds wid "W1", pane "w6:p1", the machine label and `str(project)`); `test_remote_start_ready_clears_inflight` (a normal `rw.spawn` leaves `fleet._INFLIGHT == {}`); `test_remote_signed_out_clears_inflight` (the login screen path: `SystemExit` 3, `fleet._INFLIGHT == {}`)
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- `_INFLIGHT` is at fleet.py:1494, `_stopped_line` at :1501, local registration at :736 (replace with `_inflight(sd, wid, pane)`), the brief-send fallback at :1630 (`if not a.machine and ...`: drop `not a.machine`), the placed branch at :1600-1611 (re-raise `fs.Gone` beside the `ValueError` re-raise). Import `fleet_remote_worker` lazily inside `_stopped_line` (it imports fleet).
- fleet_remote_worker.spawn: register after `open_pane` (:253) with `machine=label, project=project`; clear `fleet._INFLIGHT` after `fs.set_state(sd, wid, "blocked")` in the startup `HerdrError` branch (:279) and in `_signed_out` (:383), and after the ready `_launch_line` (:285).
- Every test resets `fleet._INFLIGHT` (clear it at the start and end, e.g. an autouse fixture in each new file).
- Also run: tests/scripts/test_fleet_spawn_gone_1311.py tests/scripts/test_fleet_spawn_stopped_783.py tests/scripts/test_fleet_remote_worker.py tests/scripts/test_fleet_remote_worker_1109_1112.py tests/scripts/test_fleet.py

### T2 lead start closes its pane · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet_lead.py, tests/scripts/test_fleet_lead.py
**Components:** 1
**LOC owned:** 80
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Covers:** 1, 2
**Consumes:** fleet._inflight (T1)
**Review Focus:** in tests/scripts/test_fleet_lead.py (existing `world` fixture, `fleet.main(["on"])` first, `fleet._INFLIGHT` cleared before and after each new test): `test_lead_start_whose_record_vanishes_leaves_its_pane_in_flight` (the W1 record is dropped once the agent starts, e.g. a patched `world.fh.read_screen`: `fl.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})` raises `fleet.fs.Gone`, `fleet._INFLIGHT == {"sd": world.sd, "wid": "W1", "pane": "w6:p1"}`; then `fleet._stopped_line(None, 0, "fleet spawn: x") == 3`, stdout ends `; W1 pane closed\n`, `("close_pane", "w6:p1") in world.fh.calls`); `test_lead_start_clears_inflight` (a normal `spawn_lead` leaves `fleet._INFLIGHT == {}`); `test_failed_lead_start_clears_inflight` (a start error that is neither slow nor no-shell: `SystemExit` code 3, `fleet._INFLIGHT == {}`); `test_plan_lead_brief_send_with_vanished_record_raises_gone` (`start_plan_lead` on a plan in another git checkout, as tests/scripts/test_fleet_plan_lead_906.py builds it; the lead record is dropped before `fleet_io.send_brief` fails with `KeyError`: `start_plan_lead` raises `fleet.fs.Gone` and `fleet._INFLIGHT` holds the lead's id and pane_id; `fleet.stop` is not called)
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- `_spawn_lead` (fleet_lead.py:146): `fleet._inflight(main_sd, wid, pane)` right after `fleet.open_pane` (:174); `fleet._INFLIGHT.clear()` right after `fs.set_state(main_sd, wid, "blocked")` in `fail()` (:183) and after `fleet._launch_line` (:241).
- `start_plan_lead` (:320-324): in the `except`, when `rec["id"] not in fleet.fs.workers(sd)`, call `fleet._inflight(sd, rec["id"], rec["pane_id"])` and `raise fleet.fs.Gone(rec["id"], fleet.fs.path(sd))`; else keep `fleet.stop` and the BLOCKED line. `fleet.main`'s spawn handler turns the Gone into the `; Wn pane closed` line.
- Also run: tests/scripts/test_fleet_plan_lead_906.py tests/scripts/test_fleet_lead_b87.py tests/scripts/test_fleet_lead_shell_551.py tests/scripts/test_fleet_lead_signed_out_880.py tests/scripts/test_fleet_lead_record_577.py tests/scripts/test_fleet_lead_config_681.py tests/scripts/test_fleet_spawn_gone_1311.py

## Docs

### T3 docs fleet.md · Complexity 1 (O-1) · Est. context 22k
**Owns:** docs/fleet.md, tests/scripts/test_docs_b95_fleet.py
**Components:** 1
**LOC owned:** 12
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Covers:** 3
**Review Focus:** `test_batch_leads_section` pins `Files other started batches hold` and `Files later, unstarted batches list` instead of `Files other open batches own`; new `test_gone_spawn_closes_every_pane`: section("Commands") holds `a lead's or remote worker's pane is closed too` and not `pane stays open`.
**Steps:** 1 edit the test file, 2 run: FAIL, 3 edit docs/fleet.md, 4 run: PASS
**Notes:**
- docs/fleet.md line 96, replace exactly `a local worker's pane is closed (the line ends `; Wn pane closed`), a lead's or remote worker's pane stays open.` with `the pane of the worker being started is closed (the line ends `; Wn pane closed`); a lead's or remote worker's pane is closed too, a remote one on its machine, where its tree is dropped as well (#1341).`
- docs/fleet.md line 135, replace exactly `and each lead brief lists `Files other open batches own`.` with `and each lead brief lists `Files other started batches hold` (running, needs_decision and parked batches; a file a lead needs from there becomes a `Follow-up:` line) and `Files later, unstarted batches list` (planned batches; a lead may edit such a file when its issues need it and names each one in notes.md) (#1294).`
- tests/scripts/test_docs_b95_fleet.py: in `test_batch_leads_section` replace the token `"Files other open batches own"` with `"Files other started batches hold", "Files later, unstarted batches list"`; append `def test_gone_spawn_closes_every_pane():` with `text = section("Commands")`, `assert "a lead's or remote worker's pane is closed too" in text` and `assert "pane stays open" not in text`.
- Verify: `sl run_tests --fast tests/scripts/test_docs_b95_fleet.py tests/scripts/test_backlog_user_docs.py tests/scripts/test_backlog_absent_user_740.py --task T3`.

## Self-review

- Coverage: Design 1 and 2 by T1 (fleet, remote) and T2 (lead); 3 by T3.
- T2 waits for T1 only for `fleet._inflight`; T3 edits no code.
- No two parallel tasks share a file (T1 and T3, T2 and T3 disjoint).
