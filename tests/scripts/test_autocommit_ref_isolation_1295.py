"""#1295: run ids differ per checkout; `clean` and `apply` delete only the refs their own state records."""
import json
import os
import re
import subprocess
import sys
from datetime import date

import pytest

from test_autocommit import checkpoint
from helpers import SCRIPTS
from helpers.gitops import git, make_repo, run, write

sys.path.insert(0, str(SCRIPTS))
import autocommit  # noqa: E402


def clean_env():
    return {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


@pytest.fixture
def pair(tmp_path):
    a = make_repo(tmp_path)
    b = tmp_path / "b"
    r = subprocess.run(["git", "worktree", "add", "-q", str(b), "-b", "other"], cwd=a, capture_output=True,
                       text=True, env=clean_env())
    assert r.returncode == 0, r.stderr
    for repo, n in ((a, "a"), (b, "b")):
        write(repo, "src/a.py", f"v = '{n}'\n")
        write(repo, "tests/test_a.py", "def test_p():\n    assert 1\n")
    assert checkpoint(a, "T1").returncode == 0
    assert checkpoint(b, "T1").returncode == 0
    return a, b


def state(repo):
    return json.loads((repo / ".superlite" / "checkpoints.json").read_text())


def ref(repo, name):
    r = subprocess.run(["git", "rev-parse", "-q", "--verify", name], cwd=repo, capture_output=True, text=True)
    return r.stdout.strip() or None


def all_refs(repo):
    return git(repo, "for-each-ref", "--format=%(refname)", "refs/superlite").split()


def test_run_id_shape(make_repo_cwd):
    rid = autocommit.run_id("plan.md")
    assert re.fullmatch(r"plan-\d{8}-[0-9a-f]{8}", rid)
    assert rid.split("-")[1] == f"{date.today():%Y%m%d}"
    assert autocommit.run_id("plan.md") == rid
    assert autocommit.run_id("other/plan.md") != rid


@pytest.fixture
def make_repo_cwd(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.chdir(repo)
    return repo


def test_run_ids_differ_across_worktrees(pair):
    a, b = pair
    ra, rb = state(a)["run"], state(b)["run"]
    assert ra != rb
    assert ref(a, f"refs/superlite/{ra}/T1") == state(a)["entries"][0]["sha"]
    assert ref(a, f"refs/superlite/{rb}/T1") == state(b)["entries"][0]["sha"]


def test_apply_keeps_sibling_refs(pair):
    a, b = pair
    rb = state(b)["run"]
    before = (b / ".superlite" / "checkpoints.json").read_text()
    sha_b = state(b)["entries"][0]["sha"]
    r = run("autocommit", "apply", cwd=a)
    assert r.returncode == 0, r.stdout + r.stderr
    assert all_refs(a) == [f"refs/superlite/{rb}/T1"]
    assert not (a / ".superlite" / "checkpoints.json").exists()
    assert ref(a, f"refs/superlite/{rb}/T1") == sha_b
    assert (b / ".superlite" / "checkpoints.json").read_text() == before
    r = run("autocommit", "apply", cwd=b)
    assert r.returncode == 0, r.stdout + r.stderr
    assert all_refs(b) == []
    assert "v = 'b'" in git(b, "show", "HEAD:src/a.py")


def test_clean_keeps_foreign_sha_under_shared_old_run(pair):
    a, b = pair
    sa, sb = state(a), state(b)
    git(a, "update-ref", "-d", f"refs/superlite/{sa['run']}/T1")
    sa["run"] = "plan-20261116"
    (a / ".superlite" / "checkpoints.json").write_text(json.dumps(sa))
    git(a, "update-ref", "refs/superlite/plan-20261116/T1", sa["entries"][0]["sha"])
    git(a, "update-ref", "refs/superlite/plan-20261116/T2", sb["entries"][0]["sha"])
    r = run("autocommit", "clean", cwd=a)
    assert r.returncode == 0, r.stdout + r.stderr
    assert ref(a, "refs/superlite/plan-20261116/T1") is None
    assert ref(a, "refs/superlite/plan-20261116/T2") == sb["entries"][0]["sha"]


def test_clean_keeps_ref_a_sibling_overwrote(pair):
    a, b = pair
    sa, sb = state(a), state(b)
    name = f"refs/superlite/{sa['run']}/T1"
    git(a, "update-ref", name, sb["entries"][0]["sha"])
    r = run("autocommit", "clean", cwd=a)
    assert r.returncode == 0, r.stdout + r.stderr
    assert ref(a, name) == sb["entries"][0]["sha"]


@pytest.mark.parametrize("cmd", ["clean", "apply"])
def test_clean_keeps_other_tool_refs(pair, cmd):
    a, _ = pair
    sha = git(a, "rev-parse", "HEAD")
    git(a, "update-ref", "refs/superlite/golden/g", sha)
    git(a, "update-ref", "refs/superlite/remote/w/start", sha)
    r = run("autocommit", cmd, cwd=a)
    assert r.returncode == 0, r.stdout + r.stderr
    assert ref(a, "refs/superlite/golden/g") == sha
    assert ref(a, "refs/superlite/remote/w/start") == sha


def test_clean_without_state_deletes_no_ref(tmp_path):
    repo = make_repo(tmp_path)
    sha = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/superlite/plan-20261116/T1", sha)
    r = run("autocommit", "clean", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "checkpoints removed" in r.stdout
    assert ref(repo, "refs/superlite/plan-20261116/T1") == sha


def test_own_refs_cases(make_repo_cwd):
    repo = make_repo_cwd
    s1 = git(repo, "rev-parse", "HEAD")
    x = git(repo, "commit-tree", "-m", "x", "HEAD^{tree}")
    git(repo, "update-ref", "refs/superlite/plan-20261116/T1", s1)
    git(repo, "update-ref", "refs/superlite/plan-20261116/T2", x)
    git(repo, "update-ref", "refs/superlite/golden/g", s1)
    st = {"run": "plan-20261116", "entries": [{"task": "T1", "sha": s1}]}
    assert autocommit.own_refs(st) == [("refs/superlite/plan-20261116/T1", s1)]
    assert autocommit.own_refs({"entries": [{"task": "T1", "sha": s1}]}) == []
