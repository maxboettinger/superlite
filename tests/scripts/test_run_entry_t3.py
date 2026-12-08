"""Run-entry refusals under the T3 child and unknown profiles (orchestrator set, worktree ensure, start_gate.check)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import start_gate  # noqa: E402

CHILD = ("superlite: this T3 thread is a delegated child; superlite runs start only in a top-level T3 thread. "
         "Do the brief yourself.")
UNKNOWN = ("superlite: this T3 thread's identity is unknown (the T3 check failed or has not run yet); "
           "send any message to retry it, or run /clear.")
SL = (SCRIPTS / "sl").as_posix()


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path):
    p = tmp_path.resolve() / "repo"
    p.mkdir()
    git(p, "init", "-q", "-b", "main")
    git(p, "config", "user.name", "t")
    git(p, "config", "user.email", "t@t")
    (p / "a.txt").write_text("x\n")
    (p / ".gitignore").write_text(".superlite/\n")
    git(p, "add", ".")
    git(p, "commit", "-q", "-m", "init")
    return p


@pytest.fixture
def envs(tmp_path, monkeypatch):
    for v in ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "CLAUDE_CODE_ENTRYPOINT", "T3CODE_THREAD_ID",
              "SUPERLITE_HARNESS", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))

    def make(harness):
        e = dict(os.environ)
        e["SUPERLITE_HARNESS"] = harness
        e["SUPERLITE_SESSION_ID"] = "sess-t9"
        return e
    return make


def run(script, args, cwd, env):
    return subprocess.run([sys.executable, str(SCRIPTS / script), *args], capture_output=True, text=True, cwd=cwd, env=env)


def test_orchestrator_set_refused_child(repo, envs, tmp_path):
    r = run("orchestrator.py", ["set", "ai"], repo, envs("t3-child"))
    assert r.returncode == 2
    assert CHILD in r.stderr
    assert not (repo / ".superlite" / "orchestrator.json").exists()
    assert not (tmp_path / "home" / "sessions").exists() and not list((repo / ".superlite").glob("session*"))


def test_orchestrator_set_refused_unknown(repo, envs):
    r = run("orchestrator.py", ["set", "ai"], repo, envs("t3-unknown"))
    assert r.returncode == 2
    assert UNKNOWN in r.stderr
    assert not (repo / ".superlite" / "orchestrator.json").exists()


def test_orchestrator_set_t3_works(repo, envs):
    r = run("orchestrator.py", ["set", "ai"], repo, envs("t3"))
    assert r.returncode == 0, r.stderr
    assert (repo / ".superlite" / "orchestrator.json").exists()


def test_orchestrator_status_not_refused(repo, envs):
    r = run("orchestrator.py", ["status"], repo, envs("t3-child"))
    assert CHILD not in r.stderr


def test_worktree_ensure_refused_child(repo, envs):
    before = git(repo, "worktree", "list")
    r = run("worktree.py", ["ensure", "topic", "--repo", str(repo)], repo, envs("t3-child"))
    assert r.returncode == 2
    assert CHILD in r.stderr
    assert git(repo, "worktree", "list") == before


def test_worktree_ensure_refused_unknown(repo, envs):
    r = run("worktree.py", ["ensure", "topic", "--repo", str(repo)], repo, envs("t3-unknown"))
    assert r.returncode == 2
    assert UNKNOWN in r.stderr


def _gate(repo, monkeypatch, harness):
    (repo / ".superlite").mkdir(exist_ok=True)
    (repo / ".superlite" / "stable.json").write_text("{}")
    monkeypatch.setenv("SUPERLITE_HARNESS", harness)
    return start_gate.check(repo, repo / "plan.md", repo, SL)


def test_start_gate_child_before_resumed(repo, envs, monkeypatch):
    g = _gate(repo, monkeypatch, "t3-child")
    assert (g.ok, g.mode, g.messages, g.baseline) == (False, "t3-child", [CHILD], [])


def test_start_gate_unknown(repo, envs, monkeypatch):
    g = _gate(repo, monkeypatch, "t3-unknown")
    assert (g.ok, g.mode, g.messages) == (False, "t3-unknown", [UNKNOWN])


def test_start_gate_t3_unchanged(repo, envs, monkeypatch):
    g = _gate(repo, monkeypatch, "t3")
    assert (g.ok, g.mode) == (True, "resumed")
