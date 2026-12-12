"""Gitops: checkpoints and autocommit apply, run archive, trees and worktrees, ship lock, release tags, open runs."""
from __future__ import annotations

import fcntl
import json
import os
import plistlib
import re
import shutil
import shlex
import signal
import subprocess
import sys
import threading
import time
import types
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from typing import NamedTuple

import pytest

from helpers import SCRIPTS, make_plan, pt, run as hrun
from helpers.backlog import AG, VIEW, b1, issues, locked, quiet, running, sh, ship, view  # noqa: F401  (sh, quiet: fixtures)
from helpers.backlog import backlog_run_bk as bk, run as brun  # noqa: F401  (bk: fixture)
from helpers.gitops import ENV, PLAN_FIX, caller_git, git, make_repo, run, write
from helpers.reporting import REPORT
from helpers.runner import OUT
from helpers.workflow import big, final_review_check_git as frc_git, final_review_check_run as frc_run, make_run, mech_plan
from helpers.workflow import PY, repo, setup_run, wave0_plan  # noqa: F401  (repo is a fixture)
from superlite.backlog import cli as backlog_cli, ship as bsh, shipped as backlog_shipped, state as bs, undo as backlog_undo
from superlite.core import jsonfile, ship_tool, state as core_state
from superlite.fleet import lead as fleet_lead
from superlite.metrics import kinds as batch_waits
from superlite import cli
from superlite.gitops import autocommit, release_tag as rt, run_archive, ship_lock, trees, worktree as wt_l1
from superlite.orchestrator import orchestrator, predict_live, wave0
from superlite.testing import testcmd
from superlite.workflow import plan_tools, run_tests, worktree
from superlite.gitops.autocommit import FixMark
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]

cli.wire()
HOST_VARS = ("CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR", "CLAUDE_PROJECT_DIR", "CLAUDE_ENV_FILE",
             "SUPERLITE_PROJECT_DIR", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_FORK_SUBAGENT", "SUPERLITE_FLEET_WORKER",
             "SUPERLITE_FLEET_AGENT", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "T3CODE_THREAD_ID", "T3CODE_CLI_PATH",
             "SUPERLITE_DISK_FLOOR_MIN_GB")
OFF = ("SUPERLITE_DISK_FLOOR_GB", "SUPERLITE_DISK_WARN_GB", "SUPERLITE_DISK_REMEASURE_S", "SUPERLITE_FORECAST_LIVE", "SUPERLITE_MACHINE_LIMIT",
       "SUPERLITE_MACHINE_FLOOR", "SUPERLITE_MCP_CHECK", "SUPERLITE_LEAD_CAP_LIVE", "SUPERLITE_IN_PROGRESS_LIVE", "SUPERLITE_AUTH_STATUS_LIVE")

@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """The tests/scripts isolation: a test home, no host session, no live machine probes."""
    for var in OFF:
        monkeypatch.setenv(var, "0")
    for var, sub in (("SUPERLITE_HOME", "_sl_home"), ("SUPERLITE_USER_TEST_CMD", "_user_test_cmd.json"),
                     ("SUPERLITE_DERIVED_DATA_HOME", "_derived_data"), ("SUPERLITE_SCRATCH_HOME", "_scratch")):
        monkeypatch.setenv(var, str(tmp_path / sub))
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "1")
    for var in HOST_VARS:
        monkeypatch.delenv(var, raising=False)

# ---- checkpoint helpers ----
@pytest.fixture(autouse=True)
def _no_caller_git(monkeypatch):
    """The caller's git identity overrides the repo's user.name (#1790); its hook variables would reach the caller's repo."""
    for k in list(os.environ):
        if caller_git(k):
            monkeypatch.delenv(k)


def checkpoint(repo, *tasks):
    return run("commit_task", *tasks, "--plan", "plan.md", cwd=repo)


def snapshot(repo):
    return {"head": git(repo, "rev-parse", "HEAD"), "branch": git(repo, "symbolic-ref", "HEAD"),
            "status": git(repo, "status", "--porcelain", "--untracked-files=all"), "index": git(repo, "ls-files", "--stage")}


