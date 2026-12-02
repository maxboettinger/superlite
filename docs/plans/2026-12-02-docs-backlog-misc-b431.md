# B431: backlog closing report, triage steps, ship lock wait, inline review, research bounds, simulator notes, doc rows (#1386)

**Goal:** close the twelve parts of #1386 (six body parts, six owner comments): other-repository follow-ups name their `<owner>/<repo>` and main may file them when the user asks; triage keeps a batch's own measurement out of main_steps; the ship lock WAIT line names a bare `--wait`; the bounded path names its final review and packet command; simulator-limits gains iPad rotation and the rocketsim wait note; research docs bound `ls` and the Output file; backlog-main.md, commands/backlog.md, backlog.md, docs/fleet.md and docs/tools.md name the texts #1363, #1368, #1377, #1385, #1405 and #1413 added.
**Architecture:** prose edits per doc family (T1 backlog rules, T2 fleet docs, T3 tools rows, T4 root skills, T5 simulator page), each with a text-pin test; two small code changes: a slug helper used by the shipped wait line and the followups left-out line (T6), and two message constants (T7).
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`; Markdown docs.
**Spec:** .superlite/spec-1386.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: agents/researcher.md, docs/fleet.md, docs/simulator-limits.md, skills/brainstorming/SKILL.md, skills/subagent-driven-development/backlog-main.md, skills/subagent-driven-development/scripts/backlog_brief.py, skills/subagent-driven-development/scripts/backlog_ship.py, skills/using-superlite/SKILL.md, plus (no started batch holds them) docs/tools.md (only add or change its rows for the named items), commands/backlog.md, skills/subagent-driven-development/backlog.md, tests/scripts/fixtures/rules_684/backlog.txt, skills/subagent-driven-development/scripts/backlog_followups.py, skills/subagent-driven-development/scripts/backlog_run.py and new test files under tests/scripts/. Never edit pyproject.toml, fleet_lead.py, predict.py, report.py, backlog_state.py, fleet.py (other batches hold them).
- Pinned text: never reword an existing sentence a test pins unless the task says so; a rewrite on purpose of a sentence in tests/scripts/fixtures/rules_684/backlog.txt edits that fixture line to the new sentence exactly (test_backlog_rules_split_684.py compares whole sentences). After the edit run every test that reads the files you changed: `grep -rl "<file name>" tests/` and pass those paths to `run_tests --fast`.
- Caps: skills/brainstorming/SKILL.md stays at or under 10,000 characters and skills/using-superlite/SKILL.md under 1,500 (several tests); trim wording only, keep every pinned phrase.
- Every quoted message in a doc is copied from the code it names (file and line), never retyped from this plan when the code differs; the code wins and the task report names the difference.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b431-docs-backlog-misc/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Rulings (lead's):
Ruling: an other-repository follow-up prints `other repository <owner>/<repo>`: a name that already holds `/` stays, a bare name takes the owner of this backlog's own repository (`backlog.json` `repo`), no known repository leaves the text unchanged (because no map of other repositories exists and the lead names siblings by bare name; a wrong owner makes `gh issue create -R` fail loudly, never file in a wrong place silently). Applied where it prints (the shipped wait line, the followups left-out line), not to the stored note text.
Ruling: using-superlite keeps its 1,500-character cap (as Max ruled for brainstorming's cap: trim, not a new cap); it gains `Non-trivial, inline too:` and the full packet command lives in brainstorming's Bounded paragraph, paid for by wording trims.
Ruling: the bounded path's packet spec is the approved chat design saved as `.superlite/design.md` (run state, not a committed doc), since `plan_tools packet --inline` needs `--spec`.
Ruling: every part gets a text-pin test (the issue's test ideas); docs/simulator-limits.md gets one too, though doc-only.
LAYERS: unit, headless, evals

## Main diagram

```mermaid
flowchart LR
  N["lead notes: Follow-up: other repository piX: ..."] --> S["backlog_followups.other_slug (T6)"]
  S --> W["wait line: B follow-up: other repository owner/piX: ..."]
  S --> F["followups: left out: other repository owner/piX"]
  K["backlog_ship._acquire WAIT line (T7)"] --> M["main: --wait queues"]
  TR["backlog_brief.TRIAGE_RUN (T7)"] --> P["triage planner: own measurement stays the lead's"]
  D["docs: backlog rules (T1), fleet (T2), tools (T3), root skills (T4), simulators (T5)"]
