# tests/scripts/test_backlog_brief_rules_1368.py
import sys

import pytest

from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402

SL = "/p/sl"
B = {"id": "B7", "topic": "rules", "issues": [1368, 1374], "files": ["a.py"]}
CTX = {"sl": SL, "backlog_md": "/p/backlog.md", "repo": "o/r", "titles": {}, "summaries": []}
AP = {"by": "AskUserQuestion", "time": "T0"}


def test_600_char_answer_whole():
    q300 = "Q" * 299 + "?"
    a600 = ("word " * 120).strip()
    long = "x" * 2000 + "y" * 100
    b = {**B, "answers": {q300: a600, "main?": a600, "long?": long}, "answered_by": {q300: "user", "main?": "main"}}
    t = bb.lead_brief(b, CTX)
    assert f"Max's decisions:\n- {q300}: {a600}\n" in t
    assert f"{bb.MAIN_HEAD}\n- main?: {a600}\n" in t
    assert f"- long?: {'x' * 2000}\n" in t


@pytest.mark.parametrize("phase", [None, "plan", "build"])
def test_rules_in_every_phase(phase):
    t = bb.lead_brief(B, {**CTX, "phase": phase})
    rules = [bb.HOST_RULE.format(sl=SL), bb.GATE_RULE.format(sl=SL), bb.CONFLICT_RULE]
    for r in rules:
        assert t.count(r) == 1
    lines = t.splitlines()
    i = lines.index(bb.CODE_RULE.format(sl=SL))
    assert lines[i + 1:i + 4] == rules


def test_ci_rule_only_with_ship():
    rule = bb.CI_RULE.format(sl=SL, bid="B7")
    lines = bb.lead_brief(B, {**CTX, "approved": AP}).splitlines()
    i = next(n for n, ln in enumerate(lines) if ln.startswith("Ship: allowed"))
    assert lines[i + 1] == rule
    assert "PR checks:" not in bb.lead_brief(B, CTX)
    assert "PR checks:" not in bb.lead_brief(B, {**CTX, "approved": AP, "phase": "plan"})


def test_acceptance_by_approval():
    yes = bb.lead_brief(B, {**CTX, "approved": AP})
    assert bb.ACCEPT_DEPLOY in yes and bb.ACCEPT_ASK not in yes
    no = bb.lead_brief(B, CTX)
    assert bb.ACCEPT_ASK in no and bb.ACCEPT_DEPLOY not in no


def test_rule_texts():
    assert (bb.QUESTION_LIMIT, bb.ANSWER_LIMIT) == (300, 2000)
    assert "git merge-tree --write-tree" in bb.CONFLICT_RULE
    assert "fleet placement exclude" in bb.HOST_RULE
    assert "SUPERLITE_DISK_FLOOR_GB" in bb.GATE_RULE
    assert "gh run rerun" in bb.CI_RULE and "release --park" in bb.CI_RULE
    assert "`Unverified: <step> (#N)`" in bb.ACCEPT_DEPLOY and "`Refs #N`" in bb.ACCEPT_DEPLOY
