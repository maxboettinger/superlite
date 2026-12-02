# B414: test_batch_cost_680 passes with SUPERLITE_REAL=1 (#1361)

**Goal:** `SUPERLITE_REAL=1 pytest tests/scripts/test_batch_cost_680.py` reports no failure; the default (fake) run stays 8 passed.
**Architecture:** test-only change in one file: the three tests that assert values only the in-process fakes produce are skipped in the seam check, with a reason; the five tests that hold against the real producers keep running in both modes.
**Tech stack:** Python 3 pytest via `sl run_tests`.
**Spec:** issue #1361 ("3 tests in tests/scripts/test_batch_cost_680.py fail when the suite runs with SUPERLITE_REAL=1 ... The default unit layer does not set the variable and is green").
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: tests/scripts/test_batch_cost_680.py only. Never edit docs/fleet.md, skills/subagent-driven-development/scripts/fleet_placement.py, tests/scripts/test_fleet_placement_testcmd_1265.py (B415) or pyproject.toml (B416).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b414-batch-cost-680-real-env-tests/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Cause (reproduced on 388da1e, `SUPERLITE_REAL=1`: `3 failed, 5 passed`): the `bc` fixture swaps in fake `batch_waits`, `batch_grade` and `metrics.session_usage` only when `SUPERLITE_REAL` is not `1`. Three tests assert numbers those fakes alone produce:
- `test_fresh_worktree_wins_and_is_saved`: the fake `batch_grade.snapshot` reads `marker.json` (implementer n=2); the real one reads the worktree's fleet state, which the test does not write, so `workers_total.n` is 0.
- `test_two_lead_transcripts_sum` and `test_lead_counts_only_batch_worktree_transcripts`: the fake `session_usage` returns 2 or 3 turns per transcript name; the transcripts (`/x/...jsonl`) do not exist, so the real one returns 0 turns.

No product defect: the real seam (batch_cost over the real metrics, batch_waits and batch_grade with real transcripts and worktree state) runs in `tests/scripts/test_batch_cost_flow_680.py`, which passes with `SUPERLITE_REAL=1`.

Ruling: the three tests carry `@FAKE_ONLY = pytest.mark.skipif(REAL, reason=...)` instead of being rewritten onto real transcripts, because they test batch_cost's own summing, transcript filter and snapshot preference with numbers only the fakes give, the real seam already runs in test_batch_cost_flow_680.py, and a skip with a reason is the suite's convention for fake-only tests (79 `skipif(REAL` uses, e.g. test_fleet_evict_dropped_424.py) (lead's ruling).
Ruling: the fixture reads the same module-level `REAL` constant, so the fake switch and the skip cannot drift apart (lead's ruling).
Ruling: inline build (one task, one file); the final reviewer still runs as a fleet worker (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  E["SUPERLITE_REAL=1"] --> F["bc fixture: real modules"]
  F --> K["5 tests run against real producers"]
  E --> S["3 FAKE_ONLY tests skipped with reason"]
  R["test_batch_cost_flow_680: real seam"] --> K
```

## File structure

- tests/scripts/test_batch_cost_680.py: module constant `REAL`, marker `FAKE_ONLY`, the fixture's switch reads `REAL`, three tests marked (T1).

## Task graph

```mermaid
flowchart LR
  T1[fake-only tests skip in the seam check]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 fake-only tests skip in the seam chec :t1, 0, 184s
```

critical path: T1 (3.1 min) · peak width 1 · predicted build 3.1 min · predicted total ≈ 11.6 min

## Tests

### T1 fake-only tests skip in the seam check · Complexity 1 (O-1) · Est. context 15k
**Owns:** tests/scripts/test_batch_cost_680.py
**Components:** 1
**LOC owned:** 6
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1 min (1 component, about 6 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** with `SUPERLITE_REAL=1` the file reports `5 passed, 3 skipped` and the skip reason names the fakes; without it `8 passed`.
**Test code (verbatim):** after `Q0 = ...` add:
```python
REAL = os.environ.get("SUPERLITE_REAL") == "1"
FAKE_ONLY = pytest.mark.skipif(REAL, reason="asserts numbers only the fake session_usage and batch_grade.snapshot give; the real seam runs in test_batch_cost_flow_680.py")
```
**Steps:** 1 run `SUPERLITE_REAL=1` on the file: FAIL (3 failed, 5 passed), 2 make the edits, 3 rerun with and without `SUPERLITE_REAL=1`: PASS
**Notes:** in the `bc` fixture `if os.environ.get("SUPERLITE_REAL") != "1":` becomes `if not REAL:`; put `@FAKE_ONLY` on the line above `def test_fresh_worktree_wins_and_is_saved`, `def test_two_lead_transcripts_sum` and `def test_lead_counts_only_batch_worktree_transcripts`. Verify: `SUPERLITE_REAL=1 uv run --group dev python -m pytest tests/scripts/test_batch_cost_680.py -q -rs -p no:cacheprovider` and `<abs sl> run_tests --fast tests/scripts/test_batch_cost_680.py --plan .superlite`.

## Review Focus

- Package tests: no runnable entry (a test file); the cases are the two pytest runs in T1's Review Focus.

## Self-review

Coverage: #1361's three failures map to T1. No placeholders. One task, no edges.
