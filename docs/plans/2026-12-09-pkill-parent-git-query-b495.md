# B495: block-unsafe-kill lets `pkill -P $$` pass and reads git's query options as the end of a worker's git command (#1639, #1640)

**Goal:** `pkill -P $$ python3 2>/dev/null; true` and `pkill -P $$ -f <pattern>` pass block-unsafe-kill in bash mode while every other parent stays refused (#1639), and a fleet worker's `git --exec-path stash` passes while `git --exec-path=<dir> stash` stays refused (#1640).
**Architecture:** one new bash function `pkill_own_children` in hooks/block-unsafe-kill reads the words after `pkill` with an allow-list and the `pkill` branch of `judge_words` calls it (D1); the worker-git option loop of `judge_words` returns on git's query options (D2). docs/hooks.md describes both, plus the B498 doc follow-up (D3).
**Tech stack:** bash 3.2 builtins only (hooks/block-unsafe-kill header); tests are pytest files that run the hook through `bash` with a JSON payload on stdin; `sl run_tests`.
**Spec:** this document, sections D1, D2 and D3 (issues #1639, #1640).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: hooks/block-unsafe-kill, docs/hooks.md, and the two new test files tests/scripts/test_block_unsafe_kill_pkill_parent_1639.py and tests/scripts/test_block_unsafe_kill_git_query_1640.py. No other file.
- Standing note from main (copy into every brief): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b495-unsafe-kill-pkill-exec-path/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.
- The hook stays bash 3.2 and builtins only: no subshell, no external command (each spawn costs about 250 ms on Windows). It sets `shopt -s nocasematch` for the whole run; D1's option letters are case-sensitive, so `pkill_own_children` turns `nocasematch` off for its scan and back on before every return.
- Every existing test of the hook stays green (tests/scripts/test_block_unsafe_kill*.py, test_kill_shared.py, test_researcher_bash_hook_987.py, test_telemetry_*_933.py, tests/bench/test_guard_replay_*_1533.py); a pinned verdict the task flips is named in its report.

## Design

### Understanding

#1639: `pkill` and `killall` block at command position in every form (`judge_words`, `pkill | killall) block ;;`). With `-P $$` pkill matches only children of the shell that runs the command, which in a harness Bash call is that call's own shell. Max approved loosening this form on 2026-12-09 (issue body). The lexer hands `$$` and `"$$"` to `judge_words` as the word `$$`; `${$}` becomes `$_`.

#1640: the worker-git loop skips every word that starts with `-` and takes the next non-option word as the subcommand. git's `handle_options` exits (`--exec-path` without `=`, `--html-path`, `--man-path`, `--info-path`) or turns the option into the `version` or `help` command (`--version`, `-v`, `--help`, `-h`) before any later word runs as a subcommand.

### D1 `pkill -P $$` (#1639)

1. Bash mode only. PowerShell mode keeps blocking every `pkill` (`$$` is PowerShell's last token of the previous line). `killall`, `taskkill /IM` and `Stop-Process -Name` are unchanged.
2. `pkill_own_children WORDS...` (the words after `pkill`) returns 0 only when all of these hold, with case-sensitive matching:
   - at least one parent option, and every parent option's value is exactly `$$`: `-P $$`, `-P$$`, `--parent $$`, `--parent=$$`. Any other value (`1`, `$X`, `$PPID`, `$$1`, `$$,1`, `1,$$`, a missing value) returns 1. Repeated `-P $$` is fine; macOS pkill joins repeated `-P` lists, so `-P $$ -P 1` returns 1.
   - the first word may be a signal: `-` and digits (`-9`), or `-`, an optional `SIG`, and a signal name from HUP INT QUIT ILL TRAP ABRT IOT EMT FPE KILL BUS SEGV SYS PIPE ALRM TERM URG STOP TSTP CONT CHLD CLD TTIN TTOU IO POLL XCPU XFSZ VTALRM PROF WINCH INFO USR1 USR2 PWR, upper or lower case (both pkills compare signal names without case). A signal word anywhere else returns 1 unless it also passes the flag rule.
   - every other option is a cluster of the letters `a e f i l n o x A H I L` (`-f`, `-fx`), or one of `--full`, `--exact`, `--ignore-case`, `--newest`, `--oldest`, `--echo`, `--signal=X`, `--signal X`. None of these letters takes a value in macOS/BSD or procps pkill, so no allowed word can swallow a following `-P`. Every other option returns 1: `-v`, `--inverse` (they invert the match to every process that is not a child), and every value option (`-F`, `-u`, `-g`, `-t` ...), since its value could be the `-P` word.
   - options come before the first pattern word. macOS pkill stops option parsing at the first non-option word, so in `pkill sleep -P $$` the `-P $$` are patterns; a word starting with `-` after a pattern word returns 1. After `--` every word is a pattern and the scan ends.
3. The `pkill` branch of `judge_words`: bash mode, no `xargs` or `watch` wrapper before it (they add, substitute or re-split words at run time), and `ps_check pkill_own_children` on the words after an optional signal word returns 0, then `return 0`; otherwise `block`. A word other than the exact parent value `$$` that holds a `$` (a variable or a substitution, which may expand to an option) returns 1. Signal names: only those both macOS and Linux know (no IOT, EMT, CLD, POLL, PWR, INFO).
4. The bash-mode block message gains one sentence after the `kill \$pid.` sentence: `To end the children of this call's shell: pkill -P \$\$ <pattern>.` The PowerShell message is unchanged.

### D2 git query options (#1640)

1. In the worker-git option loop, the words `--exec-path`, `--html-path`, `--man-path`, `--info-path`, `--version`, `--help`, `-h` and `-v` make `judge_words` `return 0` (no subcommand runs). `--exec-path=<dir>` keeps falling into `-*`, so `git --exec-path=<dir> stash` stays refused. A value option before them keeps eating its next word (`git -C --version stash` reads `--version` as the folder and still blocks). `--shallow-file` and `--attr-source` join the value options (git reads a separate value word for both).

### D3 docs/hooks.md

1. The `block-unsafe-kill` bullet (line 11) gains one sentence: bash mode lets `pkill -P $$` pass (#1639) with the D1.2 rules in short, PowerShell keeps blocking `pkill`; the block message names `pkill -P $$ <pattern>`.
2. The worker-git bullet (line 13) gains one sentence: git's query options end the scan (#1640) with D2's list, and `--exec-path=<dir>` stays refused.
3. B498 follow-up: a new bullet right after the `block-coordinator-edits`, brief-generator scripts (#1503, #1504) bullet, describing B498's two shipped guard changes (#1551, #1552): a text whose loops are all `for` loops the walk unrolled is walked once (a `cd` in a loop body stays conditional; a `while`, `until` or `select` loop after a `cd` is still judged from the folder before the `cd`), and `node`, `nodejs` and `bun` get one option scan whose `-r`/`--require`, then `--import`, `--loader` and `--preload` modules are judged like a script (a URL value other than `node:` is unknown, a package name passes; `-C`, `--env-file`, `--input-type` and `--title` values are no script). Check each claim against skills/subagent-driven-development/scripts/guard_judge.py (`_walk_text`, `_js_args`) before writing it; write what the code does.

Ruling: `-P$$` and `--parent[=]$$` pass like `-P $$`; a cluster that holds `P` (`-fP $$`) blocks (lead's ruling; a short allow-list keeps the misread risk at zero).
Ruling: `-h` and `-v` join the issue's list of git query options: git's `handle_options` turns them into `help` and `version` like `--help` and `--version`, and an older git that lacks `-v` exits with a usage error, so no subcommand runs either way (lead's ruling).
Ruling: adjacent fix: the B498 doc follow-up bullet (D3.3) ships here, since docs/hooks.md is this batch's file (lead's ruling).
Ruling: one task: both changes edit the same hook and doc lines, and the whole change is under 200 lines (lead's ruling).
Ruling: plan pass (astra, sol) fixed in T1 before its commit: `--shallow-file`/`--attr-source` values, pkill behind `xargs`/`watch`, words holding `$`, `ps_check` for nocasematch, `--signal` tests, procps-only long forms named in the docs; rejected: astra-4 (a quoted `$$` makes pkill exit with a usage error), astra-6 and sol-5 (moot), sol-3 (pre-existing word-splitting class) (lead's ruling).
Ruling: globs, brace lists and a changed IFS are not judged: pkill patterns are regexes full of `*`, `?`, `[` and `{`, and the lexer drops quotes, so refusing them would block `pkill -P $$ -f 'node.*server'`; a file named like an option is no mistake an agent makes (lead's ruling).
LAYERS: unit headless

## Main diagram

```mermaid
flowchart LR
  P["hook payload"] --> L["lexer: simple commands"]
  L --> J["judge_words"]
  J -->|pkill| O["pkill_own_children (D1)"]
  O -->|"1"| B["block: kill-pattern"]
  J -->|"git, worker"| G["option loop (D2)"]
  G -->|"checkout, restore, stash"| BG["block_git: worker-git"]
```

## File structure

- hooks/block-unsafe-kill: `pkill_own_children`, the `pkill` branch, the bash block message, the worker-git option loop.
- docs/hooks.md: D3.
- tests/scripts/test_block_unsafe_kill_pkill_parent_1639.py: D1 tests.
- tests/scripts/test_block_unsafe_kill_git_query_1640.py: D2 tests.

## Task graph

```mermaid
flowchart LR
  T1[pkill parent and git query options]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 pkill parent and git query options :t1, 0, 1181s
```

critical path: T1 (19.7 min) · peak width 1 · predicted build 19.7 min · predicted total ≈ 52.6 min

## Hook (CLI)

### T1 pkill parent and git query options · Complexity 4 · Est. context 45k
**Owns:** hooks/block-unsafe-kill, docs/hooks.md, tests/scripts/test_block_unsafe_kill_pkill_parent_1639.py, tests/scripts/test_block_unsafe_kill_git_query_1640.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Model:** sonnet
**Covers:** D1, D2, D3
**Consumes:** none (existing hook code only)
**Produces:** none (a hook behaviour; no new public name)
**Review Focus:** protocol (option parsing), state (nocasematch restored): `test_inverse_blocks`: `pkill -v -P $$ sleep` exits 2; `test_value_option_swallows_parent_blocks`: `pkill -F -P $$ sleep` exits 2; `test_parent_after_pattern_blocks`: `pkill sleep -P $$` exits 2; `test_nocasematch_restored`: `pkill -P $$ x; taskkill /IM node.exe` exits 2 (the later `/IM` still matches the lower-case pattern `/im`).
**Test code (contracts):** both files copy the `run` helper and the `fake_ps` fixture of tests/scripts/test_block_unsafe_kill_git_889.py (bash found as there, payload `{"tool_name": tool, "tool_input": {"command": command}}`, env without `SUPERLITE_FLEET_*` unless a test adds the worker env `{"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_ROLE": "fixer"}`). Pass is exit 0 with empty stderr; block is exit 2.
test_block_unsafe_kill_pkill_parent_1639.py:
- `test_own_children_pass` (parametrized, Bash): exit 0 for `pkill -P $$ python3 2>/dev/null; true` (the logged form), `pkill -P $$`, `pkill -P $$ -f 'node server.js'`, `pkill -f -P $$ server`, `pkill -9 -P $$ python3`, `pkill -TERM -P $$ -x sleep`, `pkill -sigkill -P $$ x`, `pkill -P "$$" sleep`, `pkill -P$$ sleep`, `pkill --parent $$ sleep`, `pkill --parent=$$ sleep`, `pkill -P $$ -P $$ sleep`, `pkill -P $$ -- -dash-name`, `sleep 30 & pkill -P $$ sleep`, `sudo pkill -P $$ x`, `bash -c 'pkill -P $$ x'`, `/usr/bin/pkill -P $$ x`. Also exit 0 for `pkill -P $$ x` with tool `Monitor`.
- `test_other_parents_block` (parametrized): exit 2 and `kills processes by name or pattern` in stderr for `pkill -P 1 python3`, `pkill -P 1`, `pkill -P 4242 sleep`, `pkill -P "$X" sleep`, `pkill -P $PPID sleep`, `pkill -P ${$} sleep`, `pkill -P $$1 sleep`, `pkill -P $$,1 sleep`, `pkill -P 1,$$ sleep`, `pkill -P $$ -P 1 sleep`, `pkill -P`, `pkill python3`, `pkill -f python3`, `pkill -p $$ sleep`.
- `test_misread_forms_block` (parametrized): exit 2 for `pkill -v -P $$ sleep`, `pkill -fv -P $$ sleep`, `pkill --inverse -P $$ sleep`, `pkill -F -P $$ sleep`, `pkill -u -P $$ sleep`, `pkill -f -int -P $$ sleep` (a later `-int` is `-i -n -t <tty>` on macOS), `pkill sleep -P $$`, `pkill -P $$ sleep -v`, `pkill -fP $$ sleep`.
- `test_unchanged_blocks` (parametrized): exit 2 for Bash `killall node`, Bash `taskkill /IM node.exe`, PowerShell `Stop-Process -Name node`, PowerShell `pkill -P $$ x`.
- `test_nocasematch_restored`: as in Review Focus.
- `test_block_message_names_pkill_parent`: `pkill -f server` exits 2 and stderr holds `To end the children of this call's shell: pkill -P $$ <pattern>.`; with tool PowerShell, `Stop-Process -Name node` stderr does not hold `pkill -P`.
- `test_docs_name_pkill_parent`: the docs/hooks.md line starting ``- `block-unsafe-kill`: always on`` holds `` `pkill -P $$` `` and `(#1639)`.
test_block_unsafe_kill_git_query_1640.py (worker env):
- `test_query_options_pass` (parametrized): exit 0 for `git --exec-path stash`, `git --exec-path`, `git --version stash`, `git --help stash`, `git -h stash`, `git -v checkout main`, `git --html-path restore a`, `git --man-path stash`, `git --info-path checkout x`, `git -C libexec/git-core --exec-path stash`, `git --no-pager --version stash`.
- `test_subcommand_still_blocks` (parametrized): exit 2 and `fleet workers never run git checkout` in stderr for `git --exec-path=libexec/git-core stash`, `git --exec-path=libexec/git-core -C d checkout main`, `git --git-dir --exec-path stash`, `git -C --version stash`, `git stash --exec-path`.
- `test_docs_name_git_query_options`: the docs/hooks.md line holding `(#889)` also holds `` `--exec-path` `` and `(#1640)`.
**Steps:** 1 failing tests, 2 run: FAIL (`sl run_tests --fast <the two files>`), 3 implement D1 and D2, 4 run: PASS, 5 docs D3, 6 run the two new files plus tests/scripts/test_block_unsafe_kill.py, test_block_unsafe_kill_git_889.py, test_block_unsafe_kill_ps_1376.py and test_kill_shared.py
**Notes:** `pkill_own_children` declares its loop variables `local`; it gets the words as `"${a[@]:i+1}"`. Turn nocasematch off with `shopt -u nocasematch` at its start and `shopt -s nocasematch` before each `return`. The signal-name test of the first word may run before that switch, or match both cases explicitly. Keep the existing pinned block-message sentences (#830, #841, #1439) byte-identical; add D1.4's sentence after `kill \$pid.`. The `pkill | killall)` case becomes two cases. A worker session runs the installed hook, not this tree's: run the new hook only through pytest.
**Probe entry:** none (a PreToolUse hook script; its cases are named tests above)

## Review Focus

Package hook (CLI, a bash PreToolUse hook): protocol (pkill and git option parsing), state (`nocasematch`). Risks: a form that passes the hook but kills processes outside the calling shell's children (an inverted match, a `-P` read as an option value or as a pattern, a parent list holding another PID); a query option that ends the scan while git still runs the subcommand.

## Self-review

Coverage: #1639 D1 (T1), #1640 D2 (T1), docs D3 (T1). No placeholders. One task, so no Consumes/Produces seams. Running-app checks: none (no app).
