"""#1510: the brainstorming Bounded step names the human orchestrator's review plan and typed approve."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "brainstorming" / "SKILL.md"
REVIEW = ROOT / "skills" / "writing-plans" / "review-plan.md"


def _bounded() -> str:
    return next(l for l in SKILL.read_text(encoding="utf-8").splitlines() if l.startswith("**Bounded:**"))


def test_bounded_human_sets_mode_then_review_plan_and_typed_approve():
    line = _bounded()
    assert "Human orchestrator: step 2's `set human` first (the hook records no reply before it)" in line
    assert "the one-page review plan and its typed approve as in Architectural steps 1 and 3" in line


def test_bounded_ai_presents_in_chat_without_a_stop():
    line = _bounded()
    assert line.startswith("**Bounded:** AI orchestrator: present the design in chat. ")
    assert "stop until the user says yes" not in line
    assert "No machine plan." in line
    assert "No plan doc." not in line


def test_review_plan_records_reply_after_set_human():
    lines = REVIEW.read_text(encoding="utf-8").splitlines()
    step2 = next(l for l in lines if l.startswith("2. "))
    assert step2.startswith("2. Run `sl orchestrator set human` first: the hook records a typed reply only after it. Show it in plain text, not AskUserQuestion")
