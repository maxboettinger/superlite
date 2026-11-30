"""#1178: docs/tools.md names sl mutate and the run_tests mutation tree; agents/package-reviewer.md names the same two commands."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
REVIEWER = (ROOT / "agents" / "package-reviewer.md").read_text(encoding="utf-8")
MUTATE = "| `mutate` (#1178) |"
RUN_TESTS = "| `run_tests` mutation tree (#1178) |"


def mutate_row():
    rows = [i for i, line in enumerate(TOOLS) if line.startswith(MUTATE)]
    assert len(rows) == 1, rows
    return rows[0]


def test_mutate_rows_follow_trees():
    i = mutate_row()
    assert TOOLS[i - 1].startswith("| `trees` |")
    assert TOOLS[i + 1].startswith(RUN_TESTS)
    for line in (TOOLS[i], TOOLS[i + 1]):
        assert line.endswith(" |") and line.count(" | ") == 1, line


def test_mutate_row_names_both_commands():
    line = TOOLS[mutate_row()]
    assert "mutate start <sha> --name NAME [--copy PATH ...]" in line
    assert "mutate end NAME" in line


def test_reviewer_rule_names_sl_mutate():
    assert "<abs sl> mutate start <sha> --name NAME --copy PATH" in REVIEWER
    assert "<abs sl> mutate end NAME" in REVIEWER
    assert not any("git worktree add --detach .superlite/mutate" in line for line in REVIEWER.splitlines())
