"""#1698: `autocommit baseline`: the tree against HEAD plus the run's checkpointed task files."""
import json
import os
import sys

import pytest

from test_autocommit import checkpoint
from helpers import SCRIPTS
from helpers.gitops import git, make_repo, run, write

sys.path.insert(0, str(SCRIPTS))
import autocommit  # noqa: E402


@pytest.fixture
def repo(tmp_path):
    r = make_repo(tmp_path)
    write(r, "src/a.py", "a = 0\n")
    write(r, "src/old.py", "old = 1\n")
    write(r, "bin/run.sh", "#!/bin/sh\necho hi\n")
    (r / "bin" / "run.sh").chmod(0o755)
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "files")
    return r


def task_t1(repo):
    write(repo, "src/a.py", "a = 1\n")
    write(repo, "tests/test_a.py", "def test_p():\n    assert 1\n")
    r = checkpoint(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads((repo / ".superlite" / "checkpoints.json").read_text())["entries"][-1]["sha"]


def baseline(repo, *args):
    r = run("autocommit", "baseline", "--plan", "plan.md", *args, cwd=repo)
    return r.returncode, r.stdout.splitlines(), r.stderr


def head(repo):
    return git(repo, "rev-parse", "HEAD")[:10]


def snap(repo):
    return (git(repo, "status", "--porcelain"), git(repo, "for-each-ref"), git(repo, "ls-files", "--stage"),
            (repo / ".superlite" / "checkpoints.json").read_bytes())


def test_no_checkpoints_clean_tree(repo):
    assert baseline(repo) == (0, [f"baseline: HEAD {head(repo)}"], "")


def test_no_checkpoints_lists_changes_against_head(repo):
    write(repo, "src/old.py", "old = 2\n")
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["restore HEAD:src/old.py"]


def test_checkpointed_tree_is_clean(repo):
    sha = task_t1(repo)
    assert git(repo, "status", "--porcelain") != ""
    assert baseline(repo) == (0, [f"baseline: HEAD {head(repo)} + 2 checkpointed files at {sha[:10]}"], "")


def test_command_changes_get_one_line_each(repo):
    sha = task_t1(repo)
    write(repo, "src/a.py", "a = 2\n")
    write(repo, "fixtures/out.json", "{}\n")
    write(repo, "src/old.py", "old = 2\n")
    (repo / "bin" / "run.sh").unlink()
    rc, out, _ = baseline(repo)
    assert rc == 1
    assert out[1:] == ["restore HEAD:bin/run.sh", "chmod +x bin/run.sh", "delete fixtures/out.json",
                       f"restore {sha}:src/a.py", "restore HEAD:src/old.py"]


def test_checkpointed_file_deleted_after_checkpoint(repo):
    sha = task_t1(repo)
    (repo / "tests" / "test_a.py").unlink()
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == [f"restore {sha}:tests/test_a.py"]


def test_mode_only_changes(repo):
    (repo / "bin" / "run.sh").chmod(0o644)
    (repo / "src" / "old.py").chmod(0o755)
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["chmod +x bin/run.sh", "chmod -x src/old.py"]


def test_run_files_are_skipped(repo):
    task_t1(repo)
    write(repo, "plan.progress.md", "- T1 done\n")
    write(repo, ".superlite/notes.md", "x\n")
    write(repo, "src/__pycache__/a.cpython-312.pyc", "x")
    rc, out, _ = baseline(repo)
    assert rc == 0, out


def test_path_with_a_space(repo):
    write(repo, "docs/my file.txt", "x\n")
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["delete docs/my file.txt"]


def test_state_of_another_plan_is_ignored(repo, monkeypatch):
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    write(repo, "src/a.py", "a = 1\n")
    autocommit.record("T1", "t", ["src/a.py"], "other.md")
    rc, out, _ = baseline(repo)
    assert rc == 1 and out == [f"baseline: HEAD {head(repo)}", "restore HEAD:src/a.py"]


def test_read_only(repo):
    task_t1(repo)
    write(repo, "src/a.py", "a = 2\n")
    before = snap(repo)
    baseline(repo)
    assert snap(repo) == before


def test_extra_argument_is_usage_error(repo):
    rc, _, err = baseline(repo, "extra")
    assert rc == 2 and "usage" in err


def test_missing_checkpoint_commit_exits_2(repo):
    task_t1(repo)
    st = repo / ".superlite" / "checkpoints.json"
    data = json.loads(st.read_text())
    data["entries"][-1]["sha"] = "0" * 40
    st.write_text(json.dumps(data))
    rc, _, err = baseline(repo)
    assert rc == 2 and f"baseline: checkpoint {'0' * 40} not found" in err


def test_symlink_over_a_file_is_deleted_first(repo, tmp_path):
    target = tmp_path / "outside.txt"
    target.write_text("keep\n")
    (repo / "src" / "old.py").unlink()
    (repo / "src" / "old.py").symlink_to(target)
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["delete src/old.py", "restore HEAD:src/old.py"]
    assert target.read_text() == "keep\n"


def test_symlink_over_a_folder(repo, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "run.sh").write_text("#!/bin/sh\necho hi\n")
    (repo / "bin" / "run.sh").unlink()
    (repo / "bin").rmdir()
    (repo / "bin").symlink_to(other)
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["delete bin", "restore HEAD:bin/run.sh", "chmod +x bin/run.sh"]


def test_baseline_symlink_is_reported_not_restored(repo):
    (repo / "link").symlink_to("README.md")
    git(repo, "add", "link")
    git(repo, "commit", "-q", "-m", "link")
    (repo / "link").unlink()
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["symlink link"]


def test_staged_change_is_listed(repo):
    write(repo, "src/old.py", "old = 2\n")
    git(repo, "add", "src/old.py")
    write(repo, "src/old.py", "old = 1\n")
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["staged src/old.py"]


def test_checkpointed_folder_child_recreated(repo, monkeypatch):
    write(repo, "src/pkg/x.py", "x = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "pkg")
    (repo / "src" / "pkg" / "x.py").unlink()
    (repo / "src" / "pkg").rmdir()
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    autocommit.record("T1", "t", ["src/pkg"], "plan.md")
    write(repo, "src/pkg/x.py", "x = 1\n")
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["delete src/pkg/x.py"]


def test_newline_in_a_path_exits_2(repo):
    write(repo, "bad\nname.txt", "x\n")
    rc, _, err = baseline(repo)
    assert rc == 2 and 'baseline: path with a newline: "bad\\nname.txt"' in err


def test_index_bytes_unchanged(repo):
    task_t1(repo)
    p = repo / "src" / "old.py"
    st = os.stat(p)
    os.utime(p, (st.st_atime + 10, st.st_mtime + 10))
    idx = repo / ".git" / "index"
    before = idx.read_bytes()
    baseline(repo)
    assert idx.read_bytes() == before


def test_exec_bit_comes_from_the_baseline_when_filemode_is_off(repo):
    git(repo, "config", "core.fileMode", "false")
    (repo / "bin" / "run.sh").chmod(0o644)
    write(repo, "bin/run.sh", "#!/bin/sh\necho changed\n")
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["restore HEAD:bin/run.sh"]


def test_plan_that_does_not_exist_exits_2(repo):
    task_t1(repo)
    r = run("autocommit", "baseline", "--plan", "nosuch.md", cwd=repo)
    assert r.returncode == 2 and r.stdout == "" and "baseline: plan not found: nosuch.md" in r.stderr


def test_run_folder_without_a_plan_file_keeps_the_no_plan_fallback(repo):
    (repo / "runs").mkdir()
    r = run("autocommit", "baseline", "--plan", "runs", cwd=repo)
    assert r.returncode == 0 and r.stdout.splitlines() == [f"baseline: HEAD {head(repo)}"], r.stderr


def test_failed_git_call_exits_2(repo):
    (repo / ".git" / "index").write_bytes(b"garbage")
    rc, out, err = baseline(repo)
    assert rc == 2 and out == [] and err.startswith("git status --porcelain failed:")


def test_run_file_skip_rules_cover_checkpointed_folders(repo, monkeypatch):
    write(repo, "plan.d/x.txt", "x = 1\n")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    autocommit.record("T1", "t", ["plan.d"], "plan.md")
    write(repo, "plan.d/x.txt", "x = 2\n")
    rc, out, _ = baseline(repo)
    assert rc == 0, out


def test_backslash_in_a_name_is_kept(repo):
    write(repo, "a\\b.txt", "x\n")
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["delete a\\b.txt"]


def test_name_starting_with_a_quote_is_hashed(repo, monkeypatch):
    write(repo, '"q.txt', "q\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "quote")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    autocommit.record("T1", "t", ['"q.txt'], "plan.md")
    rc, out, err = baseline(repo)
    assert rc == 0 and len(out) == 1, (out, err)


def test_restore_through_an_ignored_symlink_is_blocked(repo, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    write(repo, ".gitignore", "bin\n")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "ignore")
    (repo / "bin" / "run.sh").unlink()
    (repo / "bin").rmdir()
    (repo / "bin").symlink_to(other)
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["blocked bin/run.sh"]
    assert not any(line.startswith(("restore", "chmod")) for line in out)


def test_folder_where_the_baseline_holds_a_file_is_blocked(repo):
    (repo / "src" / "old.py").unlink()
    write(repo, "src/old.py/x.txt", "x\n")
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["blocked src/old.py", "delete src/old.py/x.txt"]
    (repo / "src" / "old.py" / "x.txt").unlink()
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["blocked src/old.py"]
