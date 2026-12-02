# B447: sl status names a main's plan leads (#1425)

**Goal:** `sl status`, and with it the run state a session reads after a compaction, prints one line per running or stopped plan lead (state, last status, report path, worktree, plan path), and leaves out the empty plan and budget lines of a main that only runs plan leads.
**Architecture:** status.py only. New library functions `last_report`, `lead_line` and `lead_lines` read the lead's fleet.json record, its collected report json (`fleet_io.report_dir`) and its plan (`lead_plan`); `overview` appends `lead_lines` as its last lines. `compact_text` prints `overview`, so it needs no change.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1425.md (issue #1425).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/status.py, the new tests/scripts/test_status_plan_leads_1425.py, and docs/tools.md (append-only: add a line at the end of the file; never reorder, rewrite or delete an existing line). Never edit fleet.py, fleet_lead.py, fleet_io.py, compact_text.py or any other file.
- Every existing status test stays green unchanged: tests/scripts/test_sl_status_386.py, test_status_backlog_1367.py, test_status_lead_progress_906.py, test_status_lead_titles_1384.py, test_status_full_wait_655.py, test_docs_b285_tools.py, test_compact_text.py.
- `uv run ty check` passes; product code closes a diagnostic with a typing fix.
- Every code line carries the file's `# O(...)` complexity comment.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b447-status-plan-lead-lines/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today `fleet_line` lists stopped workers by id only and `overview` has a special line for a backlog main but none for a main with plan leads, so such a main reads `plan: none found`, `budget: no plan` and `fleet: on; no workers; stopped: W1, W2`.

A plan lead is a fleet.json worker with `role` `lead` and a non-empty `plan` value: `fleet_lead.start_plan_lead` always records `plan`, a backlog batch lead has none. Batch leads stay out: `sl backlog status` lists them.

Line format (one line, parts joined with `; `):

`lead W1 stopped: last status DONE; report /p/.superlite/fleet/reports/lead-a.json; worktree /p-a; plan docs/plans/a.md`

- state word: the record's `state`; `dead` when it is `stopped` with `dead` set (as `sl fleet status` shows it).
- last status and report: `last_report(sd, wid, w)`. Label = the record's `last_task`, else its `task`, up to the first comma; file = `fleet_io.report_dir(sd, w) / (label + ".json")`. It counts only when it is a json object whose `id` is wid (a label repeats when a later lead takes the same worktree and overwrites the file). Else `last status none; report none`.
- ` (its last turn was not collected)` follows the status when `fleet._is_dropped(w)` holds (stopped before its report was collected).
- worktree: the record's `worktree`, else the parent of `lead_sd`, else `none`.
- plan: a stopped (or dead) lead whose spawn plan has tasks shows that plan, because a later lead may have put another plan into the same run folder; every other lead shows `lead_plan(w)` while its `lead_sd` folder exists. No such plan: the spawn path when it is a file, else `<spawn path> (gone)` when nothing is there, else (a folder: the brief form) `none found`. A path below the worktree is printed relative to it (both resolved), any other absolute, so the line fits the 300 characters a compaction keeps per line.
- order: leads whose state is neither `stopped` nor `blocked` first, in file order; then the others, newest `spawned` first (no int `spawned` counts as 0; ties keep file order).
- `lead_line` never raises: any exception gives `lead W1 <state>: unreadable (KeyError)`.

`overview`: `leads = lead_lines(sd, fleet)`; `led = plan is None and not backlog and bool(leads)`. When `led`, the plan, budget and after-a-crash lines are left out. The lead lines are the last lines of the overview whenever there are any (with an own plan and with a backlog.json too), so the compaction's 3,000 character cap drops the oldest stopped leads first.

