"""#1324: a task, worker or mutation tree, is never another open run."""
from __future__ import annotations

import sys

from test_owns_overlap_493 import add_plan, add_wt, backlog, git, repo
from test_owns_overlap_lint_493 import TWO, overlap
from test_plan_tools import SCRIPTS, pt

sys.path.insert(0, str(SCRIPTS))
import worktree  # noqa: E402


def add_tree(run, rel):
    """A detached tree at `run/.superlite/<rel>` whose `.superlite` links to the run's, as trees.py makes it."""
    tree = run / ".superlite" / rel
    git(run, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
    (tree / ".superlite").symlink_to(run / ".superlite", target_is_directory=True)
    return tree


def test_own_task_tree_not_an_open_run(tmp_path):
    mine = add_wt(repo(tmp_path), "mine", owns="src/x.py")
    add_tree(mine, "trees/T2")
    assert worktree.open_runs(mine, here=mine) == []


def test_main_task_tree_not_a_second_run(tmp_path):
    main = repo(tmp_path)
    mine = add_wt(main, "mine")
    add_plan(main, "a.py")
    add_tree(main, "trees/T1")
    assert worktree.open_runs(mine, here=mine) == [{"label": "main", "path": main.as_posix(), "files": ["a.py"]}]


def test_mutate_tree_skipped(tmp_path):
    mine = add_wt(repo(tmp_path), "mine", owns="src/x.py")
    add_tree(mine, "mutate/m1")
    assert worktree.open_runs(mine, here=mine) == []


def test_main_run_still_sees_claude_worktrees(tmp_path):
    main = repo(tmp_path)
    add_plan(main, "a.py")
    lead = add_wt(main, "lead", owns="src/x.py")
    assert worktree.open_runs(main, here=main) == [{"label": "superlite/lead", "path": lead.resolve().as_posix(), "files": ["src/x.py"]}]


def test_worker_tree_below_superlite_skipped(tmp_path):
    mine = add_wt(repo(tmp_path), "mine")
    wt = mine / ".superlite" / "trees" / "worker-W1"
    git(mine, "worktree", "add", "-q", "--detach", str(wt), "HEAD")
    add_plan(wt, "src/x.py")
    assert worktree.open_runs(mine, here=mine) == []


def test_from_task_tree_owner_not_listed(tmp_path):
    mine = add_wt(repo(tmp_path), "mine", owns="src/x.py")
    tree = add_tree(mine, "trees/T2")
    assert worktree.open_runs(tree, here=tree) == []


def test_batch_on_a_tree_skipped(tmp_path):
    main = repo(tmp_path)
    mine = add_wt(main, "mine")
    theirs = add_wt(main, "theirs")
    (theirs / ".superlite").mkdir()
    tree = add_tree(theirs, "trees/T1")
    backlog(main,
            {"id": "B1", "state": "running", "worktree": str(tree), "files": ["src/y.py"]})
    assert worktree.open_runs(mine, here=mine) == []


def test_lint_prints_no_overlap_for_own_tree(tmp_path):
    mine = add_wt(repo(tmp_path), "mine", owns="src/x.py")
    plan = mine / "docs" / "plan.md"
    plan.write_text(TWO, encoding="utf-8")
    add_tree(mine, "trees/T2")
    out = pt("lint", "--plan", plan).out
    assert overlap(out) == [], out
