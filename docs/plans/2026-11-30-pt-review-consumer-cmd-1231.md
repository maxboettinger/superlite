# B374: pt_review part 3 reruns consumer tests with the task's Tests cmd= (#1231)

**Goal:** `pt_review contract --seam` part 3 (`rerun_consumer_tests`) runs the consumer task's `**Tests:** ... cmd=<command>` through the shell, from the run root, with `SUPERLITE_REAL=1`, instead of a bare pytest over the consumer's test files; only a consumer without `cmd=` keeps the bare pytest. A failure's location names a file of the project (the owned test file), never a stdlib frame such as `importlib/__init__.py:88`.
**Architecture:** one function in `pt_review.py` changes: `rerun_consumer_tests(root, consumer, timeout)` reads the command with `testcmd.task_command(" ".join(consumer.fields.get("tests", [])))`; with a command it runs `pyrun.run_tree(cmd, shell=True, cwd=root, env=project_env(root, SUPERLITE_REAL="1"), ...)`; without one it keeps today's pytest list. A new helper `_part3_location(root, files, out)` picks the mismatch location from the output for both paths.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1231 (Expected: "part 3 runs the consumer task's Tests `cmd=` (read with `testcmd.task_command`, `testcmd.py:1180`) with SUPERLITE_REAL=1. Only a task without `cmd=` falls back to the bare pytest." Fix: "when the consumer's Tests field has `cmd=`, run that command through the shell with `project_env(root, SUPERLITE_REAL="1")`, keeping the timeout and the exit-5 "collected no tests" rule; add a test with a package in a subfolder that only its `cmd=` can import.")
**Detail:** tests
**Wave0:** none

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_pt_review.py. Never edit any other file; other batches own them (docs/hooks.md, docs/tools.md, guard_judge.py, golden.py, report.py, scoreboard.py, state.py among others).
- `rerun_consumer_tests`'s signature and return shape `(list[Mismatch], list[str])` stay; its gate stays: a consumer that owns no existing Python test file (`TEST_PATH_RE`) is skipped with today's note, with or without `cmd=`. Every existing test in tests/scripts/test_pt_review*.py keeps passing.
- Every code line in pt_review.py keeps the repo's `# O(...)` complexity comment form (a trailing `| note` allowed).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b374-pt-review-uses-task-test-command/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: part 3 stays Python-only (B13): the owned-Python-test-file gate runs first, so a cmd= replaces only the bare pytest command; a consumer with cmd= but no Python test file is skipped as today (lead's ruling).
Ruling: the cmd= runs from the run root (`cwd=root`, as `run_tests --task` runs it from the project root) through `sh`, so `cd sub && ...` works as written; it needs no pytest of superlite's own, so `pyrun.pytest_cmd()` is called only on the fallback path (lead's ruling).
Ruling: with cmd=, exit 5 keeps the skip rule with the note `part3 skipped: <Tn> cmd= collected no tests (exit 5)`; a hang keeps today's mismatch text (lead's ruling).
Ruling: adjacent fix: the failure location is the first `<path>.py:<n>: ` output line that names an owned test file (exactly, by a `/`-suffix as a cmd= in a subfolder prints it, or as an absolute path under root); else the first such path that is an existing file under root; else `<files[0]>:1`. Today the first match wins, which was the stdlib `importlib/__init__.py:88` frame of #1231 (lead's ruling).
Ruling: this plan and its progress and build-report files lie outside the brief's file list; no open batch lists docs/plans (lead's ruling).
LAYERS: unit

## Coverage

| Category | State | Basis |
|---|---|---|
| Scope and success criteria | settled | #1231 Expected; success = T1's named tests pass (the cmd= ones red before) and every pt_review test stays green |
| Domain and data model | n/a | no new data |
| Persistence and migration | n/a | incidents.jsonl entries keep their shape |
| Interfaces and contracts | ruled | `rerun_consumer_tests` signature unchanged; new private `_part3_location` |
| UI states | n/a | CLI lines only |
| Concurrency and state ownership | n/a | one subprocess per seam check, as today |
| Error handling and recovery | ruled | timeout -> hang mismatch; exit 5 -> skip note; other non-zero -> one mismatch |
| Security and privacy | ruled | cmd= is plan text the run already executes through `run_tests --task` (shell=True); no new input source |
| Performance and limits | ruled | same `--timeout` (default 300 s), process-tree kill via `pyrun.run_tree` |
| Observability | ruled | skip and failure notes name the task id |
| Testing strategy | ruled | subfolder package importable only from its cmd=; failure location; exit 5; hang; no pytest of its own; stdlib frame |
| Compatibility | ruled | a consumer without cmd= runs the same pytest list as today |
| Rollout | n/a | next patch version |
| Research unknowns | n/a | the lead read `rerun_consumer_tests`, `testcmd.task_command` and `pyrun.run_tree` at 247e9d0 |