```

## File structure

- skills/subagent-driven-development/backlog-main.md, commands/backlog.md, skills/subagent-driven-development/backlog.md, tests/scripts/fixtures/rules_684/backlog.txt, tests/scripts/test_docs_backlog_1386.py: T1.
- docs/fleet.md, agents/researcher.md, tests/scripts/test_docs_fleet_1386.py: T2.
- docs/tools.md, tests/scripts/test_docs_tools_1386.py: T3.
- skills/using-superlite/SKILL.md, skills/brainstorming/SKILL.md, tests/scripts/test_docs_inline_review_1386.py: T4.
- docs/simulator-limits.md, tests/scripts/test_docs_simulator_1386.py: T5.
- skills/subagent-driven-development/scripts/backlog_followups.py, skills/subagent-driven-development/scripts/backlog_run.py, tests/scripts/test_backlog_other_slug_1386.py: T6.
- skills/subagent-driven-development/scripts/backlog_ship.py, skills/subagent-driven-development/scripts/backlog_brief.py, tests/scripts/test_backlog_texts_1386.py: T7.

## Task graph

```mermaid
flowchart LR
  T1[backlog rule docs]
  T2[fleet docs]
  T3[tools rows]
  T4[root skills review]
  T5[simulator notes]
  T6[other repo slug]
  T7[wait and triage texts]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T6 other repo slug :t6, 0, 599s
  section lane 2
  T1 backlog rule docs :t1, 0, 596s
  section lane 3
  T2 fleet docs :t2, 0, 592s
  section lane 4
  T3 tools rows :t3, 0, 591s
  section lane 5
  T4 root skills review :t4, 0, 588s
  section lane 6
  T7 wait and triage texts :t7, 0, 584s
  section lane 7
  T5 simulator notes :t5, 0, 545s
