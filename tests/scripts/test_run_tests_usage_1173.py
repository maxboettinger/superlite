"""A pytest exit 4 is a usage error naming pytest's ERROR: line, not a no-result stop (#1173)."""
from __future__ import annotations

import json
import sys

from test_plan_tools import SCRIPTS, run
from test_run_tests_plan_fallback import RUN_TESTS

sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402


def config(tmp_path, command):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    spec = {"language": "shell", "test": command, "test_file": command}
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(spec), encoding="utf-8")


def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def incidents(tmp_path):
    f = tmp_path / ".superlite" / "incidents.jsonl"
    if not f.exists():
        return []
    rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
    return [r for r in rows if r.get("kind") == "no-result"]


def no_result_logs(tmp_path):
    return sorted((tmp_path / ".superlite").glob("no-result-*.log"))


def test_usage_line_picks_the_error_line():
    out = "\n\nno tests ran in 0.00s\nERROR: file or directory not found: tests/nope.py\n\n"
    assert run_tests.pytest_usage_line(out) == "ERROR: file or directory not found: tests/nope.py"


def test_usage_line_strips_ansi():
    assert run_tests.pytest_usage_line("\x1b[31mERROR: not found: t.py::x\x1b[0m\n") == "ERROR: not found: t.py::x"


def test_usage_line_argparse_names_the_cause():
    out = ("ERROR: usage: python -m pytest [options] [file_or_dir] [file_or_dir] [...]\n"
           "python -m pytest: error: unrecognized arguments: --bogus\n  inifile: None\n  rootdir: /x\n")
    assert run_tests.pytest_usage_line(out) == "python -m pytest: error: unrecognized arguments: --bogus"


def test_usage_line_without_error_line_is_the_last_line():
    assert run_tests.pytest_usage_line("a\nlast words\n\n") == "last words"
    assert run_tests.pytest_usage_line("") == "no output"


def test_usage_reason_shape_and_cap():
    assert run_tests.pytest_usage_reason("ERROR: not found: t.py::x\n", "/w") == "pytest usage error (exit 4): ERROR: not found: t.py::x (cwd /w)"
    long = run_tests.pytest_usage_reason("ERROR: " + "x" * 500, "/w")
    assert len(long) <= 300 and long.startswith("pytest usage error (exit 4): ERROR: xxx")
    assert len(run_tests.pytest_usage_line("ERROR: " + "x" * 500)) == 200


def test_cmd_pytest_missing_file_is_a_usage_error(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    config(tmp_path, f"{sys.executable} -m pytest tests/test_nope_1173.py -q -p no:cacheprovider")
    cp = run(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    err = summary(tmp_path)["error"]
    assert err.startswith("pytest usage error (exit 4): ERROR: file or directory not found: tests/test_nope_1173.py (cwd "), err
    assert "no tests ran" not in err
    assert incidents(tmp_path) == [] and no_result_logs(tmp_path) == []
    assert "run_tests: pytest usage error (exit 4): ERROR: file or directory not found" in cp.err


def test_cmd_pytest_unknown_option_names_the_argparse_cause(tmp_path):
    (tmp_path / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    config(tmp_path, f"{sys.executable} -m pytest test_a.py --bogus-1173 -q -p no:cacheprovider")
    cp = run(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    err = summary(tmp_path)["error"]
    assert err.startswith("pytest usage error (exit 4): "), err
    assert "error: unrecognized arguments: --bogus-1173" in err
    assert incidents(tmp_path) == []


def test_builtin_runner_missing_node_is_a_usage_error(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    cp = run(RUN_TESTS, "--fast", "tests/test_x.py::test_zz_1173", cwd=tmp_path)
    assert cp.returncode == 2, cp.both
    err = summary(tmp_path)["error"]
    assert err.startswith("pytest usage error (exit 4): ERROR: not found: "), err
    assert "test_zz_1173" in err
    assert incidents(tmp_path) == [] and no_result_logs(tmp_path) == []


def test_non_pytest_exit_4_stays_a_no_result_stop(tmp_path):
    config(tmp_path, f"{sys.executable} -c \"print('no tests ran in 0.01s'); raise SystemExit(4)\"")
    cp = run(RUN_TESTS, "--full", cwd=tmp_path)
    assert cp.returncode == 1, cp.both
    assert summary(tmp_path)["error"].startswith("no tests ran: exit 4 from `")
    (inc,) = incidents(tmp_path)
    assert inc["target"].startswith("filter matched no test (runner: no tests ran in 0.01s); exit 4 from `")
