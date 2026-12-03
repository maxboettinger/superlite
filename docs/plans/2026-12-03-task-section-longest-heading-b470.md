# B470: sl task adds only the longest heading a task names (#1481)

**Goal:** a task that names `## Measurement snippet rules` gets that section alone, not also `## Snippet rules`; naming the short one gets the short one, naming both gets both.
**Architecture:** `task.referenced_sections` collects the mention spans of every `##`/`###` section heading on one normalised copy of the task text, then keeps a heading only when one of its mentions is not inside a longer heading's mention (main's ruling: longest heading name wins) and no other heading has exactly the mentioned text. No caller changes.
**Tech stack:** Python 3 stdlib (re), pytest via `sl run_tests`.
**Spec:** .superlite/spec-b470.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/task.py, tests/scripts/test_task_sections_1481.py, docs/tools.md (append-only: add one line at the end, never rewrite or reorder existing ones).
- Every new or changed line in task.py keeps the trailing `# O(...)` comment style.

Ruling: built inline (one task, three files), closed by a fresh fleet final reviewer (lead's ruling).
Ruling: longest heading name wins per mention: a mention inside a longer heading's mention does not count, one outside it does (main's ruling, applied per mention by the lead).
Ruling: every `##`/`###` heading outside task blocks counts as a name, also one `sl task` never prints (empty, skeleton, Global constraints); `#` and `####` and deeper do not, since a `####` text is printed only through its parent (lead's ruling).
Ruling: of two headings that differ only by the plural `s`, the one with exactly the mentioned text wins; two headings with the same text both count, as before (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  B["task block"] --> V["one normalised text, plus a same-length view without labels and code"]
  H["section headings"] --> M["mention spans per heading"]
  V --> M --> K{"a mention outside longer names and exact?"}
  K -- "yes" --> P["section printed"]
  K -- "no" --> D["section left out"]
```

## File structure

- skills/subagent-driven-development/scripts/task.py: `_views`, `_mentions`, `_named`, `referenced_sections`, the module docstring.
- tests/scripts/test_task_sections_1481.py: the tests.
- docs/tools.md: one line.

## Task graph

```mermaid
flowchart LR
  T1[longest heading name wins]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 longest heading name wins :t1, 0, 665s
```

critical path: T1 (11.1 min) · peak width 1 · predicted build 11.1 min · predicted total ≈ 32.3 min

## task

**Probe entry:** none (its tests call `referenced_sections`, `render` and `main`)

### T1 longest heading name wins · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/task.py, tests/scripts/test_task_sections_1481.py, docs/tools.md
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 120 LOC, fast tests)
**Covers:** 1, 2, 3
**Consumes:** none
**Produces:** none (the sections `sl task` prints)
**Review Focus:** boundaries: `test_only_the_named_one`, `test_both_named`, `test_short_name_outside_the_long_one`, `test_one_word_heading_inside_a_longer_name`, `test_code_span_in_the_longer_name`, `test_plural_pair`, `test_partial_overlap_keeps_both`, `test_same_text_twice_keeps_both`, `test_nested_headings`, `test_heading_that_prints_nothing_still_claims`
**Test code (verbatim):** tests/scripts/test_task_sections_1481.py, written first from the tests named above: with `## Snippet rules` and `## Measurement snippet rules`, `**Plan sections:** Measurement snippet rules` gives only the long section, `**Plan sections:** Snippet rules` only the short one, both names give both
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 docs line
**Notes:** the text view keeps its case and is matched case-insensitively, so spans of both views share offsets.

## Review Focus

- A section named today by its own words must still be printed: one mention outside every longer name is enough.
- The one-word rules (explicit forms, own case outside labels and inline code) keep their results.

## Self-review

All three spec sections map to T1; no placeholder; one task, no edge.
