# B456: a lead's progress line counts held tasks per reason (#1453)

**Goal:** `sl fleet status` and the lead lines after a `fleet wait` TIMEOUT print a lead's held tasks as a count per reason with at most three ids, and the checkpointed and open groups with at most five ids; `--task-ids` on both commands prints every id as before. docs/tools.md also gains the `backlog_ship` row for #1452 (owner comment on #1453).
**Architecture:** status.py gains `compact_ids` and `held_summary` and a `full` switch on `tasks_line` and `lead_progress`; fleet.py's `status` and fleet_io.py's `wait` gain `--task-ids`, which passes `full=True` through; `sl status` (status.py main) keeps every id. Docs: docs/fleet.md, docs/tools.md.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-03-lead-progress-held-count-b456.md (this file, section Design; issue #1453 and its owner comment).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: docs/fleet.md, docs/tools.md, skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/fleet_io.py, skills/subagent-driven-development/scripts/status.py, tests/scripts/test_docs_b273_fleet.py, tests/scripts/test_status_held_count_1453.py. Never edit pyproject.toml (B416 holds it) or skills/subagent-driven-development/fleet.md. A pinned test elsewhere that a text change breaks may be updated (name it in your report).
- `sl status` output (status.py `main`, `tasks_line` with its default `full=True`) keeps its exact text; tests/scripts/test_sl_status_386.py stays green unchanged.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b456-lead-progress-held-count/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Issue #1453: `status.lead_progress` builds its `tasks:` part with `tasks_line`, which joins every id of every group; a lead holding 151 tasks puts about 2 KB into main's context per `fleet status` or TIMEOUT. Expected: held tasks as a count per reason, at most the first few ids, the full list only with a flag.
Compact form (lead progress line only): `tasks: checkpointed 150: T1, T2, T3, T4, T5, +145 more; running 2: T151 (W1), T152 (W2); held 100: waiting on T1 commit 60, coordinator rebases first 40 (T3, T4, T7, +97 more); open 4: T160, T161, T162, T163`.
- checkpointed and open: `compact_ids(ids, 5)`. running: unchanged (bounded by the worker count).
- held: reasons grouped, ordered by count (high first), ties by the plan order of their first task; at most 3 reasons shown, then `, +1 more reason` or `, +k more reasons`; a reason longer than 40 characters keeps its longest prefix of whole words that fits in 40 (a word ending at character 40 counts) plus `...`, and a first word over 40 keeps its first 40 characters plus `...`; an empty reason reads `no reason`; then ` (` + `compact_ids(held ids in plan order, 3)` + `)`.
- `--task-ids` (fleet status, fleet wait) prints the old full form, every id with its reason.
- `sl status` keeps the full form: it is the full run state (B273 ruling).
Docs: docs/fleet.md gets one bullet after the "Progress without stopping the lead" bullet; docs/tools.md's `fleet` row names `status --task-ids`, the `fleet_io` row names `wait --task-ids`; a new `backlog_ship` lead run archive row (#1452) says: merge ends the lead's run with `orchestrator end` after the cost snapshot and right before `maxapp ship`, `_shipped` and `drop_worktree` do the same before their cleanup, and a RED merge after the archive says to reopen the run with `sl orchestrator set ai --plan .superlite`.

Ruling: [scope] the checkpointed and open groups of the lead progress line also show at most 5 ids then `+N more` (because a finished 169-task plan puts the same 2 KB into main's context through the checkpointed group; the flag still prints every id) (lead's ruling).
Ruling: the flag is `--task-ids` on `fleet status` and `fleet wait` (because `--all` on fleet status already means stopped workers, and `--ids` reads as worker ids next to wait's WID arguments) (lead's ruling).
Ruling: `sl status` keeps every id (because the B273 ruling keeps the full run state there and the issue names only fleet wait and fleet status) (lead's ruling).
Ruling: skills/subagent-driven-development/fleet.md stays unchanged (because its lead-line text names no group format, and a skills/ edit would add the headless layer) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  FS["sl fleet status [--task-ids]"] --> LP["status.lead_progress(wid, w, full)"]
  FW["sl fleet wait TIMEOUT [--task-ids]"] --> LL["fleet_io._lead_lines(sd, pending, full)"]
  LL --> LP
  LP --> TL["status.tasks_line(sd, ids, pool, fleet, full)"]
  ST["sl status"] --> TL
  TL --> CI["status.compact_ids"]
  TL --> HS["status.held_summary"]
```

## File structure

- skills/subagent-driven-development/scripts/status.py: `compact_ids`, `held_summary`, `full` on `tasks_line` and `lead_progress`, docstring (T1).
- skills/subagent-driven-development/scripts/fleet.py: `status --task-ids`, usage line (T1).
- skills/subagent-driven-development/scripts/fleet_io.py: `wait --task-ids` through `wait_runs`, `wait` and `_lead_lines`, docstring (T1).
- tests/scripts/test_status_held_count_1453.py: T1's tests.
- docs/fleet.md, docs/tools.md, tests/scripts/test_docs_b273_fleet.py: T2.

## Task graph

```mermaid
flowchart LR
  T1[compact lead progress line]
  T2[docs for task ids and lead archive]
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
  T1 compact lead progress line :t1, 0, 297s
  T2 docs for task ids and lead archive :t2, 297, 227s
```

critical path: T1 → T2 (8.7 min) · peak width 1 · predicted build 8.7 min · predicted total ≈ 18.2 min

## Progress line

### T1 compact lead progress line · Complexity 3 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/status.py, skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_status_held_count_1453.py
**Components:** 3
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 5 min (3 components, about 140 LOC, fast tests)
**Covers:** Design
**Consumes:** next_tasks.held_tasks(ledger) -> dict (existing) · status.task_states(sd: Path, ids: list, pool_data: dict, fleet: dict) -> dict (existing)
**Produces:** status.compact_ids(ids: list, keep: int) -> str · status.held_summary(held: dict, keep: int = 3) -> str · status.tasks_line(sd: Path, ids: list, pool_data: dict, fleet: dict, full: bool = True) -> str · status.lead_progress(wid: str, w: dict, full: bool = False) -> str | None · fleet_io.wait_runs(..., task_ids: bool = False)
  e.g. `compact_ids(["T1","T2","T3","T4","T5","T6","T7"], 5)` -> `"T1, T2, T3, T4, T5, +2 more"`; `compact_ids(["T1","T2"], 5)` -> `"T1, T2"`
  e.g. `held_summary({"T3": "waiting on T1", "T4": "rebase first", "T5": "waiting on T1"})` -> `"waiting on T1 2, rebase first 1 (T3, T4, T5)"`
  e.g. five reasons with counts 4,3,2,1,1 -> the first three reasons, then `, +2 more reasons (...)`; a reason `""` -> `no reason`
**Review Focus:** numeric and text limits: `test_held_counts_per_reason_under_300`, `test_task_ids_flag_prints_every_held_id`, `test_reason_cut_at_40`, `test_more_reasons_tail`, `test_checkpointed_and_open_capped_at_5`, `test_sl_status_keeps_every_id`, `test_fleet_status_task_ids_flag`, `test_fleet_wait_timeout_task_ids_flag`
**Test code (contracts):** tests/scripts/test_status_held_count_1453.py; a lead fixture as tests/scripts/test_status_lead_progress_906.py builds it (plan file in the lead's `.superlite`, `progress.md` ledger with `- Hold Tn: reason` lines), fleet status and wait driven as tests/scripts/test_fleet_status_titles_1384.py and tests/scripts/test_fleet_wait_brief_paths_1220.py do:
- `test_held_counts_per_reason_under_300`: plan of 100 tasks T1..T100, ledger holds T1..T60 for "waiting on T0 commit" and T61..T100 for "coordinator rebases onto main first" -> `lead_progress` line contains `held 100: waiting on T0 commit 60, coordinator rebases onto main first 40 (T1, T2, T3, +97 more)`; the line with the worktree path and the plan path removed (`line.replace(str(b), "").replace(str(plan), "")`) is under 300 characters. This is the issue's case.
- `test_task_ids_flag_prints_every_held_id`: same fixture, `lead_progress(wid, w, full=True)` contains `T1 (waiting on T0 commit)` and `T100 (coordinator rebases onto main first)` and every `T<n> (` for n in 1..100.
- `test_reason_cut_at_40`: `held_summary({"T1": "the coordinator rebases this branch onto origin/main before it goes on"})` -> `"the coordinator rebases this branch onto... 1 (T1)"`; a 50-character reason without spaces is cut to its first 40 characters plus `...`.
- `test_more_reasons_tail`: five reasons with counts 4, 3, 2, 1, 1 -> three reasons then `, +2 more reasons (`; four reasons with counts 2, 1, 1, 1 -> `, +1 more reason (`; equal counts keep the plan order of each reason's first task; `{"T1": ""}` -> `"no reason 1 (T1)"`.
- `test_checkpointed_and_open_capped_at_5`: 12 tasks, T1..T7 checkpointed (`- T1 checkpointed ...` lines as commit_task.committed_tasks reads them; reuse the 906 test's way), T8..T12 open -> `checkpointed 7: T1, T2, T3, T4, T5, +2 more` and `open 5: T8, T9, T10, T11, T12`.
- `test_sl_status_keeps_every_id`: `tasks_line(sd, ids, pool, fleet)` (default full) of the 100-held fixture names every held id with its reason.
- `test_fleet_status_task_ids_flag`: `fleet.main(["status"])` prints the compact held part; `fleet.main(["status", "--task-ids"])` prints `T100 (coordinator rebases onto main first)`.
- `test_fleet_wait_timeout_task_ids_flag`: a TIMEOUT wait on a busy lead prints the compact lead line; with `task_ids=True` (and `--task-ids` through `fleet_io.main`) the full one.
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement, 4 run the test file plus tests/scripts/test_status_lead_progress_906.py, test_sl_status_386.py, test_fleet_status_titles_1384.py, test_fleet_wait_brief_paths_1220.py, test_status_final_review_round_1383.py, test_fleet_wait_runs_1251.py: PASS
**Notes:** `tasks_line` keeps its body for `full=True`; for `full=False` it formats checkpointed and open with `compact_ids(v, 5)` and held with `held_summary` over `{t: reason}` read from the states (`held (reason)`: strip the `held (` prefix and the last `)`), in plan order. `lead_progress` passes its `full` to `tasks_line(..., full=full)`. fleet.py: `s.add_argument("--task-ids", action="store_true")` on the status parser, `_status.lead_progress(wid, w, a.task_ids)`, usage line 4 `status [--all] [--titles] [--task-ids]`. fleet_io.py: `wp.add_argument("--task-ids", action="store_true")`, `wait_runs(..., task_ids=False)` and `wait(..., task_ids=False)` pass it to `_lead_lines(run.sd, run.pending, task_ids)`, which calls `status.lead_progress(wid, w, task_ids)`; docstring line 8 gains `[--task-ids]` and line 19 says the lead line is compact and `--task-ids` prints every id (#1453). status.py module docstring: one clause that `lead_progress` is compact and `full=True` prints every id.

## Docs

### T2 docs for task ids and lead archive · Complexity 1 (O-1) · Est. context 35k
**Owns:** docs/fleet.md, docs/tools.md, tests/scripts/test_docs_b273_fleet.py
**Components:** 2
**LOC owned:** 30
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (2 components, about 30 LOC, fast tests)
**Covers:** Design
**Consumes:** none (it documents T1's committed code and B455's shipped ship path; edge T1 --> T2)
**Produces:** none (docs and their pinned tests)
**Review Focus:** text against code: the flag name and the compact format match T1's code; the #1452 row matches backlog_ship._merge, backlog_run._shipped and drop_worktree and the RED clause `(reopen the run first: sl orchestrator set ai --plan .superlite)`
**Test code (contracts):** in tests/scripts/test_docs_b273_fleet.py:
- `test_docs_1453_task_ids`: docs/fleet.md contains a bullet holding `#1453`, `--task-ids` and `+N more`; docs/tools.md's `| \`fleet\` |` row contains `status --task-ids` and its `| \`fleet_io\` |` row contains `--task-ids`; fleet.py and fleet_io.py contain `"--task-ids"`.
- `test_docs_1452_lead_archive_row`: docs/tools.md has a row starting `| \`backlog_ship\` lead run archive (#1452) |` that contains `orchestrator end`, `maxapp ship`, `_shipped`, `drop_worktree` and `sl orchestrator set ai --plan .superlite`; backlog_ship.py contains `reopen the run first: sl orchestrator set ai --plan .superlite`.
**Steps:** 1 write the tests, 2 run: FAIL, 3 edit, 4 run tests/scripts/test_docs_b273_fleet.py plus tests/scripts -k "docs": PASS
**Notes:** docs/fleet.md: a new bullet right after "- Progress without stopping the lead: ..." (keep that bullet byte-identical, the B273 test pins it): "- Held tasks (#1453): that line counts held tasks per reason (`held 100: <reason> 60, <reason> 40 (T1, T2, T3, +97 more)`: at most 3 reasons, each cut to 40 characters, and 3 ids) and lists at most 5 checkpointed and 5 open ids, then `+N more`; `sl fleet status --task-ids` and `sl fleet wait --task-ids` print every id with its reason; `sl status --plan <lead run>` always does." docs/tools.md `fleet` row: after the `status --titles` parenthesis add `, \`status --task-ids\` (every task id of a lead's progress line, which otherwise counts held tasks per reason and caps each group's ids, #1453)`; `fleet_io` row: name `--task-ids` in its `wait [...]` usage and one clause that the TIMEOUT lead line takes it. New row right after the `backlog_ship` notes --add (#1282) row: `| \`backlog_ship\` lead run archive (#1452) | \`merge\` ends the batch lead's run with \`orchestrator end\` after the cost snapshot and right before \`maxapp ship\`, so its records reach the main checkout's \`.superlite/runs/\` before the worktree goes; \`_shipped\` (\`ship B done\`, main's merge) and \`drop_worktree\` do the same before their cleanup; a RED merge after the archive says \`lock held: fix with fixers (reopen the run first: sl orchestrator set ai --plan .superlite), commit, run merge again\`. |`

## Review Focus

- lead progress line (numeric, text limits): the 300-character case, the cut and tail rules, the plan order of ids and ties, `sl status` unchanged.
- flags (protocol): `--task-ids` reaches `lead_progress` from both fleet status and the wait TIMEOUT path, through several `--plan` runs too.
**Probe entry:** none (CLI library code; the cases are the named tests above)

## Self-review

Every Design item maps to T1 (code) or T2 (docs); no placeholders; Produces of T1 are what T2 documents; T1 and T2 share no file.
