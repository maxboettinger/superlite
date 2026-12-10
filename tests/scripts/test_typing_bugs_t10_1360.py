"""Runtime bugs the strict ty set uncovered in T10's files (#1360)."""
from __future__ import annotations

from helpers import SCRIPTS, run
from helpers.workflow import PY, wave0_plan as plan

FAILING_ROUTING = """\
import sys
sys.path.insert(0, sys.argv[1])
import plan_tools
import routing

def fail(*args, **kwargs):
    raise RuntimeError("tier note failed")

routing.tier_note = fail
sys.argv = ["plan_tools.py", "lint", "--stable", "--plan", sys.argv[2]]
sys.exit(plan_tools.main())
"""


def test_lint_stable_prints_no_empty_stats_line_when_routing_fails_after_tiers_1360(tmp_path):
    p = plan(tmp_path, "**Tech stack:** Python", "x", PY)
    wrapper = tmp_path / "failing_routing.py"
    wrapper.write_text(FAILING_ROUTING, encoding="utf-8")
    cp = run(wrapper, SCRIPTS, p, cwd=tmp_path)
    assert "routing: tiers not computed (tier note failed)" in cp.err, cp.both
    lines = cp.out.splitlines()
    assert any(ln.startswith("TIERS: ") for ln in lines), cp.both
    assert "; " not in lines
