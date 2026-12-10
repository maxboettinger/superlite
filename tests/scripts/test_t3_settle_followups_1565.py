"""t3-settle follow-ups: one formatter, a failed handshake, a lost done move, the dispatch fallback (#1565)."""
import pytest
from test_fleet_placement_spawn import pl, _fail_send  # noqa: F401
from helpers.fleet import world  # noqa: F401
from test_opinion_cleanup import run, git  # noqa: F401
from test_t3_spawn import env, _go  # noqa: F401
import fleet  # noqa: E402
import fleet_io as fio  # noqa: E402
import opinion_cleanup  # noqa: E402
import t3_client  # noqa: E402
import t3_ready  # noqa: E402


def test_settle_line_text():
    assert t3_client.settle_line("t-1") == "t3-settle: call t3_thread_organize action=settle threadId=t-1"


def test_failed_handshake_prints_settle(env, capsys, monkeypatch):
    seen = []

    def wait(address, thread, run, nonce):
        seen.append(thread)
        return ("no_ready", "") if len(seen) == 1 else ("ready", "")
    monkeypatch.setattr(t3_ready, "wait_ready", wait)
    with pytest.raises(fleet._Slow):
        _go(env)
    _go(env, after=fleet._Slow("W0", "claude2", "slow"))
    out = capsys.readouterr().out
    first, second = seen
    assert first != second
    assert out.count(t3_client.settle_line(first)) == 1 and t3_client.settle_line(second) not in out


@pytest.mark.parametrize("verdict", ["timeout", "blocked"])
def test_stopping_handshake_prints_no_settle(env, capsys, verdict):
    env.ready["v"] = (verdict, "running")
    with pytest.raises(fleet._Slow):
        _go(env)
    out = capsys.readouterr().out
    assert "t3-stop" in out and "t3-settle" not in out


def test_lost_done_move_prints_no_settle(run, monkeypatch):
    rec, t = run.pending()
    real = opinion_cleanup._move
    monkeypatch.setattr(opinion_cleanup, "_move", lambda sd, r, folder=None, **f: False if f.get("state") == "done" else real(sd, r, folder, **f))
    ok, lines = opinion_cleanup.clean_one(run.sd, rec)
    assert ok and not any("t3-settle" in x for x in lines)


def test_dispatch_fallback_keeps_settle_line(pl, capsys, monkeypatch):  # noqa: F811
    _fail_send(pl, monkeypatch, {"W1"})

    def stop(sd, ids=None, **k):
        print("t3-settle: call t3_thread_organize action=settle threadId=t-2")
        print("W9 stopped (thread t-2 idle)")
    monkeypatch.setattr(fio, "stop", stop)
    assert fleet.main(["spawn", "--role", "research", "--brief", str(pl.brief)]) == 0
    out = capsys.readouterr().out
    assert "t3-settle: call t3_thread_organize action=settle threadId=t-2" in out and "W9 stopped" not in out
