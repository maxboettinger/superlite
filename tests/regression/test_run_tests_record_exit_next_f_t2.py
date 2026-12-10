"""A record run exits the same in the foreground and through --wait, and its next: line runs when pasted (#1176; F-T2-1, F-T2-2)."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from helpers import run
from helpers.runner import FAST, RUN_TESTS_RECORD_RUN_TESTS as RUN_TESTS, rec, setup, summary

COPY_WITHOUT_COUNT = '''
import pathlib
d = pathlib.Path("Tests/AppTests/__Snapshots__/CardTests")
d.mkdir(parents=True, exist_ok=True)
(d / "testNew.1.png").write_text("new")
'''  # no test count in the output: the summary carries a "no tests ran" error


def project(root):
    root.mkdir()
    plan = setup(root)
    (root / ".superlite" / "rec.py").write_text(COPY_WITHOUT_COUNT, encoding="utf-8")
    return plan


def test_wait_exits_as_the_foreground_record_run_with_copy_and_error(tmp_path):
    fg_root, bg_root = tmp_path / "fg", tmp_path / "bg"
    fg = rec(fg_root, project(fg_root), "--fast", FAST)
    data = summary(fg_root)
    assert data["error"] and data["references"]["copied"], fg.both
    assert fg.returncode == 0, fg.both
    cp = rec(bg_root, project(bg_root), "--fast", FAST, "--background")
    path = re.search(r"^wait: .*--wait (\S+)$", cp.out, re.M).group(1)
    mine = Path(path.strip("'\""))
    deadline = time.monotonic() + 60
    while not (mine.exists() and "references" in json.loads(mine.read_text(encoding="utf-8"))):
        assert time.monotonic() < deadline, cp.both
        time.sleep(0.1)
    w = run(RUN_TESTS, "--wait", mine, cwd=bg_root)
    assert w.returncode == fg.returncode, w.both


def test_full_record_next_line_names_full(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan, "--full")
    assert cp.returncode == 0, cp.both
    assert re.search(r"^next: \S+ run_tests --full --task T1 to test", cp.err, re.M), cp.err


def test_fast_record_next_line_keeps_paths(tmp_path):
    plan = setup(tmp_path)
    cp = rec(tmp_path, plan, "--fast", FAST)
    assert f"run_tests --fast {FAST} --task T1 to test" in cp.err, cp.err
