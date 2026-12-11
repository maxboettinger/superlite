"""bench_gate: verdicts A1 and A2, the guard, the Wilson text and the release gate with A3; no model runs."""
import json
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_baseline as bb  # noqa: E402
from tools.bench import bench_gate as bg  # noqa: E402
from tools.bench import bench_offline  # noqa: E402
from tools.bench.bench_baseline import Repeat  # noqa: E402
from tools.bench.bench_record import Checkpoint, NodeRecord, RunManifest, TrialRecord, Usage  # noqa: E402
from tools.bench.bench_static import context_bytes  # noqa: E402

HEAD = "abc1234def5678"
FIVE = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output")
WEIGHTS = {"models": {"m": {k: 1 for k in FIVE}}}
TASKS = [f"t{i}" for i in range(10)]
STAMP = {"plugin": "1.9.9+abc1234", "dirty": False, "models": {"root": "opus"}, "claude_code": "2.1.0",
         "backend": "in-process", "turn_limit": 40, "time_limit_s": 900}


def _green(root: Path) -> dict[str, list[Checkpoint]]:
    return {k: [Checkpoint(f"{k[0].upper()}1", True, 1.0, 1.0, False)] for k in ("dispatch-order", "resume", "corrections")}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """The offline checks the gate runs: a green fake, the real `run_offline` on this checkout with SUPERLITE_REAL=1."""
    if os.environ.get("SUPERLITE_REAL") == "1":
        real = bench_offline.run_offline
        monkeypatch.setattr(bg, "run_offline", lambda root: real(REPO))
    else:
        monkeypatch.setattr(bg, "run_offline", _green)


# ---- Repeats for the pure functions ----

def _r(status: str = "success", tokens: float | None = 100.0, work: float | None = 41.0, unknown: int = 0,
       cps: dict | None = None) -> Repeat:
    ok = float(status == "success")
    return Repeat(status, cps if cps is not None else {"R1": (ok, 1.0)},
                  {"weighted_tokens": tokens, "work_s": work, "unknown_nodes": unknown})


def test_identical_never_alarms():
    for statuses in (["success"] * 3, ["failure"] * 3, ["success", "partial", "failure"], ["partial"] * 3):
        reps = [_r(s) for s in statuses]
        assert bg.verdict(reps, [_r(s) for s in statuses]) == "ok"
        assert bg.guard({"t": reps}, {"t": [_r(s) for s in statuses]}) == []


def test_a1_minimal():
    assert bg.verdict([_r()] * 3, [_r("failure")] * 3) == "A1"
    assert bg.verdict([_r()] * 3, [_r("failure"), _r("failure"), _r()]) == "ok"
    assert bg.verdict([_r(), _r(), _r("partial")], [_r("failure")] * 3) == "ok"


def test_a2_minimal():
    base = [_r(tokens=90.0), _r(tokens=100.0), _r(tokens=95.0)]
    assert bg.verdict(base, [_r(tokens=201.0)] * 3) == "A2"
    assert bg.verdict(base, [_r(tokens=200.0)] * 3) == "ok"
    assert bg.verdict(base, [_r(tokens=100.0), _r(tokens=201.0), _r(tokens=300.0)]) == "A2"
    assert bg.verdict([_r(work=10.0)] * 3, [_r(work=20.1)] * 3) == "A2"
    assert bg.verdict([_r(work=10.0)] * 3, [_r(work=20.0)] * 3) == "ok"


def test_a2_only_all_success():
    assert bg.verdict([_r(), _r(), _r("partial")], [_r(tokens=900.0)] * 3) == "ok"
    assert bg.verdict([_r()] * 3, [_r(tokens=900.0), _r(tokens=900.0), _r("partial", tokens=900.0)]) == "ok"


def test_a2_null_tokens_uses_work_time():
    base = [_r(tokens=100.0, work=10.0)] * 3
    assert bg.verdict(base, [_r(tokens=None, work=10.0)] * 3) == "ok"
    assert bg.verdict(base, [_r(tokens=None, work=30.0)] * 3) == "A2"
    assert bg.verdict([_r(tokens=None, work=10.0)] * 3, [_r(tokens=900.0, work=10.0)] * 3) == "ok"


def test_a2_both_null_inconclusive():
    assert bg.verdict([_r(tokens=100.0, work=10.0)] * 3, [_r(tokens=None, work=None)] * 3) == "inconclusive"
    assert bg.verdict([_r(tokens=None, work=None)] * 3, [_r(tokens=100.0, work=10.0)] * 3) == "inconclusive"


