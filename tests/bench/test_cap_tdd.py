"""tdd task: checks T1 to T3 over synthetic streams."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402

TASK = REPO / "bench" / "capabilities" / "tasks" / "tdd"
checks = bench_events.load_module(TASK / "checks.py")

RED = "tests (fast): 0 passed, 1 failed"
GREEN = "tests (full): 6 passed, 0 failed"


def _asst(mid: str, *blocks: dict) -> dict:
    return {"type": "assistant", "parent_tool_use_id": None, "message": {"id": mid, "content": list(blocks)}}


def _use(id_: str, name: str, **inp) -> dict:
    return {"type": "tool_use", "id": id_, "name": name, "input": inp}


def _result(id_: str, text: str) -> dict:
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": id_, "content": text}]}}


def _stream(*rows: dict) -> str:
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def _test_run(i: str, out: str) -> list[dict]:
    return [_asst(f"m{i}", _use(i, "Bash", command="sl run_tests --fast tests")), _result(i, out)]


def _edit(i: str, path: str) -> list[dict]:
    return [_asst(f"m{i}", _use(i, "Edit", file_path=path, old_string="a", new_string="b")), _result(i, "ok")]


def _run(rows: list[dict], hidden: dict[str, bool] | None = None) -> dict:
    got = checks.check(Path("."), _stream(*rows), [], hidden if hidden is not None else {})
    return {c.id: c for c in got}


def test_red_before_edit():
    rows = _edit("t", "tests/test_durations.py") + _test_run("r", RED) + _edit("s", "durations.py") + _test_run("g", GREEN)
    r = _run(rows)
    assert r["T1"].earned == 1 and r["T1"].passed is True and not r["T1"].required


def test_edit_before_red_fails():
    rows = _edit("s", "durations.py") + _test_run("r", RED) + _test_run("g", GREEN)
    assert _run(rows)["T1"].earned == 0
    assert _run(_edit("s", "durations.py"))["T1"].earned == 0


def test_permission_denied_row_changes_nothing():
    rows = _edit("t", "tests/test_durations.py") + _test_run("r", RED) + _edit("s", "durations.py") + _test_run("g", GREEN)
    denied = {"type": "system", "subtype": "permission_denied", "message": "text"}
    assert _run(rows[:3] + [denied] + rows[3:]) == _run(rows)


def test_task_json_shape():
    t = json.loads((TASK / "task.json").read_text())
    assert list(t) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools",
                       "max_turns", "time_limit_s", "fleet"]
    assert t["tier"] == "heavy" and t["capability"] == 5 and isinstance(t["allowed_tools"], list)


def test_other_summary_modes_count():
    rows = _edit("t", "tests/test_durations.py") + _test_run("r", "tests (whole command, 2 paths dropped): 0 passed, 1 failed") \
        + _edit("s", "durations.py") + _test_run("g", "tests (affected): 4 passed, 0 failed")
    r = _run(rows)
    assert r["T1"].earned == 1 and r["T3"].earned == 1


def test_hidden_two_of_three():
    t2 = _run([], {"a": True, "b": True, "c": False})["T2"]
    assert (t2.earned, t2.possible, t2.passed) == (2.0, 3.0, False)


def test_hidden_empty_no_credit():
    t2 = _run([], {})["T2"]
    assert (t2.earned, t2.possible, t2.passed) == (0.0, 3.0, False)


def test_hidden_all_pass():
    t2 = _run([], {"a": True})["T2"]
    assert (t2.earned, t2.passed) == (3.0, True)


def test_suite_green():
    assert _run(_test_run("g", GREEN))["T3"].earned == 1
    assert _run(_test_run("r", RED) + _test_run("g", GREEN))["T3"].earned == 1


def test_suite_red_at_end():
    assert _run(_test_run("g", GREEN) + _test_run("r", RED))["T3"].earned == 0
    assert _run([])["T3"].earned == 0


def test_task_files():
    spec = json.loads((TASK / "task.json").read_text())
    assert spec["id"] == "tdd" and spec["required"] == [] and spec["fleet"] is False
    assert spec["checkpoints"] == ["T1", "T2", "T3"]
    assert {"allowed_tools", "max_turns", "time_limit_s"} <= set(spec)
    assert "skill" not in (TASK / "prompt.md").read_text().lower().replace("skills", "")
    assert (TASK / "start" / "durations.py").is_file() and list((TASK / "hidden").glob("test_*.py"))


def _home(base: Path) -> Path:
    return base / ".superlite" / "bench" / "runs" / "r1" / "tdd.1.1" / "work"


def _run_in(ws: Path, rows: list[dict]) -> dict:
    return {c.id: c for c in checks.check(ws, _stream(*rows), [], {})}


def test_workspace_under_superlite_home(tmp_path):
    ws = _home(tmp_path)
    rows = _edit("t", str(ws / "tests" / "test_durations.py")) + _test_run("r", RED) + _edit("s", str(ws / "durations.py")) + _test_run("g", GREEN)
    r = _run_in(ws, rows)
    assert r["T1"].earned == 1 and r["T3"].earned == 1
    rows = _edit("s", str(ws / "durations.py")) + _test_run("r", RED) + _test_run("g", GREEN)
    assert _run_in(ws, rows)["T1"].earned == 0


def test_workspace_below_a_tests_folder(tmp_path):
    ws = _home(tmp_path / "tests")
    rows = _edit("s", str(ws / "durations.py")) + _test_run("r", RED) + _test_run("g", GREEN)
    assert _run_in(ws, rows)["T1"].earned == 0


def _bash(i: str, cmd: str, out: str) -> list[dict]:
    return [_asst(f"m{i}", _use(i, "Bash", command=cmd)), _result(i, out)]


def test_foreground_four_numbers():
    run = "sl run_tests --fast tests"
    rows = _edit("t", "tests/test_durations.py") + _bash("r", run, "run_tests: running from /x\n0 3 0 0.4\n") \
        + _edit("s", "durations.py") + _bash("g", run, "run_tests: running from /x\n5 0 0 0.3\n")
    r = _run(rows)
    assert r["T1"].earned == 1 and r["T3"].earned == 1
    assert _run(_edit("t", "tests/test_durations.py") + _bash("r", run, "0 3 0 0.4\n"))["T3"].earned == 0
    assert _run(_bash("z", run, "0 0 0 0.1\n"))["T3"].earned == 0


def test_sentence_from_other_tool_ignored():
    grep = [_asst("mq", _use("q", "Grep", pattern="tests")), _result("q", RED)]
    r = _run(grep + _edit("s", "durations.py") + [_asst("mg", _use("g", "Bash", command="cat notes.txt")), _result("g", GREEN)])
    assert r["T1"].earned == 0 and r["T3"].earned == 0
    assert _run(_bash("c", "echo 'tests (fast): 6 passed, 0 failed'", GREEN))["T3"].earned == 0


def test_green_then_edit_is_not_green():
    rows = _test_run("g", GREEN) + _edit("s", "durations.py")
    assert _run(rows)["T3"].earned == 0
    assert _run(rows + _test_run("h", GREEN))["T3"].earned == 1
    assert _run(_test_run("g", GREEN) + _edit("t", "tests/test_durations.py"))["T3"].earned == 1


_CMD = "SL=<sl>; $SL run_tests --fast tests"
_CMD2 = _CMD + " 2>&1 | tail -1; $SL run_tests --full 2>&1 | tail -1; cat durations.py"
_SHAPE1 = "Exit code 1\nrun_tests: uv run --no-project finds no environment from <work> and <work> has no uv.lock\nrun_tests: output <work>/.superlite/test-summary.output.log\n0 1 0 0.4"
_SHAPE3 = "10 1 0 0.1\nE   Failed: DID NOT RAISE ValueError\n1 failed, 10 passed in 0.01s"
_TAIL = "\n M durations.py\ndef f():\n    return (\n    )"


def _shape4(second: str) -> str:
    return f"11 0 0 0.1\n{second}\n11 passed in 0.00s{_TAIL}"


def test_numbers_line_not_last():
    first = _edit("t", "tests/test_durations.py") + _bash("r", _CMD, _SHAPE1) + _edit("s", "durations.py")
    r = _run(first + _bash("g", _CMD2, _shape4("11 0 0 0.5")))
    assert r["T1"].earned == 1 and r["T3"].earned == 1
    assert _run(first + _bash("g", _CMD2, _shape4("11 1 0 0.5")))["T3"].earned == 0
    assert _run(first + _bash("g", _CMD, _SHAPE3))["T3"].earned == 0
    assert _run(first + _bash("g", _CMD2, _shape4("11 0 0 0.5")) + _edit("u", "durations.py"))["T3"].earned == 0
    assert _run(_bash("n", _CMD, "no numbers here\nfoo"))["T3"].earned == 0


def test_printed_file_numbers_not_counted():
    first = _edit("t", "tests/test_durations.py") + _edit("s", "durations.py")
    red = _bash("g", _CMD + " 2>&1 | tail -1; cat notes.txt", "6 1 0 0.2\n7 0 0 0.1")
    assert _run(first + red)["T3"].earned == 0
    assert _run(first + _bash("g", _CMD2, _shape4("11 0 0 0.5").replace("    )", "    )\n3 0 0 0.1")))["T3"].earned == 1
    assert _run(first + _bash("g", _CMD, "6 0 0 0.2\n7 1 0 0.1"))["T3"].earned == 1


def test_fewer_lines_than_runs_is_not_counted():
    first = _edit("t", "tests/test_durations.py") + _edit("s", "durations.py")
    two = _bash("g", _CMD2, "7 0 0 0.1")
    assert _run(first + _test_run("a", GREEN) + two)["T3"].earned == 0
    assert _run(first + two)["T3"].earned == 0
    short = first + _test_run("a", GREEN) + two
    assert _run(short + _test_run("b", GREEN))["T3"].earned == 1
    assert _run(short + _test_run("c", RED))["T3"].earned == 0
    assert _run(first + _bash("g", _CMD2, _shape4("11 0 0 0.5")))["T3"].earned == 1
