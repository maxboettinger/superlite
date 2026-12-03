# B466: finished leads' runs, send to an ended lead, the session's other fleets, spawn brief copies (#1471, #1472)

**Goal:** `fleet stop` archives a done lead's run by the plan it built; kept-open lines and the compaction text name the takeover and end commands; `fleet send --text` to a lead whose run ended starts with a reopen line; a plain `fleet status` names the session's other fleets with live workers; `fleet spawn --brief` warns on a missing run-folder copy and its outside-path refusal names another checkout to spawn from.
**Architecture:** fleet_lead.py (archive by `status.lead_plan`), compact_text.py (own stopped lead), fleet_state.py (`session_fleets`), fleet.py (status lines; `missing_copies`, `checkout_hint`, spawn and brief check warnings), fleet_io.py (`lead_run_ended`, reopen line in `send_text`), docs.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-03-finished-lead-runs-and-spawn-brief-b466.md (this file, section Design; issues #1471, #1472).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/{fleet.py, fleet_io.py, fleet_lead.py, compact_text.py, fleet_state.py}, docs/fleet.md, docs/tools.md (append-only: add lines at the end, never edit or reorder existing ones), the test files the tasks own. Never edit commit_task.py, corrections.py, guard_judge.py, findings.py, skills/subagent-driven-development/fixing.md (other batches hold them); orchestrator.py, status.py and the SDD skill files stay unchanged.
- These tests stay green unchanged: tests/scripts/test_lead_run_archive_1418.py, test_compact_owner_1367.py, test_compact_text.py, test_fleet_pointer_1464.py, test_fleet_session_folder_786.py, test_fleet_claim_1311.py, test_fleet_status_worktree_904.py, test_fleet_status_backlog_487.py, test_fleet_send_kinds.py, test_fleet_brief_outside_1015.py, test_fleet_send_brief_outside_1024.py, test_brief_off_limits_1219.py, test_fleet_send_brief_rules_1363.py, test_docs_b285_tools.py.
- Every new or changed code line in the scripts keeps the trailing `# O(...)` comment the file's lines carry. A new status, warning or compaction line never raises: a failing lookup leaves today's output.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b466-finished-lead-runs-and-spawn-brief/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

#1471 part 1: `fleet_lead.archive_lead_run` checks the build report of the spawn record's `plan`; a lead spawned with a design file or `--brief` writes its own plan, so its finished run is kept open and stays owned by the dead lead's session. Fix (main's ruling: archive it using the plan it built): the candidates are `status.lead_plan(w)` (stable.json, pool.json or plan.md of the run, else the spawn plan with tasks, else a taskgraph plan written in the worktree since the spawn), then the spawn plan; the first whose stored build report was written since the run's start is the plan `orchestrator.end` archives. After the end, `release_run(lsd)` drops the dead lead's `session` file. Both kept-open lines name `sl orchestrator takeover --plan <lsd>, then sl orchestrator end --plan <lsd>`.
#1471 compaction: `compact_text.continuation` in a folder another session owns checks this session's fleets (`fleet_state.session_fleets(sid)`) for a stopped lead record whose `lead_sd` is that folder; then the text says it is this session's stopped lead and names takeover and end, instead of "owned by another session".
#1471 part 2: `fleet_io.send_text` to a lead whose run ended (`lead_run_ended`: no `orchestrator.json` in `lead_sd`, and an archive of that worktree ended at or after the spawn) starts the delivered text with the reopen line.
#1471 part 3: a plain `fleet status` (no `--plan`) prints one line per other fleet of this session that holds workers not stopped, naming the run folder to pass as `--plan`.
#1472: `fleet spawn --brief` and `fleet brief check` warn (stderr, exit unchanged) once per path the brief names under `<sd>/briefs/` that does not exist, the `Output:` file excepted; `outside_error` adds, per git checkout the refused paths lie in (not the project's own nor its main checkout), how to brief a worker there.

Ruling: the kept-open lines name `takeover` then `end` as the issue asks; `takeover` moves this session's binding to the lead folder and `end` drops it, so hooks fall back to the launch folder; accepted, since the coordinator passes `--plan` on every call (lead's ruling).
Ruling: `orchestrator.py` stays unchanged: its `end` refusal already names `sl orchestrator takeover --plan <sd>`, and the archive at stop uses `orchestrator.end` directly (lead's ruling).
Ruling: [scope] the compaction text matches only a stopped lead of this session (a live lead's folder keeps today's "owned by another session" text) (lead's ruling).
Ruling: the reopen line goes on `send --text` only, as the issue names; `send --brief` to a lead is unchanged (lead's ruling).
Ruling: "live or uncollected" is every worker whose state is not `stopped` (ready, busy, blocked) (lead's ruling).
Ruling: [scope] the missing-copy warning runs on `fleet spawn --brief` and `fleet brief check` (the same checks without a spawn, #1250), not on `fleet send --brief` (lead's ruling).
Ruling: #1471's tests split into four files (one per task, so parallel tasks share no file): test_fleet_finished_lead_1471.py plus new test_compact_own_lead_1471.py, test_fleet_status_other_fleets_1471.py, test_fleet_send_ended_lead_1471.py; fleet_state.py is edited outside the brief's list (no started batch holds it) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  STOP["fleet stop lead"] --> ARC["fleet_lead.archive_lead_run"]
  ARC --> LP["status.lead_plan (existing)"]
  ARC --> END["orchestrator.end + release_run"]
  CMP["compact_text.continuation"] --> SF["fleet_state.session_fleets"]
  ST["fleet status (plain)"] --> OF["fleet.other_fleet_lines"] --> SF
  SEND["fleet_io.send_text to a lead"] --> RE["fleet_io.lead_run_ended"]
  SPAWN["fleet spawn --brief, brief check"] --> MC["fleet.missing_copies"]
  REF["fleet.outside_error"] --> CH["fleet.checkout_hint"]
```

## File structure

- fleet_lead.py: archive by the built plan, release, kept-open lines (T1).
- compact_text.py: own stopped lead text (T2).
- fleet_state.py: `session_fleets`, `_hand_over` uses it (T3).
- fleet.py: `other_fleet_lines` and status (T3); `missing_copies`, `checkout_hint`, `outside_error`, spawn and brief check warnings (T5).
- fleet_io.py: `lead_run_ended`, `reopen_line`, `send_text` (T4).
- docs/fleet.md, docs/tools.md (T6).

## Task graph

```mermaid
flowchart LR
  T1[archive by the built plan]
  T2[compaction names own stopped lead]
  T3[status names other session fleets]
  T4[send to an ended lead reopens]
  T5[spawn brief missing copies and checkout]
  T6[docs]
  %% taskgraph
  T3 --> T2
  T3 -->|hard| T5
  T1 --> T6
  T2 --> T6
  T4 --> T6
  T5 --> T6
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T3 status names other session fleets :t3, 0, 796s
  T5 spawn brief missing copies and checko :t5, 796, 799s
  T6 docs :t6, 1595, 720s
  section lane 2
  T1 archive by the built plan :t1, 0, 755s
  T2 compaction names own stopped lead :t2, 796, 743s
  section lane 3
  T4 send to an ended lead reopens :t4, 0, 749s
```

critical path: T3 → T5 → T6 (38.6 min) · peak width 3 · predicted build 38.6 min · predicted total ≈ 61.9 min

## Leads

### T1 archive by the built plan · Complexity 3 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet_lead.py, tests/scripts/test_fleet_finished_lead_1471.py, tests/scripts/test_plan_lead_stop_archive_1418.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 120 LOC, fast tests)
**Covers:** Design
**Consumes:** status.lead_plan(w: dict[str, Any]) -> Path | None (existing) · report.stored_paths(plan) (existing) · orchestrator.end(sd, plan) -> str (existing) · fleet_lead.release_run(lsd) -> str | None (existing)
**Produces:** fleet_lead.archive_lead_run(w: Mapping[str, Any]) -> str | None (changed)
**Review Focus:** state: `test_archives_the_plan_the_lead_built`, `test_archive_releases_the_dead_leads_session`; protocol: `test_kept_open_lines_name_takeover_and_end`
**Test code (contracts):** tests/scripts/test_fleet_finished_lead_1471.py, fixtures as tests/scripts/test_plan_lead_stop_archive_1418.py (`lead`, `stopped`, `world`, `fleet`); the lead's owner session is dead unless a test says so.
- `test_archives_the_plan_the_lead_built`: record `plan=<worktree>/docs/design.md` (no taskgraph), `lead_sd/stable.json` names `<worktree>/docs/plans/b.md` (a `%% taskgraph` plan), b's `.build-report.md` written after the run start -> stop prints `W1 lead run archived:` on stderr, `lead_sd/orchestrator.json` is gone, and the archive's `plan.md` holds b's text, not the design file's.
- `test_archives_a_plan_written_since_the_spawn`: no stable.json; `<worktree>/docs/plans/b.md` with `%% taskgraph`, mtime after `spawned`, its report after the run start -> archived.
- `test_spawn_plan_report_still_archives`: lead_plan returns the spawn plan -> archived as before.
- `test_archive_releases_the_dead_leads_session`: `lead_sd/session` holds `lead-sess` (dead) -> after the archive `state.owner(lead_sd)` is None.
- `test_kept_open_lines_name_takeover_and_end`: no report -> stderr holds `lead run {lsd} kept open: no build report of this run yet; to archive it anyway: sl orchestrator takeover --plan {lsd}, then sl orchestrator end --plan {lsd}`; owner alive (as the 1418 test's pid 4242 case) -> `lead run {lsd} kept open: its session s1 still runs (pid 4242); once that session ended: sl orchestrator takeover --plan {lsd}, then sl orchestrator end --plan {lsd}`.
- `test_lead_plan_error_falls_back_to_the_spawn_plan`: `status.lead_plan` patched to raise -> the spawn plan's report decides; no exception.
In test_plan_lead_stop_archive_1418.py change only line 50's expected substring to `kept open: no build report of this run yet; to archive it anyway: sl orchestrator takeover --plan`.
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement, 4 run both test files plus test_lead_run_archive_1418.py: PASS
**Notes:** lazy `import status` inside the function; call `lead_plan(dict(w))` before `orchestrator.end` (end moves stable.json); candidates deduplicated by resolved path; pass the chosen plan to `orchestrator.end`. Call `release_run(lsd)` after a successful end, inside try/except Exception. Update the docstring and the OWNER_WAIT_S comment only if they name the spawn plan.

### T2 compaction names own stopped lead · Complexity 2 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/compact_text.py, tests/scripts/test_compact_own_lead_1471.py
**Components:** 1
**LOC owned:** 80
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 80 LOC, fast tests)
**Covers:** Design
**Consumes:** fleet_state.session_fleets(sid: str) -> list[Path] (T3) · fleet_state.load(sd) -> dict (existing)
**Produces:** compact_text.own_lead(sl_dir: str, sid: str | None) -> str | None
  e.g. `own_lead("/wt/.superlite", "s-main")` with s-main's fleet holding `W2 {"role": "lead", "state": "stopped", "lead_sd": "/wt/.superlite"}` -> `"W2"`; with W2 `busy` -> None; `sid=None` -> None
**Review Focus:** state: `test_stopped_own_lead_names_takeover_and_end`, `test_live_lead_keeps_the_owned_text`
**Test code (contracts):** tests/scripts/test_compact_own_lead_1471.py with the real fleet_state, `SUPERLITE_HOME` and `SUPERLITE_SESSION_ID` set as tests/scripts/test_fleet_pointer_1464.py does; the main run A turns fleet on as `s-main`, a worker record is saved into its fleet; lead folder `L = tmp/wt/.superlite` with `L/session` = `s-lead`.
- `test_stopped_own_lead_names_takeover_and_end`: W2 stopped, `lead_sd=L` -> `continuation(str(L), "s-main")` contains `the run of lead W2, which this session spawned and stopped`, `(s-lead)` and `sl orchestrator takeover --plan {L}, then sl orchestrator end --plan {L}`, and not `is owned by another session`.
- `test_live_lead_keeps_the_owned_text`: W2 busy -> contains `owned by another session (s-lead)`.
- `test_other_lead_folder_keeps_the_owned_text`: W2 stopped with `lead_sd` another folder -> the old text.
- `test_another_sessions_fleet_is_not_read`: the record lives in a fleet owned by `s-other` -> the old text.
- `test_lookup_error_keeps_the_owned_text`: `fleet_state.session_fleets` patched to raise -> the old text.
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement, 4 run it plus test_compact_owner_1367.py and test_compact_text.py: PASS
**Notes:** text: `_PREFIX + f"The run folder {sl_dir} is the run of lead {wid}, which this session spawned and stopped; it is still owned by that lead's session ({own}). Do not continue or ship its build from here; to archive the run: sl orchestrator takeover --plan {sl_dir}, then sl orchestrator end --plan {sl_dir}; then follow the summary."`. Compare `lead_sd` and `sl_dir` resolved; lazy import fleet_state; any Exception in `own_lead` gives None.

## Fleet status

### T3 status names other session fleets · Complexity 3 · Est. context 42k
**Owns:** skills/subagent-driven-development/scripts/fleet_state.py, skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_fleet_status_other_fleets_1471.py
**Components:** 2
**LOC owned:** 130
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3.5 min (2 components, about 130 LOC, fast tests)
**Covers:** Design
**Consumes:** fleet_io.run_of(w) -> str | None (existing) · fleet_state._fleets(), _owned(d, sid), load, path (existing)
**Produces:** fleet_state.session_fleets(sid: str) -> list[Path] · fleet.other_fleet_lines(sd: str | Path, sid: str | None = None) -> list[str]
  e.g. `session_fleets("s1")` with fleets `s1` (on, owner s1), `s1-2` (off), `s1-10` and `s1-3` (on, owner s1), `s1-4` (on, owner s2) -> `[fleets/s1, fleets/s1-3, fleets/s1-10]`
  e.g. `other_fleet_lines(A, "s1")` with A on `fleets/s1` and run B on `fleets/s1-2` holding W3 busy and W4 ready -> `["other fleet of this session: B has 2 live workers (W3 busy, W4 ready); sl fleet status --plan B"]`
  e.g. the same with W3 and W4 stopped -> `[]`
**Review Focus:** state: `test_plain_status_names_the_other_fleet`, `test_own_and_foreign_fleets_are_not_named`; protocol: `test_status_with_plan_has_no_other_fleet_line`
**Test code (contracts):** tests/scripts/test_fleet_status_other_fleets_1471.py with the real fleet_state; `_sid`, `run`, `home` and `two` as tests/scripts/test_fleet_pointer_1464.py has them (session `s1`; B's fleet is `home("s1-2")`); workers carry `state_dir` = their run folder.
- `test_session_fleets_numeric_and_owned`: the first e.g. above.
- `test_other_fleet_lines_names_the_run`: the second e.g.; `fleet.other_fleet_lines(A, "s1")` equals that list with B resolved.
- `test_plain_status_names_the_other_fleet`: `fleet.main(["status"])` with `_sd` stubbed to A (as test_fleet_status_worktree_904.py's `two` stubs `agent_gone`, `_follow`, `backlog_hint`, `_sd`) prints that line; also when A's fleet is off.
- `test_status_with_plan_has_no_other_fleet_line`: `fleet.main(["status", "--plan", str(A)])` prints no `other fleet` line.
- `test_own_and_foreign_fleets_are_not_named`: A's own fleet with busy workers, and a `fleets/s1-3` owned by `s2` with busy workers -> `[]`.
- `test_stopped_workers_only_is_not_named`: the third e.g.
- `test_no_session_id_gives_no_lines`: `SUPERLITE_SESSION_ID` unset -> `other_fleet_lines(A) == []`.
- `test_run_folder_falls_back_to_the_home`: B's workers have no `state_dir` and no launch env -> the line names `home("s1-2")`.
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement, 4 run it plus test_fleet_pointer_1464.py, test_fleet_status_worktree_904.py and test_fleet_status_backlog_487.py: PASS
**Notes:** `session_fleets` holds `_hand_over`'s scan (`re.escape(sid) + r"(?:-(\d+))?"`, fullmatch, numeric order, `_owned`), returns [] on OSError; `_hand_over` calls it. `other_fleet_lines`: sid defaults to `state.session_id()`; skip the home of `fs.path(sd).resolve().parent`; per other home the workers whose state is not `stopped`, in worker id order; the run is the first such worker's `fleet_io.run_of(w)` whose `fs.path(run).resolve().parent` is that home, else the home; one line each; any Exception -> []. In `status`, without `--plan`, print the lines right before `_machine_line()` in both the on and off branches.

## Send

### T4 send to an ended lead reopens · Complexity 3 · Est. context 38k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_send_ended_lead_1471.py
**Components:** 1
**LOC owned:** 100
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 100 LOC, fast tests)
**Covers:** Design
**Consumes:** run_archive.run_dirs(sd: Path) -> list[Path] (existing) · run_archive.read_manifest(run: Path) -> dict (existing)
**Produces:** fleet_io.lead_run_ended(w: Mapping[str, Any]) -> bool · fleet_io.reopen_line() -> str
  e.g. `lead_run_ended({"role": "lead", "lead_sd": "/wt/.superlite", "spawned": 1764700000000})` -> True when `/wt/.superlite/orchestrator.json` is missing and an archive of that worktree has `run.json` `ended` at or after 1764699999 s; False when orchestrator.json exists; False with no such archive
  e.g. `reopen_line()` -> "Your run has ended: before this work reopen it with `<abs sl> orchestrator set ai --plan .superlite`, build it through run_tests, commit_task and a review, then run `<abs sl> finish --plan .superlite` and end the run again with `<abs sl> orchestrator end --plan .superlite`."
**Review Focus:** protocol: `test_send_to_ended_lead_starts_with_reopen_line`, `test_send_to_open_lead_has_no_reopen_line`; state: `test_archive_before_the_spawn_does_not_count`
**Test code (contracts):** tests/scripts/test_fleet_send_ended_lead_1471.py with the `world` fixture of tests/scripts/test_fleet_io.py (FakeHerdr) as test_fleet_send_kinds.py uses it; a lead record W1 (`role: lead`, `lead_sd`, `spawned` set explicitly, since world's clock is fake); archives written by `run_archive` or as a folder with `run.json` where `run_dirs(lead_sd)` finds it.
- `test_send_to_ended_lead_starts_with_reopen_line`: no orchestrator.json, an archive ended after `spawned` -> `send_text(sd, "W1", "fix X")` delivers text that starts with `Your run has ended: before this work reopen it with ` and holds `orchestrator set ai --plan .superlite` and `fix X`.
- `test_send_to_open_lead_has_no_reopen_line`: orchestrator.json present -> no `Your run has ended`.
- `test_lead_without_archive_has_no_reopen_line`.
- `test_archive_before_the_spawn_does_not_count`: archive `ended` 60 s before `spawned` -> none.
- `test_implementer_gets_no_reopen_line`: role implementer, same folders -> none.
- `test_lookup_error_sends_plain_text`: `run_archive.run_dirs` patched to raise -> the send goes out without the line.
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement, 4 run it plus test_fleet_send_kinds.py and test_fleet_io.py: PASS
**Notes:** `ended` is a local ISO time in seconds: `datetime.fromisoformat(ended).timestamp()`; 1 s slack; a record without `spawned` counts any archive. `<abs sl>` is `Path(__file__).resolve().parent / "sl"`. In `send_text` prepend `reopen_line() + "\n\n"` only for `role == "lead"`, only when the READY branch did not replace the message, and only when `lead_run_ended(wrec)` is True (any Exception: False).

## Spawn brief

### T5 spawn brief missing copies and checkout · Complexity 3 · Est. context 44k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_fleet_spawn_brief_missing_1472.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3.5 min (2 components, about 140 LOC, fast tests)
**Covers:** Design
**Consumes:** findings.unquoted(text, sd) (existing) · fleet_roles.OUTPUT_LABEL (existing) · state.git_root(path) (existing) · fleet.main_checkout(project) (existing)
**Produces:** fleet.missing_copies(text: str, sd: str | Path, project: str | Path, output: str | Path | None = None) -> list[str] · fleet.checkout_hint(paths: Sequence[str], sd: str | Path) -> str
  e.g. `missing_copies("Read /r/.superlite/briefs/ctx.md first.", "/r/.superlite", "/r")` -> `["/r/.superlite/briefs/ctx.md"]` while that file is absent; `[]` once it exists
  e.g. `missing_copies("Read .superlite/briefs/ctx.md.\nOutput: /r/.superlite/briefs/out.md", "/r/.superlite", "/r")` -> `[".superlite/briefs/ctx.md"]`
  e.g. `checkout_hint(["/o/a.md"], "/r/.superlite")` with `/o/.git` -> `"; /o/a.md lies in the git checkout /o: brief a worker there with sl fleet on --plan /o/.superlite, the brief under /o/.superlite/briefs/ and sl fleet spawn --plan /o/.superlite (#1472)"`; no git checkout -> `""`
**Review Focus:** file: `test_spawn_warns_on_a_missing_copy`, `test_silent_cases`; protocol: `test_refusal_names_the_other_checkout`
**Test code (contracts):** tests/scripts/test_fleet_spawn_brief_missing_1472.py with the `world` fixture and the `roots`, `_other`, `_brief` helpers of tests/scripts/test_fleet_brief_outside_1015.py.
- `test_spawn_warns_on_a_missing_copy`: research brief naming `<sd>/briefs/ctx.md` (absent) -> spawn exits 0, stderr holds `warning: the brief names <sd>/briefs/ctx.md, which does not exist under <sd>/briefs/: create the copy before the worker needs it, or drop the path (#1472)`.
- `test_relative_copy_warns`: `.superlite/briefs/ctx.md` in a project whose sd is `<project>/.superlite` -> the warning names `.superlite/briefs/ctx.md`.
- `test_silent_cases`: the `Output:` path, an existing copy, a path in a fenced block, on a `Do not touch:` line, a template `<sd>/briefs/<label>.md` and a path outside `briefs/` -> no warning.
- `test_brief_check_warns_and_passes`: `fleet brief check F --role research` with a missing copy -> the warning on stderr, `brief ok:` and exit 0.
- `test_refusal_names_the_other_checkout`: a second repository `other` (`other/.git` folder) holding `a.md`, an implementer brief naming it -> exit 2, stderr holds `lies in the git checkout {other}` and `sl fleet spawn --plan {other}/.superlite`.
- `test_refusal_without_checkout_is_unchanged`: `outside_error("brief", "/x", ["/a"], "/r/.superlite")` ends with `fenced code blocks are not checked (#1219)`.
- `test_main_checkout_gets_no_hint`: `checkout_hint` for a path in `main_checkout(project)` and in the project itself -> `""`.
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement, 4 run it plus test_fleet_brief_outside_1015.py, test_fleet_send_brief_outside_1024.py, test_brief_off_limits_1219.py, test_fleet_send_brief_rules_1363.py and test_docs_b285_tools.py: PASS
**Notes:** move `outside_paths`' fence and `OFF_LIMITS` filter into `_plain_text(text) -> str` used by both; `missing_copies` reads `_plain_text(findings.unquoted(text, Path(sd)))` minus lines `fleet_roles.OUTPUT_LABEL` matches; tokens: OUT_TOKEN's forms plus relative ones starting `./` or `.superlite/`, a token followed by `<`, `{`, `*` or `$` skipped, `rstrip("./")`; relative tokens join `project`; keep a token when `<sd>/briefs` (resolved) is among its resolved parents, it does not exist and it is not `output`; first-seen, deduplicated. `checkout_hint`: per path `local_path` against `state.project(sd)`, `state.git_root`, skip None, the project's own root and `main_checkout(project)`; group paths by root, one clause per root. `outside_error` appends `checkout_hint(paths, sd)` at its end. Print the warnings after the `brief_warnings` loop in spawn (pass `output`) and in `brief check`.

## Docs

### T6 docs · Complexity 1 · Est. context 25k
**Owns:** docs/fleet.md, docs/tools.md
**Components:** 1
**LOC owned:** 14
**Tests:** fast cmd=grep -q '#1471' docs/fleet.md && grep -q '#1472' docs/fleet.md && grep -q '#1471' docs/tools.md && grep -q '#1472' docs/tools.md
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min (1 component, about 14 LOC, fast tests)
**Covers:** Design
**Consumes:** none
**Produces:** none (docs)
**Review Focus:** none (docs)
**Steps:** 1 add the lines below, 2 run the cmd check: PASS
**Notes:** docs/fleet.md: after the bullet that starts `- A plan lead's generated brief ends its run` add `- \`fleet stop\` archives a done lead's run by the plan the lead built (its run's stable.json, pool.json or plan.md, else a taskgraph plan written in its worktree since the spawn, else the spawn plan) and then drops the ended lead's session file; a run kept open names \`sl orchestrator takeover --plan <lead run>, then sl orchestrator end --plan <lead run>\`. After a compaction in such a folder the text says it is this session's stopped lead and names the same two commands. \`fleet send Wn --text\` to a lead whose run ended starts with a line to reopen it (\`sl orchestrator set ai --plan .superlite\`), build through run_tests, commit_task and a review, then finish and end it again (#1471).` After the bullet that starts `- A plain \`fleet status\` (no \`--plan\`) in a worktree` add `- A plain \`fleet status\` also prints \`other fleet of this session: <run> has N live workers (W3 busy, ...); sl fleet status --plan <run>\` for each other fleet of the session that holds workers not stopped (#1471).` After the bullet that starts `- The #1015 check reads quoted text as text` add `- \`fleet spawn --brief\` and \`fleet brief check\` warn, without refusing, for each path the brief names under \`<run folder>/briefs/\` that does not exist (the \`Output:\` file excepted): \`warning: the brief names P, which does not exist under <sd>/briefs/: ...\`. A refusal whose paths lie in another git checkout ends with how to brief a worker there: \`sl fleet on --plan <checkout>/.superlite\`, the brief under its \`.superlite/briefs/\`, and \`sl fleet spawn --plan <checkout>/.superlite\` (#1472).` docs/tools.md: append at the end two lines, one per issue, each restating the matching docs/fleet.md text above in one paragraph that starts with the command name in backticks.

## Review Focus

- leads (state): which plan an archive takes; the dead lead's session file after the archive; no archive while the lead's session runs.
- compaction and status (state): only this session's fleets are read; another session's fleet and the run's own fleet are never named.
- send (protocol): the reopen line only for a lead whose run ended after its spawn; a failing lookup never blocks a send.
- spawn brief (file, protocol): warnings never change the exit code; the #1015 text stays a prefix of every refusal.
**Probe entry:** none (library code under `sl fleet` and the compaction hook; the cases are the named tests above)

## Self-review

Each Design paragraph maps to a task (part 1: T1, compaction: T2, part 3: T3, part 2: T4, #1472: T5, docs: T6); T3 and T5 share fleet.py, so T5 waits for T3 (hard edge); no placeholders.
