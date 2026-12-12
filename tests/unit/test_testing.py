"""Testing: test command resolution, failure sites, full-suite lock, queue and admission gate, GUI session, import roots,
suite stamps and suite times, xcsift blocks and the toolchain lock."""
from __future__ import annotations

import importlib.util
import itertools
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
import types
import warnings
from pathlib import Path
from types import SimpleNamespace

import pytest

from _fixtures import DISK_FREE, FIXTURES
from helpers import SCRIPTS, run
from helpers import run_scripts as rs
from superlite import cli
from superlite.backlog import ship as bsh
from superlite.core import proc as _pyrun
from superlite.testing import failure_sites, full_gate, full_queue, gui_session, pyroots, suite_stamp as ss, suite_time, testcmd
from superlite.workflow import commit_task, run_tests
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]

cli.wire()
HOST_VARS = ("CLAUDE_CODE_SESSION_ID", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR", "CLAUDE_PROJECT_DIR", "CLAUDE_ENV_FILE",
             "SUPERLITE_PROJECT_DIR", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_FORK_SUBAGENT", "SUPERLITE_FLEET_WORKER",
             "SUPERLITE_FLEET_AGENT", "SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "T3CODE_THREAD_ID", "T3CODE_CLI_PATH",
             "SUPERLITE_DISK_FLOOR_MIN_GB")
OFF = ("SUPERLITE_DISK_FLOOR_GB", "SUPERLITE_DISK_WARN_GB", "SUPERLITE_DISK_REMEASURE_S", "SUPERLITE_FORECAST_LIVE", "SUPERLITE_MACHINE_LIMIT",
       "SUPERLITE_MACHINE_FLOOR", "SUPERLITE_MCP_CHECK", "SUPERLITE_LEAD_CAP_LIVE", "SUPERLITE_IN_PROGRESS_LIVE", "SUPERLITE_AUTH_STATUS_LIVE")

@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """The tests/scripts isolation: a test home, no host session, no live machine probes."""
    for var in OFF:
        monkeypatch.setenv(var, "0")
    for var, sub in (("SUPERLITE_HOME", "_sl_home"), ("SUPERLITE_USER_TEST_CMD", "_user_test_cmd.json"),
                     ("SUPERLITE_DERIVED_DATA_HOME", "_derived_data"), ("SUPERLITE_SCRATCH_HOME", "_scratch")):
        monkeypatch.setenv(var, str(tmp_path / sub))
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "1")
    for var in HOST_VARS:
        monkeypatch.delenv(var, raising=False)



RUN_TESTS = "run_tests"
TESTCMD = "testcmd"


# ---- failure_sites: xcodebuild failure lines become (file, line, context) sites (#499) ----
XFIX = FIXTURES / "xcode"
S = "Tests/KitTests/SpokenTextTests.swift"
SERIAL = {
    (S, 7, "SpokenTextTests/hugeLineIsLinear(): Expectation failed: one() == 2"),
    (S, 10, 'SpokenTextTests/"display name here": Expectation failed: one() == 3'),
    (S, 11, "SpokenTextTests/param(x:): Expectation failed: x == 1"),
    (S, 14, "freeFails(): Expectation failed: one() == 5"),
    ("Tests/KitTests/Nested.swift", 6, "Outer/Inner/deep(): Expectation failed: one() == 9"),
    ("Tests/OtherTests/OtherTests.swift", 12, "OtherSwiftTests/bad(): Caught error: CancellationError()"),
    ("Tests/OtherTests/OtherTests.swift", 7, 'LegacyTests/testBad: XCTAssertEqual failed: ("1") is not equal to ("2")'),
}
NAMES = ["bad()", "hugeLineIsLinear()", "freeFails()", '"display name here"', "param(x:) with 2 test cases", "deep()", "LegacyTests.testBad"]


def xtext(name):
    return (XFIX / name).read_text(encoding="utf-8")


@pytest.fixture
def kit(tmp_path):
    root = tmp_path / "kit"
    shutil.copytree(XFIX / "kit", root)
    return str(root)


def test_serial_sites_and_names_not_doubled(kit):
    assert set(failure_sites.failures(xtext("swift_serial_failures.txt"), kit, [], [])) == SERIAL
    got = failure_sites.failures(xtext("swift_serial_failures.txt"), kit, [], NAMES)
    assert len(got) == 7 and set(got) == SERIAL


def test_parallel_crash_and_known_issue_sites(kit):
    got = failure_sites.failures(xtext("swift_parallel.txt"), kit, [], [])
    assert len(got) == 7 and {
        (S, 5, "SpokenTextTests/hugeLineIsLinear(): failed"),
        ("Tests/KitTests/Nested.swift", 6, "Outer/Inner/deep(): failed"),
        (S, 14, "freeFails(): failed"),
        ("Tests/OtherTests/OtherTests.swift", 7, "LegacyTests/testBad(): failed"),
    } <= set(got)
    assert failure_sites.failures(xtext("swift_crash.txt"), kit, [], ["b2() (crashed)"]) == [
        ("Tests/KitTests/CrashTests.swift", 6, "CrashTests/b2(): crashed")]
    assert failure_sites.failures(xtext("swift_known_issues.txt"), kit, [], []) == []


def test_fast_path_wins_basename(tmp_path):
    for d in "AB":
        f = tmp_path / d / "SpokenTextTests.swift"
        f.parent.mkdir()
        shutil.copy(XFIX / "kit/Tests/KitTests/SpokenTextTests.swift", f)
    got = failure_sites.failures(xtext("swift_serial_failures.txt"), str(tmp_path), ["B/SpokenTextTests.swift"], [])
    spoken = [g for g in got if "SpokenTextTests" in g[2] or g[2].startswith("freeFails")]
    assert spoken and all(g[0] == "B/SpokenTextTests.swift" for g in spoken)


def test_unplaced_sites(tmp_path):
    got = failure_sites.failures(xtext("swift_serial_failures.txt"), str(tmp_path), [], [])
    assert len(got) == 7 and all(g[0] == "-" and g[1] == 0 for g in got)
    assert ("-", 0, "hugeLineIsLinear(): Expectation failed: one() == 2") in got
    t = "\x1b[31m​✘ Test lost() recorded an issue at Gone.swift:3:1: boom\x1b[0m"
    assert failure_sites.failures(t, str(tmp_path), [], []) == [("-", 0, "lost(): boom")]
    assert failure_sites.failures("✘ Test lost() failed after 0.1 seconds with 1 issue.", "/nonexistent", [], ["lost()"]) == [("-", 0, "lost(): failed")]
    assert failure_sites.failures("no xcode lines here", "/r", [], []) == []
    got = failure_sites.failures(" FAIL  a.test.ts > one\n Tests  1 failed", "/", [], ["a.test.ts > one"])
    assert got == [("-", 0, "a.test.ts > one: failed")]


def suite_file(root, d, suite):
    f = root / d / f"{suite}.swift"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"struct {suite} {{\n    @Test func test() {{}}\n}}\n", encoding="utf-8")


def no_walk(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("walked")
    monkeypatch.setattr(failure_sites.os, "walk", boom)


def test_no_failure_lines_and_non_xcode_names_never_walk(tmp_path, monkeypatch):
    no_walk(monkeypatch)
    for t in ("ok 3 passed", xtext("swift_known_issues.txt")):
        assert failure_sites.failures(t, str(tmp_path), [], []) == []
    got = failure_sites.failures("--- FAIL: TestX (0.00s)", "/r", [], ["TestX", "pkg.TestY"])
    assert got == [("-", 0, "TestX: failed"), ("-", 0, "pkg.TestY: failed")]


def test_scan_skips_testcmd_no_scan(tmp_path):
    suite_file(tmp_path, "Carthage/Checkouts", "Lone")
    t = "✘ Test test() recorded an issue at Lone.swift:2:1: boom"
    assert failure_sites.failures(t, str(tmp_path), [], []) == [("-", 0, "test(): boom")]


def test_same_name_in_two_suites_kept_and_first_issue_per_test(tmp_path):
    suite_file(tmp_path, "A", "SuiteA")
    suite_file(tmp_path, "B", "SuiteB")
    t = "Test case 'SuiteA/test()' failed on 'x' (0.1 seconds)\nTest case 'SuiteB/test()' failed on 'x' (0.1 seconds)"
    assert failure_sites.failures(t, str(tmp_path), [], []) == [
        ("A/SuiteA.swift", 2, "SuiteA/test(): failed"), ("B/SuiteB.swift", 2, "SuiteB/test(): failed")]
    t = ("✘ Test test() recorded an issue at SuiteA.swift:2:1: one\n"
         "✘ Test test() recorded an issue at SuiteA.swift:2:1: two")
    assert failure_sites.failures(t, str(tmp_path), [], []) == [("A/SuiteA.swift", 2, "SuiteA/test(): one")]


# ---- full_gate: the machine.json admission command and a run through it (#655, #659) ----
STUB = ('printf \'%s\\n\' "$@" > "$GATE_ARGS"\n'
        'echo $$ > "${GATE_PIDFILE:-/dev/null}"\n'
        'sleep "${GATE_SLEEP:-0}"\n'
        '[ -n "$GATE_FAIL" ] && { echo "gate: refused" >&2; exit "$GATE_FAIL"; }\n'
        'while [ "$1" != "--" ]; do shift; done; shift; exec "$@"\n')
LOCKTAIL = "; running under the full-suite lock"
WARN = 'machine.json "admission" must be a non-empty list of strings' + LOCKTAIL
OBJ_WARN = 'machine.json "admission" must be a non-empty list of strings or an object keyed by toolchain' + LOCKTAIL
SHX = ["sh", "-c", 'exec "$@"', "gate"]


@pytest.fixture
def gate(tmp_path, monkeypatch):
    g = tmp_path / "gate"
    g.write_text("#!/bin/sh\n" + STUB, encoding="utf-8")
    g.chmod(0o755)
    monkeypatch.setenv("GATE_ARGS", str(tmp_path / "args"))
    return str(g)


def machine(home, data):
    Path(home).mkdir(parents=True, exist_ok=True)
    (Path(home) / "machine.json").write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("data, want", [
    (None, (None, None)),
    ({"admission": ["/bin/sh", "-c", 'exec "$@"', "gate"]}, (["/bin/sh", "-c", 'exec "$@"', "gate"], None)),
    ({"admission": "gate"}, (None, OBJ_WARN)),
    ({"admission": []}, (None, WARN)),
    ({"admission": ["/no/such/gate", "run"]}, (None, 'admission command /no/such/gate not found (machine.json "admission")' + LOCKTAIL)),
    ({"admission": ["sh"]}, (["sh"], None)),
])
def test_admission_command(tmp_path, data, want):
    if data is not None:
        machine(tmp_path, data)
    assert full_gate.admission_command(tmp_path) == want


def test_admission_command_wrapper_per_toolchain(tmp_path):
    machine(tmp_path, {"admission": {"python": SHX, "xcode": "self"}})
    assert full_gate.admission_command(tmp_path, "python") == (SHX, None)
    assert full_gate.admission_command(tmp_path, "xcode") == (None, None)


def test_run_records_args_and_runs_command(tmp_path, gate):
    r = full_gate.run_admitted([gate, "run", "--class", "other", "--"], ["/bin/echo", "hi"], env=dict(os.environ))
    assert r.returncode == 0 and r.stdout == "hi\n"
    assert (tmp_path / "args").read_text().split("\n")[:6] == ["run", "--class", "other", "--", "/bin/sh", "-c"]
    r = full_gate.run_admitted([gate, "run", "--"], "echo a && exit 7", env=dict(os.environ))
    assert (r.returncode, r.stdout, r.waited) == (7, "a\n", pytest.approx(0.0, abs=1.0))
    r = full_gate.run_admitted([gate, "run", "--"], "pwd; echo $FOO", env={**os.environ, "FOO": "bar"}, cwd=str(tmp_path))
    assert os.path.realpath(tmp_path) in r.stdout and "bar" in r.stdout


def test_wait_line_and_note(tmp_path, gate, capsys):
    note = tmp_path / "x.lockwait"
    seen = []
    done = threading.Event()

    def watch():  # watches until the run returns, not a fixed time: a loaded host writes the note late (F-T2-2)
        while not done.is_set() and not seen:
            if note.exists():
                try:
                    seen.append(json.loads(note.read_text()))
                except (OSError, ValueError):
                    pass
            done.wait(0.05)
    t = threading.Thread(target=watch)
    t.start()
    try:
        r = full_gate.run_admitted([gate, "run", "--"], "true", env={**os.environ, "GATE_SLEEP": "2"}, note=note)
    finally:
        done.set()
        t.join()
    assert seen and seen[0]["admission"] == "gate" and seen[0]["pid"] == os.getpid()
    assert isinstance(seen[0]["since"], float) and abs(seen[0]["since"] - time.time()) < 60  # wall clock (#1797)
    assert not note.exists()
    err = capsys.readouterr().err
    assert err.count("waiting for the admission command gate to start the full run") == 1
    assert "admission command gate started the full run after" in err and r.waited >= 1.5
    r = full_gate.run_admitted([gate, "run", "--"], "true", env={**os.environ, "GATE_SLEEP": "0"})
    assert "waiting for" not in capsys.readouterr().err and r.waited < 1


def test_not_admitted_and_cannot_start(tmp_path, gate):
    with pytest.raises(full_gate.NotAdmitted) as e:
        full_gate.run_admitted([gate, "run", "--"], "true", env={**os.environ, "GATE_FAIL": "3"})
    assert e.value.returncode == 3 and e.value.reason == "exited 3 before the tests started: gate: refused"
    f = tmp_path / "plain"
    f.write_text("x")
    with pytest.raises(full_gate.NotAdmitted) as e:
        full_gate.run_admitted([str(f)], "true")
    assert e.value.reason.startswith("could not start:")


def test_wait_limit_kills_gate(tmp_path, gate):
    pidfile = tmp_path / "pid"
    t0 = time.monotonic()
    with pytest.raises(full_gate.AdmissionBusy) as e:
        full_gate.run_admitted([gate, "run", "--"], "true", wait_limit=1, env={**os.environ, "GATE_SLEEP": "30", "GATE_PIDFILE": str(pidfile)})
    assert time.monotonic() - t0 < 5 and e.value.seconds == 1 and e.value.name == "gate"
    pid = int(pidfile.read_text())
    for _ in range(20):
        try:
            os.kill(pid, 0)
        except OSError:
            break
        time.sleep(0.1)
    else:
        os.kill(pid, 9)
        pytest.fail("gate still alive")


def test_limit_counts_from_admission_not_the_wall_clock(gate, monkeypatch):
    r = full_gate.run_admitted([gate, "run", "--"], "sleep 1.5; echo done", limit=3, env={**os.environ, "GATE_SLEEP": "4"})
    assert (r.returncode, r.stdout) == (0, "done\n") and r.waited >= 3.5
    real, calls = full_gate.time.time, itertools.count(1)
    monkeypatch.setattr(full_gate.time, "time", lambda: real() + 100 * next(calls))
    r = full_gate.run_admitted([gate, "run", "--"], "sleep 1.5; echo done", limit=3)
    assert (r.returncode, r.stdout) == (0, "done\n")


def test_timeout_carries_output(gate):
    with pytest.raises(subprocess.TimeoutExpired) as ei:
        full_gate.run_admitted([gate, "run", "--"], "echo before-limit; sleep 10", limit=1)
    assert b"before-limit" in (ei.value.output or b"")


@pytest.mark.parametrize("data, tc, want", [
    ({"admission": {"xcode": "self", "default": SHX}}, "xcode", full_gate.Admission(
        "self", None, 'full run admitted by the machine itself (machine.json "admission" for xcode: "self"); no full-suite lock, no admission command', None)),
    ({"admission": {"xcode": "self", "default": SHX}}, "python", full_gate.Admission(
        "command", SHX, 'full run through the admission command sh (machine.json "admission" "default" for python); no full-suite lock', None)),
    ({"admission": {"python": "lock"}}, "shell", full_gate.Admission(
        "lock", None, 'full run under the shell full-suite lock (machine.json "admission" has no "shell" or "default" entry)', None)),
    ({"admission": {"python": 7}}, "python", full_gate.Admission(
        "lock", None, None, 'machine.json "admission" for python must be a non-empty list of strings, "self" or "lock"' + LOCKTAIL)),
    ({"admission": {"xcode": "lock"}}, "xcode", full_gate.Admission(
        "lock", None, 'full run under the xcode full-suite lock (machine.json "admission" for xcode: "lock")', None)),
])
def test_admission_for(tmp_path, data, tc, want):
    machine(tmp_path, data)
    assert full_gate.admission_for(tc, tmp_path) == want


def test_admission_for_list_form_and_odd_entries(tmp_path):
    machine(tmp_path, {"admission": ["sh"]})
    for tc in ("python", "xcode", "shell"):
        a = full_gate.admission_for(tc, tmp_path)
        assert a.mode == "command" and a.argv == ["sh"] and a.warning is None
        assert a.note == 'full run through the admission command sh (machine.json "admission"); no full-suite lock'
    machine(tmp_path, {"admission": {"xcode": 5, "default": "lock"}})
    a = full_gate.admission_for("python", tmp_path)
    assert a.mode == "lock" and a.warning is None
    machine(tmp_path, {"admission": {"default": ["/no/such/gate"]}})
    a = full_gate.admission_for("xcode", tmp_path)
    assert a.mode == "lock" and a.note is None
    assert a.warning == 'admission command /no/such/gate not found (machine.json "admission" "default" for xcode)' + LOCKTAIL
    machine(tmp_path, {"admission": "self"})
    a = full_gate.admission_for("python", tmp_path)
    assert a.mode == "lock" and a.warning == OBJ_WARN
    machine(tmp_path, {"admission": {"default": "self"}})
    a = full_gate.admission_for("shell", tmp_path)
    assert a.mode == "self" and 'machine.json "admission" "default" for shell: "self"' in a.note
    machine(tmp_path, {"admission": {}})
    a = full_gate.admission_for("python", tmp_path)
    assert a.mode == "lock" and "has no" in a.note


def test_admission_for_unset_is_none(tmp_path):
    none = full_gate.Admission(None, None, None, None)
    assert full_gate.admission_for("python", tmp_path) == none
    for data in ({}, {"floor": 10}):
        machine(tmp_path, data)
        assert full_gate.admission_for("python", tmp_path) == none


# ---- full-suite lock under ~/.superlite/locks, one full suite per machine (#480) and its queue (#655) ----
posix_lock = pytest.mark.skipif(os.name == "nt", reason="flock is POSIX only")
HOLDER = r'''import fcntl, json, os, sys, time
p = sys.argv[1]
os.makedirs(os.path.dirname(p), exist_ok=True)
fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX)
os.ftruncate(fd, 0)
os.write(fd, json.dumps({"pid": os.getpid(), "root": "/elsewhere", "task": "T9", "started": time.time()}).encode())
print("held", flush=True)
time.sleep(float(sys.argv[2]))
'''
PROBE = r'''import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)
try:
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit(1)
'''
WAITER = r'''import sys, time
from pathlib import Path
from types import SimpleNamespace
from superlite import cli
cli.wire()
from superlite.workflow import run_tests
name, base = sys.argv[2], Path(sys.argv[3])
a = SimpleNamespace(lock_wait=60.0, task=None, run_id=None, summary=str(base / f"{name}-summary.json"))
with run_tests.full_suite_lock(a, "full"):
    with open(base / "order.txt", "a") as f:
        f.write(name + "\n")
    time.sleep(0.3)
'''


@pytest.fixture
def no_outer_lock(monkeypatch):
    monkeypatch.delenv(run_tests.LOCK_ENV, raising=False)  # a suite started by run_tests --full exports it


def hold(seconds):
    proc = subprocess.Popen([sys.executable, "-c", HOLDER, str(run_tests.full_lock_path("python")), str(seconds)], stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "held"
    return proc


def stop(proc):
    proc.kill()
    proc.wait(timeout=10)
    proc.stdout.close()


def is_free():
    return subprocess.run([sys.executable, "-c", PROBE, str(run_tests.full_lock_path("python"))]).returncode == 0


def largs(tmp_path, lock_wait=30.0, task=None, run_id=None):
    return SimpleNamespace(lock_wait=lock_wait, task=task, run_id=run_id, summary=str(tmp_path / ".superlite" / "test-summary.json"))


def lproject(tmp_path, test="def test_ok():\n    assert True\n"):
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / "test_ok.py").write_text(test, encoding="utf-8")
    (tmp_path / "pytest.ini").write_text("[pytest]\nmarkers =\n    quick: q\n", encoding="utf-8")


def lsummary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def test_lock_path_and_holder_text(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "h"))
    assert run_tests.full_lock_path("python") == tmp_path / "h" / "locks" / "full-suite-python.lock"
    started = time.mktime((2026, 11, 11, 14, 3, 7, 0, 0, -1))
    assert run_tests.holder_text({"pid": 4242, "root": "/x/proj", "task": "T3", "started": started}) == "pid 4242 in /x/proj (task T3) since 14:03:07"
    assert run_tests.holder_text({"pid": 4242, "root": "/x/proj", "task": None, "started": started}) == "pid 4242 in /x/proj since 14:03:07"
    assert run_tests.holder_text(None) == "another run"


def test_lock_holder_reads_only_a_record(tmp_path):
    p = tmp_path / "l.lock"
    assert run_tests.lock_holder(p) is None
    for text in ("", "{half", "[1]", json.dumps({"pid": "7"})):
        p.write_text(text, encoding="utf-8")
        assert run_tests.lock_holder(p) is None, text
    p.write_text(json.dumps({"pid": 7, "root": "/r", "task": None, "started": 1.0}), encoding="utf-8")
    assert run_tests.lock_holder(p) == {"pid": 7, "root": "/r", "task": None, "started": 1.0}


@posix_lock
def test_fast_label_takes_no_lock(tmp_path, no_outer_lock):
    with run_tests.full_suite_lock(largs(tmp_path), "fast"):
        assert not run_tests.full_lock_path("python").exists() and run_tests.LOCK_ENV not in os.environ


@posix_lock
def test_full_label_holds_the_lock_and_records_the_holder(tmp_path, monkeypatch, no_outer_lock):
    monkeypatch.chdir(tmp_path)
    p = run_tests.full_lock_path("python")
    with run_tests.full_suite_lock(largs(tmp_path, task="T4"), "full"):
        assert not is_free()
        h = run_tests.lock_holder(p)
        assert (h["pid"], h["root"], h["task"]) == (os.getpid(), str(Path.cwd()), "T4")
        assert os.environ[run_tests.LOCK_ENV] == str(os.getpid())
        assert p.stat().st_mode & 0o777 == 0o600 and p.parent.stat().st_mode & 0o777 == 0o700
    assert is_free() and run_tests.lock_holder(p) is None and run_tests.LOCK_ENV not in os.environ


@posix_lock
def test_waits_for_another_holder_then_takes_it(tmp_path, capsys, no_outer_lock):
    proc = hold(2)
    try:
        t0 = time.monotonic()
        with run_tests.full_suite_lock(largs(tmp_path), "full"):
            waited = time.monotonic() - t0
            assert run_tests.lock_holder(run_tests.full_lock_path("python"))["pid"] == os.getpid()
    finally:
        stop(proc)
    assert waited >= 1.0
    err = capsys.readouterr().err
    assert f"run_tests: waiting for the python full-suite lock (held by pid {proc.pid} in /elsewhere (task T9) since " in err
    assert "); python full runs on one machine run one at a time" in err and "run_tests: full-suite lock taken after " in err


@posix_lock
def test_wait_limit_raises_lock_busy_and_clears_the_note(tmp_path, no_outer_lock):
    (tmp_path / ".superlite").mkdir()
    a = largs(tmp_path, lock_wait=1.0, run_id="r1")
    proc = hold(30)
    try:
        with pytest.raises(run_tests.LockBusy) as e:
            with run_tests.full_suite_lock(a, "full"):
                pytest.fail("entered while another run holds the lock")
    finally:
        stop(proc)
    assert e.value.seconds == 1.0 and e.value.holder["pid"] == proc.pid
    assert not Path(a.summary).with_suffix(".lockwait").exists()


@posix_lock
def test_nested_run_under_the_holder_skips_the_lock(tmp_path, no_outer_lock):
    with run_tests.full_suite_lock(largs(tmp_path), "full"):
        t0 = time.monotonic()
        with run_tests.full_suite_lock(largs(tmp_path, lock_wait=1.0), "full"):
            assert time.monotonic() - t0 < 0.5
        assert os.environ[run_tests.LOCK_ENV] == str(os.getpid()) and not is_free()
    assert is_free()


@posix_lock
def test_a_stale_marker_does_not_skip_the_lock(tmp_path, monkeypatch):
    monkeypatch.setenv(run_tests.LOCK_ENV, "999999")
    proc = hold(30)
    try:
        with pytest.raises(run_tests.LockBusy):
            with run_tests.full_suite_lock(largs(tmp_path, lock_wait=1.0), "full"):
                pass
    finally:
        stop(proc)
    assert os.environ[run_tests.LOCK_ENV] == "999999"


@posix_lock
def test_unusable_lock_path_runs_without_the_lock(tmp_path, monkeypatch, capsys, no_outer_lock):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(run_tests, "full_lock_path", lambda tc: blocker / "locks" / "full-suite.lock")
    ran = []
    with run_tests.full_suite_lock(largs(tmp_path), "full"):
        ran.append(True)
    assert ran == [True]
    err = capsys.readouterr().err
    assert "run_tests: full-suite lock not taken: " in err and "; running without it" in err


@posix_lock
def test_full_run_waits_for_the_lock_then_runs(tmp_path, monkeypatch, capsys, no_outer_lock):
    lproject(tmp_path)
    monkeypatch.chdir(tmp_path)
    proc = hold(2)
    try:
        assert run_tests.main(["--full", "--lock-wait", "30"]) == 0
    finally:
        stop(proc)
    assert lsummary(tmp_path)["passed"] == 1 and "run_tests: full-suite lock taken after " in capsys.readouterr().err


@posix_lock
def test_the_test_processes_inherit_the_marker(tmp_path, monkeypatch, no_outer_lock):
    lproject(tmp_path, "import json, os\n\ndef test_ok():\n"
                       "    rec = json.load(open(os.path.join(os.environ['SUPERLITE_HOME'], 'locks', 'full-suite-python.lock')))\n"
                       "    assert os.environ['SUPERLITE_FULL_SUITE_LOCK'] == str(rec['pid'])\n")
    monkeypatch.chdir(tmp_path)
    assert run_tests.main(["--full"]) == 0 and lsummary(tmp_path)["passed"] == 1


@posix_lock
def test_lock_wait_limit_is_a_red_summary_without_incident(tmp_path, monkeypatch, capsys, no_outer_lock):
    lproject(tmp_path)
    monkeypatch.chdir(tmp_path)
    proc = hold(30)
    try:
        assert run_tests.main(["--full", "--lock-wait", "1"]) == 2
    finally:
        stop(proc)
    data = lsummary(tmp_path)
    assert data["error"].startswith(f"full-suite lock: still held by pid {proc.pid} in /elsewhere (task T9) since ")
    assert data["error"].endswith(" after 1 s (run_tests --lock-wait S; 0 = no limit)") and data["passed"] == 0
    log = tmp_path / run_tests.ct.DEFAULT_LOG
    assert not log.exists() or "full-suite lock" not in log.read_text(encoding="utf-8")
    assert capsys.readouterr().out.splitlines()[-1] == "0 0 0 0.0"


@posix_lock
def test_fast_and_marker_runs_take_no_lock(tmp_path, monkeypatch, no_outer_lock):
    lproject(tmp_path, "import pytest\n\n@pytest.mark.quick\ndef test_ok():\n    assert True\n")
    monkeypatch.chdir(tmp_path)
    proc = hold(30)
    try:
        assert run_tests.main(["--fast", "test_ok.py", "--lock-wait", "1"]) == 0
        assert run_tests.main(["-m", "quick", "--lock-wait", "1"]) == 0
    finally:
        stop(proc)


@posix_lock
def test_wait_names_the_lock_a_background_run_waits_for(tmp_path, no_outer_lock):
    lproject(tmp_path)
    proc = hold(60)
    try:
        cp = run(RUN_TESTS, "--full", "--background", "--lock-wait", "60", cwd=tmp_path)
        assert cp.returncode == 0, cp.both
        mine = Path(cp.out.splitlines()[0].split("summary: ", 1)[1])
        deadline = time.monotonic() + 20
        while not mine.with_suffix(".lockwait").exists() and time.monotonic() < deadline:
            time.sleep(0.2)
        w = run(RUN_TESTS, "--wait", str(mine), "--timeout", "1", cwd=tmp_path)
        assert w.returncode == 2, w.both
        lines = w.err.splitlines()
        assert lines[-2].startswith(f"run_tests: {mine} is waiting for the python full-suite lock (held by pid {proc.pid} in /elsewhere (task T9) since "), w.err
        assert lines[-1].startswith("tests: no result yet after 1 s"), w.err
    finally:
        stop(proc)
    done = run(RUN_TESTS, "--wait", str(mine), "--timeout", "60", cwd=tmp_path)
    assert done.returncode == 0 and not mine.with_suffix(".lockwait").exists(), done.both


def queue_file():
    return Path(str(run_tests.full_lock_path("python")) + ".queue")


def queued_names():
    try:
        return [e["id"] for e in json.loads(queue_file().read_text())]
    except (OSError, ValueError):
        return []


@posix_lock
def test_three_waiters_served_in_arrival_order(tmp_path, no_outer_lock):
    holder = hold(60)
    procs = []
    try:
        for i, n in enumerate(("w1", "w2", "w3")):
            procs.append(subprocess.Popen([sys.executable, "-c", WAITER, str(SCRIPTS), n, str(tmp_path)],
                                          env={**os.environ, "PYTHONPATH": str(SCRIPTS.parents[2] / "src")}, cwd=tmp_path))
            end = time.monotonic() + 20
            while len(queued_names()) < i + 1 and time.monotonic() < end:
                time.sleep(0.05)
            assert len(queued_names()) == i + 1
        stop(holder)
        end = time.monotonic() + 30
        order = tmp_path / "order.txt"
        while time.monotonic() < end and (not order.exists() or len(order.read_text().split()) < 3):
            time.sleep(0.1)
        assert order.read_text() == "w1\nw2\nw3\n"
    finally:
        for p in procs:
            p.kill()
            p.wait(timeout=10)
        if holder.poll() is None:
            stop(holder)


def qentry(name, pid, seen=1.0, root="/r"):
    return {"id": name, "pid": pid, "root": root, "task": None, "time": seen, "seen": seen}


@posix_lock
def test_dead_waiter_does_not_hold_a_place(tmp_path, monkeypatch, capsys, no_outer_lock):
    monkeypatch.chdir(tmp_path)
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    lock = run_tests.full_lock_path("python")
    full_queue.join(lock, {**qentry("dead", child.pid, time.time(), "/x"), "seen": time.time()})
    t0 = time.monotonic()
    with run_tests.full_suite_lock(largs(tmp_path, lock_wait=2.0), "full"):
        pass
    assert time.monotonic() - t0 < 2 and "waiting for" not in capsys.readouterr().err


@posix_lock
def test_wait_line_names_queue_place(tmp_path, monkeypatch, capsys, no_outer_lock):
    monkeypatch.chdir(tmp_path)
    holder = hold(30)
    lock = run_tests.full_lock_path("python")
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        full_queue.join(lock, {**qentry("other", other.pid, time.time(), "/x"), "seen": time.time()})
        with pytest.raises(run_tests.LockBusy):
            with run_tests.full_suite_lock(largs(tmp_path, lock_wait=1.0), "full"):
                pass
        err = capsys.readouterr().err
        assert err.count("python full runs on one machine run one at a time, in arrival order: queue place 2 of 2") == 1
        assert queued_names() == ["other"]
    finally:
        other.kill()
        other.wait(timeout=10)
        stop(holder)


@posix_lock
def test_foreground_wait_writes_note(tmp_path, monkeypatch, no_outer_lock):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".superlite").mkdir()
    holder = hold(30)
    a = largs(tmp_path, lock_wait=30.0)
    note = Path(a.summary).with_suffix(".lockwait")
    seen = {}

    def go():
        with run_tests.full_suite_lock(a, "full"):
            pass
    t = threading.Thread(target=go)
    try:
        t.start()
        end = time.monotonic() + 10
        while not note.exists() and time.monotonic() < end:
            time.sleep(0.05)
        seen = json.loads(note.read_text())
    finally:
        stop(holder)
        t.join(timeout=20)
    assert {"lock", "holder", "pid", "since", "place", "queued"} <= set(seen)
    assert seen["pid"] == os.getpid() and (seen["place"], seen["queued"]) == (1, 1) and not note.exists()


ALIVE = lambda pid: True  # noqa: E731


def test_queue_join_orders_by_arrival_and_keeps_place(tmp_path):
    lock = tmp_path / "l.lock"
    places = [full_queue.join(lock, qentry(n, 10 + i, float(i + 1)), alive=ALIVE, now=float(i + 1))["place"] for i, n in enumerate("abc")]
    assert places == [1, 2, 3]
    full_queue.leave(lock, "a")
    snap = full_queue.join(lock, qentry("b", 11, 2.0), alive=ALIVE, now=4.0)
    assert (snap["place"], snap["queued"], snap["first"]["id"]) == (1, 2, "b")
    lock2 = tmp_path / "l2.lock"
    full_queue.join(lock2, qentry("a", 11), alive=ALIVE, now=1.0)
    full_queue.join(lock2, qentry("b", 12), alive=ALIVE, now=2.0)
    assert full_queue.join(lock2, qentry("a", 11, 5.0), alive=ALIVE, now=5.0)["place"] == 1


def test_queue_drops_dead_and_unseen_waiters(tmp_path):
    lock = tmp_path / "l.lock"
    full_queue.join(lock, qentry("a", 11), alive=ALIVE, now=1.0)
    snap = full_queue.join(lock, qentry("b", 12, 3.0), alive=lambda p: p != 11, now=3.0)
    assert snap["place"] == 1 and snap["first"]["id"] == "b"
    assert [e["id"] for e in json.loads(Path(str(lock) + ".queue").read_text())] == ["b"]
    lock2 = tmp_path / "l2.lock"
    full_queue.join(lock2, qentry("a", 11, 1000.0), alive=ALIVE, now=1000.0)
    snap = full_queue.join(lock2, qentry("b", 12, 1601.0), alive=ALIVE, now=1601.0)
    assert snap["place"] == 1 and snap["queued"] == 1


def test_queue_broken_symlinked_or_bad_pid_files(tmp_path):
    lock = tmp_path / "l.lock"
    Path(str(lock) + ".queue").write_text("not json", encoding="utf-8")
    assert full_queue.join(lock, qentry("a", 11), alive=ALIVE, now=1.0)["place"] == 1
    lock2 = tmp_path / "l2.lock"
    bad = [{"id": "n", "pid": None, "seen": 1.0}, {"id": "s", "pid": "x", "seen": 1.0}, {"id": "z", "pid": 0, "seen": 1.0}]
    Path(str(lock2) + ".queue").write_text(json.dumps(bad), encoding="utf-8")
    assert full_queue.join(lock2, qentry("a", 11), now=1.0)["place"] == 1
    lock3 = tmp_path / "l3.lock"
    real = tmp_path / "real.json"
    real.write_text(json.dumps([qentry("a", 11)]), encoding="utf-8")
    Path(str(lock3) + ".queue").symlink_to(real)
    assert full_queue.read(lock3) == []


def test_queue_leave_unknown_id_noop(tmp_path):
    lock = tmp_path / "l.lock"
    full_queue.leave(lock, "nope")
    full_queue.join(lock, qentry("a", 11), alive=ALIVE, now=1.0)
    full_queue.leave(lock, "nope")
    assert full_queue.join(lock, qentry("a", 11), alive=ALIVE, now=2.0)["queued"] == 1


def test_pid_alive():
    assert full_queue.pid_alive(os.getpid()) and not full_queue.pid_alive(2 ** 22 + 12345678)
    for bad in (None, "x", 0, -1, True, 1.5):
        assert not full_queue.pid_alive(bad)


