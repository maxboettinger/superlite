"""Backlog run end, resume, owner, scope and wait."""
import copy
import json
import os
import pytest
import re
import shlex
import sys
import types
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from backlog_fixtures import APPROVED, batch as b, batch, Q
from helpers import SCRIPTS
from helpers.backlog import (
    b1, BATCH, backlog_run_bk as bk, bk as bk_wiring, bl, put as bput, br, bs, cli, get, load, locked, put, run,
    backlog_run_bk as run_bk, running, sh, ship,
)

from unit.backlog_support import brief_of, clock, end, GIT, git_run as git, HEAD, parked, put_run_end, rk

from superlite.backends import herdr as herdr_client
from superlite.backlog import (
    brief as backlog_brief, run as backlog_run, ship as backlog_ship, shipped as backlog_shipped,
    state as backlog_state,
)
from superlite.core import state
from superlite.fleet import cli as fleet, state as fleet_state
from superlite.gitops import ship_lock


# --- backlog_run_end_1365 -------------------------------------------------------------------------------------------
# Run end lines for queued from-main ships and start --room-wait (#1365).

OFF = HEAD + "fleet off (stopped workers cleared: 0)"
SHIP = "run end: B2 is parked and a ship of it (merge --from-main) {} the ship lock; fleet off does not stop it"
BLOCKED = "BLOCKED: no free slot for B1 (cap 0); sl backlog start B1 --room-wait S waits for one"


def lock(monkeypatch, tmp_path, *bids):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    p = ship_lock.lock_path("o/r")
    for i, bid in enumerate(bids):
        ship_lock.acquire(p, {"batch": bid, "lead": "main", "agent": None, "repo": "o/r"}, None, 4000 + i)
    return p


def test_run_end_names_a_waiting_ship(rk, monkeypatch, tmp_path):
    put_run_end(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], "parked"))
    lock(monkeypatch, tmp_path, "B9", "B2")
    assert end(rk) == [OFF, SHIP.format("waits for")]


def test_run_end_names_a_running_ship_next_to_live_workers(rk, monkeypatch, tmp_path):
    put_run_end(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], "parked"))
    rk.workers = {"W3": {"state": "idle"}}
    lock(monkeypatch, tmp_path, "B2")
    assert end(rk) == [HEAD + "live workers W3 still run: sl fleet off stops and clears them", SHIP.format("holds")]


def test_run_end_ignores_a_stale_holder_and_other_batches(rk, monkeypatch, tmp_path):
    put_run_end(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], "parked"))
    lock(monkeypatch, tmp_path, "B2")
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: 4000 + ship_lock.STALE_MS + 1)
    assert end(rk) == [OFF]
    ship_lock.release(ship_lock.lock_path("o/r"), "B2")
    lock(monkeypatch, tmp_path, "B8")
    assert end(rk) == [OFF]


def test_run_end_survives_a_broken_lock(rk, monkeypatch):
    put_run_end(rk, b("B2", ["b"], "parked"))
    def boom(*a):
        raise OSError("gone")
    monkeypatch.setattr(ship_lock, "waiters", boom)
    assert end(rk) == [OFF]


def test_no_run_end_while_a_resumable_batch_is_left(rk):
    put_run_end(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], "parked", after=["B1"]))
    assert end(rk) == []
    put_run_end(rk, b("B1", ["a"], "parked"), b("B2", ["b"], "parked", after=["B1"]))
    assert end(rk) == [OFF]


def test_start_room_wait_starts_once_a_slot_frees(bk, capsys, clock, monkeypatch):
    from superlite.backlog import cap as backlog_cap
    caps = iter([(0, "cap: 0 (room 0)")] * 2)
    monkeypatch.setattr(backlog_cap, "start_cap", lambda *a, **k: next(caps, (1, "cap: 1 (room 2)")))
    bput(bk, b("B1", ["a.py"], "parked", reason="r"))
    rc = backlog_run.main(["start", "B1", "--room-wait", "60", "--retry", "10"])
    cap = capsys.readouterr()
    lines = cap.out.splitlines()
    assert rc == 0 and lines[:3] == ["cap: 0 (room 0)", "waiting for room: B1 (cap 0); start retried every 10 s for up to 60 s", "cap: 1 (room 2)"]
    assert lines[3].startswith("B1 running lead=") and len(lines) == 4 and clock == [10, 10] and cap.err.count("run config: ") == 1


def test_start_room_wait_gives_up(bk, capsys, clock):
    bput(bk, b("B1", ["a.py"]))
    assert run(capsys, "start", "B1", "--cap", "0", "--room-wait", "15", "--retry", "10") == (
        2, "waiting for room: B1 (cap 0); start retried every 10 s for up to 15 s\n" + BLOCKED + "\n")
    assert clock == [10, 5] and get(bk, "B1")["state"] == "planned"


def test_start_room_wait_starts_the_others_at_once(bk, capsys, clock):
    bput(bk, b("B1", ["a.py"]), b("B2", ["b.py"]))
    rc, out = run(capsys, "start", "B1", "B2", "--cap", "1", "--room-wait", "5", "--retry", "5")
    lines = out.splitlines()
    assert rc == 2 and lines[0].startswith("B1 running lead=") and lines[1].startswith("waiting for room: B2 (cap 1)")
    assert lines[2] == "BLOCKED: no free slot for B2 (cap 1); sl backlog start B2 --room-wait S waits for one"


def test_start_refuses_at_once_by_default_and_room_wait_needs_ids(bk, capsys, clock):
    bput(bk, b("B1", ["a.py"]))
    assert run(capsys, "start", "B1", "--cap", "0") == (2, BLOCKED + "\n") and clock == []
    assert run(capsys, "start", "--cap", "0", "--room-wait", "5") == (2, "BLOCKED: --room-wait needs batch ids; sl backlog run waits for room by itself\n")


def test_run_never_waits_inside_a_start(bk, capsys, clock):
    bput(bk, b("B2", ["b.py"]))
    rc, out = run(capsys, "run", "--cap", "0", "--timeout", "0", "--poll", "10")
    assert out.splitlines()[-1] == "TIMEOUT" and clock == []


def test_start_room_wait_prints_the_cap_line_once_per_cap_number(bk, capsys, clock, monkeypatch):
    from superlite.backlog import cap as backlog_cap
    caps = iter([(0, "cap: 0 (room 0, load 5)"), (0, "cap: 0 (room 0, load 6)")])
    monkeypatch.setattr(backlog_cap, "start_cap", lambda *a, **k: next(caps, (1, "cap: 1 (room 2)")))
    bput(bk, b("B1", ["a.py"], "parked", reason="r"))
    rc = backlog_run.main(["start", "B1", "--room-wait", "60", "--retry", "10"])
    lines = capsys.readouterr().out.splitlines()
    assert rc == 0 and [x for x in lines if x.startswith("cap: ")] == ["cap: 0 (room 0, load 5)", "cap: 1 (room 2)"]


# --- backlog_run_end_590 --------------------------------------------------------------------------------------------

def test_run_end_clears_a_fleet_of_stopped_workers(rk):
    put_run_end(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], "parked"))
    rk.workers = {"W1": {"state": "stopped"}, "W2": {"state": "stopped"}}
    assert end(rk) == [HEAD + "fleet off (stopped workers cleared: 2)"]
    assert rk.calls == [["off", "--plan", str(rk.sd)]]


def test_run_end_names_fleet_off_for_live_workers(rk):
    put_run_end(rk, b("B1", ["a"], "shipped"))
    rk.workers = {"W1": {"state": "stopped"}, "W10": {"state": "busy"}, "W3": {"state": "idle"}}
    assert end(rk) == [HEAD + "live workers W3 W10 still run: sl fleet off stops and clears them"]
    assert rk.calls == []