Ruling: plan leads only, matched by the `plan` key (because batch leads have no `plan` key and `sl backlog status` lists them) (lead's ruling).
Ruling: the after-a-crash line is left out too for a main that only runs plan leads (because `sl orchestrator resume` exits 2 without a plan, as for the backlog main of #1367) (lead's ruling).
Ruling: the plan is printed relative to its worktree and the report path absolute (because compaction cuts each line at 300 characters and both long paths would not fit) (lead's ruling).
Ruling: lead lines also print beside an own plan or a backlog.json (because the issue asks for one line per running or stopped lead) (lead's ruling).
Ruling: docs/tools.md gets one appended line (append-only), the `status` row stays as it is (lead's ruling).
Ruling: .superlite/test-cmd.json gains "pythonpath": ["skills/subagent-driven-development/scripts"] for commit_task's import check (run-local, not committed; as B434 did) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  F["fleet.json lead records"] --> LL["lead_lines"]
  R["fleet/reports/label.json"] --> LR["last_report"]
  P["lead_plan / spawn plan"] --> LN["lead_line"]
  LR --> LN
  LN --> LL
  LL --> O["overview"]
  O --> S["sl status"]
  O --> C["compact_text run state"]
```

## File structure

- skills/subagent-driven-development/scripts/status.py: `last_report`, `lead_line`, `lead_lines`, the overview change, the module docstring (T1).
- tests/scripts/test_status_plan_leads_1425.py: the tests below (T1).
- docs/tools.md: one line appended at the end (T1).

## Task graph

```mermaid
flowchart LR
  T1[status lead lines]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 status prints one line per plan lead :t1, 0, 416s
```

critical path: T1 (6.9 min) · peak width 1 · predicted build 6.9 min · predicted total ≈ 19.4 min

## Status

### T1 status prints one line per plan lead · Complexity 3 (O-1) · Est. context 34k
**Owns:** skills/subagent-driven-development/scripts/status.py, tests/scripts/test_status_plan_leads_1425.py, docs/tools.md
**Components:** 1
**LOC owned:** 190
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (1 component, about 190 LOC, fast tests)
**Covers:** 1, 2, 3
**Consumes:** none
**Produces:** last_report(sd: Path, wid: str, w: dict) -> tuple[str, Path | None] · lead_line(sd: Path, wid: str, w: dict) -> str · lead_lines(sd: Path, fleet: dict) -> list[str]
**Review Focus:** `test_report_of_another_worker_is_not_shown`: a report json whose id is W9 gives `last status none; report none` for W1; `test_stopped_lead_keeps_its_spawn_plan`: a stopped lead whose run folder holds another plan shows its own spawn plan; `test_lead_line_never_raises`: an exception is `unreadable (RuntimeError)`; `test_gone_worktree_names_the_spawn_plan`: a removed worktree prints the spawn path with ` (gone)`.
**Test code (verbatim):**
```python
"""`status.lead_lines` (#1425): one line per running or stopped plan lead in `sl status` and after a compaction."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import compact_text  # noqa: E402
import status  # noqa: E402

PLAN = "# Plan\n\n**Goal:** g\n\n### T1 {}\n**Owns:** src/a.py\n**Tests:** fast\n"
UNCOLLECTED = " (its last turn was not collected)"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for k in [k for k in os.environ if k.startswith("SUPERLITE_")]:
        monkeypatch.delenv(k)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "me")


def lead(tmp_path, name, **extra):
    """A lead record with its worktree and spawn plan `docs/plans/<name>.md`."""
    wt = tmp_path / name
    (wt / ".superlite").mkdir(parents=True)
    plan = wt / "docs" / "plans" / f"{name}.md"
    plan.parent.mkdir(parents=True)
    plan.write_text(PLAN.format(name), encoding="utf-8")
    w = {"agent": "lead", "role": "lead", "state": "stopped", "task": None, "last_task": f"lead-{name}", "worktree": str(wt),
         "lead_sd": str(wt / ".superlite"), "plan": str(plan), "sent": 5}
    w.update(extra)
    return {k: v for k, v in w.items() if v is not ...}


def main_run(tmp_path, workers, on=True):
    sd = tmp_path / "main" / ".superlite"
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"on": on, "workers": workers}), encoding="utf-8")
    return sd


def report(sd, wid, label, word="DONE"):
    p = sd / "fleet" / "reports" / f"{label}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"status": word, "id": wid, "label": label}), encoding="utf-8")
    return p


def two(tmp_path):
    sd = main_run(tmp_path, {"W1": lead(tmp_path, "a"), "W2": lead(tmp_path, "b")})
    return sd, report(sd, "W1", "lead-a"), report(sd, "W2", "lead-b", "BLOCKED")


def expected(tmp_path, pa, pb):
    return [f"lead W1 stopped: last status DONE; report {pa}; worktree {tmp_path}/a; plan docs/plans/a.md",
            f"lead W2 stopped: last status BLOCKED; report {pb}; worktree {tmp_path}/b; plan docs/plans/b.md"]


def test_two_stopped_leads_replace_the_empty_lines(tmp_path):
    sd, pa, pb = two(tmp_path)
    assert status.overview(sd, None) == [
        f"run: {sd}; owner: none",
        "orchestrator: not set (ungated)",
        "fleet: on; no workers; stopped: W1, W2",
        f"last test run: none in {sd}",
        *expected(tmp_path, pa, pb),
    ]


def test_sl_status_names_both_leads(tmp_path):
    sd, pa, pb = two(tmp_path)
    r = subprocess.run(["bash", str(SCRIPTS / "sl"), "status", "--plan", str(sd)], capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    out = r.stdout.splitlines()
    assert out[-2:] == expected(tmp_path, pa, pb)
    assert not any(x.startswith(("plan:", "budget:")) for x in out)


def test_compaction_names_both_leads(tmp_path):
    sd, pa, pb = two(tmp_path)
    text = compact_text.continuation(str(sd), "me")
    assert "\nlead W1 stopped: last status DONE; report " in text
    assert "\nlead W2 stopped: last status BLOCKED; report " in text
    assert "plan: none found" not in text and "budget:" not in text


def test_running_lead_without_a_report(tmp_path):
    w = lead(tmp_path, "a", state="busy", task="lead-a", last_task=...)
    sd = main_run(tmp_path, {"W1": w})
    lines = status.overview(sd, None)
    assert lines[-1] == f"lead W1 busy: last status none; report none; worktree {tmp_path}/a; plan docs/plans/a.md"
    assert not any(x.startswith(("plan:", "budget:", "after a crash:")) for x in lines)


def test_running_lead_shows_its_run_plan_and_last_status(tmp_path):
    w = lead(tmp_path, "a", state="busy", task="lead-a")
    run_plan = Path(w["lead_sd"]) / "plan.md"
    run_plan.write_text(PLAN.format("own"), encoding="utf-8")
    sd = main_run(tmp_path, {"W1": w})
    p = report(sd, "W1", "lead-a", "NEEDS_DECISION")
    assert status.lead_line(sd, "W1", w) == (
        f"lead W1 busy: last status NEEDS_DECISION; report {p}; worktree {tmp_path}/a; plan .superlite/plan.md")


def test_stopped_lead_keeps_its_spawn_plan(tmp_path):
    w = lead(tmp_path, "a")
    (Path(w["lead_sd"]) / "plan.md").write_text(PLAN.format("later"), encoding="utf-8")
    assert status.lead_line(main_run(tmp_path, {"W1": w}), "W1", w).endswith("; plan docs/plans/a.md")


def test_report_of_another_worker_is_not_shown(tmp_path):
    w = lead(tmp_path, "a")
    sd = main_run(tmp_path, {"W1": w})
    p = report(sd, "W9", "lead-a")
    assert status.last_report(sd, "W1", w) == ("none", None)
    assert "last status none; report none;" in status.lead_line(sd, "W1", w)
    assert status.last_report(sd, "W9", w) == ("DONE", p)


@pytest.mark.parametrize("text", ["{bad", "[]", '{"id": "W1"}', '{"id": "W1", "status": 5}'])
def test_broken_report_is_none(tmp_path, text):
    w = lead(tmp_path, "a")
    sd = main_run(tmp_path, {"W1": w})
    report(sd, "W1", "lead-a").write_text(text, encoding="utf-8")
    assert status.last_report(sd, "W1", w) == ("none", None)


def test_report_in_the_spawning_run(tmp_path):
    other = tmp_path / "other" / ".superlite"
    other.mkdir(parents=True)
    w = lead(tmp_path, "a", state_dir=str(other))
    sd = main_run(tmp_path, {"W1": w})
    assert status.last_report(sd, "W1", w) == ("DONE", report(other, "W1", "lead-a"))


def test_dropped_and_dead_leads(tmp_path):
    w = lead(tmp_path, "a", last_task=..., dropped="lead-a", dropped_sent=5)
    sd = main_run(tmp_path, {"W1": w})
    assert f"lead W1 stopped: last status none{UNCOLLECTED}; report none; " in status.lead_line(sd, "W1", w)
    assert UNCOLLECTED not in status.lead_line(sd, "W1", {**w, "dropped_sent": 4})
    assert status.lead_line(sd, "W1", {**w, "dead": True}).startswith("lead W1 dead: ")


def test_gone_worktree_names_the_spawn_plan(tmp_path):
    w = lead(tmp_path, "a")
    sd = main_run(tmp_path, {"W1": w})
    p = report(sd, "W1", "lead-a")
    shutil.rmtree(tmp_path / "a")
    assert status.lead_line(sd, "W1", w) == (
        f"lead W1 stopped: last status DONE; report {p}; worktree {tmp_path}/a; plan docs/plans/a.md (gone)")


def test_brief_form_folder_is_no_plan(tmp_path):
    w = lead(tmp_path, "a")
    w["plan"] = w["worktree"]
    sd = main_run(tmp_path, {"W1": w})
    assert status.lead_line(sd, "W1", w).endswith("; plan none found")


def test_plan_outside_the_worktree_is_absolute(tmp_path):
    p = tmp_path / "elsewhere.md"
    p.write_text(PLAN.format("x"), encoding="utf-8")
    w = lead(tmp_path, "a", plan=str(p))
    assert status.lead_line(main_run(tmp_path, {"W1": w}), "W1", w).endswith(f"; plan {p}")


def test_live_leads_first_then_newest_stopped(tmp_path):
    ws = {"W1": lead(tmp_path, "a", spawned=10), "W2": lead(tmp_path, "b", spawned=30), "W3": lead(tmp_path, "c", state="ready"),
          "W4": lead(tmp_path, "d", state="blocked", spawned=20), "W5": lead(tmp_path, "e", state="busy"), "W6": lead(tmp_path, "f", spawned="x")}
    lines = status.lead_lines(tmp_path, {"workers": ws})
    assert [x.split()[1] for x in lines] == ["W3", "W5", "W2", "W4", "W1", "W6"]


def test_only_plan_leads(tmp_path):
    batch = lead(tmp_path, "a", plan=...)
    other = {"role": "implementer", "state": "busy", "plan": "x"}
    sd = main_run(tmp_path, {"W1": batch, "W2": other})
    assert status.lead_lines(sd, {"workers": {"W1": batch, "W2": other}}) == []
    assert status.lead_lines(sd, {}) == []
    lines = status.overview(sd, None)
    assert "plan: none found (pass --plan <plan.md>)" in lines and "budget: no plan" in lines


def test_lead_lines_beside_a_backlog_and_an_own_plan(tmp_path):
    sd, pa, pb = two(tmp_path)
    plan = tmp_path / "main" / "own.md"
    plan.write_text(PLAN.format("own"), encoding="utf-8")
    lines = status.overview(sd, plan)
    assert f"plan: {plan}: 1 tasks" in lines and any(x.startswith("budget:") for x in lines)
    assert lines[-2:] == expected(tmp_path, pa, pb)
    (sd / "backlog.json").write_text(json.dumps({"repo": "o/r", "batches": [{"id": "B1", "state": "running"}]}), encoding="utf-8")
    lines = status.overview(sd, None)
    assert any(x.startswith("backlog: 1 batches") for x in lines) and lines[-2:] == expected(tmp_path, pa, pb)


def test_lead_line_never_raises(tmp_path, monkeypatch):
    w = lead(tmp_path, "a")

    def boom(*a):
        raise RuntimeError("x")
    monkeypatch.setattr(status, "last_report", boom)
    assert status.lead_line(main_run(tmp_path, {"W1": w}), "W1", w) == "lead W1 stopped: unreadable (RuntimeError)"


def test_docs_name_the_lead_line():
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    assert "`lead Wn <state>: last status <status>; report <json>; worktree <path>; plan <path>`" in text and "(#1425)" in text
```
**Steps:** 1 write the test file, 2 run it: FAIL (the new functions are missing), 3 implement in status.py and append the docs line, 4 run it with the existing status tests named in the Global constraints: PASS, 5 `uv run ty check`: no diagnostics in status.py
**Notes:** existing helpers: `fleet_io.report_dir(sd, w) -> Path` (the report folder of a worker's own run), `fleet._is_dropped(w) -> bool`, `_has_tasks(plan: Path) -> bool` and `lead_plan(w) -> Path | None` in status.py. Import fleet, fleet_io lazily inside the functions (fleet imports status). Call `lead_plan` only while the record's `lead_sd` is a folder: without that check it reads the current directory. A `last_status` that is no string counts as none. `...` in the test's `lead(...)` drops that key. The docs/tools.md line, appended as the file's last line: "`sl status` and the run state after a compaction end with one `lead Wn <state>: last status <status>; report <json>; worktree <path>; plan <path>` line per running or stopped plan lead (`fleet spawn --role lead --plan P`; a batch lead is listed by `sl backlog status`), live leads first, then the newest (`status.lead_lines`); `report` is the lead's last collected report (`none` without one of its own), the plan is relative to the worktree when it lies in it and ends ` (gone)` when its file is missing, and ` (its last turn was not collected)` follows the status of a lead stopped before its report was collected; a main that has no plan and no backlog.json and runs plan leads prints no `plan: none found`, `budget: no plan` or after-a-crash line (#1425)." Update the module docstring's line list and its library paragraph the same way, in at most three lines.

## Review Focus

App type: CLI script over state files. Categories: file (missing, corrupt, foreign json), state (stopped, dead, dropped, live). Risks: a report of another lead under the same label, a removed worktree, a compaction that reads the state in under 5 seconds.
**Probe entry:** none (reads run folders; covered by unit tests).

## Self-review

Coverage: spec 1-3 map to T1. No placeholders. One task, no edges.