# ---- gui_session: macOS xcodebuild test needs the desktop session (#561) ----
TMD = ("Testing failed:\n\tFailed to establish communication with the test runner. (Underlying Error: The connection to "
       "service named com.apple.testmanagerd.control was invalidated: failed at lookup with error 3 - No such process.)\n"
       "\tTest session results, code coverage, and logs:\n\t\t/tmp/x.xcresult\n\n** TEST FAILED **\n")


def fake_bin(tmp_path, body, name="launchctl"):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    path = bin_dir / name
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return path


def on_path(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")


@pytest.mark.parametrize("cmd,want", [
    ("xcodebuild test -scheme App -destination 'platform=macOS'", True),
    ("xcodebuild -scheme App test", True),
    ("cd app && /usr/bin/xcodebuild test-without-building -xctestrun a.xctestrun", True),
    ("xcodebuild test -scheme A -destination 'platform=macOS,variant=Mac Catalyst'", True),
    ("xcodebuild test -scheme App -destination 'platform=iOS Simulator,name=iPhone 16'", False),
    ("xcodebuild build -scheme App", False),
    ("swift test", False),
    ("maxapp remote 'xcodebuild test -scheme App'", False),
    ("xcodebuild test -scheme 'A && B'", True),
    ("xcodebuild test -scheme 'A", False),
    ("env FOO=1 xcodebuild test -scheme A", True),
    ("FOO=1 xcrun xcodebuild test -scheme A", True),
    ("xcodebuild test -scheme A -destination 'id=ABC'", False),
])
def test_needs_gui(cmd, want):
    assert gui_session.needs_gui(cmd) is want


def test_session_kind(tmp_path, monkeypatch):
    assert gui_session.session_kind(str(fake_bin(tmp_path, "echo Background"))) == "Background"
    assert gui_session.session_kind(str(fake_bin(tmp_path, "echo Aqua"))) == "Aqua"
    assert gui_session.session_kind(str(tmp_path / "missing")) is None
    assert gui_session.session_kind(str(fake_bin(tmp_path, "exit 1"))) is None
    assert gui_session.session_kind(str(fake_bin(tmp_path, "true"))) is None
    monkeypatch.setattr(gui_session, "TIMEOUT", 0.5)
    assert gui_session.session_kind(str(fake_bin(tmp_path, "sleep 10"))) is None


def test_preflight(tmp_path, monkeypatch):
    fake_bin(tmp_path, "echo Background")
    on_path(monkeypatch, tmp_path)
    monkeypatch.delenv("SUPERLITE_GUI_CHECK", raising=False)
    msg = gui_session.preflight(["xcodebuild test -scheme App"])
    assert msg.startswith("ENV-ERROR: no macOS GUI session (launchctl managername: Background, not Aqua): ")
    assert gui_session.preflight(["swift test"]) is None
    monkeypatch.setenv("SUPERLITE_GUI_CHECK", "0")
    assert gui_session.preflight(["xcodebuild test -scheme App"]) is None
    monkeypatch.delenv("SUPERLITE_GUI_CHECK")
    fake_bin(tmp_path, "echo Aqua")
    assert gui_session.preflight(["xcodebuild test -scheme App"]) is None


def test_preflight_skips_launchctl_without_gui_command(tmp_path, monkeypatch):
    fake_bin(tmp_path, f"touch {tmp_path}/called; echo Background")
    on_path(monkeypatch, tmp_path)
    assert gui_session.preflight(["swift test"]) is None and not (tmp_path / "called").exists()


def test_runner_unreachable_and_reason():
    assert gui_session.runner_unreachable(TMD) is True
    assert gui_session.runner_unreachable(TMD + "Executed 3 tests, with 1 failure (0 unexpected) in 0.2 (0.3) seconds\n") is False
    assert gui_session.runner_unreachable("** TEST FAILED **\n") is False
    assert gui_session.runner_unreachable(TMD + "Test Case '-[A b]' passed (0.1 seconds).\n") is False
    assert gui_session.runner_unreachable(TMD + "✔ Test foo() passed after 0.001 seconds.\n") is False
    assert gui_session.unreachable_reason("Background").startswith(
        "ENV-ERROR: xcodebuild could not reach its test runner (testmanagerd) and ran no test: "
        "an environment fault, not a test failure; session: Background; ")
    assert "session: unknown" in gui_session.unreachable_reason(None)


def test_gui_texts_capped(tmp_path, monkeypatch):
    fake_bin(tmp_path, "echo Background")
    on_path(monkeypatch, tmp_path)
    monkeypatch.delenv("SUPERLITE_GUI_CHECK", raising=False)
    for text in (gui_session.preflight(["xcodebuild test"]), gui_session.unreachable_reason("Background"), gui_session.unreachable_reason(None)):
        assert text.startswith("ENV-ERROR: ") and len(text) <= 400
        assert "swift test" in text and "iOS Simulator" in text


# ---- a run with no test command names the fix (#566) ----
TASK_HINT = "; or name T1's own command on its Tests line: **Tests:** fast cmd=<command>"


def rt_logged(tmp_path, *args):
    sl = tmp_path / ".superlite"
    sl.mkdir(exist_ok=True)
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    e.update(SUPERLITE_HOME=str(tmp_path / "home"), SUPERLITE_USER_TEST_CMD=str(tmp_path / "no-user-file.json"), PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, *map(str, args), "--log", str(sl / "incidents.jsonl"),
                           "--ledger", str(sl / "ledger.md"), "--summary", str(sl / "test-summary.json")],
                          capture_output=True, cwd=tmp_path, env=e, timeout=120, text=True)


def test_task_run_without_command_names_tests_cmd(tmp_path):
    (tmp_path / "plan.md").write_text("# Plan\n\n### T1 app\n**Owns:** Sources/App/A.swift\n**Tests:** fast\n", encoding="utf-8")
    cp = rt_logged(tmp_path, "--task", "T1", "--plan", tmp_path / "plan.md")
    assert cp.returncode == 2, cp.stdout + cp.stderr
    assert "no test command found" in cp.stderr and TASK_HINT in cp.stderr
    assert json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))["error"].endswith(TASK_HINT)
    other = tmp_path / "other"
    other.mkdir()
    cp = rt_logged(other, "--full")
    assert cp.returncode == 2 and "no test command found" in cp.stderr and "cmd=<command>" not in cp.stderr


# ---- commit_task.import_errors and the probe worker run under the project's interpreter (#41) ----
PROBE_RUN = SCRIPTS.parent / "probes" / "probe_run.py"
REAL_SEAM = os.environ.get("SUPERLITE_REAL") == "1"
posix_only = pytest.mark.skipif(os.name == "nt", reason="the stub interpreter is a POSIX shell script")


def fake_project_python(root):
    cand = Path(root) / ".venv" / "bin" / "python"
    return str(cand) if cand.is_file() else sys.executable


@pytest.fixture
def seam(monkeypatch):
    """Fake producer by default, the real project_python when SUPERLITE_REAL=1."""
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    if not REAL_SEAM:
        monkeypatch.setattr(_pyrun, "project_python", fake_project_python)
    return _pyrun.project_python


def stub_python(root, body):
    p = Path(root) / ".venv" / "bin" / "python"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    p.chmod(0o755)
    return p


def recording_stub(root):
    out = Path(root) / "argv.txt"
    stub_python(root, f'{{ echo "$0"; echo "$1"; echo "$2"; echo "$4"; echo "$6"; }} > "{out}"\necho "[]"\n')
    return out


@posix_only
def test_import_check_uses_project_venv(tmp_path, monkeypatch, seam):
    out = recording_stub(tmp_path)
    assert commit_task.import_errors(["pkg/a.py"], root=tmp_path) == []
    assert out.read_text(encoding="utf-8").splitlines() == [str(tmp_path / ".venv" / "bin" / "python"), "-I", "-c", str(tmp_path), "pkg/a.py"]
    monkeypatch.chdir(tmp_path)
    assert commit_task.import_errors(["pkg/a.py"]) == []
    argv = out.read_text(encoding="utf-8").splitlines()
    assert Path(argv[0]).resolve() == (tmp_path / ".venv" / "bin" / "python").resolve() and argv[1:4] == ["-I", "-c", "."]


def test_import_check_without_venv_unchanged(tmp_path, monkeypatch, seam):
    seen = {}

    def fake_run(cmd, *a, **k):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, "[]\n", "")
    monkeypatch.setattr(commit_task.subprocess, "run", fake_run)
    monkeypatch.chdir(tmp_path)
    assert commit_task.import_errors(["pkg/a.py"], ["src"]) == []
    cmd = seen["cmd"]
    assert cmd[:3] == [sys.executable, "-I", "-c"] and cmd[3] == commit_task.IMPORT_DRIVER and cmd[4:] == [".", json.dumps(["src"]), "pkg/a.py"]


@posix_only
@pytest.mark.parametrize("body, mode, start", [('echo "boom: no module named foo" >&2\nexit 3\n', 0o755, "import check crashed"),
                                               ("echo []\n", 0o644, "import check crashed under ")])
def test_failed_or_unstartable_import_check_names_interpreter(tmp_path, seam, body, mode, start):
    stub = stub_python(tmp_path, body)
    stub.chmod(mode)
    problems = commit_task.import_errors(["pkg/a.py"], root=tmp_path)
    assert len(problems) == 1
    file, line, msg = problems[0]
    assert file == "pkg/a.py" and line == 0 and msg.startswith(start) and str(stub) in msg
    assert mode == 0o644 or "boom" in msg


