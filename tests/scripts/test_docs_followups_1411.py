"""docs/tools.md, backlog.md and backlog-main.md name sl backlog followups and owed --drop (#1411)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SDD = ROOT / "skills" / "subagent-driven-development"
ROW = "| `backlog` followups and owed --drop (#1411) |"


def test_tools_row_names_both_commands():
    rows = [ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if ln.startswith(ROW)]
    assert len(rows) == 1
    for s in ("sl backlog followups [--file] [--allow TEXT]", "other repository <name>", "#1388 privacy lint",
              "sl backlog owed --drop ID [ID ...] --reason TEXT", "--filed ID=KEY [ID=KEY ...]", "dropped:"):
        assert s in rows[0], s


def test_lead_rules_name_followups():
    text = (SDD / "backlog.md").read_text(encoding="utf-8")
    assert "Main drafts each follow-up line as an issue with `sl backlog followups`" in text


def test_main_rules_name_followups_and_drop():
    text = (SDD / "backlog-main.md").read_text(encoding="utf-8")
    for s in ('"$SL" backlog followups --file', '"$SL" backlog owed --drop ID --reason TEXT'):
        assert s in text, s
