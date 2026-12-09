# Superlite: a probe's own state folder and fixer red runs in mutation trees (#1221, #1097)

**Goal:** a superlite tool started in a folder outside git that holds its own `.superlite` writes there, not into the run an inherited `SUPERLITE_STATE_DIR` or binding names (#1221, reopened); a fixer's red run and diagnosis experiments happen in an `sl mutate` tree, never by editing and reverting code in the shared tree (#1097, reopened).
**Architecture:** `state.foreign_project(sd)` gains one branch for a cwd outside git; `state_env()` and `resolve()` already act on its answer. The branch acts only when the session's launch folder is known (`$CLAUDE_PROJECT_DIR`, else `$SUPERLITE_PROJECT_DIR`) and the cwd is not it; `hooks/superlite-state.sh` keeps the variable there (hooks judge the launch folder). The fixer agents, the package-reviewer and `fixing.md` point red runs and experiments at `sl mutate start` / `run_tests` in the tree / `sl mutate end`, the commands the package-reviewer's `Mutation checks:` rule already uses.
**Tech stack:** Python 3.10+ stdlib, bash builtins (the hook), pytest through `sl run_tests`.
**Spec:** this file, section Design; issues #1221 and #1097 (both reopened 2026-12-09).
**Detail:** contracts
**Wave0:** none
**Target-min:** 11
**Max chars:** 17000
**Coverage:** off

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- `hooks/superlite-state.sh` stays bash builtins only: no process is spawned except the `cd -P` subshells `_sl_real` already uses, and only after a logical compare found no match; hooks print nothing.
- Verify with `sl run_tests --fast <own test files> --task Tn` (local, touched files only); never the whole suite on this Mac. No version edits.
- Every brief copies the standing note in `.superlite/briefs/common.md`.

Ruling: #1221's new branch covers a cwd outside git that itself holds a `.superlite` directory, not an ancestor's, because step 4 of `resolve()` lands in `./.superlite`, so a run started there writes exactly into the probe's own folder (because the feedback e327f0d98975 case is a scratch probe with its own `.superlite/test-cmd.json`) - cost if wrong: a probe run from a subfolder still writes into the run.
Ruling: B365's "a cwd outside git keeps the variable" now holds only while that cwd has no `.superlite` of its own, or its `.superlite` is the state folder or the superlite home (`state.home()`); a binding is skipped by the same rule, as #1229 skips one into another git project (because the issue's Expected names the cwd's own folder) - cost if wrong: a non-git project whose subfolder holds a second `.superlite` stops following the run's variable there.
Ruling: no doc line in checker.md or package-reviewer.md for #1221: the code covers the reported case and B365 ruled the code fix (main's ruling, Decisions line of B365) - cost if wrong: a probe inside the project's own checkout still writes into the run.
Ruling: #1097 stays a doc fix in the fixer and reviewer rules plus a doc test, with no run_tests or commit_task guard, because a guard cannot tell a fixer's fix from a temporary mutation of the same file - cost if wrong: an agent that ignores the rule still mutates the shared tree.
Ruling: adjacent fix: the fixers' and package-reviewer's `Experiments:` rule drops both shared-tree recipes (`git worktree add --detach <dir under .build/>` and the `git apply -R` patch revert) for an `sl mutate start` tree, because the revert edits shared code while other workers test it, the #1097 harm, and B318 ruled `.build/` unsafe for worktrees.
Ruling: accept predicted 37.6 min - two independent tasks, the time is the review and test tail, not a chain - cost if wrong: none.
Ruling: the probe rule needs a known launch folder and a cwd other than it, and the hooks do not mirror it (superseding the mirror above), because the first full run flipped 4 tests that set the variable on purpose from a copy without `.git`, and a hook mirror still lands in `<CLAUDE_PROJECT_DIR>/.superlite` at step 4 - cost if wrong: a probe in a session without `SUPERLITE_PROJECT_DIR` still writes into the run.
LAYERS: unit, headless, evals

```mermaid
flowchart LR
  CWD["tool cwd outside git with ./.superlite"] --> FP["state.foreign_project(sd)"]
  FP -->|"cwd"| SE["state_env(): variable ignored, one stderr line"]
  FP -->|"cwd"| RB["resolve(): binding into sd skipped"]
  SE --> S4["resolve() step 4: ./.superlite"]
  RB --> S4
  HK["hooks/superlite-state.sh _sl_foreign"] -.mirrors.-> FP
  FX["fixer red run / experiment"] --> MS["sl mutate start sha --name N --copy test"]
  MS --> RT["run_tests --fast PATHS --background in the tree"]
  RT --> ME["sl mutate end N"]
```

## Design

### 1. What the reopened issues still show
- #1221 (feedback e327f0d98975, 1.9.19): `run_tests.py` started from a scratch probe folder holding its own `.superlite/test-cmd.json` wrote its summary, `progress.md` lines and no-result incidents into the caller's run through the inherited `SUPERLITE_STATE_DIR`. B365's `foreign_project` returns None for any cwd outside git (`state.py:222`), so the variable is kept. Expected: a run_tests whose cwd holds its own `.superlite` writes there.
- #1097 (feedback 0f16bb1d39ec, 1.9.19): fixer W28 made its red run by mutating product code in the shared worktree while fixer W29 ran the suite there; W29 saw 8 failures it never touched. The fixer rule says "take the fix out by hand, run the test red, then put the fix back" (`agents/fixer-*.md:25`, `fixing.md:69`), and `Experiments:` allows a `git apply -R` revert in the shared tree (`agents/fixer-*.md:22`, `agents/package-reviewer.md:28`, `fixing.md:27`). Only the package-reviewer got the mutation-tree rule (B318, B357).

### 2. #1221: the cwd's own state folder
`foreign_project(sd)` today: a cwd outside git, a deleted cwd, a private `sd` or an `sd` outside git return None. New order:
1. a deleted cwd or a private `sd`: None (unchanged);
2. the cwd outside git: let `own = <abs cwd>/.superlite`. Return the abs cwd when `own` is a directory and differs from `sd` and from `state.home()`, compared logical first, then resolved (a symlink to `sd` is `sd`). Otherwise None. `sd` itself may lie inside or outside git;
3. the cwd inside git: the B365 rules, unchanged.
`state_env()`'s stderr line keeps its text; its `belongs to` part names `git_root(sd)`, else the parent of `sd` (an `sd` outside git has no git top). `resolve()`'s binding skip and `where`'s labels follow without change. `hooks/superlite-state.sh` `_sl_foreign` gets the same branch where `_sl_top "$cwd"` finds no top today: the home is `${SUPERLITE_HOME:-$HOME/.superlite}`, which is `$sessions` without its `/sessions` suffix. The docs that describe the rule change with it: `state.py`'s module docstring step 1, `foreign_project`'s docstring, `docs/hooks.md:5`, `docs/tools.md:132` and the hook's header comment.

### 3. #1097: fixer red runs and experiments leave the shared tree
A red run before the fix needs no tree: only a test file is new. A test written with or after its fix gets its red run in a mutation tree of the reviewed checkpoint, which lacks the fix: `sl mutate start <sha> --name NAME --copy <test file>` from `Root:`, then `run_tests --fast PATHS --background` and its `wait:` line in the printed `tree:`, then `sl mutate end NAME`. `<sha>` is the brief's `Reviewed version:` checkpoint, else `git rev-parse HEAD`. A diagnosis experiment that changes code uses the same tree. R1 found nothing role-bound in hooks, `mutate.py` or run_tests' mutation branch (`run_tests.py:2114`, decided by cwd), so fixers can use it today.

### 4. Testing
T1: unit tests on `foreign_project`, `state_env`, `resolve`, one `run_tests.py` subprocess run from a probe, plus hook parity cases in `tests/regression/test_state_hook_order.py`. T2: doc assertions in `tests/scripts/test_docs_reviewer_mutation_1097.py`.

## File structure
- `skills/subagent-driven-development/scripts/state.py`: the cwd-outside-git branch of `foreign_project`; docstrings.
- `hooks/superlite-state.sh`: `_sl_foreign` mirror; header comment.
- `docs/hooks.md`: line 5 names the rule.
- `tests/scripts/test_state_foreign_project_1221.py`, `tests/regression/test_state_hook_order.py`: T1's tests.
- `agents/fixer-sonnet.md`, `agents/fixer-sonnet-high.md`, `agents/fixer-opus.md`, `agents/package-reviewer.md`, `skills/subagent-driven-development/fixing.md`: red-run and experiment rules.
- `skills/subagent-driven-development/scripts/mutate.py`: docstring line 2 names fixers.
- `docs/tools.md`: the `mutate` row (line 73) names fixers; the `state` row (line 132) names the own-`.superlite` rule.
- `tests/scripts/test_docs_reviewer_mutation_1097.py`: T2's doc test.

```mermaid
flowchart LR
  T1["T1 state rule + hook"]
  T2["T2 fixer and reviewer rules"]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 own state folder outside git :t1, 0, 811s
  section lane 2
  T2 red runs and experiments in mutation :t2, 0, 752s
```

critical path: T1 (13.5 min) · peak width 2 · predicted build 13.5 min · predicted total ≈ 37.6 min (target ✗ 11.0)

## State folder (#1221)
**Probe entry:** none (state.foreign_project reads the process cwd, the environment and the filesystem; T1's tests cover it)

### T1 own state folder outside git · Complexity 4 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/state.py, hooks/superlite-state.sh, docs/hooks.md, tests/scripts/test_state_foreign_project_1221.py, tests/regression/test_state_hook_order.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Covers:** "2. #1221: the cwd's own state folder"
**Consumes:** `state.git_root`, `state.private`, `state.home`, `state._abs`, `state.state_env`, `state.resolve` (existing) · `_sl_top`, `_sl_real`, `_sl_norm`, `_sl_cwd` (existing, hooks/superlite-state.sh)
**Produces:** `state.foreign_project(sd: str | Path) -> Path | None`: the abs cwd when the cwd lies outside git and holds a `.superlite` directory that is neither `sd` nor `state.home()` (logical, then resolved), else the B365 rules · `_sl_foreign SD` sets `SL_FOREIGN` the same way
  e.g. cwd `/t/probe` (no `.git` above, holds `.superlite/`), sd `/t/run/.superlite` (in checkout `/t/run`) -> `/t/probe`
  e.g. cwd `/t/plain` (no `.superlite`), the same sd -> None
  e.g. cwd `/t/x` whose `.superlite` is `sd` itself, or is `$SUPERLITE_HOME` -> None
**Review Focus:** `test_probe_with_own_state_ignores_the_env`: cwd `tmp/probe` outside git with `probe/.superlite/`, env `SUPERLITE_STATE_DIR=tmp/run/.superlite` (run a checkout) -> `foreign_project == probe`, `state_env() == ""`, `resolve() == probe/.superlite`, stderr exactly `said(sd, run, probe)` once; `test_probe_and_state_both_outside_git`: sd `tmp/a/.superlite`, cwd `tmp/b` with `.superlite/` -> ignored, the line's `belongs to` names `tmp/a`; keep cases added to `test_the_env_is_kept`: cwd outside git whose `.superlite` is `sd` (cwd = sd's parent), is a symlink to `sd`, is a regular file, or is `$SUPERLITE_HOME` (env set to it) -> variable kept, no stderr; `test_a_binding_is_skipped_from_a_probe`: a session binding to sd, no variable, cwd the probe -> `resolve() == probe/.superlite`; `test_run_tests_from_a_probe_writes_its_own_state`: `run_tests.py --fast` as a subprocess from the probe (own `.superlite/test-cmd.json` whose command exits 0; copy the shape from `tests/scripts/test_run_tests_mutate_1178.py`), env variable = sd -> sd gains no `progress.md`, `test-summary.json` or `incidents.jsonl`, the probe's `.superlite` gets the summary; hook parity: the two ignore layouts join `test_hook_ignores_a_foreign_env`, the keep layouts join `test_hook_keeps_the_env` (the symlink layout may spawn `cd -P`, as `_symlinked_run` does)
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement state.py, then the hook mirror, 4 run: PASS, 5 docstrings, hook header comment and docs/hooks.md:5 ("a cwd or folder outside git" keeps the variable only while the cwd holds no `.superlite` of its own other than that folder or the home)
**Notes:** keep `state_env()`'s line text; only its `belongs to` value falls back to `_abs(sd).parent` when `git_root(sd)` is None. Use the existing `outside_git(tmp_path)` skip guard for every outside-git layout. Leave `foreign_worktree` and the inside-git branch as they are.

## Fixer rules (#1097)
**Probe entry:** none (agent prompt text; no runnable entry)

### T2 red runs and experiments in mutation trees · Complexity 3 · Est. context 40k
**Owns:** agents/fixer-sonnet.md, agents/fixer-sonnet-high.md, agents/fixer-opus.md, agents/package-reviewer.md, skills/subagent-driven-development/fixing.md, skills/subagent-driven-development/scripts/mutate.py, docs/tools.md, tests/scripts/test_docs_reviewer_mutation_1097.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Model:** sonnet
**Covers:** "3. #1097: fixer red runs and experiments leave the shared tree"
**Consumes:** `sl mutate start|end`, `run_tests` mutation-tree branch (existing)
**Produces:** none (agent rules and doc text only)
**Review Focus:** `test_fixer_red_run_uses_a_mutation_tree`: in each `agents/fixer-*.md` the `Red run first:` line names `mutate start`, `--copy`, `run_tests --fast`, `mutate end` and `Reviewed version:`, and no file holds `take the fix out by hand`; `test_no_shared_tree_experiment_recipe`: no `agents/fixer-*.md` or `agents/package-reviewer.md` line holds `git apply -R` or `dir under .build/`, and each `Experiments:` line names `mutate start`; `test_fixing_contract_names_the_mutation_tree`: `fixing.md` holds no `taken out by hand`, its `Fixer contract` and `Safe edits` lines name `mutate start`; `test_tools_rows_name_fixers`: the `docs/tools.md` `mutate` row names fixers and the `state` row names the cwd's own `.superlite`
**Steps:** 1 failing doc tests, 2 run: FAIL, 3 edit the rules, 4 run: PASS, 5 `grep -rn "take the fix out by hand\|git apply -R of that patch\|dir under .build/" agents skills docs` shows 0 matches outside history files
**Notes:** the three fixer files keep identical rule text. New `Red run first:` text: run each regression test red before its fix, which changes no product code; a test written with or after its fix gets its red run in a mutation tree of the reviewed checkpoint, never by taking the fix out in the shared tree where other workers commit and test: `<abs sl> mutate start <sha> --name NAME --copy <test file>` from `Root:` (`<sha>` the `Reviewed version:` checkpoint, else `git rev-parse HEAD`; NAME as for `--worker`; one `--copy` per new or changed test file), `cd` into the printed `tree:`, `<abs sl> run_tests --fast PATHS --background` and its `wait:` line, then `<abs sl> mutate end NAME`; the `FIXED` line keeps `- red: <summary line>`. New `Experiments:` text: an experiment that changes code runs in such a tree, never edited and reverted in the shared tree; `git checkout --`, `git restore` and `git stash` stay banned there; keep the `shared tree: only the fix` report line. `Scratch:` says "mutation tree" where it says "experiment worktree", and removes it with `mutate end`. `fixing.md:69` parenthesis becomes "(a fix already in place: in a mutation tree, `sl mutate start`, never taken out in the shared tree)"; `fixing.md:27` Safe edits names `mutate start` instead of the throwaway worktree and `git apply -R`. `docs/tools.md:132` state row: replace "a cwd or state folder outside git and the private folder keep both" with "a cwd outside git keeps both unless it holds its own `.superlite` other than `sd` and the superlite home (then that cwd is the other project); a state folder outside git and the private folder keep both". `mutate.py:2` and `docs/tools.md:73`: "a package-reviewer's or fixer's mutation check". A test already pinning the old text changes with it.

## Review Focus
- deep: the hook mirror agrees with `state.foreign_project` on every new layout, logical and symlinked.
- state: a binding and the variable both skip on the probe; a cwd whose `.superlite` is the home keeps an otherwise valid variable or binding.
- regression: no inside-git layout of `test_state_foreign_project_1221.py` changes result.

## Self-review
Two tasks, no shared file, no edge: T2 writes the `docs/tools.md` state row from this plan's text, not from T1's code. Both issues map to one task each. No placeholders.
