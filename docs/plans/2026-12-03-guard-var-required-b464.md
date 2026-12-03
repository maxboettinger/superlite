# B464: guard reads `${VAR:?}` and names the two-call way out for a rewritten script (#1469)

**Goal:** the coordinator guard expands `${VAR:?}` and `${VAR:?msg}` with a known non-empty value like `${VAR}`, and the block for a script changed and run in one Bash call says so and names the next step.
**Architecture:** two small edits in `guard_judge.py`: the `VAR` pattern and `_expand`'s `sub` read the `:?` form; `_run_place` puts a reason in the unresolved word and `_hint` picks a new hint for it. Verdicts change only for the `:?` form with a known value.
**Tech stack:** Python 3 stdlib (re), pytest via `sl run_tests`.
**Spec:** .superlite/spec-b464.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_var_required_1469.py, docs/tools.md (append-only: add one row, never rewrite or reorder existing lines).
- Every new or changed line in guard_judge.py keeps the trailing `# O(...)` comment style.

Ruling: built inline (one task, three files), closed by a fresh fleet final reviewer (lead's ruling).
Ruling: a known empty value leaves `${VAR:?}` as written: the shell stops at that word, so the verdict is the unknown-target one, as before (lead's ruling).
Ruling: the message part is read only when it holds no quote, backslash, backtick, `$`, `{` or `}`; such a word stays unresolved, as before (lead's ruling).
Ruling: `${VAR?}` (no colon), `${VAR:-x}` and the other forms stay unresolved: not in the issue (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  W["word with VAR:? form"] --> E{"_expand: known, non-empty?"}
  E -- "yes" --> J["judge the real place"]
  E -- "no" --> U["unresolved, as before"]
  R["script run in the call that changed it"] --> P["_run_place: unknown + reason"] --> H["_hint: run it in the next Bash call"]
```

## File structure

- skills/subagent-driven-development/scripts/guard_judge.py: `VAR`, `_expand`, `CHANGED`, `CHANGED_HINT`, `_run_place`, `_hint`.
- tests/scripts/test_guard_var_required_1469.py: the tests.
- docs/tools.md: one row.

## Task graph

```mermaid
flowchart LR
  T1[guard var required and rewrite hint]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 guard var required and rewrite hint :t1, 0, 482s
```

critical path: T1 (8.0 min) · peak width 1 · predicted build 8.0 min · predicted total ≈ 25.3 min

## guard

**Probe entry:** none (a hook module; its tests call `judge` and `main`)

### T1 guard var required and rewrite hint · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_var_required_1469.py, docs/tools.md
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 110 LOC, fast tests)
**Covers:** 1, 2
**Consumes:** none
**Produces:** none (guard verdicts and block text)
**Review Focus:** path safety: `test_known_value_passes`, `test_known_value_inside_stays_refused`, `test_unset_is_unchanged`, `test_known_empty_is_unchanged`, `test_every_earlier_value_is_judged`, `test_odd_message_stays_unresolved`; block text: `test_rewritten_script_names_the_next_call`, `test_next_call_passes`, `test_other_unresolved_hint_is_unchanged`
**Test code (verbatim):** tests/scripts/test_guard_var_required_1469.py, written first from the tests named above: `S=/tmp/s; rm -f "${S:?}"/*` passes in both modes, also with `echo backlog.json`; `S=.superlite` gives kind protected; `S=src` gives kind code; unset and empty give the `?` verdict with the word `${S:?}/*`; a Python heredoc that rewrites .superlite/scratch/x.py followed by `python3 .superlite/scratch/x.py` exits 2 with `CHANGED_HINT` before `Unresolved word: .superlite/scratch/x.py: this call changed the script`
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 docs row
**Notes:** `_alternatives` already matches `${S` followed by `:`, so every earlier value of S is judged.

## Review Focus

- `${S:?}` must never pass where `${S}` is refused: same value checks (IFS split, glob value, several values), plus unresolved when the value is empty or unknown.
- The hint text is only text: a word that merely ends like the marker changes no verdict.

## Self-review

Both issue parts map to T1; no placeholder; one task, no edge.