```

critical path: T6 (10.0 min) · peak width 7 · predicted build 10.0 min · predicted total ≈ 26.5 min

## Backlog rules

### T1 backlog rule docs · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/backlog-main.md, commands/backlog.md, skills/subagent-driven-development/backlog.md, tests/scripts/fixtures/rules_684/backlog.txt, tests/scripts/test_docs_backlog_1386.py
**Components:** 2
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 60 LOC, fast tests)
**Covers:** 1, 3, 7, 9, 11
**Consumes:** none
**Produces:** none (doc text only)
**Review Focus:** each new sentence once; fixture lines 34, 50 and 64 (or whichever lines hold the rewritten sentences) equal the new sentences; the `Main's helpers:` line still passes tests/regression/test_fleet_helper_dispatch_1325.py.
**Test code (verbatim):**
```python
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SDD = ROOT / "skills" / "subagent-driven-development"
MAIN = (SDD / "backlog-main.md").read_text(encoding="utf-8")
LEAD = (SDD / "backlog.md").read_text(encoding="utf-8")
CMD = (ROOT / "commands" / "backlog.md").read_text(encoding="utf-8")
FIX = (ROOT / "tests" / "scripts" / "fixtures" / "rules_684" / "backlog.txt").read_text(encoding="utf-8")
FILE_OTHER = "when the user asks, main files each in that repository's tracker (`gh issue create -R <owner>/<repo>`)"


def test_other_repository_filed_on_request():
    for t in (MAIN, CMD, FIX):
        assert "file none of them here; the user takes each to that repository's tracker" not in t
        assert FILE_OTHER in t
        assert "`B follow-up: other repository <owner>/<repo>: ...`" in t


def test_ship_lock_wait_flag():
    assert "exit 4 is WAIT or RERUN: run it again, or add a bare `--wait` to queue until the ship lock is free." in MAIN


def test_main_helpers_name_brief_rules():
    line = next(l for l in MAIN.splitlines() if "Main's helpers:" in l)
    for s in ("fleet brief check", "--web", "brief rules (#1363):", "research worker: writes", "Output:",
              "write rule is fixed at spawn", "names simulator"):
        assert s in line, s


def test_owed_done_and_status_lines():
    for s in ("backlog owed --done", "undone:", "re-check failed:", "wrote question.json, still running",
              "needs_decision and parked only when not 0"):
        assert s in MAIN, s
    for s in ("owed --done", "undone:", "re-check failed:", "wrote question.json, still running"):
        assert s in CMD, s


def test_acceptance_deploy_ships_without_question():
    bullet = next(l for l in LEAD.splitlines() if l.startswith("- Acceptance:"))
    assert "with ship approved, a step needing a deploy, production data or the user's own device ships without the question" in bullet
    assert "(ACCEPT_DEPLOY of the lead brief)" in bullet
    assert "Refs #N" in bullet and "Unverified: <step> (#N)" in bullet
    assert "with ship approved, a step needing a deploy, production data or the user's own device ships without the question" in FIX
```
**Steps:** 1 write the test, 2 run: FAIL, 3 edit the texts below, 4 run: PASS, then run every test that reads these four files (grep -rl for each name under tests/).
**Notes:** Edits (copy each quoted message from the code named; run `grep -n` there first):
- Part 1, backlog-main.md (closing-report sentence, around line 20) and its copies in commands/backlog.md (around line 17) and fixture line 50: the parenthesis becomes `(`B follow-up: other repository <owner>/<repo>: ...`)` and `file none of them here; the user takes each to that repository's tracker.` becomes `file none of them in this repository: each line names its repository as <owner>/<repo> (a bare name takes this repository's owner); when the user asks, main files each in that repository's tracker (`gh issue create -R <owner>/<repo>`), else the user takes each there.`
- Part 3, backlog-main.md step 6 (around line 18) and fixture line 64 if it holds the sentence: `exit 4 is WAIT or RERUN: run it again.` becomes `exit 4 is WAIT or RERUN: run it again, or add a bare `--wait` to queue until the ship lock is free.`
- Part 7, backlog-main.md, the `Main's helpers:` line (line 11): append one sentence naming the brief rules (#1363): `"$SL" fleet brief check F [--role R] [--web] --plan <checkout>/.superlite` checks a brief without a spawn and prints `brief ok: F (role R)` or each refusal followed by the closing `brief rules (#1363):` line (spawn and `send --brief` print it too); a research or writer brief's one writable file is its `Output: <file>` line (the path its first word; a list marker, bold label, backticks or a trailing note may stay), fixed at spawn, so `fleet send --brief` refuses another one (`a research worker's write rule is fixed at spawn`, fleet_io.py around 1470); a research spawn prints `research worker: writes <file>; web: on|off`; a brief asking for web access without `--web`, or naming a simulator, gets a warning (fleet_roles.py around 378-382), and `--web` on brief check silences the web one.
- Part 9 (#1377), backlog-main.md status paragraph (around line 13): the status header (backlog_state.py around 487: `backlog<repo>: N batches, R running, ... S shipped, ship ...`, needs_decision and parked only when not 0); `undone: <ids> (+N more): sl backlog owed --done <id> marks a step done` (backlog_state.py around 534); `re-check failed: <a>; <b>; their markers stay as last read` (backlog.py around 1325); a running lead's cell `<who> wrote question.json, still running: sl backlog wait` (backlog_state.py around 471). Step 7 owed sentence (around line 19), after `owed --filed B1.f1=#N`: `"$SL" backlog owed --done B1.d1` marks a left-undone step done (main only; prints `done: B1.d1: <text>`). commands/backlog.md: one short clause each in its status step (around line 10: `undone:`, `re-check failed:`, the `wrote question.json, still running` cell) and its closing report (around line 17: `owed --done <id>`).
- Part 11 (#1368), backlog.md Lead `- Acceptance:` bullet (line 21): its first sentence becomes `Acceptance: an acceptance step you did not run (a running-app check, a prod command) is asked as a question `Ship without <step>?` (NEEDS_DECISION); with ship approved, a step needing a deploy, production data or the user's own device ships without the question (ACCEPT_DEPLOY of the lead brief).` The rest of the bullet stays. Fixture line 34 becomes that first sentence exactly.

## Fleet docs

### T2 fleet docs · Complexity 3 (O-1) · Est. context 50k
**Owns:** docs/fleet.md, agents/researcher.md, tests/scripts/test_docs_fleet_1386.py
**Components:** 2
**LOC owned:** 45
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3.5 min (2 components, about 45 LOC, fast tests)
**Covers:** 6, 7
**Consumes:** none
**Produces:** none (doc text only)
**Review Focus:** the REMOTE and TOOLS paragraphs of tests/scripts/test_docs_fleet_1385.py stay directly after `Research worker limits:`; researcher.md frontmatter `tools:` line byte for byte; each quoted message matches its code line.
**Test code (verbatim):**
```python
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLEET = (ROOT / "docs" / "fleet.md").read_text(encoding="utf-8")
RESEARCHER = (ROOT / "agents" / "researcher.md").read_text(encoding="utf-8")
LS = "`ls` works only inside the project and the run folder; outside them use Read or Glob"


def test_ls_bounded():
    assert LS in FLEET
    assert LS in RESEARCHER


def test_1158_exemption_covers_read_paths_only():
    assert "exempt from the path check for the paths its brief reads (#1158), not for its `Output:` file" in FLEET


def test_brief_rules_1363():
    for s in ("Brief rules (#1363)", "a list marker, bold label, backticks or a trailing note may stay",
              "has an Output: line without a file path", "a research worker's write rule is fixed at spawn",
              "spawn it with --web", "names simulator", "fleet brief check", "--web",
              "research worker: writes", "web: on", "brief rules (#1363):"):
        assert s in FLEET, s
```
**Steps:** 1 write the test, 2 run: FAIL, 3 edit, 4 run: PASS, then the tests that read docs/fleet.md and agents/researcher.md.
**Notes:**
- Part 6 (1): agents/researcher.md line 11 (the read-only Bash list ending `ls` and `xcrun simctl list`) and docs/fleet.md line 21 (the allowlist): add the sentence `` `ls` works only inside the project and the run folder; outside them use Read or Glob (Claude Code refuses a path outside its working folders under dontAsk).``
- Part 6 (2): docs/fleet.md line 37 `a research worker on this machine is exempt from the path check (#1158).` becomes `a research worker on this machine is exempt from the path check for the paths its brief reads (#1158), not for its `Output:` file, which must lie in the project or the run folder (` + the refusal text of fleet.py `_output_line` around 263-278, quoted + `).` Keep `#1158` (test_fleet_spawn_research_reads_1158.py).
- Part 7: one new paragraph `Brief rules (#1363): ...` in the research worker part of docs/fleet.md, after the paragraphs test_docs_fleet_1385.py pins, quoting from the code: the accepted `Output:` forms (fleet_roles.py around 324-350: a list marker `-`, `*`, `+`, `>`, `1.` or `1)`, `**` or `__` around `Output`, the path its first word or a quoted or backticked string, trailing `.,;:` dropped, a `/` or a dotted name needed; the first such line wins) and the bad-line error (fleet.py around 268); the `fleet send --brief` write-rule refusal (fleet_io.py around 1470); the `--web` warning and the simulator warning plus the checker's first-line preface (fleet_roles.py around 378-396); `fleet brief check --web` (fleet.py around 1359-1375: `--web` silences only the web warning); the spawn line `research worker: writes <file or nothing>; web: on|off (#1363)` (fleet.py around 2011, stderr); and the closing `brief rules (#1363): ...` line printed after the refusals of brief check, spawn and send.

## Tools rows

### T3 tools rows · Complexity 3 (O-1) · Est. context 50k
**Owns:** docs/tools.md, tests/scripts/test_docs_tools_1386.py
**Components:** 2
**LOC owned:** 40
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3.5 min (2 components, about 40 LOC, fast tests)
**Covers:** 8, 10, 12
**Consumes:** none
**Produces:** none (doc text only)
**Review Focus:** no row gains a ` | `; pinned row ends and spans kept (test_docs_b67_tools.py, test_docs_b72_tools.py, test_docs_b285_tools.py, test_docs_b268_tools.py: the row after `fleet_io` stays the `brief_check` row); each quoted message matches its code line.
**Test code (verbatim):**
```python
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()


def row(name):
    return next(l for l in TOOLS if l.startswith(f"| `{name}`"))


def test_run_tests_env_remote_1405():
    r = row("run_tests")
    for s in ("as a `K=V ` prefix of its one quoted command word", "`export K=V; ` before a compound command",
              "no command word or several words exit 2", "takes no maxapp test stamp", "`--base-skips` passes it to its base run"):
        assert s in r, s


def test_run_tests_env_verdict_1413():
    r = row("run_tests")
    for s in ("summary mode `env` with an `env` key", "no unit stamp", "no test-summary-full.json",
              "no verified incident", "closes no failure", "`; --env K: not the suite verdict`",
              "`-- ARGS` reach a maxapp remote command inside its one quoted word"):
        assert s in r, s


def test_fleet_rows_1385():
    text = "\n".join(TOOLS)
    for s in ("`fleet wait --pid N`", "pid N exited", "`pid:N`", "`concerns`",
              "DONE_WITH_CONCERNS without concerns", "remote read", "research and checker briefs"):
        assert s in text, s
```
**Steps:** 1 write the test, 2 run: FAIL, 3 edit, 4 run: PASS, then every test that reads docs/tools.md (`grep -rl "tools.md" tests/`; that is many files, pass them all to one `run_tests --fast` call).
**Notes:**
- Parts 8 and 10: append to the run_tests row's end (after `(`state.default_dir`, #1131).`, before ` |`; no pin there): `--env K=V` also reaches a maxapp remote test command as a `K=V ` prefix of its one quoted command word (`export K=V; ` before a compound command); no command word or several words exit 2 naming the form `maxapp remote [options] '<command>'`; a full run with `--env` takes no maxapp test stamp, and `--base-skips` passes it to its base run (#1405). A full run with `--env K=V` writes summary mode `env` with an `env` key, takes no unit stamp, writes no test-summary-full.json and no verified incident, closes no failure, and its result line ends `; --env K: not the suite verdict`; `-- ARGS` reach a maxapp remote command inside its one quoted word, other shapes exit 2 (#1413). Check each fact against run_tests.py (around 2453-2484, 2806-2813, 3463, 2577-2582, 1163-1171, 1900, 3346, 3857-3864, 842-843, 2402-2450).
- Part 12: in the `fleet_io` row (wait details; insert mid-row before its pinned `and report extraction` span): `` `fleet wait --pid N` `` (repeatable, POSIX) also waits until process N is gone and prints `pid N exited (exit code unknown ...)`, `pid:N` in BUSY and TIMEOUT; a research report's JSON has a `concerns` list (one line per concern or unchecked claim; DONE_WITH_CONCERNS needs at least one) and wait prints `<Wn> <label> DONE_WITH_CONCERNS without concerns: read <report .md>` when it is empty (#1385). In the `fleet brief check` row: the remote-read warning for research and checker briefs (`ssh` or `remote host` in the brief; quote fleet_roles.py around 383-386; the brief still goes out) (#1385). Quote from fleet_io.py around 21, 1273, 1854-1871 and fleet_report.py around 56-57.

## Root skills

### T4 root skills review · Complexity 2 (O-1) · Est. context 40k
**Owns:** skills/using-superlite/SKILL.md, skills/brainstorming/SKILL.md, tests/scripts/test_docs_inline_review_1386.py
**Components:** 2
**LOC owned:** 30
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 30 LOC, fast tests)
**Covers:** 4
**Consumes:** none
**Produces:** none (doc text only)
**Review Focus:** caps hold (brainstorming <= 10,000, using-superlite < 1,500); every OLD_RULES phrase of tests/scripts/test_fleet_hint_wording.py and every pinned brainstorming phrase stays; no rule dropped by a trim.
**Test code (verbatim):**
```python
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
USING = (ROOT / "skills" / "using-superlite" / "SKILL.md").read_text(encoding="utf-8")
BRAIN = (ROOT / "skills" / "brainstorming" / "SKILL.md").read_text(encoding="utf-8")
PACKET = "sl plan_tools packet --inline --spec .superlite/design.md --base <start-sha>"


def test_root_skill_names_inline_review():
    assert "Non-trivial, inline too: fresh `superlite:final-reviewer` last." in USING
    assert len(USING) < 1500


def test_bounded_path_names_review_and_packet():
    bounded = next(l for l in BRAIN.splitlines() if l.startswith("**Bounded:**"))
    assert "fresh `superlite:final-reviewer`" in bounded
    assert PACKET in bounded
    assert ".superlite/design.md" in bounded
    assert len(BRAIN) <= 10000
```
**Steps:** 1 write the test, 2 run: FAIL, 3 edit, 4 run: PASS, then tests/scripts/test_fleet_hint_wording.py, test_feedback.py, test_docs_contract.py, test_isolation_wording.py, test_orchestrator.py, test_coverage_docs.py, test_docs_941_brainstorming.py, test_question_cap_skill_849.py, test_docs_inline_owns_599.py, test_doc_contract.py, tests/regression/test_fleet_helper_dispatch_1325.py and every other test that reads either file.
**Notes:**
- using-superlite line 14: `Non-trivial: fresh` becomes `Non-trivial, inline too: fresh` (+11 characters). Pay with: line 6 `before any tool.` becomes `first.`, line 16 `Graphify only via `sl graphify_gate`.` becomes `Graphify: `sl graphify_gate` only.`; nothing else changes.
- brainstorming `**Bounded:**` paragraph (line 43): `No spec file, no plan doc.` becomes `No plan doc. Close with a fresh `superlite:final-reviewer`: save the approved design as `.superlite/design.md`, then build its packet with `sl plan_tools packet --inline --spec .superlite/design.md --base <start-sha>` (SDD Final review 2-3).` Pay for it with wording trims elsewhere in the file, never a rule or a pinned phrase (grep tests/ for quotes of the file first; B210 trimmed it the same way).

## Simulator notes

### T5 simulator notes · Complexity 1 (O-1) · Est. context 22k
**Owns:** docs/simulator-limits.md, tests/scripts/test_docs_simulator_1386.py
**Components:** 1
**LOC owned:** 25
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 25 LOC, fast tests)
**Covers:** 5
**Consumes:** none
**Produces:** none (doc text only)
**Review Focus:** the entry names the command, the Xcode version and the `--udid` note; no project, host or ticket name.
**Test code (verbatim):**
```python
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "docs" / "simulator-limits.md").read_text(encoding="utf-8")


def test_ipad_rotation_entry():
    assert "## iPad: rotation and rocketsim waits" in PAGE
    assert "xcrun devicectl device orientation set --device <udid> landscapeLeft" in PAGE
    assert "Xcode 27.2" in PAGE and "2420x1668" in PAGE


def test_rocketsim_wait_takes_no_udid():
    assert "`rocketsim wait time --ms N` takes no `--udid`" in PAGE
```
**Steps:** 1 write the test, 2 run: FAIL, 3 add the section, 4 run: PASS.
**Notes:** Add before `## SwiftUI previews: no command-line renderer`:
```
## iPad: rotation and rocketsim waits

- **Rotation.** On Xcode 27.2, `xcrun devicectl device orientation set --device <udid> landscapeLeft` rotates a booted headless iPad simulator (seen: the next screenshot is 2420x1668, landscape). An earlier run recorded that the simulator cannot be rotated from the command line; this command does it.
- **Waits.** `rocketsim wait time --ms N` takes no `--udid` and fails at once with it; call it without one.
```

## Code

### T6 other repo slug · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/backlog_followups.py, skills/subagent-driven-development/scripts/backlog_run.py, tests/scripts/test_backlog_other_slug_1386.py
**Components:** 2
**LOC owned:** 70
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 70 LOC, fast tests)
**Covers:** 1
**Consumes:** backlog_followups.other_repository(text: str) -> str | None (existing) · backlog_run._shipped(p, sd, root, b, wt, push: bool = True, head: str | None = None) -> list (existing)
**Produces:** backlog_followups.other_slug(text: str, repo: str) -> str
  e.g. other_slug("other repository piX: add a flag", "maxboettinger/superlite") -> "other repository maxboettinger/piX: add a flag"
  e.g. other_slug("other repository acme/tool: add a flag", "maxboettinger/superlite") -> "other repository acme/tool: add a flag"
  e.g. other_slug("fix the other repository: x", "maxboettinger/superlite") -> "fix the other repository: x"
  e.g. other_slug("other repository piX: add a flag", "") -> "other repository piX: add a flag"
