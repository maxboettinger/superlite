"""Telemetry run records, ledgers, run ends, export and the kind contract."""
from __future__ import annotations

import argparse
import json
import os
import pytest
import re
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from helpers import make_plan, pt, SCRIPTS

from superlite.backlog import state as backlog_state
from superlite.core import telemetry
from superlite.core.stores import fleet as stores_fleet
from superlite.feedback import cli as feedback
from superlite.orchestrator import orchestrator
from superlite.reporting import report, telemetry_export
from superlite.workflow import run_tests
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


# --- telemetry_export_933 -------------------------------------------------------------------------------------------
# `sl telemetry export` (#933): the backfill rebuilds contract lines from the existing ledgers.

SCRIPTS_EXPORT = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
SINCE = date(2026, 11, 1)


def home() -> Path:
    return Path(os.environ["SUPERLITE_HOME"])


def jl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in rows), encoding="utf-8")


def rebuild(root, since=SINCE):
    lines = telemetry_export.rebuild(since, [root], home())
    for line in lines:
        assert telemetry.validate(line) == []
        assert line["backfill"] is True
    return lines


def of(lines, kind):
    return [x for x in lines if x["kind"] == kind]


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "proj"
    (r / ".superlite" / "runs").mkdir(parents=True)
    return r


def archive(root, name="20261102-101500-b1", **manifest):
    d = root / ".superlite" / "runs" / name
    d.mkdir(parents=True)
    jl(d / "run.json", [])
    (d / "run.json").write_text(json.dumps({"id": name, "batch": "B1", "branch": "feat/x", "plan": "/w/plans/p.md",
                                            "ended": "2026-11-02T11:00:00", **manifest}), encoding="utf-8")
    return d


def test_kind_agent_stop_export_history(root):
    jl(home() / "history.jsonl", [
        {"v": 1, "date": "2026-11-02", "run": "r1", "task": "T1", "model": "sonnet", "duration_s": 12.5,
         "tokens": {"in": 1, "out": 2, "cache_read": 3, "cache_write": 4}, "cost_usd": 0.25, "tool_calls": 7},
        {"v": 1, "date": "2026-10-01", "run": "r0", "task": "T9"},
    ])
    (line,) = of(rebuild(root), "agent_stop")
    assert line["t"] == "2026-11-02T00:00:00.000Z" and line["run"] == "r1"
    assert (line["task"], line["model"], line["duration_s"], line["cost_usd"], line["tool_calls"]) == ("T1", "sonnet", 12.5, 0.25, 7)
    assert line["tokens"] == {"in": 1, "out": 2, "cache_read": 3, "cache_write": 4}
    assert line["account"] is None and line["status"] is None