def test_run_end_waits_for_open_batches(rk):
    rk.workers = {"W1": {"state": "stopped"}}
    for st in ("planned", "running", "needs_decision"):
        put_run_end(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], st))
        assert end(rk) == []
    assert rk.calls == []


def test_run_end_silent(rk, monkeypatch):
    rk.workers = {"W1": {"state": "stopped"}}
    rk.on = False
    put_run_end(rk, b("B1", ["a"], "shipped"))
    assert end(rk) == []
    rk.on = True
    put_run_end(rk)
    assert end(rk) == []
    put_run_end(rk, b("B1", ["a"], "shipped"))
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W2")
    assert end(rk) == [] and rk.calls == []


def test_run_end_reports_a_failed_off(rk):
    put_run_end(rk, b("B1", ["a"], "shipped"))
    rk.workers = {"W1": {"state": "stopped"}}
    rk.result = SystemExit(3)
    assert end(rk) == [HEAD + "sl fleet off failed (3): run it again"]


def test_wait_appends_the_run_end_line(rk, capsys, monkeypatch):
    rk.workers = {"W1": {"state": "stopped"}}
    def fake_round(root, sd, p, seen):
        backlog_state.update(p, lambda d: backlog_state.batch(d, "B1").update({"state": "shipped"}))
        return ["B1 shipped PR #1"]
    monkeypatch.setattr(backlog_run, "_round", fake_round)
    put_run_end(rk, b("B1", ["a"], "running"))
    assert backlog_run.main(["wait", "--timeout", "0"]) == 0
    assert capsys.readouterr().out == "B1 shipped PR #1\n" + HEAD + "fleet off (stopped workers cleared: 1)\n"
    put_run_end(rk, b("B1", ["a"], "shipped"))
    assert backlog_run.main(["wait", "--timeout", "0"]) == 0
    assert capsys.readouterr().out == "no running batch\n" + HEAD + "fleet off (stopped workers cleared: 1)\n"


# --- backlog_run_end_note_777 ---------------------------------------------------------------------------------------

T = "2026-11-14T10:00:00Z"


def NOTE(f, n):
    return f"run end: standing note from {f} ({T}, {n}) still goes into every later lead brief; sl backlog note /dev/null clears it"


def store(rk, text, file="/x/note.md"):
    backlog_state.update(backlog_state.path(rk.root), lambda d: d.update(note={"text": text, "file": file, "time": T}))


def test_note_follows_fleet_off(rk):
    put_run_end(rk, b("B1", ["a"], "shipped"))
    rk.workers = {"W1": {"state": "stopped"}}
    store(rk, "a\nb")
    assert end(rk) == [HEAD + "fleet off (stopped workers cleared: 1)", NOTE("/x/note.md", "2 lines")]


def test_note_follows_live_workers(rk):
    put_run_end(rk, b("B1", ["a"], "shipped"))
    rk.workers = {"W2": {"state": "busy"}}
    store(rk, "only")
    assert end(rk) == [HEAD + "live workers W2 still run: sl fleet off stops and clears them", NOTE("/x/note.md", "1 line")]


def test_note_follows_failed_off(rk):
    put_run_end(rk, b("B1", ["a"], "shipped"))
    rk.workers = {"W1": {"state": "stopped"}}
    rk.result = 3
    store(rk, "a\nb")
    assert end(rk) == [HEAD + "sl fleet off failed (3): run it again", NOTE("/x/note.md", "2 lines")]


def test_no_note_keeps_one_line(rk):
    put_run_end(rk, b("B1", ["a"], "shipped"))
    rk.workers = {"W1": {"state": "stopped"}}
    assert end(rk) == [HEAD + "fleet off (stopped workers cleared: 1)"]
    store(rk, "")
    assert end(rk) == [HEAD + "fleet off (stopped workers cleared: 1)"]


def test_note_missing_fields_still_one_line(rk):
    put_run_end(rk, b("B1", ["a"], "shipped"))
    rk.workers = {"W1": {"state": "stopped"}}
    backlog_state.update(backlog_state.path(rk.root), lambda d: d.update(note={"text": "x"}))
    out = end(rk)
    assert len(out) == 2 and out[1].startswith("run end: standing note from None (None, 1 line)")


def test_no_run_end_no_note_line(rk):
    rk.workers = {"W1": {"state": "stopped"}}
    put_run_end(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], "planned"))
    store(rk, "a")
    assert end(rk) == []
    put_run_end(rk, b("B1", ["a"], "shipped"))
    store(rk, "a")
    rk.on = False
    assert end(rk) == []


def test_control_characters_become_spaces(rk):
    put_run_end(rk, b("B1", ["a"], "shipped"))
    rk.workers = {"W1": {"state": "stopped"}}
    store(rk, "a", file="/x/a\nb.md")
    assert "standing note from /x/a b.md (" in end(rk)[1]


@pytest.mark.skipif(os.name == "nt", reason="no /dev/null")
def test_dev_null_clears_the_note(rk):
    put_run_end(rk, b("B1", ["a"], "shipped"))
    rk.workers = {"W1": {"state": "stopped"}}
    store(rk, "a")
    assert backlog_state.read_note("/dev/null") == ""
    backlog_state.update(backlog_state.path(rk.root), lambda d: backlog_state.set_note(d, "", "/dev/null", T))
    assert end(rk) == [HEAD + "fleet off (stopped workers cleared: 1)"]


def test_wait_prints_the_note_line(rk, capsys, monkeypatch):
    rk.workers = {"W1": {"state": "stopped"}}
    put_run_end(rk, b("B1", ["a"], "shipped"))
    store(rk, "a\nb")
    assert backlog_run.main(["wait", "--timeout", "0"]) == 0
    assert capsys.readouterr().out.splitlines()[-2:] == [HEAD + "fleet off (stopped workers cleared: 1)", NOTE("/x/note.md", "2 lines")]


# --- backlog_run_end_session_1459 -----------------------------------------------------------------------------------
# #1459: a run end turns the fleet off only for the run folder that ended.

DOCS = Path(__file__).resolve().parents[2] / "docs" / "tools.md"


@pytest.fixture
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    for var in ("SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(var, raising=False)
    for name in ("exit_agent", "close_pane", "close_workspace"):
        monkeypatch.setattr(herdr_client, name, lambda *a, **k: None)
    monkeypatch.setattr(fleet, "_tel_fleet", lambda *a, **k: None)
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: 5000)
    monkeypatch.setattr(backlog_run, "sync_main", lambda root, repo="": [])


def run_end_session(tmp_path, name):
    sd = tmp_path / name / ".superlite"
    sd.mkdir(parents=True)
    (sd / "inline-flow.json").write_text("{}")
    backlog_state.update(backlog_state.path(sd.parent), lambda d: d.update({"repo": "o/r", "approved_ship": APPROVED, "batches": [b("B1", ["a"], "shipped")]}))
    return sd


def on(sd):
    assert fleet.main(["on", "--plan", str(sd)]) in (0, None)


def put_run_end_session(sd, wid, rec):
    with fleet_state.locked(sd):
        data = fleet_state.load(sd)
        data["workers"][wid] = rec
        fleet_state.save(sd, data)


def lead(a, lead_sd, st="busy"):
    return {"role": "lead", "state": st, "launch": {"env": {"SUPERLITE_STATE_DIR": str(lead_sd), "SUPERLITE_FLEET_PARENT_DIR": str(a)}}}


def plain(sd, st="stopped"):
    return {"state": st, "state_dir": str(sd)}


