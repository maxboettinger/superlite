"""A numbered `## 8. Coverage` heading is found; the docs match the review-plan check (B504 plan pass)."""
from __future__ import annotations

from test_coverage import ROOT, chk

BODY = "\n\n| Topic | Answer |\n|---|---|\n| Storage | files |\n"
FIRST = "COVERAGE: no row for 'Scope and success criteria'"


def step(path, n):
    lines = (ROOT / path).read_text(encoding="utf-8").splitlines()
    return next(ln for ln in lines if ln.startswith(f"{n}. "))


def cov_note():
    return chk("## Plan\n")[1][0]


def test_numbered_heading_found():
    base = chk("## Coverage" + BODY)[0]
    assert base and base[0].startswith(FIRST)
    assert chk("## 8. Coverage" + BODY)[0] == base
    assert chk("## 8) Coverage" + BODY)[0] == base


def test_other_heading_not_coverage():
    assert chk("## Coverage of tests" + BODY)[0]
    assert chk("## Discoverage" + BODY) == ([], [cov_note()])
    assert chk("### Coverage" + BODY) == ([], [cov_note()])


def test_docs_name_review_check():
    assert "Coverage table" in step("skills/writing-plans/review-plan.md", 1)
    assert "gets no line" in step("skills/brainstorming/coverage.md", 6)
    assert step("skills/brainstorming/coverage.md", 5).count("plain words") == 1