def test_unknown_nodes_inconclusive():
    base = [_r(tokens=100.0, work=None)] * 3
    assert bg.verdict(base, [_r(tokens=900.0, work=None, unknown=1)] * 3) == "inconclusive"
    assert bg.verdict([_r(tokens=100.0, work=None, unknown=2)] * 3, [_r(tokens=100.0, work=None)] * 3) == "inconclusive"
    assert bg.verdict([_r(tokens=100.0, work=10.0)] * 3, [_r(tokens=900.0, work=10.0, unknown=1)] * 3) == "ok"


def test_no_baseline():
    assert bg.verdict([], [_r()] * 3) == "no baseline"


def test_guard_rate_lower():
    assert bg.guard({"route-build": [_r()] * 3}, {"route-build": [_r(), _r("failure"), _r("failure")]}) == ["route-build"]


def test_guard_one_of_one():
    assert bg.guard({"route-build": [_r()] * 3}, {"route-build": [_r()]}) == []


def test_guard_flipped_checkpoint():
    base = [_r("partial", cps={"R1": (1.0, 1.0), "R2": (0.0, 1.0)})] * 3
    flip = [_r("partial", cps={"R1": (1.0, 1.0), "R2": (0.0, 1.0)})] * 2 + [_r("partial", cps={"R1": (0.0, 1.0), "R2": (1.0, 1.0)})]
    assert bg.guard({"t": base}, {"t": flip}) == ["t"]
    other = [_r("partial", cps={"R1": (1.0, 1.0), "R2": (0.5, 1.0)})] * 3
    assert bg.guard({"t": base}, {"t": other}) == []
    assert bg.guard({}, {"t": flip}) == []


def test_wilson_text():
    assert bg.wilson_text("2/3") == "0.67 [0.21, 0.94]"
    assert bg.wilson_text("3/3") == "1.00 [0.44, 1.00]"
    assert bg.wilson_text("0/0") == "n/a"


# ---- The gate over a run folder ----

def _rec(task: str, repeat: int, status: str = "success", fresh: int = 100, work_ms: int = 41_000,
         session: Usage | None = None, attempt: int = 1, run_id: str = "r1", stamp: dict | None = None) -> TrialRecord:
    ok = status == "success"
    node = NodeRecord(id="root", parent=None, depth=0, role="root", launch="headless", model="m",
                      usage=Usage(fresh, 0, 0, 0, 0), sent=0, stopped=work_ms)
    cps = [] if status == "invalid" else [Checkpoint("R1", ok, float(ok), 1.0, True)]
    return TrialRecord(run_id=run_id, attempt=attempt, task=task, task_version=2, capability=1, tier="release",
                       repeat=repeat, stamp=dict(stamp or STAMP), checkpoints=cps,
                       score=None if status == "invalid" else float(ok), status=status,
                       invalid_reason="account" if status == "invalid" else None, nodes=[node], session=session)


def _full(status: str = "success", run_id: str = "r1", **kw) -> list[TrialRecord]:
    return [_rec(t, r, status, run_id=run_id, **kw) for t in TASKS for r in (1, 2, 3)]


def _dirs(tmp_path: Path) -> tuple[Path, Path]:
    home, root = tmp_path / "home", tmp_path / "root"
    (home / "bench" / "runs").mkdir(parents=True)
    (root / "bench" / "capabilities").mkdir(parents=True)
    (root / "bench" / "capabilities" / "weights.json").write_text(json.dumps(WEIGHTS))
    for t in TASKS:  # the checkout's release task list
        (root / "bench" / "capabilities" / "tasks" / t).mkdir(parents=True)
        (root / "bench" / "capabilities" / "tasks" / t / "task.json").write_text(json.dumps({"tier": "heavy"}))
    (root / "skills" / "a").mkdir(parents=True)
    (root / "skills" / "a" / "SKILL.md").write_text("x" * 100)
    return home, root


def _run(home: Path, recs: list[TrialRecord], run_id: str = "r1", tier: str = "release", reps: int = 3,
         stamp: dict | None = None, tasks: list[str] = TASKS) -> None:
    man = RunManifest({"tier": tier, "reps": reps}, {t: dict(stamp or STAMP) for t in tasks}, {}, [])
    (home / "bench" / "runs" / f"{run_id}.json").write_text(man.to_json())
    with (home / "bench" / "trials.jsonl").open("a") as f:
        f.write("".join(r.to_json() + "\n" for r in recs))


def _base(root: Path, recs: list[TrialRecord], static: dict | None | str = "now", stamp: dict | None = None) -> None:
    by: dict[str, list[TrialRecord]] = {}
    for r in recs:
        by.setdefault(r.task, []).append(r)
    st = {**(stamp or STAMP), "task_version": 2}
    tasks = {t: {"stamp": dict(st), "run_id": "old", "repeats": bb.repeats(rs, WEIGHTS)} for t, rs in by.items()}
    bb._write(root, tasks, context_bytes(root) if static == "now" else static)


