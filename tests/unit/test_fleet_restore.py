"""Fleet restore, resume, rearm and follow."""
from __future__ import annotations

import json
import os
import pytest
import shutil
import threading
import time
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from helpers import SCRIPTS
from helpers.fleet import FakeHerdr, fleet, fleet_io_world, io, world

from unit.fleet_support import Fake, HE, idle_agent, SL, w, worker, World

from superlite.core import state
from superlite.core.stores import fleet as stores_fleet
from superlite.fleet import (
    cli as fleet_cli, io as fleet_io, panes as fleet_panes, rearm as fleet_rearm, report as fleet_report,
    restore as fleet_restore, resume as fleet_resume, state as fleet_state, wire as fleet_wire,
)
from superlite.testing import gui_session


# --- fleet_claim_1311 -----------------------------------------------------------------------------------------------
# #1311: two runs of one session turning fleet on at once never pick one session folder; a vanished worker record raises Gone.

@pytest.fixture
def _sid(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)


def run(tmp_path, name):
    d = tmp_path / name / ".superlite"; d.mkdir(parents=True); (d / "stable.json").write_text("{}"); return d


@pytest.mark.usefixtures("_sid")
def test_concurrent_set_on_takes_two_folders(tmp_path, monkeypatch):
    A, B = run(tmp_path, "A"), run(tmp_path, "B")
    paused, go = threading.Event(), threading.Event()
    real, fleets, hit = fleet_state.save, state.home() / "fleets", []

    def save(sd, data):
        if threading.current_thread().name == "A" and not hit and fleets in Path(fleet_state.path(sd)).parents:
            hit.append(1); paused.set(); go.wait(10)
        return real(sd, data)

    monkeypatch.setattr(fleet_state, "save", save)
    ta = threading.Thread(target=fleet_state.set_on, args=(A, "a", []), name="A")
    tb = threading.Thread(target=fleet_state.set_on, args=(B, "b", []), name="B")
    ta.start(); assert paused.wait(10)
    tb.start(); tb.join(1)
    go.set(); ta.join(10); tb.join(10)
    assert {fleet_state.path(A).parent.name, fleet_state.path(B).parent.name} == {"s1", "s1-2"}
    assert fleet_state.load(A)["label"] == "a" and fleet_state.load(B)["label"] == "b"
    assert fleet_state.is_on(A) and fleet_state.is_on(B)


@pytest.mark.usefixtures("_sid")
def test_claim_blocks_the_same_session_only():
    inside, free, entered = threading.Event(), threading.Event(), threading.Event()

    def hold():
        with fleet_state.claim("s1"):
            inside.set(); free.wait(10)

    def wait():
        with fleet_state.claim("s1"):
            entered.set()

    x = threading.Thread(target=hold); x.start(); assert inside.wait(10)
    y = threading.Thread(target=wait); y.start()
    assert not entered.wait(0.5)
    with fleet_state.claim("s2"):
        pass
    free.set()
    assert entered.wait(5)
    x.join(10); y.join(10)


@pytest.mark.usefixtures("_sid")
def test_claim_lock_lives_with_the_session_pointer(tmp_path):
    fleet_state.set_on(run(tmp_path, "A"), "x", [])
    assert (state.home() / "sessions" / "s1.fleet.lock").is_file()


