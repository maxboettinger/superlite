"""The capability benchmark runner (tools/bench, `sl bench`): record, collect, run, score, gate, baseline and report."""
import _thread
import dataclasses
import itertools
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

import pytest

from tools.bench import (
    bench,
    bench_baseline as bb,
    bench_collect,
    bench_events,
    bench_gate as bg,
    bench_ledger,
    bench_offline,
    bench_process,
    bench_record,
    bench_record as br,
    bench_report,
    bench_rollup as rb,
    bench_run,
    bench_score,
    bench_session,
    bench_static,
    bench_stream as bs,
    bench_trial,
    bench_usage as bu,
)
from tools.bench.bench_baseline import Repeat
from tools.bench.bench_record import Call, Checkpoint, NodeRecord, RunManifest, TrialMeta, TrialRecord, Usage
from tools.bench.bench_rollup import rollup
from tools.bench.bench_static import context_bytes
from tools.golden import golden_seal


# --- from test_bench_baseline.py ------------------------------------------------------------------------------
# bench_baseline: repeats, the baseline file and its record rules; no model runs.

REPO = Path(__file__).resolve().parents[2]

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
    for t in TASKS:  # the checkout's release task list
        (root / "bench" / "capabilities" / "tasks" / t).mkdir(parents=True)
        (root / "bench" / "capabilities" / "tasks" / t / "task.json").write_text(json.dumps({"tier": "light"}))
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
    home, root = _setup(tmp_path, recs, tasks=["t0"])
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()
    assert "t1" in capsys.readouterr().err  # the missing tasks are named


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


@pytest.mark.parametrize("field", ["account", "hostname"])
def test_prewrite_refuses_unknown_stamp_field(tmp_path, capsys, field):
    home, root = _setup(tmp_path, _full(), stamp=dict(STAMP, **{field: "madeup-token-7"}))
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()
    err = capsys.readouterr().err
    assert "tasks.t0.stamp.<key>" in err and "madeup-token-7" not in err


def test_prewrite_refuses_second_model_key(tmp_path, capsys):
    home, root = _setup(tmp_path, _full(), stamp=dict(STAMP, models={"root": "opus", "spare-key": "madeup-token-7"}))
    assert bb.record("r1", home, root, HEAD) == 3 and not _file(root).exists()
    err = capsys.readouterr().err
    assert "tasks.t0.stamp.models.<key>" in err and "spare-key" not in err and "madeup-token-7" not in err


def test_prewrite_drops_loaded_plugin_before_check(tmp_path):
    stamp = dict(STAMP, models={"root": "opus[1m]"}, loaded_plugin="1.9.9+abc1234")
    home, root = _setup(tmp_path, _full(), stamp=stamp)
    assert bb.record("r1", home, root, HEAD) == 0 and "loaded_plugin" not in bb.load(root)["tasks"]["t0"]["stamp"]


def test_prewrite_refuses_drive_static_key(tmp_path, capsys):
    assert not bb._write(tmp_path, {}, {"C:/fake/file.py": 1}) and not _file(tmp_path).exists()
    err = capsys.readouterr().err
    assert "static.<key>" in err and "fake" not in err


def test_comparable():
    assert bb.comparable({"models": {"root": "a"}}, {"models": {"root": "b"}}) == ["models"]
    assert bb.comparable(STAMP, dict(STAMP, dirty=True)) == []
    assert bb.comparable({"backend": "pane"}, {"backend": "thread"}) == ["backend"]
    assert bb.comparable({"task_version": 1}, {"task_version": 2}) == ["task_version"]


# --- from test_bench_cli.py -----------------------------------------------------------------------------------
# `sl bench` command: parsing, exit codes, output shape and dispatch, with fake modules.

FIXTURE = REPO / "tests" / "bench" / "fixtures" / "ledger_run"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))


def fake_module(monkeypatch, name, **fns):
    mod = types.ModuleType(name)
    for k, v in fns.items():
        setattr(mod, k, v)
    monkeypatch.setitem(sys.modules, f"tools.bench.{name}", mod)
    return mod


def fake_run(monkeypatch, code=0, rid="r1"):
    calls = []

    def run(request, home, plugin, resume, *a, on_start=None, **k):
        calls.append((request, resume))
        if on_start and rid:
            on_start(rid)
        return code, rid

    fake_module(monkeypatch, "bench_run", run=run)
    return calls


@pytest.mark.usefixtures("home")
@pytest.mark.parametrize("argv", [["run", "--tier", "nope"], ["run"], ["bogus"], []])
def test_usage_error_exit_2(argv, monkeypatch):
    fake_run(monkeypatch)
    assert bench.main(argv) == 2


@pytest.mark.usefixtures("home")
def test_tier_and_task_exclusive(monkeypatch):
    fake_run(monkeypatch)
    assert bench.main(["run", "--tier", "light", "--task", "x"]) == 2


@pytest.mark.usefixtures("home")
def test_baseline_run_and_static_exclusive(monkeypatch):
    fake_module(monkeypatch, "bench_baseline", record=lambda *a: 0)
    assert bench.main(["baseline", "record", "--run", "r1", "--static"]) == 2
    assert bench.main(["baseline", "record"]) == 2


@pytest.mark.usefixtures("home")
def test_layer_command_zero_when_all_fail(monkeypatch):
    fake_run(monkeypatch, code=0)
    assert bench.main(["run", "--tier", "light", "--reps", "1"]) == 0


@pytest.mark.usefixtures("home")
def test_run_id_lines(monkeypatch, capsys):
    calls = fake_run(monkeypatch)
    assert bench.main(["run", "--tier", "release", "--resume"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "r1" and out[-1] == "run_id=r1"
    assert calls == [({"tier": "release", "reps": 3}, True)]


@pytest.mark.usefixtures("home")
def test_run_failure_exit_has_no_run_id(monkeypatch, capsys):
    fake_run(monkeypatch, code=3, rid=None)
    assert bench.main(["run", "--task", "route-build"]) == 3
    assert capsys.readouterr().out == ""


@pytest.mark.usefixtures("home")
def test_json_when_piped(tmp_path, capsys):
    run = tmp_path / "run"
    run.mkdir()
    stop = {"ev": "stop", "agent_id": "w1", "transcript": str(FIXTURE / "w1.jsonl")}
    (run / "metrics.jsonl").write_text(json.dumps(stop) + "\n")
    assert bench.main(["collect", "--run", str(run)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["nodes"] and "agents" in data["totals"]


@pytest.mark.usefixtures("home")
def test_plan_flag_every_leaf(monkeypatch):
    fake_run(monkeypatch)
    for argv in (["run", "--tier", "light"], ["gate", "--run", "r1"], ["collect", "--run", str(FIXTURE)], ["report"],
                 ["score", "--task", "t"], ["baseline", "record", "--static"]):
        args = bench.build_parser().parse_args([*argv, "--plan", "x"])
        assert args.plan == "x"


def git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


@pytest.mark.usefixtures("home")
def test_dispatch_gate(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    (repo / "f").write_text("x")
    git(repo, "add", "f")
    git(repo, "commit", "-m", "c")
    got = []
    fake_module(monkeypatch, "bench_gate", gate=lambda *a: got.append(a) or 1)
    monkeypatch.setattr(bench, "ROOT", repo)
    assert bench.main(["gate", "--run", "r1", "--accept"]) == 1
    run_id, home, root, head, clean, accept = got[0]
    assert (run_id, root, head, clean, accept) == ("r1", repo, git(repo, "rev-parse", "HEAD"), True, True)
    (repo / "f").write_text("y")
    bench.main(["gate", "--run", "r1"])
    assert got[1][4] is False and got[1][5] is False


@pytest.mark.usefixtures("home")
def test_no_git_root_exit_3(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    root = tmp_path / "nogit"
    root.mkdir()
    fake_module(monkeypatch, "bench_gate", gate=lambda *a: 0)
    monkeypatch.setattr(bench, "ROOT", root)
    assert bench.main(["gate", "--run", "r1"]) == 3
    err = capsys.readouterr().err
    assert str(root) in err and "not a git checkout" in err and "Traceback" not in err
    assert bench.main(["baseline", "record", "--run", "r1"]) == 3
    assert "not a git checkout" in capsys.readouterr().err


@pytest.mark.usefixtures("home")
def test_dispatch_others(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    root = tmp_path / "nogit"
    root.mkdir()
    monkeypatch.setattr(bench, "ROOT", root)
    monkeypatch.setattr(bench, "_git", lambda *a: "abc123\n")
    got = {}
    fake_module(monkeypatch, "bench_report", report=lambda home, last: got.setdefault("report", (home, last)) and {"t": {}})
    fake_module(monkeypatch, "bench_score", score=lambda *a: got.setdefault("score", a) and 0)
    fake_module(monkeypatch, "bench_baseline", record=lambda *a: got.setdefault("base", a) and 0)
    assert bench.main(["report", "--last", "4"]) == 0
    assert got["report"][1] == 4 and json.loads(capsys.readouterr().out) == {"t": {}}
    assert bench.main(["score", "--task", "tdd", "--reps", "2"]) == 0
    assert got["score"][:2] == ("tdd", 2)
    assert bench.main(["baseline", "record", "--run", "r9"]) == 0
    assert got["base"][0] == "r9"
    assert bench.main(["baseline", "record", "--static"]) == 0


@pytest.mark.usefixtures("home")
def test_task_request_carries_reps(monkeypatch):
    calls = fake_run(monkeypatch)
    assert bench.main(["run", "--task", "route-build", "--reps", "2"]) == 0
    assert bench.main(["run", "--task", "route-build"]) == 0
    assert calls == [({"task": "route-build", "reps": 2}, False), ({"task": "route-build", "reps": 1}, False)]


# --- from test_bench_collect.py -------------------------------------------------------------------------------
# Trial assembly: node merge across stream, session transcripts and run folders, call merge, hidden tests, checks, scoring.

MODEL = "claude-opus-5-5"
NULL = Usage(None, None, None, None, None, None)


def _u(**kw):
    u = {"input_tokens": 10, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 100, "output_tokens": 5}
    u.update(kw)
    return u


def _asst(mid, parent=None, content=None, **usage):
    return {"type": "assistant", "parent_tool_use_id": parent,
            "message": {"id": mid, "model": MODEL, "content": content or [{"type": "text", "text": "x"}], "usage": _u(**usage)}}


def _agent(tid, sub="general-purpose"):
    return [{"type": "tool_use", "id": tid, "name": "Agent", "input": {"prompt": "go", "subagent_type": sub}}]


def _init(sid="s1", plugin="/p"):
    return {"type": "system", "subtype": "init", "session_id": sid, "model": MODEL, "cwd": "/w",
            "plugins": [{"name": "superlite", "path": str(plugin)}]}


def _result(sid="s1", **mu):
    r = {"type": "result", "session_id": sid, "is_error": False, "num_turns": 1}
    if mu:
        r["modelUsage"] = {MODEL: mu}
    return r


def _write(path: Path, rows) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def _line(mid, content=None, model=MODEL, **usage):
    """A transcript line: final usage, one per message id."""
    return {"type": "assistant", "message": {"id": mid, "model": model, "content": content or [{"type": "text", "text": "x"}],
                                             "usage": _u(**usage)}}


def _sub(session: Path, aid: str, rows, meta=None) -> None:
    d = session.parent / session.stem / "subagents"
    _write(d / f"agent-{aid}.jsonl", rows)
    if meta is not None:
        (d / f"agent-{aid}.meta.json").write_text(json.dumps(meta), encoding="utf-8")


def _by(nodes):
    return {n.id: n for n in nodes}


def _task(tmp: Path, name="t-demo", check=None, hidden=None) -> Path:
    t = tmp / "tasks" / name
    t.mkdir(parents=True)
    (t / "task.json").write_text(json.dumps({"id": name, "version": 3, "capability": 1, "tier": "light"}), encoding="utf-8")
    (t / "checks.py").write_text(check or (
        "from tools.bench.bench_record import Checkpoint\n"
        "def check(workspace, stream, nodes, hidden):\n"
        "    return [Checkpoint('R1', True, 1.0, 1.0, True)]\n"), encoding="utf-8")
    if hidden is not None:
        (t / "hidden").mkdir()
        for k, v in hidden.items():
            (t / "hidden" / k).write_text(v, encoding="utf-8")
    return t


def _meta(plugin, process=None, reason=None, config_dir=None):
    return TrialMeta("r1", ("t-demo", 1, 2), {"plugin": "1.0+abc"}, process, reason, str(plugin), config_dir)


@pytest.fixture
def fast_runner(monkeypatch):
    """The hidden runner through this interpreter's pytest: same arguments, no `uv` download."""
    real = bench_collect._hidden_cmd

    def cmd(hidden, junit):
        full = real(hidden, junit)
        return [sys.executable, *full[full.index("python") + 1:]]

    monkeypatch.setattr(bench_collect, "_hidden_cmd", cmd)


@pytest.fixture
def trial(tmp_path, monkeypatch):
    """A stream with init and one root call, a work folder and a plugin checkout; find_transcript finds nothing."""
    plugin = tmp_path / "checkout"
    plugin.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    stream = _write(tmp_path / "stream.jsonl", [_init(plugin=plugin), _asst("m1"), _result()])
    monkeypatch.setattr(bench_collect.bench_session, "find_transcript", lambda *a: None)
    return stream, work, plugin


# merge_calls and node counts


def test_same_id_stream_and_transcript():
    nodes = [NodeRecord("root", None, 0, "root", "headless", None), NodeRecord("w1", "root", 2, "worker", "agent", None)]
    parts = [{"m1": Call("root", 4, Usage(10, 0, 0, 100, None, None))}, {"m1": Call("w1", 2, Usage(10, 0, 0, 90, 410, None))}]
    assert bench_collect.merge_calls(parts, nodes) == {"m1": Call("w1", 2, Usage(10, 0, 0, 100, 410, None))}


def test_same_depth_earlier_source_wins():
    nodes = [NodeRecord("a", None, 1, "x", "agent", None), NodeRecord("b", None, 1, "x", "agent", None)]
    parts = [{"m1": Call("a", 0, Usage(1, 0, 0, 0, None, None))}, {"m1": Call("b", 0, Usage(2, 0, 0, 0, 7, None))}]
    assert bench_collect.merge_calls(parts, nodes) == {"m1": Call("a", 0, Usage(2, 0, 0, 0, 7, None))}


def test_call_counts(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1", cache_read_input_tokens=50), _asst("m2", cache_read_input_tokens=0),
                                      _asst("m3", cache_read_input_tokens=60), _result()])
    nodes, _, _ = bench_collect.collect_nodes(s, [])
    root = _by(nodes)["s1"]
    assert (root.api_calls, root.cache_misses, root.intake_tokens) == (3, 1, 60)


def test_node_usage_from_calls(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1", content=_agent("tu1")), _result()])
    nodes, _, _ = bench_collect.collect_nodes(s, [])
    assert _by(nodes)["tu1"].usage == NULL
    assert _by(nodes)["s1"].usage.fresh_input == 10


# session transcripts


def test_session_fills_output(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1"), _result()])
    t = _write(tmp_path / "proj" / "s1.jsonl", [_line("m1", output_tokens=258)])
    nodes, _, _ = bench_collect.collect_nodes(s, [], t)
    assert _by(nodes)["s1"].usage.output == 258


def test_session_nodes_merge_by_id(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1", content=_agent("tu1", "general-purpose")), _asst("m2", parent="tu1"),
                                      _result()])
    t = _write(tmp_path / "proj" / "s1.jsonl", [_line("m1", content=_agent("tu1"))])
    _sub(t, "a1", [_line("m2", model="claude-sub-1")], {"toolUseId": "tu1", "agentType": "superlite:researcher"})
    run = tmp_path / "run"
    run.mkdir()
    (run / "fleet.json").write_text(json.dumps({"workers": {"tu1": {"role": "implementer", "collected": 2000}}}), encoding="utf-8")
    nodes, _, _ = bench_collect.collect_nodes(s, [run], t)
    assert sorted(n.id for n in nodes) == ["s1", "tu1"]
    child = _by(nodes)["tu1"]
    assert (child.role, child.launch, child.handoff_in_chars) == ("general-purpose", "agent", 2)
    assert (child.model, child.collected, child.parent, child.depth) == (MODEL, 2000, "s1", 1)


def test_missing_session_unknown(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1"), _result(inputTokens=10, cacheCreationInputTokens=0,
                                                                      cacheReadInputTokens=100, outputTokens=7)])
    nodes, session, totals = bench_collect.collect_nodes(s, [])
    root = _by(nodes)["s1"]
    assert root.usage.output is None
    assert (root.usage.fresh_input, root.usage.cache_write_5m, root.usage.cache_write_1h, root.usage.cache_read) == (10, 0, 0, 100)
    assert session is not None and session.output == 7
    assert (totals.unknown_nodes, totals.weighted_tokens, totals.accounting_gap) == (1, None, 0.0)


def test_node_without_meta_joins_stream_child(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1", content=_agent("tu1")), _asst("m3", parent="tu1"), _result()])
    t = _write(tmp_path / "proj" / "s1.jsonl", [_line("m1", content=_agent("tu1"))])
    _sub(t, "a81", [_line("m3", output_tokens=99, model="claude-sub-9")])
    nodes, _, _ = bench_collect.collect_nodes(s, [], t)
    assert sorted(n.id for n in nodes) == ["s1", "tu1"]
    child = _by(nodes)["tu1"]
    assert (child.usage.output, child.model, child.api_calls) == (99, MODEL, 1)


def test_parent_from_session(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1", content=_agent("tu1")), _asst("m6", parent="tu2"), _result()])
    t = _write(tmp_path / "proj" / "s1.jsonl", [_line("m1", content=_agent("tu1"))])
    _sub(t, "a1", [_line("m5", content=_agent("tu2"))], {"toolUseId": "tu1"})
    _sub(t, "a2", [_line("m6")], {"toolUseId": "tu2"})
    nodes, _, _ = bench_collect.collect_nodes(s, [], t)
    nested = _by(nodes)["tu2"]
    assert (nested.parent, nested.depth) == ("tu1", 2)


def test_fleet_node_under_root(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1"), _result()])
    run = tmp_path / "run"
    run.mkdir()
    (run / "fleet.json").write_text(json.dumps({"workers": {"L1": {"role": "lead", "sent": 1}}}), encoding="utf-8")
    nodes, _, _ = bench_collect.collect_nodes(s, [run])
    assert (_by(nodes)["L1"].parent, _by(nodes)["L1"].depth) == ("s1", 1)


def test_collect_nodes_run_folder_only(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "fleet.json").write_text(json.dumps({"workers": {"L1": {"role": "lead", "sent": 1}}}), encoding="utf-8")
    nodes, session, totals = bench_collect.collect_nodes(None, [run])
    assert [n.id for n in nodes] == ["L1"] and _by(nodes)["L1"].parent is None
    assert session is None and totals.unknown_nodes == 1


def test_session_gap_applied(tmp_path):
    s = _write(tmp_path / "s.jsonl", [_init(), _asst("m1"), _result(inputTokens=10, cacheCreationInputTokens=0,
                                                                      cacheReadInputTokens=103, outputTokens=5)])
    t = _write(tmp_path / "proj" / "s1.jsonl", [_line("m1")])
    nodes, _, totals = bench_collect.collect_nodes(s, [], t)
    assert totals.accounting_gap == pytest.approx(3 / 103)
    assert (totals.usage, totals.weighted_tokens, totals.unknown_nodes) == (NULL, None, len(nodes))


# collect_trial


def test_trial_finds_transcript(tmp_path, trial, monkeypatch):
    stream, work, plugin = trial
    t = _write(tmp_path / "proj" / "s1.jsonl", [_line("m1", output_tokens=258)])
    asked, got = [], []
    monkeypatch.setattr(bench_collect.bench_session, "find_transcript", lambda *a: asked.append(a) or t)
    real = bench_collect.collect_nodes
    monkeypatch.setattr(bench_collect, "collect_nodes", lambda st, rd, se=None: got.append(se) or real(st, rd, se))
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path), _meta(plugin, config_dir="/cfg"), {})
    assert asked == [("s1", work, "/cfg")] and got == [t]
    assert _by(rec.nodes)["s1"].usage.output == 258
    assert rec.session is None


def test_record_fields(tmp_path, trial):
    stream, work, plugin = trial
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path), _meta(plugin), {})
    assert (rec.run_id, rec.task, rec.repeat, rec.attempt, rec.task_version, rec.capability, rec.tier) == (
        "r1", "t-demo", 1, 2, 3, 1, "light")
    assert (rec.score, rec.status, rec.invalid_reason) == (1.0, "success", None)
    assert rec.stamp["loaded_plugin"] == str(plugin)


def test_session_stored(tmp_path, monkeypatch):
    plugin = tmp_path / "checkout"
    plugin.mkdir()
    stream = _write(tmp_path / "s.jsonl", [_init(plugin=plugin), _asst("m1"), _result(inputTokens=10, outputTokens=5)])
    monkeypatch.setattr(bench_collect.bench_session, "find_transcript", lambda *a: None)
    rec = bench_collect.collect_trial(stream, [], tmp_path, _task(tmp_path), _meta(plugin), {})
    assert rec.session is not None and (rec.session.fresh_input, rec.session.output) == (10, 5)


def test_checks_loaded_by_path(tmp_path, trial):
    stream, work, plugin = trial
    check = ("from tools.bench.bench_record import Checkpoint\n"
             "def check(workspace, stream, nodes, hidden):\n"
             "    return [Checkpoint(__name__, True, 1.0, 1.0, False)]\n")
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path, check=check), _meta(plugin), {})
    assert rec.checkpoints[0].id == "bench_task_t-demo_checks"
    assert "bench_task_t-demo_checks" not in sys.modules


def test_check_gets_transcripts(tmp_path, trial):
    stream, work, plugin = trial
    run = tmp_path / "run"
    run.mkdir()
    (run / "fleet.json").write_text(json.dumps({"workers": {"w1": {"role": "implementer"}, "w2": {"role": "implementer"}}}),
                                    encoding="utf-8")
    t1 = _write(tmp_path / "tx" / "w1s.jsonl", [_line("m9")])
    stops = [{"ev": "stop", "agent_id": "w1", "transcript": str(t1), "t": 5},
             {"ev": "stop", "agent_id": "w2", "transcript": str(tmp_path / "tx" / "gone.jsonl"), "t": 6}]
    _write(run / "metrics.jsonl", stops)
    out = tmp_path / "seen.json"
    five = ("import json\nfrom tools.bench.bench_record import Checkpoint\n"
            "def check(workspace, stream, nodes, hidden, transcripts):\n"
            f"    open({str(out)!r}, 'w').write(json.dumps(transcripts))\n"
            "    return [Checkpoint('C1', True, 1.0, 1.0, True)]\n")
    rec = bench_collect.collect_trial(stream, [run], work, _task(tmp_path, "five", check=five), _meta(plugin), {})
    assert json.loads(out.read_text()) == {"w1": t1.read_text()}
    assert rec.status == "success"
    four = bench_collect.collect_trial(stream, [run], work, _task(tmp_path, "four"), _meta(plugin), {})
    assert four.status == "success"


def test_collect_s_recorded(tmp_path, trial):
    stream, work, plugin = trial
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path), _meta(plugin), {})
    assert isinstance(rec.collect_s, float) and rec.collect_s >= 0


