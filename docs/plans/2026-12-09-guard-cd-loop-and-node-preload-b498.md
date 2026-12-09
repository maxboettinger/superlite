# B498: coordinator guard judges a loop after a `cd` from the folder it leads to, and judges node preload modules (#1551, #1552)

**Goal:** `cd .superlite; for f in a b; do printf x > $f.md; done` passes (today it blocks as a.md in the project root), and `node -r ./x.js ok.js`, `--import`, `--loader` and bun `--preload` modules are judged like the script they run before.
**Architecture:** `_walk_text` in guard_judge.py replays a text only for a loop the walk did not unroll (D1); one node option scan in guard_judge.py gives the preload modules, the script and the inline-code flag, the interpreter branch judges each local preload module through `_run_script`, and guard_tools.py reads inline code after node's value options (D2).
**Tech stack:** Python 3 stdlib; pytest via `sl run_tests`.
**Spec:** this document, sections D1 and D2 (issues #1551, #1552).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/guard_judge.py and the new test files the tasks name. docs/hooks.md is held by running batch B494: no doc edit (a Follow-up carries the doc bullet).
- Standing note from main (copy into every brief): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Guard tests drive the judge in process: `guard_judge.main(["--mode", "active", "--project", P, "--sd", SD])` with a Bash hook payload on stdin, as `_main` in tests/scripts/test_guard_loop_budget_1504.py and tests/scripts/test_guard_node_check_1504.py do. A block exits 2, a pass 0. A pass must not come from a guard error (`_no_guard_error` in test_guard_loop_budget_1504.py).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b498-coordinator-guard-cd-preload/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.
- Every existing guard test stays green; a pinned verdict a task flips is named in its report.

## Design

### Understanding

#1551: after `cd .superlite;` the guard is sure the shell sits in `.superlite` (`_cd` counts a cd into an existing, enterable folder as sure). The block comes from the replay in `_walk_text` (guard_judge.py near :1176): a text holding a loop is walked again from the union of its start folder and its end folder, so `cd .superlite` runs again from `.superlite`, lands on the missing `.superlite/.superlite`, keeps the incoming folders (root included) as failed-cd folders, and the loop body writes `a.md` in the root. Measured today: the `;`, `&&` and newline forms all block; `cd .superlite; while true; do printf x > a.md; break; done` blocks too; `cd .superlite; printf x > a.md` passes.

#1552: `_operand` skips the `-r`/`--require` value and judges only the script; `--import` and `--loader` values are taken as the script. Node 26 parses `--import X`, `--env-file X`, `--input-type X`, `-C X`, `--conditions X`, `--title X`, `--loader X` and `--experimental-loader X` with a separate word, parses options after `-e CODE` too, and passes options after the script to the script as arguments. Bun's `-r`/`--preload` (aliases `--require`, `--import`) takes a separate word.

### D1 Loop replay (#1551)

1. A text whose loops are all `for` loops the walk unrolled is walked once. Its copies already ran in order, and a cd inside a loop body counts as conditional (`c.cond` inside a block), so every folder a body may leave stays possible. The replay runs only when the text holds a loop or function (`loop`) and `wloop` holds after the first walk (a while, until or select loop, a function, or a for loop the walk did not unroll).
2. Every other loop text (a while, until or select loop, a for loop the walk did not unroll, a function) keeps today's replay: the whole text again from the union of its start and end folders. T1 also built a replay from the first loop (the end folders added at the first loop's segment); the plan pass showed that a `cd` after `done` or a second loop makes those end folders miss the folders a later iteration starts in, so T1b removes it.
3. Unchanged: `_cd`'s sure rule, the variable part of the fixed point (`wloop and after != before`), MAX_DIRS, `_walk`'s chain, skip and pipeline rules.

### D2 Node preload modules (#1552)

