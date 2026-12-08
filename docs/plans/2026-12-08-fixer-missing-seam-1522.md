# B477: a fixer's missing-seam NOT_FIXED is a plan gap, not a failed round (#1522)

**Goal:** Fixers learn the closest-seam rule of `superlite:test-driven-development` (Bugfixes) from their own agent file and their fix brief, and the coordinator treats a `NOT_FIXED` whose reason starts `missing seam:` as a plan gap (add the seam or defer the fix) instead of a failed round that climbs Sonnet, Sonnet-high and Opus.
**Architecture:** prompt text plus one brief string. T1 adds one `Seams` paragraph and one report sentence to the three fixer agent files. T2 appends one sentence to the fix brief's `Per finding:` line (`findings.shared_lines`, so task and coordinator briefs both carry it), widens the `findings dismiss` help to name a deferred fix, and adds the escalation sentence, a `**Missing seam:**` bullet and a line-58 sentence to fixing.md.
**Tech stack:** Markdown agent and skill files, Python 3 stdlib (findings.py), pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-08-fixer-missing-seam-1522.md (this file, section Design; issue #1522).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: agents/fixer-sonnet.md, agents/fixer-sonnet-high.md, agents/fixer-opus.md, skills/subagent-driven-development/fixing.md, skills/subagent-driven-development/scripts/findings.py, the three new test files of T1, T2 and T3, and (T3 only, round 2) skills/subagent-driven-development/fleet.md and tests/scripts/test_docs_finding_quote.py. Never edit agents/package-reviewer.md, SKILL.md, plan_tools.py, run_tests.py, commit_task.py, incident.py, docs/tools.md or any other file.
- These tests stay green unchanged: tests/scripts/test_fixer_red_run_b59.py, test_fixer_doc_only_b43.py, test_fixer_foreground_b26.py, test_fixer_scratch_1462.py, test_fixer_outside_run_485.py, test_fixer_commit_wording.py, test_fixer_coordinator_b94.py, test_fleet_roles_docs.py, test_worker_format_own_files_568.py, test_fixer_red_brief_b65.py, test_findings_brief_603.py, test_findings_brief_text_1243.py, test_fixer_brief_checkpoint_670.py, test_fixing_doc_603.py, test_docs_941_coordinator.py; test_docs_finding_quote.py stays green with T3's one edited assertion.
- No formatter runs on any file (B416; superlite names no format command).
- Standing note from main: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b477-fixer-missing-seam-not-fixed/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

Today `skills/test-driven-development/SKILL.md` (Bugfixes) holds the closest-seam rule: test at the bug's call site; a missing seam there means the closest seam that fails on the unfixed code, named for the orchestrator on the `FIXED` line before `- red:`; no seam fails first means no fix and a `NOT_FIXED` naming the missing seam with the reproduction. No fixer reads it: the fixer agent files, the fix brief and fixing.md do not name it, and fixing.md:21 and :58 count every `NOT_FIXED` as a failed round, so a missing seam climbs all three tiers.

**T1, fixer agent files.** Each of agents/fixer-sonnet.md, fixer-sonnet-high.md and fixer-opus.md gets this paragraph (one line, the same in all three) between its NOT_FIXED paragraph (the line before `Rules:`) and `Rules:`, with one blank line on each side. Exact text (S1):

```text
Seams (the Bugfixes rule of `superlite:test-driven-development`): put each regression test at the seam where the bug happens, its call site. When that seam is missing, test at the closest seam that fails on the unfixed code for the same defect, and name the missing seam before the red part: `FIXED - <finding> - missing seam: <seam> - red: <summary line>`. When no seam fails first, make no fix: report `NOT_FIXED - <finding> - missing seam: <seam>; evidence: <your reproduction>`. The coordinator takes that line as a plan gap: it adds the seam or defers the fix, and no higher tier retries it.
```

The Report paragraph (last line of each file) gets one more sentence, after `Never leave a finding off the list.` and one space (S2):

```text
A missing seam uses the two forms of the Seams paragraph.
```

**T2, fix brief and coordinator rules.**

findings.py `shared_lines`: the `Per finding:` string ends with `` `- red: tests (fast): 0 passed, 1 failed`. ``; append one space and this sentence to that same list element, so no brief gains a line (S3):

```text
Seams (`superlite:test-driven-development`, Bugfixes): test at the bug's call site; when that seam is missing, test at the closest seam that fails on the unfixed code and put `- missing seam: <seam>` before the `- red:` part; when no seam fails first, make no fix and report `NOT_FIXED - <finding> - missing seam: <seam>; evidence: <reproduction>` (a plan gap the coordinator rules on).
```

findings.py docstring: the line `findings.py dismiss FP --ruling TEXT --plan P     record that finding FP is not a defect (ledger row + progress ruling)` keeps its start and column and ends `record that finding FP needs no fix in this run: no defect, or a deferred fix (ledger row + progress ruling)` (S4). The `dismiss` subparser help becomes `record a finding fingerprint as no defect or as a deferred fix` (S5).

fixing.md, the `- **Escalation:**` bullet (line 21): append one space and (S6):

```text
A `NOT_FIXED` whose reason starts `missing seam:` is no failed round: log no incident and move no tier up, since a stronger model cannot add a seam the plan lacks (**Missing seam** below).
```

fixing.md, a new line right after the Escalation bullet (S7):

```text
- **Missing seam:** a fixer reports `NOT_FIXED - <finding> - missing seam: <seam>; evidence: <reproduction>` when no seam fails first on the unfixed code (`superlite:test-driven-development`, Bugfixes). It is a plan gap and a scope choice: a human orchestrator is asked, an AI orchestrator writes a `Ruling: [scope]` line. Add the seam: a plan task builds it (patch the plan, lint, dispatch, as for a FIX task); once that task is committed, route the same report again, and `findings route` keeps the finding's id and tier. Defer the fix: `"$SL" findings dismiss <fp> --ruling "deferred: missing seam <seam>" --plan PLAN`, so no later round routes it one tier up, and the ruling names the seam in the closing message.
```

fixing.md, the line containing `Notes still marked NOT_FIXED after the last tier` (line 58): append one space and (S8):

```text
A missing-seam NOT_FIXED skips the later tiers: **Missing seam** rules it at once.
```

Ruling: state the rule in the fixer's own files and brief, naming the TDD skill as its source, instead of telling fixers to load the skill: a fixer round keeps to its note plus the spans it names (fixing.md, about 10-20k), and the rule is three sentences (lead's ruling).
Ruling: a deferred missing-seam fix is closed with `findings dismiss` and a `deferred:` ruling, and the dismiss help names that use: a dismissed fingerprint is the one ledger state that stops a later review round from routing the same finding one tier up (findings.py `_screen`); no new subcommand (lead's ruling).
Ruling: the fixer paragraph goes before `Rules:`, not next to the `- Red run first:` bullet, because test_fixer_red_run_b59.py pins that bullet's two neighbours; the report sentence goes after `Never leave a finding off the list.`, since test_fixer_red_run_b59.py and test_fixer_doc_only_b43.py pin the report text before it (lead's ruling).
Ruling: skills/subagent-driven-development/fleet.md keeps `DISMISSED ...` (ruled no defect earlier): test_docs_finding_quote.py pins that text and fixing.md is the escalation rule's home (lead's ruling).
LAYERS: unit, headless, evals

