"""#1594: plan lint checks the Coverage table of a review plan."""
from pathlib import Path

from test_lint_review_plan_851 import lint, review, run_cli
from test_plan_tools import SCRIPTS  # noqa: F401

import plan_tools as ptm  # noqa: E402

NAMES = ptm.load_coverage().categories(root=Path("/nonexistent-root"))
ROWS = "| Category | State | Basis |\n|---|---|---|\n" + "".join(f"| {n[0]} | settled | the user's words |\n" for n in NAMES)
TOPIC = "\n## Coverage\n\n| Topic | Answer |\n|---|---|\n| Storage | files on disk |\n"
FIRST = "COVERAGE: no row for 'Scope and success criteria'"


def coverage_items(text, tmp_path):
    return [i for i in lint(tmp_path, text)[0] if i.startswith("COVERAGE:")]


def test_no_coverage_section_no_line(tmp_path):
    assert not [i for i in lint(tmp_path, review())[0] if i.startswith("COVERAGE:")]


def test_review_plan_topic_table_is_flagged(tmp_path):
    issues = lint(tmp_path, review(extra=TOPIC))[0]
    assert any(i.startswith(FIRST) for i in issues)


def test_review_plan_category_table_passes(tmp_path):
    assert not coverage_items(review(extra="\n## Coverage\n\n" + ROWS), tmp_path)


def test_review_plan_coverage_off(tmp_path):
    assert not coverage_items(review(extra=TOPIC + "\n**Coverage:** off (small)\n"), tmp_path)


def test_cli_prints_coverage_issue(tmp_path):
    code, out = run_cli(tmp_path, review(extra=TOPIC))
    assert code == 1
    assert f"ISSUE: {FIRST}" in out
