"""commit_task keeps to Owns (#1505): a tracked, modified test no task owns stays out of the checkpoint, with a note."""
import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from helpers import SCRIPTS  # noqa: E402
from helpers.run_scripts import ENV, _env, git, make_repo, run, write  # noqa: E402

SHARED = "tests/test_shared.py"
OLD = "def test_s():\n    assert True\n"
NEW = "def test_s():\n    assert 1 == 1\n"
ENV_OFF = {**ENV, "SUPERLITE_AUTOCOMMIT": "0"}


def note(tid, f):
    return f"left uncommitted (a test outside {tid}'s Owns; if {tid} changed it: commit_task {tid} --also {shlex.quote(f)} --ruling TEXT): {f}"


def repo_with_shared(tmp_path, extra_plan=""):
    repo = make_repo(tmp_path)
    if extra_plan:
        plan = (repo / "plan.md").read_text(encoding="utf-8") + extra_plan
        (repo / "plan.md").write_text(plan, encoding="utf-8")
    write(repo, SHARED, OLD)
    write(repo, "tests/test_second.py", OLD)
    write(repo, "docs/page.md", "old\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "shared")
    return repo


def commit(repo, *args, tid="T1"):
    return run("commit_task", tid, "--plan", "plan.md", *args, cwd=repo, env=ENV_OFF)


def incidents(repo):
    p = repo / ".superlite" / "incidents.jsonl"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def test_unowned_test_left_uncommitted(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, SHARED, NEW)
    r = commit(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    sha = r.stdout.strip()
    assert git(repo, "show", f"{sha}:src/a.py") == "X = 1"
    assert git(repo, "show", f"{sha}:{SHARED}") == OLD.strip()
    assert note("T1", SHARED) in r.stderr
    assert "shared-test" not in r.stdout + r.stderr
    assert "shared test adjusted" not in incidents(repo)
    assert SHARED in git(repo, "status", "--porcelain")


def test_docs_task_leaves_fixer_tests(tmp_path):
    plan = "\n### I4 · docs · Complexity 1 · Est. context 5k · Est. time 1 min\n\n**Owns:** `docs/page.md`\n"
    repo = repo_with_shared(tmp_path, plan)
    sd = repo / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {
        "W1": {"state": "busy", "role": "implementer", "task": "I4", "sent": 1},
        "W2": {"state": "busy", "role": "fixer", "task": "fix-F-1"}}}), encoding="utf-8")
    write(repo, ".superlite/briefs/fix-F-1.md", f"- F-1 {SHARED}:1 - x\n- F-2 tests/test_second.py:1 - y\n")
    write(repo, "docs/page.md", "new\n")
    write(repo, SHARED, NEW)
    write(repo, "tests/test_second.py", NEW)
    r = run("commit_task", "I4", "--plan", "plan.md", cwd=repo, env={**ENV_OFF, "SUPERLITE_FLEET_WORKER": "W1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", "--name-only", "--format=", "HEAD").splitlines() == ["docs/page.md"] or \
        git(repo, "show", "--name-only", "--format=", r.stdout.strip()).splitlines() == ["docs/page.md"]
    assert r.stderr.count(note("I4", SHARED)) == 1
    assert r.stderr.count(note("I4", "tests/test_second.py")) == 1


def test_docs_md_under_tests_joins_owner(tmp_path):
    plan = "\n### I4 · x · Complexity 1 · Est. context 5k · Est. time 1 min\n\n**Owns:** `tests/test_x.py`\n"
    repo = repo_with_shared(tmp_path, plan)
    write(repo, "tests/docs.md", "old\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "docs")
    write(repo, "tests/test_x.py", OLD)
    write(repo, "tests/docs.md", "new\n")
    r = commit(repo, tid="I4")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", f"{r.stdout.strip()}:tests/docs.md") == "new"
    assert "tests/docs.md" not in r.stderr


def test_also_commits_unowned_test(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, SHARED, NEW)
    r = commit(repo, "--also", SHARED, "--ruling", "T1 updates the pin")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", f"{r.stdout.strip()}:{SHARED}") == NEW.strip()
    assert "left uncommitted (a test outside" not in r.stderr


def test_claim_commits_unowned_test(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, SHARED, NEW)
    r = commit(repo, "--claim", SHARED, "--ruling", "R")
    assert r.returncode == 0, r.stdout + r.stderr
    r = commit(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", f"{r.stdout.strip()}:{SHARED}") == NEW.strip()


def test_only_unowned_test_changed_fails_nothing_to_commit(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, SHARED, NEW)
    r = commit(repo)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "T1 FAILED: nothing to commit" in r.stdout
    assert note("T1", SHARED) in r.stderr


def test_note_once_per_call(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, "src/b.py", "B = 1\n")
    write(repo, SHARED, NEW)
    r = run("commit_task", "T1", "T2", "--plan", "plan.md", cwd=repo, env=ENV_OFF)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stderr.count(f": {SHARED}") == 1
    assert "left uncommitted (a test outside" in r.stderr


ENV_ON = {**ENV, "SUPERLITE_AUTOCOMMIT": "1"}


def real_commit(repo, *args):
    return run("commit_task", "T1", "--plan", "plan.md", *args, cwd=repo, env=ENV_ON)


def head_files(repo):
    return git(repo, "show", "--name-status", "--no-renames", "--format=", "HEAD").splitlines()


def staged(repo):
    return git(repo, "diff", "--cached", "--name-only").splitlines()


def test_autocommit_keeps_staged_unowned_test_out(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    write(repo, SHARED, NEW)
    git(repo, "add", SHARED)
    r = real_commit(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert head_files(repo) == ["A\tsrc/a.py"]
    assert staged(repo) == [SHARED]


def test_autocommit_commits_git_rm_deletion_beside_staged_file(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    git(repo, "add", "src/a.py")
    git(repo, "commit", "-q", "-m", "a")
    git(repo, "rm", "-q", "src/a.py")
    write(repo, SHARED, NEW)
    git(repo, "add", SHARED)
    r = real_commit(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert head_files(repo) == ["D\tsrc/a.py"]
    assert staged(repo) == [SHARED]


def test_autocommit_nothing_of_its_own_commits_no_staged_file(tmp_path):
    repo = repo_with_shared(tmp_path)
    write(repo, "src/a.py", "X = 1\n")
    git(repo, "add", "src/a.py")
    git(repo, "commit", "-q", "-m", "a")
    write(repo, "src/a.py", "X = 2\n")
    git(repo, "add", "src/a.py")
    write(repo, "src/a.py", "X = 1\n")  # back to HEAD: T1 has nothing left to commit
    write(repo, SHARED, NEW)
    git(repo, "add", SHARED)
    head = git(repo, "rev-parse", "HEAD")
    entry = git(repo, "ls-files", "-s", "src/a.py")
    r = real_commit(repo)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "T1 FAILED: nothing to commit" in r.stdout
    assert git(repo, "rev-parse", "HEAD") == head
    assert staged(repo) == ["src/a.py", SHARED]
    assert git(repo, "ls-files", "-s", "src/a.py") == entry


def test_autocommit_reads_paths_literally(tmp_path):
    repo = repo_with_shared(tmp_path)
    glob_name, twin = "tests/test_[s].py", "tests/test_s.py"  # as a glob the first matches the second
    write(repo, glob_name, OLD)
    write(repo, twin, OLD)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "twins")
    write(repo, glob_name, NEW)
    write(repo, twin, NEW)
    write(repo, SHARED, NEW)
    git(repo, "add", SHARED)
    r = real_commit(repo, "--also", glob_name, "--ruling", "R")
    assert r.returncode == 0, r.stdout + r.stderr
    assert head_files(repo) == [f"M\t{glob_name}"]
    assert staged(repo) == [SHARED]


# commit_task in a child process that stages SHARED, as another worker would, right after the staged-path scan
RACE = """
import subprocess, sys
sys.path.insert(0, sys.argv[1])
import commit_task
real = commit_task.git
def git(*args, **kw):
    r = real(*args, **kw)
    if "--cached" in args:
        subprocess.run(["git", "add", sys.argv[2]], check=True)
    return r
commit_task.git = git
sys.exit(commit_task.main(["T1", "--plan", "plan.md"]))
"""


@pytest.mark.parametrize("state", ["ordinary", "merge", "cherry-pick"])
def test_autocommit_keeps_test_staged_after_the_scan_out(tmp_path, state):
    repo = repo_with_shared(tmp_path)
    if state != "ordinary":
        main = git(repo, "branch", "--show-current")
        git(repo, "checkout", "-q", "-b", "side")
        write(repo, "src/a.py", "X = 1\n")
        git(repo, "add", "src/a.py")
        git(repo, "commit", "-q", "-m", "side")
        git(repo, "checkout", "-q", main)
        if state == "merge":
            git(repo, "merge", "-q", "--no-ff", "--no-commit", "side")
        else:  # only a stopped (conflicted) cherry-pick leaves CHERRY_PICK_HEAD
            write(repo, "src/a.py", "X = 2\n")
            git(repo, "add", "src/a.py")
            git(repo, "commit", "-q", "-m", "ours")
            subprocess.run(["git", "cherry-pick", "side"], cwd=repo, capture_output=True)
            git(repo, "rev-parse", "--verify", "CHERRY_PICK_HEAD")
            write(repo, "src/a.py", "X = 1\n")
            git(repo, "add", "src/a.py")
    else:
        write(repo, "src/a.py", "X = 1\n")
    write(repo, SHARED, NEW)
    r = subprocess.run([sys.executable, "-c", RACE, str(SCRIPTS), SHARED], cwd=repo, env=_env(ENV_ON),
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", f"HEAD:{SHARED}") == OLD.strip()
    assert git(repo, "show", "HEAD:src/a.py") == "X = 1"
    assert len(git(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()) == (3 if state == "merge" else 2)
    assert staged(repo) == [SHARED]


def test_autocommit_refuses_a_merge_with_a_staged_unowned_test(tmp_path):
    repo = repo_with_shared(tmp_path)
    main = git(repo, "branch", "--show-current")
    git(repo, "checkout", "-q", "-b", "side")
    write(repo, "src/a.py", "X = 1\n")
    git(repo, "add", "src/a.py")
    git(repo, "commit", "-q", "-m", "side")
    git(repo, "checkout", "-q", main)
    git(repo, "merge", "-q", "--no-ff", "--no-commit", "side")
    write(repo, SHARED, NEW)
    git(repo, "add", SHARED)
    head = git(repo, "rev-parse", "HEAD")
    r = real_commit(repo)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"index holds files outside this commit: {SHARED}" in r.stdout
    assert git(repo, "rev-parse", "HEAD") == head
    assert staged(repo) == ["src/a.py", SHARED]
