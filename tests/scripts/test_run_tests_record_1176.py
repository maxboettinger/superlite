"""run_tests --task Tn --record re-records snapshot references in the task's tree and brings them back (GitHub #1176)."""
from __future__ import annotations

import json
import re
import subprocess
import sys

from test_plan_tools import ROOT, SCRIPTS, make_plan, run
from test_run_tests_plan_fallback import OUT

RUN_TESTS = SCRIPTS / "run_tests.py"
SNAP = "Tests/AppTests/__Snapshots__/CardTests"
FAST = "Tests/AppTests/CardTests.swift"
SCRIPT = f'''
import os, pathlib, sys
here = pathlib.Path(__file__).parent
mode = (here / "mode").read_text() if (here / "mode").exists() else "write"
(here / "env.txt").write_text(os.environ.get("SNAPSHOT_TESTING_RECORD", "") + "," + os.environ.get("TEST_RUNNER_SNAPSHOT_TESTING_RECORD", ""))
if mode == "crash":
    sys.exit(2)
if mode == "none":
    sys.exit(0)
if mode == "write" and os.environ.get("SNAPSHOT_TESTING_RECORD") == "all":
    d = pathlib.Path("{SNAP}")
    d.mkdir(parents=True, exist_ok=True)
    (d / "testCard.1.png").write_text("v2")
    (d / "testNew.1.png").write_text("new")
print({OUT!r})
'''


def git(tmp_path, *args):
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                   check=True, capture_output=True)


def setup(tmp_path, isolate=True):
    snaps = tmp_path / SNAP
    snaps.mkdir(parents=True)
    (tmp_path / FAST).write_text("// test", encoding="utf-8")
    (snaps / "testCard.1.png").write_text("v1", encoding="utf-8")
    (snaps / "testOld.1.png").write_text("old", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".superlite/\n", encoding="utf-8")
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = make_plan(tmp_path / "docs" / "plans", [{"id": "T1", "owns": "Tests/AppTests/"}], name="p.md")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "rec.py").write_text(SCRIPT, encoding="utf-8")
    cmd = f"{sys.executable} {sl / 'rec.py'}"
    cfg = {"language": "swift", "test": cmd, "test_file": cmd}
    cfg["isolate"] = isolate
    (sl / "test-cmd.json").write_text(json.dumps(cfg), encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "init")
    return plan


def mode(tmp_path, text):
    (tmp_path / ".superlite" / "mode").write_text(text, encoding="utf-8")


def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def rec(tmp_path, plan, *args):
    return run(RUN_TESTS, *args, "--task", "T1", "--plan", plan, "--record", cwd=tmp_path)


def ref(tmp_path, name):
    return tmp_path / SNAP / name


def test_record_copies_new_and_changed_references(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan, "--fast", FAST)
    assert cp.returncode == 0, cp.both
    assert ref(tmp_path, "testCard.1.png").read_text() == "v2"
    assert ref(tmp_path, "testNew.1.png").read_text() == "new"
    assert not ref(tmp_path, "testOld.1.png").exists()
    data = summary(tmp_path)
    assert data["mode"] == "record"
    assert data["references"] == {"copied": [f"{SNAP}/testCard.1.png", f"{SNAP}/testNew.1.png"],
                                  "removed": [f"{SNAP}/testOld.1.png"], "not_copied": []}
    assert "run_tests: record: copied 2, removed 1, not copied 0" in cp.err


def test_record_without_fast_drops_nothing(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan)
    assert cp.returncode == 0, cp.both
    assert ref(tmp_path, "testOld.1.png").read_text() == "old"


def test_record_run_counting_no_test_keeps_old_references(tmp_path):
    plan = setup(tmp_path)
    mode(tmp_path, "crash")
    cp = rec(tmp_path, plan, "--fast", FAST)
    assert cp.returncode == 1, cp.both
    assert ref(tmp_path, "testOld.1.png").read_text() == "old"


def test_record_recorded_nothing_exits_1(tmp_path):
    plan = setup(tmp_path)
    mode(tmp_path, "none")
    cp = rec(tmp_path, plan, "--fast", FAST)
    assert cp.returncode == 1, cp.both
    assert summary(tmp_path)["error"] == "record run recorded nothing under T1's Owns"


def test_record_writes_no_incident(tmp_path):
    plan = setup(tmp_path)
    mode(tmp_path, "crash")
    rec(tmp_path, plan, "--fast", FAST)
    mode(tmp_path, "none")
    rec(tmp_path, plan, "--fast", FAST)
    log = tmp_path / ".superlite" / "incidents.jsonl"
    assert not log.exists() or log.read_text(encoding="utf-8").strip() == ""


def test_record_with_passed_and_task_is_usage_error(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan, "--passed", "1", "--command", "x")
    assert cp.returncode == 2, cp.both
    assert "without --task" in cp.err


def test_record_without_task_names_task(tmp_path):
    setup(tmp_path)
    cp = run(RUN_TESTS, "--record", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    assert "--task Tn" in cp.err


def test_record_env_default_and_override(tmp_path):
    plan = setup(tmp_path)
    rec(tmp_path, plan, "--fast", FAST)
    assert (tmp_path / ".superlite" / "env.txt").read_text() == "all,all"
    rec(tmp_path, plan, "--fast", FAST, "--env", "SNAPSHOT_TESTING_RECORD=missing")
    assert (tmp_path / ".superlite" / "env.txt").read_text() == "missing,missing"


def test_record_needs_isolated_stack(tmp_path):
    plan = setup(tmp_path, isolate=False)
    cp = rec(tmp_path, plan, "--fast", FAST)
    assert cp.returncode == 2, cp.both
    assert "--env SNAPSHOT_TESTING_RECORD=all" in cp.err


def test_record_full_writes_no_full_summary(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan, "--full")
    assert cp.returncode == 0, cp.both
    assert not (tmp_path / ".superlite" / "test-summary-full.json").exists()
    assert summary(tmp_path)["mode"] == "record"


def test_record_background_wait_is_green(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan, "--fast", FAST, "--background")
    assert cp.returncode == 0, cp.both
    wait = re.search(r"^wait: .*--wait (\S+)$", cp.out, re.M)
    assert wait, cp.both
    w = run(RUN_TESTS, "--wait", wait.group(1), cwd=tmp_path)
    assert w.returncode == 0, w.both
    assert "run_tests: record: copied 2, removed 1, not copied 0" in w.err


def test_tools_md_rows():
    rows = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
    i = next(n for n, r in enumerate(rows) if r.startswith("| `run_tests` --fast filter and uv env"))
    first, second = rows[i + 1], rows[i + 2]
    assert first.startswith("| `run_tests --task Tn --record` (#1176) |")
    for word in ("--record", "__Snapshots__", "TEST_RUNNER_SNAPSHOT_TESTING_RECORD", "isolate"):
        assert word in first
    assert second.startswith("| `run_tests` task trees and running siblings (#1179) |")
    assert "fleet report" in second and "started" in second
