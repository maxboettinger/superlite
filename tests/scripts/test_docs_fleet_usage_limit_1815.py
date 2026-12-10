"""#1815: docs/fleet.md names a lead that stops on a usage limit (#1692)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLEET = ROOT / "docs" / "fleet.md"
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
ROW = "| Lead stops on a usage limit |"


def _lines():
    return FLEET.read_text(encoding="utf-8").splitlines()


def test_row_follows_the_no_status_row():
    lines = _lines()
    i = next(n for n, line in enumerate(lines) if line.startswith("| Lead stops without a status |"))
    assert lines[i + 1].startswith(ROW)


def test_row_names_pause_resume_and_park():
    row = next(line for line in _lines() if line.startswith(ROW))
    for part in ("paused: lead Wn hit the usage limit of account <account>; resumes after <time>",
                 "`~/.superlite/usage-limits.json`", "60 s after the reset", "1 h after the stop",
                 "resumed: usage limit of <account> reset at <time>",
                 "usage limit reset: resume not delivered to the lead"):
        assert part in row, part


def test_row_messages_and_times_match_the_code():
    run = (SCRIPTS / "backlog_run.py").read_text(encoding="utf-8")
    limits = (SCRIPTS / "usage_limits.py").read_text(encoding="utf-8")
    for part in ("paused: lead {b['lead']} hit the usage limit of {who}; resumes after",
                 "resumed: usage limit of {acct or 'its account'} reset at",
                 "usage limit reset: resume not delivered to the lead", "RESUME_MS = 60000"):
        assert part in run, part
    assert "FALLBACK_MS: int = 3600000" in limits and '"usage-limits.json"' in limits


def test_escalation_paragraph_names_the_limit_stop():
    text = FLEET.read_text(encoding="utf-8")
    assert "A lead whose stop text starts with a Claude usage-limit phrase gets no re-prompt and no park." in text
