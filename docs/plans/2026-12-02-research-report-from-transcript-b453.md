# B453: fleet wait reads a research worker's report from its transcript (#1444)

**Goal:** a worker spawned into one run folder and waited on from another folder that shares the fleet (a backlog main's session folder) is read from its transcript, not the screen; a screen report says why on its wait line.
**Architecture:** fleet_io.py only: a new `stop_dir(w)` (record `state_dir`, else the run its launch env names) feeds `latest_stop` and `report_dir`; a new `session_transcript(w)` finds a local worker's transcript from its record when no stop record names one; a new `turn_report(sd, wid, w)` returns `(text, why)` and the done/idle screen fallback prints ` (screen) (<why>)` and stores `screen_why`. docs/tools.md gets one appended line.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1444.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/fleet_io.py, docs/tools.md (append-only: add one line at the end, never rewrite, reorder or delete a line), tests/scripts/test_fleet_research_transcript_1444.py (new), tests/scripts/test_fleet_io_roles.py (one assertion, see T1). Never edit fleet.py, fleet_lead.py, backlog_*.py, docs/fleet.md, skills/subagent-driven-development/fleet.md or any other file: other batches hold them.
- Keep every existing signature: `latest_stop(sd, wid, after_ms, stops=None)`, `report_dir(sd, w)`, `_turn_report(sd, wid, w)` (returns the text only; tests monkeypatch `latest_stop`), `_finish(...)` and `_result(...)` gain only keyword arguments with a default.
- The ` (screen)` token stays on a screen report's line exactly as now; the reason follows it as ` (<why>)`.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b453-research-report-from-transcript/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Cause (research R1, confirmed on main's live fleet): `fleet spawn` saves a local worker's record without `state_dir` (fleet.py, held by B439), and its launch env carries `SUPERLITE_STATE_DIR=<spawn run>`, where hooks/capture-worker-stop writes the stop record and transcript path. `latest_stop` reads `state_dir`, else the waiting folder `sd`; `report_dir` the same. A main that spawns with `--plan <checkout>/.superlite` and waits from its session folder (`<superlite home>/sessions/<sid>.d/.superlite`, same fleet file through a symlink) finds no stop record, `_turn_report` finds no transcript, and the screen is saved (W49: `triage-r3.json` in the session folder, source screen, valid false).

Fix:
1. `stop_dir(w) -> Path | None`: `w["state_dir"]` when set, else `run_of(w)` (launch env `SUPERLITE_FLEET_PARENT_DIR`, else `SUPERLITE_STATE_DIR`, the folders the stop hook writes to) when it is a folder, else None.
2. `latest_stop`: `own = stop_dir(worker)`; when `own` differs from `sd`, the newest matching record of `_stops(own)`; when it has none, the newest matching record of the waiting run's list (`stops`, else `_stops(sd)`). Same folder or no `own`: unchanged.
3. `report_dir`: `sdir = w.get("state_dir") or run_of(w)`; the rest unchanged, so the report lands where spawn's `report:` line said (#986).
4. `session_transcript(w) -> Path | None`: None for a record with `machine` or without `session`; else `<CLAUDE_CONFIG_DIR of launch env, else Path.home() / ".claude">/projects/<project_dir(launch cwd, else w["worktree"])>/<session>.jsonl` when it is a file; a folder name over 200 characters also matches the first `projects/` folder whose name starts with its first 200 characters and holds the file; else None.
5. `turn_report(sd, wid, w) -> (text, why)`: as `_turn_report` today, but the transcript is the stop record's `transcript` when that file exists, else `session_transcript(w)`; `why` is `""` with a text, else exactly one of `transcript on <machine>`, `no transcript found`, `transcript turn predates the send`, `transcript turn holds no status`. `_turn_report` returns `turn_report(...)[0]`.
6. The wait loop's done/idle branch calls `turn_report` and passes `why` to both screen `_finish` calls; `_finish(..., why=None)` prints ` (screen) (<why>)` (no second part when `why` is empty); `_result(..., why=None)` adds `"screen_why": why` to the json of a screen report with a reason.
7. Module docstring: the `state_dir` report line and the transcript-first line name the launch env run, the session transcript and the reason suffix.