**Review Focus:** `test_other_slug_examples`: the four examples above; `test_shipped_line_has_slug`: `_shipped` for a batch with followups `["other repository piX: add b", "plain one"]` and backlog.json `repo` `o/r` prints `B1 follow-up: other repository o/piX: add b` and `B1 follow-up: plain one`; `test_left_out_line_has_slug`: `sl backlog followups` (the path tests/scripts/test_backlog_followups_1411.py drives) prints `left out: other repository o/pix; the user files it there, ...` when backlog.json `repo` is `o/r`.
**Steps:** 1 failing tests (copy the `_shipped` setup from tests/scripts/test_backlog_run_b90.py and the followups setup from tests/scripts/test_backlog_followups_1411.py), 2 run: FAIL, 3 implement: `other_slug` next to `other_repository` (only the name between `other repository ` and its `:` changes; it uses `OTHER_RE`), use it in `_shipped`'s follow-up wait lines (repo = backlog.json `repo`, read the way `_shipped`'s callers read `data.get("repo", "")`) and on the followups left-out line, 4 run: PASS, then tests/scripts/test_backlog_followups_1411.py, test_backlog_owed_drop_1411.py, test_backlog_run_b90.py, test_backlog_run_scope_850.py and every test whose expected text changes (update an expected line only where the slug is the reason).
**Notes:** The stored note text, the summary and `owed` stay unchanged; only the two printed lines gain the owner.

