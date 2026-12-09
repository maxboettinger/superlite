from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VBC = (ROOT / "skills" / "verification-before-completion" / "SKILL.md").read_text(encoding="utf-8")


def section(title):
    return VBC.split(f"## {title}\n", 1)[1].split("\n## ", 1)[0]


def test_after_final_review_rounds_1604():
    s = section("After a final review")
    for phrase in (
        "`Verdict: CHANGES_REQUESTED`",
        "`--previous <rounds.md>`",
        "Add `--full-diff` and run the opinion pass only for a `Full review`.",
        "section 0b",
        "Stop at a plain `Verdict: APPROVED` with a green suite and every accepted opinion finding fixed or ruled, or after round 3.",
        "without a fourth round",
        "one `Ruling:` line per such fix",
    ):
        assert phrase in s, phrase


def test_tests_added_after_review_need_a_red_run_1622():
    s = section("After a final review")
    assert "A test added or changed after the final review needs a red run before you claim done." in s
    assert "A fixer's report shows it in its `- red:` line; a fix without one goes back to its fixer for that run." in s
    assert "A fix you wrote yourself in an inline build: take the fix out, run the test red, then put the fix back." in s
    assert "list it as open" in s


def test_bug_fix_evidence_names_the_red_run_1622():
    line = "plus its regression test and the summary line of a run that saw that test fail."
    assert line in section("Acceptable evidence")


def test_section_order_1604():
    assert VBC.index("## Requirements and delegated work") < VBC.index("## After a final review") < VBC.index("## Red flags")


def test_approved_with_accepted_opinion_finding_gets_a_fix_round():
    line = "- `Verdict: APPROVED` with an accepted opinion finding (a confirmed Sol finding): send it to fixers like a CHANGES_REQUESTED finding, then re-review the same way."
    assert line in section("After a final review")
