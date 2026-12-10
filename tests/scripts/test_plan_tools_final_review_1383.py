"""#1383: the schedule's predicted total and lint count the final-review minutes once per plan."""
from __future__ import annotations

import sys

import pytest

from test_plan_tools import sched
from helpers import SCRIPTS, make_plan, run

sys.path.insert(0, str(SCRIPTS))


def lint(p, *args):
    return run(SCRIPTS / "plan_tools.py", "lint", "--plan", p, *args, cwd=p.parent).out


def test_schedule_total_adds_final_review(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 3}, {"id": "T5", "time": 3}], [("T1", "T5")])
    rep = sched(p)
    assert rep["final_review_min"] == 3.125
    assert rep["total_min"] == pytest.approx(rep["build_min"] + rep["tail_min"] + 3.125)


def test_missed_target_and_predicted_line_name_final_review(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1", "time": 3}, {"id": "T5", "time": 3}], [("T1", "T5")], header="**Target-min:** 4")
    rep = sched(p)
    out = lint(p)
    line = next(x for x in out.splitlines() if "MISSED TARGET" in x)
    assert line.endswith(f"(build {rep['build_min']:.1f} + tail {rep['tail_min']:.1f} + final review 3.1 min; the gantt draws the build only)")
    pred = next(x for x in lint(p, "--stable").splitlines() if "predicted:" in x)  # only --stable prints it
    assert "final review 1.25 rounds 3.1 min (prior)" in pred
