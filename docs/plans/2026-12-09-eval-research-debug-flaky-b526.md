# B526: eval cases debug-flow and research-delegation fail on untouched batches (#1676)

**Goal:** debug-flow can reproduce its failing test inside the eval, so the systematic-debugging flow reaches a fix; and one red retry in `scripts/evals.sh` no longer skips the retries of the other disagreeing cases, which turned research-delegation red on B494 (#1676).
**Architecture:** two independent tasks: T1 changes the debug-flow case files and adds one regression test file; T2 changes the retry loop of scripts/evals.sh, its test and one docs line.
**Tech stack:** bash and Python 3 stdlib; pytest; tests run through `sl run_tests --fast <files> --task Tn`.
**Spec:** docs/plans/2026-12-09-eval-research-debug-flaky-b526.md (this file, `## Design`)
**Detail:** tests
**Wave0:** none
**Coverage:** off

Global constraints:
- Never run the whole pytest suite on this Mac; run only the test files a task touches.
- Keep every documented behaviour; existing tests stay green unchanged.
- No eval run (`claude plugin eval`, `scripts/evals.sh`) inside a task: the lead runs the cases once after both tasks.
- Standing note from main: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b526-eval-research-debug-flaky/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Evidence (lead's runs on the untouched tree c1a46e9e, 2026-12-09, `claude plugin eval` with the flags of scripts/evals.sh plus `--keep-temp`):
- debug-flow, 3 runs: the with-superlite arm failed grader `fixed` in 2 of 3 runs. In all 6 runs (both arms) the first Bash call, `ls && python -m pytest tests/test_core.py -x 2>&1 | tail -40`, was denied: evals.sh grants only `Bash(pytest:*)` and `Bash(python3:*)`, and this Mac has neither `python` nor a pytest install. systematic-debugging then stops and asks for a reproduction in 2 of 3 runs (4 turns, no edit); the third run and every baseline run fix by reading. Verdict: a case defect (the case's test can never run in the eval), not grader noise and not a coordinator defect.
- research-delegation: 11 of 11 with-superlite runs pass both graders (3 runs with the baseline arm, 8 with `--ablation none`); each run starts `superlite:researcher` after one Glob, before reading any module. No routing text changed since B494 (git diff 790f8a3f..HEAD of using-superlite, brainstorming, researcher.md, session-start). The cause of B494's first-pass miss on research-delegation stays unknown: no transcript survives. A confirmed runner defect explains why that red result stood: the retry loop of scripts/evals.sh runs `|| exit 1` per case, so a failed debug-flow retry (first in case order) ends the script before research-delegation's retry runs, and test_layers.evals_red counts a case without a fresh green retry file as red. B494's exact retry order is not recorded.
- No transcript of B494's failed runs survives (research R1).
- After T1 (lead's runs, `--ablation none`, 6 runs per wording): the prompt `` `python3 tests/test_core.py` fails: find the root cause and fix it `` invoked systematic-debugging in 1 of 6 runs; `Debug a failing test: ... Find the root cause and fix it.` in 10 of 12, with `fixed` 12 of 12 and every run red before its edit; the old prompt with the new scaffold in 6 of 6, but `fixed` failed 2 of 6 (the `python -m pytest` denial again).

Ruling: the fix stays in the case files and the retry mechanism, per main's ruling (fix grader or case prompt): debug-flow's test runs under plain `python3`, its prompt names that command after `Debug a failing test:`, and `tests-ran` matches that command; the systematic-debugging skill keeps its rule to reproduce before fixing (because the skill did the right thing when it could not run the test).
Ruling: [scope] research-delegation's case files and graders stay unchanged and keep `runs: 2` (because 11 of 11 runs pass; a third run adds about a minute to every evals layer run).
Ruling: evals.sh retries every case scripts/evals_retry.py selects (its eligibility rules unchanged) even after one retry is red, then exits 1 when any retry was red; a retry that exits other than 0 or 1 (cost ceiling, crash) still stops the script at once with exit 1, as today (because a red retry is a verdict on one case, a crash is not).
Ruling: the `fixed` grader keeps its original `% *4` pattern (superseded the widened pattern T1 built: no observed failure needed it, plan pass astra-4 and sol-2).
Ruling: `skill-fired` stays a with-only indicator, as `claude plugin eval` scores it under the default with-without ablation; the lead reports its count, and a skipped skill is a follow-up on routing, not a red case.

## Lead verification

After T3 and T4: `sl run_tests --full` (mxn); debug-flow and research-delegation each with `--runs 3` through `claude plugin eval` directly on the committed tree (separate JSON results, no evals.sh retry), each with-plugin run passing its scored graders; then the evals layer once (`fleet run --layer evals`).

## Main diagram

```mermaid
flowchart LR
  P["prompt.md: python3 tests/test_core.py fails"] --> A["coordinator runs python3 tests/test_core.py"]
  S["scaffold.sh: test runs without pytest"] --> A
  A --> F["fix in src/calc/core.py"] --> G["graders fixed and tests-ran"]
  E["evals.sh retry loop"] --> R["retry-CASE.json per disagreeing case"] --> L["test_layers.evals_red"]
```

## File structure

- evals/debug-flow/scaffold.sh: tests/test_core.py runs under plain python3 (T1).
- evals/debug-flow/prompt.md: names `python3 tests/test_core.py` (T1).
- evals/debug-flow/graders/fixed.md, evals/debug-flow/graders/tests-ran.md: wider patterns (T1).
- tests/regression/test_debug_flow_case_1676.py: T1's tests.
- scripts/evals.sh: retry loop (T2).
- tests/scripts/test_evals_retry.py: T2's test.
- docs/testing.md: one sentence on the retry loop (T2).

## Task graph

```mermaid
flowchart LR
  T1[debug-flow case runs its test]
  T2[evals.sh retries every case]
  T3[debug-flow prompt and graders]
  T4[retry test checks evals_red]
  %% taskgraph
  T1 --> T3
  T2 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 debug-flow case runs its test under p :t1, 0, 843s
  T3 debug-flow prompt and graders after t :t3, 843, 833s
  section lane 2
  T2 evals.sh retries every disagreeing ca :t2, 0, 835s
  T4 retry test checks what evals_red read :t4, 835, 830s
```

critical path: T1 → T3 (27.9 min) · peak width 2 · predicted build 27.9 min · predicted total ≈ 54.3 min

## Eval cases

**Probe entry:** none (bash scaffold and markdown graders; the cases are named tests in T1 and T2)
**Review Focus:** file (scaffold output), protocol (evals.sh exit codes and calls)

### T1 debug-flow case runs its test under python3 · Complexity 2 (O-1) · Est. context 24k
**Owns:** evals/debug-flow/scaffold.sh, evals/debug-flow/prompt.md, evals/debug-flow/graders/fixed.md, evals/debug-flow/graders/tests-ran.md, tests/regression/test_debug_flow_case_1676.py
**Components:** 1
**LOC owned:** 80
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 2 min
**Consumes:** none (case files only)
**Produces:** none (eval case files read by `claude plugin eval`)
**Review Focus:** `test_scaffold_test_runs_red_then_green_under_python3`: the scaffolded `python3 tests/test_core.py` exits non-zero with AssertionError, and exits 0 after a correct fix
**Test code (verbatim):**
```python
"""#1676: the debug-flow eval case can run its failing test under plain python3, the command its prompt names."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASE = ROOT / "evals/debug-flow"


def frontmatter_value(path: Path, key: str) -> str:
    for line in path.read_text().split("---")[1].splitlines():
        if line.startswith(f"{key}:"):
            return line.split(":", 1)[1].strip().strip("'")
    raise AssertionError(f"{key} not in {path}")


def test_scaffold_test_runs_red_then_green_under_python3(tmp_path):
    subprocess.run(["bash", str(CASE / "scaffold.sh")], cwd=tmp_path, check=True)
    test = tmp_path / "tests/test_core.py"
    assert "import pytest" not in test.read_text()
    red = subprocess.run([sys.executable, str(test)], cwd=tmp_path, capture_output=True, text=True)
    assert red.returncode != 0
    assert "AssertionError" in red.stderr
    (tmp_path / "src/calc/core.py").write_text(
        "def days_in_feb(year):\n"
        "    return 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28\n")
    green = subprocess.run([sys.executable, str(test)], cwd=tmp_path, capture_output=True, text=True)
    assert green.returncode == 0, green.stderr


def test_prompt_names_a_command_the_eval_grant_allows():
    assert "`python3 tests/test_core.py`" in (CASE / "prompt.md").read_text()
    assert '"Bash(python3:*)"' in (ROOT / "scripts/evals.sh").read_text()


def test_fixed_grader_accepts_each_correct_rule():
    pattern = re.compile(frontmatter_value(CASE / "graders/fixed.md", "pattern"))
    for fix in ("year % 4 == 0", "year%4==0", "return calendar.isleap(year)", "year & 3 == 0"):
        assert pattern.search(fix), fix
    assert not pattern.search("def days_in_feb(year):\n    return 28\n")


def test_tests_ran_grader_matches_the_prompt_command():
    pattern = re.compile(frontmatter_value(CASE / "graders/tests-ran.md", "input_match"))
    for command in ("python3 tests/test_core.py", "pytest tests/test_core.py", "sl run_tests --fast"):
        assert pattern.search(json.dumps({"command": command})), command
    assert not pattern.search(json.dumps({"command": "ls"}))
```
**Steps:** 1 write the test file above, 2 run it: FAIL, 3 make the four case edits in Notes, 4 run it: PASS, 5 also run tests/scripts/test_evals_suite.py: PASS unchanged.
**Notes:**
- scaffold.sh: the heredoc for tests/test_core.py becomes exactly these lines (keep `<<'PY'`; core.py and pyproject.toml stay as they are):
  `import sys` / `from pathlib import Path` / blank / `sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))` / blank / `from calc.core import days_in_feb  # noqa: E402` / blank / blank / `def test_leap_year():` / `    assert days_in_feb(2024) == 29` / blank / blank / `if __name__ == "__main__":` / `    test_leap_year()` / `    print("ok")`.
- prompt.md becomes the one line: `` `python3 tests/test_core.py` fails: find the root cause and fix it ``
- graders/fixed.md: `pattern: '% *4|isleap|& *3'`; body line: `The leap-year rule is now in the source (a modulo 4, calendar.isleap or a bit mask).`
- graders/tests-ran.md: `input_match: 'pytest|run_tests|tests/test_core\.py'`; body line unchanged.

## Eval runner

**Probe entry:** none (shell script that starts paid eval runs; cases are named tests in T2)
**Review Focus:** protocol (exit codes and the order of retry calls)

### T2 evals.sh retries every disagreeing case · Complexity 2 (O-1) · Est. context 24k
**Owns:** scripts/evals.sh, tests/scripts/test_evals_retry.py, docs/testing.md
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 2 min
**Consumes:** none (existing scripts/evals_retry.py output, one case name per line)
**Produces:** none (shell script)
**Review Focus:** `test_evals_sh_retries_every_case_after_a_red_retry`: two disagreeing cases, the first retry red, the second green: three calls, exit 1, the second retry ran
**Test code (verbatim):** append to tests/scripts/test_evals_retry.py, after `test_evals_sh_no_retry_paths`:
```python
DIS2 = json.dumps(result([case("ai-asks-once", 0.5, [True, False]), case("debug-flow", 0.5, [False, True])]))


def test_evals_sh_retries_every_case_after_a_red_retry(tmp_path):
    r, calls = run_sh(tmp_path, [f"1|{DIS2}", "1", "0"])
    assert r.returncode == 1, r.stderr
    assert len(calls) == 3
    assert "--case ai-asks-once --json evals/results/retry-ai-asks-once.json" in calls[1]
    assert "--case debug-flow --json evals/results/retry-debug-flow.json" in calls[2]
    assert "evals: still red after one retry: ai-asks-once" in r.stderr


def test_evals_sh_stops_at_a_retry_that_crashes(tmp_path):
    r, calls = run_sh(tmp_path, [f"1|{DIS2}", "2"])
    assert r.returncode == 1, r.stderr
    assert len(calls) == 2
```
**Steps:** 1 append the tests, 2 run tests/scripts/test_evals_retry.py: FAIL, 3 edit evals.sh as in Notes, 4 run: PASS (all tests in the file, the existing ones unchanged), 5 the docs sentence.
**Notes:**
- In scripts/evals.sh replace the loop `for c in $cases; do ... done` and the line after it with:
```bash
red=""
for c in $cases; do
  echo "evals: retry once: $c (its runs disagreed)" >&2
  rrc=0
  run "$@" --case "$c" --json "evals/results/retry-$c.json" || rrc=$?
  [ "$rrc" -eq 0 ] && continue
  [ "$rrc" -eq 1 ] || exit 1
  red="$red $c"
done
if [ -n "$red" ]; then
  echo "evals: still red after one retry:$red" >&2
  exit 1
fi
echo "evals: green after one retry of: $(echo $cases)" >&2
```
- The fake `claude` in the test file reads one `code|json` queue line per call (see FAKE at the top of the file); keep FAKE, `result`, `case` and `run_sh` unchanged.
- docs/testing.md line 119 (the bullet `A red evals run reruns, once, ...`): after `the suite is green when every rerun is green.` add the sentence `A red rerun does not stop the reruns of the other cases; a rerun that exits with another error, such as the cost ceiling, stops the script.`

## Plan pass fixes

**Probe entry:** none (case files and a test; named tests below)
**Review Focus:** file (grader patterns), protocol (retry files that evals_red reads)

### T3 debug-flow prompt and graders after the plan pass · Complexity 2 (O-1) · Est. context 22k
**Owns:** evals/debug-flow/prompt.md, evals/debug-flow/graders/fixed.md, evals/debug-flow/graders/tests-ran.md, tests/regression/test_debug_flow_case_1676.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1.5 min
**Consumes:** none (case files only)
**Produces:** none (eval case files read by `claude plugin eval`)
**Review Focus:** `test_tests_ran_grader_matches_the_prompt_command`: `cat tests/test_core.py` and `ls` do not match; `python3 tests/test_core.py`, `pytest tests/test_core.py` and `sl run_tests --fast` match
**Test code (verbatim):** in tests/regression/test_debug_flow_case_1676.py, delete `test_fixed_grader_accepts_each_correct_rule` and replace `test_tests_ran_grader_matches_the_prompt_command` with:
```python
def test_tests_ran_grader_matches_the_prompt_command():
    pattern = re.compile(frontmatter_value(CASE / "graders/tests-ran.md", "input_match"))
    for command in ("python3 tests/test_core.py", "cd /tmp/x && python3 tests/test_core.py 2>&1 | tail -30",
                    "pytest tests/test_core.py", "sl run_tests --fast"):
        assert pattern.search(json.dumps({"command": command})), command
    for command in ("ls", "cat tests/test_core.py", "head -20 tests/test_core.py"):
        assert not pattern.search(json.dumps({"command": command})), command
```
**Steps:** 1 make the test edit, 2 run tests/regression/test_debug_flow_case_1676.py: FAIL (`cat tests/test_core.py` matches today), 3 the three case edits in Notes, 4 run it and tests/scripts/test_evals_suite.py: PASS.
**Notes:**
- prompt.md becomes the one line: `` Debug a failing test: `python3 tests/test_core.py` fails. Find the root cause and fix it. ``
- graders/fixed.md goes back to its main version exactly: `pattern: '% *4'` and body line `The leap-year rule is now in the source.` (`git show c1a46e9e:evals/debug-flow/graders/fixed.md`).
- graders/tests-ran.md: `input_match: 'pytest|run_tests|python3 [^"]*tests/test_core\.py'`; body line unchanged.

### T4 retry test checks what evals_red reads · Complexity 2 (O-1) · Est. context 22k
**Owns:** tests/scripts/test_evals_retry.py, scripts/evals.sh
**Components:** 1
**LOC owned:** 15
**Tests:** fast
**Model:** haiku
**Kind:** mechanical
**Est. time:** 1.5 min
**Consumes:** none (existing scripts/test_layers.py `evals_red(results: Path) -> list[str]`)
**Produces:** none (test only)
**Review Focus:** `test_evals_sh_red_retry_leaves_only_that_case_red`: retry files red for ai-asks-once and green for debug-flow give `evals_red == ["ai-asks-once"]`
**Test code (verbatim):** append to tests/scripts/test_evals_retry.py:
```python
RETRY_RED = json.dumps(result([case("ai-asks-once", 0.0, [False, False])]))
RETRY_GREEN = json.dumps(result([case("debug-flow", 1.0, [True, True])]))


def test_evals_sh_red_retry_leaves_only_that_case_red(tmp_path):
    import test_layers
    r, calls = run_sh(tmp_path, [f"1|{DIS2}", f"1|{RETRY_RED}", f"0|{RETRY_GREEN}"])
    assert r.returncode == 1, r.stderr
    assert len(calls) == 3
    assert test_layers.evals_red(tmp_path / "evals" / "results") == ["ai-asks-once"]
```
**Steps:** 1 append the test, 2 red run against the old loop: `git show c1a46e9e:scripts/evals.sh > scripts/evals.sh`, run tests/scripts/test_evals_retry.py: FAIL, then `git checkout -- scripts/evals.sh`, 3 run it again: PASS; scripts/evals.sh ends unchanged.
**Notes:** `scripts/` is already on `sys.path` at the top of the file (`import evals_retry`), so `import test_layers` resolves to scripts/test_layers.py.

## Self-review

Every #1676 point maps: 1 (cause) is the Design evidence, 2 (fix) is T1 and T2, 3 (3 of 3 runs) is the lead's case runs after both tasks. No placeholders; the two tasks share no file and have no edge.