@pytest.mark.usefixtures("_sid")
def test_set_on_without_session_id(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    A = run(tmp_path, "A")
    fleet_state.set_on(A, "x", [])
    assert (A / "fleet.json").is_file() and not (A / "fleet.json").is_symlink()
    assert fleet_state.is_on(A)
    assert not list((state.home() / "sessions").glob("*.fleet.lock"))


@pytest.mark.usefixtures("_sid")
def test_set_state_missing_worker_raises_gone(tmp_path):
    A = run(tmp_path, "A")
    fleet_state.set_on(A, "x", [])
    with pytest.raises(fleet_state.Gone) as e:
        fleet_state.set_state(A, "W8", "ready")
    assert isinstance(e.value, KeyError) and e.value.wid == "W8" and e.value.file == fleet_state.path(A)
    assert str(e.value) == f"W8 has no record in {fleet_state.path(A)} any more"


@pytest.mark.usefixtures("_sid")
def test_set_state_existing_worker_unchanged(tmp_path):
    A = run(tmp_path, "A")
    fleet_state.set_on(A, "x", [])
    fleet_state.add_worker(A, "W1", "p1", "claude1", "implementer", "sonnet")
    w = fleet_state.set_state(A, "W1", "ready", "T3")
    assert w["state"] == "ready" and w["task"] == "T3"


@pytest.mark.usefixtures("_sid")
def test_set_on_with_an_unusable_claim_lock_keeps_the_run_file(tmp_path):
    A = run(tmp_path, "A")
    state.home().mkdir(parents=True, exist_ok=True)
    (state.home() / "sessions").write_text("")  # a file where the folder belongs: the lock cannot be opened
    fleet_state.set_on(A, "x", [])
    assert (A / "fleet.json").is_file() and not (A / "fleet.json").is_symlink()  # unguarded, no session folder is picked
    assert fleet_state.is_on(A) and fleet_state.load(A)["label"] == "x"


# --- fleet_follow_580 -----------------------------------------------------------------------------------------------

@pytest.fixture
def _nosid(monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)


def folder(tmp_path, name):
    d = tmp_path / name; d.mkdir(); return d


def fleet_follow(d, **kw):
    fleet_state.save(d, {**fleet_state.default(), "on": True, "owner_session": "s1", **kw})


def pointer(sid):
    from superlite.core import state
    return state.home() / "sessions" / f"{sid}.fleet"


@pytest.mark.usefixtures("_nosid")
def test_remember_writes_pointer(tmp_path):
    W = folder(tmp_path, "W")
    p = fleet_state.remember(W, "s1")
    assert p == pointer("s1") and p.read_text() == str(W.resolve()) + "\n"


@pytest.mark.usefixtures("_nosid")
def test_remember_without_session_is_none(tmp_path):
    W = folder(tmp_path, "W")
    assert fleet_state.remember(W) is None and not pointer("s1").exists()


@pytest.mark.usefixtures("_nosid")
def test_session_fleet_owned(tmp_path):
    S = folder(tmp_path, "S"); fleet_follow(S); fleet_state.remember(S, "s1")
    assert fleet_state.session_fleet("s1") == S.resolve()


@pytest.mark.usefixtures("_nosid")
def test_session_fleet_other_owner(tmp_path):
    S = folder(tmp_path, "S"); fleet_follow(S, owner_session="s2"); fleet_state.remember(S, "s1")
    assert fleet_state.session_fleet("s1") is None


@pytest.mark.usefixtures("_nosid")
def test_home_follows_moved_to(tmp_path):
    S = folder(tmp_path, "S"); W = folder(tmp_path, "W")
    fleet_state.save(S, {**fleet_state.default(), "moved_to": str(W)}); fleet_follow(W)
    assert fleet_state.home(S) == W


@pytest.mark.usefixtures("_nosid")
def test_home_of_on_folder(tmp_path):
    W = folder(tmp_path, "W"); fleet_follow(W)
    assert fleet_state.home(W) == Path(W)


@pytest.mark.usefixtures("_nosid")
def test_follow_moves_fleet(tmp_path):
    S = folder(tmp_path, "S"); W = folder(tmp_path, "W"); (W / "stable.json").write_text("{}")
    fleet_follow(S, workers={"W1": {"state": "busy", "task": "R1"}}); fleet_state.remember(S, "s1")
    r = fleet_state.follow(W, "s1")
    assert (r["from"], r["to"], r["workers"]) == (str(S.resolve()), str(W.resolve()), 1)
    assert fleet_state.is_on(W) and fleet_state.load(W)["workers"]["W1"]["state_dir"] == str(S.resolve())
    assert (S / "fleet.json").is_symlink() and (W / "fleet.json").is_symlink() and "moved_to" not in fleet_state.load(S)
    assert fleet_state.path(S) == fleet_state.path(W) and fleet_state.session_fleet("s1") == fleet_state.path(W).parent


@pytest.mark.usefixtures("_nosid")
def test_follow_noop_when_target_on(tmp_path):
    S = folder(tmp_path, "S"); W = folder(tmp_path, "W")
    fleet_follow(S); fleet_follow(W); fleet_state.remember(S, "s1")
    assert fleet_state.follow(W, "s1") is None


@pytest.mark.usefixtures("_nosid")
def test_follow_fallback(tmp_path):
    S = folder(tmp_path, "S"); W = folder(tmp_path, "W"); (W / "stable.json").write_text("{}")
    fleet_follow(S, workers={"W1": {"state": "busy", "task": "R1"}})
    r = fleet_state.follow(W, "s1", fallback=S)
    assert (r["from"], r["to"], r["workers"]) == (str(S.resolve()), str(W.resolve()), 1)
    assert (S / "fleet.json").is_symlink() and (W / "fleet.json").is_symlink() and fleet_state.path(S) == fleet_state.path(W)
    assert fleet_state.load(W)["workers"]["W1"]["state_dir"] == str(S.resolve())


@pytest.mark.usefixtures("_nosid")
def test_follow_copies_no_report_and_keeps_the_target_one(tmp_path):
    S = folder(tmp_path, "S"); W = folder(tmp_path, "W"); (W / "stable.json").write_text("{}")
    fleet_follow(S); fleet_state.remember(S, "s1")
    (S / "fleet" / "reports").mkdir(parents=True); (S / "fleet" / "reports" / "R1.md").write_text("old")
    (S / "fleet" / "reports" / "R2.md").write_text("two")
    (W / "fleet" / "reports").mkdir(parents=True); (W / "fleet" / "reports" / "R1.md").write_text("new")
    assert fleet_state.follow(W, "s1") is not None
    assert (W / "fleet" / "reports" / "R1.md").read_text() == "new"
    assert not (W / "fleet" / "reports" / "R2.md").exists()


@pytest.mark.usefixtures("_nosid")
def test_follow_skips_a_running_lead(tmp_path):
    S = folder(tmp_path, "S"); W = folder(tmp_path, "W")
    fleet_follow(S, workers={"L": {"role": "lead", "state": "busy"}}); fleet_state.remember(S, "s1")
    before = fleet_state.path(S).read_text()
    assert fleet_state.follow(W, "s1") is None
    assert fleet_state.path(S).read_text() == before and not fleet_state.path(W).exists()


@pytest.mark.usefixtures("_nosid")
def test_follow_twice_is_a_no_op(tmp_path):
    S = folder(tmp_path, "S"); W = folder(tmp_path, "W"); (W / "stable.json").write_text("{}")
    fleet_follow(S); fleet_state.remember(S, "s1")
    assert fleet_state.follow(W, "s1") is not None
    assert fleet_state.follow(W, "s1") is None


@pytest.mark.usefixtures("_nosid")
def test_follow_needs_a_session_id(tmp_path):
    S = folder(tmp_path, "S"); W = folder(tmp_path, "W"); fleet_follow(S)
    assert fleet_state.follow(W) is None


@pytest.mark.usefixtures("_nosid")
def test_add_worker_records_state_dir(tmp_path):
    W = folder(tmp_path, "W"); fleet_state.set_on(W, "x", [])
    w = fleet_state.add_worker(W, "W1", "p", "a", "g", "t")
    assert w["state_dir"] == str(W.resolve())


@pytest.mark.usefixtures("_nosid")
def test_set_on_remembers_and_drops_moved_to(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    W = folder(tmp_path, "W")
    fleet_state.save(W, {**fleet_state.default(), "moved_to": "/elsewhere"})
    fleet_state.set_on(W, "x", [])
    assert "moved_to" not in fleet_state.load(W)
    from superlite.core import state
    assert pointer("s1").read_text() == str((state.home() / "fleets" / "s1").resolve()) + "\n"


@pytest.mark.usefixtures("_nosid")
def test_follow_link_failure_leaves_source_the_only_fleet(tmp_path, monkeypatch):
    S = folder(tmp_path, "S"); W = folder(tmp_path, "W")
    fleet_follow(S, workers={"W1": {"state": "busy", "task": "R1"}}); fleet_state.remember(S, "s1")
    def boom(sd, h):
        raise OSError("read-only")
    monkeypatch.setattr(fleet_state, "link", boom)
    assert fleet_state.follow(W, "s1") is None
    assert not fleet_state.is_on(W) and fleet_state.is_on(S) and not (S / "fleet.json").is_symlink() and "moved_to" not in fleet_state.load(S)


# --- fleet_follow_cli_580 -------------------------------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch):
    for v in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr(fleet_panes, "agent_gone", lambda *a, **k: False)


def run_follow_cli(tmp_path, name):
    d = tmp_path / name / ".superlite"; d.mkdir(parents=True); return d


def session_fleet_in(S, sid="s1", workers=None):
    fleet_state.save(S, {**fleet_state.default(), "on": True, "owner_session": sid,
                "workers": workers if workers is not None else {"W1": {"name": "sl-a", "state": "busy", "task": "R1", "account": "x", "pane_id": "p"}}})
    fleet_state.remember(S, sid)


@pytest.mark.usefixtures("env")
def test_status_after_lint_bind_shows_busy_workers(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    S, W = run_follow_cli(tmp_path, "S"), run_follow_cli(tmp_path, "W")
    state.bind(S); session_fleet_in(S)
    state.bind(W)
    capsys.readouterr()
    assert fleet_cli.main(["status", "--plan", str(W)]) == 0
    out = capsys.readouterr().out
    assert "fleet: off" not in out and any(l.startswith("W1 busy") for l in out.splitlines())


@pytest.mark.usefixtures("env")
def test_wait_delegation_follows_first(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    S, W = run_follow_cli(tmp_path, "S"), run_follow_cli(tmp_path, "W")
    (W / "stable.json").write_text("{}")
    session_fleet_in(S)
    seen = []
    from superlite.fleet import io as fleet_io
    monkeypatch.setattr(fleet_io, "main", lambda argv: seen.append(fleet_state.is_on(W)) or 0)
    assert fleet_cli.main(["wait", "--plan", str(W)]) == 0
    assert seen == [True]
    home = (state.home() / "fleets" / "s1").resolve()
    err = capsys.readouterr().err
    assert f"fleet: this session's fleet moved from {S.resolve()} to {home} (1 workers)" in err
    assert f"fleet: this session's fleet in {home} now also serves {W.resolve()} (1 workers)" in err


@pytest.mark.usefixtures("env")
def test_fleet_on_elsewhere_follows_then_turns_on(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    S, W = run_follow_cli(tmp_path, "S"), run_follow_cli(tmp_path, "W")
    session_fleet_in(S)
    assert fleet_cli.main(["on", "--plan", str(W)]) == 0
    assert "W1" in fleet_state.load(W)["workers"] and fleet_state.is_on(W)


@pytest.mark.usefixtures("env")
def test_status_names_moved_stub(tmp_path, capsys):
    S, W = run_follow_cli(tmp_path, "S"), run_follow_cli(tmp_path, "W")
    fleet_state.save(S, {**fleet_state.default(), "moved_to": str(W)})
    assert fleet_cli.main(["status", "--plan", str(S)]) == 0
    assert f"fleet: off (moved to {W})" in capsys.readouterr().out


@pytest.mark.usefixtures("env")
def test_spawn_blocked_names_moved_to(tmp_path, capsys):
    S, W = run_follow_cli(tmp_path, "S"), run_follow_cli(tmp_path, "W")
    fleet_state.save(S, {**fleet_state.default(), "moved_to": str(W)})
    assert fleet_cli.main(["spawn", "--plan", str(S)]) == 3
    out = capsys.readouterr().out
    assert out.startswith("BLOCKED:") and out.strip().endswith(f"; this fleet moved to {W}: pass --plan {W}")


@pytest.mark.usefixtures("env")
def test_name_does_not_follow(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    S, W = run_follow_cli(tmp_path, "S"), run_follow_cli(tmp_path, "W")
    session_fleet_in(S)
    assert fleet_cli.main(["name", "--plan", str(W)]) == 0
    assert fleet_state.is_on(S) and not fleet_state.is_on(W)


@pytest.mark.usefixtures("env")
def test_bind_without_fleet_prints_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    S, W = run_follow_cli(tmp_path, "S"), run_follow_cli(tmp_path, "W")
    state.bind(S); state.bind(W)
    assert capsys.readouterr().err == ""


# --- fleet_plan_folder_707 ------------------------------------------------------------------------------------------
# #707: --plan names a missing state folder -> exit 2; bare `.superlite` walks to the nearest run; the fleet follows only into a run.

def repo(tmp_path, run=True):
    r = tmp_path / "repo"
    (r / ".git").mkdir(parents=True)
    if run:
        (r / ".superlite").mkdir()
        (r / ".superlite" / "orchestrator.json").write_text("{}")
    return r


def cd(monkeypatch, d):
    d.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(d)
    monkeypatch.setenv("PWD", str(d))


def session_fleet(S, sid="s1"):
    S.mkdir(parents=True, exist_ok=True)
    fleet_state.save(S, {**fleet_state.default(), "on": True, "owner_session": sid,
                "workers": {"W1": {"name": "sl-a", "state": "busy", "task": "R1", "account": "x", "pane_id": "p"}}})
    fleet_state.remember(S, sid)


@pytest.mark.usefixtures("env")
def test_status_from_empty_subfolder_reads_the_top_run(tmp_path, monkeypatch, capsys):
    r = repo(tmp_path)
    fleet_state.save(r / ".superlite", {**fleet_state.default(), "on": True, "workers": {"W1": {"state": "ready", "task": None}}})
    cwd = r / ".superlite" / "fleet" / "reports"
    cd(monkeypatch, cwd)
    assert fleet_cli.main(["status", "--plan", ".superlite"]) == 0
    assert any(l.startswith("W1") for l in capsys.readouterr().out.splitlines())
    assert not (cwd / ".superlite").exists()


@pytest.mark.usefixtures("env")
def test_status_from_subfolder_without_any_run_exits_2(tmp_path, monkeypatch, capsys):
    r = repo(tmp_path, run=False)
    cwd = r / "a" / "b"
    cd(monkeypatch, cwd)
    assert fleet_cli.main(["status", "--plan", ".superlite"]) == 2
    assert capsys.readouterr().err == f"error: --plan .superlite: no run state at {(cwd / '.superlite').resolve()}\n"
    assert not (cwd / ".superlite").exists()


@pytest.mark.usefixtures("env")
@pytest.mark.parametrize("argv", [["off"], ["status"], ["spawn", "--role", "research"], ["stop", "--all"], ["report", "W1"],
                                  ["send", "W1", "--text", "hi"], ["keys", "W1", "y"], ["wait"], ["run", "--layer", "tui"], ["restore"]])
def test_missing_folder_refused_by_every_subcommand_but_on_and_name(tmp_path, capsys, argv):
    M = tmp_path / "x" / ".superlite"
    assert fleet_cli.main(argv + ["--plan", str(M)]) == 2
    assert capsys.readouterr().err == f"error: --plan {M}: no run state at {M.resolve()}\n"
    assert not (tmp_path / "x").exists()


@pytest.mark.usefixtures("env")
def test_name_with_missing_folder_still_prints(tmp_path, capsys):
    M = tmp_path / "x" / ".superlite"
    assert fleet_cli.main(["name", "T1", "--plan", str(M)]) == 0
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1 and out.startswith("sl:")
    assert not M.exists()


@pytest.mark.usefixtures("env")
def test_on_creates_the_missing_folder_and_takes_the_fleet(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    S, N = tmp_path / "S" / ".superlite", tmp_path / "N" / ".superlite"
    session_fleet(S)
    assert fleet_cli.main(["on", "--plan", str(N)]) == 0
    assert fleet_state.is_on(N) and "W1" in fleet_state.load(N)["workers"]
    assert "fleet: this session's fleet moved from" in capsys.readouterr().err


@pytest.mark.usefixtures("env")
def test_fleet_never_moves_into_a_missing_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    S, N = tmp_path / "S" / ".superlite", tmp_path / "N" / ".superlite"
    session_fleet(S)
    assert fleet_cli.main(["status", "--plan", str(N)]) == 2
    assert fleet_state.is_on(S) and "moved_to" not in fleet_state.load(S)
    assert not N.exists()
    assert "moved" not in capsys.readouterr().err


@pytest.mark.usefixtures("env")
def test_follow_into_a_folder_without_run_state_is_none(tmp_path):
    S, W = tmp_path / "S" / ".superlite", tmp_path / "W"
    session_fleet(S)
    W.mkdir()
    before = fleet_state.load(S)
    assert fleet_state.follow(W, "s1") is None
    assert not fleet_state.path(W).exists()
    assert fleet_state.load(S) == before
    r = fleet_state.follow(W, "s1", named=True)
    assert r and r["to"] == str(W.resolve())


@pytest.mark.usefixtures("env")
@pytest.mark.parametrize("marker", ["stable.json", "orchestrator.json", "session", "fleet.json"])
def test_follow_into_a_run_moves(tmp_path, marker):
    S, W = tmp_path / "S" / ".superlite", tmp_path / "W"
    session_fleet(S)
    W.mkdir()
    (W / marker).write_text('{"on": false}' if marker == "fleet.json" else "{}")
    r = fleet_state.follow(W, "s1")
    assert (r["from"], r["to"], r["workers"]) == (str(S.resolve()), str(W.resolve()), 1)
    assert (W / "fleet.json").is_symlink()


@pytest.mark.usefixtures("env")
def test_plan_dir_bare_value_walks_to_nearest_run(tmp_path, monkeypatch):
    r = repo(tmp_path)
    (r / "a" / ".superlite").mkdir(parents=True)
    (r / "a" / ".superlite" / "session").write_text("s\n")
    cd(monkeypatch, r / "a" / "b" / "c")
    assert state.plan_dir(".superlite").resolve() == (r / "a" / ".superlite").resolve()
    (r / "a" / ".superlite" / "session").unlink()
    assert state.plan_dir(".superlite").resolve() == (r / ".superlite").resolve()
    assert state.plan_dir("./.superlite").resolve() == (r / ".superlite").resolve()


@pytest.mark.usefixtures("env")
def test_plan_dir_own_run_wins_and_other_values_unchanged(tmp_path, monkeypatch):
    r = repo(tmp_path)
    (r / "a" / ".superlite").mkdir(parents=True)
    (r / "a" / ".superlite" / "stable.json").write_text("{}")
    cd(monkeypatch, r / "a")
    assert state.plan_dir(".superlite") == r / "a" / ".superlite"
    cd(monkeypatch, r / "b")
    assert state.plan_dir(str(r / "b" / ".superlite")) == r / "b" / ".superlite"
    assert state.plan_dir("x/.superlite") == r / "b" / "x" / ".superlite"


@pytest.mark.usefixtures("env")
def test_plan_dir_walk_stops_at_the_checkout_top(tmp_path, monkeypatch):
    outer = tmp_path / "outer"
    (outer / ".superlite").mkdir(parents=True)
    (outer / ".superlite" / "stable.json").write_text("{}")
    (outer / "inner" / ".git").mkdir(parents=True)
    cwd = outer / "inner" / "sub"
    cd(monkeypatch, cwd)
    assert state.plan_dir(".superlite").resolve() == (cwd / ".superlite").resolve()


@pytest.mark.usefixtures("env")
def test_holds_run_state(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(); b.mkdir(); (b / "briefs").mkdir()
    (a / "orchestrator.json").write_text("{}")
    (b / "run-config.json").write_text("{}")
    assert state.holds_run_state(a) is True
    assert state.holds_run_state(b) is False
    assert state.holds_run_state(tmp_path / "missing") is False


@pytest.mark.usefixtures("env")
@pytest.mark.parametrize("value", [".superlite/", "./.superlite/", "a/../.superlite"])
def test_plan_dir_bare_value_with_trailing_slash_walks(tmp_path, monkeypatch, value):
    r = repo(tmp_path)
    cd(monkeypatch, r / "a" / "b")
    (r / "a" / "b").mkdir(parents=True, exist_ok=True)
    assert state.plan_dir(value).resolve() == (r / ".superlite").resolve()


@pytest.mark.usefixtures("env")
def test_file_named_superlite_is_not_a_state_folder(tmp_path, capsys):
    f = tmp_path / "x" / ".superlite"
    f.parent.mkdir()
    f.write_text("")
    assert fleet_cli.main(["status", "--plan", str(f)]) == 2
    assert capsys.readouterr().err == f"error: --plan {f}: no run state at {f.resolve()}\n"


# --- fleet_pointer_1464 ---------------------------------------------------------------------------------------------
# #1464: the session's fleet pointer stays on its first live fleet; an off of the pointed fleet hands it to the next one.

DOCS = Path(__file__).resolve().parents[2] / "docs" / "fleet.md"


@pytest.fixture
def _sid_pointer(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)


def home(name="s1"):
    return (state.home() / "fleets" / name).resolve()


def same(a, b):
    return Path(a).resolve() == Path(b).resolve()


def ptr(x):
    return fleet_state.pointer_path("s1").read_text() == f"{x}\n"


def lead(a, st):
    with fleet_state.locked(a):
        d = fleet_state.load(a); d["workers"]["L"] = {"role": "lead", "state": st}; fleet_state.save(a, d)


def two(tmp_path):
    A, B = run(tmp_path, "A"), run(tmp_path, "B")
    fleet_state.set_on(A, "a", [])
    lead(A, "busy")
    fleet_state.set_on(B, "b", [])
    assert same(fleet_state.path(B).parent, home("s1-2"))
    return A, B


@pytest.mark.usefixtures("_sid_pointer")
def test_second_fleet_on_keeps_the_pointer(tmp_path):
    A, B = two(tmp_path)
    assert ptr(home())
    assert same(fleet_state.session_fleet("s1"), home())
    assert fleet_state.path(B) == home("s1-2") / "fleet.json"


@pytest.mark.usefixtures("_sid_pointer")
def test_a_later_follow_serves_the_first_fleet(tmp_path):
    A, B = two(tmp_path)
    C = run(tmp_path, "C")
    assert fleet_state.follow(C, "s1") is None and not (C / "fleet.json").exists()
    lead(A, "stopped")
    assert fleet_state.follow(C, "s1")["home"] == str(home())
    assert fleet_state.path(C) == home() / "fleet.json"
    assert ptr(home())


@pytest.mark.usefixtures("_sid_pointer")
def test_fleet_on_again_in_the_second_run_keeps_the_pointer(tmp_path):
    A, B = two(tmp_path)
    lead(A, "stopped")
    fleet_state.set_on(B, "b", [])
    assert ptr(home())
    assert same(fleet_state.path(B).parent, home("s1-2")) and fleet_state.is_on(B)


@pytest.mark.usefixtures("_sid_pointer")
def test_fleet_on_moves_a_pointer_to_no_live_fleet(tmp_path):
    A = run(tmp_path, "A")
    fleet_state.pointer_path("s1").parent.mkdir(parents=True)
    fleet_state.pointer_path("s1").write_text(f"{home('s1-7')}\n")
    fleet_state.set_on(A, "a", [])
    assert ptr(home())


@pytest.mark.usefixtures("_sid_pointer")
def test_fleet_on_moves_a_pointer_from_the_run_folder_to_its_session_folder(tmp_path):
    A = run(tmp_path, "A")
    fleet_state.save(A, {**fleet_state.default(), "on": True, "owner_session": "s1"})
    fleet_state.remember(A, "s1")
    fleet_state.set_on(A, "a", [])
    assert ptr(home())


@pytest.mark.usefixtures("_sid_pointer")
def test_off_of_the_first_fleet_hands_the_pointer_to_the_second(tmp_path):
    A, B = two(tmp_path)
    C = run(tmp_path, "C")
    fleet_state.set_off(A)
    assert ptr(home("s1-2"))
    assert fleet_state.follow(C, "s1")["home"] == str(home("s1-2"))


@pytest.mark.usefixtures("_sid_pointer")
def test_off_of_the_second_fleet_keeps_the_pointer(tmp_path):
    A, B = two(tmp_path)
    fleet_state.set_off(B)
    assert ptr(home())


@pytest.mark.usefixtures("_sid_pointer")
def test_off_hands_over_in_numeric_order(tmp_path):
    A = run(tmp_path, "A")
    fleet_state.set_on(A, "a", [])
    for n in ("s1-10", "s1-9"):
        fleet_state.save(home(n), {**fleet_state.default(), "on": True, "owner_session": "s1"})
    fleet_state.set_off(A)
    assert ptr(home("s1-9"))


@pytest.mark.usefixtures("_sid_pointer")
def test_off_never_hands_over_to_another_sessions_fleet(tmp_path):
    A = run(tmp_path, "A")
    fleet_state.set_on(A, "a", [])
    fleet_state.save(home("s1-2"), {**fleet_state.default(), "on": True, "owner_session": "s2"})
    fleet_state.save(home("s1-3"), {**fleet_state.default(), "on": False, "owner_session": "s1"})
    text = fleet_state.pointer_path("s1").read_text()
    fleet_state.set_off(A)
    assert fleet_state.pointer_path("s1").read_text() == text
    assert fleet_state.session_fleet("s1") is None


@pytest.mark.usefixtures("_sid_pointer")
def test_off_by_another_session_repairs_the_owners_pointer(tmp_path, monkeypatch):
    A, B = two(tmp_path)
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s2")
    fleet_state.set_off(A)
    assert ptr(home("s1-2"))
    assert not fleet_state.pointer_path("s2").exists()


@pytest.mark.usefixtures("_sid_pointer")
def test_off_without_session_id(tmp_path, monkeypatch):
    A = run(tmp_path, "A")
    monkeypatch.delenv("SUPERLITE_SESSION_ID")
    fleet_state.set_on(A, "a", [])
    fleet_state.set_off(A)
    assert not (A / "fleet.json").exists()
    sessions = state.home() / "sessions"
    assert not list(sessions.glob("*.fleet.lock")) and not list(sessions.glob("*.fleet"))


@pytest.mark.usefixtures("_sid_pointer")
def test_off_survives_an_unwritable_home(tmp_path, monkeypatch):
    A = run(tmp_path, "A")
    fleet_state.set_on(A, "a", [])
    fleet_state.save(home("s1-2"), {**fleet_state.default(), "on": True, "owner_session": "s1"})
    with monkeypatch.context() as m:  # undoes only this patch, not the fixture's environment
        m.setattr(fleet_state, "remember", lambda *a, **k: None)
        fleet_state.set_off(A)
    assert not fleet_state.is_on(A)
    B = run(tmp_path, "B")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home2"))
    fleet_state.set_on(B, "b", [])
    fleet_state.save(home("s1-2"), {**fleet_state.default(), "on": True, "owner_session": "s1"})  # so the off tries to write the pointer
    sessions = state.home() / "sessions"
    import shutil
    shutil.rmtree(sessions)
    sessions.write_text("x")
    fleet_state.set_off(B)
    assert not fleet_state.is_on(B)


@pytest.mark.usefixtures("_sid_pointer")
def test_a_session_moving_from_the_second_run_keeps_its_fleet(tmp_path):
    A, B = two(tmp_path)
    W, V = run(tmp_path, "W"), run(tmp_path, "V")
    assert fleet_state.follow(W, "s1", fallback=B)["home"] == str(home("s1-2"))
    assert same(fleet_state.path(W).parent, home("s1-2"))
    assert ptr(home())
    assert fleet_state.follow(V, "s1", fallback=A) is None


@pytest.mark.usefixtures("_sid_pointer")
def test_concurrent_fleet_on_keeps_the_first_claims_pointer(tmp_path, monkeypatch):
    A, B = run(tmp_path, "A"), run(tmp_path, "B")
    paused, go = threading.Event(), threading.Event()
    real, fleets, hit = fleet_state.save, state.home() / "fleets", []

    def save(sd, data):
        if threading.current_thread().name == "A" and not hit and fleets in Path(fleet_state.path(sd)).parents:
            hit.append(1); paused.set(); go.wait(10)
        return real(sd, data)

    monkeypatch.setattr(fleet_state, "save", save)
    ta = threading.Thread(target=fleet_state.set_on, args=(A, "a", []), name="A")
    tb = threading.Thread(target=fleet_state.set_on, args=(B, "b", []), name="B")
    ta.start(); assert paused.wait(10)
    tb.start(); tb.join(1)
    go.set(); ta.join(10); tb.join(10)
    assert ptr(fleet_state.path(A).parent.resolve())


@pytest.mark.usefixtures("_sid_pointer")
def test_docs_1464():
    assert "#1464" in DOCS.read_text(encoding="utf-8")


# --- fleet_rearm_577 ------------------------------------------------------------------------------------------------

def pointer_rearm(sd, name, summary):
    (sd / name).write_text(json.dumps({"id": "r1", "summary": str(summary)}), encoding="utf-8")


def summary(sd, name="test-summary-r1.json", age_s=3600, data=None):
    p = sd / name
    p.write_text(json.dumps(data or {"mode": "full", "passed": 7, "failed": 0}), encoding="utf-8")
    t = time.time() - age_s
    os.utime(p, (t, t))
    return p


def pidfile(p, pid, age_s=60):
    f = p.with_suffix(".pid")
    f.write_text(str(pid), encoding="utf-8")
    t = time.time() - age_s
    os.utime(f, (t, t))


def test_ended_run_line(tmp_path):
    s = summary(tmp_path)
    pointer_rearm(tmp_path, "test-summary.latest", s)
    assert fleet_rearm.test_run_lines(tmp_path) == [f"test run ended: {s} tests (full): 7 passed, 0 failed"]


def test_running_run_line(tmp_path):
    s = tmp_path / "test-summary-r1.json"
    pointer_rearm(tmp_path, "test-summary.latest", s)
    pidfile(s, os.getpid())
    out = fleet_rearm.test_run_lines(tmp_path)
    assert out == [f"test run running: {s}; re-arm: {fleet_rearm.SL} run_tests --wait {s}"]
    assert Path(fleet_rearm.SL).is_absolute()


def test_died_run_line(tmp_path):
    s = tmp_path / "test-summary-r1.json"
    pointer_rearm(tmp_path, "test-summary.latest", s)
    pidfile(s, 999999)
    assert fleet_rearm.test_run_lines(tmp_path) == [f"test run died: {s} (no summary, pid gone)"]


def test_old_runs_left_out(tmp_path):
    s = summary(tmp_path, age_s=13 * 3600)
    pointer_rearm(tmp_path, "test-summary.latest", s)
    d = tmp_path / "test-summary-r2.json"
    pointer_rearm(tmp_path, "test-summary-T2.latest", d)
    pidfile(d, 999999, age_s=13 * 3600)
    assert fleet_rearm.test_run_lines(tmp_path) == []
    assert fleet_rearm.test_run_lines(tmp_path, now_s=time.time() - 20 * 3600) == fleet_rearm.test_run_lines(tmp_path, now_s=time.time() - 20 * 3600)
    assert fleet_rearm.test_run_lines(tmp_path / "none") == []


def test_task_pointers_and_dedupe(tmp_path):
    a = summary(tmp_path, "test-summary-r1.json")
    b = summary(tmp_path, "test-summary-a0.json")
    pointer_rearm(tmp_path, "test-summary.latest", a)
    pointer_rearm(tmp_path, "test-summary-T3.latest", a)
    pointer_rearm(tmp_path, "test-summary-T4.latest", b)
    out = fleet_rearm.test_run_lines(tmp_path)
    assert len(out) == 2
    assert out == sorted(out, key=lambda l: l.split(" ")[3])
    assert str(b) in out[0] and str(a) in out[1]


def test_bad_pointer_ignored(tmp_path):
    (tmp_path / "test-summary.latest").write_text("{nope", encoding="utf-8")
    (tmp_path / "test-summary-T1.latest").write_text('{"id": "x"}', encoding="utf-8")
    (tmp_path / "test-summary-T2.latest").write_text('[1]', encoding="utf-8")
    assert fleet_rearm.test_run_lines(tmp_path) == []


# --- fleet_restore_577 ----------------------------------------------------------------------------------------------

TRUST = "Yes, I trust this folder"


def test_busy_worker_resumed_and_continued(w):
    w.fake.agents = [idle_agent()]
    lines, blocked = w.run()
    assert (lines, blocked) == (["W1 restored pane=w6:p2 session=s1 busy, continued", fleet_restore._owner_line(w.sd, w.fake), f"re-arm: {SL} fleet wait --wave --timeout 540s --plan {w.sd}"], False)
    argv = ["--agent", "superlite:implementer", "--model", "sonnet", "--resume", "s1"]
    assert w.fake.calls[:3] == [("split_pane", "w6:p1", "down", "/p", {"K": "v"}), ("close_pane", "w6:p1"), ("start_agent", "sl-a-w1", "w6:p2", argv)]
    assert w.fake.calls[3] == ("prompt", "sl-a-w1", fleet_restore.CONTINUE + "\n\n" + fleet_report.WORK, ["working"], 15000)
    rec = w.data()["workers"]["W1"]
    assert (rec["pane_id"], rec["state"], rec["task"], rec["brief"], rec["session"]) == ("w6:p2", "busy", "T3", "b.md", "s1")
    assert rec["sent"] > 1000


def test_ready_worker_not_prompted(w):
    w.save({"W1": worker(state="ready", task=None)})
    w.fake.agents = [idle_agent()]
    lines, blocked = w.run()
    assert lines == ["W1 restored pane=w6:p2 session=s1 ready"] and not blocked
    assert not any(c[0] == "prompt" for c in w.fake.calls)


def test_reported_turn_not_prompted(w):
    w.fake.agents = [idle_agent()]
    w.stop("W1", 2000)
    lines, _ = w.run()
    assert lines[0] == "W1 restored pane=w6:p2 session=s1 busy, reported"
    assert not any(c[0] == "prompt" for c in w.fake.calls)
    assert w.data()["workers"]["W1"]["sent"] == 1000


def test_session_falls_back_to_record_then_stop_record(w):
    lines, _ = w.run()  # no live agent: the recorded session
    assert lines[0].startswith("W1 restored pane=w6:p2 session=s1 ")
    w.save({"W1": worker(session=None)})
    w.stop("W1", 2000, "/t/abc-123.jsonl")
    w.stop("W1", 1500, "/t/old-1.jsonl")
    lines, _ = w.run()
    start = [c for c in w.fake.calls if c[0] == "start_agent"][-1]
    assert " session=abc-123 " in lines[0] and start[3][-2:] == ["--resume", "abc-123"]
    w.save({"W1": worker(session=None)})
    (w.sd / "metrics.jsonl").unlink()
    lines, blocked = w.run()
    assert blocked and lines[0] == "BLOCKED: W1 not restored (no session id)"


def test_existing_resume_pair_replaced(w):
    launch = {"argv": ["--agent", "x", "--resume", "old", "--model", "sonnet"], "env": {}, "cwd": "/p"}
    w.save({"W1": worker(launch=launch)})
    w.fake.agents = [idle_agent()]
    w.run()
    start = next(c for c in w.fake.calls if c[0] == "start_agent")
    assert start[3] == ["--agent", "x", "--model", "sonnet", "--resume", "s1"]


def test_no_old_pane_opens_tab_then_workspace(w):
    w.fake.panes = set()
    lines, _ = w.run()
    assert ("create_tab", "w6") in w.fake.calls and not any(c[0] in ("split_pane", "close_pane") for c in w.fake.calls)
    assert lines[0].startswith("W1 restored pane=w7:p1 ")
    w.fake.calls.clear()
    w.fake.tab_error = "workspace_not_found"
    lines, _ = w.run()
    assert ("create_workspace", "sl:fleet") in w.fake.calls and lines[0].startswith("W1 restored pane=w9:p1 ")
    assert w.data()["workspace_id"] == "w9"


def test_working_agent_skipped(w):
    w.fake.agents = [idle_agent(status="working")]
    lines, blocked = w.run()
    assert lines[0] == "W1 skipped (its agent is working in pane w6:p1)" and not blocked
    assert w.fake.calls == []


def test_own_pane_never_closed(w, monkeypatch):
    monkeypatch.setenv("HERDR_PANE_ID", "w6:p1")
    w.fake.agents = [idle_agent()]
    lines, blocked = w.run()
    assert blocked and lines[0] == "BLOCKED: W1 not restored (its pane is this session's pane)"
    assert w.fake.calls == []


def test_shell_retry_and_start_failure(w):
    w.fake.agents = [idle_agent()]
    w.fake.start_errors = [("agent_not_ready", "not an available shell")]
    lines, blocked = w.run()
    assert not blocked and lines[0].startswith("W1 restored") and w.pauses == [fleet_restore.panes.SHELL_PAUSE_S]
    assert sum(1 for c in w.fake.calls if c[0] == "start_agent") == 2
    w.save({"W1": worker()})
    w.fake.calls.clear()
    w.fake.start_errors = [("exit", "kaboom")]
    lines, blocked = w.run()
    assert blocked and lines[0] == "BLOCKED: W1 not restored (startup: kaboom)"
    new = next(c for c in w.fake.calls if c[0] == "start_agent")[2]
    assert w.fake.calls[-1] == ("close_pane", new) and new != "w6:p1"
    assert w.data()["workers"]["W1"]["state"] == "blocked"


def test_trust_dialog_accepted(w):
    w.fake.agents = [idle_agent()]
    w.fake.screen = f"{TRUST}\n"
    w.run()
    assert ("send_keys", "sl-a-w1", ["Down", "Enter"]) in w.fake.calls


def test_dead_worker_restored_with_was_and_task(w):
    w.save({"W1": worker(state="stopped", dead=True, was="busy", task=None, last_task="T3")})
    lines, _ = w.run()
    assert lines[0] == "W1 restored pane=w6:p2 session=s1 busy, continued"
    rec = w.data()["workers"]["W1"]
    assert (rec["state"], rec["task"]) == ("busy", "T3") and not rec.get("dead") and "W1" in (w.sd / "pool.json").read_text()
    w.save({"W1": worker(state="stopped", dead=True, was="busy", task=None, last_task="T3"), "W4": worker(name="sl-a-w4", state="busy", task="T3", pane_id="w6:p3")})
    w.fake.calls.clear()
    lines, blocked = w.run()
    assert [x for x in lines if x.startswith("W1")] == ["W1 skipped (its task T3 went to W4)"] and not blocked
    assert not any(c[0] in ("split_pane", "start_agent") for c in w.fake.calls if c[1:2] == ("sl-a-w1",) or c[0] == "split_pane")


def test_lead_fleet_first_and_lead_prompt(w):
    lsd = w.sd.parent / "wt" / ".superlite"
    w.save({"W1": worker(name="sl-a-lead", role="lead", agent="lead", lead_sd=str(lsd), session="ls1", pane_id="w6:p1")})
    w.save({"W2": worker(name="sl-a-w2", pane_id="w6:p2", session="s2")}, sd=lsd)
    w.fake.panes = {"w6:p1", "w6:p2"}
    lines, blocked = w.run()
    assert not blocked
    assert lines[0].startswith("W1 W2 restored pane=") and lines[0].endswith("busy, continued")
    assert lines[1].startswith("W1 restored pane=") and lines[1].endswith("busy, continued")
    assert lines[-1] == f"re-arm: {SL} backlog run" and f"--plan {lsd}" not in " ".join(lines)
    lead_prompt = next(c for c in w.fake.calls if c[0] == "prompt" and c[1] == "sl-a-lead")[2]
    assert lead_prompt.startswith(fleet_restore.LEAD_CONTINUE) and f"re-arm: {SL} fleet wait --wave --timeout 540s --plan {lsd}" in lead_prompt
    assert lead_prompt.endswith("Then continue your brief where you stopped.\n\n" + fleet_report.LEAD_WORK)
    worker_prompt = next(c for c in w.fake.calls if c[0] == "prompt" and c[1] == "sl-a-w2")[2]
    assert worker_prompt.startswith(fleet_restore.CONTINUE)


def test_dead_layer_stopped(w, monkeypatch):
    w.save({"W3": {"role": "layer", "layer": "headless", "state": "busy", "task": "layer-headless", "sent": 5, "pane_id": "w6:p1", "agent": None}})
    monkeypatch.setattr(fleet_restore, "_layer_alive", lambda sd, wid, wk: False)
    lines, blocked = w.run()
    assert lines == [f"W3 layer-headless died with the restart; rerun: {SL} fleet run --layer headless --plan {w.sd}"] and not blocked
    assert w.data()["workers"]["W3"]["state"] == "stopped" and w.fake.calls == []


def test_main_fleet_off_and_nothing(w, capsys):
    w.save({}, on=False)
    assert fleet_restore.main(["--plan", str(w.sd)]) == 3
    assert capsys.readouterr().out.strip() == f"BLOCKED: fleet is off in {w.sd}; nothing to restore"
    w.save({})
    assert fleet_restore.main(["--plan", str(w.sd)]) == 0
    assert capsys.readouterr().out.strip() == f"fleet restore: nothing to restore in {w.sd}"


def test_main_exit_3_on_blocked(w, capsys, monkeypatch):
    monkeypatch.setattr(fleet_restore, "_client", lambda: w.fake)
    w.save({"W2": {k: v for k, v in worker().items() if k != "launch"}})
    assert fleet_restore.main(["--plan", str(w.sd)]) == 3
    out = capsys.readouterr().out
    assert out.startswith("BLOCKED: W2 not restored (no launch record; spawned before restore existed); start a fresh one: sl fleet spawn")
    monkeypatch.setattr(fleet_restore, "_test_lines", lambda sd: ["test run ended: x tests (full): 7 passed, 0 failed"])
    w.save({"W1": worker(state="ready", task=None)})
    w.fake.agents = [idle_agent()]
    assert fleet_restore.main(["--plan", str(w.sd)]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "test run ended: x tests (full): 7 passed, 0 failed"


def dead_w1(**kw): return worker(state="stopped", dead=True, was="busy", task=None, last_task="T3", **kw)


def test_dead_worker_skipped_when_task_committed_in_ledger(w):
    w.save({"W1": dead_w1()})
    (w.sd / "progress.md").write_text("- commit T3 abc1234 done by a now-ready worker\n")
    lines, blocked = w.run()
    assert [x for x in lines if x.startswith("W1")] == ["W1 skipped (its task T3 went to ledger)"] and not blocked
    assert not any(c[0] in ("split_pane", "start_agent", "prompt") for c in w.fake.calls)


def test_dead_worker_skipped_when_other_worker_last_task_holds_it(w):
    w.save({"W1": dead_w1(), "W4": worker(name="sl-a-w4", state="ready", task=None, last_task="T3", pane_id="w6:p3")})
    w.fake.panes.add("w6:p3")
    lines, blocked = w.run()
    assert [x for x in lines if x.startswith("W1")] == ["W1 skipped (its task T3 went to W4)"] and not blocked
    assert not any(c[0] in ("start_agent", "prompt") and c[1] == "sl-a-w1" for c in w.fake.calls)


def test_recorded_pane_of_another_session_is_not_closed(w):
    w.fake.agents = [idle_agent(pane="w6:p1", session="other", name="sl-b-w9")]
    lines, blocked = w.run()
    assert lines[0].startswith("W1 restored pane=w7:p1 ") and not blocked
    assert ("create_tab", "w6") in w.fake.calls
    assert not any(c[0] in ("close_pane", "split_pane") for c in w.fake.calls)


def test_dead_worker_with_joined_label_skipped_when_one_id_committed(w):
    w.save({"W1": worker(state="stopped", dead=True, was="busy", task=None, last_task="T3,T4")})
    (w.sd / "progress.md").write_text("- commit T3 abc1234 done\n")
    lines, blocked = w.run()
    assert [x for x in lines if x.startswith("W1")] == ["W1 skipped (its task T3,T4 went to ledger)"] and not blocked
    assert not any(c[0] in ("split_pane", "start_agent", "prompt") for c in w.fake.calls)


def test_dead_worker_with_joined_label_restored_when_none_taken(w):
    w.save({"W1": worker(state="stopped", dead=True, was="busy", task=None, last_task="T3,T4")})
    lines, _ = w.run()
    assert lines[0].startswith("W1 restored")


def test_two_dead_workers_same_last_task_only_newer_restored(w):
    w.save({"W1": dead_w1(sent=1000), "W2": dead_w1(name="sl-a-w2", sent=2000, pane_id="w6:p2", session="s2")})
    lines, _ = w.run()
    assert [x for x in lines if x.startswith("W1")] == ["W1 skipped (its task T3 went to W2)"]
    assert any(x.startswith("W2 restored") for x in lines)


# --- fleet_restore_contract_765 -------------------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]
TOOLS = (ROOT / "docs/tools.md").read_text(encoding="utf-8")


def prompt_of(w, name="sl-a-w1"):
    return next(c for c in w.fake.calls if c[0] == "prompt" and c[1] == name)[2]


def test_batch_implementer_continue_asks_red_per_task(w):
    w.save({"W1": worker(task="T5,T6")})
    w.fake.agents = [idle_agent()]
    w.run()
    assert prompt_of(w) == fleet_restore.CONTINUE + "\n\n" + fleet_report.WORK_BATCH


def test_dead_batch_implementer_continue_asks_red_per_task(w):
    w.save({"W1": worker(state="stopped", dead=True, was="busy", task=None, last_task="T5,T6")})
    w.run()
    assert prompt_of(w) == fleet_restore.CONTINUE + "\n\n" + fleet_report.WORK_BATCH


def test_single_task_implementer_keeps_work(w):
    w.fake.agents = [idle_agent()]
    w.run()
    assert prompt_of(w) == fleet_restore.CONTINUE + "\n\n" + fleet_report.WORK


def test_final_reviewer_continue_keeps_review(w):
    w.save({"W1": worker(role="final-reviewer", agent="superlite:final-reviewer", task="FR1")})
    w.fake.agents = [idle_agent()]
    w.run()
    assert prompt_of(w) == fleet_restore.CONTINUE + "\n\n" + fleet_report.REVIEW


def row(name):
    return next(l for l in TOOLS.splitlines() if l.startswith(f"| `{name}` |"))


def test_tools_md_names_reds_and_work_batch():
    r = row("fleet_io")
    for s in ("`reds`", "`Red run Tn:`", "WORK_BATCH", "report_contract"):
        assert s in r, s


def test_tools_md_names_also_edit():
    for name in ("task", "fleet_io"):
        assert "`Also edit:" in row(name), name


def test_tools_md_restore_names_report_contract():
    assert "report contract" in row("fleet").split("restore [--plan P]", 1)[1]


# --- fleet_restore_drift_1587 ---------------------------------------------------------------------------------------

SUFFIX = "(Herdr resumed it without its launch argv: missing --agent, --model)"


def working(pane="p7", session="s3", status="working"):
    return idle_agent(pane=pane, session=session, status=status, name="sl-a-w1")


@pytest.fixture
def drift(monkeypatch):
    seen = []
    box = {"v": []}
    monkeypatch.setattr(fleet_restore, "_drift", lambda pane, argv: (seen.append((pane, list(argv))), box["v"])[1])
    return seen, box


def test_drift_relaunches_working(w, drift):
    seen, box = drift
    box["v"] = ["--agent", "--model"]
    w.fake.panes.add("p7")
    w.save({"W3": worker(name="sl-a-w1", session="s3", pane_id="p7")})
    w.fake.agents = [working()]
    lines, blocked = w.run()
    assert not blocked and lines[0] == f"W3 restored pane=w6:p2 session=s3 busy {SUFFIX}, continued"
    assert ("close_pane", "p7") in w.fake.calls
    argv = next(c for c in w.fake.calls if c[0] == "start_agent")[3]
    assert argv == ["--agent", "superlite:implementer", "--model", "sonnet", "--resume", "s3"]


def test_drift_idle_suffix(w, drift):
    seen, box = drift
    box["v"] = ["--agent", "--model"]
    w.fake.panes.add("p7")
    w.save({"W3": worker(name="sl-a-w1", state="ready", task=None, session="s3", pane_id="p7")})
    w.fake.agents = [working(status="idle")]
    lines, _ = w.run()
    assert lines[0] == f"W3 restored pane=w6:p2 session=s3 ready {SUFFIX}"


@pytest.mark.parametrize("v", [[], None])
def test_working_without_drift_skipped(w, drift, v):
    seen, box = drift
    box["v"] = v
    w.save({"W3": worker(name="sl-a-w1", session="s3", pane_id="p7")})
    w.fake.agents = [working()]
    lines, _ = w.run()
    assert lines[0] == "W3 skipped (its agent is working in pane p7)"


def test_dead_working_record_back(w, drift):
    w.save({"W3": worker(name="sl-a-w1", state="stopped", dead=True, was="busy", task=None, last_task="T5", session="s3", pane_id="w6:p1")})
    w.fake.agents = [working()]
    lines, _ = w.run()
    assert lines[0] == "W3 skipped (its agent is working in pane p7; record back to busy)"
    rec = w.data()["workers"]["W3"]
    assert (rec["state"], rec["task"], rec["pane_id"]) == ("busy", "T5", "p7") and "dead" not in rec and "was" not in rec
    assert "W3" in (w.sd / "pool.json").read_text() and not any(c[0] == "start_agent" for c in w.fake.calls)


def test_no_pane_no_drift_call(w, drift):
    seen, box = drift
    a = working()
    del a["pane_id"]
    w.save({"W3": worker(name="sl-a-w1", session="s3")})
    w.fake.agents = [a]
    w.run()
    w.save({"W3": worker(name="sl-a-w1", session="s3", launch={"argv": [], "env": {}, "cwd": "/p"})})
    w.fake.agents = [working()]
    w.run()
    assert seen == []


def test_record_back_pool_busy(w, drift):
    w.save({"W3": worker(name="sl-a-w1", state="stopped", dead=True, was="busy", task=None, last_task="T5", session="s3", pane_id="w6:p1")})
    w.fake.agents = [working()]
    w.run()
    import json
    ag = next(a for a in json.loads((w.sd / "pool.json").read_text())["agents"] if a["id"] == "W3")
    assert ag["busy"] is True and ag["current"] == "T5"


# --- fleet_restore_ready_1620 ---------------------------------------------------------------------------------------

LEFT = "left to its lead (ready when Herdr restarted; not relaunched)"


def lead_world(w, sub):
    lsd = w.sd.parent / "wt" / ".superlite"
    w.save({"W1": worker(name="sl-a-lead", role="lead", agent="lead", lead_sd=str(lsd), session="ls1", pane_id="w6:p1")})
    w.save(sub, sd=lsd)
    fleet_cli._register_pool(lsd, "W2", "sonnet", "a")
    return lsd


def starts(w, name):
    return [c for c in w.fake.calls if c[0] == "start_agent" and c[1] == name]


def lead_prompt(w):
    return next(c for c in w.fake.calls if c[0] == "prompt" and c[1] == "sl-a-lead")[2]


def test_lead_ready_worker_left(w):
    lsd = lead_world(w, {"W2": worker(name="sl-a-w2", state="ready", task=None, session="s2", pane_id="w6:p2"), "W3": worker(name="sl-a-w3", pane_id="w6:p3", session="s3")})
    lead_pool_before = (lsd / "pool.json").read_text()
    lines, blocked = w.run()
    assert not blocked and f"W1 W2 {LEFT}" in lines
    rec = w.data(lsd)["workers"]["W2"]
    assert (rec["state"], rec["dead"], rec["was"]) == ("stopped", True, "ready")
    assert "W2" not in (lsd / "pool.json").read_text() and "W2" in lead_pool_before
    assert starts(w, "sl-a-w2") == []
    p = lead_prompt(w)
    wave = f"re-arm: {SL} fleet wait --wave --timeout 540s --plan {lsd}"
    note = "Not relaunched (ready when Herdr restarted): W2."
    assert p.index(wave) < p.index(note) < p.index(fleet_restore.LEAD_TAIL)


def test_lead_dead_ready_worker_stays(w):
    lsd = lead_world(w, {"W2": worker(name="sl-a-w2", state="stopped", dead=True, was="ready", task=None, session="s2")})
    before = w.data(lsd)["workers"]["W2"]
    lines, _ = w.run()
    assert f"W1 W2 {LEFT}" in lines and w.data(lsd)["workers"]["W2"] == before and starts(w, "sl-a-w2") == []


def test_main_ready_worker_relaunched(w):
    w.save({"W4": worker(name="sl-a-w4", state="ready", task=None, session="s4", pane_id="w6:p1")})
    lines, _ = w.run()
    assert lines[0].startswith("W4 restored pane=") and lines[0].endswith("ready")


def test_no_left_line_without_ready(w):
    lead_world(w, {"W3": worker(name="sl-a-w3", pane_id="w6:p3", session="s3")})
    w.run()
    assert "Not relaunched" not in lead_prompt(w)


def test_lead_prompt_pins_hold(w):
    lead_world(w, {"W2": worker(name="sl-a-w2", state="ready", task=None, session="s2", pane_id="w6:p2")})
    w.run()
    p = lead_prompt(w)
    assert p.startswith(fleet_restore.LEAD_CONTINUE) and p.endswith(fleet_restore.LEAD_TAIL + "\n\n" + fleet_report.LEAD_WORK)


def ready_live(w, monkeypatch, drift):
    lsd = lead_world(w, {"W2": worker(name="sl-a-w2", state="ready", task=None, session="s2", pane_id="w6:p2")})
    monkeypatch.setattr(fleet_restore, "_drift", lambda pane, argv: drift)
    w.fake.agents = [idle_agent(pane="p8", session="s2", name="sl-a-w2")]
    w.fake.panes.add("p8")
    return lsd


def test_lead_ready_live_kept(w, monkeypatch):
    lsd = ready_live(w, monkeypatch, [])
    before = w.data(lsd)["workers"]["W2"]
    lines, blocked = w.run()
    assert not blocked and "W1 W2 kept (ready; its agent is live in pane p8)" in lines
    assert w.data(lsd)["workers"]["W2"] == {**before, "pane_id": "p8", "session": "s2"}  # the record follows the live pane (F-T2-4)
    assert ("close_pane", "p8") not in w.fake.calls and starts(w, "sl-a-w2") == []
    assert "Not relaunched" not in lead_prompt(w)


def test_lead_ready_inconclusive_kept(w, monkeypatch):  # a probe failure keeps the listed pane (F-T2-3)
    lsd = ready_live(w, monkeypatch, None)
    lines, blocked = w.run()
    assert not blocked and "W1 W2 kept (ready; its agent is live in pane p8)" in lines
    assert ("close_pane", "p8") not in w.fake.calls and w.data(lsd)["workers"]["W2"]["state"] == "ready"


def test_lead_ready_normal_launch_kept(w, monkeypatch):  # a launch without --resume holding every flag is no drift (F-T2-3)
    from superlite.fleet import waits as fleet_waits
    lsd = ready_live(w, monkeypatch, None)
    monkeypatch.undo()
    monkeypatch.setattr(fleet_restore, "_test_lines", lambda sd: [])
    monkeypatch.setattr(fleet_restore, "_layer_alive", lambda sd, wid, w: None)
    monkeypatch.setattr(fleet_restore, "_pause", lambda s: None)
    monkeypatch.setattr(fleet_waits.hc, "call", lambda *a, **k: {"process_info": {"shell_pid": 10}})
    monkeypatch.setattr(fleet_waits, "_ps", lambda: [(11, 10, 5, "claude --agent superlite:implementer --model sonnet")])
    lines, _ = w.run()
    assert "W1 W2 kept (ready; its agent is live in pane p8)" in lines and ("close_pane", "p8") not in w.fake.calls


def test_lead_ready_remote_untouched(w, monkeypatch):  # a remote worker absent from the local agent list is not retired (F-T2-2)
    lsd = lead_world(w, {"W2": worker(name="sl-a-w2", state="ready", task=None, session="s2", pane_id="w6:p2", machine="mxn")})
    before, pool = w.data(lsd)["workers"]["W2"], (lsd / "pool.json").read_text()
    lines, _ = w.run()
    assert not any(x.startswith("W1 W2") for x in lines), lines
    assert w.data(lsd)["workers"]["W2"] == before
    assert (lsd / "pool.json").read_text() == pool and ("close_pane", "w6:p2") not in w.fake.calls


def test_lead_ready_close_fails_blocked(w, monkeypatch):  # a pane that stays open keeps its record (F-T2-5)
    lsd = ready_live(w, monkeypatch, ["--agent"])
    def boom(pane):
        raise OSError("timeout")
    monkeypatch.setattr(w.fake, "close_pane", boom)
    before = w.data(lsd)["workers"]["W2"]
    lines, blocked = w.run()
    assert blocked and any(x.startswith("BLOCKED: W1 W2 not restored (pane p8 not closed") for x in lines)
    assert w.data(lsd)["workers"]["W2"] == before
    assert "Not relaunched" not in lead_prompt(w)


def test_lead_ready_close_fails_pane_gone(w, monkeypatch):  # a pane that is gone counts as closed (F-T2-5)
    lsd = ready_live(w, monkeypatch, ["--agent"])
    def boom(pane):
        w.fake.panes.discard(pane)
        raise OSError("no such pane")
    monkeypatch.setattr(w.fake, "close_pane", boom)
    lines, blocked = w.run()
    assert not blocked and f"W1 W2 {LEFT}" in lines and w.data(lsd)["workers"]["W2"]["dead"] is True


@pytest.mark.parametrize("drift", [["--agent"]])
def test_lead_ready_bare_closed(w, monkeypatch, drift):
    lsd = ready_live(w, monkeypatch, drift)
    lines, _ = w.run()
    assert f"W1 W2 {LEFT}" in lines and ("close_pane", "p8") in w.fake.calls
    rec = w.data(lsd)["workers"]["W2"]
    assert (rec["state"], rec["dead"], rec["was"]) == ("stopped", True, "ready")
    assert "Not relaunched (ready when Herdr restarted): W2." in lead_prompt(w)


def test_lead_ready_other_run_untouched(w):
    other = {**worker()["launch"], "env": {"SUPERLITE_STATE_DIR": str(w.sd.parent / "elsewhere" / ".superlite")}}
    lsd = lead_world(w, {"W4": worker(name="sl-a-w4", state="ready", task=None, session="s4", pane_id="w6:p4", launch=other)})
    fleet_cli._register_pool(lsd, "W4", "sonnet", "a")
    rec, pool = w.data(lsd)["workers"]["W4"], (lsd / "pool.json").read_text()
    lines, _ = w.run()
    assert not any("W4" in x for x in lines)
    assert w.data(lsd)["workers"]["W4"] == rec and (lsd / "pool.json").read_text() == pool


def test_lead_dead_ready_live_record_back(w, monkeypatch):
    lsd = lead_world(w, {"W2": worker(name="sl-a-w2", state="stopped", dead=True, was="ready", task=None, session="s2", pane_id="w6:p2")})
    monkeypatch.setattr(fleet_restore, "_drift", lambda pane, argv: [])
    w.fake.agents = [idle_agent(pane="p8", session="s2", name="sl-a-w2")]
    w.fake.panes.add("p8")
    lines, _ = w.run()
    assert "W1 W2 kept (ready; its agent is live in pane p8)" in lines
    rec = w.data(lsd)["workers"]["W2"]
    assert (rec["state"], rec["pane_id"], rec.get("dead"), rec.get("was")) == ("ready", "p8", None, None)
    assert "W2" in (lsd / "pool.json").read_text()


# --- fleet_restore_rearm_1584 ---------------------------------------------------------------------------------------

OWNER = "abcdef1234"


def lead_rec(lsd):
    return worker(name="sl-a-lead", role="lead", agent="lead", lead_sd=str(lsd), session="ls1", pane_id="w6:p1")


def test_leads_only_no_wave(w):
    lsd = w.sd.parent / "wt" / ".superlite"
    w.save({"W1": lead_rec(lsd)})
    w.save({}, sd=lsd)
    lines, _ = w.run()
    assert f"re-arm: {SL} backlog run" in lines
    assert not any("fleet wait --wave" in x for x in lines)


def test_lead_prompt_has_no_owner_line(w):
    lsd = w.sd.parent / "wt" / ".superlite"
    w.save({"W1": lead_rec(lsd)}, owner_session=OWNER)
    w.save({"W2": worker(name="sl-a-w2", pane_id="w6:p2", session="s2")}, sd=lsd)
    w.run()
    prompt = next(c for c in w.fake.calls if c[0] == "prompt" and c[1] == "sl-a-lead")[2]
    assert "re-arm by:" not in prompt


def test_worker_and_lead_both(w):
    lsd = w.sd.parent / "wt" / ".superlite"
    w.save({"W1": lead_rec(lsd), "W2": worker(name="sl-a-w2", pane_id="w6:p2", session="s2")})
    w.save({}, sd=lsd)
    lines, _ = w.run()
    assert f"re-arm: {SL} fleet wait W2 --wave --timeout 540s --plan {w.sd}" in lines and f"re-arm: {SL} backlog run" in lines


def test_wave_line_explicit_unit(w):
    lines, _ = w.run()
    assert f"re-arm: {SL} fleet wait --wave --timeout 540s --plan {w.sd}" in lines
    assert fleet_io.parse_timeout(fleet_restore.WAIT) == 540000


def by_line(lines):
    return [x for x in lines if x.startswith("re-arm by:")]


def test_owner_in_pane(w, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    w.save({"W1": worker()}, owner_session=OWNER)
    w.fake.agents = [{"name": "me", "pane_id": "w9:p1", "agent_session": {"kind": "id", "value": OWNER}}]
    lines, _ = w.run()
    i = next(k for k, x in enumerate(lines) if x.startswith("re-arm:"))
    assert lines[i - 1] == "re-arm by: session abcdef12 in pane w9:p1" and by_line(lines) == [lines[i - 1]]
    assert fleet_restore._owner_line(w.sd, w.fake) == "re-arm by: session abcdef12 in pane w9:p1"


def test_owner_no_live_pane(w, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    w.save({"W1": worker()}, owner_session=OWNER)
    assert fleet_restore._owner_line(w.sd, w.fake) == "re-arm by: session abcdef12 (no live Herdr pane holds it)"


def test_owner_other_session(w, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "99887766aa")
    w.save({"W1": worker()}, owner_session=OWNER)
    assert fleet_restore._owner_line(w.sd, w.fake).endswith("; this session is 99887766")


def test_owner_unknown(w, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    assert fleet_restore._owner_line(w.sd, w.fake) == "re-arm by: the coordinator (fleet.json names no owner_session)"


def test_no_owner_line_without_rearm(w):
    w.save({"W1": worker(state="ready", task=None)})
    lines, _ = w.run()
    assert by_line(lines) == []


def test_mixed_wave_names_ids(w):
    lsd = w.sd.parent / "wt" / ".superlite"
    w.save({"W1": lead_rec(lsd), "W3": worker(name="sl-a-w3", pane_id="w6:p2", session="s3"), "W5": worker(name="sl-a-w5", pane_id="w6:p2", session="s5")})
    w.save({}, sd=lsd)
    lines, _ = w.run()
    assert f"re-arm: {SL} fleet wait W3 W5 --wave --timeout 540s --plan {w.sd}" in lines
    w.save({"W3": worker(name="sl-a-w3", pane_id="w6:p2", session="s3")})
    lines, _ = w.run()
    assert f"re-arm: {SL} fleet wait --wave --timeout 540s --plan {w.sd}" in lines


def test_wave_ignores_other_run_workers(w):  # a foreign busy worker is no part of this run's wave (F-T2-6)
    lsd = w.sd.parent / "wt" / ".superlite"
    foreign = {**worker()["launch"], "env": {"SUPERLITE_STATE_DIR": str(w.sd.parent / "elsewhere" / ".superlite")}}
    w.save({"W1": lead_rec(lsd), "W3": worker(name="sl-a-w3", pane_id="w6:p2", session="s3"), "W9": worker(name="sl-a-w9", pane_id="w6:p2", session="s9", launch=foreign)})
    w.save({}, sd=lsd)
    lines, _ = w.run()
    assert f"re-arm: {SL} fleet wait W3 --wave --timeout 540s --plan {w.sd}" in lines
    assert not any(" W9 " in x for x in lines)
    w.save({"W1": lead_rec(lsd), "W9": worker(name="sl-a-w9", pane_id="w6:p2", session="s9", launch=foreign)})
    lines, _ = w.run()
    assert not any("fleet wait" in x for x in lines)


# --- fleet_restore_signed_out_880 -----------------------------------------------------------------------------------

SIGN_IN = "Select login method:\n"
HINT = "sign in once (CLAUDE_CONFIG_DIR=/x/.claude-1 claude, then /login), then rerun sl fleet restore"


def claude1(**kw):
    launch = {"argv": ["--agent", "superlite:implementer"], "env": {"CLAUDE_CONFIG_DIR": "/x/.claude-1"}, "cwd": "/p"}
    return worker(**{"account": "claude1", "state": "ready", "task": None, "launch": launch, **kw})


def line(who="W1", acct="claude1", hint=HINT):
    return f"BLOCKED: {who} not restored (account {acct} signed out: Claude Code sign-in screen; {hint})"


def test_restore_signed_out_worker_blocked(w):
    w.save({"W1": claude1()})
    w.fake.screen = SIGN_IN
    lines, blocked = w.run()
    assert blocked and lines[0] == line()
    assert w.data()["workers"]["W1"]["state"] == "blocked"
    from superlite.fleet import cli as fleet
    assert fleet.signed_out_accounts(w.sd) == {"claude1"}
    new = next(c for c in w.fake.calls if c[0] == "start_agent")[2]
    assert ("close_pane", new) in w.fake.calls
    assert not any(c[0] == "prompt" for c in w.fake.calls)


def test_restore_signed_out_default_dir_hint(w):
    rec = claude1()
    rec["launch"]["env"] = {}
    w.save({"W1": rec})
    w.fake.screen = SIGN_IN
    lines, blocked = w.run()
    assert blocked and lines[0] == line(hint="sign in once (claude, then /login), then rerun sl fleet restore")


def test_restore_signed_out_dead_worker_keeps_record(w):
    w.save({"W1": claude1(state="stopped", dead=True, was="ready")})
    w.fake.screen = SIGN_IN
    lines, blocked = w.run()
    assert blocked and lines[0] == line()
    rec = w.data()["workers"]["W1"]
    assert rec["state"] == "stopped" and rec["dead"]


def test_restore_sign_in_after_start_error(w):
    w.save({"W1": claude1()})
    w.fake.screen = SIGN_IN
    w.fake.start_errors = [("agent_not_ready", "not ready")]
    lines, blocked = w.run()
    assert blocked and lines[0] == line()


def test_restore_remote_record_not_marked(w):
    from superlite.fleet import cli as fleet
    w.save({"W1": claude1(machine="box", account="claude1@box")})
    w.fake.screen = SIGN_IN
    lines, blocked = w.run()
    assert blocked and lines[0].startswith("BLOCKED: W1 not restored (account claude1@box signed out")
    assert fleet.signed_out_accounts(w.sd) == set()


# --- fleet_resume_808 -----------------------------------------------------------------------------------------------

class HE_RESUME(Exception):
    def __init__(self, code="", message=""):
        super().__init__(message or code)
        self.code, self.message = code, message


class FakeResume:
    HerdrError = HE_RESUME

    def __init__(self):
        self.calls, self.start_error, self.screen = [], None, "READY\n"

    def create_tab(self, ws, cwd, env):
        self.calls.append(("create_tab", ws))
        return ("t1", "w7:p1")

    def split_pane(self, pane, direction, cwd, env):
        self.calls.append(("split_pane", pane))
        return "w7:p2"

    def create_workspace(self, label, cwd, env):
        self.calls.append(("create_workspace", label))
        return ("w9", "w9:p1")

    def start_agent(self, name, pane, argv, timeout_ms=90000):
        self.calls.append(("start_agent", name, pane, argv))
        if self.start_error:
            raise self.start_error
        return "idle"

    def read_screen(self, name, lines=40, source="visible"):
        return self.screen

    def prompt(self, name, text, until, timeout_ms):
        self.calls.append(("prompt", name, text))
        return "working"

    def call(self, args, timeout_ms=30000, env=None):
        return {}

    def close_pane(self, pane):
        self.calls.append(("close_pane", pane))

    def send_keys(self, name, keys):
        self.calls.append(("send_keys", name, keys))

    def wait_state(self, name, until, timeout_ms):
        return "idle"

    def agent_state(self, name):
        return "idle"

    def of(self, kind):
        return [c for c in self.calls if c[0] == kind]


@pytest.fixture
def fake(fleet_io_world, monkeypatch):
    f = FakeResume()
    monkeypatch.setattr(io, "hc", f)
    monkeypatch.setattr(fleet_wire, "hc", f)
    return f


def patch(world, wid="W1", **kw):
    p = world.sd / "fleet.json"
    d = json.loads(p.read_text())
    d["workers"][wid].update(kw)
    for k, v in list(d["workers"][wid].items()):
        if v is None and k in kw:
            del d["workers"][wid][k]
    p.write_text(json.dumps(d))


@pytest.fixture
def stopped(fleet_io_world, fake):
    patch(fleet_io_world, role="package-reviewer", one_turn=True, state="stopped", last_task="rev-T3", session="sess-1234abcd", account="claude1",
          launch={"argv": ["--agent", "superlite:package-reviewer", "--model", "sonnet"], "env": {"K": "v"}, "cwd": str(fleet_io_world.proj)})
    return fleet_io_world


def rec(world, wid="W1"):
    return json.loads((world.sd / "fleet.json").read_text())["workers"][wid]


def test_resume_relaunches_and_sends_text(stopped, fake, capsys):
    assert fleet_resume.main(["W1", "--text", "run the simulator check", "--plan", str(stopped.sd)]) == 0
    starts = fake.of("start_agent")
    assert len(starts) == 1 and starts[0][2] == "w7:p1"
    assert starts[0][3] == ["--agent", "superlite:package-reviewer", "--model", "sonnet", "--resume", "sess-1234abcd"]
    prompts = fake.of("prompt")
    assert len(prompts) == 1 and prompts[0][2].startswith("run the simulator check")
    assert prompts[0][2].endswith(fleet_report.WORK + " " + fleet_report.NOT_RUN)
    w = rec(stopped)
    assert w["state"] == "busy" and w["task"] == "rev-T3" and w["pane_id"] == "w7:p1" and w["one_turn"] is True
    out = capsys.readouterr().out
    assert "W1 resumed pane=w7:p1 session=sess-123 (package-reviewer, last task rev-T3)\n" in out and "W1 text sent" in out


def test_resume_takes_the_session_from_the_stop_record(stopped, fake):
    patch(stopped, session=None)
    (stopped.sd / "metrics.jsonl").write_text(json.dumps({"ev": "stop", "t": 5, "agent_id": "W1", "transcript": "/t/abc-123.jsonl"}) + "\n")
    assert fleet_resume.main(["W1", "--text", "go", "--plan", str(stopped.sd)]) == 0
    assert fake.of("start_agent")[0][3][-2:] == ["--resume", "abc-123"]


def hint(world):
    return "sl fleet spawn"


@pytest.mark.parametrize("case,want", [
    ("empty", "error: resume needs a non-empty --text"),
    ("unknown", "error: unknown worker W9"),
    ("ready", 'error: W1 is ready, not stopped; answer it with: sl fleet send W1 --text "..." --plan {sd}'),
    ("noturn", "error: W1 (implementer) is no one-turn worker; start a fresh one: sl fleet spawn"),
    ("machine", "error: W1 ran on mx; resume continues local workers only; start a fresh one: sl fleet spawn"),
    ("nolaunch", "error: W1 has no launch record; start a fresh one: sl fleet spawn"),
])
def test_resume_refusals(stopped, fake, capsys, case, want):
    wid, text = "W1", "go"
    if case == "empty":
        text = "  "
    elif case == "unknown":
        wid = "W9"
    elif case == "ready":
        patch(stopped, state="ready")
    elif case == "noturn":
        patch(stopped, one_turn=False, role="implementer")
    elif case == "machine":
        patch(stopped, machine="mx")
    elif case == "nolaunch":
        patch(stopped, launch=None)
    assert fleet_resume.main([wid, "--text", text, "--plan", str(stopped.sd)]) == 2
    err = capsys.readouterr().err.strip()
    assert err.startswith(want.format(sd=stopped.sd)) or err.startswith(want.format(sd=io.state.resolve(str(stopped.sd))))
    assert not fake.of("start_agent") and not fake.of("prompt")


def test_resume_without_session_is_blocked(stopped, fake, capsys):
    patch(stopped, session=None)
    assert fleet_resume.main(["W1", "--text", "go", "--plan", str(stopped.sd)]) == 3
    assert capsys.readouterr().out.startswith("BLOCKED: W1 not resumed (no session id); start a fresh one: sl fleet spawn --role package-reviewer")
    assert rec(stopped)["state"] == "stopped" and not fake.of("start_agent")


def test_resume_startup_failure_closes_pane(stopped, fake, capsys):
    fake.start_error = HE_RESUME("boom", "no shell")
    assert fleet_resume.main(["W1", "--text", "go", "--plan", str(stopped.sd)]) == 3
    assert capsys.readouterr().out.startswith("BLOCKED: W1 not resumed (startup: no shell)")
    assert ("close_pane", "w7:p1") in fake.calls and rec(stopped)["state"] == "stopped"


def test_resume_signed_out(stopped, fake, capsys):
    fake.start_error = HE_RESUME("boom", "x")
    fake.screen = "Select login method:\n"
    assert fleet_resume.main(["W1", "--text", "go", "--plan", str(stopped.sd)]) == 3
    assert capsys.readouterr().out.startswith("BLOCKED: W1 not resumed (account claude1 signed out: Claude Code sign-in screen); start a fresh one:")
    assert ("close_pane", "w7:p1") in fake.calls and "claude1" in json.loads((stopped.sd / "fleet.json").read_text())["signed_out"]
    assert rec(stopped)["state"] == "stopped" and not fake.of("prompt")


def test_send_refusal_names_resume(stopped, fake, capsys):
    sd = io.state.resolve(str(stopped.sd))
    assert io.main(["send", "W1", "--text", "hi", "--plan", str(stopped.sd)]) == 2
    assert capsys.readouterr().err.strip() == (
        f'error: W1 is stopped (package-reviewer, last task rev-T3); continue its session: sl fleet resume W1 --text "..." --plan {sd}; '
        f"or start a fresh one: sl fleet spawn --role package-reviewer --plan {sd}")
    patch(stopped, machine="mx")
    assert io.main(["send", "W1", "--text", "hi", "--plan", str(stopped.sd)]) == 2
    assert capsys.readouterr().err.startswith("error: W1 is stopped (package-reviewer, last task rev-T3); start a fresh one: ")


# --- fleet_resume_route_985 -----------------------------------------------------------------------------------------
# sl fleet resume runs fleet_resume through fleet.py, as restore runs fleet_restore; SDD fleet.md spells it so and names the session fleet file (#985, #786).

FOLDER = ("One fleet per session: it follows the session into the run. Its file lives in `~/.superlite/fleets/<sid>/fleet.json`, "
          "and each run it serves holds `.superlite/fleet.json` as a link to that file, which lint's binding or the first fleet command "
          "naming another run adds (stderr `fleet: this session's fleet in F now also serves R (N workers)`, after "
          "`fleet: this session's fleet moved from R to F (N workers)` when a run still kept the fleet as its own file) (#786), "
          "and before a plan, $PLAN is the worktree's .superlite folder.")


def test_resume_is_delegated(world, monkeypatch):
    calls = []
    from superlite.fleet import resume as fleet_resume
    monkeypatch.setattr(fleet_resume, "main", lambda argv: (calls.append(argv), 5)[1])
    assert fleet_cli.main(["resume", "W1", "--text", "run the check", "--plan", str(world.sd)]) == 5
    assert calls == [["W1", "--text", "run the check", "--plan", str(world.sd)]]


def test_help_lists_resume(monkeypatch, capsys):
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit):
        fleet_cli.main(["--help"])
    out = capsys.readouterr().out
    assert "{on,off,status,spawn,placement,stop,name,report,collect,send,keys,wait,brief,run,restore,resume}" in out
    assert "continue a stopped one-turn worker's session" in out


def test_hints_spell_fleet_resume():
    assert fleet_resume.CMD == "sl fleet resume"
    assert "fleet.py resume WID --text T [--plan P]" in fleet_cli.__doc__


def test_sdd_fleet_md_spells_fleet_resume_and_names_the_session_file():
    text = (SCRIPTS.parent / "fleet.md").read_text(encoding="utf-8")
    assert "fleet_resume" not in text
    assert text.count('`"$SL" fleet resume Wn --text') == 2
    assert text.splitlines()[2].endswith(" Details: `docs/fleet.md`. " + FOLDER)


# --- fleet_session_798 ----------------------------------------------------------------------------------------------
# fleet spawn says when a worker lands outside the Aqua session (#798).

MAC = {"test": "xcodebuild test -scheme App -destination 'platform=macOS' {only_testing}"}
IOS = {"test": "xcodebuild test -scheme App -destination 'platform=iOS Simulator,name=iPhone 16'"}
HEAD = "launchd session Background, not Aqua: a worker spawned now cannot launch or drive a Mac app window or run a macOS xcodebuild test; "


@pytest.fixture
def session(monkeypatch):
    monkeypatch.delenv("SUPERLITE_GUI_CHECK", raising=False)

    def set_kind(k):
        monkeypatch.setattr(gui_session, "session_kind", lambda *a, **kw: k)
    return set_kind


def test_warning_for_a_macos_test_in_background(session):
    session("Background")
    w = gui_session.spawn_warning(MAC)
    assert w.startswith(HEAD)
    assert gui_session.FALLBACK in w
    assert w.endswith("; SUPERLITE_GUI_CHECK=0 skips this check")


@pytest.mark.parametrize("cfg,kind", [(MAC, "Aqua"), (MAC, None), (IOS, "Background"), (None, "Background"),
                                      ({"test": "pytest -q"}, "Background"), ("not a dict", "Background")])
def test_no_warning(session, cfg, kind):
    session(kind)
    assert gui_session.spawn_warning(cfg) is None


def test_launch_entry_for_macos_warns(session):
    session("Background")
    cfg = {"test": "pytest -q", "launch": {"macOS": {"worker": True, "data": "", "why": ""}}}
    assert gui_session.spawn_warning(cfg).startswith(HEAD)


def test_launch_entry_worker_false_is_quiet(session):
    session("Background")
    cfg = {"test": "pytest -q", "launch": {"macOS": {"worker": False, "data": "", "why": "needs a login"}}}
    assert gui_session.spawn_warning(cfg) is None


def test_env_switch_turns_it_off(session, monkeypatch):
    session("Background")
    monkeypatch.setenv("SUPERLITE_GUI_CHECK", "0")
    assert gui_session.spawn_warning(MAC) is None


def test_spawn_prints_the_warning_once(world, session, capsys):
    (world.sd / "test-cmd.json").write_text(json.dumps(MAC), encoding="utf-8")
    session("Background")
    fleet.main(["on", "--accounts", "claude1,claude3"])
    capsys.readouterr()
    assert fleet.main(["spawn", "--tier", "sonnet"]) == 0
    cap = capsys.readouterr()
    assert cap.err.count("fleet: warning: " + HEAD) == 1
    assert "W1 account=" in cap.out


def test_spawn_quiet_in_aqua(world, session, capsys):
    (world.sd / "test-cmd.json").write_text(json.dumps(MAC), encoding="utf-8")
    session("Aqua")
    fleet.main(["on", "--accounts", "claude1,claude3"])
    capsys.readouterr()
    assert fleet.main(["spawn", "--tier", "sonnet"]) == 0
    assert "launchd session" not in capsys.readouterr().err


def test_spawn_survives_a_failing_check(world, session, capsys, monkeypatch):
    (world.sd / "test-cmd.json").write_text(json.dumps(MAC), encoding="utf-8")

    def boom(*a, **kw):
        raise RuntimeError("launchctl broke")
    monkeypatch.setattr(gui_session, "session_kind", boom)
    fleet.main(["on", "--accounts", "claude1,claude3"])
    capsys.readouterr()
    assert fleet.main(["spawn", "--tier", "sonnet"]) == 0
    assert "W1 account=" in capsys.readouterr().out


# --- fleet_session_folder_786 ---------------------------------------------------------------------------------------
# #786: a session's fleet lives in one folder outside every worktree; each run it serves links to it.

@pytest.mark.usefixtures("_sid")
def test_set_on_puts_the_fleet_in_the_session_folder(tmp_path):
    A = run(tmp_path, "A")
    fleet_state.set_on(A, "x", ["claude1"])
    assert (A / "fleet.json").is_symlink() and same(fleet_state.path(A), home() / "fleet.json")
    assert fleet_state.is_on(A) and fleet_state.load(A)["owner_session"] == "s1"
    assert fleet_state.pointer_path("s1").read_text() == str(home()) + "\n"


@pytest.mark.usefixtures("_sid")
def test_writes_go_through_the_link(tmp_path):
    A = run(tmp_path, "A"); fleet_state.set_on(A, "x", [])
    fleet_state.add_worker(A, "W1", "p1", "claude1", "implementer", "sonnet")
    assert (A / "fleet.json").is_symlink()
    assert "W1" in fleet_state.load(home())["workers"]
    assert fleet_state.workers(A)["W1"]["state_dir"] == str(A.resolve())


@pytest.mark.usefixtures("_sid")
def test_removed_worktree_keeps_the_fleet(tmp_path):
    A = run(tmp_path, "A"); B = run(tmp_path, "B")
    fleet_state.set_on(A, "x", []); fleet_state.add_worker(A, "W1", "p1", "a", "g", "t")
    r = fleet_state.follow(B, "s1")
    assert r["to"] == str(B.resolve()) and r["home"] == str(home())
    assert r["line"] == f"fleet: this session's fleet in {home()} now also serves {B.resolve()} (1 workers)"
    fleet_state.add_worker(B, "W2", "p2", "a", "g", "t")
    shutil.rmtree(tmp_path / "B")
    assert fleet_state.is_on(A) and set(fleet_state.workers(A)) == {"W1", "W2"}
    assert fleet_state.workers(A)["W2"]["state_dir"] == str(B.resolve())
    assert "moved_to" not in fleet_state.load(A)


@pytest.mark.usefixtures("_sid")
def test_follow_adopts_a_plain_fleet(tmp_path):
    A = run(tmp_path, "A"); B = run(tmp_path, "B")
    fleet_state.save(A, {**fleet_state.default(), "on": True, "owner_session": "s1", "workers": {"W1": {"state": "busy"}}})
    fleet_state.remember(A, "s1")
    r = fleet_state.follow(B, "s1")
    assert (A / "fleet.json").is_symlink() and (B / "fleet.json").is_symlink()
    assert same(fleet_state.path(A), home() / "fleet.json") and same(fleet_state.path(B), home() / "fleet.json")
    assert fleet_state.load(B)["workers"]["W1"]["state_dir"] == str(A.resolve())
    assert r["from"] == str(A.resolve()) and r["line"].splitlines() == [
        f"fleet: this session's fleet moved from {A.resolve()} to {home()} (1 workers)",
        f"fleet: this session's fleet in {home()} now also serves {B.resolve()} (1 workers)"]
    assert same(fleet_state.session_fleet("s1"), home())


@pytest.mark.usefixtures("_sid")
def test_follow_in_its_own_run_adopts_only(tmp_path):
    A = run(tmp_path, "A")
    fleet_state.save(A, {**fleet_state.default(), "on": True, "owner_session": "s1"}); fleet_state.remember(A, "s1")
    r = fleet_state.follow(A, "s1")
    assert r["line"] == f"fleet: this session's fleet moved from {A.resolve()} to {home()} (0 workers)"
    assert fleet_state.follow(A, "s1") is None


@pytest.mark.usefixtures("_sid")
def test_follow_twice_is_a_no_op_session_folder(tmp_path):
    A = run(tmp_path, "A"); B = run(tmp_path, "B"); fleet_state.set_on(A, "x", [])
    assert fleet_state.follow(B, "s1") is not None
    assert fleet_state.follow(B, "s1") is None


@pytest.mark.usefixtures("_sid")
def test_follow_never_takes_a_run_with_its_own_fleet_on(tmp_path):
    A = run(tmp_path, "A"); B = run(tmp_path, "B"); fleet_state.set_on(A, "x", [])
    fleet_state.save(B, {**fleet_state.default(), "on": True, "owner_session": "s2"})
    assert fleet_state.follow(B, "s1") is None and not (B / "fleet.json").is_symlink()


@pytest.mark.usefixtures("_sid")
def test_follow_copies_no_reports(tmp_path):
    A = run(tmp_path, "A"); B = run(tmp_path, "B"); fleet_state.set_on(A, "x", [])
    (A / "fleet" / "reports").mkdir(parents=True); (A / "fleet" / "reports" / "R1.md").write_text("a")
    assert fleet_state.follow(B, "s1") is not None
    assert not (B / "fleet").exists()


@pytest.mark.usefixtures("_sid")
def test_set_off_drops_the_fleet_and_the_link(tmp_path):
    A = run(tmp_path, "A"); B = run(tmp_path, "B"); fleet_state.set_on(A, "x", []); fleet_state.follow(B, "s1")
    fleet_state.set_off(A)
    assert not os.path.lexists(A / "fleet.json") and not (home() / "fleet.json").exists()
    assert not fleet_state.is_on(B)


@pytest.mark.usefixtures("_sid")
def test_fleet_on_again_after_off_uses_the_session_folder(tmp_path):
    A = run(tmp_path, "A"); fleet_state.set_on(A, "x", []); fleet_state.set_off(A)
    fleet_state.set_on(A, "y", [])
    assert fleet_state.is_on(A) and same(fleet_state.path(A), home() / "fleet.json") and fleet_state.load(A)["label"] == "y"


@pytest.mark.usefixtures("_sid")
def test_set_on_moves_a_plain_fleet_with_its_workers(tmp_path):
    A = run(tmp_path, "A")
    fleet_state.save(A, {**fleet_state.default(), "workers": {"W1": {"state": "busy"}}, "next": 2})
    fleet_state.set_on(A, "x", [])
    assert (A / "fleet.json").is_symlink() and fleet_state.load(A)["next"] == 2
    assert fleet_state.load(A)["workers"]["W1"]["state_dir"] == str(A.resolve())


@pytest.mark.usefixtures("_sid")
def test_second_fleet_of_a_session_gets_its_own_folder(tmp_path):
    A = run(tmp_path, "A"); B = run(tmp_path, "B")
    fleet_state.set_on(A, "x", [])
    data = fleet_state.load(A); data["workers"]["L"] = {"role": "lead", "state": "busy"}; fleet_state.save(A, data)
    assert fleet_state.follow(B, "s1") is None
    fleet_state.set_on(B, "y", [])
    assert same(fleet_state.path(B), home("s1-2") / "fleet.json") and same(fleet_state.path(A), home() / "fleet.json")
    assert fleet_state.load(A)["label"] == "x" and fleet_state.load(B)["label"] == "y"


@pytest.mark.usefixtures("_sid")
def test_no_session_id_keeps_the_plain_file(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID")
    A = run(tmp_path, "A"); fleet_state.set_on(A, "x", [])
    assert not (A / "fleet.json").is_symlink() and fleet_state.is_on(A)
    assert not (state.home() / "fleets").exists()


@pytest.mark.usefixtures("_sid")
def test_new_home():
    assert same(fleet_state.new_home("s1"), state.home() / "fleets" / "s1")
    fleet_state.save(state.home() / "fleets" / "s1", {**fleet_state.default(), "on": True})
    assert same(fleet_state.new_home("s1"), state.home() / "fleets" / "s1-2")


@pytest.mark.usefixtures("_sid")
def test_prune_drops_old_fleet_folders(tmp_path):
    old = state.home() / "fleets" / "old"; old.mkdir(parents=True); (old / "fleet.json").write_text("{}")
    t = old.stat().st_mtime - state.PRUNE_S - 60
    os.utime(old / "fleet.json", (t, t)); os.utime(old, (t, t))
    A = run(tmp_path, "A"); fleet_state.set_on(A, "x", [])
    assert not old.exists() and (state.home() / "fleets" / "s1").is_dir()


@pytest.mark.usefixtures("_sid")
def test_lock_retries_when_the_file_became_a_link(tmp_path, monkeypatch):
    A = run(tmp_path, "A"); fleet_state.save(A, {**fleet_state.default(), "on": True})
    h = state.home() / "fleets" / "h"; fleet_state.save(h, {**fleet_state.default(), "on": True, "label": "home"})
    orig, calls = fleet_state.path, []
    def path(sd):
        p = orig(sd)
        if not calls:
            calls.append(1); fleet_state.link(A, h)
        return p
    monkeypatch.setattr(stores_fleet, "path", path)  # locked and load moved there (W2.0) and call its own path
    with fleet_state.locked(A):
        label = fleet_state.load(A)["label"]
    assert label == "home" and (h / "fleet.json.lock").exists()


@pytest.mark.usefixtures("_sid")
def test_failed_adoption_leaves_the_run_file(tmp_path, monkeypatch):
    A = run(tmp_path, "A"); B = run(tmp_path, "B")
    fleet_state.save(A, {**fleet_state.default(), "on": True, "owner_session": "s1"}); fleet_state.remember(A, "s1")
    def boom(sd, h):
        raise OSError("read-only")
    monkeypatch.setattr(fleet_state, "link", boom)
    assert fleet_state.follow(B, "s1") is None
    assert not (A / "fleet.json").is_symlink() and fleet_state.is_on(A)
    assert not (state.home() / "fleets" / "s1" / "fleet.json").exists() and not fleet_state.is_on(B)


# --- fleet_worktree_removed_786 -------------------------------------------------------------------------------------
# #786: removing a worktree the session's fleet served leaves the fleet and its workers in the session folder.

@pytest.fixture
def env_worktree_removed(monkeypatch):
    for v in ("CLAUDE_CODE_SESSION_ID", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    monkeypatch.setattr(fleet_panes, "agent_gone", lambda *a, **k: False)


def worker_worktree_removed(sd, wid, task):
    data = fleet_state.load(sd)
    data["workers"][wid] = {"name": "sl-" + wid.lower(), "state": "busy", "task": task, "account": "x", "pane_id": "p", "state_dir": str(sd.resolve())}
    fleet_state.save(sd, data)


@pytest.mark.usefixtures("env_worktree_removed")
def test_status_in_a_lists_workers_after_b_is_removed(tmp_path, capsys):
    A, B = run(tmp_path, "A"), run(tmp_path, "B")
    assert fleet_cli.main(["on", "--plan", str(A)]) == 0
    worker_worktree_removed(A, "W1", "T1")
    assert fleet_cli.main(["status", "--plan", str(B)]) == 0
    worker_worktree_removed(B, "W2", "T2")
    shutil.rmtree(tmp_path / "B")
    capsys.readouterr()
    assert fleet_cli.main(["status", "--plan", str(A)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "fleet: on"
    assert any(l.startswith("W1 busy") for l in out) and any(l.startswith("W2 busy") for l in out)


@pytest.mark.usefixtures("env_worktree_removed")
def test_fleet_file_lives_outside_the_runs(tmp_path):
    A = run(tmp_path, "A")
    assert fleet_cli.main(["on", "--plan", str(A)]) == 0
    assert (A / "fleet.json").is_symlink()
    assert fleet_state.path(A).resolve() == (state.home() / "fleets" / "s1" / "fleet.json").resolve()