def end_run_session(sd):
    return backlog_run.run_end(sd.parent, sd, backlog_state.path(sd.parent))


def home(name="s1"):
    return (state.home() / "fleets" / name).resolve()


def shared(tmp_path, b_state="stopped"):
    A, B = run_end_session(tmp_path, "A"), run_end_session(tmp_path, "B")
    on(A)
    on(B)
    assert fleet_state.path(B).parent.resolve() == home()
    put_run_end_session(A, "W1", lead(A, tmp_path / "L" / ".superlite"))
    put_run_end_session(B, "W2", plain(B, b_state))
    return A, B


@pytest.mark.usefixtures("_env")
def test_run_end_leaves_a_shared_fleet_on_for_another_runs_lead(tmp_path):
    A, B = shared(tmp_path)
    assert end_run_session(B) == [HEAD + "fleet stays on for other runs (live workers W1); this run's link removed (stopped workers cleared: 1)"]
    assert fleet_state.is_on(A) is True
    assert (B / "fleet.json").exists() is False
    assert set(fleet_state.load(A)["workers"]) == {"W1"}


@pytest.mark.usefixtures("_env")
def test_last_run_end_turns_the_shared_fleet_off(tmp_path):
    A, B = shared(tmp_path)
    end_run_session(B)
    put_run_end_session(A, "W1", lead(A, tmp_path / "L" / ".superlite", "stopped"))
    assert end_run_session(A) == [HEAD + "fleet off (stopped workers cleared: 1)"]
    assert fleet_state.is_on(A) is False
    assert not (home() / "fleet.json").exists()


@pytest.mark.usefixtures("_env")
def test_run_end_with_own_and_other_live_workers_changes_nothing(tmp_path):
    A, B = shared(tmp_path, "busy")
    before = (home() / "fleet.json").read_bytes()
    assert end_run_session(B) == [HEAD + f"live workers W2 still run: sl fleet stop --all --plan {B} stops them; the fleet stays on for other runs (live workers W1)"]
    assert (home() / "fleet.json").read_bytes() == before
    assert (B / "fleet.json").is_symlink()


@pytest.mark.usefixtures("_env")
def test_run_end_leaves_a_plain_fleet_file_for_other_runs(tmp_path):
    A, B = run_end_session(tmp_path, "A"), run_end_session(tmp_path, "B")
    fleet_state.save(B, {**fleet_state.default(), "on": True, "workers": {"W1": lead(A, tmp_path / "L")}})
    assert backlog_run._leave_fleet(B) is None
    assert end_run_session(B) == [HEAD + "fleet stays on for other runs (live workers W1)"]
    assert set(fleet_state.load(B)["workers"]) == {"W1"} and fleet_state.is_on(B)


@pytest.mark.usefixtures("_env")
def test_run_end_of_the_second_run_keeps_the_session_on_the_first(tmp_path):
    A, B = run_end_session(tmp_path, "A"), run_end_session(tmp_path, "B")
    on(A)
    put_run_end_session(A, "W1", lead(A, tmp_path / "L" / ".superlite"))
    on(B)
    assert fleet_state.path(B).parent.resolve() == home("s1-2")
    assert end_run_session(B) == [HEAD + "fleet off (stopped workers cleared: 0)"]
    assert fleet_state.session_fleet("s1").resolve() == home()
    assert fleet_state.is_on(A) is True


@pytest.mark.usefixtures("_env")
def test_run_end_of_the_first_run_names_the_fleet_it_hands_over_to(tmp_path):
    A, B = run_end_session(tmp_path, "A"), run_end_session(tmp_path, "B")
    on(A)
    put_run_end_session(A, "W1", lead(A, tmp_path / "L" / ".superlite"))
    on(B)
    put_run_end_session(A, "W1", lead(A, tmp_path / "L" / ".superlite", "stopped"))
    assert end_run_session(A) == [HEAD + f"fleet off (stopped workers cleared: 1); this session's fleet is {home('s1-2')} now"]


@pytest.mark.usefixtures("_env")
def test_run_end_repairs_a_pointer_an_older_version_moved(tmp_path):
    A, B = run_end_session(tmp_path, "A"), run_end_session(tmp_path, "B")
    on(A)
    put_run_end_session(A, "W1", lead(A, tmp_path / "L" / ".superlite"))
    on(B)
    fleet_state.remember(B, "s1")
    assert end_run_session(B) == [HEAD + f"fleet off (stopped workers cleared: 0); this session's fleet is {home()} now"]


@pytest.mark.usefixtures("_env")
def test_docs_1459_row():
    row = next(x for x in DOCS.read_text(encoding="utf-8").splitlines() if x.startswith("| `backlog_run` |"))
    assert "#1459" in row and "this run's link removed" in row


# --- backlog_run_owner_1603 -----------------------------------------------------------------------------------------
# sl backlog run takes fleet ownership for the session that runs it (#1603).

OLD, NEW = "aaaa1111zz", "bbbb2222zz"


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", NEW)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setenv("CLAUDE_PID", "4242")
    sd = tmp_path / "run" / ".superlite"
    sd.mkdir(parents=True)
    fleet_state.save(sd, {**fleet_state.default(), "on": True, "owner_session": OLD, "owner_pid": 1})
    return sd


def test_moves_owner(env):
    assert backlog_run.take_fleet(env) == "fleet: owner_session moved from aaaa1111 to bbbb2222 (sl backlog run runs here)"
    d = fleet_state.load(env)
    assert d["owner_session"] == NEW and d["owner_pid"] == 4242
    assert fleet_state.session_fleet(NEW) == fleet_state.path(env).parent.resolve()


def test_same_session_none(env):
    fleet_state.save(env, {**fleet_state.load(env), "owner_session": NEW})
    before = fleet_state.path(env).read_bytes()
    assert backlog_run.take_fleet(env) is None and fleet_state.path(env).read_bytes() == before


def test_same_owner_repairs_pointer(env):
    fleet_state.save(env, {**fleet_state.load(env), "owner_session": NEW})
    assert fleet_state.session_fleet(NEW) is None
    assert backlog_run.take_fleet(env) is None
    assert fleet_state.session_fleet(NEW) == fleet_state.path(env).parent.resolve()


def test_pointer_failure_named(env, monkeypatch):
    monkeypatch.setattr(fleet_state, "remember", lambda sd, sid=None: None)
    assert backlog_run.take_fleet(env).endswith("; the session pointer was not written")


def test_fleet_off_none(env):
    fleet_state.save(env, {**fleet_state.load(env), "on": False})
    before = fleet_state.path(env).read_bytes()
    assert backlog_run.take_fleet(env) is None and fleet_state.path(env).read_bytes() == before


