"""Shared helpers: the run-script runner and its fixture repository."""

import os
from pathlib import Path
import shutil
import subprocess
import sys

from helpers import SCRIPTS, TESTS_SCRIPTS
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


from _fixtures import FIXTURES


# --- from test_run_scripts.py ---------------------------------------------------------------------------------

HERE = TESTS_SCRIPTS

FIX = FIXTURES

PLAN_FIX = FIX / "run_plan"

ENV = {
    **os.environ,
    "SUPERLITE_SL": str(PLAN_FIX / "fake_sl"),     # D18: tools call each other via sl
    "SL_TEST_PYTHON": sys.executable,
    "SUPERLITE_AUTOCOMMIT": "1",                   # these tests assert real commits
    "SUPERLITE_PROBE_RUN": str(PLAN_FIX / "no_such_probe.py"),
}

OVERRIDES = ("SUPERLITE_SL", "SL_TEST_PYTHON", "SUPERLITE_AUTOCOMMIT", "SUPERLITE_PROBE_RUN")


def _env(env=None):
    """os.environ at call time (the per-test SUPERLITE_HOME) plus ENV's overrides, then what the caller changed."""
    base = {**os.environ, **{k: v for k, v in ENV.items() if k in OVERRIDES}}
    changed = {k: v for k, v in (env or {}).items() if ENV.get(k) != v or k in OVERRIDES}  # keys the caller set itself
    return {**base, **changed}


def run(script, *args, cwd=None, env=None):
    return subprocess.run([sys.executable, str(ENTRY), script, *map(str, args)],
                          capture_output=True, text=True, cwd=cwd, env=_env(env),
                          encoding="utf-8")


def plan_args():
    return ["--plan", str(PLAN_FIX / "plan.md")]


def ready(*extra):
    r = run("next_tasks", *plan_args(), *extra)
    assert r.returncode == 0, r.stderr
    return r.stdout.split()


def git(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                       encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def make_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "commit.gpgsign", "false")
    shutil.copy(PLAN_FIX / "plan.md", repo / "plan.md")
    (repo / "README.md").write_text("base\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    return repo


def write(repo, rel, text):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
