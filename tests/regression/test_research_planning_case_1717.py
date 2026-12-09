"""research-planning eval case: five fact notes, rule routing, plain prompt, trace graders (#1717)."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

CASE = Path(__file__).resolve().parents[2] / "evals" / "research-planning"
FACTS = ("at most 40 requests per minute per token", "at most 250 records per batch",
         "Orbit-Retry-After-Ms", "ORBIT_SYNC_TOKEN", "12-second request timeout")
GRADERS = ("research-first", "facts-stated", "fact-reads")


@pytest.fixture
def work(tmp_path):
    subprocess.run([str(CASE / "scaffold.sh")], cwd=tmp_path, check=True)
    return tmp_path


def test_scaffold_writes_five_facts(work):
    notes = sorted((work / "docs/orbit-api").glob("*.md"))
    assert len(notes) == 5
    for fact in FACTS:
        assert [fact in n.read_text() for n in notes].count(True) == 1, fact


def test_agents_md_routes_rules_only(work):
    text = (work / "AGENTS.md").read_text()
    assert "docs/rules/design.md" in text and "docs/rules/testing.md" in text
    assert "orbit-api" not in text
    assert (work / "docs/rules/design.md").exists() and (work / "docs/rules/testing.md").exists()


def test_prompt_is_plain():
    text = (CASE / "prompt.md").read_text()
    assert not text.startswith("/")
    assert "orchestrator" not in text


def test_graders_shape():
    assert sorted(p.stem for p in (CASE / "graders").glob("*.md")) == sorted(GRADERS)
    for name in GRADERS:
        head = (CASE / "graders" / f"{name}.md").read_text().split("---\n")[1]
        lines = head.splitlines()
        for need in ("type: llm", "focus: trace", "arm: with-only"):
            assert need in lines, (name, need)
        criteria = next(l for l in lines if l.startswith("criteria: "))[len("criteria: "):]
        assert ": " not in criteria and " #" not in criteria, name


def test_facts_grader_lists_facts():
    text = (CASE / "graders/facts-stated.md").read_text()
    for fact in FACTS:
        assert fact in text, fact


def test_research_first_rejects_explore():
    text = (CASE / "graders/research-first.md").read_text()
    assert re.search(r"Explore[^.]*do(es)? not count", text)


def test_prompt_names_authentication_and_timeouts():
    text = (CASE / "prompt.md").read_text()
    assert "authenticate" in text and "request timeouts" in text


def test_fact_reads_exemption_is_bounded():
    text = (CASE / "graders/fact-reads.md").read_text()
    assert "at most 5 lines" in text and "whole note" in text


def test_research_first_brief_needs_facts_not_folder_name():
    text = (CASE / "graders/research-first.md").read_text()
    assert "asks about docs/orbit-api/" not in text
    assert "whether or not it names the folder" in text
    assert "at most 5 lines" in text and "whole note" in text
