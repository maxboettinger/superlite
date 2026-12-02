from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
USING = (ROOT / "skills" / "using-superlite" / "SKILL.md").read_text(encoding="utf-8")
BRAIN = (ROOT / "skills" / "brainstorming" / "SKILL.md").read_text(encoding="utf-8")
PACKET = "sl plan_tools packet --inline --spec .superlite/design.md --base <start-sha>"


def test_root_skill_names_inline_review():
    assert "Non-trivial, inline too: fresh `superlite:final-reviewer` last." in USING
    assert len(USING) < 1500


def test_bounded_path_names_review_and_packet():
    bounded = next(l for l in BRAIN.splitlines() if l.startswith("**Bounded:**"))
    assert "fresh `superlite:final-reviewer`" in bounded
    assert PACKET in bounded
    assert ".superlite/design.md" in bounded
    assert len(BRAIN) <= 10000
