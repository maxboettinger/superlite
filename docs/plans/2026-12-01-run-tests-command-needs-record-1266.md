# B386: run_tests refuses --command without --record (#1266)

**Goal:** `sl run_tests --command X` without `--record` exits 2 with one line that says `--command` only names a recorded outside run and that a wrapper (a lock prefix) belongs in test-cmd.json's `test` command; it runs nothing.
**Architecture:** one usage check in `run_tests.main`, beside the existing `--scope needs --record` refusal; one docs/tools.md sentence in the `run_tests` row; one new test file.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1266 ("Expected. `--command` without `--record` exits 2 with one line saying it only names an outside run for `--record`, and that a wrapper (for example a lock prefix) belongs in test-cmd.json's `test` command, which run_tests then runs everywhere. Suggested fix. Add the refusal next to the `--scope` check, and one docs/tools.md sentence on wrapping the test command in test-cmd.json. Add a test that `--full --command X` exits 2 and runs nothing.")
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: docs/tools.md, skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_command_1266.py (new). Never edit any other file (other open batches own SKILL.md, fleet.md, backlog.py, fleet_placement.py, findings.py, guard_tools.py, guard_judge.py and their tests).
- Every code line in `skills/subagent-driven-development/scripts/*.py` carries the trailing `# O(...)` complexity comment the existing lines carry; stdlib only.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b386-run-tests-command-needs-record/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today `run_tests.main` refuses `--scope` without `--record` but silently drops `--command`, so `run_tests --full --background --command 'lockwrap ...'` runs test-cmd.json's own command unwrapped.

