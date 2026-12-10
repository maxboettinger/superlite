"""commit_task puts the index back only where its own add changed it (#1625), and quotes the plan in its checkpoint note (#1606)."""
import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers.gitops import ENV, git, make_repo, run  # noqa: E402
from test_autocommit_hooks_709 import hooks  # noqa: E402
from test_commit_owns_1505 import ENV_ON, repo_with_shared  # noqa: E402
from helpers import SCRIPTS  # noqa: E402
from helpers.run_scripts import write  # noqa: E402


def commit(repo, *tids, env=ENV_ON, plan="plan.md"):
    return run("commit_task", *tids, "--plan", plan, cwd=repo, env=env)


def commit_hooked(repo, tmp_path, body="exit 1"):
    hooks(repo, tmp_path, pre_commit=body)
    return commit(repo, "T1")


def track(repo, rel, text):
    write(repo, rel, text)
    git(repo, "add", rel)
    git(repo, "commit", "-q", "-m", "t " + rel)


def test_failed_hook_keeps_a_staged_t2_file(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/b.py", "B = 1\n")
    git(repo, "add", "src/b.py")
    entry = git(repo, "ls-files", "-s", "src/b.py")
    write(repo, "src/a.py", "A = 1\n")
    r = commit_hooked(repo, tmp_path)
    assert r.returncode == 1, r.stdout + r.stderr
    assert r.stdout.startswith("T1 FAILED: git commit failed")
    assert git(repo, "ls-files", "-s", "src/b.py") == entry
    assert "src/a.py" not in git(repo, "diff", "--cached", "--name-only").splitlines()


def test_nothing_to_commit_restores_a_staged_edit(tmp_path):
    repo = make_repo(tmp_path)
    track(repo, "src/a.py", "A = 1\n")
    write(repo, "src/a.py", "A = 2\n")
    git(repo, "add", "src/a.py")
    entry = git(repo, "ls-files", "-s", "src/a.py")
    write(repo, "src/a.py", "A = 1\n")
    r = commit(repo, "T1")
    assert "T1 FAILED: nothing to commit" in r.stdout, r.stdout + r.stderr
    assert git(repo, "ls-files", "-s", "src/a.py") == entry


def test_merge_refusal_restores_the_task_entry(tmp_path):
    repo = repo_with_shared(tmp_path)
    main = git(repo, "branch", "--show-current")
    git(repo, "checkout", "-q", "-b", "side")
    write(repo, "src/a.py", "X = 1\n")
    git(repo, "add", "src/a.py")
    git(repo, "commit", "-q", "-m", "side")
    git(repo, "checkout", "-q", main)
    git(repo, "merge", "-q", "--no-ff", "--no-commit", "side")
    write(repo, "tests/test_shared.py", "def test_s():\n    assert 1 == 1\n")
    git(repo, "add", "tests/test_shared.py")
    entry = git(repo, "ls-files", "-s", "src/a.py")
    write(repo, "src/a.py", "X = 2\n")
    r = commit(repo, "T1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "a merge or cherry-pick is in progress" in r.stdout
    assert git(repo, "ls-files", "-s", "src/a.py") == entry


def test_deletion_only_task_keeps_the_index(tmp_path):
    repo = make_repo(tmp_path)
    track(repo, "src/a.py", "A = 1\n")
    git(repo, "rm", "-q", "src/a.py")
    write(repo, "src/c.py", "C = 1\n")
    git(repo, "add", "src/c.py")
    r = commit_hooked(repo, tmp_path)
    assert r.returncode == 1, r.stdout + r.stderr
    status = git(repo, "diff", "--cached", "--name-status").splitlines()
    assert "D\tsrc/a.py" in status and "A\tsrc/c.py" in status


def test_intent_to_add_survives_a_rejected_commit(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    git(repo, "add", "-N", "src/a.py")
    r = commit_hooked(repo, tmp_path)
    assert r.returncode == 1, r.stdout + r.stderr
    assert git(repo, "diff", "--name-only", "--", "src/a.py") == "src/a.py"  # still intent-to-add: the worktree differs from the index
    assert git(repo, "diff", "--cached", "--name-only") == ""


@pytest.fixture
def in_repo(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.chdir(repo)
    monkeypatch.syspath_prepend(str(SCRIPTS))
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    import commit_task
    return repo, commit_task


def test_restore_skips_a_path_changed_since_the_add(in_repo):
    repo, ct = in_repo
    write(repo, "src/a.py", "A = 1\n")
    before = ct.index_entries(["src/a.py"])
    git(repo, "add", "src/a.py")
    after = ct.index_entries(["src/a.py"])
    write(repo, "src/a.py", "A = 2\n")
    git(repo, "add", "src/a.py")
    entry = git(repo, "ls-files", "-s", "src/a.py")
    assert ct.restore_index(["src/a.py"], before, after, set()) is None
    assert git(repo, "ls-files", "-s", "src/a.py") == entry


def test_restore_failure_is_reported(in_repo):
    repo, ct = in_repo
    write(repo, "src/a.py", "A = 1\n")
    before = ct.index_entries(["src/a.py"])
    git(repo, "add", "src/a.py")
    after = ct.index_entries(["src/a.py"])
    lock = repo / ".git" / "index.lock"
    lock.write_text("", encoding="utf-8")
    try:
        text = ct.restore_index(["src/a.py"], before, after, set())
    finally:
        lock.unlink()
    assert text and "index.lock" in text


def test_restore_failure_through_the_cli(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    # a git wrapper on PATH fails only the restore's `update-index --index-info`, so no timing decides the outcome
    real = shutil.which("git")
    bin_dir = tmp_path / "wrapbin"
    bin_dir.mkdir()
    wrapper = bin_dir / "git"
    wrapper.write_text(f'#!/bin/sh\nfor a in "$@"; do\n  if [ "$a" = "--index-info" ]; then echo "fatal: Unable to create index.lock: File exists." >&2; exit 128; fi\ndone\nexec "{real}" "$@"\n', encoding="utf-8")
    wrapper.chmod(0o755)
    hooks(repo, tmp_path, pre_commit="exit 1")
    r = commit(repo, "T1", env={**ENV_ON, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "T1: the index was not put back (" in r.stderr


def test_die_after_add_restores(in_repo, monkeypatch):
    repo, ct = in_repo
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "1")
    write(repo, "src/a.py", "A = 1\n")
    monkeypatch.setattr(ct.autocommit, "subject", lambda *a, **k: (_ for _ in ()).throw(SystemExit(1)))
    a = ct.argparse.Namespace(plan="plan.md", task=["T1"], failed={}, roots=None, probe_files={}, log=".superlite/incidents.jsonl", ledger=".superlite/progress.md", sd=None, allow_other_tasks=False, also=[], ruling=None)
    info = {"T1": {"owns": ["src/a.py"], "title": "t"}}
    with pytest.raises(SystemExit):
        ct.commit_one(a, "T1", info, ["src/a.py"])
    assert git(repo, "diff", "--cached", "--name-only") == ""


def test_empty_blob_id_is_computed_once(in_repo, monkeypatch):
    repo, ct = in_repo
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "1")
    files = ["src/a.py", "src/b.py", "src/c.py"]
    for f in files:
        track(repo, f, "X = 1\n")
        write(repo, f, "X = 2\n")
    calls = []
    real = ct.empty_blob
    monkeypatch.setattr(ct, "empty_blob", lambda: calls.append(1) or real())
    monkeypatch.setattr(ct.autocommit, "subject", lambda *a, **k: (_ for _ in ()).throw(SystemExit(1)))
    a = ct.argparse.Namespace(plan="plan.md", task=["T1"], failed={}, roots=None, probe_files={}, log=".superlite/incidents.jsonl", ledger=".superlite/progress.md", sd=None, allow_other_tasks=False, also=[], ruling=None)
    with pytest.raises(SystemExit):
        ct.commit_one(a, "T1", {"T1": {"owns": files, "title": "t"}}, files)
    assert len(calls) <= 1


def test_note_quotes_a_spaced_plan(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "my plan").mkdir()
    shutil.copy(repo / "plan.md", repo / "my plan" / "plan.md")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "spaced plan")
    write(repo, "src/a.py", "A = 1\n")
    plan = str(repo / "my plan" / "plan.md")
    r = commit(repo, "T1", env=ENV, plan=plan)
    assert r.returncode == 0, r.stdout + r.stderr
    first = [ln for ln in r.stderr.splitlines() if "checkpoint, not on the branch" in ln]
    assert first and first[0].endswith(f"sl autocommit apply --plan '{plan}'")


def test_note_names_the_resolved_plan(tmp_path):
    repo = make_repo(tmp_path)
    (repo / ".superlite").mkdir(exist_ok=True)
    shutil.copy(repo / "plan.md", repo / ".superlite" / "plan.md")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "plan")
    write(repo, "src/a.py", "A = 1\n")
    r = run("commit_task", "T1", cwd=repo, env={**ENV, "SUPERLITE_STATE_DIR": str(repo / ".superlite")})
    assert r.returncode == 0, r.stdout + r.stderr
    lines = [ln for ln in r.stderr.splitlines() if "checkpoint, not on the branch" in ln]
    assert lines, r.stderr
    named = lines[0].split("--plan ", 1)[1].strip("'")
    assert os.path.realpath(named) == os.path.realpath(repo / ".superlite" / "plan.md")
