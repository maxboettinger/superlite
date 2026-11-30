# B375: state from another project: nested repos and session bindings, in sl and in hooks (#1229)

**Goal:** a cwd in another git repository (another git top and another git common dir) uses its own `.superlite` in `sl` and in the hooks: a repository nested inside the run's project no longer inherits the run through `SUPERLITE_STATE_DIR` or the session binding, while the trees #1221 exempts (linked worktrees, task, mutation, external-repo and remote trees, submodules) keep their state.
**Architecture:** `state.foreign_project` compares git tops and common dirs instead of "at or below the project"; `state.resolve` skips a session binding into another project whether or not the variable is set; `where` names the skip. `hooks/superlite-state.sh` gets the same rule in bash builtins (common dir read from `.git`, no git call) for the variable and the binding, and exports `SL_ENV` (the variable while honoured), which `hooks/block-coordinator-edits` rule 4 reads instead of the raw variable. Docs describe the rule.
**Tech stack:** Python 3 stdlib, bash (builtins in the sourced hook library), pytest via `sl run_tests`.
**Spec:** issue #1229 (Expected and Fix quoted in Global constraints); B365's shipped #1221 rule (docs/plans/2026-11-30-foreign-project-state-dir-1221.md) is the base it changes.
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: docs/hooks.md, docs/tools.md, hooks/block-coordinator-edits, hooks/superlite-state.sh, skills/subagent-driven-development/scripts/state.py, tests/regression/test_state_hook_order.py, tests/scripts/test_state_foreign_project_1221.py, this plan. Nothing else.
- Issue #1229 expected: a cwd in another repository (different top and common dir) uses its own `.superlite`, in sl and in hooks. The trees #1221 exempts keep their state. Fix: in `foreign_project`, compare git tops or common dirs instead of "at or below". Skip such a binding even when the variable is unset. Mirror the rule in the hook (common dir read from `.git`, no git call). In the docs/tools.md state.py row, describe the rule, its stderr line and its `where` label, and list common_dir, foreign_project and state_env.
- THE RULE (`state.foreign_project(sd) -> Path | None`, same signature): None (same project, keep) when any holds: the cwd is outside git or deleted (`git_root(".")` None or OSError); `private(sd)`; sd is outside git (`git_root(sd)` None); the cwd's top equals `git_root(sd)`; the cwd's top is a direct child of `<sd>/repos/` (an external-repo task tree, `plan_tools._ext_paths`); `common_dir(top)` and `common_dir(git_root(sd))` are both not None and equal, or the cwd's is below the project's (a submodule: `<common>/modules/<name>`). Paths compare logical, then resolved (`common_dir` already resolves). Otherwise the cwd's top (logical form). A repository nested below the project with its own `.git` folder (e.g. under `.build/`, or inside a task tree), and an old-layout submodule whose `.git` is a folder, are another project.
- `state.resolve`: the binding step skips a `bound()` folder whose `foreign_project` is not None whether or not `SUPERLITE_STATE_DIR` is set (resolution goes on to the plugin rule, `./.superlite` or the private folder); no stderr line for this skip. The env step, worktree-run step, #224 `Foreign` raise for a same-project binding outside the cwd's linked worktree, `for_plan`, `default_dir` and the `_ENV_SAID` stderr line stay as they are.
- `state.py where`: when no `--plan`, the variable is not honoured and `bound()` is not None with `foreign_project(bound())` = top, `how` gains `; session binding {_abs(b)} skipped: cwd is in another project {top}` before the existing `; SUPERLITE_STATE_DIR ignored: ...` suffix.
- Hook (`hooks/superlite-state.sh`), bash builtins only on the common path; a `$(cd -P -- X 2>/dev/null && pwd)` subshell is allowed only on the slow path (no logical match), needs no PATH. The hook's cwd for the rule is the one `_sl_worktree_run` uses (input `cwd`, else `CLAUDE_PROJECT_DIR`, else `$PWD`); a cwd that is not an existing absolute folder keeps the state. A folder under `$sessions/` (private) keeps it. `superlite_state` sets `SL_ENV` = the variable (trimmed, made absolute as today) while honoured, else empty; an ignored variable counts as unset (worktree run, binding, launch fallback follow); a binding whose folder is in another project is dropped like a taken-over one; the launch fallback (`CLAUDE_PROJECT_DIR`, the session's own launch folder) is unchanged. Hooks print nothing for either case.
- `hooks/block-coordinator-edits` rule 4: the two `${SUPERLITE_STATE_DIR:-}` tests (FSD choice near line 508, owner_session skip near line 553) read `${SL_ENV:-}`; the comment above FSD says so. No other guard change.
- Keep every Python code line's `# O(...)` comment; update docstrings (state.py module docstring Library line, `foreign_project`, `resolve`) and the superlite-state.sh header comment to the rule.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b375-state-isolation-for-nested-repos/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