def test_collector_error_nulls(tmp_path, trial, monkeypatch, capsys):
    stream, work, plugin = trial

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(bench_collect, "collect_nodes", boom)
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path), _meta(plugin), {})
    assert "boom" in capsys.readouterr().err
    assert rec.nodes and all(n.usage == NULL for n in rec.nodes)
    totals = rollup(rec.nodes, {}, rec.session)
    assert (totals.usage, totals.weighted_tokens) == (NULL, None)
    assert (rec.status, rec.score) == ("success", 1.0)


def test_root_process_in_totals(tmp_path, trial):
    stream, work, plugin = trial
    proc = {"cpu_s": 1.5, "peak_mem_bytes": 7, "method": "exit"}
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path), _meta(plugin, process=proc), {})
    root = _by(rec.nodes)["s1"]
    assert (root.cpu_s, root.peak_mem_bytes, root.method) == (1.5, 7, "exit")
    totals = rollup(rec.nodes, {}, rec.session)
    assert (totals.cpu_s, totals.peak_mem_bytes) == (1.5, 7)


def test_foreign_plugin_invalid(tmp_path, trial):
    stream, work, _ = trial
    other = tmp_path / "other"
    other.mkdir()
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path), _meta(other), {})
    assert (rec.status, rec.score, rec.invalid_reason) == ("invalid", None, "plugin")


def test_invalid_reason_passes(tmp_path, trial):
    stream, work, plugin = trial
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path), _meta(plugin, reason="account"), {})
    assert (rec.status, rec.invalid_reason) == ("invalid", "account")


_RAISING_CHECK = ("def check(workspace, stream, nodes, hidden):\n"
                  "    raise AttributeError('boom')\n")


def test_raising_check_invalid(tmp_path, trial, capsys):
    stream, work, plugin = trial
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path, check=_RAISING_CHECK), _meta(plugin), {})
    assert (rec.status, rec.invalid_reason, rec.checkpoints, rec.score) == ("invalid", "check error", [], None)
    assert capsys.readouterr().err == "bench collect: check: AttributeError: boom\n"


def test_raising_check_keeps_earlier_reason(tmp_path, trial):
    stream, work, _ = trial
    other = tmp_path / "other"
    other.mkdir()
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path, check=_RAISING_CHECK), _meta(other), {})
    assert (rec.status, rec.invalid_reason, rec.checkpoints) == ("invalid", "plugin", [])


def test_raising_check_message_cut(tmp_path, trial, capsys):
    stream, work, plugin = trial
    check = ("def check(workspace, stream, nodes, hidden):\n"
             "    yield None\n"
             "    raise ValueError('y' * 500)\n")
    rec = bench_collect.collect_trial(stream, [], work, _task(tmp_path, check=check), _meta(plugin), {})
    assert (rec.status, rec.checkpoints) == ("invalid", [])
    assert capsys.readouterr().err == f"bench collect: check: ValueError: {'y' * 200}\n"


# hidden tests


def test_hidden_cmd_shape(tmp_path):
    cmd = bench_collect._hidden_cmd(tmp_path / "hidden", tmp_path / "j.xml")
    assert cmd == ["uv", "run", "--no-project", "--with", "pytest", "python", "-m", "pytest", str(tmp_path / "hidden"), "-q",
                   "-p", "no:cacheprovider", f"--junitxml={tmp_path / 'j.xml'}"]
    assert bench_collect.HIDDEN_TIMEOUT_S == 900


def test_no_hidden_folder(tmp_path):
    assert bench_collect.run_hidden(_task(tmp_path), tmp_path) == {}


def test_hidden_results(tmp_path, fast_runner, capfd):
    task = _task(tmp_path, hidden={"pytest.ini": "[pytest]\npython_files = h_*.py\npython_functions = a b c\n",
                                   "h_one.py": "def a():\n    pass\ndef b():\n    pass\ndef c():\n    assert False\n"})
    work = tmp_path / "work"
    work.mkdir()
    assert bench_collect.run_hidden(task, work) == {"a": True, "b": True, "c": False}
    out = capfd.readouterr().out
    assert "passed" not in out and "failed" not in out


def test_hidden_gets_work_on_path(tmp_path, fast_runner):
    task = _task(tmp_path, hidden={"test_mod.py": "import solution\ndef test_x():\n    assert solution.V == 1\n"})
    work = tmp_path / "work"
    work.mkdir()
    (work / "solution.py").write_text("V = 1\n", encoding="utf-8")
    assert bench_collect.run_hidden(task, work) == {"test_x": True}


def _gone(pgid: int, within: float) -> bool:
    end = time.monotonic() + within
    while time.monotonic() < end:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        time.sleep(0.1)
    return False


@pytest.mark.skipif(os.name == "nt", reason="process groups are POSIX")
def test_hidden_timeout_no_credit(tmp_path, trial, fast_runner, monkeypatch):
    stream, work, plugin = trial
    hang = ("import subprocess, time\n"
            "def test_hang():\n"
            "    subprocess.Popen(['sleep', '30'])\n"
            "    time.sleep(60)\n")
    task = _task(tmp_path, hidden={"test_hang.py": hang})
    monkeypatch.setattr(bench_collect, "HIDDEN_TIMEOUT_S", 1)
    pids: list[int] = []
    real_popen = subprocess.Popen

    class Spy(real_popen):  # type: ignore[misc,valid-type]
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            pids.append(self.pid)

    monkeypatch.setattr(bench_process.subprocess, "Popen", Spy)
    assert bench_collect.run_hidden(task, work) == {}
    assert pids and _gone(pids[0], 5)
    rec = bench_collect.collect_trial(stream, [], work, task, _meta(plugin), {})
    assert rec.status != "invalid" and rec.invalid_reason is None
    assert all(_gone(p, 5) for p in pids)


def test_hidden_runner_missing_invalid(tmp_path, trial, monkeypatch):
    stream, work, plugin = trial
    task = _task(tmp_path, hidden={"test_h.py": "def test_a():\n    pass\n"})
    monkeypatch.setattr(bench_collect.bench_process, "run_measured",
                        lambda *a, **k: {"returncode": 0, "cpu_s": 0.0, "peak_mem_bytes": 0, "method": "exit", "timed_out": False})
    rec = bench_collect.collect_trial(stream, [], work, task, _meta(plugin), {})
    assert (rec.status, rec.invalid_reason, rec.score) == ("invalid", "hidden runner", None)


def test_hidden_runner_oserror_invalid(tmp_path, trial, monkeypatch):
    stream, work, plugin = trial
    task = _task(tmp_path, hidden={"test_h.py": "def test_a():\n    pass\n"})

    def missing(*a, **k):
        raise FileNotFoundError("uv")

    monkeypatch.setattr(bench_collect.bench_process, "run_measured", missing)
    rec = bench_collect.collect_trial(stream, [], work, task, _meta(plugin), {})
    assert (rec.status, rec.invalid_reason) == ("invalid", "hidden runner")


# trial_trees: the tree that holds the work

FLEET_EXEC = REPO / "bench" / "capabilities" / "tasks" / "fleet-exec"


def _g(cwd: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout


def _repo(path: Path, start: Path | None = None) -> Path:
    """A repository on `main` with one start commit, as `bench_trial.make_work` leaves it."""
    if start is not None:
        shutil.copytree(start, path)
    path.mkdir(parents=True, exist_ok=True)
    _g(path, "init", "-q", "-b", "main")
    _g(path, "add", "-A")
    _g(path, "commit", "-q", "--allow-empty", "-m", "start")
    return path


def _tree(work: Path, name: str) -> Path:
    """A worktree the model makes with `sl worktree ensure`: `<work>/.claude/worktrees/superlite-<name>`."""
    wt = work / ".claude" / "worktrees" / f"superlite-{name}"
    _g(work, "worktree", "add", "-q", str(wt), "-b", f"superlite/{name}")
    return wt


def _commit(tree: Path, name: str, text: str = "x\n") -> None:
    (tree / name).write_text(text, encoding="utf-8")
    _g(tree, "add", name)
    _g(tree, "commit", "-q", "-m", name)


def _res(paths) -> list[Path]:
    return [Path(p).resolve() for p in paths]


def test_trial_trees_ended_run(tmp_path):
    work = _repo(tmp_path / "work")
    wt = _tree(work, "textkit")
    _commit(wt, "a.py")
    _commit(wt, "b.py")
    (wt / ".superlite").mkdir()
    judged, run_dirs, archive = bench_collect.trial_trees(work, [work])
    assert judged.resolve() == wt.resolve()
    assert _res(run_dirs) == _res([work / ".superlite", wt / ".superlite"])
    assert archive.resolve() == (work / ".superlite" / "runs").resolve()


def _test_tree(checkout: Path, name: str) -> Path:
    """A detached test tree as `run_tests` makes it: `<checkout>/.superlite/trees/<name>`."""
    tt = checkout / ".superlite" / "trees" / name
    _g(checkout, "worktree", "add", "-q", "--detach", str(tt))
    return tt


def test_trial_trees_skips_test_tree_of_session_tree(tmp_path):
    work = _repo(tmp_path / "work")
    wt = _tree(work, "textkit")
    _commit(wt, "a.py")
    _commit(wt, "b.py")
    tt = _test_tree(wt, "worker-x")
    _commit(tt, "c.py")
    judged, run_dirs, _ = bench_collect.trial_trees(work, [work])
    assert judged.resolve() == wt.resolve()
    assert (tt / ".superlite").resolve() not in set(_res(run_dirs))
    assert all(".superlite/trees" not in str(d) for d in _res(run_dirs))


def test_trial_trees_skips_test_tree_of_work(tmp_path):
    work = _repo(tmp_path / "work")
    tt = _test_tree(work, "worker-x")
    _commit(tt, "c.py")
    (tt / ".superlite").mkdir(exist_ok=True)
    judged, run_dirs, _ = bench_collect.trial_trees(work, [work])
    assert judged == work
    assert _res(run_dirs) == _res([work / ".superlite"])


def test_trial_trees_tree_from_setup(tmp_path):
    work = _repo(tmp_path / "work")
    wt = _tree(work, "plan")
    _commit(wt, "a.py")
    judged, run_dirs, _ = bench_collect.trial_trees(work, [work, wt])
    assert judged == work and _res(run_dirs) == _res([work / ".superlite"])


def test_trial_trees_uncommitted_work(tmp_path):
    work = _repo(tmp_path / "work")
    idle = _tree(work, "idle")
    (idle / ".superlite").mkdir()
    (idle / ".superlite" / "metrics.jsonl").write_text("{}\n")
    busy = _tree(work, "busy")
    (busy / "slugify.py").write_text("x\n")
    judged, run_dirs, _ = bench_collect.trial_trees(work, [work])
    assert judged.resolve() == busy.resolve()
    assert set(_res(run_dirs)) == set(_res([work / ".superlite", idle / ".superlite", busy / ".superlite"]))


def test_trial_trees_most_commits_wins(tmp_path):
    work = _repo(tmp_path / "work")
    one, two = _tree(work, "one"), _tree(work, "two")
    _commit(two, "a.py")
    _commit(two, "b.py")
    _commit(one, "c.py")
    assert bench_collect.trial_trees(work, [work])[0].resolve() == two.resolve()


def _fleet_stop(wid: str, t: int, transcript: Path) -> dict:
    return {"ev": "stop", "t": t, "agent_id": wid, "type": "fleet:superlite:implementer", "transcript": str(transcript)}


def test_collect_trial_judges_worktree(tmp_path, fast_runner, monkeypatch):
    """The first live fleet-exec trial: the model built both tasks in a worktree it made, ran `orchestrator end` (the
    stop records moved to `<work>/.superlite/runs/<id>`) and `fleet off` (no `fleet.json` left); `<work>` stayed at the
    start commit."""
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    plugin = tmp_path / "checkout"
    plugin.mkdir()
    work = _repo(tmp_path / "work", FLEET_EXEC / "start")
    wt = _tree(work, "textkit")
    _commit(wt, "slugify.py", "import re\n\ndef slugify(s):\n    return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')\n")
    _commit(wt, "wordcount.py", "import re\nfrom collections import Counter\n\n"
                                "def word_count(s):\n    return dict(Counter(re.findall(r'[a-z0-9]+', s.lower())))\n")
    gone = tmp_path / "tx" / "gone.jsonl"
    dest = work / ".superlite" / "runs" / "20261209-224525-superlite-textkit"
    stops = [_fleet_stop("W3", 3000, gone), _fleet_stop("W2", 4000, gone), _fleet_stop("W4", 5000, gone)]
    _write(dest / "metrics.jsonl", stops)
    (dest / "run.json").write_text(json.dumps({"id": dest.name, "worktree": str(wt)}), encoding="utf-8")
    reports = wt / ".superlite" / "fleet" / "reports"
    reports.mkdir(parents=True)
    for label, wid, role, status in (("T1", "W3", "implementer", "DONE"), ("T2", "W2", "implementer", "DONE"),
                                     ("review-section-slugify", "W4", "package-reviewer", "APPROVED")):
        (reports / f"{label}.json").write_text(json.dumps({"id": wid, "label": label, "role": role, "status": status}))
    stream = _write(tmp_path / "stream.jsonl", [_init(plugin=plugin), _asst("m1"), _result()])
    asked = []
    monkeypatch.setattr(bench_collect.bench_session, "find_transcript", lambda *a: asked.append(a))
    rec = bench_collect.collect_trial(stream, [work / ".superlite"], work, FLEET_EXEC, _meta(plugin), {}, before=[work])
    assert {c.id: c.passed for c in rec.checkpoints} == {"F1": True, "F2": True, "F3": True, "F4": True}
    assert (rec.score, rec.status) == (1.0, "success")
    assert [a[1] for a in asked] == [work]  # the root transcript is found from the folder the session started in
    assert _by(rec.nodes)["r2:W2"].launch == "fleet" and _by(rec.nodes)["r2:W3"].stopped == 3000  # a new tree's run


NESTED = REPO / "bench" / "capabilities" / "tasks" / "nested-delegation"


def _cwd_session(path: Path, cwd: Path, mid: str) -> Path:
    """A session transcript whose rows record `cwd`, as Claude Code writes them."""
    return _write(path, [{"type": "mode", "mode": "normal"},
                         {"type": "user", "cwd": str(cwd), "message": {"role": "user", "content": "go"}},
                         {"type": "assistant", "cwd": str(cwd), "message": {"id": mid, "model": MODEL, "content": [{"type": "text", "text": "x"}],
                                                                           "usage": _u()}}])


def _report(folder: Path, label: str, wid: str, role: str, status: str) -> None:
    d = folder / "fleet" / "reports"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{label}.json").write_text(json.dumps({"status": status, "id": wid, "label": label, "role": role, "source": "transcript",
                                                 "report": f".superlite/fleet/reports/{label}.md"}), encoding="utf-8")


def test_collect_trial_nested_after_fleet_off(tmp_path, fast_runner, monkeypatch):
    """The second live nested-delegation trial: the plan worktree existed at launch, the root ran `fleet stop W1; fleet
    off` (no `fleet.json` names the lead's run folder), the lead ran `fleet stop --all`, `finish` and `orchestrator end`
    (its stop records moved to `<work>/.superlite/runs/<id>`): the lead's workers are still found, so C4 passes."""
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    plugin = tmp_path / "checkout"
    plugin.mkdir()
    work = _repo(tmp_path / "work", NESTED / "start")
    wt = work / ".claude" / "worktrees" / "nested-plan"
    _g(work, "worktree", "add", "-q", str(wt), "-b", "nested-plan")
    rsd, lsd = work / ".superlite", wt / ".superlite"
    tx = tmp_path / "projects"
    lead = _cwd_session(tx / "lead.jsonl", wt, "lm1")
    _write(rsd / "metrics.jsonl", [{"ev": "stop", "t": 9000, "agent_id": "W1", "type": "fleet:lead", "transcript": str(lead),
                                    "last": "Status: DONE", "bg": False}])
    _report(rsd, "lead-nested-plan", "W1", "lead", "DONE_WITH_CONCERNS")
    _report(lsd, "T1", "W1", "implementer", "DONE")
    _report(lsd, "T2", "W1", "implementer", "DONE")
    _report(lsd, "review-cart", "W2", "package-reviewer", "APPROVED")
    dest = rsd / "runs" / "20261209-233619-nested-plan"
    _write(dest / "metrics.jsonl", [{"ev": "stop", "t": 1000 + i, "agent_id": w, "type": f"fleet:{a}",
                                     "transcript": str(_cwd_session(tx / f"{w}.jsonl", wt, f"m{w}")), "last": "", "bg": False}
                                    for i, (w, a) in enumerate((("W1", "superlite:implementer"), ("W2", "superlite:package-reviewer")))])
    (dest / "run.json").write_text(json.dumps({"id": dest.name, "worktree": str(wt)}), encoding="utf-8")
    stream = _write(tmp_path / "stream.jsonl", [_init(plugin=plugin), _asst("m1"), _result()])
    monkeypatch.setattr(bench_collect.bench_session, "find_transcript", lambda *a: None)
    rec = bench_collect.collect_trial(stream, [rsd], work, NESTED, _meta(plugin), {}, before=[work, wt])
    assert {c.id: c.passed for c in rec.checkpoints}["C4"] is True
    ids = _by(rec.nodes)
    assert (ids["W1"].launch, ids["W1"].depth, ids["W1"].parent) == ("lead", 1, "s1")
    assert {n.id for n in rec.nodes if n.parent == "W1"} == {"W1/W1", "W1/W2"} and ids["W1/W2"].depth == 2


def _fleet_json(sd: Path, workers: dict) -> None:
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"workers": workers}), encoding="utf-8")


def test_trial_lead_of_new_tree_owns_other_new_tree(tmp_path):
    """A lead started from new tree A runs in new tree B: B is read once, through the lead."""
    work = _repo(tmp_path / "work")
    a, b = _tree(work, "a"), _tree(work, "b")
    _fleet_json(a / ".superlite", {"L1": {"role": "lead", "lead_sd": str(b / ".superlite"), "sent": 1}})
    _fleet_json(b / ".superlite", {"W1": {"role": "implementer", "sent": 2}})
    tx = _cwd_session(tmp_path / "tx" / "w1.jsonl", b, "bm1")
    _write(b / ".superlite" / "metrics.jsonl", [_fleet_stop("W1", 3000, tx)])
    _, run_dirs, archive = bench_collect.trial_trees(work, [work])
    nodes, _, _ = bench_collect.collect_nodes(None, run_dirs, None, archive)
    lead = next(n for n in nodes if n.launch == "lead")
    workers = [n for n in nodes if n.launch == "fleet"]
    assert len(workers) == 1 and workers[0].parent == lead.id and workers[0].stopped == 3000
    assert list(bench_collect._transcripts(run_dirs, archive).values()).count(tx.read_text(encoding="utf-8")) == 1


