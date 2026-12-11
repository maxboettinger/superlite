"""#1581: a seam check blames the task that produces a missing name, honours rulings and resolve records."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import textwrap
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

_spec = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")
pt_review = importlib.util.module_from_spec(_spec)
sys.modules["pt_review"] = pt_review
_spec.loader.exec_module(pt_review)

PLAN = textwrap.dedent("""\
    # trend plan

    ```mermaid
    flowchart LR
    %% taskgraph
    T2 --> T6
    ```

    ### T2 base · Complexity 2
    **Owns:** pkg/base.py
    **Produces:** none

    ### T6 trend view · Complexity 3
    **Owns:** tests/test_trend.py
    **Consumes:** none (T2)

    ### T7 runner trend · Complexity 3
    **Owns:** pkg/runner.py
    **Produces:** pkg.runner.Runner.trend(self, days: int) -> list[float]
""")

TREND_TEST = textwrap.dedent("""\
    from pkg.runner import Runner


    def test_trend():
        assert Runner().trend(3) == [1.0]
""")

PLAIN_TEST = textwrap.dedent("""\
    def test_trend():
        assert 1 == 2
""")

CALL_LINE = 5  # the line of tests/test_trend.py that fails in both tests


@pytest.fixture()
def proj(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    root = tmp_path / "proj"
    (root / "pkg").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / ".superlite").mkdir()
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "pkg" / "base.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "pkg" / "runner.py").write_text("class Runner:\n    pass\n", encoding="utf-8")
    (root / "tests" / "test_trend.py").write_text(TREND_TEST, encoding="utf-8")
    (root / "plan.md").write_text(PLAN, encoding="utf-8")
    ledger(root)
    return root


def ledger(root: Path, *rulings: str) -> None:
    lines = ["- commit T2 abc1234", "- commit T6 abc1235", *(f"- Ruling: {r}" for r in rulings)]
    (root / ".superlite" / "progress.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def contract(root: Path) -> int:
    return pt_review.main(["contract", "--plan", str(root / "plan.md"), "--root", str(root), "--seam", "T2,T6",
                           "--ledger", str(root / ".superlite" / "progress.md"), "--timeout", "60"])


def log_of(root: Path) -> list[dict]:
    p = root / ".superlite" / "incidents.jsonl"
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] if p.is_file() else []


def write_log(root: Path, *entries: dict) -> None:
    (root / ".superlite" / "incidents.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")


def test_part3_blames_the_producing_task(proj: Path, capsys):
    assert contract(proj) == 1
    log = log_of(proj)
    assert len(log) == 1
    e = log[0]
    assert e["context"].startswith("seam T7↔T6:")
    assert e["context"].endswith("missing Runner.trend comes from T7, not committed yet")
    assert e["task"] == "T6"
    assert e["awaits"] == "T7"
    assert isinstance(e["epoch"], float)


def test_part3_without_a_name_keeps_the_pair(proj: Path, capsys):
    (proj / "tests" / "test_trend.py").write_text("\n\n\n" + PLAIN_TEST, encoding="utf-8")
    assert contract(proj) == 1
    log = log_of(proj)
    assert len(log) == 1
    assert log[0]["context"].startswith("seam T2↔T6:")
    assert "awaits" not in log[0]
    assert log[0]["task"] == "T6"


def test_ruling_naming_the_name_logs_nothing(proj: Path, capsys):
    ledger(proj, "T7 adds Runner.trend later by design")
    assert contract(proj) == 0
    out = capsys.readouterr().out
    assert "RULED: seam T2↔T6: 1 mismatch(es) ruled or resolved before" in out
    assert "not logged" in out
    assert log_of(proj) == []


def test_ruling_naming_the_location_logs_nothing(proj: Path, capsys):
    ledger(proj, f"tests/test_trend.py:{CALL_LINE} waits for the runner")
    assert contract(proj) == 0
    assert "RULED:" in capsys.readouterr().out
    assert log_of(proj) == []


def resolve_record(agent: str, context: str, epoch: float) -> dict:
    return {"file": "tests/test_trend.py", "line": CALL_LINE, "context": context, "agent": agent,
            "kind": "exception", "resolution": "fixed", "epoch": epoch}


def test_resolved_record_stays_closed(proj: Path, capsys):
    mtime = (proj / "tests" / "test_trend.py").stat().st_mtime
    write_log(proj, resolve_record("lead", "fixed: T7 lands the method", mtime + 60))
    before = log_of(proj)
    assert contract(proj) == 0
    assert "RULED:" in capsys.readouterr().out
    assert log_of(proj) == before


def test_touched_file_reopens(proj: Path, capsys):
    write_log(proj, resolve_record("lead", "fixed: T7 lands the method", time.time() - 3600))
    assert contract(proj) == 1
    log = log_of(proj)
    assert len(log) == 2
    assert log[-1]["resolution"] == "open"


def test_automatic_close_does_not_keep_closed(proj: Path, capsys):
    mtime = (proj / "tests" / "test_trend.py").stat().st_mtime
    write_log(proj, resolve_record("pt_review", "fixed: T7 committed; seam closed", mtime + 60))
    assert contract(proj) == 1
    log = log_of(proj)
    assert len(log) == 2
    assert log[-1]["resolution"] == "open"


@pytest.mark.parametrize("out,names", [
    ("tests/test_trend.py:3:5: error[unresolved-attribute]: Type `Runner` has no attribute `trend`", ["Runner.trend"]),
    ('tests/test_trend.py:3: error: "Runner" has no attribute "trend"  [attr-defined]', ["Runner.trend"]),
    ('  tests/test_trend.py:3:5 - error: Cannot access attribute "trend" for class "Runner"', ["Runner.trend"]),
    ("E   AttributeError: 'Runner' object has no attribute 'trend'", ["Runner.trend"]),
    ("E   AttributeError: type object 'Runner' has no attribute 'trend'", ["Runner.trend"]),
    ("E   AttributeError: module 'pkg.runner' has no attribute 'trend'", ["pkg.runner.trend"]),
    ("E   ImportError: cannot import name 'trend' from 'pkg.runner' (/x/pkg/runner.py)", ["pkg.runner.trend"]),
    ("E   assert 1 == 2", []),
])
def test_missing_names_formats(out: str, names: list[str]):
    assert pt_review.missing_names(out) == names


def test_producer_of_and_ruling_for(proj: Path):
    plan = pt_review.parse_plan(proj / "plan.md")
    assert pt_review.producer_of(plan, "Runner.trend") == "T7"
    assert pt_review.producer_of(plan, "Other.trend") is None
    assert pt_review.ruling_for("Runner.trend", "T7", ["T7 adds Runner.trend later by design"]) == "T7 adds Runner.trend later by design"
    assert pt_review.ruling_for("trend", "T7", ["`trend` comes with T7"]) == "`trend` comes with T7"
    assert pt_review.ruling_for("trend", "T7", ["trend is fine"]) is None
    assert pt_review.ruling_for("Runner.trend", "T7", ["XRunner.trends are fine"]) is None


def test_stays_resolved_needs_a_newer_human_record(proj: Path):
    mtime = os.stat(proj / "tests" / "test_trend.py").st_mtime
    rec = resolve_record("lead", "fixed: done", mtime + 1)
    assert pt_review.stays_resolved(proj, [rec], "tests/test_trend.py", CALL_LINE) == rec
    assert pt_review.stays_resolved(proj, [rec], "tests/test_trend.py", CALL_LINE + 1) is None
    assert pt_review.stays_resolved(proj, [{**rec, "epoch": mtime - 1}], "tests/test_trend.py", CALL_LINE) is None
    assert pt_review.stays_resolved(proj, [{**rec, "agent": "run_tests"}], "tests/test_trend.py", CALL_LINE) is None
