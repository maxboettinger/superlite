"""The bench/ measurement tools: mechanical A/B, routing evidence, predict calibration and the shape audit."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from bench import history_import, predict_calibration as pc, report_mechanical, routing_evidence as re_
from bench.mechanical_ab import harness, mechanical, mechanical as taskmetrics
from bench.predict_calibration import bsa
from bench.reviewer_eval_live import mechanical_ab as ab


# --- from test_mechanical.py ----------------------------------------------------------------------------------
# Mechanical-task metrics (bench/taskmetrics.py, report_mechanical.py) from synthetic streams and plans:
# no network, no agents.

ROOT = Path(__file__).resolve().parents[2]

PLAN = """# Plan

## Task graph

```mermaid
flowchart LR
  T1[a] --> T3[c]
  T2[b] --> T3
  %% taskgraph
  T1 --> T3
  T2 --> T3
```

### T1 alpha
**Owns:** src/a.py
**Components:** 1
**LOC owned:** 80
**Tests:** fast
**Model:** haiku
**Kind:** mechanical

### T2 beta
**Owns:** src/b.py
**Components:** 1
**LOC owned:** 200
**Tests:** fast
**Model:** sonnet

### T3 gamma
**Owns:** src/c.py
**Components:** 2
**LOC owned:** 300
**Tests:** fast
**Model:** sonnet
"""

T0 = 1_000_000.0


def stamp(sec):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(T0 + sec, timezone.utc).isoformat().replace("+00:00", "Z")


class Stream:
    def __init__(self):
        self.ev, self.n = [], 0

    def agent(self, aid, desc, sub, prompt, start, end, model, status="DONE", tools=2, out=100, note=True, text=None):
        tuid = f"toolu_{aid}"
        self.ev.append({"type": "assistant", "timestamp": stamp(start), "message": {"id": f"c{aid}", "content": [
            {"type": "tool_use", "id": tuid, "name": "Agent", "input": {"description": desc, "subagent_type": sub}}]}})
        self.ev.append({"type": "system", "subtype": "task_started", "task_id": aid, "tool_use_id": tuid,
                        "description": desc, "subagent_type": sub, "prompt": prompt, "task_type": "local_agent"})
        for i in range(tools):
            self.n += 1
            self.ev.append({"type": "assistant", "parent_tool_use_id": tuid,
                            "timestamp": stamp(start + (end - start) * (i + 1) / (tools + 1)),
                            "message": {"id": f"m{self.n}", "model": f"claude-{model}-5-5",
                                        "content": [{"type": "tool_use", "id": f"u{self.n}", "name": "Bash", "input": {"command": "x"}}],
                                        "usage": {"input_tokens": 10, "output_tokens": out, "cache_read_input_tokens": 1000,
                                                  "cache_creation_input_tokens": 500,
                                                  "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 500}}}})
        self.ev.append({"type": "assistant", "parent_tool_use_id": tuid, "timestamp": stamp(end),
                        "message": {"id": f"f{aid}", "model": f"claude-{model}-5-5", "content": [{"type": "text", "text": f"Status: {status}"}],
                                    "usage": {"input_tokens": 1, "output_tokens": 5}}})
        if note:
            self.ev.append({"type": "system", "subtype": "task_notification", "task_id": aid, "tool_use_id": tuid, "status": "completed",
                            "handback_report": {"text": text or f"Status: {status}"}})


def run(tmp_path, t1_end=60.0, t2_end=100.0, t1_status="DONE", fix=False, kind_miss=False, text=None):
    plans = tmp_path / "docs" / "plans"
    plans.mkdir(parents=True)
    (plans / "p.md").write_text(PLAN, encoding="utf-8")
    s = Stream()
    s.agent("a1", "Implementer A (T1)", "superlite:implementer-haiku", "Task T1 alpha", 10, t1_end, "haiku", t1_status, tools=4, text=text)
    s.agent("a2", "Implementer B (T2)", "superlite:implementer", "Task T2 beta", 10, t2_end, "sonnet", tools=6)
    end1 = t1_end
    if fix:
        s.agent("f1", "Fix T1 alpha", "superlite:fixer-sonnet", "Fix finding F-T1-1 in src/a.py", t1_end + 1, t1_end + 21, "sonnet")
        end1 = t1_end + 21
    if kind_miss:
        sl = tmp_path / ".superlite"
        sl.mkdir()
        (sl / "incidents.jsonl").write_text(json.dumps({"kind": "assumption", "context": "kind-miss T1 red tests"}) + "\n")
    s.agent("a3", "Implementer C (T3)", "superlite:implementer", "Task T3 gamma", max(end1, t2_end) + 2, max(end1, t2_end) + 42, "sonnet")
    d = harness.dispatch_stats(s.ev, tmp_path)["dispatches"]
    tasks, block = harness.mechanical_score(tmp_path, s.ev, d)
    return {t["task"]: t for t in tasks}, block


def test_haiku_first_time_pass_tokens_cost_and_tools(tmp_path):
    t, block = run(tmp_path)
    h = t["T1"]
    assert h["model"] == "haiku" and h["kind"] == "mechanical" and h["dispatches"] == 1
    assert (h["start_s"], h["end_s"], h["duration_s"]) == (0.0, 50.0, 50.0)  # times are relative to the first event
    assert h["tool_calls"] == 4 and h["status"] == "DONE" and h["first_time_pass"] is True
    assert h["tokens"]["in"] == 4 * 10 + 1 and h["tokens"]["cache_read"] == 4000 and h["tokens"]["cache_write_1h"] == 2000
    haiku = harness.PRICES["haiku"]
    assert abs(h["cost_usd"] - (41 * haiku[0] + h["tokens"]["out"] * haiku[1] + 4000 * haiku[4] + 2000 * haiku[3])) < 1e-6
    assert h["rework_s"] == 0 and h["rework_cost"] == 0
    assert block["haiku"]["first_time_pass_rate"] == 1.0
    assert block["by_kind"]["mechanical"] == {"tasks": 1, "loc": 80, "task_share": 0.333, "loc_share": 0.138}
    assert block["plan_tasks"] == 3 and block["plan_mechanical"] == 1


def test_rework_by_fixer_and_kind_miss_incident(tmp_path):
    t, block = run(tmp_path, t1_status="NEEDS_CONTEXT", fix=True, kind_miss=True,
                   text="Status: NEEDS_CONTEXT\nThe spec for a() is ambiguous.")
    h = t["T1"]
    assert h["first_time_pass"] is False and h["rework_dispatches"] == 1 and h["kind_miss_incidents"] == 1
    assert h["rework_s"] == 20.0 and h["rework_cost"] > 0
    assert h["status"] == "NEEDS_CONTEXT" and "ambiguous" in h["status_reason"]
    assert block["haiku"]["needs_context_or_blocked"] == 1 and "T1" in block["haiku"]["stuck_reasons"]
    assert block["haiku"]["rework_cost_usd"] == round(h["rework_cost"], 4)


def test_kind_miss_alone_defeats_first_time_pass(tmp_path):
    t, _ = run(tmp_path, kind_miss=True)
    assert t["T1"]["first_time_pass"] is False and t["T1"]["rework_dispatches"] == 0


def test_critical_path_slack_lag_and_counterfactual(tmp_path):
    # T1 (Haiku) ends at 60, T2 at 100: T1 is off the critical path with 42 s slack
    t, block = run(tmp_path)
    assert t["T1"]["on_critical_path"] is False and t["T2"]["on_critical_path"] is True
    assert t["T1"]["slack_s"] == 40.0 and t["T2"]["slack_s"] == 0.0
    assert t["T3"]["start_lag_s"] == 2.0 and t["T3"]["on_critical_path"] is True
    cf = block["counterfactual_sonnet"]
    assert cf["LABEL"].startswith("COUNTERFACTUAL ESTIMATE") and cf["off_critical_path_tasks"] == ["T1"]
    assert cf["haiku_saves_cost_usd"] > 0 and cf["sum_task_time_saved_s"] > 0
    assert cf["critical_path_saved_s"] == 0.0  # slack absorbs the slower Sonnet run
    # T1 now finishes last: the same saving moves the run end
    t2, block2 = run(tmp_path / "b", t1_end=100.0, t2_end=60.0)
    assert t2["T1"]["on_critical_path"] is True and t2["T2"]["on_critical_path"] is False
    assert block2["counterfactual_sonnet"]["critical_path_saved_s"] > 0


def test_run_without_haiku_says_so(tmp_path):
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    (tmp_path / "docs" / "plans" / "p.md").write_text(PLAN.replace("**Model:** haiku", "**Model:** sonnet"), encoding="utf-8")
    s = Stream()
    s.agent("a2", "Implementer B (T2)", "superlite:implementer", "Task T2 beta", 10, 50, "sonnet")
    tasks, block = harness.mechanical_score(tmp_path, s.ev, harness.dispatch_stats(s.ev, tmp_path)["dispatches"])
    assert block["haiku"] is None and block["note"] == "no Haiku tasks in this run"
    assert block["by_model"]["sonnet"]["tasks"] == 1 and block["tasks_built"] == 1


def test_report_rows_and_summary(tmp_path):
    t, block = run(tmp_path)
    p = tmp_path / "score.json"
    p.write_text(json.dumps({"run": "r1", "tasks": list(t.values()), "mechanical": block}), encoding="utf-8")
    q = tmp_path / "none.json"
    q.write_text(json.dumps({"run": "r2", "tasks": [], "mechanical": {"tasks_built": 0, "haiku": None, "note": "no Haiku tasks in this run"}}))
    runs = report_mechanical.load([str(p), str(q)])
    text = report_mechanical.render(runs)
    assert "r1" in text and "no Haiku tasks in this run" in text and "COUNTERFACTUAL ESTIMATE" in text
    s = report_mechanical.summary(runs)
    assert s["runs"] == 2 and s["runs_with_haiku"] == 1 and s["first_time_pass_rate"] == 1.0


def test_pool_honesty_violations_and_tier_source(tmp_path):
    plans = tmp_path / "docs" / "plans"
    plans.mkdir(parents=True)
    (plans / "p.md").write_text(PLAN, encoding="utf-8")
    s = Stream()
    s.agent("a1", "Implementer A (T1)", "superlite:implementer", "Task T1 alpha", 10, 50, "sonnet")    # mechanical on Sonnet
    s.agent("a2", "Implementer B (T2)", "superlite:implementer-haiku", "Task T2 beta", 10, 50, "haiku")  # design on Haiku
    s.agent("a3", "Implementer C (T3)", "superlite:implementer-haiku", "Task T3 gamma tier=sonnet", 60, 90, "haiku")
    tasks, block = harness.mechanical_score(tmp_path, s.ev, harness.dispatch_stats(s.ev, tmp_path)["dispatches"])
    t = {x["task"]: x for x in tasks}
    assert (t["T1"]["tier_planned"], t["T1"]["agent_model_used"], t["T1"]["pool_violation"]) == ("haiku", "sonnet", True)
    assert (t["T2"]["tier_planned"], t["T2"]["pool_violation"]) == ("sonnet", True)
    assert t["T3"]["tier_source"] == "dispatch" and t["T3"]["pool_violation"] is True
    assert block["pool"]["pool_violations"] == 3 and block["pool"]["haiku_agents"] == 2
    assert "haiku" in block["pool"]["start_lag_s_by_model"]


def test_planned_tier_rules_table():
    plan = __import__("superlite.workflow.plan_tools", fromlist=["Plan"]).Plan(PLAN)
    rules = {"table": [{"when": {"loc_max": 100, "tests": "fast", "kind_mechanical": True}, "tier": "haiku"}]}
    assert mechanical.planned_tier(plan.by_id["T1"], "", rules, "mechanical") == ("haiku", "rules")
    assert mechanical.planned_tier(plan.by_id["T2"], "", rules, "design") == ("sonnet", "kind")


def test_haiku_on_critical_path_violation(tmp_path):
    # T1 (Haiku, mechanical) finishes last among T1/T2, so it is on the critical path
    t, block = run(tmp_path, t1_end=100.0, t2_end=60.0)
    assert t["T1"]["on_critical_path"] is True and t["T1"]["haiku_on_critical_path"] is True and t["T1"]["pool_violation"] is True
    assert block["pool"]["haiku_on_critical_path"] == 1 and block["pool"]["haiku_on_critical_path_tasks"] == ["T1"]
    t2, block2 = run(tmp_path / "b")  # off the critical path
    assert t2["T1"]["haiku_on_critical_path"] is False and block2["pool"]["haiku_on_critical_path"] == 0


def test_slack_stats_and_money_left():
    from bench import routing_evidence as r
    def smp(run, crit, slack, model="sonnet", cost=0.2):
        return {"source": "run", "run": run, "task": "T", "model": model, "kind": "mechanical", "lint_reasons": [], "critical": crit,
                "slack_s": slack, "cost_usd": cost}
    ss = [smp("a", False, 200.0), smp("a", False, 30.0), smp("a", True, 0.0), smp("a", False, 0.0)]
    st = r.slack_stats(ss, {"median_s": 100.0}, 7.0)
    p = st["proxy_all_tasks"]["pooled"]
    assert p["n"] == 4 and p["slack>0s"] == 0.5 and p["slack>60s"] == 0.25 and st["slack_needed_to_absorb_miss_s"] == 107.0
    ms = r.min_slack(st)
    assert ms["min_slack_s"] == 120 and ms["pass_only_alternative_s"] == 15
    left = r.money_left(ss, 120, 0.1)  # critical + slack<120 tasks are excluded: 3 of 4
    assert left["excluded_tasks"] == 3 and left["money_left_on_table_usd"] == round(3 * 0.18, 4)


# --- from test_mechanical_ab.py -------------------------------------------------------------------------------
# mechanical_ab.py without live agents: task selection, brief, copy + scoring on a tiny repo, aggregation.

PLAN_MECHANICAL = """# Plan

