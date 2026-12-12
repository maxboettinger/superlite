"""Dispatch and finish: task dispatch, assignment, build primes, holds, start gates, worktrees and the finish step."""
from __future__ import annotations

import ast
import copy
import fnmatch
import json
import os
import pytest
import shutil
import subprocess
import sys
import time
import superlite.core.stores.archive as core_archive

from datetime import datetime
from hook_cmd import hook_argv
from pathlib import Path
from helpers import PLAN_TOOLS, PREDICT, ROOT as ROOT_plan_tools, SCRIPTS, make_plan, pt, run as run_plan_tools
from helpers.backlog import bk, bl, cli as cli_jira_named_claude_md_1267, load
from helpers.fleet import _go, brief_calls, dwld, fleet_remote_worker_world as world_send_records_block_1315, plan_for, rw, world
from helpers.reporting import fixture, go as go_finish_last_full_498
from helpers.run_scripts import run as run_finish_rulings_1580
from helpers.workflow import HERE, MECH, PY, SPAWN_FREE_ENV as ENV, finish_out as finish_out_finish_closeout, mech_plan
from helpers.workflow import routing_plan as plan, run_folder as run_folder_finish_closeout, setup_run, spawn_free_git as git
from helpers.workflow import spawn_free_run as run_spawn_free, spawn_free_write as write, task, transcript
from helpers.workflow import wave0_plan as plan_dispatch_committed_hold
from superlite import cli
from superlite.core import state
from superlite.feedback import cli as feedback
from superlite.fleet import io, wire as _fleet_wire
from superlite.gitops import autocommit, run_archive, trees
from superlite.metrics import usage as metrics
from superlite.orchestrator import budget, history, orchestrator, pool as poolmod, routing, wave0
from superlite.plan import next_tasks, next_tasks as nt
from superlite.reporting import report
from superlite.testing import suite_stamp as ss
from superlite.workflow import assign, build_prime, dispatch, dispatch as dispatchmod, dispatch as dp, findings, finish, plan_tools
from superlite.workflow import run_tests as rt, start_gate, worktree
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]
from unit.reporting_support import _git, _sd, _wt
from helpers.fleet import fleet_io_world
from superlite.reporting import compact_text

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


# ---- test_coordinator_doc_images
ROOT = Path(__file__).resolve().parents[2]

HOOK = hook_argv("block-coordinator-edits")

_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"

BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")

LINE = ("- New code belongs to an implementer task. You may write only docs/plans/**, docs/*/plans/**, "
        "SPEC*.md, docs/**/*.md, docs/** images (png, jpg, jpeg, gif, svg, webp), any docs.md and "
        ".superlite/**, rm a file or folder git does not track and no task Owns, and write or rm a git-ignored path no task Owns.")

@pytest.fixture
def proj(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "pool.json").write_text("{}")
    return tmp_path

def run(proj, tool, tool_input, **extra):
    raw = json.dumps({"tool_name": tool, "tool_input": tool_input, **extra})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
    for k in ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_STATE_DIR", "SUPERLITE_SESSION_ID"):
        env.pop(k, None)
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env)

def last_row(proj):
    return json.loads((proj / ".superlite" / "incidents.jsonl").read_text().splitlines()[-1])

@pytest.mark.parametrize("ext", ["png", "jpg", "jpeg", "gif", "svg", "webp"])
@pytest.mark.parametrize("absolute", [True, False])
def test_write_doc_image_passes(proj, ext, absolute):
    rel = f"docs/ui/mock.{ext}"
    r = run(proj, "Write", {"file_path": str(proj / rel) if absolute else rel})
    assert r.returncode == 0, r.stderr

@pytest.mark.parametrize("rel", ["src/mock.png", "docs/../src/a.png"])
def test_image_outside_docs_blocks(proj, rel):
    assert run(proj, "Write", {"file_path": rel}).returncode == 2

def test_human_mode_doc_image_blocks(proj):
    (proj / ".superlite" / "orchestrator.json").write_text(json.dumps({"mode": "human", "approved": False}))
    assert run(proj, "Write", {"file_path": "docs/ui/mock.png"}).returncode == 2

def test_block_message_line(proj):
    r = run(proj, "Write", {"file_path": "src/a.py"})
    assert r.returncode == 2 and LINE in r.stderr

def test_rows_carry_rule_and_cwd(proj):
    r = run(proj, "Write", {"file_path": "src/a.py"}, cwd="/w/x")
    assert r.returncode == 2
    row = last_row(proj)
    assert row["rule"] == "code" and row["cwd"] == "/w/x"
    run(proj, "Write", {"file_path": ".superlite/orchestrator.json"}, cwd="/w/x")
    assert last_row(proj)["rule"] == "protected"
    run(proj, "Write", {"file_path": "src/a.py"})
    assert last_row(proj)["cwd"] == ""
    (proj / ".superlite" / "fleet.json").write_text('{"on": true}')
    r = run(proj, "Agent", {"subagent_type": "superlite:implementer"}, cwd="/w/x")
    assert r.returncode == 2
    row = last_row(proj)
    assert row["rule"] == "fleet" and row["cwd"] == "/w/x"

def test_human_rule_row(proj):
    (proj / ".superlite" / "orchestrator.json").write_text(json.dumps({"mode": "human", "approved": False}))
    run(proj, "Write", {"file_path": "src/a.py"}, cwd="/w/x")
    assert last_row(proj)["rule"] == "human"


# ---- test_coordinator_research_texts_1717
GUARD = hook_argv("block-coordinator-edits")

SDD = ROOT / "skills" / "subagent-driven-development" / "SKILL.md"

TOOLS = ROOT / "skills" / "using-superlite" / "references" / "claude-code-tools.md"

def agent(proj, subagent_type):
    ti = {"subagent_type": subagent_type, "model": "sonnet"}
    raw = json.dumps({"tool_name": "Agent", "tool_input": ti})
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "CLAUDE_CODE_ENTRYPOINT")
           and not k.startswith("SUPERLITE_")}
    env["CLAUDE_PROJECT_DIR"] = str(proj)
    env["SUPERLITE_STATE_DIR"] = str(Path(proj) / ".superlite")
    return subprocess.run([BASH, *GUARD], input=raw, capture_output=True, text=True, env=env)

def test_researcher_block_names_explore(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "orchestrator.json").write_text('{"mode": "human", "approved": false}')
    r = agent(tmp_path, "superlite:researcher")
    assert r.returncode == 2
    assert "Human orchestrator: no build starts until the human approves the plan." in r.stderr
    assert "Until the approval, read with Agent Explore (model: sonnet)." in r.stderr
    for ok in ("Explore", "Plan", "claude-code-guide"):
        assert agent(tmp_path, ok).returncode == 0, ok

def test_tools_row_names_researcher_limits():
    line = next(l for l in TOOLS.read_text().splitlines() if l.startswith("| Dispatch an agent |"))
    clause = ("; fleet on or off, the researcher's full command list is in `agents/researcher.md`; "
              "a read that needs another command, ssh, or a path the researcher cannot open stays in main")
    assert clause in line
    assert line.index(clause) > line.index("(its built-in default is haiku)")
    assert "fleet on or off" in line.split("fleet off:")[1].split("(its built-in default is haiku)")[1]

def test_sdd_order_line_keeps_then_log():
    line = next(l for l in SDD.read_text().splitlines() if l.startswith("Order: plan ->"))
    assert line.endswith("repeat until lint passes. Run each round's `THEN LOG` line.")


# ---- test_plan_tools (helpers only)
CONFIG = ROOT_plan_tools / "skills" / "subagent-driven-development" / "config"


# ---- test_stable_split (helpers only)
DISPATCH = "dispatch"

NEXT_TASKS = "next_tasks"


# ---- test_routing (helpers only)
def mixed(tmp_path):
    """T1 design -> T2 mechanical (critical path); T3 mechanical off the path; T4 design off the path."""
    return plan(tmp_path, [task("T1", False, 5, "pkg.t1.f(x: int) -> int"), task("T2", True, 1.5, "pkg.t2.f(x: int) -> int", "pkg.t1.f(x: int) -> int"),
                           task("T3", True, 1.5, "pkg.t3.f(x: int) -> int"), task("T4", False, 3, "pkg.t4.f(x: int) -> int")],
                [("T1", "T2")])


# ---- test_metrics_history (helpers only)
METRICS = "metrics"

BUDGET = "budget"


# ---- test_coordinator_run_scope
# #112: the coordinator's cost covers the run alone (from the first dispatch to the transcript's end), the whole
# session is reported beside it; reconcile, budget and the report read the right one.
OPUS = "claude-opus-5-5"

def _ms(hms: str) -> int:
    return int(datetime.fromisoformat(f"2026-10-18T{hms}+00:00").timestamp() * 1000)

def _turn(mid, hms, ctx, tool=None):
    content = [{"type": "tool_use", "id": f"tu-{mid}", "name": tool, "input": {"description": "x"}}] if tool else [{"type": "text", "text": "x"}]
    return {"type": "assistant", "timestamp": f"2026-10-18T{hms}Z",
            "message": {"id": mid, "model": OPUS, "content": content,
                        "usage": {"input_tokens": 10, "output_tokens": 100, "cache_read_input_tokens": ctx, "cache_creation_input_tokens": 50}}}

DESIGN = [("d0", "09:00:00", 50_000, None), ("d1", "09:00:01", 50_000, None), ("d2", "09:00:02", 50_000, None),
          ("x0", "09:30:00", 50_000, "Agent")]  # brainstorming, planning, an Explore agent: before the run

RUN = [("p0", "10:13:10", 1_000, "Agent"), ("w0", "10:13:12", 1_200, None),  # the first dispatch, then the run
       ("r0", "10:14:00", 1_400, None), ("r1", "10:14:01", 1_600, None), ("r2", "10:14:02", 1_800, None), ("r3", "10:14:03", 2_000, None)]

def _cost(turns) -> float:
    price = metrics.load_prices()["opus"]
    return sum(metrics.cost_of({"input": 10, "output": 100, "cache_read": ctx, "cache_write_5m": 50, "cache_write_1h": 0}, price)
               for _, _, ctx, _ in turns)

def session_with_design(tmp_path):
    """<proj>/sess.jsonl: design turns, then the first dispatch (10:13:10) and the run; one agent starting at 10:13:20."""
    proj = tmp_path / "proj"
    (proj / "sess" / "subagents").mkdir(parents=True)
    lines = []
    for mid, hms, ctx, tool in DESIGN + RUN:
        lines += [_turn(mid, hms, ctx, tool), _turn(mid, hms, ctx, tool)]  # a repeated snapshot: counted once
    (proj / "sess.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    agent = proj / "sess" / "subagents" / "agent-a.jsonl"
    transcript(agent, [("Implement T1 slug", [("Bash", "")], "Status: DONE")])  # entries from 10:13:20
    sl = tmp_path / ".superlite"
    sl.mkdir()
    rows = [{"ev": "launch", "t": _ms("10:13:15"), "agent_id": "a", "type": "superlite:implementer", "model": "sonnet", "desc": "T1 slug"},
            {"ev": "stop", "t": _ms("10:14:30"), "agent_id": "a", "type": "superlite:implementer", "transcript": str(agent), "last": "Status: DONE"}]
    (sl / "metrics.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return sl

def test_coordinator_counts_from_the_first_dispatch_and_keeps_the_session_total(tmp_path):
    sl = session_with_design(tmp_path)
    co = json.loads(run_plan_tools(METRICS, "--dir", sl, "--json", "--all", cwd=tmp_path).out)["coordinator"]
    assert co["scope"] == "run" and co["turns"] == len(RUN)
    assert abs(co["cost_usd"] - _cost(RUN)) < 1e-6
    assert co["context_peak"] == 2_060 and co["duration_s"] == 53.0  # 10:13:10 -> 10:14:03, no design context
    assert co["session"]["turns"] == len(DESIGN + RUN) and abs(co["session"]["cost_usd"] - _cost(DESIGN + RUN)) < 1e-6
    assert "session $" in run_plan_tools(METRICS, "--dir", sl, cwd=tmp_path).out

def test_reconcile_compares_the_session_total_with_the_stream_log(tmp_path):
    sl = session_with_design(tmp_path)
    log = tmp_path / "stream.jsonl"
    log.write_text(json.dumps({"type": "result", "total_cost_usd": 1.0}) + "\n", encoding="utf-8")
    rc = json.loads(run_plan_tools(METRICS, "--dir", sl, "--reconcile", log, cwd=tmp_path).out)
    assert abs(rc["coordinator_usd"] - _cost(RUN)) < 1e-6 and abs(rc["coordinator_session_usd"] - _cost(DESIGN + RUN)) < 1e-6
    assert abs(rc["metrics_usd"] - (rc["coordinator_session_usd"] + rc["agents_usd"])) < 1e-6

def test_budget_and_report_split_the_run_from_the_session(tmp_path):
    sl = session_with_design(tmp_path)
    p = mech_plan(tmp_path, 1)
    b = json.loads(run_plan_tools(BUDGET, "--plan", p, "--dir", sl, "--json", cwd=tmp_path).out)
    assert b["coordinator_usd"] == round(_cost(RUN), 3)
    c = report.collect(p, sl)
    cs = c["cost_split"]
    assert abs(cs["coordinator_usd"] - _cost(RUN)) < 1e-6 and abs(cs["coordinator_session_usd"] - _cost(DESIGN + RUN)) < 1e-6
    assert cs["coordinator"] == {"turns": len(RUN), "context_median": 1_660, "context_peak": 2_060, "compactions": 0, "pre_tokens": 0}
    assert f"coordinator ${_cost(RUN):.2f} ({len(RUN)} turns, context median 1.7k, peak 2.1k; session ${_cost(DESIGN + RUN):.2f})" in report.render(c)

def test_without_any_agent_the_coordinator_is_the_whole_session(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    lines = [_turn(mid, hms, ctx, tool) for mid, hms, ctx, tool in DESIGN]
    (proj / "s.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "metrics.jsonl").write_text(json.dumps({"session_transcript": str(proj / "s.jsonl")}) + "\n", encoding="utf-8")
    co = metrics.coordinator_record(sl)
    assert co["scope"] == "session" and co["turns"] == len(DESIGN) == co["session"]["turns"]
    assert co["cost_usd"] == co["session"]["cost_usd"]


# ---- test_coordinator_target
# #112: the coordinator has a measured cost target per committed task: the report shows the cost per task against
# it, and the budget line hints when the run is above it (from 3 committed tasks on).
def _collected(co_usd, n_tasks):
    """The shape `report.collect` returns, reduced to what `render` reads for the cost split."""
    tasks = [{"task": f"T{i}", "model": "sonnet", "pred_min": 1.0, "actual_min": 1.0, "delta": {"abs": 0.0, "pct": 0.0},
              "cost_usd": 0.1, "first_time_pass": True} for i in range(1, n_tasks + 1)]
    return {"projection_note": "projection: n/a",
            "headline": {k: {"projected": None, "actual": 1} for k in ("wall_min", "cost_usd_agents", "task_min", "agents")},
            "cost_split": {"agents_usd": 0.4, "rework_usd": 0.0, "coordinator_usd": co_usd, "coordinator_session_usd": None,
                           "coordinator": None, "total_usd": 0.4 + (co_usd or 0.0)},
            "concurrency": {"peak": 1, "projected_peak": None},
            "critical_path": {"actual": [], "projected": None, "projected_min": None},
            "model_mix": {}, "coordinator_cost_by_model": None,
            "quality": {"tests": None, "first_time_pass": n_tasks, "first_time_n": n_tasks, "rework_dispatches": 0, "open_incidents": 0},
            "tasks": tasks}

def test_report_shows_per_task_cost():
    txt = report.render(_collected(6.0, 4))
    split = next(ln for ln in txt.splitlines() if ln.startswith("cost split:"))
    assert "coordinator per task $1.50 (target $1.00)" in split

def test_report_without_tasks_omits_the_per_task_line():
    split = next(ln for ln in report.render(_collected(6.0, 0)).splitlines() if ln.startswith("cost split:"))
    assert "per task" not in split
    split = next(ln for ln in report.render(_collected(None, 4)).splitlines() if ln.startswith("cost split:"))
    assert "per task" not in split  # no coordinator transcript: nothing to divide

def test_target_constant_is_shared():
    assert budget.COORDINATOR_TARGET_USD == 1.00 and report.COORDINATOR_TARGET_USD is budget.COORDINATOR_TARGET_USD

def _budget_for(tmp_path, monkeypatch, co_usd, committed):
    p = mech_plan(tmp_path, 4)
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "progress.md").write_text("".join(f"- commit T{i} abc{i}\n" for i in range(1, committed + 1)), encoding="utf-8")
    co = {"cost_usd": co_usd, "turns": 5, "context_median": 1_000, "context_peak": 2_000, "session": {"cost_usd": co_usd}}
    monkeypatch.setattr(metrics, "coordinator_record", lambda *a, **k: co)
    monkeypatch.setattr(metrics, "agents_cost", lambda *a, **k: 0.5)
    return budget.compute(p, sl)

def test_budget_hint_above_target(tmp_path, monkeypatch):
    b = _budget_for(tmp_path, monkeypatch, 4.5, 3)  # $1.50 per committed task
    assert b["hint"] and "$1.50 per committed task" in b["hint"] and "$1.00" in b["hint"]
    assert "$1.50 per committed task" in budget.line(b)

@pytest.mark.parametrize("co_usd,committed", [(2.7, 3), (6.0, 2)])  # $0.90 per task; above target but only 2 committed tasks
def test_budget_no_hint_below_target_or_under_three_tasks(tmp_path, monkeypatch, co_usd, committed):
    b = _budget_for(tmp_path, monkeypatch, co_usd, committed)
    assert not b["hint"] or "per committed task" not in b["hint"]


# ---- test_debug_inline_wording
# `/superlite:debug` without a plan fixes inline; fixers run only inside a plan run.
def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")

def test_debug_command_fixes_inline():
    t = read("commands/debug.md")
    assert "Fix inline" in t
    assert "Fixes go to fix-only agents by tier" not in t

def test_debug_command_scopes_fixers_to_plan_runs():
    assert "only inside a plan run" in read("commands/debug.md")

def test_debugging_skill_names_the_inline_rule():
    t = read("skills/systematic-debugging/SKILL.md")
    assert "/superlite:debug" in t
    assert "only inside a plan run" in t

def test_ensure_precedes_inline_fix():
    t = read("commands/debug.md")
    assert "worktree ensure" in t and "Fix inline" in t
    assert t.index("worktree ensure") < t.index("Fix inline")


# ---- test_debug_trigger
# Debugging skill trigger description.
TEXT = (Path(__file__).resolve().parents[2] / "skills/systematic-debugging/SKILL.md").read_text()

def test_description_fires_first():
    expected = ("description: Use first on any bug report, failing test or unexpected behavior, "
                "even when the fix looks obvious, before changing code to fix it")
    assert expected in TEXT.splitlines()

def test_obvious_fixes_stay_quick():
    assert "## Obvious failures: fix directly" in TEXT
    assert "/superlite:debug" in TEXT


# ---- test_dispatch_committed_hold
def lines(cp):
    return cp.out.splitlines()

def staged(tmp_path, ledger_text=""):
    p = plan_dispatch_committed_hold(tmp_path, "**Tech stack:** Python", "x", PY)
    run_plan_tools("plan_tools", "lint", "--stable", "--plan", p, cwd=tmp_path)
    led = tmp_path / ".superlite" / "progress.md"
    led.write_text(ledger_text, encoding="utf-8")
    args = ("--plan", p, "--pool", tmp_path / "pool.json", "--ledger", led)
    return args, led

def test_dispatch_committed_t0_offers_stub_owner(tmp_path):
    args, _ = staged(tmp_path)
    out = lines(run_plan_tools(DISPATCH, *args, "--committed", "T0", cwd=tmp_path))
    assert any(ln.startswith("T1 ") for ln in out)
    assert not any(ln.startswith("T0 ") for ln in out)

def test_dispatch_skips_held_task(tmp_path):
    args, led = staged(tmp_path, "- commit T0 abcdef1234 skeleton\n- Hold T1: ssh sign-in\n")
    cp = run_plan_tools(DISPATCH, *args, cwd=tmp_path)
    assert not any(ln.startswith("T1 ") for ln in lines(cp))
    assert "held=T1 ssh sign-in" in cp.err
    led.write_text(led.read_text(encoding="utf-8") + "- Release T1\n", encoding="utf-8")
    assert any(ln.startswith("T1 ") for ln in lines(run_plan_tools(DISPATCH, *args, cwd=tmp_path)))

def test_dispatch_held_t0_has_no_wave0_line(tmp_path):
    args, _ = staged(tmp_path, "- Hold T0: waits for the human\n")
    assert not any(ln.startswith("T0 ") for ln in lines(run_plan_tools(DISPATCH, *args, cwd=tmp_path)))

def test_committed_held_task_not_reported(tmp_path):
    args, _ = staged(tmp_path, "- commit T0 abcdef1234 skeleton\n- Hold T1: x\n- commit T1 abcdef1234 t1\n")
    assert "held=T1" not in run_plan_tools(DISPATCH, *args, cwd=tmp_path).err


# ---- test_dispatch_evict
# dispatch: an agent evicted from the pool is removed from pool.json, so no later round offers it (issue #46).
#
# Real sibling scripts, no fake: dispatch only reads pool.json, the plan and the ledger.
POOL = "pool"

COMMIT = "commit_task"

WORN = [f"x{i}" for i in range(25)]  # over max_tasks 20 for both tiers: evicted

S_OLD = {"id": "s_old", "tier": "sonnet", "tasks": WORN, "files": [], "context_k": 20.0, "idle_min": 0, "busy": False}

H_OLD = {"id": "h_old", "tier": "haiku", "tasks": WORN, "files": [], "context_k": 20.0, "idle_min": 0, "busy": False}

S1 = {"id": "s1", "tier": "sonnet", "tasks": ["x0"], "files": ["src/pkg/t1.py"], "context_k": 20.0, "idle_min": 0, "busy": False}

S2 = {"id": "s2", "tier": "sonnet", "tasks": ["x0"], "files": ["src/pkg/t4.py"], "context_k": 20.0, "idle_min": 0, "busy": False}

H_OK = {"id": "h_ok", "tier": "haiku", "tasks": ["x0"], "files": [], "context_k": 20.0, "idle_min": 0, "busy": False}

S_BUSY = {"id": "s_busy", "tier": "sonnet", "tasks": WORN, "files": [], "context_k": 20.0, "idle_min": 0, "busy": True,
          "current": "T2"}  # busy is never idle: never evicted, whatever it has done

AGENTS = [S_OLD, S1, H_OLD, S2, H_OK, S_BUSY]

EVICTED = ["s_old", "h_old"]

def pool_file(tmp_path, agents):
    f = tmp_path / ".superlite" / "pool.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps({"agents": copy.deepcopy(agents)}), encoding="utf-8")
    return f

def read_dispatch_evict(f):
    return json.loads(f.read_text(encoding="utf-8"))

def go(tmp_path, p, f, *extra):
    cp = run_plan_tools(DISPATCH, "--plan", p, "--pool", f, "--ledger", tmp_path / "l.md", *extra, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    return cp

def offered(out):
    """Every agent id on a stdout line: `agent=ID` tokens and the ids of `poll ID,ID`."""
    ids = set()
    for ln in out.splitlines():
        words = ln.split()
        ids.update(w[len("agent="):] for w in words if w.startswith("agent="))
        if "poll" in words:
            ids.update(words[words.index("poll") + 1].split(","))
    return ids

# ------------------------------------------------------------- pool.remove
def test_pool_remove_unknown_id():
    data = {"agents": [{"id": "a"}, {"id": "b"}]}
    before = copy.deepcopy(data)
    assert poolmod.remove(data, "zz") is False
    assert data == before
    empty = {}
    assert poolmod.remove(empty, "zz") is False and empty == {}  # no `agents` key invented

def test_pool_remove_known_id():
    data = {"agents": [{"id": "a"}, {"id": "b"}, {"id": "c"}], "plan": "p.md"}
    assert poolmod.remove(data, "b") is True
    assert data == {"agents": [{"id": "a"}, {"id": "c"}], "plan": "p.md"}
    assert poolmod.remove(data, "b") is False  # gone: the second call changes nothing

def test_pool_cli_remove(tmp_path):
    f = tmp_path / ".superlite" / "pool.json"
    for aid in ("a1", "a2"):
        assert run_plan_tools(POOL, "add", aid, "--tier", "sonnet", "--pool", f, cwd=tmp_path).returncode == 0
    cp = run_plan_tools(POOL, "remove", "a1", "--pool", f, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert cp.out.strip() == "removed a1" and len(cp.out.splitlines()) == 1 and cp.err == ""
    assert [ag["id"] for ag in read_dispatch_evict(f)["agents"]] == ["a2"]
    assert not list(f.parent.glob("*.tmp"))
    kept = f.read_bytes()
    cp = run_plan_tools(POOL, "remove", "zz", "--pool", f, cwd=tmp_path)  # unknown: exit 2, one stderr line, file untouched
    assert cp.returncode == 2 and cp.out == "" and cp.err.strip() == "unknown agent: zz"
    assert f.read_bytes() == kept

def test_pool_save_temp_name_is_per_process(tmp_path, monkeypatch):
    """dispatch and `sl pool` may save at once: a shared `pool.json.tmp` would let one rename the other's half-written file."""
    seen = []
    real = Path.replace

    def spy(self, target):
        seen.append(self.name)
        return real(self, target)

    monkeypatch.setattr(Path, "replace", spy)
    monkeypatch.setattr(os, "getpid", lambda: 4242)
    poolmod.save(tmp_path / "pool.json", {"agents": []})
    assert seen == ["pool.json.4242.tmp"]
    assert not list(tmp_path.glob("*.tmp"))

# ------------------------------------------------------------- dispatch
def test_drop_evicted_keeps_an_agent_busy_since_the_plan(tmp_path):
    """The pool is read fresh at drop time: an agent a `pool busy` call took meanwhile is not removed."""
    f = pool_file(tmp_path, [S_OLD, S1, dict(H_OLD, busy=True, current="T9"), dict(H_OK, current="T8")])
    dispatchmod.drop_evicted(f, {"s_old": "20 tasks done", "h_old": "20 tasks done", "h_ok": "x", "zz": "unknown"})
    assert [ag["id"] for ag in read_dispatch_evict(f)["agents"]] == ["s1", "h_old", "h_ok"]  # only the idle, evicted one went

def test_drop_evicted_without_a_pool_file_is_a_noop(tmp_path):
    f = tmp_path / ".superlite" / "pool.json"
    dispatchmod.drop_evicted(f, {"a1": "x"})
    assert not f.exists()

def test_evicted_not_on_any_line(tmp_path):
    """Mixed tiers (sonnet T1/T4, haiku lane T3): across agent=, poll and lane lines no evicted id appears."""
    p = mixed(tmp_path)
    for extra in ((), ("--batch", "1")):
        f = pool_file(tmp_path, AGENTS)
        cp = go(tmp_path, p, f, *extra)
        ids = offered(cp.out)
        assert not ids & set(EVICTED), cp.both
        assert "h_ok" in ids and ids & {"s1", "s2"}, cp.both  # the eligible agents are still offered
        assert "evict=s_old 20 tasks done" in cp.err and "evict=h_old 20 tasks done" in cp.err, cp.both
        assert "evict=s_busy" not in cp.err and "s_busy" not in ids

def test_evicted_removed_from_pool_file(tmp_path):
    p = mixed(tmp_path)
    f = pool_file(tmp_path, AGENTS)
    go(tmp_path, p, f)
    after = read_dispatch_evict(f)["agents"]
    assert [ag["id"] for ag in after] == ["s1", "s2", "h_ok", "s_busy"]
    assert after == [S1, S2, H_OK, S_BUSY]  # the rest is untouched, the busy agent included
    assert not list(f.parent.glob("*.tmp"))

def test_second_run_does_not_reevict(tmp_path):
    p = mixed(tmp_path)
    f = pool_file(tmp_path, AGENTS)
    first = go(tmp_path, p, f)
    assert "evict=s_old" in first.err
    kept = f.read_bytes()
    second = go(tmp_path, p, f)
    assert "evict=" not in second.err, second.both
    assert second.out == first.out and f.read_bytes() == kept  # same lines, pool file not rewritten

def test_nothing_evicted_leaves_pool_file_alone(tmp_path):
    p = mixed(tmp_path)
    f = pool_file(tmp_path, [S1, S2, H_OK])
    before = f.read_bytes()
    cp = go(tmp_path, p, f)
    assert "evict=" not in cp.err and f.read_bytes() == before

def test_evicted_in_an_earlier_round_is_not_offered_later(tmp_path):
    """The real leak: round 1 evicts a1 (T1's 60k does not fit), round 2 (only small T2 ready) would fit it again."""
    p = plan_dispatch_committed_hold(tmp_path, "**Tech stack:** Python", "x", PY)
    p.write_text(p.read_text(encoding="utf-8").replace("### T1 slug · Complexity 3 · Est. context 30k",
                                                      "### T1 slug · Complexity 3 · Est. context 60k")
                 .replace("### T2 feed · Complexity 3 · Est. context 30k", "### T2 feed · Complexity 3 · Est. context 6k"),
                 encoding="utf-8")
    a1 = {"id": "a1", "tier": "sonnet", "tasks": [], "files": [], "context_k": 50.0, "idle_min": 0, "busy": False}
    f = pool_file(tmp_path, [a1])
    one = go(tmp_path, p, f)
    assert "evict=a1 context over 80k" in one.err and "a1" not in offered(one.out), one.both
    led = tmp_path / "l.md"
    led.write_text("- commit T1 abcdef1234 slug\n", encoding="utf-8")
    two = go(tmp_path, p, f)
    assert "a1" not in offered(two.out) and two.out.startswith("T2 fresh"), two.both

def test_commit_task_dispatch_never_offers_evicted(tmp_path):
    """`commit_task T1 --dispatch`: the same round-1 eviction, then the post-commit dispatch round, same assertion."""
    p = plan_dispatch_committed_hold(tmp_path, "**Tech stack:** Python", "x", PY)
    text = (p.read_text(encoding="utf-8").replace("### T1 slug · Complexity 3 · Est. context 30k",
                                                  "### T1 slug · Complexity 3 · Est. context 60k")
            .replace("### T2 feed · Complexity 3 · Est. context 30k", "### T2 feed · Complexity 3 · Est. context 6k"))
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "commit.gpgsign", "false")
    write(repo, "plan.md", text)
    write(repo, "README.md", "base\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    a1 = {"id": "a1", "tier": "sonnet", "tasks": [], "files": [], "context_k": 50.0, "idle_min": 0, "busy": False}
    f = pool_file(repo, [a1])
    one = go(repo, repo / "plan.md", f)  # round 1: a1 cannot take the 60k T1
    assert "evict=a1" in one.err
    write(repo, "src/pkg/slug.py", "def slugify(text):\n    return text\n")
    cp = subprocess.run([sys.executable, str(ENTRY), COMMIT, "T1", "--plan", "plan.md", "--dispatch"], capture_output=True,
                        text=True, cwd=repo, env=ENV, encoding="utf-8")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    after_next = cp.stdout.split("next:", 1)[1]
    assert after_next.strip().startswith("T2"), cp.stdout
    assert "a1" not in offered(after_next), cp.stdout
    assert [ag["id"] for ag in read_dispatch_evict(f)["agents"]] == []


# ---- test_dispatch_disk_574
# dispatch: refuses on a nearly full disk, warns, reaps unneeded trees and drops an evicted worker's tree (GitHub #574).
def repo(tmp_path):
    for a in (("init", "-q"), ("config", "user.name", "T"), ("config", "user.email", "t@t"), ("config", "commit.gpgsign", "false")):
        subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)
    (tmp_path / ".gitignore").write_text(".superlite/\n*.md\n", encoding="utf-8")
    (tmp_path / "a.txt").write_text("a\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", ".gitignore", "a.txt"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-qm", "init"], check=True, capture_output=True)

def go_dispatch_disk_574(tmp_path, p, pool, ledger=None, *extra):
    led = ledger or tmp_path / ".superlite" / "progress.md"
    return run_plan_tools(DISPATCH, "--plan", p, "--pool", pool, "--ledger", led, *extra, cwd=tmp_path)

def test_dispatch_refuses_below_the_floor(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "999999")
    cp = go_dispatch_disk_574(tmp_path, mixed(tmp_path), pool_file(tmp_path, []))
    assert cp.returncode == 3 and cp.out == "", cp.both
    assert "dispatch: BLOCKED: disk: " in cp.err and "below the 999999 GB floor" in cp.err

def test_dispatch_warns_and_still_dispatches(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "0")
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "999999")
    cp = go_dispatch_disk_574(tmp_path, mixed(tmp_path), pool_file(tmp_path, []))
    assert cp.returncode == 0, cp.both
    assert "dispatch: disk: WARNING: " in cp.err
    assert any(ln.startswith("T1 ") for ln in cp.out.splitlines())

def test_dispatch_reaps_committed_and_stopped_trees(tmp_path):
    repo(tmp_path)
    for k in ("T1", "worker-W5", "T2"):
        trees.prepare(tmp_path, k, [])
    led = tmp_path / ".superlite" / "progress.md"
    led.write_text("- commit T1 abcdef1234 t1\n", encoding="utf-8")
    (tmp_path / ".superlite" / "fleet.json").write_text(json.dumps({"workers": {"W5": {"state": "stopped"}}}), encoding="utf-8")
    cp = go_dispatch_disk_574(tmp_path, mixed(tmp_path), pool_file(tmp_path, []))
    assert cp.returncode == 0, cp.both
    assert "dispatch: removed 2 tree(s) nothing needs: T1, worker-W5" in cp.err
    assert not trees.tree_path(tmp_path, "T1").exists() and not trees.tree_path(tmp_path, "worker-W5").exists()
    assert trees.tree_path(tmp_path, "T2").is_dir()

def test_dispatch_drops_an_evicted_workers_tree(tmp_path):
    repo(tmp_path)
    trees.prepare(tmp_path, "worker-W9", [])
    w9 = {"id": "W9", "tier": "sonnet", "tasks": WORN, "files": [], "context_k": 20.0, "idle_min": 0, "busy": False}
    cp = go_dispatch_disk_574(tmp_path, mixed(tmp_path), pool_file(tmp_path, AGENTS + [w9]))
    assert cp.returncode == 0 and "evict=W9" in cp.err, cp.both
    assert not trees.tree_path(tmp_path, "worker-W9").exists()

def test_run_with_gate_false_skips_the_check(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "999999")
    p, pool = mixed(tmp_path), pool_file(tmp_path, [])
    lines, _ = dispatchmod.run(p, pool, tmp_path / ".superlite" / "progress.md", gate=False)
    assert lines and lines[0][0].startswith("T1")
    assert dispatchmod.run(p, pool, tmp_path / ".superlite" / "progress.md")[0] == []

def test_pool_outside_superlite_does_no_tree_work(tmp_path):
    repo(tmp_path)
    trees.prepare(tmp_path, "T1", [])
    pool = tmp_path / "pool.json"
    pool.write_text(json.dumps({"agents": []}), encoding="utf-8")
    led = tmp_path / "l.md"
    led.write_text("- commit T1 abcdef1234 t1\n", encoding="utf-8")
    cp = go_dispatch_disk_574(tmp_path, mixed(tmp_path), pool, led)
    assert cp.returncode == 0, cp.both
    assert "nothing needs" not in cp.err and trees.tree_path(tmp_path, "T1").is_dir()


# ---- test_dispatch_evict_removed_1564
# dispatch: the evict line says an agent was removed from the pool (#1564).
#
# Real sibling scripts, no fake: dispatch reads and writes pool.json, pool.py removes the agent.
def test_evict_line_says_removed(tmp_path):
    p = mixed(tmp_path)
    f = pool_file(tmp_path, AGENTS)
    cp = go(tmp_path, p, f)
    assert "evict=s_old 20 tasks done; removed from pool" in cp.err.splitlines()
    assert "evict=h_old 20 tasks done; removed from pool" in cp.err.splitlines()
    assert "s_old" not in [ag["id"] for ag in read_dispatch_evict(f)["agents"]]
    cp = run_plan_tools(POOL, "remove", "s_old", "--pool", f, cwd=tmp_path)
    assert cp.returncode == 2 and "unknown agent: s_old" in cp.err

def test_run_returns_suffixed_reasons(tmp_path):
    p = mixed(tmp_path)
    f = pool_file(tmp_path, AGENTS)
    _, evict = dispatchmod.run(str(p), f, tmp_path / "l.md", gate=False)
    assert evict["s_old"] == "20 tasks done; removed from pool"

def test_kept_agent_has_no_suffix(tmp_path, monkeypatch):
    p = mixed(tmp_path)
    f = pool_file(tmp_path, AGENTS)
    monkeypatch.setattr(dispatchmod, "drop_evicted", lambda pool_path, evict: [])
    _, evict = dispatchmod.run(str(p), f, tmp_path / "l.md", gate=False)
    assert evict["s_old"] == "20 tasks done"


# ---- test_dispatch_fleet
@pytest.fixture
def fleet_module(tmp_path_factory, monkeypatch):
    """Fake fleet_state on PYTHONPATH by default; the real module (scripts dir wins on sys.path) when SUPERLITE_REAL=1."""
    if os.environ.get("SUPERLITE_REAL") == "1":
        return
    d = tmp_path_factory.mktemp("fakefleet")
    (d / "fleet_state.py").write_text("from pathlib import Path\ndef is_on(sd):\n    return (Path(sd) / 'fleet.json').exists()\n")
    monkeypatch.setenv("PYTHONPATH", str(d))
    monkeypatch.setattr(dp, "fleet_state", __import__("types").SimpleNamespace(is_on=lambda sd: (Path(sd) / "fleet.json").exists()))

def test_decide_tie_examples():
    assert dp.asg.decide({"A": 0, "B": 0}, {"A": 40, "B": 25}) == "agent=B"
    assert dp.asg.decide({"A": 1, "B": 1}, {"A": 30, "B": 30}) == "agent=A"
    assert dp.asg.decide({"A": 8, "B": 1}, {"A": 40, "B": 25}) == "agent=A" and dp.asg.decide({}, {}) == "fresh"
    assert dp.asg.decide({"A": 0, "B": 0}) == "agent=A"

def tied_world(tmp_path, fleet_on):
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "src/a.py"}, {"id": "T2", "owns": "src/b.py"}])
    sd = tmp_path / ".superlite"; sd.mkdir(exist_ok=True)
    (sd / "pool.json").write_text(json.dumps({"agents": [
        {"id": "A", "tier": "sonnet", "tasks": ["T9"], "files": ["src/z.py"], "context_k": 40, "idle_min": 1, "busy": False},
        {"id": "B", "tier": "sonnet", "tasks": ["T8"], "files": ["src/y.py"], "context_k": 25, "idle_min": 1, "busy": False}]}))
    if fleet_on:
        (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {}, "next": 1, "accounts": [], "workspace_id": None, "root_pane": None, "label": "sl:x"}))
    return plan, sd

