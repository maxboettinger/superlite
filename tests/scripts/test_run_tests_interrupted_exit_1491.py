"""run_tests: a nonzero test exit with no failed test is red and names its cause (#1491)."""
import json
import os
import shlex
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402
from _fixtures import DISK_FREE  # noqa: E402

PYTEST = f"{sys.executable} -m pytest -p no:cacheprovider"
INTERRUPT = "def test_a():\n    pass\n\n\ndef test_b():\n    raise KeyboardInterrupt\n"
PASSING = "def test_a():\n    pass\n"
INTERNAL = "def pytest_runtest_logfinish(nodeid):\n    raise RuntimeError('boom')\n"
FAKE_MAXAPP = '''#!/bin/sh
for w in "$@"; do last="$w"; done
exec sh -c "$last"
'''
RUNNERS = ["builtin", "configured"]


def project(tmp_path, body=INTERRUPT, runner="configured", conftest=None, cmd=None):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text(body, encoding="utf-8")
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    if conftest:
        (tmp_path / "tests" / "conftest.py").write_text(conftest, encoding="utf-8")
    if runner == "configured":
        (tmp_path / ".superlite").mkdir()
        cmd = cmd or {"language": "python", "test": f"{PYTEST} tests -q --junitxml={{junit}}", "test_file": f"{PYTEST} {{files}} -q --junitxml={{junit}}", "junit": "{junit}", "lock": False}
        (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cmd), encoding="utf-8")


def rt(tmp_path, mode, *extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(DISK_FREE)
    env["SUPERLITE_HOME"] = str(tmp_path / "home")  # no machine.json admission gate of this machine
    env["PATH"] = f"{tmp_path / 'bin'}{os.pathsep}{env.get('PATH', '')}"
    args = ["--full"] if mode == "full" else ["--fast", "tests/test_x.py"]
    args += extra
    return subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), *args], cwd=tmp_path, capture_output=True, text=True, timeout=180, env=env)


def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def kinds(tmp_path):
    p = tmp_path / ".superlite" / "incidents.jsonl"
    return [json.loads(ln)["kind"] for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] if p.exists() else []


def assert_red(tmp_path, r, cause):
    assert r.returncode == 1, r.stdout + r.stderr
    s = summary(tmp_path)
    assert (s["passed"], s["failed"]) == (1, 1), s
    assert any(cause in f for f in s["failures"]), s
    assert "unknown" not in s["files"], s
    assert "error" not in s, s
    assert "test-failure" in kinds(tmp_path)
    assert not {"verified", "no-result"} & set(kinds(tmp_path))
    return s


@pytest.mark.parametrize("runner", RUNNERS)
def test_junit_interrupt_fast_red(tmp_path, runner):
    project(tmp_path, runner=runner)
    s = assert_red(tmp_path, rt(tmp_path, "fast"), "pytest interrupted (exit 2): KeyboardInterrupt at ")
    assert "tests/test_x.py:6" in s["failures"][0]
    assert "interrupted" in run_tests.summary_line(s)


@pytest.mark.parametrize("runner", RUNNERS)
def test_junit_interrupt_full_no_verified(tmp_path, runner):
    project(tmp_path, runner=runner)
    assert_red(tmp_path, rt(tmp_path, "full"), "pytest interrupted (exit 2): KeyboardInterrupt at ")


@pytest.mark.parametrize("mode", ["fast", "full"])
@pytest.mark.parametrize("runner", RUNNERS)
def test_internal_error_red(tmp_path, runner, mode):
    project(tmp_path, body="def test_a():\n    pass\n\n\ndef test_b():\n    pass\n", runner=runner, conftest=INTERNAL)
    assert_red(tmp_path, rt(tmp_path, mode), "pytest internal error (exit 3): RuntimeError: boom")


