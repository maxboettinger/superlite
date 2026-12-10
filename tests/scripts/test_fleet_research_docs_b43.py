"""docs/fleet.md states the research worker's limits: the one writable Output: file, --web, the 300-word cap, the research path (#337, #1252)."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLEET = (ROOT / "docs" / "fleet.md").read_text(encoding="utf-8")


def line_starting(prefix):
    found = [ln for ln in FLEET.splitlines() if ln.startswith(prefix)]
    assert len(found) == 1, prefix
    return found[0]


def test_research_row_names_missing_write_and_model_pin():
    row = line_starting("| `research` |")
    for s in ("read-only (Read, Grep, Glob and a read-only Bash allowlist under `--permission-mode dontAsk`", "Write and Edit only for the one file its brief's `Output:` line names", "WebSearch and WebFetch only with `--web`", "(`--tier 1\\|sonnet` the default"):
        assert s in row, s


def test_research_limits_paragraph():
    para = line_starting("Research worker limits:")
    for s in ("writes only the one file its brief's `Output:` line names", "`sl fleet spawn --role research --web`", "at most 300 words", "`<sd>/fleet/reports/<label>.md`", "brief's file name without `.md`",
              "one brief per question and one worker each", "`<sd>/briefs/<name>.md`",
              "Bash timeout 600000", "before a plan exists"):
        assert s in para, s


def test_gates_row_names_1252():
    gates = (ROOT / "docs" / "gates.md").read_text(encoding="utf-8")
    rows = [ln for ln in gates.splitlines() if "`researcher-bash` hook |" in ln]
    assert len(rows) == 1
    assert "NotebookEdit and any other write stay refused" in rows[0] and "#1252" in rows[0] and "#1538" in rows[0]


def test_skill_fleet_research_bullet():
    text = (ROOT / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")
    bullets = [ln for ln in text.splitlines() if ln.startswith("- Research:")]
    assert len(bullets) == 1
    assert "Output:" in bullets[0] and "--web" in bullets[0]


def test_doc_cap_matches_the_agent_file():
    agent = (ROOT / "agents" / "researcher.md").read_text(encoding="utf-8")
    assert "at most 300 words" in agent
    assert "at most 300 words" in line_starting("Research worker limits:")
