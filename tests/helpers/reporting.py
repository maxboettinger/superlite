"""Shared helpers: report runs."""

from helpers import SCRIPTS, run
from helpers.workflow import mech_plan, setup_run


# --- from test_report.py --------------------------------------------------------------------------------------

REPORT = SCRIPTS / "report.py"


def go(tmp_path, p, *extra):
    cp = run(REPORT, "--plan", p, "--dir", tmp_path / ".superlite", *extra, cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    return cp.out


def fixture(tmp_path):
    p = mech_plan(tmp_path, 2)
    setup_run(tmp_path)
    return p