## Task graph

```mermaid
flowchart LR
  T1[add] --> T2[mul]
  %% taskgraph
  T1 --> T2
```

### T1 add
**Owns:** src/m/add.py, tests/test_add.py
**Components:** 1
**LOC owned:** 5
**Tests:** fast
**Model:** haiku
**Kind:** mechanical

### T2 mul
**Owns:** src/m/mul.py, tests/test_mul.py
**Components:** 1
**LOC owned:** 5
**Tests:** fast
"""


def git(cwd, *a):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, check=True, capture_output=True)


def make_repo(tmp):
    repo = tmp / "run"
    (repo / "docs" / "plans").mkdir(parents=True)
    (repo / "src" / "m").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "docs" / "plans" / "p.md").write_text(PLAN_MECHANICAL, encoding="utf-8")
    (repo / "src" / "m" / "add.py").write_text("def add(a, b):\n    raise NotImplementedError('T1')\n")
    (repo / "tests" / "test_add.py").write_text("")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "Wave 0: skeleton")
    hidden = tmp / "hidden"
    hidden.mkdir()
    (hidden / "test_add.py").write_text("from m.add import add\n\ndef test_add():\n    assert add(1, 2) == 3\n")
    return repo, hidden


def test_selection_brief_and_commit(tmp_path):
    repo, _ = make_repo(tmp_path)
    plan = harness._run_plan(repo)
    tasks, why = ab.pick_tasks(plan, None)
    assert [t.id for t in tasks] == ["T1"] and "Kind: mechanical" in why
    assert [t.id for t in ab.pick_tasks(plan, ["T2"])[0]] == ["T2"]
    assert ab.owned_tests(tasks[0]) == ["tests/test_add.py"]
    assert "Owns: src/m/add.py, tests/test_add.py" in ab.brief_for(tasks[0], repo) and "do not reply READY" in ab.brief_for(tasks[0], repo)
    assert len(ab.stub_commit(repo, None)) == 40


def test_copy_and_scoring_stub_fails_then_solution_passes(tmp_path, monkeypatch):
    monkeypatch.setattr(ab, "PYTEST", [sys.executable, "-m", "pytest"])
    repo, hidden = make_repo(tmp_path)
    task = harness._run_plan(repo).by_id["T1"]
    verify = f'"{sys.executable}" -m pytest {{tests}} -q -p no:cacheprovider'
    dest = tmp_path / "copy"
    ab.prepare(repo, ab.stub_commit(repo, None), dest, "")
    red = ab.score(dest, task, verify, hidden)
    assert red["hidden_total"] == 1 and red["hidden_passed"] == 0 and red["hidden_failed"]
    (dest / "src" / "m" / "add.py").write_text("def add(a, b):\n    return a + b\n")
    (dest / "tests" / "test_add.py").write_text("import sys\nsys.path.insert(0, 'src')\nfrom m.add import add\n\ndef test_a():\n    assert add(2, 2) == 4\n")
    ok = ab.score(dest, task, verify, hidden)
    assert ok["own_ok"] and ok["hidden_passed"] == ok["hidden_total"] == 1 and ok["out_of_scope"] == []
    (dest / "src" / "m" / "other.py").write_text("x = 1\n")
    assert ab.score(dest, task, verify, hidden)["out_of_scope"] == ["src/m/other.py"]
    assert not (dest / "hidden_tests").exists()


def test_fail_reason_and_aggregate():
    base = {"task": "T1", "rep": 1, "model": "haiku", "own_ok": True, "tokens": {"in": 1, "out": 10, "cache_read": 5, "cache_write": 0}}
    runs = [dict(base, passed=True, fail_reason=None, duration_s=10.0, cost_usd=0.01, tool_calls=4),
            dict(base, rep=2, passed=False, timed_out=True, duration_s=300.0, cost_usd=0.05, tool_calls=30,
                 fail_reason=ab.fail_reason({"timed_out": True})),
            dict(base, model="sonnet", passed=True, fail_reason=None, duration_s=40.0, cost_usd=0.2, tool_calls=6)]
    rows = ab.aggregate(runs)
    h = next(r for r in rows if r["model"] == "haiku")
    assert h["passed"] == 1 and h["runs"] == 2 and h["median_s"] == 155.0 and h["failures"] == ["#2: timeout"]
    assert ab.fail_reason({"status": "NEEDS_CONTEXT", "reply": "unclear"}).startswith("NEEDS_CONTEXT")
    assert ab.fail_reason({"own_ok": False, "own_tail": "1 failed"}) == "own tests red: 1 failed"
    assert "T1" in ab.render(rows, 0.26, 2.0) and "Total spend $0.26" in ab.render(rows, 0.26, 2.0)


# --- from test_build_shape_audit.py ---------------------------------------------------------------------------
# build_shape_audit on a fixture plan: edge classes, pruning, the what-if schedule, ruling counts.

PLAN_BUILD = """# Plan