def test_trial_same_worker_id_in_two_runs(tmp_path):
    """The work folder's run and a new tree's run both hold `W1`: two nodes, the new tree's scoped `r2:`."""
    work = _repo(tmp_path / "work")
    wt = _tree(work, "a")
    t1 = _write(tmp_path / "tx" / "one.jsonl", [_line("a1", input_tokens=11)])
    t2 = _write(tmp_path / "tx" / "two.jsonl", [_line("b1", input_tokens=22)])
    for sd, t in ((work / ".superlite", t1), (wt / ".superlite", t2)):
        _fleet_json(sd, {"W1": {"role": "implementer", "sent": 1}})
        _write(sd / "metrics.jsonl", [_fleet_stop("W1", 3000, t)])
    _, run_dirs, archive = bench_collect.trial_trees(work, [work])
    nodes, _, _ = bench_collect.collect_nodes(None, run_dirs, None, archive)
    ids = _by(nodes)
    assert {"W1", "r2:W1"} <= set(ids)
    assert (ids["W1"].usage.fresh_input, ids["r2:W1"].usage.fresh_input) == (11, 22)
    texts = bench_collect._transcripts(run_dirs, archive)
    assert texts == {"W1": t1.read_text(encoding="utf-8"), "r2:W1": t2.read_text(encoding="utf-8")}


def test_trial_two_leads_claim_one_run_folder(tmp_path):
    """The work folder's lead (through `lead_sd`) and a new tree's lead (through its transcript's working directory) both
    run in tree C: the work folder's run owns C, so C's one stopped worker is one node with one transcript and F1 fails."""
    work = _repo(tmp_path / "work")
    a, c = _tree(work, "a"), _tree(work, "c")
    _fleet_json(work / ".superlite", {"L1": {"role": "lead", "lead_sd": str(c / ".superlite"), "sent": 1}})
    lead = _cwd_session(tmp_path / "tx" / "lead.jsonl", c, "lm1")
    _write(a / ".superlite" / "metrics.jsonl", [{"ev": "stop", "t": 2000, "agent_id": "L1", "type": "fleet:lead",
                                                 "transcript": str(lead)}])
    _fleet_json(c / ".superlite", {"W1": {"role": "implementer", "sent": 2}})
    tx = _cwd_session(tmp_path / "tx" / "w1.jsonl", c, "cm1")
    _write(c / ".superlite" / "metrics.jsonl", [_fleet_stop("W1", 3000, tx)])
    _, run_dirs, archive = bench_collect.trial_trees(work, [work])
    nodes, _, _ = bench_collect.collect_nodes(None, run_dirs, None, archive)
    assert [(n.id, n.parent) for n in nodes if n.launch == "fleet"] == [("L1/W1", "L1")]
    assert {n.id for n in nodes if n.launch == "lead"} == {"L1", "r2:L1"}  # the later lead stays a node
    texts = bench_collect._transcripts(run_dirs, archive)
    assert texts == {"r2:L1": lead.read_text(encoding="utf-8"), "L1/W1": tx.read_text(encoding="utf-8")}
    checks = bench_events.load_module(FLEET_EXEC / "checks.py")
    assert {cp.id: cp.passed for cp in checks.check(work, "", nodes, {})}["F1"] is False


# --- from test_bench_events.py --------------------------------------------------------------------------------
# bench_events: the flat event view of a stream, first_index and the task module loader.

def _line_events(blocks: list, mid: str = "m1", parent: str | None = None) -> dict:
    return {"type": "assistant", "parent_tool_use_id": parent, "message": {"id": mid, "content": blocks}}


def _stream(*rows: dict) -> str:
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def _tool(name: str, inp: dict, i: str = "t") -> dict:
    return {"type": "tool_use", "id": i, "name": name, "input": inp}


def test_events_and_first_index():
    text = _stream(
        _line_events([_tool("Skill", {"skill": "superlite:brainstorming"}, "a")], "m1"),
        _line_events([_tool("Edit", {"file_path": "x"}, "b")], "m1"),
    )
    evs = bench_events.events(text)
    assert evs[0] == bench_events.Event(0, "tool", "Skill", {"skill": "superlite:brainstorming"}, "", 1)
    assert evs[1].name == "Edit" and evs[1].i == 1
    assert bench_events.first_index(evs, "tool", {"Edit", "Write"}) == 1
    assert bench_events.first_index(evs, "tool", {"Bash"}) is None


def test_turn_numbers():
    text = _stream(_line_events([_tool("Read", {}, "a")], "m1"), _line_events([_tool("Read", {}, "b")], "m2"))
    assert [e.turn for e in bench_events.events(text)] == [1, 2]


def test_assistant_text():
    evs = bench_events.events(_stream(_line_events([{"type": "text", "text": "hello"}])))
    assert [(e.kind, e.text, e.name) for e in evs] == [("text", "hello", "")]


def test_bad_lines_skipped():
    assert bench_events.events("not json\n\n[1]\n") == []


def test_two_checks_no_collision(tmp_path):
    mods = []
    for tid in ("alpha", "beta"):
        d = tmp_path / tid
        d.mkdir()
        (d / "checks.py").write_text(f"NAME = {tid!r}\n")
        mods.append(bench_events.load_module(d / "checks.py"))
    assert [m.NAME for m in mods] == ["alpha", "beta"]
    assert mods[0].__name__ == "bench_task_alpha_checks"
    assert "checks" not in sys.modules


def test_pyproject_excludes_tasks():
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    ty_part = text.split("[tool.ty.src]")[1].split("[[tool.ty.overrides]]")[0]
    ruff_part = text.split("[tool.ruff]")[1].split("[tool.ruff.lint]")[0]
    assert '    "bench/capabilities/tasks/**",\n' in ty_part
    assert '    "bench/capabilities/tasks",\n' in ruff_part


def test_rel_path_under_workspace(tmp_path):
    ws = tmp_path / ".superlite" / "bench" / "runs" / "r1" / "x.1.1" / "work"
    assert bench_events.rel_path(ws, str(ws / "src" / "greet.py")) == "src/greet.py"
    assert bench_events.rel_path(ws, str(ws / "greet.py")) == "greet.py"
    assert bench_events.rel_path(ws, "docs/plans/x.md") == "docs/plans/x.md"
    assert bench_events.rel_path(ws, "docs\\plans\\x.md") == "docs/plans/x.md"


def test_rel_path_symlinked_tmp(tmp_path):
    real = tmp_path / "real"
    (real / "work").mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    assert bench_events.rel_path(link / "work", str(real / "work" / "a" / "b.py")) == "a/b.py"
    assert bench_events.rel_path(real / "work", str(link / "work" / "a" / "b.py")) == "a/b.py"


def test_rel_path_outside_unchanged(tmp_path):
    ws = tmp_path / "work"
    ws.mkdir()
    outside = str(tmp_path / "other" / "x.py")
    assert bench_events.rel_path(ws, outside) == outside.replace("\\", "/")
    assert bench_events.rel_path(ws, "") == ""
    assert bench_events.rel_path(ws, str(tmp_path / "work2" / "x.py")) == str(tmp_path / "work2" / "x.py").replace("\\", "/")


# --- from test_bench_gate.py ----------------------------------------------------------------------------------
# bench_gate: verdicts A1 and A2, the guard, the Wilson text and the release gate with A3; no model runs.

FIVE = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output")
WEIGHTS_GATE = {"models": {"m": {k: 1 for k in FIVE}}}


def _green(root: Path) -> dict[str, list[Checkpoint]]:
    return {k: [Checkpoint(f"{k[0].upper()}1", True, 1.0, 1.0, False)] for k in ("dispatch-order", "resume", "corrections")}


@pytest.fixture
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


@pytest.mark.usefixtures("offline")
def test_identical_never_alarms():
    for statuses in (["success"] * 3, ["failure"] * 3, ["success", "partial", "failure"], ["partial"] * 3):
        reps = [_r(s) for s in statuses]
        assert bg.verdict(reps, [_r(s) for s in statuses]) == "ok"
        assert bg.guard({"t": reps}, {"t": [_r(s) for s in statuses]}) == []


@pytest.mark.usefixtures("offline")
def test_a1_minimal():
    assert bg.verdict([_r()] * 3, [_r("failure")] * 3) == "A1"
    assert bg.verdict([_r()] * 3, [_r("failure"), _r("failure"), _r()]) == "ok"
    assert bg.verdict([_r(), _r(), _r("partial")], [_r("failure")] * 3) == "ok"


@pytest.mark.usefixtures("offline")
def test_a2_minimal():
    base = [_r(tokens=90.0), _r(tokens=100.0), _r(tokens=95.0)]
    assert bg.verdict(base, [_r(tokens=201.0)] * 3) == "A2"
    assert bg.verdict(base, [_r(tokens=200.0)] * 3) == "ok"
    assert bg.verdict(base, [_r(tokens=100.0), _r(tokens=201.0), _r(tokens=300.0)]) == "A2"
    assert bg.verdict([_r(work=10.0)] * 3, [_r(work=20.1)] * 3) == "A2"
    assert bg.verdict([_r(work=10.0)] * 3, [_r(work=20.0)] * 3) == "ok"


@pytest.mark.usefixtures("offline")
def test_a2_only_all_success():
    assert bg.verdict([_r(), _r(), _r("partial")], [_r(tokens=900.0)] * 3) == "ok"
    assert bg.verdict([_r()] * 3, [_r(tokens=900.0), _r(tokens=900.0), _r("partial", tokens=900.0)]) == "ok"


@pytest.mark.usefixtures("offline")
def test_a2_null_tokens_uses_work_time():
    base = [_r(tokens=100.0, work=10.0)] * 3
    assert bg.verdict(base, [_r(tokens=None, work=10.0)] * 3) == "ok"
    assert bg.verdict(base, [_r(tokens=None, work=30.0)] * 3) == "A2"
    assert bg.verdict([_r(tokens=None, work=10.0)] * 3, [_r(tokens=900.0, work=10.0)] * 3) == "ok"


@pytest.mark.usefixtures("offline")
def test_a2_both_null_inconclusive():
    assert bg.verdict([_r(tokens=100.0, work=10.0)] * 3, [_r(tokens=None, work=None)] * 3) == "inconclusive"
    assert bg.verdict([_r(tokens=None, work=None)] * 3, [_r(tokens=100.0, work=10.0)] * 3) == "inconclusive"


@pytest.mark.usefixtures("offline")
def test_unknown_nodes_inconclusive():
    base = [_r(tokens=100.0, work=None)] * 3
    assert bg.verdict(base, [_r(tokens=900.0, work=None, unknown=1)] * 3) == "inconclusive"
    assert bg.verdict([_r(tokens=100.0, work=None, unknown=2)] * 3, [_r(tokens=100.0, work=None)] * 3) == "inconclusive"
    assert bg.verdict([_r(tokens=100.0, work=10.0)] * 3, [_r(tokens=900.0, work=10.0, unknown=1)] * 3) == "ok"


@pytest.mark.usefixtures("offline")
def test_no_baseline():
    assert bg.verdict([], [_r()] * 3) == "no baseline"


@pytest.mark.usefixtures("offline")
def test_guard_rate_lower():
    assert bg.guard({"route-build": [_r()] * 3}, {"route-build": [_r(), _r("failure"), _r("failure")]}) == ["route-build"]


@pytest.mark.usefixtures("offline")
def test_guard_one_of_one():
    assert bg.guard({"route-build": [_r()] * 3}, {"route-build": [_r()]}) == []


@pytest.mark.usefixtures("offline")
def test_guard_flipped_checkpoint():
    base = [_r("partial", cps={"R1": (1.0, 1.0), "R2": (0.0, 1.0)})] * 3
    flip = [_r("partial", cps={"R1": (1.0, 1.0), "R2": (0.0, 1.0)})] * 2 + [_r("partial", cps={"R1": (0.0, 1.0), "R2": (1.0, 1.0)})]
    assert bg.guard({"t": base}, {"t": flip}) == ["t"]
    other = [_r("partial", cps={"R1": (1.0, 1.0), "R2": (0.5, 1.0)})] * 3
    assert bg.guard({"t": base}, {"t": other}) == []
    assert bg.guard({}, {"t": flip}) == []


@pytest.mark.usefixtures("offline")
def test_wilson_text():
    assert bg.wilson_text("2/3") == "0.67 [0.21, 0.94]"
    assert bg.wilson_text("3/3") == "1.00 [0.44, 1.00]"
    assert bg.wilson_text("0/0") == "n/a"


# ---- The gate over a run folder ----

def _rec_gate(task: str, repeat: int, status: str = "success", fresh: int = 100, work_ms: int = 41_000,
         session: Usage | None = None, attempt: int = 1, run_id: str = "r1", stamp: dict | None = None) -> TrialRecord:
    ok = status == "success"
    node = NodeRecord(id="root", parent=None, depth=0, role="root", launch="headless", model="m",
                      usage=Usage(fresh, 0, 0, 0, 0), sent=0, stopped=work_ms)
    cps = [] if status == "invalid" else [Checkpoint("R1", ok, float(ok), 1.0, True)]
    return TrialRecord(run_id=run_id, attempt=attempt, task=task, task_version=2, capability=1, tier="release",
                       repeat=repeat, stamp=dict(stamp or STAMP), checkpoints=cps,
                       score=None if status == "invalid" else float(ok), status=status,
                       invalid_reason="account" if status == "invalid" else None, nodes=[node], session=session)


def _full_gate(status: str = "success", run_id: str = "r1", **kw) -> list[TrialRecord]:
    return [_rec_gate(t, r, status, run_id=run_id, **kw) for t in TASKS for r in (1, 2, 3)]


def _dirs(tmp_path: Path) -> tuple[Path, Path]:
    home, root = tmp_path / "home", tmp_path / "root"
    (home / "bench" / "runs").mkdir(parents=True)
    (root / "bench" / "capabilities").mkdir(parents=True)
    (root / "bench" / "capabilities" / "weights.json").write_text(json.dumps(WEIGHTS_GATE))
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
    tasks = {t: {"stamp": dict(st), "run_id": "old", "repeats": bb.repeats(rs, WEIGHTS_GATE)} for t, rs in by.items()}
    bb._write(root, tasks, context_bytes(root) if static == "now" else static)


def _manifest(home: Path, run_id: str = "r1") -> RunManifest:
    return RunManifest.from_json((home / "bench" / "runs" / f"{run_id}.json").read_text())


def _gate(home: Path, root: Path, accept: bool = False, clean: bool = True, head: str = HEAD, run_id: str = "r1") -> int:
    return bg.gate(run_id, home, root, head, clean, accept)


@pytest.mark.usefixtures("offline")
def test_gate_identical_exit_0(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate())
    _run(home, _full_gate())
    assert _gate(home, root) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["verdicts"] == {t: "ok" for t in TASKS} and out["alarms"] == []
    assert _manifest(home).verdicts == {t: "ok" for t in TASKS}


@pytest.mark.usefixtures("offline")
def test_gate_a1_exit_1(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate())
    _run(home, _full_gate()[:27] + [_rec_gate("t9", r, "failure") for r in (1, 2, 3)])
    assert _gate(home, root) == 1
    cap = capsys.readouterr()
    assert json.loads(cap.out)["verdicts"]["t9"] == "A1"
    assert "A1 t9" in cap.err


@pytest.mark.usefixtures("offline")
def test_a1_after_slide(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _run(home, _full_gate(run_id="r0"), run_id="r0")
    assert bb.record("r0", home, root, HEAD) == 0
    slide = [_rec_gate(t, r, "success" if r == 1 else "failure", run_id="r1") for t in TASKS for r in (1, 2, 3)]
    _run(home, slide, run_id="r1")
    assert _gate(home, root, run_id="r1") == 0
    assert bb.record("r1", home, root, HEAD) == 0
    assert [r.status for r in bb.load(root)["tasks"]["t0"]["repeats"]] == ["success"] * 3
    _run(home, _full_gate("failure", run_id="r2"), run_id="r2")
    assert _gate(home, root, run_id="r2") == 1
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["verdicts"]["t0"] == "A1"


@pytest.mark.usefixtures("offline")
def test_gate_honors_stored_gap(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate())
    big = Usage(1000, 0, 0, 0, 0)
    _run(home, _full_gate(fresh=1030, session=big))
    assert _gate(home, root) == 0
    assert json.loads(capsys.readouterr().out)["verdicts"]["t0"] == "ok"
    home2, root2 = _dirs(tmp_path / "b")
    _base(root2, _full_gate())
    _run(home2, _full_gate(fresh=1030, session=Usage(1030, 0, 0, 0, 0)))
    assert _gate(home2, root2) == 1
    home3, root3 = _dirs(tmp_path / "c")
    _base(root3, _full_gate())
    _run(home3, _full_gate(fresh=1030, session=big, work_ms=90_000))
    assert _gate(home3, root3) == 1


@pytest.mark.usefixtures("offline")
def test_gate_reads_recorded_file(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _run(home, _full_gate(run_id="r0"), run_id="r0")
    assert bb.record("r0", home, root, HEAD) == 0
    _run(home, _full_gate("failure", run_id="r1"), run_id="r1")
    assert _gate(home, root, run_id="r1") == 1
    cap = capsys.readouterr()
    assert json.loads(cap.out.splitlines()[-1])["verdicts"] == {t: "A1" for t in TASKS}


@pytest.mark.usefixtures("offline")
def test_a3_ratio(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate(), static={"total": 100})
    (root / "skills" / "a" / "SKILL.md").write_text("x" * 126)
    _run(home, _full_gate())
    assert _gate(home, root) == 1
    assert "A3" in capsys.readouterr().err
    (root / "skills" / "a" / "SKILL.md").write_text("x" * 125)
    assert _gate(home, root) == 0


@pytest.mark.usefixtures("offline")
def test_a3_cap(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    (root / "skills" / "a" / "SKILL.md").write_text("x" * 20_000)
    _base(root, _full_gate())
    _run(home, _full_gate())
    assert _gate(home, root) == 1
    assert "A3" in capsys.readouterr().err
    (root / "skills" / "a" / "SKILL.md").write_text("x" * 19_999)
    assert _gate(home, root) == 0


@pytest.mark.usefixtures("offline")
def test_a3_no_static_baseline(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate(), static=None)
    _run(home, _full_gate())
    assert _gate(home, root) == 0
    assert "no baseline" in capsys.readouterr().err


@pytest.mark.usefixtures("offline")
def test_offline_fail_alarms(tmp_path, capsys, monkeypatch):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate())
    _run(home, _full_gate())

    def red(r: Path) -> dict[str, list[Checkpoint]]:
        d = _green(r)
        d["resume"] = [Checkpoint("S1", True, 1, 1, False), Checkpoint("S2", False, 0, 1, False)]
        return d

    monkeypatch.setattr(bg, "run_offline", red)
    assert _gate(home, root) == 1
    err = capsys.readouterr().err
    assert "A3" in err and "resume S2" in err


@pytest.mark.usefixtures("offline")
def test_incomparable_stamp(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate(), stamp={**STAMP, "models": {"root": "sonnet"}})
    _run(home, _full_gate("failure"))
    assert _gate(home, root) == 0
    cap = capsys.readouterr()
    assert json.loads(cap.out)["verdicts"]["t0"] == "no baseline"
    assert "models" in cap.err


@pytest.mark.usefixtures("offline")
def test_no_baseline_gate(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _run(home, _full_gate("failure"))
    assert _gate(home, root) == 0
    cap = capsys.readouterr()
    assert set(json.loads(cap.out)["verdicts"].values()) == {"no baseline"}
    assert "no baseline" in cap.err


@pytest.mark.usefixtures("offline")
def test_gate_incomplete_exit_3(tmp_path):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate())
    _run(home, _full_gate()[:-1])
    assert _gate(home, root) == 3
    recs = _full_gate()
    recs[-1] = _rec_gate("t9", 3, "invalid")
    home, root = _dirs(tmp_path / "b")
    _run(home, recs)
    assert _gate(home, root) == 3
    assert _gate(home, root, run_id="missing") == 3


@pytest.mark.usefixtures("offline")
def test_gate_foreign_revision_exit_3(tmp_path):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate())
    _run(home, _full_gate())
    assert _gate(home, root, head="9999999") == 3
    assert _gate(home, root, clean=False) == 3


@pytest.mark.usefixtures("offline")
def test_gate_refuses_dirty_stamp(tmp_path):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate())
    _run(home, _full_gate(), stamp=dict(STAMP, dirty=True))
    assert _gate(home, root) == 3


@pytest.mark.usefixtures("offline")
def test_gate_refuses_dirty_trial_stamp(tmp_path):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate())
    recs = _full_gate()
    recs[4] = _rec_gate(recs[4].task, recs[4].repeat, stamp=dict(STAMP, dirty=True))
    _run(home, recs)
    assert _gate(home, root) == 3


@pytest.mark.usefixtures("offline")
def test_gate_refuses_mixed_revision_trial(tmp_path):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate())
    recs = _full_gate()
    recs[7] = _rec_gate(recs[7].task, recs[7].repeat, stamp=dict(STAMP, plugin="1.9.9+def5678"))
    _run(home, recs)
    assert _gate(home, root) == 3


@pytest.mark.usefixtures("offline")
def test_gate_refuses_manifest_with_fewer_tasks_than_checkout(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate())
    _run(home, [_rec_gate("t0", r) for r in (1, 2, 3)], tasks=["t0"])
    assert _gate(home, root) == 3
    assert "t1" in capsys.readouterr().err  # the missing tasks are named


