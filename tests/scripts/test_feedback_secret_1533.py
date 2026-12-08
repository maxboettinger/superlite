"""#1533: a URL's userinfo password is scrubbed, and `has_secret` flags a credential while it passes paths and e-mail addresses."""
from __future__ import annotations

import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import feedback  # noqa: E402


def test_has_secret_true():
    assert feedback.has_secret("curl -H 'Authorization: Bearer abcdefgh12345678' https://x") is True
    assert feedback.has_secret("git clone https://bob:hunter22@example.com/r.git") is True
    assert feedback.has_secret("GITHUB_TOKEN=abc123def456 gh pr list") is True
    assert feedback.has_secret("echo ghp_abcdefghij1234567890") is True
    assert feedback.has_secret("postgres://admin:s3cr3t@db.local:5432/x") is True


def test_has_secret_false_on_paths_and_mail():
    assert feedback.has_secret("ls /Users/someone/project") is False
    assert feedback.has_secret("cat /home/u/notes.txt") is False
    assert feedback.has_secret("mail bob@example.com") is False
    assert feedback.has_secret("git push origin main") is False
    assert feedback.has_secret("export TOKEN=$OTHER") is False
    assert feedback.has_secret("https://example.com/a:b") is False


def test_scrub_url_userinfo():
    assert feedback.scrub("see https://bob:hunter22@example.com/r") == "see https://<secret>@example.com/r"


def test_scrub_order():
    assert feedback.SCRUB[0][0].pattern.startswith("[A-Za-z]:")
    assert feedback.SCRUB[0][1] == "~"
    assert feedback.SCRUB[1][0].pattern.startswith("/(?:Users|home)")
    assert feedback.SCRUB[1][1] == "~"
    assert "://" in feedback.SCRUB[-2][0].pattern
    assert feedback.SCRUB[-2][1] == r"\1<secret>@"
    assert feedback.SCRUB[-1][1] == "<email>"
