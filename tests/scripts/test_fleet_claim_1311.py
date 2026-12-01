"""#1311: two runs of one session turning fleet on at once never pick one session folder; a vanished worker record raises Gone."""
import sys, threading
from pathlib import Path

import pytest

from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet_state as fs  # noqa: E402
import state  # noqa: E402


@pytest.fixture(autouse=True)
def _sid(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)


def run(tmp_path, name):
    d = tmp_path / name / ".superlite"; d.mkdir(parents=True); (d / "stable.json").write_text("{}"); return d


def test_concurrent_set_on_takes_two_folders(tmp_path, monkeypatch):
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
    assert {fs.path(A).parent.name, fs.path(B).parent.name} == {"s1", "s1-2"}
    assert fs.load(A)["label"] == "a" and fs.load(B)["label"] == "b"
    assert fs.is_on(A) and fs.is_on(B)


def test_claim_blocks_the_same_session_only():
    inside, free, entered = threading.Event(), threading.Event(), threading.Event()

    def hold():
        with fs.claim("s1"):
            inside.set(); free.wait(10)

    def wait():
        with fs.claim("s1"):
            entered.set()

    x = threading.Thread(target=hold); x.start(); assert inside.wait(10)
    y = threading.Thread(target=wait); y.start()
    assert not entered.wait(0.5)
    with fs.claim("s2"):
        pass
    free.set()
    assert entered.wait(5)
    x.join(10); y.join(10)


def test_claim_lock_lives_with_the_session_pointer(tmp_path):
    fs.set_on(run(tmp_path, "A"), "x", [])
    assert (state.home() / "sessions" / "s1.fleet.lock").is_file()


def test_set_on_without_session_id(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    A = run(tmp_path, "A")
    fs.set_on(A, "x", [])
    assert (A / "fleet.json").is_file() and not (A / "fleet.json").is_symlink()
    assert fs.is_on(A)
    assert not list((state.home() / "sessions").glob("*.fleet.lock"))


def test_set_state_missing_worker_raises_gone(tmp_path):
    A = run(tmp_path, "A")
    fs.set_on(A, "x", [])
    with pytest.raises(fs.Gone) as e:
        fs.set_state(A, "W8", "ready")
    assert isinstance(e.value, KeyError) and e.value.wid == "W8" and e.value.file == fs.path(A)
    assert str(e.value) == f"W8 has no record in {fs.path(A)} any more"


def test_set_state_existing_worker_unchanged(tmp_path):
    A = run(tmp_path, "A")
    fs.set_on(A, "x", [])
    fs.add_worker(A, "W1", "p1", "claude1", "implementer", "sonnet")
    w = fs.set_state(A, "W1", "ready", "T3")
    assert w["state"] == "ready" and w["task"] == "T3"


def test_set_on_with_an_unusable_claim_lock_keeps_the_run_file(tmp_path):
    A = run(tmp_path, "A")
    state.home().mkdir(parents=True, exist_ok=True)
    (state.home() / "sessions").write_text("")  # a file where the folder belongs: the lock cannot be opened
    fs.set_on(A, "x", [])
    assert (A / "fleet.json").is_file() and not (A / "fleet.json").is_symlink()  # unguarded, no session folder is picked
    assert fs.is_on(A) and fs.load(A)["label"] == "x"
