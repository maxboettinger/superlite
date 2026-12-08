"""#1509: suite_time keeps green full-run times per commit and compares a run with its base run."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import suite_time  # noqa: E402

BASE = {"commit": "5974dc7a1234", "seconds": 700.0}


def row(commit, seconds, repo="r", command="c", host="h"):
    return {"repo": repo, "command": command, "host": host, "commit": commit, "seconds": seconds}


def test_compare_warns_above_limit():
    assert suite_time.compare(812.0, BASE) == (
        "run_tests: suite time 812.0 s vs base 700.0 s at 5974dc7 (+16%)",
        "suite time 812.0 s is 16% above the base run's 700.0 s at 5974dc7 (limit 10%); "
        "look for a test that rebuilds an expensive object per test (#1509)",
        {"seconds": 812.0, "base_seconds": 700.0, "base_commit": "5974dc7a1234", "percent": 16},
    )


def test_compare_small_growth():
    assert suite_time.compare(720.0, BASE) == (
        "run_tests: suite time 720.0 s vs base 700.0 s at 5974dc7 (+3%)", "",
        {"seconds": 720.0, "base_seconds": 700.0, "base_commit": "5974dc7a1234", "percent": 3},
    )


def test_compare_at_limit_does_not_warn():
    line, warning, data = suite_time.compare(770.0, BASE)
    assert line.endswith("(+10%)")
    assert warning == ""
    assert data["percent"] == 10


def test_compare_faster_run():
    line, warning, data = suite_time.compare(650.0, BASE)
    assert line.endswith("(-7%)")
    assert warning == ""
    assert data["percent"] == -7


def test_compare_same_time_signed_zero():
    assert suite_time.compare(700.0, BASE)[0].endswith("(+0%)")


def test_compare_no_base():
    assert suite_time.compare(812.0, None) == (
        "run_tests: suite time 812.0 s, no base run recorded at or before the base commit", "",
        {"seconds": 812.0, "base_seconds": None, "base_commit": None, "percent": None},
    )


def test_compare_zero_base_seconds():
    assert suite_time.compare(812.0, {"commit": "abc", "seconds": 0.0}) == suite_time.compare(812.0, None)


@pytest.mark.parametrize("bad", ["fast", [700.0], {"s": 1}, float("nan"), float("inf"), 10**400])
def test_compare_unusable_base_seconds(bad):
    # a hand-edited or foreign row in the machine-wide file must not fail the run
    assert suite_time.compare(812.0, {"commit": "abc", "seconds": bad}) == suite_time.compare(812.0, None)


def test_compare_tiny_base_seconds_overflow():
    # a positive baseline so small that the percentage overflows to infinity is no base
    assert suite_time.compare(812.0, {"commit": "abc", "seconds": 1e-320}) == suite_time.compare(812.0, None)


def test_load_skips_bad_lines(tmp_path):
    p = tmp_path / "t.jsonl"
    p.write_text('{"a": 1}\nnot json\n[1, 2]\n\n{"b": 2}\n', encoding="utf-8")
    assert suite_time.load(p) == [{"a": 1}, {"b": 2}]


def test_load_missing_file_empty(tmp_path):
    assert suite_time.load(tmp_path / "none.jsonl") == []


def test_record_appends_and_keeps_newest(tmp_path, monkeypatch):
    monkeypatch.setattr(suite_time, "KEEP", 3)
    monkeypatch.setattr(suite_time, "SLACK", 0, raising=False)
    p = tmp_path / "sub" / "t.jsonl"
    for i in range(5):
        suite_time.record(p, {"n": i})
    assert [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] == [{"n": 2}, {"n": 3}, {"n": 4}]


def test_record_below_slack_keeps_all(tmp_path, monkeypatch):
    monkeypatch.setattr(suite_time, "KEEP", 3)
    p = tmp_path / "t.jsonl"
    for i in range(5):
        suite_time.record(p, {"n": i})
    assert len(p.read_text(encoding="utf-8").splitlines()) == 5


def test_record_never_raises(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    suite_time.record(blocker / "sub" / "t.jsonl", {"n": 1})


def test_base_row_nearest_ancestor_newest_row():
    rows = [row("aaa", 1.0), row("bbb", 2.0), row("aaa", 3.0)]
    assert suite_time.base_row(rows, ["ccc", "aaa", "bbb"], "r", "c", "h") is rows[2]


def test_base_row_filters_repo_command_host():
    rows = [row("aaa", 1.0), row("aaa", 2.0, repo="x"), row("aaa", 3.0, command="x"), row("aaa", 4.0, host="x")]
    assert suite_time.base_row(rows, ["aaa"], "r", "c", "h") is rows[0]


def test_base_row_none():
    assert suite_time.base_row([row("aaa", 1.0)], ["bbb"], "r", "c", "h") is None
    assert suite_time.base_row([], ["aaa"], "r", "c", "h") is None


def test_default_path_uses_superlite_home(monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", "/h")
    assert suite_time.default_path() == Path("/h/suite-times.jsonl")
