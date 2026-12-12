"""Metrics: session usage, batch cost rows, batch grade and waits, main cost, history store, experiments and their report."""
from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import sys
import time
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest
from helpers import ENTRY  # runs one packaged tool: [python, ENTRY, <tool>]

from helpers import SCRIPTS, run
from helpers.workflow import Q0, REAL, WAKE0, _fake_grade, _fake_snapshot, _root, bc, mech_plan, setup_run  # noqa: F401
from helpers.workflow import routing_plan, task, transcript
from superlite import cli
from superlite.backlog import state as backlog_state
from superlite.fleet import io as fleet_io
from superlite.metrics import cost as batch_cost, experiment as exp_l1, grade as bg, kinds as batch_waits
from superlite.metrics import main_cost as main_cost_l1, usage as metrics
from superlite.orchestrator import history, predict
from superlite.reporting import experiment as ex, main_cost, report
from superlite.workflow import assign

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


T0 = 1794520000.0
HISTORY, METRICS, BUDGET, EXPERIMENT, BUILD_PRIME, DISPATCH = "history", "metrics", "budget", "experiment", "build_prime", "dispatch"  # packaged tools
FAKE_ONLY = pytest.mark.skipif(REAL, reason="asserts numbers only the fake session_usage and batch_grade give")

def stamp(off):
    return datetime.fromtimestamp(T0 + off, timezone.utc).isoformat().replace("+00:00", "Z")

def jl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path

def entry(mid, off, output=10, details=None, text="hi", thinking=None, side=False, model="claude-opus-4-8", cmd=None):
    usage = {"input_tokens": 2, "cache_read_input_tokens": 1500,
             "cache_creation": {"ephemeral_5m_input_tokens": 250, "ephemeral_1h_input_tokens": 0}, "output_tokens": output}
    if details is not None:
        usage["output_tokens_details"] = {"thinking_tokens": details}
    content = ([{"type": "tool_use", "name": "Bash", "input": {"command": cmd}}] if cmd else [{"type": "text", "text": text}])
    content += [{"type": "thinking", "thinking": thinking}] if thinking else []
    e = {"type": "assistant", "timestamp": stamp(off), "message": {"id": mid, "model": model, "usage": usage, "content": content}}
    return {**e, "isSidechain": True} if side else e

def boundary(off, pre, uid, side=False, trigger="auto", ts=None):
    return {"type": "system", "subtype": "compact_boundary", "uuid": uid, "isSidechain": side, "timestamp": ts or stamp(off),
            "compactMetadata": {"trigger": trigger, "preTokens": pre, "postTokens": 30000}}

# --- session_usage, compactions, prices --------------------------------------------------------------------------------

def test_session_usage_dedup_thinking_sidechain_window_and_bad_lines(tmp_path):
    su = metrics.session_usage
    assert su(jl(tmp_path / "a.jsonl", [entry("m1", 0, 10), entry("m1", 1, 40), entry("m1", 2, 25)]))["tokens"]["output"] == 40
    assert su(jl(tmp_path / "b.jsonl", [entry("m1", 0, 500, details=120)]))["tokens"]["thinking"] == 120
    u = su(jl(tmp_path / "c.jsonl", [entry("m1", 0, 1, text="", thinking="x" * 350)]))
    assert u["tokens"]["thinking"] == 100 and u["tokens"]["output"] == 100  # estimated from the text
    side = jl(tmp_path / "d.jsonl", [entry("m1", 0), entry("m2", 1, side=True)])
    assert (su(side)["turns"], su(side, sidechain=True)["turns"]) == (1, 2)
    win = jl(tmp_path / "e.jsonl", [entry("a", 0), entry("b", 10), entry("b", 50), entry("c", 20), entry("d", 30)])
    assert su(win, since=T0 + 10, until=T0 + 20)["turns"] == 2 and su(win, since=T0 + 11)["turns"] == 2
    bad = tmp_path / "f.jsonl"
    bad.write_bytes(b"not json\n\xff\xfe\x80\n" + json.dumps(entry("m1", 0)).encode() + b"\n")
    assert su(bad)["turns"] == 1
    untimed = entry("a", 0)
    del untimed["timestamp"]
    p = jl(tmp_path / "g.jsonl", [untimed, entry("b", 5)])
    assert (su(p)["turns"], su(p, since=T0, until=T0 + 10)["turns"], su(p, since=T0 + 11)["turns"]) == (2, 1, 0)

def test_session_usage_totals_prices_kinds_and_missing(tmp_path):
    u = metrics.session_usage(jl(tmp_path / "t.jsonl", [entry("a", 0, 150, details=60), entry("b", 90, 150, details=60)]))
    assert u["tokens"] == {"input": 4, "cache_read": 3000, "cache_write": 500, "output": 300, "thinking": 120}
    assert (u["model"], u["wall_s"], u["first"], u["last"], u["kinds"]) == ("opus", 90.0, T0, T0 + 90, {})
    pr = metrics.load_prices()["opus"]
    assert u["cost_usd"] == round(4 * pr[0] + 3000 * pr[4] + 500 * pr[2] + 300 * pr[1], 6)
    e = entry("a", 0)
    e["message"]["usage"]["cache_creation"] = {"ephemeral_5m_input_tokens": 100, "ephemeral_1h_input_tokens": 400}
    one_h = metrics.session_usage(jl(tmp_path / "h.jsonl", [e]))
    assert one_h["cost_usd"] == round(2 * pr[0] + 1500 * pr[4] + 100 * pr[2] + 400 * pr[3] + 10 * pr[1], 6)
    k = metrics.session_usage(jl(tmp_path / "k.jsonl", [entry("a", 0), entry("b", 1)]), kind=lambda blocks: "read")
    assert k["kinds"]["read"]["turns"] == 2 and k["kinds"]["read"]["cost_usd"] == k["cost_usd"]
    gone = metrics.session_usage(tmp_path / "missing.jsonl")
    assert (gone["turns"], gone["model"], gone["wall_s"], gone["cost_usd"]) == (0, None, None, 0.0)

TWO = [entry("m1", 0), boundary(10, 367994, "u1"), entry("m2", 20), boundary(30, 150000, "u2", trigger="manual"),
       entry("m3", 40), boundary(35, 999999, "u3", side=True)]

def test_compactions_per_entry_session_and_window(tmp_path):
    c = metrics.compaction
    assert c(boundary(10, 367994, "u1")) == {"t": T0 + 10, "pre_tokens": 367994, "trigger": "auto"}
    assert c(entry("m1", 0)) is None and c({"type": "system", "subtype": "other"}) is None
    for bad in ("9", True, -5, 2.5, None):
        e = {"type": "system", "subtype": "compact_boundary", "compactMetadata": {"preTokens": bad, "trigger": 3}}
        assert c(e) == {"t": None, "pre_tokens": 0, "trigger": None}
    assert c({"type": "system", "subtype": "compact_boundary", "compactMetadata": "x"})["pre_tokens"] == 0
    p = jl(tmp_path / "t.jsonl", TWO + [boundary(10, 367994, "u1")])  # a repeated uuid counts once
    u = metrics.session_usage(p)
    assert (u["compactions"], u["pre_tokens"], u["compaction_tokens"], u["turns"]) == (2, 367994, [367994, 150000], 3)
    assert metrics.session_usage(p, sidechain=True)["pre_tokens"] == 999999
    w = metrics.session_usage(p, since=T0 + 15, until=T0 + 40)
    assert (w["compactions"], w["compaction_tokens"]) == (1, [150000])
    assert metrics.session_usage(p, since=T0 + 30, until=T0 + 30)["compactions"] == 1  # inclusive edges
    sl = tmp_path / ".superlite"
    jl(sl / "metrics.jsonl", [{"session_transcript": str(jl(tmp_path / "main.jsonl", TWO))}])
    whole = metrics.coordinator_record(sl, agents=[])
    assert (whole["scope"], whole["compactions"], whole["session"]["compactions"]) == ("session", 2, 2)
    part = metrics.coordinator_record(sl, agents=[{"first_abs": T0 + 25}])
    assert (part["scope"], part["compactions"], part["pre_tokens"], part["session"]["compactions"]) == ("run", 1, 150000, 2)

def test_report_compaction_text():
    assert report.compactions_text(None) == "" and report.compactions_text({"compactions": 0, "pre_tokens": 9}) == ""
    assert report.compactions_text({"compactions": 1, "pre_tokens": 200000}) == ", 1 compaction, largest 200.0k tokens"
    rows = [{"row": "batch", "batch": "B1", "end": "shipped", "workers_total": {"n": 0, "cost_usd": 0.0}, "grade": {"points": 0, "letter": "A"},
             "lead": {"cost_usd": 3.0, "turns": 40, "wall_s": 600.0, "blocked_wait_s": 300.0, "compactions": 2, "pre_tokens": 367994}},
            {"row": "main", "round": ["B1"], "cost_usd": 0.5, "turns": 9, "compactions": 1, "pre_tokens": 200000}]
    t = report.batches_text(rows)
    assert "lead $3.00 40 turns, 2 compactions, largest 368.0k tokens, wall 10.0 min" in t
    assert "main B1: $0.50, 9 turns, 1 compaction, largest 200.0k tokens\n" in t
    assert "compaction" not in report.batches_text([{"row": "batch", "batch": "B1", "end": "shipped", "lead": {"cost_usd": 3.0, "turns": 40}}])

def _priced(tmp_path, kind):
    msg = {"id": "m1", "model": "claude-new-9", "content": [{"type": "text", "text": "Status: DONE"}],
           "usage": {"input_tokens": 100, "output_tokens": 200, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 500}}
    tr = jl(tmp_path / "t.jsonl", [{"type": "assistant", "timestamp": "2026-10-18T10:00:00Z", "message": msg}])
    sl = tmp_path / ".superlite"
    if kind == "coordinator":
        jl(sl / "metrics.jsonl", [{"session_transcript": str(tr)}])
        return metrics.coordinator_record(sl)
    jl(sl / "metrics.jsonl", [{"ev": "launch", "t": 1_700_000_000_000, "agent_id": "a", "type": "superlite:implementer", "model": "claude-new-9",
                               "desc": "T1 slug"},
                              {"ev": "stop", "t": 1_700_000_050_000, "agent_id": "a", "type": "superlite:implementer", "transcript": str(tr),
                               "last": "Status: DONE"}])
    return {r["task"]: r for r in metrics.task_records(sl)}["T1"]

@pytest.mark.parametrize("kind", ["coordinator", "task"])
def test_unknown_model_is_priced_as_the_dearest_family_not_labelled_sonnet(tmp_path, kind):
    assert metrics.family("claude-fable-5-1") == "fable" and metrics.family("claude-mythos-5-1") == "mythos"
    prices = metrics.load_prices()
    assert prices["mythos"] == prices["fable"] and abs(prices["fable"][0] * 1e6 - 8.0) < 1e-9 and abs(prices["fable"][4] * 1e6 - 0.2) < 1e-9
    rec = _priced(tmp_path, kind)
    assert (set(rec["cost_by_model"]) if kind == "coordinator" else {rec["model"]}) == {"unknown:claude-new-9"}
    assert abs(rec["cost_usd"] - (100 * 8.0 + 200 * 40.0 + 500 * 10.0 + 1000 * 0.20) / 1e6) < 1e-6

def test_agent_records_remote_mirrors_and_sidecars(tmp_path):
    impl = "superlite:implementer"
    sd = tmp_path / "remote" / ".superlite"
    jl(sd / "metrics.jsonl", [{"ev": "launch", "agent_id": "W3", "type": impl, "desc": "T1 build", "t": 1000}])
    tr = jl(sd / "remote" / "W3" / "s.jsonl", [{"type": "assistant", "message": {
        "id": "m1", "model": "claude-sonnet-4-5", "content": [], "usage": {"input_tokens": 1000, "output_tokens": 500}}}])
    jl(sd / "remote" / "W3" / "metrics.jsonl", [{"ev": "stop", "agent_id": "W3", "type": impl, "t": 2000, "transcript": str(tr)}])
    recs = metrics.agent_records(sd)
    assert [a["agent"] for a in recs] == ["W3"] and recs[0]["complete"] and len(recs[0]["segments"]) == 1 and metrics.agents_cost(sd) > 0
    local = tmp_path / "local"
    jl(local / "metrics.jsonl", [{"ev": "launch", "agent_id": "i1", "type": impl, "desc": "T1", "t": 1000},
                                 {"ev": "stop", "agent_id": "i1", "type": impl, "t": 2000}, {"ev": "stop", "agent_id": "s1", "type": "", "t": 2100},
                                 {"ev": "stop", "agent_id": "i2", "type": impl, "t": 2000},
                                 {"ev": "launch", "agent_id": "i3", "type": "", "desc": "T3", "t": 1000}, {"ev": "stop", "agent_id": "i3", "type": "", "t": 2000}])
    recs = metrics.agent_records(local)
    assert sorted(a["agent"] for a in recs) == ["i1", "i2", "i3"] and recs[0]["segments"] == [] and metrics.agents_cost(local) == 0

# --- metrics.py task records ---------------------------------------------------------------------------------------------

