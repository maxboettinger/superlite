# B479: coordinator guard passes brief-generator writes, node --check and long loops (#1503, #1504)

**Goal:** the coordinator guard lets a brief-generator script write `.superlite/briefs/<variable>.md`, names the accepted shape when it refuses a non-literal subprocess or eval, reads `node --check FILE` as a read, and judges a long loop after a `cd` inside its step budget.
**Architecture:** four changes inside the guard modules: guard_tools.py keeps `folder/?` for a Python writer whose unknown part is only the file name under `.superlite/briefs|scratch`; guard_judge.py does the same for shell redirect targets, adds cause-specific hints in `_hint`, reads `node --check`/`-c` as a read in the interpreter branch of the command judge, and stops the superlinear step growth of an unrolled loop after a `cd`.
**Tech stack:** Python 3 stdlib; pytest via `sl run_tests`.
**Spec:** .superlite/spec-b479.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/guard_files.py, guard_judge.py, guard_lex.py, guard_tools.py, guard_types.py; tests/scripts/** files the tasks name; docs/hooks.md (held by no other started batch).
- Standing note from main (copy into every brief): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Guard tests drive the judge in process: `guard_judge.main(["--mode", "active", "--project", P, "--sd", SD])` with a Bash hook payload on stdin, as `_main` in tests/scripts/test_guard_unresolved_1423.py does; a budget test deletes `SUPERLITE_GUARD_SECONDS` with monkeypatch (tests/scripts/conftest.py sets 30).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b479-guard-brief-scripts-and-text/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.
- Every existing guard test stays green; a pinned block that a task flips is named in its block.

Ruling: built through the fleet in three tasks; T2 and T3 both edit guard_judge.py, so T3 waits for T2 (commit_task copies whole files, no merge) (lead's ruling).
Ruling: [scope] #1504 part 2: the long `--text` value was not the cause (that line alone judges in 16 ms and passes); the same call's 24-word loop after a `cd` spent MAX_STEPS. T3 fixes the loop's step growth and pins the `--text` claim with a test (lead's ruling).
Ruling: a variable file name passes only for redirect targets and Python writer calls; `tee`, `cp`, `mv`, `rm` and `ln` operands keep today's verdict, since an unquoted operand splits and `rm -rf .superlite/briefs/$t` with t=.. removes the state folder (lead's ruling).
Ruling: a value holding `../` cannot be seen when it comes from `$(...)`, argv or input; refusing it means refusing every unknown name, so the pass accepts that risk for the coordinator's own briefs and scratch folders: the guard stops a coordinator's mistakes and is no sandbox (docs/hooks.md) (lead's ruling).
Ruling: #1503's `unresolved $f` with `--also` and a known `$SL`, and a Python `subprocess.run([SL, ...])` with SL bound once to a string, pass today (measured); `this call changed the script` already prints CHANGED_HINT (B464): pinned by T2's tests, no code change (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  H["hooks/block-coordinator-edits"] --> J["guard_judge.py: walk, _check, _hint, interpreter run"]
  J --> T["guard_tools.py: Python writer targets, _final"]
  J --> L["guard_lex.py: words, bodies"]
```

## File structure

- skills/subagent-driven-development/scripts/guard_tools.py: `_final`, `+` composition and `_join1` keep `folder/?` for a relative `.superlite/briefs|scratch` folder (T1).
- skills/subagent-driven-development/scripts/guard_judge.py: `_check` variable last component for redirects, `_hint` subprocess and eval hints, node `--check` read (T2); loop step growth in `_walk`/`_alternatives` (T3).
- docs/hooks.md: one bullet for #1503 and #1504 (T2).
- tests/scripts/test_guard_py_brief_names_1503.py (T1), test_guard_brief_names_1503.py, test_guard_node_check_1504.py, test_guard_unresolved_1423.py (T2), test_guard_loop_budget_1504.py (T3).

## Task graph

```mermaid
flowchart LR
  T1[python brief names]
  T2[shell brief names, hints, node check]
  T3[loop step growth]
  %% taskgraph
  T2 -->|hard| T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 shell brief names hints node check :t2, 0, 507s
  T3 loop step growth :t3, 507, 418s
  section lane 2
  T1 python brief names :t1, 0, 405s
```

critical path: T2 → T3 (15.4 min) · peak width 2 · predicted build 15.4 min · predicted total ≈ 31.6 min

## Guard (library)

### T1 python brief names · Complexity 4 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/guard_tools.py, tests/scripts/test_guard_py_brief_names_1503.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Covers:** 1
**Consumes:** none (existing guard_tools and guard_judge code only)
**Produces:** none (a judge behaviour; no new public name)
**Review Focus:** deep, encoding, file: `test_traversal_suffix_blocks`: `open('.superlite/briefs/' + t + '/../../src/a.py', 'w')` exits 2; `test_unknown_folder_blocks`: `open(f'.superlite/{d}/x.md', 'w')` exits 2.
**Test code (contracts):** each test writes a heredoc script `.superlite/scratch/mk.py` and runs `python3 .superlite/scratch/mk.py a b` in the same Bash call, judged by `main` (P has src/, .superlite/briefs/, .superlite/scratch/):
- `test_fstring_brief_name_passes`: body `for t in sys.argv[1:]: open(f'.superlite/briefs/{t}.md', 'w').write('x')` exits 0 (today: 2, `Unresolved word: ? (from python3)`).
- `test_concat_brief_name_passes`: `open('.superlite/briefs/' + t + '.md', 'w')` exits 0.
- `test_path_join_scratch_name_passes`: `Path('.superlite/scratch') / f'{t}.txt'` written with `.write_text('x')` exits 0.
- `test_nested_brief_folder_passes`: `open(f'.superlite/briefs/ref/{t}.md', 'w')` exits 0.
- `test_traversal_suffix_blocks`: `open('.superlite/briefs/' + t + '/../../src/a.py', 'w')` exits 2.
- `test_unknown_folder_blocks`: `open(f'.superlite/{d}/x.md', 'w')` exits 2.
- `test_other_state_folder_blocks`: `open(f'.superlite/other/{t}.md', 'w')` exits 2.
- `test_src_name_blocks`: `open(f'src/{t}.py', 'w')` exits 2.
- `test_dotdot_folder_blocks`: `open(f'.superlite/briefs/../../src/{t}.py', 'w')` exits 2.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `_final` keeps `folder + "?"` today only for an absolute folder (guard_tools.py near :698); add the relative case only when the literal folder, normalised, is `.superlite/briefs` or `.superlite/scratch` or below them with no `..`, and nothing after the unknown piece holds `/`. `+` (near :811) and `_join1` (near :772) drop everything after an unknown piece today: keep a suffix that holds `/` so `_final` sees it and the target stays unknown. Run only the test files you touch (`sl run_tests --fast <files>`).

### T2 shell brief names, hints, node check · Complexity 5 · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_brief_names_1503.py, tests/scripts/test_guard_node_check_1504.py, tests/scripts/test_guard_unresolved_1423.py, docs/hooks.md
**Components:** 3
**LOC owned:** 190
**Tests:** fast
**Model:** sonnet
**Covers:** 1, 2, 3
**Consumes:** none (existing guard_judge code only)
**Produces:** guard_judge.SUBPROCESS_HINT: str
**Review Focus:** deep, encoding, file: `test_dir_var_blocks`: `printf x > .superlite/briefs/$d/x.md` exits 2 with `Unresolved word: .superlite/briefs/$d/x.md`; `test_node_check_eval_judged`: `node --check -e "require('fs').writeFileSync('src/a.js','x')"` exits 2.
**Test code (contracts):** judged by `main`, P has src/, .superlite/briefs/, .superlite/scratch/, SD is P/.superlite.
test_guard_brief_names_1503.py:
- `test_loop_redirect_passes`: `for t in $(ls x); do printf x > .superlite/briefs/$t.md; done` exits 0.
- `test_heredoc_loop_passes`: `for t in $(ls x); do cat > .superlite/briefs/$t.md <<'E'\nhi\nE\ndone` exits 0.
- `test_quoted_slug_passes`: `printf x > ".superlite/briefs/fix-sweep-$slug.md"` exits 0.
- `test_two_vars_passes`: `printf x > .superlite/briefs/snip-$t-${k}.md` exits 0.
- `test_scratch_name_passes`: `printf x > .superlite/scratch/$n.py` exits 0.
- `test_absolute_state_folder_passes`: `printf x > <P>/.superlite/briefs/$t.md` exits 0.
- `test_script_run_passes`: `cat > .superlite/scratch/mk.sh <<'E'\nfor t in "$@"; do printf x > .superlite/briefs/$t.md; done\nE\nbash .superlite/scratch/mk.sh a b` exits 0.
- `test_dir_var_blocks`: `printf x > .superlite/briefs/$d/x.md` exits 2, last lines `Unresolved word: .superlite/briefs/$d/x.md`, `Blocked command: ...`.
- `test_state_var_blocks`: `printf x > .superlite/$d/x.md` exits 2; `test_other_folder_blocks`: `printf x > .superlite/other/$s.md` exits 2 with `Unresolved word: .superlite/other/$s.md`.
- `test_subst_name_blocks`: `printf x > .superlite/briefs/$(cat n).md` exits 2; `test_literal_dotdot_blocks`: `printf x > .superlite/briefs/../../src/$t.py` exits 2; `test_tee_blocks`: `tee .superlite/briefs/$t.md < /dev/null` exits 2; `test_src_var_blocks`: `printf x > src/$t.py` exits 2.
- `test_subprocess_program_hint`: a heredoc `.superlite/scratch/mk.py` with `base = ['/x/sl', 'fleet']` then `subprocess.run(base + ['spawn', '--brief', t])` in a loop over `sys.argv[1:]`, run by `python3 .superlite/scratch/mk.py a` in the same call: exits 2, stderr holds `SUBPROCESS_HINT`, not `UNRESOLVED_HINT`.
- `test_subprocess_argument_hint`: `subprocess.run(['/x/sl', 'findings', 'route'] + extra)` with `extra` built in a loop: exits 2, stderr holds `SUBPROCESS_HINT`.
- `test_eval_hint_names_shape`: `ALSO=$(ls x); eval sl findings route $ALSO` exits 2 and stderr holds `EVAL_HINT`, whose text names one `--also` per path written out.
- `test_pins_that_pass`: `SL=/x/sl; for f in $(ls x); do $SL findings route --also "$f"; done` and the heredoc script `SL = '/x/sl'` then `subprocess.run([SL, 'fleet', 'spawn', '--brief', p])` each exit 0.
test_guard_node_check_1504.py (P/.superlite/scratch/x.mjs holds `import {spawn} from 'child_process'; spawn(process.argv[2], ['a']);`):
- `test_node_check_passes` and `test_node_c_passes`: `node --check .superlite/scratch/x.mjs` and `node -c .superlite/scratch/x.mjs` exit 0 (today 2, `? (from node: subprocess program is not a string literal)`).
- `test_node_run_still_judged`: `node .superlite/scratch/x.mjs` exits 2.
- `test_node_check_eval_judged`: `node --check -e "require('fs').writeFileSync('src/a.js','x')"` exits 2.
- `test_node_check_preload_judged`: `node -r ./.superlite/scratch/x.mjs --check .superlite/scratch/x.mjs` exits 2.
test_guard_unresolved_1423.py: `test_code_unresolved_tail_unchanged` uses `.superlite/other/$name.md` (the briefs target now passes); its assertions stay.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Redirect pass in `_check` (near :941-957): only when the target is a redirect, every expansion in the last component is a plain `$NAME` or `${NAME}`, and the literal directory resolves (from the shell's directory) to `<sd>/briefs` or `<sd>/scratch` or a folder below with no `..`; then judge `<dir>/?` and keep the original word on a block. `SUBPROCESS_HINT` text: "The guard reads a subprocess call only when its program and argument list are written in the call: a literal list such as `['sl', 'fleet', 'spawn', '--brief', p]` (a name or f-string argument is fine), no `+` tail or `*` splat of a list built at run time. Or run one literal `sl ...` Bash call per brief." `_hint` returns it for a word matching `? (from <lang>: subprocess program is not a string literal)` or `... subprocess argument N is not a string literal)`. EVAL_HINT gains: "For several paths, write one `--also PATH` per path in the command." node: in the interpreter branch (near :2195), a node or nodejs command with `--check` or `-c` and none of `-e --eval -p --print -pe -ep -r --require --import --loader --experimental-loader` judges its file operand as a read. docs/hooks.md: one bullet `block-coordinator-edits`, brief-generator scripts (#1503, #1504) after the scratch-folder bullet, naming the pass, its limits, the hints and the node read. Run only the test files you touch (`sl run_tests --fast <files>`).

### T3 loop step growth · Complexity 6 · Est. context 70k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_loop_budget_1504.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Model:** opus
**Covers:** 4
**Consumes:** none (existing guard_judge code only)
**Produces:** none (a judge behaviour; no new public name)
**Review Focus:** deep, state: `test_loop_values_still_judged`: `cd .superlite; for f in a ../src/b; do printf x > $f.md; done` exits 2 (each value is still judged); `test_reassigned_var_combos_kept`: B25's every-combination rule for a variable reassigned before the loop still blocks `d=docs; d=src; for f in a b; do printf x > $d/$f.py; done`.
**Test code (contracts):** judged by `main` with `SUPERLITE_GUARD_SECONDS` deleted (default budget); a step counter wraps `guard_judge._tick` with monkeypatch. P has .superlite/fleet/reports/ and src/.
- `test_sighting_loop_passes`: the sighting's second line, `cd .superlite/fleet/reports; for f in D1 D2 D3 D4 D5 DS1 DS2 DS3 DS4 DS5 DS6 DS7 DS8 DS9 DS10 DS11 DS12 DS13 DS14 DS15 DS16 DS17 DS18 DS19; do echo "== $f: $(grep -m1 -i '^Words after' $f.md) | $(grep -m1 -i '^Over target' $f.md)"; grep -A3 '"findings": \[{' $f.json 2>/dev/null | head -0; python3 -c "import json,sys; d=json.load(open('$f.json')); [print('   F:', x.get('problem','')[:200]) for x in d.get('findings') or []]" 2>/dev/null; done`, exits 0 (today 2, `Unresolved word: step or time budget`).
- `test_steps_grow_linearly`: steps of `cd .superlite; for f in <N words>; do echo "$(grep x $f.md)"; done` for N = 4 and 16: steps(16) <= 5 * steps(4) (today 1072 at N=4, 6612 at N=8).
- `test_long_text_is_data`: `sl fleet resume W1 --text "<20000 characters of sentences with commas, colons, parentheses and escaped backticks>" --plan .superlite` exits 0 in under 0.5 s CPU; the same in single quotes exits 0.
- `test_text_substitution_judged`: `sl fleet resume W1 --text "a $(rm -rf src) b"` exits 2.
- `test_loop_values_still_judged` and `test_reassigned_var_combos_kept`: as in Review Focus, exit 2.
**Steps:** 1 reproduce and find where the steps go (before numbers), 2 failing tests, 3 run: FAIL, 4 implement, 5 run: PASS with after numbers
**Notes:** Measured before (spec section 4): with a `cd X;` before the loop the steps grow superlinearly (N=1 67, 2 222, 4 1072, 8 6612); without the `cd`, 6, 11, 21, 41. Most steps are `_run` calls from `_walk` (near :3206), where `_alternatives` (near :2942) re-runs a segment for every earlier value of a reassigned variable; find why the `cd` makes earlier loop values count (st.multi, `_after_loop`, the directory union) and make each unrolled copy judge its own value once, keeping B25's rule that earlier values of a variable reassigned outside the loop are judged in every combination. Report the before and after step counts and the sighting's CPU time (median of 5). Change only guard_judge.py and your test file. Run only the test files you touch plus tests/scripts/test_guard_for_loop_289.py, test_guard_priors_312.py and test_guard_time_739.py (`sl run_tests --fast <files>`).

**Probe entry:** none (the judge reads hook payloads; the Review Focus cases are named tests in T1 to T3)

## Review Focus

Package guard (library / evaluator): deep, encoding, file, state. Specific risks: a variable value holding `../` (accepted, see Ruling), a suffix after an unknown Python piece hiding a traversal, an unquoted operand splitting into a project path, an unrolled loop that stops judging a value, node flags that preload or evaluate code.

## Self-review

Coverage: spec 1 T1 and T2, 2 T2, 3 T2, 4 T3. No placeholders. T3 edits guard_judge.py after T2 (hard edge). Every task names its tests and exact outcomes.
