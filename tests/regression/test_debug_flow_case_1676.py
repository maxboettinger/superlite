"""#1676: the debug-flow eval case can run its failing test under plain python3, the command its prompt names."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASE = ROOT / "evals/debug-flow"


def frontmatter_value(path: Path, key: str) -> str:
    for line in path.read_text().split("---")[1].splitlines():
        if line.startswith(f"{key}:"):
            return line.split(":", 1)[1].strip().strip("'")
    raise AssertionError(f"{key} not in {path}")


def test_scaffold_test_runs_red_then_green_under_python3(tmp_path):
    subprocess.run(["bash", str(CASE / "scaffold.sh")], cwd=tmp_path, check=True)
    test = tmp_path / "tests/test_core.py"
    assert "import pytest" not in test.read_text()
    red = subprocess.run([sys.executable, str(test)], cwd=tmp_path, capture_output=True, text=True)
    assert red.returncode != 0
    assert "AssertionError" in red.stderr
    (tmp_path / "src/calc/core.py").write_text(
        "def days_in_feb(year):\n"
        "    return 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28\n")
    green = subprocess.run([sys.executable, str(test)], cwd=tmp_path, capture_output=True, text=True)
    assert green.returncode == 0, green.stderr


def test_prompt_names_a_command_the_eval_grant_allows():
    assert "`python3 tests/test_core.py`" in (CASE / "prompt.md").read_text()
    assert '"Bash(python3:*)"' in (ROOT / "scripts/evals.sh").read_text()


def test_tests_ran_grader_matches_the_prompt_command():
    pattern = re.compile(frontmatter_value(CASE / "graders/tests-ran.md", "input_match"))
    for command in ("python3 tests/test_core.py", "cd /tmp/x && python3 tests/test_core.py 2>&1 | tail -30",
                    "pytest tests/test_core.py", "sl run_tests --fast"):
        assert pattern.search(json.dumps({"command": command})), command
    for command in ("ls", "cat tests/test_core.py", "head -20 tests/test_core.py"):
        assert not pattern.search(json.dumps({"command": command})), command
