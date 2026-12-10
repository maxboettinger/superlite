# R3: core capabilities and delegation paths (CORE-9)

Paths are relative to the superlite checkout. "Scripts" means `skills/subagent-driven-development/scripts/`.

## Conclusions

- Depth is at most 2 below the root session: main, batch lead, worker (`docs/fleet.md:148-152`, `:173`). Workers cannot spawn (`agents/implementer.md:6`, `:26`; `docs/gates.md:17`).
- The only real "grandchild" is a worker under a lead (backlog batch or `fleet spawn --role lead`). With fleet off the depth is 1.
- Three persistent channels carry a constraint down: the plan's Global constraints, `docs/superlite/corrections.md` (user corrections), and the standing note (`sl backlog note`, via the lead brief). Rulings and mid-run chat reach a child only if the parent writes them into a message.
- A fleet worker's SessionStart hook exits before it injects corrections (`hooks/session-start:123-144` vs `:252-259`). Workers get corrections only from the prime, a brief or the review packet.
- Script-built artifacts copy the note and corrections. Hand-written briefs (research, checker, writer, `fix-<id>.md`) and `fleet send --text` depend on the lead LLM obeying prose (`scripts/backlog_brief.py:34`). I found no check on this hop.
- Existing checks cover the script-built carriers (unit tests). I found no test, eval or bench task that has a grandchild act on a constraint only the orchestrator knew (AC4 gap).
- No single retry counter exists. Retries must be derived from labels, ledgers and stop records.

## 1. Capabilities, carriers, coverage today

| Capability | Carrier | Exercised today |
|---|---|---|
| Size and route a request | `skills/using-superlite/SKILL.md:6-14`, `commands/{start,feature,mvp,refactor,small}.md` | evals `feature-routing`, `mvp-routing`, `refactor-routing` (skill-fired graders); live |
| Brainstorm, one question batch | `skills/brainstorming`, `orchestrator.md` | evals `brainstorm-first`, `brainstorm-coverage`, `ai-asks-once`, `ai-bounded-quiet` |
| Plan write and lint | `skills/writing-plans`, `scripts/plan_tools.py` (`lint --stable`, `prune`) | unit tests in `tests/scripts/` (I did not enumerate them); no eval |
| Dispatch and scheduling | `SKILL.md:38-56`, `dispatch`, `pool`, `commit_task`, `routing.py` | unit tests; bench runs (`bench/run_*.sh`) |
| Implement with TDD | `agents/implementer*.md`, `skills/test-driven-development`, `run_tests.py` | `bench/tasks/*` with hidden tests; `bench/mechanical_ab.py` |
| Review and fix | `agents/package-reviewer.md`, `fixer-*.md`, `fixing.md`, `findings.py` | `bench/reviewer_eval*.py`, `bench/tasks/combo-planted/PLANTED.md` (names only; contents unread); `tests/scripts/test_findings_*` |
| Final review | `agents/final-reviewer.md`, `plan_tools packet`, `pt_review.py` | unit tests; bench runs |
| Debug | `skills/systematic-debugging`, `commands/debug.md` | eval `debug-flow` (fixed, tests-ran) |
| Resume | `commands/resume.md:7-8`, `orchestrator resume/takeover` | `tests/scripts/test_orchestrator_resume_459.py`, `test_orchestrator_takeover.py` |
| Fleet execution | `skills/subagent-driven-development/fleet.md`, `docs/fleet.md`, `fleet*.py` | unit tests (`test_fleet_*`); manual 11-step smoke table (`docs/fleet.md:128-144`); no live automated run |
| Backlog mode | `backlog.md`, `backlog-main.md`, `backlog*.py` | many `test_backlog_*` unit tests; manual table (`docs/fleet.md:185-192`) |
| Research delegation | `agents/researcher.md`, `hooks/researcher-bash` | eval `research-delegation`; `tests/e2e/test_headless.py:90`; `test_fleet_wave_research_903.py` |
| Finish | `commands/finish.md`, `skills/finishing-a-development-branch`, `sl finish` | not found by name |
| Constraint carriage | `build_prime.py`, `findings.py`, `corrections.py`, `fleet.py:1494` | `test_prime_corrections.py`, `test_brief_corrections.py`, `test_prime_worker_rules_1310.py`, `test_findings_rules_note_1310_1320.py` |

