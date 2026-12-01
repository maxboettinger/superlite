"""#1302: `testcmd --write --test <pytest>` derives a `test_file`, so run_tests --fast keeps working."""
from __future__ import annotations

import json
import sys

import pytest

from test_plan_tools import SCRIPTS, run

sys.path.insert(0, str(SCRIPTS))
import testcmd  # noqa: E402

TESTCMD = SCRIPTS / "testcmd.py"
DERIVED = 'testcmd: "test_file" derived from the pytest "test", so --fast PATHS runs only them: '
WARNING = ('testcmd: WARNING: "test" has no {files} and no "test_file", so run_tests --fast PATHS runs the whole command; '
           "pass --test-file '<command> {files}'")
LONG = "uv run --group dev python -m pytest -q -n 4 -p no:cacheprovider"


@pytest.fixture(autouse=True)
def no_user_file(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(tmp_path / "no-user-file.json"))


def saved(root):
    return json.loads((root / ".superlite" / "test-cmd.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("command", [
    "uv run pytest -q", LONG, "pytest -k 'a or b'", "pytest", ".venv/bin/py.test -x --maxfail 2",
    "uv run --with pytest pytest -q", "pytest --maxfail=2 -m 'not slow'", "pytest -c pytest.ini",
    "pytest --cov=src", "pytest --cov -q",
])
def test_pytest_test_file_cases(command):
    assert testcmd.pytest_test_file(command) == command + " {files}"


@pytest.mark.parametrize("command", [
    "uv run pytest tests", "cd a && pytest", "npm test", "pytest -- x", "pytest | tee o", "maxapp remote 'pytest'",
    "pytest {files}", "pytest {names}", "pytest {only_testing}", "pytest > log", "pytest; echo", "pytest &",
    "(pytest)", "pytest -q # all", "pytest -k", "pytest\necho done", "uv run pytest tests/pytest",
    "maxapp remote -- pytest", "pytest -k 'a", "",
    # a shell's -c script: appended words become $0, $1 and never reach pytest
    "sh -c pytest", "bash -lc .venv/bin/pytest", "bash -c 'cd sub/dir && .venv/bin/pytest'",
    # a trailing option with an optional value would take the first path as that value
    "pytest --cov", "uv run pytest -q --cov", "pytest --debug", "pytest --cache-show",
])
def test_pytest_test_file_none(command):
    assert testcmd.pytest_test_file(command) is None


def test_write_derives_test_file(tmp_path):
    cp = run(TESTCMD, "--root", tmp_path, "--write", "--test", "uv run pytest -q")
    assert cp.returncode == 0, cp.both
    assert saved(tmp_path) == {"test": "uv run pytest -q", "test_file": "uv run pytest -q {files}"}
    assert DERIVED + "uv run pytest -q {files}" in cp.err.splitlines()
    assert "WARNING" not in cp.err
    assert testcmd.resolve(tmp_path, ["t.py"])["command"] == "uv run pytest -q t.py"


def test_write_keeps_given_test_file(tmp_path):
    cp = run(TESTCMD, "--root", tmp_path, "--write", "--test", "uv run pytest -q", "--test-file", "pytest {files}")
    assert cp.returncode == 0, cp.both
    assert saved(tmp_path)["test_file"] == "pytest {files}"
    assert "derived" not in cp.both and "WARNING" not in cp.both


def test_write_warns_when_paths_dropped(tmp_path):
    cp = run(TESTCMD, "--root", tmp_path, "--write", "--test", "make test")
    assert cp.returncode == 0, cp.both
    assert saved(tmp_path) == {"test": "make test"}
    assert WARNING in cp.err.splitlines()


def test_write_warns_for_a_proposal_without_test_file(tmp_path):
    (tmp_path / "Makefile").write_text("test:\n\ttrue\n", encoding="utf-8")
    cp = run(TESTCMD, "--root", tmp_path, "--write")
    assert cp.returncode == 0, cp.both
    assert WARNING in cp.err.splitlines()


def test_write_placeholder_in_test_does_not_warn(tmp_path):
    cp = run(TESTCMD, "--root", tmp_path, "--write", "--test", "make test ARGS={files}")
    assert cp.returncode == 0, cp.both
    assert "WARNING" not in cp.err and "test_file" not in saved(tmp_path)
