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


def git(cwd, *a, date=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if date is not None:
        env.update({"GIT_AUTHOR_DATE": f"@{date} +0000", "GIT_COMMITTER_DATE": f"@{date} +0000"})
    env.update({"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    subprocess.run([GIT, "-c", "init.defaultBranch=main", "-c", "init.defaultRefFormat=files", *a],
                   cwd=cwd, check=True, capture_output=True, env=env)


def commit_files(cwd, names, nlines=25, date=None):
    for n in names:
        p = Path(cwd) / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n" * nlines)
    git(cwd, "add", "-A")
    git(cwd, "commit", "-m", "c", date=date)


def upstream_commits(up, count, tag, date=None):
    for i in range(count):
        commit_files(up, [f"{tag}{i}a.txt", f"{tag}{i}b.txt"], date=date)


@pytest.fixture
def log(tmp_path):
    (tmp_path / "shim").mkdir()
    g = tmp_path / "shim" / "git"
    g.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{tmp_path / "git.log"}"\n'
                 f'case "$*" in "merge-base --all"*) [ -n "$SHIM_FAIL_MB_ALL" ] && exit 128;; esac\n'
                 'case "$*" in for-each-ref*) [ -n "$SHIM_FAIL_FER" ] && { echo refs/remotes/origin/main; exit 128; };; esac\n'
                 f'exec "{GIT}" "$@"\n')
    g.chmod(0o755)
    return tmp_path / "git.log"


def make_clone(tmp_path, before=0):
    up = tmp_path / "up"
    up.mkdir()
    git(up, "init", "-b", "main")
    commit_files(up, ["README"], 1)
    upstream_commits(up, before, "pre")
    git(tmp_path, "clone", str(up), str(tmp_path / "work"))
    return up, tmp_path / "work"


@pytest.fixture
def stale(tmp_path):
    up, work = make_clone(tmp_path)
    upstream_commits(up, 5, "n")
    git(work, "fetch", "origin")
    return work


def run(proj, log, env=None):
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("SUPERLITE_", "GIT_")) and k not in ("CLAUDE_PLUGIN_ROOT", "CLAUDE_CODE_ENTRYPOINT")}
    e.update({"CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_STATE_DIR": "", "SUPERLITE_HOME": str(log.parent / "home"),
              "PATH": f"{log.parent / 'shim'}{os.pathsep}{os.environ['PATH']}",
              "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", **(env or {})})
    log.unlink(missing_ok=True)
    r = subprocess.run([BASH, *HOOK], input="{}", capture_output=True, text=True, env=e)
    return r, (log.read_text().splitlines() if log.exists() else [])


def assert_silent(work, log):
    r, _ = run(work, log)
    assert r.returncode == 0 and r.stdout == ""
    warned = work / ".superlite" / "final-review-warned"
    assert not warned.exists() or "feat" not in warned.read_text().split()


def own_work(work):
    commit_files(work, [f"own/f{i}.txt" for i in range(6)], 30)


def test_stale_local_main_branch_without_own_commits_is_silent(stale, log):
    git(stale, "switch", "-c", "feat", "origin/main")
    assert_silent(stale, log)


def test_stale_local_main_without_origin_head_is_silent(stale, log):
    git(stale, "remote", "set-head", "origin", "-d")
    git(stale, "switch", "-c", "feat", "origin/main")
    assert_silent(stale, log)


