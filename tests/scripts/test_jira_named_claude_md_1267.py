"""#1267: backlog.jira_named reads .claude/CLAUDE.md too, and the plain-plan refusal names the file that names Jira."""
import pytest

from test_backlog_cli import bk, cli, load, bl  # noqa: F401  bk is the CLI fixture


def no_source(f):
    return (f'BLOCKED: no backlog source remembered and {f} names Jira; run sl backlog plan --jql "<query>" '
            'for Jira issues or --github for GitHub issues (--issues pins single issues); a plain plan then reuses the choice')


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)


def dot_claude(root, text):
    (root / ".claude").mkdir(exist_ok=True)
    (root / ".claude" / "CLAUDE.md").write_text(text)


def test_dot_claude_claude_md_refuses_and_names_it(bk, capsys):
    dot_claude(bk.root, "Tracker: Jira project PIX")
    assert cli(capsys, "plan") == (2, no_source(".claude/CLAUDE.md") + "\n")
    assert bk.gh == []
    assert cli(capsys, "plan", "--github")[0] == 0 and load(bk).get("source") == {"tracker": "github"}
    assert cli(capsys, "plan", "--reset")[0] == 0


def test_dot_claude_word_inside_name_plans(bk, capsys):
    dot_claude(bk.root, "see jirafy.py")
    assert cli(capsys, "plan")[0] == 0


@pytest.mark.parametrize("files, named", [
    (("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md"), "AGENTS.md"),
    (("CLAUDE.md", ".claude/CLAUDE.md"), "CLAUDE.md"),
    ((".claude/CLAUDE.md",), ".claude/CLAUDE.md"),
    (("AGENTS.md",), "AGENTS.md"),
])
def test_jira_named_returns_first_file(tmp_path, files, named):
    (tmp_path / ".claude").mkdir()
    for f in files:
        (tmp_path / f).write_text("we use JIRA")
    assert bl.jira_named(tmp_path) == named


def test_jira_named_none(tmp_path):
    assert bl.jira_named(tmp_path) is None
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "CLAUDE.md").mkdir()  # a directory: unreadable, never a match
    (tmp_path / "AGENTS.md").write_text("no tracker named here")
    assert bl.jira_named(tmp_path) is None


def test_remembered_source_names_the_file(tmp_path):
    dot_claude(tmp_path, "jira")
    assert bl.remembered_source(None, tmp_path) == (None, None, no_source(".claude/CLAUDE.md"))
    assert bl.remembered_source({"tracker": "github"}, tmp_path) == (None, None, None)
