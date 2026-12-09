# B518: a reopened run gets its archived ledger and scratch folder back (#1607, #1626)

**Goal:** `sl orchestrator end` moves `.superlite/scratch/` into the run's archive instead of deleting it (#1607), and `sl orchestrator set ai|human` in a lead's worktree after `end` moves the archived run back into the state folder, so progress.md, incidents.jsonl, stable.json, dispatch-log.jsonl, the briefs and the scratch drivers are there again (#1626).
**Architecture:** `run_archive.restore(run, sd)` (D1) undoes one `end`: it merges an archive folder back into the state folder and removes the archive. `orchestrator.end` archives the scratch folder under a size cap (D2). `orchestrator.reopen(sd)` (D3) decides whether a `set` reopens a run and calls `restore`. docs/tools.md and docs/hooks.md describe both (D4).
**Tech stack:** Python 3 stdlib; pytest through `sl run_tests`.
**Spec:** this document, sections D1 to D4 (issues #1607, #1626).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/orchestrator.py, skills/subagent-driven-development/scripts/run_archive.py, docs/tools.md, docs/hooks.md, tests/scripts/test_orchestrator_end_scratch_690.py, tests/scripts/test_orchestrator_end_names_run_1443.py, and the new tests tests/scripts/test_run_archive_restore_1626.py and tests/scripts/test_orchestrator_reopen_1626.py. No other file.
- Follow the files' style: every code line ends in a `# O(...)` complexity comment; the module docstrings list the API. `uv run ruff check` and `uv run ty check` pass on every touched file.
- Standing note from main (copy into every brief): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b518-orchestrator-reopen/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

### Understanding

`end` (orchestrator.py) moves RUN_FILES, the test summaries and the briefs (all but KEEP_BRIEFS) into `run_archive.new_run(sd, label)`, files older than the run's start into its `leftovers/`, copies the plan and build report in as plan.md, build-report.md and build-report.json, writes run.json and deletes `sd/scratch` (#690). Backlog leads end their run at `backlog ship merge` and reopen it with `set ai` after a merge that did not ship; plan leads do the same for a fix round (B441). Today that `set` starts an empty run: the ledger stays in the archive and the scratch drivers are gone.

### D1 `run_archive.restore` (#1626)

1. `restore(run: Path, sd: Path) -> list[str]` merges the archive folder `run` back into `sd` and returns the sorted names of the top-level entries it put back. A missing `run` returns `[]` and changes nothing.
2. It skips `run.json` and the copies `plan.md`, `build-report.md`, `build-report.json` (new constant `COPIES`). The entries of `run/leftovers/` merge into `sd` like top-level entries (end took them from there).
3. Merge rule per entry, never following a symlink: absent in `sd`: move it. A real folder on both sides: merge entry by entry. Two files: a log (`progress.md`, a name ending `.jsonl` or `.log`) becomes the archived text, a newline when that text does not end in one, then `sd`'s text; any other name keeps `sd`'s file and drops the archived one. A folder against a file or link keeps `sd`'s entry and drops the archived one.
4. A joined log is written to a temporary file next to `sd`'s log and put in place with `os.replace`, so a failed write never truncates the live log (plan pass sol-3; T1's review fixes it). An entry whose move raises OSError stays in the archive. Afterwards `restore` removes `run` when only run.json and the copies remain in it, else leaves it.

### D2 `end` archives the scratch folder (#1607)

1. A real `sd/scratch` folder of at most `SCRATCH_MAX_FILES = 64` files and `SCRATCH_MAX_BYTES = 10 * 1024 * 1024` bytes (os.walk without following links; a link counts as a file of its lstat size) moves to `<archive>/scratch` before run.json is written, so run.json's `files` lists `scratch`; the end line's tail is `; scratch folder archived`. It is not counted in `N files moved`.
2. Removed as today, tail `; scratch folder removed`: a link or a file named scratch, a folder when there is nothing else to end, and a folder whose move raised OSError. A folder over the cap is removed with the tail `; scratch folder removed (N files, M MB: over the archive cap of 64 files and 10 MB)`, M with one decimal.
3. The tail keeps its place: after the run and leftovers parts, before `; N older runs trimmed`.
4. Plan pass (astra-7, sol-7, sol-1; built in T3): the cap counts every entry below scratch, folders too: `SCRATCH_MAX_ENTRIES = 64` replaces `SCRATCH_MAX_FILES`, and the over-cap tail reads `; scratch folder removed (N entries, M MB: over the archive cap of 64 entries and 10 MB)`. A scratch move that raises OSError first removes what it left in `<archive>/scratch`, so run.json never lists a partial scratch.

### D3 `set` reopens a lead's ended run (#1626, #1607)

1. `reopen(sd: Path) -> str | None`, called by `main` for `set` (human or ai) after the bind succeeded and before it reads the previous state. It returns None and changes nothing unless all hold:
   - `sd/orchestrator.json` is absent (the run was ended);
   - the newest of `run_archive.run_dirs(sd)` has a run.json whose `worktree` is `sd`'s checkout (`sd.resolve().parent`) and whose `batch` equals `lead_batch(sd)` (both None for a plan lead);
   - its run.json `lead_brief` equals `lead_brief_hash(sd)`, which is not None: the sha256 over the name and bytes of each of `briefs/lead.md` and `briefs/lead-build.md` that exists, in that order; None when neither exists. `end` writes `lead_brief` into run.json. A brief rewritten or added after the end (a restarted batch, a build lead) starts fresh, and an archive written before this change has no key and never reopens (plan pass astra-3, sol-4).
2. Then it calls `run_archive.restore(run, sd)` and returns `orchestrator: run reopened; N files back from <run>`, N the names other than `scratch`, plus `; scratch folder restored` when `scratch` is among them, plus `; trimmed from the archive: a, b` for run.json `files` names that were no longer in the archive before the restore (prune trimmed them; run.json, plan.md and the build reports not named). When the archive folder still exists after the restore (an entry failed to move), stderr gets `orchestrator: reopen left <names> in <run>; move them back by hand` (plan pass astra-1, astra-4, sol-2, sol-5). `main` prints that line before the summary line. An OSError inside `reopen` prints `orchestrator: reopen failed: <error>` to stderr and `set` goes on.
3. After a reopen `set` keeps the restored orchestrator.json's `started`, whatever the session and markers, so the next `end` sends no restored file to leftovers/ (plan pass astra-6, sol-6).
4. Outside a lead's worktree `set` never reopens: a new run there may be unrelated work.

### D4 docs

1. docs/tools.md: the sentence at the line starting ``sl orchestrator end` removes `<state folder>/scratch/``` says end moves the folder into the run's archive (`; scratch folder archived`) and removes a link, a file, a folder over 64 files or 10 MB and the folder of a run with nothing else to end (`; scratch folder removed`) (#1607); the #1443 sentence names both tails. The `orchestrator` table row gains D3's rule in one sentence (#1626).
2. docs/hooks.md: the `block-coordinator-edits`, scratch folder (#690) bullet says `sl orchestrator end` moves the folder into the run's archive and a lead's `set` brings it back (#1607).

Ruling: an automatic reopen through `set`, limited to lead worktrees, and no new `sl orchestrator reopen` command: the lead briefs already say `set ai` reopens (backlog_brief.py, fleet_lead.py), and a lead worktree holds one batch's work, so its newest archive is the same run (lead's ruling).
Ruling: the scratch cap is 64 files and 10 MB: the guard inlines at most 64 scratch scripts; one live worktree's scratch held 4514 files and 140 MB, and the main checkout's archive already holds 8609 entries against the 20000 that `claude plugin eval` accepts (B507 follow-up); within the 30 whole runs a capped scratch adds at most 1920 entries (lead's ruling).
Ruling: the hook message in hooks/block-coordinator-edits and guard_judge.py keeps "`sl orchestrator end` removes it": the folder still leaves the state folder at end, and those files belong to later batches (B530, B542) and the headless layer (lead's ruling).
Ruling: restore moves leftovers/ back too, so the next `end` splits them out again and the old archive can go: `batch_grade` and `report --list` read every archive folder of the checkout, and a half-empty one would count the run twice (lead's ruling).

LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  E["orchestrator end"] -->|"ledger, briefs, scratch (D2)"| A["archive run folder"]
  S["orchestrator set (lead worktree)"] --> R["reopen (D3)"]
  R -->|"newest archive of this worktree and batch"| RS["run_archive.restore (D1)"]
  A --> RS
  RS -->|"merge back, remove archive"| SD[".superlite state folder"]
```

## File structure

- skills/subagent-driven-development/scripts/run_archive.py: `COPIES`, `restore` (D1).
- skills/subagent-driven-development/scripts/orchestrator.py: scratch archive in `end` (D2), `reopen` and its call in `main` (D3), docstring.
- docs/tools.md, docs/hooks.md: D4.
- tests/scripts/test_run_archive_restore_1626.py: D1 tests.
- tests/scripts/test_orchestrator_end_scratch_690.py, tests/scripts/test_orchestrator_end_names_run_1443.py: D2 tests and pins.
- tests/scripts/test_orchestrator_reopen_1626.py: D3 tests.

## Task graph

```mermaid
flowchart LR
  T1[run_archive restore]
  T2[end archives scratch]
  T3[set reopens a lead run]
  %% taskgraph
  T1 -->|hard| T3
  T2 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 run_archive restore :t1, 0, 773s
  T3 set reopens a lead run :t3, 773, 778s
  section lane 2
  T2 end archives scratch :t2, 0, 765s
```

critical path: T1 → T3 (25.9 min) · peak width 2 · predicted build 25.9 min · predicted total ≈ 50.2 min

## Run archive

### T1 run_archive restore · Complexity 3 · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/run_archive.py, tests/scripts/test_run_archive_restore_1626.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Covers:** D1
**Consumes:** none (existing run_archive code only)
**Produces:** run_archive.restore(run: Path, sd: Path) -> list[str]
  e.g. archive holding run.json, plan.md, progress.md ("- a\n"), stable.json, briefs/T1.md, scratch/drive.py, leftovers/lint-log.jsonl into an empty sd -> ["briefs", "lint-log.jsonl", "progress.md", "scratch", "stable.json"]; the archive folder is gone; sd holds no run.json or plan.md
  e.g. sd/progress.md "- b\n", archived progress.md "- a" -> sd/progress.md == "- a\n- b\n"
  e.g. restore(tmp_path / "missing", sd) -> []
**Review Focus:** state (merge rule, partial failure), filesystem (symlinks): `test_restore_never_follows_links`; `test_restore_keeps_archive_when_an_entry_stays`
**Test code (contracts):** copy the `private_home` fixture of tests/scripts/test_orchestrator_end_scratch_690.py; build the archive folder by hand under tmp_path.
- `test_restore_moves_entries_back_and_removes_the_archive`: the first e.g. line; also sd/briefs/T1.md and sd/scratch/drive.py hold their archived text.
- `test_restore_joins_logs_archived_first` (parametrized over progress.md, incidents.jsonl, dispatch-log.jsonl, test-summary-x.log): the second e.g. line for each name.
- `test_restore_keeps_newer_state_file`: sd/test-summary.json "new", archived "old" -> sd keeps "new", the name is in the result, the archive is gone.
- `test_restore_merges_folders`: sd/scratch/new.py and archived scratch/old.py -> both in sd/scratch; sd/briefs/lead.md untouched next to archived briefs/F1.md.
- `test_restore_never_follows_links`: sd/scratch is a link to an outside folder, the archive holds scratch/old.py -> the outside folder gets no old.py, sd/scratch stays the link.
- `test_restore_keeps_archive_when_an_entry_stays`: monkeypatch `shutil.move` to raise OSError for stable.json -> the result lacks stable.json, the archive folder remains with stable.json in it.
- `test_restore_missing_run`: the third e.g. line, sd unchanged.
**Steps:** 1 failing tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_run_archive_restore_1626.py`), 3 implement D1 and the docstring API line, 4 run: PASS, 5 also run tests/scripts/test_orchestrator_end_archive_843.py
**Notes:** move with `shutil.move` (another volume works), never `os.rename`. Joining a log writes the joined text to sd's file and unlinks the archived one.
**Probe entry:** none (a library function; its cases are named tests above)

## Orchestrator

### T2 end archives scratch · Complexity 3 · Est. context 38k
**Owns:** tests/scripts/test_orchestrator_end_scratch_690.py, tests/scripts/test_orchestrator_end_names_run_1443.py, docs/hooks.md
**Also-touches:** skills/subagent-driven-development/scripts/orchestrator.py, docs/tools.md
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Covers:** D2, D4
**Consumes:** none (existing orchestrator.end and run_archive code)
**Produces:** orchestrator.SCRATCH_MAX_FILES: int · orchestrator.SCRATCH_MAX_BYTES: int
**Review Focus:** filesystem (links, unremovable folders), limits (cap edges): `test_end_scratch_at_the_cap_is_archived`; `test_end_scratch_symlink_keeps_target`
**Test code (contracts):** in tests/scripts/test_orchestrator_end_scratch_690.py (module docstring now says archived):
- `test_end_archives_scratch_with_run` (replaces test_end_removes_scratch_with_run, same setup): line starts `orchestrator: run ended; 1 files moved to `, ends `; scratch folder archived`; `<dest>/scratch/m.py` and `<dest>/scratch/sub/x.txt` exist; run.json `files` holds `scratch`; sd/scratch is gone.
- `test_end_removes_scratch_without_run`, `test_end_without_scratch_unchanged`, `test_end_scratch_symlink_keeps_target`, `test_end_scratch_plain_file`: unchanged.
- `test_end_scratch_at_the_cap_is_archived`: 64 files -> archived.
- `test_end_removes_scratch_over_the_file_cap`: 65 one-byte files -> sd/scratch gone, no `<dest>/scratch`, line ends `; scratch folder removed (65 files, 0.0 MB: over the archive cap of 64 files and 10 MB)`.
- `test_end_removes_scratch_over_the_byte_cap`: monkeypatch `orchestrator.SCRATCH_MAX_BYTES = 10`, one 11-byte file -> removed, tail holds `over the archive cap`.
- `test_end_survives_unremovable_scratch`: keep its assertions; the folder may now be archived.
- test_orchestrator_end_names_run_1443.py line 47: the expected tail becomes `; scratch folder archived`.
- docs pins: `grep -rn "scratch" tests/scripts/test_docs*.py` names each pinned sentence; keep each pinned phrase in the docs or update its pin (test_docs_684_tools.py pins `scratch folder removed`, which stays).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement D2 in `end` (constants next to KEEP_BRIEFS, docstring), 4 run: PASS, 5 docs D4.1 (the two `end` sentences only) and D4.2, 6 run the two owned test files, tests/scripts/test_orchestrator_end_archive_843.py, tests/scripts/test_lead_run_archive_1418.py and every test_docs* file that names tools.md or hooks.md
**Notes:** the scratch move needs `dest`, so it runs after the `present` and briefs moves and before `write_manifest`; the `dest is None` branch keeps today's removal. A `shutil.move` OSError falls back to `shutil.rmtree(..., ignore_errors=True)`.
**Probe entry:** none (a CLI subcommand's function; its cases are named tests above)

### T3 set reopens a lead run · Complexity 5 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/orchestrator.py, docs/tools.md, tests/scripts/test_orchestrator_reopen_1626.py
**Components:** 2
**LOC owned:** 230
**Tests:** fast
**Model:** sonnet
**Covers:** D2, D3, D4
**Consumes:** run_archive.restore(run: Path, sd: Path) -> list[str] (T1) · run_archive.run_dirs(sd: Path) -> list[Path] (existing) · run_archive.read_manifest(run: Path) -> dict[str, Any] (existing) · orchestrator.lead_batch(sd: Path) -> str | None (existing)
**Produces:** orchestrator.reopen(sd: Path) -> str | None · orchestrator.lead_brief_hash(sd: Path) -> str | None · orchestrator.SCRATCH_MAX_ENTRIES: int
**Review Focus:** state (which archive, run start kept), protocol (`set` output order), limits (scratch entries): `test_build_brief_after_end_starts_fresh`; `test_reopen_from_another_session_keeps_start`; `test_end_scratch_move_failure_leaves_no_partial_copy`
**Test code (contracts):** use `make_run` and `dest_of` of tests/scripts/test_orchestrator_end_archive_843.py (a main checkout and a worktree, so the archive lands in the main checkout) and `monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-a")`; write `<sd>/briefs/lead.md` as `# Lead brief: B9 (topic)\n` first; drive `orchestrator.main(["set", "ai", "--plan", str(sd)])` and `orchestrator.end(sd)`; read stdout and stderr with capsys.
- `test_set_after_end_restores_the_ledger`: set ai, write progress.md "- a\n", incidents.jsonl, stable.json, dispatch-log.jsonl, briefs/T1.md and scratch/drive.py, end, set ai -> stdout's first line matches `orchestrator: run reopened; N files back from <the archive>; scratch folder restored`, N the count of restored names other than scratch (orchestrator.json comes back too); each file and scratch/drive.py is back with its text; the archive folder is gone; `run_start(sd)` equals the first set's start.
- `test_progress_after_end_follows_the_archived_lines`: after end, write sd/progress.md "- b\n", then set -> "- a\n- b\n".
- `test_end_records_lead_brief_hash`: the archive's run.json `lead_brief` equals `lead_brief_hash(sd)`; with no lead brief both are None.
- `test_set_outside_a_lead_worktree_starts_fresh`: no lead.md -> no `run reopened` line, the archive stays.
- `test_set_keeps_the_archive_after_a_brief_rewrite`: after end, rewrite lead.md with other text -> no reopen.
- `test_build_brief_after_end_starts_fresh`: after end, write briefs/lead-build.md -> no reopen.
- `test_set_keeps_an_archive_of_another_batch`: rewrite the archive's run.json `batch` to `B8` -> no reopen.
- `test_archive_without_lead_brief_key_stays`: drop `lead_brief` from the archive's run.json -> no reopen.
- `test_set_with_an_open_run_reopens_nothing`: orchestrator.json present (no end) -> `reopen(sd)` is None.
- `test_plan_lead_reopens`: lead.md `# Lead brief: plan /x/p.md\n` -> reopened.
- `test_reopen_from_another_session_keeps_start`: set as sess-a with no stable.json or pool.json, write progress.md, end, set as sess-b -> `run_start(sd)` equals the first start; a second end keeps progress.md out of leftovers/.
- `test_trimmed_archive_names_missing_files`: delete stable.json from the archive before set -> the line holds `; trimmed from the archive: stable.json`.
- `test_incomplete_restore_is_reported`: monkeypatch `shutil.move` to raise OSError for stable.json -> stderr holds `orchestrator: reopen left stable.json in ` and `set` returns 0.
- `test_reopen_failure_keeps_set_going`: monkeypatch `run_archive.restore` to raise OSError -> `set` returns 0 and stderr holds `orchestrator: reopen failed: `.
- `test_reopened_run_ends_whole_again`: reopen, end again -> the new archive's progress.md holds "- a\n" and its scratch/drive.py exists.
- `test_end_counts_folders_toward_the_scratch_cap`: 65 empty folders in scratch -> removed, tail `; scratch folder removed (65 entries, 0.0 MB: over the archive cap of 64 entries and 10 MB)`.
- `test_end_scratch_move_failure_leaves_no_partial_copy`: monkeypatch `shutil.move` so the scratch move creates `<dest>/scratch/part` then raises OSError -> no `<dest>/scratch`, run.json `files` lacks scratch, tail `; scratch folder removed`.
- `test_docs_name_reopen`: the docs/tools.md `orchestrator` row holds `(#1626)`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement D2.4 in `end`, `lead_brief` in end's run.json, D3 and the module docstring, 4 docs D4.1 (row sentence; the scratch sentence says 64 entries), 5 run: PASS, 6 run the new file, tests/scripts/test_orchestrator_end_scratch_690.py, tests/scripts/test_orchestrator_end_names_run_1443.py, tests/scripts/test_lead_run_archive_1418.py, tests/scripts/test_orchestrator_end_archive_843.py, tests/scripts/test_orchestrator_subfolder_1006.py, tests/scripts/test_telemetry_run_end_933.py and every test_docs* file naming tools.md
**Notes:** T2's pins in tests/scripts/test_orchestrator_end_scratch_690.py that name `SCRATCH_MAX_FILES` or `files ... over the archive cap of 64 files` change with D2.4: edit them (the coordinator grants the file at commit). Import run_archive inside `reopen` as `end` does. Compare paths with `Path.resolve()`. `reopen` returns its line and tells `main` that a reopen happened through the non-None result; `main` then keeps `started` (D3.3).
**Probe entry:** none (a CLI subcommand; its cases are named tests above)

## Review Focus

Package orchestrator (CLI, Python): state (which archive a `set` restores, the run's start kept, logs joined in order), filesystem (links never followed, partial moves leave the archive, the scratch cap). Risks: a `set` that reopens an unrelated run (another batch, a rewritten brief, a non-lead checkout); a restore that duplicates a run in `batch_grade` by leaving a half archive; a scratch folder that bloats the main checkout's archive.

## Self-review

Coverage: #1607 D2 (T2; D2.4 in T3), D3 scratch restore (T1, T3); #1626 D1 (T1), D3 (T3); docs D4 (T2, T3). No placeholders. T3 consumes T1's `restore` with examples and runs it in its tests (hard edge); T2 and T3 share orchestrator.py and docs/tools.md through T2's Also-touches and the T2 -> T3 edge. Running-app checks: none (no app).
