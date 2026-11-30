"""sl mutate: a package-reviewer's throwaway tree, made and removed with one command each (#1178)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
REL = ".superlite/mutate/rev-T1"


def env():
    return {k: v for k, v in os.environ.items() if k not in GIT_VARS}


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], env=env(), capture_output=True, text=True, check=True).stdout.strip()


def sl_mutate(cwd, *args):
    return subprocess.run([sys.executable, str(SCRIPTS / "mutate.py"), *args], cwd=cwd, env=env(),
                          capture_output=True, text=True, encoding="utf-8", timeout=60)


def worktrees(x):
    return [Path(ln[len("worktree "):]).resolve() for ln in git(x, "worktree", "list", "--porcelain").splitlines()
            if ln.startswith("worktree ")]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for var in GIT_VARS:
        monkeypatch.delenv(var, raising=False)
    x = (tmp_path / "X").resolve()
    (x / "src").mkdir(parents=True)
    git(x, "init", "-q")
    git(x, "config", "user.name", "t")
    git(x, "config", "user.email", "t@example.invalid")
    shas = []
    for n in (1, 2):
        (x / "src" / "a.py").write_text(f"x = {n}\n", encoding="utf-8")
        git(x, "add", "src/a.py")
        git(x, "commit", "-q", "-m", f"c{n}")
        shas.append(git(x, "rev-parse", "HEAD"))
    return x, shas


@pytest.fixture
def started(repo):
    x, shas = repo
    cp = sl_mutate(x, "start", shas[0], "--name", "rev-T1")
    assert cp.returncode == 0, cp.stderr
    return x, x / REL


def test_tree_of(tmp_path):
    import mutate
    p = (tmp_path / "p").resolve()
    tree = p / ".superlite" / "mutate" / "rev-T1"
    nested = tree / ".superlite" / "trees" / "worker-W3"
    for d in (p / ".git", p / "src", tree / "src", nested):
        d.mkdir(parents=True)
    (tree / ".git").write_text("gitdir: x\n", encoding="utf-8")
    (nested / ".git").write_text("gitdir: y\n", encoding="utf-8")
    assert mutate.tree_of(tree / "src") == (p, tree)
    assert mutate.tree_of(str(tree)) == (p, tree)
    assert mutate.tree_of(p / "src") is None
    assert mutate.tree_of(nested) is None


def test_start_makes_tree_at_sha_with_copies(repo):
    x, shas = repo
    (x / "tests").mkdir()
    (x / "tests" / "test_new.py").write_text("def test_new():\n    pass\n", encoding="utf-8")
    cp = sl_mutate(x, "start", shas[0], "--name", "rev-T1", "--copy", "tests/test_new.py")
    assert cp.returncode == 0, cp.stderr
    tree = x / REL
    assert (tree / "src" / "a.py").read_text(encoding="utf-8") == "x = 1\n"
    assert (tree / "tests" / "test_new.py").read_text(encoding="utf-8") == "def test_new():\n    pass\n"
    lines = cp.stdout.splitlines()
    sl = SCRIPTS / "sl"
    assert f"mutate: tree {REL} at {shas[0][:12]}, copied 1 path(s)" in lines
    assert f"tree: {tree}" in lines
    assert any(ln.startswith(f"run: cd {tree} && ") and ln.endswith(" run_tests --fast PATHS --background") for ln in lines)
    assert f"end: {sl} mutate end rev-T1" in lines
    assert "replaced" not in cp.stdout
    assert git(x, "status", "--porcelain", "--untracked-files=all") == "?? tests/test_new.py"


def test_start_copies_directory_and_absolute_path(repo):
    x, shas = repo
    (x / "extra" / "deep").mkdir(parents=True)
    (x / "extra" / "deep" / "f.txt").write_text("f\n", encoding="utf-8")
    (x / "one.txt").write_text("one\n", encoding="utf-8")
    cp = sl_mutate(x / "src", "start", shas[0], "--name", "rev-T1", "--copy", "src", "--copy", "extra",
                   "--copy", str(x / "one.txt"))
    assert cp.returncode == 0, cp.stderr
    assert "copied 3 path(s)" in cp.stdout
    tree = x / REL
    assert (tree / "src" / "a.py").read_text(encoding="utf-8") == "x = 2\n"  # the working file over the commit's
    assert (tree / "extra" / "deep" / "f.txt").read_text(encoding="utf-8") == "f\n"
    assert (tree / "one.txt").read_text(encoding="utf-8") == "one\n"


def test_start_copies_project_test_cmd(repo):
    x, shas = repo
    (x / ".superlite").mkdir()
    (x / ".superlite" / "test-cmd.json").write_bytes(b'{"language": "python"}')
    (x / ".superlite" / "test-cmd.seeded").write_text("seed\n", encoding="utf-8")
    assert sl_mutate(x, "start", shas[0], "--name", "rev-T1").returncode == 0
    state = x / REL / ".superlite"
    assert (state / "test-cmd.json").read_bytes() == b'{"language": "python"}'
    assert not (state / "test-cmd.seeded").exists()


@pytest.mark.parametrize("args, message", [
    (("HEAD", "--name", "a/b"), "mutate: NAME must be 1 to 64 of [A-Za-z0-9_-], got a/b"),
    (("deadbeef", "--name", "rev-T1"), "mutate: unknown commit deadbeef"),
    (("HEAD", "--name", "rev-T1", "--copy", "nope.py"), "mutate: --copy nope.py: not found"),
    (("HEAD", "--name", "rev-T1", "--copy", "../outside.txt"), "mutate: --copy ../outside.txt: outside the project"),
    (("HEAD", "--name", "rev-T1", "--copy", ".superlite/note"), "mutate: --copy .superlite/note: under .superlite/"),
    (("HEAD", "--name", "rev-T1", "--copy", "."), "mutate: --copy .: the whole project"),
    (("HEAD", "--name", "rev-T1", "--copy", ".git"), "mutate: --copy .git: the git folder"),
])
def test_start_refuses_bad_input_before_any_tree(repo, args, message):
    x, _ = repo
    (x.parent / "outside.txt").write_text("o\n", encoding="utf-8")
    (x / ".superlite").mkdir()
    (x / ".superlite" / "note").write_text("n\n", encoding="utf-8")
    cp = sl_mutate(x, "start", *args)
    assert cp.returncode == 2, cp.stderr
    assert cp.stderr.strip() == message
    assert not (x / ".superlite" / "mutate").exists()


@pytest.mark.parametrize("args", [("start", "HEAD", "--name", "rev-T1"), ("end", "rev-T1")])
def test_outside_git_exits_2(tmp_path, args):
    cp = sl_mutate(tmp_path, *args)
    assert cp.returncode == 2, cp.stderr
    assert cp.stderr.strip() == "mutate: not in a git checkout"


def test_end_refuses_bad_name(started):
    x, tree = started
    cp = sl_mutate(x, "end", "..")
    assert cp.returncode == 2, cp.stderr
    assert cp.stderr.strip() == "mutate: NAME must be 1 to 64 of [A-Za-z0-9_-], got .."
    assert tree.is_dir()


def test_start_replaces_existing_tree(started):
    x, tree = started
    cp = sl_mutate(tree, "start", git(x, "rev-parse", "HEAD"), "--name", "rev-T1")
    assert cp.returncode == 0, cp.stderr
    assert f"mutate: replaced the old tree {REL}" in cp.stdout.splitlines()
    assert (tree / "src" / "a.py").read_text(encoding="utf-8") == "x = 2\n"
    assert worktrees(x).count(tree) == 1


def test_end_removes_tree_with_build_output(started):
    x, tree = started
    (tree / ".build" / "index").mkdir(parents=True)
    (tree / ".build" / "index" / "x.o").write_text("o", encoding="utf-8")
    cp = sl_mutate(x, "end", "rev-T1")
    assert cp.returncode == 0, cp.stderr
    assert cp.stdout.strip() == f"mutate: removed {REL}"
    assert not tree.exists()
    assert not (x / ".superlite" / "mutate").exists()
    assert worktrees(x) == [x]


def test_end_removes_nested_worktree(started):
    x, tree = started
    git(tree, "worktree", "add", "-q", "--detach", str(tree / ".superlite" / "trees" / "worker-W3"), "HEAD")
    cp = sl_mutate(x, "end", "rev-T1")
    assert cp.returncode == 0, cp.stderr
    assert worktrees(x) == [x]
    assert not tree.exists()


def test_end_from_inside_tree(started):
    x, tree = started
    cp = sl_mutate(tree / "src", "end", "rev-T1")
    assert cp.returncode == 0, cp.stderr
    assert not tree.exists()


def test_end_missing_tree(repo):
    x, _ = repo
    cp = sl_mutate(x, "end", "never")
    assert cp.returncode == 0, cp.stderr
    assert cp.stdout.strip() == "mutate: no tree .superlite/mutate/never"


def block_worktree_remove(monkeypatch, mutate):
    """git leaves the tree in place, so end has to remove the folder itself."""
    real = mutate._git

    def fake(root, *args):
        if args[:2] == ("worktree", "remove"):
            raise RuntimeError("fatal: blocked")
        return real(root, *args)

    monkeypatch.setattr(mutate, "_git", fake)
    monkeypatch.setattr(mutate.time, "sleep", lambda s: None)


def test_end_retries_rmtree(started, monkeypatch):
    import mutate
    x, tree = started
    block_worktree_remove(monkeypatch, mutate)
    real, calls = shutil.rmtree, []

    def flaky(path, **kw):
        calls.append(path)
        if len(calls) == 1:
            raise OSError(66, "Directory not empty")
        real(path, **kw)

    monkeypatch.setattr(mutate.shutil, "rmtree", flaky)
    assert mutate.end(x, "rev-T1") is True
    assert len(calls) == 2
    assert not tree.exists()
    assert worktrees(x) == [x]


def test_end_removes_folder_refilled_while_removed(started, monkeypatch):
    import mutate
    x, tree = started
    block_worktree_remove(monkeypatch, mutate)
    real, calls = shutil.rmtree, []

    def refill(path, **kw):
        calls.append(path)
        real(path, **kw)
        if len(calls) == 1:
            (tree / ".build").mkdir(parents=True)

    monkeypatch.setattr(mutate.shutil, "rmtree", refill)
    assert mutate.end(x, "rev-T1") is True
    assert len(calls) == 2
    assert not tree.exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX folder permissions")
def test_end_removes_read_only_folder(started, monkeypatch):
    import mutate
    x, tree = started
    block_worktree_remove(monkeypatch, mutate)
    ro = tree / ".build" / "ro"
    ro.mkdir(parents=True)
    (ro / "x.o").write_text("o", encoding="utf-8")
    ro.chmod(0o555)
    try:
        assert mutate.end(x, "rev-T1") is True
        assert not tree.exists()
    finally:
        if ro.exists():
            ro.chmod(0o755)


def test_end_reports_leftover(started, monkeypatch, capsys):
    import mutate
    x, tree = started
    block_worktree_remove(monkeypatch, mutate)
    calls = []

    def stuck(path, **kw):
        calls.append(path)
        raise OSError(66, "Directory not empty")

    monkeypatch.setattr(mutate.shutil, "rmtree", stuck)
    monkeypatch.chdir(x)
    assert mutate.main(["end", "rev-T1"]) == 1
    assert capsys.readouterr().err.startswith(f"mutate: {REL} not removed: ")
    assert len(calls) == 5
    assert tree.is_dir()
