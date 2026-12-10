# B522: brainstorming SKILL.md gets headroom under its 10000-character cap (#1613)

**Goal:** skills/brainstorming/SKILL.md drops from 10000 to 9516 characters by cutting passages that the file, or a file it sends the agent to, already states, and the cap check's failure message names where overflow text goes.
**Architecture:** one doc edit and one test change. T1 cut five passages; T2 applies the AI plan pass: it restores the intro's orchestrator-first and stop lines and the AI section's Graphify and build sentences, cuts the Red flags row step 1 already states, moves the cap check into `check_cap` with a test of its real failure message, and drops T1's wording-pin test.
**Tech stack:** Markdown docs, pytest via `sl run_tests`.
**Spec:** issue #1613 ("Any added sentence fails 5 unit tests (test_skill_under_cap and four text pins), so an edit needs a word-count trim of unrelated text. Expected: headroom, or a named place (a reference file) for overflow text.")
**Detail:** tests
**Wave0:** none
**Coverage:** off (one doc trim, no new behaviour)

## Global constraints

- Files this batch may touch: skills/brainstorming/SKILL.md, tests/scripts/test_coverage_docs.py (listed only by the planned B542), and the new tests/regression/test_brainstorming_cap_headroom_1613.py. Never edit any other file.
- The cap stays 10000 (`len(text)` in tests/scripts/test_coverage_docs.py; Max's B208 decision: trim, not a new cap). After T1 the file is 9240 characters. Every phrase a test pins stays verbatim.
- Standing note from main: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b522-brainstorming-skill-cap-headroom/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

Understanding: the file sits at 10000 of 10000 characters (`len`), so any new rule fails test_brainstorming_points_at_the_pass. The issue wants room, or a named file for overflow text.

Ruling: trim, keep the 10000 cap (Max's B208 decision: trim, not a new cap); cut 760 characters, only passages whose rule another place the agent reads already states (evidence per cut in the regression test) (lead's ruling). (superseded)
Ruling: the overflow place is named in the cap assertion's failure message in tests/scripts/test_coverage_docs.py, the line an editor hits at the cap: cut text stated twice, or move one branch's detail into the file that branch already reads (coverage.md, ../writing-plans/review-plan.md, ../subagent-driven-development/orchestrator.md); no new reference file, since B148 found that runs skip a file the skill only points to (lead's ruling). (superseded)
Ruling: the Red flags rows stay: they counter the rationalizations the evals measure (one batch, approval gate, unattended), and the 760 characters cover several sentences (lead's ruling). (superseded)
Ruling: the new regression test pins short phrases in the other files the cut rules now rely on, so a later edit that drops a rule's home fails loudly; no headroom floor, since a floor would refuse the next sentence again (lead's ruling). (superseded)
Ruling: trim, keep the 10000 cap (Max's B208 decision: trim, not a new cap); cut 484 characters, only passages whose rule the file or a file the same path reads already states: the intro's per-orchestrator summary (step 2, Architectural step 3), "and restate your understanding in the design" (step 3), the machine plan clause (review-plan.md steps 4-5), the AI section's first sentence (Architectural steps 1 and 3) and the Red flags row "Too simple to need a design" (step 1) (lead's ruling).
Ruling: plan pass (astra, sol): the intro keeps "Who orchestrates is chosen first" and the stop line, since the bounded human path never loads SDD's stop conditions and the trivial exit comes before step 2; the AI section keeps its Graphify and build sentences, since Architectural step 3's install question has no AI counterpart and step 4 dispatches only on approval (lead's ruling).
Ruling: the overflow message names coverage.md and ../writing-plans/review-plan.md only (orchestrator.md is a maintainer reference no branch is told to read), and a test checks the cap check's real AssertionError; T1's regression test goes, since its wording pins recreate the friction #1613 names (lead's ruling).
LAYERS: unit, headless, evals

## Main diagram

```mermaid
flowchart LR
  B["brainstorming SKILL.md, 9516 chars"] -->|"orchestrator choice, AI asks"| S2["its step 2"]
  B -->|"machine plan"| RP["writing-plans review-plan.md"]
  C["test_coverage_docs.py check_cap 10000"] -->|"failure message"| O["overflow: coverage.md, review-plan.md"]
```

## File structure

- skills/brainstorming/SKILL.md: five passages cut (T1); two restored, one Red flags row cut (T2).
- tests/scripts/test_coverage_docs.py: the cap assertion gains the overflow message (T1); `check_cap` and a test of its failure message (T2).
- tests/regression/test_brainstorming_cap_headroom_1613.py: added (T1), deleted (T2).

## Task graph

```mermaid
flowchart LR
  T1[brainstorming cap headroom]
  T2[plan pass fixes]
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
  T1 brainstorming cap headroom :t1, 0, 747s
  T2 plan pass fixes :t2, 747, 745s
```

critical path: T1 → T2 (24.9 min) · peak width 1 · predicted build 24.9 min · predicted total ≈ 49.2 min

## Docs

**Probe entry:** none (docs only; the regression test reads the files).

### T1 brainstorming cap headroom · Complexity 1 · Est. context 30k
**Owns:** skills/brainstorming/SKILL.md, tests/scripts/test_coverage_docs.py, tests/regression/test_brainstorming_cap_headroom_1613.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 2 min (1 component, about 50 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** regression: the five passages are gone, each rule they stated still has its home, the file is 9240 characters, the cap failure message names the three overflow files and each exists
**Test code (verbatim):** tests/regression/test_brainstorming_cap_headroom_1613.py
```python
"""#1613: brainstorming SKILL.md had no room under its 10000-character cap; passages stated twice are cut, their rules keep a home."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "skills" / "brainstorming"
BRAIN = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
SDD = (ROOT / "skills" / "subagent-driven-development" / "SKILL.md").read_text(encoding="utf-8")
REVIEW = (ROOT / "skills" / "writing-plans" / "review-plan.md").read_text(encoding="utf-8")
GATE = (ROOT / "skills" / "subagent-driven-development" / "scripts" / "graphify_gate.py").read_text(encoding="utf-8")
CAP_TEST = (ROOT / "tests" / "scripts" / "test_coverage_docs.py").read_text(encoding="utf-8")
CUT = (
    "Who orchestrates is chosen first",
    "and restate your understanding in the design",
    "task-graph format for the orchestrator, never shown for approval",
    "there is no review plan and no approval; questions follow step 2",
    "Install Graphify only if `SUPERLITE_ALLOW_INSTALL=graphify` is set.",
    "(architectural: the doc and all later work go in that worktree, step 4)",
)
OVERFLOW = ("coverage.md", "../writing-plans/review-plan.md", "../subagent-driven-development/orchestrator.md")


def test_passages_stated_twice_are_cut():
    for passage in CUT:
        assert passage not in BRAIN, passage


def test_cut_rules_keep_their_home():
    step2 = BRAIN.split("## 2. Explore and ask, once")[1].split("## 3. Design")[0]
    assert "`sl orchestrator set human|ai`" in step2
    assert "After the first dispatch the AI orchestrator does not ask." in step2
    assert "Write your understanding (user's words apart from your assumptions)" in BRAIN
    assert "destructive" in SDD and "(merge, push, publish)" in SDD
    assert "machine plan" in REVIEW and "from the approved review plan" in REVIEW
    assert "SUPERLITE_ALLOW_INSTALL" in GATE and "`needs_install` and `allowed`" in SDD
    ai = BRAIN.split("## AI orchestrator")[1].split("## Red flags")[0]
    assert "Unattended (" in ai and "skip step 2's questions." in ai
    assert "Then build as step 4 says, `sl worktree ensure <topic>` first." in ai
    arch = BRAIN.split("**Architectural:**")[1].split("## AI orchestrator")[0]
    assert "never into the shared main checkout" in arch
    assert "invoke `superlite:subagent-driven-development` once" in arch
    assert "write the machine plan from it with `superlite:writing-plans`." in arch


def test_cap_failure_names_the_overflow_files():
    assert "len(BRAINSTORM) <= 10000, OVERFLOW" in CAP_TEST
    for name in OVERFLOW:
        assert name in CAP_TEST, name
        assert (SKILL_DIR / name).resolve().is_file(), name
```
**Steps:** 1 write the test file verbatim, 2 run: FAIL (`sl run_tests --fast tests/regression/test_brainstorming_cap_headroom_1613.py --task T1`; all three tests fail), 3 make the edits in Notes, 4 run: PASS, then `sl run_tests --fast tests/scripts/test_coverage_docs.py tests/scripts/test_isolation_wording.py tests/scripts/test_orchestrator.py tests/scripts/test_orchestrator_once_486.py tests/scripts/test_question_cap_skill_849.py tests/scripts/test_docs_941_brainstorming.py tests/scripts/test_docs_design_checks_1514.py tests/scripts/test_coverage_reference.py tests/scripts/test_fleet_hint_wording.py tests/scripts/test_docs_inline_review_1386.py tests/scripts/test_docs_packet_b505.py tests/scripts/test_upstream_text_841.py tests/regression/test_plain_text_batch_cap.py tests/regression/test_brainstorming_bounded_approval_1510.py tests/regression/test_fleet_helper_dispatch_1325.py --task T1`: PASS.
**Notes:** exact edits, nothing else in these files changes; each old text occurs once.
- skills/brainstorming/SKILL.md line 8: delete the three sentences ` Who orchestrates is chosen first: a human orchestrator approves the plan once, before it runs; an AI orchestrator asks only major decisions and important uncertainties, once, while planning. After that only destructive, outward-facing (push, merge, publish) or security-sensitive actions stop you.` (with their leading space); the line then ends `before picking an approach.`
- skills/brainstorming/SKILL.md step 2: `Nothing missing: ask nothing and restate your understanding in the design.` becomes `Nothing missing: ask nothing.`
- skills/brainstorming/SKILL.md Architectural step 3: `write the machine plan from it with `superlite:writing-plans`: task-graph format for the orchestrator, never shown for approval, adding or changing nothing the human approved.` becomes `write the machine plan from it with `superlite:writing-plans`.`
- skills/brainstorming/SKILL.md `## AI orchestrator`, first paragraph: `With an AI orchestrator there is no review plan and no approval; questions follow step 2. Unattended (the user says they are away, "decide yourself", the prompt pre-approves design and plan, or a headless run): skip the questions too.` becomes `Unattended (the user says they are away, "decide yourself", the prompt pre-approves design and plan, or a headless run): skip step 2's questions.`
- skills/brainstorming/SKILL.md `## AI orchestrator`, the paragraph after the Ruling line: `Install Graphify only if `SUPERLITE_ALLOW_INSTALL=graphify` is set. Then build (bounded: `sl worktree ensure <topic>` first, work in the folder it prints) or invoke `superlite:subagent-driven-development` (architectural: the doc and all later work go in that worktree, step 4).` becomes `Then build as step 4 says, `sl worktree ensure <topic>` first.`
- tests/scripts/test_coverage_docs.py: after the `REVIEW = ...` line insert one blank line and `OVERFLOW = ("brainstorming SKILL.md is over its 10000-character cap: cut a passage the file, or a file it sends the agent to, "` / `            "already states, or move detail one branch needs into the file that branch reads: coverage.md (coverage pass), "` / `            "../writing-plans/review-plan.md (human review plan), ../subagent-driven-development/orchestrator.md (orchestrator choice) (#1613)")` (three source lines, one string); then `assert len(BRAINSTORM) <= 10000  # 9,500 before #626 listed the 14 coverage categories inline` becomes `assert len(BRAINSTORM) <= 10000, OVERFLOW  # 9,500 before #626 listed the 14 coverage categories inline; 9,240 after #1613`.
- Check `python3 -c "import pathlib; print(len(pathlib.Path('skills/brainstorming/SKILL.md').read_text(encoding='utf-8')))"` prints 9240.

### T2 plan pass fixes · Complexity 1 · Est. context 30k
**Owns:** skills/brainstorming/SKILL.md, tests/scripts/test_coverage_docs.py, tests/regression/test_brainstorming_cap_headroom_1613.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 2 min (1 component, about 40 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** regression: the cap check's real failure message names coverage.md and ../writing-plans/review-plan.md and both exist; the intro keeps the orchestrator-first and stop lines; the AI section keeps its Graphify and build sentences; the file is 9516 characters; no test pins deleted wording
**Test code (verbatim):** tests/scripts/test_coverage_docs.py, inserted directly after `test_brainstorming_points_at_the_pass` (two blank lines before and after)
```python
def test_cap_failure_names_the_overflow_files_1613():
    with pytest.raises(AssertionError) as err:
        check_cap(BRAINSTORM + "x" * (CAP + 1 - len(BRAINSTORM)))
    for name in ("coverage.md", "../writing-plans/review-plan.md"):
        assert name in str(err.value), name
        assert (ROOT / "skills" / "brainstorming" / name).resolve().is_file(), name
```
**Steps:** 1 add `import pytest` after `import re` in tests/scripts/test_coverage_docs.py and insert the test above, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_coverage_docs.py --task T2`; the new test fails, `check_cap` and `CAP` are not defined), 3 make the edits in Notes, 4 run: PASS, then `sl run_tests --fast tests/scripts/test_coverage_docs.py tests/scripts/test_isolation_wording.py tests/scripts/test_orchestrator.py tests/scripts/test_orchestrator_once_486.py tests/scripts/test_question_cap_skill_849.py tests/scripts/test_docs_941_brainstorming.py tests/scripts/test_docs_design_checks_1514.py tests/scripts/test_coverage_reference.py tests/scripts/test_fleet_hint_wording.py tests/scripts/test_docs_inline_review_1386.py tests/scripts/test_docs_packet_b505.py tests/scripts/test_upstream_text_841.py tests/regression/test_plain_text_batch_cap.py tests/regression/test_brainstorming_bounded_approval_1510.py tests/regression/test_fleet_helper_dispatch_1325.py --task T2`: PASS.
**Notes:** exact edits, nothing else in these files changes; each old text occurs once.
- skills/brainstorming/SKILL.md line 8: the line's end `before picking an approach.` becomes `before picking an approach. Who orchestrates is chosen first; after planning only destructive, outward-facing (push, merge, publish) or security-sensitive actions stop you.`
- skills/brainstorming/SKILL.md `## AI orchestrator`: `Then build as step 4 says, `sl worktree ensure <topic>` first.` becomes `Install Graphify only if `SUPERLITE_ALLOW_INSTALL=graphify` is set. Then build (bounded: `sl worktree ensure <topic>` first, work in the folder it prints) or invoke `superlite:subagent-driven-development` (architectural: the doc and all later work go in that worktree, step 4).`
- skills/brainstorming/SKILL.md `## Red flags`: delete the whole row `| "Too simple to need a design" | Trivial is exempt. Bounded gets a short design. |` with its newline.
- tests/scripts/test_coverage_docs.py: replace the three-line `OVERFLOW = (...)` assignment with these lines (one blank line between the OVERFLOW assignment and `def check_cap`; two blank lines after `check_cap`):
  `CAP = 10000`
  `OVERFLOW = ("brainstorming SKILL.md is over its 10000-character cap: cut a passage the file, or a file it sends the agent to, "`
  `            "already states, or move detail one branch needs into the file that branch reads: coverage.md (coverage pass) "`
  `            "or ../writing-plans/review-plan.md (human review plan) (#1613)")`
  `def check_cap(text):`
  `    assert len(text) <= CAP, OVERFLOW`
- tests/scripts/test_coverage_docs.py: `    assert len(BRAINSTORM) <= 10000, OVERFLOW  # 9,500 before #626 listed the 14 coverage categories inline; 9,240 after #1613` becomes `    check_cap(BRAINSTORM)  # 9,500 before #626 listed the 14 coverage categories inline; 9,516 after #1613`
- Delete tests/regression/test_brainstorming_cap_headroom_1613.py (`git rm`).
- Check `python3 -c "import pathlib; print(len(pathlib.Path('skills/brainstorming/SKILL.md').read_text(encoding='utf-8')))"` prints 9516.

## Review Focus

- docs (no runnable entry): categories regression. Cases: T1's Review Focus.

## Self-review

Coverage: #1613's "headroom" is T1's cuts as T2 corrects them (484 characters); "a named place for overflow text" is `check_cap`'s OVERFLOW message, tested through its real AssertionError. No placeholders. No edges. Measurable fields set. Every cut keeps its rule: the regression test names each home.
