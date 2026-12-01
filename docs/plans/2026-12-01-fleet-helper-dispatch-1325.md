# B408: with fleet on, main's helpers go through sl fleet spawn (#1325)

**Goal:** the skills tell main, before its first helper call, that with fleet on a researcher, checker or writer starts with `sl fleet spawn`, not an in-process `Agent` call the hook blocks.
**Architecture:** three doc edits and one regression test: brainstorming SKILL.md step 2 gains one sentence (room from two Red flags rows whose rules step 1 and step 3 already state, and one shorter phrase), backlog-main.md's Main section gains one line after the fleet status line, and claude-code-tools.md's `Dispatch an agent` row gains a fleet clause.
**Tech stack:** Markdown docs, pytest via `sl run_tests`.
**Spec:** issue #1325 ("Expected: one line in brainstorming and backlog-main.md: when `sl fleet status` says on (always while a lead runs), every helper of main (checker, researcher, writer) is a fleet worker started with `sl fleet spawn --role R --plan <checkout>/.superlite`. Suggested fix: add that line to both texts and to the `claude-code-tools.md` dispatch row; keep the skill char caps in mind.")
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/brainstorming/SKILL.md, skills/subagent-driven-development/backlog-main.md, skills/using-superlite/references/claude-code-tools.md, and the new tests/regression/test_fleet_helper_dispatch_1325.py (no open batch lists it). skills/using-superlite/SKILL.md stays unchanged. Never edit any other file.
- skills/brainstorming/SKILL.md stays at or under 10000 characters (`len(text)`, tests/scripts/test_coverage_docs.py); after T1 it is 9993. Keep every pinned phrase, above all `(broad sweeps: an Explore agent, effort low)` verbatim.
- backlog-main.md: the line right after `Main keeps a lean context:` stays the `A running lead's progress without its pane:` line (tests/scripts/test_docs_b285_fleet.py); the new line goes after that one.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b408-fleet-helper-dispatch-docs/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

The hook (hooks/block-coordinator-edits, fleet-on Agent role case) blocks an in-process `Agent` call for superlite:researcher, checker, writer and the build roles while fleet is on, and names `sl fleet spawn` only after the wasted call. `Explore` and `general-purpose` are not blocked. `backlog start` (and so `backlog run`) turns main's fleet on; the run end turns it off, so between runs it can be off.

Ruling: brainstorming's sentence goes at the end of step 2's first paragraph, after the `sl` definition, outside the pinned Explore parenthesis, and names the real role values (`research`, not `researcher`; skills/subagent-driven-development/scripts/fleet_roles.py ROLES) and `--plan .superlite` (no plan exists while brainstorming) (lead's ruling).
Ruling: brainstorming room comes from wording only (Max's B208 decision: trim, not a new cap): the Red flags row "Let me offer three approaches" goes (step 3's last bullet keeps the rule), the "kind of app" row keeps only "A new project is architectural." (step 1's Bounded line keeps "a flow that already exists in the repo"), and "as the request allows" becomes "as it allows" (lead's ruling).
Ruling: skills/using-superlite/SKILL.md stays unchanged: it sits at 1497 of its 1500-character cap and test_fleet_hint_wording.py OLD_RULES pins nearly every phrase, so a fleet clause has no room; the issue's Expected names brainstorming, backlog-main.md and the claude-code-tools.md row only (lead's ruling).
Ruling: the claude-code-tools.md row writes `--role R` and names R's values in prose, because a `|` inside a table cell splits the Markdown table (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  S["main: sl fleet status"] -->|"fleet: on"| W["sl fleet spawn --role research or checker or writer --brief F --plan P"]
  S -->|"fleet: off"| A["Agent superlite:researcher / checker / writer"]
  W --> R["fleet wait: report"]
  E["Explore sweep"] --> X["Agent Explore, fleet on or off"]
```

## File structure

- skills/brainstorming/SKILL.md: step 2 fleet sentence, two Red flags rows trimmed, one phrase shortened (T1).
- skills/subagent-driven-development/backlog-main.md: one `Main's helpers:` line in Main (T1).
- skills/using-superlite/references/claude-code-tools.md: the `Dispatch an agent` row's fleet clause (T1).
- tests/regression/test_fleet_helper_dispatch_1325.py: pins the three texts, the cap and the role values (T1).

## Task graph

```mermaid
flowchart LR
  T1[fleet helper dispatch docs]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 fleet helper dispatch docs :t1, 0, 187s
```

critical path: T1 (3.1 min) · peak width 1 · predicted build 3.1 min · predicted total ≈ 11.6 min

## Docs

**Probe entry:** none (docs only; the regression test reads the files).

