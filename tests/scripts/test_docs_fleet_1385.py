"""#1385: the fleet docs name the remote-read limit, brief-only tools, research concerns and `fleet wait --pid`."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SDD_DIR = ROOT / "skills" / "subagent-driven-development"
DOC = (ROOT / "docs" / "fleet.md").read_text(encoding="utf-8")
SKILL = (SDD_DIR / "fleet.md").read_text(encoding="utf-8")

REMOTE = "Remote systems (#1385): research workers and checkers cannot read a remote system: they have no ssh, and a query to another host or a remote data store is refused (a refusal shows only in the report after the turn). The coordinator gathers that data itself and puts it, or a local file holding it, into the brief. For a research or checker brief that asks to run ssh or names a remote host, `fleet brief check`, `fleet spawn --brief` and `fleet send --brief` print `warning: the brief asks for a remote read ('<match>') but a <role> worker cannot read a remote system ...` on stderr; the brief still goes out. An ssh asks for a run in an `ssh://` URL, as the first word of a backticked command or a shell fence line, after run, use, using, via, over, through, with, execute, invoke, then, after, please or first, before into, to or onto, before a host-shaped word (`user@host`, a word holding a digit or a dot, a `<placeholder>` or an option), and at the start of a line or sentence before a word that does not end in a colon. An ssh in a list (`web, ssh, git/gh`), an ssh before a noun such as output, session, key, log or command (`the ssh output`, `SSH output was truncated`) and a negated one (`no ssh`, `do not use ssh`) print nothing (#1677)."
TOOLS = "Tools of a brief-only worker (#1385): an implementer, fixer, package-reviewer or checker started with `--brief` has every tool its Claude Code session offers except its agent file's `disallowedTools` and the deny list above (AskUserQuestion, git checkout, restore and stash); research, writer and final-reviewer have only the tools listed in the table. Never rely on the Skill tool or on a skill loaded by name: a fleet pane at 1.7.21 had none (#1385). Paste the rules the worker needs from the skill into the brief."
CONCERNS = "A research report's JSON carries a `concerns` list (one line per concern or unchecked claim); a research report with DONE_WITH_CONCERNS and no concern adds `Wn <label> DONE_WITH_CONCERNS without concerns: read <report .md>` after its wait line: read that report (#1385)."
PID = '`fleet wait --pid N` (repeatable) waits for a process this session started in the background, such as a test run wrapped in a lock command: `pid N exited (exit code unknown: fleet wait is not its parent; read its output)` when it ends, `pid:N` in BUSY and TIMEOUT; with `--wave` an exited pid counts as finished. A reused pid keeps the wait open until TIMEOUT. A lead waits for such a run this way, never with a shell loop or `caffeinate -w` (#1385).'
SDD = '`--pid N` (repeatable) joins a background process such as a lock-wrapped test run: `pid N exited (exit code unknown ...)`, `pid:N` in BUSY and TIMEOUT (#1385).'
BULLET = '- `Wn <label> DONE_WITH_CONCERNS without concerns: read <report .md>`: a research report with no concern lines; read the report once (#1385).'


def test_remote_paragraph():
    ps = DOC.split("\n\n")
    i = next(k for k, p in enumerate(ps) if p.startswith("Research worker limits:"))
    assert ps[i + 1] == REMOTE and DOC.count(REMOTE) == 1


def test_brief_only_tools():
    ps = DOC.split("\n\n")
    assert ps[ps.index(REMOTE) + 1] == TOOLS and DOC.count(TOOLS) == 1


def test_research_concerns_doc():
    assert DOC.count(CONCERNS) == 1 and SKILL.count(BULLET) == 1


def test_wait_pid_doc():
    assert DOC.count(PID) == 1 and SKILL.count(SDD) == 1


@pytest.mark.parametrize("script,message", [
    ("../../../src/superlite/fleet/roles.py", "cannot read a remote system (no ssh;"),
    ("../../../src/superlite/fleet/io.py", "DONE_WITH_CONCERNS without concerns: read"),
    ("../../../src/superlite/fleet/io.py", "exit code unknown: fleet wait is not its parent")])
def test_quoted_messages_exist(script, message):
    assert message in (SDD_DIR / "scripts" / script).read_text(encoding="utf-8")


def test_research_commands_name_prose_runs_and_the_implementer():
    para = next(p for p in DOC.split("\n\n") if p.startswith("Research commands (#1610):"))
    assert "(`with python3 ctxscan.py <files>`)" in para and "`sl fleet spawn --role implementer --brief <file>`" in para
