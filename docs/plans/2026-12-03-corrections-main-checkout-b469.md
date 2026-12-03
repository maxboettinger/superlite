# B469: runs in a linked worktree read the main checkout's uncommitted corrections, and the sync allows them (#1479)

**Goal:** A correction left uncommitted in the main checkout (since #1468 on the default branch) reaches every run in a linked worktree of that repository (briefs, primes, review packet, session start), and an uncommitted `docs/superlite/corrections.md` alone no longer stops `sl backlog plan`'s main checkout sync.
**Architecture:** corrections.py gains `main_checkout(root)` (file reads only: the root's `.git` file names `<main>/.git/worktrees/<name>`) and `section(root)` appends the main checkout's lines the root's own file lacks; every Python reader (build_prime, fleet_io, findings, pt_review) already goes through `section`. hooks/session-start does the same merge with builtins only. backlog_run.sync_main fast-forwards when the only dirty tracked file is the corrections file, and when git still refuses because an incoming commit changes that file it names the cause and the one command that settles it.
**Tech stack:** Python 3 stdlib, bash (builtins only in the hook), pytest via `sl run_tests`.
**Spec:** docs/plans/2026-12-03-corrections-main-checkout-b469.md (this file, section Design; issue #1479).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: hooks/session-start, skills/subagent-driven-development/scripts/backlog_run.py, skills/subagent-driven-development/scripts/corrections.py, tests/scripts/test_corrections_main_checkout_1479.py, plus two new test files no other batch holds: tests/scripts/test_session_start_main_checkout_1479.py, tests/scripts/test_backlog_sync_corrections_1479.py. Never edit build_prime.py, fleet_io.py, findings.py, pt_review.py, finish.py, commit_task.py, guard_judge.py, fleet*.py, orchestrator.py, compact_text.py, docs/tools.md, docs/fleet.md or agents/*.md.
- These tests stay green unchanged: tests/scripts/test_corrections.py, test_corrections_default_branch_1468.py, test_session_start_corrections.py, test_session_start_noforks_941.py, test_session_start_gone_cwd_1304.py, test_session_start.py, test_brief_corrections.py, test_prime_corrections.py, test_docs_budget_corrections.py, test_backlog_sync_590.py.
- hooks/session-start stays fork-free on a normal start (#941): builtins only, no `$(...)`, no external command; LF line endings; `printf`, never a heredoc.
- `uv run ruff check` and `uv run ty check` stay clean; new code carries the file's `# O(...)` comments.
- Attribution in code comments and commits: none by name (a ruling is main's or the lead's).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b469-corrections-main-checkout-read/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Since #1468 `sl corrections add` on the default branch of a checkout with a remote writes the line and leaves it uncommitted until its pull request merges. Readers read only their own root, so a run in a linked worktree (every batch lead and task tree) never sees it; and backlog's main checkout sync refuses any changed tracked file, so the dirty file stops the sync once it is tracked.

Main's rulings for #1479: readers merge the main checkout's lines; the sync is allowed when only that file is dirty, and when git still refuses because an incoming commit changes it, the sync line names the cause and the one command that settles it; the tool never discards the edit itself.

**Main checkout of a root** (`corrections.main_checkout(root: Path) -> Path | None`): `<root>/.git` is a regular file whose first line is `gitdir: <p>` (CR and surrounding whitespace stripped, trailing `/` stripped); `<p>` matches `<m>/.git/worktrees/<name>` with `<name>` holding no `/` and `<m>` not empty. `<m>` is resolved against root when relative. The result is `<m>` when `<m>/.git` is a directory and `<m>` is not root itself (compared resolved); else None. A `.git` directory, a submodule's `.git/modules/...` gitdir, a missing or unreadable `.git` give None. File reads only, no git process.

**Readers (Python):** `section(root)` = root's own lines (`lines(root)`, unchanged), then each line of `lines(main_checkout(root))` whose `_key` is not yet present, in the main checkout file's order. Each file keeps its own 2,048-byte cap (an oversize main checkout file adds nothing). `lines`, `add`, `rm` and `list` stay on the root's own file, so `add` in a worktree never copies the main checkout's lines and `rm N` numbering is unchanged.

**Reader (hook):** hooks/session-start builds its `Project corrections (binding, from the user; docs/superlite/corrections.md):` block from the launch folder's file, then appends the main checkout's `- ` lines not already in the block (compared case-insensitively with `shopt -s nocasematch`, the prior setting restored), found by the same `.git` file rule with builtins (`read`, parameter expansion, `[[ ]]`). The block appears when either file gives a line; the capture line follows as today. Skipped when `cwd_gone` is set.

**Sync** (`backlog_run.sync_main`): today any `git status --porcelain --untracked-files=no` output stops it. New: when `git diff --name-only --no-renames HEAD --` and `git diff --cached --name-only --no-renames` together list `docs/superlite/corrections.md` and nothing else, the sync goes on to `git merge --ff-only`. Then:
- merge succeeds: `sync: main checkout fast-forwarded {old}..{new} to origin/{d} ({behind} new); docs/superlite/corrections.md keeps its uncommitted lines`.
- merge fails and `git diff --quiet HEAD origin/{d} -- docs/superlite/corrections.md` exits 1 (the incoming commits change the file): every `- ` line of the working file is on origin (`git show origin/{d}:docs/superlite/corrections.md`, compared by `corrections._key`): `sync: main checkout is {behind} behind origin/{d}; not fast-forwarded: origin/{d} changes docs/superlite/corrections.md, whose uncommitted lines origin/{d} already holds; next: git -C {q} checkout HEAD -- docs/superlite/corrections.md; triage reads the local files`. Some lines missing on origin (k of them): `sync: main checkout is {behind} behind origin/{d}; not fast-forwarded: origin/{d} changes docs/superlite/corrections.md, which has {k} uncommitted line{s} origin/{d} lacks; next: git -C {q} merge --ff-only --autostash origin/{d} (keeps them; a conflict leaves both sides in the file); triage reads the local files`. `{q}` is `shlex.quote(str(root))`.
- merge fails otherwise: today's `git merge --ff-only origin/{d} failed (...)` line.
Any other dirty file keeps today's `has uncommitted changes` line. The tool itself never runs checkout, stash or autostash.

Ruling: the main checkout is found from the root's `.git` file (`<m>/.git/worktrees/<name>`) with file reads only, in Python and bash alike, so session-start stays fork-free (#941) and the readers spawn no git process; a separate git dir or a bare common dir finds no main checkout and reads only its own file (lead's ruling).
Ruling: the merge only adds: a line removed in the main checkout but still committed in the worktree's file stays until that removal merges; each file keeps its own 2,048-byte cap (lead's ruling).
Ruling: `list`, `add` and `rm` keep reading and writing only the root's own file; only the embedded section merges (lead's ruling).
Ruling: the settling command is `git checkout HEAD -- <file>` only when origin already holds every uncommitted line (nothing is lost), else `git merge --ff-only --autostash`, which keeps the lines and on a conflict leaves both sides in the file and the edit in git's stash (lead's ruling). (superseded)
Ruling: final review round 1: the settling command is `git checkout HEAD -- <file>` only when HEAD has the file, origin's file equals the working file byte for byte and the index is HEAD's or origin's; every other case names `git merge --ff-only --autostash`; the lines name no counts; an unmerged file keeps today's dirty line; the sync's own merge runs with `--no-autostash` (lead's ruling).
Ruling: a corrections file never committed (untracked) that an incoming commit adds keeps today's `git merge --ff-only ... failed (...)` line, which quotes git's error naming the file; main's ruling covers the tracked file (lead's ruling).
LAYERS: unit headless tui

