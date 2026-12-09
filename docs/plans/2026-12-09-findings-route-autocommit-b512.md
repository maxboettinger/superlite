# B512: findings route sends a finding to its claimer or source task, fix checkpoints commit as fix commits, apply keeps dropped files out of history (#1590, #1605, #1623)

**Goal:** (1) `findings route` counts a `--claim`/`--also` ledger ruling as ownership and sends an unowned finding of a `review-Tn` report to Tn (#1590); (2) a fixer's checkpoint carries its finding ids, `autocommit apply` gives it a `fix(...)` subject from the finding's problem and folds consecutive checkpoints of one finding into one commit (#1605); (3) `autocommit apply` never lets a file into a commit when the final tree no longer holds it, and `--final-tree` commits every task from the final tree on request (#1623).
**Architecture:** findings.py (route targets, brief Commit line), autocommit.py (fix marks, subjects, grouping, dropped files, `--final-tree`), commit_task.py (`--fix` flag); docs/tools.md gets one appended paragraph per issue. Each task adds one new test file under `tests/scripts/`.
**Tech stack:** Python 3.10+ standard library, git CLI; pytest through `sl run_tests`.
**Spec:** issues #1590, #1605, #1623; the Design section of this file.
**Detail:** contracts
**Wave0:** none
**Coverage:** off (a bounded batch; the three issues and the Design section are the spec)
**Edges:** hard

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/findings.py, skills/subagent-driven-development/scripts/autocommit.py, skills/subagent-driven-development/scripts/commit_task.py, skills/subagent-driven-development/scripts/fleet_remote_collect.py (T3 only), docs/tools.md, commands/commit.md (T5 only), docs/plans/2026-12-09-findings-route-autocommit-b512.*, tests/scripts/test_findings_route.py (T1, claimed) and the new test files the tasks own. Never edit finish.py, run_tests.py, dispatch.py, next_tasks.py, plan_tools.py, any other fleet*.py or any other file: other batches hold some of them.
- finish.py (another batch's file) calls `autocommit.squash_entries(entries)`, `autocommit.entry_subjects(groups, plan, root=...)` and `autocommit.apply_options(args)`: keep their names, parameters and return shapes (`apply_options` still returns `(squash, trailers, error)`).
- Keep each file's style: findings.py and commit_task.py end every new or edited line with a `# O(...)` comment; autocommit.py keeps its mixed style. `uv run ruff check` and `uv run ty check` stay clean for touched files.
- Reuse fixtures by import, never copy them: autocommit tests import `make_repo, git, run` from tests/scripts/test_autocommit.py and `cp, subjects` from tests/scripts/test_autocommit_squash.py (as test_autocommit_final_tree_1375.py does); findings tests reuse the `run` fixture pattern of tests/scripts/test_findings_route.py.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b512-findings-route-autocommit/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

### 1 Route targets (#1590)

Today `route.target(path)` (findings.py:592) checks `--task`, then plan Owns, then `closest_task` (committed, not running, most shared path words). A file outside every Owns that `commit_task T3 --claim` ruled to T3 still goes to the closest task, and the report label `review-T3` is ignored.

New order in `target(f)` (it takes the finding, not only its path): `--task` rules as today; then owners: the tasks, in plan order, whose plan Owns or whose ledger rulings (`commit_task.also_owned(sd / "progress.md")`, the `Ruling: Tn also commits F - why` lines that `--claim` and `--also` write; a `dir/` entry covers the files below it, as `nt.owns_match` reads it) match the file; the first one not running wins, else the coordinator (unchanged rule). No owner: the source tasks `source_tasks(f["label"], tasks)` that are not running; one wins alone, several go through `closest_task` limited to them. None left: `closest_task`, last task, coordinator, as today.
`brief_text` takes the task's claimed entries (`claimed=`): a finding file they cover gets no `--claim` line, and the `Task:` line ends ` · Claimed: <entries>` when there are any. The brief's Commit line becomes `Commit: \`<sl> commit_task Tn --fix <ids> --plan <plan>\``, ids comma-joined in brief order (#1605's marker).
Ruling: a plan owner comes before a claimer of the same file (because commit_task commits a file for every task whose owns list it, so either can commit it; the plan is the first word).
Ruling: the source rule reads only `review-` labels (fleet.py:1206 names a task review `review-<ids>`); a package review label (`review-<package slug>`) and fixer labels (`F-Tn-k`) name no source task.
Ruling: the `--claim` line of a source-routed file keeps RULING (`final-review fix outside every Owns`), so pinned brief text stays.

### 2 Fix checkpoints (#1605)

The pix-app run behind #1605 shows two checkpoints of T12 (a fixer's and the coordinator's `commit_task T12`) whose subject was T12's plan title. Nothing marks a checkpoint as a fix today, so apply can only title it as its task.

New: `commit_task Tn --fix F-Tn-k[,F-Tn-m]` (one task; repeatable or comma-joined) builds `autocommit.FixMark(ids, summary)`, the summary being the `problem` of the newest findings ledger row (`<run folder>/findings.jsonl`, `finding_check.load`) whose id is the first id, else "". Checkpoint mode stores it on the entry (`"fix": {"ids": [...], "summary": "..."}`) with the fix subject as its title; autocommit on uses the fix subject for the real commit.
Fix subject: the task's subject template rendered with `{title}` = the fix text; when the rendered subject starts with a conventional type (`^[a-z]+(\([^)]*\))?!?: `) the type becomes `fix` (scope kept, `!` dropped); otherwise `{title}` = `fix: <fix text>`. Fix text: the summary one-lined, cut before its first `. ` or `; `, a trailing `.` dropped, at most 72 characters cut at the last whole word; an empty summary gives the ids joined by `, `; with a summary and more than one id it ends ` (+N more)`.
Grouping (`squash_entries`, `interleaved_file`, finish's preview): a task whose first entry has no fix mark is one group, as today (a fix of work not yet on the branch folds into the task's commit). A task whose first entry has a fix mark (its own work was applied before) starts a group at each entry whose mark ids differ from its current group's; an entry without a mark joins that task's current group. Groups keep first-seen order; a group's title and `fix` come from its first entry; `entry_subjects` rebuilds a fix group's subject with `fix_subject`.
Ruling: autocommit on writes one real commit per call as today (folding would rewrite HEAD); only its subject changes.
Ruling: the subject reads the finding's problem, the one text every finding has (a report has no summary field).

### 3 Final tree (#1623)

Per-task commits replay each checkpoint, so a file an earlier task added and a later checkpoint removed or replaced (a private file swapped for a pseudonymised twin) lands in history. B427 already commits every task from the final tree when tasks interleave on a file.
New: `dropped_files(start, plan, final_sha)`: the checkpointed files that the final checkpoint does not hold as a file, while some group or entry about to be committed lists the file and holds it at its sha with content other than the start tree's (HEAD at apply; absent there counts as other content). With squash on, any such file switches apply to the final-tree mode (B427's path, kept on the squash groups, fix groups included: one commit per group, each file at its final content with the first group that lists it, a group left with nothing `apply: skipped`) and prints `apply: <files> in an earlier checkpoint but not in the final tree: each task committed from the final tree` (first 8 names, then ` ...`). `apply --final-tree` forces that mode and prints `--final-tree: each task committed from the final tree` when no other note said so. `--no-squash` with dropped files prints on stderr `apply: warning: --no-squash commits <files>, which the final tree no longer holds; apply without --no-squash keeps them out of every commit` and commits as before; `--final-tree --no-squash` exits 2 with `apply: --final-tree and --no-squash cannot be combined`, nothing written. `replay_tree` treats a path whose entry at the sha is a tree (a file replaced by a folder) as absent, so the folder's own files come from the groups that list them.
`autocommit status` (the list /superlite:commit shows before its yes) adds, after the checkpoint lines, `apply leaves out of every commit: <files> (in an earlier checkpoint, not in the final tree)` for dropped files and `apply commits an earlier version of: <files>; apply --final-tree commits only the final content` for a file that two or more squash groups list whose content at the first such group differs from the final checkpoint's. commands/commit.md tells the agent to show those lines and ask whether to apply with `--final-tree`.
Ruling: the same-path case gets a status line and the flag, never an automatic switch (because a later task rewriting a file is normal history).
Ruling: `--final-tree` is parsed in `main` before `apply_options`, whose return shape finish.py reads.
Ruling: a remote fixer's collected checkpoint keeps the mark: fleet_remote_collect passes the brief Commit line's `--fix <ids>` to its local commit_task call (plan-1-sol-1).
Ruling: `--fix` accepts every id findings route writes, `F-<task id or C>-<n>`, since a re-route keeps a coordinator id (plan-1-astra-5, plan-1-sol-4).

## Main diagram

```mermaid
flowchart LR
  R["review report label review-Tn"] --> RT["findings route target"]
  L["progress.md also-commits rulings"] --> RT
  RT --> B["fix brief: commit_task Tn --fix ids"]
  B --> CT["commit_task --fix"]
  FL["findings.jsonl problem"] --> CT
  CT --> REC["autocommit.record fix mark"]
  REC --> AP["autocommit apply"]
  AP --> G["squash_entries fix groups"]
  AP --> D{"dropped files or --final-tree?"}
  D -->|yes| FT["each task from the final tree"]
  D -->|no| PC["per-task chain"]
```

## File structure

- skills/subagent-driven-development/scripts/findings.py: `source_tasks`, claim-aware `target`, `brief_text(claimed=)`, the `--fix` Commit line (T1).
- skills/subagent-driven-development/scripts/autocommit.py: `FixMark`, `entry_fix`, `fix_subject`, `record(fix=)`, fix-aware `squash_entries`, `interleaved_file`, `entry_subjects` (T2); `dropped_files`, `apply(final_tree=)`, `--final-tree` (T4).
- skills/subagent-driven-development/scripts/commit_task.py: `--fix`, `fix_mark` (T3); fleet_remote_collect.py: `--fix` in the recheckpoint call (T3).
- autocommit.py `listing` status lines (T6); commands/commit.md one sentence (T5).
- docs/tools.md: three appended paragraphs (T5).
- tests/scripts/test_findings_route_claims_1590.py (T1), test_autocommit_fix_commits_1605.py (T2), test_commit_task_fix_1605.py (T3), test_autocommit_final_tree_1623.py (T4), test_autocommit_status_1623.py (T6), test_docs_b512_tools.py (T5).

## Task graph

```mermaid
flowchart LR
  T1[route targets]
  T2[fix marks in autocommit]
  T3[commit_task --fix]
  T4[final tree]
  T5[docs]
  T6[status lines]
  %% taskgraph
  T2 --> T3
  T1 --> T3
  T2 --> T4
  T4 --> T6
  T3 --> T5
  T6 --> T5
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 fix marks fix subjects and fix groups :t2, 0, 926s
  T3 commit_task --fix :t3, 926, 921s
  T5 tools.md paragraphs and the commit co :t5, 2668, 837s
  section lane 2
  T1 route to a claimer or a review's sour :t1, 0, 878s
  T4 apply keeps dropped files out and tak :t4, 926, 886s
  T6 status names dropped and replaced fil :t6, 1812, 856s
```

critical path: T2 → T4 → T6 → T5 (58.4 min) · peak width 2 · predicted build 58.4 min · predicted total ≈ 85.0 min

## Section: findings and autocommit

**Probe entry:** none (CLI tools that write git refs, commits and ledgers; their cases are named tests in each task)

### T1 route to a claimer or a review's source task · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/findings.py, tests/scripts/test_findings_route_claims_1590.py
**Components:** 1
**LOC owned:** 190
**Tests:** fast
**Model:** sonnet
**Covers:** 1 Route targets (#1590)
**Consumes:** commit_task.also_owned(ledger: str | Path) -> dict[str, str] (existing) · closest_task (existing)
**Produces:** findings.source_tasks(label: str, tasks: list[pt.Task]) -> list[pt.Task]
  e.g. source_tasks("review-T3", tasks) -> [T3] · source_tasks("review-T3,T7", tasks) -> [T3, T7] (plan order) · source_tasks("review-history-pkg", tasks) -> [] · source_tasks("F-T3-1", tasks) -> [] · source_tasks("review-T9", tasks) -> [] (no T9 in the plan)
**Review Focus:** state: a running claimer; protocol: the brief's Commit line
**Test code:** tests/scripts/test_findings_route_claims_1590.py, a plan with T3 (Owns `src/a.py`) and T7 (Owns `lib/route_model.py`), progress.md holding `- commit T3 1111111111 a` and `- commit T7 2222222222 b`, a finding on `lib/router.py` (outside every Owns; it shares the word `lib` with T7):
- `test_claimed_file_routes_to_claimer`: progress.md adds `- Ruling: T3 also commits lib/router.py - final-review fix outside every Owns`; label `final-review`; route returns one line ending `task=T3`; the brief holds no `--claim lib/router.py` line and its `Task:` line ends ` · Claimed: lib/router.py`.
- `test_claimed_dir_entry_covers_file`: the ruling names `lib/`; route ends `task=T3`.
- `test_running_claimer_goes_to_coordinator`: claim as above, pool.json with a busy agent on T3; route ends `task=coordinator`.
- `test_review_label_routes_to_source_task`: no claim, label `review-T3`; route ends `task=T3`; the brief holds `commit_task T3 --claim lib/router.py --ruling "final-review fix outside every Owns"`.
- `test_running_source_falls_back_to_closest`: label `review-T3`, T3 busy; route ends `task=T7`.
- `test_several_sources_pick_the_closest`: label `review-T3,T7`; route ends `task=T7`.
- `test_owner_wins_over_source`: the finding is on `lib/route_model.py`, label `review-T3`; route ends `task=T7`.
- `test_package_label_keeps_closest_task`: label `review-history`; route ends `task=T7`.
- `test_commit_line_names_fix_ids`: two findings routed to T3 (ids F-T3-1, F-T3-2); the brief holds ``Commit: `<sl> commit_task T3 --fix F-T3-1,F-T3-2 --plan <plan>` ``.
- `test_source_tasks_examples`: the five Produces examples.
**Steps:** failing tests, run red, implement, run green; `sl run_tests --fast` on this file plus tests/scripts/test_findings_route.py, test_findings_brief_603.py and test_findings_rounds_task_1382.py.

### T2 fix marks, fix subjects and fix groups in autocommit · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/autocommit.py, tests/scripts/test_autocommit_fix_commits_1605.py
**Components:** 2
**LOC owned:** 230
**Tests:** fast
**Model:** sonnet
**Covers:** 2 Fix checkpoints (#1605)
**Consumes:** subject, render_subject, squash_entries, interleaved_file, entry_subjects (existing)
**Produces:** autocommit.FixMark(ids: tuple[str, ...], summary: str) (frozen dataclass) · autocommit.entry_fix(entry: Mapping[str, Any]) -> FixMark | None · autocommit.fix_subject(tid: str, mark: FixMark, plan: str | Path | None, root: str | Path | None = None) -> str · autocommit.record(tid: str, title: str, files: list[str], plan: str | Path | None, fix: FixMark | None = None) -> tuple[str, bool]
  e.g. fix_subject("T12", FixMark(("F-T12-4",), "History flips on every live change; every reader re-renders"), None) -> "T12: fix: History flips on every live change"
  e.g. fix_subject("T12", FixMark(("F-T12-4", "F-T12-5"), "Cache grows."), None) -> "T12: fix: Cache grows (+1 more)" · fix_subject("T12", FixMark(("F-T12-4", "F-T12-5"), ""), None) -> "T12: fix: F-T12-4, F-T12-5"
  e.g. a plan whose header has `**Commit:** {type}({scope}): {ticket} {title}` and whose T12 has `**Type:** feat`, `**Scope:** history`, `**Ticket:** PIX-2654`: fix_subject("T12", FixMark(("F-T12-4",), "History flips on every live change"), plan) -> "fix(history): PIX-2654 History flips on every live change"
  e.g. entry_fix({"task": "T1", "fix": {"ids": ["F-T1-1"], "summary": "a breaks"}}) -> FixMark(("F-T1-1",), "a breaks") · entry_fix({"task": "T1"}) -> None
**Review Focus:** state: grouping order and fold rules; numeric: the 72-character cut
**Test code:** tests/scripts/test_autocommit_fix_commits_1605.py (checkpoints through `cp`, fix checkpoints through `autocommit.record(..., fix=FixMark(...))` after writing the files):
- `test_fix_subject_examples`: every fix_subject example above, plus a 100-character summary without `. `/`; ` cut at a word boundary to at most 72 characters.
- `test_record_stores_fix_mark`: record("T1", "parser", ["a.py"], None, fix=FixMark(("F-T1-1",), "a breaks")); the newest state entry holds `"fix": {"ids": ["F-T1-1"], "summary": "a breaks"}` and title `T1: fix: a breaks`.
- `test_fix_after_task_checkpoint_folds_into_task_commit`: T1 plain (a.py), then T1 fix F-T1-1 (a.py); apply makes one commit `T1: parser`.
- `test_fix_only_task_folds_follow_up_checkpoint`: T1 fix F-T1-1 (a.py), then T1 plain (b.py); apply makes one commit `T1: fix: a breaks` holding a.py and b.py.
- `test_two_findings_two_commits`: T1 fix F-T1-1 (a.py), T1 fix F-T1-2 (b.py); apply makes `T1: fix: a breaks`, then `T1: fix: b breaks`.
- `test_fix_group_around_other_task`: T1 fix F-T1-1 (a.py), T2 plain (c.py), T1 plain (a.py); apply makes `T1: fix: a breaks`, then `T2: lexer`.
- `test_no_squash_keeps_fix_subject`: T1 fix F-T1-1, T1 plain; `apply --no-squash` makes `T1: fix: a breaks`, then `T1: parser`.
- `test_entry_subjects_rebuilds_fix_subject`: the conventional plan above; entry_subjects of a fix entry gives `fix(history): PIX-2654 ...`, of a plain T12 entry `feat(history): PIX-2654 <title>`.
**Steps:** failing tests, run red, implement, run green; `sl run_tests --fast` on this file plus tests/scripts/test_autocommit_squash.py, test_autocommit_final_tree_1375.py and test_autocommit_record.py.

### T3 commit_task --fix · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/commit_task.py, skills/subagent-driven-development/scripts/fleet_remote_collect.py, tests/scripts/test_commit_task_fix_1605.py
**Components:** 2
**LOC owned:** 210
**Tests:** fast
**Model:** sonnet
**Covers:** 2 Fix checkpoints (#1605)
**Consumes:** autocommit.FixMark(ids: tuple[str, ...], summary: str) (T2) · autocommit.record(tid: str, title: str, files: list[str], plan: str | Path | None, fix: FixMark | None = None) -> tuple[str, bool] (T2) · autocommit.fix_subject(tid: str, mark: FixMark, plan: str | Path | None, root: str | Path | None = None) -> str (T2) · findings.route (T1, the `--fix` Commit line) · finding_check.load (existing)
**Produces:** commit_task.fix_mark(sd: Path, ids: list[str]) -> autocommit.FixMark
  e.g. fix_mark(sd whose findings.jsonl holds {"id": "F-T1-1", "problem": "a breaks on empty input", "state": "routed"}, ["F-T1-1"]) -> FixMark(("F-T1-1",), "a breaks on empty input") (the newest row with that id wins)
  e.g. fix_mark(sd without findings.jsonl, ["F-T1-1", "F-T1-2"]) -> FixMark(("F-T1-1", "F-T1-2"), "")
**Review Focus:** protocol: flag parsing (`action="append"`, comma split, one task, no `--claim`), the brief-to-commit seam, the remote recheckpoint
**Test code:** tests/scripts/test_commit_task_fix_1605.py (repo and plan fixtures as tests/scripts/test_commit_task_claims_1212_1214.py builds them; the remote case as tests/scripts/test_fleet_remote_recheckpoint_1494.py drives `_recheckpoint`):
- `test_fix_checkpoint_carries_mark_and_subject`: findings.jsonl row `F-T1-1` problem `a breaks on empty input`; `commit_task T1 --fix F-T1-1 --plan P` exits 0; the newest checkpoint entry holds the mark and title `T1: fix: a breaks on empty input` (default template).
- `test_fix_without_ledger_row_uses_ids`: no findings.jsonl; the title is `T1: fix: F-T1-1`.
- `test_fix_forms_agree`: `--fix F-T1-1,F-T1-2` and `--fix F-T1-1 --fix F-T1-2` store ids `["F-T1-1", "F-T1-2"]`.
- `test_fix_accepts_coordinator_id`: `--fix F-C-1` exits 0 and stores `["F-C-1"]`.
- `test_fix_refuses_two_tasks`: `commit_task T1 T2 --fix F-T1-1` exits 2, no checkpoint written.
- `test_fix_refuses_bad_id`: `--fix T1` exits 2 naming `F-T3-1` as the form.
- `test_fix_and_claim_refused`: `--fix F-T1-1 --claim x.py --ruling r` exits 2.
- `test_fix_autocommit_on_subject`: SUPERLITE_AUTOCOMMIT=1; HEAD's subject is `T1: fix: a breaks on empty input`.
- `test_routed_brief_commit_line_runs`: `findings.route` routes one finding on T1's file to T1; the command in the brief's `Commit:` line, run as written (its sl path swapped for this checkout's sl), exits 0 and the newest checkpoint entry holds `fix.ids == ["F-T1-1"]` with the finding's problem as summary.
- `test_remote_recheckpoint_passes_fix`: a fixer record whose brief holds `Task: T1 · Owns: ...` and ``Commit: `sl commit_task T1 --fix F-T1-1 --plan P` ``; after `_recheckpoint` the newest checkpoint entry holds `fix.ids == ["F-T1-1"]`; a brief without `--fix` still checkpoints with no mark.
**Steps:** failing tests, run red, implement, run green; `sl run_tests --fast` on this file plus tests/scripts/test_commit_task_claims_1212_1214.py, test_commit_also.py and test_fleet_remote_recheckpoint_1494.py.

### T4 apply keeps dropped files out and takes --final-tree · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/autocommit.py, tests/scripts/test_autocommit_final_tree_1623.py
**Components:** 1
**LOC owned:** 220
**Tests:** fast
**Model:** sonnet
**Covers:** 3 Final tree (#1623)
**Consumes:** squash_entries, interleaved_file, build_chain, replay_tree (T2's versions)
**Produces:** autocommit.dropped_files(start: str | None, plan: Sequence[dict[str, Any]], final_sha: str) -> list[str] · autocommit.apply(squash: bool = True, trailers: Sequence[str] = (), final_tree: bool = False) -> int
  e.g. T1 checkpoint adds secret.txt, T2 checkpoint (files secret.txt, twin.txt) deletes it and adds twin.txt: dropped_files(start, entries, entries[-1]["sha"]) -> ["secret.txt"]
  e.g. q.txt tracked at start as `public`, T1 writes `private`, T2 deletes it: dropped_files(start, entries, entries[-1]["sha"]) -> ["q.txt"]; T1 deletes a tracked file unchanged: -> []
**Review Focus:** file: content other than the start's, a file replaced by a folder; state: the notes and the refusal leave checkpoints in place; groups kept in final-tree mode
**Test code:** tests/scripts/test_autocommit_final_tree_1623.py:
- `test_dropped_file_never_lands`: the secret.txt example; `apply` exits 0; `git log --format=%H <start>..HEAD -- secret.txt` is empty; HEAD holds twin.txt; stdout holds `apply: secret.txt in an earlier checkpoint but not in the final tree: each task committed from the final tree`.
- `test_tracked_file_private_then_deleted`: the q.txt example; plain `apply`: no commit in start..HEAD holds `private` (`git log -p` text); the note names q.txt.
- `test_base_file_deleted_is_not_dropped`: a file tracked at start that T1 deletes unchanged gives no note.
- `test_file_replaced_by_folder`: T1 adds file `a`, T2 removes it and adds `a/b`; `apply` exits 0, HEAD holds `a/b`, no commit in start..HEAD holds a file `a`.
- `test_final_tree_flag_hides_intermediate_content`: T1 writes q.txt `private`, T2 rewrites q.txt `pseudo`; `apply --final-tree`: no commit in start..HEAD holds `private`; stdout holds `--final-tree: each task committed from the final tree`.
- `test_plain_apply_keeps_per_task_content`: the same checkpoints with plain `apply`: HEAD~1:q.txt is `private` (why the flag exists).
- `test_final_tree_keeps_fix_groups`: T1 fix F-T1-1 (a.py, b.py), T1 fix F-T1-2 (b.py); `apply --final-tree`: one commit `T1: fix: a breaks` with the final a.py and b.py, stdout holds `apply: skipped T1: fix: b breaks (no change left)`.
- `test_same_fix_id_twice_one_commit`: two content-changing checkpoints of T1 marked F-T1-1; plain `apply` makes one commit `T1: fix: a breaks` holding both changes.
- `test_no_squash_warns_on_dropped_file`: the secret.txt checkpoints with `apply --no-squash`: stderr holds the warning line, two commits written.
- `test_final_tree_with_no_squash_refused`: exit 2, stderr `apply: --final-tree and --no-squash cannot be combined`, HEAD and checkpoints.json unchanged.
- `test_trailers_rejects_final_tree`: `autocommit trailers --final-tree` exits 2 with `trailers: unknown option --final-tree`.
**Steps:** failing tests, run red, implement, run green; `sl run_tests --fast` on this file plus tests/scripts/test_autocommit_final_tree_1375.py, test_autocommit_squash.py and test_autocommit_fix_commits_1605.py.

### T6 status names dropped and replaced files · Complexity 2 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/autocommit.py, tests/scripts/test_autocommit_status_1623.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Covers:** 3 Final tree (#1623)
**Consumes:** autocommit.dropped_files(start: str | None, plan: Sequence[dict[str, Any]], final_sha: str) -> list[str] (T4) · squash_entries (T2)
**Produces:** autocommit.replaced_files(st: Mapping[str, Any]) -> list[str]
  e.g. T1 writes q.txt `private`, T2 rewrites it `pseudo`: replaced_files(load_state()) -> ["q.txt"] · T1 writes q.txt twice (one squash group): -> [] · T1 a.py, T2 b.py: -> []
**Review Focus:** state: the plain list stays byte-identical when nothing is dropped or replaced
**Test code:** tests/scripts/test_autocommit_status_1623.py:
- `test_status_names_dropped_file`: the secret.txt checkpoints (T4's example); `autocommit status` stdout holds `apply leaves out of every commit: secret.txt (in an earlier checkpoint, not in the final tree)`.
- `test_status_names_replaced_file`: the q.txt private/pseudo checkpoints; stdout holds `apply commits an earlier version of: q.txt; apply --final-tree commits only the final content`.
- `test_status_plain_run_unchanged`: T1 a.py, T2 b.py; `listing()` returns exactly the header line and one line per entry, as before.
- `test_same_task_rewrite_is_not_replaced`: T1 writes q.txt twice; no `earlier version` line.
- `test_replaced_files_examples`: the Produces examples.
**Steps:** failing tests, run red, implement, run green; `sl run_tests --fast` on this file plus tests/scripts/test_autocommit.py and test_autocommit_final_tree_1623.py.

### T5 tools.md paragraphs and the commit command · Complexity 1 (O-1) · Est. context 25k
**Owns:** docs/tools.md, commands/commit.md, tests/scripts/test_docs_b512_tools.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Covers:** 1 Route targets (#1590), 2 Fix checkpoints (#1605), 3 Final tree (#1623)
**Consumes:** none (existing text of findings.py, commit_task.py and autocommit.py after T1, T3, T4 and T6)
**Produces:** none (docs)
**Review Focus:** none
**Test code:** tests/scripts/test_docs_b512_tools.py: `test_route_paragraph` (docs/tools.md holds a paragraph starting `` `sl findings route` (#1590) `` that names `--claim`, `review-Tn` and the coordinator), `test_fix_paragraph` (one starting `` `sl commit_task Tn --fix` (#1605) `` that names `fix(`, `findings.jsonl` and `(+N more)`), `test_final_tree_paragraph` (one starting `` `sl autocommit apply --final-tree` (#1623) `` that names `--no-squash` and `autocommit status`), `test_commit_command_names_final_tree` (commands/commit.md holds `--final-tree` and `apply leaves out of every commit`), `test_quoted_messages_exist` (`--final-tree: each task committed from the final tree`, `apply: --final-tree and --no-squash cannot be combined` and `apply commits an earlier version of:` are in autocommit.py).
**Steps:** append the three paragraphs at the end of docs/tools.md, each one line, wording from this plan's Design sections; where an existing docs/tools.md row clause or commands/commit.md sentence becomes false (commands/commit.md step 3 "one commit per task": a task whose own work was applied before gets one commit per finding fix), fix that clause in place; add to commands/commit.md step 1: when status prints an `apply leaves out of every commit` or `apply commits an earlier version of` line, show it and ask whether to apply with `--final-tree`; run `sl run_tests --fast tests/scripts/test_docs_b512_tools.py` plus every tests/scripts/test_docs_*tools*.py file.

## Review Focus

- findings route (CLI): state (running claimer, running source), protocol (brief Commit line), file (ledger rulings with spaced paths in backticks, `dir/` entries).
- autocommit (CLI writing git state): state (group order, fold rules, notes), file (files absent at start and end), numeric (the 72-character cut).
- commit_task (CLI): protocol (`--fix` parsing and refusals).

## Self-review

Every issue maps to a task (1590: T1; 1605: T1 Commit line, T2, T3; 1623: T4); docs follow in T5. T2 and T4 share autocommit.py and run in order; T1 and T3 touch different files. Contracts carry examples; no placeholders.
