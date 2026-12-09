# B502: sl finish archives beside the plan, counts every ruling, folds scope blocks and spares docs-only reruns (#1558 #1560 #1571 #1572 #1580 #1588)

**Goal:** six `sl finish` fixes: one feedback entry per run for commit_task scope blocks (#1558); the archive lands beside the plan or in the checkout's existing plans folder, never in a new folder, with a topic name and a `**Archive:** none` opt-out (#1560); an inline follow-up run archives its progress.md beside the earlier run's plan (#1571); the archive commit takes the plan's untracked spec (#1572); rulings come from notes.md and accepted or wontfix incident resolutions too (#1580); a commit after the full run that changed only plan, spec or not_code paths asks for no rerun (#1588).
**Architecture:** run_archive.py decides where an archive goes (`plans_dir`, `archive_target`, `keep_in_plans`, `keep_followup`); finish.py reads the run (rulings, stops, test result) and commits the archives (`archive_files`, `archive_lines`). No new module.
**Tech stack:** Python 3.11+, pytest through `sl run_tests`; ruff ANN/PYI and ty gates (tests/scripts/test_ruff_check_1360.py, test_ty_check_1356.py).
**Spec:** issues #1558 #1560 #1571 #1572 #1580 #1588 (their Expected lines and #1560's owner comment); the Design section of this file.
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/finish.py, skills/subagent-driven-development/scripts/run_archive.py, docs/tools.md (the `finish` row only), tests that pin changed text, and new test files under tests/scripts/. Never edit autocommit.py, plan_tools.py, commit_task.py, pt_review.py, report.py, testcmd.py, suite_stamp.py, feedback.py or any other file (other batches hold or list them); import from them.
- Every edited or new product line keeps a trailing `# O(...)` comment like its neighbours; new public functions get a type-annotated signature (ruff ANN, ty).
- Keep every documented behaviour not named below. Existing pinned texts stay byte-identical unless a task names the change: `rulings: N`, `scope rulings: N`, `- committed after this full run: <ids> (it does not cover them; rerun sl run_tests --full)`, `history: no plan document (inline run); nothing recorded`, the `archived:` and `stamp:` lines.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b502-finish-archive-and-report/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Where an archive goes (#1560, Max's B237 decision "docs/plans next to the plan", read with #1560's owner comment):
- A plan file inside the checkout and outside `.superlite/` keeps its archive beside it: only `<stem>.progress.md` is copied (its build report is already written beside it), whatever the folder is called (`docs/plans`, `docs/superlite/plans`, `docs/superpowers/plans`).
- A plan under `.superlite/` (or outside the checkout) goes to the checkout's existing plans folder: `plans_dir(root)` = `docs/superpowers/plans` when it is a folder, else `docs/plans` when it is a folder, else the `docs/*/plans` folder holding the most `.md` files (ties: name order), else `docs/plans` (not created). When that folder does not exist, nothing is archived and finish says why. No archive code creates a folder.
- The stem of a `.superlite` plan named `plan.md` is the slug of its first `# ` heading (lowercase, each run of characters outside `a-z0-9` becomes `-`, ends stripped, cut to at most 60 characters at a `-`), falling back to `plan`; a stem with no `YYYY-MM-DD-` prefix gets today's. Other stems stay.
- A plan header `**Archive:** none` (read with `autocommit.header_fields`, value compared case-insensitively after `autocommit.clean_value`) archives nothing.

Ruling: a `.superlite` plan in a checkout with no plans folder is not archived into the repository (because #1560 asks never to create a plans folder and `sl orchestrator end` already keeps plan, build report and progress.md in the main checkout's `.superlite/runs/`); finish prints `archived: none (<reason>; sl orchestrator end keeps the plan, build report and progress.md in <archive folder>)`.
Ruling: #1558 folds every open commit_task scope block of the run into one feedback entry (target `scope blocks: N files outside Owns (a, b, c, +K more)`), not zero entries (because repeated scope blocks can still mean a wrong `Owns:` line, and triage groups commit_task entries by tool and reason, so one entry per run keeps the signal); import and syntax blocks keep one entry each (they name a real error). The `superlite stops this run:` line keeps counting each block.
Ruling: #1580 counts `Ruling:` lines of `<run folder>/notes.md` (outside fenced code, as `plan_rulings` reads a plan) and incident resolutions whose resolution is `accepted` or `wontfix` (a decision not to fix), written by `incident resolve` (context `<resolution>: <text>`, agent not `commit_task`); `fixed`, `resolved` and `closed` are fixes, not rulings. With none, finish adds `- none recorded: finish reads Ruling: lines in progress.md, notes.md, the plan and spec.md, and accepted or wontfix incident resolutions` under `rulings: 0`.
Ruling: #1588's quiet paths are the plan file, the spec its `**Spec:**` header names, files beside the plan whose name starts with `<plan stem>.`, and paths that `.superlite/test-cmd.json` `not_code` globs match (`testcmd.not_code_globs`, `suite_stamp.is_not_code`); every other path counts as a test input, because superlite's own docs tests read docs/*.md, so a blanket `*.md` rule would hide a needed rerun. A commit whose files git cannot list counts as a test input (the old warning stays).
Ruling: #1571 finds the earlier run through the main checkout's run archive (`run_dirs`, newest first, `run.json` `plan` a file in the checkout outside `.superlite/`) and copies the inline run's progress.md beside that plan as `<plan stem>.followup.progress.md` (`-2`, `-3` on a clash with other bytes); with no such run finish prints where `sl orchestrator end` moves it.
Ruling: #1572 adds the plan's `**Spec:**` file to the archive commit when it is a file in the checkout outside `.superlite/` (first whitespace word of the value, backticks and quotes stripped, resolved against the checkout root, then the plan's folder); a tracked, unchanged spec makes no change.

## Main diagram

```mermaid
flowchart LR
  F["finish.summary"] -->|"plan, run folder"| AT["run_archive.archive_target"]
  AT --> PD["run_archive.plans_dir"]
  F --> K["run_archive.keep_in_plans"]
  F -->|"inline run"| KF["run_archive.keep_followup"]
  KF --> RD["run_archive.run_dirs"]
  F --> AL["finish.archive_lines"] --> AF["finish.archive_files + plan_spec"]
  F --> RU["rulings: ledger, plan, notes.md, spec.md, resolution_rulings"]
  F --> AS["finish.after_split"]
  M["finish.main"] --> AU["finish.auto_stops"] --> LA["finish.log_auto"]
```

## File structure

- skills/subagent-driven-development/scripts/run_archive.py: `plans_dir`, new `archive_target`, `keep_in_plans` without mkdir, new `keep_followup`; module docstring lists them.
- skills/subagent-driven-development/scripts/finish.py: new `auto_stops`, `resolution_rulings`, `plan_spec`, `after_split`; `summary`, `main`, `archive_files`, `archive_lines` wired.
- docs/tools.md: the `finish` row names the new behaviour.
- tests/scripts/test_archive_target_1560.py, test_keep_followup_1571.py, test_finish_auto_fold_1558.py, test_finish_rulings_1580.py, test_finish_after_split_1588.py, test_finish_archive_1560_1571_1572.py (new); test_keep_in_plans_827.py and test_run_archive_plans_folder_1175.py (fixtures that relied on a created folder).

## Task graph

```mermaid
flowchart LR
  T1[archive target]
  T2[finish rulings stops after]
  T3[finish archive wiring]
  T4[finish stop and quiet fixes]
  %% taskgraph
  T1 --> T3
  T2 --> T3
  T3 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 rulings from notes and resolutions fo :t2, 0, 948s
  T3 finish archives beside the plan the f :t3, 948, 902s
  T4 exact quiet files scope blocks from r :t4, 1851, 894s
  section lane 2
  T1 archive beside the plan or in the exi :t1, 0, 905s
```

critical path: T2 → T3 → T4 (45.8 min) · peak width 2 · predicted build 45.8 min · predicted total ≈ 72.4 min

## Section: archive

### T1 archive beside the plan or in the existing plans folder · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/run_archive.py, tests/scripts/test_archive_target_1560.py, tests/scripts/test_keep_followup_1571.py, tests/scripts/test_keep_in_plans_827.py, tests/scripts/test_run_archive_plans_folder_1175.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** autocommit.header_fields(plan: str | Path) -> dict[str, str] (existing) · autocommit.clean_value(text: str) -> str (existing) · run_archive.run_dirs(sd: Path) -> list[Path] (existing) · run_archive.read_manifest(run: Path) -> dict[str, Any] (existing)
**Produces:** run_archive.plans_dir(root: Path) -> Path · run_archive.archive_target(plan: str, sd: str, today: str | None = None) -> tuple[Path | None, str, str] · run_archive.keep_in_plans(plan: str, sd: str, today: str | None = None) -> list[str] · run_archive.keep_followup(sd: str) -> tuple[str, list[str]]
- e.g. archive_target("<r>/docs/superlite/plans/2026-12-01-x.md", "<r>/.superlite") -> (Path("<r>/docs/superlite/plans"), "2026-12-01-x", "")
- e.g. archive_target("<r>/.superlite/plan.md" with first line "# B502: finish archive & report", "<r>/.superlite", today="2026-12-09"), <r>/docs/plans a folder -> (Path("<r>/docs/plans"), "2026-12-09-b502-finish-archive-report", "")
- e.g. archive_target("<r>/.superlite/plan.md", "<r>/.superlite") with no plans folder -> (None, "", "no plans folder in the checkout (docs/plans, docs/superpowers/plans or docs/*/plans)")
- e.g. archive_target(plan whose header holds "**Archive:** none", sd) -> (None, "", "plan header **Archive:** none")
- e.g. keep_followup("<r>/.superlite") with an archived run.json {"worktree": "<r>", "plan": "<r>/docs/plans/2026-12-01-x.md"} -> ("<r>/docs/plans/2026-12-01-x.md", ["docs/plans/2026-12-01-x.followup.progress.md"])
- e.g. keep_followup(sd) with no archived run of this checkout, or no progress.md -> ("", [])
**Review Focus:** `test_superlite_plans_folder_keeps_its_archive`; `test_no_plans_folder_creates_nothing`; `test_followup_second_copy_gets_suffix`
**Test code:** tests/scripts/test_archive_target_1560.py (tmp checkout `r` with `r/.superlite/progress.md` = b"prog"):
- `test_superlite_plans_folder_keeps_its_archive`: plan `r/docs/superlite/plans/2026-12-01-x.md`; keep_in_plans returns ["docs/superlite/plans/2026-12-01-x.progress.md"] and `r/docs/plans` does not exist.
- `test_plans_dir_picks_existing_docs_star_plans`: only `r/docs/a/plans` (1 .md) and `r/docs/b/plans` (2 .md) exist: plans_dir(r) == r/docs/b/plans; with none: r/docs/plans, not created.
- `test_superlite_plan_takes_heading_slug`: the second e.g. above; keep_in_plans copies plan, build reports present and progress as `docs/plans/2026-12-09-b502-finish-archive-report.*`.
- `test_slug_cut_at_60_on_a_dash`: a heading of 80 characters gives a slug of at most 60 that does not end in `-`.
- `test_no_heading_keeps_plan_stem`: `.superlite/plan.md` with no `# ` line -> stem `2026-12-09-plan`.
- `test_no_plans_folder_creates_nothing`: third e.g.; keep_in_plans returns [] and `r/docs` does not exist.
- `test_archive_none_header`: fourth e.g.; keep_in_plans returns [] and writes nothing, for a plan in docs/plans and for a `.superlite` plan.
tests/scripts/test_keep_followup_1571.py (monkeypatch `run_archive.archive_dir` to `tmp/runs`; a run folder `tmp/runs/20261201-100000-x/run.json`):
- `test_followup_beside_earlier_plan`: fifth e.g.; the copy holds the progress bytes.
- `test_followup_second_copy_gets_suffix`: a second call with other progress bytes writes `...x.followup-2.progress.md`; a third with the same bytes as the first returns the first name.
- `test_followup_newest_run_wins`: two archived runs, the newer (name order) names plan B: the copy is beside B.
- `test_followup_skips_superlite_and_missing_plans`: run.json plan under `.superlite/` or a gone file -> ("", []).
- `test_followup_no_progress`: no `.superlite/progress.md` -> ("", []).
- test_keep_in_plans_827.py and test_run_archive_plans_folder_1175.py: a case that expects a copy into `docs/plans` from a `.superlite` plan creates `docs/plans` first; the plans_dir-creates-nothing case stays.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (`sl run_tests --fast <the four test files> --task T1`)
**Notes:** keep_in_plans keeps its clash rule (`-2` unless same bytes) and fails open on OSError; remove its `dest.mkdir`. A plan outside the checkout is treated like a `.superlite` plan.

## Section: finish

### T2 rulings from notes and resolutions, folded scope blocks, docs-only commits · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/finish.py, tests/scripts/test_finish_auto_fold_1558.py, tests/scripts/test_finish_rulings_1580.py, tests/scripts/test_finish_after_split_1588.py, tests/scripts/test_run_scripts.py
**Components:** 3
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** finish.read_stops(path: str | Path, commands: bool = False) -> list[tuple[str, ...]] (existing) · finish.plan_rulings(plan: str | Path | None) -> list[str] (existing) · finish.commits_after_full(ledger: str | Path) -> list[str] (existing) · testcmd.config_source(root: Path) -> tuple[dict[str, Any] | None, str, str] (existing) · testcmd.not_code_globs(cfg: dict[str, Any] | None) -> list[str] (existing) · suite_stamp.is_not_code(path: str, globs: list[str]) -> bool (existing) · autocommit.header_fields(plan: str | Path) -> dict[str, str] (existing)
**Produces:** finish.auto_stops(path: str | Path) -> list[tuple[str, ...]] · finish.resolution_rulings(log: str | Path) -> list[str] · finish.plan_spec(plan: str | Path, root: Path) -> Path | None · finish.after_split(ledger: str | Path, root: Path, plan: str | Path | None) -> tuple[list[str], list[str]]
- e.g. auto_stops(log with open scope blocks on src/a.py, src/b.py, src/a.py and an import block src/c.py line 3 "T2: ImportError: x; nothing committed") -> [("exception", "commit_task", "scope blocks: 2 files outside Owns (src/a.py, src/b.py)", ""), ("exception", "commit_task", "src/c.py:3 ImportError: x", "")]
- e.g. resolution_rulings(log with {"file": "a.py", "line": 3, "context": "accepted: flaky on CI, kept", "resolution": "accepted", "agent": "coordinator"}) -> ["flaky on CI, kept (incident a.py:3, accepted)"]
- e.g. plan_spec("<r>/docs/plans/p.md" with header "**Spec:** `docs/specs/s.md` (approved)", Path("<r>")) -> Path("<r>/docs/specs/s.md") when that file exists, else None
- e.g. after_split(ledger "- tests full passed=5 failed=0 skipped=0 seconds=9.0\n- commit DC1 <sha of a commit changing only docs/plans/p.md>", r, "<r>/docs/plans/p.md") -> ([], ["DC1"]); a fake sha `abc1234` -> (["DC1"], [])
**Review Focus:** `test_scope_blocks_fold_into_one_entry`; `test_notes_and_accepted_resolutions_count`; `test_docs_only_commit_needs_no_rerun`; `test_unlisted_sha_keeps_warning`
**Test code:** tests/scripts/test_finish_auto_fold_1558.py:
- `test_scope_blocks_fold_into_one_entry`: the first e.g.; `main(["--plan", <tmp run folder>])` with a fake `feedback.add_auto` records exactly 2 calls, one target starting `scope blocks: 2 files outside Owns`.
- `test_more_than_three_names_say_more`: 5 scope-blocked files -> target `scope blocks: 5 files outside Owns (f1, f2, f3, +2 more)`; one file -> `scope blocks: 1 file outside Owns (f1)`.
- `test_resolved_block_is_no_stop`: a scope block a later entry resolved is not counted.
- `test_stops_line_still_counts_each_block`: summary's `superlite stops this run:` line says `3 exception (commit_task)` for the first e.g. log.
tests/scripts/test_finish_rulings_1580.py (summary on a tmp run folder):
- `test_notes_and_accepted_resolutions_count`: progress.md 1 Ruling, notes.md 2 (one inside a ``` fence, not counted, one `Ruling: [scope] x`), the e.g. resolution plus a `fixed:` one and a commit_task `accepted` one -> `rulings: 3`, `scope rulings: 1`, the resolution line listed.
- `test_duplicate_ruling_counts_once`: the same text in progress.md and notes.md -> `rulings: 1`.
- `test_zero_rulings_names_the_sources`: no ruling anywhere -> `rulings: 0` followed by the `- none recorded: ...` line from the Design section.
tests/scripts/test_finish_after_split_1588.py (a real git repo in tmp; commits made with `git -c user.name=t -c user.email=t@t commit`):
- `test_docs_only_commit_needs_no_rerun`: the fourth e.g.; summary prints `- committed after this full run, no test input changed: DC1 (plan, spec or not_code paths only; no rerun needed)` and no `rerun sl run_tests --full`.
- `test_spec_and_beside_files_are_quiet`: a commit touching the header's spec and `docs/plans/p.build-report.md` -> quiet.
- `test_not_code_glob_is_quiet`: `.superlite/test-cmd.json` `{"not_code": ["docs/**"]}` and a commit touching `docs/x.md` -> quiet.
- `test_code_commit_keeps_warning`: a commit touching `src/a.py` -> the existing `- committed after this full run: T4 (it does not cover them; rerun sl run_tests --full)` line.
- `test_unlisted_sha_keeps_warning`: the fake sha e.g. -> (["DC1"], []).
- `test_mixed_ids_print_both_lines`: one code and one quiet id -> both lines, code line first.
- tests/scripts/test_run_scripts.py: its `rulings: 0` assertion accepts the new `- none recorded:` line after it.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (`sl run_tests --fast <the four test files> tests/scripts/test_finish_593.py tests/scripts/test_finish_b237.py tests/scripts/test_finish_scope_850.py --task T2`)
**Notes:** `main` calls `log_auto(auto_stops(log), ...)`; summary's `stops_line(read_stops(log))` stays. In summary, rulings = ledger + plan + `plan_rulings(<ledger folder>/notes.md)` + spec.md (inline) + `resolution_rulings(log)`, distinct, in that order. The `ci_line` condition uses the code ids only. Files of a commit: `git -C <root> diff-tree --no-commit-id --name-only -r --root <sha>`; an id is quiet only when each of its commits after the full run lists at least one file and every file is quiet. `root` in summary is the run folder's parent.

### T3 finish archives beside the plan, the follow-up and the spec · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/finish.py, docs/tools.md, tests/scripts/test_finish_archive_1560_1571_1572.py, tests/scripts/test_finish_b237.py, tests/scripts/test_finish_archive_commit_1175.py, tests/scripts/test_commit_trailers_claims_1218.py, tests/scripts/test_finish_stamp_none_1246.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** run_archive.archive_target(plan: str, sd: str, today: str | None = None) -> tuple[Path | None, str, str] (T1) · run_archive.keep_in_plans(plan: str, sd: str, today: str | None = None) -> list[str] (existing) · run_archive.keep_followup(sd: str) -> tuple[str, list[str]] (T1) · finish.plan_spec(plan: str | Path, root: Path) -> Path | None (T2) · run_archive.archive_dir(sd: Path) -> Path (existing)
**Produces:** none (finish.archive_files, finish.archive_lines and finish.summary keep their signatures)
**Review Focus:** `test_untracked_spec_is_committed`; `test_inline_followup_archives_progress`; `test_no_plans_folder_says_why`
**Test code:** tests/scripts/test_finish_archive_1560_1571_1572.py (real git repo in tmp, model the setup on tests/scripts/test_finish_archive_commit_1175.py; `run_archive.archive_dir` monkeypatched to `tmp/runs`):
- `test_untracked_spec_is_committed`: plan `docs/plans/p.md` with `**Spec:** docs/specs/s.md`, both untracked; `finish.summary(..., archive=True)` commits both: `git ls-files docs/specs/s.md` names it and the `archived:` line lists it.
- `test_spec_under_superlite_is_not_committed`: `**Spec:** .superlite/spec.md` -> not in the archive commit.
- `test_no_plans_folder_says_why`: `.superlite/plan.md`, no plans folder -> the line `archived: none (no plans folder in the checkout (docs/plans, docs/superpowers/plans or docs/*/plans); sl orchestrator end keeps the plan, build report and progress.md in <tmp>/runs)`, then a `stamp:` line, and no `docs` folder.
- `test_archive_none_says_why`: `**Archive:** none` -> `archived: none (plan header **Archive:** none; ...)`.
- `test_superlite_plan_subject_uses_topic`: `.superlite/plan.md` headed `# B9 topic` with `docs/plans` present -> the archive commit subject ends `archive run 2026-...-b9-topic` (not `plan`).
- `test_inline_followup_archives_progress`: run folder with no plan and progress.md; archived run.json names `docs/plans/p.md` (committed) -> output keeps `history: no plan document (inline run); nothing recorded` and an `archived: docs/plans/p.followup.progress.md (committed ...` line.
- `test_followup_commits_only_its_ledger`: as above, but the earlier plan, its build report and its spec have uncommitted edits: the archive commit holds exactly `docs/plans/p.followup.progress.md`, and the three edits stay in the working tree.
- `test_inline_without_earlier_run_says_where`: no archived run -> `progress.md: not archived in the repository (no earlier planned run of this checkout); sl orchestrator end moves it to <tmp>/runs/`.
- test_finish_b237.py, test_finish_archive_commit_1175.py, test_finish_stamp_none_1246.py and test_commit_trailers_claims_1218.py: fixtures that archive a `.superlite` plan into an absent plans folder create that folder first (the nested-app case in its app folder); subject assertions that pinned `Archive run plan` take the heading-slug stem; trailer checks stay exact; keep one explicit no-folder case.
- docs/tools.md `finish` row: one sentence each for the archive place and `**Archive:** none`, the follow-up copy, the spec, notes.md and resolution rulings, the folded scope-block entry and the no-test-input line; run `sl run_tests --fast tests/scripts/test_docs_1175_finish_order.py tests/scripts/test_docs_b67_review_finish.py --task T3` after the edit.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (`sl run_tests --fast <the three test files> tests/scripts/test_finish_stamp_none_1246.py tests/scripts/test_finish_archive_subject_1375.py tests/scripts/test_finish_plan_folder_668.py tests/scripts/test_finish_stamp_none_1246.py tests/scripts/test_commit_trailers_claims_1218.py --task T3`)
**Notes:** `archive_files` appends `plan_spec(plan_path, root)` (inside root, not under `root/.superlite`). `archive_lines` takes the subject stem from `archive_target(plan, str(root / ".superlite"))[1]` when it is not empty, else the plan stem. For an inline run (`plan == ""`) with `archive`, `keep_followup(run_sd)` runs before the stamp line; its kept files go through `archive_lines(root, <earlier plan>, kept, ..., only=True)`: a new keyword `only: bool = False` makes `archive_lines` commit and list exactly `kept` (no plan, build report or spec), so a follow-up never commits edits to the earlier plan.

### T4 exact quiet files, scope blocks from raw rows, one entry per run · Complexity 3 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/finish.py, tests/scripts/test_finish_after_split_1588.py, tests/scripts/test_finish_auto_fold_1558.py, tests/scripts/test_finish_rulings_1580.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** finish.auto_stops(path: str | Path) -> list[tuple[str, ...]] (T2) · finish.after_split(ledger: str | Path, root: Path, plan: str | Path | None) -> tuple[list[str], list[str]] (T2) · finish.read_stops(path: str | Path, commands: bool = False) -> list[tuple[str, ...]] (existing) · finish.log_auto(stops: Iterable[Sequence[str]], run: str = "") -> int (existing)
**Produces:** none (fixes to T2's functions; signatures unchanged)
**Review Focus:** `test_same_stem_test_file_keeps_warning`; `test_scope_block_with_space_in_name_folds`; `test_second_finish_logs_no_second_scope_entry`; `test_block_resolved_later_is_no_stop`
**Test code:** plan-pass findings astra-2/sol-2, sol-5, astra-4/sol-7, astra-6/sol-6, astra-7:
- `test_same_stem_test_file_keeps_warning` (test_finish_after_split_1588.py): plan `p.md` at the checkout root, a commit after the full run touching only `p.test.js` -> the id is code (rerun line stays). Quiet files are exactly the plan, its `**Spec:**` file, `<stem>.build-report.md`, `<stem>.build-report.json`, `<stem>.progress.md` and `<stem>.followup.progress.md` / `<stem>.followup-<n>.progress.md` beside the plan, plus `not_code` glob matches.
- `test_scope_block_with_space_in_name_folds` (test_finish_auto_fold_1558.py): scope blocks on `src/my file.py` and `src/b.py` -> one folded entry `scope blocks: 2 files outside Owns (src/my file.py, src/b.py)`; an import block whose context has no reason text after the task prefix (`T2: ; nothing committed`) is not folded. Classify from the raw row's context (`change outside Owns` or `blocked by commit_task`), never from the rendered target.
- `test_second_finish_logs_no_second_scope_entry`: `main` twice on the same run folder with a scope block appended between the calls -> one scope `add_auto` call in total; when the first `add_auto` returns False, the second finish writes it. The folded entry's finish-auto.json key is `commit_task|exception|scope blocks` (stable, no count or names).
- `test_block_resolved_later_is_no_stop`: an open commit_task `exception` row, then a row for the same file and line with resolution `resolved` -> read_stops returns no stop for it and `superlite stops this run:` does not count it; a third open row for that location after the resolution counts again (the newest row for a location decides).
- `test_zero_rulings_hint_names_the_command` (test_finish_rulings_1580.py): the `- none recorded:` line names `sl incident resolve --file F --line N --resolution accepted --ruling "TEXT"`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (`sl run_tests --fast <the three test files> tests/scripts/test_finish_stop_rule.py tests/scripts/test_feedback_command_1398.py tests/scripts/test_finish_closeout.py --task T4`)
**Notes:** read_stops keeps its tuple shapes (B428 ruling); a private helper may yield (row, entry) pairs for auto_stops. The zero-rulings line becomes `- none recorded: finish reads Ruling: lines in progress.md, notes.md, the plan and spec.md, and incidents closed with sl incident resolve --file F --line N --resolution accepted --ruling "TEXT" (or wontfix)`.

## Review Focus

Package archive (T1) and finish (T2, T3): app type CLI and file I/O in a git checkout; categories file (folder choice, no mkdir, name clashes, bytes compare), state (inline versus planned run, an archived run of another checkout), protocol (pinned summary lines, the archive commit pathspec), encoding (heading slugs with punctuation and non-ASCII letters).
**Probe entry:** none (library functions and a CLI summary; the tests run them in tmp checkouts)

## Self-review

Coverage: #1560 is T1 plus T3's skip line and subject; #1571 is T1 `keep_followup` plus T3's inline branch; #1572 is T2 `plan_spec` plus T3's `archive_files`; #1558, #1580 and #1588 are T2. T2 and T3 share finish.py, so T3 waits for T2; T1 runs beside T2.