def test_kind_run_start_export_archive(root):
    d = archive(root)
    jl(d / "lint-log.jsonl", [{"time": "2026-11-02T10:15:00", "stable": 3}, {"time": "2026-11-02T10:20:00", "stable": 5}])
    (d / "build-report.json").write_text(json.dumps({"tasks": [{}] * 5}), encoding="utf-8")
    (line,) = of(rebuild(root), "run_start")
    assert line["run"] == "20261102-101500-b1" and line["plan"] == "p.md" and line["branch"] == "feat/x"
    assert line["tasks"] == 5 and line["mode"] == "backlog"
    assert line["t"] == datetime.fromisoformat("2026-11-02T10:15:00").astimezone().astimezone(
        __import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def test_kind_run_end_export_archive(root):
    d = archive(root)
    jl(d / "lint-log.jsonl", [{"time": "2026-11-02T10:15:00", "stable": 2}])
    (d / "build-report.json").write_text(json.dumps({
        "headline": {"wall_min": {"projected": 10, "actual": 2.5}, "cost_usd_agents": {"actual": 1.5},
                     "agents": {"actual": 4}},
        "critical_path": {"projected_min": 7},
        "quality": {"tests": {"passed": 9, "failed": 1}, "first_time_pass": 2, "rework_dispatches": 1},
        "tasks": [{}, {}]}), encoding="utf-8")
    (line,) = of(rebuild(root), "run_end")
    assert line["run"] == "20261102-101500-b1" and line["outcome"] == "done"
    assert (line["wall_s"], line["cost_usd"], line["tasks"], line["agents"]) == (150, 1.5, 2, 4)
    assert (line["tests_passed"], line["tests_failed"], line["first_time_pass"], line["fix_rounds"]) == (9, 1, 2, 1)
    assert (line["projected_min"], line["critical_path_min"], line["questions"]) == (10, 7, None)


def test_run_id_from_manifest(root):
    d = archive(root, run_id="20261102T101500Z-abc123")
    (d / "build-report.json").write_text("{}", encoding="utf-8")
    assert {x["run"] for x in rebuild(root) if x["kind"].startswith("run_")} == {"20261102T101500Z-abc123"}


def test_kind_dispatch_export_metrics(root):
    d = archive(root)
    ms = int(datetime(2026, 11, 2, 10, 30).timestamp() * 1000)
    jl(d / "metrics.jsonl", [
        {"ev": "launch", "t": ms, "agent_id": "a1", "type": "superlite:implementer", "model": "sonnet",
         "desc": "T4 secret words"},
        {"ev": "stop", "t": ms + 5, "agent_id": "a1", "type": "x", "last": "secret"},
    ])
    (line,) = of(rebuild(root), "dispatch")
    assert (line["agent_type"], line["model"], line["task"], line["run"]) == ("superlite:implementer", "sonnet", "T4", d.name)
    assert "secret" not in json.dumps(line) and line["label"] is None


def test_kind_tests_export_summary(root):
    d = archive(root)
    p = d / "test-summary-T2.json"
    p.write_text(json.dumps({"passed": 3, "failed": 1, "skipped": 2, "seconds": 1.5, "mode": "fast", "task": "T2",
                             "failures": ["a::b: boom"], "started": 1793613600}), encoding="utf-8")
    (line,) = of(rebuild(root), "tests")
    assert (line["mode"], line["passed"], line["failed"], line["skipped"], line["seconds"], line["task"]) == ("fast", 3, 1, 2, 1.5, "T2")
    assert "boom" not in json.dumps(line)


def test_kind_batch_export_costs(root):
    jl(root / ".superlite" / "batch-costs.jsonl", [
        {"v": 1, "row": "batch", "t": "2026-11-03T08:00:00Z", "batch": "B7", "end": "shipped", "pr": 12,
         "lead": {"model": "opus"}},
        {"v": 1, "row": "batch", "t": "2026-10-03T08:00:00Z", "batch": "B6", "end": "parked"},
    ])
    (line,) = of(rebuild(root), "batch")
    assert (line["t"], line["batch"], line["state"], line["lead_model"], line["pr"]) == (
        "2026-11-03T08:00:00.000Z", "B7", "shipped", "opus", 12)


def test_kind_feedback_export(root):
    jl(home() / "feedback.jsonl", [
        {"v": 1, "id": "x", "date": "2026-11-04T09:00:00Z", "kind": "bug", "text": "private words", "reason": "private"},
        {"v": 1, "id": "y", "date": "2026-09-04T09:00:00Z", "kind": "idea", "text": "old"},
    ])
    (line,) = of(rebuild(root), "feedback")
    assert line["t"] == "2026-11-04T09:00:00.000Z" and line["fkind"] == "bug" and line["reason"] is None
    assert "private" not in json.dumps(line)


def test_export_since_filters(root):
    jl(home() / "history.jsonl", [{"date": "2026-10-31", "task": "T1"}, {"date": "2026-11-01", "task": "T2"}])
    assert [x["task"] for x in rebuild(root)] == ["T2"]
    assert rebuild(root, date(2026, 11, 2)) == []


def test_export_sorted_by_t(root):
    jl(home() / "history.jsonl", [{"date": "2026-11-05", "task": "T1"}])
    jl(root / ".superlite" / "batch-costs.jsonl", [{"t": "2026-11-03T08:00:00Z", "batch": "B", "end": "done"}])
    ts = [x["t"] for x in rebuild(root)]
    assert ts == sorted(ts) and len(ts) == 2


def test_export_skips_bad_lines(root):
    jl(home() / "history.jsonl", ["not json", "[1]", {"date": "garbage"}, {"date": "2026-11-02", "task": "T1"}])
    jl(root / ".superlite" / "batch-costs.jsonl", ["{oops"])
    assert [x["task"] for x in rebuild(root)] == ["T1"]


def test_export_prints_lines(root, capsys):
    jl(home() / "history.jsonl", [{"date": "2026-11-02", "task": "T1"}])
    ns = telemetry_export.argparse.Namespace(since="2026-11-01", root=[str(root)], out=None)
    assert telemetry_export.main(ns) == 0
    (out,) = capsys.readouterr().out.splitlines()
    assert json.loads(out)["task"] == "T1"
    assert not (home() / "events.jsonl").exists()


def test_export_out_replaces_file(root, tmp_path):
    jl(home() / "history.jsonl", [{"date": "2026-11-02", "task": "T1"}])
    out = tmp_path / "o.jsonl"
    out.write_text("old\n", encoding="utf-8")
    ns = telemetry_export.argparse.Namespace(since="2026-11-01", root=[str(root)], out=str(out))
    assert telemetry_export.main(ns) == 0
    assert [json.loads(x)["task"] for x in out.read_text(encoding="utf-8").splitlines()] == ["T1"]


def test_export_bad_date_exit_2(root, capsys):
    with pytest.raises(SystemExit) as e:
        telemetry.main(["export", "--since", "2026-13-40", "--root", str(root)])
    assert e.value.code == 2
    ns = telemetry_export.argparse.Namespace(since="nope", root=[str(root)], out=None)
    assert telemetry_export.main(ns) == 2


def test_export_repo_root_from_root(root):
    d = archive(root)
    ms = int(datetime(2026, 11, 2, 10, 30).timestamp() * 1000)
    jl(d / "metrics.jsonl", [{"ev": "launch", "t": ms, "type": "x", "model": "m", "desc": "T4"}])
    (d / "test-summary-T2.json").write_text(json.dumps({"passed": 1, "started": 1793613600}), encoding="utf-8")
    jl(root / ".superlite" / "batch-costs.jsonl", [{"t": "2026-11-03T08:00:00Z", "batch": "B", "end": "done"}])
    lines = rebuild(root)
    assert {x["kind"] for x in lines} >= {"run_start", "run_end", "dispatch", "tests", "batch"}
    assert {x["repo_root"] for x in lines} == {str(root)}


def test_dispatch_task_anchored_like_live_writer(root):
    d = archive(root)
    ms = int(datetime(2026, 11, 2, 10, 30).timestamp() * 1000)
    jl(d / "metrics.jsonl", [
        {"ev": "launch", "t": ms, "type": "x", "model": "m", "desc": "fix T4 later"},
        {"ev": "launch", "t": ms + 1, "type": "x", "model": "m", "desc": "ABCD12 thing"},
        {"ev": "launch", "t": ms + 2, "type": "x", "model": "m", "desc": "  FOO7a work"},
    ])
    tasks = [x["task"] for x in of(rebuild(root), "dispatch")]
    assert tasks == [None, None, "FOO7a"]


def test_rebuild_annotation_list_of_dict():
    assert telemetry_export.rebuild.__annotations__["return"] in (list[dict], "list[dict]", list[dict[str, Any]], "list[dict[str, Any]]")


# --- telemetry_export_935 -------------------------------------------------------------------------------------------
# `sl telemetry export`: exported run lines carry mode, orchestrator and fleet from run.json (#935).

def archive_export(root, **manifest):
    d = root / ".superlite" / "runs" / "20261102-101500-b1"
    d.mkdir(parents=True)
    (d / "run.json").write_text(json.dumps({"id": d.name, "branch": "feat/x", "plan": "/w/plans/p.md",
                                            "ended": "2026-11-02T11:00:00", **manifest}), encoding="utf-8")
    (d / "lint-log.jsonl").write_text(json.dumps({"time": "2026-11-02T10:15:00", "stable": 2}) + "\n", encoding="utf-8")
    return d


def run_lines(root):
    lines = telemetry_export.rebuild(date(2026, 11, 1), [root], Path(os.environ["SUPERLITE_HOME"]))
    out = {x["kind"]: x for x in lines if x["kind"] in ("run_start", "run_end")}
    for x in out.values():
        assert telemetry.validate(x) == [] and x["backfill"] is True
    return out["run_start"], out["run_end"]


def test_kind_run_end_export_carries_run_tags(root):
    archive_export(root, batch=None, mode="feature", orchestrator="ai", fleet=True)
    for line in run_lines(root):
        assert (line["mode"], line["orchestrator"], line["fleet"]) == ("feature", "ai", True)


def test_kind_run_end_export_old_lead_archive_is_backlog(root):
    archive_export(root, batch="B7")
    for line in run_lines(root):
        assert (line["mode"], line["orchestrator"], line["fleet"]) == ("backlog", None, None)


def test_kind_run_end_export_old_archive_nulls(root):
    archive_export(root, batch=None)
    for line in run_lines(root):
        assert (line["mode"], line["orchestrator"], line["fleet"]) == (None, None, None)


def test_kind_run_end_export_bad_values_dropped(root):
    archive_export(root, batch=None, mode=7, orchestrator="robot", fleet="on")
    for line in run_lines(root):
        assert (line["mode"], line["orchestrator"], line["fleet"]) == (None, None, None)


# --- telemetry_ledgers_933 ------------------------------------------------------------------------------------------
# Telemetry lines from the test, batch and feedback ledgers (#933).

def rt(cwd, home, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SUPERLITE_FLEET_", "SUPERLITE_STATE_DIR"))}
    env.update(SUPERLITE_HOME=str(home), PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *map(str, args)], cwd=cwd,
                          capture_output=True, text=True, env=env, timeout=120)


def kind(name):
    return [e for e in telemetry.read_events() if e["kind"] == name]


def test_kind_tests_fast_run(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    (tmp_path / "test_a.py").write_text("def test_a():\n    assert True\n\n\ndef test_b():\n    assert True\n")
    cp = rt(tmp_path, home, "--fast", "test_a.py", "--task", "T2")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    (line,) = kind("tests")
    assert telemetry.validate(line) == []
    assert (line["mode"], line["passed"], line["failed"], line["task"]) == ("fast", 2, 0, "T2")
    assert line["seconds"] > 0


def test_tests_stamp_hit_no_line(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    base = {"commit": "c" * 40, "tree": "t" * 40, "platforms": ["ios"], "changed": [], "tests": 3}
    monkeypatch.setattr(run_tests.suite_stamp, "green_base", lambda *a, **k: base)
    monkeypatch.setattr(run_tests, "STAMP", None)
    sd = tmp_path / ".superlite"
    sd.mkdir()
    a = argparse.Namespace(summary=str(sd / "test-summary.json"), log=str(sd / "incidents.jsonl"),
                           ledger=str(sd / "progress.md"), task=None, publish=None, run_id=None)
    assert run_tests.stamp_hit(a, {"command": "maxapp test"}, "full") == 0
    assert kind("tests") == []


def _backlog(tmp_path, state="running"):
    p = tmp_path / "proj" / ".superlite" / "backlog.json"
    p.parent.mkdir(parents=True)
    d = backlog_state.default()
    d["batches"] = [{"id": "B1", "state": state, "lead_model": "opus"}]
    p.write_text(json.dumps(d))
    return p


def test_kind_batch_state_change(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    p = _backlog(tmp_path)
    backlog_state.update(p, lambda d: backlog_state.batch(d, "B1").update({"state": "shipped", "pr": 12}))
    (line,) = kind("batch")
    assert telemetry.validate(line) == []
    assert (line["batch"], line["state"], line["pr"]) == ("B1", "shipped", 12)
    backlog_state.update(p, lambda d: backlog_state.batch(d, "B1").update({"state": "shipped"}))
    assert len(kind("batch")) == 1


def test_kind_run_end_shipped_from_batch(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    p = _backlog(tmp_path)
    key = telemetry.batch_key(tmp_path / "proj", "B1")
    assert telemetry.defer_run_end(key, {"wall_s": 5})
    backlog_state.update(p, lambda d: backlog_state.batch(d, "B1").update({"state": "shipped", "pr": 12}))
    (line,) = kind("run_end")
    assert telemetry.validate(line) == []
    assert line["outcome"] == "shipped"


def test_kind_run_end_done_from_no_change_batch(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    p = _backlog(tmp_path)
    key = telemetry.batch_key(tmp_path / "proj", "B1")
    assert telemetry.defer_run_end(key, {"wall_s": 5})
    backlog_state.update(p, lambda d: backlog_state.batch(d, "B1").update({"state": "shipped", "no_change": "nothing to do"}))
    (line,) = kind("run_end")
    assert telemetry.validate(line) == []
    assert line["outcome"] == "done"


def test_kind_batch_real_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    p = _backlog(tmp_path)
    key = telemetry.batch_key(tmp_path / "proj", "B1")
    assert telemetry.defer_run_end(key, {"wall_s": 5})
    backlog_state.update(p, lambda d: backlog_state.batch(d, "B1").update(
        {"state": "parked", "reason": "ci red", "leads": [{"id": "x", "phase": "build", "model": "sonnet"}]}))
    (line,) = kind("batch")
    assert telemetry.validate(line) == []
    assert (line["lead_model"], line["reason"]) == ("sonnet", None)
    (end,) = kind("run_end")
    assert (end["outcome"], end["reason"]) == ("parked", None)


def test_kind_batch_prose_reason_not_logged(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    p = _backlog(tmp_path)
    key = telemetry.batch_key(tmp_path / "proj", "B1")
    assert telemetry.defer_run_end(key, {"wall_s": 5})
    backlog_state.update(p, lambda d: backlog_state.batch(d, "B1").update(
        {"state": "parked", "reason": "prose-park-words-xyz"}))
    assert kind("batch") and kind("run_end")
    assert "prose-park-words-xyz" not in (home / "events.jsonl").read_text()


def test_kind_feedback_add(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    a = argparse.Namespace(file=None, text="secret-words-xyz", kind="bug", plan=None)
    assert feedback.cmd_add(a) == 0
    (line,) = kind("feedback")
    assert telemetry.validate(line) == []
    assert (line["fkind"], line["reason"]) == ("bug", None)
    assert "secret-words-xyz" not in (home / "events.jsonl").read_text()


def test_kind_feedback_auto(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    assert feedback.add_auto("block-unsafe-kill", "pattern-kill", "pkill foo", "1.0")
    (line,) = kind("feedback")
    assert telemetry.validate(line) == []
    assert (line["fkind"], line["reason"]) == ("auto", "pattern-kill")


def test_run_tests_summary_unchanged(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (tmp_path / "test_a.py").write_text("def test_a():\n    assert True\n")
    cp = rt(tmp_path, home, "--fast", "test_a.py")
    assert cp.stdout.split()[:3] == ["1", "0", "0"] and len(cp.stdout.split()) == 4


def test_tests_emit_failure_keeps_exit(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(run_tests, "STAMP", None)
    for name in ("write_summary", "publish_summary", "add_incidents", "resolve_passed"):
        monkeypatch.setattr(run_tests, name, lambda *a, **k: None)
    monkeypatch.setattr(run_tests.ct, "append_ledger", lambda *a, **k: None)
    a = argparse.Namespace(summary=None, log=None, ledger=None, task=None, publish=None, run_id=None)
    counts = {"passed": 1, "failed": 0, "skipped": 0, "skipped_tests": []}
    assert run_tests.finish_run(a, "fast", counts, [], {}, 1.0, 0) == 0


# --- telemetry_run_end_933 ------------------------------------------------------------------------------------------
# orchestrator: the `orchestrator` and `run_end` telemetry lines (#933).

RUN_ID = "20261116T130500Z-a1b2c3"


def git(cwd, *a):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True, env=env)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("SUPERLITE_TELEMETRY", raising=False)


def make_run(tmp_path, brief=None):
    root = tmp_path / "proj"
    root.mkdir()
    git(root, "init", "-q")
    (root / "f").write_text("x")
    git(root, "add", "f")
    git(root, "commit", "-qm", "c")
    plan = root / "docs" / "plans" / "p.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# plan\n")
    sd = root / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan), "run_id": RUN_ID}))
    (sd / "progress.md").write_text("p")
    if brief:
        (sd / "briefs" / "lead.md").write_text(brief)
    return root, sd, plan


FAKE = {"headline": {"wall_min": {"projected": 30.0, "actual": 12.5}, "agents": {"projected": 5, "actual": 4}},
        "cost_split": {"total_usd": 3.25}, "critical_path": {"projected_min": 20.0},
        "quality": {"tests": {"passed": 9, "failed": 1}, "first_time_pass": 2, "first_time_n": 3},
        "tasks": [{"task": "T1"}, {"task": "T2"}, {"task": "T3"}]}


@pytest.fixture
def fake_report(monkeypatch):
    monkeypatch.setattr(report, "collect", lambda plan, sd: FAKE)


def last(kind):
    ev = [e for e in telemetry.read_events() if e["kind"] == kind]
    assert ev, f"no {kind} line"
    assert telemetry.validate(ev[-1]) == []
    return ev[-1]


@pytest.mark.usefixtures("env")
def test_kind_orchestrator_set(tmp_path):
    sd = tmp_path / "sd"
    assert orchestrator.main(["set", "ai", "--by", "main", "--plan", str(sd)]) == 0
    e = last("orchestrator")
    assert (e["mode"], e["by"]) == ("ai", "main")


@pytest.mark.usefixtures("env")
def test_kind_run_end_done(tmp_path, fake_report):
    root, sd, plan = make_run(tmp_path)
    orchestrator.end(sd)
    e = last("run_end")
    assert (e["outcome"], e["run"], e["wall_s"], e["cost_usd"], e["tasks"]) == ("done", RUN_ID, 750.0, 3.25, 3)
    assert (e["agents"], e["tests_passed"], e["tests_failed"], e["first_time_pass"]) == (4, 9, 1, 2)
    assert (e["projected_min"], e["critical_path_min"]) == (30.0, 20.0)
    run = next((sd / "runs").iterdir())
    assert json.loads((run / "run.json").read_text())["run_id"] == RUN_ID


@pytest.mark.usefixtures("env")
def test_kind_run_end_stopped(tmp_path, fake_report):
    root, sd, plan = make_run(tmp_path)
    (sd / "stopped.md").write_text("stop")
    orchestrator.end(sd)
    assert last("run_end")["outcome"] == "stopped"


@pytest.mark.usefixtures("env")
def test_kind_run_end_outcome_flag(tmp_path, fake_report, capsys):
    root, sd, plan = make_run(tmp_path)
    assert orchestrator.main(["end", "--plan", str(plan), "--outcome", "failed"]) == 0
    assert last("run_end")["outcome"] == "failed"


@pytest.mark.usefixtures("env")
def test_lead_run_end_deferred(tmp_path, fake_report):
    root, sd, plan = make_run(tmp_path, brief="# Lead brief: B9 (topic)\n")
    orchestrator.end(sd)
    assert [e for e in telemetry.read_events() if e["kind"] == "run_end"] == []
    pend = tmp_path / "home" / "telemetry" / "pending" / f"{telemetry.batch_key(root, 'B9')}.json"
    assert pend.is_file()
    assert json.loads(pend.read_text())["run"] == RUN_ID


@pytest.mark.usefixtures("env")
def test_run_end_missing_report_nulls(tmp_path, monkeypatch):
    def boom(plan, sd):
        raise OSError("no report")
    monkeypatch.setattr(report, "collect", boom)
    root, sd, plan = make_run(tmp_path)
    orchestrator.end(sd)
    e = last("run_end")
    assert e["outcome"] == "done"
    for k in ("wall_s", "cost_usd", "tasks", "agents", "tests_passed", "tests_failed", "first_time_pass"):
        assert e[k] is None


@pytest.mark.usefixtures("env")
def test_end_output_unchanged(tmp_path, fake_report, capsys):
    root, sd, plan = make_run(tmp_path)
    assert orchestrator.main(["end", "--plan", str(plan)]) == 0
    out = capsys.readouterr()
    assert out.out.startswith("orchestrator: run ended; ") and " files moved to " in out.out
    assert out.out.count("\n") == 1


@pytest.mark.usefixtures("env")
def test_run_end_grade_fields(tmp_path, fake_report):
    root, sd, plan = make_run(tmp_path)
    reports = sd / "fleet" / "reports"
    reports.mkdir(parents=True)
    for name, label, role, status in (("a", "T1", "implementer", "DONE"), ("b", "F-T1-1", "fixer", "DONE"),
                                      ("c", "FR1", "final-reviewer", "NEEDS_FIXES"), ("d", "FR2", "final-reviewer", "APPROVED")):
        (reports / f"{name}.json").write_text(json.dumps({"label": label, "role": role, "status": status}))
    orchestrator.end(sd)
    e = last("run_end")
    assert (e["fix_rounds"], e["final_verdict"], e["ci_red"], e["questions"]) == (1, "APPROVED", 0, 0)


# --- telemetry_run_end_935 ------------------------------------------------------------------------------------------
# run_end carries mode, orchestrator and fleet from the source run_start uses (#935).

FAKE_RUN_END = {"headline": {"wall_min": {"projected": 30.0, "actual": 12.5}, "agents": {"projected": 5, "actual": 4}},
        "cost_split": {"total_usd": 3.25}, "critical_path": {"projected_min": 20.0},
        "quality": {"tests": {"passed": 9, "failed": 1}, "first_time_pass": 2, "first_time_n": 3},
        "tasks": [{"task": "T1"}]}
TASKS = [{"id": f"T{i}", "time": 3, "components": 1, "loc": 100, "tests": "fast"} for i in (1, 2, 3)]


@pytest.fixture
def env_run_end(tmp_path, monkeypatch):
    for var in ("SUPERLITE_TELEMETRY", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR",
                "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_WORKER", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(report, "collect", lambda plan, sd: FAKE_RUN_END)


def git_run_end(cwd, *a):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True,
                   capture_output=True, env=env)


def mode_file(sid, word):
    d = Path(os.environ["SUPERLITE_HOME"]) / "telemetry" / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{sid}.mode").write_text(word + "\n", encoding="utf-8")


def tags(sd, orch=None, fleet=None):
    sd.mkdir(parents=True, exist_ok=True)
    if orch:
        (sd / "orchestrator.json").write_text(json.dumps({"mode": orch, "by": "main"}), encoding="utf-8")
    if fleet is not None:
        (sd / "fleet.json").write_text(json.dumps({"on": fleet}), encoding="utf-8")


def make_run_end(tmp_path, brief=None):
    root = tmp_path / "proj"
    root.mkdir()
    git_run_end(root, "init", "-q")
    (root / "f").write_text("x")
    git_run_end(root, "add", "f")
    git_run_end(root, "commit", "-qm", "c")
    plan = root / "docs" / "plans" / "p.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# plan\n")
    sd = root / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan), "run_id": RUN_ID, "run_session": "s1"}))
    (sd / "progress.md").write_text("p")
    if brief:
        (sd / "briefs" / "lead.md").write_text(brief)
    return root, sd


