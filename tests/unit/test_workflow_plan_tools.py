"""Plan tools: the plan_tools CLI, plan lint and parse, review packets, next tasks, stable splits."""
from __future__ import annotations

import argparse
import ast
import doc_contract_parsers as dcp
import importlib.util
import json
import math
import os
import pytest
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import types
import uuid

from datetime import datetime
from pathlib import Path
from _fixtures import FIXTURES as _FIXTURES
from helpers import PLAN_TOOLS, PREDICT, ROOT, SCRIPTS, make_plan, pt, run
from helpers.chain_scripts import run as run_lint_rulings_1567
from helpers.fleet import fleet, world
from helpers.workflow import PROD as PROD_lint_frozen_sent_1315, PY as PY_lint_held_reserved, lead, make_run
from helpers.workflow import plan as plan_lint_frozen_sent_1315, wave0_plan as plan_lint_held_reserved
from superlite import cli
from superlite.backlog import brief as backlog_brief
from superlite.core import state
from superlite.fleet import cli as fleet_plan_resolve_669, io, io as fleet_io, lead as fl, wire as _fleet_wire
from superlite.orchestrator import orchestrator, wave0
from superlite.plan import next_tasks, next_tasks as nt
from superlite.workflow import assign, build_prime, dispatch, plan_tools, plan_tools as ptm, previews as workflow_previews, pt_review, task
from superlite.workflow.plan_tools import Plan, PlanError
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


# ---- test_external_repo_brief
# The worker's task text and fleet message for an external repository task (#332).
def setup(tmp_path):
    root = tmp_path / "shared"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    p = tmp_path / "plan.md"
    p.write_text("\n".join([
        "# Plan", "**Goal:** test.", "**Wave0:** none", "", "Global constraints:", "- keep it small", "",
        "```mermaid", "flowchart LR", "  T1[a]", "  T2[b]", "  %% taskgraph", "  T1 --> T2", "```", "",
        "### T1 shared helper · Est. time 2 min", "**Owns:** src/helper.py, tests/test_helper.py",
        f"**Repo:** {root}", "**Repo test:** `pytest -q`", "**Repo ship:** `maxapp ship -C {tree}`", "",
        "### T2 local · Est. time 2 min", "**Owns:** src/app.py, tests/test_app.py", ""]), encoding="utf-8")
    return p, root

def test_task_text_has_external_section(tmp_path):
    p, root = setup(tmp_path)
    plan = plan_tools.Plan.load(str(p))
    text = task.render(plan, "T1")
    assert "\n## External repository\n" in text
    assert f"`sl plan_tools external T1 --plan {p} --test` runs `pytest -q` in the tree" in text
    assert text.index("## External repository") < text.index("## Global constraints")
    assert "## External repository" not in task.render(plan, "T2")

def test_fleet_message_external_verify(tmp_path):
    p, root = setup(tmp_path)
    msg = fleet_io.task_message(p, ["T1"], "/x/sl", "/x")
    plan = p.resolve()
    assert (f"Verify: `/x/sl plan_tools external T1 --plan {plan} --test` (its **Repo test:** command in the "
            "task's tree), not run_tests.") in msg
    assert f"Owns (relative to the task's tree of {root}): src/helper.py, tests/test_helper.py" in msg
    assert "run_tests --fast" not in msg
    local = fleet_io.task_message(p, ["T2"], "/x/sl", "/x")
    assert "run_tests --fast tests/test_app.py --task T2" in local and "plan_tools external" not in local
    assert "Owns: src/app.py, tests/test_app.py" in local

def test_haiku_message_carries_section(tmp_path):
    p, root = setup(tmp_path)
    assert "## External repository" in fleet_io.task_message(p, ["T1"], "/x/sl", "/x", tier="haiku")


# ---- test_plan_tools
# Tests for plan_tools.py (taskgraph, stubs, schedule, lint, dispatcher) and predict.py.
CONFIG = ROOT / "skills" / "subagent-driven-development" / "config"

FIXTURES = _FIXTURES / "plans"

def sched(plan, *extra):
    cp = pt("schedule", "--plan", plan, "--json", *extra)
    assert cp.returncode == 0, cp.both
    return json.loads(cp.out)

def import_file(path: Path, name="stubmod"):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

# ---------------------------------------------------------------- stubs
def test_function_stub_written(tmp_path):
    cp = pt("stubs", "--plan", FIXTURES / "minisheet.md", "--root", tmp_path)
    assert cp.returncode == 0, cp.both
    target = tmp_path / "src" / "minisheet" / "evaluator.py"
    src = target.read_text(encoding="utf-8")
    assert "def evaluate(formula: str, get_cell) -> Value:" in src
    assert "Contract: never raises" in src
    assert "wrote src/minisheet/evaluator.py" in cp.out
    mod = import_file(target)
    with pytest.raises(NotImplementedError) as exc:
        mod.evaluate("=1", lambda ref: None)
    assert str(exc.value) == "T1"

def test_class_method_stub(tmp_path):
    assert pt("stubs", "--plan", FIXTURES / "minisheet.md", "--root", tmp_path).returncode == 0
    target = tmp_path / "src" / "minisheet" / "workbook.py"
    mod = import_file(target)
    assert hasattr(mod, "Workbook") and hasattr(mod.Workbook, "set") and hasattr(mod.Workbook, "get")
    src = target.read_text(encoding="utf-8")
    assert "def set(self, ref: str, raw: str) -> list[str]:" in src
    with pytest.raises(NotImplementedError) as exc:
        mod.Workbook().set("A1", "1")
    assert str(exc.value) == "T5"
    assert mod.__all__ == ["Workbook"]

def test_existing_file_untouched(tmp_path):
    target = tmp_path / "src" / "minisheet" / "evaluator.py"
    target.parent.mkdir(parents=True)
    target.write_text("# hand written\n", encoding="utf-8")
    cp = pt("stubs", "--plan", FIXTURES / "minisheet.md", "--root", tmp_path)
    assert cp.returncode == 0, cp.both
    assert target.read_text(encoding="utf-8") == "# hand written\n"
    assert "skipped src/minisheet/evaluator.py (exists)" in cp.out
    assert (tmp_path / "src" / "minisheet" / "workbook.py").exists()

def test_stubs_import_cleanly(tmp_path):
    assert pt("stubs", "--plan", FIXTURES / "minisheet.md", "--root", tmp_path).returncode == 0
    files = sorted((tmp_path / "src").rglob("*.py"))
    assert [f.name for f in files] == ["evaluator.py", "parser.py", "server.py", "workbook.py"]
    for i, f in enumerate(files):
        assert f.read_text(encoding="utf-8").count("from __future__ import annotations") == 1
        import_file(f, f"clean{i}")  # unresolved names (Value, HTTPServer) must not matter

def test_dry_run_writes_nothing(tmp_path):
    cp = pt("stubs", "--plan", FIXTURES / "minisheet.md", "--root", tmp_path, "--dry-run")
    assert cp.returncode == 0, cp.both
    assert "would write src/minisheet/evaluator.py" in cp.out
    assert list(tmp_path.iterdir()) == []

# ------------------------------------------------------------ taskgraph
def test_taskgraph_parses_edges(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1"}, {"id": "T2"}, {"id": "T5"}], [("T1", "T5"), ("T2", "T5")])
    cp = pt("taskgraph", "--plan", p)
    assert cp.returncode == 0, cp.both
    assert json.loads(cp.out) == {"T1": [], "T2": [], "T5": ["T1", "T2"]}

def test_taskgraph_fixture(tmp_path):
    cp = pt("taskgraph", "--plan", FIXTURES / "minisheet.md")
    assert json.loads(cp.out) == {"T1": [], "T2": [], "T5": ["T1", "T2"], "T7": ["T5"]}

def test_taskgraph_warns_mergeable(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "ctx": 24}, {"id": "T2", "ctx": 40}], [("T1", "T2")])
    cp = pt("taskgraph", "--plan", p, "--format", "full")
    assert cp.returncode == 0, cp.both
    data = json.loads(cp.out)
    assert [m["task"] for m in data["mergeable"]] == ["T1"]
    assert data["mergeable"][0]["merge_with"] == "T2"
    assert "variable context 6k" in data["mergeable"][0]["reasons"][0]
    plain = pt("taskgraph", "--plan", p)
    assert "mergeable T1" in plain.err
    assert json.loads(plain.out) == {"T1": [], "T2": ["T1"]}

def test_taskgraph_does_not_warn_on_big_tasks(tmp_path):
    data = json.loads(pt("taskgraph", "--plan", FIXTURES / "minisheet.md", "--format", "full").out)
    assert data["mergeable"] == []

def test_taskgraph_lists_seams(tmp_path):
    p = make_plan(tmp_path, [{"id": "T9a"}, {"id": "T9b"}], [("T9a", "T9b")])
    cp = pt("taskgraph", "--plan", p)
    assert "seam T9a↔T9b" in cp.err
    assert json.loads(cp.out) == {"T9a": [], "T9b": ["T9a"]}
    assert json.loads(pt("taskgraph", "--plan", p, "--format", "full").out)["seams"] == ["T9a↔T9b"]

def test_taskgraph_rejects_cycle():
    cp = pt("taskgraph", "--plan", FIXTURES / "cycle.md")
    assert cp.returncode == 2
    assert "cycle" in cp.both

def test_taskgraph_requires_block():
    cp = pt("taskgraph", "--plan", FIXTURES / "no_block.md")
    assert cp.returncode == 2
    assert "taskgraph" in cp.err

def test_taskgraph_rejects_unknown_task_id():
    cp = pt("taskgraph", "--plan", FIXTURES / "unknown_id.md")
    assert cp.returncode == 2
    assert "T9" in cp.err

def test_lint_and_schedule_accept_letter_prefixed_task_ids(tmp_path):
    p = make_plan(tmp_path, [{"id": "S1", "time": 2}, {"id": "S2", "time": 2}, {"id": "UI3", "time": 2}],
                  edges=[("S1", "S2"), ("S2", "UI3")])
    cp = pt("lint", "--plan", p)
    assert "no task headings" not in cp.out and "unknown task id" not in cp.both, cp.both
    assert sched(p)["critical_path"] == ["S1", "S2", "UI3"]

def test_taskgraph_ignores_headings_inside_code_fences(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1"}])
    p.write_text(p.read_text(encoding="utf-8") + "\n````markdown\n### T99 template only\n**Owns:** x.py\n````\n",
                 encoding="utf-8")
    assert json.loads(pt("taskgraph", "--plan", p).out) == {"T1": []}

# ------------------------------------------------------------- schedule
def test_schedule_critical_path(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 3}, {"id": "T7", "time": 2}, {"id": "T9a", "time": 3}],
                  [("T1", "T7")])
    rep = sched(p)
    assert rep["critical_path"] == ["T1", "T7"]
    assert rep["critical_path_min"] == pytest.approx(5.0)
    assert rep["peak_width"] == 2
    assert rep["build_min"] == pytest.approx(5.0)
    assert rep["total_min"] == pytest.approx(11.625)  # 5 build + 3.5 tail + 3.125 final review
    text = pt("schedule", "--plan", p, "--target-min", 12).out
    assert text.splitlines()[0] == ("critical path: T1 → T7 (5.0 min) · peak width 2 · predicted build 5.0 min "
                                    "· predicted total ≈ 11.6 min (target ✓)")

def test_schedule_respects_cap_and_longest_first(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 1}, {"id": "T2", "time": 2}, {"id": "T3", "time": 2},
                             {"id": "T4", "time": 3}])
    rep = sched(p, "--cap", 2)
    starts = {t: v["start"] for t, v in rep["tasks"].items()}
    assert starts["T4"] == 0 and starts["T2"] == 0  # the 3- and one 2-min task first
    assert starts["T3"] == pytest.approx(2.0) and starts["T1"] == pytest.approx(3.0)
    assert rep["build_min"] == pytest.approx(4.0)
    assert rep["peak_width"] == 2
    assert {v["lane"] for v in rep["tasks"].values()} == {1, 2}

def test_schedule_waits_for_dependencies(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 1}, {"id": "T2", "time": 2}, {"id": "T3", "time": 2}],
                  [("T1", "T3"), ("T2", "T3")])
    rep = sched(p)
    assert rep["tasks"]["T3"]["start"] == pytest.approx(2.0)
    assert rep["critical_path"] == ["T2", "T3"]

def test_schedule_insert_replaces_previous(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 3}, {"id": "T2", "time": 2}], [("T1", "T2")])
    for _ in range(2):
        cp = pt("schedule", "--plan", p, "--insert", "--target-min", 12)
        assert cp.returncode == 0, cp.both
    text = p.read_text(encoding="utf-8")
    assert text.count("%% schedule") == 1
    assert text.count("critical path:") == 1
    assert "gantt" in text and "(target ✓)" in text
    # the plan still parses and the graph is unchanged
    assert json.loads(pt("taskgraph", "--plan", p).out) == {"T1": [], "T2": ["T1"]}
    # a changed plan replaces the old numbers
    p.write_text(text.replace("**Est. time:** 2 min", "**Est. time:** 1 min"), encoding="utf-8")
    pt("schedule", "--plan", p, "--insert")
    again = p.read_text(encoding="utf-8")
    assert again.count("%% schedule") == 1 and "predicted build 4.0 min" in again

def test_schedule_target_from_header_and_flag_override(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 3}], header="**Target:** 4 min")
    assert sched(p)["target_min"] == 4.0
    assert sched(p)["target_met"] is False  # 3.0 + 3.5 tail + 3.125 final review
    assert sched(p, "--target-min", 10)["target_met"] is True

def test_schedule_uses_predictor_without_stated_time(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "features": "components=1 · loc=120 · tests=slow · model=sonnet"}])
    rep = sched(p)
    assert rep["tasks"]["T1"]["source"] == "features"
    assert 2.3 <= rep["tasks"]["T1"]["min"] <= 2.7

# ----------------------------------------------------------------- lint
def test_lint_clean_fixture():
    cp = pt("lint", "--plan", FIXTURES / "minisheet.md", "--target-min", 15)
    assert cp.returncode == 0, cp.both
    assert "MISSED TARGET" not in cp.out
    assert "lint: ok" in cp.out

def chain_plan(tmp_path, **extra):
    tasks = [{"id": "T1", "time": 3}, {"id": "T5", "time": 3}, {"id": "T6", "time": 2.5}, {"id": "T9", "time": 2}]
    extra.setdefault("header", "Ruling: sequential - test fixture is a deliberate chain")
    return make_plan(tmp_path, tasks, [("T1", "T5"), ("T5", "T6"), ("T6", "T9")], **extra)

def test_lint_warns_when_predicted_misses_target(tmp_path):
    p = chain_plan(tmp_path)
    cp = pt("lint", "--plan", p, "--target-min", 11)
    assert cp.returncode == 0, cp.both
    assert ("MISSED TARGET: predicted 17.1 min vs target 11.0 min — critical path "
            "T1 → T5 → T6 → T9 (build ") in cp.out
    assert "min; the gantt draws the build only)" in cp.out
    assert "lint: ok" in cp.out

def test_lint_other_errors_still_exit_1_with_target_warning(tmp_path):
    p = chain_plan(tmp_path)
    p.write_text(p.read_text(encoding="utf-8") + "\nImplementation: TBD, handle edge cases.\n", encoding="utf-8")
    cp = pt("lint", "--plan", p, "--target-min", 11)
    assert cp.returncode == 1
    assert "MISSED TARGET" in cp.out
    assert "placeholder TBD" in cp.out and "placeholder 'handle edge cases'" in cp.out

def test_lint_placeholder_inside_code_fence_is_ignored(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2}])
    p.write_text(p.read_text(encoding="utf-8") + "\n```python\n# TODO in verbatim test\n```\n", encoding="utf-8")
    assert pt("lint", "--plan", p).returncode == 0

def test_lint_size_band_errors_above_high_and_notes_below_low(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 6.5}, {"id": "T2", "time": 0.5, "ctx": 30}])
    cp = pt("lint", "--plan", p)
    assert cp.returncode == 1
    assert "SIZE: T1 predicted 6.5 min > 6 max; split it along its components" in cp.out
    assert "NOTE: T2 predicted 0.5 min < 1.5; consider merging with a related task" in cp.out
    assert "mergeable" not in cp.out and "-min cap" not in cp.out

def test_lint_flags_consumes_mismatch(tmp_path):
    tasks = [
        {"id": "T1", "time": 2, "produces": "evaluate(formula: str, get_cell) -> Value"},
        {"id": "T2", "time": 2, "consumes": "evaluate(formula) -> Value (T1)"},
        {"id": "T3", "time": 2, "consumes": "missing_fn(x) -> int (T1)"},
    ]
    cp = pt("lint", "--plan", make_plan(tmp_path, tasks, [("T1", "T2")]))
    assert cp.returncode == 1
    assert "T2 consumes evaluate(formula) -> Value but T1 produces evaluate(formula: str, get_cell) -> Value" in cp.out
    assert "T3 consumes missing_fn from T1, but no Produces line defines it" in cp.out

def test_lint_flags_parallel_tasks_sharing_a_file(tmp_path):
    tasks = [{"id": "T1", "time": 2, "owns": "src/shared.py"}, {"id": "T2", "time": 2, "owns": "src/shared.py"}]
    cp = pt("lint", "--plan", make_plan(tmp_path, tasks))
    assert cp.returncode == 1
    assert "T1 and T2 can run in parallel but both own src/shared.py" in cp.out

def test_lint_flags_bad_graph_and_diagram(tmp_path):
    cp = pt("lint", "--plan", FIXTURES / "cycle.md")
    assert cp.returncode == 1 and "cycle" in cp.out
    p = make_plan(tmp_path, [{"id": "T1", "time": 2}])
    p.write_text(p.read_text(encoding="utf-8") + "\n```mermaid\nflowchart LR\n  A[open --> B\n```\n", encoding="utf-8")
    cp = pt("lint", "--plan", p)
    assert cp.returncode == 1 and "unbalanced []" in cp.out

def test_lint_size_caps(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2, "ctx": 85}])
    cp = pt("lint", "--plan", p, "--max-chars", 100)
    assert "NOTE: plan is" in cp.out and "over the 100 cap" in cp.out
    assert "ISSUE: plan is" not in cp.out
    assert "T1: Est. context 85k is over the 80k ceiling" in cp.out

def test_lint_char_cap_is_a_note_with_header_override(tmp_path):
    big = make_plan(tmp_path, [{"id": "T1", "time": 2}], header="**Max chars:** 100", name="big.md")
    cp = pt("lint", "--plan", big)
    assert cp.returncode == 0 and "NOTE: plan is" in cp.out and "over the 100 cap" in cp.out
    ok = make_plan(tmp_path, [{"id": "T1", "time": 2}], header="**Max chars:** 40,000", name="ok.md")
    assert "over the" not in pt("lint", "--plan", ok).out

def test_lint_spec_sections_without_task(tmp_path):
    cp = pt("lint", "--plan", FIXTURES / "minisheet.md", "--spec", FIXTURES / "spec.md")
    assert cp.returncode == 1
    assert "SPEC section '11. Printing' has no task" in cp.out
    assert "SPEC section '1. Formula evaluation' has no task" in cp.out
    assert "Workbook" not in cp.out and "10. Errors" not in cp.out  # covered by title and by SPEC §10

def test_lint_spec_covers_field_and_non_task_sections(tmp_path):
    spec = tmp_path / "spec.md"
    spec.write_text("# S\n\n## 1. Intent\nx\n\n## 2. Decisions\nx\n\n## 3. Engine\n\n### 3.1 Parse\nx\n\n### 3.2 Eval\nx\n\n"
                    "## 4. Validation\nx\n\n## 5. Out of scope\nx\n\n## 6. Export\nx\n\n## 13. Import\nx\n", encoding="utf-8")
    p = make_plan(tmp_path, [{"id": "T1", "time": 2}, {"id": "T2", "time": 2}])
    p.write_text(p.read_text(encoding="utf-8").replace("**Owns:** src/pkg/t1.py", "**Covers:** 3, 1\n**Owns:** src/pkg/t1.py", 1),
                 encoding="utf-8")
    out = pt("lint", "--plan", p, "--spec", spec).out
    assert "Intent" not in out and "Decisions" not in out and "Validation" not in out and "Out of scope" not in out
    assert "3. Engine" not in out and "3.1 Parse" not in out and "3.2 Eval" not in out  # Covers: 3 includes 3.x
    assert "SPEC section '6. Export' has no task" in out and "SPEC section '13. Import' has no task" in out  # 1 is not 13

# ------------------------------------------------------------ dispatcher
def test_review_subcommands_route_to_pt_review(monkeypatch):
    from superlite.workflow import plan_tools
    calls = []
    fake = types.ModuleType("pt_review")
    fake.main = lambda argv: calls.append(list(argv)) or 0
    monkeypatch.setitem(sys.modules, "superlite.workflow.pt_review", fake)
    for sub in ("adapter", "packet", "contract"):
        assert plan_tools.main([sub, "--plan", "x.md"]) == 0
    assert calls == [[s, "--plan", "x.md"] for s in ("adapter", "packet", "contract")]

def test_pt_review_is_only_imported_on_demand():
    cp = run(PLAN_TOOLS, "taskgraph", "--plan", FIXTURES / "minisheet.md")
    assert cp.returncode == 0, cp.both  # works even when pt_review.py does not exist yet

# -------------------------------------------------------------- predict
def predict_json(*args):
    cp = run(PREDICT, *args)
    assert cp.returncode == 0, cp.both
    return json.loads(cp.out)

def test_predict_anchors_match_e2(tmp_path):
    tasks = [
        {"id": "T1", "features": "components=1 · loc=120 · tests=slow"},
        {"id": "T2", "features": "components=1 · loc=60 · tests=fast"},
        {"id": "T3", "features": "components=1 · loc=100 · tests=fast"},
        {"id": "T4", "features": "components=1 · loc=150 · tests=fast"},
    ]
    data = predict_json("--plan", make_plan(tmp_path, tasks))["tasks"]
    assert data["T1"]["est_time_min"] == pytest.approx(2.5, abs=0.15)
    for tid in ("T2", "T3", "T4"):
        assert 1.6 <= data[tid]["est_time_min"] <= 2.3, (tid, data[tid])
    assert data["T1"]["est_time_min"] > data["T3"]["est_time_min"]

def test_predict_reads_features_from_est_time_parenthetical():
    data = predict_json("--plan", FIXTURES / "minisheet.md")["tasks"]
    assert data["T7"]["features"] == {"components": 1, "loc": 120, "tests": "slow"}
    assert data["T7"]["stated_time_min"] == 2.5
    assert data["T7"]["est_time_min"] == pytest.approx(2.5, abs=0.15)
    assert data["T7"]["est_context_k"] > 18

def test_predict_totals(tmp_path):
    out = predict_json("--plan", FIXTURES / "minisheet.md")
    t = out["totals"]
    assert t["tasks"] == 4
    assert t["sum_task_min"] == pytest.approx(sum(v["est_time_min"] for v in out["tasks"].values()), abs=0.01)
    assert t["cost_usd"]["total"] == pytest.approx(sum(v["cost"]["total"] for v in out["tasks"].values()) + t["cost_usd"]["final_review"], abs=1e-4)

def test_predict_uses_price_file(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "features": "components=1 · loc=120 · tests=slow · model=sonnet"},
                             {"id": "T2", "features": "components=1 · loc=120 · tests=slow · model=opus"}])
    base = predict_json("--plan", p)["tasks"]
    models = json.loads((CONFIG / "models.json").read_text(encoding="utf-8"))
    models["models"]["sonnet"]["input"] *= 2
    mp = tmp_path / "models.json"
    mp.write_text(json.dumps(models), encoding="utf-8")
    new = predict_json("--plan", p, "--models", mp)["tasks"]
    assert new["T1"]["cost"]["input"] == pytest.approx(2 * base["T1"]["cost"]["input"])
    assert new["T1"]["cost"]["output"] == base["T1"]["cost"]["output"]
    assert new["T2"]["cost"] == base["T2"]["cost"]  # opus untouched
    assert new["T1"]["cost"]["total"] > base["T1"]["cost"]["total"]

def test_models_file_has_current_prices():
    m = json.loads((CONFIG / "models.json").read_text(encoding="utf-8"))["models"]
    assert (m["opus"]["input"], m["opus"]["output"], m["opus"]["cache_read"]) == (4.00, 20.00, 0.20)
    assert (m["sonnet"]["input"], m["sonnet"]["output"], m["sonnet"]["cache_read"]) == (2.00, 10.00, 0.10)
    assert (m["haiku"]["input"], m["haiku"]["output"], m["haiku"]["cache_read"]) == (0.10, 0.50, 0.01)
    for v in m.values():
        assert v["cache_write_5m"] == pytest.approx(1.25 * v["input"])
        assert v["cache_write_1h"] == pytest.approx(2 * v["input"])
        assert v["output_tps"] > 0

def test_predict_opus_is_slower_and_dearer(tmp_path):
    f = "components=1 · loc=200 · tests=fast · model="
    p = make_plan(tmp_path, [{"id": "T1", "features": f + "sonnet"}, {"id": "T2", "features": f + "opus"},
                             {"id": "T3", "features": f + "haiku"}])
    d = predict_json("--plan", p)["tasks"]
    assert d["T2"]["est_time_min"] > d["T1"]["est_time_min"] > d["T3"]["est_time_min"]
    assert d["T2"]["cost"]["total"] > d["T1"]["cost"]["total"] > d["T3"]["cost"]["total"]

def _results(tmp_path):
    rows = []
    for comps, loc, slow in [(1, 40, 0), (1, 80, 0), (1, 120, 1), (2, 150, 0), (2, 200, 1), (1, 60, 1),
                             (3, 260, 1), (1, 160, 0), (2, 90, 0), (1, 220, 1), (2, 120, 1), (1, 30, 0)]:
        actual = 0.5 + 0.3 * comps + 0.012 * loc + 0.9 * slow
        rows.append({"task": f"t{len(rows)}", "components": comps, "loc": loc, "tests": "slow" if slow else "fast",
                     "model": "sonnet", "actual_s": actual * 60})
    f = tmp_path / "bench_results.json"
    f.write_text(json.dumps({"tasks": rows}), encoding="utf-8")
    return f

def test_predict_refit_improves_error(tmp_path):
    results = _results(tmp_path)
    coef = tmp_path / "predictor.json"
    shutil.copy(CONFIG / "predictor.json", coef)
    out = predict_json("--refit", results, "--coef", coef)
    assert out["fit"]["n"] == 12
    assert out["fit"]["mae_after_min"] < out["fit"]["mae_before_min"]
    assert out["fit"]["mae_after_min"] < 0.15
    saved = json.loads(coef.read_text(encoding="utf-8"))
    assert saved["time"]["per_loc_min"] > json.loads((CONFIG / "predictor.json").read_text(encoding="utf-8"))["time"]["per_loc_min"]
    assert saved["fit"]["n"] == 12
    # predictions from the refitted file are closer to the data than the prior
    p = make_plan(tmp_path, [{"id": "T1", "features": "components=2 · loc=200 · tests=slow"}])
    truth = 0.5 + 0.6 + 0.012 * 200 + 0.9
    before = predict_json("--plan", p)["tasks"]["T1"]["est_time_min"]
    after = predict_json("--plan", p, "--coef", coef)["tasks"]["T1"]["est_time_min"]
    assert abs(after - truth) < abs(before - truth)

def test_predict_refit_dry_run_does_not_write(tmp_path):
    coef = tmp_path / "predictor.json"
    shutil.copy(CONFIG / "predictor.json", coef)
    original = coef.read_text(encoding="utf-8")
    out = predict_json("--refit", _results(tmp_path), "--coef", coef, "--dry-run")
    assert out["written"] is None
    assert coef.read_text(encoding="utf-8") == original

def _run_results(tmp_path, name, scale):
    """One results file per run: the _results features with actual = scale x the true line."""
    rows = json.loads(_results(tmp_path).read_text(encoding="utf-8"))["tasks"]
    for r in rows:
        r["actual_s"] *= scale
    f = tmp_path / f"{name}.json"
    f.write_text(json.dumps({"tasks": rows}), encoding="utf-8")
    return f

def test_predict_refit_holdout_writes_when_heldout_improves(tmp_path):
    coef = tmp_path / "predictor.json"
    shutil.copy(CONFIG / "predictor.json", coef)
    runs = [_run_results(tmp_path, f"run{i}", 1.0) for i in range(3)]
    out = predict_json("--refit", *runs, "--coef", coef, "--holdout-runs", "1")
    ho = out["fit"]["holdout"]
    assert (ho["runs"], ho["n_train"], ho["n_test"]) == (1, 24, 12)
    assert ho["mae_after_min"] < ho["mae_before_min"] and ho["improved"] is True
    assert out["fit"]["n"] == 36  # the written fit uses every run
    assert json.loads(coef.read_text(encoding="utf-8"))["fit"]["holdout"] == ho

def test_predict_refit_holdout_keeps_coefficients_when_heldout_worse(tmp_path):
    from superlite.orchestrator import predict
    coef = tmp_path / "predictor.json"
    shutil.copy(CONFIG / "predictor.json", coef)
    original = coef.read_text(encoding="utf-8")
    shipped, models = predict.load_coef(coef), predict.load_models()
    held = json.loads(_results(tmp_path).read_text(encoding="utf-8"))["tasks"]
    for r in held:  # the held-out run matches the shipped coefficients exactly
        feats = {"components": r["components"], "loc": r["loc"], "tests": r["tests"]}
        r["actual_s"] = predict.time_from(feats, predict.resolve_model("sonnet", models, shipped), models, shipped) * 60
    (tmp_path / "z-held.json").write_text(json.dumps({"tasks": held}), encoding="utf-8")
    train = _run_results(tmp_path, "a-train", 4.0)  # the training run is four times slower
    cp = run(PREDICT, "--refit", train, tmp_path / "z-held.json", "--coef", coef, "--holdout-runs", "1")
    assert cp.returncode == 1, cp.both
    out = json.loads(cp.out)
    assert out["written"] is None and out["fit"]["holdout"]["improved"] is False
    assert out["fit"]["holdout"]["mae_after_min"] > out["fit"]["holdout"]["mae_before_min"]
    assert coef.read_text(encoding="utf-8") == original

def test_predict_refit_reads_history_jsonl_and_holds_out_by_run(tmp_path):
    hist = tmp_path / "history.jsonl"
    rows = json.loads(_results(tmp_path).read_text(encoding="utf-8"))["tasks"]
    with hist.open("w", encoding="utf-8") as fh:
        for i, r in enumerate(rows):
            fh.write(json.dumps({"v": 1, "run": f"r{i // 4}", "task": r["task"], "loc": r["loc"], "components": r["components"],
                                 "tests": r["tests"], "model": "sonnet", "duration_s": r["actual_s"]}) + "\n")
    out = predict_json("--refit", hist, "--coef", CONFIG / "predictor.json", "--dry-run", "--holdout-runs", "1")
    assert out["written"] is None
    assert (out["fit"]["holdout"]["n_train"], out["fit"]["holdout"]["n_test"]) == (8, 4)

def test_predict_refit_holdout_needs_a_training_run(tmp_path):
    cp = run(PREDICT, "--refit", _results(tmp_path), "--coef", CONFIG / "predictor.json", "--dry-run", "--holdout-runs", "1")
    assert cp.returncode == 2 and "--holdout-runs 1 leaves no training run" in cp.err

def _history(tmp_path, runs, name="history.jsonl"):
    """runs: [(run id or None, date or None, how many _results rows)] -> a history JSONL file."""
    rows = json.loads(_results(tmp_path).read_text(encoding="utf-8"))["tasks"]
    f = tmp_path / name
    with f.open("w", encoding="utf-8") as fh:
        for rid, day, n in runs:
            for r in rows[:n]:
                row = {"v": 1, "task": r["task"], "loc": r["loc"], "components": r["components"], "tests": r["tests"],
                       "model": "sonnet", "duration_s": r["actual_s"], "date": day, "language": str(rid)}
                if rid is not None:
                    row["run"] = rid
                fh.write(json.dumps(row) + "\n")
    return f

def test_predict_refit_counts_a_run_read_from_two_sources_once(tmp_path):
    hist = _history(tmp_path, [("r0", "2026-01-01", 12), ("r1", "2026-01-02", 12)])
    rows = json.loads(_results(tmp_path).read_text(encoding="utf-8"))["tasks"]
    dup = tmp_path / "copy-of-r1.json"
    dup.write_text(json.dumps({"run": "r1", "date": "2026-01-02", "tasks": rows}), encoding="utf-8")
    out = predict_json("--refit", hist, dup, "--coef", CONFIG / "predictor.json", "--dry-run", "--holdout-runs", "1")
    assert out["fit"]["n"] == 24
    assert (out["fit"]["holdout"]["n_train"], out["fit"]["holdout"]["n_test"]) == (12, 12)

def test_predict_refit_holdout_orders_runs_by_date_and_skips_rows_without_run(tmp_path):
    hist = _history(tmp_path, [("b-old", "2026-01-01", 8), ("a-new", "2026-02-01", 5), (None, "2026-03-01", 6)])
    cp = run(PREDICT, "--refit", hist, "--coef", CONFIG / "predictor.json", "--dry-run", "--holdout-runs", "1")
    assert cp.returncode in (0, 1), cp.both
    out = json.loads(cp.out)
    assert (out["fit"]["holdout"]["n_train"], out["fit"]["holdout"]["n_test"]) == (8, 5)  # the later date is held out
    assert out["fit"]["n"] == 13
    assert "skips 6 row(s) without a run id" in cp.err

def test_predict_refit_holdout_rejects_zero_runs(tmp_path):
    hist = _history(tmp_path, [("r0", "2026-01-01", 12), ("r1", "2026-01-02", 12)])
    cp = run(PREDICT, "--refit", hist, "--coef", CONFIG / "predictor.json", "--dry-run", "--holdout-runs", "0")
    assert cp.returncode == 2 and "--holdout-runs must be at least 1, got 0" in cp.err

def test_predict_refit_holdout_on_empty_history(tmp_path):
    hist = tmp_path / "history.jsonl"
    hist.write_text("", encoding="utf-8")
    cp = run(PREDICT, "--refit", hist, "--coef", CONFIG / "predictor.json", "--dry-run", "--holdout-runs", "1")
    assert cp.returncode == 2 and "the results hold 0 run(s)" in cp.err

def test_predict_holdout_runs_without_refit_is_a_usage_error(tmp_path):
    cp = run(PREDICT, "--plan", make_plan(tmp_path, [{"id": "T1", "time": 2}]), "--holdout-runs", "1")
    assert cp.returncode == 2 and "--holdout-runs needs --refit" in cp.err

def test_predict_refit_needs_data(tmp_path):
    f = tmp_path / "few.json"
    f.write_text(json.dumps([{"loc": 10, "actual_min": 1.0}]), encoding="utf-8")
    cp = run(PREDICT, "--refit", f, "--coef", CONFIG / "predictor.json", "--dry-run")
    assert cp.returncode == 2 and "at least 4" in cp.err

# ------------------------------------------------- writing-plans skill format
def test_schedule_target_accepts_both_header_forms(tmp_path):
    p1 = make_plan(tmp_path, [{"id": "T1", "time": 3}], header="**Target-min:** 4", name="a.md")
    p2 = make_plan(tmp_path, [{"id": "T1", "time": 3}], header="**Target:** 4 min", name="b.md")
    p3 = make_plan(tmp_path, [{"id": "T1", "time": 3}], header="**Target-min:** 11", name="c.md")
    assert sched(p1)["target_min"] == 4.0 and sched(p1)["target_met"] is False
    assert sched(p2)["target_min"] == 4.0
    assert sched(p3)["target_met"] is True
    cp = pt("lint", "--plan", p1)
    assert cp.returncode == 0 and "MISSED TARGET: predicted 9.6 min vs target 4.0 min" in cp.out

SKILL_FIELDS = {"components": 1, "loc": 120, "tests": "slow", "model": "sonnet"}

# Same time prediction, but docs=30000 gives a predicted context of about 40k (not mergeable).
SKILL_BIG = {"features": "components=1 loc=120 tests=slow model=sonnet docs=30000"}

def test_skill_fields_are_features(tmp_path):
    p = make_plan(tmp_path, [dict(id="T1", time=9, **SKILL_FIELDS)])
    t = predict_json("--plan", p)["tasks"]["T1"]
    assert t["features"] == {"components": 1, "loc": 120, "tests": "slow", "model": "sonnet"}
    assert t["source"] == "features"
    for model in ("opus", "haiku"):
        q = make_plan(tmp_path, [dict(id="T1", **dict(SKILL_FIELDS, model=model))], name=model + ".md")
        assert predict_json("--plan", q)["tasks"]["T1"]["model"] == model

def test_tests_list_is_not_mistaken_for_speed(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "tests": "`test_a`: slow path returns 1; `test_b`: fast path"}])
    t = predict_json("--plan", p)["tasks"]["T1"]
    assert t["source"] == "defaults"  # a test list is not a speed; nothing was read as a feature

def test_predictor_wins_over_stated_time_when_features_present(tmp_path):
    p = make_plan(tmp_path, [dict(id="T1", time=9, **SKILL_FIELDS), {"id": "T2", "time": 1.5}], [("T1", "T2")])
    rep = sched(p)
    assert rep["tasks"]["T1"]["source"] == "features"
    assert rep["tasks"]["T1"]["min"] == pytest.approx(2.5, abs=0.15)  # not the stated 9
    assert rep["tasks"]["T2"]["source"] == "stated" and rep["tasks"]["T2"]["min"] == 1.5  # no features: stated
    forced = sched(p, "--stated")
    assert forced["tasks"]["T1"]["min"] == 9 and forced["tasks"]["T1"]["source"] == "stated"

def test_lint_cap_uses_predicted_time_over_stated(tmp_path):
    # stated 7 min would break the 6-min band, but the features predict ~2.5
    p = make_plan(tmp_path, [dict(id="T1", time=7, **SKILL_BIG)])
    assert pt("lint", "--plan", p).returncode == 0
    assert pt("lint", "--plan", p, "--stated").returncode == 1

def test_lint_warns_without_features_or_time(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1"}, dict(id="T2", ctx=40, **SKILL_BIG), {"id": "T3", "time": 2}])
    cp = pt("lint", "--plan", p)
    assert cp.returncode == 0, cp.both
    assert "WARNING: T1 has no features" in cp.out
    assert "T2 has no features" not in cp.out and "T3 has no features" not in cp.out

def _pred_ctx(tmp_path):
    p = make_plan(tmp_path, [dict(id="T1", ctx=40, **SKILL_BIG)], name="probe_ctx.md")
    return predict_json("--plan", p)["tasks"]["T1"]["est_context"]

def test_predicted_context_wins_over_stated_when_features_present(tmp_path):
    assert _pred_ctx(tmp_path) > 36000
    # stated 24k would make T1 mergeable (variable 6k < 18k); the predicted ~40k does not
    p = make_plan(tmp_path, [dict(id="T1", ctx=24, **SKILL_BIG), {"id": "T2", "ctx": 24}], [("T1", "T2")])
    data = json.loads(pt("taskgraph", "--plan", p, "--format", "full").out)
    assert [m["task"] for m in data["mergeable"]] == ["T2"]       # T2 has no features: stated 24k used
    forced = json.loads(pt("taskgraph", "--plan", p, "--format", "full", "--stated").out)
    assert "T1" in [m["task"] for m in forced["mergeable"]]

def test_lint_notes_stated_context_off_by_more_than_25_percent(tmp_path):
    pred = _pred_ctx(tmp_path)
    near = round(pred / 1000)
    p = make_plan(tmp_path, [dict(id="T1", ctx=near, **SKILL_BIG)], name="near.md")
    cp = pt("lint", "--plan", p)
    assert cp.returncode == 0 and "NOTE: T1 states Est. context" not in cp.out, cp.out
    far = int(pred / 1000 * 0.5)
    p = make_plan(tmp_path, [dict(id="T1", ctx=far, **SKILL_BIG)], name="far.md")
    cp = pt("lint", "--plan", p)
    assert cp.returncode == 0 and f"NOTE: T1 states Est. context {far}k" in cp.out and "predicted value is used" in cp.out

def test_lint_context_ceiling_uses_predicted_when_features_present(tmp_path):
    # stated 85k would break the 80k ceiling, but the features predict about 40k
    p = make_plan(tmp_path, [dict(id="T1", ctx=85, **SKILL_BIG)])
    cp = pt("lint", "--plan", p)
    assert "ceiling" not in cp.out and "NOTE: T1 states Est. context 85k" in cp.out
    assert "T1: Est. context 85k is over the 80k ceiling" in pt("lint", "--plan", p, "--stated").out

def test_letter_prefixed_heading_without_owns_is_prose_not_a_task(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2}, {"id": "S1", "time": 2}], edges=[("T1", "S1")])
    p.write_text(p.read_text(encoding="utf-8").replace("```mermaid", "## Design\n\n### S3 storage\nBuckets.\n\n#### UTF8 handling\nx\n\n```mermaid", 1),
                 encoding="utf-8")
    cp = pt("lint", "--plan", p)
    assert "S3" not in cp.out and "UTF8" not in cp.out, cp.out
    assert sched(p)["critical_path"] == ["T1", "S1"]

def test_commit_task_seams_ignore_non_task_tokens(monkeypatch):
    from superlite.workflow import commit_task
    monkeypatch.setattr(commit_task.nt, "taskgraph_full",
                        lambda plan: {"graph": {"T3": [], "T5": ["T3"]}, "seams": ["T3 -> T5 via S3 upload"]})
    assert commit_task.seams("plan.md") == [("T3", "T5")]

# ------------------------------------------------------------ Removes entries
@pytest.fixture
def removes_fake(monkeypatch):
    """Sets what pt_review.removes_hits returns; SUPERLITE_REAL=1 keeps the real reader."""
    from superlite.workflow import pt_review

    def use(hits):
        if os.environ.get("SUPERLITE_REAL") != "1":
            monkeypatch.setattr(pt_review, "removes_hits", lambda plan: list(hits))
    return use

def removes_plan(tmp_path, removes, edges=(), **remover):
    return make_plan(tmp_path, [
        {"id": "P1", "owns": "a.swift", "produces": "`typealias AnyBoardCard = Card`"},
        dict({"id": "X2", "owns": "x.swift", "removes": removes}, **remover),
    ], edges)

def removes_lines(plan):
    from superlite.workflow import plan_tools
    return plan_tools.removes_warnings(plan_tools.Plan.load(str(plan)))

NO_EDGE = ("WARNING: REMOVES: X2 lists AnyBoardCard from P1, but X2 does not depend on P1; "
           "add the edge P1 --> X2 so the removal lands after it")

def test_removes_no_producer_warns(tmp_path, removes_fake):
    removes_fake([("X2", "kinds", None, [])])
    assert removes_lines(removes_plan(tmp_path, "kinds", [("P1", "X2")])) == [
        "WARNING: REMOVES: X2 lists kinds, which no other task's Produces declares; "
        "name a Produces item of the task that adds it"]

def test_removes_named_producer_missing_warns(tmp_path, removes_fake):
    removes_fake([("X2", "AnyBoardCard", "P9", [])])
    assert removes_lines(removes_plan(tmp_path, "AnyBoardCard (P9)", [("P1", "X2")])) == [
        "WARNING: REMOVES: X2 lists AnyBoardCard, which P9's Produces does not declare; "
        "name a Produces item of the task that adds it"]

def test_removes_without_edge_warns(tmp_path, removes_fake):
    removes_fake([("X2", "AnyBoardCard", None, ["P1"])])
    assert removes_lines(removes_plan(tmp_path, "AnyBoardCard")) == [NO_EDGE]
    assert removes_lines(removes_plan(tmp_path, "AnyBoardCard", [("P1", "X2")])) == []

def test_removes_edge_through_another_task_is_enough(tmp_path, removes_fake):
    removes_fake([("X2", "AnyBoardCard", None, ["P1"])])
    p = make_plan(tmp_path, [
        {"id": "P1", "owns": "a.swift", "produces": "`typealias AnyBoardCard = Card`"},
        {"id": "T3", "owns": "t.swift"},
        {"id": "X2", "owns": "x.swift", "removes": "AnyBoardCard"},
    ], [("P1", "T3"), ("T3", "X2")])
    assert removes_lines(p) == []

def test_removes_of_a_draft_task_is_not_checked(tmp_path, removes_fake):
    removes_fake([("X2", "kinds", None, [])])
    p = removes_plan(tmp_path, "kinds")
    p.write_text(p.read_text(encoding="utf-8").replace("**Removes:** kinds", "**Status:** draft\n**Removes:** kinds"),
                 encoding="utf-8")
    assert removes_lines(p) == []

def test_removes_without_a_plan_path_is_silent(tmp_path, removes_fake):
    from superlite.workflow import plan_tools
    removes_fake([("X2", "kinds", None, [])])
    text = removes_plan(tmp_path, "kinds").read_text(encoding="utf-8")
    assert plan_tools.removes_warnings(plan_tools.Plan(text)) == []

def test_removes_in_lint_output(tmp_path):
    cp = pt("lint", "--plan", removes_plan(tmp_path, "AnyBoardCard"))
    assert [ln for ln in cp.out.splitlines() if "REMOVES:" in ln] == [NO_EDGE], cp.both
    bare = make_plan(tmp_path, [{"id": "P1", "owns": "a.swift"}], name="bare.md")
    cp = pt("lint", "--plan", bare)
    assert cp.out and "REMOVES:" not in cp.both, cp.both
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from superlite.workflow import plan_tools; "
            "out = plan_tools.removes_warnings(plan_tools.Plan.load(sys.argv[2])); "
            "print(out, 'superlite.workflow.pt_review' in sys.modules)")
    cp = subprocess.run([sys.executable, "-c", code, str(SCRIPTS.parents[2] / "src"), str(bare)], capture_output=True, text=True,
                        timeout=120)
    assert cp.stdout.strip() == "[] False", cp.stdout + cp.stderr

def test_template_names_removes():
    text = (ROOT / "skills" / "writing-plans" / "task-template.md").read_text(encoding="utf-8")
    rows = [ln for ln in text.splitlines() if ln.startswith("| `Removes` |")]
    assert len(rows) == 1 and "(Tn)" in rows[0] and "REMOVES:" in rows[0]


# ---- test_stable_split
# Size band, `lint --stable`, interface freeze and stable.json-aware dispatch.
DISPATCH = "dispatch"

NEXT_TASKS = "next_tasks"

PROD = "f(x: int) -> int"

def stable_json(tmp_path):
    return json.loads((tmp_path / ".superlite" / "stable.json").read_text(encoding="utf-8"))

# ---------------------------------------------------------------- size band
def test_config_has_size_band():
    band = json.loads((CONFIG / "predictor.json").read_text(encoding="utf-8"))["size_band"]
    assert band == {"low_min": 1.5, "high_min": 6.0}

def test_band_allows_tasks_the_old_3_min_cap_rejected(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 4}, {"id": "T2", "time": 5.9}])
    cp = pt("lint", "--plan", p)
    assert cp.returncode == 0, cp.both
    assert "SIZE" not in cp.out

def test_band_size_error_above_high(tmp_path):
    cp = pt("lint", "--plan", make_plan(tmp_path, [{"id": "T1", "time": 6.5}]))
    assert cp.returncode == 1
    assert "SIZE: T1 predicted 6.5 min > 6 max; split it along its components" in cp.out

def test_band_merge_note_never_fails(tmp_path):
    cp = pt("lint", "--plan", make_plan(tmp_path, [{"id": "T1", "time": 0.5}, {"id": "T2", "time": 1.0}]))
    assert cp.returncode == 0, cp.both
    assert "NOTE: T1 predicted 0.5 min < 1.5; consider merging with a related task" in cp.out
    assert "NOTE: T2 predicted 1.0 min < 1.5; consider merging with a related task" in cp.out
    assert "lint: ok" in cp.out

def _results_stable_split(tmp_path, secs, overhead_s=None):
    recs = []
    for i, s in enumerate(secs):
        r = {"task": f"T{i + 1}", "components": 1 + i % 3, "loc": 100 + 40 * i, "actual_s": s}
        if overhead_s is not None:
            r["start_overhead_s"] = overhead_s[i]
        recs.append(r)
    f = tmp_path / "res.json"
    f.write_text(json.dumps({"tasks": recs}), encoding="utf-8")
    return f

def _refit(tmp_path, results):
    coef = tmp_path / "predictor.json"
    shutil.copy(CONFIG / "predictor.json", coef)
    cp = run(PREDICT, "--refit", results, "--coef", coef)
    assert cp.returncode == 0, cp.both
    return json.loads(coef.read_text(encoding="utf-8"))["size_band"]

def test_refit_sets_high_from_p90_and_keeps_low_without_overhead(tmp_path):
    band = _refit(tmp_path, _results_stable_split(tmp_path, [101, 108, 207, 290, 302, 445]))
    assert band == {"low_min": 1.5, "high_min": 6.0}  # p90 6.2 min -> 6.0

def test_refit_clamps_high_to_4_and_8(tmp_path):
    assert _refit(tmp_path, _results_stable_split(tmp_path, [60, 70, 80, 90, 100]))["high_min"] == 4.0
    assert _refit(tmp_path, _results_stable_split(tmp_path, [900, 950, 1000, 1100, 1200]))["high_min"] == 8.0

def test_refit_low_is_2_5x_median_overhead(tmp_path):
    secs = [101, 108, 207, 290, 302, 445]
    band = _refit(tmp_path, _results_stable_split(tmp_path, secs, overhead_s=[30, 36, 42, 48, 54, 60]))
    assert band["low_min"] == 1.88  # median 45 s = 0.75 min, x2.5
    assert band["high_min"] == 6.0

def _obs(n_fast, slow_actuals):
    fast = [{"components": 1.0 + i % 2, "loc": 60.0 + 10 * i, "slow": False, "model": "sonnet", "actual": 2.0 + 0.3 * (i % 5),
             "overhead": None} for i in range(n_fast)]
    return fast + [{"components": 1.0, "loc": 140.0, "slow": True, "model": "sonnet", "actual": a, "overhead": None}
                   for a in slow_actuals]

def test_refit_keeps_slow_prior_with_too_few_slow_rows(monkeypatch):
    from superlite.orchestrator import predict
    coef = predict.load_coef(CONFIG / "predictor.json")
    few, _ = predict.refit(_obs(40, [4.3, 8.3, 46.0]), predict.load_models(), coef)  # one outlier among three
    assert few["time"]["slow_tests_min"] == coef["time"]["slow_tests_min"]
    many, _ = predict.refit(_obs(40, [6.0] * predict.SLOW_MIN_ROWS), predict.load_models(), coef)
    assert many["time"]["slow_tests_min"] > coef["time"]["slow_tests_min"] + 1.0  # enough rows: fitted

def test_tests_build_parses_and_adds_no_test_time(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "components": 1, "loc": 140, "tests": "build"},
                             {"id": "T2", "components": 1, "loc": 140, "tests": "fast"}])
    cp = run(PREDICT, "--plan", p, "--coef", CONFIG / "predictor.json")
    tasks = json.loads(cp.out)["tasks"]
    assert tasks["T1"]["features"]["tests"] == "build"
    assert tasks["T1"]["est_time_min"] == tasks["T2"]["est_time_min"]

# ---------------------------------------------------------------- stable split
def _split_plan(tmp_path, edges):
    """T1 is unstable (consumes something nobody produces) but produces f; T2 and T3 consume f."""
    tasks = [
        {"id": "T1", "time": 2, "produces": PROD, "consumes": "ghost(x: int) -> int"},
        {"id": "T2", "time": 2, "consumes": f"{PROD} (T1)"},
        {"id": "T3", "time": 2, "consumes": f"{PROD} (T1)"},
        {"id": "T4", "time": 2},
    ]
    return make_plan(tmp_path, tasks, edges)

def test_stable_unstable_root_reached_only_through_consumes(tmp_path):
    cp = pt("lint", "--stable", "--plan", _split_plan(tmp_path, []))
    assert cp.returncode == 0, cp.both
    data = stable_json(tmp_path)
    assert data["stable"] == ["T2", "T3", "T4"]
    assert [f["task"] for f in data["fix"]] == ["T1"]
    assert "ghost" in data["fix"][0]["reasons"][0]
    assert data["interfaces"]["T2"] == {"consumes": [PROD], "produces": []}
    assert "T1" not in data["interfaces"]
    assert "STABLE: T2 T3 T4" in cp.out

def test_stable_real_edge_to_unstable_task_blocks_dependents(tmp_path):
    cp = pt("lint", "--stable", "--plan", _split_plan(tmp_path, [("T1", "T2"), ("T2", "T3")]))
    assert cp.returncode == 0, cp.both
    data = stable_json(tmp_path)
    assert data["stable"] == ["T4"]
    reasons = {f["task"]: f["reasons"] for f in data["fix"]}
    assert "depends on unstable T1" in reasons["T2"]
    assert "depends on unstable T2" in reasons["T3"]

def test_stable_plan_level_issues_do_not_block(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2}, {"id": "T2", "time": 2}], header="**Target:** 1 min")
    spec = tmp_path / "spec.md"
    spec.write_text("# Spec\n\n## Uncovered Widget\n", encoding="utf-8")
    cp = pt("lint", "--stable", "--plan", p, "--spec", spec)
    data = stable_json(tmp_path)
    assert data["stable"] == ["T1", "T2"] and data["fix"] == []
    assert any(i.startswith("SPEC section") for i in data["plan_issues"])
    assert any(i.startswith("MISSED TARGET") for i in data["plan_issues"])
    assert cp.returncode == 0

def test_stable_size_error_is_attributed_structurally(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 7}, {"id": "T2", "time": 2}])
    pt("lint", "--stable", "--plan", p)
    data = stable_json(tmp_path)
    assert data["stable"] == ["T2"]
    assert data["fix"][0]["task"] == "T1" and data["fix"][0]["reasons"][0].startswith("SIZE: T1")

def test_stable_flagged_chain_members_are_unstable(tmp_path):
    tasks = [{"id": f"T{i}", "time": 1.5} for i in range(1, 6)] + [{"id": f"T{i}", "time": 2} for i in range(6, 16)]
    pt("lint", "--stable", "--plan", make_plan(tmp_path, tasks, [("T1", "T2"), ("T2", "T3"), ("T3", "T4"), ("T4", "T5")]))
    data = stable_json(tmp_path)
    assert "T6" in data["stable"]
    assert {f["task"] for f in data["fix"]} == {"T1", "T2", "T3", "T4", "T5"}
    assert any(i.startswith("CHAIN") for i in data["plan_issues"])
    assert "on flagged CHAIN" in data["fix"][0]["reasons"]

# ---------------------------------------------------------------- interface freeze
def _two(tmp_path, produces):
    return make_plan(tmp_path, [{"id": "T1", "time": 2, "produces": produces}, {"id": "T2", "time": 2}])

def test_frozen_interface_change_is_reported_and_old_entry_kept(tmp_path):
    assert pt("lint", "--stable", "--plan", _two(tmp_path, PROD)).returncode == 0
    (tmp_path / ".superlite" / "progress.md").write_text(  # the freeze keys on dispatch, not on being listed
        "# Progress ledger\n\n- unblocked: dispatched T1 at 10:00:00; waiting on fixes: none\n", encoding="utf-8")
    cp = pt("lint", "--stable", "--plan", _two(tmp_path, "f(x: int, y: int) -> int"))
    assert cp.returncode == 1
    assert ("FROZEN: T1 interface changed after dispatch: Produces: f(x: int) -> int; Consumes: - -> "
            "Produces: f(x: int, y: int) -> int; Consumes: -; add a follow-up fix task") in cp.out
    data = stable_json(tmp_path)
    assert data["interfaces"]["T1"]["produces"] == [PROD]
    assert "T1" in data["stable"]
    assert any(i.startswith("FROZEN: T1") for i in data["plan_issues"])

def test_frozen_applies_to_ledger_dispatched_tasks(tmp_path):
    pt("lint", "--stable", "--plan", _two(tmp_path, PROD))
    f = tmp_path / ".superlite" / "stable.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    data["stable"] = ["T2"]  # T1 no longer listed, but the ledger says it was dispatched
    f.write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / ".superlite" / "progress.md").write_text("# Progress ledger\n\n- commit T1 abc1234567 task t1\n", encoding="utf-8")
    cp = pt("lint", "--stable", "--plan", _two(tmp_path, "f(x: str) -> int"))
    assert "FROZEN: T1 interface changed after dispatch" in cp.out

def test_unchanged_interface_is_not_frozen(tmp_path):
    p = _two(tmp_path, PROD)
    pt("lint", "--stable", "--plan", p)
    cp = pt("lint", "--stable", "--plan", p)
    assert cp.returncode == 0 and "FROZEN" not in cp.out

# ---------------------------------------------------------------- dispatch honours stable.json
def _roots(tmp_path):
    return make_plan(tmp_path, [{"id": "T1", "time": 2}, {"id": "T2", "time": 2}, {"id": "T3", "time": 2}])

def _lines(cp):
    return [ln.split()[0] for ln in cp.out.splitlines() if ln.strip() and not ln.startswith("T0 ")]

def test_dispatch_and_next_tasks_offer_everything_without_stable_json(tmp_path):
    p = _roots(tmp_path)
    assert sorted(_lines(run(NEXT_TASKS, "--plan", p, cwd=tmp_path))) == ["T1", "T2", "T3"]
    cp = run(DISPATCH, "--plan", p, "--pool", tmp_path / "pool.json", "--ledger", tmp_path / "l.md", "--batch", "1", cwd=tmp_path)
    assert sorted(_lines(cp)) == ["T1", "T2", "T3"], cp.both

def test_dispatch_and_next_tasks_offer_only_stable_tasks(tmp_path):
    p = _roots(tmp_path)
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "stable.json").write_text(json.dumps({"stable": ["T1", "T3"]}), encoding="utf-8")
    assert sorted(_lines(run(NEXT_TASKS, "--plan", p, cwd=tmp_path))) == ["T1", "T3"]
    cp = run(DISPATCH, "--plan", p, "--pool", tmp_path / "pool.json", "--ledger", tmp_path / "l.md", cwd=tmp_path)
    assert sorted(_lines(cp)) == ["T1", "T3"], cp.both

def test_stable_json_is_anded_with_the_draft_filter(tmp_path):
    p = _roots(tmp_path)
    text = p.read_text(encoding="utf-8").replace("### T3 task t3", "### T3 task t3 · Status: draft", 1)
    text = text.replace("**Owns:** src/pkg/t3.py", "**Status:** draft\n**Owns:** src/pkg/t3.py")
    p.write_text(text, encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "stable.json").write_text(json.dumps({"stable": ["T2", "T3"]}), encoding="utf-8")
    assert _lines(run(NEXT_TASKS, "--plan", p, cwd=tmp_path)) == ["T2"]

def test_producer_note_after_task_ids_is_not_part_of_the_signature():
    # w3 first draft: "... -> HTTPServer (T14, names only)" was read as return type "HTTPServer (T14, names only)".
    from superlite.workflow import plan_tools as pt
    sig = pt.parse_signature("minisheet.server.create_server(wb, port: int = 0) -> HTTPServer (T14, names only)")
    assert sig["args"] == "wb, port: int = 0"
    assert sig["ret"] == "HTTPServer"
    assert pt.parse_signature("f(x) -> int (T4, T5)")["ret"] == "int"

# ---------------------------------------------------------------- DISPATCH NOW, lint log, rewrites
def _sl(tmp_path):
    return tmp_path / ".superlite"

def _log(tmp_path):
    return [json.loads(ln) for ln in (_sl(tmp_path) / "lint-log.jsonl").read_text(encoding="utf-8").splitlines()]

def _pool(tmp_path, *tasks):
    (_sl(tmp_path) / "pool.json").write_text(json.dumps(
        {"agents": [{"id": "a1", "tasks": list(tasks), "current": tasks[-1] if tasks else None, "busy": True}]}), encoding="utf-8")

def _consumer_plan(tmp_path, t1_produces=PROD, t3_consumes="f(x: int) -> int", t3_title="task t3"):
    tasks = [{"id": "T1", "time": 2, "produces": t1_produces}, {"id": "T2", "time": 2},
             {"id": "T3", "time": 2, "title": t3_title, "consumes": t3_consumes}]
    return make_plan(tmp_path, tasks)

def test_dispatch_now_line_and_lint_log(tmp_path):
    cp = pt("lint", "--stable", "--plan", _two(tmp_path, PROD))
    assert cp.out.rstrip().splitlines()[-1] == "DISPATCH NOW: T1 T2"
    (e,) = _log(tmp_path)
    assert (e["stable"], e["fix"]) == (2, 0)
    assert e["newly_stable"] == ["T1", "T2"] and e["dispatched"] == [] and e["pending"] == ["T1", "T2"]
    assert "time" in e

def test_dispatch_now_skips_dispatched_and_none_when_empty(tmp_path):
    p = _two(tmp_path, PROD)
    pt("lint", "--stable", "--plan", p)
    _pool(tmp_path, "T1")
    cp = pt("lint", "--stable", "--plan", p)
    assert cp.out.rstrip().splitlines()[-1] == "DISPATCH NOW: T2"
    _pool(tmp_path, "T1", "T2")
    cp = pt("lint", "--stable", "--plan", p)
    assert cp.out.rstrip().splitlines()[-1] == "DISPATCH NOW: none"
    last = _log(tmp_path)[-1]
    assert last["dispatched"] == ["T1", "T2"] and last["pending"] == [] and last["newly_stable"] == []

def test_fix_loop_newly_stable_listed_once(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2}, {"id": "T2", "time": 9}, {"id": "T3", "time": 2}])  # T2 oversize
    cp = pt("lint", "--stable", "--plan", p)
    assert cp.out.rstrip().splitlines()[-1] == "DISPATCH NOW: T1 T3" and "T2:" in cp.out
    _pool(tmp_path, "T1", "T3")
    make_plan(tmp_path, [{"id": "T1", "time": 2}, {"id": "T2", "time": 3}, {"id": "T3", "time": 2}])  # edit T2 only
    cp = pt("lint", "--stable", "--plan", p)
    assert cp.out.rstrip().splitlines()[-1] == "DISPATCH NOW: T2"
    assert _log(tmp_path)[-1]["newly_stable"] == ["T2"]

def test_whole_file_rewrite_keeping_dispatched_blocks_is_not_frozen(tmp_path):
    p = _consumer_plan(tmp_path, t3_consumes="g(y: int) -> int")  # T3 consumes nothing produced: FIX
    cp = pt("lint", "--stable", "--plan", p)
    assert cp.out.rstrip().splitlines()[-1] == "DISPATCH NOW: T1 T2"
    _pool(tmp_path, "T1", "T2")
    p = _consumer_plan(tmp_path)  # whole file rewritten, T1 and T2 blocks byte-identical
    cp = pt("lint", "--stable", "--plan", p)
    assert "FROZEN" not in cp.out and cp.returncode == 0, cp.both
    assert cp.out.rstrip().splitlines()[-1] == "DISPATCH NOW: T3"

def test_whole_file_rewrite_changing_dispatched_block_is_frozen(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2, "title": "first"}, {"id": "T2", "time": 2}])
    pt("lint", "--stable", "--plan", p)
    _pool(tmp_path, "T1")
    p = make_plan(tmp_path, [{"id": "T1", "time": 3, "title": "first reworded"}, {"id": "T2", "time": 2}])
    cp = pt("lint", "--stable", "--plan", p)
    assert cp.returncode == 1
    assert "FROZEN: T1 block changed after dispatch" in cp.out
    assert cp.out.rstrip().splitlines()[-1] == "DISPATCH NOW: T2"
    assert _log(tmp_path)[-1]["frozen"] == 1

def test_undispatched_stable_block_may_change(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2, "title": "first"}])
    pt("lint", "--stable", "--plan", p)
    p = make_plan(tmp_path, [{"id": "T1", "time": 3, "title": "first reworded"}])
    cp = pt("lint", "--stable", "--plan", p)
    assert "FROZEN" not in cp.out and cp.returncode == 0

def test_rewrite_dropping_a_dispatched_block_is_frozen(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2}, {"id": "T2", "time": 2}])
    pt("lint", "--stable", "--plan", p)
    _pool(tmp_path, "T1")
    p = make_plan(tmp_path, [{"id": "T2", "time": 2}])
    cp = pt("lint", "--stable", "--plan", p)
    assert "FROZEN: T1 dispatched block was removed" in cp.out


# ---- test_external_repo_cmd
# plan_tools external (#332): the tree, test, commit and done steps of an external repository task.
CHECK = '''import os, sys
fleet = sorted(k for k in os.environ if k.startswith("SUPERLITE_FLEET_"))
print("fleet:", fleet)
print("cwd:", os.getcwd())
sys.exit(int(os.environ.get("CHECK_EXIT", "0")) or (3 if fleet else 0))
'''

PY = shlex.quote(sys.executable)

def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *map(str, args)], capture_output=True, text=True,
                          check=True).stdout.strip()

def shared_repo(tmp_path):
    root = tmp_path / "shared"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "T")
    (root / "src").mkdir()
    (root / "src" / "helper.py").write_text("X = 1\n", encoding="utf-8")
    (root / "check.py").write_text(CHECK, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    return root

def plan_file(tmp_path, root, test=f"{PY} check.py", ship="maxapp ship -C {tree}"):
    plans = tmp_path / "proj" / "docs" / "plans"
    plans.mkdir(parents=True, exist_ok=True)
    p = plans / "2026-11-09-shared-fix.md"
    p.write_text(
        "# Plan\n**Goal:** test.\n**Wave0:** none\n\n```mermaid\nflowchart LR\n  T1[a]\n  T2[b]\n  %% taskgraph\n"
        "  T1 --> T2\n```\n\n"
        f"### T1 shared helper · Est. time 2 min\n**Owns:** src/helper.py, tests/test_helper.py\n**Repo:** {root}\n"
        f"**Repo test:** `{test}`\n**Repo ship:** `{ship}`\n\n"
        "### T2 local · Est. time 2 min\n**Owns:** src/app.py\n\n", encoding="utf-8")
    return p

def ext(p, tid, *args, **env):
    e = {**os.environ, "PYTHONIOENCODING": "utf-8", **env}
    return subprocess.run([sys.executable, str(ENTRY), PLAN_TOOLS, "external", tid, "--plan", str(p), *map(str, args)],
                          capture_output=True, text=True, env=e, timeout=120)

def tree_of(cp):
    return Path(cp.stdout.splitlines()[1][len("tree: "):])

def test_prepare_makes_tree_and_prints_lines(tmp_path):
    root = shared_repo(tmp_path)
    p = plan_file(tmp_path, root)
    cp = ext(p, "T1")
    assert cp.returncode == 0, cp.stderr
    lines = cp.stdout.splitlines()
    tree = tree_of(cp)
    assert lines[0] == f"root: {root.resolve()}"
    assert tree.resolve() == (tmp_path / "proj" / ".superlite" / "repos" / "T1").resolve()
    assert lines[2] == "branch: superlite/shared-fix-t1"
    assert lines[3] == f"test: {PY} check.py"
    assert lines[4] == f"ship: maxapp ship -C {tree}"
    assert git(tree, "rev-parse", "--abbrev-ref", "HEAD") == "superlite/shared-fix-t1"
    assert (tree / "src" / "helper.py").read_text(encoding="utf-8") == "X = 1\n"
    rec = json.loads((tree.parent / "T1.json").read_text(encoding="utf-8"))
    assert rec["base"] == git(root, "rev-parse", "HEAD") and rec["branch"] == "superlite/shared-fix-t1"
    again = ext(p, "T1")
    assert again.returncode == 0 and again.stdout == cp.stdout

def test_test_pass_and_fleet_env_stripped(tmp_path):
    p = plan_file(tmp_path, shared_repo(tmp_path))
    cp = ext(p, "T1", "--test", SUPERLITE_FLEET_ROLE="lead", SUPERLITE_FLEET_WORKER="W3")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    out = cp.stdout.splitlines()
    assert out[-1] == "external T1 test: PASS"
    assert "fleet: []" in out
    assert any(ln.startswith("cwd: ") and ln.endswith(os.path.join(".superlite", "repos", "T1")) for ln in out)

def test_test_fail_exit_code(tmp_path):
    p = plan_file(tmp_path, shared_repo(tmp_path))
    cp = ext(p, "T1", "--test", CHECK_EXIT="5")
    assert cp.returncode == 1
    assert cp.stdout.splitlines()[-1] == "external T1 test: FAIL (exit 5)"

def test_test_timeout(tmp_path):
    p = plan_file(tmp_path, shared_repo(tmp_path), test=f"{PY} -c 'import time; time.sleep(3)'")
    cp = ext(p, "T1", "--test", "--timeout", "0.5")
    assert cp.returncode == 1
    assert cp.stdout.splitlines()[-1] == "external T1 test: FAIL (timeout after 0.5s)"

def test_commit_owned_files_only(tmp_path):
    root = shared_repo(tmp_path)
    p = plan_file(tmp_path, root)
    tree = tree_of(ext(p, "T1"))
    (tree / "src" / "helper.py").write_text("X = 2\n", encoding="utf-8")
    (tree / "tests").mkdir()
    (tree / "tests" / "test_helper.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    (tree / "notes.txt").write_text("scratch\n", encoding="utf-8")
    cp = ext(p, "T1", "--commit")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    sha = git(tree, "rev-parse", "HEAD")
    out = cp.stdout.splitlines()
    assert out[0] == f"T1 {sha[:10]}"
    assert out[1] == f"ship: maxapp ship -C {tree}"
    assert out[2] == f"then: plan_tools external T1 --plan {p} --done"
    assert "left uncommitted (outside Owns): notes.txt" in cp.stderr
    assert git(tree, "show", "--name-only", "--format=%s", "HEAD").splitlines() == [
        "shared helper (T1)", "", "src/helper.py", "tests/test_helper.py"]
    assert git(tree, "status", "--porcelain") == "?? notes.txt"
    assert json.loads((tree.parent / "T1.json").read_text(encoding="utf-8"))["sha"] == sha

def test_commit_nothing_and_no_tree(tmp_path):
    p = plan_file(tmp_path, shared_repo(tmp_path))
    cp = ext(p, "T1", "--commit")
    assert cp.returncode == 2 and "T1: no tree at" in cp.stderr and "run plan_tools external T1 --plan" in cp.stderr
    assert ext(p, "T1").returncode == 0
    cp = ext(p, "T1", "--commit")
    assert cp.returncode == 1 and "nothing to commit for T1" in cp.stderr

def test_done_records_once_and_releases_pool(tmp_path):
    root = shared_repo(tmp_path)
    p = plan_file(tmp_path, root)
    tree = tree_of(ext(p, "T1"))
    (tree / "src" / "helper.py").write_text("X = 2\n", encoding="utf-8")
    assert ext(p, "T1", "--commit").returncode == 0
    sha = git(tree, "rev-parse", "HEAD")
    led, pool = tmp_path / "progress.md", tmp_path / "pool.json"
    pool.write_text(json.dumps({"agents": [{"id": "W1", "busy": True, "current": "T1", "tasks": []}]}), encoding="utf-8")
    cp = ext(p, "T1", "--done", "--ledger", led, "--pool", pool)
    assert cp.returncode == 0, cp.stderr
    assert cp.stdout.splitlines()[0] == f"T1 {sha[:10]} recorded"
    assert led.read_text(encoding="utf-8").splitlines()[-1] == f"- commit T1 {sha[:10]} shared helper (repo {root.resolve()})"
    ag = json.loads(pool.read_text(encoding="utf-8"))["agents"][0]
    assert ag["busy"] is False and "current" not in ag and ag["tasks"] == ["T1"]
    again = ext(p, "T1", "--done", "--ledger", led, "--pool", pool)
    assert again.returncode == 0 and again.stdout.strip() == "T1: already recorded"
    assert led.read_text(encoding="utf-8").count("- commit T1 ") == 1
    d = run(DISPATCH, "--plan", p, "--pool", tmp_path / "pool2.json", "--ledger", led, cwd=p.parent)
    assert "T2" in {t for ln in d.out.splitlines() if ln.strip() for t in ln.split()[0].split(",")}, d.out + d.err

def test_done_needs_a_commit_and_a_known_sha(tmp_path):
    root = shared_repo(tmp_path)
    p = plan_file(tmp_path, root)
    led, pool = tmp_path / "progress.md", tmp_path / "pool.json"
    cp = ext(p, "T1", "--done", "--ledger", led, "--pool", pool)
    assert cp.returncode == 2 and "T1: no commit recorded; run --commit first or pass --sha" in cp.stderr
    cp = ext(p, "T1", "--done", "--sha", "deadbeef", "--ledger", led, "--pool", pool)
    assert cp.returncode == 2 and "T1: commit deadbeef not found in" in cp.stderr
    head = git(root, "rev-parse", "HEAD")
    cp = ext(p, "T1", "--done", "--sha", head, "--ledger", led, "--pool", pool)
    assert cp.returncode == 0 and f"- commit T1 {head[:10]} " in led.read_text(encoding="utf-8")

def test_local_and_unknown_task_refused(tmp_path):
    p = plan_file(tmp_path, shared_repo(tmp_path))
    cp = ext(p, "T2")
    assert cp.returncode == 2 and "T2 is not an external repo task (no **Repo:** line); use commit_task" in cp.stderr
    cp = ext(p, "T9")
    assert cp.returncode == 2 and "unknown task T9" in cp.stderr

def test_reuses_branch_after_tree_removed(tmp_path):
    root = shared_repo(tmp_path)
    p = plan_file(tmp_path, root)
    tree = tree_of(ext(p, "T1"))
    (tree / "src" / "helper.py").write_text("X = 3\n", encoding="utf-8")
    assert ext(p, "T1", "--commit").returncode == 0
    sha = git(tree, "rev-parse", "HEAD")
    git(root, "worktree", "remove", "--force", tree)
    cp = ext(p, "T1")
    assert cp.returncode == 0, cp.stderr
    assert git(tree, "rev-parse", "HEAD") == sha

def test_stale_folder_refused(tmp_path):
    p = plan_file(tmp_path, shared_repo(tmp_path))
    tree = tmp_path / "proj" / ".superlite" / "repos" / "T1"
    tree.mkdir(parents=True)
    (tree / "x").write_text("", encoding="utf-8")
    cp = ext(p, "T1")
    assert cp.returncode == 2 and "exists but is no worktree; remove it" in cp.stderr


# ---- test_external_repo_dispatch
# next_tasks and dispatch know external repository tasks (#332).
PLAN = """# Plan
**Goal:** test.
**Wave0:** none

```mermaid
flowchart LR
  T1[a]
  T2[b]
  T3[c]
  T4[d]
  %% taskgraph
  T1 --> T4
```

### T1 shared helper · Est. time 2 min
**Owns:** src/helper.py, tests/test_helper.py
**Repo:** /abs/shared
**Repo test:** `pytest -q`
**Repo ship:** `maxapp ship -C {tree}`

### T2 local a · Est. time 2 min
**Owns:** src/a.py

### T3 local b · Est. time 2 min
**Owns:** src/b.py

### T4 user · Est. time 2 min
**Owns:** src/helper.py
"""

HINT = ("external=T1 root=/abs/shared: the worker edits its tree (plan_tools external T1); after DONE run "
        "plan_tools external T1 --commit, the printed ship: line, then --done, not commit_task")

def write(tmp_path):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    p = tmp_path / "plan.md"
    p.write_text(PLAN, encoding="utf-8")
    return p

def offered(cp):
    return {t for ln in cp.out.splitlines() if ln.strip() for t in ln.split()[0].split(",")}

def disp(tmp_path, p):
    return run(DISPATCH, "--plan", p, "--pool", tmp_path / "pool.json", "--ledger",
               tmp_path / ".superlite" / "progress.md", cwd=tmp_path)

def test_parse_plan_repo_info(tmp_path):
    info = next_tasks.parse_plan(write(tmp_path))
    assert info["T1"]["repo"] == {"root": "/abs/shared", "test": "pytest -q", "ship": "maxapp ship -C {tree}"}
    assert info["T1"]["owns"] == []
    assert info["T4"]["repo"] is None and info["T4"]["owns"] == ["src/helper.py"]

def test_external_task_never_batched():
    times = {"T1": 2.0, "T2": 2.0, "T3": 2.0}
    local = {t: {"repo": None} for t in times}
    ctrl = dispatch.make_batches(["T1", "T2", "T3"], lambda t: "sonnet", local, times, lambda tr: 200.0)
    assert any(len(g) > 1 and "T1" in g for g in ctrl)
    info = {**local, "T1": {"repo": {"root": "/r", "test": "t", "ship": "s"}}}
    got = dispatch.make_batches(["T1", "T2", "T3"], lambda t: "sonnet", info, times, lambda tr: 200.0)
    assert ["T1"] in got
    assert all(g == ["T1"] or "T1" not in g for g in got)
    assert sorted(t for g in got for t in g) == ["T1", "T2", "T3"]

def test_external_hints_unit():
    info = {"T1": {"repo": {"root": "/abs/shared"}}, "T2": {"repo": None}}
    assert dispatch.external_hints([("T1", "fresh tier=sonnet"), ("T2", "agent=W1 tier=sonnet")], info) == [HINT]
    assert dispatch.external_hints([("T2,T3", "fresh tier=sonnet")], {**info, "T3": {"repo": None}}) == []

def test_dispatch_prints_external_hint(tmp_path):
    p = write(tmp_path)
    cp = disp(tmp_path, p)
    assert cp.returncode == 0, cp.err
    assert any(ln.split()[0] == "T1" for ln in cp.out.splitlines() if ln.strip())
    assert "T4" not in offered(cp)
    assert HINT in cp.err
    assert "external=T2" not in cp.err

def test_dependent_waits_for_ledger_line(tmp_path):
    p = write(tmp_path)
    (tmp_path / ".superlite" / "progress.md").write_text(
        "- commit T1 abcdef1234 shared helper (repo /abs/shared)\n", encoding="utf-8")
    cp = disp(tmp_path, p)
    assert "T4" in offered(cp) and "T1" not in offered(cp)
    assert "external=T1" not in cp.err


# ---- test_external_repo_dispatch_review
# Review checks for external repository tasks in next_tasks and dispatch (#332).
EXT = {"repo": {"root": "/r", "test": "t", "ship": "s"}}

MB = lambda ready, info, **kw: dispatch.make_batches(  # noqa: E731
    ready, lambda t: "sonnet", info, {t: 2.0 for t in ready}, lambda tr: 200.0, **kw)

def test_all_external_ready_one_batch_each():
    got = MB(["T1", "T2"], {"T1": EXT, "T2": EXT})
    assert sorted(got) == [["T1"], ["T2"]]

def test_solo_mode_and_critical_path_keep_external_alone():
    info = {"T1": EXT, "T2": {"repo": None}, "T3": {"repo": None}}
    assert MB(["T1", "T2", "T3"], info, solo_mode=True) == [["T1"], ["T2"], ["T3"]]
    got = MB(["T1", "T2", "T3"], info, cp={"T1"})
    assert ["T1"] in got and sorted(t for g in got for t in g) == ["T1", "T2", "T3"]

def test_hint_for_batch_line_and_unknown_task():
    info = {"T1": {"repo": {"root": "/a"}}, "T2": {"repo": None}, "T3": {"repo": {"root": "/b"}}}
    got = dispatch.external_hints([("T2,T3", "fresh tier=sonnet"), ("T0", "wave0")], info)
    assert len(got) == 1 and got[0].startswith("external=T3 root=/b:")

def test_repo_fields_not_confused_and_fence_ignored(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text("""# Plan
**Goal:** g.

```mermaid
flowchart LR
  T1[a]
  T2[b]
  %% taskgraph
  T1 --> T2
```

### T1 a · Est. time 2 min
**Owns:** a.py
**Repo test:** `pytest -q`

### T2 b · Est. time 2 min
**Owns:** b.py

```text
**Repo:** /fenced
```
""", encoding="utf-8")
    info = next_tasks.parse_plan(p)
    assert info["T1"]["repo"] is None and info["T1"]["owns"] == ["a.py"]
    assert info["T2"]["repo"] is None and info["T2"]["owns"] == ["b.py"]


# ---- test_external_repo_final_fix
def test_prepare_after_tree_folder_deleted(tmp_path):
    root = shared_repo(tmp_path)
    p = plan_file(tmp_path, root)
    tree = tree_of(ext(p, "T1"))
    shutil.rmtree(tree)
    cp = ext(p, "T1")
    assert cp.returncode == 0, cp.stderr
    assert (tree / ".git").exists()

def test_commit_glob_named_outside_file_does_not_unstage_owned(tmp_path):
    root = shared_repo(tmp_path)
    p = plan_file(tmp_path, root)
    tree = tree_of(ext(p, "T1"))
    (tree / "src" / "helper.py").write_text("X = 2\n", encoding="utf-8")
    (tree / "*").write_text("scratch\n", encoding="utf-8")
    cp = ext(p, "T1", "--commit")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert git(tree, "show", "--name-only", "--format=", "HEAD").splitlines() == ["src/helper.py"]

def test_plan_path_with_spaces_quoted_in_then_and_brief(tmp_path):
    root = shared_repo(tmp_path)
    spaced = tmp_path / "my plans"
    spaced.mkdir()
    p = plan_file(spaced, root)
    tree = tree_of(ext(p, "T1"))
    (tree / "src" / "helper.py").write_text("X = 2\n", encoding="utf-8")
    cp = ext(p, "T1", "--commit")
    then = [ln for ln in cp.stdout.splitlines() if ln.startswith("then: ")][0]
    assert f"--plan '{p}' --done" in then
    shutil.rmtree(tree)
    cp = ext(p, "T1", "--commit")
    assert f"--plan '{p}' first" in cp.stderr
    plan = plan_tools.Plan.load(str(p))
    brief = "\n".join(plan_tools.external_brief(str(p), plan.by_id["T1"]))
    assert brief.count(f"--plan '{p}'") == 2


# ---- test_external_repo_plan
# External repository tasks (#332): the **Repo:** fields, the local Owns view and their lint checks.
EDGE = "  T1 --> T2\n"

LOCAL = ("### T2 local user · Est. time 2 min\n**Owns:** src/helper.py, src/app.py\n"
         "**Components:** 1\n**LOC owned:** 20\n**Tests:** fast\n\n")

def head(edges=EDGE, wave0=True):
    return ("# Plan\n**Goal:** test.\n" + ("**Wave0:** none\n" if wave0 else "") + "\n```mermaid\nflowchart LR\n"
            "  T1[a]\n  T2[b]\n  %% taskgraph\n" + edges + "```\n\n")

def shared_repo_external_repo_plan(tmp_path):
    root = tmp_path / "shared"
    root.mkdir(exist_ok=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root

def ext_block(root, test="pytest -q", ship="maxapp ship -C {tree}", owns="src/helper.py, tests/test_helper.py", extra=""):
    lines = ["### T1 shared helper · Est. time 2 min", f"**Owns:** {owns}", f"**Repo:** {root}"]
    if test is not None:
        lines.append(f"**Repo test:** `{test}`")
    if ship is not None:
        lines.append(f"**Repo ship:** `{ship}`")
    return "\n".join(lines) + "\n" + extra + "**Components:** 1\n**LOC owned:** 20\n**Tests:** fast\n\n"

def write_external_repo_plan(tmp_path, text, name="plan.md", **kw):
    proj = tmp_path / "proj"
    proj.mkdir(exist_ok=True)
    p = proj / name
    p.write_text(head(**kw) + text, encoding="utf-8")
    return p

def lint(p):
    return pt("lint", "--plan", p, cwd=p.parent)

def test_repo_fields_and_local_owns(tmp_path):
    root = shared_repo_external_repo_plan(tmp_path)
    plan = plan_tools.Plan.load(str(write_external_repo_plan(tmp_path, ext_block(root) + LOCAL)))
    t1, t2 = plan.by_id["T1"], plan.by_id["T2"]
    assert t1.repo == {"root": str(root), "test": "pytest -q", "ship": "maxapp ship -C {tree}"}
    assert t1.owns == [] and t1.owned_sources == []
    assert t1.written_owns == ["src/helper.py", "tests/test_helper.py"]
    assert t2.repo is None
    assert t2.owns == t2.written_owns == ["src/helper.py", "src/app.py"]

def test_repo_root_resolution(tmp_path, monkeypatch):
    p = write_external_repo_plan(tmp_path, LOCAL)
    monkeypatch.setenv("HOME", str(tmp_path))
    want = (tmp_path / "shared").resolve()
    assert plan_tools.repo_root(str(p), "../shared") == want
    assert plan_tools.repo_root(str(p), "~/shared") == want
    assert plan_tools.repo_root(str(p), str(tmp_path / "x" / ".." / "shared")) == want

def test_complete_external_task_lints_clean(tmp_path):
    root = shared_repo_external_repo_plan(tmp_path)
    cp = lint(write_external_repo_plan(tmp_path, ext_block(root) + LOCAL))
    assert "ISSUE: T1" not in cp.out and "ISSUE: T2" not in cp.out, cp.out

def test_missing_test_and_ship_flagged(tmp_path):
    root = shared_repo_external_repo_plan(tmp_path)
    cp = lint(write_external_repo_plan(tmp_path, ext_block(root, test=None, ship=None) + LOCAL))
    assert "ISSUE: T1: external repo task has no **Repo test:** line (the test command run in its tree)" in cp.out
    assert ("ISSUE: T1: external repo task has no **Repo ship:** line (the commit/ship step, "
            "e.g. maxapp ship -C {tree})") in cp.out

def test_ship_without_tree_or_root_flagged(tmp_path):
    root = shared_repo_external_repo_plan(tmp_path)
    cp = lint(write_external_repo_plan(tmp_path, ext_block(root, ship="maxapp ship") + LOCAL))
    assert ("ISSUE: T1: **Repo ship:** names neither {tree} nor {root}; it would run in the coordinator's "
            "checkout") in cp.out
    assert "names neither" not in lint(write_external_repo_plan(tmp_path, ext_block(root, ship="maxapp ship -C {root}") + LOCAL)).out

def test_root_missing_or_not_git_flagged(tmp_path):
    cp = lint(write_external_repo_plan(tmp_path, ext_block(tmp_path / "nope") + LOCAL))
    assert f"ISSUE: T1: **Repo:** {tmp_path / 'nope'} is not a folder" in cp.out
    plain = tmp_path / "plain"
    plain.mkdir()
    cp = lint(write_external_repo_plan(tmp_path, ext_block(plain) + LOCAL))
    assert f"ISSUE: T1: **Repo:** {plain} is not a git checkout" in cp.out

def test_root_is_this_repository_flagged(tmp_path):
    p = write_external_repo_plan(tmp_path, LOCAL)
    subprocess.run(["git", "init", "-q", str(p.parent)], check=True)
    p.write_text(head() + ext_block(p.parent) + LOCAL, encoding="utf-8")
    assert f"ISSUE: T1: **Repo:** {p.parent} is this repository; drop the Repo lines" in lint(p).out

def test_repo_lines_without_repo_flagged(tmp_path):
    text = ("### T1 x · Est. time 2 min\n**Owns:** src/a.py\n**Repo test:** `pytest`\n"
            "**Components:** 1\n**LOC owned:** 20\n**Tests:** fast\n\n" + LOCAL)
    assert ("ISSUE: T1: **Repo test:** or **Repo ship:** without a **Repo:** line (the other repository's "
            "root)") in lint(write_external_repo_plan(tmp_path, text)).out

def test_external_and_local_same_path_not_a_conflict(tmp_path):
    root = shared_repo_external_repo_plan(tmp_path)
    cp = lint(write_external_repo_plan(tmp_path, ext_block(root, owns="src/helper.py") + LOCAL, edges=""))
    assert "both own" not in cp.out

def test_two_external_tasks_same_root_conflict(tmp_path):
    root = shared_repo_external_repo_plan(tmp_path)
    second = ext_block(root, owns="src/helper.py").replace("### T1 shared helper", "### T2 shared other")
    cp = lint(write_external_repo_plan(tmp_path, ext_block(root, owns="src/helper.py") + second, edges=""))
    assert "ISSUE: T1 and T2 can run in parallel but both own src/helper.py" in cp.out

def test_bare_name_checked_against_repo_root(tmp_path):
    root = shared_repo_external_repo_plan(tmp_path)
    (root / "setup.py").write_text("", encoding="utf-8")
    assert "has no folder" not in lint(write_external_repo_plan(tmp_path, ext_block(root, owns="src/a.py, setup.py") + LOCAL)).out
    cp = lint(write_external_repo_plan(tmp_path, ext_block(root, owns="src/a.py, other.py") + LOCAL))
    assert "T1: Owns entry `other.py` has no folder" in cp.out

def test_no_owns_line_still_flagged(tmp_path):
    root = shared_repo_external_repo_plan(tmp_path)
    text = ext_block(root).replace("**Owns:** src/helper.py, tests/test_helper.py\n", "")
    assert "ISSUE: T1: no **Owns:** line" in lint(write_external_repo_plan(tmp_path, text + LOCAL)).out

def test_incomplete_external_task_is_a_fix_task(tmp_path):
    root = shared_repo_external_repo_plan(tmp_path)
    p = write_external_repo_plan(tmp_path, ext_block(root, test=None) + LOCAL)
    fix = pt("lint", "--stable", "--plan", p, cwd=p.parent).out.split("FIX:")[1]
    assert "T1:" in fix and "**Repo test:**" in fix

def test_startable_waits_for_external_producer(tmp_path):
    root = shared_repo_external_repo_plan(tmp_path)
    prod = "**Produces:** helper.make(x: int) -> int\n"
    cons = LOCAL.replace("**Components:** 1", "**Consumes:** helper.make(x: int) -> int (T1)\n**Components:** 1", 1)
    sd = tmp_path / "proj" / ".superlite"
    ctrl = write_external_repo_plan(tmp_path, ext_block(root, extra=prod).replace(f"**Repo:** {root}\n", "") + cons, name="ctrl.md", wave0=False)
    sd.mkdir(exist_ok=True)
    assert plan_tools.startable(plan_tools.Plan.load(str(ctrl)), sd) == {"T1", "T2"}
    plan = plan_tools.Plan.load(str(write_external_repo_plan(tmp_path, ext_block(root, extra=prod) + cons, wave0=False)))
    assert plan_tools.startable(plan, sd) == {"T1"}
    (sd / "progress.md").write_text("- commit T1 abcdef1234 shared helper\n", encoding="utf-8")
    assert plan_tools.startable(plan, sd) == {"T1", "T2"}

def test_external_brief_lines(tmp_path):
    root = shared_repo_external_repo_plan(tmp_path)
    p = write_external_repo_plan(tmp_path, ext_block(root) + LOCAL)
    plan = plan_tools.Plan.load(str(p))
    lines = plan_tools.external_brief(str(p), plan.by_id["T1"], "/x/sl")
    assert lines == [
        "## External repository",
        f"This task changes another repository: {root.resolve()} (**Repo:** {root}). Owns paths are relative to its tree.",
        f"1. Tree: `/x/sl plan_tools external T1 --plan {p}` makes or reuses the task's worktree of that repository "
        "and prints `tree: <path>`; edit only there.",
        f"2. Verify: `/x/sl plan_tools external T1 --plan {p} --test` runs `pytest -q` in the tree; not run_tests.",
        "3. Do not commit or ship: the coordinator runs `--commit`, the **Repo ship:** step and `--done`.",
    ]
    assert plan_tools.external_brief(None, plan.by_id["T1"])[1].startswith(f"This task changes another repository: {root} ")
    assert "`sl plan_tools external T1 --plan $PLAN --test`" in plan_tools.external_brief(None, plan.by_id["T1"])[3]
    assert plan_tools.external_brief(str(p), plan.by_id["T2"]) == []


# ---- test_external_repo_review_pt
# Review regressions for plan_tools external (B48 T2).
def test_commit_non_ascii_owned_path(tmp_path):
    root = shared_repo(tmp_path)
    p = plan_file(tmp_path, root)
    text = p.read_text(encoding="utf-8").replace("src/helper.py, tests/test_helper.py", "src/hélper.py, src/other.py")
    p.write_text(text, encoding="utf-8")
    tree = tree_of(ext(p, "T1"))
    (tree / "src" / "hélper.py").write_text("Y = 2\n", encoding="utf-8")
    cp = ext(p, "T1", "--commit")
    assert cp.returncode == 0, cp.stderr
    assert "left uncommitted" not in cp.stderr
    assert "hélper.py" in git(tree, "-c", "core.quotepath=false", "show", "--name-only", "--format=", "HEAD")

def test_test_timeout_with_child_returns(tmp_path):
    cmd = f"{PY} -c \"import subprocess,sys; subprocess.Popen([sys.executable,'-c','import time; time.sleep(8)']); time.sleep(8)\""
    cmd = cmd.replace("sys; sub", "sys,time; sub")
    p = plan_file(tmp_path, shared_repo(tmp_path), test=cmd)
    t0 = time.monotonic()
    cp = ext(p, "T1", "--test", "--timeout", "1")
    assert time.monotonic() - t0 < 6
    assert cp.returncode == 1
    assert "timeout after 1s" in cp.stdout

def test_tree_with_spaces_is_quoted_in_ship(tmp_path):
    root = shared_repo(tmp_path)
    spaced = tmp_path / "my plans"
    spaced.mkdir()
    p = plan_file(spaced, root)
    cp = ext(p, "T1")
    assert cp.returncode == 0, cp.stderr
    ship = [ln for ln in cp.stdout.splitlines() if ln.startswith("ship: ")][0]
    assert "'" in ship and "my plans" in ship

def test_lint_empty_repo_value(tmp_path):
    p = plan_file(tmp_path, shared_repo(tmp_path))
    text = p.read_text(encoding="utf-8").replace(f"**Repo:** {tmp_path / 'shared'}", "**Repo:**")
    p.write_text(text, encoding="utf-8")
    cp = run(PLAN_TOOLS, "lint", "--plan", str(p))
    assert "**Repo:** line is empty" in cp.both
    assert "is this repository" not in cp.both


# ---- test_external_repo_review_text
# Review regressions for the external worker text (B48 T4, plan_tools docstring).
SCRIPTS_external_repo_review_text = __import__("pathlib").Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

def test_docstring_names_external():
    assert "external" in plan_tools.__doc__.split("Subcommands implemented here:")[1].splitlines()[0]


# ---- test_lint_adapter_refresh_423
# #423: lint rebuilds (--stable) or reports (plain) a probe adapter that no longer matches the plan's Probe entries.
ROOT_lint_adapter_refresh_423 = Path(__file__).resolve().parents[2]

SCRIPTS_lint_adapter_refresh_423 = ROOT_lint_adapter_refresh_423 / "skills" / "subagent-driven-development" / "scripts"

REL = ".superlite/probes/adapter.py"

def write_plan(root: Path, call: str, name: str = "plan.md") -> Path:
    p = root / name
    p.write_text(f"# p\n\n**Probe entry:** call={call}\n", encoding="utf-8")
    return p

def build(root: Path, plan: Path) -> Path:
    assert pt_review.main(["adapter", "--plan", str(plan), "--root", str(root)]) == 0
    return root / REL

def literal(path: Path, name: str):
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == name for t in node.targets):
            return ast.literal_eval(node.value)
    return None

def root_line(path: Path) -> str:
    return next(ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.startswith("ROOT = "))

def test_current_adapter_quiet(tmp_path):
    plan = write_plan(tmp_path, "a.parse")
    adapter = build(tmp_path, plan)
    before = adapter.read_text(encoding="utf-8")
    assert plan_tools.refresh_adapter(str(plan)) == ""
    assert adapter.read_text(encoding="utf-8") == before

def test_rebuilds_after_entry_change(tmp_path):
    plan = write_plan(tmp_path, "a.parse")
    adapter = build(tmp_path, plan)
    root_before = root_line(adapter)
    write_plan(tmp_path, "a.parse2")
    line = plan_tools.refresh_adapter(str(plan))
    assert line == f"ADAPTER: rebuilt {REL} (the plan's Probe entries changed)"
    assert literal(adapter, "ENTRIES") == pt_review.plan_entries(pt_review.parse_plan(plan))
    assert literal(adapter, "ENTRIES")[0]["call"] == "a.parse2"
    assert root_line(adapter) == root_before

def test_no_write_says_run(tmp_path):
    plan = write_plan(tmp_path, "a.parse")
    adapter = build(tmp_path, plan)
    before = adapter.read_text(encoding="utf-8")
    write_plan(tmp_path, "a.parse2")
    sl = (SCRIPTS_lint_adapter_refresh_423 / "sl").as_posix()
    line = plan_tools.refresh_adapter(str(plan), write=False)
    assert line == f"RUN: {sl} plan_tools adapter --plan {plan.resolve()} (the probe adapter is stale: the plan's Probe entries changed)"
    assert adapter.read_text(encoding="utf-8") == before

def test_removed_without_entries(tmp_path):
    plan = write_plan(tmp_path, "a.parse")
    adapter = build(tmp_path, plan)
    plan.write_text("# p\n\nno entries\n", encoding="utf-8")
    line = plan_tools.refresh_adapter(str(plan))
    assert line == f"ADAPTER: removed {REL} (the plan has no Probe entry lines)"
    assert not adapter.exists()

def test_hand_written_and_other_plan_left(tmp_path):
    plan = write_plan(tmp_path, "a.parse")
    adapter = build(tmp_path, plan)
    other = write_plan(tmp_path, "a.parse", "other.md")
    adapter.write_text("ENTRIES = []\nPLAN = %r\n" % str(plan.resolve()), encoding="utf-8")
    hand = adapter.read_text(encoding="utf-8")
    assert plan_tools.refresh_adapter(str(plan)) == ""
    assert adapter.read_text(encoding="utf-8") == hand
    adapter = build(tmp_path, other)
    write_plan(tmp_path, "a.parse2")
    mine = adapter.read_text(encoding="utf-8")
    assert plan_tools.refresh_adapter(str(plan)) == ""
    assert adapter.read_text(encoding="utf-8") == mine

def stale_project(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("def parse(text):\n    return text\n\n\ndef parse2(text):\n    return text\n", encoding="utf-8")
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "src/a.py, tests/test_a.py"}])
    text = plan.read_text(encoding="utf-8")
    plan.write_text(text + "\n**Probe entry:** call=a.parse\n", encoding="utf-8")
    adapter = build(tmp_path, plan)
    plan.write_text(text + "\n**Probe entry:** call=a.parse2\n", encoding="utf-8")
    return plan, adapter

def test_lint_stable_prints_rebuilt(tmp_path):
    plan, adapter = stale_project(tmp_path)
    cp = pt("lint", "--stable", "--plan", plan, cwd=tmp_path)
    assert f"ADAPTER: rebuilt {REL} (the plan's Probe entries changed)" in cp.out, cp.both
    assert literal(adapter, "ENTRIES")[0]["call"] == "a.parse2"

def test_plain_lint_prints_run(tmp_path):
    plan, adapter = stale_project(tmp_path)
    before = adapter.read_text(encoding="utf-8")
    base = pt("lint", "--plan", plan, cwd=tmp_path)
    assert f"RUN: {(SCRIPTS_lint_adapter_refresh_423 / 'sl').as_posix()} plan_tools adapter --plan {plan.resolve()} (the probe adapter is stale" in base.out, base.both
    assert adapter.read_text(encoding="utf-8") == before
    assert base.returncode in (0, 1)

def test_rebuild_recomputes_import_roots(tmp_path):
    plan = write_plan(tmp_path, "a.parse")
    adapter = build(tmp_path, plan)
    assert literal(adapter, "IMPORT_ROOTS") == []
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "a.py").write_text("def parse(t):\n    return t\n", encoding="utf-8")
    (tmp_path / ".superlite" / "test-cmd.json").write_text('{"pythonpath": ["lib"]}', encoding="utf-8")
    write_plan(tmp_path, "a.parse2")
    assert plan_tools.refresh_adapter(str(plan)).startswith("ADAPTER: rebuilt")
    assert literal(adapter, "IMPORT_ROOTS") == ["lib"]


# ---- test_lint_tests_cmd_475
# #475: lint rejects a task whose verify paths the project's test command cannot run, unless it names `cmd=`.
def project(tmp_path, owns="tests/hooks/test.sh", tests="fast", extra="", marker=True, status=""):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    if marker:
        (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    p = tmp_path / "plan.md"
    p.write_text("\n".join([
        "# Plan", "**Goal:** test.", "", "```mermaid", "flowchart LR", "  T1[a]", "  %% taskgraph", "```", "",
        "### T1 hook · Complexity 1", f"**Owns:** {owns}", f"**Tests:** {tests}", "**Components:** 1", "**LOC owned:** 20",
        *([f"**Status:** {status}"] if status else []), extra, ""]), encoding="utf-8")
    return p

def issues_of(p):
    plan = plan_tools.Plan.load(str(p))
    issues, warns = plan_tools.lint_plan(plan, plan_tools.build_parser().parse_args(["lint", "--plan", str(p)]))
    return [str(i) for i in issues], warns

def found(p):
    return [i for i in issues_of(p)[0] if i.startswith("TESTS:")]

def test_shell_test_in_python_project_is_an_issue(tmp_path):
    p = project(tmp_path)
    hits = found(p)
    assert len(hits) == 1
    assert "TESTS: T1 verifies with tests/hooks/test.sh" in hits[0]
    assert "cmd=bash tests/hooks/test.sh" in hits[0] and "(pytest)" in hits[0]
    cp = pt("lint", "--plan", p, "--stable")
    fix = cp.out.split("FIX:")[1]
    assert "T1" in fix and "TESTS:" in fix

def test_cmd_silences_it(tmp_path):
    p = project(tmp_path, tests="fast cmd=bash tests/hooks/test.sh")
    assert found(p) == []

def test_build_and_draft_skipped(tmp_path):
    assert found(project(tmp_path, tests="build")) == []

def test_draft_skipped(tmp_path):
    plan = plan_tools.Plan.load(str(project(tmp_path, status="draft")))
    assert plan.tasks[0].status == "draft"
    assert plan_tools.tests_issues(plan, tmp_path) == []

def test_python_tests_pass(tmp_path):
    assert found(project(tmp_path, owns="src/a.py, tests/test_a.py")) == []

def test_unknown_runner_checks_nothing(tmp_path):
    p = project(tmp_path, marker=False)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "shell", "test": "bats tests"}), encoding="utf-8")
    assert found(p) == []

def test_no_root_is_empty(tmp_path):
    plan = plan_tools.Plan.load(str(project(tmp_path)))
    assert plan_tools.tests_issues(plan, None) == []

def test_platform_slow_cmd_counts_as_slow(tmp_path):
    p = project(tmp_path, owns="src/a.py, tests/test_a.py", tests="slow cmd=xcodebuild build -destination 'generic/platform=iOS'",
                extra="Code behind `#if os(iOS)` needs the iOS build.")
    assert not [w for w in issues_of(p)[1] if "PLATFORM:" in w]

def test_tests_issues_contract_returns_issue_list(tmp_path):
    p = project(tmp_path)
    plan = plan_tools.Plan.load(str(p))
    got = plan_tools.tests_issues(plan, tmp_path)
    assert got and all(isinstance(i, plan_tools.Issue) for i in got)
    assert plan_tools.tests_issues.__annotations__["return"] == "list[Issue]"


# ---- test_lint_cmd_shell_801
# #801: lint rejects a Tests cmd= that is not valid shell.
def shell_issues(p):
    return [i for i in issues_of(p)[0] if i.startswith("TESTS: T1 cmd=")]

def test_prose_after_cmd_rejected(tmp_path):
    p = project(tmp_path, tests="slow cmd=swift test --filter X (then FOO=off swift test --triple arm64-apple-ios)")
    hits = shell_issues(p)
    assert len(hits) == 1 and hits[0].startswith("TESTS: T1 cmd= is not valid shell")

def test_joined_cmd_accepted(tmp_path):
    p = project(tmp_path, tests="slow cmd=swift test --filter X && xcodebuild build -destination 'generic/platform=iOS'")
    assert shell_issues(p) == []
    assert shell_issues(project(tmp_path, tests="fast cmd=bash tests/hooks/test.sh")) == []

def test_quoted_paren_accepted(tmp_path):
    assert shell_issues(project(tmp_path, tests="""fast cmd=python3 -c 'print("(x")'""")) == []

def test_draft_task_not_checked(tmp_path):
    p = project(tmp_path, tests="slow cmd=swift test --filter X (then FOO=off swift test)", status="draft")
    assert shell_issues(p) == []

def test_checked_without_test_command(tmp_path):
    p = project(tmp_path, tests="slow cmd=swift test --filter X (then FOO=off swift test)", marker=False)
    assert len(shell_issues(p)) == 1


# ---- test_shape (helpers only)
def task_shape(tid, produces=None, consumes=None, eg=(), comps=1, loc=100):
    lines = [f"### {tid} task {tid.lower()} · Complexity 3 · Est. context 30k", f"**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py",
             f"**Components:** {comps}", f"**LOC owned:** {loc}", "**Tests:** fast"]
    if produces:
        lines.append(f"**Produces:** {produces}")
    lines += [f"e.g. {x}" for x in eg]
    if consumes:
        lines.append(f"**Consumes:** {consumes}")
    return "\n".join(lines) + "\n\n"

def plan(tmp_path, tasks, edges, name="plan.md"):
    head = ("# Plan\n**Goal:** x.\n**Tech stack:** TypeScript\n\n```mermaid\n%% taskgraph\nflowchart LR\n"
            + "".join(f"  {a} --> {b}\n" for a, b in edges) + "```\n\n")
    p = tmp_path / name
    p.write_text(head + "".join(tasks), encoding="utf-8")
    return p

PARSE = "lang.parse(src: string) -> Ast"

EG = 'lang.parse("1+2") -> Binary("+", Num(1), Num(2))'

def two(tmp_path, eg=(), ret="Ast", name="plan.md", extra_edge=True):
    prod = f"lang.parse(src: string) -> {ret}"
    cons = f"lang.parse(src: string) -> {ret}"
    return plan(tmp_path, [task_shape("T1", prod, eg=eg), task_shape("T2", None, cons)], [("T1", "T2")] if extra_edge else [], name)

def issues(p, *extra):
    return run("plan_tools", "lint", "--plan", p, *extra).out


# ---- test_lint_consumes_existing_1380
# #1380: Consumes of existing code, both fixes named, Coverage off for SPEC lines, MISSED TARGET parts.
LOAD = "load(path: str) -> dict"

def lint_lint_consumes_existing_1380(p, *extra):
    return run("plan_tools", "lint", "--plan", p, *extra).out

def consumer(tmp_path, consumes, name="plan.md"):
    return plan(tmp_path, [task_shape("T1"), task_shape("T2", None, consumes)], [("T1", "T2")], name)

def consumes_of(p):
    return plan_tools.Plan.load(str(p)).by_id["T2"].consumes

@pytest.mark.parametrize("entry", [f"{LOAD} (existing)", f"existing {LOAD}", f"{LOAD} (exists)", f"Existing {LOAD}",
                                   f"{LOAD} (EXISTING)", "none (reads only the plan file)", "None"])
def test_dropped_entries(tmp_path, entry):
    p = consumer(tmp_path, entry)
    out = lint_lint_consumes_existing_1380(p)
    assert "no Produces line defines it" not in out
    assert "EXAMPLE" not in out and "EDGE" not in out and "seam" not in out.lower()
    assert consumes_of(p) == []

@pytest.mark.parametrize("entry", ["nonetheless(x: int) -> int", "Foo(existing: int) -> int"])
def test_lookalikes_stay_calls(tmp_path, entry):
    p = consumer(tmp_path, entry)
    assert consumes_of(p) == [entry]
    assert "no Produces line defines it" in lint_lint_consumes_existing_1380(p)

def test_unknown_consumes_names_both_fixes(tmp_path):
    out = lint_lint_consumes_existing_1380(consumer(tmp_path, "missing_fn(x: int) -> int"))
    line = next(x for x in out.splitlines() if "no Produces line defines it" in x)
    assert "(existing)" in line and "drop the entry" in line

def test_example_names_both_fixes(tmp_path):
    p = plan(tmp_path, [task_shape("T1", PARSE), task_shape("T2", None, PARSE)], [("T1", "T2")])
    line = next(x for x in lint_lint_consumes_existing_1380(p).splitlines() if "EXAMPLE:" in x)
    assert "add e.g. lines under T1's Produces" in line and "mark it (existing)" in line
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "progress.md").write_text("- unblocked: dispatched T1\n", encoding="utf-8")
    line = next(x for x in lint_lint_consumes_existing_1380(p).splitlines() if "EXAMPLE:" in x)
    assert "-->|hard|" in line and "mark it (existing)" in line

def test_coverage_off_silences_spec_lines(tmp_path):
    spec = tmp_path / "spec.md"
    spec.write_text("# S\n\n## Uncovered part\nx\n", encoding="utf-8")
    p = consumer(tmp_path, "None")
    assert "SPEC section 'Uncovered part'" in lint_lint_consumes_existing_1380(p, "--spec", spec)
    off = consumer(tmp_path, "None", "off.md")
    off.write_text(off.read_text(encoding="utf-8").replace("**Goal:** x.", "**Goal:** x.\n**Coverage:** off"), encoding="utf-8")
    assert "SPEC section" not in lint_lint_consumes_existing_1380(off, "--spec", spec)
    assert "spec not found" in lint_lint_consumes_existing_1380(off, "--spec", tmp_path / "nope.md")
    spec.write_text("# S\n\n**Coverage:** off\n\n## Uncovered part\nx\n", encoding="utf-8")
    assert "SPEC section" not in lint_lint_consumes_existing_1380(p, "--spec", spec)

def test_missed_target_names_parts(tmp_path):
    tasks = [{"id": "T1", "time": 3}, {"id": "T5", "time": 3}]
    p = make_plan(tmp_path, tasks, [("T1", "T5")], header="**Target-min:** 4")
    rep = sched(p)
    line = next(x for x in lint_lint_consumes_existing_1380(p).splitlines() if "MISSED TARGET" in x)
    assert line.endswith(f"(build {rep['build_min']:.1f} + tail {rep['tail_min']:.1f} + final review {rep['final_review_min']:.1f} min; the gantt draws the build only)")


# ---- test_lint_dispatch_now
# lint --stable: DISPATCH NOW names startable tasks only; the freeze keys on dispatch, not on being listed.
def two_lint_dispatch_now(tmp_path, produces=PROD, edges=(("T1", "T2"),), extra=()):
    return make_plan(tmp_path, [{"id": "T1", "time": 2, "produces": produces}, {"id": "T2", "time": 2}, *extra], edges)

def ledger(tmp_path, text):
    d = tmp_path / ".superlite"
    d.mkdir(exist_ok=True)
    (d / "progress.md").write_text("# Progress ledger\n\n" + text, encoding="utf-8")

def lint_lint_dispatch_now(p):
    return pt("lint", "--stable", "--plan", p)

def line(cp, prefix):
    return next((x for x in cp.out.splitlines() if x.startswith(prefix)), "")

def test_waiting_task_not_in_dispatch_now(tmp_path):
    cp = lint_lint_dispatch_now(two_lint_dispatch_now(tmp_path))
    assert "DISPATCH NOW: T1" in cp.out and "DISPATCH NOW: T1 T2" not in cp.out
    assert "STABLE: T1 T2" in cp.out
    then = line(cp, "THEN LOG")
    assert "T1" in then and "T2" not in then

def test_ready_after_commit(tmp_path):
    ledger(tmp_path, "- commit T1 abc1234567 task t1\n")
    cp = lint_lint_dispatch_now(two_lint_dispatch_now(tmp_path))
    assert "DISPATCH NOW: T2" in cp.out

def test_send_before_edit_ready_only(tmp_path):
    p = two_lint_dispatch_now(tmp_path, extra=[{"id": "T3", "time": 9}])
    cp = lint_lint_dispatch_now(p)
    send = line(cp, "SEND BEFORE ANY PLAN EDIT")
    assert "T1" in send and "T2" not in send, cp.out

def test_pending_field_ready_only(tmp_path):
    lint_lint_dispatch_now(two_lint_dispatch_now(tmp_path))
    rec = [json.loads(x) for x in (tmp_path / ".superlite" / "lint-log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rec[-1]["pending"] == ["T1"]

def test_draft_not_dispatched(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2}, {"id": "T2", "time": 2}])
    p.write_text(p.read_text(encoding="utf-8").replace("### T2 task t2 · Complexity 3 (O-1) · Est. context 40k\n",
                                                       "### T2 task t2 · Complexity 3 (O-1) · Est. context 40k\n**Status:** draft\n"),
                 encoding="utf-8")
    cp = lint_lint_dispatch_now(p)
    assert "DISPATCH NOW: T1" in cp.out and "T2" not in line(cp, "DISPATCH NOW")

def test_listed_never_sent_not_frozen(tmp_path):
    lint_lint_dispatch_now(two_lint_dispatch_now(tmp_path))
    cp = lint_lint_dispatch_now(two_lint_dispatch_now(tmp_path, produces="f(x: str) -> int"))
    assert "FROZEN" not in cp.out, cp.out

def test_sent_task_still_frozen(tmp_path):
    lint_lint_dispatch_now(two_lint_dispatch_now(tmp_path))
    ledger(tmp_path, "- unblocked: dispatched T1 at 10:00:00; waiting on fixes: none\n")
    cp = lint_lint_dispatch_now(two_lint_dispatch_now(tmp_path, produces="f(x: str) -> int"))
    assert "FROZEN: T1 interface changed after dispatch" in cp.out

def test_finish_no_false_never_dispatched(tmp_path):
    import sys
    from helpers import SCRIPTS
    from superlite.workflow import finish
    p = two_lint_dispatch_now(tmp_path)
    lint_lint_dispatch_now(p)
    ledger(tmp_path, "- unblocked: dispatched T1 at 10:00:00; waiting on fixes: none\n")
    lint_lint_dispatch_now(p)
    out = finish.unblocked_report(tmp_path / ".superlite" / "progress.md", tmp_path / ".superlite" / "lint-log.jsonl")
    assert out.startswith("unblocked: yes"), out

def test_start_first_when_all_stable_wait(tmp_path):
    p = two_lint_dispatch_now(tmp_path)
    base = lint_lint_dispatch_now(p)
    assert "START FIRST" in base.out, base.out
    for f in (tmp_path / ".superlite" / "briefs").glob("wave0.md"):
        f.unlink()
    ledger(tmp_path, "- unblocked: dispatched T1 at 10:00:00; waiting on fixes: none\n")
    cp = lint_lint_dispatch_now(p)
    assert "DISPATCH NOW: none" in cp.out
    assert "START FIRST" in cp.out, cp.out

def test_hard_edge_waits_despite_consumes(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2, "produces": PROD}, {"id": "T2", "time": 2, "consumes": PROD}], ())
    p.write_text(p.read_text(encoding="utf-8").replace("flowchart LR\n", "flowchart LR\n  T1 -->|hard| T2\n"), encoding="utf-8")
    ledger(tmp_path, "- commit T0 abc1234567 skeleton\n")
    cp = lint_lint_dispatch_now(p)
    assert "DISPATCH NOW: T1" in cp.out and "DISPATCH NOW: T1 T2" not in cp.out, cp.out


# ---- test_lint_frozen_sent_1315
# lint --stable compares a dispatched block with the block as sent (.superlite/sent.json), not as last linted (#1315).
NEW = "f(x: str) -> int"

def sl_dir(tmp_path):
    return tmp_path / ".superlite"

def lint_lint_frozen_sent_1315(p):
    return pt("lint", "--stable", "--plan", p)

def note(p, tid, text="a note"):
    """Add a Notes line to one task block."""
    line = f"**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py\n"
    src = p.read_text(encoding="utf-8")
    assert line in src
    p.write_text(src.replace(line, f"{line}**Notes:** {text}\n"), encoding="utf-8")

def send(tmp_path, p, *ids):
    plan_tools.record_sent(sl_dir(tmp_path), str(p), list(ids))

def dispatch_lint_frozen_sent_1315(tmp_path, *ids):
    sl_dir(tmp_path).mkdir(exist_ok=True)
    (sl_dir(tmp_path) / "progress.md").write_text(f"# Progress ledger\n\n- unblocked: dispatched {' '.join(ids)} \n", encoding="utf-8")

def stable(tmp_path):
    return json.loads((sl_dir(tmp_path) / "stable.json").read_text(encoding="utf-8"))

def sent(tmp_path):
    return json.loads((sl_dir(tmp_path) / "sent.json").read_text(encoding="utf-8"))

def block(p, tid):
    return plan_tools.block_hash(plan_tools.Plan.load(str(p)).by_id[tid])

def test_edit_before_send_no_frozen(tmp_path):
    p = plan_lint_frozen_sent_1315(tmp_path)
    lint_lint_frozen_sent_1315(p)
    note(p, "T1")
    send(tmp_path, p, "T1")
    dispatch_lint_frozen_sent_1315(tmp_path, "T1")
    cp = lint_lint_frozen_sent_1315(p)
    assert "FROZEN:" not in cp.out, cp.out
    assert stable(tmp_path)["blocks"]["T1"] == block(p, "T1")

def test_edit_after_send_still_frozen(tmp_path):
    p = plan_lint_frozen_sent_1315(tmp_path)
    lint_lint_frozen_sent_1315(p)
    send(tmp_path, p, "T1")
    dispatch_lint_frozen_sent_1315(tmp_path, "T1")
    note(p, "T1")
    cp = lint_lint_frozen_sent_1315(p)
    assert "FROZEN: T1 block changed after dispatch" in cp.out, cp.out
    again = lint_lint_frozen_sent_1315(p)
    assert "FROZEN: T1 block changed after dispatch" in again.out, again.out

def test_interface_edit_before_send_no_frozen(tmp_path):
    lint_lint_frozen_sent_1315(plan_lint_frozen_sent_1315(tmp_path))
    p = plan_lint_frozen_sent_1315(tmp_path, produces=NEW)
    send(tmp_path, p, "T1")
    dispatch_lint_frozen_sent_1315(tmp_path, "T1")
    cp = lint_lint_frozen_sent_1315(p)
    assert "FROZEN: T1 interface changed" not in cp.out, cp.out
    assert stable(tmp_path)["interfaces"]["T1"]["produces"] == [NEW]

def test_record_for_undispatched_task_ignored(tmp_path):
    p = plan_lint_frozen_sent_1315(tmp_path)
    lint_lint_frozen_sent_1315(p)
    send(tmp_path, p, "T2")
    dispatch_lint_frozen_sent_1315(tmp_path, "T1")
    note(p, "T2")
    cp = lint_lint_frozen_sent_1315(p)
    assert "FROZEN: T2" not in cp.out, cp.out
    assert stable(tmp_path)["blocks"]["T2"] == block(p, "T2")

def test_sent_task_new_since_last_lint_is_checked(tmp_path):
    lint_lint_frozen_sent_1315(plan_lint_frozen_sent_1315(tmp_path))
    p = plan_lint_frozen_sent_1315(tmp_path, ids=("T1", "T2", "T3"))
    send(tmp_path, p, "T3")
    dispatch_lint_frozen_sent_1315(tmp_path, "T3")
    note(p, "T3")
    cp = lint_lint_frozen_sent_1315(p)
    assert "FROZEN: T3 block changed after dispatch" in cp.out, cp.out

def test_record_sent_merges_and_skips_unknown(tmp_path):
    p = plan_lint_frozen_sent_1315(tmp_path)
    send(tmp_path, p, "T1")
    first = sent(tmp_path)
    task = plan_tools.Plan.load(str(p)).by_id["T1"]
    assert first == {"T1": {"block": block(p, "T1"), "interface": plan_tools.task_interface(task)}}
    send(tmp_path, p, "T0", "T2")
    assert sorted(sent(tmp_path)) == ["T1", "T2"] and sent(tmp_path)["T1"] == first["T1"]
    note(p, "T1")
    send(tmp_path, p, "T1")
    assert sent(tmp_path)["T1"]["block"] == block(p, "T1") != first["T1"]["block"]

def test_record_sent_replaces_corrupt_file(tmp_path):
    p = plan_lint_frozen_sent_1315(tmp_path)
    sl_dir(tmp_path).mkdir(exist_ok=True)
    for bad in ("{", "[1]"):
        (sl_dir(tmp_path) / "sent.json").write_text(bad, encoding="utf-8")
        send(tmp_path, p, "T1")
        assert list(sent(tmp_path)) == ["T1"]

def test_record_sent_never_raises(tmp_path, capsys):
    p = plan_lint_frozen_sent_1315(tmp_path)
    send(tmp_path, p, "T1")
    before = sent(tmp_path)
    assert plan_tools.record_sent(sl_dir(tmp_path), str(tmp_path / "missing.md"), ["T1"]) is None
    assert capsys.readouterr().err.startswith("record_sent:")
    assert sent(tmp_path) == before


# ---- test_lint_held_reserved
# lint: an Owns entry equal to the build report is flagged; `lint --stable` prints HELD lines for held tasks.
ISSUE = "T1: Owns `{}` is the build report"

def lint_lint_held_reserved(tmp_path, owns, *extra):
    p = make_plan(tmp_path, [{"id": "T1", "owns": owns}])
    return run(PLAN_TOOLS, "lint", *extra, "--plan", p, cwd=tmp_path)

def test_reserved_build_report_flagged(tmp_path):
    out = lint_lint_held_reserved(tmp_path, "plan.build-report.md, tests/test_a.py").both
    assert ISSUE.format("plan.build-report.md") in out
    stable = lint_lint_held_reserved(tmp_path, "plan.build-report.md, tests/test_a.py", "--stable").out
    assert "FIX" in stable and "T1" in stable.split("FIX", 1)[1]

def test_reserved_json_flagged(tmp_path):
    assert ISSUE.format("plan.build-report.json") in lint_lint_held_reserved(tmp_path, "plan.build-report.json, tests/test_a.py").both

def test_plan_task_report_name_not_flagged(tmp_path):
    assert "is the build report" not in lint_lint_held_reserved(tmp_path, "plan.report.md, tests/test_a.py").both

def test_reserved_with_note_and_ticks_flagged(tmp_path):
    assert ISSUE.format("plan.build-report.md") in lint_lint_held_reserved(tmp_path, "`plan.build-report.md` (closing report)").both

def test_lint_stable_held_line(tmp_path):
    p = plan_lint_held_reserved(tmp_path, "**Tech stack:** Python", "x", PY_lint_held_reserved)
    sd = tmp_path / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text("- commit T0 abcdef1234 skeleton\n- Hold T1: ssh sign-in\n", encoding="utf-8")
    out = run("plan_tools", "lint", "--stable", "--plan", p, cwd=tmp_path).out
    lines = out.rstrip().splitlines()
    assert "HELD: T1 (ssh sign-in; `sl hold --release T1` puts it back)" in lines
    assert lines[-1] == "DISPATCH NOW: none"
    assert not any(ln.startswith("THEN LOG") and "T1" in ln for ln in lines)
    with open(sd / "progress.md", "a", encoding="utf-8") as f:
        f.write("- Release T1\n")
    again = run("plan_tools", "lint", "--stable", "--plan", p, cwd=tmp_path).out
    last = again.rstrip().splitlines()[-1]
    assert "HELD:" not in again and last.startswith("DISPATCH NOW: T1")

def test_lint_stable_committed_held_task_does_not_block_dependents(tmp_path):
    p = plan_lint_held_reserved(tmp_path, "**Tech stack:** Python", "x", PY_lint_held_reserved)
    sd = tmp_path / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text(
        "- commit T0 abcdef1234 skeleton\n- Hold T1: ssh sign-in\n- commit T1 abcdef2345 slug\n", encoding="utf-8")
    out = run("plan_tools", "lint", "--stable", "--plan", p, cwd=tmp_path).out
    assert "HELD:" not in out
    assert out.rstrip().splitlines()[-1].startswith("DISPATCH NOW: T2")


# ---- test_lint_index_1592
# #1592: INDEX warns on a new note whose folder index the task does not own.
def repo(tmp_path, files):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=env, capture_output=True)
    for rel, body in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    return tmp_path

def notes(tmp_path, tasks, edges=()):
    plan = make_plan(tmp_path, [{"id": f"T{i}", **t} for i, t in enumerate(tasks, 1)], edges)
    return plan_tools.index_warnings(plan_tools.Plan.load(str(plan)), tmp_path)

TOOLS = {"tools/index.md": "- [Council](council.md)\n", "tools/council.md": "c\n"}

def test_new_note_without_index_warns(tmp_path):
    repo(tmp_path, TOOLS)
    assert notes(tmp_path, [{"owns": "tools/council-label.md"}]) == [
        "WARNING: INDEX: T1 creates tools/council-label.md but does not own tools/index.md, which links the other notes in tools/; "
        "a notes check reports a new note as unlinked until the index links it: add tools/index.md to T1's Owns"]

def test_two_new_notes_one_line(tmp_path):
    repo(tmp_path, TOOLS)
    out = notes(tmp_path, [{"owns": "tools/a.md, tools/b.md"}])
    assert len(out) == 1 and "creates tools/a.md, tools/b.md" in out[0]

def test_owning_or_also_touching_the_index_is_quiet(tmp_path):
    repo(tmp_path, TOOLS)
    assert notes(tmp_path, [{"owns": "tools/new.md, tools/index.md"}]) == []
    assert notes(tmp_path, [{"owns": "tools/*.md, tools/new.md"}]) == []
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "tools/new.md"}, {"id": "T2", "owns": "tools/index.md"}], [("T1", "T2")])
    text = plan.read_text(encoding="utf-8").replace("**Owns:** tools/new.md", "**Owns:** tools/new.md\n**Also-touches:** tools/index.md", 1)
    plan.write_text(text, encoding="utf-8")
    out = pt("lint", "--plan", plan, cwd=tmp_path).out
    assert "INDEX" not in out and "ALSO-TOUCHES" not in out

def test_existing_note_is_quiet(tmp_path):
    repo(tmp_path, TOOLS)
    assert notes(tmp_path, [{"owns": "tools/council.md"}]) == []

def test_index_without_sibling_links_is_quiet(tmp_path):
    repo(tmp_path, {"tools/index.md": "# Tools\n[x](https://e.com/a.md)\n", "tools/council.md": "c\n"})
    assert notes(tmp_path, [{"owns": "tools/new.md"}]) == []
    repo(tmp_path, {"other/a.md": "a\n"})
    assert notes(tmp_path, [{"owns": "other/new.md"}]) == []

def test_readme_counts_as_index(tmp_path):
    repo(tmp_path, {"docs/README.md": "[A](./a.md)\n", "docs/a.md": "a\n"})
    out = notes(tmp_path, [{"owns": "docs/b.md"}])
    assert len(out) == 1 and "docs/README.md" in out[0]

def test_root_folder_is_skipped(tmp_path):
    repo(tmp_path, {"README.md": "[A](AGENTS.md)\n", "AGENTS.md": "a\n"})
    assert notes(tmp_path, [{"owns": "NOTES.md"}]) == []

def test_draft_and_text_plan_are_quiet(tmp_path):
    repo(tmp_path, TOOLS)
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "tools/new.md"}])
    plan.write_text(plan.read_text(encoding="utf-8").replace("**Owns:**", "**Status:** draft\n**Owns:**", 1), encoding="utf-8")
    assert plan_tools.index_warnings(plan_tools.Plan.load(str(plan)), tmp_path) == []
    assert notes(tmp_path, [{"owns": "tools/new.md"}]) != []
    assert plan_tools.index_warnings(plan_tools.Plan.load(str(plan)), None) == []


# ---- test_lint_lockfile_1619
# #1619: LOCKFILE warns on a lockfile task that can run in parallel.
TAIL = ("; a frozen-lockfile install in a parallel task fails while the manifest and the lockfile disagree: "
        "order T1 before or after every other task with taskgraph edges, and change the manifest and the lockfile in one step")

def locks(tmp_path, tasks, edges=(), draft=()):
    plan = make_plan(tmp_path, [{"id": f"T{i}", **t} for i, t in enumerate(tasks, 1)], edges)
    for tid in draft:
        text = plan.read_text(encoding="utf-8")
        head = next(ln for ln in text.splitlines() if ln.startswith(f"### {tid} "))
        plan.write_text(text.replace(head, head + "\n**Status:** draft", 1), encoding="utf-8")
    p = plan_tools.Plan.load(str(plan))
    return plan, plan_tools.lockfile_warnings(p, plan_tools.parse_taskgraph(p))

def test_lockfile_task_in_parallel_warns(tmp_path):
    _, out = locks(tmp_path, [{"owns": "package.json, bun.lock"}, {"owns": "src/a.ts"}])
    assert out == ["WARNING: LOCKFILE: T1 owns package.json, bun.lock and can run in parallel with T2" + TAIL]

def test_lockfile_warning_reaches_lint(tmp_path):
    plan, _ = locks(tmp_path, [{"owns": "package.json, bun.lock"}, {"owns": "src/a.ts"}])
    assert "LOCKFILE: T1 owns" in pt("lint", "--plan", plan, cwd=tmp_path).out

def test_ordered_lockfile_task_is_quiet(tmp_path):
    _, out = locks(tmp_path, [{"owns": "package.json, bun.lock"}, {"owns": "src/a.ts"}], [("T1", "T2")])
    assert out == []
    _, out = locks(tmp_path, [{"owns": "package.json, bun.lock"}, {"owns": "src/a.ts"}, {"owns": "src/b.ts"}], [("T1", "T2")])
    assert len(out) == 1 and "parallel with T3" in out[0] and "T2" not in out[0].split(";")[0]

def test_soft_interface_edge_still_warns(tmp_path):
    sig = "f(x: int) -> int"
    tasks = [{"owns": "package.json, bun.lock", "produces": sig}, {"owns": "src/a.ts", "consumes": f"{sig} (T1)"}]
    _, out = locks(tmp_path, tasks, [("T1", "T2")])
    assert len(out) == 1 and "parallel with T2" in out[0]
    plan = make_plan(tmp_path, [{"id": "T1", **tasks[0]}, {"id": "T2", **tasks[1]}])
    plan.write_text(plan.read_text(encoding="utf-8").replace("flowchart LR\n", "flowchart LR\n  T1 -->|hard| T2\n"), encoding="utf-8")
    p = plan_tools.Plan.load(str(plan))
    assert plan_tools.lockfile_warnings(p, plan_tools.parse_taskgraph(p)) == []

def test_manifest_alone_is_quiet(tmp_path):
    _, out = locks(tmp_path, [{"owns": "package.json"}, {"owns": "src/a.ts"}])
    assert out == []

def test_subfolder_lockfile_names_its_manifest(tmp_path):
    _, out = locks(tmp_path, [{"owns": "web/package.json, web/package-lock.json"}, {"owns": "src/a.ts"}])
    assert len(out) == 1 and "T1 owns web/package.json, web/package-lock.json and" in out[0]

@pytest.mark.parametrize("lock", ["uv.lock", "Cargo.lock", "Package.resolved", "go.sum", "poetry.lock", "Gemfile.lock"])
def test_other_lockfiles(tmp_path, lock):
    _, out = locks(tmp_path, [{"owns": lock}, {"owns": "src/a.ts"}])
    assert len(out) == 1 and f"T1 owns {lock} and" in out[0]

def test_draft_parallel_task_is_ignored(tmp_path):
    _, out = locks(tmp_path, [{"owns": "package.json, bun.lock"}, {"owns": "src/a.ts"}], draft=["T2"])
    assert out == []


# ---- test_lint_owns_bare
# Lint: a bare file name in an Owns list after a path entry names no folder (#195).
def lint_lint_owns_bare(tmp_path, owns, *extra):
    p = make_plan(tmp_path, [{"id": "T1", "owns": owns}])
    return pt("lint", "--plan", p, *extra, cwd=tmp_path)

def test_bare_name_after_path_flagged(tmp_path):
    cp = lint_lint_owns_bare(tmp_path, "Sources/A/x.swift, y.swift, z.swift (same folder)")
    assert "T1: Owns entry `y.swift` has no folder" in cp.both
    assert "Sources/A/y.swift" in cp.both
    assert "(after `Sources/A/x.swift`)" in cp.both
    assert "list root-level files before paths" in cp.both
    p = tmp_path / "plan.md"
    st = pt("lint", "--stable", "--plan", p, cwd=tmp_path)
    fix = st.out.split("FIX:")[1]
    assert "T1:" in fix and "has no folder" in fix

def test_existing_root_file_not_flagged(tmp_path):
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    assert "has no folder" not in lint_lint_owns_bare(tmp_path, "src/a.py, package.json").both

def test_root_files_first_not_flagged(tmp_path):
    assert "has no folder" not in lint_lint_owns_bare(tmp_path, "Makefile, src/a.py").both

def test_glob_and_dir_not_flagged(tmp_path):
    assert "has no folder" not in lint_lint_owns_bare(tmp_path, "src/a.py, *.csproj, docs/").both


# ---- test_lint_pix_v2
# Lint false positives from the piX reviewing-periods v2 run: placeholder markers, spec heading prefixes, frozen EXAMPLE hint.
TODO, TBD = "TO" + "DO", "T" + "BD"  # built apart so this file itself carries no marker

def lint_lint_pix_v2(plan, *extra):
    return run("plan_tools", "lint", "--plan", plan, *extra).out

def with_line(tmp_path, line, name="p.md"):
    p = two(tmp_path, eg=['lang.parse("1") -> Num(1)'], name=name)
    p.write_text(p.read_text(encoding="utf-8").replace("**Goal:** x.", f"**Goal:** x.\n{line}", 1), encoding="utf-8")
    return p

def test_obsidian_callout_not_placeholder(tmp_path):
    p = with_line(tmp_path, f"Global constraints: use the `[!{TODO.lower()}]` callout, never a {TODO.lower()} list as {TBD.lower()}.")
    assert "placeholder" not in lint_lint_pix_v2(p)
    assert "placeholder" not in lint_lint_pix_v2(with_line(tmp_path, f"Keep a {TODO.lower()} list in plain words.", "q.md"))
    assert "placeholder" not in lint_lint_pix_v2(with_line(tmp_path, f"The callout [!{TODO.lower()}] is plain text.", "r.md"))

def test_uppercase_marker_still_flagged(tmp_path):
    assert f"placeholder {TODO}" in lint_lint_pix_v2(with_line(tmp_path, f"{TODO}: fill this in"))

def test_backticked_marker_ignored(tmp_path):
    assert "placeholder" not in lint_lint_pix_v2(with_line(tmp_path, f"Write `{TBD}` where unknown."))
    assert f"placeholder {TBD}" in lint_lint_pix_v2(with_line(tmp_path, f"Details are {TBD}.", "q.md"))

def test_spec_heading_prefixes_exempt(tmp_path):
    spec = tmp_path / "spec.md"
    spec.write_text("# S\n\n## Decisions (Max, 2026-10-27)\nx\n\n## Acceptance (countable, on the W44 transcript)\nx\n\n"
                    "## Open for Max\nx\n\n## Validation: manual\nx\n\n## Openers\nx\n", encoding="utf-8")
    out = lint_lint_pix_v2(two(tmp_path, eg=['lang.parse("1") -> Num(1)']), "--spec", spec)
    assert "SPEC section 'Openers' has no task" in out
    assert "SPEC section 'Decisions" not in out and "SPEC section 'Acceptance" not in out
    assert "SPEC section 'Open for Max'" not in out and "SPEC section 'Validation: manual'" not in out

def test_prefix_only_for_process_headings(tmp_path):
    spec = tmp_path / "spec.md"
    spec.write_text("# S\n\n## Status bar\nx\n\n## Background sync\nx\n\n## Decisions (Max, 2026-10-27)\nx\n\n"
                    "## Acceptance (countable)\nx\n\n## Open for Max\nx\n\n## Validation: manual\nx\n", encoding="utf-8")
    out = lint_lint_pix_v2(two(tmp_path, eg=['lang.parse("1") -> Num(1)']), "--spec", spec)
    assert "SPEC section 'Status bar' has no task" in out and "SPEC section 'Background sync' has no task" in out
    for n in ("Decisions", "Acceptance", "Open for Max", "Validation"):
        assert f"SPEC section '{n}" not in out

def test_example_hint_for_frozen_producer(tmp_path):
    p = two(tmp_path)
    assert "EXAMPLE: T2 consumes lang.parse but its Produces line has no e.g. (add e.g. lines under T1's Produces, or drop this Consumes entry or mark it (existing) when T2 uses only code that exists before the run)\n" in lint_lint_pix_v2(p) + "\n"
    assert "frozen" not in lint_lint_pix_v2(p)
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "progress.md").write_text("- unblocked: dispatched T1\n", encoding="utf-8")
    out = lint_lint_pix_v2(p)
    assert ("EXAMPLE: T2 consumes lang.parse but its Produces line has no e.g. "
            "(producer T1 is dispatched and frozen: add the hard edge \"T1 -->|hard| T2\" to the taskgraph "
            "so T2 builds against the built T1, or drop this Consumes entry or mark it (existing) when T2 uses only code that exists before the run)") in out


# ---- test_lint_platform_516
# #516 platform_notes: Swift code behind #if os(...) needs a second platform build.
DEST = "xcodebuild build -destination 'generic/platform=iOS'"

SWIFT = "Sources/App/Haptics.swift"

IOS = ["import Foundation", "#if os(iOS)", "import UIKit", "#endif"]

def plan_lint_platform_516(tmp_path, owns=f"{SWIFT}, Tests/AppTests/HapticsTests.swift", tests="fast", extra="", status=None, text=""):
    lines = ["### T1 haptics · Complexity 3 · Est. context 30k", f"**Owns:** {owns}", "**Components:** 1",
             "**LOC owned:** 100", f"**Tests:** {tests}"]
    if status:
        lines.append(f"**Status:** {status}")
    if extra:
        lines.append(f"**Steps:** {extra}")
    body = "\n".join(lines) + "\n\n" + text + "\n"
    p = tmp_path / "plan.md"
    p.write_text("# Plan\n**Goal:** x.\n**Tech stack:** Swift\n\n```mermaid\n%% taskgraph\nflowchart LR\n  T1\n```\n\n" + body,
                 encoding="utf-8")
    return p

def src(tmp_path, lines, rel=SWIFT):
    f = tmp_path / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")

def notes_lint_platform_516(p, root):
    return ptm.platform_notes(ptm.Plan.load(p), root)

def test_owned_swift_file_with_if_os_warns(tmp_path):
    src(tmp_path, IOS)
    assert notes_lint_platform_516(plan_lint_platform_516(tmp_path), tmp_path) == [
        "WARNING: PLATFORM: T1 has code behind #if os(iOS) (Sources/App/Haptics.swift); the project's test command does not build it: "
        "put that platform's build in the task's steps or in its cmd=, joined with && (e.g. **Tests:** slow cmd=<tests> && xcodebuild build -destination 'generic/platform=iOS'), and set **Tests:** slow"]

def test_condition_in_task_text_warns(tmp_path):
    p = plan_lint_platform_516(tmp_path, text="```swift\n#elseif canImport( AppKit )\nimport AppKit\n```")
    out = notes_lint_platform_516(p, tmp_path)
    assert len(out) == 1 and "#if canImport(AppKit)" in out[0] and "(task text)" in out[0]

def test_several_conditions_listed_once_in_order(tmp_path):
    src(tmp_path, ["#if os(iOS) || os(tvOS)", "#endif", "#if targetEnvironment(simulator)", "#endif",
                   "  #if os(iOS)", "#endif", "#if os(watchOS)", "#endif"])
    out = notes_lint_platform_516(plan_lint_platform_516(tmp_path), tmp_path)
    assert len(out) == 1 and "#if os(iOS), os(tvOS), targetEnvironment(simulator) +1 more (" in out[0]

def test_plain_if_debug_does_not_warn(tmp_path):
    src(tmp_path, ["#if DEBUG", "#endif"])
    assert notes_lint_platform_516(plan_lint_platform_516(tmp_path), tmp_path) == []

def test_slow_task_with_destination_build_is_silent(tmp_path):
    src(tmp_path, IOS)
    assert notes_lint_platform_516(plan_lint_platform_516(tmp_path, tests="slow", extra=DEST), tmp_path) == []
    assert len(notes_lint_platform_516(plan_lint_platform_516(tmp_path, tests="slow"), tmp_path)) == 1

def test_draft_task_is_skipped(tmp_path):
    src(tmp_path, IOS)
    assert notes_lint_platform_516(plan_lint_platform_516(tmp_path, status="draft"), tmp_path) == []

def test_missing_or_unreadable_file_is_skipped(tmp_path):
    (tmp_path / "Sources" / "Dir").mkdir(parents=True)
    p = plan_lint_platform_516(tmp_path, owns="Sources/App/Missing.swift, Sources/Dir.swift")
    (tmp_path / "Sources" / "Dir.swift").mkdir()
    assert notes_lint_platform_516(p, tmp_path) == []
    src(tmp_path, IOS)
    assert notes_lint_platform_516(plan_lint_platform_516(tmp_path), None) == []

def test_lint_prints_platform_warning_and_task_stays_stable(tmp_path):
    src(tmp_path, IOS)
    p = plan_lint_platform_516(tmp_path)
    cp = pt("lint", "--stable", "--plan", p, cwd=tmp_path)
    assert "WARNING: PLATFORM: T1 has code behind #if os(iOS)" in cp.out, cp.both
    d = json.loads((tmp_path / ".superlite" / "stable.json").read_text(encoding="utf-8"))
    assert "T1" in d["stable"]


# ---- test_plan_lint_imports_388
# Tests for plan_tools import_issues (#388): a seam type a consumer's SwiftPM target may not import.
ROOT_plan_lint_imports_388 = Path(__file__).resolve().parents[2]

SCRIPTS_plan_lint_imports_388 = ROOT_plan_lint_imports_388 / "skills" / "subagent-driven-development" / "scripts"

PLAN_TOOLS_plan_lint_imports_388 = "plan_tools"

_spec = importlib.util.spec_from_file_location("plan_tools", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "plan_tools.py")

plan_tools_plan_lint_imports_388 = importlib.util.module_from_spec(_spec)

sys.modules["plan_tools"] = plan_tools_plan_lint_imports_388

_spec.loader.exec_module(plan_tools_plan_lint_imports_388)

MANIFEST = '''// swift-tools-version: 5.9
import PackageDescription
let package = Package(
    name: "Kit",
    targets: [
        .target(name: "Core"),
        .target(name: "Lake", dependencies: ["Core"]),
        .target(name: "Metrics", dependencies: ["Core", "Lake"]),
        .target(name: "Dashboard", dependencies: ["Core", "Lake", "Metrics"]),
        .target(
            name: "AreaHealth",
            dependencies: [
                "Core", "Metrics", "Dashboard", // not Lake
                .product(name: "Charts", package: "swift-charts"),
            ],
            swiftSettings: [.define("X")]
        ),
        .testTarget(name: "AreaHealthTests", dependencies: ["AreaHealth"]),
        .target(name: "Custom", path: "Custom/X"),
    ]
)
'''

PLAN_plan_lint_imports_388 = '''# Plan
**Goal:** test.

```mermaid
%% taskgraph
flowchart LR
  T1 --> T2
```

### T1 dashboard card · Complexity 3 (O-1) · Est. context 40k
**Owns:** Packages/Kit/Sources/Dashboard/FailedCardPreview.swift
**Produces:** FailedCardPreview(_ error: LakeError)
**Consumes:** none

### T2 health card · Complexity 3 (O-1) · Est. context 40k
**Owns:** Packages/Kit/Sources/AreaHealth/HealthCard.swift
**Produces:** HealthCard()
**Consumes:** FailedCardPreview(_ error: LakeError) (T1)
'''

PLAN3 = '''# Plan
**Goal:** test.

```mermaid
%% taskgraph
flowchart LR
  T1 --> T2
```

### T1 card · Complexity 3 (O-1) · Est. context 40k
**Owns:** Packages/Kit/Sources/Dashboard/Card.swift
**Produces:** card(score: HealthScore) -> Int
**Consumes:** none

### T2 health card · Complexity 3 (O-1) · Est. context 40k
**Owns:** Packages/Kit/Sources/AreaHealth/HealthCard.swift
**Produces:** HealthCard()
**Consumes:** card(score: HealthScore) -> Int (T1)

### T3 score · Complexity 3 (O-1) · Est. context 40k
**Owns:** Packages/Kit/Sources/Lake/HealthScore.swift
**Produces:** HealthScore
**Consumes:** none
'''

def write_plan_lint_imports_388(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")

def make(tmp_path: Path, plan: str = PLAN_plan_lint_imports_388, manifest: bool = True) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    if manifest:
        write_plan_lint_imports_388(root / "Packages/Kit/Package.swift", MANIFEST)
    src = root / "Packages/Kit/Sources"
    write_plan_lint_imports_388(src / "Lake/LakeError.swift", "// public enum Nope {}\npublic enum LakeError: Error { case down }\n")
    write_plan_lint_imports_388(src / "Core/Period.swift", "public struct Period {}\n")
    write_plan_lint_imports_388(root / "plan.md", plan)
    return root

def lint_plan_lint_imports_388(root: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(ENTRY), PLAN_TOOLS_plan_lint_imports_388, "lint", "--plan", str(root / "plan.md")],
                          capture_output=True, text=True, cwd=root, env=env, timeout=120)

def imports(out: str) -> list[str]:
    return [ln for ln in out.splitlines() if "IMPORT:" in ln]

def test_signature_types_values():
    sig = plan_tools_plan_lint_imports_388.parse_signature("FailedCardPreview(_ error: LakeError, at: [Period]) -> Card?")
    assert plan_tools_plan_lint_imports_388.signature_types(sig) == ["LakeError", "Period", "Card"]
    assert plan_tools_plan_lint_imports_388.signature_types(plan_tools_plan_lint_imports_388.parse_signature("run(x: int) -> str")) == []

def test_manifest_with_nested_calls(tmp_path):
    root = make(tmp_path)
    t = plan_tools_plan_lint_imports_388.swift_targets(root)
    assert t["AreaHealth"] == {"dir": root / "Packages/Kit/Sources/AreaHealth",
                               "deps": {"Core", "Metrics", "Dashboard", "Charts"},
                               "manifest": "Packages/Kit/Package.swift"}
    assert t["AreaHealthTests"]["dir"] == root / "Packages/Kit/Tests/AreaHealthTests"
    assert t["Custom"]["dir"] == root / "Packages/Kit/Custom/X"
    assert t["Lake"]["deps"] == {"Core"}

def test_consumer_target_without_dependency_warns(tmp_path):
    root = make(tmp_path)
    out = lint_plan_lint_imports_388(root).stdout
    assert imports(out) == [
        "WARNING: IMPORT: T2 consumes FailedCardPreview(_ error: LakeError) from T1, but LakeError is declared in Lake, "
        "which target AreaHealth may not import (Packages/Kit/Package.swift) dependencies: Core, Metrics, Dashboard, Charts"]

def test_allowed_dependency_is_silent(tmp_path):
    root = make(tmp_path, PLAN_plan_lint_imports_388.replace("AreaHealth/HealthCard.swift", "Dashboard/Other.swift"))
    assert imports(lint_plan_lint_imports_388(root).stdout) == []

def test_typealias_in_allowed_module_is_silent(tmp_path):
    root = make(tmp_path)
    write_plan_lint_imports_388(root / "Packages/Kit/Sources/Metrics/Aliases.swift", "public typealias LakeError = Lake.LakeError\n")
    assert imports(lint_plan_lint_imports_388(root).stdout) == []

def test_type_produced_by_plan_task(tmp_path):
    root = make(tmp_path, PLAN3)
    got = imports(lint_plan_lint_imports_388(root).stdout)
    assert len(got) == 1 and "HealthScore is declared in Lake" in got[0]

def test_no_package_swift_no_warning(tmp_path):
    root = make(tmp_path, PLAN3, manifest=False)
    assert imports(lint_plan_lint_imports_388(root).stdout) == []

def test_warning_is_not_an_issue(tmp_path):
    root = make(tmp_path)
    plan = plan_tools_plan_lint_imports_388.Plan.load(str(root / "plan.md"))
    args = plan_tools_plan_lint_imports_388.build_parser().parse_args(["lint", "--plan", str(root / "plan.md")])
    issues, warnings = plan_tools_plan_lint_imports_388.lint_plan(plan, args)
    assert not any("IMPORT" in str(i) for i in issues)
    assert any("IMPORT:" in w for w in warnings)
    stable, _fix, _pi = plan_tools_plan_lint_imports_388.stable_partition(plan, issues, warnings)
    assert "T2" in stable

def test_dependency_reference_and_comments_do_not_make_targets(tmp_path):
    root = tmp_path / "p"
    write_plan_lint_imports_388(root / "Package.swift", '''let package = Package(targets: [
    .target(name: "A", dependencies: ["B"]),
    /* .target(name: "Ghost", dependencies: [")"]) */
    // .target(name: "Ghost2")
    .target(name: "B"),
    .testTarget(name: "ATests", dependencies: [.target(name: "A"), .target(name: "B")]),
])
''')
    t = plan_tools_plan_lint_imports_388.swift_targets(root)
    assert set(t) == {"A", "B", "ATests"}
    assert t["A"]["deps"] == {"B"} and t["ATests"]["deps"] == {"A", "B"}

def test_odd_manifest_does_not_crash(tmp_path):
    root = tmp_path / "p"
    write_plan_lint_imports_388(root / "Package.swift", '.target(name: "A", dependencies: ["B", ".target(\n/* unclosed')
    plan_tools_plan_lint_imports_388.swift_targets(root)


# ---- test_lint_swift_594
# #594: Swift lint ignores generic parameters as types and honours the project's test destinations.
MANIFEST_lint_swift_594 = '''// swift-tools-version: 5.9
import PackageDescription
let package = Package(
    name: "App",
    targets: [
        .target(name: "AppFeatures"),
        .target(name: "Agent"),
    ]
)
'''

PICKER = "WrappingMenuPicker.init(selection: Binding<String>, content: () -> Content)"

def plan_text(produces=PICKER):
    return f'''# Plan
**Goal:** test.

```mermaid
%% taskgraph
flowchart LR
  T1 --> T2
```

### T1 picker · Complexity 3 (O-1) · Est. context 40k
**Owns:** Sources/AppFeatures/WrappingMenuPicker.swift
**Produces:** {produces}
**Consumes:** none

### T2 use · Complexity 3 (O-1) · Est. context 40k
**Owns:** Sources/Agent/Use.swift
**Produces:** Use()
**Consumes:** {produces} (T1)
'''

def make_lint_swift_594(tmp_path, picker="struct WrappingMenuPicker<Content: View>: View {\n}\n", produces=PICKER, extra=None):
    root = tmp_path / "proj"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    write_plan_lint_imports_388(root / "Package.swift", MANIFEST_lint_swift_594)
    write_plan_lint_imports_388(root / "Sources/AppFeatures/WrappingMenuPicker.swift", picker)
    write_plan_lint_imports_388(root / "Sources/AppFeatures/Content.swift", "enum Content {}\n")
    for rel, body in (extra or {}).items():
        write_plan_lint_imports_388(root / rel, body)
    write_plan_lint_imports_388(root / "plan.md", plan_text(produces))
    return root

def lint_lint_swift_594(root):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(ENTRY), PLAN_TOOLS_plan_lint_imports_388, "lint", "--plan", str(root / "plan.md")],
                          capture_output=True, text=True, cwd=root, env=env, timeout=120).stdout

def test_swift_generic_params_values():
    f = plan_tools_plan_lint_imports_388.swift_generic_params
    assert f("struct WrappingMenuPicker<Content: View, Label>: View {") == {"Content", "Label"}
    assert f("    public init<T: Codable>(value: T) {") == {"T"}
    assert f("Box<Item>.init(item: Item)") == {"Item"}
    assert f(PICKER) == set()
    assert f("func f<each T>(_ x: repeat each T)") == {"T"}

def test_destination_conds_values():
    f = plan_tools_plan_lint_imports_388.destination_conds
    assert f("platform=macOS") == {"os(macOS)", "canImport(AppKit)"}
    assert f("platform=iOS Simulator,name=iPhone 16") == {"os(iOS)", "targetEnvironment(simulator)", "canImport(UIKit)"}
    assert f("generic/platform=iOS") == {"os(iOS)", "canImport(UIKit)"}
    assert f("platform=macOS,variant=Mac Catalyst") == {"os(iOS)", "targetEnvironment(macCatalyst)", "canImport(UIKit)"}
    assert f("id=ABC") == set()
    assert "os(xrOS)" in f("platform=visionOS Simulator")
    assert "os(tvOS)" in f("platform=tvOS")

def test_generic_param_not_an_import(tmp_path):
    assert imports(lint_lint_swift_594(make_lint_swift_594(tmp_path))) == []

def test_real_type_still_warns(tmp_path):
    root = make_lint_swift_594(tmp_path, produces=PICKER + " -> CardModel", extra={"Sources/AppFeatures/Card.swift": "struct CardModel {}\n"})
    out = imports(lint_lint_swift_594(root))
    assert len(out) == 1 and "T2 consumes" in out[0] and "CardModel is declared in AppFeatures" in out[0]

def test_member_generic_skipped(tmp_path):
    root = make_lint_swift_594(tmp_path, picker="struct Plain {\n  init<Content>(x: Int) {}\n}\n")
    assert imports(lint_lint_swift_594(root)) == []

def pplan(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text("# Plan\n**Goal:** x.\n**Tech stack:** Swift\n\n```mermaid\n%% taskgraph\nflowchart LR\n  T1\n```\n\n"
                 "### T1 haptics · Complexity 3 · Est. context 30k\n"
                 f"**Owns:** {SWIFT}\n**Components:** 1\n**LOC owned:** 100\n**Tests:** fast\n", encoding="utf-8")
    return p

def platform(tmp_path, cfg, conds):
    write_plan_lint_imports_388(tmp_path / SWIFT, "\n".join(conds) + "\n")
    write_plan_lint_imports_388(tmp_path / ".superlite/test-cmd.json", json.dumps(cfg))
    return plan_tools_plan_lint_imports_388.platform_notes(plan_tools_plan_lint_imports_388.Plan.load(pplan(tmp_path)), tmp_path)

def test_macos_destination_covers_os_macos(tmp_path):
    cfg = {"language": "swift", "test": "xcodebuild test -scheme App -destination 'platform=macOS'"}
    assert platform(tmp_path, cfg, ["#if os(macOS)", "#endif"]) == []

def test_destinations_key_covers(tmp_path):
    cfg = {"language": "swift", "test": "xcodebuild test -scheme App", "destinations": ["platform=iOS Simulator,name=iPhone 16"]}
    assert platform(tmp_path, cfg, ["#if os(iOS)", "#endif"]) == []

def test_uncovered_cond_still_named(tmp_path):
    cfg = {"language": "swift", "test": "xcodebuild test -scheme App -destination 'platform=macOS'"}
    out = platform(tmp_path, cfg, ["#if os(macOS)", "#elseif os(iOS)", "#endif"])
    assert len(out) == 1 and "os(iOS)" in out[0] and "os(macOS)" not in out[0]

def test_negated_cond_not_covered(tmp_path):
    cfg = {"language": "swift", "test": "xcodebuild test -scheme App -destination 'platform=macOS'"}
    assert len(platform(tmp_path, cfg, ["#if !os(macOS)", "#endif"])) == 1

def test_swift_test_covers_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(plan_tools_plan_lint_imports_388.sys, "platform", "linux")
    cfg = {"language": "swift", "test": "swift test"}
    assert len(platform(tmp_path, cfg, ["#if os(macOS)", "#endif"])) == 1


# ---- test_lint_platform_host_1563
# #1563: PLATFORM counts what `swift test` and `maxapp test` build on this host.
def run_lint_platform_host_1563(tmp_path, monkeypatch, host, test, conds):
    monkeypatch.setattr(plan_tools_plan_lint_imports_388.sys, "platform", host)
    return platform(tmp_path, {"language": "swift", "test": test}, [*conds, "#endif"])

def test_swift_test_covers_macos_on_a_mac(tmp_path, monkeypatch):
    assert run_lint_platform_host_1563(tmp_path, monkeypatch, "darwin", "swift test", ["#if os(macOS)", "#if canImport(AppKit)"]) == []

def test_swift_test_covers_linux_on_linux(tmp_path, monkeypatch):
    assert run_lint_platform_host_1563(tmp_path, monkeypatch, "linux", "swift test", ["#if os(Linux)"]) == []
    assert len(run_lint_platform_host_1563(tmp_path, monkeypatch, "linux", "swift test", ["#if os(macOS)"])) == 1

def test_swift_test_with_triple_covers_nothing(tmp_path, monkeypatch):
    assert len(run_lint_platform_host_1563(tmp_path, monkeypatch, "darwin", "swift test --triple x86_64-unknown-linux-gnu", ["#if os(macOS)"])) == 1

@pytest.mark.parametrize("host", ["darwin", "linux"])
def test_maxapp_test_covers_macos(tmp_path, monkeypatch, host):
    assert run_lint_platform_host_1563(tmp_path, monkeypatch, host, "maxapp test", ["#if os(macOS)"]) == []
    assert len(run_lint_platform_host_1563(tmp_path, monkeypatch, host, "maxapp test", ["#if os(iOS)"])) == 1

def test_maxapp_test_ios_covers_ios_simulator(tmp_path, monkeypatch):
    assert run_lint_platform_host_1563(tmp_path, monkeypatch, "darwin", "maxapp test --ios", ["#if os(iOS)", "#if targetEnvironment(simulator)"]) == []
    assert len(run_lint_platform_host_1563(tmp_path, monkeypatch, "darwin", "maxapp test --ios-only", ["#if os(macOS)"])) == 1

def test_negated_host_cond_still_warns(tmp_path, monkeypatch):
    assert len(run_lint_platform_host_1563(tmp_path, monkeypatch, "darwin", "swift test", ["#if !os(macOS)"])) == 1

def test_warning_text_names_the_test_command(tmp_path, monkeypatch):
    out = run_lint_platform_host_1563(tmp_path, monkeypatch, "darwin", "swift test", ["#if os(iOS)"])
    assert out and all("; the project's test command does not build it: " in w and "a build for the host platform skips it" not in w for w in out)

def test_host_conds(monkeypatch):
    monkeypatch.setattr(plan_tools_plan_lint_imports_388.sys, "platform", "linux")
    assert plan_tools_plan_lint_imports_388.host_conds() == {"os(Linux)", "canImport(Glibc)"}
    monkeypatch.setattr(plan_tools_plan_lint_imports_388.sys, "platform", "darwin")
    assert plan_tools_plan_lint_imports_388.host_conds() == plan_tools_plan_lint_imports_388.destination_conds("platform=macOS")
    monkeypatch.setattr(plan_tools_plan_lint_imports_388.sys, "platform", "win32")
    assert plan_tools_plan_lint_imports_388.host_conds() == set()

def test_quoted_separator_is_not_a_segment(tmp_path, monkeypatch):
    assert len(run_lint_platform_host_1563(tmp_path, monkeypatch, "darwin", "printf 'x ; swift test ; y'", ["#if os(macOS)"])) == 1

def test_env_assignment_before_swift_test(tmp_path, monkeypatch):
    assert run_lint_platform_host_1563(tmp_path, monkeypatch, "darwin", "make lint && FOO=1 swift test", ["#if os(macOS)"]) == []

def test_maxapp_test_full_ios_covers_ios(tmp_path, monkeypatch):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=env, capture_output=True)
    assert len(run_lint_platform_host_1563(tmp_path, monkeypatch, "darwin", "maxapp test", ["#if os(iOS)"])) == 1
    (tmp_path / ".maxapp").write_text("test_full=macOS iOS\n", encoding="utf-8")
    assert run_lint_platform_host_1563(tmp_path, monkeypatch, "darwin", "maxapp test", ["#if os(iOS)"]) == []

@pytest.mark.parametrize("flag", ["--triple=x86_64-unknown-linux-gnu", "--swift-sdk=wasm"])
def test_equals_form_cross_flag_covers_nothing(tmp_path, monkeypatch, flag):
    assert len(run_lint_platform_host_1563(tmp_path, monkeypatch, "darwin", f"swift test {flag}", ["#if os(macOS)"])) == 1

def test_test_command_matches_the_configured_ship_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "othertool")
    assert plan_tools_plan_lint_imports_388._command_conds("othertool test") == plan_tools_plan_lint_imports_388.destination_conds("platform=macOS")
    assert plan_tools_plan_lint_imports_388._command_conds("maxapp test") == set()


# ---- test_lint_preview_910
# #910: lint warns on a task step that renders a preview when the run is a linked worktree.
PLAN_TOOLS_lint_preview_910 = "plan_tools"

FENCE = "```"

GRAPH = f"""{FENCE}mermaid
flowchart LR
  T1[one]
  T2[two]
  T3[three]
  %% taskgraph
  T1 --> T2
{FENCE}
"""

STEP = "**Steps:** 4 render BadgeView previews with RenderPreview"

def plan_text_lint_preview_910(t2_lines=(STEP,), t3_lines=("**Steps:** 1 write it",), head2="### T2 badge · Complexity 2 · Est. context 30k"):
    t2 = "\n".join(t2_lines)
    t3 = "\n".join(t3_lines)
    return (f"# Plan\n**Goal:** x.\n\n{GRAPH}\n### T1 one · Complexity 2 · Est. context 30k\n**Owns:** a.py\n\n"
            f"{head2}\n**Owns:** b.py\n{t2}\n\n### T3 three · Complexity 2 · Est. context 30k\n**Owns:** c.py\n{t3}\n")

def W(tid, snip):
    return (f'WARNING: PREVIEW: {tid} names a preview render as a step ("{snip}"), but this run is a linked worktree: '
            "RenderPreview renders the workspace Xcode has open, the main checkout /w/main; drop the step and list the view under "
            "## Running-app checks as - C<n>: <view>; reach: preview <name>; see: <what must show>, which the checker renders "
            "into .superlite/render/")

@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(workflow_previews, "worktree_previews", lambda p: Path("/w/main"))

def warns(text, root=Path("/w/wt")):
    return ptm.preview_warnings(ptm.Plan(text), root)

@pytest.mark.usefixtures("fake")
def test_step_warns_in_worktree():
    assert warns(plan_text_lint_preview_910()) == [W("T2", STEP)]

@pytest.mark.usefixtures("fake")
def test_renderpreview_word_alone_warns():
    got = warns(plan_text_lint_preview_910(("**Notes:** check it in RenderPreview",)))
    assert got == [W("T2", "**Notes:** check it in RenderPreview")]

@pytest.mark.usefixtures("fake")
def test_main_checkout_quiet(monkeypatch):
    monkeypatch.setattr(workflow_previews, "worktree_previews", lambda p: None)
    assert warns(plan_text_lint_preview_910()) == []
    assert ptm.preview_warnings(ptm.Plan(plan_text_lint_preview_910()), None) == []

@pytest.mark.usefixtures("fake")
def test_draft_task_quiet():
    assert warns(plan_text_lint_preview_910((STEP, "**Status:** draft"))) == []

@pytest.mark.usefixtures("fake")
def test_fenced_line_quiet():
    assert warns(plan_text_lint_preview_910((f"{FENCE}", "render the previews", f"{FENCE}"))) == []

@pytest.mark.usefixtures("fake")
def test_owns_line_quiet():
    text = plan_text_lint_preview_910(("**Owns:** Sources/Previews/render.swift", "**Also-touches:** Previews/render.swift"),
                     head2="### T2 render previews · Complexity 2 · Est. context 30k")
    assert warns(text) == []

@pytest.mark.usefixtures("fake")
def test_checker_pointer_quiet():
    assert warns(plan_text_lint_preview_910(("**Notes:** previews are rendered by the checker (C2)",))) == []

@pytest.mark.usefixtures("fake")
def test_one_warning_per_task():
    got = warns(plan_text_lint_preview_910((STEP, "**Notes:** RenderPreview again"), ("**Notes:** RenderPreview here",)))
    assert got == [W("T2", STEP), W("T3", "**Notes:** RenderPreview here")]

@pytest.mark.usefixtures("fake")
def test_long_snippet_cut():
    line = "**Notes:** render previews " + "x" * 63
    assert len(line) == 90
    assert warns(plan_text_lint_preview_910((line,))) == [W("T2", line[:57] + "...")]

@pytest.mark.usefixtures("fake")
def test_detector_error_quiet(monkeypatch):
    def boom(p):
        raise RuntimeError("x")
    monkeypatch.setattr(workflow_previews, "worktree_previews", boom)
    assert warns(plan_text_lint_preview_910()) == []

@pytest.mark.usefixtures("fake")
def test_lint_prints_preview_warning(tmp_path):
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True)
    (proj / ".git").mkdir()
    p = proj / "plan.md"
    p.write_text(plan_text_lint_preview_910(), encoding="utf-8")
    boot = tmp_path / "boot.py"
    boot.write_text("import sys\nsys.path.insert(0, %r)\nfrom superlite import cli\nfrom superlite.workflow import previews as _workflow_previews\nfrom pathlib import Path\n"
                    "_workflow_previews.worktree_previews = lambda p: Path('/w/main')\n"
                    "sys.exit(cli.main([%r, 'lint', '--plan', %r]))\n"
                    % (str(SCRIPTS.parents[2] / "src"), PLAN_TOOLS_lint_preview_910, str(p)), encoding="utf-8")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", SUPERLITE_HOME=str(tmp_path / "home"))
    out = subprocess.run([sys.executable, str(boot)], capture_output=True, text=True, cwd=proj, env=env, timeout=120).stdout
    assert W("T2", STEP) in out


# ---- test_lint_prime_stale_1380
# Lint warns when Global constraints changed after build_prime wrote the prime (#1380).
PREFIX = "WARNING: PRIME: Global constraints changed since build_prime"

@pytest.fixture
def plan_lint_prime_stale_1380(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    (proj / ".git").mkdir(parents=True)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    p = make_plan(proj, [{"id": "T1", "owns": "src/a.py"}])
    p.write_text(p.read_text(encoding="utf-8") + "\n## Global constraints\n\n- keep a.py\n", encoding="utf-8")
    return p

def prime_lines(p):
    return [ln for ln in run("plan_tools", "lint", "--plan", p).out.splitlines() if "PRIME:" in ln]

def test_lint_warns_stale_prime(plan_lint_prime_stale_1380):
    assert prime_lines(plan_lint_prime_stale_1380) == []
    assert build_prime.main(["--plan", str(plan_lint_prime_stale_1380)]) == 0
    assert prime_lines(plan_lint_prime_stale_1380) == []
    plan_lint_prime_stale_1380.write_text(plan_lint_prime_stale_1380.read_text(encoding="utf-8").replace("- keep a.py", "- drop a.py"), encoding="utf-8")
    lines = prime_lines(plan_lint_prime_stale_1380)
    assert len(lines) == 1 and lines[0].startswith(PREFIX)
    assert "build_prime --plan" in lines[0] and "sl task" in lines[0]


# ---- test_lint_probe_examples
# #177/#140 lint: `call=` probe entries, `e.g.` anywhere in the line, hard edges skip EXAMPLE, lint --stable refusals log.
def task_lint_probe_examples(tid, produces=None, consumes=None, eg=(), probe=None):
    lines = [f"### {tid} task {tid.lower()} · Complexity 3 · Est. context 30k",
             f"**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py",
             "**Components:** 1", "**LOC owned:** 100", "**Tests:** fast"]
    if produces:
        lines.append(f"**Produces:** {produces}")
    lines += [f"e.g. {x}" for x in eg]
    if consumes:
        lines.append(f"**Consumes:** {consumes}")
    if probe:
        lines.append(f"**Probe entry:** {probe}")
    return "\n".join(lines) + "\n\n"

def plan_lint_probe_examples(tmp_path, tasks, edges=(), name="plan.md", header=""):
    head = ("# Plan\n**Goal:** x.\n**Tech stack:** Python\n" + header + "\n```mermaid\n%% taskgraph\nflowchart LR\n"
            + "".join(f"  {a}\n" for a in edges) + "```\n\n")
    p = tmp_path / name
    p.write_text(head + "".join(tasks), encoding="utf-8")
    return p

def lint_lint_probe_examples(p, *extra):
    return run("plan_tools", "lint", "--plan", p, *extra).out

def fix_of(tmp_path, p):
    pt("lint", "--stable", "--plan", p, cwd=tmp_path)
    data = json.loads((tmp_path / ".superlite" / "stable.json").read_text(encoding="utf-8"))
    return {f["task"]: f["reasons"] for f in data["fix"]}

TWO = "mod.f(a: str, b: int) -> bool"

ONE = "mod.f(text: str) -> bool"

def test_lint_rejects_multi_arg_call_entry(tmp_path):
    p = plan_lint_probe_examples(tmp_path, [task_lint_probe_examples("T1", TWO, probe="call=mod.f")])
    assert "PROBE: call=mod.f takes 2 required parameters; probes pass one text argument" in lint_lint_probe_examples(p)
    fix = fix_of(tmp_path, p)
    assert "T1" in fix and any(r.startswith("PROBE: call=mod.f takes 2") for r in fix["T1"])

def test_lint_accepts_one_arg_call_entry(tmp_path):
    p = plan_lint_probe_examples(tmp_path, [task_lint_probe_examples("T1", ONE, probe="call=mod.f")], name="one.md")
    assert "PROBE" not in lint_lint_probe_examples(p)
    assert "T1" not in fix_of(tmp_path, p)

def test_lint_counts_only_required_parameters(tmp_path):
    p = plan_lint_probe_examples(tmp_path, [task_lint_probe_examples("T1", "mod.f(text: str, n: int = 3, *rest, **kw) -> bool", probe="call=mod.f")], name="opt.md")
    assert "PROBE" not in lint_lint_probe_examples(p)

def test_lint_unknown_call_target_is_not_a_produces(tmp_path):
    p = plan_lint_probe_examples(tmp_path, [task_lint_probe_examples("T1", ONE, probe="call=mod.h")], name="unk.md")
    assert "PROBE: call=mod.h is not a Produces of this plan" in lint_lint_probe_examples(p)

def test_lint_matches_a_qualified_call_target(tmp_path):
    p = plan_lint_probe_examples(tmp_path, [task_lint_probe_examples("T1", ONE, probe="`call=pkg.mod.f` · run=python -m pkg")], name="q.md")
    assert "PROBE" not in lint_lint_probe_examples(p)

def test_lint_probe_entry_outside_a_task_does_not_block(tmp_path):
    p = plan_lint_probe_examples(tmp_path, [task_lint_probe_examples("T1", TWO)], name="hdr.md", header="**Probe entry:** call=mod.f\n")
    assert "PROBE: call=mod.f takes 2 required parameters" in lint_lint_probe_examples(p)
    assert "T1" not in fix_of(tmp_path, p)  # a plan-scoped issue never blocks a stable task

def test_example_anywhere_in_line(tmp_path):
    eg = 'after record_green(s, "u", "h", {}): changed_files(s, "u", {}) -> []'
    prod = "changed_files(s: State, u: str, o: dict) -> list[str]"
    cons = "changed_files(s: State, u: str, o: dict) -> list[str]"
    p = plan_lint_probe_examples(tmp_path, [task_lint_probe_examples("T1", prod, eg=[eg]), task_lint_probe_examples("T2", None, cons)], ["T1 --> T2"], name="any.md")
    assert "EXAMPLE" not in lint_lint_probe_examples(p)
    no_eg = plan_lint_probe_examples(tmp_path, [task_lint_probe_examples("T1", prod), task_lint_probe_examples("T2", None, cons)], ["T1 --> T2"], name="none.md")
    assert "EXAMPLE: T2 consumes changed_files" in lint_lint_probe_examples(no_eg)

def test_hard_edge_skips_example(tmp_path):
    prod = "lang.parse(src: str) -> Ast"
    p = plan_lint_probe_examples(tmp_path, [task_lint_probe_examples("T1", prod), task_lint_probe_examples("T2", None, prod)], ["T1 -->|hard| T2"], name="hard.md")
    assert "EXAMPLE" not in lint_lint_probe_examples(p)
    soft = plan_lint_probe_examples(tmp_path, [task_lint_probe_examples("T1", prod), task_lint_probe_examples("T2", None, prod)], ["T1 --> T2"], name="soft.md")
    assert "EXAMPLE: T2 consumes lang.parse" in lint_lint_probe_examples(soft)

def git_lint_probe_examples(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout

def rows(root):
    f = root / ".superlite" / "incidents.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.is_file() else []

def test_lint_stable_refusal_logs_incident(tmp_path):
    repo = tmp_path.resolve() / "repo"
    repo.mkdir()
    git_lint_probe_examples(repo, "init", "-q", "-b", "main")
    git_lint_probe_examples(repo, "config", "user.name", "t")
    git_lint_probe_examples(repo, "config", "user.email", "t@t")
    (repo / ".gitignore").write_text(".superlite/\n")
    git_lint_probe_examples(repo, "add", ".")
    git_lint_probe_examples(repo, "commit", "-q", "-m", "init")
    d = repo / "docs" / "plans"
    d.mkdir(parents=True)
    p = plan_lint_probe_examples(d, [task_lint_probe_examples("T1", ONE)], name="p.md")
    cp = pt("lint", "--plan", p, "--stable", cwd=repo)  # shared checkout, no Worktree: none
    assert cp.returncode == 2 and "shared checkout" in cp.err
    got = [r for r in rows(repo) if r.get("kind") == "rule-block"]
    assert len(got) == 1 and got[0]["tool"] == "lint --stable" and "shared checkout" in got[0]["target"]

def test_lint_stable_human_gate_refusal_logs_incident(tmp_path):
    p = plan_lint_probe_examples(tmp_path, [task_lint_probe_examples("T1", ONE)], name="p.md")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "orchestrator.json").write_text(json.dumps({"mode": "human", "approved": False}), encoding="utf-8")
    cp = pt("lint", "--plan", p, "--stable", cwd=tmp_path)
    assert cp.returncode == 4 and "BLOCKED" in cp.err
    got = [r for r in rows(tmp_path) if r.get("kind") == "rule-block"]
    assert len(got) == 1 and got[0]["tool"] == "lint --stable" and got[0]["target"].startswith("BLOCKED: human orchestrator")


# ---- test_plan_edges_probe_stack_491_496
# #491 `**Edges:** hard` header and #496 `call=`/`serve=` Probe entries in non-Python plans.
def task_plan_edges_probe_stack_491_496(tid, owns, produces=None, consumes=None, eg=(), probe=None):
    lines = [f"### {tid} task {tid.lower()} · Complexity 3 · Est. context 30k",
             f"**Owns:** {owns}", "**Components:** 1", "**LOC owned:** 100", "**Tests:** fast"]
    if produces:
        lines.append(f"**Produces:** {produces}")
    lines += [f"e.g. {x}" for x in eg]
    if consumes:
        lines.append(f"**Consumes:** {consumes}")
    if probe:
        lines.append(f"**Probe entry:** {probe}")
    return "\n".join(lines) + "\n\n"

def plan_plan_edges_probe_stack_491_496(tmp_path, tasks, edges=(), stack="Python", header="", after="", name="plan.md"):
    head = (f"# Plan\n**Goal:** x.\n**Tech stack:** {stack}\n" + header + "\n```mermaid\n%% taskgraph\nflowchart LR\n"
            + "".join(f"  {a}\n" for a in edges) + "```\n\n" + after)
    p = tmp_path / name
    p.write_text(head + "".join(tasks), encoding="utf-8")
    return p

def lint_plan_edges_probe_stack_491_496(p, *extra):
    return run("plan_tools", "lint", "--plan", p, *extra).out

def two_plan_edges_probe_stack_491_496(tmp_path, header="", name="plan.md"):
    return plan_plan_edges_probe_stack_491_496(tmp_path, [task_plan_edges_probe_stack_491_496("T1", "src/mod.py, tests/test_mod.py", "mod.parse(text: str) -> Node", eg=['parse("1") -> Node(1)']),
                           task_plan_edges_probe_stack_491_496("T2", "src/b.py, tests/test_b.py", consumes="mod.parse(text: str) -> Node (T1)")],
                edges=["T1 --> T2"], header=header, name=name)

HARD = "**Edges:** hard (Swift: whole-package compile)\n"

def test_edges_hard_header_makes_every_edge_hard(tmp_path):
    p = two_plan_edges_probe_stack_491_496(tmp_path, HARD)
    assert ptm.hard_edges(ptm.Plan.load(str(p))) == {("T1", "T2")}
    assert "EDGE:" not in lint_plan_edges_probe_stack_491_496(p)
    assert "pruned: no removable edges" in run("plan_tools", "prune", "--plan", p).out
    assert "T1 --> T2" in p.read_text(encoding="utf-8")

def test_without_header_the_edge_stays_removable(tmp_path):
    p = two_plan_edges_probe_stack_491_496(tmp_path)
    assert "EDGE: T2 waits for T1 only for interfaces that have examples" in lint_plan_edges_probe_stack_491_496(p)
    assert "pruned: T1->T2" in run("plan_tools", "prune", "--plan", p).out

def test_edges_hard_waits_for_the_producer_commit_with_wave0(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "progress.md").write_text("", encoding="utf-8")
    hard = ptm.startable(ptm.Plan.load(str(two_plan_edges_probe_stack_491_496(tmp_path, HARD, "a.md"))), sl)
    soft = ptm.startable(ptm.Plan.load(str(two_plan_edges_probe_stack_491_496(tmp_path, "", "b.md"))), sl)
    assert hard == {"T1"}
    assert soft == {"T1", "T2"}

def test_edges_header_below_first_section_is_ignored(tmp_path):
    p = two_plan_edges_probe_stack_491_496(tmp_path, "")
    p.write_text(p.read_text(encoding="utf-8").replace("```mermaid", "## Design\n**Edges:** hard\n\n```mermaid", 1), encoding="utf-8")
    plan_ = ptm.Plan.load(str(p))
    assert plan_.header_edges_hard() is False
    assert ptm.hard_edges(plan_) == set()

def test_edges_value_other_than_hard_is_ignored(tmp_path):
    p = two_plan_edges_probe_stack_491_496(tmp_path, "**Edges:** soft\n")
    assert ptm.hard_edges(ptm.Plan.load(str(p))) == set()

def ts_plan(tmp_path, owns="src/text.ts, tests/text.test.ts", stack="TypeScript", probe="call=firstSentence", after="", name="plan.md"):
    return plan_plan_edges_probe_stack_491_496(tmp_path, [task_plan_edges_probe_stack_491_496("T1", owns, "firstSentence(text: string) -> string", eg=['firstSentence("a. b") -> "a."'], probe=probe)],
                stack=stack, after=after, name=name)

def fix_of_plan_edges_probe_stack_491_496(tmp_path, p):
    pt("lint", "--stable", "--plan", p, cwd=tmp_path)
    return json.loads((tmp_path / ".superlite" / "stable.json").read_text(encoding="utf-8"))

def test_call_entry_in_typescript_plan_is_a_probe_error(tmp_path):
    p = ts_plan(tmp_path)
    r = run("plan_tools", "lint", "--plan", p)
    assert r.returncode == 1
    msg = "PROBE: call=firstSentence imports Python, but T1 owns no Python file (TypeScript); use run= with a built command or **Probe entry:** none (<why>)"
    assert "ISSUE: " + msg in r.out
    data = fix_of_plan_edges_probe_stack_491_496(tmp_path, p)
    assert any(f["task"] == "T1" and msg in f["reasons"] for f in data["fix"])

def test_call_entry_with_folder_owns_uses_tech_stack(tmp_path):
    p = ts_plan(tmp_path, owns="src/text/", stack="TypeScript 5, Node 20")
    assert "PROBE: call=firstSentence imports Python, but the plan's stack is JavaScript, TypeScript; use run= " in lint_plan_edges_probe_stack_491_496(p)

def test_mixed_plan_python_producer_passes(tmp_path):
    p = plan_plan_edges_probe_stack_491_496(tmp_path, [task_plan_edges_probe_stack_491_496("T1", "src/pkg/a.py", "pkg.a.first(text: str) -> str", eg=['first("a") -> "a"'], probe="call=pkg.a.first"),
                        task_plan_edges_probe_stack_491_496("T2", "web/app.ts", "render(text: string) -> string", eg=['render("a") -> "a"'])], stack="Python, TypeScript")
    assert "PROBE" not in lint_plan_edges_probe_stack_491_496(p)

def test_mixed_plan_typescript_producer_fails(tmp_path):
    p = plan_plan_edges_probe_stack_491_496(tmp_path, [task_plan_edges_probe_stack_491_496("T1", "src/pkg/a.py", "pkg.a.first(text: str) -> str", eg=['first("a") -> "a"']),
                        task_plan_edges_probe_stack_491_496("T2", "web/app.ts", "render(text: string) -> string", eg=['render("a") -> "a"'], probe="call=render")],
             stack="Python, TypeScript")
    assert "PROBE: call=render imports Python, but T2 owns no Python file (TypeScript); " in lint_plan_edges_probe_stack_491_496(p)

def test_serve_entry_in_swift_plan_is_a_probe_error(tmp_path):
    p = plan_plan_edges_probe_stack_491_496(tmp_path, [task_plan_edges_probe_stack_491_496("T1", "Sources/App/Server.swift", "App.makeServer() -> Server", eg=["makeServer() -> Server()"])],
             stack="Swift", after="## Design\n**Probe entry:** serve=App.makeServer\n\n")
    assert "PROBE: serve=App.makeServer imports Python, but the plan's stack is Swift; " in lint_plan_edges_probe_stack_491_496(p)
    data = fix_of_plan_edges_probe_stack_491_496(tmp_path, p)
    assert not any("serve=App.makeServer" in r for f in data["fix"] for r in f["reasons"])
    assert any("serve=App.makeServer" in str(x) for x in data["plan_issues"])

def test_run_entry_in_typescript_plan_passes(tmp_path):
    p = ts_plan(tmp_path, probe="run=node dist/cli.js")
    assert "PROBE" not in lint_plan_edges_probe_stack_491_496(p)

def test_python_plan_call_checks_unchanged(tmp_path):
    p = plan_plan_edges_probe_stack_491_496(tmp_path, [task_plan_edges_probe_stack_491_496("T1", "src/mod.py, tests/test_mod.py", "mod.f(a: str, b: int) -> bool", probe="call=mod.f")])
    assert "PROBE: call=mod.f takes 2 required parameters; probes pass one text argument" in lint_plan_edges_probe_stack_491_496(p)

def test_owns_note_and_upper_case_extension_count(tmp_path):
    p = plan_plan_edges_probe_stack_491_496(tmp_path, [task_plan_edges_probe_stack_491_496("T1", "`src/App.TS (entry)`")])
    assert ptm.owned_languages(ptm.Plan.load(str(p)).tasks[0]) == {"TypeScript"}

def test_edges_value_on_next_line_is_ignored(tmp_path):
    p = two_plan_edges_probe_stack_491_496(tmp_path, "**Edges:**\nhard things follow\n")
    assert ptm.Plan.load(str(p)).header_edges_hard() is False

def test_stack_words_java_not_javascript_and_go_as_word(tmp_path):
    def langs(stack):
        return ptm.stack_languages(ptm.Plan.load(str(plan_plan_edges_probe_stack_491_496(tmp_path, [task_plan_edges_probe_stack_491_496("T1", "src/x/")], stack=stack))))
    assert langs("Java 17") == {"Java"}
    assert langs("JavaScript") == {"JavaScript"}
    assert langs("Django, Mongo") == set()
    assert langs("Go 1.22") == {"Go"}


# ---- test_lint_probe_run_effects_711
# #711: lint names a run= Probe entry with outside effects; probe-plan.md says run= entries run for real with fuzzed arguments.
ROOT_lint_probe_run_effects_711 = Path(__file__).resolve().parents[2]

TAIL_lint_probe_run_effects_711 = ("probes run every run= entry for real with fuzzed arguments appended, so a command that fetches, pushes, "
        "opens pull requests, deploys or restarts a service gets **Probe entry:** none (<why>)")

@pytest.mark.parametrize("cmd, want", [
    ("scripts/nightly.sh --dry-run", ("issue", "has a dry-run flag")),
    ("python -m jobs.nightly --dry_run=1", ("issue", "has a dry-run flag")),
    ("tool -n --DryRun", ("issue", "has a dry-run flag")),
    ("gh pr create --fill", ("issue", "runs gh")),
    ("/usr/bin/git fetch origin", ("issue", "runs git")),
    ("env FOO=1 sudo kubectl apply -f x.yaml", ("issue", "runs kubectl")),
    ("bash scripts/deploy.sh", ("warning", "deploy")),
    ("python tools/publish_docs.py", ("warning", "publish")),
    ("python -m app push", ("warning", "push")),
    ("python -m minisheet", None),
    (".build/debug/Tool", None),
    ("target/release/tool --json", None),
    (".venv/bin/pkgtool sync", None),
    ("node dist/cli.js", None),
    ("python -c 'print(1)'", None),
    ("tool 'unbalanced", None),
    ("", None),
])
def test_run_effect(cmd, want):
    assert ptm.run_effect(cmd) == want

def test_dry_run_entry_fails_lint_for_its_task(tmp_path):
    p = plan_plan_edges_probe_stack_491_496(tmp_path, [task_plan_edges_probe_stack_491_496("T1", "src/jobs/nightly.py, tests/test_nightly.py", probe="run=python -m jobs.nightly --dry-run")])
    r = run("plan_tools", "lint", "--plan", p)
    assert r.returncode == 1
    msg = "PROBE: run=python -m jobs.nightly --dry-run has a dry-run flag: " + TAIL_lint_probe_run_effects_711
    assert "ISSUE: " + msg in r.out
    assert any(f["task"] == "T1" and msg in f["reasons"] for f in fix_of_plan_edges_probe_stack_491_496(tmp_path, p)["fix"])

def test_outside_tool_entry_in_a_section_is_a_plan_issue(tmp_path):
    p = plan_plan_edges_probe_stack_491_496(tmp_path, [task_plan_edges_probe_stack_491_496("T1", "src/a.py, tests/test_a.py")], after="## Design\n**Probe entry:** run=gh pr list\n\n")
    assert "PROBE: run=gh pr list runs gh: " + TAIL_lint_probe_run_effects_711 in lint_plan_edges_probe_stack_491_496(p)
    assert any("run=gh pr list" in str(x) for x in fix_of_plan_edges_probe_stack_491_496(tmp_path, p)["plan_issues"])

def test_effect_word_is_a_warning_only(tmp_path):
    p = plan_plan_edges_probe_stack_491_496(tmp_path, [task_plan_edges_probe_stack_491_496("T1", "scripts/deploy.py, tests/test_deploy.py", probe="run=python scripts/deploy.py")])
    out = lint_plan_edges_probe_stack_491_496(p)
    assert 'WARNING: PROBE: run=python scripts/deploy.py names "deploy": ' + TAIL_lint_probe_run_effects_711 in out
    assert "ISSUE: PROBE" not in out

def test_long_command_is_cut(tmp_path):
    long = "scripts/nightly.sh " + "--opt " * 20 + "--dry-run"
    p = plan_plan_edges_probe_stack_491_496(tmp_path, [task_plan_edges_probe_stack_491_496("T1", "src/a.py, tests/test_a.py", probe="run=" + long)])
    assert "PROBE: run=" + long[:57] + "... has a dry-run flag: " + TAIL_lint_probe_run_effects_711 in lint_plan_edges_probe_stack_491_496(p)

def test_plain_and_fenced_entries_stay_quiet(tmp_path):
    p = plan_plan_edges_probe_stack_491_496(tmp_path, [task_plan_edges_probe_stack_491_496("T1", "src/minisheet/cli.py, tests/test_cli.py", probe="run=python -m minisheet · raises=ValueError")],
             after="## Design\n```\n**Probe entry:** run=gh pr list\n```\n\n")
    assert "PROBE" not in lint_plan_edges_probe_stack_491_496(p)

def test_probe_plan_says_run_entries_run_for_real():
    text = (ROOT_lint_probe_run_effects_711 / "skills" / "writing-plans" / "probe-plan.md").read_text(encoding="utf-8")
    assert "Every `run=` entry is executed for real with fuzzed arguments appended" in text
    assert "fetches, pushes, opens pull requests, deploys or restarts a service gets `**Probe entry:** none (<why>)`" in text
    assert "scratch `HOME`" in text and "`GH_TOKEN`" in text and "`SSH_AUTH_SOCK`" in text


# ---- test_lint_pythonpath_712
# #712: plan lint warns once per task that owns package files commit_task cannot import by their package name.
PLAN_lint_pythonpath_712 = """# Plan
**Goal:** x.

### T1 tool · Complexity 2 · Est. context 30k
**Owns:** tools/pkg/__init__.py, tools/pkg/a.py, tools/pkg/b.py, tests/test_a.py

### T2 app · Complexity 2 · Est. context 30k
**Owns:** app/main.py, tests/test_main.py, docs/x.md
"""

WARN = ("WARNING: PYTHONPATH: T1 owns tools/pkg/__init__.py and 2 more, not importable by their own package name from the repo root, "
        "src/ or a pythonpath root; commit_task's import check fails on them unless you ")

def proj(tmp_path, text=PLAN_lint_pythonpath_712, cfg=None):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".git").mkdir()
    if cfg is not None:
        (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    (tmp_path / "plan.md").write_text(text, encoding="utf-8")
    return ptm.Plan.load(str(tmp_path / "plan.md"))

def test_warns_once_per_task(tmp_path):
    assert ptm.pythonpath_warnings(proj(tmp_path), tmp_path) == [
        WARN + 'add "pythonpath": ["tools"] to .superlite/test-cmd.json']

def test_configured_root_is_quiet(tmp_path):
    assert ptm.pythonpath_warnings(proj(tmp_path, cfg={"test": "pytest", "pythonpath": ["tools"]}), tmp_path) == []

def test_other_configured_root_names_the_entry_to_add(tmp_path):
    assert ptm.pythonpath_warnings(proj(tmp_path, cfg={"test": "pytest", "pythonpath": ["lib"]}), tmp_path) == [
        WARN + 'add "tools" to "pythonpath" in .superlite/test-cmd.json']

def test_existing_file_with_root_imports_is_quiet(tmp_path):
    text = PLAN_lint_pythonpath_712.replace("tools/pkg/__init__.py, tools/pkg/a.py, tools/pkg/b.py, tests/test_a.py", "tools/pkg/a.py")
    plan = proj(tmp_path, text)
    (tmp_path / "tools" / "pkg").mkdir(parents=True)
    (tmp_path / "tools" / "pkg" / "a.py").write_text("from tools.pkg import b\n", encoding="utf-8")
    (tmp_path / "tools" / "pkg" / "b.py").write_text("Y = 1\n", encoding="utf-8")
    assert ptm.pythonpath_warnings(plan, tmp_path) == []

def test_draft_task_and_no_root_are_skipped(tmp_path):
    text = PLAN_lint_pythonpath_712.replace("**Owns:** tools/pkg", "**Status:** draft\n**Owns:** tools/pkg")
    assert ptm.pythonpath_warnings(proj(tmp_path, text), tmp_path) == []
    assert ptm.pythonpath_warnings(ptm.Plan.load(str(tmp_path / "plan.md")), None) == []

def test_lint_prints_the_warning(tmp_path):
    proj(tmp_path)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", SUPERLITE_HOME=str(tmp_path / "home"))
    out = subprocess.run([sys.executable, str(ENTRY), "plan_tools", "lint", "--plan", str(tmp_path / "plan.md")],
                         capture_output=True, text=True, cwd=tmp_path, env=env, timeout=120).stdout
    assert out.count("WARNING: PYTHONPATH: T1 owns tools/pkg/__init__.py and 2 more") == 1


# ---- test_lint_reach_owns_606
# #601/#596 follow-ups (B146): lint warns on Running-app checks with no way in, symlinked Owns and Also-touches entries.
PLAN_TOOLS_lint_reach_owns_606 = "plan_tools"

UI = f"""# Plan
**Goal:** x.

{GRAPH}
### T1 inbox view · Complexity 3 · Est. context 30k
**Owns:** App/Views/InboxView.swift

### T2 empty fixture · Complexity 2 · Est. context 30k
**Owns:** App/Fixtures/EmptyInbox.swift

### T3 model · Complexity 2 · Est. context 30k
**Owns:** App/Model/Inbox.swift

## Running-app checks
- C1: iOS simulator; reach: -fixture empty-inbox (T2); see: the empty state text
- C2: iOS simulator; reach: open the inbox; see: three rows
- C3: macOS app; reach: Settings > Accounts; see: the account list
- C4: macOS app; reach: InboxView preview; see: the badge
- C5: web page; reach: http://localhost:3000/inbox; see: rows
- C6: iOS simulator; see: the title
"""

LINKS = f"""# Plan
**Goal:** x.

{GRAPH}
### T1 one · Complexity 2 · Est. context 30k
**Owns:** src/link.py, src/out.py, src/a.py

### T2 two · Complexity 2 · Est. context 30k
**Owns:** src/b.py

### T3 three · Complexity 2 · Est. context 30k
**Owns:** src/c.py
"""

ALSO = LINKS.replace("**Owns:** src/link.py, src/out.py, src/a.py",
                     "**Owns:** src/a.py\n**Also-touches:** src/b.py, src/a.py, src/z.py, src/c.py")

C2 = ('WARNING: REACH: C2 reach "open the inbox" names no launch argument, fixture, URL, UI path, preview or task; '
      "name the way in, or add a task that makes the state reachable and name it (reach: -fixture empty-inbox (T4))")

C3 = ('WARNING: REACH: C3 runs on macos, which test-cmd.json "launch" marks "worker": false, and its reach names no '
      "preview or task; reach it through a preview, or add a task that makes it reachable another way and name it")

C6 = "WARNING: REACH: C6 has no reach: part; name how the checker reaches the state (writing-plans: Reach)"

def proj_with(base, text, launch=None):
    proj = base / "proj"
    (proj / ".superlite").mkdir(parents=True)
    (proj / ".git").mkdir()
    if launch is not None:
        cfg = {"language": "swift", "test": "swift test", "launch": launch}
        (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    p = proj / "plan.md"
    p.write_text(text, encoding="utf-8")
    return proj, p

def lint_lint_reach_owns_606(base, proj, p):
    env = dict(os.environ, PYTHONIOENCODING="utf-8", SUPERLITE_HOME=str(base / "home"))
    return subprocess.run([sys.executable, str(ENTRY), PLAN_TOOLS_lint_reach_owns_606, "lint", "--plan", str(p)], capture_output=True, text=True,
                          cwd=proj, env=env, timeout=120).stdout

def test_reach_without_a_way_in_warns(tmp_path):
    proj, p = proj_with(tmp_path, UI)
    assert ptm.reach_warnings(ptm.Plan.load(str(p)), proj) == [C2, C6]

def test_reach_on_a_platform_no_worker_launches(tmp_path):
    launch = {"macos": {"worker": False, "why": "shares the user's container"}, "ios": {"worker": True}}
    proj, p = proj_with(tmp_path, UI, launch)
    assert ptm.reach_warnings(ptm.Plan.load(str(p)), proj) == [C2, C3, C6]

def test_reach_needs_ui_files(tmp_path):
    text = (UI.replace("App/Views/InboxView.swift", "src/inbox.py").replace("App/Fixtures/EmptyInbox.swift", "src/fixture.py")
            .replace("App/Model/Inbox.swift", "src/model.py"))
    proj, p = proj_with(tmp_path, text)
    assert ptm.reach_warnings(ptm.Plan.load(str(p)), proj) == []
    assert ptm.reach_warnings(ptm.Plan.load(str(p)), None) == []

@pytest.mark.parametrize("path, ui", [
    ("App/Views/InboxView.swift", True), ("web/src/Inbox.tsx", True), ("App/Main.storyboard", True),
    ("app/ui/Badge.kt", True), ("App/Model/Inbox.swift", False), ("src/inbox.py", False),
    ("Tests/AppTests/InboxViewTests.swift", False),
])
def test_ui_file(path, ui):
    assert ptm.ui_file(path) is ui

def test_symlinked_owns_name_their_target(tmp_path):
    proj, p = proj_with(tmp_path, LINKS)
    (proj / "src").mkdir()
    (proj / "lib").mkdir()
    (proj / "lib" / "real.py").write_text("R = 0\n", encoding="utf-8")
    (proj / "src" / "a.py").write_text("A = 0\n", encoding="utf-8")
    outside = tmp_path / "outside.py"
    outside.write_text("O = 0\n", encoding="utf-8")
    try:
        os.symlink("../lib/real.py", proj / "src" / "link.py")
        os.symlink(str(outside), proj / "src" / "out.py")
    except OSError:
        pytest.skip("no symlinks here")
    assert ptm.owns_link_warnings(ptm.Plan.load(str(p)), proj) == [
        "WARNING: OWNS: T1 owns src/link.py, a symlink to lib/real.py; commit_task counts the target as owned, "
        "but name lib/real.py in Owns so review and lint see the file the task edits",
        f"WARNING: OWNS: T1 owns src/out.py, a symlink to {os.path.realpath(outside)} outside the repository; "
        "edits through it are never committed, so own a file inside the repository",
    ]
    assert ptm.owns_link_warnings(ptm.Plan.load(str(p)), None) == []

def test_also_touches_entries(tmp_path):
    _, p = proj_with(tmp_path, ALSO)
    assert ptm.also_touches_warnings(ptm.Plan.load(str(p))) == [
        "WARNING: ALSO-TOUCHES: T1 lists src/a.py, which it owns already; drop it from Also-touches",
        "WARNING: ALSO-TOUCHES: T1 lists src/z.py, which no task owns; put it in T1's Owns "
        "(Also-touches is for a file a later task owns)",
        "WARNING: ALSO-TOUCHES: T1 lists src/c.py, owned by T3, which does not depend on T1; Also-touches is for a file "
        "a later task owns (an edge T1 --> T3), so add that edge or move the edit to T3",
    ]

def test_lint_prints_the_new_warnings(tmp_path):
    proj, p = proj_with(tmp_path, ALSO)
    assert "WARNING: ALSO-TOUCHES: T1 lists src/z.py, which no task owns" in lint_lint_reach_owns_606(tmp_path, proj, p)
    proj2, p2 = proj_with(tmp_path / "ui", UI)
    assert C2 in lint_lint_reach_owns_606(tmp_path, proj2, p2)


# ---- test_lint_review_plan_851
# #851: plan lint on a review plan (*.review.md) checks `## Key code changes`: 1 to 4 fenced snippets of at most 15 lines, no code block elsewhere.
NAME = "2026-11-15-tool.review.md"

FIG = "```mermaid\nflowchart LR\n  A[You] --> B[Tool]\n```\n"

def snippet(n_lines=3, fence="```", lang="python"):
    body = "\n".join(f"x{i} = {i}" for i in range(n_lines))
    return f"Why it matters.\n\n{fence}{lang}\n{body}\n{fence}\n"

def review(snippets=None, extra=""):
    text = "# Tool: review plan\n\n## Summary\nA small tool.\n\n## How it fits together\n" + FIG
    if snippets is not None:
        text += "\n## Key code changes\n" + "\n".join(snippets)
    return text + "\n## How we will know it works\n- It prints the count.\n" + extra

def line_of(text, ln, nth=0):
    return [i + 1 for i, l in enumerate(text.split("\n")) if l == ln][nth]

def lint_lint_review_plan_851(tmp_path, text, name=NAME):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return ptm.lint_review_plan(ptm.Plan.load(str(p)))

def run_cli(tmp_path, text, name=NAME):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    r = subprocess.run([sys.executable, str(ENTRY), "plan_tools", "lint", "--plan", str(p)],
                       capture_output=True, text=True, cwd=tmp_path)
    return r.returncode, r.stdout

def test_is_review_plan_by_name():
    assert ptm.is_review_plan("docs/plans/2026-11-15-x.review.md")
    assert ptm.is_review_plan("X.REVIEW.MD")
    assert not ptm.is_review_plan("docs/plans/2026-11-15-x.md")
    assert not ptm.is_review_plan(None)

def test_four_snippets_of_15_lines_pass(tmp_path):
    assert lint_lint_review_plan_851(tmp_path, review([snippet(15)] * 4)) == ([], [])

def test_no_section_passes(tmp_path):
    assert lint_lint_review_plan_851(tmp_path, review()) == ([], [])

def test_fifth_snippet_is_an_issue(tmp_path):
    text = review([snippet()] * 5)
    issues, _ = lint_lint_review_plan_851(tmp_path, text)
    starts = ", ".join(str(line_of(text, "```python", k)) for k in range(5))
    assert issues == [f"REVIEW: ## Key code changes holds 5 snippets; the cap is 4 (snippets at lines {starts})"]

def test_snippet_over_15_lines_is_an_issue(tmp_path):
    text = review([snippet(3), snippet(16)])
    issues, _ = lint_lint_review_plan_851(tmp_path, text)
    start = line_of(text, "```python", 1)
    assert issues == [f"REVIEW: snippet at line {start} in ## Key code changes has 16 lines; the cap is 15"]

def test_blank_lines_count(tmp_path):
    text = review(["```python\n" + "x = 1\n\n" * 8 + "```\n"])
    issues, _ = lint_lint_review_plan_851(tmp_path, text)
    assert issues == [f"REVIEW: snippet at line {line_of(text, '```python')} in ## Key code changes has 16 lines; the cap is 15"]

def test_empty_section_is_an_issue(tmp_path):
    text = review([])
    issues, _ = lint_lint_review_plan_851(tmp_path, text)
    head = line_of(text, "## Key code changes")
    assert issues == [f"REVIEW: ## Key code changes (line {head}) holds no snippet; add 1 to 4 fenced snippets or drop the section"]

def test_code_outside_the_section_is_an_issue(tmp_path):
    text = review([snippet()], extra="\n```bash\nwordcount sample.txt\n```\n")
    issues, _ = lint_lint_review_plan_851(tmp_path, text)
    assert issues == [f"REVIEW: code block at line {line_of(text, '```bash')} is outside ## Key code changes; "
                      "a review plan holds code only there"]

def test_code_without_the_section_is_an_issue(tmp_path):
    text = review(None, extra="\n```\nplain fence\n```\n")
    issues, _ = lint_lint_review_plan_851(tmp_path, text)
    assert len(issues) == 1 and "is outside ## Key code changes" in issues[0], issues

def test_mermaid_is_never_a_snippet(tmp_path):
    assert lint_lint_review_plan_851(tmp_path, review([snippet()] * 4 + [FIG])) == ([], [])

def test_heading_inside_a_snippet_does_not_end_the_section(tmp_path):
    text = review(["```markdown\n## Not a heading\n```\n", snippet()])
    assert lint_lint_review_plan_851(tmp_path, text) == ([], [])

def test_tilde_fence_counts(tmp_path):
    issues, _ = lint_lint_review_plan_851(tmp_path, review([snippet(fence="~~~")] * 5))
    assert len(issues) == 1 and "holds 5 snippets; the cap is 4" in issues[0], issues

def test_numbered_heading_counts(tmp_path):
    text = review([snippet()] * 5).replace("## Key code changes", "## 5. Key code changes:")
    issues, _ = lint_lint_review_plan_851(tmp_path, text)
    assert len(issues) == 1 and issues[0].startswith("REVIEW: ## Key code changes holds 5 snippets; the cap is 4"), issues

def test_two_sections_are_an_issue_and_count_together(tmp_path):
    text = review([snippet()] * 3, extra="\n## Key code changes\n" + snippet() + snippet())
    issues, _ = lint_lint_review_plan_851(tmp_path, text)
    a, b = line_of(text, "## Key code changes"), line_of(text, "## Key code changes", 1)
    assert issues[0] == f"REVIEW: ## Key code changes appears 2 times (lines {a}, {b}); keep one section"
    assert len(issues) == 2 and "holds 5 snippets; the cap is 4" in issues[1], issues

def test_unclosed_fence_is_an_issue(tmp_path):
    text = review([snippet()]) + "\n```python\nx = 1\n"
    issues, _ = lint_lint_review_plan_851(tmp_path, text)
    assert issues == [f"REVIEW: code fence at line {line_of(text, '```python', 1)} is never closed"]

def test_cli_ok_and_issue_exit_codes(tmp_path):
    code, out = run_cli(tmp_path, review([snippet(15)] * 4))
    assert code == 0 and out.strip().splitlines()[-1] == "lint: ok", out
    code, out = run_cli(tmp_path, review([snippet()] * 5))
    assert code == 1, out
    assert "ISSUE: REVIEW: ## Key code changes holds 5 snippets; the cap is 4" in out
    assert out.strip().splitlines()[-1] == "lint: 1 issue(s)"
    assert "no task headings" not in out and "taskgraph" not in out and "Coverage" not in out

def test_machine_plan_lint_is_unchanged(tmp_path):
    code, out = run_cli(tmp_path, review([snippet()] * 5), name="2026-11-15-tool.md")
    assert code == 1 and "no task headings" in out and "REVIEW:" not in out, out


# ---- test_lint_review_coverage_1594
# #1594: plan lint checks the Coverage table of a review plan.
NAMES = ptm.load_coverage().categories(root=Path("/nonexistent-root"))

ROWS = "| Category | State | Basis |\n|---|---|---|\n" + "".join(f"| {n[0]} | settled | the user's words |\n" for n in NAMES)

TOPIC = "\n## Coverage\n\n| Topic | Answer |\n|---|---|\n| Storage | files on disk |\n"

FIRST = "COVERAGE: no row for 'Scope and success criteria'"

def coverage_items(text, tmp_path):
    return [i for i in lint_lint_review_plan_851(tmp_path, text)[0] if i.startswith("COVERAGE:")]

def test_no_coverage_section_no_line(tmp_path):
    assert not [i for i in lint_lint_review_plan_851(tmp_path, review())[0] if i.startswith("COVERAGE:")]

def test_review_plan_topic_table_is_flagged(tmp_path):
    issues = lint_lint_review_plan_851(tmp_path, review(extra=TOPIC))[0]
    assert any(i.startswith(FIRST) for i in issues)

def test_review_plan_category_table_passes(tmp_path):
    assert not coverage_items(review(extra="\n## Coverage\n\n" + ROWS), tmp_path)

def test_review_plan_coverage_off(tmp_path):
    assert not coverage_items(review(extra=TOPIC + "\n**Coverage:** off (small)\n"), tmp_path)

def test_review_plan_compact_from_spec(tmp_path):
    rows = ("| Category | State | Basis |\n|---|---|---|\n| Scope and success criteria | settled | the user's words |\n"
            "| Persistence and migration | n/a | no stored data |\n")
    p = tmp_path / NAME
    p.write_text(review(extra="\n## Coverage\n\n" + rows), encoding="utf-8")
    spec = tmp_path / "spec.md"
    spec.write_text("# S\n\n**Coverage:** compact\n", encoding="utf-8")
    assert not [i for i in ptm.lint_review_plan(ptm.Plan.load(str(p)), str(spec))[0] if i.startswith("COVERAGE:")]
    spec.write_text("# S\n", encoding="utf-8")
    assert [i for i in ptm.lint_review_plan(ptm.Plan.load(str(p)), str(spec))[0] if i.startswith("COVERAGE:")]

def test_cli_prints_coverage_issue(tmp_path):
    code, out = run_cli(tmp_path, review(extra=TOPIC))
    assert code == 1
    assert f"ISSUE: {FIRST}" in out


# ---- test_0_3_1_scripts (helpers only)
# ------------------------------------------------------------------ F3: draft tasks
def make_plan_0_3_1_scripts(tmp_path, statuses, edges, body_extra=None):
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


# ---- test_lint_rulings_1567
# #1567: plan lint honours rulings in .superlite/progress.md and `Ruling: accept predicted N min` for MISSED TARGET.
HERE = TESTS_SCRIPTS

LINT = ("--stated", "--max-task-min", "10")

def _git_init(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=env, capture_output=True)

def _chain_plan(tmp_path):
    _git_init(tmp_path)
    return make_plan_0_3_1_scripts(tmp_path, {f"T{i}": None for i in range(1, 11)}, [("T1", "T2"), ("T2", "T3"), ("T3", "T4")])

def _progress(tmp_path, text):
    p = tmp_path / ".superlite" / "progress.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text + "\n", encoding="utf-8")

def _lint(plan, *extra):
    return run_lint_rulings_1567("plan_tools", "lint", "--plan", plan, *LINT, *extra)

def _cid(out):
    return re.search(r"CHAIN \[(chain-[0-9a-f]{4})\]", out).group(1)

def _target_plan(tmp_path):
    _git_init(tmp_path)
    plan = make_plan_0_3_1_scripts(tmp_path, {"T1": None, "T2": None}, [("T1", "T2")])
    plan.write_text(plan.read_text(encoding="utf-8").replace("**Goal:** test.", "**Goal:** test.\n**Target-min:** 1", 1), encoding="utf-8")
    return plan

def _total(plan):
    return float(re.search(r"MISSED TARGET: predicted (\d+\.\d) min", _lint(plan).stdout).group(1))

def test_chain_ruling_in_progress_md_is_accepted(tmp_path):
    plan = _chain_plan(tmp_path)
    cid = _cid(_lint(plan).stdout)
    _progress(tmp_path, f"- Ruling: sequential [{cid}] - one shared parser")
    r = _lint(plan)
    assert "CHAIN" not in r.stdout
    assert f"NOTE: accepted Ruling: sequential [{cid}] chain T1 -> T2 -> T3 -> T4 20.0 min vs baseline 7.1 min (costs 12.9 min): one shared parser" in r.stdout

def test_chain_ruling_in_progress_md_with_wrong_id_is_ignored(tmp_path):
    plan = _chain_plan(tmp_path)
    cid = _cid(_lint(plan).stdout)
    _progress(tmp_path, "- Ruling: sequential [chain-0000] - x")
    r = _lint(plan)
    assert f"CHAIN [{cid}]" in r.stdout and "without this id was ignored" in r.stdout

def test_chain_issue_names_progress_md(tmp_path):
    plan = _chain_plan(tmp_path)
    line = next(ln for ln in _lint(plan).stdout.splitlines() if "CHAIN [" in ln)
    cid = _cid(line)
    assert line.rstrip().endswith(f"add Ruling: sequential [{cid}] - <why> to the plan or .superlite/progress.md")

def test_target_ruling_in_plan_is_accepted(tmp_path):
    plan = _target_plan(tmp_path)
    t = _total(plan)
    x = math.ceil(t)
    plan.write_text(plan.read_text(encoding="utf-8") + f"\nRuling: accept predicted {x} min - forced order - a few minutes\n", encoding="utf-8")
    r = _lint(plan)
    assert not any(ln.startswith("MISSED TARGET") for ln in r.stdout.splitlines())
    assert f"NOTE: accepted Ruling: accept predicted {x:g} min: predicted {t:.1f} min vs target 1.0 min: forced order - a few minutes" in r.stdout.splitlines()

def test_target_ruling_in_progress_md_with_tilde_is_accepted(tmp_path):
    plan = _target_plan(tmp_path)
    t = _total(plan)
    x = math.ceil(t)
    _progress(tmp_path, f"- Ruling: accept predicted ~{x} min - forced order")
    r = _lint(plan)
    assert not any(ln.startswith("MISSED TARGET") for ln in r.stdout.splitlines())
    assert f"NOTE: accepted Ruling: accept predicted {x:g} min: predicted {t:.1f} min vs target 1.0 min: forced order" in r.stdout.splitlines()

def test_target_ruling_below_prediction_is_ignored(tmp_path):
    plan = _target_plan(tmp_path)
    t = _total(plan)
    x = math.floor(t) - 1
    _progress(tmp_path, f"- Ruling: accept predicted {x} min - too low")
    line = next(ln for ln in _lint(plan).stdout.splitlines() if ln.startswith("MISSED TARGET"))
    assert line.endswith(f" (a Ruling: accept predicted {x:g} min was ignored: the prediction is above it)")

def test_accepted_target_leaves_plan_issues(tmp_path):
    plan = _target_plan(tmp_path)
    x = math.ceil(_total(plan))
    _progress(tmp_path, f"- Ruling: accept predicted {x} min - forced order")
    cp = run_lint_rulings_1567("plan_tools", "lint", "--stable", "--plan", plan, *LINT)
    data = json.loads((tmp_path / ".superlite" / "stable.json").read_text(encoding="utf-8"))
    assert not any(i.startswith("MISSED TARGET") for i in data["plan_issues"]), cp.stdout + cp.stderr
    accepted = json.loads((tmp_path / ".superlite" / "chain-rulings.json").read_text(encoding="utf-8"))
    assert not any("accept predicted" in a for a in accepted)

def _missed(plan):
    return any(ln.startswith("MISSED TARGET") for ln in _lint(plan).stdout.splitlines())

def test_ruling_in_prose_or_fence_does_not_count(tmp_path):
    plan = _target_plan(tmp_path)
    plan.write_text(plan.read_text(encoding="utf-8") + "\nExample: Ruling: accept predicted 999 min - x\n\n```\nRuling: accept predicted 999 min - x\n```\n", encoding="utf-8")
    assert _missed(plan)
    cplan = _chain_plan(tmp_path / "c")
    cid = _cid(_lint(cplan).stdout)
    cplan.write_text(cplan.read_text(encoding="utf-8") + f"\n```\nRuling: sequential [{cid}] - x\n```\n", encoding="utf-8")
    assert f"CHAIN [{cid}]" in _lint(cplan).stdout

def test_superseded_target_ruling_does_not_count(tmp_path):
    plan = _target_plan(tmp_path)
    _progress(tmp_path, "- Ruling: accept predicted 999 min - x (superseded)")
    assert _missed(plan)

def test_target_ruling_needs_a_reason(tmp_path):
    plan = _target_plan(tmp_path)
    _progress(tmp_path, "- Ruling: accept predicted 999 min")
    assert _missed(plan)

def test_bold_ruling_counts(tmp_path):
    plan = _target_plan(tmp_path)
    x = math.ceil(_total(plan))
    _progress(tmp_path, f"**Ruling:** accept predicted {x} min - forced")
    assert not _missed(plan)

def test_active_rulings_order():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        _git_init(root)
        (root / ".superlite").mkdir()
        (root / ".superlite" / "progress.md").write_text("- Ruling: accept predicted 30 min - forced\n", encoding="utf-8")
        plan = root / "plan.md"
        plan.write_text("Ruling: sequential [chain-ab12] - one parser\n", encoding="utf-8")
        assert plan_tools.active_rulings(plan_tools.Plan.load(str(plan))) == ["sequential [chain-ab12] - one parser", "accept predicted 30 min - forced"]

def test_lockfile_quiet_when_wave0_off_soft_edge(tmp_path):
    from helpers import make_plan as mk
    sig = "f(x: int) -> int"
    tasks = [{"id": "T1", "owns": "package.json, bun.lock", "produces": sig}, {"id": "T2", "owns": "src/a.ts", "consumes": f"{sig} (T1)"}]
    plan = mk(tmp_path, tasks, [("T1", "T2")], header="**Wave0:** none")
    p = plan_tools.Plan.load(str(plan))
    assert plan_tools.lockfile_warnings(p, plan_tools.parse_taskgraph(p)) == []


# ---- test_lint_seam_probe_forecast_594
# #594/B145: plain-edge seams, probe parameter types, forecast inputs note.
PLAN_TOOLS_lint_seam_probe_forecast_594 = "plan_tools"

READING = """# Plan
**Goal:** x.

```mermaid
%% taskgraph
flowchart LR
  T1 --> T2
```

### T1 read the spec · Complexity 3 · Est. context 30k
**Owns:** none

### T2 build · Complexity 3 · Est. context 30k
**Owns:** src/app/b.py
"""

PROBE = """# Plan
**Goal:** x.

```mermaid
%% taskgraph
flowchart LR
  T1 --> T2
```

### T1 metrics · Complexity 3 · Est. context 30k
**Owns:** src/m.py
**Produces:** m.measurement_counts(counts: dict[str, int]) -> int

### T2 check · Complexity 3 · Est. context 30k
**Owns:** src/c.py
**Probe entry:** call=m.measurement_counts
"""

PROSE = {"time_factor": 2.0}

def env(tmp_path, **extra):
    e = dict(os.environ, PYTHONIOENCODING="utf-8", SUPERLITE_HOME=str(tmp_path / "home"), **extra)
    return e

def write_lint_seam_probe_forecast_594(tmp_path, text):
    proj = tmp_path / "proj"
    (proj / ".superlite").mkdir(parents=True)
    (proj / ".git").mkdir()
    p = proj / "plan.md"
    p.write_text(text, encoding="utf-8")
    return proj, p

def run_lint_seam_probe_forecast_594(tmp_path, proj, *args, **extra):
    return subprocess.run([sys.executable, str(ENTRY), PLAN_TOOLS_lint_seam_probe_forecast_594, *args], capture_output=True, text=True, cwd=proj,
                          env=env(tmp_path, **extra), timeout=120)

def test_reading_task_edge_is_no_seam(tmp_path):
    proj, p = write_lint_seam_probe_forecast_594(tmp_path, READING)
    r = run_lint_seam_probe_forecast_594(tmp_path, proj, "taskgraph", "--plan", str(p), "--format", "full")
    assert json.loads(r.stdout)["seams"] == []
    assert not any(x.startswith("seam") for x in io.review_reasons(str(p), "T2"))

def test_seams_of_values():
    graph = {"T1": [], "T2": ["T1"]}
    plan = ptm.Plan.load  # noqa: F841
    assert ptm.seams_of(graph) == ["T1↔T2"]

def test_plain_edge_dropped_with_plan(tmp_path):
    _, p = write_lint_seam_probe_forecast_594(tmp_path, READING)
    plan = ptm.Plan.load(str(p))
    assert ptm.seams_of({"T1": [], "T2": ["T1"]}, plan) == []
    assert ptm.seams_of({"T8": [], "T9": ["T8"]}, plan) == ["T8↔T9"]

def test_file_owning_edge_stays_seam(tmp_path):
    _, p = write_lint_seam_probe_forecast_594(tmp_path, READING.replace("**Owns:** none", "**Owns:** src/a.py"))
    assert ptm.seams_of({"T1": [], "T2": ["T1"]}, ptm.Plan.load(str(p))) == ["T1↔T2"]

def test_next_tasks_full_drops_plain_edge(tmp_path):
    _, p = write_lint_seam_probe_forecast_594(tmp_path, READING)
    nt._GRAPHS.clear()
    assert nt.taskgraph_full(str(p))["seams"] == []

def test_dict_param_call_rejected(tmp_path):
    proj, p = write_lint_seam_probe_forecast_594(tmp_path, PROBE)
    out = run_lint_seam_probe_forecast_594(tmp_path, proj, "lint", "--plan", str(p)).stdout
    assert ("PROBE: call=m.measurement_counts takes counts: dict[str, int]; probes pass one text argument (str)") in out

def test_text_param_issue_values():
    f = ptm.text_param_issue
    assert f("counts: dict[str, int]") == "counts: dict[str, int]"
    assert f("text: str") is None
    assert f("raw") is None
    assert f("s: Optional[str], n: int = 3") is None
    assert f("self, ref: 'str | None'", method=True) is None
    assert f("x: Any") is None
    assert f("x: Union[str, None]") is None
    assert f("x: typing.Optional[str]") is None
    assert f("x: None | str") is None

def test_str_param_call_passes(tmp_path):
    proj, p = write_lint_seam_probe_forecast_594(tmp_path, PROBE.replace("dict[str, int]", "str"))
    assert "PROBE:" not in run_lint_seam_probe_forecast_594(tmp_path, proj, "lint", "--plan", str(p)).stdout

def test_forecast_inputs_note_values():
    f = ptm.forecast_inputs_note
    assert f({"time": {}}) == "inputs: live inputs off (test minutes and contention not read)"
    live = {"tests": {"fast_min": None, "full_min": 4, "full_source": "test-cmd.json", "slots": 3},
            "contention": {"factor": 1.0, "slots": 3}}
    assert f({"prose": PROSE, "live": live}) == "inputs: fast test minutes missing (no test-cmd.json run_min, under 3 ledger runs)"
    live2 = {"tests": {"fast_min": 1, "full_min": 4, "full_source": "test-cmd.json", "slots": None},
             "contention": {"factor": 1.5, "slots": 2}}
    assert f({"live": live2}) == "inputs: contention x1.5 (default 2 build slots); prose x2.0 time, x3.0 calls (built-in default)"
    assert f({"prose": PROSE, "live": live2 | {"tests": dict(live2["tests"], slots=2)}}) == ""

def test_lint_line_names_inputs(tmp_path):
    feat = "\n**Components:** 1\n**LOC owned:** 50\n**Tests:** fast"
    proj, p = write_lint_seam_probe_forecast_594(tmp_path, READING.replace("**Owns:** none", "**Owns:** src/a.py" + feat).replace("**Owns:** src/app/b.py", "**Owns:** src/app/b.py" + feat))
    out = run_lint_seam_probe_forecast_594(tmp_path, proj, "lint", "--stable", "--plan", str(p), SUPERLITE_FORECAST_LIVE="0").stdout
    assert "· inputs: live inputs off" in out


# ---- test_lint_tests_nocmd_566
# #566: lint warns when no test command resolves and a task names no **Tests:** cmd=.
TAIL_lint_tests_nocmd_566 = ('so their sl run_tests --task stops with "no test command found": run /superlite:setup (it proposes the '
        "project's test command and writes .superlite/test-cmd.json) or name each task's command: **Tests:** fast cmd=<command>")

@pytest.fixture
def no_user_file(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(tmp_path / "no-user-file.json"))

def task_lint_tests_nocmd_566(n, owns, tests="fast", extra=()):
    return [f"### T{n} t{n} · Complexity 1", f"**Owns:** {owns}", f"**Tests:** {tests}", "**Components:** 1",
            "**LOC owned:** 20", *extra, ""]

def project_lint_tests_nocmd_566(tmp_path, tasks, marker=None):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    if marker:
        (tmp_path / marker[0]).write_text(marker[1], encoding="utf-8")
    nodes = [f"  T{i + 1}[t]" for i in range(len(tasks))]
    p = tmp_path / "plan.md"
    p.write_text("\n".join(["# Plan", "**Goal:** test.", "", "```mermaid", "flowchart LR", *nodes, "  %% taskgraph", "```", "",
                            *[ln for t in tasks for ln in t]]), encoding="utf-8")
    return p

def lines_of(p):
    plan = plan_tools.Plan.load(str(p))
    issues, warns = plan_tools.lint_plan(plan, plan_tools.build_parser().parse_args(["lint", "--plan", str(p)]))
    return [w for w in warns if "TESTS:" in w], [str(i) for i in issues if str(i).startswith("TESTS:")]

@pytest.mark.usefixtures("no_user_file")
def test_no_command_warns_once_for_tasks_without_cmd(tmp_path):
    p = project_lint_tests_nocmd_566(tmp_path, [task_lint_tests_nocmd_566(1, "Sources/App/A.swift, Tests/AppTests/ATests.swift"),
                           task_lint_tests_nocmd_566(2, "Sources/App/B.swift", tests="fast cmd=Scripts/test.sh"),
                           task_lint_tests_nocmd_566(3, "App/C.swift", tests="build"),
                           task_lint_tests_nocmd_566(4, "docs/notes.md"),
                           task_lint_tests_nocmd_566(5, "Sources/App/D.swift")])
    assert lines_of(p) == (["WARNING: TESTS: no test command resolves for this project; T1, T5 name no **Tests:** cmd=, " + TAIL_lint_tests_nocmd_566], [])

@pytest.mark.usefixtures("no_user_file")
def test_no_warning_when_a_command_resolves(tmp_path):
    assert lines_of(project_lint_tests_nocmd_566(tmp_path, [task_lint_tests_nocmd_566(1, "src/a.go")], marker=("go.mod", "module m\n"))) == ([], [])

@pytest.mark.usefixtures("no_user_file")
def test_no_warning_when_every_task_names_cmd(tmp_path):
    assert lines_of(project_lint_tests_nocmd_566(tmp_path, [task_lint_tests_nocmd_566(1, "Sources/A.swift", tests="fast cmd=Scripts/test.sh")])) == ([], [])

@pytest.mark.usefixtures("no_user_file")
def test_more_than_five_tasks_are_cut(tmp_path):
    p = project_lint_tests_nocmd_566(tmp_path, [task_lint_tests_nocmd_566(i, f"Sources/F{i}.swift") for i in range(1, 8)])
    assert lines_of(p)[0] == ["WARNING: TESTS: no test command resolves for this project; T1, T2, T3, T4, T5 +2 more name no **Tests:** cmd=, " + TAIL_lint_tests_nocmd_566]

@pytest.mark.usefixtures("no_user_file")
def test_draft_task_skipped_and_no_root(tmp_path):
    p = project_lint_tests_nocmd_566(tmp_path, [task_lint_tests_nocmd_566(1, "Sources/A.swift", extra=["**Status:** draft"])])
    assert lines_of(p) == ([], [])
    plan = plan_tools.Plan.load(str(p))
    assert plan_tools.no_command_warnings(plan, None) == []


# ---- test_lint_ticket_911
# #911: lint warns on mixed per-task tracker keys and on commit template fields a task leaves unset.
PLAN_TOOLS_lint_ticket_911 = "plan_tools"

TAIL_lint_ticket_911 = " have no **Ticket:** while T1, T3 have one and the plan header has none; give each task its key, or put one **Ticket:** in the plan header"

def make_lint_ticket_911(base, header="", tasks=None, name="plan.md"):
    """tasks: list of (id, extra field lines, status)."""
    text = f"# Plan\n**Goal:** x.\n{header}\n"
    for i, (tid, extra, status) in enumerate(tasks):
        text += f"\n### {tid} thing{i} · Complexity 2 · Est. context 30k\n**Owns:** src/{tid.lower()}.py\n"
        if status:
            text += f"**Status:** {status}\n"
        for line in extra:
            text += line + "\n"
    p = base / name
    p.write_text(text, encoding="utf-8")
    return p

def warns_lint_ticket_911(base, header, tasks, root=None):
    p = make_lint_ticket_911(base, header, tasks)
    return ptm.subject_warnings(ptm.Plan.load(str(p)), root)

def mixed():
    return [("T1", ["**Ticket:** A-1"], None), ("T2", [], None), ("T3", ["**Ticket:** A-3"], None), ("T4", [], None)]

def test_mixed_keys_warn(tmp_path):
    assert warns_lint_ticket_911(tmp_path, "", mixed()) == ["WARNING: TICKET: T2, T4" + TAIL_lint_ticket_911]

def test_one_id_singular(tmp_path):
    out = warns_lint_ticket_911(tmp_path, "", [("T1", ["**Ticket:** A-1"], None), ("T2", [], None)])
    assert out == ["WARNING: TICKET: T2 has no **Ticket:** while T1 has one and the plan header has none; "
                   "give each task its key, or put one **Ticket:** in the plan header"]

def test_header_key_quiet(tmp_path):
    assert warns_lint_ticket_911(tmp_path, "**Ticket:** A-0", mixed()) == []

def test_all_or_none_quiet(tmp_path):
    keyed = [(f"T{i}", [f"**Ticket:** A-{i}"], None) for i in (1, 2, 3)]
    bare = [(f"T{i}", [], None) for i in (1, 2, 3)]
    assert warns_lint_ticket_911(tmp_path, "", keyed) == []
    assert warns_lint_ticket_911(tmp_path, "", bare) == []

def test_draft_ignored(tmp_path):
    tasks = [("T1", ["**Ticket:** A-1"], None), ("T2", ["**Ticket:** A-2"], None), ("T3", [], "draft")]
    assert warns_lint_ticket_911(tmp_path, "", tasks) == []

def test_list_cut_at_five(tmp_path):
    tasks = [("T1", ["**Ticket:** A-1"], None)] + [(f"T{i}", [], None) for i in range(2, 9)]
    out = warns_lint_ticket_911(tmp_path, "", tasks)
    assert len(out) == 1
    assert out[0].startswith("WARNING: TICKET: T2, T3, T4, T5, T6 +2 more have no **Ticket:**")

COMMIT = "**Ticket:** A-0\n**Commit:** `{type}({scope}): {ticket} {title}`"

def scoped(*missing):
    tasks = [("T1", ["**Type:** feat", "**Scope:** a"], None)]
    for tid in missing:
        tasks.append((tid, ["**Type:** fix"], None))
    return tasks

def test_commit_field_missing_warns(tmp_path):
    assert warns_lint_ticket_911(tmp_path, COMMIT, scoped("T2")) == [
        "WARNING: COMMIT: T2 has no **Scope:** for {scope} in the commit subject template; "
        "its subject leaves it out (set it on the task or in the plan header)"]
    assert warns_lint_ticket_911(tmp_path, COMMIT, scoped("T2", "T3")) == [
        "WARNING: COMMIT: T2, T3 have no **Scope:** for {scope} in the commit subject template; "
        "their subjects leave it out (set it on the task or in the plan header)"]

def test_header_field_quiet(tmp_path):
    assert warns_lint_ticket_911(tmp_path, COMMIT + "\n**Scope:** core", scoped("T2")) == []

def test_default_template_quiet(tmp_path):
    tasks = [(f"T{i}", [f"**Ticket:** A-{i}"], None) for i in (1, 2)]
    assert warns_lint_ticket_911(tmp_path, "", tasks) == []

def test_testcmd_template_read(tmp_path):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"test": "pytest", "commit_subject": "{type}: {title}"}), encoding="utf-8")
    out = warns_lint_ticket_911(tmp_path, "", [("T1", [], None)], root=tmp_path)
    assert len(out) == 1
    assert out[0].startswith("WARNING: COMMIT: T1 has no **Type:** for {type}")

def test_lint_prints_both(tmp_path):
    tasks = [("T1", ["**Ticket:** A-1", "**Type:** feat", "**Scope:** a"], None), ("T2", ["**Type:** fix"], None)]
    p = make_lint_ticket_911(tmp_path, "**Commit:** `{type}({scope}): {ticket} {title}`", tasks)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", SUPERLITE_HOME=str(tmp_path / "home"))
    out = subprocess.run([sys.executable, str(ENTRY), PLAN_TOOLS_lint_ticket_911, "lint", "--plan", str(p)], capture_output=True, text=True,
                         cwd=tmp_path, env=env, timeout=120).stdout
    assert "WARNING: TICKET: T2 has no **Ticket:** while T1 has one" in out
    assert "WARNING: COMMIT: T2 has no **Scope:** for {scope}" in out


# ---- test_lint_types_805
# #805: lint rejects a type a Produces signature names that a task the producer does not depend on declares.
OFF_lint_types_805 = "**Wave0:** none"

ENUM = "state.MergeState(Enum)"

RUN = "merge.run(x: int) -> MergeState"

def types_lines(tmp_path, tasks, edges=(), header=OFF_lint_types_805):
    p = make_plan(tmp_path, tasks, edges, header=header)
    plan = plan_tools.Plan.load(str(p))
    issues, _ = plan_tools.lint_plan(plan, plan_tools.build_parser().parse_args(["lint", "--plan", str(p)]))
    return [str(i) for i in issues if str(i).startswith("TYPES:")]

def test_consumer_declares_type(tmp_path):
    got = types_lines(tmp_path, [{"id": "T3", "produces": ENUM}, {"id": "T4", "produces": RUN}], [("T4", "T3")])
    assert got == ["TYPES: T4 Produces names MergeState, which T3 declares, and T3 depends on T4: "
                   "declare MergeState in T4 or in a task both depend on"]

def test_by_name_consume_declares(tmp_path):
    got = types_lines(tmp_path, [{"id": "T3"}, {"id": "T4", "consumes": "MergeState (T3, by name)", "produces": RUN}],
                      [("T4", "T3")])
    assert got == ["TYPES: T4 Produces names MergeState, which T3 declares, and T3 depends on T4: "
                   "declare MergeState in T4 or in a task both depend on"]

def test_parallel_unstubbed(tmp_path):
    got = types_lines(tmp_path, [{"id": "T3", "produces": ENUM}, {"id": "T4", "produces": RUN}])
    assert got == ["TYPES: T4 Produces names MergeState, which T3 declares; T4 does not depend on T3 and no Wave 0 stub "
                   "of T3 provides it: declare MergeState in T4, or add T3 --> T4"]

def test_parallel_stubbed_ok(tmp_path):
    tasks = [{"id": "T3", "owns": "src/pkg/state.py, tests/test_state.py", "produces": ENUM},
             {"id": "T4", "consumes": f"{ENUM} (T3)", "produces": RUN}]
    assert types_lines(tmp_path, tasks, header="") == []

def test_ancestor_or_self_ok(tmp_path):
    tasks = [{"id": "T3", "produces": ENUM}, {"id": "T4", "produces": RUN}]
    assert types_lines(tmp_path, tasks, [("T3", "T4")]) == []
    assert types_lines(tmp_path, [{"id": "T4", "produces": f"{ENUM} · {RUN}"}]) == []


# ---- test_plan_flag_every_tool_1312
# #1312, #1346: every sl tool leaf accepts --plan P and ignores it.
#
# The walk drives every leaf of every tool the doc-contract parser capture finds as
# `<tool> [sub ...] [LEAF_ARGS] --help --plan P` in one child Python, with
# ArgumentParser.parse_known_args recorded, in two passes: P=x in an empty temporary folder, and
# P=<repo>/.superlite in a temporary git repository holding that run folder (fleet resolves --plan
# as a run folder before argparse; backlog start reads the repository first). A leaf rejects --plan
# when the last parser a pass called received it and has no --plan option; it is reached when a
# pass called a parser. Every leaf of a tool that builds an ArgumentParser must be reached and
# accept. --help ends each parse before the tool acts; a tool that acts before parsing writes only
# into the child's temporary HOME and cwd. Tools without an ArgumentParser parse by hand.
SCRIPTS_plan_flag_every_tool_1312 = dcp.SKILL / "scripts"

GATE = "graphify_gate"

EPILOG = "--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)"

LEAF_ARGS = {"backlog notes": ["B1"]}  # backlog notes takes its batch before any option

TOOLS_plan_flag_every_tool_1312 = sorted(n for n, p in dcp._tool_files().items() if "ArgumentParser(" in dcp.tool_source(p))

def _env(home: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SUPERLITE_", "GIT_"))}
    env.update({"HOME": str(home), "XDG_CACHE_HOME": str(home), "SUPERLITE_CACHE_DIR": str(home), "PYTHONUTF8": "1"})
    return env

def _leaves(node, path):
    if not node["subs"]:
        yield path
        return
    for sub, child in sorted(node["subs"].items()):
        yield from _leaves(child, path + [sub])

def _walk(plan: str) -> dict:
    """In this process: every leaf driven with --help --plan PLAN -> {"tool sub": accepts|rejects|unreached}."""
    tree = dcp._capture_all()["tools"]
    # the tool folders come first on the child's PYTHONPATH (_run_walk)
    out = {}
    for name, path in dcp._tool_files().items():
        node = tree.get(name)
        if node is None:
            continue
        for leaf in _leaves(node, []):
            key = " ".join([name, *leaf])
            seen = []
            orig = argparse.ArgumentParser.parse_known_args

            def rec(self, args=None, namespace=None, _orig=orig, _seen=seen):
                _seen.append((self, list(sys.argv[1:] if args is None else args)))
                return _orig(self, args, namespace)

            argparse.ArgumentParser.parse_known_args = rec
            try:
                sys.argv = [str(path), *leaf, *LEAF_ARGS.get(key, []), "--help", "--plan", plan]
                dcp._isolated(lambda: dcp.run_tool(path))
            except Exception:
                seen.clear()
            finally:
                argparse.ArgumentParser.parse_known_args = orig
            if not seen:
                out[key] = "unreached"
                continue
            parser, args = seen[-1]
            got = any(a == "--plan" or a.startswith("--plan=") for a in args)
            out[key] = "rejects" if got and "--plan" not in parser._option_string_actions else "accepts"
    return out

def _run_walk(home: Path, cwd: Path, plan: str) -> dict:
    root = Path(__file__).resolve().parents[2]  # the merged module runs as a script: its imports need the pytest pythonpath
    pythonpath = os.pathsep.join([str(dcp.SKILL / "probes"), *(str(root / d) for d in (".", "src", "tests/scripts", "tests"))])
    r = subprocess.run([sys.executable, str(Path(__file__).resolve()), plan], cwd=cwd, env={**_env(home), "PYTHONPATH": pythonpath},
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout)

@pytest.fixture(scope="module")
def walk() -> dict:
    """Both passes merged: rejects when a pass saw it reject, else accepts when a pass reached it."""
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        for d in ("home1", "home2", "bare", "repo/.superlite"):
            (t / d).mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(t / "repo")], check=True, capture_output=True, env=_env(t / "home2"))
        passes = [_run_walk(t / "home1", t / "bare", "x"),
                  _run_walk(t / "home2", t / "repo", str(t / "repo" / ".superlite"))]
    merged = {}
    for key in set().union(*passes):
        states = {p.get(key, "unreached") for p in passes}
        merged[key] = next(s for s in ("rejects", "accepts", "unreached") if s in states)
    return merged

def _gate(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if k != "SUPERLITE_ALLOW_INSTALL"}
    r = subprocess.run([sys.executable, str(ENTRY), GATE, *args], cwd=tmp_path, env=env,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout, r.stderr

def test_graphify_gate_accepts_plan_anywhere(tmp_path):
    root = str(tmp_path)
    code, base, err = _gate(tmp_path, "--root", root)
    assert code == 0, err
    assert json.loads(base)["reason"] == "small repo"
    for args in (["--plan", "x", "--root", root],
                 ["--root", root, "--plan=x"],
                 ["--min-files", "50", "--plan", ".superlite", "--root", root]):
        code, out, err = _gate(tmp_path, *args)
        assert code == 0, (args, err)
        assert json.loads(out) == json.loads(base), args

def test_graphify_gate_help_names_plan(tmp_path):
    code, out, err = _gate(tmp_path, "--help")
    assert code == 0, err
    assert EPILOG in " ".join(out.split())

def test_walk_reaches_the_leaves_1346_names(walk):
    for key in ("fleet wait", "fleet spawn", "fleet status", "backlog start", "backlog notes", "plan_tools packet"):
        assert walk.get(key, "unreached") != "unreached", key
    assert walk.get("graphify_gate") == "accepts"
    assert len(walk) >= 130, len(walk)

@pytest.mark.parametrize("tool", TOOLS_plan_flag_every_tool_1312)
def test_tool_takes_plan(walk, tool):
    mine = {k: v for k, v in walk.items() if k.split(" ", 1)[0] == tool}
    assert mine, f"{tool}: no leaf walked, though it builds an ArgumentParser"
    rejects = sorted(k for k, v in mine.items() if v == "rejects")
    assert not rejects, f"these leaves reject --plan; give each --plan (accepted and ignored, #336): {rejects}"
    unreached = sorted(k for k, v in mine.items() if v == "unreached")
    assert not unreached, f"the walk does not reach these leaves; give them LEAF_ARGS: {unreached}"

def _corrections(tmp_path, *args):
    r = subprocess.run([sys.executable, str(ENTRY), "corrections", *args], cwd=tmp_path, env=_env(tmp_path),
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout

def test_plan_anywhere_is_ignored_by_a_subcommand_tool(tmp_path):
    base = _corrections(tmp_path, "list")
    assert base == (0, "corrections: none\n")
    for args in (["--plan", "x", "list"], ["list", "--plan", "x"], ["list", "--plan=.superlite"],
                 ["--plan", "x", "list", "--plan", "y"]):
        assert _corrections(tmp_path, *args) == base, args

def test_backlog_notes_takes_plan_before_the_batch(monkeypatch):
    from superlite.backlog import cli as backlog
    from superlite.backlog import ship as backlog_ship
    got = []
    monkeypatch.setattr(backlog_ship, "main", lambda argv: got.append(list(argv)) or 0)
    for argv in (["notes", "--plan", "x", "B7"], ["notes", "--plan=x", "B7"], ["--plan", "x", "notes", "B7"]):
        got.clear()
        assert backlog.main(argv) == 0, argv
        assert got and got[0][:2] == ["B7", "notes"], (argv, got)

if __name__ == "__main__":
    real = sys.stdout
    data = _walk(sys.argv[1] if len(sys.argv) > 1 else "x")
    real.write(json.dumps(data))
    real.flush()


# ---- test_plan_folder_668
@pytest.fixture
def run_plan_folder_668(tmp_path, monkeypatch):
    proj = tmp_path / "proj"; sd = proj / ".superlite"; sd.mkdir(parents=True)
    plan = make_plan(proj, [{"id": "T1", "title": "a", "owns": "src/a.py"}])
    monkeypatch.chdir(proj)
    return types.SimpleNamespace(proj=proj, sd=sd, plan=plan)

def test_run_plan_order(run_plan_folder_668, tmp_path, monkeypatch):
    sd = run_plan_folder_668.sd
    assert plan_tools.run_plan(sd) is None
    (sd / "plan.md").write_text("x")
    assert plan_tools.run_plan(sd) == sd / "plan.md"
    other = run_plan_folder_668.proj / "pool-plan.md"; other.write_text("p")
    (sd / "pool.json").write_text(json.dumps({"plan": str(other)}))
    assert plan_tools.run_plan(sd) == other
    (sd / "stable.json").write_text(json.dumps({"plan": str(run_plan_folder_668.plan)}))
    assert plan_tools.run_plan(sd) == run_plan_folder_668.plan
    (sd / "stable.json").write_text(json.dumps({"plan": "gone.md"}))  # missing: skipped
    assert plan_tools.run_plan(sd) == other
    rel = run_plan_folder_668.proj / "docs" / "plans" / "p.md"; rel.parent.mkdir(parents=True); rel.write_text("q")
    (sd / "stable.json").write_text(json.dumps({"plan": "docs/plans/p.md"}))
    monkeypatch.chdir(tmp_path)  # cwd lacks it: resolves against sd.parent
    assert plan_tools.run_plan(sd) == rel

def test_resolve_plan_file_folder_missing(run_plan_folder_668):
    assert plan_tools.resolve_plan(str(run_plan_folder_668.plan)) == Path(str(run_plan_folder_668.plan))
    (run_plan_folder_668.sd / "stable.json").write_text(json.dumps({"plan": str(run_plan_folder_668.plan)}))
    assert plan_tools.resolve_plan(str(run_plan_folder_668.sd)) == run_plan_folder_668.plan
    with pytest.raises(plan_tools.PlanError) as e:
        plan_tools.resolve_plan("nope.md")
    assert str(e.value) == "plan not found: nope.md"

def test_plan_load_folder(run_plan_folder_668):
    (run_plan_folder_668.sd / "stable.json").write_text(json.dumps({"plan": str(run_plan_folder_668.plan)}))
    assert plan_tools.Plan.load(str(run_plan_folder_668.sd)).path == run_plan_folder_668.plan

@pytest.mark.parametrize("eq", [False, True])
def test_review_commands_get_file(run_plan_folder_668, monkeypatch, eq):
    (run_plan_folder_668.sd / "stable.json").write_text(json.dumps({"plan": str(run_plan_folder_668.plan)}))
    pt_review = __import__("importlib").import_module("superlite.workflow.pt_review")  # the module plan_tools dispatches to; spec-loading tests rebind the flat name
    seen = []
    monkeypatch.setattr(pt_review, "main", lambda argv: seen.append(argv) or 0)
    args = [f"--plan={run_plan_folder_668.sd}"] if eq else ["--plan", str(run_plan_folder_668.sd)]
    assert plan_tools.main(["packet", *args]) == 0
    assert seen == [["packet", "--plan", str(run_plan_folder_668.plan)]]

def test_cli_folder_without_plan_exits_2(tmp_path, capsys):
    sd = tmp_path / ".superlite"; sd.mkdir()
    assert plan_tools.main(["taskgraph", "--plan", str(sd)]) == 2
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1 and err.startswith("error: --plan ")

def test_orchestrator_plan_file_unchanged(run_plan_folder_668):
    (run_plan_folder_668.sd / "stable.json").write_text(json.dumps({"plan": str(run_plan_folder_668.plan)}))
    other = run_plan_folder_668.proj / "o.md"; other.write_text("o")
    assert orchestrator.plan_file(run_plan_folder_668.sd, str(other)) == other
    assert orchestrator.plan_file(run_plan_folder_668.sd) == run_plan_folder_668.plan

def test_next_tasks_default_plan(run_plan_folder_668, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(run_plan_folder_668.sd))
    assert next_tasks.default_plan() == str(run_plan_folder_668.sd / "plan.md")
    (run_plan_folder_668.sd / "stable.json").write_text(json.dumps({"plan": str(run_plan_folder_668.plan), "stable": ["T1"]}))
    assert next_tasks.default_plan() == str(run_plan_folder_668.plan)
    next_tasks.main([])
    assert "T1" in capsys.readouterr().out

def test_fleet_send_folder_plan(run_plan_folder_668, monkeypatch, capsys):
    (run_plan_folder_668.sd / "stable.json").write_text(json.dumps({"plan": str(run_plan_folder_668.plan)}))
    (run_plan_folder_668.sd / "fleet.json").write_text(json.dumps({"on": True, "label": "sl:x", "workspace_id": "w6", "root_pane": "w6:p1", "accounts": ["claude1"], "next": 2,
        "workers": {"W1": {"name": "sl-proj-w1", "pane_id": "w6:p1", "account": "claude1", "agent": "superlite:implementer", "tier": "sonnet", "state": "ready", "task": None, "started": 1000}}}))
    sent = []
    monkeypatch.setattr(_fleet_wire, "_prompt", lambda name, msg, judge=None: sent.append(msg))
    monkeypatch.setattr(_fleet_wire, "pane_label", lambda *a, **k: None)
    assert fleet_io.main(["send", "W1", "T1", "--plan", str(run_plan_folder_668.sd)]) == 0
    assert "# Task T1" in sent[0]
    empty = run_plan_folder_668.proj / "empty" / ".superlite"; empty.mkdir(parents=True)
    (empty / "fleet.json").write_text((run_plan_folder_668.sd / "fleet.json").read_text())
    assert fleet_io.main(["send", "W1", "T1", "--plan", str(empty)]) == 2
    err = capsys.readouterr().err
    assert "Traceback" not in err and len(err.strip().splitlines()) == 1 and err.startswith("error: --plan ")


# ---- test_plan_heading_refs_285
PLAN_plan_heading_refs_285 = (
    "# Plan\n\n## Design\nUse X = 1.\n\n## Package\n\n### T1 First\n**Owns:** a.py\nFollow\n"
    "## Design\n**Steps:** do it\n**Produces:** a.f() -> int\n\n### T2 Second\n**Owns:** b.py\n"
)

def test_ref_line_keeps_task_fields():
    p = plan_tools.Plan(PLAN_plan_heading_refs_285)
    assert p.refs == {10}
    t1, t2 = p.by_id["T1"], p.by_id["T2"]
    assert t1.fields["owns"] == ["a.py"]
    assert t1.fields["produces"] == ["a.f() -> int"]
    assert "## Design" in t1.text and "**Steps:** do it" in t1.text
    assert t2.fields["owns"] == ["b.py"]

def test_ref_to_later_section():
    text = (
        "# P\n\n### T1 First\n**Owns:** a.py\n## Wire format\n**Steps:** s\n\n### T2 Second\n**Owns:** b.py\n\n"
        "## Wire format\nbytes\n"
    )
    p = plan_tools.Plan(text)
    assert "**Steps:** s" in p.by_id["T1"].text
    assert p.lines.index("## Wire format", 6) not in p.refs
    assert p.refs == {4}

def test_heading_phrase_normalizes():
    assert plan_tools.heading_phrase("2. The `fmt_row` Helper:") == "the fmt_row helper"
    assert plan_tools.heading_phrase("**Design**") == "design"
    assert plan_tools.heading_phrase("1.2 Wire  format") == "wire format"
    assert plan_tools.ref_headings(["## Design", "x", "### T1 A", "**Owns:** a.py", "## Design", "**Steps:** s"], [False] * 6) == {4}
    text = "### 3. Design:\nx\n\n### T1 A\n**Owns:** a.py\n## design\n**Steps:** s\n"
    p = plan_tools.Plan(text)
    assert 5 in p.refs

def test_unrepeated_heading_ends_task():
    p = plan_tools.Plan("### T1 A\n**Owns:** a.py\n### Task 5: c\n**Owns:** c.py\n")
    assert p.refs == set()
    assert p.by_id["T1"].fields["owns"] == ["a.py"]

def test_repeat_without_task_field_ends_task():
    text = (
        "## Parser\nx\n\n### T1 First\n**Owns:** a.py\n\n## Parser\nParser package.\n**Probe entry:** call=x.parse\n\n"
        "### T2 Second\n**Owns:** b.py\n"
    )
    p = plan_tools.Plan(text)
    assert 6 not in p.refs
    t1 = p.by_id["T1"]
    assert "Parser package." not in t1.text
    assert "probe entry" not in t1.fields

def test_fenced_lines_ignored():
    base = "## Design\nx\n\n### T1 A\n**Owns:** a.py\n## Design\n```\n**Steps:** s\n```\n### T2 B\n**Owns:** b.py\n"
    assert plan_tools.Plan(base).refs == set()
    ok = base.replace("```\n### T2", "```\n**Steps:** s\n### T2")
    assert plan_tools.Plan(ok).refs == {5}
    fenced = "## Design\nx\n\n### T1 A\n**Owns:** a.py\n```\n## Design\n**Steps:** s\n```\n"
    assert plan_tools.Plan(fenced).refs == set()

def test_consecutive_refs():
    text = (
        "## Design\nx\n\n## Wire format\ny\n\n### T1 A\n**Owns:** a.py\n## Design\n## Wire format\n**Steps:** s\n"
    )
    p = plan_tools.Plan(text)
    assert {8, 9} <= p.refs
    assert "**Steps:** s" in p.by_id["T1"].text

def test_level_one_and_four_unchanged():
    text = "# Design\n\n#### Design\n\n### T1 A\n**Owns:** a.py\n# Design\n#### Design\n**Steps:** s\n"
    p = plan_tools.Plan(text)
    assert p.refs == set()
    assert "**Steps:** s" not in p.by_id["T1"].text

def test_plain_plan_unchanged():
    p = plan_tools.Plan(PLAN_plan_heading_refs_285.replace("Follow\n## Design\n", ""))
    assert p.refs == set()
    assert [t.id for t in p.tasks] == ["T1", "T2"]
    assert p.by_id["T1"].fields["owns"] == ["a.py"]
    assert p.by_id["T1"].fields["produces"] == ["a.f() -> int"]
    assert p.by_id["T1"].text == "### T1 First\n**Owns:** a.py\n**Steps:** do it\n**Produces:** a.f() -> int\n"
    assert p.by_id["T2"].text == "### T2 Second\n**Owns:** b.py\n"

def test_pt_review_parse_keeps_fields_after_ref(tmp_path):
    from superlite.workflow import pt_review

    f = tmp_path / "p.md"
    f.write_text(PLAN_plan_heading_refs_285, encoding="utf-8")
    t1 = pt_review.parse_plan(f).tasks["T1"]
    assert t1.fields["owns"] == ["a.py"]
    assert t1.fields["produces"] == ["a.f() -> int"]


# ---- test_plan_lead_stop_archive_1418
# fleet stop archives a finished plan lead's run; the plan brief names the end step (#1418).
def stopped(world):
    return json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "stopped"

def test_stop_archives_finished_plan_lead_run(world, lead, capsys):
    assert fleet.stop(world.sd, ["W1"]) == ["W1"]
    runs = list(lead.runs.iterdir())
    assert len(runs) == 1 and (runs[0] / "run.json").is_file() and (runs[0] / "plan.md").is_file()
    assert not (lead.sd / "stable.json").exists() and not (lead.sd / "progress.md").exists()
    assert "W1 lead run archived: orchestrator: run ended;" in capsys.readouterr().err

def test_stop_keeps_open_run_and_says_so(world, lead, capsys):
    lead.report.unlink()
    fleet.stop(world.sd, ["W1"])
    assert not lead.runs.exists() and (lead.sd / "stable.json").is_file()
    assert "kept open: no build report of this run yet; to archive it anyway: sl orchestrator takeover --plan" in capsys.readouterr().err

def test_stop_ignores_backlog_lead(world, lead, capsys):
    lead.record(plan=None)
    fleet.stop(world.sd, ["W1"])
    assert not lead.runs.exists() and (lead.sd / "stable.json").is_file()
    assert "lead run" not in capsys.readouterr().err

def test_stop_ignores_batch_lead_with_plan(world, lead, capsys):
    (lead.sd / "briefs").mkdir(exist_ok=True)
    (lead.sd / "briefs" / "lead.md").write_text("# Lead brief: B441 (lead-run-archive)\n")
    fleet.stop(world.sd, ["W1"])
    assert not lead.runs.exists() and (lead.sd / "stable.json").is_file()
    assert "lead run" not in capsys.readouterr().err

def test_stop_after_lead_ended_prints_nothing(world, lead, capsys):
    for p in list(lead.sd.iterdir()):
        if p.name != "briefs":
            p.unlink()
    for p in (lead.sd / "briefs").iterdir():
        if p.name != "lead.md":
            p.unlink()
    fleet.stop(world.sd, ["W1"])
    assert not lead.runs.exists()
    assert "lead run" not in capsys.readouterr().err

def test_archive_error_never_fails_stop(world, lead, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(orchestrator, "end", boom)
    assert fleet.stop(world.sd, ["W1"]) == ["W1"]
    assert stopped(world)

def test_old_build_report_is_not_finished(world, lead, capsys):
    t = time.time() - 86400
    os.utime(lead.report, (t, t))
    fleet.stop(world.sd, ["W1"])
    assert not lead.runs.exists()
    assert "kept open" in capsys.readouterr().err

def test_plan_brief_names_orchestrator_end_step():
    t = fl.plan_brief(Path("/x/docs/plans/p.md"), Path("/x"), "/x/sl")
    for s in ("`/x/sl orchestrator end --plan .superlite`", "before Status: DONE", ".superlite/runs/",
              "`sl fleet stop` archives", "`/x/sl orchestrator set ai --plan .superlite`"):
        assert s in t
    assert t.index("`/x/sl orchestrator set ai --plan .superlite`", t.index("orchestrator end")) > t.index("orchestrator end")

def test_live_owner_keeps_run_open(world, lead, monkeypatch, capsys):
    monkeypatch.setattr(orchestrator, "alive_owner", lambda sd: ("s1", 4242))
    monkeypatch.setattr(fl, "_sleep", lambda s: None, raising=False)
    assert fleet.stop(world.sd, ["W1"]) == ["W1"]
    assert not lead.runs.exists() and (lead.sd / "stable.json").is_file()
    assert "kept open: its session s1 still runs (pid 4242)" in capsys.readouterr().err

def test_owner_gone_after_wait_archives(world, lead, monkeypatch, capsys):
    owners, waits = [("s1", 4242)], []
    monkeypatch.setattr(orchestrator, "alive_owner", lambda sd: owners.pop() if owners else None)
    monkeypatch.setattr(fl, "_sleep", waits.append, raising=False)
    fleet.stop(world.sd, ["W1"])
    assert waits == [0.25]  # it waited for the owner, then archived
    assert len(list(lead.runs.iterdir())) == 1
    assert "W1 lead run archived:" in capsys.readouterr().err


# ---- test_plan_lint_import_check
# Plan lint import check gaps (#457): acyclic_siblings, custom contracts, no tomllib, tsconfig; Swift declarations no other target can see (#1166).
ROOT_plan_lint_import_check = Path(__file__).resolve().parents[2]

SCRIPTS_plan_lint_import_check = ROOT_plan_lint_import_check / "skills" / "subagent-driven-development" / "scripts"

plan_tools_plan_lint_import_check = importlib.util.module_from_spec(_spec)

sys.modules["plan_tools"] = plan_tools_plan_lint_import_check

_spec.loader.exec_module(plan_tools_plan_lint_import_check)

PLAN_plan_lint_import_check = '''# Plan
**Goal:** test.

### T1 producer · Complexity 3 (O-1) · Est. context 40k
**Owns:** {t1}
**Produces:** {item}
**Consumes:** none

### T2 consumer · Complexity 3 (O-1) · Est. context 40k
**Owns:** {t2}
**Produces:** Model()
**Consumes:** {item} (T1)
'''

PY_ITEM = "load(order: Order) -> Receipt"

ACYCLIC = "[importlinter]\nroot_package = shop\n\n[importlinter:contract:acyc]\nname = Acyclic\ntype = acyclic_siblings\nancestors = shop\n"

CUSTOM = "[importlinter]\nroot_package = shop\ncontract_types =\n    no_print: shop_lint.NoPrint\n\n[importlinter:contract:np]\nname = No print\ntype = no_print\n"

PYPROJECT = '[tool.importlinter]\nroot_package = "shop"\n\n[[tool.importlinter.contracts]]\nname = "Layers"\ntype = "layers"\nlayers = ["shop.a", "shop.b"]\n'

WARN_plan_lint_import_check = ('WARNING: IMPORT: T2 consumes load(order: Order) -> Receipt from T1, but load is declared in shop.a.x, '
        'which shop.b.y may not import (import-linter contract ')

def write_plan_lint_import_check(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")

def plan_in(root: Path, t1: str, t2: str, item: str = PY_ITEM):
    write_plan_lint_import_check(root / "plan.md", PLAN_plan_lint_import_check.format(t1=t1, t2=t2, item=item))
    return plan_tools_plan_lint_import_check.Plan.load(str(root / "plan.md"))

def shop(root: Path, a_x: str = "from shop.b import y\n", b_y: str = "") -> None:
    for f in ("shop/__init__.py", "shop/a/__init__.py", "shop/b/__init__.py"):
        write_plan_lint_import_check(root / f, "")
    write_plan_lint_import_check(root / "shop/a/x.py", a_x)
    write_plan_lint_import_check(root / "shop/b/y.py", b_y)

def test_import_graph_resolves_absolute_relative_and_names(tmp_path):
    shop(tmp_path, a_x="from shop.b import y\nimport shop.c\n", b_y="from ..a import x\nfrom . import helpers\nimport os\n")
    write_plan_lint_import_check(tmp_path / "shop/b/helpers.py", "from .y import thing\n")
    write_plan_lint_import_check(tmp_path / "shop/c.py", "def f():\n    from shop.a.x import load\n")
    write_plan_lint_import_check(tmp_path / "shop/broken.py", "def (:\n")
    g = plan_tools_plan_lint_import_check.py_import_graph(tmp_path, ["shop"])
    assert g["shop.a.x"] == {"shop.b.y", "shop.c"}
    assert g["shop.b.y"] == {"shop.a.x", "shop.b.helpers"}
    assert g["shop.b.helpers"] == {"shop.b.y"}
    assert g["shop.c"] == {"shop.a.x"}
    assert g["shop"] == set() and g["shop.a"] == set()
    assert "shop.broken" not in g

def test_import_graph_src_layout(tmp_path):
    write_plan_lint_import_check(tmp_path / "src/shop/__init__.py", "")
    write_plan_lint_import_check(tmp_path / "src/shop/a.py", "from shop import b\n")
    write_plan_lint_import_check(tmp_path / "src/shop/b.py", "")
    assert plan_tools_plan_lint_import_check.py_import_graph(tmp_path, ["shop"]) == {"shop": set(), "shop.a": {"shop.b"}, "shop.b": set()}

def test_sibling_cycle_values():
    c = {"type": "acyclic_siblings", "name": "A", "ancestors": ["shop"]}
    g = {"shop.a.x": {"shop.b.y"}, "shop.b.y": set()}
    f = plan_tools_plan_lint_import_check.sibling_cycle
    assert f(c, "shop.b.y", "shop.a.x", g) == ["shop.b", "shop.a", "shop.b"]
    assert f(c, "shop.a.x", "shop.b.y", g) is None
    assert f(c, "shop.a.x", "shop.a.z", g) is None
    assert f(c, "shop.b.y", "other.a", g) is None
    assert f(c, "shop.a", "shop.a.x", g) is None
    g3 = {"shop.a.x": {"shop.b.y"}, "shop.b.y": {"shop.c.z"}, "shop.c.z": set()}
    assert f(c, "shop.c.z", "shop.a.x", g3) == ["shop.c", "shop.a", "shop.b", "shop.c"]

def test_sibling_cycle_depth_skip_and_ignore():
    g = {"shop.p.a.x": {"shop.p.b.y"}}
    f = plan_tools_plan_lint_import_check.sibling_cycle
    base = {"type": "acyclic_siblings", "ancestors": ["shop"]}
    cyc = ["shop.p.b", "shop.p.a", "shop.p.b"]
    assert f(base, "shop.p.b.y", "shop.p.a.x", g) == cyc
    assert f({**base, "depth": 0}, "shop.p.b.y", "shop.p.a.x", g) is None
    assert f({**base, "depth": 1}, "shop.p.b.y", "shop.p.a.x", g) == cyc
    assert f({**base, "depth": "x"}, "shop.p.b.y", "shop.p.a.x", g) == cyc
    assert f({**base, "skip_descendants": ["shop.p"]}, "shop.p.b.y", "shop.p.a.x", g) is None
    assert f({**base, "skip_descendants": ["shop.*"]}, "shop.p.b.y", "shop.p.a.x", g) is None
    assert f({**base, "ancestors": ["shop.*"]}, "shop.p.b.y", "shop.p.a.x", g) == cyc
    assert f({**base, "ancestors": ["other"]}, "shop.p.b.y", "shop.p.a.x", g) is None
    assert f({**base, "ignore_imports": ["shop.p.a.x -> shop.p.b.y"]}, "shop.p.b.y", "shop.p.a.x", g) is None
    assert f({**base, "ignore_imports": ["shop.p.a.* -> shop.p.b.*"]}, "shop.p.b.y", "shop.p.a.x", g) is None

def test_contract_blocks_acyclic_needs_graph():
    c = {"type": "acyclic_siblings", "ancestors": ["shop"]}
    g = {"shop.a.x": {"shop.b.y"}}
    assert plan_tools_plan_lint_import_check.contract_blocks(c, "shop.b.y", "shop.a.x", g) is True
    assert plan_tools_plan_lint_import_check.contract_blocks(c, "shop.b.y", "shop.a.x") is False
    assert plan_tools_plan_lint_import_check.contract_blocks({**c, "ignore_imports": ["shop.b.y -> shop.a.x"]}, "shop.b.y", "shop.a.x", g) is False

def test_config_reads_acyclic_options(tmp_path):
    write_plan_lint_import_check(tmp_path / ".importlinter", ACYCLIC + "depth = 3\nskip_descendants =\n    shop.p\n")
    c = plan_tools_plan_lint_import_check.importlinter_config(tmp_path)["contracts"][0]
    assert c["type"] == "acyclic_siblings" and c["ancestors"] == ["shop"]
    assert c["depth"] == 3 and c["skip_descendants"] == ["shop.p"]
    write_plan_lint_import_check(tmp_path / ".importlinter", ACYCLIC + "depth = deep\n")
    assert plan_tools_plan_lint_import_check.importlinter_config(tmp_path)["contracts"][0]["depth"] == 10
    write_plan_lint_import_check(tmp_path / ".importlinter", ACYCLIC)
    assert "depth" not in plan_tools_plan_lint_import_check.importlinter_config(tmp_path)["contracts"][0]

def test_acyclic_seam_warns(tmp_path):
    write_plan_lint_import_check(tmp_path / ".importlinter", ACYCLIC)
    shop(tmp_path)
    out = plan_tools_plan_lint_import_check.import_issues(plan_in(tmp_path, "shop/a/x.py", "shop/b/y.py"), tmp_path)
    assert out == [WARN_plan_lint_import_check + '"Acyclic" in .importlinter; cycle shop.b -> shop.a -> shop.b)']

def test_acyclic_no_cycle_silent(tmp_path):
    write_plan_lint_import_check(tmp_path / ".importlinter", ACYCLIC)
    shop(tmp_path, a_x="")
    assert plan_tools_plan_lint_import_check.import_issues(plan_in(tmp_path, "shop/a/x.py", "shop/b/y.py"), tmp_path) == []

def test_custom_contract_note(tmp_path):
    write_plan_lint_import_check(tmp_path / ".importlinter", CUSTOM)
    out = plan_tools_plan_lint_import_check.import_issues(plan_in(tmp_path, "shop/a/x.py", "shop/b/y.py"), tmp_path)
    assert out == ['NOTE: IMPORT: import-linter contract "No print" in .importlinter has type no_print, which plan lint does not check']

def test_custom_contract_note_before_warnings(tmp_path):
    write_plan_lint_import_check(tmp_path / ".importlinter", CUSTOM + "\n[importlinter:contract:lay]\nname = Layers\ntype = layers\nlayers =\n    shop.a\n    shop.b\n")
    out = plan_tools_plan_lint_import_check.import_issues(plan_in(tmp_path, "shop/a/x.py", "shop/b/y.py"), tmp_path)
    assert out == ['NOTE: IMPORT: import-linter contract "No print" in .importlinter has type no_print, which plan lint does not check',
                   WARN_plan_lint_import_check + '"Layers" in .importlinter)']

def test_custom_contract_note_needs_python_consumer(tmp_path):
    write_plan_lint_import_check(tmp_path / ".importlinter", CUSTOM)
    assert plan_tools_plan_lint_import_check.import_issues(plan_in(tmp_path, "web/a.ts", "web/b.ts"), tmp_path) == []

def test_no_tomllib_note(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "tomllib", None)
    write_plan_lint_import_check(tmp_path / "pyproject.toml", PYPROJECT)
    v = f"{sys.version_info[0]}.{sys.version_info[1]}"
    assert plan_tools_plan_lint_import_check.importlinter_config(tmp_path) == {"file": "pyproject.toml", "roots": [], "contracts": [],
                                                       "skipped": f"Python {v} has no tomllib"}
    out = plan_tools_plan_lint_import_check.import_issues(plan_in(tmp_path, "shop/a/x.py", "shop/b/y.py"), tmp_path)
    assert out == [f"NOTE: IMPORT: pyproject.toml [tool.importlinter] not read (Python {v} has no tomllib); "
                   "the import-linter seam check is skipped (Python 3.11+ reads it)"]

def test_no_tomllib_quiet_cases(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "tomllib", None)
    write_plan_lint_import_check(tmp_path / "pyproject.toml", "[project]\nname = 'x'\n")
    assert plan_tools_plan_lint_import_check.importlinter_config(tmp_path) is None
    write_plan_lint_import_check(tmp_path / "pyproject.toml", PYPROJECT)
    assert plan_tools_plan_lint_import_check.import_issues(plan_in(tmp_path, "web/a.ts", "web/b.ts"), tmp_path) == []
    write_plan_lint_import_check(tmp_path / ".importlinter", "[importlinter]\nroot_package = shop\n")
    assert plan_tools_plan_lint_import_check.importlinter_config(tmp_path) == {"file": ".importlinter", "roots": ["shop"], "contracts": []}

def test_layers_text_unchanged_with_tomllib(tmp_path):
    write_plan_lint_import_check(tmp_path / "pyproject.toml", PYPROJECT)
    out = plan_tools_plan_lint_import_check.import_issues(plan_in(tmp_path, "shop/a/x.py", "shop/b/y.py"), tmp_path)
    assert out == [WARN_plan_lint_import_check + '"Layers" in pyproject.toml)']

TS_ITEM = "loadOrder(id: string) -> Order"

def pkg(root: Path, rel: str, name: str, **extra) -> None:
    data = {"name": name}
    data.update(extra)
    write_plan_lint_import_check(root / rel / "package.json", json.dumps(data))

def ts_two(root: Path) -> None:
    pkg(root, "packages/core", "@shop/core")
    pkg(root, "packages/web", "@shop/web", dependencies={"react": "18"})

def ts_plan_plan_lint_import_check(root: Path):
    return plan_in(root, "packages/core/src/order.ts", "packages/web/src/page.tsx", TS_ITEM)

def allows(root: Path):
    return plan_tools_plan_lint_import_check.tsconfig_allows(root, plan_tools_plan_lint_import_check.ts_packages(root))

def test_jsonc_loads_values():
    f = plan_tools_plan_lint_import_check.jsonc_loads
    assert f('{"a": 1, // note\n "b": [2, 3,],\n /* block\n */ "c": {"d": "x",},}') == {"a": 1, "b": [2, 3], "c": {"d": "x"}}
    assert f('{"u": "http://x/*y*/", "v": "a // b", "w": "q\\"//"}') == {"u": "http://x/*y*/", "v": "a // b", "w": 'q"//'}
    assert f('[1, /* c */ ]') == [1]
    with pytest.raises(ValueError):
        f('{"a": }')

def test_tsconfig_references_allow(tmp_path):
    ts_two(tmp_path)
    write_plan_lint_import_check(tmp_path / "packages/web/tsconfig.json", '{\n  // project refs\n  "references": [{"path": "../core"},],\n}')
    assert allows(tmp_path) == {"@shop/web": {"names": ["@shop/core"], "config": "packages/web/tsconfig.json"}}
    assert plan_tools_plan_lint_import_check.ts_import_issues(ts_plan_plan_lint_import_check(tmp_path), tmp_path) == []

def test_tsconfig_reference_to_file(tmp_path):
    ts_two(tmp_path)
    write_plan_lint_import_check(tmp_path / "packages/web/tsconfig.json", '{"references": [{"path": "../core/tsconfig.build.json"}]}')
    assert allows(tmp_path)["@shop/web"]["names"] == ["@shop/core"]

def test_tsconfig_paths_through_extends(tmp_path):
    ts_two(tmp_path)
    write_plan_lint_import_check(tmp_path / "tsconfig.base.json", '{"compilerOptions": {"baseUrl": ".", "paths": '
          '{"@shop/core/*": ["packages/core/src/*"], "@x": ["vendor/x"]}}}')
    write_plan_lint_import_check(tmp_path / "packages/web/tsconfig.json", '{"extends": "../../tsconfig.base.json", "compilerOptions": {"strict": true}}')
    assert allows(tmp_path) == {"@shop/web": {"names": ["@shop/core"], "config": "packages/web/tsconfig.json"}}
    assert plan_tools_plan_lint_import_check.ts_import_issues(ts_plan_plan_lint_import_check(tmp_path), tmp_path) == []

def test_tsconfig_paths_without_baseurl_and_nearest_config(tmp_path):
    ts_two(tmp_path)
    write_plan_lint_import_check(tmp_path / "tsconfig.json", '{"compilerOptions": {"paths": {"@core": ["./packages/core/src/index.ts"]}}}')
    assert allows(tmp_path) == {"@shop/web": {"names": ["@shop/core"], "config": "tsconfig.json"}}

def test_tsconfig_override_and_ancestor_references(tmp_path):
    ts_two(tmp_path)
    pkg(tmp_path, "packages/util", "@shop/util")
    write_plan_lint_import_check(tmp_path / "tsconfig.json", '{"files": [], "references": [{"path": "packages/core"}, {"path": "packages/web"}]}')
    assert allows(tmp_path) == {}
    write_plan_lint_import_check(tmp_path / "base.json", '{"compilerOptions": {"paths": {"@core": ["packages/core/src"]}}}')
    write_plan_lint_import_check(tmp_path / "packages/web/tsconfig.json", '{"extends": ["../../base"], "compilerOptions": '
          '{"baseUrl": "..", "paths": {"@util": ["util/src"]}}}')
    assert allows(tmp_path) == {"@shop/web": {"names": ["@shop/util"], "config": "packages/web/tsconfig.json"}}

def test_tsconfig_bad_inputs_quiet(tmp_path):
    ts_two(tmp_path)
    write_plan_lint_import_check(tmp_path / "packages/web/tsconfig.json", '{"extends": ["@tsconfig/node20/tsconfig.json", "./a.json"]}')
    write_plan_lint_import_check(tmp_path / "packages/web/a.json", '{"extends": "./tsconfig.json"}')
    write_plan_lint_import_check(tmp_path / "packages/core/tsconfig.json", "{not json")
    assert allows(tmp_path) == {}

def test_tsconfig_names_in_warning(tmp_path):
    ts_two(tmp_path)
    pkg(tmp_path, "packages/util", "@shop/util")
    write_plan_lint_import_check(tmp_path / "packages/web/tsconfig.json", '{"references": [{"path": "../util"}]}')
    assert plan_tools_plan_lint_import_check.ts_import_issues(ts_plan_plan_lint_import_check(tmp_path), tmp_path) == [
        "WARNING: IMPORT: T2 consumes loadOrder(id: string) -> Order from T1, but loadOrder is declared in @shop/core, "
        "which package @shop/web may not import (packages/web/package.json) dependencies: react; "
        "tsconfig (packages/web/tsconfig.json) allows: @shop/util"]

def test_tsconfig_absent_text_unchanged(tmp_path):
    ts_two(tmp_path)
    assert plan_tools_plan_lint_import_check.ts_import_issues(ts_plan_plan_lint_import_check(tmp_path), tmp_path) == [
        "WARNING: IMPORT: T2 consumes loadOrder(id: string) -> Order from T1, but loadOrder is declared in @shop/core, "
        "which package @shop/web may not import (packages/web/package.json) dependencies: react"]

def test_tsconfig_bom_is_read(tmp_path):
    ts_two(tmp_path)
    (tmp_path / "packages/web").mkdir(parents=True, exist_ok=True)
    (tmp_path / "packages/web/tsconfig.json").write_bytes(b'\xef\xbb\xbf{"references": [{"path": "../core"}]}')
    assert allows(tmp_path)["@shop/web"]["names"] == ["@shop/core"]

SWIFT_MANIFEST = '''// swift-tools-version: 5.9
import PackageDescription
let package = Package(
    name: "Kit",
    targets: [
        .target(name: "Core"),
        .target(name: "Lake"),
        .target(name: "Features", dependencies: ["Core"]),
        .testTarget(name: "CoreTests", dependencies: ["Core"]),
    ]
)
'''

CLOCK_ITEM = "start(clock: any Clock<Duration>) -> Ticker"

def swift_kit(root: Path, decls: dict[str, str]):
    write_plan_lint_import_check(root / "Packages/Kit/Package.swift", SWIFT_MANIFEST)
    write_plan_lint_import_check(root / "Packages/Kit/Sources/Core/Ticker.swift", "public struct Ticker {}\n")
    write_plan_lint_import_check(root / "Packages/Kit/Sources/Features/Runner.swift", "")
    for rel, text in decls.items():
        write_plan_lint_import_check(root / "Packages/Kit" / rel, text)
    return plan_in(root, "Packages/Kit/Sources/Core/Ticker.swift", "Packages/Kit/Sources/Features/Runner.swift", CLOCK_ITEM)

def test_swift_private_test_double_never_resolves_a_stdlib_name(tmp_path):
    plan = swift_kit(tmp_path, {"Tests/CoreTests/TurnTimelineTests.swift":
                                "import Testing\n\nprivate final class Clock: @unchecked Sendable {\n    var now = 0\n}\n"})
    assert plan_tools_plan_lint_import_check.swift_import_issues(plan, tmp_path) == []

def test_swift_test_target_type_never_resolves(tmp_path):
    plan = swift_kit(tmp_path, {"Tests/CoreTests/Fakes.swift": "final class Clock {}\nstruct Duration {}\n"})
    assert plan_tools_plan_lint_import_check.swift_import_issues(plan, tmp_path) == []

def test_swift_file_private_source_type_never_resolves(tmp_path):
    plan = swift_kit(tmp_path, {"Sources/Lake/Hidden.swift": "fileprivate struct Duration {}\n    private enum Clock {}\n"})
    assert plan_tools_plan_lint_import_check.swift_import_issues(plan, tmp_path) == []

def test_swift_visible_source_type_still_warns(tmp_path):
    plan = swift_kit(tmp_path, {"Sources/Lake/Duration.swift": "public struct Duration {}\n"})
    assert plan_tools_plan_lint_import_check.swift_import_issues(plan, tmp_path) == [
        f"WARNING: IMPORT: T2 consumes {CLOCK_ITEM} from T1, but Duration is declared in Lake, "
        "which target Features may not import (Packages/Kit/Package.swift) dependencies: Core"]

def test_swift_declared_in_needs_the_exact_name(tmp_path):
    plan = swift_kit(tmp_path, {"Sources/Lake/Clocks.swift": "public struct ClockTests {}\nstruct ClockedNow {}\nenum Clock_ {}\n"})
    assert plan_tools_plan_lint_import_check.swift_import_issues(plan, tmp_path) == []

def test_swift_targets_marks_only_test_targets(tmp_path):
    write_plan_lint_import_check(tmp_path / "Packages/Kit/Package.swift", SWIFT_MANIFEST)
    t = plan_tools_plan_lint_import_check.swift_targets(tmp_path)
    assert t["CoreTests"]["test"] is True
    assert [n for n, v in t.items() if v.get("test")] == ["CoreTests"]
    assert set(t["Features"]) == {"dir", "deps", "manifest"}


# ---- test_plan_lint_import_origin_1317
# Plan lint import origin: a dotted signature type is one type (#1317); the TypeScript IMPORT check warns only on a clear, unreachable origin (#1318).
ROOT_plan_lint_import_origin_1317 = Path(__file__).resolve().parents[2]

SCRIPTS_plan_lint_import_origin_1317 = ROOT_plan_lint_import_origin_1317 / "skills" / "subagent-driven-development" / "scripts"

plan_tools_plan_lint_import_origin_1317 = importlib.util.module_from_spec(_spec)

sys.modules["plan_tools"] = plan_tools_plan_lint_import_origin_1317

_spec.loader.exec_module(plan_tools_plan_lint_import_origin_1317)

PLAN_plan_lint_import_origin_1317 = '''# Plan
**Goal:** test.

### T1 producer · Complexity 3 (O-1) · Est. context 40k
**Owns:** {t1}
**Produces:** {item}
**Consumes:** none

### T2 consumer · Complexity 3 (O-1) · Est. context 40k
**Owns:** {t2}
**Produces:** Model()
**Consumes:** {item} (T1)
'''

SWIFT_MANIFEST_plan_lint_import_origin_1317 = '''// swift-tools-version: 5.9
import PackageDescription
let package = Package(
    name: "Kit",
    targets: [
        .target(name: "Core"),
        .target(name: "Lake"),
        .target(name: "Features", dependencies: ["Core"]),
    ]
)
'''

TS_ITEM_plan_lint_import_origin_1317 = "run(ctx: Context) -> string"

CORE_DECL = "export type Context = { id: string }\n"

TS_WARN = (f"WARNING: IMPORT: T2 consumes {TS_ITEM_plan_lint_import_origin_1317} from T1, but Context is declared in @shop/core, "
           "which package @shop/web may not import (packages/web/package.json) dependencies: @shop/api")

def write_plan_lint_import_origin_1317(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")

def plan_in_plan_lint_import_origin_1317(root: Path, t1: str, t2: str, item: str):
    write_plan_lint_import_origin_1317(root / "plan.md", PLAN_plan_lint_import_origin_1317.format(t1=t1, t2=t2, item=item))
    return plan_tools_plan_lint_import_origin_1317.Plan.load(str(root / "plan.md"))

def pkg_plan_lint_import_origin_1317(root: Path, rel: str, name: str, **extra) -> None:
    write_plan_lint_import_origin_1317(root / rel / "package.json", json.dumps({"name": name, **extra}))

def swift_kit_plan_lint_import_origin_1317(root: Path, item: str):
    write_plan_lint_import_origin_1317(root / "Packages/Kit/Package.swift", SWIFT_MANIFEST_plan_lint_import_origin_1317)
    write_plan_lint_import_origin_1317(root / "Packages/Kit/Sources/Core/Ticker.swift", "public struct Ticker {}\n")
    write_plan_lint_import_origin_1317(root / "Packages/Kit/Sources/Features/Runner.swift", "")
    write_plan_lint_import_origin_1317(root / "Packages/Kit/Sources/Lake/Context.swift", "public struct Context {}\n")
    return plan_in_plan_lint_import_origin_1317(root, "Packages/Kit/Sources/Core/Ticker.swift", "Packages/Kit/Sources/Features/Runner.swift", item)

def ts_three(root: Path, api: str = "", web: str = ""):
    """@shop/web depends on @shop/api only; @shop/core declares Context."""
    pkg_plan_lint_import_origin_1317(root, "packages/core", "@shop/core")
    pkg_plan_lint_import_origin_1317(root, "packages/api", "@shop/api")
    pkg_plan_lint_import_origin_1317(root, "packages/web", "@shop/web", dependencies={"@shop/api": "*"})
    write_plan_lint_import_origin_1317(root / "packages/core/src/context.ts", CORE_DECL)
    write_plan_lint_import_origin_1317(root / "packages/api/src/index.ts", api)
    write_plan_lint_import_origin_1317(root / "packages/web/src/page.tsx", web)
    return plan_in_plan_lint_import_origin_1317(root, "packages/api/src/run.ts", "packages/web/src/page.tsx", TS_ITEM_plan_lint_import_origin_1317)

def test_signature_types_dotted():
    f = plan_tools_plan_lint_import_origin_1317.signature_types
    assert f({"args": "font: Font.Context", "ret": "Outer.Inner.Leaf"}) == ["Font", "Outer"]
    assert f({"args": "p: os.PathLike, u: models.User.Kind", "ret": "list[Font.Context]"}) == ["PathLike", "User", "Font"]
    assert f({"args": "x: Dict[str, Card]", "ret": "React.FC<Props>"}) == ["Dict", "Card", "React", "Props"]
    assert f(plan_tools_plan_lint_import_origin_1317.parse_signature("run(x: int) -> str")) == []

def test_swift_dotted_type_no_import_warning(tmp_path):
    plan = swift_kit_plan_lint_import_origin_1317(tmp_path, "render(font: Font.Context) -> Ticker")
    assert plan_tools_plan_lint_import_origin_1317.swift_import_issues(plan, tmp_path) == []

def test_swift_bare_type_still_warns(tmp_path):
    warns = plan_tools_plan_lint_import_origin_1317.swift_import_issues(swift_kit_plan_lint_import_origin_1317(tmp_path, "render(ctx: Context) -> Ticker"), tmp_path)
    assert len(warns) == 1 and "Context is declared in Lake" in warns[0]

def test_types_dotted_name_not_flagged(tmp_path):
    write_plan_lint_import_origin_1317(tmp_path / "plan.md", '''# Plan
**Goal:** test.

### T1 declares · Complexity 3 (O-1) · Est. context 40k
**Owns:** a.py
**Produces:** Context()
**Consumes:** none

### T2 unrelated · Complexity 3 (O-1) · Est. context 40k
**Owns:** b.py
**Produces:** f(c: Font.Context) -> int
**Consumes:** none
''')
    plan = plan_tools_plan_lint_import_origin_1317.Plan.load(str(tmp_path / "plan.md"))
    issues = plan_tools_plan_lint_import_origin_1317.types_issues(plan, {"T1": [], "T2": []}, None)
    assert [str(i) for i in issues if "Context" in str(i)] == []

def test_ts_reexport_through_dependency_no_warning(tmp_path):
    plan = ts_three(tmp_path, api="export type { Context } from 'hono'\n")
    assert plan_tools_plan_lint_import_origin_1317.ts_import_issues(plan, tmp_path) == []

def test_ts_unreachable_unique_origin_still_warns(tmp_path):
    assert plan_tools_plan_lint_import_origin_1317.ts_import_issues(ts_three(tmp_path), tmp_path) == [TS_WARN]

@pytest.mark.parametrize("line, expected", [
    ("import type { Context } from 'hono'\n", []),
    ("import type { Context } from './ctx'\n", []),
    ("import type { Context } from '@shop/api'\n", []),
    ("import D, {\n  A as Context,\n} from \"../ctx\"\n", []),
    ("import { Context } from '@shop/core'\n", [TS_WARN]),
    ("import { Context as Other } from 'hono'\n", [TS_WARN]),
    ("// import { Context } from 'hono'\n", [TS_WARN]),
])
def test_ts_consumer_import_resolves_origin(tmp_path, line, expected):
    assert plan_tools_plan_lint_import_origin_1317.ts_import_issues(ts_three(tmp_path, web=line), tmp_path) == expected

def test_ts_ambiguous_origin_no_warning(tmp_path):
    plan = ts_three(tmp_path)
    for name in ("core", "util"):
        pkg_plan_lint_import_origin_1317(tmp_path, f"packages/{name}", f"@shop/{name}")
        write_plan_lint_import_origin_1317(tmp_path / f"packages/{name}/src/context.ts", "export interface Context {}\n")
    assert plan_tools_plan_lint_import_origin_1317.ts_import_issues(plan, tmp_path) == []

@pytest.mark.parametrize("api, expected", [
    ("export * from '@shop/core'\n", []),
    ("export { Ctx as Context } from 'hono'\n", []),
    ("export * from './local'\n", [TS_WARN]),
    ("export { Context as Other } from 'hono'\n", [TS_WARN]),
])
def test_ts_star_reexport_of_declaring_package(tmp_path, api, expected):
    assert plan_tools_plan_lint_import_origin_1317.ts_import_issues(ts_three(tmp_path, api=api), tmp_path) == expected


# ---- test_plan_lint_imports_python_404
# Tests for the import-linter seam check of plan_tools (#404).
ROOT_plan_lint_imports_python_404 = Path(__file__).resolve().parents[2]

SCRIPTS_plan_lint_imports_python_404 = ROOT_plan_lint_imports_python_404 / "skills" / "subagent-driven-development" / "scripts"

plan_tools_plan_lint_imports_python_404 = importlib.util.module_from_spec(_spec)

sys.modules["plan_tools"] = plan_tools_plan_lint_imports_python_404

_spec.loader.exec_module(plan_tools_plan_lint_imports_python_404)

PYPROJECT_plan_lint_imports_python_404 = '''[tool.importlinter]
root_package = "shop"

[[tool.importlinter.contracts]]
name = "Layers"
type = "layers"
layers = ["shop.web", "shop.core"]
'''

PLAN_plan_lint_imports_python_404 = '''# Plan
**Goal:** test.

```mermaid
%% taskgraph
flowchart LR
  T1 --> T2
```

### T1 views · Complexity 3 (O-1) · Est. context 40k
**Owns:** {t1}
**Produces:** load(order: Order) -> Receipt
**Consumes:** none

### T2 models · Complexity 3 (O-1) · Est. context 40k
**Owns:** {t2}
**Produces:** Model()
**Consumes:** load(order: Order) -> Receipt (T1)
'''

def write_plan_lint_imports_python_404(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")

def plan_in_plan_lint_imports_python_404(root: Path, t1: str = "shop/web/views.py", t2: str = "shop/core/models.py"):
    write_plan_lint_imports_python_404(root / "plan.md", PLAN_plan_lint_imports_python_404.format(t1=t1, t2=t2))
    return plan_tools_plan_lint_imports_python_404.Plan.load(str(root / "plan.md"))

def lay(layers, containers=(), **kw):
    return {"type": "layers", "layers": list(layers), "containers": list(containers), "name": "L", **kw}

def test_layers_lower_may_not_import_higher():
    c = lay(["shop.web", "shop.core"])
    b = plan_tools_plan_lint_imports_python_404.contract_blocks
    assert b(c, "shop.core.models", "shop.web.views") is True
    assert b(c, "shop.web.views", "shop.core.models") is False
    assert b(c, "shop.core.a", "shop.core.b") is False

def test_layers_siblings_and_containers():
    c = lay(["web", "api | cli", "core"], ["shop"])
    b = plan_tools_plan_lint_imports_python_404.contract_blocks
    assert b(c, "shop.api.x", "shop.cli.y") is True
    c2 = lay(["web", "api : cli", "core"], ["shop"])
    assert b(c2, "shop.api.x", "shop.cli.y") is False
    c3 = lay(["(web)", "core"], ["shop"])
    assert b(c3, "shop.core.x", "shop.web.y") is True
    assert b(c, "other.api.x", "other.cli.y") is False
    assert b(c, "shop.api.x", "other.web.y") is False

def test_independence_forbidden_protected():
    b = plan_tools_plan_lint_imports_python_404.contract_blocks
    ind = {"type": "independence", "modules": ["shop.a", "shop.b"]}
    assert b(ind, "shop.a.x", "shop.b.y") is True
    assert b(ind, "shop.a.x", "shop.a.z") is False
    fb = {"type": "forbidden", "source_modules": ["shop.core"], "forbidden_modules": ["shop.web"]}
    assert b(fb, "shop.core.m", "shop.web.v") is True
    assert b(fb, "shop.web.m", "shop.core.v") is False
    pr = {"type": "protected", "protected_modules": ["shop.db"], "allowed_importers": ["shop.repo"]}
    assert b(pr, "shop.web.v", "shop.db.s") is True
    assert b(pr, "shop.repo.r", "shop.db.s") is False
    assert b(pr, "shop.db.a", "shop.db.b") is False
    assert b({"type": "acyclic_siblings"}, "shop.a.x", "shop.b.y") is False

def test_wildcards_and_ignore():
    b = plan_tools_plan_lint_imports_python_404.contract_blocks
    ind = {"type": "independence", "modules": ["shop.*"]}
    assert b(ind, "shop.a.x", "shop.b.y") is True
    assert plan_tools_plan_lint_imports_python_404.module_within("shop.*.models", "shop.a.models.user") == "shop.a.models"
    assert plan_tools_plan_lint_imports_python_404.module_within("shop.*", "shop.a.b") == "shop.a"
    assert plan_tools_plan_lint_imports_python_404.module_within("shop.**", "shop.a.b") == "shop.a"
    assert plan_tools_plan_lint_imports_python_404.module_within("shop.*.x", "shop.a.b.x") is None
    assert plan_tools_plan_lint_imports_python_404.module_within("shop.**.x", "shop.a.b.x") == "shop.a.b.x"
    assert plan_tools_plan_lint_imports_python_404.module_within("shop.core", "shop.core.x", as_packages=False) is None
    assert plan_tools_plan_lint_imports_python_404.module_within("shop.core", "shop.core", as_packages=False) == "shop.core"
    c = lay(["shop.web", "shop.core"], ignore_imports=["shop.core.models -> shop.web.views"])
    assert b(c, "shop.core.models", "shop.web.views") is False
    assert b(c, "shop.core.other", "shop.web.views") is True

def test_config_ini_and_toml(tmp_path):
    write_plan_lint_imports_python_404(tmp_path / "setup.cfg", '''[metadata]
name = x

[importlinter]
root_packages =
    shop
    billing

[importlinter:contract:one]
name = One
type = layers
layers =
    # top
    shop.web

    shop.core
containers = shop
as_packages = no
''')
    cfg = plan_tools_plan_lint_imports_python_404.importlinter_config(tmp_path)
    assert cfg["file"] == "setup.cfg" and cfg["roots"] == ["shop", "billing"]
    assert cfg["contracts"] == [{"name": "One", "type": "layers", "layers": ["shop.web", "shop.core"],
                                 "containers": ["shop"], "ignore_imports": [], "as_packages": False}]
    (tmp_path / "setup.cfg").unlink()
    write_plan_lint_imports_python_404(tmp_path / ".importlinter", "[importlinter]\nroot_package = shop\n[importlinter:contract:a]\ntype = forbidden\n"
          "source_modules = shop.a\nforbidden_modules = shop.b\n")
    cfg = plan_tools_plan_lint_imports_python_404.importlinter_config(tmp_path)
    assert cfg["file"] == ".importlinter" and cfg["contracts"][0]["name"] == "a"
    assert cfg["contracts"][0]["source_modules"] == ["shop.a"]
    (tmp_path / ".importlinter").unlink()
    write_plan_lint_imports_python_404(tmp_path / "setup.cfg", "[metadata]\nname = x\n")
    write_plan_lint_imports_python_404(tmp_path / "pyproject.toml", PYPROJECT_plan_lint_imports_python_404)
    cfg = plan_tools_plan_lint_imports_python_404.importlinter_config(tmp_path)
    assert cfg == {"file": "pyproject.toml", "roots": ["shop"], "contracts": [
        {"name": "Layers", "type": "layers", "layers": ["shop.web", "shop.core"], "containers": [],
         "ignore_imports": [], "as_packages": True}]}
    write_plan_lint_imports_python_404(tmp_path / "pyproject.toml", "[tool.importlinter\nbroken")
    assert plan_tools_plan_lint_imports_python_404.importlinter_config(tmp_path) is None

def test_py_module_values():
    f = plan_tools_plan_lint_imports_python_404.py_module
    assert f("src/shop/core/models.py", ["shop"]) == "shop.core.models"
    assert f("shop/__init__.py", ["shop"]) == "shop"
    assert f("tools/x.py", ["shop"]) is None
    assert f("src/shop/a/__init__.py", ["shop"]) == "shop.a"

def test_python_seam_warns(tmp_path):
    write_plan_lint_imports_python_404(tmp_path / "pyproject.toml", PYPROJECT_plan_lint_imports_python_404)
    out = plan_tools_plan_lint_imports_python_404.import_issues(plan_in_plan_lint_imports_python_404(tmp_path), tmp_path)
    assert out == ["WARNING: IMPORT: T2 consumes load(order: Order) -> Receipt from T1, but load is declared in "
                   "shop.web.views, which shop.core.models may not import (import-linter contract \"Layers\" in pyproject.toml)"]

def test_allowed_direction_silent(tmp_path):
    write_plan_lint_imports_python_404(tmp_path / "pyproject.toml", PYPROJECT_plan_lint_imports_python_404)
    plan = plan_in_plan_lint_imports_python_404(tmp_path, "shop/core/models.py", "shop/web/views.py")
    assert plan_tools_plan_lint_imports_python_404.import_issues(plan, tmp_path) == []

def test_no_config_silent(tmp_path):
    assert plan_tools_plan_lint_imports_python_404.import_issues(plan_in_plan_lint_imports_python_404(tmp_path), tmp_path) == []

def test_swift_388_unchanged(tmp_path):
    root = make(tmp_path)  # the #388 project, built by test_plan_lint_imports_388's make above
    write_plan_lint_imports_python_404(root / "pyproject.toml", "[tool.importlinter\nbroken")
    plan = plan_tools_plan_lint_imports_python_404.Plan.load(str(root / "plan.md"))
    got = plan_tools_plan_lint_imports_python_404.import_issues(plan, root)
    assert got == ["WARNING: IMPORT: T2 consumes FailedCardPreview(_ error: LakeError) from T1, but LakeError is declared in Lake, "
                   "which target AreaHealth may not import (Packages/Kit/Package.swift) dependencies: Core, Metrics, Dashboard, Charts"]

def test_py_declarations_scanned_once(tmp_path, monkeypatch):
    write_plan_lint_imports_python_404(tmp_path / "pyproject.toml", PYPROJECT_plan_lint_imports_python_404)
    write_plan_lint_imports_python_404(tmp_path / "shop/core/models.py", "class Order: ...\nclass Receipt: ...\n")
    text = PLAN_plan_lint_imports_python_404.replace("**Produces:** load(order: Order) -> Receipt", "**Produces:** load(order: Order) -> Receipt, save(order: Order) -> Receipt")
    text = text.replace("**Consumes:** load(order: Order) -> Receipt (T1)", "**Consumes:** load(order: Order) -> Receipt (T1), save(order: Order) -> Receipt (T1)")
    write_plan_lint_imports_python_404(tmp_path / "plan.md", text.format(t1="shop/web/views.py", t2="shop/core/other.py"))
    plan = plan_tools_plan_lint_imports_python_404.Plan.load(str(tmp_path / "plan.md"))
    reads = []
    orig = Path.read_text

    def spy(self, *a, **k):
        if self.name == "models.py":
            reads.append(self)
        return orig(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", spy)
    plan_tools_plan_lint_imports_python_404.py_import_issues(plan, tmp_path)
    assert len(reads) <= 1


# ---- test_plan_lint_imports_ts_404
# Tests for the TypeScript workspace seam check of plan_tools (#404).
ROOT_plan_lint_imports_ts_404 = Path(__file__).resolve().parents[2]

SCRIPTS_plan_lint_imports_ts_404 = ROOT_plan_lint_imports_ts_404 / "skills" / "subagent-driven-development" / "scripts"

plan_tools_plan_lint_imports_ts_404 = importlib.util.module_from_spec(_spec)

sys.modules["plan_tools"] = plan_tools_plan_lint_imports_ts_404

_spec.loader.exec_module(plan_tools_plan_lint_imports_ts_404)

PLAN_plan_lint_imports_ts_404 = '''# Plan
**Goal:** test.

```mermaid
%% taskgraph
flowchart LR
  T1 --> T2
```

### T1 loader · Complexity 3 (O-1) · Est. context 40k
**Owns:** {t1}
**Produces:** loadOrder(id: string) -> Order
**Consumes:** none

### T2 page · Complexity 3 (O-1) · Est. context 40k
**Owns:** {t2}
**Produces:** Page()
**Consumes:** loadOrder(id: string) -> Order (T1)
'''

def write_plan_lint_imports_ts_404(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")

def pkg_plan_lint_imports_ts_404(root: Path, rel: str, name: str, **deps) -> None:
    data = {"name": name}
    data.update(deps)
    write_plan_lint_imports_ts_404(root / rel / "package.json", json.dumps(data))

def plan_in_plan_lint_imports_ts_404(root: Path, t1="packages/core/src/order.ts", t2="packages/web/src/page.tsx"):
    write_plan_lint_imports_ts_404(root / "plan.md", PLAN_plan_lint_imports_ts_404.format(t1=t1, t2=t2))
    return plan_tools_plan_lint_imports_ts_404.Plan.load(str(root / "plan.md"))

def two_plan_lint_imports_ts_404(root: Path, web_deps=None, **extra):
    pkg_plan_lint_imports_ts_404(root, "packages/core", "@shop/core")
    pkg_plan_lint_imports_ts_404(root, "packages/web", "@shop/web", **(web_deps or {"dependencies": {"react": "18"}}))

def test_ts_packages_example(tmp_path):
    pkg_plan_lint_imports_ts_404(tmp_path, "packages/core", "@shop/core")
    pkg_plan_lint_imports_ts_404(tmp_path, "packages/web", "@shop/web", dependencies={"react": "18"})
    got = plan_tools_plan_lint_imports_ts_404.ts_packages(tmp_path)
    assert got["@shop/core"]["dir"] == tmp_path / "packages/core"
    assert got["@shop/core"]["deps"] == set()
    assert got["@shop/web"]["deps"] == {"react"}
    assert got["@shop/web"]["manifest"] == "packages/web/package.json"

def test_ts_seam_warns(tmp_path):
    two_plan_lint_imports_ts_404(tmp_path)
    plan = plan_in_plan_lint_imports_ts_404(tmp_path)
    assert plan_tools_plan_lint_imports_ts_404.ts_import_issues(plan, tmp_path) == [
        "WARNING: IMPORT: T2 consumes loadOrder(id: string) -> Order from T1, but loadOrder is declared in @shop/core, "
        "which package @shop/web may not import (packages/web/package.json) dependencies: react"]

def test_ts_no_deps_says_none(tmp_path):
    pkg_plan_lint_imports_ts_404(tmp_path, "packages/core", "@shop/core")
    pkg_plan_lint_imports_ts_404(tmp_path, "packages/web", "@shop/web")
    out = plan_tools_plan_lint_imports_ts_404.ts_import_issues(plan_in_plan_lint_imports_ts_404(tmp_path), tmp_path)
    assert out and out[0].endswith("dependencies: none")

def test_ts_declared_dependency_silent(tmp_path):
    two_plan_lint_imports_ts_404(tmp_path, {"devDependencies": {"@shop/core": "workspace:*"}})
    assert plan_tools_plan_lint_imports_ts_404.ts_import_issues(plan_in_plan_lint_imports_ts_404(tmp_path), tmp_path) == []

def test_ts_same_package_silent(tmp_path):
    two_plan_lint_imports_ts_404(tmp_path)
    plan = plan_in_plan_lint_imports_ts_404(tmp_path, t2="packages/core/src/page.tsx")
    assert plan_tools_plan_lint_imports_ts_404.ts_import_issues(plan, tmp_path) == []

def test_single_package_silent(tmp_path):
    pkg_plan_lint_imports_ts_404(tmp_path, "packages/core", "@shop/core")
    assert plan_tools_plan_lint_imports_ts_404.ts_packages(tmp_path) == {}
    assert plan_tools_plan_lint_imports_ts_404.ts_import_issues(plan_in_plan_lint_imports_ts_404(tmp_path), tmp_path) == []

def test_ts_skips_node_modules_and_bad_json(tmp_path):
    two_plan_lint_imports_ts_404(tmp_path)
    pkg_plan_lint_imports_ts_404(tmp_path, "node_modules/x", "x")
    write_plan_lint_imports_ts_404(tmp_path / "packages/bad/package.json", "{not json")
    write_plan_lint_imports_ts_404(tmp_path / "packages/noname/package.json", json.dumps({"version": "1"}))
    assert set(plan_tools_plan_lint_imports_ts_404.ts_packages(tmp_path)) == {"@shop/core", "@shop/web"}

def test_ts_type_declared_in_scan(tmp_path):
    two_plan_lint_imports_ts_404(tmp_path)
    write_plan_lint_imports_ts_404(tmp_path / "packages/core/src/order.ts", "export interface Order {}\n")
    plan = plan_in_plan_lint_imports_ts_404(tmp_path, t1="packages/util/src/load.ts")
    pkg_plan_lint_imports_ts_404(tmp_path, "packages/util", "@shop/util")
    out = plan_tools_plan_lint_imports_ts_404.ts_import_issues(plan, tmp_path)
    assert any("Order is declared in @shop/core" in w for w in out)

def test_ts_deepest_package_wins(tmp_path):
    pkg_plan_lint_imports_ts_404(tmp_path, ".", "shop")
    pkg_plan_lint_imports_ts_404(tmp_path, "packages/web", "@shop/web")
    pkg_plan_lint_imports_ts_404(tmp_path, "packages/core", "@shop/core")
    out = plan_tools_plan_lint_imports_ts_404.ts_import_issues(plan_in_plan_lint_imports_ts_404(tmp_path), tmp_path)
    assert out and "package @shop/web may not import" in out[0]

def test_import_issues_has_all_stacks(tmp_path):
    two_plan_lint_imports_ts_404(tmp_path)
    write_plan_lint_imports_ts_404(tmp_path / "pyproject.toml", '[tool.importlinter]\nroot_package = "shop"\n\n[[tool.importlinter.contracts]]\nname = "Layers"\ntype = "layers"\nlayers = ["shop.web", "shop.core"]\n')
    plan = plan_in_plan_lint_imports_ts_404(tmp_path)
    plan_tools_plan_lint_imports_ts_404.Plan  # noqa
    out = plan_tools_plan_lint_imports_ts_404.import_issues(plan, tmp_path)
    assert out and "@shop/web" in out[-1]

def test_ts_scan_prunes_node_modules(tmp_path, monkeypatch):
    two_plan_lint_imports_ts_404(tmp_path)
    write_plan_lint_imports_ts_404(tmp_path / "packages/core/src/order.ts", "export interface Order {}\n")
    pkg_plan_lint_imports_ts_404(tmp_path, "packages/util", "@shop/util")
    plan = plan_in_plan_lint_imports_ts_404(tmp_path, t1="packages/util/src/load.ts")
    write_plan_lint_imports_ts_404(tmp_path / "packages/core/node_modules/dep/index.ts", "export interface Order {}\n")

    def no_rglob(self, pattern):
        raise AssertionError("rglob walks node_modules")

    monkeypatch.setattr(Path, "rglob", no_rglob)
    out = plan_tools_plan_lint_imports_ts_404.ts_import_issues(plan, tmp_path)
    assert any("Order is declared in @shop/core" in w for w in out)


# ---- test_plan_lint_outside_1086
# plan_tools lint warns, naming the line, when a plan names an existing path outside the project (#1086).
TASK = [{"id": "T1", "components": 1, "loc": 20, "tests": "fast", "model": "sonnet"}]

def lint_plan_lint_outside_1086(tmp_path, header):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=env, check=True)
    plan = make_plan(tmp_path, TASK, header=header)
    return pt("lint", "--plan", plan, cwd=tmp_path), plan

@pytest.fixture
def outside(tmp_path):
    d = tmp_path.parent / f"out-{uuid.uuid4().hex[:8]}"
    d.mkdir()
    (d / "spec.md").write_text("s\n")
    return d

def test_lint_warns_on_an_existing_outside_path_with_its_line(tmp_path, outside):
    cp, plan = lint_plan_lint_outside_1086(tmp_path, f"Ruling: mirror {outside}/spec.md (lead's ruling).")
    n = next(i for i, ln in enumerate(plan.read_text().splitlines(), 1) if "Ruling: mirror" in ln)
    hits = [ln for ln in cp.out.splitlines() if "OUTSIDE:" in ln]
    assert len(hits) == 1
    assert hits[0].startswith(f"WARNING: OUTSIDE: line {n} names a path outside the project: {outside}/spec.md")
    base = pt("lint", "--plan", make_plan(tmp_path, TASK, header="", name="base.md"), cwd=tmp_path)
    assert cp.returncode == base.returncode

def test_fenced_missing_and_inside_paths_do_not_warn(tmp_path, outside):
    header = f"```\n{outside}/spec.md\n```\nMissing {outside}/gone.md here.\nInside {tmp_path}/docs/x.md here."
    cp, _ = lint_plan_lint_outside_1086(tmp_path, header)
    assert "OUTSIDE:" not in cp.out

def test_a_path_named_twice_warns_once(tmp_path, outside):
    cp, _ = lint_plan_lint_outside_1086(tmp_path, f"First {outside}/spec.md here.\nSecond {outside}/spec.md here.")
    hits = [ln for ln in cp.out.splitlines() if "OUTSIDE:" in ln]
    assert len(hits) == 1 and "First" not in hits[0] and f"{outside}/spec.md" in hits[0]


# ---- test_plan_lint_outside_frozen_1562
# #1562: OUTSIDE skips dispatched task blocks and shared paths the Global constraints name.
TASKS = [{"id": "T1", "components": 1, "loc": 20, "tests": "fast", "model": "sonnet"}]

def lint_plan_lint_outside_frozen_1562(tmp_path, header="", names=None, tasks=TASKS, dispatched=()):
    """names: {task id: extra text in that task's block}."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=env, check=True)
    plan = make_plan(tmp_path, tasks, header=header)
    text = plan.read_text(encoding="utf-8")
    for tid, extra in (names or {}).items():
        marker = f"**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py"
        text = text.replace(marker, marker + "\nSteps: " + extra, 1)
    plan.write_text(text, encoding="utf-8")
    if dispatched:
        sd = tmp_path / ".superlite"
        sd.mkdir(exist_ok=True)
        (sd / "progress.md").write_text("".join(f"- commit {t} abc1234\n" for t in dispatched), encoding="utf-8")
    cp = pt("lint", "--plan", plan, cwd=tmp_path)
    return [ln for ln in cp.out.splitlines() if "OUTSIDE:" in ln]

def test_dispatched_block_line_does_not_warn(tmp_path, outside):
    names = {"T1": f"read {outside}/spec.md"}
    assert len(lint_plan_lint_outside_frozen_1562(tmp_path, names=names)) == 1
    assert lint_plan_lint_outside_frozen_1562(tmp_path, names=names, dispatched=["T1"]) == []

def test_undispatched_block_still_warns(tmp_path, outside):
    (outside / "a.md").write_text("a\n")
    (outside / "b.md").write_text("b\n")
    tasks = TASKS + [{"id": "T2", "components": 1, "loc": 20, "tests": "fast", "model": "sonnet"}]
    hits = lint_plan_lint_outside_frozen_1562(tmp_path, names={"T1": f"read {outside}/a.md", "T2": f"read {outside}/b.md"}, tasks=tasks, dispatched=["T1"])
    assert len(hits) == 1 and f"{outside}/b.md" in hits[0]

def test_plan_line_outside_blocks_still_warns_after_dispatch(tmp_path, outside):
    assert len(lint_plan_lint_outside_frozen_1562(tmp_path, header=f"Ruling: mirror {outside}/spec.md here.", dispatched=["T1"])) == 1

def test_lock_path_in_global_constraints_passes_in_task_text(tmp_path, outside):
    (outside / "x.lock").write_text("")
    header = f"## Global constraints\n\n```\nlockf {outside}/x.lock make test\n```\n"
    assert lint_plan_lint_outside_frozen_1562(tmp_path, header=header, names={"T1": f"under {outside}/x.lock"}) == []

def test_lockf_argument_in_constraints_passes(tmp_path, outside):
    (outside / "gate").write_text("")
    header = f"## Global constraints\n\n```\nrun tests under lockf -k {outside}/gate make test\n```\n"
    assert lint_plan_lint_outside_frozen_1562(tmp_path, header=header, names={"T1": f"under {outside}/gate"}) == []

def test_lock_path_named_only_in_a_task_still_warns(tmp_path, outside):
    (outside / "x.lock").write_text("")
    assert len(lint_plan_lint_outside_frozen_1562(tmp_path, names={"T1": f"under {outside}/x.lock"})) == 1

def test_plain_file_in_constraints_still_warns_in_task(tmp_path, outside):
    header = f"## Global constraints\n\n```\nread {outside}/spec.md\n```\n"
    assert len(lint_plan_lint_outside_frozen_1562(tmp_path, header=header, names={"T1": f"read {outside}/spec.md"})) == 1

def two_tasks(tmp_path, outside, extra_before=None, extra_last=None):
    """Plan with T1 and T2 (no blank line between them); `extra_before` sits right before T1's heading, `extra_last` ends T1's block."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=env, check=True)
    t = {"components": 1, "loc": 20, "tests": "fast", "model": "sonnet"}
    plan = make_plan(tmp_path, [{"id": "T1", **t}, {"id": "T2", **t}])
    text = plan.read_text(encoding="utf-8")
    if extra_before:
        text = text.replace("### T1 ", extra_before + "\n### T1 ", 1)
    if extra_last:
        text = text.replace("\n\n### T2 ", "\n" + extra_last + "\n### T2 ", 1)
    plan.write_text(text, encoding="utf-8")
    sd = tmp_path / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text("- commit T1 abc1234\n", encoding="utf-8")
    cp = pt("lint", "--plan", plan, cwd=tmp_path)
    return [ln for ln in cp.out.splitlines() if "OUTSIDE:" in ln]

def test_line_before_dispatched_heading_warns(tmp_path, outside):
    (outside / "a.md").write_text("a\n")
    hits = two_tasks(tmp_path, outside, extra_before=f"see {outside}/a.md")
    assert len(hits) == 1 and f"{outside}/a.md" in hits[0]

def test_last_line_of_dispatched_block_is_quiet(tmp_path, outside):
    (outside / "b.md").write_text("b\n")
    assert two_tasks(tmp_path, outside, extra_last=f"see {outside}/b.md") == []

def test_unfenced_lock_constraint_still_warns(tmp_path, outside):
    (outside / "x.lock").write_text("")
    header = f"## Global constraints\n\n- run under lockf {outside}/x.lock make test\n"
    hits = lint_plan_lint_outside_frozen_1562(tmp_path, header=header, names={"T1": f"under {outside}/x.lock"})
    assert len(hits) == 1 and "line " in hits[0]

def test_fenced_lock_constraint_does_not_pass_plan_lines(tmp_path, outside):
    (outside / "x.lock").write_text("")
    header = f"## Global constraints\n\n```\nlockf {outside}/x.lock make test\n```\n\nRuling: mirror {outside}/x.lock here.\n"
    assert len(lint_plan_lint_outside_frozen_1562(tmp_path, header=header)) == 1

def test_is_shared_path(tmp_path):
    assert backlog_brief.is_shared_path("/x/y.LOCK", "/x/y.LOCK", set())
    assert backlog_brief.is_shared_path("/x/g", "/x/g", {"/x/g"})
    f = tmp_path / "plain.txt"
    f.write_text("x")
    assert not backlog_brief.is_shared_path(str(f), str(f), set())
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    assert backlog_brief.is_shared_path(str(fifo), str(fifo), set())


# ---- test_plan_lint_spec_subsections_425
# Tests for spec coverage of unnumbered subsections and quoted Covers titles (#425).
ROOT_plan_lint_spec_subsections_425 = Path(__file__).resolve().parents[2]

SCRIPTS_plan_lint_spec_subsections_425 = ROOT_plan_lint_spec_subsections_425 / "skills" / "subagent-driven-development" / "scripts"

plan_tools_plan_lint_spec_subsections_425 = importlib.util.module_from_spec(_spec)

sys.modules["plan_tools"] = plan_tools_plan_lint_spec_subsections_425

_spec.loader.exec_module(plan_tools_plan_lint_spec_subsections_425)

def make_plan_plan_lint_spec_subsections_425(covers=None, prose=""):
    cov = f"**Covers:** {covers}\n" if covers is not None else ""
    return plan_tools_plan_lint_spec_subsections_425.Plan(
        "# Plan\n**Goal:** test.\n\n```mermaid\n%% taskgraph\nflowchart LR\n  T1\n```\n\n"
        f"### T1 build · Complexity 1 · Est. context 5k\n**Owns:** a.py\n{cov}**Tests:** fast\n{prose}\n")

def gaps(spec, covers=None, prose=""):
    return plan_tools_plan_lint_spec_subsections_425.spec_gaps(spec, make_plan_plan_lint_spec_subsections_425(covers, prose))

def test_covers_entries_values():
    assert plan_tools_plan_lint_spec_subsections_425.covers_entries('8, "Auth, sessions and tokens" · `§ 2.1`; Parser') == [
        "8", "auth, sessions and tokens", "2.1", "parser"]
    assert plan_tools_plan_lint_spec_subsections_425.covers_entries('"unterminated, x') == ["unterminated", "x"]
    assert plan_tools_plan_lint_spec_subsections_425.covers_entries("") == []

def test_number_covers_unnumbered_child():
    spec = "## 8. Endpoints\n### B2. Optional header on three endpoints (R18)\n## 9. Limits\n"
    assert gaps(spec, "8") == ["9. Limits"]
    assert gaps(spec, "9") == ["8. Endpoints", "B2. Optional header on three endpoints (R18)"]

def test_cover_stops_at_same_level():
    spec = "## 8. A\n### X one\n## Zed part\n### Y two\n"
    assert gaps(spec, "8") == ["Zed part", "Y two"]

def test_title_covers_children():
    spec = "## Auth, sessions and tokens\n### Refresh flow\n"
    assert gaps(spec, '"Auth, sessions and tokens"') == []
    assert gaps(spec, "Auth, sessions and tokens") == ["Refresh flow"]

def test_covers_line_mention_covers_heading_only():
    assert gaps("## Parser\n### Lexer\n", "2.1 Parser") == ["Lexer"]
    assert gaps("## Parser\n", "§2.1 Parser") == []

def test_number_only_heading():
    spec = "## 8\n### Retry rules\n"
    assert gaps(spec, "8") == []
    assert gaps(spec) == ["8", "Retry rules"]

def test_h4_and_fences():
    spec = "## 8. Zebra\n#### deep\n```\n## 9. Fenced\n```\n"
    assert gaps(spec) == ["8. Zebra"]
    assert gaps("## 1. Top\n```\n## 2. Fenced\n```\n### Child\n", "1") == []

def test_old_forms_unchanged():
    spec = "## 2. Core\n### 2.1 Parse\n"
    assert gaps(spec, "2") == [] and gaps(spec, "2.1") == ["2. Core"]
    assert gaps("## Parser\n### Lexer\n", prose="We build the parser here.") == ["Lexer"]
    assert gaps("## 3. X\n", prose="see § 3") == []
    assert gaps("## Intent\n## Decisions (x)\n## Out of scope\n") == []

def test_lint_uses_spec_gaps(tmp_path):
    from helpers import run
    p = two(tmp_path, eg=['lang.parse("1") -> Num(1)'])
    txt = p.read_text(encoding="utf-8")
    p.write_text(txt.replace("**Owns:**", "**Covers:** 8\n**Owns:**", 1), encoding="utf-8")
    s = tmp_path / "spec.md"
    s.write_text("## 8. Endpoints\n### B2. Optional header\n## 9. Limits\n", encoding="utf-8")
    out = run("plan_tools", "lint", "--plan", p, "--spec", s).out
    assert "SPEC section '9. Limits' has no task" in out and "B2" not in out


# ---- test_plan_load_errors
# Plan.load: an unreadable or non-UTF-8 plan raises PlanError (exit 2), never a traceback.
needs_posix_user = pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="chmod 000 does not block reads on Windows or as root",
)

@needs_posix_user
def test_unreadable_plan_is_plan_error(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text("# plan\n", encoding="utf-8")
    p.chmod(0)
    try:
        with pytest.raises(PlanError) as info:
            Plan.load(str(p))
    finally:
        p.chmod(0o600)
    assert str(info.value).startswith(f"plan not readable: {p}")
    assert info.value.code == 2

def test_invalid_utf8_is_plan_error(tmp_path):
    p = tmp_path / "plan.md"
    p.write_bytes(b"# plan\n\xff\xfe\x80 broken\n")
    with pytest.raises(PlanError) as info:
        Plan.load(str(p))
    assert str(info.value).startswith(f"plan not readable: {p}")
    assert info.value.code == 2

def test_directory_without_plan_is_run_folder_error(tmp_path):
    with pytest.raises(PlanError) as info:
        Plan.load(str(tmp_path))
    assert str(info.value) == f"--plan {tmp_path} is a run folder with no plan file (stable.json, pool.json and plan.md name none); pass the plan file"
    assert info.value.code == 2

def test_directory_with_plan_md_loads(tmp_path):
    plan = tmp_path / ".superlite" / "plan.md"
    plan.parent.mkdir()
    plan.write_text("# Plan\n\n### T1 one\n\n**Owns:** a.py\n", encoding="utf-8")
    assert Plan.load(str(tmp_path)).path == plan

@needs_posix_user
def test_cli_unreadable_plan_no_traceback(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text("# plan\n", encoding="utf-8")
    p.chmod(0)
    try:
        cp = run(PLAN_TOOLS, "lint", "--plan", p)
    finally:
        p.chmod(0o600)
    assert cp.returncode == 2
    assert "Traceback" not in cp.err


# ---- test_plan_pass_fixes_b504
# B504 plan pass round 1: parse_signature on a tick-stripped item, return types that look like notes, FROZEN after a parser change, review lint and a spec's Coverage off.
P = ptm.parse_signature

@pytest.mark.parametrize("x,ret", [
    ("`DayString.monthEnd(d: Date) -> String?` (public nonisolated enum `DayString` in `Core`)", "String?"),
    ("`slug(title: str) -> str`: lower case", "str"),
    ("`load(p: str)` -> `Config`", "Config"),
    ("`f(a: int)` (helper)", None),
    ("foo(a) -> `Bar`", "Bar"),
])
def test_stripped_tick_matches_raw(x, ret):
    raw, stripped = P(x), P(ptm.strip_ticks(x))
    assert (stripped["name"], stripped["args"], stripped["ret"]) == (raw["name"], raw["args"], raw["ret"])
    assert stripped["ret"] == ret
    assert "`" not in stripped["item"]

@pytest.mark.parametrize("ret", [
    "@Sendable (Int) -> String", "suspend (Int) -> String", "new () => Widget", '"a: b" | "c"', "A extends B ? C : D",
])
def test_return_type_kept_more(ret):
    assert P(f"f() -> {ret}")["ret"] == ret
    assert P(f"f() -> {ret} (note)")["ret"] == ret

def test_lint_backticked_return_outside(tmp_path):
    tasks = [
        {"id": "T1", "time": 2, "produces": "`load(p: str)` -> `Config`"},
        {"id": "T2", "time": 2, "consumes": "load(p: str) -> Other (T1)"},
    ]
    out = pt("lint", "--plan", make_plan(tmp_path, tasks, [("T1", "T2")])).out
    assert "T2 consumes load(p: str) -> Other but T1 produces load(p: str) -> Config" in out

def test_mismatch_return_only(tmp_path):
    tasks = [
        {"id": "T1", "time": 2, "produces": "f(a: int) -> int"},
        {"id": "T2", "time": 2, "consumes": "f(a: int) -> str (T1)"},
    ]
    out = pt("lint", "--plan", make_plan(tmp_path, tasks, [("T1", "T2")])).out
    assert "T2 consumes f(a: int) -> str but T1 produces f(a: int) -> int" in out

def test_backticked_consumes_ref_picks_producer(tmp_path):
    tasks = [
        {"id": "T1", "time": 2, "produces": "g(x: int) -> int"},
        {"id": "T2", "time": 2, "produces": "g(x: int) -> str"},
        {"id": "T3", "time": 2, "consumes": "`g(x: int) -> int` (T2)"},
    ]
    out = pt("lint", "--plan", make_plan(tmp_path, tasks, [("T1", "T3"), ("T2", "T3")])).out
    assert "T3 consumes g(x: int) -> int but T2 produces g(x: int) -> str" in out

def test_frozen_ignores_parser_change(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2, "produces": "f(x: int) -> int"}, {"id": "T2", "time": 2}])
    sl = tmp_path / ".superlite"
    pt("lint", "--stable", "--plan", p)
    ptm.record_sent(sl, str(p), ["T1"])
    (sl / "progress.md").write_text("# Progress ledger\n\n- unblocked: dispatched T1 \n", encoding="utf-8")
    sent = json.loads((sl / "sent.json").read_text(encoding="utf-8"))
    sent["T1"]["interface"]["produces"] = ["f(x: int) -> int`"]  # what an older parser wrote
    (sl / "sent.json").write_text(json.dumps(sent), encoding="utf-8")
    assert "FROZEN: T1" not in pt("lint", "--stable", "--plan", p).out
    p.write_text(p.read_text(encoding="utf-8").replace("f(x: int) -> int", "f(x: str) -> int"), encoding="utf-8")
    assert "FROZEN: T1 interface changed" in pt("lint", "--stable", "--plan", p).out

def test_review_spec_coverage_off(tmp_path):
    plan = tmp_path / "2026-11-15-tool.review.md"
    plan.write_text(review(extra="\n## Coverage\n\n| Topic | Answer |\n|---|---|\n| Storage | files on disk |\n"), encoding="utf-8")
    spec = tmp_path / "spec.md"
    spec.write_text("# Spec\n\n**Coverage:** off (small)\n", encoding="utf-8")
    cp = pt("lint", "--plan", plan, "--spec", spec)
    assert "COVERAGE:" not in cp.out
    assert cp.returncode == 0, cp.out

@pytest.mark.parametrize("ret", [r'"a\"b: c" | "d"', r'"a\\" | "b: c"', "T extends A ? U extends B ? X : Y : Z"])
def test_return_type_kept_escapes_and_nested_conditions(ret):
    assert P(f"f() -> {ret}")["ret"] == ret
    assert P(f"f() -> {ret}: the value")["ret"] == ret
    assert P(f"f() -> {ret} (note)")["ret"] == ret

def test_frozen_sees_contract_moved_out_of_produces(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2, "produces": "f() -> int"}, {"id": "T2", "time": 2}])
    sl = tmp_path / ".superlite"
    pt("lint", "--stable", "--plan", p)
    ptm.record_sent(sl, str(p), ["T1"])
    (sl / "progress.md").write_text("# Progress ledger\n\n- unblocked: dispatched T1 \n", encoding="utf-8")
    assert "FROZEN: T1" not in pt("lint", "--stable", "--plan", p).out
    p.write_text(p.read_text(encoding="utf-8").replace("**Produces:** f() -> int", "**Produces:**\nf() -> int"), encoding="utf-8")
    assert "FROZEN: T1 interface changed" in pt("lint", "--stable", "--plan", p).out

def test_review_spec_unreadable_is_an_issue(tmp_path):
    plan = tmp_path / "2026-11-15-tool.review.md"
    plan.write_text(review(), encoding="utf-8")
    spec = tmp_path / "spec.md"
    spec.write_bytes(b"# Spec\n\xff\xfe broken\n")
    cp = pt("lint", "--plan", plan, "--spec", spec)
    assert "Traceback" not in cp.both
    assert f"spec not readable: {spec} (UnicodeDecodeError)" in cp.out
    assert cp.returncode == 1, cp.both

@pytest.mark.parametrize("sig", ['f() -> str (prints ")" on failure)', "f() -> str (says ']' twice)"])
def test_note_brackets_inside_quotes_do_not_count(sig):
    assert ptm.parse_signature(sig)["ret"] == "str"


# ---- test_plan_resolve_669
# One plan resolution (#669): stable.json, then pool.json, then plan.md, through plan_tools.
HEAD = "# Plan\n**Goal:** test.\n\nGlobal constraints:\n- Every check runs on the build machine.\n\n"

TASKS_plan_resolve_669 = "### T1 first · Complexity 3 (O-1) · Est. context 40k\n**Owns:** src/a.py\n"

SECTION = "\n## Global constraints\n\nGlobal constraints:\n- Every check runs on the build machine.\n"

@pytest.fixture
def run_plan_resolve_669(tmp_path):
    sd = tmp_path / "proj" / ".superlite"; sd.mkdir(parents=True)
    a = tmp_path / "a.md"; b = tmp_path / "b.md"
    a.write_text(HEAD + TASKS_plan_resolve_669); b.write_text(HEAD + TASKS_plan_resolve_669)
    (sd / "stable.json").write_text(json.dumps({"plan": str(a)}))
    (sd / "pool.json").write_text(json.dumps({"plan": str(b), "agents": []}))
    return sd, a, b

def _record(monkeypatch):
    got = []
    monkeypatch.setattr(orchestrator, "require", lambda plan, tool="": got.append(str(plan)) or 3)
    return got

def test_for_dispatch_default_prefers_stable_json(run_plan_resolve_669, monkeypatch):
    sd, a, _ = run_plan_resolve_669
    got = _record(monkeypatch)
    assert fleet_plan_resolve_669.for_dispatch(sd, None, sd.parent) == 3
    assert got == [str(a)]

def test_for_review_default_prefers_stable_json(run_plan_resolve_669, monkeypatch):
    sd, a, _ = run_plan_resolve_669
    got = []
    def stop(plan, *args, **kw):
        got.append(str(plan)); raise SystemExit(0)
    monkeypatch.setattr(fleet_io, "review_brief", lambda sd_, plan, *a_, **k: stop(plan))
    (sd / "progress.md").write_text("- commit T1 abc1234 first\n")
    monkeypatch.setattr(fleet_plan_resolve_669, "spawn", lambda *a_, **k: {"id": "W9"})
    with pytest.raises(SystemExit):
        fleet_plan_resolve_669.for_review(sd, None, sd.parent, ["T1"])
    assert got == [str(a)]

def test_dispatch_default_prefers_stable_json(run_plan_resolve_669, monkeypatch):
    sd, a, _ = run_plan_resolve_669
    monkeypatch.setattr(state, "resolve", lambda *x, **k: sd)
    got = _record(monkeypatch)
    dispatch.main(["--pool", str(sd / "pool.json")])
    assert got == [str(a)]

def test_assign_default_prefers_stable_json(run_plan_resolve_669, monkeypatch):
    sd, a, _ = run_plan_resolve_669
    got = []
    def graph(plan):
        got.append(str(plan)); raise SystemExit(0)
    monkeypatch.setattr(nt, "taskgraph", graph)
    monkeypatch.setattr(nt, "parse_plan", lambda plan: {})
    with pytest.raises(SystemExit):
        assign.main(["--task", "T1", "--pool", str(sd / "pool.json")])
    assert got == [str(a)]

def test_dispatch_plan_md_fallback(tmp_path, monkeypatch):
    sd = tmp_path / "proj" / ".superlite"; sd.mkdir(parents=True)
    (sd / "plan.md").write_text(HEAD + TASKS_plan_resolve_669)
    monkeypatch.setattr(state, "resolve", lambda *x, **k: sd)
    got = _record(monkeypatch)
    dispatch.main(["--pool", str(sd / "pool.json")])
    assert got == [str(sd / "plan.md")]

def test_dispatch_run_folder_without_plan_exits_2(tmp_path, capsys):
    sd = tmp_path / "empty" / ".superlite"; sd.mkdir(parents=True)
    assert dispatch.main(["--plan", str(sd)]) == 2
    assert "is a run folder with no plan file" in capsys.readouterr().err

def test_fleet_has_no_own_plan_file():
    assert not hasattr(fleet_plan_resolve_669, "plan_file")

def test_brief_constraints_use_run_plan(world, monkeypatch):
    for n in ("stable.json", "pool.json"):
        (world.sd / n).unlink(missing_ok=True)
    (world.sd / "plan.md").write_text(HEAD + TASKS_plan_resolve_669)
    fleet_plan_resolve_669.main(["on"])
    for n in ("stable.json", "pool.json"):
        (world.sd / n).unlink(missing_ok=True)
    sent = []
    monkeypatch.setattr(fleet_io, "send_brief", lambda sd, wid, brief, label="", full=False, preface="": sent.append(open(brief).read()) or label)
    brief = world.proj / "b.md"; brief.write_text("do it\n")
    assert fleet_plan_resolve_669.main(["spawn", "--role", "research", "--brief", str(brief), "--plan", str(world.sd)]) == 0
    assert sent == ["do it\n" + SECTION]

def test_dispatch_pool_folder_plan_wins_over_session_folder(run_plan_resolve_669, tmp_path, monkeypatch):
    sd, a, _ = run_plan_resolve_669
    other = tmp_path / "other" / ".superlite"; other.mkdir(parents=True)
    monkeypatch.setattr(state, "resolve", lambda *x, **k: other)
    got = _record(monkeypatch)
    dispatch.main(["--pool", str(sd / "pool.json")])
    assert got == [str(a)]


# ---- test_plan_tools_eg_bullet_1183
# #1183: an indented `e.g.` line under a Produces bullet keeps the field; later bullets stay Produces items.
HEAD_plan_tools_eg_bullet_1183 = "### T1 task t1 · Complexity 3 · Est. context 30k\n**Owns:** src/pkg/t1.py, tests/test_t1.py\n"

FEATURES = "**Components:** 1\n**LOC owned:** 100\n**Tests:** fast\n"

def fields(tmp_path, body):
    p = tmp_path / "plan.md"
    p.write_text("# Plan\n\n" + HEAD_plan_tools_eg_bullet_1183 + body, encoding="utf-8")
    return plan_tools.Plan.load(str(p)).by_id["T1"].fields

def test_bullet_after_indented_eg_stays_a_produces_item(tmp_path):
    f = fields(tmp_path, "**Produces:**\n"
                         "- `pkg.t1.blake2b(data): bytes`\n"
                         "  e.g. blake2b(b'') -> b'x'\n"
                         "- `pkg.t1.login_hash(pw): str`\n"
                         "  e.g. login_hash('p') -> 'h'\n")
    assert f["produces"] == ["", "- `pkg.t1.blake2b(data): bytes`", "- `pkg.t1.login_hash(pw): str`"]
    assert f["e.g."] == ["blake2b(b'') -> b'x'", "login_hash('p') -> 'h'"]

def test_consecutive_eg_lines_then_bullet_returns_to_the_field(tmp_path):
    f = fields(tmp_path, "**Produces:**\n"
                         "- `pkg.t1.a(x): int`\n"
                         "  e.g. a(1) -> 2\n"
                         "  e.g. a(2) -> 3\n"
                         "* `pkg.t1.b(y): int`\n")
    assert f["produces"] == ["", "- `pkg.t1.a(x): int`", "* `pkg.t1.b(y): int`"]
    assert f["e.g."] == ["a(1) -> 2", "a(2) -> 3"]

def test_continuation_after_eg_stays_with_the_example(tmp_path):
    f = fields(tmp_path, "**Produces:**\n"
                         "- `pkg.t1.a(x): int`\n"
                         "  e.g. a(1) -> 2\n"
                         "    (one more word)\n"
                         "- `pkg.t1.b(y): int`\n"
                         "  continues b\n")
    assert f["e.g."] == ["a(1) -> 2", "(one more word)"]
    assert f["produces"] == ["", "- `pkg.t1.a(x): int`", "- `pkg.t1.b(y): int`", "continues b"]

def test_eg_after_inline_produces_then_bullet(tmp_path):
    f = fields(tmp_path, "**Produces:** `pkg.t1.a(x): int`\n"
                         "  e.g. a(1) -> 2\n"
                         "- `pkg.t1.b(y): int`\n")
    assert f["produces"] == ["`pkg.t1.a(x): int`", "- `pkg.t1.b(y): int`"]
    assert f["e.g."] == ["a(1) -> 2"]

def test_eg_without_an_enclosing_field_keeps_its_bullets(tmp_path):
    f = fields(tmp_path, "**Produces:** `pkg.t1.a(x): int`\n"
                         "\n"
                         "e.g. a(1) -> 2\n"
                         "- a(2) -> 3\n")
    assert f["produces"] == ["`pkg.t1.a(x): int`"]
    assert f["e.g."] == ["a(1) -> 2", "- a(2) -> 3"]

def test_lint_finds_the_consumed_second_bullet(tmp_path):
    t1 = (HEAD_plan_tools_eg_bullet_1183 + FEATURES + "**Produces:**\n"
          "- `pkg.t1.blake2b(data: bytes) -> bytes`\n"
          "  e.g. blake2b(b'') -> b'x'\n"
          "- `pkg.t1.login_hash(pw: str) -> str`\n"
          "  e.g. login_hash('p') -> 'h'\n\n")
    t2 = ("### T2 task t2 · Complexity 3 · Est. context 30k\n**Owns:** src/pkg/t2.py, tests/test_t2.py\n" + FEATURES
          + "**Consumes:** `pkg.t1.login_hash(pw: str) -> str` (T1)\n\n")
    out = lint_lint_probe_examples(plan_lint_probe_examples(tmp_path, [t1, t2], edges=["T1 --> T2"]))
    assert "no Produces line defines it" not in out, out


# ---- test_plan_tools_final_review_1383
# #1383: the schedule's predicted total and lint count the final-review minutes once per plan.
def lint_plan_tools_final_review_1383(p, *args):
    return run("plan_tools", "lint", "--plan", p, *args, cwd=p.parent).out

def test_schedule_total_adds_final_review(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 3}, {"id": "T5", "time": 3}], [("T1", "T5")])
    rep = sched(p)
    assert rep["final_review_min"] == 3.125
    assert rep["total_min"] == pytest.approx(rep["build_min"] + rep["tail_min"] + 3.125)

def test_missed_target_and_predicted_line_name_final_review(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 3}, {"id": "T5", "time": 3}], [("T1", "T5")], header="**Target-min:** 4")
    rep = sched(p)
    out = lint_plan_tools_final_review_1383(p)
    line = next(x for x in out.splitlines() if "MISSED TARGET" in x)
    assert line.endswith(f"(build {rep['build_min']:.1f} + tail {rep['tail_min']:.1f} + final review 3.1 min; the gantt draws the build only)")
    pred = next(x for x in lint_plan_tools_final_review_1383(p, "--stable").splitlines() if "predicted:" in x)  # only --stable prints it
    assert "final review 1.25 rounds 3.1 min (prior)" in pred


# ---- test_plan_tools_size_extra_787
# #787: lint SIZE compares the predicted minutes without the suite and review extras; the forecast cost includes review.
FOCUS = "## Review Focus\n\n- auth: protocol, state; security review required\n"

OWNS = "src/auth/login.py, tests/test_login.py"

TASK_plan_tools_size_extra_787 = {"id": "T1", "owns": OWNS, "components": 1, "loc": 100, "tests": "fast", "model": "sonnet"}

NOTE = "NOTE: T1 predicted 6.7 min, 5.0 of it outside the size band (review rounds); splitting does not shrink it"

def flagged(tmp_path, **kw):
    return make_plan(tmp_path, [dict(TASK_plan_tools_size_extra_787, **kw)], header=FOCUS)

def test_review_minutes_do_not_trigger_size(tmp_path):
    cp = pt("lint", "--plan", flagged(tmp_path))
    assert "SIZE: T1" not in cp.out, cp.both
    assert NOTE in cp.out

def test_size_still_fires_for_big_work(tmp_path):
    cp = pt("lint", "--plan", make_plan(tmp_path, [dict(TASK_plan_tools_size_extra_787, loc=2500)]))
    assert "SIZE: T1 predicted 6.9 min > 6 max" in cp.out, cp.both

def test_effective_times_passes_plan_and_fills_extra(tmp_path):
    plan = plan_tools.Plan.load(str(flagged(tmp_path)))
    graph = plan_tools.parse_taskgraph(plan)
    args = argparse.Namespace()
    ex: dict = {}
    times, _ = plan_tools.effective_times(plan, graph, args, extra=ex)
    assert round(times["T1"], 3) == 6.704
    assert ex == {"T1": 5.0}
    assert plan_tools.effective_times(plan, graph, args)[0] == times

def test_forecast_cost_includes_review(tmp_path):
    cp = pt("lint", "--stable", "--plan", flagged(tmp_path), cwd=tmp_path)
    line = next(ln for ln in cp.out.splitlines() if "predicted:" in ln)
    assert "$1.06" in line, cp.both


# ---- test_plan_tools_subfolder_998
SID = "test-998"

def git_plan_tools_subfolder_998(cwd, *a):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True, env=env)

def cd(monkeypatch, d):
    monkeypatch.chdir(d)
    monkeypatch.setenv("PWD", str(d))

def tree(root):
    return sorted(str(p) for p in Path(root).rglob("*") if ".git" not in p.relative_to(root).parts)

@pytest.fixture
def repo_plan_tools_subfolder_998(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", SID)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    top = tmp_path / "top"
    top.mkdir()
    git_plan_tools_subfolder_998(top, "init", "-q", "-b", "main")
    sub = top / "skills" / "x" / "scripts"
    sub.mkdir(parents=True)
    (sub / "f.py").write_text("x = 1\n")
    plan_dir = top / "docs" / "plans"
    plan_dir.mkdir(parents=True)
    tasks = [{"id": t, "title": t, "owns": f"src/{t.lower()}.py", "components": 1, "loc": 20, "tests": "fast", "model": "sonnet", "time": 5} for t in ("T1", "T2")]
    plan = make_plan(plan_dir, tasks, edges=[("T1", "T2")], header="**Worktree:** none\n**Wave0:** none\n**Coverage:** off", name="p.md")
    git_plan_tools_subfolder_998(top, "add", "-A")
    git_plan_tools_subfolder_998(top, "commit", "-qm", "c")
    cd(monkeypatch, top)
    assert orchestrator.main(["set", "ai", "--plan", str(top / ".superlite")]) == 0
    cd(monkeypatch, sub)
    return top, sub, plan

def test_anchor_plan_cases(repo_plan_tools_subfolder_998, tmp_path, monkeypatch):
    top, sub, plan = repo_plan_tools_subfolder_998
    before = tree(top)
    a = plan_tools.anchor_plan
    assert a("docs/plans/p.md", cwd=str(sub)) == str(top / "docs/plans/p.md")
    assert a("docs/plans/nope.md", cwd=str(sub)) == "docs/plans/nope.md"
    assert a(".superlite", cwd=str(sub)) == str(top / ".superlite")
    assert a(str(plan), cwd=str(sub)) == str(plan)
    assert a("", cwd=str(sub)) == ""
    (sub / "docs" / "plans").mkdir(parents=True)
    (sub / "docs" / "plans" / "p.md").write_text("x")
    assert a("docs/plans/p.md", cwd=str(sub)) == "docs/plans/p.md"
    outside = tmp_path / "outside"
    outside.mkdir()
    assert a("docs/nope.md", cwd=str(outside)) == "docs/nope.md"
    (sub / "docs" / "plans" / "p.md").unlink()
    (sub / "docs" / "plans").rmdir()
    (sub / "docs").rmdir()
    assert tree(top) == before

def test_lint_stable_from_subfolder_binds_top(repo_plan_tools_subfolder_998, capsys):
    top, sub, plan = repo_plan_tools_subfolder_998
    assert plan_tools.main(["lint", "--plan", "docs/plans/p.md", "--stable"]) in (0, 1)
    assert not (sub / ".superlite").exists()
    assert (top / ".superlite" / "orchestrator.json").exists()
    assert (top / ".superlite" / "session").read_text().strip() == SID
    assert "p.md" in (top / ".superlite" / "stable.json").read_text()

@pytest.mark.parametrize("where", ["sub", "top"])
def test_lint_stable_missing_plan_writes_nothing(repo_plan_tools_subfolder_998, capsys, monkeypatch, where):
    top, sub, plan = repo_plan_tools_subfolder_998
    if where == "top":
        cd(monkeypatch, top)
    files = [top / ".superlite" / "orchestrator.json", top / ".superlite" / "session"]
    before = [f.read_bytes() for f in files]
    binding = Path(os.environ["SUPERLITE_HOME"]) / "sessions" / SID
    bound = binding.read_text()
    assert plan_tools.main(["lint", "--plan", "docs/plans/nope.md", "--stable"]) == 2
    assert "error: plan not found: docs/plans/nope.md" in capsys.readouterr().err
    assert not (sub / ".superlite").exists()
    assert [f.read_bytes() for f in files] == before
    assert binding.read_text() == bound
    assert bound.splitlines()[0] == str(top / ".superlite")

def test_prune_from_subfolder(repo_plan_tools_subfolder_998, capsys):
    top, sub, plan = repo_plan_tools_subfolder_998
    assert plan_tools.main(["prune", "--plan", "docs/plans/p.md"]) == 0
    assert capsys.readouterr().out.startswith("pruned: ")
    assert "%% schedule" in plan.read_text()
    assert not (sub / ".superlite").exists()

def test_bare_superlite_from_subfolder(repo_plan_tools_subfolder_998, capsys):
    top, sub, plan = repo_plan_tools_subfolder_998
    (top / ".superlite" / "stable.json").write_text('{"plan": "%s"}' % plan)
    assert plan_tools.main(["lint", "--plan", ".superlite"]) != 2
    assert "plan not found" not in capsys.readouterr().err
    assert not (sub / ".superlite").exists()

def test_review_command_from_subfolder(repo_plan_tools_subfolder_998, monkeypatch, capsys):
    top, sub, plan = repo_plan_tools_subfolder_998
    seen = []
    import types
    fake = types.SimpleNamespace(main=lambda argv: seen.append(list(argv)) or 0)
    monkeypatch.setitem(sys.modules, "superlite.workflow.pt_review", fake)
    assert plan_tools.main(["contract", "--plan", "docs/plans/p.md"]) == 0
    assert "plan not found" not in capsys.readouterr().err
    assert seen[0][seen[0].index("--plan") + 1] == str(top / "docs/plans/p.md")


# ---- test_prune_wave0_796
# Prune keeps an edge whose producer gets no Wave 0 stub (#796).
PROD_prune_wave0_796 = "lang.parse(src: string) -> Ast"

def make_prune_wave0_796(tmp_path, wave0_none=False):
    p = plan(tmp_path, [task_shape("T1", PROD_prune_wave0_796, eg=[EG]), task_shape("T2", None, PROD_prune_wave0_796)], [("T1", "T2")])
    if wave0_none:
        p.write_text(p.read_text(encoding="utf-8").replace("**Tech stack:**", "**Wave0:** none\n**Tech stack:**", 1), encoding="utf-8")
    return p

def prune(p, tmp_path):
    return run("plan_tools", "prune", "--plan", p, cwd=tmp_path).out.strip()

def test_wave0_none_keeps_example_edge(tmp_path):
    p = make_prune_wave0_796(tmp_path, wave0_none=True)
    assert prune(p, tmp_path) == "pruned: no removable edges"
    assert "EDGE:" not in issues(p)
    assert wave0.stubbed_ids(plan_tools.Plan.load(str(p))) == set()

def test_existing_owns_get_no_stub_and_keep_edge(tmp_path):
    p = make_prune_wave0_796(tmp_path)
    root = plan_tools.stable_root(str(p))
    f = root / "src" / "pkg" / "t1.py"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("", encoding="utf-8")
    try:
        assert wave0.stubbed_ids(plan_tools.Plan.load(str(p)), root) == set()
        assert prune(p, tmp_path) == "pruned: no removable edges"
    finally:
        f.unlink()

def test_stubbed_producer_edge_still_pruned(tmp_path):
    p = make_prune_wave0_796(tmp_path)
    root = plan_tools.stable_root(str(p))
    assert wave0.stubbed_ids(plan_tools.Plan.load(str(p)), root) == {"T1"}
    assert prune(p, tmp_path) == "pruned: T1->T2"


# ---- test_stable_lapse
PLAN_stable_lapse = """# Plan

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
    p.write_text(PLAN_stable_lapse, encoding="utf-8")
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    if stable is not None:
        (sl / "stable.json").write_text(json.dumps(stable), encoding="utf-8")
    return p

def stable_plan(tmp_path, stable, wave0=None):
    p = tmp_path / "plan.md"
    p.write_text("# Plan\n", encoding="utf-8")
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    if stable is not None:
        (sl / "stable.json").write_text(json.dumps(stable), encoding="utf-8")
    if wave0:
        (sl / "briefs").mkdir(exist_ok=True)
        (sl / "briefs" / "wave0.json").write_text(json.dumps(wave0), encoding="utf-8")
    return p

def test_task_ids_commas_and_spaces():
    assert next_tasks.task_ids("T1, T2 T3,,T4\tT5 T1") == ["T1", "T2", "T3", "T4", "T5"]
    assert next_tasks.task_ids("") == []
    assert next_tasks.task_ids(None) == []

def test_unknown_ids():
    assert next_tasks.unknown_ids(["T1", "T0", "T99"], {"T1": []}) == ["T99"]

def test_lapse_needs_every_dep():
    fix = [{"task": "T8", "reasons": ["depends on unstable T5, T6"]}]
    assert next_tasks.lapsed_fix(fix, {"T5", "T6"}) == {"T8"}
    assert next_tasks.lapsed_fix(fix, {"T5"}) == set()

def test_own_issue_never_lapses():
    fix = [{"task": "T8", "reasons": ["SIZE: T5 predicted 7 min > 6 max", "depends on unstable T4"]}]
    assert next_tasks.lapsed_fix(fix, {"T4"}) == set()
    assert next_tasks.lapsed_fix([{"task": "T8", "reasons": ["on flagged CHAIN"]}], {"T4"}) == set()

def test_lapse_malformed_entries():
    fix = [{"task": "T9", "reasons": []}, "junk", {"task": "T7", "reasons": ["depends on unstable"]}, {"task": "T6"}]
    assert next_tasks.lapsed_fix(fix, {"T1"}) == set()

def test_stable_filter_releases_chain(tmp_path):
    p = stable_plan(tmp_path, {"stable": ["M1", "T2", "T3"], "fix": [
        {"task": "T8", "reasons": ["depends on unstable T5, T6"]},
        {"task": "T15", "reasons": ["depends on unstable T8"]}]})
    assert next_tasks.stable_filter(p) == {"M1", "T2", "T3"}
    assert next_tasks.stable_filter(p, {"T5", "T6"}) == {"M1", "T2", "T3", "T8"}
    assert next_tasks.stable_filter(p, {"T5", "T6", "T8"}) == {"M1", "T2", "T3", "T8", "T15"}

def test_lapsed_task_still_waits_for_wave0(tmp_path):
    p = stable_plan(tmp_path, {"stable": ["M1"], "fix": [
        {"task": "T8", "reasons": ["depends on unstable T5, T6"]}]}, {"id": "T0", "wait": ["T8"]})
    assert "T8" not in next_tasks.stable_filter(p, {"T5", "T6"})
    assert "T8" in next_tasks.stable_filter(p, {"T0", "T5", "T6"})

def test_stable_blocked_reasons(tmp_path):
    graph = {"T1": [], "T2": [], "T3": ["T1", "T2"], "T4": ["T3"], "T9": []}
    p = stable_plan(tmp_path, STABLE)
    sb = next_tasks.stable_blocked
    r = sb(p, graph, [], [])
    assert r == {"T2": "T2: Owns has a placeholder", "T9": "not in stable.json"}
    assert list(r) == ["T2", "T9"]
    assert sb(p, graph, ["T1", "T2"], []) == {"T9": "not in stable.json"}
    assert "T9" not in sb(p, graph, [], ["T9"])
    assert "T2" not in sb(p, graph, [], [], held={"T2": "x"})
    assert "T9" not in sb(p, graph, [], [], status={"T9": "draft"})
    (tmp_path / "x").mkdir()
    assert sb(stable_plan(tmp_path / "x", None), graph, [], []) == {}

def test_stable_blocked_skips_wave0_wait(tmp_path):
    p = stable_plan(tmp_path, {"stable": ["T1"]}, {"id": "T0", "wait": ["T1"]})
    assert next_tasks.stable_blocked(p, {"T1": []}, [], []) == {}

def test_next_tasks_cli_spaces_and_unstable(tmp_path):
    p = cli_plan(tmp_path)
    cp = run(NEXT_TASKS, "--plan", p, "--committed", "T1 T2", cwd=tmp_path)
    assert cp.out.split() == ["T3"]
    assert "unstable=" not in cp.err
    cp = run(NEXT_TASKS, "--plan", p, "--committed", "T1", cwd=tmp_path)
    assert cp.out.strip() == ""
    assert "unstable=T2 T2: Owns has a placeholder; rerun sl plan_tools lint --stable" in cp.err
    cp = run(NEXT_TASKS, "--plan", p, "--committed", "T1,T7", cwd=tmp_path)
    assert "warning: --committed: T7 is not a task of the plan" in cp.err
    cp = run(NEXT_TASKS, "--plan", p, "--committed", "T0,T1", cwd=tmp_path)
    assert "warning:" not in cp.err

def test_lapse_trailing_text_keeps_held():
    fix = [{"task": "T8", "reasons": ["depends on unstable T4 and a lint error"]},
           {"task": "T9", "reasons": ["depends on unstable T4,  T5\n"]}]
    assert next_tasks.lapsed_fix(fix, {"T4", "T5"}) == {"T9"}


# ---- test_stable_reason_gantt_label
# #302: stable_partition names every unstable dep; #306: gantt labels hold no brackets and pass lint.
IDS = ("T1", "T2", "T3", "T4", "T5")

LATER_ROUND = [("T1", "T3"), ("T5", "T3"), ("T4", "T5")]  # T3 is visited before T5 turns unstable

def _plan(tmp_path, edges):
    return plan_tools.Plan.load(str(make_plan(tmp_path, [{"id": i, "time": 2} for i in IDS], edges)))

def _issue(tid):
    return plan_tools.Issue(f"LINT: {tid} is broken", tasks=(tid,))

def _reasons(fix):
    return {f["task"]: f["reasons"] for f in fix}

def test_reason_names_dep_that_turns_unstable_in_a_later_round(tmp_path):
    stable, fix, _ = plan_tools.stable_partition(_plan(tmp_path, LATER_ROUND), [_issue("T1"), _issue("T4")], [])
    reasons = _reasons(fix)
    assert reasons["T3"] == ["depends on unstable T1, T5"]
    assert reasons["T5"] == ["depends on unstable T4"]
    assert stable == ["T2"]

def test_own_reasons_first_then_one_depends_line(tmp_path):
    issues = [_issue("T1"), _issue("T3"), _issue("T4")]
    _, fix, _ = plan_tools.stable_partition(_plan(tmp_path, LATER_ROUND), issues, [])
    reasons = _reasons(fix)
    assert reasons["T3"] == ["LINT: T3 is broken", "depends on unstable T1, T5"]
    assert sum(r.startswith("depends on unstable") for rs in reasons.values() for r in rs) == 2

def test_stable_deps_are_not_named(tmp_path):
    stable, fix, _ = plan_tools.stable_partition(_plan(tmp_path, [("T1", "T3"), ("T2", "T3")]), [_issue("T1")], [])
    assert _reasons(fix)["T3"] == ["depends on unstable T1"]
    assert stable == ["T2", "T4", "T5"]

def test_lapse_waits_for_every_named_dep(tmp_path):
    _, fix, _ = plan_tools.stable_partition(_plan(tmp_path, LATER_ROUND), [_issue("T1"), _issue("T4")], [])
    assert "T3" not in next_tasks.lapsed_fix(fix, ["T1"])
    assert "T3" in next_tasks.lapsed_fix(fix, ["T1", "T5"])

def test_lint_stable_json_names_later_round_dep(tmp_path):
    ghost = "ghost(x: int) -> int"
    tasks = [{"id": "T1", "time": 5, "consumes": ghost}, {"id": "T2", "time": 2}, {"id": "T3", "time": 2},
             {"id": "T4", "time": 2, "consumes": ghost}, {"id": "T5", "time": 2}]
    cp = pt("lint", "--stable", "--plan", make_plan(tmp_path, tasks, LATER_ROUND))
    data = json.loads((tmp_path / ".superlite" / "stable.json").read_text(encoding="utf-8"))
    reasons = _reasons(data["fix"])
    assert "depends on unstable T1, T5" in reasons["T3"], cp.both
    assert "depends on unstable T4" in reasons["T5"], cp.both

def _gantt_lines(text):
    return [ln for ln in text.splitlines() if re.search(r" :t\d+, \d+, \d+s$", ln)]

def _schedule(tmp_path, title):
    p = make_plan(tmp_path, [{"id": "T1", "time": 2, "title": title}])
    cp = pt("schedule", "--plan", p, "--insert")
    assert cp.returncode == 0, cp.both
    lines = _gantt_lines(p.read_text(encoding="utf-8"))
    assert len(lines) == 1, lines
    return p, lines[0]

def test_gantt_label_cut_inside_braces_stays_balanced(tmp_path):
    p, line = _schedule(tmp_path, "Fix the stable reason list {name every dep}")
    assert line.startswith("  T1 Fix the stable reason list name every :t1, 0, "), line
    assert "unbalanced" not in pt("lint", "--plan", p).both

def test_gantt_label_strips_lone_brackets_and_collapses_spaces(tmp_path):
    p, line = _schedule(tmp_path, "Add [x] flag: {y} mode; #3, done ] {")
    assert line.startswith("  T1 Add x flag y mode 3 done :t1, 0, "), line
    assert "unbalanced" not in pt("lint", "--plan", p).both

def test_gantt_label_never_ends_in_a_space(tmp_path):
    _, line = _schedule(tmp_path, "a" * 36 + " tail")
    assert line.startswith("  T1 " + "a" * 36 + " :t1, 0, "), line

def test_gantt_label_keeps_parentheses(tmp_path):
    p, line = _schedule(tmp_path, "Parse (a) values")
    assert line.startswith("  T1 Parse (a) values :t1, 0, "), line
    assert "unbalanced" not in pt("lint", "--plan", p).both