def test_no_session_none(env, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID")
    before = fleet_state.path(env).read_bytes()
    assert backlog_run.take_fleet(env) is None and fleet_state.path(env).read_bytes() == before


def test_other_fleet_kept(env, tmp_path):
    other = tmp_path / "other" / ".superlite"
    other.mkdir(parents=True)
    fleet_state.save(other, {**fleet_state.default(), "on": True, "owner_session": NEW})
    fleet_state.remember(other, NEW)
    before = fleet_state.path(env).read_bytes()
    assert backlog_run.take_fleet(env) is None and fleet_state.path(env).read_bytes() == before


def test_no_pid_drops_old_pid(env, monkeypatch):
    monkeypatch.delenv("CLAUDE_PID")
    backlog_run.take_fleet(env)
    d = fleet_state.load(env)
    assert d["owner_session"] == NEW and "owner_pid" not in d


def test_cmd_run_calls_it(env, monkeypatch, capsys):
    root = env.parent
    monkeypatch.setattr(backlog_run, "_root", lambda: root)
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    calls = []
    monkeypatch.setattr(backlog_run, "take_fleet", lambda sd: calls.append(sd) or "fleet: moved")
    monkeypatch.setattr(backlog_run.time, "monotonic", lambda: 0.0)
    monkeypatch.setattr(backlog_run.bs, "load", lambda p: (_ for _ in ()).throw(RuntimeError("stop")))
    with pytest.raises(Exception):
        backlog_run.main(["run", "--timeout", "0", "--poll", "0"])
    assert calls == [root / ".superlite"] and capsys.readouterr().err.count("fleet: moved") == 1


def test_fleet_off_during_lock_wait_none(env, monkeypatch):
    real = fleet_state.locked

    import contextlib

    @contextlib.contextmanager
    def off_wins(sd):
        with real(sd):
            fleet_state.path(sd).unlink()  # fleet off wins the lock and deletes fleet.json
            yield

    monkeypatch.setattr(fleet_state, "locked", off_wins)
    assert backlog_run.take_fleet(env) is None
    assert not fleet_state.path(env).exists()


# --- backlog_run_resume_829 -----------------------------------------------------------------------------------------

CP = "- Checkpointed tasks (ledger .superlite/progress.md; hidden checkpoints are not in the commits above): "
RV = "- Reviews (.superlite/fleet/reports): "
FR = "- Last full run ({}): {}"
STEPS = "- Steps left after the park: "


def ledger(sd, *lines):
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "progress.md").write_text("# ledger\n" + "\n".join(lines) + "\n", encoding="utf-8")


def report(sd, name, body, mt=None):
    d = sd / "fleet" / "reports"
    d.mkdir(parents=True, exist_ok=True)
    f = d / name
    f.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
    if mt:
        os.utime(f, (mt, mt))


def test_progress_lines_examples(tmp_path):
    sd = tmp_path / ".superlite"
    ledger(sd, "- commit T1 abc1234567 ship guard", "- commit T2 def4567890 brief text")
    report(sd, "FR1.json", {"role": "final-reviewer", "label": "FR1", "status": "APPROVED"})
    assert backlog_run._progress_lines(sd) == [
        CP + "2: T1 abc1234567 ship guard; T2 def4567890 brief text",
        RV + "1: FR1 APPROVED (final-reviewer)",
        FR.format(".superlite/test-summary-full.json", "none"),
        STEPS + "full suite, ship"]
    assert backlog_run._progress_lines(tmp_path / "empty") == [
        CP + "0", RV + "0", FR.format(".superlite/test-summary-full.json", "none"), STEPS + "final review, full suite, ship"]


def test_progress_lines_cap_and_recheckpoint(tmp_path):
    sd = tmp_path / ".superlite"
    ledger(sd, *[f"- commit T{i} aaa000000{i} title {i}" for i in range(1, 8)], "- commit T1 fff0000000 ship guard v2",
           "- commit T3 bbb0000000 bad \x1b[31m title")
    first = backlog_run._progress_lines(sd)[0]
    assert first.startswith(CP + "7: T1 fff0000000 ship guard v2; T2 aaa0000002 title 2; T3 bbb0000000 bad ?[31m title; T4 ")
    assert first.endswith("T5 aaa0000005 title 5 (+2 more)")