### T7 wait and triage texts · Complexity 1 (O-1) · Est. context 25k
**Owns:** skills/subagent-driven-development/scripts/backlog_ship.py, skills/subagent-driven-development/scripts/backlog_brief.py, tests/scripts/test_backlog_texts_1386.py
**Components:** 2
**LOC owned:** 30
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (2 components, about 30 LOC, fast tests)
**Covers:** 2, 3
**Consumes:** backlog_brief.TRIAGE_RUN (existing) · backlog_ship._acquire(a, ctx, owner, again) (existing)
**Produces:** backlog_brief.TRIAGE_RUN: str · the `WAIT: ship lock ...` line of backlog_ship._acquire
**Review Focus:** `test_triage_run_own_measurement`; `test_wait_line_names_bare_wait`.
**Test code (verbatim):**
```python
import backlog_brief as bb

OWN = ("a measurement or verification command that belongs to a batch's own build goal (a perf gate, a baseline record, "
       "a benchmark or test run) is the lead's work: it stays in the issue for the lead brief, never in main_steps; main_steps "
       "hold only steps a lead cannot run or that must happen before the lead starts; ")


def test_triage_run_own_measurement():
    assert OWN in bb.TRIAGE_RUN
    assert bb.TRIAGE_RUN.endswith(OWN)


def test_wait_line_names_bare_wait():
    import inspect
    import backlog_ship as bsh
    src = inspect.getsource(bsh._acquire)
    assert 'again, or add --wait to queue until free")' in src
```
**Steps:** 1 write the test, 2 run: FAIL, 3 edit, 4 run: PASS, then tests/scripts/test_backlog_ship.py, test_backlog_ship_587_588.py, test_backlog_ship_from_main.py, test_backlog_brief_b89.py, test_backlog_brief_b90.py, test_backlog_steps_brief_674.py, test_backlog_brief_steps_1110.py and every test that asserts a `WAIT: ship lock` line (update an expected line only to add the new tail).
**Notes:** In backlog_brief.py append the OWN text to the end of the TRIAGE_RUN string (after `offer no other option a lead cannot carry out; `). In backlog_ship.py `_acquire` the WAIT line becomes `f"WAIT: ship lock {who}; run sl backlog ship {bid} {again} again, or add --wait to queue until free"`.

## Review Focus

No runnable entry (docs and two message texts): `**Probe entry:** none (doc text; T6's helper has unit tests)`. Cases are in each task's Review Focus.

## Self-review

All twelve spec sections map to tasks (1: T1, T6; 2: T7; 3: T1, T7; 4: T4; 5: T5; 6: T2; 7: T1, T2; 8, 10, 12: T3; 9, 11: T1). No two tasks share a file; no edges.
