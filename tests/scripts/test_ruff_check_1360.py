"""#1360: `uv run ruff check` passes (the canonical ANN and PYI families). ruff, pinned in the uv dev group, checks skills/, scripts/, tests/
and bench/ with the [tool.ruff] config in pyproject.toml; this test makes the unit layer run it. It runs the ruff of the Python environment
the suite runs in (`uv run --group dev` installs it there): no nested uv, no network. Without that binary it skips and names why;
test_pyproject_dev_group_848 pins ruff==0.17.6, so a lost pin fails there."""
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def ruff_binary():
    p = Path(sysconfig.get_path("scripts")) / ("ruff.exe" if sys.platform == "win32" else "ruff")
    return p if p.is_file() else None


def test_ruff_check_passes_1360():
    ruff = ruff_binary()
    if ruff is None:
        pytest.skip("ruff is not installed in this Python environment; run the suite through `uv run --group dev` (#1360)")
    proc = subprocess.run([str(ruff), "check", "--no-cache", "--output-format", "concise"], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, f"uv run ruff check failed (exit {proc.returncode}):\n{proc.stdout[-8000:]}\n{proc.stderr[-2000:]}"


def test_ruff_flags_an_unannotated_function_1360(tmp_path):
    ruff = ruff_binary()
    if ruff is None:
        pytest.skip("ruff is not installed in this Python environment; run the suite through `uv run --group dev` (#1360)")
    bad = tmp_path / "bad.py"
    bad.write_text("def f(x):\n    return x\n", encoding="utf-8")
    proc = subprocess.run([str(ruff), "check", "--no-cache", "--config", str(ROOT / "pyproject.toml"), "--output-format", "concise", str(bad)], cwd=tmp_path, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 1 and "ANN001" in proc.stdout, proc.stdout + proc.stderr