def go_dispatch_fleet(plan, sd, tmp_path, batch="1"):
    return run_plan_tools(DISPATCH, "--plan", str(plan), "--pool", str(sd / "pool.json"), "--ledger", str(sd / "ledger.md"), "--batch", batch, cwd=tmp_path).out

@pytest.mark.usefixtures("fleet_module")
def test_no_fleet_mode_resolves_the_tie_too(tmp_path):
    plan, sd = tied_world(tmp_path, False)
    out = go_dispatch_fleet(plan, sd, tmp_path)
    assert "poll" not in out and "agent=B" in out  # #1949: no relevance poll outside fleet mode either

@pytest.mark.usefixtures("fleet_module")
def test_fleet_mode_replaces_poll_with_lowest_context(tmp_path):
    plan, sd = tied_world(tmp_path, True)
    out = go_dispatch_fleet(plan, sd, tmp_path)
    assert "poll" not in out and "agent=B" in out

@pytest.mark.usefixtures("fleet_module")
def test_fleet_mode_no_agent_twice(tmp_path):
    plan, sd = tied_world(tmp_path, True)
    out = go_dispatch_fleet(plan, sd, tmp_path)
    agents = [tok.split("=")[1] for line in out.splitlines() for tok in line.split() if tok.startswith("agent=")]
    assert len(agents) == len(set(agents)) and "poll" not in out


# ---- test_dispatch_fleet_busy_553
# #553: dispatch never offers a worker fleet.json marks busy (a `fleet send --text` answer still running).
AGENT = {"id": "W1", "tier": "sonnet", "tasks": ["T9"], "files": ["src/z.py"], "context_k": 20, "idle_min": 1, "busy": False}

def world_dispatch_fleet_busy_553(tmp_path, state, on=True):
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "src/a.py"}])
    sd = tmp_path / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "pool.json").write_text(json.dumps({"agents": [dict(AGENT)]}), encoding="utf-8")
    workers = {"W1": {"state": state, "task": "T9", "sent": 5, "role": "implementer"}}
    (sd / "fleet.json").write_text(json.dumps({"on": on, "workers": workers, "next": 2, "accounts": [], "workspace_id": None, "root_pane": None, "label": "sl:x"}), encoding="utf-8")
    return plan, sd

def lines_dispatch_fleet_busy_553(plan, sd):
    out, _ = dp.plan_dispatch(plan, json.loads((sd / "pool.json").read_text(encoding="utf-8")), [], [], 10, sl_dir=sd)
    return out

def test_fleet_busy_worker_gets_no_task(tmp_path):
    plan, sd = world_dispatch_fleet_busy_553(tmp_path, "busy")
    out = lines_dispatch_fleet_busy_553(plan, sd)
    assert [t for t, _ in out] == ["T1"]
    assert out[0][1].startswith("fresh ") and "W1" not in out[0][1]

def test_fleet_ready_worker_still_gets_the_task(tmp_path):
    plan, sd = world_dispatch_fleet_busy_553(tmp_path, "ready")
    out = lines_dispatch_fleet_busy_553(plan, sd)
    assert [t for t, _ in out] == ["T1"] and out[0][1].startswith("agent=W1 ")

def test_fleet_off_ignores_fleet_json(tmp_path):
    plan, sd = world_dispatch_fleet_busy_553(tmp_path, "busy", on=False)
    out = lines_dispatch_fleet_busy_553(plan, sd)
    assert [t for t, _ in out] == ["T1"] and "W1" in out[0][1] and not out[0][1].startswith("fresh")

def test_busy_worker_is_not_evicted(tmp_path):
    plan, sd = world_dispatch_fleet_busy_553(tmp_path, "busy")
    pool = json.loads((sd / "pool.json").read_text(encoding="utf-8"))
    pool["agents"][0]["context_k"] = 500
    _, evict = dp.plan_dispatch(plan, pool, [], [], 10, sl_dir=sd)
    assert "W1" not in evict

def test_cli_dispatch_skips_busy_and_leaves_pool_as_is(tmp_path):
    plan, sd = world_dispatch_fleet_busy_553(tmp_path, "busy")
    out = run_plan_tools(DISPATCH, "--plan", str(plan), "--pool", str(sd / "pool.json"), "--ledger", str(sd / "ledger.md"), cwd=tmp_path).out
    assert "T1 fresh" in out and "agent=W1" not in out
    agents = json.loads((sd / "pool.json").read_text(encoding="utf-8"))["agents"]
    assert [a["id"] for a in agents] == ["W1"] and agents[0]["busy"] is False and "current" not in agents[0]

def test_docs_name_the_rule():
    assert "#553" in (ROOT / "docs" / "fleet.md").read_text(encoding="utf-8")
    assert "#553" in (ROOT / "skills" / "subagent-driven-development" / "scripts" / "../../../src/superlite/fleet/cli.py").read_text(encoding="utf-8").split('"""')[1]


# ---- test_dispatch_log_804
# #804: dispatch.run logs the tasks it hands to fresh (primed) agents in .superlite/dispatch-log.jsonl.
def entries(sd):
    f = sd / "dispatch-log.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []

def test_log_fresh_examples(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    lines = [("T1", "agent=W2"), ("T3,T4", "fresh tier=sonnet agent=superlite:implementer"),
             ("T5", "fresh tier=haiku agent=superlite:implementer-haiku")]
    assert dispatch.log_fresh(sd, lines, now="2026-11-12T11:01:20") == ["T3", "T4", "T5"]
    assert entries(sd) == [{"time": "2026-11-12T11:01:20", "fresh": ["T3", "T4", "T5"]}]
    assert (sd / "dispatch-log.jsonl").read_text(encoding="utf-8").endswith("}\n")
    other = tmp_path / "o" / ".superlite"
    other.mkdir(parents=True)
    assert dispatch.log_fresh(other, [("T1", "agent=W2"), ("T2,T6", "poll W1,W3")]) == []
    assert not (other / "dispatch-log.jsonl").exists()

def test_run_logs_fresh_lines(tmp_path):
    pf = pool_file(tmp_path, [])
    lines, _ = dispatch.run(mixed(tmp_path), pf, tmp_path / ".superlite" / "progress.md", gate=False)
    fresh = [t for tasks, d in lines if d.startswith("fresh") for t in tasks.split(",")]
    assert fresh
    (e,) = entries(tmp_path / ".superlite")
    assert e["fresh"] == fresh and len(fresh) >= 2

def test_run_outside_superlite_writes_nothing(tmp_path):
    d = tmp_path / "pool"
    d.mkdir()
    pf = d / "pool.json"
    pf.write_text(json.dumps({"agents": []}), encoding="utf-8")
    dispatch.run(mixed(tmp_path), pf, d / "progress.md", gate=False)
    assert not (d / "dispatch-log.jsonl").exists()

def test_log_fresh_oserror_quiet(tmp_path):
    sd = tmp_path / "missing" / ".superlite"  # folder does not exist: the append fails
    assert dispatch.log_fresh(sd, [("T3,T4", "fresh tier=sonnet")]) == ["T3", "T4"]

def test_orchestrator_end_moves_dispatch_log(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "dispatch-log.jsonl").write_text('{"time": "t", "fresh": ["T1"]}\n', encoding="utf-8")
    (sd / "lint-log.jsonl").write_text("{}\n", encoding="utf-8")
    orchestrator.end(sd)
    (dest,) = [p for p in (sd / "runs").iterdir() if p.is_dir()]
    assert (dest / "dispatch-log.jsonl").is_file() and not (sd / "dispatch-log.jsonl").exists()

def test_docstring_names_plan_tools_lint():
    doc = dispatch.__doc__
    assert "rerun sl plan_tools lint --stable" in doc and "rerun sl lint --stable" not in doc


# ---- test_dispatch_pool_state_595
# #595: dispatch counts busy fleet workers' tasks as running and gives a plan task that is the Wave 0 the `wave0` line.
def fleet(sd, workers, on=True):
    sd.mkdir(exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"on": on, "workers": workers, "next": 9, "accounts": []}), encoding="utf-8")

def w0json(sd, **d):
    (sd / "briefs").mkdir(parents=True, exist_ok=True)
    (sd / "briefs" / "wave0.json").write_text(json.dumps(d), encoding="utf-8")

def test_pending_info_returns_the_record(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T3"}])
    rec = {"id": "T3", "synthetic": False, "owns": ["pyproject.toml"], "wait": ["T4"]}
    w0json(tmp_path / ".superlite", **rec)
    assert wave0.pending_info(str(plan)) == rec

def test_pending_info_none_without_record(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T3"}])
    assert wave0.pending_info(str(plan)) is None

def test_fleet_running_lists_implementer_tasks(tmp_path):
    fleet(tmp_path, {"W1": {"state": "busy", "task": "T2,T3", "role": "implementer"},
                     "W2": {"state": "busy", "task": "FR1", "role": "final-reviewer"}})
    assert dispatch.fleet_running(tmp_path, ["T3"]) == ["T2"]

def test_fleet_running_off_or_absent(tmp_path):
    assert dispatch.fleet_running(tmp_path) == []
    fleet(tmp_path, {"W1": {"state": "busy", "task": "T2", "role": "implementer"}}, on=False)
    assert dispatch.fleet_running(tmp_path) == []

def test_fleet_running_counts_blocked_and_missing_role(tmp_path):
    fleet(tmp_path, {"W1": {"state": "blocked", "task": "T2"}, "W2": {"state": "ready", "task": "T5"},
                     "W3": {"state": "busy", "task": "T2,T4"}})
    assert dispatch.fleet_running(tmp_path) == ["T2", "T4"]

def _world(tmp_path, tasks=("T1", "T2"), edges=()):
    plan = make_plan(tmp_path, [{"id": t, "owns": f"src/{t.lower()}.py"} for t in tasks], edges=edges)
    sd = tmp_path / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "pool.json").write_text(json.dumps({"agents": [
        {"id": "W2", "tier": "sonnet", "tasks": [], "files": [], "context_k": 20, "idle_min": 1, "busy": False}]}), encoding="utf-8")
    ledger = sd / "progress.md"
    ledger.write_text("", encoding="utf-8")
    return plan, sd, ledger

def test_commit_dispatch_never_reoffers_a_fleet_busy_task(tmp_path):
    plan, sd, ledger = _world(tmp_path)
    fleet(sd, {"W1": {"state": "busy", "task": "T2", "role": "implementer"}})
    lines, _ = dispatch.run(str(plan), str(sd / "pool.json"), str(ledger), gate=False)
    assert lines and not any("T2" in t.split(",") for t, _ in lines)
    assert any("T1" in t.split(",") for t, _ in lines)

def test_explicit_running_ignores_fleet(tmp_path):
    plan, sd, ledger = _world(tmp_path)
    fleet(sd, {"W1": {"state": "busy", "task": "T2", "role": "implementer"}})
    lines, _ = dispatch.run(str(plan), str(sd / "pool.json"), str(ledger), running="", gate=False)
    assert any("T2" in t.split(",") for t, _ in lines)

def test_plan_task_wave0_line_first(tmp_path):
    plan, sd, ledger = _world(tmp_path, edges=[("T2", "T1")])
    w0json(sd, id="T1", synthetic=False, owns=["src/t1.py"])
    lines, _ = dispatch.run(str(plan), str(sd / "pool.json"), str(ledger), gate=False)
    assert lines[0][0] == "T1" and lines[0][1].startswith("wave0 tier=haiku agent=")
    assert [t for t, _ in lines].count("T1") == 1 and not any("T1" in t.split(",") for t, _ in lines[1:])

def test_skip_ruling_for_plan_task_wave0(tmp_path):
    plan, sd, ledger = _world(tmp_path)
    w0json(sd, id="T1", synthetic=False, owns=["src/t1.py"])
    ledger.write_text("- Ruling: skip T1 - not needed - cost: none\n", encoding="utf-8")
    lines, _ = dispatch.run(str(plan), str(sd / "pool.json"), str(ledger), gate=False)
    assert not any(d.startswith("wave0") for _, d in lines)
    assert any("T1" in t.split(",") for t, _ in lines)

def test_skip_t0_names_the_task(tmp_path):
    f = tmp_path / "l.md"
    f.write_text("- Ruling: skip T1 - x\n", encoding="utf-8")
    assert dispatch.skip_t0(f, None, "T1") is True
    assert dispatch.skip_t0(f) is False

@pytest.mark.skipif(__import__("os").environ.get("SUPERLITE_REAL") == "1", reason="scripted dispatch lines need the in-process fake")
def test_for_dispatch_sends_wave0_brief_under_task_id(dwld, capsys, brief_calls):  # noqa: F811
    from superlite.fleet import cli as fleet
    fleet.main(["on"])
    sd = dwld.sd.resolve()
    (sd / "briefs").mkdir()
    (sd / "briefs" / "wave0.md").write_text("wave 0 brief\n")
    dwld.lines = [("T3", "wave0 tier=haiku agent=superlite:implementer-haiku")]
    assert _go(dwld) == 0
    assert brief_calls == [(sd, "W1", str(sd / "briefs" / "wave0.md"), "T3")]

def test_skip_ruling_matches_whole_task_id(tmp_path):
    f = tmp_path / "l.md"
    f.write_text("- Ruling: skip T10 - x\nRuling: skip T0 - y\n", encoding="utf-8")
    assert dispatch.skip_t0(f, None, "T1") is False
    assert dispatch.skip_t0(f, None, "T10") is True
    assert dispatch.skip_t0(f) is True
    f.write_text("- Ruling: skip T1 - x\n", encoding="utf-8")
    assert dispatch.skip_t0(f, None, "T1") is True
    assert dispatch.skip_t0(f, None, "T10") is False

def test_fleet_running_ignores_workers_moved_in_from_another_run(tmp_path):
    sd = tmp_path / ".superlite"
    other = tmp_path / "other" / ".superlite"
    fleet(sd, {"W1": {"state": "busy", "task": "T2", "role": "implementer", "state_dir": str(other)}})
    assert dispatch.fleet_running(sd) == []
    fleet(sd, {"W1": {"state": "busy", "task": "T2", "role": "implementer", "state_dir": str(sd)}})
    assert dispatch.fleet_running(sd) == ["T2"]

def test_dispatch_offers_task_of_a_worker_moved_in_from_another_run(tmp_path):
    plan, sd, ledger = _world(tmp_path)
    other = tmp_path / "other" / ".superlite"
    fleet(sd, {"W1": {"state": "busy", "task": "T2", "role": "implementer", "state_dir": str(other)}})
    lines, _ = dispatch.run(str(plan), str(sd / "pool.json"), str(ledger), gate=False)
    assert any("T2" in t.split(",") for t, _ in lines)


# ---- test_dispatch_prime_budget
# The prime is not counted in an agent's context against the 80k ceiling.
ASSIGN = "assign"

def _setup(tmp_path, context_k, prime_bytes=44000):
    p = plan_dispatch_committed_hold(tmp_path, "**Tech stack:** Python", "x", PY)
    p.write_text(p.read_text(encoding="utf-8").replace("Est. context 30k", "Est. context 6k"), encoding="utf-8")
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    (sl / "prime.md").write_bytes(b"x" * prime_bytes)
    pool = sl / "pool.json"
    pool.write_text(json.dumps({"agents": [{"id": "a1", "tasks": ["T0"], "files": ["src/pkg/slug.py"], "context_k": context_k,
                                            "idle_min": 1}]}), encoding="utf-8")
    return p, pool

def _line(cp, t="T1"):
    return next(ln for ln in cp.out.splitlines() if ln.startswith(t + " "))

def test_prime_k_from_size(tmp_path):
    (tmp_path / "prime.md").write_bytes(b"x" * 44000)
    (tmp_path / "prime-haiku.md").write_bytes(b"x" * 8000)
    assert dispatch.prime_k(tmp_path, "sonnet") == 11.0
    assert dispatch.prime_k(tmp_path, "haiku") == 2.0
    assert dispatch.prime_k(tmp_path / "nope", "sonnet") == 0.0

def test_eligibility_examples():
    assert assign.eligibility({"context_k": 85}, 6, None, 11.0) is None
    assert assign.eligibility({"context_k": 85}, 6) == "context over 80k"

def test_agent_reused_after_one_task(tmp_path):
    p, pool = _setup(tmp_path, 85)
    cp = run_plan_tools(DISPATCH, "--plan", p, "--pool", pool, "--ledger", tmp_path / "l.md", cwd=tmp_path)
    assert "agent=a1" in _line(cp), cp.both
    assert "evict=" not in cp.err

def test_still_evicts_over_budget(tmp_path):
    p, pool = _setup(tmp_path, 120)
    cp = run_plan_tools(DISPATCH, "--plan", p, "--pool", pool, "--ledger", tmp_path / "l.md", cwd=tmp_path)
    assert "agent=a1" not in _line(cp) and "evict=a1" in cp.err, cp.both

def test_assign_cli_uses_prime(tmp_path):
    p, pool = _setup(tmp_path, 85)
    cp = run_plan_tools(ASSIGN, "--task", "T1", "--plan", p, "--pool", pool, cwd=tmp_path)
    assert "evict=" not in cp.err, cp.both
    (tmp_path / ".superlite" / "prime.md").unlink()
    cp = run_plan_tools(ASSIGN, "--task", "T1", "--plan", p, "--pool", pool, cwd=tmp_path)
    assert "evict=a1 context over 80k" in cp.err


# ---- test_spawn_free (helpers only)



# ---- test_dispatch_review_hold_1608
# #1608: dispatch holds the sharers of a task under package review; with the fleet off it names the review order.
TASKS = [{"id": "T1", "owns": "src/a.py"}, {"id": "T2", "owns": "tools/maxapp"},
         {"id": "T4", "owns": "tools/maxapp, src/d.py"}]

SHARES = "shares=T4 T2 tools/maxapp: review T2 together with T4 once T4 commits, not while T4 runs; a review of T2 already running: sl hold T4 --reason \"T2 under review\" first"

def world_dispatch_review_hold_1608(tmp_path, fleet=None):
    plan = make_plan(tmp_path, TASKS, edges=[("T2", "T4")])
    sd = tmp_path / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "pool.json").write_text(json.dumps({"agents": []}), encoding="utf-8")
    led = sd / "progress.md"
    led.write_text("- commit T1 aaaaaaa t1\n- commit T2 bbbbbbb t2\n", encoding="utf-8")
    if fleet is not None:
        w = {"W3": {"role": "package-reviewer", "state": fleet, "task": "review-T2", "review": ["T2"], "sent": 5}}
        (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": w, "next": 4, "accounts": [],
                                                   "workspace_id": None, "root_pane": None, "label": "sl:x"}), encoding="utf-8")
    return plan, sd, led

def dispatch_dispatch_review_hold_1608(tmp_path, fleet=None):
    plan, sd, led = world_dispatch_review_hold_1608(tmp_path, fleet)
    r = run_plan_tools(DISPATCH, "--plan", plan, "--pool", sd / "pool.json", "--ledger", led, cwd=tmp_path)
    assert r.returncode == 0, r.both
    return r

def offered_dispatch_review_hold_1608(r, t):
    return any(ln.split()[0].split(",").count(t) for ln in r.out.splitlines() if ln.strip())

def test_dispatch_holds_sharer_of_busy_review(tmp_path):
    r = dispatch_dispatch_review_hold_1608(tmp_path, "busy")
    assert not offered_dispatch_review_hold_1608(r, "T4")
    assert "held=T4 shares tools/maxapp with T2 under package review (W3)" in r.err
    (tmp_path / "x").mkdir()
    r = dispatch_dispatch_review_hold_1608(tmp_path / "x", "stopped")
    assert offered_dispatch_review_hold_1608(r, "T4")

def test_fleet_off_prints_shares_line(tmp_path):
    r = dispatch_dispatch_review_hold_1608(tmp_path)
    assert offered_dispatch_review_hold_1608(r, "T4")
    assert SHARES in r.err
    assert r.err.count("shares=") == 1

def test_fleet_on_prints_no_shares_line(tmp_path):
    r = dispatch_dispatch_review_hold_1608(tmp_path, "stopped")
    assert offered_dispatch_review_hold_1608(r, "T4") and "shares=" not in r.err

def test_share_lines_batch_and_unknown(tmp_path):
    plan = make_plan(tmp_path, [*TASKS, {"id": "T5", "owns": "src/e.py"}], edges=[("T2", "T4")])
    info = nt.parse_plan(plan)
    out = dp.share_lines([("T4,T5", "agent=a tier=sonnet"), ("T0", "wave0 tier=haiku")], info, ["T2"])
    assert out == [SHARES]

