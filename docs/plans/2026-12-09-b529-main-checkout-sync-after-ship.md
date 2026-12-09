# B529: main checkout follows origin/main after every ship (#1688)

**Goal:** after each shipped batch, main's backlog loop moves the main checkout to origin/<default> (fast-forward on the branch, `git checkout --detach` for a detached ancestor), names every skip in one `sync:` line, and `backlog status` shows a version gap.
**Architecture:** `backlog_run.sync_main` becomes a thin wrapper over `_sync(root, repo, tail, own)`, which gains the detached-ancestor move and a bisect/rebase/merge guard; a new `sync_after_ship(root, repo, bid)` is called by `_shipped` (main session only) for a shipped, not no-change batch. `backlog.version_line` adds one status line. Docs name both.
**Tech stack:** Python 3 stdlib, git CLI, pytest.
**Spec:** .superlite/spec.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Target-min:** 11

Global constraints:
- Standing note from main, binding for every worker: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree; a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check (this batch has none).
- Simulators: append the UDID of each simulator you create to the run's .superlite/simulators.txt; this batch creates none.
- A lead or fleet worker never moves the main checkout: `_sync` returns [] while SUPERLITE_FLEET_WORKER is set (existing rule, kept).
- Every git call goes through `backlog_run._git` (timeouts, decode errors); no new subprocess path.

