# B487: cut tests that pin a constant, repeat a skill size cap or repeat a docs pin (#1526, #1527)

**Goal:** each of the three skill size caps (SDD SKILL.md 13500, using-superlite SKILL.md 1500, brainstorming SKILL.md 10000) is asserted by one test only; four constant tests that another test already holds go; four duplicate docs test files go after their only-guard needles move to one existing test; no guard of a skill instruction is lost.
**Architecture:** test files only. No product code, doc or skill text changes.
**Tech stack:** Python 3.10+, pytest through `sl run_tests`.
**Spec:** docs/plans/2026-12-09-redundant-test-cleanup-b487.md (this file, section Design); issues #1526, #1527.
**Detail:** tests
**Wave0:** none
**Coverage:** off
**Edges:** hard

## Global constraints

- Files this batch may touch: the Owns lines below. Never edit docs/, skills/, agents/, hooks/ or commands/ (other batches hold some of them; this batch changes tests only).
- A cut keeps every assertion another test does not already hold. Never weaken a phrase assertion; only the size-cap clause, the constant test or the duplicate line the task names goes.
- When a cut leaves a test function with no assertion, delete the function. Delete an import, module constant, helper or local variable that nothing reads after the cut. A function whose name names only the cut cap gets the new name the task gives.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b487-redundant-test-cleanup/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

**#1526 constants (researcher R2):** test_fleet_remote_collect_997.py and _953.py `test_constants` are held by test_docs_b271_fleet.py (source literals `RETAKE_S = 120`, `POLL_S = 2`) and test_docs_b259_fleet.py (`WAIT_S = 45`); test_fleet_remote_brief_taken_971.py's are held by its own timing tests (`test_took_late_stop_record_through_sync` asserts 4000 ms for 3 syncs at `SYNC_POLL_S` 2; `test_took_settles_longer_for_a_write_worker` asserts `fio.SETTLE_MS + 30000`, the `SNAPSHOT_MS` value); test_fleet_roles_git_deny_784.py's `GIT_DENY` membership is held by `test_every_worker_role_denies_git_tree_commands` and `test_lean_argv_keeps_each_deny_name_once` (the deny-list order changes no behaviour). These four tests go.

**#1526 size caps (R2):** 32 sites: SDD 16, using-superlite 10, brainstorming 6. One stays per file: SDD in test_orchestrator.py `test_sdd_skill_cap_and_every_pinned_phrase` (beside `SDD_CAP` and `SDD_PINNED`), using-superlite in test_sl_form.py `test_using_superlite_under_cap` (`< 1500`), brainstorming in test_coverage_docs.py `test_brainstorming_points_at_the_pass`. test_orchestrator.py's stale guard `test_no_other_test_holds_the_sdd_cap` looks for `<= 11700`, a cap no test has held since B141; it now looks for `<= {SDD_CAP}`, so the one-site rule holds. test_orchestrator.py's duplicate line in `test_texts_state_the_hard_rule_plain_text_approval_and_the_small_form` and the `brain.count("AskUserQuestion") >= 1` clause go.

**#1527 docs tests (researcher R1):** a needle in a deleted file is held when another test asserts the same text in the same file, or a behaviour test runs the key or prints the text (the issue's rule). A needle in skills/**, commands/ or the docs/fleet.md `- Machine gate` line with neither home moves into an existing test. test_docs_580_fleet.py's fleet.md and fleet_state.py needles are held (test_fleet_resume_route_985.py, test_docs_b259_fleet.py); its fixing.md `plain git commit` moves. test_docs_lead_cap_748.py's needles (docs/config.md cap keys, commands/backlog.md, docs/fleet.md Machine gate) all move into test_docs_lead_cap_761.py, which already reads the same config section. test_docs_build_lead_699.py's docs/tools.md, docs/config.md and docs/experiments.md needles are held by behaviour tests (test_backlog_run_build_lead_699.py, test_run_config_build_699.py, test_backlog_brief_phase_699.py); its skills/subagent-driven-development/backlog.md pair moves. test_fleet_docs_578_579.py's three whole-paragraph pins (`count(s) == 1`) go; the clauses test_docs_b285_fleet.py, test_docs_b251.py and test_docs_fleet_stop_wait_1170.py do not hold move into test_docs_fleet_b243.py as clause needles.