def ends():
    out = [e for e in telemetry.read_events() if e["kind"] == "run_end"]
    for e in out:
        assert telemetry.validate(e) == []
    return out


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    r = tmp_path / "lintrepo"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", "-b", "feat-x", str(r)], check=True, env=env)
    (r / ".superlite").mkdir()
    return r


def lint(repo, session):
    p = make_plan(repo, TASKS, header="**Detail:** contracts")
    os.environ["CLAUDE_CODE_SESSION_ID"] = session
    try:
        cp = pt("lint", "--stable", "--plan", p, cwd=repo)
    finally:
        del os.environ["CLAUDE_CODE_SESSION_ID"]
    assert cp.returncode == 0, cp.both


@pytest.mark.usefixtures("env_run_end")
def test_run_end_fields_appended():
    assert telemetry.KINDS["run_end"][-4:] == ("reason", "mode", "orchestrator", "fleet")


@pytest.mark.usefixtures("env_run_end")
def test_run_tags_examples(tmp_path, monkeypatch):
    sd = tmp_path / "a" / ".superlite"
    tags(sd, "ai", True)
    mode_file("s1", "feature")
    assert orchestrator.run_tags(sd, "s1") == {"mode": "feature", "orchestrator": "ai", "fleet": True}
    bare = tmp_path / "b" / ".superlite"
    bare.mkdir(parents=True)
    assert orchestrator.run_tags(bare) == {"mode": None, "orchestrator": None, "fleet": False}
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "lead")
    assert orchestrator.run_tags(bare)["mode"] == "backlog"