### T1 fleet helper dispatch docs · Complexity 1 · Est. context 30k
**Owns:** skills/brainstorming/SKILL.md, skills/subagent-driven-development/backlog-main.md, skills/using-superlite/references/claude-code-tools.md, tests/regression/test_fleet_helper_dispatch_1325.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 2 min (1 component, about 60 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** regression: each of the three docs carries its exact fleet text; brainstorming SKILL.md is at most 10000 characters; the claude-code-tools.md row keeps exactly two cells; the helper role values are fleet_roles.ROLES entries
**Test code (verbatim):** tests/regression/test_fleet_helper_dispatch_1325.py
```python
"""#1325: with fleet on, main's helpers go through sl fleet spawn; the skills say so before a blocked call."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import fleet_roles  # noqa: E402

BRAIN = (ROOT / "skills" / "brainstorming" / "SKILL.md").read_text(encoding="utf-8")
MAIN = (ROOT / "skills" / "subagent-driven-development" / "backlog-main.md").read_text(encoding="utf-8")
TOOLS = (ROOT / "skills" / "using-superlite" / "references" / "claude-code-tools.md").read_text(encoding="utf-8")
HELPERS = ("research", "checker", "writer")
BRAIN_LINE = ("Fleet on (`sl fleet status`): a researcher, checker or writer is "
              "`sl fleet spawn --role research|checker|writer --brief F --plan .superlite`; Explore stays in-process.")


def test_helper_roles_are_fleet_roles():
    assert all(r in fleet_roles.ROLES for r in HELPERS)


def test_brainstorming_names_the_fleet_route():
    step2 = BRAIN.split("## 2. Explore and ask, once")[1].split("**Coverage pass**")[0]
    assert "(broad sweeps: an Explore agent, effort low)" in step2
    assert BRAIN_LINE in step2
    assert step2.index("`sl` below is ") < step2.index(BRAIN_LINE)
    assert len(BRAIN) <= 10000


def test_brainstorming_trim_keeps_the_rules():
    assert "Do not present three approaches by default." in BRAIN
    assert '| "I know this kind of app, so it\'s bounded" | A new project is architectural. |' in BRAIN
    assert "**Bounded** (a change to a flow that already exists in the repo)" in BRAIN
    assert "as little ceremony as it allows" in BRAIN


def test_backlog_main_names_the_fleet_route():
    lines = MAIN.splitlines()
    i = next(n for n, line in enumerate(lines) if line.startswith("A running lead's progress without its pane:"))
    line = lines[i + 1]
    assert line.startswith("Main's helpers: before a checker, researcher or writer, read `\"$SL\" fleet status`")
    for s in ("`fleet: on`", "always while a lead runs", "`backlog start` (and so `backlog run`) turns main's fleet on",
              "`\"$SL\" fleet spawn --role checker|research|writer --brief F --plan <checkout>/.superlite`",
              "never an in-process `Agent` call", "Explore stays in-process", "(#1325)"):
        assert s in line, s


def test_claude_code_tools_row_names_the_fleet_route():
    row = next(line for line in TOOLS.splitlines() if line.startswith("| Dispatch an agent |"))
    assert row.count("|") == 3
    for s in ("`model` and `effort`; fleet on (`sl fleet status`):", "`superlite:researcher`", "`superlite:checker`",
              "`superlite:writer`", "`sl fleet spawn --role R --brief F --plan P`",
              "(R: `research`, `checker` or `writer`; P: the plan, or `.superlite` before one exists)",
              "`../../subagent-driven-development/fleet.md`", "`Explore` stays `Agent`"):
        assert s in row, s
    assert (ROOT / "skills" / "subagent-driven-development" / "fleet.md").is_file()
```
**Steps:** 1 write the test file verbatim, 2 run: FAIL (`sl run_tests --fast tests/regression/test_fleet_helper_dispatch_1325.py --task T1`; only test_helper_roles_are_fleet_roles passes), 3 make the edits in Notes, 4 run: PASS, then `sl run_tests --fast tests/scripts/test_coverage_docs.py tests/scripts/test_docs_941_brainstorming.py tests/scripts/test_question_cap_skill_849.py tests/scripts/test_upstream_text_841.py tests/scripts/test_doc_contract.py tests/scripts/test_backlog_rules_split_684.py tests/scripts/test_docs_b285_fleet.py tests/scripts/test_tool_notes.py tests/scripts/test_isolation_wording.py tests/scripts/test_skill_guards_941.py --task T1`: PASS.
**Notes:** exact edits, nothing else in these files changes.
- skills/brainstorming/SKILL.md line 8: `with as little ceremony as the request allows.` becomes `with as little ceremony as it allows.`
- skills/brainstorming/SKILL.md line 23: after the paragraph's last sentence `` `sl` below is `<skill-dir>/../subagent-driven-development/scripts/sl`. `` append one space and the test's BRAIN_LINE text, on the same line.
- skills/brainstorming/SKILL.md Red flags: the row `| "I know this kind of app, so it's bounded" | Bounded means the flow exists in this repo. A new project is architectural. |` becomes `| "I know this kind of app, so it's bounded" | A new project is architectural. |`; delete the whole row `| "Let me offer three approaches" | Recommend one. Mention an alternative only if it is real. |`.
- skills/subagent-driven-development/backlog-main.md: insert one new line directly after line 10 (the line starting `A running lead's progress without its pane:`), exactly: ``Main's helpers: before a checker, researcher or writer, read `"$SL" fleet status`; while it prints `fleet: on` (always while a lead runs: `backlog start` (and so `backlog run`) turns main's fleet on, the run end turns it off), each one is a fleet worker, `"$SL" fleet spawn --role checker|research|writer --brief F --plan <checkout>/.superlite`, never an in-process `Agent` call, which the hook blocks; Explore stays in-process (#1325).``
- skills/using-superlite/references/claude-code-tools.md line 12: in the `| Dispatch an agent |` row replace the closing `` `model` and `effort` |`` with: ``` `model` and `effort`; fleet on (`sl fleet status`): the `superlite:*` types above and the helpers `superlite:researcher`, `superlite:checker` and `superlite:writer` run as fleet workers (the hook blocks their `Agent` call): a helper is `sl fleet spawn --role R --brief F --plan P` (R: `research`, `checker` or `writer`; P: the plan, or `.superlite` before one exists), the rest follow `../../subagent-driven-development/fleet.md`; `Explore` stays `Agent` | ```
- Check `wc -m skills/brainstorming/SKILL.md` prints 9993 (at most 10000).

## Review Focus

- docs (no runnable entry): categories regression. Cases: T1's Review Focus.

## Self-review

Coverage: #1325's brainstorming line, backlog-main.md line and claude-code-tools.md dispatch row are T1's Notes; "keep the skill char caps in mind" is the 10000 check and using-superlite's unchanged ruling. No placeholders. No edges. Measurable fields set.
