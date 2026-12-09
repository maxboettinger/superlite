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


def test_locked_excludes_second_process(tmp_path):
    p = tmp_path / "x.lock"
    code = ("import sys, time; sys.path.insert(0, sys.argv[1]); import jsonfile\n"
            "print('ready', flush=True)\n"
            "t = time.monotonic()\n"
            "with jsonfile.locked(sys.argv[2]):\n"
            "    print(time.monotonic() - t)\n")
    with jsonfile.locked(p):
        child = subprocess.Popen([sys.executable, "-c", code, str(SCRIPTS), str(p)],
                                 stdout=subprocess.PIPE, text=True)
        assert child.stdout.readline().strip() == "ready"  # imports done: the hold starts now
        time.sleep(0.3)
    out, _ = child.communicate(timeout=30)
    assert float(out) >= 0.25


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
