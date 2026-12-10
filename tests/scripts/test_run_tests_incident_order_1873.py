"""#1873: run_tests orders incident closing by the incident log's size at the run's start, not the wall clock."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
RUN_TESTS = SCRIPTS / "run_tests.py"
sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402

FILES = {"tests/test_a.py": [1, 0]}


def entry(epoch, file="tests/test_a.py", line=3, context="test_x: assert 1 == 2"):
    return {"file": file, "line": line, "context": context, "kind": "test-failure", "agent": "run_tests", "task": "T1", "resolution": "open", "epoch": epoch}


def put(p, *entries):
    with open(p, "a", encoding="utf-8") as fh:
        for e in entries:
            fh.write(json.dumps(e) + "\n")


def lines(p):
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]


def test_log_size(tmp_path):
    assert run_tests.log_size(tmp_path / "none.jsonl") == 0
    p = tmp_path / "f"
    p.write_bytes(b"x" * 37)
    assert run_tests.log_size(p) == 37


def test_offset_closes_entry_written_before_start_with_later_epoch(tmp_path):
    now, p = time.time(), tmp_path / "i.jsonl"
    put(p, entry(now + 3600))
    off = run_tests.log_size(p)
    run_tests.resolve_passed(p, "T1", [], FILES, started=now, offset=off)
    got = lines(p)
    assert len(got) == 2 and got[1]["file"] == "tests/test_a.py" and got[1]["line"] == 3
    assert got[1]["resolution"] == "fixed" and got[1]["context"] == "fixed: passed on a later run"


def test_offset_keeps_entry_written_after_start_with_earlier_epoch(tmp_path):
    now, p = time.time(), tmp_path / "i.jsonl"
    p.write_bytes(b"")
    off = run_tests.log_size(p)
    put(p, entry(now - 3600))
    before = p.read_bytes()
    run_tests.resolve_passed(p, "T1", [], FILES, started=now, offset=off)
    assert p.read_bytes() == before


def test_offset_none_keeps_epoch_rule(tmp_path):
    now, p = time.time(), tmp_path / "i.jsonl"
    put(p, entry(now + 3600))
    before = p.read_bytes()
    run_tests.resolve_passed(p, "T1", [], FILES, started=now, offset=None)
    assert p.read_bytes() == before


def test_log_shorter_than_offset_closes_nothing(tmp_path):
    now, p = time.time(), tmp_path / "i.jsonl"
    put(p, entry(now - 3600))
    before = p.read_bytes()
    run_tests.resolve_passed(p, "T1", [], FILES, started=now, offset=run_tests.log_size(p) + 10_000)
    assert p.read_bytes() == before


def test_green_task_stretch_uses_offset(tmp_path):
    now, p = time.time(), tmp_path / "i.jsonl"
    a = entry(now + 3600, "-", 0, "A")
    put(p, a)
    off = run_tests.log_size(p)
    b = entry(now - 3600, "-", 0, "B")
    put(p, b)
    run_tests.resolve_passed(p, "T1", [], {}, green=True, started=now, offset=off)
    got = lines(p)
    assert got[2]["context"] == "fixed: a green T1 run" and got[2]["resolution"] == "fixed"
    assert got[3:] == [b]


def test_cli_green_full_closes_entry_with_future_epoch(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_x():\n    assert 1 == 1\n", encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    p = tmp_path / ".superlite" / "incidents.jsonl"
    put(p, entry(time.time() + 3600, line=2))
    env = {k: v for k, v in os.environ.items() if k not in run_tests.HOST_VARS}
    cp = subprocess.run([sys.executable, str(RUN_TESTS), "--full"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    last = lines(p)[-1]
    assert (last["file"], last["line"], last["context"]) == ("tests/test_a.py", 2, "fixed: the full suite passed")


def test_cli_run_from_subfolder_closes_entry(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_x():\n    assert 1 == 1\n", encoding="utf-8")
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "sub").mkdir()
    p = tmp_path / ".superlite" / "incidents.jsonl"
    put(p, entry(time.time() - 3600, line=2))
    env = {k: v for k, v in os.environ.items() if k not in run_tests.HOST_VARS}
    cp = subprocess.run([sys.executable, str(RUN_TESTS), "--full"], cwd=tmp_path / "sub", env=env, capture_output=True, text=True, timeout=120)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    last = lines(p)[-1]
    assert (last["file"], last["line"], last["context"]) == ("tests/test_a.py", 2, "fixed: the full suite passed")


def test_cli_replaced_log_closes_nothing_in_the_replacement(tmp_path):
    (tmp_path / ".superlite").mkdir()
    p = tmp_path / ".superlite" / "incidents.jsonl"
    put(p, entry(time.time() - 3600, line=2))
    fresh = [entry(time.time(), line=n) for n in (5, 6, 7)]  # the replacement grows past the original size
    body = (
        "import json, os\n"
        "def test_x():\n"
        f"    log = {str(p)!r}\n"
        "    os.replace(log, log + '.archive')\n"
        "    with open(log, 'w', encoding='utf-8') as fh:\n"
        f"        for e in {fresh!r}:\n"
        "            fh.write(json.dumps(e) + '\\n')\n"
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text(body, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in run_tests.HOST_VARS}
    cp = subprocess.run([sys.executable, str(RUN_TESTS), "--full"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    got = lines(p)
    assert got[:3] == fresh and not [e for e in got if e.get("resolution") == "fixed"]  # a green run may append its `verified` line, never a closing
