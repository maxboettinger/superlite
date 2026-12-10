"""commit_task names its checkpoint on stderr (#1606) and a failed autocommit-on task leaves the index as it was (#1625)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers.gitops import ENV, git, make_repo, run  # noqa: E402
from test_autocommit_hooks_709 import hooks  # noqa: E402
from test_commit_owns_1505 import ENV_ON  # noqa: E402
from helpers.run_scripts import write  # noqa: E402

NOTE = "checkpoint, not on the branch"


def commit(repo, *tids, env=ENV):
    return run("commit_task", *tids, "--plan", "plan.md", cwd=repo, env=env)


def test_checkpoint_note_one_task(tmp_path):
    repo = make_repo(tmp_path)
    head = git(repo, "rev-parse", "HEAD")
    write(repo, "src/a.py", "A = 1\n")
    r = commit(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    sha = r.stdout.strip()
    assert r.stdout == sha + "\n" and len(sha) >= 40
    notes = [ln for ln in r.stderr.splitlines() if NOTE in ln]
    assert notes == [f"T1: {NOTE}: sl autocommit apply --plan plan.md"]
    assert git(repo, "rev-parse", "HEAD") == head


def test_checkpoint_note_once_per_call(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "src/b.py", "B = 1\n")
    r = commit(repo, "T1", "T2")
    assert r.returncode == 0, r.stdout + r.stderr
    lines = r.stdout.splitlines()
    assert [ln.split()[0] for ln in lines] == ["T1", "T2"] and all(len(ln.split()) == 2 for ln in lines)
    assert r.stderr.count(NOTE) == 1
    assert f"T1 T2: {NOTE}: sl autocommit apply --plan plan.md" in r.stderr.splitlines()


def test_checkpoint_note_on_reuse(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    sha = commit(repo, "T1").stdout.strip()
    r = commit(repo, "T1")
    assert r.stdout == f"T1: no change since its last checkpoint {sha}\n"
    assert f"T1: {NOTE}: sl autocommit apply --plan plan.md" in r.stderr.splitlines()


def test_no_checkpoint_note_with_autocommit_on(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    r = commit(repo, "T1", env=ENV_ON)
    assert r.returncode == 0, r.stdout + r.stderr
    assert NOTE not in r.stderr


def test_failed_hook_unstages_task_files(tmp_path):
    repo = make_repo(tmp_path)
    hooks(repo, tmp_path, pre_commit="exit 1")
    write(repo, "src/a.py", "A = 1\n")
    r = commit(repo, "T1", env=ENV_ON)
    assert r.returncode == 1
    assert r.stdout.startswith("T1 FAILED: git commit failed")
    assert git(repo, "diff", "--cached", "--name-only") == ""
    assert (repo / "src/a.py").read_text(encoding="utf-8") == "A = 1\n"


def test_failed_hook_keeps_earlier_staged(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 0\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a")
    write(repo, "src/a.py", "A = 1\n")
    git(repo, "add", "src/a.py")
    entry = git(repo, "ls-files", "-s", "src/a.py")
    write(repo, "src/a.py", "A = 2\n")
    write(repo, "src/c.py", "C = 1\n")
    git(repo, "add", "src/c.py")
    hooks(repo, tmp_path, pre_commit="exit 1")
    r = commit(repo, "T1", env=ENV_ON)
    assert r.returncode == 1, r.stdout + r.stderr
    assert git(repo, "ls-files", "-s", "src/a.py") == entry
    assert "src/c.py" in git(repo, "diff", "--cached", "--name-only").splitlines()
    assert (repo / "src/a.py").read_text(encoding="utf-8") == "A = 2\n"


def test_commit_after_failed_hook_takes_only_its_files(tmp_path):
    repo = make_repo(tmp_path)
    d = hooks(repo, tmp_path, pre_commit="exit 1")
    write(repo, "src/a.py", "A = 1\n")
    assert commit(repo, "T1", env=ENV_ON).returncode == 1
    (d / "pre-commit").unlink()
    write(repo, "src/b.py", "B = 1\n")
    r = commit(repo, "T2", env=ENV_ON)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", "--name-only", "--format=", "HEAD").splitlines() == ["src/b.py"]
    assert "src/a.py" not in git(repo, "diff", "--cached", "--name-only")


def test_failed_add_of_new_files_dies_clean(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/a.txt", "A\n")
    (repo / "docs/a.txt").chmod(0)
    try:
        r = commit(repo, "T4", env=ENV_ON)
    finally:
        (repo / "docs/a.txt").chmod(0o644)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Traceback" not in r.stderr and "IndexError" not in r.stderr, r.stderr[-900:]
    assert git(repo, "diff", "--cached", "--name-only") == ""
