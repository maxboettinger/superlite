"""#1782 `--task Tn --fast PATHS`: the paths Tn's **Tests:** cmd= does not name run next through the project's fast runner, one merged summary."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import run_tests as rt  # noqa: E402
from _fixtures import DISK_FREE  # noqa: E402

RUN_TESTS = (rt.SCRIPTS / "run_tests.py")
PLAN = "# Plan\n\n### T1 a\n**Owns:** x.py\n**Tests:** fast cmd={cmd}\n"
GREEN_B = "def test_b():\n    print('leftover-marker')\n"
RED_B = "def test_b():\n    print('leftover-marker')\n    assert False\n"
NOTE = "run_tests: --fast paths not in T1's **Tests:** cmd=, run next through the project's fast runner: tests/test_b.py"


def setup(tmp_path, cmd="sh tests/a.sh", config=None, a_exit=0, b=GREEN_B):
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    if config is not None:
        (sl / "test-cmd.json").write_text(json.dumps(config), encoding="utf-8")
    (sl / "plan.md").write_text(PLAN.format(cmd=cmd), encoding="utf-8")
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    t = tmp_path / "tests"
    t.mkdir(exist_ok=True)
    (t / "a.sh").write_text(f"echo cmd-half-marker; exit {a_exit}\n", encoding="utf-8")
    (t / "c.sh").write_text("exit 0\n", encoding="utf-8")
    (t / "test_b.py").write_text(b, encoding="utf-8")
    (t / "test_other.py").write_text("def test_other():\n    assert False\n", encoding="utf-8")
    return sl


def run(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), PYTHONIOENCODING="utf-8")
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        env.pop(k, None)
    sl = tmp_path / ".superlite"
    return subprocess.run([sys.executable, str(RUN_TESTS), *map(str, args), "--log", str(sl / "i.jsonl"), "--ledger", str(sl / "l.md"),
                           "--summary", str(sl / "test-summary.json")], capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)


def task(tmp_path, *paths, extra=()):
    return run(tmp_path, "--task", "T1", "--plan", ".superlite/plan.md", "--fast", *paths, *extra)


def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def incidents(tmp_path):
    p = tmp_path / ".superlite" / "i.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def ledger_lines(tmp_path):
    p = tmp_path / ".superlite" / "l.md"
    return [x for x in p.read_text(encoding="utf-8").splitlines() if x.startswith("- tests")] if p.exists() else []


def test_leftover_py_runs_after_cmd(tmp_path):
    setup(tmp_path)
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 0, cp.stderr
    s = summary(tmp_path)
    assert (s["passed"], s["failed"]) == (2, 0), s
    assert s["paths_run_after_cmd"] == ["tests/test_b.py"] and "paths_not_run" not in s
    lines = ledger_lines(tmp_path)
    assert len(lines) == 1 and lines[0].startswith("- tests fast passed=2 failed=0"), lines
    assert cp.stderr.count(NOTE) == 1, cp.stderr
    assert cp.stderr.index("runs its **Tests:** cmd:") < cp.stderr.index(NOTE), cp.stderr
    outs = s["outputs"]
    assert len(outs) == 2 and outs[0] != outs[1] and s["output"] == outs[0]
    assert "cmd-half-marker" in Path(outs[0]).read_text(encoding="utf-8")
    assert "leftover-marker" in Path(outs[1]).read_text(encoding="utf-8")
    assert not list((tmp_path / ".superlite").glob("test-summary.cmd*.json")) and not list((tmp_path / ".superlite").glob("test-summary.paths*.json"))


def test_leftover_red_makes_call_red(tmp_path):
    setup(tmp_path, b=RED_B)
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 1, cp.stderr
    s = summary(tmp_path)
    assert (s["passed"], s["failed"]) == (1, 1), s
    assert any(f.startswith("tests/test_b.py") for f in s["failures"]), s
    red = [e for e in incidents(tmp_path) if e.get("file") == "tests/test_b.py" and e.get("kind") == "test-failure"]
    assert red and red[0].get("task") == "T1", incidents(tmp_path)


def test_cmd_red_leftover_green(tmp_path):
    setup(tmp_path, a_exit=1)
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 1, cp.stderr
    s = summary(tmp_path)
    assert s["passed"] == 1 and s["failed"] == 1, s


def test_green_call_closes_task_failures(tmp_path):
    setup(tmp_path, b=RED_B)
    assert task(tmp_path, "tests/a.sh", "tests/test_b.py").returncode == 1
    (tmp_path / "tests" / "test_b.py").write_text(GREEN_B, encoding="utf-8")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 0, cp.stderr
    ents = [e for e in incidents(tmp_path) if e.get("file") == "tests/test_b.py" and e.get("kind") == "test-failure"]
    assert len(ents) >= 2 and ents[0].get("task") == "T1", ents
    assert ents[-1].get("resolution") == "fixed", ents


def test_non_runnable_leftover_stays_named(tmp_path):
    setup(tmp_path)
    cp = task(tmp_path, "tests/a.sh", "tests/c.sh")
    assert cp.returncode == 0, cp.stderr
    s = summary(tmp_path)
    assert s["paths_not_run"] == ["tests/c.sh"] and "paths_run_after_cmd" not in s, s
    assert "run_tests: --fast paths not run: tests/c.sh (T1's" in cp.stderr, cp.stderr


def test_mixed_leftover(tmp_path):
    setup(tmp_path)
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", "tests/c.sh", "tests/gone.py")
    s = summary(tmp_path)
    assert s["passed"] == 2, (s, cp.stderr)
    assert s["paths_run_after_cmd"] == ["tests/test_b.py"]
    assert s["paths_not_run"] == ["tests/c.sh", "tests/gone.py"]


def test_no_fast_runner_keeps_naming(tmp_path):
    setup(tmp_path, config={"language": "python", "test": "sh run-all.sh"})
    (tmp_path / "run-all.sh").write_text("touch run-all.ran\n", encoding="utf-8")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 0, cp.stderr
    s = summary(tmp_path)
    assert s["passed"] == 1 and s["paths_not_run"] == ["tests/test_b.py"], s
    assert not (tmp_path / "run-all.ran").exists()


def test_passthrough_keeps_naming(tmp_path):
    setup(tmp_path)
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", extra=("--", "-x"))
    s = summary(tmp_path)
    assert s["paths_not_run"] == ["tests/test_b.py"] and s["passed"] == 1, (s, cp.stderr)
    assert "paths_run_after_cmd" not in s


def test_cmd_no_result_keeps_naming(tmp_path):
    setup(tmp_path, cmd="no-such-cmd-1782", b="def test_b():\n    open('b.ran', 'w').close()\n")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 2, cp.stderr
    assert summary(tmp_path)["paths_not_run"] == ["tests/a.sh", "tests/test_b.py"]
    assert not (tmp_path / "b.ran").exists()
    assert NOTE not in cp.stderr, cp.stderr
    assert "run them without --task: run_tests --fast tests/test_b.py" in cp.stderr, cp.stderr


EMPTY_B = "X = 1\n"


def check_leftover_stop(tmp_path):
    s = summary(tmp_path)
    assert s["error"].startswith("pytest collected nothing"), s
    assert s["passed"] == 1, s
    stops = [e for e in incidents(tmp_path) if e.get("kind") == "no-result"]
    assert stops and stops[-1].get("task") == "T1", incidents(tmp_path)


def test_leftover_no_result_keeps_cmd_counts(tmp_path):
    setup(tmp_path, b=EMPTY_B)
    alone = run(tmp_path, "--fast", "tests/test_b.py")
    (tmp_path / ".superlite" / "i.jsonl").unlink()
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == alone.returncode != 0, (cp.stderr, alone.stderr)
    check_leftover_stop(tmp_path)
    assert not ledger_lines(tmp_path)[1:], ledger_lines(tmp_path)
    counts = [ln for ln in cp.stdout.splitlines() if re.fullmatch(r"\d+ \d+ \d+ [\d.]+", ln)]
    assert len(counts) == 1 and counts[0].startswith("1 0 0 "), cp.stdout


def test_leftover_limit_keeps_cmd_counts(tmp_path):
    setup(tmp_path, b="import time\n\n\ndef test_b():\n    time.sleep(5)\n")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", extra=("--limit", "1"))
    assert cp.returncode == 2, cp.stderr
    s = summary(tmp_path)
    assert s["passed"] == 1 and "wall-clock limit" in s["error"], s
    assert s["paths_run_after_cmd"] == ["tests/test_b.py"], s
    assert [e for e in incidents(tmp_path) if e.get("kind") == "no-result"], incidents(tmp_path)


def test_leftover_limit_background_first_summary_is_merged(tmp_path):
    setup(tmp_path, b="import time\n\n\ndef test_b():\n    time.sleep(5)\n")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", extra=("--background", "--limit", "1"))
    assert cp.returncode == 0, cp.stderr
    w = wait_on(tmp_path, cp)
    assert w.returncode != 0, w.stderr
    s = summary(tmp_path)
    assert s["passed"] == 1 and "wall-clock limit" in s["error"], s


def test_merged_run_keeps_existing_scratch_names(tmp_path):
    sl = setup(tmp_path)
    keep = {sl / "test-summary.cmd.json": "{\"keep\": 1}", sl / "test-summary.paths.json": "{\"keep\": 2}"}
    for p, text in keep.items():
        p.write_text(text, encoding="utf-8")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 0, cp.stderr
    for p, text in keep.items():
        assert p.read_text(encoding="utf-8") == text
    assert not [p for p in sl.glob("test-summary.*-*.json") if p.name.startswith(("test-summary.cmd-", "test-summary.paths-"))]


def wait_on(tmp_path, cp):
    path = next(ln.split(": ", 1)[1] for ln in cp.stdout.splitlines() if ln.startswith("summary: "))
    return run(tmp_path, "--wait", path)


def test_background_leftover_stop_first_summary_is_merged(tmp_path):
    setup(tmp_path, b=EMPTY_B)
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", extra=("--background",))
    assert cp.returncode == 0, cp.stderr
    w = wait_on(tmp_path, cp)
    assert w.returncode != 0, w.stderr
    check_leftover_stop(tmp_path)


def test_background_merged_wait(tmp_path):
    setup(tmp_path)
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", extra=("--background",))
    assert cp.returncode == 0, cp.stderr
    w = wait_on(tmp_path, cp)
    assert w.returncode == 0, w.stderr
    assert json.loads(w.stdout)["passed"] == 2


def test_merged_run_skips_project_check(tmp_path):
    setup(tmp_path, config={"language": "python", "test": "python -m pytest {files}", "check": "touch check.ran"})
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py")
    assert cp.returncode == 0, cp.stderr
    assert summary(tmp_path)["passed"] == 2
    assert not (tmp_path / "check.ran").exists()


GATE = "maxapp: waiting for the build gate (cpu; 1 running, 1 waiting)"


def test_cmd_half_limit_names_runnable_leftover(tmp_path):
    setup(tmp_path, b=GREEN_B)
    (tmp_path / "tests" / "a.sh").write_text("sleep 5\n", encoding="utf-8")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", extra=("--limit", "1"))
    assert cp.returncode == 2, cp.stderr
    assert "run them without --task: run_tests --fast tests/test_b.py" in cp.stderr, cp.stderr
    assert summary(tmp_path)["paths_not_run"] == ["tests/test_b.py"]


def test_cmd_half_limit_keeps_worktree_flag(tmp_path):
    setup(tmp_path, b=GREEN_B)
    (tmp_path / "tests" / "a.sh").write_text("sleep 5\n", encoding="utf-8")
    cp = task(tmp_path, "tests/a.sh", "tests/test_b.py", extra=("--limit", "1"))
    assert cp.returncode == 2, cp.stderr
    assert summary(tmp_path).get("worktree") is True, summary(tmp_path)


def inprocess(tmp_path, monkeypatch, fail):
    setup(tmp_path)
    for k, v in {**DISK_FREE, "SUPERLITE_HOME": str(tmp_path / "home")}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(tmp_path)
    real = rt.half_run

    def half(a, half, fast, scratch, **extra):
        if half == "paths":
            raise fail
        return real(a, half, fast, scratch, **extra)

    monkeypatch.setattr(rt, "half_run", half)
    sl = tmp_path / ".superlite"
    return rt.run_main(["--task", "T1", "--plan", ".superlite/plan.md", "--fast", "tests/a.sh", "tests/test_b.py", "--log", str(sl / "i.jsonl"),
                        "--ledger", str(sl / "l.md"), "--summary", str(sl / "test-summary.json")])


def test_leftover_gate_queued_limit_is_not_started(tmp_path, monkeypatch, capsys):
    rc = inprocess(tmp_path, monkeypatch, rt.LimitHit(1.0, f"x\n{GATE}\n", "pytest"))
    err = capsys.readouterr().err
    assert rc == 2, err
    assert "no test ran: the command was still queued at a build gate" in err, err
    assert not [e for e in incidents(tmp_path) if e.get("kind") == "no-result"], incidents(tmp_path)
    s = summary(tmp_path)
    assert s["passed"] == 1 and s["error"].startswith("not started: queued at the build gate"), s


def test_leftover_crash_prints_traceback_and_line(tmp_path, monkeypatch, capsys):
    rc = inprocess(tmp_path, monkeypatch, RuntimeError("boom-1782"))
    err = capsys.readouterr().err
    assert rc == 2, err
    assert "Traceback" in err and "boom-1782" in err, err
    assert "run_tests: crashed in the leftover --fast run: RuntimeError('boom-1782')" in err, err