## Design, round 2 (plan pass)

The plan pass (astra, sol) showed that a fixer's open finding reaches the coordinator through its JSON report, and `findings route` of that report treats it as a repeat one tier up (`_screen`, `elif old:`), so the prose rule alone still lets a missing seam climb. Round 2 makes route hold it, adds the doc-only and same-defect limits, and replaces "route the same report again" with the finding's own fix-note brief.

New Seams paragraph of the three fixer files, replacing S1 whole (S1b):

```text
Seams (the Bugfixes rule of `superlite:test-driven-development`), for a fix that needs a regression test: put the test at the seam where the bug happens, its call site. When that seam is missing, test at the closest seam that fails on the unfixed code for the same defect, and name the missing seam before the red part: `FIXED - <finding> - missing seam: <seam> - red: <summary line>`. When no seam fails first for that defect, make no fix: report `NOT_FIXED - <finding> - missing seam: <seam>; evidence: <your reproduction>`, and in your JSON report keep that finding's file, line and quote and start its `problem` with `missing seam: <seam>`. The coordinator takes it as a plan gap: it adds the seam or defers the fix, and no higher tier retries it.
```

New brief sentence, replacing S3 whole in `shared_lines` (S3b):

```text
Seams (`superlite:test-driven-development`, Bugfixes), for a fix that needs a regression test: test at the bug's call site; when that seam is missing, test at the closest seam that fails on the unfixed code for the same defect and put `- missing seam: <seam>` before the `- red:` part; when no seam fails first, make no fix, report `NOT_FIXED - <finding> - missing seam: <seam>; evidence: <reproduction>` and start that finding's JSON `problem` with `missing seam:` (a plan gap the coordinator rules on).
```

