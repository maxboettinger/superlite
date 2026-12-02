"""#1387: two skills with the same module name each import under their own pytest.ini folder."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_commit_pix_v2 import commit, repo_with, task  # noqa: E402
from test_run_scripts import write  # noqa: E402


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
