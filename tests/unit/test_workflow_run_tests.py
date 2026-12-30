"""Run tests: the run_tests runner, test command resolution, suite stamps and gates, and the test-run rewrite hook."""
from __future__ import annotations

import argparse
import errno
import hashlib
import importlib.util
import json
import os
import plistlib
import pytest
import re
import shlex
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from argparse import Namespace
from collections.abc import Callable
from hook_cmd import hook_argv
from pathlib import Path
from types import SimpleNamespace
from typing import TypeVar
from _fixtures import DISK_FREE, DISK_FREE as _DISK_FREE, FIXTURES
from helpers import ROOT as ROOT_run_tests_record_1176, SCRIPTS, make_plan as make_plan_run_tests_plan_fallback, pt
from helpers import run as run_run_tests_plan_fallback
from helpers.chain_scripts import HERE, _env, run
from helpers.destinations import FAKE, IOS, MAC, RUN_TESTS as RUN_TESTS_run_tests_destinations_598, child_env
from helpers.destinations import project as project_run_tests_destinations_598, run as run_run_tests_destinations_598
from helpers.destinations import summary as summary_run_tests_destinations_598
from helpers.hooks import BASH, HOOK, _GIT_BASH
from helpers.run_scripts import ENV as ENV_run_scripts, FIX as FIX_run_scripts, HERE as HERE_run_scripts, OVERRIDES, PLAN_FIX
from helpers.run_scripts import _env as _env_run_scripts, git as git_run_scripts, make_repo, plan_args, ready, run as run_run_scripts, write
from helpers.runner import FAST, OUT, RUNNER, RUN_TESTS as RUN_TESTS_run_tests_env_args_598
from helpers.runner import RUN_TESTS_RECORD_RUN_TESTS as RUN_TESTS_run_tests_record_1176, SCRIPT, SNAP
from helpers.runner import child_env as child_env_run_tests_env_args_598, git as git_run_tests_record_1176
from helpers.runner import project as project_run_tests_env_args_598, read as read_run_tests_env_args_598, rec, ref
from helpers.runner import run_tests_env_args_run as run_run_tests_env_args_598, setup as setup_run_tests_record_1176
from helpers.runner import summary as summary_run_tests_env_args_598
from superlite import cli
from superlite.core import machine_load, proc as _pyrun, state
from superlite.fleet import report as fleet_report
from superlite.gitops import trees
from superlite.orchestrator import predict, predict_live
from superlite.plan import next_tasks as nt
from superlite.testing import suite_time, testcmd
from superlite.workflow import commit_task, finish, pt_review as pt_review_run_tests_suite_time_1509, run_tests, run_tests as rt
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]

cli.wire()
HOST_VARS = ("CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR", "CLAUDE_PROJECT_DIR", "CLAUDE_ENV_FILE",
             "SUPERLITE_PROJECT_DIR", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_FORK_SUBAGENT", "SUPERLITE_FLEET_WORKER",
             "SUPERLITE_FLEET_AGENT", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "T3CODE_THREAD_ID", "T3CODE_CLI_PATH",
             "SUPERLITE_DISK_FLOOR_MIN_GB")
OFF = ("SUPERLITE_DISK_FLOOR_GB", "SUPERLITE_DISK_WARN_GB", "SUPERLITE_DISK_REMEASURE_S", "SUPERLITE_FORECAST_LIVE", "SUPERLITE_MACHINE_LIMIT",
       "SUPERLITE_MACHINE_FLOOR", "SUPERLITE_MCP_CHECK", "SUPERLITE_LEAD_CAP_LIVE", "SUPERLITE_IN_PROGRESS_LIVE", "SUPERLITE_AUTH_STATUS_LIVE")

@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """The tests/scripts isolation: a test home, no host session, no live machine probes."""
    for var in OFF:
        monkeypatch.setenv(var, "0")
    for var, sub in (("SUPERLITE_HOME", "_sl_home"), ("SUPERLITE_USER_TEST_CMD", "_user_test_cmd.json"),
                     ("SUPERLITE_DERIVED_DATA_HOME", "_derived_data"), ("SUPERLITE_SCRATCH_HOME", "_scratch")):
        monkeypatch.setenv(var, str(tmp_path / sub))
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "1")
    for var in HOST_VARS:
        monkeypatch.delenv(var, raising=False)

TESTS_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"  # the folder the merged tests came from: fixtures and scripts beside them


_T = TypeVar("_T")


def _marks(marks: pytest.MarkDecorator | list[pytest.MarkDecorator]) -> Callable[[_T], _T]:
    """Apply one merged source file's module-level pytestmark to each of its tests."""
    def apply(obj: _T) -> _T:
        for mark in marks if isinstance(marks, list) else [marks]:
            obj = mark(obj)
        return obj
    return apply


# ---- test_0_3_1_scripts
# 0.3.1 script fixes: F2 run_tests --background/--wait, F3 draft tasks, F5 packet source excerpts.
FIX = FIXTURES

# the real sibling tools, not the fake sl launcher
ENV = {k: v for k, v in os.environ.items() if k != "SUPERLITE_SL"}

ENV["PYTHONIOENCODING"] = "utf-8"

def project(tmp_path, *names):
    proj = tmp_path / "proj"
    proj.mkdir()
    for name in names:
        shutil.copy(FIX / "run_pytest" / f"check_{name}.py", proj / f"test_{name}.py")
    return proj

# ------------------------------------------------------------------ F2: background and wait
def test_background_returns_at_once_then_wait_reads_green(tmp_path):
    proj = project(tmp_path, "pass")
    r = run("run_tests", "--fast", "test_pass.py", "--background", cwd=proj)
    assert r.returncode == 0, r.stderr
    lines = r.stdout.strip().splitlines()
    line = lines[0]
    assert line.startswith("summary: ")
    assert lines[-1].startswith("wait: ") and not lines[-1].startswith("wait: bash ")
    assert "skills/subagent-driven-development/scripts/sl" in lines[-1].replace("\\", "/")
    assert " run_tests --wait " in lines[-1]
    assert lines[-1].endswith(line[len("summary: "):])
    w = run("run_tests", "--wait", "--timeout", "120", cwd=proj)
    assert w.returncode == 0, w.stdout + w.stderr
    assert json.loads(w.stdout)["failed"] == 0
    assert Path(line[len("summary: "):]).exists()
    published = json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert published["passed"] == 2 and published["mode"] == "fast"

def test_wait_exits_1_on_red(tmp_path):
    proj = project(tmp_path, "pass", "fail")
    # --fast skips the full-suite lock and its ps ancestor walk, which stall under load
    assert run("run_tests", "--fast", "test_pass.py", "test_fail.py", "--background", cwd=proj).returncode == 0
    w = run("run_tests", "--wait", "--timeout", "220", cwd=proj, timeout=240)
    assert w.returncode == 1, w.stdout + w.stderr
    assert json.loads(w.stdout)["failed"] == 1

def test_wait_ignores_stale_summary_and_times_out(tmp_path):
    rt = importlib.import_module("superlite.workflow.run_tests")
    proj = project(tmp_path, "pass")
    sl = proj / ".superlite"
    sl.mkdir()
    # an old green summary exists, but the latest run (marker) has not finished
    (sl / "test-summary.json").write_text(json.dumps({"passed": 9, "failed": 0, "skipped": 0}), encoding="utf-8")
    (sl / "test-summary.latest").write_text(
        json.dumps({"id": "fresh", "summary": str(sl / "test-summary-fresh.json")}), encoding="utf-8")
    t0 = time.monotonic()
    w = run("run_tests", "--wait", "--timeout", "1", cwd=proj)
    assert w.returncode == 2 and "timed out" in w.stderr
    assert time.monotonic() - t0 < 30
    # once that run writes its own summary, wait returns it
    (sl / "test-summary-fresh.json").write_text(json.dumps({"passed": 1, "failed": 2, "skipped": 0}), encoding="utf-8")
    w = run("run_tests", "--wait", "--timeout", "5", cwd=proj)
    assert w.returncode == 1 and json.loads(w.stdout)["failed"] == 2
    assert rt.pointer_path(sl / "test-summary.json").name == "test-summary.latest"

def test_wait_without_background_run_exits_2(tmp_path):
    proj = project(tmp_path, "pass")
    w = run("run_tests", "--wait", "--timeout", "1", cwd=proj)
    assert w.returncode == 2 and "no background run" in w.stderr

def test_two_background_runs_keep_separate_summaries(tmp_path):
    proj = project(tmp_path, "pass")
    a = run("run_tests", "--fast", "test_pass.py", "--background", cwd=proj)
    b = run("run_tests", "--fast", "test_pass.py", "--background", cwd=proj)
    pa, pb = (x.stdout.strip().splitlines()[0].split(": ", 1)[1] for x in (a, b))
    assert pa != pb
    ptr = json.loads((proj / ".superlite" / "test-summary.latest").read_text(encoding="utf-8"))
    assert ptr["summary"] == pb  # the pointer names the newest run
    w = run("run_tests", "--wait", "--timeout", "180", cwd=proj)
    assert w.returncode == 0
    deadline = time.monotonic() + 180
    while not Path(pa).exists() and time.monotonic() < deadline:
        time.sleep(0.5)
    for p in (pa, pb):
        assert json.loads(Path(p).read_text(encoding="utf-8"))["passed"] == 2
    ptr = json.loads((proj / ".superlite" / "test-summary.latest").read_text(encoding="utf-8"))
    assert ptr["summary"] == pb  # the older run finishing did not move the pointer

def test_publish_skips_when_a_newer_run_owns_the_pointer(tmp_path):
    rt = importlib.import_module("superlite.workflow.run_tests")
    sl = tmp_path / ".superlite"
    pub = sl / "test-summary.json"
    rt.atomic_write(rt.pointer_path(pub), json.dumps({"id": "new", "summary": "x"}))
    mine = rt.run_summary_path(pub, "old")
    rt.atomic_write(mine, json.dumps({"passed": 1, "failed": 0, "skipped": 0}))
    ns = type("A", (), {"run_id": "old", "publish": str(pub), "summary": str(mine)})
    rt.publish_summary(ns)
    assert not pub.exists()
    ns.run_id = "new"
    rt.publish_summary(ns)
    assert pub.exists()

# ------------------------------------------------------------------ F3: draft tasks
def make_plan(tmp_path, statuses, edges, body_extra=None):
    """statuses: {task id: status line text or None}."""
    out = ["# Plan", "**Goal:** test.", "", "```mermaid", "%% taskgraph", "flowchart LR"]
    out += [f"  {a} --> {b}" for a, b in edges]
    out += ["```", ""]
    for tid, st in statuses.items():
        out.append(f"### {tid} task {tid.lower()} · Complexity 3 (O-1) · Est. context 40k")
        out.append(f"**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py")
        out.append("**Est. time:** 5 min")
        if st:
            out.append(f"**Status:** {st}")
        if body_extra and tid in body_extra:
            out.append(body_extra[tid])
        out.append("")
    p = tmp_path / "plan.md"
    p.write_text("\n".join(out), encoding="utf-8")
    return p

def test_next_tasks_skips_draft_and_transitive_dependents(tmp_path):
    # T1 approved; T2 draft (no deps); T3 depends on T2; T4 depends on T3 (transitive); T5 approved, independent
    plan = make_plan(tmp_path, {"T1": None, "T2": "DRAFT", "T3": "approved", "T4": None, "T5": "Approved"},
                     [("T2", "T3"), ("T3", "T4")])
    r = run("next_tasks", "--plan", plan, "--cap", 10)
    assert r.returncode == 0, r.stderr
    assert sorted(r.stdout.split()) == ["T1", "T5"]
    r = run("next_tasks", "--plan", plan, "--committed", "T1,T5")
    assert r.stdout.split() == []

def test_dispatch_skips_draft_and_transitive_dependents(tmp_path):
    plan = make_plan(tmp_path, {"T1": None, "T2": "draft", "T3": None, "T4": None},
                     [("T2", "T3"), ("T3", "T4")])
    r = run("dispatch", "--plan", plan, "--pool", tmp_path / "pool.json", "--ledger", tmp_path / "l.md")
    assert r.returncode == 0, r.stderr
    assert [ln.split()[0] for ln in r.stdout.splitlines()] == ["T1"]

def test_draft_blocked_closure():
    nt = importlib.import_module("superlite.plan.next_tasks")
    graph = {"T1": [], "T2": [], "T3": ["T2"], "T4": ["T3", "T1"], "T5": ["T1"]}
    assert nt.draft_blocked(graph, {"T2": "draft"}) == {"T2", "T3", "T4"}
    assert nt.draft_blocked(graph, {}) == set()

def test_taskgraph_reports_status(tmp_path):
    plan = make_plan(tmp_path, {"T1": None, "T2": "Draft", "T3": "approved"}, [("T1", "T2")])
    r = run("plan_tools", "taskgraph", "--plan", plan, "--format", "full")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["status"] == {"T1": "approved", "T2": "draft", "T3": "approved"}
    r = run("plan_tools", "taskgraph", "--plan", plan)
    assert "status T2 draft" in r.stderr and "status T1" not in r.stderr

def test_lint_skips_placeholders_in_draft_only(tmp_path):
    plan = make_plan(tmp_path, {"T1": "draft", "T2": None}, [("T1", "T2")],
                     body_extra={"T1": "Do the thing: TBD"})
    r = run("plan_tools", "lint", "--plan", plan)
    assert "placeholder" not in r.stdout, r.stdout
    plan = make_plan(tmp_path, {"T1": "approved", "T2": None}, [("T1", "T2")],
                     body_extra={"T1": "Do the thing: TBD"})
    r = run("plan_tools", "lint", "--plan", plan)
    assert "placeholder" in r.stdout and r.returncode == 1

def test_lint_still_checks_graph_with_drafts(tmp_path):
    plan = make_plan(tmp_path, {"T1": "draft", "T2": "draft"}, [("T1", "T2"), ("T2", "T1")])
    r = run("plan_tools", "lint", "--plan", plan)
    assert r.returncode == 1 and "cycle" in r.stdout

def test_schedule_ignores_draft_tasks(tmp_path):
    plan = make_plan(tmp_path, {"T1": None, "T2": "draft", "T3": None}, [("T1", "T2"), ("T2", "T3")])
    r = run("plan_tools", "schedule", "--plan", plan, "--json")
    assert r.returncode == 0, r.stderr
    assert set(json.loads(r.stdout)["tasks"]) == {"T1", "T3"}

def test_stubs_ignore_draft_tasks(tmp_path):
    out = ["# Plan", "", "```mermaid", "%% taskgraph", "flowchart LR", "  T1 --> T2", "```", ""]
    for tid, st in (("T1", None), ("T2", "draft")):
        out += [f"### {tid} t · Complexity 3 (O-1) · Est. context 40k",
                f"**Owns:** src/pkg/m{tid.lower()}.py",
                f"**Produces:** src.pkg.m{tid.lower()}.f_{tid.lower()}(x: int) -> int"]
        if st:
            out.append(f"**Status:** {st}")
        out.append("")
    plan = tmp_path / "plan.md"
    plan.write_text("\n".join(out), encoding="utf-8")
    r = run("plan_tools", "stubs", "--plan", plan, "--root", tmp_path / "root")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / "root" / "src" / "pkg" / "mt1.py").exists()
    assert not (tmp_path / "root" / "src" / "pkg" / "mt2.py").exists()

# ------------------------------------------------------------------ F5: packet source excerpts
_spec = importlib.util.spec_from_file_location("pt_review_f5", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")

pt_review = importlib.util.module_from_spec(_spec)

sys.modules["pt_review_f5"] = pt_review

_spec.loader.exec_module(pt_review)

def git(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          capture_output=True, text=True, check=True)

def excerpt_project(tmp_path, files, added):
    proj = tmp_path / "proj"
    shutil.copytree(FIX / "review_basic", proj)
    pkg = proj / "src" / "minisheet"
    for i in range(files):
        (pkg / f"m{i}.py").write_text("x = 0\n", encoding="utf-8")
    git(proj, "init", "-q")
    git(proj, "add", "-A")
    git(proj, "commit", "-q", "-m", "base")
    base = git(proj, "rev-parse", "HEAD").stdout.strip()
    log = []
    for i in range(files):
        f = pkg / f"m{i}.py"
        f.write_text("x = 0\n" + "".join(f"y{j} = {j}\n" for j in range(added)), encoding="utf-8")
        log.append({"file": f"src/minisheet/m{i}.py", "line": 2, "context": f"assumed thing {i}",
                    "agent": "T1", "kind": "assumption", "confidence": "medium", "time": "10:00:00"})
    (proj / "incidents.jsonl").write_text("\n".join(json.dumps(e) for e in log) + "\n", encoding="utf-8")
    return proj, base

def make_packet(proj, base):
    out = proj / "packet.md"
    rc = pt_review.main(["packet", "--plan", str(proj / "plan.md"), "--root", str(proj),
                         "--log", str(proj / "incidents.jsonl"), "--out", str(out),
                         "--base", base, "--max-tokens", "500000"])
    assert rc == 0
    return out.read_text(encoding="utf-8")

def section(text):
    assert "## 8. Source excerpts" in text
    return text.split("## 8. Source excerpts", 1)[1]

def test_packet_excerpt_shows_changed_hunk(tmp_path):
    proj, base = excerpt_project(tmp_path, 1, 5)
    sec = section(make_packet(proj, base))
    assert "### src/minisheet/m0.py" in sec and "+y4 = 4" in sec
    assert "truncated" not in sec

def test_packet_excerpt_caps_per_file(tmp_path):
    proj, base = excerpt_project(tmp_path, 1, 300)
    sec = section(make_packet(proj, base))
    assert "(truncated: 120 of " in sec and "per-file cap" in sec
    assert sec.count("\n+y") == 120 - 5 or sec.count("\n+y") <= 120  # header lines count toward the cap
    assert "+y299" not in sec

def test_packet_excerpt_every_file_at_large_budget(tmp_path):
    proj, base = excerpt_project(tmp_path, 8, 300)
    sec = section(make_packet(proj, base))
    assert all(f"### src/minisheet/m{i}.py" in sec for i in range(8))
    assert sec.count("per-file cap") == 8 and "Left out" not in sec

def test_source_excerpts_unit_caps(tmp_path):
    proj, base = excerpt_project(tmp_path, 3, 200)
    files = [f"src/minisheet/m{i}.py" for i in range(3)]
    full = pt_review.excerpt_need(pt_review.changed_diffs(proj, base, files)[1], per_file=50)
    out = pt_review.source_excerpts(proj, base, files, per_file=50, budget=full - 200, floor=20)
    body = [ln for ln in out.splitlines() if ln.startswith(("+", "-", "@@", "diff", "index", " "))
            and not ln.startswith("- (")]
    assert len(body) <= 3 * 50
    assert all(f"### src/minisheet/m{i}.py" in out for i in range(3))
    notes = [ln for ln in out.splitlines() if ln.startswith("(truncated")]
    assert any("per-file cap" in n for n in notes), notes
    assert any("size cap" in n for n in notes), notes

# ------------------------------------------------------------------ lint: CHAIN and OPUS-TASK
def _chain_plan(tmp_path):
    """A 4-task chain beside 6 independent tasks: critical path 20 min against max(longest 5, work 50 / width 7)."""
    st = {f"T{i}": None for i in range(1, 11)}
    return make_plan(tmp_path, st, [("T1", "T2"), ("T2", "T3"), ("T3", "T4")])

def _chain_id(out):
    import re
    return re.search(r"CHAIN \[(chain-[0-9a-f]{4})\]", out).group(1)

def test_lint_chain_flags_long_sequential_path(tmp_path):
    plan = _chain_plan(tmp_path)
    r = run("plan_tools", "lint", "--plan", plan, "--stated", "--max-task-min", "10")
    assert r.returncode == 1 and "CHAIN [chain-" in r.stdout
    assert "critical path T1 -> T2 -> T3 -> T4 is 20.0 min, over 2.5x max(longest task, work / peak width) = 7.1 min" in r.stdout
    assert "Ruling: sequential [chain-" in r.stdout

def test_lint_pure_chain_is_not_flagged_by_the_new_baseline(tmp_path):
    plan = make_plan(tmp_path, {f"T{i}": None for i in range(1, 5)}, [("T1", "T2"), ("T2", "T3"), ("T3", "T4")])
    assert "CHAIN" not in run("plan_tools", "lint", "--plan", plan, "--stated", "--max-task-min", "10").stdout  # width 1: work == path

def test_lint_chain_ruling_needs_the_printed_chain_id(tmp_path):
    plan = _chain_plan(tmp_path)
    cid = _chain_id(run("plan_tools", "lint", "--plan", plan, "--stated", "--max-task-min", "10").stdout)
    text = plan.read_text(encoding="utf-8")
    for bad in ("Ruling: sequential - one shared parser", "Ruling: sequential [chain-0000] - wrong id"):  # written before lint / wrong id
        plan.write_text(text + "\n" + bad + "\n", encoding="utf-8")
        r = run("plan_tools", "lint", "--plan", plan, "--stated", "--max-task-min", "10")
        assert f"CHAIN [{cid}]" in r.stdout and "without this id was ignored" in r.stdout
    plan.write_text(text + f"\nRuling: sequential [{cid}] - one shared parser\n", encoding="utf-8")
    r = run("plan_tools", "lint", "--plan", plan, "--stated", "--max-task-min", "10")
    assert "CHAIN" not in r.stdout
    assert f"NOTE: accepted Ruling: sequential [{cid}] chain T1 -> T2 -> T3 -> T4 20.0 min vs baseline 7.1 min (costs 12.9 min): one shared parser" in r.stdout

def test_lint_chain_needs_three_tasks_and_ignores_drafts(tmp_path):
    plan = make_plan(tmp_path, {"T1": None, "T2": None}, [("T1", "T2")])
    assert "CHAIN" not in run("plan_tools", "lint", "--plan", plan, "--stated", "--max-task-min", "10").stdout
    plan = make_plan(tmp_path, {"T1": None, "T2": None, "T3": "draft"}, [("T1", "T2"), ("T2", "T3")])
    assert "CHAIN" not in run("plan_tools", "lint", "--plan", plan, "--stated", "--max-task-min", "10").stdout

def test_lint_opus_allowed_on_design_task(tmp_path):
    plan = make_plan(tmp_path, {"T1": None, "T2": None}, [("T1", "T2")], body_extra={"T1": "**Model:** opus"})
    assert "OPUS-TASK" not in run("plan_tools", "lint", "--plan", plan, "--max-task-min", "10").stdout

def test_lint_opus_refused_on_mechanical(tmp_path):
    plan = make_plan(tmp_path, {"T1": None, "T2": None}, [("T1", "T2")],
                     body_extra={"T1": "**Model:** opus\n**Kind:** mechanical"})
    r = run("plan_tools", "lint", "--plan", plan, "--max-task-min", "10")
    assert r.returncode == 1
    assert "OPUS-TASK: T1 uses Model: opus but is Kind: mechanical; a mechanical task runs on haiku or sonnet" in r.stdout

def test_lint_fable_refused(tmp_path):
    plan = make_plan(tmp_path, {"T1": None, "T2": None}, [("T1", "T2")], body_extra={"T1": "**Model:** fable"})
    r = run("plan_tools", "lint", "--plan", plan, "--max-task-min", "10")
    assert r.returncode == 1
    assert "OPUS-TASK: T1 uses Model: fable; Fable cost 4.2x Sonnet on replayed tasks and passed no more hidden tests, implementer-models 2026-12-08" in r.stdout
    plan = make_plan(tmp_path, {"T1": "draft", "T2": None}, [("T1", "T2")], body_extra={"T1": "**Model:** fable"})
    assert "OPUS-TASK" not in run("plan_tools", "lint", "--plan", plan, "--max-task-min", "10").stdout

# ------------------------------------------------------------------ lint: Kind / Model: haiku
GOOD_TEST = "Test code: def test_add(): assert add(1, 2) == 3"

def kind_plan(tmp_path, extra, status=None, focus=""):
    plan = make_plan(tmp_path, {"T1": status}, [], body_extra={"T1": extra})
    if focus:
        plan.write_text(plan.read_text(encoding="utf-8") + f"\n## Review Focus\n{focus}\n", encoding="utf-8")
    return plan

def lint(plan):
    return run("plan_tools", "lint", "--plan", plan, "--max-task-min", "10")

def test_haiku_needs_mechanical_kind(tmp_path):
    r = lint(kind_plan(tmp_path, "**Model:** haiku\n" + GOOD_TEST))
    assert r.returncode == 1 and "KIND: T1 uses Model: haiku but is not Kind: mechanical" in r.stdout
    r = lint(kind_plan(tmp_path, "**Model:** haiku\n**Kind:** mechanical\n" + GOOD_TEST))
    assert "KIND" not in r.stdout, r.stdout

def test_mechanical_rejected_for_size_tests_focus_and_missing_contract(tmp_path):
    r = lint(kind_plan(tmp_path, "**Kind:** mechanical\n**LOC owned:** 200\n**Components:** 3\n**Tests:** slow\n",
                       focus="- pkg: deep, numeric"))
    out = r.stdout
    assert r.returncode == 1 and "KIND: T1 is not mechanical:" in out
    for frag in ("LOC owned 200 > 150", "Components 3 > 2", "Tests: slow", "Review Focus has deep, numeric",
                 "no test code or contract"):
        assert frag in out, out

def test_mechanical_accepted_with_named_tests_and_expected_values(tmp_path):
    r = lint(kind_plan(tmp_path, "**Kind:** mechanical\n**LOC owned:** 40\n**Components:** 1\n"
                                 "Tests: test_add returns 3 for (1, 2)", focus="- other: encoding"))
    assert "KIND" not in r.stdout, r.stdout

def test_kind_draft_exempt_and_exposed_in_taskgraph(tmp_path):
    r = lint(kind_plan(tmp_path, "**Model:** haiku\n**Kind:** mechanical\n**LOC owned:** 999", status="draft"))
    assert "KIND" not in r.stdout
    plan = kind_plan(tmp_path, "**Kind:** mechanical\n" + GOOD_TEST)
    g = run("plan_tools", "taskgraph", "--plan", plan, "--format", "full")
    assert json.loads(g.stdout)["kind"] == {"T1": "mechanical"}
    pt = importlib.import_module("superlite.workflow.plan_tools")
    task = pt.Plan.load(str(plan)).by_id["T1"]
    assert task.explicit_features["kind"] == "mechanical"

# ------------------------------------------------------------------ D: short-name Produces resolve to owned modules
def test_contract_resolves_short_module_names_and_class_methods(tmp_path):
    pkg = tmp_path / "src" / "sitegen"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "frontmatter.py").write_text("def parse(text: str) -> tuple[dict, str]:\n    return {}, text\n", encoding="utf-8")
    (pkg / "slug.py").write_text("def slugify(text: str) -> str:\n    return text\n\n\n"
                                 "def unique_slug(text: str, taken: set[str]) -> str:\n    return text\n", encoding="utf-8")
    (pkg / "search.py").write_text("def tokenize(s: str) -> list[str]:\n    return [s]\n\n\n"
                                   "class Index:\n    def add(self, doc: dict) -> None:\n        pass\n", encoding="utf-8")
    plan = tmp_path / "plan.md"
    plan.write_text("\n".join([
        "# Plan", "",
        "### T1 sitegen frontmatter+slug",
        "**Owns:** src/sitegen/frontmatter.py, src/sitegen/slug.py, tests/sitegen/test_slug.py",
        "**Produces:** frontmatter.parse(text: str) -> tuple[dict, str] · slug.slugify(text: str) -> str · "
        "slug.unique_slug(text: str, taken: set[str]) -> str", "",
        "### T4 sitegen search",
        "**Owns:** src/sitegen/search.py, tests/sitegen/test_search.py",
        "**Produces:** search.tokenize(s: str) -> list[str] · Index.add(doc: dict) -> None", "",
        "### T9 sitegen ghost",
        "**Owns:** src/sitegen/search.py",
        "**Produces:** search.missing(x: int) -> int", ""]), encoding="utf-8")
    mismatches, checked = pt_review.check_interfaces(pt_review.parse_plan(str(plan)), tmp_path, None)
    msgs = [m.msg for m in mismatches]
    assert checked == 6
    assert len(mismatches) == 1 and mismatches[0].task == "T9" and "missing" in msgs[0], msgs
    assert not any("not found in sitegen.frontmatter" in m for m in msgs)

def test_stubs_resolve_short_module_names(tmp_path):
    pt = importlib.import_module("superlite.workflow.plan_tools")
    owned = ["src/sitegen/frontmatter.py", "src/sitegen/slug.py", "tests/sitegen/test_slug.py"]
    assert pt.resolve_module(["slug"], owned) == ("src/sitegen/slug.py", None)
    assert pt.resolve_module(["sitegen", "slug"], owned) == ("src/sitegen/slug.py", None)


# ---- test_actions_lock_1636
# #1636: .github/workflows/actions.lock pins every action of every workflow; the workflows name exact tags.
ROOT = Path(__file__).resolve().parents[2]

WORKFLOWS = ROOT / ".github" / "workflows"

LOCK = WORKFLOWS / "actions.lock"

TAG_USE = r"[\w.-]+/[\w.-]+@(?:[\w-]+/)?v\d+\.\d+\.\d+"

SAMPLE = """\
# This file is machine-generated by `gh actions-lock`.
# Do not edit by hand; run `gh actions-lock` to update.
# Docs: https://gh.io/actions-lockfile
version: 'v0.0.3'
workflows:
    '.github/workflows/a.yml':
        - 'o/a@v1.0.0'
    '.github/workflows/b.yml': []
dependencies:
    'o/a@v1.0.0':
        ref: 'v1.0.0'
        commit: 'sha1-%s'
        owner_id: 1
        repo_id: 2
        uses:
            - 'o/t@%s'
    'o/t@%s':
        ref: 'v2.0.0'
        commit: 'sha1-%s'
        owner_id: 1
        repo_id: 3
""" % ("a" * 40, "b" * 40, "b" * 40, "b" * 40)

def read_lock(text):
    workflows, deps = {}, {}
    section = key = field = None
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        body = raw.strip()
        if indent == 0:
            section = body.split(":", 1)[0]
            key = field = None
        elif indent == 4:
            name, _, rest = body.rpartition(":")
            key = name.strip("'")
            field = None
            if section == "workflows":
                workflows[key] = []
            elif section == "dependencies":
                deps[key] = {}
        elif indent == 8 and section == "workflows":
            workflows[key].append(body[2:].strip("'"))
        elif indent == 8 and section == "dependencies":
            name, _, value = body.partition(":")
            value = value.strip()
            if name == "uses":
                field = "uses"
                deps[key]["uses"] = []
            else:
                field = None
                deps[key][name] = int(value) if value.isdigit() else value.strip("'")
        elif indent == 12 and field == "uses":
            deps[key]["uses"].append(body[2:].strip("'"))
    return workflows, deps

def uses_of(path):
    found = set()
    for m in re.finditer(r"^\s*(?:-\s*)?uses:\s*(\S+)", path.read_text(encoding="utf-8"), re.M):
        if not m.group(1).startswith("./"):
            found.add(m.group(1))
    return sorted(found)

def workflow_files():
    return sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])

def reachable(workflows, deps):
    seen = set()
    todo = [r for lst in workflows.values() for r in lst]
    while todo:
        ref = todo.pop()
        if ref not in seen:
            seen.add(ref)
            todo.extend(deps.get(ref, {}).get("uses", []))
    return seen

def lock():
    return read_lock(LOCK.read_text(encoding="utf-8"))

def test_read_lock_parses_the_tool_layout():
    workflows, deps = read_lock(SAMPLE)
    assert workflows == {".github/workflows/a.yml": ["o/a@v1.0.0"], ".github/workflows/b.yml": []}
    assert deps == {
        "o/a@v1.0.0": {"ref": "v1.0.0", "commit": "sha1-" + "a" * 40, "owner_id": 1, "repo_id": 2, "uses": ["o/t@" + "b" * 40]},
        "o/t@" + "b" * 40: {"ref": "v2.0.0", "commit": "sha1-" + "b" * 40, "owner_id": 1, "repo_id": 3},
    }

def test_every_workflow_is_locked_with_its_uses():
    workflows, _ = lock()
    files = workflow_files()
    assert sorted(workflows) == [f".github/workflows/{f.name}" for f in files]
    for f in files:
        assert workflows[f".github/workflows/{f.name}"] == uses_of(f), f.name

def test_every_locked_ref_has_a_well_formed_entry():
    workflows, deps = lock()
    refs = [r for lst in workflows.values() for r in lst] + [r for e in deps.values() for r in e.get("uses", [])]
    for r in refs:
        assert r in deps, r
    for key, entry in deps.items():
        tail = key.split("@", 1)[1]
        if re.fullmatch(r"[0-9a-f]{40}", tail):
            assert entry["ref"], key
        else:
            assert entry["ref"] == tail, key
        assert re.fullmatch(r"sha1-[0-9a-f]{40}", entry["commit"]), key
        for f in ("owner_id", "repo_id"):
            assert isinstance(entry[f], int) and entry[f] > 0, (key, f)

def test_lock_has_no_unused_entry():
    workflows, deps = lock()
    assert set(deps) == reachable(workflows, deps), sorted(set(deps) ^ reachable(workflows, deps))

def test_reachable_skips_a_disconnected_cycle():
    cycle = {"o/x@v1.0.0": {"uses": ["o/y@v1.0.0"]}, "o/y@v1.0.0": {"uses": ["o/x@v1.0.0"]}}
    assert reachable({"w.yml": ["o/a@v1.0.0"]}, {"o/a@v1.0.0": {}, **cycle}) == {"o/a@v1.0.0"}
    deps = {"o/a@v1.0.0": {"uses": ["o/t@v2.0.0"]}, "o/t@v2.0.0": {}, **cycle}
    assert reachable({"w.yml": ["o/a@v1.0.0"]}, deps) == {"o/a@v1.0.0", "o/t@v2.0.0"}

def test_workflows_use_exact_tags():
    for f in workflow_files():
        for m in re.finditer(r"^\s*(?:-\s*)?uses:\s*(.+)$", f.read_text(encoding="utf-8"), re.M):
            u = m.group(1).strip()
            if not u.startswith("./"):
                assert re.fullmatch(TAG_USE, u), (f.name, u)
    assert not re.fullmatch(TAG_USE, "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1")
    assert not re.fullmatch(TAG_USE, "actions/checkout@v7")

def test_verify_workflow_checks_the_lock_read_only():
    text = (WORKFLOWS / "verify-lockfile.yml").read_text(encoding="utf-8")
    ci = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    assert re.search(r"^permissions: \{\}$", text, re.M)
    assert text.count("contents: read") == 1
    assert not re.findall(r"^\s+\w[\w-]*: (?:read|write)$", text.replace("contents: read", ""), re.M)
    assert re.search(r"^    branches: \[\"\*\*\"\]$", text, re.M)
    assert re.search(r"^  workflow_dispatch:$", text, re.M)
    assert not re.search(r"^    if: .+$", ci, re.M)
    assert not re.search(r"^    if: .+$", text, re.M)
    assert len(re.findall(r"uses: github/gh-actions-lock@verify/v", text)) == 1
    assert text.count("persist-credentials: false") == text.count("actions/checkout@")
    assert "secrets." not in text
    assert "pull_request_target" not in text
    assert re.search(r"^  pull_request:$", text, re.M)
    assert not re.search(r"^\s*paths(-ignore)?:", text, re.M)
    step = text[text.index("      - uses: github/gh-actions-lock@verify/"):]
    assert "with:" not in step and "args:" not in step
    assert "--verify-local" not in text
    assert text.index("actions/checkout@") < text.index("github/gh-actions-lock@verify/")


# ---- test_run_tests_plan_fallback
# run_tests --task without --plan finds the plan through .superlite/stable.json (GitHub #77).
RUN_TESTS = "run_tests"

def git_run_tests_plan_fallback(tmp_path, *args):
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                   check=True, capture_output=True)

def setup(tmp_path):
    """Git repo, .superlite ignored, swift test command, plan in docs/plans/p.md owning src/a.c."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.c").write_text("a", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = make_plan_run_tests_plan_fallback(tmp_path / "docs" / "plans", [{"id": "T1", "owns": "src/a.c"}], name="p.md")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    cmd = f'{sys.executable} -c "print(\'{OUT}\')"'
    (sl / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd}), encoding="utf-8")
    git_run_tests_plan_fallback(tmp_path, "init", "-q")
    git_run_tests_plan_fallback(tmp_path, "add", "-A")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "init")
    return plan

def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))

def test_task_without_plan_uses_stable_json_plan(tmp_path):
    plan = setup(tmp_path)
    (tmp_path / ".superlite" / "stable.json").write_text(json.dumps({"plan": str(plan.resolve())}), encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", "--task", "T1", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["passed"] == 2

def test_task_without_any_plan_exits_2_naming_plan_flag(tmp_path):
    setup(tmp_path)
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", "--task", "T1", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    assert "--plan" in cp.err
    assert "--plan" in summary(tmp_path)["failures"][0]

def test_lint_stable_records_absolute_plan(tmp_path):
    plan = make_plan_run_tests_plan_fallback(tmp_path, [{"id": "T1", "time": 2}])
    cp = pt("lint", "--stable", "--plan", plan, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    data = json.loads((tmp_path / ".superlite" / "stable.json").read_text(encoding="utf-8"))
    assert data["plan"] == str(plan.resolve())

def test_missing_stable_plan_falls_back_to_default_plan(tmp_path):
    setup(tmp_path)
    (tmp_path / ".superlite" / "stable.json").write_text(json.dumps({"plan": str(tmp_path / "gone.md")}), encoding="utf-8")
    make_plan_run_tests_plan_fallback(tmp_path / ".superlite", [{"id": "T1", "owns": "src/a.c"}], name="plan.md")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", "--task", "T1", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["passed"] == 2


# ---- test_isolated_review_builds_479
# #479: a fleet worker's --fast run without --task (package reviewer, fixer) builds in its own tree.
SCRIPTS_isolated_review_builds_479 = Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"

RED = "Executed 2 tests, with 1 failure (0 unexpected) in 0.1 (0.1) seconds"

FILES = ("src/a.py", "src/b.py", "src/c.py", "src/d.py")

def repo(tmp_path, out=OUT, code=0):
    for f in FILES:
        p = tmp_path / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("base", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\ncwd.txt\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    plan = make_plan_run_tests_plan_fallback(tmp_path / "docs", [{"id": "T1", "owns": "src/a.py"}, {"id": "T2", "owns": "src/b.py"},
                                         {"id": "T3", "owns": "src/c.py, src/d.py"}], name="p.md")
    sd = tmp_path / ".superlite"
    sd.mkdir()
    script = f"import os;open({str(tmp_path / 'cwd.txt')!r},'w').write(os.getcwd());print({out!r});raise SystemExit({code})"
    cmd = f"{sys.executable} -c \"{script}\""
    (sd / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd, "isolate": True}), encoding="utf-8")
    git_run_tests_plan_fallback(tmp_path, "init", "-q")
    with (tmp_path / ".git" / "info" / "exclude").open("a", encoding="utf-8") as fh:
        fh.write("_sl_home/\n")  # the test's superlite home is no project file
    git_run_tests_plan_fallback(tmp_path, "add", "-A")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "init")
    return plan

def go(tmp_path, plan, *args, **fleet):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_") and k != "SUPERLITE_STATE_DIR"}
    env.update({f"SUPERLITE_FLEET_{k}": v for k, v in fleet.items()}, PYTHONIOENCODING="utf-8")
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, "--plan", str(plan), *args], capture_output=True, cwd=tmp_path, env=env, timeout=120)
    cp.err = cp.stderr.decode("utf-8")
    return cp

def w(tmp_path, wid="W3", agent="package-reviewer"):
    return {"WORKER": wid, "AGENT": agent}

def cwd(tmp_path):
    return Path((tmp_path / "cwd.txt").read_text(encoding="utf-8")).resolve()

def rewrite(tmp_path, *files):
    for f in files:
        (tmp_path / f).write_text("new", encoding="utf-8")

def read(tmp_path, wid, f):
    return (tmp_path / ".superlite/trees" / f"worker-{wid}" / f).read_text(encoding="utf-8")

def test_worker_tree_name():
    assert rt.worker_tree_name({"SUPERLITE_FLEET_WORKER": "W3", "SUPERLITE_FLEET_AGENT": "fixer-sonnet"}) == "worker-W3"
    assert rt.worker_tree_name({"SUPERLITE_FLEET_WORKER": "W9", "SUPERLITE_FLEET_ROLE": "lead", "SUPERLITE_FLEET_AGENT": "lead"}) is None
    assert rt.worker_tree_name({}) is None
    assert rt.worker_tree_name({"SUPERLITE_FLEET_WORKER": "../x", "SUPERLITE_FLEET_AGENT": "fixer-sonnet"}) is None
    assert rt.worker_tree_name({"SUPERLITE_FLEET_WORKER": "W4", "SUPERLITE_FLEET_AGENT": "package-reviewer"}) == "worker-W4"
    assert rt.worker_tree_name({"SUPERLITE_FLEET_WORKER": "W7", "SUPERLITE_FLEET_AGENT": "superlite:implementer"}) == "worker-W7"
    assert rt.worker_tree_name({"SUPERLITE_FLEET_WORKER": "W7", "SUPERLITE_FLEET_AGENT": "superlite:implementer-haiku"}) == "worker-W7"

def test_fleet_worker_fast_run_uses_its_own_tree(tmp_path):
    plan = repo(tmp_path)
    cp = go(tmp_path, plan, "--fast", "src/b.py", **w(tmp_path))
    assert cp.returncode == 0, cp.err
    assert "run_tests: tree .superlite/trees/worker-W3 = base + all working-tree changes (--fast)" in cp.err
    assert cwd(tmp_path) == (tmp_path / ".superlite/trees/worker-W3").resolve()

def test_reviewer_tree_holds_unfinished_task_files(tmp_path):
    plan = repo(tmp_path)
    (tmp_path / ".superlite/progress.md").write_text("- commit T2 5e9dd8b464 x\n", encoding="utf-8")
    rewrite(tmp_path, "src/a.py", "src/b.py")
    cp = go(tmp_path, plan, "--fast", "src/b.py", **w(tmp_path))
    assert cp.returncode == 0, cp.err
    assert read(tmp_path, "W3", "src/a.py") == "base"
    assert read(tmp_path, "W3", "src/b.py") == "new"
    assert "; kept at base: 1 file of unfinished T1" in cp.err

def fleet_setup(tmp_path, extra=""):
    sd = tmp_path / ".superlite"
    (sd / "progress.md").write_text("- commit T1 5e9dd8b464 x\n- commit T2 5e9dd8b464 x\n- commit T3 5e9dd8b464 x\n", encoding="utf-8")
    (sd / "fleet.json").write_text(json.dumps({"workers": {
        "W3": {"state": "busy", "role": "fixer", "task": "fix-T3a"},
        "W5": {"state": "busy", "role": "fixer", "task": "fix-T3b"},
        "W6": {"state": "idle", "role": "fixer", "task": "fix-T3c"}}}), encoding="utf-8")
    (sd / "briefs").mkdir()
    (sd / "briefs/fix-T3a.md").write_text("Fix src/d.py" + extra, encoding="utf-8")
    (sd / "briefs/fix-T3b.md").write_text("Fix src/c.py and src/a.py", encoding="utf-8")
    (sd / "briefs/fix-T3c.md").write_text("Fix src/b.py", encoding="utf-8")
    rewrite(tmp_path, *FILES)

def test_busy_fixer_brief_files_kept_at_base(tmp_path):
    plan = repo(tmp_path)
    fleet_setup(tmp_path)
    assert rt.busy_held(tmp_path / ".superlite", "W3", ["src/b.py", "src/c.py", "src/d.py"]) == {"src/c.py": ["W5"]}
    cp = go(tmp_path, plan, "--fast", "src/b.py", **w(tmp_path, agent="fixer-sonnet"))
    assert cp.returncode == 0, cp.err
    assert read(tmp_path, "W3", "src/c.py") == "base"
    assert read(tmp_path, "W3", "src/d.py") == "new"
    assert read(tmp_path, "W3", "src/b.py") == "new"
    assert "of busy W5" in cp.err
    (tmp_path / ".superlite/briefs/fix-T3a.md").write_text("Fix src/d.py and src/c.py", encoding="utf-8")
    cp = go(tmp_path, plan, "--fast", "src/b.py", **w(tmp_path, agent="fixer-sonnet"))
    assert read(tmp_path, "W3", "src/c.py") == "new"

def test_two_workers_get_separate_trees(tmp_path):
    plan = repo(tmp_path)
    go(tmp_path, plan, "--fast", "src/b.py", **w(tmp_path, "W3"))
    first = cwd(tmp_path)
    go(tmp_path, plan, "--fast", "src/b.py", **w(tmp_path, "W4"))
    assert (tmp_path / ".superlite/trees/worker-W3/.git").exists()
    assert (tmp_path / ".superlite/trees/worker-W4/.git").exists()
    assert cwd(tmp_path) != first

def test_lead_and_plain_runs_stay_in_root(tmp_path):
    plan = repo(tmp_path)
    for fleet in ({"WORKER": "W9", "ROLE": "lead", "AGENT": "lead"}, {}):
        cp = go(tmp_path, plan, "--fast", "src/b.py", **fleet)
        assert cp.returncode == 0, cp.err
        assert "run_tests: tree" not in cp.err
        assert cwd(tmp_path) == tmp_path.resolve()
        assert not (tmp_path / ".superlite/trees/worker-W9").exists()

def test_task_flag_keeps_task_tree(tmp_path):
    plan = repo(tmp_path)
    cp = go(tmp_path, plan, "--fast", "src/b.py", "--task", "T2", **w(tmp_path, agent="implementer"))
    assert ".superlite/trees/T2" in cp.err
    assert ".superlite/trees/worker-W3" not in cp.err

def test_full_run_by_worker_stays_in_root(tmp_path):
    plan = repo(tmp_path)
    go(tmp_path, plan, "--full", **w(tmp_path, agent="fixer-sonnet"))
    assert cwd(tmp_path) == tmp_path.resolve()
    assert not (tmp_path / ".superlite/trees/worker-W3").exists()

def test_red_worker_run_names_held_files(tmp_path):
    plan = repo(tmp_path, out=RED, code=1)
    rewrite(tmp_path, "src/a.py")
    cp = go(tmp_path, plan, "--fast", "src/b.py", **w(tmp_path))
    assert cp.returncode == 1, cp.err
    assert "1 changed file(s) not in worker-W3's tree: src/a.py; kept at base while their task or worker is busy" in cp.err
    assert "--also" not in cp.err

def test_fleet_doc_names_worker_tree():
    text = (Path(__file__).resolve().parents[2] / "docs/fleet.md").read_text(encoding="utf-8")
    assert ".superlite/trees/worker-Wn" in text
    assert "fixers may run at once" in text
    assert "one fixer at a time per run root" in text
    assert "fleet-off (Agent) workers test in the run root" in text


# ---- test_run_scripts
# Tests for the D17 run scripts. plan_tools, incident and probe_run are replaced
# by the small fakes in fixtures/run_plan, reached through a fake `sl` launcher
# (SUPERLITE_SL), as the real tools are reached through `bash sl <tool>` (D18),
# so these tests do not depend on the scripts other tasks build.
def read_log(path):
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]

# ---------------------------------------------------------------- build_prime
def prime(tmp_path, plan=None, spec=None, sections="1,3,5", out="prime.md", *extra):
    r = run_run_scripts("build_prime", "--plan", plan or PLAN_FIX / "plan.md",
            "--spec", spec or PLAN_FIX / "spec.md", "--sections", sections,
            "--prime", "full", "--out", tmp_path / out, *extra)
    return r

def test_prime_is_byte_identical_across_runs(tmp_path):
    work = tmp_path / "work"  # all plan variants live in one folder: the prime's Root: line is the same
    work.mkdir()
    (work / "plan.md").write_bytes((PLAN_FIX / "plan.md").read_bytes())
    (work / "spec.md").write_bytes((PLAN_FIX / "spec.md").read_bytes())
    a = prime(tmp_path, work / "plan.md", work / "spec.md", out="a.md")
    b = prime(tmp_path, work / "plan.md", work / "spec.md", out="b.md")
    assert a.returncode == 0, a.stderr
    assert a.stdout == b.stdout
    assert (tmp_path / "a.md").read_bytes() == (tmp_path / "b.md").read_bytes()
    digest, size = a.stdout.split()
    data = (tmp_path / "a.md").read_bytes()
    assert digest == hashlib.sha256(data).hexdigest()
    assert int(size) == len(data)
    # CRLF input and trailing spaces change nothing
    crlf_plan = work / "plan_crlf.md"
    crlf_plan.write_bytes((PLAN_FIX / "plan.md").read_bytes().replace(b"\n", b"  \r\n"))
    crlf_spec = work / "spec_crlf.md"
    crlf_spec.write_bytes((PLAN_FIX / "spec.md").read_bytes().replace(b"\n", b"\r\n"))
    c = prime(tmp_path, plan=crlf_plan, spec=crlf_spec, out="c.md")
    assert c.stdout == a.stdout
    assert b"\r" not in data and b" \n" not in data
    assert b"2026" not in data and b"UTC" not in data  # no timestamp

def test_prime_section_order_fixed(tmp_path):
    a = prime(tmp_path, sections="5,1", out="a.md")
    b = prime(tmp_path, sections="1,5", out="b.md")
    assert a.stdout == b.stdout
    text = (tmp_path / "a.md").read_text(encoding="utf-8")
    assert text.index("## 1. Intent") < text.index("## 5. Done when")
    assert "## 3. Errors" not in text

def test_prime_nested_section_not_duplicated_and_missing_fails(tmp_path):
    r = prime(tmp_path, sections="2,2.1")
    assert r.returncode == 0
    text = (tmp_path / "prime.md").read_text(encoding="utf-8")
    assert text.count("Nested detail.") == 1
    bad = prime(tmp_path, sections="9", out="bad.md")
    assert bad.returncode == 2 and "not found" in bad.stderr
    assert not (tmp_path / "bad.md").exists()

def test_prime_enforces_size_cap(tmp_path):
    r = run_run_scripts("build_prime", "--plan", PLAN_FIX / "plan.md", "--spec", PLAN_FIX / "spec.md",
            "--sections", "1", "--out", tmp_path / "p.md", "--max-bytes", "100")
    assert r.returncode == 1 and "cap" in r.stderr
    assert not (tmp_path / "p.md").exists()

# ----------------------------------------------------------------- next_tasks
def test_next_tasks_longest_first_and_cap():
    assert ready() == ["T2", "T5", "T4", "T1"]          # 3, 2.5, 2, 1 min
    assert ready("--cap", "2") == ["T2", "T5"]
    assert ready("--cap", "2", "--running", "T2") == ["T5"]
    assert ready("--cap", "1", "--running", "T2") == []
    assert ready("--committed", "T1,T2") == ["T5", "T3", "T4"]  # T3/T4 tie: plan order
    assert ready("--committed", "T1,T2,T3,T4,T5", "--running", "T6") == []
    assert ready("--committed", "T1,T2,T3,T4,T5") == ["T6"]

def test_parse_owns_expands_braces_and_ignores_notes():
    from superlite.plan import next_tasks as nt
    info = nt.parse_plan(PLAN_FIX / "plan.md")
    assert info["T4"]["owns"] == ["pkg/d.py", "pkg/e.py", "docs/"]
    assert info["T2"]["est_time"] == 3.0 and info["T5"]["est_context"] == 25.0
    assert info["T1"]["title"] == "parser"
    assert nt.parse_owns("`a/{b,c}.py`, `tests/test_x.py`") == [
        "a/b.py", "a/c.py", "tests/test_x.py"]

# --------------------------------------------------------------------- assign
def pool(tmp_path, agents):
    p = tmp_path / "pool.json"
    p.write_text(json.dumps({"plan": str(PLAN_FIX / "plan.md"), "agents": agents}))
    return p

def assign(tmp_path, task, agents):
    r = run_run_scripts("assign", "--task", task, "--pool", pool(tmp_path, agents))
    assert r.returncode == 0, r.stderr
    return r.stdout.strip(), r.stderr

def test_assign_known_match_and_tie_takes_least_context(tmp_path):
    a1 = {"id": "a1", "tasks": ["T1"], "context_k": 30, "idle_min": 5}
    a2 = {"id": "a2", "tasks": ["T4"], "context_k": 30, "idle_min": 5}
    assert assign(tmp_path, "T3", [a1, a2])[0] == "agent=a1"   # built a dependency: +5
    # equal scores: both built a dependency
    b1 = {"id": "b1", "tasks": ["T1"], "context_k": 20}
    b2 = {"id": "b2", "tasks": ["T2"], "context_k": 20}
    assert assign(tmp_path, "T3", [b1, b2])[0] == "agent=b1"  # equal context: the first in pool order (#1949)
    # no signal at all: the least context_k wins, no relevance poll
    c1 = {"id": "c1", "tasks": ["T4"], "context_k": 30}
    c2 = {"id": "c2", "tasks": ["T5"], "context_k": 10}
    assert assign(tmp_path, "T3", [c1, c2])[0] == "agent=c2"

def test_assign_file_and_package_scores(tmp_path):
    # T6 owns src/main.py: a1 read it (+3, +1 package); a2 only shares the package (+1)
    a1 = {"id": "a1", "tasks": [], "files": ["src/main.py"]}
    a2 = {"id": "a2", "tasks": [], "files": ["src/other.py"]}
    assert assign(tmp_path, "T6", [a1, a2])[0] == "agent=a1"
    # margin below 3 is a tie: +3 file vs +1 package gives 4 vs 1 -> margin 3 wins; 1 vs 1 goes to the first (equal context)
    a3 = {"id": "a3", "tasks": [], "files": ["src/x.py"]}
    assert assign(tmp_path, "T6", [a2, a3])[0] == "agent=a2"

def test_assign_eligibility_and_busy(tmp_path):
    full = {"id": "full", "tasks": ["T1"], "context_k": 70}            # 70 + 15 > 80
    many = {"id": "many", "tasks": ["T1", "T2", "T4"], "context_k": 10}  # 3 tasks
    old = {"id": "old", "tasks": ["T1"], "context_k": 10, "idle_min": 51}
    busy = {"id": "busy", "tasks": ["T3"], "context_k": 10, "busy": True}
    out, err = assign(tmp_path, "T6", [full, many, old, busy])
    assert out == "fresh"
    for name in ("full", "many", "old"):
        assert f"evict={name}" in err
    assert "busy" not in err
    ok = {"id": "ok", "tasks": ["T3"], "context_k": 10, "idle_min": 50}
    assert assign(tmp_path, "T6", [full, ok])[0] == "agent=ok"

# ---------------------------------------------------------------- commit_task
def commit(repo, task="T1", *extra, env=None):
    return run_run_scripts("commit_task", task, "--plan", "plan.md", *extra, cwd=repo, env=env)

def commits(repo):
    return int(git_run_scripts(repo, "rev-list", "--count", "HEAD"))

def test_commit_stages_only_owns_and_records_ledger(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "def parse(text):\n    return text.split()\n")
    write(repo, "tests/test_a.py", "from src.a import parse\n\n\ndef test_p():\n    assert parse('a b')\n")
    r = commit(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    sha = r.stdout.strip()
    assert sha == git_run_scripts(repo, "rev-parse", "HEAD") and len(sha) == 40
    assert git_run_scripts(repo, "log", "-1", "--format=%s") == "T1: parser"
    assert sorted(git_run_scripts(repo, "show", "--name-only", "--format=", "HEAD").split()) == [
        "src/a.py", "tests/test_a.py"]
    ledger = (repo / ".superlite" / "progress.md").read_text(encoding="utf-8")
    assert f"commit T1 {sha[:10]} parser" in ledger
    assert git_run_scripts(repo, "status", "--porcelain", "--untracked-files=no") == ""

def test_commit_blocks_out_of_scope(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, "stray.txt", "oops\n")
    # src/b.py is another task's file: left alone, not reported
    before = commits(repo)
    r = commit(repo)
    assert r.returncode == 1
    assert "out-of-scope stray.txt" in r.stdout
    assert "src/a.py" not in r.stdout
    assert commits(repo) == before
    assert git_run_scripts(repo, "diff", "--cached", "--name-only") == ""
    log = read_log(repo / ".superlite" / "incidents.jsonl")
    assert {e["file"] for e in log} == {"stray.txt"}
    assert all(e["kind"] == "exception" and e["agent"] == "commit_task" for e in log)

def test_commit_two_tasks_mid_build_leaves_other_tasks_files(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "X = 1\n")                    # T1, finished
    write(repo, "src/b.py", "Y = 2\n")                    # T2, still mid-build
    r = commit(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git_run_scripts(repo, "show", "--name-only", "--format=", "HEAD") == "src/a.py"
    assert "src/b.py" in git_run_scripts(repo, "status", "--porcelain")
    assert not (repo / ".superlite" / "incidents.jsonl").exists()
    r = commit(repo, "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git_run_scripts(repo, "show", "--name-only", "--format=", "HEAD") == "src/b.py"
    assert git_run_scripts(repo, "status", "--porcelain", "--untracked-files=no") == ""

def test_commit_allow_other_tasks_skips_their_files(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, "src/b.py", "Y = 2\n")
    r = commit(repo, "T1", "--allow-other-tasks")
    assert r.returncode == 0, r.stdout
    assert git_run_scripts(repo, "show", "--name-only", "--format=", "HEAD") == "src/a.py"
    assert "src/b.py" in git_run_scripts(repo, "status", "--porcelain")
    write(repo, "stray.txt", "x")                          # owned by nobody still blocks
    write(repo, "src/c.py", "Z = 3\n")
    assert commit(repo, "T3", "--allow-other-tasks").returncode == 1

def test_pytest_cmd_falls_back_to_uv_when_pytest_missing(monkeypatch):
    from superlite.core import proc as _pyrun
    monkeypatch.setattr(_pyrun, "have_pytest", lambda: False)
    monkeypatch.setattr(_pyrun.shutil, "which", lambda n: "/x/uv")
    assert _pyrun.pytest_cmd() == ["/x/uv", "run", "--no-project", "--with", "pytest",
                                   "python", "-m", "pytest"]
    monkeypatch.setattr(_pyrun.shutil, "which", lambda n: None)
    with pytest.raises(_pyrun.PytestUnavailable, match="pytest is not installed"):
        _pyrun.pytest_cmd()
    monkeypatch.setattr(_pyrun, "have_pytest", lambda: True)
    assert _pyrun.pytest_cmd() == [sys.executable, "-m", "pytest"]

def test_run_tree_kills_grandchild_on_timeout(tmp_path):
    from superlite.core import proc as _pyrun
    pidfile = tmp_path / "pid"
    child = ("import subprocess,sys,time;"
             "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
             f"open(r'{pidfile}','w').write(str(p.pid));time.sleep(60)")
    with pytest.raises(subprocess.TimeoutExpired):
        _pyrun.run_tree([sys.executable, "-c", child], timeout=3, capture_output=True)
    gpid = int(pidfile.read_text())
    time.sleep(1)
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {gpid}"], capture_output=True,
                             text=True).stdout
        assert str(gpid) not in out
    else:
        with pytest.raises(OSError):
            os.kill(gpid, 0)

def test_launch_probes_passes_review_focus_categories(tmp_path, monkeypatch):
    from superlite.workflow import commit_task
    plan = tmp_path / "plan.md"
    plan.write_text("## Review Focus\n\n- pkg: deep, numeric\n- other: state, deep\n",
                    encoding="utf-8")
    assert commit_task.probe_categories(str(plan)) == "deep,numeric,state"
    seen = []
    probe = tmp_path / "probe_run.py"
    probe.write_text("")
    monkeypatch.setenv("SUPERLITE_PROBE_RUN", str(probe))
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: seen.append(cmd))
    commit_task.launch_probes("abc1234", str(plan))
    assert seen[0][-4:] == ["--categories", "deep,numeric,state", "--plan", str(plan)]

def test_commit_rejects_syntax_error(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "def broken(:\n    pass\n")
    before = commits(repo)
    r = commit(repo)
    assert r.returncode == 1
    assert "syntax src/a.py:1" in r.stdout
    assert commits(repo) == before
    log = read_log(repo / ".superlite" / "incidents.jsonl")
    assert log[0]["file"] == "src/a.py" and log[0]["line"] == 1
    assert not (repo / ".superlite" / "progress.md").exists()

def test_commit_rejects_failing_import_and_accepts_package_import(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "import module_that_does_not_exist_xyz\n")
    r = commit(repo)
    assert r.returncode == 1 and "import src/a.py:1" in r.stdout
    assert "ModuleNotFoundError" in r.stdout
    assert commits(repo) == 1
    write(repo, "src/a.py", "from src import b_helper\nVALUE = b_helper.V\n")
    write(repo, "src/b_helper.py", "V = 1\n")
    # b_helper is not in T1's Owns -> out of scope; the import itself would pass
    assert commit(repo).returncode == 1
    write(repo, "src/a.py", "import json\nVALUE = json.dumps(1)\n")
    (repo / "src" / "b_helper.py").unlink()
    r = commit(repo)
    assert r.returncode == 0, r.stdout

def test_commit_nothing_and_unknown_task(tmp_path):
    repo = make_repo(tmp_path)
    r = commit(repo)
    assert r.returncode == 1 and "nothing to commit" in r.stderr
    assert commit(repo, "T99").returncode == 2

def test_commit_launches_probe_in_background_only_if_present(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    env = {**ENV_run_scripts, "SUPERLITE_PROBE_RUN": str(PLAN_FIX / "fake_probe.py")}
    r = commit(repo, env=env)
    assert r.returncode == 0, r.stdout
    marker = repo / "probe_marker.txt"
    for _ in range(100):
        if marker.exists() and marker.read_text():
            break
        time.sleep(0.1)
    assert marker.read_text() == f"--commit {r.stdout.strip()} --plan plan.md"
    # absent probe file: no launch, still commits
    marker.unlink()
    write(repo, "src/a.py", "X = 2\n")
    r2 = commit(repo)
    assert r2.returncode == 0
    time.sleep(0.5)
    assert not marker.exists()

# ------------------------------------------------------------------ run_tests
def project_run_scripts(tmp_path, *names):
    proj = tmp_path / "proj"
    proj.mkdir()
    for name in names:
        shutil.copy(FIX_run_scripts / "run_pytest" / f"check_{name}.py", proj / f"test_{name}.py")
    return proj

def test_run_tests_logs_failures_and_verified(tmp_path):
    proj = project_run_scripts(tmp_path, "pass", "fail")
    r = run_run_scripts("run_tests", "--full", cwd=proj)
    assert r.returncode == 1, r.stdout + r.stderr
    passed, failed, skipped, seconds = r.stdout.split()
    assert (passed, failed, skipped) == ("3", "1", "1") and float(seconds) >= 0
    log = read_log(proj / ".superlite" / "incidents.jsonl")
    fails = [e for e in log if e["kind"] == "test-failure"]
    assert len(fails) == 1
    assert fails[0]["file"] == "test_fail.py" and fails[0]["line"] == 9
    assert "test_broken" in fails[0]["context"] and "arithmetic" in fails[0]["context"]
    assert fails[0]["agent"] == "run_tests" and fails[0]["resolution"] == "open"
    verified = [e for e in log if e["kind"] == "verified"]
    assert [e["file"] for e in verified] == ["test_pass.py"]   # the failing file is not
    ledger = (proj / ".superlite" / "progress.md").read_text(encoding="utf-8")
    assert "tests full passed=3 failed=1 skipped=1" in ledger

def test_run_tests_green_full_and_fast(tmp_path):
    proj = project_run_scripts(tmp_path, "pass")
    r = run_run_scripts("run_tests", "--fast", "test_pass.py", cwd=proj)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split()[:3] == ["2", "0", "0"]
    assert not (proj / ".superlite" / "incidents.jsonl").exists()   # fast: no verified
    for _ in range(2):                                               # full twice: deduped
        r = run_run_scripts("run_tests", cwd=proj)
        assert r.returncode == 0 and r.stdout.split()[:3] == ["2", "0", "0"]
    log = read_log(proj / ".superlite" / "incidents.jsonl")
    assert [(e["file"], e["kind"]) for e in log] == [("test_pass.py", "verified")]
    assert "tests fast" in (proj / ".superlite" / "progress.md").read_text(encoding="utf-8")

def test_run_tests_reports_collection_problem(tmp_path):
    proj = project_run_scripts(tmp_path, "pass")
    r = run_run_scripts("run_tests", "--fast", "missing_dir", cwd=proj)
    assert r.returncode == 2
    assert r.stdout.split()[:3] == ["0", "0", "0"]

# --------------------------------------------------------------------- finish
def test_finish_collects_rulings(tmp_path):
    ledger = tmp_path / "progress.md"
    ledger.write_text(
        "# Progress ledger\n\n"
        "- commit T1 abcdef1234 parser\n"
        "Ruling: keep Workbook.set returning a list\n"
        "- commit T2 1234567890 lexer\n"
        "- **Ruling:** accept the sequential T5 -> T6 chain\n"
        "- tests fast passed=4 failed=1 skipped=0 seconds=0.5\n"
        "- tests full passed=9 failed=0 skipped=2 seconds=3.2\n"
        "Ruling: third and last\n", encoding="utf-8")
    log = tmp_path / "i.jsonl"
    log.write_text("\n".join(json.dumps(e) for e in [
        {"file": "a.py", "line": 3, "context": "open one", "kind": "workaround"},
        {"file": "b.py", "line": 4, "context": "fixed", "kind": "exception",
         "resolution": "fixed"},
        {"file": "c.py", "line": 0, "context": "checked", "kind": "verified"},
        {"file": "d.py", "line": 9, "context": "still open", "kind": "flaky",
         "resolution": "open"}]) + "\n", encoding="utf-8")
    r = run_run_scripts("finish", "--ledger", ledger, "--log", log)
    assert r.returncode == 0, r.stderr
    out = r.stdout
    rulings = [ln for ln in out.splitlines() if ln.startswith("- ") and
               ("Workbook" in ln or "sequential" in ln or "third" in ln)]
    assert rulings == ["- keep Workbook.set returning a list",
                       "- accept the sequential T5 -> T6 chain",
                       "- third and last"]
    assert "rulings: 3" in out and "commits: 2" in out
    assert "- T1 abcdef1234 parser" in out and "- T2 1234567890 lexer" in out
    assert "tests (full): 9 passed, 0 failed, 2 skipped in 3.2s" in out
    assert "open incidents: 2" in out
    assert "- a.py:3 [workaround] open one" in out and "- d.py:9 [flaky] still open" in out
    assert "b.py" not in out and "c.py" not in out
    assert run_run_scripts("finish", "--ledger", ledger, "--log", log).stdout == out   # deterministic

def test_finish_with_nothing_recorded(tmp_path):
    r = run_run_scripts("finish", "--ledger", tmp_path / "none.md", "--log", tmp_path / "none.jsonl")
    assert r.returncode == 0
    assert "commits: 0" in r.stdout and "rulings: 0\n- none recorded:" in r.stdout
    assert "tests: none recorded" in r.stdout and "open incidents: 0" in r.stdout

# ------------------------------------------------- seam checks, regression, summary
def wait_lines(path, n, timeout=90):
    for _ in range(int(timeout * 10)):
        if path.exists() and len(path.read_text(encoding="utf-8").splitlines()) >= n:
            break
        time.sleep(0.1)
    return sorted(path.read_text(encoding="utf-8").splitlines()) if path.exists() else []

def test_commit_launches_seam_checks_when_both_sides_committed(tmp_path):
    repo = make_repo(tmp_path)
    marker = repo / ".superlite" / "pt_marker.txt"
    write(repo, "src/a.py", "X = 1\n")
    assert commit(repo, "T1").returncode == 0
    write(repo, "src/b.py", "Y = 1\n")
    assert commit(repo, "T2").returncode == 0
    time.sleep(0.7)
    assert not marker.exists()                      # T3 not committed: no seam is complete
    write(repo, "src/c.py", "Z = 1\n")
    assert commit(repo, "T3").returncode == 0
    log = ".superlite/incidents.jsonl"
    ledger = ".superlite/progress.md"
    assert wait_lines(marker, 2) == [
        f"contract --plan plan.md --seam T1,T3 --log {log} --ledger {ledger}",
        f"contract --plan plan.md --seam T2,T3 --log {log} --ledger {ledger}"]
    time.sleep(0.5)
    assert len(marker.read_text(encoding="utf-8").splitlines()) == 2
    write(repo, "src/main.py", "W = 1\n")           # T6 sits behind T3 only
    assert commit(repo, "T6").returncode == 0
    assert f"contract --plan plan.md --seam T3,T6 --log {log} --ledger {ledger}" in wait_lines(marker, 3)

def test_commit_seam_check_needs_the_ledger_not_the_tree(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/c.py", "Z = 1\n")             # T3 first: its producers are uncommitted
    assert commit(repo, "T3").returncode == 0
    time.sleep(0.7)
    assert not (repo / ".superlite" / "pt_marker.txt").exists()

def test_commit_accepts_generated_regression_tests_and_never_stages_superlite(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, "tests/regression/test_probe_deep_1.py", "def test_deep():\n    assert True\n")
    write(repo, ".superlite/probes/probe-results.json", "{}\n")
    write(repo, ".superlite/incidents.jsonl", "")
    r = commit(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted(git_run_scripts(repo, "show", "--name-only", "--format=", "HEAD").split()) == [
        "src/a.py", "tests/regression/test_probe_deep_1.py"]
    exclude = (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert ".superlite/" in exclude.splitlines()
    assert git_run_scripts(repo, "status", "--porcelain").replace("?? plan.md", "").strip() == ""
    # another task's review fix: regression tests belong to whoever commits them
    write(repo, "src/b.py", "Y = 1\n")
    write(repo, "tests/regression/test_probe_state_2.py", "def test_s():\n    assert True\n")
    assert commit(repo, "T2").returncode == 0
    assert "tests/regression/test_probe_state_2.py" in git_run_scripts(
        repo, "show", "--name-only", "--format=", "HEAD").split()
    # the exclude entry is added once
    exclude = (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert exclude.splitlines().count(".superlite/") == 1

def test_commit_regression_dir_does_not_open_other_paths(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, "tests/regression/test_probe_x.py", "def test_x():\n    assert True\n")
    write(repo, "tests/other.py", "pass\n")
    r = commit(repo, "T1")
    assert r.returncode == 1 and "out-of-scope tests/other.py" in r.stdout
    assert "regression" not in r.stdout

def test_run_tests_writes_summary_packet_can_read(tmp_path):
    from superlite.workflow import pt_review
    proj = project_run_scripts(tmp_path, "pass", "fail")
    r = run_run_scripts("run_tests", "--full", cwd=proj)
    assert r.returncode == 1, r.stdout + r.stderr
    summary = proj / ".superlite" / "test-summary.json"
    d = json.loads(summary.read_text(encoding="utf-8"))
    assert (d["passed"], d["failed"], d["skipped"], d["mode"]) == (3, 1, 1, "full")
    assert len(d["failures"]) == 1 and d["failures"][0].startswith("test_fail.py::test_broken")
    assert d["skipped_tests"] == ["test_fail.py::test_skipped"]
    text, nfail = pt_review.read_test_summary(summary)
    assert nfail == 1
    assert "passed 3" in text and "failed 1" in text and "skipped 1" in text
    assert "FAILING: test_fail.py::test_broken" in text
    assert "SKIPPED: test_fail.py::test_skipped" in text

def test_run_tests_summary_on_fast_green_and_on_pytest_failure(tmp_path):
    proj = project_run_scripts(tmp_path, "pass")
    summary = proj / ".superlite" / "test-summary.json"
    assert run_run_scripts("run_tests", "--fast", "test_pass.py", cwd=proj).returncode == 0
    d = json.loads(summary.read_text(encoding="utf-8"))
    assert (d["passed"], d["failed"], d["mode"], d["failures"]) == (2, 0, "fast", [])
    assert run_run_scripts("run_tests", "--fast", "test_pass.py::test_nope", cwd=proj).returncode == 2
    d = json.loads(summary.read_text(encoding="utf-8"))
    assert d["failed"] == 1 and "pytest usage error (exit 4): ERROR: not found: " in d["error"]
    custom = tmp_path / "elsewhere.json"
    assert run_run_scripts("run_tests", "--summary", custom, cwd=proj).returncode == 0
    assert json.loads(custom.read_text(encoding="utf-8"))["passed"] == 2

def _lint_entry(when, newly, pending, stable=None):
    return {"time": when, "stable": len(stable or newly), "fix": 0, "stable_ids": stable or newly,
            "newly_stable": newly, "dispatched": [], "pending": pending}

def test_finish_reports_unblocked_dispatch(tmp_path):
    (tmp_path / "progress.md").write_text(
        "unblocked: dispatched T2 T4 at 10:00:12; waiting on fixes: T1 T3\n"
        "unblocked: dispatched T1 T3 at 10:03:40; waiting on fixes: none\n", encoding="utf-8")
    (tmp_path / "lint-log.jsonl").write_text("\n".join(json.dumps(e) for e in [
        _lint_entry("2026-10-18T10:00:05", ["T2", "T4"], ["T2", "T4"]),
        _lint_entry("2026-10-18T10:03:30", ["T1", "T3"], ["T1", "T3"], ["T1", "T2", "T3", "T4"])]) + "\n", encoding="utf-8")
    r = run_run_scripts("finish", "--ledger", tmp_path / "progress.md", "--log", tmp_path / "none.jsonl")
    assert "unblocked: yes - every stable task was dispatched before the next patch; max lag 10s" in r.stdout

def test_finish_flags_stable_task_held_across_a_patch(tmp_path):
    (tmp_path / "progress.md").write_text("unblocked: dispatched T2 at 10:00:12; waiting on fixes: T1\n", encoding="utf-8")
    (tmp_path / "lint-log.jsonl").write_text("\n".join(json.dumps(e) for e in [
        _lint_entry("2026-10-18T10:00:05", ["T2", "T4"], ["T2", "T4"]),
        _lint_entry("2026-10-18T10:03:30", ["T1"], ["T4", "T1"], ["T1", "T2", "T4"])]) + "\n", encoding="utf-8")
    r = run_run_scripts("finish", "--ledger", tmp_path / "progress.md", "--log", tmp_path / "none.jsonl")
    assert "unblocked: NO - T4 still waiting at the next lint" in r.stdout

def test_finish_unblocked_without_lint_log(tmp_path):
    r = run_run_scripts("finish", "--ledger", tmp_path / "none.md", "--log", tmp_path / "none.jsonl")
    assert "unblocked: no lint log recorded" in r.stdout


# ---- test_run_tests_593
# run_tests: --record keeps its scope and never counts as the full run; a foreground full run keeps a copy;
# --fast honours a test file's marker the addopts deselect (#593).
SCRIPTS_run_tests_593 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

PYPROJECT = "[tool.pytest.ini_options]\naddopts = \"-m 'not integration'\"\nmarkers = [\"integration\"]\n"

def rt_run_tests_593(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SUPERLITE_FLEET_", "SUPERLITE_STATE_DIR"))}
    env.update(SUPERLITE_HOME=str(Path(cwd) / "_home"), PYTHONIOENCODING="utf-8")
    cp = subprocess.run([sys.executable, str(ENTRY), "run_tests", *map(str, args)], cwd=cwd, capture_output=True,
                        text=True, env=env, timeout=120)
    cp.both = cp.stdout + cp.stderr
    return cp

def summary_run_tests_593(cwd, name="test-summary.json"):
    return json.loads((Path(cwd) / ".superlite" / name).read_text(encoding="utf-8"))

def ledger(cwd):
    return (Path(cwd) / ".superlite" / "progress.md").read_text(encoding="utf-8")

def test_record_keeps_its_scope_and_is_not_a_full_run(tmp_path):
    cp = rt_run_tests_593(tmp_path, "--record", "--passed", "1", "--scope", "integration", "--command", "pytest -m integration")
    assert cp.returncode == 0, cp.both
    s = summary_run_tests_593(tmp_path)
    assert (s["mode"], s["scope"], s["recorded"], s["passed"]) == ("recorded", "integration", "pytest -m integration", 1)
    assert "- tests integration passed=1 failed=0 skipped=0 seconds=0 recorded" in ledger(tmp_path)
    assert not (tmp_path / ".superlite" / "test-summary-full.json").exists()

def test_record_scope_defaults_to_external(tmp_path):
    assert rt_run_tests_593(tmp_path, "--record", "--passed", "3", "--command", "x.sh").returncode == 0
    assert (summary_run_tests_593(tmp_path)["mode"], summary_run_tests_593(tmp_path)["scope"]) == ("recorded", "external")
    assert "- tests external passed=3 failed=0 skipped=0 seconds=0 recorded" in ledger(tmp_path)

def test_record_refuses_a_full_fast_or_bad_scope(tmp_path):
    for bad in ("full", "fast", "two words", "a-b", ""):
        cp = rt_run_tests_593(tmp_path, "--record", "--passed", "1", "--scope", bad, "--command", "x.sh")
        assert cp.returncode == 2 and "--scope must be one word other than full or fast" in cp.stderr, (bad, cp.both)
    assert not (tmp_path / ".superlite" / "test-summary.json").exists()

def test_scope_without_record_exits_2(tmp_path):
    cp = rt_run_tests_593(tmp_path, "--scope", "integration")
    assert cp.returncode == 2 and "run_tests: --scope needs --record" in cp.stderr

def test_write_summary_copies_only_a_foreground_full_result(tmp_path):
    c = {"passed": 2, "failed": 0, "skipped": 0, "skipped_tests": []}
    copy = tmp_path / "test-summary-full.json"
    run_tests.write_summary(tmp_path / "test-summary.json", "full", c, [], 1.0)
    assert json.loads(copy.read_text(encoding="utf-8"))["passed"] == 2
    run_tests.write_summary(tmp_path / "test-summary.json", "full", c, [], 1.0, error="boom")
    assert "error" not in json.loads(copy.read_text(encoding="utf-8"))
    run_tests.write_summary(tmp_path / "test-summary.json", "fast", {**c, "passed": 5}, [], 1.0)
    assert json.loads(copy.read_text(encoding="utf-8"))["passed"] == 2
    run_tests.write_summary(tmp_path / "test-summary-20261112T101010-1-abcdef.json", "full", c, [], 1.0)
    assert sorted(p.name for p in tmp_path.glob("*-full.json")) == ["test-summary-full.json"]

def test_a_later_fast_run_keeps_the_full_copy(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    assert rt_run_tests_593(tmp_path, "--full").returncode == 0
    full = summary_run_tests_593(tmp_path, "test-summary-full.json")
    assert (full["mode"], full["passed"]) == ("full", 1)
    assert rt_run_tests_593(tmp_path, "--fast", "tests/test_a.py").returncode == 0
    assert summary_run_tests_593(tmp_path)["mode"] == "fast" and summary_run_tests_593(tmp_path, "test-summary-full.json") == full

def marker_project(tmp_path):
    (tmp_path / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    t = tmp_path / "tests"
    t.mkdir()
    (t / "test_i.py").write_text("import pytest\n\npytestmark = pytest.mark.integration\n\n\ndef test_i():\n    assert True\n", encoding="utf-8")
    (t / "test_mixed.py").write_text("import pytest\n\n\n@pytest.mark.integration\ndef test_i():\n    assert True\n\n\n"
                                     "def test_u():\n    assert True\n", encoding="utf-8")
    (t / "test_u.py").write_text("def test_u():\n    assert True\n", encoding="utf-8")
    return tmp_path

def test_file_markers_reads_decorators_and_pytestmark(tmp_path):
    p = marker_project(tmp_path)
    assert run_tests.file_markers(p / "tests" / "test_i.py") == {"integration"}
    assert run_tests.file_markers(p / "tests" / "test_mixed.py") == {"integration"}
    assert run_tests.file_markers(p / "tests" / "test_u.py") == set()
    (p / "bad.py").write_text("def (:\n", encoding="utf-8")
    assert run_tests.file_markers(p / "bad.py") == set() and run_tests.file_markers(p / "none.py") == set()

def test_honoured_marker_expression(tmp_path):
    p = marker_project(tmp_path)
    assert run_tests.honoured_marker(["tests/test_i.py::test_i"], p) == (
        "integration or (not integration)",
        "run_tests: tests/test_i.py is marked integration, which addopts -m 'not integration' in pyproject.toml deselects; "
        "running with -m 'integration or (not integration)'")
    assert run_tests.honoured_marker(["tests/test_u.py"], p) is None
    assert run_tests.honoured_marker(["tests"], p) is None
    (p / "tests" / "test_s.py").write_text("import pytest\n\n\n@pytest.mark.slow\n@pytest.mark.integration\ndef test_s():\n    pass\n", encoding="utf-8")
    (p / "pyproject.toml").write_text("[tool.pytest.ini_options]\naddopts = \"-m 'not integration and not slow'\"\n", encoding="utf-8")
    assert run_tests.honoured_marker(["tests/test_s.py"], p)[0] == "integration or slow or (not integration and not slow)"
    (p / "pyproject.toml").write_text("[tool.pytest.ini_options]\nmarkers = [\"integration\"]\n", encoding="utf-8")
    assert run_tests.honoured_marker(["tests/test_i.py"], p) is None

def test_fast_run_of_an_integration_file_runs_its_tests(tmp_path):
    p = marker_project(tmp_path)
    cp = rt_run_tests_593(p, "--fast", "tests/test_mixed.py")
    assert cp.returncode == 0, cp.both
    s = summary_run_tests_593(p)
    assert (s["mode"], s["passed"], s["failed"]) == ("fast", 2, 0)
    assert "running with -m 'integration or (not integration)'" in cp.stderr

def test_an_explicit_marker_wins(tmp_path):
    p = marker_project(tmp_path)
    cp = rt_run_tests_593(p, "--fast", "tests/test_mixed.py", "-m", "not integration")
    assert cp.returncode == 0, cp.both
    assert summary_run_tests_593(p)["passed"] == 1 and "running with -m" not in cp.stderr

def test_file_markers_counts_other_mark_spellings(tmp_path):
    f = tmp_path / "test_m.py"
    f.write_text("from pytest import mark\nimport pytest as pt\n\n\n@mark.slow\n@pt.mark.integration\ndef test_m():\n    pass\n", encoding="utf-8")
    assert run_tests.file_markers(f) == {"slow", "integration"}

def test_bad_scope_message_names_the_value(tmp_path):
    cp = rt_run_tests_593(tmp_path, "--record", "--passed", "1", "--scope", "full", "--command", "x.sh")
    assert cp.returncode == 2 and "(a recorded run never counts as the full run): full" in cp.stderr

def test_write_summary_copies_any_non_run_file_name(tmp_path):
    c = {"passed": 2, "failed": 0, "skipped": 0, "skipped_tests": []}
    run_tests.write_summary(tmp_path / "mine.json", "full", c, [], 1.0)
    assert (tmp_path / "mine-full.json").is_file()
    run_tests.write_summary(tmp_path / "mine-full.json", "full", c, [], 1.0)
    assert not (tmp_path / "mine-full-full.json").exists()

def test_fast_marker_reaches_a_pytest_test_cmd_json(tmp_path):
    p = marker_project(tmp_path)
    (p / ".superlite").mkdir()
    (p / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "other", "test": "pytest -q"}), encoding="utf-8")
    cp = rt_run_tests_593(p, "--fast", "tests/test_mixed.py")
    assert "running with -m 'integration or (not integration)'" in cp.stderr, cp.both


# ---- test_toolchain_lock_550 (helpers only)
HOLDER = r'''
import fcntl, json, os, sys, time
p = sys.argv[1]
os.makedirs(os.path.dirname(p), exist_ok=True)
fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX)
os.ftruncate(fd, 0)
os.write(fd, json.dumps({"pid": os.getpid(), "root": sys.argv[3], "task": None, "started": time.time() - 120}).encode())
print("held", flush=True)
time.sleep(float(sys.argv[2]))
'''

def hold(toolchain, seconds, root="/elsewhere"):
    proc = subprocess.Popen([sys.executable, "-c", HOLDER, str(run_tests.full_lock_path(toolchain)), str(seconds), root],
                            stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "held"
    return proc

def stop(proc):
    proc.kill()
    proc.wait(timeout=10)
    proc.stdout.close()

def shell_project(tmp_path):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(
        {"language": "bash", "test": "echo 'Executed 1 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds'"}), encoding="utf-8")


# ---- test_run_tests_admission_655
# B153 (#655): run_tests.full_run_gate runs a full run through the machine's admission command, or under the lock.
pytestmark_run_tests_admission_655 = pytest.mark.skipif(os.name == "nt", reason="flock is POSIX only")

STUB = ('printf \'%s\\n\' "$@" > "$GATE_ARGS"\n'
        'echo $$ > "${GATE_PIDFILE:-/dev/null}"\n'
        'sleep "${GATE_SLEEP:-0}"\n'
        '[ -n "$GATE_FAIL" ] && { echo "gate: refused" >&2; exit "$GATE_FAIL"; }\n'
        'while [ "$1" != "--" ]; do shift; done; shift; exec "$@"\n')

@pytest.fixture
def _no_outer_lock(monkeypatch):
    monkeypatch.delenv(run_tests.LOCK_ENV, raising=False)

@pytest.fixture
def gate(tmp_path, monkeypatch):
    g = tmp_path / "gate"
    g.write_text("#!/bin/sh\n" + STUB, encoding="utf-8")
    g.chmod(0o755)
    monkeypatch.setenv("GATE_ARGS", str(tmp_path / "args"))
    return str(g)

def machine(gate_path):
    home = Path(os.environ["SUPERLITE_HOME"])
    home.mkdir(parents=True, exist_ok=True)
    (home / "machine.json").write_text(json.dumps({"admission": [gate_path, "run", "--class", "other", "--"]}), encoding="utf-8")

def args(tmp_path, lock_wait=30.0):
    return SimpleNamespace(lock_wait=lock_wait, task=None, run_id=None, summary=str(tmp_path / ".superlite" / "test-summary.json"))

def lock_holder_pid():
    h = run_tests.lock_holder(run_tests.full_lock_path("python"))
    return h["pid"] if h else None

@_marks(pytestmark_run_tests_admission_655)
@pytest.mark.usefixtures("_no_outer_lock")
def test_gate_runs_through_admission(tmp_path, gate, capsys):
    machine(gate)
    (tmp_path / ".superlite").mkdir()
    with run_tests.full_run_gate(args(tmp_path), "full", "python", True) as g:
        r = g.run(["/bin/echo", "x"])
        assert lock_holder_pid() != os.getpid()
    assert r.stdout == "x\n"
    assert (tmp_path / "args").exists()
    assert "full run through the admission command gate" in capsys.readouterr().err

@_marks(pytestmark_run_tests_admission_655)
@pytest.mark.usefixtures("_no_outer_lock")
def test_shell_full_run_through_admission(tmp_path, monkeypatch, gate, capsys):
    machine(gate)
    shell_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    proc = hold("bash", 60)
    try:
        assert run_tests.main(["--full", "--lock-wait", "5"]) == 0
    finally:
        stop(proc)
    assert "waiting for the bash full-suite lock" not in capsys.readouterr().err

@_marks(pytestmark_run_tests_admission_655)
@pytest.mark.usefixtures("_no_outer_lock")
def test_missing_admission_falls_back_to_lock(tmp_path, capsys):
    machine("/no/such/gate")
    (tmp_path / ".superlite").mkdir()
    proc = hold("python", 30)
    try:
        with pytest.raises(run_tests.LockBusy):
            with run_tests.full_run_gate(args(tmp_path, 1), "full", "python", True):
                pass
    finally:
        stop(proc)
    err = capsys.readouterr().err
    assert err.count("admission command /no/such/gate not found") == 1

@_marks(pytestmark_run_tests_admission_655)
@pytest.mark.usefixtures("_no_outer_lock")
def test_failing_admission_falls_back_once(tmp_path, monkeypatch, gate, capsys):
    machine(gate)
    monkeypatch.setenv("GATE_FAIL", "3")
    (tmp_path / ".superlite").mkdir()
    with run_tests.full_run_gate(args(tmp_path), "full", "python", True) as g:
        r1 = g.run(["/bin/echo", "a"])
        r2 = g.run(["/bin/echo", "b"])
    assert (r1.returncode, r2.returncode) == (0, 0)
    err = capsys.readouterr().err
    assert err.count("admission command gate exited 3 before the tests started") == 1
    assert "running under the python full-suite lock" in err
    assert (tmp_path / "args").read_text(encoding="utf-8").count("run\n") == 1

@_marks(pytestmark_run_tests_admission_655)
@pytest.mark.usefixtures("_no_outer_lock")
def test_nested_run_skips_admission(tmp_path, monkeypatch, gate):
    machine(gate)
    monkeypatch.setenv(run_tests.LOCK_ENV, str(os.getppid()))
    (tmp_path / ".superlite").mkdir()
    with run_tests.full_run_gate(args(tmp_path), "full", "python", True) as g:
        assert g.run(["/bin/echo", "x"]).stdout == "x\n"
        assert lock_holder_pid() is None
    assert not (tmp_path / "args").exists()

@_marks(pytestmark_run_tests_admission_655)
@pytest.mark.usefixtures("_no_outer_lock")
def test_lock_false_skips_admission(tmp_path, gate, capsys):
    machine(gate)
    (tmp_path / ".superlite").mkdir()
    with run_tests.full_run_gate(args(tmp_path), "full", "python", False) as g:
        g.run(["/bin/echo", "x"])
    assert "no full-suite lock" in capsys.readouterr().err
    assert not (tmp_path / "args").exists()

@_marks(pytestmark_run_tests_admission_655)
@pytest.mark.usefixtures("_no_outer_lock")
def test_admission_busy_is_red_exit_2(tmp_path, monkeypatch, gate, capsys):
    machine(gate)
    shell_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GATE_SLEEP", "30")
    assert run_tests.main(["--full", "--lock-wait", "1"]) == 2
    data = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert data["error"] == "admission: gate did not start the full run after 1 s (run_tests --lock-wait S; 0 = no limit)"
    assert not (tmp_path / ".superlite" / "incidents.jsonl").exists()

@_marks(pytestmark_run_tests_admission_655)
@pytest.mark.usefixtures("_no_outer_lock")
def test_wait_reports_admission_note(tmp_path):
    mine = tmp_path / ".superlite" / "test-summary-r1.json"
    mine.parent.mkdir()
    mine.write_text("", encoding="utf-8")
    mine.with_suffix(".lockwait").write_text(json.dumps({"admission": "gate", "pid": os.getpid(), "since": time.time()}), encoding="utf-8")
    w = run_run_tests_plan_fallback(RUN_TESTS, "--wait", str(mine), "--timeout", "1", cwd=tmp_path)
    assert "is waiting for the admission command gate (since " in w.err, w.err

@_marks(pytestmark_run_tests_admission_655)
@pytest.mark.usefixtures("_no_outer_lock")
def test_waited_left_out_of_seconds(tmp_path, monkeypatch, gate):
    machine(gate)
    monkeypatch.setenv("GATE_SLEEP", "2")
    (tmp_path / ".superlite").mkdir()
    with run_tests.full_run_gate(args(tmp_path), "full", "python", True) as g:
        g.run(["/bin/echo", "x"])
    assert g.waited >= 1.5

@_marks(pytestmark_run_tests_admission_655)
@pytest.mark.usefixtures("_no_outer_lock")
def test_limit_hit_from_admitted_run_keeps_output(tmp_path, gate):
    machine(gate)
    (tmp_path / ".superlite").mkdir()
    with run_tests.full_run_gate(args(tmp_path), "full", "python", True) as g:
        with pytest.raises(run_tests.LimitHit) as ei:
            g.run("echo kept-output; sleep 10", limit=1, shell=True)
    assert "kept-output" in ei.value.text


# ---- test_run_tests_admission_659
# B154 (#659): run_tests.full_run_gate acts on machine.json "admission" per toolchain.
pytestmark_run_tests_admission_659 = pytest.mark.skipif(os.name == "nt", reason="flock is POSIX only")

STUB_run_tests_admission_659 = ('printf \'%s\\n\' "$@" > "$GATE_ARGS"\n'
        'while [ "$1" != "--" ]; do shift; done; shift; exec "$@"\n')

@pytest.fixture
def gate_run_tests_admission_659(tmp_path, monkeypatch):
    g = tmp_path / "gate"
    g.write_text("#!/bin/sh\n" + STUB_run_tests_admission_659, encoding="utf-8")
    g.chmod(0o755)
    monkeypatch.setenv("GATE_ARGS", str(tmp_path / "args"))
    return str(g)

def machine_run_tests_admission_659(adm):
    home = Path(os.environ["SUPERLITE_HOME"])
    home.mkdir(parents=True, exist_ok=True)
    (home / "machine.json").write_text(json.dumps({"admission": adm}), encoding="utf-8")

def args_run_tests_admission_659(tmp_path, lock_wait=30.0):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    return SimpleNamespace(lock_wait=lock_wait, task=None, run_id=None, summary=str(tmp_path / ".superlite" / "test-summary.json"))

@_marks(pytestmark_run_tests_admission_659)
@pytest.mark.usefixtures("_no_outer_lock")
def test_self_restores_lock_env(tmp_path):
    machine_run_tests_admission_659({"python": "self"})
    assert run_tests.LOCK_ENV not in os.environ
    with run_tests.full_run_gate(args_run_tests_admission_659(tmp_path), "full", "python", True):
        assert os.environ[run_tests.LOCK_ENV] == str(os.getpid())
    assert run_tests.LOCK_ENV not in os.environ
    with pytest.raises(RuntimeError):
        with run_tests.full_run_gate(args_run_tests_admission_659(tmp_path), "full", "python", True):
            raise RuntimeError("x")
    assert run_tests.LOCK_ENV not in os.environ

@_marks(pytestmark_run_tests_admission_659)
@pytest.mark.usefixtures("_no_outer_lock")
def test_self_skips_a_held_lock(tmp_path):
    machine_run_tests_admission_659({"xcode": "self"})
    proc = hold("xcode", 60)
    try:
        with run_tests.full_run_gate(args_run_tests_admission_659(tmp_path, 1), "full", "xcode", True) as g:
            assert g is not None
    finally:
        stop(proc)
    assert not (tmp_path / "args").exists()

# shell_project's test-cmd.json language is bash, so lock_toolchain names the toolchain bash
@_marks(pytestmark_run_tests_admission_659)
@pytest.mark.usefixtures("_no_outer_lock")
def test_note_printed_once(tmp_path, monkeypatch, capsys):
    machine_run_tests_admission_659({"bash": "self"})
    shell_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    proc = hold("bash", 60)
    try:
        assert run_tests.main(["--full", "--lock-wait", "5"]) == 0
    finally:
        stop(proc)
    err = capsys.readouterr().err
    assert err.count("full run admitted by the machine itself") == 1
    assert "waiting for the bash full-suite lock" not in err

@_marks(pytestmark_run_tests_admission_659)
@pytest.mark.usefixtures("_no_outer_lock")
def test_dict_command_for_python(tmp_path, gate_run_tests_admission_659, capsys):
    machine_run_tests_admission_659({"python": [gate_run_tests_admission_659, "run", "--"]})
    with run_tests.full_run_gate(args_run_tests_admission_659(tmp_path), "full", "python", True) as g:
        r = g.run(["/bin/echo", "x"])
    assert r.stdout == "x\n" and (tmp_path / "args").exists()
    assert 'machine.json "admission" for python' in capsys.readouterr().err

@_marks(pytestmark_run_tests_admission_659)
@pytest.mark.usefixtures("_no_outer_lock")
def test_dict_lock_entry_waits(tmp_path, capsys):
    machine_run_tests_admission_659({"python": "lock"})
    proc = hold("python", 30)
    try:
        with pytest.raises(run_tests.LockBusy):
            with run_tests.full_run_gate(args_run_tests_admission_659(tmp_path, 1), "full", "python", True):
                pass
    finally:
        stop(proc)
    err = capsys.readouterr().err
    assert err.count('(machine.json "admission" for python: "lock")') == 1

@_marks(pytestmark_run_tests_admission_659)
@pytest.mark.usefixtures("_no_outer_lock")
def test_missing_entry_takes_lock(tmp_path, capsys):
    machine_run_tests_admission_659({"xcode": "self"})
    proc = hold("python", 30)
    try:
        with pytest.raises(run_tests.LockBusy):
            with run_tests.full_run_gate(args_run_tests_admission_659(tmp_path, 1), "full", "python", True):
                pass
    finally:
        stop(proc)
    assert 'has no "python" or "default" entry' in capsys.readouterr().err

@_marks(pytestmark_run_tests_admission_659)
@pytest.mark.usefixtures("_no_outer_lock")
def test_invalid_entry_warns_once_and_locks(tmp_path, capsys):
    machine_run_tests_admission_659({"python": 7})
    proc = hold("python", 30)
    try:
        with pytest.raises(run_tests.LockBusy):
            with run_tests.full_run_gate(args_run_tests_admission_659(tmp_path, 1), "full", "python", True):
                pass
    finally:
        stop(proc)
    assert capsys.readouterr().err.count('"admission" for python must be a non-empty list') == 1

@_marks(pytestmark_run_tests_admission_659)
@pytest.mark.usefixtures("_no_outer_lock")
def test_list_form_unchanged(tmp_path, gate_run_tests_admission_659, capsys):
    machine_run_tests_admission_659([gate_run_tests_admission_659, "run", "--"])
    with run_tests.full_run_gate(args_run_tests_admission_659(tmp_path), "full", "xcode", True) as g:
        g.run(["/bin/echo", "x"])
    assert (tmp_path / "args").exists()
    assert 'full run through the admission command gate (machine.json "admission"); no full-suite lock' in capsys.readouterr().err

@_marks(pytestmark_run_tests_admission_659)
@pytest.mark.usefixtures("_no_outer_lock")
def test_unset_prints_no_note(tmp_path, capsys):
    with run_tests.full_run_gate(args_run_tests_admission_659(tmp_path), "full", "python", True):
        pass
    assert 'machine.json "admission"' not in capsys.readouterr().err

@_marks(pytestmark_run_tests_admission_659)
@pytest.mark.usefixtures("_no_outer_lock")
def test_nested_self_prints_nothing(tmp_path, monkeypatch, capsys):
    machine_run_tests_admission_659({"python": "self"})
    monkeypatch.setenv(run_tests.LOCK_ENV, str(os.getppid()))
    with run_tests.full_run_gate(args_run_tests_admission_659(tmp_path), "full", "python", True):
        pass
    assert 'machine.json "admission"' not in capsys.readouterr().err


# ---- test_run_tests_affected_847
# #847: run_tests --affected [--base REV] [--files F ...] runs the tests testcmd.select_affected picks.
SCRIPTS_run_tests_affected_847 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_affected_847 = "run_tests"

# read at call time: conftest's autouse fixture sets per-test variables; a remote fleet worker's marker refuses the nested full run (#1362, #1779); git's hook variables would reach the caller's repo
RT_DROP = ("SUPERLITE_REMOTE_SNAPSHOT", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")

CFG = {"language": "python", "lock": False,
       "test": "echo FULL > .superlite/got.txt; echo '1 passed'",
       "test_file": "printf '%s\\n' {files} > .superlite/got.txt; echo '1 passed'"}

FILES_run_tests_affected_847 = {
    "src/calc/adder.py": "def add(a, b):\n    return a + b\n",
    "src/calc/orphan.py": "X = 1\n",
    "tests/conftest.py": "",
    "tests/test_adder.py": "from calc.adder import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n",
    "tests/test_misc.py": "def test_true():\n    assert True\n",
}

PLAN = """# Plan

### T1 adder
**Owns:** src/calc/adder.py, tests/test_adder.py

### T2 misc
**Owns:** src/calc/orphan.py, tests/test_misc.py
"""

GIT_ENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}

def git_run_tests_affected_847(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=root, check=True,
                          capture_output=True, text=True, env=GIT_ENV).stdout.strip()

def repo_run_tests_affected_847(tmp_path):
    root = tmp_path / "repo"
    for rel, text in FILES_run_tests_affected_847.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    git_run_tests_affected_847(root, "init", "-q")
    (root / ".git" / "info").mkdir(parents=True, exist_ok=True)
    (root / ".git" / "info" / "exclude").write_text(".superlite/\n", encoding="utf-8")
    git_run_tests_affected_847(root, "add", "-A")
    git_run_tests_affected_847(root, "commit", "-qm", "base")
    (root / ".superlite").mkdir()
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps(CFG), encoding="utf-8")
    (root / ".superlite" / "plan.md").write_text(PLAN, encoding="utf-8")
    return root

def rt_run_tests_affected_847(cwd, *args, root=None):
    sl = Path(root or cwd) / ".superlite"
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_affected_847, *args, "--log", str(sl / "incidents.jsonl"),
                           "--ledger", str(sl / "ledger.md"), "--summary", str(sl / "test-summary.json")],
                          cwd=cwd, capture_output=True, text=True, timeout=120, env={k: v for k, v in os.environ.items() if k not in RT_DROP})

def summary_run_tests_affected_847(root):
    return json.loads((root / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))

def got(root):
    p = root / ".superlite" / "got.txt"
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else None

def edit(root, rel):
    with open(root / rel, "a", encoding="utf-8") as f:
        f.write("# changed\n")

def test_affected_runs_the_tests_a_change_touches(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    edit(root, "src/calc/adder.py")
    r = rt_run_tests_affected_847(root, "--affected")
    assert r.returncode == 0, r.stderr
    assert got(root) == ["tests/test_adder.py"]
    assert "run_tests: --affected: 1 changed, 1 selected (base " in r.stderr
    s = summary_run_tests_affected_847(root)
    assert s["mode"] == "fast"
    assert s["affected"] == {"base": git_run_tests_affected_847(root, "rev-parse", "HEAD"), "changed": 1, "selected": ["tests/test_adder.py"],
                             "reasons": {"tests/test_adder.py": "name"}, "untested": []}

def test_files_replace_git_changes(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    r = rt_run_tests_affected_847(root, "--affected", "--files", "tests/test_misc.py")
    assert r.returncode == 0, r.stderr
    assert got(root) == ["tests/test_misc.py"]
    assert "run_tests: --affected: 1 changed, 1 selected (--files)" in r.stderr
    assert summary_run_tests_affected_847(root)["affected"]["base"] is None

def test_files_from_a_subfolder_are_read_from_there(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    r = rt_run_tests_affected_847(root / "tests", "--affected", "--files", "test_misc.py", root=root)
    assert r.returncode == 0, r.stderr
    assert got(root) == ["tests/test_misc.py"]

def test_nothing_selected_exits_2_and_names_the_untested_files(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    edit(root, "src/calc/orphan.py")
    r = rt_run_tests_affected_847(root, "--affected")
    assert r.returncode == 2, r.stderr
    assert ("--affected: no test covers the change; untested: src/calc/orphan.py; "
            "write a test or run --fast PATHS") in r.stderr
    assert got(root) is None
    assert "untested: src/calc/orphan.py" in summary_run_tests_affected_847(root)["error"]

def test_no_change_exits_2(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    r = rt_run_tests_affected_847(root, "--affected")
    assert r.returncode == 2
    assert "--affected: no changed files since " in r.stderr
    assert got(root) is None

def test_shared_setup_change_runs_the_whole_suite(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_REMOTE_SNAPSHOT", "1")
    root = repo_run_tests_affected_847(tmp_path)
    edit(root, "tests/conftest.py")
    r = rt_run_tests_affected_847(root, "--affected")
    assert r.returncode == 0, r.stderr
    assert got(root) == ["FULL"]
    assert "run_tests: --affected: tests/conftest.py changed: the whole suite runs" in r.stderr
    s = summary_run_tests_affected_847(root)
    assert s["mode"] == "full" and s["affected"]["trigger"] == "tests/conftest.py"

def test_bad_base_exits_2(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    r = rt_run_tests_affected_847(root, "--affected", "--base", "no-such-rev")
    assert r.returncode == 2
    assert "--affected: cannot diff against no-such-rev" in r.stderr
    assert got(root) is None

def test_base_and_files_need_affected(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    r = rt_run_tests_affected_847(root, "--fast", "tests/test_misc.py", "--base", "HEAD")
    assert r.returncode == 2 and "--base needs --affected" in r.stderr
    r = rt_run_tests_affected_847(root, "--fast", "tests/test_misc.py", "--files", "src/calc/adder.py")
    assert r.returncode == 2 and "--files needs --affected" in r.stderr
    assert got(root) is None

def test_explicit_base_reaches_back(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    edit(root, "src/calc/adder.py")
    git_run_tests_affected_847(root, "commit", "-qam", "change adder")
    r = rt_run_tests_affected_847(root, "--affected", "--base", "HEAD~1")
    assert r.returncode == 0, r.stderr
    assert got(root) == ["tests/test_adder.py"]

def test_task_keeps_its_own_files(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    edit(root, "src/calc/adder.py")
    edit(root, "tests/test_misc.py")
    r = rt_run_tests_affected_847(root, "--affected", "--task", "T1", "--plan", ".superlite")
    assert r.returncode == 0, r.stderr
    assert got(root) == ["tests/test_adder.py"]
    assert summary_run_tests_affected_847(root)["affected"]["changed"] == 1

def test_task_base_is_the_run_start_so_a_checkpointed_change_still_counts(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    start = git_run_tests_affected_847(root, "rev-parse", "HEAD")
    edit(root, "src/calc/adder.py")
    git_run_tests_affected_847(root, "commit", "-qam", "T1 checkpoint")
    cp = git_run_tests_affected_847(root, "rev-parse", "HEAD")
    (root / ".superlite" / "checkpoints.json").write_text(json.dumps(
        {"base": start, "head": start,
         "entries": [{"task": "T1", "sha": cp, "title": "T1", "files": ["src/calc/adder.py"]}]}), encoding="utf-8")
    r = rt_run_tests_affected_847(root, "--affected", "--task", "T1", "--plan", ".superlite")
    assert r.returncode == 0, r.stderr
    assert got(root) == ["tests/test_adder.py"]
    assert summary_run_tests_affected_847(root)["affected"]["base"] == start
    r = rt_run_tests_affected_847(root, "--affected")
    assert r.returncode == 2
    assert "--affected: no changed files since " + cp[:12] in r.stderr

def test_background_run_passes_affected_through(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    r = rt_run_tests_affected_847(root, "--affected", "--files", "tests/test_misc.py", "--background")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().splitlines()[-1].startswith("wait: ")
    path = r.stdout.split("summary: ", 1)[1].splitlines()[0].strip()
    w = rt_run_tests_affected_847(root, "--wait", path, "--timeout", "60")
    assert w.returncode == 0, w.stderr
    assert got(root) == ["tests/test_misc.py"]

def test_files_equals_spelling_from_a_subfolder_is_read_from_there(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    r = rt_run_tests_affected_847(root / "tests", "--affected", "--files=test_misc.py", root=root)
    assert r.returncode == 0, r.stderr
    assert got(root) == ["tests/test_misc.py"]

def test_to_root_tolerates_a_namespace_without_files(tmp_path, monkeypatch):
    import argparse
    from superlite.workflow import run_tests
    root, sub = tmp_path / "proj", tmp_path / "proj" / "sub"
    sub.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    argv = ["--full"]
    run_tests.to_root(argparse.Namespace(also=[], fast=None), argv, str(sub), str(root))
    assert argv == ["--full"]
    os.chdir(tmp_path)

def test_to_root_files_group_ends_at_a_short_option(tmp_path, monkeypatch):
    import argparse
    from superlite.workflow import run_tests
    root, sub = tmp_path / "proj", tmp_path / "proj" / "sub"
    sub.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    argv = ["--affected", "--files", "a.py", "-m", "slow"]
    a = argparse.Namespace(also=[], fast=None, files=["a.py"])
    run_tests.to_root(a, argv, str(sub), str(root))
    assert argv == ["--affected", "--files", "sub/a.py", "-m", "slow"]
    assert a.files == ["sub/a.py"]
    os.chdir(tmp_path)

def test_to_root_also_group_ends_at_a_short_option(tmp_path, monkeypatch):
    import argparse
    from superlite.workflow import run_tests
    root, sub = tmp_path / "proj", tmp_path / "proj" / "sub"
    sub.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    argv = ["--task", "T1", "--also", "x.c", "-m", "slow"]
    a = argparse.Namespace(also=["x.c"], fast=None, files=[])
    run_tests.to_root(a, argv, str(sub), str(root))
    assert argv == ["--task", "T1", "--also", "sub/x.c", "-m", "slow"]
    assert a.also == ["sub/x.c"]
    os.chdir(tmp_path)

def test_absolute_files_path_under_the_root_becomes_root_relative(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    for cwd in (root, root / "tests"):
        (root / ".superlite" / "got.txt").unlink(missing_ok=True)
        r = rt_run_tests_affected_847(cwd, "--affected", "--files", str(root / "tests" / "test_misc.py"), root=root)
        assert r.returncode == 0, r.stderr
        assert got(root) == ["tests/test_misc.py"]

def test_nothing_selected_without_untested_names_the_changed_files(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    os.remove(root / "src/calc/orphan.py")
    r = rt_run_tests_affected_847(root, "--affected")
    assert r.returncode == 2, r.stderr
    assert "--affected: no test covers the change; changed: src/calc/orphan.py; run --fast PATHS or --full" in r.stderr

def test_run_root_below_the_git_top_reads_root_relative_changes(tmp_path):
    top = tmp_path / "repo"
    root = top / "proj"
    for rel, text in {**{f"proj/{k}": v for k, v in FILES_run_tests_affected_847.items()}, "other/x.py": "X = 1\n"}.items():
        (top / rel).parent.mkdir(parents=True, exist_ok=True)
        (top / rel).write_text(text, encoding="utf-8")
    git_run_tests_affected_847(top, "init", "-q")
    (top / ".git" / "info").mkdir(parents=True, exist_ok=True)
    (top / ".git" / "info" / "exclude").write_text(".superlite/\n", encoding="utf-8")
    git_run_tests_affected_847(top, "add", "-A")
    git_run_tests_affected_847(top, "commit", "-qm", "base")
    (root / ".superlite").mkdir()
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps(CFG), encoding="utf-8")
    edit(root, "src/calc/adder.py")
    edit(top, "other/x.py")
    r = rt_run_tests_affected_847(root, "--affected")
    assert r.returncode == 0, r.stderr
    assert got(root) == ["tests/test_adder.py"]
    assert summary_run_tests_affected_847(root)["affected"]["changed"] == 1

def test_shared_setup_change_with_a_marker_runs_the_narrowed_command(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    edit(root, "tests/conftest.py")
    r = rt_run_tests_affected_847(root, "--affected", "-m", "slow")
    assert "run_tests: --affected: tests/conftest.py changed: the whole command runs, narrowed by -m or pass-through args" in r.stderr
    assert "the whole suite runs" not in r.stderr
    assert summary_run_tests_affected_847(root)["mode"] == "fast"

def test_dot_slash_files_path_is_normalised(tmp_path):
    root = repo_run_tests_affected_847(tmp_path)
    r = rt_run_tests_affected_847(root, "--affected", "--files", "./tests/test_misc.py")
    assert r.returncode == 0, r.stderr
    assert got(root) == ["tests/test_misc.py"]


# ---- test_run_tests_affected_held_1555
# #1555: run_tests --affected in a task or worker tree drops the picks the tree keeps at base.
SCRIPTS_run_tests_affected_held_1555 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

PLAN_run_tests_affected_held_1555 = """# Plan

### T1 a
**Owns:** src/a.sh

### T2 b
**Owns:** tests/test_b.sh
"""

STRIP = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_STATE_DIR")

def env_for(tmp_path, **extra):
    env = {k: v for k, v in os.environ.items() if k not in STRIP and not k.startswith("SUPERLITE_FLEET_")}
    env["SUPERLITE_HOME"] = str(tmp_path / "home")
    env.update(extra)
    return env

def git_run_tests_affected_held_1555(root, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=root, check=True,
                   capture_output=True, text=True, env=env_for(root))

def write_run_tests_affected_held_1555(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")

def repo_run_tests_affected_held_1555(tmp_path, files, cfg=True):
    root = tmp_path / "repo"
    for rel, text in files.items():
        write_run_tests_affected_held_1555(root, rel, text)
    git_run_tests_affected_held_1555(root, "init", "-q")
    write_run_tests_affected_held_1555(root, ".git/info/exclude", ".superlite/\n")
    git_run_tests_affected_held_1555(root, "add", "-A")
    git_run_tests_affected_held_1555(root, "commit", "-qm", "base")
    write_run_tests_affected_held_1555(root, ".superlite/plan.md", PLAN_run_tests_affected_held_1555)
    if cfg:
        got = tmp_path / "got.txt"
        cmd = f"printf '%s\\n' {{files}} > {got}; echo '1 passed'"
        write_run_tests_affected_held_1555(root, ".superlite/test-cmd.json", json.dumps({"language": "shell", "lock": False, "isolate": True,
                                                            "test": f"echo FULL > {got}; echo '1 passed'", "test_file": cmd}))
    return root

SHELL = {"src/a.sh": "echo a\n", "tests/test_a.sh": "echo test a\n", "tests/test_b.sh": "# uses a.sh\necho b\n"}

def args_run_tests_affected_held_1555(root):
    sl = root / ".superlite"
    return ["--plan", str(sl / "plan.md"), "--log", str(sl / "incidents.jsonl"), "--ledger", str(sl / "ledger.md"),
            "--summary", str(sl / "test-summary.json")]

def run_run_tests_affected_held_1555(root, *argv, env=None):
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *argv, *args_run_tests_affected_held_1555(root)], cwd=root,
                          capture_output=True, text=True, timeout=120, env=env or env_for(root.parent))

def summary_run_tests_affected_held_1555(root):
    return json.loads((root / ".superlite/test-summary.json").read_text(encoding="utf-8"))

def got_run_tests_affected_held_1555(root):
    p = root.parent / "got.txt"
    return p.read_text(encoding="utf-8").split() if p.exists() else None

def test_affected_drops_sibling_owned_pick(tmp_path):
    root = repo_run_tests_affected_held_1555(tmp_path, SHELL)
    write_run_tests_affected_held_1555(root, "src/a.sh", "echo a2\n")
    write_run_tests_affected_held_1555(root, "tests/test_b.sh", "# uses a.sh\necho b2\n")
    r = run_run_tests_affected_held_1555(root, "--affected", "--task", "T1")
    assert r.returncode == 0, r.stderr
    assert "1 changed, 2 selected" in r.stderr, r.stderr
    assert got_run_tests_affected_held_1555(root) == ["tests/test_a.sh"], r.stderr
    assert "--affected: kept at base in T1's tree, not run: tests/test_b.sh (of unfinished T2)" in r.stderr
    s = summary_run_tests_affected_held_1555(root)
    assert s["affected"]["held"] == {"tests/test_b.sh": ["T2"]}
    assert s["affected"]["selected"] == ["tests/test_a.sh", "tests/test_b.sh"]

def test_affected_drops_running_sibling_new_file(tmp_path):
    root = repo_run_tests_affected_held_1555(tmp_path, {**SHELL, "tests/test_b.sh": "echo b\n"})
    write_run_tests_affected_held_1555(root, ".superlite/dispatch-log.jsonl", '{"time": "2026-12-08T10:00:00", "fresh": ["T2"]}\n')
    write_run_tests_affected_held_1555(root, "src/a.sh", "echo a2\n")
    write_run_tests_affected_held_1555(root, "tests/test_new.sh", "# runs a.sh\necho new\n")
    r = run_run_tests_affected_held_1555(root, "--affected", "--task", "T1")
    assert r.returncode == 0, r.stderr
    assert got_run_tests_affected_held_1555(root) == ["tests/test_a.sh"], r.stderr
    assert "--affected: kept at base in T1's tree, not run: tests/test_new.sh (of unfinished T2)" in r.stderr
    assert summary_run_tests_affected_held_1555(root)["affected"]["held"] == {"tests/test_new.sh": ["T2"]}

def test_affected_all_held_exits_2(tmp_path):
    files = {k: v for k, v in SHELL.items() if k != "tests/test_a.sh"}
    root = repo_run_tests_affected_held_1555(tmp_path, files)
    write_run_tests_affected_held_1555(root, "src/a.sh", "echo a2\n")
    write_run_tests_affected_held_1555(root, "tests/test_b.sh", "# uses a.sh\necho b2\n")
    r = run_run_tests_affected_held_1555(root, "--affected", "--task", "T1")
    assert r.returncode == 2, r.stderr
    err = summary_run_tests_affected_held_1555(root)["error"]
    assert err.startswith("--affected: every selected test file is kept at base in T1's tree:"), err
    assert err.endswith("if T1 needs one, rerun with --also F"), err
    assert "tests/test_b.sh" in err
    assert got_run_tests_affected_held_1555(root) is None
    log = root / ".superlite/incidents.jsonl"
    assert not log.exists() or not log.read_text(encoding="utf-8").strip()

def test_affected_worker_tree_all_held_tail(tmp_path):
    root = repo_run_tests_affected_held_1555(tmp_path, SHELL)
    write_run_tests_affected_held_1555(root, "tests/test_b.sh", "echo b2\n")
    env = env_for(tmp_path, SUPERLITE_FLEET_WORKER="W7", SUPERLITE_FLEET_AGENT="superlite:implementer")
    r = run_run_tests_affected_held_1555(root, "--affected", env=env)
    assert r.returncode == 2, r.stderr
    err = summary_run_tests_affected_held_1555(root)["error"]
    assert err.startswith("--affected: every selected test file is kept at base in worker-W7's tree:"), err
    assert err.endswith("they stay at base while their task or worker is busy; rerun after it commits"), err
    assert got_run_tests_affected_held_1555(root) is None

def test_affected_overlay_once(tmp_path, monkeypatch):
    root = repo_run_tests_affected_held_1555(tmp_path, SHELL)
    write_run_tests_affected_held_1555(root, "src/a.sh", "echo a2\n")
    write_run_tests_affected_held_1555(root, "tests/test_b.sh", "# uses a.sh\necho b2\n")
    for k in (*STRIP, "SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_AGENT", "SUPERLITE_FLEET_ROLE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(root)
    calls, real = [], rt.fast_overlay

    def spy(*a, **kw):
        calls.append(a)
        return real(*a, **kw)

    monkeypatch.setattr(rt, "fast_overlay", spy)
    assert rt.main(["--affected", "--task", "T1", *args_run_tests_affected_held_1555(root)]) == 0
    assert len(calls) == 1
    assert got_run_tests_affected_held_1555(root) == ["tests/test_a.sh"]

def test_fast_paths_unchanged(tmp_path):
    root = repo_run_tests_affected_held_1555(tmp_path, SHELL)
    write_run_tests_affected_held_1555(root, "src/a.sh", "echo a2\n")
    write_run_tests_affected_held_1555(root, "tests/test_b.sh", "# uses a.sh\necho b2\n")
    r = run_run_tests_affected_held_1555(root, "--fast", "tests/test_b.sh", "--task", "T1")
    assert r.returncode == 0, r.stderr
    assert got_run_tests_affected_held_1555(root) == ["tests/test_b.sh"]
    assert "--affected" not in r.stderr
    assert "affected" not in summary_run_tests_affected_held_1555(root)

def test_python_runner_no_drop(tmp_path):
    files = {"src/a.py": "A = 1\n", "tests/test_a.py": "def test_a():\n    assert True\n",
             "tests/test_b.py": "# uses a\ndef test_b():\n    assert True\n"}
    root = repo_run_tests_affected_held_1555(tmp_path, files, cfg=False)
    write_run_tests_affected_held_1555(root, ".superlite/plan.md", PLAN_run_tests_affected_held_1555.replace("src/a.sh", "src/a.py").replace("tests/test_b.sh", "tests/test_b.py"))
    write_run_tests_affected_held_1555(root, "src/a.py", "A = 2\n")
    write_run_tests_affected_held_1555(root, "tests/test_b.py", "# uses a\ndef test_b():\n    assert 1\n")
    r = run_run_tests_affected_held_1555(root, "--affected", "--task", "T1")
    assert r.returncode == 0, r.stderr
    s = summary_run_tests_affected_held_1555(root)
    assert s["passed"] == 2, s
    assert "held" not in s["affected"]
    assert "kept at base" not in r.stderr

def test_marker_local_pytest_runner_keeps_held_pick(tmp_path):
    slow = "import pytest\n\n\n@pytest.mark.slow\ndef test_x():\n    assert True\n"
    files = {"src/a.py": "A = 1\n", "tests/test_a.py": slow, "tests/test_b.py": "# uses a\n" + slow}
    root = repo_run_tests_affected_held_1555(tmp_path, files, cfg=False)
    write_run_tests_affected_held_1555(root, ".superlite/plan.md", PLAN_run_tests_affected_held_1555.replace("src/a.sh", "src/a.py").replace("tests/test_b.sh", "tests/test_b.py"))
    write_run_tests_affected_held_1555(root, ".superlite/test-cmd.json", json.dumps({"language": "python", "lock": False, "isolate": True, "test": "echo REMOTE; echo '1 passed'"}))
    write_run_tests_affected_held_1555(root, "src/a.py", "A = 2\n")
    write_run_tests_affected_held_1555(root, "tests/test_b.py", "# uses a\n" + slow + "\n")
    r = run_run_tests_affected_held_1555(root, "--affected", "--task", "T1", "-m", "slow")
    assert r.returncode == 0, r.stderr
    assert "local pytest runner" in r.stderr, r.stderr
    assert "kept at base" not in r.stderr, r.stderr
    s = summary_run_tests_affected_held_1555(root)
    assert s["passed"] == 2, s
    assert "held" not in s["affected"]

def test_whole_command_runner_says_dropped_not_run(tmp_path):
    root = repo_run_tests_affected_held_1555(tmp_path, SHELL)
    got_file = tmp_path / "got.txt"
    write_run_tests_affected_held_1555(root, ".superlite/test-cmd.json", json.dumps({"language": "shell", "lock": False, "isolate": True,
                                                        "test": f"echo FULL > {got_file}; echo '1 passed'",
                                                        "test_file": f"echo WHOLE > {got_file}; echo '1 passed'"}))
    write_run_tests_affected_held_1555(root, "src/a.sh", "echo a2\n")
    write_run_tests_affected_held_1555(root, "tests/test_b.sh", "# uses a.sh\necho b2\n")
    r = run_run_tests_affected_held_1555(root, "--affected", "--task", "T1")
    assert r.returncode == 0, r.stderr
    assert "dropped from the selection" in r.stderr, r.stderr
    assert "tests/test_b.sh (of unfinished T2)" in r.stderr
    assert "not run" not in r.stderr, r.stderr


# ---- test_run_tests_tree_state_511
# run_tests task trees: a .superlite link into the root, mtime refresh of changed overlay files (GitHub #511, #507).
def set_cmd(tmp_path, cmd):
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "swift", "test": cmd, "test_file": cmd}), encoding="utf-8")

def test_tree_has_superlite_link(tmp_path):
    plan = setup(tmp_path)
    set_cmd(tmp_path, f"""sh -c 'test -d ./.superlite && echo x > ./.superlite/seen; echo "{OUT}"'""")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", "--task", "T1", "--plan", str(plan), cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert (tmp_path / ".superlite" / "seen").exists()
    link = tmp_path / ".superlite" / "trees" / "T1" / ".superlite"
    assert link.is_symlink()
    assert link.resolve() == (tmp_path / ".superlite").resolve()

def test_tree_real_superlite_folder_kept(tmp_path):
    plan = setup(tmp_path)
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", "--task", "T1", "--plan", str(plan), cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    link = tmp_path / ".superlite" / "trees" / "T1" / ".superlite"
    link.unlink()
    link.mkdir()
    (link / "mine.txt").write_text("m", encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", "--task", "T1", "--plan", str(plan), cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert link.is_dir() and not link.is_symlink()
    assert (link / "mine.txt").exists()

def test_refresh_touches_changed_only(tmp_path):
    tree = tmp_path / "trees" / "T1"
    tree.mkdir(parents=True)
    f = tree / "a.txt"
    f.write_text("one", encoding="utf-8")
    assert run_tests.refresh_mtimes(tree, "T1", ["a.txt"]) == 1
    os.utime(f, (1000, 1000))
    assert run_tests.refresh_mtimes(tree, "T1", ["a.txt"]) == 0
    assert int(f.stat().st_mtime) == 1000
    f.write_text("two", encoding="utf-8")
    os.utime(f, (1000, 1000))
    assert run_tests.refresh_mtimes(tree, "T1", ["a.txt"]) == 1
    assert abs(f.stat().st_mtime - time.time()) < 120


# ---- test_run_tests_also_517
# run_tests --also: declare a file before the run; ledger ruling, tree overlay, outside-file hint (GitHub #517).
LINE = "- Ruling: T1 also commits src/b.txt - declared before the test run (run_tests --also)"

def prep(tmp_path):
    plan = setup(tmp_path)
    with (tmp_path / ".git" / "info" / "exclude").open("a", encoding="utf-8") as fh:
        fh.write("_sl_home/\n")  # the test's superlite home is no project file
    (tmp_path / "src" / "b.txt").write_text("b", encoding="utf-8")
    git_run_tests_plan_fallback(tmp_path, "add", "-A")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "b")
    (tmp_path / "src" / "b.txt").write_text("edited", encoding="utf-8")
    return plan

def ledger_run_tests_also_517(tmp_path):
    return (tmp_path / ".superlite" / "progress.md").read_text(encoding="utf-8")

def test_also_records_claim_and_tree_holds_file(tmp_path):
    plan = prep(tmp_path)
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", "--task", "T1", "--plan", str(plan), "--also", "src/b.txt", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert ledger_run_tests_also_517(tmp_path).splitlines().count(LINE) == 1
    assert (tmp_path / ".superlite" / "trees" / "T1" / "src" / "b.txt").read_text(encoding="utf-8") == "edited"
    assert "T1 also commits src/b.txt" in cp.err
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", "--task", "T1", "--plan", str(plan), "--also", "src/b.txt", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert ledger_run_tests_also_517(tmp_path).splitlines().count(LINE) == 1

def test_also_relative_to_cwd(tmp_path):
    plan = prep(tmp_path)
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", "--task", "T1", "--plan", str(plan), "--also", "b.txt", cwd=tmp_path / "src")
    assert cp.returncode == 0, cp.both
    assert LINE in ledger_run_tests_also_517(tmp_path)

def test_also_needs_task(tmp_path):
    prep(tmp_path)
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", "--also", "src/b.txt", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    assert "--also needs --task Tn" in cp.err

def test_also_claim_read_by_commit_task(tmp_path):
    plan = prep(tmp_path)
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", "--task", "T1", "--plan", str(plan), "--also", "src/b.txt", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert commit_task.also_owned(tmp_path / ".superlite" / "progress.md") == {"src/b.txt": "T1"}

def test_red_tree_run_names_outside_files(tmp_path):
    plan = prep(tmp_path)
    red = "sh -c 'echo \"Executed 2 tests, with 1 failures (1 unexpected) in 0.1 (0.1) seconds\"; exit 1'"
    set_cmd(tmp_path, red)
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", "--task", "T1", "--plan", str(plan), cwd=tmp_path)
    assert cp.returncode == 1, cp.both
    assert "1 changed file(s) not in T1's tree: src/b.txt" in cp.err
    assert "rerun with --also" in cp.err
    set_cmd(tmp_path, "sh -c 'echo \"Executed 2 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds\"'")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", "--task", "T1", "--plan", str(plan), cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert "not in T1's tree" not in cp.err

def test_to_root_rewrites_repeated_also_flags(tmp_path, monkeypatch):
    import argparse
    import os
    from superlite.workflow import run_tests
    root, sub = tmp_path / "proj", tmp_path / "proj" / "sub"
    sub.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    a = argparse.Namespace(also=["x.c", "d/", "y.c"], fast=None)
    argv = ["--task", "T1", "--also", "x.c", "d/", "--also", "y.c", "--full"]
    run_tests.to_root(a, argv, str(sub), str(root))
    assert argv == ["--task", "T1", "--also", "sub/x.c", "sub/d/", "--also", "sub/y.c", "--full"]
    assert a.also == ["sub/x.c", "sub/d/", "sub/y.c"]
    os.chdir(tmp_path)


# ---- test_block_coordinator_edits (helpers only)
@pytest.fixture
def proj(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "pool.json").write_text("{}")
    return tmp_path

def run_block_coordinator_edits(proj, tool, tool_input, raw=None, **extra):
    if raw is None:
        raw = json.dumps({"tool_name": tool, "tool_input": tool_input, **extra})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env)

def bash(proj, cmd, tool="Bash"):
    return run_block_coordinator_edits(proj, tool, {"command": cmd})


# ---- test_guard_parity (live source of truth)
from test_guard_parity import SESSION_FILES, parity_files  # noqa: E402


# ---- test_run_tests_base_skips_1007
# run_tests --base-skips collects the files a skipped test's file names in SESSION_FILES, so a skip that depends on what its session collects matches the full run's (#1007).
SCRIPTS_run_tests_base_skips_1007 = ROOT / "skills" / "subagent-driven-development" / "scripts"

COMPOSITE = '''from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
{decl}

def test_composite(request):
    collected = {{Path(str(i.path)).resolve() for i in request.session.items}}
    if all(p.resolve() in collected for p in HERE.glob("test_g_*.py")):
        pytest.skip("every companion runs in this session")


def test_plain():
    pass
'''

DECL = 'SESSION_FILES = ("test_g_*.py",)\n'

COMPANION = "def test_one():\n    pass\n"

SKIPPED = ["tests/test_p.py::test_composite"]

FULL = {"mode": "full", "started": 1763600000.5, "passed": 3, "failed": 0, "skipped": 1, "skipped_tests": SKIPPED}

def git_run_tests_base_skips_1007(repo, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    r = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()

def write_run_tests_base_skips_1007(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path

def make_repo_run_tests_base_skips_1007(tmp_path):
    repo = tmp_path / "repo"
    write_run_tests_base_skips_1007(repo / "pytest.ini", "[pytest]\n")
    write_run_tests_base_skips_1007(repo / "tests" / "test_p.py", COMPOSITE.format(decl=""))
    write_run_tests_base_skips_1007(repo / "tests" / "test_g_1.py", COMPANION)
    write_run_tests_base_skips_1007(repo / "tests" / "test_g_2.py", COMPANION)
    sd = repo / ".superlite"
    cmd = {"language": "python", "test": f"{sys.executable} -m pytest tests -q -rs -p no:cacheprovider",
           "test_file": f"{sys.executable} -m pytest {{files}} -q -p no:cacheprovider -o junit_family=xunit1 --junitxml={{junit}}", "junit": "{junit}"}
    write_run_tests_base_skips_1007(sd / "test-cmd.json", json.dumps(cmd))
    git_run_tests_base_skips_1007(repo, "init", "-q", "-b", "main")
    git_run_tests_base_skips_1007(repo, "add", "-A")
    git_run_tests_base_skips_1007(repo, "commit", "-q", "-m", "base")
    base = git_run_tests_base_skips_1007(repo, "rev-parse", "HEAD")
    write_run_tests_base_skips_1007(sd / "checkpoints.json", json.dumps({"base": base, "entries": []}))
    write_run_tests_base_skips_1007(repo / "tests" / "test_p.py", COMPOSITE.format(decl=DECL))
    git_run_tests_base_skips_1007(repo, "add", "tests")
    git_run_tests_base_skips_1007(repo, "commit", "-q", "-m", "declare")
    write_run_tests_base_skips_1007(sd / "test-summary-full.json", json.dumps(FULL))
    return repo

def rt_run_tests_base_skips_1007(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *args], cwd=repo, capture_output=True, text=True, timeout=180, env=env)

def test_declared_session_files_reads_only_a_literal_string_sequence(tmp_path):
    f = tmp_path / "test_x.py"
    cases = [
        ('SESSION_FILES = ("a.py", "test_*.py", "a.py")\n', ["a.py", "test_*.py"]),
        ('SESSION_FILES = ["b.py"]\n', ["b.py"]),
        ('SESSION_FILES: tuple = ("c.py",)\n', ["c.py"]),
        ('SESSION_FILES = ("old.py",)\nSESSION_FILES = ("new.py",)\n', ["new.py"]),
        ('BASE = ("a.py",)\nSESSION_FILES = BASE + ("b.py",)\n', []),
        ('SESSION_FILES = ("a.py", 3)\n', []),
        ('SESSION_FILES = "a.py"\n', []),
        ('def f():\n    SESSION_FILES = ("a.py",)\n', []),
        ('SESSION_FILES = (\n', []),
        ('OTHER = ("a.py",)\n', []),
    ]
    for text, want in cases:
        f.write_text(text, encoding="utf-8")
        assert run_tests.declared_session_files(f) == want, text
    assert run_tests.declared_session_files(tmp_path / "missing.py") == []
    for text in ("SESSION_FILES = " + "+".join(["1"] * 200000) + "\n", "SESSION_FILES = " + "-" * 100000 + "1\n"):
        f.write_text(text, encoding="utf-8")
        assert run_tests.declared_session_files(f) == []

def test_session_files_skip_unsafe_patterns_and_known_paths(tmp_path):
    root, tree = tmp_path / "root", tmp_path / "tree"
    write_run_tests_base_skips_1007(root / "tests" / "test_p.py", 'SESSION_FILES = ("test_g_*.py", "test_x.py", "../outside.py", "/abs.py", "")\n')
    write_run_tests_base_skips_1007(tree / "tests" / "test_p.py", 'SESSION_FILES = ("test_x.py", "sub/test_*.py", "test_dir")\n')
    for name in ("test_g_2.py", "test_g_1.py", "test_x.py", "sub/test_s.py", "test_other.py"):
        write_run_tests_base_skips_1007(tree / "tests" / name, COMPANION)
    (tree / "tests" / "test_dir").mkdir()
    write_run_tests_base_skips_1007(tree / "outside.py", COMPANION)
    write_run_tests_base_skips_1007(tree / "tests" / "test_q.py", "")
    got = run_tests.session_files(root, tree, ["tests/test_p.py", "tests/test_g_2.py", "tests/test_q.py", "SwiftSuite"])
    assert got == ["tests/test_g_1.py", "tests/test_x.py", "tests/sub/test_s.py"]
    assert run_tests.session_files(root, tree, ["tests/test_q.py"]) == []
    assert run_tests.session_files(root, tree, ["tests/missing.py"]) == []

def test_base_run_collects_the_session_files_a_skipped_test_names(tmp_path):
    repo = make_repo_run_tests_base_skips_1007(tmp_path)
    r = rt_run_tests_base_skips_1007(repo, "--base-skips")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "run_tests: --base-skips: the base run also collects 2 files SESSION_FILES names, so a skip that depends on what its session collects matches the full run's" in r.stderr
    assert "run_tests: base " in r.stderr and " skips 1 of 1 of the full run's skipped tests" in r.stderr
    data = json.loads((repo / ".superlite" / "test-summary-base.json").read_text(encoding="utf-8"))
    assert data["compared"] == SKIPPED
    assert data["skipped_tests"] == SKIPPED
    assert (data["passed"], data["failed"], data["skipped"]) == (3, 0, 1)

def test_guard_parity_session_files_are_its_parity_files():
    own = "tests/scripts/test_guard_parity.py"
    assert run_tests.declared_session_files(ROOT / own) == list(SESSION_FILES)
    want = [p.relative_to(ROOT).as_posix() for p in parity_files()]
    assert run_tests.session_files(ROOT, ROOT, [own]) == want
    assert len(want) == len(set(want)) and own not in want
    assert want[:5] == [f"tests/scripts/{n}" for n in SESSION_FILES[:5]]


# ---- test_run_tests_base_skips_886
# run_tests --base-skips: run the full run's skipped tests at the run's base commit in a scratch tree (#886).
SCRIPTS_run_tests_base_skips_886 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

BASE_TESTS = """import pytest


@pytest.mark.skip(reason="gated")
def test_gated():
    pass


def test_plain():
    pass
"""

NEW_TESTS = BASE_TESTS + """

@pytest.mark.skip(reason="new")
def test_new_skip():
    pass
"""

FULL_run_tests_base_skips_886 = {"mode": "full", "started": 1763550000.5, "passed": 1, "failed": 0, "skipped": 2,
        "skipped_tests": ["tests/test_a.py::test_gated", "tests/test_a.py::test_new_skip"]}

def git_run_tests_base_skips_886(repo, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    r = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()

def make_repo_run_tests_base_skips_886(tmp_path, checkpoints=True, full=FULL_run_tests_base_skips_886, new_tests=NEW_TESTS, branch_off=False, base_tests=BASE_TESTS):
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_a.py").write_text(base_tests, encoding="utf-8")
    sd = repo / ".superlite"
    sd.mkdir()
    cmd = {"language": "python", "test_file": f"{sys.executable} -m pytest {{files}} -q -p no:cacheprovider -o junit_family=xunit1 --junitxml={{junit}}", "junit": "{junit}"}
    (sd / "test-cmd.json").write_text(json.dumps(cmd), encoding="utf-8")
    git_run_tests_base_skips_886(repo, "init", "-q", "-b", "main")
    git_run_tests_base_skips_886(repo, "add", "-A")
    git_run_tests_base_skips_886(repo, "commit", "-q", "-m", "base")
    base = git_run_tests_base_skips_886(repo, "rev-parse", "HEAD")
    if branch_off:
        git_run_tests_base_skips_886(repo, "checkout", "-q", "-b", "work")
    if checkpoints:
        (sd / "checkpoints.json").write_text(json.dumps({"base": base, "entries": []}), encoding="utf-8")
    (repo / "tests" / "test_a.py").write_text(new_tests, encoding="utf-8")
    git_run_tests_base_skips_886(repo, "add", "tests")
    git_run_tests_base_skips_886(repo, "commit", "-q", "-m", "change")
    if full is not None:
        (sd / "test-summary-full.json").write_text(json.dumps(full), encoding="utf-8")
    return repo, base

def rt_run_tests_base_skips_886(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *args], cwd=repo, capture_output=True, text=True, timeout=180, env=env)

def base_file(repo):
    return Path(repo) / ".superlite" / "test-summary-base.json"

def no_tree(repo):
    assert not (Path(repo) / ".superlite" / "trees" / "base-skips").exists()
    assert "base-skips" not in git_run_tests_base_skips_886(repo, "worktree", "list")

def test_base_skips_tags_only_base_skipped(tmp_path):
    repo, base = make_repo_run_tests_base_skips_886(tmp_path)
    r = rt_run_tests_base_skips_886(repo, "--base-skips")
    assert r.returncode == 0, r.stdout + r.stderr
    s = json.loads(base_file(repo).read_text(encoding="utf-8"))
    assert s["mode"] == "base" and s["base"] == base and s["full_started"] == 1763550000.5
    assert s["compared"] == FULL_run_tests_base_skips_886["skipped_tests"]
    assert s["skipped_tests"] == ["tests/test_a.py::test_gated"]
    assert f"base {base[:7]} skips 1 of 2" in r.stderr

def test_base_skips_merge_base_without_checkpoints(tmp_path):
    repo, base = make_repo_run_tests_base_skips_886(tmp_path, checkpoints=False, branch_off=True)
    r = rt_run_tests_base_skips_886(repo, "--base-skips")
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(base_file(repo).read_text(encoding="utf-8"))["base"] == base

def test_base_skips_no_full_summary(tmp_path):
    repo, _ = make_repo_run_tests_base_skips_886(tmp_path, full=None)
    r = rt_run_tests_base_skips_886(repo, "--base-skips")
    assert r.returncode == 2
    assert "run_tests: --base-skips needs a full run's summary; run sl run_tests --full first" in r.stderr
    assert not base_file(repo).exists()

def test_base_skips_nothing_skipped(tmp_path):
    repo, _ = make_repo_run_tests_base_skips_886(tmp_path, full={**FULL_run_tests_base_skips_886, "skipped": 0, "skipped_tests": []})
    r = rt_run_tests_base_skips_886(repo, "--base-skips")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "run_tests: --base-skips: the full run skipped nothing" in r.stderr
    assert not base_file(repo).exists()

def test_base_skips_counted_but_unnamed(tmp_path):
    repo, _ = make_repo_run_tests_base_skips_886(tmp_path, full={**FULL_run_tests_base_skips_886, "skipped": 12, "skipped_tests": []})
    r = rt_run_tests_base_skips_886(repo, "--base-skips")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "the full run names none of its 12 skipped tests (its output lists no skipped test names); nothing to compare" in r.stderr
    assert "skipped nothing" not in r.stderr
    assert not base_file(repo).exists()

def test_base_skips_reads_background_full_summary_after_fast_run(tmp_path):
    repo, base = make_repo_run_tests_base_skips_886(tmp_path, full=None)
    sd = repo / ".superlite"
    (sd / "test-summary-20261119-101500.json").write_text(json.dumps(FULL_run_tests_base_skips_886), encoding="utf-8")
    os.utime(sd / "test-summary-20261119-101500.json", (1000, 1000))
    (sd / "test-summary.json").write_text(json.dumps({"mode": "fast", "started": 1763550900.0, "passed": 1, "failed": 0, "skipped": 0, "skipped_tests": []}), encoding="utf-8")
    r = rt_run_tests_base_skips_886(repo, "--base-skips")
    assert r.returncode == 0, r.stdout + r.stderr
    d = json.loads(base_file(repo).read_text(encoding="utf-8"))
    assert d["base"] == base and d["compared"] == FULL_run_tests_base_skips_886["skipped_tests"]

@pytest.mark.parametrize("flags", [["--full"], ["--fast", "tests/test_a.py"], ["--affected"], ["--task", "T1"], ["--record"], ["--destination", "all"], ["--background"]])
def test_base_skips_refuses_other_modes(tmp_path, flags):
    repo, _ = make_repo_run_tests_base_skips_886(tmp_path)
    r = rt_run_tests_base_skips_886(repo, "--base-skips", *flags)
    assert r.returncode == 2 and "--base-skips" in r.stderr
    assert not base_file(repo).exists()
    no_tree(repo)

def test_base_skips_writes_no_other_state(tmp_path):
    repo, _ = make_repo_run_tests_base_skips_886(tmp_path)
    sd = repo / ".superlite"
    full = (sd / "test-summary-full.json").read_bytes()
    r = rt_run_tests_base_skips_886(repo, "--base-skips")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (sd / "test-summary-full.json").read_bytes() == full
    for name in ("test-summary.json", "test-summary.latest", "incidents.jsonl", "progress.md"):
        assert not (sd / name).exists(), name

def test_tree_removed_on_every_path(tmp_path):
    repo, _ = make_repo_run_tests_base_skips_886(tmp_path)
    assert rt_run_tests_base_skips_886(repo, "--base-skips").returncode == 0
    no_tree(repo)
    # the base test file cannot be imported
    bad_repo, _ = make_repo_run_tests_base_skips_886(tmp_path / "bad", base_tests="import not_there_886\n" + BASE_TESTS)
    r = rt_run_tests_base_skips_886(bad_repo, "--base-skips")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "base run gave no result" in r.stderr or r.stdout.split()[1] != "0"  # no result, or a red count
    no_tree(bad_repo)
    # a missing base commit
    gone_repo, _ = make_repo_run_tests_base_skips_886(tmp_path / "gone")
    (gone_repo / ".superlite" / "checkpoints.json").write_text(json.dumps({"base": "0" * 40, "entries": []}), encoding="utf-8")
    r = rt_run_tests_base_skips_886(gone_repo, "--base-skips")
    assert r.returncode == 2, r.stdout + r.stderr
    no_tree(gone_repo)

def test_prepare_at_detached_no_overlay(tmp_path):
    repo, base = make_repo_run_tests_base_skips_886(tmp_path)
    tree = trees.prepare_at(repo, "k", base)
    assert Path(tree) == Path(repo).resolve() / ".superlite" / "trees" / "k"
    assert git_run_tests_base_skips_886(tree, "rev-parse", "HEAD") == base
    assert subprocess.run(["git", "-C", str(tree), "symbolic-ref", "-q", "HEAD"], capture_output=True).returncode != 0
    (repo / "tests" / "test_a.py").write_text("changed\n", encoding="utf-8")
    assert (Path(tree) / "tests" / "test_a.py").read_text(encoding="utf-8") == BASE_TESTS
    head = git_run_tests_base_skips_886(repo, "rev-parse", "HEAD")
    again = trees.prepare_at(repo, "k", head)
    assert Path(again) == Path(tree) and git_run_tests_base_skips_886(tree, "rev-parse", "HEAD") == head
    assert "test_new_skip" in (Path(tree) / "tests" / "test_a.py").read_text(encoding="utf-8")


# ---- test_run_tests_base_skips_999
# run_tests --base-skips reruns the base where the full run ran: a `maxapp remote` full run's base goes through the same remote command (#999).
SCRIPTS_run_tests_base_skips_999 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

BASE_TESTS_run_tests_base_skips_999 = '''import os

import pytest


@pytest.mark.skipif(os.environ.get("FAKE_REMOTE_HOST") == "1", reason="local host only")
def test_local_only():
    pass


@pytest.mark.skip(reason="gated")
def test_gated():
    pass


def test_plain():
    pass
'''

NEW_TESTS_run_tests_base_skips_999 = BASE_TESTS_run_tests_base_skips_999 + '''

@pytest.mark.skip(reason="new")
def test_new_skip():
    pass
'''

SKIPPED_run_tests_base_skips_999 = ["tests/test_a.py::test_local_only", "tests/test_a.py::test_gated", "tests/test_a.py::test_new_skip"]

FULL_run_tests_base_skips_999 = {"mode": "full", "started": 1763560000.5, "passed": 1, "failed": 0, "skipped": 3, "skipped_tests": SKIPPED_run_tests_base_skips_999}

PYTEST = f"{sys.executable} -m pytest tests -q -rs --no-fold-skipped -p no:cacheprovider"

FAKE_MAXAPP = '''#!/bin/sh
# a fake `maxapp remote`: logs its cwd and words, then runs its last word as the command with FAKE_REMOTE_HOST=1
pwd -P > "$FAKE_LOG"
for w in "$@"; do printf '%s\\n' "$w" >> "$FAKE_LOG"; done
[ "$1" = remote ] || exit 9
for w in "$@"; do last="$w"; done
FAKE_REMOTE_HOST=1 exec sh -c "$last"
'''

INNER = "uv run --group dev python -m pytest tests -q -rfEs --no-fold-skipped -p no:cacheprovider -n 4"

def git_run_tests_base_skips_999(repo, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    r = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()

def make_repo_run_tests_base_skips_999(tmp_path, test):
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (repo / "tests" / "test_a.py").write_text(BASE_TESTS_run_tests_base_skips_999, encoding="utf-8")
    sd = repo / ".superlite"
    sd.mkdir()
    cmd = {"language": "python", "test": test, "test_file": f"{sys.executable} -m pytest {{files}} -q -p no:cacheprovider -o junit_family=xunit1 --junitxml={{junit}}", "junit": "{junit}"}
    (sd / "test-cmd.json").write_text(json.dumps(cmd), encoding="utf-8")
    git_run_tests_base_skips_999(repo, "init", "-q", "-b", "main")
    git_run_tests_base_skips_999(repo, "add", "-A")
    git_run_tests_base_skips_999(repo, "commit", "-q", "-m", "base")
    base = git_run_tests_base_skips_999(repo, "rev-parse", "HEAD")
    (sd / "checkpoints.json").write_text(json.dumps({"base": base, "entries": []}), encoding="utf-8")
    (repo / "tests" / "test_a.py").write_text(NEW_TESTS_run_tests_base_skips_999, encoding="utf-8")
    git_run_tests_base_skips_999(repo, "add", "tests")
    git_run_tests_base_skips_999(repo, "commit", "-q", "-m", "change")
    (sd / "test-summary-full.json").write_text(json.dumps(FULL_run_tests_base_skips_999), encoding="utf-8")
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "maxapp"
    fake.write_text(FAKE_MAXAPP, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return repo, base, tmp_path / "maxapp.log"

def rt_run_tests_base_skips_999(repo, log, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "FAKE_REMOTE_HOST")}
    env["SUPERLITE_SHIP_TOOL"] = "maxapp"
    env["PATH"] = f"{log.parent / 'bin'}{os.pathsep}{env.get('PATH', '')}"
    env["FAKE_LOG"] = str(log)
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *args], cwd=repo, capture_output=True, text=True, timeout=180, env=env)

def base_summary(repo):
    return json.loads((repo / ".superlite" / "test-summary-base.json").read_text(encoding="utf-8"))

def logged(log):
    lines = log.read_text(encoding="utf-8").splitlines()
    return lines[0], lines[1:]

def tree_with_tests(tmp_path):
    (tmp_path / "tests" / "a").mkdir(parents=True)
    (tmp_path / "tests" / "a" / "test_x.py").write_text("", encoding="utf-8")
    return tmp_path

def test_remote_full_run_reruns_the_base_on_the_remote_host(tmp_path):
    repo, base, log = make_repo_run_tests_base_skips_999(tmp_path, f"maxapp remote --timeout 40 '{PYTEST}'")
    r = rt_run_tests_base_skips_999(repo, log, "--base-skips")
    assert r.returncode == 0, r.stdout + r.stderr
    s = base_summary(repo)
    assert s["skipped_tests"] == ["tests/test_a.py::test_local_only", "tests/test_a.py::test_gated"]
    assert f"base {base[:7]} skips 2 of 3" in r.stderr
    cwd, words = logged(log)
    assert cwd.endswith("/.superlite/trees/base-skips")
    assert words[:3] == ["remote", "--timeout", "40"]
    assert words[3] == shlex.join([sys.executable, "-m", "pytest", "tests/test_a.py", "-q", "-rs", "--no-fold-skipped", "-p", "no:cacheprovider"])
    assert s["host"] == "remote"
    assert s["command"].startswith("maxapp remote --timeout 40 '")
    assert "run_tests: --base-skips runs on the full run's host: maxapp remote --timeout 40 " in r.stderr

def test_unnarrowable_remote_command_runs_whole_at_the_base(tmp_path):
    inner = f"cd . && {PYTEST}"
    repo, _base, log = make_repo_run_tests_base_skips_999(tmp_path, f"maxapp remote --timeout 40 '{inner}'")
    r = rt_run_tests_base_skips_999(repo, log, "--base-skips")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "run_tests: --base-skips: the remote test command cannot be narrowed to the skipped tests' files; it runs whole at the base: " in r.stderr
    assert logged(log)[1][3] == inner
    s = base_summary(repo)
    assert s["host"] == "remote"
    assert s["skipped_tests"] == ["tests/test_a.py::test_local_only", "tests/test_a.py::test_gated"]

def test_local_full_run_keeps_the_local_base_run(tmp_path):
    repo, _base, log = make_repo_run_tests_base_skips_999(tmp_path, PYTEST)
    r = rt_run_tests_base_skips_999(repo, log, "--base-skips")
    assert r.returncode == 0, r.stdout + r.stderr
    s = base_summary(repo)
    assert s["host"] == "local" and s["command"]
    assert s["skipped_tests"] == ["tests/test_a.py::test_gated"]
    assert not log.exists()
    assert "full run's host" not in r.stderr

def test_is_remote_command():
    assert run_tests.is_remote_command(f"maxapp remote --timeout 40 '{INNER}'")
    assert run_tests.is_remote_command("FOO=1 /opt/bin/maxapp remote 'pytest tests'")
    assert run_tests.is_remote_command("maxapp remote")
    assert not run_tests.is_remote_command("maxapp test --ios")
    assert not run_tests.is_remote_command(INNER)
    assert not run_tests.is_remote_command("echo 'maxapp remote'")
    assert not run_tests.is_remote_command("maxapp remote 'unclosed")

def test_narrowed_remote_replaces_the_test_paths(tmp_path):
    tree = tree_with_tests(tmp_path)
    got = run_tests.narrowed_remote(f"maxapp remote --timeout 40 '{INNER}'", ["tests/a/test_x.py"], tree)
    assert got == "maxapp remote --timeout 40 'uv run --group dev python -m pytest tests/a/test_x.py -q -rfEs --no-fold-skipped -p no:cacheprovider -n 4'"

def test_narrowed_remote_keeps_option_values_and_forms(tmp_path):
    tree = tree_with_tests(tmp_path)
    cmd = "maxapp remote --timeout=40 --host h1 'pytest -k \"a or b\" --tb short tests/a -o addopts= -n 2'"
    want = "maxapp remote --timeout=40 --host h1 " + shlex.quote("pytest -k 'a or b' --tb short tests/a/test_x.py tests/b/test_y.py -o addopts= -n 2")
    assert run_tests.narrowed_remote(cmd, ["tests/a/test_x.py", "tests/b/test_y.py"], tree) == want
    node = "maxapp remote 'pytest tests/a/test_x.py::test_q -q'"
    assert run_tests.narrowed_remote(node, ["tests/a/test_x.py"], tree) == "maxapp remote 'pytest tests/a/test_x.py -q'"

def test_narrowed_remote_appends_paths_without_positionals(tmp_path):
    tree = tree_with_tests(tmp_path)
    assert run_tests.narrowed_remote("maxapp remote 'python -m pytest -q'", ["tests/a/test_x.py"], tree) == "maxapp remote 'python -m pytest -q tests/a/test_x.py'"

def test_narrowed_remote_keeps_a_quoted_assignment_value(tmp_path):
    tree = tree_with_tests(tmp_path)
    got = run_tests.narrowed_remote("FOO=\"a b\" maxapp remote 'pytest tests'", ["tests/a/test_x.py"], tree)
    assert got == "FOO='a b' maxapp remote 'pytest tests/a/test_x.py'"

def test_narrowed_remote_multi_word_command(tmp_path):
    tree = tree_with_tests(tmp_path)
    got = run_tests.narrowed_remote("maxapp remote --no-cache uv run pytest tests -q", ["tests/a/test_x.py"], tree)
    assert got == "maxapp remote --no-cache uv run pytest tests/a/test_x.py -q"

def test_narrowed_remote_refuses_what_it_cannot_rewrite(tmp_path):
    tree = tree_with_tests(tmp_path)
    for cmd in ("pytest tests -q",
                "maxapp remote",
                "maxapp remote --timeout 40",
                "maxapp remote --frob 'pytest tests'",
                "maxapp remote 'cd sub && pytest tests'",
                "maxapp remote 'pytest tests | tee log'",
                "maxapp remote uv run pytest tests ';' echo",
                "maxapp remote 'pytest tests -n $N'",
                "maxapp remote 'pytest ~/tests'",
                "maxapp remote 'make test'",
                "maxapp remote 'pytest --frobnicate short tests'",
                "maxapp remote 'pytest missing_dir'",
                "maxapp remote 'pytest tests --ignore tests/*'",
                "maxapp remote 'pytest tests --ignore tests/?'",
                "maxapp remote 'pytest tests -k \"a[b]\"'",
                "maxapp remote 'pytest tests --ignore tests/{a,b}'",
                "maxapp remote pytest tests --ignore 'tests/*'",
                "maxapp remote --host 'h*' 'pytest tests'"):
        assert run_tests.narrowed_remote(cmd, ["tests/a/test_x.py"], tree) is None, cmd


# ---- test_testcmd_counts_481 (helpers only)
ZERO_OBJ = {"summary": {"errors": 0, "failed_tests": 0, "linker_errors": 0, "warnings": 0}, "status": "success"}

BUILD_OBJ = {"status": "failed", "errors": [{"file": "/src/App/Foo.swift", "message": "cannot find 'bar' in scope", "line": 10}], "summary": {"linker_errors": 0, "failed_tests": 0, "errors": 1, "warnings": 0}}

def dump(obj):
    return json.dumps(obj, indent=2, separators=(",", " : "))


# ---- test_run_tests_build_error_912
# A build error leads the test result: red, with the error as the first failure, never a no-result stop (#912).
ERR = "/src/App/Foo.swift:10: cannot find 'bar' in scope"

def _obj(errors):
    return {"status": "failed", "errors": errors, "summary": {"linker_errors": 0, "failed_tests": 0, "errors": len(errors), "warnings": 0}}

def _run(tmp_path, body, test="cat out.json; exit 1", raw=False):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "bash", "test": test}), encoding="utf-8")
    (tmp_path / "out.json").write_text(body if raw else dump(body), encoding="utf-8")
    env = {k: v for k, v in __import__("os").environ.items() if not k.startswith("SUPERLITE_") or k == "SUPERLITE_HOME"}
    env.update(DISK_FREE)
    cp = subprocess.run([sys.executable, str(ENTRY), "run_tests", "--full"], cwd=tmp_path, capture_output=True, text=True, env=env)
    return cp, json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))

def test_xcsift_error_is_not_empty():
    r = testcmd.xcsift_summary(dump(BUILD_OBJ).splitlines(), 1)
    assert r["empty"] == "" and r["error"] == ERR and r["errors"] == [ERR] and r["counted"] is False and r["failed"] == 1

def test_xcsift_error_count_without_array():
    obj = {"status": "failed", "summary": {"errors": 2, "linker_errors": 1, "failed_tests": 0, "passed_tests": 0}}
    r = testcmd.xcsift_summary(dump(obj).splitlines(), 1)
    assert r["empty"] == "" and r["error"] == "xcsift summary: 2 errors, 1 linker errors"

def test_xcsift_zero_without_errors_stays_empty():
    r = testcmd.xcsift_summary(dump(ZERO_OBJ).splitlines(), 0)
    assert r["empty"] == "xcsift summary: 0 passed, 0 failed tests"

def test_build_error_run_is_red_not_no_result(tmp_path):
    cp, s = _run(tmp_path, BUILD_OBJ)
    assert cp.returncode == 1, cp.stdout + cp.stderr
    assert s["failed"] == 1 and "error" not in s
    assert s["failures"][0] == f"-::build error: {ERR}"
    inc = tmp_path / ".superlite" / "incidents.jsonl"
    assert not inc.exists() or "no-result" not in inc.read_text(encoding="utf-8")

def test_build_error_path_is_relative(tmp_path):
    f = tmp_path / "Tests" / "AppTests" / "FooTests.swift"
    f.parent.mkdir(parents=True)
    f.write_text("x\n", encoding="utf-8")
    cp, s = _run(tmp_path, _obj([{"file": str(f), "message": "missing arguments", "line": 44}]))
    assert s["failures"][0].endswith("build error: Tests/AppTests/FooTests.swift:44: missing arguments"), s["failures"]

def test_build_error_path_outside_run_folder_as_given(tmp_path):
    cp, s = _run(tmp_path, BUILD_OBJ)
    assert f"build error: {ERR}" in s["failures"][0]

def test_five_errors_list_three_and_the_rest(tmp_path):
    cp, s = _run(tmp_path, _obj([{"file": f"/x/F{i}.swift", "message": f"m{i}", "line": i} for i in range(1, 6)]))
    assert all("build error: " in f for f in s["failures"][:3])
    assert s["failures"][3] == "-::build error: (+2 more)"

def test_plain_error_line_beats_no_tests_line(tmp_path):
    cp, s = _run(tmp_path, "a.swift:3: error: x\nNo test files found\n", test="cat out.json; exit 1", raw=True)
    assert cp.returncode == 1
    assert s["failures"][0].startswith("-::build error:") and "no tests ran" not in s.get("error", "")

def test_empty_filter_still_no_tests_ran(tmp_path):
    cp, s = _run(tmp_path, ZERO_OBJ)
    assert s["error"].startswith("no tests ran:")

def test_summary_line_shows_the_build_error():
    d = {"mode": "fast", "passed": 0, "failed": 1, "failures": ["-::build error: Tests/A.swift:44: missing arguments"]}
    assert run_tests.summary_line(d) == "tests (fast): 0 passed, 1 failed; failing: build error: Tests/A.swift:44: missing arguments"

def test_summary_line_shows_the_assertion():
    d = {"mode": "fast", "passed": 0, "failed": 1, "failures": ["tests/test_a.py::test_x: assert 1 == 2"]}
    assert run_tests.summary_line(d) == "tests (fast): 0 passed, 1 failed; failing: tests/test_a.py::test_x: assert 1 == 2"

def test_wait_stdout_drops_files(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"passed": 1, "failed": 0, "skipped": 0, "mode": "fast", "files": {"a.py": [1, 0]}}), encoding="utf-8")
    cp = subprocess.run([sys.executable, str(ENTRY), "run_tests", "--wait", str(p), "--timeout", "5"], cwd=tmp_path, capture_output=True, text=True)
    out = json.loads(cp.stdout)
    assert "files" not in out and out["summary"] == str(p.resolve())
    assert "files" in json.loads(p.read_text(encoding="utf-8"))


# ---- test_run_tests_cause_778_793
# run_tests names why a run had no result (#778) and finds a task's cmd= through --plan DIR (#793).
RUN_TESTS_run_tests_cause_778_793 = "run_tests"

def run_run_tests_cause_778_793(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), PYTHONIOENCODING="utf-8")
    sl = tmp_path / ".superlite"
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_cause_778_793, *map(str, args), "--log", str(sl / "incidents.jsonl"),
                         "--ledger", str(sl / "ledger.md"), "--summary", str(sl / "test-summary.json")],
                        capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)
    cp.both = cp.stdout + cp.stderr
    return cp

def config(tmp_path, command, **extra):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    spec = {"language": "shell", "test": command, "test_file": command, **extra}
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(spec), encoding="utf-8")

def no_result(tmp_path):
    f = tmp_path / ".superlite" / "incidents.jsonl"
    rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
    return [r for r in rows if r.get("kind") == "no-result"]

def test_no_result_target_kinds():
    assert run_tests.no_result_target("bash t.sh", 127, "/l.log", kind="command not found") == "command not found; exit 127 from `bash t.sh`; log /l.log"
    assert run_tests.no_result_target("pytest", 5, "", cause="no tests found in x") == "nothing collected: no tests found in x; exit 5 from `pytest`; log not written"
    assert run_tests.no_result_target("c", 0, "L") == "exit 0 from `c`; log L"

def test_target_names_command_not_found(tmp_path):
    config(tmp_path, "b211_no_such_cmd_xyz")
    cp = run_run_tests_cause_778_793(tmp_path, "--full")
    assert cp.returncode == 2, cp.both
    (inc,) = no_result(tmp_path)
    assert inc["target"].startswith("command not found; exit 127 from `")

def test_target_names_no_test_count(tmp_path):
    config(tmp_path, "echo hello")
    run_run_tests_cause_778_793(tmp_path, "--full")
    (inc,) = no_result(tmp_path)
    assert inc["target"].startswith("no test count; exit 0 from `")

def test_target_names_no_test_count_runner(tmp_path):
    config(tmp_path, 'echo "No test files found"')
    run_run_tests_cause_778_793(tmp_path, "--full")
    (inc,) = no_result(tmp_path)
    assert inc["target"].startswith("filter matched no test (runner: No test files found); exit 0 from `")

def test_command_junit_flags():
    cj = run_tests.command_junit
    assert cj("bunx vitest run a --reporter=junit --outputFile.junit=out/j.xml") == "out/j.xml"
    assert cj("vitest run --outputFile=o.json") is None
    assert cj("pytest --junitxml r.xml") == "r.xml"
    assert cj("pytest --junit-xml=r.xml") == "r.xml"
    assert cj("vitest --reporter=junit --outputFile=o.xml") == "o.xml"
    assert cj("vitest --reporter junit --outputFile o.xml") == "o.xml"
    assert cj("echo hi") is None

def test_exit0_with_command_junit_counts(tmp_path):
    (tmp_path / "write.sh").write_text(
        'cat > rep.xml <<X\n<testsuite tests="2"><testcase classname="a" name="t1"/><testcase classname="a" name="t2"/></testsuite>\nX\n',
        encoding="utf-8")
    config(tmp_path, "sh write.sh --junitxml=rep.xml")
    cp = run_run_tests_cause_778_793(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["passed"] == 2
    assert not (tmp_path / ".superlite" / "incidents.jsonl").exists() or not no_result(tmp_path)

def test_root_relative_dir_equal_prefix(tmp_path):
    (tmp_path / "packages" / "x").mkdir(parents=True)
    assert run_tests.root_relative("packages/x", tmp_path / "packages" / "x", tmp_path) == "packages/x"

PLAN_run_tests_cause_778_793 = """# Plan

### T1 a
**Owns:** some_test.py
**Tests:** fast cmd=echo 3 passed
"""

def test_task_plan_dir_runs_cmd(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "plan.md").write_text(PLAN_run_tests_cause_778_793, encoding="utf-8")
    (tmp_path / "some_test.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    cp = run_run_tests_cause_778_793(tmp_path, "--fast", "some_test.py", "--task", "T1", "--plan", ".superlite")
    assert "T1 runs its **Tests:** cmd: echo 3 passed" in cp.stderr, cp.both
    data = summary(tmp_path)
    assert data["passed"] == 4
    assert data["paths_run_after_cmd"] == ["some_test.py"]
    old = os.getcwd()
    os.chdir(tmp_path)
    try:
        assert run_tests.task_plan(argparse.Namespace(plan=".superlite")) == (str(Path(".superlite") / "plan.md"), ".superlite")
        assert run_tests.task_plan(argparse.Namespace(plan=".superlite/plan.md"))[0] == ".superlite/plan.md"
        (tmp_path / "d").mkdir()
        (tmp_path / "p.md").write_text(PLAN_run_tests_cause_778_793, encoding="utf-8")
        (tmp_path / "d" / "stable.json").write_text(json.dumps({"plan": "p.md"}), encoding="utf-8")
        found, _ = run_tests.task_plan(argparse.Namespace(plan="d"))
        assert found and Path(found).name == "p.md"
        (tmp_path / ".superlite" / "plan.md").unlink()
        plan, tried = run_tests.task_plan(argparse.Namespace(plan=None))
        assert plan is None and tried
    finally:
        os.chdir(old)

def test_task_missing_plan_note(tmp_path):
    config(tmp_path, "echo 1 passed")
    cp = run_run_tests_cause_778_793(tmp_path, "--task", "T9", "--full")
    assert "run_tests: --task T9: no plan found (tried " in cp.stderr, cp.both
    assert "ran the project's test command, not a **Tests:** cmd=" in cp.stderr
    assert "no plan found" in summary(tmp_path).get("warning", "")

def test_task_not_in_plan_note(tmp_path):
    config(tmp_path, "echo 1 passed")
    (tmp_path / "plan.md").write_text(PLAN_run_tests_cause_778_793, encoding="utf-8")
    cp = run_run_tests_cause_778_793(tmp_path, "--task", "T9", "--plan", "plan.md", "--full")
    assert "run_tests: --task T9: not in plan.md; ran the project's test command, not a **Tests:** cmd=" in cp.stderr, cp.both


# ---- test_run_tests_stamp_639
# #627, #639: a full run covered by a green `maxapp test` stamp returns that result without a run; maxapp toolchain and no derived-data warning.
PY = sys.executable

ENV_DROP = ("SUPERLITE_STATE_DIR", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR")

def env(tmp_path):
    bin_dir = tmp_path / "bin"
    return {**{k: v for k, v in os.environ.items() if k not in ENV_DROP},
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "SUPERLITE_HOME": str(tmp_path / "home"),
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

def git_run_tests_stamp_639(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True).stdout.strip()

def project_run_tests_stamp_639(tmp_path, not_code=()):
    proj = tmp_path / "proj"
    (proj / "src").mkdir(parents=True)
    (proj / "docs").mkdir()
    (proj / "src" / "a.swift").write_text("x\n")
    (proj / "docs" / "x.md").write_text("a\n")
    (proj / ".superlite").mkdir()
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(
        {"language": "swift", "test": "maxapp test", "not_code": list(not_code)}))
    (proj / ".gitignore").write_text(".superlite/\n")
    git_run_tests_stamp_639(proj, "init", "-q")
    git_run_tests_stamp_639(proj, "add", "-A")
    git_run_tests_stamp_639(proj, "commit", "-qm", "base")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "maxapp"
    fake.write_text(f"#!/bin/sh\necho ran >> '{tmp_path}/marker'\necho 'Executed 3 tests, with 0 failures'\n")
    fake.chmod(0o755)
    return proj

def stamp(proj, rev="HEAD", tests="12"):
    tree = git_run_tests_stamp_639(proj, "rev-parse", rev + "^{tree}")
    d = proj / ".git" / "maxapp" / "test"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{tree}.macOS").write_text(f"tree={tree}\nplatform=macOS\ncommit={git_run_tests_stamp_639(proj, 'rev-parse', rev)}\ntests={tests}\n")
    return tree

def rt_run_tests_stamp_639(tmp_path, proj, *args):
    return subprocess.run([PY, str(ENTRY), RUN_TESTS, *args], cwd=proj, env=env(tmp_path), capture_output=True, text=True)

def summary_run_tests_stamp_639(proj):
    return json.loads((proj / ".superlite" / "test-summary.json").read_text())

def test_stamp_hit_runs_no_command(tmp_path):
    proj = project_run_tests_stamp_639(tmp_path)
    tree = stamp(proj)
    cp = rt_run_tests_stamp_639(tmp_path, proj, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert not (tmp_path / "marker").exists()
    s = summary_run_tests_stamp_639(proj)
    assert s["passed"] == 12 and s["failed"] == 0 and s["mode"] == "full"
    assert s["stamp"]["tree"] == tree and s["stamp"]["platforms"] == ["macOS"] and s["stamp"]["changed"] == []
    assert f"full suite green by the maxapp test stamp for {git_run_tests_stamp_639(proj, 'rev-parse', 'HEAD')[:12]} (tree {tree[:12]}, 12 tests on macOS); no run" in cp.stderr

def test_no_stamp_runs(tmp_path):
    proj = project_run_tests_stamp_639(tmp_path)
    cp = rt_run_tests_stamp_639(tmp_path, proj, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert (tmp_path / "marker").read_text().count("ran") == 1
    assert "stamp" not in summary_run_tests_stamp_639(proj)

def test_fast_and_task_never_read_stamp(tmp_path):
    proj = project_run_tests_stamp_639(tmp_path)
    stamp(proj)
    (proj / "tests").mkdir()
    (proj / "tests" / "ATests.swift").write_text("import XCTest\nfinal class ATests: XCTestCase {}\n")
    rt_run_tests_stamp_639(tmp_path, proj, "--fast", "tests/ATests.swift")
    assert (tmp_path / "marker").exists()
    (tmp_path / "marker").unlink()
    plan = tmp_path / "plan.md"
    plan.write_text("### T1 x\n**Owns:** src/a.swift\n**Tests:** fast\n")
    rt_run_tests_stamp_639(tmp_path, proj, "--task", "T1", "--full", "--plan", str(plan))
    assert (tmp_path / "marker").exists()

def test_docs_only_hit_names_changes(tmp_path):
    proj = project_run_tests_stamp_639(tmp_path, not_code=["docs/**"])
    stamp(proj)
    (proj / "docs" / "x.md").write_text("b\n")
    git_run_tests_stamp_639(proj, "commit", "-qam", "docs")
    cp = rt_run_tests_stamp_639(tmp_path, proj, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert not (tmp_path / "marker").exists()
    assert "docs/x.md" in cp.stderr and summary_run_tests_stamp_639(proj)["stamp"]["changed"] == ["docs/x.md"]

def test_maxapp_lock_toolchain():
    assert run_tests.lock_toolchain({"command": "maxapp test", "language": "swift"}) == "xcode"
    assert run_tests.lock_toolchain({"command": "maxapp build --ios", "language": "swift"}) == "xcode"
    assert run_tests.lock_toolchain({"command": "maxapp smoke", "language": "swift"}) == "xcode"
    assert run_tests.lock_toolchain({"command": "make test", "language": "swift"}) == "swift"

def test_maxapp_no_derived_data_warning(tmp_path):
    (tmp_path / "A.xcodeproj").mkdir()
    assert run_tests.wrapped_build_warning("maxapp test", tmp_path, tmp_path, "swift") is None
    assert run_tests.wrapped_build_warning("make test", tmp_path, tmp_path, "swift") is not None

def test_stamp_hit_unit(tmp_path):
    proj = project_run_tests_stamp_639(tmp_path)
    assert run_tests.stamp_hit(None, {"command": "maxapp test", "python": False, "not_code": []}, "fast") is None


# ---- test_run_tests_unit_stamp
# run_tests: a green full run stamps the unit layer (#229).
REPO = Path(__file__).resolve().parents[2]

OK = "def test_ok():\n    assert True\n"

def env_run_tests_unit_stamp():
    return {k: v for k, v in os.environ.items() if k not in ENV_DROP}

def git_run_tests_unit_stamp(cwd, *args):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=cwd, check=True, capture_output=True)

def make_repo_run_tests_unit_stamp(tmp_path, test_body=OK, sub="", layers=True):
    """A git repo (project in `sub` when given) with the real layer scripts and one test."""
    repo = tmp_path / "repo"
    proj = repo / sub if sub else repo
    (proj / ".superlite").mkdir(parents=True)
    (proj / "tests/scripts").mkdir(parents=True)
    (proj / "pytest.ini").write_text("[pytest]\ntestpaths = tests\n")
    (proj / "tests/scripts/test_ok.py").write_text(test_body)
    if layers:
        (proj / "scripts").mkdir()
        for name in ("test_layers.py", "layer_store.py"):
            shutil.copy(REPO / "scripts" / name, proj / "scripts" / name)
        for rel in ("__init__.py", "core/__init__.py", "core/jsonfile.py"):  # layer_store imports superlite.core.jsonfile
            dst = proj / "src" / "superlite" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / "src" / "superlite" / rel, dst)
    (repo / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n")
    git_run_tests_unit_stamp(repo, "init", "-q")
    git_run_tests_unit_stamp(repo, "add", "-A")
    git_run_tests_unit_stamp(repo, "commit", "-q", "-m", "init")
    return repo, proj

def rt_run_tests_unit_stamp(proj, *args):
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, *args], cwd=proj, env=env_run_tests_unit_stamp(), capture_output=True, text=True)

def unit_line(proj):
    r = subprocess.run([sys.executable, "scripts/test_layers.py", "status"], cwd=proj, env=env_run_tests_unit_stamp(), capture_output=True, text=True)
    return next(ln for ln in r.stdout.splitlines() if ln.startswith("unit "))

def test_green_full_run_stamps_unit(tmp_path):
    _, proj = make_repo_run_tests_unit_stamp(tmp_path)
    cp = rt_run_tests_unit_stamp(proj, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "unit layer stamped" in cp.stderr
    assert unit_line(proj).startswith("unit green")

def test_background_full_run_stamps_unit(tmp_path):
    _, proj = make_repo_run_tests_unit_stamp(tmp_path)
    cp = rt_run_tests_unit_stamp(proj, "--full", "--background")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    path = re.search(r"^summary: (.+)$", cp.stdout, re.M).group(1).strip()
    w = rt_run_tests_unit_stamp(proj, "--wait", path)
    assert w.returncode == 0, w.stdout + w.stderr
    assert unit_line(proj).startswith("unit green")

def test_red_full_run_does_not_stamp(tmp_path):
    _, proj = make_repo_run_tests_unit_stamp(tmp_path, "def test_bad():\n    assert False\n")
    cp = rt_run_tests_unit_stamp(proj, "--full")
    assert cp.returncode == 1
    assert unit_line(proj).startswith("unit stale")

def test_fast_and_task_runs_do_not_stamp(tmp_path):
    _, proj = make_repo_run_tests_unit_stamp(tmp_path)
    assert rt_run_tests_unit_stamp(proj, "--fast", "tests/scripts/test_ok.py").returncode == 0
    assert unit_line(proj).startswith("unit stale")
    rt_run_tests_unit_stamp(proj, "--full", "--task", "T1")
    assert unit_line(proj).startswith("unit stale")

def test_file_changed_during_run_is_not_stamped(tmp_path):
    body = ("from pathlib import Path\n\n"
            "def test_ok():\n    (Path(__file__).resolve().parents[2] / 'scripts' / 'extra.py').write_text('x = 1\\n')\n")
    _, proj = make_repo_run_tests_unit_stamp(tmp_path, body)
    cp = rt_run_tests_unit_stamp(proj, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    line = unit_line(proj)
    assert line.startswith("unit stale") and "scripts/extra.py" in line

def test_subfolder_root_does_not_stamp(tmp_path):
    repo, proj = make_repo_run_tests_unit_stamp(tmp_path, sub="app", layers=False)
    cp = rt_run_tests_unit_stamp(proj, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert not (repo / ".git/superlite/test-layers.json").exists()

def test_no_layer_script_no_stamp(tmp_path):
    repo, proj = make_repo_run_tests_unit_stamp(tmp_path, layers=False)
    cp = rt_run_tests_unit_stamp(proj, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert not (repo / ".git/superlite/test-layers.json").exists()

def test_stamp_error_keeps_exit_code(tmp_path):
    _, proj = make_repo_run_tests_unit_stamp(tmp_path)
    (proj / "scripts/test_layers.py").write_text(
        "import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parent))\n"
        "import layer_store\nLAYERS = ('unit',)\n\n"
        "def layer_digests(layer, root):\n    return {}\n\n"
        "def write_stamp(*a, **k):\n    raise RuntimeError('x')\n")
    cp = rt_run_tests_unit_stamp(proj, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "unit layer not stamped: x" in cp.stderr

def test_write_stamp_takes_digests(tmp_path):
    spec = importlib.util.spec_from_file_location("superlite_test_layers_t3", REPO / "scripts" / "test_layers.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    store = tmp_path / "store.json"
    mod.write_stamp(tmp_path, store, "unit", {"a.py": "1"})
    assert mod.layer_store.is_green(store, "unit", mod.hash_digests({"a.py": "1"}))

def test_configured_full_run_stamps_unit(tmp_path):
    _, proj = make_repo_run_tests_unit_stamp(tmp_path)
    cmd = f'{sys.executable} -c "print(\'1 passed\')"'
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "python", "test": cmd}), encoding="utf-8")
    cp = rt_run_tests_unit_stamp(proj, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "unit layer stamped" in cp.stderr
    assert not unit_line(proj).startswith("unit stale")

def test_snapshot_leaves_sys_path_alone(tmp_path, monkeypatch):
    import argparse
    from superlite.workflow import run_tests as mod
    monkeypatch.chdir(tmp_path)
    git_run_tests_unit_stamp(tmp_path, "init", "-q")
    (tmp_path / "scripts").mkdir()
    for name in ("test_layers.py", "layer_store.py"):
        shutil.copy(REPO / "scripts" / name, tmp_path / "scripts" / name)
    for rel in ("__init__.py", "core/__init__.py", "core/jsonfile.py"):  # layer_store imports superlite.core.jsonfile
        dst = tmp_path / "src" / "superlite" / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / "src" / "superlite" / rel, dst)
    before = list(sys.path)
    snap = mod.unit_snapshot(argparse.Namespace(task=None), "full")
    assert snap is not None
    assert sys.path == before


# ---- test_run_tests_check_1299
# #1299: a full run also runs the project's `check` command (lint, typecheck) after the tests.
RED_run_tests_check_1299 = "echo Found 2 errors; exit 2"

def project_run_tests_check_1299(tmp_path, check, test="echo 1 passed", extra=None):
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True)
    cfg = {"language": "shell", "test": test, "check": check, **(extra or {})}
    if check is None:
        del cfg["check"]
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    (proj / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=proj, check=True)
    return proj

def env_run_tests_check_1299(tmp_path):
    return {**{k: v for k, v in os.environ.items() if k not in ENV_DROP}, "SUPERLITE_HOME": str(tmp_path / "home"),
            "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0",
            "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"}

def rt_run_tests_check_1299(tmp_path, proj, *args):
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, *args], cwd=proj, env=env_run_tests_check_1299(tmp_path), capture_output=True, text=True, timeout=120)
    cp.both = cp.stdout + cp.stderr
    return cp

def summary_run_tests_check_1299(proj):
    return json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))

def test_full_green_check_green(tmp_path):
    proj = project_run_tests_check_1299(tmp_path, "true")
    cp = rt_run_tests_check_1299(tmp_path, proj, "--full")
    assert cp.returncode == 0, cp.both
    assert summary_run_tests_check_1299(proj)["check"]["exit"] == 0 and summary_run_tests_check_1299(proj)["check"]["command"] == "true"

def test_full_green_check_red(tmp_path):
    proj = project_run_tests_check_1299(tmp_path, RED_run_tests_check_1299)
    cp = rt_run_tests_check_1299(tmp_path, proj, "--full")
    assert cp.returncode == 1, cp.both
    s = summary_run_tests_check_1299(proj)
    assert s["failed"] == 1 and s["check"]["exit"] == 2
    assert f"-::check failed (exit 2) from `{RED_run_tests_check_1299}`: Found 2 errors" in s["failures"]
    assert "run_tests: check exit 2" in cp.stderr

def test_full_red_tests_still_run_check(tmp_path):
    proj = project_run_tests_check_1299(tmp_path, RED_run_tests_check_1299, test="echo 1 failed; exit 1")
    cp = rt_run_tests_check_1299(tmp_path, proj, "--full")
    assert cp.returncode == 1, cp.both
    assert summary_run_tests_check_1299(proj)["failed"] == 2 and summary_run_tests_check_1299(proj)["check"]["exit"] == 2

def test_fast_skips_check(tmp_path):
    proj = project_run_tests_check_1299(tmp_path, RED_run_tests_check_1299, extra={"test_file": "echo 1 passed {files}"})
    (proj / "x").write_text("x", encoding="utf-8")
    cp = rt_run_tests_check_1299(tmp_path, proj, "--fast", "x")
    assert cp.returncode == 0, cp.both
    assert "check" not in summary_run_tests_check_1299(proj)

def test_task_skips_check(tmp_path):
    proj = project_run_tests_check_1299(tmp_path, RED_run_tests_check_1299)
    (proj / "docs" / "plans").mkdir(parents=True)
    plan = make_plan_run_tests_plan_fallback(proj / "docs" / "plans", [{"id": "T1", "owns": "src/"}], name="p.md")
    cp = rt_run_tests_check_1299(tmp_path, proj, "--full", "--task", "T1", "--plan", str(plan))
    assert "check" not in summary_run_tests_check_1299(proj), cp.both

def test_no_check_key_no_summary_key(tmp_path):
    proj = project_run_tests_check_1299(tmp_path, None)
    cp = rt_run_tests_check_1299(tmp_path, proj, "--full")
    assert cp.returncode == 0, cp.both
    assert "check" not in summary_run_tests_check_1299(proj)

def test_check_timeout_is_red(tmp_path):
    proj = project_run_tests_check_1299(tmp_path, "sleep 30")
    cp = rt_run_tests_check_1299(tmp_path, proj, "--full", "--limit", "2")
    assert cp.returncode == 1, cp.both
    assert any("timed out" in f for f in summary_run_tests_check_1299(proj)["failures"]), cp.both

def test_check_output_in_log(tmp_path):
    proj = project_run_tests_check_1299(tmp_path, RED_run_tests_check_1299)
    rt_run_tests_check_1299(tmp_path, proj, "--full")
    log = (proj / summary_run_tests_check_1299(proj)["output"]).read_text(encoding="utf-8") if not os.path.isabs(summary_run_tests_check_1299(proj)["output"]) else open(summary_run_tests_check_1299(proj)["output"], encoding="utf-8").read()
    assert f"--- check: {RED_run_tests_check_1299}" in log and "Found 2 errors" in log

def test_background_wait_red_on_check(tmp_path):
    proj = project_run_tests_check_1299(tmp_path, RED_run_tests_check_1299)
    cp = rt_run_tests_check_1299(tmp_path, proj, "--full", "--background")
    wait = re.search(r"--wait (\S+)", cp.both)
    assert wait, cp.both
    done = rt_run_tests_check_1299(tmp_path, proj, "--wait", wait.group(1))
    assert done.returncode == 1, done.both

def test_stamp_hit_still_runs_check(tmp_path):
    proj = tmp_path / "proj"
    (proj / "src").mkdir(parents=True)
    (proj / "src" / "a.swift").write_text("x\n")
    (proj / ".superlite").mkdir()
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": "maxapp test", "check": RED_run_tests_check_1299}))
    (proj / ".gitignore").write_text(".superlite/\n")
    for args in (("init", "-q"), ("add", "-A"), ("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")):
        git_run_tests_stamp_639(proj, *args)
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "maxapp"
    fake.write_text("#!/bin/sh\necho 'Executed 3 tests, with 0 failures'\n")
    fake.chmod(0o755)
    stamp(proj)
    cp = rt_run_tests_check_1299(tmp_path, proj, "--full")
    assert "no run" in cp.stderr and cp.returncode == 1, cp.both
    assert summary_run_tests_check_1299(proj)["check"]["exit"] == 2

def test_red_check_skips_unit_stamp(tmp_path):
    _, proj = make_repo_run_tests_unit_stamp(tmp_path)
    cmd = f'{sys.executable} -c "print(\'1 passed\')"'
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "python", "test": cmd, "check": RED_run_tests_check_1299}), encoding="utf-8")
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, "--full"], cwd=proj, capture_output=True, text=True, env={k: v for k, v in os.environ.items() if k not in ENV_DROP})
    assert cp.returncode == 1, cp.stdout + cp.stderr
    assert "unit layer stamped" not in cp.stderr and unit_line(proj).startswith("unit stale"), cp.stderr

def test_run_check_unit(tmp_path, monkeypatch):
    import argparse
    monkeypatch.chdir(tmp_path)
    a = argparse.Namespace(limit=None, summary=str(tmp_path / "s.json"), lock_wait=None)
    counts, failures = {"passed": 1, "failed": 0, "skipped": 0, "skipped_tests": []}, []
    out = run_tests.run_check(a, {"check": "true"}, None, dict(os.environ), None, counts, failures)
    assert counts["failed"] == 0 and failures == [] and isinstance(out, str)
    run_tests.run_check(a, {"check": RED_run_tests_check_1299}, None, dict(os.environ), None, counts, failures)
    assert counts["failed"] == 1
    assert failures == [("-", 0, f"check failed (exit 2) from `{RED_run_tests_check_1299}`: Found 2 errors")]


# ---- test_run_tests_close_incidents
# run_tests: a green task run closes its `-` test-failure incidents, a green full suite every run_tests failure (#380).
SCRIPTS_run_tests_close_incidents = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_close_incidents = "run_tests"

RED_run_tests_close_incidents = "def test_x():\n    assert 1 == 2\n\n\ndef test_y():\n    assert 1 == 3\n"

GREEN = "def test_x():\n    assert 1 == 1\n\n\ndef test_y():\n    assert 1 == 1\n"

def rt_run_tests_close_incidents(cwd, *args):
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_close_incidents, *args], cwd=cwd, capture_output=True, text=True, timeout=120)

def write_run_tests_close_incidents(tmp_path, body, name="test_a.py"):
    (tmp_path / "tests").mkdir(exist_ok=True)
    (tmp_path / "tests" / name).write_text(body, encoding="utf-8")

def log(tmp_path):
    p = tmp_path / ".superlite" / "incidents.jsonl"
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] if p.exists() else []

def newest(entries):
    out = {}
    for e in entries:
        if e.get("kind") != "verified":
            out[(e["file"], e["line"])] = e
    return out

def dash_repo(tmp_path):
    (tmp_path / "check.sh").write_text('if [ -e red ]; then echo "FAIL testFoo"; exit 1; fi\necho "1 passed"\n', encoding="utf-8")
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "other", "test": "sh check.sh", "test_file": "sh check.sh {files}"}), encoding="utf-8")
    return tmp_path

def dash(tmp_path):
    return newest(log(tmp_path)).get(("-", 0))

def age(tmp_path):
    """Put the logged epochs an hour back, so a wall-clock step cannot date them after the next run's start."""
    p = tmp_path / ".superlite" / "incidents.jsonl"
    p.write_text("".join(json.dumps({**e, "epoch": e["epoch"] - 3600}) + "\n" for e in log(tmp_path)), encoding="utf-8")

def test_green_task_run_closes_its_dash_failures(tmp_path):
    dash_repo(tmp_path)
    (tmp_path / "red").write_text("")
    assert rt_run_tests_close_incidents(tmp_path, "--full", "--task", "T3").returncode == 1
    age(tmp_path)
    e = dash(tmp_path)
    assert e["resolution"] == "open" and e["task"] == "T3"
    (tmp_path / "red").unlink()
    assert rt_run_tests_close_incidents(tmp_path, "--full", "--task", "T3").returncode == 0
    e = dash(tmp_path)
    assert e["resolution"] == "fixed" and e["context"] == "fixed: a green T3 run"

def test_green_run_of_another_task_keeps_it_open(tmp_path):
    dash_repo(tmp_path)
    (tmp_path / "red").write_text("")
    rt_run_tests_close_incidents(tmp_path, "--full", "--task", "T3")
    age(tmp_path)
    (tmp_path / "red").unlink()
    assert rt_run_tests_close_incidents(tmp_path, "--full", "--task", "T4").returncode == 0
    assert dash(tmp_path)["resolution"] == "open"
    assert rt_run_tests_close_incidents(tmp_path, "--full").returncode == 0
    e = dash(tmp_path)
    assert e["resolution"] == "fixed" and e["context"] == "fixed: the full suite passed"

def test_red_runs_close_no_dash_failure(tmp_path):
    dash_repo(tmp_path)
    (tmp_path / "red").write_text("")
    rt_run_tests_close_incidents(tmp_path, "--full", "--task", "T3")
    rt_run_tests_close_incidents(tmp_path, "--full", "--task", "T3")
    assert dash(tmp_path)["resolution"] == "open"
    rt_run_tests_close_incidents(tmp_path, "--full")
    assert dash(tmp_path)["resolution"] == "open"

def test_green_full_suite_closes_run_tests_failures_only(tmp_path):
    write_run_tests_close_incidents(tmp_path, RED_run_tests_close_incidents)
    assert rt_run_tests_close_incidents(tmp_path, "--fast", "tests/test_a.py", "--task", "T3").returncode == 1
    age(tmp_path)
    reds = [e for e in log(tmp_path) if e["kind"] == "test-failure"]
    assert len(reds) == 2
    p = tmp_path / ".superlite" / "incidents.jsonl"
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"file": "tests/test_a.py", "line": 99, "kind": "test-failure", "agent": "package-reviewer",
                             "resolution": "open", "context": "test_z: missing"}) + "\n")
    write_run_tests_close_incidents(tmp_path, GREEN)
    assert rt_run_tests_close_incidents(tmp_path, "--full").returncode == 0
    state = newest(log(tmp_path))
    for e in reds:
        n = state[(e["file"], e["line"])]
        assert n["resolution"] == "fixed" and n["context"] == "fixed: the full suite passed"
    assert state[("tests/test_a.py", 99)]["resolution"] == "open"

def test_green_fast_without_task_closes_nothing(tmp_path):
    write_run_tests_close_incidents(tmp_path, RED_run_tests_close_incidents)
    rt_run_tests_close_incidents(tmp_path, "--fast", "tests/test_a.py", "--task", "T3")
    before = len(log(tmp_path))
    write_run_tests_close_incidents(tmp_path, GREEN)
    assert rt_run_tests_close_incidents(tmp_path, "--fast", "tests/test_a.py").returncode == 0
    assert [e for e in log(tmp_path)[before:] if e["kind"] != "verified"] == []

def entry(epoch, kind="test-failure", **kw):
    e = {"file": "-", "line": 0, "kind": kind, "agent": "run_tests", "task": "T3", "resolution": "open",
         "context": "testFoo: failed", "epoch": epoch}
    e.update(kw)
    return e

def seed(tmp_path, *entries):
    p = tmp_path / "incidents.jsonl"
    p.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return p

def lines(p):
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]

def test_in_process_closings(tmp_path):
    p = seed(tmp_path, entry(100.0))
    run_tests.resolve_passed(str(p), "T3", [], {}, green=True, full=False, started=200.0)
    got = lines(p)
    assert len(got) == 2 and got[1]["file"] == "-" and got[1]["line"] == 0 and got[1]["kind"] == "test-failure"
    assert got[1]["resolution"] == "fixed" and got[1]["context"] == "fixed: a green T3 run" and got[1]["task"] == "T3"
    p = seed(tmp_path, entry(100.0))
    run_tests.resolve_passed(str(p), None, [], {"tests/test_a.py": [2, 0]}, green=True, full=True, started=200.0)
    got = lines(p)
    assert len(got) == 2 and got[1]["context"] == "fixed: the full suite passed" and "task" not in got[1]

def test_entry_logged_after_start_stays_open(tmp_path):
    p = seed(tmp_path, entry(300.0))
    run_tests.resolve_passed(str(p), "T3", [], {}, green=True, full=False, started=200.0)
    run_tests.resolve_passed(str(p), None, [], {"a": [1, 0]}, green=True, full=True, started=200.0)
    assert len(lines(p)) == 1

def test_newest_no_result_keeps_the_location(tmp_path):
    p = seed(tmp_path, entry(100.0), entry(100.0, kind="no-result"))
    run_tests.resolve_passed(str(p), "T3", [], {}, green=True, started=200.0)
    assert len(lines(p)) == 2

def test_r1_keeps_an_entry_logged_after_start(tmp_path):  # no closing rule touches an entry logged at or after this run's start
    e = {"file": "tests/test_a.py", "line": 2, "kind": "test-failure", "agent": "run_tests", "task": "T3", "resolution": "open", "context": "test_x: assert 1 == 2", "epoch": 300.0}
    p = tmp_path / "incidents.jsonl"
    p.write_text(json.dumps(e) + "\n")
    run_tests.resolve_passed(str(p), "T3", [], {"tests/test_a.py": [2, 0]}, green=True, full=False, started=200.0)
    assert len(lines(p)) == 1
    p.write_text(json.dumps({**e, "epoch": 100.0}) + "\n")
    run_tests.resolve_passed(str(p), "T3", [], {"tests/test_a.py": [2, 0]}, green=True, full=False, started=200.0)
    got = lines(p)
    assert len(got) == 2 and got[1]["context"] == "fixed: passed on a later run"

def top(p):
    return newest(lines(p)).get(("-", 0))

def test_green_task_run_keeps_a_siblings_dash_failure_open(tmp_path):
    a = entry(100.0, context="testA: failed")
    b = entry(110.0, context="testB: failed", task="T4")
    p = seed(tmp_path, a, b)
    run_tests.resolve_passed(str(p), "T4", [], {}, green=True, started=200.0)
    got = lines(p)[2:]
    assert len(got) == 2
    assert got[0]["file"] == "-" and got[0]["line"] == 0 and got[0]["resolution"] == "fixed" and got[0]["context"] == "fixed: a green T4 run" and got[0]["task"] == "T4"
    assert got[1] == a
    assert top(p)["resolution"] == "open" and top(p)["task"] == "T3"

def test_interleaved_green_runs_close_the_location(tmp_path):
    p = seed(tmp_path, entry(100.0, context="testA: failed"), entry(110.0, context="testB: failed", task="T4"))
    run_tests.resolve_passed(str(p), "T4", [], {}, green=True, started=200.0)
    n = len(lines(p))
    run_tests.resolve_passed(str(p), "T3", [], {}, green=True, started=300.0)
    got = lines(p)[n:]
    assert len(got) == 1 and got[0]["context"] == "fixed: a green T3 run"
    assert top(p)["resolution"] == "fixed"

def test_stop_in_the_stretch_blocks_the_close(tmp_path):
    p = seed(tmp_path, entry(100.0), entry(105.0, kind="no-result", task="T5"))
    run_tests.resolve_passed(str(p), "T3", [], {}, green=True, started=200.0)
    assert len(lines(p)) == 2

def test_own_entry_after_start_is_kept(tmp_path):
    late = entry(250.0, context="testC: failed")
    p = seed(tmp_path, entry(100.0, context="testA: failed"), late)
    run_tests.resolve_passed(str(p), "T3", [], {}, green=True, started=200.0)
    got = lines(p)[2:]
    assert len(got) == 2 and got[0]["context"] == "fixed: a green T3 run" and got[1] == late


# ---- test_run_tests_mutate_1178
# #1178: run_tests from a reviewer's mutation tree runs in that tree and keeps its state there.
SCRIPTS_run_tests_mutate_1178 = Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"

FILES_run_tests_mutate_1178 = ("src/a.py", "src/b.py")

ROOT_TOOLS = (Path(__file__).resolve().parents[2] / "docs/tools.md").read_text(encoding="utf-8")

LINE_run_tests_mutate_1178 = "run_tests: mutation tree .superlite/mutate/rev-T1: runs in place, no worker tree; state in .superlite/mutate/rev-T1/.superlite"

def command(script):
    return f"{sys.executable} -c \"{script}\""

def printing(out=OUT, code=0, before=""):
    return command(f"{before}print({out!r});raise SystemExit({code})")

def set_command(root, cmd):
    data = {"language": "swift", "test": cmd, "test_file": cmd, "isolate": True}
    (root / ".superlite/test-cmd.json").write_text(json.dumps(data), encoding="utf-8")

def repo_run_tests_mutate_1178(tmp_path, cmd=None, extra=()):
    x = tmp_path / "x"
    for f in (*FILES_run_tests_mutate_1178, *extra):
        p = x / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{}" if f.endswith(".json") else "base", encoding="utf-8")
    (x / ".gitignore").write_text(".superlite/\nnode_modules\n", encoding="utf-8")
    (x / "docs").mkdir()
    plan = make_plan_run_tests_plan_fallback(x / "docs", [{"id": "T1", "owns": "src/a.py"}], name="p.md")
    (x / ".superlite").mkdir()
    set_command(x, cmd or printing())
    git_run_tests_plan_fallback(x, "init", "-q")
    git_run_tests_plan_fallback(x, "add", "-A")
    git_run_tests_plan_fallback(x, "commit", "-q", "-m", "init")
    tree = x / ".superlite/mutate/rev-T1"
    git_run_tests_plan_fallback(x, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
    return x, tree, plan

def fleet_env(x):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_") and k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(SUPERLITE_FLEET_WORKER="W3", SUPERLITE_FLEET_AGENT="sl:x-W3", SUPERLITE_FLEET_ROLE="package-reviewer",
               SUPERLITE_STATE_DIR=str(x / ".superlite"), PYTHONIOENCODING="utf-8")
    return env

def go_run_tests_mutate_1178(x, cwd, plan, *args):
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, "--plan", str(plan), *args], capture_output=True, cwd=cwd, env=fleet_env(x), timeout=120)
    cp.out, cp.err = cp.stdout.decode("utf-8"), cp.stderr.decode("utf-8")
    return cp

def project_state(x):
    sd = x / ".superlite"
    return {p.relative_to(sd).as_posix(): p.read_bytes() for p in sd.rglob("*")
            if p.is_file() and p.relative_to(sd).parts[0] != "mutate"}

def worktrees(x):
    out = subprocess.run(["git", "-C", str(x), "worktree", "list", "--porcelain"], capture_output=True, text=True, check=True,
                         env={k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}).stdout
    return sorted(Path(ln.split(" ", 1)[1]).resolve() for ln in out.splitlines() if ln.startswith("worktree "))

def seed_state(x):
    sd = x / ".superlite"
    stale = {"file": "src/b.py", "line": 0, "context": "stale red", "kind": "test-failure", "status": "open", "agent": "run_tests"}
    (sd / "incidents.jsonl").write_text(json.dumps(stale) + "\n", encoding="utf-8")
    (sd / "progress.md").write_text("- commit T1 5e9dd8b464 x\n", encoding="utf-8")

def test_mutate_tree_runs_in_place(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path)
    cp = go_run_tests_mutate_1178(x, tree, plan, "--fast", "src/b.py", "--worker", "rev-T1")
    assert cp.returncode == 0, cp.err
    assert not (tree / ".superlite/trees").exists()
    assert not (x / ".superlite/trees").exists()
    assert worktrees(x) == sorted([x.resolve(), tree.resolve()])
    assert cp.err.splitlines().count(LINE_run_tests_mutate_1178) == 1

def test_mutate_tree_reads_project_test_cmd(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path, cmd=printing(before="open('ran.txt','w').write('ran');"))
    cp = go_run_tests_mutate_1178(x, tree, plan, "--fast", "src/b.py")
    assert cp.returncode == 0, cp.err
    assert (tree / "ran.txt").read_text(encoding="utf-8") == "ran"
    assert not (x / "ran.txt").exists()
    assert (tree / ".superlite/test-cmd.json").read_bytes() == (x / ".superlite/test-cmd.json").read_bytes()

def test_mutate_keeps_the_trees_own_test_cmd_and_never_copies_the_seed(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path, cmd=printing(RED, 1))
    (x / ".superlite/test-cmd.seeded").write_bytes((x / ".superlite/test-cmd.json").read_bytes())
    (tree / ".superlite").mkdir()
    set_command(tree, printing())
    own = (tree / ".superlite/test-cmd.json").read_bytes()
    cp = go_run_tests_mutate_1178(x, tree, plan, "--fast", "src/b.py")
    assert cp.returncode == 0, cp.err
    assert (tree / ".superlite/test-cmd.json").read_bytes() == own
    assert not (tree / ".superlite/test-cmd.seeded").exists()

def test_mutate_red_run_keeps_project_state(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path, cmd=printing(RED, 1))
    seed_state(x)
    before = project_state(x)
    cp = go_run_tests_mutate_1178(x, tree, plan, "--fast", "src/b.py", "--background")
    assert cp.returncode == 0, cp.err
    summary = Path(next(ln for ln in cp.out.splitlines() if ln.startswith("summary: "))[len("summary: "):])
    assert summary.parent == (tree / ".superlite").resolve()
    waited = go_run_tests_mutate_1178(x, tree, plan, "--wait", str(summary))
    assert waited.returncode == 1, waited.err
    ledger, incidents = tree / ".superlite/progress.md", tree / ".superlite/incidents.jsonl"
    assert project_state(x) == before
    assert "- tests fast" in ledger.read_text(encoding="utf-8")
    assert incidents.is_file()

def test_mutate_green_run_closes_no_project_failure(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path)
    seed_state(x)
    before = project_state(x)
    cp = go_run_tests_mutate_1178(x, tree, plan, "--full")
    assert cp.returncode == 0, cp.err
    assert project_state(x) == before
    assert (tree / ".superlite/test-summary.json").is_file()

def test_mutate_bare_wait_finds_the_trees_pointer(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path)
    cp = go_run_tests_mutate_1178(x, tree, plan, "--fast", "src/b.py", "--background")
    assert cp.returncode == 0, cp.err
    assert (tree / ".superlite/test-summary.latest").is_file()
    waited = go_run_tests_mutate_1178(x, tree / "src", plan, "--wait")
    assert waited.returncode == 0, waited.err
    assert str((tree / ".superlite").resolve()) in waited.out
    assert not (x / ".superlite/test-summary.latest").exists()

def test_mutate_tree_from_subfolder(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path, cmd=printing(before="open('ran.txt','w').write('ran');"))
    cp = go_run_tests_mutate_1178(x, tree / "src", plan, "--fast", "b.py")
    assert cp.returncode == 0, cp.err
    assert (tree / "ran.txt").is_file()
    assert not (x / ".superlite/trees").exists()
    assert not (tree / ".superlite/trees").exists()

def test_mutate_tree_builds_in_itself(tmp_path):
    script = "import os;open('dd.txt','w').write(os.environ.get('SUPERLITE_DERIVED_DATA_PATH',''));"
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path, cmd=printing(before=script))
    cp = go_run_tests_mutate_1178(x, tree, plan, "--fast", "src/b.py")
    assert cp.returncode == 0, cp.err
    assert Path((tree / "dd.txt").read_text(encoding="utf-8")) == tree.resolve() / ".build/DerivedData"

def test_mutate_tree_links_the_projects_node_modules(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path, extra=("package.json", "web/package.json"))
    for d in ("node_modules", "web/node_modules"):
        (x / d).mkdir(parents=True)
    cp = go_run_tests_mutate_1178(x, tree, plan, "--fast", "src/b.py")
    assert cp.returncode == 0, cp.err
    for d in ("node_modules", "web/node_modules"):
        assert (tree / d).is_symlink()
        assert (tree / d).resolve() == (x / d).resolve()

def test_mutate_full_run_uses_no_stamp(tmp_path, monkeypatch):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path)

    def used(*_args):
        raise AssertionError("a mutation tree used a stamp")

    monkeypatch.setattr(rt, "stamp_hit", used)
    monkeypatch.setattr(rt, "unit_snapshot", used)
    for key in [k for k in os.environ if k.startswith("SUPERLITE_FLEET_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(x / ".superlite"))
    monkeypatch.chdir(tree)
    assert rt.main(["--full", "--plan", str(plan)]) == 0

def test_mutate_main_leaves_the_callers_state_dir(tmp_path, monkeypatch):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path)
    for key in [k for k in os.environ if k.startswith("SUPERLITE_FLEET_")]:
        monkeypatch.delenv(key)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    monkeypatch.chdir(tree)
    assert rt.main(["--full", "--plan", str(plan)]) == 0
    assert "SUPERLITE_STATE_DIR" not in os.environ
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(x / ".superlite"))
    assert rt.main(["--full", "--plan", str(plan)]) == 0
    assert os.environ["SUPERLITE_STATE_DIR"] == str(x / ".superlite")

def test_mutate_links_the_superlite_scripts_the_test_cmd_names(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path, cmd="sh .superlite/run.sh")
    (x / ".superlite/run.sh").write_text(f"echo ran > ran.txt\n{printing()}\n", encoding="utf-8")
    cp = go_run_tests_mutate_1178(x, tree, plan, "--fast", "src/b.py")
    assert cp.returncode == 0, cp.err
    assert (tree / "ran.txt").read_text(encoding="utf-8").strip() == "ran"
    assert (tree / ".superlite/run.sh").resolve() == (x / ".superlite/run.sh").resolve()
    assert not (tree / ".superlite").is_symlink()
    assert (tree / ".superlite/test-summary.json").is_file()
    assert not (x / ".superlite/test-summary.json").exists()


# ---- test_run_tests_cold_1205
# #1205: the first run in a fresh mutation tree is priced as a cold build.
SCRIPTS_run_tests_cold_1205 = Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"

COLD = "first build in a fresh mutation tree"

def with_config(root, **extra):
    p = root / ".superlite/test-cmd.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    data.update(extra)
    p.write_text(json.dumps(data), encoding="utf-8")

def bg(x, cwd, plan):
    cp = go_run_tests_mutate_1178(x, cwd, plan, "--fast", "src/b.py", "--background")
    assert cp.returncode == 0, cp.err
    summary = Path(next(ln for ln in cp.out.splitlines() if ln.startswith("summary: "))[len("summary: "):])
    assert go_run_tests_mutate_1178(x, cwd, plan, "--wait", str(summary)).returncode == 0
    return cp, json.loads(summary.with_suffix(".meta").read_text(encoding="utf-8"))

def test_cold_factor_precedence():
    assert predict.cold_factor({"cold_factor": 3}, {}) == 3.0
    assert predict.cold_factor({}, {"tests": {"cold_factor": 1.5}}) == 1.5
    assert predict.cold_factor({"cold_factor": 0.5}, {"tests": {"cold_factor": True}}) == 2.2
    assert predict.cold_factor(None, {}) == 2.2
    assert predict.cold_factor({"cold_factor": 1}, {"tests": {"cold_factor": 4}}) == 1.0
    assert predict.cold_factor({"cold_factor": "3"}, {}) == 2.2
    assert predict.cold_factor() == 2.2

def test_tree_has_run(tmp_path):
    assert run_tests.tree_has_run(tmp_path) is False
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite/progress.md").write_text("- start abc\n", encoding="utf-8")
    assert run_tests.tree_has_run(tmp_path) is False
    (tmp_path / ".superlite/progress.md").write_text("- tests fast passed=1 failed=0 skipped=0 seconds=3.2\n", encoding="utf-8")
    assert run_tests.tree_has_run(tmp_path) is True

def test_write_run_meta_prices_cold(tmp_path, monkeypatch):
    monkeypatch.setattr(run_tests, "predicted_length", lambda root, mode: (300.0, "median of 4 ledger runs"))
    got = run_tests.write_run_meta(tmp_path / "s.json", 1.0, "fast", 3600.0, tmp_path, 2.2)
    assert got == (pytest.approx(660.0), f"median of 4 ledger runs x 2.2, {COLD}")
    meta = json.loads((tmp_path / "s.meta").read_text(encoding="utf-8"))
    assert meta["predicted"] == pytest.approx(660.0)
    assert meta["predicted_from"] == got[1]
    assert (meta["started"], meta["mode"], meta["limit"]) == (1.0, "fast", 3600.0)
    assert run_tests.write_run_meta(tmp_path / "s.json", 1.0, "fast", 3600.0, tmp_path) == (300.0, "median of 4 ledger runs")
    monkeypatch.setattr(run_tests, "predicted_length", lambda root, mode: (None, None))
    assert run_tests.write_run_meta(tmp_path / "s.json", 1.0, "fast", 3600.0, tmp_path, 2.2) == (None, None)
    assert json.loads((tmp_path / "s.meta").read_text(encoding="utf-8"))["predicted"] is None

def test_background_first_run_in_mutation_tree_is_priced_cold(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path)
    with_config(x, run_min=5)
    cp, meta = bg(x, tree, plan)
    assert meta["predicted"] == pytest.approx(660)
    assert meta["predicted_from"] == f"run_min in test-cmd.json x 2.2, {COLD}"
    assert ("run_tests: first run in a fresh mutation tree builds from scratch: predicted 660 s "
            f"(run_min in test-cmd.json x 2.2, {COLD})") in cp.err

def test_second_run_in_mutation_tree_is_priced_warm(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path)
    with_config(x, run_min=5)
    (tree / ".superlite").mkdir(exist_ok=True)
    (tree / ".superlite/progress.md").write_text("- tests fast passed=1 failed=0 skipped=0 seconds=3.2\n", encoding="utf-8")
    cp, meta = bg(x, tree, plan)
    assert meta["predicted"] == pytest.approx(300)
    assert meta["predicted_from"] == "run_min in test-cmd.json"
    assert "fresh mutation tree" not in cp.err

def test_cold_factor_from_test_cmd_json(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path)
    with_config(x, run_min=5, cold_factor=3)
    cp, meta = bg(x, tree, plan)
    assert meta["predicted"] == pytest.approx(900)
    assert meta["predicted_from"] == f"run_min in test-cmd.json x 3, {COLD}"

def test_non_isolated_stack_is_priced_warm(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path)
    with_config(x, run_min=5, isolate=False)
    cp, meta = bg(x, tree, plan)
    assert meta["predicted"] == pytest.approx(300)
    assert "fresh mutation tree" not in cp.err

def test_project_checkout_run_is_never_cold(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path)
    with_config(x, run_min=5)
    (x / ".superlite/trees/worker-W3").mkdir(parents=True)  # the fleet worker's tree is not fresh (#1215)
    cp, meta = bg(x, x, plan)
    assert meta["predicted"] == pytest.approx(300)
    assert "fresh mutation tree" not in cp.err


# ---- test_run_tests_cold_trees_1215
# #1215: the first run in a fresh task or worker tree is priced as a cold build.
SCRIPTS_run_tests_cold_trees_1215 = Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"

TOOLS = (Path(__file__).resolve().parents[2] / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()

def cold_text(kind, factor="2.2"):
    return f"run_min in test-cmd.json x {factor}, first build in a fresh {kind} tree"

def finish_bg(x, cp, wait):
    assert cp.returncode == 0, cp.err
    summary = Path(next(ln for ln in cp.out.splitlines() if ln.startswith("summary: "))[len("summary: "):])
    assert wait(str(summary)).returncode == 0
    return cp, json.loads(summary.with_suffix(".meta").read_text(encoding="utf-8"))

def bg_run_tests_cold_trees_1215(x, *args):
    plan = x / "docs/p.md"
    cp = go_run_tests_mutate_1178(x, x, plan, "--fast", "src/b.py", *args, "--background")
    return finish_bg(x, cp, lambda s: go_run_tests_mutate_1178(x, x, plan, "--wait", s))

def plain_go(x, *args):
    env = {k: v for k, v in fleet_env(x).items() if not k.startswith("SUPERLITE_FLEET_")}
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, "--plan", str(x / "docs/p.md"), *args],
                        capture_output=True, cwd=x, env=env, timeout=120)
    cp.out, cp.err = cp.stdout.decode("utf-8"), cp.stderr.decode("utf-8")
    return cp

def plain_bg(x, *args):
    cp = plain_go(x, "--fast", "src/b.py", *args, "--background")
    return finish_bg(x, cp, lambda s: plain_go(x, "--wait", s))

def make(tmp_path, **extra):
    x, _tree, _plan = repo_run_tests_mutate_1178(tmp_path)
    with_config(x, run_min=5, **extra)
    return x

def test_first_background_run_in_task_tree_is_priced_cold(tmp_path):
    x = make(tmp_path)
    cp, meta = bg_run_tests_cold_trees_1215(x, "--task", "T1")
    assert meta["predicted"] == pytest.approx(660)
    assert meta["predicted_from"] == cold_text("task")
    assert f"run_tests: first run in a fresh task tree builds from scratch: predicted 660 s ({cold_text('task')})" in cp.err

def test_second_run_in_task_tree_is_priced_warm(tmp_path):
    x = make(tmp_path)
    bg_run_tests_cold_trees_1215(x, "--task", "T1")
    assert (x / ".superlite/trees/T1").exists()
    cp, meta = bg_run_tests_cold_trees_1215(x, "--task", "T1")
    assert meta["predicted"] == pytest.approx(300)
    assert meta["predicted_from"] == "run_min in test-cmd.json"
    assert "builds from scratch" not in cp.err

def test_cold_is_read_before_the_spawn(tmp_path, monkeypatch, capsys):
    x = make(tmp_path)
    monkeypatch.chdir(x)

    def spawn(child, log):  # a child that creates the tree at once
        (x / ".superlite/trees/T1").mkdir(parents=True)
        return SimpleNamespace(pid=1)

    monkeypatch.setattr(run_tests.pyrun, "spawn_detached", spawn)
    a = argparse.Namespace(summary=str(x / ".superlite/last-run.json"), task="T1", worker=None, mutate=None,
                           fast=["src/b.py"], affected=False, marker=None, passthrough=[], limit=3600.0)
    assert run_tests.start_background(a, []) == 0
    assert "predicted 660 s" in capsys.readouterr().err

def test_dropped_task_tree_is_priced_cold_again(tmp_path, monkeypatch):
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    x = make(tmp_path)
    bg_run_tests_cold_trees_1215(x, "--task", "T1")
    assert trees.drop(x, "T1") is True
    _cp, meta = bg_run_tests_cold_trees_1215(x, "--task", "T1")
    assert meta["predicted"] == pytest.approx(660)

def test_first_worker_tree_run_is_priced_cold(tmp_path):
    x = make(tmp_path)
    cp, meta = bg_run_tests_cold_trees_1215(x)
    assert meta["predicted"] == pytest.approx(660)
    assert meta["predicted_from"] == cold_text("worker")
    assert "run_tests: first run in a fresh worker tree builds from scratch: predicted 660 s" in cp.err
    cp, meta = bg_run_tests_cold_trees_1215(x)
    assert meta["predicted"] == pytest.approx(300)

def test_worker_flag_tree_is_priced_cold(tmp_path):
    x = make(tmp_path)
    cp, meta = plain_bg(x, "--worker", "rev-T9")
    assert meta["predicted"] == pytest.approx(660)
    assert "fresh worker tree" in cp.err
    cp, meta = plain_bg(x)
    assert meta["predicted"] == pytest.approx(300)
    assert "builds from scratch" not in cp.err

def test_task_cold_factor_from_test_cmd_json(tmp_path):
    x = make(tmp_path, cold_factor=3)
    _cp, meta = bg_run_tests_cold_trees_1215(x, "--task", "T1")
    assert meta["predicted"] == pytest.approx(900)
    assert meta["predicted_from"] == cold_text("task", "3")

def test_non_isolated_stack_task_tree_is_priced_warm(tmp_path):
    x = make(tmp_path, isolate=False)
    cp, meta = bg_run_tests_cold_trees_1215(x, "--task", "T1")
    assert meta["predicted"] == pytest.approx(300)
    assert "builds from scratch" not in cp.err

def test_write_run_meta_names_the_tree_kind(tmp_path, monkeypatch):
    monkeypatch.setattr(run_tests, "predicted_length", lambda root, mode: (300.0, "median of 4 ledger runs"))
    got = run_tests.write_run_meta(tmp_path / "s.json", 1.0, "fast", 3600.0, tmp_path, 2.2, "task")
    assert got == (pytest.approx(660.0), "median of 4 ledger runs x 2.2, first build in a fresh task tree")
    got = run_tests.write_run_meta(tmp_path / "s.json", 1.0, "fast", 3600.0, tmp_path, 2.2)
    assert got[1].endswith("first build in a fresh mutation tree")

def test_cold_tree_plain_runs(tmp_path, monkeypatch):
    x = make(tmp_path)
    monkeypatch.chdir(x)
    ns = argparse.Namespace(mutate=None, task=None, worker=None, fast=None)
    assert run_tests.cold_tree(ns) == (1.0, None)
    ns.task = "T1"
    assert run_tests.cold_tree(ns) == (2.2, "task")
    (x / ".superlite/trees/T1").mkdir(parents=True)
    assert run_tests.cold_tree(ns) == (1.0, None)

def test_tools_row_names_task_and_worker_trees():
    starts = [i for i, ln in enumerate(TOOLS) if ln.startswith("| `run_tests` cold task and worker trees (#1215) |")]
    assert len(starts) == 1
    (mutation,) = [i for i, ln in enumerate(TOOLS) if ln.startswith("| `run_tests` mutation tree (#1178) |")]
    assert starts[0] > mutation
    line = TOOLS[starts[0]]
    assert line.endswith(" |")
    assert "`run_tests: first run in a fresh task tree builds from scratch: predicted N s (<source>)`" in line
    assert "measured: the same cold build as a mutation tree" in line


# ---- test_run_tests_collection
# run_tests: a test file that fails at collection is a failed test file with pytest's error text, never a crash (#196).
SCRIPTS_run_tests_collection = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_collection = "run_tests"

BROKEN = "import missing_mod_zzz\n\n\ndef test_a():\n    pass\n"

ERROR = "ModuleNotFoundError: No module named 'missing_mod_zzz'"

# what pytest writes for a collection error in the xunit2 family (its default): no `file` attribute, empty classname
XUNIT2 = ('<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest" errors="1" tests="1">'
          '<testcase classname="" name="tests.test_x" time="0.000"><error message="collection failure">'
          "ImportError while importing test module '/abs/tests/test_x.py'.\nTraceback:\n"
          "tests/test_x.py:1: in &lt;module&gt;\n    import missing_mod_zzz\n"
          f"E   {ERROR}</error></testcase></testsuite></testsuites>")

def rt_run_tests_collection(cwd, *args):
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_collection, *args], cwd=cwd, capture_output=True, text=True, timeout=120)

def summary_run_tests_collection(cwd):
    return json.loads((Path(cwd) / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))

def incidents(cwd):
    p = Path(cwd) / ".superlite" / "incidents.jsonl"
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] if p.exists() else []

def write_run_tests_collection(tmp_path, body, name="test_x.py"):
    (tmp_path / "tests").mkdir(exist_ok=True)
    (tmp_path / "tests" / name).write_text(body, encoding="utf-8")

def case(**attrs):
    return ET.Element("testcase", attrs)

def test_case_file_empty_classname_maps_the_name(tmp_path, monkeypatch):
    write_run_tests_collection(tmp_path, BROKEN)
    monkeypatch.chdir(tmp_path)
    assert run_tests.case_file(case(classname="", name="tests.test_x")) == "tests/test_x.py"

def test_case_file_empty_classname_never_crashes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert run_tests.case_file(case(classname="", name="tests.test_gone")) == "tests.test_gone"
    assert run_tests.case_file(case(classname="", name="")) == "unknown"
    assert run_tests.case_file(case()) == "unknown"

def test_parse_junit_xunit2_collection_error(tmp_path, monkeypatch):
    write_run_tests_collection(tmp_path, BROKEN)
    (tmp_path / "j.xml").write_text(XUNIT2, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    counts, failures, files = run_tests.parse_junit(tmp_path / "j.xml")
    assert (counts["passed"], counts["failed"]) == (0, 1)
    assert failures == [("tests/test_x.py", 1, f"tests.test_x: collection failure: {ERROR}")]
    assert files == {"tests/test_x.py": [0, 1]}

def test_full_run_reports_the_collection_error(tmp_path):
    """pytest stops with exit 2 on a collection error; its report names the file, so the run is red, not 'no results'."""
    write_run_tests_collection(tmp_path, BROKEN)
    write_run_tests_collection(tmp_path, "def test_ok():\n    pass\n", "test_ok.py")
    r = rt_run_tests_collection(tmp_path, "--full")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    s = summary_run_tests_collection(tmp_path)
    assert s["failed"] == 1 and "error" not in s, s
    assert s["failures"] == [f"tests/test_x.py::tests.test_x: collection failure: {ERROR}"]
    red = [e for e in incidents(tmp_path) if e["kind"] == "test-failure"]
    assert [(e["file"], e["line"]) for e in red] == [("tests/test_x.py", 1)]
    assert not [e for e in incidents(tmp_path) if e["kind"] == "no-result"]

def test_runner_command_xunit2_report_does_not_crash(tmp_path):
    """A test-cmd.json pytest command writes xunit2 (no `file` attribute): this crashed in case_file (#196)."""
    write_run_tests_collection(tmp_path, BROKEN)
    write_run_tests_collection(tmp_path, "def test_ok():\n    pass\n", "test_ok.py")
    (tmp_path / ".superlite").mkdir()
    cmd = f'"{sys.executable}" -m pytest tests -q -p no:cacheprovider --continue-on-collection-errors --junitxml={{junit}}'
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "custom", "test": cmd}), encoding="utf-8")
    r = rt_run_tests_collection(tmp_path, "--full")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    s = summary_run_tests_collection(tmp_path)
    assert (s["passed"], s["failed"]) == (1, 1), s
    assert f"tests/test_x.py::tests.test_x: collection failure: {ERROR}" in s["failures"]

def test_collection_error_keeps_the_task_incidents_open(tmp_path):
    """A file that no longer imports ran no test: its open failures are not 'passed on a later run'."""
    write_run_tests_collection(tmp_path, "def test_a():\n    assert 1 == 2\n")
    assert rt_run_tests_collection(tmp_path, "--fast", "tests/test_x.py", "--task", "T1").returncode == 1
    write_run_tests_collection(tmp_path, BROKEN)
    assert rt_run_tests_collection(tmp_path, "--fast", "tests/test_x.py", "--task", "T1").returncode == 1
    assert not [e for e in incidents(tmp_path) if e.get("resolution") == "fixed"], incidents(tmp_path)

def test_plain_interrupt_is_red(tmp_path):
    """Exit 2 without a collection error (pytest.exit, Ctrl-C) after a counted test is red and names the interrupt (#1491)."""
    write_run_tests_collection(tmp_path, "import pytest\n\n\ndef test_a():\n    pass\n\n\ndef test_b():\n    pytest.exit('halt', returncode=2)\n")
    r = rt_run_tests_collection(tmp_path, "--fast", "tests/test_x.py")
    assert r.returncode == 1, r.stdout + r.stderr
    s = summary_run_tests_collection(tmp_path)
    assert (s["passed"], s["failed"]) == (1, 1) and "error" not in s, s
    assert any("pytest interrupted (exit 2)" in f for f in s["failures"]), s
    assert [e["kind"] for e in incidents(tmp_path)] == ["test-failure"]


# ---- test_run_tests_command_1266
# run_tests: --command without --record exits 2 and runs nothing (#1266).
SCRIPTS_run_tests_command_1266 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

CMD = "touch ran.txt && echo '1 passed'"

def rt_run_tests_command_1266(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SUPERLITE_FLEET_", "SUPERLITE_STATE_DIR"))}
    env.update(SUPERLITE_HOME=str(Path(cwd) / "_home"), PYTHONIOENCODING="utf-8")
    cp = subprocess.run([sys.executable, str(ENTRY), "run_tests", *map(str, args)], cwd=cwd, capture_output=True,
                        text=True, env=env, timeout=120)
    cp.both = cp.stdout + cp.stderr
    return cp

@pytest.fixture
def proj_run_tests_command_1266(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "shell", "test": CMD, "test_file": CMD, "lock": False}), encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    return tmp_path

def nothing_ran(proj):
    sd = proj / ".superlite"
    return not (proj / "ran.txt").exists() and not (sd / "test-summary.json").exists() and not (sd / "progress.md").exists()

def test_full_command_without_record_exits_2_and_runs_nothing(proj_run_tests_command_1266):
    cp = rt_run_tests_command_1266(proj_run_tests_command_1266, "--full", "--command", "lockwrap")
    assert cp.returncode == 2
    assert cp.stderr.strip().splitlines() == [run_tests.COMMAND_NEEDS_RECORD]
    assert cp.stdout == ""
    assert nothing_ran(proj_run_tests_command_1266)

def test_background_full_command_starts_nothing(proj_run_tests_command_1266):
    cp = rt_run_tests_command_1266(proj_run_tests_command_1266, "--full", "--background", "--command", "lockwrap")
    assert cp.returncode == 2
    assert cp.stdout == ""
    assert nothing_ran(proj_run_tests_command_1266)

@pytest.mark.parametrize("argv", [["--fast", "tests/test_a.py", "--command", "x"], ["--wait", "--command", "x"],
                                  ["--base-skips", "--command", "x"]])
def test_fast_wait_and_base_skips_refuse_command_too(proj_run_tests_command_1266, argv):
    cp = rt_run_tests_command_1266(proj_run_tests_command_1266, *argv)
    assert cp.returncode == 2
    assert run_tests.COMMAND_NEEDS_RECORD in cp.stderr
    assert not (proj_run_tests_command_1266 / "ran.txt").exists()

def test_message_names_record_and_test_cmd_json():
    m = run_tests.COMMAND_NEEDS_RECORD
    assert m.startswith("run_tests: --command needs --record")
    assert "test-cmd.json" in m and '"test"' in m and "lock prefix" in m and "\n" not in m

def test_record_with_command_still_records(proj_run_tests_command_1266):
    cp = rt_run_tests_command_1266(proj_run_tests_command_1266, "--record", "--passed", "1", "--command", "x.sh")
    assert cp.returncode == 0, cp.both
    s = json.loads((proj_run_tests_command_1266 / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert s["recorded"] == "x.sh"

def test_record_task_command_keeps_old_message(proj_run_tests_command_1266):
    cp = rt_run_tests_command_1266(proj_run_tests_command_1266, "--record", "--task", "T1", "--command", "x")
    assert cp.returncode == 2
    assert "re-records Tn's reference files" in cp.stderr

def test_tools_md_names_the_wrapper():
    text = (Path(__file__).resolve().parents[2] / "docs" / "tools.md").read_text(encoding="utf-8")
    rows = [ln for ln in text.splitlines() if ln.startswith("| `run_tests` | ")]
    assert len(rows) == 1
    assert "`--command` without `--record` exits 2" in rows[0] and "#1266" in rows[0]

def test_wrapper_advice_names_test_file_which_a_fast_run_runs_instead(proj_run_tests_command_1266):
    cfg = {"language": "shell", "test": "touch full.txt && echo '1 passed'",
           "test_file": "touch fast.txt && echo '1 passed' {files}", "lock": False}
    (proj_run_tests_command_1266 / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    cp = rt_run_tests_command_1266(proj_run_tests_command_1266, "--fast", "tests/test_a.py")
    assert cp.returncode == 0, cp.both
    assert (proj_run_tests_command_1266 / "fast.txt").exists() and not (proj_run_tests_command_1266 / "full.txt").exists()
    text = (Path(__file__).resolve().parents[2] / "docs" / "tools.md").read_text(encoding="utf-8")
    clause = text.split("`--command` without `--record` exits 2", 1)[1].split("(#1266)", 1)[0]
    assert '"test_file"' in run_tests.COMMAND_NEEDS_RECORD
    assert "`test_file`" in clause


# ---- test_run_tests_destinations_598
# #598: run_tests runs one xcodebuild per destination, merges the results and warns about platforms a full run skipped.
def ran(tmp_path):
    log = tmp_path / "fake.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

def test_red_destination_named(tmp_path):
    project_run_tests_destinations_598(tmp_path, [MAC, IOS])
    cp = run_run_tests_destinations_598(tmp_path, "--full", red=True)
    assert cp.returncode == 1, cp.both
    assert "destination platform=macOS: exit 65" in " ".join(summary_run_tests_destinations_598(tmp_path)["failures"])
    assert ran(tmp_path) == [MAC, IOS]

def test_platform_warning_full_run(tmp_path):
    pkg = 'let package = Package(name: "P", platforms: [.iOS(.v17), .macOS(.v14)], targets: [])\n'
    project_run_tests_destinations_598(tmp_path, None, "xcodebuild test -scheme A -destination 'platform=iOS Simulator,name=iPhone 16'", package=pkg)
    cp = run_run_tests_destinations_598(tmp_path, "--full")
    assert "WARNING: Package.swift declares iOS, macOS" in cp.stderr, cp.both
    assert "macOS" in summary_run_tests_destinations_598(tmp_path)["warning"]
    started = run_run_tests_destinations_598(tmp_path, "--full", "--background")
    path = next(ln.split(" ", 1)[1] for ln in started.stdout.splitlines() if ln.startswith("summary: "))
    waited = run_run_tests_destinations_598(tmp_path, "--wait", path)
    assert waited.stderr.index("warning: ") < waited.stderr.index("tests (full)"), waited.both

def test_full_runs_every_destination(tmp_path):
    project_run_tests_destinations_598(tmp_path, [MAC, IOS])
    cp = run_run_tests_destinations_598(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert ran(tmp_path) == [MAC, IOS]
    assert "run_tests: destination platform=macOS" in (Path(summary_run_tests_destinations_598(tmp_path)["output"]).read_text(encoding="utf-8"))

def test_fast_runs_first_destination(tmp_path):
    project_run_tests_destinations_598(tmp_path, [MAC, IOS])
    (tmp_path / "FooTests.swift").write_text("import XCTest\n", encoding="utf-8")
    cp = run_run_tests_destinations_598(tmp_path, "--fast", "FooTests.swift")
    assert ran(tmp_path) == [MAC], cp.both

def test_destination_flag_overrides(tmp_path):
    project_run_tests_destinations_598(tmp_path, [MAC, IOS])
    run_run_tests_destinations_598(tmp_path, "--full", "--destination", IOS)
    assert ran(tmp_path) == [IOS]

def test_destination_all(tmp_path):
    project_run_tests_destinations_598(tmp_path, [MAC, IOS])
    (tmp_path / "FooTests.swift").write_text("import XCTest\n", encoding="utf-8")
    run_run_tests_destinations_598(tmp_path, "--fast", "FooTests.swift", "--destination", "all")
    assert ran(tmp_path) == [MAC, IOS]

def test_counts_summed(tmp_path):
    project_run_tests_destinations_598(tmp_path, [MAC, IOS])
    run_run_tests_destinations_598(tmp_path, "--full")
    assert summary_run_tests_destinations_598(tmp_path)["passed"] == 4

def test_non_xcodebuild_warns_runs_once(tmp_path):
    project_run_tests_destinations_598(tmp_path, [MAC, IOS], command="echo 'Executed 2 tests, with 0 failures (0 unexpected)' >> $FAKE_LOG")
    cp = run_run_tests_destinations_598(tmp_path, "--full")
    assert "destinations need an xcodebuild command; ran `" in cp.stderr, cp.both
    assert len(ran(tmp_path)) == 1

def test_no_warning_when_covered(tmp_path):
    pkg = 'let package = Package(name: "P", platforms: [.iOS(.v17), .macOS(.v14)], targets: [])\n'
    project_run_tests_destinations_598(tmp_path, [MAC, IOS], package=pkg)
    cp = run_run_tests_destinations_598(tmp_path, "--full")
    assert "WARNING" not in cp.stderr, cp.both
    assert "warning" not in summary_run_tests_destinations_598(tmp_path)

def test_child_env_ignores_outer_disk_floor(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "100000")
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", "x")
    env = child_env(tmp_path)
    assert (env["SUPERLITE_DISK_FLOOR_GB"], env["SUPERLITE_DISK_WARN_GB"], env["SUPERLITE_MACHINE_LIMIT"]) == ("0", "0", "0")
    assert env["SUPERLITE_HOME"] == str(tmp_path / "home") and env["SUPERLITE_USER_TEST_CMD"] == "x"


# ---- test_run_tests_disk_574
# run_tests: tree build path, busy reap, disk gate, ENOSPC (GitHub #574).
T = "/r/.superlite/trees/T1"

DD = "/r/.superlite/trees/T1/.build/DerivedData"

@pytest.mark.parametrize("cmd,want", [
    ("xcodebuild test -scheme App", f"xcodebuild -derivedDataPath {DD} test -scheme App"),
    ("set -o pipefail && xcodebuild test -scheme App | xcpretty", f"set -o pipefail && xcodebuild -derivedDataPath {DD} test -scheme App | xcpretty"),
    ("/usr/bin/xcodebuild test -xctestrun x.xctestrun", f"/usr/bin/xcodebuild -derivedDataPath {DD} test -xctestrun x.xctestrun"),
    ("xcodebuild -list; xcodebuild test -scheme A", f"xcodebuild -list; xcodebuild -derivedDataPath {DD} test -scheme A"),
    ("xcodebuild -list", "xcodebuild -list"),
    ("xcodebuild test -scheme App -derivedDataPath dd", "xcodebuild test -scheme App -derivedDataPath dd"),
    ("swift test", "swift test"),
    ("xcodebuildx test -scheme A", "xcodebuildx test -scheme A"),
    ("xcodebuild -version && xcodebuild test -scheme A", f"xcodebuild -version && xcodebuild -derivedDataPath {DD} test -scheme A"),
    ("xcodebuild -showsdks", "xcodebuild -showsdks"),
    ("xcodebuild build -scheme A -derivedDataPath x; xcodebuild test -scheme A", f"xcodebuild build -scheme A -derivedDataPath x; xcodebuild -derivedDataPath {DD} test -scheme A"),
])
def test_with_derived_data(cmd, want):
    assert rt.with_derived_data(cmd, T) == want

def test_with_derived_data_quotes_a_tree_with_spaces():
    assert rt.with_derived_data("xcodebuild test -scheme A", "/r s/T1") == "xcodebuild -derivedDataPath '/r s/T1/.build/DerivedData' test -scheme A"

def fake_xcodebuild(tmp_path):
    b = tmp_path / "bin"
    b.mkdir()
    x = b / "xcodebuild"
    x.write_text(f'#!/bin/sh\necho "$@" > "{tmp_path}/args.txt"\necho "{OUT}"\n', encoding="utf-8")
    x.chmod(0o755)
    return {"PATH": f"{b}{os.pathsep}{os.environ['PATH']}"}

def set_cmd_run_tests_disk_574(tmp_path, cmd):
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd}), encoding="utf-8")

def run_env(tmp_path, *args, env=None):
    e = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_STATE_DIR", "SUPERLITE_PROJECT_DIR", "CLAUDE_PROJECT_DIR")}  # the run's folder is the tmp cwd's (#1131)
    e.update(PYTHONIOENCODING="utf-8", **(env or {}))
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, *map(str, args)], capture_output=True, text=True, cwd=tmp_path, env=e, timeout=120)

def test_tree_run_builds_in_the_trees_derived_data(tmp_path):
    plan = setup(tmp_path)
    set_cmd_run_tests_disk_574(tmp_path, "xcodebuild test -scheme App")
    cp = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan, env=fake_xcodebuild(tmp_path))
    assert cp.returncode == 0, cp.stdout + cp.stderr
    args = (tmp_path / "args.txt").read_text(encoding="utf-8").split()
    tree = (tmp_path / ".superlite" / "trees" / "T1").resolve()
    assert args[0] == "-derivedDataPath" and Path(args[1]).resolve() == tree / ".build" / "DerivedData"
    assert args[2:] == ["test", "-scheme", "App"]
    assert "(removed with the tree)" in cp.stderr

def test_root_run_leaves_xcodebuild_unchanged(tmp_path):
    setup(tmp_path)
    set_cmd_run_tests_disk_574(tmp_path, "xcodebuild test -scheme App")
    cp = run_env(tmp_path, "--full", env=fake_xcodebuild(tmp_path))
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert (tmp_path / "args.txt").read_text(encoding="utf-8") == "test -scheme App\n"

def test_gate_refuses_below_the_floor(tmp_path):
    plan = setup(tmp_path)
    cp = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan, env={"SUPERLITE_DISK_FLOOR_GB": "999999", "SUPERLITE_DISK_WARN_GB": "1999999"})
    assert cp.returncode == 2
    assert "run_tests: disk: " in cp.stderr and "below the 999999 GB floor" in cp.stderr
    data = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert data["error"].startswith("disk: ")
    assert not (tmp_path / ".superlite" / "trees" / "T1").exists()

def test_gate_warns_below_the_warn_level(tmp_path):
    plan = setup(tmp_path)
    cp = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan, env={"SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "999999"})
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "run_tests: disk: WARNING: " in cp.stderr

def test_run_reaps_unneeded_trees_but_keeps_its_own(tmp_path):
    plan = setup(tmp_path)
    for k in ("T1", "T7", "worker-W3", "worker-W4"):
        trees.prepare(tmp_path, k, [])
    (tmp_path / ".superlite" / "progress.md").write_text("- commit T1 abcdef1234 t1\n- commit T7 abcdef1234 t7\n", encoding="utf-8")
    (tmp_path / ".superlite" / "fleet.json").write_text(json.dumps({"workers": {"W3": {"state": "stopped"}, "W4": {"state": "ready"}}}), encoding="utf-8")
    cp = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "run_tests: removed 2 tree(s) nothing needs: T7, worker-W3" in cp.stderr
    base = tmp_path / ".superlite" / "trees"
    assert (base / "T1").is_dir() and (base / "worker-W4").is_dir()
    assert not (base / "T7").exists() and not (base / "worker-W3").exists()

def test_enospc_is_a_clear_exit_without_traceback(tmp_path, monkeypatch, capsys):
    (tmp_path / ".superlite").mkdir()
    monkeypatch.chdir(tmp_path)

    def boom(a):
        raise OSError(errno.ENOSPC, "No space left on device", "/x/test-summary.json")

    def full(*_a, **_k):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(rt, "run", boom)
    monkeypatch.setattr(rt, "write_summary", full)
    assert rt.main(["--full"]) == 2
    err = capsys.readouterr().err
    assert "run_tests: disk full (ENOSPC): No space left on device: /x/test-summary.json; run sl trees clean and free space, then rerun" in err
    assert "Traceback" not in err

def test_tree_is_busy_from_prepare_to_the_end_of_the_run(tmp_path, monkeypatch):
    plan = setup(tmp_path)
    seen = {}
    real = trees.prepare

    def prepare(root, key, owns):
        seen["in_prepare"] = trees.is_busy(root, key)
        return real(root, key, owns)

    monkeypatch.setattr(trees, "prepare", prepare)
    monkeypatch.chdir(tmp_path)
    marks = tmp_path / "marks.txt"
    cmd = f"{sys.executable} -c \"import glob;open('{marks}','w').write(str(len(glob.glob('{tmp_path}/.superlite/trees/T1.busy.*'))));print('{OUT}')\""
    set_cmd_run_tests_disk_574(tmp_path, cmd)
    assert rt.main(["--full", "--task", "T1", "--plan", str(plan)]) == 0
    assert seen["in_prepare"] is True
    assert marks.read_text(encoding="utf-8") == "1"
    assert not trees.is_busy(tmp_path, "T1")

def orphan(tmp_path):
    home = tmp_path / "dd"
    folder = home / "App-abc"
    folder.mkdir(parents=True)
    (folder / "info.plist").write_bytes(plistlib.dumps({"WorkspacePath": str(tmp_path / ".superlite" / "trees" / "T9" / "App.xcodeproj")}))
    (folder / "x.bin").write_text("x" * 100, encoding="utf-8")
    return home, folder

def test_gate_sweeps_before_it_refuses(tmp_path):
    plan = setup(tmp_path)
    home, folder = orphan(tmp_path)
    cp = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan, env={"SUPERLITE_DISK_FLOOR_GB": "999999", "SUPERLITE_DISK_WARN_GB": "1999999", "SUPERLITE_DERIVED_DATA_HOME": str(home)})
    assert cp.returncode == 2
    assert "below the 999999 GB floor" in cp.stderr
    assert not folder.exists()

def test_no_sweep_when_the_disk_is_fine(tmp_path):
    plan = setup(tmp_path)
    home, folder = orphan(tmp_path)
    cp = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan, env={"SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0", "SUPERLITE_DERIVED_DATA_HOME": str(home)})
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert folder.exists()

def test_tree_setup_builds_in_the_trees_derived_data(tmp_path):
    plan = setup(tmp_path)
    x = fake_xcodebuild(tmp_path)
    (tmp_path / "bin" / "xcodebuild").write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/args.txt"\necho "{OUT}"\n', encoding="utf-8")
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": "xcodebuild test -scheme App", "test_file": "xcodebuild test -scheme App", "setup": "xcodebuild build-for-testing -scheme App"}), encoding="utf-8")
    cp = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan, env=x)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    lines = (tmp_path / "args.txt").read_text(encoding="utf-8").splitlines()
    tree = (tmp_path / ".superlite" / "trees" / "T1").resolve()
    assert lines[0].startswith("-derivedDataPath ") and lines[0].split()[1].endswith(".build/DerivedData")
    assert Path(lines[0].split()[1]).resolve() == tree / ".build" / "DerivedData"
    assert lines[0].split()[2] == "build-for-testing"


# ---- test_run_tests_dropped_lock_714
# #714: a --fast run whose paths are dropped runs the whole command, so it takes the full-run gate.
pytestmark_run_tests_dropped_lock_714 = pytest.mark.skipif(os.name == "nt", reason="flock is POSIX only")

RUN_TESTS_run_tests_dropped_lock_714 = "run_tests"

NOTE = "--fast paths not passed, .superlite/test-cmd.json has no {files}"

SEEN = 'printf "%s" "${SUPERLITE_FULL_SUITE_LOCK:-none}" > lock.txt\n'

HOLDER_run_tests_dropped_lock_714 = r'''
import fcntl, json, os, sys, time
p = sys.argv[1]
os.makedirs(os.path.dirname(p), exist_ok=True)
fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX)
os.ftruncate(fd, 0)
os.write(fd, json.dumps({"pid": os.getpid(), "root": "/elsewhere", "task": None, "started": time.time() - 60}).encode())
print("held", flush=True)
time.sleep(60)
'''

def run_run_tests_dropped_lock_714(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), PYTHONIOENCODING="utf-8")
    sl = tmp_path / ".superlite"
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_dropped_lock_714, "--log", str(sl / "incidents.jsonl"), "--ledger", str(sl / "ledger.md"),
                         "--summary", str(sl / "test-summary.json"), *map(str, args)],
                        capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)
    cp.both = cp.stdout + cp.stderr
    return cp

def project_run_tests_dropped_lock_714(tmp_path, cfg):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "shell", **cfg}), encoding="utf-8")
    (tmp_path / "all.sh").write_text(SEEN + 'echo "3 passed"\n', encoding="utf-8")
    (tmp_path / "run.sh").write_text(SEEN + 'echo "$# passed"\n', encoding="utf-8")
    (tmp_path / "a.sh").write_text("exit 0\n", encoding="utf-8")

def hold_run_tests_dropped_lock_714(tmp_path):
    lock = tmp_path / "home" / "locks" / "full-suite-shell.lock"
    proc = subprocess.Popen([sys.executable, "-c", HOLDER_run_tests_dropped_lock_714, str(lock)], stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "held"
    return proc

def held_run(tmp_path, *args):
    proc = hold_run_tests_dropped_lock_714(tmp_path)
    try:
        return run_run_tests_dropped_lock_714(tmp_path, *args)
    finally:
        stop(proc)

def seen(tmp_path):
    return (tmp_path / "lock.txt").read_text(encoding="utf-8")

@_marks(pytestmark_run_tests_dropped_lock_714)
def test_dropped_fast_run_holds_the_full_suite_lock(tmp_path):
    project_run_tests_dropped_lock_714(tmp_path, {"test": "bash all.sh"})
    cp = run_run_tests_dropped_lock_714(tmp_path, "--fast", "a.sh")
    assert cp.returncode == 0, cp.both
    assert seen(tmp_path).isdigit(), cp.both
    data = summary(tmp_path)
    assert data["mode"] == "fast"
    assert data["passed"] == 3
    assert data["paths_dropped"] == NOTE

@_marks(pytestmark_run_tests_dropped_lock_714)
def test_dropped_fast_run_waits_for_a_held_lock(tmp_path):
    project_run_tests_dropped_lock_714(tmp_path, {"test": "bash all.sh"})
    cp = held_run(tmp_path, "--fast", "a.sh", "--lock-wait", "1")
    assert cp.returncode == 2, cp.both
    assert "waiting for the shell full-suite lock" in cp.stderr
    assert "full-suite lock: still held" in cp.stderr
    assert not (tmp_path / "lock.txt").exists()
    data = summary(tmp_path)
    assert data["mode"] == "fast"
    assert data["paths_dropped"] == NOTE
    assert data["error"].startswith("full-suite lock: still held")

@_marks(pytestmark_run_tests_dropped_lock_714)
def test_dropped_fast_run_with_lock_false_runs_beside_a_holder(tmp_path):
    project_run_tests_dropped_lock_714(tmp_path, {"test": "bash all.sh", "lock": False})
    cp = held_run(tmp_path, "--fast", "a.sh", "--lock-wait", "1")
    assert cp.returncode == 0, cp.both
    assert 'no full-suite lock: test-cmd.json sets "lock": false' in cp.stderr
    assert "waiting for" not in cp.stderr
    assert seen(tmp_path) == "none"
    assert summary(tmp_path)["passed"] == 3

@_marks(pytestmark_run_tests_dropped_lock_714)
def test_fast_run_that_passes_its_paths_takes_no_lock(tmp_path):
    project_run_tests_dropped_lock_714(tmp_path, {"test": "bash all.sh", "test_file": "bash run.sh {files}"})
    cp = held_run(tmp_path, "--fast", "a.sh", "--lock-wait", "1")
    assert cp.returncode == 0, cp.both
    assert "waiting for" not in cp.stderr
    assert seen(tmp_path) == "none"
    assert summary(tmp_path)["passed"] == 1

@_marks(pytestmark_run_tests_dropped_lock_714)
def test_dropped_run_narrowed_by_passthrough_takes_no_lock(tmp_path):
    project_run_tests_dropped_lock_714(tmp_path, {"test": "bash all.sh"})
    cp = held_run(tmp_path, "--fast", "a.sh", "--lock-wait", "1", "--", "extra")
    assert cp.returncode == 0, cp.both
    assert "waiting for" not in cp.stderr
    assert seen(tmp_path) == "none"
    assert summary(tmp_path)["paths_dropped"] == NOTE


# ---- test_run_tests_env_args_598
# #598: run_tests --env K=V and pass-through args after `--` reach the test command.
def test_with_args_xcodebuild_pipe():
    assert run_tests.with_args("xcodebuild test -scheme A | xcpretty", ["-test-iterations", "3"]) == "xcodebuild test -scheme A -test-iterations 3 | xcpretty"

def test_with_args_after_cd():
    assert run_tests.with_args("cd P && swift test", ["--parallel"]) == "cd P && swift test --parallel"

def test_with_args_quotes_and_empty():
    assert run_tests.with_args("npm test", ["--", "-t", "a b"]) == "npm test -- -t 'a b'"
    assert run_tests.with_args("x", []) == "x"

def test_with_args_before_first_pipe():
    assert run_tests.with_args("make test | tee out || true", ["-j2"]) == "make test -j2 | tee out || true"

def test_env_reaches_test_command(tmp_path):
    project_run_tests_env_args_598(tmp_path)
    cp = run_run_tests_env_args_598(tmp_path, "--full", "--env", "FOO=bar")
    assert cp.returncode == 0, cp.both
    assert read_run_tests_env_args_598(tmp_path, "env.txt") == "FOO=bar"

def test_env_overrides_config_env(tmp_path):
    project_run_tests_env_args_598(tmp_path, cfg_env={"FOO": "cfg"})
    assert run_run_tests_env_args_598(tmp_path, "--full").returncode == 0
    assert read_run_tests_env_args_598(tmp_path, "env.txt") == "FOO=cfg"
    assert run_run_tests_env_args_598(tmp_path, "--full", "--env", "FOO=cli").returncode == 0
    assert read_run_tests_env_args_598(tmp_path, "env.txt") == "FOO=cli"

def test_env_bad_value_exit_2(tmp_path):
    project_run_tests_env_args_598(tmp_path)
    cp = run_run_tests_env_args_598(tmp_path, "--full", "--env", "NOVALUE")
    assert cp.returncode == 2
    assert "--env needs K=V, got NOVALUE" in cp.both

def test_passthrough_appended_to_command(tmp_path):
    project_run_tests_env_args_598(tmp_path)
    cp = run_run_tests_env_args_598(tmp_path, "--full", "--", "--flag", "a b")
    assert cp.returncode == 0, cp.both
    assert read_run_tests_env_args_598(tmp_path, "args.txt") == "--flag a b"

def test_passthrough_makes_run_fast(tmp_path):
    project_run_tests_env_args_598(tmp_path)
    assert run_run_tests_env_args_598(tmp_path, "--full", "--", "-k", "x").returncode == 0
    assert summary_run_tests_env_args_598(tmp_path)["mode"] == "fast"

def test_passthrough_with_wait_refused(tmp_path):
    project_run_tests_env_args_598(tmp_path)
    cp = run_run_tests_env_args_598(tmp_path, "--wait", "--", "-x")
    assert cp.returncode == 2
    assert "pass-through args (after --) need a test run" in cp.both

def test_passthrough_to_pytest(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_one():\n    pass\n\n\ndef test_two():\n    pass\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    cp = run_run_tests_env_args_598(tmp_path, "--fast", "tests/test_a.py", "--", "-k", "one")
    assert cp.returncode == 0, cp.both
    s = summary_run_tests_env_args_598(tmp_path)
    assert (s["passed"], s["mode"]) == (1, "fast")

def test_passthrough_background_keeps_args(tmp_path):
    project_run_tests_env_args_598(tmp_path)
    cp = run_run_tests_env_args_598(tmp_path, "--fast", "tests/test_x.py", "--background", "--", "--flag")
    assert cp.returncode == 0, cp.both
    wait = cp.stdout.strip().splitlines()[-1].split()[-1]
    done = run_run_tests_env_args_598(tmp_path, "--wait", wait)
    assert done.returncode == 0, done.both
    seen = read_run_tests_env_args_598(tmp_path, "args.txt")
    assert "--flag" in seen
    assert "--summary" not in seen and "--run-id" not in seen

def test_helper_env_pins_disk_guard(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "100000")
    monkeypatch.setenv("SUPERLITE_OTHER", "x")
    env = child_env_run_tests_env_args_598(tmp_path)
    assert env["SUPERLITE_DISK_FLOOR_GB"] == "0" and env["SUPERLITE_DISK_WARN_GB"] == "0"
    assert env["SUPERLITE_MACHINE_LIMIT"] == "0" and "SUPERLITE_OTHER" not in env
    assert env["SUPERLITE_HOME"]


# ---- test_run_tests_env_remote_1405
# #1405: run_tests --env reaches a `maxapp remote` test command as a prefix of its quoted remote command; one it cannot reach exits 2; a local command keeps today's behaviour.
SCRIPTS_run_tests_env_remote_1405 = ROOT / "skills" / "subagent-driven-development" / "scripts"

NEEDS_K = '''import os

import pytest


@pytest.mark.skipif(os.environ.get("FAKE_K") != "v 1", reason="needs FAKE_K")
def test_needs_k():
    pass


def test_plain():
    pass
'''

FAKE_MAXAPP_run_tests_env_remote_1405 = '''#!/bin/sh
# a fake `maxapp remote`: logs its words, then runs its last word without FAKE_K, as a remote host would
for w in "$@"; do printf '%s\\n' "$w" >> "$FAKE_LOG"; done
[ "$1" = remote ] || exit 9
for w in "$@"; do last="$w"; done
exec env -u FAKE_K sh -c "$last"
'''

FULL_run_tests_env_remote_1405 = {"mode": "full", "started": 1763560000.5, "passed": 1, "failed": 0, "skipped": 1, "skipped_tests": ["tests/test_k.py::test_needs_k"]}

def git_run_tests_env_remote_1405(repo, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    r = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()

def make_repo_run_tests_env_remote_1405(tmp_path, test):
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (repo / "tests" / "test_k.py").write_text(NEEDS_K, encoding="utf-8")
    sd = repo / ".superlite"
    sd.mkdir()
    cmd = {"language": "python", "test": test, "test_file": f"{sys.executable} -m pytest {{files}} -q -p no:cacheprovider -o junit_family=xunit1 --junitxml={{junit}}", "junit": "{junit}", "lock": False}
    (sd / "test-cmd.json").write_text(json.dumps(cmd), encoding="utf-8")
    git_run_tests_env_remote_1405(repo, "init", "-q", "-b", "main")
    git_run_tests_env_remote_1405(repo, "add", "-A")
    git_run_tests_env_remote_1405(repo, "commit", "-q", "-m", "base")
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "maxapp"
    fake.write_text(FAKE_MAXAPP_run_tests_env_remote_1405, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return repo, tmp_path / "maxapp.log"

def with_base_run(repo):
    sd = repo / ".superlite"
    base = git_run_tests_env_remote_1405(repo, "rev-parse", "HEAD")
    (sd / "checkpoints.json").write_text(json.dumps({"base": base, "entries": []}), encoding="utf-8")
    (repo / "README.md").write_text("change\n", encoding="utf-8")
    git_run_tests_env_remote_1405(repo, "add", "README.md")
    git_run_tests_env_remote_1405(repo, "commit", "-q", "-m", "change")
    (sd / "test-summary-full.json").write_text(json.dumps(FULL_run_tests_env_remote_1405), encoding="utf-8")

def rt_run_tests_env_remote_1405(repo, log, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "FAKE_K")}
    env.update(DISK_FREE)
    env["SUPERLITE_SHIP_TOOL"] = "maxapp"
    env["PATH"] = f"{log.parent / 'bin'}{os.pathsep}{env.get('PATH', '')}"
    env["FAKE_LOG"] = str(log)
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *args], cwd=repo, capture_output=True, text=True, timeout=180, env=env)

def summary_run_tests_env_remote_1405(repo, name="test-summary.json"):
    return json.loads((repo / ".superlite" / name).read_text(encoding="utf-8"))

def words(log):
    return log.read_text(encoding="utf-8").splitlines()

@pytest.mark.parametrize("command, env, expected", [
    ("maxapp remote --timeout 40 'uv run pytest tests -q'", {"SUPERLITE_REAL": "1"}, "maxapp remote --timeout 40 'SUPERLITE_REAL=1 uv run pytest tests -q'"),
    ("maxapp remote --timeout 40 'cd sub && pytest -q'", {"K": "1"}, "maxapp remote --timeout 40 'export K=1; cd sub && pytest -q'"),
    ("maxapp remote '! pytest'", {"K": "1"}, "maxapp remote 'export K=1; ! pytest'"),
    ("maxapp remote 'pytest a\npytest b'", {"K": "1"}, "maxapp remote 'export K=1; pytest a\npytest b'"),
    ('maxapp remote "pytest $HOME"', {"K": "1"}, "maxapp remote 'K=1 '\"pytest $HOME\""),
    ("maxapp remote pytest", {"K": "1"}, "maxapp remote 'K=1 'pytest"),
    ("X=1 maxapp remote --host mini --no-cache --fetch r.xml -- 'pytest -q'", {"K": "1", "L": "2"}, "X=1 maxapp remote --host mini --no-cache --fetch r.xml -- 'K=1 L=2 pytest -q'"),
])
def test_remote_env_rewrites_the_command_word(command, env, expected):
    assert run_tests.remote_env(command, env) == (expected, "")

def test_remote_env_quotes_values():
    out, why = run_tests.remote_env("maxapp remote --timeout 40 'pytest'", {"A": "x y", "B": "it's"})
    assert why == ""
    word = shlex.split(out)[-1]
    assert word == "A='x y' B='it'\"'\"'s' pytest"
    shown = subprocess.run(["sh", "-c", word.replace(" pytest", " env")], capture_output=True, text=True).stdout.splitlines()
    assert "A=x y" in shown and "B=it's" in shown

def test_remote_env_refuses_no_command_word():
    command = "maxapp remote --timeout 40"
    assert run_tests.remote_env(command, {"SUPERLITE_REAL": "1"}) == (command, (
        "--env SUPERLITE_REAL cannot reach the maxapp remote command: it has no command word, so maxapp runs the .maxapp ci command; "
        "give test-cmd.json the form maxapp remote [options] '<command>' so run_tests prefixes SUPERLITE_REAL=1 to it, "
        "or run maxapp remote [options] 'SUPERLITE_REAL=1 <command>' yourself (#1405)"))

def test_remote_env_refuses_several_words():
    out, why = run_tests.remote_env("maxapp remote --timeout 40 uv run pytest", {"A": "1", "B": "x y"})
    assert out == "maxapp remote --timeout 40 uv run pytest"
    assert why.startswith("--env A, B cannot reach the maxapp remote command: its command is 3 words, not one quoted word; ")
    assert "so run_tests prefixes A=1 B='x y' to it" in why

def test_remote_env_leaves_local_commands():
    assert run_tests.remote_env("uv run pytest", {"K": "1"}) == ("uv run pytest", "")
    assert run_tests.remote_env("cd x && maxapp remote 'pytest'", {"K": "1"}) == ("cd x && maxapp remote 'pytest'", "")
    assert run_tests.remote_env("maxapp remote 'pytest'", {}) == ("maxapp remote 'pytest'", "")

def test_full_run_env_reaches_the_remote_command(tmp_path):
    repo, log = make_repo_run_tests_env_remote_1405(tmp_path, f"maxapp remote --timeout 40 '{PYTEST}'")
    r = rt_run_tests_env_remote_1405(repo, log, "--full", "--env", "FAKE_K=v 1")
    assert r.returncode == 0, r.stdout + r.stderr
    s = summary_run_tests_env_remote_1405(repo)
    assert (s["passed"], s["skipped"]) == (2, 0)
    assert words(log) == ["remote", "--timeout", "40", f"FAKE_K='v 1' {PYTEST}"]
    assert "run_tests: --env FAKE_K goes into the maxapp remote command as a prefix (#1405)" in r.stderr

def test_full_run_without_env_skips_on_the_remote_host(tmp_path):
    repo, log = make_repo_run_tests_env_remote_1405(tmp_path, f"maxapp remote --timeout 40 '{PYTEST}'")
    r = rt_run_tests_env_remote_1405(repo, log, "--full")
    assert r.returncode == 0, r.stdout + r.stderr
    s = summary_run_tests_env_remote_1405(repo)
    assert (s["passed"], s["skipped"]) == (1, 1)
    assert words(log) == ["remote", "--timeout", "40", PYTEST]
    assert "goes into the maxapp remote command" not in r.stderr

def test_remote_command_without_a_word_exits_2_and_runs_nothing(tmp_path):
    repo, log = make_repo_run_tests_env_remote_1405(tmp_path, "maxapp remote --timeout 40")
    r = rt_run_tests_env_remote_1405(repo, log, "--full", "--env", "FAKE_K=1")
    assert r.returncode == 2, r.stdout + r.stderr
    assert "run_tests: --env FAKE_K cannot reach the maxapp remote command: it has no command word" in r.stderr
    assert "or run maxapp remote [options] 'FAKE_K=1 <command>' yourself (#1405)" in r.stderr
    assert not log.exists()

def test_local_command_keeps_the_env_and_its_text(tmp_path):
    repo, log = make_repo_run_tests_env_remote_1405(tmp_path, PYTEST)
    r = rt_run_tests_env_remote_1405(repo, log, "--full", "--env", "FAKE_K=v 1")
    assert r.returncode == 0, r.stdout + r.stderr
    s = summary_run_tests_env_remote_1405(repo)
    assert (s["passed"], s["skipped"]) == (2, 0)
    assert "maxapp remote" not in r.stderr
    assert not log.exists()

def test_base_skips_passes_env_to_the_remote_rerun(tmp_path):
    repo, log = make_repo_run_tests_env_remote_1405(tmp_path, f"maxapp remote --timeout 40 '{PYTEST}'")
    with_base_run(repo)
    r = rt_run_tests_env_remote_1405(repo, log, "--base-skips", "--env", "FAKE_K=v 1")
    assert r.returncode == 0, r.stdout + r.stderr
    s = summary_run_tests_env_remote_1405(repo, "test-summary-base.json")
    assert s["host"] == "remote"
    assert s["skipped_tests"] == []
    assert words(log)[-1].startswith("FAKE_K='v 1' ")

def test_base_skips_passes_env_to_a_local_base_run(tmp_path):
    repo, log = make_repo_run_tests_env_remote_1405(tmp_path, PYTEST)
    with_base_run(repo)
    r = rt_run_tests_env_remote_1405(repo, log, "--base-skips")
    assert r.returncode == 0, r.stdout + r.stderr
    assert summary_run_tests_env_remote_1405(repo, "test-summary-base.json")["skipped_tests"] == ["tests/test_k.py::test_needs_k"]
    r = rt_run_tests_env_remote_1405(repo, log, "--base-skips", "--env", "FAKE_K=v 1")
    assert r.returncode == 0, r.stdout + r.stderr
    s = summary_run_tests_env_remote_1405(repo, "test-summary-base.json")
    assert s["host"] == "local"
    assert s["skipped_tests"] == []
    assert not log.exists()

def test_full_run_with_env_takes_no_stamp_hit(tmp_path, monkeypatch):
    repo, _log = make_repo_run_tests_env_remote_1405(tmp_path, PYTEST)
    calls = []

    def hit(a, spec, label):
        calls.append(label)
        return 7

    monkeypatch.setattr(run_tests, "stamp_hit", hit)
    for key in [k for k in os.environ if k.startswith("SUPERLITE_") or k == "FAKE_K"]:
        monkeypatch.delenv(key)
    for k, v in DISK_FREE.items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(repo)
    assert run_tests.main(["--full"]) == 7
    assert calls == ["full"]
    assert run_tests.main(["--full", "--env", "FAKE_K=v 1"]) == 0
    assert calls == ["full"]
    s = summary_run_tests_env_remote_1405(repo)
    assert (s["passed"], s["skipped"]) == (2, 0)

def test_docs_name_the_remote_prefix():
    doc = " ".join(run_tests.__doc__.split())
    assert "`--env K=V` also reaches a `maxapp remote` test command (test, test_file, the --base-skips rerun)" in doc
    assert "takes no maxapp test stamp, and `--base-skips` passes `--env` to its base run (#1405)" in doc
    shown = subprocess.run([sys.executable, str(ENTRY), "run_tests", "--help"], capture_output=True, text=True).stdout
    assert "a ship tool remote command gets it as a prefix of its quoted remote command" in " ".join(shown.split())

@pytest.mark.parametrize("word", ["echo $K", "echo ${K}", 'echo "${K:-x}"', "echo ${#K}"])
def test_remote_env_exports_before_a_command_that_expands_the_key(word):
    out, why = run_tests.remote_env(f"maxapp remote {shlex.quote(word)}", {"K": "1"})
    assert why == ""
    assert shlex.split(out)[-1] == f"export K=1; {word}"

def test_remote_env_keeps_the_prefix_for_another_variable():
    assert run_tests.remote_env("maxapp remote 'echo $KEY'", {"K": "1"}) == ("maxapp remote 'K=1 echo $KEY'", "")

@pytest.mark.parametrize("mode", ["--full", "--base-skips"])
def test_remote_env_value_is_not_path_rewritten(tmp_path, mode):
    repo, log = make_repo_run_tests_env_remote_1405(tmp_path, f"maxapp remote --timeout 40 '{PYTEST}'")
    with_base_run(repo)
    r = rt_run_tests_env_remote_1405(repo, log, mode, "--env", "FAKE_K=v 1", "--env", "OTHER={junit} .superlite/x")
    assert r.returncode == 0, r.stdout + r.stderr
    assert words(log)[-1].startswith("FAKE_K='v 1' OTHER='{junit} .superlite/x' ")


# ---- test_run_tests_env_verdict_1413
# #1413: an --env full run is no suite verdict: mode env, no unit stamp, no test-summary-full.json, a result-line clause.
SCRIPTS_run_tests_env_verdict_1413 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

NOTE_run_tests_env_verdict_1413 = "run_tests: --env K: not the suite verdict (no unit stamp, no test-summary-full.json) (#1413)"

def summary_run_tests_env_verdict_1413(proj, name="test-summary.json"):
    return json.loads((proj / ".superlite" / name).read_text(encoding="utf-8"))

def test_env_keys_names_the_callers_keys():
    assert run_tests.env_keys(argparse.Namespace(env=["A=1", "B=2", "A=3"], record=False)) == ["A", "B"]
    assert run_tests.env_keys(argparse.Namespace(env=["SNAPSHOT_TESTING_RECORD=all"], record=True)) == []
    assert run_tests.env_keys(argparse.Namespace(env=[], record=False)) == []
    assert run_tests.ENV_MODE == "env"

def test_summary_line_env_clause():
    assert run_tests.summary_line({"mode": "env", "env": ["SUPERLITE_REAL"], "passed": 5, "failed": 0, "skipped": 297}) == \
        "tests (env): 5 passed, 0 failed, 297 skipped; --env SUPERLITE_REAL: not the suite verdict"
    assert run_tests.summary_line({"mode": "full", "passed": 5, "failed": 0, "skipped": 12}) == "tests (full): 5 passed, 0 failed, 12 skipped"
    assert run_tests.summary_line({"mode": "fast", "env": ["K"], "passed": 1, "failed": 0}) == "tests (fast): 1 passed, 0 failed"
    two = run_tests.summary_line({"mode": "env", "env": ["A", "B"], "passed": 1, "failed": 0})
    assert two.endswith("; --env A, B: not the suite verdict")
    both = run_tests.summary_line({"mode": "env", "env": ["A"], "passed": 0, "failed": 1, "error": "boom"})
    assert both.index("not the suite verdict") < both.index("; error: boom")

def test_full_run_with_env_writes_mode_env_and_no_full_copy(tmp_path):
    _, proj = make_repo_run_tests_unit_stamp(tmp_path)
    cp = rt_run_tests_unit_stamp(proj, "--full", "--env", "K=1")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    data = summary_run_tests_env_verdict_1413(proj)
    assert data["mode"] == "env" and data["env"] == ["K"]
    assert not (proj / ".superlite" / "test-summary-full.json").exists()
    ledger = next(p for p in (proj / ".superlite").glob("progress.md"))
    assert any(ln.startswith("- tests env passed=1") for ln in ledger.read_text(encoding="utf-8").splitlines())
    assert NOTE_run_tests_env_verdict_1413 in cp.stderr

def test_full_run_with_env_takes_no_unit_stamp(tmp_path):
    _, proj = make_repo_run_tests_unit_stamp(tmp_path)
    cp = rt_run_tests_unit_stamp(proj, "--full", "--env", "K=1")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "unit layer stamped" not in cp.stderr
    assert unit_line(proj).startswith("unit stale")
    assert rt_run_tests_unit_stamp(proj, "--full").returncode == 0
    assert unit_line(proj).startswith("unit green")

def test_config_env_full_run_still_counts(tmp_path):
    _, proj = make_repo_run_tests_unit_stamp(tmp_path)
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(
        {"language": "python", "test": f"{sys.executable} -m pytest tests -q -p no:cacheprovider", "env": {"CFG": "x"}}), encoding="utf-8")
    cp = rt_run_tests_unit_stamp(proj, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    data = summary_run_tests_env_verdict_1413(proj)
    assert data["mode"] == "full" and "env" not in data
    assert (proj / ".superlite" / "test-summary-full.json").exists()

def test_background_env_full_run_pointer_and_wait_line(tmp_path):
    _, proj = make_repo_run_tests_unit_stamp(tmp_path)
    cp = rt_run_tests_unit_stamp(proj, "--full", "--background", "--env", "K=1")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    path = re.search(r"^summary: (.+)$", cp.stdout, re.M).group(1).strip()
    ptr = json.loads(run_tests.pointer_path(proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert ptr["mode"] == "env"
    w = rt_run_tests_unit_stamp(proj, "--wait", path)
    assert w.returncode == 0, w.stdout + w.stderr
    last = [ln for ln in (w.stdout + w.stderr).splitlines() if ln.startswith("tests")][-1]
    assert last.endswith("; --env K: not the suite verdict")

def open_failure(proj):
    entry = {"file": "tests/x.py", "line": 1, "context": "boom", "kind": "test-failure", "resolution": "open",
             "agent": "run_tests", "epoch": 1.0}
    (proj / ".superlite" / "incidents.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")

def entries(proj):
    p = proj / ".superlite" / "incidents.jsonl"
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]

def test_green_env_full_run_closes_no_failure(tmp_path):
    _, proj = make_repo_run_tests_unit_stamp(tmp_path)
    open_failure(proj)
    assert rt_run_tests_unit_stamp(proj, "--full", "--env", "K=1").returncode == 0
    assert not any(e.get("context") == "fixed: the full suite passed" for e in entries(proj))
    assert rt_run_tests_unit_stamp(proj, "--full").returncode == 0
    assert any(e.get("context") == "fixed: the full suite passed" for e in entries(proj))

def test_base_skips_picks_the_env_run():
    runs = [{"mode": "full", "id": "B"}, {"mode": "env", "id": "A"}, {"mode": "env", "id": "E", "error": "x"}]
    assert run_tests.full_for_base(runs, True)["id"] == "A"
    assert run_tests.full_for_base(runs, False)["id"] == "B"
    assert run_tests.full_for_base([{"mode": "env"}], False) is None

def test_background_env_run_keeps_the_full_prediction(tmp_path):
    _, proj = make_repo_run_tests_unit_stamp(tmp_path)
    cp = rt_run_tests_unit_stamp(proj, "--full", "--background", "--env", "K=1")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    path = re.search(r"^summary: (.+)$", cp.stdout, re.M).group(1).strip()
    meta = json.loads(Path(path).with_suffix(".meta").read_text(encoding="utf-8"))
    assert rt_run_tests_unit_stamp(proj, "--wait", path).returncode == 0
    assert meta["mode"] == "full"  # predicted_length knows full and fast only

@pytest.mark.skipif(os.name == "nt", reason="kills the run with a POSIX shell")
def test_dead_background_env_run_is_no_full_summary(tmp_path):
    _, proj = make_repo_run_tests_unit_stamp(tmp_path)
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(
        {"language": "shell", "test": "kill -9 $PPID", "lock": False}), encoding="utf-8")
    cp = rt_run_tests_unit_stamp(proj, "--full", "--background", "--env", "K=1")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    path = re.search(r"^summary: (.+)$", cp.stdout, re.M).group(1).strip()
    w = rt_run_tests_unit_stamp(proj, "--wait", path)
    assert "ended without a summary" in w.stderr, w.stdout + w.stderr
    for data in (json.loads(Path(path).read_text(encoding="utf-8")), summary_run_tests_env_verdict_1413(proj)):
        assert data["mode"] == "env" and data["env"] == ["K"]


# ---- test_run_tests_exit_paths
# Every run_tests exit path writes a summary and names its error (GitHub #330).
ZERO = "0 0 0 0.0"

def pytest_project(tmp_path):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")

def old_summary(tmp_path, **kw):
    data = {"passed": 5, "failed": 0, "skipped": 0, "seconds": 1.0, "mode": "full", "failures": []}
    data.update(kw)
    (tmp_path / ".superlite" / "test-summary.json").write_text(json.dumps(data), encoding="utf-8")

def test_unknown_task_writes_a_summary(tmp_path):
    plan = setup(tmp_path)
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", "--task", "T9", "--plan", plan, cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    assert cp.out.splitlines()[-1] == ZERO
    assert summary(tmp_path)["error"] == f"unknown task T9 in {plan}"
    assert f"run_tests: unknown task T9 in {plan}" in cp.err

def test_pytest_unavailable_replaces_an_old_summary(tmp_path, monkeypatch, capsys):
    pytest_project(tmp_path)
    old_summary(tmp_path)
    monkeypatch.chdir(tmp_path)

    def gone():
        raise run_tests.pyrun.PytestUnavailable("pytest is not installed")
    monkeypatch.setattr(run_tests.pyrun, "pytest_cmd", gone)
    assert run_tests.main(["--full"]) == 2
    data = summary(tmp_path)
    assert data["failed"] == 1
    assert "pytest is not installed" in data["error"]

def test_tree_prepare_failure_is_named(tmp_path, monkeypatch):
    plan = setup(tmp_path)
    monkeypatch.chdir(tmp_path)
    cmd = (tmp_path / ".superlite" / "test-cmd.json")
    spec = json.loads(cmd.read_text(encoding="utf-8"))
    spec["isolate"] = True
    cmd.write_text(json.dumps(spec), encoding="utf-8")

    def boom(*a, **k):
        raise RuntimeError("git worktree add failed: boom")
    monkeypatch.setattr(run_tests.trees, "prepare", boom)
    assert run_tests.main(["--fast", "src/a.c", "--task", "T1", "--plan", str(plan)]) == 2
    assert summary(tmp_path)["error"] == "isolated tree for T1 not prepared: git worktree add failed: boom"

def test_crash_writes_a_summary_and_the_line(tmp_path, monkeypatch, capsys):
    pytest_project(tmp_path)
    old_summary(tmp_path)
    monkeypatch.chdir(tmp_path)

    def bad(*a, **k):
        raise ValueError("bad test-cmd.json")
    monkeypatch.setattr(run_tests.testcmd, "resolve", bad)
    assert run_tests.main(["--full"]) == 2
    assert summary(tmp_path)["error"] == "run_tests crashed: ValueError('bad test-cmd.json')"
    cap = capsys.readouterr()
    assert cap.out.splitlines()[-1] == ZERO
    assert "Traceback" in cap.err
    assert "run_tests: crashed: ValueError('bad test-cmd.json')" in cap.err

def test_crash_after_the_result_keeps_it(tmp_path, monkeypatch):
    pytest_project(tmp_path)
    monkeypatch.chdir(tmp_path)

    def full(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(run_tests, "publish_summary", full)
    assert run_tests.main(["--full"]) == 2
    data = summary(tmp_path)
    assert data["passed"] == 1
    assert "error" not in data

def test_crash_in_ledger_line_is_red(tmp_path, monkeypatch):
    pytest_project(tmp_path)
    monkeypatch.chdir(tmp_path)

    def full(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(run_tests.ct, "append_ledger", full)
    assert run_tests.main(["--full"]) == 2
    data = summary(tmp_path)
    assert data["error"] == "run_tests crashed: OSError('disk full')"
    assert data["passed"] == 0

def test_keyboard_interrupt_still_writes_a_summary(tmp_path, monkeypatch):
    pytest_project(tmp_path)
    monkeypatch.chdir(tmp_path)

    def stop(a):
        raise KeyboardInterrupt
    monkeypatch.setattr(run_tests, "run", stop)
    with pytest.raises(KeyboardInterrupt):
        run_tests.main(["--full"])
    assert summary(tmp_path)["error"].startswith("run_tests crashed: KeyboardInterrupt")

def test_background_records_the_child_pid(tmp_path):
    pytest_project(tmp_path)
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", "--background", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    path = cp.out.splitlines()[0].split("summary: ", 1)[1]
    pid = int(open(path[:-5] + ".pid", encoding="utf-8").read().strip())
    assert pid > 0
    wait = [ln for ln in cp.out.splitlines() if ln.startswith("wait: ")][0][len("wait: "):]
    done = subprocess.run(wait, shell=True, capture_output=True, text=True, cwd=tmp_path, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr

@pytest.mark.skipif(os.name == "nt", reason="pid probing is POSIX only")
def test_wait_names_a_dead_background_run(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    mine = sl / "test-summary-x.json"
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    mine.with_suffix(".pid").write_text(str(child.pid), encoding="utf-8")
    mine.with_suffix(".log").write_text("boom", encoding="utf-8")
    t0 = time.monotonic()
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--wait", mine, "--timeout", "30", cwd=tmp_path)
    assert cp.returncode == 1, cp.both
    assert time.monotonic() - t0 < 10
    msg = f"background run ended without a summary (pid {child.pid}); log {mine.with_suffix('.log')}"
    assert f"run_tests: {msg}" in cp.err
    data = json.loads(mine.read_text(encoding="utf-8"))
    assert data["failed"] == 1
    assert data["error"] == msg

def test_wait_timeout_names_the_log(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    mine = sl / "test-summary-y.json"
    mine.with_suffix(".pid").write_text(str(os.getpid()), encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--wait", mine, "--timeout", "0.5", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    assert f"run_tests: timed out waiting for {mine}; log {mine.with_suffix('.log')}" in cp.err

@pytest.mark.skipif(os.name == "nt", reason="pid probing is POSIX only")
def test_dead_run_error_reaches_the_published_summary(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    mine = sl / "test-summary-x.json"
    published = sl / "test-summary.json"
    published.write_text(json.dumps({"passed": 5, "failed": 0, "skipped": 0}), encoding="utf-8")
    (sl / "test-summary.latest").write_text(json.dumps({"id": "x", "summary": str(mine)}), encoding="utf-8")
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    mine.with_suffix(".pid").write_text(str(child.pid), encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--wait", cwd=tmp_path)
    assert cp.returncode == 1, cp.both
    data = json.loads(published.read_text(encoding="utf-8"))
    assert data["failed"] == 1
    assert "ended without a summary" in data["error"]


# ---- test_run_tests_failure_sites_499
# run_tests: Swift failures carry file and line, located failures close when a run covers their file, the runner's own no-tests line is named (#499, #510).
SCRIPTS_run_tests_failure_sites_499 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_failure_sites_499 = "run_tests"

FIX_run_tests_failure_sites_499 = FIXTURES / "xcode"

SPOKEN = "Tests/KitTests/SpokenTextTests.swift"

NESTED = "Tests/KitTests/Nested.swift"

def rt_run_tests_failure_sites_499(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") or k == "SUPERLITE_HOME"}
    env.update(DISK_FREE)
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_failure_sites_499, *args], cwd=cwd, capture_output=True, text=True, timeout=120, env=env)

def swift_project(tmp_path, out="swift_serial_failures.txt", rc="65"):
    shutil.copytree(FIX_run_tests_failure_sites_499 / "kit" / "Tests", tmp_path / "Tests")
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "swift", "test": "sh run.sh", "isolate": False}), encoding="utf-8")
    (tmp_path / "run.sh").write_text('cat out.txt; exit "$(cat rc)"\n', encoding="utf-8")
    feed(tmp_path, out, rc)
    return tmp_path

def feed(tmp_path, out, rc):
    shutil.copy(FIX_run_tests_failure_sites_499 / out, tmp_path / "out.txt")
    (tmp_path / "rc").write_text(rc, encoding="utf-8")

def incidents_run_tests_failure_sites_499(tmp_path):
    p = tmp_path / ".superlite" / "incidents.jsonl"
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] if p.exists() else []

def newest_run_tests_failure_sites_499(tmp_path):
    out = {}
    for e in incidents_run_tests_failure_sites_499(tmp_path):
        if e.get("kind") != "verified":
            out[(e["file"], e["line"])] = e
    return out

def cmd_project(tmp_path, cmd):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"test": cmd}), encoding="utf-8")

def test_swift_failures_located(tmp_path):
    swift_project(tmp_path)
    assert rt_run_tests_failure_sites_499(tmp_path, "--full").returncode == 1
    s = summary(tmp_path)
    assert f"{SPOKEN}::SpokenTextTests/hugeLineIsLinear(): Expectation failed: one() == 2" in s["failures"]
    assert s["files"][SPOKEN] == [0, 4]
    assert any(e["file"] == NESTED and e["line"] == 6 and e["kind"] == "test-failure" for e in incidents_run_tests_failure_sites_499(tmp_path))

def test_located_failure_closes_when_covered(tmp_path):
    swift_project(tmp_path)
    assert rt_run_tests_failure_sites_499(tmp_path, "--full", "--task", "T1").returncode == 1
    open_ = [e for e in incidents_run_tests_failure_sites_499(tmp_path) if e["file"] == SPOKEN and "hugeLineIsLinear" in e["context"]]
    assert open_ and open_[0]["resolution"] == "open"
    feed(tmp_path, "swift_known_issues.txt", "0")
    assert rt_run_tests_failure_sites_499(tmp_path, "--fast", SPOKEN, "--task", "T1").returncode == 0
    now = newest_run_tests_failure_sites_499(tmp_path)
    huge = [e for (f, _l), e in now.items() if f == SPOKEN and e["line"] == 7]
    assert huge and all(e["resolution"] == "fixed" for e in huge)
    nested = [e for (f, _l), e in now.items() if f == NESTED]
    assert nested and all(e["resolution"] == "open" for e in nested)

def test_uncounted_run_covers_nothing(tmp_path):
    swift_project(tmp_path)
    assert rt_run_tests_failure_sites_499(tmp_path, "--full", "--task", "T1").returncode == 1
    (tmp_path / "out.txt").write_text("Foo.swift:3:5: error: x\n** TEST FAILED **\n", encoding="utf-8")
    assert rt_run_tests_failure_sites_499(tmp_path, "--fast", SPOKEN, "--task", "T1").returncode == 1
    located = [e for (f, _l), e in newest_run_tests_failure_sites_499(tmp_path).items() if f in (SPOKEN, NESTED)]
    assert located and all(e["resolution"] == "open" for e in located)

def test_no_tests_reason_names_runner(tmp_path):
    cmd_project(tmp_path, "echo 'No test files found, exiting with code 0'")
    assert rt_run_tests_failure_sites_499(tmp_path, "--full").returncode == 1
    assert summary(tmp_path)["error"].endswith("; runner: No test files found, exiting with code 0")

def test_vitest_names_unchanged(tmp_path):
    cmd_project(tmp_path, "sh t.sh")
    (tmp_path / "t.sh").write_text("echo ' FAIL  a.test.ts > one'\necho ' Tests  1 failed | 2 passed (3)'\nexit 1\n", encoding="utf-8")
    assert rt_run_tests_failure_sites_499(tmp_path, "--full").returncode == 1
    s = summary(tmp_path)
    assert s["failures"] == ["-::a.test.ts > one: failed"]
    assert (s["passed"], s["failed"]) == (2, 1)

def test_covered_files_are_not_given_the_total(tmp_path):
    swift_project(tmp_path)
    assert rt_run_tests_failure_sites_499(tmp_path, "--full", "--task", "T1").returncode == 1
    feed(tmp_path, "swift_known_issues.txt", "0")
    assert rt_run_tests_failure_sites_499(tmp_path, "--fast", SPOKEN, NESTED, "--task", "T1").returncode == 0
    assert summary(tmp_path)["files"] == {}

def test_covered_file_with_remaining_failure_closes_the_passing_ones(tmp_path):
    swift_project(tmp_path)
    assert rt_run_tests_failure_sites_499(tmp_path, "--full", "--task", "T1").returncode == 1
    text = (FIX_run_tests_failure_sites_499 / "swift_serial_failures.txt").read_text(encoding="utf-8")
    keep = "".join(ln for ln in text.splitlines(keepends=True) if "hugeLineIsLinear" not in ln)
    (tmp_path / "out.txt").write_text(keep, encoding="utf-8")
    assert rt_run_tests_failure_sites_499(tmp_path, "--fast", SPOKEN, "--task", "T1").returncode == 1
    now = newest_run_tests_failure_sites_499(tmp_path)
    assert now[(SPOKEN, 7)]["resolution"] == "fixed"
    assert now[(SPOKEN, 14)]["resolution"] == "open"

def test_counted_full_run_covers_every_file(tmp_path):
    swift_project(tmp_path)
    assert rt_run_tests_failure_sites_499(tmp_path, "--full", "--task", "T1").returncode == 1
    feed(tmp_path, "swift_known_issues.txt", "0")
    assert rt_run_tests_failure_sites_499(tmp_path, "--full", "--task", "T1").returncode == 0
    located = [e for (f, _l), e in newest_run_tests_failure_sites_499(tmp_path).items() if f in (SPOKEN, NESTED)]
    assert located and all(e["resolution"] == "fixed" for e in located)

def test_counted_xctest_red_has_no_build_error(tmp_path):
    swift_project(tmp_path)
    assert rt_run_tests_failure_sites_499(tmp_path, "--full").returncode == 1
    assert not any(f.startswith("-::build error:") for f in summary(tmp_path)["failures"])


# ---- test_run_tests_fast_filter_remote_1119_1120
# #1120: the Node guard walks parent folders like Node and names the remote route; a `uv run --no-project` command runs in the project's environment.
SCRIPTS_run_tests_fast_filter_remote_1119_1120 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_fast_filter_remote_1119_1120 = "run_tests"

PKG = json.dumps({"devDependencies": {"vitest": "1"}})

SPEC = {"language": "typescript", "python": False, "setup": "", "command": "npx vitest run a.test.ts", "junit": "", "env": {}}

HINT = ('; the project\'s "test" runs through maxapp remote: install here, or give "test_file" the same maxapp remote form '
        "so --fast runs there (#1120)")

def project_run_tests_fast_filter_remote_1119_1120(path, config=None):
    path.mkdir(parents=True, exist_ok=True)
    (path / "package.json").write_text(PKG)
    if config is not None:
        (path / ".superlite").mkdir(exist_ok=True)
        (path / ".superlite" / "test-cmd.json").write_text(json.dumps(config))
    return path

def test_worktree_under_checkout_with_node_modules_runs(tmp_path):
    repo = project_run_tests_fast_filter_remote_1119_1120(tmp_path / "repo")
    (repo / ".git").mkdir()
    (repo / "node_modules").mkdir()
    wt = project_run_tests_fast_filter_remote_1119_1120(repo / ".claude" / "worktrees" / "wt")
    (wt / ".git").write_text("gitdir: elsewhere\n")
    assert run_tests.node_install_line(wt, SPEC) is None

def test_parent_without_git_dir_not_searched(tmp_path):
    (tmp_path / "node_modules").mkdir()
    root = project_run_tests_fast_filter_remote_1119_1120(tmp_path / "a" / "b")
    line = run_tests.node_install_line(root, SPEC)
    assert line and line.startswith(f"node_modules missing in {root}: run ")

def test_remote_test_hint(tmp_path):
    root = project_run_tests_fast_filter_remote_1119_1120(tmp_path / "p", {"language": "typescript", "test": "maxapp remote 'npm test'",
                                    "test_file": "npx vitest run {files}"})
    line = run_tests.node_install_line(root, SPEC)
    assert line and line.startswith("node_modules missing in ") and line.endswith(HINT)

def test_no_hint_for_local_test(tmp_path):
    root = project_run_tests_fast_filter_remote_1119_1120(tmp_path / "p", {"language": "typescript", "test": "npm test", "test_file": "npx vitest run {files}"})
    assert "maxapp remote" not in run_tests.node_install_line(root, SPEC)

FAKE_UV = """#!/bin/sh
printf '%s\\n' "$*" > "$FAKE_OUT"
printf '%s\\n' "${VIRTUAL_ENV:-}" >> "$FAKE_OUT"
echo '1 passed in 0.01s'
"""

UV_CFG = {"language": "python", "test": "true",
          "test_file": "uv run --no-project --with pytest python -m pytest {files} -q"}

def run_uv(root, tmp_path, monkeypatch):
    bindir = tmp_path / "fakebin"
    bindir.mkdir(exist_ok=True)
    uv = bindir / "uv"
    uv.write_text(FAKE_UV)
    uv.chmod(0o755)
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    env = {**os.environ, "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}", "FAKE_OUT": str(tmp_path / "out.txt")}
    env.pop("VIRTUAL_ENV", None)
    (root / ".superlite").mkdir(exist_ok=True)
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps(UV_CFG))
    (root / "tests").mkdir(exist_ok=True)
    (root / "tests" / "test_a.py").write_text("def test_a():\n    pass\n")
    r = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_fast_filter_remote_1119_1120, "--fast", "tests/test_a.py"], cwd=root, env=env,
                       capture_output=True, text=True, timeout=120)
    out = (tmp_path / "out.txt").read_text().splitlines() if (tmp_path / "out.txt").exists() else []
    return r, out

@pytest.mark.skipif(os.name == "nt", reason="posix sh script")
def test_uv_no_project_rewritten_in_run(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "uv.lock").write_text("")
    (root / "pyproject.toml").write_text("[project]\nname='x'\n")
    r, out = run_uv(root, tmp_path, monkeypatch)
    assert r.returncode == 0, r.stderr
    assert f"--frozen --project {root.resolve()}" in out[0] or f"--frozen --project {root}" in out[0]
    assert "--no-project" not in out[0]
    assert "run_tests: uv run --no-project finds no environment from " in r.stderr

@pytest.mark.skipif(os.name == "nt", reason="posix sh script")
def test_uv_virtual_env_exported(tmp_path, monkeypatch):
    main = tmp_path.resolve() / "main"
    (main / ".venv" / "bin").mkdir(parents=True)
    (main / ".venv" / "bin" / "python").write_text("")
    gitdir = main / ".git" / "worktrees" / "wt"
    gitdir.mkdir(parents=True)
    (gitdir / "commondir").write_text("../..\n")
    wt = tmp_path.resolve() / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {gitdir}\n")
    r, out = run_uv(wt, tmp_path.resolve(), monkeypatch)
    assert r.returncode == 0, r.stderr
    assert out[1] == str(main / ".venv")
    assert "using the project's environment" in r.stderr


# ---- test_run_tests_swift_only_testing
# run_tests --fast maps Swift test files to -only-testing:<Target>/<Suite> and skips other paths, never widening them to the whole suite (#398, #1119).
SCRIPTS_run_tests_swift_only_testing = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_swift_only_testing = "run_tests"

PBXPROJ = (
    "// !$*UTF8*$!\n{\n\tobjects = {\n\n/* Begin PBXNativeTarget section */\n"
    "\t\tA1 /* App */ = {\n\t\t\tisa = PBXNativeTarget;\n\t\t\tbuildPhases = (\n\t\t\t\tB1 /* Sources */,\n\t\t\t);\n"
    "\t\t\tname = App;\n\t\t\tproductName = App;\n\t\t\tproductType = \"com.apple.product-type.application\";\n\t\t};\n"
    "\t\tA2 /* AppTests */ = {\n\t\t\tisa = PBXNativeTarget;\n\t\t\tbuildPhases = (\n\t\t\t\tB2 /* Sources */,\n\t\t\t);\n"
    "\t\t\tname = AppTests;\n\t\t\tproductName = AppTests;\n\t\t\tproductType = \"com.apple.product-type.bundle.unit-test\";\n\t\t};\n"
    "\t\tA3 /* App UITests */ = {\n\t\t\tisa = PBXNativeTarget;\n\t\t\tname = \"App UITests\";\n"
    "\t\t\tproductName = \"App UITests\";\n\t\t\tproductType = \"com.apple.product-type.bundle.ui-testing\";\n\t\t};\n"
    "/* End PBXNativeTarget section */\n\t};\n}\n")

FILES_run_tests_swift_only_testing = {
    "App/Views/ContentView.swift": "import SwiftUI\nstruct ContentView: View {\n    var body: some View { Text(\"hi\") }\n}\n",
    "AppTests/FooTests.swift": "import XCTest\n@testable import App\nfinal class FooTests: XCTestCase {\n    func testA() {}\n}\n",
    "AppTests/FreeTests.swift": "import Testing\n@Test func adds() {}\n",
    "AppTests/Support/Helpers.swift": "import Foundation\nfunc makeFoo() -> Int { 1 }\n",
    "App UITests/LaunchTests.swift": "import XCTest\nfinal class LaunchTests: XCTestCase {\n    func testLaunch() {}\n}\n",
}

OK_run_tests_swift_only_testing = "echo 'Executed 1 test, with 0 failures (0 unexpected) in 0.1 (0.1) seconds'"

CFG_run_tests_swift_only_testing = {"language": "swift", "test": f"echo FULL > .superlite/got.txt; {OK_run_tests_swift_only_testing}",
       "test_file": f"printf '%s\\n' {{only_testing}} > .superlite/got.txt; {OK_run_tests_swift_only_testing}"}

def xcode_repo(tmp_path, cfg=CFG_run_tests_swift_only_testing):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "App.xcodeproj").mkdir()
    (tmp_path / "App.xcodeproj" / "project.pbxproj").write_text(PBXPROJ, encoding="utf-8")
    for rel, text in FILES_run_tests_swift_only_testing.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    if cfg is not None:
        (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    return tmp_path

def rt_run_tests_swift_only_testing(cwd, *args):
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_swift_only_testing, *args], cwd=cwd, capture_output=True, text=True, timeout=120)

def got_run_tests_swift_only_testing(root):
    return (root / ".superlite" / "got.txt").read_text(encoding="utf-8").splitlines()

def test_targets_from_pbxproj(tmp_path):
    assert run_tests.swift_test_targets(xcode_repo(tmp_path)) == {"AppTests", "App UITests"}

def test_targets_from_package_swift(tmp_path):
    (tmp_path / "Package.swift").write_text(
        'let package = Package(name: "Core", targets: [\n    .target(name: "Core"),\n'
        '    .testTarget(\n        name: "CoreTests", dependencies: ["Core"]),\n])\n', encoding="utf-8")
    assert run_tests.swift_test_targets(tmp_path) == {"CoreTests"}

def test_targets_nested_project(tmp_path):
    (tmp_path / "ios" / "App.xcodeproj").mkdir(parents=True)
    (tmp_path / "ios" / "App.xcodeproj" / "project.pbxproj").write_text(PBXPROJ, encoding="utf-8")
    assert run_tests.swift_test_targets(tmp_path) == {"AppTests", "App UITests"}

def test_targets_none(tmp_path):
    assert run_tests.swift_test_targets(tmp_path) == set()

@pytest.mark.parametrize("path,targets,want", [
    ("AppTests/FooTests.swift", {"AppTests"}, "AppTests"),
    ("AppTests/Support/Helpers.swift", {"AppTests"}, "AppTests"),
    ("App/Views/ContentView.swift", {"AppTests"}, None),
    ("Tests/CoreTests/BarTests.swift", {"AppTests"}, None),
    ("Tests/CoreTests/BarTests.swift", set(), "CoreTests"),
    ("AppTests/FooTests.swift", set(), "AppTests"),
    ("Sources/Core/Bar.swift", set(), None),
    ("Tests/BarTests.swift", set(), None),
    ("FooTests.swift", set(), None),
])
def test_owning_test_target(path, targets, want):
    assert run_tests.owning_test_target(path, targets) == want

def test_xcode_only_testing_suites(tmp_path):
    root = xcode_repo(tmp_path)
    assert run_tests.xcode_only_testing(root, ["AppTests/FooTests.swift"]) == ("-only-testing:AppTests/FooTests", None)

def test_xcode_only_testing_free_function_is_quoted(tmp_path):
    root = xcode_repo(tmp_path)
    assert run_tests.xcode_only_testing(root, ["AppTests/FreeTests.swift"]) == ("'-only-testing:AppTests/adds()'", None)

def test_xcode_only_testing_helper_runs_its_target(tmp_path):
    root = xcode_repo(tmp_path)
    assert run_tests.xcode_only_testing(root, ["AppTests/Support/Helpers.swift"]) == ("-only-testing:AppTests", None)

def test_xcode_only_testing_target_with_space(tmp_path):
    root = xcode_repo(tmp_path)
    assert run_tests.xcode_only_testing(root, ["App UITests/LaunchTests.swift"]) == (
        "'-only-testing:App UITests/LaunchTests'", None)

def test_xcode_only_testing_source_path_unmapped(tmp_path):
    root = xcode_repo(tmp_path)
    assert run_tests.xcode_only_testing(root, ["AppTests/FooTests.swift", "App/Views/ContentView.swift"]) == (
        None, "App/Views/ContentView.swift")

def test_xcode_only_testing_dedupes(tmp_path):
    root = xcode_repo(tmp_path)
    assert run_tests.xcode_only_testing(root, ["AppTests/FooTests.swift", "AppTests/FooTests.swift"]) == (
        "-only-testing:AppTests/FooTests", None)

def test_xcode_only_testing_absolute_path(tmp_path):
    root = xcode_repo(tmp_path)
    assert run_tests.xcode_only_testing(root, [str(root / "AppTests" / "FooTests.swift")]) == (
        "-only-testing:AppTests/FooTests", None)

def test_fast_spec_other_template_unchanged(tmp_path, monkeypatch):
    root = xcode_repo(tmp_path, cfg={"language": "swift", "test": "swift test", "test_file": "swift test --filter {names}"})
    monkeypatch.chdir(root)
    assert run_tests.fast_spec(["AppTests/FooTests.swift"])["command"] == "swift test --filter FooTests"

def test_fast_test_file_runs_target_suite(tmp_path):
    root = xcode_repo(tmp_path)
    r = rt_run_tests_swift_only_testing(root, "--fast", "AppTests/FooTests.swift")
    assert r.returncode == 0, r.stderr
    assert got_run_tests_swift_only_testing(root) == ["-only-testing:AppTests/FooTests"]
    assert "declares no test suite" not in r.stderr and "not in a test target" not in r.stderr

def test_fast_free_function_survives_the_shell(tmp_path):
    root = xcode_repo(tmp_path)
    r = rt_run_tests_swift_only_testing(root, "--fast", "AppTests/FreeTests.swift", "App UITests/LaunchTests.swift")
    assert r.returncode == 0, r.stderr
    assert got_run_tests_swift_only_testing(root) == ["-only-testing:AppTests/adds()", "-only-testing:App UITests/LaunchTests"]

SRC = "App/Views/ContentView.swift"

NOTE_run_tests_swift_only_testing = f"run_tests: --fast {SRC} is in no test target, so it maps to no test filter; skipped, never widened to the whole suite (#1119)"

REFUSAL = f"--fast paths map to no test filter (in no test target): {SRC}; nothing to run: name a test file in a test target, or use --affected or --full (#1119)"

def test_fast_source_file_refused(tmp_path):
    root = xcode_repo(tmp_path)
    r = rt_run_tests_swift_only_testing(root, "--fast", SRC)
    assert r.returncode == 2, r.stderr
    assert f"run_tests: {REFUSAL}" in r.stderr
    assert not (root / ".superlite" / "got.txt").exists()
    summary = json.loads((root / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert summary["error"] == REFUSAL
    log = root / ".superlite" / "incidents.jsonl"
    assert not log.exists() or not log.read_text(encoding="utf-8").strip()

def test_fast_mixed_paths_runs_test_file_only(tmp_path):
    root = xcode_repo(tmp_path)
    r = rt_run_tests_swift_only_testing(root, "--fast", "AppTests/FooTests.swift", SRC)
    assert r.returncode == 0, r.stderr
    assert got_run_tests_swift_only_testing(root) == ["-only-testing:AppTests/FooTests"]
    assert r.stderr.count(NOTE_run_tests_swift_only_testing) == 1
    summary = json.loads((root / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert f"skipped --fast paths in no test target: {SRC} (#1119)" in summary["warning"]

def test_background_parent_refuses_unmapped(tmp_path):
    root = xcode_repo(tmp_path)
    r = rt_run_tests_swift_only_testing(root, "--fast", SRC, "--background")
    assert r.returncode == 2, r.stderr
    assert f"run_tests: {REFUSAL}" in r.stderr
    assert not (root / ".superlite" / "got.txt").exists()

def test_background_mixed_runs_child(tmp_path):
    root = xcode_repo(tmp_path)
    r = rt_run_tests_swift_only_testing(root, "--fast", "AppTests/FooTests.swift", SRC, "--background")
    assert r.returncode == 0, r.stderr
    assert "no test filter" not in r.stderr and "declares no test suite" not in r.stderr
    w = rt_run_tests_swift_only_testing(root, "--timeout", "60", "--wait")
    assert w.returncode == 0, w.stdout + w.stderr
    assert got_run_tests_swift_only_testing(root) == ["-only-testing:AppTests/FooTests"]
    logs = list((root / ".superlite").glob("*.output.log")) + list((root / ".superlite").glob("*.log"))
    assert any(NOTE_run_tests_swift_only_testing in x.read_text(encoding="utf-8", errors="replace") for x in logs)

def test_names_template_source_refused(tmp_path):
    cfg = {"language": "swift", "test": f"echo FULL > .superlite/got.txt; {OK_run_tests_swift_only_testing}",
           "test_file": f"echo {{names}} > .superlite/got.txt; {OK_run_tests_swift_only_testing}"}
    root = xcode_repo(tmp_path, cfg=cfg)
    r = rt_run_tests_swift_only_testing(root, "--fast", SRC)
    assert r.returncode == 2, r.stderr
    assert not (root / ".superlite" / "got.txt").exists()

def test_targets_empty_name_is_skipped(tmp_path):
    (tmp_path / "App.xcodeproj").mkdir()
    (tmp_path / "App.xcodeproj" / "project.pbxproj").write_text(
        "{\n\t\tA2 = {\n\t\t\tisa = PBXNativeTarget;\n\t\t\tname = \"\";\n"
        "\t\t\tproductType = \"com.apple.product-type.bundle.unit-test\";\n\t\t};\n}\n", encoding="utf-8")
    assert run_tests.swift_test_targets(tmp_path) == set()


# ---- test_run_tests_fast_mapping_597
# #597: run_tests --fast names, non-test paths, 127 and no-match stops, failing names in the summary line.
SCRIPTS_run_tests_fast_mapping_597 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_fast_mapping_597 = "run_tests"

OK_run_tests_fast_mapping_597 = "echo 'Executed 1 test, with 0 failures (0 unexpected) in 0.1 (0.1) seconds'"

XCODE_CFG = {"language": "swift", "test": f"echo FULL > .superlite/got.txt; {OK_run_tests_fast_mapping_597}",
             "test_file": f"printf '%s\\n' {{only_testing}} > .superlite/got.txt; {OK_run_tests_fast_mapping_597}"}

SWIFT = {
    "AppTests/ParserTests.swift": "import XCTest\nfinal class ParserTests: XCTestCase {\n    func testA() {}\n}\n",
    "AppTests/FooTests.swift": "import XCTest\nfinal class FooTests: XCTestCase {\n    func testA() {}\n}\n",
}

JS_CFG = {"language": "javascript", "test": "echo '1 passed'",
          "test_file": "printf '%s\\n' {files} > .superlite/got.txt; echo '1 passed'"}

def repo_run_tests_fast_mapping_597(tmp_path, cfg, files=None, xcode=False):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    if xcode:
        (tmp_path / "App.xcodeproj").mkdir()
        (tmp_path / "App.xcodeproj" / "project.pbxproj").write_text(PBXPROJ, encoding="utf-8")
    for rel, text in (files or {}).items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    return tmp_path

def rt_run_tests_fast_mapping_597(cwd, *args, root=None):
    sl = Path(root or cwd) / ".superlite"
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_fast_mapping_597, *args, "--log", str(sl / "incidents.jsonl"), "--ledger", str(sl / "ledger.md"),
                           "--summary", str(sl / "test-summary.json")], cwd=cwd, capture_output=True, text=True, timeout=120)

def summary_run_tests_fast_mapping_597(root):
    return json.loads((Path(root) / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))

def got_run_tests_fast_mapping_597(root):
    return (Path(root) / ".superlite" / "got.txt").read_text(encoding="utf-8").splitlines()

def test_unknown_suite_name_refused(tmp_path):
    root = repo_run_tests_fast_mapping_597(tmp_path, XCODE_CFG, SWIFT, xcode=True)
    r = rt_run_tests_fast_mapping_597(root, "--fast", "Nope")
    assert r.returncode == 2, r.stderr
    assert "test name not found: Nope" in r.stderr
    assert not (root / ".superlite" / "got.txt").exists()
    log = root / ".superlite" / "incidents.jsonl"
    assert not log.exists() or not log.read_text(encoding="utf-8").strip()

def test_known_suite_name_runs_target_suite(tmp_path):
    root = repo_run_tests_fast_mapping_597(tmp_path, XCODE_CFG, SWIFT, xcode=True)
    r = rt_run_tests_fast_mapping_597(root, "--fast", "ParserTests")
    assert r.returncode == 0, r.stderr
    assert got_run_tests_fast_mapping_597(root) == ["-only-testing:AppTests/ParserTests"]

def test_exit_127_is_could_not_run(tmp_path):
    root = repo_run_tests_fast_mapping_597(tmp_path, {"language": "unknown", "test": "nosuchtool-xyz"})
    r = rt_run_tests_fast_mapping_597(root, "--full")
    assert r.returncode == 2, r.stderr
    assert "test command could not run (exit 127" in r.stderr
    assert "test command could not run (exit 127" in summary_run_tests_fast_mapping_597(root)["error"]

def test_red_no_match_is_no_tests_ran(tmp_path):
    root = repo_run_tests_fast_mapping_597(tmp_path, {"language": "unknown", "test": "echo 'No matching test cases were run'; exit 1"})
    r = rt_run_tests_fast_mapping_597(root, "--full")
    assert r.returncode == 1, r.stderr
    assert summary_run_tests_fast_mapping_597(root)["error"].startswith("no tests ran")

def test_yml_path_skipped_with_note(tmp_path):
    root = repo_run_tests_fast_mapping_597(tmp_path, JS_CFG, {"tests/a.test.ts": "x\n", ".github/workflows/ci.yml": "on: push\n"})
    r = rt_run_tests_fast_mapping_597(root, "--fast", "tests/a.test.ts", ".github/workflows/ci.yml")
    assert r.returncode == 0, r.stderr
    assert "run_tests: --fast skips non-test paths: .github/workflows/ci.yml" in r.stderr
    assert got_run_tests_fast_mapping_597(root) == ["tests/a.test.ts"]

def test_only_non_test_paths_refused(tmp_path):
    root = repo_run_tests_fast_mapping_597(tmp_path, JS_CFG, {"a.yml": "x: 1\n", "b.md": "# b\n"})
    r = rt_run_tests_fast_mapping_597(root, "--fast", "a.yml", "b.md")
    assert r.returncode == 2
    assert "no test paths left: --fast named only non-test files (a.yml, b.md)" in r.stderr
    assert not (root / ".superlite" / "got.txt").exists()

def test_background_parent_refuses_non_test_only(tmp_path):
    root = repo_run_tests_fast_mapping_597(tmp_path, JS_CFG, {"a.yml": "x: 1\n"})
    r = rt_run_tests_fast_mapping_597(root, "--fast", "a.yml", "--background")
    assert r.returncode == 2
    assert "summary:" not in r.stdout
    assert "no test paths left" in r.stderr
    assert not list((root / ".superlite").glob("*.latest"))

def test_background_parent_refuses_unknown_name(tmp_path):
    root = repo_run_tests_fast_mapping_597(tmp_path, XCODE_CFG, SWIFT, xcode=True)
    r = rt_run_tests_fast_mapping_597(root, "--fast", "Nope", "--background")
    assert r.returncode == 2
    assert "summary:" not in r.stdout
    assert "run_tests: test name not found: Nope" in r.stderr

def test_fast_from_package_dir_resolves_once(tmp_path):
    root = repo_run_tests_fast_mapping_597(tmp_path, JS_CFG, {"packages/app/test/a.test.ts": "x\n"})
    for arg in ("packages/app/test/a.test.ts", "test/a.test.ts"):
        (root / ".superlite" / "got.txt").unlink(missing_ok=True)
        r = rt_run_tests_fast_mapping_597(root / "packages" / "app", "--fast", arg, root=root)
        assert r.returncode == 0, r.stderr
        assert got_run_tests_fast_mapping_597(root) == ["packages/app/test/a.test.ts"]

def test_summary_line_names_failing_tests():
    data = {"mode": "fast", "passed": 3, "failed": 2, "failures": ["tests/a.py::test_x: assert 1 == 2", "-::ParserTests/parses(): failed"]}
    assert run_tests.summary_line(data) == "tests (fast): 3 passed, 2 failed; failing: tests/a.py::test_x: assert 1 == 2, ParserTests/parses(): failed"

def test_summary_line_caps_at_three_names():
    data = {"mode": "fast", "passed": 0, "failed": 5, "failures": [f"{c}: boom" for c in "abcde"]}
    assert run_tests.summary_line(data) == "tests (fast): 0 passed, 5 failed; failing: a: boom, b: boom, c: boom (+2 more)"

def test_summary_line_unchanged_without_failures():
    assert run_tests.summary_line({"passed": 3, "failed": 1, "skipped": 2, "mode": "fast"}) == "tests (fast): 3 passed, 1 failed, 2 skipped"
    assert run_tests.summary_line({"passed": 3, "failed": 1, "mode": "fast", "error": "x", "failures": ["a: b"]}) == "tests (fast): 3 passed, 1 failed; error: x"

def test_summary_line_cuts_long_names():
    line = run_tests.summary_line({"mode": "fast", "passed": 0, "failed": 1, "failures": ["n" * 100 + ": boom"]})
    assert line == "tests (fast): 0 passed, 1 failed; failing: " + "n" * 60 + ": boom"

BASH_CFG = {"language": "bash", "test": "echo '1 passed'",
            "test_file": "printf '%s\\n' {files} > .superlite/got.txt; echo '2 passed'"}

RED_XC = {"status": "failed", "summary": {"failed_tests": 1, "passed_tests": 1, "errors": 0, "warnings": 0, "linker_errors": 0, "test_time": "0.003s"},
          "failed_tests": [{"message": "XCTAssertEqual failed: (\"1\") is not equal to (\"2\")", "file": "/src/Tests/ArchitectureTests/PipelineConfigTests.swift",
                            "duration": 0.002, "line": 42, "test": "ArchitectureTests.PipelineConfigTests testB"}]}

GREEN_XC = {"summary": {"warnings": 0, "errors": 0, "linker_errors": 0, "test_time": "0.003s", "passed_tests": 2, "failed_tests": 0}, "status": "success"}

def xc_dump(obj):
    return json.dumps(obj, indent=2, separators=(",", " : "))

def test_split_fast_examples(tmp_path):
    assert run_tests.split_fast("tests/a.py tests/b.py,tests/c.py") == ["tests/a.py", "tests/b.py", "tests/c.py"]
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "my a.py").write_text("", encoding="utf-8")
    assert run_tests.split_fast("tests/my a.py", str(tmp_path)) == ["tests/my a.py"]

def test_is_pytest_command_examples():
    assert run_tests.is_pytest_command("python -m pytest tests/a.py -q") is True
    assert run_tests.is_pytest_command("bash run.sh x.py") is False

def test_uncollectable_paths_examples(tmp_path, monkeypatch):
    for rel in ("tests/test_a.py", "tools/tests/a_test.sh"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("", encoding="utf-8")
    (tmp_path / "pkg").mkdir()
    monkeypatch.chdir(tmp_path)
    assert run_tests.uncollectable_paths(["tests", "tests/test_a.py::test_x", "tools/tests/a_test.sh", "pkg/..."]) == ["tools/tests/a_test.sh"]

def test_space_list_from_subfolder(tmp_path):
    root = repo_run_tests_fast_mapping_597(tmp_path, BASH_CFG, {"tests/a.py": "", "tests/b.py": ""})
    r = rt_run_tests_fast_mapping_597(root / "tests", "--fast", "a.py b.py", root=root)
    assert r.returncode == 0, r.stderr
    assert got_run_tests_fast_mapping_597(root) == ["tests/a.py", "tests/b.py"]

def test_quoted_list_never_one_argument(tmp_path):
    root = repo_run_tests_fast_mapping_597(tmp_path, BASH_CFG, {"tests/a.py": "", "tests/b.py": ""})
    r = rt_run_tests_fast_mapping_597(root, "--fast", "tests/a.py tests/b.py")
    assert r.returncode == 0, r.stderr
    assert got_run_tests_fast_mapping_597(root) == ["tests/a.py", "tests/b.py"]

def test_missing_py_with_pytest_test_file_is_usage_error(tmp_path):
    root = repo_run_tests_fast_mapping_597(tmp_path, {**BASH_CFG, "test_file": "python -m pytest {files} -q"})
    r = rt_run_tests_fast_mapping_597(root, "--fast", "tests/gone.py")
    assert r.returncode == 2
    assert "test path not found: tests/gone.py" in r.stderr

def test_missing_py_with_other_command_still_runs(tmp_path):
    root = repo_run_tests_fast_mapping_597(tmp_path, {**BASH_CFG, "test_file": "echo '1 passed' {files}"})
    r = rt_run_tests_fast_mapping_597(root, "--fast", "tests/gone.py")
    assert r.returncode == 0, r.stderr

SH_FILES = {"conftest.py": "", "tools/tests/a_test.sh": "echo hi\n"}

def test_builtin_runner_refuses_sh_test(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for rel, text in SH_FILES.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    r = rt_run_tests_fast_mapping_597(tmp_path, "--fast", "tools/tests/a_test.sh")
    assert r.returncode == 2
    assert "tools/tests/a_test.sh" in r.stderr and "**Tests:** cmd=" in r.stderr

def test_builtin_refusal_has_no_incident(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for rel, text in SH_FILES.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    r = rt_run_tests_fast_mapping_597(tmp_path, "--fast", "tools/tests/a_test.sh")
    assert r.returncode == 2
    inc = tmp_path / ".superlite" / "incidents.jsonl"
    assert "no-result" not in (inc.read_text(encoding="utf-8") if inc.exists() else "")
    assert not list((tmp_path / ".superlite").glob("no-result-*.log"))

def test_background_parent_refuses_sh_test(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for rel, text in SH_FILES.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    r = rt_run_tests_fast_mapping_597(tmp_path, "--fast", "tools/tests/a_test.sh", "--background")
    assert r.returncode == 2
    assert "summary:" not in r.stdout
    assert not list((tmp_path / ".superlite").glob("*.latest"))

def test_xcsift_swift_red_run_places_failure(tmp_path):
    site = tmp_path / "Tests" / "ArchitectureTests" / "PipelineConfigTests.swift"
    site.parent.mkdir(parents=True)
    site.write_text("import XCTest\n", encoding="utf-8")
    red = {**RED_XC, "failed_tests": [{**RED_XC["failed_tests"][0], "file": str(site)}]}
    root = repo_run_tests_fast_mapping_597(tmp_path, {"language": "swift", "test": "cat .superlite/red.json; exit 1"})
    (root / ".superlite" / "red.json").write_text(xc_dump(red), encoding="utf-8")
    r = rt_run_tests_fast_mapping_597(root, "--full")
    assert r.returncode == 1, r.stdout + r.stderr
    sm = summary_run_tests_fast_mapping_597(root)
    rel = "Tests/ArchitectureTests/PipelineConfigTests.swift"
    assert any(f.startswith(rel + "::") and "XCTAssertEqual failed" in f for f in sm["failures"]), sm["failures"]
    assert rel in sm["files"]

def test_xcsift_swift_green_run_passes(tmp_path):
    root = repo_run_tests_fast_mapping_597(tmp_path, {"language": "swift", "test": "cat .superlite/green.json"})
    (root / ".superlite" / "green.json").write_text(xc_dump(GREEN_XC), encoding="utf-8")
    r = rt_run_tests_fast_mapping_597(root, "--full")
    assert r.returncode == 0, r.stdout + r.stderr
    assert summary_run_tests_fast_mapping_597(root)["passed"] == 2

def test_xcsift_build_error_red_run_lists_it_once(tmp_path):
    obj = {"status": "failed", "errors": [{"file": "/src/App/Foo.swift", "message": "cannot find 'bar' in scope", "line": 10}],
           "summary": {"linker_errors": 0, "failed_tests": 0, "passed_tests": 1, "errors": 1, "warnings": 0}}
    root = repo_run_tests_fast_mapping_597(tmp_path, {"language": "swift", "test": "cat .superlite/red.json; exit 1"})
    (root / ".superlite" / "red.json").write_text(xc_dump(obj), encoding="utf-8")
    rt_run_tests_fast_mapping_597(root, "--full")
    sm = summary_run_tests_fast_mapping_597(root)
    assert len([f for f in sm["failures"] if "build error:" in f]) == 1, sm["failures"]

def test_xcsift_site_resolves_through_symlinked_tree(tmp_path):
    real = tmp_path / "real"
    (real / "Tests").mkdir(parents=True)
    site = real / "Tests" / "ATests.swift"
    site.write_text("import XCTest\n", encoding="utf-8")
    link = tmp_path / "link"
    link.symlink_to(real)
    red = {**RED_XC, "failed_tests": [{**RED_XC["failed_tests"][0], "file": str(site)}]}
    proj = tmp_path / "proj"
    proj.mkdir()
    root = repo_run_tests_fast_mapping_597(proj, {"language": "swift", "test": "cat red.json; exit 1"})
    (real / "red.json").write_text(xc_dump(red), encoding="utf-8")
    import os
    import types
    sl = root / ".superlite"
    class Args(types.SimpleNamespace):
        def __getattr__(self, name):
            return None

    a = Args(summary=str(sl / "test-summary.json"), log=str(sl / "incidents.jsonl"), ledger=str(sl / "ledger.md"), passthrough=None, limit=None, cli_env=None)
    old = Path.cwd()
    os.chdir(root)
    try:
        run_tests.run_other(a, {"command": "cat red.json; exit 1", "junit": None, "setup": None, "language": "swift"}, [], "full", cwd=str(link))
    finally:
        os.chdir(old)
    sm = json.loads((sl / "test-summary.json").read_text(encoding="utf-8"))
    assert "Tests/ATests.swift" in sm["files"], sm


# ---- test_run_tests_fast_tree
# An isolated --fast task run tests the whole working tree and names the overlay (#339).
CHECK = f"""#!/usr/bin/env bash
if grep -q BROKEN src/b.txt; then echo "error: BROKEN"; exit 1; fi
if [ -n "$CHECK_NEW" ]; then
  if [ ! -f src/c.txt ] || [ -f src/d.txt ]; then exit 1; fi
fi
echo "{OUT}"
"""

def fixture(tmp_path, env=None):
    plan = setup(tmp_path)
    with (tmp_path / ".git" / "info" / "exclude").open("a", encoding="utf-8") as fh:
        fh.write("_sl_home/\n")  # the test's superlite home is no project file
    (tmp_path / "src" / "b.txt").write_text("ok", encoding="utf-8")
    (tmp_path / "src" / "d.txt").write_text("d", encoding="utf-8")
    sl = tmp_path / ".superlite"
    (sl / "check.sh").write_text(CHECK, encoding="utf-8")
    spec = {"language": "swift", "test": "bash .superlite/check.sh", "test_file": "bash .superlite/check.sh",
            "isolate": True}
    if env:
        spec["env"] = env
    (sl / "test-cmd.json").write_text(json.dumps(spec), encoding="utf-8")
    git_run_tests_plan_fallback(tmp_path, "add", "-A")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "more")
    return plan

def test_fast_tree_carries_an_unowned_change(tmp_path):
    plan = fixture(tmp_path)
    (tmp_path / "src" / "b.txt").write_text("BROKEN", encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", "--task", "T1", "--plan", plan, cwd=tmp_path)
    assert cp.returncode == 1, cp.both
    assert summary(tmp_path)["failed"] >= 1
    assert "run_tests: tree .superlite/trees/T1 = base + all working-tree changes (--fast): 1 file" in cp.err

def test_fast_tree_carries_new_and_deleted_files(tmp_path):
    plan = fixture(tmp_path, env={"CHECK_NEW": "1"})
    (tmp_path / "src" / "c.txt").write_text("c", encoding="utf-8")
    (tmp_path / "src" / "d.txt").unlink()
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", "--task", "T1", "--plan", plan, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["passed"] == 2
    assert "(--fast): 2 files" in cp.err

def test_fast_tree_drops_a_reverted_change(tmp_path):
    plan = fixture(tmp_path)
    b = tmp_path / "src" / "b.txt"
    b.write_text("BROKEN", encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", "--task", "T1", "--plan", plan, cwd=tmp_path)
    assert cp.returncode == 1, cp.both
    b.write_text("ok", encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", "--task", "T1", "--plan", plan, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert "(--fast): 0 files" in cp.err

def test_full_task_tree_keeps_own_files_only(tmp_path):
    plan = fixture(tmp_path)
    (tmp_path / "src" / "b.txt").write_text("BROKEN", encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", "--task", "T1", "--plan", plan, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert "run_tests: tree .superlite/trees/T1 = base + T1's own changes: 0 files" in cp.err

def test_untask_fast_run_prints_no_tree_line(tmp_path):
    fixture(tmp_path)
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", cwd=tmp_path)
    assert "run_tests: tree " not in cp.err


# ---- test_run_tests_fast_tree_import_1133
# #1133: run_tests --fast in a worktree nested in the main checkout imports the worktree's package, not main's: a `uv run --no-project` command whose only environment is a .venv above the run root runs in the root's own `uv run --frozen --project` environment.
SCRIPTS_run_tests_fast_tree_import_1133 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_fast_tree_import_1133 = "run_tests"

CMD_run_tests_fast_tree_import_1133 = "uv run --no-project --with pytest python -m pytest a.py -q"

@pytest.fixture
def _no_virtual_env(monkeypatch):
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)

def touch(base, rel, text=""):
    p = base / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p

def uv_project(root):
    touch(root, "uv.lock")
    touch(root, "pyproject.toml", "[project]\nname = 'where1133'\n")

def nested(tmp_path):
    """A main checkout with a .venv and a worktree nested in it, as .claude/worktrees/wt."""
    main = tmp_path.resolve() / "main"
    touch(main, ".venv/bin/python")
    return main, main / ".claude" / "worktrees" / "wt"

@pytest.mark.usefixtures("_no_virtual_env")
def test_parent_venv_above_uv_root_runs_root_env(tmp_path):
    main, wt = nested(tmp_path)
    uv_project(wt)
    assert _pyrun.uv_project_env(CMD_run_tests_fast_tree_import_1133, wt, wt, {}) == (
        f"uv run --frozen --project {wt} --with pytest python -m pytest a.py -q",
        {},
        f"uv run --no-project would use {main / '.venv'}, which lies outside {wt}; running in {wt}'s own environment: uv run --frozen --project {wt} (#1133)",
    )

@pytest.mark.usefixtures("_no_virtual_env")
def test_task_tree_below_worktree_venv_runs_tree_env(tmp_path):
    main, wt = nested(tmp_path)
    touch(wt, ".venv/bin/python")
    tree = wt / ".superlite" / "trees" / "T1"
    uv_project(tree)
    cmd, env, note = _pyrun.uv_project_env(CMD_run_tests_fast_tree_import_1133, tree, tree, {})
    assert cmd == f"uv run --frozen --project {tree} --with pytest python -m pytest a.py -q"
    assert env == {}
    assert note.startswith(f"uv run --no-project would use {wt / '.venv'}, which lies outside {tree};")

@pytest.mark.usefixtures("_no_virtual_env")
def test_venv_in_root_untouched(tmp_path):
    main, wt = nested(tmp_path)
    uv_project(wt)
    touch(wt, ".venv/bin/python")
    assert _pyrun.uv_project_env(CMD_run_tests_fast_tree_import_1133, wt, wt, {}) == (CMD_run_tests_fast_tree_import_1133, {}, "")

@pytest.mark.usefixtures("_no_virtual_env")
@pytest.mark.parametrize("venv_at", [".", "packages/x"])
def test_run_folder_below_root_untouched(tmp_path, venv_at):
    main, wt = nested(tmp_path)
    uv_project(wt)
    touch(wt / venv_at, ".venv/bin/python")
    assert _pyrun.uv_project_env(CMD_run_tests_fast_tree_import_1133, wt, wt / "packages" / "x", {}) == (CMD_run_tests_fast_tree_import_1133, {}, "")

@pytest.mark.usefixtures("_no_virtual_env")
@pytest.mark.skipif(os.name == "nt", reason="symlink")
def test_symlinked_cwd_compares_resolved(tmp_path):
    real = tmp_path.resolve() / "real"
    uv_project(real)
    touch(real, ".venv/bin/python")
    link = tmp_path.resolve() / "link"
    link.symlink_to(real)
    assert _pyrun.uv_project_env(CMD_run_tests_fast_tree_import_1133, real, link, {}) == (CMD_run_tests_fast_tree_import_1133, {}, "")

@pytest.mark.usefixtures("_no_virtual_env")
def test_parent_venv_without_lock_notes_only(tmp_path):
    main, wt = nested(tmp_path)
    wt.mkdir(parents=True)
    assert _pyrun.uv_project_env(CMD_run_tests_fast_tree_import_1133, wt, wt, {}) == (
        CMD_run_tests_fast_tree_import_1133,
        {},
        f"uv run --no-project would use {main / '.venv'}, which lies outside {wt}, and {wt} has no uv.lock for an environment of its own; the tests may import that folder's package, not {wt}'s (#1133)",
    )

@pytest.mark.usefixtures("_no_virtual_env")
def test_virtual_env_wins_over_parent_venv(tmp_path):
    main, wt = nested(tmp_path)
    uv_project(wt)
    assert _pyrun.uv_project_env(CMD_run_tests_fast_tree_import_1133, wt, wt, {"VIRTUAL_ENV": str(main / ".venv")}) == (CMD_run_tests_fast_tree_import_1133, {}, "")

# A stand-in for uv. `run --project P` syncs P/.venv, whose editable install puts P/src on sys.path;
# `run --no-project` uses the first .venv from the cwd up, as uv does. site.txt names the folder an
# environment's editable install puts on sys.path (main's .venv names main's src: the .pth seen in #1133).
FAKE_UV_run_tests_fast_tree_import_1133 = r'''
import os
import sys
from pathlib import Path

args = sys.argv[2:]
env_dir, i = None, 0
while i < len(args) and args[i].startswith("-"):
    if args[i] == "--project":
        project = Path(args[i + 1])
        env_dir = project / ".venv"
        (env_dir / "bin").mkdir(parents=True, exist_ok=True)
        (env_dir / "bin" / "python").write_text("")
        (env_dir / "site.txt").write_text(str(project / "src"))
    i += 2 if args[i] in ("--project", "--with", "--python", "--group") else 1
if env_dir is None:
    here = Path.cwd()
    env_dir = next((f / ".venv" for f in (here, *here.parents) if (f / ".venv" / "site.txt").is_file()), None)
src = (env_dir / "site.txt").read_text() if env_dir else ""
os.execve(sys.executable, [sys.executable, *args[i + 1:]], {**os.environ, "PYTHONPATH": src})
'''

CFG_run_tests_fast_tree_import_1133 = {"language": "python", "test": "true",
       "test_file": "uv run --no-project --with pytest python -m pytest {files} -q -p no:cacheprovider"}

def checkout(tmp_path):
    main, wt = nested(tmp_path)
    touch(main, ".venv/site.txt", str(main / "src"))
    touch(main, "src/where1133/__init__.py", "WHERE = 'main'\n")
    uv_project(wt)
    touch(wt, "src/where1133/__init__.py", "WHERE = 'tree'\n")
    touch(wt, "tests/test_where.py", "import where1133\n\n\ndef test_imports_the_tree():\n    assert where1133.WHERE == 'tree'\n")
    touch(wt, ".superlite/test-cmd.json", json.dumps(CFG_run_tests_fast_tree_import_1133))
    return main, wt

def run_fast(wt, tmp_path):
    bindir = tmp_path / "fakebin"
    bindir.mkdir(exist_ok=True)
    (bindir / "fake_uv.py").write_text(FAKE_UV_run_tests_fast_tree_import_1133)
    uv = bindir / "uv"
    uv.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{bindir / "fake_uv.py"}" "$@"\n')
    uv.chmod(0o755)
    env = {k: v for k, v in os.environ.items()
           if k != "VIRTUAL_ENV" and not k.startswith(("SUPERLITE_FLEET_", "SUPERLITE_STATE_DIR"))}
    env["PATH"] = f"{bindir}{os.pathsep}{os.environ['PATH']}"
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_fast_tree_import_1133, "--fast", "tests/test_where.py"], cwd=wt, env=env,
                          capture_output=True, text=True, timeout=120)

@pytest.mark.usefixtures("_no_virtual_env")
@pytest.mark.skipif(os.name == "nt", reason="posix sh script")
def test_fast_in_nested_worktree_imports_the_worktree_package(tmp_path):
    main, wt = checkout(tmp_path)
    r = run_fast(wt, tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"running in {wt}'s own environment: uv run --frozen --project {wt} (#1133)" in r.stderr
    again = run_fast(wt, tmp_path)
    assert again.returncode == 0, again.stdout + again.stderr
    assert "(#1133)" not in again.stderr


# ---- test_run_tests_fast_tree_siblings
# A --fast task tree keeps the files of unfinished sibling tasks at base.
def repo_run_tests_fast_tree_siblings(tmp_path, files=("src/a.py", "src/b.py", "src/s.py", "src/c.py"), owns=("src/a.py", "src/b.py")):
    for f in files:
        p = tmp_path / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("base", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    plan = make_plan_run_tests_plan_fallback(tmp_path / "docs", [{"id": "T1", "owns": owns[0]}, {"id": "T2", "owns": owns[1]}], name="p.md")
    (tmp_path / ".superlite").mkdir()
    git_run_tests_plan_fallback(tmp_path, "init", "-q")
    git_run_tests_plan_fallback(tmp_path, "add", "-A")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "init")
    return plan

def call(tmp_path, plan, ledger, monkeypatch, task="T2"):
    monkeypatch.chdir(tmp_path)
    info = nt.parse_plan(str(plan))
    return rt.fast_overlay(".", task, info, str(ledger))

def test_fast_overlay_holds_unfinished_sibling_files(tmp_path, monkeypatch):
    plan = repo_run_tests_fast_tree_siblings(tmp_path)
    (tmp_path / "src/a.py").write_text("new", encoding="utf-8")
    (tmp_path / "src/b.py").write_text("new", encoding="utf-8")
    (tmp_path / "README.md").write_text("r", encoding="utf-8")
    assert call(tmp_path, plan, tmp_path / ".superlite" / "l.md", monkeypatch) == (["README.md", "src/b.py"], {"src/a.py": ["T1"]})

def test_committed_sibling_files_are_overlaid(tmp_path, monkeypatch):
    plan = repo_run_tests_fast_tree_siblings(tmp_path)
    (tmp_path / "src/a.py").write_text("new", encoding="utf-8")
    (tmp_path / "src/b.py").write_text("new", encoding="utf-8")
    (tmp_path / "README.md").write_text("r", encoding="utf-8")
    ledger = tmp_path / ".superlite" / "l.md"
    ledger.write_text("- commit T1 5e9dd8b464 x\n", encoding="utf-8")
    got = call(tmp_path, plan, ledger, monkeypatch)
    assert got == (["README.md", "src/a.py", "src/b.py"], {}), got

def test_own_file_shared_with_a_sibling_is_overlaid(tmp_path, monkeypatch):
    plan = repo_run_tests_fast_tree_siblings(tmp_path, owns=("src/s.py", "src/s.py"))
    (tmp_path / "src/s.py").write_text("new", encoding="utf-8")
    assert call(tmp_path, plan, tmp_path / ".superlite" / "l.md", monkeypatch) == (["src/s.py"], {})

def swift(tmp_path):
    cmd = f'{sys.executable} -c "print(\'{OUT}\')"'
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "swift", "test": cmd, "test_file": cmd, "isolate": True}), encoding="utf-8")

def test_fast_run_names_the_held_files(tmp_path):
    plan = repo_run_tests_fast_tree_siblings(tmp_path)
    swift(tmp_path)
    (tmp_path / "src/a.py").write_text("new", encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/b.py", "--task", "T2", "--plan", plan, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert "; kept at base: 1 file of unfinished T1" in cp.err
    assert (tmp_path / ".superlite/trees/T2/src/a.py").read_text(encoding="utf-8") == "base"

def test_claimed_file_of_unfinished_sibling_is_held(tmp_path):
    plan = repo_run_tests_fast_tree_siblings(tmp_path)
    swift(tmp_path)
    ledger = tmp_path / ".superlite" / "progress.md"
    ledger.write_text("- Ruling: T1 also commits src/c.py - why\n", encoding="utf-8")
    (tmp_path / "src/c.py").write_text("new", encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/b.py", "--task", "T2", "--plan", plan, "--ledger", ledger, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert (tmp_path / ".superlite/trees/T2/src/c.py").read_text(encoding="utf-8") == "base"

def test_ledger_is_read_once_per_fast_overlay(tmp_path, monkeypatch):
    plan = repo_run_tests_fast_tree_siblings(tmp_path)
    for f in ("src/a.py", "src/b.py", "README.md"):
        (tmp_path / f).write_text("new", encoding="utf-8")
    calls = []
    real = rt.ct.committed_tasks
    monkeypatch.setattr(rt.ct, "committed_tasks", lambda *a, **k: calls.append(1) or real(*a, **k))
    call(tmp_path, plan, tmp_path / ".superlite" / "l.md", monkeypatch)
    assert len(calls) == 1


# ---- test_run_tests_fleet_env
# run_tests drops every SUPERLITE_FLEET_* variable from the test subprocess environment (#219).
SCRIPTS_run_tests_fleet_env = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_fleet_env = "run_tests"

FLEET = {"SUPERLITE_FLEET_ROLE": "lead", "SUPERLITE_FLEET_PARENT_DIR": "/nowhere/.superlite",
         "SUPERLITE_FLEET_WORKER": "W9", "SUPERLITE_FLEET_AGENT": "lead", "SUPERLITE_FLEET_ACCOUNTS": "claude1"}

PYTEST_BODY = '''import os


def test_no_fleet_env():
    assert sorted(k for k in os.environ if k.startswith("SUPERLITE_FLEET_")) == []
    assert os.environ.get("KEEP_ME") == "1"
'''

CHECK_run_tests_fleet_env = '''import json, os, sys
fleet = sorted(k for k in os.environ if k.startswith("SUPERLITE_FLEET_"))
if len(sys.argv) > 1:
    with open(sys.argv[1], "w", encoding="utf-8") as fh:
        fh.write(json.dumps(fleet))
    sys.exit(0)
ok = fleet == ["SUPERLITE_FLEET_CONFIG"] and os.environ.get("SUPERLITE_FLEET_CONFIG") == "kept" and os.environ.get("KEEP_ME") == "1"
print("fleet:", fleet)
print("1 passed" if ok else "1 failed")
sys.exit(0 if ok else 1)
'''

def rt_run_tests_fleet_env(cwd, *args):
    env = {**os.environ, **FLEET, "KEEP_ME": "1", "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_fleet_env, *args], cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=120)

def counts(cp):
    return cp.stdout.strip().splitlines()[-1].split()[:2]

def test_pytest_run_drops_fleet_env(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_env.py").write_text(PYTEST_BODY, encoding="utf-8")
    cp = rt_run_tests_fleet_env(tmp_path, "--fast", "tests/test_env.py")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert counts(cp) == ["1", "0"], cp.stdout

def test_runner_command_and_setup_drop_fleet_env(tmp_path):
    (tmp_path / "check.py").write_text(CHECK_run_tests_fleet_env, encoding="utf-8")
    run = f"{shlex.quote(sys.executable)} {shlex.quote(str(tmp_path / 'check.py'))}"
    out = tmp_path / "setup-env.json"
    spec = {"language": "go", "test": run, "setup": f"{run} {shlex.quote(str(out))}",
            "env": {"SUPERLITE_FLEET_CONFIG": "kept"}}
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(spec), encoding="utf-8")
    cp = rt_run_tests_fleet_env(tmp_path, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert counts(cp) == ["1", "0"], cp.stdout
    assert json.loads(out.read_text(encoding="utf-8")) == ["SUPERLITE_FLEET_CONFIG"]

def test_child_env_strips_the_fleet_prefix(monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "lead")
    monkeypatch.setenv("SUPERLITE_STATE_DIR", "/x/.superlite")
    monkeypatch.setenv("XSUPERLITE_FLEET_Y", "1")
    env = run_tests.child_env({"SUPERLITE_FLEET_CONFIG": "kept"})
    assert "SUPERLITE_FLEET_ROLE" not in env
    assert "SUPERLITE_STATE_DIR" not in env and env["XSUPERLITE_FLEET_Y"] == "1"
    assert env["SUPERLITE_FLEET_CONFIG"] == "kept"
    assert run_tests.child_env() == {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_") and k not in run_tests.HOST_VARS}
    assert os.environ["SUPERLITE_FLEET_ROLE"] == "lead"


# ---- test_run_tests_suite_time_1509
# #1509: a green plain `run_tests --full` prints its suite time against a recorded base run, warns above 10 percent,
# and records its own time on a clean tree.
SCRIPTS_run_tests_suite_time_1509 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

DROP = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_STATE_DIR")

def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in DROP and not k.startswith("SUPERLITE_FLEET_")}
    env.update(PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", **extra)
    return env

def git_run_tests_suite_time_1509(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                          capture_output=True, text=True, env=clean_env()).stdout

@pytest.fixture
def repo_run_tests_suite_time_1509(tmp_path):
    root = tmp_path.resolve() / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    (root / ".gitignore").write_text(".superlite/\n__pycache__/\n.pytest_cache/\n", encoding="utf-8")
    git_run_tests_suite_time_1509(root, "init", "-q", "-b", "main")
    git_run_tests_suite_time_1509(root, "add", "-A")
    git_run_tests_suite_time_1509(root, "commit", "-q", "-m", "init")
    return root, tmp_path.resolve() / "home"

def rt_run_tests_suite_time_1509(root, home, *args):
    cp = subprocess.run([sys.executable, str(ENTRY), "run_tests", *map(str, args)], cwd=root,
                        capture_output=True, text=True, env=clean_env(SUPERLITE_HOME=str(home)), timeout=120)
    cp.both = cp.stdout + cp.stderr
    return cp

def rows(home):
    p = home / "suite-times.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

def summary_run_tests_suite_time_1509(root):
    return json.loads((root / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))

def warned_run(root, home):
    assert rt_run_tests_suite_time_1509(root, home, "--full").returncode == 0
    first = rows(home)
    assert len(first) == 1
    (home / "suite-times.jsonl").write_text(json.dumps({**first[0], "seconds": 0.001}) + "\n", encoding="utf-8")
    cp = rt_run_tests_suite_time_1509(root, home, "--full")
    assert cp.returncode == 0, cp.both
    return cp

def test_full_run_warns_against_base_row(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    cp = warned_run(root, home)
    head = git_run_tests_suite_time_1509(root, "rev-parse", "HEAD").strip()
    assert "run_tests: suite time" in cp.stderr
    assert "run_tests: WARNING: suite time" in cp.stderr
    s = summary_run_tests_suite_time_1509(root)
    assert "(#1509)" in s["warning"]
    assert s["suite_time"]["base_commit"] == head
    assert s["suite_time"]["base_seconds"] == 0.001

def test_packet_rows_show_suite_warning(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    warned_run(root, home)
    assert any("(#1509)" in r for r in pt_review_run_tests_suite_time_1509.warning_rows(summary_run_tests_suite_time_1509(root)["warning"]))

def test_full_run_no_base_row(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    cp = rt_run_tests_suite_time_1509(root, home, "--full")
    assert cp.returncode == 0, cp.both
    assert "no base run recorded" in cp.stderr
    assert "#1509" not in summary_run_tests_suite_time_1509(root).get("warning", "")

def test_full_run_records_clean_tree(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    assert rt_run_tests_suite_time_1509(root, home, "--full").returncode == 0
    (row,) = rows(home)
    assert row["commit"] == git_run_tests_suite_time_1509(root, "rev-parse", "HEAD").strip()
    assert row["host"] == socket.gethostname()
    assert Path(row["repo"]) == (root / ".git").resolve()
    assert row["command"] and row["tests"] == 1
    assert isinstance(row["seconds"], float) and row["at"]

def test_dirty_tree_not_recorded(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    (root / "x.txt").write_text("x", encoding="utf-8")
    cp = rt_run_tests_suite_time_1509(root, home, "--full")
    assert cp.returncode == 0, cp.both
    assert "run_tests: suite time" in cp.stderr
    assert rows(home) == []

def test_env_and_task_runs_skip_suite_time(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    for args in (("--full", "--env", "K=V"), ("--full", "--task", "T1")):
        cp = rt_run_tests_suite_time_1509(root, home, *args)
        assert cp.returncode == 0, (args, cp.both)
        assert "run_tests: suite time" not in cp.stderr, (args, cp.both)
    assert rows(home) == []

def test_red_full_run_skips_suite_time(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    (root / "tests" / "test_b.py").write_text("def test_b():\n    assert False\n", encoding="utf-8")
    git_run_tests_suite_time_1509(root, "add", "-A")
    git_run_tests_suite_time_1509(root, "commit", "-q", "-m", "red")
    cp = rt_run_tests_suite_time_1509(root, home, "--full")
    assert cp.returncode == 1, cp.both
    assert "run_tests: suite time" not in cp.stderr
    assert rows(home) == []

GIT_IN_TEST = ("import os, subprocess\n"
               "ENV = {k: v for k, v in os.environ.items() if k not in ('GIT_DIR', 'GIT_INDEX_FILE', 'GIT_WORK_TREE')}\n"
               "def git(*args):\n"
               "    subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *args], check=True, capture_output=True, env=ENV)\n")

def test_head_moved_during_run_not_recorded(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    (root / "tests" / "test_a.py").write_text(GIT_IN_TEST + "def test_a():\n    open('n.txt', 'w').write('n')\n"
                                             "    git('add', 'n.txt')\n    git('commit', '-q', '-m', 'moved')\n", encoding="utf-8")
    git_run_tests_suite_time_1509(root, "add", "-A")
    git_run_tests_suite_time_1509(root, "commit", "-q", "-m", "committing test")
    cp = rt_run_tests_suite_time_1509(root, home, "--full")
    assert cp.returncode == 0, cp.both
    assert "run_tests: suite time" in cp.stderr
    assert rows(home) == []

def test_dirty_at_start_not_recorded(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    (root / "a.txt").write_text("base", encoding="utf-8")
    (root / "tests" / "test_a.py").write_text("def test_a():\n    open('a.txt', 'w').write('base')\n", encoding="utf-8")
    git_run_tests_suite_time_1509(root, "add", "-A")
    git_run_tests_suite_time_1509(root, "commit", "-q", "-m", "reverting test")
    (root / "a.txt").write_text("dirty", encoding="utf-8")
    cp = rt_run_tests_suite_time_1509(root, home, "--full")
    assert cp.returncode == 0, cp.both
    assert git_run_tests_suite_time_1509(root, "status", "--porcelain", "--", ".", ":(exclude).superlite") == ""
    assert rows(home) == []

def test_eligible_excludes_destination_mutation_task_worker_env_record(monkeypatch):
    import argparse
    from superlite.workflow import run_tests
    for k in ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_AGENT", "SUPERLITE_FLEET_ROLE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(run_tests, "ENV_RUN", [])
    monkeypatch.setattr(run_tests, "STAMP", None)
    monkeypatch.setattr(run_tests, "RECORDING", False)
    monkeypatch.setattr(run_tests, "EXIT_CAUSE", None)
    green = {"passed": 3, "failed": 0, "skipped": 0}

    def ns(**kw):
        return argparse.Namespace(**{"task": None, "worker": None, "mutate": None, "destination": [], **kw})

    ok = run_tests.suite_time_eligible
    assert ok(ns(), "full", green) is True
    assert ok(ns(), "fast", green) is False
    assert ok(ns(destination=["platform=iOS Simulator,name=iPhone 17"]), "full", green) is False
    assert ok(ns(mutate=("/p", "/p/.superlite/mutate/M")), "full", green) is False
    assert ok(ns(task="T1"), "full", green) is False
    assert ok(ns(worker="W3"), "full", green) is False
    assert ok(ns(), "full", {"passed": 3, "failed": 1, "skipped": 0}) is False
    assert ok(ns(), "full", {"passed": 0, "failed": 0, "skipped": 2}) is False
    monkeypatch.setattr(run_tests, "ENV_RUN", ["K=V"])
    assert ok(ns(), "full", green) is False
    monkeypatch.setattr(run_tests, "ENV_RUN", [])
    monkeypatch.setattr(run_tests, "RECORDING", True)
    assert ok(ns(), "full", green) is False

def test_docs_row_names_launcher_time():
    docs = (SCRIPTS_run_tests_suite_time_1509.parents[2] / "docs" / "tools.md").read_text(encoding="utf-8")
    row = next(line for line in docs.splitlines() if "(#1509)" in line and "suite time" in line)
    assert "wall time" in row and "maxapp remote" in row
    assert "600" in row and "newest 500" in row

def test_passthrough_args_are_part_of_the_command(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    (root / ".superlite").mkdir()
    cmd = f'"{sys.executable}" -m pytest -q --junitxml={{junit}}'
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "shell", "test": cmd, "junit": "{junit}"}), encoding="utf-8")
    for args in (("--full",), ("--full", "--", "-x")):
        cp = rt_run_tests_suite_time_1509(root, home, *args)
        assert cp.returncode == 0, cp.both
    plain, gated = rows(home)
    assert gated["command"] != plain["command"] and gated["command"].endswith("-- -x")


# ---- test_run_tests_full_predict_1703
# #1703: a --full run's predicted length comes from run_min or from this command's own suite-time rows, never from
# the median of every command's ledger lines.
SCRIPTS_run_tests_full_predict_1703 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

CMD_run_tests_full_predict_1703 = "cmd A"

@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(h))
    return h

@pytest.fixture
def proj_run_tests_full_predict_1703(tmp_path):
    root = tmp_path / "proj"
    (root / ".superlite").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    git_run_tests_suite_time_1509(root, "init", "-q", "-b", "main")
    return root

def put(root, seconds, command=CMD_run_tests_full_predict_1703, **extra):
    row = {"repo": str(state.common_dir(state.git_root(root))), "host": socket.gethostname(), "command": command,
           "commit": "c", "tree": "t", "seconds": seconds, **extra}
    suite_time.record(suite_time.default_path(), row)

def ledger_run_tests_full_predict_1703(root, mode, n, seconds):
    p = root / ".superlite" / "progress.md"
    p.parent.mkdir(exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        for _ in range(n):
            fh.write(f"- tests {mode} passed=3 failed=0 skipped=0 seconds={seconds}\n")

def test_full_ignores_ledger_of_other_commands(proj_run_tests_full_predict_1703, home):
    ledger_run_tests_full_predict_1703(proj_run_tests_full_predict_1703, "full", 3, 24.0)
    assert run_tests.predicted_length(proj_run_tests_full_predict_1703, "full", CMD_run_tests_full_predict_1703) == (None, None)
    assert run_tests.predicted_length(proj_run_tests_full_predict_1703, "full") == (None, None)

def test_full_from_own_rows(proj_run_tests_full_predict_1703, home):
    for s in (600.0, 620.0, 640.0):
        put(proj_run_tests_full_predict_1703, s)
    put(proj_run_tests_full_predict_1703, 24.0, command="cmd B")
    assert run_tests.predicted_length(proj_run_tests_full_predict_1703, "full", CMD_run_tests_full_predict_1703) == (620.0, "median of 3 suite-time runs of this command")

def test_full_newest_five(proj_run_tests_full_predict_1703, home):
    for s in range(10, 80, 10):
        put(proj_run_tests_full_predict_1703, float(s))
    assert run_tests.predicted_length(proj_run_tests_full_predict_1703, "full", CMD_run_tests_full_predict_1703) == (50.0, "median of 5 suite-time runs of this command")

def test_full_one_row_wording(proj_run_tests_full_predict_1703, home):
    put(proj_run_tests_full_predict_1703, 90.0)
    assert run_tests.predicted_length(proj_run_tests_full_predict_1703, "full", CMD_run_tests_full_predict_1703) == (90.0, "median of 1 suite-time run of this command")

def test_full_skips_carried_rows(proj_run_tests_full_predict_1703, home):
    put(proj_run_tests_full_predict_1703, 100.0)
    for _ in range(3):
        put(proj_run_tests_full_predict_1703, 100.0, **{"from": "abc"})
    put(proj_run_tests_full_predict_1703, 300.0)
    assert run_tests.predicted_length(proj_run_tests_full_predict_1703, "full", CMD_run_tests_full_predict_1703) == (200.0, "median of 2 suite-time runs of this command")

def test_full_other_host_or_repo_ignored(proj_run_tests_full_predict_1703, home):
    put(proj_run_tests_full_predict_1703, 50.0, host="elsewhere")
    put(proj_run_tests_full_predict_1703, 50.0, repo="/other/.git")
    assert run_tests.predicted_length(proj_run_tests_full_predict_1703, "full", CMD_run_tests_full_predict_1703) == (None, None)

def test_run_min_wins(proj_run_tests_full_predict_1703, home):
    (proj_run_tests_full_predict_1703 / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "shell", "test": "echo 1 passed", "run_min": {"full": 4}}), encoding="utf-8")
    put(proj_run_tests_full_predict_1703, 10.0)
    assert run_tests.predicted_length(proj_run_tests_full_predict_1703, "full", CMD_run_tests_full_predict_1703) == (240.0, "run_min in test-cmd.json")

def test_fast_unchanged(proj_run_tests_full_predict_1703, home):
    ledger_run_tests_full_predict_1703(proj_run_tests_full_predict_1703, "fast", 3, 30.0)
    assert run_tests.predicted_length(proj_run_tests_full_predict_1703, "fast") == (30.0, "median of 3 ledger runs")

def test_suite_key_configured():
    a = argparse.Namespace(passthrough=["-x"], marker=None)
    assert run_tests.suite_key(a, {"command": "echo 1 passed", "python": False}) == "echo 1 passed -- -x"
    a = argparse.Namespace(passthrough=[], marker=None)
    assert run_tests.suite_key(a, {"command": "echo 1 passed", "python": False}) == "echo 1 passed"

def meta_of(root, home, *args):
    cp = rt_run_tests_suite_time_1509(root, home, *args, "--background")
    assert cp.returncode == 0, cp.both
    line = next(x for x in cp.stdout.splitlines() if x.startswith("summary: "))
    summary = Path(line[len("summary: "):])
    meta = json.loads(summary.with_suffix(".meta").read_text(encoding="utf-8"))
    rt_run_tests_suite_time_1509(root, home, "--wait", summary)
    return meta

def test_background_full_meta_configured(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    (root / ".superlite").mkdir()
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "shell", "test": f'"{sys.executable}" -c "import time; time.sleep(0.3); print(\'1 passed\')"', "junit": "{junit}"}), encoding="utf-8")
    cp = rt_run_tests_suite_time_1509(root, home, "--full")
    assert cp.returncode == 0, cp.both
    (row,) = rows(home)
    meta = meta_of(root, home, "--full")
    assert meta["predicted"] == row["seconds"]
    assert meta["predicted_from"] == "median of 1 suite-time run of this command"

def test_background_full_meta_builtin_pytest(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    assert rt_run_tests_suite_time_1509(root, home, "--full").returncode == 0
    (row,) = rows(home)
    meta = meta_of(root, home, "--full")
    assert meta["predicted"] == row["seconds"]

def test_background_full_meta_none_without_rows(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    assert meta_of(root, home, "--full")["predicted"] is None

def test_background_task_full_no_ledger_median(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    ledger_run_tests_full_predict_1703(root, "full", 3, 24.0)
    assert meta_of(root, home, "--full", "--task", "T1")["predicted"] is None

def test_background_env_full_no_rows(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    assert rt_run_tests_suite_time_1509(root, home, "--full").returncode == 0
    assert meta_of(root, home, "--full", "--env", "K=V")["predicted"] is None

def test_full_non_git_folder_has_no_own_rows(tmp_path, home):
    root = tmp_path / "plain"
    (root / ".superlite").mkdir(parents=True)
    suite_time.record(suite_time.default_path(), {"repo": "None", "host": socket.gethostname(), "command": CMD_run_tests_full_predict_1703,
                                                  "commit": "c", "tree": "t", "seconds": 90.0})
    assert run_tests.own_rows_length(root, CMD_run_tests_full_predict_1703) == (None, None)
    assert run_tests.predicted_length(root, "full", CMD_run_tests_full_predict_1703) == (None, None)

def test_full_skips_rows_with_unusable_seconds(proj_run_tests_full_predict_1703, home):
    put(proj_run_tests_full_predict_1703, 100.0)
    put(proj_run_tests_full_predict_1703, float("inf"))
    put(proj_run_tests_full_predict_1703, float("nan"))
    put(proj_run_tests_full_predict_1703, 10 ** 400)
    put(proj_run_tests_full_predict_1703, 200.0)
    assert run_tests.predicted_length(proj_run_tests_full_predict_1703, "full", CMD_run_tests_full_predict_1703) == (150.0, "median of 2 suite-time runs of this command")

def test_background_remote_command_reads_no_default_rows(repo_run_tests_suite_time_1509):
    root, home = repo_run_tests_suite_time_1509
    assert rt_run_tests_suite_time_1509(root, home, "--full").returncode == 0
    assert rows(home)
    assert run_tests.plain_full(argparse.Namespace(task=None, remote="echo hi")) is False
    assert meta_of(root, home, "--remote", "echo hi")["predicted"] is None

def test_suite_key_with_argv_asks_no_runner(monkeypatch):
    def gone(*a, **k):
        raise AssertionError("second runner lookup")
    monkeypatch.setattr(run_tests.testcmd, "python_command", gone)
    a = argparse.Namespace(passthrough=["-x"], marker=None)
    argv = ["py", "-m", "pytest", "--junitxml=/tmp/q/junit.xml", "-x"]
    assert run_tests.suite_key(a, None, argv, "/tmp/q/junit.xml") == "py -m pytest --junitxml={junit} -x"

@pytest.mark.parametrize("junit", ["/tmp/a b/junit.xml", "C:\\Temp\\a b\\junit.xml", "/tmp/plain/junit.xml"])
def test_suite_key_junit_path_never_leaves_quotes(junit):
    a = argparse.Namespace(passthrough=[], marker=None)
    key = run_tests.suite_key(a, None, ["py", "-m", "pytest", f"--junitxml={junit}"], junit)
    assert key == "py -m pytest --junitxml={junit}"

def test_full_reads_legacy_quoted_junit_rows(proj_run_tests_full_predict_1703, home, monkeypatch):
    put(proj_run_tests_full_predict_1703, 80.0, command="py -m pytest '--junitxml={junit}'")
    assert run_tests.predicted_length(proj_run_tests_full_predict_1703, "full", "py -m pytest --junitxml={junit}") == (80.0, "median of 1 suite-time run of this command")

def test_temp_path_with_spaces_keys_like_the_parent(repo_run_tests_suite_time_1509, tmp_path):
    import subprocess
    root, home = repo_run_tests_suite_time_1509
    spaced = tmp_path / "a b"
    spaced.mkdir()
    cp = subprocess.run([sys.executable, str(ENTRY), "run_tests", "--full"], cwd=root, capture_output=True, text=True, timeout=120,
                        env=clean_env(SUPERLITE_HOME=str(home), TMPDIR=str(spaced)))
    assert cp.returncode == 0, cp.stdout + cp.stderr
    (row,) = rows(home)
    assert "--junitxml={junit}" in row["command"] and "'" not in row["command"]
    assert meta_of(root, home, "--full")["predicted"] == row["seconds"]


# ---- test_run_tests_gate_args_1199
# #1199: pass-through words that only add gates or warnings keep a --full run full.
@pytest.mark.parametrize("args", [
    [],
    ["--cov=pkg", "--cov-fail-under=90"],
    ["--cov", "src", "--cov-report", "term-missing", "-x", "--maxfail", "3", "-W", "error", "-p", "no:randomly"],
    ["--exitfirst", "--maxfail=2", "-Werror", "-pno:randomly", "--no-cov-on-fail", "--cov-branch",
     "--pythonwarnings=ignore", "--no-cov"],
    ["--cov"],
])
def test_gate_words_do_not_select(args):
    assert run_tests.selects_tests(args) is False

@pytest.mark.parametrize("args", [
    ["tests/test_a.py"],
    ["-k", "slow"],
    ["-m", "not slow"],
    ["--cov=pkg", "tests/test_a.py::test_x"],
    ["--lf"],
    ["--maxfail", "3", "tests"],
    ["--deselect", "tests/a.py::t"],
])
def test_selecting_words_select(args):
    assert run_tests.selects_tests(args) is True

def pytest_project_run_tests_gate_args_1199(tmp_path):
    """A project whose test-cmd.json command is pytest (a script named pytest), so the gate list applies."""
    project_run_tests_env_args_598(tmp_path)
    (tmp_path / "pytest").write_text(RUNNER, encoding="utf-8")
    cfg = tmp_path / ".superlite" / "test-cmd.json"
    cfg.write_text(run_tests.json.dumps({"language": "shell", "test": "sh pytest"}), encoding="utf-8")
    return tmp_path

def test_narrowed_uses_selects_tests():
    def ns(words):
        return Namespace(fast=None, affected=False, marker=None, passthrough=words, gate_pytest=True)

    assert run_tests.narrowed(ns(["--maxfail=1"])) is False
    assert run_tests.narrowed(ns(["-k", "x"])) is True

def test_full_run_with_gate_args_is_full(tmp_path):
    pytest_project_run_tests_gate_args_1199(tmp_path)
    cp = run_run_tests_env_args_598(tmp_path, "--full", "--", "--maxfail=3")
    assert cp.returncode == 0, cp.both
    assert read_run_tests_env_args_598(tmp_path, "args.txt") == "--maxfail=3"
    assert summary_run_tests_env_args_598(tmp_path)["mode"] == "full"
    assert any(line.startswith("- tests full") for line in read_run_tests_env_args_598(tmp_path, "ledger.md").splitlines())

def test_full_run_with_k_is_fast(tmp_path):
    pytest_project_run_tests_gate_args_1199(tmp_path)
    cp = run_run_tests_env_args_598(tmp_path, "--full", "--", "-k", "test_ok")
    assert cp.returncode == 0, cp.both
    assert summary_run_tests_env_args_598(tmp_path)["mode"] == "fast"

def test_background_pointer_mode_full(tmp_path):
    pytest_project_run_tests_gate_args_1199(tmp_path)
    cp = run_run_tests_env_args_598(tmp_path, "--full", "--background", "--", "--cov-fail-under=0")
    assert cp.returncode == 0, cp.both
    pointer = run_tests.pointer_path(str(tmp_path / ".superlite" / "test-summary.json"))
    mode = run_tests.json.loads(Path(pointer).read_text(encoding="utf-8"))["mode"]
    done = run_run_tests_env_args_598(tmp_path, "--wait", cp.stdout.strip().splitlines()[-1].split()[-1])
    assert done.returncode == 0, done.both
    assert mode == "full"

@pytest.mark.parametrize("tail, calls", [(["--", "--maxfail=1"], 0), ([], 1)])
def test_gate_args_skip_stamp_hit(tmp_path, monkeypatch, tail, calls):
    pytest_project_run_tests_gate_args_1199(tmp_path)
    env = child_env_run_tests_env_args_598(tmp_path)
    for key in [k for k in run_tests.os.environ if k.startswith("SUPERLITE_")]:
        monkeypatch.delenv(key)
    for key, value in env.items():
        if key.startswith("SUPERLITE_"):
            monkeypatch.setenv(key, value)
    monkeypatch.chdir(tmp_path)
    seen = []
    monkeypatch.setattr(run_tests, "stamp_hit", lambda *a: seen.append(a))
    sl = tmp_path / ".superlite"
    code = run_tests.main(["--log", str(sl / "incidents.jsonl"), "--ledger", str(sl / "ledger.md"),
                           "--summary", str(sl / "test-summary.json"), "--full", *tail])
    assert code == 0
    assert len(seen) == calls

def test_non_pytest_runner_narrows_on_any_word(tmp_path):
    project_run_tests_env_args_598(tmp_path)  # `sh runner.sh`: a gate word of pytest's list can select tests for another runner (F-T1-2)
    cp = run_run_tests_env_args_598(tmp_path, "--full", "--", "-p", "crate")
    assert cp.returncode == 0, cp.both
    assert read_run_tests_env_args_598(tmp_path, "args.txt") == "-p crate"
    assert summary_run_tests_env_args_598(tmp_path)["mode"] == "fast"
    assert not (tmp_path / ".superlite" / "test-summary-full.json").exists()

def test_selects_tests_without_gates_narrows_on_any_word():
    assert run_tests.selects_tests(["-p", "crate"], gates=False) is True
    assert run_tests.selects_tests([], gates=False) is False


# ---- test_run_tests_gate_queue_1372
# run_tests tells a run killed while queued at a build gate from a failed test, and leaves closed queue spans out of --limit (#1372).
SCRIPTS_run_tests_gate_queue_1372 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_gate_queue_1372 = "run_tests"

GATE = "maxapp: waiting for the build gate (cpu; 1 running, 1 waiting)"

SLOT = "maxapp pool: waiting for a build slot (local 2 of 2 in use)"

def project_run_tests_gate_queue_1372(tmp_path, cmd):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "go", "isolate": False, "test": cmd, "test_file": cmd}), encoding="utf-8")
    return tmp_path

def incidents_run_tests_gate_queue_1372(tmp_path):
    p = tmp_path / ".superlite" / "incidents.jsonl"
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else []

def test_not_started_examples():
    assert run_tests.not_started(f"x\n{GATE}\n") == GATE
    assert run_tests.not_started(f"{SLOT}\nmaxapp pool: running on mini\n") is None
    assert run_tests.not_started("") is None

def test_queue_spans():
    q = run_tests.QueueSpans()
    q.feed(0, "job.sh: waiting for a free job slot\n")
    q.feed(5, "collected 3 items\n")
    assert q.closed() == 5.0
    q = run_tests.QueueSpans()
    q.feed(0, "job.sh: waiting for a free job slot\n")
    assert q.closed() == 0.0
    q = run_tests.QueueSpans()
    q.feed(1, "job.sh: waiting for a ")
    q.feed(2, "free job slot\n")
    q.feed(4, "building\n")
    assert q.closed() == 2.0
    q = run_tests.QueueSpans()
    q.feed(0, f"{GATE}\n")
    q.feed(2, "go\n")
    q.feed(3, f"{SLOT}\n\n")
    q.feed(7, "ok\n")
    assert q.closed() == 6.0

def test_run_tree_extend():
    r = _pyrun.run_tree(["sh", "-c", "sleep 2; echo done"], timeout=1, extend=lambda: 5.0, capture_output=True)
    assert r.returncode == 0
    assert b"done" in r.stdout
    with pytest.raises(subprocess.TimeoutExpired):
        _pyrun.run_tree(["sh", "-c", "sleep 30"], timeout=1, extend=lambda: 0.0, capture_output=True)

def test_limit_kill_while_queued_is_not_started(tmp_path):
    project_run_tests_gate_queue_1372(tmp_path, f"sh -c 'echo \"{GATE}\" >&2; sleep 30'")
    r = run_run_tests_plan_fallback(RUN_TESTS_run_tests_gate_queue_1372, "--full", "--limit", "2", cwd=tmp_path)
    assert r.returncode == 2
    s = summary(tmp_path)
    assert s["passed"] == 0 and s["failed"] == 0
    assert GATE in s["not_started"]
    assert s["error"].startswith("not started: queued at the build gate when the wall-clock limit (2 s) stopped the run")
    assert not incidents_run_tests_gate_queue_1372(tmp_path)
    w = run_run_tests_plan_fallback(RUN_TESTS_run_tests_gate_queue_1372, "--wait", str(tmp_path / ".superlite" / "test-summary.json"), "--timeout", "5", cwd=tmp_path)
    assert [ln for ln in w.err.splitlines() if ln.strip()][-1].startswith("tests (full): not started")

def test_limit_kill_after_output_stays_failed(tmp_path):
    project_run_tests_gate_queue_1372(tmp_path, f"sh -c 'echo \"{GATE}\" >&2; echo building >&2; sleep 30'")
    r = run_run_tests_plan_fallback(RUN_TESTS_run_tests_gate_queue_1372, "--full", "--limit", "2", cwd=tmp_path)
    assert r.returncode == 2
    s = summary(tmp_path)
    assert s["failed"] == 1
    assert s["error"].startswith("wall-clock limit")
    assert incidents_run_tests_gate_queue_1372(tmp_path)

def test_closed_queue_span_not_counted(tmp_path):
    """Twelve 0.5 s queue spans: the run outlives --limit 5, yet only the second before the first poll and one step count, so up to 3.5 s of start or step delay under load still passes (#1553)."""
    running = "maxapp pool: running on mini"
    step = f'sleep 0.5; printf "%s\\n%s\\n" "{running}" "{SLOT}" >&2'
    project_run_tests_gate_queue_1372(tmp_path, f"sh -c 'echo \"{SLOT}\" >&2; for i in 1 2 3 4 5 6 7 8 9 10 11 12; do {step}; done; echo \"{running}\" >&2; echo ok'")
    r = run_run_tests_plan_fallback(RUN_TESTS_run_tests_gate_queue_1372, "--full", "--limit", "5", cwd=tmp_path)
    assert r.returncode == 0, r.both
    s = summary(tmp_path)
    assert s.get("error") is None
    assert s["seconds"] > 5

def test_queue_reader_takes_all_new_bytes(monkeypatch):
    """One extend() call reads every new byte (not the first 64 KiB only), so a span closes when its next line arrives."""
    ticks = iter(range(100, 200))
    monkeypatch.setattr(run_tests.time, "monotonic", lambda: float(next(ticks)))
    seen = []

    def fake_run_tree(cmd, stdout=None, stderr=None, timeout=None, extend=lambda: 0.0, **kw):
        stdout.write((SLOT + "\n" + "a" * 70000 + "\n").encode())
        stdout.flush()
        seen.append(extend())
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(run_tests.pyrun, "run_tree", fake_run_tree)
    run_tests.run_captured(["x"], limit=5)
    assert seen[0] > 0


# ---- test_run_tests_gui_session_561
# #561 / B119: run_tests stops with ENV-ERROR outside the macOS GUI session or with an unreachable test runner; located pytest ids.
MAC_run_tests_gui_session_561 = "xcodebuild test -scheme App -destination 'platform=macOS'"

GREEN_run_tests_gui_session_561 = ("echo \"Test Case '-[AppTests.T test_a]' passed (0.001 seconds).\"\n"
         "echo 'Executed 1 test, with 0 failures (0 unexpected) in 0.001 (0.002) seconds'\n")

TMD = ("Testing failed:\n\tFailed to establish communication with the test runner. (Underlying Error: The connection to "
       "service named com.apple.testmanagerd.control was invalidated: failed at lookup with error 3 - No such process.)\n"
       "\tTest session results, code coverage, and logs:\n\t\t/tmp/x.xcresult\n\n** TEST FAILED **\n")

PROBE = ("bringing up nodes...\n\n.F    [100%]\n=================================== FAILURES ===================================\n"
         "___________________________________ test_bad ___________________________________\n"
         "[gw1] linux -- Python 3.12.3 /usr/bin/python\n\n    def test_bad():\n>       assert 5.23 < 5\nE       assert 5.23 < 5\n\n"
         "tests/test_probe.py:5: AssertionError\n=========================== short test summary info ============================\n"
         "FAILED tests/test_probe.py::test_bad - assert 5.23 < 5\n1 failed, 1 passed in 0.31s\nmaxapp remote: command exited 1\n")

def script(path, body):
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)

def project_run_tests_gui_session_561(tmp_path, kind="Background", xcode=GREEN_run_tests_gui_session_561, xcode_exit=0, **cfg):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "bin").mkdir()
    script(tmp_path / "bin" / "launchctl", f"echo {kind}")
    (tmp_path / "tmd.txt").write_text(TMD, encoding="utf-8")
    script(tmp_path / "bin" / "xcodebuild", f"touch '{tmp_path}/ran.txt'\n{xcode}exit {xcode_exit}")
    cfg = {"language": "swift", "test": MAC_run_tests_gui_session_561, **cfg}
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    return tmp_path

def run_run_tests_gui_session_561(tmp_path, *args, env_extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") or k == "SUPERLITE_USER_TEST_CMD"}
    env.update(SUPERLITE_HOME=str(tmp_path / "home"), SUPERLITE_DISK_FLOOR_GB="0", SUPERLITE_DISK_WARN_GB="0",
               SUPERLITE_MACHINE_LIMIT="0", PYTHONIOENCODING="utf-8", PATH=str(tmp_path / "bin") + os.pathsep + os.environ["PATH"],
               **(env_extra or {}))
    sl = tmp_path / ".superlite"
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, "--log", str(sl / "incidents.jsonl"), "--ledger", str(sl / "ledger.md"),
                         "--summary", str(sl / "test-summary.json"), *args], capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)
    cp.both = cp.stdout + cp.stderr
    return cp

def test_preflight_stops_background(tmp_path):
    project_run_tests_gui_session_561(tmp_path, setup=f"touch '{tmp_path}/setup.txt'")
    cp = run_run_tests_gui_session_561(tmp_path, "--full")
    assert cp.returncode == 2, cp.both
    assert "run_tests: ENV-ERROR: no macOS GUI session (launchctl managername: Background" in cp.stderr
    assert summary(tmp_path)["error"].startswith("ENV-ERROR: ")
    assert not (tmp_path / "ran.txt").exists()
    assert not (tmp_path / "setup.txt").exists()

def test_preflight_aqua_runs(tmp_path):
    project_run_tests_gui_session_561(tmp_path, kind="Aqua")
    cp = run_run_tests_gui_session_561(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["passed"] == 1

def test_ios_destination_not_checked(tmp_path):
    project_run_tests_gui_session_561(tmp_path, test="xcodebuild test -scheme App -destination 'platform=iOS Simulator,name=iPhone 16'")
    cp = run_run_tests_gui_session_561(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert (tmp_path / "ran.txt").exists()

def test_lock_false_not_checked(tmp_path):
    project_run_tests_gui_session_561(tmp_path, lock=False)
    cp = run_run_tests_gui_session_561(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert (tmp_path / "ran.txt").exists()

def test_gui_check_off(tmp_path):
    project_run_tests_gui_session_561(tmp_path)
    cp = run_run_tests_gui_session_561(tmp_path, "--full", env_extra={"SUPERLITE_GUI_CHECK": "0"})
    assert cp.returncode == 0, cp.both
    assert (tmp_path / "ran.txt").exists()

def test_runner_unreachable_env_error(tmp_path):
    project_run_tests_gui_session_561(tmp_path, kind="Aqua", xcode="cat tmd.txt\n", xcode_exit=65)
    cp = run_run_tests_gui_session_561(tmp_path, "--full")
    assert cp.returncode == 2, cp.both
    s = summary(tmp_path)
    assert s["error"].startswith("ENV-ERROR: xcodebuild could not reach its test runner")
    assert not [f for f in s.get("failures", []) if " to" in f or f.startswith("to")]
    assert "no-result log" in cp.stderr

def remote_project(tmp_path, out):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "out.txt").write_text(out, encoding="utf-8")
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "python", "test": "cat out.txt; exit 1", "lock": False}), encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "bin").mkdir()

def test_remote_pytest_id_located(tmp_path):
    remote_project(tmp_path, PROBE)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_probe.py").write_text("def test_bad():\n    assert 5.23 < 5\n", encoding="utf-8")
    run_run_tests_gui_session_561(tmp_path, "--full")
    s = summary(tmp_path)
    assert s["failures"] == ["tests/test_probe.py::test_bad: assert 5.23 < 5"], s
    assert s["files"] == {"tests/test_probe.py": [0, 1]}

def test_missing_path_stays_dash(tmp_path):
    remote_project(tmp_path, PROBE)
    run_run_tests_gui_session_561(tmp_path, "--full")
    assert summary(tmp_path)["failures"] == ["-::tests/test_probe.py::test_bad: assert 5.23 < 5"]


# ---- test_run_tests_import_stop_1589_1591
# #1589 --fast maps a source to the tests that import it; #1591 the no-count stop names its cause.
RUN_TESTS_run_tests_import_stop_1589_1591 = "run_tests"

TS_CFG = {"language": "typescript", "test": "npx vitest run", "test_file": "npx vitest run {files}"}

PY_CFG = {"language": "python", "test": "pytest"}

JSON0 = '{\n  "summary" : {\n    "linker_errors" : 0,\n    "errors" : 0,\n    "warnings" : 0,\n    "failed_tests" : 0\n  },\n  "status" : "success"\n}\n'

ONLY = ("maxapp: --only ran 0 tests on platform=macOS: DesignSystemTests/AppKitBlinkFillTests (a parameterized test needs its labels, "
        "Target/Suite/test(label:); Suite is the type name)")

REAL = JSON0 + "maxapp: waiting for the build gate (queue; 3 running, 2 waiting)\n" + ONLY + "\n"

def project_run_tests_import_stop_1589_1591(root, cfg, files):
    (root / ".superlite").mkdir(exist_ok=True)
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg))
    for name, body in files.items():
        f = root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body)

TS = {"src/cli/args.ts": "export {}\n", "src/lonely.ts": "export {}\n", "test/args.test.ts": 'import { a } from "../src/cli/args";\n'}

def test_fast_ts_source_runs_importers(tmp_path, monkeypatch, capsys):
    project_run_tests_import_stop_1589_1591(tmp_path, TS_CFG, TS)
    monkeypatch.chdir(tmp_path)
    assert rt.expand_fast_paths(["src/cli/args.ts"]) == ["test/args.test.ts"]
    assert "run_tests: --fast src/cli/args.ts: runs 1 test file(s) that import it: test/args.test.ts" in capsys.readouterr().err

PY_run_tests_import_stop_1589_1591 = {"pkg/__init__.py": "", "pkg/mod.py": "f = 1\n", "tests/test_other.py": "from pkg.mod import f\n"}

def test_fast_py_source_related_plus_importers(tmp_path, monkeypatch):
    project_run_tests_import_stop_1589_1591(tmp_path, {"language": "python"}, {**PY_run_tests_import_stop_1589_1591, "tests/test_mod.py": "def test_m():\n    pass\n"})
    monkeypatch.chdir(tmp_path)
    assert rt.expand_fast_paths(["pkg/mod.py"]) == ["tests/test_mod.py", "tests/test_other.py"]

def test_fast_py_source_importers_without_related(tmp_path, monkeypatch):
    project_run_tests_import_stop_1589_1591(tmp_path, PY_CFG, PY_run_tests_import_stop_1589_1591)
    monkeypatch.chdir(tmp_path)
    assert rt.expand_fast_paths(["pkg/mod.py"]) == ["tests/test_other.py"]

def test_fast_source_without_importers_unchanged(tmp_path, monkeypatch):
    project_run_tests_import_stop_1589_1591(tmp_path, TS_CFG, TS)
    monkeypatch.chdir(tmp_path)
    assert rt.expand_fast_paths(["src/lonely.ts"]) == ["src/lonely.ts"]
    assert rt.expand_fast_paths(["test/args.test.ts"]) == ["test/args.test.ts"]
    py = tmp_path / "py"
    py.mkdir()
    project_run_tests_import_stop_1589_1591(py, {"language": "python"}, {"pkg/lonely.py": "x = 1\n"})
    monkeypatch.chdir(py)
    with pytest.raises(FileNotFoundError):
        rt.expand_fast_paths(["pkg/lonely.py"])
    explicit = tmp_path / "explicit"
    explicit.mkdir()
    project_run_tests_import_stop_1589_1591(explicit, PY_CFG, {"pkg/lonely.py": "x = 1\n"})
    monkeypatch.chdir(explicit)
    assert rt.expand_fast_paths(["pkg/lonely.py"]) == ["pkg/lonely.py"]

def test_fast_test_dir_helper_maps_to_importers(tmp_path, monkeypatch):
    project_run_tests_import_stop_1589_1591(tmp_path, PY_CFG, {"tests/pkg/__init__.py": "", "tests/pkg/helpers.py": "h = 1\n", "tests/pkg/test_r.py": "from .helpers import h\n"})
    monkeypatch.chdir(tmp_path)
    assert rt.expand_fast_paths(["tests/pkg/helpers.py"]) == ["tests/pkg/test_r.py"]

def test_fast_helper_reaches_test_file_command(tmp_path):
    fake = f"{sys.executable} -c \"import sys; open('got.txt','w').write(' '.join(sys.argv[1:]))\" {{files}}"
    project_run_tests_import_stop_1589_1591(tmp_path, {"language": "python", "test": fake, "test_file": fake},
            {"tests/pkg/__init__.py": "", "tests/pkg/helpers.py": "h = 1\n", "tests/pkg/test_r.py": "from .helpers import h\n"})
    cp = run_run_tests_import_stop_1589_1591(tmp_path, "--fast", "tests/pkg/helpers.py")
    assert (tmp_path / "got.txt").read_text().split() == ["tests/pkg/test_r.py"], cp.stdout + cp.stderr

def run_run_tests_import_stop_1589_1591(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), PYTHONIOENCODING="utf-8")
    sl = tmp_path / ".superlite"
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_import_stop_1589_1591, *map(str, args), "--log", str(sl / "incidents.jsonl"), "--ledger", str(sl / "ledger.md"),
                           "--summary", str(sl / "test-summary.json")], capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)

def stop_run_tests_import_stop_1589_1591(tmp_path, out, name="fake.sh", cmd=None):
    cmd = cmd or f"sh {name}"
    project_run_tests_import_stop_1589_1591(tmp_path, {"language": "swift", "test": cmd, "test_file": cmd + " {files}"}, {name: f"cat <<'EOF'\n{out}EOF\nexit 1\n"})
    cp = run_run_tests_import_stop_1589_1591(tmp_path, "--full")
    s = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text())
    rows = [json.loads(x) for x in (tmp_path / ".superlite" / "incidents.jsonl").read_text().splitlines() if x.strip()]
    return cp, s, rows

def test_stop_names_filter_cause(tmp_path):
    cp, s, rows = stop_run_tests_import_stop_1589_1591(tmp_path, REAL)
    err = s["error"]
    assert err.startswith("no tests ran: exit 1 from `"), cp.stdout + cp.stderr
    assert "with no test count; the filter matched no test; log: maxapp: --only ran 0 tests" in err
    assert err.endswith("; runner: xcsift summary: 0 passed, 0 failed tests")
    assert rows[-1]["target"].startswith("filter matched no test (runner: xcsift summary")

def test_stop_build_cause(tmp_path):
    out = JSON0 + "maxapp: xcodebuild failed\n"  # a summary with "errors" : 1 is already a red failure (#912), so it never reaches this stop
    cp, s, _ = stop_run_tests_import_stop_1589_1591(tmp_path, out)
    assert "the build failed before the tests ran; log: " in s["error"], cp.stdout + cp.stderr
    assert "maxapp: xcodebuild failed" in s["error"]

def test_stop_fallback_keeps_text(tmp_path):
    _, s, _ = stop_run_tests_import_stop_1589_1591(tmp_path, JSON0 + "odd line\n")
    assert "with no test count; its filter may select nothing; log: odd line" in s["error"]

def test_stop_reason_fits_400(tmp_path):
    _, s, _ = stop_run_tests_import_stop_1589_1591(tmp_path, REAL, cmd="sh fake.sh " + "x" * 300)
    assert len(s["error"]) <= 400 and s["error"].endswith("; runner: xcsift summary: 0 passed, 0 failed tests")


# ---- test_run_tests_interrupted_exit_1491
# run_tests: a nonzero test exit with no failed test is red and names its cause (#1491).
SCRIPTS_run_tests_interrupted_exit_1491 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

PYTEST_run_tests_interrupted_exit_1491 = f"{sys.executable} -m pytest -p no:cacheprovider"

INTERRUPT = "def test_a():\n    pass\n\n\ndef test_b():\n    raise KeyboardInterrupt\n"

PASSING = "def test_a():\n    pass\n"

INTERNAL = "def pytest_runtest_logfinish(nodeid):\n    raise RuntimeError('boom')\n"

FAKE_MAXAPP_run_tests_interrupted_exit_1491 = '''#!/bin/sh
for w in "$@"; do last="$w"; done
exec sh -c "$last"
'''

RUNNERS = ["builtin", "configured"]

def project_run_tests_interrupted_exit_1491(tmp_path, body=INTERRUPT, runner="configured", conftest=None, cmd=None):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text(body, encoding="utf-8")
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    if conftest:
        (tmp_path / "tests" / "conftest.py").write_text(conftest, encoding="utf-8")
    if runner == "configured":
        (tmp_path / ".superlite").mkdir()
        cmd = cmd or {"language": "python", "test": f"{PYTEST_run_tests_interrupted_exit_1491} tests -q --junitxml={{junit}}", "test_file": f"{PYTEST_run_tests_interrupted_exit_1491} {{files}} -q --junitxml={{junit}}", "junit": "{junit}", "lock": False}
        (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cmd), encoding="utf-8")

def rt_run_tests_interrupted_exit_1491(tmp_path, mode, *extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(DISK_FREE)
    env["SUPERLITE_HOME"] = str(tmp_path / "home")  # no machine.json admission gate of this machine
    env["PATH"] = f"{tmp_path / 'bin'}{os.pathsep}{env.get('PATH', '')}"
    args = ["--full"] if mode == "full" else ["--fast", "tests/test_x.py"]
    args += extra
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *args], cwd=tmp_path, capture_output=True, text=True, timeout=180, env=env)

def kinds(tmp_path):
    p = tmp_path / ".superlite" / "incidents.jsonl"
    return [json.loads(ln)["kind"] for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] if p.exists() else []

def assert_red(tmp_path, r, cause):
    assert r.returncode == 1, r.stdout + r.stderr
    s = summary(tmp_path)
    assert (s["passed"], s["failed"]) == (1, 1), s
    assert any(cause in f for f in s["failures"]), s
    assert "unknown" not in s["files"], s
    assert "error" not in s, s
    assert "test-failure" in kinds(tmp_path)
    assert not {"verified", "no-result"} & set(kinds(tmp_path))
    return s

@pytest.mark.parametrize("runner", RUNNERS)
def test_junit_interrupt_fast_red(tmp_path, runner):
    project_run_tests_interrupted_exit_1491(tmp_path, runner=runner)
    s = assert_red(tmp_path, rt_run_tests_interrupted_exit_1491(tmp_path, "fast"), "pytest interrupted (exit 2): KeyboardInterrupt at ")
    assert "tests/test_x.py:6" in s["failures"][0]
    assert "interrupted" in run_tests.summary_line(s)

@pytest.mark.parametrize("runner", RUNNERS)
def test_junit_interrupt_full_no_verified(tmp_path, runner):
    project_run_tests_interrupted_exit_1491(tmp_path, runner=runner)
    assert_red(tmp_path, rt_run_tests_interrupted_exit_1491(tmp_path, "full"), "pytest interrupted (exit 2): KeyboardInterrupt at ")

@pytest.mark.parametrize("mode", ["fast", "full"])
@pytest.mark.parametrize("runner", RUNNERS)
def test_internal_error_red(tmp_path, runner, mode):
    project_run_tests_interrupted_exit_1491(tmp_path, body="def test_a():\n    pass\n\n\ndef test_b():\n    pass\n", runner=runner, conftest=INTERNAL)
    assert_red(tmp_path, rt_run_tests_interrupted_exit_1491(tmp_path, mode), "pytest internal error (exit 3): RuntimeError: boom")

def test_remote_interrupt_red(tmp_path):
    word = shlex.quote(f"{PYTEST_run_tests_interrupted_exit_1491} tests -q")
    project_run_tests_interrupted_exit_1491(tmp_path, cmd={"language": "python", "test": f"maxapp remote {word}", "lock": False})
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "maxapp"
    fake.write_text(FAKE_MAXAPP_run_tests_interrupted_exit_1491, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    assert_red(tmp_path, rt_run_tests_interrupted_exit_1491(tmp_path, "full"), "pytest interrupted (exit 2): KeyboardInterrupt at ")

@pytest.mark.parametrize("runner", RUNNERS)
def test_passing_run_green(tmp_path, runner):
    project_run_tests_interrupted_exit_1491(tmp_path, body=PASSING, runner=runner)
    r = rt_run_tests_interrupted_exit_1491(tmp_path, "full")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (summary(tmp_path)["passed"], summary(tmp_path)["failed"]) == (1, 0)
    assert "verified" in kinds(tmp_path)

def test_other_runner_junit_exit_red(tmp_path):
    (tmp_path / "t.sh").write_text('echo \'<testsuite><testcase classname="a.test.js" name="ok"/></testsuite>\' > "$1"\necho done\nexit 1\n', encoding="utf-8")
    project_run_tests_interrupted_exit_1491(tmp_path, cmd={"language": "custom", "test": "sh t.sh {junit}", "junit": "{junit}", "lock": False})
    assert_red(tmp_path, rt_run_tests_interrupted_exit_1491(tmp_path, "full"), "exit code 1 from `sh t.sh ")

def test_parse_junit_skips_session_records(tmp_path):
    xml = tmp_path / "j.xml"
    xml.write_text('<testsuite><testcase classname="m" name="test_a"/><testcase time="0.0"/>'
                   '<testcase classname="pytest" name="internal"><error message="internal error">x</error></testcase></testsuite>', encoding="utf-8")
    counts, failures, files = run_tests.parse_junit(xml)
    assert (counts["passed"], counts["failed"], failures) == (1, 0, [])
    assert "unknown" not in files

def test_exit_cause_interrupted():
    text = "..\n/r/tests/test_a.py:7: KeyboardInterrupt\n(to show a full traceback on KeyboardInterrupt use --full-trace)\n!!!!! KeyboardInterrupt !!!!!\n1 passed in 0.02s"
    assert run_tests.exit_cause(2, text, "pytest -q") == "pytest interrupted (exit 2): KeyboardInterrupt at /r/tests/test_a.py:7"
    below = text.replace("/r/", f"{Path.cwd()}/")
    assert run_tests.exit_cause(2, below, "pytest -q") == "pytest interrupted (exit 2): KeyboardInterrupt at tests/test_a.py:7"

def test_exit_cause_markers():
    internal = "INTERNALERROR> Traceback (most recent call last):\nINTERNALERROR> RuntimeError: boom\n"
    assert run_tests.exit_cause(3, internal, "maxapp remote 'uv run pytest tests'") == "pytest internal error (exit 3): RuntimeError: boom"
    assert run_tests.exit_cause(2, "!!!!!! Interrupted: 2 errors during collection !!!!!!\n", "x") == "pytest collection error (exit 2): 2 errors during collection"
    assert run_tests.exit_cause(2, "!!!!!! _pytest.outcomes.Exit: halt !!!!!!\n1 passed\n", "x") == "pytest interrupted (exit 2): _pytest.outcomes.Exit: halt"
    assert run_tests.exit_cause(4, "ERROR: file or directory not found: a\n", "x") == "pytest usage error (exit 4): ERROR: file or directory not found: a"
    assert run_tests.exit_cause(1, "done\n", "bash t.sh") == "exit code 1 from `bash t.sh`: done"
    assert run_tests.exit_cause(1, "", "bash t.sh") == "exit code 1 from `bash t.sh`: no output"
    assert len(run_tests.exit_cause(1, "y" * 500, "bash t.sh")) == 200

def test_exit_red():
    counts = {"passed": 40, "failed": 0, "skipped": 0, "skipped_tests": []}
    failures = []
    assert run_tests.exit_red(2, counts, failures, "done\n", "c") == "exit code 2 from `c`: done"
    assert failures == [("-", 0, "exit code 2 from `c`: done")] and counts["failed"] == 1
    assert run_tests.exit_red(0, {"failed": 0}, [], "", "c") is None
    assert run_tests.exit_red(1, {"failed": 2}, [], "", "c") is None
    run_tests.EXIT_CAUSE = ""

FAILING_THEN_INTERRUPT = "def test_a():\n    assert False\n\n\ndef test_b():\n    pass\n\n\ndef test_c():\n    raise KeyboardInterrupt\n"

@pytest.mark.parametrize("runner", RUNNERS)
def test_interrupt_after_a_failure_verifies_nothing(tmp_path, runner):
    project_run_tests_interrupted_exit_1491(tmp_path, body=FAILING_THEN_INTERRUPT, runner=runner)
    (tmp_path / "tests" / "test_w.py").write_text(PASSING, encoding="utf-8")
    r = rt_run_tests_interrupted_exit_1491(tmp_path, "full")
    assert r.returncode == 1, r.stdout + r.stderr
    assert (summary(tmp_path)["passed"], summary(tmp_path)["failed"]) == (2, 1), summary(tmp_path)
    assert "verified" not in kinds(tmp_path)

@pytest.mark.parametrize("body", [INTERRUPT, FAILING_THEN_INTERRUPT], ids=["passed-only", "after-failure"])
def test_interrupted_task_run_closes_no_failure(tmp_path, body):
    project_run_tests_interrupted_exit_1491(tmp_path, body=body)
    log = tmp_path / ".superlite" / "incidents.jsonl"
    log.write_text(json.dumps({"file": "tests/test_x.py", "line": 99, "context": "test_never_ran: boom", "agent": "run_tests",
                               "kind": "test-failure", "resolution": "open", "task": "T1", "epoch": 1}) + "\n", encoding="utf-8")
    r = rt_run_tests_interrupted_exit_1491(tmp_path, "fast", "--task", "T1")
    assert r.returncode == 1, r.stdout + r.stderr
    entries = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert not [e for e in entries if e.get("resolution") == "fixed"], entries

def test_admitted_full_run_without_state_folder(tmp_path):
    project_run_tests_interrupted_exit_1491(tmp_path, body=PASSING, runner="builtin")
    (tmp_path / "home").mkdir()
    (tmp_path / "bin").mkdir()
    gate = tmp_path / "bin" / "gate"
    gate.write_text('#!/bin/sh\nshift 2\nsleep 3\nexec "$@"\n', encoding="utf-8")
    gate.chmod(gate.stat().st_mode | stat.S_IXUSR)
    (tmp_path / "home" / "machine.json").write_text(json.dumps({"admission": [str(gate), "run", "--"]}), encoding="utf-8")
    r = rt_run_tests_interrupted_exit_1491(tmp_path, "full")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "crashed" not in r.stderr

def test_no_junit_interrupt_after_a_failure_closes_nothing(tmp_path):
    project_run_tests_interrupted_exit_1491(tmp_path, body=FAILING_THEN_INTERRUPT, cmd={"language": "python", "test": f"{PYTEST_run_tests_interrupted_exit_1491} tests -q", "lock": False})
    log = tmp_path / ".superlite" / "incidents.jsonl"
    log.write_text(json.dumps({"file": "tests/test_x.py", "line": 99, "context": "test_never_ran: boom", "agent": "run_tests",
                               "kind": "test-failure", "resolution": "open", "task": "T1", "epoch": 1}) + "\n", encoding="utf-8")
    r = rt_run_tests_interrupted_exit_1491(tmp_path, "full", "--task", "T1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert (summary(tmp_path)["passed"], summary(tmp_path)["failed"]) == (1, 1), summary(tmp_path)
    entries = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert not [e for e in entries if e.get("resolution") == "fixed" or e.get("kind") == "verified"], entries

FAKE_XCODEBUILD = '''#!/bin/sh
echo "Test run with 1 test in 1 suite passed after 0.1 seconds."
case "$*" in *iOS*) exit 65 ;; esac
'''

def test_destination_task_run_with_no_failed_test_closes_nothing(tmp_path):
    project_run_tests_interrupted_exit_1491(tmp_path, cmd={"language": "swift", "test": "xcodebuild test -scheme A", "destinations": ["platform=macOS", "platform=iOS Simulator,name=X"], "isolate": False, "lock": False})
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "xcodebuild"
    fake.write_text(FAKE_XCODEBUILD, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / ".superlite" / "incidents.jsonl"
    log.write_text(json.dumps({"file": "Tests/ATests.swift", "line": 99, "context": "neverRan(): boom", "agent": "run_tests",
                               "kind": "test-failure", "resolution": "open", "task": "T1", "epoch": 1}) + "\n", encoding="utf-8")
    (tmp_path / ".superlite" / "plan.md").write_text("### T1 swift\n**Owns:** tests/test_x.py\n**Tests:** full\n", encoding="utf-8")
    r = rt_run_tests_interrupted_exit_1491(tmp_path, "full", "--task", "T1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert (summary(tmp_path)["passed"], summary(tmp_path)["failed"]) == (2, 1), summary(tmp_path)
    entries = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert not [e for e in entries if e.get("resolution") == "fixed"], entries

def test_other_runner_made_up_failure_task_run_closes_nothing(tmp_path):
    (tmp_path / "t.sh").write_text("echo '3 passed'\nexit 1\n", encoding="utf-8")
    project_run_tests_interrupted_exit_1491(tmp_path, cmd={"language": "custom", "test": "sh t.sh", "lock": False})
    log = tmp_path / ".superlite" / "incidents.jsonl"
    log.write_text(json.dumps({"file": "tests/test_x.py", "line": 99, "context": "test_never_ran: boom", "agent": "run_tests",
                               "kind": "test-failure", "resolution": "open", "task": "T1", "epoch": 1}) + "\n", encoding="utf-8")
    r = rt_run_tests_interrupted_exit_1491(tmp_path, "full", "--task", "T1")
    assert r.returncode == 1, r.stdout + r.stderr
    s = summary(tmp_path)
    assert (s["passed"], s["failed"]) == (3, 1), s
    assert any("exit code 1 from" in f for f in s["failures"]), s
    entries = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert not [e for e in entries if e.get("resolution") == "fixed" or e.get("kind") == "verified"], entries


# ---- test_run_tests_killed_548
# #548: a signal-killed run is a killed run, not a no-result bug; a --fast path valid from the root stays valid from a package dir.
pytestmark_run_tests_killed_548 = pytest.mark.skipif(os.name == "nt", reason="signals are POSIX only")

@pytest.fixture
def _fake_machine(monkeypatch):
    monkeypatch.setattr(machine_load, "snapshot_text", lambda: "machine: 1 lead of limit 6")
    monkeypatch.delenv(run_tests.LOCK_ENV, raising=False)

def project_run_tests_killed_548(tmp_path, command):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "bash", "test": command}), encoding="utf-8")

def incidents_run_tests_killed_548(tmp_path):
    log = tmp_path / run_tests.ct.DEFAULT_LOG
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

@_marks(pytestmark_run_tests_killed_548)
@pytest.mark.usefixtures("_fake_machine")
def test_signal_name():
    assert run_tests.signal_name(-9) == "SIGKILL"
    assert run_tests.signal_name(143) == "SIGTERM"
    assert run_tests.signal_name(137) == "SIGKILL"
    assert run_tests.signal_name(1) is None
    assert run_tests.signal_name(0) is None
    assert run_tests.signal_name(2) is None

@_marks(pytestmark_run_tests_killed_548)
@pytest.mark.usefixtures("_fake_machine")
def test_sigkill_command_is_killed_not_failure(tmp_path, monkeypatch):
    project_run_tests_killed_548(tmp_path, "sh -c 'kill -9 $$'")
    monkeypatch.chdir(tmp_path)
    assert run_tests.main(["--full"]) == 2
    err = summary(tmp_path)["error"]
    assert err.startswith("test run killed by SIGKILL (exit") and "its test processes were killed" in err
    assert "machine: 1 lead of limit 6" in err
    inc = incidents_run_tests_killed_548(tmp_path)
    assert inc and inc[-1]["signal"] == "SIGKILL" and inc[-1]["kind"] == "no-result"

@_marks(pytestmark_run_tests_killed_548)
@pytest.mark.usefixtures("_fake_machine")
def test_sigkill_pytest_is_killed_not_failure(tmp_path, monkeypatch):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_k.py").write_text("import os, signal\n\ndef test_k():\n    os.kill(os.getpid(), signal.SIGKILL)\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert run_tests.main(["--full"]) == 2
    err = summary(tmp_path)["error"]
    assert err.startswith("test run killed by SIGKILL (exit") and "its test processes were killed" in err
    assert incidents_run_tests_killed_548(tmp_path)[-1]["signal"] == "SIGKILL"

@_marks(pytestmark_run_tests_killed_548)
@pytest.mark.usefixtures("_fake_machine")
def test_exit_143_without_result_is_sigterm(tmp_path, monkeypatch):
    project_run_tests_killed_548(tmp_path, "sh -c 'exit 143'")
    monkeypatch.chdir(tmp_path)
    assert run_tests.main(["--full"]) == 2
    assert summary(tmp_path)["error"].startswith("test run killed by SIGTERM (exit 143)")

@_marks(pytestmark_run_tests_killed_548)
@pytest.mark.usefixtures("_fake_machine")
def test_exit_143_with_counts_is_a_result(tmp_path, monkeypatch):
    project_run_tests_killed_548(tmp_path, "echo '1 passed in 0.1s'; exit 143")
    monkeypatch.chdir(tmp_path)
    run_tests.main(["--full"])
    data = summary(tmp_path)
    assert "killed by" not in (data.get("error") or "")
    assert not any(i.get("signal") for i in incidents_run_tests_killed_548(tmp_path))

@_marks(pytestmark_run_tests_killed_548)
@pytest.mark.usefixtures("_fake_machine")
def test_snapshot_failure_never_stops_a_run(tmp_path, monkeypatch):
    def boom():
        raise RuntimeError("ps gone")
    monkeypatch.setattr(machine_load, "snapshot_text", boom)
    project_run_tests_killed_548(tmp_path, "sh -c 'exit 143'")
    monkeypatch.chdir(tmp_path)
    assert run_tests.main(["--full"]) == 2
    assert summary(tmp_path)["error"].startswith("test run killed by SIGTERM")

def node_project(tmp_path):
    root = tmp_path
    (root / ".superlite").mkdir()
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps(
        {"language": "node", "test": "echo '1 passed'", "test_file": "echo '1 passed' {files}"}), encoding="utf-8")
    (root / "pkg" / "a" / "test").mkdir(parents=True)
    (root / "pkg" / "a" / "test" / "x.test.ts").write_text("", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "pkg" / "a" / "node_modules").mkdir()

@_marks(pytestmark_run_tests_killed_548)
@pytest.mark.usefixtures("_fake_machine")
def test_root_relative_path_from_package_dir(tmp_path, monkeypatch, capsys):
    node_project(tmp_path)
    monkeypatch.chdir(tmp_path / "pkg" / "a")
    run_tests.main(["--fast", "pkg/a/test/x.test.ts"])
    err = capsys.readouterr().err
    assert "run_tests: --fast pkg/a/test/x.test.ts read from the root" in err
    assert "test path not found" not in err

@_marks(pytestmark_run_tests_killed_548)
@pytest.mark.usefixtures("_fake_machine")
def test_cwd_relative_path_still_rewritten(tmp_path, monkeypatch, capsys):
    node_project(tmp_path)
    monkeypatch.chdir(tmp_path / "pkg" / "a")
    run_tests.main(["--fast", "test/x.test.ts"])
    err = capsys.readouterr().err
    assert "read from the root" not in err and "test path not found" not in err

@_marks(pytestmark_run_tests_killed_548)
@pytest.mark.usefixtures("_fake_machine")
def test_missing_node_path_is_usage_error(tmp_path, monkeypatch, capsys):
    node_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert run_tests.main(["--fast", "pkg/missing/x.test.ts"]) == 2
    assert "test path not found" in capsys.readouterr().err

@_marks(pytestmark_run_tests_killed_548)
@pytest.mark.usefixtures("_fake_machine")
def test_go_pattern_not_checked(tmp_path):
    assert run_tests.missing_fast_paths(["./pkg/..."], python=False) == []
    assert run_tests.missing_fast_paths(["./pkg/..."], python=True) == []
    assert run_tests.missing_fast_paths(["pkg/x_test.go"], python=False) == []
    assert run_tests.missing_line(["./pkg/..."], tmp_path, tmp_path, python=False) is None

@_marks(pytestmark_run_tests_killed_548)
@pytest.mark.usefixtures("_fake_machine")
def test_root_only_path_without_cwd_prefix_is_usage_error(tmp_path, monkeypatch, capsys):
    node_project(tmp_path)
    (tmp_path / "sub").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a.test.ts").write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path / "sub")
    assert run_tests.main(["--fast", "tests/a.test.ts"]) == 2
    assert "test path not found" in capsys.readouterr().err


# ---- test_run_tests_lacks_own_1372
# #1372: a tree run that lacks the caller's own files warns on its summary line (GitHub #1372).
INFO = {"T1": {"owns": ["src/a.py"]}, "T2": {"owns": ["src/b.py"]}}

def fleet(tmp_path, label="T1"):
    (tmp_path / ".superlite" / "fleet.json").write_text(
        json.dumps({"workers": {"W3": {"role": "fixer", "task": label, "label": label, "state": "busy"}}}), encoding="utf-8")

def test_caller_owns():
    assert rt.caller_owns(INFO, None, None, "T1", ["tests/t.py"]) == ("T1", ["src/a.py", "tests/t.py"])
    task, files = rt.caller_owns(INFO, None, None, "T1,T2", ["tests/t.py"])
    assert files == ["src/a.py", "src/b.py", "tests/t.py"] and task == "T1"
    assert rt.caller_owns(INFO, None, "W3", "rev-T1", ["tests/t.py"]) == (None, ["tests/t.py"])
    assert rt.caller_owns(INFO, None, "W3", None, ["tests/t.py"]) == (None, ["tests/t.py"])
    assert rt.caller_owns(INFO, None, "T1", None, ["tests/t.py"]) == ("T1", ["src/a.py", "tests/t.py"])

def test_green_tree_run_warns_lacking_own(tmp_path):
    plan = repo(tmp_path)
    fleet(tmp_path)
    rewrite(tmp_path, "src/a.py")
    cp = go(tmp_path, plan, "--fast", "src/b.py", WORKER="W3", AGENT="fixer-sonnet")
    assert cp.returncode == 0, cp.err
    line = next(ln for ln in cp.err.splitlines() if ln.startswith("run_tests: WARNING:"))
    assert "src/a.py" in line and "T1" in line and "--task T1" in line
    data = summary(tmp_path)
    assert line.removeprefix("run_tests: WARNING: ") in data["warning"]
    assert data["lacks_own"] == {"task": "T1", "files": ["src/a.py"]}
    assert rt.summary_line(data).endswith("; WARNING: tested without your changes to 1 file (src/a.py); rerun with --task T1")

def test_no_warning_when_tree_holds_own(tmp_path):
    plan = repo(tmp_path)
    fleet(tmp_path)
    rewrite(tmp_path, "src/a.py")
    cp = go(tmp_path, plan, "--fast", "src/b.py", "--task", "T1", WORKER="W3", AGENT="fixer-sonnet")
    assert cp.returncode == 0, cp.err
    assert "lacks_own" not in summary(tmp_path)
    assert "run_tests: WARNING:" not in cp.err

def test_worker_flag_ignored_named(tmp_path):
    plan = repo(tmp_path)
    cp = go(tmp_path, plan, "--fast", "src/b.py", "--worker", "T1", WORKER="W3", AGENT="fixer-sonnet")
    assert cp.err.count("run_tests: --worker T1 ignored: fleet worker W3 tests in tree worker-W3") == 1


# ---- test_run_tests_limit_489
# run_tests --limit kills a hung test command tree, SIGTERM cleans up, --task summaries carry the task (#489).
SCRIPTS_run_tests_limit_489 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_limit_489 = "run_tests"

HANG = "sh -c 'sleep 60 & echo $! > child.pid; sleep 60'"

def project_run_tests_limit_489(tmp_path, cmd=None):
    (tmp_path / ".superlite").mkdir()
    if cmd is not None:
        (tmp_path / ".superlite" / "test-cmd.json").write_text(
            json.dumps({"language": "go", "isolate": False, "test": cmd, "test_file": cmd}), encoding="utf-8")
    return tmp_path

def pid_dead(p):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        try:
            os.kill(p, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False

def test_limit_kills_command_tree(tmp_path):
    project_run_tests_limit_489(tmp_path, HANG)
    t0 = time.monotonic()
    r = run_run_tests_plan_fallback(RUN_TESTS_run_tests_limit_489, "--full", "--limit", "2", cwd=tmp_path)
    assert time.monotonic() - t0 < 30
    assert r.returncode == 2
    assert summary(tmp_path)["error"].startswith("wall-clock limit: test run killed after 2 s")
    assert pid_dead(int((tmp_path / "child.pid").read_text().strip()))
    lines = (tmp_path / ".superlite" / "incidents.jsonl").read_text(encoding="utf-8")
    assert "no-result" in lines

def test_limit_pytest_path(tmp_path):
    project_run_tests_limit_489(tmp_path)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_slow.py").write_text("import time\n\ndef test_slow():\n    time.sleep(60)\n", encoding="utf-8")
    r = run_run_tests_plan_fallback(RUN_TESTS_run_tests_limit_489, "--fast", "tests/test_slow.py", "--limit", "3", cwd=tmp_path)
    assert r.returncode == 2
    assert summary(tmp_path)["error"].startswith("wall-clock limit")

def test_limit_zero_is_none(tmp_path):
    project_run_tests_limit_489(tmp_path, "sh -c 'sleep 1; echo \"1 passed\"'")
    r = run_run_tests_plan_fallback(RUN_TESTS_run_tests_limit_489, "--full", "--limit", "0", cwd=tmp_path)
    assert r.returncode == 0
    assert summary(tmp_path)["passed"] == 1

def test_default_limit():
    assert run_tests.DEFAULT_LIMIT == 3600.0
    r = run_run_tests_plan_fallback(RUN_TESTS_run_tests_limit_489, "--help")
    assert "--limit" in r.out

@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
def test_sigterm_kills_test_processes(tmp_path):
    project_run_tests_limit_489(tmp_path, HANG)
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") or k == "SUPERLITE_HOME"}
    env.update(DISK_FREE)
    p = subprocess.Popen([sys.executable, str(ENTRY), RUN_TESTS_run_tests_limit_489, "--full"], cwd=tmp_path, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        pidfile = tmp_path / "child.pid"
        end = time.monotonic() + 15
        while time.monotonic() < end and not (pidfile.exists() and pidfile.read_text().strip()):
            time.sleep(0.1)
        child = int(pidfile.read_text().strip())
        p.send_signal(signal.SIGTERM)
        p.communicate(timeout=15)
    finally:
        if p.poll() is None:
            p.kill()
    assert p.returncode == 2
    assert pid_dead(child)
    assert summary(tmp_path)["error"] == "run_tests stopped by SIGTERM; its test processes were killed"

def test_background_task_pointer_and_summary_task(tmp_path):
    project_run_tests_limit_489(tmp_path, 'echo "1 passed"')
    r = run_run_tests_plan_fallback(RUN_TESTS_run_tests_limit_489, "--full", "--task", "T1", "--background", cwd=tmp_path)
    assert r.returncode == 0, r.both
    wait = [ln for ln in r.out.splitlines() if ln.startswith("wait: ")][-1][len("wait: "):]
    w = subprocess.run(wait, shell=True, cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert w.returncode == 0, w.stderr
    data = json.loads(w.stdout)
    assert data["task"] == "T1"
    ptr = tmp_path / ".superlite" / "test-summary-T1.latest"
    assert json.loads(ptr.read_text())["summary"] == data_path(r.out)
    assert run_tests.task_pointer_path(".superlite/test-summary.json", "T1") == Path(".superlite/test-summary-T1.latest")

def data_path(out):
    return [ln for ln in out.splitlines() if ln.startswith("summary: ")][0][len("summary: "):]


# ---- test_run_tests_lock_key_630
# #630: a test-cmd.json `"lock": false` full run takes no local full-suite lock.
SCRIPTS_run_tests_lock_key_630 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

pytestmark_run_tests_lock_key_630 = pytest.mark.skipif(os.name == "nt", reason="flock is POSIX only")

RUN_TESTS_run_tests_lock_key_630 = "run_tests"

TESTCMD = "testcmd"

PASS = "echo 'Executed 1 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds'"

HOLDER_run_tests_lock_key_630 = r'''
import fcntl, json, os, sys, time
p = sys.argv[1]
os.makedirs(os.path.dirname(p), exist_ok=True)
fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX)
os.ftruncate(fd, 0)
os.write(fd, json.dumps({"pid": os.getpid(), "root": "/elsewhere", "task": None, "started": time.time() - 60}).encode())
print("held", flush=True)
time.sleep(60)
'''

def project_run_tests_lock_key_630(tmp_path, **extra):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "bash", "test": PASS, **extra}), encoding="utf-8")
    return tmp_path

def holding(tmp_path):
    spec = testcmd.resolve(tmp_path)
    proc = subprocess.Popen([sys.executable, "-c", HOLDER_run_tests_lock_key_630, str(run_tests.full_lock_path(run_tests.lock_toolchain(spec)))],
                            stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "held"
    return proc

def go_run_tests_lock_key_630(tmp_path, *args):
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_lock_key_630, *map(str, args)], cwd=tmp_path, capture_output=True, text=True, timeout=120)

@_marks(pytestmark_run_tests_lock_key_630)
@pytest.mark.usefixtures("_no_outer_lock")
def test_lock_enabled_values(capsys):
    assert testcmd.lock_enabled({"test": "x", "lock": False}) is False
    assert testcmd.lock_enabled({"test": "x"}) is True
    assert testcmd.lock_enabled(None) is True
    assert capsys.readouterr().err == ""
    assert testcmd.lock_enabled({"test": "x", "lock": "no"}) is True
    assert 'test-cmd.json "lock" must be true or false; ignored' in capsys.readouterr().err

@_marks(pytestmark_run_tests_lock_key_630)
@pytest.mark.usefixtures("_no_outer_lock")
def test_full_run_with_lock_false_skips_held_lock(tmp_path):
    project_run_tests_lock_key_630(tmp_path, lock=False)
    proc = holding(tmp_path)
    try:
        cp = go_run_tests_lock_key_630(tmp_path, "--full", "--lock-wait", "2")
    finally:
        stop(proc)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "no full-suite lock" in cp.stderr
    assert "waiting for" not in cp.stderr

@_marks(pytestmark_run_tests_lock_key_630)
@pytest.mark.usefixtures("_no_outer_lock")
def test_background_full_run_writes_no_lockwait(tmp_path):
    project_run_tests_lock_key_630(tmp_path, lock=False)
    proc = holding(tmp_path)
    try:
        cp = go_run_tests_lock_key_630(tmp_path, "--full", "--lock-wait", "2", "--background")
        assert cp.returncode == 0, cp.stdout + cp.stderr
        wait = [ln for ln in cp.stdout.splitlines() if ln.startswith("wait:")][-1][len("wait:"):].strip()
        w = subprocess.run(wait, shell=True, cwd=tmp_path, capture_output=True, text=True, timeout=120)
    finally:
        stop(proc)
    assert w.returncode == 0, w.stdout + w.stderr
    assert not list((tmp_path / ".superlite").glob("*.lockwait"))

@_marks(pytestmark_run_tests_lock_key_630)
@pytest.mark.usefixtures("_no_outer_lock")
def test_full_run_without_key_still_waits(tmp_path):
    project_run_tests_lock_key_630(tmp_path)
    proc = holding(tmp_path)
    try:
        cp = go_run_tests_lock_key_630(tmp_path, "--full", "--lock-wait", "1")
    finally:
        stop(proc)
    assert cp.returncode == 2, cp.stdout + cp.stderr
    assert "full-suite lock: still held" in cp.stdout + cp.stderr

@_marks(pytestmark_run_tests_lock_key_630)
@pytest.mark.usefixtures("_no_outer_lock")
def test_fast_run_ignores_key(tmp_path):
    project_run_tests_lock_key_630(tmp_path, lock=False)
    cp = go_run_tests_lock_key_630(tmp_path, "--fast")
    assert "no full-suite lock" not in cp.stdout + cp.stderr

@_marks(pytestmark_run_tests_lock_key_630)
@pytest.mark.usefixtures("_no_outer_lock")
def test_user_entry_lock_false(tmp_path, monkeypatch):
    user = tmp_path / "user.json"
    user.write_text(json.dumps({"swift": {"test": PASS, "lock": False}}), encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(user))
    (tmp_path / "App.xcodeproj").mkdir()
    assert testcmd.resolve(tmp_path)["lock"] is False

@_marks(pytestmark_run_tests_lock_key_630)
@pytest.mark.usefixtures("_no_outer_lock")
def test_sl_testcmd_shows_lock(tmp_path):
    project_run_tests_lock_key_630(tmp_path, lock=False)
    cp = subprocess.run([sys.executable, str(ENTRY), TESTCMD, "--root", str(tmp_path)], capture_output=True, text=True, timeout=60)
    assert json.loads(cp.stdout)["lock"] is False

@_marks(pytestmark_run_tests_lock_key_630)
@pytest.mark.usefixtures("_no_outer_lock")
def test_with_args_keeps_redirects_and_quoted_pipe():
    a = ["-test-iterations", "3"]
    out = run_tests.with_args("xcodebuild test -scheme A 2>&1 | xcpretty", a)
    assert "2>&1" in out and out.index("-test-iterations") < out.index("|")
    assert "2> -" not in out
    out = run_tests.with_args("xcodebuild test -scheme A &> out.log", a)
    assert "&> out.log" in out and "-test-iterations 3" in out
    out = run_tests.with_args("run-tests -only 'A|B' | tee o", ["-j2"])
    assert out == "run-tests -only 'A|B' -j2 | tee o"


# ---- test_run_tests_marker_468
# run_tests -m EXPR passes a pytest marker; a pytest exit 5 names its cause (#468).
RUN_TESTS_run_tests_marker_468 = "run_tests"

def run_run_tests_marker_468(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), PYTHONIOENCODING="utf-8")
    sl = tmp_path / ".superlite"
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_marker_468, *map(str, args), "--log", str(sl / "incidents.jsonl"),
                         "--ledger", str(sl / "ledger.md"), "--summary", str(sl / "test-summary.json")],
                        capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)
    cp.both = cp.stdout + cp.stderr
    return cp

def project_run_tests_marker_468(tmp_path):
    (tmp_path / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (tmp_path / "tests" / "integration").mkdir(parents=True)
    (tmp_path / "tests" / "integration" / "test_i.py").write_text(
        "import pytest\n\n@pytest.mark.integration\ndef test_i():\n    assert True\n", encoding="utf-8")
    (tmp_path / "tests" / "test_u.py").write_text("def test_u():\n    assert True\n", encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    return tmp_path

def rows_run_tests_marker_468(tmp_path):
    f = tmp_path / ".superlite" / "incidents.jsonl"
    if not f.exists():
        return []
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]

def test_with_marker_cases():
    assert run_tests.with_marker("uv run pytest -q", "not slow") == "uv run pytest -q -m 'not slow'"
    assert run_tests.with_marker("python -m pytest", "integration") == "python -m pytest -m integration"
    assert run_tests.with_marker("go test ./...", "integration") is None
    assert run_tests.with_marker("/opt/venv/bin/py.test", "a or b") == "/opt/venv/bin/py.test -m 'a or b'"

def test_addopts_marker_sources(tmp_path):
    p = tmp_path / "a"
    p.mkdir()
    assert run_tests.addopts_marker(p) is None
    (p / "pyproject.toml").write_text("[tool.pytest.ini_options]\naddopts = \"-q -m 'not integration'\"\n", encoding="utf-8")
    assert run_tests.addopts_marker(p) == ("not integration", "pyproject.toml")
    q = tmp_path / "b"
    q.mkdir()
    (q / "pytest.ini").write_text("[pytest]\naddopts = -mslow\n", encoding="utf-8")
    assert run_tests.addopts_marker(q) == ("slow", "pytest.ini")
    r = tmp_path / "c"
    r.mkdir()
    (r / "setup.cfg").write_text("[tool:pytest]\naddopts = -m \"not slow\"\n", encoding="utf-8")
    assert run_tests.addopts_marker(r) == ("not slow", "setup.cfg")
    s = tmp_path / "d"
    s.mkdir()
    (s / "pyproject.toml").write_text("[tool.pytest.ini_options]\naddopts = [\"-m\", \"fast\"]\n", encoding="utf-8")
    assert run_tests.addopts_marker(s) == ("fast", "pyproject.toml")
    t = tmp_path / "e"
    t.mkdir()
    (t / "pytest.ini").write_text("[pytest]\nmarkers = x\n", encoding="utf-8")
    (t / "pyproject.toml").write_text("[tool.pytest.ini_options]\naddopts = \"-m slow\"\n", encoding="utf-8")
    assert run_tests.addopts_marker(t) is None
    u = tmp_path / "f"
    u.mkdir()
    (u / "pyproject.toml").write_text("[tool.pytest.ini_options\naddopts = = =\n", encoding="utf-8")
    assert run_tests.addopts_marker(u) is None

def test_nothing_collected_cases(tmp_path):
    p = tmp_path / "a"
    p.mkdir()
    q = tmp_path / "b"
    q.mkdir()
    (q / "pyproject.toml").write_text("[tool.pytest.ini_options]\naddopts = \"-q -m 'not integration'\"\n", encoding="utf-8")
    nc = run_tests.nothing_collected
    assert nc("4 deselected in 0.01s", ["tests/integration"], None, q) == (
        "all 4 collected tests deselected by addopts -m 'not integration' in pyproject.toml; pass run_tests -m EXPR to select them")
    assert nc("4 deselected in 0.01s", [], "slow", p) == "all 4 collected tests deselected by -m 'slow'"
    assert nc("4 deselected in 0.01s", [], None, p) == "all 4 collected tests deselected by a -m or -k filter"
    assert nc("no tests ran in 0.01s", ["src/app", "src/lib"], None, p) == "no tests found in src/app, src/lib"
    assert nc("no tests ran in 0.01s", [], None, p) == "no tests found (check testpaths and python_files in the pytest config)"

def test_marker_overrides_addopts(tmp_path):
    project_run_tests_marker_468(tmp_path)
    cp = run_run_tests_marker_468(tmp_path, "--fast", "tests/integration", "-m", "integration")
    assert cp.returncode == 0, cp.both
    s = summary(tmp_path)
    assert s["passed"] == 1 and s["mode"] == "fast"
    last = (tmp_path / ".superlite" / "ledger.md").read_text(encoding="utf-8").strip().splitlines()[-1]
    assert last.startswith("- tests fast passed=1")

def test_marker_only_run_is_fast(tmp_path):
    project_run_tests_marker_468(tmp_path)
    cp = run_run_tests_marker_468(tmp_path, "-m", "integration")
    assert cp.returncode == 0, cp.both
    s = summary(tmp_path)
    assert s["mode"] == "fast" and s["passed"] == 1
    assert "unit layer stamped" not in cp.stderr
    assert not [r for r in rows_run_tests_marker_468(tmp_path) if r.get("kind") == "verified"]

def test_marker_with_space_is_one_arg(tmp_path):
    project_run_tests_marker_468(tmp_path)
    cp = run_run_tests_marker_468(tmp_path, "-m", "not integration")
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["passed"] == 1

def test_exit5_names_addopts_marker(tmp_path):
    project_run_tests_marker_468(tmp_path)
    cp = run_run_tests_marker_468(tmp_path, "--fast", "tests/integration")
    assert cp.returncode == 1, cp.both
    s = summary(tmp_path)
    assert s["error"].startswith("pytest collected nothing (exit 5): all 1 collected tests deselected by addopts -m 'not integration' in pyproject.toml")
    assert s["failed"] == 1
    (inc,) = [r for r in rows_run_tests_marker_468(tmp_path) if r.get("kind") == "no-result"]
    assert inc["target"].startswith("nothing collected: all 1 collected tests deselected")
    assert "exit 5 from " in inc["target"]

def test_exit5_source_folder_without_tests(tmp_path):
    project_run_tests_marker_468(tmp_path)
    (tmp_path / "src" / "app").mkdir(parents=True)
    (tmp_path / "src" / "app" / "mod.py").write_text("X = 1\n", encoding="utf-8")
    cp = run_run_tests_marker_468(tmp_path, "--fast", "src/app")
    assert cp.returncode == 1, cp.both
    assert "no tests found in src/app" in summary(tmp_path)["error"]

def test_marker_refused_for_non_pytest_command(tmp_path):
    project_run_tests_marker_468(tmp_path)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "go", "test": "go test ./..."}), encoding="utf-8")
    cp = run_run_tests_marker_468(tmp_path, "-m", "integration")
    assert cp.returncode == 2, cp.both
    assert "-m EXPR selects pytest markers" in cp.stderr
    assert rows_run_tests_marker_468(tmp_path) == []

def test_marker_appended_to_pytest_test_cmd(tmp_path):
    project_run_tests_marker_468(tmp_path)
    cmd = f"{sys.executable} -m pytest -q tests"
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "python", "test": cmd}), encoding="utf-8")
    cp = run_run_tests_marker_468(tmp_path, "-m", "integration")
    assert cp.returncode == 0, cp.both
    log = Path(summary(tmp_path)["output"]).read_text(encoding="utf-8")
    assert "-m integration" in log

def test_background_pointer_mode_fast_with_marker(tmp_path):
    project_run_tests_marker_468(tmp_path)
    cp = run_run_tests_marker_468(tmp_path, "--background", "-m", "integration")
    assert cp.returncode == 0, cp.both
    ptr = json.loads((tmp_path / ".superlite" / "test-summary.latest").read_text(encoding="utf-8"))
    assert ptr["mode"] == "fast"
    wait = next(x for x in cp.stdout.splitlines() if x.startswith("wait:"))
    path = re.search(r"--wait (\S+)$", wait).group(1)
    w = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_marker_468, "--wait", path], capture_output=True, text=True, timeout=120, cwd=tmp_path)
    assert w.returncode == 0, w.stdout + w.stderr

def test_exit3_text_unchanged(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text("def test_a():\n    import os; os._exit(3)\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    cp = run_run_tests_marker_468(tmp_path, "--full")
    assert cp.returncode == 2, cp.both
    assert summary(tmp_path)["error"].startswith("pytest produced no results (exit 3): ")

def test_with_marker_refuses_shell_operators_after_pytest():
    for cmd in ("pytest -q | tee log", "pytest -q|tee log", "pytest -q; echo done", "pytest -q && echo ok", "pytest -q > out.txt"):
        assert run_tests.with_marker(cmd, "x") is None, cmd
    assert run_tests.with_marker("pytest -q -k 'a|b'", "x") == "pytest -q -k 'a|b' -m x"


# ---- test_run_tests_maxapp_platforms_1076
# #1076: the full-run platform warning reads the platforms a `maxapp test` command builds.
PKG_run_tests_maxapp_platforms_1076 = 'let package = Package(name: "P", platforms: [.iOS(.v17), .macOS(.v14)], targets: [])\n'

def project_run_tests_maxapp_platforms_1076(tmp_path, command, maxapp=None):
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True)
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": command}), encoding="utf-8")
    (proj / "Package.swift").write_text(PKG_run_tests_maxapp_platforms_1076, encoding="utf-8")
    if maxapp is not None:
        (proj / ".maxapp").write_text(maxapp, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=proj, check=True)
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "maxapp"
    fake.write_text("#!/bin/sh\necho 'Executed 3 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds'\n", encoding="utf-8")
    fake.chmod(0o755)
    return proj

def rt_run_tests_maxapp_platforms_1076(tmp_path, proj):
    env = {**{k: v for k, v in os.environ.items() if k not in ENV_DROP},
           "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", "SUPERLITE_HOME": str(tmp_path / "home"),
           "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0"}
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, "--full"], cwd=proj, env=env, capture_output=True, text=True, timeout=120)
    cp.both = cp.stdout + cp.stderr
    return cp

def summary_run_tests_maxapp_platforms_1076(proj):
    return json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))

def test_maxapp_ios_builds_both(tmp_path):
    proj = project_run_tests_maxapp_platforms_1076(tmp_path, "maxapp test --ios")
    cp = rt_run_tests_maxapp_platforms_1076(tmp_path, proj)
    assert cp.returncode == 0, cp.both
    assert "Package.swift declares" not in cp.stderr and "warning" not in summary_run_tests_maxapp_platforms_1076(proj)

def test_plain_maxapp_follows_test_full(tmp_path):
    proj = project_run_tests_maxapp_platforms_1076(tmp_path, "maxapp test", maxapp="test_full=macOS iOS\n")
    cp = rt_run_tests_maxapp_platforms_1076(tmp_path, proj)
    assert cp.returncode == 0, cp.both
    assert "Package.swift declares" not in cp.stderr and "warning" not in summary_run_tests_maxapp_platforms_1076(proj)

def test_plain_maxapp_without_ios_warns_ios(tmp_path):
    proj = project_run_tests_maxapp_platforms_1076(tmp_path, "maxapp test")
    cp = rt_run_tests_maxapp_platforms_1076(tmp_path, proj)
    assert "WARNING: Package.swift declares iOS, macOS; this full run built for macOS only" in cp.stderr, cp.both
    assert "built for macOS only" in summary_run_tests_maxapp_platforms_1076(proj)["warning"]

def test_malformed_test_full_counts_macos(tmp_path):
    proj = project_run_tests_maxapp_platforms_1076(tmp_path, "maxapp test", maxapp="test_full=iOS\n")
    cp = rt_run_tests_maxapp_platforms_1076(tmp_path, proj)
    assert "this full run built for macOS only" in cp.stderr, cp.both

def test_built_platforms_unit(tmp_path):
    assert run_tests.built_platforms(tmp_path, "maxapp test --ios", []) == ["macOS", "iOS"]
    assert run_tests.built_platforms(tmp_path, "maxapp test", []) == ["macOS"]
    assert run_tests.built_platforms(tmp_path, "maxapp test --only A/B", []) == []
    assert run_tests.built_platforms(tmp_path, "swift test", []) == ["macOS"]
    assert run_tests.built_platforms(tmp_path, "xcodebuild test -scheme A", ["platform=iOS Simulator,name=iPhone 16", "platform=macOS"]) == ["iOS", "macOS"]

def test_docs_name_both_rules():
    tools = (SCRIPTS.parents[2] / "docs" / "tools.md").read_text(encoding="utf-8")
    assert "every summary block counts: a run that prints several" in tools
    assert "without destinations `maxapp test --ios` counts as built for macOS and iOS" in tools


# ---- test_run_tests_mutate_task_1387
# #1387: a mutation tree accepts --task and runs the task's **Tests:** cmd= in place.
CMD_run_tests_mutate_task_1387 = "echo ran > ran.txt"

def plan_with(x, owner_cmd=CMD_run_tests_mutate_task_1387, tasks=None):
    tasks = tasks or [{"id": "T1", "owns": "src/b.py", "tests": f"fast cmd={owner_cmd}" if owner_cmd else "fast"},
                      {"id": "T2", "owns": "src/a.py", "tests": "fast cmd=echo two > two.txt"}]
    return make_plan_run_tests_plan_fallback(x / "docs", tasks, name="p.md")

def test_mutation_task_examples(tmp_path):
    plan = make_plan_run_tests_plan_fallback(tmp_path, [{"id": "T2", "owns": "tests/py/test_a.py", "tests": "fast cmd=uv run pytest tests/py"},
                                {"id": "T3", "owns": "tests/py/test_c.py", "tests": "fast cmd=echo c"},
                                {"id": "T4", "owns": "tests/py/test_d.py", "tests": "fast"}], name="p.md")
    assert rt.mutation_task(str(plan), ["tests/py/test_a.py"]) == "T2"
    assert rt.mutation_task(str(plan), ["tests/py/test_zzz.py"]) is None
    assert rt.mutation_task(str(plan), ["tests/py/test_a.py", "tests/py/test_c.py"]) is None
    assert rt.mutation_task(str(plan), ["tests/py/test_d.py"]) is None

def test_mutate_tree_runs_task_cmd(tmp_path):
    x, tree, _ = repo_run_tests_mutate_1178(tmp_path)
    plan = plan_with(x)
    cp = go_run_tests_mutate_1178(x, tree, plan, "--fast", "src/b.py", "--task", "T1")
    assert cp.returncode == 0, cp.err
    assert (tree / "ran.txt").exists()
    assert not (x / "ran.txt").exists()
    assert not (tree / ".superlite/trees").exists() and not (x / ".superlite/trees").exists()

def test_mutate_tree_task_keeps_state_in_tree(tmp_path):
    x, tree, _ = repo_run_tests_mutate_1178(tmp_path)
    plan = plan_with(x)
    before = project_state(x)
    cp = go_run_tests_mutate_1178(x, tree, plan, "--fast", "src/b.py", "--task", "T1")
    assert cp.returncode == 0, cp.err
    assert project_state(x) == before
    assert (tree / ".superlite/test-summary.json").is_file()

def test_mutate_tree_owner_task_implied(tmp_path):
    x, tree, _ = repo_run_tests_mutate_1178(tmp_path)
    plan = plan_with(x)
    cp = go_run_tests_mutate_1178(x, tree, plan, "--fast", "src/b.py")
    assert cp.returncode == 0, cp.err
    assert (tree / "ran.txt").exists()
    assert "run_tests: mutation tree: src/b.py belong to T1; runs its test command" in cp.err

def test_mutate_tree_task_refuses_tree_flags(tmp_path):
    x, tree, _ = repo_run_tests_mutate_1178(tmp_path)
    plan = plan_with(x)
    for flag, extra in (("--also", ["x"]), ("--record", []), ("--affected", [])):
        cp = go_run_tests_mutate_1178(x, tree, plan, "--task", "T1", flag, *extra)
        assert cp.returncode == 2, (flag, cp.err)
        assert f"run_tests: a mutation tree runs in place: drop {flag}" in cp.err

def test_mutate_tree_unowned_path_keeps_project_command(tmp_path):
    x, tree, _ = repo_run_tests_mutate_1178(tmp_path)
    plan = plan_with(x, tasks=[{"id": "T1", "owns": "src/zzz.py", "tests": f"fast cmd={CMD_run_tests_mutate_task_1387}"}])
    cp = go_run_tests_mutate_1178(x, tree, plan, "--fast", "src/b.py")
    assert cp.returncode == 0, cp.err
    assert not (tree / "ran.txt").exists()
    assert "belong to" not in cp.err

def test_docs_mutation_row_names_task():
    row = next(ln for ln in (ROOT_TOOLS).splitlines() if ln.startswith("| `run_tests` mutation tree"))
    assert "`--task Tn`" in row and "`cmd=`" in row
    assert "`--task` exits 2" not in row


# ---- test_run_tests_no_result_trace
# A run_tests no-result stop names the command, the exit code and a kept log (#330).
def swift_zero(tmp_path, pad=0):
    zero = "Executed 0 tests, with 0 failures (0 unexpected) in 0.0 (0.0) seconds"
    tail = f"  # {'x' * pad}" if pad else ""
    cmd = f'{sys.executable} -c "print(\'{zero}\'); print(\'nothing here\'){tail}"'
    spec = {"language": "swift", "test": cmd, "test_file": cmd}
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(spec), encoding="utf-8")
    return cmd

def incidents_run_tests_no_result_trace(tmp_path):
    f = tmp_path / ".superlite" / "incidents.jsonl"
    rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
    return [r for r in rows if r.get("kind") == "no-result"]

def zero_run(tmp_path):
    cmd = swift_zero(tmp_path)
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    return cmd, cp

def test_zero_count_stop_names_command_exit_and_log(tmp_path):
    cmd, cp = zero_run(tmp_path)
    assert cp.returncode == 1, cp.both
    (inc,) = incidents_run_tests_no_result_trace(tmp_path)
    assert inc["exit"] == 0
    assert inc["command"] == cmd[:run_tests.INCIDENT_COMMAND_CHARS]
    log = inc["log"]
    assert os.path.isfile(log) and os.path.dirname(log).endswith(".superlite")
    text = open(log, encoding="utf-8").read()
    assert "command: " in text and "exit: 0" in text and "nothing here" in text
    assert inc["target"] == f"filter matched no test; exit 0 from `{cmd[:run_tests.TARGET_COMMAND_CHARS]}`; log {log}"
    assert f"run_tests: no-result log {log}" in cp.err

def test_long_command_is_cut_in_target_and_incident(tmp_path):
    cmd = swift_zero(tmp_path, pad=400)
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 1, cp.both
    assert (run_tests.TARGET_COMMAND_CHARS, run_tests.INCIDENT_COMMAND_CHARS) == (200, 300)
    assert len(cmd) > 400
    (inc,) = incidents_run_tests_no_result_trace(tmp_path)
    assert inc["command"] == cmd[:300]
    log = inc["log"]
    assert inc["target"] == f"filter matched no test; exit 0 from `{cmd[:200]}`; log {log}"
    assert f"command: {cmd}\n" in open(log, encoding="utf-8").read()

def test_pytest_no_result_names_the_exit(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text("def test_a():\n    import os; os._exit(3)\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    (inc,) = incidents_run_tests_no_result_trace(tmp_path)
    assert inc["exit"] == 3 and "pytest" in inc["command"]
    s = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert s["error"].startswith("pytest produced no results (exit 3): ")
    assert "exit: 3" in open(inc["log"], encoding="utf-8").read()

def test_auto_entry_carries_the_target(tmp_path, monkeypatch):
    zero_run(tmp_path)
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    stops = finish.read_stops(tmp_path / ".superlite" / "incidents.jsonl")
    assert finish.log_auto(stops) == 1
    rows = [json.loads(x) for x in (home / "feedback.jsonl").read_text(encoding="utf-8").splitlines()]
    (e,) = rows
    assert e["tool"] == "run_tests" and e["reason"] == "no-result"
    assert "exit 0 from `" in e["text"] and "; log " in e["text"]

def test_tree_stop_names_the_tree(tmp_path):
    plan = setup(tmp_path)
    cmd = swift_zero(tmp_path)
    spec = {"language": "swift", "test": cmd, "test_file": cmd, "isolate": True}
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(spec), encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", "--task", "T1", "--plan", plan, cwd=tmp_path)
    assert cp.returncode == 1, cp.both
    (inc,) = incidents_run_tests_no_result_trace(tmp_path)
    assert inc["cwd"].replace("\\", "/").endswith(".superlite/trees/T1")
    (stop,) = finish.read_stops(tmp_path / ".superlite" / "incidents.jsonl")
    assert stop[2].endswith(f"(cwd {inc['cwd']})")

def test_no_result_logs_keep_the_newest_20(tmp_path):
    paths = [run_tests.no_result_log(str(tmp_path / "s.json"), "c", "/r", 1, ["x"]) for _ in range(22)]
    assert all(paths)
    left = sorted(p.name for p in tmp_path.glob("no-result-*.log"))
    assert len(left) == 20
    assert not os.path.exists(paths[0]) and not os.path.exists(paths[1])
    assert os.path.exists(paths[-1])

def test_unwritable_log_returns_empty(tmp_path):
    (tmp_path / "f").write_text("x", encoding="utf-8")
    assert run_tests.no_result_log(str(tmp_path / "f" / "s.json"), "c", "/r", 1, ["x"]) == ""

def test_target_text():
    assert run_tests.no_result_target("x", 3, "") == "exit 3 from `x`; log not written"


# ---- test_run_tests_node_modules
# run_tests: a Node runner without node_modules is a usage error (#269), not a test failure.
SCRIPTS_run_tests_node_modules = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_node_modules = "run_tests"

posix = pytest.mark.skipif(os.name == "nt", reason="fake npm is a sh script")

PKG_run_tests_node_modules = {"scripts": {"test": "vitest"}, "devDependencies": {"vitest": "1"}}

def spec(command="npm test", python=False, setup=""):
    return {"python": python, "command": command, "setup": setup, "language": "typescript"}

def project_run_tests_node_modules(tmp_path, pkg=PKG_run_tests_node_modules, lock="bun.lock"):
    (tmp_path / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
    if lock:
        (tmp_path / lock).write_text("", encoding="utf-8")
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    npm = bindir / "npm"
    npm.write_text('#!/bin/sh\ntouch ran.txt\necho "Tests  1 passed (1)"\n', encoding="utf-8")
    npm.chmod(0o755)
    return tmp_path

def rt_run_tests_node_modules(root, *args):
    env = {**os.environ, "PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_STATE_DIR"):
        env.pop(k, None)
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_node_modules, *args], cwd=root, env=env, capture_output=True, text=True, timeout=120)

def text(root, cmd="bun install --frozen-lockfile"):
    return f"node_modules missing in {root}: run {cmd} first"

@posix
def test_missing_node_modules_is_usage_error(tmp_path):
    root = project_run_tests_node_modules(tmp_path)
    r = rt_run_tests_node_modules(root, "--full")
    assert r.returncode == 2
    assert f"run_tests: {text(root)}" in r.stderr
    assert r.stdout.strip() == "0 0 0 0.0"
    summary = json.loads((root / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert summary["error"] == text(root)
    inc = root / ".superlite" / "incidents.jsonl"
    if inc.exists():
        assert "test-failure" not in inc.read_text(encoding="utf-8")
        assert "no-result" not in inc.read_text(encoding="utf-8")
    ledger = root / ".superlite" / "ledger.md"
    assert not ledger.exists() or "- tests" not in ledger.read_text(encoding="utf-8")
    assert not (root / "ran.txt").exists()

@posix
def test_fast_run_same_usage_error(tmp_path):
    root = project_run_tests_node_modules(tmp_path)
    (root / "src").mkdir()
    (root / "src" / "a.test.ts").write_text("", encoding="utf-8")
    r = rt_run_tests_node_modules(root, "--fast", "src/a.test.ts")
    assert r.returncode == 2
    assert f"run_tests: {text(root)}" in r.stderr

@pytest.mark.parametrize("lock,cmd", [
    ("package-lock.json", "npm ci"), ("pnpm-lock.yaml", "pnpm install --frozen-lockfile"),
    ("yarn.lock", "yarn install --frozen-lockfile"), ("bun.lockb", "bun install --frozen-lockfile"), (None, "npm install")])
def test_install_command_per_lockfile(tmp_path, lock, cmd):
    root = project_run_tests_node_modules(tmp_path, lock=lock)
    assert run_tests.node_install_line(root, spec()) == text(root, cmd)

@posix
def test_node_modules_present_runs(tmp_path):
    root = project_run_tests_node_modules(tmp_path)
    (root / "node_modules").mkdir()
    r = rt_run_tests_node_modules(root, "--full")
    assert r.returncode == 0, r.stderr
    assert (root / "ran.txt").exists()

def test_no_dependencies_no_check(tmp_path):
    root = project_run_tests_node_modules(tmp_path, pkg={"scripts": {"test": "vitest"}})
    assert run_tests.node_install_line(root, spec()) is None

def test_setup_skips_check(tmp_path):
    root = project_run_tests_node_modules(tmp_path)
    assert run_tests.node_install_line(root, spec(setup="npm ci")) is None

def test_yarn_pnp_skips_check(tmp_path):
    root = project_run_tests_node_modules(tmp_path)
    (root / ".pnp.cjs").write_text("", encoding="utf-8")
    assert run_tests.node_install_line(root, spec()) is None

def test_non_node_command_skips(tmp_path):
    root = project_run_tests_node_modules(tmp_path)
    assert run_tests.node_install_line(root, spec(command="cargo test")) is None

def test_python_spec_skips(tmp_path):
    root = project_run_tests_node_modules(tmp_path)
    assert run_tests.node_install_line(root, spec(python=True, command=None)) is None

def test_env_prefix_still_node(tmp_path):
    root = project_run_tests_node_modules(tmp_path)
    assert run_tests.node_install_line(root, spec(command="CI=1 npm test")) == text(root)

@posix
def test_background_parent_refuses(tmp_path):
    root = project_run_tests_node_modules(tmp_path)
    r = rt_run_tests_node_modules(root, "--full", "--background")
    assert r.returncode == 2
    assert "summary:" not in r.stdout
    assert not (root / ".superlite" / "test-summary.latest").exists()

def test_peer_dependencies_only_no_check(tmp_path):
    project_run_tests_node_modules(tmp_path, pkg={"scripts": {"test": "vitest"}, "peerDependencies": {"react": "1"}})
    assert run_tests.node_install_line(tmp_path, spec()) is None

def test_background_resolve_crash_still_starts(tmp_path, monkeypatch):
    project_run_tests_node_modules(tmp_path)
    monkeypatch.chdir(tmp_path)
    started = []
    monkeypatch.setattr(run_tests.testcmd, "resolve", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(run_tests, "start_background", lambda a, argv: started.append(1) or 0)
    assert run_tests.main(["--full", "--background"]) == 0
    assert started == [1]


# ---- test_run_tests_other_checkout_1508
# #1508: a task tree run refuses when the run's state folder lies in another checkout of the same repository than
# the cwd's, so a lead's task tree is never made in the main checkout.
SCRIPTS_run_tests_other_checkout_1508 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_other_checkout_1508 = "run_tests"

OUT_run_tests_other_checkout_1508 = "Executed 2 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds"

def clean_env_run_tests_other_checkout_1508(**extra):
    env = {k: v for k, v in os.environ.items() if k not in DROP and not k.startswith("SUPERLITE_FLEET_")}
    env.update(PYTHONIOENCODING="utf-8", **extra)
    return env

def git_run_tests_other_checkout_1508(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                   capture_output=True, env=clean_env_run_tests_other_checkout_1508())

def swift_run_tests_other_checkout_1508(folder):
    cmd = f'{sys.executable} -c "print(\'{OUT_run_tests_other_checkout_1508}\')"'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "test-cmd.json").write_text(
        json.dumps({"language": "swift", "test": cmd, "test_file": cmd, "isolate": True}), encoding="utf-8")

@pytest.fixture
def repo_run_tests_other_checkout_1508(tmp_path):
    main = tmp_path.resolve() / "main"
    (main / "src").mkdir(parents=True)
    (main / "src" / "a.c").write_text("a", encoding="utf-8")
    (main / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    git_run_tests_other_checkout_1508(main, "init", "-q", "-b", "main")
    git_run_tests_other_checkout_1508(main, "add", "-A")
    git_run_tests_other_checkout_1508(main, "commit", "-q", "-m", "init")
    wt = main / ".claude" / "worktrees" / "b1"
    git_run_tests_other_checkout_1508(main, "worktree", "add", "-q", "-b", "b1", str(wt))
    swift_run_tests_other_checkout_1508(main / ".superlite")
    swift_run_tests_other_checkout_1508(wt / ".superlite")
    plan = make_plan_run_tests_plan_fallback(wt / ".superlite", [{"id": "T1", "owns": "src/a.c"}], name="p.md")
    return main, wt, plan, tmp_path.resolve() / "home"

def rt_run_tests_other_checkout_1508(cwd, home, state, *args):
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_other_checkout_1508, *map(str, args)], cwd=cwd, capture_output=True, text=True,
                        env=clean_env_run_tests_other_checkout_1508(SUPERLITE_HOME=str(home), SUPERLITE_STATE_DIR=str(state)), timeout=120)
    cp.both = cp.stdout + cp.stderr
    return cp

def test_task_tree_refused_from_other_checkout(repo_run_tests_other_checkout_1508):
    main, wt, _, home = repo_run_tests_other_checkout_1508
    cp = rt_run_tests_other_checkout_1508(main, home, wt / ".superlite", "--fast", "src/a.c", "--task", "T1")
    assert cp.returncode == 2, cp.both
    assert f"sl -C {wt} run_tests" in cp.stderr
    assert "--plan" in cp.stderr
    assert not (main / ".superlite" / "trees" / "T1").exists()

def test_task_tree_in_own_checkout_runs(repo_run_tests_other_checkout_1508):
    _, wt, plan, home = repo_run_tests_other_checkout_1508
    cp = rt_run_tests_other_checkout_1508(wt, home, wt / ".superlite", "--fast", "src/a.c", "--task", "T1", "--plan", plan)
    assert "another checkout" not in cp.stderr
    assert cp.returncode == 0, cp.both
    assert (wt / ".superlite" / "trees" / "T1").is_dir()

def test_plain_run_not_refused(repo_run_tests_other_checkout_1508):
    main, wt, _, home = repo_run_tests_other_checkout_1508
    cp = rt_run_tests_other_checkout_1508(main, home, wt / ".superlite", "--fast", "src/a.c")
    assert "another checkout" not in cp.stderr
    assert cp.returncode == 0, cp.both

def test_local_plan_with_foreign_env_refused(repo_run_tests_other_checkout_1508):
    main, wt, _, home = repo_run_tests_other_checkout_1508
    cp = rt_run_tests_other_checkout_1508(main, home, wt / ".superlite", "--fast", "src/a.c", "--task", "T1", "--plan", ".superlite")
    assert cp.returncode == 2, cp.both
    assert f"sl -C {wt} run_tests" in cp.stderr
    assert not (main / ".superlite" / "trees" / "T1").exists()

def test_refusal_keeps_trees_and_claims(repo_run_tests_other_checkout_1508):
    main, wt, _, home = repo_run_tests_other_checkout_1508
    (main / ".superlite" / "trees" / "T2").mkdir(parents=True)
    (wt / ".superlite" / "progress.md").write_text("- commit T2 5e9dd8b464 x\n", encoding="utf-8")
    cp = rt_run_tests_other_checkout_1508(main, home, wt / ".superlite", "--fast", "src/a.c", "--task", "T1", "--also", "x.py")
    assert cp.returncode == 2, cp.both
    assert (main / ".superlite" / "trees" / "T2").is_dir()
    for ledger in (main / ".superlite" / "progress.md", wt / ".superlite" / "progress.md"):
        assert "also commits" not in (ledger.read_text(encoding="utf-8") if ledger.exists() else "")

def test_affected_worker_run_refused_from_other_checkout(repo_run_tests_other_checkout_1508):
    main, wt, _, home = repo_run_tests_other_checkout_1508
    cmd = f'{sys.executable} -c "print(\'{OUT_run_tests_other_checkout_1508}\')"'  # a shell stack: --affected selects the changed pytest file
    (main / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "shell", "test": cmd, "test_file": cmd, "isolate": True}), encoding="utf-8")
    (main / "tests").mkdir()
    (main / "tests" / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    cp = rt_run_tests_other_checkout_1508(main, home, wt / ".superlite", "--affected", "--files", "tests/test_a.py", "--worker", "R1")
    assert cp.returncode == 2, cp.both
    assert f"sl -C {wt} run_tests" in cp.stderr
    assert not (main / ".superlite" / "trees" / "worker-R1").exists()


# ---- test_run_tests_output_501
# run_tests keeps every run's full output in <summary>.output.log (#501).
SCRIPTS_run_tests_output_501 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_output_501 = "run_tests"

def run_run_tests_output_501(*args, cwd):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") or k == "SUPERLITE_HOME"}
    env.update(DISK_FREE, PYTHONIOENCODING="utf-8")
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_output_501, *map(str, args)], capture_output=True, cwd=cwd, env=env, timeout=120)
    cp.out, cp.err = cp.stdout.decode("utf-8"), cp.stderr.decode("utf-8")
    return cp

def pyproject(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    print('WIRE-1')\n", encoding="utf-8")
    return tmp_path

def cmd_project_run_tests_output_501(tmp_path, cmd):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "go", "isolate": False, "test": cmd, "test_file": cmd}), encoding="utf-8")
    return tmp_path

def test_output_log_path_names():
    assert run_tests.output_log_path("/r/.superlite/test-summary.json") == Path("/r/.superlite/test-summary.output.log")
    n = "/r/.superlite/test-summary-20261111T001500-123-abcdef.json"
    assert run_tests.output_log_path(n) == Path("/r/.superlite/test-summary-20261111T001500-123-abcdef.output.log")

def test_keep_output_text(tmp_path):
    s = tmp_path / "test-summary.json"
    got = run_tests.keep_output(str(s), "npm test", 1, "x\n")
    assert Path(got) == tmp_path / "test-summary.output.log"
    assert Path(got).read_text(encoding="utf-8") == "command: npm test\nexit: 1\n\nx\n"

def test_pytest_print_in_output_log(tmp_path):
    pyproject(tmp_path)
    r = run_run_tests_output_501("--fast", "tests/test_a.py", cwd=tmp_path)
    assert r.returncode == 0, r.err
    m = re.search(r"run_tests: output (\S+)", r.err)
    assert m, r.err
    assert "WIRE-1" in Path(m.group(1)).read_text(encoding="utf-8")

def test_wait_names_output(tmp_path):
    pyproject(tmp_path)
    b = run_run_tests_output_501("--fast", "tests/test_a.py", "--background", cwd=tmp_path)
    path = re.search(r"summary: (\S+)", b.out).group(1)
    w = run_run_tests_output_501("--wait", path, cwd=tmp_path)
    lines = w.err.strip().splitlines()
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    assert lines[-1] == "tests (fast): 1 passed, 0 failed"
    assert lines[-2] == f"output: {data['output']}"
    assert data["output"] == str(Path(path).with_suffix(".output.log"))
    assert "WIRE-1" in Path(data["output"]).read_text(encoding="utf-8")

def test_testcmd_output_log(tmp_path):
    cmd_project_run_tests_output_501(tmp_path, "sh t.sh")
    (tmp_path / "t.sh").write_text("echo HELLO\necho '1 passed'\n", encoding="utf-8")
    r = run_run_tests_output_501("--full", cwd=tmp_path)
    assert r.returncode == 0, r.err
    log = (tmp_path / ".superlite" / "test-summary.output.log").read_text(encoding="utf-8")
    assert "HELLO" in log and "command: sh t.sh" in log and "exit: 0" in log

def test_retention_20(tmp_path):
    for n in range(25):
        p = tmp_path / f"test-summary-{n:02d}.output.log"
        p.write_text("old", encoding="utf-8")
        os.utime(p, (1000 + n, 1000 + n))
    got = run_tests.keep_output(str(tmp_path / "test-summary.json"), "c", 0, "t")
    logs = list(tmp_path.glob("*.output.log"))
    assert len(logs) == 20
    assert Path(got) in logs

def test_unwritable_returns_empty(tmp_path):
    f = tmp_path / "afile"
    f.write_text("x", encoding="utf-8")
    assert run_tests.keep_output(str(f / "test-summary.json"), "c", 0, "t") == ""

def test_limit_kill_keeps_output(tmp_path):
    cmd_project_run_tests_output_501(tmp_path, "sh -c 'echo started; sleep 30'")
    r = run_run_tests_output_501("--full", "--limit", "1", cwd=tmp_path)
    assert r.returncode == 2, r.err
    data = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert "started" in Path(data["output"]).read_text(encoding="utf-8")


# ---- test_run_tests_passthrough_only_1371
# #1371: a passthrough --only that conflicts with the --fast filter is refused (GitHub #1371).
CFG_run_tests_passthrough_only_1371 = {"language": "swift", "test": "echo FULL > .superlite/got.txt", "test_file": "echo ran > .superlite/got.txt; echo {only_testing}"}

def test_passthrough_only_detected():
    assert run_tests.passthrough_only(["--only", "App/X"]) == "--only App/X"
    assert run_tests.passthrough_only(["--only=App"]) == "--only=App"
    assert run_tests.passthrough_only(["-only-testing:App"]) == "-only-testing:App"
    assert run_tests.passthrough_only(["-v"]) is None

def test_passthrough_only_refused(tmp_path):
    root = xcode_repo(tmp_path, CFG_run_tests_passthrough_only_1371)
    cp = rt_run_tests_swift_only_testing(root, "--fast", "AppTests/FooTests.swift", "--", "--only", "App")
    assert cp.returncode == 2, cp.stderr
    assert "--only App" in cp.stderr
    assert "--fast paths already select the tests" in cp.stderr
    assert "--fast Tests/<Target>" in cp.stderr and "--fast <Target>" in cp.stderr
    assert not (root / ".superlite" / "got.txt").exists()
    assert not (root / ".superlite" / "incidents.jsonl").exists()

def test_passthrough_without_fast_filter_runs(tmp_path):
    root = xcode_repo(tmp_path, CFG_run_tests_passthrough_only_1371)
    cp = rt_run_tests_swift_only_testing(root, "--full", "--", "--only", "App")
    assert "already select the tests" not in cp.stderr
    assert "echo FULL > .superlite/got.txt --only App" in cp.stderr  # the --full command ran with the pass-through
    assert (root / ".superlite" / "got.txt").read_text(encoding="utf-8").split() == ["FULL", "--only", "App"]


# ---- test_run_tests_paths_claims
# run_tests: a missing --fast path is a usage error (#235), claimed files reach the --task tree (#239), a no-count run is a stop (#240).
COMMIT_TASK = "commit_task"

def go_run_tests_paths_claims(cwd, *args):
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")

def pyproj(tmp_path):
    root = tmp_path.resolve() / "proj"
    (root / ".superlite").mkdir(parents=True)
    (root / "sub").mkdir()
    (root / "tests").mkdir()
    (root / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    return root

def incidents_run_tests_paths_claims(root):
    p = root / ".superlite" / "incidents.jsonl"
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]

def test_missing_fast_paths_example(tmp_path, monkeypatch):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert rt.missing_fast_paths(["tests/test_a.py::test_x[1]", "tests/nope.py"]) == ["tests/nope.py"]

def test_missing_fast_path_is_a_usage_error(tmp_path):
    root = pyproj(tmp_path)
    cp = go_run_tests_paths_claims(root / "sub", "--fast", "tests/test_a.py")
    assert cp.returncode == 2, cp.stdout + cp.stderr
    assert "run_tests: test path not found: sub/tests/test_a.py" in cp.stderr
    assert f"cwd {root}/sub" in cp.stderr
    assert f"root {root}" in cp.stderr
    assert not [r for r in incidents_run_tests_paths_claims(root) if r.get("kind") == "no-result"]
    assert summary(root)["error"].startswith("test path not found")

def test_node_suffix_is_stripped(tmp_path):
    root = pyproj(tmp_path)
    cp = go_run_tests_paths_claims(root, "--fast", "tests/test_a.py::test_a")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert cp.stdout.split()[:3] == ["1", "0", "0"]

def test_background_parent_refuses_missing_path(tmp_path):
    root = pyproj(tmp_path)
    cp = go_run_tests_paths_claims(root, "--fast", "tests/nope.py", "--background")
    assert cp.returncode == 2, cp.stdout + cp.stderr
    assert "summary:" not in cp.stdout
    assert not (root / ".superlite" / "test-summary.latest").exists()

def two_tasks(tmp_path):
    setup(tmp_path)
    (tmp_path / "src" / "b.txt").write_text("base", encoding="utf-8")
    git_run_tests_plan_fallback(tmp_path, "add", "-A")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "b")
    return make_plan_run_tests_plan_fallback(tmp_path / "docs" / "plans", [{"id": "T1", "owns": "src/a.txt"}, {"id": "T2", "owns": "src/b.txt"}], name="p.md")

def full_t1(tmp_path, plan):
    cp = go_run_tests_paths_claims(tmp_path, "--full", "--task", "T1", "--plan", str(plan))
    assert cp.returncode == 0, cp.stdout + cp.stderr
    return tmp_path / ".superlite" / "trees" / "T1"

def test_claimed_file_reaches_the_tree(tmp_path):
    plan = two_tasks(tmp_path)
    cp = subprocess.run([sys.executable, str(ENTRY), COMMIT_TASK, "T1", "--claim", "src/b.txt", "--ruling", "x", "--plan", str(plan),
                         "--ledger", str(tmp_path / ".superlite" / "progress.md")],
                        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    (tmp_path / "src" / "b.txt").write_text("new", encoding="utf-8")
    tree = full_t1(tmp_path, plan)
    assert (tree / "src" / "b.txt").read_text(encoding="utf-8") == "new"

def test_also_dir_entry_reaches_the_tree(tmp_path):
    plan = two_tasks(tmp_path)
    with (tmp_path / ".superlite" / "progress.md").open("a", encoding="utf-8") as f:
        f.write("- Ruling: T1 also commits src/c/ - why\n")
    (tmp_path / "src" / "c").mkdir()
    (tmp_path / "src" / "c" / "x.txt").write_text("c", encoding="utf-8")
    tree = full_t1(tmp_path, plan)
    assert (tree / "src" / "c" / "x.txt").read_text(encoding="utf-8") == "c"

def test_unclaimed_file_stays_at_base(tmp_path):
    plan = two_tasks(tmp_path)
    (tmp_path / "src" / "b.txt").write_text("edited", encoding="utf-8")
    tree = full_t1(tmp_path, plan)
    assert (tree / "src" / "b.txt").read_text(encoding="utf-8") == "base"

def swift_proj(tmp_path, printed, code=0):
    (tmp_path / ".superlite").mkdir()
    cmd = f'{sys.executable} -c "import sys; print({printed!r}); sys.exit({code})"'
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd}), encoding="utf-8")

def test_no_count_run_is_a_no_result_stop(tmp_path):
    swift_proj(tmp_path, "Executed 0 tests, with 0 failures (0 unexpected) in 0.0 (0.0) seconds")
    cp = go_run_tests_paths_claims(tmp_path, "--fast", "Tests/AppTests/FooTests.swift")
    assert cp.returncode == 1, cp.stdout + cp.stderr
    assert cp.stdout.split()[:3] == ["0", "0", "0"]
    err = summary(tmp_path)["error"]
    assert err.startswith("no tests ran:") and "Executed 0 tests" in err
    assert len([r for r in incidents_run_tests_paths_claims(tmp_path) if r.get("kind") == "no-result"]) == 1

def test_counted_run_unchanged(tmp_path):
    swift_proj(tmp_path, OUT)
    cp = go_run_tests_paths_claims(tmp_path, "--fast", "Tests/AppTests/FooTests.swift")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert cp.stdout.split()[:3] == ["2", "0", "0"]

def test_green_exit_without_count_is_a_stop(tmp_path):
    swift_proj(tmp_path, "Build succeeded")
    cp = go_run_tests_paths_claims(tmp_path, "--fast", "Tests/AppTests/FooTests.swift")
    assert cp.returncode == 1, cp.stdout + cp.stderr
    assert cp.stdout.split()[:3] == ["0", "0", "0"]
    assert summary(tmp_path)["error"].startswith("no tests ran:")


# ---- test_run_tests_paths_dropped_708
# run_tests --fast says when the test command takes no paths and runs whole (#708).
RUN_TESTS_run_tests_paths_dropped_708 = "run_tests"

LINE_run_tests_paths_dropped_708 = f"run_tests: {NOTE}; the whole command runs: bash all.sh"

def run_run_tests_paths_dropped_708(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), PYTHONIOENCODING="utf-8")
    sl = tmp_path / ".superlite"
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_paths_dropped_708, *map(str, args), "--log", str(sl / "incidents.jsonl"),
                         "--ledger", str(sl / "ledger.md"), "--summary", str(sl / "test-summary.json")],
                        capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)
    cp.both = cp.stdout + cp.stderr
    return cp

def project_run_tests_paths_dropped_708(tmp_path, cfg):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    (tmp_path / "all.sh").write_text('echo "3 passed"\n', encoding="utf-8")
    (tmp_path / "run.sh").write_text('echo "$# passed"\n', encoding="utf-8")
    (tmp_path / "a.sh").write_text("exit 0\n", encoding="utf-8")
    return tmp_path

def test_fast_paths_dropped_line(tmp_path):
    project_run_tests_paths_dropped_708(tmp_path, {"language": "shell", "test": "bash all.sh"})
    cp = run_run_tests_paths_dropped_708(tmp_path, "--fast", "a.sh")
    assert cp.returncode == 0, cp.both
    assert cp.stderr.count(LINE_run_tests_paths_dropped_708) == 1, cp.stderr
    data = summary(tmp_path)
    assert data["mode"] == "fast"
    assert data["passed"] == 3
    assert data["paths_dropped"] == NOTE
    assert run_tests.summary_line(data) == f"tests (whole command, {NOTE}): 3 passed, 0 failed"

def test_files_template_no_line(tmp_path):
    project_run_tests_paths_dropped_708(tmp_path, {"language": "shell", "test": "bash all.sh", "test_file": "bash run.sh {files}"})
    cp = run_run_tests_paths_dropped_708(tmp_path, "--fast", "a.sh")
    assert cp.returncode == 0, cp.both
    assert "--fast paths not passed" not in cp.stderr
    data = summary(tmp_path)
    assert data["passed"] == 1
    assert "paths_dropped" not in data
    assert run_tests.summary_line(data) == "tests (fast): 1 passed, 0 failed"

def test_full_run_no_line(tmp_path):
    project_run_tests_paths_dropped_708(tmp_path, {"language": "shell", "test": "bash all.sh", "lock": False})
    cp = run_run_tests_paths_dropped_708(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert "--fast paths not passed" not in cp.stderr
    assert "paths_dropped" not in summary(tmp_path)

def test_dropped_note_swift_names_only_testing():
    spec = {"language": "swift", "origin": "~/.config/superlite/test-cmd.json"}
    assert run_tests.dropped_note(spec) == "--fast paths not passed, ~/.config/superlite/test-cmd.json has no {only_testing}"

def test_plain_fast_head_unchanged():
    assert run_tests.summary_line({"passed": 3, "failed": 1, "skipped": 0, "mode": "fast"}) == "tests (fast): 3 passed, 1 failed"

def test_docs_language_names_the_line():
    text = (ROOT / "docs" / "language.md").read_text(encoding="utf-8")
    assert "ignores the `--fast` paths" in text
    assert f"`{LINE_run_tests_paths_dropped_708}`" in text
    assert "holds {file}; the placeholder for --fast paths is {files}" in text


# ---- test_run_tests_placeholder_gate
# run_tests refuses a test-cmd.json {only_testing} placeholder in a project without Swift files (#373).
SCRIPTS_run_tests_placeholder_gate = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_placeholder_gate = "run_tests"

CFG_run_tests_placeholder_gate = {"language": "swift", "test": "xcodebuild test -scheme X", "test_file": "xcodebuild test -scheme X {only_testing}"}

TEXT = ("test-cmd.json uses {only_testing}, the Xcode (Swift) placeholder, but this python project has no Swift files: "
        "in .superlite/test-cmd.json write the python form {files} (e.g. \"test_file\": \"python -m pytest {files}\"), "
        "or delete that file so run_tests runs pytest itself")

def rt_run_tests_placeholder_gate(cwd, *args):
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_placeholder_gate, *args], cwd=cwd, capture_output=True, text=True, timeout=120)

def py_repo(tmp_path, git=True, marker="pyproject.toml", cfg=CFG_run_tests_placeholder_gate):
    if git:
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    if marker == "pyproject.toml":
        (tmp_path / marker).write_text('[project]\nname = "x"\n', encoding="utf-8")
        (tmp_path / "tests").mkdir()
        (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    else:
        (tmp_path / marker).write_text("module x\n", encoding="utf-8")
    if cfg is not None:
        (tmp_path / ".superlite").mkdir()
        (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    return tmp_path

def summary_error(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))["error"]

def test_python_project_refuses_only_testing_fast(tmp_path):
    py_repo(tmp_path)
    r = rt_run_tests_placeholder_gate(tmp_path, "--fast", "tests/test_a.py")
    assert r.returncode == 2
    assert "run_tests: test-cmd.json uses {only_testing}" in r.stderr and "python form {files}" in r.stderr
    assert summary_error(tmp_path) == TEXT
    assert not (tmp_path / ".superlite" / "incidents.jsonl").exists()

def test_python_project_refuses_only_testing_full(tmp_path):
    py_repo(tmp_path)
    r = rt_run_tests_placeholder_gate(tmp_path, "--full")
    assert r.returncode == 2
    assert summary_error(tmp_path) == TEXT

def test_background_parent_refuses__run_tests_placeholder_gate(tmp_path):
    py_repo(tmp_path)
    for args in (("--full", "--background"), ("--fast", "tests/test_a.py", "--background")):
        r = rt_run_tests_placeholder_gate(tmp_path, *args)
        assert r.returncode == 2, r.stderr
        assert "summary:" not in r.stdout
        assert "run_tests: test-cmd.json uses {only_testing}" in r.stderr
        assert not list((tmp_path / ".superlite").glob("test-summary-*.json"))

def test_mixed_repo_keeps_xcode_command(tmp_path):
    py_repo(tmp_path)
    (tmp_path / "App" / "App.xcodeproj").mkdir(parents=True)
    (tmp_path / "App" / "App.xcodeproj" / "project.pbxproj").write_text("x", encoding="utf-8")
    assert run_tests.has_swift(tmp_path) is True
    assert run_tests.placeholder_line(tmp_path, testcmd.resolve(str(tmp_path))) is None

def test_swift_source_alone_keeps_xcode_command(tmp_path):
    py_repo(tmp_path)
    (tmp_path / "Sources" / "A").mkdir(parents=True)
    (tmp_path / "Sources" / "A" / "a.swift").write_text("x", encoding="utf-8")
    assert run_tests.placeholder_line(tmp_path, testcmd.resolve(str(tmp_path))) is None

def test_go_project_names_go_form(tmp_path):
    py_repo(tmp_path, marker="go.mod")
    text = run_tests.placeholder_line(tmp_path, testcmd.resolve(str(tmp_path)))
    assert "this go project has no Swift files" in text
    assert '"test_file": "go test {files}"' in text

def test_markers_spec_untouched(tmp_path):
    py_repo(tmp_path, cfg=None)
    assert run_tests.placeholder_line(tmp_path, testcmd.resolve(str(tmp_path))) is None
    other = {"language": "swift", "test": "swift test", "test_file": "swift test --filter {names}"}
    py_repo_dir = tmp_path / ".superlite"
    py_repo_dir.mkdir()
    (py_repo_dir / "test-cmd.json").write_text(json.dumps(other), encoding="utf-8")
    assert run_tests.placeholder_line(tmp_path, testcmd.resolve(str(tmp_path))) is None

def test_not_a_git_repo_refuses_nothing(tmp_path):
    py_repo(tmp_path, git=False)
    assert run_tests.has_swift(tmp_path) is None
    assert run_tests.placeholder_line(tmp_path, testcmd.resolve(str(tmp_path))) is None


# ---- test_run_tests_plan_pass_b506
# B506 plan-pass fixes in run_tests: --wait on a publication destination, a bad pointer, exact path naming, the background parent's gates.
HERE_run_tests_plan_pass_b506 = TESTS_SCRIPTS

SCRIPTS_run_tests_plan_pass_b506 = HERE_run_tests_plan_pass_b506.parents[1] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_plan_pass_b506 = "run_tests"

PLAN_run_tests_plan_pass_b506 = "# Plan\n\n### T1 a\n**Owns:** x.py\n**Tests:** cmd={cmd}\n"

FAKE_MAXAPP_run_tests_plan_pass_b506 = '#!/bin/sh\nfor a in "$@"; do printf \'%s\\n\' "$a" >> "$MAXAPP_ARGS"; last=$a; done\nsh -c "$last"\n'

def run_run_tests_plan_pass_b506(tmp_path, *args, path=None, timeout=120):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), SUPERLITE_SHIP_TOOL="maxapp", PYTHONIOENCODING="utf-8", MAXAPP_ARGS=str(tmp_path / "maxapp.args"))
    if path:
        env["PATH"] = f"{path}{os.pathsep}{env['PATH']}"
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_plan_pass_b506, *map(str, args)], capture_output=True, cwd=tmp_path, env=env, timeout=timeout, text=True)

def test_wait_on_publication_destination(tmp_path):
    (tmp_path / "test_slow.py").write_text("import time\n\n\ndef test_a():\n    time.sleep(2)\n", encoding="utf-8")
    cp = run_run_tests_plan_pass_b506(tmp_path, "--fast", "test_slow.py", "--background")
    assert cp.returncode == 0, cp.stderr
    r = run_run_tests_plan_pass_b506(tmp_path, "--wait", ".superlite/test-summary.json")
    assert "no such summary" not in r.stderr, r.stderr
    assert r.returncode == 0, r.stderr + r.stdout

def test_bad_pointer_summary(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    for bad in ({"id": "x"}, {"id": "x", "summary": 3}):
        (sd / "test-summary.latest").write_text(json.dumps(bad), encoding="utf-8")
        r = run_run_tests_plan_pass_b506(tmp_path, "--wait", tmp_path / "nope.json", "--timeout", "5")
        assert r.returncode == 2 and "no such summary" in r.stderr, r.stderr
        assert "Traceback" not in r.stderr

def test_duplicate_basenames_listed(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "test-cmd.json").write_text(json.dumps({"language": "python", "test": "pytest"}), encoding="utf-8")
    (sd / "plan.md").write_text(PLAN_run_tests_plan_pass_b506.format(cmd="cd unit && sh a.sh"), encoding="utf-8")
    (tmp_path / "unit").mkdir()
    (tmp_path / "unit" / "a.sh").write_text("exit 0\n", encoding="utf-8")
    cp = run_run_tests_plan_pass_b506(tmp_path, "--fast", "unit/a.sh", "integration/a.sh", "--task", "T1", "--plan", ".superlite/plan.md", "--summary", ".superlite/s.json")
    assert "--fast paths not run: unit/a.sh, integration/a.sh " in cp.stderr, cp.stderr
    (sd / "plan.md").write_text(PLAN_run_tests_plan_pass_b506.format(cmd="sh tests/a.sh"), encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a.sh").write_text("exit 0\n", encoding="utf-8")
    cp = run_run_tests_plan_pass_b506(tmp_path, "--fast", "tests/a.sh", "--task", "T1", "--plan", ".superlite/plan.md", "--summary", ".superlite/s.json")
    assert "paths not run" not in cp.stderr, cp.stderr

def test_background_task_cmd_skips_parent_node_guard(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    cfg = {"language": "typescript", "test": "npx vitest run", "test_file": "maxapp remote --kind file 'vitest run {files}'"}
    (sd / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    (sd / "plan.md").write_text(PLAN_run_tests_plan_pass_b506.format(cmd="echo hi > ran.txt"), encoding="utf-8")
    (tmp_path / "package.json").write_text(json.dumps({"devDependencies": {"vitest": "1"}}), encoding="utf-8")
    d = tmp_path / "bin"
    d.mkdir()
    (d / "maxapp").write_text(FAKE_MAXAPP_run_tests_plan_pass_b506, encoding="utf-8")
    (d / "maxapp").chmod(0o755 | stat.S_IEXEC)
    cp = run_run_tests_plan_pass_b506(tmp_path, "--fast", "--task", "T1", "--plan", ".superlite/plan.md", "--background", path=d)
    assert cp.returncode == 0 and "node_modules missing" not in cp.stderr, cp.stderr
    wait = next(ln for ln in cp.stdout.splitlines() if ln.startswith("wait: "))[len("wait: "):]
    w = run_run_tests_plan_pass_b506(tmp_path, *wait.split()[1:] if wait.split()[0] == "run_tests" else wait.split()[2:], path=d)
    assert w.returncode == 0, w.stderr + w.stdout
    assert (tmp_path / "maxapp.args").read_text(encoding="utf-8").splitlines()[-1] == "echo hi > ran.txt"

def test_background_parent_prints_no_task_cmd_note(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    cfg = {"language": "typescript", "test": "npx vitest run", "test_file": "maxapp remote --kind file 'vitest run {files}'"}
    (sd / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    (sd / "plan.md").write_text(PLAN_run_tests_plan_pass_b506.format(cmd="echo hi > ran.txt"), encoding="utf-8")
    d = tmp_path / "bin"
    d.mkdir()
    (d / "maxapp").write_text(FAKE_MAXAPP_run_tests_plan_pass_b506, encoding="utf-8")
    (d / "maxapp").chmod(0o755 | stat.S_IEXEC)
    cp = run_run_tests_plan_pass_b506(tmp_path, "--fast", "--task", "T1", "--plan", ".superlite/plan.md", "--background", path=d)
    assert cp.returncode == 0, cp.stderr
    assert "runs through maxapp remote" not in cp.stderr, cp.stderr
    gone = run_run_tests_plan_pass_b506(tmp_path, "--fast", "x.py", "--task", "T1", "--plan", ".superlite/none.md", "--background", path=d)
    assert "no plan found" not in gone.stderr, gone.stderr


# ---- test_run_tests_platform_lang_1321
# #1321: a non-Swift test command gets no declared-platforms warning.
PKG_run_tests_platform_lang_1321 = 'let package = Package(name: "P", platforms: [.iOS(.v17), .macOS(.v14)], targets: [])\n'

def full_run(tmp_path, language, command):
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True)
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": language, "test": command}), encoding="utf-8")
    (proj / "Package.swift").write_text(PKG_run_tests_platform_lang_1321, encoding="utf-8")
    (proj / "run.sh").write_text("echo 'Executed 3 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds'\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=proj, check=True)
    env = {**{k: v for k, v in os.environ.items() if k not in ENV_DROP}, "SUPERLITE_HOME": str(tmp_path / "home"),
           "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0"}
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, "--full"], cwd=proj, env=env, capture_output=True, text=True, timeout=120)
    summ = json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    return cp, summ

def test_shell_language_no_platform_warning(tmp_path):
    cp, summ = full_run(tmp_path, "shell", "bash run.sh")
    assert "Package.swift declares" not in cp.stderr and "warning" not in summ, cp.stdout + cp.stderr

def test_swift_make_test_still_warns(tmp_path):
    cp, _ = full_run(tmp_path, "swift", "bash run.sh")
    assert "Package.swift declares" in cp.stderr, cp.stderr

def test_unknown_language_xcodebuild_still_warns(tmp_path):
    cp, _ = full_run(tmp_path, "unknown", "echo xcodebuild test -scheme X")
    assert "Package.swift declares" in cp.stderr, cp.stderr

@pytest.mark.parametrize("spec,command,dests,want", [
    ({"language": "shell"}, "bash run.sh", [], False),
    ({"language": "swift"}, "make test", [], True),
    ({"language": "unknown"}, "xcodebuild test -scheme X", [], True),
    ({"language": "shell"}, "maxapp test", [], True),
    ({"language": "shell"}, "bash run.sh", ["platform=macOS"], True),
])
def test_platform_warning_applies(spec, command, dests, want):
    assert run_tests.platform_warning_applies(spec, command, dests) is want

@pytest.mark.parametrize("language", ["", "unknown"])
def test_unnamed_language_make_test_still_warns(language):
    assert run_tests.platform_warning_applies({"language": language}, "make test", []) is True


# ---- test_run_tests_record
# run_tests --record: write a full-run summary for a result the agent ran outside run_tests.
SCRIPTS_run_tests_record = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

def rt_run_tests_record(cwd, *args):
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *args], cwd=cwd, capture_output=True, text=True, timeout=120)

def summary_run_tests_record(cwd, name="test-summary.json"):
    return json.loads((Path(cwd) / ".superlite" / name).read_text(encoding="utf-8"))

def record(tmp_path):
    return rt_run_tests_record(tmp_path, "--record", "--passed", "1333", "--command", "Scripts/test.sh")

def test_record_writes_full_summary(tmp_path):
    r = record(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    s = summary_run_tests_record(tmp_path)
    assert {k: s[k] for k in ("mode", "passed", "failed", "skipped", "recorded")} == {
        "mode": "recorded", "passed": 1333, "failed": 0, "skipped": 0, "recorded": "Scripts/test.sh"}
    assert "started" in s
    assert "- tests external passed=1333 failed=0 skipped=0 seconds=0 recorded" in (tmp_path / ".superlite" / "progress.md").read_text(encoding="utf-8")

def test_record_without_command_exits_2(tmp_path):
    r = rt_run_tests_record(tmp_path, "--record", "--passed", "3")
    assert r.returncode == 2 and "--command" in r.stderr
    r = rt_run_tests_record(tmp_path, "--record", "--command", "x.sh")
    assert r.returncode == 2 and "--passed" in r.stderr

def test_finish_labels_recorded(tmp_path):
    record(tmp_path)
    sl = tmp_path / ".superlite"
    cp = subprocess.run([sys.executable, str(ENTRY), "finish", "--ledger", str(sl / "progress.md"), "--log", str(sl / "incidents.jsonl")],
                        cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert "tests (external, recorded): 1333 passed" in cp.stdout, cp.stdout + cp.stderr

def test_record_shadows_older_background_summary(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    old = sl / "test-summary-old.json"
    old.write_text(json.dumps({"passed": 0, "failed": 1, "skipped": 0, "mode": "full"}), encoding="utf-8")
    (sl / "test-summary.latest").write_text(json.dumps({"id": "old", "summary": str(old), "mode": "full"}), encoding="utf-8")
    assert pt_review_run_tests_suite_time_1509.newest_summary_path(sl / "test-summary.json") == old
    assert record(tmp_path).returncode == 0
    assert pt_review_run_tests_suite_time_1509.newest_summary_path(sl / "test-summary.json") == sl / "test-summary.json"

def test_record_negative_passed_exits_2(tmp_path):
    r = rt_run_tests_record(tmp_path, "--record", "--passed", "-1", "--command", "x.sh")
    assert r.returncode == 2 and "--passed" in r.stderr
    assert not (tmp_path / ".superlite" / "test-summary.json").exists()

def test_record_with_failures_and_seconds(tmp_path):
    r = rt_run_tests_record(tmp_path, "--record", "--passed", "10", "--failed", "2", "--skipped", "1", "--seconds", "4.5", "--command", "x.sh")
    assert r.returncode == 0, r.stdout + r.stderr
    s = summary_run_tests_record(tmp_path)
    assert (s["passed"], s["failed"], s["skipped"], s["seconds"]) == (10, 2, 1, 4.5)
    assert "- tests external passed=10 failed=2 skipped=1 seconds=4.5 recorded" in (tmp_path / ".superlite" / "progress.md").read_text(encoding="utf-8")
    sl = tmp_path / ".superlite"
    cp = subprocess.run([sys.executable, str(ENTRY), "finish", "--ledger", str(sl / "progress.md"), "--log", str(sl / "incidents.jsonl")],
                        cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert "2 failed" in cp.stdout, cp.stdout + cp.stderr

def test_record_negative_failed_exits_2(tmp_path):
    for flag in ("--failed", "--skipped", "--seconds"):
        r = rt_run_tests_record(tmp_path, "--record", "--passed", "3", flag, "-1", "--command", "x.sh")
        assert r.returncode == 2 and flag in r.stderr, flag


# ---- test_run_tests_record_1176
# run_tests --task Tn --record re-records snapshot references in the task's tree and brings them back (GitHub #1176).
def mode(tmp_path, text):
    (tmp_path / ".superlite" / "mode").write_text(text, encoding="utf-8")

def test_record_copies_new_and_changed_references(tmp_path):
    plan = setup_run_tests_record_1176(tmp_path)
    cp = rec(tmp_path, plan, "--fast", FAST)
    assert cp.returncode == 0, cp.both
    assert ref(tmp_path, "testCard.1.png").read_text() == "v2"
    assert ref(tmp_path, "testNew.1.png").read_text() == "new"
    assert not ref(tmp_path, "testOld.1.png").exists()
    data = summary_run_tests_env_args_598(tmp_path)
    assert data["mode"] == "record"
    assert data["references"] == {"copied": [f"{SNAP}/testCard.1.png", f"{SNAP}/testNew.1.png"],
                                  "removed": [f"{SNAP}/testOld.1.png"], "not_copied": []}
    assert "run_tests: record: copied 2, removed 1, not copied 0" in cp.err

def test_record_without_fast_drops_nothing(tmp_path):
    plan = setup_run_tests_record_1176(tmp_path)
    cp = rec(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    assert ref(tmp_path, "testOld.1.png").read_text() == "old"

def test_record_run_counting_no_test_keeps_old_references(tmp_path):
    plan = setup_run_tests_record_1176(tmp_path)
    mode(tmp_path, "crash")
    cp = rec(tmp_path, plan, "--fast", FAST)
    assert cp.returncode == 1, cp.both
    assert ref(tmp_path, "testOld.1.png").read_text() == "old"

def test_record_recorded_nothing_exits_1(tmp_path):
    plan = setup_run_tests_record_1176(tmp_path)
    mode(tmp_path, "none")
    cp = rec(tmp_path, plan, "--fast", FAST)
    assert cp.returncode == 1, cp.both
    assert summary_run_tests_env_args_598(tmp_path)["error"] == "record run recorded nothing under T1's Owns"

def test_record_writes_no_incident(tmp_path):
    plan = setup_run_tests_record_1176(tmp_path)
    mode(tmp_path, "crash")
    rec(tmp_path, plan, "--fast", FAST)
    mode(tmp_path, "none")
    rec(tmp_path, plan, "--fast", FAST)
    log = tmp_path / ".superlite" / "incidents.jsonl"
    assert not log.exists() or log.read_text(encoding="utf-8").strip() == ""

def test_record_with_passed_and_task_is_usage_error(tmp_path):
    plan = setup_run_tests_record_1176(tmp_path)
    cp = rec(tmp_path, plan, "--passed", "1", "--command", "x")
    assert cp.returncode == 2, cp.both
    assert "without --task" in cp.err

def test_record_without_task_names_task(tmp_path):
    setup_run_tests_record_1176(tmp_path)
    cp = run_run_tests_plan_fallback(RUN_TESTS_run_tests_record_1176, "--record", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    assert "--task Tn" in cp.err

def test_record_env_default_and_override(tmp_path):
    plan = setup_run_tests_record_1176(tmp_path)
    rec(tmp_path, plan, "--fast", FAST)
    assert (tmp_path / ".superlite" / "env.txt").read_text() == "all,all"
    rec(tmp_path, plan, "--fast", FAST, "--env", "SNAPSHOT_TESTING_RECORD=missing")
    assert (tmp_path / ".superlite" / "env.txt").read_text() == "missing,missing"

def test_record_needs_isolated_stack(tmp_path):
    plan = setup_run_tests_record_1176(tmp_path, isolate=False)
    cp = rec(tmp_path, plan, "--fast", FAST)
    assert cp.returncode == 2, cp.both
    assert "--env SNAPSHOT_TESTING_RECORD=all" in cp.err

def test_record_full_writes_no_full_summary(tmp_path):
    plan = setup_run_tests_record_1176(tmp_path)
    cp = rec(tmp_path, plan, "--full")
    assert cp.returncode == 0, cp.both
    assert not (tmp_path / ".superlite" / "test-summary-full.json").exists()
    assert summary_run_tests_env_args_598(tmp_path)["mode"] == "record"

def test_record_background_wait_is_green(tmp_path):
    plan = setup_run_tests_record_1176(tmp_path)
    cp = rec(tmp_path, plan, "--fast", FAST, "--background")
    assert cp.returncode == 0, cp.both
    wait = re.search(r"^wait: .*--wait (\S+)$", cp.out, re.M)
    assert wait, cp.both
    w = run_run_tests_plan_fallback(RUN_TESTS_run_tests_record_1176, "--wait", wait.group(1), cwd=tmp_path)
    assert w.returncode == 0, w.both
    assert "run_tests: record: copied 2, removed 1, not copied 0" in w.err

def test_tools_md_rows():
    rows = (ROOT_run_tests_record_1176 / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
    i = next(n for n, r in enumerate(rows) if r.startswith("| `run_tests` --fast filter and uv env"))
    first, second = rows[i + 1], rows[i + 2]
    assert first.startswith("| `run_tests --task Tn --record` (#1176) |")
    for word in ("--record", "__Snapshots__", "TEST_RUNNER_SNAPSHOT_TESTING_RECORD", "isolate"):
        assert word in first
    assert second.startswith("| `run_tests` task trees and running siblings (#1179) |")
    assert "fleet report" in second and "started" in second


# ---- test_run_tests_record_args_1307
# #1307: `--record --task Tn` takes `-- ARGS`; a record run keeps the references of a folder it never rewrote.
SCRIPT_run_tests_record_args_1307 = f'''
import os, pathlib, sys
here = pathlib.Path(__file__).parent
(here / "argv.txt").write_text(" ".join(sys.argv[1:]))
if os.environ.get("SNAPSHOT_TESTING_RECORD") == "all":
    d = pathlib.Path("{SNAP}") / "iOS"
    d.mkdir(parents=True, exist_ok=True)
    (d / "new.png").write_text("new")
print({OUT!r})
'''

def setup_run_tests_record_args_1307(tmp_path):
    (tmp_path / FAST).parent.mkdir(parents=True)
    (tmp_path / FAST).write_text("// test", encoding="utf-8")
    for rel in ("iOS/old.png", "macOS/m.png"):
        f = tmp_path / SNAP / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("v1", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = make_plan_run_tests_plan_fallback(tmp_path / "docs" / "plans", [{"id": "T1", "owns": "Tests/AppTests/"}], name="p.md")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "rec.py").write_text(SCRIPT_run_tests_record_args_1307, encoding="utf-8")
    cmd = f"{sys.executable} {sl / 'rec.py'}"
    (sl / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd, "isolate": True}), encoding="utf-8")
    git_run_tests_record_1176(tmp_path, "init", "-q")
    git_run_tests_record_1176(tmp_path, "add", "-A")
    git_run_tests_record_1176(tmp_path, "commit", "-q", "-m", "init")
    return plan

def rec_run_tests_record_args_1307(tmp_path, plan, *args):
    return run_run_tests_plan_fallback(RUN_TESTS_run_tests_record_1176, "--task", "T1", "--plan", plan, "--record", "--fast", FAST, *args, cwd=tmp_path)

def test_record_task_accepts_passthrough(tmp_path):
    plan = setup_run_tests_record_args_1307(tmp_path)
    cp = rec_run_tests_record_args_1307(tmp_path, plan, "--", "--ios-only")
    assert cp.returncode == 0, cp.both
    assert "--ios-only" in (tmp_path / ".superlite" / "argv.txt").read_text()

def test_record_external_refuses_passthrough(tmp_path):
    cp = run_run_tests_plan_fallback(RUN_TESTS_run_tests_record_1176, "--record", "--passed", "1", "--command", "x", "--", "-x", cwd=tmp_path)
    assert cp.returncode == 2
    assert "pass-through args (after --) need a test run" in cp.both

def test_record_background_forwards_passthrough(tmp_path):
    plan = setup_run_tests_record_args_1307(tmp_path)
    cp = rec_run_tests_record_args_1307(tmp_path, plan, "--background", "--", "--ios-only")
    assert cp.returncode == 0, cp.both
    wait = [ln for ln in cp.both.splitlines() if ln.startswith("wait:")]
    assert wait, cp.both
    done = run_run_tests_plan_fallback(RUN_TESTS_run_tests_record_1176, "--wait", wait[0].split("--wait", 1)[1].split()[0], cwd=tmp_path)
    assert "--ios-only" in (tmp_path / ".superlite" / "argv.txt").read_text(), done.both

def test_record_next_line_keeps_passthrough(tmp_path):
    plan = setup_run_tests_record_args_1307(tmp_path)
    cp = rec_run_tests_record_args_1307(tmp_path, plan, "--", "--ios-only")
    nxt = [ln for ln in cp.both.splitlines() if ln.startswith("next:")]
    assert nxt and nxt[0].endswith("-- --ios-only"), cp.both

def test_record_keeps_unwritten_folder(tmp_path):
    plan = setup_run_tests_record_args_1307(tmp_path)
    cp = rec_run_tests_record_args_1307(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    assert (tmp_path / SNAP / "macOS" / "m.png").read_text() == "v1"
    assert not (tmp_path / SNAP / "iOS" / "old.png").exists()
    assert (tmp_path / SNAP / "iOS" / "new.png").read_text() == "new"
    assert "kept 1" in cp.both, cp.both

def test_record_drops_stale_in_written_folder(tmp_path):
    plan = setup_run_tests_record_args_1307(tmp_path)
    cp = rec_run_tests_record_args_1307(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    assert not (tmp_path / SNAP / "iOS" / "old.png").exists()

def test_record_absolute_fast_path_under_root(tmp_path):
    plan = setup_run_tests_record_args_1307(tmp_path)
    cp = run_run_tests_plan_fallback(RUN_TESTS_run_tests_record_1176, "--task", "T1", "--plan", plan, "--record", "--fast", str(tmp_path / FAST), cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert "Traceback" not in cp.both
    assert (tmp_path / SNAP / "iOS" / "new.png").read_text() == "new"
    assert not (tmp_path / SNAP / "iOS" / "old.png").exists()

def test_record_keeps_uncommitted_references_when_overlay_not_staged(tmp_path):
    plan = setup_run_tests_record_args_1307(tmp_path)
    changed = tmp_path / SNAP / "macOS" / "m.png"
    fresh = changed.with_name("fresh.png")
    changed.write_text("uncommitted change", encoding="utf-8")
    fresh.write_text("uncommitted new", encoding="utf-8")
    # a required clean filter that fails its first call in a task tree: the overlay's `git add` fails, the run goes on
    flag = (tmp_path / ".superlite" / "filter-failed").as_posix()
    git_run_tests_record_1176(tmp_path, "config", "filter.once.clean", f'case "$PWD" in */trees/*) [ -e "{flag}" ] || {{ : > "{flag}"; exit 1; }};; esac; cat')
    git_run_tests_record_1176(tmp_path, "config", "filter.once.smudge", "cat")
    git_run_tests_record_1176(tmp_path, "config", "filter.once.required", "true")
    (tmp_path / ".git" / "info" / "attributes").write_text("*.png filter=once\n", encoding="utf-8")
    cp = rec_run_tests_record_args_1307(tmp_path, plan)
    assert "tree index not updated" in cp.both, cp.both
    assert cp.returncode == 0 and "Traceback" not in cp.both, cp.both
    assert changed.read_text() == "uncommitted change" and fresh.read_text() == "uncommitted new"
    assert "not copied 0" in cp.both, cp.both

def test_record_kept_line_names_folder(tmp_path):
    plan = setup_run_tests_record_args_1307(tmp_path)
    cp = rec_run_tests_record_args_1307(tmp_path, plan)
    assert "wrote nothing into" in cp.both and "macOS" in cp.both, cp.both


# ---- test_run_tests_remote_1602
# #1602: `run_tests --remote CMD` runs a command, parses its output and records it as a recorded run.
HERE_run_tests_remote_1602 = TESTS_SCRIPTS

SCRIPTS_run_tests_remote_1602 = HERE_run_tests_remote_1602.parents[1] / "skills" / "subagent-driven-development" / "scripts"

GREEN_run_tests_remote_1602 = "printf '=== 3 passed, 1 skipped in 0.50s ===\\n'"

RED_run_tests_remote_1602 = "printf '=== 1 failed, 2 passed in 0.40s ===\\n'; exit 1"

def finish_mod():
    spec = importlib.util.spec_from_file_location("finish_for_1602", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "finish.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

@pytest.fixture
def proj_run_tests_remote_1602(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "python", "test": "pytest -q", "setup": "touch setup.ran"}), encoding="utf-8")
    return tmp_path

def run_run_tests_remote_1602(proj, *args, timeout=120):
    env = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_SL", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *map(str, args)],
                          capture_output=True, text=True, cwd=proj, env=env, encoding="utf-8", timeout=timeout)

def summary_run_tests_remote_1602(proj):
    return json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))

def ledger_run_tests_remote_1602(proj):
    p = proj / ".superlite" / "progress.md"
    return p.read_text(encoding="utf-8") if p.exists() else ""

def _tests_lines(proj_run_tests_remote_1602):
    return [ln for ln in ledger_run_tests_remote_1602(proj_run_tests_remote_1602).splitlines() if ln.startswith("- tests")]

def incidents_run_tests_remote_1602(proj):
    p = proj / ".superlite" / "incidents.jsonl"
    return p.read_bytes() if p.exists() else b""

def test_remote_records_green(proj_run_tests_remote_1602):
    r = run_run_tests_remote_1602(proj_run_tests_remote_1602, "--remote", GREEN_run_tests_remote_1602)
    assert r.returncode == 0, r.stderr
    s = summary_run_tests_remote_1602(proj_run_tests_remote_1602)
    assert (s["passed"], s["failed"], s["skipped"]) == (3, 0, 1)
    assert s["scope"] == "remote" and s["recorded"] == GREEN_run_tests_remote_1602
    assert re.match(r"^- tests remote passed=3 failed=0 skipped=1 seconds=[\d.]+ recorded$", _tests_lines(proj_run_tests_remote_1602)[-1])
    res, _, _ = finish_mod().test_result(proj_run_tests_remote_1602 / ".superlite" / "progress.md")
    assert res["mode"] == "remote" and res["recorded"] is True
    assert not (proj_run_tests_remote_1602 / "setup.ran").exists()
    assert r.stdout.strip().splitlines()[-1].startswith("3 0 1 ")

def test_remote_red(proj_run_tests_remote_1602):
    r = run_run_tests_remote_1602(proj_run_tests_remote_1602, "--remote", RED_run_tests_remote_1602)
    assert r.returncode == 1
    s = summary_run_tests_remote_1602(proj_run_tests_remote_1602)
    assert s["failed"] == 1 and s["passed"] == 2
    assert re.match(r"^- tests remote passed=2 failed=1 skipped=0 seconds=[\d.]+ recorded$", _tests_lines(proj_run_tests_remote_1602)[-1])

def test_remote_no_count_stops(proj_run_tests_remote_1602):
    r = run_run_tests_remote_1602(proj_run_tests_remote_1602, "--remote", "echo hello")
    assert r.returncode == 1
    assert summary_run_tests_remote_1602(proj_run_tests_remote_1602)["error"].startswith("no tests ran:")
    assert _tests_lines(proj_run_tests_remote_1602) == []

def test_remote_scope(proj_run_tests_remote_1602):
    r = run_run_tests_remote_1602(proj_run_tests_remote_1602, "--remote", GREEN_run_tests_remote_1602, "--scope", "full")
    assert r.returncode == 2
    assert "--scope must be one word other than full or fast" in r.stderr
    r = run_run_tests_remote_1602(proj_run_tests_remote_1602, "--remote", GREEN_run_tests_remote_1602, "--scope", "ci")
    assert r.returncode == 0
    assert _tests_lines(proj_run_tests_remote_1602)[-1].startswith("- tests ci passed=3")

@pytest.mark.parametrize("extra", [["--task", "T1"], ["--fast", "a.py"], ["--full"], ["--record"]])
def test_remote_refuses_other_modes(proj_run_tests_remote_1602, extra):
    r = run_run_tests_remote_1602(proj_run_tests_remote_1602, "--remote", GREEN_run_tests_remote_1602, *extra)
    assert r.returncode == 2, r.stderr
    assert _tests_lines(proj_run_tests_remote_1602) == []

def test_remote_opens_no_incident(proj_run_tests_remote_1602):
    run_run_tests_remote_1602(proj_run_tests_remote_1602, "--remote", RED_run_tests_remote_1602)
    assert incidents_run_tests_remote_1602(proj_run_tests_remote_1602) == b""

def test_remote_background_then_wait(proj_run_tests_remote_1602):
    r = run_run_tests_remote_1602(proj_run_tests_remote_1602, "--remote", GREEN_run_tests_remote_1602, "--background")
    assert r.returncode == 0, r.stderr
    path = re.search(r"^summary: (.+)$", r.stdout, re.M).group(1)
    w = run_run_tests_remote_1602(proj_run_tests_remote_1602, "--wait", path)
    assert w.returncode == 0, w.stderr + w.stdout
    assert "3 passed" in w.stdout + w.stderr

def test_remote_takes_env(proj_run_tests_remote_1602):
    r = run_run_tests_remote_1602(proj_run_tests_remote_1602, "--remote", "sh -c 'printf \"=== $N passed in 0.1s ===\\n\"'", "--env", "N=4")
    assert r.returncode == 0, r.stderr
    assert summary_run_tests_remote_1602(proj_run_tests_remote_1602)["passed"] == 4

def test_remote_red_exit_without_count_records_nothing(proj_run_tests_remote_1602):
    r = run_run_tests_remote_1602(proj_run_tests_remote_1602, "--remote", "echo 'ssh: connect to host x port 22: Connection refused'; exit 255")
    assert r.returncode == 1
    s = summary_run_tests_remote_1602(proj_run_tests_remote_1602)
    assert s["error"].startswith("no tests ran:")
    assert s["failed"] == 0
    assert _tests_lines(proj_run_tests_remote_1602) == []

def test_remote_every_exit_keeps_incidents(proj_run_tests_remote_1602):
    inc = proj_run_tests_remote_1602 / ".superlite" / "incidents.jsonl"
    inc.write_text(json.dumps({"id": "I1", "file": "a.py", "line": 1, "context": "x", "kind": "test-failure", "status": "open"}) + "\n", encoding="utf-8")
    before = inc.read_bytes()
    for cmd, extra in ((GREEN_run_tests_remote_1602, []), (RED_run_tests_remote_1602, []), ("echo hello", []), ("no-such-cmd-1602", []), ("sleep 5", ["--limit", "1"])):
        run_run_tests_remote_1602(proj_run_tests_remote_1602, "--remote", cmd, *extra)
        assert inc.read_bytes() == before, cmd
    assert not list((proj_run_tests_remote_1602 / ".superlite").glob("no-result-*.log"))

def test_remote_background_summary_has_scope(proj_run_tests_remote_1602):
    r = run_run_tests_remote_1602(proj_run_tests_remote_1602, "--remote", GREEN_run_tests_remote_1602, "--background")
    path = re.search(r"^summary: (.+)$", r.stdout, re.M).group(1)
    w = run_run_tests_remote_1602(proj_run_tests_remote_1602, "--wait", path)
    assert w.returncode == 0, w.stderr
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    assert data["scope"] == "remote" and data["recorded"] == GREEN_run_tests_remote_1602


# ---- test_run_tests_remote_638
# #638: run_tests -m with a remote test command, the behind-main hint on a red remote full run, the job-slot line.
GIT_ENV_run_tests_remote_638 = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

PYTEST_run_tests_remote_638 = f"{PY} -m pytest {{files}} -q -p no:cacheprovider"

SLOW = "import pytest\n\n\n@pytest.mark.slow\ndef test_slow():\n    assert True\n\n\ndef test_plain():\n    assert True\n"

def env_run_tests_remote_638():
    return {**{k: v for k, v in os.environ.items() if k not in ENV_DROP}, **GIT_ENV_run_tests_remote_638}

def git_run_tests_remote_638(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, env=env_run_tests_remote_638(), check=True, capture_output=True, text=True).stdout

def rt_run_tests_remote_638(proj, *args):
    return subprocess.run([PY, str(ENTRY), RUN_TESTS, *args], cwd=proj, env=env_run_tests_remote_638(), capture_output=True, text=True)

def config_run_tests_remote_638(proj, **kw):
    (proj / ".superlite").mkdir(exist_ok=True)
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(kw), encoding="utf-8")

def summary_run_tests_remote_638(proj):
    return json.loads((proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))

def marker_project_run_tests_remote_638(tmp_path, test_file=True, language="python"):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_m.py").write_text(SLOW, encoding="utf-8")
    cfg = {"language": language, "test": "sh -c 'echo remote; exit 1'"}
    if test_file:
        cfg["test_file"] = PYTEST_run_tests_remote_638
    config_run_tests_remote_638(tmp_path, **cfg)
    return tmp_path

def test_marker_uses_test_file_without_paths(tmp_path):
    proj = marker_project_run_tests_remote_638(tmp_path)
    cp = rt_run_tests_remote_638(proj, "-m", "slow")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert summary_run_tests_remote_638(proj)["passed"] == 1
    assert "-m runs" in cp.stderr

def test_marker_falls_back_to_local_runner(tmp_path):
    proj = marker_project_run_tests_remote_638(tmp_path, test_file=False)
    cp = rt_run_tests_remote_638(proj, "-m", "slow")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "the local pytest runner" in cp.stderr

def test_marker_non_python_stays_refused(tmp_path):
    proj = marker_project_run_tests_remote_638(tmp_path, test_file=False, language="go")
    cp = rt_run_tests_remote_638(proj, "-m", "slow")
    assert cp.returncode == 2, cp.stdout + cp.stderr
    assert "is not pytest" in cp.stderr

RED_run_tests_remote_638 = ("import sys\nprint('FAILED tests/x.py::t - assert 0')\nprint('1 failed, 2 passed in 0.1s')\n"
       "print('job.sh: waiting for a free job slot', file=sys.stderr)\nsys.exit(1)\n")

GREEN_run_tests_remote_638 = "print('3 passed in 0.1s')\n"

def behind_project(tmp_path, script, lock=False, behind=1):
    main = tmp_path / "main"
    main.mkdir()
    git_run_tests_remote_638(main, "init", "-q", "-b", "main")
    (main / "a.txt").write_text("a", encoding="utf-8")
    git_run_tests_remote_638(main, "add", "-A")
    git_run_tests_remote_638(main, "commit", "-q", "-m", "init")
    wt = tmp_path / "wt"
    git_run_tests_remote_638(main, "worktree", "add", "-q", "-b", "feat", str(wt))
    for i in range(behind):
        (main / f"b{i}.txt").write_text("b", encoding="utf-8")
        git_run_tests_remote_638(main, "add", "-A")
        git_run_tests_remote_638(main, "commit", "-q", "-m", f"more {i}")
    (wt / "cmd.py").write_text(script, encoding="utf-8")
    cfg = {"language": "python", "test": f"{PY} cmd.py"}
    if lock is False:
        cfg["lock"] = False
    config_run_tests_remote_638(wt, **cfg)
    return wt

def test_red_remote_full_run_behind_main_warns(tmp_path):
    wt = behind_project(tmp_path, RED_run_tests_remote_638)
    cp = rt_run_tests_remote_638(wt, "--full")
    assert cp.returncode == 1, cp.stdout + cp.stderr
    warning = summary_run_tests_remote_638(wt)["warning"]
    assert "lacks 1 commit" in warning and "git merge main" in warning
    assert "git merge main" in cp.stderr

def test_green_or_locked_run_no_hint(tmp_path):
    wt = behind_project(tmp_path, GREEN_run_tests_remote_638)
    assert rt_run_tests_remote_638(wt, "--full").returncode == 0
    assert "warning" not in summary_run_tests_remote_638(wt)
    (tmp_path / "x").mkdir()
    locked = behind_project(tmp_path / "x", RED_run_tests_remote_638, lock=True)
    rt_run_tests_remote_638(locked, "--full")
    assert "warning" not in summary_run_tests_remote_638(locked)

def test_job_slot_line_not_in_failure_text(tmp_path):
    wt = behind_project(tmp_path, RED_run_tests_remote_638)
    rt_run_tests_remote_638(wt, "--full")
    assert not any("job.sh" in f for f in summary_run_tests_remote_638(wt)["failures"])
    log = (wt / ".superlite" / "test-output.log").read_text(encoding="utf-8")
    assert "job.sh" not in log

def test_behind_main_none_outside_linked_worktree(tmp_path, monkeypatch):
    from superlite.workflow import run_tests as mod
    main = tmp_path / "m"
    main.mkdir()
    git_run_tests_remote_638(main, "init", "-q", "-b", "main")
    monkeypatch.chdir(main)
    assert mod.behind_main() is None
    monkeypatch.chdir(tmp_path)
    assert mod.behind_main() is None

def test_behind_main_counts(tmp_path, monkeypatch):
    from superlite.workflow import run_tests as mod
    wt = behind_project(tmp_path, GREEN_run_tests_remote_638, behind=2)
    monkeypatch.chdir(wt)
    assert mod.behind_main() == (2, "main")


# ---- test_run_tests_remote_args_1413
# #1413: run_tests -- ARGS reach a `maxapp remote` command inside its one quoted word; a command it cannot rewrite exits 2.
SCRIPTS_run_tests_remote_args_1413 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

TWO = "def test_plain():\n    pass\n\n\ndef test_other():\n    pass\n"

PY_run_tests_remote_args_1413 = f"{sys.executable} -m pytest tests -q -p no:cacheprovider"

def test_remote_args_go_inside_the_quoted_word():
    assert run_tests.remote_args("maxapp remote --timeout 40 'uv run pytest tests -q'", ["-k", "name"]) == \
        ("maxapp remote --timeout 40 'uv run pytest tests -q -k name'", "")

def test_remote_args_leave_local_commands():
    assert run_tests.remote_args("uv run pytest tests", ["-k", "x"]) == ("uv run pytest tests -k x", "")

def test_remote_args_refuse_no_command_word():
    assert run_tests.remote_args("maxapp remote --timeout 40", ["-k", "x"]) == (
        "maxapp remote --timeout 40",
        "-- -k x cannot reach the maxapp remote command: it has no command word, so maxapp runs the .maxapp ci command; "
        "give test-cmd.json the form maxapp remote [options] '<command>' so run_tests puts them inside it (#1413)")

def test_remote_args_quote_values():
    new, why = run_tests.remote_args("maxapp remote 'pytest tests -q'", ["-k", "a and b"])
    assert why == "" and shlex.split(new)[-1] == "pytest tests -q -k 'a and b'"

def test_remote_args_before_an_inner_pipe():
    new, why = run_tests.remote_args("maxapp remote 'pytest tests -q | tee out.log'", ["-x"])
    assert why == "" and shlex.split(new) == ["maxapp", "remote", "pytest tests -q -x | tee out.log"]

def test_remote_args_keep_double_quoted_text():
    new, why = run_tests.remote_args('maxapp remote "pytest $DIR -q"', ["-x"])
    assert why == "" and new.startswith('maxapp remote "pytest $DIR -q"')
    assert shlex.split(new)[-1] == "pytest $DIR -q -x"

def test_remote_args_refuse_several_words():
    new, why = run_tests.remote_args("maxapp remote --timeout 40 pytest tests", ["-x"])
    assert new == "maxapp remote --timeout 40 pytest tests"
    assert "its command is 2 words, not one quoted word" in why

def repo_for(tmp_path, test):
    repo, log = make_repo_run_tests_env_remote_1405(tmp_path, test)
    (repo / "tests" / "test_k.py").write_text(TWO, encoding="utf-8")
    return repo, log

def test_passthrough_reaches_one_remote_word(tmp_path):
    repo, log = repo_for(tmp_path, f"maxapp remote --timeout 40 '{PY_run_tests_remote_args_1413}'")
    r = rt_run_tests_env_remote_1405(repo, log, "--full", "--", "-k", "plain")
    assert r.returncode == 0, r.stdout + r.stderr
    assert summary_run_tests_env_remote_1405(repo)["passed"] == 1
    got = words(log)
    assert got[-1].endswith(" -k plain") and "-k" not in got

def test_env_and_passthrough_share_the_word(tmp_path):
    repo, log = repo_for(tmp_path, f"maxapp remote --timeout 40 '{PY_run_tests_remote_args_1413}'")
    r = rt_run_tests_env_remote_1405(repo, log, "--full", "--env", "K=1", "--", "-k", "plain")
    assert r.returncode == 0, r.stdout + r.stderr
    last = words(log)[-1]
    assert last.startswith("K=1 ") and last.endswith(" -k plain")

def test_unknown_wrapper_shape_exits_2_and_runs_nothing(tmp_path):
    repo, log = repo_for(tmp_path, "maxapp remote --timeout 40")
    r = rt_run_tests_env_remote_1405(repo, log, "--full", "--", "-k", "plain")
    assert r.returncode == 2, r.stdout + r.stderr
    assert not log.exists()
    assert "cannot reach the maxapp remote command" in summary_run_tests_env_remote_1405(repo)["error"]

@pytest.mark.parametrize("command, local", [
    ("""maxapp remote 'cd app && '"pytest $DIR\"""", '"pytest $DIR"'),
    ("maxapp remote $TESTCMD", "$TESTCMD"),
])
def test_remote_args_keep_a_mixed_or_bare_word_expandable(command, local):
    new, why = run_tests.remote_args(command, ["-x"])
    assert why == "" and new.startswith(command) and local in new
    assert shlex.split(new)[-1] == shlex.split(command)[-1] + " -x"

def test_remote_args_reach_every_xcodebuild_segment():
    word = "xcodebuild test -scheme A && xcodebuild test -scheme B"
    new, why = run_tests.remote_args(f"maxapp remote '{word}'", ["-quiet"])
    assert why == "" and shlex.split(new) == ["maxapp", "remote", "xcodebuild test -scheme A -quiet && xcodebuild test -scheme B -quiet"]


# ---- test_run_tests_remote_full_1362
# #1362: a remote write worker's full run under test-cmd.json "lock": false is refused; the lead runs the full suite.
RUN_TESTS_run_tests_remote_full_1362 = "run_tests"

REMOTE = {"SUPERLITE_REMOTE_SNAPSHOT": "refs/superlite/x"}

CFG_run_tests_remote_full_1362 = {"language": "shell", "test": "sh all.sh", "test_file": "sh run.sh {files}", "lock": False}

def run_run_tests_remote_full_1362(tmp_path, *args, extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), PYTHONIOENCODING="utf-8", **(extra or {}))
    sl = tmp_path / ".superlite"
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_remote_full_1362, "--log", str(sl / "incidents.jsonl"), "--ledger", str(sl / "ledger.md"),
                         "--summary", str(sl / "test-summary.json"), *args],
                        capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)
    cp.both = cp.stdout + cp.stderr
    return cp

def project_run_tests_remote_full_1362(tmp_path, cfg=CFG_run_tests_remote_full_1362):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    (tmp_path / "all.sh").write_text('echo ran > all.ran\necho "3 passed"\n', encoding="utf-8")
    (tmp_path / "run.sh").write_text('echo "$# passed"\n', encoding="utf-8")
    (tmp_path / "t1.sh").write_text("exit 0\n", encoding="utf-8")

def test_helper_cases():
    refusal, msg = run_tests.remote_full_refusal, run_tests.REMOTE_FULL
    off = {"lock": False}
    assert refusal(off, "full", False, None, env=REMOTE) == msg
    assert refusal(off, "fast", True, None, env=REMOTE) == msg
    assert refusal(off, "fast", False, None, env=REMOTE) == ""
    assert refusal(off, "full", False, {"command": "x"}, env=REMOTE) == ""
    assert refusal({"lock": True}, "full", False, None, env=REMOTE) == ""
    assert refusal({}, "full", False, None, env=REMOTE) == ""
    assert refusal(off, "full", False, None, env={}) == ""
    assert refusal(off, "full", False, None, env={"SUPERLITE_REMOTE_SNAPSHOT": ""}) == ""

@pytest.mark.parametrize("args", [["--full"], []], ids=["--full", "no flag"])
def test_remote_full_refused(tmp_path, args):
    project_run_tests_remote_full_1362(tmp_path)
    cp = run_run_tests_remote_full_1362(tmp_path, *args, extra=REMOTE)
    assert cp.returncode == 2, cp.both
    assert "run_tests: " + run_tests.REMOTE_FULL in cp.stderr
    assert not (tmp_path / "all.ran").exists()
    assert summary(tmp_path)["error"] == run_tests.REMOTE_FULL
    assert not (tmp_path / ".superlite" / "incidents.jsonl").exists()

def test_remote_fast_runs(tmp_path):
    project_run_tests_remote_full_1362(tmp_path)
    cp = run_run_tests_remote_full_1362(tmp_path, "--fast", "t1.sh", extra=REMOTE)
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["passed"] == 1
    assert run_tests.REMOTE_FULL not in cp.both

def test_local_full_runs(tmp_path):
    project_run_tests_remote_full_1362(tmp_path)
    cp = run_run_tests_remote_full_1362(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert (tmp_path / "all.ran").exists()

def test_remote_lock_true_full_runs(tmp_path):
    project_run_tests_remote_full_1362(tmp_path, {k: v for k, v in CFG_run_tests_remote_full_1362.items() if k != "lock"})
    cp = run_run_tests_remote_full_1362(tmp_path, "--full", extra=REMOTE)
    assert cp.returncode == 0, cp.both
    assert (tmp_path / "all.ran").exists()


# ---- test_run_tests_resolve
# run_tests --task Tn: a green run resolves the task's open test-failure incidents (#180); a run without results logs no-result (#140).
SCRIPTS_run_tests_resolve = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_resolve = "run_tests"

RED_run_tests_resolve = "def test_x():\n    assert 1 == 2\n\n\ndef test_y():\n    assert 1 == 3\n"

HALF = "def test_x():\n    assert 1 == 2\n\n\ndef test_y():\n    assert 1 == 1\n"

def rt_run_tests_resolve(cwd, *args):
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_resolve, *args], cwd=cwd, capture_output=True, text=True, timeout=120)

def write_run_tests_resolve(tmp_path, body, name="test_a.py"):
    (tmp_path / "tests").mkdir(exist_ok=True)
    (tmp_path / "tests" / name).write_text(body, encoding="utf-8")

def newest_run_tests_resolve(entries):
    """Newest non-verified entry per location, as the packet and `finish` count open."""
    out = {}
    for e in entries:
        if e.get("kind") != "verified":
            out[(e["file"], e["line"])] = e
    return out

def age_run_tests_resolve(tmp_path, delta=-3600):
    """Move the logged epochs an hour back, so a wall-clock step cannot date them after the next run's start."""
    p = tmp_path / ".superlite" / "incidents.jsonl"
    p.write_text("".join(json.dumps({**e, "epoch": e["epoch"] + delta}) + "\n" for e in log(tmp_path)), encoding="utf-8")

def test_green_run_resolves_red_incidents(tmp_path):
    write_run_tests_resolve(tmp_path, RED_run_tests_resolve)
    assert rt_run_tests_resolve(tmp_path, "--fast", "tests/test_a.py", "--task", "T3").returncode == 1
    red = [e for e in log(tmp_path) if e["kind"] == "test-failure"]
    assert len(red) == 2 and {e["task"] for e in red} == {"T3"} and {e["resolution"] for e in red} == {"open"}
    assert {e["agent"] for e in red} == {"run_tests"}
    age_run_tests_resolve(tmp_path)
    write_run_tests_resolve(tmp_path, GREEN)
    assert rt_run_tests_resolve(tmp_path, "--fast", "tests/test_a.py", "--task", "T3").returncode == 0
    entries = log(tmp_path)
    assert len(entries) == 4
    closed = [e for e in entries[2:]]
    assert {(e["file"], e["line"]) for e in closed} == {(e["file"], e["line"]) for e in red}
    assert {e["resolution"] for e in closed} == {"fixed"} and {e["context"] for e in closed} == {"fixed: passed on a later run"}
    assert {e["kind"] for e in closed} == {"test-failure"}
    assert {e["resolution"] for e in newest_run_tests_resolve(entries).values()} == {"fixed"}

def test_other_task_not_resolved(tmp_path):
    write_run_tests_resolve(tmp_path, RED_run_tests_resolve)
    rt_run_tests_resolve(tmp_path, "--fast", "tests/test_a.py", "--task", "T3")
    write_run_tests_resolve(tmp_path, GREEN)
    assert rt_run_tests_resolve(tmp_path, "--fast", "tests/test_a.py", "--task", "T4").returncode == 0
    entries = log(tmp_path)
    assert len(entries) == 2 and {e["resolution"] for e in newest_run_tests_resolve(entries).values()} == {"open"}
    assert rt_run_tests_resolve(tmp_path, "--fast", "tests/test_a.py").returncode == 0  # no --task: nothing is resolved either
    assert len(log(tmp_path)) == 2

def test_only_passing_tests_are_resolved(tmp_path):
    write_run_tests_resolve(tmp_path, RED_run_tests_resolve)
    rt_run_tests_resolve(tmp_path, "--fast", "tests/test_a.py", "--task", "T3")
    age_run_tests_resolve(tmp_path)
    write_run_tests_resolve(tmp_path, HALF)
    assert rt_run_tests_resolve(tmp_path, "--fast", "tests/test_a.py", "--task", "T3").returncode == 1
    state = [e for e in newest_run_tests_resolve(log(tmp_path)).values() if e["kind"] == "test-failure"]
    done = [e for e in state if e["resolution"] == "fixed"]
    still = [e for e in state if e["resolution"] == "open"]
    assert len(done) == 1 and len(still) == 1 and still[0]["context"].startswith("test_x")

def test_other_file_is_left_open(tmp_path):
    write_run_tests_resolve(tmp_path, RED_run_tests_resolve)
    rt_run_tests_resolve(tmp_path, "--fast", "tests/test_a.py", "--task", "T3")
    write_run_tests_resolve(tmp_path, GREEN, name="test_b.py")
    assert rt_run_tests_resolve(tmp_path, "--fast", "tests/test_b.py", "--task", "T3").returncode == 0
    assert {e["resolution"] for e in newest_run_tests_resolve(log(tmp_path)).values() if e["file"].endswith("test_a.py")} == {"open"}

def test_no_result_logs_incident(tmp_path):
    write_run_tests_resolve(tmp_path, "def test_x():\n    import os; os._exit(3)\n")
    r = rt_run_tests_resolve(tmp_path, "--fast", "tests/test_a.py")
    assert r.returncode == 2 and "produced no results" in r.stderr, r.stdout + r.stderr
    hits = [e for e in log(tmp_path) if e["kind"] == "no-result"]
    assert len(hits) == 1 and hits[0]["agent"] == "run_tests" and hits[0]["resolution"] == "open"
    assert "produced no results" in hits[0]["context"]


# ---- test_run_tests_root
# run_tests started below the project root runs from the root.
def proj_run_tests_root(tmp_path):
    root = tmp_path.resolve() / "proj"
    sub = root / "config" / "skills" / "x"
    (root / ".superlite").mkdir(parents=True)
    (sub / "tests").mkdir(parents=True)
    (sub / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    return root, sub

def go_run_tests_root(cwd, *args):
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")

def test_project_root(tmp_path):
    root, sub = proj_run_tests_root(tmp_path)
    assert rt.project_root(sub) == root
    assert rt.project_root(root) == root
    assert rt.project_root(tmp_path.resolve() / "nowhere-under-no-superlite") is None

def test_project_root_stops_at_git_toplevel(tmp_path):
    outer = tmp_path.resolve() / "outer"
    inner = outer / "wt" / "inner"
    (outer / ".superlite").mkdir(parents=True)
    (outer / ".git").mkdir()
    (inner / "sub").mkdir(parents=True)
    (inner / ".git").write_text("gitdir: x\n", encoding="utf-8")
    assert rt.project_root(inner / "sub") is None
    (inner / ".superlite").mkdir()
    assert rt.project_root(inner / "sub") == inner

def test_fast_from_subdirectory(tmp_path):
    root, sub = proj_run_tests_root(tmp_path)
    cp = go_run_tests_root(sub, "--fast", "tests/test_a.py")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert cp.stdout.split()[:3] == ["1", "0", "0"]
    assert f"run_tests: running from {root}" in cp.stderr

def test_background_from_subdirectory(tmp_path):
    root, sub = proj_run_tests_root(tmp_path)
    cp = go_run_tests_root(sub, "--fast", "tests/test_a.py", "--background")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    lines = cp.stdout.splitlines()
    assert lines[0].startswith("summary: ") and lines[-1].startswith("wait: ")
    path = lines[0].split("summary: ", 1)[1]
    assert str(root) in path
    w = go_run_tests_root(sub, "--timeout", "60", "--wait", path)
    assert w.returncode == 0, w.stdout + w.stderr
    assert '"passed": 1' in w.stdout

def test_absolute_paths_kept(tmp_path):
    root, sub = proj_run_tests_root(tmp_path)
    cp = go_run_tests_root(sub, "--fast", str(sub / "tests" / "test_a.py"))
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert cp.stdout.split()[:3] == ["1", "0", "0"]

def test_root_cwd_unchanged(tmp_path):
    root, sub = proj_run_tests_root(tmp_path)
    cp = go_run_tests_root(root, "--fast", "config/skills/x/tests/test_a.py")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "running from" not in cp.stderr

def test_fast_equals_spelling_from_subdirectory(tmp_path):
    root, sub = proj_run_tests_root(tmp_path)
    cp = go_run_tests_root(sub, "--fast=tests/test_a.py")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert cp.stdout.split()[:3] == ["1", "0", "0"]


# ---- test_run_tests_run_folder_817
# A project command runs in its package folder; a missing scheme is a no-result stop (#817).
SCRIPTS_run_tests_run_folder_817 = Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"

RUN_TESTS_run_tests_run_folder_817 = "run_tests"

FOLDER = "Packages/Kit"

def git_run_tests_run_folder_817(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True, capture_output=True, env=env)

def project_run_tests_run_folder_817(tmp_path, cfg, maxapp=False, fake=None):
    kit = tmp_path / FOLDER
    (kit / "tests").mkdir(parents=True)
    (kit / "Package.swift").write_text("// package", encoding="utf-8")
    (kit / "tests" / "a_test.sh").write_text("echo ok", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\nbin/\n", encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    if maxapp:
        (tmp_path / ".maxapp").write_text(f"package={FOLDER}\npackage_scheme=Kit-Package\n", encoding="utf-8")
    if fake is not None:
        (tmp_path / "bin").mkdir()
        x = tmp_path / "bin" / "xcodebuild"
        x.write_text(fake, encoding="utf-8")
        x.chmod(0o755)
    git_run_tests_run_folder_817(tmp_path, "init", "-q")
    git_run_tests_run_folder_817(tmp_path, "add", "-A")
    git_run_tests_run_folder_817(tmp_path, "commit", "-q", "-m", "init")

def go_run_tests_run_folder_817(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(SUPERLITE_GUI_CHECK="0", PYTHONIOENCODING="utf-8", PATH=f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_run_folder_817, *args], capture_output=True, cwd=tmp_path, env=env, timeout=120)
    cp.out, cp.err = cp.stdout.decode("utf-8"), cp.stderr.decode("utf-8")
    cp.both = cp.out + cp.err
    return cp

def pwd_cmd(tmp_path, extra=""):
    return f"pwd > {tmp_path / 'pwd.txt'}; {extra}echo 1 passed"

def written(tmp_path):
    return (tmp_path / "pwd.txt").read_text(encoding="utf-8").strip()

def incidents_run_tests_run_folder_817(tmp_path):
    p = tmp_path / ".superlite" / "incidents.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

def fake_xcodebuild_run_tests_run_folder_817(tmp_path):
    return f"#!/bin/sh\npwd > {tmp_path / 'pwd.txt'}\necho 1 passed\n"

def test_cwd_key_runs_in_that_folder(tmp_path):
    cmd = pwd_cmd(tmp_path)
    project_run_tests_run_folder_817(tmp_path, {"language": "other", "test": cmd, "cwd": FOLDER, "isolate": False})
    cp = go_run_tests_run_folder_817(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert written(tmp_path).endswith("/Packages/Kit")
    assert "run_tests: runs in Packages/Kit (test-cmd.json cwd)" in cp.err

def test_cwd_key_applies_in_a_task_tree(tmp_path):
    cmd = pwd_cmd(tmp_path, "echo {files} > /dev/null; ")
    project_run_tests_run_folder_817(tmp_path, {"language": "other", "test": cmd, "test_file": cmd, "cwd": FOLDER, "isolate": True})
    plan = make_plan_run_tests_plan_fallback(tmp_path, [{"id": "T1", "owns": f"{FOLDER}/tests/a_test.sh"}], name="p.md")
    (tmp_path / FOLDER / "tests" / "a_test.sh").write_text("echo changed", encoding="utf-8")
    cp = go_run_tests_run_folder_817(tmp_path, "--fast", f"{FOLDER}/tests/a_test.sh", "--task", "T1", "--plan", str(plan))
    assert cp.returncode == 0, cp.both
    assert written(tmp_path).endswith(".superlite/trees/T1/Packages/Kit")

def test_fast_files_relative_to_the_folder(tmp_path):
    out = tmp_path / "files.txt"
    cmd = f"echo {{files}} > {out}; echo 1 passed"
    project_run_tests_run_folder_817(tmp_path, {"language": "other", "test": "echo 1 passed", "test_file": cmd, "cwd": FOLDER, "isolate": False})
    cp = go_run_tests_run_folder_817(tmp_path, "--fast", f"{FOLDER}/tests/a_test.sh")
    assert cp.returncode == 0, cp.both
    assert out.read_text(encoding="utf-8") == "tests/a_test.sh\n"

@pytest.mark.parametrize("value", ["../x", "/abs", "", 3])
def test_bad_cwd_is_a_usage_error(tmp_path, value):
    project_run_tests_run_folder_817(tmp_path, {"language": "other", "test": "echo 1 passed", "cwd": value, "isolate": False})
    cp = go_run_tests_run_folder_817(tmp_path, "--full")
    assert cp.returncode == 2, cp.both
    assert f'test-cmd.json "cwd" must be a relative folder inside the project: {value}' in cp.err
    assert incidents_run_tests_run_folder_817(tmp_path) == []

def test_missing_cwd_folder_is_a_usage_error(tmp_path):
    project_run_tests_run_folder_817(tmp_path, {"language": "other", "test": "echo 1 passed", "cwd": "Nope", "isolate": False})
    cp = go_run_tests_run_folder_817(tmp_path, "--full")
    assert cp.returncode == 2, cp.both
    assert 'test-cmd.json "cwd" folder not found: Nope' in cp.err
    assert incidents_run_tests_run_folder_817(tmp_path) == []

def test_maxapp_package_for_its_scheme(tmp_path):
    project_run_tests_run_folder_817(tmp_path, {"language": "other", "test": "xcodebuild -scheme Kit-Package test", "isolate": False}, maxapp=True, fake=fake_xcodebuild_run_tests_run_folder_817(tmp_path))
    cp = go_run_tests_run_folder_817(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert written(tmp_path).endswith("/Packages/Kit")
    for other in ("xcodebuild -scheme Other test", "cd Packages/Kit && xcodebuild -scheme Kit-Package test"):
        (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "other", "test": other, "isolate": False}), encoding="utf-8")
        (tmp_path / "pwd.txt").unlink()
        cp = go_run_tests_run_folder_817(tmp_path, "--full")
        assert cp.returncode == 0, cp.both
        assert "run_tests: runs in" not in cp.err, other

def test_run_folder_unit(tmp_path):
    (tmp_path / FOLDER).mkdir(parents=True)
    (tmp_path / ".maxapp").write_text(f"package={FOLDER}\npackage_scheme=Kit-Package\n", encoding="utf-8")
    assert rt.run_folder({"cwd": FOLDER}, "x", tmp_path) == FOLDER
    assert rt.run_folder(None, "make test", tmp_path) == ""
    assert rt.run_folder({"test": "x"}, "xcodebuild -workspace A.xcworkspace -scheme Kit-Package test", tmp_path) == ""
    assert rt.run_folder({"test": "x"}, "xcodebuild -scheme Kit-Package test", tmp_path) == FOLDER
    with pytest.raises(ValueError, match="relative folder inside the project"):
        rt.run_folder({"cwd": "../x"}, "x", tmp_path)

def test_missing_scheme_is_a_no_result_stop(tmp_path):
    fake = '#!/bin/sh\necho \'xcodebuild: error: The workspace named "App" does not contain a scheme named "Kit-Package".\'\nexit 65\n'
    project_run_tests_run_folder_817(tmp_path, {"language": "other", "test": "xcodebuild -scheme Kit-Package test", "isolate": False}, fake=fake)
    cp = go_run_tests_run_folder_817(tmp_path, "--full")
    assert cp.returncode == 1, cp.both
    assert "no tests ran: xcodebuild found no scheme or package in the project root" in cp.err
    summary = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert "no tests ran: xcodebuild found no scheme or package in the project root" in summary["error"]
    rows = incidents_run_tests_run_folder_817(tmp_path)
    assert not [r for r in rows if r.get("kind") == "test-failure"]
    no_result = [r for r in rows if r.get("kind") == "no-result"]
    assert len(no_result) == 1 and "scheme not found" in no_result[0]["target"]

def test_language_md_names_the_run_folder():
    text = (Path(__file__).resolve().parents[2] / "docs" / "language.md").read_text(encoding="utf-8")
    assert '"cwd"' in text and "package_scheme" in text

STALE = '<testsuite tests="1" failures="1"><testcase classname="a" name="t"><failure message="stale"/></testcase></testsuite>'

def test_relative_junit_resolves_in_the_run_folder(tmp_path):
    cfg = {"language": "other", "test": "echo 1 passed", "junit": "report.xml", "cwd": FOLDER, "isolate": False}
    project_run_tests_run_folder_817(tmp_path, cfg)
    stale = tmp_path / FOLDER / "report.xml"
    stale.write_text(STALE, encoding="utf-8")
    cp = go_run_tests_run_folder_817(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert not stale.exists()

def test_no_result_in_a_non_tree_folder_run_names_the_folder_not_a_cwd(tmp_path):
    cmd = "echo boom; exit 127"
    project_run_tests_run_folder_817(tmp_path, {"language": "other", "test": cmd, "cwd": FOLDER, "isolate": False})
    cp = go_run_tests_run_folder_817(tmp_path, "--full")
    assert cp.returncode == 2, cp.both
    rows = [r for r in incidents_run_tests_run_folder_817(tmp_path) if r.get("kind") == "no-result"]
    assert len(rows) == 1
    assert "cwd" not in rows[0] and FOLDER in rows[0]["context"]

def test_no_result_in_a_tree_folder_run_names_the_folder(tmp_path):
    cmd = "echo boom; exit 127"
    project_run_tests_run_folder_817(tmp_path, {"language": "other", "test": cmd, "test_file": cmd, "cwd": FOLDER, "isolate": True})
    plan = make_plan_run_tests_plan_fallback(tmp_path, [{"id": "T1", "owns": f"{FOLDER}/tests/a_test.sh"}], name="p.md")
    (tmp_path / FOLDER / "tests" / "a_test.sh").write_text("echo changed", encoding="utf-8")
    cp = go_run_tests_run_folder_817(tmp_path, "--fast", f"{FOLDER}/tests/a_test.sh", "--task", "T1", "--plan", str(plan))
    assert cp.returncode == 2, cp.both
    rows = [r for r in incidents_run_tests_run_folder_817(tmp_path) if r.get("kind") == "no-result"]
    assert len(rows) == 1
    assert FOLDER in json.dumps(rows[0]), rows[0]

def test_marker_with_an_unmapped_path_is_refused(tmp_path):
    out = tmp_path / "files.txt"
    cmd = f"echo {{files}} > {out}; pytest {{names}}"  # {names} with a path outside a test target: it maps to no filter, so it is skipped and nothing is left (#1119)
    fake = "#!/bin/sh\necho 1 passed\n"
    project_run_tests_run_folder_817(tmp_path, {"language": "other", "test": "echo 1 passed", "test_file": cmd, "cwd": FOLDER, "isolate": False}, fake=fake)
    (tmp_path / "bin" / "pytest").write_text(fake, encoding="utf-8")
    (tmp_path / "bin" / "pytest").chmod(0o755)
    cp = go_run_tests_run_folder_817(tmp_path, "-m", "slow", "--fast", f"{FOLDER}/Package.swift")
    assert cp.returncode == 2, cp.both
    assert "map to no test filter" in cp.err and f"{FOLDER}/Package.swift" in cp.err
    assert not out.exists()

def test_red_pytest_id_is_located_under_the_run_folder(tmp_path):
    out = "echo '___ test_x ___'; echo 'tests/a_test.py:3: AssertionError'; echo 'FAILED tests/a_test.py::test_x - boom'; echo '1 failed in 0.1s'; exit 1"
    project_run_tests_run_folder_817(tmp_path, {"language": "other", "test": out, "cwd": FOLDER, "isolate": False})
    (tmp_path / FOLDER / "tests" / "a_test.py").write_text("def test_x(): pass\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a_test.py").write_text("# same name at the root\n", encoding="utf-8")
    cp = go_run_tests_run_folder_817(tmp_path, "--full")
    assert cp.returncode == 1, cp.both
    summary = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert list(summary["files"]) == [f"{FOLDER}/tests/a_test.py"], summary

def test_junit_file_attribute_is_stored_under_the_run_folder(tmp_path):
    xml = '<testsuite tests="1" failures="1"><testcase classname="k" name="t" file="tests/a_test.py"><failure message="bad"/></testcase></testsuite>'
    cmd = f"printf '%s' '{xml}' > {{junit}}; exit 1"
    project_run_tests_run_folder_817(tmp_path, {"language": "other", "test": cmd, "junit": "{junit}", "cwd": FOLDER, "isolate": False})
    (tmp_path / FOLDER / "tests" / "a_test.py").write_text("x\n", encoding="utf-8")
    cp = go_run_tests_run_folder_817(tmp_path, "--full")
    assert cp.returncode == 1, cp.both
    summary = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert list(summary["files"]) == [f"{FOLDER}/tests/a_test.py"], summary

def test_marker_with_a_bad_cwd_is_a_usage_error(tmp_path):
    cmd = "echo {files}; pytest {names}"
    project_run_tests_run_folder_817(tmp_path, {"language": "other", "test": "echo 1 passed", "test_file": cmd, "cwd": "../outside", "isolate": False})
    cp = go_run_tests_run_folder_817(tmp_path, "-m", "slow", "--fast", f"{FOLDER}/Package.swift")
    assert cp.returncode == 2, cp.both
    assert "Traceback" not in cp.both

def test_marker_without_fast_defaults_come_from_the_run_folder(tmp_path):
    out = tmp_path / "files.txt"
    cmd = f"echo {{files}} > {out}; pytest"
    fake = "#!/bin/sh\necho 1 passed\n"
    project_run_tests_run_folder_817(tmp_path, {"language": "other", "test": "echo 1 passed", "test_file": cmd, "cwd": FOLDER, "isolate": False}, fake=fake)
    (tmp_path / "bin" / "pytest").write_text(fake, encoding="utf-8")
    (tmp_path / "bin" / "pytest").chmod(0o755)
    (tmp_path / "pytest.ini").write_text("[pytest]\ntestpaths = elsewhere\n", encoding="utf-8")  # the root config must not hide the folder's own tests
    cp = go_run_tests_run_folder_817(tmp_path, "-m", "slow")
    assert cp.returncode == 0, cp.both
    assert out.read_text(encoding="utf-8") == "tests\n"


# ---- test_run_tests_ship_tool_1648
# #1648: run_tests reads the ship tool name for placement (xcode lock), bundle checks and detection.
def test_unset_plain(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SHIP_TOOL", raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    assert run_tests.lock_toolchain({"command": "maxapp test"}) == "shell"
    bundle = tmp_path / "x.xcresult"
    assert run_tests.outside_bundles([str(bundle)], tmp_path / "tree", "maxapp test") == [str(bundle)]

def test_other_tool_detected(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    assert testcmd.is_maxapp_command("acme test")
    assert run_tests.lock_toolchain({"command": "acme test"}) == "xcode"
    assert run_tests.lock_toolchain({"command": "maxapp test"}) == "shell"
    assert run_tests.outside_bundles(["/elsewhere/x.xcresult"], "/tree", "acme test") == []

def test_no_tool_literal_in_strings():
    import ast

    tree = ast.parse((SCRIPTS.parents[2] / "src" / "superlite" / "workflow" / "run_tests.py").read_text(encoding="utf-8"))
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    bad = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and "maxapp" in n.value and id(n) not in docs]
    assert bad == []


# ---- test_run_tests_sidecars
# run_tests counts sidecar JUnit reports (Swift Testing) and keeps the log free of ANSI escapes.
def suite(n, name="A"):
    cases = "".join(f'<testcase classname="Tests/{name}Tests.swift" name="t{i}" time="0.01"></testcase>' for i in range(n))
    return f'<?xml version="1.0"?><testsuites><testsuite name="{name}">{cases}</testsuite></testsuites>'

RUNNER_run_tests_sidecars = """import shutil, sys
shutil.copy("sample-junit.xml", sys.argv[1])
if len(sys.argv) > 2:
    open(sys.argv[1][:-4] + "-swift-testing.xml", "w").write(open(sys.argv[2]).read())
"""

ANSI_RUNNER = """import sys
sys.stdout.write("\\x1b[1;33mwarning\\x1b[0m: something\\n")
sys.exit(1)
"""

def setup_run_tests_sidecars(tmp_path, sidecar_text, runner=RUNNER_run_tests_sidecars):
    (tmp_path / "sample-junit.xml").write_text(suite(1), encoding="utf-8")
    (tmp_path / "sidecar.xml").write_text(sidecar_text, encoding="utf-8")
    (tmp_path / "runner.py").write_text(runner, encoding="utf-8")
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    cmd = f"{sys.executable} runner.py {{junit}} sidecar.xml"
    (sl / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd, "junit": "{junit}", "setup": ""}), encoding="utf-8")

def test_sidecar_junit_counted(tmp_path):
    setup_run_tests_sidecars(tmp_path, suite(3, "B"))
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert cp.out.strip().split()[:3] == ["4", "0", "0"]
    assert summary(tmp_path)["passed"] == 4

def test_unparseable_sidecar_is_ignored(tmp_path):
    setup_run_tests_sidecars(tmp_path, "not xml")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["passed"] == 1

def test_log_has_no_ansi_escapes(tmp_path):
    (tmp_path / "runner.py").write_text(ANSI_RUNNER, encoding="utf-8")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    cmd = f"{sys.executable} runner.py"
    (sl / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd, "junit": "", "setup": ""}), encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 1, cp.both
    log = (sl / "test-output.log").read_text(encoding="utf-8")
    assert "warning" in log and "\x1b" not in log
    s = summary(tmp_path)
    assert s["failures"] and all("\x1b" not in f for f in s["failures"])

ERR_RUNNER = """import sys
for i in range(60):
    print(f"filler {i}")
print("Foo.swift:3:5: error: cannot find 'Date' in scope")
for i in range(50):
    print(f"more {i}")
print("** TEST FAILED **")
sys.exit(65)
"""

def test_compile_error_leads_failures_and_log(tmp_path):
    (tmp_path / "runner.py").write_text(ERR_RUNNER, encoding="utf-8")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    cmd = f"{sys.executable} runner.py"
    (sl / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd, "junit": "", "setup": ""}), encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 1, cp.both
    assert "build error: Foo.swift:3:5: error:" in summary(tmp_path)["failures"][0]
    log = (sl / "test-output.log").read_text(encoding="utf-8")
    assert "Foo.swift:3:5: error: cannot find 'Date' in scope" in log and "** TEST FAILED **" in log

def test_indented_error_in_tail_not_duplicated(tmp_path):
    (tmp_path / "runner.py").write_text('print("  Foo.swift:3:5: error: bad")\nprint("** TEST FAILED **")\nimport sys; sys.exit(65)\n', encoding="utf-8")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    cmd = f"{sys.executable} runner.py"
    (sl / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd, "junit": "", "setup": ""}), encoding="utf-8")
    run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    assert (sl / "test-output.log").read_text(encoding="utf-8").count("Foo.swift:3:5: error: bad") == 1

def test_green_log_has_no_prepended_error(tmp_path):
    (tmp_path / "runner.py").write_text('print("x.swift:1:1: error: old")\nfor i in range(60):\n    print(f"filler {i}")\nprint("** TEST SUCCEEDED **")\n', encoding="utf-8")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    cmd = f"{sys.executable} runner.py"
    (sl / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd, "junit": "", "setup": ""}), encoding="utf-8")
    run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    log = (sl / "test-output.log").read_text(encoding="utf-8")
    assert "error: old" not in log.splitlines()[0] and "error: old" not in log


# ---- test_run_tests_skipped_790
# #790: a skipped Swift test is named in test-summary.json; JUnit skips keep their ids.
SWIFT_OUT = ("◇ Test run started.\n➜ Test gatedNetworkTest() skipped: \"needs network\"\n➜ Test anotherGate() skipped.\n"
             "✔ Test ok() passed after 0.001 seconds.\n✔ Test run with 3 tests passed after 0.002 seconds.\n")

def spec_run_tests_skipped_790(tmp_path, **kw):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(kw), encoding="utf-8")

def test_swift_skips_named_in_summary(tmp_path):
    (tmp_path / "out.txt").write_text(SWIFT_OUT, encoding="utf-8")
    spec_run_tests_skipped_790(tmp_path, language="swift", test="cat out.txt")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    s = summary(tmp_path)
    assert s["passed"] == 1 and s["skipped"] == 2
    assert s["skipped_tests"] == ["gatedNetworkTest()", "anotherGate()"]

def test_junit_skips_unchanged(tmp_path):
    (tmp_path / "report.xml").write_text(
        '<testsuite><testcase classname="t" name="test_a" file="test_a.py"/>'
        '<testcase classname="t" name="test_b" file="test_a.py"><skipped message="x"/></testcase></testsuite>', encoding="utf-8")
    spec_run_tests_skipped_790(tmp_path, language="python", test="cp report.xml {junit}", junit="{junit}")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    s = summary(tmp_path)
    assert s["passed"] == 1 and s["skipped"] == 1
    assert s["skipped_tests"] == ["test_a.py::test_b"]


# ---- test_run_tests_snapshot_artifacts_1203
# A tree run writes failed-snapshot images into its tree, and a red run names the folder (GitHub #1203).
SCRIPT_run_tests_snapshot_artifacts_1203 = f'''
import os, pathlib, sys
here = pathlib.Path(__file__).parent
mode = (here / "mode").read_text() if (here / "mode").exists() else "red"
folder = os.environ.get("SNAPSHOT_ARTIFACTS", "")
(here / "seen.txt").write_text(folder)
if os.environ.get("TEST_RUNNER_SNAPSHOT_ARTIFACTS", "") != folder:
    (here / "seen.txt").write_text("mismatch")
(here / "old.txt").write_text(str((pathlib.Path(folder) / "old.png").exists()))
if mode in ("red", "green"):
    d = pathlib.Path(folder) / "A"
    d.mkdir(parents=True, exist_ok=True)
    (d / "x.png").write_text("png")
if mode == "red":
    print({RED!r})
    sys.exit(1)
print({OUT!r})
'''

def setup_run_tests_snapshot_artifacts_1203(tmp_path, env=None):
    (tmp_path / FAST).parent.mkdir(parents=True)
    (tmp_path / FAST).write_text("// test", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = make_plan_run_tests_plan_fallback(tmp_path / "docs" / "plans", [{"id": "T1", "owns": "Tests/AppTests/"}], name="p.md")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "rec.py").write_text(SCRIPT_run_tests_snapshot_artifacts_1203, encoding="utf-8")
    cmd = f"{sys.executable} {sl / 'rec.py'}"
    cfg = {"language": "swift", "test": cmd, "test_file": cmd, "isolate": True}
    if env:
        cfg["env"] = env
    (sl / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    git_run_tests_record_1176(tmp_path, "init", "-q")
    git_run_tests_record_1176(tmp_path, "add", "-A")
    git_run_tests_record_1176(tmp_path, "commit", "-q", "-m", "init")
    return plan

def fast(tmp_path, plan, *args):
    return run_run_tests_plan_fallback(RUN_TESTS, "--fast", FAST, "--task", "T1", "--plan", plan, *args, cwd=tmp_path)

def seen_run_tests_snapshot_artifacts_1203(tmp_path):
    return (tmp_path / ".superlite" / "seen.txt").read_text(encoding="utf-8")

def test_artifacts_path():
    assert run_tests.snapshot_artifacts_path(Path("/t")) == Path("/t/.build/snapshot-artifacts")

def test_snapshot_artifacts_counts_files(tmp_path):
    assert run_tests.snapshot_artifacts(tmp_path / "missing") is None
    folder = tmp_path / "art"
    (folder / "sub").mkdir(parents=True)
    assert run_tests.snapshot_artifacts(folder) is None
    (folder / "a.png").write_text("a", encoding="utf-8")
    (folder / "sub" / "b.png").write_text("b", encoding="utf-8")
    assert run_tests.snapshot_artifacts(folder) == {"path": str(folder), "files": 2}

def test_artifacts_line():
    data = {"snapshot_artifacts": {"path": "/t/.build/snapshot-artifacts", "files": 1}}
    assert run_tests.artifacts_line(data) == "run_tests: failed-snapshot images: /t/.build/snapshot-artifacts (1 file)"
    data["snapshot_artifacts"]["files"] = 3
    assert run_tests.artifacts_line(data) == "run_tests: failed-snapshot images: /t/.build/snapshot-artifacts (3 files)"
    assert run_tests.artifacts_line({}) is None

def test_red_tree_run_names_images(tmp_path):
    plan = setup_run_tests_snapshot_artifacts_1203(tmp_path)
    cp = fast(tmp_path, plan)
    assert cp.returncode == 1, cp.both
    folder = seen_run_tests_snapshot_artifacts_1203(tmp_path)
    data = summary(tmp_path)
    assert Path(folder).resolve() == (tmp_path / data["tree"] / ".build" / "snapshot-artifacts").resolve(), cp.both
    assert f"run_tests: failed-snapshot images: {folder} (1 file)" in cp.err
    assert data["snapshot_artifacts"] == {"path": folder, "files": 1}

def test_tree_run_empties_old_images(tmp_path):
    plan = setup_run_tests_snapshot_artifacts_1203(tmp_path)
    fast(tmp_path, plan)
    assert Path(seen_run_tests_snapshot_artifacts_1203(tmp_path)).is_absolute()
    old = Path(seen_run_tests_snapshot_artifacts_1203(tmp_path)) / "old.png"
    old.write_text("stale", encoding="utf-8")
    fast(tmp_path, plan)
    assert (tmp_path / ".superlite" / "old.txt").read_text(encoding="utf-8") == "False"
    assert not old.exists()

def test_green_tree_run_prints_no_image_line(tmp_path):
    plan = setup_run_tests_snapshot_artifacts_1203(tmp_path)
    mode(tmp_path, "green")
    cp = fast(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    assert seen_run_tests_snapshot_artifacts_1203(tmp_path)
    assert "failed-snapshot images" not in cp.err

def test_test_cmd_env_wins(tmp_path):
    elsewhere = str(tmp_path / ".superlite" / "elsewhere")
    plan = setup_run_tests_snapshot_artifacts_1203(tmp_path, env={"SNAPSHOT_ARTIFACTS": elsewhere, "TEST_RUNNER_SNAPSHOT_ARTIFACTS": elsewhere})
    fast(tmp_path, plan)
    assert seen_run_tests_snapshot_artifacts_1203(tmp_path) == elsewhere

def test_record_run_prints_no_image_line(tmp_path):
    plan = setup_run_tests_snapshot_artifacts_1203(tmp_path)
    cp = fast(tmp_path, plan, "--record")
    assert "run_tests: record:" in cp.err, cp.both
    assert "failed-snapshot images" not in cp.err

def waited(tmp_path, **over):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    done = sl / "test-summary-x.json"
    data = {"passed": 0, "failed": 1, "skipped": 0, "seconds": 0.1, "mode": "fast", "failures": [],
            "skipped_tests": [], "files": {},
            "snapshot_artifacts": {"path": "/t/.build/snapshot-artifacts", "files": 2}, **over}
    done.write_text(json.dumps(data), encoding="utf-8")
    return run_run_tests_plan_fallback(RUN_TESTS, "--wait", done, cwd=tmp_path)

def test_wait_names_images_on_red(tmp_path):
    cp = waited(tmp_path)
    assert cp.returncode == 1, cp.both
    assert "run_tests: failed-snapshot images: /t/.build/snapshot-artifacts (2 files)" in cp.err

def test_wait_names_no_images_on_green(tmp_path):
    cp = waited(tmp_path, failed=0, passed=1)
    assert cp.returncode == 0, cp.both
    assert "failed-snapshot images" not in cp.err


# ---- test_run_tests_summary
# run_tests: per-file summary, pointer mode, Python full-run paths.
SCRIPTS_run_tests_summary = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_summary = "run_tests"

def rt_run_tests_summary(cwd, *args):
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_summary, *args], cwd=cwd, capture_output=True, text=True, timeout=120)

def summary_run_tests_summary(cwd, name="test-summary.json"):
    return json.loads((Path(cwd) / ".superlite" / name).read_text(encoding="utf-8"))

def tree(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_ok.py").write_text("def test_ok():\n    assert True\n")
    bad = tmp_path / "bench" / "tasks" / "x" / "hidden"
    bad.mkdir(parents=True)
    (bad / "test_bad.py").write_text("import not_a_real_module_zzz\n\ndef test_b():\n    pass\n")
    return tmp_path

def test_full_run_skips_bench(tmp_path):
    tree(tmp_path)
    r = rt_run_tests_summary(tmp_path, "--full")
    assert r.returncode == 0, r.stdout + r.stderr
    s = summary_run_tests_summary(tmp_path)
    assert (s["passed"], s["failed"]) == (1, 0)

def test_configured_testpaths_win(tmp_path):
    tree(tmp_path)
    (tmp_path / "pytest.ini").write_text("[pytest]\ntestpaths = bench\n")
    r = rt_run_tests_summary(tmp_path, "--full")
    assert r.returncode != 0, r.stdout + r.stderr  # collection error: pytest exit 2 (no results)
    assert summary_run_tests_summary(tmp_path)["failed"] == 1

def test_summary_has_files(tmp_path):
    (tmp_path / "test_x.py").write_text("def test_a():\n    assert True\n\ndef test_b():\n    assert False\n")
    rt_run_tests_summary(tmp_path, "--fast", "test_x.py")
    assert summary_run_tests_summary(tmp_path)["files"] == {"test_x.py": [1, 1]}

def test_summary_error_key(tmp_path):
    """#81 review: a crashed run names its error in its own key, so the packet never reads it as a test run."""
    from superlite.workflow import run_tests
    run_tests.write_summary(tmp_path / "a.json", "full", {"passed": 0, "failed": 0, "skipped": 0, "skipped_tests": []},
                            [], 0.0, error="error: Foo::bar panicked")
    d = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    assert d["error"] == "error: Foo::bar panicked" and d["failed"] == 1
    run_tests.write_summary(tmp_path / "b.json", "full", {"passed": 1, "failed": 0, "skipped": 0, "skipped_tests": []}, [], 0.0)
    assert "error" not in json.loads((tmp_path / "b.json").read_text(encoding="utf-8"))

def test_pointer_records_mode(tmp_path):
    (tmp_path / "test_x.py").write_text("def test_a():\n    assert True\n")
    for args, mode in ((("--fast", "test_x.py"), "fast"), (("--full",), "full")):
        r = rt_run_tests_summary(tmp_path, *args, "--background")
        assert r.returncode == 0, r.stderr
        wait = [ln for ln in r.stdout.splitlines() if ln.startswith("summary: ")][0].split(": ", 1)[1]
        ptr = json.loads((tmp_path / ".superlite" / "test-summary.latest").read_text())
        assert ptr["mode"] == mode
        w = rt_run_tests_summary(tmp_path, "--wait", wait, "--timeout", "90")
        assert w.returncode == 0, w.stdout + w.stderr

def test_python_full_args_cases(tmp_path):
    def root(name, files=(), dirs=()):
        d = tmp_path / name
        d.mkdir()
        for x in dirs:
            (d / x).mkdir()
        for fn, text in files:
            (d / fn).write_text(text)
        return d

    assert testcmd.python_full_args(root("a", dirs=("tests", "bench"))) == ["tests"]
    assert testcmd.python_full_args(root("b", [("pytest.ini", "[pytest]\ntestpaths = src\n")], ("tests", "bench"))) == []
    assert testcmd.python_full_args(root("c", [("pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["t"]\n')], ("tests",))) == []
    assert testcmd.python_full_args(root("d", dirs=("bench",))) == ["--ignore=bench"]
    assert testcmd.python_full_args(root("e")) == []
    assert testcmd.python_full_args(root("f", [("setup.cfg", "[tool:pytest]\ntestpaths = t\n")], ("tests",))) == []
    assert testcmd.python_full_args(root("g", [("tox.ini", "[pytest]\ntestpaths = t\n")], ("tests",))) == []

def test_python_full_args_config_edge_cases(tmp_path):
    def root(name, files, dirs=("tests",)):
        d = tmp_path / name
        d.mkdir()
        for x in dirs:
            (d / x).mkdir()
        for fn, data in files:
            (d / fn).write_bytes(data)
        return d

    multi = b'[tool.pytest.ini_options]  # cfg\r\ntestpaths = [\r\n  "a",\r\n  "b",\r\n]\r\n'
    assert testcmd.python_full_args(root("m", [("pyproject.toml", multi)])) == []
    # a testpaths key in another section does not count
    assert testcmd.python_full_args(root("o", [("pyproject.toml", b'[tool.other]\ntestpaths = ["x"]\n')])) == ["tests"]
    assert testcmd.python_full_args(root("o2", [("tox.ini", b"[other]\ntestpaths = x\n")])) == ["tests"]
    # malformed or undecodable configs do not crash
    assert testcmd.python_full_args(root("bad", [("pyproject.toml", b"[[[ nope"), ("pytest.ini", b"\xff\xfe\x00 [pytest"),
                                                  ("setup.cfg", b"no section\n")])) == ["tests"]
    # bench is only ignored when it exists
    assert testcmd.python_full_args(root("nb", [], ())) == []


# ---- test_run_tests_swift_membership_431
# run_tests --fast uses testcmd's one Swift mapping: a test target whose folder differs from its name runs filtered (#431).
SCRIPTS_run_tests_swift_membership_431 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_swift_membership_431 = "run_tests"

PBX = ('// !$*UTF8*$!\n{ objects = {\n'
       'S1 = { isa = PBXFileSystemSynchronizedRootGroup; path = "Unit Tests"; sourceTree = "<group>"; };\n'
       'G0 = { isa = PBXGroup; children = ( S1 ); sourceTree = "<group>"; };\n'
       'A1 = { isa = PBXNativeTarget; name = AppTests; fileSystemSynchronizedGroups = ( S1 ); '
       'productType = "com.apple.product-type.bundle.unit-test"; };\n'
       'P0 = { isa = PBXProject; mainGroup = G0; };\n}; rootObject = P0; }\n')

OK_run_tests_swift_membership_431 = "echo 'Executed 1 test, with 0 failures (0 unexpected) in 0.1 (0.1) seconds'"

CFG_run_tests_swift_membership_431 = {"language": "swift", "test": f"echo FULL > .superlite/got.txt; {OK_run_tests_swift_membership_431}",
       "test_file": f"printf '%s\\n' {{only_testing}} > .superlite/got.txt; {OK_run_tests_swift_membership_431}"}

def repo_run_tests_swift_membership_431(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "App.xcodeproj").mkdir()
    (tmp_path / "App.xcodeproj" / "project.pbxproj").write_text(PBX, encoding="utf-8")
    (tmp_path / "Unit Tests").mkdir()
    (tmp_path / "Unit Tests" / "FooTests.swift").write_text(
        "import XCTest\nfinal class FooTests: XCTestCase {\n    func testA() {}\n}\n", encoding="utf-8")
    (tmp_path / "Unit Tests" / "Helpers.swift").write_text("func helper() -> Int { 1 }\n", encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(CFG_run_tests_swift_membership_431), encoding="utf-8")
    return tmp_path

def rt_run_tests_swift_membership_431(cwd, *args):
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_swift_membership_431, *args], cwd=cwd, capture_output=True, text=True, timeout=120)

def got_run_tests_swift_membership_431(root):
    return (root / ".superlite" / "got.txt").read_text(encoding="utf-8").splitlines()

def test_helpers_are_testcmds():
    assert run_tests.swift_test_targets is testcmd.swift_test_targets
    assert run_tests.owning_test_target is testcmd.owning_test_target
    assert run_tests.xcode_only_testing is testcmd.xcode_only_testing

def test_fast_folder_differs_from_target_runs_filtered(tmp_path):
    root = repo_run_tests_swift_membership_431(tmp_path)
    r = rt_run_tests_swift_membership_431(root, "--fast", "Unit Tests/FooTests.swift")
    assert r.returncode == 0, r.stderr
    assert got_run_tests_swift_membership_431(root) == ["-only-testing:AppTests/FooTests"]
    assert "not in a test target" not in r.stderr

def test_fast_helper_note_has_run_tests_prefix(tmp_path):
    root = repo_run_tests_swift_membership_431(tmp_path)
    r = rt_run_tests_swift_membership_431(root, "--fast", "Unit Tests/Helpers.swift")
    assert r.returncode == 0, r.stderr
    assert got_run_tests_swift_membership_431(root) == ["-only-testing:AppTests"]
    assert "run_tests: Unit Tests/Helpers.swift declares no test suite; using -only-testing:AppTests" in r.stderr
    assert "testcmd:" not in r.stderr

def test_fast_spec_quiet_prints_nothing(tmp_path, monkeypatch, capsys):
    root = repo_run_tests_swift_membership_431(tmp_path)
    monkeypatch.chdir(root)
    spec = run_tests.fast_spec(["Unit Tests/Helpers.swift"], quiet=True)
    assert "-only-testing:AppTests" in spec["command"]
    assert capsys.readouterr().err == ""

def test_background_parent_prints_no_note(tmp_path):
    root = repo_run_tests_swift_membership_431(tmp_path)
    r = rt_run_tests_swift_membership_431(root, "--fast", "Unit Tests/Helpers.swift", "--background")
    assert r.returncode == 0, r.stderr
    assert "declares no test suite" not in r.stderr
    w = rt_run_tests_swift_membership_431(root, "--timeout", "60", "--wait")
    assert w.returncode == 0, w.stdout + w.stderr
    assert got_run_tests_swift_membership_431(root) == ["-only-testing:AppTests"]

def test_fast_spec_without_only_testing_calls_two_arg_resolve(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    sentinel = {"command": "fake", "python": True}
    monkeypatch.setattr(testcmd, "resolve", lambda root, paths=None: sentinel)
    assert run_tests.fast_spec(["src/b.py"]) == sentinel


# ---- test_run_tests_task_cmd_1579_1617
# #1579 --fast paths a task cmd= does not run are named; #1617 a bare --fast runs the task cmd=, through maxapp remote when the fast command does.
RUN_TESTS_run_tests_task_cmd_1579_1617 = "run_tests"

PLAN_run_tests_task_cmd_1579_1617 = "# Plan\n\n### T1 a\n**Owns:** x.py\n**Tests:** fast {tests}\n"

FAKE_MAXAPP_run_tests_task_cmd_1579_1617 = '#!/bin/sh\nfor a in "$@"; do printf \'%s\\n\' "$a" >> "$MAXAPP_ARGS"; last=$a; done\nsh -c "$last"\n'

def setup_run_tests_task_cmd_1579_1617(tmp_path, cmd, config=None, tests=None):
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    (sl / "test-cmd.json").write_text(json.dumps(config or {"language": "python", "test": "pytest"}), encoding="utf-8")
    (sl / "plan.md").write_text(PLAN_run_tests_task_cmd_1579_1617.format(tests=tests if tests is not None else (f"cmd={cmd}" if cmd else "")), encoding="utf-8")
    return sl

def run_run_tests_task_cmd_1579_1617(tmp_path, *args, path=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), SUPERLITE_SHIP_TOOL="maxapp", PYTHONIOENCODING="utf-8", MAXAPP_ARGS=str(tmp_path / "maxapp.args"))
    if path:
        env["PATH"] = f"{path}{os.pathsep}{env['PATH']}"
    sl = tmp_path / ".superlite"
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_task_cmd_1579_1617, *map(str, args), "--log", str(sl / "i.jsonl"), "--ledger", str(sl / "l.md"),
                           "--summary", str(sl / "test-summary.json")], capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)

def fake_maxapp(tmp_path):
    d = tmp_path / "bin"
    d.mkdir()
    p = d / "maxapp"
    p.write_text(FAKE_MAXAPP_run_tests_task_cmd_1579_1617, encoding="utf-8")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return d

REMOTE_run_tests_task_cmd_1579_1617 = {"language": "typescript", "test": "maxapp remote 'vitest run'", "test_file": "maxapp remote --kind file 'vitest run {files}'"}

def test_bare_fast_runs_task_cmd(tmp_path):
    setup_run_tests_task_cmd_1579_1617(tmp_path, "echo hi > ran.txt")
    cp = run_run_tests_task_cmd_1579_1617(tmp_path, "--fast", "--task", "T1", "--plan", ".superlite/plan.md")
    assert cp.returncode == 0, cp.stderr
    assert (tmp_path / "ran.txt").exists()
    assert "run_tests: T1 runs its **Tests:** cmd: " in cp.stderr

def test_bare_fast_needs_cmd(tmp_path):
    setup_run_tests_task_cmd_1579_1617(tmp_path, None, tests="")
    msg = "--fast needs PATHS; only --task Tn whose **Tests:** line has cmd= runs without them"
    cp = run_run_tests_task_cmd_1579_1617(tmp_path, "--fast", "--task", "T1", "--plan", ".superlite/plan.md")
    assert cp.returncode == 2 and msg in cp.stderr, cp.stderr
    cp = run_run_tests_task_cmd_1579_1617(tmp_path, "--fast")
    assert cp.returncode == 2 and msg in cp.stderr, cp.stderr

def test_paths_not_named_are_listed(tmp_path):
    setup_run_tests_task_cmd_1579_1617(tmp_path, "sh tests/a.sh")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a.sh").write_text("exit 0\n", encoding="utf-8")
    cp = run_run_tests_task_cmd_1579_1617(tmp_path, "--fast", "tests/a.sh", "tests/b.sh", "tests/c.py", "--task", "T1", "--plan", ".superlite/plan.md")
    assert ("run_tests: --fast paths not run: tests/b.sh, tests/c.py (T1's **Tests:** cmd= runs instead); "
            "run them without --task: run_tests --fast tests/b.sh tests/c.py") in cp.stderr, cp.stderr
    assert "--fast paths are not passed to T1's **Tests:** cmd=" in cp.stderr
    assert summary(tmp_path)["paths_not_run"] == ["tests/b.sh", "tests/c.py"]

def test_all_named_lists_nothing(tmp_path):
    setup_run_tests_task_cmd_1579_1617(tmp_path, "sh tests/a.sh")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a.sh").write_text("exit 0\n", encoding="utf-8")
    cp = run_run_tests_task_cmd_1579_1617(tmp_path, "--fast", "tests/a.sh", "--task", "T1", "--plan", ".superlite/plan.md")
    assert "paths not run" not in cp.stderr and "paths_not_run" not in summary(tmp_path)
    setup_run_tests_task_cmd_1579_1617(tmp_path, "cd sub && sh ./a.sh")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.sh").write_text("exit 0\n", encoding="utf-8")
    cp = run_run_tests_task_cmd_1579_1617(tmp_path, "--fast", "sub/a.sh", "--task", "T1", "--plan", ".superlite/plan.md")
    assert "--fast paths not run: sub/a.sh " in cp.stderr and summary(tmp_path)["paths_not_run"] == ["sub/a.sh"]

def test_summary_line_names_paths_not_run():
    got = rt.summary_line({"mode": "fast", "passed": 1, "failed": 0, "paths_not_run": ["a", "b", "c", "d"]})
    assert got == "tests (fast): 1 passed, 0 failed; --fast paths not run: a, b, c (+1 more)"

def test_remote_wrap():
    assert rt.remote_wrap("maxapp remote --timeout 40 --kind file 'bunx vitest run {files}'", "bun run check:adr") == \
        "maxapp remote --timeout 40 --kind file 'bun run check:adr'"
    assert rt.remote_wrap("uv run pytest {files}", "bun x") is None
    assert rt.remote_wrap("maxapp remote 'a {files}'", "maxapp remote 'b'") is None

def test_task_cmd_goes_remote(tmp_path):
    setup_run_tests_task_cmd_1579_1617(tmp_path, "echo hi > ran.txt", config=REMOTE_run_tests_task_cmd_1579_1617)
    cp = run_run_tests_task_cmd_1579_1617(tmp_path, "--task", "T1", "--plan", ".superlite/plan.md", path=fake_maxapp(tmp_path))
    assert cp.returncode == 0, cp.stderr
    assert (tmp_path / "maxapp.args").read_text(encoding="utf-8").splitlines() == ["remote", "--kind", "file", "echo hi > ran.txt"]
    assert ("run_tests: T1's **Tests:** cmd= runs through maxapp remote, as the project's fast command does: "
            "maxapp remote --kind file 'echo hi > ran.txt'") in cp.stderr

def test_local_fast_command_keeps_cmd_local(tmp_path):
    setup_run_tests_task_cmd_1579_1617(tmp_path, "echo hi > ran.txt", config={"language": "python", "test": "maxapp remote 'pytest'", "test_file": "pytest {files}"})
    cp = run_run_tests_task_cmd_1579_1617(tmp_path, "--task", "T1", "--plan", ".superlite/plan.md", path=fake_maxapp(tmp_path))
    assert not (tmp_path / "maxapp.args").exists()
    assert "runs through maxapp remote" not in cp.stderr, cp.stderr

def test_remote_cmd_not_wrapped_twice(tmp_path):
    setup_run_tests_task_cmd_1579_1617(tmp_path, "maxapp remote 'echo hi'", config=REMOTE_run_tests_task_cmd_1579_1617)
    run_run_tests_task_cmd_1579_1617(tmp_path, "--task", "T1", "--plan", ".superlite/plan.md", path=fake_maxapp(tmp_path))
    lines = (tmp_path / "maxapp.args").read_text(encoding="utf-8").splitlines()
    assert lines.count("remote") == 1 and lines[-1] == "echo hi"

def test_bare_fast_background_refused_in_parent(tmp_path):
    setup_run_tests_task_cmd_1579_1617(tmp_path, None, tests="")
    cp = run_run_tests_task_cmd_1579_1617(tmp_path, "--fast", "--background")
    assert cp.returncode == 2 and "--fast needs PATHS" in cp.stderr, cp.stderr
    assert not (tmp_path / ".superlite" / "test-summary.json").exists()
    assert not list((tmp_path / ".superlite").glob("*.pid")) and "background" not in cp.stdout.lower()

def test_bare_fast_usage_error_summary_is_fast(tmp_path):
    setup_run_tests_task_cmd_1579_1617(tmp_path, None, tests="")
    cp = run_run_tests_task_cmd_1579_1617(tmp_path, "--fast")
    assert cp.returncode == 2, cp.stderr
    assert summary(tmp_path)["mode"] == "fast"

def test_bare_fast_mutation_tree_skips_module_links(tmp_path, monkeypatch):
    setup_run_tests_task_cmd_1579_1617(tmp_path, None, tests="")
    linked = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(rt.mutate, "tree_of", lambda _p: (tmp_path, tmp_path))
    monkeypatch.setattr(rt, "enter_mutation_tree", lambda *_a: None)
    monkeypatch.setattr(rt, "link_mutation_modules", lambda *a: linked.append(a))
    rt.main(["--fast", "--summary", str(tmp_path / ".superlite" / "s.json")])
    assert linked == []


# ---- test_run_tests_task_cmd_475
# run_tests --task Tn runs the `cmd=` in the task's **Tests:** field instead of the project runner (#475).
RUN_TESTS_run_tests_task_cmd_475 = "run_tests"

PLAN_run_tests_task_cmd_475 = """# Plan

### T1 hook script
**Owns:** tests/hooks/test.sh
**Tests:** fast cmd=bash tests/hooks/test.sh

### T2 plain
**Owns:** tests/test_ok.py
**Tests:** fast
"""

def run_run_tests_task_cmd_475(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), PYTHONIOENCODING="utf-8")
    sl = tmp_path / ".superlite"
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_task_cmd_475, *map(str, args), "--log", str(sl / "incidents.jsonl"),
                         "--ledger", str(sl / "ledger.md"), "--summary", str(sl / "test-summary.json")],
                        capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)
    cp.both = cp.stdout + cp.stderr
    return cp

def project_run_tests_task_cmd_475(tmp_path, script="exit 0\n", marker=True):
    if marker:
        (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    (tmp_path / "tests" / "hooks").mkdir(parents=True)
    (tmp_path / "tests" / "hooks" / "test.sh").write_text(script, encoding="utf-8")
    (tmp_path / "tests" / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "plan.md").write_text(PLAN_run_tests_task_cmd_475, encoding="utf-8")
    return tmp_path

def go_run_tests_task_cmd_475(tmp_path, *args, task="T1"):
    return run_run_tests_task_cmd_475(tmp_path, "--task", task, "--plan", tmp_path / "plan.md", *args)

def test_cmd_runs_instead_of_pytest(tmp_path):
    project_run_tests_task_cmd_475(tmp_path)
    cp = go_run_tests_task_cmd_475(tmp_path)
    assert cp.returncode == 0, cp.both
    s = summary(tmp_path)
    assert s["passed"] == 1 and s["failed"] == 0 and s["mode"] == "fast" and s["task"] == "T1"
    last = (tmp_path / ".superlite" / "ledger.md").read_text(encoding="utf-8").strip().splitlines()[-1]
    assert last.startswith("- tests fast passed=1 failed=0")

def test_cmd_red_exit_is_one_failure(tmp_path):
    project_run_tests_task_cmd_475(tmp_path, "exit 3\n")
    cp = go_run_tests_task_cmd_475(tmp_path)
    assert cp.returncode == 1, cp.both
    s = summary(tmp_path)
    assert s["failed"] == 1
    assert any("exit code 3 from `bash tests/hooks/test.sh`" in json.dumps(f) for f in s["failures"])

def test_cmd_count_wins(tmp_path):
    project_run_tests_task_cmd_475(tmp_path, "echo '4 passed'\n")
    cp = go_run_tests_task_cmd_475(tmp_path)
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["passed"] == 4

def test_full_flag_still_fast(tmp_path):
    project_run_tests_task_cmd_475(tmp_path)
    cp = go_run_tests_task_cmd_475(tmp_path, "--full")
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["mode"] == "fast"
    assert "unit layer stamped" not in cp.stderr

def test_fast_paths_not_passed(tmp_path):
    project_run_tests_task_cmd_475(tmp_path)
    cp = go_run_tests_task_cmd_475(tmp_path, "--fast", "tests/hooks/test.sh")
    assert cp.returncode == 0, cp.both
    assert "not passed to T1" in cp.stderr

def test_task_without_cmd_unchanged(tmp_path):
    project_run_tests_task_cmd_475(tmp_path)
    cp = go_run_tests_task_cmd_475(tmp_path, "--fast", "tests/test_ok.py", task="T2")
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["passed"] == 1

def test_no_plan_unchanged(tmp_path):
    project_run_tests_task_cmd_475(tmp_path)
    cp = run_run_tests_task_cmd_475(tmp_path, "--task", "T9", "--fast", "tests/test_ok.py")
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["passed"] == 1

def test_no_project_command_still_runs_cmd(tmp_path):
    project_run_tests_task_cmd_475(tmp_path, marker=False)
    cp = go_run_tests_task_cmd_475(tmp_path)
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["passed"] == 1

def test_marker_with_shell_cmd_is_usage_error(tmp_path):
    project_run_tests_task_cmd_475(tmp_path)
    cp = go_run_tests_task_cmd_475(tmp_path, "-m", "x")
    assert cp.returncode == 2, cp.both
    assert "is not pytest" in cp.stderr


# ---- test_run_tests_tested_818
# run_tests names the tree it tested and the result bundle it read (GitHub #818).
HEADER = "Test session results, code coverage, and logs:"

TAIL = "; tree .superlite/trees/T1; lacks 1 changed file of the run root: src/b.txt"

def stack(tmp_path, cmd=None):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.txt").write_text("a", encoding="utf-8")
    (tmp_path / "src" / "b.txt").write_text("b", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n_sl_home/\n", encoding="utf-8")
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = make_plan_run_tests_plan_fallback(tmp_path / "docs" / "plans", [{"id": "T1", "owns": "src/a.txt"}, {"id": "T2", "owns": "src/b.txt"}], name="p.md")
    (tmp_path / ".superlite").mkdir()
    set_cmd(tmp_path, cmd or f"sh -c 'echo \"{OUT}\"'")
    git_run_tests_plan_fallback(tmp_path, "init", "-q")
    git_run_tests_plan_fallback(tmp_path, "add", "-A")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "init")
    (tmp_path / "src" / "a.txt").write_text("a2", encoding="utf-8")
    (tmp_path / "src" / "b.txt").write_text("b2", encoding="utf-8")
    return plan

def tree_run(tmp_path, plan, *extra):
    return run_run_tests_plan_fallback(RUN_TESTS, "--full", "--task", "T1", "--plan", str(plan), *extra, cwd=tmp_path)

def bundle_cmd(path):
    return f"sh -c 'printf \"{HEADER}\\n\\t{path}\\n\"; echo \"{OUT}\"'"

def test_result_bundles_examples():
    rb = run_tests.result_bundles
    assert rb(["xcodebuild test -scheme App -resultBundlePath out/r.xcresult"], "", "/w") == ["/w/out/r.xcresult"]
    assert rb(["xcodebuild test -scheme App"], f"{HEADER}\n\t/dd/Logs/Test/Test-App.xcresult\n\n** TEST SUCCEEDED **", "/w") == ["/dd/Logs/Test/Test-App.xcresult"]
    assert rb(["pytest -q"], "3 passed", "/w") == []
    assert rb(["x"], "Writing result bundle at path:\n\t/dd/w.xcresult\n", "/w") == ["/dd/w.xcresult"]
    assert rb(["x -resultBundlePath /abs/r.xcresult"], "", "/w") == ["/abs/r.xcresult"]
    assert rb(["x -resultBundlePath /abs/r.xcresult"], f"{HEADER}\n\t/abs/r.xcresult\n", "/w") == ["/abs/r.xcresult"]
    assert rb(["x -resultBundlePath 'out dir/r.xcresult'"], "", "/w") == ["/w/out dir/r.xcresult"]
    assert rb(["x 'unclosed"], "", "/w") == []
    text = "".join(f"{HEADER}\n\t/dd/{i}.xcresult\n" for i in range(8))
    assert rb(["x"], text, "/w") == [f"/dd/{i}.xcresult" for i in range(5)]

def test_tested_tail_examples():
    tt = run_tests.tested_tail
    assert tt({"tree": ".superlite/trees/T3", "lacks": ["App/Foo.swift", "App/Bar.swift"]}) == "tree .superlite/trees/T3; lacks 2 changed files of the run root: App/Foo.swift, App/Bar.swift"
    assert tt({"tree": ".superlite/trees/worker-W2", "drift": ["a.swift"], "result_bundles": ["/dd/r.xcresult", "/dd/s.xcresult"]}) == "tree .superlite/trees/worker-W2; 1 file changed while the tests ran: a.swift; result bundle /dd/r.xcresult (+1 more)"
    assert tt({"passed": 3, "failed": 0}) == ""
    assert tt({"lacks": list("vwxyz")}) == "lacks 5 changed files of the run root: v, w, x (+2 more)"
    assert tt({"lacks": ["x"]}) == "lacks 1 changed file of the run root: x"
    assert tt({"result_bundles": ["/dd/r.xcresult"]}) == "result bundle /dd/r.xcresult"

def test_outside_bundles():
    ob = run_tests.outside_bundles
    tree = "/w/.superlite/trees/T1"
    assert ob([f"{tree}/.build/DerivedData/Logs/Test/r.xcresult", "/dd/x.xcresult"], tree, "xcodebuild test -scheme A") == ["/dd/x.xcresult"]
    assert ob(["/dd/x.xcresult"], tree, "maxapp test --ios") == []
    assert ob(["/dd/x.xcresult"], tree, "CI=1 maxapp test") == []

def test_summary_line_appends_tail():
    d = {"mode": "fast", "passed": 3, "failed": 0, "tree": ".superlite/trees/T1", "lacks": ["a.swift"]}
    assert run_tests.summary_line(d) == "tests (fast): 3 passed, 0 failed; tree .superlite/trees/T1; lacks 1 changed file of the run root: a.swift"
    assert run_tests.summary_line({"mode": "fast", "passed": 3, "failed": 0}) == "tests (fast): 3 passed, 0 failed"

def test_green_tree_run_names_lacking_files(tmp_path):
    plan = stack(tmp_path)
    cp = tree_run(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    data = summary(tmp_path)
    assert data["tree"] == ".superlite/trees/T1"
    assert data["lacks"] == ["src/b.txt"]
    assert "drift" not in data
    assert "run_tests: tested tree .superlite/trees/T1; lacks 1 changed file of the run root: src/b.txt" in cp.err

def test_drift_recorded_on_green(tmp_path):
    root = tmp_path.resolve()
    plan = stack(tmp_path, f"sh -c 'echo more >> {root}/src/a.txt; echo \"{OUT}\"'")
    cp = tree_run(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["drift"] == ["src/a.txt"]
    assert "1 file changed while the tests ran: src/a.txt" in cp.err

def test_background_wait_line_names_tree(tmp_path):
    plan = stack(tmp_path)
    cp = tree_run(tmp_path, plan, "--background")
    assert cp.returncode == 0, cp.both
    w = run_run_tests_plan_fallback(RUN_TESTS, "--wait", "--timeout", "120", cwd=tmp_path)
    assert w.returncode == 0, w.both
    assert w.err.strip().splitlines()[-1].endswith(TAIL)

def test_bundle_outside_tree_warns(tmp_path):
    out = f"{tmp_path.resolve()}/dd/Logs/Test/x.xcresult"
    tmp_path = tmp_path / "proj"
    tmp_path.mkdir()
    plan = stack(tmp_path, bundle_cmd(out))
    cp = tree_run(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    data = summary(tmp_path)
    assert data["result_bundles"] == [out]
    assert f"result bundle {out} is outside the tree .superlite/trees/T1: it may hold another build's results" in data["warning"]
    assert "run_tests: WARNING: result bundle" in cp.err

def test_bundle_inside_tree_is_relative(tmp_path):
    root = tmp_path.resolve()
    inside = f"{root}/.superlite/trees/T1/.build/DerivedData/Logs/Test/x.xcresult"
    plan = stack(tmp_path, bundle_cmd(inside))
    cp = tree_run(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    data = summary(tmp_path)
    assert data["result_bundles"] == [".superlite/trees/T1/.build/DerivedData/Logs/Test/x.xcresult"]
    assert "warning" not in data
    assert "WARNING: result bundle" not in cp.err

def test_root_run_names_bundle(tmp_path):
    out = f"{tmp_path.resolve()}/dd/x.xcresult"
    tmp_path = tmp_path / "proj"
    tmp_path.mkdir()
    stack(tmp_path, bundle_cmd(out))
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    data = summary(tmp_path)
    assert data["result_bundles"] == [out]
    assert "tree" not in data
    assert f"run_tests: result bundle {out}" in cp.err
    assert "run_tests: tested" not in cp.err

def test_python_run_unchanged(tmp_path):
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "test_ok.py", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    data = summary(tmp_path)
    assert not {"tree", "lacks", "drift", "result_bundles"} & set(data)
    assert "run_tests: tested" not in cp.err
    assert "result bundle" not in cp.err

def test_work_contract_names_tree_and_bundle():
    ph = '"tests": "<test command and result line, with the tree and result bundle run_tests named>"'
    for text in (fleet_report.WORK, fleet_report.WORK_BATCH, fleet_report.PLANNED):
        assert ph in text
    msg = fleet_report.brief_message("implementer", "do it")
    assert msg.rstrip().endswith(fleet_report.WORK.rstrip())
    got = fleet_report.parse('Status: DONE\n```json\n{"status": "DONE", "files": [], "tests": "x; tree .superlite/trees/T1", "red": "none - no test", "findings": [], "summary": "s"}\n```\n', allow_json=True)
    assert got["tests"] == "x; tree .superlite/trees/T1"


# ---- test_run_tests_tree_busy_785
# A --fast task tree holds a busy reviewer's file at base and a red tree run names root drift (#785).
def busy(tmp_path, names):
    sd = tmp_path / ".superlite"
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W2": {"state": "busy", "role": "package-reviewer", "task": "rev-1"}}}), encoding="utf-8")
    (sd / "briefs").mkdir(exist_ok=True)
    (sd / "briefs" / "rev-1.md").write_text("Review " + " and ".join(names), encoding="utf-8")

def tree_file(tmp_path, rel):
    return (tmp_path / ".superlite/trees/T1" / rel).read_text(encoding="utf-8")

def changed(tmp_path):
    shared = tmp_path / "src" / "shared.c"
    shared.write_text("base", encoding="utf-8")
    git = git_run_tests_plan_fallback
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "shared")
    shared.write_text("new", encoding="utf-8")
    (tmp_path / "src" / "a.c").write_text("new", encoding="utf-8")

def go_run_tests_tree_busy_785(tmp_path, plan):
    return run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", "--task", "T1", "--plan", plan, cwd=tmp_path)

def test_fast_task_tree_holds_a_busy_reviewer_file(tmp_path):
    plan = setup(tmp_path)
    changed(tmp_path)
    busy(tmp_path, ["src/shared.c"])
    cp = go_run_tests_tree_busy_785(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    assert tree_file(tmp_path, "src/shared.c") == "base"
    assert "kept at base: 1 file of busy W2" in cp.err
    assert [l for l in cp.err.splitlines() if "run_tests: tree " in l][0].endswith("kept at base: 1 file of busy W2")

def test_task_own_file_is_never_held(tmp_path):
    plan = setup(tmp_path)
    changed(tmp_path)
    busy(tmp_path, ["src/a.c"])
    cp = go_run_tests_tree_busy_785(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    assert tree_file(tmp_path, "src/a.c") == "new"
    assert "kept at base" not in cp.err or "busy W2" not in cp.err

def test_no_fleet_holds_nothing(tmp_path):
    plan = setup(tmp_path)
    changed(tmp_path)
    cp = go_run_tests_tree_busy_785(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    assert tree_file(tmp_path, "src/shared.c") == "new"
    assert "busy" not in cp.err

def test_tree_drift_names_changed_copies(tmp_path):
    root, tree = tmp_path / "root", tmp_path / "tree"
    root.mkdir()
    tree.mkdir()
    (root / "a.c").write_bytes(b"same")
    (tree / "a.c").write_bytes(b"same")
    (root / "b.c").write_bytes(b"one")
    (tree / "b.c").write_bytes(b"two")
    (tree / "gone.c").write_bytes(b"x")
    assert rt.tree_drift(root, tree, ["a.c", "b.c", "gone.c"]) == ["b.c", "gone.c"]

def test_tree_drift_compares_bytes_not_mtimes(tmp_path):
    root, tree = tmp_path / "root", tmp_path / "tree"
    root.mkdir()
    tree.mkdir()
    (root / "a.c").write_bytes(b"same")
    (tree / "a.c").write_bytes(b"same")
    import os
    os.utime(root / "a.c", (1, 1))
    assert rt.tree_drift(root, tree, ["a.c"]) == []

def test_red_tree_run_names_drift(tmp_path):
    plan = setup(tmp_path)
    x = tmp_path / "src" / "x.c"
    x.write_text("base", encoding="utf-8")
    git = git_run_tests_plan_fallback
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "x")
    x.write_text("new", encoding="utf-8")
    (tmp_path / ".superlite" / "edit.py").write_text(
        f"import sys\nopen({str(x)!r}, 'w').write('later')\nprint('error: red')\nsys.exit(1)\n", encoding="utf-8")
    cmd = f"{sys.executable} .superlite/edit.py"
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd, "isolate": True}), encoding="utf-8")
    cp = go_run_tests_tree_busy_785(tmp_path, plan)
    assert cp.returncode == 1, cp.both
    assert "run_tests: changed in the run root while the tests ran: src/x.c; the tree tested the earlier copy, rerun to test the current files" in cp.err


# ---- test_run_tests_tree_new_files_1508
# #1508: a task or worker tree keeps at base a new file a running sibling points at.
NEW = "Tests/FooTests/BarTests.swift"

HELD = ([], {NEW: ["T2"]})

def setup_run_tests_tree_new_files_1508(tmp_path, t2_text="write BarTests.swift first", t4_text="", t2_owns="Sources/Foo/Bar.swift", dispatched=True):
    for f in ("Sources/Foo/A.swift", "Sources/Foo/Bar.swift", "README.md"):
        p = tmp_path / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("base", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    t4_owns = "Sources/Other/C.swift"
    plan = make_plan_run_tests_plan_fallback(tmp_path / "docs", [{"id": "T2", "owns": t2_owns}, {"id": "T4", "owns": t4_owns}], name="p.md")
    text = plan.read_text(encoding="utf-8")
    text = text.replace(f"**Owns:** {t2_owns}\n", f"**Owns:** {t2_owns}\n{t2_text}\n").replace(f"**Owns:** {t4_owns}\n", f"**Owns:** {t4_owns}\n{t4_text}\n")
    plan.write_text(text, encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    if dispatched:
        (tmp_path / ".superlite/dispatch-log.jsonl").write_text('broken\n{"time": "2026-12-08T10:00:00", "fresh": ["T2"]}\n', encoding="utf-8")
    git_run_tests_plan_fallback(tmp_path, "init", "-q")
    git_run_tests_plan_fallback(tmp_path, "add", "-A")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "init")
    return plan

def change(tmp_path, *files):
    for f in files:
        p = tmp_path / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("new", encoding="utf-8")

def overlay(tmp_path, plan, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    return rt.fast_overlay(".", "T4", nt.parse_plan(str(plan)), str(tmp_path / ".superlite/l.md"))

def test_test_first_sibling_new_file_held(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path)
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == HELD

def test_busy_fleet_worker_counts_as_running(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path, dispatched=False)
    (tmp_path / ".superlite/fleet.json").write_text(json.dumps({"workers": {"W1": {"state": "busy", "role": "implementer", "task": "T2"}}}), encoding="utf-8")
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == HELD

def test_folder_hint_holds_new_file(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path, t2_text="", t2_owns="Tests/FooTests/OtherTests.swift")
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == HELD

def test_folder_named_in_text_holds_new_file(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path, t2_text="Add the tests under Tests/FooTests/.")
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == HELD

def test_root_folder_is_no_hint(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path, t2_text="", t2_owns="README.md")
    change(tmp_path, "NOTES.md")
    assert overlay(tmp_path, plan, monkeypatch) == (["NOTES.md"], {})

def test_own_text_names_file_overlays(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path, t4_text="Run BarTests.swift.")
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == ([NEW], {})

def test_modified_tracked_file_not_held_by_hint(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path, t2_text="")
    change(tmp_path, "Sources/Foo/A.swift")
    assert overlay(tmp_path, plan, monkeypatch) == (["Sources/Foo/A.swift"], {})

def test_unstarted_sibling_does_not_hold(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path, dispatched=False)
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == ([NEW], {})

def test_committed_sibling_does_not_hold(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path)
    (tmp_path / ".superlite/l.md").write_text("- commit T2 5e9dd8b464 x\n", encoding="utf-8")
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == ([NEW], {})

def test_worker_overlay_holds_running_sibling_new_file(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path)
    change(tmp_path, NEW)
    monkeypatch.chdir(tmp_path)
    got = rt.worker_overlay(".", "worker-W9", nt.parse_plan(str(plan)), str(tmp_path / ".superlite/l.md"))
    assert got == HELD

def test_new_files_lists_added_and_untracked(tmp_path):
    setup_run_tests_tree_new_files_1508(tmp_path)
    change(tmp_path, NEW, "Sources/Foo/New.swift", "Sources/Foo/A.swift")
    git_run_tests_plan_fallback(tmp_path, "add", "Sources/Foo/New.swift")
    assert trees.new_files(tmp_path, "HEAD") == {NEW, "Sources/Foo/New.swift"}

def test_own_basename_beats_sibling_full_path(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path, t2_text=f"write {NEW} first", t4_text="Run BarTests.swift.")
    change(tmp_path, NEW)
    assert overlay(tmp_path, plan, monkeypatch) == ([NEW], {})

def test_worker_own_brief_names_new_file_overlays(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path, t2_text="", t2_owns="Tests/FooTests/OtherTests.swift")
    sd = tmp_path / ".superlite"
    (sd / "briefs").mkdir()
    (sd / "briefs/F1.md").write_text("Fix BarTests.swift.\n", encoding="utf-8")
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W7": {"state": "busy", "role": "fixer", "task": "F1"}}}), encoding="utf-8")
    change(tmp_path, NEW)
    monkeypatch.chdir(tmp_path)
    info, ledger = nt.parse_plan(str(plan)), str(sd / "l.md")
    assert rt.worker_overlay(".", "worker-W7", info, ledger) == ([NEW], {})
    assert NEW in rt.worker_overlay(".", "worker-W9", info, ledger)[1]

def test_modified_tracked_file_held_despite_own_basename(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path, t2_text="edit Sources/Foo/A.swift", t4_text="Read A.swift.")
    change(tmp_path, "Sources/Foo/A.swift")
    assert overlay(tmp_path, plan, monkeypatch) == ([], {"Sources/Foo/A.swift": ["T2"]})

def test_new_files_skips_file_of_an_off_branch_checkpoint(tmp_path):
    setup_run_tests_tree_new_files_1508(tmp_path)
    change(tmp_path, "Sources/Foo/Committed.swift", NEW)
    git_run_tests_plan_fallback(tmp_path, "add", "Sources/Foo/Committed.swift")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "checkpoint")
    base = trees.git(tmp_path, "rev-parse", "HEAD").strip()
    git_run_tests_plan_fallback(tmp_path, "reset", "-q", "HEAD~1")
    assert trees.new_files(tmp_path, base) == {NEW}

@pytest.mark.parametrize("who", [("--task", "T4"), ("--worker", "rev1")])
def test_asked_new_file_is_in_the_tree(tmp_path, who):
    plan = setup_run_tests_tree_new_files_1508(tmp_path, t2_text="", t2_owns="Tests/FooTests/OtherTests.swift")
    cmd = f'{sys.executable} -c "print(\'Executed 1 test, with 0 failures (0 unexpected) in 0.1 (0.1) seconds\')"'
    (tmp_path / ".superlite/test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd, "isolate": True}), encoding="utf-8")
    sibling = "Tests/FooTests/SiblingTests.swift"
    change(tmp_path, NEW, sibling)
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_STATE_DIR") and not k.startswith("SUPERLITE_FLEET_")}
    env["SUPERLITE_HOME"] = str(tmp_path / ".superlite/home")
    cp = subprocess.run([sys.executable, str(ENTRY), "run_tests", "--fast", NEW, *who, "--plan", str(plan)], cwd=tmp_path, capture_output=True, text=True, env=env, timeout=120)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    tree = tmp_path / ".superlite/trees" / ("T4" if who[1] == "T4" else "worker-rev1")
    assert (tree / NEW).is_file(), cp.stderr
    assert not (tree / sibling).exists(), cp.stderr

def count_calls(monkeypatch, module, name):
    calls, real = [], getattr(module, name)

    def counted(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr(module, name, counted)
    return calls

def test_fast_overlay_reads_running_siblings_once(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path)
    change(tmp_path, NEW)
    calls = count_calls(monkeypatch, rt, "running_siblings")
    assert overlay(tmp_path, plan, monkeypatch) == HELD
    assert len(calls) == 1

def test_worker_overlay_reads_busy_briefs_once(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path)
    change(tmp_path, NEW)
    monkeypatch.chdir(tmp_path)
    calls = count_calls(monkeypatch, rt.ct, "busy_briefs")
    assert rt.worker_overlay(".", "worker-W9", nt.parse_plan(str(plan)), str(tmp_path / ".superlite/l.md")) == HELD
    assert len(calls) == 1

def test_new_file_holders_uses_names_file(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_new_files_1508(tmp_path)
    calls = count_calls(monkeypatch, rt, "names_file")
    assert rt.new_file_holders([NEW], {NEW}, "T4", nt.parse_plan(str(plan)), ["T2"]) == {NEW: ["T2"]}
    assert calls


# ---- test_run_tests_tree_node_modules
# run_tests: an isolated Node task tree links the root's node_modules; usage_error shape.
PLAN_run_tests_tree_node_modules = """# P

## Section A

### T1 first
**Owns:** src/a.test.ts
**Produces:** x
"""

CMD_run_tests_tree_node_modules = ("python3 -c \"open('seen.txt','w').write(open('node_modules/marker.txt').read()); "
       "print('Tests  1 passed (1)')\"")

ARGS = ["--fast", "src/a.test.ts", "--task", "T1", "--plan", "plan.md", "--summary", ".superlite/test-summary.json",
        "--log", ".superlite/incidents.jsonl", "--ledger", ".superlite/progress.md"]

def git_run_tests_tree_node_modules(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout

def spec_run_tests_tree_node_modules(command=CMD_run_tests_tree_node_modules, setup=""):
    return {"language": "typescript", "python": False, "isolate": True, "junit": "", "env": {},
            "setup": setup, "source": "test", "command": command}

@pytest.fixture
def repo_run_tests_tree_node_modules(tmp_path, monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    git_run_tests_tree_node_modules(tmp_path, "init", "-q")
    git_run_tests_tree_node_modules(tmp_path, "config", "user.email", "t@t")
    git_run_tests_tree_node_modules(tmp_path, "config", "user.name", "t")
    (tmp_path / ".git" / "info").mkdir(exist_ok=True)
    (tmp_path / ".git" / "info" / "exclude").write_text(".superlite/\n")
    (tmp_path / "package.json").write_text(json.dumps({"devDependencies": {"vitest": "1"}}))
    (tmp_path / ".gitignore").write_text("node_modules/\n")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.test.ts").write_text("// t\n")
    (tmp_path / "plan.md").write_text(PLAN_run_tests_tree_node_modules)
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "marker.txt").write_text("root")
    git_run_tests_tree_node_modules(tmp_path, "add", ".")
    git_run_tests_tree_node_modules(tmp_path, "commit", "-qm", "base")
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(testcmd, "resolve", lambda root=".", paths=(): spec_run_tests_tree_node_modules())
    return tmp_path

def tree_of(repo):
    return repo / ".superlite" / "trees" / "T1"

def test_task_tree_links_root_node_modules(repo_run_tests_tree_node_modules):
    assert run_tests.main(ARGS) == 0
    link = tree_of(repo_run_tests_tree_node_modules) / "node_modules"
    assert link.is_symlink()
    assert os.readlink(link) == "../../../node_modules"
    assert (tree_of(repo_run_tests_tree_node_modules) / "seen.txt").read_text() == "root"

def test_second_run_keeps_link(repo_run_tests_tree_node_modules):
    assert run_tests.main(ARGS) == 0
    assert run_tests.main(ARGS) == 0
    assert os.readlink(tree_of(repo_run_tests_tree_node_modules) / "node_modules") == "../../../node_modules"

def test_stale_link_replaced(repo_run_tests_tree_node_modules):
    assert run_tests.main(ARGS) == 0
    link = tree_of(repo_run_tests_tree_node_modules) / "node_modules"
    link.unlink()
    os.symlink(str(repo_run_tests_tree_node_modules / "gone"), link)
    (tree_of(repo_run_tests_tree_node_modules) / "seen.txt").unlink()
    assert run_tests.main(ARGS) == 0
    assert os.readlink(link) == "../../../node_modules"
    assert (tree_of(repo_run_tests_tree_node_modules) / "seen.txt").read_text() == "root"

def test_real_tree_node_modules_kept(repo_run_tests_tree_node_modules):
    assert run_tests.main(ARGS) == 0
    link = tree_of(repo_run_tests_tree_node_modules) / "node_modules"
    link.unlink()
    link.mkdir()
    (link / "marker.txt").write_text("tree")
    assert run_tests.main(ARGS) == 0
    assert link.is_dir() and not link.is_symlink()
    assert (tree_of(repo_run_tests_tree_node_modules) / "seen.txt").read_text() == "tree"

def test_setup_command_no_link(repo_run_tests_tree_node_modules):
    tree = repo_run_tests_tree_node_modules / "tree"
    tree.mkdir()
    assert run_tests.link_node_modules(repo_run_tests_tree_node_modules, tree, {"setup": "npm ci"}) is False
    assert not (tree / "node_modules").exists() and not (tree / "node_modules").is_symlink()

def test_direct_link_returns_true_then_false(repo_run_tests_tree_node_modules):
    tree = repo_run_tests_tree_node_modules / "tree"
    tree.mkdir()
    assert run_tests.link_node_modules(repo_run_tests_tree_node_modules, tree, {"setup": ""}) is True
    assert run_tests.link_node_modules(repo_run_tests_tree_node_modules, tree, {"setup": ""}) is False

def test_no_package_json_no_link(repo_run_tests_tree_node_modules):
    (repo_run_tests_tree_node_modules / "package.json").unlink()
    tree = repo_run_tests_tree_node_modules / "tree"
    tree.mkdir()
    assert run_tests.link_node_modules(repo_run_tests_tree_node_modules, tree, {"setup": ""}) is False
    assert not (tree / "node_modules").is_symlink()

def test_no_root_node_modules_no_link(repo_run_tests_tree_node_modules):
    (repo_run_tests_tree_node_modules / "node_modules" / "marker.txt").unlink()
    (repo_run_tests_tree_node_modules / "node_modules").rmdir()
    tree = repo_run_tests_tree_node_modules / "tree"
    tree.mkdir()
    assert run_tests.link_node_modules(repo_run_tests_tree_node_modules, tree, {"setup": ""}) is False
    assert not (tree / "node_modules").is_symlink()

@pytest.mark.skipif(os.name == "nt", reason="posix symlink and sh script")
def test_link_failure_tree_reaches_repo_node_modules(repo_run_tests_tree_node_modules, monkeypatch, capsys):
    (repo_run_tests_tree_node_modules / "bun.lock").write_text("")
    git_run_tests_tree_node_modules(repo_run_tests_tree_node_modules, "add", "bun.lock")
    git_run_tests_tree_node_modules(repo_run_tests_tree_node_modules, "commit", "-qm", "lock")
    bindir = repo_run_tests_tree_node_modules.parent / "fakebin"
    bindir.mkdir(exist_ok=True)
    npm = bindir / "npm"
    npm.write_text("#!/bin/sh\necho ran > ran.txt\n")
    npm.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(testcmd, "resolve", lambda root=".", paths=(): spec_run_tests_tree_node_modules("npm test"))

    def boom(*a, **k):
        raise OSError("no symlinks")
    monkeypatch.setattr(os, "symlink", boom)
    run_tests.main(ARGS)
    assert "node_modules missing" not in capsys.readouterr().err
    assert "node_modules missing" not in (repo_run_tests_tree_node_modules / ".superlite/test-summary.json").read_text()

def test_trees_clean_keeps_root_node_modules(repo_run_tests_tree_node_modules):
    assert run_tests.main(ARGS) == 0
    trees.clean(repo_run_tests_tree_node_modules)
    assert (repo_run_tests_tree_node_modules / "node_modules" / "marker.txt").read_text() == "root"

def test_usage_error_shape(tmp_path, capsys):
    a = argparse.Namespace(summary=str(tmp_path / "s.json"), run_id=None)
    assert run_tests.usage_error(a, "fast", "boom") == 2
    cap = capsys.readouterr()
    assert cap.err.strip() == "run_tests: boom"
    assert cap.out.strip() == "0 0 0 0.0"
    assert json.loads(Path(a.summary).read_text())["error"] == "boom"

@pytest.mark.skipif(os.name == "nt", reason="posix symlinks")
def test_symlink_loop_in_tree_is_replaced(repo_run_tests_tree_node_modules):
    tree = repo_run_tests_tree_node_modules / "tree"
    tree.mkdir()
    os.symlink("node_modules", tree / "node_modules")  # points at itself
    assert run_tests.link_node_modules(repo_run_tests_tree_node_modules, tree, {"setup": ""}) is True
    assert (tree / "node_modules" / "marker.txt").read_text() == "root"
    assert (repo_run_tests_tree_node_modules / "node_modules" / "marker.txt").read_text() == "root"


# ---- test_run_tests_tree_paths
# run_tests --task: .superlite/ paths in the test command resolve against the project root, not the tree (GitHub #49).
def reset_cmd(tmp_path, cmd):
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": cmd, "test_file": cmd}), encoding="utf-8")

def test_superlite_script_resolves_against_root(tmp_path):
    plan = setup(tmp_path)
    (tmp_path / ".superlite" / "xctest.sh").write_text(f"echo '{OUT}'\n", encoding="utf-8")
    reset_cmd(tmp_path, "bash .superlite/xctest.sh")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", "--task", "T1", "--plan", str(plan), cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    s = summary(tmp_path)
    assert (s["passed"], s["failed"]) == (2, 0)

def test_ordinary_relative_path_runs_in_tree(tmp_path):
    plan = setup(tmp_path)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "t.sh").write_text(f"pwd\necho '{OUT}'\n", encoding="utf-8")
    git_run_tests_plan_fallback(tmp_path, "add", "-A")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "script")
    reset_cmd(tmp_path, "bash scripts/t.sh")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", "--task", "T1", "--plan", str(plan), cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    log = (tmp_path / ".superlite" / "test-output.log").read_text(encoding="utf-8")
    assert ".superlite/trees/T1" in log.replace("\\", "/")

def space_root(tmp_path):
    root = tmp_path / "a b"
    root.mkdir()
    return root

def test_space_root_env_and_quoted_word(tmp_path):
    root = space_root(tmp_path)
    plan = setup(root)
    (root / ".superlite" / "xctest.sh").write_text(f"echo \"$MARK\" 1>&2\necho '{OUT}'\n", encoding="utf-8")
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps({
        "language": "swift", "test": 'bash ".superlite/xctest.sh"', "test_file": 'bash ".superlite/xctest.sh"',
        "env": {"MARK": ".superlite/x"}}), encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", "--task", "T1", "--plan", str(plan), cwd=root)
    assert cp.returncode == 0, cp.both
    assert summary(root)["passed"] == 2
    log = (root / ".superlite" / "test-output.log").read_text(encoding="utf-8")
    assert f"{root}/.superlite/x".replace("\\", "/") in log.replace("\\", "/")
    assert "'" not in log.split("\n")[0]

def test_junit_written_relative_to_tree_is_read(tmp_path):
    plan = setup(tmp_path)
    xml = ('<testsuite tests="7" failures="0" errors="0" skipped="0">'
           + "".join(f'<testcase classname="c" name="t{i}"/>' for i in range(7)) + "</testsuite>")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "t.sh").write_text(f"mkdir -p .superlite\ncat > .superlite/junit.xml <<'EOF'\n{xml}\nEOF\necho '{OUT}'\n", encoding="utf-8")
    git_run_tests_plan_fallback(tmp_path, "add", "-A")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "script")
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({
        "language": "swift", "test": "bash scripts/t.sh", "test_file": "bash scripts/t.sh", "junit": ".superlite/junit.xml"}), encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/a.c", "--task", "T1", "--plan", str(plan), cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["passed"] == 7


# ---- test_run_tests_tree_siblings_1179
# #1179: a task tree keeps at base a file a running sibling is shown to edit: its fleet report files and files its plan text names.
REPORT = {"label": "T3", "files": ["tests/test_api.py"]}

def setup_run_tests_tree_siblings_1179(tmp_path, t2_text="", t3_text="", report=True, t3_owns="src/api.py", t2_owns="src/b.py"):
    for f in ("src/api.py", "src/b.py"):
        p = tmp_path / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("base", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    plan = make_plan_run_tests_plan_fallback(tmp_path / "docs", [{"id": "T2", "owns": t2_owns}, {"id": "T3", "owns": t3_owns}], name="p.md")
    text = plan.read_text(encoding="utf-8")
    text = text.replace(f"**Owns:** {t2_owns}\n", f"**Owns:** {t2_owns}\n{t2_text}\n").replace(f"**Owns:** {t3_owns}\n", f"**Owns:** {t3_owns}\n{t3_text}\n")
    plan.write_text(text, encoding="utf-8")
    reports = tmp_path / ".superlite/fleet/reports"
    reports.mkdir(parents=True)
    if report:
        (reports / "r1.json").write_text(json.dumps(REPORT), encoding="utf-8")
    git_run_tests_plan_fallback(tmp_path, "init", "-q")
    git_run_tests_plan_fallback(tmp_path, "add", "-A")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "init")
    return plan

def overlay_run_tests_tree_siblings_1179(tmp_path, plan, monkeypatch, reports=True):
    monkeypatch.chdir(tmp_path)
    info = nt.parse_plan(str(plan))
    ledger = tmp_path / ".superlite" / "l.md"
    if reports:
        rt.add_report_owns(info, rt.ct.committed_tasks(str(ledger)), rt.Path(".superlite"))
    return rt.fast_overlay(".", "T2", info, str(ledger))

def test_report_files_count_as_owns(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_siblings_1179(tmp_path)
    monkeypatch.chdir(tmp_path)
    info = nt.parse_plan(str(plan))
    rt.add_report_owns(info, set(), rt.Path(".superlite"))
    assert info["T3"]["owns"][-1] == "tests/test_api.py"
    assert "tests/test_api.py" not in info["T2"]["owns"]

def test_committed_task_report_adds_nothing(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_siblings_1179(tmp_path)
    monkeypatch.chdir(tmp_path)
    info = nt.parse_plan(str(plan))
    before = list(info["T3"]["owns"])
    rt.add_report_owns(info, {"T3"}, rt.Path(".superlite"))
    assert info["T3"]["owns"] == before

def test_fast_overlay_holds_reported_file_of_unfinished_sibling(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_siblings_1179(tmp_path)
    change(tmp_path, "src/api.py", "tests/test_api.py", "src/b.py")
    assert overlay_run_tests_tree_siblings_1179(tmp_path, plan, monkeypatch) == (["src/b.py"], {"src/api.py": ["T3"], "tests/test_api.py": ["T3"]})

def test_fast_overlay_holds_file_named_by_started_sibling(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_siblings_1179(tmp_path, t3_text="Edit tests/test_api.py too.", report=False)
    change(tmp_path, "src/api.py", "tests/test_api.py")
    got = overlay_run_tests_tree_siblings_1179(tmp_path, plan, monkeypatch)
    assert got == ([], {"src/api.py": ["T3"], "tests/test_api.py": ["T3"]}), got

def test_named_file_of_unstarted_sibling_is_overlaid(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_siblings_1179(tmp_path, t3_text="Edit tests/test_api.py too.", report=False)
    change(tmp_path, "tests/test_api.py")
    assert overlay_run_tests_tree_siblings_1179(tmp_path, plan, monkeypatch) == (["tests/test_api.py"], {})

def test_named_file_the_task_names_too_is_overlaid(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_siblings_1179(tmp_path, t2_text="Touch tests/test_api.py.", t3_text="Edit tests/test_api.py too.", report=False)
    change(tmp_path, "src/api.py", "tests/test_api.py")
    got = overlay_run_tests_tree_siblings_1179(tmp_path, plan, monkeypatch)
    assert got == (["tests/test_api.py"], {"src/api.py": ["T3"]}), got

def test_shared_reported_file_pulls_sibling_whole(tmp_path, monkeypatch, capsys):
    plan = setup_run_tests_tree_siblings_1179(tmp_path, t2_owns="src/b.py, tests/test_api.py")
    change(tmp_path, "src/api.py", "tests/test_api.py")
    got = overlay_run_tests_tree_siblings_1179(tmp_path, plan, monkeypatch)
    assert got == (["src/api.py", "tests/test_api.py"], {}), got
    assert "T2's tree takes T3 whole: it shares tests/test_api.py" in capsys.readouterr().err

def test_fast_run_names_reported_and_named_files(tmp_path):
    plan = setup_run_tests_tree_siblings_1179(tmp_path)
    swift(tmp_path)
    change(tmp_path, "src/api.py", "tests/test_api.py")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/b.py", "--task", "T2", "--plan", plan, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert "; kept at base: 2 files of unfinished T3" in cp.err
    assert not (tmp_path / ".superlite/trees/T2/tests/test_api.py").exists()
    assert (tmp_path / ".superlite/trees/T2/src/api.py").read_text(encoding="utf-8") == "base"


# ---- test_run_tests_tree_whole_sibling_635
# A task tree takes a sibling that co-owns a changed file whole (#635).
def setup_run_tests_tree_whole_sibling_635(tmp_path, owns, files=("src/s.py", "src/n.py", "src/b.py", "src/a.py", "src/c.py")):
    for f in files:
        p = tmp_path / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("base", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    plan = make_plan_run_tests_plan_fallback(tmp_path / "docs", [{"id": t, "owns": o} for t, o in owns], name="p.md")
    (tmp_path / ".superlite").mkdir()
    git_run_tests_plan_fallback(tmp_path, "init", "-q")
    git_run_tests_plan_fallback(tmp_path, "add", "-A")
    git_run_tests_plan_fallback(tmp_path, "commit", "-q", "-m", "init")
    return plan

def change_run_tests_tree_whole_sibling_635(tmp_path, *names):
    for n in names:
        (tmp_path / "src" / n).write_text("new", encoding="utf-8")

def ledger_run_tests_tree_whole_sibling_635(tmp_path):
    return tmp_path / ".superlite" / "l.md"

def test_shared_file_pulls_the_sibling_whole(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_whole_sibling_635(tmp_path, [("T1", "src/s.py, src/n.py"), ("T2", "src/s.py, src/b.py")], files=("src/s.py", "src/b.py"))
    change_run_tests_tree_whole_sibling_635(tmp_path, "s.py", "n.py")
    assert call(tmp_path, plan, ledger_run_tests_tree_whole_sibling_635(tmp_path), monkeypatch) == (["src/n.py", "src/s.py"], {})

def test_unshared_sibling_stays_held(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_whole_sibling_635(tmp_path, [("T1", "src/s.py, src/n.py"), ("T2", "src/s.py, src/b.py"), ("T3", "src/a.py")])
    change_run_tests_tree_whole_sibling_635(tmp_path, "s.py", "n.py", "a.py")
    assert call(tmp_path, plan, ledger_run_tests_tree_whole_sibling_635(tmp_path), monkeypatch) == (["src/n.py", "src/s.py"], {"src/a.py": ["T3"]})

def test_pull_is_transitive(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_whole_sibling_635(tmp_path, [("T1", "src/s.py, src/n.py"), ("T3", "src/n.py, src/c.py"), ("T2", "src/s.py")])
    change_run_tests_tree_whole_sibling_635(tmp_path, "s.py", "n.py", "c.py")
    assert call(tmp_path, plan, ledger_run_tests_tree_whole_sibling_635(tmp_path), monkeypatch) == (["src/c.py", "src/n.py", "src/s.py"], {})

def test_unchanged_shared_file_pulls_nothing(tmp_path, monkeypatch):
    plan = setup_run_tests_tree_whole_sibling_635(tmp_path, [("T1", "src/s.py, src/n.py"), ("T2", "src/s.py, src/b.py")], files=("src/s.py", "src/b.py"))
    change_run_tests_tree_whole_sibling_635(tmp_path, "n.py")
    assert call(tmp_path, plan, ledger_run_tests_tree_whole_sibling_635(tmp_path), monkeypatch) == ([], {"src/n.py": ["T1"]})

def test_committed_sibling_is_not_pulled(tmp_path):
    plan = setup_run_tests_tree_whole_sibling_635(tmp_path, [("T1", "src/s.py, src/n.py"), ("T2", "src/s.py, src/b.py")])
    led = ledger_run_tests_tree_whole_sibling_635(tmp_path)
    led.write_text("- commit T1 5e9dd8b464 x\n", encoding="utf-8")
    info = nt.parse_plan(str(plan))
    assert rt.shared_siblings(["src/n.py", "src/s.py"], "T2", info, rt.ct.committed_tasks(str(led))) == {}

def test_shared_siblings_names_the_shared_path(tmp_path):
    plan = setup_run_tests_tree_whole_sibling_635(tmp_path, [("T1", "src/s.py, src/n.py"), ("T2", "src/s.py, src/b.py")])
    info = nt.parse_plan(str(plan))
    assert rt.shared_siblings(["src/n.py", "src/s.py"], "T2", info, set()) == {"T1": "src/s.py"}

def test_fast_run_names_the_pulled_sibling(tmp_path):
    plan = setup_run_tests_tree_whole_sibling_635(tmp_path, [("T1", "src/s.py, src/n.py"), ("T2", "src/s.py, src/b.py")])
    swift(tmp_path)
    change_run_tests_tree_whole_sibling_635(tmp_path, "s.py", "n.py")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "src/b.py", "--task", "T2", "--plan", plan, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert "run_tests: T2's tree takes T1 whole: it shares src/s.py" in cp.err
    assert (tmp_path / ".superlite/trees/T2/src/n.py").read_text(encoding="utf-8") == "new"

def test_full_task_tree_takes_the_pulled_files(tmp_path):
    plan = setup_run_tests_tree_whole_sibling_635(tmp_path, [("T1", "src/s.py, src/n.py"), ("T2", "src/s.py, src/b.py")])
    swift(tmp_path)
    change_run_tests_tree_whole_sibling_635(tmp_path, "s.py", "n.py", "b.py")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", "--task", "T2", "--plan", plan, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert (tmp_path / ".superlite/trees/T2/src/n.py").read_text(encoding="utf-8") == "new"
    assert (tmp_path / ".superlite/trees/T2/src/b.py").read_text(encoding="utf-8") == "new"


# ---- test_run_tests_usage_1173
# A pytest exit 4 is a usage error naming pytest's ERROR: line, not a no-result stop (#1173).
def config_run_tests_usage_1173(tmp_path, command):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    spec = {"language": "shell", "test": command, "test_file": command}
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(spec), encoding="utf-8")

def incidents_run_tests_usage_1173(tmp_path):
    f = tmp_path / ".superlite" / "incidents.jsonl"
    if not f.exists():
        return []
    rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
    return [r for r in rows if r.get("kind") == "no-result"]

def no_result_logs(tmp_path):
    return sorted((tmp_path / ".superlite").glob("no-result-*.log"))

def test_usage_line_picks_the_error_line():
    out = "\n\nno tests ran in 0.00s\nERROR: file or directory not found: tests/nope.py\n\n"
    assert run_tests.pytest_usage_line(out) == "ERROR: file or directory not found: tests/nope.py"

def test_usage_line_strips_ansi():
    assert run_tests.pytest_usage_line("\x1b[31mERROR: not found: t.py::x\x1b[0m\n") == "ERROR: not found: t.py::x"

def test_usage_line_argparse_names_the_cause():
    out = ("ERROR: usage: python -m pytest [options] [file_or_dir] [file_or_dir] [...]\n"
           "python -m pytest: error: unrecognized arguments: --bogus\n  inifile: None\n  rootdir: /x\n")
    assert run_tests.pytest_usage_line(out) == "python -m pytest: error: unrecognized arguments: --bogus"

def test_usage_line_without_error_line_is_the_last_line():
    assert run_tests.pytest_usage_line("a\nlast words\n\n") == "last words"
    assert run_tests.pytest_usage_line("") == "no output"

def test_usage_reason_shape_and_cap():
    assert run_tests.pytest_usage_reason("ERROR: not found: t.py::x\n", "/w") == "pytest usage error (exit 4): ERROR: not found: t.py::x (cwd /w)"
    long = run_tests.pytest_usage_reason("ERROR: " + "x" * 500, "/w")
    assert len(long) <= 300 and long.startswith("pytest usage error (exit 4): ERROR: xxx")
    assert len(run_tests.pytest_usage_line("ERROR: " + "x" * 500)) == 200

def test_cmd_pytest_missing_file_is_a_usage_error(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    config_run_tests_usage_1173(tmp_path, f"{sys.executable} -m pytest tests/test_nope_1173.py -q -p no:cacheprovider")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    err = summary(tmp_path)["error"]
    assert err.startswith("pytest usage error (exit 4): ERROR: file or directory not found: tests/test_nope_1173.py (cwd "), err
    assert "no tests ran" not in err
    assert incidents_run_tests_usage_1173(tmp_path) == [] and no_result_logs(tmp_path) == []
    assert "run_tests: pytest usage error (exit 4): ERROR: file or directory not found" in cp.err

def test_cmd_pytest_unknown_option_names_the_argparse_cause(tmp_path):
    (tmp_path / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    config_run_tests_usage_1173(tmp_path, f"{sys.executable} -m pytest test_a.py --bogus-1173 -q -p no:cacheprovider")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    err = summary(tmp_path)["error"]
    assert err.startswith("pytest usage error (exit 4): "), err
    assert "error: unrecognized arguments: --bogus-1173" in err
    assert incidents_run_tests_usage_1173(tmp_path) == []

def test_builtin_runner_missing_node_is_a_usage_error(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "tests/test_x.py::test_zz_1173", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    err = summary(tmp_path)["error"]
    assert err.startswith("pytest usage error (exit 4): ERROR: not found: "), err
    assert "test_zz_1173" in err
    assert incidents_run_tests_usage_1173(tmp_path) == [] and no_result_logs(tmp_path) == []

def test_non_pytest_exit_4_stays_a_no_result_stop(tmp_path):
    config_run_tests_usage_1173(tmp_path, f"{sys.executable} -c \"print('no tests ran in 0.01s'); raise SystemExit(4)\"")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 1, cp.both
    assert summary(tmp_path)["error"].startswith("no tests ran: exit 4 from `")
    (inc,) = incidents_run_tests_usage_1173(tmp_path)
    assert inc["target"].startswith("filter matched no test (runner: no tests ran in 0.01s); exit 4 from `")


# ---- test_run_tests_user_default_533
# #533: run_tests runs the user-level default through a wrapper (placement CLI) and parses the wrapped output.
PY_run_tests_user_default_533 = shlex.quote(sys.executable)

WRAP = """import subprocess, sys
open("placed.txt", "w").write(" ".join(sys.argv[1:]))
sys.stdout.write("placement: host-a\\n"); sys.stdout.flush()
sys.exit(subprocess.call(sys.argv[1:]))
"""

FAKE_XCODE = """import sys
open("placed.txt", "w").write(" ".join(sys.argv[2:]))
sys.stdout.write("placement: host-b\\n" + open(sys.argv[1]).read())
sys.exit(65)
"""

MIXED = "final class AlphaTests: XCTestCase {\n  func testA() {}\n}\nclass BetaTests: XCTestCase {\n  func testB() {}\n}\n"

def user(tmp_path, monkeypatch, data):
    p = tmp_path / "home-config" / "test-cmd.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(p))
    return p

def summary_run_tests_user_default_533(root):
    return json.loads((root / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))

def git_run_tests_user_default_533(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True, capture_output=True, text=True).stdout

def test_wrapped_python_full_and_fast(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    (proj / "tests").mkdir(parents=True)
    (proj / "pyproject.toml").write_text("[project]\nname = 'p'\n", encoding="utf-8")
    (proj / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    (proj / "wrap.py").write_text(WRAP, encoding="utf-8")
    base = f"{PY_run_tests_user_default_533} wrap.py {PY_run_tests_user_default_533} -m pytest -q -p no:cacheprovider"
    user(tmp_path, monkeypatch, {"python": {"test": base + " tests", "test_file": base + " {files}"}})
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", cwd=proj)
    assert cp.returncode == 0, cp.both
    assert summary_run_tests_user_default_533(proj)["passed"] == 1 and "pytest" in (proj / "placed.txt").read_text()
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "tests/test_a.py", cwd=proj)
    assert cp.returncode == 0, cp.both
    assert (proj / "placed.txt").read_text().endswith("tests/test_a.py")

def test_wrapped_xcodebuild_output_is_parsed(tmp_path, monkeypatch):
    proj = tmp_path / "kit"
    (proj / "Tests" / "KitTests").mkdir(parents=True)
    (proj / "Package.swift").write_text('let package = Package(name: "Kit", targets: [.testTarget(name: "KitTests")])\n', encoding="utf-8")
    (proj / "Tests" / "KitTests" / "Mixed.swift").write_text(MIXED, encoding="utf-8")
    (proj / "fake.py").write_text(FAKE_XCODE, encoding="utf-8")
    out = shlex.quote(str(FIXTURES / "xcode" / "xctest_two_suites.txt"))
    user(tmp_path, monkeypatch, {"swift": {"test": f"{PY_run_tests_user_default_533} fake.py {out}", "test_file": f"{PY_run_tests_user_default_533} fake.py {out} {{only_testing}}"}})
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "Tests/KitTests/Mixed.swift", cwd=proj)
    s = summary_run_tests_user_default_533(proj)
    assert cp.returncode == 1 and (s["passed"], s["failed"]) == (4, 1), cp.both
    assert (proj / "placed.txt").read_text() == "-only-testing:KitTests/AlphaTests -only-testing:KitTests/BetaTests"

def test_user_template_notes_get_the_run_tests_prefix(tmp_path, monkeypatch):
    proj = tmp_path / "kit"
    (proj / "Tests" / "KitTests").mkdir(parents=True)
    (proj / "Package.swift").write_text('let package = Package(name: "Kit", targets: [.testTarget(name: "KitTests")])\n', encoding="utf-8")
    (proj / "Tests" / "KitTests" / "Helpers.swift").write_text("import XCTest\n", encoding="utf-8")
    user(tmp_path, monkeypatch, {"swift": {"test": f"{PY_run_tests_user_default_533} -c pass", "test_file": f"{PY_run_tests_user_default_533} -c pass {{only_testing}}"}})
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "Tests/KitTests/Helpers.swift", cwd=proj)
    assert "run_tests: Tests/KitTests/Helpers.swift declares no test suite" in cp.err

PLAN_run_tests_user_default_533 = "# P\n\n## Section A\n\n### T1 first\n**Owns:** src/a.py\n**Produces:** x\n\n### T2 second\n**Owns:** src/b.py\n**Produces:** y\n"

def test_task_tree_runs_the_user_command(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    git_run_tests_user_default_533(repo, "init", "-q")
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "exclude").write_text(".superlite/\n")
    (repo / "Package.swift").write_text("// swift-tools-version:5.9\n")
    (repo / "src" / "a.py").write_text("A = 1\n")
    (repo / "src" / "b.py").write_text("B = 1\n")
    (repo / "plan.md").write_text(PLAN_run_tests_user_default_533)
    git_run_tests_user_default_533(repo, "add", ".")
    git_run_tests_user_default_533(repo, "commit", "-qm", "base")
    (repo / "src" / "a.py").write_text("A = (\n")  # a sibling's half edit stays out of T2's tree
    cmd = (f"{PY_run_tests_user_default_533} -c \"import src.a, src.b; open('ran-here.txt','w').write('x'); "
           "print('Executed 1 test, with 0 failures (0 unexpected) in 0.001 (0.002) seconds')\"")
    user(tmp_path, monkeypatch, {"swift": {"test": cmd, "test_file": cmd}})
    monkeypatch.chdir(repo)
    rc = run_tests.main(["--fast", "src/b.py", "--task", "T2", "--plan", "plan.md", "--summary", ".superlite/test-summary.json",
                         "--log", ".superlite/incidents.jsonl", "--ledger", ".superlite/progress.md"])
    assert rc == 0
    assert (repo / ".superlite" / "trees" / "T2" / "ran-here.txt").exists() and not (repo / "ran-here.txt").exists()
    assert summary_run_tests_user_default_533(repo)["passed"] == 1

def test_placeholder_refusal_names_the_user_entry(tmp_path, monkeypatch):
    proj = tmp_path / "py"
    (proj / "tests").mkdir(parents=True)
    git_run_tests_user_default_533(proj, "init", "-q")
    (proj / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    (proj / "tests" / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    p = user(tmp_path, monkeypatch, {"python": {"test": "pytest", "test_file": "pytest {only_testing}"}})
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--fast", "tests/test_a.py", cwd=proj)
    assert cp.returncode == 2, cp.both
    assert 'the "python" entry of ' in cp.err and "delete that entry" in cp.err
    spec = {"python": False, "source": "user", "language": "python", "origin": str(p), "command": "pytest"}
    assert run_tests.placeholder_line(proj, spec) is not None


# ---- test_run_tests_wait
# run_tests --wait PATH waits on exactly one run; --background prints the wait line.
PASS_run_tests_wait = '<testsuites><testsuite name="s"><testcase classname="T.a" name="ok" time="0.01"></testcase></testsuite></testsuites>'

FAIL = '<testsuites><testsuite name="s"><testcase classname="T.b" name="bad" time="0.01"><failure message="boom">x</failure></testcase></testsuite></testsuites>'

RUNNER_run_tests_wait = """import sys, pathlib
n = pathlib.Path("count"); k = int(n.read_text()) if n.exists() else 0; n.write_text(str(k + 1))
src = "pass.xml" if k == 0 else "fail.xml"
pathlib.Path(sys.argv[1]).write_text(open(src).read())
"""

def setup_run_tests_wait(tmp_path):
    (tmp_path / "pass.xml").write_text(PASS_run_tests_wait, encoding="utf-8")
    (tmp_path / "fail.xml").write_text(FAIL, encoding="utf-8")
    (tmp_path / "runner.py").write_text(RUNNER_run_tests_wait, encoding="utf-8")
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    cmd = f"{sys.executable} runner.py {{junit}}"
    (sl / "test-cmd.json").write_text(json.dumps({"language": "python", "test": cmd, "test_file": cmd, "junit": "{junit}", "setup": ""}), encoding="utf-8")

def start(tmp_path):
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--full", "--background", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    lines = cp.out.splitlines()
    return lines, lines[0].split("summary: ", 1)[1]

def test_wait_path_returns_that_run_only(tmp_path):
    setup_run_tests_wait(tmp_path)
    _, a = start(tmp_path)
    ca = run_run_tests_plan_fallback(RUN_TESTS, "--wait", a, "--timeout", "60", cwd=tmp_path)  # run A finishes first: counter 0 = pass
    _, b = start(tmp_path)
    cb = run_run_tests_plan_fallback(RUN_TESTS, "--wait", b, "--timeout", "60", cwd=tmp_path)
    ca2 = run_run_tests_plan_fallback(RUN_TESTS, "--wait", a, "--timeout", "60", cwd=tmp_path)
    assert ca.returncode == 0 and json.loads(ca.out)["passed"] == 1, ca.both
    assert cb.returncode == 1 and json.loads(cb.out)["failed"] == 1, cb.both
    assert ca2.returncode == 0, ca2.both

def test_background_prints_wait_line(tmp_path):
    setup_run_tests_wait(tmp_path)
    lines, path = start(tmp_path)
    assert len(lines) == 3
    assert "$SL" not in lines[-1]
    assert lines[-1].startswith("wait: ") and not lines[-1].startswith("wait: bash ") and lines[-1].endswith(f"run_tests --wait {path}")
    assert str((SCRIPTS / "sl").resolve()) in lines[-1].replace('"', "")
    assert Path(path).is_absolute()

def test_bare_wait_uses_pointer(tmp_path):
    setup_run_tests_wait(tmp_path)
    start(tmp_path)
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--timeout", "60", "--wait", cwd=tmp_path)
    assert cp.returncode == 0 and json.loads(cp.out)["passed"] == 1, cp.both

def test_wait_missing_path_fails_fast(tmp_path):
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--wait", "/nope.json", "--timeout", "1", cwd=tmp_path)
    assert cp.returncode == 2 and "no such summary" in cp.err

def test_prompts_say_wait_path():
    files = ["implementer", "implementer-haiku", "implementer-opus", "fixer-sonnet", "fixer-sonnet-high", "fixer-opus", "package-reviewer"]
    paths = [ROOT_run_tests_record_1176 / "agents" / f"{f}.md" for f in files] + [ROOT_run_tests_record_1176 / "skills" / "subagent-driven-development" / "fixing.md"]
    for p in paths:
        text = p.read_text(encoding="utf-8")
        assert "--wait" in text, p
        assert not re.search(r"--wait(`|\s*\n)", text), p

def test_wait_half_written_summary_retries(tmp_path):
    import subprocess
    import time
    p = tmp_path / "s.json"
    p.write_text('{"passed": ', encoding="utf-8")
    proc = subprocess.Popen([sys.executable, str(ENTRY), RUN_TESTS, "--wait", str(p), "--timeout", "30"], cwd=tmp_path,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(1.0)
    assert proc.poll() is None  # still retrying, not crashed
    p.write_text('{"passed": 1, "failed": 0, "skipped": 0}', encoding="utf-8")
    out, err = proc.communicate(timeout=30)
    assert proc.returncode == 0 and json.loads(out)["passed"] == 1, err

def test_wait_relative_path_uses_cwd(tmp_path):
    (tmp_path / "s.json").write_text('{"passed": 0, "failed": 1, "skipped": 0}', encoding="utf-8")
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--wait", "s.json", "--timeout", "5", cwd=tmp_path)
    assert cp.returncode == 1, cp.both

def test_wait_before_other_flag_parses(tmp_path):
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--wait", "--timeout", "1", cwd=tmp_path)  # bare wait, no pointer
    assert cp.returncode == 2 and "no background run" in cp.err, cp.both


# ---- test_run_tests_wait_cue
# #286: run_tests --background prints a do-not-end cue, then the wait line last.
CUE = ("next: tests still running; run the wait line below now, in the foreground "
       "(never as a background command), and do not end your turn until it reports.")

def test_cue_text():
    assert run_tests.WAIT_CUE == CUE

def test_background_prints_cue_then_wait_last(tmp_path):
    setup_run_tests_wait(tmp_path)
    lines, path = start(tmp_path)
    assert lines == [f"summary: {path}", CUE, run_tests.wait_line(path)]
    assert lines[-1].startswith("wait: ") and lines[-1].endswith(f"run_tests --wait {path}")
    done = run_run_tests_plan_fallback(RUN_TESTS, "--wait", path, "--timeout", "60", cwd=tmp_path)
    assert done.returncode == 0, done.both

def test_docstring_names_the_cue():
    doc = " ".join(run_tests.__doc__.split())
    assert "a `next:` line (run the wait line now, in the foreground; do not end your turn until it reports) and, last, the `wait:` line" in doc


# ---- test_run_tests_wait_line
# run_tests --wait ends with a summary line, takes a last look at the deadline, and a leftover child cannot hold a run (#382).
SCRIPTS_run_tests_wait_line = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

RUN_TESTS_run_tests_wait_line = "run_tests"

def rt_run_tests_wait_line(cwd, *args, timeout=120):
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_wait_line, *args], cwd=cwd, capture_output=True, text=True, timeout=timeout)

def live_run_pointer(root, summary):
    """What a just-started background run has before its meta: a pointer naming the summary (#1593 keeps waiting)."""
    ptr = run_tests.pointer_path(root / ".superlite" / "test-summary.json")
    ptr.parent.mkdir(exist_ok=True)
    ptr.write_text(json.dumps({"id": "x", "summary": str(summary)}), encoding="utf-8")

def last_line(text):
    return [ln for ln in text.splitlines() if ln.strip()][-1]

def test_summary_line_examples():
    assert run_tests.summary_line({"passed": 5022, "failed": 0, "skipped": 0, "mode": "full"}) == "tests (full): 5022 passed, 0 failed"
    assert run_tests.summary_line({"passed": 3, "failed": 1, "skipped": 2, "mode": "fast"}) == "tests (fast): 3 passed, 1 failed, 2 skipped"
    assert (run_tests.summary_line({"passed": 0, "failed": 1, "skipped": 0, "mode": "full", "error": "run_tests crashed: X"})
            == "tests (full): 0 passed, 1 failed; error: run_tests crashed: X")
    assert run_tests.summary_line({"passed": 1, "failed": 0, "skipped": 0}) == "tests: 1 passed, 0 failed"

def test_wait_prints_the_line_last(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"passed": 5022, "failed": 0, "skipped": 0, "mode": "full"}), encoding="utf-8")
    r = rt_run_tests_wait_line(tmp_path, "--wait", str(p), "--timeout", "5")
    assert r.returncode == 0
    assert json.loads(r.stdout)["passed"] == 5022
    assert last_line(r.stderr) == "tests (full): 5022 passed, 0 failed"
    p.write_text(json.dumps({"passed": 1, "failed": 2, "skipped": 0, "mode": "fast"}), encoding="utf-8")
    r = rt_run_tests_wait_line(tmp_path, "--wait", str(p), "--timeout", "5")
    assert r.returncode == 1
    assert last_line(r.stderr) == "tests (fast): 1 passed, 2 failed"

def test_wait_last_look_at_the_deadline(tmp_path, monkeypatch):
    p = tmp_path / "s.json"
    monkeypatch.chdir(tmp_path)
    live_run_pointer(tmp_path, p)

    def late(mine):
        p.write_text(json.dumps({"passed": 1, "failed": 0, "skipped": 0, "mode": "fast"}), encoding="utf-8")
        return None

    monkeypatch.setattr(run_tests, "pid_gone", late)
    assert run_tests.main(["--wait", str(p), "--timeout", "0"]) == 0

def test_timeout_names_the_rerun(tmp_path):
    p = tmp_path / "s.json"
    p.with_suffix(".pid").write_text(str(os.getpid()), encoding="utf-8")
    r = rt_run_tests_wait_line(tmp_path, "--wait", str(p), "--timeout", "0.5")
    assert r.returncode == 2
    assert f"run_tests: timed out waiting for {p}; log {p.with_suffix('.log')}" in r.stderr
    line = last_line(r.stderr)
    assert line.startswith(f"tests: no result yet after 0.5 s (pid {os.getpid()} still running); run again: ")
    assert line.endswith(f" run_tests --wait {p}")
    p.with_suffix(".pid").unlink()
    live_run_pointer(tmp_path, p)
    r = rt_run_tests_wait_line(tmp_path, "--wait", str(p), "--timeout", "0.5")
    assert r.returncode == 2
    line = last_line(r.stderr)
    assert line.startswith("tests: no result yet after 0.5 s; run again: ") and "(pid" not in line

@pytest.mark.skipif(os.name == "nt", reason="POSIX shell")
def test_leftover_child_does_not_hold_the_run(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "other", "test": "sh -c '(sleep 20 &) ; echo 1 passed'"}), encoding="utf-8")
    t0 = time.monotonic()
    r = rt_run_tests_wait_line(tmp_path, "--full")
    assert r.returncode == 0, r.stderr
    assert time.monotonic() - t0 < 10
    assert json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))["passed"] == 1

def test_run_captured_returns_code_and_output():
    r = run_tests.run_captured([sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"])
    assert (r.returncode, r.stdout, r.stderr) == (3, "out\n", "err\n")

def test_default_wait_is_540():
    assert run_tests.DEFAULT_WAIT == 540.0

@pytest.mark.skipif(os.name == "nt", reason="POSIX pid probe")
def test_timeout_does_not_claim_a_dead_pid_runs(tmp_path):
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    p = tmp_path / "s.json"
    p.with_suffix(".pid").write_text(str(dead.pid), encoding="utf-8")
    r = rt_run_tests_wait_line(tmp_path, "--wait", str(p), "--timeout", "0.5")
    assert r.returncode == 1 and "ended without a summary" in r.stderr and "still running" not in r.stderr
    assert run_tests.pid_alive(p) is False
    p.with_suffix(".pid").write_text(str(os.getpid()), encoding="utf-8")
    assert run_tests.pid_alive(p) is True


# ---- test_run_tests_wait_missing_1593
# #1593: `run_tests --wait PATH` ends at once when PATH is a summary no run writes.
HERE_run_tests_wait_missing_1593 = TESTS_SCRIPTS

SCRIPTS_run_tests_wait_missing_1593 = HERE_run_tests_wait_missing_1593.parents[1] / "skills" / "subagent-driven-development" / "scripts"

def run_run_tests_wait_missing_1593(*args, cwd=None, timeout=120):
    env = {k: v for k, v in os.environ.items() if k != "SUPERLITE_SL"}
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *map(str, args)],
                          capture_output=True, text=True, cwd=cwd, env=env, encoding="utf-8", timeout=timeout)

def test_missing_path_fails_fast(tmp_path):
    p = tmp_path / "nope.json"
    t0 = time.monotonic()
    r = run_run_tests_wait_missing_1593("--wait", p, "--timeout", "30", cwd=tmp_path)
    assert r.returncode == 2
    assert time.monotonic() - t0 < 5
    assert "run_tests: no such summary: " in r.stderr and str(p) in r.stderr and "(no run writes it)" in r.stderr

def test_missing_folder_fails_fast(tmp_path):
    p = tmp_path / "gone" / "s.json"
    r = run_run_tests_wait_missing_1593("--wait", p, "--timeout", "30", cwd=tmp_path)
    assert r.returncode == 2
    assert "run_tests: no such summary: " in r.stderr and str(p) in r.stderr and "(no run writes it)" in r.stderr

def test_meta_beside_keeps_waiting(tmp_path):
    (tmp_path / "s.meta").write_text("{}\n", encoding="utf-8")
    r = run_run_tests_wait_missing_1593("--wait", tmp_path / "s.json", "--timeout", "1", cwd=tmp_path)
    assert "no such summary" not in r.stderr
    assert "no result yet" in r.stderr + r.stdout

def test_pid_beside_keeps_waiting(tmp_path):
    sleeper = subprocess.Popen(["sleep", "30"])
    try:
        (tmp_path / "s.pid").write_text(f"{sleeper.pid}\n", encoding="utf-8")
        r = run_run_tests_wait_missing_1593("--wait", tmp_path / "s.json", "--timeout", "1", cwd=tmp_path)
        assert "no such summary" not in r.stderr
        assert "no result yet" in r.stderr + r.stdout
    finally:
        sleeper.kill()
        sleeper.wait()

def test_pointer_names_path_keeps_waiting(tmp_path):
    proj = tmp_path / "proj"
    sd = proj / ".superlite"
    sd.mkdir(parents=True)
    target = tmp_path / "elsewhere" / "run.json"
    rt.pointer_path(sd / "test-summary.json").write_text(
        json.dumps({"id": "x", "summary": str(target)}), encoding="utf-8")
    r = run_run_tests_wait_missing_1593("--wait", target, "--timeout", "1", cwd=proj)
    assert "no such summary" not in r.stderr
    assert "no result yet" in r.stderr + r.stdout

def test_existing_summary_unchanged(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"passed": 3, "failed": 0, "skipped": 0, "task": "T1", "mode": "fast"}), encoding="utf-8")
    r = run_run_tests_wait_missing_1593("--wait", p, "--timeout", "5", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert "tests (" in r.stdout + r.stderr

def test_atomic_write_uses_jsonfile(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(rt.jsonfile, "write_atomic", lambda *a, **k: calls.append((a, k)))
    p = tmp_path / "a.txt"
    rt.atomic_write(p, "x")
    assert calls == [((p, "x"), {})]

# F-T3-4..8: --remote and task cmd= fixes of the run_tests selection batch (b506)
FAKE_MAXAPP_run_tests_wait_missing_1593 = '#!/bin/sh\nfor a in "$@"; do printf \'%s\\n\' "$a" >> "$MAXAPP_ARGS"; last=$a; done\nsh -c "$last"\n'

ZERO_run_tests_wait_missing_1593 = "echo 'Executed 0 tests, with 0 failures (0 unexpected) in 0.0 (0.0) seconds'; exit 1"

PASSED_RED = "echo '3 passed'; exit 1"

def proj_run(proj, *args, path=None, timeout=120):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(proj / "home"), SUPERLITE_SHIP_TOOL="maxapp", PYTHONIOENCODING="utf-8", MAXAPP_ARGS=str(proj / "maxapp.args"))
    if path:
        env["PATH"] = f"{path}{os.pathsep}{env['PATH']}"
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *map(str, args)],
                          capture_output=True, text=True, cwd=proj, env=env, encoding="utf-8", timeout=timeout)

def fake_maxapp_run_tests_wait_missing_1593(proj):
    d = proj / "bin"
    d.mkdir(exist_ok=True)
    f = d / "maxapp"
    f.write_text(FAKE_MAXAPP_run_tests_wait_missing_1593, encoding="utf-8")
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    return d

def plan_project(proj, cmd, config):
    sl = proj / ".superlite"
    sl.mkdir(exist_ok=True)
    (sl / "test-cmd.json").write_text(json.dumps(config), encoding="utf-8")
    (sl / "plan.md").write_text(f"# Plan\n\n### T1 a\n**Owns:** x.py\n**Tests:** fast cmd={cmd}\n", encoding="utf-8")

def ledger_tests(proj):
    p = proj / ".superlite" / "progress.md"
    return [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.startswith("- tests")] if p.exists() else []

@pytest.mark.parametrize("config", [
    {"language": "typescript", "test": "vitest run"},
    {"language": "swift", "test": "xcodebuild test {only_testing}"},
])
def test_remote_background_skips_default_runner_gates(tmp_path, config):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(config), encoding="utf-8")
    (tmp_path / "package.json").write_text(json.dumps({"devDependencies": {"vitest": "1"}}), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=env, check=True)  # has_swift reads the git tree
    fg = proj_run(tmp_path, "--remote", "echo '3 passed'")
    assert fg.returncode == 0, fg.stderr
    bg = proj_run(tmp_path, "--remote", "echo '3 passed'", "--background")
    assert bg.returncode == 0, bg.stderr
    path = re.search(r"^summary: (.+)$", bg.stdout, re.M).group(1)
    w = proj_run(tmp_path, "--wait", path)
    assert w.returncode == 0, w.stderr + w.stdout

def test_remote_wrap_keeps_prefix_assignment():
    assert rt.remote_wrap("MODE='hello world' maxapp remote --kind file 'vitest run {files}'", "bun run x") == \
        "MODE='hello world' maxapp remote --kind file 'bun run x'"
    assert rt.remote_wrap("maxapp remote 'a'", "b c") == "maxapp remote 'b c'"

def test_task_cmd_remote_prefix_assignment_reaches_maxapp(tmp_path):
    plan_project(tmp_path, "echo $MODE > mode.txt", {"language": "python", "test": "MODE='hello world' maxapp remote 'pytest'"})
    cp = proj_run(tmp_path, "--task", "T1", "--plan", ".superlite/plan.md", path=fake_maxapp_run_tests_wait_missing_1593(tmp_path))
    assert cp.returncode == 0, cp.stderr
    assert (tmp_path / "mode.txt").read_text(encoding="utf-8").strip() == "hello world"

@pytest.mark.parametrize("cmd", [ZERO_run_tests_wait_missing_1593, "echo 'Executed 0 tests, with 0 failures'"])
def test_remote_zero_total_stops_foreground(tmp_path, cmd):
    (tmp_path / ".superlite").mkdir()
    cp = proj_run(tmp_path, "--remote", cmd)
    assert cp.returncode == 1, cp.stderr
    data = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert data["error"].startswith("no tests ran:") and data["failed"] == 0
    assert ledger_tests(tmp_path) == []
    assert not (tmp_path / ".superlite" / "incidents.jsonl").exists()

def test_remote_zero_total_stops_background_and_wait(tmp_path):
    (tmp_path / ".superlite").mkdir()
    bg = proj_run(tmp_path, "--remote", ZERO_run_tests_wait_missing_1593, "--background")
    path = re.search(r"^summary: (.+)$", bg.stdout, re.M).group(1)
    w = proj_run(tmp_path, "--wait", path)
    assert w.returncode == 1, w.stderr + w.stdout
    assert json.loads(Path(path).read_text(encoding="utf-8"))["error"].startswith("no tests ran:")
    assert ledger_tests(tmp_path) == []

def test_remote_counted_red_exit_keeps_synthesized_failure(tmp_path):
    (tmp_path / ".superlite").mkdir()
    cp = proj_run(tmp_path, "--remote", PASSED_RED)
    assert cp.returncode == 1
    assert re.match(r"^- tests remote passed=3 failed=1 skipped=0 ", ledger_tests(tmp_path)[-1])

def test_paths_not_run_compared_before_remote_wrap(tmp_path):
    plan_project(tmp_path, "sh tests/a.sh", {"language": "typescript", "test": "maxapp remote 'vitest run'", "test_file": "maxapp remote --kind file 'vitest run {files}'"})
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a.sh").write_text("exit 0\n", encoding="utf-8")
    cp = proj_run(tmp_path, "--fast", "tests/a.sh", "tests/b.sh", "--task", "T1", "--plan", ".superlite/plan.md", path=fake_maxapp_run_tests_wait_missing_1593(tmp_path))
    assert "run_tests: --fast paths not run: tests/b.sh (T1's" in cp.stderr, cp.stderr
    data = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert data["paths_not_run"] == ["tests/b.sh"]

@pytest.mark.parametrize("spelling", ["src/index.ts", "./src/index.ts", "ABS"])
def test_fast_spellings_find_the_same_importers(tmp_path, monkeypatch, spelling):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "typescript", "test": "vitest run"}), encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "index.ts").write_text("export const x = 1\n", encoding="utf-8")
    (tmp_path / "test").mkdir()
    (tmp_path / "test" / "index.test.ts").write_text("import { x } from '../src/index'\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    arg = str(tmp_path / "src" / "index.ts") if spelling == "ABS" else spelling
    assert rt.expand_fast_paths([arg]) == ["test/index.test.ts"]
    assert rt.expand_fast_paths(["nope/x.ts"]) == ["nope/x.ts"]


# ---- test_run_tests_wait_newest_507
# run_tests --wait on an earlier run of a task takes the task's newest run (#507).
COUNT = "sh -c 'n=$(cat n 2>/dev/null || echo 0); n=$((n+1)); echo $n > n; echo \"$n passed\"'"

def bg_run_tests_wait_newest_507(tmp_path, *extra):
    r = run_run_tests_plan_fallback(RUN_TESTS_run_tests_limit_489, "--full", "--background", *extra, cwd=tmp_path)
    assert r.returncode == 0, r.both
    path = data_path(r.out)
    w = run_run_tests_plan_fallback(RUN_TESTS_run_tests_limit_489, "--wait", path, "--timeout", "60", cwd=tmp_path)
    assert w.returncode == 0, w.both
    return path

def test_wait_earlier_run_takes_newest(tmp_path):
    project_run_tests_limit_489(tmp_path, COUNT)
    first = bg_run_tests_wait_newest_507(tmp_path, "--task", "T1")
    time.sleep(1.1)
    bg_run_tests_wait_newest_507(tmp_path, "--task", "T1")
    w = run_run_tests_plan_fallback(RUN_TESTS_run_tests_limit_489, "--wait", first, "--timeout", "60", cwd=tmp_path)
    assert json.loads(w.out)["passed"] == 2
    assert "is an earlier run of T1; waiting on its newest run" in w.err

def test_wait_other_task_unchanged(tmp_path):
    project_run_tests_limit_489(tmp_path, COUNT)
    a = bg_run_tests_wait_newest_507(tmp_path, "--task", "T1")
    time.sleep(1.1)
    bg_run_tests_wait_newest_507(tmp_path, "--task", "T2")
    w = run_run_tests_plan_fallback(RUN_TESTS_run_tests_limit_489, "--wait", a, "--timeout", "60", cwd=tmp_path)
    assert json.loads(w.out)["passed"] == 1
    assert "earlier run" not in w.err

def test_wait_without_task_unchanged(tmp_path):
    project_run_tests_limit_489(tmp_path, COUNT)
    a = bg_run_tests_wait_newest_507(tmp_path)
    time.sleep(1.1)
    bg_run_tests_wait_newest_507(tmp_path)
    w = run_run_tests_plan_fallback(RUN_TESTS_run_tests_limit_489, "--wait", a, "--timeout", "60", cwd=tmp_path)
    assert json.loads(w.out)["passed"] == 1
    assert "earlier run" not in w.err


# ---- test_run_tests_wait_subdir_1069
# A bare run_tests --wait finds the tree's pointer from a subfolder (#1069).
def test_bare_wait_from_subfolder(tmp_path):
    setup_run_tests_wait(tmp_path)
    _, a = start(tmp_path)
    assert run_run_tests_plan_fallback(RUN_TESTS, "--wait", a, "--timeout", "60", cwd=tmp_path).returncode == 0
    sub = tmp_path / "sub"
    sub.mkdir()
    cp = run_run_tests_plan_fallback(RUN_TESTS, "--wait", "--timeout", "60", cwd=sub)
    assert cp.returncode == 0, cp.both
    assert "tests (full): 1 passed" in cp.err, cp.both


# ---- test_run_tests_wait_timeout_823
# run_tests --wait without --timeout waits as long as the run is predicted to need, and says why it stopped (#823).
SCRIPTS_run_tests_wait_timeout_823 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

def test_call_cap_values():
    assert run_tests.call_cap({}) == 540.0
    assert run_tests.call_cap({"BASH_MAX_TIMEOUT_MS": "1800000"}) == 1740.0
    assert run_tests.call_cap({"BASH_MAX_TIMEOUT_MS": "90000"}) == 45.0
    for bad in ("abc", "0", "-5"):
        assert run_tests.call_cap({"BASH_MAX_TIMEOUT_MS": bad}) == 540.0

def test_wait_seconds_examples():
    ws = run_tests.wait_seconds
    assert ws(None, 1000.0, 540.0) == (540.0, False)
    assert ws({"started": 1000.0, "predicted": 578.0, "limit": 3600.0}, 1000.0, 1740.0) == (638.0, False)
    assert ws({"started": 1000.0, "predicted": 578.0, "limit": 3600.0}, 1000.0, 540.0) == (540.0, True)
    assert ws({"started": 1000.0, "predicted": None, "limit": 3600.0}, 1100.0, 7200.0) == (3560.0, False)
    assert ws({"started": 1000.0, "predicted": 60.0, "limit": 3600.0}, 1000.0, 1740.0) == (540.0, False)
    assert ws({"started": 1000.0, "predicted": None, "limit": 0}, 1000.0, 1740.0) == (1740.0, False)
    assert ws({"started": 1000.0, "predicted": 578.0, "limit": 3600.0}, 1000.0, 45.0) == (45.0, True)

def project_run_tests_wait_timeout_823(tmp_path, run_min):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "python", "test": "pytest", "run_min": run_min}), encoding="utf-8")
    return tmp_path

def test_predicted_length_from_run_min(tmp_path):
    root = project_run_tests_wait_timeout_823(tmp_path, {"fast": 1, "full": 4})
    assert run_tests.predicted_length(root, "full") == (240.0, "run_min in test-cmd.json")
    assert run_tests.predicted_length(root, "fast")[0] == 60.0

def test_predicted_length_none_on_error(tmp_path, monkeypatch):
    def boom(root, cfg):
        raise RuntimeError("x")

    monkeypatch.setattr(predict_live, "project_tests", boom)
    assert run_tests.predicted_length(tmp_path, "full") == (None, None)

def test_predicted_length_none_without_data(tmp_path):
    assert run_tests.predicted_length(tmp_path, "full") == (None, None)

def test_write_and_read_run_meta(tmp_path):
    mine = tmp_path / "s.json"
    root = project_run_tests_wait_timeout_823(tmp_path, {"fast": 1, "full": 4})
    run_tests.write_run_meta(mine, 1234.5, "full", 3600.0, root)
    meta = run_tests.run_meta(mine)
    assert meta["started"] == 1234.5 and meta["mode"] == "full" and meta["limit"] == 3600.0
    assert meta["predicted"] == 240.0 and meta["predicted_from"] == "run_min in test-cmd.json"
    assert run_tests.run_meta(tmp_path / "none.json") is None
    mine.with_suffix(".meta").write_text("not json", encoding="utf-8")
    assert run_tests.run_meta(mine) is None

def test_background_writes_meta(tmp_path):
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    pass\n", encoding="utf-8")
    s = tmp_path / "s.json"
    r = subprocess.run([sys.executable, str(ENTRY), "run_tests", "--fast", "test_ok.py", "--background", "--summary", str(s)],
                       cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    printed = next(ln for ln in r.stdout.splitlines() if ln.startswith("summary: "))[len("summary: "):]
    meta = json.loads(Path(printed).with_suffix(".meta").read_text(encoding="utf-8"))
    assert meta["mode"] == "fast" and meta["limit"] == 3600 and isinstance(meta["started"], float)
    run_tests_wait = subprocess.run([sys.executable, str(ENTRY), "run_tests", "--wait", printed, "--timeout", "60"],
                                    cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert run_tests_wait.returncode == 0

def write_meta(path, **kw):
    path.with_suffix(".meta").write_text(json.dumps(kw), encoding="utf-8")

def wait(tmp_path, monkeypatch, capsys, *args):
    monkeypatch.chdir(tmp_path)
    rc = run_tests.main(["--wait", str(tmp_path / "s.json"), *args])
    return rc, capsys.readouterr().err

def test_timeout_line_names_prediction_and_cap(tmp_path, monkeypatch, capsys):
    write_meta(tmp_path / "s.json", started=time.time() - 100, predicted=578, limit=3600)
    monkeypatch.setattr(run_tests, "call_cap", lambda env=None: 0.6)
    rc, err = wait(tmp_path, monkeypatch, capsys)
    assert rc == 2
    line = next(ln for ln in err.splitlines() if ln.startswith("tests: no result yet"))
    assert re.match(r"^tests: no result yet after 0\.6 s \(about 4\d\d s left of a predicted 578 s run; "
                    r"one call waits at most 0\.6 s; BASH_MAX_TIMEOUT_MS raises it\); run again: ", line), line

def test_timeout_line_past_prediction(tmp_path, monkeypatch, capsys):
    write_meta(tmp_path / "s.json", started=time.time() - 700, predicted=578, limit=3600)
    rc, err = wait(tmp_path, monkeypatch, capsys, "--timeout", "0.5")
    line = next(ln for ln in err.splitlines() if ln.startswith("tests: no result yet"))
    assert rc == 2 and re.search(r"\(\d+ s past its predicted 578 s\)", line) and "one call waits" not in line

def test_timeout_line_unchanged_without_meta(tmp_path, monkeypatch, capsys):
    run_tests.pointer_path(tmp_path / ".superlite" / "test-summary.json").parent.mkdir(exist_ok=True)  # a just-started run: its pointer names s.json, its meta is not written yet
    run_tests.pointer_path(tmp_path / ".superlite" / "test-summary.json").write_text(json.dumps({"id": "x", "summary": str(tmp_path / "s.json")}), encoding="utf-8")
    rc, err = wait(tmp_path, monkeypatch, capsys, "--timeout", "0.5")
    line = next(ln for ln in err.splitlines() if ln.startswith("tests: no result yet"))
    assert line == f"tests: no result yet after 0.5 s; run again: {run_tests.wait_line(tmp_path / 's.json')[len('wait: '):]}"


# ---- test_run_tests_wait_trim_1085
# run_tests --wait prints each fact once: its stdout JSON leaves out what its stderr lines print (#1085).
def test_wait_shown_leaves_out_the_stderr_keys():
    data = {"passed": 3, "failed": 1, "skipped": 0, "mode": "task", "files": {"t.py": [3, 1]},
            "failures": ["t.py::test_x: boom"], "error": "", "output": "/r/.superlite/s.output.log",
            "warning": "w", "tree": ".superlite/trees/T1", "lacks": ["a.py"], "drift": ["b.py"],
            "result_bundles": ["/r/x.xcresult"], "task": "T1"}
    assert run_tests.wait_shown(data, "/r/.superlite/s.json") == {
        "passed": 3, "failed": 1, "skipped": 0, "mode": "task", "failures": ["t.py::test_x: boom"],
        "error": "", "task": "T1", "summary": "/r/.superlite/s.json"}
    assert run_tests.WAIT_STDERR_KEYS == ("output", "warning", "tree", "lacks", "drift", "result_bundles", "references")
    assert "output" in data and "files" in data

def test_wait_prints_tree_and_output_once(tmp_path):
    plan = stack(tmp_path)
    cp = tree_run(tmp_path, plan, "--background")
    assert cp.returncode == 0, cp.both
    w = run_run_tests_plan_fallback(RUN_TESTS, "--wait", "--timeout", "120", cwd=tmp_path)
    assert w.returncode == 0, w.both
    shown = json.loads(w.out)
    assert [k for k in run_tests.WAIT_STDERR_KEYS if k in shown] == []
    disk = json.loads(Path(shown["summary"]).read_text(encoding="utf-8"))
    assert disk["tree"] == ".superlite/trees/T1" and disk["lacks"] == ["src/b.txt"]
    lines = w.err.strip().splitlines()
    assert lines[-2] == f"output: {disk['output']}"
    assert lines[-1].endswith(TAIL)
    assert w.both.count(disk["output"]) == 1


# ---- test_run_tests_worker_flag_826
# #826: run_tests --worker NAME gives a fleet-off (in-process Agent) reviewer or fixer its own tree.
TREES = ".superlite/trees"

def test_worker_tree_name_flag_and_env():
    fleet = {"SUPERLITE_FLEET_WORKER": "W3", "SUPERLITE_FLEET_AGENT": "fixer-sonnet"}
    lead = {"SUPERLITE_FLEET_WORKER": "W9", "SUPERLITE_FLEET_ROLE": "lead", "SUPERLITE_FLEET_AGENT": "lead"}
    assert rt.worker_tree_name({}, "fix-F-T1-1") == "worker-fix-F-T1-1"
    assert rt.worker_tree_name(fleet, "fix-F-T1-1") == "worker-W3"
    assert rt.worker_tree_name(lead, "rev-T2") == "worker-rev-T2"
    assert rt.worker_tree_name({}, None) is None
    assert rt.worker_tree_name(lead) is None
    assert rt.worker_tree_name({}, "../x") is None

def test_fleet_off_fast_run_with_worker_uses_its_own_tree(tmp_path):
    plan = repo(tmp_path)
    cp = go(tmp_path, plan, "--fast", "src/b.py", "--worker", "fix-F-T1-1")
    assert cp.returncode == 0, cp.err
    assert f"run_tests: tree {TREES}/worker-fix-F-T1-1 = base + all working-tree changes (--fast)" in cp.err
    assert cwd(tmp_path) == (tmp_path / TREES / "worker-fix-F-T1-1").resolve()

def test_two_fleet_off_workers_get_separate_trees(tmp_path):
    plan = repo(tmp_path)
    go(tmp_path, plan, "--fast", "src/b.py", "--worker", "rev-P1")
    first = cwd(tmp_path)
    go(tmp_path, plan, "--fast", "src/b.py", "--worker", "fix-F-T2-1")
    assert cwd(tmp_path) != first
    assert (tmp_path / TREES / "worker-rev-P1/.git").exists()
    assert (tmp_path / TREES / "worker-fix-F-T2-1/.git").exists()

def test_fleet_worker_env_wins_over_flag(tmp_path):
    plan = repo(tmp_path)
    cp = go(tmp_path, plan, "--fast", "src/b.py", "--worker", "fix-F-T1-1", WORKER="W3", AGENT="fixer-sonnet")
    assert cp.returncode == 0, cp.err
    assert cwd(tmp_path) == (tmp_path / TREES / "worker-W3").resolve()
    assert not (tmp_path / TREES / "worker-fix-F-T1-1").exists()

def test_lead_env_honours_flag(tmp_path):
    plan = repo(tmp_path)
    cp = go(tmp_path, plan, "--fast", "src/b.py", "--worker", "rev-T2", WORKER="W9", ROLE="lead", AGENT="lead")
    assert cp.returncode == 0, cp.err
    assert cwd(tmp_path) == (tmp_path / TREES / "worker-rev-T2").resolve()

def test_task_and_full_runs_ignore_flag(tmp_path):
    plan = repo(tmp_path)
    cp = go(tmp_path, plan, "--fast", "src/b.py", "--task", "T2", "--worker", "fix-F-T2-1")
    assert f"{TREES}/T2" in cp.err
    assert not (tmp_path / TREES / "worker-fix-F-T2-1").exists()
    go(tmp_path, plan, "--full", "--worker", "fix-F-T2-1")
    assert cwd(tmp_path) == tmp_path.resolve()
    assert not (tmp_path / TREES / "worker-fix-F-T2-1").exists()

def test_bad_worker_name_is_a_usage_error(tmp_path):
    plan = repo(tmp_path)
    for bad in ("../x", "a b", "x" * 65, ""):
        cp = go(tmp_path, plan, "--fast", "src/b.py", "--worker", bad)
        assert cp.returncode == 2, (bad, cp.err)
        assert f"--worker NAME: 1 to 64 letters, digits, - or _ (got {bad[:80]!r})" in cp.err
    long = "y" * 100 + " "
    cp = go(tmp_path, plan, "--fast", "src/b.py", "--worker", long)
    assert cp.returncode == 2 and f"(got {long[:80]!r})" in cp.err and "y" * 81 not in cp.err
    assert not list((tmp_path / TREES).glob("worker-*"))


# ---- test_run_tests_workspace_node_modules
# #305: an isolated Node task tree links each workspace package's node_modules, not only the root's.
pytestmark_run_tests_workspace_node_modules = pytest.mark.skipif(os.name == "nt", reason="posix symlinks")

PLAN_run_tests_workspace_node_modules = """# P

## Section A

### T1 first
**Owns:** packages/x/src/a.test.ts
**Produces:** x
"""

CMD_run_tests_workspace_node_modules = ("python3 -c \"open('seen.txt','w').write(open('packages/x/node_modules/marker.txt').read() + "
       "open('node_modules/marker.txt').read()); print('Tests  1 passed (1)')\"")

ARGS_run_tests_workspace_node_modules = ["--fast", "packages/x/src/a.test.ts", "--task", "T1", "--plan", "plan.md", "--summary",
        ".superlite/test-summary.json", "--log", ".superlite/incidents.jsonl", "--ledger", ".superlite/progress.md"]

NO_SETUP = {"setup": ""}

def git_run_tests_workspace_node_modules(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout

def spec_run_tests_workspace_node_modules():
    return {"language": "typescript", "python": False, "isolate": True, "junit": "", "env": {},
            "setup": "", "source": "test", "command": CMD_run_tests_workspace_node_modules}

def pkg(root, rel, marker=None):
    d = root / rel
    d.mkdir(parents=True, exist_ok=True)
    (d / "package.json").write_text(json.dumps({"name": rel.rsplit("/", 1)[-1], "devDependencies": {"vitest": "1"}}))
    if marker is not None:
        (d / "node_modules").mkdir()
        (d / "node_modules" / "marker.txt").write_text(marker)

@pytest.fixture
def repo_run_tests_workspace_node_modules(tmp_path, monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    git_run_tests_workspace_node_modules(tmp_path, "init", "-q")
    git_run_tests_workspace_node_modules(tmp_path, "config", "user.email", "t@t")
    git_run_tests_workspace_node_modules(tmp_path, "config", "user.name", "t")
    (tmp_path / ".git" / "info").mkdir(exist_ok=True)
    (tmp_path / ".git" / "info" / "exclude").write_text(".superlite/\n")
    (tmp_path / "package.json").write_text(json.dumps({"workspaces": ["packages/*"], "devDependencies": {"vitest": "1"}}))
    (tmp_path / ".gitignore").write_text("node_modules/\n")
    (tmp_path / "plan.md").write_text(PLAN_run_tests_workspace_node_modules)
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "marker.txt").write_text("root")
    pkg(tmp_path, "packages/x", "pkg-x")
    (tmp_path / "packages" / "x" / "src").mkdir()
    (tmp_path / "packages" / "x" / "src" / "a.test.ts").write_text("// t\n")
    pkg(tmp_path, "packages/y")
    pkg(tmp_path, "packages/deep/z", "pkg-z")
    git_run_tests_workspace_node_modules(tmp_path, "add", ".")
    git_run_tests_workspace_node_modules(tmp_path, "commit", "-qm", "base")
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(testcmd, "resolve", lambda root=".", paths=(): spec_run_tests_workspace_node_modules())
    return tmp_path

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_task_run_links_workspace_package_node_modules(repo_run_tests_workspace_node_modules):
    assert run_tests.main(ARGS_run_tests_workspace_node_modules) == 0
    tree = tree_of(repo_run_tests_workspace_node_modules)
    link = tree / "packages" / "x" / "node_modules"
    assert link.is_symlink()
    assert os.readlink(link) == "../../../../../packages/x/node_modules"
    assert os.readlink(tree / "node_modules") == "../../../node_modules"
    assert (tree / "seen.txt").read_text() == "pkg-xroot"

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_nested_package_link_depth(repo_run_tests_workspace_node_modules):
    assert run_tests.main(ARGS_run_tests_workspace_node_modules) == 0
    link = tree_of(repo_run_tests_workspace_node_modules) / "packages" / "deep" / "z" / "node_modules"
    assert os.readlink(link) == "../../../../../../packages/deep/z/node_modules"
    assert (link / "marker.txt").read_text() == "pkg-z"

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_package_without_root_node_modules_gets_no_link(repo_run_tests_workspace_node_modules):
    assert run_tests.main(ARGS_run_tests_workspace_node_modules) == 0
    dst = tree_of(repo_run_tests_workspace_node_modules) / "packages" / "y" / "node_modules"
    assert not dst.exists() and not dst.is_symlink()

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_package_dirs_lists_package_folders(repo_run_tests_workspace_node_modules):
    tree = trees.prepare(repo_run_tests_workspace_node_modules, "T1", [])
    assert run_tests.package_dirs(tree) == ["packages/deep/z", "packages/x", "packages/y"]

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_package_dirs_outside_git_is_empty(tmp_path):
    loose = tmp_path / "loose"
    loose.mkdir()
    (loose / "package.json").write_text("{}")
    if subprocess.run(["git", "-C", str(loose), "rev-parse"], capture_output=True).returncode == 0:
        pytest.skip("tmp_path lies inside a git checkout")
    assert run_tests.package_dirs(loose) == []

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_direct_link_true_then_false(repo_run_tests_workspace_node_modules):
    tree = trees.prepare(repo_run_tests_workspace_node_modules, "T1", [])
    assert run_tests.link_node_modules(repo_run_tests_workspace_node_modules, tree, NO_SETUP) is True
    assert run_tests.link_node_modules(repo_run_tests_workspace_node_modules, tree, NO_SETUP) is False
    assert (tree / "packages" / "x" / "node_modules" / "marker.txt").read_text() == "pkg-x"

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_only_package_link_missing_returns_true(repo_run_tests_workspace_node_modules):
    tree = trees.prepare(repo_run_tests_workspace_node_modules, "T1", [])
    assert run_tests.link_node_modules(repo_run_tests_workspace_node_modules, tree, NO_SETUP) is True
    (tree / "packages" / "x" / "node_modules").unlink()
    assert run_tests.link_node_modules(repo_run_tests_workspace_node_modules, tree, NO_SETUP) is True
    assert os.readlink(tree / "packages" / "x" / "node_modules") == "../../../../../packages/x/node_modules"

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_wrong_and_dangling_package_links_replaced(repo_run_tests_workspace_node_modules):
    tree = trees.prepare(repo_run_tests_workspace_node_modules, "T1", [])
    x = tree / "packages" / "x" / "node_modules"
    z = tree / "packages" / "deep" / "z" / "node_modules"
    os.symlink(str(repo_run_tests_workspace_node_modules / "node_modules"), x)
    os.symlink(str(repo_run_tests_workspace_node_modules / "gone"), z)
    assert run_tests.link_node_modules(repo_run_tests_workspace_node_modules, tree, NO_SETUP) is True
    assert (x / "marker.txt").read_text() == "pkg-x"
    assert (z / "marker.txt").read_text() == "pkg-z"
    assert (repo_run_tests_workspace_node_modules / "node_modules" / "marker.txt").read_text() == "root"

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_real_package_folder_in_tree_kept(repo_run_tests_workspace_node_modules):
    tree = trees.prepare(repo_run_tests_workspace_node_modules, "T1", [])
    real = tree / "packages" / "x" / "node_modules"
    real.mkdir()
    (real / "marker.txt").write_text("tree")
    run_tests.link_node_modules(repo_run_tests_workspace_node_modules, tree, NO_SETUP)
    assert real.is_dir() and not real.is_symlink()
    assert (real / "marker.txt").read_text() == "tree"

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_setup_command_links_no_package(repo_run_tests_workspace_node_modules):
    tree = trees.prepare(repo_run_tests_workspace_node_modules, "T1", [])
    assert run_tests.link_node_modules(repo_run_tests_workspace_node_modules, tree, {"setup": "pnpm install"}) is False
    assert not (tree / "packages" / "x" / "node_modules").is_symlink()
    assert not (tree / "node_modules").is_symlink()

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_no_root_package_json_links_no_package(repo_run_tests_workspace_node_modules):
    tree = trees.prepare(repo_run_tests_workspace_node_modules, "T1", [])
    (repo_run_tests_workspace_node_modules / "package.json").unlink()
    assert run_tests.link_node_modules(repo_run_tests_workspace_node_modules, tree, NO_SETUP) is False
    assert not (tree / "packages" / "x" / "node_modules").is_symlink()

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_new_owned_package_in_overlay_is_linked(repo_run_tests_workspace_node_modules):
    pkg(repo_run_tests_workspace_node_modules, "packages/new", "pkg-new")
    tree = trees.prepare(repo_run_tests_workspace_node_modules, "T1", ["packages/new/"])
    assert (tree / "packages" / "new" / "package.json").is_file()
    run_tests.link_node_modules(repo_run_tests_workspace_node_modules, tree, NO_SETUP)
    assert (tree / "packages" / "new" / "node_modules" / "marker.txt").read_text() == "pkg-new"

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_package_json_under_node_modules_is_no_package(repo_run_tests_workspace_node_modules):
    vend = repo_run_tests_workspace_node_modules / "vendor" / "node_modules" / "lib"
    vend.mkdir(parents=True)
    (vend / "package.json").write_text("{}")
    git_run_tests_workspace_node_modules(repo_run_tests_workspace_node_modules, "add", "-f", "vendor/node_modules/lib/package.json")
    git_run_tests_workspace_node_modules(repo_run_tests_workspace_node_modules, "commit", "-qm", "vendor")
    (vend / "node_modules").mkdir()
    tree = trees.prepare(repo_run_tests_workspace_node_modules, "T1", [])
    assert "vendor/node_modules/lib" not in run_tests.package_dirs(tree)
    run_tests.link_node_modules(repo_run_tests_workspace_node_modules, tree, NO_SETUP)
    assert not (tree / "vendor" / "node_modules" / "lib" / "node_modules").is_symlink()

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_looping_package_link_replaced(repo_run_tests_workspace_node_modules):
    tree = trees.prepare(repo_run_tests_workspace_node_modules, "T1", [])
    x = tree / "packages" / "x" / "node_modules"
    os.symlink("node_modules", x)  # points at itself
    assert run_tests.link_node_modules(repo_run_tests_workspace_node_modules, tree, NO_SETUP) is True
    assert (x / "marker.txt").read_text() == "pkg-x"

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_package_dirs_unexpected_error_is_not_swallowed(repo_run_tests_workspace_node_modules, monkeypatch):
    def boom(*a, **k):
        raise KeyError("bug")
    monkeypatch.setattr(run_tests.trees, "git", boom)
    with pytest.raises(KeyError):
        run_tests.package_dirs(repo_run_tests_workspace_node_modules)

@_marks(pytestmark_run_tests_workspace_node_modules)
def test_package_dirs_missing_git_binary_is_empty(repo_run_tests_workspace_node_modules, monkeypatch):
    def nogit(*a, **k):
        raise FileNotFoundError("git")
    monkeypatch.setattr(run_tests.trees, "git", nogit)
    assert run_tests.package_dirs(repo_run_tests_workspace_node_modules) == []


# ---- test_run_tests_worktree_tail_1372
# #1372 a --task, fleet worker or --worker run without an isolated tree names the worktree it tested; a gate grant line closes a queue span.
DISK_FREE_run_tests_worktree_tail_1372 = {**_DISK_FREE, "SUPERLITE_MACHINE_LIMIT": "0"}  # conftest's machine-independent values, set back after a SUPERLITE_* strip

RUN_TESTS_run_tests_worktree_tail_1372 = "run_tests"

TAIL_run_tests_worktree_tail_1372 = "tested the worktree (no isolated tree)"

def project_run_tests_worktree_tail_1372(tmp_path, plan, config=None):
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    if config is not None:
        (sl / "test-cmd.json").write_text(json.dumps(config), encoding="utf-8")
    (sl / "plan.md").write_text(plan, encoding="utf-8")

def go_run_tests_worktree_tail_1372(tmp_path, *args, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE_run_tests_worktree_tail_1372, SUPERLITE_HOME=str(tmp_path / "home"), PYTHONIOENCODING="utf-8", **extra)
    sl = tmp_path / ".superlite"
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS_run_tests_worktree_tail_1372, *map(str, args), "--log", str(sl / "i.jsonl"), "--ledger", str(sl / "l.md"),
                           "--summary", str(sl / "test-summary.json")], capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)

GO = {"language": "go", "isolate": False, "test": "echo 1 passed", "test_file": "echo 1 passed"}

SHELL_run_tests_worktree_tail_1372 = {"language": "shell", "isolate": False, "test": "echo 1 passed", "test_file": "echo 1 passed"}

GO_PLAN = "# Plan\n\n### T1 a\n**Owns:** src/a.go\n**Tests:** fast\n"

SH_PLAN = "# Plan\n\n### T3 a\n**Owns:** tests/a_test.sh\n**Tests:** fast cmd=bash tests/a_test.sh\n"

def shell_project_run_tests_worktree_tail_1372(tmp_path):
    project_run_tests_worktree_tail_1372(tmp_path, SH_PLAN, SHELL_run_tests_worktree_tail_1372)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a_test.sh").write_text("echo 1 passed\n", encoding="utf-8")

def test_tested_tail_worktree_examples():
    assert rt.tested_tail({"worktree": True}) == TAIL_run_tests_worktree_tail_1372
    assert rt.tested_tail({"worktree": True, "result_bundles": ["r.xcresult"]}) == f"{TAIL_run_tests_worktree_tail_1372}; result bundle r.xcresult"
    assert rt.tested_tail({}) == ""

def test_task_run_in_root_names_worktree(tmp_path):
    project_run_tests_worktree_tail_1372(tmp_path, GO_PLAN, GO)
    cp = go_run_tests_worktree_tail_1372(tmp_path, "--fast", "src/a_test.go", "--task", "T1", "--plan", ".superlite/plan.md")
    assert cp.returncode == 0, cp.stderr
    s = summary(tmp_path)
    assert s["worktree"] is True and "tree" not in s
    assert rt.summary_line(s).endswith(f"; {TAIL_run_tests_worktree_tail_1372}")
    assert f"run_tests: {TAIL_run_tests_worktree_tail_1372}" in cp.stderr

def test_reported_case_names_paths_not_run_and_worktree(tmp_path):
    shell_project_run_tests_worktree_tail_1372(tmp_path)
    cp = go_run_tests_worktree_tail_1372(tmp_path, "--fast", "tests/b_test.sh", "--task", "T3", "--plan", ".superlite/plan.md")
    assert cp.returncode == 0, cp.stderr
    line = rt.summary_line(summary(tmp_path))
    assert "--fast paths not run: tests/b_test.sh" in line and line.endswith(TAIL_run_tests_worktree_tail_1372)

def test_fleet_worker_run_names_worktree(tmp_path):
    shell_project_run_tests_worktree_tail_1372(tmp_path)
    cp = go_run_tests_worktree_tail_1372(tmp_path, "--fast", "tests/a_test.sh", SUPERLITE_FLEET_WORKER="W3", SUPERLITE_FLEET_AGENT="implementer-sonnet")
    assert cp.returncode == 0, cp.stderr
    assert summary(tmp_path)["worktree"] is True
    assert TAIL_run_tests_worktree_tail_1372 in rt.summary_line(summary(tmp_path))

def test_worker_flag_run_names_worktree(tmp_path):
    shell_project_run_tests_worktree_tail_1372(tmp_path)
    cp = go_run_tests_worktree_tail_1372(tmp_path, "--fast", "tests/a_test.sh", "--worker", "W9")
    assert cp.returncode == 0, cp.stderr
    assert summary(tmp_path)["worktree"] is True

def test_plain_run_has_no_worktree_tail(tmp_path):
    shell_project_run_tests_worktree_tail_1372(tmp_path)
    cp = go_run_tests_worktree_tail_1372(tmp_path, "--fast", "tests/a_test.sh")
    assert cp.returncode == 0, cp.stderr
    assert "worktree" not in summary(tmp_path)
    assert "tested the worktree" not in cp.stderr + rt.summary_line(summary(tmp_path))

def test_tree_run_keeps_tree_tail(tmp_path):
    project_run_tests_worktree_tail_1372(tmp_path, GO_PLAN, {**GO, "isolate": True})
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for cmd in (["git", "init", "-q"], ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "i"]):
        subprocess.run(cmd, cwd=tmp_path, env=clean, check=True)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.go").write_text("package a\n", encoding="utf-8")
    cp = go_run_tests_worktree_tail_1372(tmp_path, "--fast", "src/a_test.go", "--task", "T1", "--plan", ".superlite/plan.md")
    s = summary(tmp_path)
    assert s.get("tree") == ".superlite/trees/T1" and "worktree" not in s, cp.stderr

def test_python_task_run_names_worktree(tmp_path):
    project_run_tests_worktree_tail_1372(tmp_path, "# Plan\n\n### T1 a\n**Owns:** test_ok.py\n**Tests:** fast\n")
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    cp = go_run_tests_worktree_tail_1372(tmp_path, "--fast", "test_ok.py", "--task", "T1", "--plan", ".superlite/plan.md")
    assert cp.returncode == 0, cp.stderr
    assert summary(tmp_path)["worktree"] is True

def test_gate_grant_line_closes_span():
    q = rt.QueueSpans()
    q.feed(0.0, f"{GATE}\n")
    q.feed(30.0, "maxapp: build gate granted after 30 s\n")
    assert q.closed() == 30.0 and q.waiting() is False
    assert rt.not_started(GATE + "\nmaxapp: build gate granted after 30 s\n") is None

def test_queued_task_run_has_no_worktree_tail(tmp_path):
    project_run_tests_worktree_tail_1372(tmp_path, GO_PLAN, {**GO, "test": f"sh -c 'echo \"{GATE}\" >&2; sleep 30'", "test_file": f"sh -c 'echo \"{GATE}\" >&2; sleep 30'"})
    cp = go_run_tests_worktree_tail_1372(tmp_path, "--fast", "src/a_test.go", "--task", "T1", "--plan", ".superlite/plan.md", "--limit", "2", "--background")
    assert cp.returncode == 0, cp.stderr
    wait = [ln for ln in (cp.stdout + cp.stderr).splitlines() if ln.startswith("wait:")][-1].split("wait:", 1)[1].strip()
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE_run_tests_worktree_tail_1372, SUPERLITE_HOME=str(tmp_path / "home"))
    w = subprocess.run(wait, shell=True, capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)
    s = summary(tmp_path)
    assert s.get("not_started") and "worktree" not in s
    assert "not started" in w.stderr and "tested the worktree" not in w.stderr

def test_started_task_run_killed_by_limit_names_worktree(tmp_path):
    cmd = "sh -c 'echo started; sleep 30'"
    project_run_tests_worktree_tail_1372(tmp_path, GO_PLAN, {**GO, "test": cmd, "test_file": cmd})
    go_run_tests_worktree_tail_1372(tmp_path, "--fast", "src/a_test.go", "--task", "T1", "--plan", ".superlite/plan.md", "--limit", "2")
    s = summary(tmp_path)
    assert "wall-clock limit" in s["error"] and not s.get("not_started")
    assert s["worktree"] is True

def test_pytest_task_run_prints_worktree_line(tmp_path):
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    project_run_tests_worktree_tail_1372(tmp_path, "# Plan\n")
    cp = go_run_tests_worktree_tail_1372(tmp_path, "--fast", "test_ok.py", "--worker", "rev-1")
    assert cp.returncode == 0, cp.stderr
    assert f"run_tests: {TAIL_run_tests_worktree_tail_1372}" in cp.stderr
    assert summary(tmp_path)["worktree"] is True

def test_worker_background_wait_names_worktree(tmp_path):
    shell_project_run_tests_worktree_tail_1372(tmp_path)
    cp = go_run_tests_worktree_tail_1372(tmp_path, "--fast", "tests/a_test.sh", "--worker", "rev-1", "--background")
    assert cp.returncode == 0, cp.stderr
    wait = [ln for ln in (cp.stdout + cp.stderr).splitlines() if ln.startswith("wait:")][-1].split("wait:", 1)[1].strip()
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE_run_tests_worktree_tail_1372, SUPERLITE_HOME=str(tmp_path / "home"))
    w = subprocess.run(wait, shell=True, capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)
    last = [ln for ln in w.stderr.splitlines() if ln.strip()][-1]
    assert last.endswith(TAIL_run_tests_worktree_tail_1372), w.stderr

def test_pytest_unavailable_run_has_no_worktree_tail(tmp_path, monkeypatch):
    from superlite.core import proc as _pyrun
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    project_run_tests_worktree_tail_1372(tmp_path, "# Plan\n")
    sl = tmp_path / ".superlite"

    def gone(*a, **k):
        raise _pyrun.PytestUnavailable("pytest is not installed")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(rt.testcmd, "python_command", gone)
    rt.run_main(["--fast", "test_ok.py", "--worker", "rev-1", "--log", str(sl / "i.jsonl"), "--ledger", str(sl / "l.md"), "--summary", str(sl / "test-summary.json")])
    assert "worktree" not in summary(tmp_path)

def test_refused_task_run_has_no_worktree_tail(tmp_path):
    project_run_tests_worktree_tail_1372(tmp_path, GO_PLAN, {**GO, "cwd": "missing-folder"})
    cp = go_run_tests_worktree_tail_1372(tmp_path, "--fast", "src/a_test.go", "--task", "T1", "--plan", ".superlite/plan.md")
    assert cp.returncode == 2, cp.stderr
    assert "folder not found" in cp.stderr
    assert "worktree" not in summary(tmp_path)
    assert "tested the worktree" not in cp.stderr

def inproc(tmp_path, monkeypatch, *args):
    sl = tmp_path / ".superlite"
    for k in [k for k in os.environ if k.startswith("SUPERLITE_")]:
        monkeypatch.delenv(k)
    monkeypatch.chdir(tmp_path)
    for k, v in DISK_FREE_run_tests_worktree_tail_1372.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    return rt.run_main([*map(str, args), "--log", str(sl / "i.jsonl"), "--ledger", str(sl / "l.md"), "--summary", str(sl / "test-summary.json")])

def stop_at_gate(monkeypatch, exc):
    import contextlib

    @contextlib.contextmanager
    def gate(*a, **k):
        raise exc
        yield  # pragma: no cover
    monkeypatch.setattr(rt, "full_suite_lock", gate)

def test_held_lock_task_run_has_no_worktree(tmp_path, monkeypatch):
    project_run_tests_worktree_tail_1372(tmp_path, GO_PLAN, GO)
    stop_at_gate(monkeypatch, rt.LockBusy(1.0, None))
    assert inproc(tmp_path, monkeypatch, "--full", "--task", "T1", "--plan", ".superlite/plan.md", "--lock-wait", "1") == 2
    assert "full-suite lock" in summary(tmp_path)["failures"][0]
    assert "worktree" not in summary(tmp_path)

def test_held_lock_pytest_worker_run_has_no_worktree(tmp_path, monkeypatch):
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    project_run_tests_worktree_tail_1372(tmp_path, "# Plan\n")
    stop_at_gate(monkeypatch, rt.LockBusy(1.0, None))
    assert inproc(tmp_path, monkeypatch, "--full", "--worker", "rev-1", "--lock-wait", "1") == 2
    assert "full-suite lock" in summary(tmp_path)["failures"][0]
    assert "worktree" not in summary(tmp_path)

def test_sigterm_at_gate_task_run_has_no_worktree(tmp_path, monkeypatch):
    project_run_tests_worktree_tail_1372(tmp_path, GO_PLAN, GO)
    stop_at_gate(monkeypatch, rt.Stopped("SIGTERM"))
    assert inproc(tmp_path, monkeypatch, "--full", "--task", "T1", "--plan", ".superlite/plan.md", "--lock-wait", "1") == 2
    assert "worktree" not in summary(tmp_path)

def test_crash_in_run_other_before_command_has_no_worktree(tmp_path, monkeypatch):
    project_run_tests_worktree_tail_1372(tmp_path, GO_PLAN, GO)

    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(rt.gui_session, "preflight", boom)
    assert inproc(tmp_path, monkeypatch, "--full", "--task", "T1", "--plan", ".superlite/plan.md", "--lock-wait", "1") == 2
    assert "crashed" in summary(tmp_path)["failures"][0] or "crashed" in str(summary(tmp_path).get("error"))
    assert "worktree" not in summary(tmp_path)

def test_admission_refusal_task_run_has_no_worktree(tmp_path, monkeypatch):
    from superlite.testing import full_gate
    project_run_tests_worktree_tail_1372(tmp_path, GO_PLAN, GO)
    stop_at_gate(monkeypatch, full_gate.AdmissionBusy(1.0, "gate"))
    assert inproc(tmp_path, monkeypatch, "--full", "--task", "T1", "--plan", ".superlite/plan.md", "--lock-wait", "1") == 2
    assert "admission" in summary(tmp_path)["failures"][0]
    assert "worktree" not in summary(tmp_path)

def test_usage_error_after_worker_run_keeps_no_worktree(tmp_path, monkeypatch):
    shell_project_run_tests_worktree_tail_1372(tmp_path)
    assert inproc(tmp_path, monkeypatch, "--fast", "tests/a_test.sh", "--worker", "W9") == 0
    assert summary(tmp_path)["worktree"] is True
    assert inproc(tmp_path, monkeypatch, "--base", "HEAD") == 2
    assert "worktree" not in summary(tmp_path)

def test_inproc_keeps_machine_independent_env(tmp_path, monkeypatch):
    project_run_tests_worktree_tail_1372(tmp_path, GO_PLAN, GO)
    stop_at_gate(monkeypatch, rt.LockBusy(1.0, None))
    inproc(tmp_path, monkeypatch, "--full", "--task", "T1", "--plan", ".superlite/plan.md", "--lock-wait", "1")
    assert {k: os.environ.get(k) for k in DISK_FREE_run_tests_worktree_tail_1372} == DISK_FREE_run_tests_worktree_tail_1372


# ---- test_run_tests_wrapped_614
# run_tests: wrapped xcodebuild builds in the tree, warning once, module cache prune (GitHub #614).
WRAP_run_tests_wrapped_614 = "lockf -t 1800 /tmp/l Scripts/test.sh"

RAW = 'xcodebuild test -scheme App'

FIXED = 'xcodebuild test -scheme App -derivedDataPath "$SUPERLITE_DERIVED_DATA_PATH"'

def project_run_tests_wrapped_614(tmp_path, body):
    root = tmp_path / "root"
    tree = tmp_path / "tree"
    (root / "App.xcodeproj").mkdir(parents=True)
    (tree / "Scripts").mkdir(parents=True)
    (tree / "Scripts" / "test.sh").write_text(body, encoding="utf-8")
    return tree, root

def test_warning_line_for_a_script_that_ignores_the_variable(tmp_path):
    tree, root = project_run_tests_wrapped_614(tmp_path, RAW)
    want = f"run_tests: WARNING: the test command `{WRAP_run_tests_wrapped_614}` has no xcodebuild word to rewrite and no script it names reads SUPERLITE_DERIVED_DATA_PATH, so it builds in the shared DerivedData; pass -derivedDataPath \"$SUPERLITE_DERIVED_DATA_PATH\" to xcodebuild in that script"
    assert rt.wrapped_build_warning(WRAP_run_tests_wrapped_614, tree, root, "swift") == want

def test_no_warning_when_the_script_reads_the_variable(tmp_path):
    tree, root = project_run_tests_wrapped_614(tmp_path, FIXED)
    assert rt.wrapped_build_warning(WRAP_run_tests_wrapped_614, tree, root, "swift") is None

def test_no_warning_without_an_xcode_project(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "Package.swift").write_text("//", encoding="utf-8")
    assert rt.wrapped_build_warning("swift test", tmp_path, root, "swift") is None
    assert rt.wrapped_build_warning(WRAP_run_tests_wrapped_614, tmp_path, root, "python") is None

def test_long_command_is_cut(tmp_path):
    tree, root = project_run_tests_wrapped_614(tmp_path, RAW)
    cmd = "lockf " + "x" * 300
    line = rt.wrapped_build_warning(cmd, tree, root, "swift")
    assert f"`{cmd[:200]}...`" in line

def wrapped_run(tmp_path, body=RAW, cmd="sh Scripts/test.sh", extra_env=None, args=("--task", "T1")):
    plan = setup(tmp_path)
    (tmp_path / "App.xcodeproj").mkdir()
    (tmp_path / "Scripts").mkdir()
    sh = tmp_path / "Scripts" / "test.sh"
    sh.write_text(f'#!/bin/sh\nenv | grep "^SUPERLITE_DERIVED_DATA_P" | cut -d= -f2- > "{tmp_path}/seen.txt"\necho "{OUT}"\n# {body}\n', encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "s"], cwd=tmp_path, check=True)
    set_cmd_run_tests_disk_574(tmp_path, cmd)
    a = list(args) + (["--plan", str(plan)] if args else [])
    return run_env(tmp_path, "--full", *a, env=extra_env)

def test_script_sees_the_trees_derived_data_path(tmp_path):
    cp = wrapped_run(tmp_path)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    tree = (tmp_path / ".superlite" / "trees" / "T1").resolve()
    seen = (tmp_path / "seen.txt").read_text(encoding="utf-8").strip()
    assert Path(seen).resolve() == tree / ".build" / "DerivedData"

def test_root_run_exports_nothing(tmp_path):
    cp = wrapped_run(tmp_path, args=())
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert (tmp_path / "seen.txt").read_text(encoding="utf-8").strip() == ""

def test_env_entry_wins(tmp_path):
    plan = setup(tmp_path)
    (tmp_path / "App.xcodeproj").mkdir()
    (tmp_path / "Scripts").mkdir()
    (tmp_path / "Scripts" / "test.sh").write_text(f'#!/bin/sh\nenv | grep "^SUPERLITE_DERIVED_DATA_P" | cut -d= -f2- > "{tmp_path}/seen.txt"\necho "{OUT}"\n', encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "s"], cwd=tmp_path, check=True)
    c = "sh Scripts/test.sh"
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "swift", "test": c, "test_file": c, "env": {"SUPERLITE_DERIVED_DATA_PATH": "/x"}}), encoding="utf-8")
    cp = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert (tmp_path / "seen.txt").read_text(encoding="utf-8").strip() == "/x"

def test_warning_once_per_command(tmp_path):
    first = wrapped_run(tmp_path)
    assert "no xcodebuild word to rewrite" in first.stderr
    plan = next((tmp_path / "docs" / "plans").glob("p.md"))
    again = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan)
    assert "no xcodebuild word to rewrite" not in again.stderr
    set_cmd_run_tests_disk_574(tmp_path, "sh ./Scripts/test.sh")
    third = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan)
    assert "no xcodebuild word to rewrite" in third.stderr

def test_rewritten_xcodebuild_does_not_warn(tmp_path):
    plan = setup(tmp_path)
    (tmp_path / "App.xcodeproj").mkdir()
    b = tmp_path / "bin"
    b.mkdir()
    x = b / "xcodebuild"
    x.write_text(f'#!/bin/sh\necho "{OUT}"\n', encoding="utf-8")
    x.chmod(0o755)
    set_cmd_run_tests_disk_574(tmp_path, "xcodebuild test -scheme App")
    cp = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan, env={"PATH": f"{b}{os.pathsep}{os.environ['PATH']}"})
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "WARNING: the test command" not in cp.stderr

def old_entry(home, name, hours):
    mc = home / "ModuleCache.noindex"
    mc.mkdir(parents=True, exist_ok=True)
    p = mc / name
    p.write_text("x", encoding="utf-8")
    t = time.time() - hours * 3600
    os.utime(p, (t, t))
    return p

def test_prune_below_warn_removes_old_entries(tmp_path):
    plan = setup(tmp_path)
    home = tmp_path / "dd"
    old, new = old_entry(home, "old", 25), old_entry(home, "new", 1)
    cp = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan, env={"SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "1000000", "SUPERLITE_DERIVED_DATA_HOME": str(home)})
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "module cache: removed 1 entries older than 24 h" in cp.stderr
    assert not old.exists() and new.exists()

def test_prune_runs_below_warn_only(tmp_path):
    plan = setup(tmp_path)
    home = tmp_path / "dd"
    old = old_entry(home, "old", 25)
    cp = run_env(tmp_path, "--full", "--task", "T1", "--plan", plan, env={"SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0", "SUPERLITE_DERIVED_DATA_HOME": str(home)})
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "module cache" not in cp.stderr
    assert old.exists()


# ---- test_session_cost_rewrite
HOOK_session_cost_rewrite = hook_argv("rewrite-test-runs")

_GIT_BASH_session_cost_rewrite = r"C:\Program Files\Git\bin\bash.exe"

BASH_session_cost_rewrite = _GIT_BASH_session_cost_rewrite if os.name == "nt" and os.path.exists(_GIT_BASH_session_cost_rewrite) else shutil.which("bash")

def run_session_cost_rewrite(proj, command=None, raw=None, **extra):
    if raw is None:
        raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, **extra})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    return subprocess.run([BASH_session_cost_rewrite, *HOOK_session_cost_rewrite], input=raw, capture_output=True, text=True, env=env)

def test_scoped_pytest_rewrites_to_fast(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "pool.json").write_text("{}")
    r = run_session_cost_rewrite(tmp_path, "pytest tests/x.py")
    assert r.returncode == 0 and r.stderr == ""
    out = json.loads(r.stdout)["hookSpecificOutput"]
    cmd = out["updatedInput"]["command"]
    assert "--fast" in cmd
    assert "tests/x.py" in cmd
    assert "--full" not in cmd

def test_subagent_full_suite_denied(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "pool.json").write_text("{}")
    r = run_session_cost_rewrite(tmp_path, "npm test", agent_id="a1", agent_type="implementer")
    assert r.returncode == 2
    assert r.stdout == ""


# --- from test_run_tests_finish_order_1789.py -----------------------------------------------------------------
# #1789: run_tests writes the ledger line and incidents before the summary a --wait returns on.
def ns(tmp_path):
    return argparse.Namespace(summary=str(tmp_path / "s.json"), ledger=str(tmp_path / "progress.md"), log=str(tmp_path / "inc.jsonl"),
                              task=None, run_id=None, publish=None, started=None)


def read_fo1789(p):
    p = Path(p)
    return p.read_text(encoding="utf-8") if p.exists() else ""


def watch(monkeypatch, a, needles):
    seen = []
    orig = rt.write_summary

    def wrapper(*args, **kw):
        seen.append({n: n in read_fo1789(f) for n, f in needles(a)})
        return orig(*args, **kw)

    monkeypatch.setattr(rt, "write_summary", wrapper)
    return seen


def test_finish_run_writes_ledger_and_incidents_before_summary(tmp_path, monkeypatch):
    a = ns(tmp_path)
    seen = watch(monkeypatch, a, lambda a: [("- tests fast", a.ledger), ("boom", a.log)])
    counts = {"passed": 1, "failed": 1, "skipped": 0, "skipped_tests": []}
    assert rt.finish_run(a, "fast", counts, [("tests/test_a.py", 3, "boom")], {"tests/test_a.py": [1, 1]}, 1.0, 1) == 1
    assert seen and seen[0] == {"- tests fast": True, "boom": True}


def test_finish_remote_writes_ledger_before_summary(tmp_path, monkeypatch):
    a = ns(tmp_path)
    seen = watch(monkeypatch, a, lambda a: [("- tests remote passed=", a.ledger)])
    monkeypatch.setattr(rt, "REMOTE_RUN", {"scope": "remote", "command": "x"})
    counts = {"passed": 1, "failed": 0, "skipped": 0, "skipped_tests": []}
    assert rt.finish_remote(a, counts, [], 1.0, 0) == 0
    assert seen[0] == {"- tests remote passed=": True}


def test_record_run_writes_ledger_before_summary(tmp_path, monkeypatch):
    a = ns(tmp_path)
    seen = watch(monkeypatch, a, lambda a: [("- tests external passed=2", a.ledger)])
    assert rt.main(["--record", "--passed", "2", "--command", "x", "--summary", a.summary, "--ledger", a.ledger, "--log", a.log]) == 0
    assert seen[0] == {"- tests external passed=2": True}


def _stop_project(tmp_path, monkeypatch, test_cmd):
    import json
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(test_cmd), encoding="utf-8")
    (tmp_path / "test_empty.py").write_text("def helper():\n    pass\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(tmp_path / ".superlite"))
    a = ns(tmp_path)
    return a, ["--summary", a.summary, "--ledger", a.ledger, "--log", a.log]


def test_pytest_exit_5_stop_logs_incident_before_summary(tmp_path, monkeypatch):
    a, paths = _stop_project(tmp_path, monkeypatch, {"language": "python", "test": "pytest -q"})
    seen = watch(monkeypatch, a, lambda a: [("no-result", a.log)])
    assert rt.main(["--fast", "test_empty.py", *paths]) == 1
    assert seen and all(s == {"no-result": True} for s in seen)


def test_limit_kill_stop_logs_incident_before_summary(tmp_path, monkeypatch):
    a, paths = _stop_project(tmp_path, monkeypatch, {"language": "python", "test": "sleep 5"})
    seen = watch(monkeypatch, a, lambda a: [("no-result", a.log)])
    assert rt.main(["--full", "--limit", "1", *paths]) == 2
    assert seen and all(s == {"no-result": True} for s in seen)


# --- from test_run_tests_incident_order_1873.py ---------------------------------------------------------------
# #1873: run_tests orders incident closing by the incident log's size at the run's start, not the wall clock.
FILES_io1873 = {"tests/test_a.py": [1, 0]}


def entry_io1873(epoch, file="tests/test_a.py", line=3, context="test_x: assert 1 == 2"):
    return {"file": file, "line": line, "context": context, "kind": "test-failure", "agent": "run_tests", "task": "T1", "resolution": "open", "epoch": epoch}


def put_io1873(p, *entries):
    with open(p, "a", encoding="utf-8") as fh:
        for e in entries:
            fh.write(json.dumps(e) + "\n")


def lines_io1873(p):
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]


def test_log_size(tmp_path):
    assert run_tests.log_size(tmp_path / "none.jsonl") == 0
    p = tmp_path / "f"
    p.write_bytes(b"x" * 37)
    assert run_tests.log_size(p) == 37


def test_offset_closes_entry_written_before_start_with_later_epoch(tmp_path):
    now, p = time.time(), tmp_path / "i.jsonl"
    put_io1873(p, entry_io1873(now + 3600))
    off = run_tests.log_size(p)
    run_tests.resolve_passed(p, "T1", [], FILES_io1873, started=now, offset=off)
    got = lines_io1873(p)
    assert len(got) == 2 and got[1]["file"] == "tests/test_a.py" and got[1]["line"] == 3
    assert got[1]["resolution"] == "fixed" and got[1]["context"] == "fixed: passed on a later run"


def test_offset_keeps_entry_written_after_start_with_earlier_epoch(tmp_path):
    now, p = time.time(), tmp_path / "i.jsonl"
    p.write_bytes(b"")
    off = run_tests.log_size(p)
    put_io1873(p, entry_io1873(now - 3600))
    before = p.read_bytes()
    run_tests.resolve_passed(p, "T1", [], FILES_io1873, started=now, offset=off)
    assert p.read_bytes() == before


def test_offset_none_keeps_epoch_rule(tmp_path):
    now, p = time.time(), tmp_path / "i.jsonl"
    put_io1873(p, entry_io1873(now + 3600))
    before = p.read_bytes()
    run_tests.resolve_passed(p, "T1", [], FILES_io1873, started=now, offset=None)
    assert p.read_bytes() == before


def test_log_shorter_than_offset_closes_nothing(tmp_path):
    now, p = time.time(), tmp_path / "i.jsonl"
    put_io1873(p, entry_io1873(now - 3600))
    before = p.read_bytes()
    run_tests.resolve_passed(p, "T1", [], FILES_io1873, started=now, offset=run_tests.log_size(p) + 10_000)
    assert p.read_bytes() == before


def test_green_task_stretch_uses_offset(tmp_path):
    now, p = time.time(), tmp_path / "i.jsonl"
    a = entry_io1873(now + 3600, "-", 0, "A")
    put_io1873(p, a)
    off = run_tests.log_size(p)
    b = entry_io1873(now - 3600, "-", 0, "B")
    put_io1873(p, b)
    run_tests.resolve_passed(p, "T1", [], {}, green=True, started=now, offset=off)
    got = lines_io1873(p)
    assert got[2]["context"] == "fixed: a green T1 run" and got[2]["resolution"] == "fixed"
    assert got[3:] == [b]


def test_cli_green_full_closes_entry_with_future_epoch(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_x():\n    assert 1 == 1\n", encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    p = tmp_path / ".superlite" / "incidents.jsonl"
    put_io1873(p, entry_io1873(time.time() + 3600, line=2))
    env = {k: v for k, v in os.environ.items() if k not in run_tests.HOST_VARS}
    cp = subprocess.run([sys.executable, str(ENTRY), "run_tests", "--full"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    last = lines_io1873(p)[-1]
    assert (last["file"], last["line"], last["context"]) == ("tests/test_a.py", 2, "fixed: the full suite passed")


def test_cli_run_from_subfolder_closes_entry(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_x():\n    assert 1 == 1\n", encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "sub").mkdir()
    p = tmp_path / ".superlite" / "incidents.jsonl"
    put_io1873(p, entry_io1873(time.time() - 3600, line=2))
    env = {k: v for k, v in os.environ.items() if k not in run_tests.HOST_VARS}
    cp = subprocess.run([sys.executable, str(ENTRY), "run_tests", "--full"], cwd=tmp_path / "sub", env=env, capture_output=True, text=True, timeout=120)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    last = lines_io1873(p)[-1]
    assert (last["file"], last["line"], last["context"]) == ("tests/test_a.py", 2, "fixed: the full suite passed")


def test_cli_replaced_log_closes_nothing_in_the_replacement(tmp_path):
    (tmp_path / ".superlite").mkdir()
    p = tmp_path / ".superlite" / "incidents.jsonl"
    put_io1873(p, entry_io1873(time.time() - 3600, line=2))
    fresh = [entry_io1873(time.time(), line=n) for n in (5, 6, 7)]  # the replacement grows past the original size
    body = (
        "import json, os\n"
        "def test_x():\n"
        f"    log = {str(p)!r}\n"
        "    os.replace(log, log + '.archive')\n"
        "    with open(log, 'w', encoding='utf-8') as fh:\n"
        f"        for e in {fresh!r}:\n"
        "            fh.write(json.dumps(e) + '\\n')\n"
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text(body, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in run_tests.HOST_VARS}
    cp = subprocess.run([sys.executable, str(ENTRY), "run_tests", "--full"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    got = lines_io1873(p)
    assert got[:3] == fresh and not [e for e in got if e.get("resolution") == "fixed"]  # a green run may append its `verified` line, never a closing


# --- from test_run_tests_host_env_1808.py ---------------------------------------------------------------------
# #1808: run_tests keeps the host's state folder and session ids out of every test subprocess.
HOST = ("SUPERLITE_STATE_DIR", "SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR")
DUMP = '''import json, os, sys
keys = ["SUPERLITE_STATE_DIR", "SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR"]
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    fh.write(json.dumps({k: os.environ[k] for k in keys if k in os.environ}))
print("1 passed")
'''


def rt_he1808(cwd, host, *args):
    env = {k: v for k, v in os.environ.items() if k not in HOST}
    env.update({k: str(host) for k in HOST}, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=120)


def counts_he1808(cp):
    return cp.stdout.strip().splitlines()[-1].split()[:2]


def project_he1808(tmp_path, with_setup=True):
    (tmp_path / "dump.py").write_text(DUMP, encoding="utf-8")
    run = f"{shlex.quote(sys.executable)} {shlex.quote(str(tmp_path / 'dump.py'))}"
    spec = {"language": "go", "test": f"{run} {shlex.quote(str(tmp_path / 'test.json'))}"}
    if with_setup:
        spec["setup"] = f"{run} {shlex.quote(str(tmp_path / 'setup.json'))}"
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(spec), encoding="utf-8")
    return run


def test_child_env_drops_host_state_and_session(monkeypatch):
    for k in (*HOST, "SUPERLITE_FLEET_ROLE"):
        monkeypatch.setenv(k, "/host/x" if k != "SUPERLITE_FLEET_ROLE" else "lead")
    env = run_tests.child_env()
    assert not [k for k in (*HOST, "SUPERLITE_FLEET_ROLE") if k in env]
    assert "PATH" in env
    assert all(k in os.environ for k in (*HOST, "SUPERLITE_FLEET_ROLE"))
    assert tuple(run_tests.HOST_VARS) == HOST


def test_child_env_extra_wins(monkeypatch):
    for k in HOST:
        monkeypatch.setenv(k, "/host/x")
    assert run_tests.child_env({"SUPERLITE_STATE_DIR": "/mine"})["SUPERLITE_STATE_DIR"] == "/mine"


def test_cli_test_command_and_setup_see_no_host_vars(tmp_path):
    host = tmp_path / "host"
    host.mkdir()
    proj = tmp_path / "proj"
    proj.mkdir()
    project_he1808(proj)
    cp = rt_he1808(proj, host, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert json.loads((proj / "test.json").read_text(encoding="utf-8")) == {}
    assert json.loads((proj / "setup.json").read_text(encoding="utf-8")) == {}
    assert list(host.iterdir()) == []


def test_run_command_sees_no_host_vars(tmp_path):
    host = tmp_path / "host"
    host.mkdir()
    (tmp_path / "dump.py").write_text(DUMP, encoding="utf-8")
    out = tmp_path / "run.json"
    cp = rt_he1808(tmp_path, host, "--run", f"{shlex.quote(sys.executable)} {shlex.quote(str(tmp_path / 'dump.py'))} {shlex.quote(str(out))}")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert json.loads(out.read_text(encoding="utf-8")) == {}


def test_env_flag_sets_one_back(tmp_path):
    host = tmp_path / "host"
    host.mkdir()
    proj = tmp_path / "proj"
    proj.mkdir()
    project_he1808(proj, with_setup=False)
    cp = rt_he1808(proj, host, "--full", "--env", "SUPERLITE_STATE_DIR=/explicit")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert json.loads((proj / "test.json").read_text(encoding="utf-8")) == {"SUPERLITE_STATE_DIR": "/explicit"}


def test_mutation_tree_child_keeps_tree_state_dir(tmp_path):
    x, tree, plan = repo_run_tests_mutate_1178(tmp_path, cmd=printing(before="import os;open('seen.txt','w').write(os.environ.get('SUPERLITE_STATE_DIR',''));"))
    host = tmp_path / "host"
    host.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in HOST and k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(SUPERLITE_STATE_DIR=str(host), PYTHONIOENCODING="utf-8")
    cp = subprocess.run([sys.executable, str(ENTRY), "run_tests", "--plan", str(plan), "--fast", "src/b.py"], cwd=tree, env=env, capture_output=True, text=True, timeout=120)
    assert cp.returncode == 0, cp.stderr
    assert (tree / "seen.txt").read_text(encoding="utf-8") == str(tree / ".superlite")
    assert list(host.iterdir()) == []


# --- from test_run_tests_leftover_1782.py ---------------------------------------------------------------------
# #1782 `--task Tn --fast PATHS`: the paths Tn's **Tests:** cmd= does not name run next through the project's fast runner, one merged summary.
PLAN_lo1782 = "# Plan\n\n### T1 a\n**Owns:** x.py\n**Tests:** fast cmd={cmd}\n"
GREEN_B = "def test_b():\n    print('leftover-marker')\n"
RED_B = "def test_b():\n    print('leftover-marker')\n    assert False\n"
NOTE_lo1782 = "run_tests: --fast paths not in T1's **Tests:** cmd=, run next through the project's fast runner: tests/test_b.py"


def setup_lo1782(tmp_path, cmd="sh tests/a.sh", config=None, a_exit=0, b=GREEN_B):
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    if config is not None:
        (sl / "test-cmd.json").write_text(json.dumps(config), encoding="utf-8")
    (sl / "plan.md").write_text(PLAN_lo1782.format(cmd=cmd), encoding="utf-8")
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    t = tmp_path / "tests"
    t.mkdir(exist_ok=True)
    (t / "a.sh").write_text(f"echo cmd-half-marker; exit {a_exit}\n", encoding="utf-8")
    (t / "c.sh").write_text("exit 0\n", encoding="utf-8")
    (t / "test_b.py").write_text(b, encoding="utf-8")
    (t / "test_other.py").write_text("def test_other():\n    assert False\n", encoding="utf-8")
    return sl


def run_lo1782(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), PYTHONIOENCODING="utf-8")
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        env.pop(k, None)
    sl = tmp_path / ".superlite"
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *map(str, args), "--log", str(sl / "i.jsonl"), "--ledger", str(sl / "l.md"),
                           "--summary", str(sl / "test-summary.json")], capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)


def task(tmp_path, *paths, extra=()):
    return run_lo1782(tmp_path, "--task", "T1", "--plan", ".superlite/plan.md", "--fast", *paths, *extra)


def summary_lo1782(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def incidents_lo1782(tmp_path):
    p = tmp_path / ".superlite" / "i.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def ledger_lines(tmp_path):
    p = tmp_path / ".superlite" / "l.md"
    return [x for x in p.read_text(encoding="utf-8").splitlines() if x.startswith("- tests")] if p.exists() else []


def test_leftover_py_runs_after_cmd(tmp_path):
    setup_lo1782(tmp_path)
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 0, cp.stderr
    s = summary_lo1782(tmp_path)
    assert (s["passed"], s["failed"]) == (2, 0), s
    assert s["paths_run_after_cmd"] == ["tests/test_b.py"] and "paths_not_run" not in s
    lines = ledger_lines(tmp_path)
    assert len(lines) == 1 and lines[0].startswith("- tests fast passed=2 failed=0"), lines
    assert cp.stderr.count(NOTE_lo1782) == 1, cp.stderr
    assert cp.stderr.index("runs its **Tests:** cmd:") < cp.stderr.index(NOTE_lo1782), cp.stderr
    outs = s["outputs"]
    assert len(outs) == 2 and outs[0] != outs[1] and s["output"] == outs[0]
    assert "cmd-half-marker" in Path(outs[0]).read_text(encoding="utf-8")
    assert "leftover-marker" in Path(outs[1]).read_text(encoding="utf-8")
    assert not list((tmp_path / ".superlite").glob("test-summary.cmd*.json")) and not list((tmp_path / ".superlite").glob("test-summary.paths*.json"))


def test_leftover_red_makes_call_red(tmp_path):
    setup_lo1782(tmp_path, b=RED_B)
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 1, cp.stderr
    s = summary_lo1782(tmp_path)
    assert (s["passed"], s["failed"]) == (1, 1), s
    assert any(f.startswith("tests/test_b.py") for f in s["failures"]), s
    red = [e for e in incidents_lo1782(tmp_path) if e.get("file") == "tests/test_b.py" and e.get("kind") == "test-failure"]
    assert red and red[0].get("task") == "T1", incidents_lo1782(tmp_path)


def test_cmd_red_leftover_green(tmp_path):
    setup_lo1782(tmp_path, a_exit=1)
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 1, cp.stderr
    s = summary_lo1782(tmp_path)
    assert s["passed"] == 1 and s["failed"] == 1, s


def test_green_call_closes_task_failures(tmp_path):
    setup_lo1782(tmp_path, b=RED_B)
    assert task(tmp_path, "tests/a.sh", "tests/test_b.py").returncode == 1
    (tmp_path / "tests" / "test_b.py").write_text(GREEN_B, encoding="utf-8")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 0, cp.stderr
    ents = [e for e in incidents_lo1782(tmp_path) if e.get("file") == "tests/test_b.py" and e.get("kind") == "test-failure"]
    assert len(ents) >= 2 and ents[0].get("task") == "T1", ents
    assert ents[-1].get("resolution") == "fixed", ents


def test_non_runnable_leftover_stays_named(tmp_path):
    setup_lo1782(tmp_path)
    cp = task(tmp_path, "tests/a.sh", "tests/c.sh")
    assert cp.returncode == 0, cp.stderr
    s = summary_lo1782(tmp_path)
    assert s["paths_not_run"] == ["tests/c.sh"] and "paths_run_after_cmd" not in s, s
    assert "run_tests: --fast paths not run: tests/c.sh (T1's" in cp.stderr, cp.stderr


def test_mixed_leftover(tmp_path):
    setup_lo1782(tmp_path)
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", "tests/c.sh", "tests/gone.py")
    s = summary_lo1782(tmp_path)
    assert s["passed"] == 2, (s, cp.stderr)
    assert s["paths_run_after_cmd"] == ["tests/test_b.py"]
    assert s["paths_not_run"] == ["tests/c.sh", "tests/gone.py"]


def test_no_fast_runner_keeps_naming(tmp_path):
    setup_lo1782(tmp_path, config={"language": "python", "test": "sh run-all.sh"})
    (tmp_path / "run-all.sh").write_text("touch run-all.ran\n", encoding="utf-8")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 0, cp.stderr
    s = summary_lo1782(tmp_path)
    assert s["passed"] == 1 and s["paths_not_run"] == ["tests/test_b.py"], s
    assert not (tmp_path / "run-all.ran").exists()


def test_passthrough_keeps_naming(tmp_path):
    setup_lo1782(tmp_path)
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", extra=("--", "-x"))
    s = summary_lo1782(tmp_path)
    assert s["paths_not_run"] == ["tests/test_b.py"] and s["passed"] == 1, (s, cp.stderr)
    assert "paths_run_after_cmd" not in s


def test_cmd_no_result_keeps_naming(tmp_path):
    setup_lo1782(tmp_path, cmd="no-such-cmd-1782", b="def test_b():\n    open('b.ran', 'w').close()\n")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 2, cp.stderr
    assert summary_lo1782(tmp_path)["paths_not_run"] == ["tests/a.sh", "tests/test_b.py"]
    assert not (tmp_path / "b.ran").exists()
    assert NOTE_lo1782 not in cp.stderr, cp.stderr
    assert "run them without --task: run_tests --fast tests/test_b.py" in cp.stderr, cp.stderr


EMPTY_B = "X = 1\n"


def check_leftover_stop(tmp_path):
    s = summary_lo1782(tmp_path)
    assert s["error"].startswith("pytest collected nothing"), s
    assert s["passed"] == 1, s
    stops = [e for e in incidents_lo1782(tmp_path) if e.get("kind") == "no-result"]
    assert stops and stops[-1].get("task") == "T1", incidents_lo1782(tmp_path)


def test_leftover_no_result_keeps_cmd_counts(tmp_path):
    setup_lo1782(tmp_path, b=EMPTY_B)
    alone = run_lo1782(tmp_path, "--fast", "tests/test_b.py")
    (tmp_path / ".superlite" / "i.jsonl").unlink()
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == alone.returncode != 0, (cp.stderr, alone.stderr)
    check_leftover_stop(tmp_path)
    assert not ledger_lines(tmp_path)[1:], ledger_lines(tmp_path)
    counts = [ln for ln in cp.stdout.splitlines() if re.fullmatch(r"\d+ \d+ \d+ [\d.]+", ln)]
    assert len(counts) == 1 and counts[0].startswith("1 0 0 "), cp.stdout


def test_leftover_limit_keeps_cmd_counts(tmp_path):
    setup_lo1782(tmp_path, b="import time\n\n\ndef test_b():\n    time.sleep(5)\n")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", extra=("--limit", "1"))
    assert cp.returncode == 2, cp.stderr
    s = summary_lo1782(tmp_path)
    assert s["passed"] == 1 and "wall-clock limit" in s["error"], s
    assert s["paths_run_after_cmd"] == ["tests/test_b.py"], s
    assert [e for e in incidents_lo1782(tmp_path) if e.get("kind") == "no-result"], incidents_lo1782(tmp_path)


def test_leftover_limit_background_first_summary_is_merged(tmp_path):
    setup_lo1782(tmp_path, b="import time\n\n\ndef test_b():\n    time.sleep(5)\n")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", extra=("--background", "--limit", "1"))
    assert cp.returncode == 0, cp.stderr
    w = wait_on(tmp_path, cp)
    assert w.returncode != 0, w.stderr
    s = summary_lo1782(tmp_path)
    assert s["passed"] == 1 and "wall-clock limit" in s["error"], s


def test_merged_run_keeps_existing_scratch_names(tmp_path):
    sl = setup_lo1782(tmp_path)
    keep = {sl / "test-summary.cmd.json": "{\"keep\": 1}", sl / "test-summary.paths.json": "{\"keep\": 2}"}
    for p, text in keep.items():
        p.write_text(text, encoding="utf-8")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 0, cp.stderr
    for p, text in keep.items():
        assert p.read_text(encoding="utf-8") == text
    assert not [p for p in sl.glob("test-summary.*-*.json") if p.name.startswith(("test-summary.cmd-", "test-summary.paths-"))]


def wait_on(tmp_path, cp):
    path = next(ln.split(": ", 1)[1] for ln in cp.stdout.splitlines() if ln.startswith("summary: "))
    return run_lo1782(tmp_path, "--wait", path)


def test_background_leftover_stop_first_summary_is_merged(tmp_path):
    setup_lo1782(tmp_path, b=EMPTY_B)
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", extra=("--background",))
    assert cp.returncode == 0, cp.stderr
    w = wait_on(tmp_path, cp)
    assert w.returncode != 0, w.stderr
    check_leftover_stop(tmp_path)


def test_background_merged_wait(tmp_path):
    setup_lo1782(tmp_path)
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", extra=("--background",))
    assert cp.returncode == 0, cp.stderr
    w = wait_on(tmp_path, cp)
    assert w.returncode == 0, w.stderr
    assert json.loads(w.stdout)["passed"] == 2


def test_merged_run_skips_project_check(tmp_path):
    setup_lo1782(tmp_path, config={"language": "python", "test": "python -m pytest {files}", "check": "touch check.ran"})
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 0, cp.stderr
    assert summary_lo1782(tmp_path)["passed"] == 2
    assert not (tmp_path / "check.ran").exists()


GATE_lo1782 = "maxapp: waiting for the build gate (cpu; 1 running, 1 waiting)"


def test_cmd_half_limit_names_runnable_leftover(tmp_path):
    setup_lo1782(tmp_path, b=GREEN_B)
    (tmp_path / "tests" / "a.sh").write_text("sleep 5\n", encoding="utf-8")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", extra=("--limit", "1"))
    assert cp.returncode == 2, cp.stderr
    assert "run them without --task: run_tests --fast tests/test_b.py" in cp.stderr, cp.stderr
    assert summary_lo1782(tmp_path)["paths_not_run"] == ["tests/test_b.py"]


def test_cmd_half_limit_keeps_worktree_flag(tmp_path):
    setup_lo1782(tmp_path, b=GREEN_B)
    (tmp_path / "tests" / "a.sh").write_text("sleep 5\n", encoding="utf-8")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", extra=("--limit", "1"))
    assert cp.returncode == 2, cp.stderr
    assert summary_lo1782(tmp_path).get("worktree") is True, summary_lo1782(tmp_path)


def inprocess(tmp_path, monkeypatch, fail):
    setup_lo1782(tmp_path)
    for k, v in {**DISK_FREE, "SUPERLITE_HOME": str(tmp_path / "home")}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(tmp_path)
    real = rt.half_run

    def half(a, half, fast, scratch, **extra):
        if half == "paths":
            raise fail
        return real(a, half, fast, scratch, **extra)

    monkeypatch.setattr(rt, "half_run", half)
    sl = tmp_path / ".superlite"
    return rt.run_main(["--task", "T1", "--plan", ".superlite/plan.md", "--fast", "tests/a.sh", "tests/test_b.py", "--log", str(sl / "i.jsonl"),
                        "--ledger", str(sl / "l.md"), "--summary", str(sl / "test-summary.json")])


def test_leftover_gate_queued_limit_is_not_started(tmp_path, monkeypatch, capsys):
    rc = inprocess(tmp_path, monkeypatch, rt.LimitHit(1.0, f"x\n{GATE_lo1782}\n", "pytest"))
    err = capsys.readouterr().err
    assert rc == 2, err
    assert "no test ran: the command was still queued at a build gate" in err, err
    assert not [e for e in incidents_lo1782(tmp_path) if e.get("kind") == "no-result"], incidents_lo1782(tmp_path)
    s = summary_lo1782(tmp_path)
    assert s["passed"] == 1 and s["error"].startswith("not started: queued at the build gate"), s


def test_leftover_crash_prints_traceback_and_line(tmp_path, monkeypatch, capsys):
    rc = inprocess(tmp_path, monkeypatch, RuntimeError("boom-1782"))
    err = capsys.readouterr().err
    assert rc == 2, err
    assert "Traceback" in err and "boom-1782" in err, err
    assert "run_tests: crashed in the leftover --fast run: RuntimeError('boom-1782')" in err, err


# --- from test_run_tests_run_1787.py --------------------------------------------------------------------------
# #1787: `run_tests --run CMD` records an ad-hoc command with an exit-code verdict.
GREEN_run1787 = "printf '=== 3 passed, 1 skipped in 0.50s ===\\n'"
RED_run1787 = "printf '=== 1 failed, 2 passed in 0.40s ===\\n'; exit 1"


@pytest.fixture
def proj_run1787(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "python", "test": "pytest -q", "setup": "touch setup.ran"}), encoding="utf-8")
    return tmp_path


def run_run1787(proj_run1787, *args, timeout=120):
    env = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_SL", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *map(str, args)],
                          capture_output=True, text=True, cwd=proj_run1787, env=env, encoding="utf-8", timeout=timeout)


def summary_run1787(proj_run1787):
    return json.loads((proj_run1787 / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def _tests_lines_run1787(proj_run1787):
    p = proj_run1787 / ".superlite" / "progress.md"
    return [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.startswith("- tests")] if p.exists() else []


def incidents_run1787(proj_run1787):
    p = proj_run1787 / ".superlite" / "incidents.jsonl"
    return p.read_bytes() if p.exists() else b""


def test_run_green_without_count_is_one_passed(proj_run1787):
    r = run_run1787(proj_run1787, "--run", "true")
    assert r.returncode == 0, r.stderr
    s = summary_run1787(proj_run1787)
    assert (s["passed"], s["failed"], s["mode"], s["scope"], s["recorded"]) == (1, 0, "recorded", "adhoc", "true")
    lines = _tests_lines_run1787(proj_run1787)
    assert len(lines) == 1 and re.match(r"^- tests adhoc passed=1 failed=0 skipped=0 seconds=[\d.]+ recorded$", lines[0])
    assert incidents_run1787(proj_run1787) == b""


def test_run_red_without_count_is_one_failed(proj_run1787):
    r = run_run1787(proj_run1787, "--run", "exit 3")
    assert r.returncode == 1
    s = summary_run1787(proj_run1787)
    assert (s["failed"], s["passed"]) == (1, 0)
    assert any("exit 3 from `exit 3`" in str(f) for f in s["failures"])
    assert "failed=1" in _tests_lines_run1787(proj_run1787)[-1]
    assert incidents_run1787(proj_run1787) == b""


def test_run_counted_output_uses_counts(proj_run1787):
    r = run_run1787(proj_run1787, "--run", GREEN_run1787)
    assert r.returncode == 0, r.stderr
    s = summary_run1787(proj_run1787)
    assert (s["passed"], s["skipped"]) == (3, 1)
    r = run_run1787(proj_run1787, "--run", RED_run1787)
    assert r.returncode == 1
    s = summary_run1787(proj_run1787)
    assert (s["failed"], s["passed"]) == (1, 2)


def test_run_scope_word(proj_run1787):
    assert run_run1787(proj_run1787, "--run", "true", "--scope", "loop").returncode == 0
    assert summary_run1787(proj_run1787)["scope"] == "loop"
    assert _tests_lines_run1787(proj_run1787)[-1].startswith("- tests loop ")
    assert run_run1787(proj_run1787, "--run", "true", "--scope", "full").returncode == 2


@pytest.mark.parametrize("extra", [["--task", "T1"], ["--fast", "x.py"], ["--full"], ["--affected"], ["--record"], ["--wait"],
                                   ["--remote", "true"], ["--base-skips"], ["--", "-x"]])
def test_run_refuses_other_modes(proj_run1787, extra):
    r = run_run1787(proj_run1787, "--run", "true", *extra)
    assert r.returncode == 2, r.stderr
    assert f"run_tests: --run runs alone; it cannot be combined with {extra[0]}\n" in r.stderr
    assert _tests_lines_run1787(proj_run1787) == []


def test_run_background_then_wait(proj_run1787):
    r = run_run1787(proj_run1787, "--run", "printf '2 passed\\n'", "--background")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().splitlines()[-1].startswith("wait:")
    path = re.search(r"^summary: (.+)$", r.stdout, re.M).group(1)
    w = run_run1787(proj_run1787, "--wait", path)
    assert w.returncode == 0, w.stderr + w.stdout
    assert json.loads(w.stdout)["passed"] == 2
    r = run_run1787(proj_run1787, "--run", "exit 1", "--background")
    path = re.search(r"^summary: (.+)$", r.stdout, re.M).group(1)
    assert run_run1787(proj_run1787, "--wait", path).returncode == 1


def test_run_writes_no_full_summary_or_stamp(proj_run1787):
    r = run_run1787(proj_run1787, "--run", "true")
    assert r.returncode == 0
    assert not (proj_run1787 / ".superlite" / "test-summary-full.json").exists()
    assert "unit layer stamped" not in r.stderr


def test_remote_count_less_unchanged(proj_run1787):
    r = run_run1787(proj_run1787, "--remote", "true")
    assert r.returncode == 1
    assert "no tests ran:" in r.stderr
    assert _tests_lines_run1787(proj_run1787) == []


def test_run_zero_total_is_no_pass(proj_run1787):
    r = run_run1787(proj_run1787, "--run", "printf 'Executed 0 tests, with 0 failures\\n'")
    assert r.returncode == 1, r.stderr
    assert "no tests ran:" in r.stderr
    assert _tests_lines_run1787(proj_run1787) == []
    assert summary_run1787(proj_run1787)["passed"] == 0


@pytest.mark.parametrize("code", [126, 127])
def test_run_start_errors_stay_stops(proj_run1787, code):
    r = run_run1787(proj_run1787, "--run", f"exit {code}")
    assert r.returncode == 2, r.stderr
    assert _tests_lines_run1787(proj_run1787) == []
    assert incidents_run1787(proj_run1787) == b""


def test_run_fleet_wait_reports_green_and_red(proj_run1787, monkeypatch, capsys):
    from superlite.fleet import io
    s1, s2 = proj_run1787 / "s1.json", proj_run1787 / "s2.json"
    assert run_run1787(proj_run1787, "--run", "true", "--background", "--summary", s1).returncode == 0
    assert run_run1787(proj_run1787, "--run", "exit 1", "--background", "--summary", s2).returncode == 0
    for s in (s1, s2):
        assert run_run1787(proj_run1787, "--wait", s).returncode in (0, 1)
    sd = proj_run1787 / ".superlite"
    (sd / "fleet").mkdir(exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}}), encoding="utf-8")
    monkeypatch.chdir(proj_run1787)
    io.main(["wait", "--wave", "--tests", str(s1), "--tests", str(s2), "--timeout", "120000", "--plan", str(sd)])
    out = capsys.readouterr().out.splitlines()
    assert any(ln.startswith(f"tests {s1} GREEN") for ln in out), out
    assert any(ln.startswith(f"tests {s2} RED") for ln in out), out


# ---- #2013: pointer hygiene, newer-run write guards, foreground full error retention, completion orders ----
def test_2013_fg_full_clears_stale_pointer_and_keeps_bg_logs(tmp_path):
    proj = project(tmp_path, "pass")
    sl = proj / ".superlite"
    sl.mkdir()
    bg = sl / "test-summary-20261212T100000-1-abcdef.json"
    bg_log = bg.with_suffix(".log")
    bg.write_text(json.dumps({"started": 100.0, "mode": "full", "passed": 0, "failed": 1, "skipped": 0,
                              "error": "no tests ran", "failures": ["no tests ran"]}), encoding="utf-8")
    bg_log.write_text("bg failure output\n", encoding="utf-8")
    (sl / "test-summary.latest").write_text(json.dumps({"id": "old", "summary": str(bg), "started": 100.0, "mode": "full"}), encoding="utf-8")
    r = run("run_tests", "--full", cwd=proj)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not (sl / "test-summary.latest").exists()
    assert bg.is_file() and bg_log.is_file()
    cur = json.loads((sl / "test-summary.json").read_text(encoding="utf-8"))
    full = json.loads((sl / "test-summary-full.json").read_text(encoding="utf-8"))
    assert cur["run_id"] and cur["run_id"] == full["run_id"] and cur["passed"] == 2


def test_2013_fg_full_error_stamps_started_and_survives_fast_run(tmp_path):
    from superlite.orchestrator import ledger
    proj = project(tmp_path, "pass")
    sl = proj / ".superlite"
    sl.mkdir()
    # First a green full run
    assert run("run_tests", "--full", cwd=proj).returncode == 0
    # Then a foreground full run with no tests collected (exit 5 -> no_result)
    (proj / "test_pass.py").write_text("x = 1\n", encoding="utf-8")
    r_err = run("run_tests", "--full", cwd=proj)
    assert r_err.returncode == 1
    err_copy = sl / "test-summary-full-error.json"
    assert err_copy.is_file()
    err_data = json.loads(err_copy.read_text(encoding="utf-8"))
    assert isinstance(err_data.get("started"), float) and err_data.get("run_id") and err_data.get("error")
    # Later fast run must not erase the foreground full error
    (proj / "test_pass.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    assert run("run_tests", "--fast", "test_pass.py", cwd=proj).returncode == 0
    assert json.loads((sl / "test-summary.json").read_text(encoding="utf-8"))["mode"] == "fast"
    runs = ledger.run_summaries(sl / "test-summary.json")
    assert any(r.get("run_id") == err_data["run_id"] for r in runs)


def test_2013_reverse_completion_orders_and_three_run_pointer_retention(tmp_path):
    from superlite.orchestrator import ledger
    rt = importlib.import_module("superlite.workflow.run_tests")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    pub = sl / "test-summary.json"
    c_pass = {"passed": 22, "failed": 0, "skipped": 0, "skipped_tests": []}
    c_fail = {"passed": 10, "failed": 1, "skipped": 0, "skipped_tests": []}

    # 1) Overlapping foreground full runs finishing in reverse start order: newer failure stays
    rt.write_summary(pub, "full", c_fail, [("a.py", 1, "test_x: bad")], 1.0, started=200.0)
    rt.write_summary(pub, "full", c_pass, [], 1.0, started=100.0)
    assert json.loads(pub.read_text(encoding="utf-8"))["failed"] == 1
    assert json.loads((sl / "test-summary-full.json").read_text(encoding="utf-8"))["failed"] == 1

    # 2) Older background full finishes after newer foreground full: skips clobbering and unlinks stale pointer
    bg_path = sl / "test-summary-20261212T100000-1-111111.json"
    rt.atomic_write(rt.pointer_path(pub), json.dumps({"id": "bg1", "summary": str(bg_path), "started": 150.0, "mode": "full"}))
    rt.write_summary(bg_path, "full", c_pass, [], 1.0, started=150.0)
    ns = type("A", (), {"run_id": "bg1", "publish": str(pub), "summary": str(bg_path)})()
    rt.publish_summary(ns)
    assert json.loads(pub.read_text(encoding="utf-8"))["failed"] == 1
    assert not rt.pointer_path(pub).exists()

    # 3) Fast run starts & finishes during an in-flight failing background full run: pointer kept!
    sl2 = tmp_path / "case3"
    sl2.mkdir()
    pub2 = sl2 / "test-summary.json"
    bg2 = sl2 / "test-summary-20261212T100000-1-222222.json"
    rt.atomic_write(rt.pointer_path(pub2), json.dumps({"id": "bg2", "summary": str(bg2), "started": 100.0, "mode": "full"}))
    rt.write_summary(pub2, "fast", {"passed": 3, "failed": 0, "skipped": 0, "skipped_tests": []}, [], 0.2, started=150.0)
    assert rt.pointer_path(pub2).exists()  # fast run never unlinks .latest
    rt.write_summary(bg2, "full", {"passed": 0, "failed": 0, "skipped": 0, "skipped_tests": []}, [], 1.0, error="no tests ran", started=100.0)
    rt.publish_summary(type("A", (), {"run_id": "bg2", "publish": str(pub2), "summary": str(bg2)})())
    assert rt.pointer_path(pub2).exists()
    assert ledger.newest_summary_path(pub2) == bg2

    # 4) Three-run sequence: bg full starts -> newer fg full fails -> fast overwrites primary -> bg full finishes -> pointer kept, newest_summary_path returns fg full fail
    sl3 = tmp_path / "case4"
    sl3.mkdir()
    pub3 = sl3 / "test-summary.json"
    bg3 = sl3 / "test-summary-20261212T100000-1-333333.json"
    rt.atomic_write(rt.pointer_path(pub3), json.dumps({"id": "bg3", "summary": str(bg3), "started": 100.0, "mode": "full"}))
    rt.write_summary(pub3, "full", c_fail, [("a.py", 1, "test_x: bad")], 1.0, started=200.0)
    rt.write_summary(pub3, "fast", {"passed": 3, "failed": 0, "skipped": 0, "skipped_tests": []}, [], 0.2, started=250.0)
    rt.write_summary(bg3, "full", c_pass, [], 1.0, started=100.0)
    rt.publish_summary(type("A", (), {"run_id": "bg3", "publish": str(pub3), "summary": str(bg3)})())
    assert rt.pointer_path(pub3).exists()
    assert ledger.newest_summary_path(pub3) == sl3 / "test-summary-full.json"


def test_2013_legacy_primary_only_error_preserved_before_fast_overwrite_and_record_pointer_guard(tmp_path):
    from superlite.orchestrator import ledger
    rt = importlib.import_module("superlite.workflow.run_tests")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    pub = sl / "test-summary.json"
    p_pass = sl / "test-summary-full.json"
    p_pass.write_text(json.dumps({"mode": "full", "started": 100.0, "passed": 22, "failed": 0, "skipped": 0}), encoding="utf-8")
    pub.write_text(json.dumps({"mode": "full", "started": 100.0, "passed": 0, "failed": 1, "skipped": 0, "error": "no tests ran", "failures": ["no tests ran"]}), encoding="utf-8")
    os.utime(p_pass, (2000, 2000))
    os.utime(pub, (2000, 2000))
    rt.write_summary(pub, "fast", {"passed": 1, "failed": 0, "skipped": 0, "skipped_tests": []}, [], 0.1, started=300.0)
    err_copy = sl / "test-summary-full-error.json"
    assert err_copy.is_file() and int(err_copy.stat().st_mtime) == 2000
    assert ledger.run_summaries(pub)[0]["mode"] == "fast"
    # Newer live background pointer is preserved when an older --record completes
    sl2 = tmp_path / "rec"
    sl2.mkdir()
    pub2 = sl2 / "test-summary.json"
    live_bg = sl2 / "test-summary-20261212T100000-1-livebg.json"
    live_bg.with_suffix(".pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
    rt.atomic_write(rt.pointer_path(pub2), json.dumps({"id": "livebg", "summary": str(live_bg), "started": time.time() + 60, "mode": "full"}))
    rt.clear_stale_pointer(pub2, started=time.time(), run_id="rec1", mode="recorded")
    assert rt.pointer_path(pub2).exists()


def test_2013_review_run_id_scoping_wait_dead_record_guard_and_bg_fast_preserve(tmp_path, monkeypatch):
    rt = importlib.import_module("superlite.workflow.run_tests")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    pub = sl / "test-summary.json"
    counts = {"passed": 1, "failed": 0, "skipped": 0, "skipped_tests": []}

    # (2a) CURRENT_RUN_ID does not leak after run_main (normal exit or exception); direct write_summary calls stay distinct
    monkeypatch.chdir(tmp_path)
    assert rt.run_main(["--record", "--passed", "1", "--command", "x.sh", "--summary", str(pub), "--ledger", str(sl / "p.md")]) == 0
    assert rt.CURRENT_RUN_ID is None
    with pytest.raises(SystemExit):
        rt.run_main(["--help"])
    assert rt.CURRENT_RUN_ID is None
    rt.write_summary(sl / "d1.json", "fast", counts, [], 0.1, started=10.0)
    rt.write_summary(sl / "d2.json", "fast", counts, [], 0.1, started=10.0)
    d1 = json.loads((sl / "d1.json").read_text(encoding="utf-8"))
    d2 = json.loads((sl / "d2.json").read_text(encoding="utf-8"))
    assert d1["run_id"] != d2["run_id"]

    # (2b) wait_background dead summary stamps dead run's own run_id (not waiter's) and never clobbers a newer primary
    sl_dead = tmp_path / "dead"
    sl_dead.mkdir()
    pub_dead = sl_dead / "test-summary.json"
    dead_rid = "20261212T100000-999999-dead01"
    mine = sl_dead / f"test-summary-{dead_rid}.json"
    mine.with_suffix(".pid").write_text("999999\n", encoding="utf-8")
    mine.with_suffix(".meta").write_text(json.dumps({"started": 100.0, "mode": "full", "limit": 60.0}), encoding="utf-8")
    rt.atomic_write(rt.pointer_path(pub_dead), json.dumps({"id": dead_rid, "summary": str(mine), "started": 100.0, "mode": "full"}))
    # Newer full verdict already sits at primary
    rt.write_summary(pub_dead, "full", {"passed": 22, "failed": 0, "skipped": 0, "skipped_tests": []}, [], 1.0, started=200.0)
    monkeypatch.setattr(rt, "pid_gone", lambda p: 999999)
    assert rt.run_main(["--wait", str(mine), "--summary", str(pub_dead)]) == 1
    assert rt.CURRENT_RUN_ID is None
    dead_data = json.loads(mine.read_text(encoding="utf-8"))
    assert dead_data["run_id"] == dead_rid and dead_data["started"] == 100.0
    assert json.loads(pub_dead.read_text(encoding="utf-8"))["passed"] == 22  # newer primary not clobbered

    # (3) record_run with older started must not corrupt a newer full summary at primary with scope/recorded
    sl_rec = tmp_path / "rec_guard"
    sl_rec.mkdir()
    pub_rec = sl_rec / "test-summary.json"
    rt.write_summary(pub_rec, "full", {"passed": 22, "failed": 0, "skipped": 0, "skipped_tests": []}, [], 1.0, started=500.0)
    newer_ptr_bg = sl_rec / "test-summary-20261212T100000-1-live99.json"
    newer_ptr_bg.with_suffix(".pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
    rt.atomic_write(rt.pointer_path(pub_rec), json.dumps({"id": "live99", "summary": str(newer_ptr_bg), "started": 600.0, "mode": "full"}))
    rec_ns = type("A", (), {"passed": 3, "failed": 0, "skipped": 0, "seconds": 0.5, "command": "ext.sh",
                            "scope": "external", "summary": str(pub_rec), "ledger": str(sl_rec / "p.md"), "started": 100.0})()
    assert rt.record_run(rec_ns) == 0
    cur_rec = json.loads(pub_rec.read_text(encoding="utf-8"))
    assert cur_rec["mode"] == "full" and cur_rec["passed"] == 22 and "recorded" not in cur_rec and "scope" not in cur_rec
    assert rt.pointer_path(pub_rec).exists()

    # (4) publish_summary for a background fast run preserves a legacy primary-only full error before overwriting
    sl_bg = tmp_path / "bg_fast"
    sl_bg.mkdir()
    pub_bg = sl_bg / "test-summary.json"
    pub_bg.write_text(json.dumps({"mode": "full", "started": 100.0, "passed": 0, "failed": 1, "skipped": 0,
                                  "error": "no tests ran", "failures": ["no tests ran"]}), encoding="utf-8")
    os.utime(pub_bg, (2000, 2000))
    bg_fast = sl_bg / "test-summary-20261212T100500-1-fast01.json"
    rt.atomic_write(rt.pointer_path(pub_bg), json.dumps({"id": "fast01", "summary": str(bg_fast), "started": 300.0, "mode": "fast"}))
    rt.write_summary(bg_fast, "fast", counts, [], 0.1, started=300.0)
    rt.publish_summary(type("A", (), {"run_id": "fast01", "publish": str(pub_bg), "summary": str(bg_fast)})())
    err_copy = sl_bg / "test-summary-full-error.json"
    assert err_copy.is_file() and int(err_copy.stat().st_mtime) == 2000
    assert json.loads(pub_bg.read_text(encoding="utf-8"))["mode"] == "fast"
