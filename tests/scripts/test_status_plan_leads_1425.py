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
    p = report(other, "W1", "lead-a")  # written before the call: the plan's one-liner read it first
    assert status.last_report(sd, "W1", w) == ("DONE", p)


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


def test_report_label_is_last_task_before_task(tmp_path):
    w = lead(tmp_path, "a", state="busy", task="lead-b", last_task="lead-a")
    sd = main_run(tmp_path, {"W1": w})
    p = report(sd, "W1", "lead-a")
    assert status.last_report(sd, "W1", w) == ("DONE", p)


def test_stopped_lead_on_a_design_doc_shows_the_run_plan(tmp_path):
    w = lead(tmp_path, "a")
    Path(w["plan"]).write_text("# design, no tasks\n", encoding="utf-8")
    (Path(w["lead_sd"]) / "plan.md").write_text(PLAN.format("own"), encoding="utf-8")
    assert status.lead_line(main_run(tmp_path, {"W1": w}), "W1", w).endswith("; plan .superlite/plan.md")


@pytest.mark.parametrize("state", ["starting", "blocked"])
def test_unstopped_lead_shows_the_run_plan(tmp_path, state):
    w = lead(tmp_path, "a", state=state)
    (Path(w["lead_sd"]) / "plan.md").write_text(PLAN.format("own"), encoding="utf-8")
    assert status.lead_line(main_run(tmp_path, {"W1": w}), "W1", w).endswith("; plan .superlite/plan.md")


def test_missing_lead_sd_does_not_read_the_current_directory(tmp_path, monkeypatch):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    (cwd / "plan.md").write_text(PLAN.format("cwd"), encoding="utf-8")
    monkeypatch.chdir(cwd)
    w = lead(tmp_path, "a", state="busy", lead_sd=...)
    assert status.lead_line(main_run(tmp_path, {"W1": w}), "W1", w).endswith("; plan docs/plans/a.md")


def test_plan_through_a_symlinked_worktree_is_relative(tmp_path):
    w = lead(tmp_path, "a")
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "a")
    w["plan"] = str(link / "docs" / "plans" / "a.md")
    assert status.lead_line(main_run(tmp_path, {"W1": w}), "W1", w).endswith("; plan docs/plans/a.md")


def test_resumed_lead_keeps_its_state_and_worktree_falls_back(tmp_path):
    w = lead(tmp_path, "a", state="ready", dead=True, worktree=...)
    sd = main_run(tmp_path, {"W1": w})
    assert status.lead_line(sd, "W1", w).startswith(f"lead W1 ready: last status none; report none; worktree {tmp_path}/a;")
    w2 = lead(tmp_path, "b", worktree=..., lead_sd=...)
    assert "; worktree none; " in status.lead_line(sd, "W1", w2)


def test_starting_lead_is_live_and_unspawned_sort_as_zero(tmp_path):
    ws = {"W1": lead(tmp_path, "a", spawned=5), "W2": lead(tmp_path, "b", state="starting"), "W3": lead(tmp_path, "c", spawned="x"),
          "W4": lead(tmp_path, "d", spawned=0)}
    lines = status.lead_lines(tmp_path, {"workers": ws})
    assert [x.split()[1] for x in lines] == ["W2", "W1", "W3", "W4"]
