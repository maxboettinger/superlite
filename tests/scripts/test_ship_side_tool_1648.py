import sys
from test_backlog_ship import sh, ship, locked  # noqa: F401
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog  # noqa: E402
import batch_waits  # noqa: E402
import fleet_lead  # noqa: E402


def test_unset_ship_refuses(sh, capsys, monkeypatch):
    locked(sh, capsys)
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    rc, out = ship(capsys, "B1", "merge")
    assert rc == 3 and "no ship tool configured for ship" in out
    assert not any(len(c) > 1 and c[1] == "ship" for c in sh.calls)


def test_ship_uses_configured_tool(sh, capsys, monkeypatch):
    locked(sh, capsys)
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    sh.replies = {"acme ship": (0, "merged #201 as abc\n")}
    assert ship(capsys, "B1", "merge")[0] == 0
    assert any(c[:3] == ["acme", "ship", "-C"] for c in sh.calls)


def test_lead_rule_follows_tool(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    argv = fleet_lead.lead_argv("/p/sl", "opus")
    assert "Bash(acme ship *)" in argv
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    argv = fleet_lead.lead_argv("/p/sl", "opus")
    assert not any(a.startswith("Bash(") and " ship *)" in a and "backlog" not in a for a in argv)
    assert "Bash(/p/sl backlog ship *)" in argv


def test_slot_unset_skipped(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    monkeypatch.setattr(backlog.shutil, "which", lambda n: "/bin/" + n)
    assert "build slots" not in backlog.machine_line(tmp_path)


def test_slot_uses_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    seen = []
    monkeypatch.setattr(backlog.shutil, "which", lambda n: seen.append(n) or None)
    backlog.machine_line(tmp_path)
    assert seen == ["acme-slot"]


def test_wait_detection_follows_tool(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    assert batch_waits.ship_rx().search("acme ship -C x")
    assert not batch_waits.ship_rx().search("maxapp ship -C x")
    assert batch_waits.ship_rx().search("sl backlog ship B1 merge")


def test_merge_from_main_unset_no_subprocess(sh, capsys, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "")
    for argv in (("B1", "merge", "--from-main"), ("B1", "merge"), ("B1", "lock"), ("B1", "bump")):
        rc, out = ship(capsys, *argv)
        assert rc == 3 and "no ship tool configured for ship" in out
    assert sh.calls == [] and not sh.lock.exists()


def test_lead_kind_builds_ship_rx_once_per_call(monkeypatch):
    calls = []
    real = batch_waits.ship_rx
    monkeypatch.setattr(batch_waits, "ship_rx", lambda: calls.append(1) or real())
    blocks = [{"type": "tool_use", "name": "Bash", "input": {"command": f"echo {i}"}} for i in range(3)]
    batch_waits.lead_kind(blocks)
    assert len(calls) == 1