def test_commit_task_dispatch_prints_shares_line(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "commit.gpgsign", "false")
    plan = make_plan(repo, TASKS, edges=[("T2", "T4")])
    (repo / "README.md").write_text("base\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    write(repo, "tools/maxapp", "echo hi\n")
    r = run_spawn_free("commit_task", "T2", "--plan", plan.name, "--dispatch", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "shares=T4 T2 tools/maxapp" in r.stderr


# ---- test_wave0 (helpers only)
WAVE0 = "wave0"


# ---- test_dispatch_skip
# dispatch: a `- Ruling: skip T0` ledger line silences the synthesized Wave 0 line.
def _dispatch(tmp_path, p, ledger):
    return run_plan_tools(DISPATCH, "--plan", p, "--pool", tmp_path / "pool.json", "--ledger", ledger, cwd=tmp_path).out

def test_t0_omitted_after_skip_ruling(tmp_path):
    p = plan_dispatch_committed_hold(tmp_path, "**Tech stack:** Python", "x", PY)
    run_plan_tools(WAVE0, "--plan", p, cwd=tmp_path)
    ledger = tmp_path / ".superlite" / "progress.md"
    ledger.parent.mkdir(exist_ok=True)
    ledger.write_text("- Ruling: skip T0 - plan rules no Wave 0 - cost: none\n", encoding="utf-8")
    out = _dispatch(tmp_path, p, ledger)
    assert "T0" not in out and out.strip()  # other lines stay

def test_t0_offered_without_ruling(tmp_path):
    p = plan_dispatch_committed_hold(tmp_path, "**Tech stack:** Python", "x", PY)
    run_plan_tools(WAVE0, "--plan", p, cwd=tmp_path)
    ledger = tmp_path / "l.md"
    ledger.write_text("- start abc\n", encoding="utf-8")
    assert _dispatch(tmp_path, p, ledger).splitlines()[0].startswith("T0 wave0")

def test_skip_t0_reader(tmp_path):
    f = tmp_path / "l.md"
    f.write_text("- Ruling: skip T0 - x - y\n", encoding="utf-8")
    assert dispatch.skip_t0(f) is True
    f.write_text("Ruling: skip T0 - x\n", encoding="utf-8")
    assert dispatch.skip_t0(str(f)) is True
    f.write_text("- Ruling: skip T1 - x\n- ruling: skip t0\n", encoding="utf-8")
    assert dispatch.skip_t0(f) is False
    assert dispatch.skip_t0(tmp_path / "missing.md") is False


# ---- test_stable_lapse (helpers only)
PLAN = """# Plan

**Goal:** g.
**Wave0:** none

```mermaid
flowchart LR
%% taskgraph
T1 --> T3
T2 --> T3
T3 --> T4
```

### T1 a · Complexity 2 · Est. context 20k
**Owns:** src/a.py
**Est. time:** 2 min

### T2 b · Complexity 2 · Est. context 20k
**Owns:** src/b.py
**Est. time:** 2 min

### T3 c · Complexity 2 · Est. context 20k
**Owns:** src/c.py
**Est. time:** 2 min

### T4 d · Complexity 2 · Est. context 20k
**Owns:** src/d.py
**Est. time:** 2 min
"""

STABLE = {"stable": ["T1"], "fix": [
    {"task": "T2", "reasons": ["T2: Owns has a  placeholder"]},
    {"task": "T3", "reasons": ["depends on unstable T2"]},
    {"task": "T4", "reasons": ["depends on unstable T3"]}]}

def cli_plan(tmp_path, stable=STABLE):
    p = tmp_path / "plan.md"
    p.write_text(PLAN, encoding="utf-8")
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    if stable is not None:
        (sl / "stable.json").write_text(json.dumps(stable), encoding="utf-8")
    return p


# ---- test_dispatch_unstable
REASON = "unstable=T2 T2: Owns has a placeholder; rerun sl plan_tools lint --stable"

def setup(tmp_path, ledger_text="", stable=True):
    p = cli_plan(tmp_path, STABLE if stable else None)
    led = tmp_path / ".superlite" / "progress.md"
    led.write_text(ledger_text, encoding="utf-8")
    return ("--plan", p, "--pool", tmp_path / "pool.json", "--ledger", led)

def test_dispatch_offers_lapsed_fix_task(tmp_path):
    args = setup(tmp_path, "- commit T1 abcdef1234 a\n- commit T2 abcdef1234 b\n")
    assert any(ln.startswith("T3 ") for ln in lines(run_plan_tools(DISPATCH, *args, cwd=tmp_path)))

def test_dispatch_prints_unstable_reason(tmp_path):
    args = setup(tmp_path, "- commit T1 abcdef1234 a\n")
    cp = run_plan_tools(DISPATCH, *args, cwd=tmp_path)
    assert not any(ln.startswith("T") for ln in lines(cp))
    assert REASON in cp.err

def test_dispatch_committed_flag_spaces(tmp_path):
    args = setup(tmp_path)
    assert any(ln.startswith("T3 ") for ln in lines(run_plan_tools(DISPATCH, *args, "--committed", "T1 T2", cwd=tmp_path)))
    cp = run_plan_tools(DISPATCH, *args, "--committed", "T1,T7", cwd=tmp_path)
    assert "warning: --committed: T7 is not a task of the plan" in cp.err

def test_dispatch_held_task_not_unstable(tmp_path):
    args = setup(tmp_path, "- commit T1 abcdef1234 a\n- Hold T2: waits\n")
    cp = run_plan_tools(DISPATCH, *args, cwd=tmp_path)
    assert "held=T2 waits" in cp.err
    assert "unstable=T2" not in cp.err

def test_dispatch_without_stable_json_silent(tmp_path):
    args = setup(tmp_path, "", stable=False)
    assert "unstable=" not in run_plan_tools(DISPATCH, *args, cwd=tmp_path).err


# ---- test_finish_593
# finish: a recorded or later run never replaces the last full run; commits after it are named; open incidents
# leave out gone files and ledger-ruled locations like the packet (#593, B127 follow-up).
FULL = "- tests full passed=3893 failed=0 skipped=8 seconds=812.3"

REC = "- tests integration passed=1 failed=0 skipped=0 seconds=4 recorded"

OLDREC = "- tests full passed=1 failed=0 skipped=0 seconds=4 recorded"

FAST = "- tests fast passed=12 failed=0 skipped=0 seconds=1.2"

C3 = "- commit T3 abc1234 fix the parser"

C4 = "- commit T4 def5678 more"

def ledger(tmp_path, *lines):
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    p = sl / "progress.md"
    p.write_text("# Progress ledger\n- start abc1234\n" + "".join(x + "\n" for x in lines), encoding="utf-8")
    return p

def git_finish_593(root, *a):
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", *a], check=True, capture_output=True)

def entry(file, line):
    return {"file": file, "line": line, "kind": "exception", "resolution": "open", "context": "boom"}

def test_recorded_runs_never_replace_the_full_run(tmp_path):
    for rec in (REC, OLDREC):
        res, newer, n = finish.test_result(ledger(tmp_path, FULL, rec, FAST))
        assert (res["mode"], res["passed"], res["recorded"]) == ("full", 3893, False)
        assert newer["mode"] == "fast" and n == 2

def test_only_recorded_and_fast_lines_give_the_newest_line(tmp_path):
    res, newer, n = finish.test_result(ledger(tmp_path, FAST, REC))
    assert (res["mode"], res["passed"], res["recorded"]) == ("integration", 1, True) and newer is None and n == 0

def test_commits_after_full(tmp_path):
    assert finish.commits_after_full(ledger(tmp_path, C3, FULL, FAST)) == []
    assert finish.commits_after_full(ledger(tmp_path, FULL, C3, FAST, C4, C3)) == ["T3", "T4"]
    assert finish.commits_after_full(ledger(tmp_path, C3, FAST)) == []
    assert finish.commits_after_full(ledger(tmp_path, FULL, OLDREC, C3)) == ["T3"]
    assert finish.commits_after_full(tmp_path / "missing" / "progress.md") == []

def test_finish_prints_the_full_run_a_newer_recorded_run_and_the_commits(tmp_path):
    p = ledger(tmp_path, FULL, C3, REC)
    cp = run_plan_tools("finish", "--ledger", p, "--log", p.with_name("incidents.jsonl"), cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    out = cp.out.splitlines()
    i = out.index("tests (full): 3893 passed, 0 failed, 8 skipped in 812.3s")
    assert out[i + 1] == "- newer recorded integration run (not the run's result): 1 passed, 0 failed, 0 skipped in 4.0s"
    assert out[i + 2] == "- committed after this full run: T3 (it does not cover them; rerun sl run_tests --full)"

def test_finish_without_commits_after_the_full_run_prints_no_commit_line(tmp_path):
    p = ledger(tmp_path, C3, FULL)
    cp = run_plan_tools("finish", "--ledger", p, "--log", p.with_name("incidents.jsonl"), cwd=tmp_path)
    assert "committed after this full run" not in cp.out

def test_open_incidents_drop_gone_files_and_ruled_locations(tmp_path):
    git_finish_593(tmp_path, "init", "-q")
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    p = ledger(tmp_path, "- Ruling: b.py:3 is intended (B127)")
    log = p.with_name("incidents.jsonl")
    log.write_text("".join(json.dumps(entry(f, n)) + "\n" for f, n in (("a.py", 1), ("b.py", 3), ("gone.py", 2), ("b.py", 30))), encoding="utf-8")
    assert [(e["file"], e["line"]) for e in finish.open_incidents(log)] == [("a.py", 1), ("b.py", 30)]

def test_open_incidents_outside_git_keep_missing_files(tmp_path):
    p = ledger(tmp_path)
    log = p.with_name("incidents.jsonl")
    log.write_text(json.dumps(entry("gone.py", 2)) + "\n", encoding="utf-8")
    assert [e["file"] for e in finish.open_incidents(log)] == ["gone.py"]

def test_open_incidents_normalize_paths_like_the_packet(tmp_path):
    git_finish_593(tmp_path, "init", "-q")
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    p = ledger(tmp_path, f"- Ruling: a.py:5 is intended (B127)")
    log = p.with_name("incidents.jsonl")
    rows = [("./a.py", 1), (str(tmp_path.resolve() / "a.py"), 2), ("./a.py", 5), ("./gone.py", 3)]
    log.write_text("".join(json.dumps(entry(f, n)) + "\n" for f, n in rows), encoding="utf-8")
    assert [(e["file"], e["line"]) for e in finish.open_incidents(log)] == [("a.py", 1), ("a.py", 2)]

def test_open_incidents_use_the_ledger_finish_was_given(tmp_path):
    git_finish_593(tmp_path, "init", "-q")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    p = ledger(tmp_path, "- Ruling: b.py:3 is intended (F-T2-1)")
    logdir = tmp_path / "other"
    logdir.mkdir()
    log = logdir / "incidents.jsonl"
    log.write_text(json.dumps(entry("b.py", 3)) + "\n", encoding="utf-8")
    assert finish.open_incidents(log) != []
    assert finish.open_incidents(log, ledger=p) == []
    cp = run_plan_tools("finish", "--ledger", p, "--log", log, cwd=tmp_path)
    assert "open incidents: 0" in cp.out, cp.both


# ---- test_finish_after_split_1588
# #1588: a commit after the full run that changed only plan, spec or not_code paths asks for no rerun.
LEDGER = "- tests full passed=5 failed=0 skipped=0 seconds=9.0\n"

QUIET = "- committed after this full run, no test input changed: DC1 (plan, spec or not_code paths only; no rerun needed)"

WARN = "- committed after this full run: T4 (it does not cover them; rerun sl run_tests --full)"

def git_finish_after_split_1588(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(cwd), *args],
                          capture_output=True, text=True, check=True).stdout.strip()

def repo_finish_after_split_1588(tmp_path):
    r = tmp_path.resolve() / "r"
    (r / "docs" / "plans").mkdir(parents=True)
    git_finish_after_split_1588(r, "init", "-q", "-b", "main")
    (r / "docs" / "plans" / "p.md").write_text("**Spec:** `docs/specs/s.md` (approved)\n\n## Tasks\n", encoding="utf-8")
    git_finish_after_split_1588(r, "add", "-A")
    git_finish_after_split_1588(r, "commit", "-q", "-m", "init")
    return r

def commit(r, *names):
    for n in names:
        p = r / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(p.read_text(encoding="utf-8") + "x\n" if p.exists() else "x\n", encoding="utf-8")
    git_finish_after_split_1588(r, "add", "-A")
    git_finish_after_split_1588(r, "commit", "-q", "-m", "c")
    return git_finish_after_split_1588(r, "rev-parse", "HEAD")

def split(tmp_path, r, *ids_shas):
    ledger = tmp_path / "progress.md"
    ledger.write_text(LEDGER + "".join(f"- commit {i} {s}\n" for i, s in ids_shas), encoding="utf-8")
    return ledger, finish.after_split(ledger, r, r / "docs" / "plans" / "p.md")

def summary(tmp_path, r, *ids_shas):
    sd = r / ".superlite"
    sd.mkdir(exist_ok=True)
    ledger = sd / "progress.md"
    ledger.write_text(LEDGER + "".join(f"- commit {i} {s}\n" for i, s in ids_shas), encoding="utf-8")
    return finish.summary(ledger, tmp_path / "none.jsonl", tmp_path / "lint.jsonl", str(r / "docs" / "plans" / "p.md"),
                          sl_dir=sd)

def test_docs_only_commit_needs_no_rerun(tmp_path):
    r = repo_finish_after_split_1588(tmp_path)
    sha = commit(r, "docs/plans/p.md")
    assert split(tmp_path, r, ("DC1", sha))[1] == ([], ["DC1"])
    out = summary(tmp_path, r, ("DC1", sha))
    assert QUIET in out and "rerun sl run_tests --full)" not in out

def test_spec_and_beside_files_are_quiet(tmp_path):
    r = repo_finish_after_split_1588(tmp_path)
    sha = commit(r, "docs/specs/s.md", "docs/plans/p.build-report.md")
    assert split(tmp_path, r, ("DC1", sha))[1] == ([], ["DC1"])

def test_not_code_glob_is_quiet(tmp_path):
    r = repo_finish_after_split_1588(tmp_path)
    (r / ".superlite").mkdir()
    (r / ".superlite" / "test-cmd.json").write_text('{"test": "true", "not_code": ["docs/**"]}', encoding="utf-8")
    commit(r, "README.md")  # the config is committed before the run's full test
    sha = commit(r, "docs/x.md")
    assert split(tmp_path, r, ("DC1", sha))[1] == ([], ["DC1"])

def test_code_commit_keeps_warning(tmp_path):
    r = repo_finish_after_split_1588(tmp_path)
    sha = commit(r, "src/a.py")
    assert split(tmp_path, r, ("T4", sha))[1] == (["T4"], [])
    assert WARN in summary(tmp_path, r, ("T4", sha))

def test_unlisted_sha_keeps_warning(tmp_path):
    r = repo_finish_after_split_1588(tmp_path)
    assert split(tmp_path, r, ("DC1", "abc1234"))[1] == (["DC1"], [])

def test_mixed_ids_print_both_lines(tmp_path):
    r = repo_finish_after_split_1588(tmp_path)
    code = commit(r, "src/a.py")
    quiet = commit(r, "docs/plans/p.md")
    out = summary(tmp_path, r, ("T4", code), ("DC1", quiet))
    assert WARN in out and QUIET in out
    assert out.index(WARN) < out.index(QUIET)

def test_same_stem_test_file_keeps_warning(tmp_path):
    r = tmp_path.resolve() / "r"
    r.mkdir()
    git_finish_after_split_1588(r, "init", "-q", "-b", "main")
    (r / "p.md").write_text("# plan\n", encoding="utf-8")
    git_finish_after_split_1588(r, "add", "-A")
    git_finish_after_split_1588(r, "commit", "-q", "-m", "init")
    ledger = tmp_path / "progress.md"

    def after(*names):
        sha = commit(r, *names)
        ledger.write_text(LEDGER + f"- commit DC1 {sha}\n", encoding="utf-8")
        return finish.after_split(ledger, r, r / "p.md")

    assert after("p.test.js") == (["DC1"], [])
    assert after("p.build-report.md", "p.build-report.json", "p.progress.md", "p.followup.progress.md",
                 "p.followup-2.progress.md") == ([], ["DC1"])
    assert after("p.followup-x.progress.md") == (["DC1"], [])

def test_plan_only_commit_in_app_subfolder_is_quiet(tmp_path):
    top = tmp_path.resolve() / "mono"
    r = top / "app"
    (r / "docs" / "plans").mkdir(parents=True)
    git_finish_after_split_1588(top, "init", "-q", "-b", "main")
    (r / "docs" / "plans" / "p.md").write_text("# plan\n", encoding="utf-8")
    git_finish_after_split_1588(top, "add", "-A")
    git_finish_after_split_1588(top, "commit", "-q", "-m", "init")
    sha = commit(top, "app/docs/plans/p.md")
    ledger = tmp_path / "progress.md"
    ledger.write_text(LEDGER + f"- commit DC1 {sha}\n", encoding="utf-8")
    assert finish.after_split(ledger, r, r / "docs" / "plans" / "p.md") == ([], ["DC1"])


# ---- test_finish_archive_1560_1571_1572
# #1560 #1571 #1572: finish archives beside the plan, copies an inline follow-up's ledger and commits the plan's spec.
def git_finish_archive_1560_1571_1572(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()

@pytest.fixture
def quiet(monkeypatch):
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_AUTOCOMMIT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(finish, "drop_trees", lambda sd: None)
    monkeypatch.setattr(finish, "log_auto", lambda *a, **k: 0)
    monkeypatch.setattr(finish, "ci_line", lambda sd: None)

@pytest.fixture
def repo_finish_archive_1560_1571_1572(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "repo"
    root.mkdir()
    git_finish_archive_1560_1571_1572(root, "init", "-q")
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false"),
                       ("core.hooksPath", ".git/hooks")):
        git_finish_archive_1560_1571_1572(root, "config", key, value)
    (root / ".git" / "info").mkdir(exist_ok=True)
    (root / ".git" / "info" / "exclude").write_text(".superlite/\n", encoding="utf-8")
    (root / "README.md").write_text("r\n", encoding="utf-8")
    git_finish_archive_1560_1571_1572(root, "add", "README.md")
    git_finish_archive_1560_1571_1572(root, "commit", "-q", "-m", "init")
    sd = root / ".superlite"
    sd.mkdir()
    (sd / "progress.md").write_text("- Ruling: x\n", encoding="utf-8")
    runs = tmp_path.resolve() / "runs"
    monkeypatch.setattr(run_archive, "archive_dir", lambda sd: runs)
    monkeypatch.setattr(core_archive, "archive_dir", lambda sd: runs)  # run_dirs moved there (W2.0) and calls its own archive_dir
    monkeypatch.chdir(root)
    return root

def finish_out(root, plan):
    sd = root / ".superlite"
    return finish.summary(sd / "progress.md", sd / "incidents.jsonl", sd / "lint.jsonl", plan, archive=True)

def line(out, prefix):
    found = [ln for ln in out.splitlines() if ln.startswith(prefix)]
    return found[0] if found else None

@pytest.mark.usefixtures("quiet")
def test_untracked_spec_is_committed(repo_finish_archive_1560_1571_1572):
    (repo_finish_archive_1560_1571_1572 / "docs" / "plans").mkdir(parents=True)
    (repo_finish_archive_1560_1571_1572 / "docs" / "specs").mkdir()
    (repo_finish_archive_1560_1571_1572 / "docs" / "specs" / "s.md").write_text("spec\n", encoding="utf-8")
    plan = repo_finish_archive_1560_1571_1572 / "docs" / "plans" / "p.md"
    plan.write_text("# P\n**Spec:** docs/specs/s.md\n\n## Tasks\n", encoding="utf-8")
    out = finish_out(repo_finish_archive_1560_1571_1572, str(plan))
    assert git_finish_archive_1560_1571_1572(repo_finish_archive_1560_1571_1572, "ls-files", "docs/specs/s.md") == "docs/specs/s.md"
    assert git_finish_archive_1560_1571_1572(repo_finish_archive_1560_1571_1572, "ls-files", "docs/plans/p.md") == "docs/plans/p.md"
    assert "docs/specs/s.md" in line(out, "archived: ")

@pytest.mark.usefixtures("quiet")
def test_spec_under_superlite_is_not_committed(repo_finish_archive_1560_1571_1572):
    (repo_finish_archive_1560_1571_1572 / "docs" / "plans").mkdir(parents=True)
    (repo_finish_archive_1560_1571_1572 / ".superlite" / "spec.md").write_text("spec\n", encoding="utf-8")
    plan = repo_finish_archive_1560_1571_1572 / "docs" / "plans" / "p.md"
    plan.write_text("# P\n**Spec:** .superlite/spec.md\n\n## Tasks\n", encoding="utf-8")
    out = finish_out(repo_finish_archive_1560_1571_1572, str(plan))
    assert ".superlite/spec.md" not in line(out, "archived: ")
    assert git_finish_archive_1560_1571_1572(repo_finish_archive_1560_1571_1572, "ls-files", ".superlite") == ""

@pytest.mark.usefixtures("quiet")
def test_no_plans_folder_says_why(repo_finish_archive_1560_1571_1572, tmp_path):
    plan = repo_finish_archive_1560_1571_1572 / ".superlite" / "plan.md"
    plan.write_text("# plan\n", encoding="utf-8")
    out = finish_out(repo_finish_archive_1560_1571_1572, str(plan))
    assert line(out, "archived: ") == (
        "archived: none (no plans folder in the checkout (docs/plans, docs/superpowers/plans or docs/*/plans); "
        f"sl orchestrator end keeps the plan, build report and progress.md in {tmp_path.resolve()}/runs)")
    lines = out.splitlines()
    assert lines[lines.index(line(out, "archived: ")) + 1].startswith("stamp:")
    assert not (repo_finish_archive_1560_1571_1572 / "docs").exists()

@pytest.mark.usefixtures("quiet")
def test_archive_none_says_why(repo_finish_archive_1560_1571_1572):
    (repo_finish_archive_1560_1571_1572 / "docs" / "plans").mkdir(parents=True)
    plan = repo_finish_archive_1560_1571_1572 / "docs" / "plans" / "p.md"
    plan.write_text("# P\n**Archive:** none\n\n## Tasks\n", encoding="utf-8")
    out = finish_out(repo_finish_archive_1560_1571_1572, str(plan))
    assert line(out, "archived: ").startswith("archived: none (plan header **Archive:** none; ")

@pytest.mark.usefixtures("quiet")
def test_superlite_plan_subject_uses_topic(repo_finish_archive_1560_1571_1572):
    (repo_finish_archive_1560_1571_1572 / "docs" / "plans").mkdir(parents=True)
    plan = repo_finish_archive_1560_1571_1572 / ".superlite" / "plan.md"
    plan.write_text("# B9 topic\n", encoding="utf-8")
    finish_out(repo_finish_archive_1560_1571_1572, str(plan))
    subject = git_finish_archive_1560_1571_1572(repo_finish_archive_1560_1571_1572, "log", "-1", "--format=%s")
    assert subject.split("archive run ")[-1].lower().split(":")[0].endswith("-b9-topic")
    assert not subject.lower().split("run ")[-1].startswith("plan")

def archived_run(tmp_path, repo, plan):
    run = tmp_path.resolve() / "runs" / "20260101-000000"
    run.mkdir(parents=True)
    (run / "run.json").write_text(json.dumps({"worktree": str(repo), "plan": str(plan)}), encoding="utf-8")

def earlier_plan(repo):
    (repo / "docs" / "plans").mkdir(parents=True)
    plan = repo / "docs" / "plans" / "p.md"
    plan.write_text("# P\n**Spec:** docs/specs/s.md\n\n## Tasks\n", encoding="utf-8")
    (repo / "docs" / "plans" / "p.build-report.md").write_text("report\n", encoding="utf-8")
    (repo / "docs" / "specs").mkdir()
    (repo / "docs" / "specs" / "s.md").write_text("spec\n", encoding="utf-8")
    git_finish_archive_1560_1571_1572(repo, "add", "docs")
    git_finish_archive_1560_1571_1572(repo, "commit", "-q", "-m", "plan")
    return plan

@pytest.mark.usefixtures("quiet")
def test_inline_followup_archives_progress(repo_finish_archive_1560_1571_1572, tmp_path):
    plan = earlier_plan(repo_finish_archive_1560_1571_1572)
    archived_run(tmp_path, repo_finish_archive_1560_1571_1572, plan)
    out = finish_out(repo_finish_archive_1560_1571_1572, "")
    assert "history: no plan document (inline run); nothing recorded" in out or "history:" not in out
    assert line(out, "archived: docs/plans/p.followup.progress.md (committed ")
    assert git_finish_archive_1560_1571_1572(repo_finish_archive_1560_1571_1572, "ls-files", "docs/plans/p.followup.progress.md")

@pytest.mark.usefixtures("quiet")
def test_followup_commits_only_its_ledger(repo_finish_archive_1560_1571_1572, tmp_path):
    plan = earlier_plan(repo_finish_archive_1560_1571_1572)
    archived_run(tmp_path, repo_finish_archive_1560_1571_1572, plan)
    for f in (plan, repo_finish_archive_1560_1571_1572 / "docs" / "plans" / "p.build-report.md", repo_finish_archive_1560_1571_1572 / "docs" / "specs" / "s.md"):
        f.write_text(f.read_text(encoding="utf-8") + "edit\n", encoding="utf-8")
    finish_out(repo_finish_archive_1560_1571_1572, "")
    assert git_finish_archive_1560_1571_1572(repo_finish_archive_1560_1571_1572, "show", "--name-only", "--format=", "HEAD").splitlines() == ["docs/plans/p.followup.progress.md"]
    assert sorted(ln.split()[-1] for ln in git_finish_archive_1560_1571_1572(repo_finish_archive_1560_1571_1572, "status", "--porcelain").splitlines()) == [
        "docs/plans/p.build-report.md", "docs/plans/p.md", "docs/specs/s.md"]

@pytest.mark.usefixtures("quiet")
def test_inline_without_earlier_run_says_where(repo_finish_archive_1560_1571_1572, tmp_path):
    out = finish_out(repo_finish_archive_1560_1571_1572, "")
    assert ("progress.md: not archived in the repository (no earlier planned run of this checkout); "
            f"sl orchestrator end moves it to {tmp_path.resolve()}/runs/") in out


# ---- test_finish_archive_commit_1175
# #1175: finish commits the archives it writes, names the stamp rerun and warns about other uncommitted work.
def git_finish_archive_commit_1175(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()

@pytest.fixture
def repo_finish_archive_commit_1175(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    git_finish_archive_commit_1175(root, "init", "-q")
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false"),
                       ("core.hooksPath", ".git/hooks")):
        git_finish_archive_commit_1175(root, "config", key, value)
    (root / ".git" / "info").mkdir(exist_ok=True)
    (root / ".git" / "info" / "exclude").write_text(".superlite/\n", encoding="utf-8")
    (root / "README.md").write_text("r\n", encoding="utf-8")
    git_finish_archive_commit_1175(root, "add", "README.md")
    git_finish_archive_commit_1175(root, "commit", "-q", "-m", "init")
    sd = root / ".superlite"
    sd.mkdir()
    (sd / "progress.md").write_text("- Ruling: x\n", encoding="utf-8")
    (sd / "plan.md").write_text("# plan\n", encoding="utf-8")
    (root / "docs" / "plans").mkdir(parents=True)  # a .superlite plan is archived only into an existing plans folder (#1560)
    monkeypatch.chdir(root)
    return root

def plan_subject():
    return f"Archive run {time.strftime('%Y-%m-%d')}-plan: plan, build report and ledger"

def run_finish_archive_commit_1175(root, capsys, *extra, plan=".superlite/plan.md"):
    sd = root / ".superlite"
    code = finish.main(["--ledger", str(sd / "progress.md"), "--log", str(sd / "incidents.jsonl"),
                        "--plan", str(root / plan), *extra])
    got = capsys.readouterr()
    return code, got.out + got.err

def head(root):
    return git_finish_archive_commit_1175(root, "rev-parse", "HEAD")

def committed(root):
    return sorted(git_finish_archive_commit_1175(root, "show", "--name-only", "--format=", "HEAD").splitlines())

def line_finish_archive_commit_1175(out, prefix):
    found = [ln for ln in out.splitlines() if ln.startswith(prefix)]
    assert len(found) <= 1, found
    return found[0] if found else None

def archived_files(out):
    return line_finish_archive_commit_1175(out, "archived: ").removeprefix("archived: ").split(" (")[0].split(", ")

def hook(root, body):
    p = root / ".git" / "hooks" / "pre-commit"
    p.parent.mkdir(exist_ok=True)
    p.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    p.chmod(0o755)

@pytest.mark.usefixtures("quiet")
def test_archives_committed_and_tree_clean(repo_finish_archive_commit_1175, capsys):
    before = head(repo_finish_archive_commit_1175)
    code, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert code == 0
    assert git_finish_archive_commit_1175(repo_finish_archive_commit_1175, "rev-list", "--count", f"{before}..HEAD") == "1"
    files = archived_files(out)
    assert len(files) == 2 and all(f.startswith("docs/plans/") for f in files)
    assert committed(repo_finish_archive_commit_1175) == sorted(files)
    assert line_finish_archive_commit_1175(out, "archived: ") == (f"archived: {', '.join(files)} (committed {head(repo_finish_archive_commit_1175)[:10]}: "
                                       "they outlive the worktree)")
    assert git_finish_archive_commit_1175(repo_finish_archive_commit_1175, "status", "--porcelain") == ""
    assert line_finish_archive_commit_1175(out, "WARNING: uncommitted") is None
    assert git_finish_archive_commit_1175(repo_finish_archive_commit_1175, "log", "-1", "--format=%B") == plan_subject()

@pytest.mark.usefixtures("quiet")
def test_rerun_unchanged(repo_finish_archive_commit_1175, capsys):
    run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    first = head(repo_finish_archive_commit_1175)
    code, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert code == 0
    assert line_finish_archive_commit_1175(out, "archived: ") == (f"archived: {', '.join(archived_files(out))} (already committed: no change)")
    assert head(repo_finish_archive_commit_1175) == first

@pytest.mark.usefixtures("quiet")
def test_checkpoint_mode_commits_nothing(repo_finish_archive_commit_1175, capsys):
    (repo_finish_archive_commit_1175 / ".superlite" / "checkpoints.json").write_text(json.dumps(
        {"run": "r1", "entries": [{"task": "T1", "title": "t", "files": ["a.py"]}]}), encoding="utf-8")
    (repo_finish_archive_commit_1175 / "a.py").write_text("a\n", encoding="utf-8")
    before = head(repo_finish_archive_commit_1175)
    code, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert code == 0
    assert line_finish_archive_commit_1175(out, "archived: ") == (f"archived: {', '.join(archived_files(out))} (not committed: this run's tasks "
                                       "are checkpoints; run sl autocommit apply, then sl finish again)")
    assert head(repo_finish_archive_commit_1175) == before
    assert git_finish_archive_commit_1175(repo_finish_archive_commit_1175, "diff", "--cached", "--name-only") == ""
    assert line_finish_archive_commit_1175(out, "WARNING: uncommitted") is None
    assert line_finish_archive_commit_1175(out, "stamp:") == (
        f"stamp: none (no ship gate: {repo_finish_archive_commit_1175.resolve()}/.maxapp sets no test_paths and no smoke_plan with ui_paths)")

@pytest.mark.usefixtures("quiet")
def test_plan_in_docs_plans_commits_plan_and_report(repo_finish_archive_commit_1175, capsys):
    plans = repo_finish_archive_commit_1175 / "docs" / "plans"
    plans.mkdir(parents=True, exist_ok=True)
    names = ("a.md", "a.build-report.md", "a.build-report.json")
    for name in names:
        (plans / name).write_text(name + "\n", encoding="utf-8")
    code, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys, plan="docs/plans/a.md")
    assert code == 0
    want = sorted(["docs/plans/a.progress.md", *(f"docs/plans/{n}" for n in names)])
    assert sorted(archived_files(out)) == want
    assert len(archived_files(out)) == len(want)
    assert committed(repo_finish_archive_commit_1175) == want
    assert git_finish_archive_commit_1175(repo_finish_archive_commit_1175, "status", "--porcelain") == ""
    assert git_finish_archive_commit_1175(repo_finish_archive_commit_1175, "log", "-1", "--format=%s") == "Archive run a: plan, build report and ledger"

@pytest.mark.usefixtures("quiet")
def test_hook_refusal_is_reported(repo_finish_archive_commit_1175, capsys):
    hook(repo_finish_archive_commit_1175, "echo checking\necho nope\nexit 1\n")
    before = head(repo_finish_archive_commit_1175)
    code, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert code == 0
    assert line_finish_archive_commit_1175(out, "archived: ") == (f"archived: {', '.join(archived_files(out))} (not committed: nope; "
                                       "commit them with the branch before the full run)")
    assert head(repo_finish_archive_commit_1175) == before
    assert line_finish_archive_commit_1175(out, "WARNING: uncommitted") is None
    assert line_finish_archive_commit_1175(out, "stamp:") == NONE_GATE.format(root=repo_finish_archive_commit_1175.resolve())

@pytest.mark.usefixtures("quiet")
def test_other_work_not_swept_in(repo_finish_archive_commit_1175, capsys):
    (repo_finish_archive_commit_1175 / "src").mkdir()
    (repo_finish_archive_commit_1175 / "src" / "x.py").write_text("x\n", encoding="utf-8")
    git_finish_archive_commit_1175(repo_finish_archive_commit_1175, "add", "src/x.py")
    (repo_finish_archive_commit_1175 / ".build").mkdir()
    (repo_finish_archive_commit_1175 / ".build" / "junk").write_text("j\n", encoding="utf-8")
    code, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert code == 0
    assert "src/x.py" not in committed(repo_finish_archive_commit_1175)
    assert git_finish_archive_commit_1175(repo_finish_archive_commit_1175, "diff", "--cached", "--name-only") == "src/x.py"
    assert line_finish_archive_commit_1175(out, "WARNING: uncommitted") == (
        "WARNING: uncommitted changes outside the archives: 1 file(s) (src/x.py); commit them before the full run: "
        "a dirty tree gets no test stamp (#1175)")

@pytest.mark.usefixtures("quiet")
def test_warning_lists_five_then_counts_the_rest(repo_finish_archive_commit_1175, capsys):
    (repo_finish_archive_commit_1175 / "README.md").write_text("changed\n", encoding="utf-8")
    for i in range(6):
        (repo_finish_archive_commit_1175 / f"f{i}.txt").write_text("x\n", encoding="utf-8")
    _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert line_finish_archive_commit_1175(out, "WARNING: uncommitted").startswith(
        "WARNING: uncommitted changes outside the archives: 7 file(s) "
        "(README.md, f0.txt, f1.txt, f2.txt, f3.txt (+2 more)); ")

NONE_GATE = "stamp: none (no ship gate: {root}/.maxapp sets no test_paths and no smoke_plan with ui_paths)"

def stamp(root, sha, cmds):
    parent = git_finish_archive_commit_1175(root, "rev-parse", f"{sha}^")
    return (f"stamp: the archive commit {sha[:10]} changed only docs (*.md or docs/; ci_docs_only is on): maxapp ship "
            f"may take the {cmds} stamp of its parent {parent[:10]} for HEAD and checks that stamp itself; run {cmds} in "
            f"{root.resolve()} only when maxapp ship reports a missing stamp, and commit nothing after it (#1175, #1588)")

def old_stamp(root, sha, cmds):
    return (f"stamp: the archive commit {sha[:10]} is newer than every full run; maxapp ship needs a stamp for HEAD's "
            f"exact tree: run {cmds} in {root.resolve()} now and commit nothing after it (#1175)")

@pytest.mark.usefixtures("quiet")
def test_stamp_line_only_with_gates(repo_finish_archive_commit_1175, capsys):
    _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert "(committed " in out and line_finish_archive_commit_1175(out, "stamp:") == NONE_GATE.format(root=repo_finish_archive_commit_1175.resolve())
    cases = (("test_paths=Sources\n", "maxapp test"),
             ("test_paths=Sources\nsmoke_plan=x\nui_paths=UI\n", "maxapp test and maxapp smoke"),
             ("smoke_plan=x\nui_paths=UI\n", "maxapp smoke"),
             ("smoke_plan=x\ntest_paths=\n", None))
    for i, (text, cmds) in enumerate(cases):
        (repo_finish_archive_commit_1175 / ".maxapp").write_text(text, encoding="utf-8")
        (repo_finish_archive_commit_1175 / ".superlite" / "progress.md").write_text(f"- Ruling: case {i}\n", encoding="utf-8")
        _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
        assert "(committed " in out
        assert line_finish_archive_commit_1175(out, "stamp:") == (NONE_GATE.format(root=repo_finish_archive_commit_1175.resolve()) if cmds is None
                                       else stamp(repo_finish_archive_commit_1175, head(repo_finish_archive_commit_1175), cmds))
    (repo_finish_archive_commit_1175 / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert "(already committed: no change)" in out
    assert line_finish_archive_commit_1175(out, "stamp:") == (
        f"stamp: no archive commit; maxapp ship needs a stamp for HEAD's exact tree: run maxapp test in {repo_finish_archive_commit_1175.resolve()} "
        "unless they already ran green on it, and commit nothing after it (#1246)")

@pytest.mark.usefixtures("quiet")
def test_stamp_line_keeps_old_text_with_ci_docs_only_no(repo_finish_archive_commit_1175, capsys):
    (repo_finish_archive_commit_1175 / ".maxapp").write_text("test_paths=Sources\nci_docs_only=no\n", encoding="utf-8")
    _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert line_finish_archive_commit_1175(out, "stamp:") == old_stamp(repo_finish_archive_commit_1175, head(repo_finish_archive_commit_1175), "maxapp test")

@pytest.mark.usefixtures("quiet")
def test_trailers_end_the_message(repo_finish_archive_commit_1175, capsys):
    code, _ = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys, "--trailer", "Claude-Session: https://x", "--trailer", "Reviewed-by: y")
    assert code == 0
    assert git_finish_archive_commit_1175(repo_finish_archive_commit_1175, "log", "-1", "--format=%B").splitlines() == [
        plan_subject(), "", "Claude-Session: https://x", "Reviewed-by: y"]

@pytest.mark.usefixtures("quiet")
def test_bad_trailer_exits_2_before_writing(repo_finish_archive_commit_1175, capsys):
    before = head(repo_finish_archive_commit_1175)
    code, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys, "--trailer", "bad")
    assert code == 2
    assert out.startswith("finish: --trailer") and "'bad'" in out
    assert "apply:" not in out
    assert not any((repo_finish_archive_commit_1175 / "docs" / "plans").iterdir())
    assert head(repo_finish_archive_commit_1175) == before

@pytest.mark.usefixtures("quiet")
def test_commit_archives_states(repo_finish_archive_commit_1175):
    plans = repo_finish_archive_commit_1175 / "docs" / "plans"
    plans.mkdir(parents=True, exist_ok=True)
    (plans / "a.md").write_text("a\n", encoding="utf-8")
    args = (repo_finish_archive_commit_1175, ["docs/plans/a.md"], "Archive run a: plan, build report and ledger", [])
    assert finish.commit_archives(*args) == ("committed", head(repo_finish_archive_commit_1175))
    assert finish.commit_archives(*args) == ("unchanged", "")
    (plans / "a.md").write_text("b\n", encoding="utf-8")
    hook(repo_finish_archive_commit_1175, "echo nope\nexit 1\n")
    assert finish.commit_archives(*args) == ("failed", "nope")

@pytest.mark.usefixtures("quiet")
def test_ignored_path_is_the_reason_not_the_hint(repo_finish_archive_commit_1175, capsys, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)  # a global advice.addIgnoredFile=false would hide the hints
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    (repo_finish_archive_commit_1175 / ".gitignore").write_text("docs/plans/\n", encoding="utf-8")
    git_finish_archive_commit_1175(repo_finish_archive_commit_1175, "add", ".gitignore")
    git_finish_archive_commit_1175(repo_finish_archive_commit_1175, "commit", "-q", "-m", "ignore")
    before = head(repo_finish_archive_commit_1175)
    code, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert code == 0
    assert line_finish_archive_commit_1175(out, "archived: ") == (f"archived: {', '.join(archived_files(out))} (not committed: docs/plans; "
                                       "commit them with the branch before the full run)")
    assert head(repo_finish_archive_commit_1175) == before

@pytest.mark.usefixtures("quiet")
def test_commit_archives_cuts_a_long_reason(repo_finish_archive_commit_1175):
    (repo_finish_archive_commit_1175 / "a.md").write_text("a\n", encoding="utf-8")
    hook(repo_finish_archive_commit_1175, f"echo {'n' * 300}\nexit 1\n")
    assert finish.commit_archives(repo_finish_archive_commit_1175, ["a.md"], "s", []) == ("failed", "n" * 200)

@pytest.mark.usefixtures("quiet")
def test_commit_archives_without_git(repo_finish_archive_commit_1175, monkeypatch, tmp_path):
    (repo_finish_archive_commit_1175 / "a.md").write_text("a\n", encoding="utf-8")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    state, reason = finish.commit_archives(repo_finish_archive_commit_1175, ["a.md"], "s", [])
    assert state == "failed" and "git" in reason

@pytest.mark.usefixtures("quiet")
def test_no_plans_folder_archives_nothing(repo_finish_archive_commit_1175, capsys):
    (repo_finish_archive_commit_1175 / "docs" / "plans").rmdir()
    (repo_finish_archive_commit_1175 / "docs").rmdir()
    before = head(repo_finish_archive_commit_1175)
    code, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert code == 0
    assert line_finish_archive_commit_1175(out, "archived: ").startswith("archived: none (no plans folder in the checkout")
    assert head(repo_finish_archive_commit_1175) == before and not (repo_finish_archive_commit_1175 / "docs").exists()


# ---- test_finish_archive_subject_1375
# #1375: finish's archive commit subject follows a conventional-commit convention when the project uses one.
CONVENTIONAL = "chore(superlite): archive run p"

PLAIN = "Archive run p: plan, build report and ledger"

def root_of(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
    return root

def subject(root, header=None):
    plan = root / "plan.md"
    plan.write_text((f"# P\n\n**Commit:** {header}\n\n" if header else "# P\n\n") + "## Tasks\n", encoding="utf-8")
    return finish.archive_subject(str(plan), root, "p")

@pytest.mark.usefixtures("quiet")
@pytest.mark.parametrize("header", ["fix(x): {ticket} {title}", "{type}({scope}): {title}", "feat!: {title}"])
def test_conventional_template_gives_chore_subject(tmp_path, header):
    assert subject(root_of(tmp_path), header) == CONVENTIONAL

@pytest.mark.usefixtures("quiet")
def test_testcmd_commit_subject_counts(tmp_path):
    root = root_of(tmp_path)
    (root / ".superlite").mkdir()
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps({"commit_subject": "chore: {tid} {title}"}), encoding="utf-8")
    assert subject(root) == CONVENTIONAL

@pytest.mark.usefixtures("quiet")
@pytest.mark.parametrize("name,body", [(".commitlintrc", "{}"), (".commitlintrc.json", "{}"),
                                       ("commitlint.config.js", "module.exports = {}"),
                                       ("package.json", '{"commitlint": {}}')])
def test_commitlint_config_counts(tmp_path, name, body):
    root = root_of(tmp_path)
    (root / name).write_text(body, encoding="utf-8")
    assert subject(root) == CONVENTIONAL

@pytest.mark.usefixtures("quiet")
@pytest.mark.parametrize("name", [".commitlintrc.yaml", ".commitlintrc.yml", ".commitlintrc.js", ".commitlintrc.cjs",
                                  ".commitlintrc.mjs", ".commitlintrc.ts", ".commitlintrc.cts", "commitlint.config.cjs",
                                  "commitlint.config.mjs", "commitlint.config.ts", "commitlint.config.cts"])
def test_every_commitlint_extension_counts(tmp_path, name):
    root = root_of(tmp_path)
    (root / name).write_text("", encoding="utf-8")
    assert subject(root) == CONVENTIONAL

@pytest.mark.usefixtures("quiet")
@pytest.mark.parametrize("pkg", ['{"name": "x"}', "not json"])
def test_plain_repo_keeps_archive_subject(tmp_path, pkg):
    root = root_of(tmp_path)
    (root / "package.json").write_text(pkg, encoding="utf-8")
    assert subject(root) == PLAIN

@pytest.mark.usefixtures("quiet")
@pytest.mark.parametrize("header", ["{ticket} {tid}: {title}", "Fix: {title}"])
def test_non_conventional_template_keeps_archive_subject(tmp_path, header):
    assert subject(root_of(tmp_path), header) == PLAIN

@pytest.mark.usefixtures("quiet")
def test_commit_archives_uses_conventional_subject(repo_finish_archive_commit_1175, capsys):
    (repo_finish_archive_commit_1175 / ".commitlintrc").write_text("{}", encoding="utf-8")
    git_finish_archive_commit_1175(repo_finish_archive_commit_1175, "add", ".commitlintrc")
    git_finish_archive_commit_1175(repo_finish_archive_commit_1175, "commit", "-q", "-m", "chore: commitlint")
    code, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert code == 0, out
    assert git_finish_archive_commit_1175(repo_finish_archive_commit_1175, "log", "-1", "--format=%s").startswith("chore(superlite): archive run ")


# ---- test_finish_auto_error_471
# finish.read_stops: a commit_task exception's target carries the error (#471).
SCRIPTS_finish_auto_error_471 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

def stops(tmp_path, file, line, context):
    p = tmp_path / "incidents.jsonl"
    p.write_text(json.dumps({"kind": "exception", "agent": "commit_task", "resolution": "open",
                             "file": file, "line": line, "context": context}) + "\n")
    return finish.read_stops(p)

def test_import_failure_target_carries_error(tmp_path):
    got = stops(tmp_path, "notebooks/01_frame.py", 3,
                "T2: ModuleNotFoundError: No module named 'marimo'; nothing committed")
    assert got == [("exception", "commit_task", "notebooks/01_frame.py:3 ModuleNotFoundError: No module named 'marimo'")]

def test_line_zero_crash_target(tmp_path):
    got = stops(tmp_path, "pkg/a.py", 0, "T1: import check crashed under /x/python: boom; nothing committed")
    assert got[0][2] == "pkg/a.py import check crashed under /x/python: boom"

def test_scope_block_keeps_bare_file(tmp_path):
    got = stops(tmp_path, "src/x.py", 0, "T1: change outside Owns blocked by commit_task; nothing committed")
    assert got[0][2] == "src/x.py"

def test_long_reason_cut(tmp_path):
    assert stops(tmp_path, "a.py", 1, "T1: " + "E" * 300)[0][2] == "a.py:1 " + "E" * 150

def test_empty_reason_keeps_file(tmp_path):
    assert stops(tmp_path, "a.py", 2, "T1: ")[0][2] == "a.py:2"

def test_non_t_task_prefix_stripped(tmp_path):
    got = stops(tmp_path, "f.py", 3, "S2: ModuleNotFoundError: No module named x; nothing committed")
    assert got[0][2] == "f.py:3 ModuleNotFoundError: No module named x"

def test_unprefixed_error_keeps_its_name(tmp_path):
    assert stops(tmp_path, "f.py", 1, "TypeError: bad")[0][2] == "f.py:1 TypeError: bad"

def test_blocked_by_commit_task_is_scope_block(tmp_path):
    assert stops(tmp_path, "f.py", 0, "S1: x.py blocked by commit_task; nothing committed")[0][2] == "f.py"


# ---- test_finish_auto_fold_1558
# #1558: finish folds the open commit_task scope blocks of a run into one feedback entry.
def scope(file, **kw):
    return {"kind": "exception", "agent": "commit_task", "file": file, "line": 0,
            "context": "T2: change outside Owns; nothing committed", **kw}

def write_log(path, entries):
    path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")

EXAMPLE = [scope("src/a.py"), scope("src/b.py"), scope("src/a.py"),
           {"kind": "exception", "agent": "commit_task", "file": "src/c.py", "line": 3,
            "context": "T2: ImportError: x; nothing committed"}]

def test_scope_blocks_fold_into_one_entry(tmp_path, monkeypatch):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "prime.md").write_text("p\n", encoding="utf-8")
    (sd / "progress.md").write_text("", encoding="utf-8")
    write_log(sd / "incidents.jsonl", EXAMPLE)
    calls = []
    monkeypatch.setattr(feedback, "add_auto", lambda tool, kind, target, version, **kw: calls.append((tool, kind, target)) or True)
    monkeypatch.setattr(finish, "drop_trees", lambda sd: None)
    monkeypatch.chdir(tmp_path)
    assert finish.main(["--plan", str(sd)]) == 0
    assert len(calls) == 2
    assert calls[0][2].startswith("scope blocks: 2 files outside Owns")

def test_auto_stops_example(tmp_path):
    log = tmp_path / "i.jsonl"
    write_log(log, EXAMPLE)
    assert finish.auto_stops(log) == [
        ("exception", "commit_task", "scope blocks: 2 files outside Owns (src/a.py, src/b.py)", ""),
        ("exception", "commit_task", "src/c.py:3 ImportError: x", "")]

def test_more_than_three_names_say_more(tmp_path):
    log = tmp_path / "i.jsonl"
    write_log(log, [scope(f"f{i}") for i in range(1, 6)])
    assert finish.auto_stops(log)[0][2] == "scope blocks: 5 files outside Owns (f1, f2, f3, +2 more)"
    write_log(log, [scope("f1")])
    assert finish.auto_stops(log)[0][2] == "scope blocks: 1 file outside Owns (f1)"

def test_resolved_block_is_no_stop(tmp_path):
    log = tmp_path / "i.jsonl"
    write_log(log, [scope("f1", resolution="fixed"), scope("f2")])
    assert finish.auto_stops(log)[0][2] == "scope blocks: 1 file outside Owns (f2)"

def test_stops_line_still_counts_each_block(tmp_path):
    log = tmp_path / "i.jsonl"
    write_log(log, [EXAMPLE[0], EXAMPLE[1], EXAMPLE[3]])
    assert finish.stops_line(finish.read_stops(log)) == "superlite stops this run: 3 exception (commit_task)"

def test_scope_block_with_space_in_name_folds(tmp_path):
    log = tmp_path / "i.jsonl"
    write_log(log, [scope("src/my file.py"), scope("src/b.py"),
                    {"kind": "exception", "agent": "commit_task", "file": "src/c.py", "line": 3,
                     "context": "T2: ; nothing committed"}])
    assert finish.auto_stops(log) == [
        ("exception", "commit_task", "scope blocks: 2 files outside Owns (src/my file.py, src/b.py)", ""),
        ("exception", "commit_task", "src/c.py:3", "")]

def finish_run(sd, monkeypatch, calls, ok=True):
    monkeypatch.setattr(feedback, "add_auto", lambda tool, kind, target, version, **kw: calls.append(target) or ok)
    monkeypatch.setattr(finish, "drop_trees", lambda sd: None)
    assert finish.main(["--plan", str(sd)]) == 0

def run_folder(tmp_path, entries):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "prime.md").write_text("p\n", encoding="utf-8")
    (sd / "progress.md").write_text("", encoding="utf-8")
    write_log(sd / "incidents.jsonl", entries)
    return sd

