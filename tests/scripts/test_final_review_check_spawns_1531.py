import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "hooks" / "final-review-check"
BASH = shutil.which("bash")
GIT = shutil.which("git")


def git(cwd, *a):
    subprocess.run([GIT, "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, check=True, capture_output=True)


def commit_files(cwd, names):
    for n in names:
        p = Path(cwd) / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n")
    git(cwd, "add", "-A")
    git(cwd, "commit", "-m", "c")


def big(cwd):
    commit_files(cwd, [f"src/f{i}.py" for i in range(6)])


@pytest.fixture
def log(tmp_path):
    """A `git` first on PATH that logs each call to git.log, then runs the real git."""
    (tmp_path / "shim").mkdir()
    g = tmp_path / "shim" / "git"
    g.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{tmp_path / "git.log"}"\nexec "{GIT}" "$@"\n')
    g.chmod(0o755)
    return tmp_path / "git.log"


@pytest.fixture
def clone(tmp_path):
    up = tmp_path / "up"
    up.mkdir()
    git(up, "init", "-b", "trunk")
    commit_files(up, ["base.txt"])
    git(tmp_path, "clone", str(up), str(tmp_path / "cl"))
    return tmp_path / "cl"


def run(proj, log, env=None):
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("SUPERLITE_", "GIT_")) and k not in ("CLAUDE_PLUGIN_ROOT", "CLAUDE_CODE_ENTRYPOINT")}
    e.update({"CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_HOME": str(log.parent / "home"),
              "PATH": f"{log.parent / 'shim'}{os.pathsep}{os.environ['PATH']}", **(env or {})})
    log.unlink(missing_ok=True)
    r = subprocess.run([BASH, str(HOOK)], input="{}", capture_output=True, text=True, env=e)
    return r, (log.read_text().splitlines() if log.exists() else [])


def test_default_branch_spawns_no_git(clone, log):
    r, calls = run(clone, log)
    assert r.returncode == 0 and r.stdout == "" and calls == []


def test_warned_branch_spawns_no_git(clone, log):
    git(clone, "switch", "-c", "feat")
    big(clone)
    assert json.loads(run(clone, log)[0].stdout)["decision"] == "block"
    r, calls = run(clone, log)
    assert r.stdout == "" and calls == []


def test_warned_branch_without_origin_head_spawns_no_git(tmp_path, log):
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    commit_files(repo, ["base.txt"])
    git(repo, "switch", "-c", "feat")
    big(repo)
    assert json.loads(run(repo, log)[0].stdout)["decision"] == "block"
    r, calls = run(repo, log)
    assert r.stdout == "" and calls == []


def test_detached_head_spawns_no_git(clone, log):
    git(clone, "checkout", "--detach")
    r, calls = run(clone, log)
    assert r.stdout == "" and calls == []


def test_linked_worktree_reads_its_own_head_and_the_common_origin_head(clone, log, tmp_path):
    wt = tmp_path / "wt"
    git(clone, "worktree", "add", "-b", "side", str(wt))
    big(wt)
    assert "Branch side changes 6 files" in json.loads(run(wt, log)[0].stdout)["reason"]
    git(clone, "switch", "-c", "other")   # frees trunk for the worktree
    git(wt, "switch", "trunk")
    r, calls = run(wt, log)
    assert r.stdout == "" and calls == []


def test_reftable_repo_asks_git(tmp_path, log):
    repo = tmp_path / "rt"
    repo.mkdir()
    if subprocess.run([GIT, "init", "--ref-format=reftable", "-b", "main"], cwd=repo, capture_output=True).returncode:
        pytest.skip("git without reftable support")
    commit_files(repo, ["base.txt"])
    r, calls = run(repo, log)
    assert r.stdout == "" and calls   # HEAD holds the `.invalid` stub there: git names the branch
    git(repo, "switch", "-c", "feat")
    big(repo)
    assert "Branch feat changes" in json.loads(run(repo, log)[0].stdout)["reason"]


def test_git_dir_env_asks_git(clone, log):
    git(clone, "switch", "-c", "feat")
    big(clone)
    r, calls = run(clone, log, env={"GIT_DIR": str(clone / ".git")})
    assert json.loads(r.stdout)["decision"] == "block" and calls
