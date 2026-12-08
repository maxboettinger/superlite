"""#1533: the URL scheme matches in any letter case, so `HTTPS://user:pass@host` loses its password too."""
from __future__ import annotations

import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import feedback  # noqa: E402


def test_url_userinfo_any_case():
    assert feedback.has_secret("git clone HTTPS://bob:hunter22@example.com/r") is True
    assert feedback.has_secret("Postgres://a:b@h") is True
    assert feedback.scrub("see HTTPS://bob:hunter22@example.com/r") == "see HTTPS://<secret>@example.com/r"
