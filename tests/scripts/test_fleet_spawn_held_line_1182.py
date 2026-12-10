# tests/scripts/test_fleet_spawn_held_line_1182.py
import sys
from test_fleet import world  # noqa: F401 (world is the fixture)
from test_fleet_placement_spawn import pl, _fail_send  # noqa: F401 (pl is the fixture)
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
from superlite.fleet import panes as _fleet_panes  # noqa: E402
import fleet  # noqa: E402
import fleet_io as fio  # noqa: E402
import fleet_remote_worker as frw  # noqa: E402


def _wire(monkeypatch, fail_ids=(), seen=None, capsys=None, hook=None):
    stub = frw.spawn

    def spawn(sd, role, tier, project, label, *a, **k):
        w = stub(sd, role, tier, project, label, *a, **k)
        print(f"{w['id']} account=claude1 pane=p machine={label}")
        return w
    monkeypatch.setattr(frw, "spawn", spawn)

    def send(sd, wid, b, label="", **k):
        if seen is not None:
            got = capsys.readouterr().out
            print(got, end="")
            seen.append("W1 account=claude1 pane=p machine=box" in got)
        if hook:
            hook(sd)
        if wid in fail_ids:
            print(f"{wid} remote send chatter")
            raise fleet.hc.HerdrError("account_signed_out", "the account claude1 is not signed in on box; run /login for it there")
        print(f"{wid} {label or 'b'} sent")
    monkeypatch.setattr(fio, "send_brief", send)


def _lines(capsys):
    return capsys.readouterr().out.splitlines()


def test_signed_out_send_drops_remote_worker_line(pl, capsys, monkeypatch):
    _wire(monkeypatch, {"W1"})
    monkeypatch.setattr(fio, "stop", lambda sd, ids=None, **k: None)
    assert fleet.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    out = _lines(capsys)
    assert not [x for x in out if x.startswith("W1 ")]
    assert "W2 local" in out
    pi = [i for i, x in enumerate(out) if x.startswith("placement:")]
    assert len(pi) == 1 and out.index("W2 b sent") > pi[0]


def test_placed_send_ok_prints_held_line_before_sent(pl, capsys, monkeypatch):
    seen = []
    _wire(monkeypatch, seen=seen, capsys=capsys)
    assert fleet.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert seen == [False]
    out = _lines(capsys)
    held, sent = "W1 account=claude1 pane=p machine=box", "W1 b sent"
    assert out.count(held) == 1 and out.count(sent) == 1 and out.index(held) < out.index(sent)


def test_forced_machine_prints_worker_line_at_once(pl, capsys, monkeypatch):
    seen = []
    _wire(monkeypatch, seen=seen, capsys=capsys)
    assert fleet.main(["spawn", "--machine", "box", "--role", "research", "--brief", str(pl.brief)]) == 0
    assert seen == [True]
    out = _lines(capsys)
    held = "W1 account=claude1 pane=p machine=box"
    assert out.count(held) == 1 and out.index(held) < out.index("W1 b sent")


def test_unplaced_spawn_unchanged(pl, capsys, monkeypatch):
    _wire(monkeypatch)
    pl.pick = None
    assert fleet.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    out = _lines(capsys)
    assert "W1 local" in out and "W1 b sent" in out and not [x for x in out if x.startswith("placement:")]


def test_gone_record_prints_no_worker_line(pl, capsys, monkeypatch):
    def vanish(sd):
        d = fleet.fs.load(sd)
        d["workers"].pop("W1", None)
        fleet.fs.save(sd, d)
        raise fleet.hc.HerdrError("timeout", "timed out")
    _wire(monkeypatch, hook=vanish)
    wired = frw.spawn
    monkeypatch.setattr(frw, "spawn", lambda *a, **k: {**wired(*a, **k), "pane_id": "p"})
    calls = []
    monkeypatch.setattr(_fleet_panes, "_inflight", lambda sd, wid, pane, **k: calls.append((wid, pane)))
    rc = fleet.main(["spawn", "--role", "research", "--brief", str(pl.brief)])
    out = capsys.readouterr()
    assert rc == 3
    assert calls == [("W1", "p")]
    assert "KeyError" not in out.out + out.err
    assert "W1" in out.out and "another run may share or have replaced this fleet file" in out.out
    assert not [x for x in out.out.splitlines() if x.startswith("W1 account=")]


def test_unexpected_send_error_still_prints_held_line(pl, capsys, monkeypatch):
    def boom(sd):
        raise RuntimeError("boom")
    _wire(monkeypatch, hook=boom)
    assert fleet.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 3
    assert "W1 account=claude1 pane=p machine=box" in _lines(capsys)