Ruling: `git checkout --detach --quiet origin/<d>` moves a detached checkout, as #1688 names it; the corrections-file rule of #1479 (only dirty tracked file is docs/superlite/corrections.md) applies to it unchanged.
Ruling: a git bisect, rebase or merge in progress (any of `rebase-merge`, `rebase-apply`, `BISECT_LOG`, `MERGE_HEAD`, `CHERRY_PICK_HEAD`, `REVERT_HEAD` under `git rev-parse --git-path`) skips the move: a bisect leaves a clean detached ancestor that the move would otherwise destroy.
Ruling: a ship lock held by the batch being shipped does not block its own sync (the lead's merge sets `merged` before it releases the lock); one held by another batch does.
Ruling: the ship-path lines carry no tail (plan's `; triage reads the local files` belongs to plan); a skip on a detached checkout says `not moved`, on the branch `not fast-forwarded` as today.
Ruling: the status line compares the checkout's `.version-bump.json` version (`backlog_ship._current_version`) with the highest `version` of a shipped batch in the state file; no git call.

```mermaid
flowchart LR
  W["backlog wait / run (_round)"] --> S["_shipped"]
  D["ship B done / merge --from-main"] --> S
  S --> SA["sync_after_ship(root, repo, bid)"]
  P["backlog plan"] --> SM["sync_main(root, repo)"]
  SA --> X["_sync: fetch, guard, ff-only or checkout --detach"]
  SM --> X
  ST["backlog status"] --> V["version_line(root, data)"]
```

## File structure

- `skills/subagent-driven-development/scripts/backlog_run.py`: `_sync`, `sync_main`, `sync_after_ship`, the `_shipped` call, module docstring (T1).
- `tests/scripts/test_backlog_sync_after_ship_1688.py`: new, T1's tests.
- `tests/scripts/test_backlog_sync_590.py`: the detached expectation in `test_other_branch_and_detached_head` (T1).
- `skills/subagent-driven-development/scripts/backlog.py`: `version_line`, one call in `cmd_status` (T2).
- `tests/scripts/test_backlog_status_version_1688.py`: new, T2's tests.
- `docs/tools.md`, `skills/subagent-driven-development/backlog-main.md`, `commands/backlog.md`: prose (T3).

```mermaid
flowchart LR
  T1[sync after ship]
  T2[status version line]
  T3[docs]
  %% taskgraph
  T1 --> T3
  T2 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 sync after ship :t1, 0, 824s
  T3 docs for the ship sync and status lin :t3, 824, 740s
  section lane 2
  T2 status version line :t2, 0, 751s
```

critical path: T1 → T3 (26.1 min) · peak width 2 · predicted build 26.1 min · predicted total ≈ 50.4 min (target ✗ 11.0)

## Sync

### T1 sync after ship · Complexity 5 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/backlog_run.py, tests/scripts/test_backlog_sync_after_ship_1688.py, tests/scripts/test_backlog_sync_590.py
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Model:** sonnet
**Covers:** 1, 2, 4
**Consumes:** backlog_run._git(root, args, timeout) -> tuple[int, str, str] (existing) · backlog_run._blocked_by_corrections(root, d, file) -> tuple[str, str] | None (existing) · ship_lock.holder(path) -> dict | None (existing)
**Produces:** backlog_run.sync_after_ship(root: Path, repo: str, bid: str) -> list[str] · backlog_run.sync_main(root: Path, repo: str = "") -> list[str]
  e.g. sync_after_ship(root detached 2 behind origin/main, clean, "", "B1") -> ["sync: main checkout moved 1a2b3c4..5d6e7f8 to origin/main (detached, 2 new)"]
  e.g. sync_after_ship(root on branch feature, "", "B1") -> ["sync: main checkout is on feature, not main; not fast-forwarded"]
  e.g. sync_after_ship(root up to date, "", "B1") -> []
**Review Focus:** state: a bisect or rebase in progress is never moved; a dirty tracked file is never lost; the batch's own lock does not block, another's does; a fleet worker never moves the checkout.
**Test code (contracts):** in the new file, reuse `repos`, `git` and `commit` from `test_backlog_sync_590` (`from test_backlog_sync_590 import repos, git, commit  # noqa: F401`); `repos.push(n)` pushes n commits to origin/main from another clone.
- `test_detached_ancestor_moves_after_ship`: `git checkout -q --detach` in root, `repos.push(2)`; `sync_after_ship(root, "", "B1")` returns one line matching `^sync: main checkout moved [0-9a-f]{7}\.\.[0-9a-f]{7} to origin/main \(detached, 2 new\)$`; HEAD equals origin/main; `git symbolic-ref -q HEAD` exits non-zero.
- `test_plan_sync_moves_a_detached_ancestor`: same setup with `repos.push(1)`; `sync_main(root)` returns one line ending `to origin/main (detached, 1 new)`, with no `; triage reads the local files` tail.
- `test_dirty_tree_skips`: detached, `repos.push(1)`, write `edited` to a.txt; result is `["sync: main checkout is 1 behind origin/main and has uncommitted changes; not moved"]`; HEAD and a.txt unchanged.
- `test_foreign_branch_skips`: `git switch -q -c feature`, `repos.push(1)`; result is `["sync: main checkout is on feature, not main; not fast-forwarded"]`; HEAD unchanged.
- `test_detached_ahead_skips`: detached, `commit(root, "l1.txt")`, `repos.push(1)`; result is `["sync: main checkout is 1 behind and 1 ahead of origin/main; not moved"]`; HEAD unchanged.
- `test_branch_ahead_skips`: on main, `commit(root, "l1.txt")`, `repos.push(1)`; result is `["sync: main checkout is 1 behind and 1 ahead of origin/main; not fast-forwarded"]`.
- `test_bisect_in_progress_skips`: detached, `repos.push(1)`, create the file `git rev-parse --git-path BISECT_LOG` names (relative to root); result is `["sync: main checkout has a git bisect, rebase or merge in progress; not moved"]`; HEAD unchanged. Same with `rebase-merge` as a directory.
- `test_own_lock_does_not_block_another_does`: monkeypatch `ship_lock.holder` to `{"batch": "B1"}` and `ship_lock.lock_path` as `test_ship_lock_holder_blocks` does; detached, `repos.push(1)`: `sync_after_ship(root, "o/r", "B1")` moves; then holder `{"batch": "B7"}`, `repos.push(1)`: `["sync: B7 holds the ship lock; not moved (its merge moves the checkout)"]`.
- `test_fleet_worker_never_moves_after_ship`: `SUPERLITE_FLEET_WORKER=W3`, detached, `repos.push(1)`: `[]`, HEAD unchanged.
- `test_shipped_appends_the_sync_lines`: with the `bk` fixture (`from test_backlog_cli import bk`), save a state with a planned batch B1 (no worktree) via `backlog_state`; monkeypatch `backlog_run.sync_after_ship` to record its args and return `["sync: X"]`; `backlog_run._shipped(p, sd, root, batch, None)` output holds `"sync: X"` and the recorded call is `(root, "<state repo>", "B1")`; for the same batch with `"no_change": "duplicate of #2"` the stub is never called.
- In `test_backlog_sync_590.py::test_other_branch_and_detached_head`, the detached part becomes: `sync_main` on the detached root returns one line ending `to origin/main (detached, 1 new)` and HEAD equals origin/main; the feature-branch part stays.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Rename the body of `sync_main` to `_sync(root, repo, tail, own="")`; `sync_main(root, repo="")` returns `_sync(root, repo, "; triage reads the local files")`, so every existing line and test of #590 and #1479 keeps its text. `sync_after_ship(root, repo, bid)` returns `_sync(root, repo, "", own=bid)`. In `_sync`: a non-zero `symbolic-ref --short HEAD` means detached (go on, `verb = "not moved"`); a branch other than `d` keeps its line; a lock whose `batch` equals `own` is ignored, another batch's lock line reads `{verb}` and, for a detached checkout, `(its merge moves the checkout)` instead of `(its merge fast-forwards the checkout)`; the ahead line and the uncommitted line use `{verb}`; the guard runs after the up-to-date check and before the dirty check, one `_git(root, ["rev-parse", "--git-path", *names])` call, each output line resolved as `root / line`; the move is `["checkout", "--detach", "--quiet", f"origin/{d}"]` when detached, else today's merge; a failed checkout line reads `sync: git checkout --detach origin/{d} failed ({err}){tail}` unless the corrections rule names a command (keep that branch for both moves); success when detached: `sync: main checkout moved {old}..{new} to origin/{d} (detached, {behind} new)` plus today's corrections suffix. In `_shipped`, right before each `return _drop_done_steps(...)`, `out.extend(sync_after_ship(root, repo, bid))` when `not b.get("no_change")` (the `repo` read already there). Update the module docstring's `sync_main` sentence and `sync_main`'s docstring to name the detached move, the guard and `sync_after_ship`. Before DONE run `sl run_tests --fast` on the two sync files, `test_backlog_sync_corrections_1479.py`, `test_backlog_run.py`, `test_backlog_run_end_590.py` and `test_backlog_ship_587_588.py`.

## Status

### T2 status version line · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/backlog.py, tests/scripts/test_backlog_status_version_1688.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Covers:** 3
**Consumes:** backlog_ship._current_version(wt) -> str | None (existing)
**Produces:** backlog.version_line(root: Path, data: dict[str, Any]) -> str | None
  e.g. version_line(root whose .version-bump.json names plugin.json at 1.9.33, {"batches": [{"id": "B4", "state": "shipped", "version": "1.9.36"}, {"id": "B5", "state": "shipped", "version": "1.9.38"}]}) -> "main checkout: version 1.9.33, newest shipped 1.9.38 (B5)"
  e.g. version_line(same root at 1.9.38, same data) -> None
  e.g. version_line(root without .version-bump.json, same data) -> None
**Test code (contracts):** a `vroot(tmp_path, v)` helper writes `.version-bump.json` `{"files": [{"path": "p.json", "field": "version"}]}` and `p.json` `{"version": v}`.
- `test_gap_names_both_versions`: root at 1.9.33, batches B4 shipped 1.9.36, B5 shipped 1.9.38, B6 running 1.9.40: `"main checkout: version 1.9.33, newest shipped 1.9.38 (B5)"`.
- `test_equal_versions_print_nothing`: root at 1.9.38, same batches: `None`.
- `test_numeric_order_not_text_order`: root at 1.9.9, B1 shipped 1.9.10, B2 shipped 1.9.9: `"main checkout: version 1.9.9, newest shipped 1.9.10 (B1)"`.
- `test_unreadable_or_missing_versions_print_nothing`: no .version-bump.json: `None`; root at 1.9.1 with batches only `{"version": "-"}`, `{"version": None}` or no version key, all shipped: `None`.
- `test_status_prints_the_line`: with the `bk` fixture (`from test_backlog_cli import bk, cli`), `vroot(bk.root, "1.9.1")`, a state with B1 shipped at 1.9.2: `cli(capsys, "status")` output holds the line `main checkout: version 1.9.1, newest shipped 1.9.2 (B1)`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `import backlog_ship` inside `version_line`. A version counts only when it matches `^\d+\.\d+\.\d+$`; compare as int tuples; on a tie the first batch in list order wins. In `cmd_status`, append the line right after `lines += owed_lines(d, bs)` when it is not None. Before DONE run `sl run_tests --fast` on the new test file and `tests/scripts/test_backlog_status_hint_1308.py`.

## Docs

### T3 docs for the ship sync and status line · Complexity 1 (O-1) · Est. context 30k
**Owns:** docs/tools.md, skills/subagent-driven-development/backlog-main.md, commands/backlog.md
**Components:** 1
**LOC owned:** 12
**Tests:** fast cmd=uv run --group dev python -m pytest tests/scripts/test_backlog_docs_590.py -q -p no:cacheprovider && grep -q "checkout --detach origin" docs/tools.md && grep -q "newest shipped" docs/tools.md && grep -q "sync_after_ship" docs/tools.md
**Kind:** mechanical
**Model:** haiku
**Consumes:** backlog_run.sync_after_ship(root: Path, repo: str, bid: str) -> list[str] (T1) · backlog.version_line(root: Path, data: dict[str, Any]) -> str | None (T2)
**Produces:** none (prose)
**Steps:** 1 edit, 2 run the cmd check: PASS
**Notes:** One sentence or clause each, no rewording elsewhere.
- `docs/tools.md` `backlog` row: after `plan` first prints one `sync:` line ... or says why not)`, add `; after every shipped batch main's ship cleanup prints the same kind of line (`backlog_run.sync_after_ship`)`; after `status [--all]` add ` (adds `main checkout: version <v>, newest shipped <v2> (<B>)` when the main checkout's version differs from the newest shipped batch's)`.
- `docs/tools.md` paragraph starting `Backlog's main checkout sync (`backlog_run.sync_main`, run by `backlog plan`)`: change `run by `backlog plan`` to `run by `backlog plan`, and as `backlog_run.sync_after_ship` by main's `_shipped` after every shipped batch (`backlog wait`, `backlog run`, `ship B done`, `merge --from-main`; never in a lead or worker)`, and add one sentence at its end: `A checkout detached at an ancestor of origin/<d> moves with `git checkout --detach origin/<d>` (`sync: main checkout moved <old>..<new> to origin/<d> (detached, <n> new)`); a skip names its cause (uncommitted changes, another branch, commits not on origin, a git bisect, rebase or merge in progress, another batch's ship lock) and ends `not moved` for a detached checkout (#1688).`
- `backlog-main.md` and `commands/backlog.md` step 2: append one sentence to the step's paragraph: `After every shipped batch, main's wait, run, ship done and merge --from-main move the checkout the same way, and a checkout detached at an ancestor of origin/<d> moves with git checkout --detach (sync: main checkout moved <old>..<new> to origin/<d> (detached, <n> new)); status shows main checkout: version <v>, newest shipped <v2> (<B>) while they differ (#1688).` Keep the backticks style the step already uses.

## Review Focus

Package backlog (CLI, state): app type CLI; categories protocol, state, file. Specific risks: moving a checkout mid-bisect or mid-rebase; losing a dirty tracked edit; a lock race between the lead's `merged` write and its lock release; a lead or worker moving main's checkout; a ship-path line carrying plan's triage tail.
**Probe entry:** none (git and backlog-state side effects; covered by T1 and T2's named tests)
