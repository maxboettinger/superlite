# B468: worker agent files say to format only when the project names a format command (#1477)

**Goal:** The format rule line of the six worker agent files (implementer, implementer-haiku, package-reviewer, fixer-sonnet, fixer-sonnet-high, fixer-opus) carries the conditional rule of #1470: format only when the project names a format command, and then only the lines the worker changed; a project that names none runs no formatter at all.
**Architecture:** prompt text only. Each of the six files gets one new line in place of today's `- Format only the files you changed: ...` line, at the same position; the pin tests follow the new line, and a new alignment test checks that its clauses match `findings.FORMAT_RULE` (B465).
**Tech stack:** Markdown agent files, Python 3 stdlib pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-03-worker-format-line-conditional-b468.md (this file, section Design; issue #1477, follow-up B465.f1).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: agents/implementer.md, agents/implementer-haiku.md, agents/package-reviewer.md, agents/fixer-sonnet.md, agents/fixer-sonnet-high.md, agents/fixer-opus.md, tests/scripts/test_worker_format_own_files_568.py, tests/scripts/test_fleet_roles_docs.py, tests/scripts/test_remote_claims_1156.py, tests/scripts/test_docs_568_freeze_format.py. Never edit findings.py, fixing.md, SKILL.md, docs/tools.md, commit_task.py (B457), corrections.py (B463), guard_judge.py (B464), fleet*.py, compact_text.py, orchestrator.py, docs/fleet.md or skills/subagent-driven-development/fleet.md (B466).
- These tests stay green unchanged: tests/scripts/test_findings_format_rule_1470.py, test_findings_brief_603.py, test_fixing_doc_603.py, test_docs_764_git_env.py, test_fixer_red_run_b59.py, test_implementer_red_run_b59.py, test_reviewer_scope_b59.py.
- No formatter runs on any file (B416; superlite names no format command).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b468-align-the-worker-agent-files-format/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today each of the six agent files holds, right after its ownership rule line, the line `- Format only the files you changed: pass their paths to the project's format command (the one its AGENTS.md, CLAUDE.md or scripts name), never run it over the whole tree. A format command that takes no paths: skip it; the coordinator formats once at freeze.` B465 (#1470) made the fixer brief's `findings.FORMAT_RULE` conditional (B416: a fixer picked a formatter itself and reformatted a whole 3,006-line file); the agent files still say to run the project's format command unconditionally.

New line (exact text, one line, the same in all six files, at the old line's position):

`- Formatting: only when the project names a format command (its AGENTS.md, CLAUDE.md or scripts), and then only the lines you changed: pass it only the paths of the files you changed, never run it over the whole tree, and leave a file unformatted when it would reformat lines you did not touch (preview with its check or diff mode); a format command that takes no paths is the coordinator's, once at the final-review gate. A project that names no format command: run no formatter at all, not even one you pick yourself (B416: a fixer ran a formatter over a whole 3,006-line file outside its fix).`

Ruling: one line for all six files, worded for any worker ("the lines you changed", "lines you did not touch") instead of FORMAT_RULE's "your fix": implementers build tasks, not fixes; every other clause is FORMAT_RULE's text word for word, and a test pins that alignment (lead's ruling).
Ruling: the old line's coordinator clause "formats once at freeze" becomes FORMAT_RULE's "is the coordinator's, once at the final-review gate", which is where SDD SKILL.md's Gate step runs the format command (lead's ruling).
Ruling: B468 also edits agents/fixer-sonnet.md, fixer-sonnet-high.md, fixer-opus.md (named by #1477) and the pins test_fleet_roles_docs.py, test_remote_claims_1156.py, test_docs_568_freeze_format.py, which anchor on the old line; no started batch holds them (lead's ruling).
LAYERS: unit, headless, evals

## Main diagram

```mermaid
flowchart LR
  FR["findings.FORMAT_RULE (B465)"] -. "same clauses" .- L["agent format line"]
  L --> A1["implementer.md, implementer-haiku.md"]
  L --> A2["package-reviewer.md"]
  L --> A3["fixer-sonnet.md, fixer-sonnet-high.md, fixer-opus.md"]
```

## File structure

- agents/implementer.md, agents/implementer-haiku.md, agents/package-reviewer.md, agents/fixer-sonnet.md, agents/fixer-sonnet-high.md, agents/fixer-opus.md: the new format line (T1).
- tests/scripts/test_worker_format_own_files_568.py: pins the new line, its place and its alignment with FORMAT_RULE (T1).
- tests/scripts/test_fleet_roles_docs.py, tests/scripts/test_remote_claims_1156.py, tests/scripts/test_docs_568_freeze_format.py: their anchors follow the new line (T1).

## Task graph

```mermaid
flowchart LR
  T1[conditional agent format line]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 conditional agent format line :t1, 0, 635s
```

critical path: T1 (10.6 min) · peak width 1 · predicted build 10.6 min · predicted total ≈ 31.7 min

## Agent format line

### T1 conditional agent format line · Complexity 1 (O-1) · Est. context 30k
**Owns:** agents/implementer.md, agents/implementer-haiku.md, agents/package-reviewer.md, agents/fixer-sonnet.md, agents/fixer-sonnet-high.md, agents/fixer-opus.md, tests/scripts/test_worker_format_own_files_568.py, tests/scripts/test_fleet_roles_docs.py, tests/scripts/test_remote_claims_1156.py, tests/scripts/test_docs_568_freeze_format.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 40 LOC, fast tests)
**Covers:** Design
**Consumes:** findings.FORMAT_RULE: str (existing, B465)
**Produces:** none (prompt text and its pins)
**Review Focus:** text (all six files carry the new line once at the old position; no file keeps the old line): every test below
**Test code (contracts):** tests/scripts/test_worker_format_own_files_568.py, rewritten:
- Module docstring: `"""#568, #1477: worker agent files format only when the project names a format command, only their own lines, never the whole tree."""`
- `FORMAT` = the Design's new line, exact text (split over several string literals as today). Keep `EDIT`, `FIX`, `SCOPE` and `ANCHORS` as they are.
- `OLD = "- Format only the files you changed"`.
- `test_every_worker_formats_only_its_own_files` (kept): each of the six files holds `FORMAT` exactly once as a whole line, and the line before it starts with that file's anchor.
- `test_no_worker_keeps_the_old_line` (new): no line of the six files starts with `OLD`, and none contains `formats once at freeze`.
- `test_format_rule_is_conditional` (replaces `test_format_rule_names_the_skip_and_the_freeze`): `FORMAT` contains `only when the project names a format command`, `only the lines you changed`, `pass it only the paths of the files you changed`, `never run it over the whole tree`, `a format command that takes no paths is the coordinator's, once at the final-review gate`, `A project that names no format command: run no formatter at all`, `not even one you pick yourself` and `B416`.
- `test_format_line_matches_the_fixer_brief_rule` (new): import findings (put `ROOT / "skills/subagent-driven-development/scripts"` on `sys.path`, as tests/scripts/test_findings_format_rule_1470.py does); each of `only when the project names a format command (its AGENTS.md, CLAUDE.md or scripts)`, `never run it over the whole tree`, `(preview with its check or diff mode); a format command that takes no paths is the coordinator's, once at the final-review gate. A project that names no format command: run no formatter at all, not even one you pick yourself (B416: a fixer ran a formatter over a whole 3,006-line file outside its fix).` is in both `FORMAT` and `findings.FORMAT_RULE`.
Anchor edits (nothing else in these files changes):
- tests/scripts/test_fleet_roles_docs.py `test_safe_edit_block_in_fixers_and_reviewer`: `l.startswith("- Format only the files you changed")` becomes `l.startswith("- Formatting: only when the project names a format command")`.
- tests/scripts/test_remote_claims_1156.py `test_implementer_rules_name_also_edit`: `l.startswith("- Format only the files you changed:")` becomes `l.startswith("- Formatting: only when the project names a format command")`.
- tests/scripts/test_docs_568_freeze_format.py: `WORKER` becomes `"a format command that takes no paths is the coordinator's, once at the final-review gate."`.
**Steps:** 1 rewrite test_worker_format_own_files_568.py and edit the three anchors, 2 run the four test files: FAIL (keep the red summary line), 3 replace the old line in the six agent files with the Design's line (exact-match Edit, one per file), 4 run the four test files plus tests/scripts/test_findings_format_rule_1470.py, test_docs_764_git_env.py, test_fixer_red_run_b59.py, test_implementer_red_run_b59.py and test_reviewer_scope_b59.py: PASS; `grep -rn "Format only the files you changed" agents/` prints nothing.
**Notes:** the old line is identical in all six files today; replace it whole, keep every neighbouring line. Run no formatter on any file.

## Review Focus

- agent format line (text): all six agent files hold the Design's line once, right after their ownership rule; no agent file keeps the old unconditional line; its shared clauses match findings.FORMAT_RULE. Probe entry: none (prompt text; no runnable entry).
