"""#1864: an account whose claude-profile billing says its access ended (`ended`, or `ends` dated today or earlier) is
skipped as `billing: access ended <date>`; the stored reading keeps billing and a fallback keeps the live billing."""
import json
from datetime import date

import pytest
from test_accounts import acc
from test_fleet import world  # noqa: F401
from test_fleet_usage_unknown_917 import usage  # noqa: F401
import fleet

ac = fleet.ac
D = date(2026, 12, 10)
ALLOWED = ["claude1", "claude3"]
ENDS_TODAY = {"state": "ends", "date": "2026-12-10"}


def billed(billing, name="claude3", n=3, **limits):
    a = acc(name, n, **limits)
    a["billing"] = billing
    return a


def pair(billing3=ENDS_TODAY):
    return {"accounts": [billed(billing3, weekly_all=3),
                         billed({"state": "renews", "date": "2026-12-20"}, "claude1", 1, weekly_all=65)]}


@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr(ac, "_today", lambda: D)


@pytest.fixture
def store_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    monkeypatch.setattr(ac, "read_listing", lambda env=None: {"accounts": []})


@pytest.mark.parametrize("billing,want", [
    ({"state": "ends", "date": "2026-12-10"}, "2026-12-10"),
    ({"state": "ends", "date": "2026-12-09"}, "2026-12-09"),
    ({"state": "ended", "date": "2026-12-01"}, "2026-12-01"),
    ({"state": "ended"}, "?"),
    ({"state": "ends", "date": "2026-12-11"}, None),
    ({"state": "renews", "date": "2026-12-10"}, None),
])
def test_access_ended_examples(billing, want):
    assert ac.access_ended({"billing": billing}, today=D) == want


@pytest.mark.parametrize("a", [
    {}, {"billing": None}, {"billing": "ends"}, {"billing": {"state": "ends"}},
    {"billing": {"state": "ends", "date": "soon"}}, {"billing": {"state": "ends", "date": 20261210}},
    {"billing": {"state": "ENDS", "date": "2026-12-01"}},
])
def test_access_ended_malformed_is_none(a):
    assert ac.access_ended(a, today=D) is None


def test_today_default(today):
    assert ac.access_ended({"billing": ENDS_TODAY}) == "2026-12-10"


def test_today_is_the_local_date():
    before = date.today()
    got = ac._today()
    assert before <= got <= date.today()


def test_pick_skips_ended_access_and_names_it(today):
    u = pair()
    assert ac.pick_account(u, ALLOWED) == "claude1"
    assert ac.reasons(u, ALLOWED) == ["claude3: billing: access ended 2026-12-10"]
    assert ac.skip_line(u, ALLOWED) == "accounts skipped: claude3 (billing: access ended 2026-12-10)"
    assert ac.pick_account(u, ["claude3"]) is None


def test_future_end_still_picked(today):
    assert ac.pick_account(pair({"state": "ends", "date": "2026-12-11"}), ALLOWED) == "claude3"


def test_billing_reason_before_others(today):
    unreadable = billed({"state": "ended", "date": "2026-12-01"})
    unreadable["error"] = "usage endpoint unavailable"
    signed_out = billed(ENDS_TODAY)
    signed_out.update(signed_out=True, error="not signed in")
    full = billed({"state": "ends", "date": "2026-12-09"}, weekly_all=100)
    assert ac._skip(unreadable) == "billing: access ended 2026-12-01"
    assert ac._skip(signed_out) == "billing: access ended 2026-12-10"
    assert ac._skip(full) == "billing: access ended 2026-12-09"


def test_sl_accounts_prints_billing_skip(today, monkeypatch, capsys):
    monkeypatch.setattr(ac, "read_usage", lambda env=None: pair())
    assert ac.main([]) == 0
    assert capsys.readouterr().out.splitlines() == ["claude3 skip billing: access ended 2026-12-10",
                                                    "claude1 ok 5h=0% weekly=65%"]


def test_stored_reading_keeps_billing(store_home, today):
    live = billed(ENDS_TODAY, weekly_all=3)
    live.update(email="a@b.c", plan="Ultra")
    ac.with_fallback({"accounts": [live]})
    stored = json.loads(ac._store().read_text())["claude3"]["account"]
    assert stored["billing"] == ENDS_TODAY and "email" not in stored and "plan" not in stored
    (rebuilt,) = ac.with_fallback(None)["accounts"]
    assert rebuilt["billing"] == ENDS_TODAY
    assert ac._skip(rebuilt) == "billing: access ended 2026-12-10"


@pytest.mark.parametrize("live,want", [
    ({"state": "ended", "date": "2026-12-10"}, {"state": "ended", "date": "2026-12-10"}),
    (None, {"state": "renews", "date": "2026-12-20"}),
])
def test_fallback_keeps_live_billing(store_home, live, want):
    ac.with_fallback({"accounts": [billed({"state": "renews", "date": "2026-12-20"}, weekly_all=3)]})
    failed = billed(live)
    failed.update(error="usage endpoint unavailable", limits=[])
    (got,) = ac.with_fallback({"accounts": [failed]})["accounts"]
    assert got["stale_s"] is not None and got["billing"] == want


def test_spawn_skips_ended_account(world, usage, today, capsys):  # noqa: F811
    usage["report"] = {"accounts": [billed(ENDS_TODAY, "claude1", 1, weekly_all=5), acc("claude3", 3, weekly_all=50)]}
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude3"
    assert "accounts skipped: claude1 (billing: access ended 2026-12-10)" in capsys.readouterr().err
