"""#1509: a green plain `run_tests --full` prints its suite time against a recorded base run, warns above 10 percent,
and records its own time on a clean tree."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import pt_review  # noqa: E402

DROP = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_STATE_DIR")


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in DROP and not k.startswith("SUPERLITE_FLEET_")}
    env.update(PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", **extra)
    return env


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                          capture_output=True, text=True, env=clean_env()).stdout


@pytest.fixture
def repo(tmp_path):
    root = tmp_path.resolve() / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    (root / ".gitignore").write_text(".superlite/\n__pycache__/\n.pytest_cache/\n", encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    return root, tmp_path.resolve() / "home"


def rt(root, home, *args):
    cp = subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), *map(str, args)], cwd=root,
                        capture_output=True, text=True, env=clean_env(SUPERLITE_HOME=str(home)), timeout=120)
    cp.both = cp.stdout + cp.stderr
    return cp


def rows(home):
    p = home / "suite-times.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def summary(root):
    return json.loads((root / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def warned_run(root, home):
    assert rt(root, home, "--full").returncode == 0
    first = rows(home)
    assert len(first) == 1
    (home / "suite-times.jsonl").write_text(json.dumps({**first[0], "seconds": 0.001}) + "\n", encoding="utf-8")
    cp = rt(root, home, "--full")
    assert cp.returncode == 0, cp.both
    return cp


def test_full_run_warns_against_base_row(repo):
    root, home = repo
    cp = warned_run(root, home)
    head = git(root, "rev-parse", "HEAD").strip()
    assert "run_tests: suite time" in cp.stderr
    assert "run_tests: WARNING: suite time" in cp.stderr
    s = summary(root)
    assert "(#1509)" in s["warning"]
    assert s["suite_time"]["base_commit"] == head
    assert s["suite_time"]["base_seconds"] == 0.001


def test_packet_rows_show_suite_warning(repo):
    root, home = repo
    warned_run(root, home)
    assert any("(#1509)" in r for r in pt_review.warning_rows(summary(root)["warning"]))


def test_full_run_no_base_row(repo):
    root, home = repo
    cp = rt(root, home, "--full")
    assert cp.returncode == 0, cp.both
    assert "no base run recorded" in cp.stderr
    assert "#1509" not in summary(root).get("warning", "")


def test_full_run_records_clean_tree(repo):
    root, home = repo
    assert rt(root, home, "--full").returncode == 0
    (row,) = rows(home)
    assert row["commit"] == git(root, "rev-parse", "HEAD").strip()
    assert row["host"] == socket.gethostname()
    assert Path(row["repo"]) == (root / ".git").resolve()
    assert row["command"] and row["tests"] == 1
    assert isinstance(row["seconds"], float) and row["at"]


def test_dirty_tree_not_recorded(repo):
    root, home = repo
    (root / "x.txt").write_text("x", encoding="utf-8")
    cp = rt(root, home, "--full")
    assert cp.returncode == 0, cp.both
    assert "run_tests: suite time" in cp.stderr
    assert rows(home) == []


def test_env_and_task_runs_skip_suite_time(repo):
    root, home = repo
    for args in (("--full", "--env", "K=V"), ("--full", "--task", "T1")):
        cp = rt(root, home, *args)
        assert cp.returncode == 0, (args, cp.both)
        assert "run_tests: suite time" not in cp.stderr, (args, cp.both)
    assert rows(home) == []


def test_red_full_run_skips_suite_time(repo):
    root, home = repo
    (root / "tests" / "test_b.py").write_text("def test_b():\n    assert False\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "red")
    cp = rt(root, home, "--full")
    assert cp.returncode == 1, cp.both
    assert "run_tests: suite time" not in cp.stderr
    assert rows(home) == []


GIT_IN_TEST = ("import os, subprocess\n"
               "ENV = {k: v for k, v in os.environ.items() if k not in ('GIT_DIR', 'GIT_INDEX_FILE', 'GIT_WORK_TREE')}\n"
               "def git(*args):\n"
               "    subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *args], check=True, capture_output=True, env=ENV)\n")


def test_head_moved_during_run_not_recorded(repo):
    root, home = repo
    (root / "tests" / "test_a.py").write_text(GIT_IN_TEST + "def test_a():\n    open('n.txt', 'w').write('n')\n"
                                             "    git('add', 'n.txt')\n    git('commit', '-q', '-m', 'moved')\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "committing test")
    cp = rt(root, home, "--full")
    assert cp.returncode == 0, cp.both
    assert "run_tests: suite time" in cp.stderr
    assert rows(home) == []


def test_dirty_at_start_not_recorded(repo):
    root, home = repo
    (root / "a.txt").write_text("base", encoding="utf-8")
    (root / "tests" / "test_a.py").write_text("def test_a():\n    open('a.txt', 'w').write('base')\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "reverting test")
    (root / "a.txt").write_text("dirty", encoding="utf-8")
    cp = rt(root, home, "--full")
    assert cp.returncode == 0, cp.both
    assert git(root, "status", "--porcelain", "--", ".", ":(exclude).superlite") == ""
    assert rows(home) == []


def test_eligible_excludes_destination_mutation_task_worker_env_record(monkeypatch):
    import argparse
    import run_tests
    for k in ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_AGENT", "SUPERLITE_FLEET_ROLE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(run_tests, "ENV_RUN", [])
    monkeypatch.setattr(run_tests, "STAMP", None)
    monkeypatch.setattr(run_tests, "RECORDING", False)
    monkeypatch.setattr(run_tests, "EXIT_CAUSE", None)
    green = {"passed": 3, "failed": 0, "skipped": 0}

    def ns(**kw):
        return argparse.Namespace(**{"task": None, "worker": None, "mutate": None, "destination": [], **kw})

    ok = run_tests.suite_time_eligible
    assert ok(ns(), "full", green) is True
    assert ok(ns(), "fast", green) is False
    assert ok(ns(destination=["platform=iOS Simulator,name=iPhone 17"]), "full", green) is False
    assert ok(ns(mutate=("/p", "/p/.superlite/mutate/M")), "full", green) is False
    assert ok(ns(task="T1"), "full", green) is False
    assert ok(ns(worker="W3"), "full", green) is False
    assert ok(ns(), "full", {"passed": 3, "failed": 1, "skipped": 0}) is False
    assert ok(ns(), "full", {"passed": 0, "failed": 0, "skipped": 2}) is False
    monkeypatch.setattr(run_tests, "ENV_RUN", ["K=V"])
    assert ok(ns(), "full", green) is False
    monkeypatch.setattr(run_tests, "ENV_RUN", [])
    monkeypatch.setattr(run_tests, "RECORDING", True)
    assert ok(ns(), "full", green) is False


def test_docs_row_names_launcher_time():
    docs = (SCRIPTS.parents[2] / "docs" / "tools.md").read_text(encoding="utf-8")
    row = next(line for line in docs.splitlines() if "(#1509)" in line and "suite time" in line)
    assert "wall time" in row and "maxapp remote" in row
    assert "600" in row and "newest 500" in row


def test_passthrough_args_are_part_of_the_command(repo):
    root, home = repo
    (root / ".superlite").mkdir()
    cmd = f'"{sys.executable}" -m pytest -q --junitxml={{junit}}'
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "shell", "test": cmd, "junit": "{junit}"}), encoding="utf-8")
    for args in (("--full",), ("--full", "--", "-x")):
        cp = rt(root, home, *args)
        assert cp.returncode == 0, cp.both
    plain, gated = rows(home)
    assert gated["command"] != plain["command"] and gated["command"].endswith("-- -x")
