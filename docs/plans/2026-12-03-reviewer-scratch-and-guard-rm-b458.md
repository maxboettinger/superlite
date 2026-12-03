# B458: a package reviewer keeps its scratch out of the shared tree; the guard removes an untracked folder with links (#1458)

**Goal:** the coordinator guard passes `rm -r`/`rmdir` of an untracked, unowned, not-ignored folder that holds symlinks or hard links (a `.venv`), and still blocks it when one file in it is tracked or owned; agents/package-reviewer.md names the reviewer's scratch place, says to remove it before the report, and its report check names untracked paths it made.
**Architecture:** guard_judge.py `_tree_why` (only rm/rmdir of an untracked, not-ignored folder reads it) stops refusing links below the folder; the name, plain-file and 2000-entry checks stay. agents/package-reviewer.md gains one `- Scratch:` rule line. Docs: docs/hooks.md, docs/tools.md.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-03-reviewer-scratch-and-guard-rm-b458.md (this file, section Design; issue #1458).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: agents/package-reviewer.md, skills/subagent-driven-development/scripts/guard_judge.py, docs/hooks.md, docs/tools.md, tests/scripts/test_guard_rm_scratch_1458.py, tests/scripts/test_guard_rm_dir_421.py, tests/scripts/test_guard_false_blocks_554.py, tests/scripts/test_reviewer_scratch_1458.py. Never edit pyproject.toml (B416 holds it), skills/subagent-driven-development/scripts/commit_task.py (B457), skills/subagent-driven-development/scripts/backlog_run.py (B459), agents/fixer-*.md or guard_tools.py. A pinned test elsewhere that a text change breaks may be updated (name it in your report).
- The `- Experiments:`, `- Mutation checks:` and `- A \`Red runs (task reports):\`` lines of agents/package-reviewer.md stay byte-identical (tests/scripts/test_fleet_roles_docs.py and test_docs_reviewer_mutation_1097.py pin them and their order).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b458-reviewer-scratch-and-guard-rm/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Issue #1458: a package reviewer left `.build/rev-scratch` (a pyproject copy, uv.lock, a `.venv` with symlinks) untracked in the run root. The checker refuses command checks while `git status` is not empty (agents/checker.md:32), and the coordinator guard refuses `rm -rf .build/rev-scratch`: `_tree_why` (guard_judge.py:1795) returns `symlink <rel>` for any link below the folder.
Guard: rm never follows a link below the folder it removes (it unlinks the link), and removing one name of a hard-linked file leaves its other names and content. So `_tree_why` keeps its checks in this order: entry count over MAX_TREE, a `.git`/`.superlite`/run-file name (a link with such a name too), then a link (symlink, or a file with st_nlink > 1) is accepted without descent, a folder is walked, anything else that is no plain file blocks. Unchanged: the tracked check (`git ls-files --error-unmatch` on the folder, before the scan), the Owns check, the ignored branch, the folder itself being a link, glob targets, the single-file rule (a hard-linked single file still blocks), MAX_TREE 2000 (a uv `.venv` of this project measured 767 entries, 3 symlinks, 0 hard links). `_tree_why` and `_tree_ok` have no caller outside the rm/rmdir housekeeping path (R1).
Reviewer: a new rule line right after the `Red runs` line:
`- Scratch: every scratch file or folder you make besides an experiment worktree (a copied manifest or lockfile, a virtualenv, a script, a log) goes under \`.superlite/scratch/<NAME>/\` in \`Root:\` (NAME as for \`--worker\`; \`.superlite/\` never shows in \`git status\`), never elsewhere in the shared tree: the checker refuses its command checks while \`git status\` lists an untracked path. A command that needs the run's start tree runs through \`<abs sl> worktree scratch -- COMMAND\`; one that needs the reviewed checkpoint, in a \`mutate start\` tree (the \`Mutation checks:\` rule). Remove your scratch folder and any experiment worktree before you report; then \`git status --porcelain --untracked-files=all\` lists no untracked path you made except your new regression tests: name each one you could not remove on a \`shared tree: left <path>\` report line and end with status DONE_WITH_CONCERNS.`

Ruling: the guard rule lives in guard_judge.py `_tree_why`, not guard_tools.py (because guard_tools reads interpreter code; the Bash rm/rmdir housekeeping verdict is guard_judge's `_housekeeping_at`), so guard_tools.py stays unchanged and guard_judge.py, held by no started batch, is edited (lead's ruling).
Ruling: hard links below the folder pass too, not only symlinks (because rm removes only that name, and uv links a `.venv` by hard links on Linux); the single-file rule keeps its hard-link refusal (lead's ruling).
Ruling: "the report check" is the reviewer's own pre-report check (agents/package-reviewer.md: `git diff` ... `shared tree: only the fix`), now with `git status --porcelain --untracked-files=all` and a `shared tree: left <path>` line; no fleet-side snapshot of untracked paths at spawn (because the issue's files and test idea name only the reviewer rules) (lead's ruling).
LAYERS: unit headless evals

## Main diagram

```mermaid
flowchart LR
  RM["coordinator: rm -rf .build/rev-scratch"] --> HK["guard_judge._housekeeping_at"]
  HK --> TR{"git ls-files tracked?"}
  TR -- yes --> B1["block: tracked by git"]
  TR -- no --> OW{"a task Owns it or below?"}
  OW -- yes --> B2["block: owned by task"]
  OW -- no --> TW["_tree_why: links pass, names and 2000 cap block"]
  REV["package reviewer"] --> SC[".superlite/scratch/NAME/"] --> CL["removed before the report; git status check"]
```

## File structure

- skills/subagent-driven-development/scripts/guard_judge.py: `_tree_why` accepts links, its and `_tree_ok`'s comments (T1).
- tests/scripts/test_guard_rm_scratch_1458.py: T1's new tests.
- tests/scripts/test_guard_rm_dir_421.py, tests/scripts/test_guard_false_blocks_554.py: pins flipped (T1).
- docs/hooks.md, docs/tools.md: the rm folder rule text (T1).
- agents/package-reviewer.md, tests/scripts/test_reviewer_scratch_1458.py: T2.

## Task graph

```mermaid
flowchart LR
  T1[guard rm of a folder with links]
  T2[reviewer scratch rule]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 guard rm of a folder with links :t1, 0, 334s
  section lane 2
  T2 reviewer scratch rule :t2, 0, 279s
```

critical path: T1 (5.6 min) · peak width 2 · predicted build 5.6 min · predicted total ≈ 19.0 min

## Guard

### T1 guard rm of a folder with links · Complexity 2 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_rm_scratch_1458.py, tests/scripts/test_guard_rm_dir_421.py, tests/scripts/test_guard_false_blocks_554.py, docs/hooks.md, docs/tools.md
**Components:** 2
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 90 LOC, fast tests)
**Covers:** Design
**Consumes:** guard_judge.judge(cmd, cwd, project, mode, sds) -> Verdict | None (existing) · guard_judge._tree_why(top) -> str (existing)
**Produces:** guard_judge._tree_why(top: str) -> str (links below `top` no longer a reason)
  e.g. a folder holding `.venv/bin/python` -> `/usr/bin/python3` -> `""`; one holding a link named `.git` -> `"holds .git, .superlite or a run file"`; 2001 plain files -> `"more than 2000 entries"`
**Review Focus:** security (a guard loosened): `test_rev_scratch_with_venv_links_passes`, `test_one_tracked_file_blocks`, `test_owned_file_below_blocks`, `test_link_named_git_blocks`, `test_link_to_big_folder_not_walked`, `test_rm_keeps_link_targets`
**Test code (tests):** tests/scripts/test_guard_rm_scratch_1458.py, with the fixture and `j(P, cmd)` helper of tests/scripts/test_guard_rm_dir_421.py (temp git repo, run plan whose T1 Owns `src/a.py, tests/owned/`, T2 Owns `gen/sub/keep.py`); `scratch(P)` builds `.build/rev-scratch/` with `pyproject.toml`, `uv.lock`, `.venv/pyvenv.cfg`, `.venv/lib/python3.12/site-packages/pkg/__init__.py`, symlinks `.venv/bin/python -> sys.executable`, `.venv/bin/python3 -> python`, `.venv/lib64 -> lib`, and a hard link `.venv/h.py` of `src/a.py`; no .gitignore line covers `.build/`:
- `test_rev_scratch_with_venv_links_passes`: `j(P, c) is None` for `rm -rf .build/rev-scratch`, `rm -r .build/rev-scratch/`, `rm -rf .build` and `cd .build && rm -rf rev-scratch`; `gj._tree_why(str(P/".build/rev-scratch")) == ""`.
- `test_one_tracked_file_blocks`: `git add -f .build/rev-scratch/pyproject.toml` and commit -> `rm -rf .build/rev-scratch` gives kind `code`, why `tracked by git`.
- `test_owned_file_below_blocks`: the plan's T1 Owns also `.build/rev-scratch/keep.txt` -> kind `code`, why starts `owned by task`.
- `test_link_named_git_blocks`: a symlink `.build/rev-scratch/.git -> ../../src` (and in a second folder a symlink named `orchestrator.json`) -> kind `code`, why `not git-ignored; holds .git, .superlite or a run file`.
- `test_link_to_big_folder_not_walked`: a folder `big/` of 2100 files outside the scratch folder and a symlink `.build/rev-scratch/big -> ../../big` -> passes (the link is not walked); 2001 plain files inside the scratch folder -> why `not git-ignored; more than 2000 entries`.
- `test_rm_keeps_link_targets`: after the guard passes, run `rm -rf .build/rev-scratch` for real -> `src/a.py` keeps its text, `sys.executable` still exists, `git status --porcelain` is empty.
- `test_single_hard_linked_file_still_blocks`: `rm stray_h.py` where `stray_h.py` is a hard link of `src/a.py` -> kind `code`.
Pins to flip: tests/scripts/test_guard_rm_dir_421.py `test_rm_r_folder_blocks_on_any_doubt` (`tmp/links` and `tmp/hard` now pass; the `.git`, `.superlite`, run-file and 2001-entry cases still block; rename it `test_rm_r_folder_blocks_on_names_and_size` and add a `test_rm_r_folder_with_links_passes` for the two), tests/scripts/test_guard_false_blocks_554.py `test_untracked_not_ignored_folder_reasons` (`rm -r t1` and `rm -r t2` now return None; the `src` assertion stays).
**Steps:** 1 write the tests and flip the pins, 2 run: FAIL, 3 implement, 4 run the three test files plus tests/scripts/test_judge_housekeeping.py and `tests/scripts -k "guard and (rm or housekeep or tree)"`: PASS
**Notes:** in `_tree_why`, after the name check: `if e.is_symlink() or (not e.is_dir(follow_symlinks=False) and e.stat(follow_symlinks=False).st_nlink != 1): continue` (a hard-linked folder does not exist; keep `follow_symlinks=False` everywhere), then the folder/plain-file branches as today, with the old hard-link branch removed. Update the `_tree_why` and `_tree_ok` comments ("a link below is removed, never followed"). docs/hooks.md: replace "unless the folder holds only untracked, unowned single-link files" with "unless git tracks nothing in it and no task owns it or a path below it (a symlink or hard link below is removed, never followed; a nested `.git` or `.superlite`, a run file or more than 2000 entries still block)". docs/tools.md: in the clause "(a symlink, a hard link, a nested `.git` or `.superlite`, or more than 2000 entries still block)" drop "a symlink, a hard link, " and add "; links below are removed, never followed, #1458". Grep docs/ and hooks/ for other "single-link" or "symlink, a hard link" wording of this rule and name each in the report.

## Reviewer rules

### T2 reviewer scratch rule · Complexity 1 (O-1) · Est. context 30k
**Owns:** agents/package-reviewer.md, tests/scripts/test_reviewer_scratch_1458.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 30 LOC, fast tests)
**Covers:** Design
**Consumes:** none
**Produces:** none (agent rule text and its pin)
**Review Focus:** text against code: the scratch place matches commit_task's `.superlite/` exclude and `sl worktree scratch -- COMMAND`; the line contradicts no other rule of the file (Experiments, Mutation checks, the `git add` ban)
**Test code (tests):** tests/scripts/test_reviewer_scratch_1458.py reads agents/package-reviewer.md:
- `test_scratch_rule_text`: exactly one line equals the Design section's `- Scratch:` line, byte for byte.
- `test_scratch_rule_after_red_runs`: that line's index is the `- A \`Red runs (task reports):\`` line's index + 1.
- `test_scratch_rule_names_place_and_check`: the line contains `.superlite/scratch/<NAME>/`, `worktree scratch -- COMMAND`, `before you report`, `git status --porcelain --untracked-files=all` and `shared tree: left <path>`; no line of the file contains `rev-scratch`.
**Steps:** 1 write the tests, 2 run: FAIL, 3 edit, 4 run the test file plus tests/scripts -k "reviewer or agents or docs or fleet_roles": PASS
**Notes:** insert the line after the Red runs line with one exact-match Edit; keep every other line byte-identical.

## Review Focus

- guard (security): the loosened check still refuses a tracked or owned path below, a run or git name, more than 2000 entries; rm never follows the accepted links (proved by a real rm).
- reviewer rule (text): place, removal and the report check named; no conflict with pinned lines.
**Probe entry:** none (the guard cases are the named tests; the agent rule is text)

## Self-review

Every Design item maps to T1 (guard, docs) or T2 (reviewer rule); no placeholders; T1 and T2 share no file and no edge.
