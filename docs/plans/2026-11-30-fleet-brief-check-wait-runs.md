# B376: `sl fleet brief check` runs spawn's brief checks; `fleet wait` waits on several runs (#1250, #1251)

**Goal:** `sl fleet brief check FILE [--role R] [--plan P] [--label L] [--machine M]` prints the refusal lines `fleet spawn --brief` would print for FILE and exits 2 when there are any, writing and spawning nothing (#1250); `sl fleet wait --plan A --plan B [--any|--wave]` waits on the busy workers of both runs in one call and prefixes each run's lines with its run folder (#1251).
**Architecture:** fleet.py gains `brief_problems` (spawn's brief refusal sequence as a list, no prints, no writes), used by spawn and by the new `brief check` subcommand, and routes a `wait` with several `--plan` without moving the session's fleet. fleet_io.py's `wait` becomes `wait_runs` over one or more run folders, each with its own per-worker state; `wait(sd, ...)` keeps its signature and output.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issues #1250 and #1251 (bodies quoted in Design).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/fleet_io.py, docs/tools.md, docs/fleet.md, new tests under tests/scripts/. Never edit fleet_roles.py, fleet_lead.py, backlog_brief.py, finish.py, findings.py, pt_review.py, run_tests.py, guard_*.py, release.py, SKILL.md, AGENTS.md or CLAUDE.md (other batches own them).
- Every existing error line keeps its text byte for byte: `fleet spawn --brief` refusals (tests/scripts/test_fleet_brief_outside_1015.py, test_fleet_send_brief_outside_1024.py and the #1094 report-file tests pin them) and single-run `fleet wait` output (every tests/scripts/test_fleet_wait_*.py and test_fleet_io*.py stays green unchanged).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b376-fleet-brief-check-wait-any/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

#1250: "`fleet spawn` and `fleet send` refuse a brief that names an outside path ... or the worker's own report path (`fleet_io.brief_refusal`), but only at spawn time. ... Expected: `sl fleet brief check FILE [--role R] [--plan P]` prints the same refusal lines and exits non-zero when there are any, and writes or spawns nothing. Suggested fix: add a `brief` subcommand to fleet.py that calls `brief_refusal` with the role and plan that spawn would use."
#1251: "`fleet wait` reads the workers of one run only. When main leads two leads in two repositories, it needs one wait that returns at the first report from either. ... Expected: one call returns at the first report from the workers of several runs, for example `sl fleet wait --any --plan A --plan B`. Suggested fix: accept a repeated `--plan`, merge the pending workers of those runs, and prefix each result line with its run."

Ruling: one helper `fleet.brief_problems` holds spawn's brief refusal sequence (missing file, writer Output: line, #1015 `fio.brief_refusal` with the plan's Global constraints and the research-local rule, #1094 `report_refusal`); spawn prints its first line, `brief check` prints all of them, so the two cannot drift (B282's follow-up) (lead's ruling).
Ruling: `brief check` prints every refusal line that applies, in spawn's order, on stderr, exit 2; a missing file is the only line then. A passing brief prints `brief ok: <resolved file> (role R)` on stdout, exit 0. It takes `--label` (the report-file check's id, default the file's stem) and `--machine` (a research worker with `--machine` other than `local` keeps the #1015 path check) as spawn does; it runs with the fleet off, never calls `add_constraints`, `_follow` or herdr (lead's ruling).
Ruling: `brief check` prints no `placement:` note: that note is spawn's placement, not a refusal (lead's ruling).
Ruling: several distinct `--plan` runs on `fleet wait`: one shared herdr `agent_states()` per poll, per-run worker state (worker ids repeat across runs, B165); each line a run's step prints starts `<run>: ` (`<run>` = the resolved run folder), BUSY and TIMEOUT name `<run>:<wid>` and `(reported: <run>:<id> <report>)`; `tests:<path>` and `tests <path> ...` lines stay unprefixed. One `--plan` (or two naming the same folder) prints exactly what it prints today (lead's ruling).
Ruling: worker ids with several runs exit 2 (`error: worker ids need one --plan: ids repeat across runs (#1251)`); `--any`, `--wave` and `--tests` work with several runs (lead's ruling).
Ruling: fleet.py validates every `--plan` of a `wait` (the same `error: --plan P: ...` lines) and does not move the session's fleet (`_follow`) when a `wait` names more than one; `--timeout 0` stays a background-only wait: a foreground `--any` wait over both runs replaces the two background waits of #1251 (lead's ruling).
Ruling: docs/tools.md and docs/fleet.md (no open batch lists them) say "one call covers one run's state dir"; T3 rewrites that and adds a `fleet brief check` row; skills/subagent-driven-development/fleet.md stays unchanged (skill text would add the headless layer; fleet.py's docstring and docs/tools.md name the command) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  CLI["sl fleet ..."] --> FM["fleet.main"]
  FM -->|"brief check"| BC["brief check: print lines, exit 0 or 2"]
  FM -->|"spawn --brief"| SP["spawn: first line, exit 2"]
  BC --> BP["fleet.brief_problems"]
  SP --> BP
  BP --> BR["fleet_io.brief_refusal"]
  BP --> RR["fleet.report_refusal"]
  FM -->|"wait --plan A --plan B"| IO["fleet_io.main"]
  IO --> WR["fleet_io.wait_runs(sds)"]
  W1["fleet_io.wait(sd)"] --> WR
```

## File structure

- skills/subagent-driven-development/scripts/fleet.py: `brief_problems`, `brief check` subcommand, multi-`--plan` wait routing, docstring (T1).
- tests/scripts/test_fleet_brief_check_1250.py: T1's tests.
- skills/subagent-driven-development/scripts/fleet_io.py: `wait_runs`, `wait` as its one-run case, `main`'s repeatable wait `--plan`, docstring (T2).
- tests/scripts/test_fleet_wait_runs_1251.py: T2's tests.
- docs/tools.md, docs/fleet.md, tests/scripts/test_docs_b376_fleet.py: T3.

## Task graph

```mermaid
flowchart LR
  T1[brief check and wait routing]
  T2[wait over several runs]
  T3[docs for brief check and multi-run wait]
  %% taskgraph
  T1 -->|hard| T3
  T2 -->|hard| T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 wait over several runs :t2, 0, 266s
  T3 docs for brief check and multi-run wa :t3, 266, 175s
  section lane 2
  T1 brief check and wait routing :t1, 0, 258s
```

critical path: T2 → T3 (7.4 min) · peak width 2 · predicted build 7.4 min · predicted total ≈ 13.9 min

## fleet.py

**Probe entry:** `sl fleet brief check <file> --plan .superlite` on a brief naming an existing file outside the project and on a clean brief.

### T1 brief check and wait routing · Complexity 4 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_fleet_brief_check_1250.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (2 components, about 170 LOC, fast tests)
**Consumes:** none
**Produces:** fleet.brief_problems(sd: Path, brief: str, role: str = "implementer", plan_arg: str | None = None, label: str = "", machine: str | None = None) -> list[str]
  e.g. fleet.brief_problems(sd, "<sd>/briefs/ok.md") -> []
  e.g. fleet.brief_problems(sd, "<sd>/briefs/missing.md") -> ["error: brief not found: <sd>/briefs/missing.md"]
  e.g. fleet.brief_problems(sd, "<tmp outside>/b.md", "research") -> ["error: brief <tmp outside>/b.md is outside the project, the run folder and the plugin skills folder; a worker cannot read it: move it into <sd>/briefs/ (#1015)"]
**Review Focus:** `test_check_matches_spawn_lines`: for each refusing brief the check's stderr equals spawn's stderr for the same brief, role and label; `test_check_writes_nothing`: brief bytes, fleet.json and every file under sd unchanged, no herdr call; `test_wait_two_plans_no_follow`: `_follow` not called, argv delegated unchanged
**Test code (contracts):** in tests/scripts/test_fleet_brief_check_1250.py, with the `world` fixture and FakeHerdr of tests/scripts/test_fleet.py and the brief helpers of tests/scripts/test_fleet_brief_outside_1015.py (lines 68-87 show a spawn refused before any pane); `run(argv)` = `fleet.main(argv)` plus capsys.
- `test_check_passes_clean_brief`: brief `<sd>/briefs/ok.md` holding `Do the task.`; `["brief", "check", str(p), "--plan", str(sd)]` -> 0, stdout `brief ok: <p resolved> (role implementer)\n`, stderr empty, `world.fh.calls` unchanged.
- `test_check_missing_brief`: -> 2, stderr exactly `error: brief not found: <resolved>\n`.
- `test_check_matches_spawn_lines`: three briefs, each run through `brief check` and through `spawn --brief` with fleet on (same `--role`, `--label`): (a) a brief file under `tmp_path / "outside"`, (b) a brief in `<sd>/briefs/` naming an existing `tmp_path / "outside" / "x.txt"`, (c) a brief naming `<sd>/fleet/reports/R7.md` with `--label R7`: check exit 2, stderr equals spawn's stderr; spawn made no pane.
- `test_check_prints_every_line`: a brief in `<sd>/briefs/` naming both the outside x.txt and `<sd>/fleet/reports/R7.md`, `--label R7` -> 2, stderr has two lines: the #1015 named-path line, then the #1094 line.
- `test_check_label_defaults_to_stem`: brief `<sd>/briefs/R8.md` naming `<sd>/fleet/reports/R8.json`, no `--label` -> 2 with the #1094 line.
- `test_check_research_local`: brief naming the outside x.txt, `--role research` -> 0; `--role research --machine mxn` -> 2 with the #1015 named-path line.
- `test_check_lead_not_checked`: brief under `tmp_path / "outside"` naming x.txt, `--role lead` -> 0.
- `test_check_writer_needs_output_line`: `--role writer`, brief in `<sd>/briefs/` without an `Output:` line -> 2, stderr `error: writer brief <resolved> names no Output: <file> line`.
- `test_check_unknown_role`: `--role bogus` -> 2, stderr line starts `error: unknown role bogus; use implementer`.
- `test_check_fleet_off`: no `fleet on` in the world; the (b) brief -> 2 with the same line.
- `test_check_writes_nothing`: a plan with a `## Global constraints` section in the run (as test_fleet_brief_outside_1015.py's plan-constraints case builds it, if it has one; else `<sd>/plan.md`) and a clean brief: after `brief check` the brief's bytes, fleet.json's bytes and the sorted list of files under sd are unchanged.
- `test_wait_two_plans_no_follow`: a second run folder `sd2`; monkeypatch `fleet._follow` and `fleet_io.main` to record calls (fleet_io.main returns 0); `fleet.main(["wait", "--any", "--plan", str(sd), "--plan", str(sd2)])` -> 0, `_follow` not called, fleet_io.main got the argv unchanged. `["wait", "--plan", str(sd)]` -> `_follow` called once.
- `test_wait_bad_second_plan`: `["wait", "--plan", str(sd), "--plan", str(tmp_path / "nope" / ".superlite")]` -> 2, stderr holds `error: --plan <that path>: `, fleet_io.main not called.
- Existing tests stay green unchanged: tests/scripts/test_fleet_brief_outside_1015.py, test_fleet_send_brief_outside_1024.py, test_fleet.py and every test that greps `report_refusal` or `writer_output`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_fleet_brief_check_1250.py --task T1`), 3 implement as Notes say, 4 run: PASS, then also `tests/scripts/test_fleet_brief_outside_1015.py tests/scripts/test_fleet_send_brief_outside_1024.py tests/scripts/test_fleet.py --task T1`: PASS.
**Notes:**
- `brief_problems`: missing file -> `[f"error: brief not found: {Path(brief).resolve()}"]` and stop. Writer: `writer_output(brief, state.project(sd), sd)` ValueError -> `f"error: {e}"`. Role other than lead: `plan = orchestrator.plan_file(sd, plan_arg)` (None on any exception), `local = role == "research" and machine in (None, "local")`, `fio.brief_refusal(sd, brief, role, plan=plan, local=local)`, then `report_refusal(sd, brief, label or Path(brief).stem, state.project(sd))`. Each non-None line appended in that order.
- spawn: its writer-output, brief-not-found, brief_refusal and report_refusal refusals come from `brief_problems(sd, a.brief, a.role, a.plan, a.label, a.machine)`: print the first on stderr, exit 2, at the point the writer-output check stands today (after the `--role writer needs --brief` check). Keep computing `output` with `writer_output` (it passed) and the #1158 research pin (`fio.brief_reads`, `placement:` note) after the helper passed. Every spawn line and exit code stays as it is.
- `brief` subcommand: dispatched in `main` after the `--plan` validation block and before `_follow` (so a missing run folder is refused as for spawn and the fleet never moves); its own `argparse.ArgumentParser(prog="fleet.py brief")` with `action` (choices `check`), `file`, `--role` (default implementer), `--plan`, `--label` (default ""), `--machine`. A role outside `fleet_roles.ROLES` and not `lead` -> stderr `error: <fleet_roles' unknown-role ValueError text>`, exit 2. `sd = _sd(a)`. Also add `brief` to the help-only subparser list and a docstring usage line: `fleet.py brief check FILE [--role R] [--plan P] [--label L] [--machine M]    (spawn's brief checks without a spawn: refusal lines on stderr, exit 2; writes nothing, #1250)`.
- wait routing: a helper `_plan_args(argv) -> list[str]` (every `--plan P` / `--plan=P` value, in order). For `argv[0] == "wait"` validate each value with the existing `_plan_problem` and no-run-state checks (same lines, naming that value); skip `_follow` when the wait names two or more `--plan` values; otherwise unchanged. Docstring `send | keys | wait` line gains `(wait takes --plan once per run, #1251)`.

## fleet_io.py

**Probe entry:** `sl fleet wait --any --timeout 5000 --plan A --plan B` with one busy worker in each run.

### T2 wait over several runs · Complexity 5 (O-1) · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_wait_runs_1251.py
**Components:** 2
**LOC owned:** 200
**Tests:** fast
**Model:** sonnet
**Est. time:** 5 min (2 components, about 200 LOC, fast tests)
**Consumes:** none
**Produces:** fleet_io.wait_runs(sds: list, ids: list | None, timeout_ms: int, poll_s: float = 2.0, clock=None, any_: bool = False, wave: bool = False, tests: list | None = None) -> list[dict]
  e.g. fleet_io.wait_runs([sd], None, 540000) -> the same list `fleet_io.wait(sd, None, 540000)` returns, same stdout
  e.g. fleet_io.wait_runs([A, B], None, 540000, any_=True) with B's W1 reported DONE and A's W1 busy -> [{"id": "W1", "task": "T1", "status": "DONE", ..., "run": "<B>"}]; stdout `<B>: W1 T1 DONE findings=0 <B>/fleet/reports/T1.json` then `BUSY <A>:W1 (reported: <B>:W1 <B>/fleet/reports/T1.json)`
**Review Focus:** `test_two_runs_same_wid_kept_apart`: W1 of A and W1 of B each collected once, each report in its own run's `fleet/reports/`; `test_single_run_unchanged`: no prefix, no `run` key; a HerdrError or exception inside one run's step still prints that run's captured lines with the prefix (try/finally)
**Test code (contracts):** in tests/scripts/test_fleet_wait_runs_1251.py, with the FakeHerdr and `world` pattern of tests/scripts/test_fleet_io.py:13-51 (scripted `agent_states`, monkeypatched `io.hc`, `now_ms`, `sleep`) and the stop-record setup of tests/scripts/test_fleet_wait_wave_683.py; a helper builds a second run folder with its own fleet.json holding a busy `W1` (task T1) and, where a test says so, a DONE stop record. `A`, `B` = the two resolved run folders.
- `test_single_run_unchanged`: one run, W1 reports DONE: `wait_runs([A], None, 540000)` prints exactly what `wait(A, None, 540000)` prints for the same world (`W1 T1 DONE findings=0 <A>/fleet/reports/T1.json`), result has no `run` key.
- `test_two_runs_any_returns_first`: A's W1 busy without a stop, B's W1 reported DONE: `wait_runs([A, B], None, 540000, any_=True)` stdout lines == [`<B>: W1 T1 DONE findings=0 <B>/fleet/reports/T1.json`, `BUSY <A>:W1 (reported: <B>:W1 <B>/fleet/reports/T1.json)`]; one result, `run == str(B)`; A's W1 still busy.
- `test_two_runs_same_wid_kept_apart`: both W1 report DONE: two result lines, one per prefix; `<A>/fleet/reports/T1.json` and `<B>/fleet/reports/T1.json` both written; each run's W1 collected (not busy) and no `already collected` line.
- `test_two_runs_timeout_lists_both`: neither reports, `timeout_ms=4000`, fake clock: last line `TIMEOUT <A>:W1 <B>:W1`.
- `test_two_runs_wave_failure_ends`: B's W1 reports BLOCKED, A's W1 busy, `wave=True`: lines end with `BUSY <A>:W1 (reported: <B>:W1 <B report>)`.
- `test_duplicate_run_is_one_run`: `wait_runs([A, A], ...)` prints what `wait(A, ...)` prints (no prefix).
- `test_main_repeat_plan`: monkeypatch `fleet_io.wait_runs` to record; `fleet_io.main(["wait", "--any", "--timeout", "1000", "--plan", str(A), "--plan", str(B)])` -> 0, called once with sds resolving to [A, B], ids None, `any_` True.
- `test_main_ids_need_one_plan`: `fleet_io.main(["wait", "--plan", str(A), "--plan", str(B), "W1"])` -> 2, stderr `error: worker ids need one --plan: ids repeat across runs (#1251)\n`, wait_runs not called.
- `test_main_one_plan_unchanged`: `["wait", "--plan", str(A), "W1"]` calls `wait_runs([A], ["W1"], ...)`.
- Existing tests stay green unchanged: every tests/scripts/test_fleet_wait_*.py, test_fleet_io*.py, test_fleet_waits_909.py, tests/regression/test_fleet_roles_review_b.py.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_fleet_wait_runs_1251.py --task T2`), 3 implement as Notes say, 4 run: PASS, then also `tests/scripts/test_fleet_io.py tests/scripts/test_fleet_wait_wave_683.py tests/scripts/test_fleet_wait_once_578.py tests/scripts/test_fleet_wait_bg_1180.py tests/scripts/test_fleet_wait_brief_paths_1220.py tests/scripts/test_fleet_waits_909.py --task T2`: PASS.
**Notes:**
- Move the per-run loop state of today's `wait` (`pending`, `changed`, `seen`, `kinds`, `skipped`, `held`, `probed`, `idle_bg`) into one small per-run object; its poll step holds today's inner `for wid in list(pending)` body unchanged (bind the containers to locals at the top so the body reads as now), plus the per-run `_remote().states(sd)` merge and `_stops(sd)` read. `hc.agent_states()` is called once per poll for all runs.
- `wait_runs`: dedupe `sds` by `Path(sd).resolve()`, keep order; one run left -> no capture, no prefix, no `run` key (today's output byte for byte). Several: `ids` must be None (ValueError otherwise); each run step runs under `contextlib.redirect_stdout(buf)` and, in a `finally`, prints each captured line as `f"{run}: {line}"`; each result appended by that run gets `"run": str(run)`. The `--tests` loop, BUSY/`any_`/`wave` ends and TIMEOUT stay at the call level; `rest` = `f"{run}:{wid}"` per pending worker in run order, then `tests:<path>`; `_reported` names `f"{run}:{id}"` for a run's result. After TIMEOUT, `_lead_lines(sd, pending)` runs per run, its lines prefixed.
- `wait(sd, ids, timeout_ms, poll_s=2.0, clock=None, any_=False, wave=False, tests=None)` = `wait_runs([sd], ...)`; in-process callers (fleet.py, backlog.py) are unchanged.
- `main`: the wait parser's `--plan` gets `action="append"`; for `wait`, `sds = [state.resolve(p) for p in a.plan] or [state.resolve()]`; two or more distinct resolved runs with ids -> the error line above, exit 2; then `wait_runs(sds, a.ids or None, t_ms, a.poll, any_=a.any, wave=a.wave, tests=a.tests)`. `send` and `keys` keep their single `--plan`.
- Docstring: the wait usage line gains `[--plan P ...]`, plus one line: `Several --plan runs (#1251): one call waits on each run's busy workers; each line a run prints starts "<run folder>: ", BUSY and TIMEOUT name <run folder>:Wn; worker ids need one --plan.`

## docs

**Probe entry:** none (docs only; T3's test reads the files).

### T3 docs for brief check and multi-run wait · Complexity 1 (O-1) · Est. context 25k
**Owns:** docs/tools.md, docs/fleet.md, tests/scripts/test_docs_b376_fleet.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 30 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** `test_tools_brief_check_row`: the new row sits right after the `fleet` brief checks row; `test_no_one_run_only_claim`: neither doc still says a wait covers only one run
**Test code (contracts):** in tests/scripts/test_docs_b376_fleet.py, reading the files from the repo root (`Path(__file__).resolve().parents[2]`).
- `test_tools_brief_check_row`: docs/tools.md has exactly one line starting ``| `fleet brief check` (#1250) |``, directly after the line starting ``| `fleet` brief checks (#1089``; it holds `brief ok:`, `exit 2` and `writes nothing`.
- `test_tools_wait_runs_line`: docs/tools.md has a line starting `` `fleet wait --timeout 0` waits without a limit; `` that holds `` `fleet wait --plan A --plan B` `` and `#1251`.
- `test_fleet_md_wait_runs`: docs/fleet.md's line starting ``- `fleet wait [--timeout 540000] [W1 ...]` `` holds ``(`--plan A --plan B`, #1251)``.
- `test_no_one_run_only_claim`: docs/tools.md does not hold `one call covers one run's state dir (see`; docs/fleet.md does not hold `one call covers one run's state dir because`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_docs_b376_fleet.py --task T3`), 3 edit the docs as Notes say, 4 run: PASS, then also `tests/scripts/test_docs_607_tools_fleet.py tests/scripts/test_docs_b285_fleet.py tests/scripts/test_docs_b273_fleet.py --task T3`: PASS.
**Notes:**
- docs/tools.md, insert right after the line starting ``| `fleet` brief checks (#1089``: ``| `fleet brief check` (#1250) | `sl fleet brief check FILE [--role R] [--plan P] [--label L] [--machine M]` runs the checks `fleet spawn --brief` runs on FILE (brief not found, a writer's `Output:` line, the #1015 location and named-path checks with the plan's Global constraints, the #1094 own-report-file check for L or FILE's stem; a lead is not checked; a research worker on this machine may name outside paths) and prints every refusal line spawn would print on stderr, exit 2; a passing brief prints `brief ok: <file> (role R)`, exit 0. It writes nothing, moves no fleet, spawns no worker and runs with the fleet off. |``
- docs/tools.md: replace the line `` `fleet wait --timeout 0` waits without a limit; one call covers one run's state dir (see [fleet.md](fleet.md)). `` with `` `fleet wait --timeout 0` waits without a limit; `fleet wait --plan A --plan B` waits on the busy workers of several runs in one call (#1251): each line a run prints starts `<run folder>: `, BUSY and TIMEOUT name `<run folder>:Wn`, and worker ids need one `--plan` (see [fleet.md](fleet.md)). ``
- docs/fleet.md, in the line starting ``- `fleet wait [--timeout 540000] [W1 ...]` ``: replace `one call covers one run's state dir because worker ids repeat across worktrees and reports are claimed per fleet.json` with ``one call covers one run's state dir unless it names several (`--plan A --plan B`, #1251): worker ids repeat across worktrees and reports are claimed per fleet.json, so each run's lines start `<run folder>: `, BUSY and TIMEOUT name `<run folder>:Wn`, and worker ids need one `--plan` ``. Nothing else in either file changes.

## Review Focus

- fleet.py (CLI): categories regression, error-path. Cases: T1's Review Focus; spawn's refusal lines and exit codes byte-identical; `brief check` never writes (no `add_constraints`, no `_follow`, no fleet.json write).
- fleet_io.py (CLI, poll loop): categories regression, state, concurrency. Cases: T2's Review Focus; per-run state never shared by worker id; single-run output and the in-process `wait(sd, ...)` callers unchanged; `--any` returns at the first result of any run; TIMEOUT measured over the whole call.
- docs: category regression. Cases: T3's Review Focus.

## Self-review

Coverage: #1250's subcommand, same lines, non-zero exit and no writes are T1; #1251's repeated `--plan`, merged pending, first-report return and run prefix are T2, its fleet.py routing T1; the stale one-run doc lines are T3. No placeholders. Edges only T1, T2 -> T3 (docs wait for the code). Measurable fields set.