def _manifest(home: Path, run_id: str = "r1") -> RunManifest:
    return RunManifest.from_json((home / "bench" / "runs" / f"{run_id}.json").read_text())


def _gate(home: Path, root: Path, accept: bool = False, clean: bool = True, head: str = HEAD, run_id: str = "r1") -> int:
    return bg.gate(run_id, home, root, head, clean, accept)


def test_gate_identical_exit_0(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    _run(home, _full())
    assert _gate(home, root) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["verdicts"] == {t: "ok" for t in TASKS} and out["alarms"] == []
    assert _manifest(home).verdicts == {t: "ok" for t in TASKS}


def test_gate_a1_exit_1(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    _run(home, _full()[:27] + [_rec("t9", r, "failure") for r in (1, 2, 3)])
    assert _gate(home, root) == 1
    cap = capsys.readouterr()
    assert json.loads(cap.out)["verdicts"]["t9"] == "A1"
    assert "A1 t9" in cap.err


def test_a1_after_slide(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _run(home, _full(run_id="r0"), run_id="r0")
    assert bb.record("r0", home, root, HEAD) == 0
    slide = [_rec(t, r, "success" if r == 1 else "failure", run_id="r1") for t in TASKS for r in (1, 2, 3)]
    _run(home, slide, run_id="r1")
    assert _gate(home, root, run_id="r1") == 0
    assert bb.record("r1", home, root, HEAD) == 0
    assert [r.status for r in bb.load(root)["tasks"]["t0"]["repeats"]] == ["success"] * 3
    _run(home, _full("failure", run_id="r2"), run_id="r2")
    assert _gate(home, root, run_id="r2") == 1
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["verdicts"]["t0"] == "A1"


def test_gate_honors_stored_gap(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    big = Usage(1000, 0, 0, 0, 0)
    _run(home, _full(fresh=1030, session=big))
    assert _gate(home, root) == 0
    assert json.loads(capsys.readouterr().out)["verdicts"]["t0"] == "ok"
    home2, root2 = _dirs(tmp_path / "b")
    _base(root2, _full())
    _run(home2, _full(fresh=1030, session=Usage(1030, 0, 0, 0, 0)))
    assert _gate(home2, root2) == 1
    home3, root3 = _dirs(tmp_path / "c")
    _base(root3, _full())
    _run(home3, _full(fresh=1030, session=big, work_ms=90_000))
    assert _gate(home3, root3) == 1


def test_gate_reads_recorded_file(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _run(home, _full(run_id="r0"), run_id="r0")
    assert bb.record("r0", home, root, HEAD) == 0
    _run(home, _full("failure", run_id="r1"), run_id="r1")
    assert _gate(home, root, run_id="r1") == 1
    cap = capsys.readouterr()
    assert json.loads(cap.out.splitlines()[-1])["verdicts"] == {t: "A1" for t in TASKS}


def test_a3_ratio(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full(), static={"total": 100})
    (root / "skills" / "a" / "SKILL.md").write_text("x" * 126)
    _run(home, _full())
    assert _gate(home, root) == 1
    assert "A3" in capsys.readouterr().err
    (root / "skills" / "a" / "SKILL.md").write_text("x" * 125)
    assert _gate(home, root) == 0


def test_a3_cap(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    (root / "skills" / "a" / "SKILL.md").write_text("x" * 20_000)
    _base(root, _full())
    _run(home, _full())
    assert _gate(home, root) == 1
    assert "A3" in capsys.readouterr().err
    (root / "skills" / "a" / "SKILL.md").write_text("x" * 19_999)
    assert _gate(home, root) == 0


def test_a3_no_static_baseline(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full(), static=None)
    _run(home, _full())
    assert _gate(home, root) == 0
    assert "no baseline" in capsys.readouterr().err


def test_offline_fail_alarms(tmp_path, capsys, monkeypatch):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    _run(home, _full())

    def red(r: Path) -> dict[str, list[Checkpoint]]:
        d = _green(r)
        d["resume"] = [Checkpoint("S1", True, 1, 1, False), Checkpoint("S2", False, 0, 1, False)]
        return d

    monkeypatch.setattr(bg, "run_offline", red)
    assert _gate(home, root) == 1
    err = capsys.readouterr().err
    assert "A3" in err and "resume S2" in err


def test_incomparable_stamp(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full(), stamp={**STAMP, "models": {"root": "sonnet"}})
    _run(home, _full("failure"))
    assert _gate(home, root) == 0
    cap = capsys.readouterr()
    assert json.loads(cap.out)["verdicts"]["t0"] == "no baseline"
    assert "models" in cap.err


def test_no_baseline_gate(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _run(home, _full("failure"))
    assert _gate(home, root) == 0
    cap = capsys.readouterr()
    assert set(json.loads(cap.out)["verdicts"].values()) == {"no baseline"}
    assert "no baseline" in cap.err


def test_gate_incomplete_exit_3(tmp_path):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    _run(home, _full()[:-1])
    assert _gate(home, root) == 3
    recs = _full()
    recs[-1] = _rec("t9", 3, "invalid")
    home, root = _dirs(tmp_path / "b")
    _run(home, recs)
    assert _gate(home, root) == 3
    assert _gate(home, root, run_id="missing") == 3


def test_gate_foreign_revision_exit_3(tmp_path):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    _run(home, _full())
    assert _gate(home, root, head="9999999") == 3
    assert _gate(home, root, clean=False) == 3


def test_gate_refuses_dirty_stamp(tmp_path):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    _run(home, _full(), stamp=dict(STAMP, dirty=True))
    assert _gate(home, root) == 3


def test_gate_refuses_dirty_trial_stamp(tmp_path):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    recs = _full()
    recs[4] = _rec(recs[4].task, recs[4].repeat, stamp=dict(STAMP, dirty=True))
    _run(home, recs)
    assert _gate(home, root) == 3


def test_gate_refuses_mixed_revision_trial(tmp_path):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    recs = _full()
    recs[7] = _rec(recs[7].task, recs[7].repeat, stamp=dict(STAMP, plugin="1.9.9+def5678"))
    _run(home, recs)
    assert _gate(home, root) == 3


def test_gate_refuses_manifest_with_fewer_tasks_than_checkout(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    _run(home, [_rec("t0", r) for r in (1, 2, 3)], tasks=["t0"])
    assert _gate(home, root) == 3
    assert "t1" in capsys.readouterr().err  # the missing tasks are named


def test_gate_refuses_manifest_with_extra_task(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    _run(home, _full() + [_rec("zz", r) for r in (1, 2, 3)], tasks=TASKS + ["zz"])
    assert _gate(home, root) == 3
    assert "zz" in capsys.readouterr().err  # the extra task is named


def test_gate_light_run_exit_3(tmp_path):
    home, root = _dirs(tmp_path)
    _run(home, [_rec(t, 1) for t in TASKS[:6]], tier="light", reps=1, tasks=TASKS[:6])
    assert _gate(home, root) == 3


def test_first_valid_attempt_counts(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    recs = [r for r in _full() if r.task != "t0"]
    for rep in (1, 2, 3):
        recs += [_rec("t0", rep, "invalid", attempt=1), _rec("t0", rep, "success", attempt=2),
                 _rec("t0", rep, "failure", attempt=3)]
    _run(home, recs)
    assert _gate(home, root) == 0
    assert json.loads(capsys.readouterr().out)["verdicts"]["t0"] == "ok"


def test_accept_passes_alarm(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    _run(home, _full()[:27] + [_rec("t9", r, "failure") for r in (1, 2, 3)])
    assert _gate(home, root, accept=True) == 0
    cap = capsys.readouterr()
    assert "accepted: A1 t9" in cap.err
    assert json.loads(cap.out)["accepted"] == ["A1 t9"]


def test_accept_a3(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full(), static={"total": 100})
    (root / "skills" / "a" / "SKILL.md").write_text("x" * 200)
    _run(home, _full())
    assert _gate(home, root, accept=True) == 0
    assert "accepted: A3" in capsys.readouterr().err


def test_accept_stored_in_manifest(tmp_path):
    home, root = _dirs(tmp_path)
    _base(root, _full())
    _run(home, _full()[:27] + [_rec("t9", r, "failure") for r in (1, 2, 3)])
    assert _gate(home, root, accept=True) == 0
    man = _manifest(home)
    assert man.accepted_alarms == ["A1 t9"] and man.verdicts["t9"] == "A1"
    home2, root2 = _dirs(tmp_path / "b")
    _base(root2, _full())
    _run(home2, _full()[:27] + [_rec("t9", r, "failure") for r in (1, 2, 3)])
    assert _gate(home2, root2) == 1
    assert _manifest(home2).accepted_alarms == []


def test_baseline_helpers_present():
    missing = [n for n in ("_slots", "_ledger", "_at_head", "_weights") if not callable(getattr(bb, n, None))]
    assert not missing, f"bench_baseline lost helper(s) bench_gate imports: {', '.join(missing)}"