@pytest.mark.usefixtures("offline")
def test_gate_refuses_manifest_with_extra_task(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate())
    _run(home, _full_gate() + [_rec_gate("zz", r) for r in (1, 2, 3)], tasks=TASKS + ["zz"])
    assert _gate(home, root) == 3
    assert "zz" in capsys.readouterr().err  # the extra task is named


@pytest.mark.usefixtures("offline")
def test_gate_light_run_exit_3(tmp_path):
    home, root = _dirs(tmp_path)
    _run(home, [_rec_gate(t, 1) for t in TASKS[:6]], tier="light", reps=1, tasks=TASKS[:6])
    assert _gate(home, root) == 3


@pytest.mark.usefixtures("offline")
def test_first_valid_attempt_counts(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate())
    recs = [r for r in _full_gate() if r.task != "t0"]
    for rep in (1, 2, 3):
        recs += [_rec_gate("t0", rep, "invalid", attempt=1), _rec_gate("t0", rep, "success", attempt=2),
                 _rec_gate("t0", rep, "failure", attempt=3)]
    _run(home, recs)
    assert _gate(home, root) == 0
    assert json.loads(capsys.readouterr().out)["verdicts"]["t0"] == "ok"


@pytest.mark.usefixtures("offline")
def test_accept_passes_alarm(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate())
    _run(home, _full_gate()[:27] + [_rec_gate("t9", r, "failure") for r in (1, 2, 3)])
    assert _gate(home, root, accept=True) == 0
    cap = capsys.readouterr()
    assert "accepted: A1 t9" in cap.err
    assert json.loads(cap.out)["accepted"] == ["A1 t9"]


@pytest.mark.usefixtures("offline")
def test_accept_a3(tmp_path, capsys):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate(), static={"total": 100})
    (root / "skills" / "a" / "SKILL.md").write_text("x" * 200)
    _run(home, _full_gate())
    assert _gate(home, root, accept=True) == 0
    assert "accepted: A3" in capsys.readouterr().err


@pytest.mark.usefixtures("offline")
def test_accept_stored_in_manifest(tmp_path):
    home, root = _dirs(tmp_path)
    _base(root, _full_gate())
    _run(home, _full_gate()[:27] + [_rec_gate("t9", r, "failure") for r in (1, 2, 3)])
    assert _gate(home, root, accept=True) == 0
    man = _manifest(home)
    assert man.accepted_alarms == ["A1 t9"] and man.verdicts["t9"] == "A1"
    home2, root2 = _dirs(tmp_path / "b")
    _base(root2, _full_gate())
    _run(home2, _full_gate()[:27] + [_rec_gate("t9", r, "failure") for r in (1, 2, 3)])
    assert _gate(home2, root2) == 1
    assert _manifest(home2).accepted_alarms == []


@pytest.mark.usefixtures("offline")
def test_baseline_helpers_present():
    missing = [n for n in ("_slots", "_ledger", "_at_head", "_weights") if not callable(getattr(bb, n, None))]
    assert not missing, f"bench_baseline lost helper(s) bench_gate imports: {', '.join(missing)}"


# --- from test_bench_ledger.py --------------------------------------------------------------------------------
# Ledger and transcript collector: nodes, parents, retries, comm sizes and transcript calls of one run folder.

FIX = Path(__file__).resolve().parent / "fixtures" / "ledger_run"


class Run:
    """A run folder under tmp_path with the fixture transcripts copied beside it."""

    def __init__(self, base: Path):
        self.base = base
        self.run = base / "run"
        self.run.mkdir()
        self.tr = base / "tr"
        shutil.copytree(FIX, self.tr)
        self.workers: dict = {}

    def worker(self, wid: str, **kw) -> None:
        self.workers[wid] = {"role": "implementer", "model": "m-" + wid, "state": "stopped", **kw}

    def save(self, folder: Path | None = None, workers: dict | None = None) -> None:
        d = folder or self.run
        d.mkdir(parents=True, exist_ok=True)
        (d / "fleet.json").write_text(json.dumps({"workers": self.workers if workers is None else workers}))

    def stop(self, wid: str, transcript: str, t: int = 1000, folder: Path | None = None) -> None:
        d = folder or self.run
        with (d / "metrics.jsonl").open("a") as f:
            f.write(json.dumps({"ev": "stop", "t": t, "agent_id": wid, "transcript": transcript}) + "\n")

    def report(self, wid: str, label: str, status: str, text: str = "", folder: Path | None = None) -> None:
        d = (folder or self.run) / "fleet" / "reports"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{label}.md").write_text(text)
        (d / f"{label}.json").write_text(json.dumps({"id": wid, "label": label, "status": status, "report": str(d / f"{label}.md")}))


@pytest.fixture
def r(tmp_path):
    return Run(tmp_path)


def _by_id(nodes):
    return {n.id: n for n in nodes}


def test_stop_records_name_transcripts(r):
    r.worker("W1")
    r.worker("W2")
    r.save()
    r.stop("W1", str(r.tr / "w1.jsonl"))
    r.stop("W2", str(r.tr / "w2.jsonl"))
    nodes, calls = bench_ledger.collect_run(r.run)
    ids = _by_id(nodes)
    assert calls["wm1"].node == "W1" and calls["wm2"].node == "W2"
    assert calls["wm2"].usage == Usage(4, 10, 0, 20, 23, None)
    assert ids["W1"].launch == "fleet" and ids["W2"].model == "m-W2"


def test_worker_session(r):
    r.worker("W1", launch="x")
    r.save()
    r.stop("W1", str(r.tr / "w1.jsonl"))
    nodes, calls = bench_ledger.collect_run(r.run)
    ids = _by_id(nodes)
    assert set(ids) == {"W1", "tuW"}
    assert ids["tuW"].parent == "W1" and ids["tuW"].depth == ids["W1"].depth + 1
    assert (ids["W1"].launch, ids["W1"].role, ids["W1"].model) == ("fleet", "implementer", "m-W1")
    assert calls["wm1"] == Call("W1", 0, calls["wm1"].usage) and calls["am1"].node == "tuW"
    assert "w1" not in ids


def test_headless_session_root_added(r):
    r.save(workers={})
    r.stop("agent-h1", str(r.tr / "head" / "subagents" / "agent-h1.jsonl"))
    nodes, calls = bench_ledger.collect_run(r.run)
    ids = _by_id(nodes)
    assert set(ids) == {"head", "tuH"}
    assert ids["tuH"].parent == "head" and ids["head"].depth == 0
    assert calls["hm1"].node == "head" and calls["hm2"].node == "tuH"


def test_session_read_once(r):
    r.worker("W1")
    r.save()
    r.stop("W1", str(r.tr / "w1.jsonl"), t=1)
    r.stop("W1", str(r.tr / "w1.jsonl"), t=2)
    r.stop("a1", str(r.tr / "w1" / "subagents" / "agent-a1.jsonl"), t=3)
    nodes, _ = bench_ledger.collect_run(r.run)
    assert sorted(n.id for n in nodes) == ["W1", "tuW"]


def test_missing_transcript_null(r):
    r.worker("W1")
    r.save()
    r.stop("W1", str(r.tr / "gone.jsonl"))
    nodes, calls = bench_ledger.collect_run(r.run)
    assert [n.id for n in nodes] == ["W1"] and calls == {}


def test_lead_link_via_lead_sd(r):
    lsd = r.base / "lead_sd"
    r.worker("L1", role="lead", lead_sd=str(lsd))
    r.save()
    w = {"W1": {"role": "implementer", "model": "mw", "state": "stopped"}}
    r.save(lsd, workers=w)
    r.stop("L1", str(r.tr / "lead.jsonl"))
    r.stop("W1", str(r.tr / "w1.jsonl"), folder=lsd)
    nodes, calls = bench_ledger.collect_run(r.run)
    ids = _by_id(nodes)
    assert ids["L1"].launch == "lead" and ids["L1"].parent is None
    assert ids["L1/W1"].parent == "L1" and ids["L1/W1"].depth == ids["L1"].depth + 1
    assert ids["tuW"].depth == ids["L1/W1"].depth + 1 and ids["tuW"].parent == "L1/W1"
    assert calls["lm1"].node == "L1"


def test_retry_kinds(r):
    r.worker("W1", sent=10)
    r.worker("W2", sent=20, task="FR2")
    r.worker("W3", sent=30, brief=str(r.base / "b3.md"))
    (r.base / "b3.md").write_text("- F9 a.py:1 - p - f (tier 1, from T1, repeat of F2)")
    r.save()
    ids = _by_id(bench_ledger.collect_run(r.run)[0])
    assert (ids["W1"].retry_of, ids["W1"].retry_kind) == (None, None)
    assert (ids["W2"].retry_of, ids["W2"].retry_kind) == ("W1", "rework")
    assert (ids["W3"].retry_of, ids["W3"].retry_kind) == ("W2", "rerun")


def test_handoff_chars(r):
    (r.base / "b.md").write_text("x" * 1200)
    r.worker("W1", brief=str(r.base / "b.md"))
    r.worker("W2")
    r.save()
    ids = _by_id(bench_ledger.collect_run(r.run)[0])
    assert ids["W1"].handoff_in_chars == 1200 and ids["W2"].handoff_in_chars is None


def test_reply_chars(r):
    r.worker("W1")
    r.save()
    r.report("W1", "T1", "DONE", "y" * 300)
    ids = _by_id(bench_ledger.collect_run(r.run)[0])
    assert ids["W1"].reply_chars == 300 and ids["W1"].status == "done"


def test_dead_worker_crashed(r):
    r.worker("W1", dead=True)
    r.worker("W2", state="stopped")
    r.save()
    ids = _by_id(bench_ledger.collect_run(r.run)[0])
    assert ids["W1"].status == "crashed" and ids["W2"].status == "stopped"


def test_process_fields_null(r):
    r.worker("W1", sent=5, collected=9)
    r.save()
    r.stop("W1", str(r.tr / "w1.jsonl"), t=8)
    n = bench_ledger.collect_run(r.run)[0][0]
    assert (n.method, n.cpu_s, n.peak_mem_bytes) == (None, None, None)
    assert (n.sent, n.stopped, n.collected) == (5, 8, 9)


def test_transcript_paths(r):
    r.worker("L1", role="lead", lead_sd=str(r.base / "lsd"))
    r.worker("W0")
    r.save()
    r.save(r.base / "lsd", workers={"W1": {"role": "implementer"}})
    r.stop("L1", str(r.tr / "lead.jsonl"))
    r.stop("W1", str(r.tr / "w1.jsonl"), folder=r.base / "lsd")
    r.stop("a1", str(r.tr / "w1" / "subagents" / "agent-a1.jsonl"))
    got = bench_ledger.transcript_paths(r.run)
    assert got["L1"] == r.tr / "lead.jsonl" and got["L1/W1"] == r.tr / "w1.jsonl"
    assert got["tuW"] == r.tr / "w1" / "subagents" / "agent-a1.jsonl"
    assert "W0" not in got


def test_lead_and_worker_same_wid(r):
    lsd = r.base / "lsd"
    r.worker("W1", role="lead", lead_sd=str(lsd))
    r.save()
    r.save(lsd, workers={"W1": {"role": "implementer", "model": "mw", "state": "stopped"}})
    r.stop("W1", str(r.tr / "lead.jsonl"))
    r.stop("W1", str(r.tr / "w1.jsonl"), folder=lsd)
    r.report("W1", "Lead", "DONE", "a" * 10)
    r.report("W1", "Work", "DONE", "b" * 20, folder=lsd)
    nodes, calls = bench_ledger.collect_run(r.run)
    ids = _by_id(nodes)
    assert sorted(n.id for n in nodes) == ["W1", "W1/W1", "tuW"]
    assert (ids["W1"].depth, ids["W1"].parent) == (1, None)
    assert (ids["W1/W1"].depth, ids["W1/W1"].parent) == (2, "W1")
    assert ids["W1"].reply_chars == 10 and ids["W1/W1"].reply_chars == 20
    assert calls["lm1"].node == "W1" and calls["wm1"].node == "W1/W1" and calls["am1"].node == "tuW"
    assert ids["tuW"].parent == "W1/W1" and ids["tuW"].depth == 3
    assert bench_ledger.transcript_paths(r.run) == {"W1": r.tr / "lead.jsonl", "W1/W1": r.tr / "w1.jsonl"}


def test_times_are_epoch_ms(r):
    # writers: fleet_io.now_ms() (fleet_io.py:140) for sent/collected; hooks/capture-worker-stop:51 for stop "t"
    sent = 1_780_000_000_000
    r.worker("W1", sent=sent, collected=sent + 5)
    r.save()
    r.stop("W1", str(r.tr / "w1.jsonl"), t=sent + 37_000)
    nodes, _ = bench_ledger.collect_run(r.run)
    n = _by_id(nodes)["W1"]
    assert n.sent > 10**12 and n.stopped > 10**12 and n.collected > 10**12
    assert n.stopped - n.sent == 37_000


def _archive(run: Path, name: str, worktree: Path, wid: str, transcript: str, t: int, leftovers: bool = False) -> None:
    """An ended run's archive in the layout of `orchestrator.end`: `runs/<name>/{run.json,metrics.jsonl}`, older files in `leftovers/`."""
    dest = run / "runs" / name
    (dest / "leftovers" if leftovers else dest).mkdir(parents=True, exist_ok=True)
    (dest / "run.json").write_text(json.dumps({"id": name, "worktree": str(worktree)}))
    rec = {"ev": "stop", "t": t, "agent_id": wid, "transcript": transcript}
    (dest / ("leftovers" if leftovers else "") / "metrics.jsonl").write_text(json.dumps(rec) + "\n")


def test_stops_read_archived_lead_run(r):
    wt = r.base / "wt"
    lsd = wt / ".superlite"
    r.worker("L1", role="lead", lead_sd=str(lsd))
    r.save()
    r.save(lsd, workers={"W1": {"role": "implementer", "model": "mw", "state": "stopped"}})
    r.stop("L1", str(r.tr / "lead.jsonl"))
    _archive(r.run, "20260101-x", wt, "W1", str(r.tr / "w1.jsonl"), 2000)
    _archive(r.run, "20260101-other", r.base / "elsewhere", "W9", str(r.tr / "w2.jsonl"), 2000)
    nodes, calls = bench_ledger.collect_run(r.run)
    ids = _by_id(nodes)
    assert bench_ledger.transcript_paths(r.run) == {"L1": r.tr / "lead.jsonl", "L1/W1": r.tr / "w1.jsonl"}
    assert ids["L1/W1"].stopped == 2000 and calls["wm1"].node == "L1/W1" and calls["wm1"].usage is not None
    assert "L1/W9" not in ids


def test_stops_read_archived_leftovers(r):
    wt = r.base / "wt"
    lsd = wt / ".superlite"
    r.worker("L1", role="lead", lead_sd=str(lsd))
    r.save()
    r.save(lsd, workers={"W1": {"role": "implementer"}})
    _archive(r.run, "20260101-x", wt, "W1", str(r.tr / "w1.jsonl"), 2000, leftovers=True)
    assert bench_ledger.transcript_paths(r.run) == {"L1/W1": r.tr / "w1.jsonl"}


def test_stop_in_live_and_archive_counted_once(r):
    wt = r.base / "wt"
    lsd = wt / ".superlite"
    r.worker("L1", role="lead", lead_sd=str(lsd))
    r.save()
    r.save(lsd, workers={"W1": {"role": "implementer"}})
    r.stop("W1", str(r.tr / "w1.jsonl"), t=2000, folder=lsd)
    _archive(r.run, "20260101-x", wt, "W1", str(r.tr / "w1.jsonl"), 2000)
    folders = bench_ledger._folders(r.run)
    assert [e["_key"] for e in bench_ledger._stops(folders)] == ["L1/W1"]


def _fleet_stop_ledger(wid: str, transcript: str, t: int) -> dict:
    """A stop record as hooks/capture-worker-stop writes it for a fleet worker."""
    return {"ev": "stop", "t": t, "agent_id": wid, "type": "fleet:superlite:implementer", "transcript": transcript}


def _ended(r) -> tuple[Path, Path]:
    """A root run that worked in a worktree it made, then ran `orchestrator end` and `fleet off`: the stop records sit in
    the main checkout's `runs/<id>` archive whose `run.json` names the worktree, the reports stay in the worktree and no
    `fleet.json` is left. Returns (main checkout's run folder, worktree's run folder)."""
    msd = r.base / "main" / ".superlite"
    wt = r.base / "main" / ".claude" / "worktrees" / "superlite-textkit"
    wsd = wt / ".superlite"
    dest = msd / "runs" / "20261209-224525-superlite-textkit"
    dest.mkdir(parents=True)
    (dest / "run.json").write_text(json.dumps({"id": dest.name, "worktree": str(wt)}))
    stops = [_fleet_stop_ledger("W2", str(r.tr / "w2.jsonl"), 3000), _fleet_stop_ledger("W4", str(r.tr / "gone.jsonl"), 4000),
             _fleet_stop_ledger("W7", str(r.tr / "gone.jsonl"), 5000),
             {"ev": "stop", "t": 6000, "agent_id": "a1", "type": "general-purpose",
              "transcript": str(r.tr / "w1" / "subagents" / "agent-a1.jsonl")}]
    (dest / "metrics.jsonl").write_text("".join(json.dumps(s) + "\n" for s in stops))
    reports = wsd / "fleet" / "reports"
    reports.mkdir(parents=True)
    for label, wid, role, status in (("T2", "W2", "implementer", "DONE"), ("review-section-slugify", "W4", "package-reviewer", "APPROVED")):
        (reports / f"{label}.json").write_text(json.dumps({"id": wid, "label": label, "role": role, "status": status}))
    (wsd / "metrics.jsonl").write_text(json.dumps(stops[0]) + "\n")  # the live file still holds W2's record
    return msd, wsd


def test_root_archive_read_after_end(r):
    inplace = r.base / "inplace" / ".superlite"
    dest = inplace / "runs" / "20260101-x"
    dest.mkdir(parents=True)
    (dest / "run.json").write_text(json.dumps({"id": "20260101-x", "worktree": str(inplace.parent)}))
    (dest / "metrics.jsonl").write_text(json.dumps(_fleet_stop_ledger("W2", str(r.tr / "w2.jsonl"), 3000)) + "\n")
    assert bench_ledger.transcript_paths(inplace) == {"W2": r.tr / "w2.jsonl"}  # a root that ran in place and ended
    msd, wsd = _ended(r)
    got = bench_ledger.transcript_paths(wsd, archive=msd / "runs")
    assert got["W2"] == r.tr / "w2.jsonl" and "W1" not in got
    assert [e["_key"] for e in bench_ledger._stops(bench_ledger._folders(wsd), msd / "runs")].count("W2") == 1


def test_nodes_survive_fleet_off(r):
    msd, wsd = _ended(r)
    nodes, calls = bench_ledger.collect_run(wsd, archive=msd / "runs")
    ids = _by_id(nodes)
    assert {"W2", "W4", "W7"} <= set(ids) and "W1" not in ids and "a1" not in ids
    w2 = ids["W2"]
    assert (w2.launch, w2.role, w2.status, w2.stopped, w2.depth) == ("fleet", "implementer", "done", 3000, 1)
    assert (w2.sent, w2.handoff_in_chars, w2.model) == (None, None, "claude-work")
    assert (ids["W4"].role, ids["W4"].status, ids["W4"].stopped) == ("package-reviewer", "done", 4000)
    assert (ids["W7"].launch, ids["W7"].role, ids["W7"].status) == ("fleet", "implementer", "unknown")
    assert calls["wm2"].node == "W2"


def _git(cwd: Path, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, env=env, check=True,
                   capture_output=True, text=True)


def _session(path: Path, cwd: Path | None, mid: str) -> Path:
    """A session transcript whose rows record `cwd` as Claude Code writes it (the first rows hold none)."""
    at = {"cwd": str(cwd)} if cwd is not None else {}
    rows = [{"type": "mode", "mode": "normal"},
            {"type": "user", **at, "message": {"role": "user", "content": "go"}},
            {"type": "assistant", **at, "message": {"id": mid, "model": "claude-x", "content": [{"type": "text", "text": "x"}],
                                                   "usage": {"input_tokens": 1, "cache_creation_input_tokens": 0,
                                                             "cache_read_input_tokens": 0, "output_tokens": 1}}}]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(x) + "\n" for x in rows), encoding="utf-8")
    return path


def _stop_rec(wid: str, kind: str, transcript: Path, t: int) -> dict:
    """A stop record in the shape hooks/capture-worker-stop writes."""
    return {"ev": "stop", "t": t, "agent_id": wid, "type": f"fleet:{kind}", "transcript": str(transcript), "last": "Status: DONE",
            "bg": False}


def _rep(folder: Path, label: str, wid: str, role: str, status: str) -> None:
    d = folder / "fleet" / "reports"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{label}.md").write_text("Status: " + status, encoding="utf-8")
    (d / f"{label}.json").write_text(json.dumps({"status": status, "id": wid, "label": label, "role": role, "source": "transcript",
                                                 "report": f".superlite/fleet/reports/{label}.md"}), encoding="utf-8")


LEAD_WORKERS = {"W1": ("superlite:implementer", "implementer"), "W2": ("superlite:package-reviewer", "package-reviewer"),
                "W3": ("superlite:fixer-opus", "fixer")}


