"""#1372 a --task, fleet worker or --worker run without an isolated tree names the worktree it tested; a gate grant line closes a queue span."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import run_tests as rt  # noqa: E402
from _fixtures import DISK_FREE as _DISK_FREE  # noqa: E402

DISK_FREE = {**_DISK_FREE, "SUPERLITE_MACHINE_LIMIT": "0"}  # conftest's machine-independent values, set back after a SUPERLITE_* strip

RUN_TESTS = (rt.SCRIPTS / "run_tests.py")
TAIL = "tested the worktree (no isolated tree)"
GATE = "maxapp: waiting for the build gate (cpu; 1 running, 1 waiting)"


def project(tmp_path, plan, config=None):
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    if config is not None:
        (sl / "test-cmd.json").write_text(json.dumps(config), encoding="utf-8")
    (sl / "plan.md").write_text(plan, encoding="utf-8")


def go(tmp_path, *args, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), PYTHONIOENCODING="utf-8", **extra)
    sl = tmp_path / ".superlite"
    return subprocess.run([sys.executable, str(RUN_TESTS), *map(str, args), "--log", str(sl / "i.jsonl"), "--ledger", str(sl / "l.md"),
                           "--summary", str(sl / "test-summary.json")], capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)


def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


GO = {"language": "go", "isolate": False, "test": "echo 1 passed", "test_file": "echo 1 passed"}
SHELL = {"language": "shell", "isolate": False, "test": "echo 1 passed", "test_file": "echo 1 passed"}
GO_PLAN = "# Plan\n\n### T1 a\n**Owns:** src/a.go\n**Tests:** fast\n"
SH_PLAN = "# Plan\n\n### T3 a\n**Owns:** tests/a_test.sh\n**Tests:** fast cmd=bash tests/a_test.sh\n"


def shell_project(tmp_path):
    project(tmp_path, SH_PLAN, SHELL)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a_test.sh").write_text("echo 1 passed\n", encoding="utf-8")


def test_tested_tail_worktree_examples():
    assert rt.tested_tail({"worktree": True}) == TAIL
    assert rt.tested_tail({"worktree": True, "result_bundles": ["r.xcresult"]}) == f"{TAIL}; result bundle r.xcresult"
    assert rt.tested_tail({}) == ""


def test_task_run_in_root_names_worktree(tmp_path):
    project(tmp_path, GO_PLAN, GO)
    cp = go(tmp_path, "--fast", "src/a_test.go", "--task", "T1", "--plan", ".superlite/plan.md")
    assert cp.returncode == 0, cp.stderr
    s = summary(tmp_path)
    assert s["worktree"] is True and "tree" not in s
    assert rt.summary_line(s).endswith(f"; {TAIL}")
    assert f"run_tests: {TAIL}" in cp.stderr


def test_reported_case_names_paths_not_run_and_worktree(tmp_path):
    shell_project(tmp_path)
    cp = go(tmp_path, "--fast", "tests/b_test.sh", "--task", "T3", "--plan", ".superlite/plan.md")
    assert cp.returncode == 0, cp.stderr
    line = rt.summary_line(summary(tmp_path))
    assert "--fast paths not run: tests/b_test.sh" in line and line.endswith(TAIL)


def test_fleet_worker_run_names_worktree(tmp_path):
    shell_project(tmp_path)
    cp = go(tmp_path, "--fast", "tests/a_test.sh", SUPERLITE_FLEET_WORKER="W3", SUPERLITE_FLEET_AGENT="implementer-sonnet")
    assert cp.returncode == 0, cp.stderr
    assert summary(tmp_path)["worktree"] is True
    assert TAIL in rt.summary_line(summary(tmp_path))


def test_worker_flag_run_names_worktree(tmp_path):
    shell_project(tmp_path)
    cp = go(tmp_path, "--fast", "tests/a_test.sh", "--worker", "W9")
    assert cp.returncode == 0, cp.stderr
    assert summary(tmp_path)["worktree"] is True


def test_plain_run_has_no_worktree_tail(tmp_path):
    shell_project(tmp_path)
    cp = go(tmp_path, "--fast", "tests/a_test.sh")
    assert cp.returncode == 0, cp.stderr
    assert "worktree" not in summary(tmp_path)
    assert "tested the worktree" not in cp.stderr + rt.summary_line(summary(tmp_path))


def test_tree_run_keeps_tree_tail(tmp_path):
    project(tmp_path, GO_PLAN, {**GO, "isolate": True})
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for cmd in (["git", "init", "-q"], ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "i"]):
        subprocess.run(cmd, cwd=tmp_path, env=clean, check=True)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.go").write_text("package a\n", encoding="utf-8")
    cp = go(tmp_path, "--fast", "src/a_test.go", "--task", "T1", "--plan", ".superlite/plan.md")
    s = summary(tmp_path)
    assert s.get("tree") == ".superlite/trees/T1" and "worktree" not in s, cp.stderr


def test_python_task_run_names_worktree(tmp_path):
    project(tmp_path, "# Plan\n\n### T1 a\n**Owns:** test_ok.py\n**Tests:** fast\n")
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    cp = go(tmp_path, "--fast", "test_ok.py", "--task", "T1", "--plan", ".superlite/plan.md")
    assert cp.returncode == 0, cp.stderr
    assert summary(tmp_path)["worktree"] is True


def test_gate_grant_line_closes_span():
    q = rt.QueueSpans()
    q.feed(0.0, f"{GATE}\n")
    q.feed(30.0, "maxapp: build gate granted after 30 s\n")
    assert q.closed() == 30.0 and q.waiting() is False
    assert rt.not_started(GATE + "\nmaxapp: build gate granted after 30 s\n") is None


def test_queued_task_run_has_no_worktree_tail(tmp_path):
    project(tmp_path, GO_PLAN, {**GO, "test": f"sh -c 'echo \"{GATE}\" >&2; sleep 30'", "test_file": f"sh -c 'echo \"{GATE}\" >&2; sleep 30'"})
    cp = go(tmp_path, "--fast", "src/a_test.go", "--task", "T1", "--plan", ".superlite/plan.md", "--limit", "2", "--background")
    assert cp.returncode == 0, cp.stderr
    wait = [ln for ln in (cp.stdout + cp.stderr).splitlines() if ln.startswith("wait:")][-1].split("wait:", 1)[1].strip()
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"))
    w = subprocess.run(wait, shell=True, capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)
    s = summary(tmp_path)
    assert s.get("not_started") and "worktree" not in s
    assert "not started" in w.stderr and "tested the worktree" not in w.stderr


def test_started_task_run_killed_by_limit_names_worktree(tmp_path):
    cmd = "sh -c 'echo started; sleep 30'"
    project(tmp_path, GO_PLAN, {**GO, "test": cmd, "test_file": cmd})
    go(tmp_path, "--fast", "src/a_test.go", "--task", "T1", "--plan", ".superlite/plan.md", "--limit", "2")
    s = summary(tmp_path)
    assert "wall-clock limit" in s["error"] and not s.get("not_started")
    assert s["worktree"] is True


def test_pytest_task_run_prints_worktree_line(tmp_path):
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    project(tmp_path, "# Plan\n")
    cp = go(tmp_path, "--fast", "test_ok.py", "--worker", "rev-1")
    assert cp.returncode == 0, cp.stderr
    assert f"run_tests: {TAIL}" in cp.stderr
    assert summary(tmp_path)["worktree"] is True


def test_worker_background_wait_names_worktree(tmp_path):
    shell_project(tmp_path)
    cp = go(tmp_path, "--fast", "tests/a_test.sh", "--worker", "rev-1", "--background")
    assert cp.returncode == 0, cp.stderr
    wait = [ln for ln in (cp.stdout + cp.stderr).splitlines() if ln.startswith("wait:")][-1].split("wait:", 1)[1].strip()
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"))
    w = subprocess.run(wait, shell=True, capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)
    last = [ln for ln in w.stderr.splitlines() if ln.strip()][-1]
    assert last.endswith(TAIL), w.stderr


def test_pytest_unavailable_run_has_no_worktree_tail(tmp_path, monkeypatch):
    import _pyrun
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    project(tmp_path, "# Plan\n")
    sl = tmp_path / ".superlite"

    def gone(*a, **k):
        raise _pyrun.PytestUnavailable("pytest is not installed")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(rt.testcmd, "python_command", gone)
    rt.run_main(["--fast", "test_ok.py", "--worker", "rev-1", "--log", str(sl / "i.jsonl"), "--ledger", str(sl / "l.md"), "--summary", str(sl / "test-summary.json")])
    assert "worktree" not in summary(tmp_path)


def test_refused_task_run_has_no_worktree_tail(tmp_path):
    project(tmp_path, GO_PLAN, {**GO, "cwd": "missing-folder"})
    cp = go(tmp_path, "--fast", "src/a_test.go", "--task", "T1", "--plan", ".superlite/plan.md")
    assert cp.returncode == 2, cp.stderr
    assert "folder not found" in cp.stderr
    assert "worktree" not in summary(tmp_path)
    assert "tested the worktree" not in cp.stderr


def inproc(tmp_path, monkeypatch, *args):
    sl = tmp_path / ".superlite"
    for k in [k for k in os.environ if k.startswith("SUPERLITE_")]:
        monkeypatch.delenv(k)
    monkeypatch.chdir(tmp_path)
    for k, v in DISK_FREE.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    return rt.run_main([*map(str, args), "--log", str(sl / "i.jsonl"), "--ledger", str(sl / "l.md"), "--summary", str(sl / "test-summary.json")])


def stop_at_gate(monkeypatch, exc):
    import contextlib

    @contextlib.contextmanager
    def gate(*a, **k):
        raise exc
        yield  # pragma: no cover
    monkeypatch.setattr(rt, "full_suite_lock", gate)


def test_held_lock_task_run_has_no_worktree(tmp_path, monkeypatch):
    project(tmp_path, GO_PLAN, GO)
    stop_at_gate(monkeypatch, rt.LockBusy(1.0, None))
    assert inproc(tmp_path, monkeypatch, "--full", "--task", "T1", "--plan", ".superlite/plan.md", "--lock-wait", "1") == 2
    assert "full-suite lock" in summary(tmp_path)["failures"][0]
    assert "worktree" not in summary(tmp_path)


def test_held_lock_pytest_worker_run_has_no_worktree(tmp_path, monkeypatch):
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    project(tmp_path, "# Plan\n")
    stop_at_gate(monkeypatch, rt.LockBusy(1.0, None))
    assert inproc(tmp_path, monkeypatch, "--full", "--worker", "rev-1", "--lock-wait", "1") == 2
    assert "full-suite lock" in summary(tmp_path)["failures"][0]
    assert "worktree" not in summary(tmp_path)


def test_sigterm_at_gate_task_run_has_no_worktree(tmp_path, monkeypatch):
    project(tmp_path, GO_PLAN, GO)
    stop_at_gate(monkeypatch, rt.Stopped("SIGTERM"))
    assert inproc(tmp_path, monkeypatch, "--full", "--task", "T1", "--plan", ".superlite/plan.md", "--lock-wait", "1") == 2
    assert "worktree" not in summary(tmp_path)


def test_crash_in_run_other_before_command_has_no_worktree(tmp_path, monkeypatch):
    project(tmp_path, GO_PLAN, GO)

    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(rt.gui_session, "preflight", boom)
    assert inproc(tmp_path, monkeypatch, "--full", "--task", "T1", "--plan", ".superlite/plan.md", "--lock-wait", "1") == 2
    assert "crashed" in summary(tmp_path)["failures"][0] or "crashed" in str(summary(tmp_path).get("error"))
    assert "worktree" not in summary(tmp_path)


def test_admission_refusal_task_run_has_no_worktree(tmp_path, monkeypatch):
    import full_gate
    project(tmp_path, GO_PLAN, GO)
    stop_at_gate(monkeypatch, full_gate.AdmissionBusy(1.0, "gate"))
    assert inproc(tmp_path, monkeypatch, "--full", "--task", "T1", "--plan", ".superlite/plan.md", "--lock-wait", "1") == 2
    assert "admission" in summary(tmp_path)["failures"][0]
    assert "worktree" not in summary(tmp_path)


def test_usage_error_after_worker_run_keeps_no_worktree(tmp_path, monkeypatch):
    shell_project(tmp_path)
    assert inproc(tmp_path, monkeypatch, "--fast", "tests/a_test.sh", "--worker", "W9") == 0
    assert summary(tmp_path)["worktree"] is True
    assert inproc(tmp_path, monkeypatch, "--base", "HEAD") == 2
    assert "worktree" not in summary(tmp_path)


def test_inproc_keeps_machine_independent_env(tmp_path, monkeypatch):
    project(tmp_path, GO_PLAN, GO)
    stop_at_gate(monkeypatch, rt.LockBusy(1.0, None))
    inproc(tmp_path, monkeypatch, "--full", "--task", "T1", "--plan", ".superlite/plan.md", "--lock-wait", "1")
    assert {k: os.environ.get(k) for k in DISK_FREE} == DISK_FREE
