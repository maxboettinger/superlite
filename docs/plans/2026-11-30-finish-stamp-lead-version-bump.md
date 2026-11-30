# finish always prints a stamp line; a plan task may bump the version (#1246, #1245)

**Goal:** every `sl finish` prints exactly one `stamp:` line (the run to make, or `stamp: none (<why>)`), and a plan lead's brief lets a plan task bump the version.
**Architecture:** `finish.stamp_line` returns a line for every archive outcome instead of `None`; `finish.summary(archive=True)` prints it also when nothing was archived. Texts: `fleet_lead.plan_brief`'s never-line, `backlog_brief.FINISH_ORDER`, docs/tools.md finish row.
**Tech stack:** Python 3.10+ stdlib, pytest (through `sl run_tests`).
**Spec:** this file, section Design; issues #1246, #1245.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
LAYERS: unit

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Existing tests stay green; an existing test file changes only when the task Owns it. Verify with `sl run_tests --fast <own test files> --task Tn`. No version edits.
- Tests that need git build a temp repo (`git init`, `user.name`/`user.email` set locally, one initial commit, `.superlite/` in `.git/info/exclude`); never touch the real checkout.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b380-finish-stamp-lead-version-bump/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: no ship gate wins over every archive outcome: a project whose `.maxapp` sets no `test_paths` and no `smoke_plan` with `ui_paths` (or has no `.maxapp`) always gets `stamp: none (no ship gate: ...)`, since `maxapp ship` then checks no stamp (lead's ruling) - cost if wrong: one wording change.
Ruling: a failed archive commit with a gate prints a run line (commit the archives, then the gate run), not `stamp: none`, because a run is still owed (lead's ruling) - cost if wrong: one wording change.
Ruling: the line is printed on every `sl finish` summary (`summary(archive=True)`, the only caller `main` uses); `summary(archive=False)` library and test calls and the two refusals (bad `--trailer`, applied render edits) print none (lead's ruling) - cost if wrong: a golden test changes.
Ruling: #1245 changes only `fleet_lead.plan_brief`'s line to the issue's own wording; the backlog lead brief's `Ship: NOT approved. Do not rebase, bump or ship` stays, since a backlog batch's version is bumped by the ship step `bump`, not by a plan task (lead's ruling) - cost if wrong: one clause.
Ruling: with a gate and no archive commit (`unchanged`, `none`) finish names the gate run "unless they already ran green on it" instead of `stamp: none`: finish cannot know whether HEAD has a stamp, and a second finish after an archive commit would otherwise skip the owed run (package review W3; supersedes N2 in T1's frozen block) (lead's ruling) - cost if wrong: one extra maxapp test run.
Ruling: docs/tools.md (finish row) is edited by this batch; no open batch lists it (lead's ruling).

## Design

### What the issues ask
#1246: `finish.stamp_line` returns None without a ship gate, and `archive_lines` asks for it only after an archive commit, so a lead cannot tell whether an earlier full run covers the shipped tree. Expected: one `stamp:` line on every finish path. #1245: `fleet_lead.py` line 258 forbids every version bump even when the plan holds a version task; expected: the plan task wins.

### finish (T1)
`stamp_line(root, sha, state="committed") -> str`, state one of `committed`, `failed`, `unchanged`, `checkpoints`, `none` (nothing archived). Gates read as today (`testcmd.read_maxapp(root)`, a read error means no gates): `{cmds}` is `maxapp test`, `maxapp smoke` or `maxapp test and maxapp smoke`; `{root}` is the path passed in; `{sha10}` is `sha[:10]`.
- N1, no gate (any state): `stamp: none (no ship gate: {root}/.maxapp sets no test_paths and no smoke_plan with ui_paths)`
- S, `committed`: unchanged text `stamp: the archive commit {sha10} is newer than every full run; maxapp ship needs a stamp for HEAD's exact tree: run {cmds} in {root} now and commit nothing after it (#1175)`
- S2, `failed`: `stamp: the archives are not committed; commit them, then run {cmds} in {root} and commit nothing after it (#1246)`
- N2, `unchanged` or `none`: `stamp: no archive commit; maxapp ship needs a stamp for HEAD's exact tree: run {cmds} in {root} unless they already ran green on it, and commit nothing after it (#1246)` (package review ruling; T1's block keeps the first wording)
- N3, `checkpoints`: `stamp: none (no archive commit: this run's tasks are checkpoints; finish names the run after sl autocommit apply)`

`archive_lines` puts the stamp line right after the `archived:` line for all four outcomes (checkpoints included), before the dirty-tree WARNING. `summary(..., archive=True)` with no archive block (no plan file, or `keep_in_plans` returned nothing) appends `stamp_line(root, "", "none")` and a blank line where the archive block would stand (root = the run folder's parent, as for `archive_lines`).

### Texts (T2)
- `fleet_lead.plan_brief`: `Commit every task with commit_task on this worktree's branch. Never push, merge, open a pull request, bump a version (unless a plan task says to) or ship: main decides the integration after your DONE.`
- `backlog_brief.FINISH_ORDER`: `then the run its \`stamp:\` line names, on that clean tree, then ship;` becomes `then the run its \`stamp:\` line names, on that clean tree (none for a \`stamp: none (<why>)\` line), then ship;`; the rest unchanged.

```mermaid
flowchart LR
  F[finish summary archive=True] --> A{archives kept?}
  A -->|yes| C[commit_archives: committed / unchanged / failed / checkpoints]
  A -->|no| N[state none]
  C --> L[stamp_line root, sha, state]
  N --> L
  L --> O["one stamp: line"]
```

## Coverage
**Coverage:** off (bounded change to an existing flow; rulings above)

## File structure
- `skills/subagent-driven-development/scripts/finish.py`: `stamp_line` states, the no-archive stamp line (T1).
- `tests/scripts/test_finish_archive_commit_1175.py` (pins updated), `tests/scripts/test_finish_stamp_none_1246.py` (new) (T1).
- `docs/tools.md`: finish row (T1).
- `skills/subagent-driven-development/scripts/fleet_lead.py`, `skills/subagent-driven-development/scripts/backlog_brief.py`, `tests/scripts/test_lead_brief_texts_1245_1246.py` (new) (T2).

## Task graph
```mermaid
flowchart LR
  T1[finish stamp line on every path]
  T2[lead brief texts]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 finish stamp line on every path :t1, 0, 208s
  section lane 2
  T2 lead brief texts :t2, 0, 177s
```

critical path: T1 (3.5 min) · peak width 2 · predicted build 3.5 min · predicted total ≈ 12.0 min (target ✗ 11.0)

## Package: finish stamp and lead briefs
App type: CLI script (finish) and generated text. Categories: state (archive outcomes, checkpoint mode), file (`.maxapp` present, missing, partial gates).
**Probe entry:** none (Ruling: finish needs a run folder, a ledger and a git repo; its cases are named tests on temp repos).

### T1 finish stamp line on every path · Complexity 3 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/finish.py, tests/scripts/test_finish_archive_commit_1175.py, tests/scripts/test_finish_stamp_none_1246.py, docs/tools.md
**Components:** 1
**LOC owned:** 130
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (1 component, about 130 LOC, fast tests)
**Covers:** "finish (T1)"
**Consumes:** none
**Produces:** finish.stamp_line(root, sha: str, state: str = "committed") -> str
e.g. stamp_line(root_without_maxapp, "", "none") -> f"stamp: none (no ship gate: {root}/.maxapp sets no test_paths and no smoke_plan with ui_paths)"
e.g. stamp_line(root_with_test_paths, "", "unchanged") -> "stamp: none (no archive commit: finish left HEAD as it was, so a full run on HEAD still covers it)"
e.g. stamp_line(root_with_test_paths, "", "failed") -> f"stamp: the archives are not committed; commit them, then run maxapp test in {root} and commit nothing after it (#1246)"
**Review Focus:** state: `test_every_finish_prints_one_stamp_line` (each case below: exactly one output line starts with `stamp:`); `test_no_gate_wins` (no `.maxapp`: committed, unchanged, checkpoints and hook-refused runs all print N1 with `{root}` = the repo's resolved path; `.maxapp` `smoke_plan=x` alone prints N1); `test_unchanged_with_gate_prints_n2` (`test_paths=Sources`, second finish: N2); `test_failed_commit_with_gate_prints_s2` (pre-commit hook exits 1, `test_paths=Sources`: S2 with `maxapp test`); `test_checkpoints_with_gate_print_n3`; `test_no_archive_prints_stamp_line` (plan "" so nothing is archived: no `archived:` line; with `test_paths=Sources` N2, without `.maxapp` N1, followed by a blank line); `test_summary_without_archive_prints_no_stamp` (`summary(..., archive=False)` output holds no `stamp:` line); file: `test_tools_finish_row_names_stamp_none` (docs/tools.md finish row holds `stamp: none (<why>)` and `#1246`).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 run every test under tests/scripts that names `finish` in its file name with `--task T1`
**Notes:** update the five `line(out, "stamp:") is None` asserts in test_finish_archive_commit_1175.py to the N1/N2 text each case now prints (the last one in `test_stamp_line_only_with_gates`, `.maxapp` `test_paths=Sources` with no change, is N2). Reuse that file's `repo` fixture and `run` helper (import them or copy them) for the new file. docs/tools.md finish row: replace `prints \`stamp:\` when a \`maxapp ship\` test stamp needs one more run on the new HEAD` with `prints one \`stamp:\` line on every finish: the run a \`maxapp ship\` test stamp needs on HEAD (after the archive commit, or once a failed one is made), else \`stamp: none (<why>)\` for no ship gate, no archive commit or checkpoint tasks (#1246)`; check that test_docs_tools_1106.py and every test reading docs/tools.md stay green.

### T2 lead brief texts · Complexity 1 · Est. context 22k
**Owns:** skills/subagent-driven-development/scripts/fleet_lead.py, skills/subagent-driven-development/scripts/backlog_brief.py, tests/scripts/test_lead_brief_texts_1245_1246.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1.5 min (1 component, about 40 LOC, fast tests)
**Covers:** "Texts (T2)"
**Consumes:** none
**Produces:** fleet_lead.plan_brief(plan, worktree, sl) -> str · backlog_brief.FINISH_ORDER: str
e.g. "bump a version (unless a plan task says to) or ship: main decides the integration after your DONE." in fleet_lead.plan_brief("p.md", "/r/b", "/s/sl") -> True
e.g. "on that clean tree (none for a `stamp: none (<why>)` line), then ship;" in backlog_brief.FINISH_ORDER.format(sl="/x/sl") -> True
**Review Focus:** `test_plan_brief_lets_a_plan_task_bump` (the plan brief holds the exact new line `Commit every task with commit_task on this worktree's branch. Never push, merge, open a pull request, bump a version (unless a plan task says to) or ship: main decides the integration after your DONE.` and no longer `bump a version or ship`); `test_finish_order_names_stamp_none` (second example; `FINISH_ORDER` still starts `Finish order (#1175): commit every task`); `test_backlog_brief_keeps_ship_bump_rule` (`Do not rebase, bump or ship` still in backlog_brief.py's source).
**Steps:** 1 failing tests, 2 run: FAIL, 3 edit the two strings, 4 run: PASS, 5 run tests/scripts/test_fleet_plan_lead_906.py, test_backlog_brief_jira_208.py, test_lead_brief_finish_order_1175.py, test_docs_trailers_1218.py and test_docs_b273_fleet.py with `--task T2`
**Notes:** only the two string edits in Design "Texts (T2)"; touch nothing else in either file.

## Review Focus
- finish: exactly one `stamp:` line on every `sl finish` summary; no gate gives N1 whatever happened; a gate gives S, S2, N2 or N3 by outcome; the existing S text is byte-identical.
- texts: the plan lead brief allows a plan version task; FINISH_ORDER says a `stamp: none` line owes no run.

## Self-review
Both Design items map to T1 and T2; no edges (T2 quotes T1's line shape only); no file is owned twice.
