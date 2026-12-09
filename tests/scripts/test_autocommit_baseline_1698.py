"""#1698: `autocommit baseline`: the tree against HEAD plus the run's checkpointed task files."""
import json
import sys

import pytest

from test_autocommit import SCRIPTS, checkpoint, git, make_repo, run, write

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
