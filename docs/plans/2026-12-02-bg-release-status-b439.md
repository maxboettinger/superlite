# B439: fleet status, fleet report and the backlog status hint use fleet_io.bg_released (#1415)

**Goal:** the BG_MS release rule (`fleet_io.bg_released`) that `fleet wait` and `backlog wait` share also holds in `fleet status`, `fleet report` and the `next:` hint of `backlog status`: a bg stop at least BG_MS old with a json-valid report on a pane that is not working counts as the worker's answer; a younger one, or one on a working pane, stays held.
**Architecture:** fleet.py `_held_bg` gains a lazy pane-state getter and returns False when `bg_released` holds; `_ended_stop` passes it a getter over one shared herdr agent listing per command. backlog_state.py `_lead_hint` counts a bg lead stop as stopped when `bg_released` holds for the lead pane's herdr state.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1415.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/backlog_state.py and the two new test files named in the tasks. Never edit fleet_io.py, backlog_run.py, docs/fleet.md, skills/subagent-driven-development/fleet.md or any other file.
- The release rule stays in `fleet_io.bg_released(rec, st, now)` (B437): callers pass the pane's herdr state and `now`; they never re-implement the transcript or report check.
- Pane state is read as fleet wait reads it: the herdr agent listing (`agent_states()`), `.get(<agent name>)`; an unreachable herdr or an agent missing from the listing is None, which counts as not working.
- Read herdr only for a bg stop that has a transcript and is at least `fleet_io.BG_MS` old; a young bg stop or a non-bg stop never triggers a herdr call.
- Every code line keeps the repo's trailing `# ... | O(...)` complexity comment style.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b439-use-fleet-io-bg-released-in-fleet-s/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Ruling: the pane state comes from one herdr agent listing per `fleet status` or `fleet report` call (fleet.py `_hc_call("agent_states")`, None or a failure gives an empty listing), cached in a dict the caller passes to `_ended_stop` (because fleet wait reads the same listing once per poll, and status loops over every worker) (lead's ruling).
Ruling: herdr is read only for a bg stop with a transcript at least BG_MS old (because a young stop can never be released and status and report stay as fast as today) (lead's ruling).
Ruling: `_lead_hint` keeps its signed-out and fresh-question handling as is (because both of its hints already say to run sl backlog wait, and the issue names only the release rule) (lead's ruling).
Ruling: the docs sentences about IDLE-BG in fleet status and fleet report (docs/fleet.md, held by started batch B431, and skills/subagent-driven-development/fleet.md:54, whose edit would add the headless layer, as B421 ruled) become one Follow-up (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  S["fleet status"] --> E["fleet._ended_stop(sd, wid, w, states)"]
  R["fleet report"] --> E
  E --> H["fleet._held_bg(rec, w, st)"]
  H --> B["fleet_io.bg_released(rec, st, now)"]
  L["backlog_state._lead_hint"] --> B
  H -. "lazy, old bg stop only" .-> P["herdr agent_states listing"]
  L -. "lazy, old bg stop only" .-> P
```

## File structure

- skills/subagent-driven-development/scripts/fleet.py: `_pane_state`, `_held_bg` with the getter, `_ended_stop` with the listing cache, the status and report loops pass one cache (T1).
- tests/scripts/test_bg_release_fleet_1415.py: T1's tests.
- skills/subagent-driven-development/scripts/backlog_state.py: `_lead_hint` counts a released bg lead stop as stopped (T2).
- tests/scripts/test_bg_release_hint_1415.py: T2's tests.

## Task graph

```mermaid
flowchart LR
  T1[fleet status and report release]
  T2[backlog status hint release]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 fleet status and report release :t1, 0, 483s
  section lane 2
  T2 backlog status hint release :t2, 0, 474s
```

critical path: T1 (8.0 min) · peak width 2 · predicted build 8.0 min · predicted total ≈ 22.5 min

## Fleet

### T1 fleet status and report release · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_bg_release_fleet_1415.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 110 LOC, fast tests)
**Covers:** 1, 3
**Consumes:** fleet_io.bg_released(rec: dict | None, st: str | None, now: int) -> bool (existing) · fleet_io.waiting_bg(rec) -> bool (existing) · fleet_io.now_ms() -> int (existing) · fleet_io.BG_MS (existing) · fleet._hc_call(name, *args) (existing) · fleet_state.name_of(sd, wid, w) -> str (existing)
**Produces:** fleet._pane_state(sd, wid: str, w: dict, cache: dict) -> str | None · fleet._held_bg(rec: dict | None, w: dict | None = None, st=None) -> bool (st: a no-argument callable giving the pane's herdr state) · fleet._ended_stop(sd, wid: str, w: dict, states: dict | None = None) -> dict | None
**Review Focus:** state: release only at age >= BG_MS with a json-valid report on a pane not `working`; one listing per command; no herdr read for a young stop.
**Test code (contracts):** tests/scripts/test_bg_release_fleet_1415.py, built on test_fleet_report_stop_1366.py's `on` fixture and `_worker` helper and test_bg_release_1409.py's `transcript` helper with test_fleet_wait_stale_stop_1165's `REPORT` (json-valid) and test_fleet_wait_bg_1180's `PAUSED` (not json-valid); `fio.now_ms` is monkeypatched to a fixed NOW; worker W4 is `state="busy", task="T3", sent=1000`; its stop record in `<sd>/metrics.jsonl` is `{"ev": "stop", "t": T, "agent_id": "W4", "bg": true, "transcript": <REPORT transcript>, "last": "Status: DONE"}`; herdr's listing comes from `fleet.hc.agent_states` (monkeypatched, counting calls):
- `test_status_shows_old_complete_bg_stop_reported`: T = NOW - BG_MS - 1000, listing `{<W4 name>: "idle"}` -> `fleet status` output holds `W4 reported `.
- `test_status_keeps_young_bg_stop_busy`: T = NOW - 3000 -> output holds `W4 busy ` and the listing was called 0 times.
- `test_status_keeps_old_bg_stop_busy_while_working`: T = NOW - BG_MS - 1000, listing `{<W4 name>: "working"}` -> `W4 busy `.
- `test_status_old_bg_stop_unreachable_herdr_reported`: T = NOW - BG_MS - 1000, `agent_states` raises `fleet.hc.HerdrError("unreachable", "x")` -> `W4 reported ` (None counts as not working).
- `test_status_keeps_old_paused_bg_stop_busy`: PAUSED transcript, T = NOW - BG_MS - 1000, pane "idle" -> `W4 busy `.
- `test_status_reads_one_listing_for_two_workers`: W4 and W5 both busy with old complete bg stops -> both `reported`, listing called exactly once.
- `test_report_prints_old_complete_bg_stop`: T = NOW - BG_MS - 1000, pane "idle" -> `fleet report W4` returns 0, stdout is REPORT's report text (`fio.report_text` of the transcript), stderr holds `turn ended, not collected`.
- `test_report_refuses_young_bg_stop`: T = NOW - 3000 -> `fleet report W4` returns nonzero and stderr holds `error: W4 is busy on T3; run sl fleet wait W4 first`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (and test_fleet_report_stop_1366.py, test_fleet_status_579.py, test_fleet_wait_bg_1180.py stay green)
**Notes:** `_held_bg` keeps today's held condition (waiting_bg, not signed out, not a lead's fresh question); when that holds and `st` is given, it reads `now = fio.now_ms()` and returns False when the record has a transcript, `now - int(rec["t"]) >= fio.BG_MS` and `fio.bg_released(rec, st(), now)`. `_pane_state` fills `cache["v"]` once with `_hc_call("agent_states") or {}` and returns `cache["v"].get(fs.name_of(sd, wid, w))`. `_ended_stop` passes `lambda: _pane_state(sd, wid, w, states if states is not None else {})`; the `fleet status` loop and the `_report` loop each create one `{}` before the loop and pass it.

## Backlog

### T2 backlog status hint release · Complexity 2 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/backlog_state.py, tests/scripts/test_bg_release_hint_1415.py
**Components:** 1
**LOC owned:** 80
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 80 LOC, fast tests)
**Covers:** 2, 3
**Consumes:** fleet_io.bg_released(rec: dict | None, st: str | None, now: int) -> bool (existing) · fleet_io.latest_stop(sd, wid, since) -> dict | None (existing) · fleet_io.now_ms() -> int (existing) · fleet_io.BG_MS (existing) · herdr_client.agent_states() -> dict (existing)
**Produces:** backlog_state._lead_released(rec: dict, agent: str | None) -> bool
**Review Focus:** state: a released bg lead stop names `lead Wn stopped: run sl backlog wait`; a young or working one keeps today's hint; no herdr read for a young stop.
**Test code (contracts):** tests/scripts/test_bg_release_hint_1415.py, built on test_backlog_status_1377.py's `doc`, `running` and `row_next` helpers and test_bg_release_1409.py's `transcript` and `LEAD` (json-valid lead report); batch B2 runs with `lead="W2", since=1000, agent="sl-m-W2"`; the lead's stop record in the run's `metrics.jsonl` is `{"ev": "stop", "t": 2000, "agent_id": "W2", "bg": true, "transcript": <LEAD transcript>, "last": "Status: BLOCKED - tui red"}`; `fleet_io.now_ms` is monkeypatched; `herdr_client.agent_states` is monkeypatched (counting calls); `bs.status_lines(doc([running()]), sd=<run sd>)`:
- `test_hint_names_lead_with_old_complete_bg_stop`: now = 2000 + BG_MS + 1000, listing `{"sl-m-W2": "done"}` -> `row_next` == `lead W2 stopped: run sl backlog wait`.
- `test_hint_skips_young_bg_stop`: now = 2000 + 3000 -> `row_next` == `sl backlog wait` and the listing was called 0 times.
- `test_hint_skips_old_bg_stop_while_working`: now = 2000 + BG_MS + 1000, listing `{"sl-m-W2": "working"}` -> `sl backlog wait`.
- `test_hint_old_bg_stop_unreachable_herdr_stopped`: now = 2000 + BG_MS + 1000, `agent_states` raises `herdr_client.HerdrError("unreachable", "x")` -> `lead W2 stopped: run sl backlog wait`.
- `test_hint_old_bg_stop_without_report_skipped`: a transcript whose answer is not json-valid (test_fleet_wait_bg_1180's `PAUSED`), now = 2000 + BG_MS + 1000, pane "done" -> `sl backlog wait`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (and test_backlog_status_hint_1308.py, test_backlog_status_1377.py stay green)
**Notes:** in `_lead_hint`, `stop = rec is not None and (not fleet_io.waiting_bg(rec) or _lead_released(rec, b.get("agent")))`. `_lead_released` returns False unless the record has a transcript and `fleet_io.now_ms() - int(rec["t"]) >= fleet_io.BG_MS`; then it reads `herdr_client.agent_states().get(agent)` (lazy `import herdr_client`; `herdr_client.HerdrError` gives None) and returns `fleet_io.bg_released(rec, st, now)`. `_lead_hint`'s existing except list still guards it.

## Review Focus

- fleet (CLI, state): app type CLI; categories state, protocol; risks: a herdr read per worker in `fleet status` (must be one listing), a young bg stop released, a working pane released.
- backlog_state (CLI, state): app type CLI; categories state; risks: the hint says stopped while backlog wait still holds the stop (the two must agree on age, report and pane state).
**Probe entry:** none (fleet status, fleet report and backlog status read live herdr panes and run state; the cases are named tests in T1 and T2)

## Self-review

Coverage: spec 1 -> T1, spec 2 -> T2, spec 3 -> T1 and T2. No placeholders. T1 and T2 share no file and no edge. Consumes are all existing code.
