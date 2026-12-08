"""#1508: worktree.other_checkout names the run's checkout when its state folder lies in another checkout of the same
repository than the cwd's (temp repositories only)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import worktree  # noqa: E402

ENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True, env=ENV).stdout


def init(path):
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.name", "t")
    git(path, "config", "user.email", "t@t")
    (path / "a.txt").write_text("one\n")
    git(path, "add", "a.txt")
    git(path, "commit", "-q", "-m", "init")
    return path


@pytest.fixture
def repo(tmp_path):
    main = init(tmp_path.resolve() / "main")
    wt = main / ".claude" / "worktrees" / "b1"
    git(main, "worktree", "add", "-q", "-b", "b1", str(wt))
    (main / ".superlite").mkdir()
    (wt / ".superlite").mkdir()
    return main, wt


def test_env_in_linked_worktree_from_main(repo):
    main, wt = repo
    got = worktree.other_checkout(main, None, {"SUPERLITE_STATE_DIR": str(wt / ".superlite")})
    assert got == wt.resolve()


def test_same_checkout_none(repo):
    _, wt = repo
    assert worktree.other_checkout(wt, None, {"SUPERLITE_STATE_DIR": str(wt / ".superlite")}) is None


def test_main_named_from_worktree(repo):
    main, wt = repo
    got = worktree.other_checkout(wt, str(main / ".superlite"), {"SUPERLITE_STATE_DIR": str(wt / ".superlite")})
    assert got == main.resolve()


def test_env_checked_even_with_local_plan(repo):
    main, wt = repo
    got = worktree.other_checkout(main, str(main / ".superlite"), {"SUPERLITE_STATE_DIR": str(wt / ".superlite")})
    assert got == wt.resolve()


def test_plan_in_other_checkout_refused(repo):
    main, wt = repo
    got = worktree.other_checkout(main, str(wt / ".superlite"), {"SUPERLITE_STATE_DIR": str(main / ".superlite")})
    assert got == wt.resolve()


def test_plan_file_folder_taken(repo):
    main, wt = repo
    plan = wt / "docs" / "plan.md"
    plan.parent.mkdir()
    plan.write_text("# plan\n")
    assert worktree.other_checkout(main, str(plan), {}) == wt.resolve()


def test_relative_plan_resolves_against_root(repo, monkeypatch):
    main, wt = repo
    monkeypatch.chdir(wt)
    monkeypatch.setenv("PWD", str(wt))
    got = worktree.other_checkout(main, ".superlite", {"SUPERLITE_STATE_DIR": str(main / ".superlite")})
    assert got is None


def test_other_repository_none(repo, tmp_path):
    main, _ = repo
    other = init(tmp_path.resolve() / "other")
    (other / ".superlite").mkdir()
    assert worktree.other_checkout(main, None, {"SUPERLITE_STATE_DIR": str(other / ".superlite")}) is None


def test_tree_below_superlite_never_compared(repo):
    _, wt = repo
    tree = wt / ".superlite" / "trees" / "T1"
    git(wt, "worktree", "add", "-q", "--detach", str(tree))
    assert worktree.other_checkout(tree, None, {"SUPERLITE_STATE_DIR": str(wt / ".superlite")}) is None
    mutant = wt / ".superlite" / "mutate" / "M"
    git(wt, "worktree", "add", "-q", "--detach", str(mutant))
    (mutant / ".superlite").mkdir()
    assert worktree.other_checkout(wt, None, {"SUPERLITE_STATE_DIR": str(mutant / ".superlite")}) is None


def test_no_state_none(repo):
    main, _ = repo
    assert worktree.other_checkout(main, None, {}) is None
    assert worktree.other_checkout(main, None, {"SUPERLITE_STATE_DIR": ""}) is None


def test_symlinked_paths_compare_resolved(repo, tmp_path):
    main, wt = repo
    link = tmp_path / "link"
    link.symlink_to(wt)
    real = worktree.other_checkout(main, None, {"SUPERLITE_STATE_DIR": str(wt / ".superlite")})
    via = worktree.other_checkout(main, None, {"SUPERLITE_STATE_DIR": str(link / ".superlite")})
    assert via == real == wt.resolve()
    assert worktree.other_checkout(wt, None, {"SUPERLITE_STATE_DIR": str(link / ".superlite")}) is None