def test_full_run_green_drops_full_suite(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    report(sd, "FR1.json", {"role": "final-reviewer", "label": "FR1", "status": "APPROVED"})
    (sd / "test-summary-full.json").write_text(json.dumps({"mode": "full", "passed": 812, "failed": 0}))
    out = backlog_run._progress_lines(sd)
    assert out[2] == FR.format(".superlite/test-summary-full.json", "812 passed, 0 failed") and out[3] == STEPS + "ship"
    (sd / "test-summary-full.json").write_text(json.dumps({"mode": "full", "passed": 800, "failed": 3}))
    out = backlog_run._progress_lines(sd)
    assert out[2].endswith("800 passed, 3 failed") and out[3] == STEPS + "full suite, ship"
    (sd / "test-summary-full.json").unlink()
    (sd / "test-summary.json").write_text(json.dumps({"mode": "full", "passed": 5, "failed": 0}))
    out = backlog_run._progress_lines(sd)
    assert out[2] == FR.format(".superlite/test-summary.json", "5 passed, 0 failed") and out[3] == STEPS + "ship"
    (sd / "test-summary.json").write_text(json.dumps({"mode": "fast", "passed": 5, "failed": 0}))
    out = backlog_run._progress_lines(sd)
    assert out[2].endswith(": none") and out[3] == STEPS + "full suite, ship"


def test_progress_lines_skip_bad_files(tmp_path):
    sd = tmp_path / ".superlite"
    report(sd, "bad.json", "{not json")
    report(sd, "norole.json", {"label": "X", "status": "DONE"})
    report(sd, "impl.json", {"role": "implementer", "label": "T2", "status": "DONE"})
    report(sd, "T1.json", {"role": "package-reviewer", "label": "T1", "status": "DONE"})
    assert backlog_run._progress_lines(sd)[1] == RV + "1: T1 DONE (package-reviewer)"
    for i in range(7):
        report(sd, f"P{i}.json", {"role": "package-reviewer", "label": f"P{i}", "status": "DONE"}, mt=1000 + i)
    os.utime(sd / "fleet" / "reports" / "T1.json", (500, 500))
    rv = backlog_run._progress_lines(sd)[1]
    assert rv.startswith(RV + "8: (+3 earlier); P2 DONE") and rv.endswith("P6 DONE (package-reviewer)")
    report(sd, "FR.json", {"role": "final-reviewer", "label": "FR", "status": "APPROVED (partial: lines 1-9 not read)"}, mt=2000)
    assert backlog_run._progress_lines(sd)[3] == STEPS + "final review, full suite, ship"


def test_resume_brief_lists_checkpoints_after_uncommitted(bk, capsys, monkeypatch):
    wt = parked(bk, questions=1, answers={"Keep the v1 API?": "Drop"})
    (wt / ".superlite" / "answer-1.json").write_text("{}")
    ledger(wt / ".superlite", "- commit T1 abc1234567 ship guard")
    monkeypatch.setattr(backlog_shipped, "_run", git(GIT))
    assert run(capsys, "start", "B1")[0] == 0
    text = brief_of(wt)
    unc = "- Uncommitted files: 2: M skills/x.py, ?? tests/y.py\n"
    assert unc + CP + "1: T1 abc1234567 ship guard\n" + RV + "0\n" in text
    assert text.index(STEPS) < text.index("- Answers given mid-run")


def test_progress_lines_return_annotation_is_list_of_str():
    import inspect
    assert inspect.signature(backlog_run._progress_lines).return_annotation in (list[str], "list[str]")


def test_progress_lines_survive_deeply_nested_json(tmp_path):
    sd = tmp_path / ".superlite"
    deep = "[" * 200000 + "]" * 200000
    report(sd, "deep.json", deep)
    (sd / "test-summary-full.json").write_text(deep, encoding="utf-8")
    out = backlog_run._progress_lines(sd)
    assert out[1] == RV + "0"
    assert out[2] == FR.format(".superlite/test-summary-full.json", "none")


# --- backlog_run_scope_850 ------------------------------------------------------------------------------------------

@pytest.fixture
def _env_run_scope(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)


@pytest.mark.usefixtures("_env_run_scope")
def test_shipped_line_counts_scope(bk, capsys):
    running(bk, merged=True, pr=201, version="1.5.8", followups=["file docs"], scope=["dropped CSV export", "added a flag"])
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    s = bk.sd / "backlog" / "B1.md"
    assert run(capsys, "wait", "--timeout", "0") == (0, f"B1 shipped PR #201 1.5.8 summary={s} followups=1 scope=2\nB1 follow-up: file docs\n")


@pytest.mark.usefixtures("_env_run_scope")
def test_shipped_line_scope_after_unverified(bk, capsys):
    running(bk, merged=True, pr=201, version="1.5.8", unverified=["app check (#3)"], scope=["x"])
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    s = bk.sd / "backlog" / "B1.md"
    first = run(capsys, "wait", "--timeout", "0")[1].splitlines()[0]
    assert first.endswith(f"summary={s} unverified=1 scope=1")


@pytest.mark.usefixtures("_env_run_scope")
def test_shipped_line_without_scope(bk, capsys):
    running(bk, merged=True, pr=201, version="1.5.8", scope=[])
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    assert run(capsys, "wait", "--timeout", "0") == (0, f"B1 shipped PR #201 1.5.8 summary={bk.sd / 'backlog' / 'B1.md'}\n")


# --- backlog_scope_850 ----------------------------------------------------------------------------------------------

B = {"id": "B7", "issues": [850], "pr": 9, "version": "1.0.1"}


def test_scope_rulings_examples():
    assert backlog_brief.scope_rulings("Ruling: x\nRuling: [scope] dropped CSV export (#12)\n- ruling: [SCOPE]  added --dry-run\n") == ["dropped CSV export (#12)", "added --dry-run"]
    assert backlog_brief.scope_rulings("Ruling: keep [scope] words\nFollow-up: y\n") == []


def test_scope_ruling_control_chars():
    assert backlog_brief.scope_rulings("Ruling: [scope] a\x1b[2J\tb\n") == ["a[2J b"]


def test_note_items_scope():
    assert backlog_ship.note_items("Ruling: [scope] dropped X\nFollow-up: y\n") == {"followups": ["y"], "undone": [], "unverified": [], "scope": ["dropped X"], "kind": None}
    assert backlog_ship.note_items("") == {"followups": [], "undone": [], "unverified": [], "scope": [], "kind": None}


def test_summary_lists_scope_first():
    assert backlog_brief.summary(B, "Ruling: plain one\nFollow-up: f\nRuling: [scope] dropped X\n") == "B7 shipped: #850\nPR: #9\nVersion: 1.0.1\nRuling: [scope] dropped X\nRuling: plain one\nFollow-up: f\n"


def test_summary_cap_keeps_scope():
    notes = "".join(f"Ruling: plain {i}\n" for i in range(8)) + "Ruling: [scope] dropped X\n"
    out = backlog_brief.summary(B, notes)
    assert "Ruling: [scope] dropped X" in out.splitlines()
    assert len(out.splitlines()) <= backlog_brief.SUMMARY_LINES


def test_summary_without_scope_unchanged():
    assert backlog_brief.summary(B, "Ruling: a\nFollow-up: f\n") == "B7 shipped: #850\nPR: #9\nVersion: 1.0.1\nRuling: a\nFollow-up: f\n"


def test_merge_stores_scope(sh, capsys):
    locked(sh, capsys)
    (sh.wt / ".superlite").mkdir(exist_ok=True); (sh.wt / ".superlite" / "notes.md").write_text("Ruling: [scope] dropped X\n")
    sh.replies = {"maxapp ship": (0, "merged #201 as abc\n")}
    assert ship(capsys, "B1", "merge")[0] == 0
    assert b1(sh)["scope"] == ["dropped X"]


def test_notes_rule_names_scope():
    assert "`Ruling: [scope] ...`" in backlog_brief.NOTES_RULE


def test_note_items_scope_matches_brief_parser():
    for x in ("Ruling: x\nRuling: [scope] dropped CSV export (#12)\n- ruling: [SCOPE] added --dry-run\n",
              "Ruling: [scope] a\x1b[2J\tb\n", "**Ruling:** [scope] bold one\n", "Ruling: [scope] \n"):
        assert backlog_ship.note_items(x)["scope"] == backlog_brief.scope_rulings(x)


# --- backlog_wait_idle_769 ------------------------------------------------------------------------------------------
# #769: backlog wait re-prompts a live lead that is silent (no shell child, no session-file write, no stop record) once, then parks it.

SID = "0b0c4d1e-aaaa-bbbb-cccc-000000000769"
T0 = 1_700_000_000  # transcript mtime, epoch seconds
MIN = 60_000
SNAP = {"id": "t-1", "cache_ttl": {}, "workers": {}}


def _slug(p):
    return re.sub(r"[^A-Za-z0-9]", "-", str(p))  # fleet_io.project_dir's rule


@pytest.fixture
def idle(bk, monkeypatch, tmp_path):
    wt = running(bk)
    cfg = tmp_path / "cfg"
    tr = cfg / "projects" / _slug(wt) / f"{SID}.jsonl"
    tr.parent.mkdir(parents=True)
    tr.write_text("{}\n")
    os.utime(tr, (T0, T0))
    bk.fleets[str(bk.sd)] = {"workers": {"W1": {"name": "sl-m-W1", "role": "lead", "worktree": str(wt),
                                                 "launch": {"cwd": str(wt), "env": {"CLAUDE_CONFIG_DIR": str(cfg)}}}}}
    hc = sys.modules["superlite.fleet.cli"].hc
    monkeypatch.setattr(hc, "agents", lambda: [{"name": "sl-m-W1", "agent_status": "done", "agent_session": {"value": SID}}], raising=False)
    monkeypatch.setattr(hc, "session_of", lambda row: (row.get("agent_session") or {}).get("value"), raising=False)
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "project_dir", _slug, raising=False)
    ns = types.SimpleNamespace(wt=wt, tr=tr, holder=None, procs=[(os.getpid() + 100000, os.getpid(), 0, "caffeinate")])
    monkeypatch.setattr(sys.modules["superlite.gitops.ship_lock"], "holder", lambda p: ns.holder, raising=False)
    monkeypatch.setitem(sys.modules, "superlite.core.machine_load", types.SimpleNamespace(_ps=lambda: ns.procs))
    (state.home() / "sessions").mkdir(parents=True, exist_ok=True)
    (state.home() / "sessions" / SID).write_text(f"{wt / '.superlite'}\n{os.getpid()}\n")
    (wt / ".superlite" / "run-config.json").write_text(json.dumps({**SNAP, "lead": {"idle_minutes": 10}}))
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: T0 * 1000 + 12 * MIN)
    return ns


def _texts(bk):
    return [c[1] for c in bk.calls if c[0] == "text"]


def test_silent_lead_is_reprompted_once_then_parked(bk, idle, capsys, monkeypatch):
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 idle 12 min: re-prompted\n")
    x = get(bk, "B1")
    assert x["state"] == "running" and x["idle_reprompted"] is True and x["idle_at"] == T0 * 1000 + 12 * MIN
    t = _texts(bk)
    assert len(t) == 1 and t[0][:3] == ["send", "W1", "--text"] and "12 min" in t[0][3] and "Status:" in t[0][3]
    assert t[0][4:] == ["--plan", str(bk.sd)]
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: T0 * 1000 + 23 * MIN)
    assert run(capsys, "wait", "--timeout", "0") == (
        0, "B1 parked: idle 11 min after an idle re-prompt (no child process, no session-file write, no stop event)\n")
    assert get(bk, "B1")["state"] == "parked" and ("stop", ["W1"]) in bk.calls and len(_texts(bk)) == 1


def test_a_write_after_the_reprompt_starts_a_new_idle_period(bk, idle, capsys, monkeypatch):
    assert run(capsys, "wait", "--timeout", "0")[1] == "B1 idle 12 min: re-prompted\n"
    os.utime(idle.tr, (T0 + 20 * 60, T0 + 20 * 60))
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: T0 * 1000 + 29 * MIN)
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: T0 * 1000 + 30 * MIN)
    assert run(capsys, "wait", "--timeout", "0")[1].startswith("B1 parked: idle 10 min after an idle re-prompt")