def records(tmp_path, *extra):
    cp = run(METRICS, "--dir", tmp_path / ".superlite", "--json", *extra, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    return {r["task"]: r for r in json.loads(cp.out)}

def test_metrics_joins_launch_stop_splits_reused_agents_and_prices(tmp_path):
    p = mech_plan(tmp_path, 2)
    setup_run(tmp_path)
    t0 = time.monotonic()
    r = records(tmp_path, "--plan", p)
    assert time.monotonic() - t0 < 5 and set(r) == {"T1", "T2", "T9"}
    assert (r["T1"]["tool_calls"], r["T2"]["tool_calls"], r["T9"]["tool_calls"]) == (2, 1, 3)
    assert (r["T1"]["model"], r["T9"]["model"]) == ("haiku", "sonnet")
    assert (r["T9"]["status"], r["T9"]["first_time_pass"], r["T1"]["status"], r["T1"]["first_time_pass"]) == ("BLOCKED", False, "DONE", True)
    assert r["T9"]["tokens"]["in"] == 400 and r["T9"]["tokens"]["cache_read"] == 4000 and r["T9"]["duration_s"] == 40.0
    assert abs(r["T9"]["cost_usd"] - (400 * 2 + 800 * 10 + 4000 * 0.1 + 2000 * 2.5) / 1e6) < 1e-6
    for k in ("agent", "dispatches", "start_s", "end_s", "tokens", "cost_usd", "rework_s", "done_s"):
        assert k in r["T1"]

def test_metrics_stop_before_launch_and_missing_file(tmp_path):
    sl = tmp_path / ".superlite"
    jl(sl / "metrics.jsonl", [{"ev": "stop", "t": 1_700_000_000_000, "agent_id": "a", "type": "superlite:implementer", "transcript": "",
                               "last": "Status: DONE"},
                              {"ev": "launch", "t": 1_700_000_000_400, "agent_id": "a", "type": "superlite:implementer", "model": "sonnet",
                               "desc": "T1 x"}])
    (r,) = records(tmp_path).values()
    assert r["duration_s"] >= 0 and r["start_s"] == 0.0 and r["end_s"] >= r["start_s"]
    cp = run(METRICS, "--dir", tmp_path, "--json", cwd=tmp_path)
    assert cp.out.strip() == "[]" and "no metrics.jsonl" in cp.err and ".superlite folder itself" in cp.err

# --- critical_chain_s (#1964): one longest dependency path by summed duration_s, null on a gap ------------------------

def _chain_plan(tmp_path, edges=(("T1", "T2"), ("T2", "T3"))):
    from superlite.core import plan as core_plan
    return core_plan.Plan.load(str(routing_plan(tmp_path, [task(f"T{i}", False, 1) for i in (1, 2, 3)], list(edges))))

def test_critical_chain_sums_the_chain_and_is_null_when_a_middle_task_has_no_duration(tmp_path):
    pl = _chain_plan(tmp_path)
    rows = [{"task": "T1", "duration_s": 10.0}, {"task": "T2", "duration_s": None}, {"task": "T3", "duration_s": 30.0}]
    none = {"critical_chain_s": None, "critical_chain": None}
    assert metrics.critical_chain(rows, pl) == none
    assert metrics.critical_chain([rows[0], rows[2]], pl) == none  # T2 never ran
    rows[1]["duration_s"] = 20.0
    assert metrics.critical_chain(rows, pl) == {"critical_chain_s": 60.0, "critical_chain": ["T1", "T2", "T3"]}
    assert metrics.critical_chain(rows, None) == none

def test_critical_chain_takes_one_path_with_a_stable_tie_break_and_null_without_a_graph(tmp_path):
    pl = _chain_plan(tmp_path, (("T1", "T3"), ("T2", "T3")))
    rows = [{"task": "T1", "duration_s": 10.0}, {"task": "T2", "duration_s": 10.0}, {"task": "T3", "duration_s": 5.0}]
    assert metrics.critical_chain(rows, pl) == {"critical_chain_s": 15.0, "critical_chain": ["T1", "T3"]}
    rows[1]["duration_s"] = 12.5
    assert metrics.critical_chain(rows, pl) == {"critical_chain_s": 17.5, "critical_chain": ["T2", "T3"]}

def test_critical_chain_counts_every_planned_task_and_is_null_only_on_a_gap_or_a_bad_graph(tmp_path):
    from superlite.core import plan as core_plan
    rows = [{"task": "T1", "duration_s": 10.0}, {"task": "T2", "duration_s": 25.0}, {"task": "T3", "duration_s": 5.0}]
    loose = _chain_plan(tmp_path, ())  # a taskgraph block without edges: every task a one-task chain
    assert metrics.critical_chain(rows, loose) == {"critical_chain_s": 25.0, "critical_chain": ["T2"]}
    bare = tmp_path / "bare.md"  # no taskgraph block at all: the same
    bare.write_text("# Plan\n**Goal:** x.\n\n" + "".join(task(f"T{i}", False, 1) for i in (1, 2, 3)), encoding="utf-8")
    pl = core_plan.Plan.load(str(bare))
    assert metrics.critical_chain(rows, pl) == {"critical_chain_s": 25.0, "critical_chain": ["T2"]}
    assert metrics.critical_chain(rows[:2], pl)["critical_chain_s"] is None  # T3 is planned but never ran
    cyc = core_plan.Plan.load(str(routing_plan(tmp_path, [task(f"T{i}", False, 1) for i in (1, 2, 3)], [("T1", "T2"), ("T2", "T1")], name="cyc.md")))  # parse_taskgraph refuses the cycle
    assert metrics.critical_chain(rows, cyc) == {"critical_chain_s": None, "critical_chain": None}

def test_metrics_json_all_plan_emits_critical_chain_and_keeps_the_task_rows(tmp_path):
    p = routing_plan(tmp_path, [task(f"T{i}", False, 1) for i in (1, 2, 3)], [("T1", "T2"), ("T2", "T3")])
    sl = tmp_path / ".superlite"
    t0 = 1_700_000_000_000
    def ran(tid, start, stop):
        return [{"ev": "launch", "t": t0 + start, "agent_id": tid, "type": "superlite:implementer", "model": "sonnet", "desc": f"{tid} x"},
                {"ev": "stop", "t": t0 + stop, "agent_id": tid, "type": "superlite:implementer", "transcript": "", "last": "Status: DONE"}]
    jl(sl / "metrics.jsonl", ran("T1", 0, 10_000) + ran("T3", 30_000, 60_000))
    out = json.loads(run(METRICS, "--dir", sl, "--json", "--all", "--plan", p, cwd=tmp_path).out)
    assert out["critical_chain_s"] is None and out["critical_chain"] is None and [r["task"] for r in out["tasks"]] == ["T1", "T3"]
    bare = json.loads(run(METRICS, "--dir", sl, "--json", "--plan", p, cwd=tmp_path).out)
    assert isinstance(bare, list) and bare == out["tasks"] and "on_critical_path" in bare[0]
    jl(sl / "metrics.jsonl", ran("T1", 0, 10_000) + ran("T2", 10_000, 30_000) + ran("T3", 30_000, 60_000))
    out = json.loads(run(METRICS, "--dir", sl, "--json", "--all", "--plan", p, cwd=tmp_path).out)
    assert (out["critical_chain_s"], out["critical_chain"]) == (60.0, ["T1", "T2", "T3"])
    assert json.loads(run(METRICS, "--dir", sl, "--json", "--all", cwd=tmp_path).out)["critical_chain_s"] is None  # no plan

def _main_transcript(path, turns, ctx=1000, text="x"):
    rows = []
    for i in range(turns):
        rows.append({"type": "assistant", "timestamp": f"2026-10-18T10:00:{i % 60:02d}Z",
                     "message": {"id": f"c{i}", "model": "claude-opus-5-5", "content": [{"type": "text", "text": text}],
                                 "usage": {"input_tokens": 10, "output_tokens": 100, "cache_read_input_tokens": ctx,
                                           "cache_creation_input_tokens": 50}}})
        rows.append(dict(rows[-1]))
    jl(path, rows)

def _session_run(tmp_path, turns=4, ctx=1000):
    proj = tmp_path / "proj"
    _main_transcript(proj / "sess.jsonl", turns, ctx)
    agent = proj / "sess" / "subagents" / "agent-a.jsonl"
    agent.parent.mkdir(parents=True)
    transcript(agent, [("Implement T1 slug", [("Bash", "")], "Status: DONE")])
    sl = tmp_path / ".superlite"
    jl(sl / "metrics.jsonl", [{"ev": "launch", "t": 1_700_000_000_000, "agent_id": "a", "type": "superlite:implementer", "model": "sonnet",
                               "desc": "T1 slug"},
                              {"ev": "stop", "t": 1_700_000_050_000, "agent_id": "a", "type": "superlite:implementer", "transcript": str(agent),
                               "last": "Status: DONE"}])
    return sl

def test_coordinator_record_reconcile_and_budget_hint(tmp_path):
    sl = _session_run(tmp_path, turns=4)
    mine = json.loads(run(METRICS, "--dir", sl, "--json", "--all", cwd=tmp_path).out)
    co = mine["coordinator"]
    assert (co["turns"], co["context_peak"], co["context_median"], co["tokens"]["in"], set(co["cost_by_model"])) == (4, 1060, 1060, 40, {"opus"})
    assert abs(co["cost_usd"] - (40 * 4 + 400 * 20 + 4000 * 0.2 + 200 * 5) / 1e6) < 1e-6
    assert "coordinator 4 turns" in run(METRICS, "--dir", sl, cwd=tmp_path).out
    total = co["cost_usd"] + sum(t["cost_usd"] for t in mine["tasks"])
    log = jl(tmp_path / "stream.jsonl", [{"type": "result", "total_cost_usd": round(total * 1.03, 6)}])
    rc = json.loads(run(METRICS, "--dir", sl, "--reconcile", log, cwd=tmp_path).out)
    assert rc["higher"] == "stream" and abs(rc["diff_pct"]) < 4 and abs(rc["metrics_usd"] - total) < 1e-5
    big = tmp_path / "big"
    sl_big = _session_run(big, turns=40, ctx=80_000)
    p = mech_plan(big, 1)
    p.write_text(p.read_text(encoding="utf-8").replace("**Goal:** x.", "**Goal:** x.\n**Budget-usd:** 50"), encoding="utf-8")
    out = run(BUDGET, "--plan", p, "--dir", sl_big, cwd=big).out
    assert "coordinator $" in out and "| agents $" in out and "of $50 cap" in out and "40 turns, median context 80k" in out
    assert "HINT" not in run(BUDGET, "--plan", p, "--dir", sl, cwd=tmp_path).out
    small = tmp_path / "s"
    small.mkdir()
    _main_transcript(small / "s.jsonl", 1, text="y" * 3500)
    jl(small / ".superlite" / "metrics.jsonl", [{"ev": "launch", "t": 1, "agent_id": "z", "type": "x", "model": "sonnet", "desc": "T1",
                                                 "session_transcript": str(small / "s.jsonl")}])
    assert json.loads(run(METRICS, "--dir", small / ".superlite", "--json", "--all", cwd=small).out)["coordinator"]["tokens"]["out"] >= 1000

def test_golden_real_capture_log(tmp_path):
    """A real hook log: the stop line precedes the launch line; timing comes from the agent transcript."""
    from _fixtures import FIXTURES
    fix = FIXTURES / "capture_real"
    (tmp_path / "agent.jsonl").write_bytes((fix / "agent.jsonl").read_bytes())
    text = (fix / "metrics.jsonl").read_text(encoding="utf-8").replace("@TRANSCRIPT@", (tmp_path / "agent.jsonl").as_posix())
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "metrics.jsonl").write_text(text, encoding="utf-8")
    (r,) = records(tmp_path).values()
    assert (r["task"], r["model"], r["tool_calls"], r["start_s"]) == ("T1", "sonnet", 1, 0.0)
    assert (r["tokens"]["in"], r["tokens"]["out"], r["tokens"]["cache_read"], r["tokens"]["cache_write"]) == (4, 53, 19809, 21784)

class Tr:
    """A subagent transcript with SubagentHandback reports (#90) and coordinator messages (#93)."""
    COORD = "The coordinator sent a message while you were working:\n"

    def __init__(self, model="claude-sonnet-5-5", offset_s=0):
        self.model, self.rows, self.n, self.offset = model, [], 0, offset_s

    def _ts(self):
        s = self.offset + len(self.rows) * 5
        return f"2026-11-03T{16 + s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}.000Z"

    def user(self, text, coord=False):
        self.rows.append({"type": "user", "timestamp": self._ts(), "message": {"role": "user", "content": (self.COORD if coord else "") + text}})
        return self

    def text(self, text):
        self.n += 1
        self.rows.append({"type": "assistant", "timestamp": self._ts(), "message": {
            "role": "assistant", "id": f"msg{self.n}", "model": self.model, "content": [{"type": "text", "text": text}],
            "usage": {"input_tokens": 10, "output_tokens": 50, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 200}}})
        return self

    def tool(self, name, inp=None):
        self.n += 1
        self.rows.append({"type": "assistant", "timestamp": self._ts(), "message": {
            "role": "assistant", "id": f"msg{self.n}", "model": self.model,
            "content": [{"type": "tool_use", "id": f"tu{self.n}", "name": name, "input": inp or {"command": "x"}}],
            "usage": {"input_tokens": 10, "output_tokens": 50, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 200}}})
        self.rows.append({"type": "user", "timestamp": self._ts(), "message": {
            "role": "user", "content": [{"type": "tool_result", "tool_use_id": f"tu{self.n}", "content": "ok"}]}})
        return self

    def handback(self, message):
        return self.tool("SubagentHandback", {"message": message})

    def blob(self, message):  # a request-log replay of an earlier handback: not an assistant turn
        self.rows.append({"type": "api-request-blob", "message": {"content": [
            {"type": "tool_use", "id": "replay", "name": "SubagentHandback", "input": {"message": message}}]}})
        return self

    def primed(self):
        return self.user("Read /work/app/.superlite/prime.md, then reply READY").handback("READY")

