"""Docs checks for the lean lead path and the wave wait (#683)."""
import re
from pathlib import Path

SDD = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development"


def _read(name):
    return (SDD / name).read_text(encoding="utf-8")


def _both():
    return _read("backlog-main.md") + "\n" + (SDD / "backlog.md").read_text(encoding="utf-8")


def _section(text, head):
    start = text.index(head)
    nxt = text.find("\n## ", start + len(head))
    return text[start:nxt if nxt >= 0 else len(text)]


def test_fleet_md_wave():
    text = _read("fleet.md")
    sec = _section(text, "## Waiting and acting")
    for needle in ("fleet wait --wave --timeout 540000 --plan $PLAN", "--tests <summary path>",
                   "first failure", "fleet wait --any", "background", "BUSY Wn"):
        assert needle in sec, needle
    low = next(p for p in sec.split("\n\n") if p.startswith("Low memory"))
    assert "fleet wait --wave" in low and "fleet wait --any" not in low


def test_polling_defect():
    for name in ("fleet.md", "SKILL.md", "backlog.md"):
        text = _read(name)
        assert "`sleep`" in text and "until grep" in text, name
        assert re.search(r"(?i)defect|loop polling", text), name
    assert "defect" in _read("fleet.md") and "defect" in _read("backlog.md")


def test_researcher_rule():
    fleet = next(l for l in _read("fleet.md").splitlines() if l.startswith("- Research:"))
    lead = _section(_read("backlog.md"), "## Lead")
    bullet = next(b for b in lead.splitlines() if "researcher" in b)
    for line in (fleet, bullet):
        assert "researcher" in line and "pointed brief" in line, line
        assert "only to rule" in line, line
        assert not ("verify" in line and "worker" in line), line


def test_backlog_lead_variant():
    text = _both()
    lead = _section(text, "## Lead")
    for needle in ("lead.text", "`lean`", "`default`", "--wave"):
        assert needle in lead, needle
    step4 = next(l for l in text.splitlines() if l.startswith("4. `\"$SL\" backlog start"))
    assert "--config NAME" in step4


def test_skill_row_names_both_waits():
    row = next(l for l in _read("SKILL.md").splitlines() if l.startswith("| `sleep`/`until grep`"))
    assert "fleet wait --wave" in row and "run_tests --wait" in row
