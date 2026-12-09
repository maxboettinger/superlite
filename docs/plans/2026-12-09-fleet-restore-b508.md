# B508: fleet restore re-arms the right waits for the right session, leaves a lead's ready workers to it, and catches panes Herdr resumed bare (#1569, #1584, #1587, #1603, #1620)

**Goal:** after a Herdr restart, `sl fleet restore` relaunches only what needs it (a lead's ready workers stay for the lead, a pane Herdr resumed without its recorded argv is relaunched), prints only the waits that apply (no wave wait for a main holding only leads, an explicit timeout unit) and names the session that runs them; `fleet wait` says why it has nothing to wait for and catches a bare-resumed worker; `sl backlog run` takes fleet ownership.
**Architecture:** fleet_waits.py gains a launch-argv drift check over the pane's process tree (D1); fleet_restore.py changes its re-arm lines (D2) and its per-worker restore (D3); fleet_io.py's `wait` prints why nothing is pending (D4) and ends on a drifted worker (D5); backlog_run.py moves owner_session to the session that runs `sl backlog run` (D6); docs follow (D7).
**Tech stack:** Python 3 stdlib; pytest via `sl run_tests`.
**Spec:** this document, sections D1 to D7 (issues #1569, #1584, #1587, #1603, #1620).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files: skills/subagent-driven-development/scripts/fleet_waits.py, fleet_restore.py, fleet_io.py, backlog_run.py, docs/fleet.md, docs/tools.md, skills/subagent-driven-development/fleet.md and the test files each task names. fleet.py and fleet_state.py are held by another batch: call their functions, never edit them.
- Standing note from main (copy into every brief): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b508-fleet-restore/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.
- Tests never call herdr or a live `ps`: swap the module hooks the tasks name (`fleet_restore._client`, `fleet_restore._drift`, `fleet_io._drift`, `fleet_waits._ps`, `herdr_client.call`) as tests/scripts/test_fleet_restore_577.py and test_fleet_waits_909.py do. Keep the file's `# O(...)` comment style on every new line; `uv run ruff check` and `uv run ty check` stay clean.
- Every existing test stays green; a pinned line a task changes is named in its report.

## Design

### Understanding

- #1569: `fleet wait --wave` picks busy records of the run (fleet_io.py `_Run.__init__`, :1676); leads are not skipped. A restored lead drops out when its record is not busy: restore's "skipped (its agent is working)" branch leaves a dead (stopped) record as it is, and `--wave` with nothing pending returns `[]` silently (:1882).
- #1584: fleet_restore `_run` adds the wave line when any record is busy (:297), a lead too, so a main holding only leads gets a wave wait that never ends; the line spells `--timeout 540000` without a unit, while a bare 1000 to 59999 is refused (parse_timeout, fleet_io.py:115).
- #1587: Herdr 0.9.5 has only the global `[session] resume_agents_on_restore` switch (herdr.dev/docs/session-state; `herdr agent start --help` has no opt-out). It resumes a pane as `claude --resume <id>`, without the recorded argv or CLAUDE_CONFIG_DIR, and keeps the agent name, so `fleet wait` sees a listed, live agent that never reports.
- #1603: only `sl fleet on` writes owner_session (fleet_state.set_on); `sl backlog run` never does.
- #1620: restore relaunches every ready worker of a lead's fleet (`_targets`, :270), each a full Claude start the lead may never use.

### D1 Launch drift (fleet_waits.py)

A pane runs its recorded launch when every flag name of the record's argv (a word starting with `--`, the part before `=`, without `--resume` and a bare `--`) is a flag name of the live `claude` process below the pane's shell. Argv alone catches a bare resume; CLAUDE_CONFIG_DIR is not read.

### D2 Re-arm lines (fleet_restore.py)

1. The wave line is added only when a busy record of the fleet is not a lead; `re-arm: <sl> backlog run` stays whenever leads were restored.
2. The wave line reads `--timeout 540s` (WAIT_MS becomes `WAIT = "540s"`).
3. At the top level (prefix "") one `re-arm by:` line goes right before the first line that starts with `re-arm:`: `re-arm by: session <owner[:8]> in pane <pane>` (the Herdr agent whose session is fleet.json's owner_session), `re-arm by: session <owner[:8]> (no live Herdr pane holds it)`, or `re-arm by: the coordinator (fleet.json names no owner_session)`; when `state.session_id()` is set and differs from owner_session, the line ends `; this session is <sid[:8]>`. A lead's continue prompt gets no such line.

### D3 Per-worker restore (fleet_restore.py)

1. In a lead's fleet (prefix not empty) a ready worker (state ready, or stopped and dead with was ready; not a layer) is not relaunched: a live ready record goes through `fleet.mark_dead(sd, wid)`; the line is `<prefix><wid> left to its lead (ready when Herdr restarted; not relaunched)`. The lead's continue prompt gains, after its re-arm lines and before LEAD_TAIL, `Not relaunched (ready when Herdr restarted): W3, W5. A fleet send to one exits 2 and names its fleet spawn line; spawn a fresh worker when a task needs one.` Main's own ready workers are relaunched as today.
2. When `_find` returns an agent with a pane and `_drift(pane, launch["argv"])` is a non-empty list, the "working" skip does not apply: the worker is relaunched by the usual path (new pane off the old, old closed, recorded argv with `--resume`), and the restored line gains ` (Herdr resumed it without its launch argv: missing --agent, --model)` right after its state word.
3. A dead record (stopped, dead) whose agent is working without drift gets its record back: state was, task (busy only), pane_id and session of the live agent, dead and was removed, an implementer back in the pool; the line is `<who> skipped (its agent is working in pane <P>; record back to <was>)`.

### D4 Nothing to wait for (fleet_io.py)

`fleet wait` without worker ids, `--tests` and `--pid`, whose runs have no pending worker, prints for each run `nothing to wait for in <sd>: no busy worker of this run`, then one line per record of that run that explains it: a dead record (stopped, dead) that was busy, `<wid> is dead (was busy with <last_task>): sl fleet restore --plan <sd> relaunches it`; a busy record of another run, `<wid> is busy in run <dir>: wait with --plan <dir>`. Exit 0, as today. With several `--plan` runs each line starts `<run folder>: `.

### D5 A bare-resumed worker ends the wait (fleet_io.py)

Once per wait call, a pending local Herdr worker that is listed, has no stop record for its current send, a pane_id and a launch argv is checked with `_drift`. A non-empty list prints `<wid> <task> RESUMED (Herdr resumed its session without its launch argv: missing --agent, --model); run sl fleet restore --plan <sd>` and ends it with result `{"id", "task", "status": "RESUMED", "report": "", "source": "herdr", "findings": 0}`; the record stays busy, so `fleet restore` relaunches it (D3.2). RESUMED is outside WAVE_OK, so `--wave` ends on it.

### D6 owner_session follows `sl backlog run` (backlog_run.py)

At the start of `cmd_run`, `take_fleet(sd)` moves owner_session and owner_pid of the run's fleet.json to this session when the fleet is on, `state.session_id()` is set and differs, and this session holds no other fleet (`fs.session_fleet(sid)` is None or the same folder). It writes them under `fs.locked(sd)` from `fs.owner()`, points the session at the fleet with `fs.remember(sd, sid)` and prints one stderr line.

### D7 Docs

docs/fleet.md (restore bullet :82, troubleshooting :196 and :205), docs/tools.md (`fleet` row :92, `fleet_io` row :98, the fleet_waits row) and skills/subagent-driven-development/fleet.md ("Herdr restart:" paragraph) describe D2 to D6.

Ruling: [scope] #1587 ships detection and relaunch, not the Herdr switch: Herdr 0.9.5 offers only the global `resume_agents_on_restore`, which also resumes the user's own panes, and changing it is global config a lead does not change (lead's ruling; cost if wrong: a follow-up turns it off).
Ruling: [scope] #1620 leaves only a lead's ready workers; main's ready workers and a busy worker whose turn ended with a report are relaunched as today, since the lead's re-armed wave wait collects that report from the busy record (lead's ruling).
Ruling: #1584's unit inconsistency is solved in restore's printed line (`540s`); parse_timeout keeps B421's rule, the bare 1000 to 59999 refusal (lead's ruling).
Ruling: #1603 names the owner on one `re-arm by:` line before the re-arm lines instead of inside each line, so every `re-arm:` line stays a command to copy and the pinned `re-arm:` texts hold (lead's ruling).
Ruling: fleet status (fleet.py, held by B485) does not run the drift check; `fleet wait` and `fleet restore` do, and a follow-up carries fleet status (lead's ruling).
LAYERS: unit, headless

## Main diagram

```mermaid
flowchart LR
  R["fleet restore: _run, _one"] --> D["fleet_waits.launch_drift"]
  W["fleet wait: _Run.step"] --> D
  D --> H["herdr pane process-info + ps"]
  R --> F["fleet.json records"]
  W --> F
  B["backlog run: take_fleet"] --> F
  R --> O["re-arm by: owner_session + Herdr agent list"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet_waits.py: `missing_flags`, `claude_args`, `launch_drift` (T1).
- skills/subagent-driven-development/scripts/fleet_restore.py: re-arm lines (T2), per-worker restore (T3).
- skills/subagent-driven-development/scripts/fleet_io.py: nothing-to-wait lines (T4), RESUMED (T5).
- skills/subagent-driven-development/scripts/backlog_run.py: `take_fleet` (T6).
- docs/fleet.md, docs/tools.md, skills/subagent-driven-development/fleet.md (T7).

## Task graph

```mermaid
flowchart LR
  T1[launch drift check]
  T2[restore re-arm lines]
  T4[wait says nothing to wait for]
  T6[backlog run takes the fleet]
  T3[restore per-worker rules]
  T5[wait ends on a bare resume]
  T7[docs]
  T8[drift needs a resume]
  T9[restore fix round]
  T10[wait fix round]
  T11[owner pointer repair]
  %% taskgraph
  T1 -->|hard| T3
  T2 -->|hard| T3
  T1 -->|hard| T5
  T4 -->|hard| T5
  T3 -->|hard| T7
  T5 -->|hard| T7
  T6 -->|hard| T7
  T1 -->|hard| T8
  T7 -->|hard| T9
  T5 -->|hard| T10
  T6 -->|hard| T11
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 restore re-arm lines :t2, 0, 859s
  T3 restore per-worker rules :t3, 859, 908s
  T7 docs :t7, 1767, 843s
  T9 restore fix round :t9, 2610, 902s
  section lane 2
  T1 launch drift check :t1, 0, 857s
  T5 wait ends on a bare resume :t5, 857, 857s
  T10 wait fix round :t10, 1713, 846s
  section lane 3
  T4 wait says nothing to wait for :t4, 0, 851s
  T8 drift needs a resume :t8, 857, 835s
  section lane 4
  T6 backlog run takes the fleet :t6, 0, 846s
  T11 owner pointer repair :t11, 846, 835s
```

critical path: T2 → T3 → T7 → T9 (58.5 min) · peak width 4 · predicted build 58.5 min · predicted total ≈ 85.3 min

## Fleet scripts (CLI)

### T1 launch drift check · Complexity 4 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet_waits.py, tests/scripts/test_fleet_launch_drift_1587.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Covers:** D1
**Consumes:** fleet_waits._ps() -> list[tuple[int, int, int, str]] (existing) · fleet_waits._base(args: str) -> str (existing) · herdr_client.call(args, timeout_ms, env) -> dict (existing)
**Produces:** fleet_waits.missing_flags(argv: Sequence[str], live: str) -> list[str] · fleet_waits.claude_args(root: int, procs: list[tuple[int, int, int, str]]) -> str | None · fleet_waits.launch_drift(pane_id: str, argv: Sequence[str], procs: list[tuple[int, int, int, str]] | None = None) -> list[str] | None
  e.g. missing_flags(["--agent", "superlite:researcher", "--model", "sonnet", "--strict-mcp-config", "--resume", "s0"], "claude --resume s1") -> ["--agent", "--model", "--strict-mcp-config"]
  e.g. missing_flags(["--agent", "x", "--model=sonnet"], "claude --agent x --model sonnet --resume s1") -> []
  e.g. launch_drift("w1:p2", ["--agent", "a", "--model", "m"], [(11, 10, 5, "claude --resume s1")]) with process-info shell_pid 10 -> ["--agent", "--model"]
**Review Focus:** encoding, protocol: `test_equals_forms_match`: recorded `--model sonnet` against live `--model=claude-sonnet-5-5` is no drift; `test_value_like_flag_word_ignored`: a recorded value word `Bash(git log *)` is no flag; `test_herdr_error_is_none`: `herdr_client.call` raising HerdrError("timeout", "x") gives None.
**Test code (contracts):** tests/scripts/test_fleet_launch_drift_1587.py, `fleet_waits.hc.call` and `fleet_waits._ps` swapped by monkeypatch.
- `test_missing_in_order`: the first e.g. above; each name once, in first-appearance order (`["--a", "x", "--a", "y"]` against `claude` gives `["--a"]`).
- `test_equals_forms_match`, `test_value_like_flag_word_ignored`: as Review Focus.
- `test_resume_and_double_dash_ignored`: `["--resume", "s", "--"]` against `claude` gives [].
- `test_claude_args_nearest`: claude_args(10, [(11, 10, 5, "claude --resume s1"), (12, 11, 5, "claude --x")]) == "claude --resume s1"; a path first word `/Users/u/.local/bin/claude --a` counts; `claude-helper --a` and `node claude` do not.
- `test_claude_args_none`: claude_args(10, [(11, 10, 5, "zsh -c sleep 1")]) is None; a claude process under another root is ignored.
- `test_drift_found`, `test_drift_clean` ([] for a live process holding every flag), `test_no_claude_is_none`, `test_no_flags_is_none` (argv [] gives None), `test_herdr_error_is_none`, `test_bad_shell_pid_is_none` (process_info shell_pid "x").
- `test_ps_called_once_when_procs_none`: with procs None, `_ps` runs once.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `launch_drift` reads `hc._pick(hc.call(["pane", "process-info", "--pane", pane_id]), "process_info")["shell_pid"]` as `bg_command` does and catches the same exceptions. `claude_args` walks breadth-first from root (reuse `_below`'s kids map shape); a tie at one level takes the lowest pid. Live flag names come from `live.split()`. Run `sl run_tests --fast tests/scripts/test_fleet_launch_drift_1587.py tests/scripts/test_fleet_waits_909.py tests/scripts/test_fleet_waits_bg_1366.py --task T1`.

### T2 restore re-arm lines · Complexity 4 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/fleet_restore.py, tests/scripts/test_fleet_restore_rearm_1584.py, tests/scripts/test_fleet_restore_577.py, tests/scripts/test_fleet_wait_wave_683.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Covers:** D2
**Consumes:** herdr_client.session_of(agent: object) -> str | None (existing) · state.session_id() -> str | None (existing) · fleet_io.parse_timeout(v) -> int (existing)
**Produces:** fleet_restore.WAIT: str · fleet_restore._owner_line(sd: Path, c: ModuleType) -> str
  e.g. _owner_line(sd, c) with owner_session "abcdef1234" and an agent {"pane_id": "w9:p1", "agent_session": {"value": "abcdef1234"}} -> "re-arm by: session abcdef12 in pane w9:p1"
**Review Focus:** state: `test_leads_only_no_wave`: main's fleet with one busy lead (continued) and no other busy record prints `re-arm: <SL> backlog run` and no line holding `fleet wait --wave`; `test_lead_prompt_has_no_owner_line`: the lead's continue prompt holds no `re-arm by:`.
**Test code (contracts):** tests/scripts/test_fleet_restore_rearm_1584.py on the fake client and fixtures of test_fleet_restore_577.py (import `fr`, `w`, `worker` as test_lead_phase_texts_732.py does).
- `test_leads_only_no_wave`, `test_lead_prompt_has_no_owner_line`: as Review Focus.
- `test_worker_and_lead_both`: a busy implementer and a busy lead give the wave line and the backlog run line.
- `test_wave_line_explicit_unit`: a busy implementer gives `re-arm: <SL> fleet wait --wave --timeout 540s --plan <sd>`, and `fleet_io.parse_timeout(fr.WAIT) == 540000`.
- `test_owner_in_pane`: the e.g. above, the line sits right before the first `re-arm:` line.
- `test_owner_no_live_pane`: no agent holds the session: `re-arm by: session abcdef12 (no live Herdr pane holds it)`.
- `test_owner_other_session`: SUPERLITE_SESSION_ID=99887766aa: the line ends `; this session is 99887766`.
- `test_owner_unknown`: no owner_session: `re-arm by: the coordinator (fleet.json names no owner_session)`.
- `test_no_owner_line_without_rearm`: only ready workers, no leads: no `re-arm by:` line.
- Pinned lines to update: test_fleet_restore_577.py:105 and :229 (`--timeout 540s`); test_fleet_wait_wave_683.py:144 (`fleet wait --wave --timeout {WAIT}`).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `_run` (near :296) decides the wave line from `fs.load(sd)["workers"]` (busy and role != "lead"). `restore()` inserts `_owner_line` when prefix is "" and some output line starts with `re-arm:`. `_owner_line` reads `fs.load(sd).get("owner_session")`, `_try(getattr(c, "all_agents", None))`. Run `sl run_tests --fast tests/scripts/test_fleet_restore_rearm_1584.py tests/scripts/test_fleet_restore_577.py tests/scripts/test_fleet_wait_wave_683.py tests/scripts/test_fleet_restore_contract_765.py tests/scripts/test_lead_phase_texts_732.py tests/scripts/test_fleet_restore_signed_out_880.py --task T2`.

### T4 wait says nothing to wait for · Complexity 3 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_wait_nothing_1569.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Covers:** D4
**Consumes:** fleet_io.of_run(sd, w) -> bool (existing) · fleet_io.run_of(w) -> Path | None (existing)
**Produces:** fleet_io.idle_lines(sd: str | Path) -> list[str]
  e.g. idle_lines(sd) with no workers -> [f"nothing to wait for in {sd}: no busy worker of this run"]
  e.g. idle_lines(sd) with W1 {"state": "stopped", "dead": True, "was": "busy", "last_task": "B12"} -> [f"nothing to wait for in {sd}: no busy worker of this run", f"W1 is dead (was busy with B12): sl fleet restore --plan {sd} relaunches it"]
  e.g. idle_lines(sd) with a busy W2 of this run -> []
**Review Focus:** protocol: `test_explicit_ids_unchanged`: `fleet wait W1` on a ready W1 prints no `nothing to wait for` line; `test_tests_flag_unchanged`: `--tests <summary>` with no busy worker prints no such line.
**Test code (contracts):** tests/scripts/test_fleet_wait_nothing_1569.py, calling `fleet_io.main(["wait", "--wave", "--timeout", "5s", "--plan", sd])` with capsys on a temp fleet.json (fixtures as test_fleet_wait_wave_683.py).
- `test_empty_run_says_why`: no workers: stdout is the first e.g. line, exit 0.
- `test_dead_lead_named`: the second e.g. (role lead).
- `test_busy_elsewhere_named`: a busy W2 whose launch.env SUPERLITE_STATE_DIR is another folder D: `W2 is busy in run D: wait with --plan D`.
- `test_pending_no_line`: the third e.g.; main waits as before.
- `test_two_runs_prefixed`: two `--plan` folders, both empty: each line starts `<run folder>: `.
- `test_explicit_ids_unchanged`, `test_tests_flag_unchanged`: as Review Focus.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `idle_lines` uses the selection of `_Run.__init__` (:1676) and returns [] when that is non-empty. main's `wait` branch (near :2010) prints the lines and returns 0 only when ids, tests and pids are all empty and every run's `idle_lines` is non-empty. Run `sl run_tests --fast tests/scripts/test_fleet_wait_nothing_1569.py tests/scripts/test_fleet_wait_wave_683.py tests/scripts/test_fleet_wait_nocap_673.py --task T4`.

### T6 backlog run takes the fleet · Complexity 3 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/backlog_run.py, tests/scripts/test_backlog_run_owner_1603.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Covers:** D6
**Consumes:** fleet_state.owner() -> dict (existing) · fleet_state.remember(sd, sid=None) -> Path | None (existing) · fleet_state.session_fleet(sid=None) -> Path | None (existing) · fleet_state.locked, load, save, is_on, path (existing)
**Produces:** backlog_run.take_fleet(sd: Path) -> str | None
  e.g. take_fleet(sd) with owner_session "aaaa1111zz" and SUPERLITE_SESSION_ID "bbbb2222zz" -> "fleet: owner_session moved from aaaa1111 to bbbb2222 (sl backlog run runs here)"
  e.g. take_fleet(sd) with owner_session equal to this session -> None
**Review Focus:** state: `test_other_fleet_kept`: a session whose pointer names another live fleet it owns gets None and fleet.json is unchanged; `test_no_session_none`: no session id: None, nothing written.
**Test code (contracts):** tests/scripts/test_backlog_run_owner_1603.py with a temp superlite home (as test_backlog_run_loop_673.py sets it) and temp run folder.
- `test_moves_owner`: the first e.g.; fleet.json then holds owner_session "bbbb2222zz", owner_pid from CLAUDE_PID 4242, and `fleet_state.session_fleet("bbbb2222zz")` is the fleet's folder.
- `test_same_session_none`: the second e.g.; file bytes unchanged.
- `test_fleet_off_none`, `test_no_session_none`, `test_other_fleet_kept`.
- `test_no_pid_drops_old_pid`: CLAUDE_PID unset: owner_pid is removed.
- `test_cmd_run_calls_it`: `cmd_run` prints the stderr line once (swap its loop out as test_backlog_run_loop_673.py does).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** call `take_fleet(root / ".superlite")` in `cmd_run` (:1547) right after the worker refusal; print a non-None result to stderr. Run `sl run_tests --fast tests/scripts/test_backlog_run_owner_1603.py tests/scripts/test_backlog_run_loop_673.py --task T6`.

**Probe entry:** none (restore, wait and backlog run need Herdr; every Review Focus case is a named test)

### T3 restore per-worker rules · Complexity 6 · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/fleet_restore.py, tests/scripts/test_fleet_restore_ready_1620.py, tests/scripts/test_fleet_restore_drift_1587.py, tests/scripts/test_fleet_restore_577.py
**Components:** 2
**LOC owned:** 160
**Tests:** fast
**Model:** sonnet
**Covers:** D3
**Consumes:** fleet_waits.launch_drift(pane_id: str, argv: Sequence[str], procs: list[tuple[int, int, int, str]] | None = None) -> list[str] | None (T1) · fleet.mark_dead(sd, wid) -> None (existing) · fleet._register_pool(sd, wid, tier, account) (existing)
**Produces:** fleet_restore._drift(pane_id: str, argv: Sequence[str]) -> list[str] | None · fleet_restore.NOT_RELAUNCHED: str
**Review Focus:** state: `test_lead_ready_worker_left`: a busy lead W1 whose fleet holds a ready implementer W2 (in pool.json) and a busy W3: the lines hold `W1 W2 left to its lead (ready when Herdr restarted; not relaunched)`, W2 is stopped, dead, was ready and out of pool.json, the fake client started no agent for W2, and the lead prompt holds `Not relaunched (ready when Herdr restarted): W2.` after its wave re-arm line and before LEAD_TAIL; `test_dead_working_record_back`: W3 stopped, dead, was busy, last_task T5, agent working in pane p7, `_drift` gives []: line `W3 skipped (its agent is working in pane p7; record back to busy)`, record busy with task T5, pane_id p7, no dead or was.
**Test code (contracts):** fake client and fixtures of test_fleet_restore_577.py; `fr._drift` swapped by monkeypatch. Ready rules in tests/scripts/test_fleet_restore_ready_1620.py, drift and record rules in tests/scripts/test_fleet_restore_drift_1587.py.
- `test_lead_ready_worker_left`, `test_dead_working_record_back`: as Review Focus.
- `test_lead_dead_ready_worker_stays`: the lead's W2 already stopped, dead, was ready: the same `left to its lead` line, record unchanged, no start.
- `test_main_ready_worker_relaunched`: main's own ready W4 gives `W4 restored pane=... ready` as today.
- `test_no_left_line_without_ready`: no ready worker in the lead's fleet: the prompt holds no `Not relaunched`.
- `test_lead_prompt_pins_hold`: the prompt still starts with LEAD_CONTINUE and ends with LEAD_TAIL, a blank line and the lead's report contract.
- `test_drift_relaunches_working`: busy W3, agent working in pane p7, `_drift` gives ["--agent", "--model"]: `W3 restored pane=<new> session=s3 busy (Herdr resumed it without its launch argv: missing --agent, --model), continued`, pane p7 closed, the started argv is the recorded argv plus `--resume s3`.
- `test_drift_idle_suffix`: idle agent with drift: relaunched, the line carries the suffix.
- `test_working_without_drift_skipped` (`_drift` gives []) and `test_drift_none_skipped` (None): `skipped (its agent is working in pane p7)` as today.
- `test_no_pane_no_drift_call`: an agent without pane_id or a record without launch argv: `_drift` is not called.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `_drift` wraps `fleet_waits.launch_drift` (lazy import, any exception gives None). `_run` collects the left ids in a lead's fleet and appends `NOT_RELAUNCHED.format(ids=", ".join(ids))` to the re-arm list it returns, which the parent passes to `_one` as `rearm_of_lead`; at the top level (prefix "") nothing changes. Run `sl run_tests --fast tests/scripts/test_fleet_restore_ready_1620.py tests/scripts/test_fleet_restore_drift_1587.py tests/scripts/test_fleet_restore_577.py tests/scripts/test_fleet_restore_rearm_1584.py tests/scripts/test_fleet_restore_contract_765.py tests/scripts/test_lead_phase_texts_732.py tests/scripts/test_fleet_restore_signed_out_880.py --task T3`.

### T5 wait ends on a bare resume · Complexity 4 · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_wait_resumed_1587.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Covers:** D5
**Consumes:** fleet_waits.launch_drift(pane_id: str, argv: Sequence[str], procs: list[tuple[int, int, int, str]] | None = None) -> list[str] | None (T1)
**Produces:** fleet_io._drift(pane_id: str, argv: Sequence[str]) -> list[str] | None
**Review Focus:** state, protocol: `test_reported_collected_first`: W1 with a stop record for its current send is collected as DONE and `_drift` is never called; `test_checked_once`: over 5 polls `_drift` runs once for W1.
**Test code (contracts):** tests/scripts/test_fleet_wait_resumed_1587.py on the fixtures of test_fleet_wait_wave_683.py (fake states, stop records, clock); `fleet_io._drift` swapped by monkeypatch.
- `test_resumed_ends_wave`: busy W1 (task T1, pane w1:p2, launch argv ["--agent", "a"]) listed as working, `_drift` gives ["--agent"]: stdout `W1 T1 RESUMED (Herdr resumed its session without its launch argv: missing --agent); run sl fleet restore --plan <sd>`, the returned result has status RESUMED, W1 is still busy in fleet.json.
- `test_wave_failure_true`: `wave_failure({"status": "RESUMED", "findings": 0})` is True.
- `test_reported_collected_first`, `test_checked_once`: as Review Focus.
- `test_clean_keeps_waiting` (`_drift` gives [], W1 later reports DONE) and `test_none_keeps_waiting` (None).
- `test_remote_not_checked`: a record with `machine` set: `_drift` not called.
- `test_no_launch_not_checked`: no launch argv: not called.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `_Run` gains a `drift_checked: set[str]`; the check sits in `step` (near :1850) where a listed worker has no stop record for its send, for herdr-backend workers only (`wb.of_worker(w) == "herdr"`). In the report, give the median of 5 wall times of one real `fleet_waits.launch_drift(os.environ["HERDR_PANE_ID"], ["--agent"])` call from your own pane (a measurement, not a test). Run `sl run_tests --fast tests/scripts/test_fleet_wait_resumed_1587.py tests/scripts/test_fleet_wait_nothing_1569.py tests/scripts/test_fleet_wait_wave_683.py --task T5`.

### T7 docs · Complexity 3 · Est. context 45k
**Owns:** docs/fleet.md, docs/tools.md, skills/subagent-driven-development/fleet.md, tests/scripts/test_docs_fleet_restore_b508.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Model:** sonnet
**Covers:** D7
**Consumes:** none (describes D2 to D6 as built)
**Produces:** none (docs)
**Review Focus:** file: `test_skill_pins_hold`: skills/subagent-driven-development/fleet.md still holds `--resume`, `re-arm:`, `test run ended:` and ``before any `fleet wait` ``.
**Test code (contracts):** tests/scripts/test_docs_fleet_restore_b508.py:
- `test_fleet_md_restore`: docs/fleet.md holds `left to its lead`, `Not relaunched`, `re-arm by:`, `--timeout 540s`, `Herdr resumed it without its launch argv` and `resume_agents_on_restore`.
- `test_fleet_md_wait`: docs/fleet.md holds `nothing to wait for in` and `RESUMED`.
- `test_fleet_md_owner`: docs/fleet.md names `owner_session` and `sl backlog run` in one bullet.
- `test_tools_md`: docs/tools.md's `fleet` row holds `re-arm by:`, its `fleet_io` row `nothing to wait for` and `RESUMED`, and some row `launch_drift` and `take_fleet`.
- `test_skill_pins_hold`: as Review Focus; the "Herdr restart:" paragraph names `re-arm by:` and a lead's ready workers.
**Steps:** 1 failing tests, 2 run: FAIL, 3 write the docs from the committed code, 4 run: PASS
**Notes:** docs/fleet.md :82 restore bullet, :196 troubleshooting (a `fleet wait` that prints nothing to wait for or RESUMED: run `fleet restore`), :205 owner_session; docs/tools.md :92, :98 and the `backlog_run` row :109; skills/subagent-driven-development/fleet.md line 39. Replace the claim "re-launches every ready or busy worker and lead" where it now overstates. Run `sl run_tests --fast tests/scripts/test_docs_fleet_restore_b508.py tests/scripts/test_docs_fleet_restore_577.py tests/scripts/test_docs_b268_fleet.py tests/scripts/test_docs_b255_fleet.py tests/scripts/test_docs_b259_tools.py tests/scripts/test_fleet_restore_contract_765.py --task T7`.

## Fix round (plan pass, after dispatch)

### T8 drift needs a resume · Complexity 2 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/fleet_waits.py, tests/scripts/test_fleet_launch_drift_1587.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Model:** sonnet
**Covers:** D1
**Consumes:** none (T1's committed code)
**Produces:** none (launch_drift keeps its signature)
**Review Focus:** encoding: `test_no_resume_is_unknown`: live `claude` (no `--resume` flag) against recorded ["--agent", "a"] gives None; `test_resume_equals_form`: live `claude --resume=s1` against ["--agent", "a"] gives ["--agent"].
**Test code (contracts):** in tests/scripts/test_fleet_launch_drift_1587.py: `test_no_resume_is_unknown`, `test_resume_equals_form` as Review Focus; every T1 test whose live line lacks `--resume` gains `--resume s1` where it expects a list.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** plan pass astra-3, sol-1: a missing flag counts only when the live claude was started by a resume (flag name `--resume` among its words); otherwise launch_drift returns None (unknown), so restore never closes a working pane on a partial listing. Run `sl run_tests --fast tests/scripts/test_fleet_launch_drift_1587.py --task T8`.

### T9 restore fix round · Complexity 5 · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/fleet_restore.py, tests/scripts/test_fleet_restore_ready_1620.py, tests/scripts/test_fleet_restore_drift_1587.py, tests/scripts/test_fleet_restore_rearm_1584.py, docs/fleet.md
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Covers:** D2, D3
**Consumes:** fleet_io.of_run(sd, w) -> bool (existing) · fleet._register_pool(sd, wid, tier, account, current=None) (existing)
**Produces:** none (restore lines as D2 and D3 plus the rules below)
**Review Focus:** state: `test_lead_ready_live_kept`: a lead's ready W2 whose agent is listed in pane p8 and `_drift` gives []: line `W1 W2 kept (ready; its agent is live in pane p8)`, record unchanged, pane p8 not closed, W2 not in the prompt's `Not relaunched` line; `test_lead_ready_bare_closed`: the same with `_drift` ["--agent"] (or None): pane p8 closed, W2 marked dead, `left to its lead` line.
**Test code (contracts):**
- `test_lead_ready_live_kept`, `test_lead_ready_bare_closed`: as Review Focus (tests/scripts/test_fleet_restore_ready_1620.py).
- `test_lead_ready_other_run_untouched`: a ready W4 in the lead's fleet whose launch.env SUPERLITE_STATE_DIR names another folder: no line, record and pool entry unchanged.
- `test_record_back_pool_busy` (tests/scripts/test_fleet_restore_drift_1587.py): the record-back case of T3 leaves W3's pool.json entry busy with current T5.
- `test_mixed_wave_names_ids` (tests/scripts/test_fleet_restore_rearm_1584.py): main with a busy lead W1 and busy implementers W3, W5: `re-arm: <SL> fleet wait W3 W5 --wave --timeout 540s --plan <sd>`; without a busy lead the line stays `fleet wait --wave --timeout 540s`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** plan pass astra-1, astra-2, astra-4, astra-7, sol-2, sol-3, sol-5, sol-6. Ready rule in a lead's fleet: only records with `fio.of_run(sd, w)`; `_find` gives an agent with a pane: `_drift` [] keeps it, anything else closes that pane (`_try(c.close_pane, pane)`) before `fleet.mark_dead`; no agent: mark dead as now. Record back: `_register_pool(..., current=task if was == "busy" else None)`. The plain wave line keeps its literal `fleet wait --wave --timeout {WAIT}` (test_fleet_wait_wave_683.py pins it). docs/fleet.md restore bullet: add the kept case and the ids form. Run `sl run_tests --fast tests/scripts/test_fleet_restore_ready_1620.py tests/scripts/test_fleet_restore_drift_1587.py tests/scripts/test_fleet_restore_rearm_1584.py tests/scripts/test_fleet_restore_577.py tests/scripts/test_fleet_wait_wave_683.py tests/scripts/test_docs_fleet_restore_b508.py --task T9`.

### T10 wait fix round · Complexity 3 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_wait_resumed_1587.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Covers:** D5
**Consumes:** herdr_client.agents() -> list[dict] (existing)
**Produces:** none (the RESUMED rule of D5 plus the rules below)
**Review Focus:** state: `test_pane_from_agent_list`: record pane_id w1:p2, Herdr lists the worker's name in pane w1:p9: `_drift` gets w1:p9; `test_unknown_rechecked`: `_drift` gives None, then ["--agent"] after PROBE_MS: RESUMED on the later poll, not before.
**Test code (contracts):** tests/scripts/test_fleet_wait_resumed_1587.py: `test_pane_from_agent_list`, `test_unknown_rechecked` as Review Focus; `test_not_listed_no_check` (no agent entry of that name: `_drift` not called); `test_two_flags_comma`: ["--agent", "--model"] prints `missing --agent, --model`; `test_resumed_with_busy_sibling`: W2 busy without drift keeps the wave from waiting on it after W1's RESUMED (the wave ends).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** plan pass astra-6, sol-7: the pane comes from Herdr's agent entry for `fs.name_of(sd, wid, w)` (one `hc.agents()` read per step that checks); a None result is rechecked at most every PROBE_MS; a list result is final for the call. Join missing flags with ", " as restore does. Run `sl run_tests --fast tests/scripts/test_fleet_wait_resumed_1587.py tests/scripts/test_fleet_wait_nothing_1569.py tests/scripts/test_fleet_wait_wave_683.py --task T10`.

### T11 owner pointer repair · Complexity 2 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/backlog_run.py, tests/scripts/test_backlog_run_owner_1603.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Model:** sonnet
**Covers:** D6
**Consumes:** fleet_state.remember(sd, sid=None) -> Path | None (existing)
**Produces:** none (take_fleet keeps its signature)
**Review Focus:** state: `test_same_owner_repairs_pointer`: owner_session equals this session but `session_fleet(sid)` is None: take_fleet writes the pointer and returns None; `test_pointer_failure_named`: `remember` returns None after the move: the line ends `; the session pointer was not written`.
**Test code (contracts):** the two Review Focus tests in tests/scripts/test_backlog_run_owner_1603.py.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** plan pass sol-4 (the pointer part; the two-fleet race is rejected). Run `sl run_tests --fast tests/scripts/test_backlog_run_owner_1603.py --task T11`.

## Review Focus

Package fleet scripts (CLI): protocol, encoding, state, file. Specific risks: a drift check that flags a healthy pane (flag `=` forms, value words), a lead's ready worker left alive in the pool, a wave line dropped while a non-lead worker is busy, owner_session taken from a session that owns another fleet.

## Self-review

Fix round T8 to T11 from the plan pass. Coverage: D1 T1, D2 T2, D3 T3, D4 T4, D5 T5, D6 T6, D7 T7. No placeholders. T3 follows T2 (both edit fleet_restore.py) and T5 follows T4 (fleet_io.py); T1's hard edges keep `fleet_waits.launch_drift` present for ty in T3 and T5; docs wait for the code.