@pytest.mark.usefixtures("env_run_end")
def test_run_tags_lead_brief_wins(tmp_path):
    sd = tmp_path / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    (sd / "briefs" / "lead.md").write_text("# Lead brief: B9 (topic)\n", encoding="utf-8")
    mode_file("s1", "regular")
    assert orchestrator.run_tags(sd, "s1")["mode"] == "backlog"


@pytest.mark.usefixtures("env_run_end")
def test_run_tags_fail_open(tmp_path, monkeypatch):
    from superlite.fleet import state as fleet_state
    sd = tmp_path / ".superlite"
    tags(sd, "human", True)

    def boom(_sd):
        raise OSError("disk")
    monkeypatch.setattr(fleet_state, "is_on", boom)
    monkeypatch.setattr(stores_fleet, "is_on", boom)
    assert orchestrator.run_tags(sd) == {"mode": None, "orchestrator": "human", "fleet": None}


@pytest.mark.usefixtures("env_run_end")
def test_kind_run_end_carries_run_tags(tmp_path):
    root, sd = make_run_end(tmp_path)
    tags(sd, "ai", True)
    mode_file("s1", "feature")
    orchestrator.end(sd)
    (e,) = ends()
    assert (e["outcome"], e["mode"], e["orchestrator"], e["fleet"]) == ("done", "feature", "ai", True)


