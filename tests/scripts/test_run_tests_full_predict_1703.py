"""#1703: a --full run's predicted length comes from run_min or from this command's own suite-time rows, never from
the median of every command's ledger lines."""
from __future__ import annotations

import argparse
import json
import socket
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import run_tests  # noqa: E402
import state  # noqa: E402
import suite_time  # noqa: E402
from test_run_tests_suite_time_1509 import git, repo, rt, rows  # noqa: E402,F401

CMD = "cmd A"


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(h))
    return h


@pytest.fixture
def proj(tmp_path):
    root = tmp_path / "proj"
    (root / ".superlite").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    return root


def put(root, seconds, command=CMD, **extra):
    row = {"repo": str(state.common_dir(state.git_root(root))), "host": socket.gethostname(), "command": command,
           "commit": "c", "tree": "t", "seconds": seconds, **extra}
    suite_time.record(suite_time.default_path(), row)


def ledger(root, mode, n, seconds):
    p = root / ".superlite" / "progress.md"
    p.parent.mkdir(exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        for _ in range(n):
            fh.write(f"- tests {mode} passed=3 failed=0 skipped=0 seconds={seconds}\n")


def test_full_ignores_ledger_of_other_commands(proj, home):
    ledger(proj, "full", 3, 24.0)
    assert run_tests.predicted_length(proj, "full", CMD) == (None, None)
    assert run_tests.predicted_length(proj, "full") == (None, None)


def test_full_from_own_rows(proj, home):
    for s in (600.0, 620.0, 640.0):
        put(proj, s)
    put(proj, 24.0, command="cmd B")
    assert run_tests.predicted_length(proj, "full", CMD) == (620.0, "median of 3 suite-time runs of this command")


def test_full_newest_five(proj, home):
    for s in range(10, 80, 10):
        put(proj, float(s))
    assert run_tests.predicted_length(proj, "full", CMD) == (50.0, "median of 5 suite-time runs of this command")


def test_full_one_row_wording(proj, home):
    put(proj, 90.0)
    assert run_tests.predicted_length(proj, "full", CMD) == (90.0, "median of 1 suite-time run of this command")


def test_full_skips_carried_rows(proj, home):
    put(proj, 100.0)
    for _ in range(3):
        put(proj, 100.0, **{"from": "abc"})
    put(proj, 300.0)
    assert run_tests.predicted_length(proj, "full", CMD) == (200.0, "median of 2 suite-time runs of this command")


def test_full_other_host_or_repo_ignored(proj, home):
    put(proj, 50.0, host="elsewhere")
    put(proj, 50.0, repo="/other/.git")
    assert run_tests.predicted_length(proj, "full", CMD) == (None, None)


def test_run_min_wins(proj, home):
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "shell", "test": "echo 1 passed", "run_min": {"full": 4}}), encoding="utf-8")
    put(proj, 10.0)
    assert run_tests.predicted_length(proj, "full", CMD) == (240.0, "run_min in test-cmd.json")


def test_fast_unchanged(proj, home):
    ledger(proj, "fast", 3, 30.0)
    assert run_tests.predicted_length(proj, "fast") == (30.0, "median of 3 ledger runs")


def test_suite_key_configured():
    a = argparse.Namespace(passthrough=["-x"], marker=None)
    assert run_tests.suite_key(a, {"command": "echo 1 passed", "python": False}) == "echo 1 passed -- -x"
    a = argparse.Namespace(passthrough=[], marker=None)
    assert run_tests.suite_key(a, {"command": "echo 1 passed", "python": False}) == "echo 1 passed"


def meta_of(root, home, *args):
    cp = rt(root, home, *args, "--background")
    assert cp.returncode == 0, cp.both
    line = next(x for x in cp.stdout.splitlines() if x.startswith("summary: "))
    summary = Path(line[len("summary: "):])
    meta = json.loads(summary.with_suffix(".meta").read_text(encoding="utf-8"))
    rt(root, home, "--wait", summary)
    return meta


def test_background_full_meta_configured(repo):
    root, home = repo
    (root / ".superlite").mkdir()
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps({"language": "shell", "test": f'"{sys.executable}" -c "import time; time.sleep(0.3); print(\'1 passed\')"', "junit": "{junit}"}), encoding="utf-8")
    cp = rt(root, home, "--full")
    assert cp.returncode == 0, cp.both
    (row,) = rows(home)
    meta = meta_of(root, home, "--full")
    assert meta["predicted"] == row["seconds"]
    assert meta["predicted_from"] == "median of 1 suite-time run of this command"


