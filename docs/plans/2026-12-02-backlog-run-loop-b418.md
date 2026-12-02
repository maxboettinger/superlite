# B418: the backlog run loop keeps going while startable batches wait (#1365)

**Goal:** `sl backlog run` no longer ends while a startable batch only lacks a slot, resumes a batch parked behind another one, prints its run config once, names a queued from-main ship at the run end, and can drain.
**Architecture:** `backlog_state.py` gains the `after` link of a parked batch; `ship_lock.py` a read-only queue listing; `backlog_run.py` (`cmd_run`, `cmd_start`, `_run_end_lines`) uses both; `backlog.py` carries the CLI. No new module.
**Tech stack:** Python 3.10+ (stdlib only), pytest via `sl run_tests`, ty.
**Spec:** issue #1365 (five entries from the feedback inbox).
**Detail:** tests
**Wave0:** none
**Edges:** hard
**Coverage:** off

## Global constraints

- Files another started batch holds are never edited (docs/fleet.md was one until B415 shipped (b9817be5); since then only planned batches list it, so this batch edits its cap-0 sentence): pyproject.toml, fleet.py, fleet_io.py, fleet_roles.py, fleet_placement.py, backlog_brief.py, findings.py, pt_review.py, mutate.py, run_tests.py, testcmd.py, autocommit.py, build_prime.py, finish.py, plan_tools.py, shape.py, guard_judge.py, worktree.py, skills/subagent-driven-development/SKILL.md, hooks/rewrite-test-runs. commands/backlog.md stays untouched too.
- Scripts live in skills/subagent-driven-development/scripts/. Every code line you add there ends with a complexity comment like its neighbours (`# O(1)`, `# O(b)`). No backslash inside an f-string expression (Python 3.10). `uv run ty check` stays green. Message texts are exact: tests and docs quote them.
- Keep every existing behaviour and test the task does not name; import fleet modules and ship_lock inside functions (tests swap them in sys.modules).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b418-backlog-run-loop/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

1. **No slot.** Before `no running batch`, run checks the planned (and resumable) batches that only a free slot keeps from starting, at any cap, also next to a needs_decision batch. It then holds: hold line once (again when its text changes), start retried every `--retry` s, cap read again each round. Every other ending names each planned batch with its next command or what it waits for.
2. **`run config:`** prints once per run and again only when the line changes.
3. **After link.** `sl backlog park B --after B2 [B3 ...]` stores `after` on a planned or parked batch. Once all of them shipped, `run` and a plain `start` start it like a planned one (the resume brief is the existing one); any start clears the link. `start B --room-wait S` retries a refusal for room. A batch shipped outside the loop (`ship B merge --from-main`, `ship B done`) triggers a start round at the next poll.
4. **Run end** stays away while a resumable batch is left, and names a parked batch whose ship holds or waits for the ship lock.
5. **`run --drain`** starts nothing, reports each end, goes on past a park, returns at once on needs_decision, ends with `drained: no lead runs` and the planned batches.

