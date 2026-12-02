"""`status.backlog_line` and the backlog-mode overview (#1367)."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
import backlog_state  # noqa: E402
import status  # noqa: E402

PLAN = """# Plan

**Goal:** g

### T1 one
**Owns:** src/a.py, tests/test_a.py
**Tests:** fast
"""


def make(tmp_path, batches=("running",), raw=None):
    sd = tmp_path / "p" / ".superlite"
    sd.mkdir(parents=True)
    data = {"repo": "o/r", "batches": [{"id": f"B{i}", "state": s} for i, s in enumerate(batches, 1)]}
    (sd / "backlog.json").write_text(raw if raw is not None else json.dumps(data), encoding="utf-8")
    (sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {"W1": {"state": "busy", "role": "lead"}}}), encoding="utf-8")
    return sd


def starting(lines, prefix):
    return [x for x in lines if x.startswith(prefix)]


def test_backlog_main_has_backlog_line_not_plan_lines(tmp_path):
    lines = status.overview(make(tmp_path), None)
    for prefix in ("plan: none found", "budget:", "after a crash:"):
        assert not starting(lines, prefix)
    assert len(starting(lines, "backlog: 1 batches, 1 running")) == 1


def test_without_backlog_keeps_plan_none_line(tmp_path):
    sd = make(tmp_path)
    (sd / "backlog.json").unlink()
    lines = status.overview(sd, None)
    assert "plan: none found (pass --plan <plan.md>)" in lines
    assert starting(lines, "budget:") and starting(lines, "after a crash:") and not starting(lines, "backlog:")


def test_plan_and_backlog_keep_plan_lines(tmp_path):
    sd = make(tmp_path)
    plan = sd.parent / "plan.md"
    plan.write_text(PLAN, encoding="utf-8")
    lines = status.overview(sd, plan)
    assert f"plan: {plan}: 1 tasks" in lines
    assert starting(lines, "budget:") and not starting(lines, "backlog:")


def test_backlog_line_text(tmp_path):
    sd = make(tmp_path, ("running", "shipped"))
    assert status.backlog_line(sd) == (
        f"backlog: 2 batches, 1 running, 1 shipped, ship not approved; next: sl backlog status --plan {sd}")


def test_backlog_line_unreadable(tmp_path):
    assert status.backlog_line(make(tmp_path, raw="{")) == "backlog: unreadable (JSONDecodeError)"


def test_backlog_line_system_exit_and_odd_shape(tmp_path, monkeypatch):
    sd = make(tmp_path, raw='{"batches": [{}]}')
    assert status.backlog_line(sd) == "backlog: unreadable (KeyError)"

    def stop(p):
        raise SystemExit(2)

    monkeypatch.setattr(backlog_state, "load", stop)
    assert status.backlog_line(sd) == "backlog: unreadable (SystemExit)"
