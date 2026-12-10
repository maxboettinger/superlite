"""#1692: choose_account skips usage-limited accounts, status_lines shows a paused batch, backlog status prints the limited accounts."""
import argparse
import sys
import time
import pytest
from backlog_fixtures import batch as b
from test_fleet import world  # noqa: F401
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog  # noqa: E402
import backlog_state as bs  # noqa: E402
from superlite.backlog import base as _backlog_base  # noqa: E402
import fleet  # noqa: E402
import fleet_placement as fp  # noqa: E402
import usage_limits as ul  # noqa: E402

UNTIL = 1796826000000


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))


def now():
    return int(time.time() * 1000)


def test_choose_account_skips_limited(world, capsys):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    assert fleet.choose_account(world.sd, "sonnet", {})[0] == "claude3"  # usage prefers it
    capsys.readouterr()
    ul.mark("claude3", now() + 3600000)
    assert fleet.choose_account(world.sd, "sonnet", {})[0] == "claude1"
    assert "accounts limited: claude3 until" in capsys.readouterr().err


def test_expired_limit_counts_again(world, capsys):
    fleet.main(["on", "--accounts", "claude3"])
    capsys.readouterr()
    ul.mark("claude3", now() - 1000)
    assert fleet.choose_account(world.sd, "sonnet", {})[0] == "claude3"
    assert "accounts limited" not in capsys.readouterr().err


def test_all_limited_blocks(world, capsys):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    ul.mark("claude1", now() + 3600000)
    ul.mark("claude3", now() + 3600000)
    capsys.readouterr()
    with pytest.raises(SystemExit) as e:
        fleet.choose_account(world.sd, "sonnet", {})
    assert e.value.code == 3
    assert "BLOCKED: no account with headroom" in capsys.readouterr().out


def row(d):
    return next(x for x in bs.status_lines(d) if x.startswith("B1 |"))


def test_status_lines_show_paused_batch():
    d = {"batches": [b("B1", ["a.py"], "running", limited_until=UNTIL, limited_account="c3")], "skipped": [], "outside": []}
    assert row(d).endswith("| paused: usage limit of c3 until " + ul.clock(UNTIL))
    del d["batches"][0]["limited_account"]
    assert row(d).endswith("| paused: usage limit of its account until " + ul.clock(UNTIL))


def test_status_lines_running_unpaused_unchanged():
    d = {"batches": [b("B1", ["a.py"], "running")], "skipped": [], "outside": []}
    assert "paused" not in row(d)
    assert row(d).endswith("| " + bs._lead_hint(d["batches"][0], None))


def test_backlog_status_prints_limited_accounts(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(_backlog_base, "_root", lambda: tmp_path)
    monkeypatch.setattr(backlog, "refresh_open", lambda r, failed=None: {})
    monkeypatch.setattr(backlog, "machine_line", lambda r: "machine: x")
    monkeypatch.setattr(bs, "load", lambda p: {"batches": [{"id": "B0", "state": "running"}]})
    monkeypatch.setattr(bs, "status_lines", lambda d, all_=False, sd=None: ["B0 row"])
    assert backlog.cmd_status(argparse.Namespace(all=False)) == 0
    assert "accounts limited" not in capsys.readouterr().out
    ul.mark("c3", now() + 3600000)
    assert backlog.cmd_status(argparse.Namespace(all=False)) == 0
    out = capsys.readouterr().out.splitlines()
    assert ul.status_line() in out and out.index("B0 row") < out.index(ul.status_line())


def test_limit_of_profile_name_drops_aliased_entry(world, capsys):
    fleet.main(["on", "--accounts", "/u/.claude-account3,claude1"])
    capsys.readouterr()
    assert fleet.choose_account(world.sd, "sonnet", {})[0] == ".claude-account3"
    ul.mark("claude3", now() + 3600000)
    assert fleet.choose_account(world.sd, "sonnet", {})[0] == "claude1"
    assert "accounts limited: claude3 until" in capsys.readouterr().err


def test_placement_listing_ends_with_limited_accounts(world, monkeypatch, capsys):
    monkeypatch.setattr(fp, "room", lambda sd, **k: {"local": {"state": "ready", "room": 12}})
    fleet.main(["on"])
    capsys.readouterr()
    assert fleet.main(["placement"]) == 0
    assert "accounts limited" not in capsys.readouterr().out
    ul.mark("claude3", now() + 3600000)
    assert fleet.main(["placement"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == ul.status_line() and out[-2].startswith("local: ready room 12")
    later = now() + 7200000  # two hours pass: the deadline is behind us
    monkeypatch.setattr(ul, "_now", lambda: later)
    assert fleet.main(["placement"]) == 0
    assert "accounts limited" not in capsys.readouterr().out