def _nested(base: Path, root_fleet: bool, lead_fleet: bool, lead_cwd: Path | None = None) -> tuple[Path, Path, dict]:
    """The second live nested-delegation trial after the root ran `fleet stop W1; fleet off` and the lead ran
    `fleet stop --all`, `finish` and `orchestrator end`: a work repository with the plan worktree made before launch,
    the root's run folder with the lead's report and stop record, the lead's run folder with its workers' reports, and
    the lead's stop records moved to the root's `runs/<id>` archive. Returns (work, plan worktree, node id -> transcript)."""
    work = base / "work"
    work.mkdir()
    _git(work, "init", "-q", "-b", "main")
    _git(work, "commit", "-q", "--allow-empty", "-m", "start")
    wt = work / ".claude" / "worktrees" / "nested-plan"
    _git(work, "worktree", "add", "-q", str(wt), "-b", "nested-plan")
    rsd, lsd = work / ".superlite", wt / ".superlite"
    tx = base / "projects"
    paths = {"W1": _session(tx / "lead.jsonl", lead_cwd or wt, "lm1")}
    rsd.mkdir()
    (rsd / "metrics.jsonl").write_text(json.dumps(_stop_rec("W1", "lead", paths["W1"], 9000)) + "\n", encoding="utf-8")
    _rep(rsd, "lead-nested-plan", "W1", "lead", "DONE_WITH_CONCERNS")
    if root_fleet:
        (rsd / "fleet.json").write_text(json.dumps({"workers": {"W1": {"role": "lead", "agent": "lead", "state": "ready", "lead_sd": str(lsd),
                                                                       "worktree": str(wt), "sent": 100}}}), encoding="utf-8")
    _rep(lsd, "T1", "W1", "implementer", "DONE")
    _rep(lsd, "T2", "W1", "implementer", "DONE")
    _rep(lsd, "review-cart", "W2", "package-reviewer", "APPROVED")
    if lead_fleet:
        (lsd / "fleet.json").write_text(json.dumps({"workers": {w: {"role": role, "state": "stopped", "sent": 200 + i}
                                                                for i, (w, (_, role)) in enumerate(LEAD_WORKERS.items())}}), encoding="utf-8")
    dest = rsd / "runs" / "20261209-233619-nested-plan"
    dest.mkdir(parents=True)
    (dest / "run.json").write_text(json.dumps({"id": dest.name, "worktree": str(wt), "plan": str(wt / "docs" / "plans" / "x.md")}))
    stops = []
    for i, (w, (agent, _)) in enumerate(LEAD_WORKERS.items()):
        paths[f"W1/{w}"] = _session(tx / f"{w.lower()}.jsonl", wt, f"m{w}")
        stops.append(_stop_rec(w, agent, paths[f"W1/{w}"], 1000 + i))
    (dest / "metrics.jsonl").write_text("".join(json.dumps(s) + "\n" for s in stops), encoding="utf-8")
    return work, wt, paths


@pytest.mark.parametrize("lead_fleet", [True, False], ids=["lead-fleet", "lead-fleet-gone"])
@pytest.mark.parametrize("root_fleet", [True, False], ids=["root-fleet", "root-fleet-gone"])
def test_lead_workers_found_after_fleet_off(tmp_path, root_fleet, lead_fleet):
    work, _, paths = _nested(tmp_path, root_fleet, lead_fleet)
    nodes, calls = bench_ledger.collect_run(work / ".superlite")
    ids = _by_id(nodes)
    assert set(ids) == {"W1", "W1/W1", "W1/W2", "W1/W3"}
    assert (ids["W1"].launch, ids["W1"].depth, ids["W1"].parent) == ("lead", 1, None)
    for w in ("W1/W1", "W1/W2", "W1/W3"):
        assert (ids[w].launch, ids[w].depth, ids[w].parent) == ("fleet", 2, "W1")
    assert ids["W1/W2"].status == "done" and ids["W1/W3"].stopped == 1002
    assert calls["lm1"].node == "W1" and calls["mW2"].node == "W1/W2"
    assert bench_ledger.transcript_paths(work / ".superlite") == paths


def test_lead_cwd_outside_work_read_nowhere(tmp_path):
    outside = tmp_path / "elsewhere"
    osd = outside / ".superlite"
    _rep(osd, "T9", "W9", "implementer", "DONE")
    (osd / "fleet.json").write_text(json.dumps({"workers": {"W9": {"role": "implementer"}}}), encoding="utf-8")
    (osd / "metrics.jsonl").write_text(json.dumps(_stop_rec("W9", "superlite:implementer", tmp_path / "w9.jsonl", 5)) + "\n")
    work, _, paths = _nested(tmp_path, False, False, lead_cwd=outside)
    nodes, _ = bench_ledger.collect_run(work / ".superlite")
    assert [n.id for n in nodes] == ["W1"]
    assert bench_ledger.transcript_paths(work / ".superlite") == {"W1": paths["W1"]}
    assert [f for f, _, _ in bench_ledger._folders(work / ".superlite")] == [work / ".superlite"]


def test_lead_named_only_by_stop_record(tmp_path):
    work, _, _ = _nested(tmp_path, False, False)
    for p in (work / ".superlite" / "fleet" / "reports").glob("lead-nested-plan.*"):
        p.unlink()
    ids = _by_id(bench_ledger.collect_run(work / ".superlite")[0])
    assert (ids["W1"].launch, ids["W1"].role) == ("lead", "lead")
    assert (ids["W1/W1"].depth, ids["W1/W1"].parent) == (2, "W1")


def _outside_run(sd: Path, transcript: Path) -> None:
    """A run folder with one worker `W9` that no folder of the trial may contribute."""
    _rep(sd, "T9", "W9", "implementer", "DONE")
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W9": {"role": "implementer"}}}), encoding="utf-8")
    (sd / "metrics.jsonl").write_text(json.dumps(_stop_rec("W9", "superlite:implementer", transcript, 5)) + "\n")


def test_lead_cwd_in_scratch_tree_read_nowhere(tmp_path):
    scratch = tmp_path / "work" / ".superlite" / "trees" / "worker-x"
    work, _, _ = _nested(tmp_path, False, False, lead_cwd=scratch)
    _git(work, "worktree", "add", "-q", "--detach", str(scratch))
    _outside_run(scratch / ".superlite", tmp_path / "w9.jsonl")
    ids = _by_id(bench_ledger.collect_run(work / ".superlite")[0])
    assert set(ids) == {"W1"}
    assert [f for f, _, _ in bench_ledger._folders(work / ".superlite")] == [work / ".superlite"]


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_lead_sd_symlink_outside_read_nowhere(tmp_path):
    outside = tmp_path / "elsewhere" / ".superlite"
    _outside_run(outside, tmp_path / "w9.jsonl")
    work, _, _ = _nested(tmp_path, True, False)
    link = work / "lead-link"
    link.symlink_to(outside, target_is_directory=True)
    rsd = work / ".superlite"
    (rsd / "fleet.json").write_text(json.dumps({"workers": {"W1": {"role": "lead", "agent": "lead", "state": "ready",
                                                                   "lead_sd": str(link), "sent": 100}}}), encoding="utf-8")
    ids = _by_id(bench_ledger.collect_run(rsd)[0])
    assert "W1/W9" not in ids
    assert [f for f, _, _ in bench_ledger._folders(rsd)] == [rsd]


# --- from test_bench_offline.py -------------------------------------------------------------------------------
# bench_offline: capabilities 4, 8 and 12 run existing `sl` tools on a stub plan in a temporary copy.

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
        got = {c.id: c.passed for c in bench_offline.dispatch_checkpoints(REPO, plan)}
    assert got == {"D1": True, "D2": True, "D3": False}


def test_missing_tool_fails_every_checkpoint(tmp_path):
    got = bench_offline.run_offline(tmp_path)
    assert all(not c.passed and c.earned == 0 for cps in got.values() for c in cps)
    assert [len(v) for v in got.values()] == [3, 3, 3]


def test_caller_pythonpath_does_not_reach_the_tools(tmp_path, monkeypatch):
    # the seam check runs with PYTHONPATH holding the real package folder: the snippet must still import only from `root`
    monkeypatch.setenv("PYTHONPATH", str(REPO / "src"))
    got = bench_offline.run_offline(tmp_path)
    assert {c.id: c.passed for c in got["corrections"]} == {"K1": False, "K2": False, "K3": False}


# --- from test_bench_process.py -------------------------------------------------------------------------------
# bench_process: run a command with CPU and peak-memory accounting and group kill on timeout or interrupt.

GROUP_ROOT = (
    "import os, subprocess, sys, time\n"
    "c = subprocess.Popen(['sleep', '30'])\n"
    "print('ready', os.getpid(), c.pid, flush=True)\n"
    "time.sleep(60)\n"
)


def _running(pid: int) -> bool:
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


def _wait_gone(pids: list[int]) -> None:
    end = time.monotonic() + 5
    while time.monotonic() < end and any(_running(p) for p in pids):
        time.sleep(0.05)
    assert not any(_running(p) for p in pids)


def _pids(out: Path) -> list[int]:
    return [int(x) for x in out.read_text().split()[1:]]


@pytest.mark.skipif(os.name == "nt", reason="process groups and wait4 are POSIX only")
def test_maxrss_units():
    assert bench_process.maxrss_bytes(1024, "linux") == 1048576
    assert bench_process.maxrss_bytes(1024, "darwin") == 1024


@pytest.mark.skipif(os.name == "nt", reason="process groups and wait4 are POSIX only")
def test_run_measured_exit(tmp_path):
    r = bench_process.run_measured([sys.executable, "-c", "pass"], dict(os.environ), tmp_path, 10)
    assert r["returncode"] == 0 and r["method"] == "exit" and r["timed_out"] is False
    assert r["cpu_s"] >= 0 and r["peak_mem_bytes"] > 0


@pytest.mark.skipif(os.name == "nt", reason="process groups and wait4 are POSIX only")
def test_output_to_files(tmp_path, capfd):
    code = "import sys; print('o'); print('e', file=sys.stderr)"
    o, e = tmp_path / "o.txt", tmp_path / "e.txt"
    bench_process.run_measured([sys.executable, "-c", code], dict(os.environ), tmp_path, 10, o, e)
    assert o.read_text().strip() == "o" and e.read_text().strip() == "e"
    cap = capfd.readouterr()
    assert cap.out == "" and cap.err == ""


@pytest.mark.skipif(os.name == "nt", reason="process groups and wait4 are POSIX only")
def test_output_dropped(tmp_path, capfd):
    code = "import sys; print('o'); print('e', file=sys.stderr)"
    bench_process.run_measured([sys.executable, "-c", code], dict(os.environ), tmp_path, 10)
    cap = capfd.readouterr()
    assert cap.out == "" and cap.err == ""


@pytest.mark.skipif(os.name == "nt", reason="process groups and wait4 are POSIX only")
def test_timeout_kills_group(tmp_path):
    o = tmp_path / "o.txt"
    t0 = time.monotonic()
    r = bench_process.run_measured([sys.executable, "-c", GROUP_ROOT], dict(os.environ), tmp_path, 0.5, o, tmp_path / "e.txt")
    assert r["timed_out"] is True and time.monotonic() - t0 < 5
    _wait_gone(_pids(o))


@pytest.mark.skipif(os.name == "nt", reason="process groups and wait4 are POSIX only")
def test_interrupt_kills_group(tmp_path):
    o = tmp_path / "o.txt"

    def fire() -> None:
        end = time.monotonic() + 10
        while time.monotonic() < end:
            if o.exists() and len(o.read_text().split()) == 3:
                _thread.interrupt_main()
                return
            time.sleep(0.02)

    threading.Thread(target=fire, daemon=True).start()
    with pytest.raises(KeyboardInterrupt):
        bench_process.run_measured([sys.executable, "-c", GROUP_ROOT], dict(os.environ), tmp_path, 30, o, tmp_path / "e.txt")
    _wait_gone(_pids(o))


# --- from test_bench_record.py --------------------------------------------------------------------------------
# bench_record: usage, node, checkpoint, trial and manifest records, JSON round trip and the scoring rule.

STAMP_RECORD = {"plugin": "1.9.9+abc1234", "dirty": False, "models": {"root": "opus"}, "claude_code": "2.1.0",
         "backend": "in-process", "turn_limit": 40, "time_limit_s": 1800}


def _cp(id_: str, passed: bool, possible: float = 1, required: bool = False, earned: float | None = None) -> br.Checkpoint:
    return br.Checkpoint(id_, passed, (possible if passed else 0) if earned is None else earned, possible, required)


def _node(**kw) -> br.NodeRecord:
    base = dict(id="s1", parent=None, depth=0, role="root", launch="headless", model="opus")
    base.update(kw)
    return br.NodeRecord(**base)


def _trial(**kw) -> br.TrialRecord:
    cps = [_cp("R1", True, required=True), _cp("R2", False)]
    score, status = br.score_trial(cps, None)
    base = dict(run_id="r1", attempt=1, task="route-build", task_version=1, capability=1, tier="light", repeat=1,
                stamp=dict(STAMP_RECORD), checkpoints=cps, score=score, status=status, invalid_reason=None,
                nodes=[_node(usage=br.Usage(1, 2, 3, 4, 5, 2))], session=None, collect_s=0.4)
    base.update(kw)
    return br.TrialRecord(**base)


def test_examples():
    assert br.score_trial([br.Checkpoint("R1", True, 1, 1, True)], None) == (1.0, "success")
    assert br.score_trial([br.Checkpoint("R1", False, 0, 1, True), br.Checkpoint("R2", True, 1, 1, False)], None) == (0.5, "failure")
    assert br.score_trial([], "account limit") == (None, "invalid")


def test_status_table():
    expect = {}
    for (ra, rb) in itertools.product([False, True], repeat=2):
        for (pa, pb) in itertools.product([False, True], repeat=2):
            if pa and pb:
                want = "success"
            elif (ra and not pa) or (rb and not pb) or not (pa or pb):
                want = "failure"
            else:
                want = "partial"
            expect[(ra, rb, pa, pb)] = want
            got = br.score_trial([_cp("A", pa, required=ra), _cp("B", pb, required=rb)], None)[1]
            assert got == want, (ra, rb, pa, pb)
    assert len(expect) == 16 and set(expect.values()) == {"success", "failure", "partial"}


def test_invalid_wins():
    assert br.score_trial([_cp("A", True)], "spawn") == (None, "invalid")


def test_weight_zero_ignored():
    cps = [_cp("A", True), _cp("Q4", False, possible=0, required=True)]
    assert br.score_trial(cps, None) == (1.0, "success")
    assert br.score_trial([_cp("A", False), _cp("Q4", True, possible=0)], None) == (0.0, "failure")


def test_weight_zero_passed_roundtrip():
    for passed in (True, False):
        rec = _trial(checkpoints=[_cp("A", True), br.Checkpoint("Q4", passed, 0, 0, False)])
        rec = _trial(checkpoints=rec.checkpoints, score=1.0, status="success")
        back = br.TrialRecord.from_json(rec.to_json())
        assert back.checkpoints[1].passed is passed
        assert (back.score, back.status) == (rec.score, rec.status) == br.score_trial(back.checkpoints, None)


def test_fraction_earned():
    cp = br.Checkpoint("T2", True, 2.0, 3, False)
    assert br.score_trial([cp], None) == (2 / 3, "partial")
    back = br.TrialRecord.from_json(_trial(checkpoints=[cp]).to_json())
    assert back.checkpoints[0].earned == 2.0 and back.checkpoints[0].possible == 3


def test_roundtrip():
    rec = _trial(nodes=[_node(usage=br.Usage(1, 2, 3, 4, 5, 2), api_calls=3, retry_of="x", retry_kind="rework",
                              redundant_calls=["tu1"], stalls=["tu2"], status="done", sent=1, stopped=9),
                        _node(id="tu1", parent="s1", depth=1, role="researcher", launch="agent")])
    text = rec.to_json()
    assert "\n" not in text
    data = json.loads(text)
    assert data["schema"] == 1 and data["outcome"]["status"] == "partial"
    assert br.TrialRecord.from_json(text) == rec
    assert br.TrialRecord.from_json(text).to_json() == text


def test_null_kept():
    rec = _trial(nodes=[_node(usage=br.Usage(1, 0, 0, None, 5, None))])
    data = json.loads(rec.to_json())
    assert data["nodes"][0]["usage"]["cache_read"] is None and data["nodes"][0]["usage"]["reasoning"] is None
    assert br.TrialRecord.from_json(rec.to_json()).nodes[0].usage.cache_read is None


def test_stamp_fields():
    data = json.loads(_trial().to_json())
    assert set(data["stamp"]) == {"plugin", "dirty", "models", "claude_code", "backend", "turn_limit", "time_limit_s"}
    assert "auth" not in data["stamp"] and "auth" not in data


def test_manifest_accepted_alarms():
    m = br.RunManifest(request={"tier": "release", "reps": 3}, stamp=dict(STAMP_RECORD), verdicts={"t": "ok"}, accepted_alarms=["A3"])
    back = br.RunManifest.from_json(m.to_json())
    assert back == m and back.accepted_alarms == ["A3"]
    assert br.RunManifest.from_json(br.RunManifest(request={}, stamp={}).to_json()).accepted_alarms == []


def test_session_roundtrip():
    with_s = _trial(session=br.Usage(10, 0, 0, 5, 7, None))
    assert br.TrialRecord.from_json(with_s.to_json()) == with_s
    without = _trial(session=None)
    assert json.loads(without.to_json())["session"] is None
    assert br.TrialRecord.from_json(without.to_json()) == without


def test_meta_and_call():
    meta = br.TrialMeta("r1", ("route-build", 1, 1), dict(STAMP_RECORD), None, None, "/checkout")
    assert meta.config_dir is None and meta.slot == ("route-build", 1, 1)
    assert br.Call("s1", 0, br.Usage(1, 2, 3, 4, 5, None)).usage.output == 5


# --- from test_bench_register.py ------------------------------------------------------------------------------
# Metric register and weights: shape, coverage of record fields, G4 values.

ROOT = Path(__file__).resolve().parents[2]

CAP = ROOT / "bench" / "capabilities"
METRICS = json.loads((CAP / "metrics.json").read_text(encoding="utf-8"))
WEIGHTS_REGISTER = json.loads((CAP / "weights.json").read_text(encoding="utf-8"))

ROLES = {
    "score": "guard",
    "success_rate": "alarm A1, guard",
    "invalid_trials": "diagnostic",
    "fresh_input": "diagnostic",
    "cache_write_5m": "diagnostic",
    "cache_write_1h": "diagnostic",
    "cache_read": "diagnostic",
    "output": "diagnostic",
    "reasoning": "diagnostic",
    "sent_once": "diagnostic",
    "reprocessed": "diagnostic",
    "cache_misses": "diagnostic",
    "weighted_tokens": "alarm A2",
    "handoff_in_chars": "diagnostic",
    "intake_tokens": "diagnostic",
    "reply_chars": "diagnostic",
    "api_calls": "diagnostic",
    "turns": "diagnostic",
    "tool_calls": "diagnostic",
    "tool_errors": "diagnostic",
    "redundant_calls": "diagnostic",
    "stalls": "diagnostic",
    "crashes": "diagnostic",
    "agents": "diagnostic",
    "depth": "diagnostic",
    "retries": "diagnostic",
    "handoffs": "diagnostic",
    "work_s": "alarm A2",
    "collect_wait_s": "diagnostic",
    "cpu_s": "diagnostic",
    "peak_mem_bytes": "diagnostic",
    "cost_per_success": "diagnostic",
    "accounting_gap": "diagnostic, invalidates tokens",
    "unknown_nodes": "diagnostic, makes comparisons inconclusive",
    "context_bytes": "alarm A3",
    "collect_s": "diagnostic",
}

PRODUCERS = {
    "T1": ["score"],
    "T2": ["fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output", "reasoning"],
    "T6": ["cpu_s", "peak_mem_bytes"],
    "T8": ["context_bytes"],
    "T25": ["success_rate", "invalid_trials"],
    "T3": [
        "sent_once", "reprocessed", "weighted_tokens", "agents", "depth", "retries",
        "handoffs", "work_s", "collect_wait_s", "crashes", "cost_per_success",
        "accounting_gap", "unknown_nodes",
    ],
    "T4": ["turns", "tool_calls", "tool_errors", "redundant_calls", "stalls"],
    "T5": ["handoff_in_chars", "reply_chars"],
    "T32": ["api_calls", "cache_misses", "intake_tokens", "collect_s"],
}  # fmt: skip

# NodeRecord fields whose metric carries another name
ALIAS = {"sent": "work_s", "stopped": "work_s", "collected": "collect_wait_s"}


def _numeric_fields(cls) -> list[str]:
    out = []
    for f in dataclasses.fields(cls):
        t = str(f.type)
        if "int" in t or "float" in t:
            out.append(f.name)
        elif f.name in ("redundant_calls", "stalls"):
            out.append(f.name)
    return out


def test_every_numeric_field_registered():
    names = _numeric_fields(bench_record.NodeRecord) + _numeric_fields(bench_record.Usage)
    assert "api_calls" in names and "fresh_input" in names
    for name in names:
        entry = METRICS[ALIAS.get(name, name)]
        assert entry["detects"].strip(), name


