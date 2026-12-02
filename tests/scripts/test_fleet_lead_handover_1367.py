"""`fleet_lead.release_run` (#1367): the spawner hands the lead's run folder over so the lead's `orchestrator set` succeeds."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from test_fleet import REAL, fleet, world  # noqa: F401  (world is a fixture)
import fleet_lead as fl  # noqa: E402
import state  # noqa: E402

SL = Path(fl.__file__).resolve().parent / "sl"


def folder(tmp_path):
    lsd = tmp_path / "wt" / ".superlite"
    lsd.mkdir(parents=True)
    return lsd


def own(monkeypatch, lsd, sid, pid):
    """Bind `sid` to lsd as the process `pid`, then leave the environment as session main."""
    monkeypatch.setenv("CLAUDE_PID", str(pid))
    assert state.bind(lsd, sid) == sid
    monkeypatch.setenv("CLAUDE_PID", str(os.getpid()))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "main")


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", ""])
    p.wait(timeout=30)
    return p.pid


def test_release_spawner_owned_folder(tmp_path, monkeypatch):
    lsd = folder(tmp_path)
    own(monkeypatch, lsd, "main", os.getpid())
    assert fl.release_run(lsd) == "main"
    assert not (lsd / "session").exists() and not state._binding("main").exists()


def test_release_dead_owner(tmp_path, monkeypatch):
    lsd = folder(tmp_path)
    own(monkeypatch, lsd, "planner", dead_pid())
    assert fl.release_run(lsd) == "planner"
    assert not (lsd / "session").exists() and not state._binding("planner").exists()


@pytest.mark.skipif(os.name == "nt", reason="no owner counts as alive on Windows")
def test_keep_live_other_owner(tmp_path, monkeypatch):
    lsd = folder(tmp_path)
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        own(monkeypatch, lsd, "other", p.pid)
        assert fl.release_run(lsd) is None
        assert state.owner(lsd) == "other" and state._binding("other").exists()
    finally:
        p.kill()
        p.wait(timeout=30)


def test_no_owner_returns_none(tmp_path):
    assert fl.release_run(folder(tmp_path)) is None


def test_set_succeeds_after_release(tmp_path, monkeypatch):
    lsd = folder(tmp_path)
    own(monkeypatch, lsd, "main", os.getpid())
    fl.release_run(lsd)
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(SUPERLITE_SESSION_ID="lead-1", CLAUDE_PID="")
    r = subprocess.run([str(SL), "orchestrator", "set", "ai", "--plan", str(lsd)], env=env, cwd=lsd.parent,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert state.owner(lsd) == "lead-1"


@pytest.mark.skipif(REAL, reason="argv and env are read from the in-process fake")
def test_spawn_lead_releases_and_records_spawned(world, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    lsd = folder(tmp_path)
    own(monkeypatch, lsd, "main", os.getpid())
    fleet.main(["on", "--accounts", "claude1,claude3"])
    r = fl.spawn_lead(world.sd, lsd.parent, "opus", env={"HOME": "/u"})
    assert not (lsd / "session").exists()
    assert f"lead run {lsd}: released from session main" in capsys.readouterr().err
    assert type(fleet.fs.load(world.sd)["workers"][r["id"]]["spawned"]) is int
