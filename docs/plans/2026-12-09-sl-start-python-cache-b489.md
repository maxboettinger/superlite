# B489: sl keeps one cached Python per folder and finds its script folder with builtins (#1529)

**Goal:** (1) `sl` and the coordinator guard's `find_py` keep one cached interpreter per `PATH|PWD|VIRTUAL_ENV` key (newest 32 lines), so a call in another folder no longer evicts the last folder's entry and re-probes; (2) `sl` computes its script folder with Bash builtins on the common path forms, with no `dirname` and no subshell.
**Architecture:** both readers share one file, `<cache_dir>/python`, now one `key<TAB>exe` line per key. `sl` (lines 122-141 today) and `hooks/block-coordinator-edits` `find_py` (lines 62-95) read it with a builtin `while read` loop and rewrite it atomically (temp file, `mv -f`). `sl` line 27 becomes builtin parameter expansion with the old `cd`/`dirname` line kept as a fallback for dotted, Windows and odd paths.
**Tech stack:** Bash 3.2+ (macOS /bin/bash) and Bash 5; pytest through `sl run_tests`.
**Spec:** issue #1529 (both sections); the Design section of this file.
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Edges:** hard

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/sl, hooks/block-coordinator-edits, tests/regression/test_guard_round2_hook.py, tests/scripts/test_guard_parity.py, tests/scripts/test_spawn_free.py, and new test files under tests/scripts/. Never edit guard_judge.py, guard_*.py, run_tests.py, testcmd.py, fleet*.py or any other file (other batches hold them).
- Cache file: `${SUPERLITE_CACHE_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/superlite}/python` (name unchanged: guard_judge.py and the hook protect it by that name). Key unchanged: `${PATH}|${PWD}|${VIRTUAL_ENV:-}`.
- Line format: `<key><TAB><exe><LF>`. The key is the text before the last TAB, exe the text after it. A line with no TAB is ignored (the old two-line format `exe\nkey\n` therefore reads as a miss and the next write replaces it). An entry matches when its key equals the current key; the first matching line from the top wins.
- Write: only when the exe holds no TAB and neither key nor exe holds a newline (otherwise run without caching). New content = the new line first, then the existing valid lines whose key differs, in file order, at most 31 of them (32 lines total; the bottom lines drop). Write to `$cache.$$`, then `mv -f` onto `$cache`; a failed write is silent and the tool still runs. A hit never rewrites the file.
- e.g. file before, PWD=/r/b: `P|/r/a|\t/usr/bin/python3\n` -> after a probe in /r/b: `P|/r/b|\t/usr/bin/python3\nP|/r/a|\t/usr/bin/python3\n`.
- e.g. file `P|/r/a|\t/no/such/python\nP|/r/b|\t/usr/bin/python3\n`, PWD=/r/a: the entry is not executable, so sl probes and writes `P|/r/a|\t<real>\nP|/r/b|\t/usr/bin/python3\n`.
- e.g. file `/usr/bin/python3\nP|/r/a|\n` (old format), PWD=/r/a: miss, probe, file becomes `P|/r/a|\t<real>\n`.
- The hook keeps its trust check: a matching exe is used only while it is `-ef` the file `command -v python3` or `command -v python` finds (hooks/block-coordinator-edits:75-77 today); `find_py nocache` skips the lookup and still writes.
- Keep every documented behaviour: `SUPERLITE_PYTHON` first, then the cache, then python3, python, `py -3`, `uv run --no-project python`; exit 3 with the same message when none works. Every edited `sl` line keeps a trailing `# O(...)` comment like its neighbours.
- Measure each performance change before and after, on the same machine, the same way (`hyperfine -N`; when hyperfine is missing, a Bash loop of 200 runs timed with `time`), with `SUPERLITE_CACHE_DIR` set to a fresh temporary folder; put both numbers and the machine name in your report.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b489-sl-start-python-cache/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

Today the cache holds one entry (`exe\nkey\n`). Any call whose key differs from the last call's (`sl -C <dir>`, task trees, worker trees, linked worktrees, two sessions in two folders) misses, probes (a second Python start) and evicts the other folder's entry, so alternating folders probe every time. PWD stays in the key because a folder's `.python-version` or `.venv` can change which `python3` runs.

