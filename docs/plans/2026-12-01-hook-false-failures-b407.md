# Superlite: hook false failures (B407: #1297, #1304)

**Goal:** a wrapper prefix alone (`maxapp remote`, `uv run`) no longer makes a command a hidden test run in `hooks/rewrite-test-runs` (#1297); `hooks/session-start` exits 0 with its bootstrap JSON when the launch folder was deleted (#1304).
**Architecture:** `rewrite-test-runs` learns, per project runner from test-cmd.json, whether it is a wrapper and what it wraps; the hidden-stdout and loop checks count a wrapper segment only when it holds a known runner or the configured inner command. `session-start` guards its return `cd` and skips the launch-folder reads when it cannot return. Two appended doc lines.
**Tech stack:** bash hooks (stock macOS bash 3.2 and bash 5), pytest through `sl run_tests`.
**Spec:** this file, section Design; issues #1297 #1304.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off
**Max chars:** 20000

Global constraints:
- Hooks run under stock macOS bash 3.2 and bash 5: no associative arrays, no `${v,,}`, no `mapfile`; an empty array is never expanded as `"${a[@]}"` under `set -u` without a length guard. Tests never name `/bin/bash` (test_hooks_bash32 lint): run hooks with `shutil.which("bash")`; check bash 3.2 by hand and say so in your report.
- Every new or changed line in `hooks/session-start` keeps the trailing `# O(...)` complexity comment its lines carry, and it starts no child process on a normal start (test_session_start_noforks_941: no subshell, no `$(...)`).
- Files other open batches own (never edit): everything outside docs/hooks.md, hooks/rewrite-test-runs, hooks/session-start and your own new test file. Existing tests stay green; an existing test file changes only when your task Owns it. An existing test whose verdict your change flips outside your Owns: stop and report NEEDS_CONTEXT with the test, the command and both verdicts. No version edits.
- docs/hooks.md is append-only: add lines at its end, never reorder, rewrite or delete existing ones.
- Verify with `sl run_tests --fast <your test files> --task Tn`, then once more with the existing test files your task's Notes name.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b407-hook-false-failures/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit, headless, tui

## Design

Ruling: #1297 (lead's): `load_project_runner` keeps its prefix rule (leading words up to the first flag, placeholder or quote; two words or a path) and also records, per prefix, whether it is a wrapper and its inner prefix. A prefix is a wrapper when it does not itself match `re_known` and the configured command continues past it with an inner command: walk the words after the prefix; a word starting with `-` is an option, and when it holds no `=` the next word (quoted or not) that does not start with `-` is its value; the first remaining word starts the inner command (one level of enclosing quotes removed). The prefix is a wrapper when that inner text holds a known runner core (`re_core` at a word boundary) or its own leading-word prefix (same rule) is non-empty; else it stays a plain runner with today's behaviour.
Ruling: #1297 (lead's): for a wrapper, the hidden-stdout check (`hidden_hit`'s project branch) counts a segment only when it starts with the prefix and the text after the prefix holds `re_core` at a word boundary (start, space, quote, `(`; ending at space, end, quote, `;&|)`), or, when the configured inner holds no `re_core`, the inner prefix at a word boundary. The loop check (`project_hit "$unq" loop`) counts a wrapper only when the prefix sits at a command position in `unq` and the raw command holds `re_core` or that inner prefix at a word boundary.
Ruling: #1297 (lead's): the isolate worker path (`project_hit` at the `iso=1` branch) is unchanged: the issue names the hidden and loop checks only; a worker's wrapped install on an isolate stack stays a separate question - cost if wrong: one follow-up.
Ruling: #1297 (lead's): a runner word anywhere after a wrapper counts (`maxapp remote pip install pytest >/dev/null` stays denied): a false deny costs one rephrase, a false pass hides a hung test run.
Ruling: #1304 (lead's): no subshell for the plugin root (#941 pins a fork-free start): the return is `cd -- "$OLDPWD" 2>/dev/null || cwd_gone=1`, and `cwd_gone=1` also when `$OLDPWD` is empty. With `cwd_gone=1` the hook skips the reads relative to the launch folder (project corrections, compact continuation), since it now sits in the plugin root and must not read the plugin's own files, and still prints the bootstrap JSON with exit 0.
Ruling: accept predicted 40.0 min - T3's docs wait for the code of T1 and T2 - a few minutes of wall time.
Ruling: #1304 (lead's): the second report shape (a launch folder whose `.superlite` holds only `inline-flow.json`) gets a startup test; T1 reproduces it first and fixes a second cause only when one shows.

```mermaid
flowchart LR
  TC[".superlite/test-cmd.json test, test_file"] --> LPR["load_project_runner: pp prefix, wrapper flag, inner prefix"]
  LPR --> HH["hidden_hit: stdout to /dev/null"]
  LPR --> LOOP["loop check: until/while"]
  LPR --> ISO["isolate worker path: unchanged"]
  SS["session-start: cd plugin root"] --> BACK{"cd back to launch folder"}
  BACK -- ok --> READS["corrections, compact continuation"]
  BACK -- gone --> SKIP["skip launch-folder reads"]
  READS --> OUT["bootstrap JSON, exit 0"]
  SKIP --> OUT
```

## File structure

- `hooks/session-start`: guarded return cd, `cwd_gone` skip (T1).
- `hooks/rewrite-test-runs`: wrapper-aware project runners for the hidden and loop checks (T2).
- `docs/hooks.md`: two appended lines (T3).

```mermaid
flowchart LR
  T1[session-start deleted folder]
  T2[rewrite wrapper runners]
  T3[docs lines]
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
  T2 rewrite-test-runs wrapper runners :t2, 0, 665s
  T3 docs lines for the hook fixes :t3, 665, 628s
  section lane 2
  T1 session-start deleted launch folder :t1, 0, 648s
```

critical path: T2 → T3 (21.5 min) · peak width 2 · predicted build 21.5 min · predicted total ≈ 40.0 min (target ✗ 11.0)

## Hooks

**Probe entry:** none (bash hooks; every case is a named test in its task)
Review Focus: cli; state (which segments count as a test run; which reads run after a failed cd), error (deleted launch folder, empty OLDPWD), compat (bash 3.2).

### T1 session-start deleted launch folder · Complexity 2 (O-1) · Est. context 30k
**Owns:** hooks/session-start, tests/scripts/test_session_start_gone_cwd_1304.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Review Focus:** `test_deleted_launch_folder_startup` (start the hook from a folder removed after the cd: exit 0, stdout one JSON object whose additionalContext holds "superlite" and "Project state:"); `test_deleted_launch_folder_compact` (same with source compact: exit 0, JSON); `test_deleted_launch_folder_skips_plugin_corrections` (a plugin copy whose docs/superlite/corrections.md holds `- PLUGIN-RULE`: its line is not in the context); `test_inline_flow_only_folder_startup` (cwd whose `.superlite/` holds only `inline-flow.json`, source startup: exit 0, JSON); `test_normal_start_unchanged` (an existing folder with docs/superlite/corrections.md `- KEEP-RULE`: that line is in the context).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- The bug: hooks/session-start:164 `cd -- "$OLDPWD"` under `set -e` (line 6). A deleted folder cannot be a subprocess cwd: start the hook through bash, `subprocess.run([BASH, "-c", 'cd "$1" && rmdir "$1" && exec "$0" "$2"', BASH, str(d), str(hook)], input=..., env=...)` so it inherits a removed cwd and a stale PWD; reuse the env helper shape of tests/scripts/test_session_start_noforks_941.py (`CLAUDE_PLUGIN_ROOT`, `HOME`, drop the fleet variables). The corrections case copies the hook and a minimal plugin tree (hooks/session-start, hooks/telemetry.sh, hooks/superlite-state.sh, skills/using-superlite/SKILL.md, package.json) into tmp_path.
- Also run: tests/scripts/test_session_start.py tests/scripts/test_session_start_noforks_941.py tests/scripts/test_session_start_corrections.py tests/scripts/test_session_start_project_dir_1116.py tests/scripts/test_session_start_roles.py tests/scripts/test_telemetry_set_eu_1036.py

### T2 rewrite-test-runs wrapper runners · Complexity 4 (O-1) · Est. context 45k
**Owns:** hooks/rewrite-test-runs, tests/scripts/test_rewrite_hidden_wrapper_1297.py
**Components:** 1
**LOC owned:** 130
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Review Focus:** with test-cmd.json `{"test": "maxapp remote --timeout 40 'uv run --group dev python -m pytest tests -q'", "test_file": "uv run --group dev python -m pytest {files} -q"}`: `test_wrapped_install_passes` (each of `maxapp remote --timeout 30 bun install --frozen-lockfile >/dev/null 2>&1 && bunx tsc -p tsconfig.json`, `maxapp remote --timeout 30 uv sync >/dev/null`, `uv run --group dev ruff check . >/dev/null 2>&1`: exit 0, stderr empty); `test_wrapped_runner_hidden_denied` (each of `maxapp remote --timeout 40 'uv run --group dev python -m pytest tests -q' >/dev/null`, `maxapp remote --timeout 40 uv run pytest -q >/dev/null 2>&1`, `maxapp remote 'bun install && bun test' >/dev/null`, `uv run --group dev python -m pytest tests >/dev/null`: denied); `test_wrapper_loop` (`until maxapp remote --timeout 40 'uv run pytest -q'; do sleep 5; done` denied; `until maxapp remote --timeout 30 curl -sf localhost:3000 >/dev/null; do sleep 2; done` passes); `test_unknown_inner_uses_configured_command` (test `maxapp remote --timeout 40 ./scripts/ci.sh`: `maxapp remote ./scripts/ci.sh >/dev/null` denied, `maxapp remote --timeout 30 bun install >/dev/null` passes); `test_plain_runner_unchanged` (test `./scripts/test.sh -q`: `./scripts/test.sh >/dev/null` denied; test `xcodebuild test -scheme App -destination 'platform=iOS Simulator,name=iPhone 16'`: `xcodebuild test -scheme App >/dev/null` denied).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:**
- Read: hooks/rewrite-test-runs:315-359 (`re_core`, `re_known`, `re_null`, `load_project_runner`), 418-454 (`project_hit`, `hidden_hit`), 663-683 (loop check). Keep `project_hit` as it is for the isolate worker path (lines 586-589); give the hidden and loop checks the wrapper narrowing through a new function or a third argument, parallel arrays beside `pp` (bash 3.2: no associative arrays).
- Tests: import `denied, proj, run` from test_rewrite_test_runs as tests/scripts/test_rewrite_hidden_quoted_635.py does; each case writes its own test-cmd.json.
- Also run: tests/scripts/test_rewrite_hidden_quoted_635.py tests/scripts/test_rewrite_test_runs.py tests/scripts/test_rewrite_isolate.py tests/scripts/test_rewrite_own_tests_779.py tests/scripts/test_rewrite_task_run_1071.py tests/scripts/test_rewrite_other_repo_565.py tests/scripts/test_rewrite_quoted_paths.py

### T3 docs lines for the hook fixes · Complexity 1 (O-1) · Est. context 20k
**Owns:** docs/hooks.md
**Components:** 1
**LOC owned:** 2
**Tests:** fast cmd=grep -q 'rewrite-test-runs`, wrapper runners (#1297)' docs/hooks.md && grep -q 'session-start`, deleted launch folder (#1304)' docs/hooks.md
**Model:** haiku
**Kind:** mechanical
**Review Focus:** `docs_lines_present`: both lines below are the last two lines of docs/hooks.md, verbatim; no other line changed (`git diff docs/hooks.md` shows only these two added lines).
**Steps:** 1 append the two lines, 2 run the cmd= check: PASS
**Notes:** Append exactly these two lines at the end of docs/hooks.md (after its current last line, no blank line in between):
`- \`rewrite-test-runs\`, wrapper runners (#1297): a project runner from test-cmd.json that wraps another command (\`maxapp remote --timeout 40 '<inner>'\`, \`uv run --group dev python -m pytest\`) counts for the hidden-output and loop checks only when the segment after the wrapper holds a known runner (pytest, vitest, npm test, go test, ...) or, when the configured inner command is no known runner, that command's leading words; \`maxapp remote --timeout 30 bun install >/dev/null\` passes. The isolate worker check is unchanged.`
`- \`session-start\`, deleted launch folder (#1304): when the hook cannot return to the launch folder after naming the plugin root (the folder was removed), it skips the launch-folder reads (project corrections, compact continuation) and still prints its bootstrap JSON with exit 0.`