def test_second_finish_logs_no_second_scope_entry(tmp_path, monkeypatch):
    sd = run_folder(tmp_path, [scope("src/a.py")])
    monkeypatch.chdir(tmp_path)
    calls = []
    finish_run(sd, monkeypatch, calls)
    with (sd / "incidents.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(scope("src/b.py")) + "\n")
    finish_run(sd, monkeypatch, calls)
    assert [c for c in calls if c.startswith("scope blocks")] == ["scope blocks: 1 file outside Owns (src/a.py)"]
    assert "commit_task|exception|scope blocks" in json.loads((sd / "finish-auto.json").read_text())

def test_failed_scope_entry_is_written_by_the_next_finish(tmp_path, monkeypatch):
    sd = run_folder(tmp_path, [scope("src/a.py")])
    monkeypatch.chdir(tmp_path)
    calls = []
    finish_run(sd, monkeypatch, calls, ok=False)
    finish_run(sd, monkeypatch, calls, ok=True)
    assert len(calls) == 2

def test_block_resolved_later_is_no_stop(tmp_path):
    log = tmp_path / "i.jsonl"
    row = {"kind": "exception", "agent": "commit_task", "file": "src/a.py", "line": 3,
           "context": "T2: ImportError: x; nothing committed"}
    write_log(log, [row, {**row, "resolution": "resolved"}])
    assert finish.read_stops(log) == []
    assert finish.stops_line(finish.read_stops(log)) is None
    assert finish.auto_stops(log) == []
    write_log(log, [row, {**row, "resolution": "resolved"}, row])
    assert finish.auto_stops(log) == [("exception", "commit_task", "src/a.py:3 ImportError: x", "")]

def test_resolution_by_incident_resolve_closes_the_block(tmp_path):
    log = tmp_path / "i.jsonl"
    row = {"kind": "exception", "agent": "commit_task", "file": "src/a.py", "line": 3,
           "context": "T2: ImportError: x; nothing committed"}
    done = {"kind": "exception", "agent": "coordinator", "file": "src/a.py", "line": 3,
            "context": "accepted: fine", "resolution": "accepted"}
    write_log(log, [row, done])
    assert finish.read_stops(log) == []
    assert finish.auto_stops(log) == []


# ---- test_finish_b237
# B237: finish counts the plan's rulings, treats the prime dispatch as the send, and archives the plan files.
@pytest.fixture
def quiet_finish_b237(monkeypatch):
    monkeypatch.setattr(finish, "drop_trees", lambda sd: None)
    monkeypatch.setattr(finish, "log_auto", lambda *a, **k: 0)
    monkeypatch.setattr(finish, "ci_line", lambda sd: None)

def run_dir(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    return sd

@pytest.mark.usefixtures("quiet_finish_b237")
def test_fenced_ruling_ignored(tmp_path):
    p = tmp_path / "p.md"
    p.write_text("Ruling: a\n```\nRuling: in code\n```\n- Ruling: [scope] b\n~~~\nRuling: tilde\n~~~\n", encoding="utf-8")
    assert finish.plan_rulings(str(p)) == ["a", "[scope] b"]
    assert finish.plan_rulings("") == []
    assert finish.plan_rulings(str(tmp_path / "missing.md")) == []

@pytest.mark.usefixtures("quiet_finish_b237")
def test_plan_rulings_counted(tmp_path):
    sd = run_dir(tmp_path)
    (sd / "progress.md").write_text("- Ruling: x\n", encoding="utf-8")
    plan = tmp_path / "plan.md"
    plan.write_text("Ruling: a\nRuling: x\n", encoding="utf-8")
    out = finish.summary(str(sd / "progress.md"), str(sd / "i.jsonl"), plan=str(plan))
    assert "rulings: 2" in out
    lines = out.splitlines()
    assert lines.index("- x") < lines.index("- a")

@pytest.mark.usefixtures("quiet_finish_b237")
def test_plan_scope_ruling_listed(tmp_path):
    sd = run_dir(tmp_path)
    (sd / "progress.md").write_text("", encoding="utf-8")
    plan = tmp_path / "plan.md"
    plan.write_text("Ruling: [scope] drop y\n", encoding="utf-8")
    out = finish.summary(str(sd / "progress.md"), str(sd / "i.jsonl"), plan=str(plan))
    assert "scope rulings: 1" in out and "- drop y" in out

@pytest.mark.usefixtures("quiet_finish_b237")
def test_no_plan_keeps_spec_path(tmp_path):
    sd = run_dir(tmp_path)
    (sd / "progress.md").write_text("", encoding="utf-8")
    (sd / "spec.md").write_text("Ruling: from spec\n", encoding="utf-8")
    out = finish.summary(str(sd / "progress.md"), str(sd / "i.jsonl"), plan="")
    assert "rulings: 1" in out and "- from spec" in out

def lint_setup(tmp_path, dispatch=None):
    sd = run_dir(tmp_path)
    (sd / "lint-log.jsonl").write_text(
        json.dumps({"time": "2026-11-12T11:01:07", "pending": ["T1"]}) + "\n"
        + json.dumps({"time": "2026-11-12T11:02:00", "pending": ["T1"]}) + "\n", encoding="utf-8")
    (sd / "progress.md").write_text("- unblocked: dispatched T1 at 11:03:15\n", encoding="utf-8")
    if dispatch is not None:
        (sd / "dispatch-log.jsonl").write_text(dispatch, encoding="utf-8")
    return sd

def unblocked(sd):
    return finish.unblocked_report(str(sd / "progress.md"), str(sd / "lint-log.jsonl"))

@pytest.mark.usefixtures("quiet_finish_b237")
def test_prime_dispatch_counts_as_send(tmp_path):
    sd = lint_setup(tmp_path, json.dumps({"time": "2026-11-12T11:01:20", "fresh": ["T1"]}) + "\n")
    line = unblocked(sd)
    assert not line.startswith("unblocked: NO") and "max lag 13s" in line

@pytest.mark.usefixtures("quiet_finish_b237")
def test_without_dispatch_log_unchanged(tmp_path):
    sd = lint_setup(tmp_path)
    assert unblocked(sd) == ("unblocked: NO - T1 still waiting at the next lint (offered 11:01:07, next lint 11:02:00, "
                             "sent 11:03:15); max lag 128s")

@pytest.mark.usefixtures("quiet_finish_b237")
def test_bad_dispatch_log_lines_skipped(tmp_path):
    sd = lint_setup(tmp_path, "not json\n" + json.dumps({"time": "2026-11-12T11:01:20"}) + "\n")
    assert unblocked(sd).startswith("unblocked: NO - T1 still waiting")

def archive_summary(tmp_path, monkeypatch, result):
    sd = run_dir(tmp_path)
    (sd / "progress.md").write_text("", encoding="utf-8")
    (sd / "metrics.jsonl").write_text("", encoding="utf-8")
    plan = tmp_path / "plan.md"
    plan.write_text("p\n", encoding="utf-8")
    monkeypatch.setattr(run_archive, "keep_in_plans", lambda *a, **k: result)
    monkeypatch.setattr(finish, "history_section", lambda *a, **k: "history: x")
    monkeypatch.chdir(tmp_path)
    return finish.summary(str(sd / "progress.md"), str(sd / "i.jsonl"), plan=str(plan), archive=True)

@pytest.mark.usefixtures("quiet_finish_b237")
def test_archived_line_printed(tmp_path, monkeypatch):
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):  # the summary runs git in tmp_path
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.setenv("LC_ALL", "C")
    out = archive_summary(tmp_path, monkeypatch, ["docs/plans/a.md", "docs/plans/a.progress.md"])
    assert ("archived: docs/plans/a.md, docs/plans/a.progress.md, plan.md (not committed: fatal: not a git repository "
            "(or any of the parent directories): .git; commit them with the branch before the full run)") in out

@pytest.mark.usefixtures("quiet_finish_b237")
def test_nothing_archived_no_line(tmp_path, monkeypatch):
    assert "archived:" not in archive_summary(tmp_path, monkeypatch, [])


# ---- test_finish_closeout
# #140: `finish` names the superlite-side stops of the run (guard blocks, no-result test runs, commit scope blocks),
# logs each as an `auto` feedback entry and asks for friction; #178: `finish --plan P` reads P's run folder.
FRICTION = "superlite friction this run"

SID = "finish-closeout-1"

@pytest.fixture
def auto_calls(monkeypatch):
    """Swappable fake of feedback.add_auto (T1): records the calls by default; the real one (into the isolated
    SUPERLITE_HOME) when SUPERLITE_REAL=1."""
    calls: list[tuple] = []
    if os.environ.get("SUPERLITE_REAL") == "1":
        real = feedback.add_auto

        def spy(*a):
            calls.append(a)
            return real(*a)

        monkeypatch.setattr(feedback, "add_auto", spy)
    else:
        monkeypatch.setattr(feedback, "add_auto", lambda *a: calls.append(a) or True)
    return calls

def hook_finish_closeout(kind, tool, target, agent="coordinator"):
    return {"kind": kind, "agent": agent, "tool": tool, "target": target}

def no_result(reason="pytest produced no results"):
    return {"file": "-", "line": 0, "context": reason, "agent": "run_tests", "kind": "no-result", "resolution": "open"}

def test_finish_reports_stops_and_logs_auto(tmp_path, capsys, auto_calls):
    plan = run_folder_finish_closeout(tmp_path, [hook_finish_closeout("rule-block", "block-coordinator-edits", "src/a.py"),
                                 hook_finish_closeout("rule-block", "block-coordinator-edits", "src/b.py"), no_result()])
    out = finish_out_finish_closeout(capsys, "--plan", str(plan))
    line = "superlite stops this run: 2 rule-block (block-coordinator-edits), 1 no-result (run_tests)"
    assert line in out.splitlines()
    assert out.index(line) < out.index(FRICTION)  # the friction prompt closes the section
    assert len(auto_calls) == 3
    tools = sorted((tool, reason) for tool, reason, _target, _ver in auto_calls)
    assert tools == [("block-coordinator-edits", "rule-block")] * 2 + [("run_tests", "no-result")]
    assert {t for _tool, _reason, t, _ver in auto_calls} >= {"src/a.py", "src/b.py"}
    assert all(ver == feedback.version() for *_rest, ver in auto_calls)

def test_no_stops_no_line(tmp_path, capsys, auto_calls):
    plan = run_folder_finish_closeout(tmp_path, [{"file": "a.py", "line": 1, "context": "boom", "kind": "exception", "resolution": "open"},
                                 {"kind": "verified", "file": "t.py", "line": 0, "context": "ok"}])
    out = finish_out_finish_closeout(capsys, "--plan", str(plan))
    assert "superlite stops" not in out and FRICTION in out
    assert auto_calls == []

def test_commit_scope_blocks_count_and_resolved_ones_do_not(tmp_path, capsys, auto_calls):
    scope = {"file": "src/x.py", "line": 0, "context": "T1: change outside Owns blocked by commit_task; nothing committed",
             "kind": "exception", "agent": "commit_task", "resolution": "open"}
    plan = run_folder_finish_closeout(tmp_path, [scope, {**scope, "context": "T1: src/x.py committed with T1; earlier block resolved", "resolution": "resolved"},
                                 {**scope, "file": "src/y.py", "kind": "workaround", "resolution": "accepted",
                                  "context": "T1: a workaround the user accepted"},
                                 {"file": "a.py", "line": 1, "context": "boom", "kind": "exception", "agent": "implementer", "resolution": "open"}])
    out = finish_out_finish_closeout(capsys, "--plan", str(plan))
    assert not [ln for ln in out.splitlines() if ln.startswith("superlite stops this run")]  # the resolved block is no stop
    assert auto_calls == []  # the only scope block was resolved later: feedback gets none

def test_all_stop_kinds_are_counted(tmp_path, capsys, auto_calls):
    plan = run_folder_finish_closeout(tmp_path, [hook_finish_closeout("rule-rewrite", "rewrite-test-runs", "pytest -x"), hook_finish_closeout("guard-error", "Bash", "ValueError: x"),
                                 hook_finish_closeout("rule-block", "lint --stable", "shared checkout"), hook_finish_closeout("rule-block", "lint --stable", "human gate")])
    out = finish_out_finish_closeout(capsys, "--plan", str(plan))
    assert ("superlite stops this run: 2 rule-block (lint --stable), 1 rule-rewrite (rewrite-test-runs), "
            "1 guard-error (Bash)") in out.splitlines()
    assert len(auto_calls) == 4

def test_feedback_failure_never_fails_finish(tmp_path, capsys, monkeypatch):
    def boom(*a):
        raise OSError("disk full")

    monkeypatch.setattr(feedback, "add_auto", boom)
    plan = run_folder_finish_closeout(tmp_path, [hook_finish_closeout("rule-block", "block-coordinator-edits", "src/a.py")])
    out = finish_out_finish_closeout(capsys, "--plan", str(plan))
    assert "superlite stops this run: 1 rule-block (block-coordinator-edits)" in out and FRICTION in out
    monkeypatch.setattr(feedback, "add_auto", lambda *a: False)  # the inbox cannot be written
    assert "superlite stops this run: 1 rule-block" in finish_out_finish_closeout(capsys, "--plan", str(plan))

def test_finish_defaults_follow_plan(tmp_path, capsys, monkeypatch, auto_calls):
    """The session is bound to run A; `finish --plan B` reads B's ledger and log, not A's (#178)."""
    run_a, run_b = tmp_path / "wa", tmp_path / "wb"
    run_folder_finish_closeout(run_a, [hook_finish_closeout("rule-block", "block-coordinator-edits", "a-only.py")], commit="T1 aaaaaaaaaa from-a")
    plan_b = run_folder_finish_closeout(run_b, [no_result()], commit="T2 bbbbbbbbbb from-b")
    for w in (run_a, run_b):
        (w / ".git").write_text("gitdir: x\n", encoding="utf-8")  # linked worktrees
    launch = tmp_path / "launch"
    launch.mkdir()
    monkeypatch.chdir(launch)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    state.bind(run_a / ".superlite")
    own = finish_out_finish_closeout(capsys)  # no --plan: the binding's run
    assert "from-a" in own and "from-b" not in own and "1 rule-block (block-coordinator-edits)" in own
    auto_calls.clear()
    out = finish_out_finish_closeout(capsys, "--plan", str(plan_b))
    assert "from-b" in out and "from-a" not in out
    assert "superlite stops this run: 1 no-result (run_tests)" in out.splitlines()
    assert [c[0] for c in auto_calls] == ["run_tests"]
    explicit = finish_out_finish_closeout(capsys, "--plan", str(plan_b), "--ledger", str(run_a / ".superlite" / "progress.md"))
    assert "from-a" in explicit  # an explicit --ledger still wins


# ---- test_finish_end_trees_614
# #614: finish and `orchestrator end` drop the run's idle test trees and orphaned DerivedData, one stderr line.
LINE0 = "removed 1 test tree(s) and 0 orphaned DerivedData folder(s), 0.0 GB"

@pytest.fixture
def isolated_git(tmp_path, monkeypatch):
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):  # finish.main runs git add and commit
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))

@pytest.mark.usefixtures("isolated_git")
def test_git_env_isolated(tmp_path):
    import os

    assert "GIT_DIR" not in os.environ and os.environ["GIT_CEILING_DIRECTORIES"] == str(tmp_path.parent)

def repo_finish_end_trees_614(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    for cmd in (["init", "-q"], ["config", "user.email", "a@b.c"], ["config", "user.name", "n"]):
        subprocess.run(["git", "-C", str(r), *cmd], check=True)
    (r / "a.txt").write_text("a", encoding="utf-8")
    subprocess.run(["git", "-C", str(r), "add", "a.txt"], check=True)
    subprocess.run(["git", "-C", str(r), "commit", "-qm", "init"], check=True)
    sd = r / ".superlite"
    sd.mkdir()
    (sd / "progress.md").write_text("- commit T1 abcdef1234 t1\n", encoding="utf-8")
    (sd / "incidents.jsonl").write_text("", encoding="utf-8")
    (sd / "stable.json").write_text("{}", encoding="utf-8")
    plan = sd / "plan.md"
    plan.write_text("# plan\n", encoding="utf-8")
    return r, plan

def fake(monkeypatch, names, calls=None):
    def clean_idle(root):
        if calls is not None:
            calls.append(root)
        return list(names)
    monkeypatch.setattr(trees, "clean_idle", clean_idle, raising=False)
    monkeypatch.setattr(trees, "sweep_derived_data", lambda home=None: (0, 0))

@pytest.mark.usefixtures("isolated_git")
def test_finish_drops_idle_trees(tmp_path, monkeypatch, capsys):
    r, plan = repo_finish_end_trees_614(tmp_path)
    calls = []
    fake(monkeypatch, ["T1"], calls)
    finish.main(["--plan", str(plan)])
    assert [str(c) for c in calls] == [str(r)]
    assert f"finish: {LINE0}" in capsys.readouterr().err

@pytest.mark.usefixtures("isolated_git")
def test_end_drops_idle_trees(tmp_path, monkeypatch, capsys):
    r, plan = repo_finish_end_trees_614(tmp_path)
    fake(monkeypatch, ["T1"])
    assert orchestrator.main(["end", "--plan", str(plan)]) == 0
    assert f"orchestrator: {LINE0}" in capsys.readouterr().err

@pytest.mark.usefixtures("isolated_git")
def test_no_line_when_nothing_removed(tmp_path, monkeypatch, capsys):
    r, plan = repo_finish_end_trees_614(tmp_path)
    fake(monkeypatch, [])
    assert finish.main(["--plan", str(plan)]) == 0
    assert "removed" not in capsys.readouterr().err

@pytest.mark.usefixtures("isolated_git")
def test_finish_stdout_unchanged(tmp_path, monkeypatch, capsys):
    r, plan = repo_finish_end_trees_614(tmp_path)
    fake(monkeypatch, [])
    finish.main(["--plan", str(plan)])
    plain = capsys.readouterr()
    fake(monkeypatch, ["T1"])
    finish.main(["--plan", str(plan)])
    with_trees = capsys.readouterr()
    runs = [o.out.splitlines() for o in (plain, with_trees)]
    assert all(any(ln.startswith("archived:") for ln in run) for run in runs)
    # #1175: the first run commits the archives, the second finds them committed
    first, second = ([ln for ln in run if not ln.startswith("archived:")] for run in runs)
    assert second == first
    assert "finish: removed 1 test tree(s)" in with_trees.err

@pytest.mark.usefixtures("isolated_git")
def test_cleanup_error_is_ignored(tmp_path, monkeypatch, capsys):
    r, plan = repo_finish_end_trees_614(tmp_path)

    def boom(root):
        raise OSError("x")
    monkeypatch.setattr(trees, "clean_idle", boom, raising=False)
    assert finish.main(["--plan", str(plan)]) == 0
    assert orchestrator.main(["end", "--plan", str(plan)]) == 0

@pytest.mark.usefixtures("isolated_git")
def test_end_refused_cleans_nothing(tmp_path, monkeypatch):
    r, plan = repo_finish_end_trees_614(tmp_path)
    calls = []
    fake(monkeypatch, ["T1"], calls)
    monkeypatch.setattr(state, "live_owner", lambda sd: "other-session")
    assert orchestrator.main(["end", "--plan", str(plan)]) == 2
    assert calls == []

@pytest.mark.usefixtures("isolated_git")
def test_end_cleans_run_root(tmp_path, monkeypatch):
    r, plan = repo_finish_end_trees_614(tmp_path)
    calls = []
    fake(monkeypatch, [], calls)
    assert orchestrator.main(["end", "--plan", str(plan)]) == 0
    assert [str(c) for c in calls] == [str(r)]

@pytest.mark.usefixtures("isolated_git")
def test_busy_tree_survives_finish(tmp_path, monkeypatch, capsys):
    """clean_idle (T1) keeps a busy tree: finish reports only what it returned (T1 e.g.: T3 busy -> T1, worker-W2)."""
    r, plan = repo_finish_end_trees_614(tmp_path)
    fake(monkeypatch, ["T1", "worker-W2"])
    finish.main(["--plan", str(plan)])
    assert "removed 2 test tree(s)" in capsys.readouterr().err


# ---- test_finish_gates_548_547
# #548/#547: finish does not file a signal-killed no-result, and refuses while render edits are applied.
def test_signal_kill_not_filed(tmp_path):
    log = tmp_path / "incidents.jsonl"
    rows = [
        {"kind": "no-result", "tool": "run_tests", "file": "-", "signal": "SIGKILL"},
        {"kind": "no-result", "tool": "run_tests", "file": "-"},
    ]
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    assert finish.read_stops(log) == [("no-result", "run_tests", "")]

def test_open_render_edit_refuses(tmp_path, capsys):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "render-edits.json").write_text(
        json.dumps({"files": {"Demo/Seed.swift": {"existed": True}}, "started": 1}), encoding="utf-8")
    (sd / "progress.md").write_text("", encoding="utf-8")
    (sd / "incidents.jsonl").write_text("", encoding="utf-8")
    (sd / "stable.json").write_text("{}", encoding="utf-8")
    assert finish.main(["--ledger", str(sd / "progress.md"), "--log", str(sd / "incidents.jsonl")]) == 2
    cap = capsys.readouterr()
    assert "BLOCKED: render edits still applied: Demo/Seed.swift; run sl render_edit restore first" in cap.out + cap.err


# ---- test_finish_grouping
# Open incidents in the finish summary: identical incidents collapse, most frequent first, a limit with a more line.
def inc(file="a.swift", line=1, kind="exception", context="x"):
    return {"file": file, "line": line, "kind": kind, "context": context}

A = inc()

B = inc(file="b.swift", line=2, kind="flaky", context="y")

def test_groups_identical_incidents():
    out = finish.group_incidents([A, A, A, B])
    assert out == ["- 3x a.swift:1 [exception] x", "- b.swift:2 [flaky] y"]

def test_most_frequent_first():
    assert finish.group_incidents([B, A, A])[0] == "- 2x a.swift:1 [exception] x"

def test_ties_keep_log_order():
    assert finish.group_incidents([B, A]) == ["- b.swift:2 [flaky] y", "- a.swift:1 [exception] x"]

def test_missing_kind_is_unknown():
    out = finish.group_incidents([{"file": "a.swift", "line": 1, "context": "x"}])
    assert out == ["- a.swift:1 [unknown] x"]

def test_limit_adds_more_line():
    many = [inc(file=f"f{i}.swift", line=i, kind="flaky", context="c") for i in range(20)]
    out = finish.group_incidents(many, limit=15)
    assert len(out) == 16
    assert out[0] == "- f0.swift:0 [flaky] c"
    assert out[-1] == "- (+5 more)"

def test_default_limit_is_fifteen():
    many = [inc(file=f"f{i}.swift", line=i, kind="flaky", context="c") for i in range(20)]
    assert finish.group_incidents(many)[-1] == "- (+5 more)"

def test_no_more_line_at_the_limit():
    exact = [inc(file=f"f{i}.swift", line=i) for i in range(15)]
    assert len(finish.group_incidents(exact, limit=15)) == 15

def test_header_counts_total_and_distinct(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "progress.md").write_text("# Progress ledger\n", encoding="utf-8")
    log = [A, A, A, B]
    (sl / "i.jsonl").write_text("\n".join(json.dumps(e) for e in log) + "\n", encoding="utf-8")
    text = run_plan_tools("finish", "--ledger", sl / "progress.md", "--log", sl / "i.jsonl", cwd=tmp_path).out
    assert "open incidents: 4 (2 distinct)" in text
    assert "- 3x a.swift:1 [exception] x" in text


# ---- test_finish_held
FINISH = "finish"

def summary_finish_held(tmp_path, text):
    led = tmp_path / "progress.md"
    led.write_text(text, encoding="utf-8")
    return run_plan_tools(FINISH, "--ledger", led, "--log", tmp_path / "incidents.jsonl", cwd=tmp_path).out.splitlines()

def test_finish_lists_held(tmp_path):
    out = summary_finish_held(tmp_path, "- Hold T5: ssh sign-in\n- Hold T7: App Store sign-in\n")
    i = out.index("held: 2 (still waiting for a human step)")
    assert out[i + 1:i + 4] == ["- T5: ssh sign-in", "- T7: App Store sign-in", "- release one: sl hold --release Tn"]