## Main diagram

```mermaid
flowchart LR
  S["contract --seam Ta,Tb"] --> R["rerun_consumer_tests"]
  R -->|"no owned Python test file"| K["part3 skipped note"]
  R -->|"Tests has cmd="| C["sh -c cmd, cwd root, SUPERLITE_REAL=1"]
  R -->|"no cmd="| P["bare pytest over owned test files"]
  C --> O["exit code: 0 pass, 5 skip, timeout hang, else mismatch"]
  P --> O
  O --> L["_part3_location picks file:line"]
```

## File structure

- skills/subagent-driven-development/scripts/pt_review.py: `rerun_consumer_tests` runs cmd= or the bare pytest; new `_part3_location` (T1).
- tests/scripts/test_pt_review.py: the part 3 cmd= tests (T1).

## Task graph

```mermaid
flowchart LR
  T1[part 3 runs the consumer's cmd=]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 part 3 runs the consumer's cmd= :t1, 0, 651s
```

critical path: T1 (10.9 min) · peak width 1 · predicted build 10.9 min · predicted total ≈ 29.4 min

## pt_review part 3

**Probe entry:** none (one library function over a subprocess; covered by named tests through `pt_review.main(["contract", ...])`)

### T1 part 3 runs the consumer's cmd= · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_pt_review.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Produces:** pt_review._part3_location(root: Path, files: list[str], out: str) -> tuple[str, int]
  e.g. files ["sub/tests/test_sub.py"], out holds "tests/test_sub.py:2: AssertionError" -> ("sub/tests/test_sub.py", 2)
  e.g. files ["tests/test_ui.py"], out holds "/usr/lib/python3.12/importlib/__init__.py:88: in import_module" then "tests/test_ui.py:1: in <module>" -> ("tests/test_ui.py", 1)
  e.g. no `<path>.py:<n>: ` line in out -> (files[0], 1)
