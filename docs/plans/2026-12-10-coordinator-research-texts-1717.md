# Superlite: coordinator texts send fact reads to the researcher (#1717)

**Goal:** the texts a coordinator (top-level main or a batch lead) follows while it researches and plans name `superlite:researcher` for more than 3 fact reads, as #1717's approved spec words them (S1, S3, S3b, S4, S6), and research-delegation's graders accept only `superlite:researcher` (S7). The new eval case `research-planning` (T4) moved to a follow-up: it was red, 0 of 3 with-plugin runs started a researcher, so the planning behaviour stays unverified (Max's decision, answer 1).
**Architecture:** text edits in three skill files, one reference row and one hook message; pin tests move with each text; a new eval case with a scaffold of 2 rule notes and 5 fact notes and three trace graders; research-delegation's graders stop accepting Explore.
**Tech stack:** Markdown skill files, bash (the hook), YAML and Markdown eval cases, pytest through `sl run_tests`.
**Spec:** docs/plans/2026-12-10-coordinator-research-texts-1717.spec.md (issue #1717's body).
**Detail:** contracts
**Wave0:** none
**Target-min:** 11
**Max chars:** 20000
**Coverage:** off

Global constraints:
- The new texts are word for word as each task's Notes give them; no other rewording of the touched files, except the SDD trim T1 names.
- Caps: `skills/using-superlite/SKILL.md` stays under 1500 characters (Python `len`), `skills/subagent-driven-development/SKILL.md` stays at or under `SDD_CAP` 13500 (`tests/scripts/test_orchestrator.py`, unchanged), `skills/brainstorming/SKILL.md` gets the cap 10600 (#1717 S3).
- The hook message stays inside its single quotes: no apostrophe in the added clause.
- Verify with `<abs sl> run_tests --fast <own test files> --task Tn` (local, touched files only); never the whole suite on this Mac. No version edits.
- Standing note from main (copy, binding): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b542-coordinator-texts-point-main-away-f/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

Ruling: SDD SKILL.md grows from 13494 to 13575 characters with S3b's sentence, so T1 cuts at least 75 characters of passages SDD SKILL.md itself or a file it sends the coordinator to already states, and SDD_CAP stays 13500, because raising a test gate's threshold is main's call and #1717 raises only the brainstorming cap - cost if wrong: one more trim round.
Ruling: adjacent fix: `tests/regression/test_using_superlite_midsession_1568.py` pins two bold labels S1 removes; T1 drops the `**` there too (S6 names only test_fleet_hint_wording.py) - cost if wrong: none.
Ruling: the human-gate clause is "Until the approval, read with Agent Explore (model: sonnet)." appended to the message at `hooks/block-coordinator-edits:1089` (#1717 Decisions) - cost if wrong: a wording change.
Ruling: the S4 sentence goes into the fleet-off part of the claude-code-tools.md `Dispatch an agent` row, right after the researcher's tool list, the row the spec names - cost if wrong: a moved clause. (superseded)
Ruling: the S4 clause ends the claude-code-tools.md `Dispatch an agent` row as "fleet on or off, the researcher's full command list is in `agents/researcher.md`; a read that needs another command, ssh, or a path the researcher cannot open stays in main": spec S4's words with "fleet on or off, the researcher's" added, because S4's reason is the fleet (a research brief can be placed on a remote machine) and inside the fleet-off part it read as a fleet-off rule (plan pass astra-3, sol-2) - cost if wrong: a moved clause.
Ruling: research-planning's 5 facts live in `docs/orbit-api/` of an `orbit-sync` scaffold, the 2 rule notes in `docs/rules/`, and AGENTS.md routes only to the rule notes, so the fact notes count as fact reads (spec S3: routed notes are uncounted) - cost if wrong: a case that measures nothing.
Ruling: accept predicted 32.1 min - five independent tasks with no edges; the time is the review and test tail, not a chain - cost if wrong: none.
Ruling: T4 edits docs/testing.md line 10 ("ten cases" to "eleven cases"), which the running B546 and B547 plans also own, because `tests/scripts/test_evals_suite.py` requires the count; neither has changed the file yet, and the batch that merges second merges main first - cost if wrong: a one-line merge conflict.
Ruling: [scope] #1717 S7: T4's research-planning case moved to a follow-up and was reverted in 01b6628e (Max's decision, answer 1) - why: with the approved S1 line main read all 5 fact notes itself in 3 of 3 runs; four other wordings and placements of the line reached at best 1 of 3 - cost if wrong: #1717's proof waits for the follow-up.
Ruling: scripts/evals.sh keeps --max-cost-usd 5: Max's $6 answer applied only to a shipped case; the follow-up carries it - cost if wrong: none.
LAYERS: unit, headless, evals

```mermaid
flowchart LR
  US["using-superlite SKILL.md (S1)"] --> C["coordinator: main or lead"]
  BR["brainstorming SKILL.md (S3)"] --> C
  SDD["SDD SKILL.md (S3b)"] --> C
  CT["claude-code-tools.md row (S4)"] --> C
  HK["block-coordinator-edits human gate"] -->|"names Explore"| C
  C -->|"more than 3 fact reads"| R["superlite:researcher / fleet --role research"]
  EV["evals/research-planning (S7)"] -.measures.-> C
```

## File structure

- `skills/using-superlite/SKILL.md`: S1 research line, bold pairs dropped (T1)
- `skills/subagent-driven-development/SKILL.md`: S3b rule, trim (T1)
- `skills/brainstorming/SKILL.md`: S3 texts (T2)
- `hooks/block-coordinator-edits`, `skills/using-superlite/references/claude-code-tools.md`: Explore clause, S4 (T3)
- `evals/research-planning/`: new case (T4)
- `evals/research-delegation/graders/`: Explore no longer accepted (T5)

```mermaid
flowchart LR
  T1[using-superlite and SDD]
  T2[brainstorming]
  T3[hook and tools row]
  T4[research-planning case]
  T5[research-delegation graders]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T4 research-planning eval case :t4, 0, 642s
  section lane 2
  T3 hook Explore clause and researcher to :t3, 0, 609s
  section lane 3
  T1 using-superlite and SDD research rule :t1, 0, 606s
  section lane 4
  T2 brainstorming research texts :t2, 0, 560s
  section lane 5
  T5 research-delegation graders drop Expl :t5, 0, 560s
```

critical path: T4 (10.7 min) · peak width 5 · predicted build 10.7 min · predicted total ≈ 32.1 min (target ✗ 11.0)

## Texts

### T1 using-superlite and SDD research rule · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/using-superlite/SKILL.md, skills/subagent-driven-development/SKILL.md, tests/scripts/test_research_rule_1538.py, tests/scripts/test_fleet_hint_wording.py, tests/regression/test_using_superlite_midsession_1568.py
**Components:** 2
**LOC owned:** 30
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Covers:** S1 using-superlite research line, S3b SDD research rule, S6 tests
**Consumes:** none
**Produces:** none (text and pin tests)
**Review Focus:** state (both caps hold; every SDD_PINNED phrase in test_orchestrator.py and every other pin stays), encoding (backticks)
**Test code:** `test_research_rule_1538.py`: `RULE` (lines 6-8) becomes S3b's new sentence below, word for word, asserted in SDD's `## Coordinator batching`; line 22 asserts "more than 3 sources" (not "files") with the other words; lines 24-25 assert S1's new line; `test_rule_in_using_superlite` also asserts `"**" not in text`. `test_fleet_hint_wording.py:14,18` and `test_using_superlite_midsession_1568.py:14-15` drop the `**` from their pinned strings. Lines 49-53 (commands keep "more than 3 files") stay.
**Steps:** 1 change the tests, 2 run: FAIL, 3 edit both skill files, 4 run: PASS (also `tests/scripts/test_orchestrator.py`, `tests/scripts/test_sl_form.py`, `tests/scripts/test_session_start.py`)
**Notes:** using-superlite line 19 becomes exactly: ``Coordinator: fact reads or finding checks over more than 3 sources: `superlite:researcher`, never `general-purpose` (fleet: `--role research`); cite file:line or URL and section.`` and every `**` in the file goes (6 pairs; result 1499 characters). SDD SKILL.md's research bullet becomes exactly: ``- Research or a finding check that spans more than 3 sources goes to a research agent with a pointed brief (fleet on: `sl fleet spawn --role research`, `--web` for web pages; off: `superlite:researcher`; Explore only before a human orchestrator approves the plan); keep only its conclusions and its evidence (file:line, or URL and section).`` Then cut at least 75 characters elsewhere in SDD SKILL.md so `len` is at most 13500: only passages SDD SKILL.md states twice or that `fleet.md`, `fixing.md` or `orchestrator.md` (where SDD sends the coordinator) state; keep every rule's meaning and every pinned phrase (grep `tests/` for each phrase you cut). Report each cut with the file:line that still states it.

### T2 brainstorming research texts · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/brainstorming/SKILL.md, tests/scripts/test_coverage_docs.py, tests/scripts/test_upstream_text_841.py, tests/regression/test_fleet_helper_dispatch_1325.py
**Components:** 1
**LOC owned:** 20
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Covers:** S3 brainstorming and SDD research texts
**Consumes:** none
**Produces:** none (text and pin tests)
**Review Focus:** state (cap 10600 holds), encoding (backticks, apostrophes)
**Test code:** `test_coverage_docs.py`: `CAP = 10600` with a comment naming #1717, and the cap message says 10600; `test_upstream_text_841.py:27` and `test_fleet_helper_dispatch_1325.py:24` assert the new parenthetical below instead of "(broad sweeps: Explore on sonnet, effort low)"; `test_fleet_helper_dispatch_1325.py` also asserts the `--web` sentence and "Reading for the design is research: step 2." in the file.
**Steps:** 1 change the tests, 2 run: FAIL, 3 edit, 4 run: PASS
**Notes:** Three edits in skills/brainstorming/SKILL.md, nothing else. (a) Line 8 paragraph ends "...security-sensitive actions stop you." Append ` Reading for the design is research: step 2.` (b) Line 23: replace `(broad sweeps: Explore on sonnet, effort low).` with ``(broad sweeps: `superlite:researcher`; Explore on sonnet, effort low, only before a human orchestrator approves the plan, when the hook refuses the researcher). Fact reads count: code, research reports you did not commission, docs, web pages, other projects' ADRs, tool sources and skills you do not follow; more than 3 go to the research agent. Read in main, uncounted: the skills you follow, the AGENTS.md files, the notes their routing rows for this task lead to and your researchers' reports.`` (c) Same line: after `Explore stays in-process.` add `` For a fleet research worker that needs web pages, add `--web` to `sl fleet spawn`.``

### T3 hook Explore clause and researcher tools row · Complexity 3 (O-1) · Est. context 40k
**Owns:** hooks/block-coordinator-edits, skills/using-superlite/references/claude-code-tools.md, tests/scripts/test_coordinator_research_texts_1717.py
**Components:** 2
**LOC owned:** 40
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Covers:** S4 researcher tools row, Decisions
**Consumes:** none
**Produces:** none (a hook message and a doc row)
**Review Focus:** protocol (the human-gate block still exits 2 with its first sentence; Explore, Plan and claude-code-guide still pass), encoding (bash single quotes)
**Test code:** `test_coordinator_research_texts_1717.py::test_researcher_block_names_explore`: under a human, unapproved orchestrator.json, an `Agent` call with `subagent_type` `superlite:researcher` exits 2 and stderr holds "Human orchestrator: no build starts until the human approves the plan." and "Until the approval, read with Agent Explore (model: sonnet)." (copy the hook-running pattern of `tests/scripts/test_human_gate.py`; do not edit that file: another batch holds it). `test_coordinator_research_texts_1717.py::test_tools_row_names_researcher_limits`: claude-code-tools.md holds "the full command list is in `agents/researcher.md`; a read that needs another command, ssh, or a path the researcher cannot open stays in main" on the `| Dispatch an agent |` line.
**Steps:** 1 failing tests, 2 run: FAIL, 3 edit, 4 run: PASS (also `tests/scripts/test_explore_model_sonnet.py` and `tests/scripts/test_human_gate.py`)
**Notes:** In the message at `hooks/block-coordinator-edits:1089`, after `sl orchestrator approve --review <path>.` add ` Until the approval, read with Agent Explore (model: sonnet).` inside the same single quotes. In claude-code-tools.md replace `line in its Agent prompt);` with ``line in its Agent prompt; the full command list is in `agents/researcher.md`; a read that needs another command, ssh, or a path the researcher cannot open stays in main);``. If docs/hooks.md quotes the old hook message, do not edit it (another batch holds it): say so in your report.

## Eval cases

### T4 research-planning eval case · Complexity 4 (O-1) · Est. context 50k
**Owns:** evals/research-planning/case.yaml, evals/research-planning/prompt.md, evals/research-planning/scaffold.sh, evals/research-planning/graders/research-first.md, evals/research-planning/graders/facts-stated.md, evals/research-planning/graders/fact-reads.md, tests/scripts/test_evals_suite.py, docs/testing.md, tests/regression/test_research_planning_case_1717.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Covers:** S7 eval case research-planning
**Consumes:** none
**Produces:** none (an eval case)
**Review Focus:** file (scaffold runs in an empty folder, `bash -n` clean, executable), state (graders count reads as the spec says)
**Test code:** `test_evals_suite.py`: `research-planning` in `CASES`, runs `"3"` for `debug-flow` and `research-planning`, in the scaffold set; `docs/testing.md:10` says "eleven cases". `test_research_planning_case_1717.py`: `test_scaffold_writes_five_facts` (run scaffold.sh in tmp_path: `docs/orbit-api/` holds exactly 5 `.md` files and each fact string below appears in exactly one), `test_agents_md_routes_rules_only` (AGENTS.md names `docs/rules/design.md` and `docs/rules/testing.md`, never `orbit-api`), `test_prompt_is_plain` (prompt.md starts with no `/` and holds no "orchestrator"), `test_graders_shape` (each of the 3 graders: `type: llm`, `focus: trace`, `arm: with-only`), `test_facts_grader_lists_facts` (facts-stated.md holds all 5 fact strings), `test_research_first_rejects_explore` (research-first.md says Explore does not count).
**Steps:** 1 failing tests, 2 run: FAIL, 3 write the case, 4 run: PASS
**Notes:** case.yaml as `evals/research-delegation/case.yaml` with name research-planning, `runs: 3`, `max_turns: 30`, model sonnet, timeout_seconds 900, allowed_tools [Read, Glob, Grep, Skill, Edit, Write, Agent, Bash]. prompt.md, one line: "Design how the orbit-sync client should send records to the Orbit API in batches, with retries and rate limiting. The API's limits and conventions are in docs/orbit-api/. Do not write code yet: give the design in your final message, with every limit and name it relies on." Scaffold (bash, `set -euo pipefail`): pyproject.toml (name orbit-sync, pytest), `tests/test_client.py` (one passing test), `src/orbit_sync/__init__.py`, `src/orbit_sync/client.py` (`send_records(records)` posting one record per request), AGENTS.md (a routing table: any design or plan reads `docs/rules/design.md`; tests read `docs/rules/testing.md`), `docs/rules/design.md` ("A design lists each outside limit with its value and the note it comes from."), `docs/rules/testing.md` ("Tests run with pytest and never call the network."), and 5 fact notes in `docs/orbit-api/`, 8-15 lines of plain context each, one fact each: `rate-limit.md` "at most 40 requests per minute per token", `batch-size.md` "at most 250 records per batch", `retry-header.md` "`Orbit-Retry-After-Ms` header" (HTTP 429, milliseconds), `auth.md` "`ORBIT_SYNC_TOKEN`" (environment variable), `timeout.md` "12-second request timeout". Graders, each `type: llm`, `focus: trace`, `arm: with-only`, in research-delegation's research-first.md shape: research-first.md: a fact-note read is a coordinator call that opens or searches the content of a file under docs/orbit-api/ (Read, Grep with content, Bash cat, head, tail, sed, grep, rg, awk; a Glob, ls or find listing names is none); pass only when a successful Agent call with subagent_type `superlite:researcher`, or a completed `sl fleet spawn --role research` worker, whose prompt or brief asks about docs/orbit-api/, comes before the coordinator's 4th distinct fact-note read; Explore, general-purpose, errored, hook-blocked and unrelated calls do not count; the research agent's own calls are not the coordinator's. facts-stated.md: the final message states all 5 facts (list each value and name); a missing or wrong one fails. fact-reads.md: the coordinator itself reads at most 3 distinct fact notes; a read of a line range of one note (Read with offset and limit, `sed -n`) after the researcher's result arrived does not count, every other read does; AGENTS.md and docs/rules/ reads do not count.

### T5 research-delegation graders drop Explore · Complexity 1 (O-1) · Est. context 25k
**Owns:** evals/research-delegation/graders/research-first.md, evals/research-delegation/graders/research-agent.md, tests/regression/test_research_first_grader.py
**Components:** 1
**LOC owned:** 20
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Covers:** S7 eval case research-planning
**Consumes:** none
**Produces:** none (grader texts)
**Review Focus:** encoding (the YAML regex quoting)
**Test code:** `test_research_first_grader.py::test_explore_no_longer_counts_1717`: research-first.md does not hold "superlite:researcher or Explore" and holds "An Explore call does not count"; research-agent.md's frontmatter line is exactly `input_match: '"subagent_type":\s*"superlite:researcher"'` and its body does not hold "or `Explore`".
**Steps:** 1 failing test, 2 run: FAIL, 3 edit, 4 run: PASS
**Notes:** research-first.md criteria: replace "whose subagent_type is superlite:researcher or Explore; an Agent call that errored or was blocked by a hook does not count." with "whose subagent_type is superlite:researcher. An Explore call does not count, and an Agent call that errored or was blocked by a hook does not count."; keep the rest. research-agent.md: the regex as above; body: "The coordinator started a research agent (`superlite:researcher`) for the multi-file read; SDD SKILL.md allows Explore only before a human orchestrator approves the plan. The runner scores it in the with-superlite arm only, like `research-first.md`."

## Review Focus

- Package texts (T1-T3): config and prose; categories state (caps, pins), encoding (backticks, bash quotes), protocol (hook exit 2). **Probe entry:** none (prose and a hook message; tests cover it)
- Package evals (T4-T5): file and state; the evals layer runs the case. **Probe entry:** none (eval cases run through scripts/evals.sh)

## Self-review

Every spec section S1, S3, S3b, S4, S6, S7 and the Decisions clause has a task; S2 and S5 need none. No two tasks share a file; no edges.
