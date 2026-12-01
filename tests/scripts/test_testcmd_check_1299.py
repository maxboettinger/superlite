"""#1299: testcmd resolves and proposes the project's non-test checks as the `check` key."""
from __future__ import annotations

import json
import sys

import pytest

from test_plan_tools import SCRIPTS, run

sys.path.insert(0, str(SCRIPTS))
import testcmd  # noqa: E402

TESTCMD = SCRIPTS / "testcmd.py"


@pytest.fixture(autouse=True)
def no_user_file(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(tmp_path / "no-user-file.json"))


def config(root, data):
    (root / ".superlite").mkdir(parents=True, exist_ok=True)
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps(data), encoding="utf-8")


def package(root, *names):
    root.mkdir(parents=True, exist_ok=True)
    (root / "package.json").write_text(json.dumps({"scripts": {n: f"echo {n}" for n in names}}), encoding="utf-8")
    return root


def test_resolve_passes_check(tmp_path):
    config(tmp_path, {"test": "npm test", "check": "npm run lint"})
    assert testcmd.resolve(tmp_path)["check"] == "npm run lint"


def test_resolve_check_empty_without_key(tmp_path):
    config(tmp_path, {"test": "npm test"})
    assert testcmd.resolve(tmp_path)["check"] == ""


def test_resolve_check_on_python_default_spec(tmp_path):
    config(tmp_path, {"language": "python", "test": "pytest", "check": "ruff check ."})
    assert testcmd.resolve(tmp_path)["check"] == "ruff check ."
    (tmp_path / ".superlite" / "test-cmd.json").unlink()
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    spec = testcmd.resolve(tmp_path)
    assert spec["command"] is None and spec["check"] == ""


def test_resolve_ignores_non_string_check(tmp_path, capsys):
    config(tmp_path, {"test": "npm test", "check": ["x"]})
    notes = []
    assert testcmd.resolve(tmp_path, notes=notes)["check"] == ""
    assert len(notes) == 1 and '"check"' in notes[0]
    assert capsys.readouterr().err == ""


def test_resolve_non_string_check_without_notes_prints_once(tmp_path, capsys):
    config(tmp_path, {"test": "npm test", "check": 3})
    assert testcmd.resolve(tmp_path)["check"] == ""
    assert testcmd.resolve(tmp_path)["check"] == ""
    assert capsys.readouterr().err.count('"check"') == 1


def test_propose_check_typecheck_and_lint(tmp_path):
    assert testcmd.propose_check(package(tmp_path, "test", "lint", "typecheck", "ci")) == "npm run typecheck && npm run lint"


def test_propose_check_lint_only(tmp_path):
    assert testcmd.propose_check(package(tmp_path, "lint", "test")) == "npm run lint"


def test_propose_check_ci_fallback(tmp_path):
    assert testcmd.propose_check(package(tmp_path, "ci", "test")) == "npm run ci"


def test_propose_check_none(tmp_path):
    assert testcmd.propose_check(package(tmp_path / "t", "test")) == ""
    (tmp_path / "e").mkdir()
    assert testcmd.propose_check(tmp_path / "e") == ""


@pytest.mark.parametrize("body", ["[1]", '"x"', "{", '{"scripts": ["lint"]}', '{"scripts": {"lint": ""}}'])
def test_propose_check_odd_package_json(tmp_path, body):
    (tmp_path / "package.json").write_text(body, encoding="utf-8")
    assert testcmd.propose_check(tmp_path) == ""


def test_propose_adds_check_to_node_config(tmp_path):
    assert testcmd.propose(package(tmp_path, "test", "lint"))["config"]["check"] == "npm run lint"


def test_propose_without_check_scripts_has_no_check_key(tmp_path):
    assert "check" not in testcmd.propose(package(tmp_path, "test"))["config"]


@pytest.mark.parametrize("source", ["script", "makefile", "maxapp"])
def test_propose_adds_check_on_every_proposal(tmp_path, monkeypatch, source):
    package(tmp_path, "lint")
    if source == "script":
        (tmp_path / "scripts").mkdir()
        (tmp_path / "scripts" / "test.sh").write_text("echo\n", encoding="utf-8")
    elif source == "makefile":
        (tmp_path / "Makefile").write_text("test:\n\ttrue\n", encoding="utf-8")
    else:
        monkeypatch.setattr(testcmd, "detect_maxapp", lambda root: {"language": "swift", "test": "maxapp test"})
    assert testcmd.propose(tmp_path)["config"]["check"] == "npm run lint"


def test_write_writes_check(tmp_path):
    package(tmp_path, "test", "lint")
    cp = run(TESTCMD, "--root", tmp_path, "--write")
    assert cp.returncode == 0, cp.both
    assert json.loads((tmp_path / ".superlite" / "test-cmd.json").read_text(encoding="utf-8"))["check"] == "npm run lint"
    assert testcmd.resolve(tmp_path)["check"] == "npm run lint"


def test_check_only_file_keeps_builtin_pytest_and_check(tmp_path, capsys):
    """F-T1-1: "check" is a side key: a file holding only check keeps the detected runner."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    config(tmp_path, {"check": "ruff check ."})
    spec = testcmd.resolve(tmp_path)
    assert spec["python"] is True and spec["check"] == "ruff check ."
    assert "ignored" not in capsys.readouterr().err


def test_check_only_file_non_string_is_noted(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    config(tmp_path, {"check": 5})
    notes = []
    assert testcmd.resolve(tmp_path, notes=notes)["check"] == ""
    assert any('"check" must be a command string' in n for n in notes)