def test_finish_skips_released_and_committed(tmp_path):
    out = summary_finish_held(tmp_path, "- Hold T5: x\n- Release T5\n- Hold T6: y\n- commit T6 abcdef1234 t6\n")
    assert not any(ln.startswith("held:") for ln in out)


# ---- test_finish_last_full_498
# finish and the build report take the run's last full run as its test result and name a newer run beside it (#498);
# finish's checkpoint note names `sl autocommit apply --trailer` (B96 follow-up).
FULL_finish_last_full_498 = "- tests full passed=5777 failed=4 skipped=2 seconds=812.3"

FAST2 = "- tests fast passed=3 failed=1 skipped=0 seconds=0.8"

REC_finish_last_full_498 = "- tests full passed=1333 failed=0 skipped=0 seconds=900 recorded"

def finish_out_finish_last_full_498(tmp_path, p):
    cp = run_plan_tools("finish", "--ledger", p, "--log", p.with_name("incidents.jsonl"), cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    return cp.out

def test_test_result_last_full_wins_and_names_newer_fast(tmp_path):
    res, newer, n = finish.test_result(ledger(tmp_path, FAST2, FULL_finish_last_full_498, FAST))
    assert res == {"mode": "full", "passed": 5777, "failed": 4, "skipped": 2, "seconds": 812.3, "recorded": False}
    assert newer == {"mode": "fast", "passed": 12, "failed": 0, "skipped": 0, "seconds": 1.2, "recorded": False} and n == 1

def test_test_result_counts_every_newer_run_and_keeps_the_newest(tmp_path):
    res, newer, n = finish.test_result(ledger(tmp_path, FULL_finish_last_full_498, FAST2, FAST))
    assert res["passed"] == 5777 and newer["passed"] == 12 and n == 2

def test_test_result_full_newest_has_no_newer(tmp_path):
    res, newer, n = finish.test_result(ledger(tmp_path, FAST, FULL_finish_last_full_498))
    assert res["mode"] == "full" and res["passed"] == 5777 and newer is None and n == 0

def test_test_result_recorded_full_never_counts_as_full(tmp_path):
    res, newer, n = finish.test_result(ledger(tmp_path, FULL_finish_last_full_498, REC_finish_last_full_498, FAST))
    assert res == {"mode": "full", "passed": 5777, "failed": 4, "skipped": 2, "seconds": 812.3, "recorded": False}
    assert newer["passed"] == 12 and n == 2

def test_test_result_without_full_run_is_the_newest_line(tmp_path):
    res, newer, n = finish.test_result(ledger(tmp_path, FAST, FAST2))
    assert res["mode"] == "fast" and res["passed"] == 3 and newer is None and n == 0

def test_test_result_none_and_missing(tmp_path):
    assert finish.test_result(ledger(tmp_path)) == (None, None, 0)
    assert finish.test_result(tmp_path / "nope" / "progress.md") == (None, None, 0)

def test_finish_prints_the_full_run_and_the_newer_fast_run(tmp_path):
    lines = finish_out_finish_last_full_498(tmp_path, ledger(tmp_path, FULL_finish_last_full_498, FAST)).splitlines()
    i = lines.index("tests (full): 5777 passed, 4 failed, 2 skipped in 812.3s")
    assert lines[i + 1] == "- newer fast run (not the run's result): 12 passed, 0 failed, 0 skipped in 1.2s"
    assert not any(x.startswith("tests (fast)") for x in lines)

def test_finish_counts_several_newer_runs(tmp_path):
    out = finish_out_finish_last_full_498(tmp_path, ledger(tmp_path, FULL_finish_last_full_498, FAST2, FAST))
    assert "- 2 newer fast runs (not the run's result), newest: 12 passed, 0 failed, 0 skipped in 1.2s" in out.splitlines()

def test_finish_full_newest_prints_one_line(tmp_path):
    out = finish_out_finish_last_full_498(tmp_path, ledger(tmp_path, FAST, FULL_finish_last_full_498))
    assert "tests (full): 5777 passed, 4 failed, 2 skipped in 812.3s" in out.splitlines() and "newer fast run" not in out

def test_finish_recorded_and_fast_only_keep_their_labels(tmp_path):
    assert "tests (full, recorded): 1333 passed, 0 failed, 0 skipped in 900.0s" in finish_out_finish_last_full_498(tmp_path, ledger(tmp_path, REC_finish_last_full_498)).splitlines()
    assert "tests (fast): 3 passed, 1 failed, 0 skipped in 0.8s" in finish_out_finish_last_full_498(tmp_path, ledger(tmp_path, FAST, FAST2)).splitlines()
    assert "tests: none recorded" in finish_out_finish_last_full_498(tmp_path, ledger(tmp_path)).splitlines()

def test_checkpoint_note_names_the_trailer_flag(tmp_path, monkeypatch):
    from superlite.gitops import autocommit
    p = ledger(tmp_path)
    (p.parent / "checkpoints.json").write_text(json.dumps({"run": "r1", "entries": [{"task": "T1", "title": "T1 x", "files": ["a.py"], "sha": "s"}]}), encoding="utf-8")
    monkeypatch.setattr(autocommit, "is_on", lambda *a, **k: False)
    text = "\n".join(finish.checkpoint_note(p))
    assert "no trailer" not in text
    assert ('`sl autocommit apply` (one commit per task, subjects below; add `--trailer "Key: value"`, repeatable, '
            "for each attribution line your harness requires)") in text

def test_report_takes_the_last_full_run_and_names_the_newer_fast_run(tmp_path):
    p = fixture(tmp_path)
    sl = tmp_path / ".superlite"
    ledger(tmp_path, FULL_finish_last_full_498, FAST)
    (sl / "test-summary.json").write_text(json.dumps({"passed": 12, "failed": 0, "skipped": 0, "mode": "fast"}), encoding="utf-8")
    c = json.loads(go_finish_last_full_498(tmp_path, p, "--json"))
    assert c["quality"]["tests"]["passed"] == 5777 and c["quality"]["tests"]["failed"] == 4
    assert c["quality"]["tests_newer"]["passed"] == 12 and c["quality"]["tests_from"] == "progress.md"
    want = "tests 5777 passed, 4 failed (last full run; newer fast run: 12 passed, 0 failed)"
    assert want + "; first-time pass" in go_finish_last_full_498(tmp_path, p)
    assert "quality: " + want + "; first-time pass" in go_finish_last_full_498(tmp_path, p, "--full")

def test_report_fast_only_says_so_and_falls_back_without_ledger_lines(tmp_path):
    p = fixture(tmp_path)
    sl = tmp_path / ".superlite"
    ledger(tmp_path, FAST)
    assert "tests 12 passed, 0 failed (fast run; no full run); first-time pass" in go_finish_last_full_498(tmp_path, p)
    ledger(tmp_path)
    (sl / "test-summary.json").write_text(json.dumps({"passed": 9, "failed": 1, "skipped": 0, "mode": "fast"}), encoding="utf-8")
    c = json.loads(go_finish_last_full_498(tmp_path, p, "--json"))
    assert c["quality"]["tests"]["failed"] == 1 and c["quality"]["tests_newer"] is None and c["quality"]["tests_from"] == "test-summary.json"
    assert "tests 9 passed, 1 failed; first-time pass" in go_finish_last_full_498(tmp_path, p)

def test_report_renders_an_old_saved_report_without_tests_newer(tmp_path):
    p = fixture(tmp_path)
    c = json.loads(go_finish_last_full_498(tmp_path, p, "--json"))
    for k in ("tests_newer", "tests_from"):
        c["quality"].pop(k, None)
    c["quality"]["tests"] = {"passed": 9, "failed": 1}
    assert "tests 9 passed, 1 failed;" in report.render(c) and "tests 9 passed, 1 failed;" in report.summary(c, "x.md")


# ---- test_finish_moved_493
# #493: finish warns when the default branch moved in files the run owns.
SCRIPTS_finish_moved_493 = ROOT / "skills" / "subagent-driven-development" / "scripts"

TAIL = "; merge {ref} into this branch before shipping (finishing skill: conflict step)"

def git_finish_moved_493(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout.strip()

def commit_finish_moved_493(cwd, files, msg):
    for name, text in files.items():
        p = cwd / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    git_finish_moved_493(cwd, "add", "-A")
    git_finish_moved_493(cwd, "commit", "-q", "-m", msg)

def setup_finish_moved_493(tmp_path):
    main = tmp_path.resolve() / "repo"
    main.mkdir()
    git_finish_moved_493(main, "init", "-q", "-b", "main")
    git_finish_moved_493(main, "config", "user.name", "t")
    git_finish_moved_493(main, "config", "user.email", "t@t")
    commit_finish_moved_493(main, {"src/a.py": "a\n", "src/b.py": "b\n", "docs/d.md": "d\n"}, "init")
    base = git_finish_moved_493(main, "rev-parse", "HEAD")
    wt = main / ".claude" / "worktrees" / "run"
    git_finish_moved_493(main, "worktree", "add", "-q", "-b", "superlite/run", str(wt), "HEAD")
    (wt / ".superlite").mkdir()
    return main, wt, base

def line_finish_moved_493(ref, n, k, base, files):
    return (f"WARNING: {ref} moved in {n} file{'s' if n != 1 else ''} this run owns ({k} commit{'s' if k != 1 else ''} "
            f"since this branch left it at {base[:10]}): {files}" + TAIL.format(ref=ref))

def test_moved_in_owned_file_warns(tmp_path):
    main, wt, base = setup_finish_moved_493(tmp_path)
    commit_finish_moved_493(wt, {"src/a.py": "a2\n"}, "run edits a")
    commit_finish_moved_493(main, {"src/a.py": "a3\n", "docs/d.md": "d2\n"}, "main edits a and d")
    assert finish.moved_lines(wt / ".superlite") == [line_finish_moved_493("main", 1, 1, base, "src/a.py")]

def test_plan_owns_count_without_a_branch_change(tmp_path):
    main, wt, base = setup_finish_moved_493(tmp_path)
    plan = wt / "plan.md"
    plan.write_text("# P\n\n### T1 a\n**Owns:** src/b.py, src/new.py\n", encoding="utf-8")
    commit_finish_moved_493(main, {"src/b.py": "b2\n"}, "one")
    commit_finish_moved_493(main, {"src/c.py": "c\n"}, "two")
    assert finish.moved_lines(wt / ".superlite", str(plan)) == [line_finish_moved_493("main", 1, 2, base, "src/b.py")]

def test_uncommitted_tracked_change_counts(tmp_path):
    main, wt, base = setup_finish_moved_493(tmp_path)
    (wt / "src" / "b.py").write_text("b-dirty\n")
    commit_finish_moved_493(main, {"src/b.py": "b2\n"}, "main edits b")
    assert finish.moved_lines(wt / ".superlite") == [line_finish_moved_493("main", 1, 1, base, "src/b.py")]

def test_nothing_moved_or_disjoint_is_quiet(tmp_path):
    main, wt, base = setup_finish_moved_493(tmp_path)
    commit_finish_moved_493(wt, {"src/a.py": "a2\n"}, "run edits a")
    assert finish.moved_lines(wt / ".superlite") == []
    commit_finish_moved_493(main, {"docs/d.md": "d2\n"}, "main edits d only")
    assert finish.moved_lines(wt / ".superlite") == []

def test_merged_default_branch_is_quiet(tmp_path):
    main, wt, base = setup_finish_moved_493(tmp_path)
    plan = wt / "plan.md"
    plan.write_text("# P\n\n### T1 a\n**Owns:** src/b.py\n", encoding="utf-8")
    commit_finish_moved_493(main, {"src/b.py": "b2\n"}, "main edits b")
    assert finish.moved_lines(wt / ".superlite", str(plan)) == [line_finish_moved_493("main", 1, 1, base, "src/b.py")]
    git_finish_moved_493(wt, "merge", "-q", "--no-edit", "main")
    assert finish.moved_lines(wt / ".superlite", str(plan)) == []

def test_origin_same_commit_gives_one_line(tmp_path):
    main, wt, base = setup_finish_moved_493(tmp_path)
    commit_finish_moved_493(wt, {"src/a.py": "a2\n"}, "run edits a")
    commit_finish_moved_493(main, {"src/a.py": "a3\n"}, "main edits a")
    git_finish_moved_493(main, "update-ref", "refs/remotes/origin/main", git_finish_moved_493(main, "rev-parse", "HEAD"))
    git_finish_moved_493(main, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    assert finish.moved_lines(wt / ".superlite") == [line_finish_moved_493("main", 1, 1, base, "src/a.py")]

def test_origin_ahead_of_local_gets_its_own_line(tmp_path):
    main, wt, base = setup_finish_moved_493(tmp_path)
    commit_finish_moved_493(wt, {"src/a.py": "a2\n"}, "run edits a")
    commit_finish_moved_493(main, {"src/a.py": "a3\n"}, "main edits a")
    git_finish_moved_493(main, "update-ref", "refs/remotes/origin/main", git_finish_moved_493(main, "rev-parse", "HEAD"))
    git_finish_moved_493(main, "reset", "-q", "--hard", base)
    assert finish.moved_lines(wt / ".superlite") == [line_finish_moved_493("origin/main", 1, 1, base, "src/a.py")]

def test_many_files_are_cut(tmp_path):
    main, wt, base = setup_finish_moved_493(tmp_path)
    names = {f"src/m{i}.py": "x\n" for i in range(7)}
    commit_finish_moved_493(wt, names, "run adds seven")
    commit_finish_moved_493(main, {k: "y\n" for k in names}, "main adds the same seven")
    got = finish.moved_lines(wt / ".superlite")
    assert got == [line_finish_moved_493("main", 7, 1, base, "src/m0.py, src/m1.py, src/m2.py, src/m3.py, src/m4.py (+2 more)")]

def test_outside_git_is_quiet(tmp_path):
    (tmp_path / ".superlite").mkdir()
    assert finish.moved_lines(tmp_path / ".superlite") == []

def test_summary_prints_the_warning_before_the_last_line(tmp_path):
    main, wt, base = setup_finish_moved_493(tmp_path)
    commit_finish_moved_493(wt, {"src/a.py": "a2\n"}, "run edits a")
    commit_finish_moved_493(main, {"src/a.py": "a3\n"}, "main edits a")
    sd = wt / ".superlite"
    (sd / "progress.md").write_text(f"- start {base}\n", encoding="utf-8")
    lines = finish.summary(str(sd / "progress.md"), str(sd / "incidents.jsonl")).splitlines()
    assert line_finish_moved_493("main", 1, 1, base, "src/a.py") in lines
    assert lines[-1].startswith("next: sl orchestrator end")


# ---- test_finish_next_end_497
# #497: finish ends with `sl orchestrator end` as its own next step; the finishing skill has a conflict step.
TAIL_finish_next_end_497 = " (archives the run markers; the coordinator guard blocks every edit, a merge-conflict fix too, until it runs)"

def lines_finish_next_end_497(tmp_path, *extra, incidents=""):
    led = tmp_path / "progress.md"
    led.write_text("- commit T1 abcdef1234 t1\n", encoding="utf-8")
    (tmp_path / "incidents.jsonl").write_text(incidents, encoding="utf-8")
    out = run_plan_tools(FINISH, "--ledger", led, "--log", tmp_path / "incidents.jsonl", *extra, cwd=tmp_path).out
    return [ln for ln in out.splitlines() if ln.strip()]

def test_next_line_is_last(tmp_path):
    out = lines_finish_next_end_497(tmp_path)
    assert out[-1] == "next: sl orchestrator end" + TAIL_finish_next_end_497
    assert not any(ln.startswith("after finishing:") for ln in out)

def test_next_line_is_last_with_open_incidents(tmp_path):
    inc = json.dumps({"file": "a.py", "line": 3, "context": "boom", "agent": "probe_run", "status": "open"}) + "\n"
    out = lines_finish_next_end_497(tmp_path, incidents=inc)
    assert out[-1] == "next: sl orchestrator end" + TAIL_finish_next_end_497

def test_finishing_skill_has_conflict_step():
    text = (ROOT_plan_tools / "skills" / "finishing-a-development-branch" / "SKILL.md").read_text(encoding="utf-8")
    for need in ("conflict", "sl orchestrator end", "git merge", "run_tests --full"):
        assert need in text, need


# ---- test_finish_open_incidents
# finish.open_incidents and the report count the same open incidents the review packet shows:
# stale TDD-red test failures and superseded (later fixed) locations are not open.
def entry_finish_open_incidents(file="b.py", line=2, kind="exception", resolution="open", context="boom", **extra):
    e = {"file": file, "line": line, "kind": kind, "resolution": resolution, "context": context}
    e.update(extra)
    return e

def write_log_finish_open_incidents(path, entries, raw=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join([json.dumps(e) for e in entries] + list(raw)) + "\n", encoding="utf-8")
    return path

STALE = entry_finish_open_incidents(file="tests/test_a.py", line=1, kind="test-failure", context="test_x failed: AssertionError")

GREEN = {"files": {"tests/test_a.py": [3, 0]}, "failures": []}

RED = {"files": {"tests/test_a.py": [2, 1]}, "failures": ["tests/test_a.py::test_x: AssertionError"]}

def test_stale_tdd_red_dropped(tmp_path):
    log = write_log_finish_open_incidents(tmp_path / "incidents.jsonl", [STALE])
    assert finish.open_incidents(log, GREEN) == []
    assert finish.open_incidents(log, RED) == [STALE]

def test_full_run_closes_unfiled_run_tests_failure(tmp_path):
    """#81: finish counts what the packet counts: a later green full run closes a `-` run_tests failure."""
    e = entry_finish_open_incidents(file="-", line=0, kind="test-failure", context="frontend: failed", agent="run_tests")
    log = write_log_finish_open_incidents(tmp_path / "incidents.jsonl", [e])
    green_full = {"mode": "full", "passed": 9, "failed": 0, "failures": [], "files": {}}
    assert finish.open_incidents(log, [green_full]) == []
    assert finish.open_incidents(log, [dict(green_full, failed=1, failures=["-::frontend: failed"])]) == [e]

def test_stale_tdd_red_with_test_path_context(tmp_path):
    e = dict(STALE, context="tests/test_a.py::test_x failed")
    assert finish.open_incidents(write_log_finish_open_incidents(tmp_path / "incidents.jsonl", [e]), GREEN) == []

def test_stale_other_test_still_open(tmp_path):
    other = dict(STALE, context="test_y failed")
    log = write_log_finish_open_incidents(tmp_path / "incidents.jsonl", [other])
    summary = {"files": {"tests/test_a.py": [2, 1]}, "failures": ["tests/test_a.py::test_x: boom"]}
    assert finish.open_incidents(log, summary) == []  # test_y is not among the failures: it is green now
    summary["failures"] = ["tests/test_a.py::test_y: boom"]
    assert finish.open_incidents(log, summary) == [other]

def test_superseded_location_dropped(tmp_path):
    log = write_log_finish_open_incidents(tmp_path / "incidents.jsonl",
                    [entry_finish_open_incidents(file="a.py", line=3), entry_finish_open_incidents(file="a.py", line=3, resolution="fixed")])
    assert finish.open_incidents(log) == []

def test_reopened_location_stays_open(tmp_path):
    first = entry_finish_open_incidents(file="a.py", line=3)
    log = write_log_finish_open_incidents(tmp_path / "incidents.jsonl", [first, entry_finish_open_incidents(file="a.py", line=3, resolution="fixed"), first])
    assert finish.open_incidents(log) == [first]  # the entry before the `fixed` one is closed; the reopened one is open

def test_superseded_only_its_own_location(tmp_path):
    keep = entry_finish_open_incidents(file="a.py", line=4)
    log = write_log_finish_open_incidents(tmp_path / "incidents.jsonl",
                    [entry_finish_open_incidents(file="a.py", line=3), keep, entry_finish_open_incidents(file="a.py", line=3, resolution="fixed")])
    assert finish.open_incidents(log) == [keep]

def test_partial_resolution_counts_as_open(tmp_path):
    log = write_log_finish_open_incidents(tmp_path / "incidents.jsonl", [entry_finish_open_incidents(resolution="partial")])
    assert len(finish.open_incidents(log)) == 1

def test_entries_before_newest_resolution_are_closed(tmp_path):
    log = write_log_finish_open_incidents(tmp_path / "incidents.jsonl",
                    [entry_finish_open_incidents(context="old"), entry_finish_open_incidents(resolution="fixed"), entry_finish_open_incidents(context="new")])
    assert [e["context"] for e in finish.open_incidents(log)] == ["new"]

def test_newest_resolved_location_has_none(tmp_path):
    log = write_log_finish_open_incidents(tmp_path / "incidents.jsonl", [entry_finish_open_incidents(), entry_finish_open_incidents(resolution="fixed")])
    assert finish.open_incidents(log) == []

def test_finish_matches_open_entries(tmp_path):
    log = write_log_finish_open_incidents(tmp_path / "incidents.jsonl", [
        entry_finish_open_incidents(file="a.py", resolution="partial"),
        entry_finish_open_incidents(file="b.py"),
        entry_finish_open_incidents(file="b.py", resolution="wontfix"),
        entry_finish_open_incidents(file="c.py", kind="verified"),
        entry_finish_open_incidents(file="d.py", context="x"),
        entry_finish_open_incidents(file="d.py", resolution="accepted"),
        entry_finish_open_incidents(file="d.py", context="y"),
    ])
    assert [(e["file"], e["context"]) for e in finish.open_incidents(log)] == [("a.py", "boom"), ("d.py", "y")]

def test_open_kept_without_summary(tmp_path):
    e = entry_finish_open_incidents()
    log = write_log_finish_open_incidents(tmp_path / "incidents.jsonl", [e, entry_finish_open_incidents(kind="verified"), entry_finish_open_incidents(file="c.py", resolution="fixed")],
                    raw=["not json", '"a string"', json.dumps({"no": "file"})])
    assert finish.open_incidents(log) == [e]
    assert finish.open_incidents(log, None) == [e]
    assert finish.open_incidents(tmp_path / "missing.jsonl") == []

def test_stale_test_failure_kept_without_summary(tmp_path):
    log = write_log_finish_open_incidents(tmp_path / "incidents.jsonl", [STALE])
    assert finish.open_incidents(log) == [STALE]

def test_summary_header_matches_filtered_count(tmp_path):
    sl = tmp_path / ".superlite"
    write_log_finish_open_incidents(sl / "incidents.jsonl", [entry_finish_open_incidents(), STALE, dict(STALE, line=2)])
    (sl / "progress.md").write_text("# Progress ledger\n", encoding="utf-8")
    (sl / "test-summary.json").write_text(json.dumps(GREEN), encoding="utf-8")
    cp = run_plan_tools("finish", "--ledger", sl / "progress.md", "--log", sl / "incidents.jsonl", cwd=tmp_path)
    assert "open incidents: 1 (1 distinct)" in cp.out
    assert "- b.py:2 [exception] boom" in cp.out
    assert "tests/test_a.py" not in cp.out

def test_summary_header_without_test_summary(tmp_path):
    sl = tmp_path / ".superlite"
    write_log_finish_open_incidents(sl / "incidents.jsonl", [entry_finish_open_incidents(), STALE])
    (sl / "progress.md").write_text("# Progress ledger\n", encoding="utf-8")
    cp = run_plan_tools("finish", "--ledger", sl / "progress.md", "--log", sl / "incidents.jsonl", cwd=tmp_path)
    assert "open incidents: 2 (2 distinct)" in cp.out

def test_summary_follows_latest_pointer(tmp_path):
    sl = tmp_path / ".superlite"
    write_log_finish_open_incidents(sl / "incidents.jsonl", [entry_finish_open_incidents(), STALE])
    (sl / "progress.md").write_text("# Progress ledger\n", encoding="utf-8")
    (sl / "test-summary.json").write_text(json.dumps(RED), encoding="utf-8")  # the old fast run: still red
    full = sl / "test-summary-20260101T000000-1-abc.json"
    full.write_text(json.dumps(GREEN), encoding="utf-8")  # the newest full run: green
    (sl / "test-summary.latest").write_text(json.dumps({"summary": str(full), "mode": "full"}), encoding="utf-8")
    text = finish.summary(sl / "progress.md", sl / "incidents.jsonl")
    assert "open incidents: 1 (1 distinct)" in text
    assert finish.load_test_summary(sl) == GREEN

def test_report_open_incidents_filtered(tmp_path):
    plan = mech_plan(tmp_path, 2)
    setup_run(tmp_path)
    sl = tmp_path / ".superlite"
    write_log_finish_open_incidents(sl / "incidents.jsonl", [entry_finish_open_incidents(), STALE, entry_finish_open_incidents(file="a.py", line=3),
                                       entry_finish_open_incidents(file="a.py", line=3, resolution="fixed")])
    (sl / "test-summary.json").write_text(json.dumps(GREEN), encoding="utf-8")
    assert report.collect(plan, sl)["quality"]["open_incidents"] == 1
    (sl / "test-summary.json").write_text(json.dumps(RED), encoding="utf-8")
    assert report.collect(plan, sl)["quality"]["open_incidents"] == 2  # the red test is open again

def test_stale_dropped_before_superseded_like_the_packet(tmp_path):
    """The packet drops stale test failures first, then counts open entries: a resolved test-failure entry that a
    green run makes stale no longer closes the older open entry at its location; a red run keeps it and closes it."""
    older = entry_finish_open_incidents(file="tests/test_a.py", line=1)
    fixed = dict(STALE, resolution="fixed")  # the failure's own context, so a green run covers it and drops it
    log = write_log_finish_open_incidents(tmp_path / "incidents.jsonl", [older, fixed])
    assert finish.open_incidents(log, GREEN) == [older]  # stale filter first: `fixed` is gone, `older` stays open
    assert finish.open_incidents(log, RED) == []  # `fixed` stays and closes `older`

def test_pt_review_import_failure_falls_back(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "superlite.orchestrator.ledger", None)  # `import _orchestrator_ledger` now raises ImportError (the readers moved there from pt_review, W3-A)
    sl = tmp_path / ".superlite"
    log = write_log_finish_open_incidents(sl / "incidents.jsonl", [entry_finish_open_incidents(), STALE])
    (sl / "test-summary.json").write_text(json.dumps(GREEN), encoding="utf-8")
    assert finish.load_test_summary(sl) is None
    assert finish.open_incidents(log, GREEN) == [entry_finish_open_incidents(), STALE]  # the plain filter: nothing dropped

def test_malformed_test_summary_keeps_incidents(tmp_path):
    sl = tmp_path / ".superlite"
    write_log_finish_open_incidents(sl / "incidents.jsonl", [entry_finish_open_incidents(), STALE])
    (sl / "progress.md").write_text("# Progress ledger\n", encoding="utf-8")
    (sl / "test-summary.json").write_text("{not json", encoding="utf-8")
    cp = run_plan_tools("finish", "--ledger", sl / "progress.md", "--log", sl / "incidents.jsonl", cwd=tmp_path)
    assert "open incidents: 2 (2 distinct)" in cp.out
    log = sl / "incidents.jsonl"
    for bad in ({"files": {"tests/test_a.py": [2, 1]}, "failures": 5}, {"files": ["x"]}, ["not", "a", "dict"]):
        assert finish.open_incidents(log, bad) == [entry_finish_open_incidents(), STALE]


# ---- test_finish_packet_bulk_416
# finish names a review packet older than the full run that changed its test results, and offers the bulk
# close `sl incident resolve --kind K --reason R` with the open kinds and agents (#416).
FAST_finish_packet_bulk_416 = {"passed": 3, "failed": 1, "skipped": 0, "seconds": 10.0, "mode": "fast", "started": 1000.0,
        "failures": ["tests/test_a.py::test_gone: assert 1 == 2"], "files": {"tests/test_a.py": [2, 1]}}

FULL_finish_packet_bulk_416 = {"passed": 10, "failed": 1, "skipped": 0, "seconds": 50.0, "mode": "full", "started": 2100.0,
        "failures": ["tests/test_b.py::test_new: boom"], "files": {"tests/test_a.py": [3, 0], "tests/test_b.py": [6, 1]}}

def clock(t):
    return time.strftime("%H:%M:%S", time.localtime(t))

def run_dir_finish_packet_bulk_416(root, packet_at=2000.0, full=FULL_finish_packet_bulk_416, fast=FAST_finish_packet_bulk_416):
    sl = root / ".superlite"
    sl.mkdir(parents=True)
    (sl / "progress.md").write_text("# Progress ledger\n", encoding="utf-8")
    (sl / "test-summary.json").write_text(json.dumps(fast), encoding="utf-8")
    os.utime(sl / "test-summary.json", (1010.0, 1010.0))
    if full is not None:
        p = sl / "test-summary-20261110T100000-1-aaaaaa.json"
        p.write_text(json.dumps(full), encoding="utf-8")
        os.utime(p, (2150.0, 2150.0))
    if packet_at is not None:
        (sl / "review-packet.md").write_text("# packet\n", encoding="utf-8")
        os.utime(sl / "review-packet.md", (packet_at, packet_at))
    return sl

def finish_out_finish_packet_bulk_416(root, sl):
    cp = run_plan_tools("finish", "--ledger", sl / "progress.md", "--log", sl / "incidents.jsonl", cwd=root)
    assert cp.returncode == 0, cp.both
    return cp.out

def test_packet_older_than_a_full_run_that_changed_the_results(tmp_path):
    sl = run_dir_finish_packet_bulk_416(tmp_path)
    lines = finish.packet_lines(sl)
    assert lines == [f"review packet: older than the last full run (packet {clock(2000.0)}, full run done {clock(2150.0)}: "
                     "10 passed, 1 failed); rebuild it with `sl plan_tools packet` before trusting its test findings",
                     "- green since the packet: tests/test_a.py::test_gone",
                     "- red since the packet: tests/test_b.py::test_new"]
    out = finish_out_finish_packet_bulk_416(tmp_path, sl)
    assert "\n".join(lines) in out

def test_no_line_when_the_packet_is_newer_than_every_full_run(tmp_path):
    assert finish.packet_lines(run_dir_finish_packet_bulk_416(tmp_path, packet_at=3000.0)) == []

def test_no_line_when_the_full_run_kept_the_packet_results(tmp_path):
    same = dict(FULL_finish_packet_bulk_416, failures=list(FAST_finish_packet_bulk_416["failures"]))
    sl = run_dir_finish_packet_bulk_416(tmp_path, full=same)
    assert finish.packet_lines(sl) == []
    assert "review packet:" not in finish_out_finish_packet_bulk_416(tmp_path, sl)

def test_no_line_without_a_packet_or_a_full_run(tmp_path):
    assert finish.packet_lines(run_dir_finish_packet_bulk_416(tmp_path / "a", packet_at=None)) == []
    assert finish.packet_lines(run_dir_finish_packet_bulk_416(tmp_path / "b", full=None)) == []
    assert finish.packet_lines(tmp_path / "missing") == []

def test_a_recorded_or_timeless_full_run_is_ignored(tmp_path):
    assert finish.packet_lines(run_dir_finish_packet_bulk_416(tmp_path / "a", full=dict(FULL_finish_packet_bulk_416, recorded=True))) == []
    timeless = {k: v for k, v in FULL_finish_packet_bulk_416.items() if k != "started"}
    assert finish.packet_lines(run_dir_finish_packet_bulk_416(tmp_path / "b", full=timeless)) == []

def test_more_than_five_changes_are_cut(tmp_path):
    fast = dict(FAST_finish_packet_bulk_416, failures=[f"tests/test_a.py::test_{i}: x" for i in range(7)])
    lines = finish.packet_lines(run_dir_finish_packet_bulk_416(tmp_path, fast=fast, full=dict(FULL_finish_packet_bulk_416, failures=[], failed=0)))
    assert len(lines) == 7 and lines[-1] == "- (+2 more)"
    assert lines[1] == "- green since the packet: tests/test_a.py::test_0"

def test_finish_offers_the_bulk_close_with_the_open_kinds_and_agents(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "progress.md").write_text("# Progress ledger\n", encoding="utf-8")
    rows = [{"file": "src/x.py", "line": 5, "kind": "exception", "agent": "probe_run", "context": "probe crash", "resolution": "open"},
            {"file": "src/y.py", "line": 6, "kind": "perf", "agent": "probe_run", "context": "probe hang", "resolution": "open"},
            {"file": "src/y.py", "line": 6, "kind": "perf", "agent": "probe_run", "context": "probe hang", "resolution": "open"},
            {"file": "src/z.py", "line": 7, "kind": "exception", "context": "boom"}]
    (sl / "incidents.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    out = finish_out_finish_packet_bulk_416(tmp_path, sl)
    close_one = "- close one: sl incident resolve --file F --line N --ruling \"TEXT\" (file and line as listed)"
    bulk = ("- close all of one kind or tool: sl incident resolve --kind K --reason \"TEXT\" "
            "(open by kind: exception=2, perf=1; by agent: probe_run=2)")
    assert f"{close_one}\n{bulk}" in out
    assert finish.bulk_close_line([]) is None
    assert finish.bulk_close_line([rows[3]]) == ("- close all of one kind or tool: sl incident resolve --kind K "
                                                 "--reason \"TEXT\" (open by kind: exception=1)")

def test_no_bulk_line_without_open_incidents(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "progress.md").write_text("# Progress ledger\n", encoding="utf-8")
    assert "--kind K" not in finish_out_finish_packet_bulk_416(tmp_path, sl)


# ---- test_finish_plan_folder_668
# #668: finish resolves a run folder, counts an inline run's branch commits and rulings, and takes a green CI run as the full run.
def git_finish_plan_folder_668(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout.strip()

def commit_finish_plan_folder_668(cwd, name, msg):
    p = Path(cwd) / name
    p.write_text(msg + "\n", encoding="utf-8")
    git_finish_plan_folder_668(cwd, "add", "-A")
    git_finish_plan_folder_668(cwd, "commit", "-q", "-m", msg)

def repo_finish_plan_folder_668(tmp_path, branch="main"):
    top = tmp_path.resolve() / "repo"
    top.mkdir()
    git_finish_plan_folder_668(top, "init", "-q", "-b", "main")
    git_finish_plan_folder_668(top, "config", "user.name", "t")
    git_finish_plan_folder_668(top, "config", "user.email", "t@t")
    commit_finish_plan_folder_668(top, "a.txt", "init")
    if branch != "main":
        git_finish_plan_folder_668(top, "checkout", "-q", "-b", branch)
    sd = top / ".superlite"
    sd.mkdir()
    (sd / "prime.md").write_text("prime\n", encoding="utf-8")
    (sd / "progress.md").write_text("", encoding="utf-8")
    (top / ".git" / "info" / "exclude").write_text(".superlite/\n", encoding="utf-8")
    return top, sd

@pytest.fixture
def quiet_finish_plan_folder_668(monkeypatch):
    monkeypatch.setattr(finish, "drop_trees", lambda sd: None)
    monkeypatch.setattr(finish, "log_auto", lambda *a, **k: 0)

def run_finish(capsys, monkeypatch, top, *args):
    monkeypatch.chdir(top)
    assert finish.main(list(args)) == 0
    return capsys.readouterr().out

def fake_gh(tmp_path, monkeypatch, runs, rc=0):
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    (tmp_path / "gh.json").write_text(json.dumps(runs), encoding="utf-8")
    gh = bindir / "gh"
    gh.write_text(f"#!/bin/sh\ntouch '{tmp_path}/gh-ran'\ncat '{tmp_path}/gh.json'\nexit {rc}\n", encoding="utf-8")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    return tmp_path / "gh-ran"

def gh_run(i, conclusion="success", status="completed"):
    return {"databaseId": i, "workflowName": "ci", "name": "ci", "status": status, "conclusion": conclusion,
            "url": f"https://example.invalid/r/{i}"}

def pushed_repo(tmp_path):
    top, sd = repo_finish_plan_folder_668(tmp_path)
    remote = tmp_path / "remote.git"
    git_finish_plan_folder_668(tmp_path, "init", "-q", "--bare", str(remote))
    git_finish_plan_folder_668(top, "remote", "add", "origin", str(remote))
    git_finish_plan_folder_668(top, "push", "-q", "-u", "origin", "main")
    return top, sd

@pytest.mark.usefixtures("quiet_finish_plan_folder_668")
def test_folder_plan_reaches_history(tmp_path, monkeypatch, capsys):
    top, sd = repo_finish_plan_folder_668(tmp_path)
    plan = top / "docs" / "plans" / "p.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# p\n", encoding="utf-8")
    (sd / "stable.json").write_text(json.dumps({"plan": "docs/plans/p.md"}), encoding="utf-8")
    (sd / "metrics.jsonl").write_text("", encoding="utf-8")
    seen = []
    monkeypatch.setattr(history, "record_run", lambda p, d, *a: seen.append(p) or [])
    out = run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    assert len(seen) == 1 and Path(seen[0]).resolve() == plan.resolve()
    assert "plan not found" not in out and "history: 0 rows appended" in out

@pytest.mark.usefixtures("quiet_finish_plan_folder_668")
def test_inline_run_counts_branch_commits(tmp_path, monkeypatch, capsys):
    top, sd = repo_finish_plan_folder_668(tmp_path, "feat")
    base = git_finish_plan_folder_668(top, "rev-parse", "main")
    commit_finish_plan_folder_668(top, "b.txt", "fix a")
    commit_finish_plan_folder_668(top, "c.txt", "fix b")
    shas = git_finish_plan_folder_668(top, "log", "--reverse", "--format=%H", "main..HEAD").split()
    (sd / "spec.md").write_text("# spec\nRuling: one\n- Ruling: two\n", encoding="utf-8")
    out = run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    assert f"commits: 2 (branch commits since {base[:10]}, inline run)" in out
    lines = out.splitlines()
    assert lines.index(f"- {shas[-2][:10]} fix a") < lines.index(f"- {shas[-1][:10]} fix b")
    assert "rulings: 2" in out and "- one" in out and "- two" in out
    assert "history: no plan document (inline run); nothing recorded" in out

@pytest.mark.usefixtures("quiet_finish_plan_folder_668")
def test_inline_commits_and_rulings_helpers(tmp_path):
    top, sd = repo_finish_plan_folder_668(tmp_path, "feat")
    base = git_finish_plan_folder_668(top, "rev-parse", "main")
    commit_finish_plan_folder_668(top, "b.txt", "fix a")
    got = finish.inline_commits(sd)
    assert got[0] == base and [s for _, s in got[1]][-1] == "fix a"
    (sd / "spec.md").write_text("Ruling: x\n- Ruling: y\n", encoding="utf-8")
    assert finish.spec_rulings(sd) == ["x", "y"]
    assert finish.spec_rulings(tmp_path / "none") == []

@pytest.mark.usefixtures("quiet_finish_plan_folder_668")
def test_ledger_commits_win(tmp_path, monkeypatch, capsys):
    top, sd = repo_finish_plan_folder_668(tmp_path, "feat")
    commit_finish_plan_folder_668(top, "b.txt", "fix a")
    (sd / "progress.md").write_text("- commit T1 abcdef1234 x\n", encoding="utf-8")
    out = run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    assert "commits: 1" in out and "branch commits since" not in out

@pytest.mark.usefixtures("quiet_finish_plan_folder_668")
def test_ci_green_is_full_run(tmp_path, monkeypatch, capsys):
    top, sd = pushed_repo(tmp_path)
    fake_gh(tmp_path, monkeypatch, [gh_run(7), gh_run(8)])
    sha = git_finish_plan_folder_668(top, "rev-parse", "HEAD")
    out = run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    head = f"tests (full, CI): ci run 7 and 1 more green on HEAD {sha[:10]} (https://example.invalid/r/7)"
    assert head in out
    (sd / "progress.md").write_text("- tests fast passed=3 failed=0 skipped=0 seconds=1.0\n", encoding="utf-8")
    lines = run_finish(capsys, monkeypatch, top, "--plan", str(sd)).splitlines()
    i = lines.index(head)
    assert lines[i + 1] == "- local fast run (not the run's result): 3 passed, 0 failed, 0 skipped in 1.0s"

@pytest.mark.usefixtures("quiet_finish_plan_folder_668")
def test_ci_single_run_text(tmp_path, monkeypatch, capsys):
    top, sd = pushed_repo(tmp_path)
    fake_gh(tmp_path, monkeypatch, [gh_run(7)])
    sha = git_finish_plan_folder_668(top, "rev-parse", "HEAD")
    r = finish.ci_full_run(top, sha)
    assert r == {"name": "ci", "id": 7, "url": "https://example.invalid/r/7", "more": 0}

@pytest.mark.usefixtures("quiet_finish_plan_folder_668")
def test_ci_not_green_or_not_asked(tmp_path, monkeypatch, capsys):
    top, sd = pushed_repo(tmp_path)
    marker = fake_gh(tmp_path, monkeypatch, [gh_run(7, "failure")])
    assert "(full, CI)" not in run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    assert marker.exists()
    marker.unlink()
    fake_gh(tmp_path, monkeypatch, [gh_run(7)])
    (top / "a.txt").write_text("dirty\n", encoding="utf-8")  # a tracked change
    assert "(full, CI)" not in run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    assert not marker.exists()
    git_finish_plan_folder_668(top, "checkout", "--", "a.txt")
    commit_finish_plan_folder_668(top, "n.txt", "unpushed")
    assert "(full, CI)" not in run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    assert not marker.exists()
    git_finish_plan_folder_668(top, "push", "-q")
    (sd / "progress.md").write_text("- tests full passed=3 failed=0 skipped=0 seconds=1.0\n", encoding="utf-8")
    out = run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    assert "(full, CI)" not in out and "tests (full): 3 passed" in out
    assert not marker.exists()

@pytest.mark.usefixtures("quiet_finish_plan_folder_668")
def test_ci_gh_failing_prints_no_ci_line(tmp_path, monkeypatch, capsys):
    top, sd = pushed_repo(tmp_path)
    marker = fake_gh(tmp_path, monkeypatch, [gh_run(7)], rc=1)
    assert "(full, CI)" not in run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    assert marker.exists()

@pytest.mark.usefixtures("quiet_finish_plan_folder_668")
def test_history_cli_folder_without_plan_exits_2(tmp_path, capsys):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    assert history.main(["write", "--plan", str(sd)]) == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and err[0].startswith("error:")
    assert issubclass(plan_tools.PlanError, Exception)


# ---- test_finish_rulings_1580
# #1580: finish counts Ruling lines of notes.md and accepted or wontfix incident resolutions.
def res(resolution, context, agent="coordinator"):
    return {"file": "a.py", "line": 3, "context": context, "resolution": resolution, "agent": agent}

def out_for(tmp_path, ledger="", notes=None, entries=()):
    (tmp_path / "progress.md").write_text(ledger, encoding="utf-8")
    if notes is not None:
        (tmp_path / "notes.md").write_text(notes, encoding="utf-8")
    log = tmp_path / "incidents.jsonl"
    log.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return run_finish_rulings_1580("finish", "--ledger", tmp_path / "progress.md", "--log", log).stdout

def test_resolution_rulings_example(tmp_path):
    log = tmp_path / "i.jsonl"
    log.write_text(json.dumps(res("accepted", "accepted: flaky on CI, kept")) + "\n", encoding="utf-8")
    assert finish.resolution_rulings(log) == ["flaky on CI, kept (incident a.py:3, accepted)"]

def test_notes_and_accepted_resolutions_count(tmp_path):
    out = out_for(tmp_path, "Ruling: from progress\n",
                  "```\nRuling: fenced\n```\nRuling: [scope] x\n",
                  [res("accepted", "accepted: flaky on CI, kept"),
                   res("fixed", "fixed: done"),
                   res("accepted", "T1: change outside Owns", agent="commit_task")])
    assert "rulings: 3\n" in out
    assert "scope rulings: 1\n" in out
    assert "- flaky on CI, kept (incident a.py:3, accepted)" in out
    assert "fenced" not in out and "done" not in out

def test_duplicate_ruling_counts_once(tmp_path):
    out = out_for(tmp_path, "Ruling: same\n", "Ruling: same\n")
    assert "rulings: 1\n" in out

def test_zero_rulings_hint_names_the_command(tmp_path):
    out = out_for(tmp_path)
    assert ("rulings: 0\n- none recorded: finish reads Ruling: lines in progress.md, notes.md, the plan and spec.md, "
            'and incidents closed with sl incident resolve --file F --line N --resolution accepted --ruling "TEXT" '
            "(or wontfix)\n") in out


# ---- test_finish_scope_850
def finish_out_finish_scope_850(tmp_path, text):
    ledger = tmp_path / "progress.md"
    ledger.write_text(text, encoding="utf-8")
    return run_finish_rulings_1580("finish", "--ledger", ledger, "--log", tmp_path / "none.jsonl").stdout

def test_finish_prints_scope_section(tmp_path):
    out = finish_out_finish_scope_850(tmp_path, "Ruling: keep the CLI flag names\n"
                     "Ruling: [scope] drop CSV export - spec 4 conflicts - cost: one task\n"
                     "- **Ruling:** [SCOPE] rename parse() - clash - cost: re-run\n")
    assert "rulings: 3\n" in out
    assert ("scope rulings: 2\n- drop CSV export - spec 4 conflicts - cost: one task\n"
            "- rename parse() - clash - cost: re-run\n\n") in out
    assert "- [scope] drop CSV export - spec 4 conflicts - cost: one task" in out

def test_finish_no_scope_section(tmp_path):
    assert "scope rulings" not in finish_out_finish_scope_850(tmp_path, "Ruling: keep the CLI flag names\n")

def test_scope_rulings_examples():
    assert finish.scope_rulings(["keep the flags", "[scope] drop CSV export - spec 4 - one task",
                                 "[SCOPE]  rename parse()"]) == ["drop CSV export - spec 4 - one task", "rename parse()"]
    assert finish.scope_rulings(["keep [scope] as a word", "[scope]", "[scope]   "]) == []

def test_scope_section_after_rulings_block(tmp_path):
    lines = finish_out_finish_scope_850(tmp_path, "Ruling: a\nRuling: [scope] b\nhold T1: wait\n").splitlines()
    i = lines.index("scope rulings: 1")
    start = lines.index("rulings: 2")
    last = max(k for k, l in enumerate(lines[start:], start) if l.startswith("- ") and k < i)
    assert last < i
    for k, l in enumerate(lines):
        if l.startswith("held:") or l.startswith("tests"):
            assert k > i


# ---- test_finish_stamp_docs_only_1588
# #1588: the stamp line names a docs-only archive commit and its parent's green stamp.
def git_finish_stamp_docs_only_1588(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()

@pytest.fixture
def repo_finish_stamp_docs_only_1588(tmp_path, monkeypatch):
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)
    top = tmp_path / "top"
    top.mkdir()
    git_finish_stamp_docs_only_1588(top, "init", "-q")
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false")):
        git_finish_stamp_docs_only_1588(top, "config", key, value)
    return top

def commit_finish_stamp_docs_only_1588(top, *names):
    for name in names:
        p = top / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(name + "\n", encoding="utf-8")
    git_finish_stamp_docs_only_1588(top, "add", "-A")
    git_finish_stamp_docs_only_1588(top, "commit", "-q", "-m", "c")
    return git_finish_stamp_docs_only_1588(top, "rev-parse", "HEAD")

def old(root, sha):
    return (f"stamp: the archive commit {sha[:10]} is newer than every full run; maxapp ship needs a stamp for HEAD's "
            f"exact tree: run maxapp test in {root} now and commit nothing after it (#1175)")

def docs(root, sha, parent):
    return (f"stamp: the archive commit {sha[:10]} changed only docs (*.md or docs/; ci_docs_only is on): maxapp ship "
            f"may take the maxapp test stamp of its parent {parent[:10]} for HEAD and checks that stamp itself; run "
            f"maxapp test in {root} only when maxapp ship reports a missing stamp, and commit nothing after it (#1175, #1588)")

@pytest.fixture
def tool(monkeypatch):
    from superlite.core import ship_tool
    monkeypatch.setattr(ship_tool, "name", lambda: "maxapp")

@pytest.mark.usefixtures("tool")
def test_docs_only_archive_names_parent_stamp(repo_finish_stamp_docs_only_1588):
    (repo_finish_stamp_docs_only_1588 / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    a = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "Sources/a.swift")
    b = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "docs/plans/p.md", "docs/plans/p.build-report.json")
    assert finish.stamp_line(repo_finish_stamp_docs_only_1588, b) == docs(repo_finish_stamp_docs_only_1588, b, a)

@pytest.mark.usefixtures("tool")
def test_markdown_outside_docs_counts(repo_finish_stamp_docs_only_1588):
    (repo_finish_stamp_docs_only_1588 / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    a = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "Sources/a.swift")
    b = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "plans/p.md")
    assert finish.stamp_line(repo_finish_stamp_docs_only_1588, b) == docs(repo_finish_stamp_docs_only_1588, b, a)

@pytest.mark.usefixtures("tool")
def test_json_outside_docs_keeps_old_line(repo_finish_stamp_docs_only_1588):
    (repo_finish_stamp_docs_only_1588 / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "Sources/a.swift")
    b = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "plans/p.md", "plans/p.build-report.json")
    assert finish.stamp_line(repo_finish_stamp_docs_only_1588, b) == old(repo_finish_stamp_docs_only_1588, b)

@pytest.mark.usefixtures("tool")
def test_ci_docs_only_no_keeps_old_line(repo_finish_stamp_docs_only_1588):
    (repo_finish_stamp_docs_only_1588 / ".maxapp").write_text("test_paths=Sources\nci_docs_only=no\n", encoding="utf-8")
    commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "Sources/a.swift")
    b = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "docs/p.md")
    assert finish.stamp_line(repo_finish_stamp_docs_only_1588, b) == old(repo_finish_stamp_docs_only_1588, b)

