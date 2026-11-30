# tests/scripts/test_contributor_claude_md_1253.py
"""#1253: the contributor CLAUDE.md lives at .claude/CLAUDE.md; a root CLAUDE.md fails `claude plugin validate --strict .`."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_no_root_claude_md():
    assert not (ROOT / "CLAUDE.md").exists()


def test_contributor_claude_md_in_dot_claude():
    text = (ROOT / ".claude" / "CLAUDE.md").read_text()
    assert "Read and follow [AGENTS.md](../AGENTS.md) before doing anything in this repository." in text
    assert (ROOT / ".claude" / "../AGENTS.md").resolve() == (ROOT / "AGENTS.md").resolve()
    assert (ROOT / "AGENTS.md").is_file()


def test_agents_md_names_the_location():
    text = (ROOT / "AGENTS.md").read_text()
    assert ("- The contributor `CLAUDE.md` lives at `.claude/CLAUDE.md`, never at the repository root: the root is also the "
            "plugin root, and `claude plugin validate --strict .` (which `sl release` runs before its golden batches) fails "
            "on a root `CLAUDE.md` (#1253).") in text
