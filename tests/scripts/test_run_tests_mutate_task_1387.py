"""#1387: a mutation tree accepts --task and runs the task's **Tests:** cmd= in place."""
from __future__ import annotations

from test_plan_tools import make_plan  # noqa: E402
from test_run_tests_mutate_1178 import ROOT_TOOLS, go, project_state, repo, rt  # noqa: E402,F401

CMD = "echo ran > ran.txt"


def plan_with(x, owner_cmd=CMD, tasks=None):
    tasks = tasks or [{"id": "T1", "owns": "src/b.py", "tests": f"fast cmd={owner_cmd}" if owner_cmd else "fast"},
                      {"id": "T2", "owns": "src/a.py", "tests": "fast cmd=echo two > two.txt"}]
    return make_plan(x / "docs", tasks, name="p.md")


def test_mutation_task_examples(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T2", "owns": "tests/py/test_a.py", "tests": "fast cmd=uv run pytest tests/py"},
                                {"id": "T3", "owns": "tests/py/test_c.py", "tests": "fast cmd=echo c"},
                                {"id": "T4", "owns": "tests/py/test_d.py", "tests": "fast"}], name="p.md")
    assert rt.mutation_task(str(plan), ["tests/py/test_a.py"]) == "T2"
    assert rt.mutation_task(str(plan), ["tests/py/test_zzz.py"]) is None
    assert rt.mutation_task(str(plan), ["tests/py/test_a.py", "tests/py/test_c.py"]) is None
    assert rt.mutation_task(str(plan), ["tests/py/test_d.py"]) is None


def test_mutate_tree_runs_task_cmd(tmp_path):
    x, tree, _ = repo(tmp_path)
    plan = plan_with(x)
    cp = go(x, tree, plan, "--fast", "src/b.py", "--task", "T1")
    assert cp.returncode == 0, cp.err
    assert (tree / "ran.txt").exists()
    assert not (x / "ran.txt").exists()
    assert not (tree / ".superlite/trees").exists() and not (x / ".superlite/trees").exists()


def test_mutate_tree_task_keeps_state_in_tree(tmp_path):
    x, tree, _ = repo(tmp_path)
    plan = plan_with(x)
    before = project_state(x)
    cp = go(x, tree, plan, "--fast", "src/b.py", "--task", "T1")
    assert cp.returncode == 0, cp.err
    assert project_state(x) == before
    assert (tree / ".superlite/test-summary.json").is_file()


def test_mutate_tree_owner_task_implied(tmp_path):
    x, tree, _ = repo(tmp_path)
    plan = plan_with(x)
    cp = go(x, tree, plan, "--fast", "src/b.py")
    assert cp.returncode == 0, cp.err
    assert (tree / "ran.txt").exists()
    assert "run_tests: mutation tree: src/b.py belong to T1; runs its test command" in cp.err


def test_mutate_tree_task_refuses_tree_flags(tmp_path):
    x, tree, _ = repo(tmp_path)
    plan = plan_with(x)
    for flag, extra in (("--also", ["x"]), ("--record", []), ("--affected", [])):
        cp = go(x, tree, plan, "--task", "T1", flag, *extra)
        assert cp.returncode == 2, (flag, cp.err)
        assert f"run_tests: a mutation tree runs in place: drop {flag}" in cp.err


def test_mutate_tree_unowned_path_keeps_project_command(tmp_path):
    x, tree, _ = repo(tmp_path)
    plan = plan_with(x, tasks=[{"id": "T1", "owns": "src/zzz.py", "tests": f"fast cmd={CMD}"}])
    cp = go(x, tree, plan, "--fast", "src/b.py")
    assert cp.returncode == 0, cp.err
    assert not (tree / "ran.txt").exists()
    assert "belong to" not in cp.err


def test_docs_mutation_row_names_task():
    row = next(ln for ln in (ROOT_TOOLS).splitlines() if ln.startswith("| `run_tests` mutation tree"))
    assert "`--task Tn`" in row and "`cmd=`" in row
    assert "`--task` exits 2" not in row
