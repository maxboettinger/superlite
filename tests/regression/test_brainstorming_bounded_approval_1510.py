"""#1510: the brainstorming Bounded step names the human orchestrator's review plan and typed approve."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "brainstorming" / "SKILL.md"
REVIEW = ROOT / "skills" / "writing-plans" / "review-plan.md"


def _bounded() -> str:
    return next(l for l in SKILL.read_text(encoding="utf-8").splitlines() if l.startswith("**Bounded:**"))


def test_bounded_is_one_sequence():
    line = _bounded()
    assert line.startswith("**Bounded:** run `<skill-dir>/../subagent-driven-development/scripts/sl worktree ensure <topic>` and work in the folder it prints. AI orchestrator: present the design in chat. ")
    assert line.count("worktree ensure") == 1
    assert "Human orchestrator: once step 2's `set human` ran (the hook records no reply before it), write the one-page review plan there and ask as step 3 says, up to `approve --review`." in line
    assert "Then implement with `superlite:test-driven-development`; no machine plan." in line
    assert "stop until the user says yes" not in line


def test_review_plan_sets_human_only_when_unset():
    lines = REVIEW.read_text(encoding="utf-8").splitlines()
    step2 = next(l for l in lines if l.startswith("2. "))
    assert step2.startswith("2. When `sl orchestrator status` does not say human, run `sl orchestrator set human` first: the hook records a typed reply only after it. Show it in plain text, not AskUserQuestion")
