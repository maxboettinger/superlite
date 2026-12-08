from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_tools_row_names_brief():
    row = next(ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if ln.startswith("| `feedback` |"))
    for phrase in ("triage --brief N", "triage --merge DIR", "feedback-triage/", "drafts/comment-", "Feedback ids:"):
        assert phrase in row, phrase


def test_agents_triage_line_names_brief():
    line = next(ln for ln in (ROOT / "AGENTS.md").read_text(encoding="utf-8").splitlines() if ln.startswith("- Triage:"))
    for phrase in ("sl feedback triage --brief N", "sl feedback triage --merge", "sl feedback check", "sl feedback file"):
        assert phrase in line, phrase
