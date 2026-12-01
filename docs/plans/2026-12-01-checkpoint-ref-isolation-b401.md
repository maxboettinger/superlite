# Superlite: checkpoint ref isolation (B401: #1295)

**Goal:** checkpoint refs of runs in different checkouts of one repo never collide, and `sl autocommit clean` / `apply` delete only the refs their own `.superlite/checkpoints.json` recorded (#1295).
**Architecture:** `autocommit.record` names a new run `<plan stem>-<YYYYMMDD>-<8 hex>` (hash of the checkout root and the plan path); `autocommit.clean` (also called at the end of `apply`) deletes only refs below `refs/superlite/<its run>/` whose SHA is one of its state's entries, each with git's old-value guard.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issue #1295.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the newer lines carry.
- Files other open batches own (never edit): docs/tools.md, skills/subagent-driven-development/SKILL.md, skills/subagent-driven-development/fixing.md, every scripts file other than autocommit.py. Existing tests stay green; an existing test file changes only when your task Owns it. An existing test whose verdict your change flips outside your Owns: stop and report NEEDS_CONTEXT with the test, the command and both verdicts. No version edits.
- Verify with `sl run_tests --fast <your test files> --task Tn`, then once more with the existing test files your task's Notes name.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b401-checkpoint-ref-isolation/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit

## Design

Understood (#1295): five backlog leads of one repo got the same run id `plan-20261116` (`<plan stem>-<date>`, autocommit.py:409), so each lead's checkpoint overwrote the others' `refs/superlite/plan-20261116/Tn`, and one lead's `autocommit apply` ran `clean()`, which deletes every ref under `refs/superlite` (autocommit.py:457, :689), its siblings' too. Expected: a run id unique per worktree, and `clean`/`apply` delete only refs whose SHAs this worktree's `checkpoints.json` holds.

Ruling: a new run id is `<plan stem>-<YYYYMMDD>-<h>`, h = the first 8 hex digits of sha1 over `<checkout root>\n<plan key>` (checkout root: `git rev-parse --show-toplevel`, resolved, the cwd resolved when that fails; plan key: `plan_key(plan)`, `""` without a plan), because a hash is unique per checkout and per plan and is always a valid ref component, where a worktree name can repeat across repositories and may hold characters git refuses (lead's ruling).
Ruling: `clean()` (and so `apply`, which ends with it) deletes a ref only when it lies below `refs/superlite/<state run>/` and points at a SHA one of the state's entries recorded; each deletion is `git update-ref -d <ref> <sha>`, so a ref a sibling moved in the meantime is left alone. Without a readable state holding a `run` it deletes no ref; it still removes the state file and prints `checkpoints removed` (lead's ruling).
Ruling: states written before this fix keep their stored run id (`plan-20261116`): their refs are found by the same SHA rule, so a sibling's ref under a shared old id survives (lead's ruling).
Ruling: `clean` no longer sweeps refs that no state records: other tools' refs below `refs/superlite` (`golden/`, `remote/<w>/start|stop`, which today's clean deletes too) and the refs of a state that `record` replaced with another plan's stay; they are the only pointer to that work and cost a few bytes each (lead's ruling).
Ruling: docs/tools.md (B403's, append-only) and commands/commit.md stay unchanged: "`clean` deletes them" and "discards the checkpoints" stay true; a follow-up asks B403's file for one clause naming the run id hash and the scoped clean (lead's ruling).

```mermaid
flowchart LR
  CT["commit_task Tn"] --> REC["autocommit.record: new state, run = stem-date-hash"]
  REC --> REF["refs/superlite/run/Tn = sha; checkpoints.json entries"]
  APPLY["autocommit apply"] --> CLEAN["autocommit.clean"]
  CLEAN --> OWN["own_refs: refs below refs/superlite/run/ whose sha is an entry"]
  OWN --> DEL["git update-ref -d ref sha"]
```

## File structure

- `skills/subagent-driven-development/scripts/autocommit.py`: `run_id`, `own_refs`, scoped `clean`, docstring (T1).
- `tests/scripts/test_autocommit_ref_isolation_1295.py`: new regression tests (T1).

```mermaid
flowchart LR
  T1[run id per checkout and scoped clean]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 run id per checkout and scoped clean :t1, 0, 572s
```

critical path: T1 (9.5 min) · peak width 1 · predicted build 9.5 min · predicted total ≈ 26.0 min (target ✗ 11.0)

## autocommit

**Probe entry:** none (CLI script; every case is a named test in its task)
Review Focus: cli; state (which refs clean deletes), error (no state, ref moved since).

### T1 run id per checkout and scoped clean · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/autocommit.py, tests/scripts/test_autocommit_ref_isolation_1295.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** autocommit.run_id(plan: str | None) -> str, e.g. in checkout `/w/a` with plan `plan.md` -> `plan-20261201-` plus 8 hex digits, equal on a second call, different for checkout `/w/b` or plan `other/plan.md` · autocommit.own_refs(st: dict) -> list[tuple[str, str]], e.g. state {"run": "plan-20261116", "entries": [{"task": "T1", "sha": S1, ...}]} with refs `refs/superlite/plan-20261116/T1 = S1`, `refs/superlite/plan-20261116/T2 = X`, `refs/superlite/golden/g = S1` -> [("refs/superlite/plan-20261116/T1", S1)]; a state without "run" -> []
**Review Focus:** fixture: a repo made like tests/scripts/test_autocommit.py `make_repo`, a second checkout `git worktree add <tmp>/b`, SUPERLITE_AUTOCOMMIT=0, each checkout recording with plan `plan.md` (relative, cwd = that checkout). `test_run_id_shape` (matches `^plan-\d{8}-[0-9a-f]{8}$`, the date is today, two calls equal, plan `other/plan.md` differs); `test_run_ids_differ_across_worktrees` (record T1 in A and in B: the two states' `run` differ and `refs/superlite/<runA>/T1` and `refs/superlite/<runB>/T1` hold each checkout's sha); `test_apply_keeps_sibling_refs` (`autocommit apply` in A: A's refs gone, A's state gone, B's ref and B's checkpoints.json unchanged; then `apply` in B commits B's T1 and leaves no ref); `test_clean_keeps_foreign_sha_under_shared_old_run` (A's state rewritten to run `plan-20261116` with its T1 ref moved to `refs/superlite/plan-20261116/T1`, plus `refs/superlite/plan-20261116/T2` = B's sha: `autocommit clean` in A deletes T1, keeps T2); `test_clean_keeps_ref_a_sibling_overwrote` (A's state names T1 = S1 but `refs/superlite/<runA>/T1` points at B's sha: clean keeps it); `test_clean_keeps_other_tool_refs` (`refs/superlite/golden/g` and `refs/superlite/remote/w/start` survive `clean` and `apply`); `test_clean_without_state_deletes_no_ref` (no checkpoints.json, a ref `refs/superlite/plan-20261116/T1`: `autocommit clean` exits 0, prints `checkpoints removed`, the ref stays); `test_own_refs_cases` (the Produces example).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Run id: autocommit.py:409 builds it inside `record`; call `run_id(plan)` there. `date.today()` stays the date source.
- Clean: autocommit.py:689 `clean()` loops over `refs()` (:457, every ref under `REF_ROOT`); read the state with `load_state()`, list `git for-each-ref --format=%(refname) %(objectname) refs/superlite/<run>/` and delete only `own_refs(st)` with `update-ref -d <ref> <sha>` (check=False). Keep `refs()` if a test uses it. Update the docstring line for `clean` (:9) to say it deletes this run's checkpoint refs (those checkpoints.json records) and the state.
- Fixtures: tests/scripts/test_autocommit.py (`make_repo`, `git`, `run`, `write`) and tests/scripts/test_autocommit_record.py (in-process `autocommit.record` with `monkeypatch.chdir`). `git worktree add` in a test: drop GIT_DIR, GIT_INDEX_FILE and GIT_WORK_TREE from the child env.
- Also run: tests/scripts/test_autocommit.py tests/scripts/test_autocommit_base.py tests/scripts/test_autocommit_empty_403.py tests/scripts/test_autocommit_held_671.py tests/scripts/test_autocommit_hooks_709.py tests/scripts/test_autocommit_plan.py tests/scripts/test_autocommit_record.py tests/scripts/test_autocommit_squash.py tests/scripts/test_autocommit_unrelated.py tests/scripts/test_findings_brief_603.py

## Self-review

One task, one file plus its new test; no placeholders; Produces examples are exact; no other task consumes T1.
