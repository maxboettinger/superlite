#!/usr/bin/env bash
set -euo pipefail
mkdir -p src/calc tests
cat > pyproject.toml <<'TOML'
[project]
name = "calc"
version = "0.1.0"

[tool.pytest.ini_options]
pythonpath = ["src"]
TOML
touch src/calc/__init__.py
cat > src/calc/core.py <<'PY'
def days_in_feb(year):
    return 28
PY
cat > tests/test_core.py <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from calc.core import days_in_feb  # noqa: E402


def test_leap_year():
    assert days_in_feb(2024) == 29


if __name__ == "__main__":
    test_leap_year()
    print("ok")
PY
