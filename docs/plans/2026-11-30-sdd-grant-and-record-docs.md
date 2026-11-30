# SDD docs: register a granted file at grant time; name run_tests --record (#1202)

**Goal:** the SDD SKILL.md tells the coordinator to register a file it grants a running task at grant time (`commit_task Tn --claim F --ruling TEXT`, or the task's `run_tests --task Tn --also F`), so other task trees hold F at base until Tn commits, and names `run_tests --task Tn --record` as the route to re-record snapshot references; the file stays within its 13500-character cap.
**Architecture:** two sentences in `skills/subagent-driven-development/SKILL.md` (scheduling loop step 4; a new Coordinator batching bullet), room made by shortening wording elsewhere in the same file; one new pin test.
**Tech stack:** Markdown, pytest (through `sl run_tests`).
**Spec:** this file, section Design; issue #1202.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
LAYERS: unit, headless, evals

Global constraints:
- `skills/subagent-driven-development/SKILL.md` stays at most 13500 characters (`SDD_CAP` in `tests/scripts/test_orchestrator.py`); `SDD_CAP` never changes.
- Every existing test that reads the SDD SKILL.md stays green unchanged; a pinned phrase stays byte-identical.
- No version edits; no edit to `orchestrator.md`, `docs/tools.md`, `fleet.md` or any script.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b361-sdd-grant-and-record-docs/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

Ruling: both sentences go into SKILL.md, not orchestrator.md: orchestrator.md says no brief, command or worker loads it, so a coordinator rule there reaches no coordinator - cost if wrong: one sentence moves.
Ruling: the grant sentence joins scheduling-loop step 4 after the existing `--also` sentence; the `--record` sentence is a new Coordinator batching bullet, because the bullet `- Every test run is ...` is pinned word for word (test_docs_b98_sdd, test_orchestrator) - cost if wrong: one bullet moves.
Ruling: the room comes from shortening wording elsewhere in SKILL.md, never from raising SDD_CAP, as #1202 asks ("within the SKILL.md size cap") - cost if wrong: a later batch raises the cap.
Ruling: the new pin test `tests/scripts/test_docs_1202_grant_record.py` is this batch's file (no open batch lists it) - cost if wrong: none.

## Design

### What #1202 asks
`commit_task Tn --claim F --ruling TEXT` already holds a claimed file out of every other task tree (B350, #1179), and `run_tests --task Tn --record` re-records snapshot references (B350, #1176). SKILL.md names `--claim` only for red suite lines (Final review 4) and names `--record` nowhere, so a coordinator that grants a running task an extra file lets other task trees copy the half-done edit until that task commits.

### The two sentences (T1)
- Scheduling loop step 4, after `...it then owns it for the run (several: the first).`: one sentence that says, when the coordinator grants a running task Tn a file F outside its Owns, it registers the grant at once with `commit_task Tn --claim F --ruling TEXT` (or the task's verify run gains `--also F`: `run_tests --task Tn --also F`), so other task trees hold F at base until Tn commits.
- Coordinator batching, a new bullet after `- Every test run is ...`: snapshot references are re-recorded with `run_tests --task Tn --record --fast PATHS` (in Tn's tree, copied back to the run root).
- Room: shorten other SKILL.md sentences (drop repeated words, merge clauses) until the file is at most 13500 characters; every rule keeps its meaning and every pinned phrase stays.

```mermaid
flowchart LR
  G[coordinator grants Tn file F] --> C[commit_task Tn --claim F --ruling]
  C --> H[other task trees hold F at base]
  H --> K[Tn DONE: commit_task Tn commits F]
```

## Coverage
**Coverage:** off (bounded docs change to an existing flow; rulings above)

## File structure
- `skills/subagent-driven-development/SKILL.md`: the two sentences, shortened wording elsewhere (T1).
- `tests/scripts/test_docs_1202_grant_record.py` (new): pins the two sentences and the cap (T1).

## Task graph
```mermaid
flowchart LR
  T1[SKILL.md grant and record]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 SKILL.md grant and record :t1, 0, 181s
```

critical path: T1 (3.0 min) · peak width 1 · predicted build 3.0 min · predicted total ≈ 9.5 min (target ✓)

## Package: SDD docs
App type: generated text (a skill file). Categories: file (size cap), encoding (exact command spellings).
**Probe entry:** none (a Markdown file has no runnable entry; its cases are named tests).

### T1 SKILL.md grant and record · Complexity 2 · Est. context 30k
**Owns:** skills/subagent-driven-development/SKILL.md, tests/scripts/test_docs_1202_grant_record.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2 min (1 component, about 40 LOC, fast tests)
**Covers:** "The two sentences (T1)"
**Consumes:** none
**Produces:** none
**Review Focus:** encoding: `test_step4_registers_grant_at_grant_time` (the SKILL.md line starting `4. ` holds `commit_task Tn --claim F --ruling`, `run_tests --task Tn --also F` and `at base`); `test_batching_names_record` (the `## Coordinator batching` section holds `run_tests --task Tn --record` and `snapshot references`); file: `test_skill_within_cap` (`len(SKILL.md text) <= 13500`); encoding: `test_pinned_batching_bullet_kept` (`- Every test run is \`run_tests ... --background\`; wait in Final review 2 and 5.` still in SKILL.md).
**Steps:** 1 failing tests, 2 run: FAIL, 3 edit, 4 run: PASS, 5 run every test that reads the SDD SKILL.md (`grep -rl "SKILL.md" tests/ | xargs grep -l subagent-driven-development`) with `--task T1`
**Notes:** read the text with `encoding="utf-8"`. Shorten wording only; never drop a rule, a command, a flag or an issue number. Keep a few characters of headroom below 13500.

## Self-review
Coverage: both asks of #1202 map to T1. Placeholders: none. Graph: one task. Limits: small plan.
