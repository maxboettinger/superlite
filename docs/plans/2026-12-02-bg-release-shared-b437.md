# B437: one BG_MS release rule for fleet wait and backlog wait (#1409)

**Goal:** `backlog wait` releases a lead's held bg stop by the same BG_MS rule `fleet wait` uses (#1366): a bg stop at least BG_MS old whose transcript holds a json-valid report, on a pane that is not working, is the lead's answer; a younger one stays held.
**Architecture:** fleet_io.py gets one helper, `bg_released(rec, st, now)`, holding the rule the wait loop has inline today; the wait loop calls it instead, and backlog_run._round calls it before it treats a held lead stop as no stop. fleet._held_bg (fleet status, fleet report) is B422's file and stays a follow-up.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1409.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/backlog_run.py, skills/subagent-driven-development/scripts/fleet_io.py (no started batch holds it), docs/fleet.md (only later, unstarted batches list it), tests/scripts/test_backlog_run.py (no batch lists it) and the new tests/scripts/test_bg_release_1409.py. Never edit fleet.py, backlog_state.py, status.py or any other file a started batch holds.
- BG_MS stays 300000 and the IDLE-BG line text stays unchanged (test_fleet_wait_bg_1180.py pins it).
- Every code line keeps the repo's trailing `# ... | O(...)` complexity comment style.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b437-fleet-status-fleet-report-and-backl/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Issue: "`fleet wait` now releases a worker with a complete report 5 minutes after a background-shell stop (BG_MS). `fleet._held_bg`, used by `fleet status`, `fleet report` and `backlog wait` (backlog_run.py), still treats that stop as busy ... Expected: the BG_MS release is one shared rule: the same stop is released in all four places."
Found: backlog_run does not call fleet._held_bg; `_round` holds a non-fresh, not signed-out bg lead stop inline (backlog_run.py `if rec is not None and not fresh and fleet_io.waiting_bg(rec)`). The release rule lives inline in fleet_io's wait loop (`tr and st != "working" and now - int(rec["t"]) >= BG_MS and _rank(report_text(tr)) == 3`).
Fix: `fleet_io.bg_released(rec, st, now)` returns that condition (False for a record that is not a bg stop or has no transcript); the wait loop calls it; `_round` reads the lead pane's herdr state (`states["v"]`, fetched lazily as the rec-is-None branch does) and keeps the stop when `bg_released` holds, so the status read that follows ends the lead as it would a plain stop.

