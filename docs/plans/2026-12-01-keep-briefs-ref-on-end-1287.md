# B394: orchestrator end keeps briefs/ref (#1287)

**Goal:** `sl orchestrator end` leaves `.superlite/briefs/ref/` in the worktree next to `lead.md` and `lead-build.md`, so every copied reference the lead brief's standing note names still exists after `end`, until the worktree is removed at ship.
**Architecture:** `orchestrator.KEEP_BRIEFS` gains `"ref"`; `end` already skips every `briefs/` entry whose name is in KEEP_BRIEFS, so the folder stays in place and is not counted as moved; the #791 test file gets the new name and two tests.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1287 ("Expected. As long as `lead.md` stays in the worktree, the `briefs/ref/` copies it names stay too, until the worktree is removed at ship. Suggested fix. Add `ref` to `KEEP_BRIEFS` (or copy it into the archive instead of moving it), and add a test that runs `end` on a lead brief with a copied reference.")
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/orchestrator.py, tests/scripts/test_orchestrator_end_lead_brief_791.py. Never edit any other file (another batch owns guard_tools.py and tests/scripts/test_guard_link_alias_1263.py).
- Every code line in `skills/subagent-driven-development/scripts/*.py` carries the trailing `# O(...)` complexity comment the existing lines carry; stdlib only.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b394-keep-briefs-ref-on-end/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today `end` moves every `briefs/` entry but `lead.md` and `lead-build.md` into the run archive, `briefs/ref/` included, while the kept lead.md's standing note names the copies under `briefs/ref/` (#1067).

