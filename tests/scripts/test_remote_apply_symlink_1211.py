# tests/scripts/test_remote_apply_symlink_1211.py
import os, shutil, sys
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import remote_apply as ra  # noqa: E402
from test_remote_apply import git, put  # noqa: E402


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"; r.mkdir()
    git(r, "init", "-q")
    for f in ("a.py", "c.py", "tool", "pkg/x.py", "pkg/sub/y.py"):
        put(r, f, "base\n")
    git(r, "add", "-A"); git(r, "commit", "-qm", "base")
    return r


def _pkg_becomes_file(repo):
    start = git(repo, "rev-parse", "HEAD")
    put(repo, "a.py", "stop-a\n")
    shutil.rmtree(repo / "pkg"); put(repo, "pkg", "now a file\n")
    stop = ra.snapshot(str(repo), "refs/x/stop")
    (repo / "pkg").unlink(); git(repo, "reset", "-q", "--hard", start)
    return start, stop


def test_file_becomes_symlink_after_another_write(repo):
    start = git(repo, "rev-parse", "HEAD")
    put(repo, "a.py", "stop-a\n")
    (repo / "c.py").unlink(); os.symlink("a.py", repo / "c.py")
    stop = ra.snapshot(str(repo), "refs/x/stop")
    (repo / "c.py").unlink(); git(repo, "reset", "-q", "--hard", start)
    assert (repo / "c.py").is_file() and not (repo / "c.py").is_symlink()
    r = ra.apply(str(repo), start, stop, None)
    assert r == {"applied": ["a.py", "c.py"], "skipped": [], "conflicts": []}
    assert (repo / "a.py").read_text() == "stop-a\n"
    assert (repo / "c.py").is_symlink() and os.readlink(repo / "c.py") == "a.py"


def test_folder_becomes_file(repo):
    start, stop = _pkg_becomes_file(repo)
    r = ra.apply(str(repo), start, stop, None)
    assert r == {"applied": ["a.py", "pkg", "pkg/sub/y.py", "pkg/x.py"], "skipped": [], "conflicts": []}
    assert (repo / "pkg").is_file() and (repo / "pkg").read_text() == "now a file\n"
    assert (repo / "a.py").read_text() == "stop-a\n"


def test_folder_holding_an_untracked_file_is_conflict(repo):
    start, stop = _pkg_becomes_file(repo)
    put(repo, "pkg/local.txt", "mine\n")
    r = ra.apply(str(repo), start, stop, None)
    assert r == {"applied": [], "skipped": [], "conflicts": ["pkg"]}
    assert (repo / "a.py").read_text() == "base\n"
    assert (repo / "pkg/x.py").read_text() == "base\n" and (repo / "pkg/local.txt").read_text() == "mine\n"


def test_untracked_file_where_a_folder_goes_is_conflict(repo):
    start = git(repo, "rev-parse", "HEAD")
    put(repo, "a.py", "stop-a\n"); put(repo, "lib/m.py", "m\n")
    stop = ra.snapshot(str(repo), "refs/x/stop")
    git(repo, "reset", "-q", "--hard", start); shutil.rmtree(repo / "lib")
    put(repo, "lib", "local file\n")
    r = ra.apply(str(repo), start, stop, None)
    assert r == {"applied": [], "skipped": [], "conflicts": ["lib/m.py"]}
    assert (repo / "a.py").read_text() == "base\n" and (repo / "lib").read_text() == "local file\n"


def test_tracked_file_becomes_folder(repo):
    start = git(repo, "rev-parse", "HEAD")
    (repo / "tool").unlink(); put(repo, "tool/run.py", "run\n")
    stop = ra.snapshot(str(repo), "refs/x/stop")
    shutil.rmtree(repo / "tool"); git(repo, "reset", "-q", "--hard", start)
    r = ra.apply(str(repo), start, stop, None)
    assert r == {"applied": ["tool", "tool/run.py"], "skipped": [], "conflicts": []}
    assert (repo / "tool/run.py").read_text() == "run\n"


def test_dangling_symlink_where_a_folder_goes_is_conflict(repo):
    start = git(repo, "rev-parse", "HEAD")
    put(repo, "a.py", "stop-a\n"); put(repo, "lib/m.py", "m\n")
    stop = ra.snapshot(str(repo), "refs/x/stop")
    git(repo, "reset", "-q", "--hard", start); shutil.rmtree(repo / "lib")
    os.symlink("nowhere", repo / "lib")
    r = ra.apply(str(repo), start, stop, None)
    assert r == {"applied": [], "skipped": [], "conflicts": ["lib/m.py"]}
    assert (repo / "a.py").read_text() == "base\n" and os.readlink(repo / "lib") == "nowhere"


