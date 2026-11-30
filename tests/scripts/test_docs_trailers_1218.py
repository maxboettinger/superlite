"""#1218: the lead brief and docs name the one step that stores a run's attribution trailers."""
import sys
from pathlib import Path

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


SKILL = _read("skills/subagent-driven-development/SKILL.md")
TOOLS = _read("docs/tools.md")
COMMIT = _read("commands/commit.md")
FINISHING = _read("skills/finishing-a-development-branch/SKILL.md")


def _row(name):
    return next(line for line in TOOLS.splitlines() if line.startswith(f"| `{name}` |"))


def test_skill_under_cap():
    assert "`autocommit trailers --trailer`" in SKILL
    assert "--trailer" in SKILL
    assert len(SKILL) <= 13500


def test_brief_names_trailer_step():
    assert bb.FINISH_ORDER.startswith("Finish order (#1175): commit every task")
    assert "autocommit trailers --plan .superlite --trailer" in bb.FINISH_ORDER


def test_tools_rows():
    autocommit = _row("autocommit")
    assert "`trailers " in autocommit
    assert "#1218" in autocommit
    commit_task = _row("commit_task")
    assert "once Tn reports DONE" in commit_task
    assert "#1214" in commit_task


def test_commit_and_finishing_name_stored():
    assert "sl autocommit trailers --trailer" in COMMIT
    assert "sl autocommit trailers --trailer" in FINISHING
