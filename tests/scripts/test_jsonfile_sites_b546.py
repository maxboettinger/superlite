"""plan_tools.record_sent and testcmd.record_seed use jsonfile.locked and jsonfile.write_atomic (#1772)."""
from __future__ import annotations

import contextlib
import json
import sys

from test_lint_frozen_sent_1315 import plan
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import jsonfile  # noqa: E402
from superlite.orchestrator import plan_ops as _plan_tools_orchestrator  # noqa: E402
import plan_tools  # noqa: E402
import testcmd  # noqa: E402


def spy(monkeypatch):
    writes, locks = [], []
    real_write, real_locked = jsonfile.write_atomic, jsonfile.locked

    def write(path, data, **kw):
        writes.append((path, data, kw))
        return real_write(path, data, **kw)

    @contextlib.contextmanager
    def locked(path, **kw):
        locks.append(path)
        with real_locked(path, **kw):
            yield

    monkeypatch.setattr(jsonfile, "write_atomic", write)
    monkeypatch.setattr(jsonfile, "locked", locked)
    return writes, locks


def test_record_sent_locks_and_writes_through_jsonfile(tmp_path, monkeypatch):
    p = plan(tmp_path)
    sd = tmp_path / ".superlite"
    plan_tools.record_sent(sd, str(p), ["T1"])
    first = json.loads((sd / "sent.json").read_text())
    writes, locks = spy(monkeypatch)
    plan_tools.record_sent(sd, str(p), ["T2"])
    assert locks == [sd / "sent.json.lock"]
    assert len(writes) == 1
    path, text, kw = writes[0]
    assert path == sd / "sent.json" and kw == {"mkdir": False}
    got = json.loads((sd / "sent.json").read_text())
    assert sorted(got) == ["T1", "T2"] and got["T1"] == first["T1"]
    assert (sd / "sent.json").read_text() == json.dumps(got, indent=1) + "\n" == text
    assert [x.name for x in sd.iterdir() if x.name.endswith(".tmp")] == []


def test_record_seed_writes_bytes_through_jsonfile(tmp_path, monkeypatch):
    wt = tmp_path / "wt"
    (wt / ".superlite").mkdir(parents=True)
    src = wt / testcmd.CONFIG
    src.write_bytes(b'{"a": 1}\r\n')
    writes, _ = spy(monkeypatch)
    assert testcmd.record_seed(wt) is True
    assert writes == [(wt / testcmd.SEEDED, b'{"a": 1}\r\n', {"mkdir": False})]
    assert (wt / testcmd.SEEDED).read_bytes() == src.read_bytes()
    assert list((wt / ".superlite").glob("*.tmp")) == []


def test_record_sent_reads_and_writes_inside_the_lock(tmp_path, monkeypatch):
    p = plan(tmp_path)
    sd = tmp_path / ".superlite"
    plan_tools.record_sent(sd, str(p), ["T1"])
    events = []
    real_write, real_locked, real_read = jsonfile.write_atomic, jsonfile.locked, plan_tools._sent_records

    @contextlib.contextmanager
    def locked(path, **kw):
        events.append("enter")
        with real_locked(path, **kw):
            yield
        events.append("exit")

    def write(path, data, **kw):
        events.append("write")
        return real_write(path, data, **kw)

    def read(path):
        events.append("read")
        return real_read(path)

    monkeypatch.setattr(jsonfile, "locked", locked)
    monkeypatch.setattr(jsonfile, "write_atomic", write)
    monkeypatch.setattr(_plan_tools_orchestrator, "_sent_records", read)  # record_sent moved there (W3-A)
    plan_tools.record_sent(sd, str(p), ["T2"])
    assert events == ["enter", "read", "write", "exit"]
