"""sl backlog run takes fleet ownership for the session that runs it (#1603)."""
import json, sys
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_run as br  # noqa: E402
import fleet_state as fs  # noqa: E402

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
    fs.save(sd, {**fs.default(), "on": True, "owner_session": OLD, "owner_pid": 1})
    return sd


def test_moves_owner(env):
    assert br.take_fleet(env) == "fleet: owner_session moved from aaaa1111 to bbbb2222 (sl backlog run runs here)"
    d = fs.load(env)
    assert d["owner_session"] == NEW and d["owner_pid"] == 4242
    assert fs.session_fleet(NEW) == fs.path(env).parent.resolve()


def test_same_session_none(env):
    fs.save(env, {**fs.load(env), "owner_session": NEW})
    before = fs.path(env).read_bytes()
    assert br.take_fleet(env) is None and fs.path(env).read_bytes() == before


def test_same_owner_repairs_pointer(env):
    fs.save(env, {**fs.load(env), "owner_session": NEW})
    assert fs.session_fleet(NEW) is None
    assert br.take_fleet(env) is None
    assert fs.session_fleet(NEW) == fs.path(env).parent.resolve()


def test_pointer_failure_named(env, monkeypatch):
    monkeypatch.setattr(fs, "remember", lambda sd, sid=None: None)
    assert br.take_fleet(env).endswith("; the session pointer was not written")


def test_fleet_off_none(env):
    fs.save(env, {**fs.load(env), "on": False})
    before = fs.path(env).read_bytes()
    assert br.take_fleet(env) is None and fs.path(env).read_bytes() == before


def test_no_session_none(env, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SESSION_ID")
    before = fs.path(env).read_bytes()
    assert br.take_fleet(env) is None and fs.path(env).read_bytes() == before


def test_other_fleet_kept(env, tmp_path):
    other = tmp_path / "other" / ".superlite"
    other.mkdir(parents=True)
    fs.save(other, {**fs.default(), "on": True, "owner_session": NEW})
    fs.remember(other, NEW)
    before = fs.path(env).read_bytes()
    assert br.take_fleet(env) is None and fs.path(env).read_bytes() == before


def test_no_pid_drops_old_pid(env, monkeypatch):
    monkeypatch.delenv("CLAUDE_PID")
    br.take_fleet(env)
    d = fs.load(env)
    assert d["owner_session"] == NEW and "owner_pid" not in d


def test_cmd_run_calls_it(env, monkeypatch, capsys):
    root = env.parent
    monkeypatch.setattr(br, "_root", lambda: root)
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    calls = []
    monkeypatch.setattr(br, "take_fleet", lambda sd: calls.append(sd) or "fleet: moved")
    monkeypatch.setattr(br.time, "monotonic", lambda: 0.0)
    monkeypatch.setattr(br.bs, "load", lambda p: (_ for _ in ()).throw(RuntimeError("stop")))
    with pytest.raises(Exception):
        br.main(["run", "--timeout", "0", "--poll", "0"])
    assert calls == [root / ".superlite"] and capsys.readouterr().err.count("fleet: moved") == 1


def test_fleet_off_during_lock_wait_none(env, monkeypatch):
    real = fs.locked

    import contextlib

    @contextlib.contextmanager
    def off_wins(sd):
        with real(sd):
            fs.path(sd).unlink()  # fleet off wins the lock and deletes fleet.json
            yield

    monkeypatch.setattr(fs, "locked", off_wins)
    assert br.take_fleet(env) is None
    assert not fs.path(env).exists()
