"""Runtime bug ty exposed in five tools (#1356): main() called sys.stdout.reconfigure with no check, so it raised AttributeError
when stdout was not a text wrapper, as under contextlib.redirect_stdout(io.StringIO()) in fleet.py and backlog_run.py."""
import contextlib
import importlib
import io
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"


def run_redirected(module, argv):
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    mod = importlib.import_module(module)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = mod.main(argv)
    return code, buf.getvalue()


def test_history_read_survives_a_redirected_stdout(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    code, _ = run_redirected("history", ["read"])
    assert code in (0, None)


def test_feedback_triage_survives_a_redirected_stdout(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    code, out = run_redirected("feedback", ["triage"])
    assert code == 0
    assert "0 " in out


def test_report_list_survives_a_redirected_stdout(tmp_path):
    code, _ = run_redirected("report", ["--list", "--plans", str(tmp_path / "plans"), "--root", str(tmp_path), "--dir", str(tmp_path)])
    assert code == 0


def test_budget_changed_survives_a_redirected_stdout(tmp_path):
    plan = tmp_path / "plan.md"
    plan.write_text("# plan\n", encoding="utf-8")
    code, _ = run_redirected("budget", ["--plan", str(plan), "--dir", str(tmp_path), "--changed"])
    assert code == 0


def test_finish_survives_a_redirected_stdout(tmp_path):
    ledger, log = tmp_path / "progress.md", tmp_path / "incidents.jsonl"
    ledger.write_text("", encoding="utf-8")
    log.write_text("", encoding="utf-8")
    code, out = run_redirected("finish", ["--ledger", str(ledger), "--log", str(log), "--trailer", "bad"])
    assert code == 2
    assert out.startswith("finish:")