Ruling: run holds (does not end) next to a needs_decision batch when a planned batch only lacks a slot: the issue's first option; main can answer while run is in the background, and ending would only make main rerun it (this replaces #1114's lead ruling for that case) (lead's ruling).
Ruling: disk and machine-load refusals still end a run with nothing running (backlog-main.md, #1114); the end now names the planned batches (lead's ruling).
Ruling: `start` waits for room only with `--room-wait S`: a plain `start` is a foreground single step under a Bash timeout; its refusal names the flag (lead's ruling).
Ruling: `after` is a new field, not `depends`: `depends` blocks an explicit `start B`, an after link must not, main may resume early (lead's ruling).
Ruling: drain goes on past a park (nothing for main to do before the last lead ends) and returns on needs_decision (the lead is stuck until main answers) (lead's ruling).
Ruling: commands/backlog.md keeps its text (still true) to spare the evals layer; backlog-main.md and docs/tools.md carry the new commands; docs/fleet.md's cap-0 sentence is updated too, since B415 (its holder at plan time) shipped mid-run and only planned batches list the file (lead's ruling).
LAYERS: unit, headless

```mermaid
flowchart LR
  M[main] -->|park --after| S[backlog_state: after link]
  S -->|startable, resumable| R[backlog_run: cmd_run, cmd_start]
  L[ship_lock.waiters] --> E[backlog_run: run end lines]
  R --> E
```

## File structure

| File | Responsibility |
|---|---|
| backlog_state.py, backlog.py, backlog_undo.py | after link, park CLI, start routing |
| ship_lock.py | `waiters` |
| backlog_run.py | run loop, drain, hold, start --room-wait, run end |
| skills/subagent-driven-development/backlog-main.md, docs/tools.md | main's rules, tool rows |

## Task graph

```mermaid
flowchart LR
  T1[after link]
  T2[lock waiters]
  T3[run loop]
  T4[run end and room wait]
  T5[docs]
  %% taskgraph
  T1 --> T3
  T3 --> T4
  T2 --> T4
  T4 --> T5
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 after link :t1, 0, 494s
  T3 run loop :t3, 494, 514s
  T4 run end and room wait :t4, 1008, 489s
  T5 docs :t5, 1497, 460s
  section lane 2
  T2 lock waiters :t2, 0, 458s
```

critical path: T1 → T3 → T4 → T5 (32.6 min) · peak width 2 · predicted build 32.6 min · predicted total ≈ 47.1 min

## Backlog scripts

App type: CLI. **Probe entry:** none (the commands start real leads)

### T1 after link · Complexity 3 · Est. context 36k
**Owns:** skills/subagent-driven-development/scripts/backlog_state.py, skills/subagent-driven-development/scripts/backlog.py, skills/subagent-driven-development/scripts/backlog_undo.py, tests/scripts/test_backlog_park_after_1365.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min
**Produces:** backlog_state.resumable(data: dict, b: dict) -> bool · backlog_state.park(data: dict, bid: str, reason: str | None = None, after: list | None = None) -> str
**Review Focus:** `test_refusals`: a refused park changes nothing; `test_startable_resumes_after_ship`
**Notes:**
- `resumable`: state parked, non-empty `after`, every id in it shipped (`_shipped`). `startable` and `holds` take planned and resumable batches alike (same id order).
- `park`: unknown id KeyError as today. Planned: reason as today; with `after` and no reason the reason is `waits for B2 and B3`; state parked, `parked_by` main. Parked: allowed with `after` (keeps its reason unless one is given) or, without `after`, when it has an `after` link, which is dropped (`...; no longer waits for B2`). Everything else raises today's `B1 is parked; only a planned batch can be parked` text with the batch's own state. Validate before any change: self, unknown, shipped, cycle (follow `depends` and `after` of the named batches transitively), and any given reason against today's rule (1 to 200 characters, no control characters); a kept reason is not checked. Duplicates in `after` are dropped, order kept.
- `skip_issue` takes a dropped batch out of every `after` list too and removes an emptied list. `backlog_undo.CLEARED` gains `after`.
- `status_lines`, parked row with a link: `after B2; <reason>` (the unshipped ids, comma-separated), or `resumes next start; <reason>` when resumable; `<reason>` is today's `_word40` text.
- backlog.py: `park` takes optional `--reason` and `--after B [B ...]` (nargs "+"), help `park a planned batch: park B --reason R; park B --after B2 resumes it once B2 shipped`. `_start`: argv with `--room-wait` or `--room-wait=...` goes to `backlog_run.main(["start"] + rest)` without `_with_cap` (the cap is read again each retry there).
**Test code (verbatim):**
```python
"""sl backlog park --after: a parked batch resumes once the batches it waits for shipped (#1365)."""
import sys
import types
import pytest
from backlog_fixtures import batch as b
from test_backlog_cli import bk, cli  # noqa: F401
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog as bl  # noqa: E402
import backlog_state as bs  # noqa: E402
import backlog_undo  # noqa: E402


def data(*batches):
    return {"batches": list(batches), "skipped": [], "outside": []}


def test_park_after_links_a_parked_batch_and_keeps_its_reason():
    d = data(b("B1", ["a.py"], "parked", reason="BLOCKED: still waiting"), b("B2", ["b.py"], "running"))
    assert bs.park(d, "B1", None, ["B2"]) == "B1 parked: BLOCKED: still waiting; sl backlog run resumes it once B2 shipped"
    assert d["batches"][0]["after"] == ["B2"] and d["batches"][0]["state"] == "parked"


def test_park_after_parks_a_planned_batch():
    d = data(b("B1", ["a.py"]), b("B2", ["b.py"]), b("B3", ["c.py"], "running"))
    assert bs.park(d, "B1", None, ["B2", "B3", "B2"]) == "B1 parked: waits for B2 and B3; sl backlog run resumes it once B2 and B3 shipped"
    x = d["batches"][0]
    assert (x["state"], x["after"], x["parked_by"]) == ("parked", ["B2", "B3"], "main")


def test_park_without_after_drops_the_link():
    d = data(b("B1", ["a.py"], "parked", reason="r", after=["B2"]), b("B2", ["b.py"], "running"))
    assert bs.park(d, "B1", "hold for Max") == "B1 parked: hold for Max; no longer waits for B2"
    assert "after" not in d["batches"][0] and d["batches"][0]["state"] == "parked"


@pytest.mark.parametrize("bid,reason,after,text", [
    ("B1", None, ["B1"], "B1 cannot wait for itself"),
    ("B1", None, ["B9"], "unknown batch B9"),
    ("B1", None, ["B4"], "B4 is already shipped"),
    ("B1", None, ["B2"], "B2 already waits for B1"),
    ("B1", None, ["B5"], "B5 already waits for B1"),
    ("B1", None, None, "reason: 1 to 200 characters, no control characters"),
    ("B1", "a\x07b", ["B3"], "reason: 1 to 200 characters, no control characters"),
    ("B3", "r", ["B1"], "B3 is running; only a planned batch can be parked"),
    ("B6", "r", None, "B6 is parked; only a planned batch can be parked"),
])
def test_refusals(bid, reason, after, text):
    d = data(b("B1", ["a.py"]), b("B2", ["b.py"], "parked", reason="r", after=["B1"]), b("B3", ["c.py"], "running"),
             b("B4", ["d.py"], "shipped"), b("B5", ["e.py"], depends=["B2"]), b("B6", ["f.py"], "parked", reason="old"))
    before = repr(d)
    with pytest.raises((ValueError, KeyError)) as e:
        bs.park(d, bid, reason, after)
    assert e.value.args[0] == text and repr(d) == before


def test_startable_resumes_after_ship():
    d = data(b("B1", ["a.py"], "parked", reason="r", after=["B2"]), b("B2", ["b.py"], "running"), b("B3", ["c.py"]))
    assert bs.startable(d, 3) == ["B3"] and not bs.resumable(d, d["batches"][0])
    d["batches"][1]["state"] = "shipped"
    assert bs.resumable(d, d["batches"][0]) and bs.startable(d, 3) == ["B1", "B3"] and bs.startable(d, 1) == ["B1"]
    assert not bs.resumable(d, b("B7", ["x.py"], "parked", reason="r")) and not bs.resumable(d, d["batches"][2])


def test_status_rows_name_the_link():
    d = data(b("B1", ["a.py"], "parked", reason="still waiting", after=["B2"]), b("B2", ["b.py"], "running"))
    row = lambda: next(x for x in bs.status_lines(d) if x.startswith("B1 |"))
    assert row().endswith("| after B2; still waiting")
    d["batches"][1]["state"] = "shipped"
    assert row().endswith("| resumes next start; still waiting")


def test_skip_takes_a_dropped_batch_out_of_after():
    d = data(b("B1", ["a.py"], "parked", reason="r", after=["B2"]), b("B3", ["c.py"], "parked", reason="r", after=["B2", "B1"]), b("B2", ["b.py"]))
    bs.skip_issue(d, 2)
    assert "after" not in d["batches"][0] and d["batches"][1]["after"] == ["B1"]
    assert "after" in backlog_undo.CLEARED


def test_cli_park_after(bk, capsys):
    bs.update(bs.path(bk.root), lambda d: d.update(batches=[b("B1", ["a.py"], "parked", reason="still waiting"), b("B2", ["b.py"], "running")]))
    assert cli(capsys, "park", "B1", "--after", "B2") == (0, "B1 parked: still waiting; sl backlog run resumes it once B2 shipped\n")
    assert cli(capsys, "park", "B1", "--after", "B9") == (2, "refused: unknown batch B9\n")
    assert cli(capsys, "park", "B2", "--reason", "x") == (2, "refused: B2 is running; only a planned batch can be parked\n")


def test_start_with_room_wait_leaves_the_cap_to_backlog_run(bk, monkeypatch):
    seen = []
    monkeypatch.setitem(sys.modules, "backlog_run", types.SimpleNamespace(main=lambda argv: seen.append(argv) or 0))
    assert bl.main(["start", "B1", "--room-wait", "600"]) == 0 and bl.main(["start", "B1", "--room-wait=600"]) == 0
    assert seen == [["start", "B1", "--room-wait", "600"], ["start", "B1", "--room-wait=600"]]
```
**Steps:** 1 failing test, 2 run: FAIL, 3 implement, 4 run: PASS

### T2 lock waiters · Complexity 1 · Est. context 24k
**Owns:** skills/subagent-driven-development/scripts/ship_lock.py, tests/scripts/test_ship_lock_waiters_1365.py
**Components:** 1
**LOC owned:** 35
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min
**Produces:** ship_lock.waiters(p: Path, now_ms: int) -> list[dict]
**Notes:** read only, under `_guard` like `holder` (`[]` when the folder is missing): `_prune(_qread(p), holder batch or None, None, now_ms)`. Add `waiters` to the docstring's Library line.
**Test code (verbatim):**
```python
"""ship_lock.waiters lists the queue without writing it (#1365)."""
import sys
from pathlib import Path
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import ship_lock  # noqa: E402


def owner(bid, lead):
    return {"batch": bid, "lead": lead, "agent": None, "repo": "o/r"}


def test_waiters_lists_the_queue_and_writes_nothing(tmp_path):
    p = tmp_path / "locks" / "ship-o-r.lock"
    assert ship_lock.waiters(p, 1000) == [] and not p.parent.exists()
    ship_lock.acquire(p, owner("B1", "W1"), None, 1000)
    assert ship_lock.waiters(p, 1500) == []
    ship_lock.acquire(p, owner("B2", "main"), None, 2000)
    assert [(w["batch"], w["lead"]) for w in ship_lock.waiters(p, 3000)] == [("B2", "main")]
    q = Path(str(p) + ".queue")
    before = q.read_text()
    assert ship_lock.waiters(p, 2000 + ship_lock.QUEUE_STALE_MS + 1) == [] and q.read_text() == before
    ship_lock.release(p, "B2")
    assert ship_lock.waiters(p, 3000) == []
```
**Steps:** 1 failing test, 2 run: FAIL, 3 implement, 4 run: PASS

### T3 run loop · Complexity 5 · Est. context 48k
**Owns:** skills/subagent-driven-development/scripts/backlog_run.py, tests/scripts/test_backlog_run_loop_1365.py, tests/scripts/test_backlog_run_room_1114.py, tests/scripts/test_backlog_run_loop_673.py
**Components:** 1
**LOC owned:** 220
**Tests:** fast
**Model:** sonnet
**Est. time:** 5 min
**Consumes:** backlog_state.resumable(data: dict, b: dict) -> bool (T1)
**Produces:** backlog_run.planned_lines(p: Path) -> list[str] · backlog_run.slot_waits(data: dict, cap: int) -> list[str]
**Review Focus:** `test_run_holds_for_a_slot_next_to_a_needs_decision_batch`; `test_drain_goes_on_after_a_park_and_returns_on_a_question`
**Notes:**
- `slot_waits(data, cap)`: `[]` when cap > the number of ACTIVE batches, else every id `bs.startable` gives with room for all. `planned_lines(p)`: one line per planned batch, in stored order (texts in `test_planned_lines`; the checks and their order are `_pick`'s: waits_for, shared files with an ACTIVE batch, open decisions).
- cmd_run: compute the cap when a batch is planned or resumable. Where no batch runs: `ids = slot_waits(fresh data, cap)`; empty (or drain): `_no_running` (head line, parked, planned, extra, run end); else the hold: `waiting for room: cap N; start retried every R s until --timeout`, plus `; B2 B3 wait; needs_decision: B1 (sl backlog decide --print --batch B1)` (several joined by `, `) when a needs_decision batch exists. Print the hold when its text differs from the last one printed since a batch ran; set `retry`. The old `room` flag goes.
- After each start round keep the set of shipped ids; after a `_round` without lines a different set sets `due` and loops (not in drain).
- `config_line`: cmd_start prints its stderr `run config: ...` line only when it differs from `getattr(a, "config_line", None)`, then stores it on `a`; cmd_run passes it from round to round.
- cmd_start's `mark` drops `after` (`x.pop("after", None)`). parked_lines with an `after` link: texts in `test_parked_lines_with_a_link`.
- `--drain` (store_true, run only): no start, no cap line; a `B parked:` line does not end it, needs_decision does; the end is `_no_running` with head `drained: no lead runs`. argparse help: `start nothing new; report each running lead's end and end with the last one`. Update the module docstring's usage and `run` lines.
- Existing tests that change: test_backlog_run_room_1114's `test_run_ends_when_a_batch_needs_main` (the hold now; rename it to `test_run_holds_at_cap_zero_next_to_a_needs_decision_batch` and assert the REFUSAL line, the extended hold line and TIMEOUT); test_backlog_run_loop_673's `test_run_retries_disk_refusal` last assert (the last line is now B2's planned line, after `no running batch`).
**Test code (verbatim):**
```python
"""sl backlog run: hold for a slot, one run config line, after links, drain (#1365)."""
import json, sys
from backlog_fixtures import Q, batch as b
from test_backlog_run import bk, put, get, run, running  # noqa: F401
from test_backlog_run_loop_673 import clock  # noqa: F401
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_run as br  # noqa: E402
import backlog_state as bs  # noqa: E402

HOLD = "waiting for room: cap 1; start retried every 5 s until --timeout; B2 B3 wait; needs_decision: B1 (sl backlog decide --print --batch B1)"


def test_run_holds_for_a_slot_next_to_a_needs_decision_batch(bk, capsys, clock):
    put(bk, b("B1", ["a.py"], "needs_decision"), b("B2", ["b.py"]), b("B3", ["c.py"]))
    rc, out = run(capsys, "run", "--cap", "1", "--timeout", "25", "--poll", "10", "--retry", "5")
    assert rc == 0 and out.splitlines() == [HOLD, "TIMEOUT"] and clock == [10, 10, 10]


def test_run_starts_a_waiting_batch_once_the_cap_grows(bk, capsys, clock, monkeypatch):
    import backlog_cap
    caps = iter([(1, "cap: 1 (room 0 cores)")] * 2)
    monkeypatch.setattr(backlog_cap, "start_cap", lambda *a, **k: next(caps, (2, "cap: 2 (room 4 cores)")))
    put(bk, b("B1", ["a.py"], "needs_decision"), b("B2", ["b.py"]), b("B3", ["c.py"]))
    rc, out = run(capsys, "run", "--timeout", "35", "--poll", "10", "--retry", "5")
    lines = out.splitlines()
    assert lines[:3] == ["cap: 1 (room 0 cores)", HOLD, "cap: 2 (room 4 cores)"] and lines[3].startswith("B2 running lead=")
    assert get(bk, "B3")["state"] == "planned" and lines[-1] == "TIMEOUT"


def test_planned_lines(bk):
    put(bk, b("B1", ["a.py"], "needs_decision"), b("B2", ["b.py"], depends=["B1"]), b("B3", ["c.py"], decisions=[Q]),
        b("B4", ["a.py"]), b("B5", ["e.py"]), b("B6", ["f.py"], "parked", reason="r"))
    assert br.planned_lines(bs.path(bk.root)) == [
        "B2 is planned: waits for B1", "B3 is planned: open decisions (sl backlog decide --print)",
        "B4 is planned: shares files with needs_decision B1", "B5 is planned; sl backlog start B5 or sl backlog run starts it"]


def test_slot_waits(bk):
    put(bk, b("B1", ["a.py"], "running"), b("B2", ["b.py"]), b("B3", ["b.py"]), b("B4", ["d.py"]))
    d = bs.load(bs.path(bk.root))
    assert br.slot_waits(d, 1) == ["B2", "B4"] and br.slot_waits(d, 0) == ["B2", "B4"] and br.slot_waits(d, 2) == []


def test_run_end_names_the_planned_batches(bk, capsys, clock, monkeypatch):
    import trees
    monkeypatch.setattr(trees, "disk_gate", lambda root: ("refuse", "disk: 12 GB free on /r, below the 20 GB floor"))
    put(bk, b("B2", ["b.py"]), b("B3", ["c.py"], depends=["B2"]))
    rc, out = run(capsys, "run", "--cap", "2", "--timeout", "15", "--poll", "10")
    assert rc == 0 and out.splitlines()[-3:] == ["no running batch", "B2 is planned; sl backlog start B2 or sl backlog run starts it", "B3 is planned: waits for B2"]


def test_run_config_line_once_per_run(bk, capsys, clock, monkeypatch):
    picks, real = [], br._pick
    monkeypatch.setattr(br, "_pick", lambda *a: picks.append(1) or real(*a))
    put(bk, b("B2", ["b.py"]))
    assert br.main(["run", "--cap", "0", "--timeout", "25", "--poll", "10", "--retry", "5"]) == 0
    assert len(picks) >= 3 and capsys.readouterr().err.count("run config: ") == 1


def test_run_config_line_again_when_it_changes(bk, capsys, clock, monkeypatch):
    real, ids = br.run_config.resolve, iter(["a", "a", "b", "b"])
    monkeypatch.setattr(br.run_config, "resolve", lambda *a, **k: {**real(*a, **k), "id": next(ids, "b")})
    put(bk, b("B2", ["b.py"]))
    assert br.main(["run", "--cap", "0", "--timeout", "25", "--poll", "10", "--retry", "5"]) == 0
    err = [x for x in capsys.readouterr().err.splitlines() if x.startswith("run config: ")]
    assert [x.split()[2] for x in err] == ["a", "b"]


def test_run_resumes_a_parked_batch_once_its_after_batch_shipped(bk, capsys, clock):
    running(bk, merged=True, pr=201, version="1.5.8"); bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    put(bk, get(bk, "B1"), b("B2", ["b.py"], "parked", reason="BLOCKED: still waiting", after=["B1"]))
    rc, out = run(capsys, "run", "--cap", "1", "--timeout", "0", "--poll", "0")
    lines = out.splitlines()
    assert rc == 0 and lines[0].startswith("B1 shipped") and lines[1].startswith("B2 running lead=")
    assert get(bk, "B2")["state"] == "running" and "after" not in get(bk, "B2")


def test_run_notices_a_batch_main_shipped(bk, capsys, clock, monkeypatch):
    running(bk); bk.stops.clear(); bk.states["sl-m-W1"] = "working"; bk.n[0] = 1
    put(bk, get(bk, "B1"), b("B2", ["b.py"], "parked", reason="r", after=["B3"]), b("B3", ["c.py"], "parked", reason="merge denied"))
    real = br.time.sleep
    def sleep(s):
        real(s); bs.update(bs.path(bk.root), lambda d: bs.batch(d, "B3").update(state="shipped"))
    monkeypatch.setattr(br.time, "sleep", sleep)
    rc, out = run(capsys, "run", "--cap", "2", "--timeout", "15", "--poll", "10", "--retry", "300")
    assert any(x.startswith("B2 running lead=W2") for x in out.splitlines()) and out.splitlines()[-1] == "TIMEOUT"


def test_parked_lines_with_a_link(bk):
    put(bk, b("B1", ["a.py"], "running"), b("B2", ["b.py"], "parked", reason="still waiting", after=["B1"]))
    p = bs.path(bk.root)
    assert br.parked_lines(p) == ["B2 is parked: still waiting; sl backlog run resumes it once B1 shipped, sl backlog start B2 now"]
    bs.update(p, lambda d: bs.batch(d, "B1").update(state="shipped"))
    assert br.parked_lines(p) == ["B2 is parked: still waiting; B1 shipped: sl backlog run or sl backlog start B2 resumes it"]


def two_running(bk):
    running(bk)
    wt = bk.root / ".claude" / "worktrees" / "superlite-b2-t"; (wt / ".superlite").mkdir(parents=True, exist_ok=True)
    put(bk, get(bk, "B1"), b("B2", ["b.py"], "running", lead="W2", agent="sl-m-W2", worktree=str(wt), since=1000), b("B3", ["c.py"]))
    bk.states["sl-m-W2"] = "working"
    return wt


def on_sleep(bk, monkeypatch, fn):
    real = br.time.sleep
    def sleep(s):
        real(s); fn()
    monkeypatch.setattr(br.time, "sleep", sleep)


def no_start(monkeypatch):
    def boom(a):
        raise AssertionError("drain started a batch")
    monkeypatch.setattr(br, "cmd_start", boom)


def test_drain_starts_nothing_and_ends_after_the_last_lead(bk, capsys, clock, monkeypatch):
    two_running(bk); no_start(monkeypatch)
    def ship(bid, lead):
        bs.update(bs.path(bk.root), lambda d: bs.batch(d, bid).update(merged=True, pr=200 + int(bid[1:]), version="1.5.8"))
        bk.stops[lead] = {"t": 9000, "last": "Status: DONE"}
    ship("B1", "W1")
    on_sleep(bk, monkeypatch, lambda: ship("B2", "W2"))
    rc, out = run(capsys, "run", "--drain", "--timeout", "60", "--poll", "10")
    lines = out.splitlines()
    assert rc == 0 and lines[0].startswith("B1 shipped") and lines[1].startswith("B2 shipped")
    assert lines[2:] == ["drained: no lead runs", "B3 is planned; sl backlog start B3 or sl backlog run starts it"]


def test_drain_goes_on_after_a_park_and_returns_on_a_question(bk, capsys, clock, monkeypatch):
    wt = two_running(bk); no_start(monkeypatch); bk.stops.clear(); del bk.states["sl-m-W1"]
    q = wt / ".superlite" / "question.json"
    def ask():
        q.write_text(json.dumps(Q)); bk.stops["W2"] = {"t": 9000, "last": "Status: NEEDS_DECISION"}
    on_sleep(bk, monkeypatch, ask)
    rc, out = run(capsys, "run", "--drain", "--timeout", "60", "--poll", "10")
    assert rc == 0 and out.splitlines() == ["B1 parked: lead pane gone", f"B2 needs_decision question={q}"]
```
**Steps:** 1 failing test, 2 run: FAIL, 3 implement, 4 run: PASS

### T4 run end and room wait · Complexity 3 · Est. context 44k
**Owns:** skills/subagent-driven-development/scripts/backlog_run.py, tests/scripts/test_backlog_run_end_1365.py, tests/scripts/test_backlog_run_lifecycle.py
**Components:** 1
**LOC owned:** 130
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min
**Consumes:** ship_lock.waiters(p: Path, now_ms: int) -> list[dict] (T2) · backlog_run.slot_waits(data: dict, cap: int) -> list[str] (T3) · backlog_state.resumable(data: dict, b: dict) -> bool (T1)
**Produces:** backlog_run.ship_lines(data: dict) -> list[str]
**Review Focus:** `test_run_end_survives_a_broken_lock`
**Notes:**
- `ship_lines(data)`: for each parked batch, `run end: B2 is parked and a ship of it (merge --from-main) holds the ship lock; fleet off does not stop it` when it holds the lock (a holder older than `ship_lock.STALE_MS` does not count), or `... waits for the ship lock; ...` when `ship_lock.waiters` names it. Any exception: `[]`. `_run_end_lines` appends them to each of its one-line results, and returns `[]` while a resumable batch is left.
- cmd_start's body becomes `_start_once(a)`; `cmd_start(a)` calls it, and with `--room-wait S` (float, default 0, start only; `--retry`, int, default 300) repeats it for the ids whose line starts `BLOCKED: no free slot for `: those lines are held back, every other line prints as it comes, a `cap: ` line only when it changed, the `run config:` line once (`config_line`); a cap not given is read again each round (`a.cap = None`). First held round: `waiting for room: B1 B2 (cap 0); start retried every 10 s for up to 60 s` (`{:g}`). Sleep `min(retry, time left)`. Time up: print the held lines, exit 2. Exit 3 from a round returns at once. Exit 2 when any other batch was refused. No ids: `BLOCKED: --room-wait needs batch ids; sl backlog run waits for room by itself`, exit 2. cmd_run's Namespace never sets a room wait.
- `_pick`'s refusal of a named id for room becomes `no free slot for B3 (cap 2); sl backlog start B3 --room-wait S waits for one`; update its pin in test_backlog_run_lifecycle.py. The cap-0 text of a plain start stays. Update the module docstring (start usage, run end).
**Test code (verbatim):**
```python
"""Run end lines for queued from-main ships and start --room-wait (#1365)."""
import sys
from backlog_fixtures import batch as b
from test_backlog_run import bk, get, run, put as bput  # noqa: F401
from test_backlog_run_end_590 import HEAD, end, put, rk  # noqa: F401
from test_backlog_run_loop_673 import clock  # noqa: F401
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_run as br  # noqa: E402
import ship_lock  # noqa: E402

OFF = HEAD + "fleet off (stopped workers cleared: 0)"
SHIP = "run end: B2 is parked and a ship of it (merge --from-main) {} the ship lock; fleet off does not stop it"
BLOCKED = "BLOCKED: no free slot for B1 (cap 0); sl backlog start B1 --room-wait S waits for one"


def lock(monkeypatch, tmp_path, *bids):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    p = ship_lock.lock_path("o/r")
    for i, bid in enumerate(bids):
        ship_lock.acquire(p, {"batch": bid, "lead": "main", "agent": None, "repo": "o/r"}, None, 4000 + i)
    return p


def test_run_end_names_a_waiting_ship(rk, monkeypatch, tmp_path):
    put(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], "parked"))
    lock(monkeypatch, tmp_path, "B9", "B2")
    assert end(rk) == [OFF, SHIP.format("waits for")]


def test_run_end_names_a_running_ship_next_to_live_workers(rk, monkeypatch, tmp_path):
    put(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], "parked"))
    rk.workers = {"W3": {"state": "idle"}}
    lock(monkeypatch, tmp_path, "B2")
    assert end(rk) == [HEAD + "live workers W3 still run: sl fleet off stops and clears them", SHIP.format("holds")]


def test_run_end_ignores_a_stale_holder_and_other_batches(rk, monkeypatch, tmp_path):
    put(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], "parked"))
    lock(monkeypatch, tmp_path, "B2")
    monkeypatch.setattr(br, "_now_ms", lambda: 4000 + ship_lock.STALE_MS + 1)
    assert end(rk) == [OFF]
    ship_lock.release(ship_lock.lock_path("o/r"), "B2")
    lock(monkeypatch, tmp_path, "B8")
    assert end(rk) == [OFF]


def test_run_end_survives_a_broken_lock(rk, monkeypatch):
    put(rk, b("B2", ["b"], "parked"))
    def boom(*a):
        raise OSError("gone")
    monkeypatch.setattr(ship_lock, "waiters", boom)
    assert end(rk) == [OFF]


def test_no_run_end_while_a_resumable_batch_is_left(rk):
    put(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], "parked", after=["B1"]))
    assert end(rk) == []
    put(rk, b("B1", ["a"], "parked"), b("B2", ["b"], "parked", after=["B1"]))
    assert end(rk) == [OFF]


def test_start_room_wait_starts_once_a_slot_frees(bk, capsys, clock, monkeypatch):
    import backlog_cap
    caps = iter([(0, "cap: 0 (room 0)")] * 2)
    monkeypatch.setattr(backlog_cap, "start_cap", lambda *a, **k: next(caps, (1, "cap: 1 (room 2)")))
    bput(bk, b("B1", ["a.py"], "parked", reason="r"))
    rc = br.main(["start", "B1", "--room-wait", "60", "--retry", "10"])
    cap = capsys.readouterr()
    lines = cap.out.splitlines()
    assert rc == 0 and lines[:3] == ["cap: 0 (room 0)", "waiting for room: B1 (cap 0); start retried every 10 s for up to 60 s", "cap: 1 (room 2)"]
    assert lines[3].startswith("B1 running lead=") and len(lines) == 4 and clock == [10, 10] and cap.err.count("run config: ") == 1


def test_start_room_wait_gives_up(bk, capsys, clock):
    bput(bk, b("B1", ["a.py"]))
    assert run(capsys, "start", "B1", "--cap", "0", "--room-wait", "15", "--retry", "10") == (
        2, "waiting for room: B1 (cap 0); start retried every 10 s for up to 15 s\n" + BLOCKED + "\n")
    assert clock == [10, 5] and get(bk, "B1")["state"] == "planned"


def test_start_room_wait_starts_the_others_at_once(bk, capsys, clock):
    bput(bk, b("B1", ["a.py"]), b("B2", ["b.py"]))
    rc, out = run(capsys, "start", "B1", "B2", "--cap", "1", "--room-wait", "5", "--retry", "5")
    lines = out.splitlines()
    assert rc == 2 and lines[0].startswith("B1 running lead=") and lines[1].startswith("waiting for room: B2 (cap 1)")
    assert lines[2] == "BLOCKED: no free slot for B2 (cap 1); sl backlog start B2 --room-wait S waits for one"


def test_start_refuses_at_once_by_default_and_room_wait_needs_ids(bk, capsys, clock):
    bput(bk, b("B1", ["a.py"]))
    assert run(capsys, "start", "B1", "--cap", "0") == (2, BLOCKED + "\n") and clock == []
    assert run(capsys, "start", "--cap", "0", "--room-wait", "5") == (2, "BLOCKED: --room-wait needs batch ids; sl backlog run waits for room by itself\n")


def test_run_never_waits_inside_a_start(bk, capsys, clock):
    bput(bk, b("B2", ["b.py"]))
    rc, out = run(capsys, "run", "--cap", "0", "--timeout", "0", "--poll", "10")
    assert out.splitlines()[-1] == "TIMEOUT" and clock == []
```
**Steps:** 1 failing test, 2 run: FAIL, 3 implement, 4 run: PASS

## Docs

App type: library. **Probe entry:** none (Markdown)

### T5 docs · Complexity 1 · Est. context 34k
**Owns:** skills/subagent-driven-development/backlog-main.md, docs/tools.md, tests/scripts/test_docs_backlog_run_1365.py
**Components:** 1
**LOC owned:** 45
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 3 min
**Notes:** insert these sentences; change no other wording (existing tests pin it); each long numbered item stays one line. Run also tests/scripts/test_docs_tools_1130.py, test_docs_backlog_note_room_1113.py, test_docs_backlog_run_673.py and test_backlog_docs_1152.py.
- backlog-main.md item 5, replace `; while no batch is running or needs_decision, `run` does not end on it: it prints `waiting for room: cap 0; start retried every 300 s until --timeout` and retries start every `--retry` s until TIMEOUT (disk and machine-load refusals still end the run).` with: `. While no batch is running and a startable batch only lacks a free slot (any cap, #1365), `run` does not end: it prints `waiting for room: cap 0; start retried every 300 s until --timeout` (next to a needs_decision batch it also names the waiting batches and that batch's `sl backlog decide --print --batch B`; answer it while the run waits) and retries start every `--retry` s until TIMEOUT. Disk and machine-load refusals still end the run; a run that ends names each planned batch and its next command (`B is planned; sl backlog start B or sl backlog run starts it`). The `run config:` line shows once per run, again only when the resolved config changes.`
- backlog-main.md item 5, after the sentence that ends `: run `sl fleet off` yourself then.`: ` A `run end: B is parked and a ship of it (merge --from-main) waits for the ship lock; fleet off does not stop it` line (or `holds the ship lock`) names your own ship of a parked batch that is still to finish (#1365).`
- backlog-main.md item 4, at its end: ` `"$SL" backlog start B --room-wait S` (ids required, as a background command) retries a batch refused for room every `--retry` s (300) for S seconds; without it a refused start ends at once (#1365).`
- backlog-main.md item 7, after `and only `start B` starts it.`: ` `"$SL" backlog park B --after B2 [B3 ...]` records that a planned or parked batch waits for others (a lead that parked because it needs another batch's fix): `run` and a plain `start` resume it once they all shipped, `start B` resumes it now, `park B --reason R` drops the link (#1365).`
- backlog-main.md item 8, after `or turn the fleet off to hand over.`: ` To end a session while batches are planned, stop the background `backlog run` (that stops no lead), then run `"$SL" backlog run --drain`: it starts nothing, reports each running lead's end, goes on past a parked batch, returns at once on needs_decision (answer it, run it again) and ends with `drained: no lead runs` and the planned batches (#1365).`
- docs/tools.md row `| `backlog_run` note and cap 0 (#1113, #1114) |`: `with a planned batch and no running or needs_decision batch prints` becomes `with a planned batch and no running batch prints`. New row right after it: `| `backlog_run` run loop (#1365) | `run` with nothing running and a startable batch that only lacks a free slot (any cap, also next to a needs_decision batch) prints `waiting for room: ...` and retries start every `--retry` s; every other end names each planned batch (`B is planned; sl backlog start B or sl backlog run starts it`). `run config:` prints once per run. `park B --after B2` (stored as the batch's `after`): `run` and a plain `start` resume B once B2 shipped; a start clears the link. `start B --room-wait S [--retry 300]` retries a refusal for room. The run end names a parked batch whose ship holds or waits for the ship lock (`ship_lock.waiters`). `run --drain` starts nothing and ends with `drained: no lead runs`. |`
**Test code (verbatim):**
```python
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAIN = (ROOT / "skills/subagent-driven-development/backlog-main.md").read_text().splitlines()
TOOLS = (ROOT / "docs/tools.md").read_text().splitlines()
RUN = (ROOT / "skills/subagent-driven-development/scripts/backlog_run.py").read_text()


def item(n):
    return next(x for x in MAIN if x.startswith(f"{n}. "))


def test_main_rules_name_the_run_loop():
    five = item(5)
    for s in ("While no batch is running and a startable batch only lacks a free slot (any cap, #1365), `run` does not end",
              "`B is planned; sl backlog start B or sl backlog run starts it`", "The `run config:` line shows once per run",
              "run end: B is parked and a ship of it (merge --from-main) waits for the ship lock; fleet off does not stop it"):
        assert five.count(s) == 1, s
    assert "while no batch is running or needs_decision" not in five
    assert '`"$SL" backlog start B --room-wait S`' in item(4)
    assert '`"$SL" backlog park B --after B2 [B3 ...]`' in item(7)
    assert '`"$SL" backlog run --drain`' in item(8) and "`drained: no lead runs`" in item(8)


def test_tools_row_and_code_agree():
    i = next(i for i, x in enumerate(TOOLS) if x.startswith("| `backlog_run` note and cap 0 (#1113, #1114) |"))
    assert "with a planned batch and no running batch prints" in TOOLS[i]
    row = TOOLS[i + 1]
    assert row.startswith("| `backlog_run` run loop (#1365) |")
    for s in ("`park B --after B2`", "`start B --room-wait S [--retry 300]`", "`run --drain`", "`ship_lock.waiters`"):
        assert s in row, s
    for s in ("drained: no lead runs", " or sl backlog run starts it", "; fleet off does not stop it", "--room-wait", "--drain"):
        assert s in RUN, s
```
**Steps:** 1 failing test, 2 run: FAIL, 3 implement, 4 run: PASS

## Review Focus

- Backlog scripts (CLI): state (after links across start, skip, reset; a refused park changes nothing), protocol (argv of park, start, run), races (a batch shipped outside the loop).
- Docs (library): none beyond the pins.

## Self-review

Each issue entry maps to a task: 1 and 2 to T3, 3 to T1, T3 and T4, 4 to T2 and T4, 5 to T3; docs T5. No two parallel tasks share a file (T3 before T4).
