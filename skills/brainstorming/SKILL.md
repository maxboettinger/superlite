---
name: brainstorming
description: Use when the user asks to build a feature or component, add functionality, or change behavior, before any implementation code is written.
---

# Brainstorming

Turn a request into an approved design with as little ceremony as it allows. Intent first: know what the user wants and what success looks like before picking an approach. Who orchestrates is chosen first; after planning only destructive, outward-facing (push, merge, publish) or security-sensitive actions and major or uncertain decisions stop you. Reading for the design is research: step 2.

## 1. Size the request, in one line

Announce it: "Bounded: one batch of questions, then a short design here." The user can override.

- **Trivial** (a few tool calls: a typo, a rename, a one-line fix): do it, exit this skill. With a human orchestrator nothing is built, not even a small request, before the human approves a review plan (a one-page form for small ones).
- **Bounded** (a change to a flow that already exists in the repo): short design, one human approval.
- **Architectural** (a new project or subsystem, or changes to interfaces others depend on): one combined design and plan doc, one approval.
- **Spike** ("can we...", "is it possible...", throwaway is fine): say what you will try in 2 sentences and try it. The output is an answer, not code.

Hidden complexity found mid-task raises the size: say so and step up. Several independent subsystems: say so, brainstorm only the first.

## 2. Explore and ask, once

Read relevant code and recent commits first (broad sweeps: `superlite:researcher`; Explore on sonnet, effort low, only before a human orchestrator approves the plan, when the hook refuses the researcher). Fact reads are code, research reports you did not commission, docs, web pages, other projects' ADRs, tool sources and skills you do not follow: read a few known files yourself; a broad sweep (many files, a search across a tree, web research, a search over many files that needs a second pass, Grep included) or a read with noisy output goes to the research agent. Always read in main: the skills you follow, the AGENTS.md files, the notes their routing rows for this task lead to and your researchers' reports. Never ask what repo or request already answers. Ask only when the answer changes what gets built; rule the rest. Purpose unknown: it is the first question of the batch. `sl` below is `<skill-dir>/../subagent-driven-development/scripts/sl`. Fleet on (`sl fleet status`): a researcher, checker or writer is `sl fleet spawn --role research|checker|writer --brief F --plan .superlite`; Explore stays in-process. For a fleet research worker that needs web pages, add `--web` to `sl fleet spawn`.

**Coverage pass** (architectural work, before any question): Read `coverage.md` in this skill's folder and follow it. It gives each decision category one `## Coverage` row: settled, ruled, n/a, spike or open. All 14 rows (compact form below), none merged or dropped: scope and success criteria; domain and data model; persistence and migration; interfaces and contracts; UI states; concurrency and state ownership; error handling and recovery; security and privacy (untrusted input); performance and limits (sizes, timeouts); observability; testing strategy; compatibility; rollout (release order, rollback); research unknowns. A ruled row's basis is the decision itself (a number, a step), not "none needed". Research unknowns become spike tasks, never questions; the open rows are the questions. No stored-data migration: `**Coverage:** compact` keeps only the rows that apply plus `Persistence and migration` as `n/a` (`coverage.md`). `**Coverage:** off` in the spec, or from the user, skips the pass.

Run `sl orchestrator status` first. If purpose, constraints or success criteria are still missing, ask them in ONE `AskUserQuestion` call (no question tool: one plain-text message, same cap, nothing asked outside its numbered questions): up to 4 questions, multiple choice where possible, your recommended option first. For architectural work, include the plan `detail` choice in the same batch (AI orchestrator: a `Ruling:` line, not a question): `contracts`, `tests` (the default) or `full` (recommend it when the core is algorithmic or risky). When the status names no orchestrator, take it from the request, in a headless run AI with a `Ruling:`, else as one single-choice question in that same call, options `Human orchestrator: I approve the plan before it runs` and `AI orchestrator: asks only major questions while planning, then hands off` (details in `../subagent-driven-development/orchestrator.md`); then record it: `sl orchestrator set human|ai`. Bounded work gets at most one batch. **Rank and cap:** rank the open questions (coverage rows too) by what the answer saves: major and uncertain first (the cap never rules them away), then those whose answer shrinks the plan or makes a task mechanical enough for a cheaper model. Ask at most 2 rounds of 4 (plain text: 4 per message, no 5th, the rest after the reply); rule the rest as `Ruling:` lines the user can veto (a coverage row: `ruled`). Nothing missing: ask nothing.