@pytest.mark.parametrize("now_min,want", [(9, "TIMEOUT\n"), (10, "B1 idle 10 min: re-prompted\n")])
def test_default_idle_time_is_ten_minutes(bk, idle, capsys, monkeypatch, now_min, want):
    (idle.wt / ".superlite" / "run-config.json").write_text(json.dumps({**SNAP, "lead": {}}))
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: T0 * 1000 + now_min * MIN)
    assert run(capsys, "wait", "--timeout", "0") == (0, want)


@pytest.mark.parametrize("case", ["shell child", "login shell child", "fresh write", "subagent write", "ship lock", "off",
                                  "no pid", "dead pid", "no transcript", "no herdr row", "unanswered", "lock unreadable"])
def test_lead_that_works_or_cannot_be_read_is_never_idle(bk, idle, capsys, monkeypatch, case):
    sess = state.home() / "sessions" / SID
    if case == "shell child":
        idle.procs = [(os.getpid() + 100000, os.getpid(), 0, "/bin/zsh")]
    elif case == "login shell child":
        idle.procs = [(os.getpid() + 100000, os.getpid(), 0, "-bash")]
    elif case == "fresh write":
        os.utime(idle.tr, (T0 + 300, T0 + 300))
    elif case == "subagent write":
        sub = idle.tr.parent / SID / "subagents" / "agent-1.jsonl"
        sub.parent.mkdir(parents=True)
        sub.write_text("{}\n")
        os.utime(sub, (T0 + 300, T0 + 300))
    elif case == "ship lock":
        idle.holder = {"batch": "B1", "lead": "W1"}
    elif case == "off":
        (idle.wt / ".superlite" / "run-config.json").write_text(json.dumps({**SNAP, "lead": {"idle_minutes": 0}}))
    elif case == "no pid":
        sess.unlink()
    elif case == "dead pid":
        sess.write_text(f"{idle.wt / '.superlite'}\n99999999\n")
    elif case == "no transcript":
        idle.tr.unlink()
    elif case == "no herdr row":
        monkeypatch.setattr(sys.modules["superlite.fleet.cli"].hc, "agents", lambda: [])
    elif case == "unanswered":
        backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, "B1").update({"decisions": [{"questions": [{"question": "Which?"}]}], "answers": {}}))
    elif case == "lock unreadable":
        def boom(p):
            raise OSError("unreadable")
        monkeypatch.setattr(sys.modules["superlite.gitops.ship_lock"], "holder", boom)
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert not [c for c in bk.calls if c[0] in ("text", "stop")]
    assert not get(bk, "B1").get("idle_reprompted")


@pytest.mark.parametrize("owner,want", [(SID, "B1 idle 12 min: re-prompted\n"), ("another-session", "TIMEOUT\n")])
def test_lead_pid_falls_back_to_its_fleet_owner_of_the_same_session(bk, idle, capsys, owner, want):
    (state.home() / "sessions" / SID).unlink()
    (idle.wt / ".superlite" / "fleet.json").write_text(json.dumps({"on": True, "workers": {}, "owner_session": owner, "owner_pid": os.getpid()}))
    assert run(capsys, "wait", "--timeout", "0") == (0, want)


def test_failed_send_parks_at_once(bk, idle, capsys, monkeypatch):
    monkeypatch.setattr(sys.modules["superlite.fleet.io"], "main", lambda argv: bk.calls.append(("text", argv)) or 1)
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: idle 12 min: re-prompt not delivered\n")


def test_start_and_answer_reset_the_idle_keys(bk, capsys, tmp_path):
    wt = running(bk, idle_reprompted=True, idle_at=4000)
    backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, "B1").update({"state": "needs_decision"}))
    (wt / ".superlite" / "question.json").write_text(json.dumps(Q))
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"answers": {"Keep the v1 API?": "Drop"}, "by": "user"}))
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 0
    assert get(bk, "B1")["idle_reprompted"] is False and get(bk, "B1")["idle_at"] == 0
    put(bk, b("B2", ["b.py"], idle_reprompted=True, idle_at=4000))
    assert run(capsys, "start", "B2")[0] == 0
    assert get(bk, "B2")["idle_reprompted"] is False and get(bk, "B2")["idle_at"] == 0


# --- backlog_wait_lag -----------------------------------------------------------------------------------------------

LAST = "Outcome: BLOCKED, tui red Status: BLOCKED"
REC = {"t": 2000, "last": LAST, "transcript": "/x/t.jsonl"}


def fake(monkeypatch, text, read_ms=10000):
    fio = sys.modules["superlite.fleet.io"]
    if callable(text):
        monkeypatch.setattr(fio, "report_text", text, raising=False)
    else:
        monkeypatch.setattr(fio, "report_text", lambda t: text, raising=False)
    monkeypatch.setattr(fio, "READ_MS", read_ms, raising=False)


def texts(bk):
    return [c for c in bk.calls if c[0] == "text"]


def waits_quietly(bk, capsys):
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    x = get(bk, "B1")
    assert x["state"] == "running" and not x.get("reprompted")
    assert not texts(bk) and not any(c[0] in ("stop", "release") for c in bk.calls)


def test_empty_transcript_waits_inside_the_window(bk, capsys, monkeypatch):
    running(bk); bk.stops["W1"] = dict(REC); fake(monkeypatch, "")
    waits_quietly(bk, capsys)


def test_behind_transcript_waits_inside_the_window(bk, capsys, monkeypatch):
    running(bk); bk.stops["W1"] = dict(REC); fake(monkeypatch, "Working on T2.")
    waits_quietly(bk, capsys)


def test_flushed_transcript_parks_on_the_next_round(bk, capsys, monkeypatch):
    running(bk); bk.stops["W1"] = dict(REC); fake(monkeypatch, "")
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    fake(monkeypatch, "Outcome: BLOCKED\n\nStatus: BLOCKED")
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: " + LAST + "\n")


def test_window_over_parks_transcript_unread(bk, capsys, monkeypatch):
    running(bk); bk.stops["W1"] = dict(REC); fake(monkeypatch, "")
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: 12000)
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: " + LAST + " (transcript unread)\n")
    assert get(bk, "B1")["reason"] == LAST + " (transcript unread)"
    assert not texts(bk) and ("release", "B1") in bk.calls and ("stop", ["W1"]) in bk.calls


def test_window_over_without_status_reprompts_as_today(bk, capsys, monkeypatch):
    running(bk); bk.stops["W1"] = {"t": 2000, "last": "PONG", "transcript": "/x/t.jsonl"}; fake(monkeypatch, "")
    monkeypatch.setattr(backlog_run, "_now_ms", lambda: 12000)
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert get(bk, "B1")["reprompted"] is True and len(texts(bk)) == 1


def test_read_ms_comes_from_fleet_io(bk, capsys, monkeypatch):
    running(bk); bk.stops["W1"] = dict(REC); fake(monkeypatch, "", read_ms=2000)
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: " + LAST + " (transcript unread)\n")


def test_needs_decision_text_is_no_lag(bk, capsys, monkeypatch):
    running(bk); bk.stops["W1"] = {"t": 2000, "last": "Status: NEEDS_DECISION", "transcript": "/x/t.jsonl"}
    fake(monkeypatch, "Status: NEEDS_DECISION")
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: Status: NEEDS_DECISION\n")