New fixing.md Missing seam bullet, replacing S7 whole (S7b):

```text
- **Missing seam:** a fixer reports `NOT_FIXED - <finding> - missing seam: <seam>; evidence: <reproduction>` when no seam fails first on the unfixed code (`superlite:test-driven-development`, Bugfixes). Route its report as any other: `findings route` prints `PLAN GAP <fp> <id> ...` on stderr for that finding and writes it no brief. It is a plan gap and a scope choice: a human orchestrator is asked, an AI orchestrator writes a `Ruling: [scope]` line. Add the seam: a plan task builds it (patch the plan, lint, dispatch, as for a FIX task; a run without a plan builds it as inline work); once it is committed, and before the next review round, write `.superlite/briefs/fix-<id>.md` (the `sl` path, `Tn`, the finding id, where the seam is now and "read `.superlite/fixes/<id>.md` first") and send it at the tier that reported the gap. Defer the fix: `"$SL" findings dismiss <fp> --ruling "deferred: missing seam <seam>" --plan PLAN` with the `PLAN GAP` line's fp (a finding with no ledger row, such as a probe failure, gets the ruling alone), and the ruling names the seam and the reproduction in the closing message.
```

fixing.md `- **Repeats:**` bullet: append one space and (S9):

```text
A repeat of a `PLAN GAP` finding keeps its tier and is no failed round.
```

skills/subagent-driven-development/fleet.md line 28: `` `DISMISSED ...` (ruled no defect earlier). `` becomes (S10):

```text
`DISMISSED ...` (ruled no defect or deferred earlier; the line names the ruling), `PLAN GAP ...` (a fixer's missing-seam finding: no fixer; `fixing.md` **Missing seam**).
```

findings.py route contract (T3):
- A screened finding whose `problem`, stripped and lowercased, starts with `missing seam:` and whose fingerprint is not dismissed is a plan gap: it gets no brief and no `fixer` line; it keeps the id and the tier (no raise) of the newest ledger row of its fingerprint, if any; stderr gets `PLAN GAP <fp> <id or -> <file>:<line> - <problem> from <label>`; the ledger gets a row with state `plan-gap`.
- A finding whose newest ledger row of its fingerprint has state `plan-gap` routes at that row's tier or its own, whichever is higher, with no raise, and keeps `repeat of <id>`.
- `main`'s `findings: none routed (u unverified, d dismissed)` line adds `, g plan gap` (g = 1) or `, g plan gaps` only when g > 0.
- `findings dismiss` of a plan-gap fingerprint works as today (the fingerprint has a ledger row).
- The module docstring names the `PLAN GAP ...` stderr line next to `DISMISSED ...`.

