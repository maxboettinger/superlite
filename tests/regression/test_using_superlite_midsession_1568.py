from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
USING = (ROOT / "skills" / "using-superlite" / "SKILL.md").read_text(encoding="utf-8")
FIRST = "No mode, non-trivial build: `/superlite:start` before any tool.\n"
MID = "Bounded, inline too; a session turning into one: before its first edit.\n"


def test_start_line_covers_bounded_inline_and_mid_session_1568():
    assert FIRST + MID in USING


def test_cut_rules_live_in_their_files_1568():
    assert "**Orchestrator**: human (approves plan first) or AI" in USING
    assert "**2+ tasks: `subagent-driven-development`,** inline only if small (one task, few files; say so)." in USING
    wp = (ROOT / "skills" / "writing-plans" / "SKILL.md").read_text(encoding="utf-8")
    assert "Any build with 2+ tasks runs through `superlite:subagent-driven-development`: load it before writing the plan." in wp
    orch = (ROOT / "skills" / "subagent-driven-development" / "orchestrator.md").read_text(encoding="utf-8")
    assert "in the same `AskUserQuestion` call as brainstorming's other open questions" in orch
