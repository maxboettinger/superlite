"""#1381: `sl worktree scratch --help` shows `-- COMMAND...` and SUPERLITE_RUN_ROOT; `worktree ensure` leaves the run folder's .superlite/ in place."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
SL = SCRIPTS / "sl"
sys.path.insert(0, str(SCRIPTS))

import worktree  # noqa: E402


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout


def cli(*args, cwd=None):
    return subprocess.run(["bash", str(SL), "worktree", *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", cwd=cwd)


@pytest.fixture
def repo(tmp_path):
    path = tmp_path.resolve() / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.name", "t")
    git(path, "config", "user.email", "t@t")
    (path / "a.txt").write_text("one\n", encoding="utf-8")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "init")
    return path


def test_scratch_help_names_the_command_and_run_root():
    r = cli("scratch", "--help")
    assert r.returncode == 0
    assert "usage: worktree scratch [--rev REV] [--repo DIR] -- COMMAND..." in r.stdout
    assert "SUPERLITE_RUN_ROOT" in r.stdout and "SUPERLITE_SCRATCH_TREE" in r.stdout
    assert "--repo DIR" in r.stdout
    assert worktree.SCRATCH_HELP.split()[0] in r.stdout


def test_scratch_help_before_the_command_runs_nothing(tmp_path):
    marker = tmp_path / "ran"
    r = cli("scratch", "--help", "--", f"touch {marker}")
    assert r.returncode == 0
    assert "-- COMMAND..." in r.stdout
    assert not marker.exists()


def test_scratch_help_options_name_the_repo_argument_dir():
    r = cli("scratch", "--help")
    assert "\n  --repo DIR" in r.stdout  # the options list; the usage line alone also holds "--repo DIR"


def test_ensure_makes_an_ignored_run_folder(repo):
    r = cli("ensure", "x", "--repo", repo)
    assert r.returncode == 0
    wt = repo / ".claude/worktrees/superlite-x"
    assert r.stdout.splitlines() == [wt.as_posix()]
    assert (wt / ".superlite").is_dir()
    (wt / ".superlite" / "progress.md").write_text("- start abc\n", encoding="utf-8")  # the SDD Setup step
    assert git(wt, "status", "--porcelain") == ""
    assert (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines().count(".superlite/") == 1


def test_ensure_keeps_an_existing_run_folder(repo):
    wt = Path(cli("ensure", "x", "--repo", repo).stdout.strip())
    led = wt / ".superlite" / "progress.md"
    led.write_text("- start abc\n", encoding="utf-8")
    r = cli("ensure", "x", "--repo", repo)  # state exists
    assert r.returncode == 0 and r.stdout.strip() == wt.as_posix()
    r = cli("ensure", "y", cwd=wt)  # state linked
    assert r.returncode == 0 and r.stdout.strip() == wt.as_posix()
    assert led.read_text(encoding="utf-8") == "- start abc\n"
    assert (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines().count(".superlite/") == 1


def test_ensure_from_a_linked_worktree_makes_its_folder(repo, tmp_path):
    other = tmp_path.resolve() / "other"
    git(repo, "worktree", "add", "-q", "-b", "feat", str(other))
    r = cli("ensure", "x", cwd=other)
    assert r.returncode == 0 and r.stdout.strip() == other.as_posix()
    assert (other / ".superlite").is_dir()
    assert not (repo / ".claude" / "worktrees").exists()


def test_ensure_no_repo_makes_nothing(tmp_path):
    plain = tmp_path.resolve() / "plain"
    plain.mkdir()
    r = cli("ensure", "x", "--repo", plain)
    assert r.returncode == 0 and r.stdout.strip() == plain.as_posix()
    assert not (plain / ".superlite").exists()


def test_ensure_in_a_task_tree_makes_no_folder(repo):
    tree = repo / ".superlite" / "trees" / "T1"
    git(repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
    r = cli("ensure", "x", cwd=tree)
    assert r.returncode == 0 and r.stdout.strip() == tree.as_posix()
    assert not (tree / ".superlite").exists()


def test_ensure_with_a_file_at_superlite_warns(repo):
    wt = Path(cli("ensure", "x", "--repo", repo).stdout.strip())
    (wt / ".superlite").rmdir()
    (wt / ".superlite").write_text("not a folder\n", encoding="utf-8")
    r = cli("ensure", "x", "--repo", repo)
    assert r.returncode == 0
    assert r.stdout.splitlines() == [wt.as_posix()]
    assert f"worktree: cannot make {wt.as_posix()}/.superlite: " in r.stderr


def test_make_run_folder_is_idempotent(repo):
    sd = worktree.make_run_folder(repo)
    assert sd == repo / ".superlite" and sd.is_dir()
    assert worktree.make_run_folder(repo) == sd
    assert (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines().count(".superlite/") == 1


def test_tools_row_names_the_run_folder_and_scratch_help():
    row = next(ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if ln.startswith("| `worktree` |"))
    assert "leaves the run's state folder `<run folder>/.superlite/` in place" in row
    assert "`worktree: cannot make <path>/.superlite: <reason>`" in row
    assert "`worktree scratch --help` prints that usage line and names the variables COMMAND sees (#1381)." in row