With an AI orchestrator (chosen, the user still present) the batch holds only **major** decisions (design, scope, a trade-off, anything destructive or outward-facing) and **uncertain** ones (you cannot name the right answer from the code, docs or the user's messages). Minor and medium choices are `Ruling:` lines, never questions. A second batch only when an answer opens a new major question, a coverage row is still open, or writing the plan surfaces one before the first dispatch. After the first dispatch the AI orchestrator asks only a major or uncertain decision that surfaces, at the next step boundary (SDD "Stop conditions").

## 3. Design

Write your understanding (user's words apart from your assumptions), then the design: architecture, components, data flow, error handling and testing, as short as size allows.

- **YAGNI.** Cut every feature neither the user asked for nor the success criteria need.
- **Clear units.** One purpose each, a defined interface, testable alone; its job, use and dependencies are sayable. If use needs its internals, fix the boundary.
- **Data shape first.** Name the core types and the owner of each piece of state before the logic. States that exclude each other are one type, never flags that must stay in sync; outside data is parsed once at the boundary and trusted inside.
- **Fit the codebase.** Follow existing patterns. Fix existing code only where it blocks the work; no unrelated refactors.
- **UI.** More than one sensible shape: show mockups of the options before the plan (the harness's canvas or artifact tool, else a sketch in chat). Unattended: pick, sketch it, record the `Ruling:`.
- Name the chosen approach and, if a real alternative exists, why not it, in one sentence. Do not present three approaches by default.

## 4. Approve once, then build

**Bounded:** run `<skill-dir>/../subagent-driven-development/scripts/sl worktree ensure <topic>` and work in the folder it prints. AI orchestrator: present the design in chat. Human orchestrator: once step 2's `set human` ran (the hook records no reply before it), write the one-page review plan there and ask as Architectural step 3 says, up to `approve --review`. Then implement with `superlite:test-driven-development`; no machine plan. Close with a fresh `superlite:final-reviewer`: save the design as `.superlite/design.md`, then build its packet with `sl plan_tools packet --inline --spec .superlite/design.md --base <start-sha>` (SDD Final review 2-3; later rounds add `--since <reviewed head>`).

**Architectural:**

1. With an AI orchestrator write ONE doc, `<plans>/YYYY-MM-DD-<topic>.md` (`<plans>` is `docs/superpowers/plans/` when that folder exists, else `docs/plans/`; a user-named location wins): the design above (with the `## Coverage` table), then `superlite:writing-plans`' plan half, appended. With a human orchestrator write the review plan instead (`<date>-<topic>.review.md`, template `../writing-plans/review-plan.md`). The doc is the first file of the change: run `sl worktree ensure <topic>` (with `--branch <name>` for a project with a branch rule) first and write it there, never into the shared main checkout (a plan header `**Worktree:** none` opts out).
2. Self-review inline for placeholders, contradictions, scope (one plan, or decompose?), ambiguous requirements and what a builder would still have to guess; fix them in place. No review loop, no subagent.
3. With a human orchestrator ask in plain text, not AskUserQuestion (the hook verifies the human's typed reply): the review plan's path, a five-line summary and "Reply approve to start, or tell me what to change"; END THE TURN and do nothing until the human replies. Then run `sl orchestrator approve --review <path>` and write the machine plan from it with `superlite:writing-plans`. With an AI orchestrator skip the approval. Run `sl graphify_gate`; on `needs_install: true` add the Graphify install opt-in (`uv tool install graphifyy`) to that same question. Never install without a yes.
4. On approval, invoke `superlite:subagent-driven-development` once, in this session (the one coordinator).

Until approval only read-only exploration: no scaffolding, installs or product code.

## AI orchestrator

Unattended (the user says they are away, "decide yourself", the prompt pre-approves design and plan, or a headless run): skip step 2's questions. Pick the sensible default for each minor or medium open question and coverage row, and record it in the doc (bounded work: in chat) as a line below; a major or uncertain one stays open, its dependent work held, and the closing message lists it as a question:

`Ruling: <decision> (because <reason>)`

Install Graphify only if `SUPERLITE_ALLOW_INSTALL=graphify` is set. Then build (bounded: `sl worktree ensure <topic>` first, work in the folder it prints) or invoke `superlite:subagent-driven-development` (architectural: the doc and all later work go in that worktree, step 4). The closing message lists all rulings. Destructive, outward-facing and security-sensitive actions are deferred, not waited on: take the safe path, record it, keep going.

## Red flags

| Thought | Reality |
|---|---|
| "I'll start while they read the design" | A human's approval is the gate. Present, then stop. |
| "I know this kind of app, so it's bounded" | A new project is architectural. |
