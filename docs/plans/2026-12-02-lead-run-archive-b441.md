# B441: plan leads archive their run; orchestrator end moves older files aside (#1418)

**Goal:** a plan lead's run records reach the main checkout's `.superlite/runs/` before its worktree can go (brief step, plus `fleet stop` archives a finished run left open); `sl orchestrator end` moves files older than the run's start into a `leftovers/` folder instead of counting them as the run's; docs name the #1415, #1444 and #1383/#1386 changes the owner asked for in #1418's comments.
**Architecture:** orchestrator.py gains `run_start(sd)` and the leftovers split inside `end()`, and `lead_batch` stops reading a plan lead's heading as a batch; fleet_lead.py gains `archive_lead_run(w)` and the brief step; fleet.stop calls `archive_lead_run` for a plan lead after its agent exits; docs/fleet.md, docs/tools.md (append-only) and the SDD fleet.md name it all.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-02-lead-run-archive-b441.md (this file, section Design; issue #1418 and its three owner comments).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: docs/fleet.md, docs/tools.md, skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/fleet_lead.py, skills/subagent-driven-development/scripts/orchestrator.py, tests/scripts/test_lead_run_archive_1418.py, plus skills/subagent-driven-development/fleet.md and the new tests/scripts/test_plan_lead_stop_archive_1418.py (no started batch holds either). A pinned test elsewhere that a text change breaks may be updated (name it in your report). Never edit pyproject.toml (batch B416 holds it).
- docs/tools.md is append-only: add lines (new sub-rows right after their anchor row, `| \`tool\` topic (#N) | ... |`, B326's pattern); never reorder, rewrite or delete an existing line.
- Every `orchestrator.end` output line keeps its current prefix and parts; new parts are appended before `{tail}{more}`.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b441-lead-run-archive/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Issue part 1: a lead started with `fleet spawn --role lead --plan` runs `sl finish` and reports DONE without `sl orchestrator end`; when the worktree goes, no `.superlite/runs/<id>/` exists in the main checkout. Expected: the run is archived before the worktree can go; the plan lead brief states the step. Main's ruling: brief step plus archive at stop.
Issue part 2: `sl orchestrator end` moves every RUN_FILES entry, brief and `test-summary-*` file, weeks-old leftovers too, into the new run's archive. Expected: only files written since the run started count as this run's. Main's ruling: move aside under their own label.
Owner comments (docs, same batch): (a) #1415: the IDLE-BG bullets in the SDD fleet.md and docs/fleet.md say that a bg stop at least 5 min old with a complete report, on a pane not working, shows as reported in `fleet status`, `fleet report` prints it, and `backlog status` names that lead as stopped. (b) #1444: docs/fleet.md and the SDD fleet.md name the ` (<why>)` part after ` (screen)`, its four reasons and the `screen_why` json key `fleet wait` writes. (c) #1383/#1386: docs/tools.md and docs/fleet.md name predict's plan-level final_review part (totals.extra_min, totals.parts, cost_usd.final_review) and per-model cost_calibration with cost.rework; plan_tools' final_review_min in total_min; report's coverage, partial forecast and biggest cost miss; fleet status' `final review round n`.

Run start: `orchestrator.run_start(sd)` = orchestrator.json `time` (local ISO seconds, written by every `orchestrator set`, the first step of every run), else the UTC stamp that opens stable.json's `run_id` (`%Y%m%dT%H%M%SZ-...`), else None (no split: today's behaviour).
Leftovers: in `end()`, each candidate (present RUN_FILES entries except orchestrator.json, each `test-summary-*`/`test-summary.latest` file, each non-kept `briefs/<entry>`) whose `lstat().st_mtime` is below `start - 2` moves to `<dest>/leftovers/<name>` (a brief to `<dest>/leftovers/briefs/<entry>`) before `_run_end_fields` reads the run, so its numbers leave them out. run.json gains `started` (ISO local seconds, or null) and `leftovers` (sorted moved names, `briefs/<entry>` for briefs; [] when none). The end line gains `; N older files moved to <dest>/leftovers (written before the run started <ISO>)` when N > 0. A run with only leftovers still archives (orchestrator.json is never a leftover).
Plan lead archive: `fleet_lead.archive_lead_run(w)` for a lead record with `plan` and an existing `lead_sd`: finished = the plan's stored build report (`report.stored_paths(plan)[0]`) is a file with mtime at or after `run_start(lead_sd) - 2` (any mtime when run_start is None). Finished: `orchestrator.end(lead_sd, plan)`; its nothing-to-end line gives None, else `lead run archived: <end line>`. Not finished but orchestrator.json or stable.json still in lead_sd: `lead run <lead_sd> kept open: no build report of this run yet; sl orchestrator end --plan <lead_sd> archives it`. Otherwise None. fleet.stop calls it for such a record after the lead's agent exits and its state is `stopped`, and prints `<wid> <line>` on stderr; an exception never fails the stop.
Brief step: plan_brief's End line asks for `{sl} orchestrator end --plan .superlite` as the last command before Status: DONE (after finish and the run its `stamp:` line names), says what it archives and that `sl fleet stop` archives a finished run left open; a fix round main sends after DONE reopens the run first with `{sl} orchestrator set ai --plan .superlite` and ends it the same way.