@pytest.mark.usefixtures("tool")
def test_quoted_no_keeps_rule_on(repo_finish_stamp_docs_only_1588):
    (repo_finish_stamp_docs_only_1588 / ".maxapp").write_text('test_paths=Sources\nci_docs_only="no"\n', encoding="utf-8")
    a = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "Sources/a.swift")
    b = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "docs/p.md")
    assert finish.stamp_line(repo_finish_stamp_docs_only_1588, b) == docs(repo_finish_stamp_docs_only_1588, b, a)

@pytest.mark.usefixtures("tool")
@pytest.mark.parametrize("first,second,expect_docs", [("no", "yes", False), ("yes", "no", True)])
def test_first_key_wins(repo_finish_stamp_docs_only_1588, first, second, expect_docs):
    (repo_finish_stamp_docs_only_1588 / ".maxapp").write_text(f"test_paths=Sources\nci_docs_only={first}\nci_docs_only={second}\n", encoding="utf-8")
    a = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "Sources/a.swift")
    b = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "docs/p.md")
    assert finish.stamp_line(repo_finish_stamp_docs_only_1588, b) == (docs(repo_finish_stamp_docs_only_1588, b, a) if expect_docs else old(repo_finish_stamp_docs_only_1588, b))

@pytest.mark.usefixtures("tool")
def test_toplevel_marker_governs_nested_root(repo_finish_stamp_docs_only_1588):
    app = repo_finish_stamp_docs_only_1588 / "app"
    app.mkdir()
    (repo_finish_stamp_docs_only_1588 / ".maxapp").write_text("ci_docs_only=no\n", encoding="utf-8")
    (app / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "app/Sources/a.swift")
    b = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "app/docs/x.md")
    assert finish.stamp_line(app, b) == old(app, b)
    (repo_finish_stamp_docs_only_1588 / ".maxapp").write_text("x=1\n", encoding="utf-8")
    (app / ".maxapp").write_text("test_paths=Sources\nci_docs_only=no\n", encoding="utf-8")
    a = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "app/Sources/b.swift")
    c = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "app/docs/y.md")
    assert finish.stamp_line(app, c) == docs(app, c, a)

@pytest.mark.usefixtures("tool")
def test_non_utf8_markdown_name(repo_finish_stamp_docs_only_1588):
    (repo_finish_stamp_docs_only_1588 / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    a = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "Sources/a.swift")
    blob = subprocess.run(["git", "-C", str(repo_finish_stamp_docs_only_1588), "hash-object", "-w", "--stdin"],
                          input=b"x\n", capture_output=True, check=True).stdout.strip()
    subprocess.run(["git", "-C", str(repo_finish_stamp_docs_only_1588), "update-index", "-z", "--index-info"],
                   input=b"100644 " + blob + b"\tbad\xff.md\0", capture_output=True, check=True)
    git_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "commit", "-q", "-m", "c")
    b = git_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "rev-parse", "HEAD")
    assert finish.stamp_line(repo_finish_stamp_docs_only_1588, b) == docs(repo_finish_stamp_docs_only_1588, b, a)

@pytest.mark.usefixtures("tool")
def test_empty_commit_keeps_old_line(repo_finish_stamp_docs_only_1588):
    (repo_finish_stamp_docs_only_1588 / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "Sources/a.swift")
    git_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "commit", "-q", "--allow-empty", "-m", "e")
    b = git_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "rev-parse", "HEAD")
    assert finish.stamp_line(repo_finish_stamp_docs_only_1588, b) == old(repo_finish_stamp_docs_only_1588, b)

@pytest.mark.usefixtures("tool")
def test_unknown_sha_keeps_old_line(repo_finish_stamp_docs_only_1588):
    (repo_finish_stamp_docs_only_1588 / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "Sources/a.swift")
    assert finish.stamp_line(repo_finish_stamp_docs_only_1588, "abc1234") == old(repo_finish_stamp_docs_only_1588, "abc1234")

@pytest.mark.usefixtures("tool")
def test_nested_root_uses_toplevel_names(repo_finish_stamp_docs_only_1588):
    app = repo_finish_stamp_docs_only_1588 / "app"
    commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "app/Sources/a.swift")
    (app / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    git_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "add", "-A")
    git_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "commit", "-q", "-m", "m")
    a = git_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "rev-parse", "HEAD")
    b = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "app/docs/x.md")
    assert finish.stamp_line(app, b) == docs(app, b, a)
    c = commit_finish_stamp_docs_only_1588(repo_finish_stamp_docs_only_1588, "app/docs/x.json")
    assert finish.stamp_line(app, c) == old(app, c)


# ---- test_finish_stamp_none_1246
# #1246: every finish prints exactly one `stamp:` line: the run to make, or `stamp: none (<why>)`.
N1 = "stamp: none (no ship gate: {root}/.maxapp sets no test_paths and no smoke_plan with ui_paths)"

N2 = ("stamp: no archive commit; maxapp ship needs a stamp for HEAD's exact tree: run maxapp test in {root} unless they "
      "already ran green on it, and commit nothing after it (#1246)")

N3 = "stamp: none (no archive commit: this run's tasks are checkpoints; finish names the run after sl autocommit apply)"

S2_finish_stamp_none_1246 = "stamp: the archives are not committed; commit them, then run maxapp test in {root} and commit nothing after it (#1246)"

def n1(root):
    return N1.format(root=root.resolve())

def checkpoints(root):
    (root / ".superlite" / "checkpoints.json").write_text(json.dumps(
        {"run": "r1", "entries": [{"task": "T1", "title": "t", "files": ["a.py"]}]}), encoding="utf-8")
    (root / "a.py").write_text("a\n", encoding="utf-8")

def run_no_plan(root, capsys):
    (root / ".superlite" / "plan.md").unlink(missing_ok=True)
    sd = root / ".superlite"
    finish.main(["--ledger", str(sd / "progress.md"), "--log", str(sd / "incidents.jsonl")])
    got = capsys.readouterr()
    return got.out + got.err

@pytest.mark.usefixtures("quiet")
def test_every_finish_prints_one_stamp_line(repo_finish_archive_commit_1175, capsys):  # noqa: F811
    _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert line_finish_archive_commit_1175(out, "stamp:") == n1(repo_finish_archive_commit_1175)
    _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert line_finish_archive_commit_1175(out, "stamp:") == n1(repo_finish_archive_commit_1175)
    assert line_finish_archive_commit_1175(run_no_plan(repo_finish_archive_commit_1175, capsys), "stamp:") == n1(repo_finish_archive_commit_1175)

@pytest.mark.usefixtures("quiet")
def test_no_gate_wins(repo_finish_archive_commit_1175, capsys):  # noqa: F811
    _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert line_finish_archive_commit_1175(out, "stamp:") == n1(repo_finish_archive_commit_1175)
    _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert line_finish_archive_commit_1175(out, "stamp:") == n1(repo_finish_archive_commit_1175)
    (repo_finish_archive_commit_1175 / ".maxapp").write_text("smoke_plan=x\n", encoding="utf-8")
    (repo_finish_archive_commit_1175 / ".superlite" / "progress.md").write_text("- Ruling: y\n", encoding="utf-8")
    _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert line_finish_archive_commit_1175(out, "stamp:") == n1(repo_finish_archive_commit_1175)
    (repo_finish_archive_commit_1175 / ".maxapp").unlink()
    checkpoints(repo_finish_archive_commit_1175)
    _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert line_finish_archive_commit_1175(out, "stamp:") == n1(repo_finish_archive_commit_1175)
    (repo_finish_archive_commit_1175 / ".superlite" / "checkpoints.json").unlink()
    (repo_finish_archive_commit_1175 / ".superlite" / "progress.md").write_text("- Ruling: z\n", encoding="utf-8")
    hook(repo_finish_archive_commit_1175, "echo nope\nexit 1\n")
    _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert "not committed: nope" in out
    assert line_finish_archive_commit_1175(out, "stamp:") == n1(repo_finish_archive_commit_1175)

