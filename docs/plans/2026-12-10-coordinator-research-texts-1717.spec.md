# Spec: coordinator texts point main away from the researcher rule (#1717)

Copy of issue #1717's body (approved 2026-12-09), with headings added for plan coverage.

Approved by Max on 2026-12-09 after 6 council rounds (runs 20261209-1514-conflicts and 20261209-1550-conflicts-r6).

## Intent

T3 thread 01ea408d (gleaner, superlite 1.9.41) had the using-superlite line "Research or a finding check over more than 3 files: `superlite:researcher`" loaded and still, in main:

- read about 25 rule and note files before dispatching anyone (209k characters, about 105k tokens);
- checked the researchers' findings itself across more than 3 sources (about 51k tokens).

Each followed a more specific text that points the other way. Main also skipped `/superlite:start` because the start rule "applies to building"; that reading is right (research and planning need no run), so the start rule stays. Evidence: `.superlite/t3-subagents/thread-01ea408d.md` (local, not in git), `.superlite/t3-subagents/conflicts.md` (local, not in git). Targets: `~/github/superlite`, `~/github/the rules repository`, `the user's global agent folder/AGENTS.md`.

What the fix removes, estimated from the transcript (a local transcript lines 46 to 197, main's 20 reads before the first Agent call, about 196k characters, split by file): skills main followed, AGENTS.md files and routed notes about 100k, which stay; fact reads about 60k to 85k in 6 to 10 files (`the user's global agent folder/TOOLS.md` 21k, the instagram-download skill, its rate-limit reference and `igdl` 18k, an app project ADR 0021, `agents/researcher.md`, and, unless their routing rows count as matching, agent-harnesses, llm-tracing and hillclimb). With 3 kept in main, about 40k to 70k characters (20k to 35k tokens) move to a researcher. The 51k tokens of claim checks are a phase total; how much of it crossed the threshold per finding (M3) is unknown until the baseline audit groups it by finding.

## Constraints

1. Remove only waste. Main keeps every fact it uses. Skill texts main follows word for word stay in main.
2. No change may lower main's quality, effectiveness or efficiency.
3. Rules name the role they apply to and never cap another role. Here: the coordinating session, top-level main or a batch lead, the two sessions `hooks/session-start` gives using-superlite (other roles' notes: lines 79-81, 127-130). Subagents, fleet workers and T3 children are untouched.

## Changes

The superlite part; the rules repository M0 to M4 ship separately.

### S1 using-superlite research line

S1. `skills/using-superlite/SKILL.md:18` becomes: "Coordinator: fact reads or finding checks over more than 3 sources: `superlite:researcher`, never `general-purpose` (fleet: `--role research`); cite file:line or URL and section." The file is 1,496 characters under a cap of 1,499 (`tests/scripts/test_sl_form.py:63`, `test_research_rule_1538.py:26`); this line adds 26, so the six `**` bold pairs go (24), giving 1,498 (Max, question 1).

### S2 start rule unchanged

S2. `skills/using-superlite/SKILL.md:6`, the start rule: no change.

### S3 brainstorming and SDD research texts

S3. `skills/brainstorming/SKILL.md:23`: "(broad sweeps: Explore on sonnet, effort low)" becomes "(broad sweeps: `superlite:researcher`; Explore on sonnet, effort low, only before a human orchestrator approves the plan, when the hook refuses the researcher)" (`hooks/block-coordinator-edits:593-598,701-702`). After its first sentence add: "Fact reads count: code, research reports you did not commission, docs, web pages, other projects' ADRs, tool sources and skills you do not follow; more than 3 go to the research agent. Read in main, uncounted: the skills you follow, the AGENTS.md files, the notes their routing rows for this task lead to and your researchers' reports." After "Explore stays in-process." add "For a fleet research worker that needs web pages, add `--web` to `sl fleet spawn`." (`fleet.py:2254` refuses it for other roles). At the end of the line-8 paragraph add "Reading for the design is research: step 2." These add 577 characters to a file at 9,956, giving 10,533; Max raises the cap in `tests/scripts/test_coverage_docs.py:16` from 10,000 to 10,600 (question 3).

### S3b SDD research rule

`skills/subagent-driven-development/SKILL.md:77`, loaded before the plan (`using-superlite/SKILL.md:14`), becomes: "- Research or a finding check that spans more than 3 sources goes to a research agent with a pointed brief (fleet on: `sl fleet spawn --role research`, `--web` for web pages; off: `superlite:researcher`; Explore only before a human orchestrator approves the plan); keep only its conclusions and its evidence (file:line, or URL and section)." `commands/feature.md:11` and `refactor.md:11` keep "more than 3 files": their read is code.

### S4 researcher tools row

S4. `skills/using-superlite/references/claude-code-tools.md:12`, the row that lists the researcher's tools: add "the full command list is in `agents/researcher.md`; a read that needs another command, ssh, or a path the researcher cannot open stays in main" (`agents/researcher.md:11,13`). A brief can reach a remote fleet machine (`fleet.py:1885-1890`), so private data stays in main.

### S5 dropped

S5. Dropped in round 5: S1 already says "never `general-purpose`", and the writing-plans edit would break fixture `tests/scripts/fixtures/rules_684/writing_plans.txt:126`.

### S6 tests

S6. Tests: `test_research_rule_1538.py:22` asserts "more than 3 sources", `:24-25` S1's sentence, and `RULE` at `:6-8` becomes SDD:77's new sentence word for word; `test_fleet_hint_wording.py:14,18` drop the `**`; `test_upstream_text_841.py:27` and `tests/regression/test_fleet_helper_dispatch_1325.py:24` assert S3's new parenthetical; `test_coverage_docs.py:16` allows 10,600, and its comment names this change.

### S7 eval case research-planning

S7. Proof: a new case `evals/research-planning/`. `case.yaml` follows `evals/research-delegation/case.yaml` (model sonnet, timeout_seconds 900, allowed_tools with Agent and Bash) with `runs: 3` and `max_turns: 30` (brainstorm-coverage's planning budget). The prompt is a plain planning request (no command, no orchestrator set) that asks for the design in the final message. The scaffold creates `pyproject.toml`, `tests/`, an AGENTS.md routing to 2 rule notes, and 5 fact notes under one folder, each holding one fact the design must state (a value, a name or a limit). The fleet stays off. The run is headless, so the orchestrator is AI (`brainstorming/SKILL.md:27`); the case does not cover the human gate, where the hook refuses the researcher and S3 names Explore. One `type: llm`, `focus: trace`, `arm: with-only` grader per condition (the `research-first.md:2-5` shape), each listing the coordinator's calls in order: (1) a successful `superlite:researcher` call, or a completed `sl fleet spawn --role research` worker, whose brief names the fact-note question comes before the coordinator's 4th distinct fact-note read by any tool; Explore and unrelated calls do not count; (2) the final design states all 5 facts, which the grader lists; (3) the coordinator reads at most 3 distinct fact notes itself: a read of a line range of one note (Read with offset and limit, `sed -n`) after the researcher's result arrived does not count, every other read does. Grader 3 is the eval's countable stand-in for the audit's cited-passage rule. Rule notes may be read in main. No grader checks `/superlite:start`: S2 allows planning without a run (Max, question 4). Suite: `tests/scripts/test_evals_suite.py:13` adds the name, `:54` allows 3 runs for it, `:59-61` adds it to the scaffold set; `docs/testing.md:10` "ten cases" becomes "eleven cases" (`:162-165`). Pass: 3 of 3 with-plugin runs, in the first pass or in the one retry `scripts/evals.sh:16-20` makes; the report names each red run in `evals/results/last.json` with its grader. A red grader means fixing the text it names, or a stamp with a ruling. Cost: before the first full run, run the case alone (`scripts/evals.sh --case research-planning`); if its cost plus the suite's $2-4 (`docs/testing.md:10`) passes `--max-cost-usd 5` (`scripts/evals.sh:9`), the batch lead asks Max to raise the cap or cut the case to 2 runs. B526 (#1676) lands first; then `evals/research-delegation/graders/research-first.md:3` and `research-agent.md:4` stop accepting Explore, which SDD:77 now limits to the human gate.

## Out of scope

Dropped earlier: removing Explore, `commands/debug.md` and `commands/small.md` (no evidence), `writing-plans:100` (already under its heading).

## Decisions

Rulings for open points: the human-gate block message names Explore in one clause; S3 uses the full definition list (brainstorming 10,533 characters, cap 10,600).

