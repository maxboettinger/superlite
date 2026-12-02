# B443: seam reruns and the crash probe stay deterministic under concurrent load (#1420)

**Goal:** a `pt_review contract --seam` part 3 rerun that fails or hangs once is retried once, alone, before it is logged; probe_run reports a server that died just after answering as a crash group whatever the machine load, so `test_generated_server_adapter_regression_tests_run_against_the_adapter` is deterministic.
**Architecture:** pt_review.py: a machine-wide reader-writer flock (`<superlite home>/locks/seam-rerun.lock`) around each part 3 attempt: the first run holds it shared, the one retry exclusive. probe_run.py: the worker flags a server found stopped at a request probe's pre-check; the parent's Worker turns the flag into a `ServerDied` crash of that worker's previous passing request probe. docs/tools.md gets one appended line each.
**Tech stack:** Python 3 stdlib (fcntl, contextlib, subprocess, threading), pytest via `sl run_tests`; `uv run ty check` must pass.
**Spec:** issue #1420 (both parts quoted in the Design below); research .superlite/research/R1.md.
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/pt_review.py, skills/subagent-driven-development/probes/probe_run.py, tests/scripts/test_probe_run.py, tests/scripts/test_seam_retry_1420.py (new), docs/tools.md (append-only: add lines at the end, never reorder, rewrite or delete existing ones) and tests/scripts/fixtures/probe_server/src/fixture_site.py (no started batch holds it). Never edit run_tests.py, fleet*.py, trees.py, worktree.py, status.py, feedback.py, guard_judge.py, backlog_brief.py, `sl` or pyproject.toml (other started batches hold them).
- pt_review part 3's mismatch text stays `<Tb> tests fail with the real producer (SUPERLITE_REAL=1): <last line>` and `<Tb> tests hung (> Ns) with SUPERLITE_REAL=1`: incident dedupe and existing tests match it.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b443-load-flaky-seams-and-probe/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Issue part 1: "`pt_review contract --seam Ta,Tb` logged several seam failures that were not contract breaks. Each `uv run` reinstalled a heavy dependency in a venv shared with other workers, and the reruns raced. Cause: `rerun_consumer_tests` runs the consumer's tests once, and `cmd contract` logs every mismatch as an open incident. Expected: a failed rerun is retried once, alone, before it is logged, or reruns are serialised per venv. Test idea: a consumer test command that fails on its first call and passes on the second. The seam run logs `verified`, not an incident."
Fix: every part 3 attempt runs inside `seam_lock(exclusive, wait)`. The first attempt holds the lock shared, so seam reruns still run side by side. An attempt that fails (exit other than 0 and 5) or hangs is retried once with the lock held exclusively: the retry waits for every running seam rerun on the machine to finish and keeps new ones out, so it runs alone. A retry that passes adds a note and no mismatch, so the seam logs `verified`; a retry that fails gives the mismatch from its own output plus a note. A lock not taken within `--timeout` seconds runs the attempt without it, with a note.

Issue part 2: "`test_generated_server_adapter_regression_tests_run_against_the_adapter` (line 391) failed once in a full run on a loaded test host: the crash probe produced no failure group (assert at line 394). It passed 20 of 20 times alone. Expected: deterministic under load. Test idea: delay server start artificially and assert the failure group still appears; print the probe result in the assert message."
Cause (R1, read from the code): the fixture's `/crash` sends its 200 response, then closes the listener. Under load the client gets the response, and probe_run's post-probe health check (probe_run.py:418) connects before the server thread closes the listener, so `echo_10` passes. The next request probe's pre-check (probe_run.py:311) finds the server stopped and restarts it without recording anything: no failure group. A real server that dies just after answering is lost the same way.
Fix: the worker sets `st.found_dead` when that pre-check finds a started server stopped and reports it in the reply's `server` dict; the parent's `Worker.step` records the worker's previous passing request probe as a late death; after all probes ran and before grouping, each such probe that still reads `pass` becomes `crash` / `ServerDied` / `server found stopped before the next request probe; restarted`. The fixture's `/crash` closes the listener before it answers, so both crash tests always see the death at the post-check.

