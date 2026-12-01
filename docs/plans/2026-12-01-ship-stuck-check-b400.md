# Superlite: ship merge stops on a stuck check (B400: #1291)

**Goal:** after a `maxapp ship` timeout, `sl backlog ship B merge` recognises a check run that has a conclusion but a status other than `COMPLETED` (stuck), names it and its rerun command, and stops instead of answering a healthy-wait RERUN (#1291).
**Architecture:** `backlog_ship._stuck` reads the PR's `statusCheckRollup` items and words the stuck ones plus their rerun commands; `_pr_wait` returns `(healthy_text, stuck_text)`; `_merge`'s rc 4 branch stops on a stuck text before the healthy-wait and counted-run paths.
**Tech stack:** Python 3.10+ stdlib, pytest through `sl run_tests`.
**Spec:** this file, section Design; issue #1291.
**Detail:** tests
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry.
- Files other open batches own (never edit): every file except `skills/subagent-driven-development/scripts/backlog_ship.py` and the new `tests/scripts/test_backlog_ship_stuck_1291.py`. Existing tests stay green; an existing test file is never edited. An existing test whose verdict your change flips: stop and report NEEDS_CONTEXT with the test, the command and both verdicts. No version edits.
- Verify with `sl run_tests --fast tests/scripts/test_backlog_ship_stuck_1291.py --task T1`, then once more with `tests/scripts/test_backlog_ship.py tests/scripts/test_backlog_ship_587_588.py tests/scripts/test_backlog_ship_from_main.py`.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b400-ship-stuck-check/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit

## Design

Ruling: #1291 (main's ruling): a check that has a conclusion but is not COMPLETED stops the merge and names the rerun command.
Ruling: #1291 (lead's): a rollup item is stuck when its `status` (upper-cased) is non-empty and not `COMPLETED` and its `conclusion` is non-empty; a StatusContext (no `status`) is never stuck. Its name is `name`, else `context`, else `check`.
Ruling: #1291 (lead's): the rerun command of a stuck item is `gh run rerun <id> -R <repo>` when its `detailsUrl` (else `targetUrl`) holds `/actions/runs/<id>`; otherwise `<name> at <url>`, or `<name> on GitHub` without a URL; equal commands are named once, in rollup order.
Ruling: #1291 (lead's): the stop applies on `maxapp ship` exit 4 while `gh pr view` reads the PR OPEN (DIRTY or a red check do not matter), before the healthy-wait and counted-run paths; it counts neither `ship_runs` nor `ship_waits`.
Ruling: #1291 (lead's): a lead's stop parks the batch (reason `BLOCKED: <stuck text>`), releases the ship lock and exits 3, as the 5-timeouts stop does, since a lead cannot run `gh run rerun` (an outside-service write); main's `--from-main` stop goes through `_give_up(ctx, 3, ...)`.
Ruling: B400 adds the new test file tests/scripts/test_backlog_ship_stuck_1291.py (no open batch lists it).
Ruling: accept predicted 15.5 min vs target 11 - one task in one file has no split; the forecast carries the per-run overhead.

```mermaid
flowchart LR
  M["_merge: maxapp ship exit 4"] --> W["_pr_wait: gh pr view"]
  W --> S["_stuck(items, repo)"]
  S -->|stuck text| P["BLOCKED exit 3: park, lock released"]
  W -->|healthy text| R["RERUN healthy wait, not counted"]
  W -->|neither| C["RERUN run N of 5"]
```

## File structure

- `skills/subagent-driven-development/scripts/backlog_ship.py`: `_stuck` (new), `_pr_wait` (returns a pair), `_merge` rc 4 branch, module docstring line.
- `tests/scripts/test_backlog_ship_stuck_1291.py`: the #1291 regression tests.

## Task graph

```mermaid
flowchart LR
  T1[stuck check stop]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 stuck check stop :t1, 0, 300s
```

critical path: T1 (5.0 min) · peak width 1 · predicted build 5.0 min · predicted total ≈ 15.5 min (target ✗ 11.0)

## Ship merge

**Probe entry:** none (backlog_ship's entry runs gh and maxapp ship; its cases are named tests in T1)

### T1 stuck check stop · Complexity 3 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/backlog_ship.py, tests/scripts/test_backlog_ship_stuck_1291.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 110 LOC, fast tests)
**Covers:** Design
**Produces:** backlog_ship._stuck(items: list, repo: str) -> str · backlog_ship._pr_wait(ctx: dict) -> tuple
e.g. _stuck([{"name": "test", "status": "IN_PROGRESS", "conclusion": "SUCCESS", "detailsUrl": "https://github.com/o/r/actions/runs/123456/job/789"}], "o/r") -> "stuck check: test (status IN_PROGRESS, conclusion SUCCESS); rerun: gh run rerun 123456 -R o/r"
e.g. _stuck([{"name": "lint", "status": "COMPLETED", "conclusion": "SUCCESS"}], "o/r") -> ""
e.g. _pr_wait(ctx) with an OPEN BEHIND PR #12 and one stuck item -> ("PR #12 BEHIND, 0 checks pending", "PR #12 stuck check: test (status IN_PROGRESS, conclusion SUCCESS); rerun: gh run rerun 123456 -R o/r")
**Review Focus:** `test_stuck_unit_cases`: lower-case status and conclusion are upper-cased, no URL gives `on GitHub`, COMPLETED, pending and StatusContext items give ""; `test_stuck_check_on_a_closed_pr_counts_as_a_run`: CLOSED PR with a stuck item stays `run 1 of 5`
**Test code (verbatim):**
```python
"""#1291: sl backlog ship B merge stops on a check run that has a conclusion but is not COMPLETED (stuck) and names its rerun command."""
import sys
import pytest
from test_backlog_ship import sh, ship, b1, locked  # noqa: F401
from test_backlog_ship_from_main import fm, go  # noqa: F401
from test_backlog_ship_587_588 import pr
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_ship as bsh  # noqa: E402
import backlog_state as bs  # noqa: E402
import ship_lock  # noqa: E402

STUCK = {"__typename": "CheckRun", "name": "test", "workflowName": "CI", "status": "IN_PROGRESS", "conclusion": "SUCCESS",
         "completedAt": "2026-11-20T10:00:00Z", "detailsUrl": "https://github.com/o/r/actions/runs/123456/job/789"}
DONE = {"__typename": "CheckRun", "name": "lint", "status": "COMPLETED", "conclusion": "SUCCESS", "detailsUrl": "https://github.com/o/r/actions/runs/123456/job/790"}
TEXT = "BLOCKED: PR #12 stuck check: test (status IN_PROGRESS, conclusion SUCCESS); rerun: gh run rerun 123456 -R o/r"
LEAD_TAIL = "; lock released, B1 parked: main runs the rerun, then sl backlog ship B1 merge --from-main\n"


@pytest.mark.parametrize("waits", [0, 30])
def test_stuck_check_stops_the_lead_merge(sh, capsys, waits):
    locked(sh, capsys)
    bs.update(bs.path(sh.root), lambda d: bs.batch(d, "B1").update({"ship_waits": waits}))
    sh.replies = {"maxapp ship": (4, "timed out"), "gh pr view": pr(rollup=[STUCK, DONE])}
    assert ship(capsys, "B1", "merge") == (3, TEXT + LEAD_TAIL)
    r = b1(sh)
    assert (r["state"], r["reason"], r["parked_at"], r["ship_waits"]) == ("parked", TEXT, 10_000, waits)
    assert not r.get("ship_runs") and ship_lock.holder(sh.lock) is None


def test_stuck_checks_named_and_reruns_deduped(sh, capsys):
    locked(sh, capsys)
    build = {**STUCK, "name": "build", "status": "QUEUED", "detailsUrl": "https://github.com/o/r/actions/runs/123456/job/791"}
    ext = {"__typename": "CheckRun", "name": "ext", "status": "IN_PROGRESS", "conclusion": "NEUTRAL", "detailsUrl": "https://ci.example.com/b/7"}
    sh.replies = {"maxapp ship": (4, "timed out"), "gh pr view": pr(merge="DIRTY", rollup=[STUCK, build, ext])}
    assert ship(capsys, "B1", "merge") == (3, "BLOCKED: PR #12 stuck checks: test (status IN_PROGRESS, conclusion SUCCESS), "
                                              "build (status QUEUED, conclusion SUCCESS), ext (status IN_PROGRESS, conclusion NEUTRAL); "
                                              "rerun: gh run rerun 123456 -R o/r, ext at https://ci.example.com/b/7" + LEAD_TAIL)


def test_stuck_unit_cases():
    assert bsh._stuck([STUCK], "o/r") == "stuck check: test (status IN_PROGRESS, conclusion SUCCESS); rerun: gh run rerun 123456 -R o/r"
    assert bsh._stuck([{"context": "ci/x", "status": "in_progress", "conclusion": "success"}], "o/r") == \
        "stuck check: ci/x (status IN_PROGRESS, conclusion SUCCESS); rerun: ci/x on GitHub"
    pending = {"__typename": "CheckRun", "name": "p", "status": "IN_PROGRESS", "conclusion": ""}
    status_context = {"__typename": "StatusContext", "context": "ci/y", "state": "SUCCESS", "targetUrl": "https://ci.example.com/1"}
    assert bsh._stuck([DONE, pending, status_context], "o/r") == ""


def test_completed_and_pending_checks_stay_a_healthy_wait(sh, capsys):
    locked(sh, capsys)
    roll = [DONE, {"__typename": "CheckRun", "name": "p", "status": "IN_PROGRESS", "conclusion": ""},
            {"__typename": "StatusContext", "context": "ci/x", "state": "SUCCESS"}]
    sh.replies = {"maxapp ship": (4, "x"), "gh pr view": pr(rollup=roll)}
    assert ship(capsys, "B1", "merge") == (4, "RERUN: sl backlog ship B1 merge (PR #12 BEHIND, 1 checks pending; healthy wait 1 of 30, not counted)\n")
    assert b1(sh)["state"] == "running" and ship_lock.holder(sh.lock)["batch"] == "B1"


def test_stuck_check_on_a_closed_pr_counts_as_a_run(sh, capsys):
    locked(sh, capsys)
    sh.replies = {"maxapp ship": (4, "x"), "gh pr view": pr(state="CLOSED", rollup=[STUCK])}
    assert ship(capsys, "B1", "merge") == (4, "RERUN: sl backlog ship B1 merge (run 1 of 5)\n")
    assert b1(sh)["ship_runs"] == 1


def test_stuck_check_from_main_parks_and_names_the_rerun(fm, capsys):
    sh = fm
    sh.replies.update({"maxapp ship -C": (4, "timed out"), "gh pr view": pr(rollup=[STUCK])})
    rc, out = go(capsys)
    assert rc == 3 and out.endswith(TEXT + "; lock released, B1 parked: run sl backlog ship B1 merge --from-main again\n")
    r = b1(sh)
    assert (r["state"], r["reason"]) == ("parked", TEXT) and ship_lock.holder(sh.lock) is None
```
**Steps:** 1 write the test file, 2 run: FAIL, 3 implement `_stuck`, the pair from `_pr_wait` (stuck text only when rc 0 and state OPEN, prefixed `PR #<n> `), the rc 4 stop in `_merge` (main: `return _give_up(ctx, 3, f"BLOCKED: {stuck}")`; lead: `_set(root, bid, state="parked", reason=f"BLOCKED: {stuck}", parked_at=_now_ms())`, `ship_lock.release(ctx["lock"], bid)`, exit 3 with `ctx.get("pre", [])` lines first and the line `BLOCKED: {stuck}; lock released, {bid} parked: main runs the rerun, then sl backlog ship {bid} merge --from-main`), and one docstring sentence after the healthy-wait sentence (line 6): `A check run with a conclusion but a status other than COMPLETED is stuck: merge stops instead (exit 3), parks the batch, releases the lock and names the check and its rerun command (#1291).`, 4 run: PASS, 5 rerun the three existing ship test files.
**Notes:** the label is `stuck check:` for one item and `stuck checks:` for more; items are joined by `, `; rerun commands are deduped in rollup order and joined by `, `. Fold `stuck check` text computation into `_pr_wait`'s existing `try` so an unreadable reply still returns `("", "")`.

## Review Focus

- backlog_ship merge (CLI, gh JSON): protocol (rollup item shapes: CheckRun vs StatusContext, missing keys, lower-case values), state (park, lock release, ship_runs and ship_waits untouched), encoding (URLs without an Actions run id). Cases are T1's named tests.

## Self-review

Coverage: the one Design section maps to T1. No placeholders. One task, no edges. Plan size well under 15k.
