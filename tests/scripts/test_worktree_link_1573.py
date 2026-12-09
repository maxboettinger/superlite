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
    assert isinstance(data["at"], int) and abs(data["at"] - time.time()) < 120


def test_ensure_again_rewrites_link(repo, tmp_path):
    sd = tmp_path / "s" / ".superlite"
    sd.mkdir(parents=True)
    ensure("foo", repo, sd)
    r = ensure("bar", repo, sd)
    assert json.loads((sd / "worktree.json").read_text())["path"] == r.stdout.splitlines()[-1]
    assert r.stdout.splitlines()[-1].endswith("superlite-bar")


def test_ensure_inside_worktree_links_its_own_folder(repo):
    p = Path(ensure("foo", repo, repo.parent / "none").stdout.splitlines()[-1])
    r = ensure("foo", p)
    assert r.returncode == 0, r.stderr
    assert json.loads((p / ".superlite" / "worktree.json").read_text())["path"] == p.as_posix()


def test_repeat_ensure_keeps_at(repo, tmp_path):
    sd = tmp_path / "s" / ".superlite"
    sd.mkdir(parents=True)
    p = ensure("foo", repo, sd).stdout.splitlines()[-1]
    (sd / "worktree.json").write_text(json.dumps({"path": p, "at": 1000}) + "\n")
    assert ensure("foo", repo, sd).stdout.splitlines()[-1] == p
    assert json.loads((sd / "worktree.json").read_text()) == {"path": p, "at": 1000}
    q = ensure("bar", repo, sd).stdout.splitlines()[-1]
    data = json.loads((sd / "worktree.json").read_text())
    assert data["path"] == q and abs(data["at"] - time.time()) < 120


def test_recreated_worktree_gets_fresh_at(repo, tmp_path):
    import shutil
    sd = tmp_path / "s" / ".superlite"
    sd.mkdir(parents=True)
    p = ensure("foo", repo, sd).stdout.splitlines()[-1]
    (sd / "worktree.json").write_text(json.dumps({"path": p, "at": 1000}) + "\n")
    shutil.rmtree(p)
    r = ensure("foo", repo, sd)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[-1] == p
    data = json.loads((sd / "worktree.json").read_text())
    assert data["path"] == p and abs(data["at"] - time.time()) < 120


def test_failed_replace_keeps_previous_link(repo, tmp_path, monkeypatch, capsys):
    import jsonfile
    import worktree
    sd = tmp_path / "s" / ".superlite"
    sd.mkdir(parents=True)
    old = '{"path": "/old", "at": 5}\n'
    (sd / "worktree.json").write_text(old)

    def boom(*a, **k):
        raise OSError("no")
    monkeypatch.setattr(jsonfile.os, "replace", boom)
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(sd))
    assert worktree.main(["ensure", "foo", "--repo", str(repo)]) == 0
    out = capsys.readouterr().out.splitlines()[-1]
    assert out.endswith("superlite-foo")
    assert (sd / "worktree.json").read_text() == old
    assert not list(sd.glob(".worktree.json.*.tmp"))


def test_task_tree_ensure_leaves_link(repo, tmp_path):
    sd = tmp_path / "s" / ".superlite"
    sd.mkdir(parents=True)
    ensure("foo", repo, sd)
    before = (sd / "worktree.json").read_bytes()
    tree = repo / ".superlite" / "trees" / "t1"
    git(repo, "worktree", "add", "-q", "-b", "t1", str(tree))
    r = ensure("zzz", tree, sd)
    assert r.returncode == 0, r.stderr
    assert (sd / "worktree.json").read_bytes() == before


def test_refused_state_folder_keeps_ensure_output(repo, tmp_path, monkeypatch, capsys):
    import state
    import worktree
    monkeypatch.setattr(state, "PLUGIN_SKILLS", tmp_path / "plugin" / "skills")
    for v in list(os.environ):
        if v.startswith(("SUPERLITE_", "CLAUDE_")):
            monkeypatch.delenv(v)
    argv = ["ensure", "foo", "--repo", str(repo)]
    assert worktree.main(argv) == 0
    base = capsys.readouterr()
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(tmp_path / "plugin" / "skills" / "x" / ".superlite"))
    assert worktree.main(argv) == 0
    got = capsys.readouterr()
    assert got.out.splitlines()[-1] == base.out.splitlines()[-1]
    assert got.err == base.err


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
