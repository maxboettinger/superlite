# Lead finish order: finish commits its archives (#1175)

**Goal:** a batch lead's closing steps never void the test stamp: `sl finish` commits the archives it writes, says when a `maxapp ship` stamp needs one more run, warns about uncommitted work, and the lead brief and SDD SKILL.md state one closing order.
**Architecture:** `finish.summary(..., archive=True)` gains a commit step after `run_archive.keep_in_plans`: `git add` + pathspec-limited `git commit` of the archive set (archived copies, plus the plan and its build report when they live in the checkout outside `.superlite/`), skipped in checkpoint mode. `keep_in_plans` keeps a plan's archives in the plans folder the plan already lives in. Texts: SKILL.md (Final review 2, Freeze), docs/tools.md finish row, lead brief `Finish order` line.
**Tech stack:** Python 3.10+ stdlib, pytest (through `sl run_tests`).
**Spec:** this file, section Design; issue #1175.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Max chars:** 17000
LAYERS: unit, headless, evals

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Existing tests stay green; an existing test file changes only when the task Owns it. Verify with `sl run_tests --fast <own test files> --task Tn`. No version edits.
- Tests that need git build a temp repo (`git init`, `user.name`/`user.email` set locally, one initial commit, `.superlite/` in `.git/info/exclude`); never touch the real checkout.