Ruling: findings route, not prose alone, holds a missing-seam finding: the fixer's open finding reaches route as a repeat, which raises its tier in code (findings.py `_screen`), so a prose rule would not stop the climb (lead's ruling, plan pass astra-1, sol-2, sol-4).
Ruling: after the seam lands, the finding goes out as its own hand-written fix-note brief, not by routing the report again, which would resend every sibling finding whose quote still verifies (lead's ruling, plan pass astra-1, sol-1).
Ruling: skills/subagent-driven-development/fleet.md and tests/scripts/test_docs_finding_quote.py join the batch: no started batch holds them, and the DISMISSED wording would otherwise call a deferred defect "no defect" (lead's ruling, plan pass astra-6, sol-6; supersedes the round-1 fleet.md ruling and the round-1 Global constraints, which FR1 found unpatched). docs/tools.md stays a follow-up: B478, B480, B481 and B482 own it.
Ruling: the two tests that only checked a test constant against itself (T1 `test_seams_paragraph_names_both_forms_and_the_skill`, T2 `test_bullet_names_both_paths`) are dropped: the exact-text tests already hold them, and the new route tests check the behaviour (lead's ruling, plan pass astra-7, sol-5).

## Main diagram

```mermaid
flowchart LR
  TDD["test-driven-development Bugfixes rule"] -. "copied as" .- S["Seams paragraph (T1)"]
  TDD -. "copied as" .- B["fix brief Per finding sentence (T2)"]
  S --> FX["fixer reports NOT_FIXED - missing seam:"]
  B --> FX
  FX --> CO["coordinator: fixing.md Missing seam (T2)"]
  CO --> ADD["add the seam: plan task, re-route same report"]
  CO --> DEF["defer: findings dismiss --ruling deferred:"]
```

## File structure

- agents/fixer-sonnet.md, agents/fixer-sonnet-high.md, agents/fixer-opus.md: the Seams paragraph and the report sentence (T1).
- tests/scripts/test_fixer_missing_seam_1522.py: pins T1's paragraph, its place and the report sentence (T1).
- skills/subagent-driven-development/scripts/findings.py: the brief sentence and the dismiss help (T2).
- skills/subagent-driven-development/fixing.md: the escalation sentence, the Missing seam bullet, the line-58 sentence (T2).
- tests/scripts/test_fixing_missing_seam_1522.py: pins T2's brief sentence, help text and fixing.md text (T2).

## Task graph

```mermaid
flowchart LR
  T1[fixer agent seam rule]
  T2[brief and fixing.md seam route]
  T3[findings route holds a plan gap]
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
  T2 brief and fixing.md seam route :t2, 0, 696s
  T3 findings route holds a plan gap :t3, 696, 724s
  section lane 2
  T1 fixer agent seam rule :t1, 0, 654s
```

critical path: T2 → T3 (23.7 min) · peak width 2 · predicted build 23.7 min · predicted total ≈ 45.9 min

## Fixer agents

### T1 fixer agent seam rule · Complexity 1 (O-1) · Est. context 28k
**Owns:** agents/fixer-sonnet.md, agents/fixer-sonnet-high.md, agents/fixer-opus.md, tests/scripts/test_fixer_missing_seam_1522.py
**Components:** 1
**LOC owned:** 45
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 45 LOC, fast tests)
**Covers:** Design
**Consumes:** none (prompt text)
**Produces:** none (prompt text and its pin test)
**Review Focus:** text (each fixer file holds the Seams paragraph once, right before `Rules:`, and the report sentence once at the end of its Report paragraph; no pinned neighbour moved): every test below
**Test code (contracts):** new tests/scripts/test_fixer_missing_seam_1522.py:
- Module docstring: `"""#1522: fixers carry the closest-seam rule and report a missing seam as a plan gap."""`
- `ROOT = Path(__file__).resolve().parents[2]`; `FIXERS = ["agents/fixer-sonnet.md", "agents/fixer-sonnet-high.md", "agents/fixer-opus.md"]`.
- `SEAMS` = the Design's S1 text, exact (split over several string literals); `REPORT_END = "Never leave a finding off the list. A missing seam uses the two forms of the Seams paragraph."` (S2 after its anchor).
- `test_every_fixer_holds_the_seams_paragraph_before_rules`: for each file, its lines (`splitlines()`) hold `SEAMS` exactly once; the line two after it is `Rules:` and the line between is empty; the line two before it is non-empty and contains `NOT_FIXED`, with an empty line between.
- `test_seams_paragraph_names_both_forms_and_the_skill`: `SEAMS` contains `superlite:test-driven-development`, `` `FIXED - <finding> - missing seam: <seam> - red: <summary line>` ``, `` `NOT_FIXED - <finding> - missing seam: <seam>; evidence: <your reproduction>` ``, `make no fix` and `no higher tier retries it`.
- `test_report_paragraph_ends_with_the_missing_seam_sentence`: each file's last non-empty line starts with `Report, at most 150 words` and ends with `REPORT_END`.
**Steps:** 1 write the test file, 2 run it: FAIL (keep the red summary line), 3 insert the paragraph in the three files and append the report sentence (exact-match Edit, two per file), 4 run tests/scripts/test_fixer_missing_seam_1522.py plus test_fixer_red_run_b59.py, test_fixer_doc_only_b43.py, test_fixer_foreground_b26.py, test_fixer_scratch_1462.py, test_fixer_outside_run_485.py, test_fixer_commit_wording.py, test_fixer_coordinator_b94.py, test_fleet_roles_docs.py, test_worker_format_own_files_568.py: PASS.
**Notes:** S1 and S2 are the text blocks of the plan file's `## Design` section (read it there); copy them byte for byte. Nothing else in the three files changes. Run no formatter.

## Brief and fixing.md

### T2 brief and fixing.md seam route · Complexity 1 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/findings.py, skills/subagent-driven-development/fixing.md, tests/scripts/test_fixing_missing_seam_1522.py
**Components:** 2
**LOC owned:** 55
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2.5 min (2 components, about 55 LOC, fast tests)
**Covers:** Design
**Consumes:** findings.shared_lines(sl_path: str, task_id: str | None = None, plan_file: Path | None = None, cmd: str | None = None, coordinator: bool = False, worker: str | None = None, plan_free: bool = False) -> list[str] (existing) · findings.brief_text (existing) · findings.coordinator_text (existing) · findings.main(argv: list[str] | None = None) -> int (existing)
**Produces:** none (brief text, help text and fixing.md text)
**Review Focus:** text (the brief sentence sits once in task and coordinator briefs without a new line; fixing.md's Escalation keeps `Never send the same brief to the same tier twice`; the Missing seam bullet sits right after it): every test below
**Test code (contracts):** new tests/scripts/test_fixing_missing_seam_1522.py (import findings as tests/scripts/test_fixer_red_brief_b65.py does):
- `SEAM_BRIEF` = S3, `ESCALATE` = S6, `BULLET` = S7, `LATE` = S8: the Design's text blocks, exact.
- `test_task_brief_carries_the_seam_sentence_on_the_per_finding_line`: `findings.brief_text("/abs/sl", Path("/abs/plan.md"), SimpleNamespace(id="T2", owns=["src/a.py"]), [item], 1)` with the item of test_fixer_red_brief_b65.py: `text.count(SEAM_BRIEF) == 1`, and the line holding it starts with `Per finding:` and ends with `" " + SEAM_BRIEF`.
- `test_coordinator_brief_carries_the_seam_sentence`: `findings.coordinator_text("/abs/sl", Path("/abs/plan.md"), [item], 1, ["T1"])` holds `SEAM_BRIEF` exactly once.
- `test_shared_lines_keeps_its_line_count`: `len(findings.shared_lines("/abs/sl")) == 6`.
- `test_dismiss_help_names_a_deferred_fix`: `findings.main(["--help"])` raises SystemExit 0 and its captured stdout (capsys) contains S5; `findings.__doc__` contains `needs no fix in this run: no defect, or a deferred fix`.
- `test_escalation_skips_a_missing_seam`: fixing.md's line starting `- **Escalation:**` contains `Never send the same brief to the same tier twice` and ends with `" " + ESCALATE`; the next line equals `BULLET`.
- `test_bullet_names_both_paths`: `BULLET` contains `Ruling: [scope]`, `route the same report again`, `keeps the finding's id and tier` and `findings dismiss <fp> --ruling "deferred: missing seam <seam>" --plan PLAN`.
- `test_last_tier_paragraph_points_to_missing_seam`: the fixing.md line containing `Notes still marked NOT_FIXED after the last tier` ends with `" " + LATE`.
**Steps:** 1 write the test file, 2 run it: FAIL (keep the red summary line), 3 edit findings.py (one string in shared_lines, the docstring line, the dismiss help) and fixing.md (two appends, one new line) with exact-match Edit, 4 run tests/scripts/test_fixing_missing_seam_1522.py plus test_fixer_red_brief_b65.py, test_findings_brief_603.py, test_findings_brief_text_1243.py, test_fixer_brief_checkpoint_670.py, test_fixing_doc_603.py, test_docs_941_coordinator.py, test_findings_route.py: PASS.
**Notes:** S3 to S8 are the text blocks of the plan file's `## Design` section (read it there); copy them byte for byte. Check `len(findings.shared_lines("/abs/sl"))` before the edit; if it is not 6, use the number you measured in the test and say so in the report. The sentence joins the existing `Per finding:` list element; adding a new element would shift line positions other tests read. Run no formatter.

## Plan gap route

### T3 findings route holds a plan gap · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/findings.py, skills/subagent-driven-development/fixing.md, skills/subagent-driven-development/fleet.md, agents/fixer-sonnet.md, agents/fixer-sonnet-high.md, agents/fixer-opus.md, tests/scripts/test_findings_plan_gap_1522.py, tests/scripts/test_fixer_missing_seam_1522.py, tests/scripts/test_fixing_missing_seam_1522.py, tests/scripts/test_docs_finding_quote.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 5 min (2 components, about 140 LOC, fast tests)
**Covers:** "Design, round 2 (plan pass)"
**Consumes:** findings.route (existing) · findings._screen (existing) · findings.main(argv: list[str] | None = None) -> int (existing) · findings.dismiss(sd: Path, fp: str, ruling: str) -> tuple[int, str] (existing)
**Produces:** none (route behaviour and text; no new public name)
**Review Focus:** state (a plan gap never gets a brief or a tier raise; a dismissed fingerprint still wins over a gap; an ordinary finding in the same report still routes one tier up); text (S1b, S3b, S7b, S9, S10 in place, the old S1, S3, S7 texts gone): every test below
**Test code (contracts):** new tests/scripts/test_findings_plan_gap_1522.py, built on the route fixtures of tests/scripts/test_findings_route.py (a plan with task T1 owning src/a.py, a project file holding the quoted line, report JSON files with `label` and `findings`); `GAP = "missing seam: parse() has no public entry; evidence: probe p3 raised KeyError"`:
- `test_missing_seam_finding_gets_no_brief`: round 1 routes an FR1 finding (src/a.py, quote `x = 1`, tier 1) as F-T1-1; round 2 routes a report labelled F-T1-1 holding the same file, line and quote with problem `GAP`: no `fixer` line, a stderr line starting `PLAN GAP <fp> F-T1-1 src/a.py:` and ending `from F-T1-1`, and the newest ledger row of that fp has state `plan-gap`, tier 1, id F-T1-1.
- `test_mixed_report_routes_only_the_ordinary_finding`: as above, plus a second round-1 finding (quote `y = 2`) repeated in the round-2 report with an ordinary problem: exactly one `fixer tier=sonnet-high` line, and its brief holds the `y = 2` finding only.
- `test_repeat_of_a_plan_gap_keeps_its_tier`: after the plan gap, round 3 routes an FR2 report with the same quote and an ordinary problem: one `fixer tier=sonnet` line, its brief's finding line says `repeat of F-T1-1`.
- `test_dismissed_wins_over_a_plan_gap`: `findings.dismiss(sd, fp, "no defect")` before round 2: round 2 prints `DISMISSED <fp>` and no `PLAN GAP` line.
- `test_none_routed_names_the_plan_gap`: `findings.main(["route", "--plan", <run folder>, <round-2 report>])` prints `findings: none routed (0 unverified, 0 dismissed, 1 plan gap)` on stdout and exits 0.
- `test_dismiss_closes_a_plan_gap`: after round 2, `findings.dismiss(sd, fp, "deferred: missing seam parse()")` returns `(0, f"dismissed {fp}")`.
Text tests, edited:
- tests/scripts/test_fixer_missing_seam_1522.py: `SEAMS` becomes S1b; drop `test_seams_paragraph_names_both_forms_and_the_skill`; add `test_no_fixer_keeps_the_round_one_paragraph`: no fixer file holds `Seams (the Bugfixes rule of \`superlite:test-driven-development\`): put each`.
- tests/scripts/test_fixing_missing_seam_1522.py: `SEAM_BRIEF` becomes S3b, `BULLET` becomes S7b; drop `test_bullet_names_both_paths`; add `test_repeats_keep_a_plan_gap_tier`: the fixing.md line starting `- **Repeats:**` ends with `" " + S9`.
- tests/scripts/test_docs_finding_quote.py line 43: the asserted substring becomes `` "`UNVERIFIED ...` (the quoted line is not in the file; no fixer), " + S10 ``.
**Steps:** 1 write the new test file and the text-test edits, 2 run them: FAIL (keep the red summary line), 3 implement the route contract in findings.py (`_screen` and `route`; check the newest ledger row of a fingerprint yourself, since finding_check.prior returns only routed and dismissed rows; record the gap row through `route`'s ledger list), replace S1 with S1b in the three fixer files, S3 with S3b, S7 with S7b, append S9 and write S10 (exact-match Edit), then the docstring, 4 run tests/scripts/test_findings_plan_gap_1522.py, test_fixer_missing_seam_1522.py, test_fixing_missing_seam_1522.py, test_docs_finding_quote.py, test_findings_route.py, test_findings_reroute_1155.py, test_findings_screen.py, test_fixer_red_brief_b65.py, test_findings_brief_603.py, test_findings_brief_text_1243.py, test_fixer_red_run_b59.py, test_fixer_doc_only_b43.py, test_fleet_roles_docs.py, test_docs_941_coordinator.py: PASS.
**Notes:** S1b, S3b, S7b, S9 and S10 are the text blocks of the plan file's `## Design, round 2 (plan pass)` section; copy them byte for byte. finding_check.py stays unchanged. Run no formatter.

## Review Focus

- fixer agents (text): each fixer file holds the Seams paragraph once before `Rules:` and the report sentence once; pinned neighbours unchanged. Probe entry: none (prompt text; no runnable entry).
- plan gap route (state, text): a fixer's missing-seam finding gets no brief and no tier raise; an ordinary finding of the same report still escalates; a dismissed fingerprint wins. Probe entry: none (covered by the route tests).
- fix brief and fixing.md (text): task and coordinator briefs hold the seam sentence once on the `Per finding:` line; the dismiss help names a deferred fix; fixing.md's Escalation, Missing seam and line-58 texts are in place. Probe entry: none (text only; covered by the named tests).
