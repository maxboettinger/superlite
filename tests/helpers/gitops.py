"""Shared helpers: autocommit repositories."""

import os
from pathlib import Path
import shutil
import subprocess
import sys

from helpers import SCRIPTS, TESTS_SCRIPTS
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


from _fixtures import FIXTURES


# --- from test_autocommit.py ----------------------------------------------------------------------------------

HERE = TESTS_SCRIPTS

PLAN_FIX = FIXTURES / "run_plan"


def caller_git(k):
    return k.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_")) or k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")

ENV = {**{k: v for k, v in os.environ.items() if not caller_git(k)}, "SUPERLITE_SL": str(PLAN_FIX / "fake_sl"), "SL_TEST_PYTHON": sys.executable,
       "SUPERLITE_PROBE_RUN": str(PLAN_FIX / "no_such_probe.py"), "SUPERLITE_AUTOCOMMIT": "0"}


def run(script, *args, cwd, env=None):
    return subprocess.run([sys.executable, str(ENTRY), script, *args], capture_output=True,
                          text=True, cwd=cwd, env=env or ENV, encoding="utf-8")


def git(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")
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