@pytest.mark.usefixtures("quiet")
def test_unchanged_with_gate_prints_n2(repo_finish_archive_commit_1175, capsys):  # noqa: F811
    (repo_finish_archive_commit_1175 / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert "(already committed: no change)" in out
    assert line_finish_archive_commit_1175(out, "stamp:") == N2.format(root=repo_finish_archive_commit_1175.resolve())

@pytest.mark.usefixtures("quiet")
def test_failed_commit_with_gate_prints_s2(repo_finish_archive_commit_1175, capsys):  # noqa: F811
    (repo_finish_archive_commit_1175 / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    hook(repo_finish_archive_commit_1175, "echo nope\nexit 1\n")
    _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert "not committed: nope" in out
    assert line_finish_archive_commit_1175(out, "stamp:") == S2_finish_stamp_none_1246.format(root=repo_finish_archive_commit_1175.resolve())

@pytest.mark.usefixtures("quiet")
def test_checkpoints_with_gate_print_n3(repo_finish_archive_commit_1175, capsys):  # noqa: F811
    (repo_finish_archive_commit_1175 / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    checkpoints(repo_finish_archive_commit_1175)
    _, out = run_finish_archive_commit_1175(repo_finish_archive_commit_1175, capsys)
    assert line_finish_archive_commit_1175(out, "stamp:") == N3
    lines = out.splitlines()
    assert lines[[i for i, ln in enumerate(lines) if ln.startswith("archived: ")][0] + 1] == N3

@pytest.mark.usefixtures("quiet")
def test_no_archive_prints_stamp_line(repo_finish_archive_commit_1175, capsys):  # noqa: F811
    out = run_no_plan(repo_finish_archive_commit_1175, capsys)
    assert line_finish_archive_commit_1175(out, "archived: ") is None
    lines = out.splitlines()
    i = lines.index(n1(repo_finish_archive_commit_1175))
    assert lines[i + 1] == ""
    (repo_finish_archive_commit_1175 / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    out = run_no_plan(repo_finish_archive_commit_1175, capsys)
    assert line_finish_archive_commit_1175(out, "archived: ") is None
    assert line_finish_archive_commit_1175(out, "stamp:") == N2.format(root=repo_finish_archive_commit_1175.resolve())

@pytest.mark.usefixtures("quiet")
def test_summary_without_archive_prints_no_stamp(repo_finish_archive_commit_1175):  # noqa: F811
    sd = repo_finish_archive_commit_1175 / ".superlite"
    out = finish.summary(str(sd / "progress.md"), str(sd / "incidents.jsonl"), plan=str(sd / "plan.md"), archive=False)
    assert "stamp:" not in out

@pytest.mark.usefixtures("quiet")
def test_stamp_line_texts(repo_finish_archive_commit_1175):  # noqa: F811
    assert finish.stamp_line(repo_finish_archive_commit_1175, "", "none") == N1.format(root=repo_finish_archive_commit_1175)
    (repo_finish_archive_commit_1175 / ".maxapp").write_text("test_paths=Sources\n", encoding="utf-8")
    assert finish.stamp_line(repo_finish_archive_commit_1175, "", "unchanged") == N2.format(root=repo_finish_archive_commit_1175)

@pytest.mark.usefixtures("quiet")
def test_tools_finish_row_names_stamp_none():
    text = (Path(__file__).resolve().parents[2] / "docs" / "tools.md").read_text(encoding="utf-8")
    row = next(ln for ln in text.splitlines() if ln.startswith("| `finish` |"))
    assert "stamp: none (<why>)" in row and "#1246" in row


# ---- test_finish_stop_rule
# finish.read_stops appends a rule-block row's rule and cwd to the target (#233).
def write_finish_stop_rule(tmp_path, *rows):
    p = tmp_path / "incidents.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return p

FULL_finish_stop_rule = {"kind": "rule-block", "agent": "coordinator", "tool": "Bash", "target": "rm src/a.py", "rule": "code", "cwd": "/p/src"}

def test_read_stops_appends_rule_and_cwd(tmp_path):
    assert finish.read_stops(write_finish_stop_rule(tmp_path, FULL_finish_stop_rule)) == [("rule-block", "Bash", "rm src/a.py (rule code, cwd /p/src)")]

def test_read_stops_rule_only(tmp_path):
    row = {"kind": "rule-block", "tool": "Agent", "target": "superlite:implementer (fleet on)", "rule": "fleet"}
    assert finish.read_stops(write_finish_stop_rule(tmp_path, row)) == [("rule-block", "Agent", "superlite:implementer (fleet on) (rule fleet)")]

def test_read_stops_cwd_only(tmp_path):
    row = {"kind": "rule-block", "tool": "Bash", "target": "x", "cwd": "/p"}
    assert finish.read_stops(write_finish_stop_rule(tmp_path, row)) == [("rule-block", "Bash", "x (cwd /p)")]

def test_read_stops_without_rule_keeps_target(tmp_path):
    a = {"kind": "rule-block", "tool": "Bash", "target": "x"}
    b = dict(a, rule="", cwd="")
    assert finish.read_stops(write_finish_stop_rule(tmp_path, a, b)) == [("rule-block", "Bash", "x")] * 2

def test_cwd_whitespace_is_flattened(tmp_path):
    row = dict(FULL_finish_stop_rule, rule="", cwd="/a\nb")
    assert finish.read_stops(write_finish_stop_rule(tmp_path, row))[0][2] == "rm src/a.py (cwd /a b)"
    row = dict(FULL_finish_stop_rule, cwd="/a\nb")
    assert finish.read_stops(write_finish_stop_rule(tmp_path, row))[0][2].endswith("(rule code, cwd /a b)")

def test_log_auto_entry_names_the_rule(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    assert finish.log_auto(finish.read_stops(write_finish_stop_rule(tmp_path, FULL_finish_stop_rule))) == 1
    rows = [json.loads(x) for x in (home / "feedback.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    assert "rule-block: rm src/a.py (rule code, cwd /p/src)" in rows[0]["text"]


# ---- test_finish_subjects_911
# finish's checkpoint note lists the subjects `autocommit apply` will write (#911).
HEAD = "subjects (apply rebuilds them from the plan: edit its **Ticket:** fields or subject template before apply to change them):"

def note(tmp_path, monkeypatch, entries, plan_path=None):
    p = ledger(tmp_path)
    st = {"run": "r1", "entries": entries}
    if plan_path:
        st["plan"] = str(plan_path)
    (p.parent / "checkpoints.json").write_text(json.dumps(st), encoding="utf-8")
    monkeypatch.setattr(autocommit, "is_on", lambda *a, **k: False)
    return finish.checkpoint_note(p)

def entry_finish_subjects_911(tid, title, plan=None, sha="s"):
    e = {"task": tid, "title": f"{tid}: {title}", "files": [f"{tid}.py"], "sha": sha}
    if plan:
        e["plan"] = str(plan)
    return e

def test_note_lists_subjects(tmp_path, monkeypatch):
    plan = tmp_path / "plan.md"
    plan.write_text("# P\n\n## Tasks\n\n### T1 parser\n**Ticket:** PIX-3\n\n### T2 cli\n", encoding="utf-8")
    lines = note(tmp_path, monkeypatch, [entry_finish_subjects_911("T1", "parser", plan, "a"), entry_finish_subjects_911("T1", "parser", plan, "b"), entry_finish_subjects_911("T2", "cli", plan, "c")], plan)
    i = next(n for n, x in enumerate(lines) if x.startswith("to commit:"))
    assert "(one commit per task, subjects below; add" in lines[i]
    assert lines[i + 1] == HEAD
    assert lines[i + 2:i + 4] == ["- PIX-3 T1: parser", "- T2: cli"]
    assert lines.count("- PIX-3 T1: parser") == 1

def test_note_cuts_at_five(tmp_path, monkeypatch):
    plan = tmp_path / "plan.md"
    plan.write_text("# P\n\n## Tasks\n\n" + "".join(f"### T{n} t{n}\n\n" for n in range(1, 8)), encoding="utf-8")
    lines = note(tmp_path, monkeypatch, [entry_finish_subjects_911(f"T{n}", f"t{n}", plan) for n in range(1, 8)], plan)
    assert sum(x.startswith("- T") for x in lines) == 5
    assert "- ... +2 more" in lines

def test_note_without_plan_uses_stored(tmp_path, monkeypatch):
    lines = note(tmp_path, monkeypatch, [{"task": "T1", "title": "T1 x", "files": ["a.py"], "sha": "s"}])
    assert "- T1 x" in lines


# ---- test_finish_unblocked_375
# finish.unblocked_report measures each task from the lint that offered it; summary hints at takeover (#375).
DAY = "2026-11-09"

YES = "unblocked: yes - every stable task was dispatched before the next patch; "

NOLINES = "max lag n/a (no `unblocked:` lines)"

def entry_finish_unblocked_375(when, pending, newly=None):
    t = when if "T" in when else f"{DAY}T{when}"
    return {"time": t, "stable": 1, "fix": 0, "stable_ids": pending, "newly_stable": pending if newly is None else newly,
            "dispatched": [], "pending": pending}

def report_finish_unblocked_375(tmp_path, lints, ledger_lines):
    lp, led = tmp_path / "lint-log.jsonl", tmp_path / "progress.md"
    lp.write_text("".join(json.dumps(e) + "\n" for e in lints), encoding="utf-8")
    led.write_text("".join(ln + "\n" for ln in ledger_lines), encoding="utf-8")
    return finish.unblocked_report(led, lp)

def test_lag_from_offering_lint(tmp_path):
    out = report_finish_unblocked_375(tmp_path, [entry_finish_unblocked_375("10:00:05", ["T1"], ["T1", "T2"]), entry_finish_unblocked_375("10:30:00", ["T2"], [])],
                 ["- unblocked: dispatched T1 at 10:00:12; waiting on fixes: none", "- commit T1 abc1234 one",
                  "- unblocked: dispatched T2 at 10:30:09; waiting on fixes: none"])
    assert out == YES + "max lag 9s"

def test_held_names_evidence(tmp_path):
    out = report_finish_unblocked_375(tmp_path, [entry_finish_unblocked_375("14:04:18", ["D1", "F1"]), entry_finish_unblocked_375("14:10:02", ["D1", "F1", "H1"])],
                 ["- unblocked: dispatched D1 F1 at 14:26:29; waiting on fixes: none",
                  "- unblocked: dispatched H1 at 14:26:30; waiting on fixes: none"])
    assert out == ("unblocked: NO - D1 F1 still waiting at the next lint (offered 14:04:18, next lint 14:10:02, "
                   "sent 14:26:29); max lag 1331s")

def test_held_never_logged(tmp_path):
    out = report_finish_unblocked_375(tmp_path, [entry_finish_unblocked_375("10:00:05", ["T4"]), entry_finish_unblocked_375("10:03:30", ["T4"])], [])
    assert out == ("unblocked: NO - T4 still waiting at the next lint (offered 10:00:05, next lint 10:03:30, "
                   "no unblocked: line names it); max lag n/a (no `unblocked:` lines)")

def test_logged_before_next_lint_satisfies(tmp_path):
    out = report_finish_unblocked_375(tmp_path, [entry_finish_unblocked_375("10:00:05", ["T1"]), entry_finish_unblocked_375("10:05:00", ["T1"])],
                 ["- unblocked: dispatched T1 at 10:00:40"])
    assert out == YES + "max lag 35s"

def test_commit_counts_as_dispatched(tmp_path):
    out = report_finish_unblocked_375(tmp_path, [entry_finish_unblocked_375("10:00:05", ["T1"])], ["- commit T1 abcdef1 x"])
    assert out == YES + NOLINES

def test_never_dispatched(tmp_path):
    out = report_finish_unblocked_375(tmp_path, [entry_finish_unblocked_375("10:00:05", ["T2"])], [])
    assert out == ("unblocked: NO - never dispatched: T2 (pending at the last lint 10:00:05; no unblocked: line or "
                   "commit names them); " + NOLINES)

def test_clock_forward_over_midnight(tmp_path):
    out = report_finish_unblocked_375(tmp_path, [entry_finish_unblocked_375("2026-11-08T23:50:00", ["T1"])], ["- unblocked: dispatched T1 at 00:05:00"])
    assert out.endswith("max lag 900s")
    out = report_finish_unblocked_375(tmp_path, [entry_finish_unblocked_375("14:04:18", ["T1"])], ["- unblocked: dispatched T1 at 13:59:00"])
    assert out.endswith("max lag 0s")

def test_more_than_three_groups(tmp_path):
    lints = [entry_finish_unblocked_375("10:00:00", ["A1"]), entry_finish_unblocked_375("10:01:00", ["A1", "B1"]), entry_finish_unblocked_375("10:02:00", ["B1", "C1"]),
             entry_finish_unblocked_375("10:03:00", ["C1", "D1"]), entry_finish_unblocked_375("10:04:00", ["D1"])]
    out = report_finish_unblocked_375(tmp_path, lints, [])
    assert out.startswith("unblocked: NO - A1 still waiting at the next lint (offered 10:00:00, next lint 10:01:00, "
                          "no unblocked: line names it), B1 (offered 10:01:00, next lint 10:02:00, ")
    assert "), +1 more; max lag n/a" in out

def test_takeover_hint(tmp_path, monkeypatch):
    mine, other = "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002"
    home, run = tmp_path / "home", tmp_path / "run" / ".superlite"
    (home / "sessions").mkdir(parents=True)
    run.mkdir(parents=True)
    (run / "session").write_text(other + "\n", encoding="utf-8")
    (home / "sessions" / other).write_text(str(run) + "\n", encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", mine)
    led = run / "progress.md"
    led.write_text("", encoding="utf-8")
    text = finish.summary(led, tmp_path / "incidents.jsonl", str(run / "lint-log.jsonl"))
    assert (f"this run belongs to session {other}: run `sl orchestrator takeover --plan {run.resolve()}` "
            "before `sl orchestrator end`") in text
    (run / "session").unlink()
    assert "belongs to session" not in finish.summary(led, tmp_path / "incidents.jsonl", str(run / "lint-log.jsonl"))


# ---- test_fix_brief_cue_438_461
# #438: the fix brief names the run_tests next: cue; #461: commit_task's docstring has no stray parenthesis.
SCRIPTS_fix_brief_cue_438_461 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

def test_fix_brief_names_the_next_cue():
    text = "\n".join(findings.shared_lines("/abs/sl"))
    assert "`next:`" in text and "`wait:`" in text

def test_commit_task_docstring_parentheses_balance():
    doc = ast.get_docstring(ast.parse((SCRIPTS_fix_brief_cue_438_461.parents[2] / "src" / "superlite" / "workflow" / "commit_task.py").read_text(encoding="utf-8")))
    assert doc.count("(") == doc.count(")")


# ---- test_foreground_verify_rule
# The implementer primes and agent files tell the agent to run the wait: line in the foreground.
AGENTS_foreground_verify_rule = Path(__file__).resolve().parents[2] / "agents"

FG = "- Run the verify command your task message names; start it with --background, then run its printed `wait:` line in the foreground (never as a background command) and end your turn only after that line reports."

AGENT_RULE = "then run the `wait:` line it prints (`<abs sl> run_tests --wait <path>`) in the foreground, never as a background command, and end your turn only after it reports; read only its summary."

OLD = "then the `wait:` line it prints (`"

PLAN_foreground_verify_rule = """# Plan
**Goal:** g

Global constraints:
- c

### T1 one · Complexity 2 · Est. context 26k
**Owns:** a.py, tests/test_a.py
**Components:** 1
**Model:** haiku
**Produces:** a.f() -> int
**Steps:** 1 failing tests
"""

def _plan(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text(PLAN_foreground_verify_rule, encoding="utf-8")
    return str(p)

def test_preambles_carry_foreground_rule():
    assert build_prime.FG == FG
    for pre in (build_prime.PREAMBLE, build_prime.PREAMBLE_SLIM, build_prime.PREAMBLE_MINI):
        assert FG in pre.split("\n")

def test_built_primes_carry_foreground_rule(tmp_path, monkeypatch):
    plan = _plan(tmp_path)
    monkeypatch.setattr(routing, "read_tiers", lambda _p: {"T1": "haiku"})
    outs = [build_prime.build_slim(plan), build_prime.build_mini(plan, "haiku"), build_prime.build(plan, None, [])]
    for out in outs:
        assert FG in out.decode("utf-8").split("\n")

def test_agents_run_wait_in_foreground():
    for name in ("implementer.md", "implementer-haiku.md", "implementer-opus.md"):
        text = (AGENTS_foreground_verify_rule / name).read_text(encoding="utf-8")
        assert AGENT_RULE in text
        assert OLD not in text


# ---- test_held_tasks
def ledger_held_tasks(tmp_path, text):
    p = tmp_path / "progress.md"
    p.write_text(text)
    return p

def test_hold_line_holds(tmp_path):
    assert next_tasks.held_tasks(ledger_held_tasks(tmp_path, "- Hold T5: ssh sign-in on the build host\n")) == {"T5": "ssh sign-in on the build host"}

def test_release_line_releases(tmp_path):
    assert next_tasks.held_tasks(ledger_held_tasks(tmp_path, "- Hold T5: ssh sign-in\n- Release T5\n")) == {}

def test_last_hold_wins(tmp_path):
    assert next_tasks.held_tasks(ledger_held_tasks(tmp_path, "- Hold T5: first\n- Hold T5: second\n")) == {"T5": "second"}

def test_missing_ledger_holds_nothing(tmp_path):
    assert next_tasks.held_tasks(tmp_path / "nope.md") == {}

def test_hold_line_forms(tmp_path):
    text = "* Hold T5a: x\nHold UI3: y\n+ Hold T6:   z  \n- Hold t7: no\n- Holding T8: no\n"
    assert next_tasks.held_tasks(ledger_held_tasks(tmp_path, text)) == {"T5a": "x", "UI3": "y", "T6": "z"}
    assert next_tasks.held_tasks(ledger_held_tasks(tmp_path, "- Hold T5: a\n- Release T50\n")) == {"T5": "a"}

def test_ready_tasks_skips_held(tmp_path):
    g = {"T1": [], "T2": ["T1"], "T3": []}
    t = {"T1": 1, "T2": 1, "T3": 1}
    assert next_tasks.ready_tasks(g, t, [], [], 10, held={"T1": "x"}) == ["T3"]
    assert next_tasks.ready_tasks(g, t, [], [], 10, held=None) == ["T1", "T3"]

def test_short_release_keeps_longer_id_held(tmp_path):
    assert next_tasks.held_tasks(ledger_held_tasks(tmp_path, "- Hold T50: a\n- Hold T5a: b\n- Release T5\n")) == {"T50": "a", "T5a": "b"}


# ---- test_hitl_loop_template
# skills/systematic-debugging/scripts/hitl-loop.template.sh: exit 2 without a terminal; with one, prompts go to
# stderr and every captured answer comes back as one KEY=VALUE line on stdout.
TEMPLATE = ROOT / "skills" / "systematic-debugging" / "scripts" / "hitl-loop.template.sh"

EDIT_BELOW = "# --- edit below"

EDIT_ABOVE = "# --- edit above"

# the first bash on PATH, plus the one in the system folder: macOS ships bash 3.2, where an empty array under
# `set -u` fails; `which` finds nothing in /bin on Windows, and test_hooks_bash32 bans a literal /bin/bash path
BASHES = list(dict.fromkeys(os.path.realpath(p) for p in (shutil.which("bash"), shutil.which("bash", path="/bin")) if p))

posix_only = pytest.mark.skipif(os.name == "nt", reason="pty is POSIX only")

def run_on_tty(bash, script, answers, timeout=20):
    """Run `script` with a pty as stdin and pipes for stdout and stderr; the answers are typed ahead."""
    import pty
    master, slave = pty.openpty()
    p = None
    try:
        p = subprocess.Popen([bash, str(script)], stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True)
        os.write(master, "".join(a + "\n" for a in answers).encode())
        out, err = p.communicate(timeout=timeout)
        return p.returncode, out, err
    finally:
        if p is not None and p.poll() is None:
            p.kill()
            p.communicate()
        os.close(master)
        os.close(slave)

def edited_copy(tmp_path, steps):
    """The template with the lines between its two edit markers replaced by `steps`, as the agent edits it."""
    lines = TEMPLATE.read_text(encoding="utf-8").splitlines()
    top = next(i for i, ln in enumerate(lines) if ln.startswith(EDIT_BELOW))
    bottom = next(i for i, ln in enumerate(lines) if ln.startswith(EDIT_ABOVE))
    copy = tmp_path / "hitl-loop.sh"
    copy.write_text("\n".join(lines[:top + 1] + ["", *steps, ""] + lines[bottom:]) + "\n", encoding="utf-8")
    return copy

@pytest.mark.skipif(not BASHES, reason="no bash")
@pytest.mark.parametrize("bash", BASHES)
def test_exits_2_when_stdin_is_not_a_terminal(bash):
    for stdin_kw in ({"stdin": subprocess.DEVNULL}, {"input": "y\n\ny\n"}):
        r = subprocess.run([bash, str(TEMPLATE)], capture_output=True, text=True, timeout=20, **stdin_kw)
        assert r.returncode == 2, stdin_kw
        assert r.stdout == "", stdin_kw
        assert "needs a terminal" in r.stderr, stdin_kw

@posix_only
@pytest.mark.skipif(not BASHES, reason="no bash")
@pytest.mark.parametrize("bash", BASHES)
def test_prints_each_captured_answer_as_key_value_on_stdout(bash):
    code, out, err = run_on_tty(bash, TEMPLATE, ["", "y", "boom"])
    assert code == 0, err
    assert out == "ERRORED=y\nERROR_MSG=boom\n"
    assert ">>> Open the app" in err and "Did it show an error?" in err  # the prompts are on stderr, not stdout

@posix_only
@pytest.mark.skipif(not BASHES, reason="no bash")
@pytest.mark.parametrize("bash", BASHES)
def test_answer_is_printed_back_verbatim(bash):
    answer = r"TypeError: a=1 of 'x' \n  done"
    code, out, err = run_on_tty(bash, TEMPLATE, ["", "", answer])
    assert code == 0, err
    assert out == f"ERRORED=\nERROR_MSG={answer}\n"

@posix_only
@pytest.mark.skipif(not BASHES, reason="no bash")
@pytest.mark.parametrize("bash", BASHES)
def test_a_copy_without_captures_prints_nothing_and_exits_0(bash, tmp_path):
    copy = edited_copy(tmp_path, ['step "Reproduce it."'])
    code, out, err = run_on_tty(bash, copy, [""])
    assert code == 0, err
    assert out == ""
    assert ">>> Reproduce it." in err


# ---- test_hold_cli
# sl hold: hold and release tasks in the ledger.
HOLD = "hold"

def hold(tmp_path, *args):
    return run_plan_tools(HOLD, *args, "--ledger", tmp_path / "progress.md")

def ledger_hold_cli(tmp_path):
    return (tmp_path / "progress.md").read_text(encoding="utf-8")

def test_hold_appends_line(tmp_path):
    cp = hold(tmp_path, "T5", "--reason", "ssh sign-in")
    assert cp.returncode == 0
    assert cp.out.strip() == "held T5: ssh sign-in"
    assert ledger_hold_cli(tmp_path).endswith("- Hold T5: ssh sign-in\n")

def test_list_shows_reason(tmp_path):
    assert hold(tmp_path).out.strip() == "held: none"
    hold(tmp_path, "T5", "--reason", "ssh sign-in")
    assert hold(tmp_path).out.strip() == "held T5: ssh sign-in"

def test_release(tmp_path):
    hold(tmp_path, "T5", "--reason", "ssh sign-in")
    cp = hold(tmp_path, "--release", "T5")
    assert cp.returncode == 0
    assert cp.out.strip() == "released T5"
    assert "- Release T5" in ledger_hold_cli(tmp_path)
    assert hold(tmp_path).out.strip() == "held: none"

def test_release_not_held_refused(tmp_path):
    hold(tmp_path, "T6", "--reason", "x")
    before = ledger_hold_cli(tmp_path)
    cp = hold(tmp_path, "--release", "T5")
    assert cp.returncode == 2
    assert "T5 is not held" in cp.err
    assert ledger_hold_cli(tmp_path) == before

def test_reason_required(tmp_path):
    assert hold(tmp_path, "T5").returncode == 2
    assert hold(tmp_path, "T5", "--reason", "  ").returncode == 2
    assert not (tmp_path / "progress.md").exists()

def test_bad_id_refused(tmp_path):
    assert hold(tmp_path, "t5", "--reason", "x").returncode == 2
    assert hold(tmp_path, "T", "--reason", "x").returncode == 2
    assert not (tmp_path / "progress.md").exists()

def test_plan_unknown_task_refused(tmp_path):
    p = plan_dispatch_committed_hold(tmp_path, "Python", "none", PY)
    cp = hold(tmp_path, "T9", "--reason", "x", "--plan", p)
    assert cp.returncode == 2
    assert "T9" in cp.err and "T1 T2" in cp.err
    assert not (tmp_path / "progress.md").exists()

def test_committed_task_refused(tmp_path):
    (tmp_path / "progress.md").write_text("- commit T1 abcdef1234 x\n", encoding="utf-8")
    cp = hold(tmp_path, "T1", "--reason", "x")
    assert cp.returncode == 2
    assert "already committed" in cp.err

def test_multiline_reason_one_line(tmp_path):
    hold(tmp_path, "T5", "--reason", "a\nb")
    assert "- Hold T5: a b\n" in ledger_hold_cli(tmp_path)

def test_two_ids_one_call(tmp_path):
    cp = hold(tmp_path, "T5", "T6", "--reason", "x")
    assert cp.returncode == 0
    assert cp.out.splitlines() == ["held T5: x", "held T6: x"]
    assert ledger_hold_cli(tmp_path).count("- Hold T") == 2


# ---- test_inline_flow_clear
# The inline-flow marker (#148) is cleared by `orchestrator end` and by session-start startup/clear, not compact.
HOOK_inline_flow_clear = ROOT / "hooks" / "session-start"

SCRIPTS_inline_flow_clear = ROOT / "skills" / "subagent-driven-development" / "scripts"

@pytest.fixture
def proj_inline_flow_clear(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "inline-flow.json").write_text('{"flow":"small"}', encoding="utf-8")
    return tmp_path

def marker(proj):
    return proj / ".superlite" / "inline-flow.json"

def start(proj, source):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k != "CLAUDE_ENV_FILE"}
    env.update(CLAUDE_PLUGIN_ROOT=str(ROOT), SUPERLITE_HOME=str(proj / "home"), CLAUDE_PROJECT_DIR=str(proj))
    r = subprocess.run([BASH, str(HOOK_inline_flow_clear)], input=json.dumps({"session_id": "s1", "source": source}),
                       capture_output=True, text=True, encoding="utf-8", cwd=proj, env=env)
    assert r.returncode == 0, r.stderr

def test_orchestrator_end_removes_marker(proj_inline_flow_clear):
    from superlite.orchestrator import orchestrator
    orchestrator.end(proj_inline_flow_clear / ".superlite")
    assert not marker(proj_inline_flow_clear).exists()

@pytest.mark.parametrize("source", ["startup", "clear"])
def test_session_start_clears_marker(proj_inline_flow_clear, source):
    start(proj_inline_flow_clear, source)
    assert not marker(proj_inline_flow_clear).exists()

def test_compact_keeps_marker(proj_inline_flow_clear):
    start(proj_inline_flow_clear, "compact")
    assert marker(proj_inline_flow_clear).exists()


# ---- test_isolation_wording
# Flows call `worktree ensure`; the old no-worktree wording is gone.
FLOWS = ["skills/brainstorming/SKILL.md", "skills/writing-plans/SKILL.md", "skills/subagent-driven-development/SKILL.md",
         "commands/small.md", "commands/debug.md"]

def test_no_worktree_wording_is_gone():
    for d in ("skills", "commands"):
        for p in (ROOT / d).rglob("*.md"):
            t = p.read_text(encoding="utf-8")
            assert "(no worktree)" not in t and "create that worktree or branch first" not in t, p

def test_flows_call_the_tool():
    for rel in FLOWS:
        assert "worktree ensure" in read(rel), rel
    assert read("skills/brainstorming/SKILL.md").count("worktree ensure") >= 2

def test_task_message_names_root():
    assert "ROOT=<abs run root>" in read("skills/subagent-driven-development/SKILL.md")

def test_claude_code_reference_names_enterworktree():
    t = read("skills/using-superlite/references/claude-code-tools.md")
    assert "EnterWorktree" in t and "path" in t

def test_commands_are_code_spans_with_runnable_path():
    for rel in ("commands/small.md", "commands/debug.md"):
        assert "`<superlite skill dir>/subagent-driven-development/scripts/sl worktree ensure <topic>`" in read(rel), rel
    for rel in ("skills/brainstorming/SKILL.md", "skills/writing-plans/SKILL.md"):
        t = read(rel)
        assert "`<skill-dir>/../subagent-driven-development/scripts/sl worktree ensure <topic>`" in t, rel
        assert "`**Worktree:** none`" in t, rel
    assert "run `<skill-dir>/../subagent-driven-development/scripts/sl worktree ensure" in read("skills/brainstorming/SKILL.md").split("**Bounded:**")[1].split("**Architectural:**")[0]

def test_ensure_precedes_first_write_in_commands():
    s = read("commands/small.md")
    assert s.index("worktree ensure") < s.index("Do it inline")
    d = read("commands/debug.md")
    assert d.index("worktree ensure") < d.index("write the failing regression test")

def test_no_shared_checkout_branching_left():
    for rel in FLOWS:
        t = read(rel)
        assert "if on the default branch (no" not in t and "branch `superlite/<topic>` if on the default" not in t, rel
    assert "Run root: a worktree" in read("skills/subagent-driven-development/SKILL.md")

def test_enterworktree_is_optional_harness_help():
    t = read("skills/using-superlite/references/claude-code-tools.md")
    assert "Optional harness help, not a superlite tool" in t and "`EnterWorktree` with `path`" in t

def test_ai_orchestrator_section_names_worktree_ensure():
    sec = read("skills/brainstorming/SKILL.md").split("## AI orchestrator")[1].split("## Red flags")[0]
    assert "worktree ensure" in sec


# ---- test_jira_named_claude_md_1267
# #1267: backlog.jira_named reads .claude/CLAUDE.md too, and the plain-plan refusal names the file that names Jira.
def no_source(f):
    return (f'BLOCKED: no backlog source remembered and {f} names Jira; run sl backlog plan --jql "<query>" '
            'for Jira issues or --github for GitHub issues (--issues pins single issues); a plain plan then reuses the choice')

@pytest.fixture
def clean_env(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)

def dot_claude(root, text):
    (root / ".claude").mkdir(exist_ok=True)
    (root / ".claude" / "CLAUDE.md").write_text(text)

@pytest.mark.usefixtures("clean_env")
def test_dot_claude_claude_md_refuses_and_names_it(bk, capsys):
    dot_claude(bk.root, "Tracker: Jira project PIX")
    assert cli_jira_named_claude_md_1267(capsys, "plan") == (2, no_source(".claude/CLAUDE.md") + "\n")
    assert bk.gh == []
    assert cli_jira_named_claude_md_1267(capsys, "plan", "--github")[0] == 0 and load(bk).get("source") == {"tracker": "github"}
    assert cli_jira_named_claude_md_1267(capsys, "plan", "--reset")[0] == 0

@pytest.mark.usefixtures("clean_env")
def test_dot_claude_word_inside_name_plans(bk, capsys):
    dot_claude(bk.root, "see jirafy.py")
    assert cli_jira_named_claude_md_1267(capsys, "plan")[0] == 0

@pytest.mark.usefixtures("clean_env")
@pytest.mark.parametrize("files, named", [
    (("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md"), "AGENTS.md"),
    (("CLAUDE.md", ".claude/CLAUDE.md"), "CLAUDE.md"),
    ((".claude/CLAUDE.md",), ".claude/CLAUDE.md"),
    (("AGENTS.md",), "AGENTS.md"),
])
def test_jira_named_returns_first_file(tmp_path, files, named):
    (tmp_path / ".claude").mkdir()
    for f in files:
        (tmp_path / f).write_text("we use JIRA")
    assert bl.jira_named(tmp_path) == named

@pytest.mark.usefixtures("clean_env")
def test_jira_named_none(tmp_path):
    assert bl.jira_named(tmp_path) is None
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "CLAUDE.md").mkdir()  # a directory: unreadable, never a match
    (tmp_path / "AGENTS.md").write_text("no tracker named here")
    assert bl.jira_named(tmp_path) is None

@pytest.mark.usefixtures("clean_env")
def test_remembered_source_names_the_file(tmp_path):
    dot_claude(tmp_path, "jira")
    assert bl.remembered_source(None, tmp_path) == (None, None, no_source(".claude/CLAUDE.md"))
    assert bl.remembered_source({"tracker": "github"}, tmp_path) == (None, None, None)


# ---- test_keep_followup_1571
HERE_keep_followup_1571 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

@pytest.fixture
def env(tmp_path, monkeypatch):
    r = tmp_path / "r"
    sd = r / ".superlite"
    sd.mkdir(parents=True)
    (sd / "progress.md").write_bytes(b"prog")
    (r / "docs" / "plans").mkdir(parents=True)
    monkeypatch.setattr(run_archive, "archive_dir", lambda _sd: tmp_path / "runs")
    monkeypatch.setattr(core_archive, "archive_dir", lambda _sd: tmp_path / "runs")  # run_dirs moved there (W2.0)
    return r, sd

def archived(r, name, plan):
    d = r.parent / "runs" / name
    d.mkdir(parents=True)
    (d / "run.json").write_text(json.dumps({"worktree": str(r), "plan": str(plan)}))

def mkplan(r, name):
    p = r / "docs" / "plans" / name
    p.write_text("plan")
    return p

def test_followup_beside_earlier_plan(env):
    r, sd = env
    plan = mkplan(r, "2026-12-01-x.md")
    archived(r, "20261201-100000-x", plan)
    assert run_archive.keep_followup(str(sd)) == (str(plan), ["docs/plans/2026-12-01-x.followup.progress.md"])
    assert (r / "docs/plans/2026-12-01-x.followup.progress.md").read_bytes() == b"prog"

def test_followup_second_copy_gets_suffix(env):
    r, sd = env
    archived(r, "20261201-100000-x", mkplan(r, "2026-12-01-x.md"))
    run_archive.keep_followup(str(sd))
    (sd / "progress.md").write_bytes(b"other")
    assert run_archive.keep_followup(str(sd))[1] == ["docs/plans/2026-12-01-x.followup-2.progress.md"]
    (sd / "progress.md").write_bytes(b"prog")
    assert run_archive.keep_followup(str(sd))[1] == ["docs/plans/2026-12-01-x.followup.progress.md"]

def test_followup_newest_run_wins(env):
    r, sd = env
    archived(r, "20261201-100000-a", mkplan(r, "2026-12-01-a.md"))
    archived(r, "20261202-100000-b", mkplan(r, "2026-12-02-b.md"))
    assert run_archive.keep_followup(str(sd))[1] == ["docs/plans/2026-12-02-b.followup.progress.md"]

def test_followup_skips_superlite_and_missing_plans(env):
    r, sd = env
    inner = sd / "plan.md"
    inner.write_text("p")
    archived(r, "20261201-100000-a", inner)
    archived(r, "20261202-100000-b", r / "docs" / "plans" / "gone.md")
    assert run_archive.keep_followup(str(sd)) == ("", [])

def test_followup_newest_ineligible_run_does_not_fall_back(env):
    r, sd = env
    archived(r, "20261201-100000-a", mkplan(r, "2026-12-01-a.md"))
    inner = sd / "plan.md"
    inner.write_text("p")
    archived(r, "20261202-100000-b", inner)
    assert run_archive.keep_followup(str(sd)) == ("", [])
    assert [p.name for p in (r / "docs" / "plans").iterdir()] == ["2026-12-01-a.md"]

def test_followup_archive_none_and_outside_checkout(env, tmp_path):
    r, sd = env
    p = mkplan(r, "2026-12-01-a.md")
    p.write_text("# T\n\n**Archive:** none\n")
    archived(r, "20261201-100000-a", p)
    assert run_archive.keep_followup(str(sd)) == ("", [])
    out = tmp_path / "elsewhere.md"
    out.write_text("p")
    archived(r, "20261202-100000-b", out)
    assert run_archive.keep_followup(str(sd)) == ("", [])

def test_followup_inline_run_without_plan_is_skipped(env):
    r, sd = env
    archived(r, "20261201-100000-a", mkplan(r, "2026-12-01-a.md"))
    d = r.parent / "runs" / "20261202-100000-b"
    d.mkdir()
    (d / "run.json").write_text(json.dumps({"worktree": str(r), "plan": None}))
    assert run_archive.keep_followup(str(sd))[1] == ["docs/plans/2026-12-01-a.followup.progress.md"]

def test_followup_no_progress(env):
    r, sd = env
    archived(r, "20261201-100000-x", mkplan(r, "2026-12-01-x.md"))
    (sd / "progress.md").unlink()
    assert run_archive.keep_followup(str(sd)) == ("", [])

def test_followup_checkout_below_a_superlite_folder(tmp_path, monkeypatch):
    r = tmp_path / ".superlite" / "r"
    sd = r / ".superlite"
    sd.mkdir(parents=True)
    (sd / "progress.md").write_bytes(b"prog")
    (r / "docs" / "plans").mkdir(parents=True)
    monkeypatch.setattr(run_archive, "archive_dir", lambda _sd: r.parent / "runs")
    monkeypatch.setattr(core_archive, "archive_dir", lambda _sd: r.parent / "runs")  # run_dirs moved there (W2.0)
    plan = mkplan(r, "2026-12-01-x.md")
    archived(r, "20261201-100000-x", plan)
    assert run_archive.keep_followup(str(sd))[1] == ["docs/plans/2026-12-01-x.followup.progress.md"]


# ---- test_question_cap_skill_849
# #849: brainstorming ranks open questions by what the answer saves and asks at most 2 rounds of 4.
SKILL = (ROOT / "skills/brainstorming/SKILL.md").read_text(encoding="utf-8")

COVERAGE = (ROOT / "skills/brainstorming/coverage.md").read_text(encoding="utf-8")

def step2() -> str:
    return SKILL.split("## 2. Explore and ask, once")[1].split("## 3. Design")[0]

def test_step2_ranks_by_cost_saved():
    s = step2()
    assert "rank the open questions (coverage rows too) by what the answer saves" in s
    assert "shrinks the plan or makes a task mechanical enough for a cheaper model" in s

def test_step2_caps_two_rounds_of_four():
    assert "Ask at most 2 rounds of 4 (plain text: 4 per message, no 5th, the rest after the reply)" in step2()

def test_step2_rules_the_rest():
    assert "rule the rest as `Ruling:` lines the user can veto (a coverage row: `ruled`)" in step2()

def test_major_and_uncertain_never_capped():
    assert "major and uncertain first (the cap never rules them away)" in step2()

def test_no_ask_until_none_open():
    assert "until none is open" not in SKILL
    assert "until no row is open" not in COVERAGE

def test_coverage_step3_ranks_and_caps():
    assert "Rank the open rows by what the answer saves (major and uncertain first" in COVERAGE
    assert "recommended option first, at most 2 calls (no question tool:" in COVERAGE
    assert "a major or uncertain row is never ruled away by the cap" in COVERAGE


# ---- test_sdd_partial_approval
# SDD SKILL.md Final review 3: an APPROVED that fleet wait marks ` partial` is no approval (follow-up of #591 to #593).
SKILL_sdd_partial_approval = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "SKILL.md"

def test_partial_approval_is_no_review():
    final = SKILL_sdd_partial_approval.read_text(encoding="utf-8").split("## Final review", 1)[1].split("## Measure and budget", 1)[0]
    step3 = next(ln for ln in final.splitlines() if ln.startswith("3. "))
    assert "or a ` partial` APPROVED is no review: start a fresh one." in step3


# ---- test_sdd_scope_ruling_898
# #898: SDD SKILL.md's "Rulings, not stalls" line names the scope ruling form and points to orchestrator.md.
SDD_DIR = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development"

SDD_sdd_scope_ruling_898 = (SDD_DIR / "SKILL.md").read_text(encoding="utf-8")

ORCH = (SDD_DIR / "orchestrator.md").read_text(encoding="utf-8")

FORM = "`Ruling: [scope] <decision> - <why> - <cost if wrong>`"

SCOPE = "a deliverable added, dropped or changed after approval: " + FORM + " (`orchestrator.md` `## Scope rulings`)."

def test_rulings_line_names_the_scope_form():
    line = next(l for l in SDD_sdd_scope_ruling_898.splitlines() if l.startswith("**Rulings, not stalls.**"))
    assert line.endswith("to `.superlite/progress.md`; " + SCOPE)

def test_orchestrator_section_matches():
    assert "## Scope rulings" in ORCH and FORM in ORCH


# ---- test_send_records_block_1315
# Every send records the block as sent: fleet send, remote send and the dispatch CLI call plan_tools.record_sent (#1315).
@pytest.fixture
def calls(monkeypatch):
    log = []
    spy = lambda sd, plan, ids: log.append(("record", sd, plan, ids))  # noqa: E731
    from superlite.orchestrator import plan_ops
    # another test file may re-register sys.modules["plan_tools"]; patch every copy a send path can hold
    for mod in {id(m): m for m in (plan_tools, plan_ops, io.pt, rw.pt, sys.modules.get("plan_tools", plan_tools))}.values():
        monkeypatch.setattr(mod, "record_sent", spy, raising=False)
    return log

def local_send(tmp_path, monkeypatch, deliver):
    sd = tmp_path / "sd"; sd.mkdir()
    (sd / "fleet.json").write_text(json.dumps({"on": True, "label": "l", "workspace_id": "w", "root_pane": "w:p1", "accounts": ["c"], "next": 2,
        "workers": {"W1": {"name": "n", "pane_id": "w:p1", "account": "c", "agent": "superlite:implementer", "tier": "sonnet", "state": "ready", "task": None, "started": 1}}}))
    monkeypatch.setattr(_fleet_wire, "task_message", lambda *a, **k: "msg")
    monkeypatch.setattr(_fleet_wire, "_deliver", deliver)
    for mod, name in ((_fleet_wire, "_busy"), (_fleet_wire, "pane_label"), (_fleet_wire, "pane_title"), (io, "_tel_dispatch")):
        monkeypatch.setattr(mod, name, lambda *a, **k: None)
    return sd

def test_fleet_send_records_after_delivery(tmp_path, monkeypatch, calls):
    sd = local_send(tmp_path, monkeypatch, lambda *a, **k: calls.append(("deliver",)))
    plan = tmp_path / "p.md"
    io.send(sd, plan, "W1", ["T1"], "/sl/sl", "/sl")
    assert calls == [("deliver",), ("record", sd, str(plan), ["T1"])]

def test_fleet_send_failed_delivery_records_nothing(tmp_path, monkeypatch, calls):
    def boom(*a, **k):
        raise OSError("no pane")
    sd = local_send(tmp_path, monkeypatch, boom)
    with pytest.raises(OSError):
        io.send(sd, tmp_path / "p.md", "W1", ["T1"], "/sl/sl", "/sl")
    assert calls == []

def test_remote_send_task_records(world_send_records_block_1315, monkeypatch, calls):  # noqa: F811
    plan = plan_for(world_send_records_block_1315)
    plan.write_text(plan.read_text().replace("### T3", "### T1"))
    rw.spawn(world_send_records_block_1315.sd, "implementer", "sonnet", world_send_records_block_1315.proj, "box", task="T1", plan=str(plan))
    real = rw._prompt
    monkeypatch.setattr(rw, "_prompt", lambda *a, **k: (real(*a, **k), calls.append(("prompt",))))
    rw.send_task(world_send_records_block_1315.sd, "W1", str(plan), ["T1"], str(rw.SUPERLITE_ROOT) + "/sl")
    assert calls == [("prompt",), ("record", world_send_records_block_1315.sd, str(plan), ["T1"])]

def run_folder_send_records_block_1315(tmp_path, monkeypatch):
    plan = make_plan(tmp_path, [{"id": "T1"}, {"id": "T2"}])
    sd = tmp_path / ".superlite"; sd.mkdir()
    (sd / "pool.json").write_text(json.dumps({"agents": []}))
    (sd / "progress.md").write_text("")
    (sd / "stable.json").write_text(json.dumps({"stable": ["T1", "T2"]}))  # the lint baseline: a run folder lint reads
    monkeypatch.setattr(dispatch, "disk_check", lambda sd_: "ok")
    monkeypatch.setattr(dispatch, "reap_trees", lambda *a, **k: [])
    from superlite.orchestrator import orchestrator
    monkeypatch.setattr(orchestrator, "require", lambda *a, **k: 0)
    return plan, sd

def argv(plan, sd):
    return ["--plan", str(plan), "--pool", str(sd / "pool.json"), "--ledger", str(sd / "progress.md"), "--batch", "1"]

def test_dispatch_cli_records_offered_tasks(tmp_path, monkeypatch, calls, capsys):
    plan, sd = run_folder_send_records_block_1315(tmp_path, monkeypatch)
    assert dispatch.main(argv(plan, sd)) == 0
    firsts = [ln.split()[0] for ln in capsys.readouterr().out.splitlines() if ln.startswith("T")]
    offered = [t for first in firsts for t in first.split(",") if t != "T0"]
    assert sorted(offered) == ["T1", "T2"]
    assert calls == [("record", plan_tools.stable_root(str(plan.resolve())) / ".superlite", str(plan.resolve()), offered)]

def test_dispatch_cli_leaves_synthetic_wave0_out(tmp_path, monkeypatch, calls, capsys):
    plan, sd = run_folder_send_records_block_1315(tmp_path, monkeypatch)
    monkeypatch.setattr(dispatch, "run", lambda *a, **k: ([("T0", "wave0 tier=haiku"), ("T1,T2", "fresh tier=sonnet")], {}))
    assert dispatch.main(argv(plan, sd)) == 0
    assert "T0 wave0" in capsys.readouterr().out
    assert calls == [("record", plan_tools.stable_root(str(plan.resolve())) / ".superlite", str(plan.resolve()), ["T1", "T2"])]

def test_dispatch_cli_outside_a_run_writes_nothing(tmp_path, monkeypatch, calls):
    plan, sd = run_folder_send_records_block_1315(tmp_path, monkeypatch)
    (sd / "stable.json").unlink()
    ledger_dir = tmp_path / "elsewhere"; ledger_dir.mkdir()
    (ledger_dir / "progress.md").write_text("")
    args = ["--plan", str(plan), "--pool", str(sd / "pool.json"), "--ledger", str(ledger_dir / "progress.md"), "--batch", "1"]
    assert dispatch.main(args) == 0
    assert calls == []
    assert not list(tmp_path.rglob("sent.json*"))

def test_dispatch_run_records_nothing(tmp_path, monkeypatch, calls):
    plan, sd = run_folder_send_records_block_1315(tmp_path, monkeypatch)
    lines, _ = dispatch.run(str(plan), str(sd / "pool.json"), str(sd / "progress.md"), batch=1, gate=False)
    assert lines and calls == []

def test_send_then_lint_stable_end_to_end(tmp_path, monkeypatch):
    """Real record_sent: a block edited before the send is no FROZEN after it; one edited after is."""
    from helpers import pt
    p = make_plan(tmp_path, [{"id": "T1", "time": 2}, {"id": "T2", "time": 2}])
    assert "FROZEN" not in pt("lint", "--stable", "--plan", p).out
    owns = "**Owns:** src/pkg/t1.py, tests/test_t1.py\n"
    p.write_text(p.read_text(encoding="utf-8").replace(owns, owns + "**Notes:** before send\n"), encoding="utf-8")
    sd = tmp_path / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"on": True, "label": "l", "workspace_id": "w", "root_pane": "w:p1", "accounts": ["c"], "next": 2,
        "workers": {"W1": {"name": "n", "pane_id": "w:p1", "account": "c", "agent": "superlite:implementer", "tier": "sonnet", "state": "ready", "task": None, "started": 1}}}))
    monkeypatch.setattr(_fleet_wire, "task_message", lambda *a, **k: "msg")
    monkeypatch.setattr(_fleet_wire, "_deliver", lambda *a, **k: None)
    for name in ("_busy", "pane_label", "pane_title", "_tel_dispatch"):
        monkeypatch.setattr(io, name, lambda *a, **k: None)
    io.send(sd, p, "W1", ["T1"], "/sl/sl", "/sl")
    record = json.loads((sd / "sent.json").read_text(encoding="utf-8"))["T1"]
    assert record["block"] == plan_tools.block_hash(plan_tools.Plan.load(str(p)).by_id["T1"])
    (sd / "progress.md").write_text("# Progress ledger\n\n- unblocked: dispatched T1 \n", encoding="utf-8")
    assert "FROZEN" not in pt("lint", "--stable", "--plan", p).out
    p.write_text(p.read_text(encoding="utf-8").replace("before send", "after send"), encoding="utf-8")
    assert "FROZEN: T1 block changed after dispatch" in pt("lint", "--stable", "--plan", p).out


# ---- test_skill_guards_941
# Claude Code re-attaches only the first 5,000 tokens of a skill after a compaction, so a longer SKILL.md loses its end.
REPO = Path(__file__).resolve().parents[2]

def oversize(root: Path, limit: int = 20000) -> list[str]:
    out = []
    for p in (root / "skills").glob("*/SKILL.md"):
        size = p.stat().st_size
        if size >= limit:
            out.append(f"{p.relative_to(root).as_posix()} {size}")
    return sorted(out)

def dev_files(root: Path) -> list[str]:
    out = []
    for p in (root / "skills").rglob("*"):
        if p.is_file() and (
            p.name == "CREATION-LOG.md" or fnmatch.fnmatch(p.name, "test-*.md") or fnmatch.fnmatch(p.name, "*.log")
        ):
            out.append(p.relative_to(root).as_posix())
    return sorted(out)

def test_oversize_reports_file_at_limit(tmp_path):
    for name, n in (("a", 20000), ("b", 19999)):
        d = tmp_path / "skills" / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_bytes(b"x" * n)
    assert oversize(tmp_path) == ["skills/a/SKILL.md 20000"]

def test_dev_files_reports_logs_and_scenarios(tmp_path):
    d = tmp_path / "skills" / "a"
    (d / "scripts").mkdir(parents=True)
    for n in ("CREATION-LOG.md", "test-pressure.md", "run.log", "scripts/run_tests.py"):
        (d / n).write_text("x")
    assert dev_files(tmp_path) == [
        "skills/a/CREATION-LOG.md",
        "skills/a/run.log",
        "skills/a/test-pressure.md",
    ]

def test_repo_skills_under_compaction_cut():
    assert oversize(REPO) == []

def test_repo_skills_hold_no_dev_files():
    assert dev_files(REPO) == []


# ---- test_start_gate
# Tests for start_gate.py and its call in `plan_tools lint --stable` (temp repositories only).
SL = (SCRIPTS / "sl").as_posix()

def git_start_gate(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout

@pytest.fixture
def repo_start_gate(tmp_path):
    p = tmp_path.resolve() / "repo"
    p.mkdir()
    git_start_gate(p, "init", "-q", "-b", "main")
    git_start_gate(p, "config", "user.name", "t")
    git_start_gate(p, "config", "user.email", "t@t")
    (p / "src").mkdir()
    (p / "src" / "a.py").write_text("x = 1\n")
    (p / ".gitignore").write_text(".superlite/\n.claude/\n")
    git_start_gate(p, "add", ".")
    git_start_gate(p, "commit", "-q", "-m", "init")
    return p

def plan_in(root, header=""):
    d = root / "docs" / "plans"
    d.mkdir(parents=True, exist_ok=True)
    return make_plan(d, [{"id": "T1", "time": 2}], header=header, name="p.md")

def sj(root):
    return json.loads((root / ".superlite" / "stable.json").read_text(encoding="utf-8"))

def test_opt_out_header():
    assert start_gate.opt_out("# P\n**Worktree:** none\n\n## Design\n")
    assert start_gate.opt_out("# P\n**worktree:** None\n")
    assert not start_gate.opt_out("# P\n\n## Design\n**Worktree:** none\n")
    assert not start_gate.opt_out("# P\n**Goal:** x\n")

def test_topic_from_plan_name():
    assert start_gate.topic(Path("docs/plans/2026-11-05-run-isolation.md")) == "run-isolation"
    assert start_gate.topic(Path("plan.md")) == "plan"

def test_gate_blocks_shared_checkout(repo_start_gate):
    p = plan_in(repo_start_gate)
    g = start_gate.check(repo_start_gate, p, repo_start_gate, SL)
    assert (g.ok, g.mode) == (False, "shared")
    cp = pt("lint", "--plan", p, "--stable", cwd=repo_start_gate)
    assert cp.returncode == 2
    assert f"lint --stable: BLOCKED: {repo_start_gate.as_posix()} is the shared checkout, not a worktree" in cp.err
    assert f"run: {SL} worktree ensure p" in cp.err
    assert "or add **Worktree:** none to the plan header" in cp.err
    assert not (repo_start_gate / ".superlite" / "stable.json").exists()

def test_gate_passes_in_linked_worktree(repo_start_gate):
    git_start_gate(repo_start_gate, "add", "-A")
    wt, _ = worktree.ensure("x", repo_start_gate)
    p = plan_in(wt)
    assert start_gate.check(wt, p, wt, SL).mode == "linked"
    pt("lint", "--plan", p, "--stable", cwd=wt)
    d = sj(wt)
    assert d["worktree"] == "linked" and d["baseline_dirty"] == []

def test_gate_in_place_records_baseline_once(repo_start_gate):
    p = plan_in(repo_start_gate, header="**Worktree:** none")
    (repo_start_gate / "src" / "a.py").write_text("x = 2\n")
    (repo_start_gate / "notes.txt").write_text("n")
    (repo_start_gate / ".superlite").mkdir()
    (repo_start_gate / ".superlite" / "junk").write_text("j")
    cp = pt("lint", "--plan", p, "--stable", cwd=repo_start_gate)
    d = sj(repo_start_gate)
    assert d["baseline_dirty"] == ["notes.txt", "src/a.py"]
    assert d["worktree"] == "in-place"
    assert "IN-PLACE: dirty before start: notes.txt, src/a.py" in cp.out
    (repo_start_gate / "more.txt").write_text("m")
    pt("lint", "--plan", p, "--stable", cwd=repo_start_gate)
    assert sj(repo_start_gate)["baseline_dirty"] == ["notes.txt", "src/a.py"]
    ledger = (repo_start_gate / ".superlite" / "progress.md").read_text(encoding="utf-8")
    assert ledger.count("- Ruling: in-place run") == 1

def test_gate_skips_resumed_run(repo_start_gate):
    p = plan_in(repo_start_gate)
    (repo_start_gate / ".superlite").mkdir()
    (repo_start_gate / ".superlite" / "stable.json").write_text("{}")
    g = start_gate.check(repo_start_gate, p, repo_start_gate, SL)
    assert (g.ok, g.mode) == (True, "resumed")
    assert pt("lint", "--plan", p, "--stable", cwd=repo_start_gate).returncode != 2
    assert "worktree" not in sj(repo_start_gate)

def test_gate_no_repo_or_no_commit(tmp_path):
    plain = tmp_path.resolve() / "plain"
    plain.mkdir()
    g = start_gate.check(plain, plan_in(plain), plain, SL)
    assert (g.ok, g.mode) == (True, "no-repo")
    e = tmp_path.resolve() / "empty"
    e.mkdir()
    git_start_gate(e, "init", "-q", "-b", "main")
    g = start_gate.check(e, plan_in(e), e, SL)
    assert (g.ok, g.mode) == (True, "no-repo")

def test_cwd_outside_root_warns(repo_start_gate, tmp_path):
    p = plan_in(repo_start_gate, header="**Worktree:** none")
    other = tmp_path.resolve() / "other"
    other.mkdir()
    g = start_gate.check(repo_start_gate, p, other, SL)
    assert any("outside the run root" in m and "EnterWorktree path=" in m for m in g.messages)
    g = start_gate.check(repo_start_gate, p, repo_start_gate / "src", SL)
    assert not any("outside the run root" in m for m in g.messages)

def test_shared_run_line_is_shell_safe(repo_start_gate):
    d = repo_start_gate / "docs" / "plans"
    d.mkdir(parents=True)
    plan = d / "a b; rm -rf x.md"
    plan.write_text("# P\n")
    g = start_gate.check(repo_start_gate, plan, repo_start_gate, "/abs dir/sl")
    run = [m for m in g.messages if m.startswith("run: ")][0]
    import shlex
    assert shlex.split(run[5:]) == ["/abs dir/sl", "worktree", "ensure", "a b; rm -rf x"]

def test_baseline_rename_and_odd_names(repo_start_gate):
    git_start_gate(repo_start_gate, "mv", "src/a.py", "src/b.py")
    (repo_start_gate / "säd file.txt").write_text("x")
    plan = plan_in(repo_start_gate, header="**Worktree:** none\n")
    g = start_gate.check(repo_start_gate, Path(plan), repo_start_gate, SL)
    assert g.baseline == ["src/a.py", "src/b.py", "säd file.txt"]


# ---- test_tdd_wording
# TDD and verification skill wording: regression guards, right reason, real container.
TDD = (ROOT / "skills/test-driven-development/SKILL.md").read_text()

VERIFY = (ROOT / "skills/verification-before-completion/SKILL.md").read_text()

def line_tdd_wording(text: str, prefix: str) -> str:
    return next(l for l in text.splitlines() if l.startswith(prefix))

def section(text: str, heading: str) -> str:
    return text.split(heading + "\n")[1].split("\n## ")[0]

def test_red_step_names_guard_exception():
    red = line_tdd_wording(TDD, "1. **Red.**")
    assert "regression guard" in red
    assert "breaking the code on purpose" in red

def test_green_step_names_right_reason():
    green = line_tdd_wording(TDD, "2. **Green.**")
    assert "for the intended reason" in green
    assert "print the measured values once" in green

def test_red_step_allows_guards():
    """#1949: the red-flags list is gone; the Red step keeps the regression-guard exception."""
    red = next(ln for ln in TDD.splitlines() if ln.startswith("1. **Red.**"))
    assert "A test that passes immediately proves nothing" in red
    assert "a regression guard for behavior that already works passes at once by design" in red and "see it fail" in red
    assert "## Red flags" not in TDD

def test_ui_check_in_real_container():
    for text, heading in ((TDD, "## Good tests"), (TDD, "## Done checklist"), (VERIFY, "## Acceptable evidence")):
        body = section(text, heading)
        assert "real container" in body and "real data state" in body, heading

def test_done_checklist_names_guards():
    assert "Regression guards were seen failing once" in section(TDD, "## Done checklist")


# ---- test_tool_notes
# Tool notes: audit excludes run state, Claude Code fallback and limits, commit_task --also docs.
CC_TOOLS = (ROOT / "skills" / "using-superlite" / "references" / "claude-code-tools.md").read_text(encoding="utf-8")

DOCS_TOOLS = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")

def test_audit_excludes_run_state():
    cfg = json.loads((ROOT / ".version-bump.json").read_text(encoding="utf-8"))
    assert ".superlite" in cfg["audit"]["exclude"]

def test_claude_code_fallback():
    assert "general-purpose" in CC_TOOLS and "minus the frontmatter" in CC_TOOLS

def test_claude_code_limits():
    assert "for loop" in CC_TOOLS and "feedback add --file" in CC_TOOLS

def test_also_doc():
    row = next(line for line in DOCS_TOOLS.splitlines() if line.startswith("| `commit_task` |"))
    assert "several files" in row and "docs.md" in row


# ---- test_upstream_text_841
# #841: the prime names the sl tool forms; the `model` rule is stated once, for superlite agents.
def test_prime_preambles_name_the_sl_forms_841():
    for text in (build_prime.PREAMBLE, build_prime.PREAMBLE_SLIM):
        assert "- Log every unexpected failure, workaround or guess with `sl incident add`.\n" in text
        assert "- Do not commit. The coordinator records a checkpoint with `sl commit_task`.\n" in text
    for text in (build_prime.PREAMBLE, build_prime.PREAMBLE_SLIM, build_prime.PREAMBLE_MINI):
        assert "incident.py" not in text and "commit_task.py" not in text

def test_model_rule_stated_once_for_superlite_agents_841():
    hits = [(p.relative_to(ROOT).as_posix(), line) for p in sorted((ROOT / "skills").rglob("*.md"))
            for line in p.read_text(encoding="utf-8").splitlines() if "pass `model`" in line]
    assert [h[0] for h in hits] == ["skills/subagent-driven-development/SKILL.md"], hits
    assert "Never pass `model` to a superlite agent." in hits[0][1]

def test_explore_sweeps_run_on_sonnet_never_haiku_841():
    brain = (ROOT / "skills" / "brainstorming" / "SKILL.md").read_text(encoding="utf-8")
    assert ("(broad sweeps: `superlite:researcher`; Explore on sonnet, effort low, only before a human orchestrator "
            "approves the plan, when the hook refuses the researcher)") in brain
    for p in sorted((ROOT / "skills").rglob("*.md")):
        assert "model haiku" not in p.read_text(encoding="utf-8"), p


# ---- test_wrapper_warning_1281
# #1281: no shared-DerivedData warning for a `maxapp test` command, whatever options follow.
SCRIPTS_wrapper_warning_1281 = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

def xcode_root(tmp_path):
    root = tmp_path / "root"
    (root / "App.xcodeproj").mkdir(parents=True)
    tree = root / ".superlite" / "trees" / "worker-W1"
    tree.mkdir(parents=True)
    return root, tree

@pytest.mark.parametrize("cmd", [
    "maxapp test",
    "maxapp test --ios",
    "maxapp test --only AppTests/FooTests",
    "maxapp test --ios --only AppTests/FooTests --only AppTests/BarTests",
    "/usr/local/bin/maxapp test --only 'AppTests/Foo Tests'",
])
def test_no_warning_for_a_maxapp_test_command(tmp_path, cmd):
    root, tree = xcode_root(tmp_path)
    assert rt.wrapped_build_warning(cmd, tree, root, "swift") is None

@pytest.mark.parametrize("cmd", [
    "maxapp build",
    "maxapp",
    "maxapptest test --only A/B",
    "sh maxapp test --only A/B",
    "maxapp test 'unclosed",
])
def test_other_commands_still_warn(tmp_path, cmd):
    root, tree = xcode_root(tmp_path)
    line = rt.wrapped_build_warning(cmd, tree, root, "swift")
    assert line is not None and "builds in the shared DerivedData" in line

def test_maxapp_test_reads_any_options():
    assert ss.maxapp_test("maxapp test") is True
    assert ss.maxapp_test("maxapp test --only A/B") is True
    assert ss.maxapp_test("/opt/bin/maxapp test --ios --only A/B") is True
    assert ss.maxapp_test("maxapp build") is False
    assert ss.maxapp_test("xcodebuild test -scheme X") is False
    assert ss.maxapp_test("") is False
    assert ss.maxapp_test("maxapp test 'unclosed") is False

def test_platform_reader_unchanged():
    assert ss.maxapp_platforms("maxapp test --only A/B") is None
    assert ss.maxapp_platforms("maxapp test --ios") == ["macOS", "iOS"]


# --- from test_finish_final_review_1794.py --------------------------------------------------------------------
# finish names the final review an inline build still owes (#1794).
AT = int(time.time()) - 60
T = time.time() - 100
OWED = "final review: owed, no superlite:final-reviewer approved since "
NEXT = "- before a commit to the default branch, a push or a ship: "


def utc(sec):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(sec))


def inline(tmp_path, flow="tdd"):
    top, sd = repo_finish_plan_folder_668(tmp_path, "feat")
    commit_finish_plan_folder_668(top, "b.txt", "fix a")
    if flow:
        (sd / "inline-flow.json").write_text(json.dumps({"flow": flow, "at": AT}), encoding="utf-8")
    return top, sd


def stop(path, last, typ="superlite:final-reviewer", sec=30):
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"ev": "stop", "t": (AT + sec) * 1000, "type": typ, "last": last}
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")


def lines_fr1794(capsys, monkeypatch, top, sd):
    return run_finish(capsys, monkeypatch, top, "--plan", str(sd)).splitlines()


def test_owed_review_named(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path)
    out = lines_fr1794(capsys, monkeypatch, top, sd)
    i = out.index(OWED + utc(AT))
    assert out[i + 1].startswith(NEXT)
    assert not any(ln.startswith("next: before") for ln in out)


def test_approved_prints_nothing(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path)
    stop(sd / "metrics.jsonl", "Verdict: APPROVED")
    assert not any(ln.startswith("final review:") for ln in lines_fr1794(capsys, monkeypatch, top, sd))


def test_remote_approval_counts(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path)
    stop(sd / "remote" / "W3" / "metrics.jsonl", "Verdict: APPROVED", "fleet:superlite:final-reviewer")
    assert not any(ln.startswith("final review:") for ln in lines_fr1794(capsys, monkeypatch, top, sd))


def test_changes_requested_named(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path)
    stop(sd / "metrics.jsonl", "Verdict: CHANGES_REQUESTED")
    out = lines_fr1794(capsys, monkeypatch, top, sd)
    i = out.index(f"final review: owed, the superlite:final-reviewer at {utc(AT + 30)} requested changes")
    assert out[i + 1] == "- fix its findings, then run a fresh superlite:final-reviewer before a commit to the default branch, a push or a ship"


def test_small_flow_silent(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path, "small")
    out = lines_fr1794(capsys, monkeypatch, top, sd)
    assert not any(ln.startswith(("final review:", "review: small flow")) for ln in out)


def test_no_marker_silent(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path, None)
    assert not any(ln.startswith("final review:") for ln in lines_fr1794(capsys, monkeypatch, top, sd))


def test_plan_run_unchanged(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path)
    (sd / "progress.md").write_text("- commit T1 abcdef1234 x\n", encoding="utf-8")
    assert not any(ln.startswith("final review:") for ln in lines_fr1794(capsys, monkeypatch, top, sd))


def test_inline_review_error_returns_empty(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path)

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(compact_text, "review_lines", boom)
    assert finish.inline_review(sd) == []
    assert not any(ln.startswith("final review:") for ln in lines_fr1794(capsys, monkeypatch, top, sd))


def private_log(tmp_path, monkeypatch, mtime):
    """A private session log under <home>/sessions, outside git, for a run_tests failure logged at epoch T."""
    top, _ = repo_finish_plan_folder_668(tmp_path)
    test = top / "tests" / "test_a.py"
    test.parent.mkdir()
    test.write_text("def test_x():\n    pass\n", encoding="utf-8")
    os.utime(test, (mtime, mtime))
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(top))
    e = entry_finish_open_incidents(file="tests/test_a.py", line=5, kind="test-failure", context="test_x failed", agent="run_tests", epoch=T)
    return write_log_finish_open_incidents(home / "sessions" / "s1" / "incidents.jsonl", [e])


def test_private_log_keeps_current_failure(tmp_path, monkeypatch):
    log = private_log(tmp_path, monkeypatch, T - 100)
    assert len(finish.open_incidents(log)) == 1


def test_private_log_drops_outdated_failure(tmp_path, monkeypatch):
    log = private_log(tmp_path, monkeypatch, T + 100)
    assert finish.open_incidents(log) == []


def test_plan_run_folder_from_subfolder(tmp_path, capsys, monkeypatch):
    top, sd = inline(tmp_path)
    (sd / "incidents.jsonl").write_text("", encoding="utf-8")
    sub = top / "sub"
    sub.mkdir()
    monkeypatch.chdir(sub)
    assert finish.main(["--plan", ".superlite"]) == 0
    assert OWED + utc(AT) in capsys.readouterr().out.splitlines()


def test_partial_approval_kept_as_partial(fleet_io_world):
    d = fleet_io_world.sd / "fleet" / "reports"
    d.mkdir(parents=True, exist_ok=True)
    w = {"role": "final-reviewer", "one_turn": True}
    rep, _, part = io._result(fleet_io_world.sd, "W7", w, "Verdict: APPROVED (partial)\n", "screen", "FR", d / "FR.json", d / "FR.md")
    assert part and rep["status"] == "APPROVED"
    rows = [json.loads(x) for x in (fleet_io_world.sd / "final-reviews.jsonl").read_text().splitlines()]
    assert "partial" in rows[-1]["last"]


def test_kept_partial_approval_is_not_approved(tmp_path):
    sd = _sd(tmp_path, w2=_wt(tmp_path))
    row = {"ev": "stop", "t": 1765170120000, "agent_id": "W5", "type": "fleet:superlite:final-reviewer",
           "last": "Verdict: APPROVED (partial) (collected by fleet wait)", "branch": "superlite/foo"}
    (sd / "final-reviews.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    assert compact_text.review_lines(sd)[0].startswith("final review: a superlite:final-reviewer stopped at")


@pytest.fixture
def _quiet_impl(quiet_finish_plan_folder_668):  # test_finish_plan_folder_668 quiet, autouse in the source file
    pass


_TESTS_fr1794 = {'test_approved_prints_nothing', 'test_changes_requested_named', 'test_inline_review_error_returns_empty', 'test_kept_partial_approval_is_not_approved', 'test_no_marker_silent', 'test_owed_review_named', 'test_partial_approval_kept_as_partial', 'test_plan_run_folder_from_subfolder', 'test_plan_run_unchanged', 'test_private_log_drops_outdated_failure', 'test_private_log_keeps_current_failure', 'test_remote_approval_counts', 'test_small_flow_silent'}


@pytest.fixture(autouse=True)
def _quiet(request):  # autouse for this section's tests only
    if request.function.__name__ in _TESTS_fr1794:
        request.getfixturevalue("_quiet_impl")


# --- from test_finish_inline_red_1793.py ----------------------------------------------------------------------
# #1793: finish lists the red runs an inline run cannot show.
def inline_ir1793(tmp_path):
    top, sd = repo_finish_plan_folder_668(tmp_path, "feat")
    commit_finish_plan_folder_668(top, "b.txt", "fix a")
    (top / "tests").mkdir()
    commit_finish_plan_folder_668(top, "tests/test_a.py", "add test")
    (sd / "incidents.jsonl").write_text("", encoding="utf-8")
    return top, sd


def test_inline_run_lists_missing_red(tmp_path, monkeypatch, capsys):
    top, sd = inline_ir1793(tmp_path)
    lines = run_finish(capsys, monkeypatch, top, "--plan", str(sd)).splitlines()
    i = lines.index("red runs: 1 missing")
    assert lines[i + 1].startswith("- no failing run_tests run logged since ") and "for tests/test_a.py:" in lines[i + 1]
    assert lines[i - 1].endswith("add test")


def test_incident_clears_the_line(tmp_path, monkeypatch, capsys):
    top, sd = inline_ir1793(tmp_path)
    e = {"file": "tests/test_a.py", "kind": "test-failure", "resolution": "open", "agent": "run_tests", "epoch": time.time() + 5}
    (sd / "incidents.jsonl").write_text(json.dumps(e) + "\n", encoding="utf-8")
    assert "red runs:" not in run_finish(capsys, monkeypatch, top, "--plan", str(sd))


def test_uncommitted_and_untracked_tests_count(tmp_path, monkeypatch, capsys):
    top, sd = inline_ir1793(tmp_path)
    (top / "tests" / "test_a.py").write_text("changed\n", encoding="utf-8")
    (top / "tests" / "test_new.py").write_text("new\n", encoding="utf-8")
    out = run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    assert "tests/test_a.py" in out and "tests/test_new.py" in out


def test_fixer_gap_reaches_summary(tmp_path, monkeypatch, capsys):
    top, sd = repo_finish_plan_folder_668(tmp_path, "feat")
    commit_finish_plan_folder_668(top, "b.txt", "fix a")
    d = sd / "fleet" / "reports"; d.mkdir(parents=True)
    (d / "F1.md").write_text("FIXED - x off by one\n", encoding="utf-8")
    (d / "F1.json").write_text(json.dumps({"label": "F1", "role": "fixer", "report": str(d / "F1.md")}), encoding="utf-8")
    out = run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    assert "red runs: 1 missing" in out and "- fixer F1: `FIXED - x off by one` has no `- red:` line" in out


def test_error_prints_nothing(tmp_path, monkeypatch, capsys):
    top, sd = inline_ir1793(tmp_path)
    assert finish.inline_red(sd, "nothere", sd / "incidents.jsonl") == []


def test_plan_run_unchanged_ir1793(tmp_path, monkeypatch, capsys):
    top, sd = inline_ir1793(tmp_path)
    (sd / "progress.md").write_text("- commit T1 abcdef1234 x\n", encoding="utf-8")
    assert "red runs:" not in run_finish(capsys, monkeypatch, top, "--plan", str(sd))


def test_uncommitted_inline_run_lists_missing_red(tmp_path, monkeypatch, capsys):
    top, sd = repo_finish_plan_folder_668(tmp_path)
    (top / "tests").mkdir()
    commit_finish_plan_folder_668(top, "tests/test_a.py", "add test")
    (top / "tests" / "test_a.py").write_text("changed\n", encoding="utf-8")
    (top / "tests" / "test_new.py").write_text("new\n", encoding="utf-8")
    (sd / "incidents.jsonl").write_text("", encoding="utf-8")
    lines = run_finish(capsys, monkeypatch, top, "--plan", str(sd)).splitlines()
    i = lines.index("red runs: 1 missing")
    assert "tests/test_a.py" in lines[i + 1] and "tests/test_new.py" in lines[i + 1]
    assert lines[i - 1] == "commits: 0"


def test_non_ascii_test_name_is_matched(tmp_path, monkeypatch, capsys):
    top, sd = inline_ir1793(tmp_path)
    (top / "tests" / "test_ä.py").write_text("new\n", encoding="utf-8")
    (top / "tests" / "test_a.py").write_text("x\n", encoding="utf-8")
    e = {"file": "tests/test_a.py", "kind": "test-failure", "resolution": "open", "agent": "run_tests", "epoch": time.time() + 5}
    (sd / "incidents.jsonl").write_text(json.dumps(e) + "\n", encoding="utf-8")
    assert "tests/test_ä.py" in run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    e["file"] = "tests/test_ä.py"
    e2 = dict(e, file="tests/test_a.py")
    (sd / "incidents.jsonl").write_text(json.dumps(e) + "\n" + json.dumps(e2) + "\n", encoding="utf-8")
    assert "red runs:" not in run_finish(capsys, monkeypatch, top, "--plan", str(sd))


def test_plan_run_before_first_ledger_commit_prints_no_red_gaps(tmp_path, monkeypatch, capsys):
    top, sd = inline_ir1793(tmp_path)
    (sd / "plan.md").write_text("# Plan\n\n### Task 1: x\n", encoding="utf-8")
    assert (sd / "progress.md").read_text(encoding="utf-8") == ""
    out = run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    assert "red runs:" not in out and "no failing run_tests run" not in out


@pytest.fixture
def _quiet_ir1793_impl(quiet_finish_plan_folder_668):  # test_finish_plan_folder_668 quiet, autouse in the source file
    pass


_TESTS_ir1793 = {'test_error_prints_nothing', 'test_fixer_gap_reaches_summary', 'test_incident_clears_the_line', 'test_inline_run_lists_missing_red', 'test_non_ascii_test_name_is_matched', 'test_plan_run_before_first_ledger_commit_prints_no_red_gaps', 'test_plan_run_unchanged_ir1793', 'test_uncommitted_and_untracked_tests_count', 'test_uncommitted_inline_run_lists_missing_red'}


@pytest.fixture(autouse=True)
def _quiet_ir1793(request):  # autouse for this section's tests only
    if request.function.__name__ in _TESTS_ir1793:
        request.getfixturevalue("_quiet_ir1793_impl")


# --- from test_finish_outdated_1775.py ------------------------------------------------------------------------
# finish.open_incidents leaves out a run_tests failure whose test file changed after it was logged (#1775).
T_od1775 = time.time() - 100


def setup_od1775(tmp_path, mtime, git=True, agent="run_tests"):
    if git:
        env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=env, check=True)
    test = tmp_path / "tests" / "test_a.py"
    test.parent.mkdir(parents=True)
    test.write_text("def test_x():\n    pass\n", encoding="utf-8")
    os.utime(test, (mtime, mtime))
    e = entry_finish_open_incidents(file="tests/test_a.py", line=5, kind="test-failure", context="test_x failed", agent=agent, epoch=T_od1775)
    return write_log_finish_open_incidents(tmp_path / ".superlite" / "incidents.jsonl", [e])


def test_outdated_failure_not_open(tmp_path):
    assert finish.open_incidents(setup_od1775(tmp_path, T_od1775 + 50)) == []


def test_unchanged_failure_stays_open(tmp_path):
    assert len(finish.open_incidents(setup_od1775(tmp_path, T_od1775 - 50))) == 1


def test_other_agent_stays_open(tmp_path):
    assert len(finish.open_incidents(setup_od1775(tmp_path, T_od1775 + 50, agent="T1"))) == 1


def test_outside_git_uses_state_project_of_log_folder(tmp_path):
    assert finish.open_incidents(setup_od1775(tmp_path, T_od1775 + 50, git=False)) == []


def test_outside_git_unchanged_failure_stays_open(tmp_path):
    assert len(finish.open_incidents(setup_od1775(tmp_path, T_od1775 - 50, git=False))) == 1


def test_filter_error_keeps_entries(tmp_path, monkeypatch):
    log = setup_od1775(tmp_path, T_od1775 + 50)

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(finish._pt_review(), "outdated_incidents", boom)
    assert len(finish.open_incidents(log)) == 1
