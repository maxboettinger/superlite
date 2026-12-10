"""autocommit.stage takes file names as literal pathspecs: a glob-like name stages only itself (#1557)."""
import sys

import pytest

from helpers import SCRIPTS
from helpers.gitops import git, make_repo, write

sys.path.insert(0, str(SCRIPTS))
import autocommit  # noqa: E402

GLOB = "tests/test_[s].py"
TWIN = "tests/test_s.py"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = make_repo(tmp_path)
    monkeypatch.chdir(r)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    return r


def tree_files(repo, rev):
    return {p for p in git(repo, "ls-tree", "-r", "-z", "--name-only", rev).split("\0") if p}


def commit_all(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "files")


def test_record_glob_name_stages_only_itself(repo):
    write(repo, GLOB, "glob = 1\n")
    write(repo, TWIN, "twin = 1\n")
    sha, _ = autocommit.record("T1", "glob", [GLOB], "plan.md")
    files = tree_files(repo, sha)
    assert GLOB in files
    assert TWIN not in files


def test_record_star_name_stages_only_itself(repo):
    write(repo, "src/*.py", "star = 1\n")
    write(repo, "src/a.py", "a = 1\n")
    sha, _ = autocommit.record("T1", "star", ["src/*.py"], "plan.md")
    files = tree_files(repo, sha)
    assert "src/*.py" in files
    assert "src/a.py" not in files


def test_record_removed_glob_name_leaves_twin_at_base(repo):
    write(repo, GLOB, "glob = 1\n")
    write(repo, TWIN, "twin = 1\n")
    commit_all(repo)
    base_twin = git(repo, "rev-parse", f"HEAD:{TWIN}")
    (repo / GLOB).unlink()
    write(repo, TWIN, "twin = 2\n")
    sha, _ = autocommit.record("T1", "drop glob", [GLOB], "plan.md")
    assert GLOB not in tree_files(repo, sha)
    assert git(repo, "rev-parse", f"{sha}:{TWIN}") == base_twin


def test_edited_since_ignores_the_twin(repo):
    write(repo, GLOB, "glob = 1\n")
    git(repo, "--literal-pathspecs", "add", "--", GLOB)
    git(repo, "commit", "-q", "-m", "glob only")
    write(repo, TWIN, "twin = 1\n")
    tree = git(repo, "rev-parse", "HEAD^{tree}")
    assert autocommit.edited_since(tree, [GLOB]) == []


def test_removed_directory_still_staged(repo):
    write(repo, "pkg/x.py", "x = 1\n")
    commit_all(repo)
    (repo / "pkg/x.py").unlink()
    (repo / "pkg").rmdir()
    sha, _ = autocommit.record("T1", "drop pkg", ["pkg"], "plan.md")
    assert "pkg/x.py" not in tree_files(repo, sha)
