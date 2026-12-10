"""#1387: two skills with the same module name each import under their own pytest.ini folder."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_commit_pix_v2 import commit, repo_with, task  # noqa: E402
from helpers.run_scripts import write  # noqa: E402


def skill(repo, name, var, ini=True):
    base = f"config/skills/{name}"
    if ini:
        write(repo, f"{base}/pytest.ini", "[pytest]\n")
    write(repo, f"{base}/util.py", f"{var} = 1\n")
    write(repo, f"{base}/helper.py", f"from util import {var}\n")
    write(repo, f"{base}/tests/test_x.py", f"from helper import {var}\n")


def test_two_skills_same_module_name(tmp_path):
    owns = [f"config/skills/{n}/{f}" for n in "ab" for f in ("pytest.ini", "util.py", "helper.py", "tests/test_x.py")]
    repo = repo_with(tmp_path, task(1, owns))
    skill(repo, "a", "A")
    skill(repo, "b", "B")
    r = commit(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr


def test_no_config_still_hints(tmp_path):
    owns = [f"config/skills/c/{f}" for f in ("util.py", "helper.py", "tests/test_x.py")]
    repo = repo_with(tmp_path, task(1, owns))
    skill(repo, "c", "C", ini=False)
    r = commit(repo, "T1")
    assert r.returncode != 0
    assert "pythonpath" in r.stdout


def test_same_roots_import_a_module_once(tmp_path):
    files = ("pytest.ini", "models.py", "uses.py")
    repo = repo_with(tmp_path, task(1, [f"config/skills/a/{f}" for f in files]))
    write(repo, "config/skills/a/pytest.ini", "[pytest]\n")
    write(repo, "config/skills/a/models.py",
          "import sys\nassert not hasattr(sys, '_reg_1387'), 'registered twice'\nsys._reg_1387 = 1\n")
    write(repo, "config/skills/a/uses.py", "import models\n")
    r = commit(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr


def test_package_tests_folder_with_conftest_keeps_relative_import(tmp_path):
    files = ("__init__.py", "conftest.py", "helpers.py", "fakes.py")
    repo = repo_with(tmp_path, task(1, [f"config/skills/a/tests/{f}" for f in files]))
    for f in ("__init__.py", "conftest.py"):
        write(repo, f"config/skills/a/tests/{f}", "")
    write(repo, "config/skills/a/tests/helpers.py", "x = 1\n")
    write(repo, "config/skills/a/tests/fakes.py", "from .helpers import x\n")
    r = commit(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
