# tests/scripts/test_fleet_remote_recheckpoint_1494.py: a remote fixer's collected files move its owning task's checkpoint (#1494)
import json, re, subprocess, sys
import pytest
from test_fleet_remote_collect import env, git, frc, fs, NAME, REF  # noqa: F401
from test_plan_tools import SCRIPTS

PLAN = "# Plan\n\n### T1 · one · Complexity 2 · Est. context 20k\n\n**Owns:** `src/a.py`\n"
BRIEF = "# Fix F-T1-1 · tier 1 · task T1\nTask: T1 · Owns: src/a.py\n\nFindings:\n- F-T1-1 src/a.py:1 - wrong - fix it (tier 1, from FR1)\n"
CLAIM = "Before committing docs/n.md (outside T1's Owns): `sl commit_task T1 --claim docs/n.md --ruling \"final-review fix outside every Owns\" --plan .superlite`\n"
BUILT, FIXED = "A = 1\n", "A = 2\n"  # commit_task imports a changed .py file
NONE = "# Fix F-C-1 · tier 1 · coordinator commit\nTask: none · running: T2\n\nFindings:\n- F-C-1 src/a.py:1 - wrong - fix it (tier 1, from FR1)\n"


@pytest.fixture(autouse=True)
def checkpoint_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")  # the default mode: hidden checkpoints, the tree and HEAD left alone
    monkeypatch.setenv("SUPERLITE_PROBE_RUN", str(tmp_path / "no_probe.py"))


def commit(env, *args):  # the lead's own commit_task call
    return subprocess.run([sys.executable, str(SCRIPTS / "commit_task.py"), *args, "--plan", str(env.sd)], cwd=env.proj, capture_output=True, text=True)


def entries(env, task="T1"):
    return [e for e in json.loads((env.sd / "checkpoints.json").read_text())["entries"] if e["task"] == task]


def built(env):  # T1 built src/a.py and is checkpointed, as before a final review
    git(env.proj, "config", "user.name", "t"); git(env.proj, "config", "user.email", "t@t")
    (env.sd / "plan.md").write_text(PLAN, encoding="utf-8")
    (env.proj / "src" / "a.py").write_text(BUILT)
    r = commit(env, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    return entries(env)[-1]["sha"]


def fixed(env, files):  # the host tree: the start commit holds the files as on disk, the fixer's commit on top
    host = env.trees / NAME
    git(env.proj, "clone", "-q", str(env.proj), str(host))
    (host / "src" / "a.py").write_text(BUILT)
    git(host, "add", "-A"); git(host, "commit", "-q", "-m", "start")
    start = git(host, "rev-parse", "HEAD")
    for f, text in files.items():
        (host / f).parent.mkdir(parents=True, exist_ok=True)
        (host / f).write_text(text)
    git(host, "add", "-A"); git(host, "commit", "-q", "-m", "fix")
    sha = git(host, "rev-parse", "HEAD")
    git(host, "update-ref", REF, sha)
    return start, sha


def fixer(env, start, snap, brief=BRIEF, role="fixer"):
    p = env.sd / "briefs" / "F-T1-1.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(brief, encoding="utf-8")
    remote = {"label": "box", "name": NAME, "project": str(env.proj), "start": start, "snapshot_ref": REF, "write": True, "owns": None}
    fs.save(env.sd, {**fs.default(), "workers": {"W2": {"state": "busy", "role": role, "task": "F-T1-1", "brief": str(p), "machine": "box", "remote": remote}}})
    d = env.sd / "remote" / "W2"; d.mkdir(parents=True, exist_ok=True)
    (d / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "agent_id": "W2", "snapshot": snap}) + "\n")


def done(files=("src/a.py",), status="DONE"):
    return {"status": status, "files": list(files), "concerns": []}


def test_constants():
    assert frc.RECHECKPOINT_S == 120


def test_remote_fixer_moves_its_task_checkpoint(env):
    old = built(env)
    start, snap = fixed(env, {"src/a.py": FIXED})
    fixer(env, start, snap)
    out = frc.collect(env.sd, "W2", done())
    new = entries(env)[-1]["sha"]
    assert new != old
    assert git(env.proj, "show", f"{new}:src/a.py") == FIXED.strip()
    assert out["status"] == "DONE" and out["concerns"] == []
    assert out["collected"]["checkpoint"] == {"task": "T1", "sha": new}
    assert re.search(rf"^- commit T1 {new[:7]}", (env.sd / "progress.md").read_text(), re.M)


def test_brief_claim_is_replayed_here(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": FIXED, "docs/n.md": "fixed too\n"})
    fixer(env, start, snap, BRIEF + CLAIM)
    out = frc.collect(env.sd, "W2", done(("src/a.py", "docs/n.md")))
    new = entries(env)[-1]["sha"]
    assert git(env.proj, "show", f"{new}:docs/n.md") == "fixed too"
    assert out["concerns"] == []
    assert "final-review fix outside every Owns" in (env.sd / "progress.md").read_text()


@pytest.mark.parametrize("brief,role,status", [(NONE, "fixer", "DONE"), (BRIEF, "fixer", "BLOCKED"), (BRIEF, "implementer", "DONE")])
def test_left_to_the_coordinator(env, brief, role, status):
    old = built(env)
    start, snap = fixed(env, {"src/a.py": FIXED})
    fixer(env, start, snap, brief, role)
    out = frc.collect(env.sd, "W2", done(status=status))
    assert (env.proj / "src" / "a.py").read_text() == FIXED
    assert [e["sha"] for e in entries(env)] == [old]
    assert "checkpoint" not in out["collected"] and out["concerns"] == []


def test_failed_recheckpoint_is_a_concern(env):
    old = built(env)
    (env.sd / "plan.md").unlink()
    start, snap = fixed(env, {"src/a.py": FIXED})
    fixer(env, start, snap)
    out = frc.collect(env.sd, "W2", done())
    assert [e["sha"] for e in entries(env)] == [old]
    assert out["status"] == "DONE" and "checkpoint" not in out["collected"]
    [c] = out["concerns"]
    assert c.startswith("remote fixer W2's files are applied here, but T1's checkpoint did not move: ")
    assert "no plan file" in c
    assert c.endswith(f"; run sl commit_task T1 --plan {env.sd} before the next review packet")


def test_unclaimed_file_outside_owns_is_named(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": FIXED, "docs/n.md": "claimed on the host\n"})
    fixer(env, start, snap)
    out = frc.collect(env.sd, "W2", done(("src/a.py", "docs/n.md")))
    new = entries(env)[-1]["sha"]
    assert (env.proj / "docs" / "n.md").read_text() == "claimed on the host\n"
    assert out["collected"]["checkpoint"] == {"task": "T1", "sha": new}
    assert out["concerns"] == [f"remote fixer W2's files are applied here but not in T1's checkpoint {new}: docs/n.md; claim each with sl commit_task T1 --claim F --ruling TEXT --plan {env.sd}, then run sl commit_task T1 --plan {env.sd}"]


def test_recollect_does_not_checkpoint_twice(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": FIXED})
    fixer(env, start, snap)
    frc.collect(env.sd, "W2", done())
    n = len(entries(env))
    again = frc.collect(env.sd, "W2", done())
    assert len(entries(env)) == n and "collected" not in again
