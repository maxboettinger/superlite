# B514: ship waits exit 0, owed --done takes unverified ids

**Goal:** `sl backlog ship` returns its normal `WAIT:` and `RERUN:` results with exit 0 (#1597), and `sl backlog owed --done` marks an unverified step verified (#1615).
**Architecture:** two independent edits in the backlog CLI (backlog_ship.py exit codes; backlog.py owed marks plus the status count in backlog_state.py and the reset keys in backlog_undo.py), then one docs task.
**Tech stack:** Python 3 stdlib, pytest; scripts under skills/subagent-driven-development/scripts/, tests under tests/scripts/.
**Spec:** .superlite/design.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Target-min:** 11

Global constraints:
- Every `WAIT:` and `RERUN:` text stays byte-identical; only its exit code changes from 4 to 0.
- RED (6), CONFLICT (5), BLOCKED (3) and refused (2) keep their codes and texts.
- New batch key for verified unverified steps: `unverified_done` (a list of step texts, like `undone_done`).
- Refusal text for `owed --done` on a follow-up id: `--done takes a left-undone or unverified id such as B1.d1 or B1.u1`.
- Owed hint text (header and argparse help): `--done ID marks a left-undone or unverified step done`.
- Standing note: run only the touched test files locally (`sl run_tests --fast <files>`); never the whole pytest suite on this Mac.

Ruling: no new blocking flag for #1597: `lock` already waits inside one call up to `--wait 500` s, under the 600 s Bash cap, and keeps its queue place between calls; a bare `--wait` waits without a limit (because spec 2.3).
Ruling: exit 4 is retired, not kept for a flag: R1 found no code that reads exit 4 of `sl backlog ship`, only docs and test asserts (because the harness logs any nonzero exit as a tool error).
Ruling: `--done` takes unverified ids, no new `--verified` flag (because one flag for one mark keeps `owed`'s listing and counts as they are).
Ruling: adjacent fix: the shipped row's `unverified=K` leaves out items marked done, filed or dropped, as `undone=N` does (because a verified step must not still count as unverified).

```mermaid
flowchart LR
  lead["lead: sl backlog ship B lock|merge"] --> ship["backlog_ship.py _acquire/_merge"]
  ship -->|"WAIT:/RERUN: exit 0"| lead
  main["main: sl backlog owed --done B1.u1"] --> owed["backlog.py _mark_done"]
  owed --> state["backlog.json batch key unverified_done"]
  state --> items["backlog.py owed_items: done"]
  state --> status["backlog_state.py status_lines: unverified=K"]
  undo["backlog_undo.py reset"] -->|clears| state
```

## File structure

- skills/subagent-driven-development/scripts/backlog_ship.py: ship steps; WAIT and RERUN exit codes.
- skills/subagent-driven-development/scripts/backlog.py: `owed` marks and listing.
- skills/subagent-driven-development/scripts/backlog_state.py: status rows and counts.
- skills/subagent-driven-development/scripts/backlog_undo.py: batch keys a reset clears.
- docs/tools.md, skills/subagent-driven-development/backlog.md, backlog-main.md: the documented behaviour.

```mermaid
flowchart LR
  T1[ship waits exit 0]
  T2[owed done unverified]
  T3[docs]
  %% taskgraph
  T1 --> T3
  T2 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 owed --done takes unverified ids :t2, 0, 1016s
  T3 Docs for ship waits and owed unverifi :t3, 1016, 922s
  section lane 2
  T1 Ship waits exit 0 :t1, 0, 925s
```

critical path: T2 → T3 (32.3 min) · peak width 2 · predicted build 32.3 min · predicted total ≈ 60.8 min (target ✗ 11.0)

## Ship (#1597)

**Probe entry:** `sl backlog ship B1 lock --wait 0` with the lock held by a live lead.

### T1 Ship waits exit 0 · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/backlog_ship.py, tests/scripts/test_backlog_ship.py, tests/scripts/test_backlog_ship_587_588.py, tests/scripts/test_backlog_ship_stuck_1291.py, tests/scripts/test_backlog_ship_from_main.py
**Covers:** 2
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** backlog_ship._out(rc: int, text: str) -> int (existing)
**Produces:** none (exit codes of `sl backlog ship` only: WAIT and RERUN return 0)
**Review Focus:** `test_lock_waits_for_a_live_holder_and_takes_over_a_dead_one`: WAIT returns 0; `test_merge_timeouts_red_checks_and_release`: RERUN 0, RED still 6
**Test code (contracts):** flip every exit-4 expectation for a WAIT or RERUN result to 0 and leave the text as is:
- test_backlog_ship.py: line 56 `(4, "WAIT: ship lock held by B2 ...")` -> `(0, ...)`; line 140 `(4, f"RERUN: sl backlog ship B1 merge (run {k} of 5)\n")` -> `(0, ...)`.
- test_backlog_ship_587_588.py: lines 74 and 78 (WAIT), 85, 93, 101, 111 (RERUN) -> 0; line 110 `rc == 4 and ...` -> `rc == 0 and ...`.
- test_backlog_ship_stuck_1291.py: lines 56 and 63 (RERUN) -> 0.
- test_backlog_ship_from_main.py: line 101 (WAIT), 109, 112, 174 (`rc == 4` -> `rc == 0`), 188 (RERUN) -> 0.
- A `"maxapp ship": (4, ...)` fake reply is maxapp's own timeout code: it stays 4.
**Steps:** 1 edit the expectations, 2 `sl run_tests --fast` on the four files: FAIL (rc 4), 3 in backlog_ship.py change the three `_out(4, ...)` calls (WAIT in `_acquire`, both RERUN lines in `_merge`) to `_out(0, ...)` and the module docstring: line 14 becomes `Exit 0 done, or a wait when the last line starts WAIT: or RERUN: (run the same command again, #1597), 2 refused, 3 BLOCKED, 5 CONFLICT, 6 RED. Stdlib only.`, 4 run: PASS.
**Notes:** `merge`'s inner `if rc == 4:` reads maxapp ship's code and stays. `grep -n "_out(4" backlog_ship.py` must print nothing after step 3.

## Owed (#1615)

**Probe entry:** `sl backlog owed --done B1.u1` in a main session with B1 shipped and `unverified: ["check a (#3)"]`.

### T2 owed --done takes unverified ids · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/backlog.py, skills/subagent-driven-development/scripts/backlog_state.py, skills/subagent-driven-development/scripts/backlog_undo.py, tests/scripts/test_backlog_owed_done_1377.py, tests/scripts/test_backlog_owed_1389.py, tests/scripts/test_backlog_owed_drop_1411.py, tests/scripts/test_backlog_owed_verified_1615.py
**Covers:** 3
**Components:** 3
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** backlog.owed_items(data: dict) -> list[dict] (existing) · backlog_state._undone_ids(b: dict) -> list[str] (existing) · backlog_undo.CLEARED (existing)
**Produces:** backlog_state._unverified_ids(b: dict) -> list[str]
  e.g. _unverified_ids({"id": "B1", "unverified": ["a", "b", "c"], "unverified_done": ["a"], "filed": {"u2": "#5"}}) -> ["B1.u3"]
  e.g. _unverified_ids({"id": "B2", "unverified": ["a"], "dropped": {"u1": "gone"}}) -> []
**Review Focus:** `test_done_marks_unverified_step`; `test_status_unverified_count_skips_marked`
**Test code (contracts):** new file tests/scripts/test_backlog_owed_verified_1615.py, reusing `bk`, `cli`, `load` from test_backlog_cli and `data`, `shipped`, `seed`, `main_session` from test_backlog_owed_1389 (as test_backlog_owed_done_1377.py does); seed `shipped("B1", unverified=["check a (#3)", "check b (#4)"], undone=["x"])`, `round=["B1"]`:
- `test_done_marks_unverified_step`: `owed --done b1.U2` -> rc 0, `"done: B1.u2: check b (#4)"` in out; batch B1 `unverified_done == ["check b (#4)"]`, `unverified` unchanged, no `undone_done` key.
- `test_done_unverified_twice_no_duplicate`: two `--done B1.u2` calls -> `unverified_done == ["check b (#4)"]`.
- `test_owed_lists_verified_under_done`: after `--done B1.u1`, `owed` prints first line `HEAD.format(2, 0, 1)` (the new hint), then `B1.u2 unverified: check b (#4)`, `B1.d1 left undone: x`, `done:`, `B1.u1 unverified: check a (#3)`.
- `test_done_mixes_kinds_in_one_call`: `owed --done B1.u1 --done B1.d1` -> rc 0, both marks stored.
- `test_status_unverified_count_skips_marked`: batch `shipped("B1", unverified=["a", "b", "c"], unverified_done=["a"], filed={"u2": "#5"})` -> `bs.status_lines(data(...))` row for B1 holds ` unverified=1` and not ` unverified=3`; `bs._unverified_ids` gives the two e.g. results above.
- `test_reset_clears_unverified_done`: `"unverified_done" in backlog_undo.CLEARED`.
Existing tests: in test_backlog_owed_done_1377.py, test_backlog_owed_1389.py and test_backlog_owed_drop_1411.py replace `--done ID marks a left-undone step done` with `--done ID marks a left-undone or unverified step done` in HEAD and HINT; `test_done_refuses_other_kinds` (`--done B1.f1`) now expects `--done takes a left-undone or unverified id such as B1.d1 or B1.u1`.
**Steps:** 1 write the new tests and edit the existing ones, 2 run the four files: FAIL, 3 implement: `_mark_done` maps kind `left undone` to key `undone_done` and `unverified` to `unverified_done`, else raises the new refusal; `owed_items` sets `done` for letter u from `unverified_done`; the header hint and the `owed` subparser help get the new hint text; `_unverified_ids` mirrors `_undone_ids` with letter u and key `unverified_done`, and the shipped row's `("unverified", ...)` count uses it; add `"unverified_done"` to backlog_undo.CLEARED; update `_mark_done`'s docstring and the module docstring's owed clause, 4 run: PASS.
**Notes:** the `undone:` status line stays left-undone only. `--done` stays main only through `_main_only`.

## Docs

**Probe entry:** none (prose; doc tests pin it).

### T3 Docs for ship waits and owed unverified · Complexity 1 (O-1) · Est. context 30k
**Owns:** docs/tools.md, skills/subagent-driven-development/backlog.md, skills/subagent-driven-development/backlog-main.md, tests/scripts/fixtures/rules_684/backlog.txt, tests/scripts/test_backlog_docs.py, tests/scripts/test_docs_backlog_1386.py, tests/scripts/test_docs_b411_tools.py, tests/scripts/test_docs_ship_owed_b514.py
**Covers:** 4
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Consumes:** none (prose)
**Produces:** none (docs)
**Review Focus:** `test_backlog_md_exit_codes`; `test_no_backlog_rule_lost`
**Test code (contracts):** new file tests/scripts/test_docs_ship_owed_b514.py:
- `test_backlog_md_exit_codes`: backlog.md holds `- Exit codes: 0 done, or a wait when the last line starts \`WAIT:\` or \`RERUN:\` (run the same command again; #1597), 2 refused, 3 BLOCKED, 5 CONFLICT, 6 RED.` and `A \`WAIT:\` line (exit 0) means wait and run it again.`; neither backlog.md nor backlog-main.md holds `exit 4`.
- `test_backlog_main_wait_and_owed`: backlog-main.md holds `A \`WAIT:\` or \`RERUN:\` line (exit 0) means run it again, or add a bare \`--wait\` to queue until the ship lock is free.` and `` `"$SL" backlog owed --done B1.u1` marks an unverified step main verified live ``.
- `test_tools_rows`: docs/tools.md holds `is a healthy wait (a \`RERUN:\` line, exit 0, up to 30, not counted toward the 5 runs)`, `a \`WAIT:\` or \`RERUN:\` line exits 0 (#1597)` and `` `owed --done` also takes an unverified id (`B1.u1`) main verified live, and the shipped row's `unverified=K` leaves out items marked done, filed or dropped (#1615) ``.
Edits: backlog.md line 36 `exit 4 means wait and rerun.` -> `A \`WAIT:\` line (exit 0) means wait and run it again.`; line 41 -> the exit-code line above. backlog-main.md line 18 `exit 4 is WAIT or RERUN: run it again, ...` -> the sentence above; line 19 after `` `"$SL" backlog owed --done B1.d1` marks a left-undone step done (main only; prints `done: B1.d1: <text>`). `` add `` `"$SL" backlog owed --done B1.u1` marks an unverified step main verified live (main only, #1615). ``. docs/tools.md line 114: `is a healthy wait (exit 4, up to 30, ...)` -> the text above, and after `each \`WAIT:\` line names \`queue place N of M\`` insert `; a \`WAIT:\` or \`RERUN:\` line exits 0 (#1597)`; line 110 after `` `owed` lists them under `done:`) `` insert `; ` plus the #1615 text above. Pins: test_docs_backlog_1386.py line 22 and test_backlog_docs.py line 14 (`"exit 4"` -> `"exit 0"`) follow the new sentences; test_docs_b411_tools.py line 63 `"is a healthy wait (exit 4"` -> `"is a healthy wait (a \`RERUN:\` line"`. Fixture: replace each old sentence in rules_684/backlog.txt (lines 64, 109 and the `owed --done B1.d1` sentence) by the sentences `rule_sentences` now splits from the new text.
**Steps:** 1 write test_docs_ship_owed_b514.py and edit the pins, 2 run them: FAIL, 3 edit the docs and fixture, 4 run the five test files plus tests/scripts/test_backlog_rules_split_684.py and tests/scripts/test_docs_b411_backlog.py: PASS.
**Notes:** long lines: edit with exact string replacement. commands/backlog.md stays unchanged.

## Review Focus

- backlog_ship (CLI, categories: protocol): `test_lock_waits_for_a_live_holder_and_takes_over_a_dead_one` WAIT exit 0; `test_merge_timeouts_red_checks_and_release` RERUN 0 and RED 6; `test_from_main_waits_for_another_batch` WAIT 0 from main.
- backlog owed (CLI, categories: state): `test_done_marks_unverified_step`; `test_done_refuses_other_kinds` keeps writing nothing; `test_status_unverified_count_skips_marked`; `test_reset_clears_unverified_done`.

## Self-review

Coverage: spec 2 -> T1, 3 -> T2, 4 -> T3. No placeholders. T1 and T2 share no file; T3 waits for both because its docs describe their output.