def test_background_full_meta_builtin_pytest(repo):
    root, home = repo
    assert rt(root, home, "--full").returncode == 0
    (row,) = rows(home)
    meta = meta_of(root, home, "--full")
    assert meta["predicted"] == row["seconds"]


def test_background_full_meta_none_without_rows(repo):
    root, home = repo
    assert meta_of(root, home, "--full")["predicted"] is None


def test_background_task_full_no_ledger_median(repo):
    root, home = repo
    ledger(root, "full", 3, 24.0)
    assert meta_of(root, home, "--full", "--task", "T1")["predicted"] is None


def test_background_env_full_no_rows(repo):
    root, home = repo
    assert rt(root, home, "--full").returncode == 0
    assert meta_of(root, home, "--full", "--env", "K=V")["predicted"] is None


def test_full_non_git_folder_has_no_own_rows(tmp_path, home):
    root = tmp_path / "plain"
    (root / ".superlite").mkdir(parents=True)
    suite_time.record(suite_time.default_path(), {"repo": "None", "host": socket.gethostname(), "command": CMD,
                                                  "commit": "c", "tree": "t", "seconds": 90.0})
    assert run_tests.own_rows_length(root, CMD) == (None, None)
    assert run_tests.predicted_length(root, "full", CMD) == (None, None)


def test_full_skips_rows_with_unusable_seconds(proj, home):
    put(proj, 100.0)
    put(proj, float("inf"))
    put(proj, float("nan"))
    put(proj, 10 ** 400)
    put(proj, 200.0)
    assert run_tests.predicted_length(proj, "full", CMD) == (150.0, "median of 2 suite-time runs of this command")


def test_background_remote_command_reads_no_default_rows(repo):
    root, home = repo
    assert rt(root, home, "--full").returncode == 0
    assert rows(home)
    assert run_tests.plain_full(argparse.Namespace(task=None, remote="echo hi")) is False
    assert meta_of(root, home, "--remote", "echo hi")["predicted"] is None


def test_suite_key_with_argv_asks_no_runner(monkeypatch):
    def gone(*a, **k):
        raise AssertionError("second runner lookup")
    monkeypatch.setattr(run_tests.testcmd, "python_command", gone)
    a = argparse.Namespace(passthrough=["-x"], marker=None)
    argv = ["py", "-m", "pytest", "--junitxml=/tmp/q/junit.xml", "-x"]
    assert run_tests.suite_key(a, None, argv, "/tmp/q/junit.xml") == "py -m pytest --junitxml={junit} -x"


@pytest.mark.parametrize("junit", ["/tmp/a b/junit.xml", "C:\\Temp\\a b\\junit.xml", "/tmp/plain/junit.xml"])
def test_suite_key_junit_path_never_leaves_quotes(junit):
    a = argparse.Namespace(passthrough=[], marker=None)
    key = run_tests.suite_key(a, None, ["py", "-m", "pytest", f"--junitxml={junit}"], junit)
    assert key == "py -m pytest --junitxml={junit}"


def test_full_reads_legacy_quoted_junit_rows(proj, home, monkeypatch):
    put(proj, 80.0, command="py -m pytest '--junitxml={junit}'")
    assert run_tests.predicted_length(proj, "full", "py -m pytest --junitxml={junit}") == (80.0, "median of 1 suite-time run of this command")


def test_temp_path_with_spaces_keys_like_the_parent(repo, tmp_path):
    import subprocess
    from test_run_tests_suite_time_1509 import clean_env
    root, home = repo
    spaced = tmp_path / "a b"
    spaced.mkdir()
    cp = subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), "--full"], cwd=root, capture_output=True, text=True, timeout=120,
                        env=clean_env(SUPERLITE_HOME=str(home), TMPDIR=str(spaced)))
    assert cp.returncode == 0, cp.stdout + cp.stderr
    (row,) = rows(home)
    assert "--junitxml={junit}" in row["command"] and "'" not in row["command"]
    assert meta_of(root, home, "--full")["predicted"] == row["seconds"]