def agents(tmp_path, specs):
    """specs: (agent id, type, launch desc, Tr) in launch order -> {task: row}."""
    rows, t0 = [], 1_793_724_780_000
    for i, (aid, typ, desc, tr) in enumerate(specs):
        path = jl(tmp_path / f"{aid}.jsonl", tr.rows)
        rows += [{"ev": "launch", "t": t0 + i, "agent_id": aid, "type": typ, "model": "claude-sonnet-5-5", "desc": desc},
                 {"ev": "stop", "t": t0 + 900_000 + i, "agent_id": aid, "type": typ, "transcript": str(path), "last": ""}]
    jl(tmp_path / ".superlite" / "metrics.jsonl", rows)
    return records(tmp_path)

IMPL = "superlite:implementer"

def test_status_comes_from_the_handback_not_trailing_text(tmp_path):
    blocked = "T6 area keywords. Status: BLOCKED (red step not observed)."
    t6 = (Tr().primed().user("Task T6 area keywords.", True).tool("Edit").handback(blocked)
          .user("T6 retry: the blocker was the half-written file of task T9. Continue T6 exactly as specified.", True)
          .blob(blocked).tool("Bash").handback("T6 area keywords. Status: DONE_WITH_CONCERNS.\nConcern: the patterns compile on each call.")
          .user("[SYSTEM NOTIFICATION - NOT USER INPUT]").text("T6 was already delivered with DONE, nothing pending."))
    t1 = Tr().primed().user("Task T1 value format.\n\nSUPERLITE=/work/superlite", True).blob("READY").tool("Read").text("ok").handback("Status: DONE")
    r = agents(tmp_path, [("a1", IMPL, "Implementer for T1", t1), ("b1", IMPL + "-haiku", "Haiku implementer for T6", t6)])
    assert (r["T1"]["status"], r["T1"]["first_time_pass"]) == ("DONE", True)
    assert (r["T6"]["status"], r["T6"]["first_time_pass"], r["T6"]["dispatches"]) == ("DONE_WITH_CONCERNS", False, 1)

@pytest.mark.parametrize("report, want", [("T4 gallery: DONE\nFiles changed: a.swift", ("DONE", True)),
                                          ("T4: DONE_WITH_CONCERNS\n\nFiles changed: a.swift", ("DONE_WITH_CONCERNS", True)),
                                          ("READY. I read prime.md.\nNothing is DONE yet.", (None, None)),
                                          ("Status: BLOCKED\nT4 could not be done: half-written.", ("BLOCKED", False))])
def test_an_unlabelled_upper_case_first_line_status_counts(tmp_path, report, want):
    r = agents(tmp_path, [("c1", IMPL, "Implementer for T4", Tr().primed().user("Task T4 (full task block below).", True).tool("Edit").handback(report))])
    assert (r["T4"]["status"], r["T4"]["first_time_pass"]) == want

def test_a_handover_opens_the_next_task_and_cues_count_only_at_a_line_start(tmp_path):
    tr = (Tr().primed().user("Task T1 value format.", True).tool("Bash").handback("Status: DONE")
          .user("T1 recorded, thanks. Next: Task T2 bar chart model options.", True).tool("Bash").handback("Status: DONE_WITH_CONCERNS")
          .user("T2 recorded. Next: Task T3 view (consumes T4's scales).", True).tool("Bash").handback("Status: BLOCKED")
          .user("Relevance 0-10 for T7 (files, consumes)? Reply `score: N - reason`", True).handback("score: 2 - T7 is elsewhere")
          .user("T3 recorded, thanks.", True).text("Noted."))
    r = agents(tmp_path, [("a1", IMPL, "Implementer for T1", tr)])
    assert {t: (r[t]["status"], r[t]["dispatches"]) for t in r} == {"T1": ("DONE", 1), "T2": ("DONE_WITH_CONCERNS", 1), "T3": ("BLOCKED", 1)}

def batch(heading, report):
    return Tr().primed().user(heading + "\nSUPERLITE=/work/superlite", True).tool("Read").tool("Edit").tool("Bash").text("Both pass.").handback(report)

BATCHES = [("## Tasks T11 check-ins model, then T8 daily card parity (consumes T4's store, in this order)",
            "T11: DONE\nFiles: a.swift\n\nT8: DONE_WITH_CONCERNS\nConcern: reads twice.", {"T11": "DONE", "T8": "DONE_WITH_CONCERNS"}),
           ("## Batch: T4 line chart scales, then T5 line chart view and legend", "T4: DONE. T5: DONE_WITH_CONCERNS.",
            {"T4": "DONE", "T5": "DONE_WITH_CONCERNS"}),
           ("## Tasks T13 mood trend model, then T12 mood heat model (in this order)", "Status: DONE\n\nBoth suites pass.",
            {"T13": "DONE", "T12": "DONE"})]

@pytest.mark.parametrize("heading,report,want", BATCHES, ids=["sections", "one-line", "overall"])
def test_a_batch_gives_each_task_its_status_and_an_even_share_in_order(tmp_path, heading, report, want):
    first, second = list(want)
    (tmp_path / "control").mkdir()
    whole = agents(tmp_path / "control", [("c1", IMPL, "Implementer", batch(f"Task {first} alone.", report))])[first]
    r = agents(tmp_path, [("a1", IMPL, f"Implementer for {first}", batch(heading, report))])  # a hinted prime joins the batch
    assert {t: r[t]["status"] for t in r} == want and (r[first]["dispatches"], r[second]["dispatches"]) == (1, 1)
    a, b = r[first], r[second]
    for k in ("in", "out", "cache_read", "cache_write"):
        assert a["tokens"][k] + b["tokens"][k] == whole["tokens"][k] and abs(a["tokens"][k] - b["tokens"][k]) <= 1
    assert a["cost_usd"] + b["cost_usd"] == pytest.approx(whole["cost_usd"], abs=1e-5) and a["tool_calls"] + b["tool_calls"] == whole["tool_calls"]
    assert a["end_s"] <= b["start_s"]

def test_final_build_by_time_and_reviewers_versus_fixers(tmp_path):
    early = Tr(offset_s=0).primed().user("Task T5 line chart view.", True).tool("Bash").handback("Status: BLOCKED")
    late = Tr(offset_s=1200).primed().user("Task T5 line chart view (retry after T4).", True).tool("Bash").handback("Status: DONE")
    r = agents(tmp_path / "a", [("b9", IMPL, "Implementer for T5", early), ("a1", IMPL, "Implementer for T5 (retry)", late)])
    assert (r["T5"]["status"], r["T5"]["agent"], r["T5"]["dispatches"], r["T5"]["first_time_pass"]) == ("DONE", "a1", 2, False)
    impl = Tr().primed().user("Task T1 value format.", True).tool("Edit").handback("Status: DONE")
    review = Tr(offset_s=1200).user("Package review: shared layers (tasks T1).").tool("Read").handback("Verdict: approved. F-T1-1 fixed.")
    r = agents(tmp_path / "b", [("a1", IMPL, "Implementer for T1", impl), ("r1", "superlite:package-reviewer", "Package review + fixes T1", review)])
    assert (r["T1"]["dispatches"], r["T1"]["rework_dispatches"], r["T1"]["first_time_pass"], r["T1"]["agent"]) == (1, 0, True, "a1")
    fix = Tr(offset_s=1200).user("Fix-only brief. Finding F-T1-1, owning task T1.").tool("Edit").handback("Status: DONE")
    r = agents(tmp_path / "c", [("a1", IMPL, "Implementer for T1", impl), ("f1", "superlite:fixer-sonnet", "Final review fixes T1", fix)])
    assert (r["T1"]["rework_dispatches"], r["T1"]["first_time_pass"]) == (1, False)

def _plan_ids(tmp_path, ids):
    body = "".join(f"### {t} task · Complexity 3 · Est. context 30k\n**Owns:** src/pkg/{t.lower()}.py\n**Est. time:** 2 min\n\n" for t in ids)
    p = tmp_path / "plan.md"
    p.write_text("# Plan\n**Goal:** x.\n\n```mermaid\n%% taskgraph\nflowchart LR\n```\n\n" + body, encoding="utf-8")
    return p

def _fleet_rows(tmp_path, workers):
    rows = []
    for wid, acct, tid in workers:
        tp = jl(tmp_path / acct / "projects" / "p" / f"{wid.lower()}.jsonl", [
            {"type": "user", "timestamp": "2026-11-09T10:00:00Z", "message": {"role": "user", "content": f'\n<pasted_content id="fe26">\n# Task {tid}'}},
            *[{"type": "assistant", "timestamp": f"2026-11-09T10:0{s}:10Z", "message": {
                "id": f"{wid}{s}", "model": "claude-sonnet-4-5", "content": [{"type": "text", "text": "Status: DONE"}],
                "usage": {"input_tokens": 100, "output_tokens": 200}}} for s in (0, 1)]])
        rows += [{"ev": "launch", "t": 1_700_000_000_000, "agent_id": wid, "type": "fleet:superlite:implementer", "desc": f"fleet worker {acct}"},
                 {"ev": "stop", "t": 1_700_000_100_000, "agent_id": wid, "type": "fleet:superlite:implementer", "transcript": str(tp)}]
    return rows

def test_plan_task_ids_beyond_t_n(tmp_path):
    assert metrics.id_re({"D1", "UI3a"}).findall("D1 and UI3a then T4, not W3 or UTF8") == ["D1", "UI3a", "T4"]
    assert metrics.id_re().findall("D1 T4 T12b") == ["T4", "T12b"]
    h = metrics.handover
    assert h('\n<pasted_content id="fe26">\n# Task F1\nPLAN=/x/p.md', metrics.id_re({"D1", "F1"})) == ["F1"]
    assert h("# Task F1", metrics.TID) is None and h("W3: next one", metrics.id_re({"D1"})) is None
    assert h("Tasks P1 P2 (after D0)", metrics.id_re({"P1", "P2", "D0"})) == ["P1", "P2"] and h("T4's tests. Task T5") == ["T5"]
    p = _plan_ids(tmp_path, ["D0", "D1", "F1", "P1"])
    jl(tmp_path / ".superlite" / "metrics.jsonl", _fleet_rows(tmp_path, [("W5", "acct1", "F1"), ("W6", "acct2", "D1")]))
    rows = {r["task"]: r for r in metrics.task_records(tmp_path / ".superlite", p)}
    assert {"D1", "F1"} <= set(rows) and "W5" not in rows and all(rows[t]["cost_usd"] > 0 for t in ("D1", "F1"))
    assert "F1" not in {r["task"] for r in metrics.task_records(tmp_path / ".superlite")}  # without the plan only T<n> ids
    assert len(history.run_rows(p, tmp_path / ".superlite")) == 2

# --- batch cost rows -----------------------------------------------------------------------------------------------------

def _stop(name, wid="W3"):
    return {"ev": "stop", "t": 1000, "agent_id": wid, "transcript": f"/x/{name}.jsonl"}

MARK = {"workers": {"implementer": {"n": 2, "tokens": {"input": 0, "cache_read": 0, "cache_write": 0, "output": 50, "thinking": 0},
                                    "cost_usd": 0.4}},
        "tests": {"full": 1, "full_min": 2.0, "fast": 3, "fast_min": 0.5}, "quality": dict(Q0, tasks=2)}

def _wt(tmp_path, marker):
    jl(tmp_path / "wt" / ".superlite" / "x", [])
    (tmp_path / "wt" / ".superlite" / "marker.json").write_text(json.dumps(marker))
    return tmp_path / "wt"

