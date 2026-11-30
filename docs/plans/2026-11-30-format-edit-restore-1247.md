# B382: a sanctioned restore for format edits to files the run does not own (#1247)

**Goal:** the coordinator brackets its one whole-tree format run at the final-review gate with `sl format_edit start` and `sl format_edit restore`; `restore` puts back every file the format run changed outside the run's files, so nothing unrelated gets committed through `commit_task --also`.
**Architecture:** a new hand-parsed script `format_edit.py` (modelled on `render_edit.py`) records the dirty set with a content hash per file in `.superlite/format-edits.json`, then compares, keeps run files, restores the rest from HEAD through its own git call (the guard judges only the `sl` command text); SKILL.md Final review step 1 and docs/tools.md name it.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1247 ("Expected: format edits outside the run's changed files can be undone without committing them. Suggested fix: record the dirty set before the format step, and give the coordinator one sanctioned command that restores files the formatter changed outside the run's changed files. Name that command in SKILL.md.")
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/SKILL.md, skills/subagent-driven-development/scripts/format_edit.py (new), tests/scripts/test_format_edit_1247.py (new), tests/scripts/doc_contract_parsers.py, docs/tools.md, tests/scripts/test_docs_568_freeze_format.py, tests/scripts/test_orchestrator.py, tests/scripts/test_docs_format_edit_1247.py (new). Never edit run_tests.py, pt_review.py, finish.py, findings.py, fleet_lead.py, backlog_brief.py, release.py (other open batches own them); importing a function from run_tests.py is fine.
- Every code line in `skills/subagent-driven-development/scripts/*.py` carries the trailing `# O(...)` complexity comment the existing scripts carry; stdlib only.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b382-format-step-sanctioned-revert/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today SKILL.md:89 has the coordinator run a path-less format command over the whole tree, then `commit_task Tn` per owning task. A formatter edit to a file no task owns cannot be reverted (the coordinator guard refuses `git checkout`), so the only way out is `commit_task --also`, which commits an unrelated change into the run.