Ruling: the shared rule lives in fleet_io.py next to BG_MS and waiting_bg (because fleet_io owns both and every reader imports it; fleet.py is B422's) (lead's ruling).
Ruling: backlog wait treats an unreachable herdr (states False) or a lead missing from the listing as a pane that is not working, as fleet wait does with a missing state (lead's ruling).
Ruling: [scope] fleet status and fleet report are not changed here: fleet._held_bg is in fleet.py, which started batch B422 holds; the change is a follow-up (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  W["fleet wait loop"] --> R["fleet_io.bg_released(rec, st, now)"]
  B["backlog_run._round lead stop"] --> R
  R --> T["report_text + _rank == 3, BG_MS, st != working"]
  F["fleet._held_bg (B422 file)"] -. follow-up .-> R
```

## File structure

- skills/subagent-driven-development/scripts/fleet_io.py: `bg_released`, its call in the wait loop, the module docstring's IDLE-BG line names backlog wait (T1).
- skills/subagent-driven-development/scripts/backlog_run.py: `_round` keeps a released lead stop (T1).
- docs/fleet.md: line 81 (IDLE-BG) says backlog wait releases a lead's stop by the same rule (T1).
- tests/scripts/test_backlog_run.py: the bk fixture's fake fleet_io gains `bg_released`, delegating to the real one (T1).
- tests/scripts/test_bg_release_1409.py: the tests below (T1).

## Task graph

```mermaid
flowchart LR
  T1[shared bg release rule]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 shared bg release rule :t1, 0, 336s
```

critical path: T1 (5.6 min) · peak width 1 · predicted build 5.6 min · predicted total ≈ 16.1 min

## Fleet io

### T1 shared bg release rule · Complexity 2 (O-1) · Est. context 32k
**Owns:** skills/subagent-driven-development/scripts/fleet_io.py, skills/subagent-driven-development/scripts/backlog_run.py, docs/fleet.md, tests/scripts/test_backlog_run.py, tests/scripts/test_bg_release_1409.py
**Components:** 2
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 90 LOC, fast tests)
**Covers:** 1, 2, 3
**Consumes:** fleet_io.waiting_bg(rec) -> bool (existing) · fleet_io.report_text(transcript) -> str (existing) · fleet_io._rank(text) -> int (existing) · fleet_io.BG_MS (existing)
**Produces:** fleet_io.bg_released(rec: dict | None, st: str | None, now: int) -> bool
**Review Focus:** state rule and seam: `test_bg_released_rule`, `test_bg_released_without_transcript_or_record`, `test_fleet_wait_uses_the_shared_rule`, `test_backlog_wait_releases_an_old_complete_bg_stop`, `test_backlog_wait_holds_a_young_bg_stop`, `test_backlog_wait_holds_a_bg_stop_while_working`; the existing test_fleet_wait_bg_1180.py and test_backlog_run.py stay green.
**Test code (verbatim):** tests/scripts/test_bg_release_1409.py:
```python
# tests/scripts/test_bg_release_1409.py - one BG_MS release rule: fleet wait and backlog wait release the same held bg stop (#1409)
import json
import sys

import pytest
from test_fleet_io import world, io, rec, user, assistant  # noqa: F401  (world is a fixture)
from test_fleet_wait_stale_stop_1165 import REPORT, at
from test_fleet_wait_bg_1180 import PAUSED, turn, worker
from test_backlog_run import bk, get, run, running  # noqa: F401  (bk is a fixture)
import backlog_run as br  # noqa: E402

LEAD = "Status: BLOCKED - tui red\n```json\n" + json.dumps({"status": "BLOCKED", "files": [], "tests": "none", "red": "none", "findings": [], "summary": "tui red"}) + "\n```"


def transcript(tmp_path, text):  # one sender turn answered by TEXT
    tr = tmp_path / "w.jsonl"
    rec(tr, at(user("# Task T3"), 1.0), at(assistant(text), 1.5))
    return str(tr)


@pytest.mark.parametrize("text,bg,st,age,want", [
    (REPORT, True, "idle", io.BG_MS, True),
    (REPORT, True, None, io.BG_MS + 1, True),
    (REPORT, True, "done", io.BG_MS + 1, True),
    (REPORT, True, "idle", io.BG_MS - 1, False),
    (REPORT, True, "working", io.BG_MS + 1, False),
    (PAUSED, True, "idle", io.BG_MS + 1, False),
    (REPORT, False, "idle", io.BG_MS + 1, False),
])
def test_bg_released_rule(tmp_path, text, bg, st, age, want):
    r = {"ev": "stop", "t": 2000, "transcript": transcript(tmp_path, text), "last": "x", **({"bg": True} if bg else {})}
    assert io.bg_released(r, st, 2000 + age) is want


def test_bg_released_without_transcript_or_record():
    assert io.bg_released({"ev": "stop", "t": 0, "bg": True, "last": "Status: DONE"}, "idle", io.BG_MS * 2) is False
    assert io.bg_released(None, "idle", io.BG_MS) is False


def test_fleet_wait_uses_the_shared_rule(world, tmp_path, monkeypatch):  # a young bg stop the rule releases is collected
    turn(world, tmp_path, REPORT, bg=True); world.fh.states = [{"sl-proj-w1": "idle"}]
    monkeypatch.setattr(io, "bg_released", lambda rec, st, now: True)
    out = io.wait(world.sd, ["W1"], 30000)
    assert [(r["status"], r["source"]) for r in out] == [("DONE", "transcript")] and worker(world)["state"] != "busy"


def lead_stop(bk, tmp_path, monkeypatch, age, pane):  # a bg stop of lead W1 with a complete report, AGE ms before now
    running(bk); bk.states["sl-m-W1"] = pane
    bk.stops["W1"] = {"t": 2000, "last": "Status: BLOCKED - tui red", "transcript": transcript(tmp_path, LEAD), "bg": True}
    monkeypatch.setattr(sys.modules["fleet_io"], "report_text", io.report_text, raising=False)
    monkeypatch.setattr(sys.modules["fleet_io"], "READ_MS", io.READ_MS, raising=False)
    monkeypatch.setattr(br, "_now_ms", lambda: 2000 + age)


def test_backlog_wait_releases_an_old_complete_bg_stop(bk, tmp_path, monkeypatch, capsys):
    lead_stop(bk, tmp_path, monkeypatch, io.BG_MS + 1000, "done")
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert out.startswith("B1 parked: Status: BLOCKED - tui red") and get(bk, "B1")["state"] == "parked"


def test_backlog_wait_holds_a_young_bg_stop(bk, tmp_path, monkeypatch, capsys):
    lead_stop(bk, tmp_path, monkeypatch, 3000, "done")
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "parked" not in out and get(bk, "B1")["state"] == "running" and not any(c[0] in ("text", "stop") for c in bk.calls)


def test_backlog_wait_holds_a_bg_stop_while_working(bk, tmp_path, monkeypatch, capsys):
    lead_stop(bk, tmp_path, monkeypatch, io.BG_MS + 1000, "working")
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert get(bk, "B1")["state"] == "running" and not any(c[0] in ("text", "stop") for c in bk.calls)
```
**Steps:** 1 write the test file and the fixture's fake `bg_released`, 2 run: FAIL (record the red summary line), 3 implement, 4 run: PASS, then `sl run_tests tests/scripts/test_fleet_wait_bg_1180.py tests/scripts/test_backlog_run.py tests/scripts/test_backlog_gone_996.py tests/scripts/test_backlog_status_hint_1308.py`.
**Notes:**
- fleet_io.bg_released, placed right after `waiting_bg`: `tr = rec.get("transcript") if waiting_bg(rec) else None` then `return bool(tr) and st != "working" and now - int(rec["t"]) >= BG_MS and _rank(report_text(tr)) == 3`; comment `| O(T)`, citing #1366 and #1409. The wait loop's `if tr and st != "working" and now - int(rec["t"]) >= BG_MS and _rank(report_text(tr)) == 3:` becomes `if bg_released(rec, st, now):` (keep `tr` for the `_finish` call). In the module docstring's IDLE-BG line add that `backlog wait` releases a lead's such stop by the same rule (#1409).
- backlog_run._round: inside `if not fleet_remote_account.signed_out_stop(rec):` fetch `states["v"]` lazily exactly as the `rec is None` branch does (`fleet.hc.agent_states()`, False on HerdrError), take `st = states["v"].get(b.get("agent")) if isinstance(states["v"], dict) else None`, and set `rec = None` only when `not fleet_io.bg_released(rec, st, _now_ms())`; update the comment to cite #1409.
- tests/scripts/test_backlog_run.py: import the real module once at the top (`import fleet_io as real_fio  # noqa: E402`, after the sys.path insert) and add `bg_released=lambda rec, st, now: real_fio.bg_released(rec, st, now)` to the fake fleet_io namespace in `_bk`.
- docs/fleet.md line 81: end the IDLE-BG bullet with the sentence "`backlog wait` releases a lead's such stop by the same rule (#1409)." In the long `fleet wait` bullet (line 77) change "and `backlog wait` treats such a lead stop as no stop yet" to "and `backlog wait` treats such a lead stop as no stop yet until the 5 min rule releases it (#1409)". Leave `fleet status`/`fleet report` wording as is.
- If `test_backlog_wait_holds_a_young_bg_stop` prints a line other than TIMEOUT because `_gone`/`_idle` run for the live pane, keep the assertions as written (they allow it); if `fleet_report.parse(LEAD)` is not `valid`, fix LEAD's JSON to the shape REPORT uses, never the rule.

## Review Focus

Package fleet_io/backlog_run (CLI tool, no runnable UI). Probe entry: `sl backlog wait --timeout 0 --plan <main sd>` and `sl fleet wait`; categories: state (held vs released stop), seam (the same helper in both readers).
Cases: see T1's Review Focus. A reviewer checks that the wait loop's behaviour is byte-for-byte unchanged (the IDLE-BG line, the `_asks_main` branch first, `_probe_dead` after) and that `_round` fetches herdr states at most once per call.

## Self-review

Coverage: spec 1 to 3 map to T1; fleet status and fleet report are a scope ruling and follow-up (fleet.py held by B422). No placeholders. One task, no edges.