@FAKE_ONLY
def test_batch_row_snapshot_lead_sum_effort_and_no_paths(bc, tmp_path, monkeypatch):
    root = _root(tmp_path)
    snap = root / ".superlite" / "backlog" / "B1.snapshot.json"
    jl(snap, [])
    snap.write_text(json.dumps(MARK))
    row = bc.build_row(root, {"id": "B1", "lead": "W3", "worktree": str(tmp_path / "gone")}, "shipped")
    assert (row["workers_total"]["n"], row["workers_total"]["cost_usd"], row["tests"]["full"], row["grade"]["tasks"]) == (2, 0.4, 1, 2)
    snap.write_text(json.dumps({**MARK, "workers": {}}))
    wt = _wt(tmp_path, MARK)
    row = bc.build_row(root, {"id": "B1", "lead": "W3", "worktree": str(wt)}, "parked")  # a live worktree wins and is saved
    assert row["workers_total"]["n"] == 2 and json.loads(snap.read_text())["workers"]["implementer"]["n"] == 2
    assert bc.save_snapshot(root, "B1", wt) == snap and bc.save_snapshot(root, "B1", tmp_path / "nope") is None
    walk = json.dumps(row)
    assert not re.search(r'"/', walk)
    r2 = _root(tmp_path / "two", [_stop("a1"), _stop("a1"), _stop("b1"), _stop("child"), _stop("z", "W9")], argv=["claude", "--effort", "high"])
    monkeypatch.setattr(bc.fleet_store, "own_stop", lambda rec, worker: "child" not in rec["transcript"])
    lead = bc.build_row(r2, {"id": "B1", "lead": "W3"}, "shipped")["lead"]
    assert (lead["turns"], lead["tokens"]["thinking"], lead["wall_s"], lead["blocked_wait_s"], lead["wakeups"]["report"]) == (5, 50, 60.0, 10.0, 2)
    assert (lead["kinds"]["wait"]["turns"], lead["model"], lead["effort"]) == (5, "opus", "high")
    assert bc.build_row(root, {"id": "B1", "lead": "W3"}, "shipped")["lead"]["effort"] is None

@FAKE_ONLY
def test_batch_lead_counts_only_its_worktree_transcripts(bc, tmp_path):
    wt, other = tmp_path / "wt", tmp_path / "other-wt"
    stops = [{"ev": "stop", "t": 1, "agent_id": "W2", "transcript": f"/x/{bc.fleet_store.project_dir(wt)}/a1.jsonl"},
             {"ev": "stop", "t": 2, "agent_id": "W2", "transcript": f"/x/{bc.fleet_store.project_dir(other)}/b1.jsonl"}]
    sd = tmp_path / "main" / ".superlite"
    jl(sd / "metrics.jsonl", stops)
    (sd / "fleet.json").write_text(json.dumps({"workers": {}}))
    assert bc.build_row(tmp_path / "main", {"id": "B1", "lead": "W2", "worktree": str(wt)}, "shipped")["lead"]["turns"] == 2

@FAKE_ONLY
def test_batch_row_sums_every_lead_and_report_names_them(bc, tmp_path, monkeypatch):
    def usage(path, **k):
        turns, model = (2, "opus") if "a" in os.path.basename(str(path)) else (3, "sonnet")
        return {"turns": turns, "model": model, "tokens": {"input": turns, "cache_read": 0, "cache_write": 0, "output": 0, "thinking": 0},
                "cost_usd": 0.01 * turns, "first": 1.0, "last": 31.0, "wall_s": 30.0, "kinds": {}}
    monkeypatch.setattr(metrics, "session_usage", usage)
    monkeypatch.setattr(bc.fleet_store, "own_stop", lambda rec, worker: True)
    root = tmp_path / "main"
    jl(root / ".superlite" / "metrics.jsonl", [{"ev": "stop", "t": 1, "agent_id": "W1", "transcript": "/x/a1.jsonl"},
                                               {"ev": "stop", "t": 2, "agent_id": "W4", "transcript": "/x/b1.jsonl"}])
    (root / ".superlite" / "fleet.json").write_text(json.dumps({"workers": {"W1": {"role": "lead"}, "W4": {"role": "lead"}}}))
    leads = [{"id": "W1", "phase": "plan", "model": "rec-a"}, {"id": "W4", "phase": "build", "model": "rec-b"}]
    row = bc.build_row(root, {"id": "B1", "lead": "W4", "leads": leads}, "shipped")
    assert row["lead"]["turns"] == 5 and row["lead"]["cost_usd"] == pytest.approx(0.05)
    assert [x["model"] for x in row["leads"]] == ["opus", "sonnet"] and row["leads"][1]["phase"] == "build"
    text = report.batches_text([row])
    assert "leads: plan opus $" in text and ", build sonnet $" in text
    one = bc.build_row(root, {"id": "B2", "lead": "W1"}, "shipped")
    assert one["leads"][0]["phase"] == "single" and "leads:" not in report.batches_text([one])
    assert bc.build_row(root, {"id": "B1", "lead": "W9", "leads": [{"id": "W9", "phase": "build", "model": "rec-z"}]},
                        "shipped")["leads"][0]["model"] == "rec-z"

def test_batch_cost_record_rows_and_never_raises(bc, tmp_path):
    root = _root(tmp_path)
    assert bc.record(root, {"lead": "W3"}, "parked") is None and not bc.costs_path(root).exists()
    assert bc.read_rows(tmp_path / "missing") == []
    r = bc.record(root, {"id": "B1", "issues": [7], "lead": "W3", "pr": 9, "version": "1.0.1"}, "shipped")
    assert (r["batch"], r["row"], r["end"], r["v"], r["issues"]) == ("B1", "batch", "shipped", 1, [7])
    bc.costs_path(root).open("a").write("not json\n[1]\n")
    bc.record(root, {"id": "B2"}, "parked")
    assert [x["batch"] for x in bc.read_rows(root)] == ["B1", "B2"] and bc.costs_path(root) == root / ".superlite" / "batch-costs.jsonl"

@pytest.mark.parametrize("assignment, batch_in, want", [
    (lambda root, b: {"experiment": "e1", "arm": "cheap"}, {"run_config": "cheap-1a2b3c4d"}, ("cheap-1a2b3c4d", "e1", "cheap")),
    (lambda root, b: None, {"run_config": "cheap-1a2b3c4d"}, ("cheap-1a2b3c4d", None, None)),
    (lambda root, b: None, {}, ("default", None, None)),
    (lambda root, b: 1 / 0, {"run_config": "cheap-1a2b3c4d"}, ("cheap-1a2b3c4d", None, None))])
def test_batch_row_carries_config_experiment_and_arm(tmp_path, monkeypatch, assignment, batch_in, want):
    monkeypatch.setattr(exp_l1, "assignment", assignment, raising=False)
    row = batch_cost.build_row(tmp_path, {"id": "B5", **batch_in}, "shipped")
    assert (row["config"], row["experiment"], row["arm"], row["batch"]) == (*want, "B5")

@pytest.fixture
def bcr(monkeypatch):
    """batch_cost with fake waits and grade and the real session_usage."""
    monkeypatch.setattr(batch_cost, "batch_waits", types.SimpleNamespace(
        lead_kind=lambda blocks: "wait", waits=lambda p: {"wakeups": dict(WAKE0), "blocked_wait_s": 0.0}))
    monkeypatch.setattr(batch_cost, "batch_grade", types.SimpleNamespace(snapshot=_fake_snapshot, grade=_fake_grade))
    return batch_cost

def test_batch_row_leads_count_and_sum_compactions(bcr, tmp_path):
    def root(base, stops):
        sd = base / "main" / ".superlite"
        jl(sd / "metrics.jsonl", [{"ev": "stop", "t": 1000, "agent_id": wid, "transcript": str(p)} for wid, p in stops])
        (sd / "fleet.json").write_text(json.dumps({"workers": {"W3": {"role": "lead"}, "W4": {"role": "lead"}}}))
        return base / "main"
    a = jl(tmp_path / "t" / "a.jsonl", TWO)
    b = jl(tmp_path / "t" / "b.jsonl", [entry("n1", 100), boundary(110, 400000, "v1")])
    row = bcr.build_row(root(tmp_path, [("W3", a)]), {"id": "B1", "lead": "W3"}, "shipped")
    assert (row["lead"]["compactions"], row["leads"][0]["pre_tokens"]) == (2, 367994)
    two = {"id": "B1", "lead": "W4", "leads": [{"id": "W3", "phase": "plan"}, {"id": "W4", "phase": "build"}]}
    row = bcr.build_row(root(tmp_path / "x", [("W3", a), ("W4", b)]), two, "shipped")
    assert (row["lead"]["compactions"], row["lead"]["pre_tokens"]) == (3, 400000)
    assert [(x["compactions"], x["pre_tokens"]) for x in row["leads"]] == [(2, 367994), (1, 400000)]

# --- batch grade and waits -----------------------------------------------------------------------------------------------

def _rep(sd, name, **kw):
    jl(sd / "fleet" / "reports" / f"{name}.json", [])
    (sd / "fleet" / "reports" / f"{name}.json").write_text(json.dumps(kw), encoding="utf-8")

def test_grade_workers_from_type_and_lead_is_no_worker(tmp_path, monkeypatch):
    def fake(path, since=None, until=None, kind=None, prices=None, sidechain=False):
        n = int(Path(path).stem.split("-")[-1]) if Path(path).exists() else 0
        return {"tokens": {"input": n, "cache_read": 10 * n, "cache_write": 0, "output": 5 * n, "thinking": 0}, "cost_usd": n / 1000}
    monkeypatch.setattr(metrics, "session_usage", fake, raising=False)
    sd = tmp_path / ".superlite"
    t1, t2 = jl(tmp_path / "a-1.jsonl", []), jl(tmp_path / "b-2.jsonl", [])
    (sd / "fleet.json").parent.mkdir(parents=True)
    (sd / "fleet.json").write_text(json.dumps({"workers": {"w1": {"role": "lead"}}}))
    jl(sd / "metrics.jsonl", [{"ev": "stop", "t": 2, "agent_id": "a", "type": "fleet:superlite:fixer-sonnet-high", "transcript": str(t1)},
                              {"ev": "stop", "t": 2, "agent_id": "b", "type": "superlite:implementer-haiku", "transcript": str(t2)},
                              {"ev": "launch", "t": 1, "agent_id": "w3", "type": "lead"}])
    w = bg.workers(sd)
    assert set(w) == {"fixer", "implementer"} and w["fixer"]["tokens"]["input"] == 1 and w["implementer"]["cost_usd"] == 0.002

def test_grade_quality_from_reports(tmp_path):
    sd = tmp_path / ".superlite"
    _rep(sd, "a", role="implementer", label="T1,T3", status="DONE", findings=5)
    _rep(sd, "b", role="package-reviewer", label="review-T1,T3", status="DONE", findings=2)
    _rep(sd, "b2", role="package-reviewer", label="review-T4", findings=[{"a": 1}, {"b": 2}])
    _rep(sd, "FR10", role="final-reviewer", label="FR10", status="APPROVED", findings=7)
    _rep(sd, "FR2", role="reviewer", label="FR2", status="CHANGES_REQUESTED")
    _rep(sd, "d", role="fixer", label="F-T1-1", status="DONE", findings=3)
    _rep(sd, "e", label="layer-headless", status="DONE", findings=4)
    _rep(sd, "T5", role="implementer", label="T5", status="DONE_WITH_CONCERNS")
    (sd / "fleet" / "reports" / "T9.json").write_text("{nope")
    q = bg.quality(sd)
    assert (q["package_findings"], q["tasks"], q["first_time_pass"], q["fixer_rounds"], q["final_rounds"]) == (4, 3, 2, 1, 2)
    assert q["final_verdicts"] == ["CHANGES_REQUESTED", "APPROVED"]

def test_grade_points_letters_and_empty_snapshot():
    q = {"tasks": 3, "first_time_pass": 2, "package_findings": 1, "final_rounds": 2, "final_verdicts": ["CHANGES_REQUESTED", "APPROVED"],
         "fixer_rounds": 2}
    g = bg.grade(q, {"ship_runs": 1, "ship_waits": 3, "questions": 1})
    assert (g["points"], g["letter"], g["ship_reruns"], g["ci_red"]) == (7, "C", 1, 0)
    assert (bg.grade({}, {})["letter"], bg.grade({}, {"ship_reds": 1})["letter"], bg.grade({"tasks": 9, "first_time_pass": 0}, {})["letter"]) == ("A", "B", "D")
    assert bg.snapshot("/missing") == {"workers": {}, "tests": {"full": 0, "full_min": 0.0, "fast": 0, "fast_min": 0.0}, "quality": dict(Q0)}

def _git(cwd, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=cwd, check=True, capture_output=True,
                   env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})

def test_grade_test_runs_and_workers_read_live_archived_and_main_archive(tmp_path):
    sd = tmp_path / "sd"
    jl(sd / "test-summary.json", [])
    (sd / "test-summary.json").write_text(json.dumps({"mode": "full", "seconds": 600}))  # the copy is skipped
    (sd / "test-summary-x.json").write_text("{nope")
    (sd / "test-summary-20261112T110000-2-b.json").write_text(json.dumps({"mode": "fast", "seconds": 30}))
    jl(sd / "runs" / "20261112-101500" / "x", [])
    (sd / "runs" / "20261112-101500" / "test-summary-20261112T100000-1-a.json").write_text(json.dumps({"mode": "full", "seconds": 120}))
    assert bg.test_runs(sd) == {"full": 1, "full_min": 2.0, "fast": 1, "fast_min": 0.5}
    tr = jl(tmp_path / "w1.jsonl", [{"type": "assistant", "isSidechain": True, "message": {"id": "m1", "model": "claude-sonnet-4-5", "usage": {
        "input_tokens": 4, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 200, "output_tokens": 50}}}])
    text = [{"ev": "launch", "t": 1, "agent_id": "W1", "type": "fleet:superlite:implementer"},
            {"ev": "stop", "t": 2, "agent_id": "W1", "type": "fleet:superlite:implementer", "transcript": str(tr)}]
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W1": {"role": "implementer"}}}))
    jl(sd / "metrics.jsonl", text)
    for n in ("20261112-101500", "20261112-111500"):
        jl(sd / "runs" / n / "metrics.jsonl", text)
    w = bg.workers(sd)
    assert (w["implementer"]["tokens"]["cache_read"], w["implementer"]["n"]) == (1000, 1) and w["implementer"]["cost_usd"] > 0
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q")
    _git(main, "commit", "-q", "--allow-empty", "-m", "x")
    _git(main, "worktree", "add", "-q", str(tmp_path / "wt"))
    arch = main / ".superlite" / "runs" / "20261112-101500"
    jl(arch / "metrics.jsonl", text)
    (arch / "run.json").write_text(json.dumps({"worktree": str((tmp_path / "wt").resolve())}))
    (arch / "test-summary-20261110T100000-0-a.json").write_text(json.dumps({"mode": "full", "seconds": 120}))
    (tmp_path / "wt" / ".superlite").mkdir()
    (tmp_path / "wt" / ".superlite" / "fleet.json").write_text(json.dumps({"workers": {"W1": {"role": "implementer"}}}))
    assert bg.test_runs(tmp_path / "wt" / ".superlite")["full"] == 1 and bg.workers(tmp_path / "wt" / ".superlite")["implementer"]["n"] == 1
    assert bg.test_runs(main / ".superlite" / "backlog" / "missing-worktree")["full"] == 0

