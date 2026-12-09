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
    assert "Human orchestrator: once step 2's `set human` ran (the hook records no reply before it), write the one-page review plan there and ask as Architectural step 3 says, up to `approve --review`." in line
    assert "Then implement with `superlite:test-driven-development`; no machine plan." in line
    assert "stop until the user says yes" not in line


def test_approval_stops_are_scoped_to_the_human():
    text = SKILL.read_text(encoding="utf-8")
    assert "short design, one human approval." in text
    assert "| A human's approval is the gate. Present, then stop. |" in text
    assert "Bounded gets a short design and a yes" not in text


def test_review_plan_names_set_human_in_the_launch_checkout():
    lines = REVIEW.read_text(encoding="utf-8").splitlines()
    step2 = next(l for l in lines if l.startswith("2. "))
    assert step2.startswith("2. The hook records a typed reply only after `sl orchestrator set human` (brainstorming step 2 runs it in the launch checkout, before `worktree ensure`). Show it in plain text, not AskUserQuestion")
    assert "sl orchestrator status" not in step2