Ruling: main's ruling "New restore command" is built as `sl format_edit start|restore`, a new script beside `render_edit` (same shape: hand-parsed, a record under `.superlite/`, its own git call); not a `render_edit` subcommand, whose record makes the guard allow edits, which a format baseline must not (lead's ruling).
Ruling: run files are the plan tasks' files (Owns, `**Also-touches:**`, `--also`/`--claim` ledger entries, through `commit_task.add_also_owns`) plus files changed between the run's base (`run_tests.base_commit_of`) and HEAD; a run file is always kept, dirty before `start` or not, since with autocommit off the run's own files are dirty at the gate (lead's ruling).
Ruling: a non-run file dirty before `start` and changed since is left alone and reported with exit 1 (restoring it to HEAD would drop the earlier edit); one unchanged since is not mentioned (lead's ruling).
Ruling: `start` replaces an earlier record rather than refusing it, so a stale record from an earlier round never restores files that were dirty before this format run; `restore` drops the record (lead's ruling).
Ruling: no `status` subcommand and no gate in commit_task, finish or the packet: a leftover record grants nothing and the next `start` replaces it (YAGNI; finish.py and pt_review.py belong to other open batches) (lead's ruling).
Ruling: SKILL.md stays under its 13500-character cap by cutting three sentences no test pins and no step acts on: Setup's "`commit_task` excludes `.superlite/` in `.git/info/exclude` itself.", Measure's "(`**Budget-usd:**`: cap)" (metrics.md holds it) and Graphify's "prints JSON." (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  G["gate: tasks committed"] --> S["sl format_edit start: dirty set + hashes to .superlite/format-edits.json"]
  S --> F["project format command, whole tree"]
  F --> R["sl format_edit restore"]
  R --> K["run file: kept F (Tn), next: commit_task"]
  R --> B["other file changed by format: restored F / removed F"]
  R --> L["other file dirty before and changed: left F, exit 1"]
  K --> C["commit_task Tn per owner"]
```

## File structure

- skills/subagent-driven-development/scripts/format_edit.py: `start`, `restore`, the record (T1).
- tests/scripts/test_format_edit_1247.py: T1's tests.
- tests/scripts/doc_contract_parsers.py: only if the doc-contract tests need an entry for the new tool (T1).
- skills/subagent-driven-development/SKILL.md: Final review step 1 names the command; three cuts for the cap (T2).
- docs/tools.md: the `format_edit` row (T2).
- tests/scripts/test_docs_568_freeze_format.py, tests/scripts/test_orchestrator.py, tests/scripts/test_docs_format_edit_1247.py: the pinned gate line and doc pins (T2).

## Task graph

```mermaid
flowchart LR
  T1[format_edit script]
  T2[SKILL.md and tools.md name it]
  %% taskgraph
  T1 -->|hard| T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 format_edit script :t1, 0, 516s
  T2 SKILL.md and tools.md name it :t2, 516, 491s
```

critical path: T1 → T2 (16.8 min) · peak width 1 · predicted build 16.8 min · predicted total ≈ 31.3 min

## format_edit

**Probe entry:** `sl format_edit start --plan plan.md`, a formatter edit to an owned and to an unowned file, then `sl format_edit restore --plan plan.md` in a temp git repo.

### T1 format_edit script · Complexity 4 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/format_edit.py, tests/scripts/test_format_edit_1247.py, tests/scripts/doc_contract_parsers.py
**Components:** 1
**LOC owned:** 260
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4 min (1 component, about 260 LOC, fast tests)
**Consumes:** none
**Produces:** format_edit.main(argv: list | None = None) -> int
  e.g. format_edit.main(["start"]) -> 0 and stdout `format_edit: recorded 2 dirty files`
  e.g. format_edit.main(["restore"]) with no record -> 2 and stderr `format_edit: no baseline recorded; run sl format_edit start before the format command`
**Review Focus:** state: a run file dirty before `start` (autocommit off) is kept, never `left`; a stale record is replaced by `start`; error-path: a failing `git checkout` keeps the record and exits 2; file: deleted tracked file restored, new untracked file removed, `.superlite/` never listed or touched, a path with a space
**Test code (contracts):** tests/scripts/test_format_edit_1247.py, importing `format_edit` the way tests/scripts/test_render_edit_547.py imports `render_edit` (`from test_plan_tools import SCRIPTS`). Fixture `repo(tmp_path, monkeypatch)`: `git init -q -b main`, user config, commit "init" with `src/owned.py` = `a = 1\n`, `src/other.py` = `b = 1\n`, `src/run.py` = `r = 1\n`, `src/both.py` = `c = 1\n`, `notes/pre.txt` = `p\n`, `plan.md` = `# Plan\n\n### T3 seed\n**Owns:** src/owned.py\n**Tests:** fast\n`; then `git checkout -q -b topic`, set `src/run.py` = `r = 2\n`, commit "run"; `mkdir .superlite`; chdir into the repo.
- `test_restore_sorts_format_edits`: before start, `notes/pre.txt` = `p dirty\n`, `src/both.py` = `c = 2\n`. `main(["start", "--plan", "plan.md"]) == 0`, stdout `format_edit: recorded 2 dirty files\n`; `.superlite/format-edits.json` has `"dirty"` keys exactly `["notes/pre.txt", "src/both.py"]` and a numeric `"started"`. Formatter: `src/owned.py` = `a=1\n`, `src/run.py` = `r=2\n`, `src/other.py` = `b=1\n`, `src/both.py` = `c = 3\n`, new `src/new.py` = `n\n`. `main(["restore", "--plan", "plan.md"]) == 1`; stdout lines exactly: `left src/both.py: dirty before the format step`, `removed src/new.py`, `restored src/other.py`, `kept src/owned.py (T3)`, `kept src/run.py (run file)`, `next: commit_task T3 --plan plan.md`, `format_edit: restored 1, removed 1, kept 2, left 1`. After: `src/other.py` is `b = 1\n`, `src/new.py` is gone, `src/both.py` is `c = 3\n`, `src/owned.py` is `a=1\n`, `src/run.py` is `r=2\n`, `notes/pre.txt` is `p dirty\n`, `.superlite/format-edits.json` is gone.
- `test_restore_without_record_is_an_error`: `main(["restore"]) == 2`, stderr `format_edit: no baseline recorded; run sl format_edit start before the format command\n`.
- `test_start_replaces_an_earlier_record`: `main(["start"])`, then `src/other.py` = `b = 2\n`, `main(["start"]) == 0`, then `main(["restore"]) == 0`, its last stdout line `format_edit: restored 0, removed 0, kept 0, left 0`, `src/other.py` still `b = 2\n`.
- `test_deleted_tracked_file_comes_back`: `main(["start"])`, delete `src/other.py`, `main(["restore"]) == 0`, stdout holds `restored src/other.py`, file is `b = 1\n`.
- `test_superlite_files_never_touched`: `main(["start"])`, write `.superlite/notes.md` and `.superlite/stable.json`, `main(["restore"]) == 0`: both files still exist, no stdout line names `.superlite`; the record of `start` has no `.superlite/` key.
- `test_plan_from_stable_json`: `.superlite/stable.json` = `{"plan": "<abs plan.md>"}`; `main(["start"])`, `src/owned.py` = `a=1\n`, `main(["restore"]) == 0`, stdout holds `kept src/owned.py (T3)` and `next: commit_task T3 --plan <abs plan.md>`.
- `test_claimed_file_is_a_run_file`: `.superlite/progress.md` holds the line commit_task writes for `--claim` (build it with `commit_task.ledger_name`/the ALSO_LINE format the module uses: T3 also commits `src/other.py`); `main(["start", "--plan", "plan.md"])`, `src/other.py` = `b=1\n`, restore: `kept src/other.py (T3)`, file stays `b=1\n`.
- `test_path_with_space`: committed `src/my file.py` = `x = 1\n`; start; formatter writes `x=1\n`; restore: `restored src/my file.py`, content `x = 1\n`.
- `test_checkout_failure_keeps_record`: monkeypatch `format_edit._git` so a `checkout` call returns returncode 1 with stderr `boom`; start, edit `src/other.py`, `main(["restore"]) == 2`, stderr starts `format_edit: cannot restore src/other.py: boom`, the record file still exists.
- `test_usage`: `main([]) == 2` and `main(["status"]) == 2`, stderr holds `usage: sl format_edit start [--plan P] | restore [--plan P]`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_format_edit_1247.py --task T1`), 3 implement as Notes say, 4 run: PASS, then also `tests/scripts/test_doc_contract_parsers.py tests/scripts/test_doc_contract.py tests/scripts/test_re_keywords.py tests/scripts/test_no_popup_windows.py --task T1`: PASS (add the tool to doc_contract_parsers.py only if one of these fails for it).
**Notes:**
- Module docstring first, as render_edit.py's: `format_edit.py start [--plan P] | restore [--plan P]`, one line per subcommand, `#1247`; complexity notation block.
- Arguments: hand-parsed like render_edit (`--plan P` anywhere after the subcommand); anything else, no subcommand or an unknown one: USAGE on stderr, exit 2. `--help`/`-h`: USAGE on stdout, exit 0.
- Root: `state.git_root(".")` (None: `format_edit: not inside a git repository`, exit 2). State folder: `state.for_plan(P)` when `--plan P` is given, else `state.resolve(strict=False)`; relative: under the root. Plan file: P when P is a file, else `stable.json`'s `plan` in the state folder, else none.
- Dirty set: `git -C root status --porcelain=v1 -z --untracked-files=all --no-renames`; entries `XY path`; drop `.superlite` and `.superlite/...`. Hash: sha256 hex of the file bytes; a symlink: of `link:` + its target; a missing file: `null`.
- `start`: write `{"started": time.time(), "dirty": {path: hash}}` to `<state>/format-edits.json` (`json.dumps(indent=1, sort_keys=True)`), replacing any record; print `format_edit: recorded N dirty files`.
- `restore`: no record -> the Produces error. Run files: owners from `nt.parse_plan(plan)` plus `commit_task.add_also_owns(info, <state>/progress.md)`, owner of F = sorted ids whose `owns` `nt.owns_match(F, owns)`; plus `git diff --name-only -z <base> HEAD` with `base, _ = run_tests.base_commit_of(root)` (empty base: no diff files). For each dirty path in sorted order: an owned path -> `kept F (T3)` (several owners: `T3,T5`); a diff path -> `kept F (run file)`; recorded with the same hash -> nothing; recorded with another hash -> `left F: dirty before the format step`; porcelain `??` -> unlink, `removed F`; else `git -C root checkout HEAD -- F` (rc != 0: write nothing, keep the record, `format_edit: cannot restore F: <stderr stripped>`, exit 2) -> `restored F`. Then `next: commit_task <owner ids, sorted, deduplicated, space-joined> --plan <P or the stable.json plan>` when any owned path was kept; then `format_edit: restored N, removed N, kept N, left N`; delete the record; exit 1 when left > 0, else 0.
- Module-level `_git(root, *args)` returning `subprocess.CompletedProcess` (capture_output, text) is the one git entry, so the failure test can patch it.

## Docs

**Probe entry:** none (Ruling: two doc files and their pinning tests; the cases are named tests).

### T2 SKILL.md and tools.md name it · Complexity 2 · Est. context 35k
**Owns:** skills/subagent-driven-development/SKILL.md, docs/tools.md, tests/scripts/test_docs_568_freeze_format.py, tests/scripts/test_orchestrator.py, tests/scripts/test_docs_format_edit_1247.py
**Components:** 2
**LOC owned:** 40
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2 min (2 components, about 40 LOC, fast tests)
**Consumes:** format_edit.main(argv: list | None = None) -> int (T1)
**Review Focus:** regression: SKILL.md stays at most 13500 characters with every `SDD_PINNED` phrase; the gate line stays one line, still followed by step 2
**Test code (contracts):**
- tests/scripts/test_docs_568_freeze_format.py: `GATE` becomes exactly the new step-1 line below; its three tests otherwise unchanged.
- tests/scripts/test_orchestrator.py: append to `SDD_PINNED` under a `# test_docs_format_edit_1247.py` comment: `` "between `\"$SL\" format_edit start` and `format_edit restore`" `` and `"(it undoes edits outside the run's files)"`.
- tests/scripts/test_docs_format_edit_1247.py: `test_gate_brackets_the_format_run`: the SKILL.md line starting `1. Gate:` holds `` `"$SL" format_edit start` `` before `` `format_edit restore` `` before `` `commit_task Tn` ``; `test_tools_row`: docs/tools.md has exactly one line starting `` | `format_edit` | ``, right after the line starting `` | `render_edit` | ``, holding `format-edits.json`, `` `kept F (Tn)` ``, `` `restored F` ``, `` `removed F` ``, `` `left F: dirty before the format step` ``, `exit 1`, `exit 2` and `#1247`; `test_sdd_cap_kept`: `len(SKILL.md text) <= 13500`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_docs_format_edit_1247.py tests/scripts/test_docs_568_freeze_format.py --task T2`), 3 edit the docs as Notes say, 4 run: PASS, then also `tests/scripts/test_orchestrator.py tests/scripts/test_doc_contract.py tests/scripts/test_docs_b118.py tests/scripts/test_docs_contract.py --task T2`: PASS.
**Notes:**
- SKILL.md step 1 becomes exactly: ``1. Gate: all tasks and reviews committed, all seams `verified`. Then run the project's format command once: over the run's changed files, or the whole tree when it takes no paths (workers skip that one), between `"$SL" format_edit start` and `format_edit restore` (it undoes edits outside the run's files); `commit_task Tn` per owning task for what it changed.``
- SKILL.md cuts (each occurs once): delete `` `commit_task` excludes `.superlite/` in `.git/info/exclude` itself. `` with its leading space (Setup); delete `` (`**Budget-usd:**`: cap)`` with its leading space (Measure and budget); `` `"$SL" graphify_gate` prints JSON. `use` false`` becomes `` `"$SL" graphify_gate`: `use` false`` (Setup). The result is 13494 characters.
- docs/tools.md, a new row right after the `render_edit` row: ``| `format_edit` | `format_edit.py start [--plan P] \| restore [--plan P]`: brackets the coordinator's one format run at the final-review gate. `start` records the dirty files with a hash of each in `.superlite/format-edits.json`, replacing an earlier record. `restore` puts back what the format run changed outside the run's files: a tracked file to HEAD (`restored F`), a new untracked file deleted (`removed F`). A run file (a task's Owns, `**Also-touches:**` or `--also`/`--claim` file, or one changed between the run's base and HEAD) is kept (`kept F (Tn)`, `kept F (run file)`) and `next: commit_task Tn ... --plan P` names its owners; a file dirty before `start` and changed since is left (`left F: dirty before the format step`, exit 1). It ends `format_edit: restored N, removed N, kept N, left N` and drops the record. Errors: `format_edit: <reason>` on stderr, exit 2 (no record: run `start` first) (#1247) |``

## Review Focus

- format_edit (CLI over git): categories state, file, error-path. Cases: T1's Review Focus; the restore never touches a path outside the git root or under `.superlite/`; `git checkout` runs with `--` before the path.
- Docs: category regression. Cases: T2's Review Focus.

## Self-review

Coverage: #1247's "record the dirty set before the format step" and "one sanctioned command that restores files the formatter changed outside the run's changed files" are T1; "Name that command in SKILL.md" is T2. No placeholders. One hard edge: T2's doc-contract tests read T1's source. Measurable fields set.