Ruling: finish commits the archives itself (main's ruling for #1175); the commit holds only the archive set (pathspec-limited `git commit -- <files>`), so other staged or unstaged work is never swept in - cost if wrong: a user who wanted one commit squashes two.
Ruling: no commit in checkpoint mode (autocommit off and `checkpoint_note` non-empty): the branch stays untouched by design there; the `archived:` line says to run `sl autocommit apply`, then `sl finish` again - cost if wrong: one more finish call.
Ruling: the `stamp:` line names `maxapp test` (and `maxapp smoke`), not `sl run_tests --full`, because run_tests reuses a not_code ancestor's maxapp stamp without a run (`suite_stamp.green_base`) and so writes no stamp for HEAD, while `maxapp ship`'s gates need one for HEAD's exact tree - cost if wrong: the lead runs the suite through maxapp directly once.
Ruling: the extra full run after finish is asked only when `.maxapp` at the run root sets `test_paths` (test gate) or `smoke_plan` and `ui_paths` (smoke gate); other projects keep the final review's full run as the last one (layer stamps skip `docs/plans/`) - cost if wrong: a gate this misses fails `merge` with exit 3, as today.
Ruling: a plan already in `<root>/docs/plans` or `<root>/docs/superpowers/plans` keeps its archives beside it ("one plans folder in both"); other plans go to `run_archive.plans_dir` as before - cost if wrong: archives land in the older folder of a repo that has both.
Ruling: `Detail: contracts` (named tests with exact inputs and outputs) - cost if wrong: an implementer asks once.
Ruling: B351 also edits run_archive.py, backlog_brief.py, docs/tools.md and their tests (no open batch lists them) - cost if wrong: none.

## Design

### What #1175 asks
One documented order: commit every task, write the archives, commit them, run the stamped full check, report; a lead never reports DONE with uncommitted work. Today finish leaves the archives untracked after the full run, so committing them moves HEAD's tree and `maxapp ship`'s exact-tree stamp gate (`maxapp` `ship_test_gate`, `ship_smoke_gate`) fails `backlog ship merge` with exit 3.

### finish (T1)
After `kept = run_archive.keep_in_plans(...)` and only when `kept` is non-empty and `archive=True`:
1. Files = `kept` plus the plan and `<plan stem>.build-report.md` / `.json` beside it when each exists, lies under the run root and not under `<root>/.superlite/`; root-relative posix paths, deduplicated in order.
2. Checkpoint mode (`checkpoint_note(ledger)` non-empty): no git call; line A4.
3. Else `commit_archives(root, files, subject, trailers)`: `git add -- <files>`; `git diff --cached --quiet -- <files>` exit 0 means unchanged (A2); else `git commit -q -m <message> -- <files>` (hooks run); exit 0 gives A1 with `git rev-parse HEAD`; any failure (git missing, ignored path, hook refusal) gives A3 with the last non-empty stderr (else stdout) line that does not start with `hint:`, cut to 200 characters.
4. After A1, `.maxapp` gates (testcmd.read_maxapp(root)): `test_paths` non-empty -> `maxapp test`; `smoke_plan` and `ui_paths` non-empty -> `maxapp smoke`; any -> line S.
5. Outside checkpoint mode, `git status --porcelain --untracked-files=normal -- . ':!.build'` paths not under `.superlite/` -> line W.

Subject: `Archive run <plan stem>: plan, build report and ledger`; each `--trailer` ends the message (blank line, then one per line). `finish --trailer "Key: value"` (repeatable) is checked with `autocommit.apply_options`; an invalid one prints `finish: <error>` and exits 2 before anything is written.

### Texts (T3, T4)
SKILL.md Final review 2 starts the full run on a clean committed tree (a run that ships with autocommit off runs `autocommit apply` first). Freeze: finish (with trailers) commits its archives; the `stamp:` line's run comes next; nothing is committed after the stamped run; never report DONE with uncommitted work. The lead brief gains the same order as one `Finish order` line.

```mermaid
flowchart LR
  C[tasks committed / autocommit apply] --> F[finish: keep_in_plans + commit_archives]
  F -->|stamp: line| M[maxapp test / smoke on HEAD]
  F -->|no gate| S[ship]
  M --> S
```

## Coverage
**Coverage:** off (bounded change to an existing flow; rulings above)

## File structure
- `skills/subagent-driven-development/scripts/finish.py`: archive commit, stamp and warning lines, `--trailer` (T1).
- `tests/scripts/test_finish_archive_commit_1175.py` (new), `tests/scripts/test_finish_b237.py` (pinned line) (T1).
- `skills/subagent-driven-development/scripts/run_archive.py`, `tests/scripts/test_run_archive_plans_folder_1175.py` (T2).
- `skills/subagent-driven-development/SKILL.md`, `docs/tools.md`, `tests/scripts/test_docs_1175_finish_order.py` (T3).
- `skills/subagent-driven-development/scripts/backlog_brief.py`, `tests/scripts/test_backlog_brief_jira_208.py`, `tests/scripts/test_lead_brief_finish_order_1175.py` (T4).

## Task graph
```mermaid
flowchart LR
  T1[finish commits archives]
  T2[archives beside the plan]
  T3[SKILL.md and tools.md order]
  T4[lead brief finish order]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 finish commits archives :t1, 0, 556s
  section lane 2
  T3 SKILL.md and tools.md order :t3, 0, 450s
  section lane 3
  T4 lead brief finish order :t4, 0, 450s
  section lane 4
  T2 archives beside the plan :t2, 0, 446s
```

critical path: T1 (9.3 min) · peak width 4 · predicted build 9.3 min · predicted total ≈ 23.8 min (target ✗ 11.0)

## Package: finish order
App type: CLI script (finish) and generated text. Categories: file (paths inside or outside the root, ignored paths), protocol (git exit codes, hooks), state (checkpoint mode, dirty tree), encoding (trailer values).
**Probe entry:** none (Ruling: finish needs a run folder, a ledger and a git repo; its cases are named tests on temp repos).

### T1 finish commits archives · Complexity 5 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/finish.py, tests/scripts/test_finish_archive_commit_1175.py, tests/scripts/test_finish_b237.py
**Components:** 2
**LOC owned:** 260
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 5 min (2 components, about 260 LOC, fast tests)
**Covers:** "finish (T1)"
**Consumes:** none
**Produces:** finish.commit_archives(root: Path, files: list[str], subject: str, trailers: list[str]) -> tuple[str, str] · finish.main(argv) accepts --trailer
e.g. commit_archives(root, ["docs/plans/a.md"], "Archive run a: plan, build report and ledger", []) -> ("committed", "<40-hex sha>")
e.g. the same call again with no change -> ("unchanged", "")
e.g. with a pre-commit hook that prints `nope` and exits 1 -> ("failed", "nope")
Lines (exact; `{files}` = ", ".join(files), `{sha10}` = sha[:10]):
- A1 `archived: {files} (committed {sha10}: they outlive the worktree)`
- A2 `archived: {files} (already committed: no change)`
- A3 `archived: {files} (not committed: {reason}; commit them with the branch before the full run)`
- A4 `archived: {files} (not committed: this run's tasks are checkpoints; run sl autocommit apply, then sl finish again)`
- S `stamp: the archive commit {sha10} is newer than every full run; maxapp ship needs a stamp for HEAD's exact tree: run {cmds} in {root} now and commit nothing after it (#1175)` with {cmds} `maxapp test`, `maxapp smoke` or `maxapp test and maxapp smoke`
- W `WARNING: uncommitted changes outside the archives: {n} file(s) ({first five}{ (+k more)}); commit them before the full run: a dirty tree gets no test stamp (#1175)`
**Review Focus:** state: `test_archives_committed_and_tree_clean` (plan in .superlite: HEAD gains one commit whose files are exactly the archive set; A1's sha10 equals HEAD's; `git status --porcelain` empty); `test_rerun_unchanged` (no metrics.jsonl, second finish prints A2, HEAD unchanged); `test_checkpoint_mode_commits_nothing` (A4, HEAD unchanged); `test_plan_in_docs_plans_commits_plan_and_report` (plan and both build-report files in the commit when they exist); protocol: `test_hook_refusal_is_reported` (A3 with `nope`, HEAD unchanged); `test_other_work_not_swept_in` (a staged `src/x.py` stays staged and uncommitted; W names it); file: `test_stamp_line_only_with_gates` (`.maxapp` `test_paths=Sources` -> S with `maxapp test`; plus `smoke_plan=x` and `ui_paths=UI` -> `maxapp test and maxapp smoke`; no `.maxapp` -> no `stamp:` line; A2 -> no `stamp:` line); encoding: `test_trailers_end_the_message` (`--trailer "Claude-Session: https://x"` -> HEAD message's last line); `test_bad_trailer_exits_2_before_writing` (`--trailer bad` -> exit 2, `finish: ` error, no archive file, HEAD unchanged).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** existing code it calls: `autocommit.apply_options(args) -> (squash, trailers, error)`, `testcmd.read_maxapp(root) -> dict`, `run_archive.keep_in_plans` (unchanged call). `summary()` gains `trailers=()`; `main()` passes the validated trailers. Update the pinned A-line in test_finish_b237.py to the new text the same test now produces. Read `.maxapp` only through `testcmd.read_maxapp`; a read error means no gates.

### T2 archives beside the plan · Complexity 2 · Est. context 22k
**Owns:** skills/subagent-driven-development/scripts/run_archive.py, tests/scripts/test_run_archive_plans_folder_1175.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1.5 min (1 component, about 50 LOC, fast tests)
**Covers:** "Lead finish order: finish commits its archives (#1175)"
**Consumes:** none
**Produces:** run_archive.keep_in_plans(plan: str, sd: str, today: str | None = None) -> list[str]
e.g. root has docs/superpowers/plans/ and the plan is docs/plans/2026-11-30-x.md -> ["docs/plans/2026-11-30-x.progress.md"] (nothing written under docs/superpowers/plans)
e.g. root has docs/superpowers/plans/ and the plan is .superlite/x.md -> ["docs/superpowers/plans/<today>-x.md", "docs/superpowers/plans/<today>-x.progress.md"] (unchanged behaviour)
**Review Focus:** file: `test_plan_in_docs_plans_keeps_archives_beside_it` (first example); `test_plan_in_superpowers_plans_keeps_them_there` (plan in docs/superpowers/plans, no docs/plans folder -> only the progress copy there); `test_plan_elsewhere_uses_plans_dir` (second example, `today="2026-11-30"`).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** in `keep_in_plans`, `dest = src.parent` when `src.parent` equals `(root / "docs" / "plans").resolve()` or `(root / "docs" / "superpowers" / "plans").resolve()`, else `plans_dir(root)`; the same-folder branch already copies only progress.md. Update the docstring line at the top of the file.

### T3 SKILL.md and tools.md order · Complexity 2 · Est. context 30k
**Owns:** skills/subagent-driven-development/SKILL.md, docs/tools.md, tests/scripts/test_docs_1175_finish_order.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2 min (1 component, about 40 LOC, fast tests)
**Covers:** "Texts (T3, T4)"
**Consumes:** none
**Produces:** none
**Review Focus:** `test_skill_final_review_2_needs_committed_tree` (step 2 names a clean committed tree and `autocommit apply` for a run that ships with autocommit off); `test_skill_freeze_states_order` (Freeze names `--trailer`, that finish commits the archives, the `stamp:` line run, "commit nothing after" the stamped run, and never DONE with uncommitted work); `test_tools_finish_row_names_commit` (the finish row holds `committed <sha>`, `stamp:`, `--trailer` and `#1175`, and no longer `commit them with the branch: they outlive`).
**Steps:** 1 failing tests, 2 run: FAIL, 3 edit, 4 run: PASS, 5 run every test that reads SKILL.md or docs/tools.md (`grep -l` in tests/scripts) with `--task T3`
**Notes:** keep the Final review numbering (test_docs_b98_sdd pins steps 2 and 5) and step 1's text (test_docs_568_freeze_format). One or two sentences each; quote A1/S/W exactly as T1's Produces lists them.

### T4 lead brief finish order · Complexity 2 · Est. context 26k
**Owns:** skills/subagent-driven-development/scripts/backlog_brief.py, tests/scripts/test_backlog_brief_jira_208.py, tests/scripts/test_lead_brief_finish_order_1175.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 1.5 min (1 component, about 40 LOC, fast tests)
**Covers:** "Texts (T3, T4)"
**Consumes:** none
**Produces:** backlog_brief.FINISH_ORDER: str
e.g. FINISH_ORDER.format(sl="/x/sl") starts with "Finish order (#1175): commit every task"
**Review Focus:** `test_build_brief_has_finish_order` (a build-phase lead brief holds `FINISH_ORDER.format(sl=...)` as its own line right before the `Ship:` line); `test_plan_brief_has_no_finish_order` (phase "plan" brief does not).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 run every test under tests/scripts that imports backlog_brief with `--task T4`
**Notes:** FINISH_ORDER is exactly: "Finish order (#1175): commit every task (autocommit off: `{sl} autocommit apply --plan .superlite` first, one `--trailer \"Key: value\"` per attribution line your harness requires), then `{sl} finish --plan .superlite` with the same trailers (it commits the plan, its build report and the ledger copy it archives), then the run its `stamp:` line names, on that clean tree, then ship; commit nothing after the stamped full run (a test stamp covers only HEAD's exact tree), and never report DONE with uncommitted work or tasks that are only checkpoints." Insert it in the build phase only, after the `Acceptance:` line. Add the same line to the GH_LEAD golden in test_backlog_brief_jira_208.py.

## Review Focus
- finish: the archive commit holds only the archive set; checkpoint mode makes no commit; the stamp line appears only after a real commit with a gate; a bad trailer writes nothing.
- texts: SKILL.md, tools.md and the lead brief state the same order and quote finish's lines exactly.

## Self-review
Every Design item maps to T1-T4; no edges (T3 and T4 quote T1's exact lines from its Produces, a names-only dependency); no file is owned twice.
