"""bench_offline: capabilities 4, 8 and 12 run existing `sl` tools on a stub plan in a temporary copy."""
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from tools.bench import bench_offline  # noqa: E402

_cache: dict = {}


def _all() -> dict:
    if not _cache:
        _cache.update(bench_offline.run_offline(REPO))
    return _cache


def _passed(key: str, ids: list[str]) -> None:
    got = {c.id: c for c in _all()[key]}
    assert list(got) == ids
    assert all(c.passed and c.earned == 1 and c.possible == 1 and not c.required for c in got.values()), got


def test_keys():
    assert list(_all()) == ["dispatch-order", "resume", "corrections"]


def test_dispatch_order():
    _passed("dispatch-order", ["D1", "D2", "D3"])


def test_resume():
    _passed("resume", ["U1", "U2", "U3"])


def test_corrections():
    _passed("corrections", ["K1", "K2", "K3"])


def test_broken_order_fails_d3():
    with tempfile.TemporaryDirectory() as td:
        plan = Path(td) / "plan.md"
        plan.write_text(bench_offline.stub_plan(t1_min=10, t2_min=20), encoding="utf-8")  # T2 now sorts before T1
        got = {c.id: c.passed for c in bench_offline.dispatch_checkpoints(SCRIPTS, plan)}
    assert got == {"D1": True, "D2": True, "D3": False}


def test_missing_tool_fails_every_checkpoint(tmp_path):
    got = bench_offline.run_offline(tmp_path)
    assert all(not c.passed and c.earned == 0 for cps in got.values() for c in cps)
    assert [len(v) for v in got.values()] == [3, 3, 3]


def test_caller_pythonpath_does_not_reach_the_tools(tmp_path, monkeypatch):
    # the seam check runs with PYTHONPATH holding the real scripts folder: the snippet must still import only from `root`
    monkeypatch.setenv("PYTHONPATH", str(SCRIPTS))
    got = bench_offline.run_offline(tmp_path)
    assert {c.id: c.passed for c in got["corrections"]} == {"K1": False, "K2": False, "K3": False}