Ruling: run start is the latest `orchestrator set` (orchestrator.json `time`), not a new `started` field (because the issue's case is an old run never ended, whose orchestrator.json a new `set` overwrites; a second `set` mid-run only moves earlier files into leftovers/, still archived) (lead's ruling).
Ruling: leftovers go into a `leftovers/` folder inside the run's archive folder, not a sibling archive folder (because run_archive.runs, run_dirs, prune, report --list, telemetry_export and golden_seal all read top-level run folders and files; a sibling would count as a run in each, a subfolder in none) (lead's ruling).
Ruling: the split is per file by mtime; an append-only log written in this run counts whole (because its lines carry their own timestamps and the issue's test idea is per file) (lead's ruling).
Ruling: `fleet stop` archives only a finished plan lead run (build report since the run's start) (because a lead stopped mid-run for a restart must keep its run for `sl resume`); an open run gets one stderr line naming the end command (lead's ruling).
Ruling: backlog leads (records without `plan`) are left unchanged (because #1418 is about plan leads; their runs are not archived either: a follow-up) (lead's ruling).
Ruling: adjacent fix: `lead_batch` returns None for a `# Lead brief: plan <path>` heading (because a plan lead's run was labelled `plan`, counted as backlog mode and its run_end deferred under a key nothing flushes) (lead's ruling).
LAYERS: unit, headless

## Main diagram

```mermaid
flowchart LR
  STOP["sl fleet stop Wn"] --> AR["fleet_lead.archive_lead_run(w)"]
  AR --> RS["orchestrator.run_start(lead_sd)"]
  AR --> BR["report.stored_paths(plan)"]
  AR --> END["orchestrator.end(lead_sd, plan)"]
  END --> LO["leftovers/ (mtime before run_start)"]
  END --> ARCH["main checkout .superlite/runs/TIME-LABEL/"]
  BRIEF["plan_brief End line"] --> LEAD["lead runs sl orchestrator end"]
  LEAD --> END
```

## File structure

- skills/subagent-driven-development/scripts/orchestrator.py: `run_start`, `LEFTOVERS`, the leftovers split and run.json keys in `end`, `lead_batch` fix (T1).
- tests/scripts/test_lead_run_archive_1418.py: T1's tests.
- skills/subagent-driven-development/scripts/fleet_lead.py: `archive_lead_run`, plan_brief End step (T2).
- skills/subagent-driven-development/scripts/fleet.py: the call in `stop` (T2).
- tests/scripts/test_plan_lead_stop_archive_1418.py: T2's tests.
- docs/fleet.md, docs/tools.md, skills/subagent-driven-development/fleet.md: owner comments (a)-(c) (T3), then #1418's archive and leftovers (T4).

## Task graph

```mermaid
flowchart LR
  T1[run start and leftovers]
  T2[plan lead archive at stop]
  T3[docs for owner comments]
  T4[docs for lead run archive]
  %% taskgraph
  T1 --> T2
  T2 --> T4
  T3 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T3 docs for owner comments :t3, 0, 378s
  T4 docs for lead run archive :t4, 710, 368s
  section lane 2
  T1 run start and leftovers :t1, 0, 358s
  T2 plan lead archive at stop :t2, 358, 352s
```

critical path: T1 → T2 → T4 (18.0 min) · peak width 2 · predicted build 18.0 min · predicted total ≈ 31.4 min

## Orchestrator end

### T1 run start and leftovers · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/orchestrator.py, tests/scripts/test_lead_run_archive_1418.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 170 LOC, fast tests)
**Covers:** Design
**Consumes:** run_archive.new_run(sd: Path, label: str | None = None) -> Path (existing) · run_archive.write_manifest(run: Path, info: dict) -> Path (existing)
**Produces:** orchestrator.run_start(sd: Path) -> float | None · orchestrator.LEFTOVERS: str
  e.g. orchestrator.json `{"mode": "ai", "time": "2026-12-02T10:00:00"}` -> `datetime(2026, 12, 2, 10, 0, 0).timestamp()`
  e.g. no orchestrator.json, stable.json `{"run_id": "20261202T090000Z-ab12cd"}` -> `datetime(2026, 12, 2, 9, 0, 0, tzinfo=timezone.utc).timestamp()`
  e.g. neither file (or both unparsable) -> `None`
**Review Focus:** state and file moves: `test_run_start_reads_orchestrator_time`, `test_run_start_falls_back_to_run_id`, `test_run_start_none_without_markers`, `test_end_moves_old_files_to_leftovers`, `test_end_leftovers_left_out_of_run_numbers`, `test_end_without_start_moves_nothing_aside`, `test_end_only_leftovers_still_archives`, `test_lead_batch_ignores_plan_heading`
**Test code (contracts):** tests/scripts/test_lead_run_archive_1418.py, fixtures as in test_orchestrator_end_archive_843.py (a git repo with a linked worktree or a plain checkout; telemetry isolated as those tests do):
- `test_run_start_reads_orchestrator_time`: orchestrator.json time "2026-12-02T10:00:00" -> run_start == datetime(2026,12,2,10,0,0).timestamp().
- `test_run_start_falls_back_to_run_id`: only stable.json run_id "20261202T090000Z-ab12cd" -> UTC 09:00:00 epoch.
- `test_run_start_none_without_markers`: empty sd -> None; orchestrator.json `{"time": "garbage"}` and no stable.json -> None.
- `test_end_moves_old_files_to_leftovers`: sd with orchestrator.json (time = now), test-summary-old.json, incidents.jsonl and briefs/old.md with mtime now-30 days (os.utime), progress.md and briefs/R1.md written now -> end(sd): dest holds progress.md and briefs/R1.md at top level; dest/leftovers holds test-summary-old.json, incidents.jsonl and briefs/old.md; none of the three at dest top level; run.json `leftovers` == ["briefs/old.md", "incidents.jsonl", "test-summary-old.json"] and `started` == the orchestrator time; the line contains "; 3 older files moved to " and "/leftovers (written before the run started 2026-".
- `test_end_leftovers_left_out_of_run_numbers`: monkeypatch `_run_end_fields` to record which files sd holds when it is called -> the old incidents.jsonl is already gone from sd, progress.md still there.
- `test_end_without_start_moves_nothing_aside`: no orchestrator.json, no stable.json, old progress.md -> archived at top level, run.json leftovers == [], no leftovers/ folder, line has no "older files".
- `test_end_only_leftovers_still_archives`: orchestrator.json now plus an old progress.md only -> dest has orchestrator.json and leftovers/progress.md.
- `test_lead_batch_ignores_plan_heading`: briefs/lead.md first line "# Lead brief: plan /x/docs/plans/p.md" -> lead_batch is None; "# Lead brief: B441 (lead-run-archive)" -> "B441".
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement, 4 run the test file and tests/scripts/test_orchestrator_end_*.py: PASS
**Notes:** `run_start` parses orchestrator.json `time` with `datetime.fromisoformat` (naive = local) and the run_id prefix with `datetime.strptime(s[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)`; never raises. In `end`, compute start and the leftovers before `tel = _run_end_fields(...)`, create dest before tel when there is anything to end, move leftovers first (shutil.move, `leftovers/briefs/` made on demand), then tel, then the current files as today. `moved` keeps counting only current files. `lead_batch`: return None when the captured word is `plan`. Update the module docstring and `end`'s docstring in one clause each.

## Plan lead archive

### T2 plan lead archive at stop · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet_lead.py, skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_plan_lead_stop_archive_1418.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 150 LOC, fast tests)
**Covers:** Design
**Consumes:** orchestrator.end(sd: Path, plan: str | None = None, outcome: str | None = None) -> str (existing) · report.stored_paths(plan_path) -> tuple[Path, Path] (existing)
**Produces:** fleet_lead.archive_lead_run(w: dict) -> str | None · fleet_lead.plan_brief(plan, worktree, sl) -> str (existing, End step added)
  e.g. finished run -> `"lead run archived: orchestrator: run ended; 4 files moved to /main/.superlite/runs/20261202-101500-wt; run /wt/.superlite (branch b, plan /wt/docs/plans/p.md)"`
  e.g. open run (no build report) -> `"lead run /wt/.superlite kept open: no build report of this run yet; sl orchestrator end --plan /wt/.superlite archives it"`
  e.g. record without `plan`, or lead_sd gone, or nothing to end -> `None`
**Review Focus:** state and protocol: `test_stop_archives_finished_plan_lead_run`, `test_stop_keeps_open_run_and_says_so`, `test_stop_ignores_backlog_lead`, `test_stop_after_lead_ended_prints_nothing`, `test_archive_error_never_fails_stop`, `test_old_build_report_is_not_finished`, `test_plan_brief_names_orchestrator_end_step`
**Test code (contracts):** tests/scripts/test_plan_lead_stop_archive_1418.py; fake herdr as in test_fleet_plan_lead_906.py / test_fleet_lead.py (exit_agent, close_pane no-ops); main sd and a linked lead worktree with `.superlite/` in tmp git repos:
- `test_stop_archives_finished_plan_lead_run`: lead record {role lead, lead_sd, worktree, plan}, lead run with orchestrator.json (time now), stable.json, progress.md, plan file and its `.build-report.md` written now -> `fleet.stop(main_sd, [wid])`: the main checkout's `.superlite/runs/` holds one folder with run.json and plan.md; lead_sd holds no stable.json or progress.md; stderr has `W1 lead run archived: orchestrator: run ended;`. This is the issue's test idea.
- `test_stop_keeps_open_run_and_says_so`: same without a build report -> no runs/ folder; stable.json still in lead_sd; stderr has `kept open: no build report of this run yet; sl orchestrator end --plan`.
- `test_stop_ignores_backlog_lead`: record without `plan` and a finished-looking run -> nothing archived, no stderr line about it.
- `test_stop_after_lead_ended_prints_nothing`: lead_sd with only briefs/lead.md (the lead ran end) and a build report -> no new runs/ folder, no stderr archive line.
- `test_archive_error_never_fails_stop`: monkeypatch `orchestrator.end` to raise -> stop returns [wid] and the record state is `stopped`.
- `test_old_build_report_is_not_finished`: build report mtime 1 day before orchestrator.json time -> kept open.
- `test_plan_brief_names_orchestrator_end_step`: `plan_brief(plan, wt, "/x/sl")` contains "`/x/sl orchestrator end --plan .superlite`", "before Status: DONE", ".superlite/runs/", "`sl fleet stop` archives" and "`/x/sl orchestrator set ai --plan .superlite`" in the fix-round clause.
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement, 4 run the test file plus tests/scripts/test_fleet_plan_lead_906.py, test_fleet_lead.py, test_lead_brief_*.py, test_docs_b273_fleet.py: PASS
**Notes:** Runs after T1's commit (edge T1 --> T2): it calls T1's `orchestrator.run_start(sd: Path) -> float | None` (orchestrator.json `time`, else stable.json run_id's UTC stamp, else None; see T1's e.g. lines). In fleet.stop, after `fs.set_state(sd, wid, "stopped")` for a record with `role == "lead"`, `plan` and an existing `lead_sd`: lazy `import fleet_lead`, call `archive_lead_run(live[wid])` in try/except Exception, print `f"{wid} {line}"` to stderr when it returns a line. The End step text goes into plan_brief's existing End line or the commit line before it; keep every existing sentence (B273/B380/B423 tests pin them). Run end as the stopping process: end() has no owner guard; the lead's agent has already exited.

## Docs

### T3 docs for owner comments · Complexity 2 (O-1) · Est. context 45k
**Owns:** docs/fleet.md, docs/tools.md, skills/subagent-driven-development/fleet.md
**Components:** 1
**LOC owned:** 30
**Tests:** fast cmd=uv run --group dev python -m pytest tests/scripts -q -p no:cacheprovider -k "docs or fleet_md or tools_md"
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 30 LOC of prose, fast tests)
**Covers:** Design
**Consumes:** none
**Produces:** none (docs only)
**Review Focus:** text against code: each fact names the code it comes from; no existing docs/tools.md line changed
**Test code (contracts):** no new test; the docs tests (`-k docs`) stay green.
**Steps:** 1 read the facts from the code and commits named in Notes, 2 edit, 3 run the cmd: PASS
**Notes:** Facts come from the code: (a) `fleet_io.bg_released` and its callers (commit b0d41eed, B439, #1415): extend the IDLE-BG bullet in the SDD fleet.md ("`Wn <label> IDLE-BG`: ...") and docs/fleet.md line ~89 with one sentence: a bg stop at least 5 min old with a complete report, on a pane not working, shows as `reported` in `fleet status`, `fleet report` prints it, and `backlog status` names that lead as stopped. (b) `screen_why` (commit 29e318e0, B453, #1444; fleet_io `_finish` and its callers): in the SDD fleet.md's `Wn <label> <STATUS> findings=...` bullet and the matching docs/fleet.md line, name the ` (<why>)` part after ` (screen)`, its four reasons (quote them from the code) and the `screen_why` key of the report json. (c) (commit 4c462b6b, B424, #1383; e4411e82, B431, #1386): docs/tools.md sub-rows after the `predict`, `plan_tools` and `report` rows, and in docs/fleet.md where `fleet status` lead lines are described, name: predict's plan-level final_review part (totals.extra_min, totals.parts, cost_usd.final_review) and per-model cost_calibration with cost.rework; plan_tools' final_review_min in total_min; report's coverage, partial forecast and biggest cost miss; fleet status' `final review round n`. Skip any fact the docs already state. The SDD fleet.md grows by at most 600 characters.

### T4 docs for lead run archive · Complexity 1 (O-1) · Est. context 35k
**Owns:** docs/fleet.md, docs/tools.md, skills/subagent-driven-development/fleet.md
**Components:** 1
**LOC owned:** 12
**Tests:** fast cmd=uv run --group dev python -m pytest tests/scripts -q -p no:cacheprovider -k "docs or fleet_md or tools_md"
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 12 LOC of prose, fast tests)
**Covers:** Design
**Consumes:** none (it documents T1's and T2's committed code; edge T2 --> T4)
**Produces:** none (docs only)
**Review Focus:** text against T1/T2 code: the leftovers folder, run.json `started`/`leftovers`, the stop line texts
**Test code (contracts):** no new test; the docs tests stay green.
**Steps:** 1 read T1's and T2's commits, 2 edit, 3 run the cmd: PASS
**Notes:** docs/tools.md: a sub-row `| \`orchestrator end\` leftovers (#1418) | ... |` right after the `orchestrator` row (run start, leftovers/, run.json started and leftovers, the end-line part, plan heading no batch) and `| \`fleet stop\` plan lead archive (#1418) | ... |` right after the `fleet` row (finished = build report since the run's start; the two stderr lines; backlog leads unchanged). docs/fleet.md "Leads outside backlog mode": the brief's end step and the stop archive, two sentences. SDD fleet.md Lead bullet: one clause, at most 200 characters.

## Review Focus

- orchestrator end (CLI, file state): an old file never lands at the archive's top level; a current file never lands in leftovers/; a run without a start marker behaves as before.
- fleet stop (protocol): the lead's agent has exited before end runs; an archive failure never fails the stop; a backlog lead and an unfinished plan lead keep their runs.
**Probe entry:** none (CLI library code; the cases are the named tests above)