The evals run through `scripts/evals.sh` (`scripts/test_layers.py:52`). `tests/e2e/test_headless.py` has 5 tests (plugin load, session start, test rewrite, agent metrics, in-process researcher).

## 2. Execution paths

- **Fleet off.** The coordinator calls `Agent` (`superlite:<role>`). A fresh implementer reads `.superlite/prime.md`, replies READY, then gets a task message and runs `sl task Tn` (`SKILL.md:52-53`). Agents are reused through `pool.json`; reviews, fixes and research are one-shot Agent calls. Child tests share the run root unless `--worker` is given (`docs/fleet.md:215`).
- **Fleet on.** Every superlite role is a worker (Herdr pane, or a T3 thread under T3). In-process `Agent` for a superlite role is blocked (`docs/fleet.md:7`). One `fleet spawn --for-dispatch` replaces dispatch, spawn and send. A one-turn worker gets a brief file and ends with a status line and a JSON block. `fleet wait` collects it into `fleet/reports/<label>.json`.
- **Differences.** Workers get a separate account and tree (trees on compiled stacks), remote placement, a machine gate, and stop records instead of return values. Workers have no Skill tool (`docs/fleet.md:33`).
- **Backlog.** Main runs `backlog plan/decide/start/run`. Each batch lead runs the normal flow in its own worktree with its own fleet. It is the only mode with a ship lock and `maxapp ship`.

## 3. Nesting

| Parent to child | Mechanism |
|---|---|
| Session to subagent (fleet off) | `Agent` |
| Coordinator to worker (fleet on) | `fleet spawn/send` |
| Main to batch lead | `backlog start`, Herdr pane even under T3 (`docs/fleet.md:264`) |
| Main to plan lead | `fleet spawn --role lead` (`docs/fleet.md:148`) |
| Lead to researcher, reviewer, fixer, implementer, checker | its own fleet (`backlog.md:15-16`) |
| Main to helper worker | research, checker, writer (`backlog-main.md:11`) |

Deepest chain: main, lead, worker. Forbidders: `disallowedTools` lists without `Agent`, `Task`, `SendMessage` and the T3 delegate tools (`agents/implementer.md:6`; the same line in each fixer, reviewer, checker and implementer file); explicit `tools:` for researcher, writer and final-reviewer (`agents/researcher.md:6`, `writer.md:6`, `final-reviewer.md:5`); "Never spawn agents" rules; `block-coordinator-edits` denies `backlog decide|answer|start|plan` in any worker or lead (`hooks/block-coordinator-edits:434-455`). I found no check that stops a lead from running `fleet spawn --role lead` (the refusal list in `docs/fleet.md:154` does not name it); the hook code is unread beyond those lines. The `sl opinion run` members (`fixing.md:33`) are extra external processes of a lead or main, outside this depth count.

## 4. Handoffs

- **Prime** (`.superlite/prime.md`): copied content (rules, plan header, Global constraints, standing note, worker rules, corrections; `build_prime.py:447-454`). Parent to child, once per worker.
- **Task message**: text built by the coordinator; carries paths (`sl task Tn --plan`) plus rulings and interface names copied (`SKILL.md:53`). Fleet: `fleet send Wn Tn`.
- **Brief** (`.superlite/briefs/*.md`): a file path sent, content copied into the file. `fleet send --brief` appends Global constraints once (`fleet.py:2013-2016`).
- **Review packet**: file path; copies the standing note and corrections (`pt_review.py:3969-3999`).
- **Fix brief**: built by `findings route`; copies note, worker rules, corrections (`findings.py:37`, `:664`).
- **Standing note**: main stores it, the lead brief copies it, the lead copies it onward (`backlog_brief.py:34`).
- **Report**: DONE report, findings, `concerns`, `red`, saved to `fleet/reports/<label>.json` and `.md`.
- **Question**: lead to main through `.superlite/question.json`; the answer returns as `answer-<n>.json` (`backlog.md:20`).
- **Free text**: `fleet send --text`, `backlog tell`.

## 5. Constraint flow