def test_remote_interrupt_red(tmp_path):
    word = shlex.quote(f"{PYTEST} tests -q")
    project(tmp_path, cmd={"language": "python", "test": f"maxapp remote {word}", "lock": False})
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "maxapp"
    fake.write_text(FAKE_MAXAPP, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    assert_red(tmp_path, rt(tmp_path, "full"), "pytest interrupted (exit 2): KeyboardInterrupt at ")


@pytest.mark.parametrize("runner", RUNNERS)
def test_passing_run_green(tmp_path, runner):
    project(tmp_path, body=PASSING, runner=runner)
    r = rt(tmp_path, "full")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (summary(tmp_path)["passed"], summary(tmp_path)["failed"]) == (1, 0)
    assert "verified" in kinds(tmp_path)


def test_other_runner_junit_exit_red(tmp_path):
    (tmp_path / "t.sh").write_text('echo \'<testsuite><testcase classname="a.test.js" name="ok"/></testsuite>\' > "$1"\necho done\nexit 1\n', encoding="utf-8")
    project(tmp_path, cmd={"language": "custom", "test": "sh t.sh {junit}", "junit": "{junit}", "lock": False})
    assert_red(tmp_path, rt(tmp_path, "full"), "exit code 1 from `sh t.sh ")


def test_parse_junit_skips_session_records(tmp_path):
    xml = tmp_path / "j.xml"
    xml.write_text('<testsuite><testcase classname="m" name="test_a"/><testcase time="0.0"/>'
                   '<testcase classname="pytest" name="internal"><error message="internal error">x</error></testcase></testsuite>', encoding="utf-8")
    counts, failures, files = run_tests.parse_junit(xml)
    assert (counts["passed"], counts["failed"], failures) == (1, 0, [])
    assert "unknown" not in files


def test_exit_cause_interrupted():
    text = "..\n/r/tests/test_a.py:7: KeyboardInterrupt\n(to show a full traceback on KeyboardInterrupt use --full-trace)\n!!!!! KeyboardInterrupt !!!!!\n1 passed in 0.02s"
    assert run_tests.exit_cause(2, text, "pytest -q") == "pytest interrupted (exit 2): KeyboardInterrupt at /r/tests/test_a.py:7"
    below = text.replace("/r/", f"{Path.cwd()}/")
    assert run_tests.exit_cause(2, below, "pytest -q") == "pytest interrupted (exit 2): KeyboardInterrupt at tests/test_a.py:7"


def test_exit_cause_markers():
    internal = "INTERNALERROR> Traceback (most recent call last):\nINTERNALERROR> RuntimeError: boom\n"
    assert run_tests.exit_cause(3, internal, "maxapp remote 'uv run pytest tests'") == "pytest internal error (exit 3): RuntimeError: boom"
    assert run_tests.exit_cause(2, "!!!!!! Interrupted: 2 errors during collection !!!!!!\n", "x") == "pytest collection error (exit 2): 2 errors during collection"
    assert run_tests.exit_cause(2, "!!!!!! _pytest.outcomes.Exit: halt !!!!!!\n1 passed\n", "x") == "pytest interrupted (exit 2): _pytest.outcomes.Exit: halt"
    assert run_tests.exit_cause(4, "ERROR: file or directory not found: a\n", "x") == "pytest usage error (exit 4): ERROR: file or directory not found: a"
    assert run_tests.exit_cause(1, "done\n", "bash t.sh") == "exit code 1 from `bash t.sh`: done"
    assert run_tests.exit_cause(1, "", "bash t.sh") == "exit code 1 from `bash t.sh`: no output"
    assert len(run_tests.exit_cause(1, "y" * 500, "bash t.sh")) == 200


def test_exit_red():
    counts = {"passed": 40, "failed": 0, "skipped": 0, "skipped_tests": []}
    failures = []
    assert run_tests.exit_red(2, counts, failures, "done\n", "c") == "exit code 2 from `c`: done"
    assert failures == [("-", 0, "exit code 2 from `c`: done")] and counts["failed"] == 1
    assert run_tests.exit_red(0, {"failed": 0}, [], "", "c") is None
    assert run_tests.exit_red(1, {"failed": 2}, [], "", "c") is None
    run_tests.EXIT_CAUSE = ""


FAILING_THEN_INTERRUPT = "def test_a():\n    assert False\n\n\ndef test_b():\n    pass\n\n\ndef test_c():\n    raise KeyboardInterrupt\n"


@pytest.mark.parametrize("runner", RUNNERS)
def test_interrupt_after_a_failure_verifies_nothing(tmp_path, runner):
    project(tmp_path, body=FAILING_THEN_INTERRUPT, runner=runner)
    (tmp_path / "tests" / "test_w.py").write_text(PASSING, encoding="utf-8")
    r = rt(tmp_path, "full")
    assert r.returncode == 1, r.stdout + r.stderr
    assert (summary(tmp_path)["passed"], summary(tmp_path)["failed"]) == (2, 1), summary(tmp_path)
    assert "verified" not in kinds(tmp_path)


@pytest.mark.parametrize("body", [INTERRUPT, FAILING_THEN_INTERRUPT], ids=["passed-only", "after-failure"])
def test_interrupted_task_run_closes_no_failure(tmp_path, body):
    project(tmp_path, body=body)
    log = tmp_path / ".superlite" / "incidents.jsonl"
    log.write_text(json.dumps({"file": "tests/test_x.py", "line": 99, "context": "test_never_ran: boom", "agent": "run_tests",
                               "kind": "test-failure", "resolution": "open", "task": "T1", "epoch": 1}) + "\n", encoding="utf-8")
    r = rt(tmp_path, "fast", "--task", "T1")
    assert r.returncode == 1, r.stdout + r.stderr
    entries = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert not [e for e in entries if e.get("resolution") == "fixed"], entries


def test_admitted_full_run_without_state_folder(tmp_path):
    project(tmp_path, body=PASSING, runner="builtin")
    (tmp_path / "home").mkdir()
    (tmp_path / "bin").mkdir()
    gate = tmp_path / "bin" / "gate"
    gate.write_text('#!/bin/sh\nshift 2\nsleep 3\nexec "$@"\n', encoding="utf-8")
    gate.chmod(gate.stat().st_mode | stat.S_IXUSR)
    (tmp_path / "home" / "machine.json").write_text(json.dumps({"admission": [str(gate), "run", "--"]}), encoding="utf-8")
    r = rt(tmp_path, "full")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "crashed" not in r.stderr


def test_no_junit_interrupt_after_a_failure_closes_nothing(tmp_path):
    project(tmp_path, body=FAILING_THEN_INTERRUPT, cmd={"language": "python", "test": f"{PYTEST} tests -q", "lock": False})
    log = tmp_path / ".superlite" / "incidents.jsonl"
    log.write_text(json.dumps({"file": "tests/test_x.py", "line": 99, "context": "test_never_ran: boom", "agent": "run_tests",
                               "kind": "test-failure", "resolution": "open", "task": "T1", "epoch": 1}) + "\n", encoding="utf-8")
    r = rt(tmp_path, "full", "--task", "T1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert (summary(tmp_path)["passed"], summary(tmp_path)["failed"]) == (1, 1), summary(tmp_path)
    entries = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert not [e for e in entries if e.get("resolution") == "fixed" or e.get("kind") == "verified"], entries


FAKE_XCODEBUILD = '''#!/bin/sh
echo "Test run with 1 test in 1 suite passed after 0.1 seconds."
case "$*" in *iOS*) exit 65 ;; esac
'''


def test_destination_task_run_with_no_failed_test_closes_nothing(tmp_path):
    project(tmp_path, cmd={"language": "swift", "test": "xcodebuild test -scheme A", "destinations": ["platform=macOS", "platform=iOS Simulator,name=X"], "isolate": False, "lock": False})
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "xcodebuild"
    fake.write_text(FAKE_XCODEBUILD, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / ".superlite" / "incidents.jsonl"
    log.write_text(json.dumps({"file": "Tests/ATests.swift", "line": 99, "context": "neverRan(): boom", "agent": "run_tests",
                               "kind": "test-failure", "resolution": "open", "task": "T1", "epoch": 1}) + "\n", encoding="utf-8")
    (tmp_path / ".superlite" / "plan.md").write_text("### T1 swift\n**Owns:** tests/test_x.py\n**Tests:** full\n", encoding="utf-8")
    r = rt(tmp_path, "full", "--task", "T1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert (summary(tmp_path)["passed"], summary(tmp_path)["failed"]) == (2, 1), summary(tmp_path)
    entries = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert not [e for e in entries if e.get("resolution") == "fixed"], entries


def test_other_runner_made_up_failure_task_run_closes_nothing(tmp_path):
    (tmp_path / "t.sh").write_text("echo '3 passed'\nexit 1\n", encoding="utf-8")
    project(tmp_path, cmd={"language": "custom", "test": "sh t.sh", "lock": False})
    log = tmp_path / ".superlite" / "incidents.jsonl"
    log.write_text(json.dumps({"file": "tests/test_x.py", "line": 99, "context": "test_never_ran: boom", "agent": "run_tests",
                               "kind": "test-failure", "resolution": "open", "task": "T1", "epoch": 1}) + "\n", encoding="utf-8")
    r = rt(tmp_path, "full", "--task", "T1")
    assert r.returncode == 1, r.stdout + r.stderr
    s = summary(tmp_path)
    assert (s["passed"], s["failed"]) == (3, 1), s
    assert any("exit code 1 from" in f for f in s["failures"]), s
    entries = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert not [e for e in entries if e.get("resolution") == "fixed" or e.get("kind") == "verified"], entries
