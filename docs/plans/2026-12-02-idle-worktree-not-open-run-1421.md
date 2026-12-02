# B444: an idle leftover worktree is not an open run (#1421)

**Goal:** `worktree.open_runs` drops a worktree found through its stable.json plan when it is idle (no commit beyond the default branch, no change outside `.superlite/`, no live session, no worker with a task in flight), so plan lint and `sl worktree ensure` stop warning OVERLAP for it; a run that has just started still counts.
**Architecture:** worktree.py only: two new functions `default_ref(top)` and `idle_run(path, ref)`; `open_runs` collects the stable.json runs as today, then drops each one no live backlog batch names for which `idle_run` holds. Callers (`ensure_lines`, plan_tools `cross_run_warnings`) are unchanged.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1421.md (issue #1421).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/worktree.py, tests/scripts/test_open_runs_idle_1421.py and docs/tools.md (append-only: add one line at the end, never reorder, rewrite or delete an existing line). Never edit finish.py, state.py, orchestrator.py, fleet_state.py, plan_tools.py or any other file.
- `open_runs(top, here=None)` keeps its signature, its return shape (`[{label, path, files}]` sorted by path) and its never-raise contract; `ensure_lines` and its output text are unchanged.
- Reuse, never copy: the default ref comes from `finish._default_ref(git, top)`, the session owner from `state.live_owner` and `orchestrator.alive_owner`, worker records from `fleet_state.workers`; each imported lazily inside the function (`import x  # noqa: E402`), as worktree.py already does for plan_tools and trees. Every new line keeps the file's `# O(...)` comment style.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b444-idle-worktree-not-open-run/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

`open_runs` today adds every registered worktree whose `.superlite/stable.json` names an existing plan, then the backlog batches not planned or shipped. New, after both loops: the stable.json paths that no counted batch named are checked with `idle_run(path, ref)`, `ref = default_ref(top)` computed once (only when such a path exists); an idle one is removed from the result.

`idle_run(path, ref) -> bool` is True only when all hold, checked cheapest first, any exception -> False:
1. no live session: with `sd = path / ".superlite"`, `state.live_owner(sd)` is None, or `orchestrator.alive_owner(sd)` is None and the binding (`state._binding(sid)`, line 2) records a positive integer pid (a recorded pid that does not answer is dead; no usable pid: cannot tell, live);
2. no `fleet_state.workers(sd)` record whose `state` is `starting` or `busy`;
3. `ref` is not None;
4. `git(path, "rev-list", "--count", f"{ref}..HEAD")` exits 0 with output `0`;
5. `git(path, "status", "--porcelain", "--", ".", ":(exclude).superlite")` exits 0 with empty output.

`default_ref(top) -> str | None` returns `finish._default_ref(git, top)` (lazy import of finish; None on any exception).

Ruling: the idle rule applies only to worktrees found through stable.json; a worktree a backlog batch not planned or shipped names always counts with its plan Owns and batch files merged, because main's backlog.json is that run's liveness record and a lead that just started has an empty diff (lead's ruling).
Ruling: a live worker is one in state `starting` or `busy` (a task in flight); `ready` workers wait for reuse and change nothing on their own, and leftover fleets keep them, so counting them would keep the reported false OVERLAP (lead's ruling).
Ruling: a session binding with no usable pid counts as live (cannot tell; warn-only bias), unlike `alive_owner`'s takeover rule where unknown is never alive; a recorded dead pid is not live (lead's ruling).
Ruling: an untracked file counts as an uncommitted change (an abandoned run's uncommitted plan in docs/plans keeps its worktree open); only `.superlite/` is left out of the status check, by pathspec, since tests and a repo without info/exclude show it (lead's ruling).
Ruling: the main checkout follows the same rule (on the default branch it has no commit beyond it; a change, session or worker keeps it open) (lead's ruling).
Ruling: `finish._default_ref` is reused through a lazy import instead of a sixth copy; finish imports worktree only lazily, so there is no import-time cycle (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  L["git worktree list"] --> P["stable.json plan runs"]
  B["backlog.json live batches"] --> R["runs"]
  P --> R
  R --> Q{"plan-only run idle_run?"}
  D["default_ref(top)"] --> Q
  Q -- "idle" --> X["dropped"]
  Q -- "open" --> O["open_runs result"]
  O --> E["ensure_lines / plan lint OVERLAP"]
```

## File structure

- skills/subagent-driven-development/scripts/worktree.py: `default_ref`, `idle_run`, the drop step in `open_runs`, module and open_runs docstrings (T1).
- tests/scripts/test_open_runs_idle_1421.py: the tests below (T1).
- docs/tools.md: one appended line (T1).

## Task graph

```mermaid
flowchart LR
  T1[idle worktree is not an open run]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 idle worktree is not an open run :t1, 0, 584s
```

critical path: T1 (9.7 min) · peak width 1 · predicted build 9.7 min · predicted total ≈ 26.2 min

## Worktree

### T1 idle worktree is not an open run · Complexity 3 (O-1) · Est. context 34k
**Owns:** skills/subagent-driven-development/scripts/worktree.py, tests/scripts/test_open_runs_idle_1421.py, docs/tools.md
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 150 LOC, fast tests)
**Covers:** 1, 2, 3, 4
**Consumes:** finish._default_ref(g, top) -> str | None (existing) · state.live_owner(sd, sid=None) -> str | None (existing) · orchestrator.alive_owner(sd) -> tuple[str, int] | None (existing) · fleet_state.workers(sd, state=None) -> dict (existing)
**Produces:** worktree.default_ref(top) -> str | None · worktree.idle_run(path: Path, ref: str | None) -> bool · worktree.open_runs(top, here=None) -> list[dict] (unchanged signature; idle stable.json runs dropped)
  e.g. idle_run(Path("/r/.claude/worktrees/old"), "main") -> True (no commit, clean, no owner)
  e.g. idle_run(Path("/r/.claude/worktrees/old"), None) -> False
**Review Focus:** state: `test_only_the_live_owner_gives_an_overlap_line` (two stable.json worktrees owning src/x.py, one idle, one with a live session: exactly one OVERLAP line, naming superlite/live); `test_owner_without_a_recorded_pid_counts`; `test_dead_owner_does_not_keep_an_idle_worktree`; `test_worker_with_a_task_in_flight_counts` (busy and starting count, ready, stopped, blocked do not); `test_live_batch_keeps_an_idle_worktree_with_its_plan_owns`; `test_no_default_branch_counts`; `test_a_failing_status_counts`.
**Test code (verbatim):**
```python
"""#1421: an idle leftover worktree (no commit beyond the default branch, no change outside .superlite, no live session or worker) is not an open run."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_owns_overlap_493 import SCRIPTS, backlog, git, repo

sys.path.insert(0, str(SCRIPTS))
import worktree  # noqa: E402

OWNS = "src/x.py"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "caller")
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_PID", raising=False)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)


@pytest.fixture
def child():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    yield p
    p.kill()
    p.wait()


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def plan_in_superlite(root, owns=OWNS):
    sd = root / ".superlite"
    sd.mkdir(exist_ok=True)
    plan = sd / "plan.md"
    plan.write_text(f"# P\n\n### T1 a\n**Owns:** {owns}\n", encoding="utf-8")
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan)}), encoding="utf-8")


def idle_wt(main, name, owns=OWNS):
    """A worktree at main's HEAD whose plan sits in its .superlite: no commit, no change outside .superlite."""
    wt = main / ".claude" / "worktrees" / name
    git(main, "worktree", "add", "-q", "-b", f"superlite/{name}", str(wt), "HEAD")
    plan_in_superlite(wt, owns)
    return wt


def bind(wt, sid, pid):
    """Session `sid` owns wt/.superlite; line 2 of its binding is `pid` ("" for none)."""
    sd = wt / ".superlite"
    (sd / "session").write_text(sid + "\n", encoding="utf-8")
    b = Path(os.environ["SUPERLITE_HOME"]) / "sessions"
    b.mkdir(parents=True, exist_ok=True)
    (b / sid).write_text(f"{sd.as_posix()}\n{pid}\n{wt.as_posix()}\n", encoding="utf-8")


def labels(main):
    return [r["label"] for r in worktree.open_runs(main)]


def test_idle_worktree_is_not_an_open_run(tmp_path):
    main = repo(tmp_path)
    wt = idle_wt(main, "old")
    (wt / ".superlite" / "progress.md").write_text("- start x\n", encoding="utf-8")
    assert worktree.open_runs(main) == []
    assert worktree.idle_run(wt, "main") is True
    assert worktree.idle_run(wt, None) is False


def test_only_the_live_owner_gives_an_overlap_line(tmp_path, child):
    main = repo(tmp_path)
    idle_wt(main, "old")
    bind(idle_wt(main, "live"), "owner", child.pid)
    me = idle_wt(main, "me")
    lines = worktree.ensure_lines(me, "exists")
    assert len(lines) == 1
    assert lines[0].startswith("worktree: WARNING: OVERLAP: src/x.py also owned by open run superlite/live at ")


def test_dead_owner_does_not_keep_an_idle_worktree(tmp_path):
    main = repo(tmp_path)
    bind(idle_wt(main, "old"), "gone", dead_pid())
    assert worktree.open_runs(main) == []


def test_owner_without_a_recorded_pid_counts(tmp_path):
    main = repo(tmp_path)
    bind(idle_wt(main, "new"), "nopid", "")
    assert labels(main) == ["superlite/new"]


def test_owner_bound_elsewhere_does_not_count(tmp_path, child):
    main = repo(tmp_path)
    bind(idle_wt(main, "old"), "moved", child.pid)
    other = tmp_path / "elsewhere" / ".superlite"
    other.mkdir(parents=True)
    (Path(os.environ["SUPERLITE_HOME"]) / "sessions" / "moved").write_text(f"{other.as_posix()}\n{child.pid}\n{tmp_path.as_posix()}\n", encoding="utf-8")
    assert worktree.open_runs(main) == []


@pytest.mark.parametrize("state, counts", [("busy", True), ("starting", True), ("ready", False), ("stopped", False), ("blocked", False)])
def test_worker_with_a_task_in_flight_counts(tmp_path, state, counts):
    main = repo(tmp_path)
    wt = idle_wt(main, "fl")
    (wt / ".superlite" / "fleet.json").write_text(json.dumps({"on": True, "workers": {"W1": {"state": state}}}), encoding="utf-8")
    assert labels(main) == (["superlite/fl"] if counts else [])


def test_commit_beyond_the_default_branch_counts(tmp_path):
    main = repo(tmp_path)
    wt = idle_wt(main, "work")
    (wt / "b.py").write_text("b\n", encoding="utf-8")
    git(wt, "add", "b.py")
    git(wt, "commit", "-q", "-m", "b")
    assert labels(main) == ["superlite/work"]


def test_branch_behind_the_default_branch_is_idle(tmp_path):
    main = repo(tmp_path)
    idle_wt(main, "old")
    (main / "c.py").write_text("c\n", encoding="utf-8")
    git(main, "add", "c.py")
    git(main, "commit", "-q", "-m", "c")
    assert worktree.open_runs(main) == []


@pytest.mark.parametrize("change", ["modified", "staged", "untracked"])
def test_uncommitted_change_counts(tmp_path, change):
    main = repo(tmp_path)
    wt = idle_wt(main, "dirty")
    if change == "untracked":
        (wt / "new.py").write_text("n\n", encoding="utf-8")
    else:
        (wt / "a.py").write_text("changed\n", encoding="utf-8")
        if change == "staged":
            git(wt, "add", "a.py")
    assert labels(main) == ["superlite/dirty"]


def test_no_default_branch_counts(tmp_path):
    main = repo(tmp_path)
    git(main, "branch", "-m", "main", "trunk")
    idle_wt(main, "old")
    assert worktree.default_ref(main) is None
    assert labels(main) == ["superlite/old"]


def test_live_batch_keeps_an_idle_worktree_with_its_plan_owns(tmp_path):
    main = repo(tmp_path)
    wt = idle_wt(main, "lead")
    backlog(main, {"id": "B9", "state": "running", "worktree": str(wt), "files": ["docs/y.md"]})
    assert [(r["label"], r["files"]) for r in worktree.open_runs(main)] == [("B9 (running)", ["docs/y.md", OWNS])]


def test_shipped_batch_leftover_is_idle(tmp_path):
    main = repo(tmp_path)
    wt = idle_wt(main, "shipped")
    backlog(main, {"id": "B8", "state": "shipped", "worktree": str(wt), "files": ["docs/y.md"]})
    assert worktree.open_runs(main) == []


def test_idle_main_checkout_is_not_an_open_run(tmp_path):
    main = repo(tmp_path)
    me = idle_wt(main, "me")
    with open(main / ".git" / "info" / "exclude", "a", encoding="utf-8") as f:
        f.write(".claude/\n")
    plan_in_superlite(main)
    assert worktree.open_runs(me, here=me) == []
    (main / "a.py").write_text("changed\n", encoding="utf-8")
    assert [r["label"] for r in worktree.open_runs(me, here=me)] == ["main"]


def test_a_failing_status_counts(tmp_path, monkeypatch):
    main = repo(tmp_path)
    idle_wt(main, "old")
    real = worktree.git
    monkeypatch.setattr(worktree, "git", lambda root, *a: (128, "", "boom") if a[:1] == ("status",) else real(root, *a))
    assert labels(main) == ["superlite/old"]
```
**Steps:** 1 write the test file, 2 run: FAIL, 3 implement `default_ref`, `idle_run` and the drop step in `open_runs`, update the module docstring's "Other open runs" paragraph and the open_runs docstring, 4 run: PASS, also tests/scripts/test_owns_overlap_493.py, test_owns_overlap_lint_493.py, test_open_runs_trees_1324.py and test_docs_493_overlap.py, 5 append the docs/tools.md line.
**Notes:** the docs/tools.md line, appended at the end of the file as is: "`worktree.open_runs` (#1421): a worktree whose `.superlite/stable.json` names a plan is no open run when it is idle: a default branch resolves (origin/HEAD, origin/main, main, master), its HEAD has no commit beyond it, `git status` shows no change outside `.superlite/`, no live session owns its `.superlite` (bound to it, and its recorded Claude pid answers; a binding without a pid counts as live) and no fleet worker is `starting` or `busy`; a failed check counts it as open. A worktree a backlog batch not planned or shipped names always counts. Plan lint's OVERLAP lines and `worktree ensure`'s open-run lines follow." The drop step must not spawn git for a path a counted batch names. Check `test_owns_overlap_493.py` really exports `SCRIPTS` (it does: module-level constant).

## Review Focus

Package worktree (library, state, file): app type library; categories state (session binding, worker states), file (git status of another worktree). Risks: a just-started run dropped (the session check), a crashed fleet's stale record, a pathspec that fails to hide `.superlite/` in a repo without info/exclude, an exception escaping `open_runs`.
**Probe entry:** none (open_runs needs a git repository with worktrees on disk; the cases are named tests in T1)

## Self-review

Coverage: spec 1 to 4 all in T1. No placeholders. One task, no edges. Measurable fields filled. Docs fold into T1.
