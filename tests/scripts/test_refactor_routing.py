"""#1514: /superlite:refactor loads brainstorming first and pins the behaviour; an eval case guards the routing."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REFACTOR = (ROOT / "commands" / "refactor.md").read_text(encoding="utf-8")
CASE = ROOT / "evals" / "refactor-routing"


def test_refactor_command_loads_brainstorming_first():
    steps = [ln for ln in REFACTOR.splitlines() if ln.startswith("- ")]
    assert len(steps) == 4
    assert steps[0].startswith("- First, before you read code or ask anything, load `superlite:brainstorming`")
    assert "orchestrator choice" in steps[0]
    assert REFACTOR.index("superlite:brainstorming") < REFACTOR.index("Read before designing")
    assert "Ask the orchestrator choice" not in REFACTOR


def test_refactor_scope_rules_name_the_pin():
    for s in ("**Pin:** a, b", "PIN:", "Ruling: pin <file> - <why>", "Subtract first", "no compatibility layer"):
        assert s in REFACTOR, s


def test_start_names_refactor():
    start = (ROOT / "commands" / "start.md").read_text(encoding="utf-8")
    assert "regular|mvp|feature|refactor|debug" in start
    assert "- Refactor: same as `/superlite:refactor`." in start


def test_refactor_eval_case():
    assert sorted(p.name for p in (CASE / "graders").glob("*.md")) == ["skill-fired.md"]
    g = (CASE / "graders" / "skill-fired.md").read_text(encoding="utf-8")
    for s in ("type: tool_used", "tool: Skill", "brainstorming", "arm: with-only"):
        assert s in g, s
    prompt = (CASE / "prompt.md").read_text(encoding="utf-8")
    assert prompt.startswith("/superlite:refactor ") and "orchestrator" not in prompt.lower()
