"""Docs name the ship-record lines, backlog add and backlog owed (#1369, #1389)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "subagent-driven-development"


def test_main_doc_names_new_lines():
    text = (SKILL / "backlog-main.md").read_text()
    for needle in (
        "B jira KEY: <step> failed: <error>",
        "jira KEY: no step failed, but it is not Done",
        "B follow-up routed: B2 (planned) holds <file>; its lead brief carries it",
        "B follow-up routable: B2 (running) holds <file>; sl backlog tell B2 --text T gives it to its lead",
        '"$SL" backlog add B <issues>',
        '"$SL" backlog owed',
        "--filed B1.f1=#N",
    ):
        assert needle in text, needle


def test_lead_doc_names_not_done_line():
    text = (SKILL / "backlog.md").read_text()
    assert "jira KEY: no step failed, but it is not Done" in text
    assert "Follow-up:" in text


def test_tools_doc_names_add_and_owed():
    text = (ROOT / "docs" / "tools.md").read_text()
    assert "backlog add" in text
    assert "backlog owed" in text
    for needle in ("owed --done ID", "undone:", "re-check failed: ", "wrote question.json, still running", "= R running + K"):
        assert needle in text, needle
