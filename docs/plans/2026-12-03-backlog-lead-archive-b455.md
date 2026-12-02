# B455: backlog leads' runs reach the main checkout before their worktree goes (#1452)

**Goal:** a backlog batch lead's run records (progress, incidents, metrics, briefs, test summaries, the plan and its build report) reach the main checkout's `.superlite/runs/` before `maxapp ship`, `ship B done` or a batch drop removes the lead's worktree; the lead brief and the docs say so.
**Architecture:** fleet_lead.py gains `archive_batch_lead_run(wt, bid, root)`, a guarded `orchestrator.end` on `<wt>/.superlite`; backlog_ship._merge calls it after the cost snapshot and right before `maxapp ship -C <wt>`; backlog_run._shipped and drop_worktree call it after stopping the lead and before their cleanup; backlog_brief's CI_RULE, the SDD backlog.md merge step and docs/fleet.md name it.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-03-backlog-lead-archive-b455.md (this file, section Design; issue #1452).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: docs/fleet.md, skills/subagent-driven-development/scripts/backlog_brief.py, skills/subagent-driven-development/scripts/fleet_lead.py, tests/scripts/test_backlog_lead_archive_1452.py, plus (no started batch holds them) skills/subagent-driven-development/scripts/backlog_ship.py, skills/subagent-driven-development/scripts/backlog_run.py and skills/subagent-driven-development/backlog.md. A pinned test elsewhere that a text change breaks may be updated (name it in your report). Never edit pyproject.toml (B416 holds it), docs/tools.md, fleet.py, feedback.py or tests/scripts/test_feedback_root_session_1430.py (B450 holds them).
- Every existing output line of `merge`, `_shipped` and `drop_worktree` keeps its text; new lines are added, and the lead's RED line only gains a clause.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b455-archive-backlog-lead-runs/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Issue #1452: no backlog code calls `orchestrator end` for a batch lead and the backlog lead brief never asks for it, so the lead's run records go with the worktree at ship cleanup; B441's stop archive covers only plan leads. `orchestrator.end` already handles a batch lead run: it labels the archive with the batch id and defers run_end telemetry under the batch key until the batch finishes (#933, `telemetry.defer_run_end` / `finish_deferred` work in either order).
Where the worktree goes: `sl backlog ship B merge` runs `maxapp ship -C <wt>`, which merges and removes the worktree in one step (backlog_ship._merge); `ship B done` and main's merge go through backlog_run._shipped (stop the lead, project cleanup, then `maxapp ship -C` or `remove_worktree`); `backlog plan --reset`-style drops go through backlog_run.drop_worktree (stop the lead, project cleanup, `remove_worktree`).
Helper: `fleet_lead.archive_batch_lead_run(wt, bid, root=None)`: None when `<wt>/.superlite` is no folder, when `wt` resolves to `root` (the main checkout's run is never ended here), or when `orchestrator.lead_batch(<wt>/.superlite) != bid`. Else `orchestrator.end(<wt>/.superlite)`: a `nothing to end` line gives None, any other line `<bid> lead run archived: <line>`. An exception gives `<bid> lead run not archived: <error>` (never raises).
merge: in `_merge`, after `batch_cost.save_snapshot` (it reads the lead's metrics from the worktree, B170) and before the first `_run(cmd, wt)`, call the helper; a returned line goes into `ctx["pre"]`. When this call archived the run (line contains ` lead run archived: `) and maxapp ship did not ship, the lead's RED line gains a clause: `RED: <tail>; lock held: fix with fixers (reopen the run first: sl orchestrator set ai --plan .superlite), commit, run merge again`. A RERUN (exit 4) or a rerun of merge archives only what the run wrote since (end's own logic; usually nothing to end).
_shipped / drop_worktree: right after their `_stop(...)` of the lead and before project cleanup or worktree removal, when the worktree folder exists, call the helper and append a returned line to their output list. After a merge that already archived, the helper finds nothing to end and prints nothing.
Brief and docs: CI_RULE gains one sentence: `merge` ends this run (`{sl} orchestrator end`) right before `maxapp ship`, so its records reach the main checkout's .superlite/runs/ before the worktree goes; run no `orchestrator end` yourself; after a merge that did not ship, reopen the run with `{sl} orchestrator set ai --plan .superlite` before you dispatch fixers. The SDD backlog.md merge step and docs/fleet.md (next to the #1418 plan-lead line) say the same in one clause each.

Ruling: the archive is code in the ship path, not a brief step (because `maxapp ship` removes the worktree in the same call that merges, so a lead could end its run only before merge and would have to remember it; the code runs on every path that removes a batch worktree: merge, `ship B done`, main's merge and a drop) (lead's ruling).
Ruling: merge ends the run before `maxapp ship`, not after (because the worktree is gone once maxapp ship returns green); a merge that does not ship tells the lead to reopen the run with `orchestrator set ai` before its fix round, as B441's fix round does for plan leads (lead's ruling).
Ruling: `fleet stop` and fleet.py stay unchanged (because the worktree, not the stop, is what loses the records, and fleet.py is held by B450) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  MERGE["sl backlog ship B merge (_merge)"] --> SNAP["batch_cost.save_snapshot"]
  SNAP --> AB["fleet_lead.archive_batch_lead_run(wt, bid, root)"]
  AB --> END["orchestrator.end(wt/.superlite)"]
  END --> RUNS["main checkout .superlite/runs/TIME-B/"]
  AB --> SHIP["maxapp ship -C wt (merges, removes wt)"]
  DONE["_shipped (ship B done, main's merge)"] --> AB
  DROP["drop_worktree"] --> AB
```

## File structure

- skills/subagent-driven-development/scripts/fleet_lead.py: `archive_batch_lead_run` (T1).
- skills/subagent-driven-development/scripts/backlog_ship.py: the call in `_merge` and the RED clause (T1).
- skills/subagent-driven-development/scripts/backlog_run.py: the calls in `_shipped` and `drop_worktree` (T1).
- tests/scripts/test_backlog_lead_archive_1452.py: T1's and T2's tests.
- skills/subagent-driven-development/scripts/backlog_brief.py, skills/subagent-driven-development/backlog.md, docs/fleet.md: the texts (T2).

## Task graph

```mermaid
flowchart LR
  T1[archive batch lead run at ship]
  T2[brief text and docs]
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
  T1 archive batch lead run at ship :t1, 0, 393s
  T2 brief text and docs :t2, 393, 316s
```

critical path: T1 → T2 (11.8 min) · peak width 1 · predicted build 11.8 min · predicted total ≈ 25.2 min

## Ship path

### T1 archive batch lead run at ship · Complexity 3 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/fleet_lead.py, skills/subagent-driven-development/scripts/backlog_ship.py, skills/subagent-driven-development/scripts/backlog_run.py, tests/scripts/test_backlog_lead_archive_1452.py
**Components:** 3
**LOC owned:** 160
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 5 min (3 components, about 160 LOC, fast tests)
**Covers:** Design
**Consumes:** orchestrator.end(sd: Path, plan: str | None = None, outcome: str | None = None) -> str (existing) · orchestrator.lead_batch(sd: Path) -> str | None (existing)
**Produces:** fleet_lead.archive_batch_lead_run(wt, bid: str, root=None) -> str | None
  e.g. lead run of B9 with records -> `"B9 lead run archived: orchestrator: run ended; 3 files moved to /main/.superlite/runs/20261203-101500-B9; run /wt/.superlite (branch b)"`
  e.g. briefs/lead.md names B8, or wt is the main checkout, or only briefs/lead.md is left -> `None`
  e.g. orchestrator.end raises OSError("boom") -> `"B9 lead run not archived: boom"`
**Review Focus:** state and file moves, protocol order: `test_archive_moves_batch_lead_records_to_main_runs`, `test_archive_skips_another_batch`, `test_archive_skips_main_checkout`, `test_archive_nothing_to_end_is_none`, `test_archive_error_is_a_line`, `test_merge_archives_before_maxapp_ship`, `test_merge_red_after_archive_says_reopen`, `test_shipped_done_archives_before_cleanup`, `test_drop_worktree_archives_before_removal`
**Test code (contracts):** tests/scripts/test_backlog_lead_archive_1452.py; a main git repo with a linked worktree whose `.superlite/` holds briefs/lead.md (`# Lead brief: B9 (topic)`), orchestrator.json (time now), stable.json, progress.md and metrics.jsonl; telemetry isolated as tests/scripts/test_plan_lead_stop_archive_1418.py does; merge driven as tests/scripts/test_backlog_ship.py does (its `sh` fixture and fake `_run`), `_shipped`/`drop_worktree` as tests/scripts/test_backlog_ship_done.py and test_backlog_cleanup_589.py do:
- `test_archive_moves_batch_lead_records_to_main_runs`: helper returns a line starting `B9 lead run archived: orchestrator: run ended;`; the main checkout's `.superlite/runs/` holds one folder whose run.json `batch` is "B9"; the worktree's `.superlite/` has no progress.md, stable.json or metrics.jsonl; briefs/lead.md is still there. This is the issue's case.
- `test_archive_skips_another_batch`: lead.md names B8, helper called with "B9" -> None, progress.md still in the worktree.
- `test_archive_skips_main_checkout`: wt == root (same run files in the main checkout's `.superlite/`) -> None, nothing moved.
- `test_archive_nothing_to_end_is_none`: only briefs/lead.md -> None, no runs/ folder.
- `test_archive_error_is_a_line`: monkeypatch `orchestrator.end` to raise OSError("boom") -> `"B9 lead run not archived: boom"`.
- `test_merge_archives_before_maxapp_ship`: the fake `_run` records, when called with a `maxapp ship` argv, whether `<wt>/.superlite/progress.md` exists; it answers rc 0 with `merged #12` -> recorded False; merge's output holds `B9 lead run archived: `; the runs/ folder exists in the main checkout.
- `test_merge_red_after_archive_says_reopen`: maxapp ship answers rc 3 -> exit 6, the output line holds `lock held: fix with fixers (reopen the run first: sl orchestrator set ai --plan .superlite), commit, run merge again`; with a lead run of another batch (nothing archived) the RED line is the old text unchanged.
- `test_shipped_done_archives_before_cleanup`: `_shipped(..., push=False)` with `remove_worktree` monkeypatched to record whether progress.md still exists -> the runs/ folder exists and the record says the files were already gone; the output holds `B9 lead run archived: `.
- `test_drop_worktree_archives_before_removal`: same check for `drop_worktree(root, b)`.
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement, 4 run the test file plus tests/scripts/test_backlog_ship*.py, test_backlog_cleanup_*.py and test_plan_lead_stop_archive_1418.py: PASS
**Notes:** Helper in fleet_lead.py next to `archive_lead_run`, lazy `import orchestrator`; compare `Path(wt).resolve()` with `Path(root).resolve()` when root is given; wrap everything in `try/except Exception as e` and return `f"{bid} lead run not archived: {e}"`. In `_merge` keep `archived = line is not None and " lead run archived: " in line` for the RED clause; only the lead's RED line (`if rc == 3:` after the main branch) changes. In `_shipped` call it after `_stop(sd, b["lead"])` (or where `_stop` would be when there is no lead) and only when `wt` is not None and `Path(wt).is_dir()`; in `drop_worktree` after its `_stop` and before `project_cleanup`. Update the `archive_lead_run` comment `a batch lead's run is the backlog's to end (#933)` to name the ship path (#1452).

## Texts

### T2 brief text and docs · Complexity 1 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/backlog_brief.py, skills/subagent-driven-development/backlog.md, docs/fleet.md, tests/scripts/test_backlog_lead_archive_1452.py
**Components:** 2
**LOC owned:** 25
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (2 components, about 25 LOC, fast tests)
**Covers:** Design
**Consumes:** none (it documents T1's committed code; edge T1 --> T2)
**Produces:** backlog_brief.CI_RULE: str (existing, one sentence added)
  e.g. `CI_RULE.format(sl="/x/sl", bid="B9")` contains "`merge` ends this run (`/x/sl orchestrator end`) right before `maxapp ship`" and "`/x/sl orchestrator set ai --plan .superlite`"
**Review Focus:** text against T1's code: the order (cost snapshot, archive, maxapp ship), the reopen clause, no existing sentence lost (`test_backlog_rules_split_684.py`)
**Test code (contracts):** in tests/scripts/test_backlog_lead_archive_1452.py:
- `test_ci_rule_names_merge_archive`: the CI_RULE line of a generated lead brief (build it as the existing brief tests do, e.g. tests/scripts/test_lead_brief_texts_1245_1246.py) contains "`/x/sl orchestrator end`) right before `maxapp ship`", ".superlite/runs/", "run no `orchestrator end` yourself" and "`/x/sl orchestrator set ai --plan .superlite` before you dispatch fixers".
- `test_backlog_md_and_fleet_doc_name_merge_archive`: skills/subagent-driven-development/backlog.md's merge step and docs/fleet.md each contain "#1452" and "orchestrator end".
**Steps:** 1 write the tests, 2 run: FAIL, 3 edit, 4 run the test file plus tests/scripts -k "brief or docs or backlog_md or rules": PASS
**Notes:** Runs after T1's commit (it adds tests to T1's test file). CI_RULE sentence after its first sentence: "`merge` ends this run (`{sl} orchestrator end`) right before `maxapp ship`, so its records reach the main checkout's .superlite/runs/ before the worktree goes (#1452); run no `orchestrator end` yourself; after a merge that did not ship, reopen the run with `{sl} orchestrator set ai --plan .superlite` before you dispatch fixers." SDD backlog.md, ship step 3 (`merge [--title T] ...`): one clause after "run `maxapp ship`": "after the cost snapshot it ends the lead's run (`orchestrator end`) so its records reach the main checkout's `.superlite/runs/` before the worktree goes; `_shipped` and a drop do the same (#1452)", keeping every existing sentence. docs/fleet.md, after the #1418 plan-lead line (~156): one bullet for batch leads: merge archives the run right before maxapp ship, `ship B done` and a drop before their cleanup; the RED reopen clause (#1452).

## Review Focus

- merge (protocol): the archive runs after the cost snapshot and before maxapp ship; a merge that does not ship tells the lead how to reopen; main's merge and `done` never end the main checkout's own run.
- cleanup paths (file state): `_shipped` and `drop_worktree` archive before any removal; a second call after merge prints nothing.
**Probe entry:** none (CLI library code; the cases are the named tests above)
