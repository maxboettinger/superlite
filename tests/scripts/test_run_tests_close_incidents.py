"""run_tests: a green task run closes its `-` test-failure incidents, a green full suite every run_tests failure (#380)."""
import json
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
RUN_TESTS = SCRIPTS / "run_tests.py"
sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402

RED = "def test_x():\n    assert 1 == 2\n\n\ndef test_y():\n    assert 1 == 3\n"
GREEN = "def test_x():\n    assert 1 == 1\n\n\ndef test_y():\n    assert 1 == 1\n"


def rt(cwd, *args):
    return subprocess.run([sys.executable, str(RUN_TESTS), *args], cwd=cwd, capture_output=True, text=True, timeout=120)


def write(tmp_path, body, name="test_a.py"):
    (tmp_path / "tests").mkdir(exist_ok=True)
    (tmp_path / "tests" / name).write_text(body, encoding="utf-8")


def log(tmp_path):
    p = tmp_path / ".superlite" / "incidents.jsonl"
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] if p.exists() else []


def newest(entries):
    out = {}
    for e in entries:
        if e.get("kind") != "verified":
            out[(e["file"], e["line"])] = e
    return out


def dash_repo(tmp_path):
    (tmp_path / "check.sh").write_text('if [ -e red ]; then echo "FAIL testFoo"; exit 1; fi\necho "1 passed"\n', encoding="utf-8")
    (tmp_path / ".superlite").mkdir(exist_ok=True)
    (tmp_path / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "other", "test": "sh check.sh", "test_file": "sh check.sh {files}"}), encoding="utf-8")
    return tmp_path


def dash(tmp_path):
    return newest(log(tmp_path)).get(("-", 0))


def age(tmp_path):
    """Put the logged epochs an hour back, so a wall-clock step cannot date them after the next run's start."""
    p = tmp_path / ".superlite" / "incidents.jsonl"
    p.write_text("".join(json.dumps({**e, "epoch": e["epoch"] - 3600}) + "\n" for e in log(tmp_path)), encoding="utf-8")


def test_green_task_run_closes_its_dash_failures(tmp_path):
    dash_repo(tmp_path)
    (tmp_path / "red").write_text("")
    assert rt(tmp_path, "--full", "--task", "T3").returncode == 1
    age(tmp_path)
    e = dash(tmp_path)
    assert e["resolution"] == "open" and e["task"] == "T3"
    (tmp_path / "red").unlink()
    assert rt(tmp_path, "--full", "--task", "T3").returncode == 0
    e = dash(tmp_path)
    assert e["resolution"] == "fixed" and e["context"] == "fixed: a green T3 run"


def test_green_run_of_another_task_keeps_it_open(tmp_path):
    dash_repo(tmp_path)
    (tmp_path / "red").write_text("")
    rt(tmp_path, "--full", "--task", "T3")
    age(tmp_path)
    (tmp_path / "red").unlink()
    assert rt(tmp_path, "--full", "--task", "T4").returncode == 0
    assert dash(tmp_path)["resolution"] == "open"
    assert rt(tmp_path, "--full").returncode == 0
    e = dash(tmp_path)
    assert e["resolution"] == "fixed" and e["context"] == "fixed: the full suite passed"


def test_red_runs_close_no_dash_failure(tmp_path):
    dash_repo(tmp_path)
    (tmp_path / "red").write_text("")
    rt(tmp_path, "--full", "--task", "T3")
    rt(tmp_path, "--full", "--task", "T3")
    assert dash(tmp_path)["resolution"] == "open"
    rt(tmp_path, "--full")
    assert dash(tmp_path)["resolution"] == "open"


def test_green_full_suite_closes_run_tests_failures_only(tmp_path):
    write(tmp_path, RED)
    assert rt(tmp_path, "--fast", "tests/test_a.py", "--task", "T3").returncode == 1
    age(tmp_path)
    reds = [e for e in log(tmp_path) if e["kind"] == "test-failure"]
    assert len(reds) == 2
    p = tmp_path / ".superlite" / "incidents.jsonl"
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"file": "tests/test_a.py", "line": 99, "kind": "test-failure", "agent": "package-reviewer",
                             "resolution": "open", "context": "test_z: missing"}) + "\n")
    write(tmp_path, GREEN)
    assert rt(tmp_path, "--full").returncode == 0
    state = newest(log(tmp_path))
    for e in reds:
        n = state[(e["file"], e["line"])]
        assert n["resolution"] == "fixed" and n["context"] == "fixed: the full suite passed"
    assert state[("tests/test_a.py", 99)]["resolution"] == "open"


def test_green_fast_without_task_closes_nothing(tmp_path):
    write(tmp_path, RED)
    rt(tmp_path, "--fast", "tests/test_a.py", "--task", "T3")
    before = len(log(tmp_path))
    write(tmp_path, GREEN)
    assert rt(tmp_path, "--fast", "tests/test_a.py").returncode == 0
    assert [e for e in log(tmp_path)[before:] if e["kind"] != "verified"] == []