@posix_only
def test_failed_import_check_logs_one_incident_and_commits_nothing(tmp_path, seam):
    repo = rs.make_repo(tmp_path)
    rs.write(repo, "src/a.py", "VALUE = 1\n")
    stub = stub_python(repo, 'echo "boom" >&2\nexit 3\n')
    with open(repo / ".git" / "info" / "exclude", "a", encoding="utf-8") as f:
        f.write(".venv/\n")
    env = {k: v for k, v in rs.ENV.items() if k != "SUPERLITE_SL"}  # real incident.py, in process
    before = int(rs.git(repo, "rev-list", "--count", "HEAD"))
    r = rs.run("commit_task", "T1", "--plan", "plan.md", cwd=repo, env=env)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "import src/a.py:0 import check crashed" in r.stdout and str(stub) in r.stdout
    entries = [json.loads(x) for x in (repo / ".superlite" / "incidents.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(entries) == 1
    assert entries[0]["agent"] == "commit_task" and entries[0]["kind"] == "exception"
    assert entries[0]["file"] == "src/a.py" and "import check crashed" in entries[0]["context"]
    assert int(rs.git(repo, "rev-list", "--count", "HEAD")) == before


def probe_worker_cmd(tmp_path, monkeypatch, **cfg):
    """probe_run loaded by path; its Worker's first Popen is captured, the worker error file lands in tmp_path."""
    spec = importlib.util.spec_from_file_location("probe_run_callers_mod", PROBE_RUN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    real = mod.tempfile.NamedTemporaryFile
    monkeypatch.setattr(mod.tempfile, "NamedTemporaryFile", lambda **kw: real(dir=tmp_path, **kw))
    if not REAL_SEAM:  # the probe runner loads its own project_python
        monkeypatch.setattr(mod, "project_python", fake_project_python)
    seen = {}

    class Stop(Exception):
        pass

    def fake_popen(cmd, *a, **k):
        seen["cmd"], seen["cwd"] = cmd, k.get("cwd")
        raise Stop
    monkeypatch.setattr(mod.subprocess, "Popen", fake_popen)
    with pytest.raises(Stop):
        mod.Worker(types.SimpleNamespace(adapter=tmp_path / "adapter.py", timeout=5.0, stats_lock=None, workers_started=0, **cfg))
    return seen["cmd"], seen["cwd"]


@posix_only
def test_probe_worker_uses_project_python(tmp_path, monkeypatch, seam):
    stub = stub_python(tmp_path, "exit 0\n")
    cmd, cwd = probe_worker_cmd(tmp_path, monkeypatch, root=tmp_path)
    assert cmd[0] == str(stub) and cmd[1:3] == ["-X", "utf8"] and cmd[3].endswith("probe_run.py") and "--worker" in cmd
    assert cwd == str(tmp_path)


@posix_only
def test_probe_worker_for_a_commit_checkout_uses_the_project_venv(tmp_path, monkeypatch, seam):
    project, tree = tmp_path / "project", tmp_path / "probe-commit-x" / "tree"
    tree.mkdir(parents=True)
    stub = stub_python(project, "exit 0\n")
    cmd, cwd = probe_worker_cmd(tmp_path, monkeypatch, root=tree, out_root=project)
    assert cmd[0] == str(stub) and cmd[cmd.index("--root") + 1] == str(tree) and cwd == str(tree)


def test_probe_worker_without_venv_keeps_sys_executable(tmp_path, monkeypatch, seam):
    assert probe_worker_cmd(tmp_path, monkeypatch, root=tmp_path)[0][0] == sys.executable
    assert "Popen([sys.executable, str(Path(__file__).resolve()), *args]" in PROBE_RUN.read_text(encoding="utf-8")


# ---- pyroots: import roots from Produces lines, config roots, hints (#712, #1387) ----
HY = "config/skills/reviewing-periods/scripts"
PLAN_LINE = "**Produces:** review.shell.run_json(argv: list[str]) -> dict\n"


def mk(root, rel, text=""):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def pplan(root, text=PLAN_LINE):
    mk(root, "plan.md", text)
    return str(root / "plan.md")


def test_import_roots_config_key_wins(tmp_path):
    mk(tmp_path, ".superlite/test-cmd.json", json.dumps({"test": "pytest", "pythonpath": ["a/b"]}))
    mk(tmp_path, f"{HY}/review/shell.py")
    assert pyroots.import_roots(tmp_path, pplan(tmp_path)) == ["a/b"]


@pytest.mark.parametrize("files, text, want", [
    ([f"{HY}/review/shell.py"], PLAN_LINE, [HY]),
    ([f"{HY}/review/shell/__init__.py"], PLAN_LINE, [HY]),
    (["x/y/mod.py"], "**Produces:** mod.f(a) -> int\n", ["x/y"]),
    (["review/shell.py", "src/review/shell.py"], PLAN_LINE, []),
    ([f"{d}/review/shell.py" for d in (".venv", "node_modules", ".hidden", "site-packages", "__pycache__")], PLAN_LINE, []),
    ([f"{HY}/review/shell.py", f"{HY}/review/model.py"], PLAN_LINE + "**Produces:** review.model.X(a) -> int\n", [HY]),
    (["zz/review/shell.py", "aa/review/model.py"], PLAN_LINE + "**Produces:** review.model.X(a) -> int\n", ["aa", "zz"]),
    (["src/pkg/__init__.py", "src/pkg/connectors/__init__.py", "src/pkg/connectors/base.py"], "**Produces:** connectors.base.Foo() -> int\n", []),
    (["app/__init__.py", "app/data/review/shell.py"], "**Produces:** review.shell.run_json(\n", []),
    (["x/review/shell.py", "x/y/review/shell.py"], "**Produces:** review.shell.run_json(\n", ["x"]),
    (["__init__.py", "x/y/mod.py"], "**Produces:** mod.f(a) -> int\n", ["x/y"]),
])
def test_import_roots_derived(tmp_path, files, text, want):
    for f in files:
        mk(tmp_path, f)
    assert pyroots.import_roots(tmp_path, pplan(tmp_path, text)) == want


def test_import_roots_bad_config_missing_or_relative_plan(tmp_path):
    mk(tmp_path, f"{HY}/review/shell.py")
    p = pplan(tmp_path)
    for bad in ("{not json", json.dumps({"pythonpath": "a/b"}), json.dumps({"pythonpath": [1, 2]}), "[]"):
        mk(tmp_path, ".superlite/test-cmd.json", bad)
        assert pyroots.import_roots(tmp_path, p) == [HY]
    assert pyroots.import_roots(tmp_path, "plan.md") == [HY]
    empty = tmp_path / "e"
    assert pyroots.import_roots(empty, str(empty / "nope.md")) == [] and pyroots.import_roots(empty) == [] and pyroots.import_roots(empty, None) == []


def test_config_roots(tmp_path):
    mk(tmp_path, "config/skills/a/pytest.ini", "[pytest]\n")
    assert pyroots.config_roots(tmp_path, "config/skills/a/tests/test_x.py") == ["config/skills/a"]
    mk(tmp_path, "config/skills/a/pytest.ini", "[pytest]\npythonpath = src\n")
    mk(tmp_path, "config/skills/a/tests/conftest.py")
    assert pyroots.config_roots(tmp_path, "config/skills/a/tests/test_x.py") == ["config/skills/a/tests", "config/skills/a/src", "config/skills/a"]
    mk(tmp_path, "pytest.ini", "[pytest]\n")
    assert pyroots.config_roots(tmp_path, "tests/test_x.py") == []
    assert pyroots.config_roots(tmp_path / "empty", "a/b/test_x.py") == []
    mk(tmp_path, "lib/x/conftest.py")
    assert pyroots.config_roots(tmp_path, "lib/x/t/test_a.py") == ["lib/x"]
    mk(tmp_path, "b/pytest.ini", "[pytest]\npythonpath = /etc ../.. src\n")
    assert pyroots.config_roots(tmp_path, "b/t/test_x.py") == ["b/src", "b"]


def test_nested_ini_owned_hint_and_import_roots(tmp_path):
    mk(tmp_path, "config/skills/a/pytest.ini", "[pytest]\n")
    mk(tmp_path, "config/skills/a/helper.py", "A = 1\n")
    mk(tmp_path, "config/skills/a/tests/test_x.py", "from helper import A\n")
    assert "config/skills/a" not in pyroots.import_roots(tmp_path, None)
    assert pyroots.owned_hint(tmp_path, "config/skills/a/tests/test_x.py", []) is None
    (tmp_path / "config/skills/a/pytest.ini").unlink()
    assert pyroots.owned_hint(tmp_path, "config/skills/a/tests/test_x.py", []) is not None


def run_testcmd(root):
    r = subprocess.run([sys.executable, str(ENTRY), TESTCMD, "--root", str(root)], capture_output=True, text=True, check=False)
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_testcmd_output_pythonpath_derived(tmp_path):
    for d in ("", "config/skills/a/", "config/skills/b/"):
        mk(tmp_path, d + "pytest.ini", "[pytest]\n")
    assert run_testcmd(tmp_path)["pythonpath_derived"] == ["config/skills/a", "config/skills/b"]
    other = tmp_path / "other"
    mk(other, "pytest.ini", "[pytest]\n")
    assert "pythonpath_derived" not in run_testcmd(other)


def tools_pkg(root):
    mk(root, "tools/pkg/__init__.py")
    mk(root, "tools/pkg/b.py", "Y = 1\n")


def test_pyroots_advice(tmp_path):
    assert pyroots.advice(tmp_path, ["tools"]) == 'add "pythonpath": ["tools"] to .superlite/test-cmd.json'
    mk(tmp_path, ".superlite/test-cmd.json", json.dumps({"pythonpath": ["lib"]}))
    assert pyroots.advice(tmp_path, ["tools", "a", "tools"]) == 'add "a", "tools" to "pythonpath" in .superlite/test-cmd.json'


def test_pyroots_hint(tmp_path):
    mk(tmp_path, "tools/pkg/b.py")
    assert pyroots.hint(tmp_path, "pkg", [], "tools/pkg/a.py") == "tools"
    tools_pkg(tmp_path)
    assert pyroots.hint(tmp_path, "pkg", [], "tools/pkg/a.py") == "tools"
    mk(tmp_path, "scripts/helper.py")
    assert pyroots.hint(tmp_path, "helper", [], "scripts/run.py") == "scripts"
    assert pyroots.hint(tmp_path, "pkg", ["tools"], "tools/pkg/a.py") is None
    mk(tmp_path, "src/pkg/b.py")
    assert pyroots.hint(tmp_path, "pkg", [], "tools/pkg/a.py") is None


def test_pyroots_hint_walks_the_repo_after_the_ancestors(tmp_path):
    mk(tmp_path, "libs/shared/__init__.py")
    mk(tmp_path, "z/deep/er/shared.py")
    assert pyroots.hint(tmp_path, "shared", [], "app/main.py") == "libs"
    assert pyroots.hint(tmp_path, "shared", [], "app/main.py", walk=False) is None
    for f in ("docs/pkg/readme.md", ".venv/lib/pkg/__init__.py", "node_modules/x/pkg.py"):
        mk(tmp_path, f)
    assert pyroots.hint(tmp_path, "pkg", [], "tools/a.py") is None


def test_owned_hint(tmp_path):
    assert pyroots.owned_hint(tmp_path, "tools/pkg/a.py", [], {"tools/pkg/__init__.py"}) == "tools"
    assert pyroots.owned_hint(tmp_path, "tools/pkg/a.py", []) == "tools"
    assert pyroots.owned_hint(tmp_path, "a/b/c/x.py", []) == "a/b"
    assert pyroots.owned_hint(tmp_path, "tools/a.py", []) is None
    assert pyroots.owned_hint(tmp_path, "a.py", []) is None
    (tmp_path / "src").mkdir()
    assert pyroots.owned_hint(tmp_path, "src/pkg/a.py", []) is None
    assert pyroots.owned_hint(tmp_path, "tools/pkg/a.py", ["tools"]) is None
    assert pyroots.owned_hint(tmp_path, "pkg/sub/a.py", [], {"pkg/__init__.py", "pkg/sub/__init__.py"}) is None
    assert pyroots.owned_hint(tmp_path, "my-tools/pkg/a.py", []) is None
    assert pyroots.owned_hint(tmp_path, "tools/pkg/notes.md", []) is None


def test_owned_hint_reads_existing_imports(tmp_path):
    mk(tmp_path, "tools/pkg/a.py", "def broken(:\n")
    assert pyroots.owned_hint(tmp_path, "tools/pkg/a.py", []) == "tools"
    tools_pkg(tmp_path)
    mk(tmp_path, "tools/pkg/a.py", "import os\nfrom pkg import b\n")
    assert pyroots.owned_hint(tmp_path, "tools/pkg/a.py", []) == "tools"
    mk(tmp_path, "tools/pkg/a.py", "import json\nfrom tools.pkg import b\nfrom . import b as c\n")
    assert pyroots.owned_hint(tmp_path, "tools/pkg/a.py", []) is None


# ---- resolve_related maps source paths to tests for --fast ----
def py_project(tmp_path, src, test):
    (tmp_path / "pyproject.toml").write_text("[project]\nname='t'\n", encoding="utf-8")
    mk(tmp_path, src, "x = 1\n")
    if test is not None:
        mk(tmp_path, test, "def test_ok():\n    assert True\n")


@pytest.mark.parametrize("src, test", [("src/foo.py", "tests/test_foo.py"), ("src/my module.py", "tests/test_my module.py")])
def test_related_name_convention_py(tmp_path, src, test):
    py_project(tmp_path, src, test)
    assert testcmd.resolve_related(str(tmp_path), src) == [test]


def test_related_missing_raises_and_fast_fails_loud(tmp_path):
    py_project(tmp_path, "src/missing.py", None)
    with pytest.raises(FileNotFoundError, match=r"no tests found for src/missing\.py"):
        testcmd.resolve_related(str(tmp_path), "src/missing.py")
    cp = run(RUN_TESTS, "--fast", "src/missing.py", cwd=tmp_path)
    assert cp.returncode != 0 and "no tests found" in cp.both


def test_related_template_from_config(tmp_path):
    py_project(tmp_path, "src/foo.py", "spec/unit_foo.py")
    mk(tmp_path, ".superlite/test-cmd.json", json.dumps({"language": "python", "test": "pytest", "related": "spec/unit_{src}.py"}))
    mk(tmp_path, "tests/test_foo.py", "def test_x():\n    pass\n")  # the name-convention file must not win
    assert testcmd.resolve_related(str(tmp_path), "src/foo.py") == ["spec/unit_foo.py"]


@pytest.mark.parametrize("path, want", [(p, True) for p in (
    "Tests/FooTests/BarTests.swift", "src/foo.test.ts", "src/foo.spec.tsx", "__tests__/a.ts", "test/a.go", "Spec/a.rb", "x/foo_spec.rb",
    "x/FooTest.java", "tests/test_a.py", "a/b_test.go")] + [(p, False) for p in ("Sources/App/Foo.swift", "src/foo.ts", "src/foo.py", "src/contest.py")])
def test_is_test_path(path, want):
    assert testcmd.is_test_path(path) is want


def test_expand_fast_paths(tmp_path, monkeypatch):
    paths = ["Sources/App/Foo.swift", "Tests/FooTests/BarTests.swift", "src/foo.ts", "src/foo.test.ts"]
    for rel in paths:
        mk(tmp_path, rel, "x\n")
    monkeypatch.chdir(tmp_path)
    assert run_tests.expand_fast_paths(paths) == paths
    py_project(tmp_path, "src/gone.py", None)
    with pytest.raises(FileNotFoundError):
        run_tests.expand_fast_paths(["src/gone.py"])


def test_expand_fast_paths_maps_with_related_template(tmp_path, monkeypatch):
    py_project(tmp_path, "src/foo.ts", "spec/unit_foo.ts")
    mk(tmp_path, ".superlite/test-cmd.json", json.dumps({"related": "spec/unit_{src}.ts"}))
    monkeypatch.chdir(tmp_path)
    assert run_tests.expand_fast_paths(["src/foo.ts"]) == ["spec/unit_foo.ts"]


def test_expand_fast_paths_non_python_spec_passes_py_source_through(tmp_path, monkeypatch):
    mk(tmp_path, "src/b.py", "x\n")
    mk(tmp_path, ".superlite/test-cmd.json", json.dumps({"language": "go", "test": "make test"}))
    monkeypatch.chdir(tmp_path)
    assert run_tests.expand_fast_paths(["src/b.py"]) == ["src/b.py"]


def test_swift_fast_keeps_only_testing(tmp_path):
    mk(tmp_path, "Tests/CoreTests/LibraryTests.swift", "final class LibraryTests: XCTestCase {\n    func testA() {}\n}\n")
    mk(tmp_path, ".superlite/test-cmd.json", json.dumps({"language": "swift", "test": "xcodebuild test -scheme X",
                                                         "test_file": "xcodebuild test -scheme X {only_testing}"}))
    assert "-only-testing:CoreTests/LibraryTests" in testcmd.resolve(str(tmp_path), ["Tests/CoreTests/LibraryTests.swift"])["command"]


# ---- suite stamps: a green maxapp test stamp of the tree serves as the base (#639, #718, #720) ----
def sgit(repo, *a):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@e", *a], capture_output=True, text=True, check=True).stdout.strip()


def scommit(repo, files, msg="c", delete=()):
    for name, body in files.items():
        mk(repo, name, body)
    for name in delete:
        (repo / name).unlink()
    sgit(repo, "add", "-A")
    sgit(repo, "commit", "-m", msg)
    return sgit(repo, "rev-parse", "HEAD")


def stree(repo, rev="HEAD"):
    return sgit(repo, "rev-parse", rev + "^{tree}")


def stamp(repo, rev="HEAD", platform="macOS", tests="12", tree_id=None, text=None):
    t = stree(repo, rev)
    d = repo / ".git" / "maxapp" / "test"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{t}.{platform}"
    f.write_text(text if text is not None else f"tree={tree_id or t}\nplatform={platform}\ncommit={sgit(repo, 'rev-parse', rev)}\ntests={tests}\n")
    return f


def ios_stamp(repo, only=None, tests="5", rev="HEAD"):
    text = f"tree={stree(repo, rev)}\nplatform=iOS\ncommit={sgit(repo, 'rev-parse', rev)}\ntests={tests}\n"
    if only is not None:
        text += f"only={only}\n"
    return stamp(repo, rev, platform="iOS", text=text)


def srepo(tmp_path, files=None):
    r = tmp_path / "r"
    r.mkdir(parents=True)
    sgit(r, "init", "-q")
    scommit(r, files or {"src/a.py": "1\n", "docs/x.md": "a\n"}, "base")
    return r


def maxapp_project(tmp_path, test_full=None, extra=""):
    body = "package=Pkg\npackage_scheme=Pkg\nplatforms=macOS iOS\n" + extra
    if test_full is not None:
        body += f"test_full={test_full}\n"
    return srepo(tmp_path, {"src/a.py": "1\n", "docs/x.md": "a\n", ".maxapp": body})


def test_maxapp_platforms():
    assert ss.maxapp_platforms("maxapp test") == ["macOS"]
    assert ss.maxapp_platforms("maxapp test --ios") == ["macOS", "iOS"]
    assert ss.maxapp_platforms("/usr/bin/maxapp test") == ["macOS"]
    for cmd in ("maxapp test --only A/B", "xcodebuild test -scheme X", "maxapp test 'unclosed", ""):
        assert ss.maxapp_platforms(cmd) is None


def test_is_not_code():
    assert ss.is_not_code("docs/a/b.md", ["docs/**"])
    assert ss.is_not_code("README.md", ["**/*.md"]) and ss.is_not_code("a/b/README.md", ["**/*.md"])
    assert not ss.is_not_code("Sources/a.swift", ["docs/**", "**/*.md"]) and not ss.is_not_code("a.py", [])


def test_green_base_head_stamped(tmp_path):
    r = srepo(tmp_path)
    f = stamp(r)
    assert ss.green_base(r, "maxapp test", []) == {"commit": sgit(r, "rev-parse", "HEAD"), "tree": stree(r), "tests": 12,
                                                    "platforms": ["macOS"], "stamps": [str(f)], "changed": []}
    assert ss.green_base(r, "pytest", []) is None


def test_stamp_must_name_tree_and_platform(tmp_path):
    r = srepo(tmp_path)
    for kw in ({"tree_id": "deadbeef"}, {"text": ""}, {"tests": "0"}, {"tests": "x"}, {"text": f"tree={stree(r)}\nplatform=iOS\ncommit=x\ntests=3\n"}):
        stamp(r, **kw)
        assert ss.green_base(r, "maxapp test", []) is None, kw


@pytest.mark.parametrize("change", ["dirty", "untracked", "deleted"])
def test_code_change_is_no_hit(tmp_path, change):
    r = srepo(tmp_path)
    stamp(r)
    if change == "dirty":
        (r / "src/a.py").write_text("2\n")
    elif change == "untracked":
        (r / "src/new.py").write_text("x\n")
    else:
        scommit(r, {}, delete=["src/a.py"])
    assert ss.green_base(r, "maxapp test", ["docs/**"]) is None


def test_docs_commit_after_stamp_hits_only_with_globs(tmp_path):
    r = srepo(tmp_path)
    parent = sgit(r, "rev-parse", "HEAD")
    stamp(r)
    scommit(r, {"docs/x.md": "b\n"})
    out = ss.green_base(r, "maxapp test", ["docs/**"])
    assert out["commit"] == parent and out["changed"] == ["docs/x.md"]
    assert ss.green_base(r, "maxapp test", []) is None


def test_ios_needs_both_whole_platform_stamps(tmp_path):
    r = srepo(tmp_path)
    f = stamp(r)
    assert ss.green_base(r, "maxapp test --ios", []) is None
    for only in ("App/SuiteA,App/SuiteB", ""):
        ios_stamp(r, only=only)
        assert ss.green_base(r, "maxapp test --ios", []) is None
    out = ss.green_base(r, "maxapp test", [])
    assert out["tests"] == 12 and out["platforms"] == ["macOS"] and out["stamps"] == [str(f)]
    stamp(r, platform="iOS", tests="5")
    out = ss.green_base(r, "maxapp test --ios", [])
    assert out["tests"] == 17 and out["platforms"] == ["macOS", "iOS"] and len(out["stamps"]) == 2


def test_ios_only_stamp_on_ancestor_is_no_hit(tmp_path):
    r = srepo(tmp_path)
    stamp(r)
    ios_stamp(r, only="App/SuiteA,App/SuiteB")
    scommit(r, {"docs/x.md": "b\n"}, "docs")
    assert ss.green_base(r, "maxapp test --ios", ["docs/**"]) is None


def test_read_stamp_whole_flag_and_suites(tmp_path):
    r = maxapp_project(tmp_path, "macOS iOS=A/B,C/D")
    f = ios_stamp(r, only="C/D,A/B")
    assert ss._read_stamp(f, stree(r), "iOS") == 5 and ss._read_stamp(f, stree(r), "iOS", whole=True) is None
    assert ss._read_stamp(f, stree(r), "iOS", suites=frozenset({"A/B", "C/D"})) == 5
    assert ss._read_stamp(f, stree(r), "iOS", suites=frozenset({"A/B"})) is None
    g = ios_stamp(r)
    assert ss._read_stamp(g, stree(r), "iOS", suites=frozenset({"A/B", "C/D"})) is None and ss._read_stamp(g, stree(r), "iOS") == 5


def test_dot_build_ignored_and_not_a_repo(tmp_path):
    r = srepo(tmp_path)
    stamp(r)
    mk(r, ".build/x", "x\n")
    out = ss.green_base(r, "maxapp test", [])
    assert out is not None and out["changed"] == []
    plain = tmp_path / "plain"
    plain.mkdir()
    assert ss.green_base(plain, "maxapp test", []) is None and ss.sync_change(plain, "a", "b", []) == ("code", [])


def test_sync_change(tmp_path):
    r = srepo(tmp_path)
    t = sgit(r, "rev-parse", "HEAD")
    assert ss.sync_change(r, t, t, []) == ("unchanged", [])
    h1 = scommit(r, {"docs/x.md": "b\n"})
    assert ss.sync_change(r, t, h1, ["docs/**"]) == ("not_code", ["docs/x.md"])
    h2 = scommit(r, {"src/a.py": "2\n"})
    assert ss.sync_change(r, t, h2, ["docs/**"]) == ("code", ["docs/x.md", "src/a.py"])
    assert ss.sync_change(r, t, h1, []) == ("code", ["docs/x.md"])


def test_whole_ios_test_full_needs_the_whole_ios_stamp(tmp_path):
    r = maxapp_project(tmp_path, "lint macOS iOS")
    m = stamp(r)
    assert ss.green_base(r, "maxapp test", []) is None
    ios_stamp(r, only="App/SuiteA")
    assert ss.green_base(r, "maxapp test", []) is None
    f = ios_stamp(r)
    out = ss.green_base(r, "maxapp test", [])
    assert out["tests"] == 17 and out["platforms"] == ["macOS", "iOS"] and out["stamps"] == [str(m), str(f)]


@pytest.mark.parametrize("test_full, only", [("macOS iOS=App/SuiteA,App/SuiteB lint", "App/SuiteA,App/SuiteB"),
                                             ("macOS iOS=App/SuiteA,App/SuiteB", "App/SuiteB,App/SuiteA")])
def test_narrowed_ios_hits_with_the_same_suites(tmp_path, test_full, only):
    r = maxapp_project(tmp_path, test_full)
    stamp(r)
    ios_stamp(r, only=only)
    out = ss.green_base(r, "maxapp test", [])
    assert out["tests"] == 17 and out["platforms"] == ["macOS", "iOS"]


@pytest.mark.parametrize("only", ["-", None, "", "App/SuiteA", "App/SuiteA,App/SuiteB,App/SuiteC"])
def test_narrowed_ios_needs_equal_suites(tmp_path, only):
    r = maxapp_project(tmp_path, "macOS iOS=App/SuiteA,App/SuiteB")
    stamp(r)
    if only != "-":  # "-": no iOS stamp at all
        ios_stamp(r, only=only)
    assert ss.green_base(r, "maxapp test", []) is None


@pytest.mark.parametrize("test_full", [None, "", "macOS", "lint macOS", "macOS lint"])
def test_macos_only_definition_keeps_the_macos_stamp(tmp_path, test_full):
    r = maxapp_project(tmp_path, test_full)
    f = stamp(r)
    out = ss.green_base(r, "maxapp test", [])
    assert out["tests"] == 12 and out["platforms"] == ["macOS"] and out["stamps"] == [str(f)]


@pytest.mark.parametrize("test_full, extra", [(t, "") for t in (
    "iOS", "lint", "macOS iOS=", "macOS iOS=,A/B", "macOS iOS=A/B,", "macOS iOS=A/B,,C/D", "macOS iOS iOS=A/B", "macOS macOS iOS",
    "macOS ios", "macOS watchOS", "'macOS iOS'", '"macOS iOS"')] + [("macOS", "test_full=macOS iOS\n")])
def test_malformed_or_duplicate_definition_is_no_hit(tmp_path, test_full, extra):
    r = maxapp_project(tmp_path, test_full, extra=extra)
    stamp(r)
    ios_stamp(r)
    assert ss.green_base(r, "maxapp test", []) is None


def test_definition_is_read_like_maxapp(tmp_path):
    r = srepo(tmp_path, {"src/a.py": "1\n", ".maxapp": "# test_full=macOS\n\n  test_full =   macOS   iOS=App/SuiteA  \npackage=Pkg\n"})
    stamp(r)
    assert ss.green_base(r, "maxapp test", []) is None
    ios_stamp(r, only="App/SuiteA")
    assert ss.green_base(r, "maxapp test", [])["platforms"] == ["macOS", "iOS"]
    c = srepo(tmp_path / "c", {"src/a.py": "1\n", ".maxapp": "# test_full=macOS iOS\npackage=Pkg\n"})
    f = stamp(c)
    assert ss.green_base(c, "maxapp test", [])["stamps"] == [str(f)]


def test_definition_is_read_at_the_git_top(tmp_path):
    r = maxapp_project(tmp_path, "macOS iOS")
    stamp(r)
    assert ss.green_base(r / "src", "maxapp test", []) is None
    ios_stamp(r)
    assert ss.green_base(r / "src", "maxapp test", [])["tests"] == 17


def test_ancestor_base_needs_the_ios_stamp_too(tmp_path):
    r = maxapp_project(tmp_path, "macOS iOS")
    stamp(r)
    scommit(r, {"docs/x.md": "b\n"}, "docs")
    assert ss.green_base(r, "maxapp test", ["docs/**"]) is None
    ios_stamp(r, rev="HEAD~1")
    out = ss.green_base(r, "maxapp test", ["docs/**"])
    assert out["tests"] == 17 and out["changed"] == ["docs/x.md"]


def test_ios_flag_keeps_the_whole_suite_rule(tmp_path):
    r = maxapp_project(tmp_path, "macOS iOS=App/SuiteA")
    stamp(r)
    ios_stamp(r, only="App/SuiteA")
    assert ss.green_base(r, "maxapp test --ios", []) is None
    ios_stamp(r)
    assert ss.green_base(r, "maxapp test --ios", [])["tests"] == 17


def test_test_full_ios_values(tmp_path):
    assert ss.test_full_ios(maxapp_project(tmp_path / "a", "macOS lint")) is None
    assert ss.test_full_ios(maxapp_project(tmp_path / "b", "macOS iOS")) == frozenset()
    assert ss.test_full_ios(maxapp_project(tmp_path / "c", "macOS iOS=A/B,C/D")) == frozenset({"A/B", "C/D"})
    assert ss.test_full_ios(maxapp_project(tmp_path / "d")) is None
    assert ss.test_full_ios(srepo(tmp_path / "e")) is None
    with pytest.raises(ValueError):
        ss.test_full_ios(maxapp_project(tmp_path / "f", "iOS"))


# ---- suite_time: green full-run times per commit, compared with the base run (#1509, #1554) ----
BASE = {"commit": "5974dc7a1234", "seconds": 700.0}


def trow(commit, seconds=700.0, repo="r", command="c", host="h", tree=None):
    r = {"repo": repo, "command": command, "host": host, "commit": commit, "seconds": seconds}
    return r if tree is None else {**r, "tree": tree}


def test_compare():
    assert suite_time.compare(812.0, BASE) == (
        "run_tests: suite time 812.0 s vs base 700.0 s at 5974dc7 (+16%)",
        "suite time 812.0 s is 16% above the base run's 700.0 s at 5974dc7 (limit 10%); "
        "look for a test that rebuilds an expensive object per test (#1509)",
        {"seconds": 812.0, "base_seconds": 700.0, "base_commit": "5974dc7a1234", "percent": 16})
    assert suite_time.compare(720.0, BASE) == ("run_tests: suite time 720.0 s vs base 700.0 s at 5974dc7 (+3%)", "",
                                               {"seconds": 720.0, "base_seconds": 700.0, "base_commit": "5974dc7a1234", "percent": 3})
    for secs, tail, pct in ((770.0, "(+10%)", 10), (650.0, "(-7%)", -7), (700.0, "(+0%)", 0)):
        line, warning, data = suite_time.compare(secs, BASE)
        assert line.endswith(tail) and warning == "" and data["percent"] == pct


@pytest.mark.parametrize("base", [None, {"commit": "abc", "seconds": 0.0}, {"commit": "abc", "seconds": 1e-320}] +
                         [{"commit": "abc", "seconds": bad} for bad in ("fast", [700.0], {"s": 1}, float("nan"), float("inf"), 10**400)])
def test_compare_without_usable_base(base):
    assert suite_time.compare(812.0, base) == (
        "run_tests: suite time 812.0 s, no base run recorded at or before the base commit", "",
        {"seconds": 812.0, "base_seconds": None, "base_commit": None, "percent": None})


def test_suite_time_load(tmp_path):
    p = tmp_path / "t.jsonl"
    p.write_text('{"a": 1}\nnot json\n[1, 2]\n\n{"b": 2}\n', encoding="utf-8")
    assert suite_time.load(p) == [{"a": 1}, {"b": 2}] and suite_time.load(tmp_path / "none.jsonl") == []


def test_record_keeps_newest_above_slack(tmp_path, monkeypatch):
    monkeypatch.setattr(suite_time, "KEEP", 3)
    p = tmp_path / "t.jsonl"
    for i in range(5):
        suite_time.record(p, {"n": i})
    assert len(p.read_text(encoding="utf-8").splitlines()) == 5
    monkeypatch.setattr(suite_time, "SLACK", 0, raising=False)
    q = tmp_path / "sub" / "t.jsonl"
    for i in range(5):
        suite_time.record(q, {"n": i})
    assert [json.loads(x) for x in q.read_text(encoding="utf-8").splitlines()] == [{"n": 2}, {"n": 3}, {"n": 4}]


def test_record_reports_append_and_never_raises(tmp_path):
    p = tmp_path / "s.jsonl"
    assert suite_time.record(p, trow("a")) is True and len(suite_time.load(p)) == 1
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert suite_time.record(blocker / "sub" / "s.jsonl", trow("a")) is False


def test_base_row():
    rows = [trow("aaa", 1.0), trow("bbb", 2.0), trow("aaa", 3.0)]
    assert suite_time.base_row(rows, ["ccc", "aaa", "bbb"], "r", "c", "h") is rows[2]
    rows = [trow("aaa", 1.0), trow("aaa", 2.0, repo="x"), trow("aaa", 3.0, command="x"), trow("aaa", 4.0, host="x")]
    assert suite_time.base_row(rows, ["aaa"], "r", "c", "h") is rows[0]
    assert suite_time.base_row([trow("aaa", 1.0)], ["bbb"], "r", "c", "h") is None
    assert suite_time.base_row([], ["aaa"], "r", "c", "h") is None


def test_base_row_by_tree():
    a, b = trow("m1", tree="tx"), trow("x2", tree="tm")
    assert suite_time.base_row([a, b], ["m1"], "r", "c", "h", trees={"m1": "tm"}) is a
    x1 = trow("x1", tree="t9")
    got = suite_time.base_row([x1], ["m2", "m1"], "r", "c", "h", trees={"m2": "t8", "m1": "t9"})
    assert got == {**x1, "commit": "m1", "via": "x1"} and x1["commit"] == "x1" and "via" not in x1
    assert suite_time.base_row([x1], ["m2", "m1"], "r", "c", "h") is None
    assert suite_time.base_row([trow("x1", host="other", tree="t9")], ["m1"], "r", "c", "h", trees={"m1": "t9"}) is None


def test_default_path_uses_superlite_home(monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", "/h")
    assert suite_time.default_path() == Path("/h/suite-times.jsonl")


def test_carry(tmp_path, monkeypatch):
    p = tmp_path / "s.jsonl"
    suite_time.record(p, trow("x1", command="c", seconds=700.0, tree="t9"))
    suite_time.record(p, trow("x1", command="c -- -x", seconds=650.0, tree="t9"))
    got = suite_time.carry(p, "x1", "t9", "b1", "t7", "r", "h")
    assert sorted((r["command"], r["seconds"]) for r in got) == [("c", 700.0), ("c -- -x", 650.0)]
    assert all(r["commit"] == "b1" and r["tree"] == "t7" and r["from"] == "x1" and r["at"] for r in got)
    assert len(suite_time.load(p)) == 4
    q = tmp_path / "q.jsonl"
    suite_time.record(q, trow("x1", host="other", tree="t9"))
    before = q.read_text()
    assert suite_time.carry(q, "x1", "t9", "b1", "t7", "r", "h") == [] and q.read_text() == before
    monkeypatch.setattr(suite_time, "record", lambda path, r: False)
    assert suite_time.carry(p, "x1", "t9", "b1", "t7", "r", "h") == []


TDROP = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "SUPERLITE_STATE_DIR")
BUMP = 'sed -i.bak "s/1.5.7/$1/" package.json && rm package.json.bak\n'


def tclean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in TDROP and not k.startswith("SUPERLITE_FLEET_")}
    env.update(PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", **extra)
    return env


def tgit(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                          capture_output=True, text=True, env=tclean_env()).stdout.strip()


def time_repo(tmp_path):
    root = tmp_path.resolve() / "repo"
    mk(root, "tests/test_a.py", "def test_a():\n    assert True\n")
    mk(root, ".gitignore", ".superlite/\n__pycache__/\n.pytest_cache/\n")
    tgit(root, "init", "-q", "-b", "main")
    tgit(root, "add", "-A")
    tgit(root, "commit", "-q", "-m", "init")
    return root, tmp_path.resolve() / "home"


def rt_home(root, home, *args):
    return subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, *args], cwd=root, capture_output=True, text=True,
                          env=tclean_env(SUPERLITE_HOME=str(home)), timeout=120)


def rows_of(home):
    return suite_time.load(home / "suite-times.jsonl")


def test_full_run_row_has_tree(tmp_path):
    root, home = time_repo(tmp_path)
    cp = rt_home(root, home, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    (r,) = rows_of(home)
    assert r["tree"] == tgit(root, "rev-parse", "HEAD^{tree}")


def bump_repo(tmp_path, monkeypatch, script):
    root, home = time_repo(tmp_path)
    mk(root, "scripts/bump-version.sh", script)
    mk(root, "package.json", '{"version": "1.5.7"}\n')
    mk(root, ".version-bump.json", json.dumps({"files": [{"path": "package.json", "field": "version"}]}))
    mk(root, "src.txt", "a\n")
    tgit(root, "add", "-A")
    tgit(root, "commit", "-q", "-m", "scripts")
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    for k in TDROP:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(bsh, "_layers", lambda wt: [])
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"), ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(k, v)
    return root, home


def do_bump(root, capsys, monkeypatch):
    monkeypatch.setattr(bsh, "_set", lambda *a, **k: None)
    rc = bsh._bump(type("A", (), {"version": "1.5.8"})(), {"batch": {"id": "B1"}, "wt": str(root), "root": str(root)})
    return rc, capsys.readouterr().out


def test_bump_carries_row(tmp_path, monkeypatch, capsys):
    root, home = bump_repo(tmp_path, monkeypatch, BUMP)
    assert rt_home(root, home, "--full").returncode == 0
    pre = tgit(root, "rev-parse", "HEAD")
    rc, out = do_bump(root, capsys, monkeypatch)
    assert rc == 0 and out.strip().endswith(f"; suite time row carried from {pre[:7]}"), out
    last = rows_of(home)[-1]
    assert last["commit"] == tgit(root, "rev-parse", "HEAD") and last["tree"] == tgit(root, "rev-parse", "HEAD^{tree}") and last["from"] == pre


def test_bump_no_row_no_carry(tmp_path, monkeypatch, capsys):
    root, home = bump_repo(tmp_path, monkeypatch, BUMP)
    rc, out = do_bump(root, capsys, monkeypatch)
    assert rc == 0 and "carried" not in out and rows_of(home) == []


def test_bump_touching_source_no_carry(tmp_path, monkeypatch, capsys):
    root, home = bump_repo(tmp_path, monkeypatch, BUMP + 'echo b >> src.txt\n')
    assert rt_home(root, home, "--full").returncode == 0
    n = len(rows_of(home))
    rc, out = do_bump(root, capsys, monkeypatch)
    assert rc == 0 and "carried" not in out and len(rows_of(home)) == n


def test_squash_end_to_end(tmp_path, monkeypatch, capsys):
    root, home = bump_repo(tmp_path, monkeypatch, BUMP)
    tgit(root, "switch", "-q", "-c", "feat")
    assert rt_home(root, home, "--full").returncode == 0
    rc, out = do_bump(root, capsys, monkeypatch)
    assert rc == 0, out
    sq = tgit(root, "commit-tree", tgit(root, "rev-parse", "HEAD^{tree}"), "-p", tgit(root, "rev-parse", "main"), "-m", "squash")
    tgit(root, "update-ref", "refs/heads/main", sq)
    wt = tmp_path.resolve() / "wt"
    tgit(root, "worktree", "add", "-q", "-b", "next", str(wt), sq)
    cp = rt_home(wt, home, "--full")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "vs base" in cp.stderr and f"at {sq[:7]}" in cp.stderr


def test_second_bump_carries_nothing_and_reads_no_head(tmp_path, monkeypatch):
    root, home = bump_repo(tmp_path, monkeypatch, BUMP)
    tgit(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    monkeypatch.setattr(bsh, "_set", lambda *a, **k: None)
    spawned = []
    real = bsh._head_tree
    monkeypatch.setattr(bsh, "_head_tree", lambda wt: spawned.append(wt) or real(wt))
    ctx = {"batch": {"id": "B1"}, "wt": str(root), "root": str(root), "pre": []}
    assert bsh._second_bump(ctx, "main") is None
    assert ctx["batch"]["version"] == "1.5.8" and spawned == [] and rows_of(home) == []


# ---- run_tests is language-agnostic: test-cmd.json, markers, JUnit and exit-code fallbacks, no command ----
VITEST_JUNIT = """<?xml version="1.0" encoding="UTF-8" ?>
<testsuites name="vitest tests" tests="3" failures="1" errors="0" time="0.5">
  <testsuite name="tests/slug.test.ts" tests="2" failures="0" errors="0" skipped="0" time="0.1">
    <testcase classname="tests/slug.test.ts" name="slugify &gt; lowercases" time="0.01"></testcase>
    <testcase classname="tests/slug.test.ts" name="slugify &gt; strips marks" time="0.01"></testcase>
  </testsuite>
  <testsuite name="tests/feed.test.ts" tests="1" failures="1" errors="0" skipped="0" time="0.1">
    <testcase classname="tests/feed.test.ts" name="feed &gt; builds rss" time="0.02">
      <failure message="expected 1 to be 2" type="AssertionError">AssertionError: expected 1 to be 2</failure>
    </testcase>
  </testsuite>
</testsuites>
"""
RUNNER = """import shutil, sys
sys.stdout.write("running\\n")
shutil.copy("sample-junit.xml", sys.argv[1])
sys.exit(1)
"""
GO_RUNNER = """import sys
print("=== RUN   TestSlug")
print("--- FAIL: TestSlug (0.00s)")
print("    slug_test.go:12: got a want b")
print("FAIL")
print("FAIL\\texample.com/m\\t0.003s")
sys.exit(1)
"""
PASS_CMD = f'{sys.executable} -c "print(\'1 passed\')"'
SWIFT_DICT = {"language": "swift", "test": "swift test --xunit-output {junit}",
              "test_file": "swift test --xunit-output {junit} --filter {names}", "junit": "{junit}", "setup": ""}


def config(tmp_path, **kw):
    mk(tmp_path, ".superlite/test-cmd.json", json.dumps(kw))


def summary(tmp_path):
    return json.loads((tmp_path / ".superlite" / "test-summary.json").read_text(encoding="utf-8"))


def resolved(tmp_path, *fast):
    cp = run(TESTCMD, "--root", tmp_path, *(["--fast", *fast] if fast else []))
    assert cp.returncode == 0, cp.both
    return json.loads(cp.out)


def rt(tmp_path, *args):
    return run(RUN_TESTS, *args, cwd=tmp_path)


def test_marker_detection_table(tmp_path):
    def case(name, files):
        d = tmp_path / name
        for fn, body in files.items():
            mk(d, fn, body)
        return resolved(d)
    vi = case("vitest", {"package.json": json.dumps({"scripts": {"test": "vitest run"}, "devDependencies": {"vitest": "^1", "typescript": "^5"}})})
    assert vi["language"] == "typescript" and "--reporter=junit" in vi["command"] and "{junit}" in vi["command"] and vi["junit"] == "{junit}"
    jest = case("jest", {"package.json": json.dumps({"scripts": {"test": "jest"}, "devDependencies": {"jest": "^29", "jest-junit": "^16"}})})
    assert "jest-junit" in jest["command"] and jest["env"]["JEST_JUNIT_OUTPUT_FILE"] == "{junit}"
    plain = case("plainnode", {"package.json": json.dumps({"scripts": {"test": "node --test"}})})
    assert plain["command"] == "npm test" and plain["junit"] == "" and plain["language"] == "javascript"
    assert case("gomod", {"go.mod": "module m\n"})["command"] == "go test ./..."
    assert case("cargo", {"Cargo.toml": "[package]\n"})["command"] == "cargo test"
    assert case("dotnet", {"App.csproj": "<Project/>"})["command"] == "dotnet test"
    py = case("py", {"pyproject.toml": "[project]\n"})
    assert py["python"] is True and py["default_command"] is True


def test_fast_uses_test_file_and_full_uses_test(tmp_path):
    mk(tmp_path, "go.mod", "module m\n")
    assert resolved(tmp_path)["command"] == "go test ./..."
    assert resolved(tmp_path, "./slug", "./feed")["command"] == "go test ./slug ./feed"
    config(tmp_path, language="rust", test="make check", test_file="make check ARGS={files}", junit="", setup="")
    assert resolved(tmp_path)["command"] == "make check"
    assert resolved(tmp_path, "a", "b")["command"] == "make check ARGS=a b"
    assert resolved(tmp_path)["source"] == "test-cmd.json"  # wins over marker files


def test_no_test_command_exits_2_with_a_clear_summary(tmp_path):
    cp = rt(tmp_path, "--full")
    assert cp.returncode == 2 and cp.out.strip() == "0 0 0 0.0" and "no test command found" in cp.err
    s = summary(tmp_path)
    assert set(s) == {"passed", "failed", "skipped", "seconds", "mode", "failures", "skipped_tests", "files", "error", "started", "run_id"}
    assert s["failed"] == 1 and "no test command found" in s["failures"][0] and "no test command found" in s["error"]


def test_junit_from_a_node_runner_keeps_the_summary_shape(tmp_path):
    mk(tmp_path, "sample-junit.xml", VITEST_JUNIT)
    mk(tmp_path, "runner.py", RUNNER)
    config(tmp_path, language="typescript", test=f"{sys.executable} runner.py {{junit}}", test_file=f"{sys.executable} runner.py {{junit}}",
           junit="{junit}", setup="")
    cp = rt(tmp_path, "--full")
    assert cp.returncode == 1 and cp.out.strip().split()[:3] == ["2", "1", "0"], cp.both
    s = summary(tmp_path)
    assert set(s) == {"passed", "failed", "skipped", "seconds", "mode", "failures", "skipped_tests", "files", "started", "output", "run_id"}
    assert (s["passed"], s["failed"], s["mode"]) == (2, 1, "full")
    assert s["failures"] == ["tests/feed.test.ts::feed > builds rss: expected 1 to be 2"]
    inc = (tmp_path / ".superlite" / "incidents.jsonl").read_text(encoding="utf-8")
    assert "feed.test.ts" in inc and "verified" in inc


def test_exit_code_fallback_for_a_runner_without_junit(tmp_path):
    mk(tmp_path, "go.mod", "module m\n")
    mk(tmp_path, "runner.py", GO_RUNNER)
    config(tmp_path, language="go", test=f"{sys.executable} runner.py", test_file=f"{sys.executable} runner.py {{files}}", junit="", setup="")
    cp = rt(tmp_path, "--fast", "./slug")
    assert cp.returncode == 1, cp.both
    s = summary(tmp_path)
    assert s["mode"] == "fast" and s["failed"] >= 1 and s["failures"] == ["-::TestSlug: failed"]
    assert "--- FAIL: TestSlug" in (tmp_path / ".superlite" / "test-output.log").read_text(encoding="utf-8")


def test_exit_code_zero_without_junit_is_green(tmp_path):
    config(tmp_path, language="rust", test=PASS_CMD, test_file="", junit="", setup="")
    cp = rt(tmp_path)
    assert cp.returncode == 0 and summary(tmp_path)["failed"] == 0 and summary(tmp_path)["passed"] >= 1


def test_non_python_project_never_asks_for_pytest(tmp_path, monkeypatch, capsys):
    mk(tmp_path, "go.mod", "module m\n")
    config(tmp_path, language="go", test=PASS_CMD, test_file="", junit="", setup="")

    def boom(*a, **k):
        raise AssertionError("pytest was asked for")
    monkeypatch.setattr(_pyrun, "pytest_cmd", boom)
    monkeypatch.chdir(tmp_path)
    assert run_tests.main(["--full"]) == 0
    cap = capsys.readouterr()
    shown = [ln for ln in (cap.out + cap.err).splitlines() if "output" not in ln]  # the kept-output path carries the tmp dir's test name
    assert "pytest" not in "\n".join(shown)


def test_background_and_wait_work_for_a_non_python_runner(tmp_path):
    config(tmp_path, language="go", test=PASS_CMD, test_file="", junit="", setup="")
    cp = rt(tmp_path, "--background")
    assert cp.returncode == 0 and cp.out.startswith("summary:")
    w = rt(tmp_path, "--wait", "--timeout", "60")
    assert w.returncode == 0 and json.loads(w.out)["failed"] == 0, w.both


def test_setup_runs_once(tmp_path):
    config(tmp_path, language="go", test=PASS_CMD, test_file="", junit="", setup=f'{sys.executable} -c "open(\'setup.ran\', \'a\').write(\'x\')"')
    rt(tmp_path)
    rt(tmp_path)
    assert (tmp_path / "setup.ran").read_text(encoding="utf-8") == "x"


def test_python_project_still_uses_pytest(tmp_path):
    mk(tmp_path, "pyproject.toml", "[project]\nname='x'\n")
    mk(tmp_path, "test_a.py", "def test_a():\n    assert 1 == 1\n")
    cp = rt(tmp_path, "--full")
    assert cp.returncode == 0 and cp.out.strip().startswith("1 0 0"), cp.both


def repo_with_worktree(tmp_path):
    main = tmp_path / "main"
    mk(main, "go.mod", "module m\n")
    tgit(main, "init", "-q")
    tgit(main, "add", "go.mod")
    tgit(main, "commit", "-qm", "init")
    wt = tmp_path / "wt"
    tgit(main, "worktree", "add", "-q", str(wt), "-b", "side")
    return main, wt


def test_swift_package_detected_and_names_filter(tmp_path):
    mk(tmp_path, "Package.swift", "// swift-tools-version:5.9\n")
    assert testcmd.detect(tmp_path) == SWIFT_DICT
    r = resolved(tmp_path)
    assert r["language"] == "swift" and r["command"] == "swift test --xunit-output {junit}" and r["junit"] == "{junit}"
    assert resolved(tmp_path, "Tests/A/FooTests.swift")["command"] == "swift test --xunit-output {junit} --filter FooTests"
    assert testcmd.names_filter(["Tests/PixKitTests/NotificationModelTests.swift", "Tests/X/PushPayloadTests.swift"]) == "NotificationModelTests|PushPayloadTests"


def test_worktree_falls_back_to_main_checkout_config(tmp_path):
    main, wt = repo_with_worktree(tmp_path)
    assert testcmd.main_checkout_config(main) is None and testcmd.main_checkout_config(wt) is None
    assert testcmd.main_checkout_config(tmp_path / "nowhere") is None
    assert resolved(wt)["source"] == "markers" and resolved(wt)["command"] == "go test ./..."
    config(main, language="x", test="echo x")
    r = resolved(wt)
    assert r["source"] == "test-cmd.json" and r["command"] == "echo x"


def test_green_run_lists_no_names(tmp_path):
    mk(tmp_path, "runner.py", 'print("1) frontend")\nprint("1 passed")\nprint("** TEST SUCCEEDED **")\n')
    config(tmp_path, language="bash", test=f"{sys.executable} runner.py")
    cp = rt(tmp_path, "--full")
    assert cp.returncode == 0 and summary(tmp_path)["failures"] == [], cp.both


def test_rejected_config_warns(tmp_path):
    mk(tmp_path, ".superlite/test-cmd.json", "{")
    mk(tmp_path, "test_x.py", "def test_a():\n    pass\n")
    cp = run(TESTCMD, "--root", tmp_path)
    assert "test-cmd.json ignored" in cp.err and json.loads(cp.out) is not None, cp.both


# ---- testcmd.select_affected picks the tests a change touches (#847) ----
APY = {
    "pyproject.toml": '[project]\nname = "calc"\n\n[tool.pytest.ini_options]\ntestpaths = ["tests"]\n',
    "src/calc/adder.py": "def add(a, b):\n    return a + b\n",
    "src/calc/fmt.py": "def show(x):\n    return str(x)\n",
    "src/calc/orphan.py": "X = 1\n",
    "tests/conftest.py": "",
    "tests/fixtures/sample.txt": "1 2\n",
    "tests/test_adder.py": "from calc.adder import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n",
    "tests/test_report.py": "from calc import fmt\n\n\ndef test_show():\n    assert fmt.show(1) == '1'\n",
    "tests/test_misc.py": "def test_true():\n    assert True\n",
    "bench/test_speed.py": "from calc.adder import add\n\n\ndef test_speed():\n    assert add(0, 0) == 0\n",
}
SWIFT_PKG = {
    "Package.swift": ('// swift-tools-version:5.9\nimport PackageDescription\n\nlet package = Package(\n    name: "Calc",\n'
                      '    targets: [\n        .target(name: "Calc"),\n        .testTarget(name: "CalcTests", dependencies: ["Calc"]),\n'
                      '        .target(name: "Fmt"),\n        .testTarget(name: "FmtTests", dependencies: ["Fmt"]),\n    ]\n)\n'),
    "Sources/Calc/Adder.swift": "public func add(_ a: Int, _ b: Int) -> Int { a + b }\n",
    "Sources/Calc/Parser.swift": "public struct Parser { public init() {} }\n",
    "Sources/Fmt/Pretty.swift": "public func pretty(_ x: Int) -> String { String(x) }\n",
    "Tests/CalcTests/AdderTests.swift": ("import XCTest\n@testable import Calc\n\nfinal class AdderTests: XCTestCase {\n"
                                         "    func testAdd() { XCTAssertEqual(add(1, 2), 3) }\n}\n"),
    "Tests/CalcTests/ParserTests.swift": ("import XCTest\n@testable import Calc\n\nfinal class ParserTests: XCTestCase {\n"
                                          "    func testInit() { _ = Parser() }\n}\n"),
    "Tests/FmtTests/PrettyTests.swift": ("import XCTest\n@testable import Fmt\n\nfinal class PrettyTests: XCTestCase {\n"
                                         "    func testPretty() { XCTAssertEqual(pretty(1), \"1\") }\n}\n"),
}
SWIFT_CFG = {"language": "swift", "test": "swift test"}


def affected_repo(tmp_path, files, cfg=None):
    root = tmp_path / "repo"
    for rel, text in files.items():
        mk(root, rel, text)
    if cfg is not None:
        mk(root, ".superlite/test-cmd.json", json.dumps(cfg))
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, env=env)
    return str(root)


def sel(root, *changed):
    return testcmd.select_affected(root, list(changed))


def picked(selected, reasons, untested=()):
    return {"full": False, "selected": selected, "reasons": reasons, "untested": list(untested)}


def full_by(p):
    return {"full": True, "trigger": p, "selected": [], "reasons": {}, "untested": []}


def test_select_affected_python(tmp_path):
    root = affected_repo(tmp_path, {**APY, "README.md": "# calc\n"})
    assert sel(root, "tests/test_misc.py") == picked(["tests/test_misc.py"], {"tests/test_misc.py": "changed"})
    assert sel(root, "tests/test_gone.py") == picked([], {})
    assert sel(root, "src/calc/adder.py") == picked(["tests/test_adder.py"], {"tests/test_adder.py": "name"})
    r = sel(root, "src/calc/fmt.py")
    assert r["selected"] == ["tests/test_report.py"] and r["reasons"] == {"tests/test_report.py": "mention"}
    r = sel(root, "src/calc/orphan.py", "README.md", "tests/test_misc.py", "src/calc/orphan.py")
    assert r["selected"] == ["tests/test_misc.py"] and r["untested"] == ["src/calc/orphan.py", "README.md"]
    for p in ("tests/conftest.py", "pyproject.toml", "tests/fixtures/sample.txt", "uv.lock", "Package.swift"):
        assert sel(root, "src/calc/adder.py", p) == full_by(p), p
    assert sel(root, "src/calc/gone.py") == picked([], {})
    assert sel(root, "./tests/test_misc.py")["selected"] == ["tests/test_misc.py"]
    assert sel(root, "./.superlite/test-cmd.json")["trigger"] == ".superlite/test-cmd.json"
    (Path(root) / "src/calc/adder.py").unlink()
    assert sel(root, "src/calc/adder.py")["selected"] == ["tests/test_adder.py"]


def test_select_affected_related_template(tmp_path):
    root = affected_repo(tmp_path, {**APY, "tests/test_orphan_extra.py": "def test_x():\n    pass\n"}, cfg={"related": "tests/test_{src}_extra.py"})
    assert sel(root, "src/calc/orphan.py") == picked(["tests/test_orphan_extra.py"], {"tests/test_orphan_extra.py": "related"})


def test_the_test_command_and_its_config_select_everything(tmp_path):
    root = affected_repo(tmp_path, {**APY, "scripts/run-tests.sh": "pytest -q\n"}, cfg={"language": "python", "test": "bash scripts/run-tests.sh"})
    for p in ("scripts/run-tests.sh", ".superlite/test-cmd.json"):
        assert sel(root, "src/calc/adder.py", p) == full_by(p), p


def test_map_file_adds_tests_and_full_globs(tmp_path):
    root = affected_repo(tmp_path, APY)
    mk(Path(root), ".superlite/test-map.json", json.dumps({"src/calc/orphan.py": ["tests/test_misc.py"], "docs/*.md": ["tests/test_r*.py"],
                                                           "_full": ["config/*.yml"]}))
    assert sel(root, "src/calc/orphan.py", "docs/guide.md") == picked(
        ["tests/test_misc.py", "tests/test_report.py"], {"tests/test_misc.py": "map", "tests/test_report.py": "map"})
    r = sel(root, "config/app.yml")
    assert r["full"] is True and r["trigger"] == "config/app.yml"


def test_pytest_testpaths_reads_each_config(tmp_path):
    mk(tmp_path, "pytest.ini", "[pytest]\ntestpaths = tests\n    more\n")
    assert testcmd.pytest_testpaths(str(tmp_path)) == ["tests", "more"]
    (tmp_path / "pytest.ini").unlink()
    mk(tmp_path, "pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n')
    assert testcmd.pytest_testpaths(str(tmp_path)) == ["tests"]
    mk(tmp_path, "pyproject.toml", "[project]\nname = 'x'\n")
    assert testcmd.pytest_testpaths(str(tmp_path)) == []


def test_select_affected_swift(tmp_path):
    root = affected_repo(tmp_path, {**SWIFT_PKG, "Sources/Tool/Runner.swift": "struct Runner {}\n"}, cfg=SWIFT_CFG)
    assert sel(root, "Sources/Calc/Parser.swift") == picked(
        ["Tests/CalcTests/AdderTests.swift", "Tests/CalcTests/ParserTests.swift"],
        {"Tests/CalcTests/AdderTests.swift": "module", "Tests/CalcTests/ParserTests.swift": "name"})
    r = sel(root, "Tests/FmtTests/PrettyTests.swift")
    assert r["selected"] == ["Tests/FmtTests/PrettyTests.swift"] and r["reasons"] == {"Tests/FmtTests/PrettyTests.swift": "changed"}
    assert sel(root, "Package.swift")["trigger"] == "Package.swift"
    assert sel(root, "Sources/Tool/Runner.swift") == picked([], {}, ["Sources/Tool/Runner.swift"])


def test_changed_test_file_selects_tests_that_mention_it(tmp_path):
    root = affected_repo(tmp_path, {**APY, "tests/test_user.py": "from test_misc import helper\n\n\ndef test_u():\n    pass\n"})
    assert sel(root, "tests/test_misc.py")["reasons"] == {"tests/test_misc.py": "changed", "tests/test_user.py": "mention"}


def test_fixture_project_tests_are_never_selected(tmp_path):
    root = affected_repo(tmp_path, dict(APY, **{"tests/fixtures/proj/tests/test_adder.py": "from calc.adder import add\n\n\ndef test_x():\n    assert False\n"}))
    assert sel(root, "src/calc/adder.py")["selected"] == ["tests/test_adder.py"]


@pytest.mark.parametrize("test_path", ["tests/test_adder.py", "test_adder.py"])
def test_without_testpaths_bench_is_ignored(tmp_path, test_path):
    body = "from calc.adder import add\n"
    root = affected_repo(tmp_path, {"pyproject.toml": '[project]\nname = "calc"\n', "src/calc/adder.py": "def add(a, b):\n    return a + b\n",
                                    test_path: body, "bench/test_speed.py": body})
    assert sel(root, "src/calc/adder.py")["selected"] == [test_path]


# ---- testcmd resolves and proposes the project's non-test checks as `check` (#1299) ----
def pkg_json(root, *names):
    root.mkdir(parents=True, exist_ok=True)
    (root / "package.json").write_text(json.dumps({"scripts": {n: f"echo {n}" for n in names}}), encoding="utf-8")
    return root


def test_resolve_check(tmp_path):
    for cfg, want in (({"test": "npm test", "check": "npm run lint"}, "npm run lint"), ({"test": "npm test"}, ""),
                      ({"language": "python", "test": "pytest", "check": "ruff check ."}, "ruff check .")):
        config(tmp_path, **cfg)
        assert testcmd.resolve(tmp_path)["check"] == want
    (tmp_path / ".superlite" / "test-cmd.json").unlink()
    mk(tmp_path, "pyproject.toml", "[project]\nname='x'\n")
    spec = testcmd.resolve(tmp_path)
    assert spec["command"] is None and spec["check"] == ""


def test_resolve_ignores_non_string_check(tmp_path, capsys):
    config(tmp_path, test="npm test", check=["x"])
    notes = []
    assert testcmd.resolve(tmp_path, notes=notes)["check"] == ""
    assert len(notes) == 1 and '"check"' in notes[0] and capsys.readouterr().err == ""
    config(tmp_path, test="npm test", check=3)
    assert testcmd.resolve(tmp_path)["check"] == "" and testcmd.resolve(tmp_path)["check"] == ""
    assert capsys.readouterr().err.count('"check"') == 1


@pytest.mark.parametrize("names, want", [(("test", "lint", "typecheck", "ci"), "npm run typecheck && npm run lint"), (("lint", "test"), "npm run lint"),
                                         (("ci", "test"), "npm run ci"), (("test",), "")])
def test_propose_check(tmp_path, names, want):
    assert testcmd.propose_check(pkg_json(tmp_path / "t", *names)) == want
    assert testcmd.propose_check(tmp_path) == ""


@pytest.mark.parametrize("body", ["[1]", '"x"', "{", '{"scripts": ["lint"]}', '{"scripts": {"lint": ""}}'])
def test_propose_check_odd_package_json(tmp_path, body):
    mk(tmp_path, "package.json", body)
    assert testcmd.propose_check(tmp_path) == ""


def test_propose_node_config_check_key(tmp_path):
    assert testcmd.propose(pkg_json(tmp_path / "a", "test", "lint"))["config"]["check"] == "npm run lint"
    assert "check" not in testcmd.propose(pkg_json(tmp_path / "b", "test"))["config"]


@pytest.mark.parametrize("source", ["script", "makefile", "maxapp"])
def test_propose_adds_check_on_every_proposal(tmp_path, monkeypatch, source):
    pkg_json(tmp_path, "lint")
    if source == "script":
        mk(tmp_path, "scripts/test.sh", "echo\n")
    elif source == "makefile":
        mk(tmp_path, "Makefile", "test:\n\ttrue\n")
    else:
        monkeypatch.setattr(testcmd, "detect_maxapp", lambda root: {"language": "swift", "test": "maxapp test"})
    assert testcmd.propose(tmp_path)["config"]["check"] == "npm run lint"


def test_write_writes_check(tmp_path):
    pkg_json(tmp_path, "test", "lint")
    cp = run(TESTCMD, "--root", tmp_path, "--write")
    assert cp.returncode == 0, cp.both
    assert json.loads((tmp_path / ".superlite" / "test-cmd.json").read_text(encoding="utf-8"))["check"] == "npm run lint"
    assert testcmd.resolve(tmp_path)["check"] == "npm run lint"


def test_check_only_file_keeps_builtin_pytest_and_check(tmp_path, capsys):
    """F-T1-1: "check" is a side key: a file holding only check keeps the detected runner."""
    mk(tmp_path, "tests/test_a.py", "def test_a():\n    pass\n")
    config(tmp_path, check="ruff check .")
    spec = testcmd.resolve(tmp_path)
    assert spec["python"] is True and spec["check"] == "ruff check ." and "ignored" not in capsys.readouterr().err
    config(tmp_path, check=5)
    notes = []
    assert testcmd.resolve(tmp_path, notes=notes)["check"] == "" and any('"check" must be a command string' in n for n in notes)


# ---- testcmd.parse_output: honest generic counts (#481), xcsift JSON summaries ----
def triple(r):
    return (r["passed"], r["failed"], r["skipped"])


@pytest.mark.parametrize("text, rc, want", [
    (" ❯ packages/a/test/x.test.ts (18 tests | 3 failed) 25ms\n Test Files  1 failed (1)\n      Tests  3 failed | 15 passed (18)", 1, (15, 3, 0)),
    ("      Tests  1 failed | 15 passed | 2 skipped (18)", 1, (15, 1, 2)),
    ("Test Suites: 1 failed, 1 total\nTests:       3 failed, 15 passed, 18 total", 1, (15, 3, 0)),
    ("  12 passing (30ms)\n  2 failing\n  1 pending", 2, (12, 2, 1)),
])
def test_parse_output_summary_lines(text, rc, want):
    r = testcmd.parse_output(text, rc)
    assert triple(r) == want and r["counted"] is True and r["empty"] == ""


def test_parse_output_without_count():
    r = testcmd.parse_output("done", 0)
    assert triple(r) == (0, 0, 0) and r["counted"] is False
    r = testcmd.parse_output("done", 1)
    assert triple(r) == (0, 1, 0) and r["counted"] is False and r["empty"] == ""
    r = testcmd.parse_output("No test files found, exiting with code 0", 0)
    assert triple(r) == (0, 0, 0) and r["names"] == [] and r["counted"] is False
    assert r["empty"] == "No test files found, exiting with code 0"
    r = testcmd.parse_output("✔ Test run with 2 tests in 1 suite passed after 0.1 seconds.", 0)
    assert r["empty"] == "" and r["counted"] is True


GREEN_OBJ = {"summary": {"warnings": 0, "errors": 0, "linker_errors": 0, "test_time": "0.003s", "passed_tests": 2, "failed_tests": 0}, "status": "success"}
RED_OBJ = {"status": "failed", "summary": {"failed_tests": 1, "passed_tests": 1, "errors": 0, "warnings": 0, "linker_errors": 0, "test_time": "0.003s"},
           "failed_tests": [{"message": "XCTAssertEqual failed: (\"1\") is not equal to (\"2\")", "file": "/src/Tests/ArchitectureTests/PipelineConfigTests.swift",
                             "duration": 0.002, "line": 42, "test": "ArchitectureTests.PipelineConfigTests testB"}]}
ZERO_OBJ = {"summary": {"errors": 0, "failed_tests": 0, "linker_errors": 0, "warnings": 0}, "status": "success"}
BUILD_OBJ = {"status": "failed", "errors": [{"file": "/src/App/Foo.swift", "message": "cannot find 'bar' in scope", "line": 10}],
             "summary": {"linker_errors": 0, "failed_tests": 0, "errors": 1, "warnings": 0}}


def dump(obj):
    return json.dumps(obj, indent=2, separators=(",", " : "))


GREEN, RED, ZERO, BUILD = dump(GREEN_OBJ), dump(RED_OBJ), dump(ZERO_OBJ), dump(BUILD_OBJ)
RED_NAME = "ArchitectureTests.PipelineConfigTests testB"
RED_MSG = 'XCTAssertEqual failed: ("1") is not equal to ("2")'
RED_FILE = "/src/Tests/ArchitectureTests/PipelineConfigTests.swift"


def test_xcsift_green_and_red():
    r = testcmd.xcsift_summary(GREEN.splitlines(), 0)
    assert triple(r) == (2, 0, 0) and r["counted"] is True and r["empty"] == "" and r["format"] == "xcsift"
    assert r["names"] == [] and r["sites"] == [] and r["error"] == "" and r["marker"] == ""
    r = testcmd.xcsift_summary(RED.splitlines(), 1)
    assert triple(r) == (1, 1, 0) and r["names"] == [RED_NAME] and r["passed"] == 1
    assert r["reasons"] == {RED_NAME: (RED_MSG, 42)} and r["sites"] == [(RED_FILE, 42, f"{RED_NAME}: {RED_MSG}")]
    r = testcmd.xcsift_summary(["wrapper: building"] + RED.splitlines() + ["wrapper: done in 3 s"], 1)
    assert triple(r) == (1, 1, 0) and r["names"] == [RED_NAME]
    r = testcmd.xcsift_summary((GREEN + "\n" + RED).splitlines(), 1)
    assert triple(r) == (3, 1, 0) and r["names"] == [RED_NAME]


def test_xcsift_zero_build_error_and_odd_objects():
    r = testcmd.xcsift_summary(ZERO.splitlines(), 0)
    assert triple(r) == (0, 0, 0) and r["counted"] is False and r["empty"] == "xcsift summary: 0 passed, 0 failed tests"
    assert testcmd.xcsift_summary(["7 passed in 0.1s"], 0) is None
    assert testcmd.xcsift_summary(['{"summary": {"passed_tests": "5"}}'], 0) is None
    r = testcmd.xcsift_summary(BUILD.splitlines(), 1)
    assert r["failed"] == 1 and r["counted"] is False and r["error"] == "/src/App/Foo.swift:10: cannot find 'bar' in scope"
    assert testcmd.xcsift_summary(BUILD.splitlines(), 0)["failed"] == 1
    obj = {"summary": {"passed_tests": 1, "failed_tests": 0, "skipped_tests": 3}, "status": "success"}
    assert testcmd.xcsift_summary(dump(obj).splitlines(), 0)["skipped"] == 3
    r = testcmd.parse_output("Executed 3 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds\n" + GREEN, 0)
    assert triple(r) == (3, 0, 0) and "format" not in r


def run_cmd_json(tmp_path, test, body=None):
    config(tmp_path, language="bash", test=test)
    if body is not None:
        mk(tmp_path, "out.json", body)
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") or k == "SUPERLITE_HOME"}
    env.update(DISK_FREE)
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, "--full"], cwd=tmp_path, capture_output=True, text=True, env=env)
    return cp, summary(tmp_path)


def test_run_tests_no_count_or_zero_xcsift_stops(tmp_path):
    cp, s = run_cmd_json(tmp_path / "a", "echo done")
    assert cp.returncode == 1 and s["error"].startswith("no tests ran:"), cp.stdout + cp.stderr
    cp, s = run_cmd_json(tmp_path / "b", "cat out.json", ZERO)
    assert cp.returncode == 1, cp.stdout + cp.stderr
    assert s["error"].startswith("no tests ran:") and "runner: xcsift summary: 0 passed, 0 failed tests" in s["error"]
    cp, s = run_cmd_json(tmp_path / "c", "cat out.json", GREEN)
    assert cp.returncode == 0 and s["passed"] == 2, cp.stdout + cp.stderr


# ---- testcmd prints test-cmd.json "cwd" (#950) and the default pytest command (#806) ----
def test_cli_prints_cwd(tmp_path):
    config(tmp_path / "a", language="go", test="go test ./...", cwd="app")
    assert resolved(tmp_path / "a")["cwd"] == "app"
    config(tmp_path / "b", language="go", test="go test ./...")
    assert resolved(tmp_path / "b")["cwd"] == ""
    mk(tmp_path / "c", "pyproject.toml", "[project]\n")
    out = resolved(tmp_path / "c")
    assert out["python"] is True and out["cwd"] == ""
    head = Path(testcmd.__file__).read_text(encoding="utf-8").split('"""', 2)[1]
    assert "`cwd` in (a) is the folder" in head and 'spec["cwd"]' in head


PYTAIL = ["-q", "-rP", "-p", "no:cacheprovider", "-o", "junit_family=xunit1"]


@pytest.fixture
def pyroot(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(tmp_path / "no-user-config.json"))
    r = tmp_path / "proj"
    mk(r, "tests/test_x.py", "def test_x():\n    pass\n")
    mk(r, "pyproject.toml", "[project]\nname = 'p'\n")
    return r


def tc_cli(root, capsys, *extra):
    rc = testcmd.main(["--root", str(root), *extra])
    cap = capsys.readouterr()
    return rc, json.loads(cap.out), cap.err


def runner(monkeypatch, have, uv=None):
    monkeypatch.setattr(_pyrun, "have_pytest", lambda: have)
    if not have:
        monkeypatch.setattr(_pyrun.shutil, "which", lambda name: uv)


def test_python_command(pyroot, monkeypatch):
    runner(monkeypatch, True)
    assert testcmd.python_command(pyroot, []) == [sys.executable, "-m", "pytest", "tests", *PYTAIL, "--junitxml={junit}"]
    cmd = testcmd.python_command(pyroot, ["tests/test_a.py"], marker="slow", junit="/x/j.xml")
    assert cmd == [sys.executable, "-m", "pytest", "tests/test_a.py", "-m", "slow", *PYTAIL, "--junitxml=/x/j.xml"]
    runner(monkeypatch, False, "/x/uv")
    assert testcmd.python_command(pyroot, [])[:9] == ["/x/uv", "run", "--no-project", "--with", "pytest", "python", "-m", "pytest", "tests"]
    runner(monkeypatch, False)
    with pytest.raises(_pyrun.PytestUnavailable):
        testcmd.python_command(pyroot, [])


def test_cli_prints_default_command(pyroot, capsys, monkeypatch):
    runner(monkeypatch, True)
    rc, out, _ = tc_cli(pyroot, capsys)
    assert rc == 0 and out["command"] == shlex.join(testcmd.python_command(pyroot, []))
    assert out["default_command"] is True and out["origin"] == "detection"
    _, out, _ = tc_cli(pyroot, capsys, "--fast", "tests/test_x.py")
    assert "tests/test_x.py" in out["command"] and " tests -q" not in out["command"]
    assert testcmd.resolve(pyroot)["command"] is None


def test_cli_no_runner_keeps_null(pyroot, capsys, monkeypatch):
    runner(monkeypatch, False)
    rc, out, err = tc_cli(pyroot, capsys)
    assert rc == 0 and out["command"] is None and "default_command" not in out and err.startswith("testcmd: pytest is not installed")


def test_cli_configured_command_unchanged(pyroot, capsys, monkeypatch):
    runner(monkeypatch, True)
    config(pyroot, language="python", test="make check")
    _, out, _ = tc_cli(pyroot, capsys)
    assert out["command"] == "make check" and "default_command" not in out


# ---- destination rewrite, platforms and result merge helpers (#598) ----
IOS = "xcodebuild test -scheme A -destination 'platform=iOS Simulator,name=iPhone 16'"


def part(**kw):
    return {"passed": 0, "failed": 0, "skipped": 0, "names": [], "tail": [], "empty": "", "counted": True, "error": "", "marker": "", **kw}


@pytest.mark.parametrize("cmd, dest, want", [
    (IOS, "platform=macOS", "xcodebuild test -scheme A -destination platform=macOS"),
    ("xcodebuild test -scheme A | xcpretty", "platform=iOS Simulator,name=X", "xcodebuild test -scheme A -destination 'platform=iOS Simulator,name=X' | xcpretty"),
    ("swift test", "platform=macOS", None),
    ('xcodebuild test -destination "platform=iOS Simulator,name=X" -scheme A', "platform=macOS", "xcodebuild test -scheme A -destination platform=macOS"),
    ("xcodebuild test -destination platform=macOS -scheme A", "platform=tvOS Simulator,name=T",
     "xcodebuild test -scheme A -destination 'platform=tvOS Simulator,name=T'"),
    ("xcodebuild build -scheme A && xcodebuild test -scheme A", "platform=macOS",
     "xcodebuild build -scheme A -destination platform=macOS && xcodebuild test -scheme A -destination platform=macOS"),
])
def test_with_destination(cmd, dest, want):
    assert testcmd.with_destination(cmd, dest) == want


def test_with_destination_keeps_redirects_whole():
    out = testcmd.with_destination("xcodebuild test -scheme A 2>&1 | xcpretty", "platform=macOS")
    assert out in ("xcodebuild test -scheme A -destination platform=macOS 2>&1 | xcpretty", "xcodebuild test -scheme A 2>&1 -destination platform=macOS | xcpretty")
    assert "2> -destination" not in out and "2>&1" in out
    both = testcmd.with_destination("xcodebuild test -scheme A &> out.log", "platform=macOS")
    assert "&> out.log" in both and both.count("-destination") == 1


def test_destination_and_command_platforms():
    assert testcmd.destination_platform("platform=iOS Simulator,name=iPhone 16") == "iOS"
    assert testcmd.destination_platform("generic/platform=macOS") == "macOS"
    assert testcmd.destination_platform("platform=macOS,variant=Mac Catalyst") == "macCatalyst"
    assert testcmd.destination_platform("id=00008030-ABC") is None
    assert testcmd.command_platforms("swift test") == ["macOS"]
    assert testcmd.command_platforms(IOS) == ["iOS"]
    assert testcmd.command_platforms("npm test") == []


def test_declared_platforms(tmp_path):
    mk(tmp_path, "Package.swift", "let p = Package(name: \"A\", platforms: [.iOS(.v17), .macOS(.v14)])\n")
    mk(tmp_path, "Sub/Inner/Package.swift", "let p = Package(name: \"B\", platforms: [.watchOS(.v10)])\n")
    assert testcmd.declared_platforms(tmp_path) == ["iOS", "macOS", "watchOS"]
    for body in ("let p = Package(name: \"A\")\n", "// platforms: [.tvOS(.v17)]\nlet p = Package(name: \"A\")\n"):
        mk(tmp_path / "x", "Package.swift", body)
        assert testcmd.declared_platforms(tmp_path / "x") == []


def test_merge_parsed():
    ok = part(passed=3, tail=["ok"], marker="** TEST SUCCEEDED **")
    bad = part(passed=2, failed=1, skipped=1, names=["ParserTests/parses()"], tail=["bad"], marker="** TEST FAILED **")
    assert testcmd.merge_parsed([("platform=macOS", ok), ("platform=iOS Simulator,name=X", bad)]) == part(
        passed=5, failed=1, skipped=1, names=["ParserTests/parses()"], tail=["bad"], marker="** TEST FAILED **")
    assert testcmd.merge_parsed([("platform=macOS", part(error="a.swift:3:1: error: x"))])["error"] == "[platform=macOS] a.swift:3:1: error: x"
    got = testcmd.merge_parsed([("a", part(counted=False, empty="no tests ran")), ("b", part(counted=False))])
    assert got["empty"] == "no tests ran" and got["counted"] is False


def test_resolve_carries_destinations(tmp_path, capsys):
    config(tmp_path, language="swift", test="echo hi", destinations=["platform=macOS", "", 3])
    assert testcmd.resolve(tmp_path)["destinations"] == ["platform=macOS"]
    config(tmp_path, language="python", test="pytest")
    assert testcmd.resolve(tmp_path)["destinations"] == []
    config(tmp_path, language="swift", test="echo hi", destinations="platform=macOS")
    assert testcmd.resolve(tmp_path)["destinations"] == []
    assert "must be a list of xcodebuild destination strings" in capsys.readouterr().err


# ---- testcmd.importers maps a source file to the test files that import it (#1589) ----
TS_CFG = {"language": "typescript", "test": "npx vitest run", "test_file": "npx vitest run {files}"}
PY_CFG = {"language": "python", "test": "pytest"}


def iproject(tmp_path, cfg, files):
    mk(tmp_path, ".superlite/test-cmd.json", json.dumps(cfg))
    for name, body in files.items():
        mk(tmp_path, name, body)
    return str(tmp_path)


def test_importers_ts_forms(tmp_path):
    root = iproject(tmp_path / "a", TS_CFG, {"src/cli/args.ts": "export const parseArgs = 1\n", "test/args.test.ts": 'import { parseArgs } from "../src/cli/args";\n'})
    assert testcmd.importers(root, ["src/cli/args.ts"]) == {"src/cli/args.ts": ["test/args.test.ts"]}
    root = iproject(tmp_path / "b", TS_CFG, {"src/cli/index.ts": "export {}\n", "src/lonely.ts": "export {}\n", "src/util.ts": "export {}\n",
                                             "test/cli.test.ts": "import { x } from '../src/cli'\n", "test/util.test.ts": 'import { u } from "../src/util.js"\n'})
    assert testcmd.importers(root, ["src/cli/index.ts", "src/lonely.ts"]) == {"src/cli/index.ts": ["test/cli.test.ts"], "src/lonely.ts": []}
    assert testcmd.importers(root, ["src/util.ts"]) == {"src/util.ts": ["test/util.test.ts"]}
    files = {f"src/{n}.ts": "export {}\n" for n in "abcdef"}
    files["test/forms.test.ts"] = ("export * from '../src/a'\nconst b = require('../src/b')\nconst c = await import(\"../src/c\")\n"
                                   "import {\n  d,\n} from '../src/d'\nimport '../src/e'\nvi.mock('../src/f')\n")
    root = iproject(tmp_path / "c", TS_CFG, files)
    assert testcmd.importers(root, [f"src/{n}.ts" for n in "abcdef"]) == {f"src/{n}.ts": ["test/forms.test.ts"] for n in "abcdef"}
    root = iproject(tmp_path / "d", TS_CFG, {"src/args.ts": "export {}\n", "test/x.test.ts": 'import y from "@scope/args"\nimport z from "args"\n'})
    assert testcmd.importers(root, ["src/args.ts"]) == {"src/args.ts": []}


def test_importers_python_forms(tmp_path):
    root = iproject(tmp_path / "a", PY_CFG, {"pkg/__init__.py": "", "pkg/mod.py": "f = 1\n", "pkg/other.py": "",
                                             "tests/test_a.py": "from pkg.mod import f\n", "tests/test_b.py": "import pkg.mod as m\n",
                                             "tests/test_c.py": "from pkg import mod\n", "tests/test_d.py": "import mod\n",
                                             "tests/test_e.py": "from pkg import other\n"})
    got = testcmd.importers(root, ["pkg/mod.py", "pkg/__init__.py", "pkg/other.py"])
    assert got["pkg/mod.py"] == ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py", "tests/test_d.py"]
    assert got["pkg/__init__.py"] == ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py", "tests/test_e.py"]
    assert got["pkg/other.py"] == ["tests/test_e.py"]
    root = iproject(tmp_path / "b", PY_CFG, {"tests/pkg/__init__.py": "", "tests/pkg/helpers.py": "h = 1\n", "tests/pkg/test_r.py": "from .helpers import h\n"})
    assert testcmd.importers(root, ["tests/pkg/helpers.py"]) == {"tests/pkg/helpers.py": ["tests/pkg/test_r.py"]}


def test_affected_import_and_name_reasons(tmp_path):
    root = iproject(tmp_path / "a", TS_CFG, {"src/cli/index.ts": "export {}\n", "test/cli.test.ts": "import { x } from '../src/cli'\n"})
    assert testcmd.select_affected(root, ["src/cli/index.ts"])["reasons"] == {"test/cli.test.ts": "import"}
    root = iproject(tmp_path / "b", TS_CFG, {"src/cli/args.ts": "export {}\n", "test/args.test.ts": 'import { a } from "../src/cli/args";\n'})
    assert testcmd.select_affected(root, ["src/cli/args.ts"])["reasons"] == {"test/args.test.ts": "name"}


def test_importers_cands_skip_walk_and_query_specifier(tmp_path, monkeypatch):
    root = iproject(tmp_path / "a", TS_CFG, {"src/a.ts": "export {}\n", "test/a.test.ts": "import a from '../src/a?raw'\n"})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert testcmd.importers(root, ["src/a.ts"]) == {"src/a.ts": ["test/a.test.ts"]}

    def boom(_root):
        raise AssertionError("walked")
    monkeypatch.setattr(testcmd, "_tree_files", boom)
    assert testcmd.importers(root, ["src/a.ts"], cands=["test/a.test.ts"]) == {"src/a.ts": ["test/a.test.ts"]}


def test_importers_skip_comments_and_strings(tmp_path):
    body = ("// import '../src/a'\n/* import x from '../src/a'\n   require('../src/a') */\n"
            "const s = \"from '../src/a'\"\nconst t = `import '../src/a'`\nconst u = 'vi.mock(\"../src/a\")'\n"
            "import real from '../src/b'\n")
    root = iproject(tmp_path / "a", TS_CFG, {"src/a.ts": "export {}\n", "src/b.ts": "export {}\n", "test/x.test.ts": body})
    assert testcmd.importers(root, ["src/a.ts", "src/b.ts"]) == {"src/a.ts": [], "src/b.ts": ["test/x.test.ts"]}
    body = "const u = 'http://x'\nimport a from '../src/a' // import '../src/b'\nconst c = require('../src/c')\n"
    root = iproject(tmp_path / "b", TS_CFG, {"src/a.ts": "", "src/b.ts": "", "src/c.ts": "", "test/x.test.ts": body})
    assert testcmd.importers(root, ["src/a.ts", "src/b.ts", "src/c.ts"]) == {"src/a.ts": ["test/x.test.ts"], "src/b.ts": [], "src/c.ts": ["test/x.test.ts"]}
    body = 'DOC = """\nfrom pkg import mod\nimport pkg.mod\n"""\nS = \'\'\'\nimport pkg.mod\n\'\'\'\n# import pkg.mod\nimport pkg.other  # import pkg.mod\n'
    root = iproject(tmp_path / "c", PY_CFG, {"pkg/__init__.py": "", "pkg/mod.py": "", "pkg/other.py": "", "tests/test_s.py": body})
    assert testcmd.importers(root, ["pkg/mod.py", "pkg/other.py"]) == {"pkg/mod.py": [], "pkg/other.py": ["tests/test_s.py"]}


def test_ts_helper_under_test_dir_is_a_source(tmp_path, monkeypatch):
    root = iproject(tmp_path, TS_CFG, {"test/helpers.ts": "export const h = 1\n", "test/a.test.ts": "import { h } from './helpers'\n",
                                       "src/__tests__/b.ts": "export {}\n", "spec/c_spec.ts": "export {}\n", "test/d.spec.tsx": "export {}\n"})
    assert testcmd.test_files(root) == ["spec/c_spec.ts", "src/__tests__/b.ts", "test/a.test.ts", "test/d.spec.tsx"]
    assert testcmd.importers(root, ["test/helpers.ts"]) == {"test/helpers.ts": ["test/a.test.ts"]}
    got = testcmd.select_affected(root, ["test/helpers.ts"])
    assert got["selected"] == ["test/a.test.ts"] and got["untested"] == []
    monkeypatch.chdir(root)
    assert run_tests.expand_fast_paths(["test/helpers.ts"]) == ["test/a.test.ts"]
    assert run_tests.expand_fast_paths(["test/a.test.ts"]) == ["test/a.test.ts"]


def test_build_precedence_needs_a_failed_marker():
    cause = testcmd.no_count_cause
    assert cause(1, {"marker": "** BUILD SUCCEEDED **"}, "** BUILD SUCCEEDED **\nNo test files found\n")[0] == "filter matched no test"
    assert cause(1, {"marker": "** TEST FAILED **"}, "** TEST FAILED **\nNo test files found\n")[0] == "filter matched no test"
    assert cause(1, {"marker": "** BUILD FAILED **"}, "** BUILD FAILED **\nNo test files found\n")[0] == "build failed before the tests"
    assert cause(1, {"marker": "** BUILD FAILED **"}, "No test files found\n")[0] == "build failed before the tests"


def test_js_test_dir_rules(tmp_path, monkeypatch):
    for i, cmd in enumerate(("npx mocha", "node --test")):
        root = iproject(tmp_path / f"r{i}", {"language": "javascript", "test": cmd, "test_file": cmd + " {files}"},
                        {"test/util.js": "exports.u = 1\n", "test/a.test.js": "require('./util')\n", "src/m.js": "exports.m = 1\n"})
        assert testcmd.test_files(root) == ["test/a.test.js", "test/util.js"]
        assert testcmd.select_affected(root, ["test/util.js"])["reasons"]["test/util.js"] == "changed"
    root = iproject(tmp_path / "v", {"language": "typescript", "test": "npm test", "test_file": "npm test -- {files}"},
                    {"package.json": json.dumps({"scripts": {"test": "vitest run"}, "devDependencies": {"vitest": "1"}}),
                     "test/helpers.ts": "export {}\n", "test/a.test.ts": "import './helpers'\n"})
    assert testcmd.test_files(root) == ["test/a.test.ts"]
    for i, (script, deps, want) in enumerate((("vitest run", {"vitest": "1"}, True), ("bun test", {}, True), ("mocha", {"mocha": "1", "jest": "1"}, False))):
        base = tmp_path / f"c{i}"
        monkeypatch.setenv("HOME", str(base / "home"))
        monkeypatch.setenv("USERPROFILE", str(base / "home"))
        mk(base, "proj/package.json", json.dumps({"scripts": {"test": script}, "devDependencies": deps}))
        mk(base, "proj/test/helpers.js", "exports.h = 1\n")
        assert testcmd._js_name_rule(str(base / "proj")) is want, script


# ---- a .maxapp project resolves to `maxapp test`; the not_code setting (#627) ----
SUITE = "final class FooTests: XCTestCase {\n  func testA() {}\n}\n"


def fake_maxapp(tmp_path, monkeypatch):
    fake_bin(tmp_path, "exit 0", "maxapp")
    monkeypatch.setenv("PATH", str(tmp_path / "bin") + os.pathsep + os.environ.get("PATH", ""))


def maxapp_app(tmp_path, maxapp="# c\n\npackage=App\npackage_scheme=App\n"):
    root = tmp_path / "app"
    mk(root, "Tests/CoreTests/FooTests.swift", SUITE)
    mk(root, "Package.swift", "// swift\n")
    if maxapp is not None:
        mk(root, ".maxapp", maxapp)
    return root


def test_maxapp_detect_needs_keys_and_path(tmp_path, monkeypatch):
    root = maxapp_app(tmp_path, maxapp="package=App\n")
    fake_maxapp(tmp_path, monkeypatch)
    assert testcmd.resolve(root)["command"].startswith("swift test")
    root = maxapp_app(tmp_path / "b")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert testcmd.resolve(root)["command"].startswith("swift test")
    fake_maxapp(tmp_path, monkeypatch)
    spec = testcmd.resolve(root)
    assert spec["command"] == "maxapp test" and spec["language"] == "swift" and spec["not_code"] == [] and spec["origin"] == ".maxapp"
    assert testcmd.resolve(root, ["Tests/CoreTests/FooTests.swift"])["command"] == "maxapp test --only CoreTests/FooTests"


def test_maxapp_beats_user_entry_but_not_the_project_file(tmp_path, monkeypatch):
    fake_maxapp(tmp_path, monkeypatch)
    user = tmp_path / "u.json"
    user.write_text(json.dumps({"swift": {"test": "placer test"}}), encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(user))
    root = maxapp_app(tmp_path)
    spec = testcmd.resolve(root)
    assert spec["command"] == "maxapp test" and spec["origin"] == ".maxapp"
    config(root, language="swift", test="make check", not_code=["docs/**"])
    spec = testcmd.resolve(root)
    assert spec["command"] == "make check" and spec["not_code"] == ["docs/**"]


def test_not_code_globs(capsys):
    assert testcmd.not_code_globs({"not_code": ["docs/**", "**/*.md"]}) == ["docs/**", "**/*.md"]
    assert testcmd.not_code_globs(None) == [] and testcmd.not_code_globs({}) == []
    assert testcmd.not_code_globs({"not_code": "docs"}) == []
    assert 'test-cmd.json "not_code" must be a list of glob strings; ignored' in capsys.readouterr().err


# ---- test names and paths resolve to test ids; no widening, shell-safe {names} (#597) ----
PKG = '''// swift-tools-version:5.9
let package = Package(name: "App", targets: [
    .target(name: "App"),
    .testTarget(name: "AppTests", dependencies: ["App"], path: "AppTests"),
])
'''
PARSER = "import XCTest\nstruct ParserTests {\n    @Test func testA() {}\n}\n"
LEXER = "import XCTest\nstruct LexerTests {\n    @Test func testB() {}\n}\n"


def swift_project(tmp_path, template="swift test --filter {names}", **extra):
    for rel, body in (("Package.swift", PKG), ("AppTests/ParserTests.swift", PARSER), ("AppTests/LexerTests.swift", LEXER),
                      ("AppTests/Helpers.swift", "func helper() {}\n"), ("Sources/App/Model.swift", "struct Model {}\n")):
        mk(tmp_path, rel, body)
    config(tmp_path, language="swift", test="swift test", test_file=template, **extra)
    return tmp_path


def test_is_non_test_and_verify_paths():
    for p, want in ((".github/workflows/ci.yml", True), ("docs/x.md", True), ("Docs/X.MD", True), ("tests/test_a.py", False), ("FooTests", False)):
        assert testcmd.is_non_test(p) is want
    assert testcmd.verify_paths([".github/workflows/ci.yml", "src/a.sh"]) == ["src/a.sh"]


def test_unknown_test_name_message():
    e = testcmd.UnknownTestName(["Nope", "Gone"])
    assert isinstance(e, ValueError) and e.names == ["Nope", "Gone"]
    assert str(e) == "test name not found: Nope, Gone (no Swift test target declares that suite)"


def test_name_ids_and_suite_index(tmp_path):
    swift_project(tmp_path)
    assert testcmd.name_ids(tmp_path, ["ParserTests"]) == ["AppTests/ParserTests"]
    assert testcmd.name_ids(tmp_path, ["ParserTests/testA", "AppTests/ParserTests"]) == ["AppTests/ParserTests/testA", "AppTests/ParserTests"]
    with pytest.raises(testcmd.UnknownTestName) as e:
        testcmd.name_ids(tmp_path, ["Nope"])
    assert e.value.names == ["Nope"]
    mk(tmp_path, "AppTests/Other.swift", "// struct GhostTests { @Test func g() {} }\n/* class MoreGhostTests: XCTestCase {} */\n")
    idx = testcmd.suite_index(tmp_path)
    assert idx["ParserTests"] == ["AppTests"] and "GhostTests" not in idx and "MoreGhostTests" not in idx


def test_swift_names(tmp_path):
    swift_project(tmp_path)
    assert testcmd.swift_names(tmp_path, ["AppTests/ParserTests.swift"]) == ["ParserTests"]
    assert testcmd.swift_names(tmp_path, ["AppTests/Helpers.swift"]) == ["AppTests"]
    assert testcmd.swift_names(tmp_path, ["Sources/App/Model.swift"]) is None
    assert testcmd.swift_names(tmp_path, ["ParserTests", "AppTests/ParserTests"]) == ["ParserTests", "AppTests.ParserTests"]


def test_names_filter_is_shell_quoted(tmp_path):
    swift_project(tmp_path)
    assert testcmd.resolve(tmp_path, ["AppTests/ParserTests.swift", "AppTests/LexerTests.swift"])["command"] == "swift test --filter 'ParserTests|LexerTests'"
    config(tmp_path, language="go", test="go test ./...", test_file="go test -run '{names}'")
    assert testcmd.resolve(tmp_path, ["a/FooTests.swift", "a/BarTests.swift"])["command"] == "go test -run 'FooTests|BarTests'"
    config(tmp_path, language="go", test="go test ./...", test_file="go test -run '^({names})$'")
    assert testcmd.resolve(tmp_path, ["a/FooTests.swift", "a/BarTests.swift"])["command"] == "go test -run '^(FooTests|BarTests)$'"


def test_only_testing_names(tmp_path):
    swift_project(tmp_path, template="xcodebuild test {only_testing}")
    assert testcmd.resolve(tmp_path, ["ParserTests"])["command"] == "xcodebuild test -only-testing:AppTests/ParserTests"
    with pytest.raises(testcmd.UnknownTestName):
        testcmd.resolve(tmp_path, ["Nope"])
    cp = subprocess.run([sys.executable, str(ENTRY), TESTCMD, "--root", str(tmp_path), "--fast", "Nope"], capture_output=True, text=True)
    assert cp.returncode == 2 and "test name not found: Nope" in cp.stderr


def test_names_outside_test_target_run_unfiltered(tmp_path):
    swift_project(tmp_path)
    notes: list = []
    assert testcmd.resolve(tmp_path, ["Sources/App/Model.swift"], notes)["command"] == "swift test"
    assert "Sources/App/Model.swift is not in a test target; running the unfiltered test command" in notes


# ---- failing and skipped test names in plain output (#800, #790) ----
SWIFT_X = "◇ Test run started.\n➜ Test x() skipped.\n✔ Test ok() passed after 0.001 seconds.\n✔ Test run with 2 tests passed after 0.002 seconds.\n"
SWIFT_XY = "◇ Test run started.\n➜ Test x() skipped.\n➜ Test y() skipped.\n✔ Test ok() passed after 0.001 seconds.\n✔ Test run with 3 tests passed after 0.002 seconds.\n"


@pytest.mark.parametrize("text, names", [
    ("Building...\n  Failed to connect to host\n", []),
    ("  Failed MyTests.CalcTests.Add [12 ms]\n", ["MyTests.CalcTests.Add"]),
    ("Failed tests/foo_test.sh\n", ["tests/foo_test.sh"]),
    ("Failed pkg::mod::test_x\n", ["pkg::mod::test_x"]),
    ("Failed loading...\n", []),
    ("Failed to load a.b\n", []),
])
def test_failed_line_names(text, names):
    r = testcmd.parse_output(text, 1)
    assert r["names"] == names and r["failed"] >= 1


def test_swift_no_match_line_is_empty():
    assert testcmd.parse_output("Test Suite 'Selected tests' started\nerror: No matching test cases were run\n", 1)["empty"] == "error: No matching test cases were run"


@pytest.mark.parametrize("text, skipped, passed", [
    ("◇ Test run started.\n➜ Test gatedNetworkTest() skipped: \"needs network\"\n➜ Test anotherGate() skipped.\n"
     "✔ Test ok() passed after 0.001 seconds.\n✔ Test run with 3 tests passed after 0.002 seconds.\n", ["gatedNetworkTest()", "anotherGate()"], 1),
    ("Test Case '-[AppTests.FooTests testGated]' skipped (0.001 seconds).\nTest Case '-[AppTests.FooTests testOk]' passed (0.001 seconds).\n"
     "Executed 2 tests, with 1 test skipped and 0 failures (0 unexpected) in 0.002 (0.003) seconds\n", ["FooTests.testGated"], 1),
])
def test_skipped_names(text, skipped, passed):
    r = testcmd.parse_output(text, 0)
    assert r["skipped"] == len(skipped) and r["skipped_names"] == skipped and r["passed"] == passed


def test_other_branches_empty_skipped_names_and_merge():
    for text in ("3 passed\n", "1 passed, 1 skipped in 0.1s\n", "Test case 'A.t()' passed on 'Mac'\n"):
        assert testcmd.parse_output(text, 0)["skipped_names"] == []
    merged = testcmd.merge_parsed([("a", testcmd.parse_output(SWIFT_X, 0)), ("b", testcmd.parse_output(SWIFT_XY, 0))])
    assert merged["skipped_names"] == ["x()", "y()"]


# ---- testcmd.no_count_cause names why a run ended with no test count (#1591, B506) ----
NC_JSON = '{\n  "summary" : {\n    "linker_errors" : 0,\n    "errors" : 0,\n    "warnings" : 0,\n    "failed_tests" : 0\n  },\n  "status" : "success"\n}\n'
NC_GATE = "maxapp: waiting for the build gate (queue; 3 running, 2 waiting)\n"
NC_ONLY = ("maxapp: --only ran 0 tests on platform=macOS: DesignSystemTests/AppKitBlinkFillTests (a parameterized test needs its labels, "
           "Target/Suite/test(label:); Suite is the type name)")
NC_BUILD = "Compiling A\nerror: no such module 'Foo'\n** BUILD FAILED **\n"
BUILD_KIND = "build failed before the tests"
NC_ZERO = "Executed 0 tests, with 0 failures\n"
FILTER = ("filter matched no test", "the filter matched no test")


def test_no_count_cause_filter():
    assert testcmd.no_count_cause(1, {"empty": "xcsift summary: 0 passed, 0 failed tests"}, NC_JSON + NC_GATE + NC_ONLY + "\n") == (*FILTER, [NC_ONLY[:120]])
    for line in ["Executed 0 tests, with 0 failures", "no tests ran in 0.01s", "No test files found, exiting with code 1", "collected 0 items", "error: no tests matched"]:
        assert testcmd.no_count_cause(1, {}, f"x\n{line}\ny\n") == (*FILTER, [line])


def test_no_count_cause_build():
    nc = testcmd.no_count_cause
    assert nc(65, {"marker": "** BUILD FAILED **"}, NC_BUILD) == (BUILD_KIND, "the build failed before the tests ran", ["error: no such module 'Foo'", "** BUILD FAILED **"])
    assert nc(1, {"error": "A.swift:3: error: x"}, "")[0] == BUILD_KIND
    got = nc(1, {}, NC_JSON.replace('"errors" : 0', '"errors" : 2'))
    assert got[0] == BUILD_KIND and got[2] == ['"errors" : 2']
    assert nc(1, {}, "maxapp: xcodebuild failed\n")[0] == BUILD_KIND
    assert nc(0, {"marker": "** BUILD FAILED **"}, NC_BUILD)[0] != BUILD_KIND
    text = NC_ZERO + "error: no such module 'Foo'\n** BUILD FAILED **\n"
    assert nc(65, {"marker": "** BUILD FAILED **"}, text)[0] == BUILD_KIND
    assert nc(1, {"error": "A.swift:3: error: x"}, NC_ZERO)[0] == BUILD_KIND
    assert nc(1, {}, NC_ZERO + "maxapp: xcodebuild failed\n")[0] == BUILD_KIND
    assert nc(1, {}, "error: no tests matched\n")[0] == "filter matched no test"
    assert nc(0, {"marker": "** BUILD FAILED **"}, text)[0] != BUILD_KIND


def test_no_count_cause_unreadable_and_fallback():
    nc = testcmd.no_count_cause
    text = "Test Case '-[A.B testX]' passed (0.001 seconds).\nTest Case '-[A.B testY]' failed (0.002 seconds).\n"
    assert nc(1, {}, text) == ("summary not read", "the output holds test results run_tests cannot read", text.strip().split("\n"))
    assert nc(1, {}, "something odd\n\nlast line\n") == ("no test count", "its filter may select nothing", ["something odd", "last line"])
    assert nc(1, {}, NC_JSON) == ("no test count", "its filter may select nothing", [])
    assert nc(1, {}, "run_tests: x\nreal\n")[2] == ["real"]
    assert nc(1, {}, "\x1b[31mred\x1b[0m\n")[2] == ["red"]
    assert nc(1, {}, f"a\nb\n{'x' * 200}\n")[2] == ["b", "x" * 120]
    assert len(nc(1, {}, "Test Case 'a' passed\nTest Case 'b' passed\nTest Case 'c' passed\nTest Case 'd' passed\n")[2]) == 3


def test_importers_shares_texts(tmp_path, monkeypatch):
    mk(tmp_path, "src/a.ts", "export {}\n")
    mk(tmp_path, "test/a.test.ts", "nothing\n")
    real = Path.read_text

    def guarded(self, *a, **k):
        if self.name == "a.test.ts":
            raise AssertionError("read")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", guarded)
    texts = {"test/a.test.ts": "import '../src/a'\n"}
    assert testcmd.importers(str(tmp_path), ["src/a.ts"], cands=["test/a.test.ts"], texts=texts) == {"src/a.ts": ["test/a.test.ts"]}


# ---- run_tests reads node --test summary blocks, spec and TAP form (#1301) ----
def lines(*items):
    return "\n".join(items) + "\n"


def node_block(prefix, tests, passed, failed, cancelled=0, skipped=0, todo=0, ms="83.651917"):
    keys = [("tests", tests), ("suites", 0), ("pass", passed), ("fail", failed), ("cancelled", cancelled), ("skipped", skipped), ("todo", todo), ("duration_ms", ms)]
    return [f"{prefix} {k} {v}" for k, v in keys]


SPEC_GREEN = lines("✔ adds (0.26ms)", "﹣ skipped one (0.04ms) # SKIP", "✔ todo one (0.03ms) # TODO", *node_block("ℹ", 3, 1, 0, skipped=1, todo=1))
TAP_GREEN = lines("TAP version 13", "# Subtest: adds", "ok 1 - adds", "  ---", "  duration_ms: 0.26", "  ...",
                  "ok 2 - skipped one # SKIP", "ok 3 - todo one # TODO", "1..3", *node_block("#", 3, 1, 0, skipped=1, todo=1, ms="86.51"))
SPEC_RED = lines("✔ adds (0.27ms)", "✖ breaks (0.90ms)", *node_block("ℹ", 2, 1, 1, ms="94.6"), "", "✖ failing tests:", "",
                 "test at r.test.mjs:4:1", "✖ breaks (0.90ms)", "  AssertionError [ERR_ASSERTION]: 1 == 2")
TAP_RED = lines("ok 1 - adds", "not ok 2 - breaks", "  ---", "  error: '1 == 2'", "  ...", "1..2", *node_block("#", 2, 1, 1, ms="91.6"))
VITEST_RED = lines(" FAIL  src/a.test.ts > adds", "      Tests  3 failed | 15 passed (18)")


def test_node_green_blocks():
    r = testcmd.parse_output(SPEC_GREEN, 0)
    assert triple(r) == (1, 0, 2) and r["counted"] is True and r["names"] == []
    assert triple(testcmd.parse_output(TAP_GREEN, 0)) == (1, 0, 2)
    assert triple(testcmd.parse_output(lines(*node_block("ℹ", 2, 2, 0), *node_block("ℹ", 3, 3, 0)), 0)) == (5, 0, 0)
    r = testcmd.parse_output(lines(*node_block("ℹ", 0, 0, 0)), 0)
    assert r["counted"] is False and triple(r) == (0, 0, 0)


def test_node_red_blocks():
    for text in (SPEC_RED, TAP_RED):
        r = testcmd.parse_output(text, 1)
        assert (r["passed"], r["failed"]) == (1, 1) and r["names"] == ["breaks"]
    text = lines("    not ok 1 - inner", "not ok 2 - later # TODO", "not ok 3 - off # SKIP why", *node_block("#", 3, 0, 1, skipped=1, todo=1))
    assert testcmd.parse_output(text, 1)["names"] == ["inner"]
    assert testcmd.parse_output(SPEC_RED, 0)["names"] == []
    r = testcmd.parse_output(SPEC_GREEN + SPEC_RED, 1)
    assert (r["passed"], r["failed"]) == (2, 1)
    assert triple(testcmd.parse_output(lines(*node_block("ℹ", 3, 1, 1, cancelled=1)), 1)) == (1, 2, 0)
    assert testcmd.parse_output(SPEC_GREEN, 1)["failed"] == 1


def test_node_blocks_with_other_totals():
    for text in (VITEST_RED + SPEC_GREEN, SPEC_GREEN + VITEST_RED):
        r = testcmd.parse_output(text, 1)
        assert triple(r) == (16, 3, 2) and r["names"] == ["src/a.test.ts > adds"]
    r = testcmd.parse_output(lines("Tests:       15 passed, 15 total") + SPEC_RED, 1)
    assert (r["passed"], r["failed"]) == (16, 1) and r["names"] == ["breaks"]
    assert testcmd.parse_output("# tests 3\nok 1 - a\n", 0)["passed"] == 1  # the generic count: one `ok N` line
    r = testcmd.parse_output("# tests 3\n# pass  3\n", 0)
    assert triple(r) == (0, 0, 0) and r["counted"] is False


def test_run_tests_counts_node_spec(tmp_path):
    proj = tmp_path / "proj"
    config(proj, test="cat out.txt")
    mk(proj, "out.txt", SPEC_GREEN)
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") or k == "SUPERLITE_HOME"}
    env.update(SUPERLITE_USER_TEST_CMD=str(tmp_path / "none.json"), **DISK_FREE)
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS], cwd=proj, capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert summary(proj)["passed"] == 1 and "no tests ran" not in cp.stdout + cp.stderr


