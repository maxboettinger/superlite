"""#1380: Consumes of existing code, both fixes named, Coverage off for SPEC lines, MISSED TARGET parts."""
from __future__ import annotations

import sys

import pytest

from test_plan_tools import sched
from helpers import SCRIPTS, make_plan, run
from test_shape import PARSE, plan, task

sys.path.insert(0, str(SCRIPTS))
import plan_tools  # noqa: E402

LOAD = "load(path: str) -> dict"


def lint(p, *extra):
    return run(SCRIPTS / "plan_tools.py", "lint", "--plan", p, *extra).out


def consumer(tmp_path, consumes, name="plan.md"):
    return plan(tmp_path, [task("T1"), task("T2", None, consumes)], [("T1", "T2")], name)


def consumes_of(p):
    return plan_tools.Plan.load(str(p)).by_id["T2"].consumes


@pytest.mark.parametrize("entry", [f"{LOAD} (existing)", f"existing {LOAD}", f"{LOAD} (exists)", f"Existing {LOAD}",
                                   f"{LOAD} (EXISTING)", "none (reads only the plan file)", "None"])
def test_dropped_entries(tmp_path, entry):
    p = consumer(tmp_path, entry)
    out = lint(p)
    assert "no Produces line defines it" not in out
    assert "EXAMPLE" not in out and "EDGE" not in out and "seam" not in out.lower()
    assert consumes_of(p) == []


@pytest.mark.parametrize("entry", ["nonetheless(x: int) -> int", "Foo(existing: int) -> int"])
def test_lookalikes_stay_calls(tmp_path, entry):
    p = consumer(tmp_path, entry)
    assert consumes_of(p) == [entry]
    assert "no Produces line defines it" in lint(p)


def test_unknown_consumes_names_both_fixes(tmp_path):
    out = lint(consumer(tmp_path, "missing_fn(x: int) -> int"))
    line = next(x for x in out.splitlines() if "no Produces line defines it" in x)
    assert "(existing)" in line and "drop the entry" in line


def test_example_names_both_fixes(tmp_path):
    p = plan(tmp_path, [task("T1", PARSE), task("T2", None, PARSE)], [("T1", "T2")])
    line = next(x for x in lint(p).splitlines() if "EXAMPLE:" in x)
    assert "add e.g. lines under T1's Produces" in line and "mark it (existing)" in line
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / "progress.md").write_text("- unblocked: dispatched T1\n", encoding="utf-8")
    line = next(x for x in lint(p).splitlines() if "EXAMPLE:" in x)
    assert "-->|hard|" in line and "mark it (existing)" in line


def test_coverage_off_silences_spec_lines(tmp_path):
    spec = tmp_path / "spec.md"
    spec.write_text("# S\n\n## Uncovered part\nx\n", encoding="utf-8")
    p = consumer(tmp_path, "None")
    assert "SPEC section 'Uncovered part'" in lint(p, "--spec", spec)
    off = consumer(tmp_path, "None", "off.md")
    off.write_text(off.read_text(encoding="utf-8").replace("**Goal:** x.", "**Goal:** x.\n**Coverage:** off"), encoding="utf-8")
    assert "SPEC section" not in lint(off, "--spec", spec)
    assert "spec not found" in lint(off, "--spec", tmp_path / "nope.md")
    spec.write_text("# S\n\n**Coverage:** off\n\n## Uncovered part\nx\n", encoding="utf-8")
    assert "SPEC section" not in lint(p, "--spec", spec)


def test_missed_target_names_parts(tmp_path):
    tasks = [{"id": "T1", "time": 3}, {"id": "T5", "time": 3}]
    p = make_plan(tmp_path, tasks, [("T1", "T5")], header="**Target-min:** 4")
    rep = sched(p)
    line = next(x for x in lint(p).splitlines() if "MISSED TARGET" in x)
    assert line.endswith(f"(build {rep['build_min']:.1f} + tail {rep['tail_min']:.1f} + final review {rep['final_review_min']:.1f} min; the gantt draws the build only)")
