"""bench_report: the monitoring view over the trial ledger; no model runs."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_report  # noqa: E402
from tools.bench.bench_record import Checkpoint, NodeRecord, TrialRecord, Usage  # noqa: E402


def _node(fresh: int | None, sent: int = 0, stopped: int = 10_000) -> NodeRecord:
    return NodeRecord(id="root", parent=None, depth=0, role="root", launch="headless", model=None,
                      usage=Usage(fresh, 0, 0, 0, 0), sent=sent, stopped=stopped)


def _rec(status: str, plugin: str = "1.9.9+abc", fresh: int | None = 100, work_ms: int = 10_000, collect_s: float = 0.5,
         task: str = "route-build", extra: list[NodeRecord] | None = None) -> TrialRecord:
    ok = status == "success"
    cps = [] if status == "invalid" else [Checkpoint("R1", ok, float(ok), 1.0, True)]
    return TrialRecord(run_id="r1", attempt=1, task=task, task_version=1, capability=1, tier="light", repeat=1,
                       stamp={"plugin": plugin}, checkpoints=cps, score=None if status == "invalid" else float(ok),
                       status=status, invalid_reason="account" if status == "invalid" else None,
                       nodes=[_node(fresh, 0, work_ms)] + (extra or []), collect_s=collect_s)


def _home(tmp_path: Path, *recs: TrialRecord) -> Path:
    (tmp_path / "bench").mkdir()
    (tmp_path / "bench" / "trials.jsonl").write_text("".join(r.to_json() + "\n" for r in recs))
    return tmp_path


def test_success_rate(tmp_path):
    out = bench_report.report(_home(tmp_path, _rec("success"), _rec("success"), _rec("failure")), 10)
    assert out["route-build"]["1.9.9+abc"]["success_rate"] == 0.67


def test_invalid_counted(tmp_path):
    out = bench_report.report(_home(tmp_path, _rec("success"), _rec("invalid"), _rec("failure")), 10)
    cell = out["route-build"]["1.9.9+abc"]
    assert cell["invalid_trials"] == 1 and cell["success_rate"] == 0.5 and cell["trials"] == 3


def test_medians_by_version(tmp_path):
    recs = [_rec("success", "1.0+a", work_ms=10_000), _rec("success", "1.0+a", work_ms=30_000),
            _rec("success", "1.0+a", work_ms=20_000), _rec("success", "2.0+b", work_ms=5_000)]
    out = bench_report.report(_home(tmp_path, *recs), 10)["route-build"]
    assert out["1.0+a"]["median"]["work_s"] == 20.0 and out["2.0+b"]["median"]["work_s"] == 5.0


def test_collect_s_per_trial(tmp_path):
    out = bench_report.report(_home(tmp_path, _rec("success", collect_s=0.4), _rec("failure", collect_s=1.2)), 10)
    assert out["route-build"]["1.9.9+abc"]["collect_s"] == [0.4, 1.2]


def test_unknown_lower_bound(tmp_path):
    unknown = [NodeRecord(id=f"c{i}", parent="root", depth=1, role="w", launch="agent", model=None,
                          usage=Usage(None, None, None, None, None)) for i in range(2)]
    out = bench_report.report(_home(tmp_path, _rec("success", fresh=150, extra=unknown)), 10)
    cell = out["route-build"]["1.9.9+abc"]
    assert cell["total_tokens"] == ">= 150 (unknown_nodes 2)"


def test_last_n_per_task(tmp_path):
    recs = [_rec("failure"), _rec("success"), _rec("success"), _rec("other-task", task="t2")]
    out = bench_report.report(_home(tmp_path, *recs), 2)
    assert out["route-build"]["1.9.9+abc"]["trials"] == 2 and out["route-build"]["1.9.9+abc"]["success_rate"] == 1.0
    assert "t2" in out


def test_missing_ledger(tmp_path):
    assert bench_report.report(tmp_path, 10) == {}
