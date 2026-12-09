"""#1613: brainstorming SKILL.md had no room under its 10000-character cap; passages stated twice are cut, their rules keep a home."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "skills" / "brainstorming"
BRAIN = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
SDD = (ROOT / "skills" / "subagent-driven-development" / "SKILL.md").read_text(encoding="utf-8")
REVIEW = (ROOT / "skills" / "writing-plans" / "review-plan.md").read_text(encoding="utf-8")
GATE = (ROOT / "skills" / "subagent-driven-development" / "scripts" / "graphify_gate.py").read_text(encoding="utf-8")
CAP_TEST = (ROOT / "tests" / "scripts" / "test_coverage_docs.py").read_text(encoding="utf-8")
CUT = (
    "Who orchestrates is chosen first",
    "and restate your understanding in the design",
    "task-graph format for the orchestrator, never shown for approval",
    "there is no review plan and no approval; questions follow step 2",
    "Install Graphify only if `SUPERLITE_ALLOW_INSTALL=graphify` is set.",
    "(architectural: the doc and all later work go in that worktree, step 4)",
)
OVERFLOW = ("coverage.md", "../writing-plans/review-plan.md", "../subagent-driven-development/orchestrator.md")


def test_passages_stated_twice_are_cut():
    for passage in CUT:
        assert passage not in BRAIN, passage


def test_cut_rules_keep_their_home():
    step2 = BRAIN.split("## 2. Explore and ask, once")[1].split("## 3. Design")[0]
    assert "`sl orchestrator set human|ai`" in step2
    assert "After the first dispatch the AI orchestrator does not ask." in step2
    assert "Write your understanding (user's words apart from your assumptions)" in BRAIN
    assert "destructive" in SDD and "(merge, push, publish)" in SDD
    assert "machine plan" in REVIEW and "from the approved review plan" in REVIEW
    assert "SUPERLITE_ALLOW_INSTALL" in GATE and "`needs_install` and `allowed`" in SDD
    ai = BRAIN.split("## AI orchestrator")[1].split("## Red flags")[0]
    assert "Unattended (" in ai and "skip step 2's questions." in ai
    assert "Then build as step 4 says, `sl worktree ensure <topic>` first." in ai
    arch = BRAIN.split("**Architectural:**")[1].split("## AI orchestrator")[0]
    assert "never into the shared main checkout" in arch
    assert "invoke `superlite:subagent-driven-development` once" in arch
    assert "write the machine plan from it with `superlite:writing-plans`." in arch


def test_cap_failure_names_the_overflow_files():
    assert "len(BRAINSTORM) <= 10000, OVERFLOW" in CAP_TEST
    for name in OVERFLOW:
        assert name in CAP_TEST, name
        assert (SKILL_DIR / name).resolve().is_file(), name
