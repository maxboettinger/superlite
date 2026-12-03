"""#1464: the session's fleet pointer stays on its first live fleet; an off of the pointed fleet hands it to the next one."""
import sys, threading
from pathlib import Path

import pytest

from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet_state as fs  # noqa: E402
import state  # noqa: E402

DOCS = Path(__file__).resolve().parents[2] / "docs" / "fleet.md"


@pytest.fixture(autouse=True)
def _sid(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)


def run(tmp_path, name):
    d = tmp_path / name / ".superlite"; d.mkdir(parents=True); (d / "stable.json").write_text("{}"); return d


def home(name="s1"):
    return (state.home() / "fleets" / name).resolve()


def same(a, b):
    return Path(a).resolve() == Path(b).resolve()


def ptr(x):
    return fs.pointer_path("s1").read_text() == f"{x}\n"


def lead(a, st):
    with fs.locked(a):
        d = fs.load(a); d["workers"]["L"] = {"role": "lead", "state": st}; fs.save(a, d)


def two(tmp_path):
    A, B = run(tmp_path, "A"), run(tmp_path, "B")
    fs.set_on(A, "a", [])
    lead(A, "busy")
    fs.set_on(B, "b", [])
    assert same(fs.path(B).parent, home("s1-2"))
    return A, B


def test_second_fleet_on_keeps_the_pointer(tmp_path):
    A, B = two(tmp_path)
    assert ptr(home())
    assert same(fs.session_fleet("s1"), home())
    assert fs.path(B) == home("s1-2") / "fleet.json"


def test_a_later_follow_serves_the_first_fleet(tmp_path):
    A, B = two(tmp_path)
    C = run(tmp_path, "C")
    assert fs.follow(C, "s1") is None and not (C / "fleet.json").exists()
    lead(A, "stopped")
    assert fs.follow(C, "s1")["home"] == str(home())
    assert fs.path(C) == home() / "fleet.json"
    assert ptr(home())


def test_fleet_on_again_in_the_second_run_keeps_the_pointer(tmp_path):
    A, B = two(tmp_path)
    lead(A, "stopped")
    fs.set_on(B, "b", [])
    assert ptr(home())
    assert same(fs.path(B).parent, home("s1-2")) and fs.is_on(B)


def test_fleet_on_moves_a_pointer_to_no_live_fleet(tmp_path):
    A = run(tmp_path, "A")
    fs.pointer_path("s1").parent.mkdir(parents=True)
    fs.pointer_path("s1").write_text(f"{home('s1-7')}\n")
    fs.set_on(A, "a", [])
    assert ptr(home())


def test_fleet_on_moves_a_pointer_from_the_run_folder_to_its_session_folder(tmp_path):
    A = run(tmp_path, "A")
    fs.save(A, {**fs.default(), "on": True, "owner_session": "s1"})
    fs.remember(A, "s1")
    fs.set_on(A, "a", [])
    assert ptr(home())


def test_off_of_the_first_fleet_hands_the_pointer_to_the_second(tmp_path):
    A, B = two(tmp_path)
    C = run(tmp_path, "C")
    fs.set_off(A)
    assert ptr(home("s1-2"))
    assert fs.follow(C, "s1")["home"] == str(home("s1-2"))


def test_off_of_the_second_fleet_keeps_the_pointer(tmp_path):
    A, B = two(tmp_path)
    fs.set_off(B)
    assert ptr(home())


def test_off_hands_over_in_numeric_order(tmp_path):
    A = run(tmp_path, "A")
    fs.set_on(A, "a", [])
    for n in ("s1-10", "s1-9"):
        fs.save(home(n), {**fs.default(), "on": True, "owner_session": "s1"})
    fs.set_off(A)
    assert ptr(home("s1-9"))


def test_off_never_hands_over_to_another_sessions_fleet(tmp_path):
    A = run(tmp_path, "A")
    fs.set_on(A, "a", [])
    fs.save(home("s1-2"), {**fs.default(), "on": True, "owner_session": "s2"})
    fs.save(home("s1-3"), {**fs.default(), "on": False, "owner_session": "s1"})
    text = fs.pointer_path("s1").read_text()
    fs.set_off(A)
    assert fs.pointer_path("s1").read_text() == text
    assert fs.session_fleet("s1") is None


def test_off_by_another_session_repairs_the_owners_pointer(tmp_path, monkeypatch):
    A, B = two(tmp_path)
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s2")
    fs.set_off(A)
    assert ptr(home("s1-2"))
    assert not fs.pointer_path("s2").exists()


def test_off_without_session_id(tmp_path, monkeypatch):
    A = run(tmp_path, "A")
    monkeypatch.delenv("SUPERLITE_SESSION_ID")
    fs.set_on(A, "a", [])
    fs.set_off(A)
    assert not (A / "fleet.json").exists()
    sessions = state.home() / "sessions"
    assert not list(sessions.glob("*.fleet.lock")) and not list(sessions.glob("*.fleet"))


def test_off_survives_an_unwritable_home(tmp_path, monkeypatch):
    A = run(tmp_path, "A")
    fs.set_on(A, "a", [])
    fs.save(home("s1-2"), {**fs.default(), "on": True, "owner_session": "s1"})
    with monkeypatch.context() as m:  # undoes only this patch, not the fixture's environment
        m.setattr(fs, "remember", lambda *a, **k: None)
        fs.set_off(A)
    assert not fs.is_on(A)
    B = run(tmp_path, "B")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home2"))
    fs.set_on(B, "b", [])
    fs.save(home("s1-2"), {**fs.default(), "on": True, "owner_session": "s1"})  # so the off tries to write the pointer
    sessions = state.home() / "sessions"
    import shutil
    shutil.rmtree(sessions)
    sessions.write_text("x")
    fs.set_off(B)
    assert not fs.is_on(B)


def test_a_session_moving_from_the_second_run_keeps_its_fleet(tmp_path):
    A, B = two(tmp_path)
    W, V = run(tmp_path, "W"), run(tmp_path, "V")
    assert fs.follow(W, "s1", fallback=B)["home"] == str(home("s1-2"))
    assert same(fs.path(W).parent, home("s1-2"))
    assert ptr(home())
    assert fs.follow(V, "s1", fallback=A) is None


def test_concurrent_fleet_on_keeps_the_first_claims_pointer(tmp_path, monkeypatch):
    A, B = run(tmp_path, "A"), run(tmp_path, "B")
    paused, go = threading.Event(), threading.Event()
    real, fleets, hit = fs.save, state.home() / "fleets", []

    def save(sd, data):
        if threading.current_thread().name == "A" and not hit and fleets in Path(fs.path(sd)).parents:
            hit.append(1); paused.set(); go.wait(10)
        return real(sd, data)

    monkeypatch.setattr(fs, "save", save)
    ta = threading.Thread(target=fs.set_on, args=(A, "a", []), name="A")
    tb = threading.Thread(target=fs.set_on, args=(B, "b", []), name="B")
    ta.start(); assert paused.wait(10)
    tb.start(); tb.join(1)
    go.set(); ta.join(10); tb.join(10)
    assert ptr(fs.path(A).parent.resolve())


def test_docs_1464():
    assert "#1464" in DOCS.read_text(encoding="utf-8")