## Task graph

```mermaid
flowchart LR
  A[a] --> B[b]
  %% taskgraph
  T1 --> T2
  T1 --> T3
  T1 --> T4
  T5 --> T6
```

### T1 core
**Owns:** src/core/a.py, tests/core/test_a.py
**Components:** 1
**LOC owned:** 100
**Tests:** fast
**Produces:** core.a.load(path: str) -> str · core.a.dump(x: str) -> None

### T2 uses names that have Produces lines
**Owns:** src/util/b.py
**Components:** 1
**LOC owned:** 100
**Tests:** fast
**Consumes:** core.a.load(path: str) -> str (T1)

### T3 uses a name nobody produced
**Owns:** src/util/c.py
**Components:** 1
**LOC owned:** 100
**Tests:** fast
**Consumes:** core.a.parse(x: str) -> int (T1)

### T4 docs after code
**Owns:** docs/guide.md
**Components:** 1
**LOC owned:** 20
**Tests:** fast

### T5 engine
**Owns:** src/engine/e.py
**Components:** 3
**LOC owned:** 300
**Tests:** fast
**Produces:** engine.e.run(x: str) -> int

### T6 front end
**Owns:** src/engine/f.py
**Components:** 1
**LOC owned:** 100
**Tests:** fast
**Consumes:** engine.e.run(x: str) -> int (T5)

