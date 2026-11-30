# B356: a pytest exit 4 is a usage error naming pytest's ERROR: line, not a no-result stop (#1173)

**Goal:** `sl run_tests` reports a pytest exit 4 (pytest's usage error: a path or node id it cannot find, an option it cannot parse, a bad `-m`/`-k` expression) as a usage error: exit 2, the summary `error` carries pytest's own `ERROR:` line and the folder the command ran in, and no no-result log, incident or auto feedback entry is written.
**Architecture:** two pure helpers in run_tests.py (`pytest_usage_line`, `pytest_usage_reason`) build the text; two early returns through the existing `usage_error(a, label, reason)` use it: one in `run_other` (a test-cmd.json command whose words name pytest), one in the built-in pytest runner path of `main`.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1173 (expected behaviour quoted in Global constraints); B11's #235 usage-error ruling for the text shape.
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/run_tests.py, new tests/scripts/test_run_tests_usage_1173.py. No other file (docs/tools.md belongs to open run B351: its clause is a follow-up).
- Issue #1173 expected: "A pytest exit 4 is a usage error (exit 2). Its summary carries pytest's `ERROR:` line. It is not logged as a no-result stop."
- `pytest_usage_line(text: str) -> str`: strip ANSI (`strip_ansi`), split into lines; the cause is the first line whose stripped text starts with `ERROR:` (kept stripped, whole); when that line starts with `ERROR: usage:`, the first later line containing `: error: ` (argparse's cause, stripped) replaces it if one exists; no `ERROR:` line: the last non-empty stripped line; empty output: `no output`. The result is cut to 200 characters.
- `pytest_usage_reason(text: str, cwd) -> str` returns `f"pytest usage error (exit 4): {pytest_usage_line(text)} (cwd {cwd})"[:300]`.
- run_other: directly after the `r.returncode in (126, 127)` branch add `if r.returncode == 4 and is_pytest_command(spec["command"]) and not p["counted"]: return usage_error(a, label, pytest_usage_reason(text, workdir or root))`. Nothing else in the no-count branch changes; a command that does not name pytest and exits 4 keeps today's `no tests ran: exit 4 ...` no-result stop.
- Built-in pytest runner (main, after `save_output(a, shlex.join(cmd), r.returncode, ...)`): `if r.returncode == 4: return usage_error(a, label, pytest_usage_reason(r.stdout + r.stderr, Path.cwd()))`, before `collection_report` and the `pytest produced no results` block. Exit 5 and every other exit keep their text byte-identical.
- Module docstring (the sentence at run_tests.py line 38 that names `test path not found`): add `A pytest exit 4 (pytest's usage error) is a usage error too: exit 2, \`pytest usage error (exit 4): <pytest's ERROR: line> (cwd C)\`, no incident (#1173).`
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b356-run-tests-pytest-exit4/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: only a command whose words name pytest (`is_pytest_command`) and the built-in runner get the usage error; a wrapper script that exits 4 keeps the no-count stop, since exit 4 means a usage error only to pytest (lead's ruling).
Ruling: for an option pytest cannot parse the summary carries argparse's `<prog>: error: ...` line instead of `ERROR: usage: ...`, which names no cause (lead's ruling).
Ruling: [scope] docs/tools.md's run_tests row gets no exit-4 clause in this batch: lint shows open run B351 owns docs/tools.md; the clause is a Follow-up (lead's ruling).
Ruling: the reason names the folder the command ran in (tree or run folder), as #235's text does, because a tree run can miss a file the root has; the pre-run missing-path check is unchanged (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  RO["run_other: test-cmd.json command"] -- "exit 4, names pytest, no count" --> PR["pytest_usage_reason(text, cwd)"]
  BI["main: built-in pytest runner"] -- "exit 4" --> PR
  PR --> PL["pytest_usage_line(text)"]
  PR --> UE["usage_error(a, label, reason): summary error, exit 2, no incident"]
  RO -- "other exits" --> NR["no-count / no-result paths (unchanged)"]
```

## File structure

- skills/subagent-driven-development/scripts/run_tests.py: the two helpers, the two early returns, the docstring sentence (T1).
- tests/scripts/test_run_tests_usage_1173.py: new tests (T1).

## Task graph

```mermaid
flowchart LR
  T1[pytest exit 4 is a usage error]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 pytest exit 4 is a usage error :t1, 0, 288s
```

critical path: T1 (4.8 min) · peak width 1 · predicted build 4.8 min · predicted total ≈ 15.3 min

## run_tests

**Probe entry:** `sl run_tests --full` in a tmp project whose test-cmd.json runs `python -m pytest tests/missing.py`.

### T1 pytest exit 4 is a usage error · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_usage_1173.py
**Components:** 1
**LOC owned:** 100
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (1 component, about 100 LOC, fast tests)
**Consumes:** none
**Produces:** run_tests.pytest_usage_line(text: str) -> str · run_tests.pytest_usage_reason(text: str, cwd) -> str
**Review Focus:** `test_cmd_pytest_missing_file_is_a_usage_error`: exit 2, `ERROR: file or directory not found` in the summary, no incident, no no-result log; `test_non_pytest_exit_4_stays_a_no_result_stop`: a non-pytest exit 4 keeps the no-count stop
**Test code (verbatim):**
```python
"""A pytest exit 4 is a usage error naming pytest's ERROR: line, not a no-result stop (#1173)."""
from __future__ import annotations

import json
import sys

from test_plan_tools import SCRIPTS, run
from test_run_tests_plan_fallback import RUN_TESTS

sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402


def config(tmp_path, command):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    spec = {"language": "shell", "test": command, "test_file": command}
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(spec), encoding="utf-8")


