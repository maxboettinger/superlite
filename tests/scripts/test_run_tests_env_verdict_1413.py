"""#1413: an --env full run is no suite verdict: mode env, no unit stamp, no test-summary-full.json, a result-line clause."""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from test_run_tests_unit_stamp import make_repo, rt, unit_line  # noqa: F401

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402

NOTE = "run_tests: --env K: not the suite verdict (no unit stamp, no test-summary-full.json) (#1413)"


def summary(proj, name="test-summary.json"):
    return json.loads((proj / ".superlite" / name).read_text(encoding="utf-8"))


def test_env_keys_names_the_callers_keys():
    assert run_tests.env_keys(argparse.Namespace(env=["A=1", "B=2", "A=3"], record=False)) == ["A", "B"]
    assert run_tests.env_keys(argparse.Namespace(env=["SNAPSHOT_TESTING_RECORD=all"], record=True)) == []
    assert run_tests.env_keys(argparse.Namespace(env=[], record=False)) == []
    assert run_tests.ENV_MODE == "env"


def test_summary_line_env_clause():
    assert run_tests.summary_line({"mode": "env", "env": ["SUPERLITE_REAL"], "passed": 5, "failed": 0, "skipped": 297}) == \
        "tests (env): 5 passed, 0 failed, 297 skipped; --env SUPERLITE_REAL: not the suite verdict"
    assert run_tests.summary_line({"mode": "full", "passed": 5, "failed": 0, "skipped": 12}) == "tests (full): 5 passed, 0 failed, 12 skipped"
    assert run_tests.summary_line({"mode": "fast", "env": ["K"], "passed": 1, "failed": 0}) == "tests (fast): 1 passed, 0 failed"
    two = run_tests.summary_line({"mode": "env", "env": ["A", "B"], "passed": 1, "failed": 0})
    assert two.endswith("; --env A, B: not the suite verdict")
    both = run_tests.summary_line({"mode": "env", "env": ["A"], "passed": 0, "failed": 1, "error": "boom"})
    assert both.index("not the suite verdict") < both.index("; error: boom")


def test_full_run_with_env_writes_mode_env_and_no_full_copy(tmp_path):
    _, proj = make_repo(tmp_path)
    cp = rt(proj, "--full", "--env", "K=1")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    data = summary(proj)
    assert data["mode"] == "env" and data["env"] == ["K"]
    assert not (proj / ".superlite" / "test-summary-full.json").exists()
    ledger = next(p for p in (proj / ".superlite").glob("progress.md"))
    assert any(ln.startswith("- tests env passed=1") for ln in ledger.read_text(encoding="utf-8").splitlines())
    assert NOTE in cp.stderr


def test_full_run_with_env_takes_no_unit_stamp(tmp_path):
    _, proj = make_repo(tmp_path)
    cp = rt(proj, "--full", "--env", "K=1")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "unit layer stamped" not in cp.stderr
    assert unit_line(proj).startswith("unit stale")
    assert rt(proj, "--full").returncode == 0
    assert unit_line(proj).startswith("unit green")


def test_config_env_full_run_still_counts(tmp_path):
    _, proj = make_repo(tmp_path)
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(
        {"language": "python", "test": f"{sys.executable} -m pytest tests -q -p no:cacheprovider", "env": {"CFG": "x"}}), encoding="utf-8")
    cp = rt(proj, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    data = summary(proj)
    assert data["mode"] == "full" and "env" not in data
    assert (proj / ".superlite" / "test-summary-full.json").exists()


def test_background_env_full_run_pointer_and_wait_line(tmp_path):
    _, proj = make_repo(tmp_path)
    cp = rt(proj, "--full", "--background", "--env", "K=1")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    path = re.search(r"^summary: (.+)$", cp.stdout, re.M).group(1).strip()
    ptr = json.loads(run_tests.pointer_path(proj / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))
    assert ptr["mode"] == "env"
    w = rt(proj, "--wait", path)
    assert w.returncode == 0, w.stdout + w.stderr
    last = [ln for ln in (w.stdout + w.stderr).splitlines() if ln.startswith("tests")][-1]
    assert last.endswith("; --env K: not the suite verdict")


def open_failure(proj):
    entry = {"file": "tests/x.py", "line": 1, "context": "boom", "kind": "test-failure", "resolution": "open",
             "agent": "run_tests", "epoch": 1.0}
    (proj / ".superlite" / "incidents.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")


def entries(proj):
    p = proj / ".superlite" / "incidents.jsonl"
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]


def test_green_env_full_run_closes_no_failure(tmp_path):
    _, proj = make_repo(tmp_path)
    open_failure(proj)
    assert rt(proj, "--full", "--env", "K=1").returncode == 0
    assert not any(e.get("context") == "fixed: the full suite passed" for e in entries(proj))
    assert rt(proj, "--full").returncode == 0
    assert any(e.get("context") == "fixed: the full suite passed" for e in entries(proj))


def test_base_skips_picks_the_env_run():
    runs = [{"mode": "full", "id": "B"}, {"mode": "env", "id": "A"}, {"mode": "env", "id": "E", "error": "x"}]
    assert run_tests.full_for_base(runs, True)["id"] == "A"
    assert run_tests.full_for_base(runs, False)["id"] == "B"
    assert run_tests.full_for_base([{"mode": "env"}], False) is None


def test_background_env_run_keeps_the_full_prediction(tmp_path):
    _, proj = make_repo(tmp_path)
    cp = rt(proj, "--full", "--background", "--env", "K=1")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    path = re.search(r"^summary: (.+)$", cp.stdout, re.M).group(1).strip()
    meta = json.loads(Path(path).with_suffix(".meta").read_text(encoding="utf-8"))
    assert rt(proj, "--wait", path).returncode == 0
    assert meta["mode"] == "full"  # predicted_length knows full and fast only


@pytest.mark.skipif(os.name == "nt", reason="kills the run with a POSIX shell")
def test_dead_background_env_run_is_no_full_summary(tmp_path):
    _, proj = make_repo(tmp_path)
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps(
        {"language": "shell", "test": "kill -9 $PPID", "lock": False}), encoding="utf-8")
    cp = rt(proj, "--full", "--background", "--env", "K=1")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    path = re.search(r"^summary: (.+)$", cp.stdout, re.M).group(1).strip()
    w = rt(proj, "--wait", path)
    assert "ended without a summary" in w.stderr, w.stdout + w.stderr
    for data in (json.loads(Path(path).read_text(encoding="utf-8")), summary(proj)):
        assert data["mode"] == "env" and data["env"] == ["K"]
