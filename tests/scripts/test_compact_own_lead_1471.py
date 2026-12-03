"""compact text: a folder owned by this session's own stopped lead names takeover and end (#1471)."""
import sys

import pytest

from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import compact_text  # noqa: E402
import fleet_state as fs  # noqa: E402


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s-main")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)


def run(tmp_path, name):
    d = tmp_path / name / ".superlite"
    d.mkdir(parents=True)
    (d / "stable.json").write_text("{}")
    return d


def world(tmp_path, monkeypatch, state="stopped", lead_sd=None, fleet_owner="s-main"):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", fleet_owner)
    a = run(tmp_path, "A")
    L = run(tmp_path, "wt")
    (L / "session").write_text("s-lead")
    fs.set_on(a, "a", [])
    with fs.locked(a):
        d = fs.load(a)
        d["workers"]["W2"] = {"role": "lead", "state": state, "lead_sd": str(lead_sd or L)}
        fs.save(a, d)
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s-main")
    return L


def test_stopped_own_lead_names_takeover_and_end(tmp_path, monkeypatch):
    L = world(tmp_path, monkeypatch)
    t = compact_text.continuation(str(L), "s-main")
    assert "the run of lead W2, which this session spawned and stopped" in t and "(s-lead)" in t
    assert f"sl orchestrator takeover --plan {L}, then sl orchestrator end --plan {L}" in t
    assert "is owned by another session" not in t


def test_live_lead_keeps_the_owned_text(tmp_path, monkeypatch):
    L = world(tmp_path, monkeypatch, state="busy")
    assert "owned by another session (s-lead)" in compact_text.continuation(str(L), "s-main")


def test_other_lead_folder_keeps_the_owned_text(tmp_path, monkeypatch):
    L = world(tmp_path, monkeypatch, lead_sd=tmp_path / "elsewhere")
    assert "owned by another session (s-lead)" in compact_text.continuation(str(L), "s-main")


def test_another_sessions_fleet_is_not_read(tmp_path, monkeypatch):
    L = world(tmp_path, monkeypatch, fleet_owner="s-other")
    assert "owned by another session (s-lead)" in compact_text.continuation(str(L), "s-main")


def test_lookup_error_keeps_the_owned_text(tmp_path, monkeypatch):
    L = world(tmp_path, monkeypatch)

    def boom(sid):
        raise RuntimeError("x")
    monkeypatch.setattr(fs, "session_fleets", boom)
    assert "owned by another session (s-lead)" in compact_text.continuation(str(L), "s-main")


def test_own_lead_without_sid_is_none(tmp_path, monkeypatch):
    L = world(tmp_path, monkeypatch)
    assert compact_text.own_lead(str(L), None) is None
    assert compact_text.own_lead(str(L), "s-main") == "W2"


@pytest.mark.parametrize("state", ["starting", "busy", "blocked"])
def test_respawned_lead_in_the_same_folder_keeps_the_owned_text(tmp_path, monkeypatch, state):
    L = world(tmp_path, monkeypatch)
    a = tmp_path / "A" / ".superlite"
    with fs.locked(a):
        d = fs.load(a)
        d["workers"]["W5"] = {"role": "lead", "state": state, "lead_sd": str(L)}
        fs.save(a, d)
    assert compact_text.own_lead(str(L), "s-main") is None
    assert "owned by another session (s-lead)" in compact_text.continuation(str(L), "s-main")
