"""#1387: nested pytest.ini / conftest.py folders count as per-file import roots."""
from __future__ import annotations

import json
import subprocess
import sys

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import pyroots  # noqa: E402


def put(root, rel, text=""):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def test_config_roots_pytest_ini(tmp_path):
    put(tmp_path, "config/skills/a/pytest.ini", "[pytest]\n")
    assert pyroots.config_roots(tmp_path, "config/skills/a/tests/test_x.py") == ["config/skills/a"]


def test_config_roots_conftest_and_pythonpath(tmp_path):
    put(tmp_path, "config/skills/a/pytest.ini", "[pytest]\npythonpath = src\n")
    put(tmp_path, "config/skills/a/tests/conftest.py")
    assert pyroots.config_roots(tmp_path, "config/skills/a/tests/test_x.py") == [
        "config/skills/a/tests", "config/skills/a/src", "config/skills/a"]


def test_config_roots_none(tmp_path):
    put(tmp_path, "pytest.ini", "[pytest]\n")
    assert pyroots.config_roots(tmp_path, "tests/test_x.py") == []
    assert pyroots.config_roots(tmp_path / "empty", "a/b/test_x.py") == []


def test_conftest_only(tmp_path):
    put(tmp_path, "lib/x/conftest.py")
    assert pyroots.config_roots(tmp_path, "lib/x/t/test_a.py") == ["lib/x"]


def nested(tmp_path, ini=True):
    if ini:
        put(tmp_path, "config/skills/a/pytest.ini", "[pytest]\n")
    put(tmp_path, "config/skills/a/helper.py", "A = 1\n")
    put(tmp_path, "config/skills/a/tests/test_x.py", "from helper import A\n")


def test_owned_hint_nested_ini_no_warning(tmp_path):
    nested(tmp_path)
    assert pyroots.owned_hint(tmp_path, "config/skills/a/tests/test_x.py", []) is None
    (tmp_path / "config/skills/a/pytest.ini").unlink()
    assert pyroots.owned_hint(tmp_path, "config/skills/a/tests/test_x.py", []) is not None


def test_import_roots_skip_nested(tmp_path):
    nested(tmp_path)
    assert "config/skills/a" not in pyroots.import_roots(tmp_path, None)


def run_testcmd(root):
    r = subprocess.run([sys.executable, str(SCRIPTS / "testcmd.py"), "--root", str(root)],
                       capture_output=True, text=True, check=False)
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_testcmd_output_pythonpath_derived(tmp_path):
    put(tmp_path, "pytest.ini", "[pytest]\n")
    put(tmp_path, "config/skills/a/pytest.ini", "[pytest]\n")
    put(tmp_path, "config/skills/b/pytest.ini", "[pytest]\n")
    assert run_testcmd(tmp_path)["pythonpath_derived"] == ["config/skills/a", "config/skills/b"]
    other = tmp_path / "other"
    put(other, "pytest.ini", "[pytest]\n")
    assert "pythonpath_derived" not in run_testcmd(other)


def test_config_roots_pythonpath_outside_repo_dropped(tmp_path):
    put(tmp_path, "a/pytest.ini", "[pytest]\npythonpath = /etc ../.. src\n")
    assert pyroots.config_roots(tmp_path, "a/t/test_x.py") == ["a/src", "a"]