def test_own_work_counts_only_own_files_on_stale_main(stale, log):
    git(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    r, _ = run(stale, log)
    assert json.loads(r.stdout)["decision"] == "block"
    assert "changes 6 files, 180 lines" in r.stdout


def test_local_main_ahead_of_origin_counts_its_commits(tmp_path, log):
    _, work = make_clone(tmp_path)
    upstream_commits(work, 5, "loc")
    git(work, "switch", "-c", "feat", "main")
    assert_silent(work, log)


def test_no_local_default_branch_measures_against_origin(stale, log):
    git(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    git(stale, "branch", "-D", "main")
    r, _ = run(stale, log)
    assert json.loads(r.stdout)["decision"] == "block"
    assert "changes 6 files, 180 lines" in r.stdout


def test_no_local_default_branch_without_own_commit_is_silent(stale, log):
    git(stale, "switch", "-c", "feat", "origin/main")
    git(stale, "branch", "-D", "main")
    assert_silent(stale, log)


def test_tag_named_like_default_branch_is_ignored(tmp_path, log):
    up, work = make_clone(tmp_path, before=6)
    first = subprocess.run([GIT, "rev-list", "--max-parents=0", "HEAD"], cwd=work, capture_output=True,
                           text=True, check=True).stdout.split()[0]
    git(work, "tag", "main", first)
    git(work, "switch", "-c", "feat", "origin/main")
    assert_silent(work, log)


def test_both_refs_present_runs_one_merge_base(stale, log):
    git(stale, "switch", "-c", "feat", "origin/main")
    _, calls = run(stale, log)
    assert len([c for c in calls if c.startswith("merge-base")]) == 1
    assert not [c for c in calls if c.startswith("for-each-ref")]


def test_tag_named_like_origin_default_with_git_discovery(stale, log):
    git(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    git(stale, "tag", "origin/main")
    r, calls = run(stale, log, {"GIT_DIR": str(stale / ".git")})  # GIT_DIR: the hook asks git for origin/HEAD
    assert any(c.startswith("symbolic-ref") and c.endswith("refs/remotes/origin/HEAD") for c in calls)
    assert r.stdout and json.loads(r.stdout)["decision"] == "block"
    assert "changes 6 files, 180 lines" in r.stdout


def test_branch_below_the_missing_local_default_is_ignored(stale, log):
    git(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    git(stale, "branch", "-D", "main")
    git(stale, "branch", "main/topic")
    r, _ = run(stale, log)
    assert r.stdout and json.loads(r.stdout)["decision"] == "block"
    assert "changes 6 files, 180 lines" in r.stdout


def test_failed_ref_enumeration_fails_open(stale, log):
    git(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    r, calls = run(stale, log, {"SHIM_FAIL_MB_ALL": "1", "SHIM_FAIL_FER": "1"})
    assert r.returncode == 0 and r.stdout == ""
    assert len([c for c in calls if c.startswith("merge-base")]) == 1


def test_neither_default_ref_resolves_is_silent(stale, log):
    git(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    git(stale, "branch", "-D", "main")
    git(stale, "update-ref", "-d", "refs/remotes/origin/main")
    r, _ = run(stale, log)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""


def test_merge_of_diverged_default_tips_measures_against_origin(tmp_path, log):
    up, work = make_clone(tmp_path)
    commit_files(work, [f"loc/f{i}.txt" for i in range(6)], 30)
    upstream_commits(up, 1, "u")
    git(work, "fetch", "origin")
    git(work, "switch", "-c", "feat", "origin/main")
    git(work, "merge", "--no-edit", "main")
    r, _ = run(work, log)
    assert json.loads(r.stdout)["decision"] == "block"
    assert "changes 6 files, 180 lines" in r.stdout


def stale_dated(tmp_path, now):
    up = tmp_path / "up"
    up.mkdir()
    git(up, "init", "-b", "main")
    commit_files(up, ["README"], 1, date=now - 7200)
    git(tmp_path, "clone", str(up), str(tmp_path / "work"))
    work = tmp_path / "work"
    upstream_commits(up, 5, "n", date=now - 3600)
    git(work, "fetch", "origin")
    git(work, "switch", "-c", "feat", "origin/main")
    own_work(work)
    return work


def stop_at(work, t_ms):
    d = work / ".superlite"
    d.mkdir(exist_ok=True)
    (d / "metrics.jsonl").write_text(json.dumps(
        {"ev": "stop", "t": t_ms, "agent_id": "a1", "type": "superlite:final-reviewer"}) + "\n")


def test_verdict_between_the_two_bases_still_blocks(tmp_path, log):
    import time
    now = int(time.time())
    work = stale_dated(tmp_path, now)
    stop_at(work, (now - 5400) * 1000)
    r, _ = run(work, log)
    assert json.loads(r.stdout)["decision"] == "block"


def test_verdict_after_the_origin_base_is_silent(tmp_path, log):
    import time
    now = int(time.time())
    work = stale_dated(tmp_path, now)
    stop_at(work, (now - 1800) * 1000)
    assert_silent(work, log)


def test_stale_local_main_without_origin_head_blocks_own_work(stale, log):
    git(stale, "remote", "set-head", "origin", "-d")
    git(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    r, _ = run(stale, log)
    assert json.loads(r.stdout)["decision"] == "block"
    assert "changes 6 files, 180 lines" in r.stdout


def test_no_origin_default_ref_measures_against_local(stale, log):
    git(stale, "remote", "set-head", "origin", "-d")
    git(stale, "update-ref", "-d", "refs/remotes/origin/main")
    git(stale, "switch", "-c", "feat", "main")
    own_work(stale)
    r, calls = run(stale, log)
    assert json.loads(r.stdout)["decision"] == "block"
    assert "changes 6 files, 180 lines" in r.stdout
    assert len([c for c in calls if c.startswith("for-each-ref")]) == 1


def test_failed_combined_lookup_with_both_refs_fails_open(stale, log):
    git(stale, "switch", "-c", "feat", "origin/main")
    own_work(stale)
    r, calls = run(stale, log, {"SHIM_FAIL_MB_ALL": "1"})
    assert r.returncode == 0 and r.stdout == ""
    assert len([c for c in calls if c.startswith("merge-base")]) == 1
    assert len([c for c in calls if c.startswith("for-each-ref")]) == 1
