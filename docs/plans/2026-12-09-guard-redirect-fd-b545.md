# B545: the coordinator guard's Refused line keeps redirect fd numbers (#1810)

**Goal:** the `Refused command:` line prints a write redirect with its fd number as written: `python3 x.py > a 2> b` stays `python3 x.py > a 2> b`, `2>&1` stays `2>&1`.
**Architecture:** `guard_types.Redirect` gains a display-only `fd` field; `guard_lex._parse` passes the fd word it already pops before a redirect operator into `_redirect`, which stores it; `guard_judge._seg_text` prints `{fd}{op} {target}`, and an fd duplicate with no space. No verdict changes.
**Tech stack:** Python 3 stdlib (dataclasses, re), pytest via `sl run_tests`.
**Spec:** .superlite/spec-b545.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/guard_types.py, skills/subagent-driven-development/scripts/guard_lex.py, skills/subagent-driven-development/scripts/guard_judge.py, docs/hooks.md, tests/scripts/test_guard_redirect_fd_1810.py, and an existing tests/scripts/test_guard_*.py file only to update a pin of the old `> a > b` or `>& 1` text.
- Every new or changed line in the guard modules keeps the trailing `# O(...)` comment style.
- Standing note from main: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b545-guard-redirect-fd-docs/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

Ruling: #1778 needs no change: docs/hooks.md:22 (B495's adjacent fix) already holds the bullet it asks for (lead's ruling).
Ruling: `fd` is display data with `compare=False`: no verdict and no Redirect equality changes (lead's ruling).
Ruling: guard_lex.py and guard_judge.py (listed by planned B556 only) are edited here, since the fd is dropped in the lexer and printed by the judge (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  C["Bash command text"] --> L["guard_lex._parse: pops the glued fd word"]
  L --> R["Redirect(op, target, glob, bare, fd)"]
  R --> J["guard_judge verdict, unchanged"]
  R --> S["_seg_text: fd + op + target"]
  S --> P["Refused command line"]
```

## File structure

- skills/subagent-driven-development/scripts/guard_types.py: `Redirect.fd`.
- skills/subagent-driven-development/scripts/guard_lex.py: `_redirect` takes the fd; `_parse` passes the popped word.
- skills/subagent-driven-development/scripts/guard_judge.py: `_seg_text` prints the fd.
- docs/hooks.md: one clause on the `Refused command:` line.
- tests/scripts/test_guard_redirect_fd_1810.py: the tests.

## Task graph

```mermaid
flowchart LR
  T1[redirect fd on the Refused line]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 redirect fd on the Refused line :t1, 0, 669s
```

critical path: T1 (11.2 min) · peak width 1 · predicted build 11.2 min · predicted total ≈ 34.5 min

## guard

**Probe entry:** none (its tests call `guard_lex.split` and `guard_judge.main`)

### T1 redirect fd on the Refused line · Complexity 2 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/guard_types.py, skills/subagent-driven-development/scripts/guard_lex.py, skills/subagent-driven-development/scripts/guard_judge.py, docs/hooks.md, tests/scripts/test_guard_redirect_fd_1810.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 90 LOC, fast tests)
**Covers:** 1, 2, 3, 4
**Consumes:** guard_lex.split(text: str) -> list[Segment] (existing) · guard_judge.main(argv: list[str]) -> int (existing)
**Produces:** none (a `Redirect.fd` field and the printed Refused line)
**Review Focus:** lexer: `test_lex_fd_glued` (`a 2> b` gives fd "2", `a 10>b` fd "10", `a {fd}> b` fd "{fd}"), `test_lex_fd_not_glued` (`a 2 > b` keeps word "2" and fd "", `a"2"> b` and `a x2> b` give fd ""), `test_lex_fd_equality_unchanged` (`Redirect(">", "b", fd="2") == Redirect(">", "b")`); Refused line, with test_guard_rm_dir_421.py's fixture and `run_main` copied: `echo hi > src/a.py 2> err.log` gives `echo hi > src/a.py 2> err.log`, `echo hi > src/a.py 2>&1` gives `echo hi > src/a.py 2>&1`, `echo hi 2>&- > src/a.py` gives `echo hi 2>&- > src/a.py`, `echo hi >&2 > src/a.py` gives `echo hi >&2 > src/a.py`, `echo hi {fd}> src/a.py` gives `echo hi {fd}> src/a.py`, `echo hi &> src/a.py` and `echo hi > src/a.py` print as before
**Test code (verbatim):** tests/scripts/test_guard_redirect_fd_1810.py, written first from the cases above; each Refused case asserts `refused(lines) == [gj.REFUSED.format(<expected>)]`
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (`sl run_tests --fast tests/scripts/test_guard_redirect_fd_1810.py tests/scripts/test_guard_rm_dir_421.py tests/scripts/test_guard_lex.py`), 5 grep tests/scripts for pins of the old text (`> a > b`-style lines, `>& 1`) and run the guard test files that hold one, 6 docs clause
**Notes:** an fd duplicate is an `>&` or `<&` redirect whose target is all digits, digits then `-`, or `-`; it prints with no space between op and target. The docs clause goes after "naming the command it came from (none of that Bash call ran)" on the docs/hooks.md `block-coordinator-edits` bullet: "; a write redirect shows its fd number as written (`2> err.log`, `2>&1`, #1810)".

## Review Focus

- No verdict changes: the fd field is read only by `_seg_text`.
- A glued fd is the only fd: spaced, quoted or mixed words stay words.

## Self-review

Spec sections 1-4 map to T1; section 5 is out of scope; no placeholder; one task, no edge.
