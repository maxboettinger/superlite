# B471: document the main checkout corrections merge and the sync rule (#1487)

**Goal:** docs/tools.md states the two #1479 behaviours that B469 shipped without a docs line: a linked worktree's readers add the main checkout's correction lines, and backlog's main checkout sync fast-forwards past an uncommitted corrections file or names the command that settles a refusal.
**Architecture:** two lines appended at the end of docs/tools.md, after the #1481 line; no code changes.
**Tech stack:** Markdown; pytest via `sl run_tests` (the doc contract tests read docs/tools.md).
**Spec:** .superlite/spec-b471.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: docs/tools.md (append-only: add lines at the end, never rewrite, reorder or delete existing ones).
- Every fact in the two lines matches B469's shipped code: skills/subagent-driven-development/scripts/corrections.py (`main_checkout`, `section`), hooks/session-start (`add_corrections`, `main_checkout`), skills/subagent-driven-development/scripts/backlog_run.py (`sync_main`, `_blocked_by_corrections`).

Ruling: built inline (one task, one file), closed by a fresh fleet final reviewer (lead's ruling).
Ruling: the two lines go at the end of docs/tools.md, the file's append-only tail where B466 to B470 added theirs, not as table rows beside the `corrections` and `backlog_ship` rows (lead's ruling).
Ruling: no new test: the change is two docs lines; the existing doc contract test checks any `sl` call they write (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  C["corrections.py, hooks/session-start"] --> L1["line 1: main checkout lines in a linked worktree"]
  S["backlog_run.sync_main"] --> L2["line 2: sync past an uncommitted corrections file"]
  L1 --> T["docs/tools.md tail"]
  L2 --> T
```

## File structure

- docs/tools.md: two lines at the end.

## Task graph

```mermaid
flowchart LR
  T1[document the corrections merge and sync rule]
  %% taskgraph
```

**Probe entry:** none (docs only)

### T1 document the corrections merge and sync rule · Complexity 1 (O-1) · Est. context 20k
**Owns:** docs/tools.md
**Components:** 1
**LOC owned:** 2
**Tests:** fast
**Kind:** mechanical
**Model:** sonnet
**Est. time:** 1 min (two docs lines)
**Covers:** 1, 2
**Consumes:** corrections.section (existing), backlog_run.sync_main (existing)
**Produces:** none (docs)
**Review Focus:** each clause of the two lines against corrections.py, hooks/session-start and backlog_run.py as shipped by B469 (commit 72690419)
**Test code (verbatim):** none (docs only; tests/scripts/test_doc_contract.py checks any `sl` call in the lines)
**Steps:** 1 append the two lines, 2 run the doc tests: PASS
**Notes:** the sync line quotes the printed text: `; docs/superlite/corrections.md keeps its uncommitted lines` and `next: <command>`.

## Review Focus

- No existing line of docs/tools.md changes.
- The settling-command conditions match `_blocked_by_corrections` exactly (HEAD has the file, origin's bytes equal the working bytes, index is HEAD's or origin's).

## Self-review

Both spec items map to T1; no placeholder; one task, no edge.