def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def incidents(tmp_path):
    f = tmp_path / ".superlite" / "incidents.jsonl"
    if not f.exists():
        return []
    rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
    return [r for r in rows if r.get("kind") == "no-result"]


def no_result_logs(tmp_path):
    return sorted((tmp_path / ".superlite").glob("no-result-*.log"))


def test_usage_line_picks_the_error_line():
    out = "\n\nno tests ran in 0.00s\nERROR: file or directory not found: tests/nope.py\n\n"
    assert run_tests.pytest_usage_line(out) == "ERROR: file or directory not found: tests/nope.py"


def test_usage_line_strips_ansi():
    assert run_tests.pytest_usage_line("\x1b[31mERROR: not found: t.py::x\x1b[0m\n") == "ERROR: not found: t.py::x"


def test_usage_line_argparse_names_the_cause():
    out = ("ERROR: usage: python -m pytest [options] [file_or_dir] [file_or_dir] [...]\n"
           "python -m pytest: error: unrecognized arguments: --bogus\n  inifile: None\n  rootdir: /x\n")
    assert run_tests.pytest_usage_line(out) == "python -m pytest: error: unrecognized arguments: --bogus"


def test_usage_line_without_error_line_is_the_last_line():
    assert run_tests.pytest_usage_line("a\nlast words\n\n") == "last words"
    assert run_tests.pytest_usage_line("") == "no output"


def test_usage_reason_shape_and_cap():
    assert run_tests.pytest_usage_reason("ERROR: not found: t.py::x\n", "/w") == "pytest usage error (exit 4): ERROR: not found: t.py::x (cwd /w)"
    long = run_tests.pytest_usage_reason("ERROR: " + "x" * 500, "/w")
    assert len(long) <= 300 and long.startswith("pytest usage error (exit 4): ERROR: xxx")
    assert len(run_tests.pytest_usage_line("ERROR: " + "x" * 500)) == 200


def test_cmd_pytest_missing_file_is_a_usage_error(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    config(tmp_path, f"{sys.executable} -m pytest tests/test_nope_1173.py -q -p no:cacheprovider")
    cp = run(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    err = summary(tmp_path)["error"]
    assert err.startswith("pytest usage error (exit 4): ERROR: file or directory not found: tests/test_nope_1173.py (cwd "), err
    assert "no tests ran" not in err
    assert incidents(tmp_path) == [] and no_result_logs(tmp_path) == []
    assert "run_tests: pytest usage error (exit 4): ERROR: file or directory not found" in cp.err


def test_cmd_pytest_unknown_option_names_the_argparse_cause(tmp_path):
    (tmp_path / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    config(tmp_path, f"{sys.executable} -m pytest test_a.py --bogus-1173 -q -p no:cacheprovider")
    cp = run(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    err = summary(tmp_path)["error"]
    assert err.startswith("pytest usage error (exit 4): "), err
    assert "error: unrecognized arguments: --bogus-1173" in err
    assert incidents(tmp_path) == []


def test_builtin_runner_missing_node_is_a_usage_error(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    cp = run(RUN_TESTS, "--fast", "tests/test_x.py::test_zz_1173", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    err = summary(tmp_path)["error"]
    assert err.startswith("pytest usage error (exit 4): ERROR: not found: "), err
    assert "test_zz_1173" in err
    assert incidents(tmp_path) == [] and no_result_logs(tmp_path) == []


def test_non_pytest_exit_4_stays_a_no_result_stop(tmp_path):
    config(tmp_path, f"{sys.executable} -c \"print('no tests ran in 0.01s'); raise SystemExit(4)\"")
    cp = run(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 1, cp.both
    assert summary(tmp_path)["error"].startswith("no tests ran: exit 4 from `")
    (inc,) = incidents(tmp_path)
    assert inc["target"].startswith("no test count (runner: no tests ran in 0.01s); exit 4 from `")
```
**Steps:** 1 write the test file, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_run_tests_usage_1173.py --task T1`), 3 implement the helpers, the two early returns, and the docstring sentence exactly as Global constraints say, 4 run: PASS, then `sl run_tests --fast tests/scripts/test_run_tests_no_result_trace.py tests/scripts/test_run_tests_cause_778_793.py tests/scripts/test_run_tests_marker_468.py tests/scripts/test_docs_b16.py --task T1`: PASS.
**Notes:** in run_other, `text` is the joined output of every destination and `workdir` is None when the command runs in the project root (then `root` is shown). `usage_error` already prints `run_tests: <reason>`, writes the zero summary and returns 2: reuse it, write no second path.

## Review Focus

- run_tests (CLI): categories error-path, regression. Cases: T1's Review Focus; also a pytest exit 5 still reads `pytest collected nothing (exit 5): ...` and exit 3 still reads `pytest produced no results (exit 3): ...` (existing tests pin them).

## Self-review

Coverage: the issue's three expectations (exit 2, the ERROR: line, no no-result stop) map to T1's tests. No placeholders. One task, no edges. Measurable fields set.
