"""`status.lead_plan`, `task_states`, `task_title_lines` and the review line (#1384)."""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
import review_gap  # noqa: E402
import status  # noqa: E402

REVIEW = "2 commits after the last final review (1a2b3c4)"
DESIGN = "# Design\n\nNo tasks here.\n"


def plan_text(*titles):
    out = "# Plan\n\n**Goal:** g\n\n```mermaid\n%% taskgraph\nflowchart TD\n```\n"
    for i, title in enumerate(titles, 1):
        out += f"\n### T{i} {title}\n**Owns:** src/{i}.py\n**Tests:** fast\n"
    return out


def write(path, text, age=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if age:
        os.utime(path, (time.time() - age, time.time() - age))
    return path


def lead(tmp_path, spawn=None, spawned=True, **extra):
    wt = tmp_path / "wt"
    sd = wt / ".superlite"
    sd.mkdir(parents=True)
    w = {"role": "lead", "state": "busy", "lead_sd": str(sd), "worktree": str(wt)}
    if spawn is not None:
        w["plan"] = str(write(tmp_path / "spawn.md", spawn))
    if spawned:
        w["spawned"] = int((time.time() - 100) * 1000)
    w.update(extra)
    return wt, sd, w


def test_lead_plan_prefers_run_plan(tmp_path):
    wt, sd, w = lead(tmp_path, spawn=plan_text("spawned"))
    own = write(sd / "plan.md", plan_text("own"))
    write(wt / "docs" / "plans" / "x.md", plan_text("later"))
    assert status.lead_plan(w) == own


def test_lead_plan_keeps_spawn_plan_with_tasks(tmp_path):
    wt, sd, w = lead(tmp_path, spawn=plan_text("spawned"))
    write(wt / "docs" / "plans" / "x.md", plan_text("later"))
    assert status.lead_plan(w) == Path(w["plan"])


def test_lead_plan_follows_plan_written_after_spawn(tmp_path):
    wt, sd, w = lead(tmp_path, spawn=DESIGN)
    write(wt / "docs" / "plans" / "w.md", plan_text("first"), age=50)
    new = write(wt / "docs" / "plans" / "x.md", plan_text("a", "b"))
    assert status.lead_plan(w) == new
    assert f"plan {new} (2 tasks)" in status.lead_progress("W4", w)


def test_lead_plan_finds_superpowers_plans(tmp_path):
    wt, sd, w = lead(tmp_path, spawn=DESIGN)
    new = write(wt / "docs" / "superpowers" / "plans" / "x.md", plan_text("a"))
    assert status.lead_plan(w) == new


def test_lead_plan_ignores_older_plans(tmp_path):
    wt, sd, w = lead(tmp_path, spawn=DESIGN)
    write(wt / "docs" / "plans" / "x.md", plan_text("a"), age=1000)
    write(wt / "docs" / "plans" / "notes.md", DESIGN)
    assert status.lead_plan(w) == Path(w["plan"])


def test_lead_plan_without_spawned_keeps_spawn_plan(tmp_path):
    wt, sd, w = lead(tmp_path, spawn=DESIGN, spawned=False)
    write(wt / "docs" / "plans" / "x.md", plan_text("a"))
    assert status.lead_plan(w) == Path(w["plan"])


def test_lead_plan_skips_progress_and_report_files(tmp_path):
    wt, sd, w = lead(tmp_path)
    for name in ("x.progress.md", "x.build-report.md", "x.review.md"):
        write(wt / "docs" / "plans" / name, plan_text("a"))
    assert status.lead_plan(w) is None


def test_task_states(tmp_path):
    (tmp_path / "progress.md").write_text("- commit T1 abc1234 first\n", encoding="utf-8")
    fleet = {"workers": {"W1": {"state": "busy", "task": "T2"}}}
    assert status.task_states(tmp_path, ["T1", "T2", "T3"], {"agents": []}, fleet) == {
        "T1": "checkpointed", "T2": "running (W1)", "T3": "open"}


def three(tmp_path):
    wt, sd, w = lead(tmp_path)
    write(sd / "plan.md", plan_text("parser", "evaluator", "cli"))
    write(sd / "progress.md", "- commit T1 abc1234 first\n")
    write(sd / "fleet.json", json.dumps({"workers": {"W1": {"state": "busy", "task": "T2"}}}))
    return wt, sd, w


def test_task_title_lines_numbers_titles(tmp_path):
    wt, sd, w = three(tmp_path)
    lines = status.task_title_lines("W4", w)
    assert "1/3 parser" in lines[0]
    assert lines == ["  1/3 parser (T1, checkpointed)", "  2/3 evaluator (T2, running (W1))", "  3/3 cli (T3, open)"]


def test_task_title_lines_empty_for_non_lead(tmp_path):
    wt, sd, w = three(tmp_path)
    assert status.task_title_lines("W2", {**w, "role": "implementer"}) == []
    assert status.task_title_lines("W2", {**w, "state": "stopped"}) == []
    (sd / "plan.md").unlink()
    assert status.task_title_lines("W4", w) == []


def test_lead_progress_names_commits_after_review(tmp_path, monkeypatch):
    wt, sd, w = three(tmp_path)
    monkeypatch.setattr(review_gap, "line", lambda d: REVIEW if Path(d) == sd else None)
    assert status.lead_progress("W4", w).endswith(f"question: none; {REVIEW}")


def test_overview_names_commits_after_review(tmp_path, monkeypatch):
    monkeypatch.setattr(review_gap, "line", lambda d: REVIEW)
    lines = status.overview(tmp_path, None)
    at = next(i for i, x in enumerate(lines) if x == REVIEW)
    assert lines[at - 1] == __import__("orchestrator").test_run_line(tmp_path)


def test_no_review_record_keeps_lines(tmp_path):
    wt, sd, w = three(tmp_path)
    assert status.lead_progress("W4", w).endswith("question: none")
    assert not any("final review" in x for x in status.overview(sd, None))