# ---- testcmd marks --fast paths a command cannot take and names {files} for a {file} typo (#708) ----
@pytest.mark.parametrize("cfg, paths, command, dropped", [
    ({"language": "shell", "test": "bash all.sh"}, ["a.sh"], "bash all.sh", True),
    ({"language": "shell", "test": "bash all.sh", "test_file": "bash one.sh"}, ["a.sh"], "bash one.sh", True),
    ({"language": "shell", "test": "bash all.sh", "test_file": "bash run.sh {files}"}, ["a.sh", "b.sh"], "bash run.sh a.sh b.sh", False),
    ({"language": "go", "test": "go test ./...", "test_file": "go test -run {names} ./..."}, ["pkg/a_test.go"], None, False),
    ({"language": "shell", "test": "bash all.sh"}, [], None, False),
])
def test_paths_dropped(tmp_path, cfg, paths, command, dropped):
    config(tmp_path, **cfg)
    spec = testcmd.resolve(tmp_path, paths)
    assert spec["paths_dropped"] is dropped and (command is None or spec["command"] == command)


def test_file_singular_notes(tmp_path, capsys):
    config(tmp_path, language="shell", test="bash all.sh", test_file="bash {file}")
    testcmd.config_source(tmp_path)
    testcmd.config_source(tmp_path)
    assert capsys.readouterr().err.count('testcmd: .superlite/test-cmd.json: "test_file" holds {file}; the placeholder for --fast paths is {files}') == 1
    config(tmp_path / "b", language="shell", test="bash {file}")
    testcmd.resolve(tmp_path / "b", ["a.sh"])
    assert '"test" holds {file}' in capsys.readouterr().err
    config(tmp_path / "c", language="shell", test="for file in t/*.sh; do bash ${file}; done")
    testcmd.config_source(tmp_path / "c")
    assert "holds {file}" not in capsys.readouterr().err


