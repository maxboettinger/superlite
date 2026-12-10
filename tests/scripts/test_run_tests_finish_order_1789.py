"""#1789: run_tests writes the ledger line and incidents before the summary a --wait returns on."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"
sys.path.insert(0, str(SCRIPTS))

import run_tests as rt  # noqa: E402


def ns(tmp_path):
    return argparse.Namespace(summary=str(tmp_path / "s.json"), ledger=str(tmp_path / "progress.md"), log=str(tmp_path / "inc.jsonl"),
                              task=None, run_id=None, publish=None, started=None)


def read(p):
    p = Path(p)
    return p.read_text(encoding="utf-8") if p.exists() else ""


def watch(monkeypatch, a, needles):
    seen = []
    orig = rt.write_summary

    def wrapper(*args, **kw):
        seen.append({n: n in read(f) for n, f in needles(a)})
        return orig(*args, **kw)

    monkeypatch.setattr(rt, "write_summary", wrapper)
    return seen


def test_finish_run_writes_ledger_and_incidents_before_summary(tmp_path, monkeypatch):
    a = ns(tmp_path)
    seen = watch(monkeypatch, a, lambda a: [("- tests fast", a.ledger), ("boom", a.log)])
    counts = {"passed": 1, "failed": 1, "skipped": 0, "skipped_tests": []}
    assert rt.finish_run(a, "fast", counts, [("tests/test_a.py", 3, "boom")], {"tests/test_a.py": [1, 1]}, 1.0, 1) == 1
    assert seen and seen[0] == {"- tests fast": True, "boom": True}


def test_finish_remote_writes_ledger_before_summary(tmp_path, monkeypatch):
    a = ns(tmp_path)
    seen = watch(monkeypatch, a, lambda a: [("- tests remote passed=", a.ledger)])
    monkeypatch.setattr(rt, "REMOTE_RUN", {"scope": "remote", "command": "x"})
    counts = {"passed": 1, "failed": 0, "skipped": 0, "skipped_tests": []}
    assert rt.finish_remote(a, counts, [], 1.0, 0) == 0
    assert seen[0] == {"- tests remote passed=": True}


def test_record_run_writes_ledger_before_summary(tmp_path, monkeypatch):
    a = ns(tmp_path)
    seen = watch(monkeypatch, a, lambda a: [("- tests external passed=2", a.ledger)])
    assert rt.main(["--record", "--passed", "2", "--command", "x", "--summary", a.summary, "--ledger", a.ledger, "--log", a.log]) == 0
    assert seen[0] == {"- tests external passed=2": True}


def _stop_project(tmp_path, monkeypatch, test_cmd):
    import json
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(test_cmd), encoding="utf-8")
    (tmp_path / "test_empty.py").write_text("def helper():\n    pass\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(tmp_path / ".superlite"))
    a = ns(tmp_path)
    return a, ["--summary", a.summary, "--ledger", a.ledger, "--log", a.log]


def test_pytest_exit_5_stop_logs_incident_before_summary(tmp_path, monkeypatch):
    a, paths = _stop_project(tmp_path, monkeypatch, {"language": "python", "test": "pytest -q"})
    seen = watch(monkeypatch, a, lambda a: [("no-result", a.log)])
    assert rt.main(["--fast", "test_empty.py", *paths]) == 1
    assert seen and all(s == {"no-result": True} for s in seen)


def test_limit_kill_stop_logs_incident_before_summary(tmp_path, monkeypatch):
    a, paths = _stop_project(tmp_path, monkeypatch, {"language": "python", "test": "sleep 5"})
    seen = watch(monkeypatch, a, lambda a: [("no-result", a.log)])
    assert rt.main(["--full", "--limit", "1", *paths]) == 2
    assert seen and all(s == {"no-result": True} for s in seen)
