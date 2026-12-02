# B438: an --env full run is no suite verdict; -- ARGS reach a remote wrapper's word (#1413)

**Goal:** `sl run_tests --full --env K=V` no longer counts as the suite verdict (no unit stamp, no test-summary-full.json, a result-line clause says so), and `run_tests -- ARGS` on a `maxapp remote` command puts ARGS inside its one quoted command word, refusing (exit 2) a command it cannot rewrite.
**Architecture:** run_tests.py only. Part 1: a pure `env_keys(a)` names the caller's `--env` keys; a full run with any writes summary mode `env` (and the `.latest` pointer, the ledger line and telemetry with it), so every `mode == "full"` consumer (pt_review, finish, golden_seal, report, backlog_run's fallback, FULL_COPY) skips it; no unit snapshot is taken; `summary_line` adds the clause. Part 2: a pure `remote_args(command, args)` rewrites the remote command word in place (sharing the word-locating code with `remote_env`); `run_other` calls it where it called `with_args`.
**Tech stack:** Python 3 stdlib (shlex, re, argparse), pytest via `sl run_tests`.
**Spec:** .superlite/spec-1413.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Read first:** skills/subagent-driven-development/scripts/run_tests.py (only: write_summary ~1135-1200, summary_line ~812, start_background ~708, unit_snapshot ~1850, finish_run ~3724, base_skips ~2231, remote_env ~2316, with_args ~1611, run_other ~2638-2690, main's `--env` parse ~1990), tests/scripts/test_run_tests_env_remote_1405.py (fake maxapp fixture), tests/scripts/test_run_tests_unit_stamp.py (unit stamp fixture)

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/run_tests.py and the two new test files below. Never edit docs/tools.md, testcmd.py, finish.py, pt_review.py, backlog_run.py or any other file (a doc row is a Follow-up line).
- `maxapp remote` (max-core tools/maxapp-remote:211-226) stops option parsing at its first non-option word, runs one command word verbatim through `bash -lc` remotely, `%q`-joins several words (so `'cmd' -k x` becomes the program name `cmd`), and runs the `.maxapp` `ci` key with none.
- The new summary mode is the literal `"env"` (one `\w+` word: finish.py's ledger regex `tests\s+(\w+)\s+passed=` reads it as a non-full mode).
- Keep every existing test green, B436's tests/scripts/test_run_tests_env_remote_1405.py included.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b438-run-tests-an-env-full-run-counts-as/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Part 1. R1 (.superlite/research/R1.md) found eight consumers that read any summary with `mode == "full"` as the full-run verdict (pt_review `_full_ran`, `stale_in_run`, `full_and_newer`, `newest_summary_path`; finish.py `packet_lines` and the progress.md `- tests full` ledger line; golden_seal; report; backlog_run's fallback; run_tests `base_skips`). Dropping only the stamp and the copy would leave them counting it, so the run's written mode changes instead; the run's internal `label` stays `full` (lock gate, verified incidents, run_min prediction).

Ruling: [scope] an --env full run writes summary mode `env` (summary, `.latest` pointer, ledger `- tests env ...`, telemetry), with `"env": [keys]`, besides the asked no-stamp and no-copy (because every mode-full consumer then skips it from run_tests.py alone, and several of those files are other batches') (lead's ruling).
Ruling: only the caller's `--env` keys count (`env_keys(a)`, from the `--env` list; none for a `--record` run); test-cmd.json `env` and NAME=value words of the test command never change the mode (because the issue says a variable named in the test command itself is not affected) (lead's ruling).
Ruling: adjacent fix: a green --env full run passes `full=False` to resolve_passed, so it closes no failure as "the full suite passed" (because tests the variable skipped never passed) (lead's ruling).
Ruling: `--base-skips` reads the newest `env` summary when given `--env`, else the newest `full` one (because B436 passes `--env` to its base run, so the comparison stays like for like) (lead's ruling).
Ruling: a fast run with `--env` keeps mode `fast` and gets the `env` key but no clause (because a fast run is no verdict anyway) (lead's ruling).

Part 2. `remote_args(command, args)`: a local command, or no args, returns `(with_args(command, args), "")` unchanged. A `maxapp remote` command: locate the one command word as `remote_env` does (options, one `--`, then exactly one word, located in place); inner = `with_args(word, args)` (xcodebuild segments, else before the first single pipe, else the end). End placement: glue `shlex.quote(" " + shlex.join(args))` to the word's text as written (dropping the quote pair between when the text ends in `'`), so its own quoting and local expansions stay. Middle placement: only when the word's text is a plain single-quoted literal (`'<word>'`, no `'` inside), replaced by `shlex.quote(inner)`. Every rewrite must shlex-split to the head words plus `[inner]`, else refuse. Refusal reasons as `remote_env`'s: no command word, N words, cannot be rewritten in place.

Ruling: the refusal text is `-- <args> cannot reach the maxapp remote command: <why>; give test-cmd.json the form maxapp remote [options] '<command>' so run_tests puts them inside it (#1413)`, exit 2 through usage_error (lead's ruling).
Ruling: `remote_args` runs first in run_other (before remote_junit and the --env prefix), so `--env K=V -- -k x` gives `'K=V <command> -k x'` (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  CLI["--env K=V"] --> EK["env_keys(a)"]
  EK -->|"keys and full"| WS["write_summary: mode env, env key, no -full copy"]
  EK --> PTR["start_background pointer mode env"]
  EK --> NS["no unit snapshot, resolve_passed full=False"]
  WS --> SL["summary_line: --env K: not the suite verdict"]
  ARGS["-- ARGS"] --> RA["remote_args(command, args)"]
  RA -->|"remote word"| RW["maxapp remote ... 'cmd ARGS'"]
  RA -->|"refusal"| U["exit 2 usage_error"]
  RE["remote_env (shared word locator)"] --- RA
```

## File structure

- skills/subagent-driven-development/scripts/run_tests.py: `ENV_MODE`, `env_keys`, mode and key in write_summary, pointer, ledger, telemetry, unit snapshot, resolve_passed call, base_skips choice, summary_line clause, stderr line, docstring (T1); `remote_args`, the shared word locator, run_other call, docstring (T2).
- tests/scripts/test_run_tests_env_verdict_1413.py: T1's tests.
- tests/scripts/test_run_tests_remote_args_1413.py: T2's tests.

## Task graph

```mermaid
flowchart LR
  T1[env run no verdict]
  T2[remote args inside word]
  %% taskgraph
  T1 --> T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 env run no verdict :t1, 0, 449s
  T2 remote args inside word :t2, 449, 443s
```

critical path: T1 → T2 (14.9 min) · peak width 1 · predicted build 14.9 min · predicted total ≈ 27.4 min

## Run tests

### T1 env run no verdict · Complexity 3 (O-1) · Est. context 45k
**Owns:** tests/scripts/test_run_tests_env_verdict_1413.py
**Also-touches:** skills/subagent-driven-development/scripts/run_tests.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 170 LOC, fast tests)
**Covers:** 1, 3
**Consumes:** run_tests.write_summary(path, mode, counts, failures, seconds, ...) (existing) · run_tests.summary_line(data: dict) -> str (existing) · run_tests.unit_snapshot(a, label) (existing) · run_tests.base_skips(a) -> int (existing)
**Produces:** run_tests.env_keys(a) -> list[str] · run_tests.ENV_MODE: str
e.g. env_keys(argparse.Namespace(env=["A=1", "B=2", "A=3"], record=False)) -> ["A", "B"]
e.g. env_keys(argparse.Namespace(env=["SNAPSHOT_TESTING_RECORD=all"], record=True)) -> []
e.g. summary_line({"mode": "env", "env": ["SUPERLITE_REAL"], "passed": 5, "failed": 0, "skipped": 297}) -> "tests (env): 5 passed, 0 failed, 297 skipped; --env SUPERLITE_REAL: not the suite verdict"
**Review Focus:** state: `test_full_run_with_env_writes_mode_env_and_no_full_copy`, `test_full_run_with_env_takes_no_unit_stamp`, `test_config_env_full_run_still_counts`, `test_background_env_full_run_pointer_and_wait_line`, `test_green_env_full_run_closes_no_failure`; contract: `test_env_keys_names_the_callers_keys`, `test_summary_line_env_clause`, `test_base_skips_picks_the_env_run`
**Test code (contracts):** tests/scripts/test_run_tests_env_verdict_1413.py, fixtures as in test_run_tests_unit_stamp.py (git repo with the real scripts/test_layers.py and layer_store.py, one passing test, run_tests as a subprocess with SUPERLITE_STATE_DIR and SUPERLITE_FLEET_* dropped):
- `test_env_keys_names_the_callers_keys`: the two `env_keys` examples above; `env=[]` -> `[]`.
- `test_summary_line_env_clause`: the summary_line example above exactly; `{"mode": "full", "passed": 5, "failed": 0, "skipped": 12}` -> `"tests (full): 5 passed, 0 failed, 12 skipped"`; `{"mode": "fast", "env": ["K"], "passed": 1, "failed": 0}` -> `"tests (fast): 1 passed, 0 failed"`; two keys -> clause `--env A, B: not the suite verdict`; the clause comes before `; error: ...` when both are present.
- `test_full_run_with_env_writes_mode_env_and_no_full_copy`: `--full --env K=1` exits 0; `.superlite/test-summary.json` has `mode == "env"`, `env == ["K"]`; `.superlite/test-summary-full.json` does not exist; progress.md (the ledger) has a line starting `- tests env passed=1`; stderr has `run_tests: --env K: not the suite verdict (no unit stamp, no test-summary-full.json) (#1413)`.
- `test_full_run_with_env_takes_no_unit_stamp`: `--full --env K=1` exits 0, stderr lacks `unit layer stamped`, `test_layers.py status` unit line starts `unit stale`; then plain `--full` stamps (`unit green`).
- `test_config_env_full_run_still_counts`: test-cmd.json `{"language": "python", "test": "<sys.executable> -m pytest tests -q -p no:cacheprovider", "env": {"CFG": "x"}}`, plain `--full`: mode `full`, no `env` key, test-summary-full.json written.
- `test_background_env_full_run_pointer_and_wait_line`: `--full --background --env K=1`: the `.latest` pointer JSON (run_tests.pointer_path) has `mode == "env"`; `--wait <path>` exits 0 and its last stdout or stderr summary line ends `; --env K: not the suite verdict`.
- `test_green_env_full_run_closes_no_failure`: seed one open run_tests test-failure incident as test_run_tests_close_incidents.py does; a green `--full --env K=1` leaves it open (no `fixed: the full suite passed` entry); a plain green `--full` then closes it.
- `test_base_skips_picks_the_env_run`: with `.superlite/test-summary.json` mode `env` naming skipped id A and `test-summary-<id>.json` mode `full` naming skipped id B (both no error), the helper base_skips uses picks A when `--env` is given and B without (test through a small pure helper `full_for_base(runs: list[dict], env: bool) -> dict | None` that base_skips calls: first run with mode `env` when env else `full`, and no `error`).
**Steps:** 1 write the tests, 2 run: FAIL (record the red summary line), 3 implement, 4 run: PASS, then the 1405 and unit-stamp tests.
**Notes:** `env_keys` reads the raw `--env` list (`a.env`, items `K=V`, key before the first `=`, order kept, duplicates once), so record's own `SNAPSHOT_TESTING_RECORD` entries and test-cmd.json env never count. write_summary rewrites `mode` `full` -> `env` right after its `record` rewrite (a module global set in main, as RECORDING is), so FULL_COPY's `mode == "full"` check skips it. The pointer gets `env` but `write_run_meta` keeps `full` (prediction). Skip `unit_snapshot` (no snapshot) for an env run.

### T2 remote args inside word · Complexity 3 (O-1) · Est. context 42k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_remote_args_1413.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 150 LOC, fast tests)
**Covers:** 2, 3
**Consumes:** run_tests.with_args(command, args) -> str (existing) · run_tests.remote_env(command: str, env: dict) -> tuple[str, str] (existing) · testcmd.is_remote_command(command: str) -> bool (existing) · run_tests.usage_error(a, label, reason) -> int (existing)
**Produces:** run_tests.remote_args(command: str, args: list[str]) -> tuple[str, str]
e.g. remote_args("maxapp remote --timeout 40 'uv run pytest tests -q'", ["-k", "name"]) -> ("maxapp remote --timeout 40 'uv run pytest tests -q -k name'", "")
e.g. remote_args("uv run pytest tests", ["-k", "x"]) -> ("uv run pytest tests -k x", "")
e.g. remote_args("maxapp remote --timeout 40", ["-k", "x"]) -> ("maxapp remote --timeout 40", "-- -k x cannot reach the maxapp remote command: it has no command word, so maxapp runs the .maxapp ci command; give test-cmd.json the form maxapp remote [options] '<command>' so run_tests puts them inside it (#1413)")
**Review Focus:** shell quoting and protocol: `test_remote_args_go_inside_the_quoted_word`, `test_remote_args_quote_values`, `test_remote_args_before_an_inner_pipe`, `test_remote_args_keep_double_quoted_text`, `test_remote_args_refuse_no_command_word`, `test_remote_args_refuse_several_words`, `test_remote_args_leave_local_commands`; CLI: `test_passthrough_reaches_one_remote_word`, `test_env_and_passthrough_share_the_word`, `test_unknown_wrapper_shape_exits_2_and_runs_nothing`
**Test code (contracts):** tests/scripts/test_run_tests_remote_args_1413.py, the fake `maxapp` of test_run_tests_env_remote_1405.py (logs each argv word on its own line to $FAKE_LOG, runs its last word with sh) on PATH:
- `test_remote_args_go_inside_the_quoted_word`, `test_remote_args_leave_local_commands`, `test_remote_args_refuse_no_command_word`: the three examples above exactly.
- `test_remote_args_quote_values`: `remote_args("maxapp remote 'pytest tests -q'", ["-k", "a and b"])`: `shlex.split(new)[-1] == "pytest tests -q -k 'a and b'"`, why `""`.
- `test_remote_args_before_an_inner_pipe`: `remote_args("maxapp remote 'pytest tests -q | tee out.log'", ["-x"])`: `shlex.split(new) == ["maxapp", "remote", "pytest tests -q -x | tee out.log"]`.
- `test_remote_args_keep_double_quoted_text`: `remote_args('maxapp remote "pytest $DIR -q"', ["-x"])`: `new.startswith('maxapp remote "pytest $DIR -q"')` (the word's text as written, so the local shell still expands `$DIR`) and `shlex.split(new)[-1] == "pytest $DIR -q -x"`.
- `test_remote_args_refuse_several_words`: `remote_args("maxapp remote --timeout 40 pytest tests", ["-x"])`: command unchanged, why contains `its command is 2 words, not one quoted word`.
- `test_passthrough_reaches_one_remote_word`: test-cmd.json test `maxapp remote --timeout 40 '<sys.executable> -m pytest tests -q -p no:cacheprovider'`, lock false, two passing tests `test_plain` and `test_other`; `run_tests --full -- -k plain` exits 0 with 1 passed; the fake log's last word ends ` -k plain` and no logged word equals `-k`.
- `test_env_and_passthrough_share_the_word`: `--full --env K=1 -- -k plain`: the last logged word starts `K=1 ` and ends ` -k plain`.
- `test_unknown_wrapper_shape_exits_2_and_runs_nothing`: test `maxapp remote --timeout 40`, `--full -- -k plain`: exit 2, $FAKE_LOG not written, summary `error` contains `cannot reach the maxapp remote command`.
**Steps:** 1 write the tests, 2 run: FAIL (record the red summary line; this reproduces the defect: before the fix `-k` is its own logged word), 3 implement, 4 run: PASS, then test_run_tests_env_remote_1405.py and test_run_tests_env_args_598.py.
**Notes:** Factor the word locator out of `remote_env` (head words, the word, its offset in the command, or a refusal reason) and use it in both; `remote_env`'s behaviour and texts stay byte-identical. In run_other replace the `with_args` call with `remote_args`, a refusal returning `usage_error(a, label, why)`; print `run_tests: -- ARGS go inside the maxapp remote command (#1413)` to stderr when the word was rewritten. Add one docstring paragraph next to the #1405 one (line ~63).

## Review Focus

Package run_tests (CLI, app type: command-line tool). Probe entry: `sl run_tests --full --env K=1` and `sl run_tests --full -- -k NAME` in a temp git repo with a fake `maxapp` on PATH. Categories: state (verdict files, stamp, ledger, incidents), shell quoting (the rewritten remote word), protocol (maxapp remote argv). Cases are the named tests of T1 and T2.

## Self-review

Every spec section maps to a task (1: T1, 2: T2, 3: both). No placeholders. T1 and T2 share run_tests.py, so T2 waits for T1 (Also-touches). Both tasks fast, inside the band.
