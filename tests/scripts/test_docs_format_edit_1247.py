"""#1247: SKILL.md's gate step and docs/tools.md name `sl format_edit`."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "subagent-driven-development" / "SKILL.md"
TOOLS = ROOT / "docs" / "tools.md"


def test_gate_brackets_the_format_run():
    (line,) = [ln for ln in SKILL.read_text(encoding="utf-8").split("\n") if ln.startswith("1. Gate:")]
    assert line.index('`"$SL" format_edit start`') < line.index("`format_edit restore`") < line.index("`commit_task Tn`")


def test_tools_row():
    lines = TOOLS.read_text(encoding="utf-8").split("\n")
    rows = [i for i, ln in enumerate(lines) if ln.startswith("| `format_edit` |")]
    assert len(rows) == 1
    assert lines[rows[0] - 1].startswith("| `render_edit` |")
    for part in ("format-edits.json", "`kept F (Tn)`", "`restored F`", "`removed F`",
                 "`left F: dirty before the format step`", "exit 1", "exit 2", "#1247"):
        assert part in lines[rows[0]], part


def test_sdd_cap_kept():
    assert len(SKILL.read_text(encoding="utf-8")) <= 13500
