# B465: fixer briefs say to format only when the project names a format command (#1470)

**Goal:** Every `findings route` fixer brief (and fixing.md's fixer contract) carries the format rule as a conditional sentence: format only when the project names a format command, and then only the lines of the fix; a project that names none runs no formatter at all.
**Architecture:** findings.py: the constant `FORMAT_RULE` gets the conditional text; `shared_lines` keeps appending it (no config key names a format command, so the sentence itself carries the condition). fixing.md's fixer contract carries the same sentence verbatim. docs/tools.md gets one appended line.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-03-findings-format-rule-conditional-b465.md (this file, section Design; issue #1470).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: docs/tools.md (append-only: add lines at the end, never reorder, rewrite or delete existing ones), skills/subagent-driven-development/fixing.md, skills/subagent-driven-development/scripts/findings.py, tests/scripts/test_findings_brief_603.py, tests/scripts/test_findings_format_rule_1470.py. Never edit agents/*.md, commit_task.py (B457), corrections.py (B463), guard_judge.py (B464), fleet*.py, compact_text.py, orchestrator.py, docs/fleet.md or skills/subagent-driven-development/fleet.md (B466).
- These tests stay green unchanged: tests/scripts/test_fixing_doc_603.py (fixing.md holds `a format command that takes no paths is the coordinator's, once at the final-review gate` exactly once), tests/scripts/test_worker_format_own_files_568.py, test_remote_claims_1156.py, test_fleet_roles_docs.py, test_docs_568_freeze_format.py, test_findings_task_verify_744.py, test_findings_brief_text_1243.py, test_brief_quoted_text_1089.py.
- No formatter runs on any file (B416, Max's decision: no formatter runs on any file outside the plan; this batch formats nothing).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b465-findings-format-rule-conditional/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today `shared_lines` (findings.py) ends every fixer brief with `FORMAT_RULE`: `Format only the files you changed: pass their paths to the project's format command, never run it over the whole tree; a format command that takes no paths is the coordinator's, once at the final-review gate.` In a project with no format command a fixer picked a formatter itself and reformatted a whole 3,006-line file (B416).

Main's ruling: no config key names a project's format command, so the sentence becomes conditional (it stays in every brief); it names the B416 incident, says to format only the lines of the fix, and no formatter at all when the project names none.

New `FORMAT_RULE` (exact text, two sentences, one Python string):

`Formatting: only when the project names a format command (its AGENTS.md, CLAUDE.md or scripts), and then only the lines of your fix: pass it only the paths of the files you changed, never run it over the whole tree, and leave a file unformatted when it would change lines outside your fix (preview with its check or diff mode); a format command that takes no paths is the coordinator's, once at the final-review gate. A project that names no format command: run no formatter at all, not even one you pick yourself (B416: a fixer ran a formatter over a whole 3,006-line file outside its fix).`

fixing.md: in the `- **Fixer contract:**` bullet, the sentence `Format only the files you changed (their paths to the project's format command), never the whole tree; a format command that takes no paths is the coordinator's, once at the final-review gate.` is replaced by the new `FORMAT_RULE` text verbatim.

docs/tools.md: one line appended at the end of the file: `` `findings route` fix briefs and fixing.md's fixer contract carry the format rule as a conditional sentence (#1470): format only when the project names a format command (its AGENTS.md, CLAUDE.md or scripts), and then only the lines of the fix; a project that names none runs no formatter at all (findings.FORMAT_RULE). ``

Ruling: [scope] the brief always carries the sentence and the sentence carries the condition, instead of the issue's "the line appears only when the project names a format command": no config key names a format command, so route cannot tell (main's ruling).
Ruling: agents/*.md (implementer, implementer-haiku, package-reviewer, three fixers) keep their format line; aligning them is a follow-up (test_layers maps agents/** to the headless and evals layers, and those files are outside this batch's list) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  R["findings route"] --> SL["shared_lines"]
  SL --> FR["FORMAT_RULE (conditional)"]
  FR --> B["fix-*.md brief"]
  FX["fixing.md fixer contract"] -. "same text" .- FR
```

## File structure

- skills/subagent-driven-development/scripts/findings.py: the new `FORMAT_RULE` text (T1).
- skills/subagent-driven-development/fixing.md: the fixer contract's format sentence (T1).
- docs/tools.md: one appended line (T1).
- tests/scripts/test_findings_format_rule_1470.py: new tests (T1).
- tests/scripts/test_findings_brief_603.py: the FORMAT_RULE substring list follows the new text (T1).

## Task graph

```mermaid
flowchart LR
  T1[conditional format rule]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 conditional format rule :t1, 0, 650s
```

critical path: T1 (10.8 min) · peak width 1 · predicted build 10.8 min · predicted total ≈ 32.1 min

## Format rule

### T1 conditional format rule · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/findings.py, skills/subagent-driven-development/fixing.md, docs/tools.md, tests/scripts/test_findings_format_rule_1470.py, tests/scripts/test_findings_brief_603.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 70 LOC, fast tests)
**Covers:** Design
**Consumes:** findings.route(sd, plan, reports, sl_path, ...) -> list[str], findings.shared_lines(...) -> list[str] (existing)
**Produces:** findings.FORMAT_RULE: str (the Design text)
  e.g. a brief routed in a project without any format command holds `run no formatter at all` and never the old `Format only the files you changed: pass their paths to the project's format command`
**Review Focus:** text (every brief kind carries the conditional sentence once; fixing.md and docs agree): every test below
**Test code (contracts):** tests/scripts/test_findings_format_rule_1470.py; fixture `run` and helpers `report`, `f`, `brief` as tests/scripts/test_findings_brief_603.py has them (copy them; a fixture project with no AGENTS.md, CLAUDE.md, Makefile or package.json, so it names no format command).
- `test_format_rule_text`: `findings.FORMAT_RULE` equals the Design text exactly.
- `test_rule_is_conditional`: FORMAT_RULE contains `only when the project names a format command`, `only the lines of your fix`, `never run it over the whole tree`, `A project that names no format command: run no formatter at all`, `not even one you pick yourself`, `B416` and `a format command that takes no paths is the coordinator's, once at the final-review gate`; it does not contain `Format only the files you changed`.
- `test_task_brief_without_format_command`: route one finding (`src/a.py`, line 1) in the fixture -> `fix-F-T1-1.md` contains FORMAT_RULE exactly once, `run no formatter at all` exactly once, and not `pass their paths to the project's format command`.
- `test_coordinator_and_plan_free_briefs_carry_it`: a coordinator brief (a finding whose owning task is in progress, as test_findings_brief_603's coordinator test sets it up) and a plan-free route (`--plan` a run folder with no plan file, as tests/scripts/test_findings_plan_free_1303.py sets it up) each contain FORMAT_RULE exactly once.
- `test_fixing_md_carries_the_rule`: skills/subagent-driven-development/fixing.md contains FORMAT_RULE exactly once, inside the `- **Fixer contract:**` line, and not `Format only the files you changed (their paths`.
- `test_tools_md_names_1470`: docs/tools.md's last non-empty line contains `#1470` and `runs no formatter at all`.
tests/scripts/test_findings_brief_603.py: in `test_task_brief_says_checkpoints_are_hidden_and_formats_own_files`, the substring list becomes `("only when the project names a format command", "the files you changed", "never run it over the whole tree", "takes no paths", "the coordinator's, once at the final-review gate", "run no formatter at all")`; nothing else in that file changes.
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement, 4 run both test files plus tests/scripts/test_fixing_doc_603.py: PASS
**Notes:** keep the `# O(1)` comment style of the two-line constant (split the string over lines as today). Run no formatter on any file.

## Review Focus

- format rule (text): every fixer brief kind (task, coordinator, plan-free) carries the conditional sentence once; fixing.md holds the same text; no brief still says to pass paths to "the project's format command" unconditionally.
