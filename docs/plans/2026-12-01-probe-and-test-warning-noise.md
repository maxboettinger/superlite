# B392: probe_run without an adapter and the wrapper-test warning (#1280, #1281)

**Goal:** a probe_run call with no adapter and no `--adapter` prints `probe_run: no adapter, nothing probed` and exits 0 (an explicit missing `--adapter` stays exit 2), and the package reviewer is told to skip probes when its brief reads `Probe adapter: none` (#1280); run_tests prints no shared-DerivedData warning for any command whose first two words are `maxapp` and `test`, whatever options follow (#1281).
**Architecture:** two independent fixes. T1: `probe_run.run_main` splits its adapter-missing branch on `a.adapter`; agents/package-reviewer.md's Probes line gains the skip rule; docs/tools.md names both behaviours. T2: new `suite_stamp.maxapp_test(command) -> bool` next to `maxapp_platforms`; `run_tests.wrapped_build_warning` calls it instead of `maxapp_platforms`.
**Tech stack:** Python 3.10+ (stdlib only), pytest via `sl run_tests`.
**Spec:** issues #1280 and #1281 (bodies quoted in the Design section).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: agents/package-reviewer.md, docs/language.md, docs/tools.md, skills/subagent-driven-development/probes/probe_run.py, skills/subagent-driven-development/scripts/run_tests.py, skills/subagent-driven-development/scripts/suite_stamp.py, tests/scripts/test_probe_no_adapter_1280.py, tests/scripts/test_wrapper_warning_1281.py. Never edit any other file (other batches own docs/hooks.md, docs/fleet.md, guard_*.py, backlog*.py, backlog*.md).
- Every code line in these scripts ends with a `# O(...)` complexity comment, as the file around it does.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b392-probe-and-test-warning-noise/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

#1280: "With no adapter and no `--adapter`, probe_run prints `probe_run: no adapter, nothing probed` and exits 0; an explicit `--adapter` that is missing stays exit 2. Or the reviewer text says to skip probes when the brief says `none`." Main's ruling: both, exit 0 and reviewer text.
#1281: "No warning for any command whose first two words are the wrapper and `test`, whatever options follow." Suggested fix: "a helper next to the suite_stamp platform reader that ignores the options".

Ruling: the no-adapter line goes to stdout (it reports no failure) and the check sits where `adapter not found` is today, so `--plan` not found stays exit 2, `--dismiss` is unchanged and a `--commit` run with no adapter returns 0 before any checkout; no results file and no incident are written (lead's ruling).
Ruling: `maxapp_test` reads the words like `maxapp_platforms` (shlex; first word's basename `maxapp`, second word `test`); an unparsable command or a leading `NAME=value` word is not a wrapper test, so it still warns (the issue asks for the first two words) (lead's ruling).
Ruling: `maxapp_platforms` stays as it is: the stamp reader must keep refusing a narrowed `--only` run (#718) (lead's ruling).
Ruling: T1 writes the docs/tools.md text for both issues (one owner per file; the T2 sentence is fixed below) (lead's ruling).
Ruling: docs/language.md does not describe the warning; it stays unchanged (lead's ruling).
LAYERS: unit, headless, evals

## Main diagram

```mermaid
flowchart LR
  R["package reviewer"] -- "brief: Probe adapter none" --> S["skip probes"]
  R -- "adapter path" --> P["probe_run run_main"]
  P -- "no --adapter, default missing" --> Z["stdout: no adapter, nothing probed; exit 0"]
  P -- "--adapter missing" --> E["stderr: adapter not found; exit 2"]
  RT["run_tests tree run"] --> W["wrapped_build_warning"]
  W -- "maxapp test ..." --> N["no warning"]
  W --> M["suite_stamp.maxapp_test"]
```

## File structure

- skills/subagent-driven-development/probes/probe_run.py: `run_main` no-adapter branch (T1).
- agents/package-reviewer.md: Probes line skip rule (T1).
- docs/tools.md: probe_run row and run_tests row sentences (T1).
- tests/scripts/test_probe_no_adapter_1280.py: T1 tests.
- skills/subagent-driven-development/scripts/suite_stamp.py: `maxapp_test` (T2).
- skills/subagent-driven-development/scripts/run_tests.py: `wrapped_build_warning` calls it (T2).
- tests/scripts/test_wrapper_warning_1281.py: T2 tests.

## Task graph

```mermaid
flowchart LR
  T1[probe_run no adapter exit 0]
  T2[no warning for maxapp test]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 probe_run no adapter exit 0 :t1, 0, 191s
  section lane 2
  T2 no warning for maxapp test :t2, 0, 185s
```

critical path: T1 (3.2 min) · peak width 2 · predicted build 3.2 min · predicted total ≈ 9.7 min

## Probes

### T1 probe_run no adapter exit 0 · Complexity 2 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/probes/probe_run.py, agents/package-reviewer.md, docs/tools.md, tests/scripts/test_probe_no_adapter_1280.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 70 LOC, fast tests)
**Consumes:** none
**Produces:** probe_run.NO_ADAPTER: str = "probe_run: no adapter, nothing probed"
**Review Focus:** `test_no_adapter_with_plan_exits_0`, `test_no_adapter_without_plan_exits_0`, `test_no_adapter_with_commit_exits_0_without_checkout`, `test_missing_explicit_adapter_exits_2`, `test_reviewer_skips_probes_on_none`
**Test code (verbatim):** new file tests/scripts/test_probe_no_adapter_1280.py:
```python
"""#1280: probe_run with no adapter and no --adapter prints a no-adapter line and exits 0; a missing --adapter stays exit 2."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE_RUN = ROOT / "skills" / "subagent-driven-development" / "probes" / "probe_run.py"
_spec = importlib.util.spec_from_file_location("probe_run_no_adapter_1280", PROBE_RUN)
pr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pr)

LINE = "probe_run: no adapter, nothing probed"


def run_folder(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    return sd


def test_no_adapter_with_plan_exits_0(tmp_path, capsys):
    sd = run_folder(tmp_path)
    assert pr.main(["--plan", str(sd)]) == 0
    out, err = capsys.readouterr()
    assert LINE in out
    assert "adapter not found" not in err
    assert not (sd / "probes" / "probe-results.json").exists()


def test_no_adapter_without_plan_exits_0(tmp_path, capsys):
    assert pr.main(["--root", str(tmp_path)]) == 0
    out, err = capsys.readouterr()
    assert LINE in out
    assert "adapter not found" not in err


def test_no_adapter_with_commit_exits_0_without_checkout(tmp_path, capsys):
    sd = run_folder(tmp_path)  # not a git repo: a checkout would fail with exit 2
    assert pr.main(["--plan", str(sd), "--commit", "HEAD"]) == 0
    assert LINE in capsys.readouterr().out


def test_missing_explicit_adapter_exits_2(tmp_path, capsys):
    sd = run_folder(tmp_path)
    missing = tmp_path / "nope.py"
    assert pr.main(["--plan", str(sd), "--adapter", str(missing)]) == 2
    out, err = capsys.readouterr()
    assert f"probe_run: adapter not found: {missing}" in err
    assert LINE not in out


def test_no_adapter_constant():
    assert pr.NO_ADAPTER == LINE


def test_reviewer_skips_probes_on_none():
    text = (ROOT / "agents" / "package-reviewer.md").read_text(encoding="utf-8")
    probes = next(ln for ln in text.splitlines() if ln.startswith("- Probes:"))
    assert "`Probe adapter: none`" in probes
    assert "skip probes" in probes


def test_tools_doc_names_both():
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    assert "probe_run: no adapter, nothing probed" in text
    assert "(none for a `maxapp test` command, whatever options follow; #1281)" in text
```
**Steps:** 1 write the test file, 2 run it: every test but `test_missing_explicit_adapter_exits_2` FAILS (report the summary line as `Red run:`), 3 implement the Notes, 4 run the file, then `--affected` for probe_run.py: PASS.
**Notes:**
- probe_run.py: module constant `NO_ADAPTER = "probe_run: no adapter, nothing probed"` near the other top-level constants. In `run_main`, the `if not adapter.is_file():` block becomes: when `not a.adapter`, `print(NO_ADAPTER)` and `return 0`; else the current stderr line and `return 2`. Nothing else moves. Add one sentence to the module docstring where `--plan` is described: "With no adapter and no --adapter it prints `probe_run: no adapter, nothing probed` and exits 0 (#1280); a missing --adapter is exit 2."
- agents/package-reviewer.md line 14 (the `- Probes:` line): after "on your task or package" insert "; skip probes when your brief reads `Probe adapter: none`" so the line reads "... (or `--adapter .superlite/probes/adapter.py`) on your task or package; skip probes when your brief reads `Probe adapter: none`. Fix every failure; ...". Change no other line.
- docs/tools.md probe_run row: insert after the sentence that names `--plan P` filling `--root`, `--adapter`, `--out` and `--log` (mid-row, never at the row's end): "with no adapter and no `--adapter` it prints `probe_run: no adapter, nothing probed` and exits 0, a missing `--adapter` stays exit 2 (#1280);". docs/tools.md run_tests row: after "on an Xcode stack whose command has no rewritable xcodebuild word and names no script that reads the variable it prints one WARNING per command" insert " (none for a `maxapp test` command, whatever options follow; #1281)".
- If a case is not red before the fix for a reason outside #1280, report it (DONE_WITH_CONCERNS) instead of weakening the assertion.

### T2 no warning for maxapp test · Complexity 2 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/suite_stamp.py, skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_wrapper_warning_1281.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 50 LOC, fast tests)
**Consumes:** none
**Produces:** suite_stamp.maxapp_test(command: str) -> bool
**Review Focus:** `test_no_warning_for_a_maxapp_test_command`, `test_other_commands_still_warn`, `test_maxapp_test_reads_any_options`, `test_platform_reader_unchanged`
**Test code (verbatim):** new file tests/scripts/test_wrapper_warning_1281.py:
```python
"""#1281: no shared-DerivedData warning for a `maxapp test` command, whatever options follow."""
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_tests as rt  # noqa: E402
import suite_stamp as ss  # noqa: E402


def xcode_root(tmp_path):
    root = tmp_path / "root"
    (root / "App.xcodeproj").mkdir(parents=True)
    tree = root / ".superlite" / "trees" / "worker-W1"
    tree.mkdir(parents=True)
    return root, tree


@pytest.mark.parametrize("cmd", [
    "maxapp test",
    "maxapp test --ios",
    "maxapp test --only AppTests/FooTests",
    "maxapp test --ios --only AppTests/FooTests --only AppTests/BarTests",
    "/usr/local/bin/maxapp test --only 'AppTests/Foo Tests'",
])
def test_no_warning_for_a_maxapp_test_command(tmp_path, cmd):
    root, tree = xcode_root(tmp_path)
    assert rt.wrapped_build_warning(cmd, tree, root, "swift") is None


@pytest.mark.parametrize("cmd", [
    "maxapp build",
    "maxapp",
    "maxapptest test --only A/B",
    "sh maxapp test --only A/B",
    "maxapp test 'unclosed",
])
def test_other_commands_still_warn(tmp_path, cmd):
    root, tree = xcode_root(tmp_path)
    line = rt.wrapped_build_warning(cmd, tree, root, "swift")
    assert line is not None and "builds in the shared DerivedData" in line


def test_maxapp_test_reads_any_options():
    assert ss.maxapp_test("maxapp test") is True
    assert ss.maxapp_test("maxapp test --only A/B") is True
    assert ss.maxapp_test("/opt/bin/maxapp test --ios --only A/B") is True
    assert ss.maxapp_test("maxapp build") is False
    assert ss.maxapp_test("xcodebuild test -scheme X") is False
    assert ss.maxapp_test("") is False
    assert ss.maxapp_test("maxapp test 'unclosed") is False


def test_platform_reader_unchanged():
    assert ss.maxapp_platforms("maxapp test --only A/B") is None
    assert ss.maxapp_platforms("maxapp test --ios") == ["macOS", "iOS"]
```
**Steps:** 1 write the test file, 2 run it: the three narrowed cases of `test_no_warning_for_a_maxapp_test_command` and `test_maxapp_test_reads_any_options` FAIL (report the summary line as `Red run:`), 3 implement the Notes, 4 run the file, then `--affected` for run_tests.py and suite_stamp.py: PASS.
**Notes:**
- suite_stamp.py: `def maxapp_test(command: str) -> bool:` right after `maxapp_platforms`: shlex.split (ValueError: False); True when the words are at least two, `Path(words[0]).name == "maxapp"` and `words[1] == "test"`. Add "; maxapp_test tells any `maxapp test` command, whatever options follow (#1281)" to the module docstring before its closing issue list.
- run_tests.py `wrapped_build_warning`: replace `suite_stamp.maxapp_platforms(command) is not None` with `suite_stamp.maxapp_test(command)`, and its trailing comment with "a maxapp test command builds in the pool, with no -derivedDataPath, whatever options follow (#627, #1281)". Nothing else changes.
- tests/scripts/test_run_tests_stamp_639.py:121-122 keep passing unchanged.

## Review Focus

Package probes (CLI, probe_run): categories input (missing adapter, explicit vs default path) and state (`--commit` returns before any checkout). Risk: a missing explicit `--adapter` must stay exit 2.
Package warning (library, run_tests): category input (command words, quoting, an unparsable command). Risk: a command that is not `maxapp test` (another first word, `maxapp build`) must still warn.
**Probe entry:** none (both changes are argv and string branches the named tests cover)

## Self-review

Coverage: #1280 exit 0, explicit exit 2 and reviewer text map to T1; #1281's narrowed command maps to T2. No placeholders. Two tasks, no shared file, no edges. Produces are module names the tests import.