| Hop | Carrier | Drop risk | Existing check |
|---|---|---|---|
| User to orchestrator, then recorded | `sl corrections add`; session-start asks for it in prose (`hooks/session-start:260`) | not recorded | none |
| Plan Global constraints to worker | prime, `sl task Tn` | prime built before an edit | `plan_tools.py:3130-3138` warns; `task.py:165,194` stale note (#1380) |
| Corrections to worker | prime, review brief, fix brief, packet | file over 2,048 bytes is ignored by readers (`corrections.py:12`); hand brief | fail-open readers; unit tests |
| Standing note, main to lead | lead brief | note stored after the lead started | `docs/fleet.md:167` prints a `note:` line |
| Standing note, lead to worker | script briefs copy it | hand-written briefs, `--text` | none found (Grep "standing note" over `scripts/`: nine files, none validates a brief) |
| Ruling (progress.md) to worker | task message prose | omitted | none |
| Worker to a fleet-off subagent | message only | whether SessionStart runs for an Agent child is unverified | none |

A grandchild chain: main knows a note, the lead brief carries it, the lead must copy it into a research brief by hand, the researcher reads the brief. Every hop after the lead brief is prose-dependent for hand-written briefs.

## 6. Retries and repeats

- Resend once: stalled prime or send (`docs/fleet.md:51`, `:73`), brief not taken (`:204`), report missing (ASKED then UNKNOWN, `:84`), lead without Status or idle (`:183`), invalid `question.json`.
- Re-place: slow start on another account (`:77`), remote to local fallback (`:230`).
- Escalate: Sonnet task to one Opus attempt (`routing retry`, `SKILL.md:54`); fixer tier after 2 failed rounds; a repeat finding one tier up (`fixing.md:21,64`); Haiku miss goes to tier 1, `routing miss`.
- Re-review: a fresh final reviewer for a partial or unverified review (`SKILL.md:92`); rounds labelled `FR<n>`.
- Records: `fleet.json`, `pool.json`, `fleet/reports/*.json` (`status_reported`, `concerns`, `red`), `findings.jsonl`, `.superlite/fixes/<id>.md`, `incidents.jsonl`, `progress.md` rulings, `~/.superlite/history.jsonl` (`docs/how-a-run-works.md:3`). No field totals retries.

## 7. Candidate tasks (L = live model calls)

| Capability | Smallest task | Pass / partial / fail |
|---|---|---|
| Routing (L) | existing evals | skill fired / wrong skill late / none |
| Brainstorm (L) | `ai-asks-once` | one batch / two batches / none or code first |
| Plan and lint | fixed 3-task spec; run `lint --stable` | lint passes / warnings / refused |
| Dispatch | stub plan, 2 ready tasks (no model) | both offered / one / none |
| TDD implement (L) | `bench/tasks/minisheet` | hidden tests pass / some pass / none, with red-run line present |
| Review and fix (L) | `combo-planted` defect | defect found and fixed / found, not fixed / missed |
| Debug (L) | `debug-flow` | fixed and test ran / fixed untested / not fixed |
| Resume | kill a 3-task run after T1 | T2, T3 run, T1 not redone / T1 redone / stuck |
| Fleet (L) | 2-task plan, fleet on | both tasks DONE and committed / one BLOCKED / spawn fails |
| Backlog (L) | one issue, one batch, no ship | lead DONE with notes / NEEDS_DECISION / parked |
| Grandchild constraint (L, AC4) | `sl backlog note "prefix every new helper zz_"`; lead delegates a research or fix task | worker file uses prefix / lead briefs had it, worker ignored it / lead brief lacked it |
| Corrections reach worker | `sl corrections add` then a one-task fleet run (no model for the brief check) | prime and brief hold the line / only one / neither |

## Recommendations for CORE-9

1. AC1: take one task per row above and reuse the existing evals, `bench/tasks`, and `combo-planted` as seeds; add only the fleet, backlog and grandchild rows.
2. AC3: add a retry total that reads the `fleet/reports` labels, `findings.jsonl` `repeat of` rows and `routing` records, so no new instrumentation is needed.
3. AC4: build the grandchild row first. Check the brief file the lead wrote (cheap, offline) before the worker's output (live).
4. AC6: score the grandchild row on task success; do not score fewer briefs as better.
5. AC7: justify a "constraint reached the grandchild" check by the hand-written-brief gap in section 5.
