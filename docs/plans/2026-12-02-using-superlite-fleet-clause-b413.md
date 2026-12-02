# B413: using-superlite's Fleet clause says every role is a fleet worker (#1347)

**Goal:** the `Fleet:` clause of skills/using-superlite/SKILL.md says that with fleet on every superlite role runs as a fleet worker, and that an inline build starts no implementer, within the 1500-character cap.
**Architecture:** one clause of the session-start skill text plus the pin test that held the old wording; no script changes.
**Tech stack:** Markdown, Python 3 pytest via `sl run_tests`.
**Spec:** issue #1347 (Expected: "the clause says that with fleet on every superlite role runs as a fleet worker"; main's ruling: keep the 1500-character cap, make room by trimming other wording in the file).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/using-superlite/SKILL.md, plus tests/scripts/test_fleet_hint_wording.py (it pins the old clause) and tests/scripts/test_fleet_hooks.py (its normal-session check refused any "fleet worker" text, which the injected skill now holds); no started batch holds either. Never edit any file B412 holds.
- skills/using-superlite/SKILL.md stays under 1500 characters (`len(text) < 1500`: test_fleet_hint_wording.py, test_feedback.py, test_sl_form.py) and keeps every OLD_RULES phrase of test_fleet_hint_wording.py, line 6 of #1034 and "approved review plan".
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b413-using-superlite-fleet-clause/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

fleet.md line 3 states the behaviour: while fleet is on every superlite role (implementer, fixer, package reviewer, final reviewer, researcher, checker, writer) runs as a worker, and an inline build without a taskgraph starts no implementer worker while its final reviewer is still one. The old clause "taskgraph implementers only; inline starts no worker" contradicts both halves.

New clause: "Fleet: `sl fleet on` before the first dispatch; every role is a fleet worker; inline starts no implementer." It adds 4 characters (1503), so the final-reviewer sentence of the same paragraph is trimmed from "Non-trivial: end with fresh `superlite:final-reviewer`." to "Non-trivial: fresh `superlite:final-reviewer` last." (the pinned phrase "fresh `superlite:final-reviewer`" stays): 1499 characters.

Ruling: "every role is a fleet worker" rather than the issue's "every superlite role runs as a fleet worker": the longer form needs 15 more characters of trims in lines whose phrases the OLD_RULES pins and the evals cases hold; inside the skill "role" already means a superlite role (lead's ruling).
Ruling: "inline starts no worker" becomes "inline starts no implementer": an inline build's final reviewer is a fleet worker (fleet.md, SDD SKILL.md Final review 3), so the old half was wrong too (lead's ruling).
Ruling: the room comes from the final-reviewer sentence only, the one unpinned wording in the clause's own paragraph; the Orchestrator line's "same batch" and the Graphify sentence stay, since evals cases (ai-asks-once, debug-flow) measured those lines (B13, B286) (lead's ruling).
Ruling: test_session_start_worker_note's normal-session check narrows from any "fleet worker" text to the worker note's `You are superlite fleet worker`: the injected skill now says "every role is a fleet worker", and the check's intent is that no worker note reaches a normal session (lead's ruling).
Ruling: inline build (one task, three files); the final reviewer still runs as a fleet worker (lead's ruling).
LAYERS: unit, headless, evals

## Main diagram

```mermaid
flowchart LR
  I["#1347 Fleet clause"] --> S["using-superlite SKILL.md line 14"]
  S --> P["test_fleet_hint_wording.py pins"]
```

## File structure

- skills/using-superlite/SKILL.md: the Fleet clause and the final-reviewer sentence of line 14 (T1).
- tests/scripts/test_fleet_hint_wording.py: `test_root_skill_names_fleet_on` pins the new clause and refuses the old halves (T1).
- tests/scripts/test_fleet_hooks.py: `test_session_start_worker_note` checks a normal session for the worker note's own text (`You are superlite fleet worker`), not any "fleet worker" words (T1).

## Task graph

```mermaid
flowchart LR
  T1[Fleet clause and pin]
  %% taskgraph
```

## Docs

### T1 Fleet clause and pin · Complexity 1 (O-1) · Est. context 15k
**Owns:** skills/using-superlite/SKILL.md, tests/scripts/test_fleet_hint_wording.py, tests/scripts/test_fleet_hooks.py
**Components:** 1
**LOC owned:** 10
**Tests:** fast
**Kind:** prose
**Est. time:** 2 min (1 component, about 10 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** `test_root_skill_names_fleet_on`, `test_root_skill_under_cap`: the new clause is present, the old halves are gone, the text stays under 1500 with every OLD_RULES phrase
**Test code (verbatim):** in tests/scripts/test_fleet_hint_wording.py replace `test_root_skill_names_fleet_on` with:
```python
def test_root_skill_names_fleet_on():
    assert "`sl fleet on` before the first dispatch" in TEXT
    # #1347: with fleet on every superlite role is a fleet worker; an inline build starts no implementer worker
    assert "every role is a fleet worker" in TEXT and "inline starts no implementer" in TEXT
    assert "taskgraph implementers only" not in TEXT and "inline starts no worker" not in TEXT
```
**Steps:** 1 replace the test, 2 run it: FAIL, 3 make the two edits, 4 run the pin tests below: PASS
**Notes:** exact edits in skills/using-superlite/SKILL.md, each OLD text occurs once:
- E1. OLD: ``Non-trivial: end with fresh `superlite:final-reviewer`.`` NEW: ``Non-trivial: fresh `superlite:final-reviewer` last.``
- E2. OLD: ``taskgraph implementers only; inline starts no worker.`` NEW: ``every role is a fleet worker; inline starts no implementer.``
- Verify: `<abs sl> run_tests --fast tests/scripts/test_fleet_hint_wording.py tests/scripts/test_docs_contract.py tests/scripts/test_isolation_wording.py tests/scripts/test_feedback.py tests/scripts/test_sl_form.py tests/scripts/test_start_unattended.py tests/scripts/test_docs_inline_owns_599.py tests/regression/test_using_superlite_start_first_1034.py tests/scripts/test_session_start.py --plan .superlite`.
