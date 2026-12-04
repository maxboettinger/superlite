"""#1356: `uv run ty check` passes. ty, pinned in the uv dev group, checks skills/, scripts/, tests/ and bench/ with the
[tool.ty] config in pyproject.toml; this test makes the unit layer run it on every change that layer requires.
It runs the ty of the Python environment the suite runs in (`uv run --group dev` installs it there): no nested uv, no network.
Without that binary it skips and names why; test_pyproject_dev_group_848 requires an exact ty== pin that uv.lock matches, so a lost pin fails there."""
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_test_layers import tl  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def ty_binary():
    p = Path(sysconfig.get_path("scripts")) / ("ty.exe" if sys.platform == "win32" else "ty")
    return p if p.is_file() else None


def test_ty_check_passes_1356():
    ty = ty_binary()
    if ty is None:
        pytest.skip("ty is not installed in this Python environment; run the suite through `uv run --group dev` (#1356)")
    proc = subprocess.run([str(ty), "check", "--python", sys.prefix, "--output-format", "concise", "--no-progress"], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, f"uv run ty check failed (exit {proc.returncode}):\n{proc.stdout[-8000:]}\n{proc.stderr[-2000:]}"


def test_ty_check_passes_with_pythonpath_at_the_root_1360(monkeypatch):
    """pt_review's seam rerun sets PYTHONPATH; sibling imports in tests/bench and tests/regression must still resolve."""
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    test_ty_check_passes_1356()


@pytest.mark.parametrize("path", ["skills/subagent-driven-development/probes/probe_run.py", "tests/e2e/harness.py", "tests/regression/test_fleet_package_review.py", "bench/experiments/common.py", "skills/subagent-driven-development/scripts/plan_tools.py"])
def test_every_ty_checked_path_requires_the_unit_layer_1356(path):
    assert "unit" in tl.layers_for([path])
