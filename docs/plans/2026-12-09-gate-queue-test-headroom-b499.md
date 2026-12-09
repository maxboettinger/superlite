# B499: the closed queue span test passes under load (#1553)

**Goal:** `test_closed_queue_span_not_counted` still proves that `run_tests --full --limit` leaves closed build-gate queue spans out, and passes with 3 s or more of start or step delay under load, in no more time than today.
**Architecture:** test-only. The test command prints the build-slot wait line, then twelve times sleeps 0.5 s and prints the `running on` line and the wait line in one printf. run_tests closes and reopens a span at each poll, so only the second before the first poll and one 0.5 s step count against `--limit 5`, while the run takes 6 s or more. run_tests.py and _pyrun.py do not change.
**Tech stack:** Python 3, pytest via `sl run_tests`, POSIX sh.
**Spec:** .superlite/spec-b499.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: tests/scripts/test_run_tests_gate_queue_1372.py.
- Only `test_closed_queue_span_not_counted` changes; the other tests of the file keep their bytes.

Ruling: built inline (one task, one file), closed by a fresh fleet final reviewer; no AI plan pass, since an inline build has no dispatch (lead's ruling, B470 precedent).
Ruling: many short spans instead of one long one, since only the open span and the time before the first poll count against the limit: measured with a scratch probe of run_tests.py --full on maxmini-2, B484's 4 s/3 s against --limit 6 fails at 2 s start delay and 3 s step delay and runs 7.4 s; twelve 0.5 s spans against --limit 5 pass at 3.5 s of either delay, fail at 4 s, and run 6.6 s (lead's ruling).
Ruling: the test also asserts the summary's seconds is over the limit, so it fails if the command ever ends before --limit and the left-out spans stop mattering; the same command without wait lines is killed at 5.3 s in the probe (lead's ruling).
Ruling: no fake clock: the one-second poll in _pyrun.run_tree runs on real time, and the queue span math already has fake-clock tests (test_queue_spans, test_queue_reader_takes_all_new_bytes); this test is the one end-to-end check of the CLI path (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  C["test command: wait line, then 12 x (sleep 0.5, running line + wait line)"] --> F["stderr temp file"]
  F --> Q["run_captured queued(): QueueSpans per poll"]
  Q --> R["run_tree: elapsed - closed spans < 5 s"]
  R --> S["test-summary.json: no error, seconds over 5"]
```

## File structure

- tests/scripts/test_run_tests_gate_queue_1372.py: `test_closed_queue_span_not_counted` gets the multi-span command, `--limit 5` and the seconds assertion.

## Task graph

```mermaid
flowchart LR
  T1[queue span test headroom]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 queue span test headroom :t1, 0, 659s
```

critical path: T1 (11.0 min) · peak width 1 · predicted build 11.0 min · predicted total ≈ 39.8 min

## test

**Probe entry:** none (the test runs run_tests.py itself)

### T1 queue span test headroom · Complexity 2 (O-1) · Est. context 30k
**Owns:** tests/scripts/test_run_tests_gate_queue_1372.py
**Components:** 1
**LOC owned:** 12
**Tests:** slow
**Kind:** design
**Model:** sonnet
**Est. time:** 1.5 min (1 component, about 12 LOC, slow tests)
**Covers:** 1, 2
**Consumes:** run_tests.py --full --limit (existing) · QueueSpans (existing)
**Produces:** none (a test)
**Review Focus:** timing: `test_closed_queue_span_not_counted` passes, runs 6 s or more, and its summary has no error and seconds over 5
**Test code (verbatim):**
```python
def test_closed_queue_span_not_counted(tmp_path):
    """Twelve 0.5 s queue spans: the run outlives --limit 5, yet only the second before the first poll and one step count, so up to 3.5 s of start or step delay under load still passes (#1553)."""
    running = "maxapp pool: running on mini"
    step = f'sleep 0.5; printf "%s\\n%s\\n" "{running}" "{SLOT}" >&2'
    project(tmp_path, f"sh -c 'echo \"{SLOT}\" >&2; for i in 1 2 3 4 5 6 7 8 9 10 11 12; do {step}; done; echo \"{running}\" >&2; echo ok'")
    r = run(RUN_TESTS, "--full", "--limit", "5", cwd=tmp_path)
    assert r.returncode == 0, r.both
    s = summary(tmp_path)
    assert s.get("error") is None
    assert s["seconds"] > 5
```
**Steps:** 1 replace the test, 2 run it: PASS, 3 red check: the same test against a scratch copy of run_tests.py whose queued() returns 0.0 must FAIL, 4 commit.
**Notes:** one printf writes both lines in one write, so a poll never sees the running line without the next wait line.

## Review Focus

- The test fails when run_tests stops leaving closed spans out (red check in step 3).
- The command outlives the limit on every machine: 12 sleeps of 0.5 s are at least 6 s against --limit 5.

## Self-review

Both spec sections map to T1; no placeholder; one task, no edge.
