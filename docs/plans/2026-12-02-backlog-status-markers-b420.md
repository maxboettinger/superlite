# B420: backlog status markers that are no longer true (#1377)

**Goal:** `sl backlog status` shows only markers that hold now: the header counts running, needs_decision and parked apart; OPEN markers and in-progress outside entries are re-checked and a failed re-check is named once; left-undone steps can be marked done; a lead is `stopped` only with a stop record and an answered question.json is not shown; the `cap:` line shows its running-lead term.
**Architecture:** four scripts: backlog_state.py (header, lead hint, undone count and line), backlog_cap.py (`decide` running term), backlog_tracker.py plus backlog.py `refresh_open`/`cmd_status` (failure channel, in-progress re-check through backlog_in_progress.hits and a new backlog_intake.not_own), backlog.py `owed --done`.
**Tech stack:** Python 3.10+ stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1377.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Files this batch may touch: scripts backlog.py, backlog_cap.py, backlog_state.py, backlog_tracker.py, backlog_intake.py, backlog_undo.py, docs/config.md, docs/tools.md and the tests each task owns. Never edit backlog_run.py (batch B437 holds it), backlog_brief.py, compact_text.py, fleet.py, fleet_lead.py, orchestrator.py, status.py (B422), run_tests.py (B436), pyproject.toml, commands/**, agents/** or any skills/**/*.md (headless and evals layers).
- Batch record key `undone_done`: a list of left-undone step texts main marked done (T2 reads it, T4 writes it, backlog_undo clears it).
- Existing tests stay green; an existing test file changes only when the task Owns it. Verify with `sl run_tests --fast <own test files> --task Tn`. No version edits.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b420-backlog-status-markers/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Spec sections 1-4 quote the issue. Rulings (lead's):

Ruling: the header counts state `running` only as running; `D needs_decision` and `P parked` follow it, each only when above 0, before `S shipped` (because the issue asks for them on their own and an empty backlog's header, pinned by several tests, stays the same) - cost if wrong: one format change.
Ruling: the cap line starts its parentheses with `= R running + K` (K = cap minus active) when the deciding limit is accounts, room from a room command, or machine and active is above 0; with needs_decision batches it reads `= R running + D needs_decision + K` (because the cap counts both as holding a lead slot and the header now names them apart; `cap: N (` stays the prefix backlog_run.py parses) - cost if wrong: wording.
Ruling: a question.json counts as answered when every `question` text in it is a key of the batch's `answers`; a fresh unanswered one without a stop record reads `lead W wrote question.json, still running: sl backlog wait` (because cmd_answer renames question.json and records `answers` by question text, so a leftover matching file was answered; without a stop the lead still works) - cost if wrong: a hint wording.
Ruling: [scope] left-undone steps are marked done with `sl backlog owed --done B<n>.d<k>` instead of the issue's `sl backlog ship B undone --done N` (because `owed` already lists those steps with these ids, checks main-only and writes under the backlog lock, while `ship` past `notes`/`done` is the lead's command set) - cost if wrong: main types a different command; an alias is a small follow-up.
Ruling: a done mark stores the step's text in `undone_done`, never deletes from `undone` (because ids are positions and backlog_run._drop_done_steps, held by B437, renumbers `filed` keys) - cost if wrong: two identical step texts in one batch share a mark.
Ruling: status `undone=N` counts steps neither done nor filed (`filed` d keys from `owed --filed`), and one `undone: <ids>: sl backlog owed --done <id> marks a step done` line names them, the first 5 then ` (+N more)` (because both marks mean main no longer owes the step) - cost if wrong: one count rule.
Ruling: the in-progress re-check drops an entry whose worktrees, branches and Jira status no longer name the issue (own batch branches and worktrees excluded), updates the label when the hits changed, and keeps every in-progress entry when a read failed (because a dropped entry returns the issue to the untriaged pool the next plan reads, B27) - cost if wrong: an issue shows again in the next plan.
Ruling: every failed re-check source becomes one part of a single `re-check failed: <parts joined "; ">; their markers stay as last read` line per status call, after the owed lines (because the issue asks to name a failed re-check once) - cost if wrong: wording.
Ruling: skills/subagent-driven-development/backlog-main.md and commands/backlog.md stay unchanged; docs/tools.md names the new lines and `owed --done` (because skills/** and commands/** pull in the headless and evals layers, and status prints the command itself) - cost if wrong: main learns `--done` from status, not its rules.
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  S["cmd_status"] --> R["refresh_open(root, failed)"]
  R --> O["backlog_tracker.open_now(..., failed)"]
  R --> H["backlog_in_progress.hits"]
  H --> N["backlog_intake.not_own"]
  S --> L["backlog_state.status_lines: header, _lead_hint, undone"]
  S --> C["_cap_line -> backlog_cap.decide"]
  W["cmd_owed --done"] --> J["batch undone_done"]
  J --> L
```

## File structure

- scripts/backlog_cap.py: `decide` running term; `lead_cap` passes the needs_decision count.
- scripts/backlog_state.py: header counts, `_lead_hint`, shipped row `undone=N`, `undone:` line.
- scripts/backlog_tracker.py: `open_now` failure texts.
- scripts/backlog.py: `refresh_open` failure channel and in-progress re-check, `cmd_status` re-check line, `owed --done`.
- scripts/backlog_intake.py: `not_own` (extracted from split_shipped).
- scripts/backlog_undo.py: CLEARED gains `undone_done`.
- docs/config.md, docs/tools.md: the new lines.

## Task graph

```mermaid
flowchart LR
  T1[cap running term]
  T2[state header, hint, undone]
  T3[tracker and in-progress re-check]
  T4[owed --done and docs]
  %% taskgraph
  T3 -->|hard| T4
  T1 --> T4
  T2 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T3 tracker failures and in-progress re-c :t3, 0, 504s
  T4 owed --done and docs :t4, 504, 440s
  section lane 2
  T2 status header lead hint and undone co :t2, 0, 452s
  section lane 3
  T1 cap line running term :t1, 0, 381s
```

critical path: T3 → T4 (15.7 min) · peak width 3 · predicted build 15.7 min · predicted total ≈ 28.2 min

## Section: backlog status

### T1 cap line running term · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/backlog_cap.py, docs/config.md, tests/scripts/test_backlog_cap_1377.py, tests/scripts/test_backlog_cap_748.py, tests/scripts/test_backlog_start_cap_748.py, tests/scripts/test_backlog_cap_round_761.py
**Covers:** 4
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none
**Produces:** backlog_cap.decide(active: int, room: dict | None, room_why: str, cfg: dict, live: int | None, accounts: tuple, held: int, asking: int = 0) -> tuple[int, str]
e.g. decide(2, {"room": 0, "unit": "cores", "reason": "27 of 18 cores granted"}, "", DEFAULTS, None, ("ok", []), 0) -> (2, "cap: 2 (= 2 running + 0; room 0 cores: 27 of 18 cores granted; accounts ok)")
e.g. decide(2, {"room": 4, "unit": "cores"}, "", DEFAULTS, None, ("ok", []), 0, asking=1) -> (4, "cap: 4 (= 1 running + 1 needs_decision + 2; room 4 cores, 2 per lead; accounts ok)")
**Review Focus:** numeric, state cases below.
**Test code (contracts):** tests/scripts/test_backlog_cap_1377.py (D = bc.DEFAULTS, OK = ("ok", [])):
- `test_room_zero_names_running`: decide(2, {"room": 0, "unit": "cores", "reason": "27 of 18 cores granted"}, "", D, None, OK, 0) -> (2, "cap: 2 (= 2 running + 0; room 0 cores: 27 of 18 cores granted; accounts ok)")
- `test_room_adds_to_running`: decide(2, {"room": 4, "unit": "cores"}, "", D, None, OK, 0) -> (4, "cap: 4 (= 2 running + 2; room 4 cores, 2 per lead; accounts ok)")
- `test_no_term_at_zero_active`: decide(0, {"room": 4, "unit": "cores"}, "", D, None, OK, 0) -> (2, "cap: 2 (room 4 cores, 2 per lead; accounts ok)")
- `test_needs_decision_named`: decide(2, {"room": 0, "unit": "cores", "reason": "r"}, "", D, None, OK, 0, asking=1) -> (2, "cap: 2 (= 1 running + 1 needs_decision + 0; room 0 cores: r; accounts ok)")
- `test_machine_bound_term`: decide(1, {"room": 40, "unit": "cores"}, "", D, 11, OK, 0) -> (2, "cap: 2 (= 1 running + 1; 11 of 12 leads on the machine; room 40 cores, 2 per lead; accounts ok)")
- `test_accounts_bound_term`: cfg {**D, "lead_weekly_max": 90}, acc ("none", ["a1: weekly_all 95% >= lead_weekly_max 90%"]): decide(1, {"room": 12, "unit": "cores"}, "", cfg, 2, acc, 0) -> (1, "cap: 1 (= 1 running + 0; no account usable: a1: weekly_all 95% >= lead_weekly_max 90%; room 12 cores, 2 per lead)")
- `test_repo_and_fixed_have_no_term`: decide(3, {"room": 30, "unit": "cores"}, "", D, 0, OK, 0) -> (6, "cap: 6 (6 per repository; room 30 cores, 2 per lead; accounts ok)"); decide(1, None, "machine.json names no room command", D, None, OK, 0) -> (2, "cap: 2 (fixed cap 2: machine.json names no room command; accounts ok)")
- `test_lead_cap_counts_needs_decision`: lead_cap with batches [running, needs_decision], SUPERLITE_LEAD_CAP_LIVE=0, a machine.json room command printing room 0 (reuse test_backlog_cap_748's `machine`/`room_script` helpers) -> line starts "cap: 2 (= 1 running + 1 needs_decision + 0; "
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 update the pinned lines in test_backlog_cap_748.py (`test_machine_bound`, `test_no_account_usable`, `test_room_zero_reason`) and any other owned test whose real `decide` case now gets the term, 5 run: PASS
**Notes:** `asking` is how many of `active` are needs_decision; `lead_cap` counts them from `data["batches"]`. docs/config.md:45's example becomes `cap: 2 (= 2 running + 0; room 0 cores: two full suites run; accounts ok)` with one clause saying the term shows running leads plus the new ones the room allows.

### T2 status header, lead hint and undone count · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/backlog_state.py, tests/scripts/test_backlog_status_1377.py, tests/scripts/test_backlog_status_hint_1308.py, tests/scripts/test_backlog_wiring_1308_1316.py, tests/scripts/test_backlog_state.py, tests/scripts/test_backlog_status_rounds_406.py, tests/scripts/test_backlog_state_b90.py
**Covers:** 1, 2.3, 3
**Components:** 2
**LOC owned:** 180
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** fleet_io.latest_stop(sd, wid, after_ms, stops=None) -> dict | None (existing) · fleet_io.waiting_bg(rec) -> bool (existing)
**Produces:** backlog_state.status_lines(data: dict, all_: bool = False, sd: Path | None = None) -> list
e.g. status_lines({**default(), "batches": [needs_decision B1]}) -> first line "backlog: 1 batches, 0 running, 1 needs_decision, 0 shipped, ship not approved"
e.g. status_lines(shipped B3 version "1.5.9", undone ["a", "b"], undone_done ["a"]) -> row ends "| 1.5.9 undone=1" and a line "undone: B3.d2: sl backlog owed --done <id> marks a step done"
**Review Focus:** state, file cases below.
**Test code (contracts):** tests/scripts/test_backlog_status_1377.py, with backlog_fixtures.batch and the `stops` fixture pattern of test_backlog_status_hint_1308.py (running B2, lead W2, since 1000; question.json mtime 2.0 s):
- `test_header_needs_decision_apart`: one needs_decision batch -> head "backlog o/r: 1 batches, 0 running, 1 needs_decision, 0 shipped, ship approved (...)" (prefix up to "shipped,")
- `test_header_parked_apart`: running B1, parked B2, parked B3, shipped B4 -> head contains "4 batches, 1 running, 2 parked, 1 shipped,"; no "needs_decision" in it
- `test_answered_question_not_shown`: question.json {"questions": [{"question": "Ship?"}]}, batch answers {"Ship?": "Yes"}, no stop -> next "sl backlog wait"; with a stop record {"t": 3000} -> "lead W2 stopped: run sl backlog wait"
- `test_question_without_stop_still_running`: unanswered question.json, no stop record -> "lead W2 wrote question.json, still running: sl backlog wait"; same with a stop where waiting_bg is True
- `test_question_with_stop_record`: unanswered question.json and stop {"t": 3000} -> "lead W2 stopped with question.json: run sl backlog wait"
- `test_partly_answered_is_unanswered`: two questions "A?", "B?", answers {"A?": "x"}, stop -> "lead W2 stopped with question.json: run sl backlog wait"
- `test_unreadable_question_is_unanswered`: question.json "not json", stop -> "lead W2 stopped with question.json: run sl backlog wait"; `{}` behaves the same
- `test_undone_count_skips_done_and_filed`: shipped B3 version "1.5.9", undone ["a", "b", "c"], undone_done ["a"], filed {"d2": "#12"} -> row ends "| 1.5.9 undone=1"; line "undone: B3.d3: sl backlog owed --done <id> marks a step done"
- `test_undone_all_done_no_marker`: undone ["a"], undone_done ["a"] -> no "undone=" in the row and no line starting "undone:"
- `test_undone_line_caps_ids`: shipped B3 undone 4 steps, shipped B4 undone 3 steps -> "undone: B3.d1 B3.d2 B3.d3 B3.d4 B4.d1 (+2 more): sl backlog owed --done <id> marks a step done"
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 update the owned tests that pin the old hint (`test_fresh_question_names_lead`, `test_fresh_question_wins_over_stop_record`, `test_no_lead_id`, wiring `test_status_shows_question_hint`: give them a stop record or the new still-running text) and any header assertion with a needs_decision or parked batch, 5 run: PASS
**Notes:** `_lead_hint` order: fresh = question.json mtime*1000 >= since and not answered; stop = latest_stop when sd and lead, ignored when waiting_bg; fresh+stop -> stopped with question.json; fresh -> wrote question.json, still running; stop -> stopped; else "sl backlog wait". Ids are `<batch id>.d<position from 1>` over the rows shown (in-round, or all with all_), the same ids `sl backlog owed` prints. The `undone:` line goes right before the step lines.

### T3 tracker failures and in-progress re-check · Complexity 5 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/backlog_tracker.py, skills/subagent-driven-development/scripts/backlog_intake.py, tests/scripts/test_backlog_recheck_1377.py, tests/scripts/test_backlog_tracker.py, tests/scripts/test_backlog_b237.py, tests/scripts/test_backlog_status_reset_469_488.py, tests/scripts/test_backlog_plan_shipped_585.py, tests/scripts/test_backlog_status_brief_672.py, tests/scripts/test_backlog_status_machine_627.py
**Also-touches:** skills/subagent-driven-development/scripts/backlog.py
**Covers:** 2.1, 2.2
**Components:** 3
**LOC owned:** 230
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** backlog_in_progress.hits(items: list, jira: bool, root: Path) -> tuple[dict, list] (existing) · backlog_in_progress.label(hits: list) -> str (existing)
**Produces:** backlog_tracker.open_now(repo: str, issues: list, root: Path, failed: list | None = None) -> list · backlog.refresh_open(root: Path, failed: list | None = None) -> dict · backlog_intake.not_own(hits: list, batches: list) -> list
e.g. open_now("o/r", [5], root, failed=f) with gh exiting 1 -> [5]; f == ["GitHub issue states not read (gh exit 1)"]
e.g. open_now("", [5], root, failed=f) -> [5]; f == ["GitHub issue states not read (no owner/repo for this backlog)"]
e.g. not_own([{"kind": "branch", "name": "superlite/b3-x"}, {"kind": "worktree", "name": "/w/o", "branch": "fix/812"}], [{"branch": "superlite/b3-x", "worktree": "/w/b3"}]) -> [{"kind": "worktree", "name": "/w/o", "branch": "fix/812"}]
**Review Focus:** protocol, state, file cases below.
**Test code (contracts):** tests/scripts/test_backlog_recheck_1377.py (gh faked through backlog_tracker.subprocess.run, acli through backlog._acli, in-progress through backlog_in_progress.hits, as test_backlog_tracker.py does):
- `test_open_now_names_gh_failure`: gh returncode 1 -> [5], f == ["GitHub issue states not read (gh exit 1)"]; gh raising TimeoutExpired -> "GitHub issue states not read (gh timed out)"
- `test_open_now_names_jira_failure`: _acli raises RuntimeError("not logged in") -> ["PIX-1"], f == ["Jira issue states not read (not logged in)"]; _acli returns {"x": 1} -> "Jira issue states not read (acli returned no list)"
- `test_open_now_no_repo`: open_now("", [5], root, failed=f) -> f == ["GitHub issue states not read (no owner/repo for this backlog)"]
- `test_open_now_quiet_without_list`: failing gh, no `failed` -> [5], no exception
- `test_status_names_failed_recheck_once`: shipped B1 open_issues ["PIX-1"], shipped B2 open_issues ["PIX-2"], _acli raises RuntimeError("down") -> status output has exactly one line starting "re-check failed: ", equal to "re-check failed: Jira issue states not read (down); their markers stay as last read"; both rows keep their OPEN marker
- `test_status_drops_done_marker_and_gone_worktree` (the issue's test idea): shipped B1 open_issues ["PIX-1"], _acli returns [{"key": "PIX-1"}]; outside [{"number": 812, "title": "t", "reason": "not planned (in progress: worktree 812-x)"}]; SUPERLITE_IN_PROGRESS_LIVE=1; hits -> ({}, []) -> neither "OPEN PIX-1" nor "in progress" in the status output, no "re-check failed" line
- `test_in_progress_label_updated`: hits -> ({812: [{"kind": "branch", "name": "812-y"}]}, []) -> outside reason "not planned (in progress: branch 812-y)"
- `test_in_progress_own_branch_ignored`: hits -> ({812: [{"kind": "branch", "name": "superlite/b3-x"}]}, []) with batch B3 branch "superlite/b3-x" -> entry dropped
- `test_in_progress_read_failure_keeps_entry`: hits -> ({}, ["in progress: worktrees and branches not read (git exit 128)"]) -> entry kept, refresh_open's failed == ["worktrees and branches not read (git exit 128)"]
- `test_in_progress_gate_off`: SUPERLITE_IN_PROGRESS_LIVE=0 -> hits not called, entry kept
- `test_split_shipped_unchanged`: split_shipped with an own-branch busy hit still keeps the issue (not_own extracted, behaviour same)
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 update owned tests whose stubs take the old signatures (open_now `lambda repo, issues, root`, refresh_open `lambda r`, `_gh_closed`/`_jira_done` replacements), 5 run: PASS
**Notes:** in backlog.py change only `refresh_open` and `cmd_status` (T4 owns the file next). Failure reasons: `gh exit N`, `gh timed out`, `gh not run: <strerror>`, `unreadable reply`; Jira: the RuntimeError text cut to 80, or `acli returned no list`; GitHub and Jira give one text each per call however many chunks fail. In-progress entries: `_left_out(o)` with a reason starting `not planned (in progress`, number held by no batch, gate env SUPERLITE_IN_PROGRESS_LIVE not "0"; call hits once with `[{"number": n}]` for them and jira = any of them is a str key; a report line becomes a part without its leading `in progress: ` and without a trailing `; worktrees and branches still checked`; the new reason uses backlog_intake's `_clean(bip.label(hits))`. All outside writes stay in refresh_open's one `bs.update`. cmd_status passes a list and adds the `re-check failed:` line after `owed_lines`.

### T4 owed --done and docs · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/backlog.py, skills/subagent-driven-development/scripts/backlog_undo.py, docs/tools.md, tests/scripts/test_backlog_owed_done_1377.py, tests/scripts/test_backlog_owed_1389.py, tests/scripts/test_backlog_undo_586.py, tests/scripts/test_backlog_docs_1369_1389.py
**Covers:** 2.3
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** backlog.owed_items(data: dict) -> list (existing) · backlog._main_only(name: str, fn) -> int (existing)
**Produces:** backlog.cmd_owed(a) -> int
e.g. `sl backlog owed --done B1.d1` (main) with B1 undone ["main runs this: gh secret set X"] -> prints "done: B1.d1: main runs this: gh secret set X", B1 undone_done == ["main runs this: gh secret set X"], exit 0
**Review Focus:** protocol, state cases below.
**Test code (contracts):** tests/scripts/test_backlog_owed_done_1377.py (fixtures as test_backlog_owed_1389.py; SUPERLITE_FLEET_WORKER unset unless named):
- `test_done_marks_step`: shipped B1 undone ["a", "b"]; `owed --done b1.D2` -> exit 0, stdout has "done: B1.d2: b"; record undone_done == ["b"], undone unchanged
- `test_done_twice_no_duplicate`: the same mark twice -> undone_done == ["b"]
- `test_done_refuses_other_kinds`: `owed --done B1.f1` (B1 followups ["x"]) -> exit 2, output names "--done takes a left-undone id such as B1.d1"; record unchanged
- `test_done_unknown_id`: `owed --done B9.d1` -> exit 2, "unknown item B9.d1; sl backlog owed lists the ids"
- `test_done_refused_in_worker`: SUPERLITE_FLEET_WORKER=W3 -> exit 2, "refused: sl backlog owed --done runs only in the main session"
- `test_owed_lists_done_apart`: undone ["a", "b"], undone_done ["a"] -> first line "owed: 1 open, 0 filed, 1 done (sl backlog owed --filed ID=KEY marks one filed, --done ID marks a left-undone step done)", open list has "B1.d2 left undone: b" only, then "done:" and "B1.d1 left undone: a"
- `test_filed_and_done_in_one_call`: `owed --filed B1.f1=#12 --done B1.d1` -> both stored in one call, exit 0
- `test_undo_clears_done`: backlog_undo's cleared keys include "undone_done" (extend test_backlog_undo_586.py's case)
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 update test_backlog_owed_1389.py's pinned header and test_backlog_docs_1369_1389.py needles, 5 docs, 6 run: PASS
**Notes:** `--done` is `action="append"` on the owed subparser next to `--filed`; ids match case-insensitively as `--filed` does; marks go through `_main_only("owed --done", ...)` (one call when both flags are given, so one locked update). owed_items gains `"done": bool` (a d item whose text is in its batch's `undone_done`); open = neither filed nor done. docs/tools.md: the backlog row names `owed --done ID`, status's split header counts, the `undone:` line, the `re-check failed: ...; their markers stay as last read` line, the in-progress re-check and the lead hint `wrote question.json, still running`; the cap row or config text names `= R running + K`.

## Review Focus

Package scripts/backlog*: CLI and state. Categories: protocol (owed flags, exit codes, main-only), state (counts over batch states, marks that survive renumbering, outside entries rewritten under the lock), file (question.json unreadable or missing, worktree gone), numeric (cap term arithmetic). Risks: a failed tracker read must never drop a marker; a gate-off in-progress check must never drop an entry; own batch branches must not count as in progress.
**Probe entry:** none (status and owed read gh, acli and git; `decide` takes seven arguments)

## Self-review

Spec 1 (T2), 2.1 (T3), 2.2 (T3), 2.3 (T2, T4), 3 (T2), 4 (T1). T3 and T4 share backlog.py: hard edge, T3 lists it under Also-touches. T1 and T2 meet T4 only through docs (edges keep the docs after the code). The `undone_done` key is names-only between T2 and T4.
