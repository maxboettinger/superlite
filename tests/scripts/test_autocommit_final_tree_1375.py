"""autocommit apply: a skipped squash still commits every task from the final tree (#1375)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_autocommit import make_repo, git, run  # noqa: E402
from test_autocommit_squash import cp, subjects  # noqa: E402


def interleave(repo, monkeypatch):
    cp(repo, monkeypatch, "T1", ["s.py", "a.py"], s_py="1\n", a_py="a\n")
    cp(repo, monkeypatch, "T2", ["s.py", "b.py"], s_py="2\n", b_py="b\n")
    cp(repo, monkeypatch, "T1", ["s.py"], s_py="3\n")


def test_interleave_commits_each_task_from_final_tree(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    interleave(repo, monkeypatch)
    import autocommit
    last_tree = git(repo, "rev-parse", f"{autocommit.load_state()['entries'][-1]['sha']}^{{tree}}")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert subjects(repo, base) == ["T2: lexer", "T1: parser"]
    assert git(repo, "show", "HEAD~1:s.py") == "3"
    assert git(repo, "show", "HEAD~1:a.py") == "a"
    assert "b.py" not in git(repo, "ls-tree", "--name-only", "HEAD~1").split()
    assert git(repo, "show", "HEAD:b.py") == "b"
    assert git(repo, "rev-parse", "HEAD^{tree}") == last_tree
    assert "tasks interleave on s.py: each task committed from the final tree" in r.stdout


def test_interleave_hook_never_sees_intermediate(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text('#!/bin/sh\ncase "$(git show :s.py)" in 1|2) exit 1;; esac\nexit 0\n')
    hook.chmod(0o755)
    interleave(repo, monkeypatch)
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(subjects(repo, base)) == 2


def test_interleave_task_without_files_left_is_skipped(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    cp(repo, monkeypatch, "T1", ["s.py"], s_py="1\n")
    cp(repo, monkeypatch, "T2", ["s.py"], s_py="2\n")
    cp(repo, monkeypatch, "T1", ["a.py"], a_py="a\n")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert subjects(repo, base) == ["T1: parser"]
    assert git(repo, "show", "HEAD:s.py") == "2"
    assert git(repo, "show", "HEAD:a.py") == "a"
    assert "apply: skipped" in r.stdout and "lexer" in r.stdout


def test_no_squash_interleave_keeps_checkpoints(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    interleave(repo, monkeypatch)
    r = run("autocommit", "apply", "--no-squash", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(subjects(repo, base)) == 3
    assert git(repo, "show", "HEAD~2:s.py") == "1"
