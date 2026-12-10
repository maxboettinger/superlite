# B509: T3 threads get settled, `--role researcher` is research, open_pane skips paneless workers (#1565, #1574, #1641)

**Goal:** (1) every fleet worker and opinion member T3 thread the coordinator is done with gets a `t3-settle:` line, so the coordinator model settles it and the T3 sidebar stops filling up (#1565); (2) `sl fleet spawn --role researcher` and `fleet brief check --role researcher` run as `research`, and an unknown role is refused before any brief check, so the path check runs the same way on every spawn (#1574); (3) `fleet.open_pane` takes only workers with a Herdr pane as split sources, so a live T3 worker never reaches `herdr pane layout` (#1641).
**Architecture:** `fleet_t3.SETTLE_LINE` next to `STOP_LINE`; `fleet._stop_run` prints it for each T3 worker it stops, `fleet.finish_stopping` adds it after the `stopped` line of an idle thread; `opinion_cleanup._remove` adds it once a member's thread is terminal and its record closed. `fleet_roles.canon_role` maps aliases, `fleet_roles.role_error` holds the unknown-role line; fleet.py's spawn and brief check use both right after parsing. open_pane filters `src` on a truthy `pane_id`.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** docs/plans/2026-12-09-fleet-t3-settle-b509.md (this file, section Design); issues #1565, #1574, #1641.
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Max chars:** 26000

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/fleet.py, fleet_roles.py, fleet_t3.py, opinion_cleanup.py, opinion_t3.py, t3_client.py, t3_spawn.py (T5; no batch lists it), new test files under tests/scripts/, the existing T3 tests a task Owns, docs/fleet.md, docs/opinions.md, skills/using-superlite/references/t3-tools.md. Never edit skills/subagent-driven-development/fleet.md, fleet_io.py, t3_projects.py, hooks/*, agents/*, sl, run_tests.py (other batches hold some of them); calling their functions is fine.
- Every new or changed code line in skills/subagent-driven-development/scripts/*.py keeps the trailing `# O(...)` complexity comment the existing lines carry.
- The settle line text is exactly `t3-settle: call t3_thread_organize action=settle threadId=<id>`; it never contains the substring `t3-stop` (tests assert `"t3-stop" not in out` on retire paths) and never changes an exit code.
- Existing tests stay green; an existing test file changes only when the task Owns it.
- Standing note from main (sl backlog note): follow it, and copy it into every brief and task message you give a worker:
    This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit.
    This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch.
    File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b509-fleet-t3-spawn/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

**#1641 (researcher R3):** `open_pane` builds `src = [v["pane_id"] for v in live if v.get("state") != "blocked"]` (fleet.py:629). A T3 worker is stored with `pane_id: None` and `backend: t3` (t3_spawn.py:76), so `src[-1]` can be None and `hc.pane_layout(None)` raises TypeError in herdr_client._run, which the HerdrError retry does not catch. Fix: keep only truthy `pane_id`s. With none left, `not src` opens a new workspace, as for an empty fleet. Every other `pane_id` read in the scripts folder is already guarded by the backend or `.get` (R3 list).

**#1574 (researcher R2):** `--role` is plain argparse; spawn validates the role only in `fleet_roles.launch`, after `brief_problems`. `brief_problems` gets the raw string, so `researcher` misses B340's local-research exemption (`role == "research"`, fleet.py:1449, 1464) and the brief was refused for outside paths, while `research` skipped that check: the role string chose the check. Fix: `fleet_roles.canon_role` maps `researcher` to `research`, applied to `a.role` right after `parse_args` in spawn and in `brief check`; `fleet_roles.role_error` returns the unknown-role line (today's `brief check` text) or None, and spawn calls it before any brief check, so an unknown role exits 2 with that line before `brief_problems`. B340 stays: a local research worker may name existing outside paths.

**#1565 (researcher R1, owner's comment on the issue):** t3 CLI v0.1.16 has no parent option on `thread start` and no settle command; only the MCP tool `t3_thread_organize` (action `settle`) settles, so only the coordinator model can. superlite prints one line per thread it is done with, after the thread's last turn, beside the existing `t3-stop:` line protocol:
- `fleet._stop_run`: after a T3 backend stop returns `stopped` (an idle or gone thread, or a one-turn worker whose final record landed) and the record has a `thread`, it prints `SETTLE_LINE` for it. Every stop path goes through `_stop_run`: `fleet stop`, `fleet off`, a lead's inner stop of its workers, and `fleet wait` releasing a one-turn worker (`fleet_io._stop_worker` calls `fleet.stop`), so the line reaches the model on the stdout of the command it ran. The T3 stop's own stdout stays redirected.
- `fleet.finish_stopping`: a pending `t3-stop` that landed on an idle thread adds the settle line right after its `<wid> stopped (thread <id> idle)` line; a gone thread (`st is None`) gets none. Callers print each returned line (`_stop_run`, `fleet status`, `fleet wait`).
- `opinion_cleanup._remove`: once the checkout is removed and the record moved to `done`, it appends `settle_line(thread)` for the record's `thread`; the retry paths (`return False`) add none.
The coordinator acts on the line in T3 (skills/using-superlite/references/t3-tools.md gains the row). Outside T3 no T3 worker exists, so nothing prints.

Ruling: [scope] #1565's "workers nest under the calling thread" is not built: `t3 thread start` has no parent option (t3 CLI v0.1.16, owner's comment); the issue's other expected outcome, "the owner settles each thread when it consumes the result", is built as `t3-settle:` lines, as the owner's comment proposes; nesting is a follow-up for when the CLI gains a parent option (lead's ruling).
Ruling: [scope] the extra T3 project per fleet worktree stays: `t3_projects.remove_ours` already removes it at `fleet off` once only this fleet's retired workers are in it, and t3_projects.py is outside this batch's files (lead's ruling).
Ruling: council members are out of this repository (max-core's council skill runs them as `member-call` workflow steps with no sidebar row); `sl opinion` members get the settle line through `opinion_cleanup._remove` (lead's ruling).
Ruling: `_stop_run` prints the settle line itself, as it already prints `finish_stopping` lines, instead of returning thread ids: `fleet_io._stop_worker` discards `stop()`'s result and fleet_io.py is outside this batch's files (lead's ruling).
Ruling: `SETTLE_LINE` lives in fleet_t3.py next to `STOP_LINE`; opinion_cleanup gets `settle_line(thread)` next to its own `stop_line`, as today, since importing fleet_t3 would pull fleet_state, pool and t3_registry into opinion cleanup; a test pins both texts equal (lead's ruling).
Ruling: the spawn branch refuses an unknown role first, before the fleet-off BLOCKED, flag clashes and brief checks, with `brief check`'s existing line `error: unknown role X; use ...` and exit 2 (lead's ruling).
Ruling: tasks T1, T2, T3 run in sequence because all three edit fleet.py; T4 (docs) waits for T3 (lead's ruling).
Ruling: plan pass (astra, sol) round 1: real findings astra-1/sol-5 (a failed READY handshake leaves an idle thread unsettled), astra-3 (a dispatch fallback discards a settle line), astra-4/sol-6 (two cleanups both print a settle line), sol-8 (one formatter in t3_client.py) and astra-6/sol-4 (t3-tools.md is in the headless layer) become T5 and the layer line; the other eight are rejected with reasons in the opinion record (lead's ruling).
Ruling: T5 also edits t3_spawn.py, which no batch lists, for the failed-handshake settle line (lead's ruling).
LAYERS: unit, headless

## Main diagram

```mermaid
flowchart LR
  STOP["fleet stop / off / wait release"] --> SR["fleet._stop_run"]
  SR --> FT["FleetT3.stop: stopped or stopping"]
  SR -->|"stopped, thread set"| SL["print t3-settle line"]
  FS["fleet.finish_stopping"] -->|"idle thread"| SL
  OC["opinion_cleanup._remove"] -->|"record done"| SL
  SL --> M["coordinator model in T3: t3_thread_organize settle"]
  CLI["fleet spawn / brief check --role R"] --> CR["fleet_roles.canon_role"] --> RE["fleet_roles.role_error"] --> BP["brief_problems"]
  OP["fleet.open_pane"] -->|"workers with a pane_id"| HL["herdr pane layout"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet.py: open_pane filter (T1); role canon and check in spawn and brief check (T2); settle prints in `_stop_run` and `finish_stopping` (T3).
- skills/subagent-driven-development/scripts/fleet_roles.py: `ROLE_ALIASES`, `canon_role`, `role_error` (T2).
- skills/subagent-driven-development/scripts/fleet_t3.py: `SETTLE_LINE` (T3).
- skills/subagent-driven-development/scripts/opinion_cleanup.py: `settle_line`, `_remove` (T3).
- tests/scripts/test_fleet_open_pane_t3_1641.py (T1), tests/scripts/test_fleet_role_alias_1574.py (T2), tests/scripts/test_t3_settle_1565.py (T3).
- docs/fleet.md, docs/opinions.md, skills/using-superlite/references/t3-tools.md (T4).

## Task graph

```mermaid
flowchart LR
  T1[open_pane skips paneless workers]
  T2[researcher alias and role check first]
  T3[t3-settle lines]
  T4[docs for settle and alias]
  T5[settle follow-ups from the plan pass]
  %% taskgraph
  T1 --> T2
  T2 --> T3
  T3 --> T4
  T4 --> T5
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 open_pane skips paneless workers :t1, 0, 1015s
  T2 researcher alias and role check first :t2, 1015, 1071s
  T3 t3-settle lines :t3, 2085, 1084s
  T4 docs for settle and alias :t4, 3169, 1011s
```

critical path: T1 → T2 → T3 → T4 (69.7 min) · peak width 1 · predicted build 69.7 min · predicted total ≈ 100.6 min

## Fleet

### T1 open_pane skips paneless workers · Complexity 1 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_fleet_open_pane_t3_1641.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1.5 min (1 component, about 40 LOC, fast tests)
**Covers:** Design
**Consumes:** fleet.open_pane(sd, wid, cwd, env, record, machine=None) -> str (existing)
**Produces:** none (a filter inside the existing fleet.open_pane)
**Review Focus:** state: `test_t3_worker_is_no_split_source`: fleet.json workers W1 `{"state": "ready", "pane_id": "w6:p1", "role": "lead"}` and W2 `{"state": "ready", "pane_id": None, "backend": "t3", "thread": "t-1"}`, `workspace_id` "w6"; `fleet.open_pane(sd, "W3", "/p", {}, {"name": "x", "state": "starting"})` makes no `("pane_layout", None)` call and makes a `("pane_layout", "w6:p1")` call; `test_only_t3_workers_open_a_new_workspace`: only W2 live, `workspace_id` "w6": open_pane calls `create_workspace` and no `pane_layout`.
**Steps:** 1 write the two failing tests with the `FakeHerdr` double and `world` fixture pattern of tests/scripts/test_fleet.py (lines 12-70; `monkeypatch.setattr(fleet, "hc", fh)`, `fh.tab_panes = ["w6:p1"]`, skip when REAL as test_fleet.py:415 does), 2 run: FAIL (assert on `fh.calls`, since the fake accepts None), 3 in fleet.py:629 change the comprehension to `[v["pane_id"] for v in live if v.get("pane_id") and v.get("state") != "blocked"]` and its comment to `# panes still open; a T3 worker has none (#1641)`, 4 run the new file plus tests/scripts/test_fleet.py: PASS

### T2 researcher alias and role check first · Complexity 3 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet_roles.py, skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_fleet_role_alias_1574.py
**Components:** 2
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (2 components, about 90 LOC, fast tests)
**Covers:** Design
**Consumes:** fleet.brief_problems(sd, brief, role, plan, label, machine) -> list[str] (existing) · fleet_roles.ROLES (existing)
**Produces:** fleet_roles.ROLE_ALIASES: dict[str, str] · fleet_roles.canon_role(role: str) -> str · fleet_roles.role_error(role: str) -> str | None
e.g. canon_role("researcher") -> "research"; canon_role("research") -> "research"; canon_role("lead") -> "lead"
e.g. role_error("research") -> None; role_error("lead") -> None; role_error("writter") -> "error: unknown role writter; use implementer, fixer, package-reviewer, final-reviewer, research, checker, writer"
**Review Focus:** state: `test_researcher_alias_spawn_matches_research`: the same brief naming an existing outside path (a tmp_path file outside the project), spawned plain with `--role researcher` and with `--role research` (no `--machine`), gets the same `brief_problems` result (both pass B340's local research rule) and the stored worker role is `research`; `test_brief_check_researcher_alias`: `fleet.py brief check F --role researcher` prints `brief ok: F (role research)`, exit 0; `test_unknown_role_refused_before_brief_check`: `spawn --role writter --brief F` where F names an outside path exits 2 with stderr's first line `error: unknown role writter; use implementer, fixer, package-reviewer, final-reviewer, research, checker, writer` and no `brief rules (#1363)` line, before any pane or worker id; `test_role_error_matches_launch`: `role_error("x")` equals `"error: " + str(ValueError)` that `fleet_roles.launch("x", ...)` raises; `test_canon_role_values` (the e.g. lines).
**Steps:** 1 write the failing tests (model the spawn and brief check calls on tests/scripts/test_fleet_brief_check_1250.py and tests/scripts/test_fleet_spawn_research_reads_1158.py), 2 run: FAIL, 3 implement, 4 run the new file plus test_fleet_brief_check_1250.py, test_fleet_spawn_research_reads_1158.py, test_fleet_roles.py, test_fleet_roles_spawn.py, test_fleet_cli_b54.py: PASS
**Notes:** `ROLE_ALIASES = {"researcher": "research"}` (the agent type is `superlite:researcher`). In fleet.py apply `a.role = fleet_roles.canon_role(a.role)` right after `parse_args` in `_brief_check` (about line 1541) and in `main`'s spawn branch, then `role_error(a.role)` replaces `_brief_check`'s inline check (same text) and is the first check of the spawn branch (print it to stderr, return 2). `_role_arg` (fleet.py:1564, only compared with "lead") stays. `launch` keeps its own ValueError for direct callers.

### T3 t3-settle lines · Complexity 4 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/fleet_t3.py, skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/opinion_cleanup.py, tests/scripts/test_t3_settle_1565.py, tests/scripts/test_fleet_t3_cli.py, tests/scripts/test_opinion_cleanup.py, tests/scripts/test_t3_fleet_e2e.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4 min (2 components, about 140 LOC, fast tests)
**Covers:** Design
**Consumes:** FleetT3.stop(sd, wid, w) -> str (existing) · worker_backend.of_worker(w) -> str (existing) · fleet_io._stop_worker(sd, wid) (existing)
**Produces:** fleet_t3.SETTLE_LINE: str · opinion_cleanup.settle_line(thread: str) -> str
e.g. fleet_t3.SETTLE_LINE.format(thread="t-1") -> "t3-settle: call t3_thread_organize action=settle threadId=t-1"
e.g. opinion_cleanup.settle_line("t-9") -> "t3-settle: call t3_thread_organize action=settle threadId=t-9"
**Review Focus:** state: `test_stop_idle_t3_worker_prints_settle` (a T3 worker W1 with `thread` "t-1" whose thread is idle in the fake t3: `fleet stop W1` stdout holds `t3-settle: call t3_thread_organize action=settle threadId=t-1`, no `t3-stop`, exit 0); `test_stop_working_t3_worker_prints_no_settle` (thread running: `t3-stop` line, exit 3, no `t3-settle`); `test_finish_stopping_idle_adds_settle` (a `stopping` worker whose thread is now idle: `finish_stopping` returns `["W1 stopped (thread t-1 idle)", "t3-settle: call t3_thread_organize action=settle threadId=t-1"]`); `test_finish_stopping_gone_no_settle` (thread gone: only the `stopped (thread t-1 gone)` line); `test_one_turn_release_prints_settle` (a one-turn T3 worker whose final stop record landed, stopped through `fleet_io._stop_worker`: captured stdout holds the settle line); `test_herdr_stop_prints_no_settle` (a herdr worker: no `t3-settle`); `test_opinion_remove_adds_settle` (a pending record with thread "t-9", terminal thread, checkout removed: `clean_one` returns closed and its lines end with `settle_line("t-9")`); `test_opinion_retry_no_settle` (a failed removal keeps the record open: no settle line); `test_settle_texts_equal` (`fleet_t3.SETTLE_LINE.format(thread="x") == opinion_cleanup.settle_line("x")`).
**Steps:** 1 write the failing tests on the fake t3 of tests/scripts/_t3fake.py and the fixtures of tests/scripts/test_fleet_t3.py, test_fleet_t3_cli.py and test_opinion_cleanup.py, 2 run: FAIL, 3 implement, 4 run the new file plus test_fleet_t3.py, test_fleet_t3_cli.py, test_t3_spawn.py, test_t3_fleet_e2e.py, test_fleet_io_t3.py, test_opinion_cleanup.py, test_opinion_cli.py, test_opinion_t3.py: PASS; update an owned existing test only where it pins the whole stdout of a T3 stop
**Notes:** fleet.py: a `_settle_line(w)` beside `_stop_line` (fleet.py:1302); in `_stop_run`'s T3 branch, after `fs.set_state(sd, wid, "stopped")` for a non-`stopping` result, print it when `w.get("thread")`; in `finish_stopping`, after the `stopped (thread ...)` append, append it when `st is not None`. opinion_cleanup: `settle_line` next to `stop_line`; `_remove` appends it before `return True, lines` when `rec.get("thread")`. Update fleet_t3.py's docstring and `_stop_run`'s T3 comment with one clause each naming the settle line (#1565).

### T4 docs for settle and alias · Complexity 1 · Est. context 30k
**Owns:** docs/fleet.md, docs/opinions.md, skills/using-superlite/references/t3-tools.md
**Components:** 1
**LOC owned:** 12
**Tests:** fast cmd=grep -q "t3-settle" docs/fleet.md && grep -q "t3-settle" docs/opinions.md && grep -q "t3-settle" skills/using-superlite/references/t3-tools.md && grep -q "researcher" docs/fleet.md
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1.5 min (1 component, about 12 LOC, docs)
**Covers:** Design
**Consumes:** fleet_t3.SETTLE_LINE (T3)
**Produces:** none (docs)
**Review Focus:** docs: docs/fleet.md:262 Stop bullet gains one sentence: every stopped T3 worker's thread (an idle stop, a landed interrupt, a one-turn worker released by `fleet wait`) prints `t3-settle: call t3_thread_organize action=settle threadId=<id>`, and the lead calls that tool once the command has ended (#1565); docs/fleet.md's role text near line 13 gains `--role researcher is read as research (#1574)`; docs/opinions.md near line 80 gains a bullet `t3-settle: call t3_thread_organize action=settle threadId=<id>` once a member's record closes; t3-tools.md gains a table row after the `t3-stop:` row: `A t3-settle: line` | `Call t3_thread_organize with action settle and that threadId after the command ends; never message that thread again`.
**Steps:** 1 run the cmd check: FAIL, 2 edit the three files, 3 run it: PASS

### T5 settle follow-ups from the plan pass · Complexity 3 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/t3_client.py, skills/subagent-driven-development/scripts/t3_spawn.py, skills/subagent-driven-development/scripts/fleet_t3.py, skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/opinion_cleanup.py, tests/scripts/test_t3_settle_1565.py, tests/scripts/test_t3_settle_followups_1565.py, docs/fleet.md
**Components:** 2
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3.5 min (2 components, about 120 LOC, fast tests)
**Covers:** Design
**Consumes:** fleet_t3.SETTLE_LINE: str (T3) · opinion_cleanup.settle_line(thread: str) -> str (T3) · t3_spawn.spawn (existing) · opinion_cleanup._move(sd, rec, **fields) -> bool (existing)
**Produces:** t3_client.settle_line(thread: str) -> str
e.g. t3_client.settle_line("t-1") -> "t3-settle: call t3_thread_organize action=settle threadId=t-1"
**Removes:** SETTLE_LINE (T3) · settle_line (T3)
**Review Focus:** state: `test_settle_line_text` (the e.g. line); `test_failed_handshake_prints_settle` (t3_ready.wait_ready monkeypatched to return ("no_ready", "") for thread "t-1" on the first account and ("ready", "") on the retry: the spawn's stdout holds `t3_client.settle_line("t-1")` exactly once and no settle line for the replacement thread); `test_stopping_handshake_prints_no_settle` (verdict "timeout": the t3-stop line, no settle line); `test_lost_done_move_prints_no_settle` (opinion `_move` with state="done" returns False because another cleanup closed the record: `_remove` returns (True, lines) with no settle line); `test_dispatch_fallback_keeps_settle_line` (in the placed-send fallback that stops a remote worker, `fleet.stop` monkeypatched to print `t3-settle: call t3_thread_organize action=settle threadId=t-2` and `W9 stopped (thread t-2 idle)`: the spawn's stdout holds the settle line and not the stopped line).
**Steps:** 1 write the failing tests (t3_spawn on the fake t3 as tests/scripts/test_t3_spawn.py does; the fallback on the stop redirect at fleet.py about line 1936), 2 run: FAIL, 3 implement, 4 run the new file plus test_t3_settle_1565.py, test_t3_spawn.py, test_fleet_t3.py, test_fleet_t3_cli.py, test_opinion_cleanup.py, test_fleet.py: PASS
**Notes:** One formatter: add `t3_client.settle_line`; `fleet._settle_line`, `t3_spawn` and `opinion_cleanup._remove` call it; delete `fleet_t3.SETTLE_LINE` and `opinion_cleanup.settle_line` (grep shows no other caller; update test_t3_settle_1565.py's equality test to assert t3_client's text). t3_spawn.spawn: when `verdict != "ready"` and not `stopping`, print the settle line for `thread` before `_fail` (the thread is idle and never gets another message). `_remove`: append the line only when `_move(sd, rec, state="done")` returns True. fleet.py fallback: capture the redirected stdout in a buffer and print each line that starts with `t3-settle:`. docs/fleet.md's Stop bullet gains one clause: a settle call for a thread T3 no longer has needs no retry, and a failed spawn handshake prints the line for its idle thread.