Ruling: [scope] test_docs_fleet_b243.py stays and is not deleted: R1 found 7 of its 8 SDD fleet.md needles held by no other test of that file, and the issue's own rule keeps a docs test that is the only guard of a skill instruction; it drops its one held needle (test_docs_b251.py holds it) and takes the unheld test_fleet_docs_578_579.py clauses (lead's ruling).
Ruling: [scope] test_fleet_remote_recheckpoint_1494.py `test_constants` stays: no other test holds `RECHECKPOINT_S`, docs/fleet.md documents its 120 s, and the standing note asks each cut to name the test that holds its assertions (lead's ruling).
Ruling: the SDD cap stays in `test_sdd_skill_cap_and_every_pinned_phrase` (test_orchestrator.py:436), not line 140 as #1526 suggests: it sits beside `SDD_CAP` and `SDD_PINNED`, as B112 ruled, and its name says so; line 140's function is renamed (lead's ruling).
Ruling: adjacent fix: `test_no_other_test_holds_the_sdd_cap` checks for the live cap `<= {SDD_CAP}` instead of the stale `<= 11700` (lead's ruling).
Ruling: the three cap sites outside the batch's file list (test_fleet_hint_wording.py:32, test_feedback.py:283, test_docs_design_checks_1514.py:32) go too, since #1526's Verify asks for one site per skill file; no started batch holds them (lead's ruling).
Ruling: the moved #1527 needles live in test_docs_lead_cap_761.py (the issue's named target) and test_docs_fleet_b243.py, both in the batch's file list, rather than the closer test_fleet_docs_669.py or test_backlog_docs_716.py (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  C["constant tests 997, 953, 971, 784"] --> X["cut: held by b271, b259, timing and argv tests"]
  S["SDD cap x16"] --> O["test_orchestrator SDD_CAP"]
  U["using-superlite cap x10"] --> F["test_sl_form"]
  B["brainstorming cap x6"] --> V["test_coverage_docs"]
  G["guard: no other test holds SDD_CAP"] --> O
  D["docs tests 580, 748, 699, 578_579"] --> M["moved pins: 761, b243"]
```

## File structure

- T1: tests/scripts/test_fleet_remote_collect_997.py, test_fleet_remote_collect_953.py, test_fleet_remote_brief_taken_971.py, test_fleet_roles_git_deny_784.py (constant tests); tests/scripts/test_docs_1202_grant_record.py, test_docs_683.py, test_docs_684_stale.py, test_docs_affected_847.py, test_docs_b255_skill.py, test_docs_budget_corrections.py, test_docs_checker_600.py, test_docs_format_edit_1247.py, test_docs_opinion_tiers.py, test_docs_trailers_1218.py, test_sdd_scope_ruling_898.py, test_stale_tool_names_895.py (SDD cap sites).
- T2: tests/regression/test_using_superlite_start_first_1034.py, tests/regression/test_fleet_helper_dispatch_1325.py, tests/scripts/test_docs_contract.py, test_docs_inline_review_1386.py, test_isolation_wording.py, test_start_unattended.py, test_feedback.py, test_fleet_hint_wording.py, test_docs_941_brainstorming.py, test_question_cap_skill_849.py, test_docs_design_checks_1514.py (using-superlite and brainstorming cap sites).
- T3: tests/scripts/test_orchestrator.py (cap sites, duplicate lines, the guard).
- T4: tests/scripts/test_docs_lead_cap_761.py, tests/scripts/test_docs_fleet_b243.py (moved pins); deletes tests/scripts/test_docs_580_fleet.py, test_docs_lead_cap_748.py, test_docs_build_lead_699.py, test_fleet_docs_578_579.py.

## Task graph

```mermaid
flowchart LR
  T1[constant tests and SDD cap sites]
  T2[using-superlite and brainstorming caps]
  T3[test_orchestrator cleanup]
  T4[duplicate docs tests]
  %% taskgraph
  T1 -->|hard| T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T4 duplicate docs tests removed pins mov :t4, 0, 517s
  section lane 2
  T1 constant tests and SDD cap sites :t1, 0, 478s
  T3 test_orchestrator cap and duplicate c :t3, 478, 471s
  section lane 3
  T2 using-superlite and brainstorming cap :t2, 0, 474s
```

critical path: T1 → T3 (15.8 min) · peak width 3 · predicted build 15.8 min · predicted total ≈ 34.7 min

## Tests package

**Probe entry:** none (test files only; no runnable entry)
App type: test suite. Categories: none of deep, numeric, state or protocol; the risk is a lost guard, checked by the needle lists below.

### T1 constant tests and SDD cap sites · Complexity 2 · Est. context 30k
**Owns:** tests/scripts/test_fleet_remote_collect_997.py, tests/scripts/test_fleet_remote_collect_953.py, tests/scripts/test_fleet_remote_brief_taken_971.py, tests/scripts/test_fleet_roles_git_deny_784.py, tests/scripts/test_docs_1202_grant_record.py, tests/scripts/test_docs_683.py, tests/scripts/test_docs_684_stale.py, tests/scripts/test_docs_affected_847.py, tests/scripts/test_docs_b255_skill.py, tests/scripts/test_docs_budget_corrections.py, tests/scripts/test_docs_checker_600.py, tests/scripts/test_docs_format_edit_1247.py, tests/scripts/test_docs_opinion_tiers.py, tests/scripts/test_docs_trailers_1218.py, tests/scripts/test_sdd_scope_ruling_898.py, tests/scripts/test_stale_tool_names_895.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 2 min (1 component, about 60 LOC removed, fast tests)
**Covers:** Design
**Consumes:** none (test files only)
**Produces:** none (deletions only)
**Review Focus:** none (no deep, numeric, state or protocol case)
**Test code (verbatim):** none new; the edited files are the tests. After the edit these must hold: `grep -n "13500" <each owned docs file>` prints nothing; `grep -n "def test_constants\|def test_git_deny_constant" tests/scripts/test_fleet_remote_collect_997.py tests/scripts/test_fleet_remote_collect_953.py tests/scripts/test_fleet_remote_brief_taken_971.py tests/scripts/test_fleet_roles_git_deny_784.py` prints nothing; every remaining test in the 16 files passes.
**Steps:**
1. Delete these whole functions: `test_constants` in test_fleet_remote_collect_997.py, test_fleet_remote_collect_953.py and test_fleet_remote_brief_taken_971.py; `test_git_deny_constant` in test_fleet_roles_git_deny_784.py; `test_skill_within_cap` (test_docs_1202_grant_record.py); `test_sdd_cap` (test_docs_683.py); `test_skill_md_cap` (test_docs_684_stale.py); `test_skill_length_stays_near_today` (test_docs_budget_corrections.py); `test_sdd_cap_kept` (test_docs_format_edit_1247.py); `test_cap_holds` (test_sdd_scope_ruling_898.py); `test_skill_size` (test_stale_tool_names_895.py). Keep two blank lines between the remaining top-level definitions.
2. Delete only the `<= 13500` assert line in: test_docs_affected_847.py `test_sdd_step3_names_affected`; test_docs_b255_skill.py `test_step2_runs_base_skips_before_the_packet`; test_docs_checker_600.py `test_sdd_runs_the_checks_before_the_packet` and `test_sdd_names_worktree_preview_checks_1021`; test_docs_opinion_tiers.py `test_sdd_pointer_and_retry` (also delete its now unread `text = read(f"{SDD}/SKILL.md")` line); test_docs_trailers_1218.py `test_skill_under_cap`, renamed `test_skill_names_autocommit_trailers`.
3. Delete any import, constant or helper nothing reads any more (check each file; R2 found none, but check `SKILL`, `_text`, `_read`, `read` after the cut).
4. Run: `<abs sl> run_tests --fast <the 16 files> --task T1 --background`, then its `wait:` line: all pass. Run `uv run ruff check <the 16 files>`: clean.
**Notes:** the constants themselves stay in the scripts. Do not touch test_fleet_remote_recheckpoint_1494.py (its `test_constants` stays by ruling). Commit message names the holding tests: test_docs_b271_fleet.py (RETAKE_S, POLL_S), test_docs_b259_fleet.py (WAIT_S), test_took_late_stop_record_through_sync and test_took_settles_longer_for_a_write_worker (SYNC_POLL_S, SNAPSHOT_MS), test_every_worker_role_denies_git_tree_commands and test_lean_argv_keeps_each_deny_name_once (GIT_DENY), test_orchestrator.py test_sdd_skill_cap_and_every_pinned_phrase (the SDD cap).

### T2 using-superlite and brainstorming cap sites · Complexity 2 · Est. context 30k
**Owns:** tests/regression/test_using_superlite_start_first_1034.py, tests/regression/test_fleet_helper_dispatch_1325.py, tests/scripts/test_docs_contract.py, tests/scripts/test_docs_inline_review_1386.py, tests/scripts/test_isolation_wording.py, tests/scripts/test_start_unattended.py, tests/scripts/test_feedback.py, tests/scripts/test_fleet_hint_wording.py, tests/scripts/test_docs_941_brainstorming.py, tests/scripts/test_question_cap_skill_849.py, tests/scripts/test_docs_design_checks_1514.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 2 min (1 component, about 30 LOC removed, fast tests)
**Covers:** Design
**Consumes:** none (test files only)
**Produces:** none (deletions only)
**Review Focus:** none (no deep, numeric, state or protocol case)
**Test code (verbatim):** none new. After the edit: `grep -nE "< ?1500|<= ?1500|<= ?10000" <the 11 files>` prints nothing, and every remaining test in the 11 files passes.
**Steps:**
1. Delete these whole functions: `test_file_stays_under_cap_1034` (tests/regression/test_using_superlite_start_first_1034.py); `test_using_superlite_cap` (test_docs_contract.py); `test_using_superlite_within_limit` (test_isolation_wording.py); `test_using_superlite_stays_under_cap` (test_start_unattended.py); `test_skill_under_cap` (test_question_cap_skill_849.py). Keep two blank lines between the remaining top-level definitions.
2. Delete only the cap assert line in: tests/regression/test_fleet_helper_dispatch_1325.py `test_brainstorming_names_the_fleet_route` (`assert len(BRAIN) <= 10000`); test_docs_inline_review_1386.py `test_root_skill_names_inline_review` (`assert len(USING) < 1500`) and `test_bounded_path_names_review_and_packet` (`assert len(BRAIN) <= 10000`); test_docs_941_brainstorming.py `test_brainstorming_rules_941` (`assert len(text) <= 10000, len(text)`); test_docs_design_checks_1514.py `test_brainstorming_data_shape_first` (`assert len(text) <= 10000`, keep the writing-plans `< 11960` line in the other function); test_fleet_hint_wording.py `test_root_skill_under_cap` (`assert len(TEXT) < 1500`), renamed `test_root_skill_keeps_old_rules`.
3. test_feedback.py `test_using_superlite_names_kinds`: the line becomes `assert "--kind bug|slow|unclear|repeat|idea" in text`.
4. Delete any import, constant or helper nothing reads any more (check `re` and `ROOT` in test_start_unattended.py, `SKILL` in test_question_cap_skill_849.py, `USING` in the 1034 regression file; R2 found all still read).
5. Run: `<abs sl> run_tests --fast <the 11 files> --task T2 --background`, then its `wait:` line: all pass. Run `uv run ruff check <the 11 files>`: clean.
**Notes:** the kept sites are test_sl_form.py `test_using_superlite_under_cap` (`< 1500`) and test_coverage_docs.py `test_brainstorming_points_at_the_pass` (`<= 10000`); neither file is touched. Commit message names them.

### T3 test_orchestrator cap and duplicate cleanup · Complexity 2 · Est. context 30k
**Owns:** tests/scripts/test_orchestrator.py
**Components:** 1
**LOC owned:** 10
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1.5 min (1 component, about 10 LOC, fast tests)
**Covers:** Design
**Consumes:** none (test files only)
**Produces:** none (edits only)
**Review Focus:** none (no deep, numeric, state or protocol case)
**Test code (verbatim):** the guard after the edit:
```python
def test_no_other_test_holds_the_sdd_cap():
    here = Path(__file__).resolve().parent
    stale = [p.name for p in sorted(here.glob("test_*.py")) if p.name != Path(__file__).name and f"<= {SDD_CAP}" in p.read_text(encoding="utf-8")]
    assert not stale, stale
```
**Steps:**
1. `test_skill_size_caps_and_the_new_names` (about line 137): rename to `test_skills_name_both_orchestrators`; delete its two cap lines (`... "using-superlite" ... <= 2000` and `... "subagent-driven-development" ... <= SDD_CAP`); its line `assert brain.count("AskUserQuestion") >= 1 and "ONE \`AskUserQuestion\` call" in brain` becomes `assert "ONE \`AskUserQuestion\` call" in brain`.
2. `test_skills_mention_both_phases_and_keep_their_caps` (about line 276): rename to `test_skills_mention_both_phases`; delete its line `assert len((skills / "using-superlite" / "SKILL.md").read_text(encoding="utf-8")) <= 2000 and len(sdd) <= SDD_CAP`.
3. `test_texts_state_the_hard_rule_plain_text_approval_and_the_small_form` (about line 290): delete its last line `assert "ONE \`AskUserQuestion\` call" in brain and "Human orchestrator: I approve the plan before it runs" in brain` (step 1's function holds both phrases).
4. Keep `test_sdd_skill_cap_and_every_pinned_phrase` and `SDD_CAP` unchanged: the one SDD cap site.
5. Replace `test_no_other_test_holds_the_sdd_cap`'s body with the verbatim code above (`"<= 11700"` becomes `f"<= {SDD_CAP}"`).
6. Run: `<abs sl> run_tests --fast tests/scripts/test_orchestrator.py --task T3 --background`, then its `wait:` line: all pass (the guard passes only with T1's edits in the tree). Run `uv run ruff check tests/scripts/test_orchestrator.py`: clean.
**Notes:** T1 must be committed first: the guard reads T1's files.

### T4 duplicate docs tests removed, pins moved · Complexity 2 · Est. context 32k
**Owns:** tests/scripts/test_docs_lead_cap_761.py, tests/scripts/test_docs_fleet_b243.py, tests/scripts/test_docs_580_fleet.py, tests/scripts/test_docs_lead_cap_748.py, tests/scripts/test_docs_build_lead_699.py, tests/scripts/test_fleet_docs_578_579.py
**Components:** 2
**LOC owned:** 70
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 2.5 min (2 components, about 70 LOC, fast tests)
**Covers:** Design
**Consumes:** none (test files only)
**Produces:** none (test files only)
**Review Focus:** none (no deep, numeric, state or protocol case)
**Test code (verbatim):** test_docs_lead_cap_761.py: replace the first line (the docstring) with the docstring below, add the three constants after `CONFIG = ...`, and append the five functions at the end of the file:
```python
"""Lead-cap and backlog docs: backlog-main.md, docs/tools.md, docs/config.md, commands/backlog.md and docs/fleet.md (#748, #761),
plus the SDD backlog.md and fixing.md pins moved from deleted duplicate docs tests (#1527)."""

CMD = (ROOT / "commands" / "backlog.md").read_text(encoding="utf-8")
FLEET_DOC = (ROOT / "docs" / "fleet.md").read_text(encoding="utf-8")
SDD = ROOT / "skills" / "subagent-driven-development"


def test_config_names_cap_keys():  # from test_docs_lead_cap_748.py (#1527)
    sec = CONFIG.split("\n## Lead cap\n")[1].split("\n## ")[0]
    for w in ("room", "lead_units", "leads_per_repo", "leads_per_machine", "lead_weekly_max", "fixed cap 2", "cap:"):
        assert w in sec, w


def test_backlog_command_no_fixed_cap():  # from test_docs_lead_cap_748.py (#1527)
    assert "capped at 2" not in CMD and "cap:" in CMD and "--cap N" in CMD


def test_fleet_doc_machine_gate_points_to_config():  # from test_docs_lead_cap_748.py (#1527)
    line = next(ln for ln in FLEET_DOC.splitlines() if ln.startswith("- Machine gate"))
    assert "docs/config.md" in line and "room" in line


def test_lead_skill_names_the_build_lead():  # from test_docs_build_lead_699.py (#1527)
    t = (SDD / "backlog.md").read_text(encoding="utf-8")
    assert "lead.build_model" in t and "Status: DONE planned: <plan>" in t


def test_fixing_names_the_plain_commit():  # from test_docs_580_fleet.py (#1527)
    assert "plain git commit" in (SDD / "fixing.md").read_text(encoding="utf-8")
```
test_docs_fleet_b243.py, the whole new file:
```python
"""SDD fleet.md names the gate refusal, the bounded override, the usage fallback, the unsent brief and the waits-on suffix (B243: #902, #909, #903),
and the one-call spawn, the BUSY wait line and the reported, dead and stop texts (#578, #579; moved from test_fleet_docs_578_579.py, #1527)."""
from pathlib import Path

FLEET = (Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "fleet.md").read_text()

# Held elsewhere, so not here: "`findings=N` of a research or writer worker is its answer" (test_docs_b251.py), the missing-brief
# and failed-send clause (test_docs_b285_fleet.py), the send, resume, status and freeze-stop clauses (test_docs_b251.py,
# test_docs_fleet_stop_wait_1170.py).
PHRASES = (
    "--over-limit --max-workers N --min-swap-free-mb M",
    "gave up after",
    "a waiting review spawn",
    "accounts skipped:",
    "using its reading from",
    "BLOCKED: Wn L not sent (brief not taken after one resend)",
    " waits on <command>",
    "One call does all three: `fleet spawn --role R [--tier T] --brief <abs file> [--label L] --wait [--timeout 540000] --plan $PLAN`",
    "`BUSY Wn Wm (reported: Wk <json>)` lists the workers still running and names this call's finishers",
    "`--timeout` is in ms (a bare number under 1000 is read as seconds; `540s` and `9m` work too)",
    "Each report is returned once: `Wn <label> already collected: <json>` means another wait got it.",
    "`reported` means the turn ended and `fleet wait Wn` collects it (`fleet report Wn` reads it first)",
    "`dead` (also `Wn <label> DEAD` from wait) means its agent is gone: the line names the fresh `fleet spawn`",
    "`fleet stop Wn` or `--all` closes them.",
)


def test_fleet_md_names_its_texts():
    for phrase in PHRASES:
        assert phrase in FLEET, phrase
```
**Steps:**
1. Write test_docs_fleet_b243.py as above and edit test_docs_lead_cap_761.py as above.
2. Delete the files test_docs_580_fleet.py, test_docs_lead_cap_748.py, test_docs_build_lead_699.py and test_fleet_docs_578_579.py (`git rm`).
3. Run: `<abs sl> run_tests --fast tests/scripts/test_docs_lead_cap_761.py tests/scripts/test_docs_fleet_b243.py tests/scripts/test_docs_b259_fleet.py tests/scripts/test_fleet_resume_route_985.py tests/scripts/test_docs_b251.py tests/scripts/test_docs_b285_fleet.py tests/scripts/test_docs_fleet_stop_wait_1170.py tests/scripts/test_backlog_run_build_lead_699.py tests/scripts/test_run_config_build_699.py --task T4 --background`, then its `wait:` line: all pass. Run `uv run ruff check tests/scripts/test_docs_lead_cap_761.py tests/scripts/test_docs_fleet_b243.py`: clean.
**Notes:** a moved needle that fails means the doc changed since R1 read it: report NEEDS_CONTEXT with the needle; never edit a doc. Commit message names, per deleted file, the tests that hold its other needles (Design section).

## Review Focus

Tests package: no product code; the review checks that every cut assertion is held by the named test and that each skill file keeps exactly one size-cap site (`grep -rnE "len\(.*\)\s*<=?\s*(1500|10000|13500|SDD_CAP)" tests/`: three lines).

## Self-review

Coverage: #1526 constants (T1), SDD caps (T1, T3), using-superlite and brainstorming caps (T2, T3), test_orchestrator duplicates (T3); #1527 (T4). No placeholders. No two tasks share a file. Edge T1 -> T3: T3's guard reads T1's files.
