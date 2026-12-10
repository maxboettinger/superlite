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


def test_row_names_stop_pause_resume_and_park():
    row = next(line for line in _lines() if line.startswith(ROW))
    for part in ("at most 240 characters", "holds no Status line",
                 "paused: lead Wn hit the usage limit of account <account>; resumes after <time>",
                 "`of its account (account unknown)`", "a known account's reset goes into `~/.superlite/usage-limits.json`",
                 "or 1 h after the stop when it names no usable reset time", "at least 60 s after the reset",
                 "resumed: usage limit of <account> reset at <time>",
                 "`of its account` when the account is unknown",
                 "usage limit reset: resume not delivered to the lead"):
        assert part in row, part


def test_row_messages_and_times_match_the_code():
    run = (SCRIPTS / "../../../src/superlite/backlog/run.py").read_text(encoding="utf-8")
    limits = (SCRIPTS / "../../../src/superlite/core/usage_limits.py").read_text(encoding="utf-8")
    for part in ("paused: lead {b['lead']} hit the usage limit of {who}; resumes after",
                 '"its account (account unknown)"', "resumed: usage limit of {acct or 'its account'} reset at",
                 "usage limit reset: resume not delivered to the lead", "RESUME_MS = 60000", "now < until + RESUME_MS"):
        assert part in run, part
    for part in ("FALLBACK_MS: int = 3600000", "fallback = ref_ms + FALLBACK_MS", "TEXT_MAX = 240", '"usage-limits.json"'):
        assert part in limits, part


def test_escalation_paragraph_names_the_limit_stop():
    text = FLEET.read_text(encoding="utf-8")
    assert "A lead that stops on a usage limit with no Status line gets no re-prompt and no park." in text
    assert "the row `Lead stops on a usage limit` below has the details (#1692)." in text
