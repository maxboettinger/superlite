# tests/scripts/test_fleet_report_last_status_1180.py - the last `Status:` line of a reply is its status (#1180)
import sys
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet_report as fr  # noqa: E402


def test_last_status_line_wins():
    assert fr.parse("Quoting the brief: Status: DONE once merge printed shipped\nStatus: BLOCKED merge denied")["status"] == "BLOCKED"


def test_status_then_hook_text():
    text = "Summary: shipped\nStatus: DONE\n\n> Uncommitted work. Do /commit-merge now?\nBranch x changes 3 files with no final review"
    assert fr.parse(text)["status"] == "DONE"


def test_first_line_token_still_read():
    assert fr.parse("T4 gallery: DONE")["status"] == "DONE"


def test_label_fallback_still_read():
    assert fr.parse("work log\nT4: NEEDS_CONTEXT on the API", "T4")["status"] == "NEEDS_CONTEXT"


def test_needs_decision_last():
    assert fr.parse("Status: DONE planned earlier\nWrote question.json.\nStatus: NEEDS_DECISION")["status"] == "NEEDS_DECISION"


FENCE = "`" * 3


def test_fenced_quote_after_status_ignored():
    text = f"Status: BLOCKED merge denied\n\nThe hook printed:\n{FENCE}\nStatus: DONE\n{FENCE}"
    assert fr.parse(text)["status"] == "BLOCKED"


def test_broken_json_block_keeps_status_line():
    finding = '{"file": "a.py", "line": 1, "problem": "p", "fix": "f", "tier": "2", "quote": "Status: DONE"}'  # tier as text breaks the block
    text = f'Status: DONE_WITH_CONCERNS\n{FENCE}json\n{{"status": "DONE_WITH_CONCERNS", "findings": [{finding}]}}\n{FENCE}'
    rep = fr.parse(text)
    assert rep["valid"] is False and rep["status"] == "DONE_WITH_CONCERNS"


def test_mid_line_mention_after_status_ignored():
    text = "**Status:** DONE_WITH_CONCERNS\nOpen questions: the hook prints `Status: DONE` even on failure"
    assert fr.parse(text)["status"] == "DONE_WITH_CONCERNS"


def test_fully_fenced_report_still_read():
    assert fr.parse(f"work log\n{FENCE}\nStatus: BLOCKED by the API\n{FENCE}")["status"] == "BLOCKED"


def test_screen_glyph_line_beats_wrapped_prompt():
    screen = "  Reply in at most 200 words, starting with\n  `Status: DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED`\n⏺ Status: BLOCKED merge denied"
    assert fr.parse(screen, allow_json=False)["status"] == "BLOCKED"
