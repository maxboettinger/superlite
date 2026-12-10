"""research-first grader counts inspection through every allowed tool, not Read alone."""
from __future__ import annotations

from pathlib import Path

GRADER = Path(__file__).resolve().parents[2] / "evals/research-delegation/graders/research-first.md"


def test_grader_counts_bash_and_grep_inspection_and_successful_agent():
    text = GRADER.read_text()
    for tool in ("Bash", "Grep", "Glob"):
        assert tool in text
    assert "successful" in text


def test_grader_judges_the_trace_not_the_last_message():
    frontmatter = GRADER.read_text().split("---")[1]
    assert "focus: trace" in frontmatter.splitlines()


RESEARCH_AGENT = Path(__file__).resolve().parents[2] / "evals/research-delegation/graders/research-agent.md"


def test_explore_no_longer_counts_1717():
    text = GRADER.read_text()
    assert "superlite:researcher or Explore" not in text
    assert "An Explore call does not count" in text
    agent = RESEARCH_AGENT.read_text()
    frontmatter = agent.split("---")[1].splitlines()
    expected = r"""input_match: '"subagent_type":\s*"superlite:researcher"'"""
    assert expected in frontmatter
    body = agent.split("---", 2)[2]
    assert "or `Explore`" not in body
