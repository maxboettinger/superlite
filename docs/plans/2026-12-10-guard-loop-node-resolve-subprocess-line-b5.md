# B5: coordinator guard replays a rolled loop on its own, resolves node, ruby and perl modules, and names a subprocess call's line (#1776, #1777, #1811)

**Goal:** `cd .superlite; while true; do printf x > a.md; break; done` passes; `node -r ./x ok.js`, `node x`, `NODE_OPTIONS='--require ./x.js' node ok.js`, `bun -r./x.js ok.js`, `ruby -r ./x ok.rb` and `perl -I. -Mx -e 1` judge the module they load; a judged Python script that defines or imports its own `run` or `call` passes, and a subprocess block names the script line of the call.
**Architecture:** guard_judge.py `_walk` replays each rolled loop from its header to its `done` until its folders stop growing, and `_walk_text` stops widening a text's start folders for loops (D1); one module resolver in guard_judge.py serves node and bun script operands, preloads and NODE_OPTIONS, and ruby and perl preload modules (D2); guard_tools.py stops reading a `def` line or a locally bound bare name as a subprocess call and records the line of the call whose cause the block shows, which guard_judge.py prints (D3).
**Tech stack:** Python 3 stdlib; pytest via `sl run_tests`.
**Spec:** this document, sections D1, D2 and D3 (issues #1776, #1777, #1811).
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Max chars:** 32000

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/guard_judge.py, skills/subagent-driven-development/scripts/guard_tools.py, skills/subagent-driven-development/scripts/guard_files.py and the test files the tasks name. docs/hooks.md is held by running batches B6 and B7: no doc edit (a Follow-up carries the doc bullets).
- Standing note from main (copy into every brief): Run the unit layer through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`, once per batch. While editing, run only the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. Other projects' test runs share this machine. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Guard tests drive the judge in process: `guard_judge.main(["--mode", "active", "--project", P, "--sd", SD])` with a Bash hook payload `{"tool_name": "Bash", "tool_input": {"command": CMD}, "cwd": P}` on stdin, as `_main` in tests/scripts/test_guard_cd_loop_1551.py does; P is the realpath of `tmp_path / "p"`. A block exits 2, a pass 0. A pass must not come from a guard error (`_no_guard_error` in test_guard_cd_loop_1551.py). Delete SUPERLITE_FLEET_PARENT_DIR, SUPERLITE_GUARD_NONCE, SUPERLITE_GUARD_SECONDS and NODE_OPTIONS with monkeypatch.
- Builds: the verdict is `sl run_tests` (the project's test command; a full run whose tree a green test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /home/max/github/superlite/.claude/worktrees/superlite-b5-coordinator-guard-misses/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.
- Every existing guard test stays green; a pinned verdict a task flips is named in its report, with the test and the old and new verdict.
- Every new line keeps the file's trailing `# ... | O(...)` comment style.

## Design

### Understanding

Measured on this tree with `main` in process (lead's scratch run): `cd .superlite; while true; do printf x > a.md; break; done` and the `until` form block with `Blocked target: a.md`; the `for f in 1` form passes (#1551 unrolls it). `node -r ./x ok.js`, `node x`, `node lib` (lib/index.js), `NODE_OPTIONS='--require ./x.js' node ok.js`, `export NODE_OPTIONS='--require ./x.js'; node ok.js`, `bun -r./x.js ok.js`, `ruby -r ./x ok.rb`, `ruby -r./x.rb ok.rb` and `perl -I. -Mx -e 1` all pass while x writes a.md; `node -r ./x.js`, `bun --preload ./x.js`, `ruby x.rb` and `perl x.pm` block. A scratch script holding `def run(d):` or `def call(a):` blocks with `Unresolved word: ? (from python3: subprocess program is not a string literal)` and no subprocess call; `from m import run` then `run(input())` blocks the same way; no block names a line for a subprocess cause. The guard does not follow imports (research R3).

### D1 A rolled loop is replayed on its own (#1776)

1. A rolled loop is a `while`, `until` or `select` loop, or a `for` loop `_unroll` does not unroll. `_walk` replays it from its header to its matching `done`: first from the folders the header is reached with, then again from the union of those and the folders at its `done`, until that set stops growing. After MAX_DIRS rounds without a fixed point the folder is unknown (`(None,)`, which blocks while the guard enforces). The loop's exit folders are the final set. Nested rolled loops replay inside each round of the outer one.
2. `_walk_text` no longer widens a text's start folders for a loop (`dirs = _union(start, st.dirs)` applies only when the text defines a function: a function body runs later, from where it is called). The variable part of its fixed point (`wloop and after != before`), the alias count and the final walk with changed variables unknown stay.
3. Never a false pass: a loop the local replay cannot take (no matching `done`, a shape whose block stdin, `skips` or `pend` bookkeeping the slice walk cannot carry) keeps today's whole-text replay for that text, a false block at worst.
4. Unchanged: `_cd`'s sure rule, `_unroll` and the unrolled `for` path (#1551), MAX_DIRS, MAX_STEPS and the deadline (#1504).

### D2 One module resolver for node, bun, ruby and perl (#1777)

1. A module or script path is resolved to a file before it is judged. A candidate exists when this call wrote or copied it (the `_run_script` records) or it is a file on disk; the first existing candidate is judged through `_run_script`; with none, the raw path is judged as today (a missing file passes).
2. node, nodejs and bun (the script operand and every preload value that is a local path): Node's CommonJS order, X, X.js, X.json, X.node; then for a folder X: X/package.json `main` resolved as a file in the same order and then as a folder index, then X/index.js, X/index.json, X/index.node. No .mjs or .cjs (Node does not add them). A resolved .json or .node file passes (data, a binary addon).
3. NODE_OPTIONS for node and nodejs: the value from a prefix assignment or an `env` assignment word of the same command, else the shell variable state of the call (`export` or a plain assignment earlier, with its `st.multi` alternatives). Each value is split like the shell; its preload options are judged like command-line preloads and before them. A literal `$NODE_OPTIONS` or `${NODE_OPTIONS}` inside the value is dropped first; any other value the guard cannot read is an unknown target. Skipped when the only argument is `-v`, `--version`, `-h` or `--help`. The hook's own environment is not read for preloads: the session cannot have set it.
4. bun's attached `-rVALUE` (one word, not `--`) is a preload. node rejects that form (`node: bad option: -r./y.js`, node 24), so node keeps reading it as a flag.
5. ruby: before the script operand or `--`, `-r X`, `-rX`, `-I DIR` and `-IDIR`. A value starting with `/`, `./` or `../` resolves from the shell folder; a bare name is looked up in each `-I` folder in order (relative ones from the shell folder), never in the shell folder itself. Candidate: X when it ends in `.rb`, else X.rb. Judged as Ruby source.
6. perl: before the script operand or `--`, `-MX` and `-mX` (attached only: `perl -M x` is refused by perl), also `-M-X`, `-MX=args` and `-M'X qw(...)'` (the name ends at `=` or a space); `-I DIR` and `-IDIR`. `::` becomes `/`, then `.pm`, looked up in each `-I` folder in order; the shell folder only through `-I.` (perl dropped `.` from @INC in 5.26). Judged as Perl source.
7. No candidate for a ruby or perl module: it is a gem or a core module and passes.

### D3 Subprocess calls in judged Python code (#1811)

1. The bare-name subprocess pattern in guard_tools.py (`run(`, `call(`, `check_call(`, `check_output(`, `Popen(`, `getoutput(`, `getstatusoutput(` without a receiver) does not match the name of a `def` or `async def` statement, and does not match a call of a name the code binds only by `def`/`async def`/`class` or by an import from a module other than `subprocess`. A name `from subprocess import` binds, a star import, or an unbound name stays a subprocess call as today; a call with a literal first argument is read as today.
2. A block whose cause comes from a call in judged script code prints, right before its `Unresolved word:` line, `Subprocess call: <script>:<N>: <line>` for a script file (project-relative when inside the project, else absolute) and `Subprocess call: line <N>: <line>` for code with no file (`-c`, a heredoc, stdin). `<line>` is the call's source line stripped and flattened, cut at 80 characters as `_line_cause` cuts. The first call that recorded the shown cause wins. The cause text itself stays unchanged (SUBPROCESS_WORD and the existing asserts match it).
3. Imports are not followed: the documented scope is the script the guard judges (docs/hooks.md, subprocess arguments #705).

Ruling: D1 replays each rolled loop on its own, the design the issue names; B498 T1's replay from the first loop added the end folders at the loop header and missed the folders a later iteration starts in after a trailing `cd` (lead's ruling; cost if wrong: one fixer round on _walk).
Ruling: D2 follows Node's CommonJS order without .mjs or .cjs, applies it to `--import` and `--loader` values too (stricter than ESM, an over-block only on a call Node rejects), and gives bun the same list (lead's ruling).
Ruling: D2 reads no NODE_OPTIONS, RUBYOPT, PERL5OPT, RUBYLIB or PERL5LIB from the hook's environment and no RUBYOPT or PERL5OPT from the command; the issue names NODE_OPTIONS only (lead's ruling; a Follow-up names the rest).
Ruling: D3 does not follow imports into project modules; the issue's expected block names the line of the call in the judged script (lead's ruling).
Ruling: built in fleet tasks; T3, T2 and T1 all edit guard_judge.py, so they run in that order (commit_task copies whole files), and T1, the riskiest, runs last so the plan pass can still patch it (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  H["hooks/block-coordinator-edits"] --> J["guard_judge.main"]
  J --> W["_walk_text: variable fixed point; folders widen only for functions (D1)"]
  W --> K["_walk: chains; rolled loop replayed header to done (D1)"]
  K --> R["interpreter branch: node, bun, ruby, perl modules (D2)"]
  R --> M["module resolver (D2)"]
  M --> S["_run_script, _code_run"]
  S --> T["guard_tools targets: subprocess calls, call line (D3)"]
  T --> B["block text: Subprocess call line (D3)"]
```

## File structure

- skills/subagent-driven-development/scripts/guard_judge.py: rolled-loop replay in `_walk`, `_walk_text` folder rule (T1); module resolver, NODE_OPTIONS, bun `-r`, ruby and perl preloads (T2); printing the `Subprocess call:` line (T3).
- skills/subagent-driven-development/scripts/guard_tools.py: bare-name subprocess pattern and the recorded call line (T3).
- tests/scripts/test_guard_while_cd_1776.py (T1), tests/scripts/test_guard_module_resolve_1777.py (T2), tests/scripts/test_guard_subprocess_line_1811.py (T3).

## Task graph

```mermaid
flowchart LR
  T3[subprocess call line]
  T2[module resolver]
  T1[rolled loop replay]
  %% taskgraph
  T3 -->|hard| T2
  T2 -->|hard| T1
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T3 subprocess call line :t3, 0, 129s
  T2 module resolver :t2, 129, 138s
  T1 rolled loop replay :t1, 267, 111s
```

critical path: T3 → T2 → T1 (6.3 min) · peak width 1 · predicted build 6.3 min · predicted total ≈ 12.9 min

## Guard (library)

### T2 module resolver · Complexity 5 · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_module_resolve_1777.py
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Model:** sonnet
**Covers:** D2
**Consumes:** none (existing guard_judge code only)
**Produces:** none (a judge behaviour; the resolver stays private)
**Review Focus:** file, encoding: `test_file_before_folder`: `node S/k` judges k.js, not k/index.js; `test_bare_ruby_name_not_in_shell_folder` and `test_bare_perl_name_not_in_shell_folder`: a bare module name is never looked up in the shell folder; `test_node_options_unknown_blocks`.
**Test code (contracts):** P has src/ and .superlite/scratch/ (S below; the commands run from P and write S's paths as `.superlite/scratch/...`); SD = P/.superlite as in tests/scripts/test_guard_node_check_1504.py. A writer writes `src/a.py` (node: `require('fs').writeFileSync('src/a.py', 'y');`, ruby: `File.write('src/a.py', 'y')`, perl: `open(my $f, '>', 'src/a.py'); print $f 'y'; 1;`); an `up` writer writes `../../src/a.py` instead. Files: S/x.js, S/up.js, S/k.js, S/d/index.js, S/m/w.js, S/j/index.js, S/x.rb, S/up.rb, S/x.pm, S/up.pm, S/Foo/Bar.pm are writers; S/ok.js (`console.log(1);`), S/j.js, S/m/index.js, S/k/index.js and S/ok.rb (`puts 1`) are harmless; S/m/package.json is `{"main": "w"}`; S/cfg.json is `{}`. Each block asserts exit 2 and `Blocked target: src/a.py` unless it says otherwise; each pass asserts exit 0 and `_no_guard_error`. OK is `.superlite/scratch/ok.js`.
- `test_require_without_extension` (today 0): `node -r ./.superlite/scratch/x OK` blocks.
- `test_script_without_extension` (today 0): `node .superlite/scratch/x` blocks.
- `test_folder_index` (today 0): `node .superlite/scratch/d` blocks.
- `test_package_main` (today 0): `node -r ./.superlite/scratch/m OK` blocks.
- `test_file_before_folder`: `node .superlite/scratch/k` blocks; `node .superlite/scratch/j` passes.
- `test_cd_then_bare_script`: `cd .superlite/scratch && node up` blocks.
- `test_node_options_judged` (today 0): each blocks: `NODE_OPTIONS='--require ./.superlite/scratch/x.js' node OK`; `NODE_OPTIONS='--import ./.superlite/scratch/x.js' node OK`; `NODE_OPTIONS='-r ./.superlite/scratch/x' node OK`; `export NODE_OPTIONS='-r ./.superlite/scratch/x.js'; node OK`; `env NODE_OPTIONS='--require=./.superlite/scratch/x.js' node OK`; `NODE_OPTIONS="$NODE_OPTIONS --require ./.superlite/scratch/x.js" node OK`; `NODE_OPTIONS='-r ./.superlite/scratch/x.js' node -e 1`.
- `test_node_options_unknown_blocks`: `NODE_OPTIONS="$X" node OK` exits 2.
- `test_bun_attached_require` (today 0): `bun -r./.superlite/scratch/x.js OK` blocks.
- `test_ruby_require_judged` (today 0): each blocks: `ruby -r ./.superlite/scratch/x .superlite/scratch/ok.rb`; `ruby -r./.superlite/scratch/x.rb -e 1`; `ruby -I .superlite/scratch -rx -e 1`; `ruby -I.superlite/scratch -r x -e 1`.
- `test_perl_module_judged` (today 0): each blocks: `perl -I.superlite/scratch -Mx -e 1`; `perl -I .superlite/scratch -MFoo::Bar -e 1`; `perl -I.superlite/scratch -mx -e 1`; `perl -I.superlite/scratch -M-x -e 1`; `perl -I.superlite/scratch -Mx=a,b -e 1`; `perl -I.superlite/scratch '-Mx qw(a)' -e 1`; `cd .superlite/scratch && perl -I. -Mup -e 1`.
- `test_harmless_and_missing_pass`: each passes: `node .superlite/scratch/ok`; `node .superlite/scratch/nothing`; `node -r ./.superlite/scratch/nothing OK`; `node .superlite/scratch/cfg`; `node --version`; `NODE_OPTIONS='-r ./.superlite/scratch/x.js' node --version`; `NODE_OPTIONS='--max-old-space-size=4096' node OK`; `export NODE_OPTIONS='-r ./.superlite/scratch/x.js'; NODE_OPTIONS= node OK`; `node OK -r./.superlite/scratch/x.js`; `node -r./.superlite/scratch/x.js OK` (node rejects the attached form); `bun -r ts-node/register OK`; `ruby -r json -e 1`; `ruby .superlite/scratch/ok.rb -r ./.superlite/scratch/x`; `perl -Mstrict -e 1`.
- `test_bare_ruby_name_not_in_shell_folder`: `cd .superlite/scratch && ruby -rup -e 1` passes.
- `test_bare_perl_name_not_in_shell_folder`: `cd .superlite/scratch && perl -Mup -e 1` passes.
- `test_written_module_resolved`: a heredoc writes `.superlite/scratch/n.js` (`require('fs').writeFileSync('src/a.py','y');`) and the same call runs `node .superlite/scratch/n`: blocks.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** guard_judge.py: `_js_args` (near :1341) and `JS_PRELOAD` (near :1336) scan node and bun options; add the attached `-rVALUE` for bun only. `_preloads` (near :1372) judges local preload values through `_run_script`; `_operand` (near :1383) finds the script; the interpreter branch is near :2285-2315 (NODE_OPTIONS is read there only for `--check`, near :2300; prefix and `env` words stay in `c.seg.words`, near :1065 and :2983; `export` and assignments set `st.vars` near :2989-3012). Resolve inside `_run_script` (near :1419) per folder of `c.inn`, after it expands its operand, through one helper that takes the candidate list; a candidate exists when `st.shared["scripts"]` or `st.shared["wrote"]` holds it, `_copied` says so, or `os.path.isfile`. Shell scripts and `node < x` stay exact. Ruby and Perl code is judged by `_code_run` (near :1308) as rb and pl. Report the `NODE_OPTIONS` reading for `--check` unchanged (tests/scripts/test_guard_node_check_1504.py). Run `sl run_tests --fast tests/scripts/test_guard_module_resolve_1777.py tests/scripts/test_guard_node_preload_1552.py tests/scripts/test_guard_node_check_1504.py tests/scripts/test_guard_interp_run_693.py tests/scripts/test_guard_script_run_693.py --task T2`.

### T1 rolled loop replay · Complexity 6 · Est. context 65k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_while_cd_1776.py, tests/scripts/test_guard_cd_loop_1551.py
**Components:** 1
**LOC owned:** 130
**Tests:** fast
**Model:** opus
**Covers:** D1
**Consumes:** none (existing guard_judge code only)
**Produces:** none (a judge behaviour; no new public name)
**Review Focus:** deep, state: `test_loop_cd_up_blocks` (tests/scripts/test_guard_cd_loop_1551.py) stays exit 2 with `Blocked target: a.md`; `test_piped_loop_cd_up_blocks`; `test_function_with_loop_blocks`.
**Test code (contracts):** fixtures and helpers as tests/scripts/test_guard_cd_loop_1551.py (P has src/, .superlite/fleet/ and docs/; `_passes`, `_blocks`, `steps`). Passes (today 2 unless noted):
- `test_issue_while_passes`: `cd .superlite; while true; do printf x > a.md; break; done`.
- `test_until_passes`: `cd .superlite; until false; do printf x > a.md; break; done`.
- `test_and_chain_passes`: `cd .superlite && while true; do printf x > a.md; break; done`.
- `test_newline_passes`: `cd .superlite\nwhile true; do printf x > a.md; break; done`.
- `test_rolled_for_passes`: `cd .superlite; for f in $(cat list); do printf x > a.md; done`.
- `test_nested_passes`: `cd .superlite; while true; do for f in a b; do printf x > $f.md; done; break; done`.
- `test_body_cd_inside_passes`: `cd .superlite/fleet; while true; do printf x > a.md; cd ../fleet; break; done`.
- `test_write_after_while_passes`: `cd .superlite; while true; do echo hi; break; done; printf x > c.md`.
- `test_while_read_passes`: `cd .superlite; while read l; do printf x > a.md; done < in.txt`.
Blocks (exit 2, target as named):
- `test_no_cd_root_blocks`: `while true; do printf x > a.md; break; done`, `a.md`.
- `test_src_while_blocks`: `cd src; while true; do printf x > a.py; break; done`, `src/a.py`.
- `test_cd_up_after_loop_then_write_blocks`: `cd .superlite; while true; do cd ..; break; done; printf x > a.md`, `a.md`.
- `test_nested_inner_cd_blocks`: `cd .superlite; while true; do while true; do cd ../src; break; done; printf x > a.py; break; done`, `src/a.py`.
- `test_until_body_cd_blocks`: `cd .superlite; until false; do printf x > a.py; cd ../src; done`, `src/a.py`.
- `test_rolled_for_body_cd_blocks`: `cd .superlite; for f in $(cat list); do printf x > a.py; cd ../src; done`, `src/a.py`.
- `test_piped_loop_cd_up_blocks`: `cd .superlite/fleet; seq 2 | while read l; do printf x > a.md; cd ..; done`, exit 2.
- `test_function_with_loop_blocks`: `f() { while true; do printf x > a.md; break; done; }; cd .superlite; f; cd ..; f`, `a.md`.
- `test_no_fixed_point_blocks`: P/.superlite holds 14 nested folders `n/n/.../n`; `cd .superlite; while true; do cd n; printf x > a.md; done` exits 2.
- `test_steps_drop`: the `steps` counter on `cd .superlite; while true; do echo "$(grep x a.md)"; break; done` counts fewer steps than before the change; write the before count you measured as the bound, with a comment.
- tests/scripts/test_guard_cd_loop_1551.py: every test keeps its verdict; `test_trailing_cd_after_while_blocks` and `test_two_loops_block` stay exit 2; a target assert that changes is named in the report.
**Steps:** 1 failing tests, 2 run: FAIL, 3 measure the before numbers, 4 implement, 5 run: PASS, 6 after numbers
**Notes:** Research R1 (lead's copy at /home/max/github/superlite/.claude/worktrees/superlite-b5-coordinator-guard-misses/.superlite/research/R1.md) traces the false block: `_walk_text` (near :1176) walks the whole text again from `_union(start, st.dirs)`, so `cd .superlite` runs again from `.superlite`, lands on the missing `.superlite/.superlite` and keeps the root as a failed-cd folder. Suggested shape: in `_walk` (near :3289), where `_unroll` returns None for a `_loopy` segment outside the heads, find the matching `done` with `_unroll`'s depth scan and walk `segs[i:e+1]` again from `_union(header folders, folders at done)` until it stops growing (or jump back to the header inside the same `_walk`, restoring `depth_c`, `pend` and `skips` as they were at the header); keep `ctx.rolled` counting. Then make `_walk_text` widen `start` only when `func`. A shape the local replay cannot carry (block stdin from an enclosing group, a loop inside a pipeline) may keep the whole-text replay (D1.3). Report steps and CPU seconds (median of 5) of `test_steps_drop`'s command and of SIGHTING in tests/scripts/test_guard_loop_budget_1504.py before and after. Run `sl run_tests --fast tests/scripts/test_guard_while_cd_1776.py tests/scripts/test_guard_cd_loop_1551.py tests/scripts/test_guard_for_loop_289.py tests/scripts/test_guard_loop_budget_1504.py tests/scripts/test_guard_cd_mention_122.py tests/scripts/test_guard_folder_change_750.py --task T1`.

### T3 subprocess call line · Complexity 4 · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/guard_tools.py, skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_subprocess_line_1811.py
**Components:** 2
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Covers:** D3
**Consumes:** none (existing guard_judge and guard_tools code only)
**Produces:** none (a judge behaviour; no new public name)
**Review Focus:** encoding, state: `test_subprocess_import_still_blocks`: a `from subprocess import run` binding keeps the block; `test_def_and_subprocess_import_blocks`: a name bound by both `def` and `from subprocess import` keeps the block.
**Test code (contracts):** P has src/ and .superlite/scratch/; SD is a separate tmp folder. Each script is `.superlite/scratch/repro.py`, run as `python3 .superlite/scratch/repro.py d > .superlite/scratch/out 2>&1`; `.superlite/scratch/m.py` holds `import subprocess\n\n\ndef run(c):\n    subprocess.run(c)\n`. W is `Unresolved word: ? (from python3: subprocess program is not a string literal)`.
- `test_def_run_passes` (today 2, W): `import sys\n\n\ndef run(d):\n    print(d)\n\n\nrun(sys.argv[1])\n` exits 0.
- `test_def_call_passes` (today 2, W): `def call(a):\n    return a\n\n\nprint(call(1))\n` exits 0.
- `test_method_and_async_def_pass`: `class R:\n    def run(self, d):\n        return d\n\n\nasync def call(x):\n    return x\n\n\nprint(R().run(input()))\n` exits 0.
- `test_imported_run_passes` (today 2, W): `from m import run\nrun(input())\n` exits 0.
- `test_subprocess_import_still_blocks`: `from subprocess import run\nrun(input())\n` exits 2; stderr holds `Subprocess call: .superlite/scratch/repro.py:2: run(input())` and W on the next line.
- `test_def_and_subprocess_import_blocks`: `from subprocess import run\n\n\ndef run(d):\n    print(d)\n\n\nrun(input())\n` exits 2 with W.
- `test_unbound_run_blocks`: `run(input())\n` exits 2 with `Subprocess call: .superlite/scratch/repro.py:1: run(input())` and W.
- `test_direct_call_line_named`: `import subprocess\ncmd = input().split()\nsubprocess.run(cmd)\n` exits 2 with `Subprocess call: .superlite/scratch/repro.py:3: subprocess.run(cmd)` and W.
- `test_wrapper_inner_call_named`: `import subprocess\n\n\ndef run(c):\n    return subprocess.run(c)\n\n\nrun(input().split())\n` exits 2 with `Subprocess call: .superlite/scratch/repro.py:5: return subprocess.run(c)` and W.
- `test_argument_cause_line_named`: `import subprocess\nsubprocess.run(["cp", "a", input()])\n` exits 2 with `Subprocess call: .superlite/scratch/repro.py:2: subprocess.run(["cp", "a", input()])` and `Unresolved word: ? (from python3: subprocess argument 3 is not a string literal)`.
- `test_inline_code_line_named`: command `python3 -c 'import subprocess; subprocess.run(input())'` exits 2 with `Subprocess call: line 1: import subprocess; subprocess.run(input())` and W.
- `test_long_line_cut`: `import subprocess\nsubprocess.run(input() + "` then 90 `x` then `")\n` exits 2; the `Subprocess call:` line's text after `repro.py:2: ` is at most 80 characters.
- `test_write_block_has_no_call_line`: command `printf x > src/a.py` exits 2 with no `Subprocess call:` line.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** The bare-name pattern is `_CALLS["py"]` in guard_tools.py (near :2408, the lambda that returns `_why("subprocess program is not a string literal")`); `_sp_trust` (near :1893) shows a binding walk to copy. Record the call line in `_code1` (near :2983) when the first `_WHY` cause of the outermost code is set, using `_line_cause` (near :1491) for the cut; clear it where `targets()` resets `_WHY` (near :3145) and expose it as one function. guard_judge.py: `_code_run` (near :1308) knows the script path; `ctx.toolwhy` is set near :2243 and the `Unresolved word:` line is printed near :3596; print the new line before it. Run `sl run_tests --fast tests/scripts/test_guard_subprocess_line_1811.py tests/scripts/test_guard_tools.py tests/scripts/test_guard_interp_run_693.py tests/scripts/test_guard_import_alias_1276.py tests/scripts/test_guard_py_brief_names_1503.py --task T3`, plus every test file that greps for `subprocess program is not a string literal` (`grep -l` over tests/scripts).

**Probe entry:** none (the judge reads hook payloads; the Review Focus cases are named tests in T1, T2 and T3)

## Review Focus

Package guard (library / evaluator): deep, state, encoding, file. Specific risks: a loop replay that loses a folder a body can reach (a `cd ..` in a while body, a nested loop, a loop in a pipeline), a resolved module that hides the file node really runs (a .js next to a folder of the same name), a NODE_OPTIONS value the guard cannot read passing, a ruby or perl module found in the shell folder where the interpreter would not look, a `def` exemption that lets a real `subprocess.run` alias pass.

## Self-review

Coverage: D1 T1, D2 T2, D3 T3. No placeholders. T2 and T1 edit guard_judge.py after T3 (hard edges). Every task names its tests and exact outcomes.