def test_user_entry_note_names_its_file(tmp_path, monkeypatch, capsys):
    user = tmp_path / "user.json"
    user.write_text(json.dumps({"python": {"test": "runner pytest", "test_file": "runner pytest {file}"}}), encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(user))
    proj = tmp_path / "p"
    mk(proj, "pyproject.toml", "[tool.pytest.ini_options]\n")
    cfg, src, origin = testcmd.config_source(proj)
    assert src == "user" and f'testcmd: {origin}: "test_file" holds {{file}}' in capsys.readouterr().err


# ---- the {only_testing} warning only where it applies ----
def node_vitest(tmp_path):
    mk(tmp_path, "package.json", json.dumps({"scripts": {"test": "vitest"}, "devDependencies": {"vitest": "1"}}))
    mk(tmp_path, "src/a.test.ts", "")


def test_node_fast_has_no_only_testing_warning(tmp_path, capsys):
    node_vitest(tmp_path)
    assert "src/a.test.ts" in testcmd.resolve(tmp_path, ["src/a.test.ts"])["command"] and capsys.readouterr().err == ""
    r = subprocess.run([sys.executable, str(ENTRY), TESTCMD, "--root", str(tmp_path), "--fast", "src/a.test.ts"], capture_output=True, text=True)
    assert r.returncode == 0 and "-only-testing" not in r.stderr and "declares no test suite" not in r.stderr


def test_only_testing_warning(tmp_path, capsys):
    config(tmp_path / "n", language="swift", test="swift test", test_file="swift test --filter {names}")
    mk(tmp_path / "n", "Tests/AppTests/FooTests.swift", "")
    assert testcmd.resolve(tmp_path / "n", ["Tests/AppTests/FooTests.swift"])["command"] == "swift test --filter FooTests"
    assert capsys.readouterr().err == ""
    root = tmp_path / "o"
    config(root, language="swift", test="xcodebuild test -scheme X {only_testing}")
    mk(root, "Tests/AppTests/Empty.swift", "")
    assert testcmd.resolve(root, ["Tests/AppTests/Empty.swift"])["command"] == "xcodebuild test -scheme X -only-testing:AppTests"
    assert "testcmd: Tests/AppTests/Empty.swift declares no test suite; using -only-testing:AppTests" in capsys.readouterr().err
    assert testcmd.resolve(root)["command"] == "xcodebuild test -scheme X "


# ---- B506: importers for support modules, testcmd.test_files ----
def support_project(tmp_path):
    return iproject(tmp_path, PY_CFG, {
        "tests/pkg/__init__.py": "", "tests/pkg/helpers.py": "h = 1\n", "tests/pkg/test_r.py": "from .helpers import h\n",
        "tests/test_a.py": "def test_a():\n    pass\n", "tests/support/__init__.py": "",
        "tests/support/zz_util.py": "q = 1\n", "tests/test_q.py": "from tests.support.zz_util import q\n"})


def test_affected_test_dir_helper_and_test_files(tmp_path):
    root = support_project(tmp_path)
    assert "tests/pkg/test_r.py" in testcmd.select_affected(root, ["tests/pkg/helpers.py"])["selected"]
    assert testcmd.select_affected(root, ["tests/support/zz_util.py"])["selected"] == ["tests/test_q.py"]
    assert testcmd.importers(root, ["tests/support/zz_util.py"]) == {"tests/support/zz_util.py": ["tests/test_q.py"]}
    files = testcmd.test_files(root)
    assert files[:1] == ["tests/pkg/test_r.py"] and "tests/pkg/helpers.py" not in files and "tests/test_a.py" in files
    ts = iproject(tmp_path / "ts", TS_CFG, {"src/cli/args.ts": "export {}\n", "test/args.test.ts": 'import "../src/cli/args";\n'})
    assert testcmd.test_files(ts) == ["test/args.test.ts"]


# ---- testcmd proposes the project's own test command and writes .superlite/test-cmd.json (#570) ----
XCODE_SCRIPT = ("#!/usr/bin/env bash\nset -euo pipefail\ncd \"$(dirname \"$0\")/../Packages/AppKit\" && "
                "exec xcodebuild test -scheme AppKit-Package -destination 'platform=macOS' \"$@\"\n")
APP_CFG = {"language": "swift", "test": "Scripts/test.sh", "test_file": "Scripts/test.sh {only_testing}"}


@pytest.fixture
def no_user_file(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(tmp_path / "no-user-file.json"))


def script(root, rel, body=XCODE_SCRIPT, executable=True):
    mk(root, rel, body)
    (root / rel).chmod(0o755 if executable else 0o644)


def swift_app(tmp_path):
    root = tmp_path / "app"
    (root / "App.xcodeproj").mkdir(parents=True)
    mk(root, "Packages/AppKit/Package.swift", "// swift-tools-version:5.9\n")
    script(root, "Scripts/test.sh")
    return root


def saved(root):
    return json.loads((root / ".superlite" / "test-cmd.json").read_text(encoding="utf-8"))


def test_propose_project_test_scripts(tmp_path, no_user_file):
    assert testcmd.propose(swift_app(tmp_path)) == {"config": APP_CFG, "from": "project test script Scripts/test.sh"}
    root = tmp_path / "pkg"
    mk(root, "Packages/Core/Package.swift", "// swift-tools-version:5.9\n")
    script(root, "scripts/test", body="#!/bin/sh\nswift test --package-path Packages/Core\n")
    assert testcmd.propose(root) == {"config": {"language": "swift", "test": "scripts/test"}, "from": "project test script scripts/test"}
    root = tmp_path / "r"
    script(root, "bin/test", body="#!/bin/sh\nexit 0\n")
    script(root, "script/run-tests.sh", body="echo hi\n", executable=False)
    assert testcmd.propose(root) == {"config": {"test": "bin/test"}, "from": "project test script bin/test"}
    (root / "bin" / "test").unlink()
    assert testcmd.propose(root) == {"config": {"test": "bash script/run-tests.sh"}, "from": "project test script script/run-tests.sh"}


def test_propose_makefile_order_and_none(tmp_path, no_user_file):
    root = tmp_path / "m"
    mk(root, "Makefile", "CC := cc\ntest:\n\t./run\n")
    assert testcmd.propose(root) == {"config": {"test": "make test"}, "from": "Makefile target test"}
    mk(root, "Makefile", "test := 1\ntests: all\n")
    assert testcmd.propose(root) is None
    root = tmp_path / "g"
    mk(root, "go.mod", "module m\n")
    assert testcmd.propose(root) == {"config": {"language": "go", "test": "go test ./...", "test_file": "go test {files}"}, "from": "detection"}
    mk(root, "Makefile", "test:\n\tgo test ./...\n")
    assert testcmd.propose(root) == {"config": {"language": "go", "test": "make test"}, "from": "Makefile target test"}
    script(root, "scripts/test.sh", body="#!/bin/sh\ngo test ./...\n")
    assert testcmd.propose(root) == {"config": {"language": "go", "test": "scripts/test.sh"}, "from": "project test script scripts/test.sh"}
    mk(tmp_path / "py", "pyproject.toml", "[project]\nname='x'\n")
    assert testcmd.propose(tmp_path / "py") is None
    (tmp_path / "empty").mkdir()
    assert testcmd.propose(tmp_path / "empty") is None
    app = swift_app(tmp_path)
    mk(app, ".superlite/test-cmd.json", '{"test": "x"}')
    assert testcmd.propose(app) is None


def test_write_creates_file_and_refuses_second(tmp_path, no_user_file):
    root = swift_app(tmp_path)
    target = (root / ".superlite" / "test-cmd.json").resolve()
    cp = run(TESTCMD, "--root", root, "--write")
    assert cp.returncode == 0 and cp.out.splitlines()[0] == f"wrote {target.as_posix()}: Scripts/test.sh", cp.both
    assert saved(root) == APP_CFG and testcmd.resolve(root)["command"] == "Scripts/test.sh"
    again = run(TESTCMD, "--root", root, "--write")
    assert again.returncode == 2 and "nothing written" in again.err
    with pytest.raises(FileExistsError):
        testcmd.write_config(root, {"test": "y"})


def test_write_overrides_and_nothing_to_write(tmp_path, no_user_file):
    root = tmp_path / "e"
    root.mkdir()
    cp = run(TESTCMD, "--root", root, "--write")
    assert cp.returncode == 1 and "nothing to write" in cp.err and not (root / ".superlite" / "test-cmd.json").exists()
    cp = run(TESTCMD, "--root", root, "--write", "--test", "make check", "--language", "rust")
    assert cp.returncode == 0 and saved(root) == {"language": "rust", "test": "make check"}, cp.both
    app = swift_app(tmp_path)
    cp = run(TESTCMD, "--root", app, "--write", "--test", "lockf /tmp/x Scripts/test.sh")
    assert cp.returncode == 0 and saved(app) == {"language": "swift", "test": "lockf /tmp/x Scripts/test.sh"}, cp.both
    root = tmp_path / "w"
    root.mkdir()
    cp = run(TESTCMD, "--root", root, "--write", "--test", "make test")
    assert cp.returncode == 0, cp.both
    assert f"testcmd: run_tests in {root.resolve().as_posix()} reads {(root.resolve() / '.superlite' / 'test-cmd.json').as_posix()}" in cp.out.splitlines()


def linked(tmp_path):
    main = swift_app(tmp_path)
    tgit(main, "init", "-q", "-b", "main")
    tgit(main, "add", ".")
    tgit(main, "commit", "-q", "-m", "init")
    wt = tmp_path / "wt"
    tgit(main, "worktree", "add", "-q", "-b", "topic", str(wt))
    return main, wt


def test_write_in_linked_worktree_leaves_main_untouched(tmp_path, no_user_file):
    main, wt = linked(tmp_path)
    mine = (wt / ".superlite" / "test-cmd.json").resolve()
    assert testcmd.config_target(wt) == mine
    cp = run(TESTCMD, "--root", wt, "--propose")
    assert cp.returncode == 0, cp.both
    d = json.loads(cp.out)
    assert d["proposal"] == APP_CFG and d["exists"] is False
    cp = run(TESTCMD, "--root", wt, "--write")
    assert cp.returncode == 0, cp.both
    assert mine.is_file() and not (main / ".superlite" / "test-cmd.json").exists()
    assert testcmd.resolve(wt)["command"] == "Scripts/test.sh"
    assert d["target"] == (wt / testcmd.config_source(wt)[2]).resolve().as_posix()


def test_shared_writes_main_checkout(tmp_path, no_user_file):
    main, wt = linked(tmp_path)
    target = (main / ".superlite" / "test-cmd.json").resolve()
    assert testcmd.config_target(wt, shared=True) == target
    cp = run(TESTCMD, "--root", wt, "--write", "--shared")
    assert cp.returncode == 0, cp.both
    assert target.is_file() and not (wt / ".superlite" / "test-cmd.json").exists() and f"reads {target.as_posix()}" in cp.out


def test_plan_flag_writes_run_folder(tmp_path, no_user_file):
    proj = tmp_path / "proj"
    proj.mkdir()
    cp = run(TESTCMD, "--plan", proj / ".superlite", "--write", "--test", "make test")
    assert cp.returncode == 0 and saved(proj) == {"test": "make test"}, cp.both
    assert testcmd.config_target(tmp_path, plan=str(proj / ".superlite")) == (proj / ".superlite" / "test-cmd.json").resolve()
    repo = tmp_path / "repo"
    mk(repo, "docs/plans/p.md", "# p\n")
    tgit(repo, "init", "-q", "-b", "main")
    cp = run(TESTCMD, "--plan", repo / "docs" / "plans" / "p.md", "--write", "--test", "make test")
    assert cp.returncode == 0 and saved(repo) == {"test": "make test"}, cp.both


def test_missing_reason_names_setup_and_proposal(tmp_path, no_user_file):
    r = testcmd.missing_reason(swift_app(tmp_path))
    assert r.startswith("no test command found: add .superlite/test-cmd.json") and "{only_testing}" in r
    assert r.endswith("; /superlite:setup proposes `Scripts/test.sh` (project test script Scripts/test.sh) and writes it to .superlite/test-cmd.json")
    (tmp_path / "e").mkdir()
    assert testcmd.missing_reason(tmp_path / "e").endswith("; /superlite:setup writes .superlite/test-cmd.json from the command you name")


# ---- pytest's last summary line and short summary ids win (#638); their messages and lines (B119) ----
def test_nested_summary_in_failure_output_loses():
    fails = "".join(f"FAILED tests/f{i}.py::t - boom\n" for i in range(63))
    t = ("=== FAILURES ===\nTests: 1 failed, 2 passed\n1 failed, 2 passed in 0.2s\nFAILED tests/inner.py::t\n"
         "=== short test summary info ===\n" + fails + "=== 63 failed, 7203 passed, 9 skipped in 591.45s (0:09:51) ===\n")
    r = testcmd.parse_output(t, 1)
    assert triple(r) == (7203, 63, 9) and len(r["names"]) == 50 and "tests/inner.py::t" not in r["names"]


def test_pytest_summary_names():
    r = testcmd.parse_output("=== short test summary info ===\nFAILED tests/a.py::t - x\nERROR tests/b.py::u - y\nERROR tests/c.py::v\n"
                             "=== 1 failed, 5 passed, 2 errors in 3.00s ===\n", 1)
    assert r["failed"] == 3 and r["passed"] == 5 and "tests/b.py::u" in r["names"] and "tests/c.py::v" in r["names"]
    assert testcmd.parse_output("=== short test summary info ===\nFAILED tests/a.py::t[a b] - x\n1 failed in 0.1s\n", 1)["names"] == ["tests/a.py::t[a b]"]
    r = testcmd.parse_output("tests/a.py F.\n=== short test summary info ===\n"
                             "FAILED tests/a.py::test_x - AssertionError: 1 failed, 2 passed in 0.1s\n1 failed, 1 passed in 0.50s\n", 1)
    assert triple(r) == (1, 1, 0) and r["names"] == ["tests/a.py::test_x"] and r["counted"] is True
    r = testcmd.parse_output("FAILED tests/old.py::t\nnoise line\nFAILED tests/a.py::t1 - x\nERROR tests/b.py::t2\n1 failed, 1 error, 3 passed in 0.5s\n", 1)
    assert r["names"] == ["tests/a.py::t1", "tests/b.py::t2"] and triple(r) == (3, 2, 0)


def test_pytest_summary_noise():
    r = testcmd.parse_output("job.sh: waiting for a free job slot\n", 1)
    assert r["failed"] == 1 and r["counted"] is False and r["names"] == [] and r["tail"] == []
    assert triple(testcmd.parse_output("3 passed, 1 xfailed, 1 xpassed, 4 deselected, 2 warnings in 1.00s\n", 0)) == (4, 0, 1)
    r = testcmd.parse_output("7200 passed, 9 skipped in 591.45s (0:09:51)\njob.sh: waiting for a free job slot\n", 0)
    assert triple(r) == (7200, 0, 9) and r["names"] == [] and r["tail"] == ["7200 passed, 9 skipped in 591.45s (0:09:51)"]


PROBE_OUT = ("bringing up nodes...\n\n.F    [100%]\n=================================== FAILURES ===================================\n"
             "___________________________________ test_bad ___________________________________\n[gw1] linux -- Python 3.12.3 /usr/bin/python\n\n"
             "    def test_bad():\n>       assert 5.23 < 5\nE       assert 5.23 < 5\n\ntests/test_probe.py:5: AssertionError\n"
             "=========================== short test summary info ============================\nFAILED tests/test_probe.py::test_bad - assert 5.23 < 5\n"
             "1 failed, 1 passed in 0.31s\nmaxapp remote: command exited 1\n")


@pytest.mark.parametrize("text, reasons", [
    (PROBE_OUT, {"tests/test_probe.py::test_bad": ("assert 5.23 < 5", 5)}),
    ("=== FAILURES ===\n____ test_a ____\ntests/t.py:4: AssertionError\n____ test_b ____\ntests/t.py:9: AssertionError\n"
     "=== short test summary info ===\nFAILED tests/t.py::test_a - boom\nFAILED tests/t.py::test_b - bang\n2 failed in 0.1s\n",
     {"tests/t.py::test_a": ("boom", 4), "tests/t.py::test_b": ("bang", 9)}),
    ("=== FAILURES ===\n____ TestX.test_y[1] ____\ntests/a.py:7: AssertionError\n"
     "=== short test summary info ===\nFAILED tests/a.py::TestX::test_y[1] - no\n1 failed in 0.1s\n", {"tests/a.py::TestX::test_y[1]": ("no", 7)}),
    ("=== ERRORS ===\n____ ERROR collecting tests/b.py ____\ntests/b.py:1: in <module>\n    import x\n"
     "=== short test summary info ===\nERROR tests/b.py - ImportError: no module x\n1 error in 0.1s\n", {"tests/b.py": ("ImportError: no module x", 1)}),
    (f"=== short test summary info ===\nFAILED tests/a.py::t - {'x' * 300}\n1 failed in 0.1s\n", {"tests/a.py::t": ("x" * 160, 0)}),
    ("FAILED tests/a.py::TestX::test_y[1]\n1 failed in 0.10s\n", {"tests/a.py::TestX::test_y[1]": ("", 0)}),
    ("--- FAIL: TestX\n", {}),
])
def test_pytest_reasons(text, reasons):
    assert testcmd.parse_output(text, 1)["reasons"] == reasons


def test_reasons_green_and_merge():
    assert testcmd.parse_output("3 passed in 0.10s\n", 0)["reasons"] == {}
    p1 = {"reasons": {"a::t": ("one", 1)}}
    p2 = {"reasons": {"a::t": ("two", 2), "b::t": ("x", 3)}}
    assert testcmd.merge_parsed([("a", p1), ("b", p2)])["reasons"] == {"a::t": ("one", 1), "b::t": ("x", 3)}


# ---- a test-cmd.json holding only pythonpath is accepted without a note (#712) ----
IGNORED = 'test-cmd.json ignored: needs a JSON object with a "test" command'


def test_pythonpath_and_related_only_are_silent(tmp_path, capsys):
    for data in ({"pythonpath": ["tools"]}, {"pythonpath": ["tools"], "related": "tests/test_{src}.py"}):
        config(tmp_path, **data)
        assert testcmd.read_config(tmp_path) is None and capsys.readouterr().err == ""
    for data in ({"tests": "pytest"}, {"pythonpath": ["tools"], "test_file": "pytest {files}"}, {}):
        config(tmp_path, **data)
        assert testcmd.read_config(tmp_path) is None and capsys.readouterr().err.strip() == IGNORED


def test_cli_without_root_resolves_detection(tmp_path):
    config(tmp_path, pythonpath=["tools"])
    mk(tmp_path, "conftest.py", "")
    r = subprocess.run([sys.executable, str(ENTRY), TESTCMD], capture_output=True, text=True, cwd=tmp_path, env=dict(os.environ, PYTHONIOENCODING="utf-8"), timeout=60)
    assert r.returncode == 0 and "ignored" not in r.stderr, r.stderr
    out = json.loads(r.stdout.splitlines()[0])
    assert out["language"] == "python" and out["origin"] == "detection"


def test_seed_note_quiet_for_an_own_copy_without_command(tmp_path, monkeypatch):
    main, wt = tmp_path / "main", tmp_path / "wt"
    config(main, language="python", test="pytest")
    config(wt, pythonpath=["tools"])
    monkeypatch.setattr(testcmd, "_main_checkout_root", lambda root: main)
    assert testcmd.seed_note(wt) == ""
    config(wt, language="python", test="pytest -x")
    assert "is the one that runs" in testcmd.seed_note(wt)


# ---- a maxapp remote test's per-file command gets the same maxapp remote form (#1147) ----
PIX_TEST = "maxapp remote --timeout 40 'bun install --frozen-lockfile >/dev/null 2>&1 && bunx vitest run --reporter=default'"
PIX_FILE = "bunx vitest run {files} --reporter=default --reporter=junit --outputFile.junit={junit}"
PIX_REMOTE = ("maxapp remote --timeout 40 --kind file 'bun install --frozen-lockfile >/dev/null 2>&1 && "
              "bunx vitest run {files} --reporter=default --reporter=junit --outputFile.junit={junit}'")
REMOTE_NOTE = ('testcmd: .superlite/test-cmd.json: "test" runs through maxapp remote but "test_file" runs on this machine, '
               f'so run_tests --fast runs here; to run it there too, set "test_file" to: {PIX_REMOTE}')


@pytest.mark.parametrize("test, file, want", [
    (PIX_TEST, PIX_FILE, PIX_REMOTE),
    ("maxapp remote --timeout 40 'uv run --group dev python -m pytest tests -q'", "uv run --group dev python -m pytest {files} -q --junitxml={junit}",
     "maxapp remote --timeout 40 --kind file 'uv run --group dev python -m pytest {files} -q --junitxml={junit}'"),
    ("maxapp remote 'cd app && bun install && bunx vitest run'", "bunx vitest run {files}", "maxapp remote --kind file 'cd app && bun install && bunx vitest run {files}'"),
    ("CI=1 maxapp remote --host box --kind full --fetch out --no-cache -- 'npm test'", "npm test -- {files}",
     "CI=1 maxapp remote --host box --no-cache --kind file 'npm test -- {files}'"),
    ("maxapp remote 'bun install; bunx vitest run | tee log'", "bunx vitest run {files}", "maxapp remote --kind file 'bunx vitest run {files}'"),
    ("maxapp remote --timeout 5 bunx vitest run", "bunx vitest run {files}", "maxapp remote --timeout 5 --kind file 'bunx vitest run {files}'"),
    ("maxapp remote --timeout 40", "bunx vitest run {files}", "maxapp remote --timeout 40 --kind file 'bunx vitest run {files}'"),
    ("maxapp remote", "npm test -- {files}", "maxapp remote --kind file 'npm test -- {files}'"),
    ("maxapp remote --timeout", "bunx vitest run {files}", None),
    ("bunx vitest run", PIX_FILE, None), (PIX_TEST, PIX_REMOTE, None), (PIX_TEST, None, None), (PIX_TEST, "", None), (None, PIX_FILE, None),
    ("maxapp remote 'unclosed", PIX_FILE, None), ("maxapp test", PIX_FILE, None), ("maxapp remote --timeout", PIX_FILE, None),
])
def test_remote_test_file(test, file, want):
    assert testcmd.remote_test_file(test, file) == want


def test_write_wraps_or_keeps_the_test_file(tmp_path, capsys):
    assert testcmd.main(["--write", "--root", str(tmp_path), "--test", PIX_TEST, "--test-file", PIX_FILE]) == 0
    cfg = json.loads((tmp_path / ".superlite" / "test-cmd.json").read_text(encoding="utf-8"))
    assert cfg["test"] == PIX_TEST and cfg["test_file"] == PIX_REMOTE
    assert f'testcmd: "test" runs through maxapp remote, so "test_file" does too: {PIX_REMOTE}' in capsys.readouterr().err
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    assert testcmd.main(["--write", "--root", str(a), "--test", PIX_TEST, "--test-file", PIX_REMOTE]) == 0
    assert testcmd.main(["--write", "--root", str(b), "--test", "bunx vitest run", "--test-file", PIX_FILE]) == 0
    assert saved(a)["test_file"] == PIX_REMOTE and saved(b)["test_file"] == PIX_FILE
    assert "maxapp remote" not in capsys.readouterr().err


def test_testcmd_names_an_existing_mismatch(tmp_path, capsys):
    config(tmp_path, language="typescript", test=PIX_TEST, test_file=PIX_FILE, junit="{junit}")
    assert testcmd.remote_note(tmp_path) == REMOTE_NOTE[len("testcmd: "):]
    assert testcmd.resolve(tmp_path, ["src/a.test.ts"])["command"] == PIX_FILE.replace("{files}", "src/a.test.ts")
    capsys.readouterr()
    for argv, rc in ((["--root", str(tmp_path)], 0), (["--propose", "--root", str(tmp_path)], 0), (["--write", "--root", str(tmp_path)], 2)):
        assert testcmd.main(argv) == rc
        assert REMOTE_NOTE in capsys.readouterr().err


def test_testcmd_quiet_when_test_file_is_remote(tmp_path, capsys):
    config(tmp_path, language="typescript", test=PIX_TEST, test_file=PIX_REMOTE)
    assert testcmd.remote_note(tmp_path) == ""
    assert testcmd.main(["--root", str(tmp_path)]) == 0 and "runs on this machine" not in capsys.readouterr().err
    assert testcmd.resolve(tmp_path, ["src/a.test.ts"])["command"] == PIX_REMOTE.replace("{files}", "src/a.test.ts")


def test_run_tests_uses_testcmd_remote_helpers():
    assert run_tests.is_remote_command is testcmd.is_remote_command and run_tests._remote_at is testcmd.remote_at
    assert run_tests.REMOTE_VALUE_OPTS is testcmd.REMOTE_VALUE_OPTS and run_tests.REMOTE_FLAGS is testcmd.REMOTE_FLAGS


