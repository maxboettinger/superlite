"""#1509 fixes F-T1-1 and F-T1-2: a project below the Git checkout root records its suite time and sees dirty
siblings outside the project; a run with no base commit still writes suite_time into the summary."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
DROP = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_STATE_DIR")


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in DROP and not k.startswith("SUPERLITE_FLEET_")}
    env.update(PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", **extra)
    return env


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                          capture_output=True, text=True, env=clean_env()).stdout


def make_repo(tmp_path, branch="main", sub=""):
    root = tmp_path.resolve() / "repo"
    project = root / sub if sub else root
    (project / "tests").mkdir(parents=True)
    (project / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    (root / ".gitignore").write_text(".superlite/\n__pycache__/\n.pytest_cache/\n", encoding="utf-8")
    git(root, "init", "-q", "-b", branch)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    return root, project, tmp_path.resolve() / "home"


def rt(cwd, home, *args):
    cp = subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), *map(str, args)], cwd=cwd,
                        capture_output=True, text=True, env=clean_env(SUPERLITE_HOME=str(home)), timeout=120)
    cp.both = cp.stdout + cp.stderr
    return cp


def rows(home):
    p = home / "suite-times.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_nested_project_records_clean_checkout(tmp_path):
    root, project, home = make_repo(tmp_path, sub="proj")
    cp = rt(project, home, "--full")
    assert cp.returncode == 0, cp.both
    assert "run_tests: suite time" in cp.stderr, cp.both
    (row,) = rows(home)
    assert Path(row["repo"]) == (root / ".git").resolve()
    assert row["commit"] == git(root, "rev-parse", "HEAD").strip()


def test_nested_project_dirty_sibling_not_recorded(tmp_path):
    root, project, home = make_repo(tmp_path, sub="proj")
    (root / "other.txt").write_text("x", encoding="utf-8")
    cp = rt(project, home, "--full")
    assert cp.returncode == 0, cp.both
    assert "run_tests: suite time" in cp.stderr, cp.both
    assert rows(home) == []


def test_no_base_commit_summary_has_suite_time(tmp_path):
    root, project, home = make_repo(tmp_path, branch="work")
    cp = rt(project, home, "--full")
    assert cp.returncode == 0, cp.both
    assert "no base commit" in cp.stderr, cp.both
    s = json.loads((project / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    st = s["suite_time"]
    assert st["seconds"] > 0
    assert st["base_seconds"] is None and st["base_commit"] is None and st["percent"] is None
