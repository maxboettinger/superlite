"""#1205: the first run in a fresh mutation tree is priced as a cold build."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"
sys.path.insert(0, str(SCRIPTS))

import predict  # noqa: E402
import run_tests  # noqa: E402
from test_run_tests_mutate_1178 import go, printing, repo  # noqa: E402,F401

COLD = "first build in a fresh mutation tree"


def with_config(root, **extra):
    p = root / ".superlite/test-cmd.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    data.update(extra)
    p.write_text(json.dumps(data), encoding="utf-8")


def bg(x, cwd, plan):
    cp = go(x, cwd, plan, "--fast", "src/b.py", "--background")
    assert cp.returncode == 0, cp.err
    summary = Path(next(ln for ln in cp.out.splitlines() if ln.startswith("summary: "))[len("summary: "):])
    assert go(x, cwd, plan, "--wait", str(summary)).returncode == 0
    return cp, json.loads(summary.with_suffix(".meta").read_text(encoding="utf-8"))


def test_cold_factor_precedence():
    assert predict.cold_factor({"cold_factor": 3}, {}) == 3.0
    assert predict.cold_factor({}, {"tests": {"cold_factor": 1.5}}) == 1.5
    assert predict.cold_factor({"cold_factor": 0.5}, {"tests": {"cold_factor": True}}) == 2.2
    assert predict.cold_factor(None, {}) == 2.2
    assert predict.cold_factor({"cold_factor": 1}, {"tests": {"cold_factor": 4}}) == 1.0
    assert predict.cold_factor({"cold_factor": "3"}, {}) == 2.2
    assert predict.cold_factor() == 2.2


def test_tree_has_run(tmp_path):
    assert run_tests.tree_has_run(tmp_path) is False
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite/progress.md").write_text("- start abc\n", encoding="utf-8")
    assert run_tests.tree_has_run(tmp_path) is False
    (tmp_path / ".superlite/progress.md").write_text("- tests fast passed=1 failed=0 skipped=0 seconds=3.2\n", encoding="utf-8")
    assert run_tests.tree_has_run(tmp_path) is True


def test_write_run_meta_prices_cold(tmp_path, monkeypatch):
    monkeypatch.setattr(run_tests, "predicted_length", lambda root, mode: (300.0, "median of 4 ledger runs"))
    got = run_tests.write_run_meta(tmp_path / "s.json", 1.0, "fast", 3600.0, tmp_path, 2.2)
    assert got == (pytest.approx(660.0), f"median of 4 ledger runs x 2.2, {COLD}")
    meta = json.loads((tmp_path / "s.meta").read_text(encoding="utf-8"))
    assert meta["predicted"] == pytest.approx(660.0)
    assert meta["predicted_from"] == got[1]
    assert (meta["started"], meta["mode"], meta["limit"]) == (1.0, "fast", 3600.0)
    assert run_tests.write_run_meta(tmp_path / "s.json", 1.0, "fast", 3600.0, tmp_path) == (300.0, "median of 4 ledger runs")
    monkeypatch.setattr(run_tests, "predicted_length", lambda root, mode: (None, None))
    assert run_tests.write_run_meta(tmp_path / "s.json", 1.0, "fast", 3600.0, tmp_path, 2.2) == (None, None)
    assert json.loads((tmp_path / "s.meta").read_text(encoding="utf-8"))["predicted"] is None


def test_background_first_run_in_mutation_tree_is_priced_cold(tmp_path):
    x, tree, plan = repo(tmp_path)
    with_config(x, run_min=5)
    cp, meta = bg(x, tree, plan)
    assert meta["predicted"] == pytest.approx(660)
    assert meta["predicted_from"] == f"run_min in test-cmd.json x 2.2, {COLD}"
    assert ("run_tests: first run in a fresh mutation tree builds from scratch: predicted 660 s "
            f"(run_min in test-cmd.json x 2.2, {COLD})") in cp.err


def test_second_run_in_mutation_tree_is_priced_warm(tmp_path):
    x, tree, plan = repo(tmp_path)
    with_config(x, run_min=5)
    (tree / ".superlite").mkdir(exist_ok=True)
    (tree / ".superlite/progress.md").write_text("- tests fast passed=1 failed=0 skipped=0 seconds=3.2\n", encoding="utf-8")
    cp, meta = bg(x, tree, plan)
    assert meta["predicted"] == pytest.approx(300)
    assert meta["predicted_from"] == "run_min in test-cmd.json"
    assert "fresh mutation tree" not in cp.err


def test_cold_factor_from_test_cmd_json(tmp_path):
    x, tree, plan = repo(tmp_path)
    with_config(x, run_min=5, cold_factor=3)
    cp, meta = bg(x, tree, plan)
    assert meta["predicted"] == pytest.approx(900)
    assert meta["predicted_from"] == f"run_min in test-cmd.json x 3, {COLD}"


def test_non_isolated_stack_is_priced_warm(tmp_path):
    x, tree, plan = repo(tmp_path)
    with_config(x, run_min=5, isolate=False)
    cp, meta = bg(x, tree, plan)
    assert meta["predicted"] == pytest.approx(300)
    assert "fresh mutation tree" not in cp.err


def test_project_checkout_run_is_never_cold(tmp_path):
    x, tree, plan = repo(tmp_path)
    with_config(x, run_min=5)
    (x / ".superlite/trees/worker-W3").mkdir(parents=True)  # the fleet worker's tree is not fresh (#1215)
    cp, meta = bg(x, x, plan)
    assert meta["predicted"] == pytest.approx(300)
    assert "fresh mutation tree" not in cp.err
