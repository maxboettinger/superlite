# B515: inline build docs: start mid-session, opinion command, review rounds, packet builder, red runs (#1568, #1595, #1604, #1616, #1622)

**Goal:** close five gaps in the text around a build's final review: when a bounded, inline or mid-session build runs `/superlite:start` (#1568), the opinion pass command in SDD Final review step 3 (#1595), what follows `CHANGES_REQUESTED` (#1604), the packet builder named for the final reviewer (#1616), and a red run for tests added after the final review (#1622).
**Architecture:** prose edits in four files, one task per file, each with a text-pin test; caps kept by cuts whose rule another file already states.
**Tech stack:** Markdown skills and agent files; Python 3 stdlib pytest pin tests via `sl run_tests`.
**Spec:** .superlite/spec-b515.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: agents/final-reviewer.md, skills/subagent-driven-development/SKILL.md, skills/using-superlite/SKILL.md, skills/verification-before-completion/SKILL.md, plus (no started batch holds them) tests/scripts/test_fleet_hint_wording.py and the four new test files named in the tasks.
- Pinned text: never reword a sentence a test pins unless the task says so. After the edit run every test that reads the file you changed: `grep -rl "<file name>" tests/` and pass those paths to `run_tests --fast`.
- Caps: skills/using-superlite/SKILL.md stays under 1500 characters (tests/scripts/test_sl_form.py) and skills/subagent-driven-development/SKILL.md at or under 13500 (SDD_CAP, tests/scripts/test_orchestrator.py). No new test asserts either cap (one test per cap, #487 ruling).
- agents/final-reviewer.md holds no `$SL` (tests/scripts/test_final_reviewer_brief_564.py); its frontmatter `description` stays a plain YAML scalar: no `: ` and no ` #` inside it.
- Standing note from main (binding):
    This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit.
    This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch.
    File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b515-inline-build-docs/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Rulings (lead's):
Ruling: using-superlite and SDD SKILL.md keep their caps (1500 and 13500); the room comes from cuts whose rule another file states (using-superlite: ", same batch" is in brainstorming step 2 and orchestrator.md, "loaded before the plan" in writing-plans SKILL.md line 9, "run `subagent-driven-development`" in its own `**2+ tasks:**` line; SDD: step 3's reply format is in agents/final-reviewer.md's output paragraph, step 4's `--claim F --ruling TEXT` in scheduling step 4 and fixing.md Outside Owns, the first Red flags row in SDD line 12 and Coordinator batching).
Ruling: [scope] #1616's packet command goes into the final-reviewer description and body, not into using-superlite: the agent list shows the description in every session at the moment a coordinator picks the reviewer, and using-superlite has no room left after #1568.
Ruling: after `CHANGES_REQUESTED` the fixed build gets another round, a fresh reviewer on a `--previous` packet (the whole diff again, each fix rechecked in section 0b, no opinion pass), until APPROVED, at most 3 rounds; round 3's findings are fixed without a fourth round and named in `Ruling:` lines (one rule for inline and planned builds, since SDD Final review serves both; pass 2 caught a defect in a fix in the issue's run).
Ruling: the round rule and the red-run rule live in verification-before-completion, which every build loads before it claims done; an inline build may never load SDD SKILL.md (#1616).
LAYERS: unit, headless, evals

## Main diagram

```mermaid
flowchart LR
  U["using-superlite: start for bounded, inline, mid-session (T3)"] --> B["brainstorming Bounded path"]
  B --> P["sl plan_tools packet (named in final-reviewer.md, T4)"]
  P --> R["final reviewer round 1 + opinion pass (SDD step 3, T1)"]
  R -- CHANGES_REQUESTED --> F["fixers"] --> V["verification-before-completion: next round, red runs (T2)"]
  V --> P
```

## File structure

- skills/subagent-driven-development/SKILL.md, tests/scripts/test_docs_final_review_opinion_1595.py: T1.
- skills/verification-before-completion/SKILL.md, tests/scripts/test_docs_after_final_review_1604.py: T2.
- skills/using-superlite/SKILL.md, tests/scripts/test_fleet_hint_wording.py, tests/regression/test_using_superlite_midsession_1568.py: T3.
- agents/final-reviewer.md, tests/scripts/test_final_reviewer_packet_builder_1616.py: T4.

## Task graph

```mermaid
flowchart LR
  T1[SDD final review steps]
  T2[after a final review]
  T3[start line]
  T4[packet builder named]
  T5[SDD round flags and inline plan]
  T6[round stop and red-run routing]
  T7[no fast path in a later round]
  %% taskgraph
  T1 --> T5
  T2 --> T6
  T4 --> T7
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 SDD final review steps :t1, 0, 834s
  T5 SDD round flags and inline plan :t5, 834, 830s
  section lane 2
  T3 start line :t3, 0, 834s
  section lane 3
  T2 after a final review :t2, 0, 831s
  T6 round stop and red-run routing :t6, 831, 829s
  section lane 4
  T4 packet builder named :t4, 0, 830s
  T7 no fast path in a later round :t7, 830, 828s
```

critical path: T1 → T5 (27.7 min) · peak width 4 · predicted build 27.7 min · predicted total ≈ 54.0 min

## Docs

### T1 SDD final review steps · Complexity 2 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/SKILL.md, tests/scripts/test_docs_final_review_opinion_1595.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 30 LOC, fast tests)
**Covers:** 2, 3
**Consumes:** none
**Produces:** none (doc text only)
**Review Focus:** SDD stays at or under 13500 characters; every SDD_PINNED phrase and every test that reads SDD SKILL.md stays green; `opinion pass (`fixing.md`)` stays on the `fleet spawn --role final-reviewer` line (tests/scripts/test_docs_opinion_tiers.py:41).
**Test code (verbatim):**
```python
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SDD = (ROOT / "skills" / "subagent-driven-development" / "SKILL.md").read_text(encoding="utf-8")
OPINION = "`\"$SL\" opinion run --stage review --plan $PLAN --round N --input <abs>/.superlite/review-packet.md --member sol`"


def final_review():
    return SDD.split("## Final review\n", 1)[1].split("\n## ", 1)[0]


def step(n):
    return next(l for l in final_review().splitlines() if l.startswith(f"{n}. "))


def test_step3_names_the_opinion_run_command_1595():
    line = step(3)
    assert "Round 1 and `--full` start the opinion pass (`fixing.md`) with it, in the background: " + OPINION + "." in line
    assert "Plus opinion pass" not in line


def test_step2_packet_names_round_flags_1595():
    assert "round 1 adds `--full-diff`, later rounds `--previous <rounds.md>`" in step(2)


def test_step4_points_to_the_round_rule_1604():
    assert "and one more `run_tests --background`; next round: `verification-before-completion`." in step(4)


def test_diagram_loops_fixers_back_to_the_full_run_1604():
    assert "  V -- yes --> FX[fixers] --> ST\n" in final_review()
    assert "ST2[" not in SDD
```
**Steps:** 1 write the test, 2 run: FAIL, 3 make the five exact replacements in Notes, 4 run the new test and every test that reads SDD SKILL.md: PASS, 5 print `len()` of the file (at most 13500).
**Notes:** make exactly these five replacements (old text, then new text, each once in the file):
1. Step 2: `no `--plan`; later rounds add `--previous <rounds.md>`)` becomes `no `--plan`; round 1 adds `--full-diff`, later rounds `--previous <rounds.md>`)`.
2. Step 3: `Plus opinion pass (`fixing.md`). The tree stays frozen. Reply: `Verdict: APPROVED`/`CHANGES_REQUESTED`, `file:line - problem - fix - tier N` lines. ` becomes `Round 1 and `--full` start the opinion pass (`fixing.md`) with it, in the background: `"$SL" opinion run --stage review --plan $PLAN --round N --input <abs>/.superlite/review-packet.md --member sol`. The tree stays frozen. `.
3. Step 4: ` (`--claim F --ruling TEXT` outside Owns) and one more `run_tests --background`.` becomes ` and one more `run_tests --background`; next round: `verification-before-completion`.`.
4. Red flags: delete the whole row `| Editing code, raw `pytest`, or a foreground suite | Fixer agent; `run_tests --background` |` and its newline.
5. Final review diagram: `  V -- yes --> FX[fixers] --> ST2[run_tests --background]` becomes `  V -- yes --> FX[fixers] --> ST`.
The lead measured the result at 13484 characters. A pin test that fails on a cut: report it, do not reword other sentences.

### T2 after a final review · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/verification-before-completion/SKILL.md, tests/scripts/test_docs_after_final_review_1604.py
**Components:** 1
**LOC owned:** 35
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 35 LOC, fast tests)
**Covers:** 3, 5
**Consumes:** none
**Produces:** none (doc text only)
**Review Focus:** `## Acceptable evidence` keeps "real container" and "real data state" (tests/scripts/test_tdd_wording.py); the new section sits between `## Requirements and delegated work` and `## Red flags: stop and verify first`.
**Test code (verbatim):**
```python
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VBC = (ROOT / "skills" / "verification-before-completion" / "SKILL.md").read_text(encoding="utf-8")


def section(title):
    return VBC.split(f"## {title}\n", 1)[1].split("\n## ", 1)[0]


def test_after_final_review_rounds_1604():
    s = section("After a final review")
    for phrase in (
        "`Verdict: CHANGES_REQUESTED`",
        "`--previous <rounds.md>`",
        "no `--full-diff`",
        "section 0b",
        "Stop at `Verdict: APPROVED`, or after round 3.",
        "without a fourth round",
        "one `Ruling:` line per such fix",
    ):
        assert phrase in s, phrase


def test_tests_added_after_review_need_a_red_run_1622():
    s = section("After a final review")
    assert "A test added or changed after the final review needs a red run before you claim done" in s
    assert "a fixer's `- red:` line" in s
    assert "list it as open" in s


def test_bug_fix_evidence_names_the_red_run_1622():
    line = "plus its regression test and the summary line of a run that saw that test fail."
    assert line in section("Acceptable evidence")


def test_section_order_1604():
    assert VBC.index("## Requirements and delegated work") < VBC.index("## After a final review") < VBC.index("## Red flags")
```
**Steps:** 1 write the test, 2 run: FAIL, 3 make the two edits in Notes, 4 run the new test and tests/scripts/test_tdd_wording.py: PASS.
**Notes:** two edits, text copied exactly.
1. In `## Acceptable evidence`, the line `- For a bug fix: the original reproduction now passing, plus its regression test.` becomes `- For a bug fix: the original reproduction now passing, plus its regression test and the summary line of a run that saw that test fail.`
2. Insert this section, with one blank line before and after, right before the line `## Red flags: stop and verify first`:

    ## After a final review

    An inline build and a planned run follow the same rounds. `sl` is `<skill-dir>/../subagent-driven-development/scripts/sl`.

    - `Verdict: CHANGES_REQUESTED`: send every finding to fixers (`../subagent-driven-development/fixing.md`). Then a fresh final reviewer reviews the next round. Rebuild its packet as round 1 did (`../subagent-driven-development/SKILL.md`, Final review 2), with `--previous <rounds.md>` from `sl findings rounds --plan <PLAN> --out <rounds.md>` (inline: `--plan .superlite`) and no `--full-diff`. That reviewer reads the whole diff again and rechecks each earlier finding against its fix (section 0b). Only round 1 and a `Full review` run the opinion pass.
    - Stop at `Verdict: APPROVED`, or after round 3. Fix round 3's findings without a fourth round, and write one `Ruling:` line per such fix that says no reviewer saw it.
    - A test added or changed after the final review needs a red run before you claim done: a fixer's `- red:` line, or your own run with the fix taken out, then put back. Name that run's summary line. A test never seen failing proves nothing: list it as open. A doc-only fix (no code a test runs) needs no test.

(The four-space indent above only marks the block in this plan: the file gets it without the indent.)

### T3 start line · Complexity 2 (O-1) · Est. context 40k
**Owns:** skills/using-superlite/SKILL.md, tests/scripts/test_fleet_hint_wording.py, tests/regression/test_using_superlite_midsession_1568.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 30 LOC, fast tests)
**Covers:** 1
**Consumes:** none
**Produces:** none (doc text only)
**Review Focus:** using-superlite under 1500 characters; its first line unchanged (tests/regression/test_using_superlite_start_first_1034.py); every other pin of the file stays (grep tests/ for "using-superlite"); the three cut phrases each stay stated in the file named in Notes.
**Test code (verbatim):**
```python
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
USING = (ROOT / "skills" / "using-superlite" / "SKILL.md").read_text(encoding="utf-8")
FIRST = "No mode, non-trivial build: `/superlite:start` before any tool.\n"
MID = "Bounded, inline too; a session turning into one: before its first edit.\n"


def test_start_line_covers_bounded_inline_and_mid_session_1568():
    assert FIRST + MID in USING


def test_cut_rules_live_in_their_files_1568():
    assert "**Orchestrator**: human (approves plan first) or AI" in USING
    assert "**2+ tasks: `subagent-driven-development`,** inline only if small (one task, few files; say so)." in USING
    wp = (ROOT / "skills" / "writing-plans" / "SKILL.md").read_text(encoding="utf-8")
    assert "Any build with 2+ tasks runs through `superlite:subagent-driven-development`: load it before writing the plan." in wp
    orch = (ROOT / "skills" / "subagent-driven-development" / "orchestrator.md").read_text(encoding="utf-8")
    assert "in the same `AskUserQuestion` call as brainstorming's other open questions" in orch
```
**Steps:** 1 write the test, 2 run: FAIL, 3 make the four replacements and the test_fleet_hint_wording.py edit in Notes, 4 run the new test and every test that reads using-superlite: PASS, 5 print `len()` of the file (under 1500).
**Notes:** in skills/using-superlite/SKILL.md, each old text once:
1. `No mode, non-trivial build: `/superlite:start` before any tool.\n` becomes that same line followed by the new line `Bounded, inline too; a session turning into one: before its first edit.\n` (no blank line between them).
2. `**Orchestrator**, same batch: ` becomes `**Orchestrator**: `.
3. `, run `subagent-driven-development`` (in the `**Skills**` line) is deleted.
4. `** loaded before the plan; inline` becomes `** inline`.
The lead measured the result at 1496 characters. In tests/scripts/test_fleet_hint_wording.py OLD_RULES: delete the entry `"run `subagent-driven-development`"`, and change `"**2+ tasks: `subagent-driven-development`,** loaded before the plan"` to `"**2+ tasks: `subagent-driven-development`,**"`; in `test_moved_rules_live_in_their_files` add `assert "load it before writing the plan" in (ROOT / "skills" / "writing-plans" / "SKILL.md").read_text(encoding="utf-8")`. Any other test that pins a cut phrase in using-superlite: report it, do not change it.