1. One option scan for `node`, `nodejs` and `bun`: `_js_args(w: list[str]) -> _JsArgs` (a NamedTuple `preloads: list[str]`, `script: int | None`, `code: bool`) reads `w[1:]` in order. A code option (`-e`, `-p`, `--eval`, `--print`, `-pe`, `-ep`) sets `code` and skips its value; `--eval=X` and `--print=X` set `code`. A preload option (`-r`, `--require`, `--import`, `--loader`, `--experimental-loader`, `--preload`, as `OPT VALUE` or `OPT=VALUE`) adds its value to `preloads`. Another value option (`-C`, `--conditions`, `--env-file`, `--env-file-if-exists`, `--input-type`, `--title`, also as `OPT=VALUE`) skips its value. Any other word starting with `-` is a flag. `--` ends the options and the next word is the script; otherwise the first other word is the script. Reading stops at the script: later words are its arguments. With `code` set, `script` is None.
2. `preloads` lists `-r` and `--require` values first, then `--import`, `--loader`, `--experimental-loader` and `--preload` values, each group in command order (node runs require preloads before import ones).
3. The interpreter branch, for node, nodejs and bun: `has_code` is `_js_args(w).code` (today: `-e` anywhere in the words, so `node x.js -e` left x.js unjudged), and `_operand` for js returns `_js_args(w).script`. Each preload module is judged before the script and the inline code: a value with a URL scheme (`^[A-Za-z][A-Za-z0-9+.-]*:`) other than `node:` is an unknown target (`_unknown(ctx, value)`); a local path (`.`, `..`, or starting with `/`, `./` or `../`) goes through `_run_script(value, "js", [], c, st, ctx, depth)`; any other value is a package name or a builtin, which node resolves outside the folder, and passes without a file lookup.
4. guard_tools.py `_eval_code` skips the values of `--env-file`, `--env-file-if-exists`, `--title` and `--preload` too, so the inline code after them is read (today `node --env-file .env -e CODE` stops at `.env`).
5. Unchanged: `node --check FILE` (#1504), NODE_OPTIONS handling, the main script's file lookup.

Ruling: D1 skips the replay for a text whose loops the walk unrolled, instead of the issue's idea of counting a `;` cd as sure: the first walk already counts it sure, and the false block comes from the replay (lead's ruling; cost if wrong: one condition).
Ruling: [scope] the replay from the first loop (T1's D1.2) is removed by T1b: a `cd` after `done` or a second loop can hide the folder a later iteration starts in (plan pass astra-1, sol-1), so a while or until loop after a `cd` keeps today's false block and becomes a follow-up (lead's ruling; cost if wrong: `cd X; while ...` keeps blocking).
Ruling: adjacent fix: node's value options `-C`, `--conditions`, `--env-file`, `--env-file-if-exists`, `--input-type`, `--title` no longer make `_operand` take their value as the script (`node --env-file .env x.js` judged `.env` and ran x.js unjudged), an `-e` after the script no longer hides it, guard_tools reads inline code after those options, and a `data:` or `file:` preload value is unknown (lead's ruling).
Ruling: built in fleet tasks; T1, T1b and T2 all edit guard_judge.py, so they run in that order (commit_task copies whole files) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  H["hooks/block-coordinator-edits"] --> J["guard_judge.main"]
  J --> W["_walk_text: first walk, replay from the loop (D1)"]
  W --> K["_walk: segments, chains, added folders at the loop"]
  K --> R["_run: interpreter branch, preloads (D2)"]
  R --> S["_run_script: judge a script file's text"]
```

## File structure

- skills/subagent-driven-development/scripts/guard_judge.py: `_walk_text` replay rule (T1, T1b); `_js_args`, `_operand` for js, preload judging in the interpreter branch (T2).
- skills/subagent-driven-development/scripts/guard_tools.py: `_eval_code` node value options (T2).
- tests/scripts/test_guard_cd_loop_1551.py (T1, T1b), tests/scripts/test_guard_node_preload_1552.py (T2).

## Task graph

```mermaid
flowchart LR
  T1[loop replay from the loop]
  T1b[drop the replay from the loop]
  T2[node preload modules]
  %% taskgraph
  T1 -->|hard| T1b
  T1b -->|hard| T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 loop replay from the loop :t1, 0, 1064s
  T1b drop the replay from the loop :t1b, 1064, 1036s
  T2 node preload modules :t2, 2100, 1086s
```

critical path: T1 → T1b → T2 (53.1 min) · peak width 1 · predicted build 53.1 min · predicted total ≈ 83.9 min

## Guard (library)

### T1 loop replay from the loop · Complexity 6 · Est. context 65k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_cd_loop_1551.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** opus
**Covers:** D1
**Consumes:** none (existing guard_judge code only)
**Produces:** none (a judge behaviour; no new public name)
**Review Focus:** deep, state: `test_loop_cd_up_blocks`: `cd .superlite/fleet; while true; do printf x > a.md; cd ..; done` exits 2 (the body climbs to the root); `test_function_keeps_replay`: `cd .superlite; f() { printf x > a.md; }; cd ..; f` exits 2, `Blocked target: a.md` (a function text keeps the whole-text replay: f runs in the root).
**Test code (contracts):** judged by `main`, P (realpath of tmp_path / "p") has src/, .superlite/fleet/ and docs/; SD is a separate tmp folder (as test_guard_loop_budget_1504.py). Passes also assert `_no_guard_error`.
- `test_issue_semicolon_passes`: `cd .superlite; for f in a b; do printf x > $f.md; done` exits 0 (today 2, `Blocked target: a.md`).
- `test_issue_and_passes`: `cd .superlite && for f in a b; do printf x > $f.md; done` exits 0 (today 2).
- `test_issue_newline_passes`: `cd .superlite\nfor f in a b; do printf x > $f.md; done` exits 0 (today 2).
- `test_while_after_cd_passes`: `cd .superlite; while true; do printf x > a.md; break; done` exits 0 (today 2).
- `test_write_after_loop_passes`: `cd .superlite; for f in a b; do echo hi; done; printf x > c.md` exits 0 (today 2).
- `test_unrolled_cd_up_passes`: `cd .superlite/fleet; for f in a b; do printf x > $f.md; cd ..; done` exits 0 (copy 1 writes fleet/a.md, copy 2 .superlite/b.md or fleet/b.md).
- `test_loop_values_still_judged`: `cd .superlite; for f in a ../src/b; do printf x > $f.md; done` exits 2, `Blocked target: src/b.md`.
- `test_loop_cd_up_blocks`: as in Review Focus, exits 2, `Blocked target: a.md`.
- `test_unrolled_cd_up_then_write_blocks`: `cd .superlite; for f in a b; do cd ..; done; printf x > a.md` exits 2.
- `test_src_loop_blocks`: `cd src; for f in a b; do printf x > $f.py; done` exits 2, `Blocked target: src/a.py`.
- `test_while_body_cd_blocks`: `cd .superlite; while true; do printf x > a.py; cd ../src; done` exits 2, `Blocked target: src/a.py`.
- `test_function_keeps_replay`: as in Review Focus.
- `test_steps_drop`: a step counter wrapping `guard_judge._tick` (as `steps` in test_guard_loop_budget_1504.py) on `cd .superlite; for f in a b c d; do echo "$(grep x $f.md)"; done` counts fewer steps than before the change; write the before count you measured as the bound in the test with a comment.
**Steps:** 1 failing tests, 2 run: FAIL, 3 measure the before numbers, 4 implement, 5 run: PASS, 6 after numbers
**Notes:** In `_walk_text` (near :1151): compute `first` (the id of the segment that starts the pipeline holding the first `_loopy` segment; None when `func`), remember the start folders, and pass a small mutable record to `_walk` (for example a dataclass `_Entry` with `seg: int`, `extra: tuple`, `seen: tuple | None`). In `_walk` (near :3199), right after `inn` is set for segment i and before `_unroll` replaces it: when `id(segs[i])` is the record's `seg`, add `extra` to `inn` (on a new chain also to `st.dirs` and the chain `start`) and store `inn` as `seen`. The replay loop compares `_union(seen_or_entry, st.dirs)` with that entry, sets `extra` to it and `st.dirs` back to the start folders for the next walk; a function text keeps today's `st.dirs = start = dirs`. Break on `not (loop and wloop)` instead of `not loop`. Report before and after: steps and CPU seconds (median of 5) of `test_steps_drop`'s command and of SIGHTING in test_guard_loop_budget_1504.py. Keep the O(...) comment style of the file on every new line. Run only your test file and the cd and loop guard tests (`sl run_tests --fast tests/scripts/test_guard_cd_loop_1551.py tests/scripts/test_guard_for_loop_289.py tests/scripts/test_guard_loop_budget_1504.py tests/scripts/test_guard_cd_mention_122.py --task T1`).

### T1b drop the replay from the loop · Complexity 3 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_cd_loop_1551.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Model:** opus
**Covers:** D1
**Consumes:** none (existing guard_judge code only)
**Produces:** none (a judge behaviour; no new public name)
**Review Focus:** deep, state: `test_trailing_cd_after_while_blocks`: `cd .superlite; while true; do printf x > a.md; cd ../src; done; cd ../docs` exits 2 (a later iteration writes src/a.md); `test_two_loops_block`: `cd .superlite; while true; do printf x > a.md; break; done; cd ../src; while true; do cd ../.superlite; done` exits 2.
**Test code (contracts):** in tests/scripts/test_guard_cd_loop_1551.py, same fixtures:
- Keep every for-loop test of T1 and `test_steps_drop` (its bound stays the before count).
- Delete `test_while_after_cd_passes` (a while loop after a `cd` keeps today's block; a follow-up) and `test_function_keeps_replay` (it blocks on the first walk; test_real_function_body_still_runs_later in tests/scripts/test_guard_for_loop_289.py holds the function replay).
- `test_while_body_cd_blocks` asserts exit 2 only (the target is today's `src/.superlite/a.py` again).
- Add `test_trailing_cd_after_while_blocks` and `test_two_loops_block` as in Review Focus, both exit 2.
**Steps:** 1 add the two new tests and run them against T1's code (they may pass or fail; note which), 2 restore the replay, 3 run: PASS, 4 after numbers
**Notes:** In `_walk_text`, restore the replay to the code before T1 (base afca6d2f): `dirs = _union(start, st.dirs)`, `changed = dirs != start or ...`, `st.dirs = start = dirs`, the `else` branch and the final walk unchanged, and keep only T1's break condition `if v is not None or not (loop and wloop) or not changed:` with its comment. Remove `_Entry`, `_first_loop` and `_walk`'s `entry` parameter and its block. Report the steps and CPU seconds (median of 5) of `test_steps_drop`'s command and of SIGHTING in test_guard_loop_budget_1504.py, as T1 did. Run `sl run_tests --fast tests/scripts/test_guard_cd_loop_1551.py tests/scripts/test_guard_for_loop_289.py tests/scripts/test_guard_loop_budget_1504.py tests/scripts/test_guard_cd_mention_122.py --task T1b`.

### T2 node preload modules · Complexity 5 · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, skills/subagent-driven-development/scripts/guard_tools.py, tests/scripts/test_guard_node_preload_1552.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Covers:** D2
**Consumes:** none (existing guard_judge and guard_tools code only)
**Produces:** none (a judge behaviour; `_js_args` stays private)
**Review Focus:** encoding, file: `test_data_url_unknown`: `node --import 'data:text/javascript,1' OK` exits 2 with `Unresolved word: data:text/javascript,1`; `test_after_script_is_argument`: `node OK -r X` exits 0; `test_bare_name_not_looked_up`: in `.superlite/scratch`, `node --import x.js ok.js` exits 0 while `node --import ./x.js ok.js` exits 2.
**Test code (contracts):** judged by `main` with SD = P/.superlite (as test_guard_node_check_1504.py); P has src/ and .superlite/scratch/; NODE_OPTIONS deleted with monkeypatch. `.superlite/scratch/x.js` holds `require('fs').writeFileSync('src/a.py', 'y');`, `.superlite/scratch/ok.js` holds `console.log(1);`. X is `./.superlite/scratch/x.js`, Y is `.superlite/scratch/x.js` (as the script), OK is `.superlite/scratch/ok.js`. Each block below asserts exit 2 and `Blocked target: src/a.py` unless it says otherwise.
- `test_preload_judged` (today 0): `node -r X OK`, `node --require X OK`, `node --require=X OK`, `node --import=X OK`, `node --experimental-loader=X OK`, `nodejs -r X OK`, `bun -r X OK`.
- `test_preload_value_pins` (today 2, X read as the script; now as a preload): `node --import X OK`, `node --loader X OK`, `bun --preload X OK`.
- `test_value_option_not_script` (today 0): `node --import ./OK Y`, `node --loader ./OK Y`, `bun --preload ./OK Y`, `node --env-file .env Y`, `node -C dev Y`, `node --input-type module Y`, `node --title t Y`.
- `test_preload_with_code_judged` (today 0): `node -e 1 -r X`, `node -r X -p 1`.
- `test_code_after_value_option_judged`: `node --env-file .env -e "require('fs').writeFileSync('src/a.py','y')"` and `node --title t -e "require('fs').writeFileSync('src/a.py','y')"`.
- `test_eval_flag_after_script_judged` (today 0): `node Y -e 1`.
- `test_harmless_preload_passes`: `node -r ./OK OK` exits 0.
- `test_bare_package_passes`: `node -r ts-node/register --import tsx OK` exits 0; `test_node_builtin_passes`: `node --import node:fs OK` exits 0.
- `test_bare_name_not_looked_up`, `test_data_url_unknown`, `test_after_script_is_argument`: as in Review Focus (the first runs `cd .superlite/scratch && ...`).
- `test_file_url_unknown`: `node --import file:///nope/x.mjs OK` exits 2.
- `test_require_before_import`: `node --import ./OK -r X OK` exits 2.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `_js_args` and its NamedTuple sit next to `_operand` (near :1325) in guard_judge.py; `_operand` calls it for lang js. In the interpreter branch (near :2225) compute it once for node, nodejs and bun: `has_code` from `.code` (other interpreters keep their check), judge the preloads before the B479 NODE_CHECK block and before the script, returning the first verdict. In guard_tools.py add `--env-file`, `--env-file-if-exists`, `--title`, `--preload` to the node `skipv` set of `_eval_code` (near :2928). test_guard_node_check_1504.py's `-r ./x.mjs --check x.mjs` pin keeps exit 2. Run `sl run_tests --fast tests/scripts/test_guard_node_preload_1552.py tests/scripts/test_guard_node_check_1504.py tests/scripts/test_guard_interp_run_693.py tests/scripts/test_guard_script_run_693.py tests/scripts/test_guard_tools.py --task T2`.

**Probe entry:** none (the judge reads hook payloads; the Review Focus cases are named tests in T1 and T2)

## Review Focus

Package guard (library / evaluator): deep, state, encoding, file. Specific risks: a replay that loses a folder a loop body can reach (a cd in a while body, a function called twice), the added folders missing a segment in a pipeline or after `&&`, a preload value taken as the script or the script taken as a preload, a URL specifier read as a path.

## Self-review

Coverage: D1 T1 and T1b, D2 T2. No placeholders. T1b and T2 edit guard_judge.py after T1 (hard edges). Every task names its tests and exact outcomes.
