# B535: ship merge keeps its --title (#1694)

**Goal:** a `sl backlog ship B merge` rerun (after `RERUN:`, after RED, or `merge --from-main`) opens or updates the PR with the `--title` and `--body-file` given earlier for the batch, never the default batch title.
**Architecture:** `backlog_ship._merge` stores a given `--title` as `ship_title` and a given `--body-file` (absolute) as `ship_body_file` in the batch record and falls back to them when a later merge omits the option. argparse already refuses unknown options; a test pins it. docs/tools.md's `backlog_ship` row names the reuse.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b535.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files: skills/subagent-driven-development/scripts/backlog_ship.py (the batch's file), the new test tests/scripts/test_backlog_ship_title_1694.py and docs/tools.md (held by no started batch).
- Record keys: `ship_title` (str) and `ship_body_file` (absolute path str).
- Fallback line, exact: `<B> body file <F> is unreadable; used .superlite/pr-body.md`.

Ruling: built inline (one task, three files), closed by a fresh fleet final reviewer; no AI plan pass, since an inline build has no dispatch (lead's ruling, B519 precedent).
Ruling: adjacent fix: a merge without `--body-file` reuses the stored body file too, since the same RERUN replaced the PR body; a stored file that is gone falls back to pr-body.md with one line instead of a refusal, so main's `merge --from-main` never dead-ends on a lead's deleted scratch file (lead's ruling).
Ruling: the RERUN line keeps its text; the stored values make "run the same command again" correct without repeating options (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  M1["merge --title T --body-file F"] -->|"store ship_title, ship_body_file"| R[("batch record")]
  M1 --> S1["maxapp ship --title T"]
  M2["merge (RERUN) or merge --from-main"] -->|"read when omitted"| R
  M2 --> S2["maxapp ship --title T"]
```

## File structure

- skills/subagent-driven-development/scripts/backlog_ship.py: `_merge` stores and reads `ship_title` and `ship_body_file`.
- tests/scripts/test_backlog_ship_title_1694.py: title kept on rerun and from main, body file reuse and fallback, unknown option.
- docs/tools.md: one clause in the `backlog_ship` row.

## Task graph

```mermaid
flowchart LR
  T1[merge keeps its title]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 merge keeps its title :t1, 0, 220s
```

critical path: T1 (3.7 min) · peak width 1 · predicted build 3.7 min · predicted total ≈ 14.8 min

## ship

**Probe entry:** none (the tests drive backlog_ship.main with a fake `_run`)

### T1 merge keeps its title · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/backlog_ship.py, tests/scripts/test_backlog_ship_title_1694.py, docs/tools.md
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 90 LOC, fast tests)
**Covers:** 1, 2, 3, 4
**Consumes:** backlog_ship.main(argv: list[str] | None) -> int (existing) · backlog_ship._set(root: Path, bid: str, **kw: object) -> None (existing)
**Produces:** none (batch record keys `ship_title`, `ship_body_file`)
**Review Focus:** state: `test_rerun_keeps_title` (merge `--title "fix(x): y"` hits `maxapp ship` exit 4 with a healthy PR, the bare rerun's `maxapp ship` argv holds `--title "fix(x): y"`); `test_from_main_uses_lead_title` (record `ship_title` "fix(x): y", `merge --from-main` passes it); `test_new_title_replaces_stored`; `test_body_file_reused` (stored absolute path read on the bare rerun); `test_gone_body_file_falls_back` (stored path deleted: body from pr-body.md, first output line `B1 body file <F> is unreadable; used .superlite/pr-body.md`); `test_unknown_option_exits_2` (`backlog.main(["ship", "B1", "merge", "--titel", "x"])` raises SystemExit 2, stderr names `--titel`, no `_run` call); `test_no_title_default` (no option ever given: `B1: #5`).
**Steps:** 1 write the test file on the `sh` and `fm` fixtures of tests/scripts/test_backlog_ship.py and test_backlog_ship_from_main.py, 2 run it: the title and body tests FAIL, 3 change `_merge`, 4 run it plus tests/scripts/test_backlog_ship*.py and tests/scripts/test_docs_b411_backlog.py: PASS, 5 add the docs/tools.md clause, 6 commit.

## Review Focus

- The new tests fail on the unchanged backlog_ship.py (red run in step 2), except the unknown-option and default-title pins.
- A refused merge stores nothing; a given unreadable `--body-file` is still refused.
- The stored body path is absolute, so `merge --from-main` from the main checkout reads it.

## Self-review

All four spec sections map to T1; no placeholder; one task, no edge.
