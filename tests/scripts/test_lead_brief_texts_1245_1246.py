# tests/scripts/test_lead_brief_texts_1245_1246.py
import sys
from pathlib import Path
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402
import fleet_lead as fl  # noqa: E402


def test_plan_brief_lets_a_plan_task_bump():
    text = fl.plan_brief("p.md", "/r/b", "/s/sl")
    assert ("Never push, merge, open a pull request, bump a version (unless a plan task says to) or ship: "
            "main decides the integration after your DONE.") in text
    assert "Commit every task with commit_task on this worktree's branch (with autocommit off, " in text
    assert "bump a version or ship" not in text


def test_finish_order_names_stamp_none():
    text = bb.FINISH_ORDER.format(sl="/x/sl")
    assert "on that clean tree (none for a `stamp: none (<why>)` line), then ship;" in text
    assert text.startswith("Finish order (#1175): commit every task")


def test_backlog_brief_keeps_ship_bump_rule():
    src = Path(bb.__file__).read_text(encoding="utf-8")
    assert "Do not rebase, bump or ship" in src


def test_sdd_freeze_names_stamp_none():
    skill = (SCRIPTS.parent / "SKILL.md").read_text(encoding="utf-8")
    assert "run its `stamp:` line next (`stamp: none (...)`: no run), commit nothing after" in skill
