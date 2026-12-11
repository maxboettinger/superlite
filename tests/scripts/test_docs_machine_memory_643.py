"""Docs name the memory-based machine gate (#643)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _row(prefix):
    for line in (ROOT / "docs" / "tools.md").read_text().splitlines():
        if line.startswith(prefix):
            return line
    raise AssertionError(prefix)


def test_fleet_row_names_memory_gate():
    row = _row("| `fleet` |")
    for s in ["SUPERLITE_MACHINE_FLOOR", "default 15", "1 GB", "SUPERLITE_MACHINE_LIMIT",
              "unset or 0 = no cap", "`xcodebuild` processes are not counted",
              "plain `--over-limit` skips every check", "--machine-wait S",
              "machine busy after N s: memory"]:
        assert s in row, s
    assert "leads, fixers and xcodebuild" not in row


def test_backlog_run_row_names_same_gate():
    row = _row("| `backlog_run` |")
    assert "same machine gate as `fleet spawn`" in row
    assert "machine busy" in row and "machine: ... parks" in row


def test_fleet_md_capacity_bullet():
    text = (ROOT / "docs" / "fleet.md").read_text()
    sec = text.split("## Capacity", 1)[1].split("\n## ", 1)[0]
    bullets = [b for b in sec.splitlines() if b.startswith("- Machine gate (#560, #643):")]
    assert bullets
    for s in ["kern.memorystatus_vm_pressure_level", "MemAvailable", "/proc/pressure/memory",
              "15%", '{"floor": P}', '{"limit": N}', "sl fleet status"]:
        assert bullets[0].count(s) >= 1, s
