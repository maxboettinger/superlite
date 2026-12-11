"""`sl bench` command: parsing, exit codes, output shape and dispatch, with fake modules."""
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench  # noqa: E402

FIXTURE = REPO / "tests" / "bench" / "fixtures" / "ledger_run"


@pytest.fixture(autouse=True)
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


@pytest.mark.parametrize("argv", [["run", "--tier", "nope"], ["run"], ["bogus"], []])
def test_usage_error_exit_2(argv, monkeypatch):
    fake_run(monkeypatch)
    assert bench.main(argv) == 2


def test_tier_and_task_exclusive(monkeypatch):
    fake_run(monkeypatch)
    assert bench.main(["run", "--tier", "light", "--task", "x"]) == 2


def test_baseline_run_and_static_exclusive(monkeypatch):
    fake_module(monkeypatch, "bench_baseline", record=lambda *a: 0)
    assert bench.main(["baseline", "record", "--run", "r1", "--static"]) == 2
    assert bench.main(["baseline", "record"]) == 2


def test_layer_command_zero_when_all_fail(monkeypatch):
    fake_run(monkeypatch, code=0)
    assert bench.main(["run", "--tier", "light", "--reps", "1"]) == 0


def test_run_id_lines(monkeypatch, capsys):
    calls = fake_run(monkeypatch)
    assert bench.main(["run", "--tier", "release", "--resume"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "r1" and out[-1] == "run_id=r1"
    assert calls == [({"tier": "release", "reps": 3}, True)]


def test_run_failure_exit_has_no_run_id(monkeypatch, capsys):
    fake_run(monkeypatch, code=3, rid=None)
    assert bench.main(["run", "--task", "route-build"]) == 3
    assert capsys.readouterr().out == ""


def test_json_when_piped(tmp_path, capsys):
    run = tmp_path / "run"
    run.mkdir()
    stop = {"ev": "stop", "agent_id": "w1", "transcript": str(FIXTURE / "w1.jsonl")}
    (run / "metrics.jsonl").write_text(json.dumps(stop) + "\n")
    assert bench.main(["collect", "--run", str(run)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["nodes"] and "agents" in data["totals"]


def test_plan_flag_every_leaf(monkeypatch):
    fake_run(monkeypatch)
    for argv in (["run", "--tier", "light"], ["gate", "--run", "r1"], ["collect", "--run", str(FIXTURE)], ["report"],
                 ["score", "--task", "t"], ["baseline", "record", "--static"]):
        args = bench.build_parser().parse_args([*argv, "--plan", "x"])
        assert args.plan == "x"


def git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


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


def test_task_request_carries_reps(monkeypatch):
    calls = fake_run(monkeypatch)
    assert bench.main(["run", "--task", "route-build", "--reps", "2"]) == 0
    assert bench.main(["run", "--task", "route-build"]) == 0
    assert calls == [({"task": "route-build", "reps": 2}, False), ({"task": "route-build", "reps": 1}, False)]
