# B511: dispatch says an evicted agent is removed and holds a task whose files are under package review (#1564, #1608)

**Goal:** (1) dispatch's `evict=` line says the agent is already removed from pool.json (#1564); (2) dispatch and next_tasks hold a task that shares a file with a task under a running package review until that review's fixes are committed, and with the fleet off dispatch tells the coordinator not to start a review of a committed task while a task that shares its files runs (#1608).
**Architecture:** T1 changes `dispatch.run` (evict reason). T2 adds `next_tasks.task_paths` and `next_tasks.review_held` and merges the review holds into `next_tasks.main`. T3 merges them into `dispatch.run`, adds the fleet-off `shares=` line and documents all three behaviours in the dispatch docstring and docs/tools.md.
**Tech stack:** Python 3.10+ standard library, git CLI; pytest through `sl run_tests`.
**Spec:** issues #1564, #1608; the Design section of this file.
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Edges:** hard

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/dispatch.py, skills/subagent-driven-development/scripts/next_tasks.py, docs/tools.md (the `dispatch` and `next_tasks` rows only), docs/plans/2026-12-09-dispatch-output-and-hold-b511.*, and new test files under tests/scripts/. Never edit commit_task.py, fleet.py, fleet_io.py, pool.py, assign.py or any other file.
- Keep every line's trailing `# O(...)` comment for each new or edited line. `uv run ruff check` and `uv run ty check` stay clean for the touched files.
- Every existing test that asserts an `evict=<id> <reason>` substring keeps passing unchanged.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b511-dispatch-output-and-hold/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

### 1 Evict line (#1564)

`dispatch.run` calls `drop_evicted` (dispatch.py:389), which removes every evicted agent that is still idle from pool.json; `render` then prints `evict=<id> <reason>`, so `sl pool remove <id>` answers `unknown agent`. New: `run` appends `; removed from pool` to the reason of each agent `drop_evicted` returned, in the dict it returns. dispatch's CLI, `commit_task --dispatch` and `fleet spawn --for-dispatch` all print through `render(*run(...))`, so all three show it with no change of their own. An agent `drop_evicted` kept (busy again since the plan) prints its reason without the suffix. assign.py's own `evict=` line removes nothing and stays as it is.
Ruling: the suffix goes at the end, so `evict=<id> <reason>` stays a prefix of the line for every existing reader (lead's own).

### 2 Review hold (#1608)

Evidence: the reporting run (version 1.9.15) ran with the fleet off: `commit_task T2 --dispatch` printed `T4 fresh`, then the coordinator started an in-process package-reviewer for T2 (Complexity 6) while T4's implementer edited the same two files. With the fleet on, #741 already orders such a group: `fleet spawn --for-review T2` refuses while a task sharing T2's files is uncommitted, and the review hint says `held until T4 commits`. A running review with an uncommitted sharer then arises only through a `- Hold`/`- Release` pair or a `--package` review; dispatch never looked at reviewers (fleet_running skips every role but implementer).

Fleet on, the hold: a package review is open for task Tn when fleet.json (fleet on) holds a worker with role `package-reviewer`, `state_dir` absent or resolving to the run folder, and Tn in its `review` list, and either
- its state is `busy` or `blocked`, or
- it reported (any other state), its report `<run folder>/fleet/reports/<label>.json` (`label` = the worker's `task`, else `last_task`, cut at its first comma) has a non-empty `files` list, and Tn's newest ledger `commit Tn <sha>` line has a git committer time (`git log -1 --format=%ct <sha>` in the run folder's parent) earlier than the worker's `sent` (milliseconds). A git error counts as committed (no hold).
Each plan task that is neither committed nor running and shares a path with Tn (Owns plus Also-touches, exact string equality, as fleet_io.share_group compares) is held. A ledger `- Hold` reason wins over a review reason for the same task.
Reason text: busy or blocked `shares <paths> with Tn under package review (Wn); offered once Wn reports and its fixes are committed`; reported `shares <paths> with Tn under package review (Wn reported; run commit_task Tn for its fixes)`. `<paths>` are the shared paths in the held task's order, joined by `, `.

Fleet off, the line: with no review record to read, dispatch names the order #741 rules. When fleet.json is absent or off, for each task on this round's stdout lines (batch members split on commas; ids the plan lacks skipped) and each committed task Tn sharing a path with it, in plan order, stderr gets one line:
`shares=T4 T2 tools/maxapp, tools/tests/maxapp_test.sh: review T2 together with T4 once T4 commits, not while T4 runs; a review of T2 already running: sl hold T4 --reason "T2 under review" first`
Ruling: [scope] #1608's "hold the task until the review is committed" is built for the fleet only; with the fleet off no tool records an in-process review, so dispatch prints the `shares=` line instead of holding (lead's own).
Ruling: review-first (holding every sharer of a committed task whose review is due) is not built: it would deadlock against #741's `for_review` refusal, which waits for the sharers (lead's own).
Ruling: no performance figures: the hold reads fleet.json once per call (dispatch already reads it) and runs git only for a reported reviewer with changed files (lead's own).

## Main diagram

```mermaid
flowchart LR
  FJ[fleet.json reviewer records] --> RH[next_tasks.review_held]
  REP[fleet reports files] --> RH
  LED[progress.md commit lines] --> RH
  RH --> NT[next_tasks.main held]
  RH --> DR[dispatch.run held]
  DR --> PD[plan_dispatch ready set]
  DR --> SH[fleet off: shares= lines]
  DR --> EV[evict reason plus removed from pool]
```

## File structure

- skills/subagent-driven-development/scripts/dispatch.py: evict suffix, review holds merged, `shares=` lines, docstring.
- skills/subagent-driven-development/scripts/next_tasks.py: `task_paths`, `review_held`, merge in `main`.
- docs/tools.md: `dispatch` and `next_tasks` rows.
- tests/scripts/test_dispatch_evict_removed_1564.py, tests/scripts/test_review_held_1608.py, tests/scripts/test_dispatch_review_hold_1608.py: new tests.

## Task graph

```mermaid
flowchart LR
  T1[evict suffix]
  T2[review_held]
  T3[dispatch wiring and docs]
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
  T2 next_tasks holds the sharers of a tas :t2, 0, 1053s
  T3 dispatch holds review sharers and nam :t3, 1053, 1039s
  section lane 2
  T1 evict line says the agent left the po :t1, 0, 1014s
```

critical path: T2 → T3 (34.9 min) · peak width 2 · predicted build 34.9 min · predicted total ≈ 65.4 min

## Section: dispatch

**Probe entry:** none (CLI scripts; the cases are named tests in each task)

### T1 evict line says the agent left the pool · Complexity 2 (O-1) · Est. context 28k
**Owns:** skills/subagent-driven-development/scripts/dispatch.py, tests/scripts/test_dispatch_evict_removed_1564.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Covers:** 1 Evict line (#1564)
**Consumes:** none (existing dispatch.run, dispatch.drop_evicted, dispatch.render)
**Produces:** none (run keeps its signature; only the reason strings of removed agents change)
**Review Focus:** `test_evict_line_says_removed`; `test_kept_agent_has_no_suffix`
**Test code:** tests/scripts/test_dispatch_evict_removed_1564.py imports `AGENTS, pool_file, read, go` from test_dispatch_evict and `mixed` from test_routing (as test_dispatch_evict.py does):
- `test_evict_line_says_removed`: `p = mixed(tmp_path)`, `f = pool_file(tmp_path, AGENTS)`, `cp = go(tmp_path, p, f)`: `cp.err` holds `evict=s_old 20 tasks done; removed from pool` and `evict=h_old 20 tasks done; removed from pool`; `read(f)` lists no `s_old`; then `run(SCRIPTS / "pool.py", "remove", "s_old", "--pool", f)` exits 2 with `unknown agent: s_old` on stderr.
- `test_run_returns_suffixed_reasons`: `dispatchmod.run(str(p), f, tmp_path / "l.md", gate=False)` returns an evict dict whose `s_old` value is `20 tasks done; removed from pool`.
- `test_kept_agent_has_no_suffix`: monkeypatch `dispatchmod.drop_evicted` to return `[]`; `dispatchmod.run(...)` returns `s_old` with the value `20 tasks done` exactly.
**Steps:** 1 write the tests, 2 run: FAIL (record the red summary line), 3 in `run`, right after `gone = drop_evicted(pool_path, evict)`: `evict = {k: (v + "; removed from pool" if k in gone else v) for k, v in evict.items()}`; update the module docstring's stderr sentence to `evict=<id> <reason>; removed from pool`, 4 run: PASS, plus tests/scripts/test_dispatch_evict.py, test_dispatch_prime_budget.py, test_reuse_accounting_901.py, test_fleet_for_dispatch.py, test_fleet_dispatch_round.py, test_routing.py, test_spawn_free.py, test_pool.py.
**Notes:** check `pool.py remove`'s flags with `pool.py --help` before writing the third assertion; drop that assertion only if `remove` takes no `--pool`, and say so.

### T2 next_tasks holds the sharers of a task under package review · Complexity 5 (O-1) · Est. context 42k
**Owns:** skills/subagent-driven-development/scripts/next_tasks.py, tests/scripts/test_review_held_1608.py
**Components:** 1
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 2 Review hold (#1608)
**Consumes:** fleet_state.load(sd) -> dict (existing) · parse_plan, parse_owns, _field, held_tasks (existing, next_tasks)
**Produces:** next_tasks.task_paths(info: dict[str, dict[str, Any]], tid: str) -> list[str] · next_tasks.review_held(plan: str | Path, sl_dir: str | Path, committed: Iterable[str], running: Iterable[str] = ()) -> dict[str, str]
e.g. task_paths(parse_plan(plan), "T2") -> ["tools/maxapp", "tools/tests/maxapp_test.sh"] for a task with `**Owns:** tools/maxapp` and `**Also-touches:** tools/tests/maxapp_test.sh`
e.g. review_held(plan, sd, ["T1", "T2"]) -> {"T4": "shares tools/maxapp with T2 under package review (W3); offered once W3 reports and its fixes are committed"} with W3 busy, role package-reviewer, review ["T2"], T4 owning tools/maxapp
e.g. review_held(plan, sd, ["T1", "T2"]) -> {} with the fleet off, or with W3 stopped and a report whose files list is empty
**Review Focus:** `test_reported_with_files_holds_until_commit`; `test_other_run_worker_ignored`; `test_ledger_hold_wins`
**Test code:** tests/scripts/test_review_held_1608.py; plan via `make_plan` (test_plan_tools) with T1 `src/a.py`, T2 `tools/maxapp`, T4 `tools/maxapp, src/d.py`, T5 `src/e.py`; add an `**Also-touches:** src/e.py` line under T2's Owns by text replace for the Also-touches case. Helper `fleet(sd, workers, on=True)` writes fleet.json as test_dispatch_fleet_busy_553.py does. Reviewer record: `{"role": "package-reviewer", "state": S, "task": "review-T2", "review": ["T2"], "sent": MS}`.
- `test_task_paths_owns_and_also`: `task_paths(info, "T2")` -> `["tools/maxapp", "src/e.py"]` with the Also-touches line, `["tools/maxapp"]` without.
- `test_busy_reviewer_holds_sharer`: W3 busy -> `{"T4": "shares tools/maxapp with T2 under package review (W3); offered once W3 reports and its fixes are committed"}`; T5 not held; the same for state `blocked`.
- `test_committed_or_running_sharer_not_held`: T4 in committed -> `{}`; T4 in running -> `{}`.
- `test_fleet_off_or_no_reviewer`: fleet `on: false` -> `{}`; no fleet.json -> `{}`; a busy `implementer` with `review` -> `{}`.
- `test_reported_with_files_holds_until_commit`: git repo at tmp_path (`git init`, one commit of a file with `GIT_COMMITTER_DATE=@1000000000 +0000`); ledger `- commit T2 <that sha> t2`; W3 state `stopped`, `last_task` `review-T2`, task None, `sent` `1000000500000`; report `sd/fleet/reports/review-T2.json` `{"files": ["tools/maxapp"]}` -> T4 held with `shares tools/maxapp with T2 under package review (W3 reported; run commit_task T2 for its fixes)`. A second commit dated `@1000000900` and its ledger line appended -> `{}`. Report `files` `[]` -> `{}` before the second commit too. No report file -> `{}`.
- `test_git_error_counts_as_committed`: the ledger sha `deadbeef1` (no such object), W3 reported with files -> `{}`.
- `test_other_run_worker_ignored`: W3 busy with `state_dir` of another folder -> `{}`; with `state_dir` equal to sd -> held.
- `test_also_touches_shares`: T5 owns `src/e.py`, T2 Also-touches `src/e.py`, W3 busy -> T5 held with `shares src/e.py with T2 ...`.
- `test_ledger_hold_wins`: `main(["--plan", str(plan), "--committed", "T1,T2"])` with the ledger `progress.md` beside the plan holding `- Hold T4: waits for ssh` and W3 busy: stderr holds `held=T4 waits for ssh` and no `under package review`; stdout lacks `T4`. Without the Hold line: stderr holds `held=T4 shares tools/maxapp with T2 under package review (W3)`.
**Steps:** 1 tests, 2 run: FAIL (record the red summary line), 3 implement `task_paths` (info owns plus `parse_owns(_field(body, "Also-touches"))` of the task's `body`, order kept, duplicates dropped) and `review_held` as the Design section says (fleet_state through `sibling("fleet_state")`, an ImportError or unreadable fleet.json returns `{}`); in `main`: `held = {**review_held(a.plan, state.plan_dir(a.plan), done, busy), **held_tasks(...)}` after `done, busy` are known, 4 run: PASS, plus tests/scripts/test_dispatch_committed_hold.py, test_dispatch_unstable.py, test_review_hold_741.py.
**Notes:** the run folder passed as `sl_dir` is the `.superlite` folder; git runs with `cwd=Path(sl_dir).parent`. Keep `review_held` free of fleet_io imports (fleet_io pulls in herdr_client); read the report JSON directly.

### T3 dispatch holds review sharers and names the review order with the fleet off · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/dispatch.py, docs/tools.md, tests/scripts/test_dispatch_review_hold_1608.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** 2 Review hold (#1608)
**Consumes:** next_tasks.task_paths(info: dict[str, dict[str, Any]], tid: str) -> list[str] (T2) · next_tasks.review_held(plan: str | Path, sl_dir: str | Path, committed: Iterable[str], running: Iterable[str] = ()) -> dict[str, str] (T2)
**Produces:** dispatch.share_lines(lines: Sequence[tuple[str, str]], info: dict[str, dict[str, Any]], committed: Iterable[str]) -> list[str]
e.g. share_lines([("T4", "fresh tier=sonnet")], info, ["T2"]) -> ['shares=T4 T2 tools/maxapp: review T2 together with T4 once T4 commits, not while T4 runs; a review of T2 already running: sl hold T4 --reason "T2 under review" first']
**Review Focus:** `test_dispatch_holds_sharer_of_busy_review`; `test_fleet_off_prints_shares_line`; `test_commit_task_dispatch_prints_shares_line`
**Test code:** tests/scripts/test_dispatch_review_hold_1608.py, plan and fleet.json as in T2's tests (T1 `src/a.py`, T2 `tools/maxapp`, T4 `tools/maxapp, src/d.py`, edges T2 --> T4), pool.json `{"agents": []}`, ledger `progress.md` in the run folder with `- commit T1 ...` and `- commit T2 ...` lines, CLI through `run(DISPATCH, "--plan", plan, "--pool", sd / "pool.json", "--ledger", led, cwd=tmp_path)`:
- `test_dispatch_holds_sharer_of_busy_review`: fleet on, W3 busy reviewing T2: no stdout line starts with `T4 `; stderr holds `held=T4 shares tools/maxapp with T2 under package review (W3)`; W3 `stopped` with no report: a `T4 ` line is offered.
- `test_fleet_off_prints_shares_line`: fleet.json absent: a `T4 ` line is offered and stderr holds the e.g. line above with `tools/maxapp`; T1 shares nothing, so exactly one `shares=` line.
- `test_fleet_on_prints_no_shares_line`: fleet on, no reviewer: `T4 ` offered, no `shares=` in stderr.
- `test_share_lines_batch_and_unknown`: `share_lines([("T4,T5", "agent=a tier=sonnet"), ("T0", "wave0 tier=haiku")], info, ["T2"])` with T5 owning `src/e.py` -> one line for T4 only.
- `test_commit_task_dispatch_prints_shares_line`: as test_spawn_free.py drives `commit_task --dispatch` (ENV, git, write), fleet off, T2 committed through commit_task: its stderr holds `shares=T4 T2 tools/maxapp`.
**Steps:** 1 tests, 2 run: FAIL (record the red summary line), 3 in `run`: `held = {**nt.review_held(plan, sd, done, busy), **<ledger holds>}` before `w0` (sd = the pool's run folder); after the `held=` lines, when `fleet_state` is None or `not fleet_state.is_on(sd)`, print each `share_lines(lines, nt.parse_plan(plan), done)` line to stderr; `share_lines` walks the stdout lines in order, each member in batch order, each committed task in plan order; docstring: the review hold and the `shares=` line, one sentence each; docs/tools.md `dispatch` row: the `; removed from pool` suffix, the review hold and the `shares=` line; `next_tasks` row: the review hold, 4 run: PASS, plus every test T1 and T2 named and tests/scripts/test_docs_*.py that read docs/tools.md.
**Notes:** the doc contract tests (tests/scripts/doc_contract_*.py) may pin docs/tools.md text: run them and keep them green.

## Review Focus

Package dispatch: app type CLI scripts; categories state (when a hold opens and lifts) and protocol (stderr line formats other tools read). Cases are named in T1 to T3.

## Self-review

Every issue maps to a task (#1564 T1, #1608 T2 and T3). T1 and T3 share dispatch.py and run in order through the T1 --> T3 edge; T2 runs alongside T1. No placeholders; each Produces line has examples; T3 consumes only T2's names.
