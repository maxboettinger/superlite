"""t3-settle lines: the coordinator settles each T3 thread superlite is done with (#1565)."""
import io
import contextlib
import pytest
from test_fleet_t3_cli import FakeT3, _use, _rec, _fleet, _workers  # noqa: F401
from test_fleet_t3_cli import fleet, world  # noqa: F401
from test_opinion_cleanup import Run, git, run  # noqa: F401
import fleet_io  # noqa: E402
import fleet_t3  # noqa: E402
import opinion_cleanup  # noqa: E402
import opinion_git  # noqa: E402
import worker_backend as wb  # noqa: E402

SETTLE1 = "t3-settle: call t3_thread_organize action=settle threadId=thr-1"


def test_stop_idle_t3_worker_prints_settle(world, monkeypatch, capsys):
    _use(monkeypatch, FakeT3("stopped"))
    _fleet(world, {"W1": _rec()})
    assert fleet.main(["stop", "W1"]) == 0
    out = capsys.readouterr().out
    assert SETTLE1 in out and "t3-stop" not in out


def test_stop_working_t3_worker_prints_no_settle(world, monkeypatch, capsys):
    _use(monkeypatch, FakeT3("stopping"))
    _fleet(world, {"W1": _rec(state="busy", task="T1")})
    assert fleet.main(["stop", "W1"]) == 3
    out = capsys.readouterr().out
    assert "t3-stop" in out and "t3-settle" not in out


def test_finish_stopping_idle_adds_settle(world, monkeypatch):
    _use(monkeypatch, FakeT3(st={"t3:thr-1": "idle"}))
    _fleet(world, {"W1": _rec(state="stopping", task="T1")})
    assert fleet.finish_stopping(world.sd) == ["W1 stopped (thread thr-1 idle)", SETTLE1]


def test_finish_stopping_gone_no_settle(world, monkeypatch):
    _use(monkeypatch, FakeT3(st={"t3:thr-1": "gone"}))
    _fleet(world, {"W1": _rec(state="stopping", task="T1")})
    assert fleet.finish_stopping(world.sd) == ["W1 stopped (thread thr-1 gone)"]


def test_one_turn_release_prints_settle(world, monkeypatch, capsys):
    _use(monkeypatch, FakeT3("stopped"))
    _fleet(world, {"W1": _rec(one_turn=True)})
    fleet_io._stop_worker(world.sd, "W1")
    assert SETTLE1 in capsys.readouterr().out


def test_herdr_stop_prints_no_settle(world, monkeypatch, capsys):
    fake = FakeT3("stopped")
    monkeypatch.setattr(wb, "get", lambda name, client=None: fake if name == "t3" else wb.HerdrBackend(client))
    _fleet(world, {"W1": {"name": "sl-x", "state": "ready", "role": "implementer", "pane_id": "w6:p1", "thread": "thr-1"}}, backend="herdr")
    fleet.main(["stop", "W1"])
    assert "t3-settle" not in capsys.readouterr().out


def test_opinion_remove_adds_settle(run):
    rec, t = run.pending()
    ok, lines = opinion_cleanup.clean_one(run.sd, rec)
    assert ok and lines[-1] == opinion_cleanup.settle_line(t["threadId"]) and run.state(rec) == "done"


def test_opinion_retry_no_settle(run):
    rec, t = run.pending()
    git(run.root, "worktree", "lock", t["worktreePath"])
    ok, lines = opinion_cleanup.clean_one(run.sd, rec)
    assert not ok and not any("t3-settle" in x for x in lines) and run.state(rec) == "pending"
    git(run.root, "worktree", "unlock", t["worktreePath"])


def test_settle_texts_equal():
    assert fleet_t3.SETTLE_LINE.format(thread="x") == opinion_cleanup.settle_line("x")
    assert opinion_cleanup.settle_line("t-9") == "t3-settle: call t3_thread_organize action=settle threadId=t-9"
    assert "t3-stop" not in fleet_t3.SETTLE_LINE
