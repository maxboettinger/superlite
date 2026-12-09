"""research-first grader counts inspection through every allowed tool, not Read alone."""
from __future__ import annotations

from pathlib import Path

GRADER = Path(__file__).resolve().parents[2] / "evals/research-delegation/graders/research-first.md"


def test_grader_counts_bash_and_grep_inspection_and_successful_agent():
    text = GRADER.read_text()
    for tool in ("Bash", "Grep", "Glob"):
        assert tool in text
    assert "successful" in text
