"""worktree ensure records its worktree as worktree.json in the session's state folder (#1573)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
SL = SCRIPTS / "sl"
sys.path.insert(0, str(SCRIPTS))


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path):
    p = tmp_path.resolve() / "repo"
    p.mkdir()
    git(p, "init", "-q", "-b", "main")
    git(p, "config", "user.name", "t")
    git(p, "config", "user.email", "t@t")
    (p / "a.txt").write_text("one\n")
    git(p, "add", ".")
    git(p, "commit", "-q", "-m", "init")
    return p


def ensure(topic, cwd, state=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SUPERLITE_", "CLAUDE_"))}
    if state is not None:
        env["SUPERLITE_STATE_DIR"] = str(state)
    return subprocess.run(["bash", str(SL), "worktree", "ensure", topic], capture_output=True, text=True,
                          encoding="utf-8", cwd=cwd, env=env)


def test_ensure_from_main_writes_link_in_session_folder(repo, tmp_path):
    sd = tmp_path / "s" / ".superlite"
    sd.mkdir(parents=True)
    r = ensure("foo", repo, sd)
    assert r.returncode == 0, r.stderr
    p = r.stdout.splitlines()[-1]
    data = json.loads((sd / "worktree.json").read_text())
    assert set(data) == {"path", "at"}
    assert data["path"] == p
    assert isinstance(data["at"], int) and abs(data["at"] - time.time()) < 5


def test_ensure_again_rewrites_link(repo, tmp_path):
    sd = tmp_path / "s" / ".superlite"
    sd.mkdir(parents=True)
    ensure("foo", repo, sd)
    r = ensure("bar", repo, sd)
    assert json.loads((sd / "worktree.json").read_text())["path"] == r.stdout.splitlines()[-1]
    assert r.stdout.splitlines()[-1].endswith("superlite-bar")


def test_ensure_inside_worktree_writes_no_link(repo):
    p = Path(ensure("foo", repo, repo.parent / "none").stdout.splitlines()[-1])
    r = ensure("foo", p)
    assert r.returncode == 0, r.stderr
    assert not (p / ".superlite" / "worktree.json").exists()


def test_missing_state_folder_writes_nothing(repo, tmp_path):
    sd = tmp_path / "none" / ".superlite"
    r = ensure("foo", repo, sd)
    assert r.returncode == 0, r.stderr
    assert not sd.exists()


def test_unwritable_state_folder_keeps_ensure_output(repo, tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root ignores file modes")
    good = tmp_path / "g" / ".superlite"
    good.mkdir(parents=True)
    ok = ensure("foo", repo, good)
    bad = tmp_path / "b" / ".superlite"
    bad.mkdir(parents=True)
    bad.chmod(0o500)
    try:
        r = ensure("baz", repo, bad)
    finally:
        bad.chmod(0o700)
    assert r.returncode == ok.returncode == 0
    assert r.stdout.splitlines()[-1].endswith("superlite-baz")
    assert "Traceback" not in r.stderr
    assert not (bad / "worktree.json").exists()


def test_no_repo_writes_no_link(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    sd = tmp_path / "s" / ".superlite"
    sd.mkdir(parents=True)
    r = ensure("foo", plain, sd)
    assert r.returncode == 0, r.stderr
    assert not (sd / "worktree.json").exists()