## Main diagram

```mermaid
flowchart LR
  WT["root .git file"] --> MC["main_checkout"]
  MC --> SEC["section: own lines + main checkout's new lines"]
  SEC --> R["build_prime, fleet_io, findings, pt_review"]
  WT --> HK["session-start: same rule, builtins"]
  SY["sync_main"] --> D{"dirty: only corrections.md?"}
  D -->|yes| FF["git merge --ff-only"]
  FF -->|refused, incoming changes file| L["cause + one command"]
```

## File structure

- skills/subagent-driven-development/scripts/corrections.py: `main_checkout`, `section` merge (T1).
- tests/scripts/test_corrections_main_checkout_1479.py: T1's tests.
- hooks/session-start: the corrections block merges the main checkout's lines (T2).
- tests/scripts/test_session_start_main_checkout_1479.py: T2's tests.
- skills/subagent-driven-development/scripts/backlog_run.py: `sync_main` (T3).
- tests/scripts/test_backlog_sync_corrections_1479.py: T3's tests.

## Task graph

```mermaid
flowchart LR
  T1[python readers merge]
  T2[session-start merge]
  T3[sync allows corrections]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T3 sync allows corrections :t3, 0, 585s
  section lane 2
  T1 python readers merge :t1, 0, 582s
  section lane 3
  T2 session-start merge :t2, 0, 578s
```

