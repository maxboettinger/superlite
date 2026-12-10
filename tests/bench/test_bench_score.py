"""bench_score: the optimisation-session score; no model runs, `run` is a fake that writes ledger lines."""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_baseline as bb  # noqa: E402
from tools.bench import bench_score  # noqa: E402
from tools.bench.bench_record import Checkpoint, NodeRecord, TrialRecord, Usage  # noqa: E402

FIVE = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output")
STAMP = {"plugin": "1.9.9+abc1234", "models": {"root": "opus"}, "backend": "in-process", "task_version": 1}
TASK = "route-build"


def _node() -> NodeRecord:
    u = Usage(fresh_input=10, cache_write_5m=0, cache_write_1h=0, cache_read=0, output=5, reasoning=0)
    return NodeRecord(id="n1", parent=None, depth=0, role="root", launch="stream", model="m", usage=u)


def _rec(run_id: str, repeat: int, status: str, score: float, cp_earned: float = 1.0) -> TrialRecord:
    return TrialRecord(run_id=run_id, attempt=1, task=TASK, task_version=1, capability=1, tier="light", repeat=repeat,
                       stamp=STAMP, checkpoints=[Checkpoint("R1", status == "success", cp_earned, 1.0, False)],
                       score=score, status=status, invalid_reason=None, nodes=[])


def _write(home: Path, recs: list[TrialRecord]) -> None:
    p = home / "bench" / "trials.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        for r in recs:
            f.write(r.to_json() + "\n")


def _fake(home: Path, recs: list[TrialRecord], rc: int = 0, run_id: str = "r2"):
    def run(request, h, plugin, resume, **kw):
        assert request == {"task": TASK, "reps": len(recs)}
        if kw.get("on_start"):
            kw["on_start"](run_id)
        _write(home, recs)
        return rc, run_id
    return run


def _baseline(root: Path, repeats: list[bb.Repeat], stamp=STAMP) -> None:
    bb._write(root, {TASK: {"stamp": stamp, "run_id": "b1", "repeats": repeats}}, None)


def _rep(status: str, earned: float = 1.0) -> bb.Repeat:
    return bb.Repeat(status, {"R1": (earned, 1.0)}, {"work_s": 10.0})


@pytest.fixture
def dirs(tmp_path):
    home, root = tmp_path / "home", tmp_path / "root"
    home.mkdir()
    root.mkdir()
    return home, root


def test_fresh_run_only(dirs, capsys):
    home, root = dirs
    _write(home, [TrialRecord(**{**_rec("r1", 1, "failure", 0.0).__dict__})])
    recs = [_rec("r2", i, "success", 1.0) for i in (1, 2)]
    assert bench_score.score(TASK, 2, home, root, _fake(home, recs)) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["success_rate"] == 1.0 and out["score"] == 1.0


def test_stdout_one_object(dirs, capsys):
    home, root = dirs
    recs = [_rec("r2", 1, "success", 1.0), _rec("r2", 2, "partial", 0.5, 0.5)]
    assert bench_score.score(TASK, 2, home, root, _fake(home, recs)) == 0
    cap = capsys.readouterr()
    lines = cap.out.strip().splitlines()
    assert len(lines) == 1
    obj = json.loads(lines[0])
    assert obj["success_rate"] == 0.5 and obj["score"] == 0.75
    assert all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in obj.values())


def test_hillclimb_line_stderr(dirs, capsys):
    home, root = dirs
    recs = [_rec("r2", 1, "success", 1.0)]
    bench_score.score(TASK, 1, home, root, _fake(home, recs))
    cap = capsys.readouterr()
    lines = [x for x in cap.err.splitlines() if x.startswith("hillclimb_eval=")]
    assert len(lines) == 1 and f"--task {TASK}" in lines[0] and "--reps 1" in lines[0]
    assert "hillclimb_eval" not in cap.out


def test_rejected_exit_1(dirs, capsys):
    home, root = dirs
    _baseline(root, [_rep("success")] * 3)
    recs = [_rec("r2", i, "failure", 0.0, 0.0) for i in (1, 2, 3)]
    assert bench_score.score(TASK, 3, home, root, _fake(home, recs)) == 1
    cap = capsys.readouterr()
    assert "saving rejected: quality lower" in cap.err and TASK in cap.err
    assert cap.out == ""


def test_rejected_when_trial_stamp_lacks_task_version(dirs, capsys):
    home, root = dirs
    _baseline(root, [_rep("success")] * 3)
    recs = [_rec("r2", i, "failure", 0.0, 0.0) for i in (1, 2, 3)]
    for r in recs:
        r.stamp = {k: v for k, v in STAMP.items() if k != "task_version"}
    assert bench_score.score(TASK, 3, home, root, _fake(home, recs)) == 1
    assert "saving rejected: quality lower" in capsys.readouterr().err


def test_no_baseline_prints(dirs, capsys):
    home, root = dirs
    recs = [_rec("r2", 1, "success", 1.0)]
    assert bench_score.score(TASK, 1, home, root, _fake(home, recs)) == 0
    cap = capsys.readouterr()
    assert "no baseline" in cap.err
    assert json.loads(cap.out)["success_rate"] == 1.0


def test_null_metric_left_out(dirs, capsys):
    home, root = dirs
    rec = _rec("r2", 1, "success", 1.0)
    rec.session = Usage(fresh_input=1000, cache_write_5m=0, cache_write_1h=0, cache_read=0, output=5, reasoning=0)
    rec.nodes = [_node()]
    assert bench_score.score(TASK, 1, home, root, _fake(home, [rec])) == 0
    cap = capsys.readouterr()
    obj = json.loads(cap.out)
    assert "weighted_tokens" not in obj and obj["success_rate"] == 1.0
    assert "weighted_tokens" in cap.err


def test_run_failure_passes_exit(dirs, capsys):
    home, root = dirs
    assert bench_score.score(TASK, 1, home, root, _fake(home, [_rec("r2", 1, "success", 1.0)], rc=3)) == 3
    assert capsys.readouterr().out == ""


def test_on_start_writes_stderr(dirs, capsys):
    home, root = dirs
    bench_score.score(TASK, 1, home, root, _fake(home, [_rec("r2", 1, "success", 1.0)]))
    cap = capsys.readouterr()
    assert "r2" in cap.err and "r2" not in cap.out