def bash(cmd, uid="u1"):
    return {"type": "tool_use", "id": uid, "name": "Bash", "input": {"command": cmd}}

@pytest.mark.parametrize("blocks, kind", [
    ([bash("/x/sl fleet wait --timeout 540000 --plan .superlite")], "wait"), ([bash("/x/sl backlog ship B1 lock x --wait")], "wait"),
    ([bash("/x/sl run_tests --wait /p")], "wait"), ([bash("sl fleet spawn --role final-reviewer --brief b.md --wait")], "wait"),
    ([{"type": "tool_use", "name": "Read", "input": {"file_path": "/x/a.py"}}], "read"), ([bash("git status")], "read"),
    ([bash("cd /x && grep -n foo a.py")], "read"), ([bash("cd /x; sed -n 1,9p a.py")], "read"), ([bash("D=/x; ls $D | head")], "read"),
    ([{"type": "text", "text": "Status: DONE"}], "text"), ([bash("/x/sl run_tests --fast a.py")], "test"), ([bash("maxapp ship")], "ship"),
    ([bash("/x/sl fleet spawn --role w --brief b.md")], "dispatch"), ([{"type": "tool_use", "name": "Agent", "input": {}}], "dispatch"),
    ([bash("/x/scripts/sl plan x")], "sl"), ([bash("SL=/x/sl; P=p.md; $SL commit_task T1 --plan $P")], "sl"),
    ([{"type": "tool_use", "name": "Edit", "input": {}}], "edit"), ([{"type": "tool_use", "name": "Skill", "input": {}}], "skill"),
    ([bash("make")], "other"), ([bash("cd /x && python3 - <<'EOF'")], "other"),
    ([{"type": "text", "text": "x"}, bash("cat a"), {"type": "tool_use", "name": "Edit", "input": {}}], "edit")])
def test_lead_turn_kinds(blocks, kind):
    assert batch_waits.lead_kind(blocks) == kind

def test_main_turn_kinds():
    m = batch_waits.main_kind
    assert (m([bash("/x/sl backlog plan --github")]), m([{"type": "tool_use", "name": "Read", "input": {}}]), m([])) == ("plan", "other", "text")

def _use(off, block):
    return {"type": "assistant", "timestamp": stamp(off), "message": {"id": "m" + block["id"], "content": [block]}}

def _res(off, uid, text):
    return {"type": "user", "timestamp": stamp(off), "message": {"content": [{"type": "tool_result", "tool_use_id": uid,
                                                                               "content": [{"type": "text", "text": text}]}]}}

def _say(off, text, **extra):
    return {"type": "user", "timestamp": stamp(off), "message": {"content": [{"type": "text", "text": text}]}, **extra}

ZERO = {"report": 0, "busy": 0, "timeout": 0, "test_wait": 0, "lock": 0, "prompt": 0}

@pytest.mark.parametrize("rows, wakeups, blocked", [
    ([_say(0, "brief"), _use(10, bash("/x/sl fleet wait", "a")), _res(310, "a", "W1 T1 DONE\n"), _use(320, bash("sl fleet wait", "b")),
      _res(380, "b", "TIMEOUT W2\n"), _use(390, bash("/x/sl run_tests --wait /p", "c")), _res(450, "c", "ok"), _say(500, "please continue")],
     {"report": 1, "timeout": 1, "test_wait": 1, "prompt": 1}, 420.0),
    ([_use(0, bash("sl fleet wait", "a")), _res(5, "a", "note\nBUSY W2 T3\n")], {"busy": 1}, 5.0),
    ([_use(0, bash("sl fleet wait", "a")), _res(5, "a", "W1 T1 DONE\nTIMEOUT W2\n")], {"timeout": 1}, 5.0),
    ([_use(0, bash("sl fleet wait", "a")), _use(3, bash("sl fleet wait", "a")), _res(10, "a", "W1 T1 DONE")], {"report": 1}, 10.0),
    ([_use(0, bash("sl backlog ship B1 lock x --wait", "a")), _res(7, "a", "ok")], {"lock": 1}, 7.0),
    ([_say(0, "the brief"), _say(1, "meta", isMeta=True), _say(2, "<system-reminder>x"), _say(3, "real follow-up")], {"prompt": 1}, 0.0),
    ([_use(10, bash("sl fleet wait", "a")), _res(5, "a", "W1 T1 DONE")], {"report": 1}, 0.0)],
    ids=["example", "busy", "timeout-wins", "repeated-id", "lock", "brief-no-prompt", "negative-clamped"])
def test_lead_wakeups_and_blocked_time(tmp_path, rows, wakeups, blocked):
    assert batch_waits.waits(jl(tmp_path / "lead.jsonl", rows)) == {"wakeups": {**ZERO, **wakeups}, "blocked_wait_s": blocked}
    assert batch_waits.waits(tmp_path / "missing.jsonl") == {"wakeups": ZERO, "blocked_wait_s": 0.0}

# --- main cost -------------------------------------------------------------------------------------------------------------

@pytest.fixture
def mc(monkeypatch):
    """main_cost with fake batch_waits and batch_cost."""
    def costs_path(root):
        return Path(root) / ".superlite" / "batch-costs.jsonl"

    def read_rows(root):
        p = costs_path(root)
        return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []

    def kind(blocks):
        cmd = next(((b.get("input") or {}).get("command", "") for b in blocks if b.get("type") == "tool_use"), None)
        return "text" if cmd is None else "plan" if "plan" in cmd else "wait" if "wait" in cmd else "other"
    monkeypatch.setattr(main_cost_l1, "batch_waits", types.SimpleNamespace(main_kind=kind))
    monkeypatch.setattr(main_cost_l1, "batch_cost", types.SimpleNamespace(costs_path=costs_path, read_rows=read_rows))
    return main_cost

def session(cfg, root, sid="abc", extra=()):
    rows = [entry("m1", 0, 30, cmd="sl backlog plan", model="claude-sonnet-4-5"), entry("m2", 20, 30, cmd="sl backlog wait"),
            entry("m3", 40, 30, cmd="sl backlog wait"), *extra]
    return jl(Path(cfg) / "projects" / fleet_io.project_dir(root) / f"{sid}.jsonl", rows)

@pytest.fixture
def mroot(tmp_path):
    (tmp_path / "repo" / ".superlite").mkdir(parents=True)
    (tmp_path / "cfg").mkdir()
    return tmp_path / "repo", {"CLAUDE_CONFIG_DIR": str(tmp_path / "cfg")}

def seed(root, **kw):
    d = backlog_state.default()
    d.update(kw)
    backlog_state.path(root).write_text(json.dumps(d))

def test_main_transcript_and_session_noting(mc, mroot, tmp_path):
    root, env = mroot
    p = session(env["CLAUDE_CONFIG_DIR"], root)
    assert mc.main_transcript(root, "abc", env) == p and mc.main_transcript(root, "gone", env) is None
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real)
    linked = session(env["CLAUDE_CONFIG_DIR"], real.resolve())
    assert mc.main_transcript(tmp_path / "link", "abc", env) == linked
    seed(root)
    assert mc.note_session(root, env) is None and "main_sessions" not in backlog_state.load(backlog_state.path(root))
    assert mc.note_session(root, {**env, "SUPERLITE_SESSION_ID": "abc", "SUPERLITE_FLEET_WORKER": "W2"}) is None
    e = {**env, "SUPERLITE_SESSION_ID": "abc"}
    assert mc.note_session(root, e) == "abc" and mc.note_session(root, e) == "abc"
    sess = backlog_state.load(backlog_state.path(root))["main_sessions"]
    assert [s["id"] for s in sess] == ["abc"] and isinstance(sess[0]["t"], float)
    assert mc.note_session(root, {**env, "CLAUDE_CODE_SESSION_ID": "zzz"}) == "zzz"

def test_main_row_sums_windows_and_writes_once_per_round(mc, mroot, tmp_path):
    root, env = mroot
    cfg = env["CLAUDE_CONFIG_DIR"]
    session(cfg, root, extra=[boundary(10, 200000, "w1"), boundary(30, 250000, "w2")])
    row = mc.main_row(root, {"round": ["B1", "B2"], "main_sessions": [{"id": "abc", "t": 1.0}, {"id": "gone", "t": 2.0}]}, now=T0 + 100, env=env)
    assert (row["row"], row["v"], row["round"], row["sessions"], row["unmeasured"]) == ("main", 1, ["B1", "B2"], ["abc", "gone"], ["gone"])
    assert (row["windows"], row["turns"], row["wall_s"], row["compactions"], row["pre_tokens"]) == ({"abc": [None, T0 + 100]}, 3, 40.0, 2, 250000)
    assert (row["tokens"]["input"], row["tokens"]["cache_read"], row["tokens"]["output"]) == (6, 4500, 90)
    assert (row["kinds"]["plan"]["turns"], row["kinds"]["wait"]["turns"]) == (1, 2) and row["cost_usd"] > 0
    seed(root, round=["B1"], main_sessions=[{"id": "abc", "t": 1.0}])
    first = mc.record_main(root, env)
    assert first["windows"]["abc"][0] is None and mc.record_main(root, env) is None
    session(cfg, root, extra=[entry("m4", 10**9, cmd="sl backlog plan")])
    seed(root, round=["B2"], main_sessions=[{"id": "abc", "t": 1.0}])
    assert mc.record_main(root, env)["windows"]["abc"][0] == first["windows"]["abc"][1]  # starts at the previous main row
    assert mc.record_main(tmp_path / "nowhere", env) is None

# --- history -------------------------------------------------------------------------------------------------------------

def hrow(task="T1", run_id="r1", dur=90.0, tin=100, tout=200, model="sonnet", day="2026-11-14", language="python", **kw):
    return {"v": 1, "date": day, "run": run_id, "source": "run", "language": language, "task": task, "kind": "mechanical", "loc": 40,
            "components": 1, "tests": "fast", "band": "mechanical/le60/fast", "tier": "sonnet", "model": model, "duration_s": dur,
            "tokens": {"in": tin, "out": tout, "cache_read": 0, "cache_write": 0}, "cost_usd": 0.05, "first_time_pass": True, "pred_min": 1.5, **kw}

def lines(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]

def test_history_row_key_and_unique_rows():
    a = hrow(run_id="20261114-101500", pred_min=1.5, slack_min=0.0, critical_path=True)
    b = hrow(run_id="20261114-101742", pred_min=2.25, slack_min=3.0, critical_path=False, experiment="x", run_config="c")
    assert history.row_key(a) == history.row_key(b)
    for other in (hrow(task="T2"), hrow(dur=91.0), hrow(tin=101), hrow(tout=201), hrow(model="haiku"), hrow(day="2026-11-15"), hrow(language="swift")):
        assert history.row_key(other) != history.row_key(a)
    assert len({history.row_key(r) for r in ({}, {"task": "T1", "tokens": None}, {"task": "T1", "tokens": [1, 2]},
                                             {"task": "T1", "duration_s": {"x": 1}})}) == 3
    a1, b1, a2, c = hrow("T1", "r1"), hrow("T2"), hrow("T1", "r2", pred_min=9.0), hrow("T3")
    assert history.unique_rows([a1, b1, a2, c]) == [a1, b1, c] and history.unique_rows([]) == []

def test_record_run_dedupes_per_run_and_per_file(tmp_path, monkeypatch):
    home, sl = tmp_path / "home", tmp_path / ".superlite"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    sl.mkdir()
    batches = iter([[hrow("T1", "r7")], [hrow("T1", "r7", dur=150.0), hrow("T2", "r7")], [hrow("T1", "r8")]])
    monkeypatch.setattr(history, "run_rows", lambda plan_path, sl_dir=".superlite", run_id=None: next(batches))
    history.record_run("plan.md", sl, "r7")
    assert [r["task"] for r in history.record_run("plan.md", sl, "r7")] == ["T2"]  # a task its run recorded is skipped
    for f in (home / "history.jsonl", sl / "history.jsonl"):
        assert [(r["task"], r["duration_s"]) for r in lines(f)] == [("T1", 90.0), ("T2", 90.0)]
    assert json.loads((home / "stats.json").read_text())["rows"] == 2
    assert history.record_run("plan.md", sl) == []  # an equal content key from another run id counts once

