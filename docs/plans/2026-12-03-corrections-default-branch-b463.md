# B463: sl corrections leaves the default branch of a checkout with a remote uncommitted (#1468)

**Goal:** `sl corrections add` and `rm` never commit onto the default branch of a checkout with a remote: the file is written, stays uncommitted, and the printed line says so and names the next step. Every other case keeps today's commit.
**Architecture:** corrections.py: `_default_branch(root)` names the checked-out branch when it is that default branch; `_commit` returns the not-committed text for it before `git add`. The default branch comes from the existing `finish._default_ref` through corrections' own `_git`. docs/tools.md gets one new row.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-03-corrections-default-branch-b463.md (this file, section Design; issue #1468).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/corrections.py, docs/tools.md, tests/scripts/test_corrections_default_branch_1468.py. Never edit finish.py, worktree.py, commit_task.py, guard_judge.py, findings.py, fixing.md, fleet*.py, orchestrator.py or compact_text.py.
- docs/tools.md is append-only: add one new line; never reorder, rewrite or delete an existing line (the existing `corrections` row stays byte-identical).
- These tests stay green unchanged: tests/scripts/test_corrections.py, test_trailers_other_commits_1218.py, test_docs_budget_corrections.py, test_session_start_corrections.py, test_brief_corrections.py, test_prime_corrections.py.
- `uv run ruff check` and `uv run ty check` stay clean; new code carries the file's `# O(...)` comments.
- Attribution in code comments, docs and commits: none by name (a ruling is main's or the lead's).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b463-corrections-default-branch/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today `_commit` runs `git add` and `git commit` on whatever branch is checked out. On a default branch that takes changes only through a pull request that commit cannot be pushed and breaks the next `git pull --ff-only`.

Main's ruling for #1468: on the default branch of a checkout with a remote the change is left uncommitted and the tool says so.

- `_default_branch(root: Path) -> str | None`: the name of the checked-out branch when the checkout has at least one remote (`git remote` prints a line) and that branch is the repository's default branch; else None. A detached HEAD is None. The default branch is the ref `finish._default_ref` returns (origin/HEAD when it resolves, else origin/main, main, master) without its `origin/` prefix; None from it is None. All git calls go through corrections' `_git` (which drops GIT_DIR, GIT_INDEX_FILE, GIT_WORK_TREE).
- `_commit`: right after the work-tree check, `branch = _default_branch(root)`; when it is not None, return without `git add`:
  `; not committed: {branch} is the default branch of a checkout with a remote; next: commit docs/superlite/corrections.md on a branch and open a pull request` (the path from `FILE`).
- Exit code stays 0: the line is recorded. No network call.
- A feature branch, a linked worktree on a feature branch, a detached HEAD, a repository without a remote and a folder outside git behave as today.

Ruling: the default branch is found by the existing `finish._default_ref` (origin/HEAD, then origin/main, main, master), not by a new lookup or a network call, so a remote not named origin counts through its local main or master (lead's ruling).
Ruling: an unborn branch of an empty clone (no commit, no remote ref) keeps today's commit, since no pull request can open against an empty repository (lead's ruling).
Ruling: whether the remote really protects its default branch is not looked up (network); main's ruling covers every default branch with a remote (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  CLI["corrections add, rm"] --> W["_write: docs/superlite/corrections.md"]
  W --> C["_commit"]
  C --> D["_default_branch"]
  D --> F["finish._default_ref"]
  D -->|"branch name"| N["not committed, next: branch and pull request"]
  D -->|"None"| G["git add, git commit"]
```

## File structure

- skills/subagent-driven-development/scripts/corrections.py: `_default_branch`, `_commit` (T1).
- docs/tools.md: one new row (T1).
- tests/scripts/test_corrections_default_branch_1468.py: new tests (T1).

## Task graph

```mermaid
flowchart LR
  T1[default branch stays uncommitted]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 default branch stays uncommitted :t1, 0, 405s
