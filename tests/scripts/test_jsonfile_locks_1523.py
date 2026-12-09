import contextlib
import json
import os
import sys
from pathlib import Path

import pytest

SCRIPTS = (Path(__file__).resolve().parents[2] / "skills"
           / "subagent-driven-development" / "scripts")
sys.path.insert(0, str(SCRIPTS))
import accounts  # noqa: E402
import backlog_state  # noqa: E402
import experiment  # noqa: E402
import jsonfile  # noqa: E402
import opinion_records  # noqa: E402


def _record(monkeypatch, calls):
    real_locked, real_read, real_write = jsonfile.locked, jsonfile.read_object, jsonfile.write_atomic

    @contextlib.contextmanager
    def locked(p):
        calls.append(("locked", Path(p)))
        with real_locked(p):
            yield

    def read_object(p, **kw):
        calls.append(("read", Path(p)))
        return real_read(p, **kw)

    def write_atomic(p, data, **kw):
        calls.append(("write", Path(p), kw))
        return real_write(p, data, **kw)

    monkeypatch.setattr(jsonfile, "locked", locked)
    monkeypatch.setattr(jsonfile, "read_object", read_object)
    monkeypatch.setattr(jsonfile, "write_atomic", write_atomic)


REPORT = {"accounts": [{"name": "a", "n": 1, "limits": [{"x": 1}]}]}


def test_accounts_remember_locks_reads_writes_through_helpers(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    store = tmp_path / "usage-last.json"
    store.write_text("[1]")
    calls = []
    _record(monkeypatch, calls)
    accounts._remember(REPORT, 5.0)
    assert ("locked", store.with_name("usage-last.json.lock")) in calls
    assert ("read", store) in calls
    assert ("write", store, {"mode": 0o600}) in calls
    assert list(json.loads(store.read_text())) == ["a"]

    def boom(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(jsonfile, "write_atomic", boom)
    assert accounts._remember(REPORT, 6.0) is None


def test_accounts_load_uses_read_object(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    (tmp_path / "usage-last.json").write_text('{"a": 1}')
    calls = []
    _record(monkeypatch, calls)
    assert accounts._load() == {"a": 1}
    assert ("read", tmp_path / "usage-last.json") in calls


def test_backlog_state_update_locks_and_writes_through_helpers(tmp_path, monkeypatch):
    p = tmp_path / "sub" / "backlog.json"
    calls = []
    _record(monkeypatch, calls)

    def fn(d):
        d["titles"]["1"] = "x"
        return "result"
    assert backlog_state.update(p, fn) == "result"
    assert ("locked", tmp_path / "sub" / "backlog.json.lock") in calls
    assert any(c[0] == "write" and c[1] == p for c in calls)
    d = backlog_state.load(p)
    assert p.read_text() == json.dumps(d, indent=2)
    assert d["titles"] == {"1": "x"}


def test_opinion_records_locked_uses_jsonfile(tmp_path, monkeypatch):
    calls = []
    _record(monkeypatch, calls)
    with opinion_records.locked(tmp_path):
        assert (tmp_path / "opinions").is_dir()
    assert ("locked", tmp_path / "opinions" / "lock") in calls
    opinion_records._save(tmp_path, {"nonce": "n1", "state": "starting"})
    assert any(c[0] == "write" and c[1].name == "n1.json" for c in calls)
    assert opinion_records.load(tmp_path, "n1")["state"] == "starting"


def test_experiment_locks_use_jsonfile(tmp_path, monkeypatch):
    calls = []
    _record(monkeypatch, calls)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    experiment._write(tmp_path / "x" / "e.json", {"a": 1})
    assert ("write", tmp_path / "x" / "e.json", {}) in calls
    assert json.loads((tmp_path / "x" / "e.json").read_text()) == {"a": 1}
    g = tmp_path / "home" / experiment.NAME
    g.parent.mkdir()
    g.write_text(json.dumps({"id": "e", "runs_left": 1, "min_tasks": 0}))
    sl = tmp_path / "sl"
    sl.mkdir()
    plan = tmp_path / "plan.md"
    plan.write_text("x")
    import plan_tools
    monkeypatch.setattr(plan_tools.Plan, "load", staticmethod(lambda p: type("P", (), {"tasks": [1]})()))
    assert experiment.claim(plan, sl)["id"] == "e"
    assert ("locked", g.with_name(experiment.NAME + ".lock")) in calls


def test_experiment_arms_lock_uses_jsonfile_in_set_arms_and_assign(tmp_path, monkeypatch):
    calls = []
    _record(monkeypatch, calls)
    lock = experiment._arms_path(tmp_path).with_name(experiment.ARMS_NAME + ".lock")
    assert experiment.assign(tmp_path, "b1") is None
    assert ("locked", lock) in calls
    calls.clear()
    with pytest.raises(experiment.ExperimentError):
        experiment.set_arms(tmp_path, "e1", ["only-one"])
    assert ("locked", lock) not in calls  # refused before the lock
    with pytest.raises(experiment.ExperimentError):
        experiment.set_arms(tmp_path, "e1", ["no-such-a", "no-such-b"])
    assert ("locked", lock) in calls


def test_helpers_keep_a_path_argument_under_nt(tmp_path, monkeypatch):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text('{"a": 1}')
    monkeypatch.setattr(jsonfile.os, "name", "nt")
    assert jsonfile.read_object(a) == {"a": 1}
    jsonfile.write_atomic(b, "x")
    monkeypatch.undo()
    assert b.read_text() == "x"


def test_write_atomic_bytes_and_str_round_trip_byte_exact(tmp_path):
    jsonfile.write_atomic(tmp_path / "b", b"a\nb")
    jsonfile.write_atomic(tmp_path / "s", "a\nb\n")
    assert (tmp_path / "b").read_bytes() == b"a\nb"
    assert (tmp_path / "s").read_bytes() == b"a" + os.linesep.encode() + b"b" + os.linesep.encode()
