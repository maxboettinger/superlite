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
        "no `--full-diff`",
        "section 0b",
        "Stop at `Verdict: APPROVED`, or after round 3.",
        "without a fourth round",
        "one `Ruling:` line per such fix",
    ):
        assert phrase in s, phrase


def test_tests_added_after_review_need_a_red_run_1622():
    s = section("After a final review")
    assert "A test added or changed after the final review needs a red run before you claim done" in s
    assert "a fixer's `- red:` line" in s
    assert "list it as open" in s


def test_bug_fix_evidence_names_the_red_run_1622():
    line = "plus its regression test and the summary line of a run that saw that test fail."
    assert line in section("Acceptable evidence")


def test_section_order_1604():
    assert VBC.index("## Requirements and delegated work") < VBC.index("## After a final review") < VBC.index("## Red flags")
