"""#1199: pass-through words that only add gates or warnings keep a --full run full."""
from __future__ import annotations

import sys
from argparse import Namespace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_tests  # noqa: E402
from test_run_tests_env_args_598 import child_env, project, read, run, summary  # noqa: E402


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


def test_narrowed_uses_selects_tests():
    def ns(words):
        return Namespace(fast=None, affected=False, marker=None, passthrough=words)

    assert run_tests.narrowed(ns(["--maxfail=1"])) is False
    assert run_tests.narrowed(ns(["-k", "x"])) is True


def test_full_run_with_gate_args_is_full(tmp_path):
    project(tmp_path)
    cp = run(tmp_path, "--full", "--", "--maxfail=3")
    assert cp.returncode == 0, cp.both
    assert read(tmp_path, "args.txt") == "--maxfail=3"
    assert summary(tmp_path)["mode"] == "full"
    assert any(line.startswith("- tests full") for line in read(tmp_path, "ledger.md").splitlines())


def test_full_run_with_k_is_fast(tmp_path):
    project(tmp_path)
    cp = run(tmp_path, "--full", "--", "-k", "test_ok")
    assert cp.returncode == 0, cp.both
    assert summary(tmp_path)["mode"] == "fast"


def test_background_pointer_mode_full(tmp_path):
    project(tmp_path)
    cp = run(tmp_path, "--full", "--background", "--", "--cov-fail-under=0")
    assert cp.returncode == 0, cp.both
    pointer = run_tests.pointer_path(str(tmp_path / ".superlite" / "test-summary.json"))
    mode = run_tests.json.loads(Path(pointer).read_text(encoding="utf-8"))["mode"]
    done = run(tmp_path, "--wait", cp.stdout.strip().splitlines()[-1].split()[-1])
    assert done.returncode == 0, done.both
    assert mode == "full"


@pytest.mark.parametrize("tail, calls", [(["--", "--maxfail=1"], 0), ([], 1)])
def test_gate_args_skip_stamp_hit(tmp_path, monkeypatch, tail, calls):
    project(tmp_path)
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
