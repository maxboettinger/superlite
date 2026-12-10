"""finish.open_incidents leaves out a run_tests failure whose test file changed after it was logged (#1775)."""
from __future__ import annotations

import os
import subprocess
import sys
import time

from test_finish_open_incidents import entry, write_log
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import finish  # noqa: E402

T = time.time() - 100


def setup(tmp_path, mtime, git=True, agent="run_tests"):
    if git:
        env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=env, check=True)
    test = tmp_path / "tests" / "test_a.py"
    test.parent.mkdir(parents=True)
    test.write_text("def test_x():\n    pass\n", encoding="utf-8")
    os.utime(test, (mtime, mtime))
    e = entry(file="tests/test_a.py", line=5, kind="test-failure", context="test_x failed", agent=agent, epoch=T)
    return write_log(tmp_path / ".superlite" / "incidents.jsonl", [e])


def test_outdated_failure_not_open(tmp_path):
    assert finish.open_incidents(setup(tmp_path, T + 50)) == []


def test_unchanged_failure_stays_open(tmp_path):
    assert len(finish.open_incidents(setup(tmp_path, T - 50))) == 1


def test_other_agent_stays_open(tmp_path):
    assert len(finish.open_incidents(setup(tmp_path, T + 50, agent="T1"))) == 1


def test_outside_git_uses_state_project_of_log_folder(tmp_path):
    assert finish.open_incidents(setup(tmp_path, T + 50, git=False)) == []


def test_outside_git_unchanged_failure_stays_open(tmp_path):
    assert len(finish.open_incidents(setup(tmp_path, T - 50, git=False))) == 1


def test_filter_error_keeps_entries(tmp_path, monkeypatch):
    log = setup(tmp_path, T + 50)

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.delitem(sys.modules, "pt_review")  # another test may have reloaded it: finish then imports a new module object
    monkeypatch.setattr(finish._pt_review(), "outdated_incidents", boom)
    assert len(finish.open_incidents(log)) == 1
