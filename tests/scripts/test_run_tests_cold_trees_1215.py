"""#1215: the first run in a fresh task or worker tree is priced as a cold build."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"
sys.path.insert(0, str(SCRIPTS))

import run_tests  # noqa: E402
import trees  # noqa: E402
from test_run_tests_cold_1205 import with_config  # noqa: E402
from test_run_tests_mutate_1178 import RUN_TESTS, fleet_env, go, repo  # noqa: E402,F401

TOOLS = (Path(__file__).resolve().parents[2] / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()


def cold_text(kind, factor="2.2"):
    return f"run_min in test-cmd.json x {factor}, first build in a fresh {kind} tree"


def finish_bg(x, cp, wait):
    assert cp.returncode == 0, cp.err
    summary = Path(next(ln for ln in cp.out.splitlines() if ln.startswith("summary: "))[len("summary: "):])
    assert wait(str(summary)).returncode == 0
    return cp, json.loads(summary.with_suffix(".meta").read_text(encoding="utf-8"))


def bg(x, *args):
    plan = x / "docs/p.md"
    cp = go(x, x, plan, "--fast", "src/b.py", *args, "--background")
    return finish_bg(x, cp, lambda s: go(x, x, plan, "--wait", s))


def plain_go(x, *args):
    env = {k: v for k, v in fleet_env(x).items() if not k.startswith("SUPERLITE_FLEET_")}
    cp = subprocess.run([sys.executable, str(RUN_TESTS), "--plan", str(x / "docs/p.md"), *args],
                        capture_output=True, cwd=x, env=env, timeout=120)
    cp.out, cp.err = cp.stdout.decode("utf-8"), cp.stderr.decode("utf-8")
    return cp


def plain_bg(x, *args):
    cp = plain_go(x, "--fast", "src/b.py", *args, "--background")
    return finish_bg(x, cp, lambda s: plain_go(x, "--wait", s))


def make(tmp_path, **extra):
    x, _tree, _plan = repo(tmp_path)
    with_config(x, run_min=5, **extra)
    return x


def test_first_background_run_in_task_tree_is_priced_cold(tmp_path):
    x = make(tmp_path)
    cp, meta = bg(x, "--task", "T1")
    assert meta["predicted"] == pytest.approx(660)
    assert meta["predicted_from"] == cold_text("task")
    assert f"run_tests: first run in a fresh task tree builds from scratch: predicted 660 s ({cold_text('task')})" in cp.err


def test_second_run_in_task_tree_is_priced_warm(tmp_path):
    x = make(tmp_path)
    bg(x, "--task", "T1")
    assert (x / ".superlite/trees/T1").exists()
    cp, meta = bg(x, "--task", "T1")
    assert meta["predicted"] == pytest.approx(300)
    assert meta["predicted_from"] == "run_min in test-cmd.json"
    assert "builds from scratch" not in cp.err


def test_cold_is_read_before_the_spawn(tmp_path, monkeypatch, capsys):
    x = make(tmp_path)
    monkeypatch.chdir(x)

    def spawn(child, log):  # a child that creates the tree at once
        (x / ".superlite/trees/T1").mkdir(parents=True)
        return SimpleNamespace(pid=1)

    monkeypatch.setattr(run_tests.pyrun, "spawn_detached", spawn)
    a = argparse.Namespace(summary=str(x / ".superlite/last-run.json"), task="T1", worker=None, mutate=None,
                           fast=["src/b.py"], affected=False, marker=None, passthrough=[], limit=3600.0)
    assert run_tests.start_background(a, []) == 0
    assert "predicted 660 s" in capsys.readouterr().err


def test_dropped_task_tree_is_priced_cold_again(tmp_path, monkeypatch):
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    x = make(tmp_path)
    bg(x, "--task", "T1")
    assert trees.drop(x, "T1") is True
    _cp, meta = bg(x, "--task", "T1")
    assert meta["predicted"] == pytest.approx(660)


def test_first_worker_tree_run_is_priced_cold(tmp_path):
    x = make(tmp_path)
    cp, meta = bg(x)
    assert meta["predicted"] == pytest.approx(660)
    assert meta["predicted_from"] == cold_text("worker")
    assert "run_tests: first run in a fresh worker tree builds from scratch: predicted 660 s" in cp.err
    cp, meta = bg(x)
    assert meta["predicted"] == pytest.approx(300)


def test_worker_flag_tree_is_priced_cold(tmp_path):
    x = make(tmp_path)
    cp, meta = plain_bg(x, "--worker", "rev-T9")
    assert meta["predicted"] == pytest.approx(660)
    assert "fresh worker tree" in cp.err
    cp, meta = plain_bg(x)
    assert meta["predicted"] == pytest.approx(300)
    assert "builds from scratch" not in cp.err


def test_task_cold_factor_from_test_cmd_json(tmp_path):
    x = make(tmp_path, cold_factor=3)
    _cp, meta = bg(x, "--task", "T1")
    assert meta["predicted"] == pytest.approx(900)
    assert meta["predicted_from"] == cold_text("task", "3")


def test_non_isolated_stack_task_tree_is_priced_warm(tmp_path):
    x = make(tmp_path, isolate=False)
    cp, meta = bg(x, "--task", "T1")
    assert meta["predicted"] == pytest.approx(300)
    assert "builds from scratch" not in cp.err


def test_write_run_meta_names_the_tree_kind(tmp_path, monkeypatch):
    monkeypatch.setattr(run_tests, "predicted_length", lambda root, mode: (300.0, "median of 4 ledger runs"))
    got = run_tests.write_run_meta(tmp_path / "s.json", 1.0, "fast", 3600.0, tmp_path, 2.2, "task")
    assert got == (pytest.approx(660.0), "median of 4 ledger runs x 2.2, first build in a fresh task tree")
    got = run_tests.write_run_meta(tmp_path / "s.json", 1.0, "fast", 3600.0, tmp_path, 2.2)
    assert got[1].endswith("first build in a fresh mutation tree")


def test_cold_tree_plain_runs(tmp_path, monkeypatch):
    x = make(tmp_path)
    monkeypatch.chdir(x)
    ns = argparse.Namespace(mutate=None, task=None, worker=None, fast=None)
    assert run_tests.cold_tree(ns) == (1.0, None)
    ns.task = "T1"
    assert run_tests.cold_tree(ns) == (2.2, "task")
    (x / ".superlite/trees/T1").mkdir(parents=True)
    assert run_tests.cold_tree(ns) == (1.0, None)


def test_tools_row_names_task_and_worker_trees():
    starts = [i for i, ln in enumerate(TOOLS) if ln.startswith("| `run_tests` cold task and worker trees (#1215) |")]
    assert len(starts) == 1
    (mutation,) = [i for i, ln in enumerate(TOOLS) if ln.startswith("| `run_tests` mutation tree (#1178) |")]
    assert starts[0] > mutation
    line = TOOLS[starts[0]]
    assert line.endswith(" |")
    assert "`run_tests: first run in a fresh task tree builds from scratch: predicted N s (<source>)`" in line
    assert "measured: the same cold build as a mutation tree" in line
