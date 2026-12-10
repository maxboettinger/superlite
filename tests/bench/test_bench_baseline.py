"""bench_baseline: repeats, the baseline file and its record rules; no model runs."""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

import bench_baseline as bb  # noqa: E402
from bench_record import Checkpoint, NodeRecord, RunManifest, TrialRecord, Usage  # noqa: E402

HEAD = "abc1234def5678"
WEIGHTS = {"models": {"m": {k: 1 for k in ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output")}}}
TASKS = [f"t{i}" for i in range(10)]
STAMP = {"plugin": "1.9.9+abc1234", "dirty": False, "models": {"root": "opus"}, "claude_code": "2.1.0",
         "backend": "in-process", "turn_limit": 40, "time_limit_s": 900}


def _rec(task: str, repeat: int, status: str = "success", fresh: int = 100, session: Usage | None = None,
         attempt: int = 1, run_id: str = "r1") -> TrialRecord:
    ok = status == "success"
    node = NodeRecord(id="root", parent=None, depth=0, role="root", launch="headless", model="m",
                      usage=Usage(fresh, 0, 0, 0, 0), sent=0, stopped=41_000)
    cps = [] if status == "invalid" else [Checkpoint("R1", ok, float(ok), 1.0, True)]
    return TrialRecord(run_id=run_id, attempt=attempt, task=task, task_version=2, capability=1, tier="release",
                       repeat=repeat, stamp=dict(STAMP), checkpoints=cps, score=None if status == "invalid" else float(ok),
                       status=status, invalid_reason="account" if status == "invalid" else None, nodes=[node], session=session)


def _setup(tmp_path: Path, recs: list[TrialRecord], tier: str = "release", reps: int = 3, stamp: dict | None = None,
           alarms: list[str] | None = None, tasks: list[str] = TASKS):
    home, root = tmp_path / "home", tmp_path / "root"
    (home / "bench" / "runs").mkdir(parents=True)
    (root / "bench" / "capabilities").mkdir(parents=True)
    (root / "bench" / "capabilities" / "weights.json").write_text(json.dumps(WEIGHTS))
    for t in TASKS:  # O(T) the checkout's release task list
        (root / "bench" / "capabilities" / "tasks" / t).mkdir(parents=True)  # O(1)
        (root / "bench" / "capabilities" / "tasks" / t / "task.json").write_text(json.dumps({"tier": "light"}))  # O(1)
    man = RunManifest({"tier": tier, "reps": reps}, {t: dict(stamp or STAMP) for t in tasks}, {}, alarms or [])
    (home / "bench" / "runs" / "r1.json").write_text(man.to_json())
    (home / "bench" / "trials.jsonl").write_text("".join(r.to_json() + "\n" for r in recs))
    return home, root


def _full(status: str = "success", **kw) -> list[TrialRecord]:
    return [_rec(t, r, status, **kw) for t in TASKS for r in (1, 2, 3)]


def _file(root: Path) -> Path:
    return root / "bench" / "capabilities" / "baseline.json"


def test_refuses_light_run(tmp_path, capsys):
    home, root = _setup(tmp_path, _full(), tier="light", reps=1)
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()


def test_refuses_manifest_with_fewer_tasks_than_checkout(tmp_path, capsys):
    recs = [_rec("t0", r) for r in (1, 2, 3)]
    home, root = _setup(tmp_path, recs, tasks=["t0"])  # O(1)
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()  # O(1)
    assert "t1" in capsys.readouterr().err  # O(1) the missing tasks are named


def test_refuses_open_slot(tmp_path):
    home, root = _setup(tmp_path, _full()[:-1])
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()
    recs = _full()
    recs[-1] = _rec("t9", 3, "invalid")
    home, root = _setup(tmp_path / "b", recs)
    assert bb.record("r1", home, root, HEAD) == 3


def test_refuses_foreign_revision(tmp_path):
    home, root = _setup(tmp_path, _full())
    assert bb.record("r1", home, root, "9999999") == 3 and not _file(root).exists()


def test_refuses_dirty_stamp(tmp_path):
    home, root = _setup(tmp_path, _full(), stamp=dict(STAMP, dirty=True))
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()


def test_refuses_dirty_trial_stamp(tmp_path):
    recs = _full()
    recs[4].stamp["dirty"] = True
    home, root = _setup(tmp_path, recs)
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()


def test_refuses_mixed_revision_trial(tmp_path):
    recs = _full()
    recs[7].stamp["plugin"] = "1.9.9+def5678"
    home, root = _setup(tmp_path, recs)
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()


def test_first_entry_any_status(tmp_path):
    home, root = _setup(tmp_path, _full("failure"))
    assert bb.record("r1", home, root, HEAD) == 0
    got = bb.load(root)["tasks"]["t0"]
    assert got["run_id"] == "r1" and [r.status for r in got["repeats"]] == ["failure"] * 3


def _prior(root: Path, statuses: list[str]) -> None:
    reps = [bb.Repeat(s, {"R1": (1.0 if s == "success" else 0.0, 1.0)}, {"work_s": 1.0}) for s in statuses]
    bb._write(root, {t: {"stamp": dict(STAMP), "run_id": "old", "repeats": reps} for t in TASKS}, None)


def test_keeps_entry_at_one_of_three(tmp_path, capsys):
    recs = [_rec(t, r, "success" if r == 1 else "failure") for t in TASKS for r in (1, 2, 3)]
    home, root = _setup(tmp_path, recs)
    _prior(root, ["success"] * 3)
    assert bb.record("r1", home, root, HEAD) == 0
    assert bb.load(root)["tasks"]["t0"]["run_id"] == "old"
    assert "t0" in capsys.readouterr().out


def test_replaces_on_all_success(tmp_path):
    home, root = _setup(tmp_path, _full())
    _prior(root, ["success", "failure", "failure"])
    assert bb.record("r1", home, root, HEAD) == 0
    assert bb.load(root)["tasks"]["t0"]["run_id"] == "r1"


def test_replaces_on_accepted_alarm(tmp_path):
    recs = [_rec(t, r, "failure") for t in TASKS for r in (1, 2, 3)]
    home, root = _setup(tmp_path, recs, alarms=["A1"])
    _prior(root, ["success"] * 3)
    assert bb.record("r1", home, root, HEAD) == 0
    assert bb.load(root)["tasks"]["t0"]["run_id"] == "r1"
    home, root = _setup(tmp_path / "b", recs)
    _prior(root, ["success"] * 3)
    bb.record("r1", home, root, HEAD)
    assert bb.load(root)["tasks"]["t0"]["run_id"] == "old"


def test_gap_nulls_stored_tokens(tmp_path):
    sess = Usage(100, 0, 0, 0, 0)
    (rep,) = bb.repeats([_rec("t0", 1, fresh=103, session=sess)], WEIGHTS)
    assert rep.metrics["weighted_tokens"] is None and rep.metrics["work_s"] == 41.0
    (ok,) = bb.repeats([_rec("t0", 1, fresh=100, session=sess)], WEIGHTS)
    assert ok.metrics["weighted_tokens"] == 100.0
    home, root = _setup(tmp_path, [_rec(t, r, fresh=103, session=sess) for t in TASKS for r in (1, 2, 3)])
    assert bb.record("r1", home, root, HEAD) == 0
    stored = json.loads(_file(root).read_text())["tasks"]["t0"]["repeats"][0]["metrics"]
    assert stored["weighted_tokens"] is None and stored["work_s"] == 41.0


def test_load_roundtrip(tmp_path):
    recs = _full()
    home, root = _setup(tmp_path, recs)
    assert bb.record("r1", home, root, HEAD) == 0
    want = bb.repeats([r for r in recs if r.task == "t3"], WEIGHTS)
    assert bb.load(root)["tasks"]["t3"]["repeats"] == want
    assert bb.load(root)["static"] is not None


def test_load_missing_file(tmp_path):
    assert bb.load(tmp_path) == {"tasks": {}, "static": None}


def test_static_only(tmp_path):
    home, root = _setup(tmp_path, _full())
    _prior(root, ["success"] * 3)
    (root / "hooks").mkdir()
    (root / "hooks" / "session-start").write_text("x" * 40)
    assert bb.record(None, home, root, HEAD) == 0
    got = bb.load(root)
    assert got["static"]["session-start"] == 40 and got["tasks"]["t0"]["run_id"] == "old"


def test_prewrite_refuses_path(tmp_path):
    bad = dict(STAMP, models={"root": "/etc/opus"})
    home, root = _setup(tmp_path, _full(), stamp=bad)
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()


def test_prewrite_accepts_bracket_model_name(tmp_path):
    home, root = _setup(tmp_path, _full(), stamp=dict(STAMP, models={"root": "opus[1m]"}))
    assert bb.record("r1", home, root, HEAD) == 0 and _file(root).exists()
    assert bb.load(root)["tasks"]["t0"]["stamp"]["models"] == {"root": "opus[1m]"}


def test_prewrite_refuses_white_space_in_model_name(tmp_path):
    home, root = _setup(tmp_path, _full(), stamp=dict(STAMP, models={"root": "opus [1m]"}))
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()


def test_prewrite_refuses_path_key(tmp_path, capsys):
    home, root = _setup(tmp_path, _full(), stamp=dict(STAMP, models={"/etc/opus": "opus"}))
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()
    err = capsys.readouterr().err
    assert "tasks.t0.stamp.models" in err and "/etc/opus" not in err


def test_prewrite_refuses_free_text(tmp_path, capsys):
    home, root = _setup(tmp_path, _full(), stamp=dict(STAMP, claude_code="the user asked me to fix it"))
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()
    err = capsys.readouterr().err
    assert "tasks.t0.stamp.claude_code" in err and "asked" not in err


@pytest.mark.parametrize("key", ["/agents/checker.md", "agents/../checker.md", "../checker.md"])
def test_prewrite_refuses_static_key(tmp_path, capsys, key):
    assert not bb._write(tmp_path, {}, {key: 1}) and not _file(tmp_path).exists()
    err = capsys.readouterr().err
    assert "static" in err and key not in err


def test_prewrite_writes_real_shapes(tmp_path):
    stamp = {"plugin": "1.10.8+6589a99b", "dirty": False, "models": {"root": "claude-opus-5-5"}, "claude_code": "2.1.341",
             "backend": "pane", "turn_limit": 60, "time_limit_s": 2400, "task_version": 2}
    reps = bb.repeats([_rec("nested-delegation", r) for r in (1, 2, 3)], WEIGHTS)
    entry = {"stamp": stamp, "run_id": "20261209T235322-044f", "repeats": reps}
    static = {"session-start": 1, "agents/checker.md": 2, "skills/finishing-a-development-branch/SKILL.md": 3, "total": 6}
    assert bb._write(tmp_path, {"nested-delegation": entry}, static) and _file(tmp_path).exists()


def test_prewrite_writes_repository_baseline(tmp_path):
    old = bb.load(REPO)
    assert old["static"] and bb._write(tmp_path, old["tasks"], old["static"])
    assert bb.load(tmp_path) == old


@pytest.mark.parametrize("field", ["account", "hostname"])  # O(1)
def test_prewrite_refuses_unknown_stamp_field(tmp_path, capsys, field):  # O(t)
    home, root = _setup(tmp_path, _full(), stamp=dict(STAMP, **{field: "madeup-token-7"}))  # O(t)
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()  # O(t)
    err = capsys.readouterr().err  # O(1)
    assert "tasks.t0.stamp.<key>" in err and "madeup-token-7" not in err  # O(len)


def test_prewrite_refuses_second_model_key(tmp_path, capsys):  # O(t)
    home, root = _setup(tmp_path, _full(), stamp=dict(STAMP, models={"root": "opus", "spare-key": "madeup-token-7"}))  # O(t)
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()  # O(t)
    err = capsys.readouterr().err  # O(1)
    assert "tasks.t0.stamp.models.<key>" in err and "spare-key" not in err and "madeup-token-7" not in err  # O(len)


def test_prewrite_drops_loaded_plugin_before_check(tmp_path):  # O(t)
    stamp = dict(STAMP, models={"root": "opus[1m]"}, loaded_plugin="1.9.9+abc1234")  # O(1)
    home, root = _setup(tmp_path, _full(), stamp=stamp)  # O(t)
    assert bb.record("r1", home, root, HEAD) == 0 and "loaded_plugin" not in bb.load(root)["tasks"]["t0"]["stamp"]  # O(k)


def test_prewrite_refuses_drive_static_key(tmp_path, capsys):  # O(1)
    assert not bb._write(tmp_path, {}, {"C:/fake/file.py": 1}) and not _file(tmp_path).exists()  # O(1)
    err = capsys.readouterr().err  # O(1)
    assert "static.<key>" in err and "fake" not in err  # O(len)


def test_comparable():
    assert bb.comparable({"models": {"root": "a"}}, {"models": {"root": "b"}}) == ["models"]
    assert bb.comparable(STAMP, dict(STAMP, dirty=True)) == []
    assert bb.comparable({"backend": "pane"}, {"backend": "thread"}) == ["backend"]
    assert bb.comparable({"task_version": 1}, {"task_version": 2}) == ["task_version"]
