"""The `**Pin:**` plan header and its `PIN:` lint rule (#1514)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import plan_tools  # noqa: E402


def make_plan(tmp_path, owns, edges=(), pin=None):
    """owns: {task id: Owns line}; pin: the `**Pin:**` header value."""
    out = ["# Generated Plan", "**Goal:** test.", f"**Pin:** {pin}" if pin else "", "",
           "```mermaid", "%% taskgraph", "flowchart LR"]
    out += [f"  {tid}" for tid in owns]
    out += [f"  {a} --> {b}" for a, b in edges]
    out += ["```", ""]
    for tid, files in owns.items():
        out += [f"### {tid} task {tid.lower()}", f"**Owns:** {files}", ""]
    p = tmp_path / "plan.md"
    p.write_text("\n".join(out), encoding="utf-8")
    return p


def lint(tmp_path, owns, edges=(), pin=None):
    return plan_tools.pin_lint(plan_tools.Plan.load(str(make_plan(tmp_path, owns, edges, pin))), tmp_path)


def source_task_without_edge(tmp_path):
    return make_plan(tmp_path, {"T1": "tests/test_pin.py", "T2": "src/a.py", "T3": "src/b.py"},
                     edges=[("T1", "T2")], pin="tests/test_pin.py")


def test_pin_files_header_only():
    assert plan_tools.pin_files("# P\n**Pin:** tests/a.py, `tests/b.py`\n## T1 x\n") == ["tests/a.py", "tests/b.py"]
    assert plan_tools.pin_files("# P\n## T1 x\n**Pin:** tests/a.py\n") == []
    assert plan_tools.pin_files("# P\n**Wave0:** none\n") == []


def test_pin_files_strips_and_dedupes():
    assert plan_tools.pin_files("# P\n**Pin:** a.py, , a.py, b.py\n") == ["a.py", "b.py"]


def test_header_pin_method():
    assert plan_tools.Plan("# P\n**Pin:** a.py\n").header_pin() == ["a.py"]


def test_no_pin_line_adds_nothing(tmp_path):
    p = make_plan(tmp_path, {"T1": "tests/test_a.py", "T2": "src/a.py", "T3": "src/b.py"})
    plan = plan_tools.Plan.load(str(p))
    assert plan_tools.pin_lint(plan, tmp_path) == []
    issues, warnings = plan_tools.lint_plan(plan, plan_tools.build_parser().parse_args(["lint", "--plan", str(p)]))
    assert not [m for m in [*issues, *warnings] if "PIN:" in m]


def test_source_task_without_edge(tmp_path):
    p = source_task_without_edge(tmp_path)
    issues = plan_tools.pin_lint(plan_tools.Plan.load(str(p)), tmp_path)
    assert issues == ["PIN: T3 changes src/b.py but does not depend on the pin task T1; add T1 --> T3 to the taskgraph"]
    assert issues[0].tasks == ("T3",)
    assert issues[0].scope == "task"


def test_transitive_dependency_counts(tmp_path):
    assert lint(tmp_path, {"T1": "tests/test_pin.py", "T2": "src/a.py", "T3": "src/c.py"},
                edges=[("T1", "T2"), ("T2", "T3")], pin="tests/test_pin.py") == []


def test_test_only_task_needs_no_edge(tmp_path):
    assert lint(tmp_path, {"T1": "tests/test_pin.py", "T4": "tests/test_x.py"}, pin="tests/test_pin.py") == []


def test_first_offending_file_in_owns_order(tmp_path):
    issues = lint(tmp_path, {"T1": "tests/test_pin.py", "T2": "tests/test_x.py, src/z.py, src/a.py"},
                  pin="tests/test_pin.py")
    assert len(issues) == 1 and issues[0].startswith("PIN: T2 changes src/z.py ")


def test_two_owners(tmp_path):
    issues = lint(tmp_path, {"T1": "tests/test_a.py", "T2": "tests/test_b.py"},
                  pin="tests/test_a.py, tests/test_b.py")
    assert issues == ["PIN: pin files are owned by T1, T2; one pin task owns them all"]
    assert issues[0].tasks == ("T1", "T2")


def test_unowned_missing_file(tmp_path):
    issues = lint(tmp_path, {"T1": "tests/test_x.py"}, pin="tests/test_gone.py")
    assert issues == ["PIN: tests/test_gone.py is a pin file but no task owns it and it does not exist"]
    assert issues[0].scope == "plan"


def test_unowned_existing_file(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_here.py").write_text("", encoding="utf-8")
    assert lint(tmp_path, {"T1": "src/a.py"}, pin="tests/test_here.py") == []


def test_lint_cli_prints_pin(tmp_path, capsys):
    p = source_task_without_edge(tmp_path)
    plan_tools.main(["lint", "--plan", str(p)])
    assert "PIN: T3 changes src/b.py" in capsys.readouterr().out


def plan_of(tmp_path, owns, edges=(), pin=None):
    return plan_tools.Plan.load(str(make_plan(tmp_path, owns, edges, pin)))


def test_directory_owner(tmp_path):
    owns = {"T1": "tests/", "T2": "src/a.py", "T3": "src/b.py"}
    issues = lint(tmp_path, owns, edges=[("T1", "T2")], pin="tests/test_a.py")
    assert issues == ["PIN: T3 changes src/b.py but does not depend on the pin task T1; add T1 --> T3 to the taskgraph"]
    assert issues[0].tasks == ("T3",)


def test_glob_owner(tmp_path):
    plan = plan_of(tmp_path, {"T1": "tests/**/*.py"}, pin="tests/unit/test_a.py")
    assert plan_tools.pin_owners(plan, ["tests/unit/test_a.py"]) == {"tests/unit/test_a.py": ["T1"]}


def test_pin_owners_without_owner(tmp_path):
    plan = plan_of(tmp_path, {"T1": "src/a.py"})
    assert plan_tools.pin_owners(plan, ["scripts/cmp.py"]) == {"scripts/cmp.py": []}


def test_one_owned_one_missing(tmp_path):
    issues = lint(tmp_path, {"T1": "tests/test_a.py", "T2": "src/a.py"}, edges=[("T1", "T2")],
                  pin="tests/test_a.py, tests/test_typo.py")
    assert issues == ["PIN: tests/test_typo.py is a pin file but no task owns it and it does not exist"]
    assert issues[0].tasks == ("T2",)
    assert issues[0].scope == "task"


def test_missing_pin_without_source_tasks_is_plan_scoped(tmp_path):
    issues = lint(tmp_path, {"T1": "tests/test_a.py"}, pin="tests/test_a.py, tests/test_typo.py")
    assert issues == ["PIN: tests/test_typo.py is a pin file but no task owns it and it does not exist"]
    assert issues[0].scope == "plan"


def test_pin_task_changes_source(tmp_path):
    issues = lint(tmp_path, {"T1": "tests/test_a.py, src/a.py"}, pin="tests/test_a.py")
    assert issues == ["PIN: T1 is the pin task but also changes src/a.py; move that change into a task that depends on T1"]
    assert issues[0].tasks == ("T1",)


def test_pin_task_may_own_comparison_script(tmp_path):
    assert lint(tmp_path, {"T1": "scripts/compare_old_new.py"}, pin="scripts/compare_old_new.py") == []


def consumes_plan(tmp_path, arrow):
    """T1 --> T2 <arrow> T3, where T3 consumes what T2 produces."""
    out = ["# Generated Plan", "**Pin:** tests/test_pin.py", "", "```mermaid", "%% taskgraph", "flowchart LR",
           "  T1 --> T2", f"  T2 {arrow} T3", "```", "",
           "### T1 pin", "**Owns:** tests/test_pin.py", "",
           "### T2 producer", "**Owns:** src/b.py", "**Produces:** b.f(x: int) -> int", "e.g. b.f(1) -> 2", "",
           "### T3 consumer", "**Owns:** src/c.py", "**Consumes:** b.f(x: int) -> int (T2)", ""]
    p = tmp_path / "plan.md"
    p.write_text("\n".join(out), encoding="utf-8")
    return plan_tools.pin_lint(plan_tools.Plan.load(str(p)), tmp_path)


def test_soft_consumes_path_does_not_count(tmp_path):
    issues = consumes_plan(tmp_path, "-->")
    assert issues == ["PIN: T3 reaches the pin task T1 only through edges dispatch may skip; add T1 --> T3 to the taskgraph"]
    assert issues[0].tasks == ("T3",)


def test_hard_edge_path_counts(tmp_path):
    assert consumes_plan(tmp_path, "-->|hard|") == []
