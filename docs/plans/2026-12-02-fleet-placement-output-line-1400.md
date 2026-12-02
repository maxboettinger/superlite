# B434: fleet_placement reads Output: lines with fleet_roles.output_line (#1400)

**Goal:** placement (`fleet_placement.local_only`) reads a brief's `Output:` path with `fleet_roles.output_line`, the parser spawn uses, so a brief with `**Output**: <path>` (or any other form spawn accepts) keeps its worker local as a bare `Output:` line does.
**Architecture:** fleet_placement.py only: drop the module constant `OUTPUT`, import `fleet_roles`, and in `local_only` take the Output candidate from `fleet_roles.output_line(text)[0]` instead of `OUTPUT.finditer(text)`. The NAMED scan of existing files is unchanged.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1400.md (issue #1400).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/fleet_placement.py and the new tests/scripts/test_fleet_placement_output_1400.py. Never edit fleet_roles.py, fleet.py, fleet_io.py, commit_task.py, backlog_run.py or any other file another batch holds.
- `local_only(sd, project, brief)` keeps its signature, its return shape (a list of project-relative or absolute path strings) and its never-raise contract (any failure returns `[str(brief)]`).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b434-fleet-placement-reads-output-lines/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today `local_only` collects `[m.group(1).rstrip(".,;:)`*") for m in OUTPUT.finditer(text)]`, where `OUTPUT = ^\s*(?:[-*]\s+)?\**Output:\**\s*`?([^`\s]+)`. That regex misses `**Output**:`, `__Output__:`, `+`/`>`/numbered list markers and quoted paths, all of which `fleet_roles.output_line` (B417, #1363) accepts; it also reads every labelled line, while spawn grants the worker's one Edit path from the first.
Fix: `path, _ = fleet_roles.output_line(text)`; the candidate list starts as `[path] if path else []`; the rest of `local_only` (NAMED scan, own-brief exclusion, git check-ignore, run-folder test) is unchanged. `OUTPUT` is deleted; `re` stays (NAMED). `import fleet_roles  # noqa: E402 | O(1)` joins the other script imports below the sys.path line. The module docstring's #1177 line says the Output: path is read as spawn reads it (`fleet_roles.output_line`, #1400).

Ruling: only the first labelled `Output:` line counts (because spawn grants the worker's Edit rule from that line alone, and the issue asks that placement and spawn read the brief the same way; a later labelled line naming an existing file is still caught by the NAMED scan) (lead's ruling).
Ruling: a labelled line without a path contributes no candidate (because `output_line` returns no path for it and spawn refuses such a brief before placement matters) (lead's ruling).
Ruling: .superlite/test-cmd.json gains "pythonpath": ["skills/subagent-driven-development/scripts"] for commit_task's import check (lint PYTHONPATH warning; run-local, not committed; as B1323 did) (lead's ruling).
Ruling: docs/fleet.md is not edited (because it never names placement's Output regex; B417's follow-up for the accepted Output forms stays with the batch that holds docs/fleet.md) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  B["brief text"] --> O["fleet_roles.output_line(text)"]
  B --> N["NAMED scan: existing files"]
  O --> C["candidates"]
  N --> C
  C --> G["git check-ignore / run-folder test"]
  G --> L["local_only result"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet_placement.py: import fleet_roles, drop OUTPUT, read the Output path with output_line in local_only, docstring line (T1).
- tests/scripts/test_fleet_placement_output_1400.py: the tests below (T1).

## Task graph

```mermaid
flowchart LR
  T1[placement reads Output via output_line]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 placement reads Output via output_lin :t1, 0, 554s
```

critical path: T1 (9.2 min) · peak width 1 · predicted build 9.2 min · predicted total ≈ 25.7 min

## Placement

### T1 placement reads Output via output_line · Complexity 2 (O-1) · Est. context 28k
**Owns:** skills/subagent-driven-development/scripts/fleet_placement.py, tests/scripts/test_fleet_placement_output_1400.py
**Components:** 1
**LOC owned:** 45
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 45 LOC, fast tests)
**Covers:** 1, 2, 3
**Consumes:** none
**Produces:** local_only(sd, project, brief) -> list[str] (unchanged signature; Output path read by output_line)
**Review Focus:** `test_bold_label_output_keeps_worker_local`: `**Output**: .superlite/research/x.md` keeps an implementer local with the #1177 stderr line; `test_placement_reads_the_line_spawn_reads`: eight label forms give exactly output_line's path; `test_only_the_first_output_line_counts`: a second labelled line is not a candidate; `test_placement_has_no_output_regex_of_its_own`: `fleet_placement.OUTPUT` is gone.
**Test code (verbatim):**
```python
"""fleet_placement reads a brief's Output: line with fleet_roles.output_line, as spawn does (#1400)."""
import sys

import pytest
from test_fleet_placement import env, workers  # noqa: F401 (env is the fixture)
from test_fleet_placement_ignored_1177 import LINE
from test_fleet_placement_ignored_1177 import setup as brief_at
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet_placement as fp  # noqa: E402
import fleet_roles  # noqa: E402


def test_bold_label_output_keeps_worker_local(env, capsys):
    b = brief_at(env, "**Output**: .superlite/research/x.md\n")
    assert fp.local_only(env.sd, env.proj, b) == [".superlite/research/x.md"]
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0, brief=b) is None
    assert LINE(".superlite/research/x.md") in capsys.readouterr().err


@pytest.mark.parametrize("line", [
    "Output: .superlite/research/a.md",
    "**Output**: `.superlite/research/b.md`",
    "__Output__: .superlite/research/c.md (the answer)",
    "1. Output: .superlite/research/d.md",
    "> Output: \".superlite/research/e.md\"",
    "+ **Output:** .superlite/research/f.md.",
    "Output: none",
    "**Output**:",
])
def test_placement_reads_the_line_spawn_reads(env, line):
    b = brief_at(env, line + "\n")
    path, _ = fleet_roles.output_line(b.read_text())
    assert fp.local_only(env.sd, env.proj, b) == ([path] if path else [])


def test_only_the_first_output_line_counts(env):
    b = brief_at(env, "Output: src/out.md\nOutput: .superlite/research/second.md\n")
    assert fp.local_only(env.sd, env.proj, b) == []


def test_placement_has_no_output_regex_of_its_own():
    assert not hasattr(fp, "OUTPUT")
```
**Steps:** 1 write the test file, 2 run it: FAIL (the bold, underscore, numbered, quote, plus-marker, first-line and no-OUTPUT cases), 3 implement, 4 run it and tests/scripts/test_fleet_placement_ignored_1177.py tests/scripts/test_fleet_placement.py: PASS
**Notes:** existing helper: `fleet_roles.output_line(text: str) -> tuple[str | None, str | None]` (fleet_roles.py, 1.7.28), e.g. `output_line("**Output**: a/b.md")` -> `("a/b.md", None)`, `output_line("Output: none")` -> `(None, "Output: none")`, `output_line("no label")` -> `(None, None)`. Keep the existing `tok.rstrip(".")`-style cleanup out of the Output candidate: output_line already strips quotes, backticks and trailing `.,;:`. The `# O(...)` comment on each changed line follows the file's style.

## Review Focus

App type: library/CLI script (no runnable UI). Categories: parsing parity, never-raise contract.
**Probe entry:** none (pure function, covered by unit tests).

## Self-review

Coverage: spec 1-3 map to T1. No placeholders. Consumes matches fleet_roles.output_line as shipped in 1.7.28. One task, no edges.
