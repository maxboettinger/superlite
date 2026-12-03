# B460: the fixer agents carry the package reviewer's scratch rule (#1462)

**Goal:** agents/fixer-opus.md, fixer-sonnet.md and fixer-sonnet-high.md each carry the package reviewer's `- Scratch:` rule line (#1458), so a fixer's copied manifest, virtualenv, script or log goes under `.superlite/scratch/<NAME>/` and never stays untracked in the shared run root, where it stops the checker's command checks.
**Architecture:** prompt text only: one new rule bullet per fixer file, right after its `- Experiments:` bullet; one new pin test.
**Tech stack:** Markdown agent files, Python 3 stdlib pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-03-fixer-scratch-rule-b460.md (this file, section Design; issue #1462).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: agents/fixer-opus.md, agents/fixer-sonnet-high.md, agents/fixer-sonnet.md, tests/scripts/test_fixer_scratch_1462.py. Never edit agents/package-reviewer.md (its line is the source the new test reads), pyproject.toml (B416), commit_task.py (B457), golden_seal.py (B461), docs/fleet.md or fleet_state.py (B462).
- Edit the agent files with exact-match `Edit` calls only (one insertion per file); every other line of each file stays byte-identical.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b460-fixer-scratch-rule/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Issue #1462: the fixers have no `- Scratch:` line (#1458); add the package reviewer's line to each. The reviewer's line (agents/package-reviewer.md:31) holds one clause that names a rule the fixers lack: "one that needs the reviewed checkpoint, in a `mutate start` tree (the `Mutation checks:` rule)". The fixers' own rule for a tree of an older version is `- Experiments:` (a throwaway `git worktree add --detach` under `.build/`) and their `Reviewed version:` line names the checkpoint. So the fixer line is the reviewer's line word for word with that one clause replaced by "one that needs the reviewed version, in an experiment worktree of the `Reviewed version:` checkpoint (the `Experiments:` rule)". NAME as for `--worker` resolves through the fixers' existing rule (the brief's name, else `fix-<first finding id>`); `DONE_WITH_CONCERNS` is a fleet status (fleet_report.STATUSES).

Ruling: the fixer line swaps the reviewer's `mutate start` / `Mutation checks:` clause for the fixers' `Experiments:` worktree of the `Reviewed version:` checkpoint, because a verbatim copy would point at a rule the fixer files do not have; every other word stays the reviewer's (lead's ruling).
Ruling: the line goes right after each fixer's `- Experiments:` bullet (the shared-tree rule it extends, whose `shared tree:` report line it continues), before `- For each finding:`; no existing pin checks that neighbour (lead's ruling).
Ruling: the pin test derives the fixer line from package-reviewer.md's `- Scratch:` line with the one clause replaced, so the two copies cannot drift apart silently (lead's ruling).
Ruling: layers unit only: no evals case loads a fixer agent (evals/ holds routing and brainstorm cases) and no code changes (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  PR["agents/package-reviewer.md - Scratch: line"] -->|"clause swapped"| FX["fixer-opus / fixer-sonnet / fixer-sonnet-high - Scratch: line"]
  FX --> CK["checker command checks see a clean git status"]
```

## File structure

- agents/fixer-opus.md, agents/fixer-sonnet.md, agents/fixer-sonnet-high.md: one new `- Scratch:` bullet after `- Experiments:` (T1).
- tests/scripts/test_fixer_scratch_1462.py: pins the line, its place and its derivation from the reviewer's line (T1).

## Task graph

```mermaid
flowchart LR
  T1[fixer scratch rule]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 fixer scratch rule :t1, 0, 279s
```

critical path: T1 (4.7 min) · peak width 1 · predicted build 4.7 min · predicted total ≈ 18.1 min

## Fixer rules

### T1 fixer scratch rule · Complexity 1 (O-1) · Est. context 30k
**Owns:** agents/fixer-opus.md, agents/fixer-sonnet.md, agents/fixer-sonnet-high.md, tests/scripts/test_fixer_scratch_1462.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 60 LOC, fast tests)
**Covers:** Design
**Consumes:** agents/package-reviewer.md `- Scratch:` line (existing)
**Produces:** none (prompt text and its pin test)
**Review Focus:** `test_fixer_scratch_line_is_the_reviewers_with_the_fixer_clause`, `test_fixer_scratch_after_experiments`, `test_fixer_scratch_names_no_reviewer_only_rule`; tests/scripts/test_fixer_red_run_b59.py, test_docs_764_git_env.py, test_worker_format_own_files_568.py, test_reviewer_scratch_1458.py stay green
**Test code (verbatim):**
```python
"""B460: the fixers keep their scratch out of the shared tree, as the package reviewer does (#1462)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REVIEWER = ROOT / "agents" / "package-reviewer.md"
FIXERS = ("agents/fixer-opus.md", "agents/fixer-sonnet.md", "agents/fixer-sonnet-high.md")
REVIEWER_CLAUSE = "one that needs the reviewed checkpoint, in a `mutate start` tree (the `Mutation checks:` rule)"
FIXER_CLAUSE = (
    "one that needs the reviewed version, in an experiment worktree of the "
    "`Reviewed version:` checkpoint (the `Experiments:` rule)"
)


def lines(path):
    return path.read_text(encoding="utf-8").splitlines()


def fixer_line():
    found = [line for line in lines(REVIEWER) if line.startswith("- Scratch:")]
    assert len(found) == 1
    assert found[0].count(REVIEWER_CLAUSE) == 1
    return found[0].replace(REVIEWER_CLAUSE, FIXER_CLAUSE)


def test_fixer_scratch_line_is_the_reviewers_with_the_fixer_clause():
    line = fixer_line()
    for rel in FIXERS:
        ls = lines(ROOT / rel)
        assert ls.count(line) == 1, rel
        assert len([each for each in ls if each.startswith("- Scratch:")]) == 1, rel


def test_fixer_scratch_after_experiments():
    line = fixer_line()
    for rel in FIXERS:
        ls = lines(ROOT / rel)
        at = ls.index(line)
        assert ls[at - 1].startswith("- Experiments:"), rel
        assert ls[at + 1].startswith("- For each finding:"), rel


def test_fixer_scratch_names_no_reviewer_only_rule():
    for rel in FIXERS:
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "mutate start" not in text, rel
        assert "`Mutation checks:`" not in text, rel
        assert sum(each.startswith("- Experiments:") for each in text.splitlines()) == 1, rel
        assert "`Reviewed version:`" in text, rel
```
**Steps:** 1 write the test file above, 2 run it: FAIL (two tests fail: the line is in no fixer file yet), 3 in each of the three fixer files insert the line `fixer_line()` returns (the reviewer's `- Scratch:` line from agents/package-reviewer.md with REVIEWER_CLAUSE replaced by FIXER_CLAUSE, exactly as written in the test) as its own line directly after the `- Experiments:` line, 4 run the new file plus tests/scripts/test_fixer_red_run_b59.py, test_docs_764_git_env.py, test_worker_format_own_files_568.py, test_reviewer_scratch_1458.py: PASS
**Notes:** copy the reviewer's line from the file, never retype it; the only change is the one clause. The three fixer files share every rule line, so the inserted text is identical in all three.

## Review Focus

- prompt wording (doc): the fixer line equals the reviewer's except the one clause; the clause names only rules the fixer files have (`Experiments:`, `Reviewed version:`); placement after `- Experiments:`.
**Probe entry:** none (agent prompt text; the cases are the named tests above)

## Self-review

The issue's one requirement (the line in each fixer file) maps to T1; no placeholders; one task, so no shared files; existing fixer pins named as regression guards.
