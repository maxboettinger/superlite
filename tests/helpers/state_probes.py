"""Shared helpers: the foreign-project state probes."""

import os
import pytest

from helpers.state_dirs import state


# --- from test_state_foreign_project_1221.py ------------------------------------------------------------------


def checkout(path):
    """A main checkout: a `.git` folder, as `git init` makes it."""
    (path / ".git").mkdir(parents=True)
    return path


def linked(path, common):
    """A linked worktree of the checkout whose git folder is `common`, as `git worktree add` writes its `.git` file."""
    path.mkdir(parents=True, exist_ok=True)
    (path / ".git").write_text(f"gitdir: {common}/worktrees/{path.name}\n")
    return path


def run_of(project):
    sd = project / ".superlite"
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "stable.json").write_text("{}\n")
    return sd


def outside_git(tmp_path):
    if state.git_root(tmp_path) is not None:
        pytest.skip("tmp_path lies inside a git checkout")


def _same(tmp_path):
    run = checkout(tmp_path / "run")
    (run / "src").mkdir()
    return run / "src", run_of(run)


def _linked_outside(tmp_path):
    run = checkout(tmp_path / "run")
    return linked(tmp_path / "wt", run / ".git"), run_of(run)


def _external_repo_tree(tmp_path):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    ext = checkout(tmp_path / "ext")
    return linked(sd / "repos" / "T1", ext / ".git"), sd


def _submodule(tmp_path):
    run = checkout(tmp_path / "run")
    sub = run / "sub"
    sub.mkdir()
    (sub / ".git").write_text("gitdir: ../.git/modules/sub\n")
    return sub, run_of(run)


def _remote_tree(tmp_path):
    tree = checkout(tmp_path / "tree")
    return tree, tree / ".superlite"


def _symlinked_run(tmp_path):
    run = checkout(tmp_path / "run")
    (run / "src").mkdir()
    link = tmp_path / "link"
    try:
        os.symlink(run, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("os.symlink unavailable")
    sd = run_of(run)
    return run / "src", link / ".superlite"


def _cwd_outside_git(tmp_path):
    outside_git(tmp_path)
    run = checkout(tmp_path / "run")
    (tmp_path / "plain").mkdir()
    return tmp_path / "plain", run_of(run)


def _state_outside_git(tmp_path):
    outside_git(tmp_path)
    return checkout(tmp_path / "other"), tmp_path / "plain" / ".superlite"


def _probe(tmp_path):
    """A probe folder outside git with its own `.superlite`, and a run's state folder in a checkout."""
    outside_git(tmp_path)
    run = checkout(tmp_path / "run")
    probe = tmp_path / "probe"
    (probe / ".superlite").mkdir(parents=True)
    return probe, run_of(run), run


def _cwd_holds_sd(tmp_path):
    outside_git(tmp_path)
    sd = tmp_path / "a" / ".superlite"
    sd.mkdir(parents=True)
    return tmp_path / "a", sd


def _own_symlinks_to_sd(tmp_path):
    outside_git(tmp_path)
    sd = tmp_path / "a" / ".superlite"
    sd.mkdir(parents=True)
    (tmp_path / "b").mkdir()
    try:
        os.symlink(sd, tmp_path / "b" / ".superlite", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("os.symlink unavailable")
    return tmp_path / "b", sd


def _own_is_a_file(tmp_path):
    outside_git(tmp_path)
    run = checkout(tmp_path / "run")
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / ".superlite").write_text("x\n")
    return tmp_path / "c", run_of(run)


def _own_is_home(tmp_path):
    outside_git(tmp_path)
    run = checkout(tmp_path / "run")
    (tmp_path / "d" / ".superlite").mkdir(parents=True)
    return tmp_path / "d", run_of(run), tmp_path / "d" / ".superlite"


def _nested_below(tmp_path):
    run = checkout(tmp_path / "run")
    return checkout(run / ".build" / "n"), run_of(run), run


def _nested_in_task_tree(tmp_path):
    run = checkout(tmp_path / "run")
    sd = run_of(run)
    t = linked(sd / "trees" / "T1", run / ".git")
    return checkout(t / ".build" / "n"), sd, run


def _old_submodule(tmp_path):
    run = checkout(tmp_path / "run")
    return checkout(run / "sub"), run_of(run), run

NESTED = [_nested_below, _nested_in_task_tree, _old_submodule]
