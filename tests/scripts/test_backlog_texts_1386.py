import sys
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402

OWN = ("a measurement or verification command that belongs to a batch's own build goal (a perf gate, a baseline record, "
       "a benchmark or test run) is the lead's work: it stays in the issue for the lead brief, never in main_steps; main_steps "
       "hold only steps a lead cannot run or that must happen before the lead starts; ")


def test_triage_run_own_measurement():
    assert OWN in bb.TRIAGE_RUN
    assert bb.TRIAGE_RUN.endswith(OWN)


def test_wait_line_names_bare_wait():
    import inspect
    import backlog_ship as bsh
    src = inspect.getsource(bsh._acquire)
    assert 'again, or add --wait to queue until free")' in src