Ruling: the retry covers a hang too (because a dependency reinstall under load outlasts the timeout as easily as it breaks a test); its cost is at most one more `--timeout` (lead's ruling).
Ruling: the lock is machine-wide, not per venv (because a cmd= may `cd` into another project, so the venv it uses cannot be read reliably; retries are rare, so waiting for all seam reruns costs little); its wait is bounded by `--timeout` (lead's ruling).
Ruling: part 2 is fixed in probe_run, not only in the fixture (because the lost crash is a runner defect any real server that answers before dying hits); the fixture swap only removes the remaining case where the next probe's own request meets the dying listener and gets a connection error instead of ServerDied (lead's ruling).
Ruling: the new probe test delays the death (an adapter `health()` that turns false one check late) instead of the server start (because R1 found the start synchronous and not involved) (lead's ruling).
Ruling: a death after a worker's last request probe stays unseen (no further pre-check); no new end-of-run check (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  C["contract --seam Ta,Tb"] --> R1["part 3 run: seam lock shared"]
  R1 -->|"fail or hang"| R2["retry: seam lock exclusive"]
  R1 -->|pass| V["verified"]
  R2 -->|pass| V
  R2 -->|fail| I["incident"]
  W["probe worker pre-check"] -->|"server stopped"| F["reply server.found_dead"]
  F --> P["parent Worker: late death of previous request probe"]
  P --> G["crash ServerDied group"]
```

## File structure

- skills/subagent-driven-development/scripts/pt_review.py: `SEAM_LOCK`, `seam_lock_path`, `seam_lock`, the retry in `rerun_consumer_tests`, module docstring line (T1).
- tests/scripts/test_seam_retry_1420.py: part 3 retry tests (T1).
- skills/subagent-driven-development/probes/probe_run.py: `_WorkerState.found_dead`, the reply flag, `Worker.last_request`, `Cfg.late_deaths`, `LATE_DEATH`, the post-run conversion, `stats.server_found_dead` (T2).
- tests/scripts/fixtures/probe_server/src/fixture_site.py: `/crash` closes the listener before it answers (T2).
- tests/scripts/test_probe_run.py: the late-death test and assert messages (T2).
- docs/tools.md: two appended lines (T3).

## Task graph

```mermaid
flowchart LR
  T1[seam rerun retry alone]
  T2[probe late server death]
  T3[tools doc lines]
  %% taskgraph
  T1 --> T3
  T2 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 probe late server death :t2, 0, 695s
  T3 tools doc lines :t3, 695, 632s
  section lane 2
  T1 seam rerun retry alone :t1, 0, 686s
```

critical path: T2 → T3 (22.1 min) · peak width 2 · predicted build 22.1 min · predicted total ≈ 40.6 min

## pt_review

### T1 seam rerun retry alone · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_seam_retry_1420.py
**Components:** 1
**LOC owned:** 190
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 190 LOC, fast tests)
**Consumes:** state.home() -> Path (existing) · run_tests.run_captured (existing) · pyrun.run_tree (existing)
**Produces:** pt_review.SEAM_LOCK: str · pt_review.seam_lock_path() -> Path · pt_review.seam_lock(exclusive: bool, wait: float) -> Iterator[bool]
**Review Focus:** concurrency and protocol: `test_a_rerun_that_fails_once_is_retried_alone_and_logs_verified`, `test_the_retry_holds_the_seam_lock_alone`, `test_a_rerun_that_fails_twice_logs_one_incident`, `test_a_hung_first_rerun_is_retried`, `test_a_passing_rerun_runs_once`, `test_a_busy_lock_is_waited_for_at_most_the_timeout`, `test_bare_pytest_rerun_is_retried`
**Notes:**
- `SEAM_LOCK = "seam-rerun.lock"`; `seam_lock_path()` returns `state.home() / "locks" / SEAM_LOCK` read at call time (SUPERLITE_HOME moves it). `seam_lock` is a `contextlib.contextmanager`: make the parent folder, open the file for append, try `fcntl.flock(fd, (LOCK_EX if exclusive else LOCK_SH) | LOCK_NB)` every 0.1 s until `wait` seconds passed; yield True when held, False when not (also on OSError opening or locking); close the file on exit. Reuse no run_tests lock code (its queue is for full suites).
- In `rerun_consumer_tests`, after cmd, env and the one-time setup are decided, move the run and its result reading into one inner attempt that returns `(proc or None for a hang, last line)`; the setup step and its skip notes stay outside and run once. Call it under `seam_lock(False, timeout)`; when that yields False add note `part3: seam rerun lock busy for {timeout:.0f}s; {Tb} tests ran without it (#1420)`. An attempt that hung or whose exit is neither 0 nor 5 is retried once under `seam_lock(True, timeout)` (same busy note when not held). Retry passes: note `part3: {Tb} tests failed on the first run ({last line}); passed when rerun alone (#1420)`, or `part3: {Tb} tests hung on the first run (> {timeout:.0f}s); passed when rerun alone (#1420)` after a hang; no mismatch. Retry fails or hangs: the mismatch is built from the retry exactly as today, plus note `part3: {Tb} tests failed twice, the second run alone (#1420)`. Exit 5 on either run keeps today's skip note. Notes go in the returned notes list (printed as `note: ...`).
- Module docstring (line 13-14): add that a seam run retries a failed or hung part 3 run once, alone, under the seam lock before it logs (#1420).
**Test code (verbatim):** tests/scripts/test_seam_retry_1420.py:
```python
"""#1420: pt_review part 3 retries a failed or hung consumer rerun once, alone, before it logs an incident."""
from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import shlex
import shutil
import sys
import textwrap
from pathlib import Path

import pytest
from _fixtures import FIXTURES  # noqa: E402

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

_spec = importlib.util.spec_from_file_location("pt_review", SCRIPTS / "pt_review.py")
pt_review = importlib.util.module_from_spec(_spec)
sys.modules["pt_review"] = pt_review
_spec.loader.exec_module(pt_review)

pytestmark = pytest.mark.skipif(os.name == "nt", reason="fcntl flock")

FLAKY = textwrap.dedent('''\
    import fcntl
    import os
    import sys
    import time
    from pathlib import Path

    here = Path(sys.argv[1])
    fail_until, mode = int(sys.argv[2]), sys.argv[3]
    calls = here / "calls"
    n = int(calls.read_text()) + 1 if calls.exists() else 1
    calls.write_text(str(n))
    lock = Path(os.environ["SUPERLITE_HOME"]) / "locks" / "seam-rerun.lock"
    with open(lock, "a") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_SH | fcntl.LOCK_NB)
            state = "free"
        except BlockingIOError:
            state = "held"
    with open(here / "lock.log", "a") as fh:
        fh.write(state + "\\n")
    if n <= fail_until:
        if mode == "hang":
            time.sleep(30)
        print(f"call {n}: broken under load")
        sys.exit(1)
    print(f"call {n}: ok")
''')

OWNS = "**Owns:** src/minisheet/static/index.html, tests/test_ui.py"


@pytest.fixture()
def proj(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    dest = tmp_path / "proj"
    shutil.copytree(FIXTURES / "review_basic", dest)
    (dest / "flaky.py").write_text(FLAKY, encoding="utf-8")
    (dest / "tests").mkdir(exist_ok=True)
    (dest / "tests" / "test_ui.py").write_text("def test_ui():\n    assert True\n", encoding="utf-8")
    return dest


def consumer(proj: Path, fail_until: int, mode: str = "fail") -> None:
    """T3 runs flaky.py as its cmd=: it fails (or hangs) `fail_until` times, then passes."""
    cmd = f"{shlex.quote(sys.executable)} flaky.py {shlex.quote(str(proj))} {fail_until} {mode}"
    plan = proj / "plan.md"
    text = plan.read_text(encoding="utf-8")
    assert OWNS in text
    plan.write_text(text.replace(OWNS, OWNS + f"\n**Tests:** fast cmd={cmd}"), encoding="utf-8")


def contract(proj: Path, *extra: str) -> int:
    return pt_review.main(["contract", "--plan", str(proj / "plan.md"), "--root", str(proj),
                           "--seam", "T2,T3", "--log", str(proj / "seam.jsonl"), *extra])


def log_kinds(proj: Path) -> list[str]:
    log = proj / "seam.jsonl"
    if not log.exists():
        return []
    return [json.loads(ln)["kind"] for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]


def test_a_rerun_that_fails_once_is_retried_alone_and_logs_verified(proj: Path, capsys):
    consumer(proj, fail_until=1)
    assert contract(proj) == 0
    out = capsys.readouterr().out
    assert "MISMATCH" not in out and "PASS: verified: seam T2↔T3" in out, out
    assert "note: part3: T3 tests failed on the first run (call 1: broken under load); passed when rerun alone (#1420)" in out, out
    assert log_kinds(proj) == ["verified"]
    assert (proj / "calls").read_text() == "2"


def test_the_retry_holds_the_seam_lock_alone(proj: Path):
    consumer(proj, fail_until=1)
    assert contract(proj) == 0
    assert (proj / "lock.log").read_text().split() == ["free", "held"]  # first run shares the lock; the retry holds it alone


def test_a_rerun_that_fails_twice_logs_one_incident(proj: Path, capsys):
    consumer(proj, fail_until=2)
    assert contract(proj) == 1
    out = capsys.readouterr().out
    assert "note: part3: T3 tests failed twice, the second run alone (#1420)" in out, out
    assert "T3 tests fail with the real producer (SUPERLITE_REAL=1): call 2: broken under load" in out, out
    assert log_kinds(proj) == ["exception"]
    assert (proj / "calls").read_text() == "2"


def test_a_hung_first_rerun_is_retried(proj: Path, capsys):
    consumer(proj, fail_until=1, mode="hang")
    assert contract(proj, "--timeout", "3") == 0
    out = capsys.readouterr().out
    assert "note: part3: T3 tests hung on the first run (> 3s); passed when rerun alone (#1420)" in out, out
    assert log_kinds(proj) == ["verified"]


def test_a_passing_rerun_runs_once(proj: Path, capsys):
    consumer(proj, fail_until=0)
    assert contract(proj) == 0
    assert "rerun alone" not in capsys.readouterr().out
    assert (proj / "calls").read_text() == "1"


def test_a_busy_lock_is_waited_for_at_most_the_timeout(proj: Path, capsys):
    consumer(proj, fail_until=0)
    lock = pt_review.seam_lock_path()
    assert lock == Path(os.environ["SUPERLITE_HOME"]) / "locks" / "seam-rerun.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)  # another seam check's retry that does not end
        assert contract(proj, "--timeout", "2") == 0
    out = capsys.readouterr().out
    assert "note: part3: seam rerun lock busy for 2s; T3 tests ran without it (#1420)" in out, out
    assert (proj / "calls").read_text() == "1"


def test_bare_pytest_rerun_is_retried(proj: Path, capsys):
    seen = proj / "seen"
    (proj / "tests" / "test_ui.py").write_text(textwrap.dedent(f'''\
        from pathlib import Path


        def test_flaky_once():
            seen = Path({str(seen)!r})
            first = not seen.exists()
            seen.write_text("1")
            assert not first, "broken under load"
    '''), encoding="utf-8")
    assert contract(proj) == 0
    out = capsys.readouterr().out
    assert "passed when rerun alone (#1420)" in out, out
    assert log_kinds(proj) == ["verified"]
```
**Steps:** 1 write the test file, 2 run it: FAIL, 3 implement, 4 run: PASS, 5 run tests/scripts/test_pt_review_part3_env_1244.py and tests/scripts/test_pt_review.py: PASS, 6 `uv run ty check`: PASS.

**Probe entry:** none (a CLI step that runs subprocesses; its cases are the named tests above)

## probe_run

### T2 probe late server death · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/probes/probe_run.py, tests/scripts/test_probe_run.py, tests/scripts/fixtures/probe_server/src/fixture_site.py
**Components:** 2
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 90 LOC, fast tests)
**Consumes:** none
**Produces:** probe_run.LATE_DEATH: str
**Review Focus:** protocol and state: `test_a_server_found_dead_before_the_next_request_is_a_crash_of_the_probe_before`, `test_generated_server_adapter_regression_tests_run_against_the_adapter`, `test_shared_server_restarts_only_on_crash`
**Notes:**
- `LATE_DEATH = "server found stopped before the next request probe; restarted"`.
- Worker side: `_WorkerState.found_dead = False`. In `_exec_one`'s pre-request check (line 311), when `st.port is not None` and `_healthy(st)` is false, set `st.found_dead = True` before the stop and start. The message loop's `rep["server"]` gains `"found_dead": st.found_dead`, then resets it to False.
- Parent side: `Worker.last_request` (`tuple[dict, Any] | None`, None at start). In `Worker.step`, after popping `srv`: when `srv.get("found_dead")` and `last_request` is set, append it to `cfg.late_deaths` under `cfg.stats_lock`; then set `last_request = (meta, size)` when `meta["entry"]` is `request` or `raw` and the reply's status is `pass`, else None. `Cfg.__init__` sets `self.late_deaths: list = []`.
- After `done.sort(...)` and before the grouping loop: for each `(meta, size)` in `cfg.late_deaths`, the result in `done` with `id == meta["id"]` whose status is still `pass` gets `status="crash", exc="ServerDied", detail=LATE_DEATH, frames=[], size=size, probe_meta=meta, prev_pass_size=None` (check `shrink_group` and `write_regression` read nothing else from a failing result). `results["stats"]` gains `"server_found_dead": len(cfg.late_deaths)`.
- fixture_site.py `do_GET`: for `/crash` call `self.server.crash()` before `self._send(200, {"crashing": True})`; docstring line unchanged.
- In test_probe_run.py, add `LAGGING_HEALTH` and the new test below after `test_shared_server_restarts_only_on_crash`, and change two asserts: in `test_shared_server_restarts_only_on_crash` the last line becomes `assert len(res["failures"]) == 1 and res["failures"][0]["exc"] == "ServerDied", (res["failures"], res["stats"])`; in `test_generated_server_adapter_regression_tests_run_against_the_adapter` the first assert becomes `assert res.get("failures"), ("the crash probe should produce a failure group", [p for p in res.get("probes", []) if p["id"] == "http/echo_10"], res.get("stats", res))`.
**Test code (verbatim):** tests/scripts/test_probe_run.py (added):
```python
LAGGING_HEALTH = '''

_LAG = {"after_crash": 0}
_fixture_request = request
_fixture_start = start_server


def start_server():
    _LAG["after_crash"] = 0
    return _fixture_start()


def request(method, path, body):
    out = _fixture_request(method, path, body)
    if path.startswith("/crash"):
        _LAG["after_crash"] = 1
    return out


def health():
    """Healthy at the first check after /crash, stopped from the next: the server died just after the runner looked."""
    if _LAG["after_crash"]:
        _LAG["after_crash"] += 1
        return _LAG["after_crash"] == 2
    return True
'''


def test_a_server_found_dead_before_the_next_request_is_a_crash_of_the_probe_before(tmp_path):
    proj = make_project(tmp_path, "probe_server")
    with open(proj / "adapter.py", "a", encoding="utf-8") as fh:
        fh.write(LAGGING_HEALTH)
    res = run(proj, "--categories", "http", "--probes", proj / "probes_crash", "--workers", "1",
              "--files", "src/fixture_site.py")
    assert len(res.get("failures", [])) == 1, (res.get("failures"), res.get("stats", res))
    group = res["failures"][0]
    assert group["probes"] == ["http/echo_10"] and group["kind"] == "crash" and group["exc"] == "ServerDied", group
    assert group.get("regression_test"), group
    echo10 = next(p for p in res["probes"] if p["id"] == "http/echo_10")
    assert echo10["status"] == "crash" and "before the next request probe" in echo10["message"], echo10
    assert res["stats"]["server_found_dead"] == 1 and res["stats"]["server_starts"] == 2, res["stats"]
```
**Steps:** 1 add the test, 2 run it: FAIL, 3 implement probe_run.py and the fixture, 4 run tests/scripts/test_probe_run.py: PASS, 5 run the three crash tests 10 times in a row (`-p no:randomly` not needed): PASS each, 6 `uv run ty check`: PASS.

**Probe entry:** none (the probe runner itself; its cases are the named tests above)

## Docs

### T3 tools doc lines · Complexity 1 (O-1) · Est. context 20k
**Owns:** docs/tools.md
**Components:** 1
**LOC owned:** 2
**Tests:** fast cmd=grep -c "(#1420)" docs/tools.md | grep -qx 2
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1 min (1 component, 2 LOC, fast tests)
**Consumes:** none (docs: it quotes the note texts T1 and T2 commit)
**Produces:** none (docs)
**Notes:** Append exactly these two lines at the end of docs/tools.md, after its last line, each as its own paragraph (a blank line before each); change no other line. Before appending, read pt_review.py and probe_run.py in your tree and correct a quoted note text only if the code prints it differently.
**Test code (verbatim):** the two lines:
```markdown
`pt_review contract --seam` part 3 runs the consumer's tests under a machine-wide lock (`<superlite home>/locks/seam-rerun.lock`) held shared, and retries a failed or hung run once with it held exclusively, so the retry runs alone among seam reruns: a retry that passes logs `verified` with `note: part3: <Tb> tests failed on the first run (<last line>); passed when rerun alone (#1420)` (`hung on the first run (> Ns)` after a hang), one that fails logs the incident with `note: part3: <Tb> tests failed twice, the second run alone (#1420)`; a lock not taken within `--timeout` runs the tests without it (`note: part3: seam rerun lock busy for Ns; <Tb> tests ran without it`).

`probe_run` reports a server it finds stopped at a request probe's pre-check, after that worker's previous request probe passed its health check, as a `crash` `ServerDied` of that previous probe (`server found stopped before the next request probe; restarted`), so a server that dies just after answering gives the same failure group under load; `stats.server_found_dead` counts these finds (#1420).
```
**Steps:** 1 append the lines, 2 run the cmd= check: PASS.

## Review Focus

Package pt_review (CLI, subprocess, file lock): concurrency (shared first run, exclusive retry, bounded wait), protocol (note and mismatch text, verified vs. incident). Package probe_run (worker protocol): state (found_dead reset per reply, last_request per worker), protocol (reply `server` dict). Cases are in T1 and T2.

## Self-review

Coverage: issue part 1 maps to T1, part 2 to T2, docs to T3. No placeholders. T1 and T2 share no file; T3 waits for both. Plan under 15k characters.