Ruling: the "same project" exemptions are named, not "at or below": a direct child of `<sd>/repos/` (external-repo task trees) and a common dir below the project's (submodules); "anything under the state folder" was rejected because a nested repo inside a task tree would then keep the run (lead's ruling).
Ruling: an old-layout submodule (its own `.git` folder) counts as another project: it is one by the issue's definition and cannot be told from a nested clone without reading `.gitmodules` (lead's ruling).
Ruling: the binding skip prints no stderr line (only `where` names it): tests and tools run inside nested repos with an inherited session id, and a new line there is noise; the variable keeps its #1221 line (lead's ruling).
Ruling: [scope] the hook also skips a session binding into another project (the issue's Expected line says "in sl and in hooks"); its launch fallback stays the session's own launch folder, so a session cd'd into a nested repo still guards its own project (lead's ruling).
Ruling: detail `contracts`: both test files extend existing helpers; each new test is named with its inputs and expected values (lead's ruling).
Ruling: adjacent fix: docs/hooks.md's state order gains the cwd's linked worktree run step it omitted (lead's ruling).
LAYERS: unit, headless

## Main diagram

```mermaid
flowchart LR
  CWD["cwd: git_root, common_dir"] --> FP["foreign_project(sd)"]
  SD["state folder: git_root, common_dir, repos/"] --> FP
  FP -- "None" --> KEEP["variable honoured, binding followed"]
  FP -- "foreign top" --> SKIP["variable ignored (stderr line), binding skipped (silent)"]
  SKIP --> OWN["cwd's ./.superlite or the private folder"]
  FP -. "same rule in bash" .-> HOOK["superlite-state.sh: SL_ENV, binding drop"]
  HOOK --> GUARD["block-coordinator-edits rule 4 reads SL_ENV"]
```

## File structure

- skills/subagent-driven-development/scripts/state.py: foreign_project rule, resolve binding skip, where label, docstrings (T1).
- tests/scripts/test_state_foreign_project_1221.py: nested-repo and binding tests (T1).
- hooks/superlite-state.sh: `_sl_cwd`, `_sl_top`, `_sl_common`, `_sl_norm`, `_sl_foreign`, `SL_ENV`, binding drop, header (T2).
- hooks/block-coordinator-edits: rule 4 reads `SL_ENV` (T2).
- tests/regression/test_state_hook_order.py: hook rule and parity tests, guard rule-4 test (T2).
- docs/tools.md, docs/hooks.md: the rule's text (T3).

## Task graph

```mermaid
flowchart LR
  T1[state.py: tops and common dirs, binding skip]
  T2[hook mirrors the rule; guard reads SL_ENV]
  T3[docs: tools.md state row, hooks.md order]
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
  T1 state.py tops and common dirs binding :t1, 0, 570s
  T2 hook mirrors the rule guard reads SL_ :t2, 570, 624s
  section lane 2
  T3 docs tools.md state row hooks.md orde :t3, 0, 531s
```

critical path: T1 → T2 (19.9 min) · peak width 2 · predicted build 19.9 min · predicted total ≈ 36.4 min

## State

**Probe entry:** none (every case is a named test)
Package: library and hooks; categories state, path. Risks: a legitimate tree (linked worktree, task, mutation, external-repo, remote, submodule) losing its run; hooks and sl disagreeing; a symlinked path judged foreign; a hook slowed by a process spawn on the common path.

### T1 state.py: tops and common dirs, binding skip · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/state.py, tests/scripts/test_state_foreign_project_1221.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3.5 min (1 component, about 140 LOC, fast tests)
**Consumes:** none
**Produces:** state.foreign_project(sd) -> Path | None
  e.g. cwd `R/.build/n` (own `.git` folder), sd `R/.superlite` -> `R/.build/n`
  e.g. cwd `R/.superlite/repos/T1` (worktree of another repo), sd `R/.superlite` -> None
  e.g. cwd `R/sub` (`.git` file `gitdir: ../.git/modules/sub`), sd `R/.superlite` -> None
**Review Focus:** `test_the_env_is_kept` (all seven existing layouts plus `_symlinked_run`) stays green; `test_nested_repo_is_another_project`; `test_a_binding_into_another_project_is_skipped_without_the_env`.
**Test code (contracts):** in tests/scripts/test_state_foreign_project_1221.py, using its helpers (`checkout`, `linked`, `run_of`, `said`, `at`, `env_for`, `git`):
- `test_the_env_is_kept`: add layout `_symlinked_run` (skip where `os.symlink` fails): `run = checkout(tmp/"run")`, `(run/"src").mkdir()`, `link = tmp/"link"` symlinked to run; cwd `run/"src"`, sd `link/".superlite"` (after `run_of(run)`) -> kept, stderr empty.
- `test_nested_repo_is_another_project[layout]`, layouts (cwd, sd, top): `_nested_below` cwd `checkout(run/".build"/"n")`; `_nested_in_task_tree` `t = linked(sd/"trees"/"T1", run/".git")`, cwd `checkout(t/".build"/"n")`; `_old_submodule` cwd `checkout(run/"sub")`. Each: `at(cwd, env_sd=sd)`; `state.foreign_project(sd) == cwd`; `state._abs(state.resolve()) == cwd/".superlite"`; stderr lines `== [said(sd, run, cwd)]`.
- `test_real_nested_repo_is_another_project`: `git init` in `run` and in `run/".build"/"n"`; `at(n, env_sd=sd)` -> `state._abs(state.resolve()) == n/".superlite"`.
- `test_a_binding_into_the_ignored_run_is_skipped`: its last assertion becomes `state._abs(state.resolve()) == other/".superlite"` (comment: #1229, without the variable too).
- `test_a_binding_into_another_project_is_skipped_without_the_env`: bind `run_of(run)` to A from `run`; `at(run/".build"/"n" (a checkout), sid=A)`: `resolve()`, `default_dir()`, `ledger_path()` land in `n/".superlite"`; stderr `== ""`; `at(run, sid=A)`: `resolve() == sd`; a linked worktree `linked(tmp/"wt", run/".git")` with `at(wt, sid=A)` still raises `state.Foreign` (#224 kept).
- `test_where_names_the_skipped_binding`: subprocess `state.py where` with cwd nested `n`, env `env_for` minus `SUPERLITE_STATE_DIR` plus `SUPERLITE_HOME`=a tmp home holding the binding (written by `state.bind` under monkeypatched `SUPERLITE_HOME`) and `CLAUDE_CODE_SESSION_ID=A`: stdout `f"{n/'.superlite'} (current directory; session binding {sd} skipped: cwd is in another project {n})\n"`.
- `test_incident_add_from_a_nested_repo_stays_out_of_the_run[env|binding]`: as `test_incident_add_from_a_foreign_project_stays_out_of_the_run` with cwd nested `n`; `env` sets the variable, `binding` sets the tmp home binding and session id instead: `sd/"incidents.jsonl"` absent, `n/".superlite"/"incidents.jsonl"` a file.
**Steps:** 1 write the tests; 2 run: FAIL; 3 implement per Global constraints (THE RULE, resolve, where); 4 run: PASS; 5 also run tests/scripts/test_state_foreign_worktree.py, test_session_state.py, test_state_plugin_folder_1116.py, test_state_resolve_defaults_1131.py, test_resolve_per_plan.py, test_orchestrator_takeover.py, test_orchestrator_worktree_guard.py, test_pool_binding.py, test_run_state_binding.py with `--fast PATHS --task T1`: green, none edited.
**Notes:** `foreign_project` stays subprocess-free. Update the module docstring and the docstrings of `foreign_project` and `resolve` to the rule.

### T2 hook mirrors the rule; guard reads SL_ENV · Complexity 5 (O-1) · Est. context 55k
**Owns:** hooks/superlite-state.sh, hooks/block-coordinator-edits, tests/regression/test_state_hook_order.py
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 5 min (2 components, about 190 LOC, fast tests)
**Consumes:** state.foreign_project(sd) -> Path | None (T1)
**Produces:** superlite_state sets SL_ENV
**Review Focus:** `test_hook_keeps_the_env` (every layout, parity with `state.resolve`), `test_hook_ignores_a_foreign_env`, `test_hook_skips_a_foreign_binding`, `test_guard_rule4_reads_the_worktree_fleet_when_the_env_is_ignored`; no process spawned when a logical match decides.
**Test code (contracts):** in tests/regression/test_state_hook_order.py; a helper runs `input="$1"; . "$2"; superlite_state; printf '%s|%s' "$SL_SD" "$SL_ENV"` with input `{"session_id": SID, "cwd": cwd}`, env `SUPERLITE_HOME`=tmp home, `CLAUDE_PROJECT_DIR=cwd`, the variable as the case says, and compares with `state._abs(state.resolve(strict=False))` run from the same cwd and env (monkeypatch, `state._ENV_SAID` reset):
- `test_hook_keeps_the_env[layout]`: the seven layouts of test_state_foreign_project_1221's `test_the_env_is_kept` plus `_symlinked_run` (build them with local copies of the helpers, or import the layout functions from that file) and `_private`: the private folder `<home>/sessions/<SID>.d/.superlite` with the tmp home inside another checkout (`checkout(tmp/"h")`, home `h/home`) and the cwd in `checkout(tmp/"c")`: `SL_ENV == SL_SD == str(sd)` and `== resolve`.
- `test_hook_ignores_a_foreign_env[layout]`: sibling checkout, `_nested_below`, `_nested_in_task_tree`, `_old_submodule` (as T1): `SL_ENV == ""`, `SL_SD == cwd/.superlite`, equal to `resolve`.
- `test_hook_skips_a_foreign_binding`: binding file `<home>/sessions/SID` -> `run/.superlite` (a run marker in it), no variable, cwd nested `run/.build/n`: `SL_SD == n/.superlite == resolve`; from `run/src`: `SL_SD == run/.superlite == resolve`.
- `test_guard_rule4_reads_the_worktree_fleet_when_the_env_is_ignored`: Y a checkout; W = `linked(Y/".claude"/"worktrees"/"w", Y/".git")` with `W/.superlite/fleet.json` `{"on": true}`; X another checkout with `run_of(X)`. Run `hooks/block-coordinator-edits` (bash, input on stdin as tests/scripts/test_block_coordinator_edits.py does) for an `Agent` call `{"subagent_type": "superlite:implementer", "description": "x", "prompt": "x"}`, `cwd` W, `CLAUDE_PROJECT_DIR=Y`, no binding, `SUPERLITE_FLEET_*` unset: with `SUPERLITE_STATE_DIR=X/.superlite` exit 2 (rule 4 block names the fleet); with `SUPERLITE_STATE_DIR=Y/.superlite` (same project, honoured) exit 0.
**Steps:** 1 write the tests; 2 run: FAIL; 3 implement per Global constraints (Hook, rule 4); 4 run: PASS; 5 also run tests/scripts/test_block_coordinator_edits.py, test_rewrite_test_runs.py, test_rewrite_other_repo_565.py, test_capture_hooks.py, test_session_state.py, test_hook_inline_owns_599.py with `--fast PATHS --task T2`: green.
**Notes:** bash helpers set globals (`SL_TOP`, `SL_COMMON`, `SL_FOREIGN`) like `_sl_line`; `_sl_top P` starts at P when it is a folder, else its parent, and walks up to the nearest folder holding `.git` (`-e`), as `state.git_root`; `_sl_norm` collapses `//`, `.` and `..` with string ops. A relative `gitdir:` joins the top; `commondir` holds a path relative to the gitdir.

### T3 docs: tools.md state row, hooks.md order · Complexity 1 (O-1) · Est. context 25k
**Owns:** docs/tools.md, docs/hooks.md
**Components:** 1
**LOC owned:** 12
**Tests:** fast cmd=grep -q 'foreign_project(sd)' docs/tools.md && grep -q 'session binding <b> skipped' docs/tools.md && grep -q 'SL_ENV' docs/hooks.md && grep -q '#1229' docs/hooks.md
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min (1 component, about 12 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Test code (contracts):** the `cmd=` check above; then `run_tests --fast tests/scripts/test_hooks_doc.py tests/scripts/test_docs_contract.py tests/scripts/test_docs_tools_1087.py tests/scripts/test_docs_tools_1140_1141.py tests/scripts/test_docs_tools_takeover_1061.py --task T3`: green.
**Steps:** 1 make the three edits below exactly; 2 run the checks.
**Notes:** Edits, word for word:
1. docs/tools.md, the `| \`state\` |` row: after `a plan resolves at its git toplevel);` insert ` \`foreign_project(sd)\` (#1221, #1229) names the cwd's checkout when it belongs to another project than \`sd\`: another git top, not an external-repo task tree \`<sd>/repos/<task>\`, and a git common dir (\`common_dir(top)\`, read from \`.git\` without running git) neither equal to nor below the project's (a linked worktree, task or mutation tree, or submodule is the same project; a repository nested inside the project is another); \`state_env()\` then ignores an inherited \`SUPERLITE_STATE_DIR\` with one stderr line per process (\`superlite: SUPERLITE_STATE_DIR <sd> belongs to <proj>; the cwd is in another project (<top>), so it is ignored. Pass --plan <sd> to use it (#1221)\`), and \`resolve()\` skips a session binding into another project without a line, also with the variable unset; \`where\` adds \`SUPERLITE_STATE_DIR ignored: cwd is in another project <top>\` and \`session binding <b> skipped: cwd is in another project <top>\`; a cwd or state folder outside git and the private folder keep both;` (one row, no line break).
2. docs/hooks.md "Which `.superlite`" paragraph: replace `\`$SUPERLITE_STATE_DIR\`; else the session's binding` with `\`$SUPERLITE_STATE_DIR\`, unless the hook's cwd (the input \`cwd\`, else \`CLAUDE_PROJECT_DIR\`, else \`$PWD\`) lies in another git project than that folder (the rule of \`state.foreign_project\`, #1221, #1229, read from \`.git\` without a git call): then it counts as unset (\`SL_ENV\` holds it while honoured; guard rule 4 reads \`SL_ENV\`); else the cwd's linked worktree run (a run marker in its \`.superlite\`); else the session's binding, skipped the same way when its folder lies in another git project`.
3. docs/hooks.md "Detecting an active run": replace `1. \`SUPERLITE_STATE_DIR\`, when set, is the \`.superlite\` folder.` with `1. \`SUPERLITE_STATE_DIR\`, when set, is the \`.superlite\` folder, unless the cwd lies in another git project (another git top, not \`<folder>/repos/<task>\`, and a git common dir neither equal to nor below the folder's project's; #1229); the binding of step 2 is skipped the same way.`

## Review Focus

- state: T1 and T2 named tests above; the parity tests compare the hook with `state.resolve` on every layout.
- path: logical and resolved forms (`_symlinked_run`), relative `gitdir:` and `commondir`.
- perf: the hook's common path spawns no process (a logical match decides).