def test_cut_needs_decision_lags(bk, capsys, monkeypatch):
    running(bk); bk.stops["W1"] = {"t": 2000, "last": "Status: NEEDS_DECISION", "transcript": "/x/t.jsonl"}
    fake(monkeypatch, "Working.")
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert get(bk, "B1")["state"] == "running"


def test_report_text_error_reads_as_empty(bk, capsys, monkeypatch):
    def boom(t):
        raise OSError("gone")
    running(bk); bk.stops["W1"] = dict(REC); fake(monkeypatch, boom)
    waits_quietly(bk, capsys)


def test_no_transcript_is_unchanged(bk, capsys, monkeypatch):
    running(bk); bk.stops["W1"] = {"t": 2000, "last": "Status: BLOCKED"}
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: Status: BLOCKED\n")


@pytest.mark.parametrize("text,last,want", [
    ("", "x", True), ("Status: DONE", "", False), ("work", "Status: BLOCKED", True),
    ("work", "PONG", False), ("work", "Status: NEEDS_DECISION", True)])
def test_lags_table(text, last, want):
    assert backlog_run._lags(text, last) is want


def three(bk):
    wts = []
    for i in (1, 2, 3):
        wt = bk.root / ".claude" / "worktrees" / f"superlite-b{i}-t"; (wt / ".superlite").mkdir(parents=True, exist_ok=True); wts.append(wt)
    put(bk, *[b(f"B{i}", [f"{'abc'[i - 1]}.py"], "running", lead=f"W{i}", agent=f"sl-m-W{i}", worktree=str(wts[i - 1]), since=1000,
                **({"merged": True, "pr": 200 + i, "version": "1.5.8"} if i < 3 else {})) for i in (1, 2, 3)])
    bk.states.update({"sl-m-W1": "done", "sl-m-W2": "working", "sl-m-W3": "working"}); bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    return wts


def hook(monkeypatch, fn):
    n = [0]
    def sleep(s):
        n[0] += 1; fn(n[0])
    monkeypatch.setattr(backlog_run.time, "sleep", sleep)


def ship2(bk, n):
    backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, "B2").update(merged=True, pr=202, version="1.5.8"))
    bk.stops["W2"] = {"t": 2000, "last": "Status: DONE"}; bk.states["sl-m-W2"] = "done"


def test_wait_window_collects_two_ships(bk, capsys, monkeypatch):
    three(bk); backlog_state.update(backlog_state.path(bk.root), lambda d: backlog_state.batch(d, "B3").update(state="shipped"))
    hook(monkeypatch, lambda n: ship2(bk, n))
    rc, out = run(capsys, "wait", "--window", "60", "--poll", "0", "--timeout", "60")
    assert rc == 0 and [x.split()[:2] for x in out.splitlines()[:2]] == [["B1", "shipped"], ["B2", "shipped"]]
    assert len(out.splitlines()) == 2


def test_wait_window_returns_at_once_on_needs_decision(bk, capsys, monkeypatch):
    wts = three(bk)
    def ask(n):
        (wts[1] / ".superlite" / "question.json").write_text(json.dumps(Q)); bk.stops["W2"] = {"t": 2000, "last": "Status: NEEDS_DECISION"}
    hook(monkeypatch, ask)
    rc, out = run(capsys, "wait", "--window", "60", "--poll", "0", "--timeout", "60")
    assert rc == 0 and [x.split()[:2] for x in out.splitlines()] == [["B1", "shipped"], ["B2", "needs_decision"]]


def test_wait_without_window_returns_at_first_line(bk, capsys, monkeypatch):
    three(bk)
    hook(monkeypatch, lambda n: ship2(bk, n))
    rc, out = run(capsys, "wait", "--poll", "0", "--timeout", "60")
    assert rc == 0 and [x.split()[:2] for x in out.splitlines()] == [["B1", "shipped"]]


# --- backlog_wait_question ------------------------------------------------------------------------------------------

def qfile(wt, obj):
    p = wt / ".superlite" / "question.json"
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj))
    return p


def test_wait_cuts_header_and_label_and_names_each_cut(bk, capsys):
    wt = running(bk)
    obj = copy.deepcopy(Q)
    obj["questions"][0]["header"] = "Compatibility"
    obj["questions"][0]["options"][0]["label"] = "k" * 70 + " (Recommended)"
    q = qfile(wt, obj)
    bk.stops["W1"] = {"t": 2000, "last": "Status: NEEDS_DECISION"}
    assert run(capsys, "wait", "--timeout", "0") == (0, f'B1 needs_decision question={q}\n'
        'B1 shortened: "Keep the v1 API?" header: 13 -> 12 characters\n'
        'B1 shortened: "Keep the v1 API?" option 1 label: 84 -> 60 characters\n')
    assert get(bk, "B1")["state"] == "needs_decision" and json.loads(q.read_text()) == obj
    assert not texts(bk) and not any(c[0] == "stop" for c in bk.calls)


def test_wait_sends_an_over_long_question_back_once(bk, capsys):
    wt = running(bk)
    bad = copy.deepcopy(Q)
    bad["questions"][0]["question"] = "a" * 320
    q = qfile(wt, bad)
    bk.stops["W1"] = {"t": 2000, "last": "Status: NEEDS_DECISION"}
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    x = get(bk, "B1")
    assert x["state"] == "running" and x["question_reprompted"] is True and x["since"] == 5000
    assert len(texts(bk)) == 1
    t = texts(bk)[0][1]
    assert t[:3] == ["send", "W1", "--text"] and t[4:] == ["--plan", str(bk.sd)]
    assert "q1 question: 1 to 300 characters" in t[3] and "1 to 12" in t[3] and "Status: NEEDS_DECISION" in t[3]
    assert not any(c[0] in ("stop", "release") for c in bk.calls)
    qfile(wt, Q)
    bk.stops["W1"] = {"t": 6000, "last": "Status: NEEDS_DECISION"}
    assert run(capsys, "wait", "--timeout", "0") == (0, f"B1 needs_decision question={q}\n")


def test_wait_parks_on_the_second_invalid_file(bk, capsys):
    wt = running(bk)
    qfile(wt, {"questions": []})
    bk.stops["W1"] = {"t": 2000, "last": "Status: NEEDS_DECISION"}
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    qfile(wt, {"questions": []})
    bk.stops["W1"] = {"t": 6000, "last": "Status: NEEDS_DECISION"}
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: invalid question.json: questions: 1 to 4 entries\n")
    assert ("stop", ["W1"]) in bk.calls and ("release", "B1") in bk.calls and len(texts(bk)) == 1


def test_wait_parks_when_the_question_fix_cannot_be_sent(bk, capsys):
    wt = running(bk)
    bad = copy.deepcopy(Q)
    bad["questions"][0]["question"] = "a" * 320
    qfile(wt, bad)
    bk.stops["W1"] = {"t": 2000, "last": "Status: NEEDS_DECISION"}
    sys.modules["superlite.fleet.io"].main = lambda argv: 1
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: invalid question.json: q1 question: 1 to 300 characters\n")


def test_wait_not_json_is_sent_back_then_parks(bk, capsys):
    wt = running(bk)
    qfile(wt, "{")
    bk.stops["W1"] = {"t": 2000, "last": "Status: NEEDS_DECISION"}
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    assert "not JSON" in texts(bk)[0][1][3]
    qfile(wt, "{")
    bk.stops["W1"] = {"t": 6000, "last": "Status: NEEDS_DECISION"}
    assert run(capsys, "wait", "--timeout", "0") == (0, "B1 parked: invalid question.json: not JSON\n")


