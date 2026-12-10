"""#1582: the final reviewer reads long files in parts with offsets and counts the tests shard read at its End line."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REVIEWER = (ROOT / "agents" / "final-reviewer.md").read_text(encoding="utf-8")


def test_reviewer_reads_long_files_in_parts():
    assert "Read on with an offset" in REVIEWER
    assert "one Read per such file" not in REVIEWER
    assert "only when a Read was refused" in REVIEWER


def test_shard_rule_names_the_end_line():
    assert "End of shard (N lines)" in REVIEWER


def test_shard_left_out_files_still_count():
    shard = next(ln for ln in REVIEWER.splitlines() if ln.startswith("- A `Tests shard:`"))
    assert "Left out:" in shard and "unverified" in shard


def test_section_0e_named():
    assert "0e" in REVIEWER
