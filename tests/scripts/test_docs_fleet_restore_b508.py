"""The fleet docs describe the restore re-arm lines, the wait notices and the backlog run owner move (B508)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_fleet_md_restore():
    t = _read("docs/fleet.md")
    for s in ("left to its lead", "Not relaunched", "re-arm by:", "--timeout 540s", "Herdr resumed it without its launch argv", "resume_agents_on_restore", "its record follows the live pane; a dead record comes back to ready", "an unknown drift result keeps the worker too", "on a remote machine is left as it is", "a pane that cannot be closed gives a BLOCKED line and keeps the record"):
        assert s in t, s


def test_fleet_md_wait():
    t = _read("docs/fleet.md")
    assert "nothing to wait for in" in t and "RESUMED" in t


def test_fleet_md_owner():
    t = _read("docs/fleet.md")
    assert any("owner_session" in b and "sl backlog run" in b for b in re.split(r"\n(?=- )", t))


def test_tools_md():
    rows = [r for r in _read("docs/tools.md").splitlines() if r.startswith("|")]
    row = lambda name: next(r for r in rows if r.startswith(f"| `{name}` |"))
    assert "re-arm by:" in row("fleet")
    assert "nothing to wait for" in row("fleet_io") and "RESUMED" in row("fleet_io")
    assert any("launch_drift" in r for r in rows) and any("take_fleet" in r for r in rows)


def test_skill_pins_hold():
    t = _read("skills/subagent-driven-development/fleet.md")
    for s in ("--resume", "re-arm:", "test run ended:", "before any `fleet wait`"):
        assert s in t, s
    para = next(p for p in t.splitlines() if p.startswith("Herdr restart:"))
    assert "re-arm by:" in para and "ready workers" in para
