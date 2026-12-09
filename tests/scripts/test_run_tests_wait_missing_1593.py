"""#1593: `run_tests --wait PATH` ends at once when PATH is a summary no run writes."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_tests as rt  # noqa: E402


def run(*args, cwd=None, timeout=120):
    env = {k: v for k, v in os.environ.items() if k != "SUPERLITE_SL"}
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), *map(str, args)],
                          capture_output=True, text=True, cwd=cwd, env=env, encoding="utf-8", timeout=timeout)


def test_missing_path_fails_fast(tmp_path):
    p = tmp_path / "nope.json"
    t0 = time.monotonic()
    r = run("--wait", p, "--timeout", "30", cwd=tmp_path)
    assert r.returncode == 2
    assert time.monotonic() - t0 < 5
    assert "run_tests: no such summary: " in r.stderr and str(p) in r.stderr and "(no run writes it)" in r.stderr


def test_missing_folder_fails_fast(tmp_path):
    p = tmp_path / "gone" / "s.json"
    r = run("--wait", p, "--timeout", "30", cwd=tmp_path)
    assert r.returncode == 2
    assert "run_tests: no such summary: " in r.stderr and str(p) in r.stderr and "(no run writes it)" in r.stderr


def test_meta_beside_keeps_waiting(tmp_path):
    (tmp_path / "s.meta").write_text("{}\n", encoding="utf-8")
    r = run("--wait", tmp_path / "s.json", "--timeout", "1", cwd=tmp_path)
    assert "no such summary" not in r.stderr
    assert "no result yet" in r.stderr + r.stdout


def test_pid_beside_keeps_waiting(tmp_path):
    sleeper = subprocess.Popen(["sleep", "30"])
    try:
        (tmp_path / "s.pid").write_text(f"{sleeper.pid}\n", encoding="utf-8")
        r = run("--wait", tmp_path / "s.json", "--timeout", "1", cwd=tmp_path)
        assert "no such summary" not in r.stderr
        assert "no result yet" in r.stderr + r.stdout
    finally:
        sleeper.kill()
        sleeper.wait()


def test_pointer_names_path_keeps_waiting(tmp_path):
    proj = tmp_path / "proj"
    sd = proj / ".superlite"
    sd.mkdir(parents=True)
    target = tmp_path / "elsewhere" / "run.json"
    rt.pointer_path(sd / "test-summary.json").write_text(
        json.dumps({"id": "x", "summary": str(target)}), encoding="utf-8")
    r = run("--wait", target, "--timeout", "1", cwd=proj)
    assert "no such summary" not in r.stderr
    assert "no result yet" in r.stderr + r.stdout


def test_existing_summary_unchanged(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"passed": 3, "failed": 0, "skipped": 0, "task": "T1", "mode": "fast"}), encoding="utf-8")
    r = run("--wait", p, "--timeout", "5", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert "tests (" in r.stdout + r.stderr


def test_atomic_write_uses_jsonfile(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(rt.jsonfile, "write_atomic", lambda *a, **k: calls.append((a, k)))
    p = tmp_path / "a.txt"
    rt.atomic_write(p, "x")
    assert calls == [((p, "x"), {})]
