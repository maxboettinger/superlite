"""#1508: a task tree run refuses when the run's state folder lies in another checkout of the same repository than
the cwd's, so a lead's task tree is never made in the main checkout."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
RUN_TESTS = SCRIPTS / "run_tests.py"
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_plan_tools import make_plan  # noqa: E402

OUT = "Executed 2 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds"
DROP = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_STATE_DIR")


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in DROP and not k.startswith("SUPERLITE_FLEET_")}
    env.update(PYTHONIOENCODING="utf-8", **extra)
    return env


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                   capture_output=True, env=clean_env())


def swift(folder):
    cmd = f'{sys.executable} -c "print(\'{OUT}\')"'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "test-cmd.json").write_text(
        json.dumps({"language": "swift", "test": cmd, "test_file": cmd, "isolate": True}), encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    main = tmp_path.resolve() / "main"
    (main / "src").mkdir(parents=True)
    (main / "src" / "a.c").write_text("a", encoding="utf-8")
    (main / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    git(main, "init", "-q", "-b", "main")
    git(main, "add", "-A")
    git(main, "commit", "-q", "-m", "init")
    wt = main / ".claude" / "worktrees" / "b1"
    git(main, "worktree", "add", "-q", "-b", "b1", str(wt))
    swift(main / ".superlite")
    swift(wt / ".superlite")
    plan = make_plan(wt / ".superlite", [{"id": "T1", "owns": "src/a.c"}], name="p.md")
    return main, wt, plan, tmp_path.resolve() / "home"


def rt(cwd, home, state, *args):
    cp = subprocess.run([sys.executable, str(RUN_TESTS), *map(str, args)], cwd=cwd, capture_output=True, text=True,
                        env=clean_env(SUPERLITE_HOME=str(home), SUPERLITE_STATE_DIR=str(state)), timeout=120)
    cp.both = cp.stdout + cp.stderr
    return cp


def test_task_tree_refused_from_other_checkout(repo):
    main, wt, _, home = repo
    cp = rt(main, home, wt / ".superlite", "--fast", "src/a.c", "--task", "T1")
    assert cp.returncode == 2, cp.both
    assert f"sl -C {wt} run_tests" in cp.stderr
    assert "--plan" in cp.stderr
    assert not (main / ".superlite" / "trees" / "T1").exists()


def test_task_tree_in_own_checkout_runs(repo):
    _, wt, plan, home = repo
    cp = rt(wt, home, wt / ".superlite", "--fast", "src/a.c", "--task", "T1", "--plan", plan)
    assert "another checkout" not in cp.stderr
    assert cp.returncode == 0, cp.both
    assert (wt / ".superlite" / "trees" / "T1").is_dir()


def test_plain_run_not_refused(repo):
    main, wt, _, home = repo
    cp = rt(main, home, wt / ".superlite", "--fast", "src/a.c")
    assert "another checkout" not in cp.stderr
    assert cp.returncode == 0, cp.both


def test_local_plan_with_foreign_env_refused(repo):
    main, wt, _, home = repo
    cp = rt(main, home, wt / ".superlite", "--fast", "src/a.c", "--task", "T1", "--plan", ".superlite")
    assert cp.returncode == 2, cp.both
    assert f"sl -C {wt} run_tests" in cp.stderr
    assert not (main / ".superlite" / "trees" / "T1").exists()


def test_refusal_keeps_trees_and_claims(repo):
    main, wt, _, home = repo
    (main / ".superlite" / "trees" / "T2").mkdir(parents=True)
    (wt / ".superlite" / "progress.md").write_text("- commit T2 5e9dd8b464 x\n", encoding="utf-8")
    cp = rt(main, home, wt / ".superlite", "--fast", "src/a.c", "--task", "T1", "--also", "x.py")
    assert cp.returncode == 2, cp.both
    assert (main / ".superlite" / "trees" / "T2").is_dir()
    for ledger in (main / ".superlite" / "progress.md", wt / ".superlite" / "progress.md"):
        assert "also commits" not in (ledger.read_text(encoding="utf-8") if ledger.exists() else "")


def test_affected_worker_run_refused_from_other_checkout(repo):
    main, wt, _, home = repo
    cmd = f'{sys.executable} -c "print(\'{OUT}\')"'  # a shell stack: --affected selects the changed pytest file
    (main / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "shell", "test": cmd, "test_file": cmd, "isolate": True}), encoding="utf-8")
    (main / "tests").mkdir()
    (main / "tests" / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    cp = rt(main, home, wt / ".superlite", "--affected", "--files", "tests/test_a.py", "--worker", "R1")
    assert cp.returncode == 2, cp.both
    assert f"sl -C {wt} run_tests" in cp.stderr
    assert not (main / ".superlite" / "trees" / "worker-R1").exists()