**Review Focus:** error, file
**Steps:**
1. Add the tests below to tests/scripts/test_pt_review.py after `test_contract_consumer_tests_run_with_superlite_real`; run them: the four marked (red) FAIL on today's code (record the red summary line).
2. In pt_review.py add `_part3_location`: scan `re.finditer(r"^([^\s:]+\.py):(\d+): ", out, re.M)` in order; normalise `\\` to `/`; an absolute path under `root.resolve()` becomes root-relative. Return the first match that equals an owned file or that an owned file ends with as `"/" + path` (return the owned path, the matched line); else the first match whose root-relative path `(root / p).is_file()`; else `(files[0], 1)`.
3. In `rerun_consumer_tests`, after the files gate: `import testcmd` (lazy, inside the function; the scripts folder is already on sys.path), `cmd = testcmd.task_command(" ".join(consumer.fields.get("tests", [])))`. With cmd: run `pyrun.run_tree(cmd, shell=True, cwd=root, env=project_env(root, SUPERLITE_REAL="1"), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)` and never call `pyrun.pytest_cmd()`. Without cmd: today's pytest list, unchanged. Both paths share the timeout mismatch, exit 0 -> `[], []`, exit 5 -> skip note (cmd: `f"part3 skipped: {consumer.id} cmd= collected no tests (exit 5)"`; pytest: today's text), and the failure mismatch, whose file and line now come from `_part3_location(root, files, out)`.
4. Run the new tests plus every tests/scripts/test_pt_review*.py: PASS.
**Test code (tests):** in tests/scripts/test_pt_review.py. Add `import shlex` to the imports. Helper (module level, below `CONSUMER_TEST`):
```python
SUB_TEST = textwrap.dedent('''\
    import os

    import subpkg


    def test_sub_package_with_real_producer():
        assert subpkg.VALUE == 42
        assert os.environ.get("SUPERLITE_REAL") == "1"
''')


def sub_consumer(proj: Path, cmd: str | None, test: str = SUB_TEST) -> None:
    """T3 owns sub/tests/test_sub.py; its package sub/subpkg imports only from sub/."""
    (proj / "sub" / "subpkg").mkdir(parents=True)
    (proj / "sub" / "subpkg" / "__init__.py").write_text("VALUE = 42\n", encoding="utf-8")
    (proj / "sub" / "tests").mkdir()
    (proj / "sub" / "tests" / "test_sub.py").write_text(test, encoding="utf-8")
    tests = f"\n**Tests:** fast cmd={cmd}" if cmd else ""
    edit(proj / "plan.md", "**Owns:** src/minisheet/static/index.html, tests/test_ui.py",
         "**Owns:** src/minisheet/static/index.html, sub/tests/test_sub.py" + tests)


def sub_cmd() -> str:
    return f"cd sub && {shlex.quote(sys.executable)} -m pytest -q -p no:cacheprovider tests"
```
Named tests, each with its exact outcome:
- `test_part3_runs_consumer_cmd_for_subfolder_package` (red): `sub_consumer(proj, sub_cmd())`; `contract(proj, "--seam", "T2,T3") == 0`; stdout has no "MISMATCH part3" and no "part3 skipped".
- `test_part3_bare_pytest_cannot_import_subfolder_package`: `sub_consumer(proj, None)`; `contract(...) == 1`; stdout has "MISMATCH part3 sub/tests/test_sub.py:" (pins that only cmd= can import it, and that the location is the owned file, not a stdlib frame).
- `test_part3_cmd_failure_names_owned_test_file` (red): test text `"def test_real_producer_breaks_consumer():\n    assert 1 == 2\n"`; `sub_consumer(proj, sub_cmd(), test)`; `log = proj / "seam.jsonl"`; `contract(proj, "--seam", "T2,T3", "--log", str(log)) == 1`; stdout has "MISMATCH part3 sub/tests/test_sub.py:2 - T3 tests fail with the real producer (SUPERLITE_REAL=1)"; the last log entry has `file == "sub/tests/test_sub.py"` and `line == 2`.
- `test_part3_cmd_exit_5_is_skip` (red): `sub_consumer(proj, "exit 5")`; `contract(...) == 0`; stdout has "note: part3 skipped: T3 cmd= collected no tests (exit 5)".
- `test_part3_cmd_hang_is_mismatch`: `sub_consumer(proj, "sleep 30")`; `contract(proj, "--seam", "T2,T3", "--timeout", "1") == 1`; stdout has "T3 tests hung (> 1s) with SUPERLITE_REAL=1".
- `test_part3_cmd_needs_no_pytest_of_its_own` (red): `monkeypatch.setattr(pt_review.pyrun, "pytest_cmd", raiser)` where `raiser` raises `pt_review.pyrun.PytestUnavailable("no pytest here")`; `sub_consumer(proj, sub_cmd())`; `contract(...) == 0`; "no pytest here" not in stdout.
- `test_part3_import_error_names_owned_file_not_stdlib`: no cmd; `(proj / "tests").mkdir()`; `tests/test_ui.py` = `"import nosuchmodule_b374\n\n\ndef test_x():\n    pass\n"`; `contract(proj, "--seam", "T2,T3") == 1`; stdout has "MISMATCH part3 tests/test_ui.py:1 -" and no "importlib" in any line starting "MISMATCH part3".
- `test_part3_location_helper`: the three Produces examples above, through `pt_review._part3_location(tmp_path, files, out)` (create the files under tmp_path where the rule reads the disk).
**Notes:** `contract` prints mismatches as `MISMATCH part<n> <file>:<line> - <msg>`. The bare-pytest test (2nd) passes on today's code only if its location already names the owned file; if it names a stdlib frame today, it is red too: record that. Keep the fallback pytest list byte-identical to today's.

## Review Focus

- pt_review part 3: error (exit codes 0, 5, timeout, other), file (location mapping: owned file exact, by suffix, absolute under root, stdlib frame).

## Self-review

Coverage: #1231 Expected and Fix map to T1 steps 2-3 and its tests; no placeholders; one task, no edges; LAYERS unit only (scripts and tests/scripts).
