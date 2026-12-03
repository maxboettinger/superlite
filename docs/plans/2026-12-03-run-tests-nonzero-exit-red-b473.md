# B473: a nonzero test exit with no failed test is red (#1491)

**Goal:** `sl run_tests` reads a test command that exits nonzero while its report or output holds no failed test as RED: one failure names the cause (pytest interrupted, collection error, usage error, internal error, else the exit code), the run writes no verified incident and takes no stamp, and pytest's own session records in a JUnit report never count as a test under the file `unknown`.
**Architecture:** run_tests.py only. A pure `exit_cause(rc, text, command)` names the cause from pytest's own output markers (so it works through a `maxapp remote` wrapper that hides pytest in one quoted word), else the existing `exit code N from `cmd`: <last line>` text. A helper `exit_red(rc, counts, failures, text, command)` adds that cause as one failure (`"-"`, line 0) and 1 to `failed` when the run exited nonzero and counted no failed test, and marks the run (module global `EXIT_CAUSE`) so `finish_run` writes no verified incident. It is called on the three result paths: the built-in pytest runner (exit 2 or 3 with a JUnit report that counted tests now reaches it instead of the no-result stop), `run_other`'s JUnit branch (the gap #1491 hit) and `run_other`'s output branch (where it replaces the generic `exit code N` failure text). `parse_junit` skips pytest's session records: a `<testcase>` with no name, classname or file (a test a KeyboardInterrupt cut off) and pytest's `pytest.internal` record of an INTERNALERROR.
**Tech stack:** Python 3 stdlib (re, xml.etree, argparse), pytest via `sl run_tests`.
**Spec:** .superlite/spec-1491.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Read first:** skills/subagent-driven-development/scripts/run_tests.py (only: failing_text ~808, summary_line ~840, case_file ~1052, collection_report ~1078, parse_junit ~1089, write_summary ~1172, is_pytest_command ~1396, gate_exit_red ~1406, run_other ~2774-3045 (JUnit branch ~2895, output branch ~2898-3040), the built-in pytest path ~3610-3650, finish_run ~3884), tests/scripts/test_run_tests_env_remote_1405.py (fake maxapp fixture), tests/scripts/test_run_tests_collection.py (real pytest runs through the built-in runner)

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/run_tests.py, skills/subagent-driven-development/scripts/testcmd.py and tests/scripts/test_run_tests_interrupted_exit_1491.py. Never edit docs/tools.md or any other file (a doc row is a Follow-up line in your report).
- The generic cause keeps the existing text exactly: `exit code {rc} from `{command}`: {last non-blank output line}` cut at 200 characters (tests/scripts/test_run_tests_task_cmd_475.py pins `exit code 3 from `bash tests/hooks/test.sh``).
- An exit 4 of a local pytest command stays the usage error (#1173, exit 2); an exit 5 stays `pytest collected nothing`; an exit 2 or 3 of the built-in runner whose JUnit report counted no test stays the existing no-result stop (`pytest produced no results (exit N): ...`, exit 2); a signal exit stays the killed stop.
- Keep every existing test green.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b473-run-tests-nonzero-exit-red/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Cause of #1491: the configured `test_file` (`pytest {files} ... --junitxml={junit}`) wrote a JUnit report; `run_other` took its counts and never looked at the exit code, so pytest's exit 2 was green. pytest's junitxml opens a `<testcase>` record at a test's setup report and fills its name only from the call report; a KeyboardInterrupt in the call phase leaves a bare `<testcase time=".."/>`, which `case_file` named `unknown` and `parse_junit` counted as passed (41 against pytest's 40). The output branch already counts a red exit as one failure (`testcmd.parse_output`, `_parse_xcode`, `xcsift_summary` all set `failed = 1` on a nonzero exit with no failed test), and the built-in runner sends exit 2 and 3 to the no-result stop.

Ruling: the cause comes from pytest's own output markers, read for any command (because a `maxapp remote` command hides pytest inside one quoted word, so `is_pytest_command` is false for superlite's own full run): `!!! KeyboardInterrupt !!!` banner -> `pytest interrupted (exit N): KeyboardInterrupt` plus ` at <file>:<line>` from the `<path>:<n>: KeyboardInterrupt` line (path made relative to the run root when below it); `INTERNALERROR>` lines -> `pytest internal error (exit N): <last INTERNALERROR> line's text>`; `Interrupted: K error(s) during collection` -> `pytest collection error (exit N): K error(s) during collection`; exit 4 with an `ERROR: ` line -> `pytest usage error (exit 4): <that line>`; anything else -> the generic exit-code text (lead's ruling).
Ruling: `exit_red` fires only when `counts["failed"] == 0` after the path's own parsing and `gate_exit_red` (so a named failing test, a collection error per module and the coverage gate line keep their text); in the output branch, where `parse_output` already set `failed = 1`, the cause replaces the generic `exit code N` line that branch added when no test was named (lead's ruling).
Ruling: [scope] a nonzero exit with a JUnit report that counted only passed or skipped tests is red for every runner, not only pytest (a vitest unhandled error, a coverage threshold, an xcodebuild exit 65 after all tests passed): the issue's rule is runner-free; the output parsers already did this, so no runner is exempt and a code comment at `exit_red` says so (lead's ruling).
Ruling: an exit-red run keeps its counted passes for `resolve_passed` (they ran) but writes no `verified` incident in a full run; it takes no unit stamp because `finish_run` stamps only a green run (lead's ruling). (superseded)
Ruling: `parse_junit` skips a `<testcase>` with no `name`, `classname` and `file` and the `classname="pytest" name="internal"` record; `case_file`'s `unknown` fallback stays for other shapes (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  BI["built-in pytest runner"] -->|"exit 2 or 3, JUnit counted tests"| PJ["parse_junit (session records skipped)"]
  RO["run_other JUnit branch"] --> PJ
  PJ --> ER["exit_red(rc, counts, failures, text, command)"]
  OB["run_other output branch (parse_output)"] --> ER
  ER --> EC["exit_cause(rc, text, command)"]
  ER -->|"EXIT_CAUSE set"| FR["finish_run: red, no verified incident, no stamp"]
  FR --> SL["summary file and summary_line name the cause"]
```

## File structure

- skills/subagent-driven-development/scripts/run_tests.py: `exit_cause`, `exit_red`, `EXIT_CAUSE` (reset per run where `WARNING` and the other run globals reset), the three call sites, `parse_junit`'s skip, `finish_run`'s verified skip, module docstring line (T1).
- tests/scripts/test_run_tests_interrupted_exit_1491.py: T1's tests.

## Task graph

```mermaid
flowchart LR
  T1[nonzero exit is red]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 nonzero exit is red :t1, 0, 377s
```

critical path: T1 (6.3 min) · peak width 1 · predicted build 6.3 min · predicted total ≈ 20.1 min

## Run tests

### T1 nonzero exit is red · Complexity 4 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_interrupted_exit_1491.py
**Components:** 2
**LOC owned:** 230
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 5 min (2 components, about 230 LOC, fast tests)
**Covers:** 1, 2, 3, 4, 5, 6
**Consumes:** run_tests.parse_junit(xml_path) -> tuple[Counts, list[Failure], FileCounts] (existing) · run_tests.finish_run(a, label, counts, failures, files, seconds, returncode, covered=None) -> int (existing) · run_tests.summary_line(data: dict) -> str (existing) · run_tests.gate_exit_red(a, returncode, counts, failures, text) -> None (existing)
**Produces:** run_tests.exit_cause(rc: int, text: str, command: str) -> str · run_tests.exit_red(rc: int, counts: Counts, failures: list[Failure], text: str, command: str) -> str | None
e.g. exit_cause(2, "..\n/r/tests/test_a.py:7: KeyboardInterrupt\n(to show a full traceback on KeyboardInterrupt use --full-trace)\n!!!!! KeyboardInterrupt !!!!!\n1 passed in 0.02s", "pytest -q") -> "pytest interrupted (exit 2): KeyboardInterrupt at /r/tests/test_a.py:7" (relative when below the cwd)
e.g. exit_cause(3, "INTERNALERROR> Traceback (most recent call last):\nINTERNALERROR> RuntimeError: boom\n", "maxapp remote 'uv run pytest tests'") -> "pytest internal error (exit 3): RuntimeError: boom"
e.g. exit_cause(1, "done\n", "bash t.sh") -> "exit code 1 from `bash t.sh`: done"
e.g. exit_red(2, {"passed": 40, "failed": 0, "skipped": 0, "skipped_tests": []}, [], text, cmd) appends ("-", 0, <cause>), sets failed to 1 and returns the cause; exit_red(0, ...) and exit_red(1, {"failed": 2, ...}, ...) change nothing and return None
**Review Focus:** state: `test_junit_interrupt_fast_red`: configured test_file with --junitxml, a KeyboardInterrupt after one passed test: run_tests exits 1, summary passed 1 failed 1, a failure holds `pytest interrupted (exit 2): KeyboardInterrupt at`, no file `unknown` in `files`, `summary_line` holds `interrupted`; `test_junit_interrupt_full_no_verified`: the same as a full run writes no `verified` incident and no unit stamp; `test_internal_error_red` (exit 3 through a conftest hook raising after a passed test) in fast and full mode, built-in and configured; `test_remote_interrupt_red`: a fake `maxapp remote` running the pytest command locally (output branch) is red with the interrupted cause; `test_passing_run_green`: exit 0 with passed tests stays green (exit 0, failed 0, verified incidents written in full mode); `test_other_runner_junit_exit_red`: a shell command writing a JUnit report of passed tests and exiting 1 is red with `exit code 1 from`
**Steps:** 1 write the tests as real pytest runs in a tmp project (KeyboardInterrupt test: `def test_b(): raise KeyboardInterrupt` after a passing test; exit 3: a conftest `pytest_runtest_logfinish` hook that raises after the first test), 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Cover both runners for the pytest cases: the built-in runner (no test-cmd.json, as test_run_tests_collection.py runs it) and a configured `test` and `test_file` with `--junitxml={junit}` (the #1491 path). Assert `exit_cause`'s four marker shapes and the generic text as unit cases too. `exit_red` reads `counts["failed"]` after the path's own parsing; in the output branch replace only the text of the `exit code N` failure line it adds when no test was named, keeping its position. Reset `EXIT_CAUSE` with the other per-run globals so a `--background` child and an in-process test never inherit it.

## Review Focus

Package `run_tests` (app type: CLI script; categories: state, protocol). **Probe entry:** `sl run_tests --fast tests/test_x.py` in a tmp project whose test raises KeyboardInterrupt after one passing test: exit 1 and a summary failure naming `pytest interrupted (exit 2)`.

## Self-review

One task: the three call sites share one helper and its tests, so a split would only add an edge. Spec 1-6 map to T1 (Covers). No placeholders; Consumes are existing functions.