def test_history_from_another_language_does_not_block_and_global_holds_once(tmp_path, monkeypatch):
    home, sl = tmp_path / "home", tmp_path / ".superlite"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    jl(home / "history.jsonl", [hrow("T1", "20261114-101500", dur=300.0, language="go"), hrow("T2", "20261114-101500")])
    sl.mkdir()
    batches = iter([[hrow("T1", "20261114-101500"), hrow("T2", "20261114-101742")]])
    monkeypatch.setattr(history, "run_rows", lambda plan_path, sl_dir=".superlite", run_id=None: next(batches))
    assert len(history.record_run("plan.md", sl)) == 2
    assert [(r["language"], r["task"]) for r in lines(home / "history.jsonl")] == [("go", "T1"), ("python", "T2"), ("python", "T1")]
    assert [r["task"] for r in lines(sl / "history.jsonl")] == ["T1", "T2"]

def test_duplicate_history_gives_the_deduped_stats_and_one_predictor_row(tmp_path, monkeypatch):
    clean = [hrow("T1", dur=60.0), hrow("T2", dur=200.0, first_time_pass=False, tier="haiku", model="haiku"),
             hrow("T3", dur=95.0, band="design/le150/fast", kind="design", loc=120)]
    jl(tmp_path / "dup" / "history.jsonl", clean[:2] + [dict(clean[0], run="r1b", pred_min=7.0), clean[2], dict(clean[1], run="r1b")])
    jl(tmp_path / "clean" / "history.jsonl", clean)
    assert history.read_rows(tmp_path / "dup" / "history.jsonl") == clean and len(lines(tmp_path / "dup" / "history.jsonl")) == 5
    for name in ("dup", "clean"):
        monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / name))
        assert run(HISTORY, "derive", cwd=tmp_path).returncode == 0
    a, b = ({k: v for k, v in json.loads((tmp_path / n / "stats.json").read_text()).items() if k != "updated"} for n in ("dup", "clean"))
    assert a == b and a["rows"] == 3
    importlib.reload(predict)
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("SUPERLITE_HISTORY_MIN", "31")
    shipped = predict.load_coef()
    rows = [{"v": 1, "run": f"r{i}", "task": f"T{i}", "kind": "mechanical", "loc": 40 + 10 * (i % 8), "components": 1, "tests": "fast",
             "tier": "haiku", "model": "haiku", "duration_s": 60.0 + i, "cost_usd": 0.02, "first_time_pass": True,
             "band": "mechanical/le60/fast", "source": "run"} for i in range(31)]
    jl(home / "history.jsonl", rows[:30] + [dict(r, run=r["run"] + "b") for r in rows[:30]])
    coef = predict.load_coef()
    assert coef.pop("cost_calibration")["haiku"]["rows"] == 30 and coef == shipped  # 30 distinct: under the minimum, no refit
    jl(home / "history.jsonl", rows + [dict(r, run=r["run"] + "b") for r in rows[:30]])
    assert predict.load_coef()["fit"]["n"] == 31

def test_predict_refits_only_with_enough_rows(tmp_path, monkeypatch):
    importlib.reload(predict)
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    shipped = predict.load_coef()
    assert "source" not in (shipped.get("fit") or {})
    row = {"kind": "mechanical", "components": 1, "tests": "fast", "tier": "haiku", "model": "haiku", "cost_usd": 0.02, "first_time_pass": True,
           "band": "mechanical/le60/fast", "source": "run"}
    jl(home / "history.jsonl", [dict(row, run=f"r{i}", task=f"T{i}", loc=60, duration_s=60.0 + i) for i in range(10)])
    assert predict.load_coef() == shipped
    jl(home / "history.jsonl", [dict(row, run=f"r{i}", task=f"T{i}", loc=40 + 10 * (i % 8), duration_s=60.0 + i) for i in range(40)])
    fitted = predict.load_coef()
    assert (fitted["fit"]["source"], fitted["fit"]["n"]) == ("history", 40) and fitted["time"] != shipped["time"] and predict.load_coef() == fitted
    assert predict.load_coef(str(SCRIPTS.parent / "config" / "predictor.json")) == shipped  # an explicit path is never replaced

def test_history_write_stats_read_import_and_run_config(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    p = mech_plan(tmp_path, 2)
    (tmp_path / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    sl = setup_run(tmp_path)
    assert history.run_rows(p, sl)[0]["run_config"] is None
    (sl / "run-config.json").write_text("{")
    assert all(r["run_config"] is None for r in history.run_rows(p, sl))
    (sl / "run-config.json").write_text(json.dumps({"id": "lean-1a2b3c4d"}))
    assert all(r["run_config"] == "lean-1a2b3c4d" for r in history.run_rows(p, sl))
    cp = run(HISTORY, "write", "--plan", p, "--dir", sl, "--run", "r1", cwd=tmp_path)
    assert cp.returncode == 0 and "history: 3 rows appended" in cp.out, cp.both
    assert "history: 0 rows appended" in run(HISTORY, "write", "--plan", p, "--dir", sl, "--run", "r2", cwd=tmp_path).out
    by = {r["task"]: r for r in lines(home / "history.jsonl")}
    assert (by["T1"]["language"], by["T1"]["run"], by["T1"]["kind"], by["T1"]["tier"], by["T9"]["tier"]) == ("python", "r1", "mechanical", "haiku", "sonnet")
    assert by["T9"]["critical_path"] is True and by["T1"]["slack_min"] > 0 and by["T9"]["first_time_pass"] is False and by["T1"]["experiment"] is None
    assert not {"prompt", "code", "text"} & set(by["T1"])
    stats = json.loads((home / "stats.json").read_text())
    assert stats["bands"]["mechanical/le60/fast"]["n"] == 2 and stats["tiers"]["sonnet"]["ftp_rate"] == 0.0
    assert (sl / "history.jsonl").is_file() and (sl / "stats.json").is_file()
    assert len(run(HISTORY, "read", "--n", "2", cwd=tmp_path).out.splitlines()) == 2
    run(HISTORY, "derive", cwd=tmp_path)
    assert {k: v for k, v in json.loads((home / "stats.json").read_text()).items() if k != "updated"} == \
        {k: v for k, v in stats.items() if k != "updated"}
    f = tmp_path / "combo-superlite-w9.json"
    f.write_text(json.dumps({"tasks": [
        {"task": "T1", "kind": "mechanical", "loc": 50, "components": 1, "tests": "fast", "model": "haiku", "tier_planned": "haiku",
         "duration_s": 60.0, "cost_usd": 0.02, "first_time_pass": True, "slack_s": 120.0},
        {"task": "T2", "kind": "design", "loc": 300, "components": 3, "tests": "slow", "model": "sonnet", "duration_s": 100.0, "first_time_pass": False}]}))
    imp = tmp_path / "imp"
    monkeypatch.setenv("SUPERLITE_HOME", str(imp))
    assert "imported 2 rows" in run(HISTORY, "import", f, cwd=tmp_path).out and "imported 0 rows" in run(HISTORY, "import", f, cwd=tmp_path).out
    row = lines(imp / "history.jsonl")[0]
    assert (row["source"], row["slack_min"], row["tier"]) == ("import", 2.0, "haiku")
    assert json.loads((imp / "stats.json").read_text())["bands"]["design/le300/slow"]["ftp_rate"] == 0.0

@pytest.mark.parametrize("marker, is_dir, lang", [("Package.swift", False, "swift"), ("App.xcodeproj", True, "swift"),
                                                  ("App.xcworkspace", True, "swift"), ("pyproject.toml", False, "python"),
                                                  ("App.csproj", False, "csharp"), ("README.md", False, "unknown")])
def test_detect_language(tmp_path, marker, is_dir, lang):
    (tmp_path / marker).mkdir() if is_dir else (tmp_path / marker).write_text("")
    assert history.detect_language(tmp_path) == lang

def test_xcode_app_with_local_packages_is_swift(tmp_path):
    (tmp_path / "pix-app.xcodeproj").mkdir()
    (tmp_path / "Packages" / "Core").mkdir(parents=True)
    (tmp_path / "Packages" / "Core" / "Package.swift").write_text("")
    assert history.detect_language(tmp_path) == "swift"

def test_budget_line_cap_changed_summaries_and_late_path(tmp_path, monkeypatch):
    p = mech_plan(tmp_path, 2)
    text = p.read_text(encoding="utf-8").replace("**Goal:** x.", "**Goal:** x.\n**Target-min:** 1\n**Budget-usd:** 0.001\n")
    p.write_text(text, encoding="utf-8")
    sl = setup_run(tmp_path)
    args = (BUDGET, "--plan", p, "--dir", sl)
    out = run(*args, cwd=tmp_path).out
    assert out.startswith("budget: coordinator") and "of $0.001 cap" in out and "OVER CAP: paused: spent $" in out and "least cap to finish $" in out
    j = json.loads(run(*args, "--json", cwd=tmp_path).out)
    assert (j["state"], j["cap_usd"], j["target_min"]) == ("over", 0.001, 1.0)
    p.write_text(text.replace("0.001", "100"), encoding="utf-8")
    assert "OVER CAP" not in (ok := run(*args, cwd=tmp_path).out) and "WARN" not in ok
    assert run(*args, "--changed", cwd=tmp_path).out.startswith("budget:") and run(*args, "--changed", cwd=tmp_path).out == ""
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "cli")  # the interactive CLI arms the agent_summary timer
    on = run(*args, cwd=tmp_path).out
    assert "SUMMARIES ON" in on and "CLAUDE_CODE_FORK_SUBAGENT=0" in on
    for value in ("0", "false"):
        monkeypatch.setenv("CLAUDE_CODE_FORK_SUBAGENT", value)
        assert "SUMMARIES ON" not in run(*args, cwd=tmp_path).out
    monkeypatch.delenv("CLAUDE_CODE_FORK_SUBAGENT")
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "sdk-cli")
    assert json.loads(run(*args, "--json", cwd=tmp_path).out)["summaries"] is None
    late = routing_plan(tmp_path / "late" if (tmp_path / "late").mkdir() is None else tmp_path,
                        [task("T1", False, 5, "pkg.t1.f(x: int) -> int"), task("T2", True, 1.5, "pkg.t2.f(x: int) -> int", "pkg.t1.f(x: int) -> int"),
                         task("T3", True, 1.5, "pkg.t3.f(x: int) -> int"), task("T4", False, 3, "pkg.t4.f(x: int) -> int")], [("T1", "T2")])
    late.write_text(late.read_text().replace("**Goal:** x.", "**Goal:** x.\n**Target-min:** 0.5"))
    out = run(BUDGET, "--plan", late, "--dir", setup_run(tmp_path / "late"), cwd=tmp_path / "late").out
    assert "LATE: critical path" in out and "T4" in out.split("LATE:")[1]

