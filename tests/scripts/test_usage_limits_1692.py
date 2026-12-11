"""usage_limits: parse a lead's limit stop text, keep the machine-wide reset file (#1692)."""
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import history  # noqa: E402
import usage_limits as ul  # noqa: E402

REF = 1796810400000  # Dec 09 10:00 UTC


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(time, "time", lambda: REF / 1000)


def test_report_quoting_a_limit_is_no_stop():
    assert ul.limit_until("Status: DONE\nYou've hit your limit, resets 2pm", REF, "UTC") is None


def test_long_text_is_no_stop():
    assert ul.limit_until("You've hit your limit " + "x" * 300, REF) is None


def test_bad_hour_falls_back():
    assert ul.limit_until("5-hour limit reached ∙ resets 25:00", REF, "UTC") == REF + ul.FALLBACK_MS


def test_corrupt_file_reads_empty():
    p = history.home() / "usage-limits.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{")
    assert ul.active(REF) == {}
    ul.mark("c3", REF + 1000)
    assert ul.active(REF) == {"c3": REF + 1000}


def test_basic():
    assert ul.limit_until("You've hit your 5-hour limit, resets 2:20pm", REF, "UTC") == 1796826000000


def test_not_a_limit():
    assert ul.limit_until("PONG", REF) is None
    assert ul.limit_until(None, 1) is None


def test_mark_active_expiry():
    ul.mark("c3", 1796826000000)
    assert ul.active(REF) == {"c3": 1796826000000}
    assert ul.active(1796826000001) == {}


def test_clock_and_status_line():
    assert ul.clock(1796826000000, "UTC") == "Dec 09 14:20"
    ul.mark("c3", 1796826000000)
    assert ul.status_line(REF, "UTC") == "accounts limited: c3 until Dec 09 14:20 (usage limit)"


def test_status_line_none():
    assert ul.status_line(0) is None


def test_next_day():
    assert ul.limit_until("5-hour limit reached ∙ resets 2pm", 1796828400000, "UTC") == 1796911200000


def test_zone_in_text_wins():
    t = "Claude usage limit reached. Your limit will reset at 3pm (Europe/Berlin)."
    assert ul.limit_until(t, REF, "UTC") == 1796824800000


def test_date_form():
    assert ul.limit_until("You've hit your weekly limit · resets Dec 10, 3am", REF, "UTC") == 1796871600000


def test_epoch_form():
    assert ul.limit_until("Claude AI usage limit reached|1796826000", REF) == 1796826000000


def test_no_reset_falls_back():
    assert ul.limit_until("You've hit your limit", REF) == REF + 3600000


def test_noon_midnight():
    assert ul.limit_until("You've hit your limit, resets 12pm", REF, "UTC") == REF + 2 * 3600000
    assert ul.limit_until("You've hit your limit, resets 12am", REF, "UTC") == REF + 14 * 3600000


def test_mark_drops_expired(monkeypatch):
    ul.mark("a", 10)
    ul.mark("b", 1796826000000)
    data = json.loads((history.home() / "usage-limits.json").read_text())
    assert set(data["accounts"]) == {"b"}


def test_github_api_rate_limit_is_no_stop():
    assert ul.limit_until("GitHub API rate limit reached", REF, "UTC") is None
    assert ul.limit_until("GitHub API rate limit reached, resets 2pm", REF, "UTC") is None
    assert ul.limit_until("5-hour limit reached ∙ resets 2pm", REF, "UTC") == 1796824800000
    assert ul.limit_until("Claude usage limit reached", REF, "UTC") == REF + ul.FALLBACK_MS


def test_mark_keeps_the_later_active_reset_and_replaces_an_expired_one():
    week = REF + 7 * 24 * 3600 * 1000
    ul.mark("a", week)
    ul.mark("a", REF + 3600 * 1000)
    assert ul.active() == {"a": week}
    ul.mark("b", 10)
    ul.mark("b", REF + 3600 * 1000)
    assert ul.active()["b"] == REF + 3600 * 1000