```

critical path: T1 (6.7 min) · peak width 1 · predicted build 6.7 min · predicted total ≈ 22.0 min

## Corrections

### T1 default branch stays uncommitted · Complexity 2 (O-1) · Est. context 28k
**Owns:** skills/subagent-driven-development/scripts/corrections.py, docs/tools.md, tests/scripts/test_corrections_default_branch_1468.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 150 LOC, fast tests)
**Covers:** Design
**Consumes:** finish._default_ref(g: Callable[..., tuple[int, str, str]], top: str | Path) -> str | None (existing) · corrections._git(root: Path, *args: str) -> subprocess.CompletedProcess[str] (existing)
**Produces:** corrections._default_branch(root: Path) -> str | None
  e.g. `_default_branch(clone on main with origin/HEAD -> origin/main)` -> `"main"`; the same clone on `feat`, detached, or with no remote -> `None`
**Review Focus:** state (which checkouts get a commit; nothing staged on the default branch) and file (the line is always written): every test below
**Test code (contracts):** tests/scripts/test_corrections_default_branch_1468.py on real git repositories in tmp_path; `git` and `genv` helpers as tests/scripts/test_corrections.py has them. Helper `clone(tmp_path, branch="main")`: a bare `origin.git` (`git init -q --bare -b <branch>`), a work repository (`git init -q -b <branch>`, user.email, user.name, commit.gpgsign false, one committed file), `git remote add origin <bare>`, `git push -q -u origin <branch>`, `git remote set-head origin <branch>`; every step asserts returncode 0. `NEXT(b)` = `f"; not committed: {b} is the default branch of a checkout with a remote; next: commit docs/superlite/corrections.md on a branch and open a pull request"`.
- `test_add_on_the_default_branch_commits_nothing`: `add(r, "Use uv")` -> code 0, msg startswith `corrections: added (1 line, ` and endswith `NEXT("main")`; `git rev-parse HEAD` unchanged; `lines(r) == ["Use uv"]`; `git status --porcelain -uall` == `?? docs/superlite/corrections.md`; `git diff --cached --name-only` is empty.
- `test_rm_on_the_default_branch_commits_nothing`: on `feat` add two lines (committed), back on main `git merge -q --ff-only feat`; `remove(r, 1)` -> code 0, msg startswith `corrections: removed line 1 (1 left, ` and endswith `NEXT("main")`; HEAD unchanged; `lines(r)` is the second line; status `" M docs/superlite/corrections.md"` (raw, not stripped).
- `test_second_add_on_the_default_branch_keeps_both_lines`: two adds on main -> HEAD unchanged, both lines, both messages end with `NEXT("main")`.
- `test_feature_branch_still_commits`: `git checkout -q -b feat origin/main` (it tracks origin/main) -> add: `"not committed" not in msg`, HEAD subject `corrections: Use uv`, status empty; remove: HEAD subject `corrections: remove Use uv`, status empty; `git rev-parse main` unchanged.
- `test_without_a_remote_the_default_branch_still_commits`: `git remote remove origin`, add on main -> HEAD subject `corrections: Use uv`, `"not committed" not in msg`.
- `test_origin_head_names_the_default_branch`: `clone(tmp_path, "trunk")`: add on trunk -> endswith `NEXT("trunk")`, HEAD unchanged; then `git checkout -q -b main` with a second rule -> committed (HEAD subject `corrections: <second rule>`).
- `test_without_origin_head_main_counts`: a work repository on main with one commit and `git remote add origin <path never fetched>` -> endswith `NEXT("main")`, HEAD unchanged.
- `test_detached_head_still_commits`: `git checkout -q --detach`, add -> `"not committed" not in msg`, HEAD subject `corrections: Use uv`, `git rev-parse main` unchanged.
- `test_linked_worktree_on_a_branch_still_commits`: `git worktree add -q -b feat <tmp>/wt`; add in wt -> HEAD of wt has subject `corrections: Use uv`; main's HEAD unchanged.
- `test_git_dir_in_the_environment_is_ignored`: GIT_DIR set (monkeypatch) to the `.git` of another repository without a remote; add on main of the clone -> endswith `NEXT("main")`; HEAD unchanged.
- `test_default_branch_names_the_branch`: `_default_branch` -> `"main"` on main, None on feat, None detached, None in a plain folder outside git.
- `test_cli_says_what_to_do`: `corrections.py add "Use uv" --root <clone>` from another cwd -> exit 0, stdout (stripped) endswith `NEXT("main")`, stderr empty.
- `test_docs_1468`: docs/tools.md has exactly one line that starts with `` | `corrections` default branch (#1468) | `` and it names `uncommitted` and `pull request`.
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement, 4 run the new file plus the files the Global constraints list: PASS, 5 `uv run ruff check` and `uv run ty check`: clean
**Notes:** `_default_branch` builds a small `g(top, *args) -> tuple[int, str, str]` over `_git` (returncode, stripped stdout, stripped stderr) and passes it to `finish._default_ref`; `import finish` is lazy inside the function (as `import autocommit` in `_commit`). Order: `git remote` first, then `git symbolic-ref --short -q HEAD`, then `_default_ref`. `_default_branch` outside git: `git remote` fails, so stdout is empty and it returns None. Module docstring: the sentence `Inside a git work tree a change is committed alone (`git commit -- <file>`).` gains: on the default branch of a checkout with a remote it stays uncommitted and the printed line names the next step (#1468). Update `_commit`'s docstring and its process-count comment. docs/tools.md: insert one line directly after the existing `corrections` row: `` | `corrections` default branch (#1468) | On the default branch (`origin/HEAD`, else `origin/main`, `main`, `master`) of a checkout with a remote, `add` and `rm` write the file, leave it uncommitted and unstaged, and print `; not committed: <branch> is the default branch of a checkout with a remote; next: commit docs/superlite/corrections.md on a branch and open a pull request` (exit 0); a worktree made from the remote reads the line once that pull request is merged. A feature branch, a detached HEAD and a repository without a remote are committed as before. | ``

## Review Focus

- corrections (CLI): state: the default branch of a checkout with a remote never moves and nothing is staged; every other checkout commits as before; file: the line is written in every case.
**Probe entry:** none (the cases are the named tests above; `run=` would write into the project's corrections file)

## Self-review

Every Design bullet maps to T1; no placeholders; one task, so no shared files; the guard tests are named in the Global constraints.
