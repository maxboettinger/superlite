"""B514 pins: ship waits exit 0 (#1597), owed --done takes unverified ids (#1615)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SDD = ROOT / "skills" / "subagent-driven-development"
BACKLOG = (SDD / "backlog.md").read_text(encoding="utf-8")
MAIN = (SDD / "backlog-main.md").read_text(encoding="utf-8")
TOOLS = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")


def test_backlog_md_exit_codes():
    assert ("- Exit codes: 0 done, or a wait when the last line starts `WAIT:` or `RERUN:` (run the same command again; #1597), "
            "2 refused, 3 BLOCKED, 5 CONFLICT, 6 RED.") in BACKLOG
    assert "A `WAIT:` line (exit 0) means wait and run it again." in BACKLOG
    assert "exit 4" not in BACKLOG and "exit 4" not in MAIN


def test_backlog_main_wait_and_owed():
    assert ("A `WAIT:` line (exit 0) means run it again, or add a bare `--wait` to queue until the ship lock is free.") in MAIN
    assert "A `RERUN:` line (exit 0) means run the same merge command again." in MAIN
    assert '`"$SL" backlog owed --done B1.u1` marks an unverified step main verified live' in MAIN


def test_tools_rows():
    assert "is a healthy wait (a `RERUN:` line, exit 0, up to 30, not counted toward the 5 runs)" in TOOLS
    assert "a `WAIT:` or `RERUN:` line exits 0 (#1597)" in TOOLS
    assert ("`owed --done` also takes an unverified id (`B1.u1`) main verified live, and the shipped row's `unverified=K` "
            "leaves out items marked done, filed or dropped (#1615)") in TOOLS
