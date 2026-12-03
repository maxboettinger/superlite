# B476: checker captures by window id only, a cloned simulator is erased first (#1495)

**Goal:** a checker never takes a picture that can show another app's window, and never boots a clone that still holds its source device's sign-ins; both rules stand in agents/checker.md and in each other text that tells a checker how to make a simulator or take a picture.
**Architecture:** text rules only: agents/checker.md holds them in full (Simulators, macOS apps); docs/simulator-limits.md, the SDD fleet.md Checker bullet and the `Simulators:` sentence of the lead briefs (backlog_brief.py, fleet_lead.py), which is copied into every worker brief, carry the same rule clauses. No behaviour of any script changes besides that sentence.
**Tech stack:** Markdown; Python 3 stdlib; pytest via `sl run_tests`.
**Spec:** .superlite/spec-b476.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: agents/checker.md, docs/simulator-limits.md, tests/scripts/test_checker_captures_1495.py, tests/scripts/test_docs_checker_600.py, plus, held by no other started batch, skills/subagent-driven-development/fleet.md, skills/subagent-driven-development/scripts/backlog_brief.py, skills/subagent-driven-development/scripts/fleet_lead.py, tests/scripts/test_checker_agent_600.py and tests/scripts/test_backlog_brief_jira_208.py.
- Capture clause, the same text everywhere: ``a window of the checked process, by its window id (`screencapture -x -l <window id> <file>`)``.
- Clone clause, the same text everywhere: ``erase a clone before its first boot (`xcrun simctl erase <udid>`)``.

Ruling: built inline (one task, text rules), closed by a fresh fleet final reviewer (lead's ruling).
Ruling: [scope] the `Simulators:` sentence of both lead briefs gains the clone clause: it names `clone` as a way to make a simulator and is copied into every worker brief, a checker's too (lead's ruling).
Ruling: a reused own simulator is not erased, since another checker of the same run may hold it; when its app starts signed in or paired, the checker enters nothing and takes a fresh `sl-check-<basename of ROOT>-<n>` (lead's ruling).
Ruling: agents/checker.md names the command that lists the checked process's window ids (CGWindowListCopyWindowInfo, run and checked on macOS 27.2), since without an id every macOS check would be NOT REACHABLE (lead's ruling).
Ruling: the sign-in rule stands under Simulators, as the issue scopes it; whether a macOS app may be launched stays with the `launch` entry of test-cmd.json (lead's ruling).
LAYERS: unit, headless, evals

## Main diagram

```mermaid
flowchart LR
  C["agents/checker.md: both rules in full"] --> D["docs/simulator-limits.md"]
  C --> F["SDD fleet.md Checker bullet"]
  C --> B["lead briefs: Simulators sentence"]
```

## File structure

- agents/checker.md: Simulators (create or erased clone, start check, test data), macOS apps (window id only).
- docs/simulator-limits.md: the clone entry, the macOS capture sentence.
- skills/subagent-driven-development/fleet.md: the Checker bullet.
- skills/subagent-driven-development/scripts/backlog_brief.py, skills/subagent-driven-development/scripts/fleet_lead.py: the `Simulators:` sentence.
- tests/scripts/test_checker_captures_1495.py: the new tests; the other three test files: changed pins.

## Task graph

```mermaid
flowchart LR
  T1[capture and simulator rules]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 capture and simulator rules :t1, 0, 212s
```

critical path: T1 (3.5 min) · peak width 1 · predicted build 3.5 min · predicted total ≈ 15.5 min

## rules

**Probe entry:** none (text rules)

### T1 capture and simulator rules · Complexity 2 (O-1) · Est. context 30k
**Owns:** agents/checker.md, docs/simulator-limits.md, skills/subagent-driven-development/fleet.md, skills/subagent-driven-development/scripts/backlog_brief.py, skills/subagent-driven-development/scripts/fleet_lead.py, tests/scripts/test_checker_captures_1495.py, tests/scripts/test_docs_checker_600.py, tests/scripts/test_checker_agent_600.py, tests/scripts/test_backlog_brief_jira_208.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 110 LOC, fast tests)
**Covers:** 1, 2, 3
**Consumes:** none
**Produces:** none (rule texts)
**Review Focus:** boundaries: `test_checker_captures_only_the_window_id`, `test_checker_region_and_full_screen_forbidden`, `test_window_id_command_passes_the_hook`, `test_clone_erased_before_first_boot`, `test_start_state_before_any_input`, `test_signed_in_only_with_brief_test_data`, `test_same_clauses_everywhere`
**Test code (verbatim):** tests/scripts/test_checker_captures_1495.py, written first from the tests named above: the macOS apps section holds the capture clause and names `-R`, the Simulators section holds the clone clause, and each other text holds the same clause
**Steps:** 1 failing tests, 2 run: FAIL, 3 write the rules, 4 run: PASS, 5 changed pins
**Notes:** a refused or blank capture stays NOT REACHABLE, as today.

## Review Focus

- No text a checker reads still offers a region or full-screen capture.
- The rules hold for a reused simulator and for a project whose instructions say to clone.

## Self-review

All three spec sections map to T1; no placeholder; one task, no edge.
