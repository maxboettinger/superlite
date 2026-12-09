"""run_tests tells a run killed while queued at a build gate from a failed test, and leaves closed queue spans out of --limit (#1372)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
RUN_TESTS = SCRIPTS / "run_tests.py"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _pyrun  # noqa: E402
import run_tests  # noqa: E402
from test_plan_tools import run  # noqa: E402

GATE = "maxapp: waiting for the build gate (cpu; 1 running, 1 waiting)"
SLOT = "maxapp pool: waiting for a build slot (local 2 of 2 in use)"


def project(tmp_path, cmd):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "go", "isolate": False, "test": cmd, "test_file": cmd}), encoding="utf-8")
    return tmp_path


def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def incidents(tmp_path):
    p = tmp_path / ".superlite" / "incidents.jsonl"
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else []


def test_not_started_examples():
    assert run_tests.not_started(f"x\n{GATE}\n") == GATE
    assert run_tests.not_started(f"{SLOT}\nmaxapp pool: running on mini\n") is None
    assert run_tests.not_started("") is None


def test_queue_spans():
    q = run_tests.QueueSpans()
    q.feed(0, "job.sh: waiting for a free job slot\n")
    q.feed(5, "collected 3 items\n")
    assert q.closed() == 5.0
    q = run_tests.QueueSpans()
    q.feed(0, "job.sh: waiting for a free job slot\n")
    assert q.closed() == 0.0
    q = run_tests.QueueSpans()
    q.feed(1, "job.sh: waiting for a ")
    q.feed(2, "free job slot\n")
    q.feed(4, "building\n")
    assert q.closed() == 2.0
    q = run_tests.QueueSpans()
    q.feed(0, f"{GATE}\n")
    q.feed(2, "go\n")
    q.feed(3, f"{SLOT}\n\n")
    q.feed(7, "ok\n")
    assert q.closed() == 6.0


def test_run_tree_extend():
    r = _pyrun.run_tree(["sh", "-c", "sleep 2; echo done"], timeout=1, extend=lambda: 5.0, capture_output=True)
    assert r.returncode == 0
    assert b"done" in r.stdout
    with pytest.raises(subprocess.TimeoutExpired):
        _pyrun.run_tree(["sh", "-c", "sleep 30"], timeout=1, extend=lambda: 0.0, capture_output=True)


def test_limit_kill_while_queued_is_not_started(tmp_path):
    project(tmp_path, f"sh -c 'echo \"{GATE}\" >&2; sleep 30'")
    r = run(RUN_TESTS, "--full", "--limit", "2", cwd=tmp_path)
    assert r.returncode == 2
    s = summary(tmp_path)
    assert s["passed"] == 0 and s["failed"] == 0
    assert GATE in s["not_started"]
    assert s["error"].startswith("not started: queued at the build gate when the wall-clock limit (2 s) stopped the run")
    assert not incidents(tmp_path)
    w = run(RUN_TESTS, "--wait", str(tmp_path / ".superlite" / "test-summary.json"), "--timeout", "5", cwd=tmp_path)
    assert [ln for ln in w.err.splitlines() if ln.strip()][-1].startswith("tests (full): not started")


def test_limit_kill_after_output_stays_failed(tmp_path):
    project(tmp_path, f"sh -c 'echo \"{GATE}\" >&2; echo building >&2; sleep 30'")
    r = run(RUN_TESTS, "--full", "--limit", "2", cwd=tmp_path)
    assert r.returncode == 2
    s = summary(tmp_path)
    assert s["failed"] == 1
    assert s["error"].startswith("wall-clock limit")
    assert incidents(tmp_path)


def test_closed_queue_span_not_counted(tmp_path):
    """Twelve 0.5 s queue spans: the run outlives --limit 5, yet only the second before the first poll and one step count, so up to 3.5 s of start or step delay under load still passes (#1553)."""
    running = "maxapp pool: running on mini"
    step = f'sleep 0.5; printf "%s\\n%s\\n" "{running}" "{SLOT}" >&2'
    project(tmp_path, f"sh -c 'echo \"{SLOT}\" >&2; for i in 1 2 3 4 5 6 7 8 9 10 11 12; do {step}; done; echo \"{running}\" >&2; echo ok'")
    r = run(RUN_TESTS, "--full", "--limit", "5", cwd=tmp_path)
    assert r.returncode == 0, r.both
    s = summary(tmp_path)
    assert s.get("error") is None
    assert s["seconds"] > 5


def test_queue_reader_takes_all_new_bytes(monkeypatch):
    """One extend() call reads every new byte (not the first 64 KiB only), so a span closes when its next line arrives."""
    ticks = iter(range(100, 200))
    monkeypatch.setattr(run_tests.time, "monotonic", lambda: float(next(ticks)))
    seen = []

    def fake_run_tree(cmd, stdout=None, stderr=None, timeout=None, extend=lambda: 0.0, **kw):
        stdout.write((SLOT + "\n" + "a" * 70000 + "\n").encode())
        stdout.flush()
        seen.append(extend())
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(run_tests.pyrun, "run_tree", fake_run_tree)
    run_tests.run_captured(["x"], limit=5)
    assert seen[0] > 0