@pytest.mark.usefixtures("env_run_end")
def test_kind_run_end_tags_null_without_sources(tmp_path):
    root, sd = make_run_end(tmp_path)
    orchestrator.end(sd)
    (e,) = ends()
    assert (e["mode"], e["orchestrator"], e["fleet"]) == (None, None, False)


@pytest.mark.usefixtures("env_run_end")
def test_kind_run_end_lead_deferred_backlog(tmp_path):
    root, sd = make_run_end(tmp_path, brief="# Lead brief: B9 (topic)\n")
    tags(sd, "ai", True)
    mode_file("s1", "regular")
    orchestrator.end(sd)
    assert ends() == []
    assert telemetry.finish_deferred(telemetry.batch_key(root, "B9"), "shipped")
    (e,) = ends()
    assert (e["outcome"], e["mode"], e["orchestrator"], e["fleet"]) == ("shipped", "backlog", "ai", True)


@pytest.mark.usefixtures("env_run_end")
def test_run_json_carries_run_tags(tmp_path):
    root, sd = make_run_end(tmp_path)
    tags(sd, "human", False)
    mode_file("s1", "debug")
    orchestrator.end(sd)
    (manifest,) = (root / ".superlite" / "runs").glob("*/run.json")
    m = json.loads(manifest.read_text(encoding="utf-8"))
    assert (m["mode"], m["orchestrator"], m["fleet"]) == ("debug", "human", False)