Ruling: the refusal sits directly above the `if a.base_skips:` dispatch in `main` (two lines above the `--scope` check), so `--base-skips`, `--wait`, `--background`, `--full` and `--fast` with a stray `--command` are all refused before any test, background child or summary (lead's ruling, because a `--base-skips --command X` placed after that dispatch would still be ignored).
Ruling: it prints to stderr and returns 2 with no summary, ledger line or incident, the way the `--scope` refusal does (lead's ruling).
Ruling: `--record --task Tn --command X` keeps its own existing refusal; the new check fires only when `--record` is absent (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  A["run_tests argv"] --> B{"--command given, no --record?"}
  B -- yes --> C["stderr: run_tests: --command needs --record ...; exit 2, nothing runs"]
  B -- no --> D["--scope check, record_run, background, test run as today"]
```

## File structure

- skills/subagent-driven-development/scripts/run_tests.py: the refusal in `main` (T1).
- tests/scripts/test_run_tests_command_1266.py: T1's tests (new).
- docs/tools.md: one sentence in the `run_tests` row (T1).

## Task graph

```mermaid
flowchart LR
  T1[command needs record]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 command needs record :t1, 0, 505s
```

critical path: T1 (8.4 min) · peak width 1 · predicted build 8.4 min · predicted total ≈ 22.9 min

## run_tests

**Probe entry:** `run_tests.py --full --command X` in a temp project whose test-cmd.json `test` writes a marker file.

### T1 command needs record · Complexity 2 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_command_1266.py, docs/tools.md
**Components:** 2
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2 min (2 components, about 90 LOC, fast tests)
**Consumes:** none
**Produces:** run_tests.COMMAND_NEEDS_RECORD: str
  e.g. run_tests.main(["--full", "--command", "lockwrap"]) -> 2 and stderr is exactly run_tests.COMMAND_NEEDS_RECORD + "\n"
**Review Focus:** error-path: `--full --background --command X` starts no background child and prints no `summary:` line; regression: `--record --passed 1 --command X` still records (exit 0), `--record --task T1 --command X` keeps its old message
**Test code (tests):** tests/scripts/test_run_tests_command_1266.py, with the `rt(cwd, *args)` subprocess helper copied from tests/scripts/test_run_tests_593.py (same env filtering, `SUPERLITE_HOME=<cwd>/_home`) and `import run_tests` the same way. Fixture `proj(tmp_path)`: `.superlite/test-cmd.json` = `{"language": "shell", "test": "touch ran.txt && echo '1 passed'", "test_file": "touch ran.txt && echo '1 passed'", "lock": false}`, `tests/test_a.py` = `def test_a():\n    assert True\n`; returns tmp_path.
- `test_full_command_without_record_exits_2_and_runs_nothing`: `cp = rt(proj, "--full", "--command", "lockwrap")`; `cp.returncode == 2`; `cp.stderr.strip().splitlines() == [run_tests.COMMAND_NEEDS_RECORD]`; `cp.stdout == ""`; `not (proj / "ran.txt").exists()`; `not (proj / ".superlite" / "test-summary.json").exists()`; `not (proj / ".superlite" / "progress.md").exists()`.
- `test_background_full_command_starts_nothing`: same with `"--full", "--background", "--command", "lockwrap"`: exit 2, stdout `""` (no `summary:` or `wait:` line), no `ran.txt`, no `test-summary.json`.
- `test_fast_wait_and_base_skips_refuse_command_too`: for each argv in `["--fast", "tests/test_a.py", "--command", "x"]`, `["--wait", "--command", "x"]`, `["--base-skips", "--command", "x"]`: exit 2 and `run_tests.COMMAND_NEEDS_RECORD` in stderr; no `ran.txt` afterwards.
- `test_message_names_record_and_test_cmd_json`: `run_tests.COMMAND_NEEDS_RECORD` starts with `run_tests: --command needs --record`, holds `test-cmd.json`, `"test"` and `lock prefix`, and holds no newline.
- `test_record_with_command_still_records`: `rt(proj, "--record", "--passed", "1", "--command", "x.sh").returncode == 0` and the summary's `recorded == "x.sh"`.
- `test_tools_md_names_the_wrapper`: docs/tools.md (repo root from `Path(__file__).resolve().parents[2]`) has one line starting `` | `run_tests` | `` that holds `` `--command` without `--record` exits 2 `` and `#1266`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_run_tests_command_1266.py --task T1`), 3 implement as Notes say, 4 run: PASS, then also `tests/scripts/test_run_tests_593.py tests/scripts/test_run_tests_record.py tests/scripts/test_run_tests_record_1176.py tests/scripts/test_run_state_defaults_1131.py tests/scripts/test_doc_contract.py --task T1`: PASS.
**Notes:**
- run_tests.py: module constant near the other message constants (beside `WAIT_CUE` or the top-level globals): `COMMAND_NEEDS_RECORD = "run_tests: --command needs --record: it names the command of a run made outside run_tests; to wrap the test command (a lock prefix, say), put the wrapper in test-cmd.json's \"test\" command, which run_tests then runs for every run"` with its `# O(1)` comment.
- In `main`, directly above `    if a.base_skips:  # O(1)` / `        return base_skips(a)  # ...` (the dispatch, not the earlier `--base-skips runs alone` block): `if a.command is not None and not a.record:` print `COMMAND_NEEDS_RECORD` to stderr, `return 2`. Each line with an `# O(1)` comment.
- The module docstring's `--record ... --command CMD` usage line (line 9) gains `; --command without --record exits 2` inside its parenthesis.
- docs/tools.md, the `run_tests` row (the line starting `` | `run_tests` | ``): right after the clause ending ``names what a recorded run ran (mode `recorded`, never the full run);`` insert `` `--command` without `--record` exits 2 and runs nothing (it names only a recorded run's command): a wrapper such as a lock prefix goes into test-cmd.json's `test` command, which every run then runs, and the per-toolchain full-suite lock still matches the wrapped command (#1266);``. Change nothing else in the row.

## Review Focus

- run_tests (CLI): categories error-path, regression. Cases: T1's Review Focus; the refusal writes nothing (no `.superlite/test-summary.json`, no ledger line, no incident).

## Self-review

Coverage: #1266's refusal with one line naming `--record` and test-cmd.json's `test` wrapper, the docs/tools.md sentence and the `--full --command X` exits-2-runs-nothing test are all T1. No placeholders. No edges. Measurable fields set.