def entry(epoch, kind="test-failure", **kw):
    e = {"file": "-", "line": 0, "kind": kind, "agent": "run_tests", "task": "T3", "resolution": "open",
         "context": "testFoo: failed", "epoch": epoch}
    e.update(kw)
    return e


def seed(tmp_path, *entries):
    p = tmp_path / "incidents.jsonl"
    p.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return p


def lines(p):
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]


def test_in_process_closings(tmp_path):
    p = seed(tmp_path, entry(100.0))
    run_tests.resolve_passed(str(p), "T3", [], {}, green=True, full=False, started=200.0)
    got = lines(p)
    assert len(got) == 2 and got[1]["file"] == "-" and got[1]["line"] == 0 and got[1]["kind"] == "test-failure"
    assert got[1]["resolution"] == "fixed" and got[1]["context"] == "fixed: a green T3 run" and got[1]["task"] == "T3"
    p = seed(tmp_path, entry(100.0))
    run_tests.resolve_passed(str(p), None, [], {"tests/test_a.py": [2, 0]}, green=True, full=True, started=200.0)
    got = lines(p)
    assert len(got) == 2 and got[1]["context"] == "fixed: the full suite passed" and "task" not in got[1]


def test_entry_logged_after_start_stays_open(tmp_path):
    p = seed(tmp_path, entry(300.0))
    run_tests.resolve_passed(str(p), "T3", [], {}, green=True, full=False, started=200.0)
    run_tests.resolve_passed(str(p), None, [], {"a": [1, 0]}, green=True, full=True, started=200.0)
    assert len(lines(p)) == 1


def test_newest_no_result_keeps_the_location(tmp_path):
    p = seed(tmp_path, entry(100.0), entry(100.0, kind="no-result"))
    run_tests.resolve_passed(str(p), "T3", [], {}, green=True, started=200.0)
    assert len(lines(p)) == 2


def test_r1_keeps_an_entry_logged_after_start(tmp_path):  # no closing rule touches an entry logged at or after this run's start
    e = {"file": "tests/test_a.py", "line": 2, "kind": "test-failure", "agent": "run_tests", "task": "T3", "resolution": "open", "context": "test_x: assert 1 == 2", "epoch": 300.0}
    p = tmp_path / "incidents.jsonl"
    p.write_text(json.dumps(e) + "\n")
    run_tests.resolve_passed(str(p), "T3", [], {"tests/test_a.py": [2, 0]}, green=True, full=False, started=200.0)
    assert len(lines(p)) == 1
    p.write_text(json.dumps({**e, "epoch": 100.0}) + "\n")
    run_tests.resolve_passed(str(p), "T3", [], {"tests/test_a.py": [2, 0]}, green=True, full=False, started=200.0)
    got = lines(p)
    assert len(got) == 2 and got[1]["context"] == "fixed: passed on a later run"



def top(p):
    return newest(lines(p)).get(("-", 0))


def test_green_task_run_keeps_a_siblings_dash_failure_open(tmp_path):
    a = entry(100.0, context="testA: failed")
    b = entry(110.0, context="testB: failed", task="T4")
    p = seed(tmp_path, a, b)
    run_tests.resolve_passed(str(p), "T4", [], {}, green=True, started=200.0)
    got = lines(p)[2:]
    assert len(got) == 2
    assert got[0]["file"] == "-" and got[0]["line"] == 0 and got[0]["resolution"] == "fixed" and got[0]["context"] == "fixed: a green T4 run" and got[0]["task"] == "T4"
    assert got[1] == a
    assert top(p)["resolution"] == "open" and top(p)["task"] == "T3"


def test_interleaved_green_runs_close_the_location(tmp_path):
    p = seed(tmp_path, entry(100.0, context="testA: failed"), entry(110.0, context="testB: failed", task="T4"))
    run_tests.resolve_passed(str(p), "T4", [], {}, green=True, started=200.0)
    n = len(lines(p))
    run_tests.resolve_passed(str(p), "T3", [], {}, green=True, started=300.0)
    got = lines(p)[n:]
    assert len(got) == 1 and got[0]["context"] == "fixed: a green T3 run"
    assert top(p)["resolution"] == "fixed"


def test_stop_in_the_stretch_blocks_the_close(tmp_path):
    p = seed(tmp_path, entry(100.0), entry(105.0, kind="no-result", task="T5"))
    run_tests.resolve_passed(str(p), "T3", [], {}, green=True, started=200.0)
    assert len(lines(p)) == 2


def test_own_entry_after_start_is_kept(tmp_path):
    late = entry(250.0, context="testC: failed")
    p = seed(tmp_path, entry(100.0, context="testA: failed"), late)
    run_tests.resolve_passed(str(p), "T3", [], {}, green=True, started=200.0)
    got = lines(p)[2:]
    assert len(got) == 2 and got[0]["context"] == "fixed: a green T3 run" and got[1] == late