@pytest.mark.usefixtures("env_run_end")
def test_kind_run_end_abandoned_carries_run_tags(repo):
    lint(repo, "s1")
    (repo / ".superlite" / "session").unlink()  # the first session has ended
    tags(repo / ".superlite", "ai", True)
    mode_file("s1", "debug")
    lint(repo, "s2")
    (e,) = ends()
    assert e["outcome"] == "abandoned"
    assert (e["mode"], e["orchestrator"], e["fleet"]) == ("debug", "ai", True)


@pytest.mark.usefixtures("env_run_end")
def test_kind_run_start_lead_is_backlog(repo):
    (repo / ".superlite" / "briefs").mkdir()
    (repo / ".superlite" / "briefs" / "lead.md").write_text("# Lead brief: B9 (topic)\n", encoding="utf-8")
    mode_file("s1", "regular")
    lint(repo, "s1")
    (s,) = [e for e in telemetry.read_events() if e["kind"] == "run_start"]
    assert telemetry.validate(s) == [] and s["mode"] == "backlog"


# --- telemetry_runs_933 ---------------------------------------------------------------------------------------------
# Run id, run_start and abandoned runs from `plan_tools lint --stable` (#933).

@pytest.fixture
def _env(monkeypatch, tmp_path):
    for var in ("SUPERLITE_TELEMETRY", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR",
                "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_WORKER", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("CLAUDECODE", "1")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", "-b", "feat-x", str(tmp_path)], check=True, env=env)
    (tmp_path / ".superlite").mkdir()


def lint_runs(tmp_path, session="s1", detail="**Detail:** contracts"):
    p = make_plan(tmp_path, TASKS, header=detail)
    os.environ["CLAUDE_CODE_SESSION_ID"] = session
    try:
        cp = pt("lint", "--stable", "--plan", p, cwd=tmp_path)
    finally:
        del os.environ["CLAUDE_CODE_SESSION_ID"]
    assert cp.returncode == 0, cp.both
    return json.loads((tmp_path / ".superlite" / "stable.json").read_text(encoding="utf-8"))


def kinds(kind):
    return [e for e in telemetry.read_events() if e["kind"] == kind]


@pytest.mark.usefixtures("_env")
def test_kind_run_start_first_lint(tmp_path):
    sd = tmp_path / ".superlite"
    (sd / "orchestrator.json").write_text(json.dumps({"mode": "ai", "by": "main"}), encoding="utf-8")
    (sd / "fleet.json").write_text(json.dumps({"on": True}), encoding="utf-8")
    sess = Path(os.environ["SUPERLITE_HOME"]) / "telemetry" / "sessions"
    sess.mkdir(parents=True)
    (sess / "s1.mode").write_text("feature\n", encoding="utf-8")
    stable = lint_runs(tmp_path)
    assert re.match(r"^\d{8}T\d{6}Z-[0-9a-f]{6}$", stable["run_id"]) and stable["run_session"] == "s1"
    (line,) = kinds("run_start")
    assert telemetry.validate(line) == []
    assert line["run"] == stable["run_id"] and line["session"] == "s1"
    assert (line["tasks"], line["detail"], line["branch"]) == (3, "contracts", "feat-x")
    assert (line["orchestrator"], line["fleet"], line["mode"]) == ("ai", True, "feature")
    assert line["plan"] == "plan.md"


@pytest.mark.usefixtures("_env")
def test_relint_keeps_run_id(tmp_path):
    first = lint_runs(tmp_path)
    second = lint_runs(tmp_path)
    assert second["run_id"] == first["run_id"] and second["run_session"] == "s1"
    assert len(kinds("run_start")) == 1 and kinds("run_end") == []


@pytest.mark.usefixtures("_env")
def test_kind_run_end_abandoned_on_resume(tmp_path):
    first = lint_runs(tmp_path, session="s1")
    (tmp_path / ".superlite" / "session").unlink()  # the first session has ended
    second = lint_runs(tmp_path, session="s2")
    assert second["run_id"] != first["run_id"] and second["run_session"] == "s2"
    (end,) = kinds("run_end")
    assert telemetry.validate(end) == []
    assert (end["run"], end["outcome"], end["reason"]) == (first["run_id"], "abandoned", "resumed by another session")
    starts = kinds("run_start")
    assert [s["run"] for s in starts] == [first["run_id"], second["run_id"]]


@pytest.mark.usefixtures("_env")
def test_lead_run_mode_backlog(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "lead")
    lint_runs(tmp_path)
    (line,) = kinds("run_start")
    assert line["mode"] == "backlog" and telemetry.validate(line) == []


@pytest.mark.usefixtures("_env")
def test_old_stable_json_gets_id(tmp_path):
    (tmp_path / ".superlite" / "stable.json").write_text(json.dumps({"stable": []}), encoding="utf-8")
    stable = lint_runs(tmp_path)
    assert stable["run_id"] and len(kinds("run_start")) == 1 and kinds("run_end") == []


@pytest.mark.usefixtures("_env")
def test_no_detail_is_null(tmp_path):
    lint_runs(tmp_path, detail="")
    (line,) = kinds("run_start")
    assert line["detail"] is None


@pytest.mark.usefixtures("_env")
def test_kind_run_end_abandoned_after_takeover(tmp_path):
    first = lint_runs(tmp_path, session="s1")
    os.environ["CLAUDE_CODE_SESSION_ID"] = "s2"
    try:
        cp = subprocess.run([sys.executable, str(ENTRY), "orchestrator", "takeover", "--plan", str(tmp_path / "plan.md")],
                            cwd=tmp_path, capture_output=True, text=True)
    finally:
        del os.environ["CLAUDE_CODE_SESSION_ID"]
    assert cp.returncode == 0, cp.stdout + cp.stderr
    second = lint_runs(tmp_path, session="s2")
    assert second["run_id"] != first["run_id"] and second["run_session"] == "s2"
    (end,) = kinds("run_end")
    assert (end["run"], end["outcome"]) == (first["run_id"], "abandoned")


@pytest.mark.usefixtures("_env")
def test_clear_handoff_keeps_run(tmp_path):
    first = lint_runs(tmp_path, session="s1")
    sessions = Path(os.environ["SUPERLITE_HOME"]) / "sessions"
    # what the SessionStart hook does after /clear: the folder and its binding move to the new session id
    (tmp_path / ".superlite" / "session").write_text("s2\n", encoding="utf-8")
    (sessions / "s2").write_text((sessions / "s1").read_text(encoding="utf-8"), encoding="utf-8")
    (sessions / "s1").unlink()
    second = lint_runs(tmp_path, session="s2")
    assert second["run_id"] == first["run_id"] and second["run_session"] == "s2"
    assert kinds("run_end") == [] and len(kinds("run_start")) == 1
    third = lint_runs(tmp_path, session="s2")
    assert third["run_id"] == first["run_id"] and kinds("run_end") == []
