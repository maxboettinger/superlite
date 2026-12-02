from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAIN = (ROOT / "skills/subagent-driven-development/backlog-main.md").read_text().splitlines()
TOOLS = (ROOT / "docs/tools.md").read_text().splitlines()
RUN = (ROOT / "skills/subagent-driven-development/scripts/backlog_run.py").read_text()


def item(n):
    return next(x for x in MAIN if x.startswith(f"{n}. "))


def test_main_rules_name_the_run_loop():
    five = item(5)
    for s in ("While no batch is running and a startable batch only lacks a free slot (any cap, #1365), `run` does not end",
              "`B is planned; sl backlog start B or sl backlog run starts it`", "The `run config:` line shows once per run",
              "run end: B is parked and a ship of it (merge --from-main) waits for the ship lock; fleet off does not stop it"):
        assert five.count(s) == 1, s
    assert "while no batch is running or needs_decision" not in five
    assert '`"$SL" backlog start B --room-wait S`' in item(4)
    assert '`"$SL" backlog park B --after B2 [B3 ...]`' in item(7)
    assert '`"$SL" backlog run --drain`' in item(8) and "`drained: no lead runs`" in item(8)


def test_fleet_doc_names_the_hold_at_any_cap():
    fleet = (ROOT / "docs/fleet.md").read_text()
    assert "until a start, a batch needing main or TIMEOUT; it holds the same way at any cap while a startable batch only lacks a free slot, also next to a needs_decision batch (#1365)" in fleet
    assert "with a planned batch and none running, prints" in fleet


def test_tools_row_and_code_agree():
    i = next(i for i, x in enumerate(TOOLS) if x.startswith("| `backlog_run` note and cap 0 (#1113, #1114) |"))
    assert "with a planned batch and no running batch prints" in TOOLS[i]
    row = TOOLS[i + 1]
    assert row.startswith("| `backlog_run` run loop (#1365) |")
    for s in ("`park B --after B2`", "`start B --room-wait S [--retry 300]`", "`run --drain`", "`ship_lock.waiters`"):
        assert s in row, s
    for s in ("drained: no lead runs", " or sl backlog run starts it", "; fleet off does not stop it", "--room-wait", "--drain"):
        assert s in RUN, s