New: one `key<TAB>exe` line per key, newest first, 32 lines at most (Global constraints). Both readers stop at the first matching line. Two writers at once may lose one new line (each rewrites from what it read); the cost is one later re-probe, and the `mv` keeps the file whole.

Ruling: the file keeps its name `python` (because guard_judge.py, the hook's cache_hit and three tests protect that path; a new name would need guard_judge.py, which another batch lists). An older `sl` copy still running reads a new file as a miss and writes its two-line form, which the new code reads as a miss: a re-probe while both versions run, nothing worse.
Ruling: 32 lines (the issue's "about 32"); a hit does not move its line (no write on the hot path).
Ruling: docs/tools.md stays as it is (its "It caches that interpreter, so each later call is one Python start" stays true, and B484's running plan owns that file).

Script folder: `here=${BASH_SOURCE[0]%/*}`; `[ "$here" = "${BASH_SOURCE[0]}" ] && here=.`; `case $here in /*) ;; .) here=$PWD ;; *) here=$PWD/$here ;; esac`; then, when `$here/` holds `//`, `/./`, `/../`, a backslash or a colon, the old line `here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"` runs instead.
Ruling: the fallback keeps `$here`, and so every tool's script path (`sys.argv[0]`, `__file__`), byte-identical to today's for every invocation form: a clean path is already what `cd X && pwd` prints, and only dotted (`<skill-dir>/../subagent-driven-development/scripts/sl`), Windows (`C:/...`) and root-folder forms pay one subshell (because the issue's three-line version would leave `..` in `__file__` and break `C:/` paths).

## Main diagram

```mermaid
flowchart LR
  SL["sl dispatcher"] -->|"read key line / write newest-first"| C[("cache_dir/python")]
  H["block-coordinator-edits find_py"] -->|"read key line, -ef check / write"| C
  SL -->|"exec cached exe"| PY["tool .py"]
  H -->|"run judge"| J["guard_judge.py"]
```

## File structure

- skills/subagent-driven-development/scripts/sl: script folder by builtins; per-key cache read and write; header comment lines 14-19 describe the per-key cache.
- hooks/block-coordinator-edits: `find_py` reads and writes the per-key cache; its comment (lines 56-61) says so.
- tests/scripts/test_sl_start_1529.py (new): sl folder and cache tests.
- tests/scripts/test_guard_python_cache_1529.py (new): hook cache tests.
- tests/scripts/test_python_cache_parity_1529.py (new): sl and hook share one file.
- tests/scripts/test_spawn_free.py, tests/regression/test_guard_round2_hook.py, tests/scripts/test_guard_parity.py: fixtures that write the old format move to the new one.

## Task graph

```mermaid
flowchart LR
  T1[sl folder and cache]
  T2[hook find_py cache]
  T3[sl and hook parity]
  %% taskgraph
  T1 --> T3
  T2 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 sl folder by builtins and per-key Pyt :t1, 0, 641s
  T3 sl and the hook share the per-key cac :t3, 641, 577s
  section lane 2
  T2 find_py reads and writes the per-key :t2, 0, 595s
```

critical path: T1 → T3 (20.3 min) · peak width 2 · predicted build 20.3 min · predicted total ≈ 41.2 min

## Section: dispatcher

### T1 sl folder by builtins and per-key Python cache · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/sl, tests/scripts/test_sl_start_1529.py, tests/scripts/test_spawn_free.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (existing sl tools: pool, incident, version)
**Produces:** none (shell launcher; the cache line format is in Global constraints)
**Review Focus:** `test_script_path_identical_for_every_form`; `test_alternating_folders_probe_once_each`; `test_tab_in_folder_name_hits`; `test_newline_in_folder_name_runs_uncached`
**Test code:** tests/scripts/test_sl_start_1529.py runs `bash <sl>` through subprocess with `SUPERLITE_CACHE_DIR=<tmp>/cache` and no `SUPERLITE_PYTHON` unless named (model the env on tests/scripts/test_spawn_free.py `_sl`):
- `test_script_path_identical_for_every_form`: with `SUPERLITE_PYTHON=<tmp>/fake.sh` (a script that prints `$1`), `sl pool` invoked as (a) the absolute path, (b) `skills/subagent-driven-development/scripts/sl` from the repo root, (c) `<ROOT>/skills/using-superlite/../subagent-driven-development/scripts/sl`, (d) `../skills/subagent-driven-development/scripts/sl` from `<ROOT>/docs`, (e) `./sl` from the scripts folder, (f) through a symlink `<tmp>/link -> <ROOT>` as `<tmp>/link/skills/subagent-driven-development/scripts/sl`: each prints exactly `<abs scripts>/pool.py`, where (f) keeps `<tmp>/link/...` (logical path, as today).
- `test_relative_sl_with_C_runs_in_dir`: from the repo root, `bash skills/.../sl -C <tmp> pool` with the fake Python prints `<ROOT>/skills/.../scripts/pool.py` and the fake sees cwd `<tmp>` (print `$PWD` too).
- `test_clean_path_runs_no_dirname`: PATH starts with `<tmp>/spy` holding a `dirname` script that logs and then runs the real one; forms (a), (b), (d), (e) log nothing; form (c) logs once.
- `test_version_by_relative_absolute_and_symlink`: `sl version` stdout's first line is `superlite <package.json version> at <physical ROOT>` for forms (a), (b) and (f).
- `test_alternating_folders_probe_once_each`: PATH starts with `<tmp>/spy/python3`, a script that appends a line to `<tmp>/probes` when `$1` is `-c` and then execs `sys.executable`; `sl pool --help` in A, B, A, B (cwd) leaves 2 probe lines and exit 0 each time; the cache file has exactly 2 lines, line 1 key `<PATH>|<B>|`, line 2 key `<PATH>|<A>|`, each exe executable.
- `test_cap_keeps_newest_32`: a cache of 40 lines `k<i>\t<sys.executable>` (i = 0..39, top to bottom); one call in A leaves 32 lines: line 1 key A, lines 2-32 are `k0`..`k30`.
- `test_old_two_line_format_is_a_miss`: cache `<sys.executable>\n<PATH>|<A>|\n`, call in A: 1 probe; file is exactly one line `<PATH>|<A>|\t<exe>`.
- `test_stale_entry_reprobes_and_keeps_others`: cache `<keyA>\t/no/such/python\n<keyB>\t<sys.executable>\n`, call in A: 1 probe; line 1 is key A with an executable exe; line 2 is the keyB line unchanged.
- `test_hit_does_not_rewrite`: after a first call in A, a second call in A leaves the file's inode and bytes unchanged and logs no probe.
- `test_tab_in_folder_name_hits`: folder `a\tb`: the first call probes, the second does not.
- `test_newline_in_folder_name_runs_uncached`: folder `a\nb`: exit 0, the tool runs, the cache file holds no line for it (absent or unchanged).
- `test_unwritable_cache_dir_still_runs`: `SUPERLITE_CACHE_DIR` under a file (not a folder): exit 0; no `python.<pid>` temp file anywhere in `<tmp>`.
- test_spawn_free.py `test_sl_caches_interpreter_and_recovers_from_stale_cache`: write the stale entry as `<key>\t/no/such/python` for the real key (PATH|cwd|VIRTUAL_ENV of the call) instead of the bare `/no/such/python` line, and assert the file's line for that key names the first exe again.
**Steps:** 0 measure before (unchanged tree): `hyperfine -N --warmup 3 'bash -c "cd docs && bash <abs sl> pool --help >/dev/null; cd ../hooks && bash <abs sl> pool --help >/dev/null"'` from the repo root and `hyperfine -N --warmup 5 'bash skills/subagent-driven-development/scripts/sl version'`, both with a fresh `SUPERLITE_CACHE_DIR`; 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 the same two measurements after; put both pairs of numbers and the machine name in your report.
**Notes:** read the cache with `while IFS= read -r line || [ -n "$line" ]; do ...; done < "$cache"` (builtins only, no subshell); match a line by its key = `${line%$'\t'*}` once it holds a TAB.

## Section: guard hook

### T2 find_py reads and writes the per-key cache · Complexity 3 (O-1) · Est. context 38k
**Owns:** hooks/block-coordinator-edits, tests/scripts/test_guard_python_cache_1529.py, tests/regression/test_guard_round2_hook.py, tests/scripts/test_guard_parity.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (the hook runs guard_judge.py, unchanged)
**Produces:** none (shell hook; the cache line format is in Global constraints)
**Review Focus:** `test_planted_line_for_key_is_not_trusted`; `test_real_python_line_serves_without_probe`; `test_probe_keeps_other_keys`
**Test code:** tests/scripts/test_guard_python_cache_1529.py drives the hook as tests/scripts/test_guard_parity.py `hook()` does (an active run in `proj`, a Bash payload `rm src/a.py` that reaches the judge), `SUPERLITE_CACHE_DIR=<tmp>/cache`, cwd and `PWD` set to the folder under test, `SUPERLITE_PYTHON` and `VIRTUAL_ENV` unset, and PATH starting with `<tmp>/bin` where `python3` is a symlink to `sys.executable`:
- `test_planted_line_for_key_is_not_trusted`: cache `<key>\t<which true>\n`; `rm src/a.py` exits 2; the key's line now names an exe that is `-ef` `<tmp>/bin/python3`.
- `test_real_python_line_serves_without_probe`: cache `<key>\t<tmp>/bin/python3\n<other>\t/x\n`; `rm src/a.py` exits 2 and `rm docs/plans/a.md` exits 0; the file's inode and bytes are unchanged (a hit never rewrites).
- `test_probe_keeps_other_keys`: cache `<keyA>\t<tmp>/bin/python3\n`; a call in folder B: file line 1 is key B, line 2 the keyA line unchanged.
- `test_old_format_is_rewritten`: cache `<tmp>/bin/python3\n<key>\n`: after one call the file is exactly one line `<key>\t<exe>`.
- `test_cap_keeps_newest_32`: 40 `k<i>\t<tmp>/bin/python3` lines, one call: 32 lines, line 1 the current key, lines 2-32 `k0`..`k30`.
- `test_nocache_still_writes`: the call path that runs `find_py nocache` (grep the hook for its caller) with a valid line for the key: the hook still answers, and the file afterwards holds exactly one line for the key.
- tests/regression/test_guard_round2_hook.py fixtures `fake_cache` and `test_a_cache_naming_the_real_python_still_serves`, and tests/scripts/test_guard_parity.py `test_fake_cached_python_is_not_trusted`: write `<key>\t<exe>\n` instead of `<exe>\n<key>\n`; the parity test asserts the key's line no longer names `true`.
**Steps:** 0 measure before (unchanged hook): `hyperfine -N --warmup 3` on one command that runs the hook on the `rm src/a.py` payload once with cwd A and once with cwd B (same `SUPERLITE_CACHE_DIR`, PATH as in the tests); 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 the same measurement after; put both numbers and the machine name in your report.
**Notes:** the hook may be run by macOS /bin/bash 3.2: no `mapfile`, no `${x@Q}`, no associative arrays. Keep the `-ef` loop over python3 and python unchanged. Comment lines 56-61 describe the per-key file.

## Section: shared file

### T3 sl and the hook share the per-key cache · Complexity 2 (O-1) · Est. context 30k
**Owns:** tests/scripts/test_python_cache_parity_1529.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (runs sl and the hook as programs)
**Produces:** none (tests only)
**Review Focus:** `test_hook_hits_a_line_sl_wrote`; `test_sl_hits_a_line_the_hook_wrote`
**Test code:** one `SUPERLITE_CACHE_DIR`, PATH starting with `<tmp>/bin/python3 -> sys.executable`, the hook driven as in T2's tests:
- `test_hook_hits_a_line_sl_wrote`: `sl pool --help` in folder A writes a line; the hook on `rm src/a.py` with cwd A exits 2 and leaves the file's inode and bytes unchanged.
- `test_sl_hits_a_line_the_hook_wrote`: the hook in A (empty cache) writes a line; `sl pool --help` in A exits 0 and leaves the file's inode and bytes unchanged.
- `test_both_keys_survive`: sl in A, then the hook in B: the file holds 2 lines, keys B then A.
**Steps:** 1 tests, 2 run: PASS (the code exists), 3 commit.

## Review Focus

Package dispatcher and guard hook: app type CLI and file I/O; categories file (the shared cache file, atomic replace, unwritable folder), state (two writers, old-format file, stale entry), encoding (TAB, newline, spaces and colons in folder names; Windows `C:/` paths keep the old line), protocol (every invocation form of sl keeps `$here` and the tool's script path byte-identical).
**Probe entry:** none (a Bash launcher and a hook; the tests run them as subprocesses)

## Self-review

Coverage: #1529 section 1 is T1 (sl) and T2 (hook), checked together by T3; section 2 is T1. No placeholders. No two parallel tasks share a file. T3's edges are real: its tests run both new readers.
