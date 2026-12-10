"""A machine whose worker panes vanished is skipped by placement (#1292)."""
import json
from test_backlog_run import fleet_of  # noqa: F401
from helpers.backlog import backlog_run_bk as bk, get, run, running  # noqa: F401
from test_backlog_gone_996 import REMOTE, fake_listing, later  # noqa: F401
from test_fleet_remote_worker import started  # noqa: F401
from helpers.fleet import fleet_remote_worker_world as world, record  # noqa: F401
import fleet_placement as fp  # noqa: E402


def test_skip_gone_writes_and_returns(tmp_path):
    line = fp.skip_gone(tmp_path, "m1", ["W3", "W4"], now=1.0)
    assert line == "placement: m1 skipped for 10 min: panes of W3 W4 vanished before their reports"
    assert json.loads((tmp_path / "room-skip.json").read_text()) == {"m1": {"until": 601.0, "why": "panes of W3 W4 vanished"}}


def test_remote_gone_skips_machine_once(bk, capsys, monkeypatch):
    wt = running(bk); bk.states.update({"sl-m-W1": "working", "sl-r-w2": "working"})
    fleet_of(bk, wt, W2=dict(REMOTE))
    fake_listing(monkeypatch, {})
    assert run(capsys, "wait", "--timeout", "0") == (0, "TIMEOUT\n")
    later(monkeypatch)
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert rc == 0 and "B1 worker panes gone: W2; lead W1 told" in out
    assert "placement: m1 skipped for 10 min: panes of W2 vanished before their reports" in out
    sk = json.loads((wt / ".superlite" / "room-skip.json").read_text())
    assert sk["m1"]["why"] == "panes of W2 vanished"
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "placement:" not in out


def test_local_gone_and_unreachable_write_no_skip(bk, capsys, monkeypatch):
    wt = running(bk); bk.states["sl-m-W1"] = "working"
    fleet_of(bk, wt, W2={"name": "sl-l-w2", "state": "busy", "task": "T1", "sent": 3})
    run(capsys, "wait", "--timeout", "0"); later(monkeypatch)
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert "worker panes gone: W2" in out and "placement:" not in out
    assert not (wt / ".superlite" / "room-skip.json").exists()
    wt2 = running(bk, gone_seen={"W2": 0}); fleet_of(bk, wt2, W2=dict(REMOTE))
    fake_listing(monkeypatch, {"sl-r-w2": None})
    run(capsys, "wait", "--timeout", "0")
    assert not (wt2 / ".superlite" / "room-skip.json").exists()