### T4 packet builder named · Complexity 1 (O-1) · Est. context 30k
**Owns:** agents/final-reviewer.md, tests/scripts/test_final_reviewer_packet_builder_1616.py
**Components:** 1
**LOC owned:** 25
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 25 LOC, fast tests)
**Covers:** 4
**Consumes:** none
**Produces:** none (doc text only)
**Review Focus:** every test that reads agents/final-reviewer.md stays green; the description has no `: ` and no ` #`; no `$SL` in the file.
**Test code (verbatim):**
```python
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENT = (ROOT / "agents" / "final-reviewer.md").read_text(encoding="utf-8")
INLINE = "`sl plan_tools packet --inline --spec <spec.md> --base <start-sha>`"


def description():
    head = AGENT.split("---\n", 2)[1]
    line = next(l for l in head.splitlines() if l.startswith("description: "))
    return line[len("description: "):]


def test_description_names_the_packet_builder_1616():
    d = description()
    assert "Reviews from .superlite/review-packet.md, written by `sl plan_tools packet` (an inline build runs " + INLINE + ")," in d
    assert ": " not in d and " #" not in d


def test_body_names_the_packet_builder_1616():
    body = AGENT.split("---\n", 2)[2]
    assert "`sl plan_tools packet` writes `.superlite/review-packet.md`; an inline build runs " + INLINE + "." in body
    assert "$SL" not in AGENT
```
**Steps:** 1 write the test, 2 run: FAIL, 3 make the two edits in Notes, 4 run the new test and every test that reads agents/final-reviewer.md (`grep -rl "final-reviewer.md" tests/`): PASS.
**Notes:** two edits, text copied exactly.
1. The frontmatter line `description: Fresh one-turn final reviewer. Reviews from .superlite/review-packet.md plus the files its brief names (Read only) and returns a verdict plus tiered findings. Findings only; never fixes.` becomes `description: Fresh one-turn final reviewer. Reviews from .superlite/review-packet.md, written by `sl plan_tools packet` (an inline build runs `sl plan_tools packet --inline --spec <spec.md> --base <start-sha>`), plus the files its brief names (Read only) and returns a verdict plus tiered findings. Findings only; never fixes.`
2. In the body, the paragraph that starts `Read `.superlite/review-packet.md` whole` gets this new first sentence before it, on the same line, followed by one space: `` `sl plan_tools packet` writes `.superlite/review-packet.md`; an inline build runs `sl plan_tools packet --inline --spec <spec.md> --base <start-sha>`. ``

