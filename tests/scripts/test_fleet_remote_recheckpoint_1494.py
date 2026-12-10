# tests/scripts/test_fleet_remote_recheckpoint_1494.py: a remote fixer's collected files move its owning task's checkpoint (#1494)
import json, re, subprocess, sys
import pytest
from helpers.fleet import env, git, frc, fs, NAME, REF  # noqa: F401
from helpers import SCRIPTS

from helpers.fleet import BRIEF, BUILT, FIXED, FLEET_REMOTE_RECHECKPOINT_PLAN as PLAN, built, checkpoint_mode, commit, done, entries, fixed, fixer
CLAIM = "Before committing docs/n.md (outside T1's Owns): `sl commit_task T1 --claim docs/n.md --ruling \"final-review fix outside every Owns\" --plan .superlite`\n"
NONE = "# Fix F-C-1 · tier 1 · coordinator commit\nTask: none · running: T2\n\nFindings:\n- F-C-1 src/a.py:1 - wrong - fix it (tier 1, from FR1)\n"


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
