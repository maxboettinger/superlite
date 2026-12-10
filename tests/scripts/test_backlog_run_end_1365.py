"""Run end lines for queued from-main ships and start --room-wait (#1365)."""
import sys
from backlog_fixtures import batch as b
from helpers.backlog import backlog_run_bk as bk, get, run, put as bput  # noqa: F401
from test_backlog_run_end_590 import HEAD, end, put, rk  # noqa: F401
from test_backlog_run_loop_673 import clock  # noqa: F401
from helpers import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_run as br  # noqa: E402
import ship_lock  # noqa: E402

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
    put(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], "parked"))
    lock(monkeypatch, tmp_path, "B9", "B2")
    assert end(rk) == [OFF, SHIP.format("waits for")]


def test_run_end_names_a_running_ship_next_to_live_workers(rk, monkeypatch, tmp_path):
    put(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], "parked"))
    rk.workers = {"W3": {"state": "idle"}}
    lock(monkeypatch, tmp_path, "B2")
    assert end(rk) == [HEAD + "live workers W3 still run: sl fleet off stops and clears them", SHIP.format("holds")]


def test_run_end_ignores_a_stale_holder_and_other_batches(rk, monkeypatch, tmp_path):
    put(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], "parked"))
    lock(monkeypatch, tmp_path, "B2")
    monkeypatch.setattr(br, "_now_ms", lambda: 4000 + ship_lock.STALE_MS + 1)
    assert end(rk) == [OFF]
    ship_lock.release(ship_lock.lock_path("o/r"), "B2")
    lock(monkeypatch, tmp_path, "B8")
    assert end(rk) == [OFF]


def test_run_end_survives_a_broken_lock(rk, monkeypatch):
    put(rk, b("B2", ["b"], "parked"))
    def boom(*a):
        raise OSError("gone")
    monkeypatch.setattr(ship_lock, "waiters", boom)
    assert end(rk) == [OFF]


def test_no_run_end_while_a_resumable_batch_is_left(rk):
    put(rk, b("B1", ["a"], "shipped"), b("B2", ["b"], "parked", after=["B1"]))
    assert end(rk) == []
    put(rk, b("B1", ["a"], "parked"), b("B2", ["b"], "parked", after=["B1"]))
    assert end(rk) == [OFF]


def test_start_room_wait_starts_once_a_slot_frees(bk, capsys, clock, monkeypatch):
    import backlog_cap
    caps = iter([(0, "cap: 0 (room 0)")] * 2)
    monkeypatch.setattr(backlog_cap, "start_cap", lambda *a, **k: next(caps, (1, "cap: 1 (room 2)")))
    bput(bk, b("B1", ["a.py"], "parked", reason="r"))
    rc = br.main(["start", "B1", "--room-wait", "60", "--retry", "10"])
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
    import backlog_cap
    caps = iter([(0, "cap: 0 (room 0, load 5)"), (0, "cap: 0 (room 0, load 6)")])
    monkeypatch.setattr(backlog_cap, "start_cap", lambda *a, **k: next(caps, (1, "cap: 1 (room 2)")))
    bput(bk, b("B1", ["a.py"], "parked", reason="r"))
    rc = br.main(["start", "B1", "--room-wait", "60", "--retry", "10"])
    lines = capsys.readouterr().out.splitlines()
    assert rc == 0 and [x for x in lines if x.startswith("cap: ")] == ["cap: 0 (room 0, load 5)", "cap: 1 (room 2)"]