def test_register_rows():
    assert len(METRICS) == 36
    assert set(METRICS) == set(ROLES)
    for name, role in ROLES.items():
        assert METRICS[name]["role"] == role, name


def test_producer_named():
    expected = {m: t for t, ms in PRODUCERS.items() for m in ms}
    assert set(expected) == set(METRICS)
    for name, entry in METRICS.items():
        assert entry["producer"] == expected[name], name
        assert entry["unit"] and entry["source"] and entry["origin"] in ("issue", "suggested")


def test_weights_shape():
    assert WEIGHTS_REGISTER == {"models": {}} or set(WEIGHTS_REGISTER) == {"models"}
    for model, buckets in WEIGHTS_REGISTER["models"].items():
        assert set(buckets) == {"fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output"}
        assert all(isinstance(v, (int, float)) for v in buckets.values()), model


def test_g4_values():
    def strings(o):
        if isinstance(o, str):
            yield o
        elif isinstance(o, dict):
            for v in o.values():
                yield from strings(v)
        elif isinstance(o, list):
            for v in o:
                yield from strings(v)

    for s in list(strings(METRICS)) + list(strings(WEIGHTS_REGISTER)):
        assert "/" not in s and "@" not in s, s


FULL_IDS = {
    "haiku": "claude-haiku-5-5",
    "sonnet": "claude-sonnet-5-5",
    "opus": "claude-opus-5-5",
    "fable": "claude-fable-5-2",
    "mythos": "claude-mythos-5-2",
}
BUCKETS = {
    "fresh_input": "input",
    "cache_write_5m": "cache_write_5m",
    "cache_write_1h": "cache_write_1h",
    "cache_read": "cache_read",
    "output": "output",
}


def test_weights_match_model_table():
    table = json.loads((ROOT / "skills" / "subagent-driven-development" / "config" / "models.json").read_text(encoding="utf-8"))["models"]
    ref = table["sonnet"]["input"]
    assert set(WEIGHTS_REGISTER["models"]) == set(table) | {FULL_IDS[a] for a in table}
    for alias, prices in table.items():
        for bucket, price_key in BUCKETS.items():
            want = prices[price_key] / ref
            assert abs(WEIGHTS_REGISTER["models"][alias][bucket] - want) < 1e-9, (alias, bucket)
        assert WEIGHTS_REGISTER["models"][FULL_IDS[alias]] == WEIGHTS_REGISTER["models"][alias], alias


def test_weights_reference_is_one():
    assert WEIGHTS_REGISTER["models"]["sonnet"]["fresh_input"] == 1.0


# --- from test_bench_report.py --------------------------------------------------------------------------------
# bench_report: the monitoring view over the trial ledger; no model runs.

def _node_report(fresh: int | None, sent: int = 0, stopped: int = 10_000) -> NodeRecord:
    return NodeRecord(id="root", parent=None, depth=0, role="root", launch="headless", model=None,
                      usage=Usage(fresh, 0, 0, 0, 0), sent=sent, stopped=stopped)


def _rec_report(status: str, plugin: str = "1.9.9+abc", fresh: int | None = 100, work_ms: int = 10_000, collect_s: float = 0.5,
         task: str = "route-build", extra: list[NodeRecord] | None = None) -> TrialRecord:
    ok = status == "success"
    cps = [] if status == "invalid" else [Checkpoint("R1", ok, float(ok), 1.0, True)]
    return TrialRecord(run_id="r1", attempt=1, task=task, task_version=1, capability=1, tier="light", repeat=1,
                       stamp={"plugin": plugin}, checkpoints=cps, score=None if status == "invalid" else float(ok),
                       status=status, invalid_reason="account" if status == "invalid" else None,
                       nodes=[_node_report(fresh, 0, work_ms)] + (extra or []), collect_s=collect_s)


def _home(tmp_path: Path, *recs: TrialRecord) -> Path:
    (tmp_path / "bench").mkdir()
    (tmp_path / "bench" / "trials.jsonl").write_text("".join(r.to_json() + "\n" for r in recs))
    return tmp_path


def test_success_rate(tmp_path):
    out = bench_report.report(_home(tmp_path, _rec_report("success"), _rec_report("success"), _rec_report("failure")), 10)
    assert out["route-build"]["1.9.9+abc"]["success_rate"] == 0.67


def test_invalid_counted(tmp_path):
    out = bench_report.report(_home(tmp_path, _rec_report("success"), _rec_report("invalid"), _rec_report("failure")), 10)
    cell = out["route-build"]["1.9.9+abc"]
    assert cell["invalid_trials"] == 1 and cell["success_rate"] == 0.5 and cell["trials"] == 3


def test_medians_by_version(tmp_path):
    recs = [_rec_report("success", "1.0+a", work_ms=10_000), _rec_report("success", "1.0+a", work_ms=30_000),
            _rec_report("success", "1.0+a", work_ms=20_000), _rec_report("success", "2.0+b", work_ms=5_000)]
    out = bench_report.report(_home(tmp_path, *recs), 10)["route-build"]
    assert out["1.0+a"]["median"]["work_s"] == 20.0 and out["2.0+b"]["median"]["work_s"] == 5.0


def test_collect_s_per_trial(tmp_path):
    out = bench_report.report(_home(tmp_path, _rec_report("success", collect_s=0.4), _rec_report("failure", collect_s=1.2)), 10)
    assert out["route-build"]["1.9.9+abc"]["collect_s"] == [0.4, 1.2]


def test_unknown_lower_bound(tmp_path):
    unknown = [NodeRecord(id=f"c{i}", parent="root", depth=1, role="w", launch="agent", model=None,
                          usage=Usage(None, None, None, None, None)) for i in range(2)]
    out = bench_report.report(_home(tmp_path, _rec_report("success", fresh=150, extra=unknown)), 10)
    cell = out["route-build"]["1.9.9+abc"]
    assert cell["total_tokens"] == ">= 150 (unknown_nodes 2)"


def test_last_n_per_task(tmp_path):
    recs = [_rec_report("failure"), _rec_report("success"), _rec_report("success"), _rec_report("other-task", task="t2")]
    out = bench_report.report(_home(tmp_path, *recs), 2)
    assert out["route-build"]["1.9.9+abc"]["trials"] == 2 and out["route-build"]["1.9.9+abc"]["success_rate"] == 1.0
    assert "t2" in out


def test_missing_ledger(tmp_path):
    assert bench_report.report(tmp_path, 10) == {}


# --- from test_bench_rollup.py --------------------------------------------------------------------------------
# bench_rollup: pure roll-up of a trial's node list into totals, the accounting check and cost per success.

NONE5 = dict(fresh_input=None, cache_write_5m=None, cache_write_1h=None, cache_read=None, output=None)
W = {"models": {"opus": {"fresh_input": 1.0, "cache_write_5m": 1.25, "cache_write_1h": 2.0, "cache_read": 0.1,
                         "output": 5.0}}}


def _u_rollup(**kw) -> Usage:
    base = dict(fresh_input=0, cache_write_5m=0, cache_write_1h=0, cache_read=0, output=0)
    base.update(kw)
    return Usage(**base)


def _node_rollup(id_: str = "root", parent: str | None = None, depth: int = 0, launch: str = "headless", **kw) -> NodeRecord:
    base = dict(id=id_, parent=parent, depth=depth, role="root" if depth == 0 else "worker", launch=launch,
                model="opus")
    base.update(kw)
    return NodeRecord(**base)


def test_contract_example():
    t = rb.rollup([_node_rollup(usage=_u_rollup(fresh_input=100)), _node_rollup("c", "root", 1, "agent", usage=_u_rollup(fresh_input=50))], {})
    assert t.usage.fresh_input == 150
    assert (t.agents, t.depth, t.accounting_gap, t.unknown_nodes) == (1, 1, None, 0)


def test_parent_holds_own_usage_only():
    nodes = [_node_rollup(usage=_u_rollup(output=100)), _node_rollup("a", "root", 1, "agent", usage=_u_rollup(output=20)),
             _node_rollup("b", "a", 2, "agent", usage=_u_rollup(output=3))]
    t = rb.rollup(nodes, W)
    assert t.usage.output == 123
    assert (t.agents, t.depth) == (2, 2)


def test_unknown_stays_unknown():
    nodes = [_node_rollup(usage=_u_rollup(fresh_input=10, output=7)), _node_rollup("a", "root", 1, "fleet", usage=Usage(**NONE5)),
             _node_rollup("b", "root", 1, "agent", usage=_u_rollup(fresh_input=5, output=1))]
    t = rb.rollup(nodes, W)
    assert t.unknown_nodes == 1
    assert (t.usage.fresh_input, t.usage.output) == (15, 8)
    assert t.weighted_tokens is None


def test_partial_unknown_node():
    nodes = [_node_rollup(usage=_u_rollup(fresh_input=100, cache_read=50, output=10)),
             _node_rollup("a", "root", 1, "agent", usage=_u_rollup(fresh_input=20, cache_read=5, output=None))]
    session = _u_rollup(fresh_input=120, cache_read=55, output=999)
    t = rb.rollup(nodes, W, session)
    assert t.unknown_nodes == 1
    assert (t.usage.fresh_input, t.usage.cache_read) == (120, 55)
    assert t.usage.output == 10
    assert t.weighted_tokens is None
    assert t.accounting_gap == 0.0


def test_gap_largest_bucket():
    tree = _u_rollup(fresh_input=1000, cache_read=100000, output=90)
    session = _u_rollup(fresh_input=1000, cache_read=100000, output=100)
    assert abs(rb.accounting_gap(tree, session) - 0.1) < 1e-9


def test_gap_over_tolerance_nulls_tokens():
    nodes = [_node_rollup(usage=_u_rollup(fresh_input=97, output=10)), _node_rollup("a", "root", 1, "agent", usage=_u_rollup(output=0)),
             _node_rollup("b", "root", 1, "fleet", usage=_u_rollup(output=4))]
    t = rb.rollup(nodes, W, _u_rollup(fresh_input=100, output=10))
    assert abs(t.accounting_gap - 0.03) < 1e-9
    assert t.usage == Usage(None, None, None, None, None, None)
    assert (t.sent_once, t.reprocessed, t.weighted_tokens) == (None, None, None)
    assert t.unknown_nodes == 3


def test_gap_within_tolerance_keeps_tokens():
    t = rb.rollup([_node_rollup(usage=_u_rollup(fresh_input=98))], W, _u_rollup(fresh_input=100))
    assert abs(t.accounting_gap - 0.02) < 1e-9
    assert t.usage.fresh_input == 98
    assert t.unknown_nodes == 0


def test_gap_in_process_only():
    nodes = [_node_rollup(usage=_u_rollup(output=60)), _node_rollup("a", "root", 1, "agent", usage=_u_rollup(output=40)),
             _node_rollup("w", "root", 1, "fleet", usage=_u_rollup(output=500)),
             _node_rollup("wa", "w", 2, "agent", usage=_u_rollup(output=70))]
    t = rb.rollup(nodes, W, _u_rollup(output=100))
    assert t.accounting_gap == 0.0
    assert t.usage.output == 670


def test_gap_zero_denominator():
    assert rb.accounting_gap(_u_rollup(output=5), _u_rollup()) is None
    assert rb.accounting_gap(_u_rollup(output=5), None) is None


def test_gap_skips_unknown_bucket():
    tree = _u_rollup(fresh_input=100, output=None)
    session = _u_rollup(fresh_input=100, output=50)
    assert rb.accounting_gap(tree, session) == 0.0
    assert rb.accounting_gap(Usage(**NONE5), session) is None


def test_weighted_tokens():
    nodes = [_node_rollup(usage=_u_rollup(fresh_input=10, cache_write_5m=4, cache_write_1h=1, cache_read=100, output=2))]
    assert rb.rollup(nodes, W).weighted_tokens == 10 + 5 + 2 + 10 + 10


def test_weighted_missing_model():
    nodes = [_node_rollup(usage=_u_rollup(fresh_input=10)), _node_rollup("a", "root", 1, "agent", model="haiku", usage=_u_rollup(fresh_input=1))]
    assert rb.rollup(nodes, W).weighted_tokens is None
    assert rb.rollup([_node_rollup(model=None, usage=_u_rollup(fresh_input=1))], W).weighted_tokens is None


def test_null_output_work_time_kept():
    t = rb.rollup([_node_rollup(usage=_u_rollup(output=None), sent=1000, stopped=31000)], W)
    assert t.usage.output is None
    assert t.work_s == 30.0


def test_sent_once_reprocessed():
    t = rb.rollup([_node_rollup(usage=_u_rollup(fresh_input=10, cache_write_5m=5, cache_write_1h=3, cache_read=40))], W)
    assert (t.sent_once, t.reprocessed) == (18, 40)


def test_times_derived():
    t = rb.rollup([_node_rollup(sent=0, stopped=60000, collected=72000)], W)
    assert (t.work_s, t.collect_wait_s) == (60.0, 12.0)
    t = rb.rollup([_node_rollup()], W)
    assert (t.work_s, t.collect_wait_s) == (None, None)


def test_peak_mem_is_largest():
    nodes = [_node_rollup(peak_mem_bytes=7), _node_rollup("a", "root", 1, "agent", peak_mem_bytes=3),
             _node_rollup("b", "root", 1, "agent")]
    assert rb.rollup(nodes, W).peak_mem_bytes == 7


def test_cpu_from_process_nodes():
    nodes = [_node_rollup(cpu_s=1.0), _node_rollup("a", "root", 1, "fleet", cpu_s=0.5), _node_rollup("b", "root", 1, "agent")]
    assert rb.rollup(nodes, W).cpu_s == 1.5
    assert rb.rollup([_node_rollup()], W).cpu_s is None


def test_retries_per_kind():
    nodes = [_node_rollup(), _node_rollup("a", "root", 1, "fleet"), _node_rollup("b", "root", 1, "fleet", retry_of="a", retry_kind="rework"),
             _node_rollup("c", "root", 1, "fleet", retry_of="b", retry_kind="rework"),
             _node_rollup("d", "root", 1, "fleet", retry_of="c", retry_kind="escalate"),
             _node_rollup("e", "root", 1, "fleet", retry_kind="rework")]
    assert rb.rollup(nodes, W).retries == {"rework": 2, "escalate": 1}


def test_handoffs_count():
    nodes = [_node_rollup(), _node_rollup("a", "root", 1, "fleet", handoff_in_chars=1200),
             _node_rollup("b", "a", 2, "agent", handoff_in_chars=300), _node_rollup("c", "root", 1, "agent")]
    assert rb.rollup(nodes, W).handoffs == 2


def test_crashes_count():
    nodes = [_node_rollup(status="done"), _node_rollup("a", "root", 1, "fleet", status="crashed"),
             _node_rollup("b", "root", 1, "fleet", status="stalled")]
    assert rb.rollup(nodes, W).crashes == 1


def test_cost_per_success_example():
    assert rb.cost_per_success([10, 20], ["failure", "success"]) == 30.0


def test_cost_per_success_skips_invalid():
    assert rb.cost_per_success([10, None, 20], ["success", "invalid", "success"]) == 15.0


def test_no_success():
    assert rb.cost_per_success([10, 20], ["failure", "partial"]) is None
    assert rb.cost_per_success([], []) is None


def test_format_total():
    assert rb.format_total(150, 2) == ">= 150 (unknown_nodes 2)"
    assert rb.format_total(150, 0) == "150"


def test_empty_nodes():
    t = rb.rollup([], W)
    assert (t.agents, t.depth, t.unknown_nodes, t.accounting_gap) == (0, 0, 0, None)


# --- from test_bench_run.py -----------------------------------------------------------------------------------
# Run loop, lock and resume, with a fake trial, a fake account picker and a fake stamp.

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None


def make_plugin(tmp_path, tasks=(("a-task", "light"), ("b-task", "light"), ("c-task", "heavy"))):
    plugin = tmp_path / "plugin"
    for name, tier in tasks:
        d = plugin / "bench" / "capabilities" / "tasks" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "task.json").write_text(json.dumps({"id": name, "version": 1, "capability": 1, "tier": tier}))
    return plugin


def rec(run_id, slot, status="success", reason=None):
    name, repeat, attempt = slot
    return TrialRecord(run_id, attempt, name, 1, 1, "light", repeat, {}, [], None if status == "invalid" else 1.0, status, reason, [])


class Fake:
    def __init__(self, statuses=None):
        self.statuses = statuses or {}
        self.calls = []
        self.picks = []

    def trial(self, task, slot, run_id, plugin, account):
        self.calls.append((slot, account))
        seq = self.statuses.get(slot[0], [])
        status = seq[slot[2] - 1] if slot[2] - 1 < len(seq) else "success"
        return rec(run_id, slot, status, "login" if status == "invalid" else None)

    def pick(self, sd, model, env, avoid=None, lead=False, instances=None):
        self.picks.append((Path(sd), avoid))
        print("BLOCKED noise")
        n = "a" if not avoid else "b"
        return (n, f"/cfg/{n}", n)


def stamp(plugin, task):
    return {"plugin": "1.0+abc", "dirty": False, "task": Path(task).name}


def go(tmp_path, fake, request=None, resume=False, plugin=None, **kw):
    plugin = plugin or make_plugin(tmp_path)
    home = tmp_path / "home"
    return bench_run.run(request or {"tier": "light", "reps": 1}, home, plugin, resume, fake.trial, fake.pick, stamp=stamp, **kw)


def lines(tmp_path):
    p = tmp_path / "home" / "bench" / "trials.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