def test_finish_records_the_run_and_reports_projected_vs_actual(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    p = mech_plan(tmp_path, 2)
    sl = setup_run(tmp_path)
    (sl / "progress.md").write_text("# Progress ledger\n", encoding="utf-8")
    cp = run("finish", "--ledger", sl / "progress.md", "--log", sl / "i.jsonl", "--plan", p, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert "history: 3 rows appended" in cp.out and cp.out.count("build report (projected -> actual)") == 1
    assert "takeaway:" in cp.out and "Full report:" in cp.out and "biggest miss" in cp.out and (sl / "report.md").is_file()
    assert (home / "history.jsonl").is_file() and (home / "stats.json").is_file()

# --- experiments ------------------------------------------------------------------------------------------------------------

def equal_plan(d, n):
    body = "".join(f"### T{i} task t{i} · Complexity 2 · Est. context 15k\n**Owns:** src/pkg/t{i}.py, tests/test_t{i}.py\n**Est. time:** 10 min\n"
                   f"**Components:** 1\n**LOC owned:** 100\n**Tests:** fast\n\n" for i in range(1, n + 1))
    return routing_plan(d, [body], [])

def arm(home, min_tasks=8):
    cp = run(EXPERIMENT, "set", "--id", "53-old-settings", "--prime", "full", "--batch", "1", "--min-tasks", min_tasks, "--runs", 1)
    assert cp.returncode == 0, cp.both
    return json.loads((home / "experiment.json").read_text())

def prime(d, p, *extra):
    cp = run(BUILD_PRIME, "--plan", p, "--out", d / "prime.md", *extra, cwd=d)
    assert cp.returncode == 0, cp.both
    return cp, (d / "prime.md").read_text(encoding="utf-8")

def project(tmp_path, name, n):
    (tmp_path / name).mkdir()
    return tmp_path / name, equal_plan(tmp_path / name, n)

def pool(d, agents):
    (d / "pool.json").write_text(json.dumps({"agents": agents}))
    return d / "pool.json"

FULL_ONLY = "**LOC owned:** 100"  # in the full prime (the whole plan), not in the slim one

def test_experiment_set_show_clear_and_claim(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    exp = arm(home)
    assert {k: exp[k] for k in ("id", "prime", "batch", "min_tasks", "runs_left")} == \
        {"id": "53-old-settings", "prime": "full", "batch": 1, "min_tasks": 8, "runs_left": 1}
    assert json.loads(run(EXPERIMENT, "show").out)["id"] == "53-old-settings"
    assert run(EXPERIMENT, "clear").returncode == 0 and not (home / "experiment.json").exists() and run(EXPERIMENT, "show").out.strip() == ""
    left = lambda: json.loads((home / "experiment.json").read_text())["runs_left"]  # noqa: E731
    d, p = project(tmp_path, "big", 8)
    assert FULL_ONLY not in prime(d, p)[1]  # control: no experiment, slim prime
    arm(home)
    small, sp = project(tmp_path, "small", 5)
    cp, text = prime(small, sp)
    assert FULL_ONLY not in text and "53-old-settings" not in cp.err and left() == 1
    _, slim = prime(d, p, "--prime", "slim")  # an explicit prime never claims
    assert FULL_ONLY not in slim and left() == 1
    running, rp = project(tmp_path, "running", 9)
    pool(running, [{"id": "a1", "tasks": ["T1"], "tier": "sonnet"}])  # a run that already dispatched does not claim
    assert FULL_ONLY not in prime(running, rp)[1] and left() == 1
    pool(d, [])  # an empty pool has not dispatched yet
    cp, full = prime(d, p)
    assert FULL_ONLY in full and "53-old-settings" in cp.err and left() == 0
    claim = json.loads((d / "experiment.json").read_text())
    assert (claim["id"], claim["prime"], claim["batch"], claim["plan"]) == ("53-old-settings", "full", 1, str(p.resolve()))
    pool(d, [{"id": "a1", "tasks": ["T1"], "tier": "sonnet"}])
    assert FULL_ONLY in prime(d, p)[1]  # the claiming run keeps its claim, also after dispatching
    other, op = project(tmp_path, "second", 9)
    assert FULL_ONLY not in prime(other, op)[1] and not (other / "experiment.json").exists()

def test_experiment_claim_is_once_and_dispatches_one_task_per_agent(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))

    def lead_lines(d, p):
        cp = run(DISPATCH, "--plan", p, "--pool", pool(d, []), "--ledger", d / "l.md", cwd=d)
        assert cp.returncode == 0, cp.both
        return [ln.split()[0] for ln in cp.out.splitlines() if ln.startswith("T")]
    d0, p0 = project(tmp_path, "control", 8)
    assert any("," in t for t in lead_lines(d0, p0))  # the defaults batch these tasks
    arm(home)
    dirs = [project(tmp_path, f"p{i}", 8) for i in range(4)]
    procs = [subprocess.Popen([sys.executable, str(ENTRY), BUILD_PRIME, "--plan", str(p), "--out", str(d / "prime.md")], cwd=d,
                              env=dict(os.environ, PYTHONIOENCODING="utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE) for d, p in dirs]
    assert all(pr.wait(timeout=120) == 0 for pr in procs)
    claimed = [d for d, _ in dirs if (d / "experiment.json").exists()]
    assert len(claimed) == 1
    d, p = next((d, p) for d, p in dirs if d == claimed[0])
    solo = lead_lines(d, p)
    assert solo and not any("," in t for t in solo)
    (d / "other.md").write_text(p.read_text())  # the claim names plan.md only
    assert any("," in t for t in lead_lines(d, d / "other.md"))
    sl = d / ".superlite"
    mech = mech_plan(d, 2, name="m.md")
    setup_run(d)
    (sl / "experiment.json").write_text(json.dumps({"id": "53-old-settings", "plan": str(mech.resolve()), "prime": "full", "batch": 1}))
    assert run(HISTORY, "write", "--plan", mech, "--dir", sl, "--run", "r1", cwd=d).returncode == 0
    assert {(r["run"], r["experiment"]) for r in lines(home / "history.jsonl")} == {("r1", "53-old-settings")}

@pytest.fixture
def xroot(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    (tmp_path / "proj" / ".superlite").mkdir(parents=True)
    return tmp_path / "proj"

def configs(root, **cfgs):
    (root / ".superlite" / "run-configs.json").write_text(json.dumps({"configs": cfgs}))

def xcli(root, capsys, *argv):
    rc = ex.main([argv[0], "--root", str(root), *argv[1:]] if argv[0] in ("set", "next", "report") else list(argv))
    cap = capsys.readouterr()
    return rc, cap.out, cap.err

def store(root):
    return json.loads((root / ".superlite" / "experiments.json").read_text())

def setup_cheap(root, capsys, batches="4"):
    configs(root, cheap={"lead": {"model": "sonnet"}})
    rc, _, err = xcli(root, capsys, "set", "--id", "e1", "--arms", "default,cheap", "--batches", batches, "--seed", "7")
    assert rc == 0, err
    return store(root)["experiments"]["e1"]

@pytest.mark.parametrize("cfgs, args, needles", [
    ({"two": {"lead": {"model": "sonnet", "effort": "low"}}}, ("default,two",), ("lead.effort", "lead.model", "--force")),
    ({"same": {}}, ("default,same",), ("same config",)), ({}, ("default,nope",), ("nope",)),
    ({"cheap": {"lead": {"model": "sonnet"}}}, ("default,cheap", "--prime", "full"), ("error:",))])
def test_arms_set_refusals(xroot, capsys, cfgs, args, needles):
    configs(xroot, **cfgs)
    rc, _, err = xcli(xroot, capsys, "set", "--id", "e1", "--arms", *args)
    assert rc == 2 and all(n in err for n in needles) and not (xroot / ".superlite" / "experiments.json").exists()

def test_arms_set_force_corrupt_store_active_and_reused_ids(xroot, capsys):
    configs(xroot, two={"lead": {"model": "sonnet", "effort": "low"}}, cheap={"lead": {"model": "sonnet"}})
    p = xroot / ".superlite" / "experiments.json"
    p.write_text("[")
    rc, _, err = xcli(xroot, capsys, "set", "--id", "e1", "--arms", "default,cheap")
    assert rc == 2 and err.startswith("error:") and "experiments.json" in err and p.read_text() == "["
    p.unlink()
    assert xcli(xroot, capsys, "set", "--id", "e0", "--arms", "default,two", "--force", "--batches", "1")[0] == 0
    assert store(xroot)["experiments"]["e0"]["factor"] == ["lead.effort", "lead.model"]
    rc, _, err = xcli(xroot, capsys, "set", "--id", "e2", "--arms", "default,cheap")
    assert rc == 2 and "e0" in err  # a second active experiment
    xcli(xroot, capsys, "next", "--batch", "B1")
    assert store(xroot)["active"] is None
    rc, _, err = xcli(xroot, capsys, "set", "--id", "e0", "--arms", "default,cheap")
    assert rc == 2 and "e0" in err  # a reused id

def test_arms_alternate_assign_and_end(xroot, capsys):
    e = setup_cheap(xroot, capsys)
    assert (store(xroot)["active"], e["factor"], len(e["order"]), e["margin"], e["min_per_arm"]) == ("e1", ["lead.model"], 4, 10.0, 5)
    assert e["order"][0] != e["order"][1] and e["order"][0] == e["order"][2] and e["configs"]["cheap"].startswith("cheap-")
    for i in range(1, 5):
        rc, out, _ = xcli(xroot, capsys, "next", "--batch", f"B{i}")
        arm_i = e["order"][i - 1]
        assert rc == 0 and f"B{i} arm={arm_i}: sl backlog start B{i} --config {arm_i}" in out
        assert ("experiment e1: all 4 batches assigned; ended" in out) == (i == 4)
    rc, out, _ = xcli(xroot, capsys, "next", "--batch", "B4")
    assert f"B4 arm={e['order'][3]}:" in out and "no active experiment" not in out  # the same batch again gets its arm
    assert "no active experiment" in xcli(xroot, capsys, "next", "--batch", "B5")[1] and store(xroot)["active"] is None
    assert ex.assignment(xroot, "B3") == {"experiment": "e1", "arm": e["order"][2]} and ex.assignment(xroot, "B9") is None
    assert ex.assign(xroot, "B9") is None and ex.load_arms(xroot, "e1")["id"] == "e1" and ex.load_arms(xroot, "zz") is None

def test_arms_seed_and_config_diff(xroot):
    firsts = set()
    for seed in range(20):
        r = xroot / f"s{seed}"
        (r / ".superlite").mkdir(parents=True)
        configs(r, cheap={"lead": {"model": "sonnet"}})
        firsts.add(ex.set_arms(r, "e", ["default", "cheap"], seed=seed)["order"][0])
    assert firsts == {"default", "cheap"}
    orders = []
    for name in ("r1", "r2"):
        (xroot / name / ".superlite").mkdir(parents=True)
        configs(xroot / name, cheap={"lead": {"model": "sonnet"}})
        orders.append(ex.set_arms(xroot / name, "f", ["default", "cheap"], seed=3)["order"])
    assert orders[0] == orders[1]
    assert ex.assign(xroot / "r1", "B12") == {"experiment": "f", "arm": orders[0][0], "config": orders[0][0]}
    a = {"lead": {"model": "opus", "effort": "xhigh"}, "cache_ttl": {}, "workers": {}}
    assert ex.config_diff(a, {**a, "lead": {"model": "sonnet", "effort": "xhigh"}}) == ["lead.model"] and ex.config_diff(a, a) == []

def test_arms_report_cli(xroot, capsys, monkeypatch, tmp_path):
    seen = {}

    def fake(rows, exp):
        seen["rows"], seen["exp"] = rows, exp
        return {"verdict": "v"}
    monkeypatch.setattr(report, "experiment_report", fake, raising=False)
    monkeypatch.setattr(report, "experiment_text", lambda rep: "TEXT\n", raising=False)
    setup_cheap(xroot, capsys)
    assert xcli(xroot, capsys, "report", "e1")[1].strip() == "TEXT" and json.loads(xcli(xroot, capsys, "report", "e1", "--json")[1])["verdict"] == "v"
    rc, _, err = xcli(xroot, capsys, "report", "e9")
    assert rc == 2 and "e9" in err
    rows = [{"experiment": "r1", "arms": ["default", "cheap"], "batch": "B1"}]
    f = jl(tmp_path / "rows.jsonl", rows)
    assert xcli(xroot, capsys, "report", "r1", "--rows", str(f))[0] == 0
    assert (seen["exp"]["arms"], seen["exp"]["margin"], seen["exp"]["min_per_arm"], seen["rows"]) == (["default", "cheap"], 10.0, 3, rows)
    xcli(xroot, capsys, "report", "r1", "--rows", str(f), "--margin", "5", "--min", "2")
    assert (seen["exp"]["margin"], seen["exp"]["min_per_arm"]) == (5.0, 2)
    with pytest.raises(SystemExit) as e:
        xcli(xroot, capsys, "report", "e1", "--seed", "3")
    assert e.value.code == 2

def xrow(arm_, n, arms=None, **kw):
    return {"row": "replay", "experiment": "x", "batch": f"c#{n}", "arm": arm_, "end": "merged", "cost_usd": 1.0, "quality": 80,
            **({"arms": arms} if arms is not None else {}), **kw}

def test_report_keeps_every_arm_and_counts_foreign_ones(xroot, capsys, tmp_path):
    assert ex.rows_arms([{"arms": ["s", "o", "f"], "arm": "s"}, {"arms": ["h", "s", "o"], "arm": "h"}]) == ["s", "o", "f", "h"]
    assert ex.rows_arms([{"arm": "h"}, {"arms": ["s", "o"], "arm": "s"}]) == ["s", "o", "h"]
    assert ex.rows_arms([{"arm": "a"}, {"arm": "b"}, {"arm": "a"}]) == ["a", "b"] and ex.rows_arms([{"arms": "s", "arm": 3}, {"arms": None}]) == []
    f = jl(tmp_path / "rows.jsonl", [r for i in (1, 2) for r in (xrow("s", i, ["s", "o", "f"]), xrow("o", i, ["s", "o", "f"]),
                                                                    xrow("h", i, ["h", "s", "o"]), xrow("f", i))])
    rc, out, err = xcli(xroot, capsys, "report", "x", "--rows", str(f))
    assert rc == 0 and "(baseline s)" in out.splitlines()[0] and "excluded (arm not in the experiment)" not in out, err
    assert [out.index(f"\n{a}: 2 batches") for a in "sofh"] == sorted(out.index(f"\n{a}: 2 batches") for a in "sofh")
    j = json.loads(xcli(xroot, capsys, "report", "x", "--rows", str(f), "--json")[1])
    assert j["excluded_arms"] == {} and set(j["arms"]) == set("sofh")
    (xroot / ".superlite" / "experiments.json").write_text(json.dumps(
        {"active": None, "experiments": {"x": {"id": "x", "arms": ["s", "o"], "configs": {}, "margin": 10.0, "min_per_arm": 2}}}))
    f2 = jl(tmp_path / "r2.jsonl", [xrow("s", 1), xrow("s", 2), xrow("o", 1), xrow("o", 2), xrow("h", 1), xrow("h", 2), xrow("h", 3)])
    assert xcli(xroot, capsys, "report", "x", "--rows", str(f2))[1].rstrip("\n").splitlines()[-1] == "excluded (arm not in the experiment): h 3"
    rc, _, err = xcli(xroot, capsys, "report", "y", "--rows", str(jl(tmp_path / "r3.jsonl", [{"row": "replay", "experiment": "y", "batch": "c#1"}])))
    assert rc == 2 and "unknown experiment y" in err

def test_excluded_arms_rules():
    r = {"row": "replay", "batch": "c#1", "arm": "h"}
    skipped = dict(r, end="skipped")
    assert ex.excluded_arms([r, r, {"row": "replay", "batch": "c#2", "arm": "s"}], ["s"]) == {"h": 1}
    assert ex.excluded_arms([r, skipped], ["s"]) == {} and ex.excluded_arms([skipped, r], ["s"]) == {"h": 1}  # the newest row wins
    assert ex.excluded_arms([skipped, {"row": "main", "batch": "c#2", "arm": "k"}, {"row": "batch", "batch": "c#3", "arm": "k"},
                             {"row": "batch", "batch": "c#4", "arm": 5}], ["s"]) == {"k": 1}
    assert ex.excluded_arms([{"row": "batch", "batch": "c#1", "arm": ["x"]}, {"row": "batch", "batch": {"k": 1}, "arm": "h"}], ["s"]) == {"h": 1}

TOK = {"input": 10, "cache_read": 100, "cache_write": 20, "output": 30, "thinking": 5}
DEFAULT = [10.0, 10.2, 9.8, 10.1, 9.9, 10.0]
CHEAP = [6.0, 6.2, 5.8, 6.1, 5.9, 6.0]

def brow(batch_, arm_, cost, points=1, config=None, **kw):
    return {"row": "batch", "batch": batch_, "experiment": "e1", "arm": arm_, "config": config or f"{arm_}-0000aaaa", "end": "shipped",
            "lead": {"cost_usd": cost / 2, "wall_s": 600, "tokens": dict(TOK)}, "workers_total": {"cost_usd": cost / 2, "tokens": dict(TOK)},
            "grade": {"points": points, "letter": "B"}, **kw}

def arm_rows(arm_, costs, points=1):
    return [brow(f"{arm_}{i + 1}", arm_, c, points) for i, c in enumerate(costs)]

def xexp(min_per_arm=5):
    return {"id": "e1", "arms": ["default", "cheap"], "configs": {}, "margin": 10.0, "min_per_arm": min_per_arm}

@pytest.mark.parametrize("rows, verdict", [
    (arm_rows("default", DEFAULT[:3]) + arm_rows("cheap", CHEAP[:2]), "not enough data: default 3 of 5, cheap 2 of 5 batches; no winner yet"),
    (arm_rows("default", DEFAULT) + arm_rows("cheap", CHEAP), "cheap: cheaper by $4.00 per batch"),
    (arm_rows("default", DEFAULT, points=0) + arm_rows("cheap", CHEAP, points=5), "keep default: cheap quality may be worse by more than 10 points"),
    (arm_rows("default", DEFAULT) + arm_rows("cheap", [10.0, 9.8, 10.2, 9.9, 10.1, 10.0]), "no winner: cheap"),
    (arm_rows("default", CHEAP) + arm_rows("cheap", DEFAULT), "keep default: cheap costs $4.00 more per batch")])
def test_experiment_report_verdicts(rows, verdict):
    rep = report.experiment_report(rows, xexp())
    assert rep["verdict"].startswith(verdict) and rep["enough"] is (not verdict.startswith("not enough"))
    assert verdict.startswith("not enough") <= ("not enough data" in report.experiment_text(rep))

def test_experiment_report_statistics():
    q = report.quality_of
    assert (q({"grade": {"points": 2}}), q({"grade": {"points": 12}}), q({"quality": 70}), q({})) == (80.0, 0.0, 70.0, None)
    assert report.bootstrap_diff([1.0] * 3, [3.0] * 3, seed=1) == (2.0, 2.0, 2.0)
    r = report.bootstrap_diff([1.0, 2.0, 4.0, 3.0], [2.0, 5.0, 3.0, 6.0], seed=7)
    assert r == report.bootstrap_diff([1.0, 2.0, 4.0, 3.0], [2.0, 5.0, 3.0, 6.0], seed=7) and r[1] <= r[0] <= r[2]
    noise = [brow(f"d{i}", "default", 10.0, quality=92) for i in range(6)] + [brow(f"c{i}", "cheap", 10.0, quality=90) for i in range(6)]
    for x in noise:
        x.pop("grade")
    assert "under 3 points: noise" in report.experiment_text(report.experiment_report(noise, xexp()))
    rows = arm_rows("default", DEFAULT) + arm_rows("cheap", CHEAP) + [brow("B7", "cheap", 99.0, config="default-0000aaaa")]
    rep = report.experiment_report(rows, xexp())
    assert rep["excluded"] == [{"batch": "B7", "arm": "cheap", "config": "default-0000aaaa"}] and rep["arms"]["cheap"]["n"] == 6
    bare = [brow("B1", "default", 10.0, config="default"), brow("B2", "cheap", 6.0, config="cheap")]
    assert report.experiment_report(bare, xexp(1))["excluded"] == []  # a bare arm name is its config
    rep = report.experiment_report([brow("B1", "default", 1.0), brow("B1", "default", 3.0), brow("B2", "default", 50.0, end="skipped")], xexp(1))
    assert (rep["arms"]["default"]["n"], rep["arms"]["default"]["cost_usd"]) == (1, 3.0)  # the latest row per batch, skipped ones out
    a, b = brow("B1", "default", 2.0), brow("B2", "default", 2.0)
    b["lead"]["tokens"]["cache_read"], b["workers_total"]["tokens"]["cache_read"] = 300, 0
    assert report.experiment_report([a, b], xexp(1))["arms"]["default"]["tokens"]["cache_read"] == 250
    one = report.experiment_report([brow("B1", "default", 10.0), brow("B2", "cheap", 6.0)], xexp(1))
    assert one["diffs"]["cheap"]["cost_usd"] == {"diff": -4.0, "lo": -4.0, "hi": -4.0} or one["diffs"]["cheap"]["cost_usd"]["diff"] == -4.0
    bare_row = {"row": "batch", "batch": "B1", "experiment": "e1", "arm": "default", "end": "shipped"}
    s = report.experiment_report([bare_row, brow("B2", "default", 4.0)], xexp(1))["arms"]["default"]
    assert (s["n"], s["cost_usd"], s["n_quality"]) == (2, 2.0, 1)
    assert report.experiment_report([], {**xexp(0)})["verdict"].startswith("no winner")
    replay = [{"row": "replay", "batch": f"c1#{k}", "experiment": "e1", "arm": a_, "config": f"{a_}-0000aaaa", "quality": 80, "end": "shipped",
               "lead": {"cost_usd": 1.0, "wall_s": 60}, "workers_total": {"cost_usd": 1.0}} for a_ in ("default", "cheap") for k in (1, 2, 3)]
    assert [report.experiment_report(replay, xexp(3))["arms"][a_]["n"] for a_ in ("default", "cheap")] == [3, 3]

def test_experiment_report_unmeasured_and_missing_quality():
    a, b = brow("B1", "default", 4.0), brow("B2", "default", 10.0, workers_total={"n": 3, "cost_usd": 5.0, "unmeasured": 1, "tokens": dict(TOK)})
    rep = report.experiment_report([a, b], xexp(1))
    assert (rep["arms"]["default"]["n_cost"], rep["arms"]["default"]["cost_usd"]) == (1, 4.0)
    assert "default: 2 batches, $4.00 per batch (1 unmeasured), 10.0 min" in report.experiment_text(rep)
    cheap = arm_rows("cheap", CHEAP)
    for r in cheap:
        r["workers_total"] = {"n": 2, "cost_usd": 0.0}
    rep = report.experiment_report(arm_rows("default", DEFAULT) + cheap, xexp())
    assert rep["arms"]["cheap"]["cost_usd"] is None and rep["diffs"]["cheap"]["cost_usd"] is None
    assert rep["verdict"] == "no winner: cheap or default has no cost data" and "cheap: 6 batches, cost n/a (6 unmeasured), " in report.experiment_text(rep)
    graded = arm_rows("default", DEFAULT) + arm_rows("cheap", CHEAP)
    for r in graded:
        r["grade"] = {"letter": "B"}
    rep = report.experiment_report(graded, xexp())
    assert rep["diffs"]["cheap"]["quality"] is None and rep["verdict"] == "no winner: cheap or default has no quality data"
    assert report.batches_text([brow("B1", "cheap", 2.0, config="cheap-1a2b3c4d")]).splitlines()[0].endswith(
        "| config cheap-1a2b3c4d | experiment e1 arm cheap")
    assert "config" not in report.batches_text([{"row": "batch", "batch": "B1", "end": "shipped", "lead": {"cost_usd": 1.0}}])

def test_online_arms_to_report(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    (home / "run-configs.json").write_text(json.dumps({"configs": {"cheap": {"lead": {"model": "haiku"}}}}))
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    root = tmp_path / "root"
    (root / ".superlite").mkdir(parents=True)
    e = ex.set_arms(root, "e1", ["default", "cheap"], batches=4, seed=3)
    for i in range(1, 5):
        got = ex.assign(root, f"B{i}")
        row = batch_cost.record(root, {"id": f"B{i}", "run_config": e["configs"][got["arm"]]}, "shipped")
        assert (row["arm"], row["experiment"]) == (got["arm"], "e1")
    out = run(EXPERIMENT, "report", "e1", "--root", root).out
    assert "default" in out and "cheap" in out and "not enough data" in out
    out = run(EXPERIMENT, "report", "e1", "--root", root, "--min", "2").out
    assert "verdict:" in out and "default: 2 batches" in out and "cheap: 2 batches" in out and "excluded" not in out

# --- worker reuse accounting (#901) and test-clock hygiene (#1797) ------------------------------------------------------------

def test_reuse_counts_the_predictor_prefix_once():
    lim, ag = {"max_context_k": 80, "max_tasks": 20, "max_idle_min": 50}, {"context_k": 75, "baseline_k": 30, "tasks": ["T1"], "idle_min": 0}
    assert assign.eligibility(ag, 38, lim, 0.0, 0.0) == "context over 80k" and assign.eligibility(ag, 38, lim, 0.0, 18.0) is None
    assert assign.eligibility({**ag, "context_k": 70}, 10, lim, 0.0, 18.0) is None  # never negative
    assert assign.eligibility({**ag, "context_k": 111}, 10, lim, 0.0, 18.0) == "context over 80k"
    assert assign.context_note({"context_k": 96, "baseline_k": 55}, 38, 7, 18) == "held 96k, at READY 55k, next 20k"
    assert assign.context_note({"context_k": 96}, 38, 7, 18) == "held 96k, at READY unknown (prime 7k used), next 20k"

@pytest.mark.parametrize("est, ctx, evicts", [(38, 190.0, "held 190k, at READY 30k, next 20k"), (None, 92.0, "held 92k, at READY 30k, next 20k"),
                                              (None, 88.0, None)])
def test_evict_line_carries_the_reuse_numbers(tmp_path, est, ctx, evicts):
    p = tmp_path / "plan.md"
    p.write_text("# Plan\n**Goal:** x.\n**Tech stack:** Python 3.12; pytest\nGlobal constraints: none\n```mermaid\n%% taskgraph\nflowchart LR\n  T1\n```\n"
                 f"### T1 one · Complexity 3{f' · Est. context {est}k' if est else ''}\n**Owns:** src/pkg/t1.py\n**Est. time:** 2 min\n"
                 "**Produces:** pkg.t1.f() -> None\n")
    (tmp_path / ".superlite").mkdir()
    pool_f = tmp_path / ".superlite" / "pool.json"
    pool_f.write_text(json.dumps({"agents": [{"id": "A1", "tier": "sonnet", "tasks": ["x0"], "files": [], "idle_min": 0, "busy": False,
                                              "context_k": ctx, "baseline_k": 30.0}]}))
    cp = run(DISPATCH, "--plan", p, "--pool", pool_f, "--ledger", tmp_path / "l.md", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert (f"evict=A1 context over 80k ({evicts})" in cp.err) if evicts else "evict=" not in cp.err

WALL_SPAN = re.compile(r"while time\.time\(\) <|time\.time\(\) - (?:t0|t|start|begin|t1)\b|time\.time\(\) < (?:end|deadline)\b"
                       r"|\b(?:end|deadline)\w* = time\.time\(\) \+|\b(?:end|deadline)\w* > time\.time\(\)")

def test_tests_read_the_monotonic_clock_for_elapsed_time():
    for line in ("while time.time() < end:", "assert time.time() - t0 < 5", "end = time.time() + 10", "while ok and end > time.time():"):
        assert WALL_SPAN.search(line), line
    for line in ("old = time.time() - 3600", "before = time.time()", "assert time.monotonic() - t0 < 5"):
        assert not WALL_SPAN.search(line), line
    tests, me = Path(__file__).resolve().parents[1], Path(__file__).resolve()
    hits = [f"{p}:{n}" for p in sorted(tests.rglob("*.py")) if "fixtures" not in p.parts and p.resolve() != me
            for n, text in enumerate(p.read_text(errors="replace").splitlines(), 1) if WALL_SPAN.search(text)]
    assert hits == []
