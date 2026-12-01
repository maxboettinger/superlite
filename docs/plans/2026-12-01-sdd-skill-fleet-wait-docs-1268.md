# B384: SDD skill text names the multi-run fleet wait, `fleet brief check` and `stamp: none` at Freeze (#1268)

**Goal:** skills/subagent-driven-development/fleet.md and SKILL.md describe the current behaviour: `fleet wait --plan A --plan B` waits on several runs (#1251), `sl fleet brief check FILE` sits beside the #1015 brief rule (#1250), and Freeze says a `stamp: none (<why>)` line owes no run (#1246).
**Architecture:** skill text only, plus pinned doc tests; no script changes.
**Tech stack:** Markdown, Python 3 pytest via `sl run_tests`.
**Spec:** issue #1268 (Expected: "Both files describe the current behaviour." Suggested fix: "Replace the fleet.md:38 sentence with the multi-run form, and add a `fleet brief check` clause beside the #1015 rule at fleet.md:22. In SKILL.md, add \"(`stamp: none (...)`: no run)\". SKILL.md is at 13497 of its 13500-character cap (B382), so the addition needs a matching cut or a cap raise. Update the pinned doc tests.")
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/SKILL.md, skills/subagent-driven-development/fleet.md, tests/scripts/test_docs_b376_fleet.py, tests/scripts/test_lead_brief_texts_1245_1246.py
- The SDD SKILL.md size cap stays 13500 characters (SDD_CAP in tests/scripts/test_orchestrator.py, the only test that holds it); after the edit `len(SKILL.md) <= 13500`.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b384-sdd-skill-fleet-wait-docs/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Ruling: the Freeze addition is paid for by a trim of wording no test pins, not a cap raise: B208 and B361 chose trims, and a raise would move SDD_CAP plus the literal caps in docs tests outside this batch's files (lead's ruling).
Ruling: the new pins go into this batch's two test files: the fleet.md sentences into test_docs_b376_fleet.py (B376's doc pins), the Freeze clause into test_lead_brief_texts_1245_1246.py (B380's #1246 pins); neither re-checks the SKILL.md size, since test_orchestrator holds the one cap (lead's ruling).
LAYERS: unit, headless, evals

## Main diagram

```mermaid
flowchart LR
  I1251["#1251 multi-run fleet wait"] --> F38["fleet.md Waiting and acting"]
  I1250["#1250 fleet brief check"] --> F22["fleet.md Other roles"]
  I1246["#1246 stamp none"] --> SK["SKILL.md Freeze"]
  F38 --> P1["test_docs_b376_fleet.py"]
  F22 --> P1
  SK --> P2["test_lead_brief_texts_1245_1246.py"]
```

## File structure

- skills/subagent-driven-development/fleet.md: two sentences (Other roles, Waiting and acting).
- skills/subagent-driven-development/SKILL.md: the Freeze clause and a trim of equal or larger size.
- tests/scripts/test_docs_b376_fleet.py: pins of the two fleet.md sentences.
- tests/scripts/test_lead_brief_texts_1245_1246.py: pin of the Freeze clause.

## Task graph

```mermaid
flowchart LR
  T1[skill docs and pins]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 skill docs and pins :t1, 0, 269s
```

critical path: T1 (4.5 min) · peak width 1 · predicted build 4.5 min · predicted total ≈ 15.0 min

## Skill docs

### T1 skill docs and pins · Complexity 2 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/SKILL.md, skills/subagent-driven-development/fleet.md, tests/scripts/test_docs_b376_fleet.py, tests/scripts/test_lead_brief_texts_1245_1246.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 30 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** `test_skill_fleet_wait_several_runs`: fleet.md no longer says "One wait covers one run's state dir" and names the multi-run form; `test_skill_fleet_brief_check_beside_1015`: the brief check clause follows "(#1015, #1024)" on the same line; `test_sdd_freeze_names_stamp_none`: the Freeze clause is in SKILL.md
**Test code (verbatim):** append to tests/scripts/test_docs_b376_fleet.py:
```python
def _skill_fleet():
    return (ROOT / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")


def test_skill_fleet_wait_several_runs():
    text = _skill_fleet()
    assert "One wait covers one run's state dir" not in text
    assert ("`fleet wait --plan A --plan B` waits on several runs in one call, and each line a run prints "
            "starts `<run folder>: `") in text
    assert "worker ids with several runs exit 2, #1251)" in text


def test_skill_fleet_brief_check_beside_1015():
    line = next(x for x in _skill_fleet().splitlines() if "(#1015, #1024)" in x)
    assert '`"$SL" fleet brief check FILE [--role R] [--label L] --plan $PLAN`' in line
    assert "`brief ok: <file> (role R)`" in line and "writes nothing (#1250)" in line
    assert line.index("(#1015, #1024)") < line.index("fleet brief check")
```
append to tests/scripts/test_lead_brief_texts_1245_1246.py:
```python
def test_sdd_freeze_names_stamp_none():
    skill = (SCRIPTS.parent / "SKILL.md").read_text(encoding="utf-8")
    assert "run its `stamp:` line next (`stamp: none (...)`: no run), commit nothing after" in skill
```
**Steps:** 1 append the three tests, 2 run them: FAIL, 3 edit the docs, 4 run them and every test that names SKILL.md or fleet.md: PASS
**Notes:** exact texts.
- fleet.md "Other roles": after the sentence that ends `name the copy (#1015, #1024).` insert ``"$SL" fleet brief check FILE [--role R] [--label L] --plan $PLAN` runs the same checks without a spawn: it prints every refusal line (exit 2) or `brief ok: <file> (role R)` (exit 0) and writes nothing (#1250).`` (one space before, same line).
- fleet.md "Waiting and acting": replace the sentence `One wait covers one run's state dir: it waits for the busy workers of the `fleet.json` that `--plan` resolves, so a lead's workers and main's are waited for apart.` with ``One `--plan` waits for the busy workers of the `fleet.json` it resolves, so a lead's workers and main's are waited for apart; `fleet wait --plan A --plan B` waits on several runs in one call, and each line a run prints starts `<run folder>: ` (BUSY and TIMEOUT name `<run folder>:Wn`; worker ids with several runs exit 2, #1251).``
- SKILL.md Freeze: `run its `stamp:` line next, commit nothing after` becomes `run its `stamp:` line next (`stamp: none (...)`: no run), commit nothing after` (30 characters more). Cut at least as many characters elsewhere in SKILL.md from wording no test pins: before each cut, `grep -rF '<the cut text>' tests/` must find nothing, and keep every rule. Report the cut text and the new `wc -c` (at most 13500).
- Run `<abs sl> run_tests --fast tests/scripts/test_docs_b376_fleet.py tests/scripts/test_lead_brief_texts_1245_1246.py tests/scripts/test_orchestrator.py tests/scripts/test_doc_contract.py --task T1 --background`, then its `wait:` line; then `--affected` for the two docs to catch other pins.

## Review Focus

Docs-only package, no runnable entry (probe-plan: skill text): categories contract (the sentences match #1250, #1251 and #1246 behaviour as B376 and B380 ruled them) and limits (SKILL.md at most 13500 characters, no pinned phrase lost).

## Self-review

Coverage: all three items of #1268 map to T1. No placeholders. No Consumes or Produces. One task, no edges. Fields filled. Plan near 7k characters.
