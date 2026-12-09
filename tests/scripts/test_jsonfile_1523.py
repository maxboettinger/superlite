import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = (Path(__file__).resolve().parents[2] / "skills"
           / "subagent-driven-development" / "scripts")
sys.path.insert(0, str(SCRIPTS))
import jsonfile  # noqa: E402
import incident  # noqa: E402


def test_read_object_missing_bad_list_deep_give_empty(tmp_path):
    p = tmp_path / "a.json"
    assert jsonfile.read_object(p) == {}
    p.write_text('{"a": 1}')
    assert jsonfile.read_object(p) == {"a": 1}
    for text in ("[1]", "{nope", "[" * 100000):
        p.write_text(text)
        assert jsonfile.read_object(p) == {}
    assert jsonfile.read_object(str(p)) == {}


def test_read_object_errors_replace(tmp_path):
    p = tmp_path / "a.json"
    p.write_bytes(b'{"a": "\xff"}')
    assert jsonfile.read_object(p, errors="replace") == {"a": "�"}
    assert jsonfile.read_object(p, errors="strict") == {}


def test_write_atomic_creates_parent_and_leaves_no_temp(tmp_path):
    p = tmp_path / "x" / "a.json"
    assert jsonfile.write_atomic(p, '{"a": 1}\n') is None
    assert p.read_text() == '{"a": 1}\n'
    assert [f.name for f in p.parent.iterdir()] == ["a.json"]


def test_write_atomic_bytes_and_mode_0600(tmp_path):
    p = tmp_path / "a.bin"
    jsonfile.write_atomic(p, b"\x00\x01", mode=0o600)
    assert p.read_bytes() == b"\x00\x01"
    assert p.stat().st_mode & 0o777 == 0o600


def test_write_atomic_default_mode_follows_umask(tmp_path):
    old = os.umask(0o022)
    try:
        p = tmp_path / "a.json"
        jsonfile.write_atomic(p, "x")
    finally:
        os.umask(old)
    assert p.stat().st_mode & 0o777 == 0o644


def test_write_atomic_mkdir_false_missing_parent_raises(tmp_path):
    p = tmp_path / "nope" / "a.json"
    with pytest.raises(FileNotFoundError):
        jsonfile.write_atomic(p, "x", mkdir=False)
    assert not p.parent.exists()


def test_write_atomic_failure_removes_temp(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise OSError("no")
    monkeypatch.setattr(jsonfile.os, "replace", boom)
    with pytest.raises(OSError):
        jsonfile.write_atomic(tmp_path / "a.json", "x")
    assert list(tmp_path.iterdir()) == []


def test_write_atomic_fdopen_failure_closes_fd_and_removes_temp(tmp_path, monkeypatch):
    opened = []
    real_open = os.open

    def spy(*a, **k):
        fd = real_open(*a, **k)
        opened.append(fd)
        return fd

    def boom(*a, **k):
        raise OSError("no fdopen")
    monkeypatch.setattr(jsonfile.os, "open", spy)
    monkeypatch.setattr(jsonfile.os, "fdopen", boom)
    with pytest.raises(OSError):
        jsonfile.write_atomic(tmp_path / "a.json", "x")
    monkeypatch.undo()
    assert len(opened) == 1
    with pytest.raises(OSError):
        os.fstat(opened[0])
    assert list(tmp_path.iterdir()) == []


def test_locked_excludes_second_process(tmp_path):
    import queue
    import threading
    p = tmp_path / "x.lock"
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import jsonfile\n"
            "f = open(sys.argv[2], 'a')\n"
            "try:\n"
            "    if sys.platform == 'win32':\n"
            "        import msvcrt; msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)\n"
            "    else:\n"
            "        import fcntl; fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            "    print('free', flush=True)\n"
            "except OSError:\n"
            "    print('held', flush=True)\n"
            "f.close()\n"
            "with jsonfile.locked(sys.argv[2]):\n"
            "    print('acquired', flush=True)\n")
    lines: queue.Queue = queue.Queue()
    child = None
    try:
        with jsonfile.locked(p):
            child = subprocess.Popen([sys.executable, "-c", code, str(SCRIPTS), str(p)],
                                     stdout=subprocess.PIPE, text=True)
            out = child.stdout
            assert out is not None
            threading.Thread(target=lambda: [lines.put(ln.strip()) for ln in out],
                             daemon=True).start()
            assert lines.get(timeout=30) == "held"  # the parent's hold blocks a second process
            with pytest.raises(queue.Empty):
                lines.get(timeout=0.3)  # still waiting while the parent holds the lock
        assert lines.get(timeout=30) == "acquired"
        child.wait(timeout=30)
    finally:
        if child is not None and child.poll() is None:
            child.kill()
            child.wait(timeout=30)


def test_locked_releases_on_exception(tmp_path):
    p = tmp_path / "x.lock"
    with pytest.raises(RuntimeError):
        with jsonfile.locked(p):
            raise RuntimeError("x")
    with jsonfile.locked(p):
        pass


def test_incident_reexports_lock_pair():
    assert incident._lock is jsonfile._lock
    assert incident._unlock is jsonfile._unlock
