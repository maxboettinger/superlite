"""#1218: `sl corrections` commits and external-repository task commits end with the run's stored trailers."""
from __future__ import annotations

import subprocess
import sys

import pytest

from test_external_repo_cmd import ext, git, plan_file, shared_repo, tree_of
from test_plan_tools import PLAN_TOOLS

sys.path.insert(0, str(PLAN_TOOLS.parent))
import autocommit  # noqa: E402
import corrections  # noqa: E402

TRAILERS = ["Claude-Session: https://x/1", "Co-Authored-By: A <a@b.c>"]


@pytest.fixture(autouse=True)
def clean_git_env(monkeypatch):
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)


def message(repo, rev="HEAD"):
    """The commit's message, byte for byte."""
    raw = subprocess.run(["git", "-C", str(repo), "cat-file", "commit", rev], capture_output=True,
                         text=True, encoding="utf-8", check=True).stdout
    return raw.split("\n\n", 1)[1]


def test_corrections_commit_ends_with_stored_trailers(tmp_path):
    root = shared_repo(tmp_path)
    assert corrections.add(root, "Use uv")[0] == 0
    assert message(root) == "corrections: Use uv\n"
    autocommit.set_trailers(TRAILERS, root)
    assert corrections.add(root, "German UI strings")[0] == 0
    assert message(root) == "corrections: German UI strings\n\n" + "\n".join(TRAILERS) + "\n"


def external_commit(tmp_path, stored):
    shared = shared_repo(tmp_path)
    plan = plan_file(tmp_path, shared)
    proj = tmp_path / "proj"
    git(proj, "init", "-q")
    if stored:
        autocommit.set_trailers(stored, proj)
    autocommit.set_trailers(["Wrong: external checkout"], shared)  # not the run's checkout
    prepared = ext(plan, "T1")
    assert prepared.returncode == 0, prepared.stderr
    tree = tree_of(prepared)
    (tree / "src" / "helper.py").write_text("X = 2\n", encoding="utf-8")
    cp = ext(plan, "T1", "--commit")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    return message(tree)


def test_external_commit_ends_with_the_runs_trailers(tmp_path):
    assert external_commit(tmp_path, TRAILERS) == "shared helper (T1)\n\n" + "\n".join(TRAILERS) + "\n"


def test_external_commit_without_stored_trailers(tmp_path):
    assert external_commit(tmp_path, []) == "shared helper (T1)\n"