def test_tools_md_row_pins_the_remote_messages():
    rows = (SCRIPTS.parents[2] / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
    row = rows[next(i for i, line in enumerate(rows) if line.startswith("| `testcmd` |")) + 1]
    assert row.startswith("| `testcmd` remote test_file (#1147) |") and "--kind file" in row
    source = Path(testcmd.__file__).read_text(encoding="utf-8")
    for text in ('"test" runs through {tool} remote but "test_file" runs on this machine', '"test" runs through {tool} remote, so "test_file" does too'):
        assert text.replace("{tool}", "<tool>") in row and text in source


# ---- a maxapp remote test command's {junit} is an in-tree report fetched back with --fetch (#1169) ----
R_TEST = "maxapp remote --timeout 40 'true && fakerunner tests'"
R_TEST_FILE = "fakerunner {files} --outputFile.junit={junit}"
R_FORM = "maxapp remote --timeout 40 --kind file 'true && fakerunner {files} --outputFile.junit={junit}'"
R_NAME = re.compile(r"^\.superlite-junit-[0-9a-f]{12}\.xml$")
# A fake remote host. `maxapp remote` ships the git tree (tracked and untracked, not ignored) to a fresh folder, runs the
# snippet there and copies each --fetch path back only after exit 0, as maxapp remote does; it logs its words as JSON lines.
FAKE_REMOTE_MAXAPP = r'''#!/usr/bin/env python3
import json, os, shlex, shutil, subprocess, sys, tempfile
args = sys.argv[1:]
with open(os.environ["FAKE_MAXAPP_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\n")
assert args[0] == "remote", args
args, fetch = args[1:], []
while args and args[0].startswith("--"):
    opt = args.pop(0)
    if opt == "--fetch":
        fetch.append(args.pop(0))
    elif opt in ("--host", "--timeout", "--kind"):
        args.pop(0)
    elif opt == "--":
        break
snippet = args[0] if len(args) == 1 else shlex.join(args)
top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip()
remote = tempfile.mkdtemp(prefix="fake-remote-")
listed = subprocess.run(["git", "-C", top, "ls-files", "-z", "--cached", "--others", "--exclude-standard"], capture_output=True, check=True).stdout
for name in filter(None, listed.decode("utf-8").split("\0")):
    if os.path.isfile(os.path.join(top, name)):
        os.makedirs(os.path.dirname(os.path.join(remote, name)), exist_ok=True)
        shutil.copy(os.path.join(top, name), os.path.join(remote, name))
rc = subprocess.run(["sh", "-c", snippet], cwd=remote, env={**os.environ, "FAKE_REMOTE_ROOT": remote}).returncode
if rc != 0:
    if fetch:
        print("maxapp remote: --fetch skipped: the command failed", file=sys.stderr)
    sys.exit(1)
for p in fetch:
    if not os.path.exists(os.path.join(remote, p)):
        print(f"maxapp remote: --fetch {p}: not found after the command", file=sys.stderr)
        sys.exit(2)
for p in fetch:
    shutil.copy(os.path.join(remote, p), os.path.join(top, p))
sys.exit(0)
'''
# Its test runner refuses a report outside the shipped tree, as the remote container does (EACCES mkdir); two cases per
# file, the second fails when the file says "fail"; it prints counts only when red, so a green count comes from the report.
FAKE_RUNNER = r'''#!/usr/bin/env python3
import os, sys
files = [a for a in sys.argv[1:] if not a.startswith("--")]
out = next(a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--outputFile.junit="))
root = os.path.realpath(os.environ.get("FAKE_REMOTE_ROOT", os.getcwd()))
if os.path.commonpath([root, os.path.realpath(os.path.abspath(out))]) != root:
    print(f"Error: EACCES: permission denied, mkdir '{os.path.dirname(out)}'")
    sys.exit(1)
fail = any("fail" in open(f, encoding="utf-8").read() for f in files)
bad = '<failure message="expected 2">x</failure>' if fail else ""
cases = "".join(f'<testcase classname="{f}" name="adds" file="{f}"/><testcase classname="{f}" name="subtracts" file="{f}">{bad}</testcase>' for f in files)
with open(out, "w", encoding="utf-8") as fh:
    fh.write(f'<?xml version="1.0"?><testsuites><testsuite name="s">{cases}</testsuite></testsuites>')
if fail:
    print(f" FAIL  {files[0]} > subtracts")
    print(" Tests  1 failed | 1 passed (2)")
    sys.exit(1)
print("ran")
'''


def r_git(repo, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True, capture_output=True, env=env)


def remote_project(tmp_path, cfg, body="ok"):
    mk(tmp_path, "tests/a_test.sh", body)
    mk(tmp_path, ".gitignore", ".superlite/\nbin/\nmaxapp.log\n")
    mk(tmp_path, ".superlite/test-cmd.json", json.dumps(cfg))
    for name, text in (("maxapp", FAKE_REMOTE_MAXAPP), ("fakerunner", FAKE_RUNNER)):
        mk(tmp_path, f"bin/{name}", text)
        (tmp_path / "bin" / name).chmod(0o755)
    r_git(tmp_path, "init", "-q")
    r_git(tmp_path, "add", "-A")
    r_git(tmp_path, "commit", "-q", "-m", "init")


def go(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(SUPERLITE_GUI_CHECK="0", PYTHONIOENCODING="utf-8", FAKE_MAXAPP_LOG=str(tmp_path / "maxapp.log"),
               PATH=f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, *args], capture_output=True, cwd=tmp_path, env=env, timeout=120)
    cp.both = cp.stdout.decode("utf-8") + cp.stderr.decode("utf-8")
    return cp


def calls(tmp_path):
    return [json.loads(x) for x in (tmp_path / "maxapp.log").read_text(encoding="utf-8").splitlines()]


def leftovers(tmp_path):
    return sorted(p.name for p in tmp_path.glob(".superlite-junit-*"))


@pytest.mark.parametrize("cmd, report, want", [
    ("maxapp remote --timeout 40 --kind file 'x --o=r.xml'", "r.xml", "maxapp remote --fetch r.xml --timeout 40 --kind file 'x --o=r.xml'"),
    ("maxapp remote", "r.xml", "maxapp remote --fetch r.xml"),
    ("CI=1 X='a remote b' /opt/bin/maxapp remote 'x'", "r.xml", "CI=1 X='a remote b' /opt/bin/maxapp remote --fetch r.xml 'x'"),
    ("maxapp remote 'x'", "a b.xml", "maxapp remote --fetch 'a b.xml' 'x'"),
    ("maxapp remote --timeout 40 --fetch r.xml 'x'", "r.xml", "maxapp remote --timeout 40 --fetch r.xml 'x'"),
    ("maxapp remote --fetch out 'x'", "r.xml", "maxapp remote --fetch r.xml --fetch out 'x'"),
    ("bunx vitest run", "r.xml", None), ("echo 'maxapp remote'", "r.xml", None),
    ("maxapp remote 'unclosed", "r.xml", None), ("maxapp 'remote' 'x'", "r.xml", None),
])
def test_remote_fetch(cmd, report, want):
    assert testcmd.remote_fetch(cmd, report) == want


def test_remote_junit_names_an_in_tree_report(tmp_path):
    r_git(tmp_path, "init", "-q")
    cmd, report = run_tests.remote_junit("maxapp remote --timeout 40 'r --o={junit}'", tmp_path)
    name = report.name
    assert R_NAME.match(name)
    top = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip()
    assert report == Path(top) / name
    assert cmd == f"maxapp remote --fetch {name} --timeout 40 'r --o={name}'"
    assert run_tests.remote_junit("r --o={junit}", tmp_path) == ("r --o={junit}", None)
    assert run_tests.remote_junit("maxapp remote 'r'", tmp_path) == ("maxapp remote 'r'", None)


def test_fast_runs_the_proposed_remote_form_end_to_end(tmp_path):
    assert testcmd.remote_test_file(R_TEST, R_TEST_FILE) == R_FORM
    remote_project(tmp_path, {"language": "other", "test": R_TEST, "test_file": R_FORM, "lock": False})
    cp = go(tmp_path, "--fast", "tests/a_test.sh")
    assert cp.returncode == 0, cp.both
    s = summary(tmp_path)
    assert (s["passed"], s["failed"], s["mode"]) == (2, 0, "fast")
    (words,) = calls(tmp_path)
    assert words[:2] == ["remote", "--fetch"] and R_NAME.match(words[2]), words
    assert words[-1] == f"true && fakerunner tests/a_test.sh --outputFile.junit={words[2]}"
    assert leftovers(tmp_path) == []


def test_go_keeps_the_superlite_test_environment(tmp_path, monkeypatch):
    remote_project(tmp_path, {"language": "other", "test": R_TEST, "test_file": R_FORM, "lock": False})
    monkeypatch.setenv("SUPERLITE_DISK_FLOOR_GB", "99999999")
    cp = go(tmp_path, "--fast", "tests/a_test.sh")
    assert cp.returncode == 2 and "floor" in cp.both, cp.both


def test_red_remote_run_reads_the_printed_output(tmp_path):
    remote_project(tmp_path, {"language": "other", "test": R_TEST, "test_file": R_FORM, "junit": "{junit}", "lock": False}, body="fail")
    cp = go(tmp_path, "--fast", "tests/a_test.sh")
    assert cp.returncode == 1, cp.both
    s = summary(tmp_path)
    assert (s["passed"], s["failed"]) == (1, 1)
    log = (tmp_path / ".superlite" / "test-output.log").read_text(encoding="utf-8")  # a red run prints only the log path
    assert "--fetch skipped: the command failed" in cp.both + log
    assert "EACCES" not in cp.both + log
    assert leftovers(tmp_path) == []


def test_base_rerun_of_a_remote_full_command_fetches_its_report(tmp_path, monkeypatch):
    full = "maxapp remote --timeout 40 'fakerunner tests/a_test.sh --outputFile.junit={junit}'"
    remote_project(tmp_path, {"language": "other", "test": full, "lock": False})
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_MAXAPP_LOG", str(tmp_path / "maxapp.log"))
    got = run_tests.run_base_tests(SimpleNamespace(limit=None), tmp_path, tmp_path, ["tests/a_test.sh"])
    assert not isinstance(got, int), got
    _skipped, counts, _seconds, host, ran = got
    assert host == "remote"
    assert counts == {"passed": 2, "failed": 0, "skipped": 0}
    assert ran.startswith("maxapp remote --fetch .superlite-junit-")
    assert leftovers(tmp_path) == []


def test_tools_md_row_names_the_in_tree_report():
    rows = (SCRIPTS.parents[2] / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
    at = next(i for i, r in enumerate(rows) if r.startswith("| `testcmd` remote test_file (#1147) |"))
    row = rows[at + 1]
    assert row.startswith("| `run_tests` remote {junit} (#1169) |")
    for text in ("`.superlite-junit-<12 hex>.xml`", "`--fetch", "exited 0", "printed output", "--base-skips"):
        assert text in row, text


# ---- a seeded .superlite/test-cmd.json follows the main checkout's file unless edited (#638) ----
@pytest.fixture
def seed_pair(tmp_path, monkeypatch):
    main, wt = tmp_path / "main", tmp_path / "wt"
    for d in (main, wt):
        (d / ".superlite").mkdir(parents=True)
    monkeypatch.setattr(testcmd, "_main_checkout_root", lambda root: main if testcmd.Path(root) == wt else None)
    return main, wt


def put(d, name, text):
    (d / ".superlite" / name).write_text(text)


@pytest.mark.parametrize("wt_cmd, seeded, main_cmd, runs, note", [
    ('{"test": "old"}', '{"test": "old"}', '{"test": "new"}', "new", "changed since it was seeded"),
    ('{"test": "mine"}', '{"test": "old"}', '{"test": "new"}', "mine", "is the one that runs"),
    ('{"test": "mine"}', None, '{"test": "new"}', "mine", "differs from the main checkout's"),
    ('{"test": "old"}', '{"test": "old"}', "not json", "old", None),
])
def test_seeded_copy_follows_main(seed_pair, wt_cmd, seeded, main_cmd, runs, note):
    main, wt = seed_pair
    put(wt, "test-cmd.json", wt_cmd)
    put(main, "test-cmd.json", main_cmd)
    if seeded is not None:
        put(wt, "test-cmd.seeded", seeded)
    cfg, src, origin = testcmd.config_source(wt)
    assert cfg["test"] == runs
    if runs == "new":
        assert (src, origin) == ("test-cmd.json", str(main / testcmd.CONFIG))
        assert str(main / testcmd.CONFIG) in testcmd.seed_note(wt)
    if note:
        assert note in testcmd.seed_note(wt)


def test_seed_note_empty_when_same_main_or_no_copy(seed_pair):
    main, wt = seed_pair
    assert testcmd.seed_note(wt) == ""
    put(wt, "test-cmd.json", '{"test": "a"}')
    put(main, "test-cmd.json", '{"test": "a"}')
    assert testcmd.seed_note(wt) == "" and testcmd.seed_note(main) == ""


def test_record_seed(tmp_path, capsys):
    wt = tmp_path / "wt"
    (wt / ".superlite").mkdir(parents=True)
    assert testcmd.record_seed(wt) is False and not (wt / testcmd.SEEDED).exists()
    put(wt, "test-cmd.json", '{"test": "a"}\n')
    assert testcmd.record_seed(wt) is True
    assert (wt / testcmd.SEEDED).read_bytes() == b'{"test": "a"}\n'
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", "")


def seeded_worktree(tmp_path, wt_text):
    main, wt = tmp_path / "main", tmp_path / "wt"
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "PATH": os.environ["PATH"], "HOME": str(tmp_path)}

    def g(*a):
        subprocess.run(["git", *a], cwd=main, env=env, check=True, capture_output=True)
    main.mkdir()
    g("init", "-q")
    g("commit", "-q", "--allow-empty", "-m", "i")
    g("worktree", "add", "-q", str(wt))
    for d in (main, wt):
        (d / ".superlite").mkdir(exist_ok=True)
    put(main, "test-cmd.json", '{"test": "echo main"}')
    put(wt, "test-cmd.json", wt_text)
    return main, wt, env


def test_testcmd_cli_prints_seed_note(tmp_path):
    _main, wt, env = seeded_worktree(tmp_path, '{"test": "echo mine"}')
    r = subprocess.run([sys.executable, str(ENTRY), TESTCMD, "--root", str(wt)], capture_output=True, text=True, env=env)
    assert r.stderr.strip().startswith("testcmd: this worktree's .superlite/test-cmd.json differs")
    out = json.loads(r.stdout)
    assert out["command"] == "echo mine" and out["source"] == "test-cmd.json" and out["origin"] == testcmd.CONFIG


def test_write_in_seeded_worktree_refuses(tmp_path):
    main, wt, env = seeded_worktree(tmp_path, '{"test": "echo main"}')
    before = [(d / ".superlite" / "test-cmd.json").read_bytes() for d in (main, wt)]
    r = subprocess.run([sys.executable, str(ENTRY), TESTCMD, "--root", str(wt), "--write", "--test", "x"], capture_output=True, text=True, env=env)
    assert r.returncode == 2 and "already sets the test command" in r.stderr, r.stdout + r.stderr
    assert before == [(d / ".superlite" / "test-cmd.json").read_bytes() for d in (main, wt)]


# ---- #1648: testcmd and suite_stamp read the ship tool name: marker, PATH lookup, `<tool> test`, stamp folder ----
def fake_tool(tmp_path, monkeypatch, name):
    fake_bin(tmp_path, "exit 0", name)
    monkeypatch.setenv("PATH", str(tmp_path / "bin") + os.pathsep + os.environ.get("PATH", ""))


def tool_app(tmp_path, marker):
    root = tmp_path / "app"
    mk(root, "Package.swift", "// swift\n")
    mk(root, marker, "package=App\npackage_scheme=App\n")
    return root


def test_ship_tool_unset_ignores_marker(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_SHIP_TOOL", raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    fake_tool(tmp_path, monkeypatch, "maxapp")
    root = tool_app(tmp_path, ".maxapp")
    assert testcmd.detect_maxapp(root) is None
    assert testcmd.resolve(root)["command"] != "maxapp test"
    assert ss.green_base(root, "maxapp test", []) is None


def test_ship_tool_other_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    fake_tool(tmp_path, monkeypatch, "acme")
    root = tool_app(tmp_path, ".acme")
    assert testcmd.resolve(root)["command"] == "acme test"
    assert testcmd.is_maxapp_command("acme test --only X") and not testcmd.is_maxapp_command("maxapp test")
    assert testcmd.is_remote_command("acme remote --host h test") and not testcmd.is_remote_command("maxapp remote --host h test")
    form = testcmd.remote_test_file("acme remote --host h test", "x {files}")
    assert form is not None and form.startswith("acme remote --host h")
    assert testcmd.remote_test_file("maxapp remote --host h test", "x {files}") is None
    fetched = testcmd.remote_fetch("acme remote --host h test", "out")
    assert fetched is not None and "--fetch out" in fetched
    assert testcmd.remote_fetch("maxapp remote --host h test", "out") is None


def test_ship_tool_regex_escaped(monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "a.b")
    assert testcmd.is_maxapp_command("a.b test") and not testcmd.is_maxapp_command("axb test")
    assert ss.maxapp_test("a.b test") and not ss.maxapp_test("axb test")


def test_stamp_folder_follows_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SHIP_TOOL", "acme")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    root = tmp_path / "r"
    root.mkdir()

    def git(*a):
        return subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, check=True, env=env).stdout.strip()
    git("init", "-q")
    git("config", "user.email", "a@b")
    git("config", "user.name", "n")
    mk(root, "f.txt", "x")
    git("add", ".")
    git("commit", "-qm", "c")
    tree = git("rev-parse", "HEAD^{tree}")
    for folder in ("acme", "maxapp"):
        d = root / ".git" / folder / "test"
        d.mkdir(parents=True)
        if folder == "acme":
            (d / f"{tree}.macOS").write_text(f"tree={tree}\nplatform=macOS\ncommit=x\ntests=3\n", encoding="utf-8")
    got = ss.green_base(root, "acme test", [])
    assert got is not None and got["tests"] == 3 and "/acme/test/" in got["stamps"][0]


# ---- pytest SKIPPED lines in the short summary name the skipped tests by junit id (#974) ----
SK_HEAD = "=========================== short test summary info ============================"


def sk_out(*lines, summary="1 passed, 4 skipped in 0.16s", before=()):
    return "\n".join([*before, ".ssss", SK_HEAD, *lines, summary]) + "\n"


def skipped_of(text, rc=0):
    return testcmd.parse_output(text, rc)["skipped_names"]


def test_skipped_names_from_unfolded_lines():
    text = sk_out("SKIPPED tests/a/test_x.py::test_s1 - Skipped: plain reason", "SKIPPED tests/a/test_x.py::TestC::test_m - Skipped",
                  "SKIPPED tests/a/test_x.py::test_p[a::b] - Skipped: a - b", "SKIPPED tests/a/test_x.py::test_bare")
    assert skipped_of(text) == ["tests/a/test_x.py::test_s1", "tests/a/test_x.py::test_m", "tests/a/test_x.py::test_p[a::b]", "tests/a/test_x.py::test_bare"]
    assert skipped_of(sk_out("SKIPPED tests/e2e/test_mod.py - Skipped: whole module")) == ["tests/e2e/test_mod.py::tests.e2e.test_mod"]
    text = sk_out("SKIPPED [2] tests/a/test_x.py:6: param skip", "SKIPPED [1] tests/a/test_x.py:3: plain reason")
    assert skipped_of(text) == [] and testcmd.parse_output(text, 0)["skipped"] == 4


def test_skipped_names_red_run_and_placement():
    r = testcmd.parse_output(sk_out("FAILED tests/a/test_y.py::test_f - assert 1 == 2", "SKIPPED tests/a/test_x.py::test_s1 - why",
                                    summary="1 failed, 1 skipped in 0.2s"), 1)
    assert r["skipped_names"] == ["tests/a/test_x.py::test_s1"] and r["names"] == ["tests/a/test_y.py::test_f"]
    text = sk_out("SKIPPED tests/a/test_x.py::test_s1 - why", before=["SKIPPED tests/a/test_x.py::test_early - printed by a test"])
    assert skipped_of(text) == ["tests/a/test_x.py::test_s1"]
    assert skipped_of("SKIPPED tests/a/test_x.py::test_s1 - why\n1 passed, 1 skipped in 0.1s\n") == []
    assert skipped_of("1 passed, 1 skipped in 0.1s\n") == []


def test_skipped_names_dedupe_and_cap_at_50():
    lines = [f"SKIPPED tests/a/test_x.py::test_{i} - r" for i in range(60)]
    lines.insert(1, "SKIPPED tests/a/test_x.py::TestC::test_0 - r")
    assert skipped_of(sk_out(*lines, summary="61 skipped in 1.0s")) == [f"tests/a/test_x.py::test_{i}" for i in range(50)]


def test_skipped_names_match_the_junit_ids(tmp_path):
    mk(tmp_path, "pkg/test_a.py", "import pytest\ndef test_ok(): pass\n@pytest.mark.skip(reason='plain reason')\ndef test_s1(): pass\n"
       "@pytest.mark.parametrize('x', [1, 'a::b'])\ndef test_p(x): pytest.skip('param skip')\nclass TestC:\n    def test_m(self): pytest.skip()\n")
    mk(tmp_path, "pkg/test_mod.py", "import pytest\npytest.skip('whole module', allow_module_level=True)\n")
    xml = tmp_path / "junit.xml"
    r = subprocess.run([sys.executable, "-m", "pytest", "pkg", "-q", "-rs", "--no-fold-skipped", "-p", "no:cacheprovider",
                        "-p", "no:xdist", f"--rootdir={tmp_path}", "-o", "junit_family=xunit1", f"--junitxml={xml}"],
                       cwd=tmp_path, capture_output=True, text=True, timeout=120)
    parsed = testcmd.parse_output(r.stdout + r.stderr, r.returncode)
    counts, _failures, _files = run_tests.merge_junit([xml])
    assert parsed["skipped"] == 5 and len(parsed["skipped_names"]) == 5
    assert sorted(parsed["skipped_names"]) == sorted(counts["skipped_tests"])


def test_docs_name_the_repo_command():
    text = (SCRIPTS.parents[2] / "docs" / "testing.md").read_text()
    assert "uv run --group dev python -m pytest tests -q -rfEs --no-fold-skipped -p no:cacheprovider -n 4" in text
    assert "`--no-fold-skipped` needs pytest 8.3 or newer." in text


# ---- Swift type scanning: brace depth (#510), multi-line attributes (#1371), strings and comments ----
KIT = FIXTURES / "xcode" / "kit" / "Tests" / "KitTests"
STRIP_P = "import Testing\n\nstruct ParserTests {\n    let s = %s\n    @Test func parse() {}\n}\n"


def kit_text(name):
    return (KIT / name).read_text()


@pytest.mark.parametrize("text, suites", [
    ("#if os(macOS)\n    @Suite(\"Name\")\n    @MainActor\n    struct X {\n        @Test func a() {}\n    }\n#endif\n", ["X"]),
    ("#if DEBUG\n    @Test func lone() {}\n#endif\n", ["lone()"]),
    ("@Suite(\n    .enabled(if: Flag.on)\n)\nstruct Name {\n    @Test func a() {}\n}\n", ["Name"]),
    ("@Suite(\n  .serialized\n) struct Name {\n  @Test func a() {}\n}\n", ["Name"]),
    ("@Suite(.serialized,\n  .tags(.x)) final class Old: XCTestCase {\n  func testA() {}\n}\n", ["Old"]),
    ('@Suite("a ( b")\nstruct S {\n  @Test func a() {}\n}\n', ["S"]),
    ("@Test func a() { #expect(\n  x == 1\n) }\nstruct After {\n  @Test func b() {}\n}\n", ["a()", "After"]),
    (STRIP_P % '"""\n}\n"""', ["ParserTests"]),
    (STRIP_P % "/*\n}\n*/", ["ParserTests"]),
    (STRIP_P % "/* a /* b */\n}\n*/", ["ParserTests"]),
    (STRIP_P % '#"""\n"""\n}\n"""#', ["ParserTests"]),
    ("struct ParserTests { // {}\n    @Test func parse() {}\n}\n", ["ParserTests"]),
    ("/*\nstruct FakeTests {\n    @Test func fake() {}\n}\n*/\nstruct RealTests {\n    @Test func real() {}\n}\n", ["RealTests"]),
    ('let doc = """\n@Test func fake() {}\n"""\n@Test func real() {}\n', ["real()"]),
    ('@Suite("Parser } tests")\nstruct ParserTests {\n    @Test func parse() {}\n}\n', ["ParserTests"]),
    ("#if DEBUG\nstruct ParserTests {\n    @Test func parse() {}\n}\n#endif\n", ["ParserTests"]),
    ("struct A {\n/* never closed\n    @Test func x() {}\n}\n", []),
])
def test_swift_suites_cases(text, suites):
    assert testcmd.swift_suites(text) == suites


def test_swift_suites_kit_fixtures():
    assert testcmd.swift_suites(kit_text("Indented.swift")) == ["HALInputCaptureTests"]
    assert testcmd.swift_suites(kit_text("Nested.swift")) == ["Outer"]
    assert testcmd.swift_suites(kit_text("SpokenTextTests.swift")) == ["SpokenTextTests", "freeFails()"]


@pytest.mark.parametrize("text, types", [
    ("struct A {\n  struct B {\n    @Test func x() {}\n  }\n}\n", [("A", 1, 5), ("B", 2, 4)]),
    ("#if os(macOS)\n    @Suite struct H {\n        @Test func c() {}\n    }\n#endif\n", [("H", 2, 4)]),
    ("struct One { @Test func a() {} }\n", [("One", 1, 1)]),
    ('struct S {\n  let t = "}"\n}\n', [("S", 1, 3)]),
    ("struct U {\n  func f() {}\n", [("U", 1, 2)]),
    ("@Test func a() { #expect(\n  x == 1\n) }\nstruct After {\n  @Test func b() {}\n}\n", [("After", 4, 6)]),
])
def test_swift_types(text, types):
    assert [tuple(t) for t in testcmd.swift_types(text)] == types


def test_only_testing_indented_and_stripped_files(tmp_path):
    mk(tmp_path, "Package.swift", 'let p = [.testTarget(name: "MediaTests")]\n')
    mk(tmp_path, "Tests/MediaTests/HAL.swift", kit_text("Indented.swift"))
    notes: list = []
    assert testcmd.only_testing(["Tests/MediaTests/HAL.swift"], str(tmp_path), notes) == "-only-testing:MediaTests/HALInputCaptureTests"
    assert notes == []
    mk(tmp_path / "b", "Tests/AppTests/ParserTests.swift", STRIP_P % '"""\n}\n"""')
    assert testcmd.only_testing(["Tests/AppTests/ParserTests.swift"], tmp_path / "b") == "-only-testing:AppTests/ParserTests"


def test_strip_swift():
    src = 'let s = "a \\"}\\" \\(f("x")) b" // note }\nlet t = 1\n'
    out = testcmd.strip_swift(src)
    assert len(out) == len(src) and out.count("\n") == 2 and out.splitlines()[1] == "let t = 1"
    assert "note" not in out and out.startswith('let s = "')
    assert testcmd.strip_swift('let a = "\\(")")" + "}"\n}\n') == 'let a = "      " + " "\n}\n'
    assert testcmd.strip_swift("a // c\r}\r") == "a     \r}\r"


def select_app(tmp_path, monkeypatch):
    fake_maxapp(tmp_path, monkeypatch)
    root = tmp_path / "app"
    (root / "Sources" / "App").mkdir(parents=True)
    mk(root, "Package.swift", '// swift\n.testTarget(name: "AppTests")\n')
    mk(root, "Tests/AppTests/ATests.swift", "struct ATests {\n  @Test func a() {}\n}\n")
    config(root, language="swift", test="maxapp test {only_testing}")
    return root


def test_test_target_folder_maps_to_target(tmp_path, monkeypatch):
    root = select_app(tmp_path, monkeypatch)
    for p in ("Tests/AppTests", "Tests/AppTests/"):
        command = testcmd.resolve(root, [p])["command"]
        assert "--only AppTests" in command and "/ATests" not in command
        assert testcmd.unfiltered_paths(root, [p]) == []
    assert testcmd.unfiltered_paths(root, ["Sources/App"]) == ["Sources/App"]


# ---- testcmd owns the one Swift -only-testing mapping: target membership from the Xcode project and Package.swift (#431) ----
PBX = """// !$*UTF8*$!
{
    archiveVersion = 1;
    classes = {
    };
    objectVersion = 77;
    objects = {

/* Begin PBXBuildFile section */
        C1 /* FooTests.swift in Sources */ = {isa = PBXBuildFile; fileRef = F1 /* FooTests.swift */; };
        C2 /* ContentView.swift in Sources */ = {isa = PBXBuildFile; fileRef = F2 /* ContentView.swift */; };
        C3 /* Shared.swift in Sources */ = {isa = PBXBuildFile; fileRef = F3 /* Shared.swift */; };
/* End PBXBuildFile section */

/* Begin PBXFileReference section */
        F1 /* FooTests.swift */ = {isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = FooTests.swift; sourceTree = "<group>"; };
        F2 /* ContentView.swift */ = {isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = ContentView.swift; sourceTree = "<group>"; };
        F3 /* Shared.swift */ = {isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = Support/Shared.swift; sourceTree = SOURCE_ROOT; };
        F4 /* App.app */ = {isa = PBXFileReference; explicitFileType = wrapper.application; path = App.app; sourceTree = BUILT_PRODUCTS_DIR; };
/* End PBXFileReference section */

/* Begin PBXFileSystemSynchronizedRootGroup section */
        S1 /* Snapshots */ = {isa = PBXFileSystemSynchronizedRootGroup; path = Snapshots; sourceTree = "<group>"; };
/* End PBXFileSystemSynchronizedRootGroup section */

/* Begin PBXGroup section */
        G0 = {
            isa = PBXGroup;
            children = (
                G1 /* App */,
                G2 /* Tests */,
            );
            sourceTree = "<group>";
        };
        G1 /* App */ = {
            isa = PBXGroup;
            children = (
                F2 /* ContentView.swift */,
            );
            path = App;
            sourceTree = "<group>";
        };
        G2 /* Tests */ = {
            isa = PBXGroup;
            children = (
                G3 /* Unit Tests */,
                S1 /* Snapshots */,
            );
            path = Tests;
            sourceTree = "<group>";
        };
        G3 /* Unit Tests */ = {
            isa = PBXGroup;
            children = (
                F1 /* FooTests.swift */,
            );
            name = "Unit Tests";
            path = Unit;
            sourceTree = "<group>";
        };
/* End PBXGroup section */

/* Begin PBXNativeTarget section */
        A1 /* App */ = {
            isa = PBXNativeTarget;
            buildPhases = (
                B1 /* Sources */,
            );
            name = App;
            productReference = F4 /* App.app */;
            productType = "com.apple.product-type.application";
        };
        A2 /* AppTests */ = {
            isa = PBXNativeTarget;
            buildPhases = (
                B2 /* Sources */,
            );
            name = AppTests;
            productType = "com.apple.product-type.bundle.unit-test";
        };
        A3 /* App SnapshotTests */ = {
            isa = PBXNativeTarget;
            buildPhases = (
                B3 /* Sources */,
            );
            fileSystemSynchronizedGroups = (
                S1 /* Snapshots */,
            );
            name = "App SnapshotTests";
            productType = "com.apple.product-type.bundle.unit-test";
        };
/* End PBXNativeTarget section */

/* Begin PBXProject section */
        P0 /* Project object */ = {
            isa = PBXProject;
            mainGroup = G0;
            projectDirPath = "";
            projectRoot = "";
            targets = (
                A1 /* App */,
                A2 /* AppTests */,
                A3 /* App SnapshotTests */,
            );
        };
/* End PBXProject section */

/* Begin PBXSourcesBuildPhase section */
        B1 /* Sources */ = {isa = PBXSourcesBuildPhase; files = (C2 /* ContentView.swift in Sources */, ); };
        B2 /* Sources */ = {isa = PBXSourcesBuildPhase; files = (C1 /* FooTests.swift in Sources */, C3 /* Shared.swift in Sources */, ); };
        B3 /* Sources */ = {isa = PBXSourcesBuildPhase; files = ( ); };
/* End PBXSourcesBuildPhase section */
    };
    rootObject = P0 /* Project object */;
}
"""
XC_SUITE = "import XCTest\nfinal class {0}: XCTestCase {{\n    func testA() {{}}\n}}\n"
XC_FILES = {
    "Tests/Unit/FooTests.swift": XC_SUITE.format("FooTests"),
    "Tests/Unit/NewTests.swift": XC_SUITE.format("NewTests"),
    "Tests/Snapshots/Views/CardTests.swift": XC_SUITE.format("CardTests"),
    "App/ContentView.swift": "struct ContentView {}\n",
    "App/Model.swift": "struct Model {}\n",
    "Support/Shared.swift": "func shared() -> Int { 1 }\n",
}
CYCLE = ('{ objects = { G9 = { isa = PBXGroup; children = ( ); sourceTree = "<group>"; }; '
         'G0 = { isa = PBXGroup; children = ( G1 ); path = a; sourceTree = "<group>"; }; '
         'G1 = { isa = PBXGroup; children = ( G0, F1 ); path = b; sourceTree = "<group>"; }; '
         'F1 = { isa = PBXFileReference; path = X.swift; sourceTree = "<group>"; }; '
         'C1 = { isa = PBXBuildFile; fileRef = F1; }; B1 = { isa = PBXSourcesBuildPhase; files = ( C1 ); }; '
         'A1 = { isa = PBXNativeTarget; name = T; buildPhases = ( B1 ); productType = "com.apple.product-type.bundle.unit-test"; }; '
         'P0 = { isa = PBXProject; mainGroup = G9; }; }; rootObject = P0; }')
XC = "xcodebuild test -scheme App {only_testing}"
UNMAPPED = "App/ContentView.swift is not in a test target; running the unfiltered test command"


def xproject(root, sub=""):
    base = root / sub if sub else root
    mk(base, "App.xcodeproj/project.pbxproj", PBX)
    for rel, text in XC_FILES.items():
        mk(base, rel, text)
    return root


def xcode_cfg(tmp_path):
    root = xproject(tmp_path)
    config(root, language="swift", test=XC, test_file=XC)
    return root


def test_parse_plist_values():
    got = testcmd.parse_plist('// !$*UTF8*$!\n{ a = 1; b = "x \\"y\\""; /* c */ c = ( p, "q r", ); d = { e = <0fbd>; }; f = Sources/App.swift; }')
    assert got == {"a": "1", "b": 'x "y"', "c": ["p", "q r"], "d": {"e": "<0fbd>"}, "f": "Sources/App.swift"}


@pytest.mark.parametrize("text", ["{ a = 1; ", "{ a = ( 1, 2 ; }", "<<<<<<< HEAD\n{ a = 1; }", "{ a 1; }",
                                  '{ a = "open; }', "{ a = 1; } x", "{ a = 1; /* never closed }"])
def test_parse_plist_malformed_raises(text):
    with pytest.raises(ValueError):
        testcmd.parse_plist(text)


def test_membership_from_pbxproj(tmp_path):
    m = testcmd.swift_target_map(xproject(tmp_path))
    assert m["tests"] == {"AppTests", "App SnapshotTests"}
    assert m["files"]["Tests/Unit/FooTests.swift"] == {"AppTests"} and m["files"]["Support/Shared.swift"] == {"AppTests"}
    assert m["files"]["App/ContentView.swift"] == {"App"} and "App.app" not in m["files"]
    assert (m["dirs"]["Tests/Snapshots"], m["dirs"]["Tests/Unit"], m["dirs"]["App"]) == ({"App SnapshotTests"}, {"AppTests"}, {"App"})


@pytest.mark.parametrize("rel,want", [
    ("Tests/Unit/FooTests.swift", "AppTests"), ("Tests/Unit/NewTests.swift", "AppTests"), ("Tests/Unit/Helpers/Fake.swift", "AppTests"),
    ("Tests/Snapshots/Views/CardTests.swift", "App SnapshotTests"), ("Support/Shared.swift", "AppTests"),
    ("App/ContentView.swift", None), ("App/Model.swift", None), ("Docs/Readme.swift", None),
])
def test_owning_test_target_by_membership(tmp_path, rel, want):
    m = testcmd.swift_target_map(xproject(tmp_path))
    assert testcmd.owning_test_target(rel, m["tests"], m) == want


def test_owning_without_members_keeps_folder_rule():
    assert testcmd.owning_test_target("AppTests/FooTests.swift", {"AppTests"}) == "AppTests"
    assert testcmd.owning_test_target("Tests/Unit/FooTests.swift", {"AppTests"}) is None
    assert testcmd.owning_test_target("Tests/CoreTests/BarTests.swift", set()) == "CoreTests"


def test_only_testing_member_files_and_notes(tmp_path, capsys):
    root = xproject(tmp_path)
    assert testcmd.only_testing(["Tests/Unit/FooTests.swift", "Tests/Snapshots/Views/CardTests.swift"], root) == (
        "-only-testing:AppTests/FooTests '-only-testing:App SnapshotTests/CardTests'")
    notes: list = []
    assert testcmd.only_testing(["Tests/Unit/FooTests.swift", "App/ContentView.swift"], root, notes) is None
    assert notes == [UNMAPPED]
    notes = []
    assert testcmd.only_testing(["Support/Shared.swift"], root, notes) == "-only-testing:AppTests"
    assert notes == ["Support/Shared.swift declares no test suite; using -only-testing:AppTests"]
    capsys.readouterr()
    assert testcmd.only_testing(["App/Model.swift"], root) is None
    assert capsys.readouterr().err == "testcmd: App/Model.swift is not in a test target; running the unfiltered test command\n"
    assert testcmd.only_testing([]) == ""


def test_only_testing_free_function_and_target_less(tmp_path):
    mk(tmp_path, "Tests/KitTests/FreeTests.swift", "import Testing\n@Test func adds() {}\n")
    assert testcmd.only_testing(["Tests/KitTests/FreeTests.swift"], tmp_path) == "'-only-testing:KitTests/adds()'"
    mk(tmp_path, "FooTests.swift", XC_SUITE.format("FooTests"))
    assert testcmd.only_testing(["FooTests.swift"], tmp_path, []) is None


def test_nested_project_paths_and_search_depth(tmp_path):
    xproject(tmp_path, "ios")
    m = testcmd.swift_target_map(tmp_path)
    assert testcmd.owning_test_target("ios/Tests/Unit/FooTests.swift", m["tests"], m) == "AppTests"
    assert testcmd.owning_test_target("ios/App/ContentView.swift", m["tests"], m) is None
    assert testcmd.only_testing(["ios/Tests/Unit/FooTests.swift"], tmp_path) == "-only-testing:AppTests/FooTests"
    deep = tmp_path / "d"
    xproject(deep, "apps/ios")
    for skip in (".build/dep", "node_modules/pkg", "Pods/Dep", "DerivedData/Dep", "a/b/c"):
        mk(deep, f"{skip}/Package.swift", '.testTarget(name: "DepTests")\n')
    assert testcmd.swift_test_targets(deep) == {"AppTests", "App SnapshotTests"}


def test_package_test_target_path(tmp_path):
    mk(tmp_path, "Kit/Package.swift", 'let package = Package(name: "Kit", targets: [\n    .target(name: "Kit", path: "Sources/KitCore"),\n'
       '    // .testTarget(name: "OldTests"),\n    .testTarget(\n        name: "KitTests",\n'
       '        dependencies: ["Kit", .product(name: "Nimble", package: "Nimble")],\n        path: "Tests/Unit"\n    ),\n'
       '    .testTarget(name: "KitUITests", dependencies: ["Kit"]),\n])\n')
    m = testcmd.swift_target_map(tmp_path)
    assert m["tests"] == {"KitTests", "KitUITests"}
    assert m["dirs"]["Kit/Tests/Unit"] == {"KitTests"} and m["dirs"]["Kit/Tests/KitUITests"] == {"KitUITests"}
    assert testcmd.owning_test_target("Kit/Tests/Unit/ParserTests.swift", m["tests"], m) == "KitTests"


def test_generated_project_ignored_by_git_is_read(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    mk(tmp_path, ".gitignore", "*.xcodeproj/\n")
    mk(tmp_path, "project.yml", "name: App\n")
    assert testcmd.only_testing(["Tests/Unit/NewTests.swift"], xproject(tmp_path)) == "-only-testing:AppTests/NewTests"


def test_unparsable_pbxproj_and_group_cycle(tmp_path):
    mk(tmp_path, "App.xcodeproj/project.pbxproj", "<<<<<<< HEAD\n{\n")
    mk(tmp_path, "Tests/KitTests/FooTests.swift", XC_SUITE.format("FooTests"))
    assert testcmd.swift_test_targets(tmp_path) == set()
    assert testcmd.only_testing(["Tests/KitTests/FooTests.swift"], tmp_path) == "-only-testing:KitTests/FooTests"
    mk(tmp_path / "c", "A.xcodeproj/project.pbxproj", CYCLE)
    m = testcmd.swift_target_map(tmp_path / "c")
    assert m["tests"] == {"T"} and m["files"] == {} and m["dirs"] == {}


def test_resolve_unmapped_runs_unfiltered(tmp_path, capsys):
    root = xcode_cfg(tmp_path)
    assert testcmd.resolve(root, ["App/ContentView.swift"])["command"] == "xcodebuild test -scheme App "
    assert f"testcmd: {UNMAPPED}" in capsys.readouterr().err
    notes: list = []
    spec = testcmd.resolve(root, ["Tests/Unit/FooTests.swift"], notes=notes)
    assert spec["command"] == "xcodebuild test -scheme App -only-testing:AppTests/FooTests" and notes == []
    assert capsys.readouterr().err == ""


def test_cli_fast_uses_target_ids(tmp_path):
    root = xproject(tmp_path)
    config(root, language="swift", test="xcodebuild test -scheme App", test_file=XC)
    r = subprocess.run([sys.executable, str(ENTRY), TESTCMD, "--root", str(root), "--fast", "Tests/Snapshots/Views/CardTests.swift"],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["command"] == "xcodebuild test -scheme App '-only-testing:App SnapshotTests/CardTests'"


def test_dot_slash_and_dotdot_paths_are_normalized(tmp_path):
    mk(tmp_path, "Package.swift", '.testTarget(name: "KitTests", path: "Spec")\n')
    mk(tmp_path, "Spec/ATests.swift", "final class ATests: XCTestCase {}\n")
    for p in ("./Spec/ATests.swift", "Spec/../Spec/ATests.swift"):
        assert testcmd.only_testing([p], tmp_path, []) == "-only-testing:KitTests/ATests"


# ---- testcmd.unfiltered_paths names the paths a --fast resolve would widen to the unfiltered suite (#1119) ----
def test_unfiltered_paths(tmp_path, capsys):
    root = xcode_cfg(tmp_path)
    assert testcmd.unfiltered_paths(root, ["Tests/Unit/FooTests.swift", "Support/Shared.swift", "App/Model.swift"]) == ["App/Model.swift"]
    assert testcmd.unfiltered_paths(root, ["b.swift", "a.swift", "b.swift"]) == ["b.swift", "a.swift", "b.swift"]
    out = capsys.readouterr()
    assert out.err == "" and out.out == ""
    assert testcmd.resolve(root, ["App/ContentView.swift"])["command"] == "xcodebuild test -scheme App "
    assert UNMAPPED in capsys.readouterr().err
    py = tmp_path / "py"
    config(py, language="python", test="pytest", test_file="pytest {files}")
    assert testcmd.unfiltered_paths(py, ["tests/test_a.py"]) == []
    assert testcmd.unfiltered_paths(tmp_path / "none", ["a.swift"]) == []


def test_unfiltered_names_drops_suite_less_source(tmp_path):
    mk(tmp_path, "Package.swift", '.target(name: "App")\n.testTarget(name: "AppTests")\n')
    mk(tmp_path, "Sources/App/Model.swift", "struct Model {}\n")
    mk(tmp_path, "Tests/AppTests/FooTests.swift", "import XCTest\nfinal class FooTests: XCTestCase {}\n")
    config(tmp_path, language="swift", test="swift test --filter {names}", test_file="swift test --filter {names}")
    assert testcmd.unfiltered_paths(tmp_path, ["Sources/App/Model.swift"]) == ["Sources/App/Model.swift"]
    assert testcmd.unfiltered_paths(tmp_path, ["Tests/AppTests/FooTests.swift"]) == []


# ---- #475: task_command, verify_paths, unrunnable ----
PY_SPEC = {"language": "python", "python": True}


@pytest.mark.parametrize("note, cmd", [
    ("fast cmd=bash tests/hooks/test.sh", "bash tests/hooks/test.sh"), ("fast", None),
    ("fast cmd=`bash x/test.sh -q`", "bash x/test.sh -q"), ("fast mycmd=x", None), ("slow cmd=  ", None),
])
def test_task_command(note, cmd):
    assert testcmd.task_command(note) == cmd


def test_verify_paths_and_unrunnable():
    assert testcmd.verify_paths(["src/a.py", "tests/test_a.py", "docs/a.md"]) == ["tests/test_a.py"]
    assert testcmd.verify_paths(["hooks/x", "src/x_test.go"]) == ["src/x_test.go"]
    assert testcmd.verify_paths(["README.md", "tests/fixtures/a.json"]) == []
    assert testcmd.verify_paths(["tests/hooks/test.sh", "hooks/h.sh"]) == ["tests/hooks/test.sh"]
    assert testcmd.unrunnable(PY_SPEC, ["tests/hooks/test.sh", "tests/test_a.py"]) == ["tests/hooks/test.sh"]
    assert testcmd.unrunnable({"language": "go", "python": False}, ["x_test.go"]) == []
    assert testcmd.unrunnable(None, ["t.sh"]) == []
    assert testcmd.unrunnable(PY_SPEC, ["tests/*.sh"]) == ["tests/*.sh"]
    assert testcmd.unrunnable(PY_SPEC, ["tests/data.json", "tests/dir/"]) == []
    assert testcmd.unrunnable({"language": "typescript", "python": False}, ["t/a.test.ts", "t/b.sh"]) == ["t/b.sh"]


# ---- #1092: python -m unittest's `Ran N tests` and its OK / FAILED verdict, summed over chained runs ----
EQ, SEP = "=" * 70, "-" * 70
UT_GREEN = f"......\n{SEP}\nRan 64 tests in 0.512s\n\nOK\n"
UT_MIXED = "\n".join([
    "FE.sxu", EQ, "ERROR: test_err (test_a.A.test_err)", SEP, "Traceback (most recent call last):",
    '  File "/p/t/test_a.py", line 5, in test_err', '    raise ValueError("x")', "ValueError: x", "",
    EQ, "FAIL: test_bad (test_a.A.test_bad)", SEP, "Traceback (most recent call last):",
    '  File "/p/t/test_a.py", line 4, in test_bad', "    self.assertEqual(1, 2)", "AssertionError: 1 != 2", "",
    EQ, "UNEXPECTED SUCCESS: test_xp (test_a.A.test_xp)", SEP, "Ran 6 tests in 0.002s", "",
    "FAILED (failures=1, errors=1, skipped=1, expected failures=1, unexpected successes=1)", ""])


@pytest.mark.parametrize("text, rc, want", [
    (UT_GREEN, 0, (64, 0, 0)),
    ("Ran 10 tests in 0.100s\n\nOK (skipped=2, expected failures=1)\n", 0, (7, 0, 3)),
    ("Ran 3 tests in 0.010s\n\nFAILED (errors=1)\n", 1, (2, 1, 0)),
    (UT_GREEN + "Ran 5 tests in 0.100s\n\nOK (skipped=1)\n", 0, (68, 0, 1)),
    (UT_GREEN + "Ran 4 tests in 0.100s\n\nFAILED (failures=2)\n", 1, (66, 2, 0)),
    ("Ran 9 tests in 0.100s\n\nOK\n============ 3 passed in 0.12s ============\n", 0, (3, 0, 0)),
])
def test_unittest_counts(text, rc, want):
    r = testcmd.parse_output(text, rc)
    assert triple(r) == want


def test_unittest_names_and_reasons():
    r = testcmd.parse_output(UT_GREEN, 0)
    assert r["counted"] is True and r["names"] == [] and r["empty"] == ""
    r = testcmd.parse_output(UT_MIXED, 1)
    assert triple(r) == (1, 3, 2)
    assert r["names"] == ["test_a.A.test_err", "test_a.A.test_bad", "test_a.A.test_xp"]
    assert r["reasons"]["test_a.A.test_err"] == ("ValueError: x", 0)
    assert r["reasons"]["test_a.A.test_bad"] == ("AssertionError: 1 != 2", 0)
    assert r["reasons"]["test_a.A.test_xp"] == ("unexpected success", 0)
    text = "\n".join([EQ, "FAIL: test_bad (pkg.mod.Case)", SEP, "AssertionError: no", "", SEP, "Ran 1 test in 0.001s", "", "FAILED (failures=1)", ""])
    r = testcmd.parse_output(text, 1)
    assert triple(r) == (0, 1, 0) and r["names"] == ["pkg.mod.Case.test_bad"]
    text = "\n".join([EQ, "FAIL: test_bad (pkg.mod.Case.test_bad)", SEP, "AssertionError: no", "", SEP, "Ran 2 tests in 0.001s", "", "OK", ""])
    r = testcmd.parse_output(text, 0)
    assert triple(r) == (2, 0, 0) and r["names"] == []


def test_unittest_no_tests_or_no_verdict():
    r = testcmd.parse_output(f"\n{SEP}\nRan 0 tests in 0.000s\n\nNO TESTS RAN\n", 5)
    assert r["counted"] is False and r["passed"] == 0 and r["empty"] == "Ran 0 tests in 0.000s"
    old = testcmd.parse_output(f"\n{SEP}\nRan 0 tests in 0.000s\n\nOK\n", 0)
    assert old["counted"] is False and old["empty"] == "Ran 0 tests in 0.000s"
    r = testcmd.parse_output("Ran 5 tests in 0.200s\nsomething else\n", 0)
    assert r["counted"] is False and r["passed"] == 0


UT_OK2 = "import unittest\nclass A(unittest.TestCase):\n    def test_a(self): pass\n    def test_b(self): pass\n"
UT_SKIP = "import unittest\nclass B(unittest.TestCase):\n    def test_c(self): pass\n    @unittest.skip('later')\n    def test_d(self): pass\n"
UT_BAD = "import unittest\nclass C(unittest.TestCase):\n    def test_bad(self): self.assertEqual(1, 2)\n"


def full_run(tmp_path, cfg):
    config(tmp_path, **cfg)
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") or k == "SUPERLITE_HOME"}
    env.update(DISK_FREE)
    cp = subprocess.run([sys.executable, str(ENTRY), RUN_TESTS, "--full"], cwd=tmp_path, capture_output=True, text=True, env=env, timeout=120)
    return cp, summary(tmp_path)


def test_real_unittest_through_run_tests(tmp_path):
    py = shlex.quote(sys.executable)
    for name, body in (("one", UT_OK2), ("two", UT_SKIP), ("three", UT_BAD)):
        mk(tmp_path / "g" if name != "three" else tmp_path / "r", f"{name}/test_{name}.py", body)
    cp, s = full_run(tmp_path / "g", {"language": "python", "test": f"{py} -m unittest discover -s one && {py} -m unittest discover -s two"})
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert (s["passed"], s["failed"], s["skipped"]) == (3, 0, 1) and "error" not in s
    cp, s = full_run(tmp_path / "r", {"language": "python", "test": f"{py} -m unittest discover -s three"})
    assert cp.returncode == 1
    assert s["failed"] == 1 and s["failures"] == ["-::test_three.C.test_bad: AssertionError: 1 != 2"]


# ---- #533: a user-level default test command, read when the project has no .superlite/test-cmd.json ----
MIXED_SWIFT = "final class AlphaTests: XCTestCase {\n  func testA() {}\n}\nclass BetaTests: XCTestCase {\n  func testB() {}\n}\n"
PLACER = {"test": "placer test", "test_file": "placer test {only_testing}"}


def user_file(tmp_path, monkeypatch, data):
    p = tmp_path / "home-config" / "test-cmd.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(p))
    return p


def xcode_app(tmp_path):
    root = tmp_path / "app"
    (root / "App.xcodeproj").mkdir(parents=True)
    mk(root, "Tests/KitTests/Mixed.swift", MIXED_SWIFT)
    return root


def test_conftest_isolates_the_user_file(monkeypatch, tmp_path):
    p = Path(os.environ["SUPERLITE_USER_TEST_CMD"])
    assert not p.exists() and ".config" not in p.parts
    monkeypatch.delenv("SUPERLITE_USER_TEST_CMD")
    assert testcmd.user_config_path() == Path.home() / ".config" / "superlite" / "test-cmd.json"
    assert testcmd.shown(testcmd.user_config_path()) == "~/.config/superlite/test-cmd.json"
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(tmp_path / "u.json"))
    assert testcmd.user_config_path() == tmp_path / "u.json"


def test_swift_user_default_full_and_fast(tmp_path, monkeypatch):
    p = user_file(tmp_path, monkeypatch, {"swift": PLACER})
    root = xcode_app(tmp_path)
    full = testcmd.resolve(root, [])
    assert (full["command"], full["source"], full["origin"], full["language"]) == ("placer test", "user", testcmd.shown(p), "swift")
    assert full["isolate"] is True and full["python"] is False
    fast = testcmd.resolve(root, ["Tests/KitTests/Mixed.swift"])
    assert fast["command"] == "placer test -only-testing:KitTests/AlphaTests -only-testing:KitTests/BetaTests"
    cp = run(TESTCMD, "--root", root)
    out = json.loads(cp.out)
    assert (out["origin"], out["source"], out["command"]) == (testcmd.shown(p), "user", "placer test")
    user_file(tmp_path, monkeypatch, {"swift": {**PLACER, "isolate": False}})
    assert testcmd.resolve(root, [])["isolate"] is False


def test_project_file_wins_over_user(tmp_path, monkeypatch):
    user_file(tmp_path, monkeypatch, {"swift": PLACER})
    root = xcode_app(tmp_path)
    config(root, language="swift", test="xcodebuild test -scheme X")
    r = testcmd.resolve(root, [])
    assert (r["command"], r["source"], r["origin"]) == ("xcodebuild test -scheme X", "test-cmd.json", ".superlite/test-cmd.json")


def test_main_checkout_file_wins_over_user(tmp_path, monkeypatch):
    user_file(tmp_path, monkeypatch, {"go": {"test": "placer go"}})
    main = tmp_path / "main"
    mk(main, "go.mod", "module m\n")
    r_git(main, "init", "-q")
    r_git(main, "add", "go.mod")
    r_git(main, "commit", "-qm", "init")
    wt = tmp_path / "wt"
    r_git(main, "worktree", "add", "-q", str(wt), "-b", "side")
    config(main, language="go", test="echo main")
    r = testcmd.resolve(wt, [])
    assert (r["command"], r["source"]) == ("echo main", "test-cmd.json")
    assert Path(r["origin"]) == (main / ".superlite" / "test-cmd.json").resolve()


def test_user_entries_by_language(tmp_path, monkeypatch):
    mk(tmp_path / "s", "Package.swift", "// swift-tools-version:5.9\n")
    r = testcmd.resolve(tmp_path / "s", [])
    assert (r["command"], r["source"], r["origin"]) == ("swift test --xunit-output {junit}", "markers", "detection")
    user_file(tmp_path, monkeypatch, {"python": {"test": "remote pytest"}})
    mk(tmp_path / "g", "go.mod", "module m\n")
    assert testcmd.resolve(tmp_path / "g", [])["command"] == "go test ./..."
    user_file(tmp_path, monkeypatch, {"python": {"test": "remote pytest", "test_file": "pytest {files}"}})
    mk(tmp_path / "p", "pyproject.toml", "[project]\n")
    r = testcmd.resolve(tmp_path / "p", ["tests/test_a.py"])
    assert (r["python"], r["command"], r["source"], r["language"]) == (False, "pytest tests/test_a.py", "user", "python")
    user_file(tmp_path, monkeypatch, {"rust": {"test": "placer cargo", "language": "other"}})
    assert testcmd.read_user_config("rust") == {"test": "placer cargo", "language": "rust"}
    assert testcmd.read_user_config("go") is None


@pytest.mark.parametrize("data, line", [
    ("{not json", "user test-cmd.json ignored ({shown}):"),
    ([1, 2], "needs a JSON object keyed by language"),
    ({"go": {"test_file": "x {files}"}}, "user test-cmd.json ignored for go ("),
])
def test_bad_user_file_is_ignored_with_a_line(tmp_path, monkeypatch, capsys, data, line):
    p = user_file(tmp_path, monkeypatch, data)
    mk(tmp_path, "go.mod", "module m\n")
    assert testcmd.resolve(tmp_path, [])["source"] == "markers"
    assert line.format(shown=testcmd.shown(p)) in capsys.readouterr().err


def test_missing_reason_names_the_user_file(tmp_path):
    root = tmp_path / "app"
    (root / "App.xcodeproj").mkdir(parents=True)
    r = testcmd.missing_reason(root)
    assert "{only_testing}" in r and f'or a "swift" entry in {testcmd.shown(testcmd.user_config_path())}' in r


# ---- #1302: `testcmd --write --test <pytest>` derives a `test_file`, so run_tests --fast keeps working ----
DERIVED = 'testcmd: "test_file" derived from the pytest "test", so --fast PATHS runs only them: '
WRITE_WARNING = ('testcmd: WARNING: "test" has no {files} and no "test_file", so run_tests --fast PATHS runs the whole command; '
                 "pass --test-file '<command> {files}'")


@pytest.mark.parametrize("command", [
    "uv run pytest -q", "uv run --group dev python -m pytest -q -n 4 -p no:cacheprovider", "pytest -k 'a or b'", "pytest",
    ".venv/bin/py.test -x --maxfail 2", "uv run --with pytest pytest -q", "pytest --maxfail=2 -m 'not slow'", "pytest -c pytest.ini",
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


def test_write_derives_or_keeps_test_file(tmp_path, no_user_file):
    cp = run(TESTCMD, "--root", tmp_path, "--write", "--test", "uv run pytest -q")
    assert cp.returncode == 0, cp.both
    assert saved(tmp_path) == {"test": "uv run pytest -q", "test_file": "uv run pytest -q {files}"}
    assert DERIVED + "uv run pytest -q {files}" in cp.err.splitlines() and "WARNING" not in cp.err
    assert testcmd.resolve(tmp_path, ["t.py"])["command"] == "uv run pytest -q t.py"
    k = tmp_path / "k"
    k.mkdir()
    cp = run(TESTCMD, "--root", k, "--write", "--test", "uv run pytest -q", "--test-file", "pytest {files}")
    assert cp.returncode == 0, cp.both
    assert saved(k)["test_file"] == "pytest {files}" and "derived" not in cp.both and "WARNING" not in cp.both


def test_write_warns_when_paths_dropped(tmp_path, no_user_file):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    for d in (a, b, c):
        d.mkdir()
    cp = run(TESTCMD, "--root", a, "--write", "--test", "make test")
    assert cp.returncode == 0 and saved(a) == {"test": "make test"} and WRITE_WARNING in cp.err.splitlines(), cp.both
    mk(b, "Makefile", "test:\n\ttrue\n")
    cp = run(TESTCMD, "--root", b, "--write")
    assert cp.returncode == 0 and WRITE_WARNING in cp.err.splitlines(), cp.both
    cp = run(TESTCMD, "--root", c, "--write", "--test", "make test ARGS={files}")
    assert cp.returncode == 0 and "WARNING" not in cp.err and "test_file" not in saved(c), cp.both


# ---- Swift Testing and XCTest output, xcodebuild filter, isolate flag ----
@pytest.mark.parametrize("text, rc, passed, failed, names", [
    ("✔ Test run with 12 tests in 3 suites passed after 0.5 seconds.", 0, 12, 0, []),
    ("✘ Test tagsSorted() failed after 0.1 seconds with 1 issue.\n✘ Test run with 5 tests in 1 suite failed after 0.2 seconds with 1 issue.",
     1, 4, 1, ["tagsSorted()"]),
    ("Test Case '-[KitTests.FooTests testBar]' failed (0.01 seconds).\nExecuted 1 test, with 1 failure (0 unexpected) in 0.0 (0.0) seconds\n"
     "Executed 3 tests, with 1 failure (0 unexpected) in 0.1 (0.1) seconds", 65, 2, 1, ["FooTests.testBar"]),
    ("\x1b[32m✔ Test run with 4 tests in 1 suite passed after 0.1 seconds.\x1b[0m\nExecuted 3 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds",
     0, 7, 0, []),
    ("passed=7 failed=0", 0, 7, 0, []), ("passed=5 failed=2", 1, 5, 2, []), ("Passed!  - Failed: 0, PASSED: 3", 0, 3, 0, []),
])
def test_xcode_output_counts(text, rc, passed, failed, names):
    r = testcmd.parse_output(text, rc)
    assert (r["passed"], r["failed"]) == (passed, failed) and (not names or r["names"] == names)


def test_xcode_bundles_summed():
    b = ("Test Suite 'All tests' started at 2026-01-01 10:00:00.000.\nTest Suite 'All tests' passed at 2026-01-01 10:00:00.001.\n"
         "\t Executed 0 tests, with 0 failures (0 unexpected) in 0.000 (0.000) seconds\n"
         "✔ Test run with {n} tests in 6 suites passed after 0.033 seconds.\n")
    r = testcmd.parse_output(b.format(n=119) + b.format(n=29), 0)
    assert (r["passed"], r["failed"]) == (148, 0)
    ex = "\t Executed {n} tests, with {f} failure{s} (0 unexpected) in 0.1 (0.1) seconds\n"
    a = "".join(f"Test Suite '{s}' passed at x.\n" + ex.format(n=2, f=0, s="s") for s in ("AFooTests", "A.xctest", "Selected tests"))
    b2 = "Test Case '-[B.FooTests testBar]' failed (0.01 seconds).\n" + "".join(
        f"Test Suite '{s}' failed at x.\n" + ex.format(n=3, f=1, s="") for s in ("FooTests", "B.xctest", "Selected tests"))
    r = testcmd.parse_output(a + b2, 65)
    assert (r["passed"], r["failed"]) == (4, 1)


def test_xcode_only_testing_placeholder_and_isolate(tmp_path):
    p = "Packages/Kit/Tests/CoreTests/LibraryTests.swift"
    assert testcmd.only_testing([p], tmp_path) == "-only-testing:CoreTests"
    config(tmp_path, language="swift", test="xcodebuild test -scheme X", test_file="xcodebuild test -scheme X {only_testing}")
    r = testcmd.resolve(tmp_path, [p])
    assert r["command"] == "xcodebuild test -scheme X -only-testing:CoreTests" and r["isolate"] is True
    for lang, want in [("swift", True), ("go", True), ("rust", True), ("csharp", True), ("python", False), ("javascript", False)]:
        config(tmp_path, language=lang, test="x")
        assert testcmd.resolve(tmp_path)["isolate"] is want, lang
    config(tmp_path, language="swift", test="x", isolate=False)
    assert testcmd.resolve(tmp_path)["isolate"] is False


def test_xcode_missing_reason_hint(tmp_path):
    (tmp_path / "App.xcodeproj").mkdir()
    r = testcmd.missing_reason(tmp_path)
    assert "xcodebuild test -scheme" in r and "{only_testing}" in r


def test_unknown_format_and_markers():
    r = testcmd.parse_output("done", 0)
    assert (r["passed"], r["failed"], r["counted"]) == (0, 0, False)
    assert testcmd.parse_output("done", 1)["failed"] == 1
    r = testcmd.parse_output("Foo.swift:3:5: error: cannot find 'Date' in scope\n** TEST FAILED **", 65)
    assert r["failed"] == 1 and r["error"] == "Foo.swift:3:5: error: cannot find 'Date' in scope" and r["marker"] == "** TEST FAILED **"
    r = testcmd.parse_output("1) frontend\n1 passed\n** TEST SUCCEEDED **", 0)
    assert (r["passed"], r["failed"], r["names"], r["error"], r["marker"]) == (1, 0, [], "", "** TEST SUCCEEDED **")


# ---- parse_output on real xcodebuild captures: crashes, skips, parallel testing, known issues (#510) ----
XCAP = FIXTURES / "xcode"


def xparse(name, rc):
    return testcmd.parse_output((XCAP / name).read_text(encoding="utf-8"), rc)


def test_xcode_capture_counts():
    r = xparse("swift_crash.txt", 65)
    assert triple(r) == (6, 1, 1) and r["names"] == ["b2() (crashed)"] and r["counted"] is True
    assert triple(xparse("swift_skip.txt", 0)) == (4, 0, 1)
    r = xparse("swift_parallel.txt", 65)
    assert triple(r) == (5, 7, 0)
    assert r["names"] == ["LegacyTests.testBad()", "freeFails()", "SpokenTextTests/named()", "Outer/Inner/deep()",
                          "SpokenTextTests/hugeLineIsLinear()", "SpokenTextTests/param(x:)", "OtherSwiftTests/bad()"]
    r = xparse("swift_serial_failures.txt", 65)
    assert triple(r) == (5, 7, 0) and "param(x:)" in r["names"] and "param(x:) with 2 test cases" not in r["names"]
    assert r["error"] == ""
    assert triple(xparse("swift_known_issues.txt", 0)) == (433, 0, 0)
    assert (lambda r: (r["passed"], r["failed"]))(xparse("xctest_two_suites.txt", 65)) == (4, 1)
    assert (lambda r: (r["passed"], r["failed"]))(xparse("swift_testing.txt", 0)) == (3, 0)
    assert (lambda r: (r["passed"], r["failed"]))(xparse("mixed_only_testing.txt", 65)) == (7, 1)


def test_xcode_line_counts():
    r = testcmd.parse_output("\u200b✘ Test a() failed after 0.1 seconds with 1 issue.\n✘ Test run with 2 tests in 1 suite failed after 0.1 seconds with 1 issue.", 1)
    assert triple(r) == (1, 1, 0) and r["names"] == ["a()"]
    t = "✔ Test a() passed after 0.1 seconds.\n✔ Test b() passed after 0.1 seconds.\n✘ Test c() failed after 0.1 seconds with 1 issue."
    assert triple(testcmd.parse_output(t, 1)) == (2, 1, 0)
    assert triple(testcmd.parse_output(t.split("\n✘")[0], 0)) == (2, 0, 0)
    err = "Foo.swift:3:5: error: cannot find 'Date' in scope"
    assert testcmd.parse_output(err + "\n** TEST FAILED **", 65)["error"] == err


# ---- xcodebuild -only-testing from declared suites ----
MODERN = "@Suite struct Parser {\n  @Test func a() {}\n}\nstruct Fixture { let x = 1 }\n@Test func free() {}\n"


@pytest.mark.parametrize("text, suites", [
    (MIXED_SWIFT, ["AlphaTests", "BetaTests"]),
    (MODERN, ["Parser", "free()"]),
    ("struct Implicit {\n  @Test func b() {}\n}\nextension AlphaTests {\n  func testMore() {}\n}\n", ["Implicit", "AlphaTests"]),
    ("@MainActor\nfinal class UITests: XCTestCase {\n  func testX() {}\n}\n@Suite(\"Named\")\npublic struct S {\n  @Test func t() {}\n}\n", ["UITests", "S"]),
    ("@Test(.tags(.fast)) func free() {}\nstruct One { @Test func a() {} }\nstruct Plain { let x = 1 }\n", ["free()", "One"]),
])
def test_swift_suites_declared(text, suites):
    assert testcmd.swift_suites(text) == suites


def test_only_testing_from_declared_suites(tmp_path, capsys):
    mk(tmp_path, "Tests/KitTests/Mixed.swift", MIXED_SWIFT)
    both = "-only-testing:KitTests/AlphaTests -only-testing:KitTests/BetaTests"
    assert testcmd.only_testing(["Tests/KitTests/Mixed.swift"], tmp_path) == both
    mk(tmp_path, "Tests/KitTests/Helpers.swift", "struct Fixture {}\n")
    assert testcmd.only_testing(["Tests/KitTests/Helpers.swift"], tmp_path) == "-only-testing:KitTests"
    assert "Tests/KitTests/Helpers.swift declares no test suite; using -only-testing:KitTests" in capsys.readouterr().err
    assert testcmd.only_testing(["Tests/KitTests/Gone.swift"], tmp_path) == "-only-testing:KitTests"
    assert "declares no test suite" in capsys.readouterr().err
    mk(tmp_path, "Tests/KitTests/A.swift", "final class AlphaTests: XCTestCase {\n}\n")
    mk(tmp_path, "Tests/KitTests/B.swift", "extension AlphaTests {\n  func testMore() {}\n}\n")
    assert testcmd.only_testing(["Tests/KitTests/A.swift", "Tests/KitTests/B.swift"], tmp_path) == "-only-testing:KitTests/AlphaTests"
    config(tmp_path, language="swift", test="xcodebuild test -scheme X", test_file="xcodebuild test -scheme X {only_testing}")
    assert testcmd.resolve(tmp_path, ["Tests/KitTests/Mixed.swift"])["command"] == f"xcodebuild test -scheme X {both}"


# ---- #550: the full-suite lock is per toolchain, so a long python suite does not stall a shell or Xcode project ----
TC_HOLDER = r'''import fcntl, json, os, sys, time
p = sys.argv[1]
os.makedirs(os.path.dirname(p), exist_ok=True)
fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX)
os.ftruncate(fd, 0)
os.write(fd, json.dumps({"pid": os.getpid(), "root": sys.argv[3], "task": None, "started": time.time() - 120}).encode())
print("held", flush=True)
time.sleep(float(sys.argv[2]))
'''


def tc_hold(toolchain, seconds, root="/elsewhere"):
    proc = subprocess.Popen([sys.executable, "-c", TC_HOLDER, str(run_tests.full_lock_path(toolchain)), str(seconds), root],
                            stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "held"
    return proc


def tc_stop(proc):
    proc.kill()
    proc.wait(timeout=10)
    proc.stdout.close()


def test_lock_toolchain_and_path(tmp_path, monkeypatch):
    lt = run_tests.lock_toolchain
    assert lt({"python": True}) == "python"
    assert lt({"python": False, "language": "swift", "command": "cd P && xcodebuild test -scheme X"}) == "xcode"
    assert lt({"python": False, "language": "shell", "command": "bash scripts/ci.sh lint"}) == "shell"
    assert lt({"python": False, "language": "Node.js", "command": "npm test"}) == "node-js"
    assert lt({"python": False, "command": "x"}) == "shell"
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "h"))
    assert run_tests.full_lock_path("xcode") == tmp_path / "h" / "locks" / "full-suite-xcode.lock"


@posix_lock
def test_two_toolchains_do_not_wait(tmp_path, monkeypatch, capsys, no_outer_lock):
    config(tmp_path, language="bash", test="echo 'Executed 1 tests, with 0 failures (0 unexpected) in 0.1 (0.1) seconds'")
    monkeypatch.chdir(tmp_path)
    proc = tc_hold("python", 60)
    try:
        assert run_tests.main(["--full", "--lock-wait", "5"]) == 0
    finally:
        tc_stop(proc)
    assert "waiting for" not in capsys.readouterr().err


@posix_lock
def test_same_toolchain_waits_and_names_age(tmp_path, monkeypatch, capsys, no_outer_lock):
    (tmp_path / ".superlite").mkdir()
    mk(tmp_path, "test_ok.py", "def test_ok():\n    assert True\n")
    mk(tmp_path, "pytest.ini", "[pytest]\n")
    monkeypatch.chdir(tmp_path)
    proc = tc_hold("python", 30)
    try:
        assert run_tests.main(["--full", "--lock-wait", "1"]) == 2
    finally:
        tc_stop(proc)
    err = capsys.readouterr().err
    assert f"waiting for the python full-suite lock (held by pid {proc.pid} in /elsewhere" in err
    assert "2 min ago" in err and "full-suite lock: still held by" in err


def lock_note(tmp_path, content):
    mine = tmp_path / ".superlite" / "test-summary-r1.json"
    mine.parent.mkdir(parents=True, exist_ok=True)
    mine.write_text("", encoding="utf-8")  # no summary yet: --wait times out and names the lock
    mine.with_suffix(".lockwait").write_text(json.dumps(content), encoding="utf-8")
    return run(RUN_TESTS, "--wait", str(mine), "--timeout", "1", cwd=tmp_path)


@posix_lock
def test_wait_names_live_holder_and_reads_old_note(tmp_path, no_outer_lock):
    proc = tc_hold("python", 60)
    try:
        w = lock_note(tmp_path, {"lock": str(run_tests.full_lock_path("python")), "holder": {"pid": 1}})
    finally:
        tc_stop(proc)
    assert f"held by pid {proc.pid}" in w.err and "python full-suite lock" in w.err, w.err
    w = lock_note(tmp_path / "old", {"pid": 4242, "root": "/x", "task": None, "started": time.time()})
    assert "held by pid 4242" in w.err, w.err


def test_wait_detail_expects_last_full_run(tmp_path):
    root = tmp_path / "other"
    mk(root, ".superlite/test-summary-full.json", json.dumps({"seconds": 600}))
    assert "its last full run took 10 min" in run_tests.wait_detail({"pid": 5, "root": str(root), "task": None, "started": time.time()})


# ---- #1076: every xcsift summary block of a run counts (`maxapp test` prints one for macOS, then one for iOS) ----
MAC = {"summary": {"linker_errors": 0, "failed_tests": 0, "passed_tests": 8284, "test_time": "84.1s", "errors": 0, "warnings": 50}, "status": "success"}
XS_IOS = {"summary": {"failed_tests": 0, "errors": 0, "linker_errors": 0, "warnings": 0, "passed_tests": 33, "test_time": "35.1s"}, "status": "success"}
NOISY_MAC = {"summary": {"linker_errors": 0, "failed_tests": 0, "passed_tests": 8335, "errors": 1, "warnings": 50},
             "errors": [{"file": "2026-11-23 13:49:54.993021+0100 xctest[69467:414404970] [error] CoreData",
                         "message": "Unable to create token NSXPCConnection."}],
             "status": "failed"}
IOS_RED = {"status": "failed", "summary": {"failed_tests": 1, "passed_tests": 32, "errors": 0, "warnings": 0, "linker_errors": 0},
           "failed_tests": [{"test": "SnapshotTests testHome", "message": "snapshot differs", "file": "/src/Tests/SnapshotTests.swift", "line": 12}]}
IOS_BUILD = {"status": "failed", "summary": {"failed_tests": 0, "errors": 1, "warnings": 0, "linker_errors": 0},
             "errors": [{"file": "/src/App/Foo.swift", "message": "cannot find 'bar' in scope", "line": 10}]}
FEEL_CRASH = {"status": "failed", "summary": {"failed_tests": 0, "passed_tests": 3, "errors": 1, "warnings": 0, "linker_errors": 0},
              "errors": [{"file": "ArchitectureTests/AppearanceTests.swift", "line": 14, "message": "'try!' expression unexpectedly raised an error"}]}
CRASH_ERR = "ArchitectureTests/AppearanceTests.swift:14: 'try!' expression unexpectedly raised an error"
BUILD_ERR = "/src/App/Foo.swift:10: cannot find 'bar' in scope"


def blocks_out(*objs):
    lines = ["command: maxapp test"]
    for o in objs:
        lines += dump(o).splitlines() + ["maxapp: next platform"]
    return lines


def xsift(lines, rc):
    return testcmd.xcsift_summary(lines, rc)


def test_xcsift_green_blocks_are_summed():
    r = xsift(blocks_out(MAC, XS_IOS), 0)
    assert triple(r) == (8317, 0, 0)
    assert r["counted"] is True and r["empty"] == "" and r["errors"] == [] and r["error"] == "" and r["names"] == []
    r = xsift(blocks_out(NOISY_MAC, XS_IOS), 0)
    assert triple(r) == (8368, 0, 0) and r["errors"] == [] and r["error"] == ""
    r = xsift(dump(NOISY_MAC).splitlines(), 0)
    assert triple(r) == (8335, 0, 0) and r["errors"] == []
    r = testcmd.parse_output("\n".join(blocks_out(MAC, XS_IOS)), 0)
    assert triple(r) == (8317, 0, 0) and r["format"] == "xcsift"


def test_xcsift_red_blocks():
    r = xsift(blocks_out(NOISY_MAC, IOS_RED), 1)
    assert triple(r) == (8367, 1, 0) and r["names"] == ["SnapshotTests testHome"] and r["errors"] == []
    assert r["reasons"] == {"SnapshotTests testHome": ("snapshot differs", 12)}
    assert r["sites"] == [("/src/Tests/SnapshotTests.swift", 12, "SnapshotTests testHome: snapshot differs")]
    r = xsift(blocks_out(MAC, IOS_BUILD), 0)
    assert triple(r) == (8284, 1, 0) and r["errors"] == [BUILD_ERR] and r["error"] == BUILD_ERR
    r = xsift(blocks_out(NOISY_MAC, FEEL_CRASH), 1)
    assert r["errors"] == [CRASH_ERR] and r["error"] == CRASH_ERR and triple(r) == (8338, 1, 0)
    r = xsift(dump(FEEL_CRASH).splitlines(), 0)
    assert triple(r) == (3, 1, 0) and r["errors"] == [CRASH_ERR]
    assert triple(xsift(blocks_out(MAC, XS_IOS), 65)) == (8317, 1, 0)
    r = xsift(blocks_out(IOS_RED, IOS_RED), 1)
    assert triple(r) == (64, 2, 0) and r["names"] == ["SnapshotTests testHome"] and len(r["sites"]) == 1
    assert triple(xsift(dump(IOS_RED).splitlines(), 1)) == (32, 1, 0)


def test_xcsift_many_blocks_all_count():
    t0 = time.monotonic()
    assert xsift(blocks_out(*[XS_IOS] * 300), 0)["passed"] == 9900
    assert time.monotonic() - t0 < 2.0


def full_cat(tmp_path, lines, rc=0):
    mk(tmp_path, "out.txt", "\n".join(lines) + "\n")
    cmd = "cat out.txt" if rc == 0 else f"cat out.txt; exit {rc}"
    return full_run(tmp_path, {"language": "bash", "test": cmd})


def test_run_tests_full_sums_blocks(tmp_path):
    cp, s = full_cat(tmp_path, blocks_out(NOISY_MAC, XS_IOS))
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert (s["passed"], s["failed"], s["failures"]) == (8368, 0, [])


# ---- #1091: xcsift errors[] entries that are console log lines never fail a run that exited 0 with no failed test ----
STAMP = "2026-11-20 15:04:16.527985+0100 xctest[86859:29490527] [error] CoreData"
TOKEN = "Unable to create token NSXPCConnection.  NSXPCStoreServerEndpointFactory 0x756e894c20 -newEndpointWithError returned error"
LOG = {"message": TOKEN, "file": f"\u200b\u200b{STAMP}"}
PLAIN = {"message": "[error] CoreData: Unable to create token"}
LBUILD = {"file": "/src/App/Foo.swift", "message": "cannot find 'bar' in scope", "line": 10}
FAILED_TEST = {"test": "ChatTests testSync", "message": "Expectation failed", "file": "/src/Tests/ChatTests.swift", "line": 3}


def block(passed=0, failed=0, errors=(), status=None, failed_tests=()):
    obj: dict = {"summary": {"failed_tests": failed, "passed_tests": passed, "errors": len(errors), "warnings": 0, "linker_errors": 0}}
    if errors:
        obj["errors"] = list(errors)
    if failed_tests:
        obj["failed_tests"] = list(failed_tests)
    obj["status"] = status or ("failed" if failed or errors else "success")
    return obj


def log_out(*objs):
    lines = ["command: maxapp test", "exit: 0", ""]
    for o in objs:
        lines += dump(o).splitlines()
    return lines


def test_log_line_errors_on_green_runs():
    r = xsift(log_out(block(7590, errors=[LOG])), 0)
    assert triple(r) == (7590, 0, 0) and r["errors"] == [] and r["error"] == ""
    assert r["log_lines"] == 1 and r["log_line"].startswith(f"{STAMP}: Unable to create token")
    r = xsift(log_out(block(7590, errors=[{**LOG, "line": 4}])), 0)
    assert r["failed"] == 0 and r["errors"] == [] and r["log_lines"] == 1
    r = xsift(log_out(block(7590), block(0, errors=[PLAIN], status="failed")), 0)
    assert triple(r) == (7590, 0, 0) and r["errors"] == [] and r["error"] == "" and r["empty"] == ""
    assert r["log_lines"] == 1 and r["log_line"] == PLAIN["message"]
    r = xsift(log_out(block(0, errors=[LOG], status="failed")), 0)
    assert triple(r) == (0, 0, 0) and r["counted"] is False and r["errors"] == [] and r["error"] == ""
    assert r["empty"] == "xcsift summary: 0 passed, 0 failed tests" and r["log_lines"] == 1
    r = xsift(log_out(block(5)), 0)
    assert "log_lines" not in r and "log_line" not in r


def test_log_line_errors_on_red_runs():
    r = xsift(log_out(block(0, errors=[{**LOG, "line": 4}, LBUILD], status="failed")), 1)
    assert r["failed"] == 1 and r["errors"] == [BUILD_ERR] and r["error"] == BUILD_ERR and r["log_lines"] == 1
    r = xsift(log_out(block(0, errors=[PLAIN], status="failed")), 1)
    assert r["failed"] == 1 and r["errors"] == [PLAIN["message"]] and "log_lines" not in r
    r = xsift(log_out(block(10, 1, failed_tests=[FAILED_TEST]), block(0, errors=[PLAIN], status="failed")), 0)
    assert r["failed"] >= 1 and r["errors"] == [PLAIN["message"]] and r["names"] == ["ChatTests testSync"]


def test_merge_parsed_sums_log_lines():
    a = {"passed": 1, "failed": 0, "skipped": 0, "names": [], "tail": [], "counted": True, "log_lines": 2, "log_line": "x"}
    b = {"passed": 1, "failed": 0, "skipped": 0, "names": [], "tail": [], "counted": True, "log_lines": 1, "log_line": "y"}
    m = testcmd.merge_parsed([("a", a), ("b", b)])
    assert m["log_lines"] == 3 and m["log_line"] == "x"
    plain = {k: v for k, v in a.items() if not k.startswith("log_")}
    assert "log_lines" not in testcmd.merge_parsed([("a", plain), ("b", dict(plain))])


def test_log_lines_through_run_tests(tmp_path):
    cp, s = full_cat(tmp_path / "g", log_out(block(7590, errors=[LOG, LOG])))
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert s["passed"] == 7590 and s["failed"] == 0 and not any("build error" in f for f in s["failures"])
    assert s["warning"].startswith("xcsift listed 2 console log line(s) under errors[], not counted as failures: ")
    assert "run_tests: WARNING: xcsift listed 2 console log line(s)" in cp.stderr
    cp, s = full_cat(tmp_path / "r", log_out(block(10, 1, errors=[LOG], failed_tests=[FAILED_TEST])), rc=1)
    assert cp.returncode == 1
    assert s["failed"] == 1 and not any("CoreData" in f or "build error" in f for f in s["failures"])


# --- from test_testcmd_importers_aliases_1783.py --------------------------------------------------------------
# #1783: testcmd.importers follows tsconfig/jsconfig paths aliases, baseUrl and workspace package names.



def project(tmp_path, files, cfg=TS_CFG):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg))
    for name, body in files.items():
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body if isinstance(body, str) else json.dumps(body))
    return str(tmp_path)


