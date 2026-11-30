# B353: the raw-test-run rewrite keeps pytest verdict options and says what it drops (#1181)

**Goal:** a coordinator's raw `uv run pytest -q --cov=pkg --cov-fail-under=90 2>&1 | tail -2` is rewritten to `sl run_tests --full -- --cov=pkg --cov-fail-under=90 | tail -2`, so the coverage gate survives; every word the rewrite drops is named in `additionalContext`; the `rule-rewrite` row's target starts with the test segment, not the command's `S=...; cd ...` head.
**Architecture:** one bash PreToolUse hook, `hooks/rewrite-test-runs`, its coordinator rewrite loop (about lines 612-666): a new word classifier for the segment after the runner, the rewritten segment gains `-- <args>`, the context gains a passed and a dropped clause, the row target becomes per-segment pairs. Docs: the coordinator bullet of `docs/hooks.md`.
**Tech stack:** bash builtins only (the hook's existing rule); pytest via `sl run_tests`.
**Spec:** issue #1181 ("Collect the non-path options of the segment, append them after `--` in the rewritten call, and list them in `additionalContext`. Put the rewritten test segment first in the logged target."); main's ruling: "Pass them after -- and list them".
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: hooks/rewrite-test-runs, tests/scripts/test_rewrite_pytest_options_1181.py (new), tests/scripts/test_rewrite_test_runs.py, docs/hooks.md and this plan. Another `tests/scripts/test_rewrite_*.py` whose pin the new rule changes may be updated (name each in the report); never edit run_tests.py or any file under skills/.
- The hook stays bash builtins only (no new external process), fails open (exit 0) except a denial (exit 2); the subagent and fleet-worker block (isolate stack, own-tests-cmd, task-test-run) is unchanged.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b353-rewrite-test-runs-options/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: main's ruling for #1181: verdict-changing pytest options pass after `--` on the rewritten call and are listed in additionalContext.
Ruling: output, report, cache and worker-count options that run_tests sets itself are dropped and listed, not passed: run_tests counts any pass-through as a narrowed fast run (no full-suite lock, no unit stamp), so passing `-q` would turn every `pytest -q` into a fast run (lead's ruling).
Ruling: adjacent fix: a known value option takes the next word as its value, never as a test path, so `pytest --ignore tests/slow` no longer becomes `--fast tests/slow`; the outside-root check (`seg_out`, B123) keeps its old view of every path-like word (lead's ruling).
Ruling: other runners (npm, yarn, pnpm, bun, vitest, jest, go, cargo, dotnet, unittest) pass nothing: run_tests appends `-- <args>` to the project's test command, which need not be that runner; their dropped words are listed (lead's ruling).
Ruling: bare non-path words (`tests`, a node id without `/`) stay dropped as today and are listed; file redirects are listed, fd duplications (`2>&1`, `>&2`) are not (lead's ruling).
Ruling: the row target is one `<test segment as written> -> <rewritten call>` pair per test segment, joined by `; `, each side at most 200 characters; `command` and `rewritten` keep the whole commands. `run_in_background` stays: #1181's Expected asks no change there (lead's ruling).

## Main diagram

```mermaid
flowchart TB
  S["coordinator Bash segment"] --> T{"known runner, not --collect-only"}
  T -- no --> K["kept as written"]
  T -- yes --> M["lift pytest -m EXPR"]
  M --> W["classify each word after the runner"]
  W --> P["test path: --fast"]
  W --> A["pytest verdict option: after --"]
  W --> D["dropped: output, report, cache, worker option, bare word, file redirect"]
  P --> R["sl run_tests --fast|--full [-m EXPR] [-- args]"]
  A --> R
  D --> C["additionalContext: passed ...; dropped ..."]
  R --> I["rule-rewrite row: segment -> rewritten"]
```

## File structure

- hooks/rewrite-test-runs: the coordinator rewrite loop, the row and output block after it, the header comment.
- tests/scripts/test_rewrite_pytest_options_1181.py: new; the issue command, pass-through, drops, other runners, row target, Monitor text.
- tests/scripts/test_rewrite_test_runs.py: the two pins the new rule changes (`pytest -x tests/test_a.py`, `cd app && pytest -x`).
- docs/hooks.md: the coordinator `rewrite-test-runs` bullet (line 33).

## Task graph

```mermaid
flowchart LR
  T1[pytest options pass-through]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 pytest options pass-through :t1, 0, 676s
```

critical path: T1 (11.3 min) · peak width 1 · predicted build 11.3 min · predicted total ≈ 29.8 min

## Test layers

**Probe entry:** none (a bash hook read through subprocess; its cases are the named tests in T1)

### T1 pytest options pass-through · Complexity 4 (O-1) · Est. context 55k
**Owns:** hooks/rewrite-test-runs, tests/scripts/test_rewrite_pytest_options_1181.py, tests/scripts/test_rewrite_test_runs.py, docs/hooks.md
**Components:** 1
**LOC owned:** 190
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Review Focus:** encoding (redirect placeholders `\x02`/`\x03` restored in every listed word, JSON escaping of the context), state (one pass and one drop list across several test segments), protocol (stdout JSON shape unchanged); `test_issue_command_keeps_the_coverage_gate`, `test_output_options_drop_and_keep_the_full_run`, `test_row_target_starts_with_the_test_segment`, `test_outside_path_as_option_value_still_left_as_written`.
**Behaviour (hooks/rewrite-test-runs, coordinator loop only):**
1. For each test segment (after the `-m EXPR` lift and the quote check, as today) classify the words after the runner (`$work` minus `BASH_REMATCH[0]` of `re_test`), left to right, split on blanks with no globbing (`read -r -a` or `set -f`), into paths, pass and drop:
   a. A redirect operator and its target word, or a glued redirect (`re_redir_op`, `re_redir_glued`): drop, except an fd duplication (`2>&1`, `>&2`, `1>&2`: a `\x02` placeholder whose rest is digits or `-`), which is skipped unlisted.
   b. A value option: `-k -p -c -o -W -n -r --maxfail --deselect --ignore --ignore-glob --rootdir --confcutdir --basetemp --override-ini --config-file --import-mode --cov --cov-report --cov-fail-under --cov-config --cov-context --junitxml --junit-xml --tb --capture --color --code-highlight --durations --durations-min --log-level --log-cli-level --log-file --timeout --dist --numprocesses --maxprocesses --verbosity --lfnf --last-failed-no-failures`, written alone, takes the next word as its value when that word does not start with `-` and is not a redirect; option and value form one item. A glued form (`--opt=v`, `-kfoo`, `-n4`, `-rA`) is one word. This applies to pytest segments only.
   c. Pytest only, dropped items (option with its glued or separate value): any word matching `^-[qvsl]+$`; `-r`; `--quiet --verbose --verbosity --no-header --no-summary --showlocals --full-trace --disable-warnings --disable-pytest-warnings --no-fold-skipped --fold-skipped --tb --capture --color --code-highlight --durations --durations-min` (output); `--junitxml --junit-xml` and `-o` whose value starts with `junit_family=` (report); `--lf --last-failed --ff --failed-first --nf --new-first --sw --stepwise --sw-skip --stepwise-skip --cache-clear --lfnf --last-failed-no-failures` and `-p no:cacheprovider` (cache); `-n --numprocesses --maxprocesses --dist` (workers).
   d. Pytest only: any other word starting with `-` (with its value per b) goes to pass, verbatim, in order. A stacked short word with a letter outside `qvsl` (`-xq`) passes whole.
   e. A test path by `files_from_seg`'s rule (holds `/` or `\`, or ends in a listed test extension; `/dev/null` and `nul` skipped as today): paths.
   f. Anything else (a bare word, `--`, every non-path word of a non-pytest runner): drop.
2. The rewritten segment is ` $sl_base --fast <paths>` or ` $sl`, then ` -m <mk>` when lifted, then ` -- <pass words joined by one space>` when pass is not empty, then one blank, as today. `files_from_seg` itself and `seg_out` stay unchanged.
3. `additionalContext` is today's text, then when pass is not empty `; passed to pytest after --: <pass words> (run_tests counts a run with pass-through args as a fast run)`, then when drop is not empty `; dropped: <drop words> (not passed on; to pass one, run `sl run_tests --full -- <args>`)`. Words across all test segments of the command, in order, one blank apart, placeholders restored (`\x02` to `>&`, `\x03` to `&>`), JSON-escaped. Description and mode stay as today (`fast` when any segment had paths).
4. The `rule-rewrite` row's `target` and the `tel_gate rewrite raw-test-run` target: per test segment `<segment as written, trimmed> -> <rewritten segment, sl path shortened to sl, trimmed>`, each side with placeholders restored, control characters as spaces and at most 200 characters, pairs joined by `; `. `command` and `rewritten` stay the whole commands (200 characters each). `deny_monitor` keeps `$orig -> $short` and prints the full rewritten command.
5. The header comment line about `-m EXPR` also says: pytest verdict options pass after `--`, output, report, cache and worker options drop, and the context names both lists. docs/hooks.md line 33 gets the same in one or two sentences, citing #1181.
**Test code (verbatim):** tests/scripts/test_rewrite_pytest_options_1181.py:
```python
"""hooks/rewrite-test-runs (#1181): a coordinator's raw pytest run keeps its verdict options after `--` on the
rewritten `sl run_tests`; output, report, cache and worker options run_tests sets itself are dropped, and the
additionalContext names what passed and what dropped. The rule-rewrite target starts with the test segment."""
import json

import pytest
from test_rewrite_test_runs import SLFAST, SLFULL, proj, rewritten, run  # noqa: F401  (proj is a fixture)

BASE = ("raw test run rewritten to a background sl run_tests --{mode}; its result arrives as a notification and in "
        ".superlite/test-summary.json; use `sl run_tests --wait` only at the final gate")
PASSED = "; passed to pytest after --: {words} (run_tests counts a run with pass-through args as a fast run)"
DROPPED = "; dropped: {words} (not passed on; to pass one, run `sl run_tests --full -- <args>`)"


def ctx(r):
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def rows(proj):
    return [json.loads(ln) for ln in (proj / ".superlite" / "incidents.jsonl").read_text().splitlines()]


def test_issue_command_keeps_the_coverage_gate(proj):
    r = run(proj, "uv run pytest -q --cov=pkg --cov-fail-under=90 2>&1 | tail -2")
    assert rewritten(r).strip() == f"{SLFULL} -- --cov=pkg --cov-fail-under=90 | tail -2"
    assert ctx(r) == (BASE.format(mode="full") + PASSED.format(words="--cov=pkg --cov-fail-under=90")
                      + DROPPED.format(words="-q"))


@pytest.mark.parametrize("cmd,mode,want", [
    ("pytest -x", "full", f"{SLFULL} -- -x"),
    ("pytest -xq", "full", f"{SLFULL} -- -xq"),
    ("pytest --maxfail=2 tests/test_a.py", "fast", f"{SLFAST} tests/test_a.py -- --maxfail=2"),
    ("pytest --maxfail 2 tests/test_a.py", "fast", f"{SLFAST} tests/test_a.py -- --maxfail 2"),
    ("pytest -k smoke tests/test_a.py", "fast", f"{SLFAST} tests/test_a.py -- -k smoke"),
    ("pytest -p myplugin", "full", f"{SLFULL} -- -p myplugin"),
    ("pytest --cov src/pkg tests/test_a.py", "fast", f"{SLFAST} tests/test_a.py -- --cov src/pkg"),
    ("pytest --ignore tests/slow", "full", f"{SLFULL} -- --ignore tests/slow"),
    ("pytest -W error --strict-markers", "full", f"{SLFULL} -- -W error --strict-markers"),
    ("pytest -m slow -x tests/test_a.py", "fast", f"{SLFAST} tests/test_a.py -m slow -- -x"),
    ("python -m pytest --cov=pkg --cov-report=term-missing", "full",
     f"{SLFULL} -- --cov=pkg --cov-report=term-missing"),
])
def test_verdict_options_pass_after_double_dash(proj, cmd, mode, want):
    r = run(proj, cmd)
    assert rewritten(r, mode=mode).strip() == want
    assert "; passed to pytest after --: " in ctx(r) and "; dropped:" not in ctx(r)


@pytest.mark.parametrize("cmd,dropped", [
    ("pytest -q", "-q"),
    ("pytest -vv -rA --tb=short", "-vv -rA --tb=short"),
    ("pytest --tb short -s", "--tb short -s"),
    ("pytest -n 4 --lf", "-n 4 --lf"),
    ("pytest --junitxml=out.xml -p no:cacheprovider", "--junitxml=out.xml -p no:cacheprovider"),
    ("uv run python -m pytest tests", "tests"),
    ("pytest -q >out.log", "-q >out.log"),
    ("pytest > out.log", "> out.log"),
])
def test_output_options_drop_and_keep_the_full_run(proj, cmd, dropped):
    r = run(proj, cmd)
    assert rewritten(r).strip() == SLFULL
    assert ctx(r) == BASE.format(mode="full") + DROPPED.format(words=dropped)


def test_fd_duplication_is_not_listed(proj):
    r = run(proj, "pytest 2>&1")
    assert rewritten(r).strip() == SLFULL
    assert ctx(r) == BASE.format(mode="full")


def test_plain_paths_keep_the_old_context(proj):
    r = run(proj, "pytest tests/test_a.py tests/test_b.py")
    assert rewritten(r, mode="fast").strip() == f"{SLFAST} tests/test_a.py tests/test_b.py"
    assert ctx(r) == BASE.format(mode="fast")


@pytest.mark.parametrize("cmd,mode,want,dropped", [
    ("npm run test -- --watch=false", "full", SLFULL, "-- --watch=false"),
    ("go test ./... -run TestX -count=1", "fast", f"{SLFAST} ./...", "-run TestX -count=1"),
    ("cargo test foo", "full", SLFULL, "foo"),
])
def test_other_runners_list_what_they_drop(proj, cmd, mode, want, dropped):
    r = run(proj, cmd)
    assert rewritten(r, mode=mode).strip() == want
    assert ctx(r) == BASE.format(mode=mode) + DROPPED.format(words=dropped)


def test_row_target_starts_with_the_test_segment(proj):
    cmd = "S=/x; cd app && uv run pytest -q --cov=pkg --cov-fail-under=90 2>&1 | tail -2"
    rewritten(run(proj, cmd))
    rec = rows(proj)[-1]
    assert rec["target"] == ("uv run pytest -q --cov=pkg --cov-fail-under=90 2>&1 -> "
                             "sl run_tests --full -- --cov=pkg --cov-fail-under=90")
    assert rec["command"] == cmd
    assert rec["rewritten"].startswith("S=/x; cd app && sl run_tests --full -- --cov=pkg")


def test_row_target_survives_a_long_prefix(proj):
    rewritten(run(proj, "echo " + "x" * 300 + " && pytest -x"))
    assert rows(proj)[-1]["target"] == "pytest -x -> sl run_tests --full -- -x"


def test_two_test_segments(proj):
    r = run(proj, "pytest -x tests/test_a.py && npm test -- --ci")
    assert rewritten(r, mode="fast").strip() == f"{SLFAST} tests/test_a.py -- -x && {SLFULL}"
    assert ctx(r) == BASE.format(mode="fast") + PASSED.format(words="-x") + DROPPED.format(words="-- --ci")
    assert rows(proj)[-1]["target"] == ("pytest -x tests/test_a.py -> sl run_tests --fast tests/test_a.py -- -x; "
                                       "npm test -- --ci -> sl run_tests --full")


def test_monitor_deny_names_the_pass_through(proj):
    raw = json.dumps({"tool_name": "Monitor", "tool_input": {"command": "pytest --cov=pkg --cov-fail-under=90"}})
    r = run(proj, raw=raw)
    assert r.returncode == 2 and "run_tests --full -- --cov=pkg --cov-fail-under=90" in r.stderr


def test_outside_path_as_option_value_still_left_as_written(proj):
    r = run(proj, "pytest --rootdir /elsewhere/proj")
    assert (r.returncode, r.stdout) == (0, "")
```
**Steps:** 1 add the test file and update the two pins in test_rewrite_test_runs.py (`("pytest -x tests/test_a.py", "fast", " tests/test_a.py -- -x")`; `f"cd app && {SLFULL} -- -x "`), 2 run them: FAIL, 3 implement 1-5, 4 run `sl run_tests --fast tests/scripts/test_rewrite_pytest_options_1181.py tests/scripts/test_rewrite_test_runs.py` and every other `tests/scripts/test_rewrite_*.py`, `tests/scripts/test_session_cost_rewrite.py`, `tests/scripts/test_telemetry_gates_933.py`, `tests/scripts/test_finish_closeout.py`: PASS.
**Notes:** the issue command's `| tail -2` is its own segment and stays. A test expectation that disagrees with a behaviour rule above: the rule wins only if the test is wrong by it; report the case.
