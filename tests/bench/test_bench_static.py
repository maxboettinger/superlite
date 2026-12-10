"""Static context sizes and alarm A3 (CORE-9 T8)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_static  # noqa: E402


def test_cap_example():
    assert bench_static.a3_alarms({"skills/x/SKILL.md": 20000}, None) == ["skills/x/SKILL.md 20000 bytes, cap 20000"]


def test_ratio_example():
    assert bench_static.a3_alarms({"total": 126}, {"total": 100}) == ["total 126 over 1.25 x 100"]


def test_sizes_per_item(tmp_path):
    (tmp_path / "hooks").mkdir()
    (tmp_path / "hooks" / "session-start").write_bytes(b"a" * 7)
    (tmp_path / "skills" / "x").mkdir(parents=True)
    (tmp_path / "skills" / "x" / "SKILL.md").write_bytes(b"b" * 11)
    (tmp_path / "agents").mkdir()
    (tmp_path / "agents" / "w.md").write_bytes(b"c" * 5)
    assert bench_static.context_bytes(tmp_path) == {
        "session-start": 7,
        "skills/x/SKILL.md": 11,
        "agents/w.md": 5,
        "total": 23,
    }


def test_no_static_baseline_cap_only():
    assert bench_static.a3_alarms({"total": 10**6}, None) == []


def test_equal_no_alarm():
    assert bench_static.a3_alarms({"total": 100}, {"total": 100}) == []


def test_cap_boundary():
    assert bench_static.a3_alarms({"skills/x/SKILL.md": 19999}, None) == []
