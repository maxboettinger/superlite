"""#1175: SKILL.md and docs/tools.md state one closing order: finish commits its archives."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = (ROOT / "skills" / "subagent-driven-development" / "SKILL.md").read_text(encoding="utf-8")
TOOLS = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
FINAL = SKILL.split("## Final review", 1)[1].split("## Measure and budget", 1)[0]
FREEZE = SKILL.split("## Freeze, rulings, finish", 1)[1].split("\n## ", 1)[0]


def test_skill_final_review_2_needs_committed_tree():
    step2 = next(line for line in FINAL.splitlines() if line.startswith("2. "))
    assert "clean committed tree" in step2
    assert "autocommit apply" in step2 and "autocommit off" in step2
    assert "a run that ships" in step2


def test_skill_freeze_states_order():
    assert "--trailer" in FREEZE
    assert "commits the archives" in FREEZE
    assert "`stamp:`" in FREEZE
    assert "commit nothing after" in FREEZE
    assert "never report DONE with uncommitted work" in FREEZE


def test_tools_finish_row_names_commit():
    row = next(line for line in TOOLS.splitlines() if line.startswith("| `finish` |"))
    for needle in ("committed <sha>", "stamp:", "--trailer", "#1175", "ci_docs_only", "#1588"):
        assert needle in row
    assert "commit them with the branch: they outlive" not in row


RESTORED = (
    "`status`, `path` reserved",
    "never critical-path",
    "never overridden",
    "tie: least `context_k`",
    "hidden checkpoints",
    "`sl autocommit on`: real",
    "incident (`fixing.md`)",
    "refuse before (`orchestrator.md`)",
    "off the default branch",
)


def test_skill_keeps_guidance_unrelated_to_1175():
    missing = [p for p in RESTORED if p not in SKILL]
    assert not missing, missing
