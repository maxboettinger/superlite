"""#1817: pt_review's producer server start waits on the monotonic clock and names why it did not start."""
from __future__ import annotations

import importlib.util
import inspect
import itertools
import sys
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent.parent / "skills" / "subagent-driven-development" / "scripts" / "pt_review.py"
_spec = importlib.util.spec_from_file_location("pt_review_1817", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")
pt_review = importlib.util.module_from_spec(_spec)
sys.modules["pt_review_1817"] = pt_review
_spec.loader.exec_module(pt_review)

SERVER = '''from http.server import BaseHTTPRequestHandler, HTTPServer


def make(port=0):
    return HTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
'''

HUNG = '''import time


def make(port=0):
    time.sleep(30)
'''


def start(root: Path, source: str, **kw):
    (root / "srv1817.py").write_text(source, encoding="utf-8")
    return pt_review.ServerHandle(root, "srv1817.make", None, **kw)


def test_wall_clock_step_does_not_end_the_wait(tmp_path, monkeypatch):
    real, calls = pt_review.time.time, itertools.count(1)
    monkeypatch.setattr(pt_review.time, "time", lambda: real() + 100 * next(calls))
    handle = start(tmp_path, SERVER, timeout=20)
    try:
        assert handle.error is None and handle.info, handle.error
    finally:
        handle.close()


def test_exited_child_names_its_exit_code(tmp_path):
    began = time.monotonic()
    handle = start(tmp_path, "import os\nos._exit(3)\n")
    waited = time.monotonic() - began
    try:
        assert handle.error == "server did not start: exited 3"
        assert waited < 30, f"waited {waited:.0f} s of the 60 s default on an exited child"
    finally:
        handle.close()


def test_exited_child_appends_the_last_200_stderr_characters(tmp_path):
    line = "".join(chr(97 + i % 26) for i in range(300))
    handle = start(tmp_path, f"import os, sys\nsys.stderr.write({line!r})\nsys.stderr.flush()\nos._exit(3)\n")
    try:
        assert handle.error == f"server did not start: exited 3: {line[-200:]}"
    finally:
        handle.close()


def test_hung_child_names_the_wait(tmp_path):
    handle = start(tmp_path, HUNG, timeout=0.5)
    try:
        assert handle.error == "server did not start in 0.5 s"
    finally:
        handle.close()
    assert handle.proc.poll() is not None


def test_default_wait_is_60_s():
    assert inspect.signature(pt_review.ServerHandle).parameters["timeout"].default == 60.0


def write_during_the_last_sleep(tmp_path, monkeypatch, written: str) -> None:
    """Fake clock: `written` lands in the child's stdout file and the deadline passes during the same sleep."""
    out = tmp_path / "wait"
    out.mkdir()
    now = [0.0]

    def sleep(_seconds):
        (out / "out.txt").write_text(written, encoding="utf-8")
        now[0] = 100.0

    monkeypatch.setattr(pt_review.tempfile, "mkdtemp", lambda **kw: str(out))
    monkeypatch.setattr(pt_review, "time", types.SimpleNamespace(
        time=lambda: now[0], monotonic=lambda: now[0], sleep=sleep))


def test_partial_ready_line_at_the_deadline_names_the_wait(tmp_path, monkeypatch):
    write_during_the_last_sleep(tmp_path, monkeypatch, '@@READY@@{"port"')
    handle = start(tmp_path, HUNG, timeout=0.3)
    try:
        assert handle.info is None and handle.error == "server did not start in 0.3 s"
    finally:
        handle.close()
    assert handle.proc.poll() is not None


def test_ready_after_the_last_poll_counts(tmp_path, monkeypatch):
    write_during_the_last_sleep(tmp_path, monkeypatch, '@@READY@@{"port": 1}\n')
    handle = start(tmp_path, HUNG, timeout=0.3)
    try:
        assert handle.error is None and handle.info == {"port": 1}, handle.error
    finally:
        handle.close()
