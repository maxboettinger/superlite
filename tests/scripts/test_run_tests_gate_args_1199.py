"""#1199: pass-through words that only add gates or warnings keep a --full run full."""
from __future__ import annotations

import sys
from argparse import Namespace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_tests  # noqa: E402
from helpers.runner import RUNNER, child_env, project, read, run_tests_env_args_run as run, summary  # noqa: E402


@pytest.mark.parametrize("args", [
    [],
    ["--cov=pkg", "--cov-fail-under=90"],
    ["--cov", "src", "--cov-report", "term-missing", "-x", "--maxfail", "3", "-W", "error", "-p", "no:randomly"],
    ["--exitfirst", "--maxfail=2", "-Werror", "-pno:randomly", "--no-cov-on-fail", "--cov-branch",
     "--pythonwarnings=ignore", "--no-cov"],
    ["--cov"],
])
def test_gate_words_do_not_select(args):
    assert run_tests.selects_tests(args) is False


@pytest.mark.parametrize("args", [
    ["tests/test_a.py"],
    ["-k", "slow"],
    ["-m", "not slow"],
    ["--cov=pkg", "tests/test_a.py::test_x"],
    ["--lf"],
    ["--maxfail", "3", "tests"],
    ["--deselect", "tests/a.py::t"],
])
def test_selecting_words_select(args):
    assert run_tests.selects_tests(args) is True


def pytest_project(tmp_path):
    """A project whose test-cmd.json command is pytest (a script named pytest), so the gate list applies."""
    project(tmp_path)
    (tmp_path / "pytest").write_text(RUNNER, encoding="utf-8")
    cfg = tmp_path / ".superlite" / "test-cmd.json"
    cfg.write_text(run_tests.json.dumps({"language": "shell", "test": "sh pytest"}), encoding="utf-8")
    return tmp_path


def test_narrowed_uses_selects_tests():
    def ns(words):
        return Namespace(fast=None, affected=False, marker=None, passthrough=words, gate_pytest=True)

    assert run_tests.narrowed(ns(["--maxfail=1"])) is False
    assert run_tests.narrowed(ns(["-k", "x"])) is True


def test_full_run_with_gate_args_is_full(tmp_path):
    pytest_project(tmp_path)
    cp = run(tmp_path, "--full", "--", "--maxfail=3")
    assert cp.returncode == 0, cp.both
    assert read(tmp_path, "args.txt") == "--maxfail=3"
    assert summary(tmp_path)["mode"] == "full"
    assert any(line.startswith("- tests full") for line in read(tmp_path, "ledger.md").splitlines())


def test_full_run_with_k_is_fast(tmp_path):
    pytest_project(tmp_path)
    cp = run(tmp_path, "--full", "--", "-k", "test_ok")
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["mode"] == "fast"


def test_background_pointer_mode_full(tmp_path):
    pytest_project(tmp_path)
    cp = run(tmp_path, "--full", "--background", "--", "--cov-fail-under=0")
    assert cp.returncode == 0, cp.both
    pointer = run_tests.pointer_path(str(tmp_path / ".superlite" / "test-summary.json"))
    mode = run_tests.json.loads(Path(pointer).read_text(encoding="utf-8"))["mode"]
    done = run(tmp_path, "--wait", cp.stdout.strip().splitlines()[-1].split()[-1])
    assert done.returncode == 0, done.both
    assert mode == "full"


@pytest.mark.parametrize("tail, calls", [(["--", "--maxfail=1"], 0), ([], 1)])
def test_gate_args_skip_stamp_hit(tmp_path, monkeypatch, tail, calls):
    pytest_project(tmp_path)
    env = child_env(tmp_path)
    for key in [k for k in run_tests.os.environ if k.startswith("SUPERLITE_")]:
        monkeypatch.delenv(key)
    for key, value in env.items():
        if key.startswith("SUPERLITE_"):
            monkeypatch.setenv(key, value)
    monkeypatch.chdir(tmp_path)
    seen = []
    monkeypatch.setattr(run_tests, "stamp_hit", lambda *a: seen.append(a))
    sl = tmp_path / ".superlite"
    code = run_tests.main(["--log", str(sl / "incidents.jsonl"), "--ledger", str(sl / "ledger.md"),
                           "--summary", str(sl / "test-summary.json"), "--full", *tail])
    assert code == 0
    assert len(seen) == calls


def test_non_pytest_runner_narrows_on_any_word(tmp_path):
    project(tmp_path)  # `sh runner.sh`: a gate word of pytest's list can select tests for another runner (F-T1-2)
    cp = run(tmp_path, "--full", "--", "-p", "crate")
    assert cp.returncode == 0, cp.both
    assert read(tmp_path, "args.txt") == "-p crate"
    assert summary(tmp_path)["mode"] == "fast"
    assert not (tmp_path / ".superlite" / "test-summary-full.json").exists()


def test_selects_tests_without_gates_narrows_on_any_word():
    assert run_tests.selects_tests(["-p", "crate"], gates=False) is True
    assert run_tests.selects_tests([], gates=False) is False
