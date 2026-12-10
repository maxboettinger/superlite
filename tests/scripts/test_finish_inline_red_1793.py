"""#1793: finish lists the red runs an inline run cannot show."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from test_plan_tools import SCRIPTS
from test_finish_plan_folder_668 import commit, git, repo, run_finish, quiet  # noqa: F401  (quiet is an autouse fixture)

sys.path.insert(0, str(SCRIPTS))
import finish  # noqa: E402


def inline(tmp_path):
    top, sd = repo(tmp_path, "feat")
    commit(top, "b.txt", "fix a")
    (top / "tests").mkdir()
    commit(top, "tests/test_a.py", "add test")
    (sd / "incidents.jsonl").write_text("", encoding="utf-8")
    return top, sd


def test_inline_run_lists_missing_red(tmp_path, monkeypatch, capsys):
    top, sd = inline(tmp_path)
    lines = run_finish(capsys, monkeypatch, top, "--plan", str(sd)).splitlines()
    i = lines.index("red runs: 1 missing")
    assert lines[i + 1].startswith("- no failing run_tests run logged since ") and "for tests/test_a.py:" in lines[i + 1]
    assert lines[i - 1].endswith("add test")


def test_incident_clears_the_line(tmp_path, monkeypatch, capsys):
    top, sd = inline(tmp_path)
    e = {"file": "tests/test_a.py", "kind": "test-failure", "resolution": "open", "agent": "run_tests", "epoch": time.time() + 5}
    (sd / "incidents.jsonl").write_text(json.dumps(e) + "\n", encoding="utf-8")
    assert "red runs:" not in run_finish(capsys, monkeypatch, top, "--plan", str(sd))


def test_uncommitted_and_untracked_tests_count(tmp_path, monkeypatch, capsys):
    top, sd = inline(tmp_path)
    (top / "tests" / "test_a.py").write_text("changed\n", encoding="utf-8")
    (top / "tests" / "test_new.py").write_text("new\n", encoding="utf-8")
    out = run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    assert "tests/test_a.py" in out and "tests/test_new.py" in out


def test_fixer_gap_reaches_summary(tmp_path, monkeypatch, capsys):
    top, sd = repo(tmp_path, "feat")
    commit(top, "b.txt", "fix a")
    d = sd / "fleet" / "reports"; d.mkdir(parents=True)
    (d / "F1.md").write_text("FIXED - x off by one\n", encoding="utf-8")
    (d / "F1.json").write_text(json.dumps({"label": "F1", "role": "fixer", "report": str(d / "F1.md")}), encoding="utf-8")
    out = run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    assert "red runs: 1 missing" in out and "- fixer F1: `FIXED - x off by one` has no `- red:` line" in out


def test_error_prints_nothing(tmp_path, monkeypatch, capsys):
    top, sd = inline(tmp_path)
    assert finish.inline_red(sd, "nothere", sd / "incidents.jsonl") == []


def test_plan_run_unchanged(tmp_path, monkeypatch, capsys):
    top, sd = inline(tmp_path)
    (sd / "progress.md").write_text("- commit T1 abcdef1234 x\n", encoding="utf-8")
    assert "red runs:" not in run_finish(capsys, monkeypatch, top, "--plan", str(sd))


def test_uncommitted_inline_run_lists_missing_red(tmp_path, monkeypatch, capsys):
    top, sd = repo(tmp_path)
    (top / "tests").mkdir()
    commit(top, "tests/test_a.py", "add test")
    (top / "tests" / "test_a.py").write_text("changed\n", encoding="utf-8")
    (top / "tests" / "test_new.py").write_text("new\n", encoding="utf-8")
    (sd / "incidents.jsonl").write_text("", encoding="utf-8")
    lines = run_finish(capsys, monkeypatch, top, "--plan", str(sd)).splitlines()
    i = lines.index("red runs: 1 missing")
    assert "tests/test_a.py" in lines[i + 1] and "tests/test_new.py" in lines[i + 1]
    assert lines[i - 1] == "commits: 0"


def test_non_ascii_test_name_is_matched(tmp_path, monkeypatch, capsys):
    top, sd = inline(tmp_path)
    (top / "tests" / "test_ä.py").write_text("new\n", encoding="utf-8")
    (top / "tests" / "test_a.py").write_text("x\n", encoding="utf-8")
    e = {"file": "tests/test_a.py", "kind": "test-failure", "resolution": "open", "agent": "run_tests", "epoch": time.time() + 5}
    (sd / "incidents.jsonl").write_text(json.dumps(e) + "\n", encoding="utf-8")
    assert "tests/test_ä.py" in run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    e["file"] = "tests/test_ä.py"
    e2 = dict(e, file="tests/test_a.py")
    (sd / "incidents.jsonl").write_text(json.dumps(e) + "\n" + json.dumps(e2) + "\n", encoding="utf-8")
    assert "red runs:" not in run_finish(capsys, monkeypatch, top, "--plan", str(sd))


def test_plan_run_before_first_ledger_commit_prints_no_red_gaps(tmp_path, monkeypatch, capsys):
    top, sd = inline(tmp_path)
    (sd / "plan.md").write_text("# Plan\n\n### Task 1: x\n", encoding="utf-8")
    assert (sd / "progress.md").read_text(encoding="utf-8") == ""
    out = run_finish(capsys, monkeypatch, top, "--plan", str(sd))
    assert "red runs:" not in out and "no failing run_tests run" not in out
