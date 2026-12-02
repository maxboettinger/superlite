# B422: run folder and session binding (#1367), fleet status for leads (#1384)

**Goal:** after a compaction a session sees only a run it can prove it owns, is told when there is no run, and a backlog main sees a backlog line; a spawned lead's first `orchestrator set` succeeds; `fleet status` gives leads' task titles, follows a plan lead's own plan and names commits made after the last final review.
**Architecture:** compact_text checks the folder owner against the hook's session id before reading state; status.py gains a backlog-mode overview, a lead plan resolver, per-task states and title lines; fleet_lead releases the lead folder at spawn; a new review_gap module records HEAD when a final reviewer gets its packet and counts commits after it for finish and status.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`; one bash hook line.
**Spec:** .superlite/spec-b422.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files: skills/subagent-driven-development/scripts/{compact_text,status,fleet,fleet_lead,fleet_io,finish}.py, the new skills/subagent-driven-development/scripts/review_gap.py, hooks/session-start, docs/tools.md and the test files each task owns. Never edit backlog.py, backlog_run.py, backlog_ship.py, run_tests.py or pyproject.toml (other batches hold them).
- Output that existing tests pin stays byte-identical unless a task says otherwise: `tasks_line`, the `lead_progress` line (when no review record exists), `overview` for a folder with a plan or without backlog.json, `fleet status` without `--titles`.
- Every new line is one line; no reads of the network; a git failure or unreadable file gives no line, never a traceback.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b422-run-state-binding/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Ruling: owner proof: the SessionStart(compact) hook passes its own session id (`continuation "$SL_SD" "$sid"`); a folder whose `session` file names another id (or any id when this session's is unknown) gets only an "owned by another session" text, with no state, no backlog rows and no go-on; an unowned folder keeps today's block (lead's ruling).
Ruling: no run on record = no plan (`orchestrator.plan_file(sd, None)` is None), fleet off and no unshipped batch: the text says so and to follow the summary, with no run state and no go-on (lead's ruling).
Ruling: backlog mode = no plan and `backlog.json` present: overview prints `backlog: <counts>; next: sl backlog status --plan <sd>` and drops the plan, budget and after-a-crash lines (lead's ruling).
Ruling: `fleet spawn --role lead` releases the lead's run folder from an owner that is not another live session (the spawner itself, a dead or unbound session); a live other owner keeps it, so B296's second-lead refusal stands (lead's ruling).
Ruling: a lead's plan is, in order: the run's plan (`run_plan`), the spawn plan when it has tasks, the newest plan with a `%% taskgraph` line under the worktree's docs/plans or docs/superpowers/plans modified at or after the recorded spawn time, else the spawn plan (lead's ruling).
Ruling: the reviewed commit is recorded only when a fleet final reviewer is sent its brief (`<sd>/final-review.json`); an in-process final review records nothing; status and finish print the line only when commits came after it or it left HEAD's history (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  H["hooks/session-start compact"] -->|"sl_dir, sid"| C["compact_text.continuation"]
  C -->|"owner == sid"| O["status.overview"]
  O --> B["backlog_line"]
  O --> G["review_gap.line"]
  FS["fleet status --titles"] --> LP["status.lead_progress"]
  FS --> TT["status.task_title_lines"]
  LP --> LPL["status.lead_plan"]
  TT --> LPL
  LP --> G
  SP["fleet_lead spawn"] --> R["release_run"]
  FIO["fleet_io.send_brief final-reviewer"] --> RG["review_gap.record"]
  FIN["finish"] --> G
```

## File structure

- scripts/compact_text.py, hooks/session-start: owner proof, no-run text, CLI sid (T2).
- scripts/status.py: backlog_line and backlog-mode overview (T1, via Also-touches); lead_plan, task_states, task_title_lines, review lines (T4).
- scripts/fleet_lead.py: release_run, `spawned` in the lead record (T3).
- scripts/fleet.py, docs/tools.md: `fleet status --titles` (T5).
- scripts/review_gap.py (new), scripts/fleet_io.py, scripts/finish.py: record and count (T6).

## Task graph

```mermaid
flowchart LR
  T1[backlog-mode overview]
  T2[compaction owner proof]
  T3[lead spawn handover]
  T4[lead plan, titles, review lines]
  T5[fleet status titles]
  T6[reviewed commit record]
  %% taskgraph
  T1 --> T4
  T6 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T6 reviewed commit record :t6, 0, 269s
  T4 lead plan titles and review lines :t4, 269, 274s
  section lane 2
  T2 compaction owner proof and no-run tex :t2, 0, 263s
  section lane 3
  T3 lead spawn handover :t3, 0, 213s
  section lane 4
  T1 backlog-mode overview :t1, 0, 207s
  section lane 5
  T5 fleet status titles :t5, 0, 201s
```

critical path: T6 → T4 (9.1 min) · peak width 5 · predicted build 9.1 min · predicted total ≈ 17.6 min

## Run state

### T1 backlog-mode overview · Complexity 2 (O-1) · Est. context 30k
**Owns:** tests/scripts/test_status_backlog_1367.py
**Also-touches:** skills/subagent-driven-development/scripts/status.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 90 LOC, fast tests)
**Covers:** 3
**Consumes:** backlog_state.load(path) (existing) · backlog_state.status_lines(data) (existing)
**Produces:** status.backlog_line(sd: Path) -> str
  e.g. backlog_line(Path("/p/.superlite")) with batches B1 running, B2 shipped, repo o/r -> "backlog: 2 batches, 1 running, 1 shipped, ship not approved; next: sl backlog status --plan /p/.superlite"
  e.g. backlog_line(sd) with backlog.json holding "{" -> "backlog: unreadable (JSONDecodeError)" (the exception class name; SystemExit from load gives "backlog: unreadable (SystemExit)")
**Review Focus:** state, CLI output: `test_backlog_main_has_backlog_line_not_plan_lines`: backlog.json (B1 running), no plan, fleet on with a busy lead worker: no line starts `plan: none found`, `budget:` or `after a crash:`; one line starts `backlog: 1 batches, 1 running`; `test_without_backlog_keeps_plan_none_line`; `test_plan_and_backlog_keep_plan_lines`: a plan given keeps `plan:` and `budget:`; `test_backlog_line_unreadable`; `test_backlog_line_text`: the first example exactly.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement in overview (plan is None and sd/backlog.json is a file), 4 run: PASS
**Notes:** the text after `backlog: ` is status_lines(data)[0] after its first ": ". Update status.py's module docstring line list.

### T2 compaction owner proof and no-run text · Complexity 3 (O-1) · Est. context 34k
**Owns:** skills/subagent-driven-development/scripts/compact_text.py, hooks/session-start, tests/scripts/test_compact_text.py, tests/scripts/test_compact_owner_1367.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 150 LOC, fast tests)
**Covers:** 1, 2
**Consumes:** state.owner(sd) (existing) · state.session_id() (existing) · orchestrator.plan_file(sd, None) (existing) · fleet_state.is_on(sd) (existing) · status.overview(sd, plan) (existing)
**Produces:** compact_text.continuation(sl_dir: str, sid: str | None = None) -> str
**Review Focus:** state, protocol: `test_other_session_prints_no_rows`: folder owned by `sess-a` (plan.md, open backlog B1), `continuation(sd, sid="sess-b")` holds `owned by another session (sess-a)` and none of `B1 | #1`, `Run state:`, `without asking for confirmation`; `test_owner_sees_its_state`: env SUPERLITE_SESSION_ID=sess-a, `continuation(sd, "sess-a")` holds `owner: this session` and `B1 | #1`; `test_cli_uses_the_hook_session`: subprocess `compact_text.py continuation <sd> sess-a` with env SUPERLITE_SESSION_ID=sess-b and no CLAUDE_CODE_SESSION_ID prints `owner: this session`; with argv sess-b and env sess-a it prints `owned by another session`; `test_unknown_session_with_owner`: no sid, both env vars unset, owner sess-a: other-session text; `test_unowned_folder_keeps_state`; `test_no_run_on_record`: only the orchestrator state file: holds `No run is on record`, none of `Run state:`, `continue the run`; `test_shipped_backlog_only_is_no_run`; `test_fleet_on_is_a_run`; `test_hook_passes_the_session_id`: hooks/session-start holds `continuation "$SL_SD" "$sid"`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** other-session text: `The context was compacted automatically; the conversation summary may be incomplete. The run folder <sd> is owned by another session (<id>), not this one: its plan, backlog, workers and leads are not this session's. Do not start, continue or ship anything from it; follow the summary.` No-run text: `... may be incomplete. No run is on record in <sd> (no plan, fleet off, no open batch): there is no run to continue; follow the summary.` (no word "backlog": an existing test asserts it is absent). Compute "has a run" in the same time-limited thread as `_state_lines`, keeping `_state_lines(sd)`'s signature (tests monkeypatch it). The CLI sets `os.environ["SUPERLITE_SESSION_ID"]` to argv's sid before the call so owner_text agrees. test_compact_text.py: its `_sl` fixture also writes a one-task `plan.md`, so every existing assertion holds unchanged.

### T3 lead spawn handover · Complexity 2 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/fleet_lead.py, tests/scripts/test_fleet_lead_handover_1367.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 110 LOC, fast tests)
**Covers:** 4
**Consumes:** state.owner(sd) (existing) · state.unbind(sd, sid) (existing) · orchestrator.alive_owner(sd) (existing)
**Produces:** fleet_lead.release_run(lsd: Path) -> str | None
**Review Focus:** state: `test_release_spawner_owned_folder`: session file and binding of `main` (this session) -> returns "main", lsd/session and main's binding gone; `test_release_dead_owner`: owner `planner` bound to lsd with a dead pid -> released; `test_keep_live_other_owner`: owner `other` bound to lsd with a live pid that is not CLAUDE_PID -> None, file kept; `test_no_owner_returns_none`; `test_set_succeeds_after_release`: after release, `sl orchestrator set ai --plan <lsd>` as session lead-1 exits 0 and lsd/session reads lead-1; `test_spawn_lead_releases_and_records_spawned`: with test_fleet_lead.py's `world` fixture, a lsd owned by this session before spawn has no session file after `spawn_lead`, and the record holds an int `spawned` (ms).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** call release_run right after `lsd.mkdir(...)` in `_spawn_lead`; on release print `lead run <lsd>: released from session <id>` to stderr. `record["spawned"] = int(time.time() * 1000)`. An existing test that pins the lead record's exact keys may gain `spawned`; name it in the report.

## Leads and review

### T6 reviewed commit record · Complexity 3 (O-1) · Est. context 36k
**Owns:** skills/subagent-driven-development/scripts/review_gap.py, skills/subagent-driven-development/scripts/fleet_io.py, skills/subagent-driven-development/scripts/finish.py, tests/scripts/test_review_gap_1384.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3.5 min (2 components, about 170 LOC, fast tests)
**Covers:** 7
**Consumes:** fleet_io.send_brief(sd, wid, brief, label="", full=False, preface="") (existing) · finish.packet_lines(sl_dir) (existing)
**Produces:** review_gap.record(sd: Path, root: Path, label: str = "") -> str | None · review_gap.gap(sd: Path) -> dict | None · review_gap.line(sd: Path) -> str | None · finish.review_lines(sl_dir) -> list
  e.g. line(sd) after a record at 1a2b3c4 and two commits -> "2 commits after the last final review (1a2b3c4)"
  e.g. line(sd) after one commit -> "1 commit after the last final review (1a2b3c4)"
  e.g. line(sd) with no final-review.json, or zero commits after it -> None
  e.g. line(sd) when the recorded head is no ancestor of HEAD -> "the last final review (1a2b3c4) is not in HEAD's history"
**Review Focus:** state, file: `test_record_writes_head`: returns HEAD's sha; final-review.json holds head, root, label `FR1`, int t; `test_line_counts_commits_after`, `test_line_singular`, `test_line_none_without_record`, `test_line_none_at_zero`, `test_line_not_ancestor` (reset --hard HEAD~1, new commit); `test_record_outside_git_returns_none` (no file written); `test_gap_root_gone_is_none`; `test_send_brief_final_reviewer_records_head` and `test_send_brief_implementer_records_nothing` (fixture pattern of tests/scripts/test_fleet_io_roles.py); `test_finish_review_lines`: [] without a record, [line] with two commits after it.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** record runs `git -C root rev-parse HEAD`; gap runs `git merge-base --is-ancestor` then `git rev-list --count <head>..HEAD` in the recorded root. send_brief records after a successful send when the worker's role is `final-reviewer`, root = the worker record's `launch.cwd`, else `Path(sd).parent`; a record error never fails the send. finish appends `review_lines(sl_dir)` where it appends `packet_lines(sl_dir)`.

### T4 lead plan, titles and review lines · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/status.py, tests/scripts/test_status_lead_titles_1384.py
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 190 LOC, fast tests)
**Covers:** 5, 6, 7
**Consumes:** review_gap.line(sd: Path) -> str | None (T6) · plan_tools.run_plan(sd) (existing) · plan_tools.Plan.load(path) (existing)
**Produces:** status.lead_plan(w: dict) -> Path | None · status.task_states(sd: Path, ids: list, pool_data: dict, fleet: dict) -> dict · status.task_title_lines(wid: str, w: dict) -> list[str]
  e.g. task_states(sd, ["T1", "T2", "T3"], pool, fleet) with T1 checkpointed, T2 on busy W1 -> {"T1": "checkpointed", "T2": "running (W1)", "T3": "open"}
  e.g. task_title_lines("W4", lead) for tasks parser, evaluator, cli -> ["  1/3 parser (T1, checkpointed)", "  2/3 evaluator (T2, running (W1))", "  3/3 cli (T3, open)"]
  e.g. task_title_lines("W2", implementer_worker) -> []
**Review Focus:** state, file: `test_lead_plan_prefers_run_plan`; `test_lead_plan_keeps_spawn_plan_with_tasks`; `test_lead_plan_follows_plan_written_after_spawn`: spawn plan a design doc without tasks, `<wt>/docs/plans/x.md` with `%% taskgraph` and two tasks, mtime after `spawned` -> that plan, and lead_progress shows `(2 tasks)`; `test_lead_plan_ignores_older_plans`; `test_lead_plan_without_spawned_keeps_spawn_plan`; `test_lead_plan_skips_progress_and_report_files` (`*.progress.md`, `*.build-report.md`, `*.review.md`); `test_task_title_lines_numbers_titles`: lines[0] holds `1/3 parser`; `test_task_title_lines_empty_for_non_lead`; `test_lead_progress_names_commits_after_review` and `test_overview_names_commits_after_review` (review_gap.line faked to the T6 example); `test_no_review_record_keeps_lines`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** tasks_line keeps its exact output, now built from task_states. lead_progress and task_title_lines both resolve the plan with lead_plan; the review line is lead_progress's last part and an overview line after the test-run line.

### T5 fleet status titles · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, docs/tools.md, tests/scripts/test_fleet_status_titles_1384.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 70 LOC, fast tests)
**Covers:** 5
**Consumes:** status.task_title_lines(wid: str, w: dict) -> list[str] (T4) · status.lead_progress(wid, w) (existing)
**Produces:** none (a CLI flag: `sl fleet status --titles`)
**Review Focus:** CLI: `test_titles_prints_task_lines_under_the_lead`: task_title_lines faked to the T4 example, `fleet status --titles` prints `  1/3 parser (T1, checkpointed)` right after the lead's line; `test_status_without_titles_is_unchanged`: the fake is never called; `test_docs_row_names_titles`: docs/tools.md's fleet row names `status --titles`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** follow tests/scripts/test_fleet_spawn_lead_906.py::test_status_prints_lead_progress for the status setup; fake with `monkeypatch.setattr(status, "task_title_lines", ..., raising=False)`.

## Review Focus

Package run state (CLI and library; state, protocol): a foreign owner never shows rows; the hook's id wins over the environment; a shipped-only backlog is no run. Package leads and review (library; state, file): plan discovery ignores older plans and ledger files; git errors give no line; a send never fails on the record.
**Probe entry:** none (state-folder and git fixtures; the named tests cover the cases)

## Self-review

Every spec section maps to a task (1, 2: T2; 3: T1; 4: T3; 5: T4, T5; 6: T4; 7: T6, T4). T1 edits status.py before T4, its owner, takes it over. No parallel tasks share a file.
