"""#1202: SDD SKILL.md names grant-time registration and run_tests --record."""
from pathlib import Path

SKILL = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "SKILL.md"


def _text() -> str:
    return SKILL.read_text(encoding="utf-8")


def test_step4_registers_grant_at_grant_time():
    line = next(l for l in _text().splitlines() if l.startswith("4. "))
    for needle in ("commit_task Tn --claim F --ruling", "run_tests --task Tn --also F", "at base"):
        assert needle in line


def test_batching_names_record():
    text = _text()
    section = text.split("## Coordinator batching", 1)[1].split("\n## ", 1)[0]
    assert "run_tests --task Tn --record" in section
    assert "snapshot references" in section


def test_skill_within_cap():
    assert len(_text()) <= 13500


def test_pinned_batching_bullet_kept():
    assert "- Every test run is `run_tests ... --background`; wait in Final review 2 and 5." in _text()
