# B496: a fixer's finding keeps its ledger fingerprint; docs/tools.md names PLAN GAP (#1548, #1549)

**Goal:** `findings route` takes a report finding's `fp` (copied by the fixer from its brief line) as that finding's fingerprint when the ledger already holds it for the same file, so a fixer's unquoted `missing seam:` rewrite keeps the original finding's id, tier and dismiss target (#1549); the fix brief tells fixers to copy it; docs/tools.md's `findings` row names the PLAN GAP stderr line and the carried fingerprint (#1548).
**Architecture:** one change in findings.py: `collect` keeps a well-formed `fp` of a report finding, `_screen` uses it when `_newest(rows, fp)` is a row of the same file, else the computed fingerprint as today. One appended sentence in the fix brief (`shared_lines`), one in the module docstring, one appended clause pair in docs/tools.md.
**Tech stack:** Python 3 stdlib (findings.py), Markdown (docs/tools.md), pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-09-findings-carried-fp-b496.md (this file, section Design; issues #1548 and #1549).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: docs/tools.md, skills/subagent-driven-development/scripts/findings.py and the new test file tests/scripts/test_findings_carried_fp_1549.py. No other file changes.
- These tests stay green unchanged: tests/scripts/test_findings_plan_gap_1522.py, test_fixing_missing_seam_1522.py, test_findings_route.py, test_findings_reroute_1155.py, test_findings_screen.py, test_findings_brief_603.py, test_findings_brief_text_1243.py, test_fixer_red_brief_b65.py.
- No formatter runs on any file (B416; superlite names no format command).
- Standing note from main: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b496-findings-plan-gap-docs-fp/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Today `_screen` sets `f["fp"] = fc.fingerprint(file, quote, problem)` for every report finding. An unquoted finding is fingerprinted by its problem text, so a fixer's `missing seam: ...` rewrite of an unquoted finding gets a new fingerprint: its `PLAN GAP` line prints id `-`, and `findings dismiss` of that fingerprint leaves the original routed row open, so the next review's repeat raises it one tier. Every fix brief line already ends ` fp: <fp>` (`finding_line`).

**Carried fingerprint (findings.py).**
- `collect`: a report item's `fp` is kept as the finding's `fp` when it is a string that, stripped and lowercased, matches `^[0-9a-f]{10}$`; any other value (missing, int, wrong length, non-hex) leaves no `fp` key.
- `_screen`: `own = fc.fingerprint(f["file"], f.get("quote", ""), f["problem"])`; a carried `fp` replaces `own` only when `_newest(rows, carried)` is not None and that row's `file` equals the finding's `file`; otherwise `f["fp"] = own`. Everything after (merge, DISMISSED, PLAN GAP, re-route, repeat) runs unchanged on the chosen fingerprint, so a carried gap keeps the routed row's id and tier, a dismissed carried fingerprint drops the finding, and an ordinary NOT_FIXED with a carried fingerprint is a repeat one tier up.
- Quote verification is unchanged: an `FR...` finding still needs its quote, and a moved quote still corrects the line.

**Fix brief sentence (S1).** In `shared_lines`, the list element that ends `(a plan gap the coordinator rules on).` gains one space and:

```text
A finding you report open keeps its brief line's file and copies that line's `fp:` value into its JSON finding as `"fp"`, so `findings route` matches it to the finding it reports on (#1549).
```

**Docstring (S2).** The module docstring line `(to add `--also` files) keeps its id and tier.` gains one space and:

```text
A report finding's `fp` (a fixer copies its brief line's `fp:`) is its fingerprint when a routed, plan-gap or dismissed ledger row of the same file holds it; otherwise the file and quote (the problem text when unquoted) make it.
```

**docs/tools.md (S3).** The `findings` row (the line starting `` | `findings` | ``) ends `` `fixed (file gone)` (#1382) |``; insert this text right before its final ` |`:

```text
; a finding whose problem starts `missing seam:` (a fixer's plan gap) prints `PLAN GAP <fp> <id> ...` on stderr, gets no brief and keeps its tier, and `findings dismiss <fp> --ruling "deferred: ..."` records a deferred fix as well as a ruled no-defect (#1522); a report finding's `fp` (a fixer copies its brief line's `fp:`) is its fingerprint when a routed, plan-gap or dismissed row of the same file holds it, so a rewritten unquoted finding keeps its id and `findings dismiss` closes the original (#1549)
```

Ruling: the carried `fp` counts only when a routed, plan-gap or dismissed ledger row of the same file holds it, so a report cannot attach to, or silence by dismissal, another file's finding, and a stale or invented fingerprint falls back to today's computed one (lead's ruling).
Ruling: the carried `fp` applies to every report finding, not only `missing seam:` ones: an ordinary NOT_FIXED with a carried fingerprint becomes a repeat one tier up, the escalation a quoted finding already gets (lead's ruling). (superseded)
Ruling: an ordinary report finding with a carried `fp` follows the existing repeat rules on that fingerprint: one tier up (at most 3) after a routed row, the gap's tier after a plan-gap row, id and tier kept on a re-route of an already routed report (lead's ruling, plan pass astra-5, sol-6).
Ruling: the fix brief is the operative text for the copy rule; agents/fixer-*.md, fixing.md and fleet_report's JSON template stay unchanged, as B198 ruled for the brief's Verify line (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  B["fix brief line ... fp: X (finding_line)"] --> FX["fixer JSON finding with fp X"]
  FX --> C["collect keeps a well-formed fp"]
  C --> S{"_newest(rows, X) is a row of the same file?"}
  S -- yes --> K["fingerprint X: id, tier, dismiss target kept"]
  S -- no --> O["computed fingerprint, as today"]
  K --> R["DISMISSED / PLAN GAP / repeat / route"]
  O --> R
```

## File structure

- skills/subagent-driven-development/scripts/findings.py: `collect` keeps the carried fp, `_screen` chooses it, S1 in `shared_lines`, S2 in the docstring (T1).
- tests/scripts/test_findings_carried_fp_1549.py: route behaviour with a carried fp and the S1 sentence (T1).
- docs/tools.md: S3 in the `findings` row (T1).

## Task graph

```mermaid
flowchart LR
  T1[findings route uses a carried fingerprint]
  T2[carried fp after verification, per-fp dedup, S3b]
  %% taskgraph
  T1 --> T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 findings route uses a carried fingerp :t1, 0, 1076s
  T2 carried fp after verification per-fp :t2, 1076, 1070s
```

critical path: T1 → T2 (35.8 min) · peak width 1 · predicted build 35.8 min · predicted total ≈ 66.8 min

## Findings route

### T1 findings route uses a carried fingerprint · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/findings.py, tests/scripts/test_findings_carried_fp_1549.py, docs/tools.md
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 110 LOC, fast tests)
**Covers:** Design
**Consumes:** findings.collect(reports: list[str], root: Path) -> list[dict[str, Any]] (existing) · findings._screen (existing) · findings._newest(rows: list[dict[str, Any]], fp: str) -> dict[str, Any] | None (existing) · findings.route (existing) · findings.dismiss(sd: Path, fp: str, ruling: str) -> tuple[int, str] (existing) · findings.shared_lines (existing) · finding_check.fingerprint(file, quote, problem="") -> str (existing)
**Produces:** none (route behaviour and brief text; no new public name)
**Review Focus:** state (a carried fp is used only for a same-file routed, plan-gap or dismissed row; a malformed, unknown or other-file fp falls back; DISMISSED still wins; an ordinary carried finding is a repeat one tier up); text (S1, S2, S3 in place, once each): every test below
**Test code (contracts):** new tests/scripts/test_findings_carried_fp_1549.py, built like tests/scripts/test_findings_plan_gap_1522.py (`from test_findings_route import f, run`; `f(file, line, tier, problem, fix, quote)`; plan T1 owns src/a.py, T2 owns src/b.py); `GAP = "missing seam: parse() has no public entry; evidence: probe p3 raised KeyError"`; round one routes a report labelled `R1` with `f("src/a.py", 3, 1, "p wrong", "x", "")` (unquoted) as F-T1-1, `FP0 = fc.fingerprint("src/a.py", "", "p wrong")`; a carried finding is the `f(...)` dict plus `{"fp": FP0}`:
- `test_unquoted_gap_with_carried_fp_keeps_id_and_tier`: round one at tier 2 instead of 1; a report `F-T1-1` with `f("src/a.py", 3, 1, GAP, "", "") | {"fp": FP0}`: `route` returns no `fixer` line; exactly one stderr `PLAN GAP` line, starting `PLAN GAP {FP0} F-T1-1 src/a.py:3`; the newest ledger row of FP0 has state `plan-gap`, id `F-T1-1`, tier 2.
- `test_dismissing_the_carried_gap_drops_a_later_repeat`: after the gap above (tier 1), `findings.dismiss(sd, FP0, "deferred: missing seam parse()") == (0, f"dismissed {FP0}")`; then a report `R2` with `f("src/a.py", 3, 1, "p wrong", "x", "")` routes to `[]` and stderr holds `DISMISSED {FP0}`.
- `test_carried_fp_is_normalized`: the carried value `" " + FP0.upper() + " "` gives the same `PLAN GAP {FP0} F-T1-1` line.
- `test_unknown_carried_fp_falls_back`: carried `"0123456789"` (in no ledger row): the PLAN GAP line starts `PLAN GAP {fc.fingerprint("src/a.py", "", GAP)} - src/a.py:3`.
- `test_malformed_carried_fp_is_ignored`: for each of `"abc"`, `12345`, `None`, `FP0 + "0"`, `"zzzzzzzzzz"` in a fresh run fixture (parametrize): no exception, the PLAN GAP line names the computed fingerprint, not FP0.
- `test_carried_fp_of_another_file_is_ignored`: round one also routes `f("src/b.py", 4, 1, "q wrong", "y", "")` (FPB); `findings.dismiss(sd, FPB, "no defect")`; a report `R2` with `f("src/a.py", 7, 1, "new bug", "z", "") | {"fp": FPB}` routes one `fixer tier=sonnet` line for task T1, and stderr holds no `DISMISSED {FPB}`.
- `test_ordinary_carried_finding_is_a_repeat`: a report `F-T1-1` with `f("src/a.py", 3, 1, "still wrong after the fix", "x", "") | {"fp": FP0}`: one `fixer tier=sonnet-high` line, and its brief's finding line holds `repeat of F-T1-1` and ends `fp: {FP0}`.
- `test_fix_brief_carries_the_fp_sentence`: S1 (exact text of the Design) appears exactly once in `"\n".join(findings.shared_lines("/abs/sl"))`, on the line that also holds `(a plan gap the coordinator rules on).`, right after it and one space; `len(findings.shared_lines("/abs/sl"))` is the same number as before the edit (measure it first).
- `test_docstring_and_tools_row_name_the_carried_fp`: `findings.__doc__` holds S2 exactly once; the docs/tools.md line starting `` | `findings` | `` holds S3 and ends with S3 + `" |"`.
**Steps:** 1 write the test file, 2 run it: FAIL (keep the red summary line), 3 implement `collect` and `_screen` as the Design says, append S1 and S2 (exact-match Edit), insert S3 in docs/tools.md, 4 run tests/scripts/test_findings_carried_fp_1549.py plus the tests the Global constraints name: PASS.
**Notes:** S1, S2 and S3 are the text blocks of this plan's `## Design`; copy them byte for byte. finding_check.py and fleet_report.py stay unchanged (fleet_report passes a JSON finding's extra keys through). Keep the `# O(...)` comment on every new code line, as the file does. Run no formatter.

## Plan pass fixes

Design, round 2 (plan pass, astra and sol): the carried value must not reach the ledger before it is checked, `collect`'s early dedup must not drop a second carried fingerprint, the dismiss test must use the printed fingerprint, and S3 overstated the id claim.

- `collect` keeps a well-formed carried value under the key `cfp` (never `fp`), and its dedup key becomes `(file, line, problem, cfp or "")`, so two findings that differ only in their carried fingerprint both reach `_screen`.
- `_screen` pops `cfp` first thing, before quote verification; an unverified finding is ledgered with its computed fingerprint only. After verification `f["fp"]` is the carried value when `_newest(rows, carried)` is a row of the same file, else the computed one (T1's rule, unchanged).
- S3b replaces the whole S3 clause pair T1 inserted in the docs/tools.md `findings` row (from `; a finding whose problem starts` up to `(#1549)`):

```text
; a finding whose problem starts `missing seam:` (a fixer's plan gap) prints `PLAN GAP <fp> <id> ...` on stderr, gets no brief and keeps its tier, and `findings dismiss <fp> --ruling "deferred: ..." --plan PLAN` with that line's fp records a deferred fix as well as a ruled no-defect (#1522); a verified report finding's `fp` (a fixer copies its brief line's `fp:`) is its fingerprint when a routed, plan-gap or dismissed row of the same file holds it, so a rewritten unquoted plan gap keeps the original's id and tier and its dismissal closes the original, and an ordinary repeat follows the repeat rules above (#1549)
```

### T2 carried fp after verification, per-fp dedup, S3b · Complexity 3 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/findings.py, tests/scripts/test_findings_carried_fp_1549.py, docs/tools.md
**Components:** 2
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 90 LOC, fast tests)
**Covers:** "Plan pass fixes"
**Consumes:** findings.collect(reports: list[str], root: Path) -> list[dict[str, Any]] (existing) · findings._screen (existing) · findings._newest(rows: list[dict[str, Any]], fp: str) -> dict[str, Any] | None (existing) · findings.route (existing) · findings.dismiss(sd: Path, fp: str, ruling: str) -> tuple[int, str] (existing) · finding_check.load (existing)
**Produces:** none (route behaviour and docs text; no new public name)
**Review Focus:** state (an unverified finding never writes a carried fp to the ledger; two carried fps on one file, line and problem both survive; the dismiss path uses the printed fp; a carried ordinary repeat after a gap keeps the gap's tier); text (S3b replaces S3 whole, once): every test below
**Test code (contracts):** in tests/scripts/test_findings_carried_fp_1549.py (T1's fixtures and names: `GAP`, round one `R1` with `f("src/a.py", 3, 1, "p wrong", "x", "")` as F-T1-1, `FP0`):
- `test_dismissing_the_carried_gap_drops_a_later_repeat` (rewrite T1's test of that name): after the carried gap report, take the fingerprint from the stderr line starting `PLAN GAP` (its third word) and pass that value to `findings.dismiss(sd, printed, "deferred: missing seam parse()")`, which returns `(0, f"dismissed {FP0}")`; then a report `R2` with the original `f("src/a.py", 3, 1, "p wrong", "x", "")` and a report `F-T1-1b` with the carried gap again each route to `[]` with `DISMISSED {FP0}` on stderr.
- `test_unverified_finding_keeps_its_own_fp`: round one also routes `f("src/b.py", 4, 1, "q wrong", "y", "")` (`FPB`); a report `FR2` with `f("src/a.py", 7, 1, "new bug", "z", "") | {"fp": FPB}` (an FR finding without a quote is unverified): stderr holds `UNVERIFIED src/a.py:7`; no ledger row (`fc.load(sd)`) has fp FPB and file `src/a.py`; the newest row of state `unverified` has fp `fc.fingerprint("src/a.py", "", "new bug")`.
- `test_two_carried_gaps_with_one_text_keep_both_fps` (parametrize both report orders): round one routes `f("src/a.py", 3, 1, "p wrong", "x", "")` and `f("src/a.py", 3, 1, "q wrong", "x", "")` (F-T1-1 FP0, F-T1-2 FP1); a report `F-T1-1` with `f("src/a.py", 3, 1, GAP, "", "")` once with `{"fp": FP0}` and once with `{"fp": FP1}`: stderr holds a line starting `PLAN GAP {FP0} F-T1-1 ` and one starting `PLAN GAP {FP1} F-T1-2 `.
- `test_carried_fp_survives_an_uncarried_duplicate` (parametrize both orders): one report holds `f("src/a.py", 3, 1, GAP, "", "")` without and with `{"fp": FP0}`: stderr holds a line starting `PLAN GAP {FP0} F-T1-1 `.
- `test_ordinary_carried_repeat_after_a_gap_keeps_the_gap_tier`: round one at tier 2; the carried gap report (plan-gap row, tier 2); then a report `R2` with `f("src/a.py", 3, 1, "still wrong", "x", "") | {"fp": FP0}`: one `fixer tier=sonnet-high` line, and its brief's finding line holds `repeat of F-T1-1`.
- `test_docstring_and_tools_row_name_the_carried_fp` (edit T1's test): the docs/tools.md row holds S3b, ends with S3b + `" |"`, and no longer holds `so a rewritten unquoted finding keeps its id`.
**Steps:** 1 write and edit the tests, 2 run them: FAIL (keep the red summary line), 3 change `collect` and `_screen` as `## Plan pass fixes` says and replace S3 with S3b in docs/tools.md (exact-match Edit), 4 run tests/scripts/test_findings_carried_fp_1549.py plus the tests the Global constraints name and tests/scripts/test_fixing_missing_seam_1522.py: PASS.
**Notes:** `cfp` never reaches a brief or a ledger row (`_row` and `finding_line` pick their keys). Keep the `# O(...)` comment on every new code line. S2 (the docstring) stays as T1 wrote it. Run no formatter.

## Review Focus

- findings route (state, text): a carried fp names the ledger finding only for a same-file routed, plan-gap or dismissed row; malformed, unknown and other-file values fall back to the computed fingerprint; S1 to S3 are in place once each. Probe entry: none (covered by the route tests).

## Self-review

Coverage: #1548 is S3; #1549 is the `collect`/`_screen` change plus S1 and S2. No placeholders. One task, no edges, no shared files. Layers: unit only (no agent, hook, skill or prompt file outside the fix brief changes).
