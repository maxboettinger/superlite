# B419: ship records reach main; add, route and list what main owes (#1369, #1389)

**Goal:** Jira close failures, done worktree steps and follow-ups are recorded and reported right (#1369); main can add an issue to a running batch, follow-ups naming a later batch's file reach that batch, and `sl backlog owed` lists what main still owes with filed marks (#1389).
**Architecture:** backlog_ship.py records `jira_failed` and anchors follow-up parsing; backlog_run.py `_shipped` prints `jira_failed`, drops done worktree-removal steps and routes follow-ups to later batches (stored as `routed_followups`, rendered by backlog_brief.lead_brief); backlog.py gains `add` and `owed` subcommands; backlog_undo.CLEARED drops the new ship keys on reset.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b419.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Scripts dir `S` = skills/subagent-driven-development/scripts. Batch files: S/backlog.py, S/backlog_run.py, S/backlog_ship.py; also S/backlog_brief.py and S/backlog_undo.py (no started batch holds them), skills/subagent-driven-development/backlog-main.md, skills/subagent-driven-development/backlog.md, docs/tools.md and the test files each task names. Never edit commands/**, skills/*/SKILL.md or a file a started batch holds: pyproject.toml, S/commit_task.py, S/fleet.py, S/fleet_io.py, S/feedback.py, S/fleet_placement.py, tests/scripts/test_backlog_run_resume_829.py, test_backlog_scratch_614.py, test_batch_cost_leads_699.py, test_fleet_brief_taken_909.py, test_fleet_launch_record_577.py, test_fleet_spawn_gone_1341.py, test_fleet_usage_unknown_917.py.
- Every scripts line keeps the repo's trailing `# O(...)` complexity comment style; new functions get a one-line docstring naming the issue (`(#1369)` / `(#1389)`).
- Existing output lines keep their text and order; new lines are added only where a task says.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b419-backlog-ship-notes/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Rulings (lead's, AI orchestrator):
Ruling: `jira_failed` holds close_jira's failure lines plus `jira KEY: no step failed, but it is not Done` for a Jira key still open with no failure line and not kept open on purpose (because the issue asks to say so when no step failed) (lead's ruling).
Ruling: the merge-from-main and `done` paths keep printing their own Jira lines and pass `jira_failed: []` to `_shipped`, so main sees each line once (lead's ruling).
Ruling: a left-undone item is dropped only when the batch's worktree is gone, the command removes that worktree (`git worktree remove` or `rm -r`), every part of it is such a removal (`git worktree remove|prune`, `rm`), and every path it names is gone; anything else stays (because a compound step may still be pending) (lead's ruling).
Ruling: a follow-up is a line starting `Follow-up:` (optional `-`/`*` marker, `**` bold or `B<n> ` batch id, plural and space/hyphen forms); the following non-blank lines that start no note item (`Ruling`, `Follow-up`, `Left undone`, `Unverified`, `Kind`) and no `#` heading are its continuation, joined with one space (lead's ruling).
Ruling: `sl backlog add B <issues>` takes any unshipped, unmerged batch (planned, running, needs_decision, parked), main only; no title is read (no network call) (lead's ruling).
Ruling: a follow-up names a batch's file by its full path, or by its basename when exactly one file of the open batches has it; planned and parked batches store it in `routed_followups` (their next brief lists it), running and needs_decision ones get a `routable` line for main (lead's ruling).
Ruling: `owed` covers the round's batches (`backlog_state.in_round`), ids `B<n>.u<k>` (unverified), `.d<k>` (left undone), `.f<k>` (follow-up); `--filed ID=KEY` is main only and stores `filed: {"f2": "#1450"}` on the batch (lead's ruling).
Ruling: docs go to backlog-main.md, backlog.md and docs/tools.md, not commands/backlog.md (because commands/** pulls in the evals layer for a doc sentence) (lead's ruling).
LAYERS: unit, headless

## Main diagram

```mermaid
flowchart LR
  N["lead notes.md"] --> NI["backlog_ship.note_items (anchored)"]
  NI --> R["batch record: followups, undone, unverified"]
  CJ["close_jira + open_issues"] --> JR["jira_report -> jira_failed"] --> R
  R --> SH["backlog_run._shipped"]
  SH --> W["wait lines: OPEN, jira, left undone, follow-up"]
  SH --> RF["route_followups -> routed_followups / routable"]
  RF --> LB["backlog_brief.lead_brief line"]
  ADD["sl backlog add"] --> R
  R --> OW["sl backlog owed / --filed"]
```

## File structure

- S/backlog_ship.py: FOLLOW anchoring and continuation in note_items; `jira_report`; `jira_failed` stored at merge and done (T1).
- S/backlog_undo.py: CLEARED gains `jira_failed`, `filed` (T1).
- S/backlog_run.py: `_shipped` prints `jira_failed`, `removes_worktree` drops done steps (T2); `route_followups` and routing lines (T5).
- S/backlog_brief.py: lead brief line for `routed_followups` (T5).
- S/backlog.py: `add` (T3), `owed` (T4).
- skills/subagent-driven-development/backlog-main.md, backlog.md, docs/tools.md: docs (T6).

## Task graph

```mermaid
flowchart LR
  T1[ship-side records]
  T2[shipped lines: jira and done steps]
  T3[backlog add]
  T4[backlog owed]
  T5[follow-up routing]
  T6[docs]
  %% taskgraph
  T3 --> T4
  T2 --> T5
  %% hard: T3->T4
  %% hard: T2->T5
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 shipped lines jira and done steps :t2, 0, 538s
  T5 follow-up routing :t5, 538, 535s
  section lane 2
  T1 ship-side records :t1, 0, 532s
  section lane 3
  T3 backlog add :t3, 0, 491s
  T4 backlog owed :t4, 491, 494s
  section lane 4
  T6 docs :t6, 0, 468s
```

critical path: T2 → T5 (17.9 min) · peak width 4 · predicted build 17.9 min · predicted total ≈ 32.4 min

## Ship side (backlog_ship.py)

**Probe entry:** none (record and CLI helpers need a backlog.json fixture; the named tests cover the cases)

### T1 ship-side records · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/backlog_ship.py, skills/subagent-driven-development/scripts/backlog_undo.py, tests/scripts/test_ship_records_1369.py, tests/scripts/test_backlog_ship_notes_476.py, tests/scripts/test_backlog_ship_jira_469.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 150 LOC, fast tests)
**Covers:** 1, 3
**Consumes:** backlog_ship.close_jira (existing) · backlog_ship.open_issues (existing) · backlog_ship.kept_open (existing)
**Produces:** backlog_ship.jira_report(jira: list, left: list, keep) -> list · backlog_ship.note_items(notes: str) -> dict · batch record key jira_failed: list[str]
  e.g. jira_report([], ["PIX-3"], ()) -> ["jira PIX-3: no step failed, but it is not Done"]
  e.g. jira_report(["jira PIX-2: transition failed: boom"], ["PIX-2", 7], ()) -> ["jira PIX-2: transition failed: boom"]
  e.g. jira_report([], ["PIX-4"], ("PIX-4",)) -> []
**Review Focus:** encoding, state: `test_follow_up_only_at_line_start`, `test_follow_up_markers_and_batch_id`, `test_continuation_stays_with_its_item`, `test_blank_line_ends_continuation`, `test_jira_report_cases`, `test_merge_stores_jira_failed`, `test_done_stores_jira_failed`, `test_reset_clears_ship_records`
**Test code (contracts):** tests/scripts/test_ship_records_1369.py:
- `test_follow_up_only_at_line_start`: `note_items("Follow-up: fix a.py\nRuling: x; follow-up (outside B27's files): fix b.py\n")["followups"] == ["fix a.py"]`.
- `test_follow_up_markers_and_batch_id`: `note_items("- Follow-up: one\n* follow-ups: two\nB12 follow-up: three\n**Follow-up:** four\n")["followups"] == ["one", "two", "three", "four"]`.
- `test_continuation_stays_with_its_item`: notes `"Follow-up: first item.\nFollow-up: second item names backlog.py\nwhich main files as one issue; follow-up for B3: keep it.\nLeft undone: main runs this: x\n"` gives followups `["first item.", "second item names backlog.py which main files as one issue; follow-up for B3: keep it."]` and undone `["main runs this: x"]`.
- `test_blank_line_ends_continuation`: `"Follow-up: a\n\nloose prose\n"` gives `["a"]`; `"Follow-up: a\n# Heading\nmore\n"` gives `["a"]`; `"Follow-up: a\nRuling: b\nmore\n"` gives `["a"]`.
- `test_jira_report_cases`: the three `e.g.` lines above.
- `test_merge_stores_jira_failed`: with the fake gh/acli fixtures of test_backlog_ship_jira_469.py (`sh`, `ship`, `b1`, `locked`, `acli`) and a transition that fails for PIX-2, the lead's `merge` stores `jira_failed == ["jira PIX-2: transition failed: <tail>"]` and `open_issues == ["PIX-2"]` on B1, and its output still ends `OPEN PIX-2\njira PIX-2: transition failed: <tail>`; a transition that exits 0 while the view still reads not Done stores `["jira PIX-2: no step failed, but it is not Done"]`.
- `test_done_stores_jira_failed`: `ship B1 done --pr N` with the same failing transition stores the same `jira_failed` and prints the jira line exactly once.
- `test_reset_clears_ship_records`: `"jira_failed" in backlog_undo.CLEARED and "filed" in backlog_undo.CLEARED`.
- test_backlog_ship_notes_476.py line 12: the `"Ruling: a; follow-up (outside B27's files): fix SKILL.md"` case now expects `[]` (#1369); change nothing else there.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** FOLLOW becomes `^\s*(?:[-*]\s+)?(?:\*\*)?(?:B\d+\s+)?follow[- ]?ups?\b[^:\n]{0,30}:(?:\*\*)?\s*(\S.*)` used with `.match`. Continuation (follow-ups only): directly after a follow-up item, each non-blank line that matches no item start (`(?i)^\s*(?:[-*]\s+)?(?:\*\*)?(?:B\d+\s+)?(?:ruling|follow[- ]?ups?|left undone|unverified|kind)\b`) and does not start with `#` is appended to the last follow-up with one space, then `_item` again; a blank line, a heading or an item line ends it. In `_merge` and `_done`: `report = jira_report(jira, left, keep)`; `_set(..., jira_failed=report, ...)`; print `report` where `jira` is printed now; the hand-built dicts passed to `backlog_run._shipped` get `"jira_failed": []`. A test that pinned a not-Done Jira key's output without a line may change in test_backlog_ship_jira_469.py; change only such pins.

## Shipped lines (backlog_run.py)

**Probe entry:** none (record and CLI helpers need a backlog.json fixture; the named tests cover the cases)

### T2 shipped lines: jira and done steps · Complexity 4 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/backlog_run.py, tests/scripts/test_shipped_records_1369.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3.5 min (2 components, about 170 LOC, fast tests)
**Covers:** 1, 2
**Consumes:** batch record key jira_failed: list[str] (T1)
**Produces:** backlog_run.removes_worktree(text: str, wt: str, root: str) -> bool
  e.g. removes_worktree("main runs this: git worktree remove --force /r/.claude/worktrees/superlite-b1", "/r/.claude/worktrees/superlite-b1", "/r") -> True (worktree gone)
  e.g. removes_worktree("main runs this: git worktree remove /r/.claude/worktrees/superlite-b1 && git push origin x", "/r/.claude/worktrees/superlite-b1", "/r") -> False
**Review Focus:** file, state, encoding: `test_removes_worktree_matches_gone_worktree`, `test_removes_worktree_keeps_other_steps`, `test_removes_worktree_needs_gone_worktree`, `test_shipped_drops_done_worktree_step`, `test_shipped_keeps_step_while_worktree_exists`, `test_shipped_prints_jira_failed`
**Test code (contracts):** tests/scripts/test_shipped_records_1369.py (fixtures `bk`, `put`, `get`, `run`, `running` from tests/scripts/test_backlog_run.py; worktree fixtures as in tests/scripts/test_backlog_cleanup_589.py):
- `test_removes_worktree_matches_gone_worktree`: with `wt = tmp_path/".claude/worktrees/superlite-b1"` never created and `root = tmp_path`: True for `main runs this: git worktree remove --force <wt>`, for `` main runs this: `git -C <root> worktree remove <wt>` ``, for `main runs this: rm -rf <wt>`, for `main runs this: rm -rf <wt> && rm -rf <wt>/.build`, for `main runs this: git worktree remove .claude/worktrees/superlite-b1` (relative to root) and for `main runs this: git worktree remove ~/<wt relative to home>` when wt lies below the home folder (skip that case otherwise).
- `test_removes_worktree_keeps_other_steps`: False for `... git worktree remove <wt> && git push origin x`, `main runs this: rm -rf <wt>-2` (a sibling), `main runs this: remove the stopgap machine file (by hand)`, `main runs this: rm -rf <wt> <existing dir>`, `main runs this: rm -rf <wt>/*` (a glob), `main runs this: git worktree remove '<unclosed` (shlex error), and `Max runs this: set the GH secret`.
- `test_removes_worktree_needs_gone_worktree`: `wt` created on disk: False for `main runs this: git worktree remove <wt>`.
- `test_shipped_drops_done_worktree_step`: a merged running B1 whose `worktree` path does not exist, `undone=["main runs this: git worktree remove <wt>", "main runs this: gh secret set X"]`; `wait` prints a shipped line ending `undone=1`, exactly one `B1 left undone: main runs this: gh secret set X` line, no line naming `worktree remove`, and B1's stored `undone == ["main runs this: gh secret set X"]`; with only the worktree step, the shipped line has no `undone=` and no `left undone` line.
- `test_shipped_keeps_step_while_worktree_exists`: same notes, worktree folder present and kept (push path fails or is faked): both `left undone` lines print and `undone=2`.
- `test_shipped_prints_jira_failed`: a merged B1 with `open_issues=["PIX-2"]`, `jira_failed=["jira PIX-2: transition failed: boom"]`: the line after `B1 OPEN PIX-2` is `B1 jira PIX-2: transition failed: boom`; with `open_issues=[]` and `jira_failed=["jira PIX-3: no step failed, but it is not Done"]` the line `B1 jira PIX-3: no step failed, but it is not Done` still prints.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** removes_worktree: strip, drop a leading `main runs this:` (case-insensitive; a `Max runs this:` item is never dropped), remove backticks; split on `&&` and `;`; `shlex.split` each part (ValueError: False). A part is `git [-C DIR] worktree remove [-f|--force ...] TARGET...`, `git [-C DIR] worktree prune [flags]` or `rm FLAGS... TARGET...` (each flag starts `-`); any other part: False. Targets expand `~`, resolve a relative one against `-C DIR` or else `root`, compare with `os.path.realpath`; a target holding `*?[` is False; True only when some target equals `wt`, every target is `wt` or below it or does not exist, and `wt` does not exist. In `_shipped`, after its own cleanup and on every return path, when `Path(b["worktree"])` does not exist, drop the matching undone items from the `left undone` lines, the header's `undone=N` (omit at 0) and the stored `undone` (one `bs.update`); keep every other line's text and order (tests/scripts/test_backlog_cleanup_589.py expects the removal line last). Print `f"{bid} {t}"` for each `t` in `b.get("jira_failed") or []` right after the place of the `OPEN` line.

## Main commands (backlog.py)

**Probe entry:** none (record and CLI helpers need a backlog.json fixture; the named tests cover the cases)

### T3 backlog add · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/backlog.py, tests/scripts/test_backlog_add_1389.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 140 LOC, fast tests)
**Covers:** 4
**Consumes:** backlog.pin_list (existing) · backlog._main_only (existing) · backlog_state.batch (existing)
**Produces:** backlog.add_issues(data: dict, bid: str, text: str) -> str · backlog.cmd_add(a) -> int
  e.g. add_issues({"batches": [{"id": "B1", "state": "running", "issues": [5]}], "source": {"tracker": "github"}}, "B1", "#7") -> "added #7 to B1 (running); its merge closes or moves it; its lead's brief predates it: sl backlog tell B1 --text T tells the lead" (B1 issues [5, 7])
  e.g. add_issues({"batches": [{"id": "B1", "state": "planned", "issues": ["PIX-1"]}], "source": {"tracker": "jira"}}, "B1", "pix-9") -> "added PIX-9 to B1 (planned); its lead brief lists it"
**Review Focus:** protocol, state: `test_add_to_running_batch`, `test_add_refusals`, `test_add_main_only`, `test_add_drops_outside_entry`, `test_added_key_is_transitioned_at_ship`, `test_help_lists_add`
**Test code (contracts):** tests/scripts/test_backlog_add_1389.py (fixtures `bk`, `cli`, `load` from tests/scripts/test_backlog_cli.py; `batch` from backlog_fixtures):
- `test_add_to_running_batch`: running B1 issues `[5]`, GitHub source: `cli("add", "B1", "#7,8")` exits 0, prints `added #7 #8 to B1 (running); its merge closes or moves them; its lead's brief predates them: sl backlog tell B1 --text T tells the lead`, B1 issues `[5, 7, 8]`.
- `test_add_refusals` (each exit 2, one `refused: ...` line, backlog.json unchanged): unknown `B9` -> `refused: unknown batch B9`; shipped B2 -> `refused: B2 is shipped; sl backlog plan --issues 7 --add plans the issue`; running B3 with `merged: True, pr: 40` -> `refused: B3 already merged PR #40; sl backlog plan --issues 7 --add plans the issue`; `#5` already in B1 -> `refused: #5 is in B1 (running)`; skipped 9 -> `refused: #9 is skipped; sl backlog unskip 9 takes it back`; Jira source with `7` -> `refused: #7 is a GitHub number, but this backlog reads Jira`; GitHub source with `PIX-1` -> `refused: PIX-1 is a Jira key, but this backlog reads GitHub`; `x!` -> pin_list's message.
- `test_add_main_only`: with `SUPERLITE_FLEET_WORKER=W3` -> `(2, "refused: sl backlog add runs only in the main session\n")`.
- `test_add_drops_outside_entry`: an issue listed in backlog.json `outside` (as `skip` reads it) is gone from `outside` after the add.
- `test_added_key_is_transitioned_at_ship`: Jira source, running B1 `["PIX-1"]`; `add B1 PIX-9`; then `backlog_ship.main(["B1", "done", "--pr", "5"])` with gh and acli faked as in tests/scripts/test_backlog_ship_jira_469.py: an acli transition call names PIX-9.
- `test_help_lists_add`: `--help` output names `add`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Parser `add` after `skip`: positionals `batch` (upper-cased) and `issues` (one string, `pin_list` syntax), added to the `--plan` loop; `cmd_add` runs `add_issues` through `_main_only("add", ...)`. Checks in order: batch exists, state shipped, merged, ids parse, source match (no stored source: any form), skipped, held by any non-shipped batch (the target included). The source is `data.get("source", {}).get("tracker")`. Remove each added id from `outside` the way `backlog_state.skip_issue` treats it. Plural `them` for two or more ids. Add `add B <issues> (main only) adds issues to an unshipped batch (#1389)` to the module docstring.

### T4 backlog owed · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/backlog.py, tests/scripts/test_backlog_owed_1389.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 150 LOC, fast tests)
**Covers:** 6
**Consumes:** backlog_state.in_round (existing) · backlog._main_only (existing)
**Produces:** backlog.owed_items(data: dict) -> list · backlog.cmd_owed(a) -> int · batch record key filed: dict
  e.g. owed_items({"round": ["B1"], "batches": [{"id": "B1", "state": "shipped", "followups": ["fix a"], "unverified": ["check b (#3)"], "filed": {"f1": "#9"}}]}) -> [{"id": "B1.u1", "batch": "B1", "kind": "unverified", "text": "check b (#3)", "filed": None}, {"id": "B1.f1", "batch": "B1", "kind": "follow-up", "text": "fix a", "filed": "#9"}]
**Review Focus:** protocol, state: `test_owed_lists_two_batches`, `test_owed_filed_moves_line`, `test_owed_nothing`, `test_owed_skips_earlier_rounds`, `test_owed_filed_refusals`, `test_owed_filed_main_only`
**Test code (contracts):** tests/scripts/test_backlog_owed_1389.py (fixtures `bk`, `cli`, `load`; `data`/`shipped` helpers as in tests/scripts/test_backlog_status_rounds_406.py):
- `test_owed_lists_two_batches`: round `["B1", "B2"]`, B1 shipped `followups=["fix a"], unverified=["check b (#3)"]`, B2 shipped `undone=["main runs this: x"]`; `cli("owed")` exits 0 and prints exactly `owed: 3 open, 0 filed (sl backlog owed --filed ID=KEY marks one)`, `B1.u1 unverified: check b (#3)`, `B1.f1 follow-up: fix a`, `B2.d1 left undone: main runs this: x`.
- `test_owed_filed_moves_line`: then `cli("owed", "--filed", "B1.f1=#1450")` exits 0, prints `filed: B1.f1 -> #1450` and then the list: head `owed: 2 open, 1 filed (...)`, the two open lines, `filed:`, `B1.f1 follow-up: fix a -> #1450`; B1's `filed == {"f1": "#1450"}`; `--filed b2.d1=pix-7` stores `{"d1": "PIX-7"}` on B2; `--filed B1.u1=12` stores `"#12"`.
- `test_owed_nothing`: no items -> `owed: nothing in this round`.
- `test_owed_skips_earlier_rounds`: a shipped B0 outside `round` with a follow-up is not listed.
- `test_owed_filed_refusals` (exit 2, store unchanged): `B1.f9=#1` -> `refused: unknown item B1.f9; sl backlog owed lists the ids`; `B1.x1=#1` -> same message form; `B1.f1=bad key` -> `refused: not an issue key: bad key`; `B1.f1` (no `=`) -> `refused: --filed takes ID=KEY, such as B1.f1=#1450`.
- `test_owed_filed_main_only`: with `SUPERLITE_FLEET_WORKER=W3`, `--filed` -> `(2, "refused: sl backlog owed --filed runs only in the main session\n")`; plain `owed` still works there.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** owed_items walks `data["batches"]` in order, keeps `bs.in_round(data, b)`, and per batch the kinds in order unverified (`u`, key `unverified`), left undone (`d`, key `undone`), follow-up (`f`, key `followups`), ids 1-based. Output: head line, open items in owed_items order, then `filed:` and the filed items (`<line> -> KEY`) when any. `--filed` (`action="append"`) runs all marks in one `_main_only("owed --filed", ...)` update (the refusal text names `owed --filed`), batch id upper-cased, kind letter lower-cased; KEY `#N`/`N` stores `"#N"`, a Jira key stores it upper-cased. Add `owed` to the `--plan` loop and the module docstring (`owed lists the round's unverified items, left-undone steps and follow-ups; owed --filed ID=KEY marks one filed (#1389)`).

## Follow-up routing (backlog_run.py, backlog_brief.py)

**Probe entry:** none (record and CLI helpers need a backlog.json fixture; the named tests cover the cases)

### T5 follow-up routing · Complexity 4 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/backlog_run.py, skills/subagent-driven-development/scripts/backlog_brief.py, tests/scripts/test_followup_route_1389.py
**Components:** 2
**LOC owned:** 160
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3.5 min (2 components, about 160 LOC, fast tests)
**Covers:** 5
**Consumes:** backlog_run._shipped (existing) · backlog_brief.lead_brief (existing)
**Produces:** backlog_run.route_followups(batches: list, bid: str, texts: list) -> list · batch record key routed_followups: list[str] · backlog_brief.ROUTED_LINE: str
  e.g. route_followups([{"id": "B1", "state": "shipped", "files": ["a.py"]}, {"id": "B2", "state": "planned", "files": ["scripts/c.py"]}], "B1", ["fix scripts/c.py: x"]) -> [("B2", "planned", "scripts/c.py", "fix scripts/c.py: x")]
  e.g. route_followups(same batches, "B1", ["fix c.py later"]) -> [("B2", "planned", "scripts/c.py", "fix c.py later")]
  e.g. route_followups(same batches, "B1", ["fix abc.py"]) -> []
**Review Focus:** state, encoding: `test_route_examples`, `test_route_ambiguous_basename`, `test_route_skips_shipped_and_self`, `test_shipped_routes_to_planned_batch`, `test_shipped_reports_routable_running_batch`, `test_lead_brief_lists_routed_followups`, `test_lead_brief_unchanged_without_routed`
**Test code (contracts):** tests/scripts/test_followup_route_1389.py (fixtures `bk`, `put`, `get`, `run`, `running` from tests/scripts/test_backlog_run.py; `batch` from backlog_fixtures):
- `test_route_examples`: the three `e.g.` lines above; a text naming `scripts/c.py.bak` or `xscripts/c.py` gives `[]`; a text ending `scripts/c.py.` (sentence end) matches.
- `test_route_ambiguous_basename`: B2 `files=["a/c.py"]`, B3 `files=["b/c.py"]` (both planned): `"fix c.py"` gives `[]`; `"fix a/c.py"` gives the B2 tuple only.
- `test_route_skips_shipped_and_self`: a shipped B4 holding `scripts/c.py` and the shipping batch's own files give no tuple; one text naming files of B2 and B3 gives one tuple per batch, in batch order.
- `test_shipped_routes_to_planned_batch`: merged running B1 with `followups=["fix c.py"]`, planned B2 `files=["c.py"]`: `wait` prints `B1 follow-up: fix c.py` then `B1 follow-up routed: B2 (planned) holds c.py; its lead brief carries it`; B2's `routed_followups == ["B1: fix c.py"]`; a second `_shipped` of the same record adds no duplicate.
- `test_shipped_reports_routable_running_batch`: B2 running instead: the line is `B1 follow-up routable: B2 (running) holds c.py; sl backlog tell B2 --text T gives it to its lead` and B2 gets no `routed_followups`.
- `test_lead_brief_lists_routed_followups`: real `backlog_brief.lead_brief` for a batch with `routed_followups=["B1: fix c.py"]` holds the line `ROUTED_LINE + "B1: fix c.py."` right before the ROOT_DOC_RULE line.
- `test_lead_brief_unchanged_without_routed`: tests/scripts/test_backlog_brief_jira_208.py `test_github_lead_brief_unchanged` passes unchanged (run it).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** A path is named when it appears not preceded by `[\w./-]` and not followed by `[\w/-]` or `\.\w`; its basename (only for a path with `/`) counts the same way when exactly one file across the non-shipped batches other than `bid` has that basename. Per text and batch, the first file of `files` that matches gives the tuple. `_shipped` reads the batches from backlog.json, prints the routing lines right after the `follow-up` lines, and stores planned and parked targets' `routed_followups` (no duplicates) in one `bs.update`. ROUTED_LINE = "Follow-ups from shipped batches that name your files (fix one when the fix stays inside your batch's files and needs no new design decision, as a `Ruling: adjacent fix:` line in notes.md; main files the rest): "; the line joins `clean(x)` items with `; ` and ends with `.`.

## Docs

**Probe entry:** none (docs only)

### T6 docs · Complexity 2 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/backlog-main.md, skills/subagent-driven-development/backlog.md, docs/tools.md, tests/scripts/test_backlog_docs_1369_1389.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 60 LOC, fast tests)
**Covers:** 7
**Consumes:** none
**Produces:** none (docs)
**Review Focus:** `test_main_doc_names_new_lines`, `test_lead_doc_names_not_done_line`, `test_tools_doc_names_add_and_owed`
**Test code (contracts):** tests/scripts/test_backlog_docs_1369_1389.py:
- `test_main_doc_names_new_lines`: backlog-main.md holds `B jira KEY: <step> failed: <error>`, `jira KEY: no step failed, but it is not Done`, `B follow-up routed: B2 (planned) holds <file>; its lead brief carries it`, `B follow-up routable: B2 (running) holds <file>; sl backlog tell B2 --text T gives it to its lead`, `"$SL" backlog add B <issues>`, `"$SL" backlog owed`, `--filed B1.f1=#N`.
- `test_lead_doc_names_not_done_line`: backlog.md holds `jira KEY: no step failed, but it is not Done` and `Follow-up:`.
- `test_tools_doc_names_add_and_owed`: docs/tools.md holds `backlog add` and `backlog owed`.
- tests/scripts/test_backlog_rules_split_684.py and every tests/scripts/test_*docs* test stay green (run them).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Add sentences, never rewrite existing ones (the rules fixture pins them). backlog-main.md step 5, after the `B OPEN KEY` sentence: the jira lines main now sees (failure line or not-Done line); after the follow-up sentence: only lines starting `Follow-up:` count (list marker, bold or batch id allowed) and a wrapped line stays with its item; a left-undone step removing the batch's own worktree is dropped once the worktree and every path it removes are gone; the routed and routable lines (a planned or parked batch's next brief lists a routed follow-up, so main files no issue for it unless that batch ships it as a follow-up again). Step 7: `"$SL" backlog add B <issues>` (main only; an unshipped, unmerged batch; its merge closes or moves the issue; tell a running lead with `tell`), and `"$SL" backlog owed` (the round's unverified items, left-undone steps and follow-ups with ids `B1.u1`, `B1.d1`, `B1.f1`, also after a compaction) with `--filed B1.f1=#N` (main only) moving one to the `filed:` group. backlog.md Lead, after the Jira sentence: the not-Done line, and main sees both kinds in its wait output. docs/tools.md: the backlog row names `backlog add` and `backlog owed`.

## Review Focus

Package CLI/state scripts: app type CLI + file I/O; categories protocol (subcommand args, refusals, exit codes), state (backlog.json records under the lock, no duplicates on a second `_shipped`), encoding (note text with backticks, quotes, unicode), file (worktree paths, `~`, relative paths). Specific risks: a dropped left-undone item that was not done (compound commands); a duplicated jira line on main's paths; follow-up text matched to the wrong file by basename; `--filed` ids shifting after a late note.

## Self-review

Coverage: spec 1 (T1, T2), 2 (T2), 3 (T1), 4 (T3), 5 (T5), 6 (T4), 7 (T6). No placeholders. T3/T4 share backlog.py and T2/T5 share backlog_run.py: each pair has a hard edge. T1 and T2 meet only through the `jira_failed` record key (names-only).
