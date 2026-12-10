"""#1554: the suite-time base matches an ancestor by its tree, and a lead's bump carries its tested row."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import backlog_ship as bsh  # noqa: E402
import suite_time  # noqa: E402

DROP = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_STATE_DIR")
HOST = socket.gethostname()


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in DROP and not k.startswith("SUPERLITE_FLEET_")}
    env.update(PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", **extra)
    return env


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                          capture_output=True, text=True, env=clean_env()).stdout.strip()


def row(commit, tree="t9", command="c", seconds=700.0, host="h", repo="r"):
    return {"repo": repo, "command": command, "host": host, "commit": commit, "tree": tree, "seconds": seconds}


def test_base_row_commit_wins_over_tree():
    a, b = row("m1", tree="tx"), row("x2", tree="tm")
    assert suite_time.base_row([a, b], ["m1"], "r", "c", "h", trees={"m1": "tm"}) is a


def test_base_row_tree_match_names_ancestor():
    x1 = row("x1")
    rows = [x1]
    got = suite_time.base_row(rows, ["m2", "m1"], "r", "c", "h", trees={"m2": "t8", "m1": "t9"})
    assert got == {**x1, "commit": "m1", "via": "x1"}
    assert x1["commit"] == "x1" and "via" not in x1
    assert suite_time.base_row(rows, ["m2", "m1"], "r", "c", "h") is None


def test_base_row_skips_other_host_tree():
    assert suite_time.base_row([row("x1", host="other")], ["m1"], "r", "c", "h", trees={"m1": "t9"}) is None


def test_record_reports_append(tmp_path):
    p = tmp_path / "s.jsonl"
    assert suite_time.record(p, row("a")) is True
    assert len(suite_time.load(p)) == 1
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert suite_time.record(blocker / "sub" / "s.jsonl", row("a")) is False


def test_carry_one_row_per_command(tmp_path):
    p = tmp_path / "s.jsonl"
    suite_time.record(p, row("x1", command="c", seconds=700.0))
    suite_time.record(p, row("x1", command="c -- -x", seconds=650.0))
    got = suite_time.carry(p, "x1", "t9", "b1", "t7", "r", "h")
    assert sorted((r["command"], r["seconds"]) for r in got) == [("c", 700.0), ("c -- -x", 650.0)]
    assert all(r["commit"] == "b1" and r["tree"] == "t7" and r["from"] == "x1" and r["at"] for r in got)
    assert len(suite_time.load(p)) == 4


def test_carry_no_match_writes_nothing(tmp_path):
    p = tmp_path / "s.jsonl"
    suite_time.record(p, row("x1", host="other"))
    before = p.read_text()
    assert suite_time.carry(p, "x1", "t9", "b1", "t7", "r", "h") == []
    assert p.read_text() == before


def test_carry_append_failure_empty(tmp_path, monkeypatch):
    p = tmp_path / "s.jsonl"
    suite_time.record(p, row("x1"))
    monkeypatch.setattr(suite_time, "record", lambda path, r: False)
    assert suite_time.carry(p, "x1", "t9", "b1", "t7", "r", "h") == []


# run_tests and _bump, in tmp repositories

def make_repo(tmp_path):
    root = tmp_path.resolve() / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    (root / ".gitignore").write_text(".superlite/\n__pycache__/\n.pytest_cache/\n", encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    return root, tmp_path.resolve() / "home"


def rt(root, home, *args):
    return subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), *args], cwd=root, capture_output=True, text=True,
                          env=clean_env(SUPERLITE_HOME=str(home)), timeout=120)


def rows_of(home):
    return suite_time.load(home / "suite-times.jsonl")


def test_full_run_row_has_tree(tmp_path):
    root, home = make_repo(tmp_path)
    cp = rt(root, home, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    (r,) = rows_of(home)
    assert r["tree"] == git(root, "rev-parse", "HEAD^{tree}")


def bump_repo(tmp_path, monkeypatch, script):
    root, home = make_repo(tmp_path)
    (root / "scripts").mkdir()
    (root / "scripts" / "bump-version.sh").write_text(script, encoding="utf-8")
    (root / "package.json").write_text('{"version": "1.5.7"}\n', encoding="utf-8")
    (root / ".version-bump.json").write_text(json.dumps({"files": [{"path": "package.json", "field": "version"}]}), encoding="utf-8")
    (root / "src.txt").write_text("a\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "scripts")
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    for k in DROP:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(bsh, "_layers", lambda wt: [])
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")
    return root, home


BUMP = 'sed -i.bak "s/1.5.7/$1/" package.json && rm package.json.bak\n'


def do_bump(root, capsys, monkeypatch):
    monkeypatch.setattr(bsh, "_set", lambda *a, **k: None)
    rc = bsh._bump(type("A", (), {"version": "1.5.8"})(), {"batch": {"id": "B1"}, "wt": str(root), "root": str(root)})
    return rc, capsys.readouterr().out


def test_bump_carries_row(tmp_path, monkeypatch, capsys):
    root, home = bump_repo(tmp_path, monkeypatch, BUMP)
    assert rt(root, home, "--full").returncode == 0
    pre = git(root, "rev-parse", "HEAD")
    rc, out = do_bump(root, capsys, monkeypatch)
    assert rc == 0, out
    assert out.strip().endswith(f"; suite time row carried from {pre[:7]}")
    last = rows_of(home)[-1]
    assert last["commit"] == git(root, "rev-parse", "HEAD") and last["tree"] == git(root, "rev-parse", "HEAD^{tree}")
    assert last["from"] == pre


def test_bump_no_row_no_carry(tmp_path, monkeypatch, capsys):
    root, home = bump_repo(tmp_path, monkeypatch, BUMP)
    rc, out = do_bump(root, capsys, monkeypatch)
    assert rc == 0 and "carried" not in out
    assert rows_of(home) == []


def test_bump_touching_source_no_carry(tmp_path, monkeypatch, capsys):
    root, home = bump_repo(tmp_path, monkeypatch, BUMP + 'echo b >> src.txt\n')
    assert rt(root, home, "--full").returncode == 0
    n = len(rows_of(home))
    rc, out = do_bump(root, capsys, monkeypatch)
    assert rc == 0 and "carried" not in out
    assert len(rows_of(home)) == n


def test_squash_end_to_end(tmp_path, monkeypatch, capsys):
    root, home = bump_repo(tmp_path, monkeypatch, BUMP)
    git(root, "switch", "-q", "-c", "feat")
    assert rt(root, home, "--full").returncode == 0
    rc, out = do_bump(root, capsys, monkeypatch)
    assert rc == 0, out
    tree = git(root, "rev-parse", "HEAD^{tree}")
    sq = git(root, "commit-tree", tree, "-p", git(root, "rev-parse", "main"), "-m", "squash")
    git(root, "update-ref", "refs/heads/main", sq)
    wt = tmp_path.resolve() / "wt"
    git(root, "worktree", "add", "-q", "-b", "next", str(wt), sq)
    cp = rt(wt, home, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert f"vs base" in cp.stderr and f"at {sq[:7]}" in cp.stderr


def test_second_bump_carries_nothing_and_reads_no_head(tmp_path, monkeypatch):
    root, home = bump_repo(tmp_path, monkeypatch, BUMP)
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    monkeypatch.setattr(bsh, "_set", lambda *a, **k: None)
    spawned = []
    real = bsh._head_tree
    monkeypatch.setattr(bsh, "_head_tree", lambda wt: spawned.append(wt) or real(wt))
    ctx = {"batch": {"id": "B1"}, "wt": str(root), "root": str(root), "pre": []}
    assert bsh._second_bump(ctx, "main") is None
    assert ctx["batch"]["version"] == "1.5.8"
    assert spawned == []
    assert rows_of(home) == []