def two_tasks(repo):
    write(repo, "src/a.py", "def parse(t):\n    return t.split()\n")
    write(repo, "tests/test_a.py", "def test_p():\n    assert 1\n")
    r = checkpoint(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    write(repo, "src/b.py", "def lex(t):\n    return list(t)\n")
    r2 = checkpoint(repo, "T2")
    assert r2.returncode == 0, r2.stdout + r2.stderr
    return r.stdout.strip(), r2.stdout.strip()


def cp(repo, monkeypatch, tid, files, **contents):
    """Checkpoint `files` for `tid` in process; content keys map `s_py` to s.py, `q_txt` to q.txt, `a__b` to a/b."""
    monkeypatch.chdir(repo)
    for key, text in contents.items():
        write(repo, key.replace("__", "/").replace("_py", ".py").replace("_txt", ".txt"), text)
    return autocommit.checkpoint(tid, "parser" if tid == "T1" else "lexer", files, "plan.md")


def cpd(repo, monkeypatch, tid, contents, files=None):
    return cp(repo, monkeypatch, tid, files if files is not None else list(contents), **contents)


def subjects(repo, base):
    return git(repo, "log", "--format=%s", f"{base}..HEAD").splitlines()


def body(repo, rev):
    return git(repo, "log", "-1", "--format=%B", rev).split("\n")


def bare_repo(tmp_path, name="repo"):
    repo = tmp_path / name
    repo.mkdir()
    git(repo, "init", "-q")
    for k, v in (("user.name", "Test"), ("user.email", "test@example.com"), ("commit.gpgsign", "false")):
        git(repo, "config", k, v)
    return repo


def commit_file(repo, rel, text, msg="c"):
    write(repo, rel, text)
    git(repo, "add", "--", rel)
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


# ---- archive target (#1560) ----
def sd_checkout(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "progress.md").write_bytes(b"prog")
    return sd


def sd_plan(sd, text):
    plan = sd / "plan.md"
    plan.write_text(text)
    return plan


def test_archive_target_superlite_plans_folder_keeps_its_archive(tmp_path):
    sd = sd_checkout(tmp_path)
    d = tmp_path / "docs" / "superlite" / "plans"
    d.mkdir(parents=True)
    plan = d / "2026-12-01-x.md"
    plan.write_bytes(b"plan")
    assert run_archive.keep_in_plans(str(plan), str(sd)) == ["docs/superlite/plans/2026-12-01-x.progress.md"]
    assert not (tmp_path / "docs" / "plans").exists()
    assert run_archive.archive_target(str(plan), str(sd)) == (d.resolve(), "2026-12-01-x", "")


def test_plans_dir_picks_existing_docs_star_plans(tmp_path):
    a, b = tmp_path / "docs" / "a" / "plans", tmp_path / "docs" / "b" / "plans"
    for d, names in ((a, ["1"]), (b, ["1", "2"])):
        d.mkdir(parents=True)
        for n in names:
            (d / f"{n}.md").write_text("x")
    assert run_archive.plans_dir(tmp_path) == b
    (tmp_path / "docs" / "plans").mkdir()
    assert run_archive.plans_dir(tmp_path) == tmp_path / "docs" / "plans"
    (tmp_path / "docs" / "superpowers" / "plans").mkdir(parents=True)
    assert run_archive.plans_dir(tmp_path) == tmp_path / "docs" / "superpowers" / "plans"
    empty = tmp_path / "e"
    empty.mkdir()
    assert run_archive.plans_dir(empty) == empty / "docs" / "plans"
    assert not (empty / "docs").exists()
    # docs/docs/plans is no named folder
    t2 = tmp_path / "t2"
    a2, dd = t2 / "docs" / "a" / "plans", t2 / "docs" / "docs" / "plans"
    a2.mkdir(parents=True)
    dd.mkdir(parents=True)
    (a2 / "1.md").write_text("x")
    (a2 / "2.md").write_text("x")
    assert run_archive.plans_dir(t2) == a2


def test_archive_target_superlite_plan_takes_heading_slug(tmp_path):
    sd = sd_checkout(tmp_path)
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = sd_plan(sd, "# B502: finish archive & report\n")
    (sd / "plan.build-report.md").write_bytes(b"rmd")
    (sd / "plan.build-report.json").write_bytes(b"rjs")
    assert run_archive.archive_target(str(plan), str(sd), today="2026-12-09") == (
        tmp_path.resolve() / "docs" / "plans", "2026-12-09-b502-finish-archive-report", "")
    stem = "docs/plans/2026-12-09-b502-finish-archive-report"
    assert run_archive.keep_in_plans(str(plan), str(sd), today="2026-12-09") == [
        f"{stem}.md", f"{stem}.build-report.md", f"{stem}.build-report.json", f"{stem}.progress.md"]


@pytest.mark.parametrize("text, check", [
    ("# " + " ".join(["word"] * 16) + "\n", lambda s: 0 < len(s) <= 60 and not s.endswith("-")),
    ("no heading here\n", lambda s: s == "plan"),
])
def test_archive_target_slug(tmp_path, text, check):
    sd = sd_checkout(tmp_path)
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    _, stem, _ = run_archive.archive_target(str(sd_plan(sd, text)), str(sd), today="2026-12-09")
    assert check(stem[len("2026-12-09-"):])


def test_archive_target_superlite_named_plan_keeps_its_stem(tmp_path):
    sd = sd_checkout(tmp_path)
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    (sd / "plans").mkdir()
    plan = sd / "plans" / "foo.md"
    plan.write_text("# A heading\n")
    assert run_archive.archive_target(str(plan), str(sd), today="2026-12-09")[1] == "2026-12-09-foo"


def test_archive_target_no_plans_folder_creates_nothing(tmp_path):
    sd = sd_checkout(tmp_path)
    plan = sd_plan(sd, "# T\n")
    assert run_archive.archive_target(str(plan), str(sd)) == (
        None, "", "no plans folder in the checkout (docs/plans, docs/superpowers/plans or docs/*/plans)")
    assert run_archive.keep_in_plans(str(plan), str(sd)) == []
    assert not (tmp_path / "docs").exists()


def test_archive_none_header(tmp_path):
    sd = sd_checkout(tmp_path)
    d = tmp_path / "docs" / "plans"
    d.mkdir(parents=True)
    inside = d / "2026-12-01-x.md"
    inside.write_text("# T\n\n**Archive:** none\n\n## Task\n")
    for plan in (inside, sd_plan(sd, "# T\n\n**Archive:** none\n")):
        assert run_archive.archive_target(str(plan), str(sd)) == (None, "", "plan header **Archive:** none")
        assert run_archive.keep_in_plans(str(plan), str(sd)) == []
    assert sorted(p.name for p in d.iterdir()) == ["2026-12-01-x.md"]


def test_plan_in_any_checkout_folder_keeps_archive_beside_it(tmp_path):
    sd = sd_checkout(tmp_path)
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    d = tmp_path / "docs" / "notes"
    d.mkdir()
    plan = d / "x.md"
    plan.write_text("# T\n")
    assert run_archive.archive_target(str(plan), str(sd)) == (d.resolve(), "x", "")
    assert run_archive.keep_in_plans(str(plan), str(sd)) == ["docs/notes/x.progress.md"]


# ---- autocommit checkpoints and apply ----
def test_checkpoint_leaves_branch_index_and_tree_alone(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "def parse(t):\n    return t.split()\n")
    write(repo, "tests/test_a.py", "def test_p():\n    assert 1\n")
    write(repo, "docs/staged.md", "x\n")
    git(repo, "add", "docs/staged.md")
    before = snapshot(repo)
    r = checkpoint(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    sha = r.stdout.strip()
    assert snapshot(repo) == before
    assert git(repo, "cat-file", "-t", sha) == "commit"
    assert git(repo, "log", "-1", "--format=%s", sha) == "T1: parser"
    assert git(repo, "log", "-1", "--format=%an <%ae>", sha) == "Test <test@example.com>"
    assert "Co-Authored" not in git(repo, "log", "-1", "--format=%B", sha)
    assert git(repo, "rev-parse", f"{sha}^") == before["head"]
    assert sorted(git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", sha).split()) == ["src/a.py", "tests/test_a.py"]
    refs = git(repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/superlite").split("\n")
    assert len(refs) == 1 and refs[0].endswith(f"/T1 {sha}")
    assert f"commit T1 {sha[:10]} parser" in (repo / ".superlite" / "progress.md").read_text(encoding="utf-8")
    assert git(repo, "rev-list", "--count", "HEAD") == "1"


def test_second_checkpoint_chains_and_state_names_base(tmp_path):
    repo = make_repo(tmp_path)
    start = git(repo, "rev-parse", "HEAD")
    s1, s2 = two_tasks(repo)
    assert git(repo, "rev-parse", f"{s2}^") == s1
    assert git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", s2) == "src/b.py"
    st = json.loads((repo / ".superlite" / "checkpoints.json").read_text())
    assert st["base"] == start and st["head"] == st["base"]
    assert autocommit.base_of({"base": "abc", "head": "abc"}) == "abc"
    assert autocommit.base_of({"head": "def"}) == "def"


def test_legacy_state_without_base(tmp_path):
    repo = make_repo(tmp_path)
    start = git(repo, "rev-parse", "HEAD")
    two_tasks(repo)
    p = repo / ".superlite" / "checkpoints.json"
    st = json.loads(p.read_text())
    del st["base"]
    p.write_text(json.dumps(st))
    r = run("autocommit", "status", cwd=repo)
    assert r.returncode == 0 and f"(base {start[:10]})" in r.stdout
    assert run("autocommit", "apply", cwd=repo).returncode == 0


def test_apply_makes_one_commit_per_task_and_cleans_up(tmp_path):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    two_tasks(repo)
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0 and "applied 2 commit(s)" in r.stdout, r.stdout + r.stderr
    assert git(repo, "rev-parse", "HEAD~2") == base
    assert git(repo, "log", "--format=%s", f"{base}..HEAD").split("\n") == ["T2: lexer", "T1: parser"]
    assert "Co-Authored" not in git(repo, "log", "--format=%B", f"{base}..HEAD")
    assert git(repo, "status", "--porcelain") == "" and git(repo, "for-each-ref", "refs/superlite") == ""
    assert body(repo, "HEAD") == ["T2: lexer"]


def test_apply_replays_onto_moved_head(tmp_path):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    commit_file(repo, "README.md", "base\nmanual\n", "manual readme")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "log", "--format=%s", "-3").split("\n") == ["T2: lexer", "T1: parser", "manual readme"]
    assert git(repo, "diff", "--name-only", "HEAD~1", "HEAD").split() == ["src/b.py"]
    assert sorted(git(repo, "diff", "--name-only", "HEAD~2", "HEAD~1").split()) == ["src/a.py", "tests/test_a.py"]
    assert "manual" in git(repo, "show", "HEAD:README.md")
    assert git(repo, "status", "--porcelain") == "" and git(repo, "for-each-ref", "refs/superlite") == ""
    assert not (repo / ".superlite" / "checkpoint.index").exists()


def test_apply_replays_a_deletion(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    commit_file(repo, "src/a.py", "old\n", "add a")
    (repo / "src" / "a.py").unlink()
    write(repo, "src/a_new.py", "new\n")
    files = ["src/a.py", "src/a_new.py"]
    monkeypatch.chdir(repo)
    sha = autocommit.checkpoint("T1", "gone", files, "plan.md")
    head = commit_file(repo, "README.md", "base\nmanual\n", "manual")
    tree = autocommit.replay_tree(head, {"sha": sha, "files": files})
    names = git(repo, "ls-tree", "-r", "--name-only", tree).split()
    assert "src/a.py" not in names and "src/a_new.py" in names
    assert "manual" in git(repo, "show", f"{tree}:README.md")


def test_moved_overlap_cases(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = commit_file(repo, "src/a.py", "a\n", "a")
    monkeypatch.chdir(repo)
    assert autocommit.moved_overlap(base, base, {"src/a.py"}) == []
    write(repo, "README.md", "x\n")
    git(repo, "commit", "-q", "-am", "readme")
    assert autocommit.moved_overlap(base, git(repo, "rev-parse", "HEAD"), {"src/a.py"}) == []
    write(repo, "src/a.py", "b\n")
    git(repo, "commit", "-q", "-am", "touch a")
    assert autocommit.moved_overlap(base, git(repo, "rev-parse", "HEAD"), {"src/a.py"}) == ["src/a.py"]


def test_apply_refuses_when_moved_commit_touched_a_checkpointed_file(tmp_path):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    commit_file(repo, "README.md", "base\nmanual\n", "manual readme")
    idx = repo / ".git" / "side.index"
    env = {**os.environ, "GIT_INDEX_FILE": str(idx)}
    subprocess.run(["git", "read-tree", "HEAD"], cwd=repo, env=env, check=True)
    h = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=repo, input="user\n", text=True,
                       capture_output=True, check=True).stdout.strip()
    subprocess.run(["git", "update-index", "--add", "--cacheinfo", f"100644,{h},src/a.py"], cwd=repo, env=env, check=True)
    tree = subprocess.run(["git", "write-tree"], cwd=repo, env=env, capture_output=True, text=True, check=True).stdout.strip()
    idx.unlink()
    git(repo, "update-ref", "HEAD", git(repo, "commit-tree", tree, "-p", "HEAD", "-m", "user a"))
    git(repo, "reset", "-q", "--", "README.md")
    head = git(repo, "rev-parse", "HEAD")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode != 0 and "src/a.py" in r.stderr
    assert git(repo, "rev-parse", "HEAD") == head and git(repo, "for-each-ref", "refs/superlite") != ""


def test_apply_still_refuses_branch_change(tmp_path):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    git(repo, "checkout", "-q", "-b", "other")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode != 0 and "branch changed" in r.stderr


def test_apply_leaves_unrelated_changes_and_allows_plan_files(tmp_path):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    write(repo, "notes.txt", "mine\n")
    for name, text in (("plan.review.md", "review\n"), ("plan.report.md", "report\n"), ("plan.report.json", "{}\n")):
        write(repo, name, text)
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "rev-list", "--count", "HEAD") == "3"
    assert "notes.txt" not in git(repo, "ls-tree", "-r", "--name-only", "HEAD")
    assert (repo / "notes.txt").read_text() == "mine\n"
    assert any("left uncommitted" in ln and "notes.txt" in ln for ln in r.stdout.splitlines())


def test_apply_allows_nested_plan_files(tmp_path):
    repo = make_repo(tmp_path)
    commit_file(repo, "docs/plans/p.md", (PLAN_FIX / "plan.md").read_text(encoding="utf-8"), "plan")
    write(repo, "src/a.py", "def parse(t):\n    return t.split()\n")
    write(repo, "tests/test_a.py", "def test_p():\n    assert 1\n")
    r = run("commit_task", "T1", "--plan", "docs/plans/p.md", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    write(repo, "docs/plans/other.md", "x\n")
    write(repo, "docs/plans/p.review.md", "review\n")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    left = [ln for ln in r.stdout.splitlines() if "left uncommitted" in ln]
    assert len(left) == 1 and "docs/plans/other.md" in left[0] and "p.review.md" not in left[0]
    assert "docs/plans/other.md" not in git(repo, "ls-tree", "-r", "--name-only", "HEAD")


def test_clean_removes_refs(tmp_path):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    assert run("autocommit", "clean", cwd=repo).returncode == 0
    assert git(repo, "for-each-ref", "refs/superlite") == ""
    assert not (repo / ".superlite" / "checkpoints.json").exists()


def test_switch_file_and_env_override(tmp_path):
    repo = make_repo(tmp_path)
    env = {k: v for k, v in ENV.items() if k != "SUPERLITE_AUTOCOMMIT"}

    def status(e=env):
        return run("autocommit", "status", cwd=repo, env=e).stdout
    assert "autocommit: off" in status()
    assert run("autocommit", "on", cwd=repo, env=env).returncode == 0
    assert json.loads((repo / ".superlite" / "autocommit.json").read_text()) == {"autocommit": True}
    assert "autocommit: on" in status()
    assert "autocommit: off" in status({**env, "SUPERLITE_AUTOCOMMIT": "0"})
    run("autocommit", "off", cwd=repo, env=env)
    assert "autocommit: on" in status({**env, "SUPERLITE_AUTOCOMMIT": "1"})
    assert "autocommit: off" in status()


def test_autocommit_on_makes_a_real_commit_and_no_refs(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "def parse(t):\n    return t.split()\n")
    write(repo, "tests/test_a.py", "def test_p():\n    assert 1\n")
    r = run("commit_task", "T1", "--plan", "plan.md", cwd=repo, env={**ENV, "SUPERLITE_AUTOCOMMIT": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip() == git(repo, "rev-parse", "HEAD")
    assert git(repo, "for-each-ref", "refs/superlite") == ""


def test_finish_says_nothing_was_committed(tmp_path):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    r = run("finish", cwd=repo)
    assert r.returncode == 0, r.stderr
    for s in ("NOTHING WAS COMMITTED", "changed files: 3", "sl autocommit apply", "refs/superlite/", "sl autocommit clean"):
        assert s in r.stdout
    assert "NOTHING WAS COMMITTED" not in run("finish", cwd=repo, env={**ENV, "SUPERLITE_AUTOCOMMIT": "1"}).stdout


def test_apply_replays_unborn_base_and_odd_paths(tmp_path, monkeypatch):
    repo = bare_repo(tmp_path)
    monkeypatch.chdir(repo)
    write(repo, "my dir/a b.py", "x\n")
    write(repo, "café[1].py", "y\n")
    files = ["my dir/a b.py", "café[1].py"]
    sha = autocommit.checkpoint("T1", "odd", files, "plan.md")
    write(repo, "README.md", "r\n")
    git(repo, "add", "README.md")
    git(repo, "commit", "-q", "-m", "manual")
    head = git(repo, "rev-parse", "HEAD")
    assert autocommit.moved_overlap("", head, set(files)) == []
    tree = autocommit.replay_tree(head, {"sha": sha, "files": files})
    names = git(repo, "-c", "core.quotepath=off", "ls-tree", "-r", "--name-only", tree).split("\n")
    assert sorted(names) == sorted(files + ["README.md"])
    git(repo, "add", "my dir/a b.py")
    git(repo, "commit", "-q", "-m", "user a")
    assert autocommit.moved_overlap("", git(repo, "rev-parse", "HEAD"), set(files)) == ["my dir/a b.py"]


SESSION = "Claude-Session: https://claude.ai/code/session_01"


def test_apply_trailer_goes_on_every_commit_in_order(tmp_path):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    two_tasks(repo)
    r = run("autocommit", "apply", "--trailer", SESSION, "--trailer=Reviewed-by:Ann <a@x.org>", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "log", "--format=%s", f"{base}..HEAD").split("\n") == ["T2: lexer", "T1: parser"]
    for rev, title in (("HEAD", "T2: lexer"), ("HEAD~1", "T1: parser")):
        assert body(repo, rev) == [title, "", SESSION, "Reviewed-by: Ann <a@x.org>"]
        assert git(repo, "log", "-1", "--format=%(trailers:key=Claude-Session,valueonly)", rev) == "https://claude.ai/code/session_01"
    assert git(repo, "for-each-ref", "refs/superlite") == ""


def test_apply_trailer_with_no_squash_and_plan_anywhere(tmp_path):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    two_tasks(repo)
    r = run("autocommit", "apply", "--trailer", SESSION, "--plan", "plan.md", "--no-squash",
            "--trailer", "  X-Run:   b96  ", "--trailer", SESSION, cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "rev-list", "--count", f"{base}..HEAD") == "2"
    for rev, title in (("HEAD", "T2: lexer"), ("HEAD~1", "T1: parser")):
        assert body(repo, rev) == [title, "", SESSION, "X-Run: b96", SESSION]


def test_apply_refuses_a_bad_trailer_before_any_change(tmp_path):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    head, refs = git(repo, "rev-parse", "HEAD"), git(repo, "for-each-ref", "refs/superlite")
    bad = [["--trailer"], ["--trailer", "--no-squash"], ["--trailer="], ["--trailer", "no colon here"],
           ["--trailer", "Bad Key: v"], ["--trailer", "-Key: v"], ["--trailer", "Key:   "],
           ["--trailer", "Key: a\nb"], ["--trailer", "Key: a\rb"], ["--trailer", "--plan", "plan.md", SESSION],
           ["--trailer", "--plan=plan.md", SESSION], [SESSION, "--trailer", SESSION]]
    for i, args in enumerate(bad):
        r = run("autocommit", "apply", *args, cwd=repo)
        assert r.returncode == 2 and "usage:" in r.stderr and "applied" not in r.stdout, (args, r.stdout, r.stderr)
        if i < len(bad) - 1:
            assert "--trailer" in r.stderr.split("usage:")[0], args
        assert git(repo, "rev-parse", "HEAD") == head and git(repo, "for-each-ref", "refs/superlite") == refs, args
        assert (repo / ".superlite" / "checkpoints.json").exists(), args


# ---- autocommit baseline (#1698) ----
@pytest.fixture
def brepo(tmp_path):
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


def head10(repo):
    return git(repo, "rev-parse", "HEAD")[:10]


def record_off(repo, monkeypatch, files, plan="plan.md"):
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    autocommit.record("T1", "t", files, plan)


def test_baseline_clean_and_checkpointed_trees(brepo):
    assert baseline(brepo) == (0, [f"baseline: HEAD {head10(brepo)}"], "")
    sha = task_t1(brepo)
    assert git(brepo, "status", "--porcelain") != ""
    assert baseline(brepo) == (0, [f"baseline: HEAD {head10(brepo)} + 2 checkpointed files at {sha[:10]}"], "")


def test_baseline_command_changes_get_one_line_each(brepo):
    sha = task_t1(brepo)
    write(brepo, "src/a.py", "a = 2\n")
    write(brepo, "fixtures/out.json", "{}\n")
    write(brepo, "src/old.py", "old = 2\n")
    (brepo / "bin" / "run.sh").unlink()
    rc, out, _ = baseline(brepo)
    assert rc == 1 and out[1:] == ["restore HEAD:bin/run.sh", "chmod +x bin/run.sh", "delete fixtures/out.json",
                                   f"restore {sha}:src/a.py", "restore HEAD:src/old.py"]
    (brepo / "tests" / "test_a.py").unlink()
    assert f"restore {sha}:tests/test_a.py" in baseline(brepo)[1]


def _bl_mode(r):
    (r / "bin" / "run.sh").chmod(0o644)
    (r / "src" / "old.py").chmod(0o755)


def _bl_space(r):
    write(r, "docs/my file.txt", "x\n")


def _bl_old(r):
    write(r, "src/old.py", "old = 2\n")


def _bl_staged(r):
    write(r, "src/old.py", "old = 2\n")
    git(r, "add", "src/old.py")
    write(r, "src/old.py", "old = 1\n")


def _bl_link(r):
    (r / "link").symlink_to("README.md")
    git(r, "add", "link")
    git(r, "commit", "-q", "-m", "link")
    (r / "link").unlink()


def _bl_backslash(r):
    write(r, "a\\b.txt", "x\n")


def _bl_filemode_off(r):
    git(r, "config", "core.fileMode", "false")
    (r / "bin" / "run.sh").chmod(0o644)
    write(r, "bin/run.sh", "#!/bin/sh\necho changed\n")


@pytest.mark.parametrize("change, want", [
    (_bl_old, ["restore HEAD:src/old.py"]),
    (_bl_mode, ["chmod +x bin/run.sh", "chmod -x src/old.py"]),
    (_bl_space, ["delete docs/my file.txt"]),
    (_bl_staged, ["staged src/old.py"]),
    (_bl_link, ["symlink link"]),
    (_bl_backslash, ["delete a\\b.txt"]),
    (_bl_filemode_off, ["restore HEAD:bin/run.sh"]),
])
def test_baseline_lists_changes_against_head(brepo, change, want):
    change(brepo)
    rc, out, _ = baseline(brepo)
    assert rc == 1 and out[1:] == want


def test_baseline_run_files_are_skipped(brepo, monkeypatch):
    task_t1(brepo)
    write(brepo, "plan.progress.md", "- T1 done\n")
    write(brepo, ".superlite/notes.md", "x\n")
    write(brepo, "src/__pycache__/a.cpython-312.pyc", "x")
    assert baseline(brepo)[0] == 0
    write(brepo, "plan.d/x.txt", "x = 1\n")
    record_off(brepo, monkeypatch, ["plan.d"])
    write(brepo, "plan.d/x.txt", "x = 2\n")
    assert baseline(brepo)[0] == 0


def test_baseline_state_of_another_plan_is_ignored(brepo, monkeypatch):
    write(brepo, "src/a.py", "a = 1\n")
    record_off(brepo, monkeypatch, ["src/a.py"], "other.md")
    assert baseline(brepo) == (1, [f"baseline: HEAD {head10(brepo)}", "restore HEAD:src/a.py"], "")


def test_baseline_is_read_only(brepo):
    task_t1(brepo)
    write(brepo, "src/a.py", "a = 2\n")
    p = brepo / "src" / "old.py"
    st = os.stat(p)
    os.utime(p, (st.st_atime + 10, st.st_mtime + 10))

    def snap():
        return (git(brepo, "status", "--porcelain"), git(brepo, "for-each-ref"), git(brepo, "ls-files", "--stage"),
                (brepo / ".superlite" / "checkpoints.json").read_bytes(), (brepo / ".git" / "index").read_bytes())
    before = snap()
    baseline(brepo)
    assert snap()[:4] == before[:4]
    assert (brepo / ".git" / "index").read_bytes() == before[4]


def test_baseline_errors_exit_2(brepo):
    rc, _, err = baseline(brepo, "extra")
    assert rc == 2 and "usage" in err
    write(brepo, "bad\nname.txt", "x\n")
    rc, _, err = baseline(brepo)
    assert rc == 2 and 'baseline: path with a newline: "bad\\nname.txt"' in err
    (brepo / "bad\nname.txt").unlink()
    task_t1(brepo)
    r = run("autocommit", "baseline", "--plan", "nosuch.md", cwd=brepo)
    assert r.returncode == 2 and r.stdout == "" and "baseline: plan not found: nosuch.md" in r.stderr
    st = brepo / ".superlite" / "checkpoints.json"
    data = json.loads(st.read_text())
    data["entries"][-1]["sha"] = "0" * 40
    st.write_text(json.dumps(data))
    rc, _, err = baseline(brepo)
    assert rc == 2 and f"baseline: checkpoint {'0' * 40} not found" in err


def test_baseline_failed_git_call_exits_2(brepo):
    (brepo / ".git" / "index").write_bytes(b"garbage")
    rc, out, err = baseline(brepo)
    assert rc == 2 and out == [] and err.startswith("git status --porcelain failed:")


def test_baseline_run_folder_without_a_plan_file_keeps_the_no_plan_fallback(brepo):
    (brepo / "runs").mkdir()
    r = run("autocommit", "baseline", "--plan", "runs", cwd=brepo)
    assert r.returncode == 0 and r.stdout.splitlines() == [f"baseline: HEAD {head10(brepo)}"], r.stderr


def test_baseline_symlinks(brepo, tmp_path):
    target = tmp_path / "outside.txt"
    target.write_text("keep\n")
    (brepo / "src" / "old.py").unlink()
    (brepo / "src" / "old.py").symlink_to(target)
    other = tmp_path / "other"
    other.mkdir()
    (other / "run.sh").write_text("#!/bin/sh\necho hi\n")
    (brepo / "bin" / "run.sh").unlink()
    (brepo / "bin").rmdir()
    (brepo / "bin").symlink_to(other)
    rc, out, _ = baseline(brepo)
    assert rc == 1 and out[1:] == ["delete bin", "restore HEAD:bin/run.sh", "chmod +x bin/run.sh",
                                   "delete src/old.py", "restore HEAD:src/old.py"]
    assert target.read_text() == "keep\n"


def test_baseline_restore_through_an_ignored_symlink_is_blocked(brepo, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    write(brepo, ".gitignore", "bin\n")
    git(brepo, "add", ".gitignore")
    git(brepo, "commit", "-q", "-m", "ignore")
    (brepo / "bin" / "run.sh").unlink()
    (brepo / "bin").rmdir()
    (brepo / "bin").symlink_to(other)
    rc, out, _ = baseline(brepo)
    assert rc == 1 and out[1:] == ["blocked bin/run.sh"]


def test_baseline_folder_where_the_baseline_holds_a_file_is_blocked(brepo):
    (brepo / "src" / "old.py").unlink()
    write(brepo, "src/old.py/x.txt", "x\n")
    rc, out, _ = baseline(brepo)
    assert rc == 1 and out[1:] == ["blocked src/old.py", "delete src/old.py/x.txt"]
    (brepo / "src" / "old.py" / "x.txt").unlink()
    assert baseline(brepo)[1][1:] == ["blocked src/old.py"]


def test_baseline_checkpointed_folder_child_recreated_and_quote_name(brepo, monkeypatch):
    commit_file(brepo, "src/pkg/x.py", "x = 1\n", "pkg")
    (brepo / "src" / "pkg" / "x.py").unlink()
    (brepo / "src" / "pkg").rmdir()
    record_off(brepo, monkeypatch, ["src/pkg"])
    write(brepo, "src/pkg/x.py", "x = 1\n")
    rc, out, _ = baseline(brepo)
    assert rc == 1 and out[1:] == ["delete src/pkg/x.py"]


def test_baseline_name_starting_with_a_quote_is_hashed(brepo, monkeypatch):
    commit_file(brepo, '"q.txt', "q\n", "quote")
    record_off(brepo, monkeypatch, ['"q.txt'])
    rc, out, err = baseline(brepo)
    assert rc == 0 and len(out) == 1, (out, err)


# ---- apply writes no empty commit (#403) ----
def test_apply_skips_restored_task(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    cpd(repo, monkeypatch, "T1", {"README.md": "v1\n"})
    cpd(repo, monkeypatch, "T1", {"README.md": "base\n"})
    cpd(repo, monkeypatch, "T2", {"b.py": "b\n"})
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert subjects(repo, base) == ["T2: lexer"]
    assert "apply: skipped T1: parser (no change left)" in r.stdout and "applied 1 commit(s) on " in r.stdout
    assert "- T1: parser" not in r.stdout
    assert git(repo, "status", "--porcelain") == "" and git(repo, "for-each-ref", "refs/superlite") == ""


@pytest.mark.parametrize("restore", ["readme", "new_file"])
def test_apply_every_task_restored_leaves_head(tmp_path, monkeypatch, restore):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    if restore == "readme":
        cpd(repo, monkeypatch, "T1", {"README.md": "v1\n"})
        cpd(repo, monkeypatch, "T1", {"README.md": "base\n"})
    else:
        cpd(repo, monkeypatch, "T1", {"n.py": "n\n"})
        (repo / "n.py").unlink()
        cpd(repo, monkeypatch, "T1", {}, files=["n.py"])
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "rev-parse", "HEAD") == base
    assert "applied 0 commit(s) on " in r.stdout and "apply: skipped T1: parser (no change left)" in r.stdout
    assert git(repo, "status", "--porcelain") == "" and git(repo, "for-each-ref", "refs/superlite") == ""
    assert not (repo / ".superlite" / "checkpoints.json").exists()


def test_no_squash_skips_unchanged_but_keeps_revert(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    cpd(repo, monkeypatch, "T1", {"README.md": "base\n"})
    cpd(repo, monkeypatch, "T2", {"b.py": "b\n"})
    r = run("autocommit", "apply", "--no-squash", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert subjects(repo, base) == ["T2: lexer"] and "apply: skipped T1: parser (no change left)" in r.stdout
    base = git(repo, "rev-parse", "HEAD")
    cpd(repo, monkeypatch, "T1", {"README.md": "v1\n"})
    cpd(repo, monkeypatch, "T1", {"README.md": "base\n"})
    r = run("autocommit", "apply", "--no-squash", cwd=repo)
    assert subjects(repo, base) == ["T1: parser", "T1: parser"] and "skipped" not in r.stdout


def test_unborn_head_all_skipped_stays_unborn(tmp_path, monkeypatch):
    repo = bare_repo(tmp_path, "u")
    monkeypatch.chdir(repo)
    write(repo, "n.py", "n\n")
    autocommit.checkpoint("T1", "parser", ["n.py"], "plan.md")
    (repo / "n.py").unlink()
    autocommit.checkpoint("T1", "parser", ["n.py"], "plan.md")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD"], cwd=repo, capture_output=True).returncode != 0
    assert "applied 0 commit(s) on " in r.stdout and "apply: skipped T1: parser (no change left)" in r.stdout


def test_moved_head_skips_restored_task(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    cpd(repo, monkeypatch, "T1", {"a.py": "v1\n"})
    (repo / "a.py").unlink()
    cpd(repo, monkeypatch, "T1", {}, files=["a.py"])
    cpd(repo, monkeypatch, "T2", {"b.py": "b\n"})
    moved = commit_file(repo, "other.txt", "o\n", "moved")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert subjects(repo, moved) == ["T2: lexer"] and "applied 1 commit(s) on " in r.stdout


# ---- final tree (#1375, #1623) ----
def interleave(repo, monkeypatch):
    cp(repo, monkeypatch, "T1", ["s.py", "a.py"], s_py="1\n", a_py="a\n")
    cp(repo, monkeypatch, "T2", ["s.py", "b.py"], s_py="2\n", b_py="b\n")
    cp(repo, monkeypatch, "T1", ["s.py"], s_py="3\n")


def test_interleave_commits_each_task_from_final_tree(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    interleave(repo, monkeypatch)
    last_tree = git(repo, "rev-parse", f"{autocommit.load_state()['entries'][-1]['sha']}^{{tree}}")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert subjects(repo, base) == ["T2: lexer", "T1: parser"]
    assert git(repo, "show", "HEAD~1:s.py") == "3" and git(repo, "show", "HEAD~1:a.py") == "a"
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
    assert git(repo, "show", "HEAD:s.py") == "2" and git(repo, "show", "HEAD:a.py") == "a"
    assert "apply: skipped" in r.stdout and "lexer" in r.stdout


def test_no_squash_interleave_keeps_checkpoints(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    interleave(repo, monkeypatch)
    assert run("autocommit", "apply", "--no-squash", cwd=repo).returncode == 0
    assert len(subjects(repo, base)) == 3 and git(repo, "show", "HEAD~2:s.py") == "1"


def drop(repo, monkeypatch):
    cp(repo, monkeypatch, "T1", ["secret.txt"], secret_txt="private\n")
    (repo / "secret.txt").unlink()
    cp(repo, monkeypatch, "T2", ["secret.txt", "twin.txt"], twin_txt="pseudo\n")


def private_then_pseudo(repo, monkeypatch):
    cp(repo, monkeypatch, "T1", ["q.txt"], q_txt="private\n")
    cp(repo, monkeypatch, "T2", ["q.txt"], q_txt="pseudo\n")


def history_p(repo, base):
    return git(repo, "log", "-p", f"{base}..HEAD")


def fx(repo, monkeypatch, files, ids, tid="T1", summary=None, **contents):
    monkeypatch.chdir(repo)
    for rel, text in contents.items():
        write(repo, rel.replace("_py", ".py"), text)
    summary = summary if summary is not None else f"{files[0][0]} breaks"
    return autocommit.record(tid, "parser", files, "plan.md", fix=FixMark(tuple(ids), summary))


def test_dropped_file_never_lands(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    drop(repo, monkeypatch)
    entries = autocommit.load_state()["entries"]
    assert autocommit.dropped_files(base, entries, entries[-1]["sha"]) == ["secret.txt"]
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "log", "--format=%H", f"{base}..HEAD", "--", "secret.txt") == ""
    assert git(repo, "show", "HEAD:twin.txt") == "pseudo"
    assert ("apply: secret.txt in an earlier checkpoint but not in the final tree: "
            "each task committed from the final tree") in r.stdout


def test_tracked_file_private_then_deleted(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = commit_file(repo, "q.txt", "public\n", "q")
    cp(repo, monkeypatch, "T1", ["q.txt"], q_txt="private\n")
    (repo / "q.txt").unlink()
    cp(repo, monkeypatch, "T2", ["q.txt", "twin.txt"], twin_txt="x\n")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "private" not in history_p(repo, base) and "apply: q.txt in an earlier checkpoint" in r.stdout


def test_base_file_deleted_is_not_dropped(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    commit_file(repo, "q.txt", "public\n", "q")
    (repo / "q.txt").unlink()
    cp(repo, monkeypatch, "T1", ["q.txt"])
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0 and "not in the final tree" not in r.stdout, r.stdout + r.stderr


def test_file_replaced_by_folder(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    cp(repo, monkeypatch, "T1", ["a"], a="file\n")
    (repo / "a").unlink()
    cp(repo, monkeypatch, "T2", ["a", "a/b"], a__b="b\n")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "show", "HEAD:a/b") == "b"
    for sha in git(repo, "log", "--format=%H", f"{base}..HEAD").split():
        assert "100644 blob" not in git(repo, "ls-tree", sha, "--", "a")


def test_final_tree_flag_hides_intermediate_content(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    private_then_pseudo(repo, monkeypatch)
    r = run("autocommit", "apply", "--final-tree", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "private" not in history_p(repo, base)
    assert "--final-tree: each task committed from the final tree" in r.stdout


def test_plain_apply_keeps_per_task_content(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    private_then_pseudo(repo, monkeypatch)
    assert run("autocommit", "apply", cwd=repo).returncode == 0
    assert git(repo, "show", "HEAD~1:q.txt") == "private"


def test_final_tree_keeps_fix_groups(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    fx(repo, monkeypatch, ["a.py", "b.py"], ["F-T1-1"], a_py="a\n", b_py="1\n")
    fx(repo, monkeypatch, ["b.py"], ["F-T1-2"], b_py="2\n")
    r = run("autocommit", "apply", "--final-tree", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert subjects(repo, base) == ["T1: fix: a breaks"]
    assert git(repo, "show", "HEAD:b.py") == "2" and git(repo, "show", "HEAD:a.py") == "a"
    assert "apply: skipped T1: fix: b breaks (no change left)" in r.stdout


def test_no_squash_warns_on_dropped_file(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    drop(repo, monkeypatch)
    r = run("autocommit", "apply", "--no-squash", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert ("apply: warning: --no-squash commits secret.txt, which the final tree no longer holds; "
            "apply without --no-squash keeps them out of every commit") in r.stderr
    assert len(subjects(repo, base)) == 2


def test_final_tree_option_refusals(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    private_then_pseudo(repo, monkeypatch)
    head, state = git(repo, "rev-parse", "HEAD"), (repo / ".superlite/checkpoints.json").read_text()
    r = run("autocommit", "apply", "--final-tree", "--no-squash", cwd=repo)
    assert r.returncode == 2 and "apply: --final-tree and --no-squash cannot be combined" in r.stderr
    assert git(repo, "rev-parse", "HEAD") == head and (repo / ".superlite/checkpoints.json").read_text() == state
    r = run("autocommit", "trailers", "--final-tree", cwd=repo)
    assert r.returncode == 2 and "trailers: unknown option --final-tree" in r.stderr


# ---- fix commits (#1605) ----
FIX_PLAN = """# Plan

**Commit:** {type}({scope}): {ticket} {title}

## Tasks

### T12 history
**Type:** feat
**Scope:** history
**Ticket:** PIX-2654
**Owns:** a.py
"""


def test_fix_subject_examples(tmp_path):
    long = "History flips on every live change; every reader re-renders"
    assert autocommit.fix_subject("T12", FixMark(("F-T12-4",), long), None) == "T12: fix: History flips on every live change"
    assert autocommit.fix_subject("T12", FixMark(("F-T12-4", "F-T12-5"), "Cache grows."), None) == "T12: fix: Cache grows (+1 more)"
    assert autocommit.fix_subject("T12", FixMark(("F-T12-4", "F-T12-5"), ""), None) == "T12: fix: F-T12-4, F-T12-5"
    plan = tmp_path / "plan.md"
    plan.write_text(FIX_PLAN)
    got = autocommit.fix_subject("T12", FixMark(("F-T12-4",), "History flips on every live change"), plan)
    assert got == "fix(history): PIX-2654 History flips on every live change"
    cut = autocommit.fix_subject("T1", FixMark(("F-1",), " ".join(["word"] * 25)), None)[len("T1: fix: "):]
    assert len(cut) <= 72 and cut == " ".join(["word"] * 14)
    entries = [{"task": "T12", "title": "x", "fix": {"ids": ["F-T12-4"], "summary": "History flips"}}, {"task": "T12", "title": "y"}]
    assert autocommit.entry_subjects(entries, plan) == ["fix(history): PIX-2654 History flips", "feat(history): PIX-2654 history"]
    assert autocommit.entry_fix({"task": "T1", "fix": {"ids": ["F-T1-1"], "summary": "a breaks"}}) == FixMark(("F-T1-1",), "a breaks")
    assert autocommit.entry_fix({"task": "T1"}) is None


def test_record_stores_fix_mark(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    fx(repo, monkeypatch, ["a.py"], ["F-T1-1"], a_py="1\n")
    e = autocommit.load_state()["entries"][-1]
    assert e["fix"] == {"ids": ["F-T1-1"], "summary": "a breaks"} and e["title"] == "T1: fix: a breaks"


def _fix_after_task(repo, mp):
    cp(repo, mp, "T1", ["a.py"], a_py="1\n")
    fx(repo, mp, ["a.py"], ["F-T1-1"], a_py="2\n")


def _fix_then_task(repo, mp):
    fx(repo, mp, ["a.py"], ["F-T1-1"], a_py="1\n")
    cp(repo, mp, "T1", ["b.py"], b_py="b\n")


def _two_findings(repo, mp):
    fx(repo, mp, ["a.py"], ["F-T1-1"], a_py="1\n")
    fx(repo, mp, ["b.py"], ["F-T1-2"], b_py="b\n")


def _group_around_other(repo, mp):
    fx(repo, mp, ["a.py"], ["F-T1-1"], a_py="1\n")
    cp(repo, mp, "T2", ["c.py"], c_py="c\n")
    cp(repo, mp, "T1", ["a.py"], a_py="2\n")


def _same_fix_twice(repo, mp):
    fx(repo, mp, ["a.py"], ["F-T1-1"], a_py="1\n")
    fx(repo, mp, ["a.py", "b.py"], ["F-T1-1"], a_py="2\n", b_py="b\n")


@pytest.mark.parametrize("setup, args, want", [
    (_fix_after_task, (), ["T1: parser"]),
    (_fix_then_task, (), ["T1: fix: a breaks"]),
    (_two_findings, (), ["T1: fix: b breaks", "T1: fix: a breaks"]),
    (_group_around_other, (), ["T2: lexer", "T1: fix: a breaks"]),
    (_same_fix_twice, (), ["T1: fix: a breaks"]),
    (_fix_then_task, ("--no-squash",), ["T1: parser", "T1: fix: a breaks"]),
])
def test_fix_groups(tmp_path, monkeypatch, setup, args, want):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    setup(repo, monkeypatch)
    r = run("autocommit", "apply", *args, cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert subjects(repo, base) == want
    if setup is _fix_then_task and not args:
        assert sorted(git(repo, "show", "--name-only", "--format=", "HEAD").split()) == ["a.py", "b.py"]
    if setup is _same_fix_twice:
        assert git(repo, "show", "HEAD:a.py") == "2" and git(repo, "show", "HEAD:b.py") == "b"


def nested_commit(repo, text):
    sub = repo / "sub"
    sub.mkdir(exist_ok=True)
    if not (sub / ".git").exists():
        git(sub, "init", "-q")
    (sub / "f.txt").write_text(text)
    git(sub, "add", "-A")
    git(sub, "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "commit", "-q", "-m", text)
    return git(sub, "rev-parse", "HEAD")


def test_final_tree_keeps_submodule_update(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    nested_commit(repo, "one")
    cp(repo, monkeypatch, "T1", ["sub", "a.py"], a_py="a\n")
    new = nested_commit(repo, "two")
    cp(repo, monkeypatch, "T2", ["sub"])
    r = run("autocommit", "apply", "--final-tree", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "ls-tree", "HEAD", "sub").split()[:3] == ["160000", "commit", new]


def test_apply_refuses_when_head_gains_file_where_checkpoint_needs_folder(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    cp(repo, monkeypatch, "T1", ["a/b"], a__b="1\n")
    blob = git(repo, "hash-object", "-w", "README.md")
    git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},a")
    git(repo, "commit", "-q", "-m", "adds a")
    head = git(repo, "rev-parse", "HEAD")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode != 0 and "need a folder: a;" in r.stderr
    assert git(repo, "rev-parse", "HEAD") == head and git(repo, "show", "HEAD:a") == "base"


def test_status_matches_interleave_fallback_of_apply(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    for n, tid in enumerate(["T1", "T2", "T1", "T3"], 1):
        cp(repo, monkeypatch, tid, ["q.txt"], **{"q.txt": f"{n}\n"})
    status = run("autocommit", "status", cwd=repo)
    assert status.returncode == 0 and "earlier version" not in status.stdout, status.stdout + status.stderr
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "tasks interleave on q.txt" in r.stdout
    assert subjects(repo, base) == ["T1: parser"] and git(repo, "show", "HEAD:q.txt") == "4"


# ---- held files (#671) ----
@pytest.fixture
def off_repo(tmp_path, monkeypatch):
    r = make_repo(tmp_path)
    monkeypatch.chdir(r)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    return r


def test_held_files(off_repo, tmp_path, monkeypatch):
    repo = off_repo
    assert autocommit.held_files(repo) == {"covered": [], "edited": []}
    write(repo, "a.py", "a = 1\n")
    write(repo, "b.py", "b = 1\n")
    write(repo, "c.py", "c = 1\n")
    autocommit.record("T1", "t", ["a.py", "b.py"], "plan.md")
    autocommit.record("T2", "t", ["c.py"], "plan.md")
    assert autocommit.held_files(repo) == {"covered": ["a.py", "b.py", "c.py"], "edited": []}
    write(repo, "b.py", "b = 2\n")
    (repo / "c.py").unlink()
    st = repo / ".superlite/checkpoints.json"
    before = (git(repo, "status", "--porcelain"), git(repo, "for-each-ref", "refs/superlite"), st.read_bytes())
    here = autocommit.held_files(repo)
    assert here == {"covered": ["a.py"], "edited": ["b.py", "c.py"]}
    assert (git(repo, "status", "--porcelain"), git(repo, "for-each-ref", "refs/superlite"), st.read_bytes()) == before
    assert not (repo / ".superlite/checkpoint.index").exists()
    (tmp_path / "elsewhere").mkdir()
    monkeypatch.chdir(tmp_path / "elsewhere")
    assert autocommit.held_files(repo) == here
    st.write_text("{")
    assert autocommit.held_files(repo) == {"covered": [], "edited": []}


# ---- commit hooks on apply (#709) ----
GIT_VERSION = autocommit.git_version(subprocess.run(["git", "--version"], capture_output=True, text=True).stdout)


def hooks(repo, tmp_path, **scripts):
    """Write each hook (`pre_commit` is pre-commit) into tmp_path/hooks and point core.hooksPath at it."""
    d = tmp_path / "hooks"
    d.mkdir(exist_ok=True)
    for name, text in scripts.items():
        p = d / name.replace("_", "-")
        p.write_text("#!/bin/sh\n" + text + "\n", encoding="utf-8")
        p.chmod(0o755)
    git(repo, "config", "core.hooksPath", str(d))
    return d


def hook_state(repo):
    return {"head": git(repo, "rev-parse", "HEAD"), "index": git(repo, "ls-files", "--stage"),
            "refs": git(repo, "for-each-ref", "refs/superlite"),
            "checkpoints": (repo / ".superlite" / "checkpoints.json").read_text(encoding="utf-8")}


def test_git_version_and_clean_message():
    assert autocommit.git_version("git version 2.54.0 (Apple Git-157)") == (2, 54)
    assert autocommit.git_version("git version 2.30.1") == (2, 30)
    assert autocommit.git_version("no version here") == (0, 0)
    assert autocommit.clean_message("T1: parser\n\n\nChange-Id: I1  \n\n") == "T1: parser\n\nChange-Id: I1\n"
    assert autocommit.clean_message("\n\nT1: parser") == "T1: parser\n"
    assert autocommit.clean_message(" \n\n") == ""


@pytest.mark.parametrize("scripts, err", [
    ({"pre_commit": 'echo "pre-commit says no"\nexit 1'},
     ["pre-commit says no", "apply: the pre-commit hook failed (exit 1) for T1: parser; HEAD and the checkpoints are unchanged: "
      "fix the cause, then rerun `sl autocommit apply`"]),
    ({"pre_commit": "if git ls-files --error-unmatch src/b.py >/dev/null 2>&1; then exit 3; fi"},
     ["apply: the pre-commit hook failed (exit 3) for T2: lexer;"]),
    ({"commit_msg": 'echo "message rejected"; exit 1'},
     ["message rejected", "apply: the commit-msg hook failed (exit 1) for T1: parser;"]),
    ({"pre_commit": "git rm -q --cached tests/test_a.py"},
     ["apply: the pre-commit hook changed the staged files for T1: parser: tests/test_a.py;"]),
    ({"commit_msg": ': > "$1"'},
     ["apply: the commit message for T1: parser is empty after the commit-msg hook; HEAD and the checkpoints are unchanged"]),
])
def test_failing_hook_stops_apply_and_keeps_state(tmp_path, scripts, err):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    hooks(repo, tmp_path, **scripts)
    before = hook_state(repo)
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 1, r.stdout + r.stderr
    for e in err:
        assert e in r.stderr
    assert hook_state(repo) == before
    assert not (repo / ".superlite" / "apply-hook.index").exists()
    assert (repo / "tests" / "test_a.py").exists()


def test_rerun_after_the_hook_fix_applies_the_same_checkpoints(tmp_path):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    two_tasks(repo)
    d = hooks(repo, tmp_path, pre_commit="exit 1")
    assert run("autocommit", "apply", cwd=repo).returncode == 1
    (d / "pre-commit").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0 and "applied 2 commit(s)" in r.stdout, r.stdout + r.stderr
    assert git(repo, "log", "--format=%s", f"{base}..HEAD").split("\n") == ["T2: lexer", "T1: parser"]
    assert git(repo, "for-each-ref", "refs/superlite") == ""


def test_hooks_run_in_git_order_with_the_temporary_index(tmp_path):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    log = tmp_path / "log"
    hooks(repo, tmp_path,
          pre_commit=f'echo "pre-commit $GIT_INDEX_FILE $(git ls-files | tr "\\n" " ")" >> "{log}"',
          prepare_commit_msg=f'echo "prepare-commit-msg $2 $(head -n 1 "$1")" >> "{log}"',
          commit_msg=f'echo "commit-msg $(head -n 1 "$1")" >> "{log}"',
          post_commit=f'echo "post-commit" >> "{log}"')
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    lines = log.read_text(encoding="utf-8").splitlines()
    assert [ln.split()[0] for ln in lines] == ["pre-commit", "prepare-commit-msg", "commit-msg",
                                               "pre-commit", "prepare-commit-msg", "commit-msg", "post-commit"]
    assert lines[0].split()[1] == str((repo / ".superlite" / "apply-hook.index").resolve())
    assert "src/a.py" in lines[0] and "src/b.py" not in lines[0]
    assert "src/a.py" in lines[3] and "src/b.py" in lines[3]
    assert lines[1] == "prepare-commit-msg message T1: parser"
    assert lines[2] == "commit-msg T1: parser" and lines[5] == "commit-msg T2: lexer"


def test_commit_msg_hook_edit_is_kept_and_post_commit_failure_ignored(tmp_path):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    two_tasks(repo)
    hooks(repo, tmp_path, commit_msg='printf "\\nChange-Id: I0123\\n\\n\\n" >> "$1"', post_commit='echo "post-commit failed"; exit 1')
    r = run("autocommit", "apply", "--trailer", "Signed-off-by: A <a@example.com>", cwd=repo)
    assert r.returncode == 0 and "applied 2 commit(s)" in r.stdout, r.stdout + r.stderr
    assert "post-commit failed" in r.stderr
    first = git(repo, "rev-list", "--reverse", f"{base}..HEAD").split("\n")[0]
    assert git(repo, "log", "-1", "--format=%B", first) == "T1: parser\n\nSigned-off-by: A <a@example.com>\n\nChange-Id: I0123"


def test_default_hooks_folder_without_hooks_path(tmp_path):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    mark = tmp_path / "mark"
    h = repo / ".git" / "hooks" / "pre-commit"
    h.write_text(f'#!/bin/sh\necho "$GIT_INDEX_FILE" > "{mark}"\n', encoding="utf-8")
    h.chmod(0o755)
    empty = tmp_path / "empty.gitconfig"
    empty.write_text("", encoding="utf-8")
    r = run("autocommit", "apply", cwd=repo, env={**ENV, "GIT_CONFIG_GLOBAL": str(empty), "GIT_CONFIG_NOSYSTEM": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert mark.read_text(encoding="utf-8").strip().endswith("apply-hook.index")


def test_old_git_runs_the_hook_file(tmp_path):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    log = tmp_path / "log"
    hooks(repo, tmp_path, pre_commit=f'echo "$GIT_INDEX_FILE $(pwd)" >> "{log}"', commit_msg='echo "old git says no"; exit 2')
    before = hook_state(repo)
    real = shutil.which("git")
    b = tmp_path / "bin"
    b.mkdir()
    (b / "git").write_text('#!/bin/sh\nif [ "$1" = "--version" ]; then echo "git version 2.30.0"; exit 0; fi\n'
                           'if [ "$1" = "hook" ]; then echo "git: hook is not a git command" >&2; exit 1; fi\n'
                           f'exec "{real}" "$@"\n', encoding="utf-8")
    (b / "git").chmod(0o755)
    r = run("autocommit", "apply", cwd=repo, env={**ENV, "PATH": f"{b}{os.pathsep}{ENV.get('PATH', '')}"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "old git says no" in r.stderr and "apply: the commit-msg hook failed (exit 2) for T1: parser;" in r.stderr
    idx, cwd = log.read_text(encoding="utf-8").split()
    assert idx.endswith("apply-hook.index") and Path(cwd).resolve() == repo.resolve()
    assert hook_state(repo) == before


@pytest.mark.skipif(GIT_VERSION < (2, 36), reason="git hook run needs git 2.36")
def test_hook_in_a_linked_worktree_sees_git_dir(tmp_path):
    repo = make_repo(tmp_path)
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "-b", "side", str(wt))
    two_tasks(wt)
    log = tmp_path / "log"
    hooks(repo, tmp_path, pre_commit=f'echo "$GIT_DIR" >> "{log}"')
    r = run("autocommit", "apply", cwd=wt)
    assert r.returncode == 0, r.stdout + r.stderr
    assert log.read_text(encoding="utf-8").splitlines()[0].endswith("/.git/worktrees/wt")


# ---- literal pathspecs (#1557) ----
GLOB, TWIN = "tests/test_[s].py", "tests/test_s.py"


def tree_files(repo, rev):
    return {p for p in git(repo, "ls-tree", "-r", "-z", "--name-only", rev).split("\0") if p}


@pytest.mark.parametrize("name, twin", [(GLOB, TWIN), ("src/*.py", "src/a.py")])
def test_record_glob_name_stages_only_itself(off_repo, name, twin):
    write(off_repo, name, "glob = 1\n")
    write(off_repo, twin, "twin = 1\n")
    sha, _ = autocommit.record("T1", "glob", [name], "plan.md")
    files = tree_files(off_repo, sha)
    assert name in files and twin not in files


def test_record_removed_glob_name_leaves_twin_at_base(off_repo):
    repo = off_repo
    write(repo, GLOB, "glob = 1\n")
    git(repo, "--literal-pathspecs", "add", "--", GLOB)
    commit_file(repo, TWIN, "twin = 1\n", "files")
    base_twin = git(repo, "rev-parse", f"HEAD:{TWIN}")
    (repo / GLOB).unlink()
    write(repo, TWIN, "twin = 2\n")
    sha, _ = autocommit.record("T1", "drop glob", [GLOB], "plan.md")
    assert GLOB not in tree_files(repo, sha)
    assert git(repo, "rev-parse", f"{sha}:{TWIN}") == base_twin


def test_edited_since_ignores_the_twin(off_repo):
    repo = off_repo
    write(repo, GLOB, "glob = 1\n")
    git(repo, "--literal-pathspecs", "add", "--", GLOB)
    git(repo, "commit", "-q", "-m", "glob only")
    write(repo, TWIN, "twin = 1\n")
    assert autocommit.edited_since(git(repo, "rev-parse", "HEAD^{tree}"), [GLOB]) == []


def test_removed_directory_still_staged(off_repo):
    commit_file(off_repo, "pkg/x.py", "x = 1\n", "files")
    (off_repo / "pkg/x.py").unlink()
    (off_repo / "pkg").rmdir()
    sha, _ = autocommit.record("T1", "drop pkg", ["pkg"], "plan.md")
    assert "pkg/x.py" not in tree_files(off_repo, sha)


# ---- --plan (#290) ----
def refs(repo):
    return git(repo, "for-each-ref", "refs/superlite")


@pytest.mark.parametrize("args", [["apply", "--plan", ".superlite"], ["apply", "--no-squash", "--plan=plan.md"],
                                  ["--plan", ".superlite", "apply"]])
def test_apply_accepts_plan_forms(tmp_path, args):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    r = run("autocommit", *args, cwd=repo)
    assert r.returncode == 0 and "applied 2 commit(s)" in r.stdout, r.stderr
    assert git(repo, "log", "-2", "--format=%s").splitlines() == ["T2: lexer", "T1: parser"] and refs(repo) == ""


def test_plan_from_another_cwd(tmp_path):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    other = tmp_path / "elsewhere"
    other.mkdir()
    assert run("autocommit", "apply", "--plan", str(repo / ".superlite"), cwd=other).returncode == 0
    assert git(repo, "rev-list", "--count", "HEAD") == "3" and not (other / ".superlite").exists()


def test_on_from_another_cwd_writes_the_checkout(tmp_path):
    repo = make_repo(tmp_path)
    other = tmp_path / "elsewhere"
    other.mkdir()
    assert run("autocommit", "on", "--plan", str(repo / "plan.md"), cwd=other).returncode == 0
    assert json.loads((repo / ".superlite/autocommit.json").read_text()) == {"autocommit": True}
    assert not (other / ".superlite").exists()


def test_status_and_clean_accept_plan(tmp_path):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    for plan in (".superlite", str(tmp_path / "loose" / "plan.md")):
        r = run("autocommit", "status", "--plan", plan, cwd=repo)
        assert r.returncode == 0 and "checkpoints for run" in r.stdout, r.stderr
    assert run("autocommit", "clean", "--plan", ".superlite", cwd=repo).returncode == 0
    assert refs(repo) == ""


@pytest.mark.parametrize("args", [["apply", "--plan"], ["apply", "--bogus", "--plan", ".superlite"],
                                  ["apply", "--plan", "--no-squash"], ["apply", "--bogus"]])
def test_apply_usage_errors_keep_checkpoints(tmp_path, args):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    r = run("autocommit", *args, cwd=repo)
    assert r.returncode == 2 and "usage" in r.stderr
    if args == ["apply", "--plan"]:
        assert "[--plan P]" in r.stderr
    assert refs(repo) != ""


def test_split_plan_table():
    sp = autocommit.split_plan
    assert sp(["apply", "--plan", ".superlite", "--no-squash"]) == (["apply", "--no-squash"], ".superlite")
    assert sp(["--plan=plan.md", "status"]) == (["status"], "plan.md")
    assert sp(["apply", "--plan"]) == (["apply"], "")
    assert sp(["apply"]) == (["apply"], None)
    assert sp(["--plan", "a", "--plan", "b"]) == ([], "b")
    assert sp(["--plan="]) == ([], "")
    assert sp(["apply", "--plan", "--no-squash"]) == (["apply", "--no-squash"], "")


# ---- record reuse (#294) ----
@pytest.fixture
def rec_repo(off_repo):
    write(off_repo, "src/a.py", "a = 1\n")
    write(off_repo, "src/b.py", "b = 1\n")
    return off_repo


def entries(repo):
    return json.loads((repo / ".superlite/checkpoints.json").read_text())["entries"]


def test_record_first_commits_and_unchanged_reuses(rec_repo):
    repo = rec_repo
    s1, reused = autocommit.record("T1", "parser", ["src/a.py"], "plan.md")
    assert reused is False and git(repo, "cat-file", "-t", s1) == "commit" and len(entries(repo)) == 1
    n = len(refs(repo).splitlines())
    assert autocommit.record("T1", "parser", ["src/a.py"], "plan.md") == (s1, True)
    assert autocommit.checkpoint("T1", "parser", ["src/a.py"], "plan.md") == s1
    assert len(entries(repo)) == 1 and len(refs(repo).splitlines()) == n
    run_name = json.loads((repo / ".superlite/checkpoints.json").read_text())["run"]
    assert git(repo, "rev-parse", f"refs/superlite/{run_name}/T1") == s1
    assert autocommit.record("T2", "lexer", ["src/b.py"], "plan.md")[1] is False
    assert autocommit.record("T1", "parser", ["src/a.py"], "plan.md") == (s1, True)
    assert [e["task"] for e in entries(repo)] == ["T1", "T2"]


def test_record_changed_file_or_deletion_commits_again(rec_repo):
    repo = rec_repo
    s1, _ = autocommit.record("T1", "parser", ["src/a.py"], "plan.md")
    write(repo, "src/a.py", "a = 2\n")
    s3, reused = autocommit.record("T1", "parser", ["src/a.py"], "plan.md")
    assert reused is False and s3 != s1 and git(repo, "rev-parse", f"{s3}^") == s1
    (repo / "src/a.py").unlink()
    assert autocommit.record("T1", "parser", ["src/a.py"], "plan.md")[1] is False


def test_first_record_of_a_task_with_same_tree_still_commits(rec_repo):
    s1, _ = autocommit.record("T1", "parser", ["src/a.py"], "plan.md")
    s9, reused = autocommit.record("T9", "x", ["src/a.py"], "plan.md")
    assert reused is False and s9 != s1
    assert git(rec_repo, "rev-parse", f"{s9}^{{tree}}") == git(rec_repo, "rev-parse", f"{s1}^{{tree}}")
    assert len(entries(rec_repo)) == 2


# ---- ref isolation (#1295) ----
def clean_env():
    return {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


@pytest.fixture
def pair(tmp_path):
    a = make_repo(tmp_path)
    b = tmp_path / "b"
    r = subprocess.run(["git", "worktree", "add", "-q", str(b), "-b", "other"], cwd=a, capture_output=True, text=True, env=clean_env())
    assert r.returncode == 0, r.stderr
    for repo, n in ((a, "a"), (b, "b")):
        write(repo, "src/a.py", f"v = '{n}'\n")
        write(repo, "tests/test_a.py", "def test_p():\n    assert 1\n")
    assert checkpoint(a, "T1").returncode == 0
    assert checkpoint(b, "T1").returncode == 0
    return a, b


def cstate(repo):
    return json.loads((repo / ".superlite" / "checkpoints.json").read_text())


def ref(repo, name):
    r = subprocess.run(["git", "rev-parse", "-q", "--verify", name], cwd=repo, capture_output=True, text=True)
    return r.stdout.strip() or None


def all_refs(repo):
    return git(repo, "for-each-ref", "--format=%(refname)", "refs/superlite").split()


def test_run_id_shape(off_repo):
    rid = autocommit.run_id("plan.md")
    assert re.fullmatch(r"plan-\d{8}-[0-9a-f]{8}", rid)
    assert rid.split("-")[1] == f"{date.today():%Y%m%d}"
    assert autocommit.run_id("plan.md") == rid and autocommit.run_id("other/plan.md") != rid


def test_run_ids_differ_and_apply_keeps_sibling_refs(pair):
    a, b = pair
    ra, rb = cstate(a)["run"], cstate(b)["run"]
    assert ra != rb
    assert ref(a, f"refs/superlite/{ra}/T1") == cstate(a)["entries"][0]["sha"]
    sha_b = cstate(b)["entries"][0]["sha"]
    assert ref(a, f"refs/superlite/{rb}/T1") == sha_b
    before = (b / ".superlite" / "checkpoints.json").read_text()
    r = run("autocommit", "apply", cwd=a)
    assert r.returncode == 0, r.stdout + r.stderr
    assert all_refs(a) == [f"refs/superlite/{rb}/T1"] and not (a / ".superlite" / "checkpoints.json").exists()
    assert ref(a, f"refs/superlite/{rb}/T1") == sha_b
    assert (b / ".superlite" / "checkpoints.json").read_text() == before
    assert run("autocommit", "apply", cwd=b).returncode == 0
    assert all_refs(b) == [] and "v = 'b'" in git(b, "show", "HEAD:src/a.py")


def test_clean_keeps_foreign_refs(pair):
    a, b = pair
    sa, sb = cstate(a), cstate(b)
    name = f"refs/superlite/{sa['run']}/T1"
    git(a, "update-ref", name, sb["entries"][0]["sha"])
    assert run("autocommit", "clean", cwd=a).returncode == 0
    assert ref(a, name) == sb["entries"][0]["sha"]


def test_clean_keeps_foreign_sha_under_shared_old_run(pair):
    a, b = pair
    sa, sb = cstate(a), cstate(b)
    git(a, "update-ref", "-d", f"refs/superlite/{sa['run']}/T1")
    sa["run"] = "plan-20261116"
    (a / ".superlite" / "checkpoints.json").write_text(json.dumps(sa))
    git(a, "update-ref", "refs/superlite/plan-20261116/T1", sa["entries"][0]["sha"])
    git(a, "update-ref", "refs/superlite/plan-20261116/T2", sb["entries"][0]["sha"])
    assert run("autocommit", "clean", cwd=a).returncode == 0
    assert ref(a, "refs/superlite/plan-20261116/T1") is None
    assert ref(a, "refs/superlite/plan-20261116/T2") == sb["entries"][0]["sha"]


@pytest.mark.parametrize("cmd", ["clean", "apply"])
def test_clean_keeps_other_tool_refs(pair, cmd):
    a, _ = pair
    sha = git(a, "rev-parse", "HEAD")
    git(a, "update-ref", "refs/superlite/golden/g", sha)
    git(a, "update-ref", "refs/superlite/remote/w/start", sha)
    assert run("autocommit", cmd, cwd=a).returncode == 0
    assert ref(a, "refs/superlite/golden/g") == sha and ref(a, "refs/superlite/remote/w/start") == sha


def test_clean_without_state_deletes_no_ref_and_own_refs(off_repo):
    repo = off_repo
    s1 = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/superlite/plan-20261116/T1", s1)
    r = run("autocommit", "clean", cwd=repo)
    assert r.returncode == 0 and "checkpoints removed" in r.stdout
    assert ref(repo, "refs/superlite/plan-20261116/T1") == s1
    git(repo, "update-ref", "refs/superlite/plan-20261116/T2", git(repo, "commit-tree", "-m", "x", "HEAD^{tree}"))
    git(repo, "update-ref", "refs/superlite/golden/g", s1)
    st = {"run": "plan-20261116", "entries": [{"task": "T1", "sha": s1}]}
    assert autocommit.own_refs(st) == [("refs/superlite/plan-20261116/T1", s1)]
    assert autocommit.own_refs({"entries": [{"task": "T1", "sha": s1}]}) == []


# ---- squash ----
def repeated(repo, monkeypatch):
    cp(repo, monkeypatch, "T1", ["a.py"], a_py="v1\n")
    cp(repo, monkeypatch, "T2", ["b.py"], b_py="b\n")
    cp(repo, monkeypatch, "T1", ["a.py", "c.py"], a_py="v2\n", c_py="c\n")


def test_apply_squashes_repeated_task(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    repeated(repo, monkeypatch)
    last_tree = git(repo, "rev-parse", f"{autocommit.load_state()['entries'][-1]['sha']}^{{tree}}")
    assert run("autocommit", "apply", cwd=repo).returncode == 0
    assert subjects(repo, base) == ["T2: lexer", "T1: parser"]
    assert git(repo, "show", "HEAD:a.py") == "v2" and git(repo, "show", "HEAD:c.py") == "c" and git(repo, "show", "HEAD:b.py") == "b"
    assert git(repo, "rev-parse", "HEAD^{tree}") == last_tree and git(repo, "for-each-ref", "refs/superlite") == ""


def test_no_squash_keeps_each_checkpoint(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    repeated(repo, monkeypatch)
    assert run("autocommit", "apply", "--no-squash", cwd=repo).returncode == 0
    assert subjects(repo, base) == ["T1: parser", "T2: lexer", "T1: parser"]


def test_squash_falls_back_on_interleave(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    cp(repo, monkeypatch, "T1", ["s.py"], s_py="1\n")
    cp(repo, monkeypatch, "T2", ["s.py"], s_py="2\n")
    cp(repo, monkeypatch, "T1", ["s.py", "a.py"], s_py="3\n", a_py="a\n")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "tasks interleave on s.py: each task committed from the final tree" in r.stdout and "apply: skipped" in r.stdout
    assert subjects(repo, base) == ["T1: parser"] and git(repo, "show", "HEAD:s.py") == "3"


def test_squash_without_overlap(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    cp(repo, monkeypatch, "T1", ["a.py"], a_py="1\n")
    cp(repo, monkeypatch, "T2", ["b.py"], b_py="b\n")
    cp(repo, monkeypatch, "T1", ["a.py"], a_py="2\n")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0 and "squash skipped" not in r.stdout
    assert subjects(repo, base) == ["T2: lexer", "T1: parser"]


def test_squash_on_moved_head(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    repeated(repo, monkeypatch)
    commit_file(repo, "README.md", "moved\n", "manual readme")
    assert run("autocommit", "apply", cwd=repo).returncode == 0
    assert subjects(repo, base) == ["T2: lexer", "T1: parser", "manual readme"]
    assert git(repo, "show", "HEAD:a.py") == "v2" and git(repo, "show", "HEAD:README.md") == "moved"


def test_squash_entries_cases():
    es = [{"task": "T1", "sha": "a", "title": "T1: parser", "files": ["x"]},
          {"task": "T2", "sha": "b", "title": "T2: lexer", "files": ["y"]},
          {"task": "T1", "sha": "c", "title": "T1: parser", "files": ["x", "z"]}]
    assert autocommit.squash_entries(es) == [es[2], es[1]]
    assert autocommit.squash_entries([]) == []
    assert autocommit.squash_entries(es[:2]) == es[:2]


def test_squash_keeps_later_deletions(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    cp(repo, monkeypatch, "T1", ["a.py", "d.py", "t.py"], a_py="1\n", d_py="d\n", t_py="t\n")
    cp(repo, monkeypatch, "T2", ["b.py"], b_py="b\n")
    (repo / "d.py").unlink()
    (repo / "t.py").unlink()
    cp(repo, monkeypatch, "T1", ["a.py", "d.py", "t.py"], a_py="2\n")
    assert run("autocommit", "apply", cwd=repo).returncode == 0
    assert subjects(repo, base) == ["T2: lexer", "T1: parser"]
    names = git(repo, "ls-tree", "-r", "--name-only", "HEAD").split()
    assert git(repo, "show", "HEAD:a.py") == "2" and "d.py" not in names and "t.py" not in names
    assert git(repo, "show", "HEAD:b.py") == "b"


# ---- status names dropped and replaced files (#1623) ----
def test_status_names_dropped_and_replaced_files(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    private_then_pseudo(repo, monkeypatch)
    assert autocommit.replaced_files(autocommit.load_state()) == ["q.txt"]
    out = run("autocommit", "status", cwd=repo).stdout
    assert "apply commits an earlier version of: q.txt; apply --final-tree commits only the final content" in out
    assert "apply leaves out" not in out
    (tmp_path / "two").mkdir()
    repo2 = make_repo(tmp_path / "two")
    drop(repo2, monkeypatch)
    out = run("autocommit", "status", cwd=repo2).stdout
    assert "apply leaves out of every commit: secret.txt (in an earlier checkpoint, not in the final tree)" in out
    cp(repo2, monkeypatch, "T3", ["q.txt"], q_txt="private\n")
    cp(repo2, monkeypatch, "T4", ["q.txt"], q_txt="pseudo\n")
    assert autocommit.replaced_files(autocommit.load_state()) == ["q.txt"]
    out = run("autocommit", "status", cwd=repo2).stdout
    assert "apply leaves out of every commit: secret.txt" in out and "earlier version" not in out


def test_status_plain_run_unchanged(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    cp(repo, monkeypatch, "T1", ["a.txt"], a_txt="a\n")
    cp(repo, monkeypatch, "T2", ["b.txt"], b_txt="b\n")
    st = autocommit.load_state()
    assert autocommit.replaced_files(st) == []
    want = [f"checkpoints for run {st['run']} (base {autocommit.base_of(st)[:10]}):"]
    want += [f"- {e['sha'][:10]} {e['title']} ({len(e['files'])} files)" for e in st["entries"]]
    assert autocommit.listing().split("\n") == want and len(want) == 3


@pytest.mark.parametrize("seq, want", [(("T1", "T1"), []), (("T1", "T2", "T3"), ["q.txt"])])
def test_replaced_files_examples(tmp_path, monkeypatch, seq, want):
    repo = make_repo(tmp_path)
    for tid, text in zip(seq, ["X\n", "Y\n", "X\n"]):
        cp(repo, monkeypatch, tid, ["q.txt"], q_txt=text)
    assert autocommit.replaced_files(autocommit.load_state()) == want
    if not want:
        assert "earlier version" not in autocommit.listing()


# ---- unrelated changes ----
def tracked_repo(tmp_path):
    repo = make_repo(tmp_path)
    commit_file(repo, "package.json", '{"version": "1.0.0"}\n', "package")
    two_tasks(repo)
    return repo


def test_apply_keeps_version_bump_uncommitted(tmp_path):
    repo = tracked_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    write(repo, "package.json", '{"version": "1.0.1"}\n')
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "rev-list", "--count", f"{base}..HEAD") == "2"
    assert git(repo, "status", "--porcelain", "--untracked-files=all") == "M package.json"
    assert git(repo, "diff", "--name-only", base, "HEAD").splitlines() == ["src/a.py", "src/b.py", "tests/test_a.py"]
    assert git(repo, "show", "HEAD:package.json") == '{"version": "1.0.0"}'
    left = [ln for ln in r.stdout.splitlines() if "left uncommitted" in ln]
    assert len(left) == 1 and "package.json" in left[0]


def test_apply_keeps_staged_stray_staged(tmp_path):
    repo = tracked_repo(tmp_path)
    write(repo, "package.json", '{"version": "1.0.1"}\n')
    git(repo, "add", "package.json")
    assert run("autocommit", "apply", cwd=repo).returncode == 0
    assert git(repo, "status", "--porcelain", "--untracked-files=all") == "M  package.json"


def test_apply_without_stray_names_nothing_left(tmp_path):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode == 0 and "left uncommitted" not in r.stdout
    assert git(repo, "status", "--porcelain", "--untracked-files=all") == ""


def test_apply_refuses_dirty_checkpointed_file(tmp_path):
    repo = make_repo(tmp_path)
    two_tasks(repo)
    head = git(repo, "rev-parse", "HEAD")
    write(repo, "src/a.py", "def parse(t):\n    return t.strip()\n")
    r = run("autocommit", "apply", cwd=repo)
    assert r.returncode != 0 and "src/a.py" in r.stderr
    assert "src/b.py" not in r.stderr and "stash" not in r.stderr + r.stdout
    assert git(repo, "rev-parse", "HEAD") == head and refs(repo) != ""
    assert "stash" not in Path(autocommit.__file__).read_text(encoding="utf-8")


# ---- checkpoint chain (#82, #83) ----
def commit(repo, task, plan="plan.md"):
    r = run("commit_task", task, "--plan", plan, cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.strip()


def files_in(repo, sha):
    return git(repo, "ls-tree", "-r", "--name-only", sha).splitlines()


def test_respelled_plan_path_keeps_the_chain(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    s1 = commit(repo, "T1", "plan.md")
    write(repo, "src/b.py", "B = 1\n")
    s2 = commit(repo, "T2", str(repo / "plan.md"))
    assert git(repo, "rev-parse", f"{s2}^") == s1 and "src/a.py" in files_in(repo, s2)
    write(repo, "src/c.py", "C = 1\n")
    commit(repo, "T3", "./plan.md")
    st = json.loads((repo / ".superlite" / "checkpoints.json").read_text(encoding="utf-8"))
    assert [e["task"] for e in st["entries"]] == ["T1", "T2", "T3"]


def test_second_checkpoint_after_git_mv_of_owned_file(tmp_path):
    repo = make_repo(tmp_path)
    commit_file(repo, "pkg/d.py", "D = 1\n", "add d")
    git(repo, "mv", "pkg/d.py", "pkg/e.py")
    s1 = commit(repo, "T4")
    write(repo, "pkg/e.py", "E = 2\n")
    s2 = commit(repo, "T4")
    assert git(repo, "rev-parse", f"{s2}^") == s1 and "pkg/d.py" not in files_in(repo, s2)
    assert git(repo, "show", f"{s2}:pkg/e.py") == "E = 2"


def test_removed_owned_directory_is_staged_as_deletion(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    commit_file(repo, "pkg/d.py", "D = 1\n", "add d")
    (repo / "pkg" / "d.py").unlink()
    (repo / "pkg").rmdir()
    monkeypatch.chdir(repo)
    assert "pkg/d.py" not in files_in(repo, autocommit.checkpoint("T1", "rm", ["pkg"], "plan.md"))


def test_deleted_owned_file_leaves_checkpoint_and_other_tasks_file_kept(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "A = 1\n")
    write(repo, "tests/test_a.py", "def test_a():\n    pass\n")
    commit(repo, "T1")
    (repo / "tests" / "test_a.py").unlink()
    s2 = commit(repo, "T1")
    assert "tests/test_a.py" not in files_in(repo, s2) and "src/a.py" in files_in(repo, s2)
    write(repo, "src/b.py", "B = 1\n")
    commit(repo, "T2")
    (repo / "src" / "b.py").unlink()
    write(repo, "src/a.py", "A = 2\n")
    assert "src/b.py" in files_in(repo, commit(repo, "T1"))


# ---- disk leftovers of parallel runs (#1326) ----
GiB = 1024 ** 3


class U(NamedTuple):
    total: int
    used: int
    free: int


GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
LOW = {"SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "1000000"}


def make_dd(home, name, workspace, size=3):
    d = home / name
    (d / "Build").mkdir(parents=True)
    (d / "info.plist").write_bytes(plistlib.dumps({"WorkspacePath": str(workspace)}))
    (d / "Build" / "x.o").write_bytes(b"x" * size)
    return d


def aged(path, seconds):
    t = time.time() - seconds
    os.utime(path, (t, t))


def entry(home, name, hours, size=10):
    d = home / "ModuleCache.noindex" / name
    d.mkdir(parents=True)
    (d / "a.pcm").write_bytes(b"x" * size)
    aged(d / "a.pcm", hours * 3600)
    aged(d, hours * 3600)
    return d


def turn(**kw):
    with trees.module_cache_turn(**kw) as due:
        return due


@pytest.fixture
def dd_home(tmp_path, monkeypatch):
    home = tmp_path / "dd"
    monkeypatch.setenv("SUPERLITE_DERIVED_DATA_HOME", str(home))
    return home


def run_tests_env(tmp_path, *args, env=None):
    e = {k: v for k, v in os.environ.items() if k not in ("SUPERLITE_STATE_DIR", "SUPERLITE_PROJECT_DIR", "CLAUDE_PROJECT_DIR")}
    e.update(PYTHONIOENCODING="utf-8", **(env or {}))
    return subprocess.run([sys.executable, str(ENTRY), "run_tests", *map(str, args)], capture_output=True, text=True,
                          cwd=tmp_path, env=e, timeout=120)


def swift_plan_repo(tmp_path):
    """Git repo, .superlite ignored, swift test command, plan in docs/plans/p.md owning src/a.c."""
    write(tmp_path, "src/a.c", "a")
    write(tmp_path, ".gitignore", ".superlite/\n")
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = make_plan(tmp_path / "docs" / "plans", [{"id": "T1", "owns": "src/a.c"}], name="p.md")
    cmd = f'{sys.executable} -c "print(\'{OUT}\')"'
    write(tmp_path, ".superlite/test-cmd.json", json.dumps({"language": "swift", "test": cmd, "test_file": cmd}))
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "init")
    return plan


def test_sweep_removes_the_derived_data_of_a_removed_mutation_tree(tmp_path, dd_home):
    live = tmp_path / "p" / ".superlite" / "mutate" / "rev-T2"
    (live / "Packages" / "Kit").mkdir(parents=True)
    orphan = make_dd(dd_home, "Kit-aaa", tmp_path / "p" / ".superlite" / "mutate" / "rev-T1" / "Packages" / "Kit", size=1000)
    alive = make_dd(dd_home, "Kit-bbb", live / "Packages" / "Kit")
    user = make_dd(dd_home, "Kit-ccc", tmp_path / "gone" / "mutate" / "Kit")
    n, freed = trees.sweep_derived_data()
    assert (n, orphan.exists(), alive.exists(), user.exists()) == (1, False, True, True) and freed >= 1000


def test_sweep_finishes_a_removal_that_was_cut_short(tmp_path, dd_home):
    gone = tmp_path / "p" / ".superlite" / "mutate" / "rev-T1" / "Kit"
    half = dd_home / ("Kit-aaa" + trees.TRASH)
    (half / "Build").mkdir(parents=True)
    (half / "Build" / "x.o").write_bytes(b"x" * 500)
    stale = make_dd(dd_home, "Kit-bbb" + trees.TRASH, gone)
    orphan = make_dd(dd_home, "Kit-bbb", gone, size=700)
    n, freed = trees.sweep_derived_data()
    assert n == 2 and freed >= 1200
    assert not half.exists() and not stale.exists() and not orphan.exists() and list(dd_home.iterdir()) == []


def test_mutate_end_removes_the_trees_shared_derived_data(tmp_path, monkeypatch):
    for var in GIT_VARS:
        monkeypatch.delenv(var, raising=False)
    env = {k: v for k, v in os.environ.items() if k not in GIT_VARS}
    x = (tmp_path / "X").resolve()
    x.mkdir()
    for args in (["init", "-q"], ["config", "user.name", "t"], ["config", "user.email", "t@example.invalid"]):
        subprocess.run(["git", "-C", str(x), *args], env=env, check=True, capture_output=True)
    (x / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(x), "add", "a.py"], env=env, check=True, capture_output=True)
    subprocess.run(["git", "-C", str(x), "commit", "-q", "-m", "c1"], env=env, check=True, capture_output=True)
    home = tmp_path / "dd"
    env["SUPERLITE_DERIVED_DATA_HOME"] = str(home)

    def mutate(*args):
        return subprocess.run([sys.executable, str(ENTRY), "mutate", *args], cwd=x, env=env, capture_output=True,
                              text=True, encoding="utf-8", timeout=60)
    assert mutate("start", "HEAD", "--name", "rev-T1").returncode == 0
    mine = make_dd(home, "Kit-aaa", x / ".superlite" / "mutate" / "rev-T1" / "Packages" / "Kit", size=2000)
    other = make_dd(home, "App-bbb", x / "App.xcodeproj")
    cp = mutate("end", "rev-T1")
    assert cp.returncode == 0, cp.stderr
    assert cp.stdout == "mutate: removed .superlite/mutate/rev-T1\nmutate: removed 1 orphaned DerivedData folder(s), 0.0 GB\n"
    assert not mine.exists() and other.exists()
    cp = mutate("end", "rev-T1")
    assert cp.returncode == 0 and cp.stdout == "mutate: no tree .superlite/mutate/rev-T1\n"


def test_evict_removes_the_least_recently_written_entries(tmp_path, dd_home):
    a, b, c, fresh = entry(dd_home, "A", 9), entry(dd_home, "B", 5), entry(dd_home, "C", 3), entry(dd_home, "FRESH", 1)
    assert trees.evict_module_cache(0, 2) == (0, 0)
    assert trees.evict_module_cache(15, 2) == (2, 20)
    assert (a.exists(), b.exists(), c.exists(), fresh.exists()) == (False, False, True, True)


def test_evict_never_removes_an_entry_written_inside_the_keep_window(tmp_path, dd_home):
    old, fresh = entry(dd_home, "OLD", 3), entry(dd_home, "FRESH", 1)
    (fresh / "old.pcm").write_bytes(b"y" * 10)
    aged(fresh / "old.pcm", 4 * 3600)
    assert trees.evict_module_cache(10 ** 9, 2) == (1, 10)
    assert not old.exists() and fresh.exists()
    assert trees.evict_module_cache(10 ** 9, 2, home=tmp_path / "none") == (0, 0)


def test_one_module_cache_walk_per_interval(dd_home):
    assert turn() is True and not dd_home.exists()
    dd_home.mkdir()
    assert turn() is True and turn() is False
    stamp = dd_home / trees.PRUNE_STAMP
    aged(stamp, trees.PRUNE_EVERY + 5)
    assert turn() is True and turn() is False
    aged(stamp, -86400)
    assert turn() is True, "a stamp dated in the future must not block the walk"


def test_a_running_walk_keeps_the_turn(dd_home):
    dd_home.mkdir()
    stamp = dd_home / trees.PRUNE_STAMP
    stamp.touch()
    aged(stamp, trees.PRUNE_EVERY + 5)
    with open(stamp, "a") as other:
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert turn() is False
    assert turn() is True


def test_a_forced_turn_ignores_the_interval_but_not_a_walk_that_just_ended(dd_home):
    dd_home.mkdir()
    stamp = dd_home / trees.PRUNE_STAMP
    stamp.touch()
    aged(stamp, trees.JUST_WALKED + 30)
    assert turn() is False and turn(force=True) is True and turn(force=True) is False


def test_relieve_evicts_toward_the_warn_level_of_the_caches_volume(tmp_path, dd_home, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "50")
    old, fresh = entry(dd_home, "OLD", 5), entry(dd_home, "FRESH", 1)
    seen = []
    monkeypatch.setattr(trees.shutil, "disk_usage", lambda p: seen.append(Path(p)) or U(1000 * GiB, 0, 80 * GiB))
    assert trees.relieve_module_cache(2) == (0, 0) and old.exists()
    assert seen and all(p == dd_home.resolve() or p == dd_home for p in seen), seen
    monkeypatch.setattr(trees.shutil, "disk_usage", lambda p: U(1000 * GiB, 0, 41 * GiB))
    assert trees.relieve_module_cache(2) == (1, 10)
    assert not old.exists() and fresh.exists() and not (dd_home / trees.NO_GAIN_STAMP).exists()
    assert trees.relieve_module_cache(2, home=tmp_path / "none") == (0, 0)


def test_an_eviction_that_frees_no_space_pauses_eviction(dd_home, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "50")
    monkeypatch.setattr(trees.shutil, "disk_usage", lambda p: U(1000 * GiB, 0, 41 * GiB))
    big = entry(dd_home, "BIG", 5)
    with open(big / "a.pcm", "r+b") as fh:
        fh.truncate(2 * GiB)
    aged(big / "a.pcm", 5 * 3600)
    aged(big, 5 * 3600)
    assert trees.relieve_module_cache(2) == (1, 2 * GiB) and (dd_home / trees.NO_GAIN_STAMP).exists()
    later = entry(dd_home, "LATER", 5)
    assert trees.relieve_module_cache(2) == (0, 0) and later.exists()
    aged(dd_home / trees.NO_GAIN_STAMP, trees.NO_GAIN_PAUSE + 5)
    assert trees.relieve_module_cache(2) == (1, 10) and not later.exists()


def test_disk_shortfall_is_the_gap_to_the_warn_level(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_DISK_FLOOR_GB", raising=False)
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "50")
    monkeypatch.setattr(trees.shutil, "disk_usage", lambda p: U(1000 * GiB, 0, 41 * GiB))
    assert trees.disk_shortfall(tmp_path) == 9 * GiB
    monkeypatch.setattr(trees.shutil, "disk_usage", lambda p: U(1000 * GiB, 0, 80 * GiB))
    assert trees.disk_shortfall(tmp_path) == 0
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "0")
    assert trees.disk_shortfall(tmp_path) == 0


def test_run_below_warn_evicts_once_per_interval(tmp_path):
    plan = swift_plan_repo(tmp_path)
    home = tmp_path / "dd"
    old, fresh = entry(home, "OLD", 5), entry(home, "FRESH", 1)
    env = {**LOW, "SUPERLITE_DERIVED_DATA_HOME": str(home)}
    cp = run_tests_env(tmp_path, "--full", "--task", "T1", "--plan", plan, env=env)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "module cache: removed 0 entries older than 24 h" in cp.stderr
    assert "module cache: evicted 1 least recently written entries, 0.0 GB, to reach the warn level" in cp.stderr
    assert not old.exists() and fresh.exists()
    late = entry(home, "LATE", 30)
    cp = run_tests_env(tmp_path, "--full", "--task", "T1", "--plan", plan, env=env)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "module cache" not in cp.stderr and late.exists()


# ---- run start and the leftovers split of `orchestrator end` (#1418) ----
def dest_of(line):
    return line.split(" files moved to ", 1)[1].split(";", 1)[0]


def age(p, days=30, at=None):
    t = (at or time.time()) - days * 86400
    os.utime(p, (t, t))


def now_iso(at=None):
    return datetime.fromtimestamp(at or time.time()).isoformat(timespec="seconds")


def test_run_start_markers(tmp_path):
    assert orchestrator.run_start(tmp_path) is None
    (tmp_path / "orchestrator.json").write_text(json.dumps({"time": "garbage"}))
    assert orchestrator.run_start(tmp_path) is None
    (tmp_path / "stable.json").write_text(json.dumps({"run_id": "20261202T090000Z-ab12cd"}))
    assert orchestrator.run_start(tmp_path) == datetime(2026, 12, 2, 9, 0, 0, tzinfo=timezone.utc).timestamp()
    (tmp_path / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": "2026-12-02T10:00:00"}))
    assert orchestrator.run_start(tmp_path) == datetime(2026, 12, 2, 10, 0, 0).timestamp()
    (tmp_path / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": "2026-12-02T10:00:00", "started": "2026-12-01T08:00:00"}))
    assert orchestrator.run_start(tmp_path) == datetime(2026, 12, 1, 8, 0, 0).timestamp()


def old_run(tmp_path, orch=True, at=None):
    """A run started at `at` (default: now) holding three files written 30 days before it."""
    main, wt, sd, plan = make_run(tmp_path)
    (sd / "stable.json").unlink()
    if orch:
        (sd / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": now_iso(at)}))
    (sd / "test-summary-old.json").write_text("{}")
    (sd / "briefs" / "old.md").write_text("old")
    if at:
        for p in sd.rglob("*"):
            os.utime(p, (at, at))
    for p in (sd / "test-summary-old.json", sd / "metrics.jsonl", sd / "briefs" / "old.md"):
        age(p, at=at)
    return main, wt, sd


@pytest.mark.parametrize("at", [None, datetime(2027, 3, 1, 12, 0, 0).timestamp()], ids=["today", "2027"])
def test_end_moves_old_files_to_leftovers(tmp_path, at):
    main, wt, sd = old_run(tmp_path, at=at)
    (sd / "incidents.jsonl").write_text("{}\n")
    age(sd / "incidents.jsonl", at=at)
    (sd / "metrics.jsonl").unlink()
    started = json.loads((sd / "orchestrator.json").read_text())["time"]
    line = orchestrator.end(sd)
    dest = Path(dest_of(line))
    assert (dest / "progress.md").is_file() and (dest / "briefs" / "T1.md").is_file()
    lo = dest / "leftovers"
    assert (lo / "test-summary-old.json").is_file() and (lo / "incidents.jsonl").is_file() and (lo / "briefs" / "old.md").is_file()
    for n in ("test-summary-old.json", "incidents.jsonl", "briefs/old.md"):
        assert not (dest / n).exists()
    info = json.loads((dest / "run.json").read_text())
    assert info["leftovers"] == ["briefs/old.md", "incidents.jsonl", "test-summary-old.json"] and info["started"] == started
    assert "; 3 older files moved to " in line and f"/leftovers (written before the run started {started})" in line


def test_end_leftovers_left_out_of_run_numbers(tmp_path, monkeypatch):
    main, wt, sd = old_run(tmp_path)
    (sd / "incidents.jsonl").write_text("{}\n")
    age(sd / "incidents.jsonl")
    seen = {}
    real = orchestrator._run_end_fields

    def spy(sd_, *a, **k):
        seen["files"] = {p.name for p in Path(sd_).iterdir()}
        return real(sd_, *a, **k)
    monkeypatch.setattr(orchestrator, "_run_end_fields", spy)
    orchestrator.end(sd)
    assert "incidents.jsonl" not in seen["files"] and "progress.md" in seen["files"]


def test_end_without_start_moves_nothing_aside(tmp_path):
    main, wt, sd = old_run(tmp_path, orch=False)
    age(sd / "progress.md")
    line = orchestrator.end(sd)
    dest = Path(dest_of(line))
    assert (dest / "progress.md").is_file() and json.loads((dest / "run.json").read_text())["leftovers"] == []
    assert not (dest / "leftovers").exists() and "older files" not in line


def test_end_only_leftovers_still_archives(tmp_path):
    main, wt, sd = old_run(tmp_path)
    for p in list(sd.iterdir()):
        if p.name not in ("orchestrator.json", "progress.md"):
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    age(sd / "progress.md")
    dest = Path(dest_of(orchestrator.end(sd)))
    assert (dest / "orchestrator.json").is_file() and (dest / "leftovers" / "progress.md").is_file()


def test_lead_batch_ignores_plan_heading(tmp_path):
    (tmp_path / "briefs").mkdir()
    lead = tmp_path / "briefs" / "lead.md"
    lead.write_text("# Lead brief: plan /x/docs/plans/p.md\n")
    assert orchestrator.lead_batch(tmp_path) is None
    lead.write_text("# Lead brief: B441 (lead-run-archive)\n")
    assert orchestrator.lead_batch(tmp_path) == "B441"


def _set_ai(sd):
    assert orchestrator.main(["set", "ai", "--plan", str(sd)]) == 0


def test_second_set_same_session_keeps_start(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-a")
    main, wt, sd, plan = make_run(tmp_path)
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan), "run_id": "20261202T090000Z-ab12cd", "run_session": "sess-a"}))
    (sd / "prime.md").write_text("p")
    (sd / "pool.json").write_text("{}")
    _set_ai(sd)
    before = time.time() - 60
    st = json.loads((sd / "orchestrator.json").read_text())
    st["started"] = now_iso(before)
    (sd / "orchestrator.json").write_text(json.dumps(st))
    for p in sd.rglob("*"):
        os.utime(p, (before + 30, before + 30))
    os.utime(sd / "orchestrator.json", (before, before))
    _set_ai(sd)
    assert orchestrator.run_start(sd) == datetime.fromisoformat(now_iso(before)).timestamp()
    dest = Path(dest_of(orchestrator.end(sd)))
    for n in ("stable.json", "prime.md", "pool.json"):
        assert (dest / n).is_file()
    assert json.loads((dest / "run.json").read_text())["leftovers"] == [] and not (dest / "leftovers").exists()


def test_set_from_new_session_resets_start(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-b")
    sd = tmp_path / ".superlite"
    sd.mkdir()
    old = now_iso(time.time() - 30 * 86400)
    (sd / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": old, "started": old, "session": "sess-a"}))
    _set_ai(sd)
    assert abs(orchestrator.run_start(sd) - time.time()) < 60


@pytest.mark.parametrize("marker, no_session", [("stable.json", False), ("pool.json", True)])
def test_set_after_takeover_or_without_session_keeps_start(tmp_path, monkeypatch, marker, no_session):
    if no_session:
        monkeypatch.setattr(orchestrator.state, "session_id", lambda: None)
    else:
        monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-b")
    sd = tmp_path / ".superlite"
    sd.mkdir()
    old = now_iso(time.time() - 3600)
    (sd / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": old, "started": old, "session": "sess-a"}))
    (sd / marker).write_text("{}")
    _set_ai(sd)
    assert orchestrator.run_start(sd) == datetime.fromisoformat(old).timestamp()


def test_set_on_run_without_started_keeps_time(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "sess-b")
    main, wt, sd, plan = make_run(tmp_path)
    before = time.time() - 3600
    (sd / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": now_iso(before), "session": "sess-a"}))
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan), "run_id": "20261202T090000Z-ab12cd", "run_session": "sess-a"}))
    for p in sd.rglob("*"):
        os.utime(p, (before + 30, before + 30))
    _set_ai(sd)
    assert orchestrator.run_start(sd) == datetime.fromisoformat(now_iso(before)).timestamp()
    dest = Path(dest_of(orchestrator.end(sd)))
    assert (dest / "stable.json").is_file() and not (dest / "leftovers" / "stable.json").exists()


# ---- open runs and owns overlap (#493, #1324, #1421) ----
OWNS = "src/x.py"
OPEN_PLAN = "# P\n\n### T1 a\n**Owns:** {owns}\n"
TAIL = "; the run that merges second merges the default branch first"
TWO = ("# P\n**Goal:** t.\n\n```mermaid\nflowchart LR\n  T1[a]\n  T2[b]\n  %% taskgraph\n  T1 --> T2\n```\n\n"
       "### T1 a · Complexity 1 · Est. context 20k\n**Owns:** src/x.py, tests/test_x.py\n**Components:** 1\n"
       "**LOC owned:** 10\n**Tests:** fast\n**Model:** sonnet\n\n"
       "### T2 b · Complexity 1 · Est. context 20k\n**Owns:** src/x.py, docs/d.md\n**Components:** 1\n"
       "**LOC owned:** 10\n**Tests:** fast\n**Model:** sonnet\n")


def ogit(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout


def orepo(tmp_path):
    main = tmp_path.resolve() / "repo"
    main.mkdir()
    ogit(main, "init", "-q", "-b", "main")
    ogit(main, "config", "user.name", "t")
    ogit(main, "config", "user.email", "t@t")
    (main / "a.py").write_text("a\n")
    ogit(main, "add", ".")
    ogit(main, "commit", "-q", "-m", "init")
    return main


def add_plan(root, owns):
    plan = root / "docs" / "plan.md"
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text(OPEN_PLAN.format(owns=owns), encoding="utf-8")
    (root / ".superlite").mkdir(exist_ok=True)
    (root / ".superlite" / "stable.json").write_text(json.dumps({"plan": str(plan)}), encoding="utf-8")
    return plan


def add_wt(main, name, owns=None):
    wt = main / ".claude" / "worktrees" / name
    ogit(main, "worktree", "add", "-q", "-b", f"superlite/{name}", str(wt), "HEAD")
    if owns is not None:
        add_plan(wt, owns)
    return wt


def backlog(main, *batches):
    (main / ".superlite").mkdir(exist_ok=True)
    (main / ".superlite" / "backlog.json").write_text(json.dumps({"batches": list(batches)}), encoding="utf-8")


def overlap(out):
    return [ln for ln in out.splitlines() if "OVERLAP" in ln]


def test_plan_run_found_with_its_owns(tmp_path):
    main = orepo(tmp_path)
    mine = add_wt(main, "mine")
    other = add_wt(main, "other", owns="tests/test_x.py, src/x.py")
    assert worktree.open_runs(mine, here=mine) == [
        {"label": "superlite/other", "path": other.as_posix(), "files": ["src/x.py", "tests/test_x.py"]}]
    (other / "docs" / "plan.md").unlink()
    assert worktree.open_runs(mine, here=mine) == []


def test_own_run_and_ended_runs_are_skipped(tmp_path):
    main = orepo(tmp_path)
    mine = add_wt(main, "mine", owns="src/x.py")
    add_wt(main, "ended")
    assert worktree.open_runs(mine, here=mine) == []
    backlog(main, {"id": "B8", "state": "running", "worktree": str(mine), "files": ["a.py"]})
    assert worktree.open_runs(mine, here=mine) == []
    (tmp_path / "none").mkdir()
    assert worktree.open_runs(tmp_path / "none", here=tmp_path / "none") == []


def test_open_backlog_batches_count_planned_and_shipped_do_not(tmp_path):
    main = orepo(tmp_path)
    mine = add_wt(main, "mine")
    b9, b10 = add_wt(main, "b9"), add_wt(main, "b10")
    backlog(main,
            {"id": "B9", "state": "running", "worktree": str(b9), "files": ["src/y.py"]},
            {"id": "B10", "state": "shipped", "worktree": str(b10), "files": ["src/z.py"]},
            {"id": "B11", "state": "planned", "worktree": None, "files": ["src/w.py"]},
            {"id": "B12", "state": "parked", "worktree": str(main / "gone"), "files": ["src/v.py"]})
    assert worktree.open_runs(mine, here=mine) == [{"label": "B9 (running)", "path": b9.as_posix(), "files": ["src/y.py"]}]


def test_batch_files_and_plan_owns_merge(tmp_path):
    main = orepo(tmp_path)
    mine = add_wt(main, "mine")
    b9 = add_wt(main, "b9", owns="src/x.py, src/y.py")
    backlog(main, {"id": "B9", "state": "needs_decision", "worktree": str(b9), "files": ["src/y.py", "docs/d.md"]})
    assert worktree.open_runs(mine, here=mine) == [
        {"label": "B9 (needs_decision)", "path": b9.as_posix(), "files": ["docs/d.md", "src/x.py", "src/y.py"]}]


def test_broken_backlog_json_is_ignored_and_main_checkout_counts(tmp_path):
    main = orepo(tmp_path)
    mine = add_wt(main, "mine")
    other = add_wt(main, "other", owns="src/x.py")
    (main / ".superlite").mkdir()
    (main / ".superlite" / "backlog.json").write_text("{not json", encoding="utf-8")
    assert [r["path"] for r in worktree.open_runs(mine, here=mine)] == [other.as_posix()]
    shutil.rmtree(other)
    ogit(main, "worktree", "prune")
    add_plan(main, "a.py")
    assert worktree.open_runs(mine, here=mine) == [{"label": "main", "path": main.as_posix(), "files": ["a.py"]}]


@pytest.mark.parametrize("mine, theirs, want", [
    (["a.py", "src/b.py", "docs/x.md"], ["src/", "a.py"], ["a.py", "src/b.py"]),
    (["tests/test_*.py"], ["tests/test_x.py"], ["tests/test_*.py"]),
    (["tests/test_x.py"], ["tests/test_*.py"], ["tests/test_x.py"]),
    (["src/a*.py"], ["src/ab*.py"], ["src/a*.py"]),
    (["src/a*.py"], ["src/b*.py"], []),
    (["./a.py"], ["a.py"], ["./a.py"]),
    (["a.py", "a.py"], ["a.py"], ["a.py"]),
    (["a.py"], ["b.py"], []),
    ([], ["a.py"], []),
])
def test_overlaps(mine, theirs, want):
    assert worktree.overlaps(mine, theirs) == want


def test_shown_list_and_overlap_line():
    assert worktree.shown_list(["a", "b"]) == "a, b"
    assert worktree.shown_list([f"f{i}" for i in range(7)]) == "f0, f1, f2, f3, f4 (+2 more)"
    run_ = {"label": "B9 (running)", "path": "/r/wt", "files": ["a.py"]}
    assert worktree.overlap_line(run_, ["a.py"]) == "OVERLAP: a.py also owned by open run B9 (running) at /r/wt" + TAIL


def ensure(cwd, topic):
    return subprocess.run([str(SCRIPTS / "sl"), "worktree", "ensure", topic], cwd=cwd, capture_output=True, text=True, timeout=60)


def test_ensure_names_open_runs_or_overlaps(tmp_path):
    main = orepo(tmp_path)
    r = ensure(main, "solo")
    assert r.returncode == 0 and "open run" not in r.stderr and "OVERLAP" not in r.stderr
    other = add_wt(main, "other", owns="src/x.py, src/y.py")
    one = add_wt(main, "one", owns="lib/z.py")
    r = ensure(main, "new thing")
    assert r.returncode == 0 and r.stdout.strip() == (main / ".claude" / "worktrees" / "superlite-new-thing").as_posix()
    hint = "; keep your plan's Owns off them (plan lint warns on a shared file)"
    assert [ln for ln in r.stderr.splitlines() if "open run" in ln] == [
        f"worktree: open run superlite/one at {one.as_posix()} owns 1 file: lib/z.py" + hint,
        f"worktree: open run superlite/other at {other.as_posix()} owns 2 files: src/x.py, src/y.py" + hint]
    mine = add_wt(main, "mine", owns="src/x.py, docs/m.md")
    r = ensure(mine, "mine")
    assert r.returncode == 0 and r.stdout.strip() == mine.as_posix()
    assert r.stderr.splitlines() == [
        f"worktree: WARNING: OVERLAP: src/x.py also owned by open run superlite/other at {other.as_posix()}" + TAIL]


def my_plan(tmp_path):
    main = orepo(tmp_path)
    mine = add_wt(main, "mine")
    plan = mine / "docs" / "p.md"
    plan.parent.mkdir(parents=True)
    plan.write_text(TWO, encoding="utf-8")
    return main, plan


def test_lint_warns_per_run_with_task_ids(tmp_path):
    main, plan = my_plan(tmp_path)
    b9 = add_wt(main, "b9")
    backlog(main, {"id": "B9", "state": "running", "worktree": str(b9), "files": ["src/x.py", "tests/"]})
    other = add_wt(main, "other", owns="docs/*.md")
    assert overlap(pt("lint", "--plan", plan).out) == [
        f"WARNING: OVERLAP: src/x.py (T1, T2), tests/test_x.py (T1) also owned by open run B9 (running) at {b9.as_posix()}" + TAIL,
        f"WARNING: OVERLAP: docs/d.md (T2) also owned by open run superlite/other at {other.as_posix()}" + TAIL]


def test_overlap_is_never_an_issue(tmp_path):
    main, plan = my_plan(tmp_path)
    assert plan_tools.cross_run_warnings(plan_tools.Plan.load(str(plan))) == []
    before = pt("lint", "--plan", plan)
    other = add_wt(main, "other", owns="src/")
    after = pt("lint", "--plan", plan)
    assert overlap(before.out) == [] and len(overlap(after.out)) == 1 and after.returncode == before.returncode

    def issues(out):
        return [ln for ln in out.splitlines() if ln.startswith("ISSUE:")]
    assert issues(after.out) == issues(before.out)
    assert plan_tools.cross_run_warnings(plan_tools.Plan.load(str(plan))) == [
        f"WARNING: OVERLAP: src/x.py (T1, T2) also owned by open run superlite/other at {other.as_posix()}" + TAIL]


def test_plan_outside_git_has_no_overlap_line(tmp_path):
    plan = tmp_path / "p.md"
    plan.write_text(TWO, encoding="utf-8")
    assert overlap(pt("lint", "--plan", plan).out) == []


@pytest.fixture
def idle_home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "caller")
    monkeypatch.delenv("CLAUDE_PID", raising=False)


@pytest.fixture
def child():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    yield p
    p.kill()
    p.wait()


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def plan_in_superlite(root, owns=OWNS):
    sd = root / ".superlite"
    sd.mkdir(exist_ok=True)
    plan = sd / "plan.md"
    plan.write_text(f"# P\n\n### T1 a\n**Owns:** {owns}\n", encoding="utf-8")
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan)}), encoding="utf-8")


def idle_wt(main, name, owns=OWNS):
    """A worktree at main's HEAD whose plan sits in its .superlite: no commit, no change outside .superlite."""
    wt = main / ".claude" / "worktrees" / name
    ogit(main, "worktree", "add", "-q", "-b", f"superlite/{name}", str(wt), "HEAD")
    plan_in_superlite(wt, owns)
    return wt


def bind(wt, sid, pid):
    """Session `sid` owns wt/.superlite; line 2 of its binding is `pid` ("" for none)."""
    sd = wt / ".superlite"
    (sd / "session").write_text(sid + "\n", encoding="utf-8")
    b = Path(os.environ["SUPERLITE_HOME"]) / "sessions"
    b.mkdir(parents=True, exist_ok=True)
    (b / sid).write_text(f"{sd.as_posix()}\n{pid}\n{wt.as_posix()}\n", encoding="utf-8")


def labels(main):
    return [r["label"] for r in worktree.open_runs(main)]


def test_idle_worktree_is_not_an_open_run(tmp_path, idle_home):
    main = orepo(tmp_path)
    wt = idle_wt(main, "old")
    (wt / ".superlite" / "progress.md").write_text("- start x\n", encoding="utf-8")
    assert worktree.open_runs(main) == []
    assert worktree.idle_run(wt, "main") is True and worktree.idle_run(wt, None) is False


def test_only_the_live_owner_gives_an_overlap_line(tmp_path, idle_home, child):
    main = orepo(tmp_path)
    idle_wt(main, "old")
    bind(idle_wt(main, "live"), "owner", child.pid)
    lines = worktree.ensure_lines(idle_wt(main, "me"), "exists")
    assert len(lines) == 1
    assert lines[0].startswith("worktree: WARNING: OVERLAP: src/x.py also owned by open run superlite/live at ")


@pytest.mark.parametrize("pid, counts", [("dead", False), ("", True), ("abc", True), ("0", True), ("-5", True), ("1x", True)])
def test_owner_pid_decides(tmp_path, idle_home, pid, counts):
    main = orepo(tmp_path)
    bind(idle_wt(main, "odd"), "sid", dead_pid() if pid == "dead" else pid)
    assert labels(main) == (["superlite/odd"] if counts else [])


def test_owner_bound_elsewhere_does_not_count(tmp_path, idle_home, child):
    main = orepo(tmp_path)
    bind(idle_wt(main, "old"), "moved", child.pid)
    other = tmp_path / "elsewhere" / ".superlite"
    other.mkdir(parents=True)
    (Path(os.environ["SUPERLITE_HOME"]) / "sessions" / "moved").write_text(
        f"{other.as_posix()}\n{child.pid}\n{tmp_path.as_posix()}\n", encoding="utf-8")
    assert worktree.open_runs(main) == []


@pytest.mark.parametrize("state, counts", [("busy", True), ("starting", True), ("ready", False), ("stopped", False), ("blocked", False)])
def test_worker_with_a_task_in_flight_counts(tmp_path, idle_home, state, counts):
    main = orepo(tmp_path)
    wt = idle_wt(main, "fl")
    (wt / ".superlite" / "fleet.json").write_text(json.dumps({"on": True, "workers": {"W1": {"state": state}}}), encoding="utf-8")
    assert labels(main) == (["superlite/fl"] if counts else [])


def test_commit_beyond_or_behind_the_default_branch(tmp_path, idle_home):
    main = orepo(tmp_path)
    idle_wt(main, "old")
    (main / "c.py").write_text("c\n", encoding="utf-8")
    ogit(main, "add", "c.py")
    ogit(main, "commit", "-q", "-m", "c")
    assert worktree.open_runs(main) == []
    wt = idle_wt(main, "work")
    (wt / "b.py").write_text("b\n", encoding="utf-8")
    ogit(wt, "add", "b.py")
    ogit(wt, "commit", "-q", "-m", "b")
    assert labels(main) == ["superlite/work"]


@pytest.mark.parametrize("change", ["modified", "staged", "untracked"])
def test_uncommitted_change_counts(tmp_path, idle_home, change):
    main = orepo(tmp_path)
    wt = idle_wt(main, "dirty")
    if change == "untracked":
        (wt / "new.py").write_text("n\n", encoding="utf-8")
    else:
        (wt / "a.py").write_text("changed\n", encoding="utf-8")
        if change == "staged":
            ogit(wt, "add", "a.py")
    assert labels(main) == ["superlite/dirty"]


def test_no_default_branch_counts(tmp_path, idle_home):
    main = orepo(tmp_path)
    ogit(main, "branch", "-m", "main", "trunk")
    idle_wt(main, "old")
    assert worktree.default_ref(main) is None and labels(main) == ["superlite/old"]


def test_live_batch_keeps_an_idle_worktree_shipped_does_not(tmp_path, idle_home):
    main = orepo(tmp_path)
    wt = idle_wt(main, "lead")
    backlog(main, {"id": "B9", "state": "running", "worktree": str(wt), "files": ["docs/y.md"]})
    assert [(r["label"], r["files"]) for r in worktree.open_runs(main)] == [("B9 (running)", ["docs/y.md", OWNS])]
    backlog(main, {"id": "B8", "state": "shipped", "worktree": str(wt), "files": ["docs/y.md"]})
    assert worktree.open_runs(main) == []


def test_idle_main_checkout_is_not_an_open_run(tmp_path, idle_home):
    main = orepo(tmp_path)
    me = idle_wt(main, "me")
    with open(main / ".git" / "info" / "exclude", "a", encoding="utf-8") as f:
        f.write(".claude/\n")
    plan_in_superlite(main)
    assert worktree.open_runs(me, here=me) == []
    (main / "a.py").write_text("changed\n", encoding="utf-8")
    assert [r["label"] for r in worktree.open_runs(me, here=me)] == ["main"]


def test_a_failing_status_or_windows_owner_counts(tmp_path, idle_home, monkeypatch):
    main = orepo(tmp_path)
    idle_wt(main, "old")
    real = wt_l1.git
    with monkeypatch.context() as m:
        m.setattr(wt_l1, "git", lambda root, *a: (128, "", "boom") if a[:1] == ("status",) else real(root, *a))
        assert labels(main) == ["superlite/old"]
    bind(idle_wt(main, "win"), "winpid", dead_pid())

    class NtOs:
        name = "nt"

        def __getattr__(self, attr):
            return getattr(os, attr)
    monkeypatch.setattr(wt_l1, "os", NtOs())
    assert labels(main) == ["superlite/win"]


def add_tree(run_, rel):
    """A detached tree at `run/.superlite/<rel>` whose `.superlite` links to the run's, as trees.py makes it."""
    tree = run_ / ".superlite" / rel
    ogit(run_, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
    (tree / ".superlite").symlink_to(run_ / ".superlite", target_is_directory=True)
    return tree


@pytest.mark.parametrize("rel", ["trees/T2", "mutate/m1"])
def test_own_task_or_mutate_tree_not_an_open_run(tmp_path, rel):
    mine = add_wt(orepo(tmp_path), "mine", owns="src/x.py")
    tree = add_tree(mine, rel)
    assert worktree.open_runs(mine, here=mine) == []
    assert worktree.open_runs(tree, here=tree) == []


def test_main_task_tree_not_a_second_run(tmp_path):
    main = orepo(tmp_path)
    mine = add_wt(main, "mine")
    add_plan(main, "a.py")
    add_tree(main, "trees/T1")
    assert worktree.open_runs(mine, here=mine) == [{"label": "main", "path": main.as_posix(), "files": ["a.py"]}]


def test_main_run_still_sees_claude_worktrees(tmp_path):
    main = orepo(tmp_path)
    add_plan(main, "a.py")
    lead = add_wt(main, "lead", owns="src/x.py")
    assert worktree.open_runs(main, here=main) == [{"label": "superlite/lead", "path": lead.resolve().as_posix(), "files": ["src/x.py"]}]


def test_worker_tree_below_superlite_and_batch_on_a_tree_skipped(tmp_path):
    main = orepo(tmp_path)
    mine = add_wt(main, "mine")
    wt = mine / ".superlite" / "trees" / "worker-W1"
    ogit(mine, "worktree", "add", "-q", "--detach", str(wt), "HEAD")
    add_plan(wt, "src/x.py")
    assert worktree.open_runs(mine, here=mine) == []
    theirs = add_wt(main, "theirs")
    (theirs / ".superlite").mkdir()
    tree = add_tree(theirs, "trees/T1")
    backlog(main, {"id": "B1", "state": "running", "worktree": str(tree), "files": ["src/y.py"]})
    assert worktree.open_runs(mine, here=mine) == []


def test_lint_prints_no_overlap_for_own_tree(tmp_path):
    mine = add_wt(orepo(tmp_path), "mine", owns="src/x.py")
    plan = mine / "docs" / "plan.md"
    plan.write_text(TWO, encoding="utf-8")
    add_tree(mine, "trees/T2")
    out = pt("lint", "--plan", plan).out
    assert overlap(out) == [], out


# ---- release tags ----
def test_release_level_examples():
    assert rt.level("1.5.244", "1.5.245") == "patch"
    assert rt.level("1.5.244", "1.6.0") == "minor"
    assert rt.level("1.5.244", "2.0.0") == "major"
    assert rt.level("1.5.244", "1.5.243") == "invalid" and rt.level("1.5", "1.6.0") == "invalid" and rt.level("1.5.244", "x") == "invalid"
    assert rt.level("1.5.244", "1.5.244") == "none"


def tgit(cwd, *a):
    env = {k: v for k, v in os.environ.items() if k not in GIT_VARS}
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *a], env=env,
                          capture_output=True, text=True, check=True).stdout.strip()


def test_tag_annotated_exists_and_never_raises(tmp_path):
    repo = tmp_path
    tgit(repo, "init", "-q", "-b", "main")
    (repo / "f").write_text("x")
    tgit(repo, "add", ".")
    tgit(repo, "commit", "-q", "-m", "c")
    tgit(repo, "config", "user.name", "t")
    tgit(repo, "config", "user.email", "t@t")
    assert rt.tag(repo, "1.5.245", tgit(repo, "rev-parse", "HEAD"), push=False) == "tag v1.5.245 created"
    assert tgit(repo, "cat-file", "-t", "v1.5.245") == "tag"
    assert tgit(repo, "tag", "-n1", "v1.5.245").endswith("Version 1.5.245")
    (repo / "f").write_text("y")
    tgit(repo, "commit", "-qam", "d")
    before = tgit(repo, "rev-parse", "v1.5.245^{}")
    assert rt.tag(repo, "1.5.245", tgit(repo, "rev-parse", "HEAD"), push=False) == "tag v1.5.245 exists"
    assert tgit(repo, "rev-parse", "v1.5.245^{}") == before and tgit(repo, "tag").split() == ["v1.5.245"]
    r = rt.tag(repo, "1.5.246", "nosuchsha", push=False)
    assert r.startswith("tag v1.5.246 failed: ") and len(r.splitlines()) == 1


def test_tag_push_cmd(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(rt, "_run", lambda cmd, cwd=None, timeout=None: (calls.append(cmd), (0, ""))[1])
    assert rt.tag(tmp_path, "1.5.245", "abc1234") == "tag v1.5.245 pushed"
    assert calls == [["git", "fetch", "origin"], ["git", "tag", "-a", "v1.5.245", "-m", "Version 1.5.245", "abc1234"],
                     ["git", "push", "origin", "refs/tags/v1.5.245"]]


def _setup_version(sh, cur):
    (sh.wt / "scripts" / "bump-version.sh").write_text("")
    (sh.wt / "package.json").write_text(json.dumps({"version": cur}))
    (sh.wt / ".version-bump.json").write_text(json.dumps({"files": [{"path": "package.json", "field": "version"}]}))


def test_bump_refuses_minor_and_bumps_patch(sh, capsys):
    locked(sh, capsys)
    _setup_version(sh, "1.5.244")
    assert ship(capsys, "B1", "bump", "--version", "1.6.0") == (2, "refused: a lead bumps the patch number only (sl release minor|major)\n")
    assert not any(c[:2] == ["bash", "scripts/bump-version.sh"] for c in sh.calls)
    assert ship(capsys, "B1", "bump", "--version", "1.5.245") == (0, "B1 version 1.5.245\n")
    (sh.wt / "package.json").write_text('{"version": "1.5.245"}')
    bs.update(bs.path(sh.root), lambda d: bs.batch(d, "B1").pop("version", None))
    assert ship(capsys, "B1", "bump") == (0, "B1 version 1.5.246\n")


@pytest.mark.parametrize("tag_result", ["tag v1.5.245 pushed", "tag v1.5.245 failed: boom"])
def test_merge_tags(sh, capsys, monkeypatch, tag_result):
    locked(sh, capsys)
    bs.update(bs.path(sh.root), lambda d: bs.batch(d, "B1").update({"version": "1.5.245"}))
    body_ = sh.wt / "b.md"
    body_.write_text("Batch B1.\n")
    tags = []
    monkeypatch.setattr(rt, "tag", lambda root, v, sha, push=True: (tags.append((v, sha)), tag_result)[1])
    sh.replies = {"maxapp ship": (0, "merged #12 as abc\n"),
                  "gh pr view 12 -R o/r --json mergeCommit -q .mergeCommit.oid": (0, "abc1234def\n")}
    rc, out = ship(capsys, "B1", "merge", "--title", "t", "--body-file", str(body_))
    assert rc == 0 and tag_result in out and tags == [("1.5.245", "abc1234def")]
    assert ["gh", "pr", "view", "12", "-R", "o/r", "--json", "mergeCommit", "-q", ".mergeCommit.oid"] in sh.calls


# ---- run archive (#843) ----
@pytest.fixture
def arepo(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    tgit(main, "init", "-q")
    (main / "f").write_text("x")
    tgit(main, "add", "f")
    tgit(main, "commit", "-qm", "c")
    wt = tmp_path / "wt"
    tgit(main, "worktree", "add", "-q", str(wt), "-b", "feat")
    return main, wt


def test_archive_dir_of_a_worktree_is_main(arepo, tmp_path):
    main, wt = arepo
    want = (main / ".superlite" / "runs").resolve()
    assert run_archive.archive_dir(wt / ".superlite") == want and run_archive.archive_dir(main / ".superlite") == want
    sd = tmp_path / "x" / ".superlite"
    assert run_archive.archive_dir(sd) == sd / "runs"
    assert "backlog_state" not in Path(run_archive.__file__).read_text()


def test_new_run_names_and_clash(arepo, monkeypatch):
    main, wt = arepo
    sd = wt / ".superlite"
    a = run_archive.new_run(sd, "B222")
    assert a.is_dir() and a.parent == (main / ".superlite" / "runs").resolve()
    assert re.fullmatch(r"\d{8}-\d{6}-B222", a.name)
    monkeypatch.setattr(time, "strftime", lambda *_a: "20261114-235958")
    b, c = run_archive.new_run(sd, "B222"), run_archive.new_run(sd, "B222")
    assert b.name == "20261114-235958-B222" and c.name == "20261114-235958-B222-2" and b.is_dir() and c.is_dir()
    assert run_archive.new_run(sd, "a b/c").name == "20261114-235958-a-b-c"
    assert run_archive.new_run(sd, "x" * 60).name == "20261114-235958-" + "x" * 40
    monkeypatch.undo()
    assert re.fullmatch(r"\d{8}-\d{6}", run_archive.new_run(sd).name)


def test_new_run_falls_back_when_archive_unwritable(tmp_path, monkeypatch):
    ro = tmp_path / "ro"
    ro.mkdir()
    ro.chmod(0o500)
    try:
        monkeypatch.setattr(run_archive, "archive_dir", lambda sd: ro / "sub" / "runs")
        sd = tmp_path / "wt" / ".superlite"
        r = run_archive.new_run(sd, "L")
        assert r.parent == sd / "runs" and r.is_dir()
    finally:
        ro.chmod(0o700)


def test_manifest_round_trip(tmp_path):
    run_ = tmp_path / "r"
    run_.mkdir()
    p = run_archive.write_manifest(run_, {"id": "x", "batch": None})
    assert p == run_ / "run.json" and run_archive.read_manifest(run_) == {"id": "x", "batch": None}
    for bad in ("{nope", "[1]"):
        p.write_text(bad)
        assert run_archive.read_manifest(run_) == {}
    p.unlink()
    assert run_archive.read_manifest(run_) == {}


def test_runs_newest_first(tmp_path):
    arch = tmp_path / "runs"
    (arch / "20261101-120000").mkdir(parents=True)
    new = arch / "20261114-235958-B1"
    new.mkdir()
    run_archive.write_manifest(new, {"batch": "B1"})
    (arch / "stray.txt").write_text("x")
    got = run_archive.runs(arch)
    assert [r["id"] for r in got] == ["20261114-235958-B1", "20261101-120000"]
    assert got[0]["batch"] == "B1" and got[0]["dir"] == new and set(got[1]) == {"id", "dir"}
    assert run_archive.runs(tmp_path / "missing") == []


def test_run_dirs_matches_checkout(arepo, tmp_path):
    main, wt = arepo
    arch = main / ".superlite" / "runs"
    mine, other, ofmain = arch / "20261114-000000", arch / "20261114-000001", arch / "20261114-000002"
    for d, w in ((mine, wt.resolve()), (other, tmp_path / "elsewhere"), (ofmain, main.resolve())):
        d.mkdir(parents=True)
        run_archive.write_manifest(d, {"worktree": str(w)})
    legacy = wt / ".superlite" / "runs" / "20261101-120000"
    legacy.mkdir(parents=True)
    assert run_archive.run_dirs(wt / ".superlite") == [legacy, mine.resolve()]
    assert run_archive.run_dirs(tmp_path / "nowhere" / ".superlite") == []
    mlegacy = arch / "20261101-120000"
    mlegacy.mkdir()
    assert [p.name for p in run_archive.run_dirs(main / ".superlite")] == [mlegacy.name, ofmain.name]


def test_prune_keeps_ledgers(tmp_path):
    arch = tmp_path / "runs"
    outside = tmp_path / "outside.txt"
    outside.write_text("keep me")
    names = ["20261101-000000", "20261102-000000", "20261103-000000"]
    for n in names:
        r = arch / n
        (r / "briefs").mkdir(parents=True)
        for f in ("run.json", "progress.md", "metrics.jsonl", "test-summary-1.json", "build-report.json", "plan.md"):
            (r / f).write_text("{}")
        (r / "briefs" / "x.md").write_text("b")
        (r / "lnk").symlink_to(outside)
    assert run_archive.prune(arch, keep=1) == 2
    new = arch / names[2]
    assert (new / "plan.md").exists() and (new / "briefs" / "x.md").exists() and (new / "lnk").is_symlink()
    for n in names[:2]:
        assert sorted(p.name for p in (arch / n).iterdir()) == [
            "build-report.json", "metrics.jsonl", "progress.md", "run.json", "test-summary-1.json"]
    assert outside.read_text() == "keep me" and run_archive.prune(arch, keep=1) == 0
    assert run_archive._trim(tmp_path / "gone") is False


def test_run_survives_worktree_removal(tmp_path):
    main, src = tmp_path / "main", tmp_path / "src"
    main.mkdir()
    src.mkdir()
    tgit(main, "init", "-q")
    (main / "f").write_text("x")
    tgit(main, "add", "f")
    tgit(main, "commit", "-qm", "c")
    wt, wt2 = tmp_path / "wt", tmp_path / "wt2"
    tgit(main, "worktree", "add", "-q", str(wt), "-b", "feat")
    tgit(main, "worktree", "add", "-q", str(wt2), "-b", "other")
    sp = mech_plan(src, 2, name="p.md")
    setup_run(src)
    cp_ = hrun(REPORT, "--plan", sp, "--dir", src / ".superlite", cwd=src)
    assert cp_.returncode == 0, cp_.both
    plans = wt / "docs" / "plans"
    plans.mkdir(parents=True)
    plan = plans / "p.md"
    plan.write_text("# plan\n")
    for ext in ("md", "json"):
        shutil.copy(src / f"p.build-report.{ext}", plans / f"p.build-report.{ext}")
    tgit(wt, "add", "docs")
    tgit(wt, "commit", "-qm", "plan")
    sd = wt / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan)}))
    (sd / "progress.md").write_text("".join("- tests full passed=900 failed=0 skipped=2 seconds=240\n" for _ in range(3)))
    (sd / "metrics.jsonl").write_text("{}\n")
    (sd / "briefs" / "lead.md").write_text("# Lead brief: B9 (t)\n")
    cp_ = hrun("orchestrator", "end", "--plan", plan, cwd=wt)
    assert cp_.returncode == 0, cp_.both
    tgit(main, "worktree", "remove", "--force", str(wt))
    assert not wt.exists()
    lst = hrun(REPORT, "--list", "--root", main, cwd=main).out
    m = re.search(r"^  (\S+-B9)  p  B9  ", lst, re.M)
    assert m, lst
    rid = m.group(1)
    assert hrun(REPORT, "--show", rid, "--root", main, cwd=main).out.startswith("build report (projected -> actual)")
    want = (main / ".superlite" / "runs" / rid / "progress.md").resolve()
    assert want in predict_live.ledger_paths(main) and want in predict_live.ledger_paths(wt2)


# ---- final-review stops outlive `orchestrator end` (#1559) ----
FLEET = "fleet:superlite:final-reviewer"
LAUNCH = {"ev": "launch", "t": 1000, "agent_id": "W5", "type": FLEET}
SUB = {"ev": "stop", "t": 3000, "agent_id": "a1", "type": "superlite:final-reviewer"}
IMPL = {"ev": "stop", "t": 3500, "agent_id": "a2", "type": "superlite:implementer"}
W5 = {"ev": "stop", "t": 2000, "agent_id": "W5", "type": FLEET, "last": "Verdict: APPROVED"}


def put(sd, rel, *objs):
    p = Path(sd) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join((o if isinstance(o, str) else json.dumps(o)) + "\n" for o in objs))


def kept(sd):
    p = Path(sd) / run_archive.FINAL_REVIEWS
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def two(sd):
    put(sd, "metrics.jsonl", LAUNCH, SUB, IMPL)
    put(sd, "remote/W5/metrics.jsonl", W5)


def test_keeps_remote_and_local_reviewer_stops_once(tmp_path):
    two(tmp_path)
    assert run_archive.keep_final_reviews(tmp_path) == 2
    assert sorted(kept(tmp_path), key=lambda d: d["t"]) == [{**W5, "branch": ""}, {**SUB, "branch": ""}]
    assert run_archive.keep_final_reviews(tmp_path) == 0 and len(kept(tmp_path)) == 2


def test_kept_lines_carry_branch(tmp_path):
    two(tmp_path)
    assert run_archive.keep_final_reviews(tmp_path, "feat") == 2
    assert [d["branch"] for d in kept(tmp_path)] == ["feat", "feat"]
    assert run_archive.keep_final_reviews(tmp_path, "other") == 0


@pytest.mark.parametrize("rel, rows", [
    ("remote/W5/metrics.jsonl", [{**W5, "last": "working"}]),
    ("metrics.jsonl", [LAUNCH]),
    ("remote/W5/metrics.jsonl", [{**W5, "last": {"x": "Verdict: APPROVED"}}]),
])
def test_stops_that_are_not_kept(tmp_path, rel, rows):
    put(tmp_path, rel, *rows)
    assert run_archive.keep_final_reviews(tmp_path) == 0
    assert not (tmp_path / run_archive.FINAL_REVIEWS).exists()


@pytest.mark.parametrize("rows", [["not json", "[]", SUB], ["[" * 100000 + "]" * 100000, SUB],
                                  [{**SUB, "agent_id": ["x"]}, {**SUB, "t": "5"}, {**SUB, "t": True}, {**SUB, "type": 7}, SUB]])
def test_invalid_rows_are_skipped(tmp_path, rows):
    put(tmp_path, "metrics.jsonl", *rows)
    assert run_archive.keep_final_reviews(tmp_path) == 1


def test_malformed_kept_lines_are_skipped(tmp_path):
    bad = [{**SUB, "agent_id": ["x"]}, {**SUB, "t": "5"}, {**SUB, "t": True}, {**SUB, "type": 7}]
    put(tmp_path, run_archive.FINAL_REVIEWS, *bad, {**SUB, "agent_id": "k"})
    put(tmp_path, "metrics.jsonl", {**SUB, "agent_id": "n"})
    assert run_archive.keep_final_reviews(tmp_path) == 1


def test_cap_keeps_newest_100(tmp_path):
    put(tmp_path, run_archive.FINAL_REVIEWS, *({**SUB, "t": i, "agent_id": f"k{i}"} for i in range(1, 101)))
    put(tmp_path, "metrics.jsonl", {**SUB, "t": 101, "agent_id": "k101"})
    assert run_archive.keep_final_reviews(tmp_path) == 1
    assert [d["t"] for d in kept(tmp_path)] == list(range(2, 102))


def test_unwritable_state_dir_returns_zero(tmp_path):
    f = tmp_path / "file"
    f.write_text("x")
    assert run_archive.keep_final_reviews(f / "sd") == 0
    assert run_archive.keep_review(f / "sd", "W8", "APPROVED", "feat") is False


def test_unicode_branch_and_line_separator_are_written_raw(tmp_path):
    put(tmp_path, "metrics.jsonl", SUB)
    assert run_archive.keep_final_reviews(tmp_path, "fix/ü") == 1
    assert '"branch": "fix/ü"' in (tmp_path / run_archive.FINAL_REVIEWS).read_text(encoding="utf-8")
    other = tmp_path / "o"
    row = {**W5, "last": "Verdict: APPROVED \u2028 note"}
    put(other, "metrics.jsonl", json.dumps(row, ensure_ascii=False))
    assert run_archive.keep_final_reviews(other) == 1 and run_archive.keep_final_reviews(other) == 0
    text = (other / run_archive.FINAL_REVIEWS).read_text(encoding="utf-8")
    assert [json.loads(x) for x in text.split("\n") if x] == [{**row, "branch": ""}]


def test_keep_review_appends_collected_line(tmp_path):
    before = int(time.time() * 1000)
    assert run_archive.keep_review(tmp_path, "W8", "APPROVED", "feat") is True
    [d] = kept(tmp_path)
    assert d["t"] >= before
    assert {**d, "t": 0} == {"ev": "stop", "t": 0, "agent_id": "W8", "type": FLEET,
                             "last": "Verdict: APPROVED (collected by fleet wait)", "branch": "feat"}


def test_writers_lock_a_stable_sidecar(tmp_path, monkeypatch):
    seen = []
    real = run_archive.jsonfile.locked

    def spy(path):
        seen.append(Path(path))
        return real(path)
    monkeypatch.setattr(run_archive.jsonfile, "locked", spy)
    put(tmp_path, "metrics.jsonl", SUB)
    assert run_archive.keep_final_reviews(tmp_path) == 1
    assert run_archive.keep_review(tmp_path, "W8", "APPROVED", "feat") is True
    assert seen == [tmp_path / "final-reviews.lock"] * 2


def test_concurrent_writers_at_the_cap_keep_both_lines(tmp_path):
    put(tmp_path, run_archive.FINAL_REVIEWS, *({**SUB, "t": i, "agent_id": f"k{i}"} for i in range(1, 101)))
    ts = [threading.Thread(target=run_archive.keep_review, args=(tmp_path, f"N{i}", "APPROVED", "feat")) for i in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    ids = {d["agent_id"] for d in kept(tmp_path)}
    assert len(kept(tmp_path)) == 100 and {f"N{i}" for i in range(6)} <= ids


def test_end_keeps_verdict_before_moving_metrics_and_passes_the_branch(repo):
    sd = repo / ".superlite"
    put(sd, "stable.json", {})
    two(sd)
    orchestrator.end(sd)
    assert not (sd / "metrics.jsonl").exists() and len(kept(sd)) == 2
    assert {d["branch"] for d in kept(sd)} == {"feat"}
    assert json.loads(next((sd / "runs").glob("*/run.json")).read_text())["branch"] == "feat"


def test_end_lists_each_final_review_with_its_head_in_the_manifest(repo):  # #1970: the worktree and its final-reviews.jsonl go, run.json stays
    sd = repo / ".superlite"
    start = datetime(2026, 12, 12, 10, 0)
    put(sd, "orchestrator.json", {"mode": "ai", "started": start.isoformat(), "time": start.isoformat()})
    t = int(start.timestamp() * 1000)
    row = {**W5, "branch": "feat", "dirty": False}
    put(sd, run_archive.FINAL_REVIEWS, {**row, "t": t - 5000, "label": "FR1", "head": "0" * 40, "verdict": "APPROVED"},  # an earlier run
        {**row, "t": t + 1000, "label": "FR1", "head": "a" * 40, "verdict": "CHANGES_REQUESTED"},
        {**row, "t": t + 2000},  # a stop row without a head
        {**row, "t": t + 3000, "label": "FR2", "head": "b" * 40, "verdict": "APPROVED", "dirty": True},
        {**row, "t": t + 4000, "label": "FR3", "head": "c" * 40, "verdict": "APPROVED"})
    sol = {"status": "ok", "verdict": "APPROVED"}
    put(sd, "opinions/review-1.json", {"stage": "review", "head": "a" * 40, "round": 1, "members": {"sol": sol}})
    put(sd, "opinions/review-3.json", {"stage": "review", "head": "a" * 40, "round": 4, "members": {"sol": {**sol, "verdict": "CHANGES_REQUESTED"}}})  # a later round on FR1's head
    put(sd, "opinions/review-2.json", {"stage": "review", "head": "c" * 40, "round": 3, "members": {"sol": {"status": "skipped", "verdict": ""}}})
    orchestrator.end(sd)
    info = json.loads(next((sd / "runs").glob("*/run.json")).read_text())
    assert info["final_reviews"] == [
        {"label": "FR1", "head": "a" * 40, "dirty": False, "verdict": "CHANGES_REQUESTED", "t": t + 1000, "sol": "APPROVED"},
        {"label": "FR2", "head": "b" * 40, "dirty": True, "verdict": "APPROVED", "t": t + 3000, "sol": None},
        {"label": "FR3", "head": "c" * 40, "dirty": False, "verdict": "APPROVED", "t": t + 4000, "sol": None}]


def test_end_then_hook_is_silent(repo):
    big(repo)
    sd = repo / ".superlite"
    put(sd, "stable.json", {})
    put(sd, "metrics.jsonl", LAUNCH)
    put(sd, "remote/W5/metrics.jsonl", {**W5, "t": int(time.time() * 1000) + 5000})
    orchestrator.end(sd)
    shutil.rmtree(sd / "remote", ignore_errors=True)
    r = frc_run(repo)
    assert r.returncode == 0 and r.stdout == ""


def test_failed_write_returns_zero_and_end_completes(repo):
    sd = repo / ".superlite"
    put(sd, "stable.json", {})
    put(sd, "metrics.jsonl", SUB)
    (sd / run_archive.FINAL_REVIEWS).mkdir()
    assert run_archive.keep_final_reviews(sd, "feat") == 0
    assert "run ended" in orchestrator.end(sd)


def test_end_keeps_verdict_when_metrics_goes_to_leftovers(repo):
    sd = repo / ".superlite"
    put(sd, "stable.json", {})
    put(sd, "orchestrator.json", {"mode": "ai", "time": datetime.now().isoformat(timespec="seconds")})
    put(sd, "metrics.jsonl", W5)
    t = time.time() - 60
    os.utime(sd / "metrics.jsonl", (t, t))
    orchestrator.end(sd)
    assert not (sd / "metrics.jsonl").exists() and list((sd / "runs").glob("*/leftovers/metrics.jsonl"))
    assert kept(sd) == [{**W5, "branch": "feat"}]


def test_branch_of_detached_is_empty(repo):
    sd = repo / ".superlite"
    sd.mkdir()
    assert run_archive.branch_of(sd) == "feat"
    frc_git(repo, "checkout", "--detach")
    assert run_archive.branch_of(sd) == ""


def test_end_archives_remote_mirrors_and_other_branch_stays_blocked(repo):
    sd = repo / ".superlite"
    put(sd, "stable.json", {})
    put(sd, "metrics.jsonl", LAUNCH)
    put(sd, "remote/W5/metrics.jsonl", {**W5, "t": int(time.time() * 1000) + 5000})
    orchestrator.end(sd)
    assert not (sd / "remote").exists() and list((sd / "runs").glob("*/remote/W5/metrics.jsonl"))
    frc_git(repo, "switch", "-c", "other")
    big(repo)
    put(sd, "stable.json", {})
    orchestrator.end(sd)
    assert [d for d in kept(sd) if d["branch"] == "other"] == []
    r = frc_run(repo)
    assert r.returncode == 0 and json.loads(r.stdout)["decision"] == "block"


def test_private_state_folder_uses_the_launch_checkout_branch(repo, tmp_path_factory, monkeypatch):
    sd = tmp_path_factory.mktemp("priv") / ".superlite"
    sd.mkdir()
    monkeypatch.setattr(core_state, "private", lambda p: True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    assert run_archive.branch_of(sd) == "feat"
    put(sd, "stable.json", {})
    two(sd)
    orchestrator.end(sd)
    lines = kept(sd)
    assert len(lines) == 2 and {d["branch"] for d in lines} == {"feat"}


# ---- plans folder (#1175) ----
def test_plan_in_docs_plans_keeps_archives_beside_it(tmp_path):
    sd = sd_checkout(tmp_path)
    sp = tmp_path / "docs" / "superpowers" / "plans"
    sp.mkdir(parents=True)
    d = tmp_path / "docs" / "plans"
    d.mkdir(parents=True)
    plan = d / "2026-11-30-x.md"
    plan.write_bytes(b"plan")
    assert run_archive.keep_in_plans(str(plan), str(sd)) == ["docs/plans/2026-11-30-x.progress.md"]
    assert (d / "2026-11-30-x.progress.md").read_bytes() == b"prog" and list(sp.iterdir()) == []


def test_plan_in_superpowers_plans_keeps_them_there(tmp_path):
    sd = sd_checkout(tmp_path)
    d = tmp_path / "docs" / "superpowers" / "plans"
    d.mkdir(parents=True)
    plan = d / "2026-11-30-x.md"
    plan.write_bytes(b"plan")
    assert run_archive.keep_in_plans(str(plan), str(sd)) == ["docs/superpowers/plans/2026-11-30-x.progress.md"]
    assert sorted(p.name for p in d.iterdir()) == ["2026-11-30-x.md", "2026-11-30-x.progress.md"]
    assert not (tmp_path / "docs" / "plans").exists()


def test_plan_elsewhere_uses_plans_dir(tmp_path):
    sd = sd_checkout(tmp_path)
    (sd / "x.md").write_bytes(b"plan")
    (tmp_path / "docs" / "superpowers" / "plans").mkdir(parents=True)
    assert run_archive.keep_in_plans(str(sd / "x.md"), str(sd), today="2026-11-30") == [
        "docs/superpowers/plans/2026-11-30-x.md", "docs/superpowers/plans/2026-11-30-x.progress.md"]


# ---- restore an archived run (#1626) ----
def _put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _archive(tmp_path):
    run_ = tmp_path / "runs" / "r1"
    for rel, text in (("run.json", "{}"), ("plan.md", "plan"), ("progress.md", "- a\n"), ("stable.json", "{}"),
                      ("briefs/T1.md", "brief"), ("scratch/drive.py", "print(1)\n"), ("leftovers/lint-log.jsonl", "{}\n")):
        _put(run_ / rel, text)
    sd = tmp_path / ".superlite"
    sd.mkdir()
    return run_, sd


def test_restore_moves_entries_back_and_removes_the_archive(tmp_path):
    run_, sd = _archive(tmp_path)
    assert run_archive.restore(run_, sd) == ["briefs", "lint-log.jsonl", "progress.md", "scratch", "stable.json"]
    assert not run_.exists()
    assert (sd / "briefs" / "T1.md").read_text(encoding="utf-8") == "brief"
    assert (sd / "scratch" / "drive.py").read_text(encoding="utf-8") == "print(1)\n"
    assert not (sd / "run.json").exists() and not (sd / "plan.md").exists()


@pytest.mark.parametrize("name", ["progress.md", "incidents.jsonl", "dispatch-log.jsonl", "test-summary-x.log"])
def test_restore_joins_logs_archived_first(tmp_path, name):
    run_, sd = _archive(tmp_path)
    _put(run_ / name, "- a")
    _put(sd / name, "- b\n")
    run_archive.restore(run_, sd)
    assert (sd / name).read_text(encoding="utf-8") == "- a\n- b\n" and not run_.exists()


def test_restore_keeps_newer_state_file_and_merges_folders(tmp_path):
    run_, sd = _archive(tmp_path)
    _put(run_ / "test-summary.json", "old")
    _put(sd / "test-summary.json", "new")
    _put(run_ / "briefs" / "F1.md", "f1")
    _put(sd / "scratch" / "new.py", "n")
    _put(sd / "briefs" / "lead.md", "lead")
    got = run_archive.restore(run_, sd)
    assert (sd / "test-summary.json").read_text(encoding="utf-8") == "new" and "test-summary.json" in got and not run_.exists()
    assert (sd / "scratch" / "new.py").is_file() and (sd / "scratch" / "drive.py").is_file()
    assert (sd / "briefs" / "lead.md").read_text(encoding="utf-8") == "lead"
    assert (sd / "briefs" / "F1.md").read_text(encoding="utf-8") == "f1"


def test_restore_never_follows_links(tmp_path):
    run_, sd = _archive(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (sd / "scratch").symlink_to(outside, target_is_directory=True)
    got = run_archive.restore(run_, sd)
    assert list(outside.iterdir()) == [] and (sd / "scratch").is_symlink()
    assert (run_ / "scratch" / "drive.py").is_file() and "scratch" not in got and (run_ / "run.json").is_file()


def test_restore_partial_marks_manifest_reopened(tmp_path):
    run_, sd = _archive(tmp_path)
    run_ = Path(shutil.move(str(run_), str(sd / "runs" / "r1")))
    (sd / "scratch").symlink_to(tmp_path, target_is_directory=True)
    assert run_ in run_archive.run_dirs(sd)
    run_archive.restore(run_, sd)
    m = run_archive.read_manifest(run_)
    assert "reopened" in m and m["files"] == ["plan.md", "scratch"]
    assert run_archive.run_dirs(sd) == []


def test_restore_keeps_archive_when_an_entry_stays(tmp_path, monkeypatch):
    run_, sd = _archive(tmp_path)
    real = shutil.move

    def move(src, dst, *a, **k):
        if str(src).endswith("stable.json"):
            raise OSError("busy")
        return real(src, dst, *a, **k)
    monkeypatch.setattr(shutil, "move", move)
    got = run_archive.restore(run_, sd)
    assert "stable.json" not in got and "progress.md" in got
    assert (run_ / "stable.json").is_file() and not (sd / "stable.json").exists()


def test_restore_missing_run(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    assert run_archive.restore(tmp_path / "missing", sd) == [] and list(sd.iterdir()) == []


def test_restore_failed_log_write_keeps_the_live_log(tmp_path, monkeypatch):
    run_, sd = _archive(tmp_path)
    _put(sd / "progress.md", "- live\n")
    real = Path.write_bytes

    def write_bytes(self, data):
        real(self, data[:2])
        raise OSError("disk full")
    monkeypatch.setattr(Path, "write_bytes", write_bytes)
    run_archive.restore(run_, sd)
    assert (sd / "progress.md").read_text(encoding="utf-8") == "- live\n"
    assert (run_ / "progress.md").read_text(encoding="utf-8") == "- a\n"
    assert sorted(p.name for p in sd.iterdir() if "progress" in p.name or p.name.endswith(".tmp")) == ["progress.md"]


# ---- ship lock, its FIFO queue (#588) and grace (#1115) ----
B1 = {"batch": "B1", "lead": "W2", "agent": "a2", "repo": "o/r"}
B2 = {"batch": "B2", "lead": "W3", "agent": "a3", "repo": "o/r"}
B3 = {"batch": "B3", "lead": "W4", "agent": "a4", "repo": "o/r"}
LIVE = {"a2", "a3", "a4"}
H2 = 2 * 3600 * 1000


def lockq(p):
    return json.loads((p.parent / (p.name + ".queue")).read_text())


def queued3(tmp_path, live=LIVE):
    p = ship_lock.lock_path("o/r", tmp_path)
    assert ship_lock.acquire(p, B1, live, 1000)["acquired"]
    ship_lock.acquire(p, B2, live, 2000)
    ship_lock.acquire(p, B3, live, 3000)
    return p


def test_lock_path(tmp_path, monkeypatch):
    assert ship_lock.lock_path("maxboettinger/superlite", tmp_path) == tmp_path / "locks" / "ship-maxboettinger-superlite.lock"
    assert ship_lock.lock_path("../Evil Repo", tmp_path).name == "ship-evil-repo.lock"
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "h"))
    assert ship_lock.lock_path("o/r") == tmp_path / "h" / "locks" / "ship-o-r.lock"
    with pytest.raises(ValueError):
        ship_lock.lock_path("../", tmp_path)
    assert (ship_lock.LIVE_GRACE_MS, ship_lock.QUEUE_STALE_MS) == (120000, 600000)


def test_acquire_reentry_release(tmp_path):
    p = ship_lock.lock_path("o/r", tmp_path)
    assert ship_lock.acquire(p, B1, {"a2"}, 1000) == {"acquired": True, "holder": None, "took_over": False, "place": 0, "queued": 0, "first": None}
    assert ship_lock.holder(p) == {**B1, "time": 1000} and oct(p.stat().st_mode & 0o777) == "0o600"
    assert ship_lock.acquire(p, B1, {"a2"}, 5000)["acquired"] and ship_lock.holder(p)["time"] == 1000
    assert ship_lock.acquire(p, B2, {"a2", "a3"}, 6000) == {
        "acquired": False, "holder": {**B1, "time": 1000}, "took_over": False, "place": 1, "queued": 1,
        "first": {"batch": "B2", "lead": "W3", "agent": "a3", "time": 6000, "seen": 6000}}
    assert not ship_lock.release(p, "B2") and ship_lock.release(p, "B1") and ship_lock.holder(p) is None and not p.exists()


def test_stale_holders(tmp_path):
    p = ship_lock.lock_path("o/r", tmp_path)
    ship_lock.acquire(p, B1, None, 1000)
    assert ship_lock.acquire(p, B2, {"a3"}, 2000) == {"acquired": True, "holder": {**B1, "time": 1000}, "took_over": True,
                                                      "place": 0, "queued": 0, "first": None}
    assert not ship_lock.acquire(p, B1, None, 2000 + H2)["acquired"] and ship_lock.acquire(p, B1, None, 2001 + H2)["took_over"]


def test_unreadable_or_symlinked_lock_is_held_and_never_followed(tmp_path):
    p = ship_lock.lock_path("o/r", tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text("{broken")
    os.utime(p, (1, 1))
    r = ship_lock.acquire(p, B1, set(), 1000)
    assert not r["acquired"] and r["holder"]["batch"] == "?" and not ship_lock.release(p, "?")
    assert ship_lock.acquire(p, B1, set(), 1001 + H2)["took_over"]
    p.unlink()
    victim = tmp_path / "victim"
    victim.write_text("keep")
    p.symlink_to(victim)
    assert not ship_lock.acquire(p, B1, {"a2"}, int(time.time() * 1000))["acquired"]
    assert not ship_lock.release(p, "B1") and victim.read_text() == "keep"


def test_parallel_acquire_has_one_winner(tmp_path):
    p = ship_lock.lock_path("o/r", tmp_path)
    owners = [{**B1, "batch": f"B{i}", "agent": f"a{i}"} for i in range(1, 9)]
    live = {o["agent"] for o in owners}
    with ThreadPoolExecutor(8) as ex:
        won = list(ex.map(lambda o: ship_lock.acquire(p, o, live, 1000)["acquired"], owners))
    assert won.count(True) == 1


def test_queue_served_in_request_order(tmp_path):
    p = ship_lock.lock_path("o/r", tmp_path)
    assert ship_lock.acquire(p, B1, LIVE, 1000)["acquired"]
    r2, r3 = ship_lock.acquire(p, B2, LIVE, 2000), ship_lock.acquire(p, B3, LIVE, 3000)
    assert (r2["place"], r3["place"], r3["queued"]) == (1, 2, 2)
    assert r2["first"] == {"batch": "B2", "lead": "W3", "agent": "a3", "time": 2000, "seen": 2000}
    assert ship_lock.release(p, "B1")
    r = ship_lock.acquire(p, B3, LIVE, 4000)
    assert not r["acquired"] and r["place"] == 2 and r["holder"] is None
    r = ship_lock.acquire(p, B2, LIVE, 5000)
    assert r["acquired"] and r["place"] == 0 and r["queued"] == 1
    assert ship_lock.release(p, "B2") and ship_lock.acquire(p, B3, LIVE, 6000)["acquired"] and lockq(p) == []


def test_waiter_liveness(tmp_path):
    p = queued3(tmp_path / "dead")
    ship_lock.release(p, "B1")
    assert ship_lock.acquire(p, B3, {"a4"}, 2001 + ship_lock.LIVE_GRACE_MS)["acquired"]
    p = queued3(tmp_path / "grace")
    ship_lock.release(p, "B1")
    assert not ship_lock.acquire(p, B3, {"a4"}, 2000 + ship_lock.LIVE_GRACE_MS)["acquired"]
    assert ship_lock.acquire(p, B3, {"a4"}, 2001 + ship_lock.LIVE_GRACE_MS)["acquired"]
    p = ship_lock.lock_path("o/r", tmp_path / "unseen")
    ship_lock.acquire(p, B1, None, 1000)
    ship_lock.acquire(p, {**B2, "agent": None}, None, 1000)
    ship_lock.release(p, "B1")
    assert ship_lock.acquire(p, B3, None, 1000 + 600001)["acquired"]
    p = ship_lock.lock_path("o/r", tmp_path / "noherdr")
    ship_lock.acquire(p, B1, LIVE, 1000)
    ship_lock.acquire(p, B2, LIVE, 2000)
    ship_lock.release(p, "B1")
    assert not ship_lock.acquire(p, B3, None, 2000 + ship_lock.LIVE_GRACE_MS + 1)["acquired"]


def test_broken_queue_file_reads_empty_and_release_drops_the_waiter(tmp_path):
    p = ship_lock.lock_path("o/r", tmp_path)
    p.parent.mkdir(parents=True)
    (p.parent / (p.name + ".queue")).write_text("{x")
    assert ship_lock.acquire(p, B1, LIVE, 1000)["acquired"]
    r = ship_lock.acquire(p, B2, LIVE, 2000)
    assert r["place"] == 1 and len(lockq(p)) == 1
    assert not ship_lock.release(p, "B2") and lockq(p) == []


def test_polling_head_survives_a_missed_agent_read(tmp_path):
    p = queued3(tmp_path)
    r = ship_lock.acquire(p, B3, {"a2", "a4"}, 4000)
    assert (r["place"], r["queued"], r["first"]["batch"]) == (2, 2, "B2")
    assert ship_lock.release(p, "B1")
    r = ship_lock.acquire(p, B3, {"a4"}, 5000)
    assert not r["acquired"] and r["place"] == 2 and r["first"]["batch"] == "B2"
    assert ship_lock.acquire(p, B2, LIVE, 6000)["acquired"]


def test_poll_refreshes_seen_and_outlives_queue_stale(tmp_path):
    p = queued3(tmp_path)
    ship_lock.acquire(p, B2, LIVE, 500000)
    e = next(x for x in lockq(p) if x["batch"] == "B2")
    assert (e["seen"], e["time"]) == (500000, 2000)
    ship_lock.acquire(p, B3, LIVE, 500000)
    r = ship_lock.acquire(p, B3, LIVE, 700000)
    assert r["place"] == 2 and r["first"]["batch"] == "B2" and r["first"]["time"] == 2000
    assert ship_lock.release(p, "B1")
    assert not ship_lock.acquire(p, B3, LIVE, 701000)["acquired"]
    assert ship_lock.acquire(p, B2, LIVE, 702000)["acquired"]


def test_waiters_lists_the_queue_and_writes_nothing(tmp_path):
    def owner(bid, lead):
        return {"batch": bid, "lead": lead, "agent": None, "repo": "o/r"}
    p = tmp_path / "locks" / "ship-o-r.lock"
    assert ship_lock.waiters(p, 1000) == [] and not p.parent.exists()
    ship_lock.acquire(p, owner("B1", "W1"), None, 1000)
    assert ship_lock.waiters(p, 1500) == []
    ship_lock.acquire(p, owner("B2", "main"), None, 2000)
    assert [(w["batch"], w["lead"]) for w in ship_lock.waiters(p, 3000)] == [("B2", "main")]
    q = Path(str(p) + ".queue")
    before = q.read_text()
    assert ship_lock.waiters(p, 2000 + ship_lock.QUEUE_STALE_MS + 1) == [] and q.read_text() == before
    ship_lock.release(p, "B2")
    assert ship_lock.waiters(p, 3000) == []


# ---- ship notes --add (#1282) ----
def merged(sh, capsys, notes="Ruling: x\nFollow-up: y\n"):
    locked(sh, capsys)
    (sh.wt / ".superlite").mkdir(exist_ok=True)
    if notes is not None:
        (sh.wt / ".superlite" / "notes.md").write_text(notes)
    sh.replies = {"maxapp ship": (0, "merged #201 as abc\n")}
    assert ship(capsys, "B1", "merge")[0] == 0


def test_notes_add_appends_to_the_notes_and_the_record(sh, capsys):
    merged(sh, capsys)
    rc, out = ship(capsys, "B1", "notes", "--add", "Release: v1.2.0 tagged, store build 45 uploaded",
                   "--add", "Left undone: main runs this: maxapp release --store")
    assert rc == 0 and out == ("B1 note added: Release: v1.2.0 tagged, store build 45 uploaded\n"
                               "B1 note added: Left undone: main runs this: maxapp release --store\n")
    assert (sh.sd / "backlog" / "B1.notes.md").read_text() == (
        "Ruling: x\nFollow-up: y\nRelease: v1.2.0 tagged, store build 45 uploaded\nLeft undone: main runs this: maxapp release --store\n")
    rec = b1(sh)
    assert rec["followups"] == ["y"] and rec["undone"] == ["main runs this: maxapp release --store"]
    assert rec["late"] == ["Release: v1.2.0 tagged, store build 45 uploaded"]


def test_notes_add_rewrites_the_summary(sh, capsys, monkeypatch):
    merged(sh, capsys)
    seen = []
    monkeypatch.setitem(sys.modules, "superlite.backlog.brief", types.SimpleNamespace(
        summary=lambda b, notes: seen.append(notes) or f"S {b['pr']}\n", scope_rulings=lambda n: []))
    assert ship(capsys, "B1", "notes", "--add", "Ruling: [scope] gate run by hand")[0] == 0
    assert seen == ["Ruling: x\nFollow-up: y\nRuling: [scope] gate run by hand\n"]
    assert (sh.sd / "backlog" / "B1.md").read_text() == "S 201\n"
    assert b1(sh)["scope"] == ["gate run by hand"] and b1(sh)["late"] == ["Ruling: [scope] gate run by hand"]


@pytest.mark.parametrize("notes, add, want", [
    (None, "Follow-up: tag v2 by hand", "Follow-up: tag v2 by hand\n"),
    ("Ruling: x", "Release:\n  gate green", "Ruling: x\nRelease: gate green\n"),
])
def test_notes_add_file_edges(sh, capsys, notes, add, want):
    merged(sh, capsys, notes=notes)
    assert ship(capsys, "B1", "notes", "--add", add)[0] == 0
    assert (sh.sd / "backlog" / "B1.notes.md").read_text() == want
    if notes is None:
        assert b1(sh)["followups"] == ["tag v2 by hand"] and b1(sh).get("late", []) == []


def test_notes_add_refusals(sh, capsys, monkeypatch):
    assert ship(capsys, "B1", "notes", "--add", "x") == (2, "refused: B1 is not merged yet: write the line into .superlite/notes.md; merge reads it\n")
    merged(sh, capsys)
    assert ship(capsys, "B1", "notes", "--add", "Kind: design") == (2, "refused: a Kind: design line acts only before the merge; nothing written\n")
    assert ship(capsys, "B1", "notes", "--add", " \x07 ") == (2, "refused: --add needs text\n")
    assert ship(capsys, "B1", "lock", "--add", "x") == (2, "refused: --add goes only with notes\n")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W2")
    assert ship(capsys, "B1", "notes", "--add", "x") == (2, "refused: sl backlog ship B1 notes --add runs only in its lead W1\n")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    bs.update(bs.path(sh.root), lambda d: bs.batch(d, "B1").update({"state": "shipped"}))
    assert ship(capsys, "B1", "notes", "--add", "x") == (2, "refused: B1 is shipped and its wait line is out; nothing written\n")
    assert (sh.sd / "backlog" / "B1.notes.md").read_text() == "Ruling: x\nFollow-up: y\n"


def test_plain_notes_still_prints_for_anyone(sh, capsys, monkeypatch):
    merged(sh, capsys)
    assert ship(capsys, "B1", "notes", "--add", "Release: done")[0] == 0
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE")
    assert ship(capsys, "B1", "notes") == (0, "Ruling: x\nFollow-up: y\nRelease: done\n")


def test_shipped_line_shows_late_notes(bk, capsys, monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    running(bk, merged=True, pr=201, version="1.5.8", followups=["file docs"], late=["Release: v1.5.8 tagged", "Ruling: gate green"])
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    s = bk.sd / "backlog" / "B1.md"
    assert brun(capsys, "wait", "--timeout", "0") == (0, f"B1 shipped PR #201 1.5.8 summary={s} followups=1 late=2\n"
                                                        "B1 follow-up: file docs\nB1 late note: Release: v1.5.8 tagged\n"
                                                        "B1 late note: Ruling: gate green\n")


@pytest.mark.parametrize("exc", [FileNotFoundError(2, "gone"), RuntimeError("not in a git repository")])
def test_ship_root_falls_back_to_the_parent_run(tmp_path, monkeypatch, exc):
    def raises(start):
        raise exc
    main_sd = tmp_path / "main" / ".superlite"
    main_sd.mkdir(parents=True)
    monkeypatch.setattr(bs, "main_root", raises)
    monkeypatch.setenv("SUPERLITE_FLEET_PARENT_DIR", str(main_sd))
    with pytest.raises(type(exc)):
        bsh._root()
    (main_sd / "backlog.json").write_text("{}")
    assert bsh._root() == (tmp_path / "main").resolve()
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR")
    with pytest.raises(type(exc)):
        bsh._root()


def test_docs_name_notes_add():
    assert "| `backlog_ship` notes --add (#1282) |" in (SCRIPTS.parents[2] / "docs" / "tools.md").read_text(encoding="utf-8")
    main_md = (SCRIPTS.parent / "backlog-main.md").read_text(encoding="utf-8")
    assert "`B late note: <text>`" in main_md and "` late=N`" in main_md


# ---- ship records (#1369) ----
@pytest.mark.parametrize("notes, want", [
    ("Follow-up: fix a.py\nRuling: x; follow-up (outside B27's files): fix b.py\n", ["fix a.py"]),
    ("- Follow-up: one\n* follow-ups: two\nB12 follow-up: three\n**Follow-up:** four\n", ["one", "two", "three", "four"]),
    ("Follow-up: a\n\nloose prose\n", ["a"]),
    ("Follow-up: a\n# Heading\nmore\n", ["a"]),
    ("Follow-up: a\nRuling: b\nmore\n", ["a"]),
    ("Follow-up: a\nruling out b\nunverified in prod\n", ["a ruling out b unverified in prod"]),
    ("- Follow-up: a\n  - sub b\n- other\n* more\n", ["a - sub b"]),
    ("Follow-up: a\nRuling (lead's): b\n", ["a"]),
])
def test_note_items_followups(notes, want):
    assert bsh.note_items(notes)["followups"] == want


def test_note_items_continuation_stays_with_its_item():
    got = bsh.note_items("Follow-up: first item.\nFollow-up: second item names backlog.py\n"
                         "which main files as one issue; follow-up for B3: keep it.\nLeft undone: main runs this: x\n")
    assert got["followups"] == ["first item.", "second item names backlog.py which main files as one issue; follow-up for B3: keep it."]
    assert got["undone"] == ["main runs this: x"]


def test_jira_report_cases():
    assert bsh.jira_report([], ["PIX-3"], ()) == ["jira PIX-3: no step failed, but it is not Done"]
    assert bsh.jira_report(["jira PIX-2: transition failed: boom"], ["PIX-2", 7], ()) == ["jira PIX-2: transition failed: boom"]
    assert bsh.jira_report([], ["PIX-4"], ("PIX-4",)) == []
    assert "jira_failed" in backlog_undo.CLEARED and "filed" in backlog_undo.CLEARED


def _jira_fail(sh, monkeypatch, transition_rc):
    def run_(cmd, cwd, timeout=None):
        sh.calls.append(cmd)
        if cmd[:1] == ["maxapp"]:
            return 0, "merged #201\n"
        if cmd[:3] == ["gh", "pr", "view"]:
            return 0, "MERGED\n"
        if cmd[:4] == VIEW:
            return view("new")
        if cmd[:4] == ["acli", "jira", "workitem", "transition"]:
            return transition_rc, "boom\n" if transition_rc else ""
        return 0, ""
    monkeypatch.setattr(bsh, "_run", run_)


@pytest.mark.parametrize("rc, want", [(1, "jira PIX-2: transition failed: boom"), (0, "jira PIX-2: no step failed, but it is not Done")])
def test_merge_stores_jira_failed(sh, capsys, quiet, monkeypatch, rc, want):
    locked(sh, capsys)
    issues(sh, "PIX-2")
    _jira_fail(sh, monkeypatch, rc)
    code, out = ship(capsys, "B1", "merge")
    assert code == 0 and b1(sh)["jira_failed"] == [want]
    if rc:
        assert out.endswith("OPEN PIX-2\njira PIX-2: transition failed: boom\n") and b1(sh)["open_issues"] == ["PIX-2"]


@pytest.mark.parametrize("argv", [("done", "--pr", "201"), ("merge", "--from-main")])
def test_done_and_from_main_print_jira_line_once(sh, capsys, quiet, monkeypatch, argv):
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE", raising=False)
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=lambda sd, ids: None))
    monkeypatch.setattr(backlog_shipped, "_run", lambda cmd, cwd, timeout=None: (0, ""))
    issues(sh, "PIX-2", state="parked")
    if argv[0] == "done":
        ship_lock.acquire(sh.lock, {"batch": "B1", "lead": "W1", "agent": AG, "repo": "o/r"}, None, 9_000)
    _jira_fail(sh, monkeypatch, 1)
    rc, out = ship(capsys, "B1", *argv)
    assert out.count("jira PIX-2: transition failed: boom") == 1, out
    if argv[0] == "done":
        assert rc == 0 and b1(sh)["jira_failed"] == ["jira PIX-2: transition failed: boom"]


# ---- the configured ship tool (#1648) ----
@pytest.fixture
def tool_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    monkeypatch.delenv("SUPERLITE_SHIP_TOOL", raising=False)
    monkeypatch.setattr(ship_tool, "_WARNED", set())
    return tmp_path


def test_ship_tool_name(tool_home, monkeypatch, capsys):
    assert ship_tool.name() is None
    (tool_home / "machine.json").write_text('{"ship_tool": "acme"}', encoding="utf-8")
    assert ship_tool.name() == "acme"
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "maxapp")
    assert ship_tool.name() == "maxapp"
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    assert ship_tool.name() is None
    monkeypatch.delenv("SUPERLITE_SHIP_TOOL")
    (tool_home / "machine.json").write_text('{"ship_tool": "a b"}', encoding="utf-8")
    for _ in range(3):
        assert ship_tool.name() is None
    err = capsys.readouterr().err
    assert err == "superlite: ignoring ship_tool a b: not a command name\n"
    assert ship_tool.missing("ship") == (
        f'no ship tool configured for ship: set "ship_tool" in {tool_home}/machine.json or SUPERLITE_SHIP_TOOL (docs/config.md)')
    assert ship_tool.valid("maxapp") and not any(ship_tool.valid(v) for v in ("../x", "a b", ""))


def test_unset_ship_refuses_and_runs_nothing(sh, capsys, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    for argv in (("B1", "merge", "--from-main"), ("B1", "merge"), ("B1", "lock"), ("B1", "bump")):
        rc, out = ship(capsys, *argv)
        assert rc == 3 and "no ship tool configured for ship" in out
    assert sh.calls == [] and not sh.lock.exists()


def test_unset_ship_refuses_after_lock(sh, capsys, monkeypatch):
    locked(sh, capsys)
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    rc, out = ship(capsys, "B1", "merge")
    assert rc == 3 and "no ship tool configured for ship" in out
    assert not any(len(c) > 1 and c[1] == "ship" for c in sh.calls)


def test_ship_uses_configured_tool(sh, capsys, monkeypatch):
    locked(sh, capsys)
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    sh.replies = {"acme ship": (0, "merged #201 as abc\n")}
    assert ship(capsys, "B1", "merge")[0] == 0
    assert any(c[:3] == ["acme", "ship", "-C"] for c in sh.calls)


def test_lead_rule_slot_and_wait_follow_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    assert "Bash(acme ship *)" in fleet_lead.lead_argv("/p/sl", "opus")
    seen = []
    monkeypatch.setattr(backlog_cli.shutil, "which", lambda n: seen.append(n) or None)
    backlog_cli.machine_line(tmp_path)
    assert seen == ["acme-slot"]
    assert batch_waits.ship_rx().search("acme ship -C x") and batch_waits.ship_rx().search("sl backlog ship B1 merge")
    assert not batch_waits.ship_rx().search("maxapp ship -C x")
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    argv = fleet_lead.lead_argv("/p/sl", "opus")
    assert not any(a.startswith("Bash(") and " ship *)" in a and "backlog" not in a for a in argv)
    assert "Bash(/p/sl backlog ship *)" in argv
    monkeypatch.setattr(backlog_cli.shutil, "which", lambda n: "/bin/" + n)
    assert "build slots" not in backlog_cli.machine_line(tmp_path)


def test_lead_kind_builds_ship_rx_once_per_call(monkeypatch):
    calls = []
    real = batch_waits.ship_rx
    monkeypatch.setattr(batch_waits, "ship_rx", lambda: calls.append(1) or real())
    batch_waits.lead_kind([{"type": "tool_use", "name": "Bash", "input": {"command": f"echo {i}"}} for i in range(3)])
    assert len(calls) == 1


# ---- per-task test trees ----
TREE_PLAN = """# P

## Section A

### T1 first
**Owns:** src/a.py
**Produces:** x

### T2 second
**Owns:** src/b.py
**Produces:** y
"""


def cgit(root, *args):
    env = {k: v for k, v in os.environ.items() if k not in GIT_VARS}
    return subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                          capture_output=True, text=True, env=env).stdout


def init_repo(root, files, exclude=True):
    root.mkdir(parents=True, exist_ok=True)
    cgit(root, "init", "-q")
    cgit(root, "config", "user.email", "t@t")
    cgit(root, "config", "user.name", "t")
    if exclude:
        (root / ".git" / "info").mkdir(exist_ok=True)
        (root / ".git" / "info" / "exclude").write_text(".superlite/\n")
    for rel, text in files.items():
        write(root, rel, text)
    cgit(root, "add", ".")
    cgit(root, "commit", "-qm", "base", "--allow-empty")
    return root


@pytest.fixture
def trepo(tmp_path):
    return init_repo(tmp_path, {"src/a.py": "A = 1\n", "src/b.py": "B = 1\n", "src/old.py": "OLD = 1\n", "plan.md": TREE_PLAN})


def test_tree_base_follows_new_checkpoint(trepo):
    assert trees.base_commit(trepo) == cgit(trepo, "rev-parse", "HEAD").strip()
    write(trepo, ".superlite/checkpoints.json", json.dumps({"entries": [{"sha": "a1"}, {"sha": "b2"}]}))
    assert trees.base_commit(trepo) == "b2"


def test_tree_sibling_half_edit_invisible_own_edit_visible(trepo):
    (trepo / "src" / "a.py").write_text("A = (\n")
    (trepo / "src" / "b.py").write_text("B = 2\n")
    (trepo / "src" / "new.py").write_text("N = 1\n")
    (trepo / "src" / "old.py").unlink()
    tree = trees.prepare(trepo, "T2", ["src/b.py", "src/new.py", "src/old.py"])
    assert tree == trepo / ".superlite" / "trees" / "T2"
    r = subprocess.run([sys.executable, "-c", "import src.a, src.b"], cwd=tree, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (tree / "src" / "a.py").read_text() == "A = 1\n" and (tree / "src" / "b.py").read_text() == "B = 2\n"
    assert (tree / "src" / "new.py").read_text() == "N = 1\n" and not (tree / "src" / "old.py").exists()
    cgit(trepo, "checkout", "--", "src/b.py")
    (trepo / "src" / "new.py").unlink()
    trees.prepare(trepo, "T2", ["src/b.py", "src/new.py"])
    assert (tree / "src" / "b.py").read_text() == "B = 1\n" and not (tree / "src" / "new.py").exists()


def test_tree_reused_keeps_untracked_build_output_and_vanished_is_recreated(trepo):
    tree = trees.prepare(trepo, "T2", ["src/b.py"])
    write(tree, "build/o.bin", "x")
    assert trees.prepare(trepo, "T2", ["src/b.py"]) == tree and (tree / "build" / "o.bin").read_text() == "x"
    shutil.rmtree(tree)
    assert (trees.prepare(trepo, "T2", ["src/b.py"]) / "src" / "a.py").read_text() == "A = 1\n"


def test_tree_clean_removes_worktrees(trepo):
    trees.prepare(trepo, "T1", ["src/a.py"])
    trees.prepare(trepo, "T2", ["src/b.py"])
    assert trees.clean(trepo) == 2
    assert ".superlite/trees" not in cgit(trepo, "worktree", "list") and not (trepo / ".superlite" / "trees" / "T1").exists()


def run_task(repo_, monkeypatch, isolate, *extra):
    def resolve(root=".", paths=()):
        return {"language": "swift", "python": False, "isolate": isolate, "junit": "", "env": {}, "setup": "", "source": "test",
                "command": "python3 -c \"import src.a, src.b; open('ran-here.txt','w').write('x'); print('ok')\""}
    monkeypatch.chdir(repo_)
    monkeypatch.setattr(testcmd, "resolve", resolve)
    return run_tests.main(["--fast", "src/b.py", *extra, "--summary", ".superlite/test-summary.json",
                           "--log", ".superlite/incidents.jsonl", "--ledger", ".superlite/progress.md"])


@pytest.mark.parametrize("isolate, task_args, in_tree", [
    (True, ("--task", "T2", "--plan", "plan.md"), True), (False, ("--task", "T2", "--plan", "plan.md"), False), (True, (), False)])
def test_task_runs_in_tree_or_in_place(trepo, monkeypatch, isolate, task_args, in_tree):
    (trepo / "src" / "a.py").write_text("A = (\n" if in_tree else "A = 1\n")
    run_task(trepo, monkeypatch, isolate, *task_args)
    assert (trepo / ".superlite" / "trees" / "T2" / "ran-here.txt").exists() is in_tree
    assert (trepo / "ran-here.txt").exists() is not in_tree
    assert (trepo / ".superlite" / "trees").exists() is in_tree
    if in_tree:
        assert (trepo / ".superlite" / "test-summary.json").exists()


def test_wait_line_has_absolute_sl_path():
    line = run_tests.wait_line("/x/s.json")
    assert "$SL" not in line and line.startswith("wait: ") and not line.startswith("wait: bash ")
    assert str(SCRIPTS.resolve() / "sl") in line.replace('"', "") and line.endswith("run_tests --wait /x/s.json")


def test_concurrent_prepare_same_task(trepo):
    out = []

    def go():
        try:
            trees.prepare(trepo, "T1", ["src/a.py"])
            out.append("ok")
        except Exception as e:  # noqa: BLE001
            out.append(str(e))
    ts = [threading.Thread(target=go) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert out == ["ok"] * 3 and not (trepo / ".superlite" / "trees" / "T1.lock").exists()


def test_files_outside_owns_not_overlaid_and_spaces_ok(tmp_path):
    root = init_repo(tmp_path / "my repo", {"a b.py": "1\n"}, exclude=False)
    (root / "a b.py").write_text("2\n")
    (root / "other.py").write_text("x\n")
    tree = trees.prepare(root, "T1", ["a b.py"])
    assert (tree / "a b.py").read_text() == "2\n" and not (tree / "other.py").exists()


def test_clean_idle_drops_idle_trees_and_keeps_busy(tmp_path):
    r = init_repo(tmp_path / "repo", {}, exclude=False)
    assert trees.clean_idle(tmp_path / "none") == []
    for k in ("T1", "T3", "worker-W2", "T4"):
        trees.prepare(r, k, [])
    (r / trees.TREES / f"T3.busy.{os.getpid()}").write_text("")
    (r / trees.TREES / "T4.busy.999999999").write_text("")
    assert trees.clean_idle(r) == ["T1", "T4", "worker-W2"]
    assert trees.tree_path(r, "T3").is_dir() and not trees.tree_path(r, "T1").exists()


def _build(d, size=3):
    (d / "Build").mkdir(parents=True)
    (d / "Build" / "x.o").write_bytes(b"x" * size)
    (d / "Logs").mkdir()


def test_scratch_sweep(tmp_path):
    H = tmp_path / "H"
    sp = H / "-w-b1" / "s1" / "scratchpad"
    _build(sp / "dd")
    (sp / "notes.md").write_text("n")
    assert trees.sweep_scratch_builds("/w/b1", home=H) == (1, 3)
    assert not (sp / "dd").exists() and (sp / "notes.md").exists()
    assert trees.sweep_scratch_builds("/w/b1", home=H) == (0, 0)
    _build(H / "-w-b2" / "s1" / "scratchpad" / "dd")
    assert trees.sweep_scratch_builds("/w/b1", home=H) == (0, 0) and (H / "-w-b2" / "s1" / "scratchpad" / "dd").exists()
    target = tmp_path / "elsewhere"
    _build(target)
    (sp / "dd").symlink_to(target)
    assert trees.sweep_scratch_builds("/w/b1", home=H) == (0, 0) and (target / "Build" / "x.o").exists()
    mc = H / "-w-b3" / "s1" / "scratchpad" / "mc" / "ModuleCache.noindex"
    mc.mkdir(parents=True)
    (mc / "a.pcm").write_bytes(b"abcd")
    assert trees.sweep_scratch_builds("/w/b3", home=H) == (1, 4) and not mc.parent.exists()


def test_scratch_home_default_and_resolved_slug(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SCRATCH_HOME", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_TMPDIR", raising=False)
    assert trees.scratch_home() == Path(f"/tmp/claude-{os.getuid()}")
    monkeypatch.setenv("CLAUDE_CODE_TMPDIR", "/x")
    assert trees.scratch_home() == Path(f"/x/claude-{os.getuid()}")
    real = tmp_path / "real" / "wt"
    real.mkdir(parents=True)
    (tmp_path / "link").symlink_to(tmp_path / "real")
    H = tmp_path / "H"
    _build(H / trees._slug(real.resolve()) / "s1" / "scratchpad" / "dd")
    assert trees.sweep_scratch_builds(tmp_path / "link" / "wt", home=H) == (1, 3)


# ---- trees cleanup (#574) ----
@pytest.fixture
def crepo(tmp_path):
    return init_repo(tmp_path / "r", {".gitignore": ".superlite/\n", "a.txt": "a\n"}, exclude=False)


def test_derived_data_path_and_stopped_workers(tmp_path):
    assert trees.derived_data_path("/r/.superlite/trees/T1") == Path("/r/.superlite/trees/T1/.build/DerivedData")
    write(tmp_path, ".superlite/fleet.json", json.dumps({"workers": {"W1": {"state": "stopped"}, "W2": {"state": "busy"}}}))
    assert trees.stopped_workers(tmp_path / ".superlite") == {"W1"} and trees.stopped_workers(tmp_path / "none") == set()


def test_reap_drops_committed_task_and_stopped_worker_trees(crepo):
    for k in ("T1", "T2", "worker-W1", "worker-W2"):
        trees.prepare(crepo, k, [])
    (trees.tree_path(crepo, "T1") / ".build" / "DerivedData").mkdir(parents=True)
    assert trees.reap(crepo, {"T1"}, {"W2"}) == ["T1", "worker-W2"]
    assert not trees.tree_path(crepo, "T1").exists() and not trees.tree_path(crepo, "worker-W2").exists()
    assert trees.tree_path(crepo, "T2").is_dir() and trees.tree_path(crepo, "worker-W1").is_dir()
    assert not (crepo / ".superlite" / "trees" / "T1.overlay.json").exists()


def test_reap_keeps_a_busy_tree_and_the_keep_set(crepo):
    trees.prepare(crepo, "T1", [])
    trees.prepare(crepo, "T2", [])
    with trees.busy(crepo, "T1"):
        assert trees.is_busy(crepo, "T1")
        assert trees.reap(crepo, {"T1", "T2"}, set(), keep={"T2"}) == []
    assert not trees.is_busy(crepo, "T1") and trees.reap(crepo, {"T1"}, set()) == ["T1"]
    trees.prepare(crepo, "T3", [])
    marker = crepo / ".superlite" / "trees" / "T3.busy.999999"
    marker.write_text("", encoding="utf-8")
    assert not trees.is_busy(crepo, "T3") and not marker.exists()


def test_drop_refuses_a_bad_key(crepo):
    (crepo / "x").mkdir()
    assert trees.drop(crepo, "../x") is False and trees.drop(crepo, "a/b") is False and (crepo / "x").is_dir()
    assert trees.drop(crepo, "T9") is False


def test_sweep_removes_only_orphaned_tree_derived_data(tmp_path, dd_home):
    live = tmp_path / "p" / ".superlite" / "trees" / "T2"
    live.mkdir(parents=True)
    orphan = make_dd(dd_home, "App-aaa", tmp_path / "p" / ".superlite" / "trees" / "T1", size=1000)
    alive = make_dd(dd_home, "App-bbb", live)
    user = make_dd(dd_home, "App-ccc", tmp_path / "gone" / "App.xcodeproj")
    (dd_home / "ModuleCache.noindex" / "X").mkdir(parents=True)
    n, freed = trees.sweep_derived_data()
    assert (n, orphan.exists(), alive.exists(), user.exists()) == (1, False, True, True)
    assert freed >= 1000 and (dd_home / "ModuleCache.noindex" / "X").is_dir()
    assert trees.sweep_derived_data(tmp_path / "none") == (0, 0)


def test_prune_module_cache_removes_entries_older_than_hours(tmp_path, dd_home):
    old, new = entry(dd_home, "OLD1", 30), entry(dd_home, "NEW1", 0)
    assert trees.prune_module_cache(24) == (1, 10)
    assert not old.exists() and new.exists()
    assert trees.prune_module_cache(24, home=tmp_path / "none") == (0, 0)


@pytest.mark.parametrize("free,level", [(12.3, "refuse"), (41.0, "warn"), (80.0, "ok")])
def test_disk_gate_levels(tmp_path, monkeypatch, free, level):
    monkeypatch.delenv("SUPERLITE_DISK_FLOOR_GB", raising=False)
    monkeypatch.delenv("SUPERLITE_DISK_WARN_GB", raising=False)
    (tmp_path / ".superlite" / "trees" / "T1").mkdir(parents=True)
    monkeypatch.setattr(trees.shutil, "disk_usage", lambda p: U(1000 * GiB, 0, int(free * GiB)))
    shown = tmp_path.resolve()
    assert trees.disk_gate(tmp_path) == (level, {
        "refuse": f"disk: 12.3 GB free on {shown}, below the 20 GB floor; run sl trees clean (trees, orphaned Xcode DerivedData) and free space, then rerun",
        "warn": f"disk: WARNING: 41.0 GB free on {shown}, below 50 GB; run sl trees clean soon", "ok": ""}[level])


def test_disk_gate_env_zero_never_refuses_and_free_gb(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "0")
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "0")
    monkeypatch.setattr(trees.shutil, "disk_usage", lambda p: U(3 * GiB, 0, 3 * GiB))
    assert trees.disk_gate(tmp_path) == ("ok", "") and trees.free_gb(tmp_path) == 3.0


def test_cli_clean_sweeps_orphans_and_prunes_on_request(crepo, monkeypatch, capsys):
    home = crepo.parent / "dd"
    monkeypatch.setenv("SUPERLITE_DERIVED_DATA_HOME", str(home))
    trees.prepare(crepo, "T1", [])
    make_dd(home, "App-aaa", crepo / ".superlite" / "trees" / "T1")
    make_dd(home, "App-bbb", crepo / ".superlite" / "trees" / "T9")
    monkeypatch.chdir(crepo)
    assert trees.main(["clean"]) == 0
    assert capsys.readouterr().out == "removed 1\nderived data: removed 2 orphaned folder(s), 0.0 GB\n"
    assert trees.main(["clean", "--module-cache-hours", "24"]) == 0
    assert capsys.readouterr().out == "removed 0\nmodule cache: removed 0 entries older than 24 h, 0.0 GB\n"
    assert trees.main(["clean", "--module-cache-hours", "x"]) == 2
    assert "trees: --module-cache-hours needs a number of hours" in capsys.readouterr().err


# ---- disk floor pin and re-measure (#1374) ----
PIN_LINE = ("disk: SUPERLITE_DISK_FLOOR_GB=8 ignored: this fleet session keeps the 20 GB floor it started with; "
            "pass a gate by fixing its cause or asking main (#1374)")


def _reads(monkeypatch, *values):
    seq = list(values)
    monkeypatch.setattr(trees, "free_gb", lambda p: seq.pop(0) if len(seq) > 1 else seq[0])
    slept = []
    monkeypatch.setattr(trees.time, "sleep", slept.append)
    return slept


def test_floor_of_and_remeasure_default(monkeypatch):
    assert trees.floor_of({}) == 20.0 and trees.floor_of({"SUPERLITE_DISK_FLOOR_GB": "8"}) == 8.0
    assert trees.floor_of({"SUPERLITE_DISK_FLOOR_GB": "x"}) == 20.0
    for raw in ("inf", "nan", "-1", "x"):
        monkeypatch.setenv("SUPERLITE_DISK_REMEASURE_S", raw)
        assert trees.remeasure_s() == 5.0


def test_lowered_floor_clamped_in_lead(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "lead")
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_MIN_GB", "20")
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "8")
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "50")
    monkeypatch.setattr(trees, "_PIN_NOTED", False, raising=False)
    assert trees.disk_levels() == (20.0, 50.0) and trees.disk_levels() == (20.0, 50.0)
    assert capsys.readouterr().err.count(PIN_LINE) == 1
    _reads(monkeypatch, 15)
    assert trees.disk_gate(tmp_path)[0] == "refuse"
    monkeypatch.delenv("SUPERLITE_DISK_FLOOR_MIN_GB")
    assert trees.disk_levels() == (8.0, 50.0)


def test_pin_zero_higher_floor_and_unset_floor(monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "8")
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_MIN_GB", "0")
    assert trees.disk_levels()[0] == 8.0
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_MIN_GB", "20")
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "30")
    assert trees.disk_levels()[0] == 30.0
    monkeypatch.delenv("SUPERLITE_DISK_FLOOR_GB")
    monkeypatch.setattr(trees, "_PIN_NOTED", False)
    capsys.readouterr()
    for pin in ("8", "40"):
        monkeypatch.setenv("SUPERLITE_DISK_FLOOR_MIN_GB", pin)
        assert trees.disk_levels()[0] == float(pin)
    assert capsys.readouterr().err == ""


def test_nan_floor_does_not_switch_off_the_pinned_gate(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_MIN_GB", "20")
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "nan")
    assert trees.floor_of({"SUPERLITE_DISK_FLOOR_GB": "nan"}) == 20.0
    _reads(monkeypatch, 15)
    assert trees.disk_gate(tmp_path)[0] == "refuse"


def test_transient_low_reading_passes(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "20")
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "0")
    monkeypatch.setenv("SUPERLITE_DISK_REMEASURE_S", "5")
    slept = _reads(monkeypatch, 19.9, 42)
    assert trees.disk_gate(tmp_path) == ("ok", "") and slept == [5.0]


def test_still_low_refuses_with_clean_or_nothing_to_clean_line(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "20")
    _reads(monkeypatch, 19.9, 19.9)
    shown = tmp_path.resolve()
    assert trees.disk_gate(tmp_path) == ("refuse", f"disk: 19.9 GB free on {shown}, below the 20 GB floor; sl trees clean has nothing "
                                         "to remove here (no idle trees, no orphaned Xcode DerivedData): free space outside superlite, then rerun")
    (tmp_path / ".superlite" / "trees" / "T1").mkdir(parents=True)
    assert trees.disk_gate(tmp_path) == ("refuse", f"disk: 19.9 GB free on {shown}, below the 20 GB floor; run sl trees clean "
                                         "(trees, orphaned Xcode DerivedData) and free space, then rerun")


def test_cleanable_counts(tmp_path):
    assert trees.cleanable(tmp_path) == 0
    (tmp_path / ".superlite" / "trees" / "T1").mkdir(parents=True)
    assert trees.cleanable(tmp_path) == 1
    (tmp_path / ".superlite" / "trees" / f"T1.busy.{os.getpid()}").write_text("")
    assert trees.cleanable(tmp_path) == 0
    dd = Path(os.environ["SUPERLITE_DERIVED_DATA_HOME"]) / "App-aaa"
    dd.mkdir(parents=True)
    (dd / "info.plist").write_bytes(plistlib.dumps({"WorkspacePath": str(tmp_path / ".superlite" / "trees" / "T9" / "App.xcodeproj")}))
    assert trees.cleanable(tmp_path) == 1


def test_orphaned_derived_data_is_the_one_rule(tmp_path):
    base = tmp_path / "dd"
    (base / "ModuleCache.noindex").mkdir(parents=True)
    (base / "Old-x.superlite-trash").mkdir()
    for name, key in (("Gone-y", "T9"), ("Live-z", "T1")):
        (base / name).mkdir()
        (base / name / "info.plist").write_bytes(plistlib.dumps({"WorkspacePath": str(tmp_path / ".superlite" / "trees" / key / "App.xcodeproj")}))
    (tmp_path / ".superlite" / "trees" / "T1").mkdir(parents=True)
    assert [(d.name, t) for d, t in trees._orphaned_derived_data(base)] == [("Gone-y", False), ("Old-x.superlite-trash", True)]


# ---- reference layouts (#1307) ----
CARD, LIST, SNAP = "Tests/CardTests.swift", "Tests/ListTests.swift", "Tests/__Snapshots__/"


def make_ref(root, p):
    f = root / p
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("png")
    return f


@pytest.mark.parametrize("refs, tests, owns, dropped", [
    ([SNAP + "CardTests/a.png"], [CARD], ["Tests/**/*"], [SNAP + "CardTests/a.png"]),
    ([SNAP + "iPhone/CardTests/b.png"], [CARD], ["Tests/**/*"], [SNAP + "iPhone/CardTests/b.png"]),
    ([SNAP + "CardTests/macOS/c.png"], [CARD], ["Tests/**/*"], [SNAP + "CardTests/macOS/c.png"]),
    ([SNAP + "ListTests/CardTests/d.png"], [CARD], ["Tests/**/*"], []),
    ([SNAP + "ListTests/CardTests/d.png"], [CARD, LIST], ["Tests/**/*"], [SNAP + "ListTests/CardTests/d.png"]),
    ([SNAP + "ListTests/CardTests/d.png", SNAP + "CardTests/testCard.1.png"], [CARD + "::testCard"], ["Tests/**/*"],
     [SNAP + "CardTests/testCard.1.png"]),
    ([SNAP + "ListTests/CardTests/testList.1.png"], [CARD + "::testCard", LIST + "::Suite::testList"], ["Tests/**/*"],
     [SNAP + "ListTests/CardTests/testList.1.png"]),
    ([SNAP + "CardTests/a.png"], [CARD], [CARD], []),
    (["Other/__Snapshots__/CardTests/e.png"], [CARD], ["**/*"], []),
    ([SNAP + "iPhone/CardTests.png"], [CARD], ["Tests/**/*"], []),
])
def test_drop_references(tmp_path, refs, tests, owns, dropped):
    for p in (CARD, LIST):
        make_ref(tmp_path, p)
    files = [make_ref(tmp_path, p) for p in refs]
    assert trees.drop_references(tmp_path, tests, owns) == dropped
    for p, f in zip(refs, files):
        assert f.exists() is (p not in dropped)


def test_selector_record_keeps_sibling_references(tmp_path, monkeypatch):
    for k in GIT_VARS:
        monkeypatch.delenv(k, raising=False)
    a, b = SNAP + "CardTests/testA.1.png", SNAP + "CardTests/testB.1.png"
    longer, stale = SNAP + "CardTests/testAB.1.png", SNAP + "CardTests/testA.2.png"
    init_repo(tmp_path, {p: "png" for p in (CARD, a, b, longer, stale)})
    run_ = trees.prepare(tmp_path, "T1", ["Tests/**/*"])
    assert trees.drop_references(run_, [CARD + "::testA()"], ["Tests/**/*"]) == [a, stale]
    assert (run_ / b).exists() and (run_ / longer).exists()
    (run_ / a).write_text("new")
    trees.sync_back(tmp_path, run_, ["Tests/**/*"])
    assert (tmp_path / a).read_text() == "new" and (tmp_path / b).read_text() == "png"
    assert (tmp_path / longer).exists() and not (tmp_path / stale).exists()


# ---- the task tree's git index holds the overlay (#799) ----
@pytest.fixture
def irepo(tmp_path, monkeypatch):
    for k in GIT_VARS:
        monkeypatch.delenv(k, raising=False)
    root = init_repo(tmp_path, {"a.py": "1\n", "b.py": "B\n", ".gitattributes": "*.bin filter=fake\n"})
    cgit(root, "config", "filter.fake.clean", "sed s/^/CLEAN:/")
    cgit(root, "config", "filter.fake.smudge", "cat")
    return root


def test_overlay_index(irepo):
    (irepo / "img.bin").write_text("x\n")
    (irepo / "a.py").write_text("2\n")
    (irepo / "b.py").unlink()
    (irepo / "my file.py").write_text("1\n")
    (irepo / ":odd.py").write_text("1\n")
    tree = trees.prepare(irepo, "T1", ["img.bin", "a.py", "b.py", "my file.py", ":odd.py"])
    assert cgit(tree, "ls-files", "img.bin").strip() == "img.bin"
    assert cgit(tree, "cat-file", "-p", ":img.bin") == "CLEAN:x\n" and (tree / "img.bin").read_bytes() == b"x\n"
    assert cgit(tree, "diff", "--name-only") == "" and "a.py" in cgit(tree, "diff", "--cached", "--name-only").split()
    assert cgit(tree, "ls-files", "b.py") == ""
    listed = cgit(tree, "ls-files").splitlines()
    assert "my file.py" in listed and ":odd.py" in listed
    assert trees.stage(irepo / "plain", [], []) == ""


def test_overlay_reuse_drops_last_overlay(irepo):
    (irepo / "c.py").write_text("c\n")
    tree = trees.prepare(irepo, "T1", ["c.py"])
    assert cgit(tree, "ls-files", "c.py").strip() == "c.py"
    (irepo / "c.py").unlink()
    tree = trees.prepare(irepo, "T1", ["c.py"])
    assert cgit(tree, "ls-files", "c.py") == "" and not (tree / "c.py").exists()


def test_failed_stage_keeps_the_tree(irepo, capsys):
    cgit(irepo, "config", "filter.fake.clean", "false")
    cgit(irepo, "config", "filter.fake.required", "true")
    (irepo / "img.bin").write_text("x\n")
    tree = trees.prepare(irepo, "T1", ["img.bin"])
    assert (tree / "img.bin").read_bytes() == b"x\n" and "trees: T1 tree index not updated: " in capsys.readouterr().err


def test_timeout_removes_index_lock_and_next_prepare_stages(irepo, capsys, monkeypatch):
    monkeypatch.setattr(trees, "STAGE_TIMEOUT", 1)
    cgit(irepo, "config", "filter.fake.clean", "sleep 30")
    (irepo / "img.bin").write_text("x\n")
    tree = trees.prepare(irepo, "T1", ["img.bin"])
    assert (tree / "img.bin").read_bytes() == b"x\n"
    assert "git add timed out after 1 s; removed " in capsys.readouterr().err
    assert not os.path.exists(cgit(tree, "rev-parse", "--path-format=absolute", "--git-path", "index.lock").strip())
    cgit(irepo, "config", "filter.fake.clean", "sed s/^/CLEAN:/")
    tree = trees.prepare(irepo, "T1", ["img.bin"])
    assert cgit(tree, "ls-files", "img.bin").strip() == "img.bin" and "not updated" not in capsys.readouterr().err


@pytest.mark.parametrize("sleep", [5, 40])
def test_timeout_without_killpg_falls_back_to_kill(irepo, capsys, monkeypatch, sleep):
    monkeypatch.setattr(trees, "STAGE_TIMEOUT", 1)
    monkeypatch.delattr(os, "killpg")
    cgit(irepo, "config", "filter.fake.clean", f"sleep {sleep}")
    (irepo / "img.bin").write_text("x\n")
    t0 = time.monotonic()
    tree = trees.prepare(irepo, "T1", ["img.bin"])
    assert time.monotonic() - t0 < 1 + 15
    assert (tree / "img.bin").read_bytes() == b"x\n" and "git add timed out after 1 s" in capsys.readouterr().err


# ---- task trees follow a run moved onto a new HEAD (#908) ----
def mgit(root, *args, check=True):
    env = {k: v for k, v in os.environ.items() if k not in GIT_VARS}
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=env)
    if check and r.returncode:
        raise AssertionError(r.stderr)
    return r.stdout if check else r


@pytest.fixture
def mrepo(tmp_path, monkeypatch):
    for k in GIT_VARS:
        monkeypatch.delenv(k, raising=False)
    trees._MOVED.clear()
    trees._WARNED.clear()
    init_repo(tmp_path, {"plan.md": "# Plan\n\n### T1 a\nOwns: src/a.py\n\n### T2 b\nOwns: src/b.py\n\n### T3 c\nOwns: src/c.py\n",
                         "src/a.py": "A = 1\n", "src/b.py": "B = 1\n", "src/c.py": "C = 1\n"})
    mgit(tmp_path, "branch", "-M", "main")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def mhead(repo_):
    return mgit(repo_, "rev-parse", "HEAD").strip()


def mcheckpoint(repo_):
    (repo_ / "src" / "a.py").write_text("A = 2\n")
    return autocommit.record("T1", "first", ["src/a.py"], str(repo_ / "plan.md"))[0]


def move(repo_):
    (repo_ / "src" / "c.py").write_text("C = 2\n")
    (repo_ / "src" / "d.py").write_text("D = 1\n")
    mgit(repo_, "add", "src/c.py", "src/d.py")
    mgit(repo_, "commit", "-qm", "main", "--", "src/c.py", "src/d.py")
    return mhead(repo_)


def show(repo_, rev, path):
    return mgit(repo_, "show", f"{rev}:{path}")


def checkpoint_state(repo_, **st):
    write(repo_, ".superlite/checkpoints.json", json.dumps(st))


def test_unmoved_base_is_newest_checkpoint(mrepo):
    assert trees.base_commit(mrepo) == mhead(mrepo)
    c1 = mcheckpoint(mrepo)
    assert trees.moved_base(mrepo) is None and trees.base_commit(mrepo) == c1


def test_moved_base_replays_checkpoints_on_head(mrepo):
    b0 = mhead(mrepo)
    c1 = mcheckpoint(mrepo)
    m = move(mrepo)
    s = trees.base_commit(mrepo)
    assert s not in (c1, m)
    assert (show(mrepo, s, "src/a.py"), show(mrepo, s, "src/c.py"), show(mrepo, s, "src/d.py")) == ("A = 2\n", "C = 2\n", "D = 1\n")
    assert mgit(mrepo, "rev-parse", f"{s}^").strip() == m
    assert trees.moved_base(mrepo) == {"base": b0, "head": m, "checkpoint": c1, "sha": s, "files": ["src/a.py"], "overlap": [], "error": ""}
    trees._MOVED.clear()
    assert trees.moved_base(mrepo)["sha"] == s
    assert not list((mrepo / ".superlite").rglob("*.index"))


def test_moved_base_removes_checkpointed_deletion_and_keeps_spaces(mrepo):
    mgit(mrepo, "rm", "-q", "src/b.py")
    autocommit.record("T2", "drop b", ["src/b.py"], str(mrepo / "plan.md"))
    (mrepo / "src" / "x y.py").write_text("X = 1\n")
    autocommit.record("T3", "x", ["src/x y.py"], str(mrepo / "plan.md"))
    mcheckpoint(mrepo)
    move(mrepo)
    s = trees.moved_base(mrepo)["sha"]
    assert mgit(mrepo, "cat-file", "-e", f"{s}:src/b.py", check=False).returncode != 0
    assert show(mrepo, s, "src/a.py") == "A = 2\n" and show(mrepo, s, "src/x y.py") == "X = 1\n"


def test_tree_after_move_holds_main_and_checkpoints(mrepo, capsys):
    b0 = mhead(mrepo)
    mcheckpoint(mrepo)
    m = move(mrepo)
    tree = trees.prepare(mrepo, "T2", ["src/b.py"])
    assert (tree / "src" / "c.py").read_text() == "C = 2\n" and (tree / "src" / "a.py").read_text() == "A = 2\n"
    assert (tree / "src" / "d.py").exists()
    assert f"trees: T2 tree on HEAD {m[:7]} plus the run's checkpoints (the run moved off its base {b0[:7]})" in capsys.readouterr().err


def test_reused_tree_rebuilt_after_move(mrepo):
    mcheckpoint(mrepo)
    tree = trees.prepare(mrepo, "T2", ["src/b.py"])
    write(tree, ".build/out.txt", "x")
    move(mrepo)
    trees._MOVED.clear()
    tree = trees.prepare(mrepo, "T2", ["src/b.py"])
    assert mgit(tree, "rev-parse", "HEAD").strip() == trees.moved_base(mrepo)["sha"]
    assert (tree / "src" / "c.py").read_text() == "C = 2\n" and (tree / ".build" / "out.txt").exists()


def plumb_commit(repo_, parent, files, ref):
    """Commit `files` ({path: text}) on `parent` through a side index, then point `ref` at it."""
    idx = repo_ / ".superlite" / "side.index"
    idx.parent.mkdir(exist_ok=True)
    env = {**{k: v for k, v in os.environ.items() if k != "GIT_INDEX_FILE"}, "GIT_INDEX_FILE": str(idx)}

    def g(*args, inp=None):
        return subprocess.run(["git", "-C", str(repo_), *args], capture_output=True, text=True, check=True, env=env, input=inp).stdout.strip()
    g("read-tree", parent)
    for path, text in files.items():
        g("update-index", "--add", "--cacheinfo", f"100644,{g('hash-object', '-w', '--stdin', inp=text)},{path}")
    tree = g("write-tree")
    idx.unlink()
    new = mgit(repo_, "commit-tree", tree, "-p", parent, "-m", "move").strip()
    mgit(repo_, "update-ref", ref, new)
    return new


def test_overlap_named_in_tree_line(mrepo, capsys):
    mcheckpoint(mrepo)
    plumb_commit(mrepo, mhead(mrepo), {"src/a.py": "A = 9\n", "src/c.py": "C = 2\n"}, "HEAD")
    mb = trees.moved_base(mrepo)
    assert mb["overlap"] == ["src/a.py"] and show(mrepo, mb["sha"], "src/a.py") == "A = 2\n"
    trees.prepare(mrepo, "T2", ["src/b.py"])
    assert ("checkpointed files the move also changed keep the checkpoint's version: src/a.py "
            "(re-checkpoint their tasks with sl commit_task)") in capsys.readouterr().err


def test_fallback_on_missing_checkpoint_and_no_base(mrepo, capsys):
    checkpoint_state(mrepo, entries=[{"sha": "a1"}, {"sha": "b2"}])
    assert trees.base_commit(mrepo) == "b2" and capsys.readouterr().err == ""
    checkpoint_state(mrepo, base=mhead(mrepo), entries=[{"sha": "f" * 40, "task": "T1", "files": ["src/a.py"]}])
    m = move(mrepo)
    assert trees.base_commit(mrepo) == "f" * 40 and trees.base_commit(mrepo) == "f" * 40
    assert capsys.readouterr().err.count(f"trees: base not rebuilt on HEAD {m[:7]}:") == 1


def test_signing_config_ignored(mrepo):
    mcheckpoint(mrepo)
    mgit(mrepo, "config", "commit.gpgsign", "true")
    mgit(mrepo, "config", "gpg.program", "false")
    (mrepo / "src" / "c.py").write_text("C = 2\n")
    mgit(mrepo, "-c", "commit.gpgsign=false", "commit", "-qm", "main", "--", "src/c.py")
    mb = trees.moved_base(mrepo)
    assert mb["sha"] and mb["error"] == ""


def test_checkpoint_is_head_or_ancestor_of_head(mrepo):
    b0 = mhead(mrepo)
    (mrepo / "src" / "a.py").write_text("A = 2\n")
    mgit(mrepo, "commit", "-qam", "cp")
    cp_ = mhead(mrepo)
    checkpoint_state(mrepo, base=b0, entries=[{"sha": cp_, "task": "T1", "files": ["src/a.py"]}])
    assert trees.base_commit(mrepo) == cp_
    mb = trees.moved_base(mrepo)
    assert mb["sha"] == cp_ and mb["overlap"] == [] and mb["files"] == ["src/a.py"]
    (mrepo / "src" / "a.py").write_text("A = 3\n")
    mgit(mrepo, "commit", "-qam", "later")
    trees._MOVED.clear()
    assert trees.base_commit(mrepo) == mhead(mrepo)
    assert (trees.prepare(mrepo, "T2", ["src/b.py"]) / "src" / "a.py").read_text() == "A = 3\n"


def test_moved_base_threads(mrepo):
    mcheckpoint(mrepo)
    move(mrepo)
    trees._MOVED.clear()
    with ThreadPoolExecutor(max_workers=8) as pool:
        shas = list(pool.map(lambda _: trees.base_commit(mrepo), range(8)))
    assert len(set(shas)) == 1 and show(mrepo, shas[0], "src/a.py") == "A = 2\n"


# ---- trees clean|path --plan (#303) ----
TREES_USAGE = "usage: trees.py clean | path Tn | refresh [--onto REV] [--plan P]"


@pytest.fixture
def two_checkouts(tmp_path, monkeypatch):
    out = []
    for name in ("run", "other"):
        r = init_repo(tmp_path / name, {"src/a.py": "A = 1\n"})
        (r / ".superlite").mkdir()
        out.append(r)
    monkeypatch.chdir(out[1])
    return out


def trees_of(repo_):
    base = repo_ / ".superlite" / "trees"
    return sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []


@pytest.mark.parametrize("argv", [["clean", "--plan", "{run}/.superlite"], ["--plan", "{run}/.superlite", "clean"],
                                  ["clean", "--plan={run}/docs/plans/p.md"], ["--plan={run}", "clean"]])
def test_clean_with_plan_works_in_plan_checkout(two_checkouts, capsys, argv):
    run_, other = two_checkouts
    trees.prepare(run_, "T1", ["src/a.py"])
    trees.prepare(other, "T1", ["src/a.py"])
    assert trees.main([a.format(run=run_) for a in argv]) == 0
    assert capsys.readouterr().out.strip() == "removed 1" and trees_of(run_) == [] and trees_of(other) == ["T1"]


@pytest.mark.parametrize("argv", [["path", "T3", "--plan", "{run}/.superlite"], ["--plan={run}/docs/plans/p.md", "path", "T3"]])
def test_path_with_plan_prints_plan_checkout_tree(two_checkouts, capsys, argv):
    run_, _ = two_checkouts
    assert trees.main([a.format(run=run_) for a in argv]) == 0
    assert capsys.readouterr().out.strip() == str((run_ / ".superlite" / "trees" / "T3").resolve())


@pytest.mark.parametrize("argv", [["clean", "--plan"], ["clean", "--plan="], ["clean", "--plan", "--x"], ["path", "T1", "--plan"]])
def test_trees_plan_without_value_is_usage_error(two_checkouts, capsys, argv):
    _, other = two_checkouts
    trees.prepare(other, "T1", ["src/a.py"])
    assert trees.main(argv) == 2
    cap = capsys.readouterr()
    assert TREES_USAGE in cap.err and cap.out == "" and trees_of(other) == ["T1"]


def test_trees_plan_outside_any_checkout_keeps_cwd(two_checkouts, tmp_path, capsys):
    _, other = two_checkouts
    plan = tmp_path / "loose" / "plan.md"
    if core_state.git_root(plan):
        pytest.skip("tmp_path lies inside a git checkout")
    trees.prepare(other, "T1", ["src/a.py"])
    assert trees.main(["clean", "--plan", str(plan)]) == 0
    assert capsys.readouterr().out.strip() == "removed 1" and trees_of(other) == []


def test_trees_without_plan_unchanged(two_checkouts, capsys):
    run_, other = two_checkouts
    trees.prepare(run_, "T1", ["src/a.py"])
    trees.prepare(other, "T1", ["src/a.py"])
    assert trees.main(["clean"]) == 0
    assert capsys.readouterr().out.strip() == "removed 1" and trees_of(run_) == ["T1"] and trees_of(other) == []
    assert trees.main(["path", "T4"]) == 0
    assert capsys.readouterr().out.strip() == str((other / ".superlite" / "trees" / "T4").resolve())
    assert trees.main(["bogus"]) == 2 and TREES_USAGE in capsys.readouterr().err


@pytest.mark.skipif(os.name == "nt", reason="bash launcher")
def test_sl_trees_clean_with_plan(two_checkouts):
    run_, _ = two_checkouts
    trees.prepare(run_, "T1", ["src/a.py"])
    r = subprocess.run([str(SCRIPTS / "sl"), "trees", "clean", "--plan", ".superlite"], cwd=run_, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == "removed 1", r.stderr
    assert trees_of(run_) == []


# ---- trees refresh (#908) ----
@pytest.fixture
def rrepo(mrepo):
    mgit(mrepo, "checkout", "-qb", "run")
    return mrepo


def advance_main(repo_, files):
    """Commit `files` ({path: text}) on main without touching the run's working tree."""
    return plumb_commit(repo_, mgit(repo_, "rev-parse", "main").strip(), files, "refs/heads/main")


def own_commit(repo_):
    (repo_ / "src" / "r.py").write_text("R = 1\n")
    mgit(repo_, "add", "src/r.py")
    mgit(repo_, "commit", "-qm", "own", "--", "src/r.py")
    return mhead(repo_)


def call(capsys, *argv):
    rc = trees.main(list(argv))
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def test_refresh_reports(rrepo, capsys):
    b0 = mhead(rrepo)
    m = advance_main(rrepo, {"src/c.py": "C = 2\n"})
    assert call(capsys, "refresh")[:2] == (0, f"trees refresh: no checkpoints; trees follow HEAD {b0[:7]}\n")
    mcheckpoint(rrepo)
    assert call(capsys, "refresh")[:2] == (0, f"trees refresh: HEAD {b0[:7]} is the run's base; trees are current\n")
    mgit(rrepo, "merge", "-q", "--ff-only", "main")
    trees.prepare(rrepo, "T2", ["src/b.py"])
    rc, out, _ = call(capsys, "refresh")
    s = trees.moved_base(rrepo)["sha"]
    assert rc == 0 and out == (f"trees refresh: base {b0[:7]} -> HEAD {m[:7]}; 1 task trees rebuild on {s[:7]} "
                               "(HEAD plus 1 checkpointed files) at their next run\n")


def test_refresh_reports_overlap(rrepo, capsys):
    mcheckpoint(rrepo)
    advance_main(rrepo, {"src/a.py": "A = 9\n"})
    mgit(rrepo, "update-ref", "HEAD", "main")
    rc, out, _ = call(capsys, "refresh")
    assert rc == 1 and "checkpointed files the move also changed: src/a.py;" in out.splitlines()[1]


def test_onto_fast_forwards_keeps_work(rrepo, capsys):
    b0 = mhead(rrepo)
    mcheckpoint(rrepo)
    m = advance_main(rrepo, {"src/c.py": "C = 2\n"})
    rc, out, _ = call(capsys, "refresh", "--onto", "main")
    assert rc == 0 and mhead(rrepo) == m and (rrepo / "src" / "a.py").read_text() == "A = 2\n"
    lines = out.splitlines()
    assert lines[0] == f"trees refresh: fast-forwarded run {b0[:7]} -> {m[:7]}"
    assert lines[1].startswith(f"trees refresh: base {b0[:7]} -> HEAD {m[:7]};")


def test_onto_already_contained_and_unknown_revision(rrepo, capsys):
    b0 = mhead(rrepo)
    rc, out, _ = call(capsys, "refresh", "--onto", b0[:10])
    assert rc == 0 and out.startswith(f"trees refresh: HEAD already contains {b0[:10]}\n") and mhead(rrepo) == b0
    rc, _, err = call(capsys, "refresh", "--onto", "nope")
    assert rc == 2 and "trees refresh: unknown revision nope" in err


def test_onto_refuses_overlap(rrepo, capsys):
    b0 = mhead(rrepo)
    mcheckpoint(rrepo)
    advance_main(rrepo, {"src/a.py": "A = 9\n"})
    rc, _, err = call(capsys, "refresh", "--onto", "main")
    assert rc == 2 and "trees refresh: refused, main changes files of the run: src/a.py; move the run by hand" in err
    assert mhead(rrepo) == b0 and (rrepo / "src" / "a.py").read_text() == "A = 2\n"


def test_onto_refuses_untracked_overlap(rrepo, capsys):
    (rrepo / "src" / "new.py").write_text("N = 1\n")
    advance_main(rrepo, {"src/new.py": "N = 2\n"})
    rc, _, err = call(capsys, "refresh", "--onto", "main")
    assert rc == 2 and "src/new.py" in err


def test_onto_rebases_own_commits(rrepo, capsys):
    mcheckpoint(rrepo)
    own_commit(rrepo)
    m = advance_main(rrepo, {"src/c.py": "C = 2\n"})
    rc, out, _ = call(capsys, "refresh", "--onto", "main")
    assert rc == 0 and mgit(rrepo, "rev-parse", "HEAD^").strip() == m
    assert mgit(rrepo, "show", "HEAD:src/r.py") == "R = 1\n" and (rrepo / "src" / "a.py").read_text() == "A = 2\n"
    assert f"trees refresh: rebased run (1 commits) onto {m[:7]}" in out and mgit(rrepo, "stash", "list") == ""


def test_onto_failure_moves_nothing(rrepo, capsys):
    mcheckpoint(rrepo)
    r = own_commit(rrepo)
    advance_main(rrepo, {"src/c.py": "C = 2\n"})
    hook = rrepo / ".git" / "hooks" / "pre-rebase"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    rc, _, err = call(capsys, "refresh", "--onto", "main")
    assert rc == 3 and err.startswith("trees refresh: rebase onto main failed:") and err.rstrip().endswith("; nothing moved")
    assert mhead(rrepo) == r and (rrepo / "src" / "a.py").read_text() == "A = 2\n" and not (rrepo / ".git" / "rebase-merge").exists()



def test_onto_refused_rebase_restores_left_autostash(rrepo, capsys, tmp_path_factory, monkeypatch):
    # git 2.43 creates the autostash before the pre-rebase hook; a refusal leaves rebase-merge/ with only
    # `autostash` and the work tree reset, and `rebase --abort` then fails. This wrapper acts like that git.
    mcheckpoint(rrepo)
    r = own_commit(rrepo)
    advance_main(rrepo, {"src/c.py": "C = 2\n"})
    real = shutil.which("git")
    bin_dir = tmp_path_factory.mktemp("oldgit")
    (bin_dir / "git").write_text(
        "#!/bin/sh\n"
        f'REAL="{real}"\n'
        'if [ "$3" = rebase ] && [ "$4" = --autostash ]; then\n'
        '  d=$("$REAL" -C "$2" rev-parse --path-format=absolute --git-path rebase-merge) || exit 1\n'
        '  s=$("$REAL" -C "$2" stash create) || exit 1\n'
        '  mkdir -p "$d" && echo "$s" > "$d/autostash" && "$REAL" -C "$2" reset -q --hard || exit 1\n'
        '  echo "fatal: The pre-rebase hook refused to rebase." >&2; exit 128\n'
        "fi\n"
        'exec "$REAL" "$@"\n')
    (bin_dir / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    rc, _, err = call(capsys, "refresh", "--onto", "main")
    assert rc == 3 and err.rstrip().endswith("; nothing moved")
    assert mhead(rrepo) == r and (rrepo / "src" / "a.py").read_text() == "A = 2\n"
    assert not (rrepo / ".git" / "rebase-merge").exists()


def test_onto_rebase_refuses_staged_changes(rrepo, capsys):
    mcheckpoint(rrepo)
    r = own_commit(rrepo)
    advance_main(rrepo, {"src/c.py": "C = 2\n"})
    (rrepo / "src" / "b.py").write_text("B = 2\n")
    mgit(rrepo, "add", "src/b.py")
    rc, _, err = call(capsys, "refresh", "--onto", "main")
    assert rc == 2 and err == ("trees refresh: refused, staged changes would come back unstaged after the rebase: "
                               "commit or unstage them, then rerun\n")
    assert mhead(rrepo) == r and mgit(rrepo, "diff", "--cached", "--name-only").split() == ["src/b.py"]


def test_refresh_with_plan_flag_and_usage(rrepo, tmp_path_factory, monkeypatch, capsys):
    b0 = mhead(rrepo)
    mcheckpoint(rrepo)
    for argv in (["refresh", "--onto"], ["refresh", "x"]):
        rc, _, err = call(capsys, *argv)
        assert rc == 2 and TREES_USAGE in err
    monkeypatch.chdir(tmp_path_factory.mktemp("elsewhere"))
    rc, out, _ = call(capsys, "refresh", "--plan", str(rrepo / ".superlite"))
    assert rc == 0 and f"HEAD {b0[:7]} is the run's base" in out


# ---- disk levels and simulator cleanup (#672) ----
SIM_A, SIM_B = "4F1A2B3C-0000-4000-8000-00000000000A", "5B2C3D4E-0000-4000-8000-00000000000B"
STAND_IN = '''import json, sys
from pathlib import Path
here = Path(__file__).parent
args = sys.argv[1:]
with open(here / "log.txt", "a") as f:
    f.write(" ".join(args) + "\\n")
dev = here / "devices.json"
if args[:2] == ["list", "devices"]:
    if (here / "list_fail").exists():
        print("boom"); sys.exit(1)
    print(dev.read_text()); sys.exit(0)
if args[0] == "delete":
    if (here / "delete_fail").exists():
        sys.stderr.write("Unable to delete\\n"); sys.exit(1)
    d = json.loads(dev.read_text())
    for rt in d["devices"].values():
        rt[:] = [x for x in rt if x["udid"] != args[1]]
    dev.write_text(json.dumps(d))
sys.exit(0)
'''


class Sim:
    def __init__(self, path):
        self.path, self.worktree = path, path / "wt"

    def devices(self, mapping):
        (self.path / "devices.json").write_text(json.dumps({"devices": {"rt": [{"udid": u, "name": n} for u, n in mapping]}}))

    def list(self, text):
        (self.worktree / ".superlite" / "simulators.txt").write_text(text)

    def log(self):
        p = self.path / "log.txt"
        return p.read_text().splitlines() if p.exists() else []


@pytest.fixture
def sim(tmp_path, monkeypatch):
    (tmp_path / "simctl.py").write_text(STAND_IN)
    monkeypatch.setenv("SUPERLITE_SIMCTL", f"{sys.executable} {tmp_path / 'simctl.py'}")
    (tmp_path / "wt" / ".superlite").mkdir(parents=True)
    return Sim(tmp_path)


def test_disk_levels_defaults_and_env(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_DISK_FLOOR_GB", raising=False)
    monkeypatch.delenv("SUPERLITE_DISK_WARN_GB", raising=False)
    assert trees.disk_levels() == (20.0, 50.0)
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "0")
    monkeypatch.setenv("SUPERLITE_DISK_WARN_GB", "x")
    assert trees.disk_levels() == (0.0, 50.0)
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "20")
    monkeypatch.setattr(trees, "free_gb", lambda p: 12.0)
    kind, line = trees.disk_gate(tmp_path)
    assert kind == "refuse" and line.startswith("disk: 12.0 GB free on ") and "below the 20 GB floor; " in line


def test_simctl_argv_override(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SIMCTL", "py 'a b' c")
    assert trees.simctl_argv() == ["py", "a b", "c"]
    monkeypatch.setenv("SUPERLITE_SIMCTL", "")
    assert trees.simctl_argv() == ["xcrun", "simctl"]
    monkeypatch.delenv("SUPERLITE_SIMCTL")
    assert trees.simctl_argv() == ["xcrun", "simctl"]


def test_listed_simulators_parses(tmp_path):
    write(tmp_path, "w/.superlite/simulators.txt", f"{SIM_A} booted by T3\n\n# note\niPhone 16 clone\n-rf\n{SIM_A.lower()}\n")
    assert trees.listed_simulators(tmp_path / "w") == [SIM_A, "iPhone 16 clone"]
    assert trees.listed_simulators(tmp_path) == []


def test_remove_by_udid_and_name_shutdown_first(sim):
    assert trees.remove_simulators(sim.worktree) == ([], [], []) and sim.log() == []
    sim.devices([(SIM_A, "sl-check-wt"), (SIM_B, "iPhone 16 clone")])
    sim.list(f"{SIM_A}\niPhone 16 clone\nold-sim\n")
    assert trees.remove_simulators(sim.worktree) == ([SIM_A, "iPhone 16 clone"], ["old-sim"], [])
    log = sim.log()
    assert log.index(f"shutdown {SIM_A}") < log.index(f"delete {SIM_A}")


def test_simctl_missing_program(sim, monkeypatch):
    sim.list(f"{SIM_A}\n")
    monkeypatch.setenv("SUPERLITE_SIMCTL", str(sim.path / "no-such-program"))
    removed, gone, owed = trees.remove_simulators(sim.worktree)
    assert removed == [] and gone == [] and len(owed) == 1 and owed[0]["sim"] == SIM_A
    assert owed[0]["why"].startswith("simctl not runnable: ")


def test_ambiguous_name_is_never_deleted(sim):
    sim.devices([(SIM_A, "iPhone 16 clone"), (SIM_B, "iPhone 16 clone")])
    sim.list("iPhone 16 clone\n")
    assert trees.remove_simulators(sim.worktree) == ([], [], [{"sim": "iPhone 16 clone", "why": "2 simulators share this name; list its UDID"}])
    assert not any(ln.startswith("delete") for ln in sim.log())


def test_failed_delete_is_owed(sim):
    sim.devices([(SIM_A, "x")])
    sim.list(f"{SIM_A}\n")
    (sim.path / "delete_fail").write_text("1")
    removed, gone, owed = trees.remove_simulators(sim.worktree)
    assert removed == [] and owed == [{"sim": SIM_A, "why": "delete failed: Unable to delete"}]


def test_entry_never_reaches_a_shell(sim):
    sim.devices([(SIM_A, "x")])
    sim.list("a; touch pwned\n")
    trees.remove_simulators(sim.worktree)
    assert not any((d / "pwned").exists() for d in (Path.cwd(), sim.path, sim.worktree))


def test_list_error_owes_every_entry(sim):
    sim.list(f"{SIM_A}\nfoo\n")
    sim.devices([])
    (sim.path / "list_fail").write_text("1")
    removed, gone, owed = trees.remove_simulators(sim.worktree)
    assert removed == [] and gone == [] and [o["sim"] for o in owed] == [SIM_A, "foo"]
    assert owed[0]["why"] == "simctl list exit 1: boom"
    assert trees.present_simulators(["a"]) is None


def test_present_simulators(sim):
    sim.devices([(SIM_A, "x")])
    assert trees.present_simulators([SIM_A, "old-sim"]) == [SIM_A] and trees.present_simulators(["x"]) == ["x"]


# ---- a record run's references come back to the run root (#1176) ----
RSNAP = "Tests/AppTests/__Snapshots__/CardTests/"
RCARD, ROLD = RSNAP + "testCard.1.png", RSNAP + "testOld.1.png"
RLIST, RTEST = "Tests/AppTests/__Snapshots__/ListTests/testList.1.png", "Tests/AppTests/CardTests.swift"
SYNC_NONE = {"copied": [], "removed": [], "not_copied": []}


@pytest.fixture
def sroot(tmp_path, monkeypatch):
    for k in GIT_VARS:
        monkeypatch.delenv(k, raising=False)
    return init_repo(tmp_path, {RCARD: "v1", ROLD: "old", RLIST: "l1", RTEST: "t"})


@pytest.fixture
def stree(sroot):
    return trees.prepare(sroot, "T1", ["Tests/**/*"])


def test_drop_references_owned_unowned_and_missing(stree):
    assert trees.drop_references(stree, [RTEST], ["Sources/**"]) == [] and (stree / RCARD).exists()
    assert trees.drop_references(stree, ["Tests/AppTests/NoTests.swift"], ["Tests/**/*"]) == []
    assert trees.drop_references(stree, [RTEST], ["Tests/AppTests/**/*"]) == [RCARD, ROLD]
    assert not (stree / RCARD).exists() and (stree / RLIST).exists()


def test_sync_back_copies_new_and_changed_owned_files(sroot, stree):
    write(stree, RCARD, "v2")
    write(stree, RSNAP + "testNew.1.png", "new")
    assert trees.sync_back(sroot, stree, ["Tests/**/*"]) == {"copied": [RCARD, RSNAP + "testNew.1.png"], "removed": [], "not_copied": []}
    assert (sroot / RCARD).read_text() == "v2" and (sroot / RSNAP / "testNew.1.png").read_text() == "new"


def test_sync_back_outside_owns_or_changed_root_not_copied(sroot, stree):
    write(stree, RCARD, "v2")
    assert trees.sync_back(sroot, stree, ["Sources/**"]) == {"copied": [], "removed": [], "not_copied": [RCARD + ": outside the task's Owns"]}
    assert (sroot / RCARD).read_text() == "v1"
    write(sroot, RCARD, "mine")
    r = trees.sync_back(sroot, stree, ["Tests/**/*"])
    assert r["not_copied"] == [RCARD + ": changed in the run root while the run ran"] and r["copied"] == []
    assert (sroot / RCARD).read_text() == "mine"


@pytest.mark.parametrize("deletions, want", [
    (True, {"copied": [], "removed": [ROLD], "not_copied": []}),
    (False, {"copied": [], "removed": [], "not_copied": [ROLD + ": kept, the run counted no test"]}),
])
def test_sync_back_deleted_reference(sroot, stree, deletions, want):
    (stree / ROLD).unlink()
    assert trees.sync_back(sroot, stree, ["Tests/**/*"], deletions=deletions) == want
    assert (sroot / ROLD).exists() is not deletions


def test_sync_back_equal_bytes_and_tool_paths_give_no_entry(sroot, stree):
    write(sroot, RCARD, "same")
    write(stree, RCARD, "same")
    mgit(stree, "add", RCARD)
    write(sroot, RCARD, "v1")
    write(stree, RCARD, "v1")
    write(stree, RSNAP + "testNew.1.png", "x")
    write(sroot, RSNAP + "testNew.1.png", "x")
    assert trees.sync_back(sroot, stree, ["Tests/**/*"]) == SYNC_NONE
    write(stree, ".build/x", "b")
    write(stree, "node_modules/x", "n")
    assert trees.sync_back(sroot, stree, ["**/*"]) == SYNC_NONE
    assert not (sroot / ".build").exists() and not (sroot / "node_modules").exists()


def record_run(root, p, text):
    t = trees.prepare(root, "T1", ["Tests/**/*"])
    write(t, p, text)
    return trees.sync_back(root, t, ["Tests/**/*"])


def test_sync_back_second_run_and_untracked_root_reference(sroot):
    assert record_run(sroot, RCARD, "v2")["copied"] == [RCARD]
    assert record_run(sroot, RCARD, "v3") == {"copied": [RCARD], "removed": [], "not_copied": []}
    assert (sroot / RCARD).read_text() == "v3"
    new = RSNAP + "testNew.1.png"
    write(sroot, new, "n1")
    assert record_run(sroot, new, "n2") == {"copied": [new], "removed": [], "not_copied": []}
    assert (sroot / new).read_text() == "n2"


def test_sync_back_copies_over_an_uncommitted_reference_behind_a_clean_filter(sroot):
    mgit(sroot, "config", "filter.ptr.clean", "tr a-z A-Z")
    (sroot / ".git" / "info" / "attributes").write_text("*.png filter=ptr\n")
    new = RSNAP + "testNew.1.png"
    write(sroot, RCARD, "mine")
    write(sroot, new, "n1")
    t = trees.prepare(sroot, "T1", ["Tests/**/*"])
    write(t, RCARD, "v2")
    write(t, new, "n2")
    assert trees.sync_back(sroot, t, ["Tests/**/*"]) == {"copied": [RCARD, new], "removed": [], "not_copied": []}
    t = trees.prepare(sroot, "T1", ["Tests/**/*"])
    (t / RCARD).unlink()
    write(t, new, "n3")
    write(sroot, new, "other")
    assert trees.sync_back(sroot, t, ["Tests/**/*"]) == {
        "copied": [], "removed": [RCARD], "not_copied": [new + ": changed in the run root while the run ran"]}


# ---- worktree: slug, is_linked, ensure and the CLI ----
ROOT = SCRIPTS.parents[2]
SL = SCRIPTS / "sl"
WORKTREE = "worktree"
WT_USAGE = "usage: worktree ensure TOPIC [--repo DIR] [--branch NAME] [--dir NAME] | inplace --reason TEXT [--plan P]\n"
SCRATCH_USAGE = "usage: worktree scratch [--rev REV] [--repo DIR] -- COMMAND...\n"


def winit(path, commit=True, src=False):
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.name", "t")
    git(path, "config", "user.email", "t@t")
    if commit:
        (path / "a.txt").write_text("one\n")
        if src:
            (path / "src").mkdir()
            (path / "src" / "b.txt").write_text("b\n")
        git(path, "add", ".")
        git(path, "commit", "-q", "-m", "init")
    return path


@pytest.fixture
def wrepo(tmp_path):
    return winit(tmp_path.resolve() / "repo", src=True)


@pytest.fixture
def prepo(tmp_path):
    return winit(tmp_path.resolve() / "repo")


def wbranch(p):
    return git(p, "rev-parse", "--abbrev-ref", "HEAD")


def wcount(p):
    return git(p, "worktree", "list", "--porcelain").count("worktree ")


def wcli(*args, cwd=None):
    return subprocess.run(["bash", str(SL), "worktree", *map(str, args)], capture_output=True, text=True, encoding="utf-8", cwd=cwd)


def exclude_lines(repo_):
    return (repo_ / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines()


def test_slug():
    assert worktree.slug("Add Login!") == "add-login"
    assert worktree.slug("  a//b__c  ") == "a-b-c"
    assert worktree.slug("日本語") == "change"
    s = worktree.slug("word " * 12)
    assert len(s) in (39, 40) and not s.endswith("-")
    assert worktree.slug("a" * 39 + " bbb") == "a" * 39
    s = worktree.slug("../../etc/passwd ü")
    assert "/" not in s and ".." not in s


def test_is_linked(wrepo, tmp_path):
    p, _ = worktree.ensure("x", wrepo)
    assert not worktree.is_linked(wrepo) and worktree.is_linked(p)
    plain = tmp_path / "plain"
    plain.mkdir()
    assert not worktree.is_linked(plain)
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / ".git").write_text("gitdir: ../.git/modules/sub\n")
    assert not worktree.is_linked(sub)


def test_ensure_creates_reuses_and_links(wrepo):
    p, st = worktree.ensure("Add Login!", wrepo)
    assert (p, st) == (wrepo / ".claude/worktrees/superlite-add-login", "created")
    assert wbranch(p) == "superlite/add-login" and wbranch(wrepo) == "main"
    assert worktree.ensure("Add Login!", wrepo) == (p, "exists") and wcount(wrepo) == 2
    assert worktree.ensure("other", p / "src") == (p, "linked") and wcount(wrepo) == 2


def test_ensure_from_subdirectory_uses_main_root(wrepo):
    p, _ = worktree.ensure("x", wrepo / "src")
    assert (wrepo / ".claude/worktrees") in p.parents


def test_existing_branch_without_worktree_is_checked_out(wrepo):
    git(wrepo, "branch", "superlite/x")
    p, st = worktree.ensure("x", wrepo)
    assert st == "created" and wbranch(p) == "superlite/x"


def test_ignore_entry_added_once(wrepo, tmp_path):
    worktree.ensure("a", wrepo)
    worktree.ensure("b", wrepo)
    assert exclude_lines(wrepo).count(".claude/worktrees/") == 1
    r2 = winit(tmp_path / "r2", src=True)
    (r2 / ".gitignore").write_text(".claude/worktrees/\n")
    git(r2, "add", ".gitignore")
    git(r2, "commit", "-q", "-m", "ig")
    before = (r2 / ".git/info/exclude").read_text()
    worktree.ensure("a", r2)
    assert (r2 / ".git/info/exclude").read_text() == before


def test_dirty_main_checkout_untouched(wrepo):
    (wrepo / "a.txt").write_text("dirty\n")
    p, _ = worktree.ensure("x", wrepo)
    assert (wrepo / "a.txt").read_text() == "dirty\n" and (p / "a.txt").read_text() == "one\n" and wbranch(wrepo) == "main"


def test_path_taken_by_plain_folder_exits_2(wrepo):
    d = wrepo / ".claude/worktrees/superlite-x"
    d.mkdir(parents=True)
    (d / "keep.txt").write_text("k")
    r = wcli("ensure", "x", "--repo", wrepo)
    assert r.returncode == 2 and str(d) in r.stderr and wcount(wrepo) == 1


def test_no_repo_prints_folder_exit_0(tmp_path):
    plain = tmp_path.resolve() / "plain"
    plain.mkdir()
    r = wcli("ensure", "x", "--repo", plain)
    assert r.returncode == 0 and r.stdout.strip() == plain.as_posix() and "no git repository" in r.stderr
    assert not (plain / ".superlite").exists()
    empty = winit(tmp_path.resolve() / "empty", commit=False)
    r = wcli("ensure", "x", "--repo", empty)
    assert r.returncode == 0 and r.stdout.strip() == empty.as_posix() and "no commit yet" in r.stderr
    assert worktree.ensure("x", plain) == (plain, "no-repo")


def test_cli_stdout_is_only_the_path(wrepo):
    r = wcli("ensure", "Add Login!", "--repo", wrepo)
    assert r.returncode == 0
    assert r.stdout.splitlines() == [(wrepo / ".claude/worktrees/superlite-add-login").as_posix()]
    assert "missing here" not in r.stderr
    (wrepo / ".gitignore").write_text(".env\n", encoding="utf-8")
    (wrepo / ".env").write_text("K=1\n", encoding="utf-8")
    r = wcli("ensure", "Other", "--repo", wrepo)
    assert r.stdout.splitlines() == [(wrepo / ".claude/worktrees/superlite-other").as_posix()]
    assert "missing here: .env" in r.stderr


def test_deleted_worktree_folder_is_recreated(wrepo):
    p, _ = worktree.ensure("x", wrepo)
    shutil.rmtree(p)
    assert worktree.ensure("x", wrepo) == (p, "created")
    assert p.is_dir() and wbranch(p) == "superlite/x" and wcount(wrepo) == 2


def test_exclude_written_to_common_dir_from_subdir(wrepo, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    worktree.ensure("x", wrepo / "src")
    assert (wrepo / ".git" / "info" / "exclude").read_text().count(".claude/worktrees/") == 1
    assert not (tmp_path / "info").exists()


# ---- scratch --help and the run folder (#1381) ----
def test_scratch_help_names_the_command_and_run_root(tmp_path):
    r = wcli("scratch", "--help")
    assert r.returncode == 0
    assert "usage: worktree scratch [--rev REV] [--repo DIR] -- COMMAND..." in r.stdout
    assert "SUPERLITE_RUN_ROOT" in r.stdout and "SUPERLITE_SCRATCH_TREE" in r.stdout
    assert "\n  --repo DIR" in r.stdout and worktree.SCRATCH_HELP.split()[0] in r.stdout
    marker = tmp_path / "ran"
    r = wcli("scratch", "--help", "--", f"touch {marker}")
    assert r.returncode == 0 and "-- COMMAND..." in r.stdout and not marker.exists()


def test_ensure_makes_and_keeps_an_ignored_run_folder(prepo):
    r = wcli("ensure", "x", "--repo", prepo)
    wt = prepo / ".claude/worktrees/superlite-x"
    assert r.returncode == 0 and r.stdout.splitlines() == [wt.as_posix()] and (wt / ".superlite").is_dir()
    led = wt / ".superlite" / "progress.md"
    led.write_text("- start abc\n", encoding="utf-8")
    assert git(wt, "status", "--porcelain") == ""
    for r in (wcli("ensure", "x", "--repo", prepo), wcli("ensure", "y", cwd=wt)):
        assert r.returncode == 0 and r.stdout.strip() == wt.as_posix()
    assert led.read_text(encoding="utf-8") == "- start abc\n"
    assert exclude_lines(prepo).count(".superlite/") == 1


def test_ensure_from_a_linked_worktree_makes_its_folder(prepo, tmp_path):
    other = tmp_path.resolve() / "other"
    git(prepo, "worktree", "add", "-q", "-b", "feat", str(other))
    r = wcli("ensure", "x", cwd=other)
    assert r.returncode == 0 and r.stdout.strip() == other.as_posix()
    assert (other / ".superlite").is_dir() and not (prepo / ".claude" / "worktrees").exists()


def test_ensure_in_a_task_tree_makes_no_folder(prepo):
    tree = prepo / ".superlite" / "trees" / "T1"
    git(prepo, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
    r = wcli("ensure", "x", cwd=tree)
    assert r.returncode == 0 and r.stdout.strip() == tree.as_posix() and not (tree / ".superlite").exists()


def test_ensure_with_a_file_at_superlite_warns(prepo):
    wt = Path(wcli("ensure", "x", "--repo", prepo).stdout.strip())
    (wt / ".superlite").rmdir()
    (wt / ".superlite").write_text("not a folder\n", encoding="utf-8")
    r = wcli("ensure", "x", "--repo", prepo)
    assert r.returncode == 0 and r.stdout.splitlines() == [wt.as_posix()]
    assert f"worktree: cannot make {wt.as_posix()}/.superlite: " in r.stderr


def test_make_run_folder_is_idempotent(prepo):
    sd = worktree.make_run_folder(prepo)
    assert sd == prepo / ".superlite" and sd.is_dir() and worktree.make_run_folder(prepo) == sd
    assert exclude_lines(prepo).count(".superlite/") == 1


def test_tools_row_names_the_run_folder_and_scratch_help():
    row = next(ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if ln.startswith("| `worktree` |"))
    assert "leaves the run's state folder `<run folder>/.superlite/` in place" in row
    assert "`worktree: cannot make <path>/.superlite: <reason>`" in row
    assert "`worktree scratch --help` prints that usage line and names the variables COMMAND sees (#1381)." in row


# ---- a main checkout flagged core.bare=true is refused (#589) ----
def test_bare_flag_values(prepo, tmp_path):
    assert worktree.bare_flag(prepo) == ""
    git(prepo, "config", "core.bare", "true")
    assert worktree.bare_flag(prepo) == f"core.bare=true in {prepo / '.git' / 'config'}"
    real = tmp_path / "x.git"
    git(tmp_path, "init", "-q", "--bare", str(real))
    assert worktree.bare_flag(real) == ""
    assert worktree.ensure("topic", real) == (real.resolve(), "no-repo")


def test_ensure_refuses_bare_flagged_checkout(prepo, capsys):
    git(prepo, "config", "core.bare", "true")
    with pytest.raises(worktree.BareCheckout) as ex:
        worktree.ensure("topic", prepo)
    assert "core.bare=true" in str(ex.value) and "config core.bare false" in str(ex.value)
    assert worktree.main(["ensure", "topic", "--repo", str(prepo)]) == 2
    assert "worktree: " in capsys.readouterr().err


def test_linked_worktree_of_bare_flagged_main_still_works(prepo):
    wt = prepo / ".claude" / "worktrees" / "lw"
    git(prepo, "worktree", "add", "-q", "-b", "lw", str(wt))
    git(prepo, "config", "core.bare", "true")
    assert worktree.bare_flag(wt) == "" and worktree.ensure("topic", wt) == (wt.resolve(), "linked")


# ---- a fresh worktree names the ignored files it lacks; Wave 0 bootstraps from the lockfile (#141) ----
MISSING_LINE = "worktree: ignored in the main checkout, missing here: "
LOCKFILES = [("uv.lock", "uv sync"), ("package-lock.json", "npm ci"), ("pnpm-lock.yaml", "pnpm install --frozen-lockfile"),
             ("bun.lock", "bun install --frozen-lockfile"), ("bun.lockb", "bun install --frozen-lockfile"),
             ("yarn.lock", "yarn install --frozen-lockfile")]


def ignore(repo_, *patterns):
    (repo_ / ".gitignore").write_text("".join(p + "\n" for p in patterns), encoding="utf-8")
    git(repo_, "add", ".gitignore")
    git(repo_, "commit", "-q", "-m", "ignore")


def test_ensure_names_missing_ignored(wrepo):
    ignore(wrepo, ".env", ".venv/")
    (wrepo / ".env").write_text("SECRET=1\n")
    (wrepo / ".venv").mkdir()
    (wrepo / ".venv" / "pyvenv.cfg").write_text("home\n")
    r = wcli("ensure", "x", "--repo", wrepo)
    assert r.returncode == 0, r.stderr
    assert MISSING_LINE + ".env, .venv/" in r.stderr.splitlines()
    wt = wrepo / ".claude/worktrees/superlite-x"
    assert r.stdout.splitlines() == [wt.as_posix()]
    assert not (wt / ".env").exists() and not (wt / ".venv").exists() and (wrepo / ".env").read_text() == "SECRET=1\n"
    assert "ignored in the main checkout" not in wcli("ensure", "x", "--repo", wrepo).stderr


def test_missing_ignored_skips_internal(wrepo):
    ignore(wrepo, ".superlite/", ".claude/", "__pycache__/", ".env", "have.cfg", "src/local.cfg")
    for d in (".superlite", "__pycache__"):
        (wrepo / d).mkdir()
        (wrepo / d / "x").write_text("x")
    (wrepo / ".claude").mkdir(exist_ok=True)
    (wrepo / ".claude" / "settings.local.json").write_text("{}")
    for f in (".env", "have.cfg", "src/local.cfg"):
        (wrepo / f).write_text("a")
    wt, _ = worktree.ensure("x", wrepo)
    (wt / "have.cfg").write_text("b")
    assert worktree.missing_ignored(wrepo, wt) == [".env"]


def test_missing_ignored_over_ten_says_how_many_more(wrepo):
    names = [f"f{i:02d}.env" for i in range(13)]
    ignore(wrepo, "*.env")
    for n in names:
        (wrepo / n).write_text("a")
    wt, _ = worktree.ensure("x", wrepo)
    assert worktree.missing_ignored(wrepo, wt) == names
    line = next(ln for ln in wcli("ensure", "y", "--repo", wrepo).stderr.splitlines() if ln.startswith(MISSING_LINE))
    assert line == MISSING_LINE + ", ".join(names[:10]) + " (+3 more)"


def test_no_line_when_nothing_missing(wrepo):
    r = wcli("ensure", "x", "--repo", wrepo)
    assert r.returncode == 0 and r.stderr.strip() == "", r.stderr
    assert worktree.missing_ignored(wrepo, wrepo / ".claude/worktrees/superlite-x") == []


def test_missing_ignored_skips_ds_store_and_nested_paths(wrepo):
    ignore(wrepo, ".DS_Store", "build/out.log", ".env")
    (wrepo / ".DS_Store").write_text("x")
    (wrepo / "build").mkdir()
    (wrepo / "build" / "keep.txt").write_text("x")
    git(wrepo, "add", "-f", "build/keep.txt")
    git(wrepo, "commit", "-q", "-m", "tracked")
    (wrepo / "build" / "out.log").write_text("x")
    (wrepo / ".env").write_text("K=1\n")
    wt, _ = worktree.ensure("x", wrepo)
    assert worktree.missing_ignored(wrepo, wt) == [".env"]


def test_bootstrap_command_per_lockfile(wrepo):
    wt, _ = worktree.ensure("x", wrepo)
    assert worktree.is_linked(wt) and wave0.bootstrap_command(wt) is None
    for lock, cmd in LOCKFILES:
        (wt / lock).write_text("")
        assert wave0.bootstrap_command(wt) == cmd, lock
        (wt / lock).unlink()
        (wrepo / lock).write_text("")
        assert wave0.bootstrap_command(wrepo) is None, lock
        (wrepo / lock).unlink()
    for first, second, cmd in [("uv.lock", "yarn.lock", "uv sync"), ("package-lock.json", "pnpm-lock.yaml", "npm ci"),
                               ("pnpm-lock.yaml", "bun.lockb", "pnpm install --frozen-lockfile"),
                               ("bun.lock", "yarn.lock", "bun install --frozen-lockfile")]:
        (wt / second).write_text("")
        (wt / first).write_text("")
        assert wave0.bootstrap_command(wt) == cmd, (first, second)
        (wt / first).unlink()
        (wt / second).unlink()


def brief_of(root):
    wave0.write_brief(str(wave0_plan(root, "**Tech stack:** Python 3.12; pytest", "pytest", PY)))
    return (root / ".superlite" / "briefs" / "wave0.md").read_text(encoding="utf-8")


def test_wave0_brief_bootstrap_step(wrepo):
    wt, _ = worktree.ensure("x", wrepo)
    assert "Bootstrap:" not in brief_of(wt)
    (wt / "package-lock.json").write_text("{}")
    (wrepo / "package-lock.json").write_text("{}")
    b = brief_of(wt)
    assert "Bootstrap: run `npm ci` in the worktree before anything else (lockfile package-lock.json).\n" in b
    assert b.index("Bootstrap:") < b.index("## Global constraints")
    assert "Bootstrap:" not in brief_of(wrepo)


# ---- ensure --dir NAME names the folder, case kept (#502) ----
def test_dir_keeps_case_takes_branch_and_is_reused(prepo):
    path, state = worktree.ensure("KEY-1632 some topic", prepo, folder="KEY-1632-topic")
    assert state == "created" and path.name == "KEY-1632-topic" and path.parent.name == "worktrees" and path.parent.parent.name == ".claude"
    assert wbranch(path) == "superlite/key-1632-some-topic"
    path, _ = worktree.ensure("x", prepo, branch="feat/KEY-1-slug", folder="KEY-1-slug")
    assert path.name == "KEY-1-slug" and wbranch(path) == "feat/KEY-1-slug"
    first, _ = worktree.ensure("x", prepo, folder="Run-A")
    assert worktree.ensure("x", prepo, folder="Run-A") == (first, "exists")


@pytest.mark.parametrize("bad", ["../x", "a/b", ".hidden", "", "x" * 81])
def test_dir_rejects_bad_names(prepo, bad, capsys):
    assert worktree.main(["ensure", "t", "--repo", str(prepo), "--dir", bad]) == 2
    assert f"worktree: invalid folder name: {bad}" in capsys.readouterr().err


# ---- ensure records its worktree as worktree.json in the session's state folder (#1573) ----
def sl_ensure(topic, cwd, state=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SUPERLITE_", "CLAUDE_"))}
    if state is not None:
        env["SUPERLITE_STATE_DIR"] = str(state)
    return subprocess.run(["bash", str(SL), "worktree", "ensure", topic], capture_output=True, text=True, encoding="utf-8", cwd=cwd, env=env)


@pytest.fixture
def sess(tmp_path):
    sd = tmp_path / "s" / ".superlite"
    sd.mkdir(parents=True)
    return sd


def link_of(sd):
    return json.loads((sd / "worktree.json").read_text())


def fresh(at):
    return abs(at - time.time()) < 120


def test_ensure_from_main_writes_and_rewrites_link(prepo, sess):
    r = sl_ensure("foo", prepo, sess)
    assert r.returncode == 0, r.stderr
    data = link_of(sess)
    assert set(data) == {"path", "at"} and data["path"] == r.stdout.splitlines()[-1]
    assert isinstance(data["at"], int) and fresh(data["at"])
    r = sl_ensure("bar", prepo, sess)
    assert link_of(sess)["path"] == r.stdout.splitlines()[-1] and r.stdout.splitlines()[-1].endswith("superlite-bar")


def test_ensure_inside_worktree_links_its_own_folder(prepo):
    p = Path(sl_ensure("foo", prepo, prepo.parent / "none").stdout.splitlines()[-1])
    r = sl_ensure("foo", p)
    assert r.returncode == 0, r.stderr
    assert json.loads((p / ".superlite" / "worktree.json").read_text())["path"] == p.as_posix()


def test_repeat_ensure_keeps_at(prepo, sess):
    p = sl_ensure("foo", prepo, sess).stdout.splitlines()[-1]
    (sess / "worktree.json").write_text(json.dumps({"path": p, "at": 1000}) + "\n")
    assert sl_ensure("foo", prepo, sess).stdout.splitlines()[-1] == p
    assert link_of(sess) == {"path": p, "at": 1000}
    q = sl_ensure("bar", prepo, sess).stdout.splitlines()[-1]
    assert link_of(sess)["path"] == q and fresh(link_of(sess)["at"])


def test_recreated_worktree_gets_fresh_at(prepo, sess):
    p = sl_ensure("foo", prepo, sess).stdout.splitlines()[-1]
    (sess / "worktree.json").write_text(json.dumps({"path": p, "at": 1000}) + "\n")
    shutil.rmtree(p)
    r = sl_ensure("foo", prepo, sess)
    assert r.returncode == 0 and r.stdout.splitlines()[-1] == p, r.stderr
    assert link_of(sess)["path"] == p and fresh(link_of(sess)["at"])


def test_failed_replace_keeps_previous_link(prepo, sess, monkeypatch, capsys):
    old = '{"path": "/old", "at": 5}\n'
    (sess / "worktree.json").write_text(old)

    def boom(*a, **k):
        raise OSError("no")
    monkeypatch.setattr(jsonfile.os, "replace", boom)
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(sess))
    assert worktree.main(["ensure", "foo", "--repo", str(prepo)]) == 0
    assert capsys.readouterr().out.splitlines()[-1].endswith("superlite-foo")
    assert (sess / "worktree.json").read_text() == old and not list(sess.glob(".worktree.json.*.tmp"))


def test_task_tree_ensure_leaves_link(prepo, sess):
    sl_ensure("foo", prepo, sess)
    before = (sess / "worktree.json").read_bytes()
    tree = prepo / ".superlite" / "trees" / "t1"
    git(prepo, "worktree", "add", "-q", "-b", "t1", str(tree))
    r = sl_ensure("zzz", tree, sess)
    assert r.returncode == 0 and (sess / "worktree.json").read_bytes() == before, r.stderr


def test_refused_state_folder_keeps_ensure_output(prepo, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(core_state, "PLUGIN_SKILLS", tmp_path / "plugin" / "skills")
    monkeypatch.chdir(tmp_path)  # ensure records worktree.json in ./.superlite; never the repo's (#1961)
    for v in list(os.environ):
        if v.startswith(("SUPERLITE_", "CLAUDE_")):
            monkeypatch.delenv(v)
    argv = ["ensure", "foo", "--repo", str(prepo)]
    assert worktree.main(argv) == 0
    base = capsys.readouterr()
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(tmp_path / "plugin" / "skills" / "x" / ".superlite"))
    assert worktree.main(argv) == 0
    got = capsys.readouterr()
    assert got.out.splitlines()[-1] == base.out.splitlines()[-1] and got.err == base.err


def test_missing_or_unwritable_state_folder_writes_nothing(prepo, tmp_path, sess):
    none = tmp_path / "none" / ".superlite"
    r = sl_ensure("foo", prepo, none)
    assert r.returncode == 0 and not none.exists(), r.stderr
    if os.geteuid() == 0:
        pytest.skip("root ignores file modes")
    bad = tmp_path / "b" / ".superlite"
    bad.mkdir(parents=True)
    bad.chmod(0o500)
    try:
        r = sl_ensure("baz", prepo, bad)
    finally:
        bad.chmod(0o700)
    assert r.returncode == 0 and r.stdout.splitlines()[-1].endswith("superlite-baz")
    assert "Traceback" not in r.stderr and not (bad / "worktree.json").exists()


def test_no_repo_writes_no_link(tmp_path, sess):
    plain = tmp_path / "plain"
    plain.mkdir()
    r = sl_ensure("foo", plain, sess)
    assert r.returncode == 0 and not (sess / "worktree.json").exists(), r.stderr


# ---- other_checkout names the run's checkout when its state folder lies in another checkout (#1508) ----
@pytest.fixture
def pair_repo(tmp_path):
    main = winit(tmp_path.resolve() / "main")
    wt = main / ".claude" / "worktrees" / "b1"
    git(main, "worktree", "add", "-q", "-b", "b1", str(wt))
    (main / ".superlite").mkdir()
    (wt / ".superlite").mkdir()
    return main, wt


def sd_env(p):
    return {"SUPERLITE_STATE_DIR": str(p / ".superlite")}


def test_other_checkout_pairs(pair_repo):
    main, wt = pair_repo
    oc = worktree.other_checkout
    assert oc(main, None, sd_env(wt)) == wt.resolve()
    assert oc(wt, None, sd_env(wt)) is None
    assert oc(wt, str(main / ".superlite"), sd_env(wt)) == main.resolve()
    assert oc(main, str(main / ".superlite"), sd_env(wt)) == wt.resolve()
    assert oc(main, str(wt / ".superlite"), sd_env(main)) == wt.resolve()
    assert oc(main, None, {}) is None and oc(main, None, {"SUPERLITE_STATE_DIR": ""}) is None
    plan = wt / "docs" / "plan.md"
    plan.parent.mkdir()
    plan.write_text("# plan\n")
    assert oc(main, str(plan), {}) == wt.resolve()


def test_other_checkout_relative_plan_resolves_against_root(pair_repo, monkeypatch):
    main, wt = pair_repo
    monkeypatch.chdir(wt)
    monkeypatch.setenv("PWD", str(wt))
    assert worktree.other_checkout(main, ".superlite", sd_env(main)) is None


def test_other_checkout_other_repository_none(pair_repo, tmp_path):
    main, _ = pair_repo
    other = winit(tmp_path.resolve() / "other")
    (other / ".superlite").mkdir()
    assert worktree.other_checkout(main, None, sd_env(other)) is None


def test_other_checkout_tree_below_superlite_never_compared(pair_repo):
    _, wt = pair_repo
    tree = wt / ".superlite" / "trees" / "T1"
    git(wt, "worktree", "add", "-q", "--detach", str(tree))
    assert worktree.other_checkout(tree, None, sd_env(wt)) is None
    mutant = wt / ".superlite" / "mutate" / "M"
    git(wt, "worktree", "add", "-q", "--detach", str(mutant))
    (mutant / ".superlite").mkdir()
    assert worktree.other_checkout(wt, None, sd_env(mutant)) is None


def test_other_checkout_symlinked_paths_compare_resolved(pair_repo, tmp_path):
    main, wt = pair_repo
    link = tmp_path / "link"
    link.symlink_to(wt)
    real = worktree.other_checkout(main, None, sd_env(wt))
    assert worktree.other_checkout(main, None, sd_env(link)) == real == wt.resolve()
    assert worktree.other_checkout(wt, None, sd_env(link)) is None


# ---- worktree.main accepts and ignores --plan P anywhere; --branch NAME (#336) ----
BR = "feat/KEY-1-slug"


@pytest.fixture
def twt(prepo):
    return prepo / ".claude" / "worktrees" / "superlite-topic"


@pytest.fixture
def bwt(prepo):
    return prepo / ".claude" / "worktrees" / "superlite-feat-key-1-slug"


def last_out(capsys):
    return capsys.readouterr().out.strip().splitlines()[-1]


def no_branch(repo_, ref):
    return subprocess.run(["git", "-C", str(repo_), "show-ref", "--verify", "-q", ref]).returncode != 0


@pytest.mark.parametrize("argv", [["ensure", "topic", "--repo", "{r}", "--plan", ".superlite"],
                                  ["--plan", ".superlite", "ensure", "topic", "--repo", "{r}"],
                                  ["ensure", "--plan=/elsewhere/.superlite", "topic", "--repo", "{r}"]])
def test_ensure_accepts_plan_anywhere(argv, prepo, twt, capsys):
    assert worktree.main([a.format(r=prepo) for a in argv]) == 0
    assert last_out(capsys) == twt.as_posix() and wbranch(twt) == "superlite/topic"
    assert [p.name for p in twt.parent.iterdir()] == ["superlite-topic"]


def test_ensure_with_plan_inside_linked_worktree(prepo, twt, capsys):
    assert worktree.main(["ensure", "topic", "--repo", str(prepo)]) == 0
    capsys.readouterr()
    assert worktree.main(["ensure", "other", "--repo", str(twt), "--plan", ".superlite"]) == 0
    assert capsys.readouterr().out == twt.as_posix() + "\n"


@pytest.mark.parametrize("argv", [["ensure", "topic", "--repo", "{r}", "--plan"], ["ensure", "topic", "--plan", "--repo", "{r}"]])
def test_valueless_plan_is_usage_error_and_creates_nothing(argv, prepo, twt, capsys):
    assert worktree.main([a.format(r=prepo) for a in argv]) == 2
    assert capsys.readouterr().err == WT_USAGE
    assert not twt.exists() and wcount(prepo) == 1


def test_inplace_accepts_plan(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert worktree.main(["inplace", "--reason", "r", "--plan", ".superlite"]) == 0
    assert "no inline flow is marked here" in capsys.readouterr().err


@pytest.mark.parametrize("argv, want", [(["--help"], "--plan P (anywhere): accepted and ignored"), (["ensure", "--help"], "--branch NAME")])
def test_help_names_plan_and_branch(argv, want, capsys):
    with pytest.raises(SystemExit) as ex:
        worktree.main(argv)
    assert ex.value.code == 0 and want in capsys.readouterr().out


@pytest.mark.parametrize("extra, want", [([], "twt"), (["--branch", BR], "bwt")])
def test_sl_worktree_ensure_with_plan(prepo, twt, bwt, extra, want):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    r = subprocess.run(["bash", str(SL), "worktree", "ensure", "topic", *extra, "--plan", ".superlite"],
                       cwd=prepo, capture_output=True, text=True, env=env)
    assert r.returncode == 0 and "unrecognized arguments" not in r.stderr, r.stderr
    assert r.stdout.strip().splitlines()[-1] == {"twt": twt, "bwt": bwt}[want].as_posix()


def test_branch_names_branch_and_folder_and_is_found_again(prepo, bwt, capsys):
    args = ["ensure", "topic", "--repo", str(prepo), "--branch", BR]
    assert worktree.main(args) == 0
    assert last_out(capsys) == bwt.as_posix() and wbranch(bwt) == BR
    assert no_branch(prepo, "refs/heads/superlite/topic") and wbranch(prepo) == "main"
    assert ".claude/worktrees/" in exclude_lines(prepo)
    assert worktree.main(args) == 0
    assert last_out(capsys) == bwt.as_posix() and wcount(prepo) == 2


def test_branch_reuses_existing_branch(prepo, capsys):
    git(prepo, "branch", "feat/KEY-2-x")
    (prepo / "b.txt").write_text("two\n")
    git(prepo, "add", ".")
    git(prepo, "commit", "-q", "-m", "second")
    assert worktree.main(["ensure", "t", "--repo", str(prepo), "--branch", "feat/KEY-2-x"]) == 0
    p = Path(last_out(capsys))
    assert p.name == "superlite-feat-key-2-x"
    assert git(p, "rev-parse", "HEAD") == git(prepo, "rev-parse", "feat/KEY-2-x") != git(prepo, "rev-parse", "main")


@pytest.mark.parametrize("tail,name", [(["--branch", "a..b"], "a..b"), (["--branch=-x"], "-x"), (["--branch", "HEAD"], "HEAD"),
                                       (["--branch", ""], ""), (["--branch", "@{-1}"], "@{-1}")])
def test_invalid_branch_is_exit_2(tail, name, prepo, capsys):
    assert worktree.main(["ensure", "topic", "--repo", str(prepo), *tail]) == 2
    c = capsys.readouterr()
    assert c.err == f"worktree: invalid branch name: {name}\n" and c.out == ""
    assert not (prepo / ".claude").exists() and wcount(prepo) == 1


def test_branch_slug_collision_refused(prepo, capsys):
    assert worktree.main(["ensure", "t", "--repo", str(prepo), "--branch", "feat/KEY-1"]) == 0
    capsys.readouterr()
    assert worktree.main(["ensure", "t", "--repo", str(prepo), "--branch", "feat-KEY-1"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("worktree: ") and "is a worktree on feat/KEY-1, not feat-KEY-1" in err
    assert no_branch(prepo, "refs/heads/feat-KEY-1")


def test_branch_inside_linked_worktree(prepo, twt, capsys):
    assert worktree.main(["ensure", "topic", "--repo", str(prepo)]) == 0
    capsys.readouterr()
    assert worktree.main(["ensure", "x", "--repo", str(twt), "--branch", "feat/other"]) == 0
    c = capsys.readouterr()
    assert c.out == twt.as_posix() + "\n"
    assert c.err == "worktree: linked worktree is on superlite/topic, not feat/other; --branch ignored\n"
    assert worktree.main(["ensure", "x", "--repo", str(twt), "--branch", "superlite/topic"]) == 0
    c = capsys.readouterr()
    assert c.out == twt.as_posix() + "\n" and c.err == ""


def test_branch_checked_out_elsewhere_is_exit_1(prepo, capsys):
    assert worktree.main(["ensure", "t", "--repo", str(prepo), "--branch", "main"]) == 1
    assert capsys.readouterr().err.startswith("worktree: git worktree add failed:")


def test_long_branch_folder_is_cut(prepo, capsys):
    long = "feat/" + "a" * 60
    assert worktree.main(["ensure", "t", "--repo", str(prepo), "--branch", long]) == 0
    p = Path(last_out(capsys))
    assert p.name == "superlite-feat-" + "a" * 35 and wbranch(p) == long


def test_ensure_default_branch_none(prepo, twt):
    assert worktree.ensure("topic", prepo) == (twt, "created") and wbranch(twt) == "superlite/topic"


# ---- worktree scratch builds the start SHA in a removed scratch tree (#816) ----
def scommit(repo_, text, msg):
    (repo_ / "v").write_text(text)
    git(repo_, "add", "v")
    git(repo_, "commit", "-q", "-m", msg)
    return git(repo_, "rev-parse", "HEAD")


@pytest.fixture
def scr_repo(tmp_path):
    r = winit(tmp_path.resolve() / "repo", commit=False)
    a = scommit(r, "1\n", "A")
    (r / ".superlite").mkdir()
    (r / ".superlite" / "checkpoints.json").write_text(json.dumps({"base": a}))
    with (r / ".git" / "info" / "exclude").open("a") as f:
        f.write(".superlite/\n")
    scommit(r, "2\n", "B")
    return r


def start_sha(repo_):
    return git(repo_, "rev-parse", "HEAD~1")


def scratch_env():
    return {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def scratch_run(cwd, *args, **kw):
    return subprocess.run([sys.executable, str(ENTRY), WORKTREE, *args], cwd=str(cwd), capture_output=True, text=True, env=scratch_env(), **kw)


def scratch_popen(repo_, cmd, **kw):
    return subprocess.Popen([sys.executable, str(ENTRY), WORKTREE, "scratch", "--", cmd], cwd=str(repo_), env=scratch_env(), **kw)


def scratch_dirs(repo_):
    d = repo_ / ".superlite" / "trees"
    return sorted(p.name for p in d.glob("scratch-*") if p.is_dir()) if d.exists() else []


def wait_pid(repo_):
    pidf = repo_ / "pid"
    end = time.monotonic() + 10
    while time.monotonic() < end and not (pidf.exists() and pidf.read_text().strip()):
        time.sleep(0.05)
    assert pidf.exists()
    return int(pidf.read_text().strip())


def _dead(pid, secs=5):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


def _kill(pid):
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def test_scratch_command_examples():
    sc = worktree.scratch_command
    assert sc("xcodebuild -scheme App build", "/w/.superlite/trees/scratch-7", "/w/.build/SourcePackages") == (
        "xcodebuild -derivedDataPath /w/.superlite/trees/scratch-7/.build/DerivedData -clonedSourcePackagesDirPath /w/.build/SourcePackages -scheme App build")
    assert sc("make build", "/w/t", "/w/p") == "make build"
    out = sc("xcodebuild -scheme App -clonedSourcePackagesDirPath X build", "/w/t", "/w/p")
    assert "-clonedSourcePackagesDirPath X" in out and out.count("-clonedSourcePackagesDirPath") == 1 and "-derivedDataPath /w/t/.build/DerivedData" in out
    assert sc("xcodebuild -version", "/w/t", "/w/p") == "xcodebuild -version"
    out = sc("xcodebuild -xctestrun r.xctestrun test-without-building", "/w/t", "/w/p")
    assert "-clonedSourcePackagesDirPath" not in out and "-derivedDataPath" in out
    out = sc("xcodebuild -scheme A build && xcodebuild -scheme B build", "/w/t", "/w/p")
    assert out.count("-clonedSourcePackagesDirPath /w/p") == 2 and out.count("-derivedDataPath") == 2
    assert "'/w x/.build/SourcePackages'" in sc("xcodebuild -scheme A build", "/w/t", "/w x/.build/SourcePackages")


def test_scratch_runs_at_start_sha(scr_repo):
    a = start_sha(scr_repo)
    cmd = 'cat v > "$SUPERLITE_RUN_ROOT/seen"; git rev-parse HEAD >> "$SUPERLITE_RUN_ROOT/seen"; pwd -P >> "$SUPERLITE_RUN_ROOT/seen"'
    r = scratch_run(scr_repo, "scratch", "--", cmd)
    assert r.returncode == 0, r.stderr
    seen = (scr_repo / "seen").read_text().split("\n")
    assert seen[0] == "1" and seen[1] == a and seen[2].startswith(str(scr_repo / ".superlite" / "trees" / "scratch-"))
    assert "worktree: scratch tree " in r.stderr and "worktree: scratch tree removed" in r.stderr
    assert f" at {a[:12]} (start SHA); shared packages {scr_repo}/.build/SourcePackages" in r.stderr
    assert scratch_dirs(scr_repo) == [] and wcount(scr_repo) == 1
    b = git(scr_repo, "rev-parse", "HEAD")
    r = scratch_run(scr_repo, "scratch", "--rev", "HEAD", "--", cmd)
    seen = (scr_repo / "seen").read_text().split("\n")
    assert seen[0] == "2" and seen[1] == b and " (--rev HEAD)" in r.stderr


def test_scratch_without_checkpoints_uses_merge_base(scr_repo):
    a = start_sha(scr_repo)
    (scr_repo / ".superlite" / "checkpoints.json").unlink()
    git(scr_repo, "branch", "feat", "main")
    git(scr_repo, "reset", "-q", "--hard", a)
    git(scr_repo, "checkout", "-q", "-b", "feat2")
    scommit(scr_repo, "3\n", "C")
    r = scratch_run(scr_repo, "scratch", "--", 'cat v > "$SUPERLITE_RUN_ROOT/seen"')
    assert r.returncode == 0 and (scr_repo / "seen").read_text() == "1\n", r.stderr


def test_scratch_exit_code_and_removal(scr_repo):
    r = scratch_run(scr_repo, "scratch", "--", "exit 3")
    assert r.returncode == 3 and scratch_dirs(scr_repo) == []
    r = scratch_run(scr_repo, "scratch", "--", "kill -TERM $$")
    assert r.returncode == 143 and scratch_dirs(scr_repo) == []


@pytest.mark.parametrize("args", [["scratch"], ["scratch", "--"], ["scratch", "--rev", "HEAD"]])
def test_scratch_needs_command(scr_repo, args):
    r = scratch_run(scr_repo, *args)
    assert r.returncode == 2 and r.stderr == SCRATCH_USAGE and not (scr_repo / ".superlite" / "trees").exists()


def test_scratch_plan_only_before_dashdash(scr_repo):
    r = scratch_run(scr_repo, "--plan", ".superlite", "scratch", "--", "printf", "%s ", "--plan", "keep")
    assert r.returncode == 0 and r.stdout == "--plan keep ", r.stderr


def test_scratch_bad_rev_and_not_a_repo(scr_repo, tmp_path):
    r = scratch_run(scr_repo, "scratch", "--rev", "nope", "--", "true")
    assert r.returncode == 2 and "worktree: scratch: unknown revision nope" in r.stderr.splitlines() and scratch_dirs(scr_repo) == []
    assert worktree.scratch_rev(str(scr_repo), "nope") == ("", "unknown revision nope")
    assert worktree.scratch_rev(str(scr_repo)) == (start_sha(scr_repo), "start SHA")
    d = tmp_path / "empty"
    d.mkdir()
    r = scratch_run(d, "scratch", "--", "true")
    assert r.returncode == 2 and r.stderr.strip() == "worktree: scratch needs a git repository with a commit"


def test_scratch_env_and_packages(scr_repo):
    (scr_repo / ".env").write_text("x")
    with (scr_repo / ".git" / "info" / "exclude").open("a") as f:
        f.write(".env\n")
    r = scratch_run(scr_repo, "scratch", "--", 'env > "$SUPERLITE_RUN_ROOT/env"; pwd -P > "$SUPERLITE_RUN_ROOT/cwd"')
    assert r.returncode == 0, r.stderr
    env = dict(ln.split("=", 1) for ln in (scr_repo / "env").read_text().splitlines() if "=" in ln)
    tree = (scr_repo / "cwd").read_text().strip()
    assert env["SUPERLITE_SCRATCH_TREE"] == tree and env["SUPERLITE_RUN_ROOT"] == str(scr_repo)
    assert env["SUPERLITE_SCRATCH_SHA"] == start_sha(scr_repo)
    assert env["SUPERLITE_DERIVED_DATA_PATH"] == f"{tree}/.build/DerivedData"
    assert env["SUPERLITE_SOURCE_PACKAGES"] == f"{scr_repo}/.build/SourcePackages"
    assert (scr_repo / ".build" / "SourcePackages").is_dir()
    assert subprocess.run(["git", "-C", str(scr_repo), "check-ignore", "-q", ".build/x"], env=scratch_env()).returncode == 0
    scratch_run(scr_repo, "scratch", "--", "true")
    assert exclude_lines(scr_repo).count(".build/") == 1
    assert "worktree: ignored in the main checkout, missing here: .env" in r.stderr


def test_scratch_drops_stale_trees(scr_repo):
    a = start_sha(scr_repo)
    trees.prepare_at(scr_repo, "scratch-999999", a)
    trees.prepare_at(scr_repo, "scratch-1", a)
    marker = scr_repo / ".superlite" / "trees" / f"scratch-1.busy.{os.getpid()}"
    marker.write_text("")
    try:
        r = scratch_run(scr_repo, "scratch", "--", "true")
        assert r.returncode == 0, r.stderr
        assert "worktree: removed stale scratch tree scratch-999999" in r.stderr.splitlines()
        assert scratch_dirs(scr_repo) == ["scratch-1"]
    finally:
        marker.unlink(missing_ok=True)


@pytest.mark.skipif(os.name != "posix", reason="process groups")
def test_scratch_sigterm_removes_tree_promptly(scr_repo):
    p = scratch_popen(scr_repo, 'echo $$ > "$SUPERLITE_RUN_ROOT/pid"; exec sleep 30', stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    child = wait_pid(scr_repo)
    time.sleep(0.5)
    start = time.monotonic()
    p.send_signal(signal.SIGTERM)
    assert p.wait(timeout=15) == 143
    assert time.monotonic() - start < 5
    p.communicate()
    assert scratch_dirs(scr_repo) == [] and _dead(child)


@pytest.mark.skipif(os.name != "posix", reason="process groups")
@pytest.mark.parametrize("sig, traps", [(signal.SIGTERM, "TERM HUP"), (signal.SIGINT, "TERM HUP INT")])
def test_scratch_second_signal_still_kills_group(scr_repo, sig, traps):
    p = scratch_popen(scr_repo, f'trap "" {traps}; echo $$ > "$SUPERLITE_RUN_ROOT/pid"; while :; do sleep 1; done',
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    child = wait_pid(scr_repo)
    p.send_signal(sig)
    time.sleep(1)
    p.send_signal(sig)
    p.wait(timeout=20)
    try:
        assert _dead(child) and scratch_dirs(scr_repo) == []
    finally:
        _kill(child)


@pytest.mark.skipif(os.name != "posix", reason="process groups")
def test_scratch_background_member_stopped_after_normal_exit(scr_repo):
    r = scratch_run(scr_repo, "scratch", "--", 'sleep 30 >/dev/null 2>&1 & echo $! > "$SUPERLITE_RUN_ROOT/bg"; exit 0')
    assert r.returncode == 0
    bg = int((scr_repo / "bg").read_text().strip())
    try:
        assert _dead(bg)
    finally:
        _kill(bg)


# --- from test_autocommit_record_1856.py ----------------------------------------------------------------------
# #1856: parallel `autocommit.record` calls keep every checkpoint, and `apply` with none names the next step.
SRC = Path(__file__).resolve().parents[2] / "src"  # the superlite package, for the child processes

# the caller's run binding stays out: the temp repo's own `.superlite` is the run folder
RUN_VARS = ("SUPERLITE_STATE_DIR", "SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_PROJECT_DIR")
OWN_ENV = {k: v for k, v in ENV.items() if k not in RUN_VARS}

# prints "ready", then records once the parent writes a line: all six start together
CHILD = f"""import sys
sys.path.insert(0, {str(SRC)!r})
from superlite.cli import wire_hooks
wire_hooks()
from superlite.gitops import autocommit
i = sys.argv[1]
print("ready", flush=True)
sys.stdin.readline()
autocommit.record("T" + i, "t" + i, ["src/f" + i + ".py"], "plan.md")
"""

# a record that raises inside the lock, then a second one in the same process: a held lock would block it
FAILING = f"""import sys
sys.path.insert(0, {str(SRC)!r})
from superlite.cli import wire_hooks
wire_hooks()
from superlite.gitops import autocommit
real = autocommit.stage
def boom(*a):
    raise RuntimeError("boom")
autocommit.stage = boom
try:
    autocommit.record("T1", "t1", ["src/f1.py"], "plan.md")
except RuntimeError:
    pass
autocommit.stage = real
autocommit.record("T1", "t1", ["src/f1.py"], "plan.md")
"""


def plan_text(owns):
    return "# P\n\n" + "".join(f"### T{i} t{i}\n**Owns:** {path}\n\n" for i, path in enumerate(owns, 1))


def lock_path(repo):
    return repo / git(repo, "rev-parse", "--git-path", "superlite-checkpoints.lock")


def state(repo):
    return json.loads((repo / ".superlite" / "checkpoints.json").read_text(encoding="utf-8"))


def test_parallel_records_keep_every_entry_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(f"src/f{i}.py" for i in range(1, 7)))
    for i in range(1, 7):
        write(repo, f"src/f{i}.py", f"x = {i}\n")
    procs = [subprocess.Popen([sys.executable, "-c", CHILD, str(i)], cwd=repo, env=ENV, text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
             for i in range(1, 7)]
    try:
        for p in procs:
            assert p.stdout.readline() == "ready\n"
        for p in procs:
            p.stdin.write("go\n")
            p.stdin.flush()
        for p in procs:
            _, err = p.communicate(timeout=60)
            assert p.returncode == 0, err
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
    entries = state(repo)["entries"]
    assert sorted(e["task"] for e in entries) == [f"T{i}" for i in range(1, 7)]
    for before, after in zip(entries, entries[1:]):
        assert git(repo, "rev-parse", f"{after['sha']}^") == before["sha"]
    last = entries[-1]["sha"]
    for i in range(1, 7):
        assert git(repo, "show", f"{last}:src/f{i}.py") == f"x = {i}"
    assert ".superlite" not in git(repo, "ls-tree", "-r", "--name-only", last)


def test_record_releases_the_lock_when_it_raises_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/f1.py"]))
    write(repo, "src/f1.py", "x = 1\n")
    r = subprocess.run([sys.executable, "-c", FAILING], cwd=repo, env=ENV, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert [e["task"] for e in state(repo)["entries"]] == ["T1"]
    assert lock_path(repo).is_file()
    assert not (repo / ".superlite" / "checkpoints.lock").exists()  # the lock stays out of `git status` (F-T2-3)


def test_apply_without_checkpoints_names_changed_tasks_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py", "src/b.py"]))
    write(repo, "src/b.py", "x = 1\n")
    r = run("autocommit", "apply", "--plan", "plan.md", cwd=repo, env=OWN_ENV)
    assert r.returncode == 1
    assert r.stderr == ("apply: no checkpoints recorded (nothing to commit); T2 has changed files and no checkpoint: "
                        "run sl commit_task T2 --plan plan.md first\n")


def test_apply_without_checkpoints_names_every_task_in_plan_order_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py", "src/b.py", "src/c.py", "src/d.py"]))
    write(repo, "src/d.py", "x = 1\n")
    write(repo, "src/b.py", "x = 1\n")
    (repo / "sub").mkdir()
    r = run("autocommit", "apply", "--plan", "../plan.md", cwd=repo / "sub", env=OWN_ENV)  # the plan path is relative to a subfolder
    assert r.returncode == 1
    assert r.stderr == ("apply: no checkpoints recorded (nothing to commit); T2, T4 have changed files and no checkpoint: "
                        "run sl commit_task T2 T4 --plan ../plan.md first\n")


def test_apply_without_checkpoints_clean_tree_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py", "src/b.py"]))
    r = run("autocommit", "apply", "--plan", "plan.md", cwd=repo, env=OWN_ENV)
    assert r.returncode == 1
    assert r.stderr == "apply: no checkpoints recorded (nothing to commit)\n"


def hint(task, plan):
    return (f"apply: no checkpoints recorded (nothing to commit); {task} has changed files and no checkpoint: "
            f"run sl commit_task {task} --plan {shlex.quote(str(plan))} first\n")


def test_apply_hint_quotes_a_plan_path_with_a_space_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "my plan.md", plan_text(["src/a.py", "src/b.py"]))
    write(repo, "src/b.py", "x = 1\n")
    r = run("autocommit", "apply", "--plan", "my plan.md", cwd=repo, env=OWN_ENV)
    assert r.returncode == 1
    assert r.stderr == hint("T2", "my plan.md")


def test_bare_apply_names_the_runs_unrecorded_task_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py", "src/b.py"]))
    write(repo, ".superlite/stable.json", json.dumps({"plan": "plan.md"}))
    write(repo, "src/b.py", "x = 1\n")
    r = run("autocommit", "apply", cwd=repo, env=OWN_ENV)
    assert r.returncode == 1
    assert r.stderr == hint("T2", repo.resolve() / "plan.md")


def test_apply_hint_counts_a_claimed_file_for_its_task_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py", "src/b.py"]))
    write(repo, ".superlite/progress.md", "# Progress ledger\n\n- Ruling: T2 also commits src/c.py - the task needs it\n")
    write(repo, "src/c.py", "x = 1\n")
    r = run("autocommit", "apply", "--plan", "plan.md", cwd=repo, env=OWN_ENV)
    assert r.returncode == 1
    assert r.stderr == hint("T2", "plan.md")


@pytest.mark.parametrize("command", [["apply", "--plan", "plan.md"], ["clean"]], ids=["apply", "clean"])
def test_apply_waits_for_checkpoint_lock_1856(tmp_path, command):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py"]))
    write(repo, "src/a.py", "x = 1\n")
    subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SRC)!r}); from superlite.cli import wire_hooks; wire_hooks(); from superlite.gitops import autocommit; "
                    'autocommit.record("T1", "t1", ["src/a.py"], "plan.md")'], cwd=repo, env=OWN_ENV, check=True, timeout=60)
    p = None
    try:
        with jsonfile.locked(lock_path(repo)):
            p = subprocess.Popen([sys.executable, str(ENTRY), "autocommit", *command], cwd=repo, env=OWN_ENV,
                                 text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            with pytest.raises(subprocess.TimeoutExpired):
                p.wait(timeout=1)
        _, err = p.communicate(timeout=60)
    finally:
        if p and p.poll() is None:
            p.kill()
    assert p.returncode == 0, err
    assert not (repo / ".superlite" / "checkpoints.json").exists()
    if command[0] == "apply":
        assert git(repo, "show", "HEAD:src/a.py") == "x = 1"


def test_apply_hint_ignores_a_nested_superlite_file_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["app/"]))
    write(repo, "app/.superlite/state.json", "{}\n")
    r = run("autocommit", "apply", "--plan", "plan.md", cwd=repo, env=OWN_ENV)
    assert r.returncode == 1
    assert r.stderr == "apply: no checkpoints recorded (nothing to commit)\n"


def test_apply_hint_reads_the_callers_plan_in_a_subfolder_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py", "src/b.py"]))
    write(repo, "sub/plan.md", plan_text(["src/b.py"]))
    write(repo, "src/b.py", "x = 1\n")
    r = run("autocommit", "apply", "--plan", "plan.md", cwd=repo / "sub", env=OWN_ENV)
    assert r.returncode == 1
    assert r.stderr == hint("T1", "plan.md")


def waits_for_the_lock(repo, command):
    """Run `autocommit command` while the state lock is held; it must not finish before the release."""
    p = None
    try:
        with jsonfile.locked(lock_path(repo)):
            p = subprocess.Popen([sys.executable, str(ENTRY), "autocommit", *command], cwd=repo, env=OWN_ENV,
                                 text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            with pytest.raises(subprocess.TimeoutExpired):
                p.wait(timeout=1)
        out, err = p.communicate(timeout=60)
    finally:
        if p and p.poll() is None:
            p.kill()
    return p.returncode, out, err


@pytest.mark.parametrize("command,code", [(["apply", "--plan", "plan.md"], 1), (["clean"], 0)], ids=["apply", "clean"])
def test_first_record_lock_holds_without_state_folder_1856(tmp_path, command, code):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py"]))
    assert not (repo / ".superlite").exists()
    returncode, _, err = waits_for_the_lock(repo, command)
    assert returncode == code, err


def test_status_waits_for_checkpoint_lock_1856(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plan.md", plan_text(["src/a.py"]))
    write(repo, "src/a.py", "x = 1\n")
    subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SRC)!r}); from superlite.cli import wire_hooks; wire_hooks(); from superlite.gitops import autocommit; "
                    'autocommit.record("T1", "t1", ["src/a.py"], "plan.md")'], cwd=repo, env=OWN_ENV, check=True, timeout=60)
    returncode, out, err = waits_for_the_lock(repo, ["status"])
    assert returncode == 0, err
    assert "checkpoints for run " in out