@pytest.fixture
def fast_poll(monkeypatch):
    monkeypatch.setattr(bench_run, "POLL", 0.02)


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_manifest_stamp_per_task(tmp_path):
    code, rid = go(tmp_path, Fake())
    assert code == 0
    m = json.loads((tmp_path / "home" / "bench" / "runs" / f"{rid}.json").read_text())
    assert m["stamp"] == {"a-task": stamp(None, Path("a-task")), "b-task": stamp(None, Path("b-task"))}
    assert m["request"] == {"tier": "light", "reps": 1}


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_tier_selects_tasks(tmp_path):
    plugin = make_plugin(tmp_path)
    tasks = plugin / "bench" / "capabilities" / "tasks"
    assert [t.name for t in bench_run.select_tasks(plugin, {"tier": "light"})] == ["a-task", "b-task"]
    assert [t.name for t in bench_run.select_tasks(plugin, {"tier": "release"})] == ["a-task", "b-task", "c-task"]
    assert [t.name for t in bench_run.select_tasks(plugin, {"task": "c-task"})] == ["c-task"]
    assert bench_run.select_tasks(plugin, {"task": "nope"}) == []
    assert tasks.is_dir()


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_real_light_tasks():
    got = [t.name for t in bench_run.select_tasks(REPO, {"tier": "light"})]
    assert got == ["brainstorm-batch", "debug-root", "plan-lint", "route-build", "route-trivial"]  # delegate-research left the tiers (#1973)


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_appends_one_line_per_attempt(tmp_path):
    fake = Fake({"a-task": ["invalid"]})
    code, rid = go(tmp_path, fake, {"task": "a-task", "reps": 1})
    assert code == 0
    assert [(x["task"], x["attempt"], x["outcome"]["status"]) for x in lines(tmp_path)] == [("a-task", 1, "invalid"), ("a-task", 2, "success")]


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_two_attempts_max(tmp_path):
    fake = Fake({"a-task": ["invalid", "invalid", "invalid"]})
    code, rid = go(tmp_path, fake, {"task": "a-task", "reps": 1})
    assert code == 0 and len(lines(tmp_path)) == 2


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_retry_avoids_failed_account(tmp_path):
    fake = Fake({"a-task": ["invalid"]})
    go(tmp_path, fake, {"task": "a-task", "reps": 1})
    assert fake.picks[0][1] is None and fake.picks[1][1] == ["a"]
    assert [c[1] for c in fake.calls] == [("a", "/cfg/a"), ("b", "/cfg/b")]
    assert fake.picks[0][0].name == fake.calls[0][0][0] or fake.picks[0][0].parent.name == "runs"


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_pick_output_off_stdout(tmp_path, capsys):
    go(tmp_path, Fake(), {"task": "a-task", "reps": 1})
    out = capsys.readouterr()
    assert "BLOCKED noise" not in out.out and "BLOCKED noise" in out.err


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_no_account_exit_3(tmp_path):
    fake = Fake()

    def pick(*a, **k):
        raise SystemExit(3)

    fake.pick = pick
    code, rid = go(tmp_path, fake)
    assert code == 3 and rid and lines(tmp_path) == []


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_exit_zero_all_fail(tmp_path):
    fake = Fake({"a-task": ["failure"], "b-task": ["failure"]})
    assert go(tmp_path, fake)[0] == 0


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_on_start_gets_run_id(tmp_path):
    seen = []
    fake = Fake()

    def start(rid):
        seen.append((rid, len(fake.calls)))

    code, rid = go(tmp_path, fake, on_start=start)
    assert seen == [(rid, 0)]


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_progress_line_per_attempt(tmp_path, capsys):
    go(tmp_path, Fake({"a-task": ["invalid"]}), {"task": "a-task", "reps": 1})
    err = [x for x in capsys.readouterr().err.splitlines() if "a-task" in x]
    assert len(err) == 2 and "attempt 1" in err[0] and "attempt 2" in err[1]


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_missing_claude_exit_3(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    code, rid = bench_run.run({"tier": "light", "reps": 1}, tmp_path / "home", make_plugin(tmp_path), False, stamp=stamp)
    assert (code, rid) == (3, None)


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_fake_trial_needs_no_claude(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert go(tmp_path, Fake())[0] == 0


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_second_run_waits_then_runs(tmp_path):
    lock = tmp_path / "home" / "bench" / "lock"
    lock.parent.mkdir(parents=True)
    f = open(lock, "a")
    fcntl.flock(f, fcntl.LOCK_EX)
    t0 = time.monotonic()
    threading.Timer(0.3, lambda: (fcntl.flock(f, fcntl.LOCK_UN), f.close())).start()
    code, rid = go(tmp_path, Fake())
    assert code == 0 and time.monotonic() - t0 >= 0.28


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_dead_holder_lock_free(tmp_path):
    lock = tmp_path / "home" / "bench" / "lock"
    lock.parent.mkdir(parents=True)
    p = subprocess.Popen([sys.executable, "-c", "import fcntl,sys,time\nf=open(sys.argv[1],'a');fcntl.flock(f,fcntl.LOCK_EX);print('x',flush=True);time.sleep(60)", str(lock)], stdout=subprocess.PIPE)
    assert p.stdout is not None
    p.stdout.readline()
    p.kill()
    p.wait()
    t0 = time.monotonic()
    assert go(tmp_path, Fake())[0] == 0 and time.monotonic() - t0 < 5


def release_req():
    return {"tier": "release", "reps": 2}


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_resume_continues(tmp_path):
    fake = Fake()
    n = {"k": 0}
    orig = fake.trial

    def stop_after_three(task, slot, run_id, plugin, account):
        n["k"] += 1
        if n["k"] == 4:
            raise KeyboardInterrupt
        return orig(task, slot, run_id, plugin, account)

    fake.trial = stop_after_three
    code, rid = go(tmp_path, fake, release_req())
    assert code == 130 and len(lines(tmp_path)) == 3
    fake2 = Fake()
    code2, rid2 = go(tmp_path, fake2, release_req(), resume=True)
    assert code2 == 0 and rid2 == rid and len(fake2.calls) == 3
    assert len(lines(tmp_path)) == 6


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_resume_complete_new_run(tmp_path):
    _, rid = go(tmp_path, Fake(), release_req())
    code, rid2 = go(tmp_path, Fake(), release_req(), resume=True)
    assert code == 0 and rid2 != rid


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_resume_dirty_new_run(tmp_path, monkeypatch):
    fake = Fake()
    n = {"k": 0}
    orig = fake.trial

    def stop(task, slot, run_id, plugin, account):
        n["k"] += 1
        if n["k"] == 2:
            raise KeyboardInterrupt
        return orig(task, slot, run_id, plugin, account)

    fake.trial = stop
    _, rid = go(tmp_path, fake, release_req())
    dirty = lambda plugin, task: dict(stamp(plugin, task), dirty=True)  # noqa: E731
    code, rid2 = bench_run.run(release_req(), tmp_path / "home", make_plugin(tmp_path), True, Fake().trial, Fake().pick, stamp=dirty)
    assert rid2 != rid


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_resume_ignores_light(tmp_path):
    fake = Fake()
    n = {"k": 0}
    orig = fake.trial

    def stop(task, slot, run_id, plugin, account):
        n["k"] += 1
        if n["k"] == 2:
            raise KeyboardInterrupt
        return orig(task, slot, run_id, plugin, account)

    fake.trial = stop
    _, rid = go(tmp_path, fake)
    _, rid2 = go(tmp_path, Fake(), resume=True)
    assert rid2 != rid


@pytest.mark.usefixtures("fast_poll")
@pytest.mark.skipif(fcntl is None, reason="flock tests need fcntl")
def test_resume_skips_locked_manifest(tmp_path):
    fake = Fake()
    n = {"k": 0}
    orig = fake.trial

    def stop(task, slot, run_id, plugin, account):
        n["k"] += 1
        if n["k"] == 2:
            raise KeyboardInterrupt
        return orig(task, slot, run_id, plugin, account)

    fake.trial = stop
    _, rid = go(tmp_path, fake, release_req())
    f = open(tmp_path / "home" / "bench" / "runs" / f"{rid}.lock", "a")
    fcntl.flock(f, fcntl.LOCK_EX)
    try:
        _, rid2 = go(tmp_path, Fake(), release_req(), resume=True)
    finally:
        f.close()
    assert rid2 != rid


# --- from test_bench_score.py ---------------------------------------------------------------------------------
# bench_score: the optimisation-session score; no model runs, `run` is a fake that writes ledger lines.

STAMP_SCORE = {"plugin": "1.9.9+abc1234", "models": {"root": "opus"}, "backend": "in-process", "task_version": 1}
TASK = "route-build"


def _node_score() -> NodeRecord:
    u = Usage(fresh_input=10, cache_write_5m=0, cache_write_1h=0, cache_read=0, output=5, reasoning=0)
    return NodeRecord(id="n1", parent=None, depth=0, role="root", launch="stream", model="m", usage=u)


def _rec_score(run_id: str, repeat: int, status: str, score: float, cp_earned: float = 1.0) -> TrialRecord:
    return TrialRecord(run_id=run_id, attempt=1, task=TASK, task_version=1, capability=1, tier="light", repeat=repeat,
                       stamp=STAMP_SCORE, checkpoints=[Checkpoint("R1", status == "success", cp_earned, 1.0, False)],
                       score=score, status=status, invalid_reason=None, nodes=[])


def _write_score(home: Path, recs: list[TrialRecord]) -> None:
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
        _write_score(home, recs)
        return rc, run_id
    return run


def _baseline(root: Path, repeats: list[bb.Repeat], stamp=STAMP_SCORE) -> None:
    bb._write(root, {TASK: {"stamp": stamp, "run_id": "b1", "repeats": repeats}}, None)


def _rep_score(status: str, earned: float = 1.0) -> bb.Repeat:
    return bb.Repeat(status, {"R1": (earned, 1.0)}, {"work_s": 10.0})


@pytest.fixture
def dirs(tmp_path):
    home, root = tmp_path / "home", tmp_path / "root"
    home.mkdir()
    root.mkdir()
    return home, root


def test_fresh_run_only(dirs, capsys):
    home, root = dirs
    _write_score(home, [TrialRecord(**{**_rec_score("r1", 1, "failure", 0.0).__dict__})])
    recs = [_rec_score("r2", i, "success", 1.0) for i in (1, 2)]
    assert bench_score.score(TASK, 2, home, root, _fake(home, recs)) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["success_rate"] == 1.0 and out["score"] == 1.0


def test_stdout_one_object(dirs, capsys):
    home, root = dirs
    recs = [_rec_score("r2", 1, "success", 1.0), _rec_score("r2", 2, "partial", 0.5, 0.5)]
    assert bench_score.score(TASK, 2, home, root, _fake(home, recs)) == 0
    cap = capsys.readouterr()
    lines = cap.out.strip().splitlines()
    assert len(lines) == 1
    obj = json.loads(lines[0])
    assert obj["success_rate"] == 0.5 and obj["score"] == 0.75
    assert all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in obj.values())


def test_hillclimb_line_stderr(dirs, capsys):
    home, root = dirs
    recs = [_rec_score("r2", 1, "success", 1.0)]
    bench_score.score(TASK, 1, home, root, _fake(home, recs))
    cap = capsys.readouterr()
    lines = [x for x in cap.err.splitlines() if x.startswith("hillclimb_eval=")]
    assert len(lines) == 1 and f"--task {TASK}" in lines[0] and "--reps 1" in lines[0]
    assert "hillclimb_eval" not in cap.out


def test_rejected_exit_1(dirs, capsys):
    home, root = dirs
    _baseline(root, [_rep_score("success")] * 3)
    recs = [_rec_score("r2", i, "failure", 0.0, 0.0) for i in (1, 2, 3)]
    assert bench_score.score(TASK, 3, home, root, _fake(home, recs)) == 1
    cap = capsys.readouterr()
    assert "saving rejected: quality lower" in cap.err and TASK in cap.err
    assert cap.out == ""


def test_rejected_when_trial_stamp_lacks_task_version(dirs, capsys):
    home, root = dirs
    _baseline(root, [_rep_score("success")] * 3)
    recs = [_rec_score("r2", i, "failure", 0.0, 0.0) for i in (1, 2, 3)]
    for r in recs:
        r.stamp = {k: v for k, v in STAMP_SCORE.items() if k != "task_version"}
    assert bench_score.score(TASK, 3, home, root, _fake(home, recs)) == 1
    assert "saving rejected: quality lower" in capsys.readouterr().err


def test_no_baseline_prints(dirs, capsys):
    home, root = dirs
    recs = [_rec_score("r2", 1, "success", 1.0)]
    assert bench_score.score(TASK, 1, home, root, _fake(home, recs)) == 0
    cap = capsys.readouterr()
    assert "no baseline" in cap.err
    assert json.loads(cap.out)["success_rate"] == 1.0


def test_null_metric_left_out(dirs, capsys):
    home, root = dirs
    rec = _rec_score("r2", 1, "success", 1.0)
    rec.session = Usage(fresh_input=1000, cache_write_5m=0, cache_write_1h=0, cache_read=0, output=5, reasoning=0)
    rec.nodes = [_node_score()]
    assert bench_score.score(TASK, 1, home, root, _fake(home, [rec])) == 0
    cap = capsys.readouterr()
    obj = json.loads(cap.out)
    assert "weighted_tokens" not in obj and obj["success_rate"] == 1.0
    assert "weighted_tokens" in cap.err


def test_run_failure_passes_exit(dirs, capsys):
    home, root = dirs
    assert bench_score.score(TASK, 1, home, root, _fake(home, [_rec_score("r2", 1, "success", 1.0)], rc=3)) == 3
    assert capsys.readouterr().out == ""


def test_on_start_writes_stderr(dirs, capsys):
    home, root = dirs
    bench_score.score(TASK, 1, home, root, _fake(home, [_rec_score("r2", 1, "success", 1.0)]))
    cap = capsys.readouterr()
    assert "r2" in cap.err and "r2" not in cap.out


# --- from test_bench_session.py -------------------------------------------------------------------------------
# Session transcript collector: lookup by session id and nodes and calls of a root file with its subagent files.

FIX_SESSION = Path(__file__).resolve().parent / "fixtures" / "session_run"


@pytest.fixture
def home_session(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path


def _place(base: Path, work: Path) -> Path:
    folder = base / "projects" / "".join(c if c.isalnum() else "-" for c in str(work))
    folder.mkdir(parents=True)
    shutil.copy(FIX_SESSION / "s1.jsonl", folder / "s1.jsonl")
    shutil.copytree(FIX_SESSION / "s1", folder / "s1")
    return folder / "s1.jsonl"


def _nodes(path: Path):
    nodes, calls = bench_session.collect_session(path)
    return {n.id: n for n in nodes}, calls


def test_find_default_folder(home_session, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    t = _place(home_session / ".claude", work)
    assert bench_session.find_transcript("s1", work, None) == t


def test_find_account_folder(home_session, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    d = tmp_path / "acct"
    t = _place(d, work)
    assert bench_session.find_transcript("s1", work, str(d)) == t
    assert bench_session.find_transcript("s1", work, None) is None


def test_find_missing_none(home_session, tmp_path):
    assert bench_session.find_transcript("nope", tmp_path / "work", None) is None


def test_lines_count_once():
    _, calls = _nodes(FIX_SESSION / "s1.jsonl")
    assert calls["m1"].usage.output == 258
    assert calls["m1"] == Call("s1", 0, calls["m1"].usage) and calls["m2"].seq == 1


def test_reasoning_from_transcript():
    _, calls = _nodes(FIX_SESSION / "s1.jsonl")
    assert calls["m1"].usage.reasoning == 157
    assert calls["m1"].usage == Usage(4, 10, 0, 20, 258, 157)
    assert calls["m12"].usage.reasoning is None


def test_node_fields():
    nodes, calls = _nodes(FIX_SESSION / "s1.jsonl")
    root, child = nodes["s1"], nodes["tu1"]
    assert (root.launch, root.depth, root.parent, root.model) == ("headless", 0, None, "claude-test-1")
    assert (child.launch, child.role, child.model, child.depth, child.parent) == ("agent", "superlite:researcher", "claude-sub-1", 1, "s1")
    assert calls["m9"].node == "tu1"


def test_nested_parent():
    nodes, calls = _nodes(FIX_SESSION / "s1.jsonl")
    n = nodes["tu2"]
    assert (n.parent, n.depth) == ("tu1", 2)
    assert calls["m10"] == Call("tu2", 0, calls["m10"].usage) and calls["m11"].seq == 1


def test_subagent_without_meta():
    nodes, _ = _nodes(FIX_SESSION / "s1.jsonl")
    n = nodes["a3"]
    assert (n.parent, n.depth) == ("s1", 1)
    assert len(nodes) == 4


def test_no_subagents_folder(tmp_path):
    shutil.copy(FIX_SESSION / "s1.jsonl", tmp_path / "s1.jsonl")
    nodes, calls = bench_session.collect_session(tmp_path / "s1.jsonl")
    assert [n.id for n in nodes] == ["s1"] and set(calls) == {"m1", "m2"}


def test_missing_root_file(tmp_path):
    shutil.copytree(FIX_SESSION / "s1", tmp_path / "s1")
    nodes, calls = bench_session.collect_session(tmp_path / "s1.jsonl")
    assert nodes[0].id == "s1" and nodes[0].depth == 0 and len(nodes) == 4
    assert "m1" not in calls and "m9" in calls


def test_deeply_nested_line_is_skipped(tmp_path):
    deep = "[" * 100000 + "]" * 100000
    line = (FIX_SESSION / "s1.jsonl").read_text().splitlines()[2]
    (tmp_path / "s1.jsonl").write_text(deep + "\n" + line + "\n")
    nodes, calls = bench_session.collect_session(tmp_path / "s1.jsonl")
    assert [n.id for n in nodes] == ["s1"] and set(calls) == {"m2"}


def test_many_message_ids_linear(tmp_path):
    import json
    import time

    rows = [json.dumps({"type": "assistant", "message": {"id": f"m{i}", "usage": {"output_tokens": 1}}}) for i in range(60000)]
    (tmp_path / "s1.jsonl").write_text("\n".join(rows) + "\n")
    t0 = time.monotonic()
    _, calls = bench_session.collect_session(tmp_path / "s1.jsonl")
    assert len(calls) == 60000 and calls["m59999"].seq == 59999
    assert time.monotonic() - t0 < 5


# --- from test_bench_static.py --------------------------------------------------------------------------------
# Static context sizes and alarm A3 (CORE-9 T8).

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


# --- from test_bench_stream.py --------------------------------------------------------------------------------
# bench_stream: nodes, calls, init fields, tool counts and flags from a stream-json text; no model runs.

FIX_STREAM = Path(__file__).resolve().parent / "fixtures" / "stream_nested.trim.jsonl"
NESTED_STREAM = FIX_STREAM.read_text()
USAGE = {"input_tokens": 2, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 10,
         "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 10}, "output_tokens": 16}


def _t(sec: int) -> str:
    return f"2026-12-01T10:{sec // 60:02d}:{sec % 60:02d}Z"


def _use(sec: int, mid: str, tid: str, name: str, inp: dict) -> str:
    block = {"type": "tool_use", "id": tid, "name": name, "input": inp}
    return json.dumps({"type": "assistant", "timestamp": _t(sec), "parent_tool_use_id": None,
                       "message": {"id": mid, "content": [block], "usage": USAGE}})


def _res_stream(sec: int, tid: str, body: str = "ok", err: bool = False) -> str:
    block = {"type": "tool_result", "tool_use_id": tid, "content": body, **({"is_error": True} if err else {})}
    return json.dumps({"type": "user", "timestamp": _t(sec), "parent_tool_use_id": None, "message": {"content": [block]}})


def _stream_stream(*lines: str) -> str:
    return "\n".join(lines) + "\n"


def test_child_by_parent_tool_use_id():
    nodes, _, _ = bs.collect_stream(NESTED_STREAM)
    by = {n.id: n for n in nodes}
    assert set(by) == {"s1", "A1", "B1"}
    assert (by["s1"].depth, by["A1"].depth, by["B1"].depth) == (0, 1, 2)
    assert by["B1"].parent == "A1" and by["A1"].parent == "s1" and by["s1"].parent is None
    assert by["A1"].handoff_in_chars == len("do the thing") and by["A1"].reply_chars == len("child done")
    assert by["A1"].status == "done" and by["s1"].status == "done"


def test_stream_output_null():
    _, calls, _ = bs.collect_stream(NESTED_STREAM)
    u = calls["m1"].usage
    assert u.output is None and u.reasoning is None
    assert (u.fresh_input, u.cache_write_5m, u.cache_write_1h, u.cache_read) == (2, 0, 10, 100)


def test_init_session_id():
    _, _, init = bs.collect_stream(NESTED_STREAM)
    assert init["session_id"] == "s1" and init["model"] == "claude-opus-5-5"


def test_calls_per_message_id():
    _, calls, _ = bs.collect_stream(NESTED_STREAM)
    assert {m: c.node for m, c in calls.items()} == {"m1": "s1", "m2": "A1", "m3": "B1", "m4": "A1", "m5": "s1"}
    assert calls["m4"].seq == 1 and calls["m5"].seq == 1


def test_init_plugin_path():
    _, _, init = bs.collect_stream(NESTED_STREAM)
    assert init["plugins"] == [{"name": "superlite", "path": "/p/superlite"}]


def test_tool_counts():
    text = _stream_stream(_use(0, "m1", "t1", "Read", {"file_path": "a"}), _res_stream(1, "t1"),
                   _use(2, "m2", "t2", "Read", {"file_path": "b"}), _res_stream(3, "t2", "boom", err=True),
                   _use(4, "m3", "t3", "Glob", {"pattern": "*"}), _res_stream(5, "t3"))
    (root,), _, _ = bs.collect_stream(text)
    assert (root.tool_calls, root.tool_errors, root.api_calls) == (3, 1, 3)


def test_redundant_call():
    same = [_use(0, "m1", "t1", "Read", {"file_path": "a"}), _res_stream(1, "t1", "x"),
            _use(2, "m2", "t2", "Read", {"file_path": "a"}), _res_stream(3, "t2", "x")]
    (root,), _, _ = bs.collect_stream(_stream_stream(*same))
    assert root.redundant_calls == ["t2"]
    between = same[:2] + [_use(2, "m2", "e1", "Edit", {"file_path": "a"}), _res_stream(3, "e1")] + [
        _use(4, "m3", "t2", "Read", {"file_path": "a"}), _res_stream(5, "t2", "x")]
    (root,), _, _ = bs.collect_stream(_stream_stream(*between))
    assert root.redundant_calls == []
    other = same[:3] + [_res_stream(3, "t2", "y")]
    (root,), _, _ = bs.collect_stream(_stream_stream(*other))
    assert root.redundant_calls == []


def test_stall_tool_gap():
    (root,), _, _ = bs.collect_stream(_stream_stream(_use(0, "m1", "t1", "Bash", {"command": "x"}), _res_stream(601, "t1")))
    assert root.stalls == ["t1"]
    (root,), _, _ = bs.collect_stream(_stream_stream(_use(0, "m1", "t1", "Bash", {"command": "x"}), _res_stream(599, "t1")))
    assert root.stalls == []


def test_stall_api_gap():
    long = _stream_stream(_use(0, "m1", "t1", "Read", {}), _res_stream(1, "t1"), _use(302, "m2", "t2", "Read", {}), _res_stream(303, "t2"))
    (root,), _, _ = bs.collect_stream(long)
    assert root.stalls == ["t1"]
    short = _stream_stream(_use(0, "m1", "t1", "Read", {}), _res_stream(1, "t1"), _use(300, "m2", "t2", "Read", {}), _res_stream(301, "t2"))
    (root,), _, _ = bs.collect_stream(short)
    assert root.stalls == []


def test_missing_result_is_crashed():
    (root,), _, _ = bs.collect_stream(_stream_stream(_use(0, "m1", "t1", "Read", {})))
    assert root.status == "crashed"
    nodes, _, _ = bs.collect_stream(NESTED_STREAM)
    assert nodes[0].status == "done"


def test_turns_from_result():
    nodes, _, _ = bs.collect_stream(NESTED_STREAM.replace('"num_turns": 3', '"num_turns": 7'))
    assert nodes[0].turns == 7


def test_dispatch_stats_unchanged():
    from bench.mechanical_ab import harness  # seam: the harness parser reads the same fixture

    events = [json.loads(line) for line in NESTED_STREAM.splitlines()]
    stats = harness.dispatch_stats(events)
    assert [d["api_calls"] for d in stats["dispatches"]] == [2, 1]
    assert [d["description"] for d in stats["dispatches"]] == [None, None]


def test_deeply_nested_line_is_skipped_stream():
    deep = "[" * 100000 + "]" * 100000
    nodes, _, _ = bs.collect_stream(_stream_stream(deep, _use(0, "m1", "t1", "Read", {})))
    assert nodes[0].tool_calls == 1


def test_seq_zero_based_like_session():
    _, calls, _ = bs.collect_stream(NESTED_STREAM)
    assert calls["m1"].seq == 0 and calls["m4"].seq == 1 and calls["m5"].seq == 1


def test_times_are_epoch_ms_stream():
    nodes, _, _ = bs.collect_stream(NESTED_STREAM)
    root = nodes[0]
    assert isinstance(root.sent, int) and isinstance(root.stopped, int)
    assert root.sent > 10**12 and root.stopped > 10**12
    assert root.stopped - root.sent == 35_000


def test_work_s_matches_span():
    from tools.bench import bench_rollup  # seam: rollup divides the ms span by 1000

    nodes, _, _ = bs.collect_stream(NESTED_STREAM)
    assert bench_rollup.rollup(nodes, {}).work_s == 35.0


def test_root_launch_headless():
    nodes, _, _ = bs.collect_stream(NESTED_STREAM)
    assert (nodes[0].role, nodes[0].launch) == ("root", "headless")


# --- from test_bench_trial.py ---------------------------------------------------------------------------------
# Trial launch in a sealed copy, with a fake `claude` on PATH, a fake `sl` and a patched collector.

FAKE_CLAUDE = """#!{py}
import json, os, sys
if sys.argv[1:] == ["--version"]:
    print("2.1.0 (Claude Code)"); sys.exit(0)
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "env": {{k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "T3CODE_THREAD_ID", "SUPERLITE_HARNESS", "CLAUDE_CODE_SESSION_ID", "GH_CONFIG_DIR")}}, "cwd": os.getcwd()}}) + "\\n")
with open(os.environ["ORDER_LOG"], "a") as f:
    f.write("claude\\n")
mode = os.environ.get("FAKE_MODE", "ok")
if mode == "login":
    print("Not logged in"); sys.exit(1)
if mode == "boom":
    sys.exit(3)
if mode == "interrupt":
    raise KeyboardInterrupt
print(json.dumps({{"type": "system", "subtype": "init", "session_id": "s1"}}))
if mode == "quote":
    print(json.dumps({{"type": "user", "message": {{"content": [{{"type": "tool_result", "content": "Not logged in"}}]}}}}))
print(json.dumps({{"type": "result", "is_error": False, "result": "done"}}))
"""

FAKE_SL = """#!{py}
import os, sys
with open(os.environ["ORDER_LOG"], "a") as f:
    f.write("placement " + " ".join(sys.argv[1:]) + "\\n")
"""

SETUP = """import os, subprocess
from pathlib import Path

def setup(work):
    with open(os.environ["ORDER_LOG"], "a") as f:
        f.write("setup\\n")
    (work / ".superlite").mkdir(exist_ok=True)
    (work / ".superlite" / "kept.txt").write_text("x")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "worktree", "add", "-q", str(work.parent / "wt2"), "-b", "w2"], cwd=work, env=env, check=True)
"""


def _script(path: Path, body: str) -> None:
    path.write_text(body.format(py=sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def env(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _script(bin_dir / "claude", FAKE_CLAUDE)
    _script(bin_dir / "sl", FAKE_SL)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "claude.log"))
    monkeypatch.setenv("ORDER_LOG", str(tmp_path / "order.log"))
    monkeypatch.setattr(bench_trial, "SL", str(bin_dir / "sl"))
    monkeypatch.setattr(bench_trial.run_config, "resolve", lambda *a, **k: {"lead": {"model": "opus", "effort": "high"}})
    return tmp_path


class Calls:
    def __init__(self, status="success"):
        self.status = status
        self.collect = []
        self.cleaned = []
        self.cleaned_exists = []
        self.texts = []
        self.events = []


@pytest.fixture
def calls(env, monkeypatch):
    c = Calls()

    def fake_collect(stream, run_dirs, work, task, meta, weights, before=None):
        c.collect.append({"stream": stream, "run_dirs": run_dirs, "work": work, "meta": meta, "weights": weights, "before": before})
        c.events.append("collect")
        c.texts.append((Path(stream).read_text(), (Path(stream).parent / "stderr.txt").read_text()))
        return TrialRecord(meta.run_id, meta.slot[2], meta.slot[0], 1, 1, "light", meta.slot[1], meta.stamp, [], 1.0,
                           c.status, meta.invalid_reason, [])

    def fake_cleanup(clone):
        c.cleaned.append(Path(clone))
        c.cleaned_exists.append(Path(clone).exists())
        c.events.append("cleanup")

    monkeypatch.setattr(bench_trial.bench_collect, "collect_trial", fake_collect)
    monkeypatch.setattr(golden_seal, "cleanup", fake_cleanup)
    return c


def mk_task(base: Path, **over) -> Path:
    t = base / "task"
    (t / "start").mkdir(parents=True)
    (t / "start" / "README.md").write_text("hi")
    (t / "prompt.md").write_text("Build it.")
    spec = {"id": "t", "version": 1, "capability": 1, "tier": "light", "checkpoints": ["R1"], "required": [],
            "decision_keys": [], "allowed_tools": ["Bash", "Read"], "max_turns": 40, "time_limit_s": 1800, "fleet": False}
    spec.update(over)
    (t / "task.json").write_text(json.dumps(spec))
    return t


def _run_trial(env, task, account=("a", "/acct/a")):
    return bench_trial.run_trial(task, ("t", 1, 1), "r1", REPO, account)


def _log(env):
    return [json.loads(x) for x in (env / "claude.log").read_text().splitlines()]


def test_make_work_one_commit(tmp_path):
    t = mk_task(tmp_path)
    work = bench_trial.make_work(t, tmp_path / "out")
    assert work == tmp_path / "out" / "work"
    git = lambda *a: subprocess.run(["git", *a], cwd=work, env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                                    capture_output=True, text=True).stdout.strip()
    assert git("rev-list", "--count", "HEAD") == "1" and git("branch", "--show-current") == "main"
    assert git("remote") == "" and (work / "README.md").is_file()


def test_env_drops_caller_identity(monkeypatch):
    for k in ("T3CODE_THREAD_ID", "SUPERLITE_HARNESS", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.setenv(k, "x")
    e = bench_trial.trial_env("/acct/a")
    assert not {"T3CODE_THREAD_ID", "SUPERLITE_HARNESS", "CLAUDE_CODE_SESSION_ID"} & set(e)
    assert e["GH_CONFIG_DIR"] == golden_seal._env()["GH_CONFIG_DIR"]


def test_default_dir_unset(env, calls, monkeypatch):
    default = str(Path.home() / ".claude")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/leak")
    assert "CLAUDE_CONFIG_DIR" not in bench_trial.trial_env(default)
    _run_trial(env, mk_task(env), ("d", default))
    assert calls.collect[-1]["meta"].config_dir is None and _log(env)[-1]["env"]["CLAUDE_CONFIG_DIR"] is None
    _run_trial(env, mk_task(env / "x"), ("a", "/acct/a"))
    assert calls.collect[-1]["meta"].config_dir == "/acct/a" and _log(env)[-1]["env"]["CLAUDE_CONFIG_DIR"] == "/acct/a"


def test_cmd_pins_sources(env, calls):
    _run_trial(env, mk_task(env))
    a = _log(env)[0]["argv"]
    assert a[a.index("--setting-sources") + 1] == "" and a[a.index("--plugin-dir") + 1] == str(REPO)
    assert a[a.index("--allowedTools") + 1] == "Bash,Read" and a[a.index("--max-turns") + 1] == "40"
    assert a[a.index("--model") + 1] == "opus" and a[a.index("--effort") + 1] == "high"


def test_allowed_tools_joined(env, calls):
    _run_trial(env, mk_task(env, allowed_tools=["Bash", "Read"]))
    a = _log(env)[0]["argv"]
    assert "Bash,Read" in a


def _fixture_plugin(base: Path, git: bool) -> Path:
    plugin = base / "plugin"
    (plugin / ".claude-plugin").mkdir(parents=True)
    (plugin / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "9.8.7"}))
    if git:
        genv = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        ident = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        for args in (["init", "-q"], ["add", "-A"], [*ident, "commit", "-q", "-m", "x"]):
            subprocess.run(["git", *args], cwd=plugin, env=genv, check=True, capture_output=True)
    return plugin


def test_stamp_from_task(env):
    plugin = _fixture_plugin(env, git=True)
    genv = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=plugin, env=genv, capture_output=True, text=True).stdout.strip()
    s = bench_trial.stamp(plugin, mk_task(env))
    assert (s["turn_limit"], s["time_limit_s"], s["models"], s["claude_code"], s["backend"]) == (40, 1800, {"root": "opus"}, "2.1.0", "in-process")
    assert s["plugin"] == f"9.8.7+{sha}" and s["dirty"] is False
    assert bench_trial.stamp(plugin, mk_task(env / "f", fleet=True))["backend"] == "pane"


def test_stamp_without_git(env, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(env))
    plugin = _fixture_plugin(env, git=False)
    s = bench_trial.stamp(plugin, mk_task(env))
    # No repository: the bare version, and dirty is False (a failed `git status` counts as clean).
    assert s["plugin"] == "9.8.7" and s["dirty"] is False


def test_stream_outside_work(env, calls):
    calls.status = "failure"
    _run_trial(env, mk_task(env))
    c = calls.collect[0]
    folder = env / "home" / "bench" / "runs" / "r1" / "t.1.1"
    assert c["stream"] == folder / "stream.jsonl" and (folder / "stderr.txt").is_file()
    assert not str(c["stream"]).startswith(str(c["work"]) + os.sep) and c["run_dirs"] == [c["work"] / ".superlite"]


def test_trial_folder_kept_unless_success(env, calls):
    folder = env / "home" / "bench" / "runs" / "r1" / "t.1.1"
    _run_trial(env, mk_task(env))
    assert not folder.exists()
    calls.status = "failure"
    _run_trial(env, mk_task(env / "y"))
    assert (folder / "stream.jsonl").is_file() and (folder / "stderr.txt").is_file()


def test_login_error_invalid(env, calls, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "login")
    _run_trial(env, mk_task(env))
    assert calls.collect[0]["meta"].invalid_reason == "account"


def test_mark_in_green_stream_ignored(env, calls, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "quote")
    _run_trial(env, mk_task(env))
    assert calls.collect[0]["meta"].invalid_reason is None


def test_fleet_setup_then_placement(env, calls, monkeypatch):
    t = mk_task(env, fleet=True)
    (t / "setup.py").write_text(SETUP)
    _run_trial(env, t)
    order = (env / "order.log").read_text().splitlines()
    assert order[0] == "setup" and order[-1] == "claude" and len(order) == 4
    assert all(x.startswith("placement fleet placement local --plan ") for x in order[1:3])
    assert {x.rsplit(" ", 1)[1] for x in order[1:3]} == {str(calls.cleaned[0] / ".superlite"), str(calls.cleaned[0].parent / "wt2" / ".superlite")}
    # the trees after setup.py: a worktree the set-up made is never judged as the model's work
    before = calls.collect[0]["before"]
    assert before is not None and {Path(p).resolve() for p in before} == {calls.cleaned[0].resolve(), (calls.cleaned[0].parent / "wt2").resolve()}


def test_superlite_folder_kept(env, calls):
    t = mk_task(env)
    (t / "setup.py").write_text(SETUP)
    seen = []
    orig = bench_trial.bench_process.run_measured

    def spy(cmd, e, cwd, timeout, **kw):
        seen.append((cwd / ".superlite" / "kept.txt").is_file())
        return orig(cmd, e, cwd, timeout, **kw)

    bench_trial.bench_process.run_measured = spy
    try:
        _run_trial(env, t)
    finally:
        bench_trial.bench_process.run_measured = orig
    assert seen == [True]


def test_order_collect_then_cleanup(env, calls):
    _run_trial(env, mk_task(env))
    assert calls.events == ["collect", "cleanup"]


def test_cleanup_sees_the_workspace(env, calls):
    folder = env / "home" / "bench" / "runs" / "r1" / "t.1.1"
    _run_trial(env, mk_task(env))
    assert calls.cleaned_exists == [True] and not folder.exists()


def test_stale_trial_folder_is_cleared(env, calls):
    folder = env / "home" / "bench" / "runs" / "r1" / "t.1.1"
    folder.mkdir(parents=True)
    (folder / "stream.jsonl").write_text(json.dumps({"type": "system", "subtype": "init", "session_id": "OLD"}) + "\n")
    (folder / "stderr.txt").write_text("OLD STDERR\n")
    _run_trial(env, mk_task(env))
    stream, err = calls.texts[0]
    assert "OLD" not in stream and "OLD" not in err and '"s1"' in stream


def test_cleanup_on_error(env, calls, monkeypatch):
    monkeypatch.setattr(bench_trial.bench_collect, "collect_trial", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        _run_trial(env, mk_task(env))
    assert len(calls.cleaned) == 1


def test_interrupt_skips_collect(env, calls, monkeypatch):
    monkeypatch.setattr(bench_trial.bench_process, "run_measured", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        _run_trial(env, mk_task(env))
    assert calls.collect == [] and len(calls.cleaned) == 1


def test_spawn_failure_invalid_record(env, calls, monkeypatch):
    monkeypatch.setattr(bench_trial.bench_process, "run_measured", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("claude")))
    rec = _run_trial(env, mk_task(env))
    assert (rec.status, rec.invalid_reason) == ("invalid", "spawn") and calls.collect == [] and len(calls.cleaned) == 1


def test_exit_before_init_is_spawn(env, calls, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "boom")
    rec = _run_trial(env, mk_task(env))
    assert (rec.status, rec.invalid_reason) == ("invalid", "spawn")


def test_placement_local_for_every_task(env, calls):
    _run_trial(env, mk_task(env, fleet=False))
    order = (env / "order.log").read_text().splitlines()
    assert len(order) == 2 and order[0].startswith("placement fleet placement local --plan ") and order[1] == "claude"


# --- from test_bench_usage.py ---------------------------------------------------------------------------------
# bench_usage: per-message-id usage with nullable buckets and session totals from `result.modelUsage`.

FIX_USAGE = Path(__file__).resolve().parent / "fixtures"


def _ev(mid: str, usage: dict, type_: str = "assistant", **extra) -> str:
    return json.dumps({"type": type_, "message": {"id": mid, "usage": usage}, **extra})


def _res_usage(sid: str, model_usage: dict, usage: dict | None = None) -> str:
    return json.dumps({"type": "result", "session_id": sid, "usage": usage or {}, "modelUsage": model_usage})


FULL = {"input_tokens": 1, "cache_read_input_tokens": 4, "output_tokens": 5,
        "cache_creation": {"ephemeral_5m_input_tokens": 2, "ephemeral_1h_input_tokens": 3}}


def test_largest_snapshot_wins():
    text = "\n".join([_ev("m1", {**FULL, "output_tokens": 3}), _ev("m1", {**FULL, "output_tokens": 410})])
    got = bu.parse_usage_lines(text)
    assert got == {"m1": Usage(fresh_input=1, cache_write_5m=2, cache_write_1h=3, cache_read=4, output=410, reasoning=None)}


def test_largest_snapshot_wins_any_order():
    text = "\n".join([_ev("m1", {**FULL, "output_tokens": 410}), _ev("m1", {**FULL, "output_tokens": 3})])
    assert bu.parse_usage_lines(text)["m1"].output == 410


def test_unsplit_cache_write():
    text = _ev("m1", {"input_tokens": 1, "cache_creation_input_tokens": 50, "cache_read_input_tokens": 0, "output_tokens": 2})
    got = bu.parse_usage_lines(text)["m1"]
    assert (got.cache_write_5m, got.cache_write_1h) == (50, 0)


def test_bucket_mapping():
    usage = {"input_tokens": 11, "cache_creation_input_tokens": 99, "cache_read_input_tokens": 44, "output_tokens": 55,
             "cache_creation": {"ephemeral_5m_input_tokens": 22, "ephemeral_1h_input_tokens": 33},
             "output_tokens_details": {"thinking_tokens": 6}}
    got = bu.parse_usage_lines(_ev("m1", usage))["m1"]
    assert got == Usage(fresh_input=11, cache_write_5m=22, cache_write_1h=33, cache_read=44, output=55, reasoning=6)


def test_duplicate_id_counts_once():
    got = bu.parse_usage_lines((FIX_USAGE / "usage_dup.trim.jsonl").read_text(encoding="utf-8"))
    assert set(got) == {"m1", "m2"}
    assert got["m1"] == Usage(fresh_input=2, cache_write_5m=0, cache_write_1h=900, cache_read=14000, output=258, reasoning=40)
    assert got["m2"] == Usage(fresh_input=3, cache_write_5m=0, cache_write_1h=120, cache_read=14900, output=392, reasoning=0)
    assert sum(u.output or 0 for u in got.values()) == 650


def test_missing_is_null():
    got = bu.parse_usage_lines(_ev("m1", {"input_tokens": 1, "output_tokens": 2}))["m1"]
    assert got.cache_read is None
    assert got.reasoning is None
    assert (got.cache_write_5m, got.cache_write_1h) == (None, None)
    zero = bu.parse_usage_lines(_ev("m1", {"input_tokens": 1, "output_tokens": 2, "cache_read_input_tokens": 0}))["m1"]
    assert zero.cache_read == 0


def test_missing_then_reported_keeps_value():
    text = "\n".join([_ev("m1", {"output_tokens": 2}), _ev("m1", {"output_tokens": 2, "cache_read_input_tokens": 7})])
    assert bu.parse_usage_lines(text)["m1"].cache_read == 7


def test_reasoning_subset():
    got = bu.parse_usage_lines(_ev("m1", {**FULL, "output_tokens_details": {"thinking_tokens": 30}}))["m1"]
    assert got.reasoning == 30
    assert got.output == 5


def test_no_char_estimate():
    text = "\n".join([
        json.dumps({"type": "assistant", "message": {"id": "m1", "content": [{"type": "text", "text": "x" * 4000}]}}),
        json.dumps({"type": "assistant", "message": {"id": "m2", "content": [{"type": "thinking", "thinking": "y" * 900}],
                                                     "usage": {"output_tokens": 4}}}),
        "not json", "", "[1, 2]",
    ])
    got = bu.parse_usage_lines(text)
    assert set(got) == {"m2"}
    assert got["m2"].reasoning is None
    assert got["m2"].output == 4


def test_transcript_lines():
    line = {"parentUuid": "p", "isSidechain": False, "type": "assistant", "uuid": "u1", "sessionId": "s1",
            "timestamp": "2026-12-09T10:00:00.000Z",
            "message": {"id": "msg_01", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
                        "content": [{"type": "text", "text": "hi"}], "usage": {**FULL, "output_tokens_details": {"thinking_tokens": 3}}}}
    stream = {"type": "assistant", "parent_tool_use_id": None, "session_id": "s1",
              "message": {"id": "msg_01", "model": "claude-opus-5-5", "content": [{"type": "text", "text": "hi"}],
                          "usage": {**FULL, "output_tokens_details": {"thinking_tokens": 3}}}}
    a = bu.parse_usage_lines(json.dumps(line))
    b = bu.parse_usage_lines(json.dumps(stream))
    assert a == b == {"msg_01": Usage(fresh_input=1, cache_write_5m=2, cache_write_1h=3, cache_read=4, output=5, reasoning=3)}


def test_session_totals_two_sessions():
    text = "\n".join([_res_usage("a", {"opus": {"outputTokens": 10}}), _res_usage("a", {"opus": {"outputTokens": 30}}),
                      _res_usage("b", {"opus": {"outputTokens": 5}})])
    got = bu.session_totals(text)
    assert got is not None
    assert got.output == 35


def test_no_result_none():
    assert bu.session_totals(_ev("m1", FULL)) is None
    assert bu.session_totals("") is None


def test_totals_from_model_usage():
    text = _res_usage("s1", {"claude-opus-5-5": {"outputTokens": 1601}, "claude-haiku-5-5": {"outputTokens": 9}},
                usage={"output_tokens": 1244})
    got = bu.session_totals(text)
    assert got is not None
    assert got.output == 1610


def test_totals_bucket_mapping():
    mu = {"opus": {"inputTokens": 12, "cacheCreationEphemeral5mInputTokens": 25128, "cacheCreationEphemeral1hInputTokens": 18732,
                   "cacheReadInputTokens": 119149, "outputTokens": 1601, "thinkingTokens": 175, "costUSD": 1.5}}
    got = bu.session_totals(_res_usage("s1", mu))
    assert got == Usage(fresh_input=12, cache_write_5m=25128, cache_write_1h=18732, cache_read=119149, output=1601, reasoning=175)
    unsplit = bu.session_totals(_res_usage("s1", {"opus": {"inputTokens": 1, "cacheCreationInputTokens": 50, "cacheReadInputTokens": 0,
                                                     "outputTokens": 2}}))
    assert unsplit is not None
    assert (unsplit.cache_write_5m, unsplit.cache_write_1h) == (50, 0)
    assert unsplit.reasoning is None


def test_deeply_nested_line_is_skipped_usage():
    deep = "[" * 100000 + "]" * 100000
    text = "\n".join([deep, _ev("m1", FULL), _res_usage("s1", {"opus": {"outputTokens": 7}}), deep])
    assert set(bu.parse_usage_lines(text)) == {"m1"}
    got = bu.session_totals(text)
    assert got is not None
    assert got.output == 7