critical path: T3 (9.7 min) · peak width 3 · predicted build 9.7 min · predicted total ≈ 28.9 min

## Corrections readers

### T1 python readers merge · Complexity 3 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/corrections.py, tests/scripts/test_corrections_main_checkout_1479.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 140 LOC, fast tests)
**Covers:** Design
**Consumes:** corrections.lines(root: Path) -> list[str] (existing) · corrections._key(text: str) -> str (existing)
**Produces:** corrections.main_checkout(root: Path) -> Path | None
  e.g. `main_checkout(<tmp>/wt)` where `<tmp>/wt/.git` holds `gitdir: <tmp>/main/.git/worktrees/wt` and `<tmp>/main/.git` is a directory -> `Path("<tmp>/main")`; `main_checkout(<tmp>/main)` -> `None`; `.git` holding `gitdir: <tmp>/main/.git/modules/sub` -> `None`
**Review Focus:** file (which file is read, its cap), state (the worktree's own file is never written by a read): every test below
**Test code (contracts):** tests/scripts/test_corrections_main_checkout_1479.py, real git repositories in tmp_path (`git init -q -b main`, user.email, user.name, commit.gpgsign false, one committed file; `git worktree add -q -b feat <tmp>/wt`); `HEADER` as corrections.HEADER; `put(dir, *lines)` writes `HEADER + "".join("- "+l+"\n")` to `<dir>/docs/superlite/corrections.md`.
- `test_main_checkout_of_a_linked_worktree`: real `git worktree add` -> `main_checkout(wt).resolve() == main.resolve()`; `main_checkout(main) is None`.
- `test_relative_gitdir`: a folder `wt2` whose `.git` file holds `gitdir: ../main/.git/worktrees/wt2\r\n` -> resolves to main.
- `test_not_a_worktree_gives_none`: plain folder without `.git`; `.git` holding `gitdir: <main>/.git/modules/sub`; `.git` holding `gitdir: <main>/.git/worktrees/a/b`; `.git` holding `nonsense`; gitdir naming a folder whose `.git` is missing -> all None.
- `test_section_adds_the_main_checkouts_uncommitted_line`: main file `["Use uv", "German UI"]` uncommitted, wt file `["Use uv"]` -> `section(wt) == "## Corrections (binding, from the user)\n\n- Use uv\n- German UI"`.
- `test_section_from_main_only`: wt has no corrections file, main has `["Use uv"]` -> `section(wt)` ends with `"- Use uv"`.
- `test_duplicates_by_key_are_dropped`: wt `["Use uv"]`, main `["use  UV", "Ship daily", "Ship daily"]` -> exactly the lines `Use uv`, `Ship daily`.
- `test_oversize_main_file_adds_nothing`: main file over 2,048 bytes -> `section(wt)` holds only wt's lines; wt without lines -> None.
- `test_main_checkout_itself_unchanged`: `section(main)` holds only main's lines while wt has another line.
- `test_lines_list_add_rm_stay_on_the_own_file`: main `["A"]`, wt `["B"]`: `lines(wt) == ["B"]`; `main(["list", "--root", str(wt)])` prints only `1. B`; `add(wt, "C")` -> wt file lines `["B", "C"]`, main's file bytes unchanged.
- `test_prime_and_brief_see_the_main_line`: `build_prime.corrections_section(wt)` contains `- A` from main's file (Python reader path, unchanged code).
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement, 4 run the new file plus the corrections tests the Global constraints list: PASS, 5 `uv run ruff check` and `uv run ty check`: clean
**Notes:** read `.git` with `read_bytes()[:4096]`, decode utf-8, first line; regex `^(.+)/\.git/worktrees/[^/]+$` on the stripped gitdir. Catch OSError and ValueError -> None. Module docstring: add one sentence: in a linked worktree `section` also gives the main checkout's lines its own file lacks (#1479).

### T2 session-start merge · Complexity 3 (O-1) · Est. context 30k
**Owns:** hooks/session-start, tests/scripts/test_session_start_main_checkout_1479.py
**Components:** 1
**LOC owned:** 130
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 130 LOC, fast tests)
**Covers:** Design
**Consumes:** none (bash; the `.git` file rule is written out in Design)
**Produces:** none (the hook's additionalContext text)
**Review Focus:** state (nocasematch restored, cwd_gone), performance (no fork), file (cap per file): every test below
**Test code (contracts):** tests/scripts/test_session_start_main_checkout_1479.py; `ctx(cwd)` as tests/scripts/test_session_start_corrections.py has it (`run_hook` from test_fleet_hooks); `HEAD` = `Project corrections (binding, from the user; docs/superlite/corrections.md):`; repos as T1 (real `git worktree add`).
- `test_worktree_gets_the_main_checkouts_line`: main `["Use uv", "German UI"]`, wt `["Use uv"]` -> context holds `HEAD + "\n- Use uv\n- German UI"`, each line once.
- `test_worktree_without_own_file`: main `["Use uv"]`, wt none -> holds `HEAD + "\n- Use uv"`.
- `test_case_insensitive_duplicate_dropped`: wt `["Use uv"]`, main `["use uv"]` -> `- use uv` not in context.
- `test_relative_gitdir_file`: hand-written `.git` file `gitdir: ../main/.git/worktrees/wt2` in a sibling folder -> main's line present.
- `test_oversize_main_file_skipped`: main file over 2,048 bytes -> no main line; wt's own block unchanged.
- `test_main_checkout_unchanged`: run in main -> only main's lines (output equals today's for a `.git` directory).
- `test_no_fork_in_a_worktree`: as tests/scripts/test_session_start_noforks_941.py (`bash` by absolute path, `PATH=""`, cwd = wt) -> output identical to the normal-PATH run and holds the main line.
- `test_nocasematch_left_off`: a wt whose own file holds `- Use uv` and main holds `- USE UV` and `- Other` -> `- Other` present once, `- USE UV` absent; and the `Project state:` line is unchanged against a run with no main file (no later `[[ ]]` match goes case-insensitive).
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement, 4 run the new file plus the session-start tests the Global constraints list: PASS
**Notes:** read the `.git` file with `IFS= read -r gl < .git` only when `[ -f .git ]`; require the `gitdir: ` prefix; `wn="${gd##*/.git/worktrees/}"` must be non-empty with no `/`; `main="${gd%/.git/worktrees/*}"`, non-empty, `[ -d "$main/.git" ]`. Reuse the existing byte-size check (LC_ALL=C) and CR strip for the second file; keep the existing `read -d ''` EOF handling. Save `shopt -p nocasematch` state with a builtin test (`shopt -q nocasematch`) and restore it. Keep the `# O(...)` comments.

