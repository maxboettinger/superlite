"""#1383: both lead briefs say what to do after a fix round."""
import sys
from pathlib import Path

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402
import fleet_lead as fl  # noqa: E402

CTX = {"sl": "/x/sl", "repo": "o/r", "backlog_md": "/x/backlog.md", "titles": {"7": "Seven"}, "summaries": [],
       "approved": {"by": "AskUserQuestion", "time": "t"}}
B = {"id": "B1", "topic": "t", "issues": [7], "files": ["a.py"]}


def test_fix_round_text():
    s = bb.FIX_ROUND.format(sl="/x/sl")
    for part in ("Fix round (#1383)", "`- final review round <n>: <verdict>`", "` (superseded)`", "`/x/sl run_tests --full --plan .superlite`",
                 "`/x/sl finish --plan .superlite` again", "regenerates the build report", "`/x/sl orchestrator end`"):
        assert part in s


def test_batch_brief_has_it_before_finish_order():
    lines = bb.lead_brief(B, {**CTX, "phase": "build", "plan": "docs/plans/p.md"}).splitlines()
    i = lines.index(bb.FINISH_ORDER.format(sl="/x/sl"))
    assert lines[i - 1] == bb.FIX_ROUND.format(sl="/x/sl")
    assert "Fix round" not in bb.lead_brief(B, {**CTX, "phase": "plan"})


def test_plan_lead_brief_has_it_before_end():
    lines = fl.plan_brief(Path("/r/b/docs/plans/p.md"), Path("/r/b"), "/s/sl").splitlines()
    assert lines[-2] == bb.FIX_ROUND.format(sl="/s/sl") and lines[-1].startswith("End:")