def paths_cfg(paths, **opts):
    return {"compilerOptions": {"paths": paths, **opts}}


def test_keys_examples(tmp_path):
    root = project(tmp_path, {"tsconfig.json": paths_cfg({"@/*": ["src/*"]}),
                              "packages/utils/package.json": {"name": "@acme/utils", "main": "dist/index.js"}})
    m = testcmd.JsModules(root)
    assert m.keys("./a", "test/x.test.ts") == ["test/a"]
    assert m.keys("@/lib/a", "test/x.test.ts") == ["src/lib/a"]
    assert m.keys("@acme/utils", "apps/web/test/u.test.ts") == ["packages/utils/dist/index.js", "packages/utils/index", "packages/utils/src/index"]
    assert m.keys("react", "test/x.test.ts") == []
    assert m.keys("/abs/a", "test/x.test.ts") == []


def test_paths_alias_star(tmp_path):
    root = project(tmp_path, {"tsconfig.json": paths_cfg({"@/*": ["src/*"]}), "src/lib/a.ts": "export {}\n",
                              "test/a.test.ts": 'import { a } from "@/lib/a"\n'})
    assert testcmd.importers(root, ["src/lib/a.ts"]) == {"src/lib/a.ts": ["test/a.test.ts"]}


def test_paths_with_base_url(tmp_path):
    root = project(tmp_path, {"tsconfig.json": paths_cfg({"~lib/*": ["lib/*"]}, baseUrl="src"),
                              "src/lib/a.ts": "export {}\n", "src/lib/b.ts": "export {}\n",
                              "test/a.test.ts": 'import a from "~lib/a"\n', "test/b.test.ts": 'import b from "lib/b"\n'})
    assert testcmd.importers(root, ["src/lib/a.ts"]) == {"src/lib/a.ts": ["test/a.test.ts"]}
    assert testcmd.importers(root, ["src/lib/b.ts"]) == {"src/lib/b.ts": ["test/b.test.ts"]}