## Main checkout sync

### T3 sync allows corrections · Complexity 3 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/backlog_run.py, tests/scripts/test_backlog_sync_corrections_1479.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 150 LOC, fast tests)
**Covers:** Design
**Consumes:** backlog_run._git(root: str | Path, args: Sequence[str], timeout: float = 30) -> tuple[int, str, str] (existing) · corrections._key(text: str) -> str (existing)
**Produces:** none (sync_main's existing signature and line format)
**Review Focus:** state (the checkout's HEAD and the edited file after each case), error handling (merge refusal diagnosis): every test below
**Test code (contracts):** tests/scripts/test_backlog_sync_corrections_1479.py; reuse the `repos` fixture, `git`, `commit` and `TAIL` from tests/scripts/test_backlog_sync_590.py (import them); `C = "docs/superlite/corrections.md"`; commit a corrections file with `- A` through `other` and fast-forward root first where a case needs it tracked.
- `test_only_corrections_dirty_fast_forwards`: tracked `- A`, root edits it to `- A`,`- B` (unstaged), other pushes 1 unrelated commit -> one line `sync: main checkout fast-forwarded <7>..<7> to origin/main (1 new); docs/superlite/corrections.md keeps its uncommitted lines`; HEAD == origin/main; the file still holds `- B`.
- `test_staged_corrections_edit_fast_forwards`: as above with the edit staged -> fast-forwarded, staged edit kept.
- `test_other_dirty_file_still_blocks`: corrections edited and `a.txt` edited -> today's `has uncommitted changes` line + TAIL; HEAD unchanged.
- `test_incoming_change_with_lines_on_origin_names_checkout`: root's uncommitted `- B`; other commits the same `- B` to the file and pushes -> line == `f"sync: main checkout is 1 behind origin/main; not fast-forwarded: origin/main changes {C}, whose uncommitted lines origin/main already holds; next: git -C {shlex.quote(str(root))} checkout HEAD -- {C}" + TAIL`; HEAD and the file unchanged.
- `test_incoming_change_with_missing_lines_names_autostash`: root's uncommitted `- B`; other commits `- C` -> line == `f"sync: main checkout is 1 behind origin/main; not fast-forwarded: origin/main changes {C}, which has 1 uncommitted line origin/main lacks; next: git -C {q} merge --ff-only --autostash origin/main (keeps them; a conflict leaves both sides in the file)" + TAIL`; two missing lines say `2 uncommitted lines`; HEAD, file and `git stash list` unchanged.
- `test_the_named_command_settles_it`: after each of the two cases run the named command, then `sync_main` -> up to date (`[]` or the fast-forward line) and every uncommitted line is still in the file.
- `test_unrelated_merge_failure_keeps_todays_line`: only corrections dirty, merge refused for another reason (an untracked `n0.txt` in root that the incoming commit adds) -> starts with `sync: git merge --ff-only origin/main failed (`.
**Steps:** 1 write the tests, 2 run: FAIL (keep the red summary line), 3 implement, 4 run the new file plus tests/scripts/test_backlog_sync_590.py: PASS, 5 `uv run ruff check` and `uv run ty check`: clean
**Notes:** `_git` strips stdout, so take paths from `git diff --name-only --no-renames HEAD --` and `git diff --cached --name-only --no-renames`, never by slicing porcelain lines. Lazy `import corrections` inside sync_main for `FILE` and `_key`; read the working file directly (`root / FILE`), its `- ` lines; origin's text from `git show origin/{d}:{FILE}` (rc != 0 -> no lines). Update the docstring: one more sentence for #1479.

## Review Focus

- corrections readers: file and state: the main checkout's file is read, never written; the own file's numbering stays.
- session-start: performance (fork-free) and state (shell options restored).
- sync_main: state and error handling: HEAD moves only on a successful fast-forward; the edit survives every case; the named command settles the case it names.
**Probe entry:** none (the cases are the named tests above; a run= probe would write into the project's corrections file or move a checkout)

## Self-review

Every Design paragraph maps to T1, T2 or T3; no placeholders; three independent tasks with disjoint Owns; the guard tests are named in the Global constraints; the hook change brings the headless and tui layers (LAYERS line).
