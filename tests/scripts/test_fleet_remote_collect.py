# tests/scripts/test_fleet_remote_collect.py
import json, os, subprocess, sys
import pytest
from _fixtures import FIXTURES
from helpers import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet_remote_collect as frc  # noqa: E402
import fleet_state as fs  # noqa: E402

from helpers.fleet import NAME, REF, TREE, env, git, host_snapshot, report, worker


def collected(env):
    return fs.load(env.sd)["workers"]["W2"]["remote"].get("collected")


def test_collect_applies(env):
    sha = host_snapshot(env, {"src/a.py": "two\n", "docs/n.md": "changed\n"})
    worker(env, snap=sha)
    out = frc.collect(env.sd, "W2", report())
    assert out["status"] == "DONE"
    assert out["collected"] == {"applied": ["src/a.py"], "skipped": ["docs/n.md"], "sha": sha}
    assert out["concerns"] == [f"remote changes outside the task not applied: docs/n.md (saved in {env.sd}/remote/W2/skipped/W2; commit_task W2 --claim F --ruling TEXT, then sl fleet collect W2 applies it)"]
    assert (env.proj / "src" / "a.py").read_text() == "two\n"
    assert (env.proj / "docs" / "n.md").read_text() == "n\n"
    assert collected(env) == sha


def test_collect_twice_applies_once(env):
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    worker(env, snap=sha)
    frc.collect(env.sd, "W2", report())
    (env.proj / "src" / "a.py").write_text("local later\n")
    r = report()
    assert frc.collect(env.sd, "W2", r) == report()
    assert (env.proj / "src" / "a.py").read_text() == "local later\n"


def test_collect_conflict_blocked(env):
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    worker(env, snap=sha)
    (env.proj / "src" / "a.py").write_text("local\n")
    out = frc.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED"
    assert out["concerns"] == [f"remote changes conflict with local edits: src/a.py (kept at {sha}); sl fleet collect W2 retries once those local edits are resolved"]
    assert (env.proj / "src" / "a.py").read_text() == "local\n"
    assert collected(env) is None


def test_collect_read_only_untouched(env):
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    worker(env, write=False, snap=sha)
    assert frc.collect(env.sd, "W2", report()) == report()
    worker(env, snap=sha, machine=None)
    assert frc.collect(env.sd, "W2", report()) == report()
    assert (env.proj / "src" / "a.py").read_text() == "one\n"


def test_collect_no_snapshot(env, monkeypatch):
    worker(env, snap=None)
    out = frc.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED" and out["concerns"][0].startswith("remote worker W2 left no snapshot: its stop hook took none")
    t = [0.0]
    monkeypatch.setattr(frc, "now_s", lambda: t[0])
    monkeypatch.setattr(frc, "sleep", lambda s: t.__setitem__(0, t[0] + s))
    monkeypatch.setattr(frc.fr, "sync", lambda sd, wid: 0)
    (env.sd / "remote" / "W2" / "metrics.jsonl").unlink()
    worker(env)  # no mirrored record at all
    assert frc.collect(env.sd, "W2", report())["concerns"][0].startswith("remote worker W2 left no snapshot: no stop record of its task")


def test_collect_fetch_error(env):
    worker(env, snap="deadbeef")  # no host tree: fetch fails
    out = frc.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED"
    assert out["concerns"][0].startswith("cannot fetch W2's work: box: remote_tree fetch:")
    assert collected(env) is None


def test_collect_regression_prefix_nested(env):
    sha = host_snapshot(env, {"src/a.py": "two\n", "tests/regression/a/b.py": "x\n"})
    worker(env, snap=sha)
    out = frc.collect(env.sd, "W2", report())
    assert out["collected"]["applied"] == ["src/a.py", "tests/regression/a/b.py"]
    assert (env.proj / "tests" / "regression" / "a" / "b.py").read_text() == "x\n"


def test_collect_apply_oserror_blocked(env, monkeypatch):
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    worker(env, snap=sha)

    def boom(*a, **k):
        raise IsADirectoryError("src/a.py")
    monkeypatch.setattr(frc.remote_apply, "apply", boom)
    out = frc.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED"
    assert out["concerns"][0].startswith("cannot apply W2's work:")
    assert collected(env) is None


def test_collect_sha_mismatch_blocked(env):
    sha = host_snapshot(env, {"src/a.py": "two\n"})
    snap = "f" * 40
    worker(env, snap=snap)
    out = frc.collect(env.sd, "W2", report())
    assert out["status"] == "BLOCKED"
    assert out["concerns"] == [f"fetched {sha} but the stop record names {snap}"]
    assert (env.proj / "src" / "a.py").read_text() == "one\n"
    assert collected(env) is None