## Plan-pass fixes

Accepted findings of the AI plan pass (`.superlite/opinions/plan-1.json`) on dispatched tasks; each is a follow-up task on the committed text.

### T5 SDD round flags and inline plan · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/SKILL.md, tests/scripts/test_docs_final_review_opinion_1595.py
**Components:** 1
**LOC owned:** 15
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 15 LOC, fast tests)
**Covers:** 2, 3
**Consumes:** none
**Produces:** none (doc text only)
**Review Focus:** plan-1-astra-2 and plan-1-sol-3 (a later `Full review` needs `--full-diff`), plan-1-astra-5 and plan-1-sol-7 (inline `--plan .superlite`), plan-1-astra-7 (the diagram loop shows the round cap); SDD at or under 13500; every SDD pin stays.
**Test code (verbatim):** in tests/scripts/test_docs_final_review_opinion_1595.py, replace `test_step2_packet_names_round_flags_1595` and `test_diagram_loops_fixers_back_to_the_full_run_1604` with these, and add the third test:
```python
def test_step2_packet_names_round_flags_1595():
    assert "round 1 and `--full` add `--full-diff`, later rounds `--previous <rounds.md>`" in step(2)


def test_diagram_loops_fixers_back_to_the_full_run_1604():
    assert "  V -- yes --> FX[fixers] -- up to round 3 --> ST\n" in final_review()
    assert "ST2[" not in SDD


def test_plan_names_the_run_folder_without_a_plan_1595():
    assert "`PLAN` = the plan file (no plan: `.superlite`); pass `--plan $PLAN` everywhere." in SDD
```
**Steps:** 1 edit the tests, 2 run: FAIL, 3 make the four replacements in Notes, 4 run the test file and every test that reads SDD SKILL.md: PASS, 5 print `len()` of the file (at most 13500).
**Notes:** in skills/subagent-driven-development/SKILL.md, each old text once:
1. `` `PLAN` = the plan file; pass `--plan $PLAN` everywhere. Exit 3: no Python.`` becomes `` `PLAN` = the plan file (no plan: `.superlite`); pass `--plan $PLAN` everywhere.`` (scripts/sl prints `sl: no working Python 3.10+ found ...` itself before its exit 3).
2. `` `"$SL" build_prime --plan $PLAN` prints `hash size`, writes `.superlite/prime.md`.`` becomes `` `"$SL" build_prime --plan $PLAN` writes `.superlite/prime.md`.``
3. `round 1 adds `--full-diff`, later rounds `--previous <rounds.md>`` becomes `round 1 and `--full` add `--full-diff`, later rounds `--previous <rounds.md>``.
4. `  V -- yes --> FX[fixers] --> ST` becomes `  V -- yes --> FX[fixers] -- up to round 3 --> ST`.
The lead measured the result at 13498 characters.

