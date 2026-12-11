import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from hook_cmd import hook_argv

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the tests put sh shims on PATH")

ROOT = Path(__file__).resolve().parents[2]
HOOK = hook_argv("final-review-check")
BASH = shutil.which("bash")
GIT = shutil.which("git")


def git(cwd, *a):
    # Ordinary fixtures use loose refs whatever ref format the machine defaults to; only the reftable test opts in.
    env = {k: v for k, v in os.environ.items() if k != "GIT_DEFAULT_REF_FORMAT"}
    subprocess.run([GIT, "-c", "init.defaultRefFormat=files", "-c", "user.name=t", "-c", "user.email=t@t", *a],
                   cwd=cwd, check=True, capture_output=True, env=env)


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
    r = subprocess.run([BASH, *HOOK], input="{}", capture_output=True, text=True, env=e)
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


def _repo_on_feat(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    commit_files(repo, ["base.txt"])
    git(repo, "switch", "-c", "feat")
    big(repo)
    return repo


def test_git_dir_outside_the_work_tree_asks_git(tmp_path, log):
    repo = _repo_on_feat(tmp_path)
    gd = tmp_path / "gd"
    (repo / ".git").rename(gd)   # no `.git` above the work tree: only GIT_DIR and GIT_WORK_TREE name it
    r, calls = run(repo, log, env={"GIT_DIR": str(gd), "GIT_WORK_TREE": str(repo)})
    assert json.loads(r.stdout)["decision"] == "block" and calls


def test_symlinked_head_asks_git(tmp_path, log):
    repo = _repo_on_feat(tmp_path)
    head = repo / ".git" / "HEAD"
    head.unlink()
    head.symlink_to("refs/heads/feat")   # the core.preferSymlinkRefs layout
    r, calls = run(repo, log)
    assert "Branch feat changes" in json.loads(r.stdout)["reason"] and calls


def test_branch_alias_asks_git(tmp_path, log):
    repo = _repo_on_feat(tmp_path)
    git(repo, "symbolic-ref", "refs/heads/alias", "refs/heads/feat")
    git(repo, "symbolic-ref", "HEAD", "refs/heads/alias")
    shown = subprocess.run([GIT, "symbolic-ref", "--short", "-q", "HEAD"], cwd=repo, capture_output=True,
                           text=True).stdout.strip()
    r, calls = run(repo, log)
    assert f"Branch {shown} changes" in json.loads(r.stdout)["reason"] and calls


def test_chained_origin_head_asks_git(clone, log):
    git(clone, "symbolic-ref", "refs/remotes/origin/current", "refs/remotes/origin/trunk")
    git(clone, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/current")
    git(clone, "switch", "-c", "current")
    big(clone)
    r, calls = run(clone, log)
    assert json.loads(r.stdout)["decision"] == "block" and calls


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs file modes that bind")
def test_unreadable_head_is_silent_on_stderr(clone, log):
    head = clone / ".git" / "HEAD"
    head.chmod(0)
    try:
        r, _ = run(clone, log)
    finally:
        head.chmod(0o644)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""


def test_submodule_reads_its_own_head(clone, log, tmp_path):
    parent = tmp_path / "p"
    parent.mkdir()
    git(parent, "init", "-b", "main")
    commit_files(parent, ["base.txt"])
    git(parent, "-c", "protocol.file.allow=always", "submodule", "add", str(tmp_path / "up"), "sub")
    sub = parent / "sub"
    r, calls = run(sub, log)
    assert r.stdout == "" and calls == []   # the submodule sits on trunk, its own default
    git(sub, "switch", "-c", "subfeat")
    big(sub)
    assert "Branch subfeat changes" in json.loads(run(sub, log)[0].stdout)["reason"]


@pytest.mark.parametrize("name", ["GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE"])
@pytest.mark.parametrize("empty", [False, True])
def test_each_git_override_alone_asks_git(tmp_path, log, name, empty):
    repo = _repo_on_feat(tmp_path)
    value = "" if empty else str(repo if name == "GIT_WORK_TREE" else repo / ".git")
    r, calls = run(repo, log, env={name: value})
    assert r.returncode == 0 and calls[:1] == ["rev-parse --is-inside-work-tree"]   # set at all, even empty: git decides
    if not empty:
        assert json.loads(r.stdout)["decision"] == "block"


def test_project_opened_through_a_symlink_to_a_subdirectory_is_reviewed(tmp_path, log):
    repo = _repo_on_feat(tmp_path)
    link = tmp_path / "elsewhere" / "link"
    link.parent.mkdir()
    link.symlink_to(repo / "src")
    r, _ = run(link, log)
    assert json.loads(r.stdout)["decision"] == "block"


def test_origin_head_target_that_is_no_valid_ref_name_asks_git(tmp_path, log):
    repo = _repo_on_feat(tmp_path)
    git(repo, "switch", "-c", "topic")
    commit_files(repo, ["extra.txt"])   # topic~1 is the tip of feat: a merge-base against it leaves nothing to review
    git(repo, "switch", "feat")
    (repo / ".git" / "refs" / "remotes" / "origin").mkdir(parents=True)
    (repo / ".git" / "refs" / "remotes" / "origin" / "HEAD").write_text("ref: refs/remotes/origin/topic~1\n")
    r, calls = run(repo, log)
    assert json.loads(r.stdout)["decision"] == "block" and calls   # git falls back to main


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs file modes that bind")
def test_unreadable_warned_file_on_the_default_branch_is_silent(tmp_path, log):
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    commit_files(repo, ["base.txt"])
    warned = repo / ".superlite" / "final-review-warned"
    warned.parent.mkdir()
    warned.write_text("feat\n")
    warned.chmod(0)
    try:
        r, _ = run(repo, log)
    finally:
        warned.chmod(0o644)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""


def test_fixtures_keep_loose_refs_under_a_reftable_default(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_DEFAULT_REF_FORMAT", "reftable")
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    assert (repo / ".git" / "HEAD").read_text().strip() == "ref: refs/heads/main"