def test_start_and_answer_reset_the_question_reprompt(bk, capsys, tmp_path):
    wt = running(bk, question_reprompted=True)
    from helpers.backlog import bs
    bs.update(bs.path(bk.root), lambda d: bs.batch(d, "B1").update({"state": "needs_decision"}))
    qfile(wt, Q)
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"answers": {"Keep the v1 API?": "Drop"}, "by": "user"}))
    assert run(capsys, "answer", "B1", "--file", str(f))[0] == 0
    assert get(bk, "B1")["question_reprompted"] is False
    put(bk, b("B2", ["b.py"], question_reprompted=True))
    assert run(capsys, "start", "B2")[0] == 0
    assert get(bk, "B2")["question_reprompted"] is False


# --- backlog_wiring_1308_1316 ---------------------------------------------------------------------------------------
# backlog status passes the state dir; triage and proposal reads name a JSON error (#1308, #1316).

BROKEN = '```json\n{"batches": [{"id": "B1", "files": ["\\.github/x.yml"]}]}\n```'
PATH_FIX = "Invalid \\escape: line"


def test_cmd_status_passes_state_dir(bk_wiring, capsys, monkeypatch):
    seen = {}

    def lines(d, all_=False, sd=None):
        seen["sd"] = sd
        return ["backlog: stub"]
    monkeypatch.setattr(bs, "status_lines", lines)
    cli(capsys, "status")
    assert seen["sd"] == bk_wiring.root / ".superlite"


def test_status_shows_question_hint(bk_wiring, capsys, tmp_path):
    wt = tmp_path / "wt"
    q = wt / ".superlite" / "question.json"
    q.parent.mkdir(parents=True)
    q.write_text("{}")
    os.utime(q, (2.0, 2.0))
    cli(capsys, "plan")
    bs.update(bs.path(bk_wiring.root), lambda d: bs.batch(d, "B1").update({"state": "running", "lead": "W2", "since": 1000, "worktree": str(wt)}))
    rc, out = cli(capsys, "status")
    assert "lead W2 wrote question.json, still running: sl backlog wait" in out


def triage(bk, report):
    """_triage with the worker stubbed; the report file holds `report`."""
    rp = bk.sd / "fleet" / "reports" / "triage.md"
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(report)
    sys.modules["superlite.fleet.io"].wait = lambda sd, ids, ms: [{"id": ids[0], "status": "DONE"}]
    sys.modules["superlite.fleet.io"].send_brief = lambda *a, **k: None
    return bl._triage(bk.sd, bk.root, [{"number": 1, "title": "One", "body": "b"}], "o/r", "standard", 1), rp


def test_triage_blocked_names_error(bk_wiring):
    (prop, err), rp = triage(bk_wiring, "Status: DONE\n" + BROKEN)
    assert prop is None and len(err) == 1
    assert err[0].startswith("BLOCKED: proposal block is not valid JSON: ") and PATH_FIX in err[0]
    assert err[0].endswith(f"repair it in {rp} and run sl backlog plan --proposal {rp}")


def broken_worker(bk):
    """The triage worker writes the broken block; the report path."""
    rp = bk.sd / "fleet" / "reports" / "triage.md"

    def wait(sd, ids, ms):
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text("Status: DONE\n" + BROKEN)
        return [{"id": ids[0], "status": "DONE"}]
    sys.modules["superlite.fleet.io"].wait = wait
    return rp


def test_added_plan_repair_command_works_with_the_named_flags(bk_wiring, capsys):
    bk_wiring.batches = [{**BATCH, "issues": [1]}]
    assert cli(capsys, "plan")[0] == 0
    rp = broken_worker(bk_wiring)
    rc, out = cli(capsys, "plan", "--issues", "#2", "--add")
    lines = out.splitlines()
    assert rc == 3 and lines[-2].endswith(f"run sl backlog plan --proposal {rp}")
    assert lines[-1] == "keep this plan's flags on that command: --issues '#2' --add"
    rp.write_text("Status: DONE\n```json\n" + json.dumps({"batches": [{**BATCH, "id": "B2", "issues": [2]}]}) + "\n```")
    rc, out = cli(capsys, "plan", "--proposal", str(rp), *shlex.split(lines[-1].split(": ", 1)[1]))
    assert rc == 0 and [b["issues"] for b in load(bk_wiring)["batches"]] == [[1], [2]]


def test_reset_plan_repair_names_every_flag(bk_wiring, capsys):
    broken_worker(bk_wiring)
    rc, out = cli(capsys, "plan", "--reset", "--max-batches", "3", "--github")
    assert rc == 3 and out.splitlines()[-1] == "keep this plan's flags on that command: --max-batches 3 --reset --github"


def test_plain_plan_repair_adds_no_flag_line(bk_wiring, capsys):
    rp = broken_worker(bk_wiring)
    rc, out = cli(capsys, "plan")
    assert rc == 3 and out.splitlines()[-1].endswith(f"run sl backlog plan --proposal {rp}")


def test_triage_without_block_keeps_message(bk_wiring):
    (prop, err), _ = triage(bk_wiring, "Status: DONE\nnothing")
    assert prop is None and err == ["BLOCKED: no proposal block in the triage report"]


def test_read_proposal_names_error(tmp_path):
    f = tmp_path / "p.md"
    f.write_text(BROKEN)
    o, err = bl._read_proposal(str(f))
    assert o is None and err.startswith(f"BLOCKED: proposal {f} is not valid JSON: ") and PATH_FIX in err


def test_read_proposal_no_object_keeps_message(tmp_path):
    f = tmp_path / "p.json"
    f.write_text("[]")
    assert bl._read_proposal(str(f)) == (None, f"BLOCKED: proposal {f} holds no JSON object")


def test_briefs_of_one_start_round_list_each_other_as_started(run_bk, capsys, monkeypatch, tmp_path):
    """A start --cap 2 round and a later build handover never list a starting batch as unstarted (#1294)."""
    monkeypatch.setitem(sys.modules, "superlite.backlog.brief", backlog_brief)  # the fixture's stub writes no file lines
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "run-configs.json").write_text(json.dumps({"configs": {"default": {"lead": {"build_model": "sonnet", "build_effort": "high"}}}}))
    put(run_bk, batch("B1", ["a.py"]), batch("B2", ["b.py"]), batch("B3", ["c.py"]))
    # the snapshot the start route takes before cmd_start: every batch still planned
    monkeypatch.setattr(backlog_brief, "STANDING", {"note": "", "owned": bl.open_batches(bs.load(bs.path(run_bk.root)))})
    assert run(capsys, "start", "--cap", "2")[0] == 0

    def check(bid, other, name="lead.md"):
        wt = run_bk.root / ".claude" / "worktrees" / f"superlite-{bid.lower()}-t"
        lines = (wt / ".superlite" / "briefs" / name).read_text().splitlines()
        started = next(x for x in lines if x.startswith(backlog_brief.STARTED_LINE))
        later = next(x for x in lines if x.startswith(backlog_brief.LATER_LINE))
        assert f"{other} (running) " in started and "B3" not in started
        assert later == backlog_brief.LATER_LINE + "B3 (planned) c.py."

    check("B1", "B2")
    check("B2", "B1")

    wt = run_bk.root / ".claude" / "worktrees" / "superlite-b1-t"
    (wt / ".superlite" / "run-config.json").write_text(json.dumps(br.run_config.resolve(None, run_bk.root)))
    monkeypatch.setattr(br, "plan_errors", lambda w, p: [])
    run_bk.states["sl-m-W1"] = "done"
    run_bk.stops["W1"] = {"t": 6000, "last": "Status: DONE planned: docs/plans/p.md"}
    assert "B1 building lead=W3" in run(capsys, "wait", "--timeout", "0")[1]
    check("B1", "B2", "lead-build.md")
