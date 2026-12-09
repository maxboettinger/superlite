# B483: brainstorming Bounded path names the review plan and the typed approve (#1510)

**Goal:** the brainstorming skill's Bounded step tells a human-orchestrator run what the hooks enforce: `sl orchestrator set human` first, then the one-page review plan and a typed `approve`; an AI-orchestrator run presents the design in chat and goes on.
**Architecture:** prompt text only: one rewritten paragraph in skills/brainstorming/SKILL.md paid for by wording cuts in the same file, one clause in skills/writing-plans/review-plan.md, one regression test.
**Tech stack:** Markdown prompt files, pytest through `sl run_tests`.
**Spec:** docs/plans/2026-12-09-brainstorming-bounded-approval-b483.md (this file, section Design; issue #1510).
**Detail:** full
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch changes: skills/brainstorming/SKILL.md, skills/writing-plans/review-plan.md (held by no started batch), tests/regression/test_brainstorming_bounded_approval_1510.py (new), tests/scripts/test_session_state.py (held by no started batch). hooks/record-human-reply stays unchanged (main's ruling).
- skills/brainstorming/SKILL.md stays at most 10000 characters (`len(read_text())`, held by tests/scripts/test_coverage_docs.py and five more tests); every phrase a test pins stays.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b483-brainstorming-bounded-approval/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

Understanding: #1510. Step 4's Bounded paragraph says "present the design in chat; stop until the user says yes". With a human orchestrator, hooks/block-coordinator-edits blocks every build edit until `sl orchestrator approve --review <path>` succeeds, and that needs a typed approving reply that hooks/record-human-reply wrote. The hook writes a reply only while `.superlite/orchestrator.json` says mode human and approved false (record-human-reply:39-43), so a reply typed before `sl orchestrator set human` is lost; an AskUserQuestion answer is never a UserPromptSubmit prompt and never counts. With an AI orchestrator the "stop until yes" contradicts the skill's own `## AI orchestrator` section (no approval) and the ai-bounded-quiet eval case.

Main's ruling: edit the skill text; the hook stays.

Approach:
- Bounded paragraph: AI orchestrator presents the design in chat and goes on; human orchestrator runs `sl orchestrator set human` first, then writes the one-page review plan and asks for the typed approve exactly as Architectural steps 1 (worktree first, review plan there) and 3 (plain text, END THE TURN, `approve --review`) say. `approve --review <path in the worktree>` binds the session to the worktree's run folder and moves the pending gate (orchestrator.json and human-replies.jsonl) along (state.py `_move_gate`), so the Architectural order holds for Bounded too. "No plan doc" becomes "No machine plan", since the review plan is a doc.
- review-plan.md step 2: the typed reply is recorded only after `sl orchestrator set human` (the issue comment's case 1 came through this path too).
- Room under the 10000 cap, wording only, each cut a rule this file already states elsewhere: Architectural step 1 drops "the machine plan comes after the yes" (step 3 says it); step 4 drops the sentence on what SDD runs (writing-plans "Lint, extract what's stable" and SDD's Planning check hold it); the AI orchestrator section drops "the plan `detail` included" (step 2 says detail is a `Ruling:` line for an AI orchestrator); the size list drops "in-chat" and the Red flags row drops "and a yes" (step 4 now says which orchestrator gets which approval).

Ruling: no hook change; hooks/record-human-reply keeps refusing AskUserQuestion answers (main's ruling).
Ruling: the Bounded AI-orchestrator branch drops "stop until the user says yes", since the skill's AI orchestrator section and the ai-bounded-quiet eval already say no approval (lead's ruling).
Ruling: skills/writing-plans/review-plan.md gets one clause; no started batch holds it (lead's ruling).
Ruling: `**Coverage:** off`: a bounded wording fix; the 14-row pass is for architectural work (lead's ruling).
Ruling: T1 reworded during the build: the Bounded line names "step 2's `set human`" instead of a second `sl orchestrator set human` (tests/scripts/test_orchestrator_once_486.py keeps one in the file), and review-plan.md step 2 gains a leading sentence instead of a changed parenthesis (tests/scripts/fixtures/rules_684 keeps the old sentence) (lead's ruling).
Ruling: plan pass (astra, sol): T2 makes the Bounded line one sequence (one `worktree ensure` first; human: review plan there, step 3 up to `approve --review`, no machine plan) and makes review-plan.md's `set human` conditional on the status, since start.md says never set it again and `set` writes approved false; T3 tests that a reply typed while bound to the launch checkout approves a worktree review plan without `lint --stable` (lead's ruling). (superseded)
Ruling: final review round 1 (FR1 approved; sol pass): review-plan.md step 2 names `sl orchestrator set human` as brainstorming step 2's launch-checkout step instead of a bare `status` check, which exits 2 from a linked worktree; the size list and the Red flags row scope the approval to the human; the Bounded line names Architectural step 3; "revise and re-present once" is cut (review-plan.md step 2 holds it) (lead's ruling).

## Main diagram

```mermaid
flowchart LR
  S["sl orchestrator set human"] --> H["record-human-reply records typed replies"]
  R["one-page review plan"] --> A["typed approve"]
  H --> A
  A --> P["sl orchestrator approve --review"]
  P --> B["block-coordinator-edits lets the build through"]
```

## File structure

- skills/brainstorming/SKILL.md: the Bounded paragraph and the wording cuts (T1).
- skills/writing-plans/review-plan.md: step 2 names `sl orchestrator set human` (T1).
- tests/regression/test_brainstorming_bounded_approval_1510.py: pins the new text (T1, T2).
- tests/scripts/test_session_state.py: the Bounded human gate sequence (T3).

## Task graph

```mermaid
flowchart LR
  T1[bounded approval text]
  T2[bounded one sequence]
  T3[bounded gate test]
  %% taskgraph
  T1 --> T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 bounded approval text :t1, 0, 513s
  T2 bounded one sequence :t2, 513, 512s
  section lane 2
  T3 bounded gate test :t3, 0, 477s
```

critical path: T1 → T2 (17.1 min) · peak width 2 · predicted build 17.1 min · predicted total ≈ 36.0 min

## Prompt text

### T1 bounded approval text · Complexity 1 (O-1) · Est. context 30k
**Owns:** skills/brainstorming/SKILL.md, skills/writing-plans/review-plan.md, tests/regression/test_brainstorming_bounded_approval_1510.py
**Components:** 2
**LOC owned:** 40
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (2 components, about 40 LOC, fast tests)
**Covers:** Design
**Consumes:** none (existing skill text)
**Produces:** none (prompt text and its test)
**Review Focus:** file: the Bounded line keeps every pinned phrase and SKILL.md stays at most 10000 characters
**Test code (verbatim):** tests/regression/test_brainstorming_bounded_approval_1510.py
```python
"""#1510: the brainstorming Bounded step names the human orchestrator's review plan and typed approve."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "brainstorming" / "SKILL.md"
REVIEW = ROOT / "skills" / "writing-plans" / "review-plan.md"


def _bounded() -> str:
    return next(l for l in SKILL.read_text(encoding="utf-8").splitlines() if l.startswith("**Bounded:**"))


def test_bounded_human_sets_mode_then_review_plan_and_typed_approve():
    line = _bounded()
    assert "Human orchestrator: `sl orchestrator set human` first (the hook records no reply before it)" in line
    assert "the one-page review plan and its typed approve as in Architectural steps 1 and 3" in line


def test_bounded_ai_presents_in_chat_without_a_stop():
    line = _bounded()
    assert line.startswith("**Bounded:** AI orchestrator: present the design in chat. ")
    assert "stop until the user says yes" not in line
    assert "No machine plan." in line
    assert "No plan doc." not in line


def test_review_plan_records_reply_after_set_human():
    lines = REVIEW.read_text(encoding="utf-8").splitlines()
    step2 = next(l for l in lines if l.startswith("2. Show it in plain text"))
    assert "recorded only after `sl orchestrator set human`" in step2
```
**Steps:** 1 write the test, 2 run it: FAIL, 3 make the replacements below, 4 run: PASS, plus every test that reads the two files (list below).
**Notes:** each replacement's old text occurs exactly once; replace it whole.
1. SKILL.md: `**Bounded:** present the design in chat; stop until the user says yes. Then run` becomes ``**Bounded:** AI orchestrator: present the design in chat. Human orchestrator: `sl orchestrator set human` first (the hook records no reply before it), then the one-page review plan and its typed approve as in Architectural steps 1 and 3. Then run``.
2. SKILL.md: `in the folder it prints. No plan doc. Close with a fresh `superlite:final-reviewer`: save the approved design as` becomes `in the folder it prints. No machine plan. Close with a fresh `superlite:final-reviewer`: save the design as`.
3. SKILL.md: ``(`../writing-plans/review-plan.md`); the machine plan comes after the yes. The doc`` becomes ``(`../writing-plans/review-plan.md`). The doc``.
4. SKILL.md: ``in this session (the one coordinator). It runs `lint --stable`, dispatches the stable tasks at once and patches only the FIX tasks.`` becomes `in this session (the one coordinator).`.
5. SKILL.md: ``, the plan `detail` included, and record it`` becomes `, and record it`.
6. SKILL.md: `Trivial is exempt. Bounded gets a short design and a yes. |` becomes `Trivial is exempt. Bounded gets a short design. |`.
7. SKILL.md: `repo): short in-chat design, one approval.` becomes `repo): short design, one approval.`.
8. review-plan.md step 2: `(the hook checks your typed reply; an AskUserQuestion answer does not count)` becomes ``(the hook checks your typed reply, recorded only after `sl orchestrator set human`; an AskUserQuestion answer does not count)``.
After the edits `python3 -c "print(len(open('skills/brainstorming/SKILL.md', encoding='utf-8').read()))"` prints 9985.
Tests that read the two files: tests/scripts/test_coverage_docs.py, test_docs_941_brainstorming.py, test_docs_design_checks_1514.py, test_docs_inline_review_1386.py, test_question_cap_skill_849.py, test_isolation_wording.py, test_orchestrator.py, test_orchestrator_once_486.py, test_upstream_text_841.py, test_review_plan_doc_851.py, test_writing_plans_split_684.py, tests/regression/test_fleet_helper_dispatch_1325.py, tests/regression/test_plain_text_batch_cap.py.

### T2 bounded one sequence · Complexity 1 (O-1) · Est. context 30k
**Owns:** skills/brainstorming/SKILL.md, skills/writing-plans/review-plan.md, tests/regression/test_brainstorming_bounded_approval_1510.py
**Components:** 2
**LOC owned:** 30
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (2 components, about 30 LOC, fast tests)
**Covers:** Design
**Consumes:** none (T1's text)
**Produces:** none (prompt text and its test)
**Review Focus:** file: one `worktree ensure` in the Bounded line, every pinned phrase kept, SKILL.md at most 10000 characters
**Test code (verbatim):** in tests/regression/test_brainstorming_bounded_approval_1510.py replace the three test functions with:
```python
def test_bounded_is_one_sequence():
    line = _bounded()
    assert line.startswith("**Bounded:** run `<skill-dir>/../subagent-driven-development/scripts/sl worktree ensure <topic>` and work in the folder it prints. AI orchestrator: present the design in chat. ")
    assert line.count("worktree ensure") == 1
    assert "Human orchestrator: once step 2's `set human` ran (the hook records no reply before it), write the one-page review plan there and ask as step 3 says, up to `approve --review`." in line
    assert "Then implement with `superlite:test-driven-development`; no machine plan." in line
    assert "stop until the user says yes" not in line


def test_review_plan_sets_human_only_when_unset():
    lines = REVIEW.read_text(encoding="utf-8").splitlines()
    step2 = next(l for l in lines if l.startswith("2. "))
    assert step2.startswith("2. When `sl orchestrator status` does not say human, run `sl orchestrator set human` first: the hook records a typed reply only after it. Show it in plain text, not AskUserQuestion")
```
**Steps:** 1 replace the tests, 2 run: FAIL, 3 make the two replacements below, 4 run: PASS, plus the 13 reader tests T1 names.
**Notes:**
1. SKILL.md: the whole line that starts `**Bounded:**` becomes:
**Bounded:** run `<skill-dir>/../subagent-driven-development/scripts/sl worktree ensure <topic>` and work in the folder it prints. AI orchestrator: present the design in chat. Human orchestrator: once step 2's `set human` ran (the hook records no reply before it), write the one-page review plan there and ask as step 3 says, up to `approve --review`. Then implement with `superlite:test-driven-development`; no machine plan. Close with a fresh `superlite:final-reviewer`: save the design as `.superlite/design.md`, then build its packet with `sl plan_tools packet --inline --spec .superlite/design.md --base <start-sha>` (SDD Final review 2-3).
2. review-plan.md: `2. Run `sl orchestrator set human` first: the hook records a typed reply only after it.` becomes `2. When `sl orchestrator status` does not say human, run `sl orchestrator set human` first: the hook records a typed reply only after it.`
After the edits SKILL.md is 9987 characters.

### T3 bounded gate test · Complexity 2 (O-1) · Est. context 40k
**Owns:** tests/scripts/test_session_state.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (1 component, about 30 LOC, fast tests)
**Covers:** Design
**Consumes:** none (existing `repo` fixture and the helpers `sl`, `prompt`, `review` in that file)
**Produces:** none (tests)
**Review Focus:** state: the reply typed while bound to the launch checkout approves the worktree's review plan; a reply typed before `set human` never counts
**Test code (contracts):** add after `test_pending_gate_follows_the_session_to_its_worktree`:
- `test_bounded_review_in_worktree_approves_without_lint`: `sl(main, A, "set", "human")` returns 0; `f = review(wa)` (the review plan inside the worktree); `prompt(main, A, "approve")` returns 0; `sl(main, A, "approve", "--review", f)` returns 0; then `json.loads((wa / ".superlite" / "orchestrator.json").read_text())` has `approved` true and `review_path` set, and `main / ".superlite" / "orchestrator.json"` no longer exists (the gate moved).
- `test_reply_before_set_human_is_not_recorded`: `prompt(main, A, "approve")` first, then `sl(main, A, "set", "human")`, `f = review(main)`, and `sl(main, A, "approve", "--review", f)` returns 3.
**Steps:** 1 write the tests, 2 run them: they pass on the current code (they pin the order the skill now names; a failure is a real defect: report it with the output, do not change code outside the Owns), 3 report.
**Notes:** read the `repo` fixture, `review` and `prompt` helpers first; if `review(wa)` writes the file before `set human`, write it after `set` so its mtime precedes the reply.

## Review Focus

- prompt text (skills): T1 case above. Probe entry: none (prompt text; no runnable entry).

LAYERS: headless, evals

## Running-app checks

None: no UI, widget or extension target.

## Self-review

Coverage: the Design maps to T1. Placeholders: none. One task, no edges, no shared files. Measurable fields set. Limits: one task, near 7k characters.
