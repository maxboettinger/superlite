"""Skill and template text for the brainstorming coverage pass."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BRAINSTORM = (ROOT / "skills/brainstorming/SKILL.md").read_text()
WRITING = "\n".join(p.read_text() for p in sorted((ROOT / "skills/writing-plans").glob("*.md")))
REVIEW = (ROOT / "skills/writing-plans/review-plan.md").read_text()

CAP = 10600  # #1717 S3: the cap rose from 10000 to 10600 for the research texts
OVERFLOW = ("brainstorming SKILL.md is over its 10600-character cap: cut a passage the file, or a file it sends the agent to, "
            "already states, or move detail one branch needs into the file that branch reads: coverage.md (coverage pass) "
            "or ../writing-plans/review-plan.md (human review plan) (#1613)")


def check_cap(text):
    assert len(text) <= CAP, OVERFLOW


def test_brainstorming_points_at_the_pass():
    for phrase in ("coverage.md", "**Coverage:** off", "## Coverage", "spike"):
        assert phrase in BRAINSTORM, phrase
    check_cap(BRAINSTORM)  # 9,500 before #626 listed the 14 coverage categories inline; 9,516 after #1613


def test_cap_failure_names_the_overflow_files_1613():
    with pytest.raises(AssertionError) as err:
        check_cap(BRAINSTORM + "x" * (CAP + 1 - len(BRAINSTORM)))
    for name in ("coverage.md", "../writing-plans/review-plan.md"):
        assert name in str(err.value), name
        assert (ROOT / "skills" / "brainstorming" / name).resolve().is_file(), name


def test_writing_plans_names_coverage():
    for phrase in ("**Coverage:** off", "## Coverage", "COVERAGE:", "spike"):
        assert phrase in WRITING, phrase


def test_review_plan_has_coverage_section():
    decisions = REVIEW.index("`## Decisions you can change`")
    coverage = REVIEW.index("`## Coverage`", decisions)
    risks = REVIEW.index("`## Risks`", decisions)
    assert decisions < coverage < risks


def test_brainstorming_tells_to_read_coverage_md():
    assert "Read `coverage.md` in this skill's folder" in BRAINSTORM
    assert "../brainstorming/coverage.md" not in BRAINSTORM


COVERAGE = (ROOT / "skills/brainstorming/coverage.md").read_text()


def coverage_categories():
    table = COVERAGE.split("## Categories", 1)[1]
    names = [ln.split("|")[1].strip() for ln in table.splitlines() if ln.startswith("| ")]
    return [n.lower() for n in names if n.lower() != "category"]


def test_brainstorming_lists_every_coverage_category_626():
    m = re.search(r"none merged or dropped: (.+?)\. A ruled row", BRAINSTORM)
    assert m, "the coverage pass names its categories inline"
    listed = [re.sub(r"\s*\(.*?\)", "", part).strip() for part in m.group(1).split("; ")]
    assert [x.lower() for x in listed] == coverage_categories()
    assert len(listed) == 14


def test_ruled_row_basis_is_the_decision_626():
    assert "A ruled row's basis is the decision itself (a number, a step), not \"none needed\"." in BRAINSTORM
