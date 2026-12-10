import contextlib
import sys
from pathlib import Path

import pytest

SCRIPTS = (Path(__file__).resolve().parents[2] / "skills"
           / "subagent-driven-development" / "scripts")
sys.path.insert(0, str(SCRIPTS))
import jsonfile  # noqa: E402
import telemetry  # noqa: E402


def _raising_lock(monkeypatch):
    files = []

    def lock(f):
        files.append(f)
        raise OSError("no locks")

    monkeypatch.setattr(jsonfile, "_lock", lock)
    return files


def test_best_effort_runs_block_when_open_fails(tmp_path):
    runs = []
    with jsonfile.locked(tmp_path / "missing-dir" / "x.lock", best_effort=True):
        runs.append(1)
    assert runs == [1]
    assert list(tmp_path.iterdir()) == []


def test_best_effort_runs_block_when_lock_raises(tmp_path, monkeypatch):
    files = _raising_lock(monkeypatch)
    runs = []
    with jsonfile.locked(tmp_path / "x.lock", best_effort=True):
        runs.append(1)
    assert runs == [1]
    assert [f.closed for f in files] == [True]


def test_interrupt_during_lock_closes_handle(tmp_path, monkeypatch):
    files = []

    def lock(f):
        files.append(f)
        raise KeyboardInterrupt

    monkeypatch.setattr(jsonfile, "_lock", lock)
    caught = None
    try:
        with jsonfile.locked(tmp_path / "x.lock", best_effort=True):
            pass
    except KeyboardInterrupt as e:
        caught = e  # keeps the traceback, and so the frame, alive
    assert caught is not None
    assert [f.closed for f in files] == [True]


def test_strict_lock_still_raises(tmp_path):
    runs = []
    with pytest.raises(FileNotFoundError):
        with jsonfile.locked(tmp_path / "missing-dir" / "x.lock"):
            runs.append(1)
    assert runs == []


def test_block_exception_propagates_under_best_effort(tmp_path):
    runs = []
    for path in (tmp_path / "x.lock", tmp_path / "missing-dir" / "x.lock"):
        with pytest.raises(ValueError, match="boom"):
            with jsonfile.locked(path, best_effort=True):
                runs.append(path)
                raise ValueError("boom")
    assert runs == [tmp_path / "x.lock", tmp_path / "missing-dir" / "x.lock"]


def _full_log(tmp_path, monkeypatch):
    monkeypatch.setattr(telemetry, "MAX_BYTES", 4)
    log = tmp_path / "events.jsonl"
    log.write_text("full\n")
    return log


def test_rotate_uses_jsonfile_lock_best_effort(tmp_path, monkeypatch):
    log = _full_log(tmp_path, monkeypatch)
    calls = []
    real = jsonfile.locked

    @contextlib.contextmanager
    def locked(path, **kw):
        calls.append((Path(path), kw))
        with real(path, **kw):
            yield

    monkeypatch.setattr(jsonfile, "locked", locked)
    telemetry._rotate(log)
    assert calls == [(tmp_path / "telemetry" / "rotate.lock", {"best_effort": True})]
    assert not log.exists()
    assert (tmp_path / "events.jsonl.1").read_text() == "full\n"


def test_rotate_runs_when_lock_unavailable(tmp_path, monkeypatch):
    log = _full_log(tmp_path, monkeypatch)
    files = _raising_lock(monkeypatch)
    telemetry._rotate(log)
    assert len(files) == 1
    assert (tmp_path / "events.jsonl.1").read_text() == "full\n"