@pytest.mark.parametrize("copied", ["lib\n", "changed\n"])
def test_symlinked_folder_becomes_real_folder(repo, copied):
    put(repo, "lib/m.py", "lib\n"); os.symlink("lib", repo / "vendor")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "link")
    start = git(repo, "rev-parse", "HEAD")
    (repo / "vendor").unlink(); put(repo, "vendor/m.py", copied)
    stop = ra.snapshot(str(repo), "refs/x/stop")
    shutil.rmtree(repo / "vendor"); git(repo, "reset", "-q", "--hard", start)
    r = ra.apply(str(repo), start, stop, None)
    assert r == {"applied": ["vendor", "vendor/m.py"], "skipped": [], "conflicts": []}
    assert not (repo / "vendor").is_symlink() and (repo / "vendor/m.py").read_text() == copied
    assert (repo / "lib/m.py").read_text() == "lib\n"


def test_second_apply_of_folder_becomes_symlink_keeps_the_target(repo):
    start = git(repo, "rev-parse", "HEAD")
    os.rename(repo / "pkg", repo / "moved"); os.symlink("moved", repo / "pkg")
    stop = ra.snapshot(str(repo), "refs/x/stop")
    (repo / "pkg").unlink(); shutil.rmtree(repo / "moved"); git(repo, "reset", "-q", "--hard", start)
    first = ra.apply(str(repo), start, stop, None)
    assert first["conflicts"] == [] and os.readlink(repo / "pkg") == "moved"
    assert ra.apply(str(repo), start, stop, None) == first
    assert (repo / "moved/x.py").read_text() == "base\n" and (repo / "moved/sub/y.py").read_text() == "base\n"


def test_new_file_under_a_symlinked_folder_whose_deletion_is_skipped_is_conflict(repo):
    put(repo, "lib/m.py", "lib\n"); os.symlink("lib", repo / "vendor")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "link")
    start = git(repo, "rev-parse", "HEAD")
    (repo / "vendor").unlink(); put(repo, "vendor/n.py", "new\n")
    stop = ra.snapshot(str(repo), "refs/x/stop")
    shutil.rmtree(repo / "vendor"); git(repo, "reset", "-q", "--hard", start)
    r = ra.apply(str(repo), start, stop, ["vendor/n.py"])
    assert r == {"applied": [], "skipped": ["vendor"], "conflicts": ["vendor/n.py"]}
    assert not (repo / "lib/n.py").exists() and os.readlink(repo / "vendor") == "lib"


def test_folder_becomes_file_behind_a_symlinked_parent_is_conflict(repo):
    put(repo, "a/b/f", "f\n")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "nested")
    start = git(repo, "rev-parse", "HEAD")
    put(repo, "a.py", "stop-a\n")
    shutil.rmtree(repo / "a/b"); put(repo, "a/b", "now a file\n")
    stop = ra.snapshot(str(repo), "refs/x/stop")
    (repo / "a/b").unlink(); git(repo, "reset", "-q", "--hard", start)
    os.rename(repo / "a", repo / "real"); os.symlink("real", repo / "a")
    r = ra.apply(str(repo), start, stop, None)
    assert r == {"applied": [], "skipped": [], "conflicts": ["a/b"]}
    assert (repo / "a.py").read_text() == "base\n" and os.readlink(repo / "a") == "real"
    assert (repo / "real/b/f").read_text() == "f\n"


def test_new_file_under_a_deleted_symlink_behind_a_local_symlinked_parent_is_conflict(repo):
    ext = repo.parent / "ext"; ext.mkdir()
    os.symlink(str(ext), repo / "a_l_tmp"); os.makedirs(repo / "a"); os.rename(repo / "a_l_tmp", repo / "a/l")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "link")
    start = git(repo, "rev-parse", "HEAD")
    (repo / "a/l").unlink(); put(repo, "a/l/x", "new\n")
    stop = ra.snapshot(str(repo), "refs/x/stop")
    shutil.rmtree(repo / "a/l"); git(repo, "reset", "-q", "--hard", start)
    os.rename(repo / "a", repo / "real"); os.symlink("real", repo / "a")
    r = ra.apply(str(repo), start, stop, None)
    assert r["applied"] == [] and r["conflicts"] == ["a/l/x"]
    assert not (ext / "x").exists() and os.readlink(repo / "real/l") == str(ext)