Ruling: add `ref` to KEEP_BRIEFS (main's ruling for #1287), not a copy into the archive: the copies are read-only references written once per batch by `backlog_brief.note_refs`, never per run, like lead.md.
Ruling: `ref` is kept whether or not lead.md exists (lead's ruling, because only `note_refs` writes `briefs/ref/`, and it writes it together with the lead brief; a run folder without a lead brief has none).
Ruling: a `briefs/` holding only kept entries (lead.md plus ref/) gives the nothing-to-end line and makes no archive, as #791 rules for lead.md alone (lead's ruling).
Ruling: docs need no change: docs/tools.md and docs/fleet.md do not list the kept briefs (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  N["backlog_brief.note_refs"] --> R["wt/.superlite/briefs/ref/ copies"]
  N --> L["briefs/lead.md standing note names the copies"]
  E["orchestrator.end(sd)"] -->|"moves entries not in KEEP_BRIEFS"| A["runs/<time>/briefs/"]
  E -.->|"keeps lead.md, lead-build.md, ref"| R
```

## File structure

- skills/subagent-driven-development/scripts/orchestrator.py: `KEEP_BRIEFS` (T1).
- tests/scripts/test_orchestrator_end_lead_brief_791.py: T1's tests.

## Task graph

```mermaid
flowchart LR
  T1[keep briefs/ref on end]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 keep briefs/ref on end :t1, 0, 178s
```

critical path: T1 (3.0 min) · peak width 1 · predicted build 3.0 min · predicted total ≈ 9.5 min

## orchestrator

**Probe entry:** `orchestrator.end(sd)` on a run folder whose `briefs/` holds lead.md, a `ref/` copy and one run brief.

### T1 keep briefs/ref on end · Complexity 2 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/orchestrator.py, tests/scripts/test_orchestrator_end_lead_brief_791.py
**Components:** 1
**LOC owned:** 45
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1 min (1 component, about 45 LOC, fast tests)
**Consumes:** none
**Produces:** orchestrator.KEEP_BRIEFS: tuple[str, ...]
  e.g. orchestrator.KEEP_BRIEFS -> ("lead.md", "lead-build.md", "ref")
**Review Focus:** regression: run briefs (T1.md, fix-*.md, research/) still move; `ref` is not counted in the moved number; a briefs/ of lead.md plus ref/ only makes no archive
**Test code (tests):** in tests/scripts/test_orchestrator_end_lead_brief_791.py, keep the existing imports and helpers (`briefs`, `run_dirs`); add `import pytest` only if a test needs it.
- `test_kept_names` (change): `assert orchestrator.KEEP_BRIEFS == ("lead.md", "lead-build.md", "ref")`.
- `test_end_keeps_the_copied_references_the_lead_brief_names(tmp_path, monkeypatch)` (new): `tmp = tmp_path.resolve()`; `home = tmp / "home"`; `monkeypatch.setenv("HOME", str(home))`; `other = home / "github" / "other" / "docs"`, `other.mkdir(parents=True)`, `(other / "spec.md").write_text("spec\n", encoding="utf-8")`; `wt = tmp / "wt"`; `sd = wt / ".superlite"`; `sd.mkdir(parents=True)`; `(sd / "pool.json").write_text("{}", encoding="utf-8")`; `note, _ = bb.note_refs(f"Read {other}/spec.md first.", wt)`; `copy = sd / "briefs" / "ref" / "github" / "other" / "docs" / "spec.md"`; `assert note == f"Read {copy} first."`; then `briefs(sd, **{"lead.md": f"# Lead brief\n{bb.NOTE_HEAD}\n    {note}\nEnd.\n", "T1.md": "t\n"})`; `line = orchestrator.end(sd)`; assert `line.startswith("orchestrator: run ended; 2 files moved to ")` (pool.json and briefs); `copy.read_text(encoding="utf-8") == "spec\n"`; `sorted(p.name for p in (sd / "briefs").iterdir()) == ["lead.md", "ref"]`; `(dest,) = run_dirs(sd)`; `(dest / "briefs" / "T1.md").read_text(encoding="utf-8") == "t\n"`; `not (dest / "briefs" / "ref").exists()`; `findings.standing_note(sd) == [bb.NOTE_HEAD, f"    {note}"]`.
- `test_end_with_only_the_lead_brief_and_ref_ends_nothing(tmp_path)` (new): `sd = tmp_path / ".superlite"`; `briefs(sd, **{"lead.md": "lead\n", "ref__github__x__a.md": "a\n"})`; `line = orchestrator.end(sd)`; `line.startswith("orchestrator: nothing to end in ")`; `(sd / "briefs" / "ref" / "github" / "x" / "a.md").read_text(encoding="utf-8") == "a\n"`; `(sd / "briefs" / "lead.md").is_file()`; `not (sd / "runs").exists()`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_orchestrator_end_lead_brief_791.py --task T1`), 3 implement as Notes say, 4 run: PASS, then also `tests/scripts/test_orchestrator_end_summaries.py tests/scripts/test_orchestrator_worktree_guard.py tests/scripts/test_backlog_note_refs_1067.py --task T1`: PASS.
**Notes:**
- orchestrator.py line 58: `KEEP_BRIEFS = ("lead.md", "lead-build.md", "ref")`, its comment becomes `# the lead's own briefs and the standing note's copies in ref/ outlive \`end\` (#791, #1287) | O(1)`; change nothing else in `end`.
- The new test calls the existing `backlog_brief.note_refs(note, wt) -> (note, lines)` (#1067) to make the copy.
- The module docstring of the test file becomes `"""#791, #1287: orchestrator end archives the run's briefs but leaves the lead's own briefs and briefs/ref/ in briefs/."""`.

## Review Focus

- orchestrator (library): categories regression. Cases: T1's Review Focus; `end` without a lead brief still moves a `T1.md` (existing `test_end_without_lead_brief_still_moves_briefs`).

## Self-review

Coverage: #1287's "the briefs/ref/ copies lead.md names stay" is `test_end_keeps_the_copied_references_the_lead_brief_names`; the issue's requested test (end on a lead brief with a copied reference) is that test. No placeholders. No edges. Measurable fields set.
