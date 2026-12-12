"""Orchestrator: batching, budget gate, corrections, graphify gate, incidents, orchestrator start/end/resume, pool,
predictions, routing, run config, seams, shape, spawn-free runs and wave 0."""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import textwrap
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from _fixtures import FIXTURES
from helpers import SCRIPTS, make_plan, pt, run
from helpers.fleet import world  # noqa: F401  (a fixture)
from helpers.hooks import run_hook, sd  # noqa: F401  (sd is a fixture)
from helpers.state_dirs import A as SID_A, B as SID_B, sl as sd_sl
from helpers.workflow import (PY, SPAWN_FREE_ENV, make_run, mech_plan, packet_inline_git, packet_inline_repo, packet_inline_run, routing_plan,  # noqa: F401
                              setup_run, spawn_free_git, spawn_free_run, spawn_free_write, task, wave0_plan)
from superlite import cli
from superlite.backlog import brief as bb
from superlite.core.stores import fleet as fleet_store
from superlite.core import jsonfile, owners, plan as core_plan, proc, run_config as rc, state
from superlite.fleet import cli as fleet, io as fleet_io, roles as fleet_roles, state as fleet_state
from superlite.gitops import autocommit, run_archive
from superlite.orchestrator import (budget, corrections, graphify_gate, history, incident, orchestrator, pool as poolmod, predict,
                                    predict_live, routing, schedule as osched, wave0)
from superlite.plan import next_tasks
from superlite.reporting import experiment
from superlite.workflow import (assign, build_prime, commit_task, dispatch as dispatchmod, findings, finish, plan_tools, pt_review,
                                run_tests, start_gate)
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




DISPATCH = "dispatch"
ROUTING = "routing"
BUILD_PRIME = "build_prime"
ORCH = "orchestrator"


def pool_json(tmp_path, agents):
    f = tmp_path / "pool.json"
    f.write_text(json.dumps({"agents": agents}), encoding="utf-8")
    return f


def run_dispatch(tmp_path, p, agents, *extra):
    cp = run(DISPATCH, "--plan", p, "--pool", pool_json(tmp_path, agents), "--ledger", tmp_path / "l.md", *extra, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    return {ln.split()[0]: ln.split(" ", 1)[1] for ln in cp.out.splitlines()}, cp.err


def mixed(tmp_path):
    """T1 design -> T2 mechanical (critical path); T3 mechanical off the path; T4 design off the path."""
    return routing_plan(tmp_path, [task("T1", False, 5, "pkg.t1.f(x: int) -> int"), task("T2", True, 1.5, "pkg.t2.f(x: int) -> int", "pkg.t1.f(x: int) -> int"),
                                   task("T3", True, 1.5, "pkg.t3.f(x: int) -> int"), task("T4", False, 3, "pkg.t4.f(x: int) -> int")],
                        [("T1", "T2")])


def tiers(p, *extra):
    cp = run(ROUTING, "--plan", p, "--json", *extra)
    assert cp.returncode == 0, cp.both
    return json.loads(cp.out)


# ---- batching: dispatch uses split.choose for implementer count and batches ----
def cx_task(tid, cx, mech=False, mins=3, ctx=15, **kw):
    return task(tid, mech, mins, **kw).replace("· Complexity 3 · Est. context 30k", f"· Complexity {cx} · Est. context {ctx}k", 1)


def equal_task(tid, mins=10, ctx=15):
    """Same features so the predictor gives equal minutes (or stated when features stripped)."""
    return (f"### {tid} task {tid.lower()} · Complexity 2 · Est. context {ctx}k\n"
            f"**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py\n"
            f"**Est. time:** {mins} min\n**Components:** 1\n**LOC owned:** 100\n**Tests:** fast\n\n")


def equal_plan(tmp_path, n, mins=10, ctx=15):
    return routing_plan(tmp_path, [equal_task(f"T{i}", mins, ctx) for i in range(1, n + 1)], [])


def batched(tmp_path, p, agents, batch=None):
    return run_dispatch(tmp_path, p, agents, *(("--batch", batch) if batch else ()))


@pytest.mark.parametrize("n, batch, sizes", [(5, None, [1, 2, 2]), (4, None, [2, 2]), (5, "1", [1, 1, 1, 1, 1])])
def test_equal_tasks_batch_sizes(tmp_path, n, batch, sizes):
    d, _ = batched(tmp_path, equal_plan(tmp_path, n), [], batch)
    assert sorted(len(k.split(",")) for k in d) == sizes
    assert all(v.startswith("fresh") for v in d.values())
    if batch == "1":
        assert sorted(d) == ["T1", "T2", "T3", "T4", "T5"]


def test_tiers_never_share_a_batch(tmp_path):
    d, _ = batched(tmp_path, mech_plan(tmp_path, 3), [])
    haiku = [k for k, v in d.items() if "tier=haiku" in v]
    sonnet = [k for k, v in d.items() if "tier=sonnet" in v]
    assert haiku and sonnet and all("T9" not in k for k in haiku)


def test_summed_context_stays_within_the_tier_budget(tmp_path):
    # sonnet max_context_k is 80; two tasks at 50k cannot share
    d, _ = batched(tmp_path, routing_plan(tmp_path, [equal_task(f"T{i}", ctx=50) for i in range(1, 4)], []), [])
    assert all(len(k.split(",")) == 1 for k in d)


def test_critical_path_tasks_run_alone(tmp_path):
    p = routing_plan(tmp_path, [cx_task("T1", 2, mins=6, produces="pkg.t1.f(x: int) -> int"), cx_task("T2", 2, consumes="pkg.t1.f(x: int) -> int"),
                                cx_task("T3", 2, mins=2), cx_task("T4", 2, mins=2)], [("T1", "T2")])
    cp = pt("lint", "--stable", "--plan", p, cwd=tmp_path)
    assert cp.returncode == 0, cp.both  # stable.json has no critical_path here: dispatch simulates it
    led = tmp_path / ".superlite" / "progress.md"  # lift the #198 wave0 gate (T1 produces for T2): T0 is committed
    led.parent.mkdir(parents=True, exist_ok=True)
    with led.open("a", encoding="utf-8") as fh:
        fh.write("- commit T0 abc1234567 skeleton\n")
    d, _ = batched(tmp_path, p, [])
    assert "T1" in d  # alone on the critical path
    assert all("T1," not in k and not k.startswith("T1,") for k in d if k != "T1")


def test_running_from_batch(tmp_path):
    busy = {"id": "s1", "tier": "sonnet", "tasks": [], "busy": True, "current": "T1,T2"}
    d, _ = batched(tmp_path, equal_plan(tmp_path, 4), [busy])
    assert "T1" not in ",".join(d) and "T2" not in ",".join(d)
    f = tmp_path / "pool.json"
    commit_task.release_agents(f, ["T1"])
    ag = json.loads(f.read_text(encoding="utf-8"))["agents"][0]
    assert ag["current"] == "T2" and ag["busy"] is True
    commit_task.release_agents(f, ["T2"])
    ag = json.loads(f.read_text(encoding="utf-8"))["agents"][0]
    assert "current" not in ag and ag["busy"] is False


def test_batch_line_format_and_member_scores(tmp_path):
    d, _ = batched(tmp_path, equal_plan(tmp_path, 2), [])
    assert all(v.startswith("fresh tier=sonnet agent=superlite:implementer") for v in d.values())
    assert sorted(t for k in d for t in k.split(",")) == ["T1", "T2"]
    d, _ = batched(tmp_path, equal_plan(tmp_path, 2), [{"id": "s1", "tier": "sonnet", "tasks": [], "files": ["src/pkg/t2.py"]}])
    assert any("agent=s1" in v for v in d.values())
    d, _ = batched(tmp_path, equal_plan(tmp_path, 5), [{"id": "s1", "tier": "sonnet", "tasks": [], "files": ["src/pkg/t1.py", "src/pkg/t2.py"]}])
    assert sum("agent=s1" in v for v in d.values()) <= 1


def test_make_batches():
    tier = lambda t: "sonnet"  # noqa: E731
    mb = dispatchmod.make_batches
    assert mb(["T1", "T2"], tier, {}, {}, lambda tr: 80, (), (), True) == [["T1"], ["T2"]]
    assert mb([], tier, {}, {}, lambda tr: 80, (), (), False) == []
    ids = ["T1", "T2", "T3", "T4"]
    times = {t: 2.0 for t in ids}
    assert ["T1"] in mb(ids, tier, {t: {"est_context": 15} for t in ids}, times, lambda tr: 80, ("T1",), (), False)
    assert all(len(g) == 1 for g in mb(ids, tier, {t: {"est_context": 50} for t in ids}, times, lambda tr: 80, (), (), False))


def test_dispatched_tasks_splits_batch_current(tmp_path):
    (tmp_path / "pool.json").write_text(json.dumps({"agents": [{"id": "s1", "current": "T1,T2"}, {"id": "s2", "current": ["T3"]}]}), encoding="utf-8")
    assert plan_tools.dispatched_tasks(tmp_path) == {"T1", "T2", "T3"}


# ---- dispatch and fleet spawn refuse while the budget gate says paused; a failing gate fails open ----
PAUSED = "budget: paused: x"


def gated_dispatch(tmp_path, capsys):
    p = mixed(tmp_path)
    f = tmp_path / ".superlite" / "pool.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps({"agents": []}), encoding="utf-8")
    rc_ = dispatchmod.main(["--plan", str(p), "--pool", str(f), "--ledger", str(tmp_path / ".superlite" / "progress.md")])
    cap = capsys.readouterr()
    return rc_, cap.out, cap.err


def boom(*a, **k):
    raise RuntimeError("x")


@pytest.mark.parametrize("gate, code", [(lambda *a, **k: PAUSED, 3), (lambda *a, **k: None, 0), (boom, 0)])
def test_dispatch_budget_gate(tmp_path, monkeypatch, capsys, gate, code):
    monkeypatch.setattr(budget, "gate", gate)
    rc_, out, err = gated_dispatch(tmp_path, capsys)
    assert rc_ == code
    if code == 3:
        assert out == "" and f"dispatch: BLOCKED: {PAUSED}" in err
    else:
        assert "BLOCKED" not in err and any(ln.startswith("T1 ") for ln in out.splitlines())


def workers(world):  # noqa: F811
    f = world.sd / "fleet.json"
    return json.loads(f.read_text()).get("workers", {}) if f.is_file() else {}


def test_fleet_spawn_refuses_before_any_pane(world, monkeypatch, capsys):  # noqa: F811
    fleet.main(["on", "--accounts", "claude1,claude3"])
    capsys.readouterr()
    monkeypatch.setattr(budget, "gate", lambda *a, **k: PAUSED)
    world.fh.calls.clear()
    assert fleet.main(["spawn", "--role", "fixer", "--tier", "sonnet", "--plan", str(world.plan)]) == 3
    assert capsys.readouterr().out.strip() == f"BLOCKED: fleet spawn: {PAUSED}"
    assert world.fh.calls == [] and workers(world) == {}
    for extra in (["--for-dispatch"], ["--for-review", "T1"]):
        capsys.readouterr()
        assert fleet.main(["spawn", *extra, "--plan", str(world.plan)]) == 3
        assert capsys.readouterr().out.strip() == f"BLOCKED: fleet spawn: {PAUSED}"
    assert workers(world) == {}


def test_fleet_spawn_without_a_plan_is_not_gated(world, monkeypatch, capsys):  # noqa: F811
    fleet.main(["on", "--accounts", "claude1,claude3"])
    capsys.readouterr()
    calls = []
    monkeypatch.setattr(budget, "gate", lambda *a, **k: calls.append(a) or PAUSED)
    assert fleet.main(["spawn", "--role", "fixer", "--tier", "sonnet"]) == 0
    assert calls == [] and "W1 account=" in capsys.readouterr().out


# ---- budget.py: the cap of a run, the pause gate, `extend` and `raise` ----
BUDGET_PLAN = "# P\n\n**Goal:** x.\n{hdr}\n"


def bmake(tmp_path, cap="3.00", mode=None, ledger=None):
    hdr = f"**Budget-usd:** {cap}\n" if cap else ""
    p = tmp_path / "plan.md"
    p.write_text(BUDGET_PLAN.format(hdr=hdr), encoding="utf-8")
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    if mode:
        (sl / "orchestrator.json").write_text(json.dumps({"mode": mode}), encoding="utf-8")
    if ledger:
        (sl / "progress.md").write_text(ledger, encoding="utf-8")
    return p, sl


def bfake(cost=3.2, cap=3.0, state="over", need=4.1, extended=False, projected=None):
    return {"cost_usd": cost, "cap_usd": cap, "state": state, "need_usd": need, "extended": extended, "projected_usd": projected,
            "coordinator_usd": 0.0, "agents_usd": cost, "elapsed_min": 1.0, "projected_min": 2.0, "target_min": None,
            "pct_cap": 1.0, "stats": "n=0", "hint": None, "late": False, "late_path": [], "summaries": None}


def bpatch(monkeypatch, **kw):
    monkeypatch.setattr(budget, "compute", lambda *a, **k: bfake(**kw))


def bmain(cmd, p, sl, *extra):
    return budget.main([cmd, *extra, "--plan", str(p), "--dir", str(sl)])


def test_effective_cap_header_then_newest_ledger_line(tmp_path):
    p, sl = bmake(tmp_path)
    plan = plan_tools.Plan.load(str(p))
    assert budget.effective_cap(plan, sl) == 3.0
    (sl / "progress.md").write_text("- Budget cap: 3.75 (extend) - a\n- Budget cap: 6 (raise) - b\n", encoding="utf-8")
    assert budget.effective_cap(plan, sl) == 6.0
    (tmp_path / "plan.md").write_text(BUDGET_PLAN.format(hdr=""), encoding="utf-8")
    assert budget.effective_cap(plan_tools.Plan.load(str(p)), tmp_path / "none") is None


def test_gate_lines(tmp_path, monkeypatch, capsys):
    p, sl = bmake(tmp_path, mode="ai")
    bpatch(monkeypatch)
    assert budget.gate(p, sl) == ("budget: paused: spent $3.20 of $3.00 cap; least cap to finish $4.10; "
                                  f'once: sl budget extend --plan {p} --ruling "<why>" (+25%)')
    bpatch(monkeypatch, extended=True)
    assert budget.gate(p, sl).endswith(f'stop the run; the user raises it: sl budget raise --to 4.10 --ruling "<their words>" --plan {p}')
    for st in ("warn", "ok"):
        bpatch(monkeypatch, state=st)
        assert budget.gate(p, sl) is None
    bpatch(monkeypatch, cap=None, state="ok")
    assert budget.gate(p, sl) is None
    assert budget.gate(tmp_path / "missing.md", tmp_path / "none") is None
    cap = capsys.readouterr()
    assert cap.out == "" and cap.err == ""


def test_gate_never_raises(tmp_path, capsys):
    assert budget.gate(tmp_path / "missing.md", tmp_path / ".superlite") is None
    cap = capsys.readouterr()
    assert cap.out == "" and cap.err == ""


def test_extend_once_adds_25_percent(tmp_path, monkeypatch, capsys):
    p, sl = bmake(tmp_path, mode="ai")
    bpatch(monkeypatch)
    assert bmain("extend", p, sl, "--ruling", "why") == 0
    assert capsys.readouterr().out.strip() == "budget: cap $3.00 -> $3.75 (extended once, +25%)"
    assert (sl / "progress.md").read_text(encoding="utf-8") == "- Budget cap: 3.75 (extend) - why\n"
    before = (sl / "progress.md").read_text(encoding="utf-8")
    assert bmain("extend", p, sl, "--ruling", "again") == 2
    assert "already extended" in capsys.readouterr().err
    assert (sl / "progress.md").read_text(encoding="utf-8") == before


def test_extend_refused_for_human_orchestrator(tmp_path, monkeypatch, capsys):
    p, sl = bmake(tmp_path, mode="human")
    bpatch(monkeypatch)
    assert bmain("extend", p, sl, "--ruling", "why") == 2
    assert "AI orchestrator" in capsys.readouterr().err and not (sl / "progress.md").exists()


def test_extend_and_raise_need_a_cap_and_a_ruling(tmp_path, monkeypatch):
    bpatch(monkeypatch)
    p, sl = bmake(tmp_path, cap=None, mode="ai")
    for cmd in ("extend", "raise"):
        assert bmain(cmd, p, sl, "--ruling", "why", "--to", "9") == 2
    p, sl = bmake(tmp_path, mode="ai")
    for cmd in ("extend", "raise"):
        assert bmain(cmd, p, sl, "--ruling", "", "--to", "9") == 2
    assert not (sl / "progress.md").exists()


def test_raise_must_be_above_spend_and_finite(tmp_path, monkeypatch, capsys):
    p, sl = bmake(tmp_path, mode="ai")
    bpatch(monkeypatch)
    for bad in ("nan", "inf", "3"):
        assert bmain("raise", p, sl, "--to", bad, "--ruling", "user") == 2
    assert not (sl / "progress.md").exists()
    assert bmain("raise", p, sl, "--to", "6", "--ruling", "user") == 0
    assert "budget: cap $3.00 -> $6.00 (raised)" in capsys.readouterr().out
    assert budget.effective_cap(plan_tools.Plan.load(str(p)), sl) == 6.0


def test_need_is_projection_rounded_up():
    assert budget.need_usd(3.2, 4.0934) == 4.10
    assert budget.need_usd(3.2, None) == 3.20
    assert budget.need_usd(3.2, 1.0) == 3.20


def test_budget_lines(tmp_path, monkeypatch, capsys):
    p, sl = bmake(tmp_path, mode="ai")
    bpatch(monkeypatch, state="ok", cost=1.0)
    assert budget.main(["--plan", str(p), "--dir", str(sl)]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1 and out[0].startswith("budget:")
    assert "WARN: 70% of the cap reached; projected $2.40 against the $3.00 cap" in budget.line(bfake(state="warn", cost=1.0, projected=2.4))
    b = bfake()
    b["plan"], b["dir"] = str(p), str(sl)
    out = budget.line(b)
    assert "OVER CAP: paused" in out and out.split("OVER CAP: paused: ")[1].startswith("spent $3.20 of $3.00 cap")


def test_extend_defaults_to_the_plan_run_folder_from_another_cwd(tmp_path, monkeypatch, capsys):
    p, sl = bmake(tmp_path, mode="ai")
    other = tmp_path / "elsewhere"
    other.mkdir()
    monkeypatch.chdir(other)
    bpatch(monkeypatch)
    assert budget.main(["extend", "--plan", str(p), "--ruling", "why"]) == 0
    capsys.readouterr()
    assert (sl / "progress.md").read_text(encoding="utf-8") == "- Budget cap: 3.75 (extend) - why\n"
    assert not (other / ".superlite").exists()


def test_append_cap_uses_incident_lock_and_fsync(tmp_path, monkeypatch):
    calls = []
    real_lock, real_unlock, real_fsync = incident._lock, incident._unlock, budget.os.fsync
    monkeypatch.setattr(incident, "_lock", lambda f: (calls.append("lock"), real_lock(f))[1])
    monkeypatch.setattr(incident, "_unlock", lambda f: (calls.append("unlock"), real_unlock(f))[1])
    monkeypatch.setattr(budget.os, "fsync", lambda fd: (calls.append("fsync"), real_fsync(fd))[1])
    budget.append_cap(tmp_path, 3.75, "extend", "why")
    assert calls == ["lock", "fsync", "unlock"]
    assert (tmp_path / "progress.md").read_text(encoding="utf-8") == "- Budget cap: 3.75 (extend) - why\n"


def test_raise_records_the_cap_the_check_used_rounded_up_to_the_cent(tmp_path, monkeypatch, capsys):
    p, sl = bmake(tmp_path, mode="ai")
    bpatch(monkeypatch, cost=3.2031)
    assert bmain("raise", p, sl, "--to", "3.2", "--ruling", "user") == 2 and not (sl / "progress.md").exists()
    assert bmain("raise", p, sl, "--to", "3.204", "--ruling", "user") == 0
    assert "cap $3.00 -> $3.21 (raised)" in capsys.readouterr().out
    assert budget.effective_cap(plan_tools.Plan.load(str(p)), sl) == 3.21
    (tmp_path / "b").mkdir()
    p, sl = bmake(tmp_path / "b", mode="ai")
    bpatch(monkeypatch, cost=0.0)
    assert bmain("raise", p, sl, "--to", "0.001", "--ruling", "user") == 0
    assert budget.effective_cap(plan_tools.Plan.load(str(p)), sl) == 0.01


def test_extend_refuses_when_the_rounded_cap_is_not_above_spend(tmp_path, monkeypatch, capsys):
    p, sl = bmake(tmp_path, mode="ai")
    bpatch(monkeypatch, cost=3.76)
    assert bmain("extend", p, sl, "--ruling", "why") == 2
    assert "not above" in capsys.readouterr().err and not (sl / "progress.md").exists()


# ---- W2.0: the L0 helpers, schedule_defaults matching the `schedule` parser defaults, moved names reachable ----
def test_read_json_and_jsonl(tmp_path):
    p = tmp_path / "a.json"
    assert jsonfile.read_json(p, {"d": 1}) == {"d": 1}
    p.write_text(json.dumps([1, 2]), encoding="utf-8")
    assert jsonfile.read_json(str(p)) == [1, 2]
    p.write_text("{not json", encoding="utf-8")
    assert jsonfile.read_json(p, "fallback") == "fallback"
    p.write_bytes(b'"\xff"')
    assert jsonfile.read_json(p, "bad") == "bad"
    assert jsonfile.read_json(p, errors="replace") == "�"
    q = tmp_path / "a.jsonl"
    assert jsonfile.read_jsonl(q) == []
    q.write_text('{"a": 1}\n[1]\nbroken\n\n{"b": 2}\n', encoding="utf-8")
    assert jsonfile.read_jsonl(str(q)) == [{"a": 1}, {"b": 2}]


def test_nonce_and_now_ms():
    a, b = proc.new_nonce(), proc.new_nonce()
    assert len(a) == 16 and int(a, 16) >= 0 and a != b
    before = int(time.time() * 1000)
    assert before <= proc.now_ms() <= int(time.time() * 1000)


def test_schedule_defaults_match_the_parser():
    parsed = vars(plan_tools.build_parser().parse_args(["schedule", "--plan", "p.md"]))
    parsed.pop("func", None)
    assert vars(osched.schedule_defaults("p.md")) == parsed


@pytest.mark.parametrize("donor,names", [
    (plan_tools, ["Plan", "PlanError", "resolve_plan", "effective_times", "schedule_report", "insert_schedule"]),
    (next_tasks, ["parse_plan", "parse_owns", "brace_expand"]),
    (fleet_io, ["review_hints", "hint_lines", "project_dir"]),
])
def test_donors_keep_the_moved_names(donor, names):
    for name in names:
        assert hasattr(donor, name), f"{donor.__name__}.{name}"
    assert plan_tools.Plan is core_plan.Plan


# ---- corrections: the user's binding corrections file ----
SECRET = "key ghp_abcdefghijklmnopqrstuvwxyz0123456789"


def genv():
    return {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def cgit(root, *a):
    return subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, env=genv())


def cok(root, *a):
    p = cgit(root, *a)
    assert p.returncode == 0, p.stderr
    return p.stdout


def cwork(tmp_path, branch="main", name="work"):
    r = tmp_path / name
    r.mkdir(parents=True)
    cok(r, "init", "-q", "-b", branch)
    cok(r, "config", "user.email", "t@t.example")
    cok(r, "config", "user.name", "t")
    cok(r, "config", "commit.gpgsign", "false")
    (r / "other.txt").write_text("a\n")
    cok(r, "add", "other.txt")
    cok(r, "commit", "-q", "-m", "init")
    return r


def cfile(root):
    return root / corrections.FILE


def test_corrections_add_line(tmp_path):
    code, msg = corrections.add(tmp_path, "Use uv, never pip")
    assert code == 0 and msg.startswith("corrections: added (1 line, ") and msg.endswith("/2048 bytes)")
    b = cfile(tmp_path).read_bytes()
    assert b.startswith(b"# Corrections\n\n") and b.endswith(b"- Use uv, never pip\n") and b"\r" not in b
    assert corrections.lines(tmp_path) == ["Use uv, never pip"]
    assert corrections.add(tmp_path / "b", "- Use uv,\n  never \t pip")[0] == 0
    assert corrections.lines(tmp_path / "b") == ["Use uv, never pip"]
    home = str(Path.home())
    assert corrections.add(tmp_path / "c", f"keep {home}/x tidy")[0] == 0
    assert home not in cfile(tmp_path / "c").read_text() and corrections.lines(tmp_path / "c") == ["keep ~/x tidy"]


def test_corrections_add_refusals(tmp_path):
    assert corrections.add(tmp_path, SECRET) == (2, "corrections: refused: the text holds a secret or an email address")
    assert corrections.add(tmp_path, "mail a@b.example")[0] == 2
    assert corrections.add(tmp_path, "  - ")[0] == 2
    code, msg = corrections.add(tmp_path, "x" * 301)
    assert code == 2 and "300 characters" in msg and not cfile(tmp_path).exists()
    assert corrections.add(tmp_path, "x" * 300)[0] == 0


def test_corrections_add_over_cap_leaves_file_byte_identical(tmp_path):
    i = 0
    while True:
        corrections.add(tmp_path, f"{i:03d} " + "y" * 200)
        i += 1
        if cfile(tmp_path).stat().st_size > 2048 - 250:
            break
    while cfile(tmp_path).stat().st_size < 2048 - 20:
        need = 2048 - 20 - cfile(tmp_path).stat().st_size
        if need < 2:
            break
        corrections.add(tmp_path, "z" * min(need - 3, 200) + str(i))
        i += 1
    before = cfile(tmp_path).read_bytes()
    code, msg = corrections.add(tmp_path, "w" * 40)
    assert code == 2 and "2048-byte cap" in msg and "sl corrections rm" in msg
    assert cfile(tmp_path).read_bytes() == before


def test_corrections_add_duplicate_is_a_noop(tmp_path):
    corrections.add(tmp_path, "Use uv, never pip")
    os.utime(cfile(tmp_path), (1, 1))
    before = cfile(tmp_path).read_bytes()
    assert corrections.add(tmp_path, "  USE UV,   never PIP ") == (0, "corrections: already recorded")
    assert cfile(tmp_path).read_bytes() == before and cfile(tmp_path).stat().st_mtime == 1


def test_corrections_add_commits_only_its_file(tmp_path):
    r = cwork(tmp_path)
    (r / "other.txt").write_text("changed\n")
    assert corrections.add(r, "Use uv, never pip")[0] == 0
    assert cgit(r, "status", "--porcelain").stdout.split() == ["M", "other.txt"]
    assert cgit(r, "log", "-1", "--format=%s").stdout.startswith("corrections: ")
    stat = cgit(r, "show", "--stat", "--format=", "HEAD").stdout
    assert stat.count("|") == 1 and corrections.FILE in stat
    code, msg = corrections.add(tmp_path / "plain", "Use uv")
    assert code == 0 and "not committed" not in msg and cfile(tmp_path / "plain").exists() and not (tmp_path / "plain" / ".git").exists()


def test_corrections_failed_commit_keeps_the_line_and_says_so(tmp_path):
    r = cwork(tmp_path)
    hook = r / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho hook said no >&2\nexit 1\n")
    hook.chmod(0o755)
    code, msg = corrections.add(r, "Use uv")
    assert code == 0 and "; not committed: " in msg and msg.endswith("hook said no")
    assert corrections.lines(r) == ["Use uv"]


def test_corrections_remove_and_section(tmp_path):
    assert corrections.section(tmp_path) is None
    corrections.add(tmp_path, "one")
    corrections.add(tmp_path, "two")
    assert corrections.remove(tmp_path, 1)[0] == 0
    assert corrections.lines(tmp_path) == ["two"]
    assert corrections.remove(tmp_path, 5)[0] == 2 and corrections.remove(tmp_path, 0)[0] == 2
    corrections.add(tmp_path / "s", "Use uv, never pip")
    corrections.add(tmp_path / "s", "German UI strings")
    assert corrections.section(tmp_path / "s") == "## Corrections (binding, from the user)\n\n- Use uv, never pip\n- German UI strings"
    big = tmp_path / "big"
    cfile(big).parent.mkdir(parents=True)
    cfile(big).write_text("# Corrections\n\n" + "- " + "a" * 3000 + "\n")
    assert corrections.lines(big) == [] and corrections.section(big) is None


def ccli(*a, cwd):
    return subprocess.run([sys.executable, str(ENTRY), "corrections", *a], capture_output=True, text=True, cwd=cwd, env=genv())


def test_corrections_cli_exit_codes(tmp_path):
    root = ("--root", str(tmp_path))
    assert ccli("list", *root, cwd=tmp_path).stdout.strip() == "corrections: none"
    assert ccli("add", "Use uv, never pip", *root, cwd=tmp_path).returncode == 0
    assert "1. Use uv, never pip" in ccli("list", *root, cwd=tmp_path).stdout
    assert ccli("rm", "9", *root, cwd=tmp_path).returncode == 2
    assert ccli("rm", "1", *root, cwd=tmp_path).returncode == 0


def test_corrections_return_annotations_match_the_planned_contract():
    assert corrections.lines.__annotations__["return"] in (list[str], "list[str]")
    assert corrections.add.__annotations__["return"] in (tuple[int, str], "tuple[int, str]")
    assert corrections.remove.__annotations__["return"] in (tuple[int, str], "tuple[int, str]")


# ---- #1468: corrections on the default branch of a checkout with a remote stay uncommitted ----
def next_line(b):
    return (f"; not committed: {b} is the default branch of a checkout with a remote; next: commit "
            "docs/superlite/corrections.md on a branch and open a pull request")


def cclone(tmp_path, branch="main"):
    bare = tmp_path / "origin.git"
    tmp_path.mkdir(parents=True, exist_ok=True)
    cok(tmp_path, "init", "-q", "--bare", "-b", branch, str(bare))
    r = cwork(tmp_path, branch)
    cok(r, "remote", "add", "origin", str(bare))
    cok(r, "push", "-q", "-u", "origin", branch)
    cok(r, "remote", "set-head", "origin", branch)
    return r


def chead(r, ref="HEAD"):
    return cok(r, "rev-parse", ref).strip()


def csubject(r):
    return cok(r, "log", "-1", "--format=%s").strip()


def cstatus(r):
    return cok(r, "status", "--porcelain", "-uall").rstrip("\n")


def test_add_on_the_default_branch_commits_nothing(tmp_path):
    r = cclone(tmp_path)
    before = chead(r)
    msgs = [corrections.add(r, t)[1] for t in ("first", "second")]
    assert msgs[0].startswith("corrections: added (1 line, ") and all(m.endswith(next_line("main")) for m in msgs)
    assert chead(r) == before and corrections.lines(r) == ["first", "second"]
    assert cstatus(r) == "?? docs/superlite/corrections.md" and cok(r, "diff", "--cached", "--name-only") == ""


def test_rm_on_the_default_branch_commits_nothing(tmp_path):
    r = cclone(tmp_path)
    cok(r, "checkout", "-q", "-b", "feat")
    corrections.add(r, "first")
    corrections.add(r, "second")
    cok(r, "checkout", "-q", "main")
    cok(r, "merge", "-q", "--ff-only", "feat")
    before = chead(r)
    code, msg = corrections.remove(r, 1)
    assert code == 0 and msg.startswith("corrections: removed line 1 (1 left, ") and msg.endswith(next_line("main"))
    assert chead(r) == before and corrections.lines(r) == ["second"]
    assert cstatus(r) == " M docs/superlite/corrections.md" and cok(r, "diff", "--cached", "--name-only") == ""


def test_feature_branch_detached_and_no_remote_still_commit(tmp_path):
    r = cclone(tmp_path)
    main = chead(r, "main")
    cok(r, "checkout", "-q", "-b", "feat", "origin/main")
    assert "not committed" not in corrections.add(r, "Use uv")[1]
    assert csubject(r) == "corrections: Use uv" and cstatus(r) == ""
    assert "not committed" not in corrections.remove(r, 1)[1]
    assert csubject(r) == "corrections: remove Use uv" and cstatus(r) == "" and chead(r, "main") == main
    cok(r, "checkout", "-q", "--detach")
    assert "not committed" not in corrections.add(r, "Detached")[1]
    assert csubject(r) == "corrections: Detached" and chead(r, "main") == main
    r2 = cclone(tmp_path / "x")
    cok(r2, "remote", "remove", "origin")
    assert "not committed" not in corrections.add(r2, "Use uv")[1] and csubject(r2) == "corrections: Use uv"


def test_origin_head_names_the_default_branch(tmp_path):
    r = cclone(tmp_path, "trunk")
    before = chead(r)
    assert corrections.add(r, "Use uv")[1].endswith(next_line("trunk")) and chead(r) == before
    cok(r, "checkout", "-q", "-b", "main")
    assert "not committed" not in corrections.add(r, "Never pip")[1] and csubject(r) == "corrections: Never pip"
    w = cwork(tmp_path / "y")
    cok(w, "remote", "add", "origin", str(tmp_path / "never-fetched.git"))
    before = chead(w)
    assert corrections.add(w, "Use uv")[1].endswith(next_line("main")) and chead(w) == before


def test_linked_worktree_on_a_branch_still_commits(tmp_path):
    r = cclone(tmp_path)
    main = chead(r)
    wt = tmp_path / "wt"
    cok(r, "worktree", "add", "-q", "-b", "feat", str(wt))
    corrections.add(wt, "Use uv")
    assert csubject(wt) == "corrections: Use uv" and chead(r) == main


@pytest.mark.parametrize("prep", ["git_dir_env", "tag", "branch"])
def test_lookalikes_change_nothing(tmp_path, monkeypatch, prep):
    r = cclone(tmp_path)
    if prep == "git_dir_env":
        other = tmp_path / "elsewhere"
        other.mkdir()
        cok(other, "init", "-q")
        monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    elif prep == "tag":
        cok(r, "tag", "main")
    else:
        cok(r, "branch", "origin/main")
    before = chead(r, "refs/heads/main")
    assert corrections.add(r, "Use uv")[1].endswith(next_line("main"))
    assert chead(r, "refs/heads/main") == before


def test_default_branch_names_the_branch(tmp_path):
    r = cclone(tmp_path)
    assert corrections._default_branch(r) == "main"
    cok(r, "checkout", "-q", "-b", "feat")
    assert corrections._default_branch(r) is None
    cok(r, "checkout", "-q", "--detach")
    assert corrections._default_branch(r) is None
    (tmp_path / "plain").mkdir()
    assert corrections._default_branch(tmp_path / "plain") is None


def test_corrections_cli_says_what_to_do(tmp_path):
    r = cclone(tmp_path)
    (tmp_path / "cwd").mkdir()
    p = ccli("add", "Use uv", "--root", str(r), cwd=tmp_path / "cwd")
    assert p.returncode == 0 and p.stdout.strip().endswith(next_line("main")) and p.stderr == ""
    text = (SCRIPTS.parents[2] / "docs" / "tools.md").read_text(encoding="utf-8")
    rows = [ln for ln in text.split("\n") if ln.startswith("| `corrections` default branch (#1468) | ")]
    assert len(rows) == 1 and "uncommitted" in rows[0] and "pull request" in rows[0]


# ---- #1614: corrections keep a YAML front matter ----
FM = "---\nname: corrections\ndescription: d\n---\n"
CH = corrections.HEADER


def cput(root, text):
    p = root / corrections.FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))
    return p


def test_frontmatter_examples():
    fmt = corrections._frontmatter
    assert fmt("---\ntitle: C\n---\n# Corrections\n") == "---\ntitle: C\n---\n"
    assert fmt("---\ntags:\n- a\n---") == "---\ntags:\n- a\n---\n"
    assert fmt("# Corrections\n---\nx\n---\n") == "" and fmt("") == "" and fmt("---\nno end\n") == ""
    assert fmt("---\na: 1\n---  \nrest") == "---\na: 1\n---  \n"
    assert fmt("---\na: 1\n---") == "---\na: 1\n---\n"


def test_add_and_rm_keep_frontmatter(tmp_path):
    p = cput(tmp_path, FM + CH + "- one\n")
    assert corrections.add(tmp_path, "two", commit=False)[0] == 0
    assert p.read_text() == FM + CH + "- one\n- two\n"
    assert corrections.remove(tmp_path, 1, commit=False)[0] == 0
    assert p.read_text() == FM + CH + "- two\n"
    p = cput(tmp_path / "c", (FM + CH + "- one\n").replace("\n", "\r\n"))
    assert corrections.add(tmp_path / "c", "two", commit=False)[0] == 0
    assert p.read_bytes() == (FM + CH + "- one\n- two\n").encode()
    assert corrections.remove(tmp_path / "c", 2, commit=False)[0] == 0
    assert p.read_bytes() == (FM + CH + "- one\n").encode()
    p = cput(tmp_path / "n", CH + "- one\n")
    corrections.add(tmp_path / "n", "two", commit=False)
    assert p.read_text() == CH + "- one\n- two\n" and p.read_text().startswith("# Corrections\n\n")


def flaky_read(monkeypatch):
    real, calls = corrections._read, []

    def read(root):
        calls.append(1)
        return real(root) if len(calls) == 1 else None
    monkeypatch.setattr(corrections, "_read", read)


def test_failed_second_read_keeps_file(tmp_path, monkeypatch):
    p = cput(tmp_path, FM + CH + "- one\n- two\n")
    before = p.read_bytes()
    flaky_read(monkeypatch)
    corrections.remove(tmp_path, 1, commit=False)
    assert p.read_bytes() in (before, (FM + CH + "- two\n").encode())
    p = cput(tmp_path / "a", FM + CH + "- one\n")
    flaky_read(monkeypatch)
    corrections.add(tmp_path / "a", "two", commit=False)
    assert p.read_bytes() in ((FM + CH + "- one\n").encode(), (FM + CH + "- one\n- two\n").encode())


def test_rm_unreadable_file_refused(tmp_path):
    p = cput(tmp_path, "x" * 3000)
    assert corrections.remove(tmp_path, 1, commit=False)[0] == 2
    assert p.read_bytes() == b"x" * 3000


def test_yaml_list_in_frontmatter_is_no_correction(tmp_path, capsys):
    cput(tmp_path, "---\ntags:\n- notes\n---\n" + CH + "- one\n")
    assert corrections.lines(tmp_path) == ["one"] and "notes" not in (corrections.section(tmp_path) or "")
    assert corrections.main(["--root", str(tmp_path), "list"]) == 0
    assert capsys.readouterr().out.strip() == "1. one"


def test_cap_counts_frontmatter(tmp_path, capsys):
    fm = "---\nx: " + "a" * (1900 - 12) + "\n---\n"
    assert len(fm) == 1900
    text = fm + CH + "- one\n"
    p = cput(tmp_path, text)
    code, msg = corrections.add(tmp_path, "b" * 100, commit=False)
    assert code == 2 and "byte cap" in msg and p.read_text() == text
    fm = "---\nx: " + "a" * 1686 + "\n---\n"
    keep = "c" * (2000 - len(fm) - len("- b\n- \n"))
    text = fm + "- b\n- " + keep + "\n"
    assert len(text.encode()) == 2000
    p = cput(tmp_path / "r", text)
    before = p.read_bytes()
    assert corrections.main(["--root", str(tmp_path / "r"), "rm", "1"]) == 2
    size = len(corrections._render([keep], fm).encode())
    assert size > 2048
    assert capsys.readouterr().err.strip() == f"corrections: refused: the file would pass the 2048-byte cap ({size} bytes); edit it by hand"
    assert p.read_bytes() == before


# ---- #1479: a linked worktree's corrections also read the main checkout's uncommitted lines ----
def mput(d, *lines):
    p = Path(d) / corrections.FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(corrections.HEADER + "".join("- " + ln + "\n" for ln in lines), encoding="utf-8")


def main_and_wt(tmp_path):
    main = cwork(tmp_path, name="main")
    wt = tmp_path / "wt"
    cok(main, "worktree", "add", "-q", "-b", "feat", str(wt))
    return main, wt


def test_main_checkout_of_a_linked_worktree(tmp_path):
    main, wt = main_and_wt(tmp_path)
    assert corrections.main_checkout(wt).resolve() == main.resolve()
    assert corrections.main_checkout(main) is None
    wt2 = tmp_path / "wt2"
    wt2.mkdir()
    (wt2 / ".git").write_bytes(b"gitdir: ../main/.git/worktrees/wt2\r\n")
    assert corrections.main_checkout(wt2).resolve() == main.resolve()
    (tmp_path / "plain").mkdir()
    assert corrections.main_checkout(tmp_path / "plain") is None
    for i, body in enumerate([f"gitdir: {main}/.git/modules/sub", f"gitdir: {main}/.git/worktrees/a/b",
                              "nonsense", f"gitdir: {tmp_path}/nomain/.git/worktrees/x"]):
        d = tmp_path / f"d{i}"
        d.mkdir()
        (d / ".git").write_text(body + "\n")
        assert corrections.main_checkout(d) is None


def test_section_adds_the_main_checkouts_lines(tmp_path):
    main, wt = main_and_wt(tmp_path)
    mput(main, "Use uv")
    assert corrections.section(wt).endswith("- Use uv")
    mput(main, "Use uv", "German UI")
    mput(wt, "Use uv")
    assert corrections.section(wt) == "## Corrections (binding, from the user)\n\n- Use uv\n- German UI"
    mput(main, "use  UV", "Ship daily", "Ship daily")
    assert corrections.section(wt).split("\n")[2:] == ["- Use uv", "- Ship daily"]
    assert "- Use uv" in build_prime.corrections_section(wt)
    mput(main, "M")
    mput(wt, "W")
    assert corrections.section(main).endswith("\n\n- M")


def test_oversize_main_file_adds_nothing(tmp_path):
    main, wt = main_and_wt(tmp_path)
    mput(main, *[f"line {i} " + "x" * 80 for i in range(30)])
    assert (main / corrections.FILE).stat().st_size > 2048 and corrections.section(wt) is None
    mput(wt, "Own")
    assert corrections.section(wt).endswith("\n\n- Own")


def test_lines_list_add_rm_stay_on_the_own_file(tmp_path, capsys):
    main, wt = main_and_wt(tmp_path)
    mput(main, "A")
    mput(wt, "B")
    before = (main / corrections.FILE).read_bytes()
    assert corrections.lines(wt) == ["B"]
    assert corrections.main(["list", "--root", str(wt)]) == 0
    assert capsys.readouterr().out.strip() == "1. B"
    corrections.add(wt, "C", commit=False)
    assert corrections.lines(wt) == ["B", "C"] and (main / corrections.FILE).read_bytes() == before


# ---- an Explore research sweep runs on sonnet or above, never haiku ----
def agent_call(cwd, agent, model=None, env=None, top=None, tool="Agent", **extra):
    ti = {"subagent_type": agent, "description": "d", "prompt": "p", **({"model": model} if model is not None else {})}
    head = {"model": top} if top is not None else {}
    payload = json.dumps({**head, "session_id": "s1", "tool_name": tool, "cwd": str(cwd), "tool_input": ti, **extra})
    return run_hook("block-coordinator-edits", payload, env or {}, cwd)


@pytest.mark.parametrize("model", [None, "", "haiku", "claude-haiku-5-5", "Haiku"])
def test_explore_without_sonnet_is_refused(tmp_path, model):
    r = agent_call(tmp_path, "Explore", model)
    assert r.returncode == 2 and 'Explore runs on haiku unless the call sets a model: add model: "sonnet"' in r.stderr


@pytest.mark.parametrize("model", ["sonnet", "opus", "fable", "claude-sonnet-5-5"])
def test_explore_on_sonnet_or_above_passes(tmp_path, model):
    assert agent_call(tmp_path, "Explore", model).returncode == 0


def test_explore_refused_inside_a_run_and_from_workers(tmp_path, sd):  # noqa: F811
    env = {"SUPERLITE_STATE_DIR": str(sd)}
    r = agent_call(sd.parent, "Explore", None, env)
    assert r.returncode == 2 and 'add model: "sonnet"' in r.stderr
    assert agent_call(sd.parent, "Explore", "sonnet", env).returncode == 0
    assert agent_call(tmp_path, "Explore", None, agent_id="a1", agent_type="implementer").returncode == 2
    assert agent_call(tmp_path, "Explore", None, {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_FLEET_ROLE": "implementer"}).returncode == 2
    assert agent_call(tmp_path, "Explore", "sonnet", agent_id="a1", agent_type="implementer").returncode == 0


@pytest.mark.parametrize("agent", ["explore", "EXPLORE"])
def test_explore_in_any_letter_case_is_refused(tmp_path, agent):
    assert agent_call(tmp_path, agent).returncode == 2
    assert agent_call(tmp_path, agent, "sonnet").returncode == 0


def test_a_200_kb_prompt_is_read_in_time(tmp_path):
    ti = {"subagent_type": "Explore", "description": "d", "prompt": 'word "q" {x} \\ ' * 13000, "model": "haiku"}
    payload = json.dumps({"session_id": "s1", "tool_name": "Agent", "cwd": str(tmp_path), "tool_input": ti})
    assert len(payload) > 200_000
    t = time.monotonic()
    r = run_hook("block-coordinator-edits", payload, {}, tmp_path)
    assert r.returncode == 2 and time.monotonic() - t < 3


@pytest.mark.parametrize("agent", ["superlite:researcher", "researcher", "Superlite:Researcher"])
def test_researcher_on_haiku_is_refused(tmp_path, agent):
    r = agent_call(tmp_path, agent, "haiku")
    assert r.returncode == 2 and "superlite:researcher runs on sonnet or above" in r.stderr


@pytest.mark.parametrize("model", [None, "sonnet", "opus"])
def test_researcher_on_sonnet_or_its_agent_file_passes(tmp_path, model):
    assert agent_call(tmp_path, "superlite:researcher", model).returncode == 0


def test_only_the_tool_input_model_decides(tmp_path):
    assert agent_call(tmp_path, "Explore", None, top="sonnet").returncode == 2
    assert agent_call(tmp_path, "Explore", "sonnet", top="haiku").returncode == 0
    assert agent_call(tmp_path, "superlite:researcher", "haiku", top="sonnet").returncode == 2
    ti = {"subagent_type": "Explore", "prompt": 'say {"model": "sonnet"} } and "model": "sonnet"'}
    payload = json.dumps({"session_id": "s1", "tool_name": "Agent", "cwd": str(tmp_path), "tool_input": ti})
    assert run_hook("block-coordinator-edits", payload, {}, tmp_path).returncode == 2
    ti["model"] = "sonnet"
    payload = json.dumps({"session_id": "s1", "tool_name": "Agent", "cwd": str(tmp_path), "tool_input": ti})
    assert run_hook("block-coordinator-edits", payload, {}, tmp_path).returncode == 0


def test_neon_command_lives_in_the_tool_table_only():
    root = SCRIPTS.parents[2]
    hits = [p for p in sorted((root / "skills").rglob("*.md")) if "gemini-4-neon-high" in p.read_text(encoding="utf-8")]
    assert [p.relative_to(root).as_posix() for p in hits] == ["skills/using-superlite/references/claude-code-tools.md"]
    row = next(x for x in hits[0].read_text(encoding="utf-8").splitlines() if x.startswith("| Research by Gemini 4 Neon |"))
    assert "`agy --model gemini-4-neon-high --mode plan -p '<question>'`" in row
    assert 'claude-code-tools.md`, row "Research by Gemini 4 Neon"' in (root / "skills/subagent-driven-development/backlog-main.md").read_text(encoding="utf-8")


CALLERS = [({}, {}), ({}, {"agent_id": "a1", "agent_type": "implementer"}),
           ({"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_FLEET_ROLE": "implementer"}, {}),
           ({"CLAUDE_CODE_ENTRYPOINT": "t3-code", "SUPERLITE_HARNESS": "t3-child"}, {})]


@pytest.mark.parametrize("tool", ["Agent", "Task"])
@pytest.mark.parametrize("env,extra", CALLERS)
@pytest.mark.parametrize("agent,model,code", [("Explore", None, 2), ("Explore", "haiku", 2), ("superlite:researcher", "haiku", 2),
                                              ("Explore", "sonnet", 0), ("superlite:researcher", "sonnet", 0)])
def test_research_tier_for_every_caller_and_tool(tmp_path, tool, env, extra, agent, model, code):
    assert agent_call(tmp_path, agent, model, env, tool=tool, **extra).returncode == code


# ---- #230: /superlite:feature loads brainstorming first; an eval case guards it ----
def test_feature_loads_brainstorming_first():
    root = SCRIPTS.parents[2]
    feature = (root / "commands" / "feature.md").read_text(encoding="utf-8")
    steps = [ln for ln in feature.splitlines() if ln.startswith("- ")]
    assert len(steps) == 4
    assert steps[0].startswith("- First, before you read code or ask anything, load `superlite:brainstorming`")
    assert "even when the change looks trivial" in steps[0] and "orchestrator choice" in steps[0]
    assert feature.index("superlite:brainstorming") < feature.index("Read before designing") and "Ask the orchestrator choice" not in feature
    case = root / "evals" / "feature-routing"
    assert sorted(p.name for p in (case / "graders").glob("*.md")) == ["skill-fired.md"]
    g = (case / "graders" / "skill-fired.md").read_text(encoding="utf-8")
    for s in ("type: tool_used", "tool: Skill", "brainstorming", "arm: with-only"):
        assert s in g, s
    prompt = (case / "prompt.md").read_text(encoding="utf-8")
    assert prompt.startswith("/superlite:feature ") and "orchestrator" not in prompt.lower()


# ---- graphify gate: large repos use graphify, its output stays out of git (#599) ----
def ggit(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def graph_repo(tmp_path, n_files, lines=10):
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    ggit(repo, "init", "-q")
    ggit(repo, "config", "user.name", "t")
    ggit(repo, "config", "user.email", "t@example.com")
    for i in range(n_files):
        (repo / f"f{i}.py").write_text("x = 1\n" * lines)
    ggit(repo, "add", ".")
    ggit(repo, "commit", "-q", "-m", "init")
    return repo


def run_gate(repo, tmp_path, with_fake, env_extra=None):
    empty = tmp_path / "emptybin"
    empty.mkdir(exist_ok=True)
    parts = [str(empty), str(Path(shutil.which("git")).parent)]
    if with_fake:
        d = tmp_path / "fakebin"
        d.mkdir(exist_ok=True)
        (d / "graphify").write_text("#!/bin/sh\nexit 0\n")
        (d / "graphify").chmod(0o755)
        parts.insert(0, str(d))
    env = {k: v for k, v in os.environ.items() if k != "SUPERLITE_ALLOW_INSTALL"}
    env["PATH"] = os.pathsep.join(parts)
    env.update(env_extra or {})
    out = subprocess.run([sys.executable, str(ENTRY), "graphify_gate", "--root", str(repo)], capture_output=True, text=True, env=env, check=True).stdout
    return json.loads(out)


def test_graphify_gate_decisions(tmp_path):
    r = run_gate(graph_repo(tmp_path / "s", 10, lines=50), tmp_path / "s", with_fake=True)
    assert r["use"] is False and r["reason"] == "small repo"
    repo = graph_repo(tmp_path, 60)
    r = run_gate(repo, tmp_path, with_fake=True)
    assert r["use"] is True and r["installed"] is True
    r = run_gate(repo, tmp_path, with_fake=False)
    assert (r["use"], r["installed"], r["needs_install"], r["allowed"]) == (False, False, True, False)
    r = run_gate(repo, tmp_path, with_fake=False, env_extra={"SUPERLITE_ALLOW_INSTALL": "graphify"})
    assert r["allowed"] is True and r["needs_install"] is True


def test_graphify_counts_tracked_files_only(tmp_path):
    repo = graph_repo(tmp_path, 10)
    (repo / ".gitignore").write_text("ignored/\n")
    ggit(repo, "add", ".gitignore")
    ggit(repo, "commit", "-q", "-m", "ignore")
    (repo / "ignored").mkdir()
    for i in range(80):
        (repo / "ignored" / f"g{i}.py").write_text("y = 2\n")
        (repo / f"untracked{i}.py").write_text("z = 3\n")
    r = run_gate(repo, tmp_path, with_fake=True)
    assert r["use"] is False and r["reason"] == "small repo"


def excludes(repo):
    f = repo / ".git" / "info" / "exclude"
    return f.read_text().splitlines() if f.exists() else []


def test_graphify_use_adds_output_to_exclude(tmp_path):
    repo = graph_repo(tmp_path, 60)
    assert run_gate(repo, tmp_path, with_fake=True)["excluded"] is True
    assert graphify_gate.exclude_output(str(repo)) is True
    assert excludes(repo).count("graphify-out/") == 1
    small = graph_repo(tmp_path / "s", 3)
    assert run_gate(small, tmp_path / "s", with_fake=True)["excluded"] is False and "graphify-out/" not in excludes(small)
    (tmp_path / "plain").mkdir()
    assert graphify_gate.exclude_output(str(tmp_path / "plain")) is False


def test_graphify_worktree_writes_common_exclude(tmp_path):
    repo = graph_repo(tmp_path, 60)
    wt = tmp_path / "wt"
    ggit(repo, "worktree", "add", str(wt), "-b", "wt")
    assert run_gate(wt, tmp_path, with_fake=True)["excluded"] is True
    assert "graphify-out/" in excludes(repo)
    (wt / "graphify-out").mkdir()
    (wt / "graphify-out" / "g.json").write_text("{}")
    assert "graphify-out" not in subprocess.run(["git", "-C", str(wt), "status", "--porcelain"], capture_output=True, text=True).stdout


def test_graphify_gitignore_already_covers(tmp_path):
    repo = graph_repo(tmp_path, 60)
    (repo / ".gitignore").write_text("graphify-out/\n")
    ggit(repo, "add", ".gitignore")
    ggit(repo, "commit", "-q", "-m", "ignore")
    assert run_gate(repo, tmp_path, with_fake=True)["excluded"] is True
    assert "graphify-out/" not in excludes(repo)


# ---- incident.py: the incident log, hotspots, resolve ----
INCIDENT = "incident"
FINISH = "finish"


def inc(*args, cwd=None):
    return run(INCIDENT, *args, cwd=cwd)


def iadd(log, file, line, kind=None, context="c", **extra):
    args = ["add", "--file", file, "--line", line, "--context", context, "--log", log]
    if kind:
        args += ["--kind", kind]
    for k, v in extra.items():
        args += [f"--{k}", v]
    return inc(*args)


def entries(log):
    return [json.loads(x) for x in Path(log).read_text(encoding="utf-8").splitlines() if x.strip()]


def hot(log, *args):
    r = inc("hotspots", "--log", log, *args)
    assert r.returncode == 0, r.err
    return [json.loads(x) for x in r.out.splitlines()]


def iresolve(log, *args):
    return inc("resolve", *args, "--log", log)


def finish_out(tmp_path, log):
    cp = run(FINISH, "--ledger", tmp_path / "progress.md", "--log", log, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    return cp.out


def open_count(tmp_path, log):
    return next(line for line in finish_out(tmp_path, log).splitlines() if line.startswith("open incidents: "))


def test_incident_add_line_and_limits(tmp_path):
    log = tmp_path / "i.jsonl"
    assert iadd(log, "a.py", 1, context="ctx").returncode == 0
    assert len(entries(log)) == 1 and set(entries(log)[0]) == {"file", "line", "context", "time", "epoch"}
    iadd(log, "a.py", 1, context="x" * 300)
    ctx = entries(log)[1]["context"]
    assert len(ctx) == 200 and ctx.endswith("…")
    r = iadd(log, "a.py", -1)
    assert r.returncode == 2 and "line must be >= 0" in r.err
    assert iadd(log, "a.py", 1, kind="banana").returncode == 2
    cp = iadd(log, "a.py", 1, kind="bug")
    assert cp.returncode == 2 and "verified" in cp.err and "workaround" in cp.err
    shown = inc("add", "--help")
    assert all(k in shown.out for k in incident.KINDS), shown.out


def test_incident_all_kinds_accepted_including_verified(tmp_path):
    log = tmp_path / "i.jsonl"
    for k in ("test-failure", "exception", "workaround", "spec-ambiguity", "assumption", "flaky", "perf", "unsure", "verified"):
        assert iadd(log, "a.py", 0, kind=k).returncode == 0, k
    assert len(entries(log)) == 9
    r = inc("summary", "--log", log)
    assert r.returncode == 0 and "total: 9" in r.out


def test_incident_parallel_appends_are_whole_lines(tmp_path):
    log = tmp_path / "i.jsonl"
    code = ("import subprocess,sys\nfor i in range(50):\n"
            "    subprocess.run([sys.executable,sys.argv[1],'incident','add','--file','a.py','--line',str(i),'--context','c'*100,'--log',sys.argv[2]],check=True)\n")
    procs = [subprocess.Popen([sys.executable, "-c", code, str(ENTRY), str(log)]) for _ in range(8)]
    for p in procs:
        assert p.wait() == 0
    assert len(entries(log)) == 400


def test_incident_hotspots(tmp_path):
    log = tmp_path / "i.jsonl"
    for f, n in (("a.py", 10), ("b.py", 5), ("a.py", 10), ("a.py", 3)):
        iadd(log, f, n)
    assert [(e["file"], e["line"]) for e in hot(log, "--files", "a.py")] == [("a.py", 10), ("a.py", 3)]
    log2 = tmp_path / "j.jsonl"
    iadd(log2, "a.py", 1, context="fixed one", resolution="fixed")
    iadd(log2, "a.py", 2, context="open one", resolution="open")
    assert [e["resolution"] for e in hot(log2, "--files", "a.py")] == ["open"]  # resolved locations are not hotspots


# ---- `sl incident resolve --kind K --reason R` closes every open incident of one kind or tool (#416) ----
def test_kind_closes_every_open_incident_of_that_kind(tmp_path):
    log = tmp_path / "i.jsonl"
    for f, n, k in (("src/a.py", 1, "unsure"), ("src/b.py", 2, "unsure"), ("src/c.py", 3, "exception")):
        assert iadd(log, f, n, kind=k, context="boom").returncode == 0
    cp = iresolve(log, "--kind", "unsure", "--reason", "tool artifact")
    assert cp.returncode == 0, cp.both
    assert cp.out.splitlines() == ["resolved src/a.py:1", "resolved src/b.py:2", "closed 2 of kind unsure (resolved)"]
    assert [(e["file"], e["line"], e["kind"], e["resolution"], e["context"]) for e in entries(log)[3:]] == [
        ("src/a.py", 1, "unsure", "resolved", "resolved: tool artifact"), ("src/b.py", 2, "unsure", "resolved", "resolved: tool artifact")]
    assert open_count(tmp_path, log) == "open incidents: 1 (1 distinct)"


def test_probe_and_contract_name_the_tool_that_logged_them(tmp_path):
    log = tmp_path / "i.jsonl"
    for f, n, k, a in (("src/x.py", 5, "exception", "probe_run"), ("src/y.py", 6, "perf", "probe_run"),
                       ("src/z.py", 7, "exception", "pt_review"), ("src/w.py", 8, "exception", "implementer")):
        assert iadd(log, f, n, kind=k, context="boom", agent=a).returncode == 0
    cp = iresolve(log, "--kind", "probe", "--reason", "probe false positive")
    assert cp.out.splitlines() == ["resolved src/x.py:5", "resolved src/y.py:6", "closed 2 of kind probe (resolved)"], cp.both
    cp = iresolve(log, "--kind", "contract", "--reason", "contract-check artifact", "--resolution", "wontfix")
    assert cp.out.splitlines() == ["wontfix src/z.py:7", "closed 1 of kind contract (wontfix)"], cp.both
    assert open_count(tmp_path, log) == "open incidents: 1 (1 distinct)"
    log2 = tmp_path / "j.jsonl"
    iadd(log2, "src/x.py", 5, kind="exception", agent="probe_run")
    iadd(log2, "src/w.py", 8, kind="exception", agent="implementer")
    cp = iresolve(log2, "--kind", "probe_run", "--ruling", "artifact")
    assert cp.out.splitlines() == ["resolved src/x.py:5", "closed 1 of kind probe_run (resolved)"], cp.both


def test_kind_unknown_and_repeated_locations(tmp_path):
    log = tmp_path / "i.jsonl"
    log.write_text(json.dumps({"file": "src/k.py", "line": 4, "context": "no kind"}) + "\n", encoding="utf-8")
    cp = iresolve(log, "--kind", "unknown", "--ruling", "artifact")
    assert cp.out.splitlines() == ["resolved src/k.py:4", "closed 1 of kind unknown (resolved)"], cp.both
    log2 = tmp_path / "j.jsonl"
    iadd(log2, "src/a.py", 1, kind="unsure", context="first")
    iadd(log2, "src/a.py", 1, kind="unsure", context="again")
    cp = iresolve(log2, "--kind", "unsure", "--reason", "r")
    assert cp.out.splitlines() == ["resolved src/a.py:1", "closed 1 of kind unsure (resolved)"] and len(entries(log2)) == 3
    log3 = tmp_path / "k.jsonl"
    iadd(log3, "src/a.py", 1, kind="unsure")
    assert iresolve(log3, "--file", "src/a.py", "--line", "1", "--ruling", "done").returncode == 0
    cp = iresolve(log3, "--kind", "unsure", "--reason", "r")
    assert cp.returncode == 2 and "no open incident of kind unsure; none is open" in cp.err and len(entries(log3)) == 2


def test_no_match_names_the_open_kinds_and_agents(tmp_path):
    log = tmp_path / "i.jsonl"
    iadd(log, "src/x.py", 5, kind="exception", agent="probe_run")
    iadd(log, "src/y.py", 6, kind="perf", agent="probe_run")
    iadd(log, "src/z.py", 7, kind="exception")
    cp = iresolve(log, "--kind", "flaky", "--reason", "r")
    assert cp.returncode == 2 and "no open incident of kind flaky; open by kind: exception=2, perf=1; by agent: probe_run=2" in cp.err
    assert len(entries(log)) == 3


def test_resolve_argument_errors(tmp_path):
    log = tmp_path / "i.jsonl"
    iadd(log, "src/a.py", 1, kind="unsure")
    for extra in (["--file", "src/a.py"], ["--line", "1"], ["--file", "src/a.py", "--line", "1"]):
        cp = iresolve(log, "--kind", "unsure", "--reason", "r", *extra)
        assert cp.returncode == 2 and "give --file F --line N, or --kind K, not both" in cp.err
    for extra in ([], ["--file", "src/a.py"], ["--line", "1"]):
        cp = iresolve(log, "--reason", "r", *extra)
        assert cp.returncode == 2 and "give --file F --line N, or --kind K" in cp.err
    cp = iresolve(log, "--file", "src/a.py", "--line", "1")
    assert cp.returncode == 2 and "give the ruling: --ruling TEXT (or --reason TEXT)" in cp.err
    assert len(entries(log)) == 1
    cp = iresolve(log, "--file", "src/a.py", "--line", "1", "--reason", "obsolete")
    assert cp.returncode == 0 and cp.out.strip() == "resolved src/a.py:1", cp.both
    assert entries(log)[-1]["context"] == "resolved: obsolete"
    cp = inc("resolve", "--help")
    assert "--kind" in cp.out and "--reason" in cp.out and "probe" in cp.out and "contract" in cp.out


# ---- `--plan P` anywhere is accepted and ignored ----
@pytest.fixture
def ienv(tmp_path, monkeypatch):
    for v in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(v, raising=False)
    log = tmp_path / "i.jsonl"
    assert incident.main(["add", "--file", "a.py", "--line", "3", "--context", "c", "--log", str(log)]) == 0
    assert incident.main(["add", "--file", "b.py", "--line", "5", "--context", "c", "--log", str(log)]) == 0
    return log, tmp_path / "other" / ".superlite"


def test_hotspots_accepts_plan_anywhere(ienv, capsys):
    log, other = ienv
    capsys.readouterr()
    assert incident.main(["hotspots", "--log", str(log)]) == 0
    base = capsys.readouterr().out
    assert len(base.splitlines()) == 2
    for argv in (["hotspots", "--log", str(log), "--plan", str(other)], ["--plan", str(other), "hotspots", "--log", str(log)],
                 ["hotspots", "--plan=" + str(other), "--log", str(log)], ["hotspots", "--log", str(log), "--plan", "x", "--plan=y"]):
        assert incident.main(argv) == 0
        assert capsys.readouterr().out == base


def test_add_resolve_summary_with_plan(ienv, capsys):
    log, other = ienv
    assert incident.main(["add", "--file", "c.py", "--line", "1", "--context", "x", "--log", str(log), "--plan", str(other)]) == 0
    assert len(log.read_text().splitlines()) == 3 and not other.exists()
    assert incident.main(["resolve", "--file", "a.py", "--line", "3", "--ruling", "r", "--log", str(log), "--plan", str(other)]) == 0
    capsys.readouterr()
    assert incident.main(["summary", "--log", str(log), "--plan=" + str(other)]) == 0
    assert capsys.readouterr().out.startswith("total: 4")


@pytest.mark.parametrize("tail", [["--log", "{L}", "--plan"], ["--plan", "--log", "{L}"]])
def test_valueless_plan_is_usage_error(ienv, capsys, tail):
    log, _ = ienv
    capsys.readouterr()
    assert incident.main(["hotspots"] + [t.replace("{L}", str(log)) for t in tail]) == 2
    cap = capsys.readouterr()
    assert cap.err == "usage: incident.py add|resolve|hotspots|summary ... [--plan P]\n" and cap.out == ""


def test_incident_help_and_sl_names_plan(ienv, tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        incident.main(["--help"])
    assert e.value.code == 0 and "--plan P (anywhere): accepted and ignored" in capsys.readouterr().out
    log, _ = ienv
    r = subprocess.run([str(SCRIPTS / "sl"), "incident", "hotspots", "--files", "a.py", "--log", str(log), "--plan", ".superlite"],
                       cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0 and "unrecognized arguments" not in r.stderr, r.stderr
    out = r.stdout.splitlines()
    assert len(out) == 1 and json.loads(out[0])["file"] == "a.py"


# ---- `sl incident resolve` closes an open incident with a ruling (#116); the reviewer brief names the kinds (#85) ----
def test_resolve_closes_the_open_incident_with_the_ruling(tmp_path):
    log = tmp_path / "i.jsonl"
    assert iadd(log, "src/model.swift", 42, kind="spec-ambiguity", context="Produces type unclear").returncode == 0
    assert "src/model.swift:42" in finish_out(tmp_path, log)
    assert "incident resolve --file F --line N --ruling" in finish_out(tmp_path, log)
    cp = iresolve(log, "--file", "src/model.swift", "--line", "42", "--ruling", "type renamed by review ruling")
    assert cp.returncode == 0, cp.both
    last = entries(log)[-1]
    assert (last["file"], last["line"], last["kind"], last["resolution"]) == ("src/model.swift", 42, "spec-ambiguity", "resolved")
    assert "type renamed by review ruling" in last["context"] and "src/model.swift:42" not in finish_out(tmp_path, log)


def test_resolve_windows_path_and_missing_location(tmp_path):
    log = tmp_path / "i.jsonl"
    iadd(log, "src/a.py", 3, kind="unsure")
    cp = iresolve(log, "--file", "src/a.py", "--line", "4", "--ruling", "x")
    assert cp.returncode == 2 and "src/a.py:4" in cp.err and "src/a.py:3" in cp.err and len(entries(log)) == 1, cp.err
    cp = iresolve(log, "--file", "src\\a.py", "--line", "3", "--ruling", "obsolete", "--resolution", "wontfix")
    assert cp.returncode == 0, cp.both
    assert (entries(log)[-1]["file"], entries(log)[-1]["resolution"]) == ("src/a.py", "wontfix")


def test_the_open_list_uses_the_newest_entry_per_location(tmp_path):
    log = tmp_path / "i.jsonl"
    iadd(log, "src/a.py", 3, kind="unsure", resolution="open")
    iadd(log, "src/a.py", 3, kind="unsure", resolution="fixed")  # closed later: not open
    iadd(log, "src/b.py", 7, kind="unsure", resolution="partial")  # not a resolved value: open, as the packet counts it
    cp = iresolve(log, "--file", "src/c.py", "--line", "1", "--ruling", "x")
    assert cp.returncode == 2 and "src/b.py:7" in cp.err and "src/a.py:3" not in cp.err, cp.err
    log2 = tmp_path / "v.jsonl"
    iadd(log2, "src/a.py", 3, kind="verified", context="checked")  # a `verified` entry is no incident
    assert iresolve(log2, "--file", "src/a.py", "--line", "3", "--ruling", "x").returncode == 2 and len(entries(log2)) == 1


def test_the_package_reviewer_brief_names_the_kinds_and_resolve():
    text = (SCRIPTS.parents[2] / "agents" / "package-reviewer.md").read_text(encoding="utf-8")
    assert not [k for k in incident.KINDS if f"`{k}`" not in text and f"--kind {k}`" not in text]
    assert "incident resolve" in text


# ---- #1506: resolve, the review packet and finish agree on which incidents are open ----
IFILE = "tests/test_a.py"


@pytest.fixture
def irepo(tmp_path, monkeypatch):
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, capture_output=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / IFILE).write_text("def test_x():\n    assert True\n", encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    return tmp_path


def write_summary(sl, started):
    (sl / "test-summary.json").write_text(json.dumps(
        {"started": started, "mode": "fast", "passed": 1, "failed": 0, "files": {IFILE: [1, 0]}, "failures": []}), encoding="utf-8")


def iseed(repo, e1_file=IFILE):
    sl = repo / ".superlite"
    t0 = time.time() - 100
    e1 = {"file": e1_file, "line": 5, "agent": "pt_review", "kind": "exception", "context": "boom", "resolution": "open", "epoch": t0}
    e2 = {"file": IFILE, "line": 5, "agent": "run_tests", "kind": "test-failure", "context": f"{IFILE}::test_x failed",
          "resolution": "open", "epoch": t0 + 1}
    (sl / "incidents.jsonl").write_text("".join(json.dumps(e) + "\n" for e in (e1, e2)), encoding="utf-8")
    write_summary(sl, t0 + 2)
    return sl / "incidents.jsonl"


def root_of(repo):
    return Path(subprocess.run(["git", "-C", str(repo), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip())


def open_locs(log, repo):
    root = root_of(repo)
    runs = [pt_review.norm_summary(s, root) for s in pt_review.run_summaries(log.parent / "test-summary.json")]
    return {(e["file"], e["line"]) for e in pt_review.open_entries(pt_review.read_incidents(log, root), runs)}


def finish_locs(log):
    return {(e["file"], e["line"]) for e in finish.open_incidents(log, pt_review.run_summaries(log.parent / "test-summary.json"))}


def rresolve(log, *args):
    return run(INCIDENT, "resolve", *args, "--log", log, cwd=log.parent.parent)


def iput(log, **kw):
    e = {"file": IFILE, "line": 5, "agent": "pt_review", "kind": "exception", "context": "x", "resolution": "open", "epoch": time.time()}
    e.update(kw)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(e) + "\n")


def packet_section1(repo, log):
    (repo / "spec.md").write_text("# spec\n", encoding="utf-8")
    out = repo / "packet.md"
    assert pt_review.main(["packet", "--root", str(repo), "--log", str(log), "--out", str(out), "--wait-timeout", "1",
                           "--inline", "--spec", str(repo / "spec.md")]) == 0
    return out.read_text(encoding="utf-8").split("## 1. Open incidents", 1)[1].split("\n## 2.", 1)[0]


def test_ruling_survives_a_later_green_run(irepo):
    log = iseed(irepo)
    assert rresolve(log, "--file", IFILE, "--line", 5, "--ruling", "R").returncode == 0
    record = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    green = {"started": record["epoch"] + 1, "files": {IFILE: [1, 0]}, "failures": []}
    assert pt_review.stale_in_run(record, [green]) is False and pt_review.stale_test_failure(record, green) is False


def test_resolve_by_spot_closes_exception_in_packet(irepo):
    log = iseed(irepo)
    assert rresolve(log, "--file", IFILE, "--line", 5, "--ruling", "R").returncode == 0
    write_summary(log.parent, time.time() + 1)
    assert [e for e in finish.open_incidents(log, pt_review.run_summaries(log.parent / "test-summary.json")) if (e["file"], e["line"]) == (IFILE, 5)] == []
    assert open_locs(log, irepo) == set()
    cp = rresolve(log, "--kind", "exception", "--reason", "R")
    assert cp.returncode == 2 and "no open incident of kind exception" in cp.err, cp.both


@pytest.mark.parametrize("absolute", [False, True])
def test_kind_exception_and_absolute_spelling(irepo, absolute):
    log = iseed(irepo, e1_file=str(root_of(irepo) / IFILE)) if absolute else iseed(irepo)
    cp = rresolve(log, "--file", IFILE, "--line", 5, "--ruling", "R") if absolute else rresolve(log, "--kind", "exception", "--reason", "R")
    assert cp.returncode == 0, cp.both
    assert absolute or "closed 1 of kind exception" in cp.out
    assert open_locs(log, irepo) == set()


def test_packet_incident_and_finish_agree(irepo):
    log = iseed(irepo)
    assert open_locs(log, irepo) == finish_locs(log) == {(IFILE, 5)}
    assert rresolve(log, "--file", IFILE, "--line", 5, "--ruling", "R").returncode == 0
    assert open_locs(log, irepo) == finish_locs(log)
    write_summary(log.parent, time.time() + 1)
    assert open_locs(log, irepo) == finish_locs(log) == set()
    log2 = iseed(irepo)
    assert rresolve(log2, "--kind", "exception", "--reason", "R").returncode == 0
    assert open_locs(log2, irepo) == finish_locs(log2) == set()


def test_partial_is_open_and_two_kinds_close_in_one_record(irepo):
    log = irepo / ".superlite" / "incidents.jsonl"
    iput(log, resolution="partial")
    assert open_locs(log, irepo) == {(IFILE, 5)}
    assert rresolve(log, "--kind", "exception", "--reason", "R").returncode == 0
    assert open_locs(log, irepo) == set()
    log.unlink()
    iput(log, kind="exception", epoch=time.time() - 30)
    iput(log, kind="perf", agent="T1", epoch=time.time() - 20)
    n = len(entries(log))
    assert rresolve(log, "--kind", "exception", "--reason", "R").returncode == 0
    assert len(entries(log)) == n + 1 and open_locs(log, irepo) == set()


def test_reopened_location_closes_only_the_newer_kind(irepo):
    log = irepo / ".superlite" / "incidents.jsonl"
    iput(log, kind="exception", epoch=time.time() - 30)
    assert rresolve(log, "--file", IFILE, "--line", 5, "--ruling", "R").returncode == 0
    iput(log, kind="perf", agent="T1", epoch=time.time() - 10)
    before = log.read_text(encoding="utf-8")
    cp = rresolve(log, "--kind", "exception", "--reason", "R")
    assert cp.returncode == 2 and log.read_text(encoding="utf-8") == before, cp.both
    assert rresolve(log, "--kind", "perf", "--reason", "R").returncode == 0
    assert open_locs(log, irepo) == set()


@pytest.mark.parametrize("case", ["gone", "ledger"])
def test_not_bulk_resolved(irepo, case):
    log = irepo / ".superlite" / "incidents.jsonl"
    if case == "gone":
        iput(log, file="tests/gone.py")
    else:
        iput(log)
        (irepo / ".superlite" / "progress.md").write_text(f"- Ruling: {IFILE}:5 is fine\n", encoding="utf-8")
    before = log.read_text(encoding="utf-8")
    cp = rresolve(log, "--kind", "exception", "--reason", "R")
    assert cp.returncode == 2 and log.read_text(encoding="utf-8") == before, cp.both


def test_resolve_record_by_run_tests_is_never_outdated(irepo):
    log = irepo / ".superlite" / "incidents.jsonl"
    iput(log, kind="test-failure", agent="run_tests", resolution="fixed", context="fixed: R", epoch=time.time() - 100)
    entry = entries(log)[0]
    assert pt_review.is_ruling(entry) and pt_review.outdated_incidents(root_of(irepo), [entry], {IFILE}) == []


def test_real_packet_before_and_after_resolve(irepo):
    log = iseed(irepo)
    assert f"{IFILE}:5" in packet_section1(irepo, log)
    assert rresolve(log, "--file", IFILE, "--line", 5, "--ruling", "R").returncode == 0
    assert f"{IFILE}:5" not in packet_section1(irepo, log)
    write_summary(log.parent, time.time() + 1)
    assert f"{IFILE}:5" not in packet_section1(irepo, log)


# ---- #2009: `sl incident summary` counts effective open incidents and retains historical totals ----
def _summary_map(log: Path, cwd: Path) -> dict[str, str]:
    cp = run(INCIDENT, "summary", "--log", log, cwd=cwd)
    assert cp.returncode == 0, cp.both
    return dict(ln.split(": ", 1) for ln in cp.out.splitlines())


def test_summary_2009_superseded_red_runs_agree_with_resolve(irepo):
    sl = irepo / ".superlite"
    log = sl / "incidents.jsonl"
    t0 = time.time() - 100
    rows = [{"file": IFILE, "line": 2, "agent": "run_tests", "kind": "test-failure",
             "context": f"{IFILE}::test_x failed", "resolution": "open", "epoch": t0 + i} for i in range(4)]
    log.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    before = log.read_text(encoding="utf-8")
    write_summary(sl, t0 + 20)
    m = _summary_map(log, irepo)
    assert m["total"] == "4" and m["open"] == "0"
    assert m["kind"] == "" and m["resolution"] == "" and m["files"] == ""
    assert m["historical_kind"] == "test-failure=4"
    assert m["historical_resolution"] == "open=4"
    assert m["historical_files"] == f"{IFILE}=4"
    assert log.read_text(encoding="utf-8") == before  # log never rewritten
    cp = rresolve(log, "--kind", "test-failure", "--ruling", "clear")
    assert cp.returncode == 2 and "none is open" in cp.err


def test_summary_2009_resolved_reopened_unresolved_and_verified(irepo):
    sl = irepo / ".superlite"
    log = sl / "incidents.jsonl"
    t0 = time.time() - 100
    # 1) Explicitly resolved incident
    iput(log, kind="exception", resolution="open", epoch=t0)
    assert rresolve(log, "--file", IFILE, "--line", 5, "--ruling", "fixed").returncode == 0
    m = _summary_map(log, irepo)
    assert m["total"] == "2" and m["open"] == "0" and m["resolution"] == ""
    assert "open=1" in m["historical_resolution"] and "resolved=1" in m["historical_resolution"]
    assert rresolve(log, "--kind", "exception", "--ruling", "again").returncode == 2
    # 2) Reopened + current unresolved (partial + omitted resolution) + verified row
    now = time.time()
    iput(log, kind="exception", resolution="partial", epoch=now + 10)
    iput(log, line=9, kind="test-failure", agent="run_tests", context=f"{IFILE}::test_x failed", resolution="", epoch=now + 20)
    iput(log, line=0, kind="verified", resolution="", epoch=now + 25)
    m = _summary_map(log, irepo)
    assert m["total"] == "5" and m["open"] == "2"
    assert m["kind"] == "exception=1, test-failure=1"
    assert m["resolution"] == "open=1, partial=1"
    assert m["files"] == f"{IFILE}=2"
    assert "verified=1" in m["historical_kind"] and "verified" not in m["kind"]
    cp = rresolve(log, "--kind", "test-failure", "--ruling", "clear")
    assert cp.returncode == 0 and "closed 1 of kind test-failure" in cp.out
    m2 = _summary_map(log, irepo)
    assert m2["open"] == "1" and m2["kind"] == "exception=1" and m2["resolution"] == "partial=1"


def test_summary_2009_single_snapshot_row_without_line_and_stale_pointer_order(irepo):
    sl = irepo / ".superlite"
    log = sl / "incidents.jsonl"
    t0 = time.time() - 100
    # Row without `line` field must count in both total and open (open <= total)
    log.write_text(json.dumps({"file": IFILE, "context": "no line key", "kind": "flaky", "epoch": t0}) + "\n", encoding="utf-8")
    m = _summary_map(log, irepo)
    assert m["total"] == "1" and m["open"] == "1" and int(m["open"]) <= int(m["total"])
    # Stale .latest pointing to older failed bg full run must not hide newer passing fg full run for incident staleness
    log.write_text(json.dumps({"file": IFILE, "line": 2, "agent": "run_tests", "kind": "test-failure",
                               "context": f"{IFILE}::test_x failed", "resolution": "open", "epoch": t0}) + "\n", encoding="utf-8")
    bg = sl / "test-summary-20261212T100000-1-abcdef.json"
    bg.write_text(json.dumps({"started": t0 + 5, "mode": "full", "passed": 0, "failed": 1, "skipped": 0,
                              "files": {IFILE: [0, 1]}, "failures": [f"{IFILE}::test_x: boom"]}), encoding="utf-8")
    (sl / "test-summary.latest").write_text(json.dumps({"id": "bg1", "summary": str(bg), "started": t0 + 5, "mode": "full"}), encoding="utf-8")
    fg = {"started": t0 + 20, "mode": "full", "passed": 1, "failed": 0, "skipped": 0, "files": {IFILE: [1, 0]}, "failures": []}
    (sl / "test-summary.json").write_text(json.dumps(fg), encoding="utf-8")
    (sl / "test-summary-full.json").write_text(json.dumps(fg), encoding="utf-8")
    m2 = _summary_map(log, irepo)
    assert m2["open"] == "0" and m2["total"] == "1"
    assert rresolve(log, "--kind", "test-failure", "--ruling", "clear").returncode == 2


def test_absolute_only_spelling_is_kept_by_a_relative_resolve(irepo):
    absolute = str(root_of(irepo) / IFILE)
    log = irepo / ".superlite" / "incidents.jsonl"
    iput(log, file=absolute)
    assert rresolve(log, "--file", IFILE, "--line", 5, "--ruling", "R").returncode == 0
    assert entries(log)[-1]["file"] == absolute


def test_outdated_failure_is_not_bulk_resolved_as_in_the_packet(irepo):
    log = irepo / ".superlite" / "incidents.jsonl"
    t = time.time() - 100
    iput(log, kind="exception", epoch=t)
    iput(log, kind="test-failure", agent="run_tests", context=f"{IFILE}::test_x: boom", epoch=t + 1)
    (log.parent / "test-summary.json").write_text(json.dumps(
        {"started": t + 2, "mode": "fast", "passed": 0, "failed": 1, "files": {IFILE: [0, 1]}, "failures": [f"{IFILE}::test_x: boom"]}), encoding="utf-8")
    (irepo / IFILE).write_text("def test_x():\n    assert 1\n", encoding="utf-8")  # edited after the failing run, not rerun
    section1 = packet_section1(irepo, log)
    assert f"{IFILE}:5" in section1 and "test_x: boom" not in section1  # the packet moved the failure out
    before = log.read_text(encoding="utf-8")
    cp = rresolve(log, "--kind", "test-failure", "--reason", "R")
    assert cp.returncode == 2 and "no open incident of kind test-failure" in cp.err and log.read_text(encoding="utf-8") == before, cp.both


def test_numeric_failures_summary_keeps_explicit_resolve(irepo):
    log = irepo / ".superlite" / "incidents.jsonl"
    t = time.time() - 100
    os.utime(irepo / IFILE, (t - 100, t - 100))  # the test file is older than the failure: not outdated
    iput(log, kind="test-failure", agent="run_tests", context=f"{IFILE}::test_x: boom", epoch=t)
    (log.parent / "test-summary.json").write_text(json.dumps(
        {"started": t + 1, "mode": "fast", "passed": 0, "failed": 1, "files": {IFILE: [0, 1]}, "failures": 3}), encoding="utf-8")
    assert rresolve(log, "--file", IFILE, "--line", 5, "--ruling", "R").returncode == 0
    assert pt_review.is_ruling(entries(log)[-1])


# ---- who orchestrates: the human/AI gate on lint --stable, dispatch, wave0 and build_prime; finish line; bench prompts ----
REPO = SCRIPTS.parents[2]
AI_LINE = "Orchestrator: AI, do not ask me to choose or to approve."
NO_REPLY = "BLOCKED: no human approval reply since the review plan was written; show the plan, ask the human to reply approve, end your turn"
BLOCK = "BLOCKED: human orchestrator selected, show the plan, ask for approval, then run sl orchestrator approve"


def reply(tmp_path, review, approves=True, offset_ms=5000, text="approve"):
    """One line of .superlite/human-replies.jsonl as the UserPromptSubmit hook writes it (t relative to the review file's mtime)."""
    t = int(Path(review).stat().st_mtime * 1000) + offset_ms
    f = tmp_path / ".superlite" / "human-replies.jsonl"
    f.parent.mkdir(exist_ok=True)
    with f.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"t": t, "approves": approves, "text": text}) + "\n")


def review_file(tmp_path, name="plan.review.md"):
    f = tmp_path / "docs" / "plans" / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("# Review plan\n\n## Summary\nA word counter.\n", encoding="utf-8")
    return f


def orch(tmp_path, *args):
    return run(ORCH, *args, "--plan", tmp_path / "plan.md", cwd=tmp_path)


def approve_human(tmp_path, by="human", review=None):
    """A real approval: a review plan, a fresh approving human reply, then approve --review."""
    f = review or review_file(tmp_path)
    reply(tmp_path, f)
    return orch(tmp_path, "approve", "--by", by, "--review", f)


def ostate(tmp_path):
    return json.loads((tmp_path / ".superlite" / "orchestrator.json").read_text(encoding="utf-8"))


def gated(tmp_path, p):
    """The four gated tools, each as (name, process)."""
    sl = tmp_path / ".superlite"
    return {
        "lint --stable": run("plan_tools", "lint", "--stable", "--plan", p, cwd=tmp_path),
        "dispatch": run(DISPATCH, "--plan", p, "--pool", sl / "pool.json", "--ledger", sl / "progress.md", cwd=tmp_path),
        "wave0": run("wave0", "--plan", p, cwd=tmp_path),
        "build_prime": run(BUILD_PRIME, "--plan", p, "--out", sl / "prime.md", cwd=tmp_path),
    }


def finish_text(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    (sl / "progress.md").write_text("# Progress ledger\n", encoding="utf-8")
    return run(FINISH, "--ledger", sl / "progress.md", "--log", sl / "i.jsonl", cwd=tmp_path).out


def test_each_gated_tool_is_blocked_in_human_mode_and_runs_after_approve(tmp_path):
    p = mech_plan(tmp_path, 2)
    assert "human" in orch(tmp_path, "set", "human").out
    for name, cp in gated(tmp_path, p).items():
        assert cp.returncode == 4, (name, cp.both)
        assert BLOCK in cp.err and len(cp.err.strip().splitlines()) == 1, name
    assert not (tmp_path / ".superlite" / "stable.json").exists() and not (tmp_path / ".superlite" / "briefs").exists()
    ap = approve_human(tmp_path, "carol")
    assert ap.returncode == 0 and "human, approved" in ap.out and "carol" in ap.out
    for name, cp in gated(tmp_path, p).items():
        assert cp.returncode in (0, 1) and BLOCK not in cp.both, (name, cp.both)  # lint may exit 1 for FIX tasks, never 4
    assert (tmp_path / ".superlite" / "stable.json").exists()


def test_schedule_prune_and_plain_lint_stay_allowed_in_human_mode(tmp_path):
    p = mech_plan(tmp_path, 2)
    orch(tmp_path, "set", "human")
    for args in (("schedule", "--plan", p, "--insert"), ("prune", "--plan", p), ("lint", "--plan", p)):
        cp = run("plan_tools", *args, cwd=tmp_path)
        assert BLOCK not in cp.both and cp.returncode != 4, (args, cp.both)
    assert "%% schedule" in p.read_text(encoding="utf-8")


def test_ai_mode_and_no_file_are_ungated(tmp_path):
    p = mech_plan(tmp_path, 2)
    for name, cp in gated(tmp_path, p).items():  # no orchestrator.json
        assert BLOCK not in cp.both, (name, cp.both)
    orch(tmp_path, "set", "ai")
    st = ostate(tmp_path)
    assert st["mode"] == "ai" and st["approved"] is True and st["by"] == "user" and st["time"]
    for name, cp in gated(tmp_path, p).items():
        assert BLOCK not in cp.both, (name, cp.both)
    assert orch(tmp_path, "approve").returncode == 2  # approve is for human mode only


def test_approve_needs_human_mode(tmp_path):
    cp = orch(tmp_path, "approve")
    assert cp.returncode == 2 and "human mode only" in cp.err


def test_status_lines(tmp_path):
    assert "not set (ungated)" in orch(tmp_path, "status").out
    orch(tmp_path, "set", "human")
    assert "human, awaiting approval" in orch(tmp_path, "status").out
    assert "no approving human reply yet" in orch(tmp_path, "status").out
    approve_human(tmp_path)
    assert "human, approved" in orch(tmp_path, "status").out
    orch(tmp_path, "set", "ai")
    assert orch(tmp_path, "status").out.startswith("orchestrator: AI")


def test_set_ai_can_record_the_headless_default_as_a_ruling(tmp_path):
    ruling = "orchestrator defaulted to AI - headless run, no human can answer - cost if wrong: none"
    orch(tmp_path, "set", "ai", "--by", "coordinator", "--ruling", ruling)
    assert (tmp_path / ".superlite" / "progress.md").read_text(encoding="utf-8").strip() == f"Ruling: {ruling}"


def test_finish_reports_the_mode_and_the_approval_time(tmp_path):
    assert "orchestrator: not set (ungated)" in finish_text(tmp_path)
    orch(tmp_path, "set", "human")
    assert "orchestrator: human, awaiting approval" in finish_text(tmp_path)
    approve_human(tmp_path, "dana")
    st = ostate(tmp_path)
    assert f"orchestrator: human, approved {st['approved_time']} by dana" in finish_text(tmp_path)
    orch(tmp_path, "set", "ai")
    assert "orchestrator: AI" in finish_text(tmp_path)


def test_every_bench_prompt_says_the_orchestrator_is_ai():
    b = REPO / "bench"
    files = sorted([*b.glob("prompt*.md"), *b.glob("tasks/*/prompt*.md")])
    assert len(files) >= 10
    assert not [str(f.relative_to(REPO)) for f in files if AI_LINE not in f.read_text(encoding="utf-8")]


def test_skills_name_both_orchestrators():
    skills = REPO / "skills"
    brain = (skills / "brainstorming" / "SKILL.md").read_text(encoding="utf-8")
    assert "Human orchestrator: I approve the plan before it runs" in brain and "AI orchestrator: asks only major questions while planning, then hands off" in brain
    assert "ONE `AskUserQuestion` call" in brain
    plans = (skills / "writing-plans" / "SKILL.md").read_text(encoding="utf-8")
    assert "**Human orchestrator**" in plans and "**AI orchestrator**" in plans and "A human approves" not in plans
    assert "hands off: the user pre-approved" not in plans  # a chosen AI orchestrator still asks major questions while planning


# ---- review plan (human orchestrator, phase 1) ----
REVIEW = REPO / "skills" / "writing-plans" / "review-plan.md"


def test_approve_review_records_path_and_sha256(tmp_path):
    orch(tmp_path, "set", "human")
    f = review_file(tmp_path)
    reply(tmp_path, f)
    cp = orch(tmp_path, "approve", "--by", "erin", "--review", f)
    assert cp.returncode == 0, cp.both
    st = ostate(tmp_path)
    assert st["review_path"] == str(f).replace("\\", "/") and st["review_sha256"] == hashlib.sha256(f.read_bytes()).hexdigest()
    assert st["approved"] is True and st["approved_by"] == "erin" and f"review plan {st['review_path']}" in cp.out


def test_approve_refusals(tmp_path):
    orch(tmp_path, "set", "human")
    cp = orch(tmp_path, "approve", "--review", tmp_path / "nope.review.md")
    assert cp.returncode == 2 and "review plan not found" in cp.err
    assert ostate(tmp_path)["approved"] is False and "review_path" not in ostate(tmp_path)
    assert "awaiting approval" in orch(tmp_path, "status").out
    f = review_file(tmp_path)
    cp = orch(tmp_path, "approve", "--review", f)
    assert cp.returncode == 3 and cp.err.strip() == NO_REPLY
    assert ostate(tmp_path)["approved"] is False and "review_path" not in ostate(tmp_path)
    assert "no qualifying human reply yet" in orch(tmp_path, "status", "--review", f).out
    reply(tmp_path, f)  # even with a fresh approving reply
    cp = orch(tmp_path, "approve", "--by", "frank")
    assert cp.returncode == 2 and "write the review plan first" in cp.err and ostate(tmp_path)["approved"] is False


def test_approve_refuses_stale_or_non_approving_replies(tmp_path):
    orch(tmp_path, "set", "human")
    f = review_file(tmp_path)
    reply(tmp_path, f, offset_ms=-60_000)  # the human said approve before the plan was (re)written
    cp = orch(tmp_path, "approve", "--review", f)
    assert cp.returncode == 3 and "no human approval reply since the review plan was written" in cp.err
    assert "no qualifying human reply yet" in orch(tmp_path, "status", "--review", f).out
    reply(tmp_path, f, approves=False, text="change the storage to a database")
    assert orch(tmp_path, "approve", "--review", f).returncode == 3 and ostate(tmp_path)["approved"] is False
    reply(tmp_path, f, approves=True, offset_ms=9000, text="approve")
    out = orch(tmp_path, "status", "--review", f).out
    assert "awaiting approval" in out and "approving reply at" in out
    cp = orch(tmp_path, "approve", "--by", "gina", "--review", f)
    assert cp.returncode == 0, cp.both
    assert ostate(tmp_path)["approved"] is True and ostate(tmp_path)["approved_by"] == "gina"


def test_status_and_finish_show_the_review_plan_path(tmp_path):
    orch(tmp_path, "set", "human")
    f = review_file(tmp_path)
    reply(tmp_path, f)
    orch(tmp_path, "approve", "--review", f)
    path = str(f).replace("\\", "/")
    assert f"review plan {path}" in orch(tmp_path, "status").out and f"review plan {path}" in finish_text(tmp_path)
    p = mech_plan(tmp_path, 2)
    assert BLOCK not in run("plan_tools", "lint", "--stable", "--plan", p, cwd=tmp_path).both  # the gate opened


REQUIRED_SECTIONS = ["## Summary", "## What you will get", "## What will be built", "## How it fits together", "## How it gets built",
                     "## Decisions you can change", "## Risks", "## Out of scope", "## How we will know it works", "## Rough time and cost"]


def test_review_plan_template_names_every_required_section_and_has_two_diagrams():
    text = REVIEW.read_text(encoding="utf-8")
    for h in REQUIRED_SECTIONS:
        assert h in text, h
    assert text.count("```mermaid") >= 2  # the example carries both diagrams
    for word in ("Size (S/M/L)", "at most 12 nodes", "rough until", "Do not", "Do\n", "five-line summary", "sha256", "**Review plan:**"):
        assert word in text, word


def test_skills_mention_both_phases_and_the_hard_rule():
    skills = REPO / "skills"
    plans = "\n".join(p.read_text(encoding="utf-8") for p in sorted((skills / "writing-plans").glob("*.md")))
    brain = (skills / "brainstorming" / "SKILL.md").read_text(encoding="utf-8")
    sdd = (skills / "subagent-driven-development" / "SKILL.md").read_text(encoding="utf-8")
    ref = (skills / "subagent-driven-development" / "orchestrator.md").read_text(encoding="utf-8")
    review = REVIEW.read_text(encoding="utf-8")
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    for text in (plans, brain):
        assert ".review.md" in text and "review-plan.md" in text and "approve --review" in text
        assert "not AskUserQuestion" in text and "END THE TURN" in text and "Reply approve to start, or tell me what to change" in text
    assert "**Review plan:**" in plans and "machine plan" in plans and "machine plan" in brain
    assert "approve --review PATH" in sdd and "review plan" in sdd
    assert "review plan" in readme.lower() and "You approve first" in readme
    assert "nothing is built, dispatched or written (except the review plan) until you reply approve" in readme
    assert "Nothing is built, dispatched or written except this file" in plans and "small requests too" in plans
    assert "even a small request" in brain and "approved review plan" in (skills / "using-superlite" / "SKILL.md").read_text(encoding="utf-8")
    assert "before the human's approving reply" in sdd and "plain text" in sdd
    assert "human-replies.jsonl" in ref and "exit 3" in ref and "The hard rule (human mode)" in ref
    assert "## One-page form (small requests)" in review and "Reply approve to start" in review
    assert "the orchestrator-choice" not in brain  # the choice itself stays an AskUserQuestion batch


SDD_SKILL = REPO / "skills" / "subagent-driven-development" / "SKILL.md"
SDD_CAP = 13650  # the one size cap of the SDD SKILL.md, with headroom (#555); other tests pin phrases, never its size
# Every phrase another test pins in the SDD SKILL.md, so a trim fails here first (#555).
# A test that pins a new SKILL.md phrase adds it here too.
SDD_PINNED = (
    "approved before dispatch", "background agents", "inherit the session's MCP tools",
    "`WAIT FOR T0:`", "hold Tn --reason R", "`<plan>.build-report.md`",
    "`description`", "sl:<repo>-<worktree>-<id>", "fleet name",
    "`unstable=Tn <reason>; rerun sl plan_tools lint --stable`",
    "then run the printed `wait:` line in the foreground (never as a background command) and end the turn only after it reports)",
    "prints `Tn <sha>`, `Tn FAILED` or `Tn: no change since its last checkpoint <sha>` (one task: the SHA)",
    "`depends on unstable <ids>`", "once those ids are committed",
    "Dispatched tasks are frozen: keep blocks byte-identical, else lint says `FROZEN:` (restore them). `MISSED TARGET:` warns",
    "Ask only for an irreversible, destructive, security-sensitive or outward step (merge, push, publish), a major or uncertain decision, or a plan so broken all paths are guesses.",
    "A major or uncertain decision: `AskUserQuestion` at the next step boundary, recommendation first; user away or no answer: hold its tasks, report it unruled.",
    "--for-review", "--package", "review: Tn", "--full", "review:", "--dismiss",
    "uses that run's summary",
    "  G[all tasks reviewed + committed] --> ST[run_tests --full, wait]\n  ST --> PK[packet from its summary]\n",
    "- Every test run is `run_tests ... --background`; wait in Final review 2 and 5.",
    "run_tests --fast PATHS --task Tn --background", "--also F --ruling \"...\"", "trees clean", "zsh",
    "Read <abs>/.superlite/prime.md", "then do this task:", "never paste", "**Wave0:** none", "/scripts/sl", "\"$SL\" fleet on",
    "before the first dispatch", "`fleet.md`", "in-process",
    "report BLOCKED", "never in-process",
    "Fleet mode (user asks): `\"$SL\" fleet on` before the first dispatch, then `fleet.md`: every role a worker, never in-process; missing or BLOCKED: report BLOCKED.",
    "fast path too",
    "status DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED, files, test result, `Red run:` line, open questions\"",
    "ROOT=<abs run root>", "Run root: a worktree", "worktree ensure", "`**Worktree:** none`",
    '"$SL" incident add --agent coordinator --file <task file> --line 0 --context "BLOCKED Tn: <why>"',
    '"$SL" plan_tools packet --inline --spec <spec.md> --base <start-sha>',
    "UI screenshots (`.png`, `.jpg`, `.jpeg`) go in `.superlite/render/` first",
    '"$SL" fleet spawn --role final-reviewer --plan $PLAN', "--label FR<round> --plan $PLAN",
    "verify command (batch: one per member, each with its own `--task Tn` and PATHS, run on its own: `<abs sl> run_tests --fast PATHS --task Tn --background`",
    "Write `.superlite/render/index.md` too, one `- <file>: <caption>` line per current screenshot",
    "`WARNING: TESTS: no test command resolves`", "`\"$SL\" testcmd --propose`", "`**Tests:** fast cmd=`",
    "before DONE remove what you created (simulators, build folders, temp files)", "`-derivedDataPath` folders in your session scratchpad",
    "`--module-cache-hours 24`", "refuse below 20 GB free (warn below 50)",
    "Never pass `model` to a superlite agent.",
    "(or `--affected` for `--fast PATHS`)",
    "a deliverable added, dropped or changed after approval: `Ruling: [scope] <decision> - <why> - <cost if wrong>` (`orchestrator.md` `## Scope rulings`).",
    "clean committed tree", "autocommit apply", "autocommit off", "--trailer", "commits the archives", "`stamp:`", "commit nothing after",
    "never report DONE with uncommitted work", "`status`, `path` reserved", "never critical-path", "never overridden", "(tie: least `context_k`)",
    "hidden checkpoints", "`sl autocommit on`: real", "incident (`fixing.md`)", "refuse before (`orchestrator.md`)", "off the default branch",
    "between `\"$SL\" format_edit start` and `format_edit restore`", "(it undoes edits outside the run's files)",
    "then `run_tests --base-skips` if it skipped tests.",
)


def sdd_text() -> str:
    return SDD_SKILL.read_text(encoding="utf-8")


def test_sdd_skill_cap_and_every_pinned_phrase():
    sdd = sdd_text()
    assert len(sdd) <= SDD_CAP, len(sdd)
    assert not [p for p in SDD_PINNED if p not in sdd]


def test_sdd_final_review_names_fleet_reviewer_inline_packet_and_render():
    final = sdd_text().split("## Final review", 1)[1].split("## Measure and budget", 1)[0]
    step2 = next(ln for ln in final.splitlines() if ln.startswith("2. "))
    step3 = next(ln for ln in final.splitlines() if ln.startswith("3. "))
    assert '"$SL" plan_tools packet --inline --spec <spec.md> --base <start-sha>`, no `--plan`' in step2
    assert "(inline: `--inline --spec" not in step2 and "`.superlite/render/`" in step2 and "`## Render evidence`" in step2
    assert "Fleet on (inline builds too)" in step3 and "Fleet off: Agent `superlite:final-reviewer`" in step3
    assert step3.index("fleet spawn --role final-reviewer") < step3.index("fleet send Wn --brief") < step3.index("Fleet off")
    assert "Start `superlite:final-reviewer` then" not in step3


def test_sdd_incident_line_is_a_full_call_and_its_example_runs(tmp_path):
    line = next(ln for ln in sdd_text().splitlines() if ln.startswith("- Incidents:"))
    assert "`--file`, `--line`, `--context` required" in line and "`incident add --help` lists the kinds" in line
    log = tmp_path / "incidents.jsonl"
    cp = inc("add", "--agent", "coordinator", "--file", "src/a.py", "--line", "0", "--context", "BLOCKED T3: no fixture", "--log", log)
    assert cp.returncode == 0, cp.both
    entry = entries(log)[-1]
    assert (entry["agent"], entry["file"], entry["line"], entry["context"]) == ("coordinator", "src/a.py", 0, "BLOCKED T3: no fixture")


def test_fleet_md_inline_names_the_reviewer_worker():
    t = (REPO / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")
    assert "An inline build without a taskgraph starts no implementer worker (tell the user); its final reviewer is still a worker (`SKILL.md` Final review 3)." in t
    assert "starts no worker: tell the user" not in t


def test_no_other_test_holds_the_sdd_cap():
    tests = Path(__file__).resolve().parents[1]
    me = Path(__file__).resolve()
    assert not [str(p.relative_to(tests)) for p in sorted(tests.rglob("test_*.py")) if p != me and f"<= {SDD_CAP}" in p.read_text(encoding="utf-8")]


# ---- orchestrator end: the run moves into the main checkout's .superlite/runs/<time>-<label>/ with a manifest (#843) ----
def dest_of(line):
    return line.split(" files moved to ", 1)[1].split(";", 1)[0]


@pytest.fixture
def private_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))


def test_end_archives_into_main_checkout(tmp_path, private_home):
    main, wt, sd, plan = make_run(tmp_path)
    line = orchestrator.end(sd)
    assert re.search(r"run ended; \d+ files moved to ", line)
    d = dest_of(line)
    assert d.startswith(str((main / ".superlite" / "runs").resolve())) and re.search(r"-B7$", d)
    names = {p.name for p in Path(d).iterdir()}
    assert {"progress.md", "metrics.jsonl", "stable.json", "briefs", "plan.md", "build-report.md", "build-report.json", "run.json"} <= names
    assert (Path(d) / "briefs" / "T1.md").exists() and not (sd / "runs").exists() and (sd / "briefs" / "lead.md").exists()
    assert plan.exists() and (plan.parent / "p.build-report.md").exists() and (plan.parent / "p.build-report.json").exists()
    m = json.loads((Path(d) / "run.json").read_text())
    assert m["id"] == Path(d).name and m["batch"] == "B7" and m["branch"] == "feat"
    assert m["worktree"] == str(wt.resolve()) and m["plan"] == str(plan.resolve())
    assert re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", m["ended"]) and m["files"] == sorted(p.name for p in Path(d).iterdir())


def test_end_without_brief_or_with_plan_argument(tmp_path, private_home):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _main, _wt, sd, _plan = make_run(tmp_path / "a", brief=None)
    d = Path(dest_of(orchestrator.end(sd)))
    assert d.name.endswith("-wt") and json.loads((d / "run.json").read_text())["batch"] is None
    _main, _wt, sd, plan = make_run(tmp_path / "b", stable=False)
    d = Path(dest_of(orchestrator.end(sd, str(plan))))
    assert (d / "plan.md").exists() and (d / "build-report.md").exists() and (d / "build-report.json").exists()


def test_end_outside_git_and_nothing_to_end(tmp_path, private_home):
    sd = tmp_path / "plain" / ".superlite"
    sd.mkdir(parents=True)
    (sd / "progress.md").write_text("p")
    assert dest_of(orchestrator.end(sd)).startswith(str(sd / "runs"))
    (tmp_path / "r").mkdir()
    main, _wt, sd, _plan = make_run(tmp_path / "r", brief=None)
    for p in list(sd.rglob("*")):
        if p.is_file():
            p.unlink()
    assert "nothing to end" in orchestrator.end(sd) and not (main / ".superlite" / "runs").exists()


def test_end_trims_old_runs(tmp_path, private_home):
    main, _wt, sd, _plan = make_run(tmp_path)
    arch = main / ".superlite" / "runs"
    for n in range(30):
        r = arch / f"20261101-1200{n:02d}"
        r.mkdir(parents=True)
        (r / "progress.md").write_text("p")
        (r / "plan.md").write_text("p")
    assert orchestrator.end(sd).endswith("; 1 older runs trimmed")
    old = arch / "20261101-120000"
    assert (old / "progress.md").exists() and not (old / "plan.md").exists()


def test_lead_batch(tmp_path):
    sd = tmp_path / "sd"
    (sd / "briefs").mkdir(parents=True)
    assert orchestrator.lead_batch(sd) is None
    (sd / "briefs" / "lead.md").write_text("# Lead brief: B222 (run-archive)\n")
    assert orchestrator.lead_batch(sd) == "B222"


def test_cli_end_passes_plan(tmp_path, private_home):
    _main, wt, _sd, plan = make_run(tmp_path, stable=False)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", SUPERLITE_HOME=str(tmp_path / "home"))
    r = subprocess.run([sys.executable, str(ENTRY), ORCH, "end", "--plan", str(plan)], capture_output=True, text=True, cwd=wt, env=env, timeout=60)
    assert r.returncode == 0 and "run ended" in r.stdout, r.stderr
    assert (Path(dest_of(r.stdout.strip().splitlines()[0])) / "plan.md").exists()


def test_end_survives_cross_volume_move(tmp_path, monkeypatch, private_home):
    import errno
    _main, _wt, sd, _plan = make_run(tmp_path)

    def exdev(*a, **k):
        raise OSError(errno.EXDEV, "cross-device link")
    monkeypatch.setattr(os, "replace", exdev)
    real_rename = os.rename

    def rename(src, dst, *a, **k):
        if "runs" in str(dst):
            raise OSError(errno.EXDEV, "cross-device link")
        return real_rename(src, dst, *a, **k)
    monkeypatch.setattr(os, "rename", rename)
    d = Path(dest_of(orchestrator.end(sd)))
    assert (d / "progress.md").is_file() and (d / "briefs" / "T1.md").is_file() and not (sd / "progress.md").exists()


# ---- #791, #1287: orchestrator end keeps the lead's own briefs and briefs/ref/ ----
def briefs(sd: Path, **files: str) -> Path:
    b = sd / "briefs"
    for name, text in files.items():
        p = b / name.replace("__", "/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return b


def run_dirs(sd: Path) -> list[Path]:
    return sorted(p for p in (sd / "runs").iterdir() if p.is_dir())


def run_folder(root: Path, *names: str) -> Path:
    sd = root / ".superlite"
    sd.mkdir(parents=True, exist_ok=True)
    for n in names or ("pool.json",):
        (sd / n).write_text("{}", encoding="utf-8")
    return sd


def test_end_keeps_lead_briefs_and_moves_the_rest(tmp_path):
    assert orchestrator.KEEP_BRIEFS == ("lead.md", "lead-build.md", "ref")
    sd = run_folder(tmp_path)
    b = briefs(sd, **{"lead.md": "lead\n", "lead-build.md": "build\n", "fix-F-T1-1.md": "fix\n", "research__R1.md": "r\n"})
    assert orchestrator.end(sd).startswith("orchestrator: run ended; 2 files moved to ")
    (dest,) = run_dirs(sd)
    assert sorted(p.name for p in b.iterdir()) == ["lead-build.md", "lead.md"]
    assert (b / "lead.md").read_text(encoding="utf-8") == "lead\n" and (b / "lead-build.md").read_text(encoding="utf-8") == "build\n"
    assert (dest / "briefs" / "fix-F-T1-1.md").read_text(encoding="utf-8") == "fix\n"
    assert (dest / "briefs" / "research" / "R1.md").is_file() and not (dest / "briefs" / "lead.md").exists()


@pytest.mark.parametrize("files", [{"lead.md": "lead\n"}, {"lead.md": "lead\n", "ref__github__x__a.md": "a\n"}])
def test_end_with_only_the_lead_brief_ends_nothing(tmp_path, files):
    sd = tmp_path / ".superlite"
    briefs(sd, **files)
    assert orchestrator.end(sd).startswith("orchestrator: nothing to end in ")
    assert (sd / "briefs" / "lead.md").read_text(encoding="utf-8") == "lead\n" and not (sd / "runs").exists()
    if len(files) == 2:
        assert (sd / "briefs" / "ref" / "github" / "x" / "a.md").read_text(encoding="utf-8") == "a\n"


def test_end_without_lead_brief_still_moves_briefs(tmp_path):
    sd = tmp_path / ".superlite"
    briefs(sd, **{"T1.md": "t\n"})
    assert orchestrator.end(sd).startswith("orchestrator: run ended; 1 files moved to ")
    (dest,) = run_dirs(sd)
    assert (dest / "briefs" / "T1.md").is_file()
    assert not any((sd / "briefs").iterdir()) if (sd / "briefs").exists() else True


def test_standing_note_survives_end(tmp_path):
    sd = run_folder(tmp_path)
    briefs(sd, **{"lead.md": f"# Lead brief\n{bb.NOTE_HEAD}\n    keep this line\nEnd.\n", "T1.md": "t\n"})
    before = findings.standing_note(sd)
    orchestrator.end(sd)
    assert before == [bb.NOTE_HEAD, "    keep this line"] and findings.standing_note(sd) == before


def test_end_keeps_the_copied_references_the_lead_brief_names(tmp_path, monkeypatch):
    tmp = tmp_path.resolve()
    home = tmp / "home"
    monkeypatch.setenv("HOME", str(home))
    other = home / "github" / "other" / "docs"
    other.mkdir(parents=True)
    (other / "spec.md").write_text("spec\n", encoding="utf-8")
    wt = tmp / "wt"
    sd = run_folder(wt)
    note, _ = bb.note_refs(f"Read {other}/spec.md first.", wt)
    copy = sd / "briefs" / "ref" / "github" / "other" / "docs" / "spec.md"
    assert note == f"Read {copy} first."
    briefs(sd, **{"lead.md": f"# Lead brief\n{bb.NOTE_HEAD}\n    {note}\nEnd.\n", "T1.md": "t\n"})
    assert orchestrator.end(sd).startswith("orchestrator: run ended; 2 files moved to ")
    assert copy.read_text(encoding="utf-8") == "spec\n"
    assert sorted(p.name for p in (sd / "briefs").iterdir()) == ["lead.md", "ref"]
    (dest,) = run_dirs(sd)
    assert (dest / "briefs" / "T1.md").read_text(encoding="utf-8") == "t\n" and not (dest / "briefs" / "ref").exists()
    assert findings.standing_note(sd) == [bb.NOTE_HEAD, f"    {note}"]


def test_end_removes_link_with_marker(tmp_path):
    """`orchestrator end` removes worktree.json with the inline-flow marker (#1573)."""
    sd = run_folder(tmp_path, "orchestrator.json")
    (sd / "inline-flow.json").write_text('{"flow":"small"}', encoding="utf-8")
    (sd / "worktree.json").write_text('{"path": "/w", "at": 1}\n', encoding="utf-8")
    orchestrator.end(sd)
    assert not (sd / "inline-flow.json").exists() and not (sd / "worktree.json").exists()


# ---- #1443: orchestrator end names the run it ended; another repository's worktree never ends the bound run ----
def test_end_line_names_folder_branch_and_plan(tmp_path):
    g = tmp_path / "g"
    g.mkdir()

    def git(*args):
        subprocess.run(["git", "-C", str(g), "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
                       check=True, capture_output=True)
    git("init", "-q", "-b", "feat/x")
    git("commit", "-q", "--allow-empty", "-m", "base")
    sd = run_folder(g)
    plan = g / "plan.md"
    plan.write_text("# p\n", encoding="utf-8")
    line = orchestrator.end(sd, str(plan))
    assert line.startswith("orchestrator: run ended; 1 files moved to ")
    assert line.endswith(f"; run {sd.resolve()} (branch feat/x, plan {plan.resolve()})")
    sd = run_folder(tmp_path / "nogit")
    assert orchestrator.end(sd).endswith(f"; run {sd.resolve()}")
    sd = run_folder(tmp_path / "nogit2")
    (sd / "scratch").mkdir()
    assert orchestrator.end(sd).endswith(f"; run {sd.resolve()}; scratch folder archived")


def two_trees(tmp_path):
    """A main checkout with two linked worktrees (`.git` is a file there, as git writes it)."""
    main = tmp_path / "main"
    (main / ".git").mkdir(parents=True)
    trees = []
    for name in ("wa", "wb"):
        w = main / ".claude" / "worktrees" / name
        (w / "docs" / "superpowers" / "plans").mkdir(parents=True)
        (w / ".git").write_text(f"gitdir: {main}/.git/worktrees/{name}\n")
        trees.append(w)
    return main, *trees


def test_end_from_another_repositorys_worktree_leaves_the_bound_run(tmp_path):
    main, _, wb = (p.resolve() for p in two_trees(tmp_path))
    assert sd_sl(main, SID_A, "set", "ai", "--plan", wb / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    sb = wb / ".superlite"
    (sb / "stable.json").write_text("{}\n")
    other = tmp_path / "other"
    (other / ".git").mkdir(parents=True)
    wx = other / ".claude" / "worktrees" / "wx"
    wx.mkdir(parents=True)
    (wx / ".git").write_text(f"gitdir: {other}/.git/worktrees/wx\n")
    r = sd_sl(wx, SID_A, "end")
    assert r.returncode == 0 and str(sb) not in r.stdout, r.stderr
    assert (sb / "stable.json").exists() and state.bound(SID_A) == sb


# ---- orchestrator end: the scratch folder is archived with the run, removed over the cap or without a run (#690, #1607) ----
def scratch_dest(line):
    return Path(line.split(" files moved to ")[1].split(";")[0])


def fill_scratch(sd, n, size=1):
    for i in range(n):
        (sd / "scratch").mkdir(exist_ok=True)
        (sd / "scratch" / f"f{i}.txt").write_text("x" * size, encoding="utf-8")


def test_end_archives_scratch_with_run(tmp_path, private_home):
    sd = run_folder(tmp_path, "stable.json")
    (sd / "scratch" / "sub").mkdir(parents=True)
    (sd / "scratch" / "m.py").write_text("print(1)\n", encoding="utf-8")
    (sd / "scratch" / "sub" / "x.txt").write_text("x", encoding="utf-8")
    line = orchestrator.end(sd)
    assert line.startswith("orchestrator: run ended; 1 files moved to ") and line.endswith("; scratch folder archived")
    dest = scratch_dest(line)
    assert (dest / "scratch" / "m.py").is_file() and (dest / "scratch" / "sub" / "x.txt").is_file()
    assert "scratch" in json.loads((dest / "run.json").read_text(encoding="utf-8"))["files"] and not (sd / "scratch").exists()


def test_end_scratch_caps(tmp_path, monkeypatch, private_home):
    sd = run_folder(tmp_path / "a", "stable.json")
    fill_scratch(sd, 64)
    assert orchestrator.end(sd).endswith("; scratch folder archived") and not (sd / "scratch").exists()
    sd = run_folder(tmp_path / "b", "stable.json")
    fill_scratch(sd, 65)
    line = orchestrator.end(sd)
    assert line.endswith("; scratch folder removed (65 entries, 0.0 MB: over the archive cap of 64 entries and 10 MB)")
    assert not (sd / "scratch").exists() and not (scratch_dest(line) / "scratch").exists()
    monkeypatch.setattr(orchestrator, "SCRATCH_MAX_BYTES", 10)
    sd = run_folder(tmp_path / "c", "stable.json")
    fill_scratch(sd, 1, size=11)
    line = orchestrator.end(sd)
    assert "; scratch folder removed (" in line and "over the archive cap" in line and not (sd / "scratch").exists()


def test_end_scratch_without_run_or_without_scratch(tmp_path, private_home):
    sd = tmp_path / ".superlite"
    (sd / "scratch").mkdir(parents=True)
    (sd / "scratch" / "m.py").write_text("print(1)\n", encoding="utf-8")
    assert orchestrator.end(sd) == f"orchestrator: nothing to end in {sd}; scratch folder removed" and not (sd / "scratch").exists()
    sd = run_folder(tmp_path / "b", "stable.json")
    line = orchestrator.end(sd)
    assert line.startswith("orchestrator: run ended; 1 files moved to ") and "scratch folder" not in line
    empty = tmp_path / "empty" / ".superlite"
    empty.mkdir(parents=True)
    assert orchestrator.end(empty) == f"orchestrator: nothing to end in {empty}"
    assert not (empty / "runs").exists()


def test_end_scratch_symlink_or_plain_file(tmp_path, private_home):
    sd = run_folder(tmp_path / "a", "stable.json")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    (sd / "scratch").symlink_to(outside, target_is_directory=True)
    line = orchestrator.end(sd)
    assert not (sd / "scratch").is_symlink() and not (sd / "scratch").exists() and (outside / "keep.txt").exists()
    assert line.endswith("; scratch folder removed")
    sd = run_folder(tmp_path / "b", "stable.json")
    (sd / "scratch").write_text("not a folder", encoding="utf-8")
    line = orchestrator.end(sd)
    assert not (sd / "scratch").exists() and line.endswith("; scratch folder removed")


def test_end_survives_unremovable_scratch(tmp_path, private_home):
    if os.name == "nt" or os.geteuid() == 0:
        pytest.skip("permissions not enforced")
    sd = run_folder(tmp_path, "stable.json")
    locked = sd / "scratch" / "locked"
    locked.mkdir(parents=True)
    (locked / "x.txt").write_text("x", encoding="utf-8")
    locked.chmod(0o500)
    try:
        line = orchestrator.end(sd)
        assert line.startswith("orchestrator: run ended; 1 files moved to ")
        assert not (sd / "stable.json").exists() and not line.endswith("; scratch folder removed")
    finally:
        for p in (locked, *tmp_path.glob("**/scratch/locked")):  # the folder may now sit in the archive
            if p.exists():
                p.chmod(0o700)


# ---- orchestrator end: per-run test summaries are archived; config and probes stay ----
def test_end_moves_run_summaries(tmp_path):
    sd = run_folder(tmp_path, "pool.json", "test-summary.json", "test-summary-a.json", "test-summary-a.log", "test-summary.latest",
                    "test-cmd.json", "checkpoints.json")
    (sd / "probes").mkdir()
    line = orchestrator.end(sd)
    assert line.startswith("orchestrator: run ended; 5 files moved to ")
    (dest,) = run_dirs(sd)
    assert f"files moved to {dest}; run " in line
    for n in ("pool.json", "test-summary.json", "test-summary-a.json", "test-summary-a.log", "test-summary.latest"):
        assert (dest / n).is_file() and not (sd / n).exists(), n
    assert (sd / "test-cmd.json").is_file() and (sd / "checkpoints.json").is_file() and (sd / "probes").is_dir()
    sd = run_folder(tmp_path / "b", "test-summary-a.json")
    assert orchestrator.end(sd).startswith("orchestrator: run ended; 1 files moved to ")
    (dest,) = run_dirs(sd)
    assert (dest / "test-summary-a.json").is_file() and not (sd / "test-summary-a.json").exists()


# ---- #486, #502: start states the orchestrator step once; later texts read it ----
def test_orchestrator_step_is_stated_once():
    def read(rel):
        return (REPO / rel).read_text(encoding="utf-8")
    text = read("commands/start.md")
    assert 1 <= text.count("sl orchestrator set") <= 2
    for need in (".superlite/orchestrator.json", "lint --stable", "--branch", "--dir"):
        assert need in text, need
    for rel in ("commands/feature.md", "commands/mvp.md"):
        text = read(rel)
        assert "sl orchestrator set" not in text and "unless the user already said" not in text and "sl orchestrator status" in text, rel
    text = read("skills/brainstorming/SKILL.md")
    assert "sl orchestrator status" in text and text.count("sl orchestrator set") <= 1 and "--branch" in text


# ---- orchestrator set after end: a lead's archived run comes back (#1626, #1607) ----
@pytest.fixture
def sess_a(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-a")


def oset(sd, capsys):
    capsys.readouterr()
    rc_ = orchestrator.main(["set", "ai", "--plan", str(sd)])
    out, err = capsys.readouterr()
    return rc_, out, err


def ended_run(tmp_path, capsys, **kw):
    tmp_path.mkdir(parents=True, exist_ok=True)
    _main, _wt, sd, _plan = make_run(tmp_path, **kw)
    assert oset(sd, capsys)[0] == 0
    start = orchestrator.run_start(sd)
    (sd / "progress.md").write_text("- a\n", encoding="utf-8")
    (sd / "incidents.jsonl").write_text("{}\n", encoding="utf-8")
    (sd / "dispatch-log.jsonl").write_text('{"d":1}\n', encoding="utf-8")
    (sd / "scratch").mkdir()
    (sd / "scratch" / "drive.py").write_text("print(1)\n", encoding="utf-8")
    return sd, Path(dest_of(orchestrator.end(sd))), start


def manifest(run_):
    return json.loads((run_ / "run.json").read_text(encoding="utf-8"))


def test_set_after_end_restores_the_ledger(tmp_path, capsys, sess_a):
    sd, run_, start = ended_run(tmp_path, capsys)
    back = sorted(p.name for p in run_.iterdir() if p.name not in ("run.json", "plan.md", "build-report.md", "build-report.json", "scratch"))
    assert "orchestrator.json" in back
    rc_, out, _ = oset(sd, capsys)
    assert rc_ == 0 and out.splitlines()[0] == f"orchestrator: run reopened; {len(back)} files back from {run_}; scratch folder restored"
    assert (sd / "progress.md").read_text(encoding="utf-8") == "- a\n"
    assert (sd / "incidents.jsonl").read_text(encoding="utf-8") == "{}\n"
    assert (sd / "dispatch-log.jsonl").read_text(encoding="utf-8") == '{"d":1}\n'
    assert (sd / "stable.json").is_file() and (sd / "briefs" / "T1.md").read_text(encoding="utf-8") == "t1"
    assert (sd / "scratch" / "drive.py").read_text(encoding="utf-8") == "print(1)\n"
    assert not run_.exists() and orchestrator.run_start(sd) == start
    run2 = Path(dest_of(orchestrator.end(sd)))  # the reopened run ends whole again
    assert "- a\n" in (run2 / "progress.md").read_text(encoding="utf-8") and (run2 / "scratch" / "drive.py").is_file()


def test_progress_after_end_follows_the_archived_lines(tmp_path, capsys, sess_a):
    sd, _run, _ = ended_run(tmp_path, capsys)
    (sd / "progress.md").write_text("- b\n", encoding="utf-8")
    oset(sd, capsys)
    assert (sd / "progress.md").read_text(encoding="utf-8") == "- a\n- b\n"


def test_end_records_lead_brief_hash(tmp_path, capsys, sess_a):
    sd, run_, _ = ended_run(tmp_path, capsys)
    h = orchestrator.lead_brief_hash(sd)
    assert h and manifest(run_)["lead_brief"] == h
    sd2, run2, _ = ended_run(tmp_path / "x", capsys, brief="")
    assert orchestrator.lead_brief_hash(sd2) is None and manifest(run2)["lead_brief"] is None


@pytest.mark.parametrize("change", ["no_lead", "rewrite", "build_brief", "other_batch", "no_key", "symlink", "symlink_other_name"])
def test_set_keeps_the_archive(tmp_path, capsys, sess_a, change):
    sd, run_, _ = ended_run(tmp_path, capsys)
    target = None
    if change == "no_lead":
        (sd / "briefs" / "lead.md").unlink()
    elif change == "rewrite":
        (sd / "briefs" / "lead.md").write_text("# Lead brief: B7 (other)\n", encoding="utf-8")
    elif change == "build_brief":
        (sd / "briefs" / "lead-build.md").write_text("# Lead brief: B7 (build)\n", encoding="utf-8")
    elif change in ("other_batch", "no_key"):
        m = manifest(run_)
        if change == "other_batch":
            m["batch"] = "B8"
        else:
            del m["lead_brief"]
        (run_ / "run.json").write_text(json.dumps(m), encoding="utf-8")
    else:
        target = tmp_path / "elsewhere" / (run_.name if change == "symlink" else "Y")
        target.parent.mkdir()
        shutil.move(str(run_), str(target))
        run_.symlink_to(target, target_is_directory=True)
    rc_, out, _ = oset(sd, capsys)
    assert rc_ == 0 and "run reopened" not in out
    assert run_.exists()
    if target:
        assert (target / "run.json").is_file() and (target / "progress.md").is_file() and not (sd / "progress.md").exists()


def test_set_with_an_open_run_reopens_nothing(tmp_path, capsys, sess_a):
    _main, _wt, sd, _plan = make_run(tmp_path)
    oset(sd, capsys)
    assert orchestrator.reopen(sd) is None


def test_plan_lead_reopens(tmp_path, capsys, sess_a):
    sd, run_, _ = ended_run(tmp_path, capsys, brief="# Lead brief: plan /x/p.md\n")
    assert "run reopened" in oset(sd, capsys)[1] and not run_.exists()


def test_reopen_from_another_session_keeps_start(tmp_path, capsys, monkeypatch, sess_a):
    sd, _run, start = ended_run(tmp_path, capsys, stable=False)
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-b")
    assert "run reopened" in oset(sd, capsys)[1]
    assert orchestrator.run_start(sd) == start
    run2 = Path(dest_of(orchestrator.end(sd)))
    assert not (run2 / "leftovers" / "progress.md").exists() and (run2 / "progress.md").is_file()


def test_trimmed_archive_names_missing_files(tmp_path, capsys, sess_a):
    sd, run_, _ = ended_run(tmp_path, capsys)
    (run_ / "stable.json").unlink()
    assert "; trimmed from the archive: stable.json" in oset(sd, capsys)[1].splitlines()[0]


def test_incomplete_or_failed_restore_is_reported(tmp_path, capsys, monkeypatch, sess_a):
    sd, run_, _ = ended_run(tmp_path, capsys)
    real = shutil.move

    def move(src, dst, *a, **k):
        if str(src).endswith("stable.json"):
            raise OSError("busy")
        return real(src, dst, *a, **k)
    monkeypatch.setattr(shutil, "move", move)
    rc_, _out, err = oset(sd, capsys)
    assert rc_ == 0 and "orchestrator: reopen left stable.json in " in err
    assert ", which no longer counts as a run; move them back by hand" in err and run_.exists()
    monkeypatch.setattr(shutil, "move", real)
    sd, _run, _ = ended_run(tmp_path / "f", capsys)

    def boom(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(run_archive, "restore", boom)
    rc_, out, err = oset(sd, capsys)
    assert rc_ == 0 and "orchestrator: reopen failed: " in err and "run reopened" not in out


def test_end_counts_folders_toward_the_scratch_cap(tmp_path):
    _main, _wt, sd, _plan = make_run(tmp_path)
    for i in range(65):
        (sd / "scratch" / f"d{i}").mkdir(parents=True)
    line = orchestrator.end(sd)
    assert "; scratch folder removed (65 entries, 0.0 MB: over the archive cap of 64 entries and 10 MB)" in line
    assert not (sd / "scratch").exists()


def test_end_scratch_move_failure_leaves_no_partial_copy(tmp_path, monkeypatch):
    _main, _wt, sd, _plan = make_run(tmp_path)
    (sd / "scratch").mkdir()
    (sd / "scratch" / "a.py").write_text("1", encoding="utf-8")
    real = shutil.move

    def move(src, dst, *a, **k):
        if Path(src).name == "scratch" and Path(dst).name == "scratch":
            Path(dst).mkdir()
            (Path(dst) / "part").write_text("x", encoding="utf-8")
            raise OSError("full")
        return real(src, dst, *a, **k)
    monkeypatch.setattr(shutil, "move", move)
    line = orchestrator.end(sd)
    dest = Path(dest_of(line))
    assert not (dest / "scratch").exists() and "scratch" not in manifest(dest)["files"] and not (sd / "scratch").exists()
    assert re.search(r"; scratch folder removed(?!\s*\()", line)


def test_docs_name_reopen():
    row = next(ln for ln in (REPO / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if ln.startswith("| `orchestrator` |"))
    assert "(#1626)" in row


# ---- orchestrator resume (#384, #459): per task, what a dead coordinator left behind ----
RESUME_PLAN = """# Plan
**Goal:** g
### T1 one
**Owns:** src/a.py, tests/test_a.py
**Tests:** fast
### T2 two
**Owns:** src/b.py{t2_test}
**Tests:** fast
### T3 three
**Owns:** src/c.py
**Tests:** fast
"""


def rgit(root, *args):
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def rput(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def age(path, seconds):
    t = time.time() - seconds
    os.utime(path, (t, t))


def hms(path):
    return datetime.fromtimestamp(Path(path).stat().st_mtime).strftime("%H:%M:%S")


def resume_base(tmp_path, t2_test=""):
    root = tmp_path / "r"
    root.mkdir()
    rgit(root, "init", "-q")
    rgit(root, "config", "user.email", "t@example.com")
    rgit(root, "config", "user.name", "t")
    rput(root, "docs/plans/p.md", RESUME_PLAN.format(t2_test=t2_test))
    rput(root, "src/a.py", "a0\n")
    rput(root, "src/b.py", "b0\n")
    rgit(root, "add", "-A")
    rgit(root, "commit", "-qm", "base")
    return root, rgit(root, "rev-parse", "HEAD")


def resume_repo(tmp_path, edit_after=True):
    """A checkout with a T1 checkpoint (src/a.py, tests/test_a.py), src/a.py edited after it when edit_after,
    and src/b.py (T2) changed without a checkpoint; the test summary is older than those edits."""
    root, base = resume_base(tmp_path)
    rput(root, "src/a.py", "a1\n")
    rput(root, "tests/test_a.py", "t1\n")
    rgit(root, "add", "src/a.py", "tests/test_a.py")
    rgit(root, "commit", "-qm", "T1: one")
    c1 = rgit(root, "rev-parse", "HEAD")
    rgit(root, "reset", "-q", base)
    plan = root / "docs" / "plans" / "p.md"
    sd = root / ".superlite"
    rput(root, ".superlite/checkpoints.json", json.dumps({"plan": autocommit.plan_key(str(plan)), "base": base, "head": base,
                                                         "entries": [{"task": "T1", "sha": c1, "title": "T1: one", "files": ["src/a.py", "tests/test_a.py"]}]}))
    rput(root, ".superlite/progress.md", f"- start {base}\n- commit T1 {c1[:10]} one\n")
    rput(root, ".superlite/test-summary.json", json.dumps({"passed": 5, "failed": 0, "skipped": 0, "seconds": 1.0, "mode": "fast"}))
    age(sd / "test-summary.json", 100)
    if edit_after:
        rput(root, "src/a.py", "a2\n")
    rput(root, "src/b.py", "b1\n")
    return root, plan, sd, c1


def chain_repo(tmp_path):
    """T1 checkpointed at c1 (src/a.py a1, tests/test_a.py); T2 at c2 on top (src/b.py b1, tests/test_b.py and
    src/a.py a1b, claimed with --also); the chain head is c2 and the working tree holds c2's files."""
    root, base = resume_base(tmp_path, t2_test=", tests/test_b.py")
    rput(root, "src/a.py", "a1\n")
    rput(root, "tests/test_a.py", "ta\n")
    rgit(root, "add", "src/a.py", "tests/test_a.py")
    rgit(root, "commit", "-qm", "T1: one")
    c1 = rgit(root, "rev-parse", "HEAD")
    rput(root, "src/a.py", "a1b\n")
    rput(root, "src/b.py", "b1\n")
    rput(root, "tests/test_b.py", "tb\n")
    rgit(root, "add", "src/a.py", "src/b.py", "tests/test_b.py")
    rgit(root, "commit", "-qm", "T2: two")
    c2 = rgit(root, "rev-parse", "HEAD")
    rgit(root, "reset", "-q", base)
    plan = root / "docs" / "plans" / "p.md"
    sd = root / ".superlite"
    rput(root, ".superlite/checkpoints.json", json.dumps({"plan": autocommit.plan_key(str(plan)), "base": base, "head": base, "entries": [
        {"task": "T1", "sha": c1, "title": "T1: one", "files": ["src/a.py", "tests/test_a.py"]},
        {"task": "T2", "sha": c2, "title": "T2: two", "files": ["src/b.py", "tests/test_b.py", "src/a.py"]}]}))
    rput(root, ".superlite/progress.md", f"- start {base}\n- commit T1 {c1[:10]} one\n- commit T2 {c2[:10]} two\n")
    return root, plan, sd, base, c1, c2


def t1_edited(plan, c1, task="T1"):
    return (f"{task} checkpointed {c1[:7]}: edited after the checkpoint: src/a.py; keep: sl commit_task {task} --plan {plan}; "
            f"drop: git restore --source {c1[:7]} -- src/a.py")


def test_resume_lines_name_each_task_state(tmp_path):
    _root, plan, sd, c1 = resume_repo(tmp_path)
    assert orchestrator.resume_lines(sd, plan) == [
        f"resume: plan {plan}; checkpointed tasks compared with their own checkpoint, the others with the chain head {c1[:7]} (T1)",
        t1_edited(plan, c1), "T1 last test run: none covers its files",
        f"T2 not checkpointed: uncommitted Owns files: src/b.py; run its tests, then sl commit_task T2 --plan {plan}",
        "T2 last test run: none covers its files", "no changes: T3", f"last test run: fast, 5 passed, 0 failed, ended {hms(sd / 'test-summary.json')}",
    ]


def test_clean_checkpoint_is_listed_once(tmp_path):
    _root, plan, sd, _c1 = resume_repo(tmp_path, edit_after=False)
    lines = orchestrator.resume_lines(sd, plan)
    assert lines[3:5] == ["checkpointed, nothing edited after: T1", "no changes: T3"]
    assert not any(ln.startswith("T1 ") for ln in lines)
    assert lines[-1] == f"last test run: fast, 5 passed, 0 failed, ended {hms(sd / 'test-summary.json')}"


def test_resume_without_or_with_foreign_checkpoints(tmp_path):
    root, plan, sd, _c1 = resume_repo(tmp_path)
    st = json.loads((sd / "checkpoints.json").read_text(encoding="utf-8"))
    st["plan"] = str(root / "docs" / "plans" / "old.md")
    (sd / "checkpoints.json").write_text(json.dumps(st), encoding="utf-8")
    head = rgit(root, "rev-parse", "HEAD")
    assert orchestrator.resume_lines(sd, plan)[0] == (
        f"resume: plan {plan}; no checkpoint chain; checkpointed tasks compared with their own checkpoint, the others with HEAD {head[:7]}")
    (sd / "checkpoints.json").unlink()
    (sd / "progress.md").write_text("", encoding="utf-8")
    lines = orchestrator.resume_lines(sd, plan)
    assert lines[0] == f"resume: plan {plan}; no checkpoints; files compared with HEAD {head[:7]}"
    assert lines[1] == f"T1 not checkpointed: uncommitted Owns files: src/a.py, tests/test_a.py; run its tests, then sl commit_task T1 --plan {plan}"


def test_changed_since_compares_blobs(tmp_path):
    root, _plan, _sd, c1 = resume_repo(tmp_path)
    files = ["src/a.py", "tests/test_a.py", "src/b.py", "src/c.py", "src"]
    assert orchestrator.changed_since(root, c1, files) == ["src/a.py", "src/b.py"]
    assert orchestrator.changed_since(root, "HEAD", files) == ["src/a.py", "src/b.py", "tests/test_a.py"]
    assert orchestrator.changed_since(root, c1, []) == []
    rgit(root, "add", "src/b.py")
    rgit(root, "commit", "-qm", "b")
    assert orchestrator.changed_since(root, "deadbeef" * 5, ["src/b.py", "src/a.py"]) == ["src/a.py"]  # unknown ref: HEAD
    (root / "src" / "b.py").unlink()
    assert orchestrator.changed_since(root, "HEAD", ["src/b.py"]) == ["src/b.py"]


def test_plan_file_lookup_order(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    rput(tmp_path, "docs/p.md", RESUME_PLAN)
    plan = tmp_path / "docs" / "p.md"
    other = tmp_path / "other.md"
    other.write_text(RESUME_PLAN, encoding="utf-8")
    assert orchestrator.plan_file(sd) is None
    (sd / "plan.md").write_text(RESUME_PLAN, encoding="utf-8")
    assert orchestrator.plan_file(sd) == sd / "plan.md"
    (sd / "pool.json").write_text(json.dumps({"plan": str(other), "agents": []}), encoding="utf-8")
    assert orchestrator.plan_file(sd) == other
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan)}), encoding="utf-8")
    assert orchestrator.plan_file(sd) == plan
    assert orchestrator.plan_file(sd, str(other)) == other and orchestrator.plan_file(sd, str(sd)) == plan
    (sd / "stable.json").write_text(json.dumps({"plan": str(tmp_path / "gone.md")}), encoding="utf-8")
    assert orchestrator.plan_file(sd) == other


def test_test_run_line(tmp_path):
    sd = tmp_path / ".superlite"
    assert orchestrator.test_run_line(sd) == f"last test run: none in {sd}"
    sd.mkdir()
    (sd / "test-summary.json").write_text(json.dumps({"passed": 0, "failed": 1, "skipped": 0, "mode": "full", "error": "pytest could not start"}),
                                          encoding="utf-8")
    assert orchestrator.test_run_line(sd) == f"last test run: full, 0 passed, 1 failed, ended {hms(sd / 'test-summary.json')}, error: pytest could not start"
    (sd / "test-summary.json").write_text("{", encoding="utf-8")
    assert orchestrator.test_run_line(sd) == f"last test run: unreadable {sd / 'test-summary.json'}"


@pytest.fixture
def resume_env(monkeypatch, tmp_path):
    for k in [k for k in os.environ if k.startswith("SUPERLITE_")]:
        monkeypatch.delenv(k)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "new")


def test_cli_resume_prunes_first(tmp_path, monkeypatch, capsys, resume_env):
    _root, plan, sd, _c1 = resume_repo(tmp_path)
    seen = []
    monkeypatch.setattr(poolmod, "prune_file", lambda p: seen.append(p) or ["removed a1 (gone)", "pool: removed 1 of 1 agent"], raising=False)
    assert orchestrator.main(["resume", "--plan", str(plan)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert seen == [str(sd / "pool.json")]
    assert out[:2] == ["removed a1 (gone)", "pool: removed 1 of 1 agent"] and out[2:] == orchestrator.resume_lines(sd, plan)


@pytest.mark.parametrize("exc,reason", [(SystemExit("pool.json unreadable (x): boom"), "pool.json unreadable (x): boom"),
                                        (AttributeError("bad"), "AttributeError: bad")])
def test_cli_resume_survives_a_failing_prune(tmp_path, monkeypatch, capsys, resume_env, exc, reason):
    _root, plan, sd, _c1 = resume_repo(tmp_path)

    def boom(path):
        raise exc
    monkeypatch.setattr(poolmod, "prune_file", boom, raising=False)
    assert orchestrator.main(["resume", "--plan", str(plan)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == f"pool: not pruned: {reason}" and out[1:] == orchestrator.resume_lines(sd, plan)


def test_cli_resume_leaves_another_live_sessions_pool(tmp_path, monkeypatch, capsys, resume_env):
    _root, plan, sd, c1 = resume_repo(tmp_path)
    home = tmp_path / "home"
    (sd / "session").write_text("other\n", encoding="utf-8")
    (home / "sessions").mkdir(parents=True)
    (home / "sessions" / "other").write_text(f"{sd}\n", encoding="utf-8")

    def boom(p):
        raise AssertionError("pruned another session's pool")
    monkeypatch.setattr(poolmod, "prune_file", boom, raising=False)
    assert orchestrator.main(["resume", "--plan", str(plan)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == f"pool: not pruned: {sd} belongs to session other; take the run over first: sl orchestrator takeover --plan {sd}"
    assert out[1] == f"resume: plan {plan}; checkpointed tasks compared with their own checkpoint, the others with the chain head {c1[:7]} (T1)"


def test_cli_resume_without_a_plan_or_outside_git(tmp_path, monkeypatch, capsys, resume_env):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    monkeypatch.setattr(poolmod, "prune_file", lambda p: ["pool: no pool.json in x"], raising=False)
    assert orchestrator.main(["resume", "--plan", str(sd)]) == 2
    assert capsys.readouterr().out.splitlines() == ["pool: no pool.json in x", f"resume: no plan found for {sd}; pass --plan <plan.md>"]
    (sd / "plan.md").write_text(RESUME_PLAN, encoding="utf-8")
    assert orchestrator.main(["resume", "--plan", str(sd)]) == 2
    assert capsys.readouterr().out.splitlines()[-1] == f"resume: {sd} is in no git checkout"


def chain_head(plan, c2):
    return f"resume: plan {plan}; checkpointed tasks compared with their own checkpoint, the others with the chain head {c2[:7]} (T2)"


def test_checkpointed_task_compares_with_its_own_checkpoint(tmp_path):
    root, plan, sd, _base, c1, c2 = chain_repo(tmp_path)
    assert orchestrator.resume_lines(sd, plan) == [
        chain_head(plan, c2), t1_edited(plan, c1), "T1 last test run: none covers its files",
        "checkpointed, nothing edited after: T2", "no changes: T3", f"last test run: none in {sd}"]
    rgit(root, "restore", "--source", c1[:7], "--", "src/a.py")  # the drop hint restores what the report compared
    lines = orchestrator.resume_lines(sd, plan)
    assert not any(ln.startswith("T1 ") for ln in lines) and "checkpointed, nothing edited after: T1" in lines
    assert lines[1] == t1_edited(plan, c2, "T2")


def test_ledger_shas_without_a_chain(tmp_path):
    _root, plan, sd, base, c1, _c2 = chain_repo(tmp_path)
    (sd / "checkpoints.json").unlink()
    lines = orchestrator.resume_lines(sd, plan)
    assert lines[0] == f"resume: plan {plan}; no checkpoint chain; checkpointed tasks compared with their own checkpoint, the others with HEAD {base[:7]}"
    assert lines[1] == t1_edited(plan, c1)


def test_gone_checkpoint_uses_head_for_both(tmp_path):
    root, plan, sd, base, c1, _c2 = chain_repo(tmp_path)
    gone = "deadbeef" * 5
    ck = json.loads((sd / "checkpoints.json").read_text(encoding="utf-8"))
    ck["entries"][0]["sha"] = gone
    (sd / "checkpoints.json").write_text(json.dumps(ck), encoding="utf-8")
    assert orchestrator.resume_lines(sd, plan)[1] == (
        f"T1 checkpointed deadbee (gone; compared with HEAD {base[:7]}): edited after the checkpoint: src/a.py, tests/test_a.py; "
        f"keep: sl commit_task T1 --plan {plan}; drop: git restore --source {base[:7]} -- src/a.py tests/test_a.py")
    assert orchestrator.compare_ref(root, gone) == base and orchestrator.compare_ref(root, c1) == c1


def test_each_edited_task_gets_its_own_test_run(tmp_path):
    root, plan, sd, _base, c1, c2 = chain_repo(tmp_path)
    full = sd / "test-summary-20261110T100000-1-aaaaaa.json"
    full.write_text(json.dumps({"passed": 9, "failed": 1, "skipped": 0, "mode": "full",
                                "files": {"tests/test_a.py": [3, 1], "tests/test_b.py": [6, 0]}}), encoding="utf-8")
    age(full, 300)
    fast = sd / "test-summary.json"
    fast.write_text(json.dumps({"passed": 2, "failed": 0, "skipped": 0, "mode": "fast", "files": {"tests/test_b.py": [2, 0]}}), encoding="utf-8")
    age(fast, 200)
    rput(root, "src/b.py", "b2\n")
    age(root / "src" / "b.py", 500)
    rput(root, "src/c.py", "c1\n")
    assert orchestrator.resume_lines(sd, plan) == [
        chain_head(plan, c2), t1_edited(plan, c1),
        f"T1 last test run: full, 3 passed, 1 failed in its files, ended {hms(full)}; edited after it: src/a.py",
        f"T2 checkpointed {c2[:7]}: edited after the checkpoint: src/b.py; keep: sl commit_task T2 --plan {plan}; drop: git restore --source {c2[:7]} -- src/b.py",
        f"T2 last test run: fast, 2 passed, 0 failed in its files, ended {hms(fast)}; nothing edited after it",
        f"T3 not checkpointed: uncommitted Owns files: src/c.py; run its tests, then sl commit_task T3 --plan {plan}",
        "T3 last test run: none covers its files", f"last test run: fast, 2 passed, 0 failed, ended {hms(fast)}",
    ]


def test_task_test_run_picks_the_newest_summary_naming_the_files(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    old = sd / "test-summary-1.json"
    old.write_text(json.dumps({"mode": "full", "files": {"./tests/test_a.py": [3, 1], "tests/test_b.py": [6, 0]}}), encoding="utf-8")
    age(old, 300)
    new = sd / "test-summary.json"
    new.write_text(json.dumps({"mode": "fast", "files": {"tests/test_b.py": [2, 0]}}), encoding="utf-8")
    age(new, 200)
    (sd / "test-summary-bad.json").write_text("{", encoding="utf-8")
    (sd / "test-summary-list.json").write_text("[]", encoding="utf-8")
    (sd / "test-summary-err.json").write_text(json.dumps({"mode": "full", "error": "boom", "files": {}}), encoding="utf-8")
    (sd / "test-summary-odd.json").write_text(json.dumps({"mode": "fast", "files": {"tests/test_a.py": "x"}}), encoding="utf-8")
    assert orchestrator.task_test_run(sd, ["src/a.py", "tests/test_a.py"]) == {"mode": "full", "passed": 3, "failed": 1, "ended": old.stat().st_mtime}
    assert orchestrator.task_test_run(sd, ["tests/test_b.py"]) == {"mode": "fast", "passed": 2, "failed": 0, "ended": new.stat().st_mtime}
    assert orchestrator.task_test_run(sd, ["src/c.py"]) is None and orchestrator.task_test_run(tmp_path / "missing", ["tests/test_a.py"]) is None


def test_task_test_line(tmp_path):
    rput(tmp_path, "a.py", "x\n")
    rput(tmp_path, "b.py", "y\n")
    age(tmp_path / "b.py", 500)
    t = time.time() - 100
    stamp = datetime.fromtimestamp(t).strftime("%H:%M:%S")
    tr = {"mode": "fast", "passed": 2, "failed": 0, "ended": t}
    assert orchestrator.task_test_line("T4", None, ["a.py"], tmp_path) == "T4 last test run: none covers its files"
    assert orchestrator.task_test_line("T4", tr, ["a.py", "b.py", "gone.py"], tmp_path) == (
        f"T4 last test run: fast, 2 passed, 0 failed in its files, ended {stamp}; edited after it: a.py")
    assert orchestrator.task_test_line("T4", tr, ["b.py"], tmp_path) == f"T4 last test run: fast, 2 passed, 0 failed in its files, ended {stamp}; nothing edited after it"


# ---- orchestrator set/bind/approve from a subfolder resolve the checkout's run, never create or move run state (#1006) ----
SID = "test-1006"


def cd(monkeypatch, d):
    monkeypatch.chdir(d)
    monkeypatch.setenv("PWD", str(d))


def tree(root):
    return sorted(str(p) for p in Path(root).rglob("*") if ".git" not in p.relative_to(root).parts)


@pytest.fixture
def subrepo(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", SID)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    top = (tmp_path / "top").resolve()
    top.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}

    def git(*a):
        subprocess.run(["git", "-C", str(top), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True, env=env)
    git("init", "-q", "-b", "main")
    sub = top / "skills" / "x" / "scripts"
    sub.mkdir(parents=True)
    (sub / "f.py").write_text("x = 1\n")
    plans = top / "docs" / "plans"
    plans.mkdir(parents=True)
    (plans / "p.md").write_text("# p\n")
    (plans / "p.review.md").write_text("# review\n")
    git("add", "-A")
    git("commit", "-qm", "c")
    cd(monkeypatch, top)
    assert orchestrator.main(["set", "ai", "--plan", str(top / ".superlite")]) == 0
    cd(monkeypatch, sub)
    return top, sub


def binding():
    return Path(os.environ["SUPERLITE_HOME"]) / "sessions" / SID


def snap(top):
    return [(p.read_bytes() if p.exists() else None) for p in (top / ".superlite" / "orchestrator.json", top / ".superlite" / "session", binding())]


def test_unanchored_cases(subrepo, tmp_path, monkeypatch):
    top, _sub = subrepo
    before = tree(top)
    assert orchestrator.unanchored("docs/plans/nope.md") == top and orchestrator.unanchored("docs/plans/p.md") == top
    for arg in (".superlite", None, "", str(top / "docs/plans/nope.md"), str(top / "docs/plans/p.md")):
        assert orchestrator.unanchored(arg) is None, arg
    cd(monkeypatch, top)
    assert orchestrator.unanchored("docs/plans/nope.md") is None
    outside = tmp_path / "outside"
    outside.mkdir()
    cd(monkeypatch, outside)
    assert orchestrator.unanchored("docs/nope.md") is None
    assert tree(top) == before


def test_set_and_bind_from_subfolder_bind_top(subrepo, capsys):
    top, sub = subrepo
    assert orchestrator.main(["set", "human", "--plan", "docs/plans/p.md"]) == 0
    assert not (sub / ".superlite").exists()
    assert json.loads((top / ".superlite" / "orchestrator.json").read_text())["mode"] == "human"
    assert (top / ".superlite" / "session").read_text().strip() == SID
    assert binding().read_text().splitlines()[0] == str(top / ".superlite")
    capsys.readouterr()
    assert orchestrator.main(["bind", "--plan", "docs/plans/p.md"]) == 0
    assert capsys.readouterr().out.strip() == f"orchestrator: session bound to {top / '.superlite'}" and not (sub / ".superlite").exists()


@pytest.mark.parametrize("with_plan", [True, False])
def test_approve_review_from_subfolder(subrepo, monkeypatch, with_plan):
    top, sub = subrepo
    cd(monkeypatch, top)
    assert orchestrator.main(["set", "human", "--plan", str(top / ".superlite")]) == 0
    mt = int((top / "docs/plans/p.review.md").stat().st_mtime * 1000)
    with open(top / ".superlite" / "human-replies.jsonl", "a") as f:
        f.write(json.dumps({"t": mt + 5000, "approves": True}) + "\n")
    cd(monkeypatch, sub)
    assert orchestrator.main(["approve", "--review", "docs/plans/p.review.md"] + (["--plan", "docs/plans/p.md"] if with_plan else [])) == 0
    cur = json.loads((top / ".superlite" / "orchestrator.json").read_text())
    assert cur["approved"] is True and cur["review_path"] == str(top / "docs/plans/p.review.md") and not (sub / ".superlite").exists()


@pytest.mark.parametrize("cmd,word", [(["set", "ai"], "set"), (["bind"], "bound"), (["approve", "--review", "docs/plans/p.review.md"], "approved")])
def test_missing_plan_from_subfolder_writes_nothing(subrepo, capsys, cmd, word):
    top, sub = subrepo
    before = snap(top)
    assert orchestrator.main([*cmd, "--plan", "docs/plans/nope.md"]) == 2
    assert f"orchestrator: plan not found: docs/plans/nope.md (neither at the cwd nor at {top}); not {word}" in capsys.readouterr().err
    assert not (sub / ".superlite").exists() and snap(top) == before


def test_missing_review_from_subfolder_writes_nothing(subrepo, capsys):
    top, sub = subrepo
    before = snap(top)
    assert orchestrator.main(["approve", "--review", "docs/plans/nope.review.md"]) == 2
    assert f"orchestrator: review plan not found: docs/plans/nope.review.md (neither at the cwd nor at {top}); not approved" in capsys.readouterr().err
    assert not (sub / ".superlite").exists() and snap(top) == before


def test_missing_plan_from_top_unchanged(subrepo, monkeypatch):
    top, _sub = subrepo
    cd(monkeypatch, top)
    assert orchestrator.main(["set", "human", "--plan", "docs/plans/nope.md"]) == 0
    assert json.loads((top / ".superlite" / "orchestrator.json").read_text())["mode"] == "human"


def test_status_and_takeover_from_subfolder(subrepo, capsys):
    top, sub = subrepo
    assert orchestrator.main(["status", "--plan", "docs/plans/p.md"]) == 0
    assert capsys.readouterr().out.startswith("orchestrator: AI")
    assert orchestrator.main(["takeover", "--plan", "docs/plans/p.md"]) == 0
    assert str(top / ".superlite") in capsys.readouterr().out and not (sub / ".superlite").exists()


# ---- orchestrator takeover: bind this session to a run folder another session owns (#367, #1047) ----
TA = "aaaaaaaa-0000-4000-8000-000000000001"
TB = "bbbbbbbb-0000-4000-8000-000000000002"
LIVE_TAIL = "a second session never takes over a live run (a batch lead ends here with Status: BLOCKED second lead); "


@pytest.fixture
def trepo(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    r = tmp_path / "repo"
    (r / ".git").mkdir(parents=True)
    return r


def tk(cwd, sid, *args, env_extra=None):
    env = dict(os.environ, PYTHONIOENCODING="utf-8", CLAUDE_PROJECT_DIR=str(cwd))
    env.pop("SUPERLITE_SESSION_ID", None)
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    if sid:
        env["CLAUDE_CODE_SESSION_ID"] = sid
    env.update(env_extra or {})
    return subprocess.run([sys.executable, str(ENTRY), ORCH, *map(str, args)], capture_output=True, text=True, cwd=cwd, env=env, timeout=60)


def test_takeover_then_end(trepo):
    sd = trepo / ".superlite"
    assert tk(trepo, TA, "set", "ai", "--plan", sd).returncode == 0
    (sd / "stable.json").write_text("{}\n")
    r = tk(trepo, TB, "end", "--plan", sd)
    assert r.returncode == 2 and r.stderr.strip() == (
        f"orchestrator: {sd} belongs to session {TA}; not ended; take the run over first: sl orchestrator takeover --plan {sd}")
    r = tk(trepo, TB, "takeover", "--plan", sd)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == f"orchestrator: run {sd} taken over from session {TA}; this session owns it now"
    assert (sd / "session").read_text().strip() == TB
    r = tk(trepo, TB, "end", "--plan", sd)
    assert r.returncode == 0 and not (sd / "stable.json").exists() and list((sd / "runs").glob("*/stable.json")), r.stderr


def test_takeover_unowned_missing_and_no_session(trepo, tmp_path):
    sd = trepo / ".superlite"
    sd.mkdir()
    r = tk(trepo, None, "takeover", "--plan", sd)
    assert r.returncode == 2 and r.stderr.strip() == orchestrator.NO_SESSION
    r = tk(trepo, TB, "takeover", "--plan", sd)
    assert r.returncode == 0 and r.stdout.strip() == f"orchestrator: session bound to {sd}; no other session owned it", r.stderr
    p = tmp_path / "gone" / "plan.md"
    r = tk(tmp_path, TB, "takeover", "--plan", p)
    assert r.returncode == 2 and r.stderr.strip() == f"orchestrator: plan not found: {p}"


def test_set_refusal_names_takeover(trepo):
    sd = trepo / ".superlite"
    assert tk(trepo, TA, "set", "ai", "--plan", sd).returncode == 0
    r = tk(trepo, TB, "set", "ai", "--plan", sd)
    assert r.returncode == 2 and "belongs to session" in r.stderr and f"sl orchestrator takeover --plan {sd}" in r.stderr


def test_takeover_foreign_worktree_without_plan(tmp_path):
    main = tmp_path / "main"
    (main / ".git").mkdir(parents=True)
    w = main / ".claude" / "worktrees" / "wa"
    w.mkdir(parents=True)
    (w / ".git").write_text(f"gitdir: {main}/.git/worktrees/wa\n")
    msd = main / ".superlite"
    msd.mkdir()
    r = tk(w, TB, "takeover", env_extra={"SUPERLITE_STATE_DIR": str(msd)})
    assert r.returncode == 2 and "not taken over; pass --plan" in r.stderr


def test_docs_name_takeover_and_force():
    line = [ln for ln in (REPO / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if ln.startswith("| `orchestrator`")][0]
    assert "takeover" in line
    paras = (REPO / "docs" / "fleet.md").read_text(encoding="utf-8").split("\n\n")
    i = next(k for k, s in enumerate(paras) if s.startswith("Taking a run over:"))
    assert paras[i + 1].startswith("A run whose owner session still runs")
    assert "`takeover --force` takes a live run over anyway." in paras[i + 1]


@pytest.fixture
def child():
    procs = []

    def spawn():
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        procs.append(p)
        return p
    yield spawn
    for p in procs:
        if p.poll() is None:
            p.kill()
        p.wait()


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def owned(repo_, pid):
    sd = repo_ / ".superlite"
    r = tk(repo_, TA, "set", "ai", "--plan", sd, env_extra={"CLAUDE_PID": str(pid)} if pid else None)
    assert r.returncode == 0, r.stderr
    return sd


def test_alive_owner_live_dead_and_unknown_1047(trepo, child, monkeypatch):
    real_kill = os.kill
    p = child()
    sd = owned(trepo, p.pid)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", TB)
    monkeypatch.delenv("CLAUDE_PID", raising=False)
    assert orchestrator.alive_owner(sd) == (TA, p.pid)
    monkeypatch.setenv("CLAUDE_PID", str(p.pid))
    assert orchestrator.alive_owner(sd) is None
    monkeypatch.delenv("CLAUDE_PID")
    p.kill()
    p.wait()
    assert orchestrator.alive_owner(sd) is None
    state._binding(TA).write_text(sd.as_posix() + "\n\n" + trepo.as_posix() + "\n", encoding="utf-8")  # CLAUDE_PID unset: line 2 empty
    assert orchestrator.alive_owner(sd) is None
    q = child()  # a PermissionError counts as alive, other errors and windows as not
    state._binding(TA).write_text(sd.as_posix() + f"\n{q.pid}\n" + trepo.as_posix() + "\n", encoding="utf-8")
    assert orchestrator.alive_owner(sd) == (TA, q.pid)

    def deny(pid, sig):
        raise PermissionError
    monkeypatch.setattr(orchestrator.os, "kill", deny)
    assert orchestrator.alive_owner(sd) == (TA, q.pid)

    def odd(pid, sig):
        raise OSError
    monkeypatch.setattr(orchestrator.os, "kill", odd)
    assert orchestrator.alive_owner(sd) is None
    monkeypatch.setattr(os, "kill", real_kill)
    monkeypatch.setattr(owners, "os", SimpleNamespace(name="nt", environ=os.environ, kill=real_kill))  # alive_owner lives in core.owners
    assert orchestrator.alive_owner(sd) is None


def test_takeover_refuses_a_live_owner_then_force_1047(trepo, child):
    p = child()
    sd = owned(trepo, p.pid)
    r = tk(trepo, TB, "takeover", "--plan", sd)
    assert r.returncode == 2 and r.stdout == ""
    assert r.stderr.strip() == (f"orchestrator: {sd} belongs to session {TA}, still running (pid {p.pid}); not taken over: "
                                f"{LIVE_TAIL}once that session has ended rerun this, or take it over anyway: "
                                f"sl orchestrator takeover --force --plan {sd}")
    assert (sd / "session").read_text().strip() == TA
    r = tk(trepo, TB, "takeover", "--force", "--plan", sd)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == (f"orchestrator: run {sd} taken over from session {TA}; this session owns it now; "
                                f"session {TA} is still running (pid {p.pid})")
    assert (sd / "session").read_text().strip() == TB


@pytest.mark.parametrize("same_process", [False, True])
def test_takeover_after_the_owner_ended_or_in_the_same_process_1047(trepo, child, same_process):
    pid = child().pid if same_process else dead_pid()
    sd = owned(trepo, pid)
    r = tk(trepo, TB, "takeover", "--plan", sd, env_extra={"CLAUDE_PID": str(pid)} if same_process else None)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == f"orchestrator: run {sd} taken over from session {TA}; this session owns it now"


def test_set_and_end_refusals_name_a_live_owner_1047(trepo, child):
    p = child()
    sd = owned(trepo, p.pid)
    r = tk(trepo, TB, "set", "ai", "--plan", sd)
    assert r.returncode == 2
    assert r.stderr.strip() == (f"orchestrator: {sd} belongs to session {TA}, still running (pid {p.pid}); not set: {LIVE_TAIL}"
                                f"pass --plan with your own worktree's plan, or once that session has ended: "
                                f"sl orchestrator takeover --plan {sd}")
    assert "not bound" in tk(trepo, TB, "bind", "--plan", sd).stderr
    r = tk(trepo, TB, "end", "--plan", sd)
    assert r.returncode == 2
    assert r.stderr.strip() == (f"orchestrator: {sd} belongs to session {TA}, still running (pid {p.pid}); not ended; "
                                f"end the run in that session, or once it has ended: sl orchestrator takeover --plan {sd}")


def test_pool_prune_names_a_live_owner_1047(trepo, child):
    p = child()
    sd = owned(trepo, p.pid)
    (sd / "pool.json").write_text('{"agents": []}\n')
    line = (f"pool: not pruned: {sd} belongs to session {TA}, still running (pid {p.pid}); "
            f"prune in that session, or once it has ended: sl orchestrator takeover --plan {sd}")
    env = dict(os.environ, CLAUDE_CODE_SESSION_ID=TB, CLAUDE_PROJECT_DIR=str(trepo), PYTHONIOENCODING="utf-8")
    env.pop("SUPERLITE_SESSION_ID", None)
    env.pop("CLAUDE_PID", None)
    r = subprocess.run([sys.executable, str(ENTRY), "pool", "prune", "--pool", str(sd / "pool.json")],
                       capture_output=True, text=True, cwd=trepo, env=env, timeout=60)
    assert r.stdout.strip() == line, r.stderr
    assert tk(trepo, TB, "resume", "--plan", sd).stdout.splitlines()[0] == line


# ---- #199: without --plan, end and set never act on another worktree's run ----
def wg_trees(tmp_path):
    return tuple(p.resolve() for p in two_trees(tmp_path))


def wg_bound(main, w, markers=("stable.json", "pool.json")):
    """Session A bound to worktree w's planned run (set ai --plan), with run markers and a ledger; returns its folder."""
    assert sd_sl(main, SID_A, "set", "ai", "--plan", w / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    sd = w / ".superlite"
    for f in markers:
        (sd / f).write_text("{}\n")
    (sd / "progress.md").write_text("ledger\n")
    return sd


def test_end_from_another_worktree_refuses_and_names_both(tmp_path):
    main, wa, wb = wg_trees(tmp_path)
    sb = wg_bound(main, wb)
    (wa / ".superlite").mkdir()
    (wa / ".superlite" / "inline-flow.json").write_text('{"flow": "small"}\n')
    r = sd_sl(wa, SID_A, "end")
    assert r.returncode == 2 and len(r.stderr.strip().splitlines()) == 1, r.stderr
    assert f"cwd is in worktree {wa}," in r.stderr and f"found is {sb} (session binding)" in r.stderr
    assert "not ended" in r.stderr and f"--plan {wa / '.superlite'} " in r.stderr and r.stderr.strip().endswith(f"--plan {sb}")
    assert sorted(p.name for p in sb.iterdir()) == ["orchestrator.json", "pool.json", "progress.md", "session", "stable.json"]
    assert state.bound(SID_A) == sb and (wa / ".superlite" / "inline-flow.json").exists()


def test_end_with_this_worktrees_folder_leaves_the_bound_run(tmp_path):
    main, wa, wb = wg_trees(tmp_path)
    sb = wg_bound(main, wb)
    sa = wa / ".superlite"
    sa.mkdir()
    (sa / "inline-flow.json").write_text('{"flow": "small"}\n')
    (sa / "progress.md").write_text("inline ledger\n")
    r = sd_sl(wa, SID_A, "end", "--plan", sa)
    assert r.returncode == 0 and "run ended; 1 files moved" in r.stdout, r.stderr
    assert not (sa / "inline-flow.json").exists() and not (sa / "progress.md").exists()
    assert (sb / "stable.json").exists() and (sb / "progress.md").exists() and state.bound(SID_A) == sb


@pytest.mark.parametrize("sub", ["", "docs"])
def test_end_inside_the_bound_worktree_still_ends(tmp_path, sub):
    main, _, wb = wg_trees(tmp_path)
    sb = wg_bound(main, wb)
    r = sd_sl(wb / sub, SID_A, "end")
    assert r.returncode == 0 and "run ended" in r.stdout, r.stderr
    assert not (sb / "stable.json").exists() and state.bound(SID_A) is None


def test_set_from_another_worktree_refuses_and_keeps_the_gate(tmp_path):
    main, wa, wb = wg_trees(tmp_path)
    assert sd_sl(main, SID_A, "set", "human", "--plan", wb / "docs" / "superpowers" / "plans" / "p.md").returncode == 0
    sb = wb / ".superlite"
    r = sd_sl(wa, SID_A, "set", "ai")
    assert r.returncode == 2 and "not set" in r.stderr and f"found is {sb} (session binding)" in r.stderr, r.stderr
    assert json.loads((sb / "orchestrator.json").read_text())["mode"] == "human"
    assert state.bound(SID_A) == sb and not (wa / ".superlite").exists()


def test_state_dir_from_another_worktree_refuses(tmp_path, monkeypatch):
    _, wa, wb = wg_trees(tmp_path)
    sb = wb / ".superlite"
    sb.mkdir()
    (sb / "stable.json").write_text("{}\n")
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(sb))
    r = sd_sl(wa, None, "end")
    assert r.returncode == 2 and f"found is {sb} (SUPERLITE_STATE_DIR)" in r.stderr, r.stderr
    assert (sb / "stable.json").exists()


def test_a_folder_inside_the_worktree_passes(tmp_path):
    main, wa, _ = wg_trees(tmp_path)
    plans = wa / "app" / "docs" / "plans"
    plans.mkdir(parents=True)
    assert sd_sl(main, SID_A, "set", "ai", "--plan", plans / "p.md").returncode == 0
    sd = wa / "app" / ".superlite"
    (sd / "stable.json").write_text("{}\n")
    r = sd_sl(wa, SID_A, "end")
    assert r.returncode == 0 and "run ended" in r.stdout and not (sd / "stable.json").exists(), r.stderr


def test_the_sessions_private_folder_passes(tmp_path):
    _, wa, _ = wg_trees(tmp_path)
    assert sd_sl(wa, SID_B, "set", "human").returncode == 0  # B, launched in wa, owns wa/.superlite
    r = sd_sl(wa, SID_A, "set", "ai")
    assert r.returncode == 0, r.stderr
    assert state.bound(SID_A) == state.private_dir(SID_A)
    assert json.loads((wa / ".superlite" / "orchestrator.json").read_text())["mode"] == "human"


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_symlinked_cwd_into_the_bound_worktree_passes(tmp_path):
    main, _, wb = wg_trees(tmp_path)
    sb = wg_bound(main, wb, markers=())
    link = tmp_path / "link"
    link.symlink_to(wb, target_is_directory=True)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", CLAUDE_CODE_SESSION_ID=SID_A, PWD=str(link))
    r = subprocess.run([sys.executable, str(ENTRY), ORCH, "end"], capture_output=True, text=True, cwd=link, env=env, timeout=60)
    assert r.returncode == 0 and "run ended" in r.stdout, r.stderr
    assert not (sb / "progress.md").exists()


def test_a_submodule_checkout_is_not_a_linked_worktree(tmp_path):
    """A submodule's `.git` file points into `.git/modules`, not `.git/worktrees`: its cwd is never refused."""
    main, _, _ = wg_trees(tmp_path)
    sub = main / "vendor" / "sub"
    sub.mkdir(parents=True)
    (sub / ".git").write_text(f"gitdir: {main}/.git/modules/sub\n")
    (main / ".superlite").mkdir()
    (main / ".superlite" / "stable.json").write_text("{}\n")
    assert sd_sl(sub, SID_A, "end", "--plan", main / ".superlite").returncode == 0
    assert sd_sl(main, SID_A, "set", "ai", "--plan", main / ".superlite").returncode == 0
    r = sd_sl(sub, SID_A, "end")
    assert r.returncode == 0 and "run ended" in r.stdout, r.stderr


# ---- pool.py: add/busy/free/list/sync on pool.json, and dispatch syncing before it plans ----
POOL = "pool"
CAPTURE = FIXTURES / "capture_real"


def pl(tmp_path, *args):
    return run(POOL, *args, "--pool", tmp_path / ".superlite" / "pool.json", cwd=tmp_path)


def read_pool(tmp_path):
    return json.loads((tmp_path / ".superlite" / "pool.json").read_text(encoding="utf-8"))


def fixture_transcript(tmp_path, name="agent.jsonl"):
    dst = tmp_path / name
    shutil.copy(CAPTURE / "agent.jsonl", dst)
    return dst


def fixture_k():
    last = [json.loads(x) for x in (CAPTURE / "agent.jsonl").read_text(encoding="utf-8").splitlines()
            if '"type": "assistant"' in x or '"type":"assistant"' in x][-1]["message"]["usage"]
    cc = last["cache_creation"]
    return round((last["input_tokens"] + last["cache_read_input_tokens"] + cc["ephemeral_5m_input_tokens"] + cc["ephemeral_1h_input_tokens"]) / 1000, 1)


def stops(sd, *rows):
    sd.mkdir(exist_ok=True)
    (sd / "metrics.jsonl").write_text(
        "".join(json.dumps({"ev": "stop", "t": t, "agent_id": aid, "type": "x", "transcript": str(tr), "last": ""}) + "\n"
                for aid, t, tr in rows), encoding="utf-8")


def test_add_busy_free_roundtrip(tmp_path):
    assert poolmod.add({"agents": []}, "a5be", "sonnet", "T3") == {
        "id": "a5be", "tier": "sonnet", "tasks": [], "files": [], "context_k": 20.0, "idle_min": 0, "busy": True, "current": "T3"}
    assert "current" not in poolmod.add({"agents": []}, "x", "haiku") and poolmod.add({"agents": []}, "x", "haiku")["busy"] is False
    assert pl(tmp_path, "add", "a5be", "--tier", "sonnet", "--current", "T3").returncode == 0
    r = pl(tmp_path, "free", "a5be")
    assert r.returncode == 0 and len(r.out.splitlines()) == 1
    ag = read_pool(tmp_path)["agents"][0]
    assert ag["busy"] is False and "current" not in ag and "busy_since" not in ag
    assert pl(tmp_path, "busy", "a5be", "T4").returncode == 0
    ag = read_pool(tmp_path)["agents"][0]
    assert ag["busy"] is True and ag["current"] == "T4" and isinstance(ag["busy_since"], int)
    assert pl(tmp_path, "list").out.strip() == "a5be tier=sonnet busy=True current=T4 tasks=0 context_k=20.0 idle_min=0"
    assert not list((tmp_path / ".superlite").glob("*.tmp"))


def test_add_existing_updates_in_place():
    data = {"agents": [{"id": "a", "tier": "haiku", "tasks": ["T1"], "files": ["f"], "context_k": 40.0, "idle_min": 3, "busy": False}]}
    poolmod.add(data, "a", "sonnet", "T2")
    ag = data["agents"][0]
    assert len(data["agents"]) == 1 and ag["tasks"] == ["T1"] and ag["context_k"] == 40.0
    assert ag["tier"] == "sonnet" and ag["current"] == "T2" and ag["busy"] is True


def test_context_k_reads_last_assistant_message(tmp_path):
    assert poolmod.context_k(CAPTURE / "agent.jsonl") == fixture_k() > 0
    empty = tmp_path / "e.jsonl"
    empty.write_text('{"type":"user"}\n', encoding="utf-8")
    assert poolmod.context_k(empty) is None and poolmod.context_k(tmp_path / "missing.jsonl") is None


@pytest.mark.parametrize("stop_id,stop_t,now,busy_since,expect", [
    ("a5be", 5000, 65000, 1000, {"context_k": "fixture", "idle_min": 1.0, "busy": False, "current": "T3"}),
    ("a5be", 500, 2000, 1000, {"busy": True}),
])
def test_sync_reads_real_context(tmp_path, stop_id, stop_t, now, busy_since, expect):
    tr = fixture_transcript(tmp_path)
    sd = tmp_path / ".superlite"
    stops(sd, (stop_id, stop_t, tr))
    data = {"agents": [poolmod.add({"agents": []}, "a5be", "sonnet", "T3")]}
    data["agents"][0]["busy_since"] = busy_since
    poolmod.sync(data, sd, now)
    ag = data["agents"][0]
    for k, v in expect.items():
        assert ag[k] == (fixture_k() if v == "fixture" else v), k


def test_sync_matches_transcript_basename(tmp_path):
    tr = fixture_transcript(tmp_path, "agent-a5be.jsonl")
    sd = tmp_path / ".superlite"
    stops(sd, ("longer-id", 5000, tr))
    data = {"agents": [poolmod.add({"agents": []}, "a5be", "sonnet")]}
    poolmod.sync(data, sd, 5000)
    assert data["agents"][0]["context_k"] == fixture_k()


def test_sync_unreadable_transcript_or_other_agent(tmp_path):
    sd = tmp_path / ".superlite"
    stops(sd, ("a5be", 5000, tmp_path / "gone.jsonl"))
    ag = poolmod.add({"agents": []}, "a5be", "sonnet")
    ag["context_k"] = 44.5
    poolmod.sync({"agents": [ag]}, sd, 65000)
    assert ag["context_k"] == 44.5 and ag["idle_min"] == 1.0
    stops(sd, ("other", 5000, fixture_transcript(tmp_path)))
    ag = poolmod.add({"agents": []}, "a5be", "sonnet")
    before = dict(ag)
    poolmod.sync({"agents": [ag]}, sd, 65000)
    assert ag == before


def test_sync_without_metrics_is_noop_and_cli_counts(tmp_path):
    (tmp_path / ".superlite").mkdir()
    data = {"agents": [poolmod.add({"agents": []}, "a5be", "sonnet", "T3")]}
    before = json.dumps(data)
    assert json.dumps(poolmod.sync(data, tmp_path / ".superlite", 9)) == before
    pl(tmp_path, "add", "a5be", "--tier", "sonnet")
    r = pl(tmp_path, "sync")
    assert r.returncode == 0 and r.out.strip() == "synced 0 agent(s)"
    stops(tmp_path / ".superlite", ("a5be", 5000, fixture_transcript(tmp_path)))
    assert pl(tmp_path, "sync").out.strip() == "synced 1 agent(s)"
    assert read_pool(tmp_path)["agents"][0]["context_k"] == fixture_k()


def test_unknown_agent_exits_2(tmp_path):
    pl(tmp_path, "add", "a5be", "--tier", "sonnet")
    for args in (("busy", "nope", "T1"), ("free", "nope")):
        r = pl(tmp_path, *args)
        assert r.returncode == 2 and len(r.err.strip().splitlines()) == 1 and "nope" in r.err


def test_dispatch_syncs_before_planning(tmp_path):
    p = wave0_plan(tmp_path, "**Tech stack:** Python", "x", PY)
    tr = tmp_path / "t.jsonl"
    tr.write_text(json.dumps({"type": "assistant", "message": {"id": "m", "usage": {
        "input_tokens": 10, "cache_read_input_tokens": 20000, "cache_creation_input_tokens": 10000,
        "cache_creation": {"ephemeral_5m_input_tokens": 10000, "ephemeral_1h_input_tokens": 0}}}}) + "\n", encoding="utf-8")
    sd = tmp_path / ".superlite"
    stops(sd, ("a1", int(time.time() * 1000) - 60000, tr))
    ag = poolmod.add({"agents": []}, "a1", "sonnet")
    ag["context_k"] = 95
    poolmod.save(sd / "pool.json", {"agents": [ag]})
    r = run(DISPATCH, "--plan", p, "--pool", sd / "pool.json", "--ledger", tmp_path / "l.md", cwd=tmp_path)
    assert "evict=" not in r.err and 30.0 <= read_pool(tmp_path)["agents"][0]["context_k"] < 31.0


def test_corrupt_pool_gives_one_stderr_line(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "pool.json").write_text("{not json", encoding="utf-8")
    for args in (("list",), ("sync",), ("busy", "a", "T1")):
        r = pl(tmp_path, *args)
        assert r.returncode != 0 and "Traceback" not in r.err and len(r.err.strip().splitlines()) == 1
    p = wave0_plan(tmp_path, "**Tech stack:** Python", "x", PY)
    r = run(DISPATCH, "--plan", p, "--pool", sd / "pool.json", "--ledger", tmp_path / "l.md", cwd=tmp_path)
    assert r.returncode != 0 and "Traceback" not in r.err


def test_currents_shapes_and_busy_batch(tmp_path):
    assert poolmod.currents({"current": "T1,T2"}) == ["T1", "T2"]
    assert poolmod.currents({"current": ["T1"]}) == ["T1"] and poolmod.currents({"current": "T3"}) == ["T3"] and poolmod.currents({}) == []
    assert pl(tmp_path, "add", "a1", "--tier", "sonnet").returncode == 0
    assert pl(tmp_path, "busy", "a1", "T1,T2").returncode == 0
    ag = read_pool(tmp_path)["agents"][0]
    assert ag["busy"] is True and ag["current"] == "T1,T2" and "current=T1,T2" in pl(tmp_path, "list").out


# ---- pool.sync fills baseline_k: from fleet_io for Herdr and T3 agents (#455, T12), from the READY reply in process (#675) ----
@pytest.mark.parametrize("backend", ["herdr", "t3"])
def test_sync_fills_missing_baseline_for_fleet_agents(tmp_path, monkeypatch, backend):
    (tmp_path / "fleet.json").write_text("{}")
    monkeypatch.setattr(fleet_io, "baseline_k", lambda sd, wid: {"W1": 14.4, "W2": 1.0, "a3": 2.0}[wid])
    data = {"agents": [{"id": "W1", "backend": backend}, {"id": "W2", "backend": backend, "baseline_k": 9.5}, {"id": "a3"}]}
    poolmod.sync(data, tmp_path, 0)
    w1, w2, a3 = data["agents"]
    assert w1["baseline_k"] == 14.4 and w2["baseline_k"] == 9.5 and "baseline_k" not in a3


def test_sync_without_fleet_json_never_calls_baseline(tmp_path, monkeypatch):
    def boom(sd, wid):
        raise AssertionError("baseline_k called")
    monkeypatch.setattr(fleet_io, "baseline_k", boom)
    data = {"agents": [{"id": "W1", "backend": "herdr"}]}
    poolmod.sync(data, tmp_path, 0)
    assert "baseline_k" not in data["agents"][0]


def test_sync_baseline_none_or_error_leaves_key_absent(tmp_path, monkeypatch):
    (tmp_path / "fleet.json").write_text("{}")

    def fake(sd, wid):
        if wid == "W2":
            raise OSError("x")
        return None
    monkeypatch.setattr(fleet_io, "baseline_k", fake)
    data = {"agents": [{"id": "W1", "backend": "herdr"}, {"id": "W2", "backend": "herdr"}]}
    poolmod.sync(data, tmp_path, 0)
    assert all("baseline_k" not in a for a in data["agents"])


def test_eligibility_counts_from_filled_baseline(tmp_path, monkeypatch):
    (tmp_path / "fleet.json").write_text("{}")
    monkeypatch.setattr(fleet_io, "baseline_k", lambda sd, wid: 40.0)
    w1 = {"id": "W1", "backend": "herdr", "context_k": 70}
    assert assign.eligibility(w1, 20.0, None, 2.0) == "context over 80k"
    poolmod.sync({"agents": [w1]}, tmp_path, 0)
    assert assign.eligibility(w1, 20.0, None, 2.0) is None


def rec(kind, **kw):
    return json.dumps({"type": kind, **kw})


def asst(text, usage):
    content = text if isinstance(text, str) else [{"type": "text", "text": text[0]}]
    return rec("assistant", message={"role": "assistant", "content": content, "usage": usage})


def ready_transcript(path, ready_k=49.0, end_k=55.0, first_text="READY"):
    ready_usage = {"input_tokens": 3, "cache_read_input_tokens": int(ready_k * 1000) - 3 - 8997, "cache_creation_input_tokens": 8997}
    lines = [
        rec("user", message={"role": "user", "content": "Read /x/.superlite/prime.md, then reply READY"}),
        asst([first_text], ready_usage),
        json.dumps({"type": "user", "isMeta": True, "origin": {"kind": "coordinator"}, "message": {"role": "user", "content": [
            {"type": "text", "text": "The coordinator sent a message while you were working: Task T2"}]}}),
        asst(["DONE"], {"input_tokens": 5, "cache_read_input_tokens": int(end_k * 1000) - 5}),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def ip_stop(sd, tr, t=1000):
    sd.mkdir(exist_ok=True)
    (sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": t, "agent_id": "a1", "type": "superlite:implementer",
                                                  "transcript": str(tr), "last": "DONE"}) + "\n", encoding="utf-8")


def ip_agent(**kw):
    return {"id": "a1", "tier": "sonnet", "tasks": ["T1"], "files": [], "context_k": 20, "idle_min": 0, "busy": False, **kw}


def test_ready_k(tmp_path):
    p = ready_transcript(tmp_path / "agent-a1.jsonl")
    assert poolmod.ready_k(str(p)) == 49.0 and poolmod.context_k(str(p)) == 55.0
    p.write_text("not json\n" + p.read_text(encoding="utf-8"), encoding="utf-8")
    assert poolmod.ready_k(str(p)) == 49.0
    p = ready_transcript(tmp_path / "b.jsonl", first_text="Working on T2")
    with p.open("a", encoding="utf-8") as f:
        f.write(asst(["READY"], {"input_tokens": 1}) + "\n")
    assert poolmod.ready_k(str(p)) is None and poolmod.ready_k(str(tmp_path / "missing.jsonl")) is None
    p = tmp_path / "c.jsonl"
    p.write_text(asst("READY\n", {"input_tokens": 3, "cache_read_input_tokens": 40000, "cache_creation_input_tokens": 8997}) + "\n", encoding="utf-8")
    assert poolmod.ready_k(str(p)) == 49.0
    p = tmp_path / "d.jsonl"
    p.write_text(asst(["  "], {"input_tokens": 1, "cache_read_input_tokens": 1000}) + "\n"
                 + asst(["READY"], {"input_tokens": 3, "cache_read_input_tokens": 48997}) + "\n", encoding="utf-8")
    assert poolmod.ready_k(str(p)) == 49.0


@pytest.mark.parametrize("end_k,expect", [(55.0, None), (129.0, "context over 80k")])
def test_sync_fills_in_process_baseline(tmp_path, end_k, expect):
    sd = tmp_path / ".superlite"
    ip_stop(sd, ready_transcript(tmp_path / "agent-a1.jsonl", end_k=end_k))
    data = {"agents": [ip_agent()]}
    poolmod.sync(data, sd, 2000)
    ag = data["agents"][0]
    assert ag["baseline_k"] == 49.0 and ag["context_k"] == end_k and assign.eligibility(ag, 20.0, None, 2.0) == expect


@pytest.mark.parametrize("kw,first_text,expect", [({"baseline_k": 30.0}, "READY", 30.0), ({}, "DONE", 49.0)])  # #1962: no READY turn, first context + prime (none here)
def test_sync_keeps_existing_baseline_or_fallback(tmp_path, kw, first_text, expect):
    sd = tmp_path / ".superlite"
    ip_stop(sd, ready_transcript(tmp_path / "agent-a1.jsonl", first_text=first_text))
    data = {"agents": [ip_agent(**kw)]}
    poolmod.sync(data, sd, 2000)
    assert data["agents"][0].get("baseline_k") == expect


def test_sync_never_reads_ready_for_herdr(tmp_path, monkeypatch):
    sd = tmp_path / ".superlite"
    ip_stop(sd, ready_transcript(tmp_path / "agent-a1.jsonl"))

    def boom(*a, **k):
        raise AssertionError("ready_k called")
    monkeypatch.setattr(poolmod, "ready_k", boom)
    data = {"agents": [ip_agent(backend="herdr")]}
    poolmod.sync(data, sd, 2000)
    assert "baseline_k" not in data["agents"][0]


def ip_world(tmp_path, end_k):
    tmp_path.mkdir(parents=True, exist_ok=True)
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "src/t1.py"}, {"id": "T2", "owns": "src/t2.py"}])
    sd = tmp_path / ".superlite"
    ip_stop(sd, ready_transcript(tmp_path / "agent-a1.jsonl", end_k=end_k), t=time.time() * 1000)  # a fresh stop: not idle
    pf = sd / "pool.json"
    pf.write_text(json.dumps({"agents": [ip_agent()]}), encoding="utf-8")
    ledger = sd / "progress.md"
    ledger.write_text("", encoding="utf-8")
    return plan, pf, ledger


def test_dispatch_keeps_or_evicts_in_process_agent(tmp_path):
    plan, pf, ledger = ip_world(tmp_path / "keep", 55.0)
    lines, evict = dispatchmod.run(plan, pf, ledger, committed="T1", gate=False)
    assert "a1" not in evict and any("a1" in str(ln) for ln in lines)
    assert json.loads(pf.read_text(encoding="utf-8"))["agents"][0]["baseline_k"] == 49.0
    plan, pf, ledger = ip_world(tmp_path / "evict", 129.0)
    _lines, evict = dispatchmod.run(plan, pf, ledger, committed="T1", gate=False)
    assert evict["a1"].startswith("context over 80k (held ")


# ---- the default pool file follows the session's binding (#84) ----
PB_SID = "pool-binding-1"
RUN_PLAN = FIXTURES / "run_plan" / "plan.md"


def tool(name, *args, cwd):
    return subprocess.run([sys.executable, str(ENTRY), name, *map(str, args)], capture_output=True,
                          text=True, cwd=cwd, encoding="utf-8", timeout=60)


def pb_run(tmp_path, monkeypatch, pool=None):
    """A run folder bound to the session, and the launch folder the coordinator's cwd fell back to."""
    run_, launch = tmp_path / "run", tmp_path / "launch"
    (run_ / ".git").mkdir(parents=True)
    (run_ / ".superlite").mkdir()
    launch.mkdir()
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", PB_SID)
    state.bind(run_ / ".superlite")
    if pool:
        (run_ / ".superlite" / "pool.json").write_text(json.dumps(pool), encoding="utf-8")
    return run_, launch


def test_pool_add_outside_the_run_writes_the_bound_pool(tmp_path, monkeypatch):
    run_, launch = pb_run(tmp_path, monkeypatch)
    r = tool("pool", "add", "a1", "--tier", "sonnet", cwd=launch)
    assert r.returncode == 0, r.stderr
    assert [a["id"] for a in json.loads((run_ / ".superlite" / "pool.json").read_text(encoding="utf-8"))["agents"]] == ["a1"]
    assert not (launch / ".superlite").exists()


@pytest.mark.parametrize("args,out", [(("task", "T1"), "parser"), (("assign", "--task", "T1"), "")])
def test_tools_outside_the_run_read_the_bound_pool(tmp_path, monkeypatch, args, out):
    _run, launch = pb_run(tmp_path, monkeypatch, {"plan": str(RUN_PLAN), "agents": []})
    r = tool(*args, cwd=launch)
    assert r.returncode == 0 and out in r.stdout, r.stderr


def test_without_a_session_the_pool_stays_in_the_cwd(tmp_path):
    r = tool("pool", "add", "a1", "--tier", "sonnet", cwd=tmp_path)
    assert r.returncode == 0 and (tmp_path / ".superlite" / "pool.json").is_file(), r.stderr


# ---- pool prune (#384, #1065, T12): drop entries of agents that no longer exist; `pool add` records the session ----
def pagent(aid, **kw):
    return {"id": aid, "tier": "sonnet", "tasks": [], "files": [], "context_k": 20, "idle_min": 0, "busy": False, **kw}


def write_pool(tmp_path, agents, workers=None):
    sd = tmp_path / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "pool.json").write_text(json.dumps({"plan": "p.md", "agents": agents}), encoding="utf-8")
    if workers is not None:
        (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": workers}), encoding="utf-8")
    return sd


def ids(path):
    return [a["id"] for a in json.loads(Path(path).read_text(encoding="utf-8"))["agents"]]


def pool_cli(tmp_path, *args, sid="new"):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k != "CLAUDE_CODE_SESSION_ID"}
    env.update(SUPERLITE_SESSION_ID=sid, SUPERLITE_HOME=str(tmp_path / "home"))
    return subprocess.run([sys.executable, str(ENTRY), POOL, *args, "--pool", str(tmp_path / ".superlite" / "pool.json")],
                          capture_output=True, text=True, cwd=tmp_path, env=env)


W5_MXN = {"name": "sl-x-w5", "state": "busy", "machine": "mxn"}


@pytest.mark.parametrize("agents,workers,sid,names,removed,kept,left", [
    ([pagent("a1", session="old", busy=True, current="T3,T4"), pagent("a2", session="new")], {}, "new", None,
     [("a1", "in-process agent of session old, not this session; was busy with T3,T4")], [], ["a2"]),
    ([pagent("a1", session="old", current="T3")], {}, "new", None, [("a1", "in-process agent of session old, not this session")], [], []),
    ([pagent("a1", busy=True, current=["T5"])], {}, "new", None, [], [("a1", "no session recorded; sl pool remove a1 if it is gone")], ["a1"]),
    ([pagent("a1", session="old")], {}, None, None, [], [("a1", "no session id to check it against")], ["a1"]),
    ([pagent("W1", busy=True, current="T2"), pagent("W2"), pagent("W3")],
     {"W1": {"name": "sl-x-w1", "state": "busy"}, "W2": {"name": "sl-x-w2", "state": "ready"}, "W3": {"name": "sl-x-w3", "state": "stopped"}},
     "new", {"sl-x-w2", "other"}, [("W1", "fleet worker gone from Herdr; was busy with T2"), ("W3", "fleet worker stopped")], [], ["W2"]),
    ([pagent("W1"), pagent("W3")], {"W1": {"name": "sl-x-w1", "state": "ready"}, "W3": {"name": "sl-x-w3", "state": "stopped"}},
     "new", None, [("W3", "fleet worker stopped")], [("W1", "Herdr unreachable")], ["W1"]),
    # #1065: a record with `machine` lives on another Mac's Herdr; local Herdr names never judge it
    ([pagent("W5", busy=True, current="T1", machine="mxn")], {"W5": W5_MXN}, "new", {"other"}, [], [], ["W5"]),
    ([pagent("W5", busy=True, current="T1", machine="mxn")], {"W5": dict(W5_MXN, state="blocked")}, "new", None, [], [], ["W5"]),
    ([pagent("W5", busy=True, current="T1", machine="mxn")], {"W5": dict(W5_MXN, state="stopped")}, "new", {"sl-x-w5"},
     [("W5", "fleet worker stopped; was busy with T1")], [], []),
    ([pagent("W5", busy=True, current="T1")], {"W5": W5_MXN}, "new", set(), [], [], ["W5"]),
    ([{"id": "W1", "backend": "t3"}], {"W1": {"name": "sl-a-w1", "state": "ready", "backend": "t3"}}, "s", set(), [], [], ["W1"]),
])
def test_prune(agents, workers, sid, names, removed, kept, left):
    data = {"agents": agents}
    assert poolmod.prune(data, workers, sid, names) == (removed, kept)
    assert [a["id"] for a in data["agents"]] == left


def test_remote_t3():
    assert poolmod._remote({"id": "W1", "backend": "t3"}, {"state": "ready"}) is True
    assert poolmod._remote({"id": "W1", "backend": "herdr"}, {"state": "ready"}) is False
    assert poolmod._remote({}, {"backend": "t3"}) is True


def test_prune_file_saves_and_prints(tmp_path, monkeypatch):
    sd = write_pool(tmp_path, [pagent("a1", session="old", busy=True, current="T3"), pagent("a2", session="new")])
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "new")
    assert poolmod.prune_file(str(sd / "pool.json")) == [
        "removed a1 (in-process agent of session old, not this session; was busy with T3)", "pool: removed 1 of 2 agents"]
    assert ids(sd / "pool.json") == ["a2"] and json.loads((sd / "pool.json").read_text(encoding="utf-8"))["plan"] == "p.md"


@pytest.mark.parametrize("agents,workers,names,lines,left", [
    ([pagent("W1"), pagent("W2"), pagent("a3")],
     {"W1": {"name": "sl-a-w1", "state": "ready"}, "W2": {"name": "sl-a-w2", "state": "busy", "task": "T2"}}, {"sl-a-w2"},
     ["removed W1 (fleet worker gone from Herdr)", "kept a3 (no session recorded; sl pool remove a3 if it is gone)",
      "pool: removed 1 of 3 agents"], ["W2", "a3"]),
    ([pagent("W1")], {"W1": {"name": "sl-a-w1"}}, {"sl-a-w1"}, ["pool: nothing to prune (1 agent)"], ["W1"]),
    ([pagent("W1"), pagent("W5", busy=True, current="T1", machine="mxn")],
     {"W1": {"name": "sl-a-w1", "state": "ready"}, "W5": {"name": "sl-a-w5", "state": "busy", "task": "T1", "machine": "mxn"}}, set(),
     ["removed W1 (fleet worker gone from Herdr)", "pool: removed 1 of 2 agents"], ["W5"]),
    ([pagent("W5", busy=True, current="T1")], {"W5": {"name": "sl-a-w5", "state": "busy", "task": "T1", "machine": "mxn"}}, set(),
     ["pool: nothing to prune (1 agent)"], ["W5"]),
])
def test_prune_file_reads_fleet_json(tmp_path, monkeypatch, agents, workers, names, lines, left):
    sd = write_pool(tmp_path, agents, workers)
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "new")
    monkeypatch.setattr(poolmod, "herdr_names", lambda: names)
    assert poolmod.prune_file(str(sd / "pool.json")) == lines
    assert ids(sd / "pool.json") == left


@pytest.mark.parametrize("remote", [False, True])
def test_prune_file_asks_herdr_only_for_live_local_fleet_workers(tmp_path, monkeypatch, remote):
    if remote:
        sd = write_pool(tmp_path, [pagent("W5", busy=True, current="T1", machine="mxn")],
                        {"W5": {"name": "sl-a-w5", "state": "busy", "task": "T1", "machine": "mxn"}})
    else:
        sd = write_pool(tmp_path, [pagent("a2", session="new")])
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "new")
    calls = []
    monkeypatch.setattr(poolmod, "herdr_names", lambda: calls.append(1) or set())
    before = (sd / "pool.json").read_text(encoding="utf-8")
    assert poolmod.prune_file(str(sd / "pool.json")) == ["pool: nothing to prune (1 agent)"]
    assert calls == [] and (sd / "pool.json").read_text(encoding="utf-8") == before


def test_prune_file_without_a_pool(tmp_path):
    sd = tmp_path / ".superlite"
    assert poolmod.prune_file(str(sd / "pool.json")) == [f"pool: no pool.json in {sd}"] and not (sd / "pool.json").exists()


def test_cli_add_records_the_session_and_prune_follows_it(tmp_path):
    r = pool_cli(tmp_path, "add", "a9", "--tier", "sonnet", "--current", "T1")
    assert r.returncode == 0, r.stderr
    assert json.loads((tmp_path / ".superlite" / "pool.json").read_text(encoding="utf-8"))["agents"][0]["session"] == "new"
    r = pool_cli(tmp_path, "prune")
    assert (r.returncode, r.stdout.splitlines()) == (0, ["pool: nothing to prune (1 agent)"]), r.stderr
    r = pool_cli(tmp_path, "prune", sid="later")
    assert r.returncode == 0 and r.stdout.splitlines() == [
        "removed a9 (in-process agent of session new, not this session; was busy with T1)", "pool: removed 1 of 1 agent"], r.stderr
    assert ids(tmp_path / ".superlite" / "pool.json") == []


def test_prune_file_rereads_fleet_json_under_the_lock(tmp_path, monkeypatch):
    sd = write_pool(tmp_path, [pagent("W1")], {"W1": {"name": "sl-a-w1", "state": "ready"}})
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "new")
    monkeypatch.setattr(poolmod, "herdr_names", lambda: {"sl-a-w1"})
    held, loads = [], []
    real_locked, real_load = fleet_store.locked, fleet_store.load

    @contextlib.contextmanager
    def locked(d):
        with real_locked(d):
            held.append(True)
            try:
                yield
            finally:
                held.clear()

    def load(d):
        loads.append(bool(held))
        return real_load(d)
    for mod in (fleet_state, fleet_store):
        monkeypatch.setattr(mod, "locked", locked, raising=False)
        monkeypatch.setattr(mod, "load", load, raising=False)
    poolmod.prune_file(str(sd / "pool.json"))
    assert loads[-1] is True


def test_prune_file_leaves_the_pool_of_another_live_session(tmp_path, monkeypatch):
    sd = write_pool(tmp_path, [pagent("a1", session="old")])
    home = tmp_path / "home"
    (sd / "session").write_text("other\n", encoding="utf-8")
    (home / "sessions").mkdir(parents=True)
    (home / "sessions" / "other").write_text(f"{sd}\n", encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "new")
    assert poolmod.prune_file(str(sd / "pool.json")) == [
        f"pool: not pruned: {sd} belongs to session other; take the run over first: sl orchestrator takeover --plan {sd}"]
    assert ids(sd / "pool.json") == ["a1"]


def test_prune_file_survives_non_dict_fleet_worker_records(tmp_path, monkeypatch):
    sd = write_pool(tmp_path, [pagent("W1")], {"W1": 5})
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "new")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    assert poolmod.prune_file(str(sd / "pool.json"))[-1].startswith("pool:")
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": [1]}), encoding="utf-8")
    assert poolmod.prune_file(str(sd / "pool.json"))[-1].startswith("pool:")


# ---- #1561: the suite term fits a per-run overhead and a seconds-per-case slope to the fast-run ledger lines ----
FOUR = [(1, 200.1), (10, 201.0), (100, 210.0), (500, 250.0)]
SWIFT = "Tests/AppTests/BigTests.swift"


def fast_ledger(tmp_path, runs, extra=()):
    led = tmp_path / ".superlite" / "progress.md"
    led.parent.mkdir(exist_ok=True)
    lines = [f"- tests fast passed={n} failed=0 skipped=0 seconds={s}" for n, s in runs] + list(extra)
    led.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return led


def write_swift(tmp_path, n=271):
    f = tmp_path / SWIFT
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("".join(f"@Test func c{i}() {{}}\n" for i in range(n)), encoding="utf-8")


def test_case_fit(tmp_path):
    extra = ["- tests full passed=900 failed=0 skipped=0 seconds=90.0", "- tests fast passed=50 failed=0 skipped=0 seconds=0.0"]
    assert predict.ledger_case_fit([fast_ledger(tmp_path, FOUR, extra)]) == (200.0, 0.1, 4)
    for runs in ([(100, 50.0)] * 3, [], [(20, 110.0)] * 3 + [(21, 230.0)], [(20, 110.0), (21, 112.0)]):
        assert predict.ledger_case_fit([fast_ledger(tmp_path, runs)]) is None, runs
    fit = predict.ledger_case_fit([fast_ledger(tmp_path, [(20, 110.0), (21, 112.0), (60, 130.0)])])
    assert fit is not None and abs(fit[1] - 0.5) < 0.01
    t = predict._read_live(tmp_path, shipped())["tests"]
    assert t["case_source"] == "history" and abs(t["case_s"] - 0.5) < 0.01


def test_read_live_history_and_prior(tmp_path):
    fast_ledger(tmp_path, FOUR)
    t = predict._read_live(tmp_path, shipped())["tests"]
    assert (t["case_s"], t["run_overhead_s"], t["case_source"]) == (0.1, 200.0, "history")
    fast_ledger(tmp_path, [])
    t = predict._read_live(tmp_path, shipped())["tests"]
    assert (t["case_s"], t["run_overhead_s"], t["case_source"]) == (0.2, 0.0, "prior")


def test_field_shape_drops_overhead_per_case(tmp_path):
    runs = [(1, 110.0), (5, 180.0), (20, 170.0), (60, 160.0), (150, 240.0), (600, 230.0)]
    fit = predict.ledger_case_fit([fast_ledger(tmp_path, runs)])
    assert fit is not None
    overhead, slope, lines = fit
    assert slope < 0.5 and overhead > 100 and lines == 6
    write_swift(tmp_path)
    coef = predict.apply_live(shipped(), predict._read_live(tmp_path, shipped()))
    assert predict_one(tmp_path, coef, owns=SWIFT)["suite"]["run_min"] < 4.0


def test_suite_term_adds_overhead(tmp_path):
    write_swift(tmp_path)
    coef = live_coef(tmp_path, case_s=0.1)
    coef["live"]["tests"]["run_overhead_s"] = 200.0
    assert predict_one(tmp_path, coef, owns=SWIFT)["suite"] == {
        "files": [SWIFT], "cases": 271, "case_s": 0.1, "overhead_s": 200.0, "run_min": 3.785, "extra_min": 8.355}


def test_zero_slope_with_overhead_keeps_suite(tmp_path):
    write_cases(tmp_path, 30)
    coef = live_coef(tmp_path, case_s=0.0)
    coef["live"]["tests"]["run_overhead_s"] = 180.0
    got = predict_one(tmp_path, coef)
    assert got["suite"]["run_min"] == 3.0 and got["extra_min"] == 6.0


# ---- #1383: history calibrates the task cost per model (median actual / predicted) and adds the measured rework share ----
SHIPPED = predict.CONFIG_DIR / "predictor.json"
CAL = {"sonnet": {"rows": 20, "scale": 2.0, "rework": 0.5}}


def cost_rows(n, factor, rework=0.25, model="sonnet", loc=100):
    coef, models = predict.load_coef(str(SHIPPED)), predict.load_models()
    base = predict.cost_from({"components": 1, "loc": loc, "tests": "fast"}, predict.feats_peak(loc, coef), model, models, coef)["usd"]["total"]
    return [{"model": model, "loc": loc, "components": 1, "tests": "fast", "cost_usd": base * factor,
             "rework_cost": base * factor * rework} for _ in range(n)]


def test_cost_scales():
    models, coef = predict.load_models(), predict.load_coef(str(SHIPPED))
    assert predict.cost_scales(cost_rows(20, 3.0), models, coef) == {"sonnet": {"rows": 20, "scale": 3.0, "rework": 0.25}}
    assert predict.cost_scales(cost_rows(19, 3.0), models, coef) == {}
    assert predict.cost_scales(cost_rows(20, 50.0, rework=5.0), models, coef) == {"sonnet": {"rows": 20, "scale": 6.0, "rework": 2.0}}
    assert predict.cost_scales([{"model": "sonnet", "loc": None, "cost_usd": 1.0}] * 30, models, coef) == {}
    data = cost_rows(20, 3.0)
    data[0]["rework_cost"] = "n/a"
    data[1]["components"] = "two"
    assert predict.cost_scales(data, models, coef) == {"sonnet": {"rows": 20, "scale": 3.0, "rework": 0.237}}


def test_predict_task_applies_the_calibration(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text("# P\n\n**Goal:** t.\n\n### T1 task · Complexity 2 · Est. context 30k\n**Owns:** src/a.py\n**Components:** 1\n"
                 "**LOC owned:** 100\n**Tests:** fast\n**Model:** sonnet\n", encoding="utf-8")
    pl_, models, coef = plan_tools.Plan.load(str(p)), predict.load_models(), predict.load_coef(str(SHIPPED))
    base = predict.predict_task(pl_.tasks[0], models, coef)
    cal = predict.predict_task(pl_.tasks[0], models, dict(coef, cost_calibration=CAL))
    assert cal["cost"]["input"] == pytest.approx(base["cost"]["input"] * 2.0, abs=1e-5)
    assert cal["cost"]["rework"] == pytest.approx(base["cost"]["total"], abs=1e-5)
    assert cal["cost"]["total"] == pytest.approx(base["cost"]["total"] * 3.0, abs=1e-5)
    assert cal["cost_calibration"] == CAL["sonnet"]
    assert cal["est_time_min"] == base["est_time_min"] and cal["tokens"] == base["tokens"]
    out = predict.predict_plan(pl_, models, dict(coef, cost_calibration=CAL))
    assert out["totals"]["cost_usd"]["rework"] == pytest.approx(cal["cost"]["rework"], abs=1e-6)
    assert out["cost_calibration"] == CAL


def test_load_coef_reads_the_calibration_from_history(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    (home / "history.jsonl").write_text("".join(json.dumps(dict(r, task=f"T{i}", duration_s=300.0, language="python")) + "\n"
                                                for i, r in enumerate(cost_rows(20, 3.0))), encoding="utf-8")
    assert predict.load_coef()["cost_calibration"] == {"sonnet": {"rows": 20, "scale": 3.0, "rework": 0.25}}
    assert "cost_calibration" not in predict.load_coef(str(SHIPPED))


# ---- #1383: every plan's forecast carries the expected final-review rounds, from history when the live inputs hold enough runs ----
def shipped():
    return predict.load_coef(str(SHIPPED))


def fr_plan(tmp_path, n=2):
    blocks = "".join(f"### T{i} task · Complexity 2 · Est. context 30k\n**Owns:** src/m{i}.py\n**Components:** 1\n**LOC owned:** 80\n"
                     "**Tests:** fast\n**Model:** sonnet\n\n" for i in range(1, n + 1))
    p = tmp_path / "plan.md"
    p.write_text("# P\n\n**Goal:** test.\n\n" + blocks, encoding="utf-8")
    return plan_tools.Plan.load(str(p))


def metrics_file(path, events):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in events) + "not json\n", encoding="utf-8")
    return path


def ev(kind, agent, typ="fleet:superlite:final-reviewer"):
    return {"ev": kind, "t": 1, "agent_id": agent, "type": typ}


FR_OFF = {"rounds": 0.0, "round_min": 2.5, "min": 0.0, "usd": 0.0, "source": "prior"}


@pytest.mark.parametrize("coef,expect", [
    ({}, {"rounds": 1.25, "round_min": 2.5, "min": 3.125, "usd": 0.625, "source": "prior"}),
    ({"live": {"final_review": {"rounds": 1.5, "runs": 12}}}, {"rounds": 1.5, "round_min": 2.5, "min": 3.75, "usd": 0.75, "source": "history (12 runs)"}),
    ({"final_review": {"rounds": 0}}, FR_OFF),
    ({"final_review": {"rounds": 0}, "live": {"final_review": {"rounds": 1.5, "runs": 12}}}, FR_OFF),
])
def test_final_review(coef, expect):
    assert predict.final_review(coef) == expect


def test_plan_without_flagged_words_gets_a_final_review_part(tmp_path):
    out = predict.predict_plan(fr_plan(tmp_path), predict.load_models(), shipped())
    t = out["tasks"]
    assert all("review" not in x for x in t.values()) and out["final_review"]["source"] == "prior"
    assert out["totals"]["parts"] == {"final_review": 3.125} and out["totals"]["extra_min"] == 3.125
    assert out["totals"]["cost_usd"]["final_review"] == 0.625
    assert out["totals"]["cost_usd"]["total"] == pytest.approx(t["T1"]["cost"]["total"] + t["T2"]["cost"]["total"] + 0.625, abs=1e-5)
    assert out["totals"]["sum_task_min"] == round(t["T1"]["est_time_min"] + t["T2"]["est_time_min"], 3)


def test_final_review_rounds_counts_distinct_reviewers(tmp_path):
    p = metrics_file(tmp_path / "m.jsonl", [ev("launch", "W4"), ev("stop", "W4"), ev("launch", "W7"), ev("stop", "W7"),
                                             ev("stop", "a1", "superlite:final-reviewer"), ev("launch", "W2", "fleet:superlite:implementer")])
    assert predict.final_review_rounds(p) == 3 and predict.final_review_rounds(tmp_path / "missing.jsonl") == 0


def test_history_final_rounds_reads_archived_runs(tmp_path, monkeypatch):
    runs = tmp_path / ".superlite" / "runs"
    metrics_file(runs / "20261201-100000-B1" / "metrics.jsonl", [ev("launch", "W1")])
    metrics_file(runs / "20261201-110000-B2" / "metrics.jsonl", [ev("launch", "W1"), ev("launch", "W2")])
    metrics_file(runs / "20261201-120000-B3" / "metrics.jsonl", [ev("launch", "W1", "fleet:superlite:implementer")])
    metrics_file(runs / "20261201-130000-B4" / "metrics.jsonl", [ev("launch", f"W{i}") for i in range(20)])
    assert sorted(predict.history_final_rounds(tmp_path)) == [1, 2]
    runs = tmp_path / "k" / ".superlite" / "runs"  # never opens runs beyond keep
    old = metrics_file(runs / "old" / "metrics.jsonl", [ev("launch", "W1")])
    new = metrics_file(runs / "new" / "metrics.jsonl", [ev("launch", "W1"), ev("launch", "W2")])
    os.utime(old, (1000, 1000))
    os.utime(new, (2000, 2000))
    opened, real = [], predict.final_review_rounds
    monkeypatch.setattr(predict, "final_review_rounds", lambda p: opened.append(p) or real(p))
    assert predict.history_final_rounds(tmp_path / "k", keep=1) == [2] and opened == [new]


def test_live_block_carries_history_rounds(tmp_path, monkeypatch):
    coef = predict.apply_live(shipped(), {"tests": {}, "contention": {}, "final_review": {"rounds": 1.4, "runs": 5}})
    assert predict.final_review(coef)["source"] == "history (5 runs)"
    assert predict.final_review(predict.strip_live(coef))["source"] == "prior"
    monkeypatch.setattr(predict, "history_final_rounds", lambda root, keep=30, max_rounds=8: [1, 1, 2, 1, 2])
    assert predict._read_live(tmp_path, shipped())["final_review"] == {"rounds": 1.4, "runs": 5}
    monkeypatch.setattr(predict, "history_final_rounds", lambda root, keep=30, max_rounds=8: [1, 2])
    assert "final_review" not in predict._read_live(tmp_path, shipped())


def test_refit_never_writes_the_users_cost_calibration(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    row = {"model": "sonnet", "loc": 100, "components": 1, "tests": "fast", "cost_usd": 5.0, "duration_s": 300.0}
    (tmp_path / "history.jsonl").write_text("".join(json.dumps(dict(row, task=f"T{i}")) + "\n" for i in range(predict.COST_MIN_ROWS)), encoding="utf-8")
    assert "cost_calibration" in predict.load_coef()
    results = tmp_path / "results.json"
    results.write_text(json.dumps([dict(row, loc=100 * i) for i in range(1, 5)]), encoding="utf-8")
    out = tmp_path / "predictor.json"
    assert predict.main(["--refit", str(results), "--out", str(out)]) == 0
    assert "cost_calibration" not in json.loads(out.read_text(encoding="utf-8"))


# ---- #605: the forecast adds a project's test-run cost, slot contention and an evidence-checked prose factor ----
def fc_live(fast=6.0, full=12.0, others=0, full_lock=False, factor=1.0, full_factor=1.0):
    return {"tests": {"fast_min": fast, "full_min": full, "fast_source": "test-cmd.json" if fast is not None else None,
                      "full_source": "test-cmd.json" if full is not None else None, "fast_runs": 0, "full_runs": 0, "slots": None},
            "contention": {"others": others, "full_lock": full_lock, "slots": 2, "factor": factor, "full_factor": full_factor}}


def fc_task(tid="T1", owns="src/a.py, tests/test_a.py", tests="fast", kind=None):
    lines = [f"### {tid} task {tid.lower()} · Complexity 2 · Est. context 30k", f"**Owns:** {owns}", "**Components:** 1",
             "**LOC owned:** 100", f"**Tests:** {tests}", "**Model:** sonnet"]
    if kind:
        lines.append(f"**Kind:** {kind}")
    return "\n".join(lines) + "\n"


def fc_plan(*blocks):
    return plan_tools.Plan("# P\n\n**Goal:** test.\n\n" + "\n".join(blocks))


def one(**kw):
    return fc_plan(fc_task(**kw)).tasks[0]


def test_a_fast_task_adds_three_runs_less_the_included_minutes():
    models, t = predict.load_models(), one()
    base = predict.predict_task(t, models, shipped())
    got = predict.predict_task(t, models, predict.apply_live(shipped(), fc_live()))
    assert got["est_time_min"] == pytest.approx(base["est_time_min"] + 3 * 6.0 - 3 * 0.5, abs=0.002)
    assert got["test_min"] == pytest.approx(16.5) and "test_min" not in base


@pytest.mark.parametrize("tests,live_kw,expect", [
    ("slow", {}, "slow"), ("build", {}, 6.0 - 0.5), ("fast", {"others": 3, "factor": 2.0}, 3 * 6.0 * 2.0 - 1.5)])
def test_task_test_minutes(tests, live_kw, expect):
    coef = predict.apply_live(shipped(), fc_live(**live_kw))
    got = predict.predict_task(one(tests=tests), predict.load_models(), coef)
    if expect == "slow":
        expect = 18.0 - 1.5 - shipped()["time"]["slow_tests_min"]
    assert got["test_min"] == pytest.approx(expect, abs=0.001)


@pytest.mark.parametrize("live_kw", [{"fast": 0.1, "full": 0.4}, {"fast": None, "full": None, "others": 2, "factor": 1.5, "full_factor": 2.0}])
def test_cheap_or_unknown_suites_change_nothing(live_kw):
    models, t = predict.load_models(), one()
    coef = predict.apply_live(shipped(), fc_live(**live_kw))
    got, base = predict.predict_task(t, models, coef), predict.predict_task(t, models, shipped())
    assert got["est_time_min"] == base["est_time_min"] and got.get("test_min", 0.0) == 0.0
    assert coef["schedule"]["tail_min"] == shipped()["schedule"]["tail_min"]
    assert coef["size_band"]["high_min"] == shipped()["size_band"]["high_min"]
    if live_kw["fast"] is None:
        assert coef["live"]["contention"]["others"] == 2


def test_size_band_and_tail():
    base, coef = shipped(), predict.apply_live(shipped(), fc_live())
    assert coef["size_band"]["high_min"] == pytest.approx(base["size_band"]["high_min"] + 16.5)
    assert coef["size_band"]["low_min"] == base["size_band"]["low_min"] and coef["live"]["task_test_min"] == pytest.approx(16.5)
    coef = predict.apply_live(shipped(), fc_live(others=3, full_factor=2.5))
    assert coef["schedule"]["tail_min"] == pytest.approx(base["schedule"]["tail_min"] + 12.0 * 2.5 - 1.0)
    assert coef["live"]["tail_add_min"] == pytest.approx(29.0)


def test_the_language_scale_leaves_the_test_minutes_alone():
    models, t = predict.load_models(), one()
    coef = shipped()
    coef["time"]["language_scale"] = 0.5
    base = predict.predict_task(t, models, coef)["est_time_min"]
    assert predict.predict_task(t, models, predict.apply_live(coef, fc_live()))["est_time_min"] == pytest.approx(base + 16.5, abs=0.002)


def test_apply_live_is_pure_strip_restores_and_refit_never_stores():
    coef = shipped()
    predict.apply_live(coef, fc_live(others=3, full_factor=2.5))
    assert coef == shipped()
    assert predict.strip_live(predict.apply_live(shipped(), fc_live(others=3, full_factor=2.5))) == shipped()
    obs = [{"components": 1.0, "loc": float(50 + 10 * i), "slow": False, "model": "sonnet", "actual": 1.5 + 0.02 * i, "overhead": None}
           for i in range(8)]
    new, _ = predict.refit(obs, predict.load_models(), predict.apply_live(shipped(), fc_live(others=3, full_factor=2.5)))
    assert "live" not in new and new["schedule"]["tail_min"] == shipped()["schedule"]["tail_min"]


def test_the_plan_forecast_names_its_live_inputs():
    plan, models = fc_plan(fc_task()), predict.load_models()
    out = predict.predict_plan(plan, models, predict.apply_live(shipped(), fc_live()))
    assert out["live"]["tests"]["fast_min"] == 6.0 and out["live"]["task_test_min"] == pytest.approx(16.5) and "base" not in out["live"]
    assert "live" not in predict.predict_plan(plan, models, shipped())


def test_prose_tasks():
    models, coef = predict.load_models(), shipped()
    p = predict.predict_task(one(owns="docs/tools.md, skills/x/SKILL.md"), models, coef)
    c = predict.predict_task(one(), models, coef)
    assert p["features"]["prose"] is True and "prose" not in c["features"]
    assert p["est_time_min"] == pytest.approx(c["est_time_min"] * 2.0, abs=0.002)
    assert p["tokens"]["cache_read"] == pytest.approx(c["tokens"]["cache_read"] * 3.0, rel=0.02)
    assert predict.is_prose(one(kind="prose"), coef) and not predict.is_prose(one(owns="docs/a.md", kind="mechanical"), coef)
    assert not predict.is_prose(one(owns="docs/a.md, scripts/a.py"), coef)
    assert predict.is_prose(one(owns="README.MD, docs/x.rst, notes.txt"), coef)
    coef = predict.apply_live(shipped(), fc_live())  # prose leaves the test minutes alone
    p = predict.predict_task(one(owns="docs/a.md"), models, coef)
    c = predict.predict_task(one(), models, coef)
    assert p["test_min"] == c["test_min"] == pytest.approx(16.5)
    assert p["est_time_min"] - 16.5 == pytest.approx((c["est_time_min"] - 16.5) * 2.0, abs=0.003)


@pytest.fixture
def live_on(monkeypatch, tmp_path):
    monkeypatch.setenv(predict.LIVE_ENV, "1")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(predict, "_LIVE_CACHE", {})
    return monkeypatch


def test_load_coef_live_inputs(live_on):
    live_on.setattr(predict, "live_inputs", lambda coef: fc_live())
    assert predict.load_coef()["live"]["tests"]["fast_min"] == 6.0
    assert "live" not in predict.load_coef(SHIPPED)  # an explicit coef file has none
    live_on.setenv(predict.LIVE_ENV, "0")
    assert "live" not in predict.load_coef()


def test_a_failing_live_read_never_breaks_a_prediction(live_on):
    def boom(coef):
        raise RuntimeError("probe failed")
    live_on.setattr(predict, "live_inputs", boom)
    assert "live" not in predict.load_coef()


def test_live_inputs_are_read_once_per_window(live_on):
    calls = []
    live_on.setattr(predict, "_read_live", lambda root, coef: calls.append(root) or fc_live())
    predict.load_coef()
    predict.load_coef()
    assert len(calls) == 1


def test_the_script_tests_run_with_the_live_inputs_off():
    assert os.environ.get(predict.LIVE_ENV) == "0"


# ---- predict.load_coef: a per-language time scale learned from history (#10) ----
def write_history(home, language, n, ratio, model="sonnet"):
    models, coef = predict.load_models(), predict.load_coef(SHIPPED)
    home.mkdir(parents=True, exist_ok=True)
    with (home / "history.jsonl").open("a", encoding="utf-8") as fh:
        for i in range(n):
            loc = 40 + 10 * i
            pred = predict.time_from({"components": 1, "loc": loc, "tests": "fast"}, model, models, coef)
            fh.write(json.dumps({"v": 1, "language": language, "task": f"T{i}", "loc": loc, "components": 1, "tests": "fast",
                                 "model": model, "duration_s": round(pred * ratio * 60, 3), "pred_min": 99.0}) + "\n")


@pytest.fixture
def swift_project(tmp_path, monkeypatch):
    root = tmp_path / "app"
    (root / ".superlite").mkdir(parents=True)
    (root / "App.xcodeproj").mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("SUPERLITE_HISTORY_MIN", "100000")  # keep the global refit out: the shipped coefficients stay the base
    return tmp_path / "_sl_home"  # the preamble points SUPERLITE_HOME here


def lang_scale(coef):
    return coef["time"].get("language_scale")


def test_enough_rows_of_the_project_language_scale_its_time(swift_project):
    write_history(swift_project, "swift", predict.LANG_MIN_ROWS, 2.5)
    coef = predict.load_coef()
    assert lang_scale(coef) == pytest.approx(2.5, abs=0.01)
    assert coef["language"] == {"name": "swift", "rows": predict.LANG_MIN_ROWS, "scale": lang_scale(coef)}
    feats, models = {"components": 2, "loc": 120, "tests": "fast"}, predict.load_models()
    assert predict.time_from(feats, "sonnet", models, coef) == pytest.approx(2.5 * predict.time_from(feats, "sonnet", models, predict.load_coef(SHIPPED)), rel=0.01)
    assert lang_scale(predict.load_coef(SHIPPED)) is None  # an explicit coef file has no scale


@pytest.mark.parametrize("rows,expect", [
    ((("swift", -1, 2.5),), None), ((("javascript", 0, 2.5), ("unknown", 0, 2.5)), None), ((("swift", 0, 10.0),), "clamp")])
def test_language_scale_cases(swift_project, rows, expect):
    for lang, delta, ratio in rows:
        write_history(swift_project, lang, predict.LANG_MIN_ROWS + delta, ratio)
    assert lang_scale(predict.load_coef()) == (predict.LANG_CLAMP[1] if expect == "clamp" else expect)


def test_the_plan_forecast_names_the_scale_and_a_refit_never_stores_it(swift_project):
    write_history(swift_project, "swift", predict.LANG_MIN_ROWS, 2.5)
    coef = predict.load_coef()
    assert predict.predict_plan(SimpleNamespace(tasks=[]), predict.load_models(), coef)["language"]["name"] == "swift"
    obs = [{"components": 1.0, "loc": 50.0 * i, "slow": False, "model": "sonnet", "actual": 3.0 * i, "overhead": None} for i in range(1, 6)]
    new, _ = predict.refit(obs, predict.load_models(), coef)
    assert "language" not in new and "language_scale" not in new["time"]


# ---- #605, #659: predict_live reads a project's test-run minutes and the machine's contention ----
DEAD = 99_999_999
CFG = {"slots": 2, "active_window_min": 120, "full_wait_share": 0.5}


def project(tmp_path, name="proj", config=None, ledger=()):
    root = tmp_path / name
    (root / ".superlite").mkdir(parents=True)
    if config is not None:
        (root / ".superlite" / "test-cmd.json").write_text(json.dumps(config), encoding="utf-8")
    if ledger:
        (root / ".superlite" / "progress.md").write_text("# Progress ledger\n\n" + "\n".join(ledger) + "\n", encoding="utf-8")
    return root


def fast(seconds, passed=3, failed=0):
    return f"- tests fast passed={passed} failed={failed} skipped=0 seconds={seconds}"


def full(seconds, recorded=False):
    return f"- tests full passed=900 failed=0 skipped=2 seconds={seconds}" + (" recorded" if recorded else "")


def bind(sid, sd, pid):
    p = state.home() / "sessions" / sid
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"{sd}\n{pid}\n{sd.parent}\n", encoding="utf-8")


def live_run(tmp_path, name, marker="stable.json", age_s=0):
    sd = tmp_path / name / ".superlite"
    sd.mkdir(parents=True)
    f = sd / marker
    f.write_text("{}", encoding="utf-8")
    if age_s:
        old = time.time() - age_s
        os.utime(f, (old, old))
    return sd


def test_run_min_in_test_cmd_json(tmp_path, monkeypatch):
    root = project(tmp_path, config={"test": "make test", "run_min": {"fast": 6, "full": 12}, "slots": 2}, ledger=[fast(1.0)] * 5)
    assert predict_live.project_tests(root, {}) == {"fast_min": 6.0, "full_min": 12.0, "fast_source": "test-cmd.json",
                                                    "full_source": "test-cmd.json", "fast_runs": 0, "full_runs": 0, "slots": 2}
    out = predict_live.project_tests(project(tmp_path, "n", config={"test": "make test", "run_min": 4.5}), {})
    assert (out["fast_min"], out["full_min"], out["slots"]) == (4.5, 4.5, None)
    root = project(tmp_path, "u")
    (root / "go.mod").write_text("module x\n", encoding="utf-8")
    user = tmp_path / "user-test-cmd.json"
    user.write_text(json.dumps({"go": {"test": "go test ./...", "run_min": {"fast": 3, "full": 9}}}), encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(user))
    out = predict_live.project_tests(root, {})
    assert (out["fast_min"], out["full_min"], out["fast_source"]) == (3.0, 9.0, "user test-cmd.json")
    for i, bad in enumerate(("6", -1, 0, True, {"fast": "x"}, [6])):
        out = predict_live.project_tests(project(tmp_path, f"p{i}", config={"test": "make test", "run_min": bad, "slots": 0}), {})
        assert (out["fast_min"], out["full_min"], out["slots"]) == (None, None, None), bad


def test_measured_ledger_lines(tmp_path):
    root = project(tmp_path, config={"test": "make test", "run_min": {"fast": 6}}, ledger=[full(600.0), full(540.0), full(720.0, recorded=True)])
    out = predict_live.project_tests(root, {"history_min_runs": 3})
    assert (out["full_min"], out["full_source"], out["full_runs"]) == (10.0, "history", 3)
    assert (out["fast_min"], out["fast_source"]) == (6.0, "test-cmd.json")
    assert predict_live.project_tests(project(tmp_path, "m", ledger=[fast(30.0)] * 3), {"history_min_runs": 3}) == {
        "fast_min": 0.5, "full_min": None, "fast_source": "history", "full_source": None, "fast_runs": 3, "full_runs": 0, "slots": None}
    out = predict_live.project_tests(project(tmp_path, "few", ledger=[fast(30.0)] * 2), {"history_min_runs": 3})
    assert (out["fast_min"], out["fast_source"], out["fast_runs"]) == (None, None, 0)
    root = project(tmp_path, "zero", ledger=[fast(30.0)] * 3 + [fast(1.0, passed=0)])  # runs that ran nothing do not count
    assert predict_live.project_tests(root, {"history_min_runs": 3})["fast_min"] == 0.5
    root = project(tmp_path, "new", ledger=[fast(600.0)] * 3 + [fast(6.0)] * 3)  # only the newest lines count
    assert predict_live.project_tests(root, {"history_min_runs": 3, "history_keep": 3})["fast_min"] == 0.1
    root = project(tmp_path, "arch")
    old = root / ".superlite" / "runs" / "20261101-120000"
    old.mkdir(parents=True)
    (old / "progress.md").write_text("\n".join([full(300.0)] * 3) + "\n", encoding="utf-8")
    assert predict_live.project_tests(root, {"history_min_runs": 3})["full_min"] == 5.0


def test_other_worktrees_ledgers_count(tmp_path):
    main = tmp_path / "main"
    main.mkdir()

    def git(*a):
        subprocess.run(["git", "-C", str(main), *a], check=True, capture_output=True)
    git("init", "-q")
    git("-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "init")
    git("worktree", "add", "-q", str(tmp_path / "wt"), "-b", "side")
    (main / ".superlite").mkdir()
    (main / ".superlite" / "progress.md").write_text("\n".join([fast(12.0)] * 3) + "\n", encoding="utf-8")
    (tmp_path / "wt" / ".superlite").mkdir()
    assert predict_live.project_tests(tmp_path / "wt", {"history_min_runs": 3})["fast_min"] == 0.2


def test_contention_counts_live_runs(tmp_path):
    root = project(tmp_path)
    assert predict_live.contention(root, CFG) == {"others": 0, "full_lock": False, "slots": 2, "factor": 1.0, "full_factor": 1.0}
    for i in range(3):
        bind(f"s{i}", live_run(tmp_path, f"other{i}"), os.getpid())
    assert predict_live.contention(root, CFG) == {"others": 3, "full_lock": False, "slots": 2, "factor": 2.0, "full_factor": 2.5}
    assert predict_live.contention(root, CFG, slots=4)["factor"] == 1.0 and predict_live.contention(root, CFG, slots=1)["factor"] == 4.0
    assert predict_live.contention(root, {}, slots=None)["slots"] == 2


def test_dead_idle_markerless_and_own_runs_do_not_count(tmp_path):
    root = project(tmp_path)
    bind("dead", live_run(tmp_path, "a"), DEAD)
    bind("idle", live_run(tmp_path, "b", age_s=3 * 3600), os.getpid())
    nomark = tmp_path / "c" / ".superlite"
    nomark.mkdir(parents=True)
    bind("nomark", nomark, os.getpid())
    (root / ".superlite" / "stable.json").write_text("{}", encoding="utf-8")
    bind("mine", root / ".superlite", os.getpid())
    tr = root / ".superlite" / "trees" / "T1" / ".superlite"
    tr.mkdir(parents=True)
    (tr / "pool.json").write_text("{}", encoding="utf-8")
    bind("tree", tr, os.getpid())
    bind("gone", tmp_path / "gone" / ".superlite", os.getpid())
    (state.home() / "sessions" / "nopid").write_text(f"{live_run(tmp_path, 'd')}\n", encoding="utf-8")
    (state.home() / "sessions" / "x.d").mkdir()
    assert predict_live.contention(root, CFG)["others"] == 0


def test_one_run_counts_once_and_a_fresh_ledger_keeps_it_active(tmp_path):
    root, sd = project(tmp_path), live_run(tmp_path, "lead")
    bind("lead", sd, os.getpid())
    bind("worker", sd, os.getpid())
    assert predict_live.contention(root, CFG)["others"] == 1
    root, sd = project(tmp_path / "b"), live_run(tmp_path / "b", "lead", age_s=5 * 3600)
    (sd / "progress.md").write_text("- dispatch T1\n", encoding="utf-8")
    assert predict_live.contention(root, CFG)["others"] == 1


@pytest.mark.parametrize("toolchain,pid,where,expect", [
    ("python", "me", "elsewhere", True), ("xcode", "me", "elsewhere", True), ("python", DEAD, "elsewhere", False), ("python", "me", "root", False)])
def test_full_suite_lock_holder(tmp_path, toolchain, pid, where, expect):
    root = project(tmp_path)
    lock = run_tests.full_lock_path(toolchain)
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(json.dumps({"pid": os.getpid() if pid == "me" else pid, "root": str(root if where == "root" else tmp_path / "elsewhere"),
                                "task": None, "started": time.time()}))
    c = predict_live.contention(root, CFG)
    assert c["full_lock"] is expect
    if expect and toolchain == "python":
        assert c == {"others": 0, "full_lock": True, "slots": 2, "factor": 1.0, "full_factor": 1.5}


def test_is_alive():
    assert predict_live.is_alive(os.getpid())
    assert not predict_live.is_alive(DEAD) and not predict_live.is_alive(0) and not predict_live.is_alive(True)


def lockwait(folder, data, name="test-summary-r1.lockwait"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def other_run(tmp_path):
    sd = tmp_path / "other" / ".superlite"
    sd.mkdir(parents=True)
    bind("s1", sd, os.getpid())
    return sd


def test_contention_counts_admission_wait(tmp_path):
    root = project(tmp_path)
    lockwait(other_run(tmp_path), {"admission": "gate", "pid": os.getpid(), "since": 1.0})
    assert predict_live.admission_waiting(root) is True
    c = predict_live.contention(root, CFG)
    assert c["full_lock"] is True and c["full_factor"] == 1.5


@pytest.mark.parametrize("case", ["dead", "own", "lock_note"])
def test_admission_wait_not_counted(tmp_path, case):
    root = project(tmp_path)
    if case == "own":
        bind("s1", root / ".superlite", os.getpid())
        lockwait(root / ".superlite", {"admission": "gate", "pid": os.getpid(), "since": 1.0})
    else:
        data = {"admission": "gate", "pid": DEAD, "since": 1.0} if case == "dead" else {"lock": "x", "pid": os.getpid(), "since": 1.0}
        lockwait(other_run(tmp_path), data)
    assert predict_live.admission_waiting(root) is False


def test_broken_admission_note_is_skipped(tmp_path):
    root = project(tmp_path)
    sd = other_run(tmp_path)
    lockwait(sd, "{not json", "test-summary-a.lockwait")
    lockwait(sd, {"admission": "gate", "pid": os.getpid()}, "test-summary-b.lockwait")
    assert predict_live.admission_waiting(root) is True


# ---- #787: the forecast counts a task's existing test cases and the review rounds of a security-flagged package ----
FOCUS = "## Review Focus\n\n- auth: protocol, state; security review required\n\n"


def live_coef(tmp_path, case_s=0.5):
    return predict.apply_live(shipped(), {"tests": {"fast_min": 1.0, "case_s": case_s, "case_source": "prior"}, "contention": {"factor": 1.0},
                                          "root": str(tmp_path)})


def block(tid="T1", owns="src/big.py, tests/test_big.py", tests="fast"):
    return "\n".join([f"### {tid} task · Complexity 2 · Est. context 30k", f"**Owns:** {owns}", "**Components:** 1",
                      "**LOC owned:** 100", f"**Tests:** {tests}", "**Model:** sonnet", ""]) + "\n"


def plan_of(*parts, tmp_path):
    p = tmp_path / "plan.md"
    p.write_text("# P\n\n**Goal:** test.\n\n" + "\n".join(parts), encoding="utf-8")
    return plan_tools.Plan.load(str(p))


def write_cases(tmp_path, n, rel="tests/test_big.py", names=None):
    f = tmp_path / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("".join(f"def {nm}():\n    pass\n\n" for nm in names or [f"test_{i}" for i in range(n)]), encoding="utf-8")


def predict_one(tmp_path, coef, tests="fast", owns="src/big.py, tests/test_big.py", plan=None):
    pl_ = plan or plan_of(block(owns=owns, tests=tests), tmp_path=tmp_path)
    return predict.predict_task(pl_.tasks[0], predict.load_models(), coef, plan=pl_)


@pytest.mark.parametrize("name,text,n", [
    ("a.py", "def test_a():\n    pass\n    async def test_b(self):\n        pass\ndef helper():\n    pass\n", 2),
    ("a.swift", "func testA() {\n}\n@Test func b() {\n}\n", 2),
    ("a.ts", 'it("a", () => {})\ntest.each([1])("b", () => {})\ndescribe("c", () => {})\n', 2),
    ("a.go", "func TestA(t *testing.T) {\n}\n", 1), ("a.rs", "#[test]\nfn a() {}\n#[test]\nfn b() {}\n", 2),
    ("a.md", "def test_a():\n", 0), ("missing.py", None, 0)])
def test_count_cases_per_language(tmp_path, name, text, n):
    p = tmp_path / name
    if text is not None:
        p.write_text(text, encoding="utf-8")
    assert predict.count_cases(p) == n


def test_suite_term_counts_existing_owned_cases(tmp_path):
    got = predict_one(tmp_path, live_coef(tmp_path))
    assert "suite" not in got and "extra_min" not in got and got["est_time_min"] == pytest.approx(3.204, abs=0.001)
    write_cases(tmp_path, 60)
    got = predict_one(tmp_path, live_coef(tmp_path))
    assert "suite" not in got and "extra_min" not in got and got["est_time_min"] == pytest.approx(3.204, abs=0.001)
    write_cases(tmp_path, 240)
    got = predict_one(tmp_path, live_coef(tmp_path))
    assert got["suite"] == {"files": ["tests/test_big.py"], "cases": 240, "case_s": 0.5, "run_min": 2.0, "extra_min": 3.0}
    assert got["extra_min"] == 3.0 and got["est_time_min"] == pytest.approx(6.204, abs=0.001) and got["test_min"] == pytest.approx(4.5)
    got = predict_one(tmp_path, shipped())
    assert "suite" not in got and got["est_time_min"] == pytest.approx(1.704, abs=0.001)
    for tests in ("fast cmd=python -m pytest tests/", "fast cmd=python manage.py test"):  # falls back to the owned tests
        (tmp_path / "manage.py").write_text("def main():\n    pass\n", encoding="utf-8")
        got = predict_one(tmp_path, live_coef(tmp_path), tests=tests)
        assert got["suite"]["files"] == ["tests/test_big.py"] and got["suite"]["cases"] == 240, tests


@pytest.mark.parametrize("tests,cases", [
    ('fast cmd=python -m pytest tests/test_big.py -k "alpha or beta"', 3),
    ("fast cmd=python -m pytest tests/test_big.py::test_gamma tests/test_big.py::test_beta", 2),
    ('fast cmd=python -m pytest "tests/test_big.py', None),
    ('fast cmd=python -m pytest tests/test_big.py -k "not alpha"', 4)])
def test_suite_term_reads_cmd_tokens(tmp_path, tests, cases):
    write_cases(tmp_path, 0, names=["test_alpha_1", "test_alpha_2", "test_beta", "test_gamma"])
    got = predict_one(tmp_path, live_coef(tmp_path, case_s=60), tests=tests, owns="src/big.py")
    assert (got["suite"]["cases"] if cases else "suite" not in got) == (cases or True)


def flagged_plan(tmp_path, owns="src/auth/login.py", head=""):
    return plan_of(FOCUS, head, block(owns=owns), tmp_path=tmp_path)


def test_review_rounds_for_flagged_package(tmp_path):
    models, coef = predict.load_models(), shipped()
    pl_ = flagged_plan(tmp_path)
    plain = predict.predict_task(pl_.tasks[0], models, coef)
    got = predict.predict_task(pl_.tasks[0], models, coef, plan=pl_)
    assert plain["est_time_min"] == pytest.approx(1.704, abs=0.001) and not {"extra_min", "review", "suite"} & set(plain)
    feats, _ = predict.task_features(pl_.tasks[0], coef)
    u = round(2 * predict.cost_from(feats, got["est_context"], "opus", models, coef)["usd"]["total"], 6)
    assert got["est_time_min"] == pytest.approx(6.704, abs=0.001) and got["extra_min"] == 5.0
    assert got["review"] == {"why": ["Review Focus auth: security"], "rounds": 2.0, "model": "opus", "min": 5.0, "usd": u}
    assert got["cost"]["review"] == u and got["cost"]["total"] == round(plain["cost"]["total"] + u, 6)
    other = flagged_plan(tmp_path, owns="src/billing/pay.py")
    assert "review" not in predict.predict_task(other.tasks[0], models, coef, plan=other)
    sect = flagged_plan(tmp_path, owns="lib/x.py", head="## Package: auth (login)\n")
    assert predict.predict_task(sect.tasks[0], models, coef, plan=sect)["review"]["why"] == ["Review Focus auth: security"]
    assert "review" not in predict.predict_task(pl_.tasks[0], models, dict(coef, review={"rounds": 0}), plan=pl_)
    pl_ = flagged_plan(tmp_path)  # a bad review config drops the term
    got = predict.predict_task(pl_.tasks[0], models, dict(coef, review={"cost_factor": "x", "round_min": "y"}), plan=pl_)
    assert "review" not in got and "extra_min" not in got and got["est_time_min"] == pytest.approx(1.704, abs=0.001)


def test_predict_plan_totals_include_review(tmp_path):
    models, coef = predict.load_models(), shipped()
    out = predict.predict_plan(plan_of(FOCUS, block("T1", owns="src/auth/login.py"), block("T2", owns="src/plain.py"), tmp_path=tmp_path), models, coef)
    t1, t2 = out["tasks"]["T1"], out["tasks"]["T2"]
    assert out["totals"]["cost_usd"]["total"] == round(t1["cost"]["total"] + t2["cost"]["total"] + out["final_review"]["usd"], 6)
    assert out["totals"]["cost_usd"]["review"] == t1["review"]["usd"]
    assert "review" not in predict.predict_plan(plan_of(block("T2", owns="src/plain.py"), tmp_path=tmp_path), models, coef)["totals"]["cost_usd"]


# ---- #1514: /superlite:refactor loads brainstorming first and pins the behaviour; an eval case guards the routing ----
def test_refactor_command_and_eval_case():
    refactor = (REPO / "commands" / "refactor.md").read_text(encoding="utf-8")
    steps = [ln for ln in refactor.splitlines() if ln.startswith("- ")]
    assert len(steps) == 4 and steps[0].startswith("- First, before you read code or ask anything, load `superlite:brainstorming`")
    assert "orchestrator choice" in steps[0] and refactor.index("superlite:brainstorming") < refactor.index("Read before designing")
    assert "Ask the orchestrator choice" not in refactor
    for s in ("**Pin:** a, b", "PIN:", "Ruling: pin <file> - <why>", "Subtract first", "no compatibility layer"):
        assert s in refactor, s
    start = (REPO / "commands" / "start.md").read_text(encoding="utf-8")
    assert "regular|mvp|feature|refactor|debug" in start and "- Refactor: same as `/superlite:refactor`." in start
    case = REPO / "evals" / "refactor-routing"
    assert sorted(p.name for p in (case / "graders").glob("*.md")) == ["skill-fired.md"]
    g = (case / "graders" / "skill-fired.md").read_text(encoding="utf-8")
    for s in ("type: tool_used", "tool: Skill", "brainstorming", "arm: with-only"):
        assert s in g, s
    prompt = (case / "prompt.md").read_text(encoding="utf-8")
    assert prompt.startswith("/superlite:refactor ") and "orchestrator" not in prompt.lower()


# ---- resume releases a task dispatched before the stop that left no checkpoint and no changed file (#1697) ----
RELEASE = re.compile(r"^- resume: released T2 \(dispatched, no checkpoint, no changes\) at \d\d:\d\d:\d\d$")
T2_OWNS = "**Owns:** src/pkg/t2.py, tests/test_t2.py\n"


def rr_setup(tmp_path):
    """A checkout with plan T1, T2; T1 dispatched and checkpointed, T2 dispatched only; both recorded as sent."""
    root = tmp_path / "r"
    root.mkdir(parents=True)
    rgit(root, "init", "-q")
    rgit(root, "config", "user.email", "t@example.com")
    rgit(root, "config", "user.name", "t")
    p = make_plan(root, [{"id": "T1", "time": 2}, {"id": "T2", "time": 2}], header="**Worktree:** none")
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "t2.py").write_text("x\n", encoding="utf-8")
    rgit(root, "add", "-A")
    rgit(root, "commit", "-qm", "base")
    sha = rgit(root, "rev-parse", "HEAD")
    sd = root / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"# Progress ledger\n\n- unblocked: dispatched T1 T2\n- commit T1 {sha[:10]}\n", encoding="utf-8")
    rr_lint(p)
    plan_tools.record_sent(sd, str(p), ["T1", "T2"])
    return root, p, sd


def resume_cli(p):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env["SUPERLITE_SESSION_ID"] = "new"
    return subprocess.run([sys.executable, str(ENTRY), ORCH, "resume", "--plan", str(p)], capture_output=True, text=True, env=env)


def plan_note(p, tid, text="a note"):
    line = f"**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py\n"
    p.write_text(p.read_text(encoding="utf-8").replace(line, f"{line}**Notes:** {text}\n"), encoding="utf-8")


def plan_add(p, extra):
    p.write_text(p.read_text(encoding="utf-8").replace(T2_OWNS, f"{T2_OWNS}{extra}\n"), encoding="utf-8")


def rr_lint(p):
    return pt("lint", "--stable", "--plan", p, cwd=p.parent)


def sent(sd):
    return json.loads((sd / "sent.json").read_text(encoding="utf-8"))


def rr_snap(sd):
    return (sd / "progress.md").read_text(encoding="utf-8"), (sd / "sent.json").read_text(encoding="utf-8")


def assert_kept(sd, p):
    before = rr_snap(sd)
    cp = resume_cli(p)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "resume: released" not in cp.stdout, cp.stdout
    assert rr_snap(sd) == before


def test_park_resume_edit_no_frozen(tmp_path):
    _root, p, sd = rr_setup(tmp_path)
    cp = resume_cli(p)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert any(ln.startswith("resume: released T2:") for ln in cp.stdout.splitlines()), cp.stdout
    assert RELEASE.match((sd / "progress.md").read_text(encoding="utf-8").rstrip("\n").splitlines()[-1])
    assert set(sent(sd)) == {"T1"}
    plan_note(p, "T2")
    assert "FROZEN:" not in rr_lint(p).out
    plan_note(p, "T2", "second")
    assert "FROZEN:" not in rr_lint(p).out
    plan_note(p, "T1")  # the checkpointed task stays frozen
    assert "FROZEN: T1 block changed after dispatch" in rr_lint(p).out


def test_redispatch_freezes_again(tmp_path):
    _root, p, sd = rr_setup(tmp_path)
    resume_cli(p)
    with open(sd / "progress.md", "a", encoding="utf-8") as f:
        f.write("- unblocked: dispatched T2\n")
    plan_tools.record_sent(sd, str(p), ["T2"])
    plan_note(p, "T2")
    assert "FROZEN: T2" in rr_lint(p).out


def test_changed_task_not_released(tmp_path):
    root, p, sd = rr_setup(tmp_path)
    (root / "src" / "pkg" / "t2.py").write_text("changed\n", encoding="utf-8")
    assert "resume: released" not in resume_cli(p).stdout
    assert "T2" in sent(sd)
    plan_note(p, "T2")
    assert "FROZEN: T2" in rr_lint(p).out


def test_never_dispatched_task_not_released(tmp_path):
    root, p, sd = rr_setup(tmp_path)
    sha = rgit(root, "rev-parse", "HEAD")
    (sd / "progress.md").write_text(f"- unblocked: dispatched T1\n- commit T1 {sha[:10]}\n", encoding="utf-8")
    before = (sd / "progress.md").read_text(encoding="utf-8")
    assert "resume: released" not in resume_cli(p).stdout
    assert (sd / "progress.md").read_text(encoding="utf-8") == before


@pytest.mark.parametrize("files", [
    {"pool.json": {"agents": [{"name": "a", "current": "T2"}]}},
    {"pool.json": {"agents": []}, "fleet.json": {"workers": {"W9": {"state": "busy", "task": "T2"}}}}])
def test_held_task_not_released(tmp_path, files):
    _root, p, sd = rr_setup(tmp_path)
    for name, data in files.items():
        (sd / name).write_text(json.dumps(data), encoding="utf-8")
    before = rr_snap(sd)
    assert orchestrator.release_stale(sd, ["T2"], p) == [] and rr_snap(sd) == before


def test_live_owner_releases_nothing(tmp_path, monkeypatch, capsys):
    _root, p, sd = rr_setup(tmp_path)
    monkeypatch.setattr(state, "live_owner", lambda _sd: "other")
    assert orchestrator.resume(sd, str(p)) == 0
    assert "resume: released" not in capsys.readouterr().out and "T2" in sent(sd)


def test_dispatched_tasks_reads_ledger_in_order(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    led = sd / "progress.md"
    led.write_text("- unblocked: dispatched T1 T2\n- resume: released T2 (dispatched, no checkpoint, no changes) at 10:00:00\n", encoding="utf-8")
    assert plan_tools.dispatched_tasks(sd) == {"T1"}
    with open(led, "a", encoding="utf-8") as f:
        f.write("- unblocked: dispatched T2\n")
    assert plan_tools.dispatched_tasks(sd) == {"T1", "T2"}
    with open(led, "a", encoding="utf-8") as f:
        f.write("- commit T3 abc1234\n- resume: released T3 (dispatched, no checkpoint, no changes) at 10:00:01\n")
    assert "T3" in plan_tools.dispatched_tasks(sd)


def test_drop_sent(tmp_path, monkeypatch):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    assert plan_tools.drop_sent(sd, ["T2"]) is True and not (sd / "sent.json").exists()
    (sd / "sent.json").write_text(json.dumps({"T1": {"block": "a"}, "T2": {"block": "b"}}), encoding="utf-8")
    assert plan_tools.drop_sent(sd, ["T2", "T9"]) is True and sent(sd) == {"T1": {"block": "a"}}
    (sd / "sent.json").write_text(json.dumps({"T1": {"block": "a"}, "T2": {"block": "b"}}), encoding="utf-8")
    before = (sd / "sent.json").read_bytes()

    def boom(*_a, **_k):
        raise OSError("no")
    monkeypatch.setattr(os, "replace", boom)
    assert plan_tools.drop_sent(sd, ["T2"]) is False and (sd / "sent.json").read_bytes() == before


@pytest.mark.parametrize("raw", [b'{"T1": ', b'["T1", "T2"]\n'])
def test_drop_sent_leaves_bad_records_untouched(tmp_path, raw):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "sent.json").write_bytes(raw)
    assert plan_tools.drop_sent(sd, ["T2"]) is False and (sd / "sent.json").read_bytes() == raw


def test_resume_lines_unchanged(tmp_path):
    _root, p, sd = rr_setup(tmp_path)
    assert orchestrator.resume_lines(sd, p) == orchestrator.resume_report(sd, p)[0]


def test_failed_prune_releases_nothing(tmp_path):
    _root, p, sd = rr_setup(tmp_path)
    (sd / "pool.json").write_text("{", encoding="utf-8")
    before = rr_snap(sd)
    cp = resume_cli(p)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "pool: not pruned:" in cp.stdout and "released" not in cp.stdout and rr_snap(sd) == before


def test_other_plan_releases_nothing(tmp_path):
    root, p, sd = rr_setup(tmp_path)
    second = make_plan(root, [{"id": "T1", "time": 2}, {"id": "T2", "time": 2, "owns": "src/other/x.py"}], header="**Worktree:** none", name="second.md")
    before = rr_snap(sd)
    cp = resume_cli(second)
    assert cp.returncode == 0 and "resume: released" not in cp.stdout, cp.stdout + cp.stderr
    stable_plan = json.loads((sd / "stable.json").read_text(encoding="utf-8")).get("plan")
    assert [ln for ln in cp.stdout.splitlines() if ln.startswith("resume: nothing released:")] == [
        f"resume: nothing released: {second} is not the run's plan {stable_plan}"], cp.stdout
    assert rr_snap(sd) == before and "T2" in sent(sd)


@pytest.mark.parametrize("extra", ["repo", "also"])
def test_external_or_also_touches_task_not_released(tmp_path, extra):
    root, p, sd = rr_setup(tmp_path)
    if extra == "repo":
        plan_add(p, f"**Repo:** {tmp_path / 'shared'}")
    else:
        plan_add(p, "**Also-touches:** src/pkg/t1.py")
        (root / "src" / "pkg" / "t1.py").write_text("edited\n", encoding="utf-8")
    cp = resume_cli(p)
    assert cp.returncode == 0 and "resume: released" not in cp.stdout, cp.stdout + cp.stderr


def test_drop_failure_writes_no_release_line(tmp_path, monkeypatch, capsys):
    _root, p, sd = rr_setup(tmp_path)
    # another test file may re-register sys.modules["plan_tools"]; the lazy import then returns that copy
    spec = importlib.util.spec_from_file_location("plan_tools", REPO / "src" / "superlite" / "workflow" / "plan_tools.py")
    assert spec and spec.loader
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    monkeypatch.setitem(sys.modules, "superlite.workflow.plan_tools", fresh)
    from superlite.orchestrator import plan_ops
    for mod in {id(m): m for m in (plan_tools, plan_ops, fresh)}.values():
        monkeypatch.setattr(mod, "drop_sent", lambda *_a, **_k: False)
    before = rr_snap(sd)
    assert orchestrator.release_stale(sd, ["T2"], p) == [] and rr_snap(sd) == before
    assert orchestrator.resume(sd, str(p)) == 0
    assert "resume: not released T2: its sent record could not be dropped" in capsys.readouterr().out and rr_snap(sd) == before


def test_dead_worker_task_released_and_offered(tmp_path):
    _root, p, sd = rr_setup(tmp_path)
    (sd / "pool.json").write_text(json.dumps({"agents": [{"name": "a", "session": "gone", "current": "T2"}]}), encoding="utf-8")
    cp = resume_cli(p)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert any(ln.startswith("resume: released T2:") for ln in cp.stdout.splitlines()), cp.stdout
    out = rr_lint(p).out
    assert any(ln.startswith("DISPATCH NOW:") and "T2" in ln for ln in out.splitlines()), out
    plan_note(p, "T2")
    assert "FROZEN:" not in rr_lint(p).out


def test_unreadable_fleet_releases_nothing(tmp_path, capsys):
    _root, p, sd = rr_setup(tmp_path)
    (sd / "fleet.json").write_text("{", encoding="utf-8")
    before = rr_snap(sd)
    assert orchestrator.release_stale(sd, ["T2"], p) == []
    assert "resume: nothing released: fleet.json unreadable" in capsys.readouterr().out.splitlines() and rr_snap(sd) == before


@pytest.mark.parametrize("name", ["a.py", "new.py"])
def test_dirty_file_under_owned_directory_not_released(tmp_path, name):
    root, p, sd = rr_setup(tmp_path)
    p.write_text(p.read_text(encoding="utf-8").replace("**Owns:** src/pkg/t2.py,", "**Owns:** src/pkg/d/,"), encoding="utf-8")
    (root / "src" / "pkg" / "d").mkdir()
    (root / "src" / "pkg" / "d" / "a.py").write_text("a\n", encoding="utf-8")
    rgit(root, "add", "-A")
    rgit(root, "commit", "-qm", "dir")
    (root / "src" / "pkg" / "d" / name).write_text("dirty\n", encoding="utf-8")
    assert_kept(sd, p)


@pytest.mark.skipif(os.name == "nt", reason="no executable bit")
def test_mode_only_change_not_released(tmp_path):
    root, p, sd = rr_setup(tmp_path)
    rgit(root, "config", "core.filemode", "true")
    (root / "src" / "pkg" / "t2.py").chmod(0o755)
    assert_kept(sd, p)


@pytest.mark.parametrize("entry", ["src/pkg/t1.py", "src/pkg/"])
def test_also_touches_differs_from_chain_head_not_released(tmp_path, entry):
    root, p, sd = rr_setup(tmp_path)
    plan_add(p, f"**Also-touches:** {entry}")
    t1 = root / "src" / "pkg" / "t1.py"
    t1.write_text("base\n", encoding="utf-8")
    rgit(root, "add", "-A")
    rgit(root, "commit", "-qm", "t1")
    t1.write_text("chain\n", encoding="utf-8")
    rgit(root, "commit", "-qam", "chain head")
    head = rgit(root, "rev-parse", "HEAD")
    rgit(root, "revert", "--no-edit", "HEAD")
    chain = {"plan": autocommit.plan_key(str(p)), "entries": [{"task": "T1", "sha": head, "files": ["src/pkg/t1.py"]}]}
    (sd / "checkpoints.json").write_text(json.dumps(chain), encoding="utf-8")
    assert_kept(sd, p)


def test_ledger_write_failure_restores_sent(tmp_path, monkeypatch, capsys):
    _root, p, sd = rr_setup(tmp_path)
    before = (sd / "progress.md").read_bytes(), (sd / "sent.json").read_bytes()

    def no_ledger(file, mode="r", *args, **kwargs):
        if str(file).endswith("progress.md") and "a" in mode:
            raise PermissionError("read-only ledger")
        return open(file, mode, *args, **kwargs)
    monkeypatch.setattr(orchestrator, "open", no_ledger, raising=False)
    assert orchestrator.release_stale(sd, ["T2"], p) == []
    assert "resume: not released T2: the ledger could not be written" in capsys.readouterr().out.splitlines()
    assert ((sd / "progress.md").read_bytes(), (sd / "sent.json").read_bytes()) == before


# ---- deterministic tier routing (D36): tier table, strict pool matching, mechanical lane, mini prime, dispatch lines ----
ROUTING_CFG = SCRIPTS.parent / "config" / "routing.json"


def haiku_lines(d):
    return {t: v for t, v in d.items() if "tier=haiku" in v or v.startswith(("agent=h", "agent=t0"))}


def routing_cfg_file(tmp_path, edit):
    cfg = json.loads(ROUTING_CFG.read_text(encoding="utf-8"))
    edit(cfg)
    f = tmp_path / "routing.json"
    f.write_text(json.dumps(cfg), encoding="utf-8")
    return f


def test_tier_table_defaults_and_critical_path(tmp_path):
    assert tiers(mixed(tmp_path)) == {"T1": "sonnet", "T2": "sonnet", "T3": "haiku", "T4": "sonnet"}
    alone = routing_plan(tmp_path, [task("T1", True, 1.5)], [], name="alone.md")  # the only task: it is the critical path
    beside = routing_plan(tmp_path, [task("T1", True, 1.5), task("T9", False, 6)], [], name="beside.md")  # T9 is longer: T1 has slack
    assert tiers(alone)["T1"] == "sonnet" and tiers(beside)["T1"] == "haiku"
    assert "haiku_on_critical_path" not in json.loads(ROUTING_CFG.read_text(encoding="utf-8"))

    def ask_haiku(cfg):
        cfg["haiku_on_critical_path"] = True  # ignored
        cfg["rules"].insert(0, {"tier": "haiku", "when": {"mechanical": True}})  # even a rule that asks for it
    assert tiers(alone, "--config", routing_cfg_file(tmp_path, ask_haiku))["T1"] == "sonnet"
    d, _ = run_dispatch(tmp_path, alone, [{"id": "t0", "tier": "haiku", "tasks": ["T0"]}])  # never to an idle haiku agent
    assert d["T1"].startswith("fresh tier=sonnet") and "t0" not in d["T1"]


def test_rules_are_data_a_new_rule_changes_the_tier(tmp_path):
    f = routing_cfg_file(tmp_path, lambda cfg: cfg["rules"].insert(
        0, {"tier": "haiku", "when": {"kind": "design", "loc_lte": 400, "critical_path": False, "focus_none": ["deep"]}}))
    got = tiers(mixed(tmp_path), "--config", f)
    assert got["T4"] == "haiku" and got["T1"] == "sonnet"  # T4: design, 300 LOC, off the critical path; T1 on it


def test_tiers_are_deterministic_and_in_stable_json(tmp_path):
    p = mixed(tmp_path)
    a, b = tiers(p), tiers(p)
    assert a == b
    cp = pt("lint", "--stable", "--plan", p, cwd=tmp_path)
    data = json.loads((tmp_path / ".superlite" / "stable.json").read_text(encoding="utf-8"))
    assert {t: v for t, v in a.items() if t in data["stable"]} == data["tiers"]
    assert "TIERS: " in cp.out and "T3=haiku" in cp.out


def test_dispatch_lines_carry_tier_and_fresh_agent_type(tmp_path):
    d, _ = run_dispatch(tmp_path, mixed(tmp_path), [])
    assert d["T1"] == "fresh tier=sonnet agent=superlite:implementer" and d["T3"] == "fresh tier=haiku agent=superlite:implementer-haiku"


def test_no_cross_tier_assignment(tmp_path):
    p = mixed(tmp_path)
    # the haiku agent built T1's files (best score for T4/T1 by any file rule); the sonnet agent knows nothing
    h = {"id": "h1", "tier": "haiku", "tasks": ["T1"], "files": ["src/pkg/t4.py", "src/pkg/t1.py"]}
    s = {"id": "s1", "tier": "sonnet", "tasks": [], "files": ["src/pkg/t3.py"]}
    for agents in ([h, s], [{"id": "h1", "tier": "haiku", "tasks": []}, {"id": "s1", "tier": "sonnet", "tasks": []}]):
        d, _ = run_dispatch(tmp_path, p, agents)
        for t in ("T1", "T4"):  # design tasks: h1 is never a candidate, whatever its file score
            assert "h1" not in d[t], d[t]
        assert "tier=sonnet" in d["T1"] or d["T1"].startswith("agent=s1")
        assert d["T3"] == "agent=h1 tier=haiku"  # mechanical: haiku agent, not s1 even with its file signal
    p = routing_plan(tmp_path, [task("T1", False, 3), task("T2", False, 3)], [], name="poll.md")
    agents = [{"id": "s1", "tier": "sonnet", "tasks": []}, {"id": "s2", "tier": "sonnet", "tasks": []}, {"id": "h1", "tier": "haiku", "tasks": []}]
    d, _ = run_dispatch(tmp_path, p, agents)
    ties = [v for v in d.values() if v.startswith("agent=")]
    assert ties and all("h1" not in v for v in ties)  # a tie resolves only among the same tier (#1949: no poll)
    assert not [v for v in d.values() if v.startswith("poll")]


@pytest.mark.parametrize("agents,expect", [
    ([{"id": "t0", "tier": "haiku", "tasks": ["T0"]}], "agent=t0 tier=haiku"),
    ([{"id": "t0", "tier": "haiku", "tasks": ["T0"], "context_k": 20}], "agent=t0 tier=haiku"),  # t0 idle after DONE
    ([{"id": "t0", "tier": "haiku", "tasks": ["T0"], "busy": True, "current": "T0"}], "fresh tier=haiku agent=superlite:implementer-haiku"),
    ([], "fresh tier=haiku agent=superlite:implementer-haiku"),
    ([{"id": "old", "tasks": []}], "fresh tier=haiku agent=superlite:implementer-haiku"),  # an untiered agent is sonnet
])
def test_haiku_agent_reuse(tmp_path, agents, expect):
    d, _ = run_dispatch(tmp_path, mech_plan(tmp_path, 1), agents)
    assert d["T1"] == expect


def test_limits_retire_a_haiku_agent(tmp_path):
    worn = {"id": "w", "tier": "haiku", "tasks": list("abcdefghijklmnopqrst")}  # max_tasks 20
    big = {"id": "b", "tier": "haiku", "tasks": ["a"], "context_k": 59}  # + task context over max_context_k 60
    d, err = run_dispatch(tmp_path, mech_plan(tmp_path, 1), [worn, big])
    assert d["T1"].startswith("fresh tier=haiku") and "evict=w 20 tasks done" in err and "evict=b context over 60k" in err


def test_choice_among_idle_haiku_agents_is_deterministic(tmp_path):
    a = {"id": "a", "tier": "haiku", "tasks": ["x", "y"], "context_k": 10}
    b = {"id": "b", "tier": "haiku", "tasks": ["x"], "context_k": 10}  # same context, fewer tasks
    c = {"id": "c", "tier": "haiku", "tasks": ["x"], "context_k": 30}
    for agents in ([a, b, c], [c, b, a], [b, c, a]):
        assert run_dispatch(tmp_path, mech_plan(tmp_path, 1), agents)[0]["T1"] == "agent=b tier=haiku"
    lowest = {"id": "l", "tier": "haiku", "tasks": ["x", "y", "z"], "context_k": 5}
    assert run_dispatch(tmp_path, mech_plan(tmp_path, 1), [a, b, lowest])[0]["T1"] == "agent=l tier=haiku"  # lowest context first


def test_three_ready_one_idle_agent_takes_one_and_two_start_fresh(tmp_path):
    d, _ = run_dispatch(tmp_path, mech_plan(tmp_path, 3), [{"id": "t0", "tier": "haiku", "tasks": ["T0"]}], "--batch", "1")
    assert sorted(v.split(" tier")[0] for v in haiku_lines(d).values()) == ["agent=t0", "fresh", "fresh"]


def test_mini_prime_is_small_and_hash_stable(tmp_path):
    p = mixed(tmp_path)
    spec = tmp_path / "SPEC.md"
    spec.write_text("# Spec\n## 1. a\n" + "word " * 4000 + "\n", encoding="utf-8")
    out_h = tmp_path / "h.md"
    runs = [run(BUILD_PRIME, "--plan", p, "--tier", "haiku", "--out", out_h, cwd=tmp_path).out.split() for _ in range(2)]
    assert runs[0] == runs[1] and runs[0][0] == hashlib.sha256(out_h.read_bytes()).hexdigest()
    full_ = run(BUILD_PRIME, "--plan", p, "--spec", spec, "--sections", "1", "--prime", "full", "--out", tmp_path / "f.md", cwd=tmp_path).out.split()
    assert int(runs[0][1]) < int(full_[1]) / 2
    text = out_h.read_text(encoding="utf-8")
    assert text.startswith("# superlite prime (mini)") and "## Stub spec" in text and "stdlib only" in text
    touched = text.split("## Interfaces your tasks touch")[1]
    assert "T3" in touched and "T4" not in touched


@pytest.mark.parametrize("evidence,tier", [({"n": 12, "rate": 0.9}, "haiku"), ({"n": 12, "rate": 0.5}, "sonnet"), (None, "haiku")])
def test_min_first_time_pass_band_below_minimum_stays_on_sonnet(tmp_path, evidence, tier):
    def edit(cfg):
        cfg["rules"][0]["min_first_time_pass"] = 0.8
        if evidence:
            cfg["rules"][0]["evidence"] = evidence
    assert tiers(mixed(tmp_path), "--config", routing_cfg_file(tmp_path, edit))["T3"] == tier


def test_kind_miss_logs_incident_and_task_never_returns_to_haiku(tmp_path):
    p = mech_plan(tmp_path, 2)
    d, _ = run_dispatch(tmp_path, p, [], "--batch", "1")
    assert "tier=haiku" in d["T1"] or "tier=haiku" in d["T2"]
    cp = run(ROUTING, "miss", "--task", "T1", "--plan", p, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert cp.out.startswith("T1 kind-miss -> fixer-sonnet note=.superlite/fixes/F-T1-1.md tier=sonnet")
    assert "kind-miss T1" in (tmp_path / ".superlite" / "incidents.jsonl").read_text(encoding="utf-8")
    d, _ = run_dispatch(tmp_path, p, [], "--batch", "1")
    assert d["T1"].startswith("fresh tier=sonnet") and "tier=haiku" in d["T2"]


def test_tests_build_routes_like_fast():
    t = plan_tools.Plan("### T1 shell · Complexity 2\n**Owns:** App/Main.swift\n**LOC owned:** 40\n**Tests:** build\n").tasks[0]
    ft = routing.task_features(t, {}, [], {})
    assert ft["tests"] == "fast" and ft["band"] == "design/le60/fast"


# ---- stats gate baseline (#681): a cheap tier is gated against the default tier's measured rate ----
GATE = {"min_n": 8, "baseline": "default_tier", "min_first_time_pass": 0.8}
GATE_FT = {"task": "T1", "band": "b1", "mechanical": True, "critical_path": False}
GATE_CFG = {"default_tier": "sonnet", "tiers": {"haiku": {}, "sonnet": {}},
            "rules": [{"tier": "haiku", "when": {"mechanical": True, "critical_path": False}}, {"tier": "sonnet", "when": {}}], "stats_gate": GATE}


def test_gate_bar_examples():
    st = {"bands_by_tier": {"sonnet|b1": {"n": 20, "ftp_rate": 0.74}}}
    assert routing.gate_bar(st, GATE, "sonnet", "b1") == 0.74
    assert routing.gate_bar({"bands_by_tier": {"sonnet|b1": {"n": 3, "ftp_rate": 0.5}}}, GATE, "sonnet", "b1") == 0.8
    assert routing.gate_bar(st, {"min_n": 8, "min_first_time_pass": 0.8}, "sonnet", "b1") == 0.8
    assert routing.gate_bar({"bands_by_tier": {"sonnet|b1": {"n": 20, "ftp_rate": None}}}, GATE, "sonnet", "b1") == 0.8
    assert routing.load_cfg()["stats_gate"] == GATE


@pytest.mark.parametrize("h,s,tier,gated", [
    ({"n": 10, "ftp_rate": 0.75}, {"n": 20, "ftp_rate": 0.74}, "haiku", []),
    ({"n": 10, "ftp_rate": 0.70}, {"n": 20, "ftp_rate": 0.74}, "sonnet", ["T1"]),
    ({"n": 10, "ftp_rate": 0.78}, {"n": 3, "ftp_rate": 0.9}, "sonnet", ["T1"]),  # thin baseline: fixed bar
])
def test_cheap_tier_gate(h, s, tier, gated):
    got = []
    assert routing.pick_tier(GATE_FT, json.loads(json.dumps(GATE_CFG)), {"bands_by_tier": {"haiku|b1": h, "sonnet|b1": s}}, got) == tier
    assert got == gated


# ---- Opus implementer tier: `Model: opus` routing, the one-shot `routing.py retry`, history rows and the fleet argv ----
RETRY_LINE = "{t} retry -> tier=opus agent=superlite:implementer-opus (one Opus attempt; a second failure goes to a fixer)"


def design(tid, model, kind="design"):
    return (f"### {tid} task {tid.lower()} · Complexity 3 · Est. context 30k\n**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py\n"
            f"**Est. time:** 3 min\n**Kind:** {kind}\n**Model:** {model}\n**Components:** 3\n**LOC owned:** 300\n**Tests:** slow\n\n")


def mech(tid, model, mins=1.5):
    return (f"### {tid} task {tid.lower()} · Complexity 3 · Est. context 30k\n**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py\n"
            f"**Est. time:** {mins} min\n**Kind:** mechanical\n**Model:** {model}\n**Components:** 1\n**LOC owned:** 60\n**Tests:** fast\n"
            f"Tests: `test_{tid.lower()}` asserts `{tid.lower()}(2) == 4`.\n\n")


def test_config_has_opus_tier():
    cfg = json.loads(ROUTING_CFG.read_text(encoding="utf-8"))
    assert cfg["tiers"]["opus"] == {"agent": "superlite:implementer-opus", "prime": "slim", "max_tasks": 20, "max_context_k": 80, "max_idle_min": 50}
    assert cfg["default_tier"] == "sonnet"
    assert cfg["rules"] == [{"tier": "haiku", "when": {"mechanical": True, "critical_path": False}}, {"tier": "sonnet", "when": {}}]
    assert routing.tier_agent(routing.load_cfg(), "opus") == "superlite:implementer-opus"
    r = fleet_roles.launch("implementer", "opus", routing.load_cfg())
    assert r["argv"][:6] == ["--agent", "superlite:implementer-opus", "--model", "opus", "--effort", "medium"]


@pytest.mark.parametrize("blocks,edges,expect", [
    ([design("T1", "sonnet"), design("T2", "opus")], [], {"T1": "sonnet", "T2": "opus"}),
    ([mech("T1", "opus"), design("T9", "sonnet").replace("3 min", "6 min")], [], {"T1": "haiku", "T9": "sonnet"}),  # mechanical routes as today
    ([design("T1", "haiku"), mech("T2", "haiku")], [("T1", "T2")], {"T1": "sonnet", "T2": "sonnet"}),  # haiku on the critical path stays sonnet
    ([mech("T1", "sonnet"), design("T9", "sonnet").replace("3 min", "6 min")], [], {"T1": "haiku", "T9": "sonnet"}),
])
def test_model_field_routing(tmp_path, blocks, edges, expect):
    assert tiers(routing_plan(tmp_path, blocks, edges)) == expect


def test_model_opus_bypasses_rules_and_stats_gate():
    cfg = routing.load_cfg()
    ft = {"task": "T1", "band": "design-m-slow", "kind": "design", "model": "opus", "focus": set(), "critical_path": False, "mechanical": False}
    st = {"bands_by_tier": {"opus|design-m-slow": {"n": 10, "ftp_rate": 0.1}, "sonnet|design-m-slow": {"n": 10, "ftp_rate": 0.9}}}
    gated: list = []
    assert routing.pick_tier(ft, cfg, st, gated) == "opus" and gated == []
    assert routing.pick_tier({**ft, "critical_path": True}, cfg, st) == "opus"
    assert routing.pick_tier(ft, {**cfg, "tiers": {k: v for k, v in cfg["tiers"].items() if k != "opus"}}, st) == "sonnet"


def retry(p, tid, *extra, cwd):
    return run(ROUTING, "retry", "--task", tid, "--plan", p, *extra, cwd=cwd)


def test_retry_moves_task_to_opus_once(tmp_path):
    p = mixed(tmp_path)
    assert routing.read_tiers(str(p))["T2"] == "sonnet"
    cp = retry(p, "T2", cwd=tmp_path)
    assert cp.returncode == 0 and cp.out.strip() == RETRY_LINE.format(t="T2"), cp.both
    assert "opus-retry T2: BLOCKED or red after DONE" in (tmp_path / ".superlite" / "incidents.jsonl").read_text(encoding="utf-8")
    assert routing.retried_tasks(str(p)) == {"T2"}
    assert routing.read_tiers(str(p))["T2"] == "opus" and routing.read_tiers(str(p))["T1"] == "sonnet"
    cp = retry(p, "T2", "--reason", "red again", cwd=tmp_path)
    assert cp.returncode == 2 and cp.out == "" and "T2 already had its Opus retry; send it to a fixer (fixing.md)" in cp.both
    assert retry(p, "T4", "--reason", "BLOCKED: needs design", cwd=tmp_path).returncode == 0
    assert "opus-retry T4: BLOCKED: needs design" in (tmp_path / ".superlite" / "incidents.jsonl").read_text(encoding="utf-8")
    cp = retry(p, "T7", cwd=tmp_path)
    assert cp.returncode == 2 and "T7" in cp.err


def test_retry_refuses_other_tiers(tmp_path):
    p = mech_plan(tmp_path, 1)
    cp = retry(p, "T1", cwd=tmp_path)
    assert cp.returncode == 2 and "T1 runs on haiku; use routing miss" in cp.both and routing.retried_tasks(str(p)) == set()
    q = tmp_path / "o"
    q.mkdir()
    p2 = routing_plan(q, [design("T1", "opus")], [])
    cp = retry(p2, "T1", cwd=q)
    assert cp.returncode == 2 and "T1 already runs on opus; send it to a fixer (fixing.md)" in cp.both
    assert routing.retried_tasks(str(p2)) == set()


def test_history_logs_opus(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    p = mech_plan(tmp_path, 2)
    sl_ = setup_run(tmp_path)
    assert retry(p, "T9", cwd=tmp_path).returncode == 0
    assert {r["task"]: r for r in history.run_rows(p, sl_)}["T9"]["tier"] == "opus"
    f = tmp_path / "bench.json"
    f.write_text(json.dumps({"tasks": [{"task": "T1", "model": "opus"}, {"task": "T2", "model": "haiku"}, {"task": "T3", "model": "sonnet"}]}), encoding="utf-8")
    assert [r["tier"] for r in history.import_file(f)] == ["opus", "haiku", "sonnet"]


# ---- run_config build keys (#699) ----
def lead_txt(lead):
    return json.dumps({"configs": {"x": {"lead": lead}}})


def lead_cfg(**extra):
    return {"id": "b-1", "lead": {"model": "opus", "effort": "xhigh", "build_model": "sonnet", **extra}, "cache_ttl": {}, "workers": {}}


def test_build_keys(tmp_path, monkeypatch):
    rc.load_text(lead_txt({"build_model": "sonnet", "build_effort": "high"}))
    rc.load_text(lead_txt({"build_model": None, "build_effort": None}))
    for bad in ("son net", 3):
        with pytest.raises(rc.ConfigError, match="lead.build_model: must be null or a model string without whitespace"):
            rc.load_text(lead_txt({"build_model": bad}))
    with pytest.raises(rc.ConfigError, match="huge is not one of low, medium, high, xhigh, max"):
        rc.load_text(lead_txt({"build_effort": "huge"}))
    assert rc.build_lead(rc.resolve("default")) is None
    arg = lead_cfg()
    assert rc.build_lead(arg) == {"id": "b-1", "lead": {"model": "sonnet", "effort": "xhigh", "build_model": "sonnet"}, "cache_ttl": {}, "workers": {}}
    assert arg["lead"]["model"] == "opus" and rc.build_lead(lead_cfg(build_effort="high"))["lead"]["effort"] == "high"
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    assert rc.resolve("default")["id"] == "default-801050ba"
    p = tmp_path / "proj"
    (p / ".superlite").mkdir(parents=True)
    data = {"configs": {"a": {"lead": {"effort": "high"}}, "b": {"lead": {"effort": "high", "build_model": "sonnet"}}}}
    (p / ".superlite" / "run-configs.json").write_text(json.dumps(data))
    assert experiment.config_diff(rc.resolve("a", p), rc.resolve("b", p)) == ["lead.build_model"]


# ---- run-entry refusals under the T3 child and unknown profiles (orchestrator set, worktree ensure, start_gate.check) ----
CHILD = "superlite: this T3 thread is a delegated child; superlite runs start only in a top-level T3 thread. Do the brief yourself."
UNKNOWN = ("superlite: this T3 thread's identity is unknown (the T3 check failed or has not run yet); "
           "send any message to retry it, or run /clear.")


@pytest.fixture
def clean_repo(tmp_path):
    p = tmp_path.resolve() / "repo"
    p.mkdir()
    rgit(p, "init", "-q", "-b", "main")
    rgit(p, "config", "user.name", "t")
    rgit(p, "config", "user.email", "t@t")
    (p / "a.py").write_text("x = 1\n")
    (p / ".gitignore").write_text(".superlite/\n")
    rgit(p, "add", ".")
    rgit(p, "commit", "-q", "-m", "init")
    return p


@pytest.fixture
def harness_env(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_HARNESS", raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))

    def make(harness):
        return dict(os.environ, SUPERLITE_HARNESS=harness, SUPERLITE_SESSION_ID="sess-t9")
    return make


def script_run(script, args, cwd, env):
    return subprocess.run([sys.executable, str(ENTRY), script.removesuffix(".py"), *args], capture_output=True, text=True, cwd=cwd, env=env)


@pytest.mark.parametrize("harness,msg", [("t3-child", CHILD), ("t3-unknown", UNKNOWN)])
def test_run_entry_refused(clean_repo, harness_env, tmp_path, harness, msg):
    r = script_run("orchestrator.py", ["set", "ai"], clean_repo, harness_env(harness))
    assert r.returncode == 2 and msg in r.stderr
    assert not (clean_repo / ".superlite" / "orchestrator.json").exists()
    if harness == "t3-child":
        assert not (tmp_path / "home" / "sessions").exists() and not list((clean_repo / ".superlite").glob("session*"))
        assert CHILD not in script_run("orchestrator.py", ["status"], clean_repo, harness_env(harness)).stderr
    before = rgit(clean_repo, "worktree", "list")
    r = script_run("worktree.py", ["ensure", "topic", "--repo", str(clean_repo)], clean_repo, harness_env(harness))
    assert r.returncode == 2 and msg in r.stderr and rgit(clean_repo, "worktree", "list") == before


def test_orchestrator_set_t3_works(clean_repo, harness_env):
    r = script_run("orchestrator.py", ["set", "ai"], clean_repo, harness_env("t3"))
    assert r.returncode == 0 and (clean_repo / ".superlite" / "orchestrator.json").exists(), r.stderr


@pytest.mark.parametrize("harness,expect", [("t3-child", (False, "t3-child", [CHILD], [])), ("t3-unknown", (False, "t3-unknown", [UNKNOWN], [])),
                                            ("t3", (True, "resumed"))])
def test_start_gate_under_t3(clean_repo, harness_env, monkeypatch, harness, expect):
    (clean_repo / ".superlite").mkdir(exist_ok=True)
    (clean_repo / ".superlite" / "stable.json").write_text("{}")
    monkeypatch.setenv("SUPERLITE_HARNESS", harness)
    g = start_gate.check(clean_repo, clean_repo / "plan.md", clean_repo, (SCRIPTS / "sl").as_posix())
    assert (g.ok, g.mode, g.messages, g.baseline)[:len(expect)] == expect


# ---- flow: a blocked start, the printed worktree command, then a passing lint (temp repositories only) ----
def test_blocked_then_ensure_then_lint_passes(clean_repo):
    d = clean_repo / "docs" / "plans"
    d.mkdir(parents=True)
    plan = make_plan(d, [{"id": "T1", "time": 2}], name="2026-11-05-flow.md")
    cp = pt("lint", "--plan", plan, "--stable", cwd=clean_repo)
    assert cp.returncode == 2
    line = next(ln for ln in cp.err.splitlines() if ln.startswith("run: "))
    assert "worktree ensure flow" in line
    done = subprocess.run(shlex.split(line[5:]), cwd=clean_repo, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    wt = Path(done.stdout.strip())
    assert wt.name == "superlite-flow" and wt.is_dir()
    (wt / "docs" / "plans").mkdir(parents=True, exist_ok=True)
    moved = wt / "docs" / "plans" / plan.name
    shutil.move(str(plan), str(moved))
    cp = pt("lint", "--plan", moved, "--stable", cwd=wt)
    assert cp.returncode != 2, cp.err
    assert json.loads((wt / ".superlite" / "stable.json").read_text(encoding="utf-8"))["worktree"] == "linked"
    assert [ln for ln in rgit(clean_repo, "status", "--porcelain").splitlines() if not ln.startswith("??")] == []
    assert not (clean_repo / ".superlite" / "stable.json").exists()


def test_docs_name_tool_gate_and_guard():
    tools = (REPO / "docs" / "tools.md").read_text(encoding="utf-8")
    hooks = (REPO / "docs" / "hooks.md").read_text(encoding="utf-8")
    for s in ("worktree ensure", "**Worktree:** none", "baseline_dirty", "subcommands. `lint --stable`", "noted on stderr). The prime"):
        assert s in tools, s
    for s in (".git/info/exclude", "Blocked target:", "protected-file block"):
        assert s in hooks, s


# ---- #1443: a packet warns when its --previous rounds file predates the findings ledger; rounds marks dismissed rows ----
def frow(**kw):
    return {"round": 1, "id": "F-T1-1", "file": "src/a.py", "line": 3, "problem": "p", "tier": 1, "fp": "abc", "state": "routed", "quote": ""} | kw


def rounds_packet(repo_, prev):
    (repo_ / "plan.md").write_text("# p\n\n## Review Focus\n- none\n", encoding="utf-8")
    return packet_inline_run(repo_, "--plan", str(repo_ / "plan.md"), "--base", packet_inline_git(repo_, "rev-parse", "HEAD"), "--previous", str(prev))


def rounds_file(repo_, ledger_age=None):
    prev = repo_ / "prev.md"
    prev.write_text("## Round 1\n\n- F-1 a.py:3 - p (tier 1) fp abc: routed\n", encoding="utf-8")
    if ledger_age is None:
        (repo_ / ".superlite" / "findings.jsonl").unlink(missing_ok=True)
    else:
        sd_ = repo_ / ".superlite"
        sd_.mkdir(exist_ok=True)
        led = sd_ / "findings.jsonl"
        led.write_text('{"fp": "abc", "state": "dismissed"}\n', encoding="utf-8")
        t = prev.stat().st_mtime + ledger_age
        os.utime(led, (t, t))
    return prev


def test_packet_warns_on_a_rounds_file_older_than_the_ledger(packet_inline_repo):
    prev = rounds_file(packet_inline_repo, ledger_age=60)
    r = rounds_packet(packet_inline_repo, prev)
    assert r.returncode == 0, r.stderr
    assert f"warning: --previous {prev} is older than the findings ledger " in r.stderr
    assert "findings.jsonl (a findings route or dismiss ran after it was written)" in r.stderr
    assert f"sl findings rounds --plan PLAN --out {prev}, then rebuild the packet (#1443)" in r.stderr
    assert (packet_inline_repo / "packet.md").is_file()
    for age in (-60, 0, None):
        r = rounds_packet(packet_inline_repo, rounds_file(packet_inline_repo, ledger_age=age))
        assert r.returncode == 0 and "is older than the findings ledger" not in r.stderr, (age, r.stderr)
    assert not (packet_inline_repo / ".superlite" / "findings.jsonl").exists()


@pytest.mark.parametrize("rows,lines", [
    ([frow(), frow(state="dismissed", ruling="no defect")], ["## Round 1", "", "- F-T1-1 src/a.py:3 - p (tier 1) fp abc: dismissed"]),
    ([frow(), frow(round=2, id="F-T1-2", repeat="F-T1-1"), frow(round=2, id="F-T1-2", state="dismissed")],
     ["## Round 1", "", "- F-T1-1 src/a.py:3 - p (tier 1) fp abc: routed (dismissed in round 2)",
      "", "## Round 2", "", "- F-T1-2 src/a.py:3 - p (tier 1) fp abc: dismissed"]),
    ([frow(state="dismissed"), frow(round=2, id="F-T1-2")],  # rerouted after dismissal: not marked
     ["## Round 1", "", "- F-T1-1 src/a.py:3 - p (tier 1) fp abc: dismissed", "", "## Round 2", "", "- F-T1-2 src/a.py:3 - p (tier 1) fp abc: routed"]),
])
def test_rounds_text(rows, lines):
    assert findings.rounds_text(rows).splitlines() == lines


def test_rounds_keeps_other_fingerprints_and_rows_without_one():
    rows = [frow(), frow(fp="def", id="F-T1-2"), frow(fp="", id="F-T1-3"), frow(fp="", id="F-T1-4"), frow(state="dismissed")]
    lines = [ln for ln in findings.rounds_text(rows).splitlines() if ln.startswith("- ")]
    assert [ln.split()[1] for ln in lines] == ["F-T1-1", "F-T1-2", "F-T1-3", "F-T1-4"] and lines[0].endswith("fp abc: dismissed")


def test_fixing_says_write_the_rounds_file_right_before_the_packet():
    fixing = REPO / "skills" / "subagent-driven-development" / "fixing.md"
    line = next(ln for ln in fixing.read_text(encoding="utf-8").splitlines() if ln.startswith("- **Later rounds:**"))
    assert "right before each later packet" in line and "findings rounds --plan PLAN --out FILE" in line
    assert "a packet built from an older file warns" in line


# ---- #1581: seam checks blame the producing task; `contract --after Tn` closes the incidents that await Tn ----
SEAM_PLAN = textwrap.dedent("""\
    # trend plan

    ```mermaid
    flowchart LR
    %% taskgraph
    T2 --> T6
    ```

    ### T2 base · Complexity 2
    **Owns:** pkg/base.py
    **Produces:** none

    ### T6 trend view · Complexity 3
    **Owns:** tests/test_trend.py
    **Consumes:** none (T2)

    ### T7 runner trend · Complexity 3
    **Owns:** pkg/runner.py
    **Produces:** pkg.runner.Runner.trend(self, days: int) -> list[float]
""")
TREND_TEST = "from pkg.runner import Runner\n\n\ndef test_trend():\n    assert Runner().trend(3) == [1.0]\n"
BLAME_TEST = TREND_TEST
PLAIN_TEST = "def test_trend():\n    assert 1 == 2\n"
OLD_RUNNER = "class Runner:\n    pass\n"
NEW_RUNNER = "class Runner:\n    def trend(self, days):\n        return [1.0]\n"
LOC = "tests/test_trend.py"
CALL_LINE = 5  # the line of tests/test_trend.py that fails in both blame tests


def seam_proj(tmp_path, monkeypatch, runner, test):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    root = tmp_path / "proj"
    (root / "pkg").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / ".superlite").mkdir()
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "pkg" / "base.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "pkg" / "runner.py").write_text(runner, encoding="utf-8")
    (root / LOC).write_text(test, encoding="utf-8")
    (root / "plan.md").write_text(SEAM_PLAN, encoding="utf-8")
    return root


@pytest.fixture()
def after_proj(tmp_path, monkeypatch):
    root = seam_proj(tmp_path, monkeypatch, NEW_RUNNER, TREND_TEST)
    commits(root, "T2", "T6", "T7")
    return root


@pytest.fixture()
def blame_proj(tmp_path, monkeypatch):
    root = seam_proj(tmp_path, monkeypatch, OLD_RUNNER, BLAME_TEST)
    rulings(root)
    return root


def commits(root, *tasks):
    (root / ".superlite" / "progress.md").write_text("".join(f"- commit {t} abc123{i}\n" for i, t in enumerate(tasks)), encoding="utf-8")


def rulings(root, *texts):
    lines = ["- commit T2 abc1234", "- commit T6 abc1235", *(f"- Ruling: {r}" for r in texts)]
    (root / ".superlite" / "progress.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def waiter(awaits="T7", task_="T6", line=5):
    return {"file": LOC, "line": line, "context": f"seam {awaits}↔{task_}: tests fail, not committed yet", "agent": "pt_review",
            "kind": "exception", "resolution": "open", "task": task_, "awaits": awaits, "epoch": time.time() - 100}


def write_log(root, *entries):
    (root / ".superlite" / "incidents.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")


def log_of(root):
    p = root / ".superlite" / "incidents.jsonl"
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] if p.is_file() else []


def seam_contract(root, *args):
    return pt_review.main(["contract", "--plan", str(root / "plan.md"), "--root", str(root), *args,
                           "--ledger", str(root / ".superlite" / "progress.md"), "--timeout", "60"])


def after(root, task_="T7"):
    return seam_contract(root, "--after", task_)


def test_after_closes_a_passing_incident(after_proj, capsys):
    assert after(after_proj) == 0
    assert capsys.readouterr().out.strip() == "after T7: no incident awaits it"
    write_log(after_proj, waiter())
    assert after(after_proj) == 0
    log = log_of(after_proj)
    assert len(log) == 2
    assert (log[-1]["file"], log[-1]["line"], log[-1]["resolution"]) == (LOC, 5, "fixed") and log[-1]["context"].startswith("fixed: T7 committed")
    assert f"PASS: {LOC}:5 closed: T7 committed" in capsys.readouterr().out
    assert after(after_proj) == 0 and "no incident awaits it" in capsys.readouterr().out


def test_after_keeps_a_failing_one_open(after_proj, capsys):
    (after_proj / "pkg" / "runner.py").write_text(OLD_RUNNER, encoding="utf-8")
    write_log(after_proj, waiter())
    assert after(after_proj) == 1
    log = log_of(after_proj)
    assert len(log) == 2 and log[-1]["resolution"] == "open" and "awaits" not in log[-1]
    assert not any(e["resolution"] == "fixed" for e in log) and "FAIL:" in capsys.readouterr().out
    assert after(after_proj) == 0  # the open entry no longer awaits T7: nothing is rerun twice


def test_after_skipped_rerun_stays_open(after_proj, capsys):
    (after_proj / LOC).write_text("VALUE = 1\n", encoding="utf-8")  # collects no tests
    write_log(after_proj, waiter())
    assert after(after_proj) == 1 and "SKIP:" in capsys.readouterr().out
    (after_proj / LOC).unlink()  # owns no existing test file
    assert after(after_proj) == 1 and "SKIP:" in capsys.readouterr().out
    assert len(log_of(after_proj)) == 1


def test_awaiting_ignores_a_closed_waiter(tmp_path):
    log = tmp_path / "incidents.jsonl"
    log.write_text(json.dumps(waiter()) + "\n", encoding="utf-8")
    assert commit_task.awaiting(log, "T7") is True and commit_task.awaiting(log, "T8") is False
    assert commit_task.awaiting(tmp_path / "missing.jsonl", "T7") is False
    closed = {"file": LOC, "line": 5, "context": "fixed: T7 committed", "agent": "pt_review", "kind": "exception", "resolution": "fixed"}
    log.write_text(json.dumps(waiter()) + "\n" + json.dumps(closed) + "\n", encoding="utf-8")
    assert commit_task.awaiting(log, "T7") is False


def test_seam_rechecks_when_the_producer_committed_meanwhile(after_proj, monkeypatch):
    (after_proj / "pkg" / "runner.py").write_text(OLD_RUNNER, encoding="utf-8")
    commits(after_proj, "T2", "T6")
    real = pt_review.append_log

    def hook(path, entry):
        real(path, entry)
        if entry.get("awaits"):  # T7 commits and lands its method while the seam run is writing
            commits(after_proj, "T2", "T6", "T7")
            (after_proj / "pkg" / "runner.py").write_text(NEW_RUNNER, encoding="utf-8")
    monkeypatch.setattr(pt_review, "append_log", hook)
    assert seam_contract(after_proj, "--seam", "T2,T6") == 1
    log = log_of(after_proj)
    assert log[0]["awaits"] == "T7" and log[-1]["resolution"] == "fixed" and log[-1]["context"].startswith("fixed: T7 committed")


def test_after_and_seam_exclude_each_other(after_proj):
    assert pt_review.main(["contract", "--plan", str(after_proj / "plan.md"), "--root", str(after_proj), "--seam", "T2,T6", "--after", "T7"]) == 2


def spawned(monkeypatch, pairs):
    seen: list[list[str]] = []
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: seen.append(list(cmd)))
    monkeypatch.setattr(commit_task, "seams", lambda plan: pairs)
    return seen


def test_launch_seam_checks(after_proj, monkeypatch):
    log = after_proj / ".superlite" / "incidents.jsonl"
    ledger_path = after_proj / ".superlite" / "progress.md"
    write_log(after_proj, waiter())
    seen = spawned(monkeypatch, [])
    assert commit_task.launch_seam_checks(after_proj / "plan.md", "T7", ledger_path, log) == ["after T7"]
    (cmd,) = seen
    assert "--after" in cmd and "T7" in cmd and "--ledger" in cmd and str(ledger_path) in cmd
    seen = spawned(monkeypatch, [("T2", "T6")])
    commit_task.launch_seam_checks(after_proj / "plan.md", "T6", ledger_path, log)
    (cmd,) = seen
    assert cmd[cmd.index("--ledger") + 1] == str(ledger_path) and "--after" not in cmd


def test_long_output_line_keeps_the_blame(after_proj, monkeypatch):
    (after_proj / "pkg" / "runner.py").write_text(OLD_RUNNER, encoding="utf-8")
    commits(after_proj, "T2", "T6")
    out = "E   AttributeError: 'Runner' object has no attribute 'trend'\n" + "x" * 400 + "\n"
    monkeypatch.setattr(pt_review.pyrun, "run_tree", lambda *a, **k: subprocess.CompletedProcess([], 1, stdout=out, stderr=""))
    seam_contract(after_proj, "--seam", "T2,T6")
    (entry,) = log_of(after_proj)
    assert entry["context"].endswith("comes from T7, not committed yet") and len(entry["context"]) <= 200


def test_part3_blames_the_producing_task(blame_proj):
    assert seam_contract(blame_proj, "--seam", "T2,T6") == 1
    (e,) = log_of(blame_proj)
    assert e["context"].startswith("seam T7↔T6:") and e["context"].endswith("missing Runner.trend comes from T7, not committed yet")
    assert e["task"] == "T6" and e["awaits"] == "T7" and isinstance(e["epoch"], float)


def test_part3_without_a_name_keeps_the_pair(blame_proj):
    (blame_proj / LOC).write_text("\n\n\n" + PLAIN_TEST, encoding="utf-8")
    assert seam_contract(blame_proj, "--seam", "T2,T6") == 1
    (e,) = log_of(blame_proj)
    assert e["context"].startswith("seam T2↔T6:") and "awaits" not in e and e["task"] == "T6"


@pytest.mark.parametrize("ruling", ["T7 adds Runner.trend later by design", f"{LOC}:{CALL_LINE} waits for the runner"])
def test_ruling_logs_nothing(blame_proj, capsys, ruling):
    rulings(blame_proj, ruling)
    assert seam_contract(blame_proj, "--seam", "T2,T6") == 0
    out = capsys.readouterr().out
    assert "RULED:" in out and log_of(blame_proj) == []
    if "Runner.trend" in ruling:
        assert "RULED: seam T2↔T6: 1 mismatch(es) ruled or resolved before" in out and "not logged" in out


def resolve_record(agent, context, epoch):
    return {"file": LOC, "line": CALL_LINE, "context": context, "agent": agent, "kind": "exception", "resolution": "fixed", "epoch": epoch}


@pytest.mark.parametrize("agent,context,offset,closed", [
    ("lead", "fixed: T7 lands the method", 60, True),
    ("lead", "fixed: T7 lands the method", None, False),  # the test file was touched after the record: reopens
    ("pt_review", "fixed: T7 committed; seam closed", 60, False),  # an automatic close does not keep it closed
])
def test_resolve_records(blame_proj, capsys, agent, context, offset, closed):
    mtime = (blame_proj / LOC).stat().st_mtime
    write_log(blame_proj, resolve_record(agent, context, mtime + offset if offset else time.time() - 3600))
    before = log_of(blame_proj)
    assert seam_contract(blame_proj, "--seam", "T2,T6") == (0 if closed else 1)
    if closed:
        assert "RULED:" in capsys.readouterr().out and log_of(blame_proj) == before
    else:
        log = log_of(blame_proj)
        assert len(log) == 2 and log[-1]["resolution"] == "open"


@pytest.mark.parametrize("out,names", [
    ("tests/test_trend.py:3:5: error[unresolved-attribute]: Type `Runner` has no attribute `trend`", ["Runner.trend"]),
    ('tests/test_trend.py:3: error: "Runner" has no attribute "trend"  [attr-defined]', ["Runner.trend"]),
    ('  tests/test_trend.py:3:5 - error: Cannot access attribute "trend" for class "Runner"', ["Runner.trend"]),
    ("E   AttributeError: 'Runner' object has no attribute 'trend'", ["Runner.trend"]),
    ("E   AttributeError: type object 'Runner' has no attribute 'trend'", ["Runner.trend"]),
    ("E   AttributeError: module 'pkg.runner' has no attribute 'trend'", ["pkg.runner.trend"]),
    ("E   ImportError: cannot import name 'trend' from 'pkg.runner' (/x/pkg/runner.py)", ["pkg.runner.trend"]),
    ("E   assert 1 == 2", []),
])
def test_missing_names_formats(out, names):
    assert pt_review.missing_names(out) == names


def test_producer_of_ruling_for_and_stays_resolved(blame_proj):
    plan = pt_review.parse_plan(blame_proj / "plan.md")
    assert pt_review.producer_of(plan, "Runner.trend") == "T7" and pt_review.producer_of(plan, "Other.trend") is None
    assert pt_review.ruling_for("Runner.trend", "T7", ["T7 adds Runner.trend later by design"]) == "T7 adds Runner.trend later by design"
    assert pt_review.ruling_for("trend", "T7", ["`trend` comes with T7"]) == "`trend` comes with T7"
    assert pt_review.ruling_for("trend", "T7", ["trend is fine"]) is None
    assert pt_review.ruling_for("Runner.trend", "T7", ["XRunner.trends are fine"]) is None
    mtime = os.stat(blame_proj / LOC).st_mtime
    rec = resolve_record("lead", "fixed: done", mtime + 1)
    assert pt_review.stays_resolved(blame_proj, [rec], LOC, CALL_LINE) == rec
    assert pt_review.stays_resolved(blame_proj, [rec], LOC, CALL_LINE + 1) is None
    assert pt_review.stays_resolved(blame_proj, [{**rec, "epoch": mtime - 1}], LOC, CALL_LINE) is None
    assert pt_review.stays_resolved(blame_proj, [{**rec, "agent": "run_tests"}], LOC, CALL_LINE) is None


# ---- #1420: pt_review part 3 retries a failed or hung consumer rerun once, alone, before it logs an incident ----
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
UI_OWNS = "**Owns:** src/minisheet/static/index.html, tests/test_ui.py"


@pytest.fixture()
def retry_proj(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    dest = tmp_path / "proj"
    shutil.copytree(FIXTURES / "review_basic", dest)
    (dest / "flaky.py").write_text(FLAKY, encoding="utf-8")
    (dest / "tests").mkdir(exist_ok=True)
    (dest / "tests" / "test_ui.py").write_text("def test_ui():\n    assert True\n", encoding="utf-8")
    return dest


def consumer(proj, fail_until, mode="fail"):
    """T3 runs flaky.py as its cmd=: it fails (or hangs) `fail_until` times, then passes."""
    cmd = f"{shlex.quote(sys.executable)} flaky.py {shlex.quote(str(proj))} {fail_until} {mode}"
    plan = proj / "plan.md"
    text = plan.read_text(encoding="utf-8")
    assert UI_OWNS in text
    plan.write_text(text.replace(UI_OWNS, UI_OWNS + f"\n**Tests:** fast cmd={cmd}"), encoding="utf-8")


def retry_contract(proj, *extra):
    return pt_review.main(["contract", "--plan", str(proj / "plan.md"), "--root", str(proj), "--seam", "T2,T3", "--log", str(proj / "seam.jsonl"), *extra])


def log_kinds(proj):
    log = proj / "seam.jsonl"
    return [json.loads(ln)["kind"] for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()] if log.exists() else []


def test_a_rerun_that_fails_once_is_retried_alone_and_logs_verified(retry_proj, capsys):
    consumer(retry_proj, fail_until=1)
    assert retry_contract(retry_proj) == 0
    out = capsys.readouterr().out
    assert "MISMATCH" not in out and "PASS: verified: seam T2↔T3" in out, out
    assert "note: part3: T3 tests failed on the first run (call 1: broken under load); passed when rerun alone (#1420)" in out, out
    assert log_kinds(retry_proj) == ["verified"] and (retry_proj / "calls").read_text() == "2"
    assert (retry_proj / "lock.log").read_text().split() == ["free", "held"]  # first run shares the lock; the retry holds it alone


def test_a_rerun_that_fails_twice_logs_one_incident(retry_proj, capsys):
    consumer(retry_proj, fail_until=2)
    assert retry_contract(retry_proj) == 1
    out = capsys.readouterr().out
    assert "note: part3: T3 tests failed twice, the second run alone (#1420)" in out, out
    assert "T3 tests fail with the real producer (SUPERLITE_REAL=1): call 2: broken under load" in out, out
    assert log_kinds(retry_proj) == ["exception"] and (retry_proj / "calls").read_text() == "2"


def test_a_hung_first_rerun_is_retried(retry_proj, capsys):
    consumer(retry_proj, fail_until=1, mode="hang")
    assert retry_contract(retry_proj, "--timeout", "3") == 0
    assert "note: part3: T3 tests hung on the first run (> 3s); passed when rerun alone (#1420)" in capsys.readouterr().out
    assert log_kinds(retry_proj) == ["verified"]


def test_a_passing_rerun_runs_once(retry_proj, capsys):
    consumer(retry_proj, fail_until=0)
    assert retry_contract(retry_proj) == 0
    assert "rerun alone" not in capsys.readouterr().out and (retry_proj / "calls").read_text() == "1"


def test_a_busy_lock_is_waited_for_at_most_the_timeout(retry_proj, capsys):
    consumer(retry_proj, fail_until=0)
    lock = pt_review.seam_lock_path()
    assert lock == Path(os.environ["SUPERLITE_HOME"]) / "locks" / "seam-rerun.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)  # another seam check's retry that does not end
        assert retry_contract(retry_proj, "--timeout", "2") == 0
    assert "note: part3: seam rerun lock busy for 2s; T3 tests ran without it (#1420)" in capsys.readouterr().out
    assert (retry_proj / "calls").read_text() == "1"


def test_bare_pytest_rerun_is_retried(retry_proj, capsys):
    seen = retry_proj / "seen"
    (retry_proj / "tests" / "test_ui.py").write_text(textwrap.dedent(f'''\
        from pathlib import Path
        def test_flaky_once():
            seen = Path({str(seen)!r})
            first = not seen.exists()
            seen.write_text("1")
            assert not first, "broken under load"
    '''), encoding="utf-8")
    assert retry_contract(retry_proj) == 0
    assert "passed when rerun alone (#1420)" in capsys.readouterr().out and log_kinds(retry_proj) == ["verified"]


@pytest.mark.parametrize("fail_until,rc_,notes", [
    (1, 0, ["note: part3: seam rerun lock busy for 2s; T3 tests ran without it (#1420)",
            "note: part3: T3 tests failed on the first run (call 1: broken under load); passed on a retry (#1420)"]),
    (2, 1, ["note: part3: T3 tests failed twice (#1420)"]),
])
def test_a_retry_without_the_exclusive_lock_does_not_say_it_ran_alone(retry_proj, capsys, fail_until, rc_, notes):
    consumer(retry_proj, fail_until=fail_until)
    lock = pt_review.seam_lock_path()
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_SH)  # another seam check's first run: shares, but blocks the exclusive retry
        assert retry_contract(retry_proj, "--timeout", "2") == rc_
    out = capsys.readouterr().out
    for n in notes:
        assert n in out, out
    assert "run alone" not in out, out


def test_a_platform_without_fcntl_prints_no_busy_note(retry_proj, capsys, monkeypatch):
    consumer(retry_proj, fail_until=1)
    pt_review.seam_lock_path().parent.mkdir(parents=True, exist_ok=True)  # flaky.py opens the lock file itself
    monkeypatch.setitem(sys.modules, "fcntl", None)  # `import fcntl` raises ImportError, as on Windows
    assert retry_contract(retry_proj) == 0
    out = capsys.readouterr().out
    assert "seam rerun lock" not in out and "passed on a retry (#1420)" in out and "rerun alone" not in out, out


def test_an_unusable_lock_is_named_with_its_reason(retry_proj, capsys, monkeypatch):
    consumer(retry_proj, fail_until=0)

    def refuse(*_args):
        raise OSError("no locks available")
    monkeypatch.setattr(fcntl, "flock", refuse)
    assert retry_contract(retry_proj) == 0
    out = capsys.readouterr().out
    assert "note: part3: seam rerun lock unusable (no locks available); T3 tests ran without it (#1420)" in out and "lock busy" not in out, out


# ---- build shape: `e.g.` examples, EXAMPLE and EDGE lint, prune, split NOTE, shape line ----
PLAN_TOOLS = "plan_tools"
PARSE = "lang.parse(src: string) -> Ast"
EG = 'lang.parse("1+2") -> Binary("+", Num(1), Num(2))'


def shape_task(tid, produces=None, consumes=None, eg=(), comps=1, loc=100):
    lines = [f"### {tid} task {tid.lower()} · Complexity 3 · Est. context 30k", f"**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py",
             f"**Components:** {comps}", f"**LOC owned:** {loc}", "**Tests:** fast"]
    if produces:
        lines.append(f"**Produces:** {produces}")
    lines += [f"e.g. {x}" for x in eg]
    if consumes:
        lines.append(f"**Consumes:** {consumes}")
    return "\n".join(lines) + "\n\n"


def shape_plan(tmp_path, tasks, edges, name="plan.md"):
    head = ("# Plan\n**Goal:** x.\n**Tech stack:** TypeScript\n\n```mermaid\n%% taskgraph\nflowchart LR\n"
            + "".join(f"  {a} --> {b}\n" for a, b in edges) + "```\n\n")
    p = tmp_path / name
    p.write_text(head + "".join(tasks), encoding="utf-8")
    return p


def two(tmp_path, eg=(), ret="Ast", name="plan.md", extra_edge=True):
    sig = f"lang.parse(src: string) -> {ret}"
    return shape_plan(tmp_path, [shape_task("T1", sig, eg=eg), shape_task("T2", None, sig)], [("T1", "T2")] if extra_edge else [], name)


def issues(p, *extra):
    return run(PLAN_TOOLS, "lint", "--plan", p, *extra).out


def test_examples_are_parsed_under_produces():
    text = "```mermaid\n%% taskgraph\nflowchart LR\n  T1\n```\n\n" + shape_task("T1", PARSE, eg=[EG, 'lang.parse("") -> Empty()'])
    t = plan_tools.Plan(text).tasks[0]
    assert t.examples == [EG, 'lang.parse("") -> Empty()'] and t.produces == [PARSE]
    text = "```mermaid\n%% taskgraph\nflowchart LR\n  T1\n```\n\n" + shape_task("T1", PARSE, eg=[EG], consumes="other.f(x: int) -> int")
    t = plan_tools.Plan(text).tasks[0]  # example lines do not break the next field
    assert t.produces == [PARSE] and t.consumes == ["other.f(x: int) -> int"] and t.examples == [EG]


def test_example_lint(tmp_path):
    out = issues(two(tmp_path))
    assert ("ISSUE: EXAMPLE: T2 consumes lang.parse but its Produces line has no e.g. (add e.g. lines under T1's Produces, or drop this "
            "Consumes entry or mark it (existing) when T2 uses only code that exists before the run)") in out
    assert "EXAMPLE" not in issues(two(tmp_path, eg=[EG], name="ok.md"))
    assert "EXAMPLE" not in issues(two(tmp_path, ret="string", name="prim.md"))  # primitive returns are exempt
    for i, eg in enumerate(['`await lang.parse("1+2")` -> Binary("+", Num(1), Num(2))', 'try await lang.parse("1") -> Num(1)',
                            'let ast = lang.parse("1") // Num(1)']):
        out = run(PLAN_TOOLS, "lint", "--plan", two(tmp_path, eg=[eg], name=f"p{i}.md"))
        assert "EXAMPLE" not in out.out and "DeprecationWarning" not in out.err, eg


def test_example_lint_makes_the_consumer_a_fix_task(tmp_path):
    pt("lint", "--stable", "--plan", two(tmp_path), cwd=tmp_path)
    data = json.loads((tmp_path / ".superlite" / "stable.json").read_text(encoding="utf-8"))
    assert data["stable"] == ["T1"] and any("EXAMPLE: T2" in r for f in data["fix"] for r in f["reasons"])
    pt("lint", "--stable", "--plan", two(tmp_path, eg=[EG]), cwd=tmp_path)
    assert json.loads((tmp_path / ".superlite" / "stable.json").read_text(encoding="utf-8"))["stable"] == ["T1", "T2"]


def test_edge_lint(tmp_path):
    assert "EDGE: T2 waits for T1 only for interfaces that have examples; drop the edge (critical path T" in issues(two(tmp_path, eg=[EG]))
    assert "EDGE" not in issues(two(tmp_path, name="noeg.md"))  # no example: not removable
    draft = shape_task("T3", None, PARSE).replace("**Owns:**", "**Status:** draft\n**Owns:**")
    p = shape_plan(tmp_path, [shape_task("T1", PARSE, eg=[EG]), shape_task("T2", None, PARSE), draft], [("T1", "T2"), ("T1", "T3")], "draft.md")
    r = run(PLAN_TOOLS, "lint", "--plan", p)
    assert "Traceback" not in r.both and "EDGE: T2 waits for T1" in r.out and "EDGE: T3" not in r.out, r.both  # draft tasks are not scheduled
    both = "lang.parse(src: string) -> Ast · lang.lex(src: string) -> Tokens"  # one consumed interface lacks an example
    assert "EDGE:" not in issues(shape_plan(tmp_path, [shape_task("T1", both, eg=[EG]), shape_task("T2", None, both)], [("T1", "T2")], "lex.md"))
    assert "EDGE:" not in issues(shape_plan(tmp_path, [shape_task("T1", PARSE, eg=[EG]), shape_task("T2")], [("T1", "T2")], "none.md"))


def test_prune_drops_removable_edges_and_recomputes_the_schedule(tmp_path):
    p = shape_plan(tmp_path, [shape_task("T1", PARSE, eg=[EG]), shape_task("T2", "lang.run(a: Ast) -> Out", PARSE),
                              shape_task("T3", None, "lang.run(a: Ast) -> Out"), shape_task("T4")], [("T1", "T2"), ("T2", "T3"), ("T3", "T4")])
    assert "critical path: T1" in run(PLAN_TOOLS, "schedule", "--plan", p).out
    cp = run(PLAN_TOOLS, "prune", "--plan", p, cwd=tmp_path)
    assert cp.returncode == 0 and cp.out.strip() == "pruned: T1->T2", cp.both  # T3 lacks an example on T2's Produces; T4 consumes nothing
    text = p.read_text(encoding="utf-8")
    assert "T1 --> T2" not in text and "T2 --> T3" in text and "T3 --> T4" in text and "%% schedule" in text
    assert run(PLAN_TOOLS, "prune", "--plan", p, cwd=tmp_path).out.strip() == "pruned: no removable edges"


def test_prune_keeps_edges_of_dispatched_consumers(tmp_path):
    p = two(tmp_path, eg=[EG])
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "pool.json").write_text(json.dumps({"agents": [{"id": "a", "tasks": ["T2"], "current": "T2"}]}), encoding="utf-8")
    cp = run(PLAN_TOOLS, "prune", "--plan", p, cwd=tmp_path)
    assert cp.out.strip() == "pruned: no removable edges" and "T1 --> T2" in p.read_text(encoding="utf-8")


@pytest.mark.parametrize("graph,third,pruned,keep,gone", [
    ("  T1 --> T2 --> T3\n  subgraph s\n  T3\n  end\n", None, "pruned: T1->T2", ["T2 --> T3", "subgraph s"], ["T1 --> T2"]),
    ("  T1 -->|hard| T2\n  T1 --> T3\n", PARSE, "pruned: T1->T3", ["T1 -->|hard| T2"], []),
])
def test_prune_rewrites_chains_groups_and_keeps_hard_edges(tmp_path, graph, third, pruned, keep, gone):
    p = shape_plan(tmp_path, [shape_task("T1", PARSE, eg=[EG]), shape_task("T2", None, PARSE), shape_task("T3", None, third)], [])
    p.write_text(p.read_text(encoding="utf-8").replace("flowchart LR\n", "flowchart LR\n" + graph, 1), encoding="utf-8")
    if third:
        out = issues(p)
        assert "EDGE: T3 waits for T1" in out and "EDGE: T2" not in out
    assert run(PLAN_TOOLS, "prune", "--plan", p, cwd=tmp_path).out.strip() == pruned
    new = p.read_text(encoding="utf-8")
    assert all(k in new for k in keep) and not any(g in new for g in gone)
    if not third:
        assert run(PLAN_TOOLS, "lint", "--plan", p).returncode == 0


def test_hard_edge_comment_line_and_labels_survive_a_chain_rewrite(tmp_path):
    p = shape_plan(tmp_path, [shape_task("T1", PARSE, eg=[EG]), shape_task("T2", PARSE, PARSE, eg=[EG]), shape_task("T3", None, PARSE)], [])
    p.write_text(p.read_text(encoding="utf-8").replace("flowchart LR\n", "flowchart LR\n  %% hard: T1->T2\n  T1 --> T2 -->|why| T3\n", 1), encoding="utf-8")
    assert "EDGE: T2 waits for T1" not in issues(p)


def test_split_note_for_a_multi_component_task_with_independent_consumes(tmp_path):
    cons = "server.start(port: int) -> Handle · ui.render(state: State) -> Html"
    p = shape_plan(tmp_path, [shape_task("T1", "server.start(port: int) -> Handle", eg=['server.start(0) -> Handle(8080)']),
                              shape_task("T2", "ui.render(state: State) -> Html", eg=['ui.render(S()) -> Html("<p>")']),
                              shape_task("T3", None, cons, comps=2)], [("T1", "T3"), ("T2", "T3")])
    assert "NOTE: T3 has 2 components and consumes independent interfaces (server.start, ui.render); consider splitting it" in issues(p)
    single = shape_plan(tmp_path, [shape_task("T1", "server.start(port: int) -> Handle", eg=['server.start(0) -> Handle(1)']),
                                   shape_task("T3", None, "server.start(port: int) -> Handle", comps=2)], [("T1", "T3")], name="single.md")
    assert "independent interfaces" not in issues(single)


def test_schedule_prints_the_shape_line(tmp_path):
    line = [ln for ln in run(PLAN_TOOLS, "schedule", "--plan", two(tmp_path, eg=[EG])).out.splitlines() if ln.startswith("shape:")][0]
    assert "chain 2 tasks" in line and "removable edges 1" in line and "min without them)" in line
    plain = run(PLAN_TOOLS, "schedule", "--plan", two(tmp_path, name="p2.md")).out
    assert "removable edges 0" in plain and "without them" not in plain
    assert "shape" in json.loads(run(PLAN_TOOLS, "schedule", "--plan", two(tmp_path, name="p3.md"), "--json").out)


# ---- #831: prune keeps the edge to a consumer the run's Wave 0 record never stubbed ----
def stub_record(p, body):
    f = wave0.sl_dir(str(p)) / "briefs" / "wave0.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")


def stubbed(p):
    return wave0.stubbed_ids(plan_tools.Plan.load(str(p)), plan_tools.stable_root(str(p)))


@pytest.mark.parametrize("body,ids_,pruned", [
    (None, {"T1"}, None),
    ({"id": "T0", "synthetic": True, "title": "Wave 0 skeleton", "owns": [], "stubs": [], "wait": []}, set(), "pruned: no removable edges"),
    ({"id": "T0", "synthetic": True, "title": "Wave 0 skeleton", "owns": [], "stubs": ["src/pkg/t1.py"], "wait": []}, {"T1"}, "pruned: T1->T2"),
    ({"id": "T0"}, {"T1"}, None), ("{not json", {"T1"}, None),
])
def test_wave0_record_stubs(tmp_path, body, ids_, pruned):
    p = shape_plan(tmp_path, [shape_task("T1", PARSE, eg=[EG]), shape_task("T2", None, PARSE)], [("T1", "T2")])
    if body is not None:
        stub_record(p, body)
    assert stubbed(p) == ids_
    if pruned:
        assert run(PLAN_TOOLS, "prune", "--plan", p, cwd=tmp_path).out.strip() == pruned


# ---- instantiation optimizations: in-process taskgraph and incidents, dispatch, multi-task commit_task, the sl interpreter cache ----
def read_log(path):
    p = Path(path)
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_next_tasks_in_process_matches_launcher_route(tmp_path):
    r = spawn_free_run("next_tasks", "--plan", RUN_PLAN)
    assert r.returncode == 0 and r.stdout.split() == ["T2", "T5", "T4", "T1"], r.stderr
    assert spawn_free_run("next_tasks", "--plan", RUN_PLAN, "--committed", "T1,T2").stdout.split() == ["T5", "T3", "T4"]
    a = next_tasks.taskgraph_full(RUN_PLAN)
    assert a is next_tasks.taskgraph_full(RUN_PLAN)  # one parse per process
    assert a["graph"]["T3"] == ["T1", "T2"] and sorted(a["seams"]) == ["T1↔T3", "T2↔T3", "T3↔T6"]
    bad = tmp_path / "plan.md"
    bad.write_text(RUN_PLAN.read_text(encoding="utf-8").replace("T3 --> T6", "T3 --> T9"), encoding="utf-8")
    r = spawn_free_run("next_tasks", "--plan", bad)
    assert r.returncode == 2 and "taskgraph failed" in r.stderr and "T9" in r.stderr


def test_incident_append_batches_and_validates(tmp_path):
    log = tmp_path / "i.jsonl"
    incident.append(log, [incident.make_entry("a.py", 1, "x" * 300, agent="t", kind="flaky"), incident.make_entry("b.py", 0, "ok", kind="verified")])
    rows = read_log(log)
    assert [r["file"] for r in rows] == ["a.py", "b.py"] and len(rows[0]["context"]) == 200 and rows[0]["context"].endswith("…")
    with pytest.raises(ValueError):
        incident.make_entry("a.py", 1, "c", kind="nope")
    with pytest.raises(ValueError):
        incident.make_entry("a.py", -1, "c")


def test_add_incidents_skips_only_the_bad_item(tmp_path, capsys, monkeypatch):
    log = tmp_path / "i.jsonl"
    monkeypatch.delenv("SUPERLITE_SL", raising=False)
    next_tasks.add_incidents(log, [("a.py", 1, "ok", "test-failure", "run_tests", "open"), ("", 2, "no file", "test-failure", "run_tests", "open"),
                                   ("c.py", None, "no line", "test-failure", "run_tests", None), ("d.py", 0, "fine", "verified", "run_tests", None)])
    assert [r["file"] for r in read_log(log)] == ["a.py", "d.py"]
    assert capsys.readouterr().err.count("warning: incident not logged") == 2


def isolated_plan(tmp_path):
    """Copy of the run_plan fixture outside any git toplevel, so the checkout's own .superlite never leaks into dispatch."""
    d = tmp_path / "plan_copy"
    if not d.exists():
        shutil.copytree(RUN_PLAN.parent, d)
    return d / "plan.md"


def sf_dispatch(tmp_path, agents, *extra, ledger=None):
    pool = tmp_path / "pool.json"
    pool.write_text(json.dumps({"plan": str(isolated_plan(tmp_path)), "agents": agents}), encoding="utf-8")
    r = spawn_free_run("dispatch", "--pool", pool, "--ledger", ledger or tmp_path / "progress.md", *extra)
    assert r.returncode == 0, r.stderr
    return [[x, d.split(" tier=")[0]] for x, d in (ln.split(" ", 1) for ln in r.stdout.splitlines())], r.stderr


def test_dispatch_never_gives_one_agent_two_tasks(tmp_path):
    # a1 read src/b.py (T2, +3 file +1 pkg) and pkg/f.py (T5, +3 +1): it wins T2 first (longest), then T5 must not go to a1 again
    lines, _ = sf_dispatch(tmp_path, [{"id": "a1", "tasks": [], "files": ["src/b.py", "pkg/f.py"]}], "--batch", "1")
    assert lines[0] == ["T2", "agent=a1"] and dict(lines)["T5"] == "fresh"


def test_dispatch_tie_takes_first_least_context_and_evicts(tmp_path):
    agents = [{"id": "b1", "tasks": ["T1"], "context_k": 20}, {"id": "b2", "tasks": ["T2"], "context_k": 20},
              {"id": "old", "tasks": [], "idle_min": 99}, {"id": "busy", "tasks": [], "busy": True, "current": "T4"}]
    lines, err = sf_dispatch(tmp_path, agents, "--committed", "T1,T2", "--batch", "1")
    d = dict(lines)
    assert "T4" not in d and d["T3"] == "agent=b1"  # T4 runs per the busy agent's `current`; both built a dependency, equal context: first (#1949)
    assert "evict=old idle over 50 min" in err and "evict=busy" not in err


def test_dispatch_reads_committed_from_ledger(tmp_path):
    led = tmp_path / "progress.md"
    led.write_text("# Progress ledger\n\n- commit T1 abcdef1234 parser\n- commit T2 1234abcdef lexer\n", encoding="utf-8")
    lines, _ = sf_dispatch(tmp_path, [], "--batch", "1", ledger=led)
    assert [t for t, _ in lines] == ["T5", "T3", "T4"] and all(d == "fresh" for _, d in lines)


def test_dispatch_depends_only_on_the_copied_plans_superlite(tmp_path):
    assert "T0" not in [t for t, _ in sf_dispatch(tmp_path, [])[0]]
    briefs_ = isolated_plan(tmp_path).parent / ".superlite" / "briefs"
    briefs_.mkdir(parents=True)
    (briefs_ / "wave0.json").write_text(json.dumps({"id": "T0", "synthetic": True, "title": "Wave 0 skeleton", "owns": ["package.json"]}), encoding="utf-8")
    assert "T0" in [t for t, _ in sf_dispatch(tmp_path, [])[0]]


def test_dispatch_keeps_failed_task_running_and_reserves_tie_winners(tmp_path):
    # a1 reported T2 FAILED: busy is false, but `current` stays until T2 is committed
    a1 = {"id": "a1", "tasks": [], "files": ["src/b.py"], "current": "T2"}
    d = dict(sf_dispatch(tmp_path, [a1, {"id": "a2", "tasks": [], "files": ["pkg/f.py"]}], "--batch", "1")[0])
    assert "T2" not in d and d["T5"] == "agent=a2" and all("a1" not in v for v in d.values())
    # T2 (longest) ties b1/b2 on the package point and takes b1 (equal context: first); b2 stays free for one other task (#1949)
    d = dict(sf_dispatch(tmp_path, [{"id": "b1", "tasks": [], "files": ["src/x.py"]}, {"id": "b2", "tasks": [], "files": ["src/y.py"]}], "--batch", "1")[0])
    assert d["T2"] == "agent=b1" and d["T5"] == "fresh" and list(d.values()).count("agent=b2") == 1


def sf_repo(tmp_path):
    repo_ = tmp_path / "repo"
    repo_.mkdir()
    spawn_free_git(repo_, "init", "-q")
    spawn_free_git(repo_, "config", "user.name", "Test")
    spawn_free_git(repo_, "config", "user.email", "test@example.com")
    spawn_free_git(repo_, "config", "commit.gpgsign", "false")
    shutil.copy(RUN_PLAN, repo_ / "plan.md")
    (repo_ / "README.md").write_text("base\n")
    spawn_free_git(repo_, "add", "-A")
    spawn_free_git(repo_, "commit", "-q", "-m", "base")
    return repo_


def test_commit_several_tasks_in_one_call_then_dispatch(tmp_path):
    repo_ = sf_repo(tmp_path)
    spawn_free_write(repo_, "src/a.py", "def parse(text):\n    return text.split()\n")
    spawn_free_write(repo_, "src/b.py", "def lex(text):\n    return list(text)\n")
    r = spawn_free_run("commit_task", "T1", "T2", "--plan", "plan.md", "--dispatch", cwd=repo_)
    assert r.returncode == 0, r.stdout + r.stderr
    out = r.stdout.splitlines()
    assert out[0].startswith("T1 ") and out[1].startswith("T2 ") and out[2] == "next:"
    assert sorted(t for ln in out[3:] for t in ln.split()[0].split(",")) == ["T3", "T4", "T5"]  # lines may be batches
    assert spawn_free_git(repo_, "log", "--format=%s", "-2").splitlines() == ["T2: lexer", "T1: parser"]
    assert spawn_free_git(repo_, "show", "--name-only", "--format=", "HEAD~1") == "src/a.py"


def test_commit_several_reports_each_failure_and_logs_in_process(tmp_path):
    repo_ = sf_repo(tmp_path)
    spawn_free_write(repo_, "src/a.py", "def parse(text):\n    return text.split()\n")
    spawn_free_write(repo_, "src/c.py", "def broken(:\n")
    r = spawn_free_run("commit_task", "T1", "T3", "--plan", "plan.md", cwd=repo_)
    assert r.returncode == 1 and r.stdout.splitlines()[0].startswith("T1 ") and "T3 FAILED" in r.stdout
    rows = read_log(repo_ / ".superlite" / "incidents.jsonl")
    assert rows and rows[0]["file"] == "src/c.py" and rows[0]["agent"] == "commit_task"
    assert "time" in rows[0]  # written by the real incident module, not a spawn


def test_single_task_output_unchanged(tmp_path):
    repo_ = sf_repo(tmp_path)
    spawn_free_write(repo_, "src/a.py", "def parse(text):\n    return text.split()\n")
    r = spawn_free_run("commit_task", "T1", "--plan", "plan.md", cwd=repo_)
    assert r.returncode == 0 and r.stdout.strip() == spawn_free_git(repo_, "rev-parse", "HEAD"), r.stderr


def test_commit_releases_pool_agent_and_dispatch_failure_keeps_commit(tmp_path):
    repo_ = sf_repo(tmp_path)
    spawn_free_write(repo_, "src/a.py", "def parse(text):\n    return text.split()\n")
    pool_path = repo_ / ".superlite" / "pool.json"
    pool_path.parent.mkdir(parents=True, exist_ok=True)
    pool_path.write_text(json.dumps({"agents": [{"id": "a1", "tasks": [], "busy": True, "current": "T1"}]}), encoding="utf-8")
    r = spawn_free_run("commit_task", "T1", "--plan", "plan.md", cwd=repo_)
    assert r.returncode == 0, r.stderr
    ag = json.loads(pool_path.read_text(encoding="utf-8"))["agents"][0]
    assert ag["busy"] is False and "current" not in ag and ag["tasks"] == ["T1"]
    spawn_free_write(repo_, "src/b.py", "def lex(text):\n    return list(text)\n")  # a broken pool after the commit: the exit code stands
    pool_path.write_text("{not json", encoding="utf-8")
    r = spawn_free_run("commit_task", "T2", "--plan", "plan.md", "--dispatch", cwd=repo_)
    assert r.returncode == 0 and "warning: dispatch failed" in r.stderr and "next:" in r.stdout, r.stdout + r.stderr
    assert spawn_free_git(repo_, "log", "--format=%s", "-1") == "T2: lexer"


def sl_bash(tmp_path, env_extra, *args):
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash not available")
    env = {**SPAWN_FREE_ENV, "SUPERLITE_CACHE_DIR": str(tmp_path / "cache"), **env_extra}
    env.pop("SUPERLITE_BASH")
    r = subprocess.run([bash, str(SCRIPTS / "sl"), *args], capture_output=True, text=True, env=env)
    if r.returncode == 3:
        pytest.skip("no Python reachable from bash")
    return r, env


def test_sl_caches_interpreter_and_recovers_from_stale_cache(tmp_path):
    args = ("incident", "summary", "--log", str(tmp_path / "i.jsonl"))
    r, env = sl_bash(tmp_path, {}, *args)
    assert r.returncode == 0, r.stderr
    cache = tmp_path / "cache" / "python"
    first = cache.read_text().strip()
    key = f"{env['PATH']}|{os.getcwd()}|{env.get('VIRTUAL_ENV', '')}"
    assert first and first.startswith(key + "\t")
    cache.write_text(f"{key}\t/no/such/python\n")
    r, _ = sl_bash(tmp_path, {}, *args)
    assert r.returncode == 0 and cache.read_text().strip() == first, r.stderr
    # same interpreter, a different PATH: a new key, probed and put on top of the old line
    r, _ = sl_bash(tmp_path, {"PATH": os.environ["PATH"] + os.pathsep + str(tmp_path)}, *args)
    assert r.returncode == 0, r.stderr
    lines = cache.read_text().splitlines()
    key2, exe2 = lines[0].rsplit("\t", 1)
    assert "|" in key2 and key2 != key and exe2 and lines[1].startswith(key + "\t")


def test_sl_python_override(tmp_path):
    args = ("incident", "summary", "--log", str(tmp_path / "i.jsonl"))
    r, _ = sl_bash(tmp_path, {"SUPERLITE_PYTHON": Path(sys.executable).as_posix()}, *args)
    assert r.returncode == 0 and not (tmp_path / "cache" / "python").exists(), r.stderr  # no probe, nothing cached
    r, _ = sl_bash(tmp_path, {"SUPERLITE_PYTHON": str(tmp_path / "no such python.exe")}, *args)
    assert r.returncode == 0 and "not runnable; searching" in r.stderr, r.stderr
    assert "unbound variable" not in sl_bash(tmp_path, {}, "graphify_gate")[0].stderr  # a tool without arguments


def test_start_names_the_unattended_rule():
    t = (REPO / "commands" / "start.md").read_text()
    for s in ("AskUserQuestion is unavailable", "sl orchestrator set ai", "Ruling:", "superlite:brainstorming"):
        assert s in t
    t = (REPO / "skills" / "using-superlite" / "SKILL.md").read_text()
    assert any("new app" in s and "never trivial" in s for s in re.split(r"(?<=[.!?])\s+", t))


# ---- T7: tier reasons on the TIERS line, `**Wave0:** none` header ----
WAVE0 = "wave0"


@pytest.mark.parametrize("ft,tier,planned,gated,note", [
    ({"critical_path": True, "mechanical": True}, "sonnet", "haiku", False, "critical path"),
    ({"critical_path": False, "mechanical": False}, "sonnet", "haiku", False, "not mechanical"),
    ({"critical_path": False, "mechanical": True}, "sonnet", "haiku", True, "history gate"),
    ({"critical_path": True, "mechanical": True}, "haiku", "haiku", False, None),
    ({}, "sonnet", None, False, None),
])
def test_tier_note_reasons(ft, tier, planned, gated, note):
    assert routing.tier_note(ft, tier, planned, gated) == note


def test_lint_prints_planned_tier_reason(tmp_path):
    def t1():
        return task("T1", True, 1.5).replace("**Est. time:**", "**Model:** haiku\n**Est. time:**")
    cp = pt("lint", "--stable", "--plan", routing_plan(tmp_path, [t1()], []), cwd=tmp_path)  # alone: critical path
    assert "T1=sonnet (planned haiku: critical path)" in cp.out, cp.out
    cp = pt("lint", "--stable", "--plan", routing_plan(tmp_path, [t1(), task("T9", False, 6)], [], name="b.md"), cwd=tmp_path)
    assert "T1=haiku" in cp.out and "planned" not in cp.out, cp.out  # T1 has slack: haiku as planned, no reason


def w0(tmp_path, header):
    p = wave0_plan(tmp_path, "**Tech stack:** Python", "x", PY)
    if header:
        p.write_text(p.read_text(encoding="utf-8").replace("**Goal:**", header + "\n**Goal:**", 1), encoding="utf-8")
    return p


def test_wave0_none_no_brief_no_start_first(tmp_path):
    p = w0(tmp_path, "**Wave0:** None")
    assert plan_tools.wave0_off(p) is True
    assert "START FIRST" not in pt("lint", "--stable", "--plan", p, cwd=tmp_path).out
    assert not (tmp_path / ".superlite" / "briefs" / "wave0.md").exists()
    assert plan_tools.wave0_off(w0(tmp_path, "")) is False
    p = tmp_path / "p.md"
    p.write_text("# P\n\n### T1 x\n**Wave0:** none\n", encoding="utf-8")
    assert plan_tools.wave0_off(p) is False  # never read from a task body


def test_wave0_none_dispatch_no_t0(tmp_path):
    p = w0(tmp_path, "**Wave0:** none")
    run(WAVE0, "--plan", p, cwd=tmp_path)  # a brief exists, the header still wins
    ledger = tmp_path / "l.md"
    ledger.write_text("- start\n", encoding="utf-8")
    assert "T0" not in run(DISPATCH, "--plan", p, "--pool", tmp_path / "pool.json", "--ledger", ledger, cwd=tmp_path).out
    assert dispatchmod.skip_t0(ledger, p) is True and dispatchmod.skip_t0(ledger) is False
    f = tmp_path / "r.md"
    f.write_text("- Ruling: skip T0 - x - y\n", encoding="utf-8")
    assert dispatchmod.skip_t0(f, w0(tmp_path, "")) is True


# ---- `sl wave0`: the Wave 0 brief built from the plan alone, language-neutral; T0 in dispatch and commit_task ----
TS = [{"tid": "T1", "title": "slug", "owns": "src/slug.ts, src/slug.test.ts", "produces": "slug.slugify(text: string) -> string"},
      {"tid": "T2", "title": "feed", "owns": "src/feed.ts, src/feed.test.ts", "produces": "feed.build(items: string[]) -> string",
       "extra": "**Consumes:** slug.slugify(text: string) -> string\n"}]


def w0_brief(tmp_path):
    return (tmp_path / ".superlite" / "briefs" / "wave0.md").read_text(encoding="utf-8")


def w0_meta(tmp_path):
    return json.loads((tmp_path / ".superlite" / "briefs" / "wave0.json").read_text(encoding="utf-8"))


def w0_build(tmp_path, stack, notes="x", tasks=PY):
    p = wave0_plan(tmp_path, stack, notes, tasks)
    cp = run(WAVE0, "--plan", p, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    return p, cp


def test_python_plan_brief_uses_plan_facts(tmp_path):
    w0_build(tmp_path, "**Tech stack:** Python 3.12; pytest", "root `pyproject.toml`, pytest testpaths tests")
    b = w0_brief(tmp_path)
    assert "The plan names: Python" in b and "pyproject.toml" in b
    assert 'name: "pkg.slug.slugify"' in b and 'params: ["text: str"]' in b and 'returns: "str"' in b
    assert "pkg.feed.build" not in b  # nobody consumes it: no stub
    assert "tests/test_slug.py" not in b.split("```yaml")[1]  # test files are not stub targets
    assert '"pythonpath"' in b and "neither the repository root nor `src/`" in b
    assert '"$SL" testcmd' in b and "prints null" in b and "never create, change or narrow" in b and "run_tests --full" not in b
    m = w0_meta(tmp_path)
    assert m["stubs"] == ["src/pkg/slug.py"] and m["wait"] == ["T1"]


def test_typescript_plan_brief_has_no_python_assumptions(tmp_path):
    p, _ = w0_build(tmp_path, "**Tech stack:** TypeScript on Node 20; vitest", "package.json scripts: test = vitest run", TS)
    b = w0_brief(tmp_path)
    assert "The plan names: TypeScript, JavaScript" in b
    low = b.replace(str(p), "PLAN").lower()
    for word in ("pytest", "__init__", "raise notimplementederror"):
        assert word not in low
    assert "pyproject.toml" in b and "Do not assume Python" not in b  # pyproject only inside the neutral marker-file list
    assert 'params: ["text: string"]' in b and 'returns: "string"' in b and ".py" not in b.split("## Stub spec")[1]


def test_no_language_plan_says_infer_from_marker_files(tmp_path):
    w0_build(tmp_path, "", "keep it small", [{"tid": "T1", "title": "a", "owns": "lib/a.x", "produces": "a.f(x: int) -> int"}])
    b = w0_brief(tmp_path)
    assert "name no language" in b and "Do not assume Python" in b
    for m in ("package.json", "go.mod", "Cargo.toml", "pyproject.toml", "*.csproj", "Makefile"):
        assert m in b


def test_plan_with_wave0_task_uses_its_block_and_id(tmp_path):
    tasks = [{"tid": "T1", "title": "Wave 0 skeleton", "owns": "package.json, tsconfig.json, src/errors.ts",
              "produces": "errors.AppError(message: string) -> AppError", "extra": "**Kind:** mechanical\n**Model:** haiku\n"}] + [
        dict(t, tid=f"T{i + 2}") for i, t in enumerate(TS)]
    _p, cp = w0_build(tmp_path, "**Tech stack:** TypeScript", "package.json", tasks)
    assert 'description="T1 Wave 0 skeleton"' in cp.out
    b = w0_brief(tmp_path)
    assert "The plan's own Wave 0 task, verbatim" in b and "package.json, tsconfig.json, src/errors.ts" in b
    assert w0_meta(tmp_path)["synthetic"] is False


def test_agent_line_names_haiku_task_and_brief(tmp_path):
    _p, cp = w0_build(tmp_path, "**Tech stack:** Go", "go.mod", TS)
    line = cp.out.splitlines()[0]
    assert line.startswith('Agent(subagent_type="superlite:implementer-haiku", description="T0 Wave 0 skeleton"')
    assert "briefs/wave0.md" in line and "do not reply READY" in line and "/scripts/sl" in line and "SUPERLITE=" not in line
    assert " ms" in cp.out.splitlines()[1]


def test_dispatch_lists_t0_first_until_committed(tmp_path):
    p = wave0_plan(tmp_path, "**Tech stack:** Python", "x", PY)
    args = ("--plan", p, "--pool", tmp_path / "pool.json", "--ledger", tmp_path / "l.md")
    assert "T0" not in run(DISPATCH, *args, cwd=tmp_path).out  # no brief yet
    run(WAVE0, "--plan", p, cwd=tmp_path)
    assert run(DISPATCH, *args, cwd=tmp_path).out.splitlines()[0].startswith("T0 wave0 tier=haiku")
    (tmp_path / "pool.json").write_text(json.dumps({"agents": [{"id": "h", "tasks": ["T0"], "current": "T0", "busy": True}]}), encoding="utf-8")
    assert "T0" not in run(DISPATCH, *args, cwd=tmp_path).out
    (tmp_path / "pool.json").unlink()
    (tmp_path / "l.md").write_text("- commit T0 abcdef1234 skeleton\n", encoding="utf-8")
    assert "T0" not in run(DISPATCH, *args, cwd=tmp_path).out


def test_commit_task_t0_takes_its_files_not_other_tasks(tmp_path):
    rgit(tmp_path, "init", "-q")
    rgit(tmp_path, "config", "user.email", "t@t")
    rgit(tmp_path, "config", "user.name", "t")
    p, _ = w0_build(tmp_path, "**Tech stack:** TypeScript", "x", TS)
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "slug.ts").write_text("// stub\n", encoding="utf-8")
    (tmp_path / "src" / "feed.ts").write_text("// T2 in progress\n", encoding="utf-8")  # another task's file: left alone
    cp = run("commit_task", "T0", "--plan", p, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert sorted(rgit(tmp_path, "show", "--name-only", "--format=", "HEAD").split()) == ["package.json", "src/slug.ts"]


def test_lint_stable_prints_t0_agent_line_and_send_before_edit(tmp_path):
    tasks = PY + [{"tid": "T3", "title": "big", "owns": "src/pkg/big.py", "produces": "pkg.big.f(x: int) -> int", "extra": "**Consumes:** nobody.made(x: int) -> int\n"}]
    p = wave0_plan(tmp_path, "**Tech stack:** Python", "x", tasks)
    lines = run(PLAN_TOOLS, "lint", "--stable", "--plan", p, cwd=tmp_path).out.rstrip().splitlines()
    assert any(ln.startswith('START FIRST (Wave 0 skeleton, T0): Agent(subagent_type="superlite:implementer-haiku"') for ln in lines)
    assert any(ln.startswith("SEND BEFORE ANY PLAN EDIT: T0 T2") and "only then patch T3" in ln for ln in lines)
    assert lines[-1] == "DISPATCH NOW: T2"
    assert "START FIRST" not in run(PLAN_TOOLS, "lint", "--stable", "--plan", p, cwd=tmp_path).out  # printed once


def test_lint_prints_log_line_and_unblocked_line_counts_as_dispatched(tmp_path):
    p = wave0_plan(tmp_path, "**Tech stack:** Python", "x", PY)
    log = [ln for ln in run(PLAN_TOOLS, "lint", "--stable", "--plan", p, cwd=tmp_path).out.splitlines() if ln.startswith("THEN LOG")]
    assert log and 'unblocked: dispatched T0 T2 at $(date +%H:%M:%S); waiting on fixes: none' in log[0]
    (tmp_path / ".superlite" / "progress.md").write_text("- unblocked: dispatched T0 T2 at 10:00:00; waiting on fixes: none\n", encoding="utf-8")
    assert run(PLAN_TOOLS, "lint", "--stable", "--plan", p, cwd=tmp_path).out.rstrip().splitlines()[-1] == "DISPATCH NOW: none"


def test_stub_owner_held_until_t0(tmp_path):
    p = wave0_plan(tmp_path, "**Tech stack:** Python", "x", PY)
    lines = run(PLAN_TOOLS, "lint", "--stable", "--plan", p, cwd=tmp_path).out.rstrip().splitlines()
    assert any(ln.startswith("SEND BEFORE ANY PLAN EDIT: T0 T2") or ln.startswith("THEN LOG") for ln in lines)
    assert any(ln.startswith("WAIT FOR T0: T1 (they hold T0's stub files; dispatch offers them once commit_task T0 succeeds or the ledger has - Ruling: skip T0)")
               for ln in lines)
    assert lines[-1] == "DISPATCH NOW: T2"
    args = ("--plan", p, "--pool", tmp_path / "pool.json", "--ledger", tmp_path / ".superlite" / "progress.md")
    out = run(DISPATCH, *args, cwd=tmp_path).out.splitlines()
    assert any(ln.startswith("T0 ") for ln in out) and not any(ln.startswith("T1 ") for ln in out)
    (tmp_path / ".superlite" / "progress.md").write_text("- commit T0 abcdef1234 skeleton\n", encoding="utf-8")
    again = run(PLAN_TOOLS, "lint", "--stable", "--plan", p, cwd=tmp_path).out
    assert "WAIT FOR" not in again and "T1" in again.rstrip().splitlines()[-1]
    assert any(ln.startswith("T1 ") for ln in run(DISPATCH, *args, cwd=tmp_path).out.splitlines())


def test_no_consumed_produces_records_empty(tmp_path):
    w0_build(tmp_path, "**Tech stack:** Python 3.12", "x",
             [dict(PY[0]), {"tid": "T2", "title": "feed", "owns": "src/pkg/feed.py", "produces": "pkg.feed.build(items: list[str]) -> str"}])
    m = w0_meta(tmp_path)
    assert m["stubs"] == [] and m["wait"] == []


# ---- wave0 gate: stub owners wait until T0 commits (ledger, committed set, skip ruling) ----
W0_WAIT = {"id": "T0", "wait": ["T1", "T3"]}


def gate_setup(tmp_path, wave0_=None, ledger="", stable=None):
    sd_ = tmp_path / ".superlite"
    (sd_ / "briefs").mkdir(parents=True)
    if wave0_ is not None:
        (sd_ / "briefs" / "wave0.json").write_text(wave0_ if isinstance(wave0_, str) else json.dumps(wave0_))
    (sd_ / "progress.md").write_text(ledger)
    if stable is not None:
        (sd_ / "stable.json").write_text(json.dumps({"stable": stable}))
    (tmp_path / "plan.md").write_text("# plan\n")
    return sd_


@pytest.mark.parametrize("wave0_,ledger,committed,expect", [
    (W0_WAIT, "", None, {"T1", "T3"}),
    (W0_WAIT, "- commit T0 abcdef1234 skeleton\n", None, set()),
    (W0_WAIT, "- Ruling: skip T0 - not needed\n", None, set()),
    (W0_WAIT, "- Ruling: skip T01 - other\n", None, {"T1", "T3"}),  # a longer id does not release
    (None, "", None, set()), ("{not json", "", None, set()), ({"id": "T0", "wait": "T1"}, "", None, set()),
    ({"id": "T1", "wait": ["T2"]}, "- commit T0 abcdef1234 x\n", None, {"T2"}),
    ({"id": "T1", "wait": ["T2"]}, "- commit T1 abcdef1234 x\n", None, set()),
    (W0_WAIT, "", {"T0"}, set()), (W0_WAIT, "", {"T2"}, {"T1", "T3"}),
    ({"id": "T1", "wait": ["T2"]}, "", ["T0"], {"T2"}), ({"id": "T1", "wait": ["T2"]}, "", ["T1"], set()),
])
def test_wave0_waiting(tmp_path, wave0_, ledger, committed, expect):
    sd_ = gate_setup(tmp_path, wave0_, ledger)
    assert (next_tasks.wave0_waiting(sd_, committed) if committed is not None else next_tasks.wave0_waiting(sd_)) == expect


def test_stable_filter_subtracts_waiting(tmp_path):
    sd_ = gate_setup(tmp_path, W0_WAIT, stable=["T1", "T2", "T3"])
    plan = str(tmp_path / "plan.md")
    assert next_tasks.stable_filter(plan) == {"T2"} and next_tasks.stable_filter(plan, {"T0"}) == {"T1", "T2", "T3"}
    (sd_ / "progress.md").write_text("- commit T0 abcdef1234 x\n")
    assert next_tasks.stable_filter(plan) == {"T1", "T2", "T3"}


def test_cli_committed_t0_offers_stub_owner(tmp_path):
    gate_setup(tmp_path, {"id": "T0", "wait": ["T1"]}, stable=["T1", "T2"])
    p = wave0_plan(tmp_path, "**Tech stack:** Python", "x", PY)
    assert run("next_tasks", "--plan", p, "--committed", "T0", cwd=tmp_path).out.split() == ["T1"]
    assert run("next_tasks", "--plan", p, cwd=tmp_path).out.strip() == ""


# ---- wave0: the resolved language is named alone; existing files get no stub; raw items are marked no_stub ----
def w0_section(tmp_path):
    return w0_brief(tmp_path).split("## Language and layout")[1].split("\n## ")[0]


def w0_yaml(tmp_path):
    return w0_brief(tmp_path).split("```yaml")[1].split("```")[0]


@pytest.mark.parametrize("setup_,stack,has,lacks", [
    ("swift", "**Tech stack:** Swift 6; a TypeScript dashboard in web/app.ts and a .NET bridge", ["The project's language: Swift"], ["TypeScript", "C#"]),
    ("kotlin", "**Tech stack:** Python 3.12", ["The project's language: Kotlin"], []),
    (None, "**Tech stack:** Swift 6, SwiftUI", ["The plan names: Swift"], []),
    (None, "**Tech stack:** Python; docs at example.net", ["Python"], ["C#"]),  # a host name is not C#
])
def test_wave0_language(tmp_path, setup_, stack, has, lacks):
    if setup_ == "swift":
        (tmp_path / "Package.swift").write_text("// swift\n", encoding="utf-8")
    elif setup_ == "kotlin":
        (tmp_path / ".superlite").mkdir()
        (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "kotlin", "test": "gradle test"}), encoding="utf-8")
    w0_build(tmp_path, stack, "none")
    s = w0_section(tmp_path)
    assert all(h in s for h in has) and not any(x in s for x in lacks), s


def test_existing_file_gets_no_stub(tmp_path):
    f = tmp_path / "src/pkg/slug.py"
    f.parent.mkdir(parents=True)
    f.write_text("def slugify(text): ...\n", encoding="utf-8")
    w0_build(tmp_path, "**Tech stack:** Python", "none")
    m = w0_meta(tmp_path)
    assert m["stubs"] == [] and m["wait"] == [] and "id: T1" not in w0_yaml(tmp_path)


def raw_plan(tmp_path, t1_produces):
    t1 = {"tid": "T1", "title": "slug", "owns": "src/pkg/slug.py, tests/test_slug.py", "produces": t1_produces}
    t2 = {"tid": "T2", "title": "feed", "owns": "src/pkg/feed.py", "produces": "pkg.feed.build(items: list[str]) -> str", "extra": "**Consumes:** " + t1_produces + "\n"}
    w0_build(tmp_path, "**Tech stack:** Python", "none", [t1, t2])


def test_raw_items(tmp_path):
    (tmp_path / "a").mkdir()
    raw_plan(tmp_path / "a", "pkg.slug.slugify(text: str) -> str · `pkg.slug.SLUG_MAX`")
    y = w0_yaml(tmp_path / "a")
    assert 'name: "pkg.slug.slugify"' in y and '{no_stub: "`pkg.slug.SLUG_MAX`"}' in y and "raw:" not in y
    raw_plan(tmp_path, "`pkg.slug.SLUG_MAX`")  # only raw items: no entry
    m = w0_meta(tmp_path)
    assert m["stubs"] == [] and m["wait"] == []
