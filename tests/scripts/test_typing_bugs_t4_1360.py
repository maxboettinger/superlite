"""Runtime behaviour the strict ty set must not change in run_tests (#1360)."""
import argparse
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import run_tests  # noqa: E402


@pytest.mark.parametrize("value", [5, ["plan.md"]])
def test_non_string_stable_plan_is_kept_raw_1360(tmp_path, monkeypatch, value):
    (tmp_path / "stable.json").write_text(json.dumps({"plan": value}), encoding="utf-8")
    monkeypatch.setattr(run_tests.state, "default_dir", lambda: tmp_path)
    assert run_tests.stable_plan() == value
    with pytest.raises(TypeError):
        run_tests.task_plan(argparse.Namespace(plan=None))