Ruling: the reason follows ` (screen)` as ` (<why>)` instead of replacing it (because five tests and skills/subagent-driven-development/fleet.md pin ` (screen)`; only test_fleet_io_roles.py's `endswith("(screen)")` changes) (lead's ruling).
Ruling: `latest_stop` falls back to the waiting run's records when the worker's own run holds none (because the stop hook ignores `SUPERLITE_STATE_DIR` while its cwd is in another project and writes to the cwd's run) (lead's ruling).
Ruling: no change to hooks/capture-worker-stop or fleet_state.py (because the hook already writes to the env's run; setting `state_dir` at spawn needs fleet.py, held by B439, and would not repair existing records) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  H["capture-worker-stop"] --> M["run A metrics.jsonl"]
  W["fleet wait from folder B"] --> L["latest_stop"]
  L --> SD["stop_dir: state_dir, else run_of(w)"]
  SD --> M
  L --> TR["turn_report: stop transcript, else session_transcript"]
  TR --> F["_finish: transcript, or screen plus why"]
  F --> R["report_dir: run A fleet/reports"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet_io.py: `stop_dir`, `session_transcript`, `turn_report`, the `latest_stop`, `report_dir`, `_finish`, `_result` and wait-loop changes, docstring lines (T1).
- tests/scripts/test_fleet_research_transcript_1444.py: the tests below (T1).
- tests/scripts/test_fleet_io_roles.py: `test_screen_fallback_takes_status_but_no_json` asserts `out.rstrip().endswith("(screen) (no transcript found)")` (T1).
- docs/tools.md: one appended line (T1).

## Task graph

```mermaid
flowchart LR
  T1[transcript from the worker's own run]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 transcript from the worker's own run :t1, 0, 376s
```

critical path: T1 (6.3 min) · peak width 1 · predicted build 6.3 min · predicted total ≈ 19.7 min

## Fleet io

**Probe entry:** none (fleet_io.wait needs Herdr; the tests drive it through the FakeHerdr world of tests/scripts/test_fleet_io.py)

### T1 transcript from the worker's own run · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_research_transcript_1444.py, tests/scripts/test_fleet_io_roles.py, docs/tools.md
**Components:** 2
**LOC owned:** 230
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 230 LOC, fast tests)
**Covers:** 1, 2, 3, 4
**Consumes:** fleet_io.run_of(w) -> Path | None (existing) · fleet_io.project_dir(path) -> str (existing) · fleet_io._stops(sd) -> list (existing)
**Produces:** fleet_io.stop_dir(w: dict) -> Path | None · fleet_io.session_transcript(w: dict) -> Path | None · fleet_io.turn_report(sd, wid: str, w: dict) -> tuple[str, str]
**Review Focus:** state (which folder is read), protocol (the wait line): `test_wait_from_a_session_folder_reads_the_run_stop_and_transcript`, `test_wait_without_any_stop_reads_the_session_transcript`, `test_screen_fallback_line_names_why`, `test_latest_stop_falls_back_to_the_waiting_run`, `test_report_dir_uses_the_launch_env_run`
**Test code (contracts):** tests/scripts/test_fleet_research_transcript_1444.py, reusing `world`, `FakeHerdr`, `rec`, `user`, `assistant` from tests/scripts/test_fleet_io.py and `put`/`stop` as in tests/scripts/test_fleet_io_state_dir_580.py. `A` = a run folder `tmp/checkout/.superlite`, `B` = a session folder `tmp/sessions/S.d/.superlite`; both hold `fleet.json` as a symlink to one file `tmp/fleets/S/fleet.json` (the session fleet). `REPORT` = an assistant text `Status: DONE_WITH_CONCERNS` plus a ```json block `{"status": "DONE_WITH_CONCERNS", "files": [], "tests": "", "findings": [], "summary": "s", "concerns": ["c1"]}`.
- `test_wait_from_a_session_folder_reads_the_run_stop_and_transcript`: W1 is role research, one_turn, sent and busy with label `R1` through `send_brief` on A, its record has no `state_dir` and launch env `SUPERLITE_STATE_DIR=<A>`; the transcript's newest user turn is after the send and its last assistant message is REPORT; A's metrics.jsonl holds W1's stop record naming it; the pane is `done`. `io.wait(B, ["W1"], 60000)` writes `A/fleet/reports/R1.json` with `source` "transcript", `valid` true, `concerns` ["c1"]; `B/fleet/reports/R1.json` does not exist; stdout holds `W1 R1 DONE_WITH_CONCERNS findings=0 concerns=1 <A/fleet/reports/R1.json>` and no `(screen)`.
- `test_latest_stop_reads_the_launch_env_run`: B's record W1 `{"launch": {"env": {"SUPERLITE_STATE_DIR": A}}}`, A holds W1 stop t=7, B holds t=3: `latest_stop(B, "W1", 0)["t"] == 7`, also with `stops=[]`.
- `test_latest_stop_falls_back_to_the_waiting_run`: the same record, A has no W1 stop, B holds t=3: `latest_stop(B, "W1", 0)["t"] == 3`; `latest_stop(B, "W1", 4) is None`.
- `test_latest_stop_state_dir_wins_over_env`: record `state_dir` S (t=9) and env A (t=7): 9.
- `test_lead_stop_reads_the_parent_dir`: env `SUPERLITE_FLEET_PARENT_DIR=P` (t=5) and `SUPERLITE_STATE_DIR=A` (t=7): 5.
- `test_report_dir_uses_the_launch_env_run`: `report_dir(B, {"launch": {"env": {"SUPERLITE_STATE_DIR": str(A)}}}) == A / "fleet" / "reports"`; with A removed: `B / "fleet" / "reports"`; with the env naming B: `B / "fleet" / "reports"`.
- `test_session_transcript_from_the_record`: `cfg/projects/<project_dir("/x/proj")>/S1.jsonl` exists: `session_transcript({"session": "S1", "launch": {"cwd": "/x/proj", "env": {"CLAUDE_CONFIG_DIR": str(cfg)}}})` is that path; the file missing: None; plus `"machine": "mxn"`: None; no `session`: None; a cwd whose folder name is 230 characters and a projects folder named by its first 200 characters plus `-x` holding `S1.jsonl`: that file.
- `test_wait_without_any_stop_reads_the_session_transcript`: as the first test but no stop record anywhere; the record has `session` S1, launch `cwd` and env `CLAUDE_CONFIG_DIR` locating the transcript; pane `idle`: the json's `source` is "transcript", `concerns` ["c1"], stdout has no `(screen)`.
- `test_screen_fallback_line_names_why`: research W1 on the plain world, no stop record, no `session`, screen `Status: DONE`, pane `idle`: the line ends `(screen) (no transcript found)` and the json holds `"screen_why": "no transcript found"`.
- `test_turn_report_reasons`: `turn_report(sd, "W1", {"machine": "mxn", ...})[1] == "transcript on mxn"`; a session transcript whose newest user turn began 60 s before `sent`: `"transcript turn predates the send"`; one after `sent` whose last text is `all done` (no status): `"transcript turn holds no status"`; REPORT after `sent`: `(<REPORT text>, "")`.
**Steps:** 1 failing tests, 2 run: FAIL (keep the summary line as `Red run:`), 3 implement, 4 run: PASS, then `run_tests --fast tests/scripts/test_fleet_io*.py tests/scripts/test_fleet_wait*.py tests/scripts/test_fleet_report*.py tests/scripts/test_fleet_research_transcript_1444.py --task T1`.
**Notes:** docs/tools.md appended line: "`fleet wait` (#1444): a worker record without `state_dir` (a local spawn) has its stop records and report in the run its launch env names (`SUPERLITE_FLEET_PARENT_DIR`, else `SUPERLITE_STATE_DIR`), so a wait from another folder that shares the fleet (a main's session folder) reads its transcript; with no stop record the transcript comes from the record's `session` (`<CLAUDE_CONFIG_DIR>/projects/<cwd folder>/<session>.jsonl`); a screen report's line ends ` (screen) (<why>)` (`no transcript found`, `transcript on <machine>`, `transcript turn predates the send`, `transcript turn holds no status`) and its json holds `screen_why`." The transcript's user record carries an ISO `timestamp` (`mx._ts` reads it); the world clock is epoch ms.

## Review Focus

- fleet_io (CLI library, state and protocol): the folder `latest_stop` and `report_dir` read for a record with `state_dir`, with only a launch env, with neither; the wait line of a screen report; a lead keeps its `SUPERLITE_FLEET_PARENT_DIR` stops and `own_stop` filter.

## Self-review

Spec 1-4 map to T1; one task, no edges; every name in Produces is defined by T1; the docs line waits for nothing outside T1.