### T6 round stop and red-run routing · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/verification-before-completion/SKILL.md, tests/scripts/test_docs_after_final_review_1604.py
**Components:** 1
**LOC owned:** 20
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 20 LOC, fast tests)
**Covers:** 3, 5
**Consumes:** none
**Produces:** none (doc text only)
**Review Focus:** plan-1-astra-2 and plan-1-sol-3 (a later `Full review` adds `--full-diff`), plan-1-sol-4 (stop needs a plain APPROVED, a green suite and accepted opinion findings handled), plan-1-astra-8 (a coordinator sends a fix without a red run back to its fixer).
**Test code (verbatim):** in tests/scripts/test_docs_after_final_review_1604.py, replace `test_after_final_review_rounds_1604` and `test_tests_added_after_review_need_a_red_run_1622` with these:
```python
def test_after_final_review_rounds_1604():
    s = section("After a final review")
    for phrase in (
        "`Verdict: CHANGES_REQUESTED`",
        "`--previous <rounds.md>`",
        "Add `--full-diff` and run the opinion pass only for a `Full review`.",
        "section 0b",
        "Stop at a plain `Verdict: APPROVED` with a green suite and every accepted opinion finding fixed or ruled, or after round 3.",
        "without a fourth round",
        "one `Ruling:` line per such fix",
    ):
        assert phrase in s, phrase


def test_tests_added_after_review_need_a_red_run_1622():
    s = section("After a final review")
    assert "A test added or changed after the final review needs a red run before you claim done." in s
    assert "A fixer's report shows it in its `- red:` line; a fix without one goes back to its fixer for that run." in s
    assert "A fix you wrote yourself in an inline build: take the fix out, run the test red, then put the fix back." in s
    assert "list it as open" in s
```
**Steps:** 1 edit the tests, 2 run: FAIL, 3 replace the three bullets in Notes, 4 run the test file and tests/scripts/test_tdd_wording.py: PASS.
**Notes:** in `## After a final review`, replace the three bullets with these three, text copied exactly (the four-space indent only marks the block here):

    - `Verdict: CHANGES_REQUESTED`: send every finding to fixers (`../subagent-driven-development/fixing.md`). Then a fresh final reviewer reviews the next round. Rebuild its packet as round 1 did (`../subagent-driven-development/SKILL.md`, Final review 2), with `--previous <rounds.md>` from `sl findings rounds --plan <PLAN> --out <rounds.md>` (inline: `--plan .superlite`). Add `--full-diff` and run the opinion pass only for a `Full review`. That reviewer reads the whole diff again and rechecks each earlier finding against its fix (section 0b).
    - Stop at a plain `Verdict: APPROVED` with a green suite and every accepted opinion finding fixed or ruled, or after round 3. Fix round 3's findings without a fourth round, and write one `Ruling:` line per such fix that says no reviewer saw it.
    - A test added or changed after the final review needs a red run before you claim done. A fixer's report shows it in its `- red:` line; a fix without one goes back to its fixer for that run. A fix you wrote yourself in an inline build: take the fix out, run the test red, then put the fix back. Name that run's summary line. A test never seen failing proves nothing: list it as open. A doc-only fix (no code a test runs) needs no test.