Ruling: sequential - engine front ends are tested through the real engine - longer critical path.
"""


def load(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text(PLAN_BUILD, encoding="utf-8")
    plan = bsa.pt.Plan(PLAN_BUILD, p)
    return p, plan, bsa.pt.parse_taskgraph(plan)


def test_edge_classes(tmp_path):
    _, plan, graph = load(tmp_path)
    cls = {(e["producer"], e["consumer"]): e for e in bsa.classify_edges(plan, graph)}
    assert cls[("T1", "T2")]["class"] == "removable"
    assert cls[("T1", "T3")]["class"] == "missing_produces" and cls[("T1", "T3")]["missing"]
    assert cls[("T1", "T4")]["class"] == "ordering"
    # the ruling names the engine package both tasks own files in: held although the names have Produces lines
    assert cls[("T5", "T6")]["class"] == "real_ruling" and cls[("T5", "T6")]["class_without_ruling"] == "removable"


def test_longest_path_and_pruned_copy(tmp_path):
    p, plan, graph = load(tmp_path)
    assert bsa.longest_path(graph, {t: 1.0 for t in graph}) == (2.0, ["T1", "T2"]) or bsa.longest_path(graph, {t: 1.0 for t in graph})[0] == 2.0
    text = bsa.pruned_text(p, graph, {("T1", "T2")})
    g2 = bsa.pt.parse_taskgraph(bsa.pt.Plan(text))
    assert "T1" not in g2["T2"] and g2["T3"] == ["T1"] and set(g2) == set(graph)
    assert p.read_text(encoding="utf-8") == PLAN_BUILD       # the original is never touched


def test_plan_report_whatif_schedule(tmp_path):
    p, _, _ = load(tmp_path)
    rep = bsa.plan_report(p)
    assert rep["edge_classes"] == {"removable": 1, "missing_produces": 1, "ordering": 1, "real_ruling": 1}
    assert rep["base"]["critical_path_min"] >= rep["pruned_removable_and_missing"]["critical_path_min"] > 0
    assert rep["pruned_removable"]["critical_path_min"] <= rep["base"]["critical_path_min"]
    assert rep["split_multi_component"]["tasks_split"] == ["T5"]
    assert rep["split_multi_component"]["critical_path_min_uncapped"] <= rep["split_multi_component"]["baseline_uncapped_min"]


def test_ruling_counts_from_transcript(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "RESULTS", tmp_path)
    plan_path = "C:/r/docs/plans/p.md"
    ev = lambda name, inp, i: {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"u{i}", "name": name, "input": inp}]}}  # noqa: E731
    events = [ev("Write", {"file_path": plan_path, "content": "x\nRuling: sequential - a\n"}, 1),
              ev("Edit", {"file_path": plan_path, "old_string": "x", "new_string": "x\n- Ruling: sequential - b"}, 2),
              ev("Write", {"file_path": plan_path, "content": "x\nRuling: sequential - a\n- Ruling: sequential - b\nRuling: sequential - c\n"}, 3),
              ev("Edit", {"file_path": "C:/r/src/x.py", "old_string": "", "new_string": "Ruling: sequential"}, 4)]
    (tmp_path / "run1.jsonl").write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
    assert bsa.rulings("run1") == {"first_draft": 1, "added_after": 2, "removed_after": 0, "final": 3}
    assert bsa.rulings("missing") is None


# --- from test_generalized.py ---------------------------------------------------------------------------------
# Measurement tools between any models and agents: arms, baselines, selectors, group reports, history bridge.

def test_three_arm_dry_run(tmp_path, capsys):
    repo, _ = make_repo(tmp_path)
    ab.main([str(repo), "--dry-run", "--arms", "implementer-haiku:haiku:mini,implementer:sonnet,fixer-sonnet:opus", "--cost-cap", "1", "--n", "2"])
    cfg = json.loads(capsys.readouterr().out)
    assert cfg["arms"] == ["implementer-haiku:haiku:mini", "implementer:sonnet:full", "fixer-sonnet:opus:full"] and cfg["n"] == 2
    caps = cfg["per_run_cap_usd"]
    assert caps["fixer-sonnet:opus:full"] > caps["implementer:sonnet:full"] > caps["implementer-haiku:haiku:mini"]
    # 2 runs of each arm share the $1 cap by weight
    assert abs(sum(caps.values()) * 2 - 1.0) < 0.01
    # default grid is unchanged
    ab.main([str(repo), "--dry-run"])
    assert json.loads(capsys.readouterr().out)["arms"] == ["implementer-haiku:haiku:full", "implementer:sonnet:full"]


def test_arms_are_validated():
    with pytest.raises(ValueError, match="models.json"):
        ab.parse_arms("implementer:gpt-9", [], [])
    with pytest.raises(ValueError, match="agents/"):
        ab.parse_arms("nosuchagent:haiku", [], [])
    with pytest.raises(ValueError, match="agent:model"):
        ab.parse_arms("implementer", [], [])
    assert ab.agent_def("opus", "fixer-sonnet")["model"] == "opus"
    cmd = ab.claude_cmd("opus", "p", 0.5, "fixer-sonnet", env={"ANTHROPIC_API_KEY": "fake"}, cwd=ab.ROOT)
    assert cmd[cmd.index("--agent") + 1] == "fixer-sonnet" and json.loads(cmd[cmd.index("--agents") + 1])["fixer-sonnet"]["model"] == "opus"


def test_selector_and_task_selection(tmp_path):
    repo, _ = make_repo(tmp_path)
    plan = harness._run_plan(repo)
    assert [t.id for t in ab.pick_tasks(plan, None, "all")[0]] == ["T1", "T2"]
    assert [t.id for t in ab.pick_tasks(plan, None, "ids=T2")[0]] == ["T2"]
    assert [t.id for t in ab.pick_tasks(plan, None, "kind=design")[0]] == ["T2"]
    assert [t.id for t in ab.pick_tasks(plan, None, "tier=haiku")[0]] == ["T1"]
    with pytest.raises(ValueError):
        taskmetrics.parse_select("colour=red")


def _tasks_with_opus(tmp_path):
    t, _ = run(tmp_path)
    tasks = list(t.values())
    for x in tasks:
        x["agent_type"] = {"haiku": "implementer-haiku"}.get(x["model"], "implementer")
        x["group"] = taskmetrics.group_of(x)
    tasks[-1]["model"] = "opus"          # T3 now ran on an opus agent
    tasks[-1]["group"] = taskmetrics.group_of(tasks[-1])
    tasks[-1]["first_time_pass"] = False
    tasks[-1]["rework_cost"], tasks[-1]["rework_s"] = 0.05, 12.0
    return tasks


def test_report_groups_include_a_non_haiku_group(tmp_path):
    tasks = _tasks_with_opus(tmp_path)
    block = taskmetrics.mechanical_block(tasks, {}, harness.PRICES, harness.load_speeds(), None)
    assert set(block["groups"]) == {"implementer-haiku:haiku", "implementer:sonnet", "implementer:opus"}
    assert block["groups"]["implementer:opus"]["first_time_pass"] == 0 and block["groups"]["implementer:opus"]["rework_cost_usd"] == 0.05
    runs = [{"run": "r", "tasks": tasks, "mechanical": block}]
    text = report_mechanical.render(runs, focus={"opus"})
    assert "implementer:opus" in text and "implementer-haiku:haiku" in text and "0 of 1 focus tasks" not in text
    assert "1 of 1 focus tasks failed first time" in text
    assert "haiku_s" not in text and "haiku$" not in text   # columns are named after the group, not the model
    assert "COUNTERFACTUAL ESTIMATE" in text and "re-prices tokens only" in text


def test_baseline_other_than_sonnet(tmp_path):
    tasks = _tasks_with_opus(tmp_path)
    sonnet = [t for t in tasks if t["model"] == "sonnet"]
    for t in sonnet:
        t["kind"] = "mechanical"
    block = taskmetrics.mechanical_block(tasks, {}, harness.PRICES, harness.load_speeds(), None, None, baseline="opus", select="model=sonnet")
    cf = block["counterfactual"]
    assert block["baseline"] == "opus" and cf["baseline"] == "opus" and cf["subject_models"] == ["sonnet"]
    assert "re-prices tokens only" in cf["LABEL"] and "as if run on opus" in cf["LABEL"]
    row = cf["tasks"][0]
    t = next(x for x in sonnet if x["task"] == row["task"])
    tk = {"input": t["tokens"]["in"], "output": t["tokens"]["out"], "cache_read": t["tokens"]["cache_read"],
          "cache_write_5m": t["tokens"]["cache_write_5m"], "cache_write_1h": t["tokens"]["cache_write_1h"]}
    assert abs(row["baseline_cost_usd"] - taskmetrics.cost_of(tk, harness.PRICES["opus"])) < 1e-4
    assert cf["saves_cost_usd"] > 0 and "counterfactual_opus" in block   # Sonnet tasks cost less than they would on the Opus baseline


def test_pool_check_is_any_agent_outside_its_planned_tier(tmp_path):
    tasks = _tasks_with_opus(tmp_path)
    block = taskmetrics.mechanical_block(tasks, {}, harness.PRICES, harness.load_speeds(), None)
    assert block["pool"]["pool_violations"] == sum(1 for t in tasks if t["pool_violation"])
    assert all({"task", "planned", "ran_on", "agent_type"} <= set(v) for v in block["pool"]["violations"])


def test_history_bridge_roundtrip(tmp_path):
    tasks = _tasks_with_opus(tmp_path / "w")
    score = tmp_path / "combo-x.json"
    score.write_text(json.dumps({"tasks": tasks, "mechanical": {}}), encoding="utf-8")
    hist = tmp_path / "history.jsonl"
    assert history_import.import_scores([score], hist) == len(tasks)
    assert history_import.import_scores([score], hist) == 0          # no duplicates
    rows = [json.loads(ln) for ln in hist.read_text().splitlines()]
    assert {r["agent_type"] for r in rows} == {"implementer-haiku", "implementer"} and all(r["v"] == 1 for r in rows)
    runs = history_import.runs_from_history(hist)
    assert [r["run"] for r in runs] == ["combo-x"] and "implementer:opus" in runs[0]["mechanical"]["groups"]
    assert "implementer:opus" in report_mechanical.render(runs)
    assert report_mechanical.main(["--history", str(hist), "--focus", "opus"]) == 0


# --- from test_predict_calibration.py -------------------------------------------------------------------------
# predict_calibration: least squares, leave-one-run-out run model, on synthetic runs.

def test_ols_recovers_a_line():
    X = [[1.0, x] for x in range(1, 8)]
    w = pc.ols(X, [30 + 12 * r[1] for r in X])
    assert abs(w[0] - 30) < 0.01 and abs(w[1] - 12) < 0.01


def test_run_models_scales_build_and_adds_phases():
    def run(build, pred, pre, post):
        return {"complete": True, "build_span_s": build, "pred_build_s": pred, "pre_build_s": pre, "post_build_s": post,
                "pred_total_s": pred + 210, "total_s": pre + build + post, "peak_agents": 4, "graph": {}}
    runs = {"a": run(500, 700, 300, 600), "b": run(520, 700, 320, 640), "c": run(480, 700, 280, 560)}
    out = {r["run"]: r for r in pc.run_models([], runs)}
    assert out["a"]["k"] == round(500 / 700 * 0 + __import__("statistics").median([520 / 700, 480 / 700]), 2)
    # the calibrated total is the median pre + k x predicted build + median post of the other two runs
    assert out["a"]["calibrated_total_s"] == round(300 + (520 / 700 + 480 / 700) / 2 * 700 + 600)
    assert abs(out["a"]["calibrated_total_s"] - out["a"]["actual_total_s"]) < abs(out["a"]["predictor_total_s"] - out["a"]["actual_total_s"])


# --- from test_routing_evidence.py ----------------------------------------------------------------------------
# routing_evidence band tables on synthetic samples (no files, no agents).

def sample(model, loc, ftp=True, **kw):
    s = {"source": "run", "model": model, "loc": loc, "components": 1, "tests": "fast", "hard_focus": False, "critical": None,
         "duration_s": 50.0, "cost_usd": 0.01, "tool_calls": 5, "ftp": ftp}
    return {**s, **kw}


def test_band_table_counts_and_no_data():
    rows = re_.band_table([sample("haiku", 80), sample("haiku", 90, ftp=False), sample("haiku", 85, ftp=None), sample("sonnet", 200)])
    get = lambda f, b, m: next(r for r in rows if (r["feature"], r["band"], r["model"]) == (f, b, m))  # noqa: E731
    h = get("loc", "<=100", "haiku")
    assert (h["n"], h["n_observed_pass"], h["first_time_pass"]) == (3, 2, 1)
    assert get("loc", "151-300", "haiku")["note"] == "NO DATA" and get("loc", "151-300", "sonnet")["n"] == 1
    assert get("tests", "slow", "sonnet")["note"] == "NO DATA"


def test_wilson_and_economics_break_even():
    assert re_.wilson_lower(0, 0) is None
    assert 0.69 < re_.wilson_lower(9, 9) < 0.72
    ab = lambda m, d, c, prime="full": sample(m, 80, source="ab:x:" + prime, duration_s=d, cost_usd=c, prime=prime)  # noqa: E731
    samples = [ab("sonnet", 72.0, 0.12)] * 3 + [ab("haiku", 82.0, 0.01)] * 40
    fixer = {"n": 4, "median_s": 100.0, "median_cost_usd": 0.1}
    e = re_.economics(samples, fixer)[0]
    v = e["vs_sonnet"]["full"]
    assert v["base_penalty_s"] == 10.0 and v["cost_saved_per_task_usd"] == 0.11
    # +30 s: 10 + (1-p)*100 <= 30  ->  p >= 0.8 ; +15 s: p >= 0.95 ; +60 s: p >= 0.5
    assert v["break_even_first_time_pass"] == {"+15s": 0.95, "+30s": 0.8, "+60s": 0.5}
    assert e["min_first_time_pass"] == 0.9 and e["decidable"] is True  # no slack info: overflow 110 s -> p >= 1 - 15/110
    roomy = re_.economics(samples, fixer, {"proxy_all_tasks": {"median_slack_s_of_off_path": 200.0}})[0]
    assert roomy["cost_break_even_first_time_pass"] == 0.476 and roomy["min_first_time_pass"] == 0.5
    assert re_.economics([sample("sonnet", 80)], fixer)[1]["decidable"] is False  # 101-150: no Haiku data