def test_extends_and_jsonc(tmp_path):
    root = project(tmp_path, {"tsconfig.json": '// root\n{"extends": "./config/tsconfig.base.json", /* c */ "compilerOptions": {"strict": true,},}',
                              "config/tsconfig.base.json": paths_cfg({"#app/*": ["../src/*"]}),
                              "src/x.ts": "export {}\n", "test/x.test.ts": 'import x from "#app/x"\n'})
    assert testcmd.importers(root, ["src/x.ts"]) == {"src/x.ts": ["test/x.test.ts"]}


def test_longest_prefix_wins(tmp_path):
    root = project(tmp_path, {"tsconfig.json": paths_cfg({"@/*": ["src/*"], "@/lib/*": ["vendor/lib/*"]}),
                              "src/lib/a.ts": "export {}\n", "vendor/lib/a.ts": "export {}\n",
                              "test/a.test.ts": 'import a from "@/lib/a"\n'})
    assert testcmd.importers(root, ["src/lib/a.ts"]) == {"src/lib/a.ts": []}
    assert testcmd.importers(root, ["vendor/lib/a.ts"]) == {"vendor/lib/a.ts": ["test/a.test.ts"]}


def test_exact_alias_and_js_suffix(tmp_path):
    root = project(tmp_path, {"tsconfig.json": paths_cfg({"config": ["src/config/index.ts"], "#u/*": ["src/u/*"]}),
                              "src/config/index.ts": "export {}\n", "src/u/a.ts": "export {}\n",
                              "test/a.test.ts": 'import c from "config"\nimport a from "#u/a.js"\n'})
    assert testcmd.importers(root, ["src/config/index.ts"]) == {"src/config/index.ts": ["test/a.test.ts"]}
    assert testcmd.importers(root, ["src/u/a.ts"]) == {"src/u/a.ts": ["test/a.test.ts"]}


def test_nearest_config_and_references(tmp_path):
    root = project(tmp_path, {"tsconfig.json": paths_cfg({"@/*": ["other/*"]}),
                              "apps/web/tsconfig.json": {"files": [], "references": [{"path": "./tsconfig.app.json"}]},
                              "apps/web/tsconfig.app.json": paths_cfg({"@/*": ["./src/*"]}),
                              "apps/web/src/a.ts": "export {}\n", "other/a.ts": "export {}\n",
                              "apps/web/test/a.test.ts": 'import a from "@/a"\n'})
    assert testcmd.importers(root, ["apps/web/src/a.ts"]) == {"apps/web/src/a.ts": ["apps/web/test/a.test.ts"]}
    assert testcmd.importers(root, ["other/a.ts"]) == {"other/a.ts": []}


def test_jsconfig_paths(tmp_path):
    root = project(tmp_path, {"jsconfig.json": paths_cfg({"@/*": ["src/*"]}), "src/a.js": "export {}\n",
                              "test/a.test.js": 'import a from "@/a"\n'}, cfg={"language": "javascript", "test": "npx vitest run"})
    assert testcmd.importers(root, ["src/a.js"]) == {"src/a.js": ["test/a.test.js"]}


def test_broken_configs_ignored(tmp_path):
    root = project(tmp_path, {"tsconfig.json": "{", "packages/bad/package.json": "not json", "src/a.ts": "export {}\n",
                              "test/a.test.ts": 'import a from "../src/a"\nimport b from "@x/y"\n'})
    assert testcmd.importers(root, ["src/a.ts"]) == {"src/a.ts": ["test/a.test.ts"]}


def test_workspace_package_entry(tmp_path):
    root = project(tmp_path, {"packages/utils/package.json": {"name": "@acme/utils", "main": "dist/index.js"},
                              "packages/utils/src/index.ts": "export {}\n", "packages/utils/src/fmt.ts": "export {}\n",
                              "apps/web/test/u.test.ts": 'import u from "@acme/utils"\n',
                              "apps/web/test/fmt.test.ts": 'import f from "@acme/utils/fmt"\n'})
    assert testcmd.importers(root, ["packages/utils/src/index.ts"]) == {"packages/utils/src/index.ts": ["apps/web/test/u.test.ts"]}
    assert testcmd.importers(root, ["packages/utils/src/fmt.ts"]) == {"packages/utils/src/fmt.ts": ["apps/web/test/fmt.test.ts"]}


def test_workspace_exports_map(tmp_path):
    exports = {".": {"types": "./src/main.ts", "default": "./dist/main.js"}, "./button": "./src/button/Button.tsx", "./icons/*": "./src/icons/*.tsx"}
    srcs = ["packages/ui/src/main.ts", "packages/ui/src/button/Button.tsx", "packages/ui/src/icons/star.tsx"]
    files = {"packages/ui/package.json": {"name": "@acme/ui", "exports": exports}, "test/ui.test.ts":
             'import a from "@acme/ui"\nimport b from "@acme/ui/button"\nimport c from "@acme/ui/icons/star"\n'}
    files.update({s: "export {}\n" for s in srcs})
    root = project(tmp_path, files)
    assert testcmd.importers(root, srcs) == {s: ["test/ui.test.ts"] for s in srcs}


def test_fixture_package_json_skipped(tmp_path):
    root = project(tmp_path, {"test/fixtures/pkg/package.json": {"name": "fx", "main": "index.js"}, "test/fixtures/pkg/index.js": "",
                              "test/a.test.ts": 'import f from "fx"\n'})
    assert testcmd.JsModules(root).keys("fx", "test/a.test.ts") == []


def test_compact_reexport_forms(tmp_path):
    barrel = 'export*from"./a"\nexport{b}from\'./b\'\nexport*as ns from"./c"\nexport type{T}from"./d"\n'
    files = {"src/lib/index.ts": barrel, "test/lib.test.ts": 'import x from "../src/lib"\n'}
    files.update({f"src/lib/{n}.ts": "export {}\n" for n in "abcd"})
    root = project(tmp_path, files)
    for n in "abcd":
        assert testcmd.importers(root, [f"src/lib/{n}.ts"]) == {f"src/lib/{n}.ts": ["test/lib.test.ts"]}


def test_dot_root_extends_dir_keeps_relative_match(tmp_path, monkeypatch):
    root = project(tmp_path, {"tsconfig.json": {"extends": "./"}, "src/a.ts": "export {}\n",
                              "test/a.test.ts": 'import r from "react"\nimport a from "../src/a"\n'})
    monkeypatch.chdir(root)
    assert testcmd.importers(".", ["src/a.ts"]) == {"src/a.ts": ["test/a.test.ts"]}


def test_wildcard_target_normalized_after_substitution(tmp_path):
    root = project(tmp_path, {"tsconfig.json": paths_cfg({"pkg/*": ["src/*/../index.ts"]}), "src/group/index.ts": "export {}\n",
                              "test/a.test.ts": 'import m from "pkg/group/member"\n'})
    assert testcmd.JsModules(root).keys("pkg/group/member", "test/a.test.ts") == ["src/group/index.ts"]
    assert testcmd.importers(root, ["src/group/index.ts"]) == {"src/group/index.ts": ["test/a.test.ts"]}


def test_exact_alias_beats_earlier_wildcard(tmp_path):
    root = project(tmp_path, {"tsconfig.json": paths_cfg({"foo*": ["wild/*"], "foo": ["exact/index.ts"]}),
                              "exact/index.ts": "export {}\n", "test/a.test.ts": 'import f from "foo"\n'})
    assert testcmd.JsModules(root).keys("foo", "test/a.test.ts") == ["exact/index.ts"]


def test_absolute_manifest_target_never_probed(tmp_path, monkeypatch):
    root = project(tmp_path, {"packages/p/package.json": {"name": "p", "main": "/elsewhere/index.js", "module": "C:/x/i.js", "types": "C:\\x\\i.d.ts"},
                              "tsconfig.json": paths_cfg({"@/*": ["/abs/*"]})})
    m = testcmd.JsModules(root)
    probed = []
    monkeypatch.setattr(m, "_isfile", lambda rel: probed.append(rel) or False)
    keys = m.keys("p", "test/a.test.ts") + m.keys("@/z", "test/a.test.ts")
    m.closure(set(keys))
    assert not [k for k in keys + probed if k.startswith("/") or ":" in k]
    assert "packages/p/index" in keys


# --- from test_testcmd_importers_barrels_1783.py --------------------------------------------------------------
# #1783: testcmd.importers follows `export ... from` re-export chains (index.ts barrels).

LIB_TEST = 'import { a } from "../src/lib"\n'
BARREL = "export * from './a'\nexport { b } from \"./b\"\n"


def project_bar1783(tmp_path, files, cfg=TS_CFG):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg))
    for name, body in files.items():
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body if isinstance(body, str) else json.dumps(body))
    return str(tmp_path)


def lib(tmp_path, **extra):
    files = {"src/lib/index.ts": BARREL, "src/lib/a.ts": "export {}\n", "src/lib/b.ts": "export {}\n", "test/lib.test.ts": LIB_TEST}
    files.update(extra)
    return project_bar1783(tmp_path, files)


def test_closure_examples(tmp_path):
    root = project_bar1783(tmp_path, {"src/lib/index.ts": BARREL, "src/u/a.ts": "export {}\n"})
    m = testcmd.JsModules(root)
    assert m.file_of("src/lib") == "src/lib/index.ts"
    assert m.file_of("src/u/a.js") == "src/u/a.ts"
    assert m.closure({"src/lib"}) == {"src/lib", "src/lib/a", "src/lib/b"}


def test_barrel_export_star(tmp_path):
    root = lib(tmp_path)
    for s in ("src/lib/a.ts", "src/lib/b.ts", "src/lib/index.ts"):
        assert testcmd.importers(root, [s]) == {s: ["test/lib.test.ts"]}


def test_chain_two_levels_and_forms(tmp_path):
    root = project_bar1783(tmp_path, {"src/index.ts": "export * as lib from './lib'\n",
                              "src/lib/index.ts": "export type { T } from './types'\nexport {\n  c,\n} from './c.js'\n",
                              "src/lib/types.ts": "export {}\n", "src/lib/c.ts": "export {}\n",
                              "test/lib.test.ts": 'import x from "../src"\n'})
    for s in ("src/lib/types.ts", "src/lib/c.ts"):
        assert testcmd.importers(root, [s]) == {s: ["test/lib.test.ts"]}


def test_plain_import_in_barrel_not_followed(tmp_path):
    root = lib(tmp_path, **{"src/lib/index.ts": "import { a } from './a'\nexport { a }\nimport { z } from './z'\nexport const y = z\n",
                            "src/lib/z.ts": "export {}\n"})
    for s in ("src/lib/a.ts", "src/lib/z.ts"):
        assert testcmd.importers(root, [s]) == {s: []}


def test_reexport_cycle_terminates(tmp_path):
    root = project_bar1783(tmp_path, {"src/a/index.ts": "export * from '../b'\n", "src/b/index.ts": "export * from '../a'\nexport * from './leaf'\n",
                              "src/b/leaf.ts": "export {}\n", "test/lib.test.ts": 'import x from "../src/a"\n'})
    assert testcmd.importers(root, ["src/b/leaf.ts"]) == {"src/b/leaf.ts": ["test/lib.test.ts"]}


def test_barrel_through_alias_and_workspace(tmp_path):
    root = project_bar1783(tmp_path, {"packages/core/package.json": {"name": "@acme/core", "main": "src/index.ts"},
                              "packages/core/tsconfig.json": {"compilerOptions": {"paths": {"@core/*": ["./src/*"]}}},
                              "packages/core/src/index.ts": "export * from '@core/util'\n", "packages/core/src/util.ts": "export {}\n",
                              "apps/web/test/c.test.ts": 'import c from "@acme/core"\n'})
    assert testcmd.importers(root, ["packages/core/src/util.ts"]) == {"packages/core/src/util.ts": ["apps/web/test/c.test.ts"]}


def test_commented_and_string_reexports_ignored(tmp_path):
    root = lib(tmp_path, **{"src/lib/index.ts": "// export * from './x'\nconst s = \"export * from './y'\"\n",
                            "src/lib/x.ts": "export {}\n", "src/lib/y.ts": "export {}\n"})
    for s in ("src/lib/x.ts", "src/lib/y.ts"):
        assert testcmd.importers(root, [s]) == {s: []}


def test_deleted_member_still_maps(tmp_path):
    root = lib(tmp_path, **{"src/lib/index.ts": "export * from './gone'\n"})
    assert testcmd.importers(root, ["src/lib/gone.ts"]) == {"src/lib/gone.ts": ["test/lib.test.ts"]}


def test_affected_import_reason_for_barrel_member(tmp_path):
    root = project_bar1783(tmp_path, {"src/lib/index.ts": "export * from './parser'\n", "src/lib/parser.ts": "export {}\n",
                              "test/lib.test.ts": "import { run } from '../src/lib'\n"})
    assert testcmd.select_affected(root, ["src/lib/parser.ts"])["reasons"] == {"test/lib.test.ts": "import"}


def test_barrel_read_once(tmp_path, monkeypatch):
    root = lib(tmp_path)
    texts: dict[str, str] = {}
    cands = ["test/lib.test.ts"]
    testcmd.importers(root, ["src/lib/a.ts"], cands, texts)
    assert "src/lib/index.ts" in texts

    def boom(*a, **k):
        raise OSError("read again")

    monkeypatch.setattr(Path, "read_text", boom)
    assert testcmd.JsModules(root, texts).closure({"src/lib"}) == {"src/lib", "src/lib/a", "src/lib/b"}


# ---- #2015: bounded pytest discovery prioritizes tests/ and test/ ----
@pytest.mark.parametrize("test_dir", ("tests", "test"))
@pytest.mark.parametrize("reverse_order", (False, True))
def test_pytest_discovery_prioritizes_conventional_roots_2015(tmp_path, monkeypatch, test_dir, reverse_order):
    root = tmp_path / f"{test_dir}_{reverse_order}"
    for i in range(450):
        mk(root, f"aaa/f{i:03d}.txt", "x\n")
    mk(root, f"{test_dir}/test_ok.py", "def test_ok():\n    assert True\n")
    real_walk = os.walk

    def ordered_walk(top, *args, **kwargs):
        for dp, dns, fns in real_walk(top, *args, **kwargs):
            dns.sort(reverse=reverse_order)
            yield dp, dns, fns

    monkeypatch.setattr(os, "walk", ordered_walk)
    assert testcmd._has_pytest_files(root) is True
    det = testcmd.detect(root)
    assert det is not None and det["language"] == "python"
    spec = testcmd.resolve(root)
    assert spec is not None and spec["python"] is True and spec["source"] == "markers"
    cli = resolved(root)
    assert cli is not None and cli["language"] == "python" and cli["python"] is True


def test_pytest_discovery_root_noise_and_bounded_fallback_2015(tmp_path):
    # 450 unrelated files at root do not starve tests/
    noisy = tmp_path / "noisy_root"
    for i in range(450):
        mk(noisy, f"u{i:03d}.txt", "x\n")
    mk(noisy, "tests/test_ok.py", "def test_ok():\n    assert True\n")
    assert testcmd.detect(noisy)["language"] == "python"

    # fixture-only tests/ (450 files) does not starve test/ or root test_top.py
    fixture_starve = tmp_path / "fixture_starve"
    for i in range(450):
        mk(fixture_starve, f"tests/fix{i:03d}.json", "{}\n")
    mk(fixture_starve, "test/test_real.py", "def test_real():\n    assert True\n")
    assert testcmd.detect(fixture_starve)["language"] == "python"

    root_test = tmp_path / "root_test"
    for i in range(450):
        mk(root_test, f"aaa/u{i:03d}.txt", "x\n")
    mk(root_test, "test_top.py", "def test_top():\n    assert True\n")
    assert testcmd.detect(root_test)["language"] == "python"

    # directory-boundary threshold stops before entering a later subdir once seen > WALK_LIMIT
    bounded = tmp_path / "bounded"
    for i in range(450):
        mk(bounded, f"aaa/u{i:03d}.txt", "x\n")
    mk(bounded, "zzz/test_deep.py", "def test_deep():\n    assert True\n")
    assert testcmd.detect(bounded) is None
    assert testcmd.resolve(bounded) is None

    # a late match inside a single visited directory past 400 is still found
    late = tmp_path / "late"
    for i in range(450):
        mk(late, f"tests/u{i:03d}.txt", "x\n")
    mk(late, "tests/test_z.py", "def test_z():\n    assert True\n")
    assert testcmd.detect(late)["language"] == "python"


def test_pytest_discovery_unrelated_explicit_user_and_symlink_2015(tmp_path, monkeypatch):
    # unrelated-only tree still yields no command
    only_noise = tmp_path / "only_noise"
    for i in range(450):
        mk(only_noise, f"aaa/u{i:03d}.txt", "x\n")
        mk(only_noise, f"tests/d{i:03d}.txt", "x\n")
    assert testcmd.detect(only_noise) is None
    assert testcmd.resolve(only_noise) is None

    # explicit test-cmd.json still wins over tests/
    explicit = tmp_path / "explicit"
    for i in range(450):
        mk(explicit, f"aaa/u{i:03d}.txt", "x\n")
    mk(explicit, "tests/test_ok.py", "def test_ok():\n    assert True\n")
    config(explicit, language="shell", test="bash custom.sh", test_file="bash custom.sh {files}")
    spec = testcmd.resolve(explicit)
    assert spec["source"] == "test-cmd.json" and spec["command"] == "bash custom.sh"

    # markerless Python repo discovered via tests/ resolves user-level python config
    user_file = tmp_path / "user-test-cmd.json"
    user_file.write_text(json.dumps({"python": {"test": "custom-pytest", "test_file": "custom-pytest {files}"}}), encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(user_file))
    markerless = tmp_path / "markerless"
    for i in range(450):
        mk(markerless, f"aaa/u{i:03d}.txt", "x\n")
    mk(markerless, "tests/test_ok.py", "def test_ok():\n    assert True\n")
    spec = testcmd.resolve(markerless)
    assert spec["source"] == "user" and spec["command"] == "custom-pytest"

    # file or symlink named tests does not crash or follow symlinks
    sym_root = tmp_path / "sym_root"
    mk(sym_root, "tests", "not a dir\n")
    outside = tmp_path / "outside"
    mk(outside, "test_outside.py", "def test_out():\n    assert True\n")
    (sym_root / "test").symlink_to(outside)
    assert testcmd.detect(sym_root) is None

    # case-variant Tests/ is not double-scanned on case-insensitive filesystems
    case_root = tmp_path / "case_root"
    mk(case_root, "Tests/u001.txt", "x\n")
    visited: list[str] = []
    real_walk = os.walk

    def spy_walk(top, *args, **kwargs):
        visited.append(str(top))
        yield from real_walk(top, *args, **kwargs)

    monkeypatch.setattr(os, "walk", spy_walk)
    assert testcmd._has_pytest_files(case_root) is False
    assert visited == [str(case_root)]


# ---- #2018: diagnose bare {test_file} placeholder before runner launch ----
def test_test_file_placeholder_diagnosed_preserving_shell_and_file_2018(tmp_path, capsys):
    root = tmp_path / "proj"
    mk(root, "tests/test_a.py", "def test_a():\n    assert True\n")
    config(root, language="python", test="uv run pytest -q", test_file="uv run pytest {test_file} -q")
    spec = testcmd.resolve(root, ["tests/test_a.py"])
    assert spec["command"] == "uv run pytest {test_file} -q" and spec["paths_dropped"] is True
    # second resolve in same process is deduped
    testcmd.resolve(root, ["tests/test_a.py"])
    err = capsys.readouterr().err
    assert err.count('testcmd: .superlite/test-cmd.json: "test_file" holds {test_file}; the placeholder for --fast paths is {files}') == 1

    # test key holding {test_file} is diagnosed too
    root_test = tmp_path / "in_test"
    config(root_test, language="python", test="uv run pytest {test_file} -q")
    testcmd.resolve(root_test, ["tests/test_a.py"])
    assert 'testcmd: .superlite/test-cmd.json: "test" holds {test_file}; the placeholder for --fast paths is {files}' in capsys.readouterr().err

    # shell variable syntax ${test_file} is preserved without warning
    root_shell = tmp_path / "shell_var"
    config(root_shell, language="shell", test="for test_file in t/*.sh; do bash ${test_file}; done", test_file="bash ${test_file:-t/a.sh} {files}")
    spec_shell = testcmd.resolve(root_shell, ["t/a.sh"])
    assert spec_shell["command"] == "bash ${test_file:-t/a.sh} t/a.sh" and spec_shell["paths_dropped"] is False
    assert capsys.readouterr().err == ""

    # valid {files} expansion emits no warning; mixed {files} + {test_file} expands {files} and still warns
    root_ok = tmp_path / "valid_files"
    config(root_ok, language="python", test="uv run pytest -q", test_file="uv run pytest {files} -q")
    spec_ok = testcmd.resolve(root_ok, ["tests/test_a.py"])
    assert spec_ok["command"] == "uv run pytest tests/test_a.py -q" and spec_ok["paths_dropped"] is False
    assert capsys.readouterr().err == ""

    root_mixed = tmp_path / "mixed_files_and_typo"
    config(root_mixed, language="python", test="uv run pytest -q", test_file="uv run pytest {files} {test_file}")
    spec_mixed = testcmd.resolve(root_mixed, ["tests/test_a.py"])
    assert spec_mixed["command"] == "uv run pytest tests/test_a.py {test_file}" and spec_mixed["paths_dropped"] is False
    assert '"test_file" holds {test_file}; the placeholder for --fast paths is {files}' in capsys.readouterr().err

    # existing {file} diagnostic and mixed {file} + {test_file} both report cleanly
    root_both = tmp_path / "both"
    config(root_both, language="python", test="pytest -q", test_file="pytest {file} {test_file}")
    testcmd.resolve(root_both, ["tests/test_a.py"])
    err_both = capsys.readouterr().err
    assert '"test_file" holds {file}; the placeholder for --fast paths is {files}' in err_both
    assert '"test_file" holds {test_file}; the placeholder for --fast paths is {files}' in err_both

    # CLI testcmd surfaces diagnostic on stderr
    cli = run(TESTCMD, "--root", str(root), "--fast", "tests/test_a.py")
    assert cli.returncode == 0
    assert 'testcmd: .superlite/test-cmd.json: "test_file" holds {test_file}; the placeholder for --fast paths is {files}' in cli.err


def test_targeted_run_diagnoses_test_file_before_launching_runner_2018(tmp_path):
    mk(tmp_path, "tests/test_a.py", "def test_a():\n    assert True\n")
    stderr_log = tmp_path / "run_stderr.log"
    seen_before = tmp_path / "seen_before_launch.txt"
    mk(
        tmp_path,
        "fake_runner.py",
        "import os, sys\n"
        "from pathlib import Path\n"
        "err = Path(os.environ['CHECK_STDERR']).read_text(encoding='utf-8')\n"
        "Path(os.environ['SEEN_BEFORE']).write_text(err, encoding='utf-8')\n"
        "print('ERROR: file or directory not found: ' + ' '.join(sys.argv[1:]), file=sys.stderr)\n"
        "sys.exit(4)\n",
    )
    config(
        tmp_path,
        language="python",
        test=f"{sys.executable} fake_runner.py -q",
        test_file=f"{sys.executable} fake_runner.py {{test_file}} -q",
        lock=False,
    )
    env = {**os.environ, "CHECK_STDERR": str(stderr_log), "SEEN_BEFORE": str(seen_before)}
    with open(stderr_log, "w", encoding="utf-8") as err_fh:
        cp = subprocess.run(
            [sys.executable, str(ENTRY), RUN_TESTS, "--fast", "tests/test_a.py"],
            cwd=tmp_path,
            stdout=subprocess.PIPE,
            stderr=err_fh,
            text=True,
            env=env,
        )
    expected = 'testcmd: .superlite/test-cmd.json: "test_file" holds {test_file}; the placeholder for --fast paths is {files}'
    # runner still received its exit behavior (nonzero, preserved)
    assert cp.returncode != 0
    # diagnostic was ALREADY visible in stderr BEFORE fake_runner.py started executing
    assert expected in seen_before.read_text(encoding="utf-8")
    full_err = stderr_log.read_text(encoding="utf-8")
    assert full_err.count(expected) == 1
    assert full_err.index(expected) < full_err.index("run_tests: output ")