### T7 no fast path in a later round · Complexity 1 (O-1) · Est. context 25k
**Owns:** agents/final-reviewer.md, tests/scripts/test_final_reviewer_packet_builder_1616.py
**Components:** 1
**LOC owned:** 10
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 10 LOC, fast tests)
**Covers:** 3
**Consumes:** none
**Produces:** none (doc text only)
**Review Focus:** plan-1-astra-3 and plan-1-sol-1 (a green later-round packet may say FAST PATH; the 0b recheck must still run); "recheck every earlier finding against its fix" and "0b: N rechecked" stay once each in the file (tests/scripts/test_docs_941_review.py).
**Test code (verbatim):** append to tests/scripts/test_final_reviewer_packet_builder_1616.py:
```python
def test_later_round_never_takes_the_fast_path_1604():
    fast = next(l for l in AGENT.splitlines() if l.startswith("- Fast path:"))
    assert fast.endswith("A packet with section 0b (a later round) never takes it either.")
```
**Steps:** 1 append the test, 2 run: FAIL, 3 make the edit in Notes, 4 run the test file and every test that reads agents/final-reviewer.md: PASS.
**Notes:** the line that starts `- Fast path:` ends `even when every other section is empty.`; append one space and `A packet with section 0b (a later round) never takes it either.` to that line.

## Review Focus

No runnable entry (doc text only): `**Probe entry:** none (doc text; each task has a pin test)`. Cases are in each task's Review Focus.

## Self-review

All five spec sections map to tasks (1: T3; 2: T1; 3: T1, T2; 4: T4; 5: T2). No two tasks share a file; no edges: T1 names T2's skill by name only.
