# B357: one `sl mutate` command for reviewer mutation trees (#1178)

**Goal:** a package-reviewer's mutation check makes and removes its throwaway tree with one `sl` command each (`sl mutate start <sha> --name NAME [--copy PATH ...]`, `sl mutate end NAME`), and `run_tests` run from inside such a tree runs in that tree instead of nesting a worker tree under it.
**Architecture:** new script `skills/subagent-driven-development/scripts/mutate.py` (an `sl` tool by file name) owns the tree layout `<project>/.superlite/mutate/NAME`, its detection `tree_of(path)`, `start` (git worktree add, copies, the project's test-cmd.json) and `end` (nested worktrees, untracked build output, retries, prune). `run_tests.main` asks `mutate.tree_of(cwd)` before it resolves any default: in a mutation tree it points every state write at the tree's own `.superlite/`, reads the project's test command, and never makes a worker or task tree. `agents/package-reviewer.md`'s `Mutation checks:` rule names the two commands.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`; Markdown agent prompt and docs.
**Spec:** issue #1178 (Expected: one `sl` command makes a mutation tree of a given commit with the needed test files copied in; runs inside it reuse that tree instead of nesting another; the same command removes it cleanly, including build output and a prune).
**Detail:** contracts
**Wave0:** none
**Coverage:** off (one issue whose Expected section fixes the scope; the rulings below settle the rest)

## Global constraints

- Evidence (lead, read on f3db29e9): `run_tests.project_root` (run_tests.py:398) stops at the first folder holding `.git`, so from a mutation tree it returns None and `testcmd._config_source` (testcmd.py:180) falls back to the main checkout's test-cmd.json, not the project's. Fleet workers carry `SUPERLITE_STATE_DIR` = the lead's `.superlite` (fleet.py:294), so `state.default_dir()` (state.py:368) sends summary, log, ledger and incidents of a mutation run into the run's state. `worker_tree_name` (run_tests.py:3157) prefers `SUPERLITE_FLEET_WORKER` over `--worker`, and `trees.prepare` makes `<cwd>/.superlite/trees/worker-Wn` (run_tests.py:2906-2925): the nested worktree of #1178. `trees.drop` (trees.py:445) is the removal model: `git worktree remove --force`, else `shutil.rmtree`, then `git worktree prune`.
- Every new or changed code line in a `skills/**/scripts/*.py` file ends with its `# O(...)` complexity comment like its neighbours; a new script starts with a docstring (usage, exit codes) and a `# Complexity notation:` block, as `hold.py` does.
- Files this batch may touch: agents/package-reviewer.md, skills/subagent-driven-development/scripts/mutate.py, skills/subagent-driven-development/scripts/run_tests.py, plus the test and docs files each task owns below. An existing test that breaks and is not in your Owns: name it in the report, do not edit it.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b357-sl-mutate-tree-command/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: the tree stays at `<project>/.superlite/mutate/NAME` (B318's place: `.superlite/` is excluded and never staged); the project is the git toplevel of the cwd, or, from inside a mutation tree, the folder three levels above the tree (lead's ruling) - cost if wrong: a monorepo whose `.superlite/` sits below the toplevel gets its trees at the toplevel.
Ruling: a mutation run's state (summary, log, ledger, incidents, setup marker, telemetry) lives in the tree's own `.superlite/` and goes with the tree: a deliberate red run must open no incident, write no ledger line and close no stale failure in the run (lead's ruling) - cost if wrong: the reviewer reads its summary path from the printed `summary:` line before `mutate end`.
Ruling: the test command comes from the tree's `.superlite/test-cmd.json`; `mutate start` copies the project's there, and run_tests copies it when a hand-made tree lacks it; `test-cmd.seeded` is never copied (lead's ruling) - cost if wrong: none known.
Ruling: `mutate start` replaces an existing tree of the same NAME (a crashed earlier check) instead of refusing; `mutate end` of a missing tree prunes and exits 0 (lead's ruling) - cost if wrong: a reviewer reusing a NAME loses its earlier mutation, which it never needs.
Ruling: `mutate end` retries `shutil.rmtree` up to 5 times, 0.5 s apart, while the folder still exists: a language server indexing the tree writes `.build` while it is removed (#1178 point 2) (lead's ruling) - cost if wrong: at most 2.5 s per end.
Ruling: [scope] no warm build for a fresh mutation tree (#1178 reports 700 to 770 s cold Swift builds): the Expected section does not ask for it, and copying a `.build` with absolute paths is unproven; it stays a follow-up (lead's ruling).
LAYERS: unit, headless, evals

## Main diagram

```mermaid
flowchart LR
  PR["package-reviewer: Mutation checks rule"] --> MS["sl mutate start sha --name NAME --copy PATHS"]
  MS --> T[".superlite/mutate/NAME: git worktree + copies + test-cmd.json"]
  PR --> RT["cd tree; sl run_tests --fast PATHS"]
  RT --> TO["mutate.tree_of(cwd)"]
  TO --> IN["run in place: no worker tree, state in tree .superlite"]
  PR --> ME["sl mutate end NAME"]
  ME --> RM["remove nested worktrees, rmtree with retries, git worktree prune"]
```

## File structure

- skills/subagent-driven-development/scripts/mutate.py: `tree_of`, `start`, `end`, CLI (T1).
- tests/scripts/test_mutate_1178.py: mutate.py tests (T1).
- skills/subagent-driven-development/scripts/run_tests.py: mutation-tree mode in `main` (T2).
- tests/scripts/test_run_tests_mutate_1178.py: run_tests mutation-tree tests (T2).
- agents/package-reviewer.md: `Mutation checks:` rule names `sl mutate` (T3).
- tests/scripts/test_docs_reviewer_mutation_1097.py: its `MUTATION` constant follows the new rule (T3).
- docs/tools.md, tests/scripts/test_docs_mutate_1178.py: the `mutate` and run_tests mutation-tree rows and their test (T3).

## Task graph

```mermaid
flowchart LR
  T1[sl mutate start and end]
  T2[run_tests runs in a mutation tree]
  T3[reviewer rule and docs name sl mutate]
  %% taskgraph
  T1 --> T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 sl mutate start and end :t1, 0, 269s
  T2 run_tests runs in a mutation tree :t2, 269, 235s
  section lane 2
  T3 reviewer rule and docs name sl mutate :t3, 0, 175s
```

critical path: T1 → T2 (8.4 min) · peak width 2 · predicted build 8.4 min · predicted total ≈ 14.9 min

## mutate tool

**Probe entry:** none (every call runs git worktree commands in a real checkout; the cases are the named tests below)

### T1 sl mutate start and end · Complexity 4 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/mutate.py, tests/scripts/test_mutate_1178.py
**Components:** 1
**LOC owned:** 330
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** mutate.tree_of(path) -> tuple | None
e.g. tree_of("/p/.superlite/mutate/rev-T1/src") -> (Path("/p"), Path("/p/.superlite/mutate/rev-T1")) when /p/.superlite/mutate/rev-T1/.git exists
e.g. tree_of("/p/src") -> None (the first folder up holding .git is /p)
e.g. tree_of("/p/.superlite/mutate/rev-T1/.superlite/trees/worker-W3") -> None (first .git folder's parent is `trees`)
**Produces:** mutate.start(root, sha, name, copies) -> Path
**Produces:** mutate.end(root, name) -> bool
**Review Focus:** protocol (argv, exit codes), file (nested worktrees, a folder refilled while removed), state (an existing tree of the same NAME)
**Test code (verbatim):** contracts; each test builds a temp git repo `X` (`git init`, user.name/email set, commit 1 holds `src/a.py` = `x = 1\n`, commit 2 sets it to `x = 2\n`) and runs `python <scripts>/mutate.py ...` as a subprocess with cwd `X` unless stated:
- `test_tree_of`: the three e.g. lines above on real folders (resolved paths).
- `test_start_makes_tree_at_sha_with_copies`: untracked `tests/test_new.py` in X; `start <commit1> --name rev-T1 --copy tests/test_new.py` exits 0; `X/.superlite/mutate/rev-T1/src/a.py` reads `x = 1\n`; the tree holds `tests/test_new.py` with X's text; stdout holds `mutate: tree .superlite/mutate/rev-T1 at <first 12 of commit1>, copied 1 path(s)`, a line `tree: <abs tree>`, a line starting `run: cd <abs tree> && ` and ending ` run_tests --fast PATHS`, and a line `end: <abs sl> mutate end rev-T1` (`<abs sl>` = mutate.py's folder / `sl`); `git -C X status --porcelain` prints nothing but `?? tests/test_new.py`.
- `test_start_copies_project_test_cmd`: `X/.superlite/test-cmd.json` = `{"language": "python"}` and `X/.superlite/test-cmd.seeded` exist; after start the tree's `.superlite/test-cmd.json` has the same bytes and the tree has no `.superlite/test-cmd.seeded`.
- `test_start_refuses_bad_input_before_any_tree`: `--name a/b` exits 2 with stderr `mutate: NAME must be 1 to 64 of [A-Za-z0-9_-], got a/b`; sha `deadbeef` exits 2 with stderr `mutate: unknown commit deadbeef`; `--copy nope.py` exits 2 with stderr `mutate: --copy nope.py: not found`; `--copy ../outside.txt` (an existing file beside X) exits 2 with stderr `mutate: --copy ../outside.txt: outside the project`; after all four `X/.superlite/mutate` does not exist.
- `test_start_replaces_existing_tree`: start at commit 1, then start at commit 2 with the same NAME: exit 0, stdout holds `mutate: replaced the old tree .superlite/mutate/rev-T1`, the tree's `src/a.py` reads `x = 2\n`, `git worktree list --porcelain` names the tree once.
- `test_end_removes_tree_with_build_output`: after start, write `<tree>/.build/index/x.o`; `end rev-T1` exits 0 with stdout `mutate: removed .superlite/mutate/rev-T1`; the tree folder and `X/.superlite/mutate` are gone; `git worktree list --porcelain` names only X.
- `test_end_removes_nested_worktree`: after start, `git -C <tree> worktree add --detach <tree>/.superlite/trees/worker-W3 HEAD`; `end rev-T1` exits 0; `git worktree list --porcelain` names only X.
- `test_end_from_inside_tree`: cwd `<tree>/src`: `end rev-T1` exits 0 and the tree is gone.
- `test_end_missing_tree`: `end never` exits 0 with stdout `mutate: no tree .superlite/mutate/never`.
- `test_end_retries_rmtree`: in-process: after start, monkeypatch `mutate.shutil.rmtree` so its first call raises `OSError(66, "Directory not empty")` and later calls run the real one, and `mutate.time.sleep` to a no-op; `mutate.end(X, "rev-T1")` returns True and the tree is gone.
- `test_end_reports_leftover`: in-process: monkeypatch `mutate.shutil.rmtree` to always raise `OSError(66, "Directory not empty")`, `mutate.time.sleep` to a no-op and `mutate._git` so a `worktree remove` call raises `RuntimeError` (other git calls run the real helper); `mutate.main(["end", "rev-T1"])` with cwd X returns 1 and stderr starts `mutate: .superlite/mutate/rev-T1 not removed: `.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** CLI: `start <sha> --name NAME [--copy PATH ...]` (`--copy` repeatable, each takes one path) and `end NAME`, argparse subcommands, `main(argv=None)`, exit 0 done, 1 git failed or a tree not removed, 2 refused (bad NAME, unknown commit, a copy missing, outside the project or under `<root>/.superlite/`); messages on stderr for 1 and 2. Every git call goes through one helper `_git(root, *args) -> str` (stdout; `RuntimeError` holding stderr's last line on a non-zero exit). Root: `tree_of(cwd)[0]` when the cwd is in a mutation tree, else `git rev-parse --show-toplevel` of the cwd (none: exit 2 `mutate: not in a git checkout`); both commands `os.chdir(root)` first, so `end` never stands in the folder it removes. NAME regex `[A-Za-z0-9_-]{1,64}` (run_tests' `WORKER_NAME`). A relative `--copy` resolves against the root; a directory copies whole (`shutil.copytree(..., dirs_exist_ok=True)`), a file with `shutil.copy2`, each to the same relative path in the tree. `start` validates everything first, then: replace an existing tree (the `end` steps), make sure `.superlite/` is in the repo's `info/exclude` (`commit_task.setup_exclude()` after the chdir), `git worktree add --detach --force <tree> <sha>`, copies, then the project's `.superlite/test-cmd.json` when it is a file. `end`: every `git worktree list --porcelain` path equal to or under the tree, deepest first, gets `git worktree remove --force` (errors ignored); then while the tree exists, up to 5 tries 0.5 s apart, `shutil.rmtree` (an `onerror` that makes the entry writable and retries it once); then `git worktree prune` (errors ignored); then `rmdir` of `<root>/.superlite/mutate` when empty. True when the tree is gone and no registered worktree lies at or under it.

## run_tests in a mutation tree

**Probe entry:** none (a mode of `sl run_tests`; the cases are the named tests below)

### T2 run_tests runs in a mutation tree · Complexity 4 · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_mutate_1178.py
**Components:** 1
**LOC owned:** 220
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Consumes:** mutate.tree_of(path) -> tuple | None (T1)
**Review Focus:** state (state writes leaving the tree, a fleet worker's env), protocol (`--task`, `--worker`, bare `--wait`)
**Test code (verbatim):** contracts; copy the fixture of `tests/scripts/test_isolated_review_builds_479.py` (`repo`, `go`: a git project with `.superlite/test-cmd.json` `"isolate": true` and a shell test command, run_tests as a subprocess), then make the tree with plain `git worktree add --detach <X>/.superlite/mutate/rev-T1 HEAD` (no `.superlite/` inside it) and run from its root with env `SUPERLITE_FLEET_WORKER=W3`, `SUPERLITE_FLEET_AGENT=sl:x-W3`, `SUPERLITE_FLEET_ROLE=package-reviewer`, `SUPERLITE_STATE_DIR=<X>/.superlite`:
- `test_mutate_tree_runs_in_place`: `run_tests --fast <test file> --worker rev-T1` exits with the test command's result (0 for a passing command); neither `<tree>/.superlite/trees` nor `<X>/.superlite/trees` exists; `git -C X worktree list --porcelain` names only X and the tree; stderr holds `run_tests: mutation tree .superlite/mutate/rev-T1: runs in place, no worker tree; state in .superlite/mutate/rev-T1/.superlite`.
- `test_mutate_tree_reads_project_test_cmd`: X's test-cmd.json names a command that writes `ran` to a file in its cwd; after the run that file exists in the tree (not in X) and `<tree>/.superlite/test-cmd.json` has the bytes of X's.
- `test_mutate_red_run_keeps_project_state`: the test command exits 1 (a failing test): run_tests exits 1; the printed `summary:` path lies under `<tree>/.superlite/`; the bytes of `<X>/.superlite/incidents.jsonl` and of every `<X>/.superlite/*ledger*` file are the same before and after (absent stays absent).
- `test_mutate_tree_refuses_task`: `run_tests --fast <test file> --task T1` from the tree exits 2 with stderr `run_tests: a mutation tree runs in place: drop --task T1`.
- `test_mutate_tree_from_subfolder`: the same run from `<tree>/src` with the test path given relative to that folder runs in the tree and exits 0.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** In `main`, right after `parse_args` and before the `state.default_dir()` defaults: `mt = mutate.tree_of(Path.cwd())` (import the sibling module like the others); when set: make `<tree>/.superlite/`, copy the project's `.superlite/test-cmd.json` there when the tree has none (never `test-cmd.seeded`), set `os.environ["SUPERLITE_STATE_DIR"]` to the tree's `.superlite` for this process and its children (so `state.default_dir()`, the setup marker and telemetry follow; explicit `--summary`, `--log`, `--ledger` still win), keep `a.mutate = mt`, and print the stderr line above once. `project_root` then finds the tree (it now holds `.superlite/`) and `to_root` moves a subfolder run there. `--task` exits 2 as above (before any tree work). The worker key and `free_disk`'s keep set never use `worker_tree_name` in a mutation tree (`--worker` and the fleet id are ignored), so no `trees.prepare` runs. A not-python stack still builds in the tree: `with_derived_data(command, <tree>)` and `link_node_modules(<project>, <tree>, spec)` as a task tree gets them. A `--full` run there skips `stamp_hit` and `stamp_unit`. A bare `--wait` from the tree finds the pointer a `--background` run wrote in the tree's `.superlite/`. Add one module docstring note for #1178.

## Reviewer rule and docs

**Probe entry:** none (Markdown and docs only)

### T3 reviewer rule and docs name sl mutate · Complexity 1 · Est. context 25k
**Owns:** agents/package-reviewer.md, tests/scripts/test_docs_reviewer_mutation_1097.py, docs/tools.md, tests/scripts/test_docs_mutate_1178.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Review Focus:** none (exact text)
**Test code (verbatim):** contracts:
- In agents/package-reviewer.md replace the whole line starting `- Mutation checks:` with this one line (M), keeping its place directly after the `- Experiments:` line:
  `- Mutation checks: never break, revert or take out code in the shared tree to watch a test fail (a red-run proof, a fix's test run against the code before the fix): other tasks' `commit_task` calls and the coordinator's full run read those files while you work, and `commit_task` holds every changed file of your `Files in scope:` line until you report. Make a throwaway tree of the reviewed checkpoint with one command from `Root:`: `<abs sl> mutate start <sha> --name NAME --copy PATH` (NAME as for `--worker`; `<sha>` the newest one under your brief's `Commits:`, or its `Reviewed version:`; one `--copy` per test file the checkpoint lacks). It makes `.superlite/mutate/NAME` (never staged, never in `git status`) and prints its `tree:` path. Break the code there, `cd` into it and run `<abs sl> run_tests --fast PATHS` to see the failure: run_tests runs in that tree itself and makes no worker tree. Then `cd` back to `Root:` and run `<abs sl> mutate end NAME`: it removes the tree with its build output and prunes git's worktree list. Never hand-run `git worktree add` or `remove` for it. The shared tree only ever holds your fix and its test.`
- In tests/scripts/test_docs_reviewer_mutation_1097.py set `MUTATION` to exactly line M (Python string, double quotes) and change the module docstring's `throwaway worktree` to `throwaway tree made by sl mutate`; the two tests stay as they are.
- In docs/tools.md insert two rows directly after the row starting `| \`trees\` |`, in this order:
  `| \`mutate\` (#1178) | \`mutate start <sha> --name NAME [--copy PATH ...]\` makes the throwaway mutation tree \`.superlite/mutate/NAME\` of a commit (\`git worktree add --detach\`; \`.superlite/\` excluded), copies each PATH from the working tree and the project's \`.superlite/test-cmd.json\` into it, and prints \`tree:\`, \`run:\` and \`end:\` lines; a tree of the same NAME is replaced. \`mutate end NAME\` (from the project or inside the tree) removes it with every worktree nested in it and its untracked build output, retrying while a language server writes there, then runs \`git worktree prune\`; exit 1 names what stayed. Exit 2: a bad NAME, an unknown commit, a PATH missing or outside the project. A package-reviewer's mutation checks use it (agents/package-reviewer.md). |`
  `| \`run_tests\` mutation tree (#1178) | Run from inside \`.superlite/mutate/NAME\`, run_tests runs in that tree: no worker or task tree (\`--worker\` and a fleet worker's id are ignored; \`--task\` exits 2), the test command from the tree's \`.superlite/test-cmd.json\` (copied from the project's when missing), and every state write (summary, log, ledger, incidents, setup marker) in the tree's own \`.superlite/\`, so a deliberate red run opens no incident in the run; a full run there is never answered from a stamp and stamps nothing. |`
- New tests/scripts/test_docs_mutate_1178.py (shape of tests/scripts/test_docs_tools_1145.py): `test_mutate_rows_follow_trees`: exactly one line starts with `| \`mutate\` (#1178) |`, the line before it starts with `| \`trees\` |`, the line after it starts with `| \`run_tests\` mutation tree (#1178) |`, and each of the two rows ends with ` |` and holds ` | ` exactly once. `test_mutate_row_names_both_commands`: the mutate row holds `mutate start <sha> --name NAME [--copy PATH ...]` and `mutate end NAME`; `test_reviewer_rule_names_sl_mutate`: agents/package-reviewer.md holds `<abs sl> mutate start <sha> --name NAME --copy PATH` and `<abs sl> mutate end NAME` and no line holds `git worktree add --detach .superlite/mutate`.
**Steps:** 1 edit the three files and write the new test, 2 run `run_tests --fast tests/scripts/test_docs_reviewer_mutation_1097.py tests/scripts/test_docs_mutate_1178.py --task T3`: PASS
**Notes:** the rows hold no other `|` than their two cell separators and the outer ones; `\`` above stands for a plain backtick in the file.

## Review Focus

- mutate tool (CLI, file I/O): protocol (argv, exit codes 0/1/2, stdout lines), file (nested worktrees, a folder a language server refills, paths outside the project), state (a tree of the same NAME, a missing tree).
- run_tests mutation mode (state): no state write leaves the tree under a fleet worker's env; no worker tree; a subfolder cwd; `--task` refused.
