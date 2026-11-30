# tests/scripts/test_lead_brief_finish_order_1175.py
import sys
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402

CTX = {"sl": "/x/sl", "repo": "o/r", "backlog_md": "/x/backlog.md", "titles": {"7": "Seven"}, "summaries": [],
       "approved": {"by": "AskUserQuestion", "time": "t"}}
B = {"id": "B1", "topic": "t", "issues": [7], "files": ["a.py"]}


def test_build_brief_has_finish_order():
    t = bb.lead_brief(B, {**CTX, "phase": "build", "plan": "docs/plans/p.md"})
    lines = t.splitlines()
    i = lines.index(bb.FINISH_ORDER.format(sl="/x/sl"))
    assert lines[i + 1].startswith("Ship:")


def test_plan_brief_has_no_finish_order():
    assert "Finish order" not in bb.lead_brief(B, {**CTX, "phase": "plan"})


def test_finish_order_text():
    assert bb.FINISH_ORDER.format(sl="/x/sl").startswith("Finish order (#1175): commit every task")
