# Superlite: fixer checkpoints stay visible to apply; the checker's build check sees rewrites (#1856, #1869)

**Goal:** a fleet fixer's checkpoint reaches the run's `autocommit apply` (#1856: parallel records keep every entry, a remote fixer's granted files move its task checkpoint, apply with no checkpoint names the command that records them), and the checker's Build check compares `sl autocommit baseline` runs instead of `git status --porcelain` lines (#1869).
**Architecture:** three independent edits: a text change in `agents/checker.md` with pin tests; a lock and an atomic write in `autocommit.record` plus a new `apply` message; a re-checkpoint in `fleet_remote_collect.grant`.
**Tech stack:** Python 3 scripts, a Markdown agent file, pytest through `sl run_tests`.
**Spec:** docs/plans/2026-12-10-checkpoint-visibility-build-check.spec.md
**Detail:** contracts
**Wave0:** none
**Target-min:** 11
**Coverage:** off

Global constraints:
- Verify with `<abs sl> run_tests --fast <own test files> --task Tn --background`, then its `wait:` line in the foreground. Never the whole suite. No version edits.
- Standing note from main (copy, binding): Run the unit layer through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`, once per batch. While editing, run only the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. Other projects' test runs share this machine. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a full run whose tree a green test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /home/max/github/superlite/.claude/worktrees/superlite-b2-checkpoint-visibility-and-build-check/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

Ruling: #1869 needs no autocommit.py change: `autocommit baseline` already hashes each checkpointed file against its newest checkpoint (autocommit.py:629-717, research R2) - cost if wrong: T1's second test fails and T1 grows.
Ruling: `Build changed` keeps its tracked-path scope: a `delete <path>` line (a new untracked file) gets none, as under the porcelain rule - cost if wrong: a build-made untracked file goes unreported, as before.
Ruling: B542's lost checkpoints cannot be traced here (its records are on another machine; it placed workers remotely and its ledger holds no fixer commit line), so the batch closes the three paths the code shows: parallel local records, `grant` without a re-checkpoint, and apply's message without the next step - cost if wrong: #1856 recurs through a fourth path; apply's new message then names the fix.
Ruling: T3 edits `fleet_remote_collect.py` and `tests/scripts/test_fleet_remote_recheckpoint_1494.py`, outside the batch's file list; no started batch holds them (notes.md names them) - cost if wrong: a merge conflict. (superseded)
Ruling: [scope] T3's grant() re-checkpoint is reverted (F-T3-1): a remote fixer gets no Owns list (fleet_remote_worker.py:232, implementers only), so collect applies all its files and grant() never runs for a fixer - cost if wrong: none, collect's _recheckpoint (#1494) still moves a remote fixer's checkpoint.
Ruling: the plan pass found the likely B542 path: apply's clean deleted a checkpoint recorded while apply ran; record, apply, clean and status now share one lock in the git dir (F-T2-1, F-T2-3, F-T2-4) - cost if wrong: #1856 recurs through another path, and apply's hint names the recovery command.
Ruling: apply never checkpoints by itself: a changed task file with no checkpoint may be half-done work, so apply prints the command - cost if wrong: one copy-paste for the lead.
LAYERS: unit, headless, evals, bench

```mermaid
flowchart LR
  FX["fixer worker: commit_task"] -->|"record under lock"| ST[".superlite/checkpoints.json"]
  RF["remote fixer"] -->|"collect / grant"| RC["re-checkpoint here"] --> ST
  ST --> AP["autocommit apply"]
  AP -->|"no entries"| MSG["names commit_task Tn --plan P"]
  CK["checker Build"] -->|"before and after"| BL["autocommit baseline"]
```

## File structure

- `agents/checker.md`: Build bullet compares `autocommit baseline` runs (T1)
- `tests/scripts/test_checker_baseline_1698.py`: Build section pin and the rewrite case (T1)
- `skills/subagent-driven-development/scripts/autocommit.py`: locked `record`, atomic state write, apply's no-checkpoint message (T2)
- `tests/scripts/test_autocommit_record_1856.py`: new, parallel records and the apply message (T2)
- `skills/subagent-driven-development/scripts/fleet_remote_collect.py`: `grant` re-checkpoints a fixer's task (T3)
- `tests/scripts/test_fleet_remote_recheckpoint_1494.py`: grant cases (T3)

```mermaid
flowchart LR
  T1[checker build check]
  T2[autocommit record lock and apply message]
  T3[remote grant re-checkpoint]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 locked checkpoint record and apply's :t2, 0, 132s
  section lane 2
  T3 grant moves a remote fixer's checkpoi :t3, 0, 101s
  section lane 3
  T1 checker build check compares baseline :t1, 0, 93s
```

critical path: T2 (2.2 min) · peak width 3 · predicted build 2.2 min · predicted total ≈ 8.8 min (target ✓)

## Checker

### T1 checker build check compares baseline runs · Complexity 2 (O-1) · Est. context 30k
**Owns:** agents/checker.md, tests/scripts/test_checker_baseline_1698.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Covers:** 1 Checker build check (#1869)
**Consumes:** none
**Produces:** none (agent text and tests)
**Review Focus:** encoding (backticks stay paired in the bullet)
**Test code:** in `tests/scripts/test_checker_baseline_1698.py`, using its existing helpers (`make_repo`, `write`, `checkpoint`, `git`, `baseline`): (1) `test_checker_build_uses_baseline_1869`: the `## Build` section of agents/checker.md (split on `"## Build"`, then on `"\n## "`) contains "Run `<abs sl> autocommit baseline --plan PLAN` before the first build and after each build", contains "Build changed: unknown (<why>)" and "Build changed: <path>", and does not contain "status --porcelain". (2) `test_baseline_sees_build_rewrite_of_checkpointed_file_1869`: in a repo whose plan task owns `src/a.py`, change `src/a.py` and checkpoint that task; take `baseline(repo)` and `git status --porcelain`; write different content to `src/a.py`; take both again. The porcelain outputs are equal (the old check saw nothing), the first baseline exits 0 and the second exits 1, and the second's lines minus the first's hold one line that starts with `restore ` and ends with `:src/a.py`.
**Steps:** 1 write both tests, 2 run: (1) FAIL, 3 edit checker.md, 4 run: PASS (also `tests/scripts/test_agent_rules_1385.py`)
**Notes:** In agents/checker.md line 39 (the `## Build` bullet that starts "- Keep package resolution off"), replace the text from "Run `git -C <ROOT> status --porcelain` before the first build" to the end of the bullet with exactly: ``Run `<abs sl> autocommit baseline --plan PLAN` before the first build and after each build. It compares file contents with HEAD and with the run's checkpointed task files at their newest checkpoint, so it also sees a build rewrite a file that a checkpoint already shows as changed. Each line of the after-build run that the before-build run lacks, other than a `delete <path>` line (a new untracked file), names a tracked path the build changed, such as a rewritten `Package.resolved`: give that path one `Build changed: <path>` line in your report (for `restore <rev>:<path>`, the part after the colon). When either run exits 2 or the two runs' first lines differ, the run changed under you: write one `Build changed: unknown (<why>)` line instead. Never put it back yourself: the coordinator does.`` The rest of the bullet and lines 84 and 87 stay; `test_agent_rules_1385.py` must stay green.

## Checkpoints

### T2 locked checkpoint record and apply's next step · Complexity 4 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/autocommit.py, tests/scripts/test_autocommit_record_1856.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Covers:** 2 Parallel checkpoint records (#1856), 4 Apply names the next step (#1856)
**Consumes:** jsonfile.locked(path: str | Path, *, best_effort: bool = False) (existing) · jsonfile.write_atomic(path: str | Path, data: str | bytes, *, mode: int = 0o666, mkdir: bool = True) -> None (existing)
**Produces:** none (record and apply keep their signatures; apply gains a keyword `plan: str | None = None`)
**Review Focus:** state (a lost entry under parallel records; the lock released on every path, an exception included), file (the lock file lives under `.superlite/`, which commit_task never stages)
**Test code:** new `tests/scripts/test_autocommit_record_1856.py`, reusing `tests/scripts/test_autocommit.py` helpers (`make_repo`, `write`, `run`, `git`): (1) `test_parallel_records_keep_every_entry_1856`: a plan with tasks T1 to T6, each owning one file `src/f<i>.py`; change all six files; start six processes at once (a shared start barrier) that each call `autocommit.record("T<i>", "t<i>", ["src/f<i>.py"], "plan.md")` in the repo; afterwards `load_state()["entries"]` holds six entries, tasks T1 to T6, each entry's parent is the entry before it, and `git show <last sha>:src/f<i>.py` equals the working file for every i. (2) `test_apply_without_checkpoints_names_changed_tasks_1856`: plan tasks T1 owning `src/a.py` and T2 owning `src/b.py`, only `src/b.py` changed, no checkpoints.json: `autocommit apply --plan plan.md` exits 1 and its stderr is exactly `apply: no checkpoints recorded (nothing to commit); T2 has changed files and no checkpoint: run sl commit_task T2 --plan plan.md first`. (3) `test_apply_without_checkpoints_clean_tree_1856`: nothing changed: stderr is exactly `apply: no checkpoints recorded (nothing to commit)`.
**Steps:** 1 write the three tests, 2 run: (1) and (2) FAIL, 3 implement, 4 run: PASS (also `tests/scripts/test_autocommit.py`)
**Notes:** `record` holds `jsonfile.locked(".superlite/checkpoints.lock")` from its `load_state()` to its `save_state()`, so the shared temporary index is used by one process at a time; `save_state` writes through `jsonfile.write_atomic`. Read the Owns of the plan's tasks with the parser commit_task already uses; several tasks: `T2, T4 have changed files and no checkpoint: run sl commit_task T2 T4 --plan <P> first`, task ids in plan order, `<P>` the `--plan` value as given. Files under `.superlite/` and the plan's own files never count as changed. No plan or a plan that does not parse: the old message.

## Remote fixers

### T3 grant moves a remote fixer's checkpoint · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet_remote_collect.py, tests/scripts/test_fleet_remote_recheckpoint_1494.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Covers:** 3 Remote fixer grant (#1856)
**Consumes:** none
**Produces:** none (`grant(sd, wid) -> int` keeps its signature)
**Review Focus:** state (a fixer whose granted set applies nothing gets no re-checkpoint; an implementer gets none), protocol (grant's exit stays 0 on success)
**Test code:** in `tests/scripts/test_fleet_remote_recheckpoint_1494.py`, using its fixtures (`built`, `fixed`, `fixer`, `commit`, `entries`): (1) `test_grant_moves_fixer_checkpoint_1856`: T1 built and checkpointed; `checkpoints.json` removed (as after `apply`); the remote fixer's snapshot also changes `docs/n.md`, outside T1's Owns, so collect saves it; the lead runs `commit T1 --claim docs/n.md --ruling x`; `frc.grant(sd, wid)` returns 0, prints `<wid> T1 checkpoint moved here: <40-hex sha>`, and `entries(env)` ends with an entry whose files include `docs/n.md`. (2) `test_grant_implementer_no_recheckpoint_1856`: the same with the worker's role `implementer`: grant returns 0 and prints no `checkpoint moved here` line. (3) `test_grant_recheckpoint_failure_returns_3_1856`: the same as (1) with `render_edit` edits recorded so commit_task refuses: grant returns 3 and prints `<wid> T1 checkpoint did not move here: <reason>; run sl commit_task T1 --plan <sd>`.
**Steps:** 1 write the three tests, 2 run: (1) and (3) FAIL, 3 implement, 4 run: PASS (also `tests/scripts/test_fleet_remote_collect.py`)
**Notes:** Move `_recheckpoint`'s commit_task calls (brief claim replay, then `commit_task <tid> [--fix ids]`) into one helper that returns the new sha or the failure reason; `_recheckpoint` keeps its report concerns. `grant` calls the helper once after its loop, with every file its sets applied, only for a worker whose role is `fixer` and whose brief has a `Task:` line, and prints one line as the tests name. A failure makes `grant` return 3.
