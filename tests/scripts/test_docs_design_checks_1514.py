from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DATA_SHAPE = (
    "- **Data shape first.** Name the core types and the owner of each piece of state before the logic. "
    "States that exclude each other are one type, never flags that must stay in sync; "
    "outside data is parsed once at the boundary and trusted inside."
)
SHAPES = (
    "8. **Shapes:** no signature carries two flags that must stay in sync, and no loose shape "
    "(a dict, a tuple, a bare id string) is repeated across tasks where one named type would do."
)
PIN_HEADER = "`**Pin:** a, b` (refactor mode's pin files; lint `PIN:`, review packet section 0d)"
REVIEWER_CLAUSES = (
    "nothing extra was built (validation, options or compatibility code the contract does not name counts as extra)",
    "tests pinned to internals (they would fail on a change that keeps every observable result)",
    "a guard, retry or default that hides a state which should not exist (the finding sits where that state is produced)",
)


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_brainstorming_data_shape_first():
    text = _read("skills/brainstorming/SKILL.md")
    lines = text.splitlines()
    i = next(n for n, line in enumerate(lines) if line.startswith("- **Clear units.**"))
    assert lines[i + 1] == DATA_SHAPE
    assert text.count(DATA_SHAPE) == 1
    assert len(text) <= 10000


def test_writing_plans_shapes_item():
    text = _read("skills/writing-plans/SKILL.md")
    lines = text.splitlines()
    start = lines.index("## Self-review checklist")
    i = next(n for n in range(start, len(lines)) if lines[n].startswith("7. "))
    assert lines[i + 1] == SHAPES
    assert text.count(SHAPES) == 1
    header = next(line for line in lines if line.startswith("1. **Header**"))
    assert header.count(PIN_HEADER) == 1
    assert header.index(PIN_HEADER) > header.index("`**Read first:** a, b`")
    assert len(text.encode()) < 11960


def test_package_reviewer_clauses():
    text = _read("agents/package-reviewer.md")
    for clause in REVIEWER_CLAUSES:
        assert text.count(clause) == 1, clause
    assert text.index(REVIEWER_CLAUSES[2]) < text.index("and Review Focus risks")
    assert text.index(REVIEWER_CLAUSES[1]) < text.index(REVIEWER_CLAUSES[2])
